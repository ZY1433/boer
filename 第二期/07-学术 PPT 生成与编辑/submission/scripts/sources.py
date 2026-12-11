"""Read source material in addressable units and verify the plan against those units."""
import csv
import hashlib
import io
import json
import re
import unicodedata
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import fitz
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.opc.constants import CONTENT_TYPE


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf8")
    temporary.replace(path)


def digest(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            result.update(chunk)
    return result.hexdigest()


def normalized(value):
    return "".join(unicodedata.normalize("NFKC", value).replace("\u00ad", "").split())


def open_template(path):
    """Use a genuine POTX master as a new presentation without mutating the source."""
    if path.suffix.lower() != ".potx":
        return Presentation(path)
    package = io.BytesIO()
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(package, "w") as target:
        for member in source.infolist():
            data = source.read(member)
            if member.filename == "[Content_Types].xml":
                old = CONTENT_TYPE.PML_TEMPLATE_MAIN.encode()
                if data.count(old) != 1:
                    raise ValueError(f"{path.name}: expected a single POTX presentation part")
                data = data.replace(old, CONTENT_TYPE.PML_PRESENTATION_MAIN.encode())
            target.writestr(member, data)
    package.seek(0)
    return Presentation(package)


def slide_source(slide):
    objects, lines = [], []
    def collect(shapes):
        for shape in shapes:
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                collect(shape.shapes)
                continue
            record = {"id":shape.shape_id, "name":shape.name, "text":shape.text if shape.has_text_frame else None}
            if record["text"]:
                lines.append(record["text"])
            if shape.has_table:
                record["table"] = [[cell.text for cell in row.cells] for row in shape.table.rows]
                lines.extend(" | ".join(row) for row in record["table"])
            objects.append(record)
    collect(slide.shapes)
    frame = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
    notes = frame.text if frame is not None else ""
    if notes:
        lines.extend(["[Speaker notes]",notes])
    return {"layout":slide.slide_layout.name,"shapes":objects,"notes":notes}, "\n".join(lines)


def index(path, pdf_ranges=None):
    path = Path(path)
    result = {"path": str(path.resolve()), "sha256": digest(path)}
    ext = path.suffix.lower()
    if ext in {".pptx", ".potx"}:
        deck = open_template(path)
        result["canvas_inches"] = [deck.slide_width.inches, deck.slide_height.inches]
        result["layouts"] = [
            {"master": m, "layout": n, "name": layout.name, "slots": [
                {"idx": p.placeholder_format.idx, "type": p.placeholder_format.type.name,
                 "name": p.name, "box_inches": [
                     round(value.inches, 3) if value is not None else None
                     for value in (p.left, p.top, p.width, p.height)]}
                for p in layout.placeholders]}
            for m, master in enumerate(deck.slide_masters)
            for n, layout in enumerate(master.slide_layouts)]
        pages = [slide_source(slide) for slide in deck.slides]
        result.update(unit="slide", units=[text for _,text in pages],
                      existing_slides=[page for page,_ in pages])
        return result
    if ext == ".pdf":
        with fitz.open(path) as doc:
            if doc.needs_pass:
                raise ValueError(f"encrypted PDF: {path}")
            # Keep physical page numbers stable. Interactive inspection reads the
            # whole paper; a build needs only the pages cited by its plan.
            units = [doc[i].get_text(sort=True) if pdf_ranges is None or
                     any(start <= i+1 <= end for start, end in pdf_ranges) else ""
                     for i in range(len(doc))]
        unit = "PDF page"
    elif ext in {".txt", ".md", ".tex"}:
        unit, units = "line", path.read_text(encoding="utf-8-sig").splitlines()
    elif ext in {".csv", ".tsv"}:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            records = list(csv.reader(stream, delimiter="," if ext == ".csv" else "\t"))
        result["records"] = records
        units = [" | ".join(row) for row in records]
        unit = "record"
    elif ext == ".docx":
        with zipfile.ZipFile(path) as archive:
            root = ElementTree.fromstring(archive.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        units = ["".join(x.text or "" for x in p.findall(".//w:t", ns)) for p in root.findall(".//w:p", ns)]
        unit = "paragraph"
    else:
        raise ValueError(f"unsupported source type: {path}")
    return {**result, "unit": unit, "units": units}


def checked_evidence(plan, base):
    sources = {}
    for sid, spec in plan["sources"].items():
        refs = [entry for entry in plan["evidence"].values() if entry["source"] == sid]
        ranges = ([(e["at"], e.get("through", e["at"])) for e in refs]
                  if all("at" in e for e in refs) else None)
        item = index(base / spec["path"], pdf_ranges=ranges)
        if item["sha256"] != spec["sha256"]:
            raise ValueError(f"{sid}: source hash differs; inspect the current original")
        sources[sid] = item
    entries = {}
    for key, spec in plan["evidence"].items():
        item = sources[spec["source"]]
        quote = spec.get("quote", "").strip()
        if "at" not in spec:
            needle = normalized(quote)
            found = [i for i, unit in enumerate(item["units"],1) if needle and needle in normalized(unit)]
            if len(found) != 1:
                raise ValueError(f"{key}: quote found in {len(found)} source units; inspect and specify at")
            spec = {**spec, "at": found[0]}
        start = spec["at"]
        end = spec.get("through", start)
        if not 1 <= start <= end <= len(item["units"]):
            raise ValueError(f"{key}: invalid {item['unit']} range {start}..{end}")
        text = "\n".join(item["units"][start - 1:end])
        finding = "quote verified"
        if "slide_cell" in spec:
            location = spec["slide_cell"]
            if (item["unit"]!="slide" or start!=end or not quote or not isinstance(location,list) or len(location)!=3
                    or any(type(v) is not int or v<1 for v in location)):
                raise ValueError(f"{key}: specify slide_cell as [shape_id, row, column] on one presentation page")
            shape_id, row, column = location
            tables = [s["table"] for s in item["existing_slides"][start-1]["shapes"]
                      if s["id"]==shape_id and "table" in s]
            if len(tables)!=1 or row>len(tables[0]) or column>len(tables[0][row-1]):
                raise ValueError(f"{key}: no unique table cell at slide {start}, {location}")
            if normalized(tables[0][row-1][column-1])!=normalized(quote):
                raise ValueError(f"{key}: value differs at slide {start}, {location}")
            finding = "presentation cell verified"
        elif "cell_box" in spec:
            if item["unit"] != "PDF page" or start != end or not quote:
                raise ValueError(f"{key}: a PDF table cell needs one page and a quoted value")
            x0, y0, x1, y1 = spec["cell_box"]
            if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
                raise ValueError(f"{key}: invalid cell_box")
            with fitz.open(item["path"]) as doc:
                page = doc[start-1]
                w, h = page.rect.width, page.rect.height
                box = fitz.Rect(x0*w, y0*h, x1*w, y1*h) * page.derotation_matrix
                actual = page.get_text("text", clip=box)
            if normalized(actual) != normalized(quote):
                raise ValueError(f"{key}: PDF cell on page {start} contains {actual.strip()!r}, expected {quote!r}")
            finding = "PDF cell verified"
        elif "column" in spec:
            rows = item.get("records", [])
            header = spec["column"]
            if start != end or not rows or rows[0].count(header) != 1 or start == 1:
                raise ValueError(f"{key}: specify a single data record and unique column header")
            column = rows[0].index(header)
            row = rows[start-1]
            if column >= len(row) or not quote or normalized(quote) != normalized(row[column]):
                raise ValueError(f"{key}: value differs at record {start}, column {header!r}")
            finding = "source cell verified"
        elif quote:
            if normalized(quote) not in normalized(text):
                raise ValueError(f"{key}: quote absent at {item['unit']} {start}..{end}")
        elif item["unit"] == "PDF page" and start == end and spec.get("visual_observation") and spec.get("crop"):
            finding = "visual reading by author; crop retained for review"
        else:
            raise ValueError(f"{key}: supply original quote or a visually inspected PDF crop")
        if "crop" in spec:
            x0, y0, x1, y1 = spec["crop"]
            if item["unit"] != "PDF page" or start != end or not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
                raise ValueError(f"{key}: invalid normalized single-page PDF crop")
        entries[key] = {**spec, "unit": item["unit"], "check": finding, "sha256": item["sha256"]}
    return sources, entries


# Include the unit with a number wherever the source and presentation share a
# conventional scientific unit. Leave translations/conversions to explicit review.
QUANTITY = re.compile(
    r"(?<![A-Za-z0-9_.])[-+−]?\d+(?:[.,]\d+)*(?:[eE][+-]?\d+)?"
    r"(?:\s*(?:%|‰|°[CF]|[kMGTcmnµμup]?(?:mol|Hz|Pa|W|V|A|J|N|g|m|s|L)"
    r"(?:/[kMGTcmnµμup]?(?:mol|Hz|Pa|W|V|A|J|N|g|m|s|L))?|h|K)(?![a-zA-Z]))?"
)


def quantity_tokens(value):
    value = unicodedata.normalize("NFKC", value).replace("−", "-")
    return {normalized(m.group()) for m in QUANTITY.finditer(value)}


def check_claim(claim, entries):
    text, refs = claim["text"], claim["refs"]
    if not text.strip() or not refs or any(key not in entries for key in refs):
        raise ValueError(f"missing text or unresolved source for {text!r}: {refs}")
    evidence = " ".join(entries[key].get("quote", "") or entries[key].get("visual_observation", "") for key in refs)
    missing = quantity_tokens(text) - quantity_tokens(evidence)
    if missing and not claim.get("quantity_explanation", "").strip():
        raise ValueError(f"{text!r}: number/unit {sorted(missing)} absent from cited excerpt; correct or explain conversion")
    return text
