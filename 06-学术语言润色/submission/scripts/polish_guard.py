#!/usr/bin/env python3
"""Exact-span academic revision audit. Python >=3.11, standard library only."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys

VERSION = "0.2.0"
MAX_CHARS = 400_000
CATEGORIES = {"grammar", "terminology", "register", "clarity", "punctuation", "translation", "unchanged"}
PROTECTED = re.compile(
    r"```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\r\n]+`|"
    r"\$\$[\s\S]*?\$\$|(?<!\\)\$(?:\\.|[^$\r\n])+\$|"
    r"\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]|"
    r"\\begin\{(?:equation\*?|align\*?|gather\*?|verbatim)\}[\s\S]*?\\end\{[^}]+\}|"
    r"\\(?:cite\w*|ref|eqref|label|url)\*?(?:\[[^\]]*\])*\{[^{}]*\}|"
    r"\[(?:\d+(?:\s*[,;–—-]\s*\d+)*)\]|\[@[^\]]+\]|\[\^[^\]\r\n]+\]|"
    r"(?<=\])\([^\)\r\n]*\)|(?<=\])\[[^\]\r\n]*\]|"
    r"\([^()\r\n]*\b(?:19|20)\d{2}[a-z]?[^()\r\n]*\)|"
    r"https?://[^\s<>]+|10\.\d{4,9}/[^\s<>]+|"
    r"(?:\b(?:Fig\.?|Figure|Table|Eq\.?|Equation|Section)\s*\d+[A-Za-z]?|[图表式]\s*\d+[A-Za-z]?)",
    re.IGNORECASE,
)
UNIT_ATOM = r"(?:%|‰|°[CF]|min|h|day|week|year|[YZEPTGMkhdcmunpfazyμµ]?(?:mol|Hz|Pa|Da|g|m|L|l|s|K|V|W|J|N|A)|bp|rpm|IU|M)(?:\^?[-−+]?\d+|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+)?"
UNIT = UNIT_ATOM + r"(?:[ \t]*[/·⋅][ \t]*" + UNIT_ATOM + r"|[ \t]+" + UNIT_ATOM + r"|\." + UNIT_ATOM + r")*"
NUMBERS = re.compile(r"(?<![A-Za-z0-9_])[-+−]?\d+(?:[.,]\d+)*(?:[eE][-+]?\d+)?(?:[ \t]*" + UNIT + r"(?![A-Za-z]))?")
SENSITIVE = re.compile(r"\b(?:may|might|could|can|must|shall|will|would|should|possibly|probably|likely|unlikely|always|never|all|every|some|only|not|no|without|significantly|significant|correlat\w*|associat\w*|caus\w*|prove\w*|if|unless)\b|可能|或许|必然|一定|所有|部分|仅|不|未|无|显著|相关|因果|导致|证明|如果|除非", re.I)
ABBREVIATION = re.compile(r"\b(?:e\.g\.|i\.e\.|et al\.|Fig\.|Eq\.|Dr\.|Mr\.|Mrs\.|vs\.|cf\.)|\b[A-Z]\.(?=\s*[A-Z]\.)", re.I)
# Known lexical distinctions only: this is deliberately not a semantic classifier.
# Longer expressions come before their component words (e.g. "no less than").
CLAIM_RULES = [
    (r"\b(?:no less than|not less than|no lower than|not lower than|at least)\b|不少于|不低于|不小于|至少", ("bound_ge",)),
    (r"\b(?:no more than|not more than|no higher than|not higher than|at most)\b|不超过|不高于|不大于|至多|最多", ("bound_le",)),
    (r"\b(?:less than|fewer than|lower than)\b|\b(?:below|under)\b(?=[ \t]+[-+−]?(?:\d|\.\d))|低于|小于|少于", ("bound_lt",)),
    (r"\b(?:more than|greater than|higher than)\b|\b(?:above|over)\b(?=[ \t]+[-+−]?(?:\d|\.\d))|高于|大于|超过", ("bound_gt",)),
    (r"\b(?:non-significant|nonsignificant|insignificant)\b", ("negation", "significance")),
    (r"\b(?:unlikely|improbable)\b|不太可能", ("unlikely",)),
    (r"\b(?:likely|probably|probable)\b|很可能|极有可能", ("probable",)),
    (r"\b(?:may|might|possibly|perhaps|potentially)\b|可能|或许|也许", ("possible",)),
    (r"\b(?:will|shall|must|certainly|definitely|necessarily)\b|必然|必定|一定|肯定", ("certain",)),
    (r"\b(?:not|no|never|without|neither|nor|cannot)\b|n['’]t\b|并非|没有|并不|未能|未曾|不|未|无", ("negation",)),
    (r"\b(?:associat(?:ed|ion|ions|es|e)|correlat(?:ed|ion|ions|es|e))\b|相关|关联", ("association",)),
    (r"\b(?:caus(?:e|es|ed|ing|al|ation|ality)|leads? to|led to|results? in|resulted in|due to)\b|因果|导致|引起|造成", ("causation",)),
    (r"\b(?:prove|proves|proved|proven|demonstrate|demonstrates|demonstrated)\b|证明|证实", ("assertive_evidence",)),
    (r"\b(?:suggest|suggests|suggested)\b|提示", ("tentative_evidence",)),
    (r"\b(?:significant|significantly)\b|显著", ("significance",)),
    (r"\b(?:all|every|each)\b|所有|全部|每个", ("universal",)),
    (r"\b(?:some|several)\b|部分|一些", ("subset",)),
    (r"\b(?:only|solely|exclusively)\b|只有|仅仅|仅", ("exclusive",)),
    (r"\bunless\b|除非", ("condition_exception",)),
    (r"\bif\b|如果|若", ("condition",)),
    (r"\b(?:always|can|could|would|should)\b", None),
]
CLAIMS = re.compile("|".join(f"(?P<c{i}>{pattern})" for i, (pattern, _) in enumerate(CLAIM_RULES)), re.I)
COMPARATORS = re.compile(r"(?:<=|>=|!=|==|≤|≥|≠|<|>|=|±)(?=[ \t]*(?:[-+−]?(?:\d|\.\d)|[A-Za-zα-ωΑ-Ω]))")
COMPARISON_CANONICAL = {"≤": "<=", "≥": ">=", "≠": "!=", "==": "="}


class InputError(ValueError):
    pass


def read_text(path: Path) -> str:
    return path.read_bytes().decode("utf-8-sig", errors="strict")


def write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(value)


def read_json(path: Path):
    return json.loads(read_text(path))


def write_json(path: Path, value) -> None:
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def require(condition, message):
    if not condition:
        raise InputError(message)


def prose_mask(text):
    """Keep offsets/newlines while hiding code, math and citation contents."""
    chars = list(text)
    for match in PROTECTED.finditer(text):
        chars[match.start():match.end()] = [c if c in "\r\n" else " " for c in match.group()]
    return "".join(chars)


def claim_signature(text):
    result = []
    for match in CLAIMS.finditer(prose_mask(text)):
        labels = CLAIM_RULES[int(match.lastgroup[1:])][1]
        result.extend(labels if labels is not None else (match.group().casefold(),))
    return result


def structure_signature(text):
    """Basic Markdown and segment boundaries; not a full CommonMark parser."""
    prose = prose_mask(text)
    blocks = []
    for line in prose.splitlines():
        quote = re.match(r"^[ \t]*(?:>[ \t]?)+", line)
        content = line[quote.end():] if quote else line
        marker = re.match(r"^[ \t]*(?:#{1,6}(?:[ \t]+|$)|(?:[-+*]|\d+[.)])[ \t]+(?:\[[ xX]\][ \t]+)?)", content)
        rule = re.fullmatch(r"[ \t]*(?:={3,}|-{3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})[ \t]*", content)
        pipes = len(re.findall(r"(?<!\\)\|", content))
        blocks.append((quote.group() if quote else "", marker.group() if marker else "", rule.group() if rule else "", pipes))
    # Preserve boundary whitespace exactly; stripping it can merge neighboring units.
    return {"blocks": blocks, "newlines": re.findall(r"\r\n|\r|\n", text),
            "leading": re.match(r"\s*", text).group(), "trailing": re.search(r"\s*$", text).group(),
            "emphasis": re.findall(r"(?<![\w\\])(?:\*\*|__|~~|\*|_)(?=\S)|(?<=\S)(?:\*\*|__|~~|\*|_)(?!\w)", prose)}


def protected(text: str, literals=()) -> list[dict]:
    matches = [(m.start(), m.end(), m.group(), "markup_or_reference") for m in PROTECTED.finditer(text)]
    matches += [(m.start(), m.end(), m.group(), "number_or_unit") for m in NUMBERS.finditer(text)]
    matches += [(m.start(), m.end(), m.group(), "comparison") for m in COMPARATORS.finditer(prose_mask(text))]
    for literal in literals:
        matches += [(m.start(), m.end(), m.group(), "literal") for m in re.finditer(re.escape(literal), text)]
    return [{"start": a, "end": b, "text": t, "kind": k} for a, b, t, k in sorted(matches)]


def signature(text: str, literals=()):
    # Per-kind ordered sequences detect reorderings, not just set equality.
    spans = protected(text, literals)
    return {kind: [COMPARISON_CANONICAL.get(x["text"], x["text"]) if kind == "comparison" else x["text"]
                   for x in spans if x["kind"] == kind]
            for kind in ("markup_or_reference", "number_or_unit", "comparison", "literal")}


def split_units(text: str) -> list[dict]:
    """Lossless conservative segments. Abbreviations/math/citations suppress boundaries."""
    mask = bytearray(len(text))
    for m in list(PROTECTED.finditer(text)) + list(ABBREVIATION.finditer(text)):
        mask[m.start():m.end()] = b"\x01" * (m.end() - m.start())
    cuts = [0]
    for match in re.finditer(r"[.!?。！？]+[\"'”’）)]*(?:[ \t]+|(?=[\r\n])|$)|[。！？]+|\r?\n", text):
        if mask[match.start()]:
            continue
        pos = match.start()
        if text[pos] == "." and pos and pos + 1 < len(text) and text[pos - 1].isdigit() and text[pos + 1].isdigit():
            continue
        cuts.append(match.end())
    if cuts[-1] != len(text):
        cuts.append(len(text))
    units = []
    for start, end in zip(cuts, cuts[1:]):
        if start == end:
            continue
        units.append({"id": f"s{len(units)+1:05d}", "start": start, "end": end,
                      "line": text.count("\n", 0, start) + 1, "text": text[start:end],
                      "requires_review": bool(text[start:end].strip())})
    return units


def term_pattern(term: str):
    left = r"(?<![A-Za-z0-9_])" if term[0].isascii() and term[0].isalnum() else ""
    right = r"(?![A-Za-z0-9_])" if term[-1].isascii() and term[-1].isalnum() else ""
    return re.compile(left + re.escape(term) + right)


def validate_glossary(glossary):
    require(isinstance(glossary, list), "glossary must be a list")
    ownership = {}
    for item in glossary:
        require(isinstance(item, dict), "glossary entries must be objects")
        canonical = item.get("canonical")
        require(isinstance(canonical, str) and canonical.strip(), "glossary canonical must be nonempty")
        aliases = item.get("aliases", [])
        require(isinstance(aliases, list) and all(isinstance(x, str) and x.strip() for x in aliases), "aliases must be nonempty strings")
        for term in [canonical] + aliases:
            require(term not in ownership or ownership[term] == canonical, f"conflicting glossary term: {term}")
            ownership[term] = canonical
    return glossary


def term_audit(text, glossary):
    findings, skipped = [], []
    spans = list(PROTECTED.finditer(text))
    for item in glossary:
        for alias in item.get("aliases", []):
            if alias == item["canonical"]:
                continue
            for match in term_pattern(alias).finditer(text):
                record = {"alias": alias, "canonical": item["canonical"], "start": match.start(), "end": match.end()}
                protected_span = next((span for span in spans if match.start() < span.end() and span.start() < match.end()), None)
                if protected_span:
                    record.update({"reason": "Protected code/formula/reference/target retained verbatim.",
                                   "protected_start": protected_span.start(), "protected_end": protected_span.end(),
                                   "protected_text": protected_span.group()})
                    skipped.append(record)
                else:
                    findings.append(record)
    return findings, skipped


def term_findings(text, glossary):
    return term_audit(text, glossary)[0]


def prepare(case, source, source_id, glossary, literals):
    require(isinstance(case, dict), "case.json must contain an object")
    require(isinstance(case.get("case_id"), (str, int)) and not isinstance(case.get("case_id"), bool) and str(case["case_id"]).strip(), "case_id is required")
    require(bool(source.strip()), "source is empty")
    require(len(source) <= MAX_CHARS, f"source exceeds {MAX_CHARS} characters; split by section and retain offsets in the parent document")
    require("\ufffd" not in source and "\x00" not in source, "source contains replacement/NUL characters; repair encoding from original")
    validate_glossary(glossary)
    require(isinstance(literals, list) and all(isinstance(x, str) and x for x in literals), "protected_literals must be nonempty strings")
    warnings = []
    if re.search(r"[\u3040-\u30ff]", source):
        warnings.append("Japanese text detected: verify language competence; Chinese/English guidance is insufficient.")
    if source.count("```") % 2 or source.count("~~~") % 2:
        warnings.append("Unbalanced code fence: review source formatting before editing.")
    if re.search(r"\\(?:newcommand|renewcommand|def)\b", source):
        warnings.append("Custom LaTeX macros require manual syntax review.")
    return {"version": VERSION, "case_id": case["case_id"], "output_contract": case.get("output_contract", {}),
            "source_id": source_id, "source_sha256": digest(source), "source": source, "units": split_units(source),
            "glossary": glossary, "protected_literals": literals, "protected_spans": protected(source, literals),
            "term_findings": term_findings(source, glossary), "skipped_term_findings": term_audit(source, glossary)[1], "warnings": warnings}


def contract_fields(contract):
    if not contract:
        return {}, []
    if isinstance(contract, list):
        fields = {x if isinstance(x, str) else x["name"]: ({} if isinstance(x, str) else x) for x in contract}
        return fields, list(fields)
    require(isinstance(contract, dict), "output_contract must be an object or field list")
    if "properties" in contract or contract.get("type") == "object" or "required" in contract:
        require(isinstance(contract.get("properties", {}), dict), "output_contract.properties must be an object")
        fields = dict(contract.get("properties", {}))
        required = contract.get("required", list(fields))
        require(isinstance(required, list) and all(isinstance(x, str) for x in required), "output_contract.required must be a string array")
        for key in required:
            fields.setdefault(key, {})
        return fields, required
    if "fields" in contract:
        return contract_fields(contract["fields"])
    fields = {k: v if isinstance(v, dict) else {} for k, v in contract.items()}
    return fields, list(fields)


def schema_errors(value, spec, path):
    if not isinstance(spec, dict):
        return []
    errors = []
    types = {"string": str, "array": list, "object": dict, "boolean": bool, "integer": int, "number": (int, float), "null": type(None)}
    expected = spec.get("type")
    expected = expected if isinstance(expected, list) else [expected] if expected else []
    if expected and not any(t in types and isinstance(value, types[t]) and not (t in ("number", "integer") and isinstance(value, bool)) for t in expected):
        return [f"{path}: expected type {expected}"]
    if "enum" in spec and value not in spec["enum"]:
        errors.append(f"{path}: value outside contract enum")
    if isinstance(value, dict):
        for key in spec.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key}: required field missing")
        for key, sub in spec.get("properties", {}).items():
            if key in value:
                errors.extend(schema_errors(value[key], sub, f"{path}.{key}"))
    if isinstance(value, list) and "items" in spec:
        for i, child in enumerate(value):
            errors.extend(schema_errors(child, spec["items"], f"{path}[{i}]"))
    return errors


def finalize(bundle, proposal, contract_values=None):
    require(isinstance(bundle, dict) and isinstance(proposal, dict), "bundle and proposal must be objects")
    source = bundle["source"]
    require(digest(source) == bundle["source_sha256"], "bundle source digest mismatch")
    require(bundle["units"] == split_units(source), "bundle segment offsets/content were changed; prepare again")
    require(proposal.get("source_sha256") == bundle["source_sha256"], "stale proposal: source digest mismatch")
    validate_glossary(bundle["glossary"])
    reviews = proposal.get("reviews", [])
    require(isinstance(reviews, list), "reviews must be an array")
    by_id = {}
    valid_ids = {unit["id"] for unit in bundle["units"]}
    for review in reviews:
        require(isinstance(review, dict), "review must be an object")
        key = review.get("id")
        require(key in valid_ids and key not in by_id, f"unknown or repeated segment: {key}")
        by_id[key] = review
    rows, parts, uncertainty = [], [], list(bundle["warnings"])
    for unit in bundle["units"]:
        old, new = unit["text"], unit["text"]
        review = by_id.get(unit["id"])
        state, issues = "unchanged", []
        if review:
            require(review.get("original") == old, f"original mismatch: {unit['id']}")
            require(isinstance(review.get("replacement"), str), "replacement must be a string")
            require(review.get("category") in CATEGORIES, "invalid modification category")
            require(isinstance(review.get("reason"), str) and review["reason"].strip(), "reason is required")
            new = review["replacement"]
            if new != old:
                require(review["category"] != "unchanged", "changed segment cannot use unchanged category")
                state = "accepted"
                if not new.strip():
                    issues.append("Removing a complete segment is outside minimal-edit scope.")
                if signature(old, bundle["protected_literals"]) != signature(new, bundle["protected_literals"]):
                    issues.append("Protected number/unit/comparison/reference/formula/literal changed.")
                if structure_signature(old) != structure_signature(new):
                    issues.append("Markdown structure or segment boundary whitespace changed.")
                terminal = r"[.!?。！？][\"'”’）)]*\s*$"
                if re.search(terminal, old) and not re.search(terminal, new):
                    issues.append("The segment's terminal sentence boundary was removed.")
                if claim_signature(old) != claim_signature(new):
                    issues.append("Known claim strength/negation/bound/causality changed; explanations cannot override this guard.")
                if review.get("meaning_preserved") is not True or not isinstance(review.get("meaning_note"), str) or not review["meaning_note"].strip():
                    issues.append("Edited segment lacks explicit semantic review.")
                old_sensitive = Counter(x.group().casefold() for x in SENSITIVE.finditer(old))
                new_sensitive = Counter(x.group().casefold() for x in SENSITIVE.finditer(new))
                if old_sensitive != new_sensitive and (not isinstance(review.get("sensitive_change_explanation"), str) or not review["sensitive_change_explanation"].strip()):
                    issues.append("Hedge/negation/quantifier/causality marker changed without explanation.")
                if issues:
                    state, new = "rejected", old
            if review.get("reviewed") is not True:
                issues.append("Segment not marked reviewed.")
        elif unit["requires_review"]:
            issues.append("Segment has not been reviewed.")
        for issue in issues:
            uncertainty.append(f"{unit['id']}: {issue}")
        parts.append(new)
        rows.append({"id": unit["id"], "source_id": bundle["source_id"], "start": unit["start"], "end": unit["end"],
                     "line": unit["line"], "original": old, "revised": new, "state": state,
                     "category": review["category"] if review else "unchanged", "reason": review["reason"] if review else "Not reviewed" if unit["requires_review"] else "Whitespace retained",
                     "proposed": review["replacement"] if review and state == "rejected" else None,
                     "meaning_note": review.get("meaning_note") if review else None,
                     "sensitive_change_explanation": review.get("sensitive_change_explanation") if review else None,
                     "issues": issues})
    polished = "".join(parts)
    leftovers, skipped_terms = term_audit(polished, bundle["glossary"])
    if leftovers:
        uncertainty.append("Glossary aliases remain: resolve or explain domain-specific exceptions in a new glossary.")
    extra_uncertainty = proposal.get("uncertainty", [])
    require(isinstance(extra_uncertainty, list) and all(isinstance(x, str) for x in extra_uncertainty), "uncertainty must be string array")
    uncertainty.extend(extra_uncertainty)
    result = {"case_id": bundle["case_id"], "status": "partial" if uncertainty else "completed", "version": VERSION,
              "main_result": {"text": polished, "editable_artifact": "polished.md", "review_artifact": "changes.md"},
              "sources": [{"id": bundle["source_id"], "sha256": bundle["source_sha256"], "offset_unit": "Unicode code points, zero-based, end-exclusive"}],
              "uncertainty": uncertainty, "change_records": rows,
              "facts_and_sources": [{**x, "source_id": bundle["source_id"]} for x in bundle["protected_spans"]],
              "glossary": bundle["glossary"], "remaining_term_findings": leftovers, "skipped_term_findings": skipped_terms,
              "output_contract": bundle["output_contract"],
              "validation": {"mechanical_guards": "passed" if not any(r["state"] == "rejected" for r in rows) else "rejected_edits_retained_original",
                             "semantic_verification": "Agent declarations only; no automatic proof of equivalence.",
                             "coverage": {"total": sum(x["requires_review"] for x in bundle["units"]), "reviewed": sum(bool(by_id.get(x["id"], {}).get("reviewed") is True) for x in bundle["units"] if x["requires_review"])}}}
    contract_values = contract_values or {}
    require(isinstance(contract_values, dict), "contract values must be an object")
    require(not (set(contract_values) & set(result)), "contract values cannot overwrite generated audit/status fields")
    result.update(contract_values)
    fields, required = contract_fields(bundle["output_contract"])
    contract_issues = []
    for key in fields:
        if key not in result:
            result[key] = None
            if key in required:
                contract_issues.append(f"{key}: required output field has no actual value")
        elif result[key] is None and key in required:
            contract_issues.append(f"{key}: required output field is null")
        else:
            contract_issues.extend(schema_errors(result[key], fields[key], key))
    if contract_issues:
        result["status"] = "partial"
        result["uncertainty"].extend(contract_issues)
    result["validation"]["contract_checks"] = contract_issues
    return result


def render_changes(result):
    out = ["# 逐句审阅记录", "", f"状态：{result['status']}。偏移为 Unicode 字符，零基，右端不含。", ""]
    for row in result["change_records"]:
        out += [f"## {row['id']} · line {row['line']} · {row['state']}", "", f"类别：{row['category']}；理由：{row['reason']}", "", "原文（JSON 字符串，保留换行信息）：", "", "    " + json.dumps(row["original"], ensure_ascii=False), "", "改文：", "", "    " + json.dumps(row["revised"], ensure_ascii=False), ""]
        if row["proposed"] is not None:
            out += ["未采纳候选：", "", "    " + json.dumps(row["proposed"], ensure_ascii=False), ""]
        if row["issues"]:
            out += ["待确认：" + " / ".join(row["issues"]), ""]
    return "\n".join(out)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--case", type=Path, required=True)
    prep.add_argument("--source", type=Path, required=True)
    prep.add_argument("--source-id")
    prep.add_argument("--glossary", type=Path)
    prep.add_argument("--protected-literals", type=Path)
    prep.add_argument("--work", type=Path, required=True)
    final = commands.add_parser("finalize")
    final.add_argument("--bundle", type=Path, required=True)
    final.add_argument("--proposal", type=Path, required=True)
    final.add_argument("--contract-values", type=Path)
    final.add_argument("--output", type=Path, required=True)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    case_id, contract = None, {}
    dest = args.work if args.command == "prepare" else args.output
    try:
        if args.command == "prepare":
            case = read_json(args.case)
            if isinstance(case, dict):
                case_id, contract = case.get("case_id"), case.get("output_contract", {})
            bundle = prepare(case, read_text(args.source), args.source_id or str(args.source), read_json(args.glossary) if args.glossary else [], read_json(args.protected_literals) if args.protected_literals else [])
            write_json(dest / "bundle.json", bundle)
            write_json(dest / "proposal.json", {"source_sha256": bundle["source_sha256"], "reviews": [], "uncertainty": []})
            write_text(dest / "draft.md", bundle["source"])
            write_json(dest / "result.json", finalize(bundle, {"source_sha256": bundle["source_sha256"], "reviews": []}))
            print(json.dumps({"status": "prepared", "segments": len(bundle["units"]), "work": str(dest)}, ensure_ascii=False))
            return 0
        bundle = read_json(args.bundle)
        if isinstance(bundle, dict):
            case_id, contract = bundle.get("case_id"), bundle.get("output_contract", {})
        result = finalize(bundle, read_json(args.proposal), read_json(args.contract_values) if args.contract_values else {})
        write_text(dest / "polished.md", result["main_result"]["text"])
        write_text(dest / "changes.md", render_changes(result))
        write_json(dest / "result.json", result)
        print(json.dumps({"status": result["status"], "output": str(dest), "uncertainty_count": len(result["uncertainty"])}, ensure_ascii=False))
        return 0 if result["status"] == "completed" else 2
    except (InputError, ValueError, OSError, KeyError, TypeError) as error:
        failure = {"case_id": case_id, "status": "failed", "main_result": None, "sources": [], "uncertainty": [str(error)], "change_records": [], "output_contract": contract}
        try:
            fields, _ = contract_fields(contract)
            for key in fields:
                failure.setdefault(key, None)
            write_json(dest / "result.json", failure)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        print(json.dumps({"status": "failed", "error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
