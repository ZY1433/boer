"""Audit-first reference pipeline; see ../references/interface.md."""
import argparse
import copy
import difflib
import hashlib
import json
import re
import shutil
import subprocess
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from formats import InputError, author_text, export_bib, export_ris, load_library, year
from textspans import mask_protected, protected_spans

KEY = r"[\w:.+/-]+"
CITE = re.compile(r"\[@" + KEY + r"(?:\s*;\s*@" + KEY + r")*\]")


def normalized(text):
    value = unicodedata.normalize("NFKC", str(text)).casefold()
    # Cosmetic separators may vary, but signs, comparisons, ratios and decimal points carry meaning.
    value = re.sub(r"(?<!\d)[.,;:!?]|[.,;:!?](?!\d)", " ", value)
    return " ".join(value.split())


def doi(value):
    value = urllib.parse.unquote(str(value or "").strip())
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value, flags=re.I)
    return value.casefold()


def valid_doi(value):
    return bool(re.fullmatch(r"10\.\d{4,9}/\S+", value))


def stamp(path):
    p = Path(path)
    return {"path": str(p.resolve()), "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "bytes": p.stat().st_size}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def authors(record):
    return [("literal", normalized(n["literal"])) if n.get("literal") else
            ("person", *(normalized(n.get(field, "")) for field in
                         ("family", "given", "suffix", "non-dropping-particle", "dropping-particle")))
            for n in record.get("author", [])]


def identity_conflicts(a, b):
    conflicts = []
    if a.get("type") and b.get("type") and a["type"] != b["type"]:
        conflicts.append("type")
    if year(a) and year(b) and year(a) != year(b):
        conflicts.append("issued")
    if authors(a) and authors(b) and authors(a) != authors(b):
        conflicts.append("author")
    return conflicts


def deduplicate(records):
    canonical, aliases, events, issues = [], {}, [], []
    by_doi, by_title = {}, {}
    for original in records:
        r = copy.deepcopy(original)
        key = r["id"]
        if r.get("DOI"):
            r["DOI"] = doi(r["DOI"])
            if not valid_doi(r["DOI"]):
                issues.append({"code": "invalid_doi", "id": key, "value": r["DOI"]})
        title, d = normalized(r.get("title", "")), r.get("DOI", "")
        candidates = {c["id"]: c for c in by_doi.get(d, []) + by_title.get(title, [])}
        target, reason = None, None
        for candidate in candidates.values():
            same_doi = valid_doi(d) and d == candidate.get("DOI")
            same_title = bool(title) and title == normalized(candidate.get("title", ""))
            conflicts = identity_conflicts(r, candidate)
            # Even identical DOI cannot override title/author/year/type contradictions.
            if same_doi and same_title and not conflicts:
                target, reason = candidate, "same_normalized_doi_and_title_compatible_identity"
            elif (same_title and authors(r) and authors(r) == authors(candidate) and
                  year(r) and year(r) == year(candidate) and not conflicts and
                  not (d and candidate.get("DOI") and d != candidate["DOI"])):
                target, reason = candidate, "same_title_authors_year_no_identifier_conflict"
            else:
                issues.append({"code": "duplicate_candidate_requires_review", "ids": [candidate["id"], key],
                               "same_doi": bool(same_doi), "same_title": same_title,
                               "conflicts": conflicts + (["DOI"] if d and candidate.get("DOI") and d != candidate["DOI"] else [])})
            if target:
                break
        if target:
            aliases[key] = target["id"]
            fields, conflicts = [], []
            for field, value in r.items():
                if field in {"id", "_import"}:
                    continue
                if not target.get(field) and value:
                    target[field] = value
                    fields.append(field)
                elif target.get(field) != value and value:
                    conflicts.append({"field": field, "kept": target[field], "other": value})
            events.append({"action": "merge", "from": key, "to": target["id"], "basis": reason,
                           "filled_fields": fields, "field_conflicts": conflicts})
            if conflicts:
                issues.append({"code": "merged_field_conflict", "ids": [target["id"], key], "fields": conflicts})
            if target.get("DOI") and target not in by_doi.get(target["DOI"], []):
                by_doi.setdefault(target["DOI"], []).append(target)
        else:
            canonical.append(r)
            aliases[key] = key
            if d:
                by_doi.setdefault(d, []).append(r)
            if title:
                by_title.setdefault(title, []).append(r)
        for field in ("title", "author", "issued"):
            if not r.get(field):
                issues.append({"code": "missing_metadata", "id": key, "field": field})
    return canonical, aliases, events, issues


def transform_unprotected(text, fn):
    result, start = [], 0
    for a, b in protected_spans(text):
        result.extend((fn(text[start:a]), text[a:b]))
        start = b
    result.append(fn(text[start:]))
    return "".join(result)


def normalize_numeric(text, numeric_map, occurrences, issues):
    selected = {item["start"]: item["marker"] for item in occurrences}
    protected = protected_spans(text)
    seen = set()
    def sub(match):
        if any(a <= match.start() < b for a, b in protected):
            return match.group()
        if selected.get(match.start()) != match.group():
            return match.group()
        seen.add(match.start())
        if not numeric_map:
            issues.append({"code": "unmapped_numeric_marker", "marker": match.group()})
            return match.group()
        values = []
        for part in re.split(r"\s*[,，]\s*", match.group(1)):
            span = re.split(r"\s*[-–]\s*", part)
            if len(span) == 1:
                values.append(span[0])
            else:
                a, b = map(int, span)
                if b < a or b - a > 1000:
                    issues.append({"code": "invalid_numeric_range", "marker": match.group()})
                    return match.group()
                values.extend(str(n) for n in range(a, b + 1))
        if any(v not in numeric_map for v in values):
            issues.append({"code": "unmapped_numeric_marker", "marker": match.group()})
            return match.group()
        return "[" + "; ".join("@" + numeric_map[v] for v in values) + "]"
    result = re.sub(r"\[(\d+(?:\s*(?:[-–,，])\s*\d+)*)\](?!\()", sub, text)
    if set(selected) != seen:
        issues.append({"code": "numeric_occurrence_mismatch", "starts": sorted(set(selected) - seen)})
    if numeric_map and not occurrences:
        issues.append({"code": "numeric_occurrences_required", "action": "Provide exact start and marker for each confirmed citation"})
    return result


def validate_evidence(item, base, records, sources):
    rid = item.get("reference_id")
    if rid not in records:
        return {"status": "missing_reference", "reference_id": rid}
    path = item.get("source_path")
    quote = item.get("quote", "")
    result = {"reference_id": rid, "claim": item.get("claim", ""), "locator": item.get("locator", ""),
              "agent_assessment": item.get("assessment", "unassessed"),
              "rationale": item.get("rationale", ""), "quote": quote,
              "semantic_verification": "agent_assessment_not_independently_verified"}
    if not path or not quote or not result["locator"]:
        return {**result, "status": "missing_evidence"}
    p = (base / path).resolve()
    if p.suffix.lower() not in {".txt", ".md"}:
        return {**result, "status": "unsupported_evidence_format", "source_path": str(p)}
    try:
        text = p.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return {**result, "status": "missing_evidence_file", "source_path": str(p)}
    source = stamp(p)
    sources.append(source)
    result["source"] = source
    result["status"] = "quote_located" if quote in text else "quote_not_found"
    if quote in text:
        result["offset"] = text.index(quote)
    return result


def edit_manuscript(text, job, aliases, records, base, sources, issues, changes):
    evidence = []
    text = normalize_numeric(text, job.get("numeric_map", {}), job.get("numeric_citations", []), issues)
    for item in job.get("evidence", []):
        checked = validate_evidence(item, base, records, sources)
        evidence.append(checked)
    for insertion in job.get("insertions", []):
        anchor = insertion.get("anchor", "")
        refs = insertion.get("reference_ids", [])
        # A unique exact anchor prevents paragraph-wide guesses or off-by-one byte offsets.
        if not anchor or text.count(anchor) != 1 or not refs or any(r not in records for r in refs):
            issues.append({"code": "insertion_rejected", "anchor": anchor, "reference_ids": refs})
            continue
        anchor_pos = text.index(anchor)
        if any(anchor_pos < end and anchor_pos + len(anchor) > start for start, end in protected_spans(text)):
            issues.append({"code": "insertion_inside_protected_text", "anchor": anchor})
            continue
        if not all(any(e.get("claim") == anchor and e.get("reference_id") == r and
                       e.get("status") == "quote_located" and e.get("agent_assessment") == "supports"
                       for e in evidence) for r in refs):
            issues.append({"code": "insertion_missing_support_evidence", "anchor": anchor})
            continue
        marker = "[" + "; ".join("@" + r for r in refs) + "]"
        text = text.replace(anchor, anchor + " " + marker, 1)
        changes.append({"action": "insert_citation", "anchor": anchor, "reference_ids": refs,
                        "basis": "agent_support_assessment_with_located_quote"})
    def canonicalize(match):
        keys = re.findall("@(" + KEY + ")", match.group())
        canonical_keys = []
        for key in keys:
            new = aliases.get(key, key)
            if key not in aliases:
                issues.append({"code": "unresolved_reference", "id": key})
            if new not in canonical_keys:
                canonical_keys.append(new)
        return "[" + "; ".join("@" + key for key in canonical_keys) + "]"
    text = transform_unprotected(text, lambda s: CITE.sub(canonicalize, s))
    # Unhandled locators, author-year syntax and LaTeX require explicit adaptation, never silent success.
    unparsed = CITE.sub("", mask_protected(text))
    if re.search(r"\[@|(?<![\w@])@" + KEY + r"|\[\^[^\]]+\]|\\\w*cite\w*(?:\[[^\]]*\])*\s*\{|\([^\n()]*\b(?:19|20)\d{2}[a-z]?\)", unparsed):
        issues.append({"code": "unsupported_citation_syntax", "action": "adapt using explicit identity mapping"})
    return text, evidence


def render_numeric(text, records, aliases, evidence, issues):
    order, mapping = [], []
    protected = protected_spans(text)
    parts, start = [], 0
    for match in CITE.finditer(text):
        if any(a <= match.start() < b for a, b in protected):
            continue
        parts.append(text[start:match.start()])
        ids = re.findall("@(" + KEY + ")", match.group())
        labels = []
        for key in ids:
            if key not in records:
                labels.append("UNRESOLVED:" + key)
                continue
            if key not in order:
                order.append(key)
            labels.append(str(order.index(key) + 1))
            paragraph_breaks = list(re.finditer(r"\n[ \t]*\n", text[:match.start()]))
            paragraph_start = paragraph_breaks[-1].end() if paragraph_breaks else 0
            context = text[paragraph_start:match.start()]
            candidates = [e for e in evidence if aliases.get(e.get("reference_id")) == key and
                          e.get("claim") and " ".join(context.split()).endswith(" ".join(e["claim"].split()))]
            supported = any(e.get("status") == "quote_located" and e.get("agent_assessment") == "supports"
                            for e in candidates)
            if not supported:
                issues.append({"code": "claim_support_unconfirmed", "id": key, "offset": match.start()})
            mapping.append({"id": key, "number": order.index(key) + 1, "source_marker": match.group(),
                            "normalized_manuscript_offset": match.start(), "line": text.count("\n", 0, match.start()) + 1,
                            "preceding_text": context[-600:], "evidence": candidates,
                            "support_status": "agent_assessed_support_with_quote" if supported else "unconfirmed"})
        parts.append("[" + ", ".join(labels) + "]")
        start = match.end()
    parts.append(text[start:])
    lines = []
    for number, key in enumerate(order, 1):
        r = records[key]
        fields = [author_text(r), year(r), r.get("title", "[title missing]"), r.get("container-title"),
                  r.get("volume"), r.get("issue"), r.get("page"), r.get("DOI")]
        lines.append(f"[{number}] " + ". ".join(str(f) for f in fields if f))
    return "".join(parts), "\n".join(lines) + "\n", order, mapping


def crossref_check(record, timeout=8):
    d = doi(record.get("DOI"))
    if not valid_doi(d):
        return {"id": record["id"], "status": "missing_or_invalid_doi"}
    url = "https://api.crossref.org/works/" + urllib.parse.quote(d, safe="")
    base = {"id": record["id"], "url": url, "checked_at": datetime.now(timezone.utc).isoformat(),
            "claim_support": "not_checked_by_metadata_lookup"}
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "ReferenceLedger/0.1 (citation-audit)"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read(2_000_001)
        if len(payload) > 2_000_000:
            raise ValueError("response too large")
        metadata = json.loads(payload)["message"]
        title = (metadata.get("title") or [""])[0]
        matched = normalized(title) == normalized(record.get("title", "")) and doi(metadata.get("DOI")) == d
        return {**base, "status": "metadata_identity_matches" if matched else "metadata_mismatch",
                "metadata": metadata, "response_sha256": hashlib.sha256(payload).hexdigest()}
    except urllib.error.HTTPError as error:
        return {**base, "status": "not_found_in_crossref" if error.code == 404 else "service_error", "http_status": error.code}
    except (OSError, ValueError, KeyError) as error:
        return {**base, "status": "service_error", "error": str(error)}


def contract_fields(contract):
    if isinstance(contract, dict):
        if "fields" in contract and isinstance(contract["fields"], (list, dict)):
            return contract_fields(contract["fields"])
        if isinstance(contract.get("properties"), dict):
            required = contract.get("required", [])
            required = [v for v in required if isinstance(v, str)] if isinstance(required, list) else []
            return list(dict.fromkeys(list(contract["properties"]) + required))
        return list(contract)
    if isinstance(contract, list) and all(isinstance(v, str) for v in contract):
        return contract
    if isinstance(contract, list) and all(isinstance(v, dict) and isinstance(v.get("name"), str) for v in contract):
        return [v["name"] for v in contract]
    return []


def assemble_result(case, payload, job):
    result = copy.deepcopy(payload)
    result["case_id"] = case.get("case_id")
    result["output_contract"] = case.get("output_contract", {})
    fields = contract_fields(case.get("output_contract", {}))
    bindings = job.get("contract_bindings", {})
    missing = []
    for field in fields:
        if field in result:
            continue
        binding = bindings.get(field)
        if isinstance(binding, str) and binding in payload:
            result[field] = copy.deepcopy(payload[binding])
        else:
            result[field] = None
            missing.append(field)
    if missing:
        result["uncertainty"].append({"code": "unfulfilled_contract_fields", "fields": missing})
        if result["status"] != "failed":
            result["status"] = "partial"
    if not result["case_id"]:
        result["uncertainty"].append({"code": "missing_case_id"})
        result["status"] = "partial" if result["status"] != "failed" else "failed"
    return result


def run(case_path, job_path, output, online=False):
    out = Path(output).resolve()
    # Fresh directory prevents stale outputs from masquerading as current artifacts.
    if out.exists() and any(out.iterdir()):
        raise InputError("Output directory must be empty; choose a new run directory")
    out.mkdir(parents=True, exist_ok=True)
    case, job = {}, {}
    payload = {"status": "failed", "main_result": {}, "sources": [], "uncertainty": [], "changes": []}
    try:
        case = read_json(case_path)
        job = read_json(job_path)
        if not isinstance(case, dict) or not isinstance(job, dict):
            raise InputError("case and job must be JSON objects")
        base = Path(job_path).resolve().parent
        manuscript = (base / job["manuscript_path"]).resolve()
        library = (base / job["library_path"]).resolve()
        if manuscript.suffix.lower() not in {".md", ".txt"}:
            raise InputError("Manuscript must be UTF-8 Markdown/text; convert and audit other formats first")
        if out in manuscript.parents or out in library.parents:
            raise InputError("Input paths must be outside output directory")
        original = manuscript.read_text(encoding="utf-8-sig")
        records = load_library(library)
        sources = [stamp(p) for p in (case_path, job_path, manuscript, library)]
        snapshot = out / "input-snapshot"
        snapshot.mkdir()
        for name, path in (("case.json", case_path), ("job.json", job_path),
                           ("manuscript" + manuscript.suffix, manuscript), ("library" + library.suffix, library)):
            shutil.copyfile(path, snapshot / name)
        canonical, aliases, changes, issues = deduplicate(records)
        for record in records:
            issues.extend({"code": "unconverted_tex_requires_review", "id": record["id"], "detail": warning}
                          for warning in record.get("_format_warnings", []))
        by_id = {r["id"]: r for r in canonical}
        keyed, evidence = edit_manuscript(original, job, aliases, {r["id"]: r for r in records}, base,
                                          sources, issues, changes)
        rendered, bibliography, order, citation_map = render_numeric(keyed, by_id, aliases, evidence, issues)
        for e in evidence:
            if e["status"] != "quote_located" or e["agent_assessment"] != "supports":
                issues.append({"code": "evidence_requires_review", "detail": e})
        verification = []
        if online:
            limit = max(0, min(int(job.get("online_limit", 20)), 50))
            verification = [crossref_check(r) for r in canonical[:limit]]
            if len(canonical) > limit:
                issues.append({"code": "online_verification_limit", "checked": limit, "total": len(canonical)})
            issues.extend({"code": "metadata_verification_incomplete", "detail": v} for v in verification
                          if v["status"] != "metadata_identity_matches")
        elif job.get("require_online_verification"):
            issues.append({"code": "online_verification_not_run"})
        full = rendered + "\n\n## References\n\n" + bibliography
        (out / "manuscript.md").write_text(full, encoding="utf-8")
        (out / "manuscript-keyed.md").write_text(keyed, encoding="utf-8")
        (out / "bibliography.md").write_text(bibliography, encoding="utf-8")
        write_json(out / "library.json", canonical)
        write_json(out / "library-csl.json", [{k: v for k, v in r.items() if not k.startswith("_")} for r in canonical])
        (out / "library.bib").write_text(export_bib(canonical), encoding="utf-8")
        (out / "library.ris").write_text(export_ris(canonical), encoding="utf-8")
        diff = "".join(difflib.unified_diff(original.splitlines(keepends=True), full.splitlines(keepends=True),
                                           fromfile="input/manuscript", tofile="output/manuscript.md"))
        (out / "changes.diff").write_text(diff, encoding="utf-8")
        write_json(out / "citation-map.json", citation_map)
        write_json(out / "evidence.json", evidence)
        write_json(out / "verification.json", verification)
        write_json(out / "merge-log.json", {"aliases": aliases, "changes": changes})
        style_status = "basic_numeric_review_format_not_a_named_standard"
        if job.get("csl_path"):
            csl = (base / job["csl_path"]).resolve()
            if not shutil.which("pandoc") or not csl.is_file():
                issues.append({"code": "csl_renderer_or_style_unavailable"})
            else:
                sources.append(stamp(csl))
                command = ["pandoc", str(out / "manuscript-keyed.md"), "--from=markdown", "--to=markdown",
                           "--citeproc", "--bibliography=" + str(out / "library-csl.json"),
                           "--csl=" + str(csl), "--output=" + str(out / "manuscript-styled.md")]
                completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=90)
                write_json(out / "renderer.json", {"command": command, "returncode": completed.returncode,
                                                   "stderr": completed.stderr, "stdout": completed.stdout})
                if completed.returncode or completed.stderr.strip():
                    issues.append({"code": "csl_render_requires_review", "returncode": completed.returncode,
                                   "stderr": completed.stderr})
                else:
                    style_status = "rendered_with_provided_csl"
        elif job.get("target_style", "basic-numeric") != "basic-numeric":
            issues.append({"code": "named_style_requires_exact_csl", "requested": job["target_style"]})
        unused = [r["id"] for r in canonical if r["id"] not in order]
        payload.update(status="partial" if issues else "complete",
                       main_result={"manuscript": "manuscript.md", "keyed_manuscript": "manuscript-keyed.md",
                                    "library": "library.json", "bibliography": "bibliography.md",
                                    "styled_manuscript": "manuscript-styled.md" if style_status == "rendered_with_provided_csl" else None,
                                    "style_status": style_status, "cited_ids": order, "uncited_ids": unused},
                       sources=sources, uncertainty=issues, changes=changes,
                       citation_mapping=citation_map, metadata_verification=verification,
                       evidence=evidence,
                       counts={"input_records": len(records), "canonical_records": len(canonical),
                               "citation_points": len(citation_map), "cited_records": len(order)},
                       limitations=["Quote existence is checked mechanically; semantic support is the agent's recorded assessment.",
                                    "BibTeX/RIS exports contain mapped fields; library.json and snapshots retain unmapped fields.",
                                    "Metadata lookups are separate from claim support; offline mode does not verify source existence."])
    except (OSError, UnicodeError, ValueError, KeyError, TypeError, AttributeError, IndexError, subprocess.SubprocessError) as error:
        payload["status"] = "failed"
        payload["uncertainty"].append({"code": "run_failed", "error_type": type(error).__name__, "message": str(error)})
    result = assemble_result(case if isinstance(case, dict) else {}, payload, job if isinstance(job, dict) else {})
    write_json(out / "result.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--job", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--online", action="store_true", help="Query public Crossref for bounded DOI metadata checks")
    args = parser.parse_args()
    try:
        result = run(args.case, args.job, args.output, args.online)
        print(json.dumps({"case_id": result["case_id"], "status": result["status"],
                          "result": str(Path(args.output).resolve() / "result.json")}, ensure_ascii=False))
        return {"complete": 0, "partial": 2, "failed": 1}[result["status"]]
    except (OSError, InputError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
