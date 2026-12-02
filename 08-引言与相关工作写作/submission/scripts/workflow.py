"""Evidence-intro deterministic helpers. Python 3.10+, no third-party packages."""
import argparse
import copy
import difflib
import hashlib
import json
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

SECTIONS = ("background", "related_work", "gap", "contributions")
NUMBER = re.compile(r"(?<![0-9A-Za-z_])[-+]?\d+(?:\.\d+)?(?:%|％)?")


def read_json(path):
    with Path(path).open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def text_write(path, value):
    Path(path).write_text(value, encoding="utf-8")


def normalize(value):
    return " ".join(value.split())


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def safe_path(raw, roots):
    if not isinstance(raw, str) or not raw:
        raise ValueError("Missing source path")
    path = Path(raw)
    path = (roots[0] / path if not path.is_absolute() else path).resolve()
    if not any(path.is_relative_to(root.resolve()) for root in roots):
        raise ValueError("Source path outside permitted input/work roots")
    if not path.is_file():
        raise ValueError("Source file does not exist: " + str(path))
    return path


def records(ledger, key, errors):
    result = {}
    items = ledger.get(key, [])
    if not isinstance(items, list):
        errors.append(key + " must be an array")
        return result
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
            errors.append(key + " requires object records with nonempty string id")
        elif item["id"] in result:
            errors.append("Duplicate " + key + " id: " + item["id"])
        else:
            result[item["id"]] = item
    return result


def required_sections(ledger, errors):
    scope = ledger.get("task_scope")
    if scope is None:
        return list(SECTIONS)
    required = scope.get("required_sections", []) if isinstance(scope, dict) else []
    if not required or not isinstance(required, list) or any(k not in SECTIONS for k in required) or len(set(required)) != len(required):
        errors.append("task_scope.required_sections must be a nonempty unique subset of known sections")
        return []
    if not scope.get("instruction_quote"):
        errors.append("Explicit task_scope requires instruction_quote from actual task")
    return required


UNITS = {"percent": ("%", "％"), "percentage_points": ("个百分点", "percentage points"),
         "ms": ("ms", "毫秒"), "s": ("s", "秒"), "count": ("个", "次"), "score": ("分", "points")}


def quantity(text, unit):
    if unit not in UNITS or not isinstance(text, str):
        raise ValueError("unknown quantity unit")
    match = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)\s*(.+)", text.strip())
    if not match or match[2] not in UNITS[unit]:
        raise ValueError("quantity must include its explicit matching unit")
    value = Decimal(match[1])
    if not value.is_finite():
        raise ValueError("quantity must be finite")
    return value, match[1]


def check_derivations(ledger, evidence, claims, errors):
    allowed, computed, seen = {}, [], set()
    for item in ledger.get("derivations", []):
        did, cid = item.get("id"), item.get("claim_id")
        try:
            if not did or did in seen or cid not in claims:
                raise ValueError("requires unique id and existing claim_id")
            seen.add(did)
            if item.get("operation") != "subtract" or len(item.get("operands", [])) != 2:
                raise ValueError("only subtract with exactly two operands is supported")
            operands, units, eids = [], [], []
            for operand in item["operands"]:
                eid = operand.get("evidence_id")
                if eid not in claims[cid].get("evidence_ids", []) or eid not in evidence:
                    raise ValueError("operand evidence is not bound to the claim")
                context, token = operand.get("context_quote", ""), operand.get("text", "")
                if not context or normalize(context) not in normalize(evidence[eid].get("quote", "")):
                    raise ValueError("operand context not found in cited evidence")
                if not token or not re.search(r"(?<![\d.])" + re.escape(token) + r"(?![\d.])", context):
                    raise ValueError("operand quantity not found in cited context")
                number, _ = quantity(token, operand.get("unit"))
                operands.append(number)
                units.append(operand["unit"])
                eids.append(eid)
            if units[0] != units[1]:
                raise ValueError("operands must have identical units")
            unit = "percentage_points" if units[0] == "percent" else units[0]
            result = item.get("result", {})
            if result.get("unit") != unit:
                raise ValueError("result unit mismatch; percent subtraction yields percentage_points")
            value, token = quantity(result.get("text"), unit)
            expected = operands[0] - operands[1]
            if value != expected:
                raise ValueError("claimed result differs from exact decimal subtraction")
            if result["text"] not in claims[cid].get("text", "") or not item.get("interpretation"):
                raise ValueError("derived result must appear with unit in claim and have interpretation")
            allowed.setdefault(cid, set()).add(token)
            computed.append({"id": did, "claim_id": cid, "operation": "subtract", "value": str(expected), "unit": unit, "evidence_ids": eids})
        except (ValueError, TypeError, KeyError, InvalidOperation) as exc:
            errors.append(str(did) + ": invalid derivation: " + str(exc))
    return allowed, computed


