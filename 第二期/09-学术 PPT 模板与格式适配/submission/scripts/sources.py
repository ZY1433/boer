"""Read source material in addressable units and verify the plan against those units."""
import csv
import hashlib
import io
import json
import re
import unicodedata
import zipfile
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree

import fitz
from pptx import Presentation
from pptx.opc.constants import CONTENT_TYPE, RELATIONSHIP_TYPE as RT


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def case_constraints(case):
    keys = ("slide_count","duration_seconds","audience","min_font_pt","page_numbers","footer",
            "slide_roles","requires_starting_deck")
    values = {k:case[k] for k in keys if k in case}
    nested = case.get("constraints", {})
    if isinstance(nested,dict):
        for key in keys:
            if key in nested:
                if key in values and values[key] != nested[key]:
                    raise ValueError(f"conflicting case constraint: {key}")
                values[key] = nested[key]
    return values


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


def slot_size(master, holder):
    direct = holder._element.xpath(".//a:lvl1pPr/a:defRPr/@sz")
    if direct:
        return int(direct[0])/100
    kind = holder.placeholder_format.type.name
    style = ("titleStyle" if kind in {"TITLE","CENTER_TITLE","VERTICAL_TITLE"} else
             "bodyStyle" if kind in {"OBJECT","BODY","VERTICAL_BODY"} else None)
    size = master._element.xpath(f".//p:{style}/a:lvl1pPr/a:defRPr/@sz") if style else []
    return int(size[0])/100 if size else None


def index(path, pdf_ranges=None):
    path = Path(path)
    result = {"path": str(path.resolve()), "sha256": digest(path)}
    ext = path.suffix.lower()
    if ext in {".pptx", ".potx"}:
        deck = open_template(path)
        result["canvas_inches"] = [deck.slide_width.inches, deck.slide_height.inches]
        result["themes"] = []
        ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
        for master in deck.slide_masters:
            theme = master.part.part_related_by(RT.THEME)
            root = ElementTree.fromstring(theme.blob)
            fonts = {}
            for role in ("majorFont", "minorFont"):
                family = root.find(f".//a:fontScheme/a:{role}", ns)
                fonts[role] = {child.get("script", child.tag.split("}")[-1]): child.get("typeface")
                               for child in family if child.get("typeface")} if family is not None else {}
            colors = root.find(".//a:clrScheme", ns)
            result["themes"].append({"master": str(master.part.partname), "part": str(theme.partname),
                                     "fonts": fonts, "colors": {c.tag.split("}")[-1]: dict(c[0].attrib)
                                        for c in colors if len(c)} if colors is not None else {}})
        result["layouts"] = [
            {"master": m, "layout": n, "name": layout.name, "slots": [
                {"idx": p.placeholder_format.idx, "type": p.placeholder_format.type.name,
                 "name": p.name, "first_level_pt":slot_size(master,p), "box_inches": [
                     round(value.inches, 3) if value is not None else None
                     for value in (p.left, p.top, p.width, p.height)]}
                for p in layout.placeholders]}
            for m, master in enumerate(deck.slide_masters)
            for n, layout in enumerate(master.slide_layouts)]
        layout_indices = {layout.part: [m, n] for m, master in enumerate(deck.slide_masters)
                          for n, layout in enumerate(master.slide_layouts)}
        result["existing_slides"] = [
            {"layout": slide.slide_layout.name, "layout_indices": layout_indices[slide.slide_layout.part],
             "title_id": slide.shapes.title.shape_id if slide.shapes.title is not None else None, "shapes": [
                {"id": s.shape_id, "name": s.name, "type": str(s.shape_type),
                 "placeholder": s.is_placeholder,
                 "native_kind": ("chart" if s.has_chart else "table" if s.has_table else
                                 {"pic": "picture", "grpSp": "group"}.get(s._element.tag.split("}")[-1])),
                 "group_text": s._element.xpath(".//p:txBody/a:p/a:r/a:t/text()") if s._element.tag.endswith("}grpSp") else [],
                 "text": s.text if s.has_text_frame else None,
                 "cells": [[c.text for c in row.cells] for row in s.table.rows] if s.has_table else None,
                 "chart_labels": s.chart._chartSpace.xpath(".//c:v/text()") if s.has_chart else None}
                for s in slide.shapes],
             "notes": slide.notes_slide.notes_text_frame.text if slide.has_notes_slide
                 and slide.notes_slide.notes_text_frame is not None else ""}
            for slide in deck.slides]
        result["unit"] = "slide"
        result["units"] = ["\n".join(t for s in page["shapes"]
                            for t in [s["text"] or "", *s["group_text"], *(s["chart_labels"] or []),
                                      *(v for row in (s["cells"] or []) for v in row)]) + "\n" + page["notes"]
                           for page in result["existing_slides"]]
        return result
    if ext == ".pdf":
        with fitz.open(path) as doc:
            if doc.needs_pass:
                raise ValueError(f"encrypted PDF: {path}")
            # Keep physical page numbers stable. Interactive inspection reads the
            # whole paper; a build needs only the pages cited by its plan.
            units, blocks = [], []
            for i in range(len(doc)):
                if pdf_ranges is not None and not any(start <= i+1 <= end for start, end in pdf_ranges):
                    units.append("")
                    blocks.append([])
                    continue
                page = doc[i]
                textpage = page.get_textpage(flags=fitz.TEXTFLAGS_TEXT)
                units.append(page.get_text(sort=True, textpage=textpage))
                blocks.append([b[4] for b in page.get_text("blocks", textpage=textpage) if b[6] == 0])
            result["pdf_blocks"] = blocks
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


