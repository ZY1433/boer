#!/usr/bin/env python3
"""Evidence bookkeeping using only the standard library; never executes source code."""
from __future__ import annotations
import argparse
import ast
import copy
import difflib
import hashlib
import json
import re
import shutil
import sys
from collections import defaultdict
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

CATEGORIES = ("steps", "settings", "parameters", "data", "controls", "reproducibility")
SCHEMA_KEYS = {"type", "properties", "required", "items", "enum", "description", "title", "$schema", "additionalProperties"}
NUMBER = re.compile(r"(?<![A-Za-z0-9_.])[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?(?![A-Za-z0-9_]|\.\d)")
ARTIFACTS = ("manuscript.md", "parameters.md", "evidence-locations.md", "changes.diff", "ledger.json", "result.json", "questions.json")


def object_digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")).hexdigest()


def numeric_tokens(text):
    # U+2212 is a mathematical sign, not punctuation separating a positive token.
    return NUMBER.findall(text.replace("−", "-"))


def is_schema(contract):
    return isinstance(contract, bool) or isinstance(contract, dict) and any(
        key in contract for key in ("properties", "$schema", "type", "required", "oneOf", "anyOf", "allOf", "$ref"))


def read_json(path):
    def reject_constant(value):
        raise ValueError("Non-finite JSON number: " + value)
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_constant=reject_constant)


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    temporary = path.with_name(path.name + ".writing")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def contract_fields(contract):
    if isinstance(contract, dict):
        if any(k in contract for k in ("properties", "$schema", "type", "required", "oneOf", "anyOf", "allOf", "$ref")):
            return list(dict.fromkeys([*contract.get("properties", {}), *contract.get("required", [])]))
        for key in ("required_fields", "fields"):
            if key in contract:
                fields = contract[key]
                return list(fields) if isinstance(fields, dict) else [v if isinstance(v, str) else v["name"] for v in fields]
        return list(contract)
    if isinstance(contract, list):
        return [v if isinstance(v, str) else v["name"] for v in contract]
    return []


def status_for(contract, complete):
    options = contract.get("properties", {}).get("status", {}).get("enum", []) if isinstance(contract, dict) else []
    candidates = ("completed", "complete", "success", "done", "ok") if complete else ("partial", "incomplete", "needs_review", "needs_confirmation")
    return next((value for value in candidates if value in options), None) if options else candidates[0]


def set_result_status(result, contract, complete):
    status = status_for(contract, complete)
    strict_without_status = (isinstance(contract, dict) and contract.get("additionalProperties") is False
                             and "status" not in contract.get("properties", {}))
    if strict_without_status:
        result.pop("status", None)
    else:
        result["status"] = status
    return status


def schema_errors(value, schema, path="$"):
    errors = []
    if schema is True:
        return errors
    if schema is False:
        return [f"{path}: rejected by false schema"]
    if not isinstance(schema, dict):
        return [f"{path}: invalid schema; expected object or boolean"]
    unknown = set(schema) - SCHEMA_KEYS
    if unknown:
        errors.append(f"{path}: unsupported schema keywords {sorted(unknown)}; manual verification required")
    kind = schema.get("type")
    matches = {"object": isinstance(value, dict), "array": isinstance(value, list), "string": isinstance(value, str),
               "boolean": isinstance(value, bool), "null": value is None,
               "integer": isinstance(value, int) and not isinstance(value, bool),
               "number": isinstance(value, (int, float)) and not isinstance(value, bool)}
    kinds = kind if isinstance(kind, list) else [kind] if kind else []
    if kinds and not any(matches.get(k, False) for k in kinds):
        return [f"{path}: expected {kind}"]
    def equal(left, right):
        if isinstance(left, bool) != isinstance(right, bool):
            return False
        if isinstance(left, dict) and isinstance(right, dict):
            return left.keys() == right.keys() and all(equal(left[k], right[k]) for k in left)
        if isinstance(left, list) and isinstance(right, list):
            return len(left) == len(right) and all(equal(a, b) for a, b in zip(left, right))
        return left == right
    if "enum" in schema and not any(equal(value, option) for option in schema["enum"]):
        errors.append(f"{path}: not in enum")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key}: missing")
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            errors.extend(f"{path}.{key}: additional property" for key in value.keys() - props.keys())
        elif isinstance(schema.get("additionalProperties"), dict):
            for key in value.keys() - props.keys():
                errors.extend(schema_errors(value[key], schema["additionalProperties"], f"{path}.{key}"))
        for key in value.keys() & props.keys():
            errors.extend(schema_errors(value[key], props[key], f"{path}.{key}"))
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            errors.extend(schema_errors(item, schema["items"], f"{path}[{i}]"))
    return errors