def edit_parts(ledger, input_root, work):
    edit = ledger.get("edit")
    if not edit:
        return None
    original = safe_path(edit.get("source_path"), [Path(input_root), Path(work)])
    data = original.read_bytes()
    if sha(original) != edit.get("original_sha256"):
        raise ValueError("Protected edit source hash mismatch")
    start, end = edit.get("start_byte"), edit.get("end_byte")
    if type(start) is not int or type(end) is not int or not 0 <= start <= end <= len(data):
        raise ValueError("Edit byte range out of bounds")
    for part in (data[:start], data[start:end], data[end:]):
        part.decode("utf-8")  # Reject ranges splitting multibyte characters.
    return original, data[:start], data[end:]


def input_snapshot(report, ledger, work, input_root, errors, case_path=None):
    context_path = Path(work) / "input-context.json"
    if not context_path.is_file():
        errors.append("Missing prepared input context; run prepare with actual case and task")
        return {}
    context = read_json(context_path)
    snapshot = {"sources": report["source_files"], "inputs": {}}
    for key in ("case", "task"):
        path = Path(context[key]["path"])
        if not path.is_file():
            errors.append("Prepared " + key + " input is missing")
            continue
        snapshot["inputs"][key] = {"path": str(path.resolve()), "sha256": sha(path)}
        if context[key]["sha256"] != sha(path):
            errors.append(key + " changed since prepare; reread and prepare again")
    if case_path and Path(case_path).resolve() != Path(context["case"]["path"]).resolve():
        errors.append("Final case differs from prepared input; prepare and review this case")
    scope = ledger.get("task_scope")
    if scope and "task" in snapshot["inputs"]:
        task = Path(context["task"]["path"]).read_text(encoding="utf-8-sig")
        if normalize(scope.get("instruction_quote", "")) not in normalize(task):
            errors.append("task_scope instruction_quote not found in actual task")
    if ledger.get("edit"):
        try:
            original, _, _ = edit_parts(ledger, input_root, work)
            snapshot["edit_source"] = {"path": str(original), "sha256": sha(original)}
        except (ValueError, OSError, UnicodeError) as exc:
            errors.append(str(exc))
    return snapshot