def cell_context(page, box):
    """Find nearby row text and an aligned column heading in the *same* PDF block."""
    words = page.get_text("words", flags=fitz.TEXTFLAGS_TEXT)
    inside = [w for w in words if box.contains(fitz.Point((w[0]+w[2])/2, (w[1]+w[3])/2))]
    if not inside or len({w[5] for w in inside}) != 1:
        return {}
    lines = []
    for word in sorted((w for w in words if w[5] == inside[0][5]), key=lambda w: (w[1], w[0])):
        if not lines or abs(lines[-1][0][1]-word[1]) > 2:
            lines.append([])
        lines[-1].append(word)
    context = {}
    for line in lines:
        row = sorted(line, key=lambda w: w[0])
        if any(w in inside for w in row):
            labels = [w[4] for w in row if w[2] <= box.x0]
            while len(labels) > 1 and QUANTITY.fullmatch(labels[-1]):
                labels.pop()
            if labels:
                context["row"] = " ".join(labels)
            break
        above = [w[4] for w in row if w[0] < box.x1 and w[2] > box.x0]
        if above and any(c.isalpha() for c in "".join(above)):
            context["column"] = " ".join(above)
    return context


def checked_evidence(plan, base):
    sources = {}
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
        context = {}
        if "pdf_block" in spec:
            number = spec["pdf_block"]
            if (item["unit"] != "PDF page" or start != end or type(number) is not int or
                    not 1 <= number <= len(item["pdf_blocks"][start-1]) or not quote):
                raise ValueError(f"{key}: pdf_block needs a physical page, existing text block and quote")
            text = item["pdf_blocks"][start-1][number-1]
            if normalized(quote) not in normalized(text):
                raise ValueError(f"{key}: quote absent from PDF page {start}, block {number}")
            finding = "PDF text block verified"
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
                context = cell_context(page, box)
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
            context = {"column": header}
            if column and row:
                context["row"] = row[0]
            finding = "source cell verified"
        elif quote:
            if normalized(quote) not in normalized(text):
                native_text = "\n".join(b for pg in item.get("pdf_blocks", [])[start-1:end] for b in pg)
                if normalized(quote) not in normalized(native_text):
                    raise ValueError(f"{key}: quote absent at {item['unit']} {start}..{end}")
                finding = "quote verified in PDF block order"
        elif item["unit"] == "PDF page" and start == end and spec.get("visual_observation") and spec.get("crop"):
            finding = "visual reading by author; crop retained for review"
        else:
            raise ValueError(f"{key}: supply original quote or a visually inspected PDF crop")
        if "crop" in spec:
            x0, y0, x1, y1 = spec["crop"]
            if item["unit"] != "PDF page" or start != end or not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
                raise ValueError(f"{key}: invalid normalized single-page PDF crop")
        entries[key] = {**spec, "unit": item["unit"], "check": finding, "sha256": item["sha256"],
                        "cell_context": context}
    return sources, entries


