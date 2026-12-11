"""Resolve figure evidence against the files actually supplied by the case."""
import hashlib
import json
from pathlib import Path
import re


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def unique(rows, field="id"):
    result = {}
    for row in rows:
        key = row[field]
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", key) or key in result:
            raise ValueError(f"invalid or duplicate {field}: {key!r}")
        result[key] = row
    return result


def resolve_sources(rows, root):
    result = {}
    for key, row in unique(rows).items():
        source = (root / row["file"]).resolve()
        if not source.is_relative_to(root.resolve()) or not source.is_file():
            raise ValueError(f"{key}: missing or outside input root: {row['file']}")
        if not row.get("locator", "").strip():
            raise ValueError(f"{key}: need page/panel, lines, element ID or table row")
        proof = dict(row, sha256=digest(source), verification="locator recorded; review original")
        quote = row.get("quote")
        if quote and source.suffix.lower() in {".txt", ".md", ".csv", ".tsv", ".json"}:
            text = source.read_text(encoding="utf-8-sig")
            if " ".join(quote.split()) not in " ".join(text.split()):
                raise ValueError(f"{key}: quoted evidence absent from {row['file']}")
            proof["verification"] = "quote found in file"
        result[key] = proof
    return result


def evidence(row, sources):
    refs = row.get("evidence")
    if not isinstance(refs, list) or not refs or any(r not in sources for r in refs):
        raise ValueError(f"{row.get('id')}: evidence must reference supplied sources")
    return " ".join(refs)