def audit(ledger, input_root, work):
    errors, warnings = [], []
    roots = [Path(input_root), Path(work)]
    if not isinstance(ledger, dict):
        raise ValueError("Ledger must be an object")
    sources = records(ledger, "sources", errors)
    evidence = records(ledger, "evidence", errors)
    claims = records(ledger, "claims", errors)
    required = required_sections(ledger, errors)
    verified, source_text = {}, {}
    if not ledger.get("case_id"):
        errors.append("Missing case_id")
    if ledger.get("citation_style", "numeric") not in ("numeric", "author-year", "source-key"):
        errors.append("Unsupported citation_style; apply exact style manually and record uncertainty")
    if set(required) & {"background", "related_work", "gap"} and not any(s.get("kind") == "literature" for s in sources.values()):
        errors.append("Empty literature library")
    for sid, source in sources.items():
        if source.get("kind") not in ("literature", "own_work"):
            errors.append(sid + ": invalid source kind")
        if source.get("kind") == "literature":
            for key in ("title", "authors", "year", "venue"):
                if not source.get(key):
                    warnings.append(sid + ": missing metadata " + key)
            if not isinstance(source.get("authors"), list):
                errors.append(sid + ": authors must be an array")
        try:
            original = safe_path(source.get("path"), roots)
            verified[sid] = {"path": str(original), "sha256": sha(original)}
            text_path = original
            if source.get("extracted_path"):
                text_path = safe_path(source["extracted_path"], roots)
                if source.get("original_sha256") != verified[sid]["sha256"]:
                    errors.append(sid + ": extracted source original hash mismatch")
                if not source.get("extraction_method") or source.get("extraction_verified") is not True:
                    warnings.append(sid + ": extraction needs original-page verification")
                verified[sid].update(extracted_path=str(text_path), extracted_sha256=sha(text_path))
            source_text[sid] = text_path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError, ValueError) as exc:
            errors.append(sid + ": " + str(exc))
    for eid, item in evidence.items():
        sid = item.get("source_id")
        if sid not in sources:
            errors.append(eid + ": unknown source_id")
            continue
        quote = item.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            errors.append(eid + ": empty quote")
            continue
        if not item.get("locator"):
            errors.append(eid + ": missing locator")
        if sid in source_text:
            candidate = source_text[sid]
            if "start_line" in item or "end_line" in item:
                lines = candidate.splitlines()
                start, end = item.get("start_line"), item.get("end_line")
                if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(lines):
                    errors.append(eid + ": line range out of bounds")
                    continue
                candidate = "\n".join(lines[start - 1:end])
            if normalize(quote) not in normalize(candidate):
                errors.append(eid + ": quote not found at declared source location")
    derived_tokens, derivations = check_derivations(ledger, evidence, claims, errors)
    used_sources = set()
    for cid, claim in claims.items():
        if not isinstance(claim.get("text"), str) or not claim["text"].strip():
            errors.append(cid + ": empty claim text")
        if claim.get("kind") not in ("fact", "author_judgment"):
            errors.append(cid + ": invalid claim kind")
        ids = claim.get("evidence_ids", [])
        if not isinstance(ids, list) or not ids:
            errors.append(cid + ": missing evidence")
            ids = []
        quotes = []
        for eid in ids:
            if eid not in evidence:
                errors.append(cid + ": unknown evidence " + str(eid))
            else:
                used_sources.add(evidence[eid].get("source_id"))
                quotes.append(evidence[eid].get("quote", ""))
        review = claim.get("review", {})
        if review.get("verdict") != "supported" or not review.get("reason"):
            warnings.append(cid + ": host semantic review incomplete or uncertain")
        numbers = set(NUMBER.findall(claim.get("text", "")))
        missing = numbers - set(NUMBER.findall(" ".join(quotes))) - derived_tokens.get(cid, set())
        if missing:
            warnings.append(cid + ": numeric tokens absent from its evidence: " + ", ".join(sorted(missing)))
    for sid, source in sources.items():
        if source.get("required") and sid not in used_sources:
            errors.append(sid + ": required source not cited")
    groups = ledger.get("groups", [])
    grouped = set()
    if "related_work" in required and not groups:
        errors.append("Related work has no comparison groups")
    for group in groups:
        if not group.get("basis") or not group.get("comparison"):
            errors.append("Group lacks comparison basis/content")
        for sid in group.get("source_ids", []):
            if sid not in sources or sources[sid].get("kind") != "literature":
                errors.append("Group references unknown/non-literature source: " + str(sid))
            grouped.add(sid)
    for sid in used_sources:
        if "related_work" in required and sid in sources and sources[sid].get("kind") == "literature" and sid not in grouped:
            errors.append(str(sid) + ": cited literature missing from grouping")
    section_claims = {}
    used_claims = set()
    for section in ledger.get("sections", []):
        key = section.get("key")
        if key not in required:
            errors.append("Section outside requested task_scope: " + str(key))
        if key in section_claims:
            errors.append("Duplicate section: " + str(key))
        section_claims[key] = section.get("claim_ids", [])
        for cid in section.get("claim_ids", []):
            if cid not in claims:
                errors.append("Section references unknown claim: " + str(cid))
            used_claims.add(cid)
    for key in required:
        if not section_claims.get(key):
            errors.append("Missing/empty section: " + key)
    for cid in claims:
        if cid not in used_claims:
            warnings.append(cid + ": claim not used in manuscript")
    presentation = ledger.get("presentation", {})
    paragraphs = presentation.get("paragraphs")
    if paragraphs is not None:
        if not isinstance(paragraphs, list) or not paragraphs or any(not isinstance(p, list) or not p for p in paragraphs):
            errors.append("presentation.paragraphs must contain nonempty claim-id arrays")
        else:
            flat = [cid for block in paragraphs for cid in block]
            if set(flat) != used_claims or len(flat) != len(set(flat)):
                errors.append("presentation.paragraphs must include each used claim exactly once")
    if presentation.get("bibliography", "inline") not in ("inline", "sidecar"):
        errors.append("presentation.bibliography must be inline or sidecar")
    for sid, label in presentation.get("citation_labels", {}).items():
        if sid not in sources or not isinstance(label, str) or not label.strip() or "\n" in label:
            errors.append("citation_labels requires known source IDs and nonempty single-line labels")
    if ledger.get("edit"):
        try:
            edit_parts(ledger, input_root, work)
        except (ValueError, OSError, UnicodeError) as exc:
            errors.append(str(exc))
        if not ledger.get("task_scope"):
            errors.append("Protected edit requires explicit task_scope")
    gap_ids = set()
    for gap in ledger.get("gaps", []):
        cid = gap.get("claim_id")
        gap_ids.add(cid)
        premises = gap.get("premise_claim_ids", [])
        if cid not in claims or not premises or not gap.get("reasoning"):
            errors.append("Gap lacks valid claim, premises or reasoning")
        for pid in premises:
            if pid == cid or pid not in claims:
                errors.append("Gap premise is unknown or circular: " + str(pid))
            elif claims[pid].get("review", {}).get("verdict") != "supported":
                errors.append("Gap premise is not supported: " + str(pid))
            elif not any(sources.get(evidence.get(e, {}).get("source_id"), {}).get("kind") == "literature"
                         for e in claims[pid].get("evidence_ids", [])):
                errors.append("Gap premise lacks literature evidence: " + str(pid))
    for cid in section_claims.get("gap", []):
        if cid not in gap_ids:
            errors.append(str(cid) + ": gap lacks premise trace")
    contribution_ids = set()
    for contribution in ledger.get("contributions", []):
        cid = contribution.get("claim_id")
        contribution_ids.add(cid)
        own = contribution.get("own_evidence_ids", [])
        if cid not in claims or not own or not contribution.get("scope"):
            errors.append("Contribution lacks claim, own evidence or scope")
        for eid in own:
            sid = evidence.get(eid, {}).get("source_id")
            if sources.get(sid, {}).get("kind") != "own_work":
                errors.append(str(cid) + ": contribution supported only by external/missing evidence")
            if eid not in claims.get(cid, {}).get("evidence_ids", []):
                errors.append(str(cid) + ": own evidence is not bound to contribution claim")
    for cid in section_claims.get("contributions", []):
        if cid not in contribution_ids:
            errors.append(str(cid) + ": contribution lacks own-work trace")
    for limitation in ledger.get("limitations", []):
        cid = limitation.get("claim_id")
        claim = claims.get(cid, {})
        eids = limitation.get("evidence_ids", [])
        disclosed = limitation.get("disclosed_text", "")
        if cid not in used_claims or not eids or not disclosed or disclosed not in claim.get("text", "") or not limitation.get("reason"):
            errors.append("Nonblocking limitation must be evidence-backed and disclosed in a used claim")
        if any(eid not in evidence or eid not in claim.get("evidence_ids", []) for eid in eids):
            errors.append("Nonblocking limitation lacks bound source evidence")
    if ledger.get("uncertainty"):
        warnings.append("Ledger contains unresolved uncertainty")
    if not ledger.get("changes"):
        warnings.append("Missing change records")
    return {"errors": errors, "warnings": warnings, "source_files": verified, "derivations": derivations,
            "status": "partial" if errors or warnings else "complete",
            "scope": "Mechanical provenance checks plus host-declared semantic reviews; not independent scientific verification"}


