"""Resolve figure evidence against the files actually supplied by the case."""
import hashlib
import json
from pathlib import Path
import re

from table_evidence import SourceTable, table_delimiter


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
    tables = {}
    for key, row in unique(rows).items():
        source = (root / row["file"]).resolve()
        if not source.is_relative_to(root.resolve()) or not source.is_file():
            raise ValueError(f"{key}: missing or outside input root: {row['file']}")
        if not row.get("locator", "").strip():
            raise ValueError(f"{key}: need page/panel, lines, element ID or table row")
        if "resolved_cell" in row:
            raise ValueError(f"{key}: resolved_cell is generated from the source file")
        if "cell" in row:
            if table_delimiter(source.name) is None or "lines" in row:
                raise ValueError(f"{key}: cell needs a CSV/TSV source and a record selector")
            if source not in tables:
                tables[source] = SourceTable(source)
            table = tables[source]
            try:
                cell = table.cell(row["cell"])
            except (KeyError, ValueError, TypeError) as exc:
                raise ValueError(f"{key} in {row['file']}: {exc}") from exc
            if row.get("quote") and row["quote"].strip() != cell["text"]:
                raise ValueError(f"{key}: quote differs from the resolved cell")
            result[key] = dict(row, sha256=table.sha256, resolved_cell=cell, verification="cell resolved from table")
            continue
        proof = dict(row, sha256=digest(source), verification="locator recorded; review original")
        quote = row.get("quote")
        if quote and source.suffix.lower() in {".txt", ".md", ".csv", ".tsv", ".json"}:
            text = source.read_text(encoding="utf-8-sig")
            if "lines" in row:
                first, last = row["lines"]
                lines = text.splitlines()
                if not (isinstance(first, int) and isinstance(last, int) and 1 <= first <= last <= len(lines)):
                    raise ValueError(f"{key}: lines outside supplied text")
                text = "\n".join(lines[first-1:last])
            if " ".join(quote.split()) not in " ".join(text.split()):
                raise ValueError(f"{key}: quoted evidence absent from {row['file']}")
            proof["verification"] = "quote found in specified lines" if "lines" in row else "quote found in file"
        if source.suffix.lower() == ".pdf" and "page" in row:
            import fitz
            with fitz.open(str(source)) as doc:
                page = row["page"]
                if type(page) is not int or not 1 <= page <= len(doc):
                    raise ValueError(f"{key}: page outside PDF")
                if quote:
                    if " ".join(quote.split()) not in " ".join(doc[page-1].get_text().split()):
                        raise ValueError(f"{key}: quote absent on PDF page {page}; inspect the page image")
                    proof["verification"] = "quote found on specified PDF page"
        result[key] = proof
    return result


def evidence(row, sources):
    refs = row.get("evidence")
    if not isinstance(refs, list) or not refs or any(r not in sources for r in refs):
        raise ValueError(f"{row.get('id')}: evidence must reference supplied sources")
    return " ".join(refs)