def init(case_path, task_path, work, output):
    case = read_json(case_path)
    if not isinstance(case, dict):
        raise ValueError("case.json must be an object")
    work, output = Path(work), Path(output)
    if (work / "context.json").exists() or (output / "result.json").exists():
        raise ValueError("already initialized; use fresh directories to preserve prior artifacts")
    task = Path(task_path).read_text(encoding="utf-8-sig")
    contract = case.get("output_contract", {})
    context = {"case": case, "case_path": str(Path(case_path).resolve()), "case_sha256": digest(case_path),
               "task_path": str(Path(task_path).resolve()), "task_sha256": digest(task_path), "task": task}
    write_json(work / "context.json", context)
    result = {name: None for name in contract_fields(contract)}
    result.update(case_id=case.get("case_id"))
    set_result_status(result, contract, False)
    write_json(output / "result.json", result)
    write_json(output / "provenance.json", {"case_id": case.get("case_id"), "status": "partial",
               "output_contract": contract, "sources": [], "uncertainty": ["Source review and drafting pending."],
               "changes": [], "input_sha256": context["case_sha256"]})
    return result


def candidates(text, suffix):
    result = []
    if suffix == ".py":
        try:
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    try:
                        value = ast.literal_eval(node.value)
                    except (ValueError, TypeError):
                        continue
                    for target in targets:
                        if isinstance(target, ast.Name):
                            record = {"name": target.id, "line": node.lineno}
                            try:
                                json.dumps(value, allow_nan=False)
                                record["value"] = value
                            except (TypeError, ValueError):
                                record.update(raw_value=ast.get_source_segment(text, node.value),
                                              value_type=type(value).__name__, notice="Non-JSON literal; read source before using.")
                            result.append(record)
        except SyntaxError:
            pass
    else:
        for n, line in enumerate(text.splitlines(), 1):
            match = re.match(r'\s*["\']?([\w.\-/]+)["\']?\s*[:=]\s*(.+)', line)
            if match:
                result.append({"name": match[1], "raw_value": match[2].strip().rstrip(","), "line": n})
    return result


def index(work, paths):
    work = Path(work)
    context = read_json(work / "context.json")
    sources, errors = [], []
    for value in dict.fromkeys(str(Path(p).absolute()) for p in paths):
        path = Path(value)
        source = {"id": f"S{len(sources) + 1}", "path": value, "status": "unread"}
        try:
            if path.is_symlink():
                raise ValueError("symlink must be explicitly resolved and reviewed")
            if path.stat().st_size > 10_000_000:
                raise ValueError("source exceeds 10 MB; extract a bounded, provenance-linked view")
            text = path.read_text(encoding="utf-8-sig")
            if "\x00" in text:
                raise ValueError("binary content requires a real text converter")
            source.update(status="indexed", sha256=digest(path), line_count=len(text.splitlines()),
                          candidates=candidates(text, path.suffix.lower()))
        except (OSError, ValueError, UnicodeError) as exc:
            source["error"] = str(exc)
            errors.append({"path": value, "reason": str(exc)})
        sources.append(source)
    result = {"case_id": context["case"].get("case_id"), "sources": sources, "errors": errors,
              "notice": "Candidates are unreviewed search hints, not verified facts or complete extraction."}
    write_json(work / "index.json", result)
    return result