def render(ledger, references_only=False):
    sources = {s["id"]: s for s in ledger.get("sources", [])}
    evidence = {e["id"]: e for e in ledger.get("evidence", [])}
    claims = {c["id"]: c for c in ledger.get("claims", [])}
    presentation = ledger.get("presentation", {})
    numbered, lines, rendered_claims = {}, [], {}
    if presentation.get("include_title", True):
        lines.extend(["# " + ledger.get("title", "Draft"), ""])
    style = ledger.get("citation_style", "numeric")
    for section in ledger.get("sections", []):
        if presentation.get("headings", True):
            lines.extend(["## " + section.get("title", section.get("key", "Section")), ""])
        for cid in section.get("claim_ids", []):
            claim = claims.get(cid, {})
            cited = []
            for eid in claim.get("evidence_ids", []):
                sid = evidence.get(eid, {}).get("source_id")
                if sid in sources and sid not in cited:
                    cited.append(sid)
                    numbered.setdefault(sid, len(numbered) + 1)
            markers = []
            for sid in cited:
                src = sources[sid]
                if sid in presentation.get("citation_labels", {}):
                    markers.append(presentation["citation_labels"][sid])
                elif style == "author-year":
                    authors = src.get("authors") or ["Author unknown"]
                    author = "; ".join(authors)
                    markers.append("(" + author + ", " + str(src.get("year", "n.d.")) + ")")
                elif style == "source-key":
                    markers.append("[@" + sid + "]")
                else:
                    markers.append("[" + str(numbered[sid]) + "]")
            rendered_claims[cid] = claim.get("text", "[UNRESOLVED CLAIM " + cid + "]") + " " + " ".join(markers)
            lines.extend([rendered_claims[cid], ""])
    if presentation.get("paragraphs"):
        lines = ["# " + ledger.get("title", "Draft"), ""] if presentation.get("include_title", True) else []
        for paragraph in presentation["paragraphs"]:
            lines.extend([" ".join(rendered_claims.get(cid, "[UNRESOLVED CLAIM]") for cid in paragraph), ""])
    refs = ["## " + ("参考文献与本研究材料" if ledger.get("language") == "zh" else "References and study materials"), ""]
    for sid, num in numbered.items():
        src = sources[sid]
        authors = "; ".join(src.get("authors") or ["Author unknown"])
        entry = f"{authors}. ({src.get('year', 'n.d.')}). {src.get('title', '[title missing]')}. {src.get('venue', '[venue missing]')}."
        if src.get("url"):
            entry += " " + src["url"]
        label = presentation.get("citation_labels", {}).get(sid, "[@" + sid + "]" if style == "source-key" else f"[{num}]")
        refs.append(f"{label} {entry} (source: {sid})")
    if references_only:
        return "\n".join(refs).rstrip() + "\n"
    if presentation.get("bibliography", "inline") == "inline":
        lines.extend(refs)
    if ledger.get("uncertainty") and not presentation.get("paragraphs") and not ledger.get("edit"):
        lines.extend(["", "## 待确认 / Uncertainty", ""])
        lines.extend("- " + str(item) for item in ledger["uncertainty"])
    return "\n".join(lines).rstrip() + "\n"