# Include the unit with a number wherever the source and presentation share a
# conventional scientific unit. Leave translations/conversions to explicit review.
QUANTITY = re.compile(
    r"(?<![A-Za-z0-9_.])[-+−]?\d+(?:[.,]\d+)*(?:[eE][+-]?\d+)?"
    r"(?:\s*(?:%|‰|°[CF]|[kMGTcmnµμup]?(?:mol|Hz|Pa|W|V|A|J|N|g|m|s|L)"
    r"(?:/[kMGTcmnµμup]?(?:mol|Hz|Pa|W|V|A|J|N|g|m|s|L))?|min|h|K|dB)(?![a-zA-Z]))?"
)


def quantity_tokens(value):
    value = unicodedata.normalize("NFKC", value).replace("−", "-")
    return {normalized(m.group()) for m in QUANTITY.finditer(value)}


# Navigation labels and explicit pacing instructions do not assert measurements.
NOTE_CUES = re.compile(
    r"\b(?:slide|page|figure|fig\.?|table)\s*#?\s*\d+\b|第\s*\d+\s*[页張张]|[图表]\s*\d+"
    r"|\b(?:pause|speak)(?:\s+for)?\s+\d+(?:\.\d+)?\s*(?:s|sec(?:onds?)?|minutes?)\b"
    r"|(?:停顿|讲解用时|口播用时)\s*\d+(?:\.\d+)?\s*(?:秒|分钟)", re.I)
SMALL = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
WORD_NUMBERS = {word: i for i, word in enumerate(SMALL)}
WORD_NUMBERS.update({word: i*10 for i, word in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)})
NUMBER_WORD = "(?:" + "|".join([*WORD_NUMBERS, "hundred", "thousand"]) + ")"
COUNT = re.compile(
    rf"(?<![a-zA-Z0-9_.])(?P<n>\d+|{NUMBER_WORD}(?:[ -]+(?:and[ -]+)?{NUMBER_WORD})*)\s+"
    r"(?P<entity>sensors?|samples?|patients?|participants?|replicates?|subjects?)\b", re.I)
ZH_COUNT = re.compile(r"(?P<n>\d+|[零〇一二两三四五六七八九十百千万]+)\s*[个台名份组次]?\s*(?P<entity>传感器|样本|患者|受试者|重复实验)")
ZH_ENTITIES = dict(zip(("传感器", "样本", "患者", "受试者", "重复实验"),
                       ("sensor", "sample", "patient", "participant", "replicate"), strict=True))
UNIT_NAMES = {"毫秒": "ms", "微秒": "μs", "纳秒": "ns", "秒": "s", "分钟": "min", "小时": "h",
              "千克": "kg", "毫克": "mg", "微克": "μg", "克": "g", "毫升": "mL", "升": "L",
              "毫米": "mm", "微米": "μm", "厘米": "cm", "米": "m", "摄氏度": "°C",
              "millisecond": "ms", "microsecond": "μs", "second": "s", "minute": "min", "hour": "h"}
UNIT_WORD = re.compile(r"(?<=\d)\s*(" + "|".join(UNIT_NAMES) + r")(?:s\b)?(?![a-zA-Z])", re.I)


