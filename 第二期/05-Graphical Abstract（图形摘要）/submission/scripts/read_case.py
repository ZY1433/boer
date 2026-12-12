"""Locate text and object IDs in the actual materials, and inspect a selected PDF page."""
import argparse
import csv
import json
import shutil
import subprocess
from pathlib import Path

from lxml import etree as ET
from sources import digest, input_path, read_json
from pdf_table import page_words, region_rows


def pdf_pages(path):
    try:
        import fitz
    except ImportError:
        if not shutil.which("pdftotext"):
            raise ValueError("PDF text needs PyMuPDF or pdftotext; inspect the supplied PDF visually")
        raw = subprocess.check_output(["pdftotext", "-enc", "UTF-8", str(path), "-"], timeout=90)
        return raw.decode("utf-8").rstrip("\f").split("\f")
    with fitz.open(path) as pdf:
        return [page.get_text() for page in pdf]


def inventory(case_path, terms):
    root = case_path.parent
    case = read_json(case_path)
    items = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            continue
        item = {"file": path.relative_to(root).as_posix(), "bytes": path.stat().st_size}
        ext = path.suffix.lower()
        try:
            if ext == ".pdf":
                pages = pdf_pages(path)
                item["pages"] = len(pages)
                item["matches"] = []
                for num, raw in enumerate(pages, 1):
                    page = " ".join(raw.split())
                    for term in terms:
                        idx = page.casefold().find(term.casefold())
                        if idx >= 0:
                            item["matches"].append({"page": num, "term": term,
                                                    "excerpt": page[max(0,idx-50):idx+len(term)+85]})
                item["pages_without_text"] = [i for i, page in enumerate(pages, 1) if not page.strip()]
            elif ext == ".svg":
                tree = ET.parse(str(path), ET.XMLParser(resolve_entities=False, no_network=True))
                item["element_ids"] = tree.xpath("//@id")
            elif ext in {".csv", ".tsv"}:
                with path.open(encoding="utf-8-sig", newline="") as stream:
                    item["columns"] = next(csv.reader(stream, delimiter="\t" if ext == ".tsv" else ","), [])
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError, ET.XMLSyntaxError) as exc:
            item["inspection_error"] = str(exc)
        items.append(item)
    task = root/"task.md"
    return {"case_id": case["case_id"], "output_contract": case["output_contract"],
            "task": task.read_text(encoding="utf-8-sig") if task.is_file() else None, "materials": items}


def preview(pdf, page, destination):
    if page < 1 or destination.exists() or destination.suffix.lower() != ".png":
        raise ValueError("provide a 1-based page number and a new .png destination")
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        import fitz
    except ImportError:
        subprocess.run(["pdftoppm", "-f", str(page), "-l", str(page), "-r", "144", "-png",
                        "-singlefile", str(pdf), str(destination.with_suffix(""))], check=True)
    else:
        with fitz.open(pdf) as doc:
            doc[page-1].get_pixmap(matrix=fitz.Matrix(2, 2)).save(str(destination))
    if not destination.is_file():
        raise ValueError("PDF page could not be rendered")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("--find", action="append", default=[])
    parser.add_argument("--preview", nargs=3, metavar=("PDF", "PAGE", "NEW_PNG"))
    parser.add_argument("--table", nargs=6, metavar=("PDF","PAGE","LEFT","TOP","RIGHT","BOTTOM"))
    args = parser.parse_args()
    if args.preview:
        name, page, output = args.preview
        preview(input_path(args.case.parent, name), int(page), Path(output))
    if args.table:
        name, page, *region = args.table
        path = input_path(args.case.parent, name)
        groups = region_rows(page_words(path, int(page), digest(path)), region)
        for group in groups:
            print(f"y={group[0][1]:.1f}", "  ".join(f"{w[4]}@{w[0]:.1f}" for w in group))
    else:
        print(json.dumps(inventory(args.case, args.find), ensure_ascii=False, indent=2))