SCHEMA_KEYS = {"type", "properties", "required", "items", "enum", "const", "additionalProperties", "minItems", "minLength", "minimum", "maximum"}
ANNOTATION_KEYS = {"title", "description", "$schema", "$id", "$comment", "examples", "default"}


def contract_check(contract, result):
    errors, manual = [], []
    def validate(schema, value, path):
        if not isinstance(schema, dict):
            manual.append(path + ": non-object schema requires manual validation")
            return
        for keyword in schema.keys() - SCHEMA_KEYS - ANNOTATION_KEYS:
            manual.append(path + ": unsupported schema keyword " + keyword)
        typ = schema.get("type")
        types = typ if isinstance(typ, list) else [typ]
        def matches(t):
            return {"object": isinstance(value, dict), "array": isinstance(value, list),
                    "string": isinstance(value, str), "integer": type(value) is int,
                    "number": type(value) in (int, float), "boolean": type(value) is bool,
                    "null": value is None}.get(t, False)
        if typ and not any(matches(t) for t in types):
            errors.append(path + ": type mismatch")
            return
        if "enum" in schema and value not in schema["enum"]:
            errors.append(path + ": value outside enum")
        if "const" in schema and value != schema["const"]:
            errors.append(path + ": const mismatch")
        if isinstance(value, dict):
            properties = schema.get("properties", {})
            for key in schema.get("required", []):
                if key not in value:
                    errors.append(path + ": missing required " + key)
            for key, sub in properties.items():
                if key in value:
                    validate(sub, value[key], path + "." + key)
            extra = value.keys() - properties.keys()
            if schema.get("additionalProperties") is False and extra:
                errors.append(path + ": extra fields " + ", ".join(sorted(extra)))
            elif isinstance(schema.get("additionalProperties"), dict):
                for key in extra:
                    validate(schema["additionalProperties"], value[key], path + "." + key)
        if isinstance(value, list):
            if len(value) < schema.get("minItems", 0):
                errors.append(path + ": too few items")
            if "items" in schema:
                for index, item in enumerate(value):
                    validate(schema["items"], item, f"{path}[{index}]")
        if isinstance(value, str) and len(value) < schema.get("minLength", 0):
            errors.append(path + ": string too short")
        if type(value) in (int, float):
            if "minimum" in schema and value < schema["minimum"]:
                errors.append(path + ": below minimum")
            if "maximum" in schema and value > schema["maximum"]:
                errors.append(path + ": above maximum")
    if contract is None:
        pass
    elif isinstance(contract, dict) and any(k in contract for k in ("properties", "type", "$schema", "required")):
        validate(contract, result, "result")
    elif isinstance(contract, dict):
        for key in contract:
            if key not in result:
                errors.append("Missing contract field: " + key)
        manual.append("Description-mapping contract: only field presence checked; inspect semantics manually")
    elif isinstance(contract, list) and all(isinstance(k, str) for k in contract):
        for key in contract:
            if key not in result:
                errors.append("Missing contract field: " + key)
    else:
        manual.append("Unknown/prose output_contract requires manual mapping")
    return {"errors": errors, "manual_checks": manual, "verified": not errors and not manual}