# A set of individual numbers loses which endpoint belongs to the original condition.
# Recognize explicit measured changes only; a confidence interval or target range is not a time series.
UP = r"rose|increased|grew|climbed|上升|升高|增加|增大|提高|升|增"
DOWN = r"fell|decreased|declined|dropped|降低|下降|减少|减小|降|减"
TREND = re.compile(rf"\b(?P<verb>rose|increased|grew|climbed|fell|decreased|declined|dropped|changed|went)\s+from\s*$", re.I)
ZH_CHANGE = re.compile(rf"\s*(?P<verb>{UP}|{DOWN}|变为|变)?\s*(?:至|到|为)?\s*$")
LABEL = re.compile(r"(?:\b(?P<en>before|after|baseline|follow-up)|(?P<zh>前|后))\s*(?:[:：=]|为|是)?\s*$", re.I)
NUMBER_UNIT = re.compile(r"([-+]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)(.*)")


def measurements(value):
    text = unicodedata.normalize("NFKC", value).replace("−", "-")
    return UNIT_WORD.sub(lambda m: " " + UNIT_NAMES[m[1].lower()], text)


def endpoint(value):
    # An ambiguous comma decimal or thousands separator needs human review.
    token = normalized(value)
    m = NUMBER_UNIT.fullmatch(token)
    if not m or "," in token:
        return None
    return Decimal(m[1]), m[2]


def ordered_changes(value):
    text = measurements(value)
    matches = list(QUANTITY.finditer(text))
    for a,b in zip(matches, matches[1:]):
        first, second = endpoint(a.group()), endpoint(b.group())
        if not first or not second or first[1] != second[1] or first == second:
            continue
        before = text[max(0,a.start()-72):a.start()]
        between = text[a.end():b.start()]
        verb = None
        trend = TREND.search(before)
        chinese = ZH_CHANGE.fullmatch(between)
        if trend and between.strip().lower() == "to":
            verb = trend["verb"].lower()
        elif re.search(r"[从由]\s*$", before) and chinese and chinese["verb"]:
            verb = chinese["verb"]
        else:
            left = LABEL.search(before)
            right = LABEL.search(between)
            if not left or not right:
                continue
            separator = between[:right.start()]
            if not re.fullmatch(r"[\s,;/，；、]*(?:(?:and|vs\.?)\s+|调整|处理|校准|干预|试验|实验)?", separator, re.I):
                continue
            baseline_labels = {"before","baseline","前"}
            a_is_base = (left["en"] or left["zh"]).lower() in baseline_labels
            b_is_base = (right["en"] or right["zh"]).lower() in baseline_labels
            if a_is_base == b_is_base:
                continue
            if b_is_base:
                first, second = second, first
        yield first, second, verb


def comparison_issues(text, excerpts):
    changes = list(ordered_changes(text))
    if not changes:
        return []
    evidence = {(a,b) for quote in excerpts for a,b,_ in ordered_changes(quote)}
    issues = []
    for a,b,verb in changes:
        pair = f"{a[0]} {a[1]} → {b[0]} {b[1]}".strip()
        if verb and ((re.fullmatch(UP, verb) and a[0] > b[0]) or
                     (re.fullmatch(DOWN, verb) and a[0] < b[0])):
            issues.append(f"{pair}: trend word contradicts the endpoint values")
        elif (b,a) in evidence and (a,b) not in evidence:
            issues.append(f"{pair}: endpoints reversed relative to the cited comparison")
    return issues


def count_value(number):
    if number.isdecimal():
        return str(int(number))
    if number.isascii():
        total = part = 0
        for word in number.replace("-", " ").split():
            if word == "hundred":
                part = (part or 1) * 100
            elif word == "thousand":
                total += (part or 1) * 1000
                part = 0
            elif word != "and":
                part += WORD_NUMBERS[word]
        return str(total + part)
    total = section = digit = 0
    for char in number.replace("两", "二").replace("〇", "零"):
        if char == "万":
            total += (section + digit) * 10000
            section = digit = 0
        elif char in "十百千":
            section += (digit or 1) * {"十": 10, "百": 100, "千": 1000}[char]
            digit = 0
        else:
            digit = "零一二三四五六七八九".index(char)
    return str(total + section + digit)


