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
from pptx.opc.constants import CONTENT_TYPE
from reading import check_crop, check_exhibit_mentions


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


def index(path, pdf_ranges=None):
    path = Path(path)
    result = {"path": str(path.resolve()), "sha256": digest(path)}
    ext = path.suffix.lower()
    if ext in {".pptx", ".potx"}:
        deck = open_template(path)
        layout_ids = {layout.part: [m, n] for m, master in enumerate(deck.slide_masters)
                      for n, layout in enumerate(master.slide_layouts)}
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
        result["existing_slides"] = [
            {"layout": slide.slide_layout.name, "binding": layout_ids[slide.slide_layout.part], "shapes": [
                {"name": s.name, "text": s.text if s.has_text_frame else None,
                 "slot": s.placeholder_format.idx if s.is_placeholder else None} for s in slide.shapes]}
            for slide in deck.slides]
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


def quote_present(quote, text):
    needle = normalized(quote)
    if not needle or needle not in normalized(text):
        return False
    if not (needle[0].isdigit() or needle[-1].isdigit()):
        return True
    # Preserve whitespace between adjacent table values: "2 ms" must not
    # be certified by "12 ms", even when the PDF breaks a line.
    haystack = unicodedata.normalize("NFKC", text).replace("\u00ad", "")
    pattern = r"\s*".join(re.escape(c) for c in needle)
    if needle[0].isdigit():
        pattern = r"(?<![\d−-])(?<!\d\.)" + pattern
    if needle[-1].isdigit():
        pattern += r"(?!\d|\.\d)"
    return re.search(pattern, haystack) is not None


def locate_cells(path, at, values):
    """Return all matching PDF words with a local row cue, never pick among duplicates."""
    with fitz.open(path) as doc:
        if not 1 <= at <= len(doc):
            raise ValueError(f"physical page must be in 1..{len(doc)}")
        page = doc[at-1]
        words = sorted(page.get_text("words"), key=lambda word: (word[1], word[0]))
        groups = {value: [] for value in values}
        w, h = page.rect.width, page.rect.height
        for x0, y0, x1, y1, word, *_ in words:
            if word not in groups:
                continue
            box = (fitz.Rect(x0, y0, x1, y1) * page.rotation_matrix + (-.4, -.4, .4, .4)) & page.rect
            line = sorted((p for p in words if abs(p[1]+p[3]-y0-y1) < 6 and abs(p[0]-x0) < 250),
                          key=lambda p: p[0])
            groups[word].append({"at": at, "quote": word, "row_hint": " ".join(p[4] for p in line),
                                 "cell_box": [box.x0/w, box.y0/h, box.x1/w, box.y1/h]})
    return groups


def checked_evidence(plan, base):
    sources = {}
    for sid, spec in plan["sources"].items():
        ranges = [(entry["at"], entry.get("through", entry["at"]))
                  for entry in plan["evidence"].values() if entry["source"] == sid]
        item = index(base / spec["path"], pdf_ranges=ranges)
        if item["sha256"] != spec["sha256"]:
            raise ValueError(f"{sid}: source hash differs; inspect the current original")
        if spec.get("display"):
            item["display"] = spec["display"]
        sources[sid] = item
    entries, original_order, visual_pages = {}, {}, {}
    for key, spec in plan["evidence"].items():
        item = sources[spec["source"]]
        start = spec["at"]
        end = spec.get("through", start)
        if not 1 <= start <= end <= len(item["units"]):
            raise ValueError(f"{key}: invalid {item['unit']} range {start}..{end}")
        text = "\n".join(item["units"][start - 1:end])
        quote = spec.get("quote", "").strip()
        finding = "quote verified"
        if "cell_box" in spec:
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
            found = quote_present(quote, text)
            if not found and item["unit"] == "PDF page":
                # Sorting by y can interleave independent columns. Try the original
                # PDF stream order on exactly the same physical page(s).
                loc = (item["path"], start, end)
                if loc not in original_order:
                    with fitz.open(item["path"]) as doc:
                        original_order[loc] = "\n".join(doc[i].get_text() for i in range(start-1, end))
                found = quote_present(quote, original_order[loc])
                finding = "quote verified in PDF stream order"
            if not found:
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
        if "crop" in spec:
            entries[key]["visual_check"] = check_crop(spec, item["path"], visual_pages)
    return sources, entries


# Include the unit with a number wherever the source and presentation share a
# conventional scientific unit. Leave translations/conversions to explicit review.
QUANTITY = re.compile(
    r"(?<![A-Za-z0-9_.])[-+−]?\d+(?:[.,]\d+)*(?:[eE][+-]?\d+)?"
    r"(?:\s*(?:%|‰|°[CF]|[kMGTcmnµμup]?(?:mol|Hz|Pa|W|V|A|J|N|g|m|s|L)"
    r"(?:/[kMGTcmnµμup]?(?:mol|Hz|Pa|W|V|A|J|N|g|m|s|L))?(?:\^?[23])?|h|K)(?![a-zA-Z]))?"
)


def check_claim(claim, entries):
    text, refs = claim["text"], claim["refs"]
    if not text.strip() or not refs or any(key not in entries for key in refs):
        raise ValueError(f"missing text or unresolved source for {text!r}: {refs}")
    check_exhibit_mentions(text, refs, entries)
    evidence = " ".join(entries[key].get("quote", "") or entries[key].get("visual_observation", "") for key in refs)
    def tokens(value):
        value = unicodedata.normalize("NFKC", value).replace("−", "-")
        return {normalized(m.group()).replace("^", "") for m in QUANTITY.finditer(value)}
    missing = tokens(text) - tokens(evidence)
    if missing and not claim.get("quantity_explanation", "").strip():
        raise ValueError(f"{text!r}: number/unit {sorted(missing)} absent from cited excerpt; correct or explain conversion")
    return text
