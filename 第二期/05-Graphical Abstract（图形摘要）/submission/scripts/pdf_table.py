"""Read a scalar in the intersection of a named row and a named PDF column."""
import math
import subprocess
from decimal import Decimal, InvalidOperation
from functools import lru_cache

from lxml import etree as ET


@lru_cache(maxsize=8)
def page_words(path, page, fingerprint):
    """Cache per source revision. Coordinates are PDF points from top left."""
    if type(page) is not int or page < 1:
        raise ValueError("table page numbers start at 1")
    try:
        import fitz
    except ImportError:
        proc = subprocess.run(["pdftotext","-bbox-layout","-f",str(page),"-l",str(page),
                               str(path),"-"],capture_output=True,timeout=60)
        if proc.returncode:
            raise ValueError(f"could not read PDF page {page} with pdftotext")
        root = ET.fromstring(proc.stdout, ET.XMLParser(no_network=True,resolve_entities=False))
        return [(*[float(el.attrib[k]) for k in ("xMin","yMin","xMax","yMax")],el.text)
                for el in root.xpath("//*[local-name()='word']") if el.text]
    with fitz.open(path) as doc:
        if page > len(doc):
            raise ValueError(f"page {page} outside the supplied PDF")
        return [word[:5] for word in doc[page-1].get_text("words")]


def region_rows(words, region):
    x0,y0,x1,y1 = map(float, region)
    if not 0 <= x0 < x1 or not 0 <= y0 < y1 or not all(map(math.isfinite,(x1,y1))):
        raise ValueError("table region must be [left, top, right, bottom] in PDF points")
    lines = []
    for word in sorted(words, key=lambda w: (w[1]+w[3],w[0])):
        x,y = (word[0]+word[2])/2, (word[1]+word[3])/2
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            continue
        if not lines or y-lines[-1][0] > (word[3]-word[1])*.35:
            lines.append((y, []))
        lines[-1][1].append(word)
    return [sorted(group,key=lambda word: word[0]) for _,group in lines]


def table_cell(path, item, digest):
    spec = item["table"]
    words = page_words(path, item["page"], digest)
    rows = region_rows(words, spec["region"])
    target = spec["row"].split()
    column = spec["column"]
    headers = [(i,w) for i,row in enumerate(rows) for w in row if w[4] == column]
    if len(headers) != 1:
        raise ValueError(f"{column}: expected one column header in region, found {len(headers)}")
    index, header = headers[0]
    unit = spec["unit"]
    if not unit or unit not in [w[4] for row in rows[:index+1] for w in row]:
        raise ValueError(f"{unit}: unit absent from selected header")
    matches = [row for row in rows[index+1:] if [w[4] for w in row[:len(target)]] == target]
    if not target or len(matches) != 1:
        raise ValueError(f"{spec['row']}: supply a unique complete row label in the selected region")
    row = matches[0]
    if len(row) > len(target):
        last, following = row[len(target)-1:len(target)+1]
        if following[0]-last[2] < (last[3]-last[1])*.5:
            raise ValueError(f"{spec['row']}: verify the complete row label and separation from data")
    # A blank cell must stay blank. Never take the next occupied column.
    cells = [w for w in row[len(target):] if header[0] <= (w[0]+w[2])/2 <= header[2]]
    if len(cells) != 1:
        raise ValueError(f"{spec['row']} / {column}: missing or ambiguous cell in header bounds")
    value = cells[0][4]
    try:
        scalar = Decimal(value.replace("−","-"))
    except InvalidOperation:
        raise ValueError(f"{column}: inspect non-scalar cell {value!r} visually") from None
    if not scalar.is_finite() or ("expected" in spec and str(spec["expected"]) != value):
        raise ValueError(f"{spec['row']} / {column}: verify printed value {value!r} against the request")
    return {"row":{"label":" ".join(target),"value":value,"unit":unit,"measure":unit,"condition":column},
            "table":spec, "cell_box_pt":cells[0][:4], "header_box_pt":header[:4],
            "row_box_pt":[row[0][0],row[0][1],row[len(target)-1][2],row[len(target)-1][3]],
            "check":"PDF row and column intersection matched"}