def oral_quantities(text):
    text = measurements(NOTE_CUES.sub(" ", unicodedata.normalize("NFKC", text)))
    values = set()
    def count(match):
        n = match["n"].lower()
        entity = match["entity"].lower().removesuffix("s")
        values.add(count_value(n) + " " + ZH_ENTITIES.get(entity, entity))
        return " "
    text = ZH_COUNT.sub(count, COUNT.sub(count, text))
    return values | quantity_tokens(text)


def check_notes(notes, refs, entries):
    excerpts = [entries[k].get("quote") or entries[k].get("visual_observation", "") for k in refs]
    supported = set().union(*(oral_quantities(excerpt) for excerpt in excerpts))
    accepted, issues = [], []
    for sentence in re.split(r"(?<=[。！？])|(?<=[.!?])\s+|\n+", notes):
        sentence = sentence.strip()
        if not sentence:
            continue
        missing = sorted(oral_quantities(sentence) - supported)
        if missing:
            issues.append({"sentence": sentence, "unsupported": missing, "refs": refs})
        elif problems := comparison_issues(sentence, excerpts):
            issues.append({"sentence": sentence, "unsupported": problems, "refs": refs, "reason": "comparison"})
        else:
            accepted.append(sentence)
    if not issues:
        return notes, issues
    return "\n".join(accepted) or "[讲稿数量待按原文核实 / Speaker note pending source review]", issues


SCALES = {
    "s": ("time", 1), "ms": ("time", "1e-3"), "μs": ("time", "1e-6"), "ns": ("time", "1e-9"),
    "min": ("time", 60), "h": ("time", 3600), "m": ("length", 1), "cm": ("length", "1e-2"),
    "mm": ("length", "1e-3"), "μm": ("length", "1e-6"), "nm": ("length", "1e-9"),
    "kg": ("mass", 1000), "g": ("mass", 1), "mg": ("mass", "1e-3"), "μg": ("mass", "1e-6"),
    "L": ("volume", 1), "mL": ("volume", "1e-3"), "μL": ("volume", "1e-6"),
    "%": ("fraction", "1e-2"), "‰": ("fraction", "1e-3"),
}


def supported_quantity(token, excerpts, explained=False, unit_context=()):
    """A unit may come from a caption. A prose explanation cannot change a number."""
    terms = set().union(*(quantity_tokens(measurements(t)) for t in excerpts))
    if token in terms:
        return True
    target = endpoint(token)
    if not target:
        return False
    value, unit = target
    for term in terms:
        source = endpoint(term)
        if not source:
            continue
        raw, src_unit = source
        if src_unit == unit and raw == value:
            return True
        if not explained:
            continue
        if not src_unit and unit and raw == value:
            standalone = rf"(?<![\w.]){re.escape(unit)}(?!\w)"
            if any(re.search(standalone, measurements(t)) for t in (*excerpts, *unit_context)):
                return True
        if src_unit in SCALES and unit in SCALES:
            a, scale = SCALES[src_unit]
            b, factor = SCALES[unit]
            if a == b and raw*Decimal(scale) == value*Decimal(factor):
                return True
    return False


def check_claim(claim, entries):
    text, refs = claim["text"], claim["refs"]
    if not text.strip() or not refs or any(key not in entries for key in refs):
        raise ValueError(f"missing text or unresolved source for {text!r}: {refs}")
    excerpts = [entries[key].get("quote", "") or entries[key].get("visual_observation", "") for key in refs]
    explained = bool(claim.get("quantity_explanation", "").strip())
    missing = [t for t in quantity_tokens(measurements(text)) if not supported_quantity(t, excerpts, explained)]
    if missing:
        raise ValueError(f"{text!r}: number/unit {sorted(missing)} absent from cited excerpt; check value, unit or scale")
    problems = comparison_issues(text, excerpts)
    if problems:
        raise ValueError(f"{text!r}, refs {refs}: {'; '.join(problems)}")
    return text