def prepare(args):
    case = read_json(args.case)
    if not isinstance(case, dict) or "case_id" not in case:
        raise ValueError("Original case must be an object containing case_id")
    work, out = Path(args.work), Path(args.output)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    save_json(work / "original-case.json", case)
    task = Path(args.task).read_text(encoding="utf-8-sig")
    text_write(work / "original-task.md", task)
    save_json(work / "input-context.json", {
        "case": {"path": str(Path(args.case).resolve()), "sha256": sha(args.case)},
        "task": {"path": str(Path(args.task).resolve()), "sha256": sha(args.task)}})
    inventory = []
    for path in sorted(Path(args.case).resolve().parent.rglob("*")):
        if path.is_file() and not path.is_symlink() and not path.resolve().is_relative_to(work.resolve()) and not path.resolve().is_relative_to(out.resolve()):
            inventory.append({"path": str(path), "bytes": path.stat().st_size, "sha256": sha(path)})
    save_json(work / "input-inventory.json", inventory)
    partial = {"case_id": case["case_id"], "status": "partial", "main_result": None,
               "sources": [], "uncertainty": ["Materials not yet analyzed; original contract still needs mapping"],
               "changes": [], "output_contract": case.get("output_contract")}
    # Keep earlier real work on repeated prepare calls.
    if not (out / "result.json").exists():
        save_json(out / "result.json", partial)
    save_json(out / "execution-status.json", {"status": "partial", "reason": "Preparation checkpoint only"})
    return 0


