"""Locate case evidence and bind literal CSV values without numeric coercion."""
import csv
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from pdf_table import table_cell


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                          encoding="utf-8")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def input_path(root, relative):
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"missing or out-of-root source: {relative}")
    return path


def resolve_sources(spec, root):
    evidence = {}
    hashes = {}
    for key, item in spec["sources"].items():
        path = input_path(root, item["file"])
        if path not in hashes:
            hashes[path] = digest(path)
        entry = {k: item[k] for k in ("file", "lines", "select", "locator", "page", "quote") if k in item}
        entry["sha256"] = hashes[path]
        if "table" in item:
            if path.suffix.lower() != ".pdf" or "page" not in item or {"select","lines","quote"} & item.keys():
                raise ValueError(f"{key}: table needs one PDF file and a page; use a separate key for prose")
            entry.update(table_cell(path, item, hashes[path]))
        elif "select" in item:
            selection = item["select"]
            if isinstance(selection,dict):
                criteria = selection
            else:
                field,value = selection
                criteria = {field:value}
            if not criteria or not all(isinstance(v,str) for v in criteria.values()):
                raise ValueError(f"{key}: use one or more exact string field matches")
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = csv.DictReader(stream, delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
                if not rows.fieldnames or len(set(rows.fieldnames)) != len(rows.fieldnames):
                    raise ValueError(f"{key}: missing or duplicate column")
                if not criteria.keys()<=set(rows.fieldnames):
                    raise ValueError(f"{key}: unknown selector column")
                matches = [(rows.line_num,row) for row in rows
                           if all(row[field]==value for field,value in criteria.items())]
            if len(matches) != 1:
                raise ValueError(f"{key}: expected one row for {item['select']}, found {len(matches)}")
            entry["line_end"], entry["row"] = matches[0]
            entry["check"] = "row matched"
        elif "lines" in item:
            first, last = item["lines"]
            lines = path.read_text(encoding="utf-8-sig").splitlines()
            if not 1 <= first <= last <= len(lines):
                raise ValueError(f"{key}: invalid line range")
            entry["excerpt"] = "\n".join(lines[first - 1:last])
            if item.get("quote") and item["quote"] not in entry["excerpt"]:
                raise ValueError(f"{key}: quote differs from source")
            entry["check"] = "lines located"
        elif "page" in item and item.get("quote") and path.suffix.lower() == ".pdf":
            page = item["page"]
            if not isinstance(page, int) or page < 1:
                raise ValueError(f"{key}: PDF page numbers start at 1")
            try:
                import fitz
            except ImportError:
                if not shutil.which("pdftotext"):
                    raise ValueError(f"{key}: PDF quote lookup requires PyMuPDF or pdftotext")
                output = subprocess.run(["pdftotext", "-f", str(page), "-l", str(page),
                                         "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=40)
                page_text = output.stdout.decode("utf-8") if output.returncode == 0 else ""
            else:
                with fitz.open(path) as pdf:
                    page_text = pdf[page-1].get_text() if page <= len(pdf) else ""
            normalized = " ".join(page_text.split())
            phrase = " ".join(item["quote"].split())
            if not phrase or normalized.count(phrase) != 1:
                raise ValueError(f"{key}: expected a unique quotation on PDF page {page}")
            entry.update(excerpt=item["quote"], check="PDF page quotation matched")
        else:
            if not item.get("locator"):
                raise ValueError(f"{key}: add a page/panel/region or a row selector")
            entry["check"] = "file hashed; locator requires visual review"
        evidence[key] = entry
    return evidence


def resolve_value(value, sources):
    if isinstance(value, str):
        return value
    row = sources[value["source"]]["row"]
    return row[value["column"]]


def source_ids(item, sources):
    ids = item["refs"]
    if not isinstance(ids, list) or not ids or any(key not in sources for key in ids):
        raise ValueError(f"unknown or missing evidence: {ids}")
    return ids
