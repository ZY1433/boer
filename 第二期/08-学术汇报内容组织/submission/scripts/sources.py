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
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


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


def shape_info(shape):
    """Inventory one top-level object. Keep text and table cells separate for citation."""
    obj = {"shape_id": shape.shape_id, "name": shape.name, "type": shape.shape_type.name,
           "text": shape.text if shape.has_text_frame else None}
    if shape.is_placeholder:
        obj["slot"] = shape.placeholder_format.idx
    if shape.has_table:
        obj["rows"] = [[cell.text for cell in row.cells] for row in shape.table.rows]
    if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
        obj["children"] = [shape_info(child) for child in shape.shapes]
    return obj


def shape_texts(obj):
    if obj["text"] and obj["text"].strip():
        yield obj["text"]
    for row in obj.get("rows", []):
        yield from (cell for cell in row if cell.strip())
    for child in obj.get("children", []):
        yield from shape_texts(child)


def index(path, pdf_ranges=None, *, keep_blocks=False):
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
        result.update(unit="PPTX slide", units=[], existing_slides=[])
        for slide in deck.slides:
            shapes = [shape_info(s) for s in slide.shapes]
            notes = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
            result["existing_slides"].append({"layout": slide.slide_layout.name, "shapes": shapes,
                                              "notes": notes.text if notes is not None else ""})
            result["units"].append("\n".join(t for obj in shapes for t in shape_texts(obj)))
        return result
    if ext == ".pdf":
        with fitz.open(path) as doc:
            if doc.needs_pass:
                raise ValueError(f"encrypted PDF: {path}")
            # Keep physical page numbers stable. Interactive inspection reads the
            # whole paper; a build needs only the pages cited by its plan.
            units, blocks = [""] * len(doc), {}
            for i in range(len(doc)):
                if pdf_ranges is not None and not any(start <= i+1 <= end for start, end in pdf_ranges):
                    continue
                page = doc[i]
                # Layout sorting can splice the opposite column into a sentence.
                # Keep native paragraphs intact for inspection and exact matches.
                fragments = [b for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
                if pdf_ranges is None:
                    units[i] = "\n".join(b[4].rstrip() for b in fragments)
                    if keep_blocks:
                        result.setdefault("blocks", {})[i+1] = [b[4] for b in fragments]
                else:
                    units[i] = page.get_text(sort=True)
                    blocks[i+1] = [(b[5], normalized(b[4])) for b in fragments]
            if pdf_ranges is not None:
                result["paragraphs"] = blocks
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


def locate_excerpt(item, spec):
    """Expand a reviewed, unique sentence cue without joining distinct source objects."""
    cue = normalized(spec["find"])
    if not cue or set(spec) - {"find", "source", "label", "at", "part", "shape_id"}:
        raise ValueError("find needs one nonempty cue; use quote for a manual address")
    if "at" in spec and (type(spec["at"]) is not int or spec["at"] < 1):
        raise ValueError("find.at must be a physical unit number starting at one")
    if item["unit"] == "record":
        raise ValueError("use explicit row/column bindings for a data table")
    found = []
    for at, text in enumerate(item["units"], 1):
        if spec.get("at", at) != at:
            continue
        if item["unit"] == "PPTX slide":
            slide = item["existing_slides"][at-1]
            chunks = [(s, {"part": "slide", "shape_id": obj["shape_id"]})
                      for obj in slide["shapes"] for s in shape_texts(obj)]
            chunks.append((slide["notes"], {"part": "notes"}))
        elif item["unit"] == "PDF page":
            chunks = [(chunk, {}) for chunk in item["blocks"][at]]
        else:
            chunks = [(text, {})]
        for chunk, where in chunks:
            if any(k in spec and spec[k] != where.get(k) for k in ("part", "shape_id")):
                continue
            if item["unit"] == "PDF page":
                chunk = " ".join(chunk.splitlines())
            for sentence in re.split(r"(?<=[。！？])|(?<=[.!?])\s+|[\r\n\v]+", chunk):
                if cue in normalized(sentence):
                    found.append({"at": at, **where, "quote": sentence.strip()})
    if len(found) != 1:
        raise ValueError(f"{spec['source']}: cue {spec['find']!r} matched {len(found)} sentences; narrow by at or give an exact quote")
    return {"source": spec["source"], "label": spec.get("label", spec["find"]), **found[0]}


def resolve_excerpts(evidence, paths):
    unresolved = {v["source"] for v in evidence.values() if "find" in v}
    scans = {sid: index(paths[sid], keep_blocks=True) for sid in unresolved}
    for key, spec in evidence.items():
        if "find" in spec:
            evidence[key] = locate_excerpt(scans[spec["source"]], spec)


def checked_evidence(plan, base):
    sources = {}
    for key, spec in plan["evidence"].items():
        if spec.get("source") not in plan["sources"]:
            raise ValueError(f"{key}: fill in an existing source ID")
        if type(spec.get("at")) is not int or type(spec.get("through", spec["at"])) is not int:
            raise ValueError(f"{key}: fill in the original page, paragraph, line or record number")
    for sid, spec in plan["sources"].items():
        ranges = [(entry["at"], entry.get("through", entry["at"]))
                  for entry in plan["evidence"].values() if entry["source"] == sid]
        item = index(base / spec["path"], pdf_ranges=ranges)
        if item["sha256"] != spec["sha256"]:
            raise ValueError(f"{sid}: source hash differs; inspect the current original")
        sources[sid] = item
    entries = {}
    for key, spec in plan["evidence"].items():
        item = sources[spec["source"]]
        start = spec["at"]
        end = spec.get("through", start)
        if not 1 <= start <= end <= len(item["units"]):
            raise ValueError(f"{key}: invalid {item['unit']} range {start}..{end}")
        text = "\n".join(item["units"][start - 1:end])
        quote = spec.get("quote", "").strip()
        finding = "quote verified"
        matched = {}
        if item["unit"] == "PPTX slide":
            part = spec.get("part", "slide")
            if (part not in ("notes", "slide") or not quote or start != end
                    or any(k in spec for k in ("column", "cell_box", "crop"))):
                raise ValueError(f"{key}: cite a single PPTX slide or notes with a text quote")
            slide = item["existing_slides"][start-1]
            if part == "notes":
                if "shape_id" in spec:
                    raise ValueError(f"{key}: notes cannot cite a slide shape")
                candidates = [slide["notes"]]
            else:
                shapes = slide["shapes"]
                if "shape_id" in spec:
                    shapes = [s for s in shapes if s["shape_id"] == spec["shape_id"]]
                    if len(shapes) != 1:
                        raise ValueError(f"{key}: expected one original slide shape with this shape_id")
                candidates = [t for s in shapes for t in shape_texts(s)]
            if not any(normalized(quote) in normalized(t) for t in candidates):
                raise ValueError(f"{key}: quote absent from PPTX {part} {start} at the requested location")
            finding = f"PPTX {part} quote verified"
        elif "shape_id" in spec or "part" in spec:
            raise ValueError(f"{key}: part and shape_id require a PPTX source")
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
                matches = [(at, n) for at in range(start, end+1)
                           for n, block in item.get("paragraphs", {}).get(at, [])
                           if normalized(quote) in block]
                if not matches:
                    raise ValueError(f"{key}: quote absent at {item['unit']} {start}..{end}")
                finding = "quote verified in PDF text block"
                matched = {"matching_blocks": [{"page": at, "block": n} for at, n in matches]}
        elif item["unit"] == "PDF page" and start == end and spec.get("visual_observation") and spec.get("crop"):
            finding = "visual reading by author; crop retained for review"
        else:
            raise ValueError(f"{key}: supply original quote or a visually inspected PDF crop")
        if "crop" in spec:
            x0, y0, x1, y1 = spec["crop"]
            if item["unit"] != "PDF page" or start != end or not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
                raise ValueError(f"{key}: invalid normalized single-page PDF crop")
        entries[key] = {**spec, **matched, "unit": item["unit"], "check": finding, "sha256": item["sha256"]}
    return sources, entries


# Include the unit with a number wherever the source and presentation share a
# conventional scientific unit. Leave translations/conversions to explicit review.
QUANTITY = re.compile(
    r"(?<![A-Za-z0-9_.])[-+−]?\d+(?:[.,]\d+)*(?:[eE][+-]?\d+)?"
    r"(?:\s*(?:%|‰|°[CF]|[kMGTcmnµμup]?(?:mol|Hz|Pa|W|V|A|J|N|g|m|s|L)"
    r"(?:/[kMGTcmnµμup]?(?:mol|Hz|Pa|W|V|A|J|N|g|m|s|L))?|h|K)(?![a-zA-Z]))?"
)


def check_claim(claim, entries):
    text, refs = claim["text"], claim["refs"]
    if not text.strip() or not refs or any(key not in entries for key in refs):
        raise ValueError(f"missing text or unresolved source for {text!r}: {refs}")
    evidence = " ".join(entries[key].get("quote", "") or entries[key].get("visual_observation", "") for key in refs)
    # A derived difference may not occur verbatim in the paper. Its numbers
    # support the generated comparison only, with the labels still attached.
    for key in refs:
        if text in entries[key].get("forms", {}).values():
            evidence += " " + text
    def tokens(value):
        value = unicodedata.normalize("NFKC", value).replace("−", "-")
        return {normalized(m.group()) for m in QUANTITY.finditer(value)}
    missing = tokens(text) - tokens(evidence)
    if missing and not claim.get("quantity_explanation", "").strip():
        raise ValueError(f"{text!r}: number/unit {sorted(missing)} absent from cited excerpt; correct or explain conversion")
    return text