def build(args):
    ledger = read_json(args.ledger)
    report = audit(ledger, args.input_root, args.work)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    draft = render(ledger)
    edit = edit_parts(ledger, args.input_root, args.work)
    if edit:
        original, prefix, suffix = edit
        (out / "manuscript.md").write_bytes(prefix + draft.encode("utf-8") + suffix)
        draft = (out / "manuscript.md").read_bytes().decode("utf-8")
    else:
        text_write(out / "manuscript.md", draft)
    text_write(out / "references.md", render(ledger, references_only=True))
    snapshot = input_snapshot(report, ledger, args.work, args.input_root, report["errors"])
    report["status"] = "partial" if report["errors"] or report["warnings"] else "complete"
    save_json(out / "evidence.json", ledger)
    save_json(out / "audit.json", report)
    before = Path(args.work) / "before.md"
    old = edit[0].read_bytes().decode("utf-8") if edit else (before.read_text(encoding="utf-8-sig") if before.exists() else "")
    diff = "".join(difflib.unified_diff(old.splitlines(keepends=True), draft.splitlines(keepends=True), fromfile="before.md", tofile="manuscript.md"))
    text_write(out / "changes.diff", diff)
    save_json(Path(args.work) / "final-review-template.json", {
        "manuscript_sha256": sha(out / "manuscript.md"),
        "ledger_sha256": sha(args.ledger),
        "input_snapshot": snapshot,
        "semantic_verified": False, "language_format_verified": False,
        "reviewer": "", "reason": "", "artifact_paths": ["manuscript.md", "evidence.json"]})
    save_json(out / "execution-status.json", {"status": "partial", "reason": "Draft and audit saved; original output contract not finalized"})
    return 2 if report["errors"] or report["warnings"] else 0