def number_present(value, quote):
    if isinstance(value, bool):
        return str(value).lower() in quote.lower()
    if isinstance(value, (int, float)):
        expected = Decimal(str(value))
        return expected.is_finite() and any(Decimal(token) == expected for token in numeric_tokens(quote))
    return str(value) in quote


def paragraph_numbers(paragraph, evidence):
    """Check numeric support, including explicitly recorded two-operand arithmetic."""
    quotes = "\n".join(ev["quote"] for ev in evidence)
    supported = {Decimal(token) for token in numeric_tokens(quotes)}
    errors = []
    for calc in paragraph.get("calculations", []):
        try:
            operands = calc["operands"]
            if len(operands) != 2 or any(isinstance(v, bool) for v in operands):
                raise ValueError("exactly two numeric operands required")
            left, right = (Decimal(str(v)) for v in operands)
            target = Decimal(str(calc["value"]))
            if not all(v.is_finite() for v in [left, right, target]) or left not in supported or right not in supported:
                raise ValueError("operands must occur in cited evidence")
            with localcontext() as ctx:
                ctx.prec = max(64, len(str(left)) + len(str(right)) + len(str(target)))
                operation = calc["operation"]
                if operation == "add": actual = left + right
                elif operation == "subtract": actual = left - right
                elif operation == "multiply": actual = left * right
                elif operation == "divide" and right != 0: actual = left / right
                else: raise ValueError("unsupported operation or zero divisor")
            if actual != target:
                raise ValueError("result does not equal recorded arithmetic")
            supported.add(target)
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            errors.append("Invalid paragraph calculation: " + str(exc))
    unsupported = [token for token in numeric_tokens(paragraph.get("text", "")) if Decimal(token) not in supported]
    return errors, unsupported