def finalize(args):
    # Do not render again: the host may have applied exact journal style to the draft.
    ledger, case, native = read_json(args.ledger), read_json(args.case), read_json(args.native)
    if not isinstance(native, dict):
        raise ValueError("Native result must be an object")
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    report = audit(ledger, args.input_root, args.work)
    check = contract_check(case.get("output_contract"), native)
    if native.get("case_id") != case.get("case_id") or ledger.get("case_id") != case.get("case_id"):
        check["errors"].append("case_id must equal original input in ledger and native result")
        check["verified"] = False
    manuscript = out / "manuscript.md"
    if not manuscript.is_file():
        report["errors"].append("Editable manuscript artifact missing; run build first")
    elif not manuscript.read_text(encoding="utf-8-sig").strip():
        report["errors"].append("Editable manuscript is empty")
    review_path = Path(args.review) if args.review else Path(args.work) / "final-review.json"
    review = read_json(review_path) if review_path.is_file() else {}
    if not review.get("reviewer") or not review.get("reason") or review.get("semantic_verified") is not True or review.get("language_format_verified") is not True:
        report["errors"].append("Missing final host review of scientific meaning, language and target format")
    if manuscript.is_file() and review.get("manuscript_sha256") != sha(manuscript):
        report["errors"].append("Final manuscript hash does not match reviewed version")
    if review.get("ledger_sha256") != sha(args.ledger):
        report["errors"].append("Final evidence ledger hash does not match reviewed version")
    snapshot = input_snapshot(report, ledger, args.work, args.input_root, report["errors"], args.case)
    if review.get("input_snapshot") != snapshot:
        report["errors"].append("Reviewed input snapshot changed: reread sources, extractions, case and task before reviewing again")
    if ledger.get("edit") and manuscript.is_file():
        try:
            _, prefix, suffix = edit_parts(ledger, args.input_root, args.work)
            actual_bytes = manuscript.read_bytes()
            if len(actual_bytes) < len(prefix) + len(suffix) or not actual_bytes.startswith(prefix) or not actual_bytes.endswith(suffix):
                report["errors"].append("Protected bytes outside edit range changed")
        except (ValueError, OSError, UnicodeError) as exc:
            report["errors"].append(str(exc))
    for path in review.get("artifact_paths", []):
        try:
            safe_path(path, [out])
        except ValueError:
            report["errors"].append("Reviewed artifact path missing or outside output: " + str(path))
    # Description contracts can be explicitly reviewed by the host; unsupported schema
    # keywords still require a real schema validator, not this attestation.
    contract = case.get("output_contract")
    description_contract = isinstance(contract, str) or (isinstance(contract, dict) and not any(k in contract for k in ("properties", "type", "$schema", "required")))
    if description_contract and check["manual_checks"]:
        manual = review.get("contract_review", {})
        digest = hashlib.sha256(json.dumps(contract, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        obligations = manual.get("obligations", [])
        if manual.get("contract_sha256") == digest and manual.get("native_sha256") == sha(args.native) and obligations and all(
            isinstance(x, dict) and x.get("requirement") and x.get("reason") and x.get("output_field") in native for x in obligations
        ) and set(manual.get("reviewed_fields", [])) == set(native):
            check["manual_checks"] = []
            check["verified"] = not check["errors"]
            check["verification_method"] = "Host attestation bound to contract, native JSON and all fields; not machine semantic validation"
        else:
            check["manual_checks"].append("Provide hash-bound contract_review obligations and reviewed_fields for descriptive contract")
    if manuscript.is_file():
        before = Path(args.work) / "before.md"
        edit = edit_parts(ledger, args.input_root, args.work) if ledger.get("edit") else None
        old = edit[0].read_bytes().decode("utf-8") if edit else (before.read_text(encoding="utf-8-sig") if before.exists() else "")
        actual = manuscript.read_text(encoding="utf-8-sig")
        text_write(out / "changes.diff", "".join(difflib.unified_diff(old.splitlines(keepends=True), actual.splitlines(keepends=True), fromfile="before.md", tofile="manuscript.md")))
    status = "partial" if report["errors"] or report["warnings"] or not check["verified"] else "complete"
    native_status = str(native.get("status", "")).lower()
    partial_statuses = {"partial", "incomplete", "needs_review", "needs_input", "blocked"}
    failed_statuses = {"failed", "failure", "error"}
    if native_status in partial_statuses:
        status = "partial"
    if native_status in failed_statuses:
        status = "failed"
    if status != "complete" and native_status and native_status not in partial_statuses | failed_statuses:
        check["errors"].append("Native status may claim success despite incomplete audit/contract")
        check["verified"] = False
        # Save rejected native and replace any stale success from a previous run.
        save_json(out / "rejected-native-result.json", native)
        prior = out / "result.json"
        if prior.is_file():
            save_json(out / "previous-result.json", read_json(prior))
        safe_result = copy.deepcopy(native)
        schema = case.get("output_contract")
        allowed = schema.get("properties", {}).get("status", {}).get("enum") if isinstance(schema, dict) else None
        candidates = ("partial", "incomplete", "needs_review", "needs_input", "blocked", "failed", "failure", "error")
        safe_result["status"] = next((s for s in candidates if allowed is None or s in allowed), None)
        if safe_result["status"] is None:
            check["errors"].append("Contract provides no non-success status; result.status=null explicitly remains contract-invalid; inspect execution-status.json")
        save_json(out / "result.json", safe_result)
    else:
        save_json(out / "result.json", copy.deepcopy(native))
    report["status"] = status
    save_json(out / "audit.json", report)
    save_json(out / "contract-check.json", check)
    save_json(out / "evidence.json", ledger)
    save_json(out / "final-review.json", review)
    save_json(out / "execution-status.json", {"status": status, "contract_verified": check["verified"],
              "uncertainty": ledger.get("uncertainty", []), "limitations": ledger.get("limitations", []), "changes": ledger.get("changes", [])})
    return 0 if status == "complete" else 2


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "build", "finalize"):
        command = sub.add_parser(name)
        command.add_argument("--work", default="/app/work")
        command.add_argument("--output", default="/app/output")
        if name != "build":
            command.add_argument("--case", default="/input/case.json")
        if name == "prepare":
            command.add_argument("--task", default="/input/task.md")
        else:
            command.add_argument("--ledger", required=True)
            command.add_argument("--input-root", default="/input")
        if name == "finalize":
            command.add_argument("--native", required=True)
            command.add_argument("--review", help="Host review JSON; defaults to work/final-review.json")
    args = parser.parse_args(argv)
    try:
        result = {"prepare": prepare, "build": build, "finalize": finalize}[args.command](args)
        print(json.dumps({"command": args.command, "exit_code": result, "output": args.output}))
        return result
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        Path(args.output).mkdir(parents=True, exist_ok=True)
        save_json(Path(args.output) / "execution-status.json", {"status": "failed", "error": str(exc)})
        print("Failed: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