def validate_ledger(ledger, idx):
    sources = {s["id"]: s for s in idx["sources"]}
    refs, errors, warnings = {}, [], list(idx.get("errors", []))
    for source in sources.values():
        if source["status"] == "indexed":
            try:
                if digest(source["path"]) != source["sha256"]:
                    errors.append(f"source changed since indexing: {source['id']}")
            except OSError:
                errors.append(f"source unavailable: {source['id']}")
    for ev in ledger.get("evidence", []):
        ident = ev.get("id")
        if not isinstance(ident, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", ident) or ident in refs:
            errors.append(f"invalid or duplicate evidence id: {ident}")
            continue
        refs[ident] = ev
        source = sources.get(ev.get("source_id"))
        if not source or source["status"] != "indexed":
            errors.append(f"{ident}: source is not indexed")
            continue
        try:
            lines = Path(source["path"]).read_text(encoding="utf-8-sig").splitlines()
            start, end = ev["line_start"], ev["line_end"]
            if not isinstance(start, int) or not isinstance(end, int) or not 1 <= start <= end <= len(lines):
                raise ValueError("invalid line range")
            if not ev.get("quote") or ev["quote"] not in "\n".join(lines[start - 1:end]):
                raise ValueError("quote does not match exact source range")
        except (OSError, UnicodeError, KeyError, ValueError) as exc:
            errors.append(f"{ident}: {exc}")
    def check_refs(record, label):
        ids = record.get("evidence", [])
        if not isinstance(ids, list) or not ids or any(x not in refs for x in ids):
            errors.append(f"{label}: missing or unknown evidence reference")
            return []
        return [refs[x] for x in ids]
    covered = set()
    for section in ledger.get("sections", []):
        category = section.get("category")
        if category not in CATEGORIES:
            errors.append(f"invalid category: {category}")
        if section.get("paragraphs"):
            covered.add(category)
        for paragraph in section.get("paragraphs", []):
            if not isinstance(paragraph.get("text"), str) or not paragraph["text"].strip():
                errors.append("empty paragraph")
            cited = check_refs(paragraph, f"paragraph in {category}")
            if cited:
                numeric_errors, unsupported = paragraph_numbers(paragraph, cited)
                errors.extend(numeric_errors)
                if unsupported:
                    warnings.append(f"paragraph in {category}: numbers absent from cited evidence/calculations: {unsupported}")
    params = defaultdict(list)
    for param in ledger.get("parameters", []):
        for field in ("name", "value", "unit", "target", "phase", "run_id"):
            if field not in param:
                errors.append(f"parameter missing field: {field}")
        evs = check_refs(param, f"parameter {param.get('name')}")
        if evs and not any(number_present(param.get("value"), ev["quote"]) for ev in evs):
            errors.append(f"parameter value absent from evidence: {param.get('name')}")
        scope = tuple(str(param.get(f, "")) for f in ("name", "target", "phase", "run_id"))
        params[scope].append(param)
        if any(param.get(f) in (None, "", "unknown", "待确认") for f in ("unit", "target", "phase", "run_id")):
            warnings.append(f"parameter context needs confirmation: {scope}")
    conflicts = []
    for scope, entries in params.items():
        values = {json.dumps(p.get("value"), ensure_ascii=False, sort_keys=True) + "|" + str(p.get("unit")) for p in entries}
        if len(values) > 1:
            conflicts.append({"scope": list(scope), "observations": entries})
    for category in CATEGORIES:
        if category not in covered and not ledger.get("not_applicable", {}).get(category):
            warnings.append(f"missing category: {category}")
    if ledger.get("reviewed") is not True:
        warnings.append("Agent semantic review not confirmed")
    if not ledger.get("sections"):
        warnings.append("No manuscript sections")
    warnings.extend(ledger.get("uncertainty", []))
    if conflicts:
        warnings.append("Conflicting parameters require author confirmation; all observations retained")
    return errors, warnings, conflicts


def cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def retire_output(output, reason):
    """Preserve prior artifacts and make active state honest before a new attempt."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    result, provenance = {}, {}
    for name, target in (("result.json", result), ("provenance.json", provenance)):
        try:
            value = read_json(output / name)
            if isinstance(value, dict): target.update(value)
        except (OSError, ValueError):
            pass
    contract = provenance.get("output_contract", {})
    status = set_result_status(result, contract, False)
    if isinstance(result.get("uncertainty"), list):
        result["uncertainty"] = [*result["uncertainty"], reason]
    provenance.update(status=status, outcome="partial", uncertainty=[reason])
    # Invalidate before fallible archiving. A copy failure must not retain success.
    write_json(output / "run-state.json", {"state": "incomplete", "reason": reason})
    try:
        if (output / "provenance.json").exists():
            history = output / "history"
            number = 1
            while (history / str(number)).exists():
                number += 1
            archive = history / str(number)
            archive.mkdir(parents=True)
            for name in (*ARTIFACTS, "provenance.json", "check.json"):
                source = output / name
                if source.is_file():
                    shutil.copyfile(source, archive / name)
    finally:
        write_json(output / "result.json", result)
        write_json(output / "provenance.json", provenance)


def input_binding(context, idx):
    return {"case": digest(context["case_path"]), "task": digest(context["task_path"]),
            "index": object_digest(idx),
            "sources": {s["id"]: digest(s["path"]) for s in idx["sources"] if s["status"] == "indexed"}}


def compose(work, output, ledger_path, contract_values=None, previous=None, review=None):
    # A source draft must never also be the destination being rewritten.
    if previous and Path(previous).resolve().is_relative_to(Path(output).resolve()):
        raise ValueError("--previous must be outside output; keep the original draft immutable")
    retire_output(output, "Composition in progress; the previous result is historical.")
    try:
        result = compose_current(work, output, ledger_path, contract_values, previous, review)
        write_json(Path(output) / "run-state.json", {"state": "ready"})
        return result
    except (OSError, ValueError, KeyError, TypeError) as exc:
        retire_output(output, "Composition failed: " + str(exc))
        write_json(Path(output) / "validation-errors.json", [str(exc)])
        raise


def compose_current(work, output, ledger_path, contract_values=None, previous=None, review=None):
    work, output = Path(work), Path(output)
    context, idx, ledger = read_json(work / "context.json"), read_json(work / "index.json"), read_json(ledger_path)
    errors, uncertainty, conflicts = validate_ledger(ledger, idx)
    if digest(context["case_path"]) != context["case_sha256"] or digest(context["task_path"]) != context["task_sha256"]:
        errors.append("case or task changed since init")
    values = read_json(contract_values) if contract_values else {}
    if not isinstance(values, dict) or any(k in values for k in ("case_id", "status")):
        errors.append("contract-values must be object and cannot override case_id/status")
    if errors:
        write_json(output / "validation-errors.json", errors)
        raise ValueError("Evidence validation failed: " + "; ".join(errors))
    presentation = ledger.get("presentation", {})
    if not isinstance(presentation, dict) or set(presentation) - {"title", "headings", "citations", "audit_appendix"}:
        raise ValueError("Unknown or malformed presentation settings")
    citation_mode = presentation.get("citations", "footnotes")
    if citation_mode not in ("none", "footnotes"):
        raise ValueError("presentation.citations must be none or footnotes")
    for key in ("title", "headings", "audit_appendix"):
        if key in presentation and not isinstance(presentation[key], bool):
            raise ValueError("presentation flags must be boolean")
    lines = ["# " + ledger.get("title", "Methods and experiments"), ""] if presentation.get("title", True) else []
    for section in ledger.get("sections", []):
        if presentation.get("headings", True):
            lines += ["## " + section.get("heading", section["category"]), ""]
        for paragraph in section.get("paragraphs", []):
            references = " " + " ".join(f"[^{ref}]" for ref in paragraph["evidence"]) if citation_mode == "footnotes" else ""
            lines += [paragraph["text"] + references, ""]
    table = ["| Name | Value | Unit | Target | Phase | Run | Evidence |", "|---|---|---|---|---|---|---|"]
    for param in ledger.get("parameters", []):
        table.append("| " + " | ".join(cell(param.get(f, "")) for f in ("name", "value", "unit", "target", "phase", "run_id")) + " | " + ", ".join(param["evidence"]) + " |")
    appendix = ["## Parameter evidence", "", *table, ""]
    if ledger.get("not_applicable"):
        appendix += ["## Scope notes", ""] + [f"- {key}: {value}" for key, value in ledger["not_applicable"].items()] + [""]
    if uncertainty:
        appendix += ["## Items requiring confirmation", ""] + ["- " + (json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v) for v in uncertainty] + [""]
    if conflicts:
        appendix += ["## Unresolved parameter conflicts", "", "All observations remain in the parameter table; no value was silently selected.", ""]
    if presentation.get("audit_appendix", False):
        lines += appendix
    sources = {s["id"]: s for s in idx["sources"]}
    locations = ["## Evidence locations", ""]
    for ev in ledger.get("evidence", []):
        source = sources[ev["source_id"]]
        locations.append(f"[^{ev['id']}]: {source['path']}, lines {ev['line_start']}–{ev['line_end']}; SHA-256 {source['sha256']}. {cell(ev['quote'])}")
    if citation_mode == "footnotes":
        lines += locations
    manuscript = "\n".join(lines) + "\n"
    output.mkdir(parents=True, exist_ok=True)
    previous_bytes = Path(previous).read_bytes() if previous else b""
    before = previous_bytes.decode("utf-8")
    edit = ledger.get("edit")
    if edit is not None:
        if not previous or not isinstance(edit, dict) or set(edit) != {"start_byte", "end_byte"}:
            raise ValueError("edit requires --previous and start_byte/end_byte")
        start, end = edit["start_byte"], edit["end_byte"]
        if type(start) is not int or type(end) is not int or not 0 <= start <= end <= len(previous_bytes):
            raise ValueError("invalid UTF-8 byte edit range")
        prefix, suffix = previous_bytes[:start], previous_bytes[end:]
        manuscript = prefix.decode("utf-8") + manuscript + suffix.decode("utf-8")
    manuscript_bytes = manuscript.encode("utf-8")
    diff = "".join(difflib.unified_diff(before.splitlines(True), manuscript.splitlines(True), fromfile=str(previous or "(new)"), tofile="manuscript.md"))
    for name, text in (("manuscript.md", manuscript), ("parameters.md", "\n".join(table) + "\n"),
                       ("evidence-locations.md", "\n".join(locations) + "\n"), ("changes.diff", diff)):
        (output / name).write_bytes(text.encode("utf-8"))
    write_json(output / "ledger.json", ledger)
    contract = context["case"].get("output_contract", {})
    if "manuscript" in values and values["manuscript"] != manuscript:
        raise ValueError("contract manuscript must equal the actual manuscript.md")
    defaults = {"manuscript": manuscript, "main_result": manuscript, "sources": ledger.get("evidence", []),
                "uncertainty": uncertainty, "changes": ledger.get("changes", []), "parameters": ledger.get("parameters", [])}
    result = {key: copy.deepcopy(values.get(key, defaults.get(key))) for key in contract_fields(contract)}
    result.update(copy.deepcopy(values))
    result.update(case_id=context["case"].get("case_id"))
    result_status = set_result_status(result, contract, False)
    unresolved = [key for key, value in result.items() if key != "status" and
                  (value is None or isinstance(value, str) and not value.strip())]
    if unresolved:
        uncertainty.append("Unfilled output contract fields: " + ", ".join(unresolved))
    if contract and not contract_fields(contract):
        uncertainty.append("Output contract format requires manual interpretation")
    binding = input_binding(context, idx)
    binding.update(ledger=object_digest(ledger), contract_values=object_digest(values),
                   manuscript=hashlib.sha256(manuscript_bytes).hexdigest(),
                   parameters=digest(output / "parameters.md"),
                   previous={"path": str(Path(previous).resolve()), "sha256": digest(previous)} if previous else None)
    template = {"binding": binding, "semantic_verified": False, "task_verified": False, "reviewer": "", "reason": ""}
    write_json(work / "review-template.json", template)
    reviewed = False
    if review:
        approval = read_json(review)
        reviewed = (approval.get("binding") == binding and approval.get("semantic_verified") is True
                    and approval.get("task_verified") is True and isinstance(approval.get("reviewer"), str)
                    and bool(approval["reviewer"].strip()) and isinstance(approval.get("reason"), str)
                    and bool(approval["reason"].strip()))
    if not reviewed:
        uncertainty.append("Rendered manuscript and inputs require a fresh, hash-bound semantic/task review")
    if not uncertainty and ledger.get("requested_status") == "completed":
        result_status = set_result_status(result, contract, True)
    contract_issues = schema_errors(result, contract) if is_schema(contract) else []
    if contract_issues:
        uncertainty.extend(contract_issues)
        result_status = set_result_status(result, contract, False)
    if "uncertainty" in result and "uncertainty" not in values:
        result["uncertainty"] = uncertainty
    if is_schema(contract):
        final_issues = schema_errors(result, contract)
        contract_issues = list(dict.fromkeys([*contract_issues, *final_issues]))
        uncertainty.extend(issue for issue in final_issues if issue not in uncertainty)
    write_json(output / "result.json", result)
    write_json(output / "questions.json", uncertainty)
    provenance = {"case_id": result["case_id"], "status": result_status, "outcome": "completed" if not uncertainty and ledger.get("requested_status") == "completed" else "partial", "output_contract": contract,
                  "sources": idx["sources"], "evidence": ledger.get("evidence", []), "conflicts": conflicts,
                  "uncertainty": uncertainty, "changes": ledger.get("changes", []), "input_sha256": context["case_sha256"],
                  "artifacts": {name: digest(output / name) for name in ARTIFACTS},
                  "binding": binding, "semantic_review": reviewed, "contract_validation": contract_issues}
    write_json(output / "provenance.json", provenance)
    if (output / "validation-errors.json").exists():
        (output / "validation-errors.json").unlink()
    return result


def check_current(work, output):
    work, output = Path(work), Path(output)
    context, idx = read_json(work / "context.json"), read_json(work / "index.json")
    result, provenance, ledger = read_json(output / "result.json"), read_json(output / "provenance.json"), read_json(output / "ledger.json")
    errors, warnings, conflicts = validate_ledger(ledger, idx)
    state = read_json(output / "run-state.json")
    if state.get("state") != "ready":
        errors.append("Latest composition/check did not finish successfully")
    try:
        current = input_binding(context, idx)
        if any(provenance.get("binding", {}).get(key) != value for key, value in current.items()):
            errors.append("Inputs/index no longer match the generated artifact snapshot")
        previous = provenance.get("binding", {}).get("previous")
        if previous and digest(previous["path"]) != previous["sha256"]:
            errors.append("Original draft changed after composition")
    except (OSError, ValueError) as exc:
        errors.append("Input snapshot unavailable: " + str(exc))
    for key in ("case", "task"):
        try:
            if digest(context[key + "_path"]) != context[key + "_sha256"]:
                errors.append(key + " changed since init")
        except OSError:
            errors.append(key + " unavailable")
    if result.get("case_id") != context["case"].get("case_id"):
        errors.append("case_id changed")
    for key in contract_fields(context["case"].get("output_contract", {})):
        if key not in result:
            errors.append(f"contract field lost: {key}")
    for name, expected in provenance["artifacts"].items():
        if not (output / name).is_file() or digest(output / name) != expected:
            errors.append(f"artifact changed or missing: {name}")
    if provenance.get("outcome") == "completed" and (warnings or conflicts or provenance.get("uncertainty")):
        errors.append("completed status contradicts unresolved evidence/contract")
    contract = context["case"].get("output_contract", {})
    if is_schema(contract):
        errors.extend(schema_errors(result, contract))
    report = {"valid": not errors, "errors": errors, "warnings": warnings,
              "notice": "Mechanical checks only; not semantic entailment or official benchmark performance."}
    return report


def check(work, output):
    try:
        report = check_current(work, output)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        report = {"valid": False, "errors": [str(exc)], "warnings": []}
    if not report["valid"]:
        retire_output(output, "Final check failed: " + "; ".join(report["errors"]))
    write_json(Path(output) / "check.json", report)
    return report


def package_check(path):
    files, total, errors = [], 0, []
    for p in sorted(Path(path).rglob("*")):
        if p.is_symlink():
            errors.append(f"symlink: {p}")
        elif p.is_file():
            data = p.read_bytes()
            total += len(data)
            files.append(str(p.relative_to(path)))
            if len(data) > 500_000:
                errors.append(f"oversized: {p}")
            try:
                data.decode("utf-8")
            except UnicodeError:
                errors.append(f"non UTF-8: {p}")
    if len(files) > 50 or total > 2_000_000:
        errors.append("package exceeds file/byte limits")
    skill = Path(path) / "SKILL.md"
    if not skill.is_file():
        errors.append("SKILL.md missing")
    elif not re.match(r"---\r?\nname: [a-z0-9-]+\r?\ndescription: .+\r?\n---", skill.read_text(encoding="utf-8")):
        errors.append("invalid required frontmatter")
    return {"valid": not errors, "files": files, "bytes": total, "errors": errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("init")
    for arg in ("case", "task", "work", "output"):
        p.add_argument("--" + arg, required=True)
    p = sub.add_parser("index")
    p.add_argument("--work", required=True)
    p.add_argument("--source", required=True, action="append")
    p = sub.add_parser("compose")
    for arg in ("work", "output", "ledger"):
        p.add_argument("--" + arg, required=True)
    p.add_argument("--contract-values")
    p.add_argument("--previous")
    p.add_argument("--review", help="Actual semantic/task review bound to review-template.json")
    p = sub.add_parser("check")
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)
    p = sub.add_parser("package-check")
    p.add_argument("path")
    args = parser.parse_args()
    try:
        if args.command == "init":
            result = init(args.case, args.task, args.work, args.output)
        elif args.command == "index":
            result = index(args.work, args.source)
        elif args.command == "compose":
            result = compose(args.work, args.output, args.ledger, args.contract_values, args.previous, args.review)
        elif args.command == "check":
            result = check(args.work, args.output)
        else:
            result = package_check(args.path)
        print(json.dumps(result, ensure_ascii=True, indent=2))
        return 0 if result.get("valid", True) else 1
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
