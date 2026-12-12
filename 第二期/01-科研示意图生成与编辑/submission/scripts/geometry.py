"""Inspect PDF text extents and the corresponding editable SVG geometry."""
from collections import Counter, defaultdict
import math
import subprocess
import unicodedata

from lxml import etree as ET
from connections import apply, crosses, transform
from svg_print import compact

SVG = "{http://www.w3.org/2000/svg}"


def pdf_text(pdf):
    try:
        import fitz
    except ImportError:
        data = subprocess.check_output(["pdftotext", "-bbox-layout", str(pdf), "-"], timeout=40)
        root = ET.fromstring(data, ET.XMLParser(resolve_entities=False, no_network=True))
        rows = []
        for line in root.xpath("//*[local-name()='line']"):
            words = line.xpath("./*[local-name()='word']")
            rows.append((" ".join(w.text or "" for w in words),
                         tuple(float(line.get(k)) for k in ("xMin", "yMin", "xMax", "yMax")), None))
        return "pdftotext", rows
    with fitz.open(pdf) as doc:
        rows = []
        for run in doc[0].get_texttrace():
            if run["type"] == 3 or run.get("opacity", 1) == 0:
                continue
            if abs(run["dir"][1]) > .01 or run["dir"][0] < 0:
                rows.append(("".join(chr(c[0]) for c in run["chars"]), run["bbox"], run["size"]))
                continue
            # A PDF span can hold several independently positioned text runs.
            previous = None
            chars = []
            for glyph, _, origin, bounds in run["chars"]:
                if previous and (abs(origin[1]-previous[1]) > run["size"]*.35
                                 or abs(origin[0]-previous[2]) > run["size"]*.8):
                    rows.append((*join_chars(chars),run["size"]))
                    chars = []
                chars.append((chr(glyph), bounds))
                previous = (origin[0], origin[1], bounds[2])
            if chars:
                rows.append((*join_chars(chars),run["size"]))
        return "PyMuPDF", rows


def join_chars(chars):
    x0, y0, x1, y1 = zip(*(box for _, box in chars))
    return "".join(c for c, _ in chars), (min(x0), min(y0), max(x1), max(y1))


def svg_projection(svg, page):
    """Map root SVG coordinates to PDF points using SVG's viewport alignment."""
    try:
        x, y, w, h = map(float, svg.get("viewBox", "").replace(",", " ").split())
        sx, sy = page[0]/w, page[1]/h
    except (ValueError, ZeroDivisionError):
        return None
    words = svg.get("preserveAspectRatio", "xMidYMid meet").split()
    align = words[0]
    dx = dy = 0
    if align != "none":
        scale = max(sx, sy) if "slice" in words else min(sx, sy)
        sx = sy = scale
        dx = (page[0]-w*scale) * (1 if "xMax" in align else .5 if "xMid" in align else 0)
        dy = (page[1]-h*scale) * (1 if "YMax" in align else .5 if "YMid" in align else 0)
    return lambda a, b: ((a-x)*sx+dx, (b-y)*sy+dy)


def owner(node):
    return next((e.get("id") for e in [node, *node.iterancestors()] if e.get("id")), None)


def view_is_simple(node):
    return all("transform" not in el.attrib and "transform" not in el.get("style", "")
               and not (el.tag == SVG+"svg" and el.getparent() is not None)
               for el in [node, *node.iterancestors()])


def outside(box, frame, slack=.8):
    return (box[0] < frame[0]-slack or box[1] < frame[1]-slack
            or box[2] > frame[2]+slack or box[3] > frame[3]+slack)


def overlap(a, b):
    w = min(a[2], b[2])-max(a[0], b[0])
    h = min(a[3], b[3])-max(a[1], b[1])
    area = min((a[2]-a[0])*(a[3]-a[1]), (b[2]-b[0])*(b[3]-b[1]))
    return w > 1 and h > 1 and w*h > .15*area


def audit_layout(svg, pdf, page, minimum=None, native=False, targets=()):
    reader, runs = pdf_text(pdf)
    project = svg_projection(svg, page)
    labels = defaultdict(list)
    frames = {}
    routes = []
    for el in svg.iter(SVG+"text"):
        string = " ".join("".join(el.itertext()).split())
        if string:
            labels[string].append(el)
    for el in svg.iter(SVG+"rect"):
        parent = el.getparent()
        if (project and parent is not None and parent.getparent() is not None
                and (parent.getparent().get("data-native-layer") == "entities"
                     or parent.getparent().get("id") == "layer-entities" and view_is_simple(el))):
            try:
                x, y, w, h = (float(el.get(k, "0")) for k in ("x", "y", "width", "height"))
            except ValueError:
                continue
            m = transform(el)
            corners = [project(*apply(m,p)) for p in ((x,y),(x+w,y),(x,y+h),(x+w,y+h))]
            xs,ys = zip(*corners)
            frames[parent] = (min(xs), min(ys), max(xs), max(ys))
    if project:
        for edge in svg.xpath("//*[@id='layer-relations' or @data-native-layer='relations']//*[local-name()='polyline']"):
            coords = list(map(float, edge.get("points", "").replace(",", " ").split()))
            m = transform(edge)
            points = [project(*apply(m,p)) for p in zip(coords[::2], coords[1::2])]
            routes.append((owner(edge), list(zip(points, points[1:]))))

    issues, placed = [], []
    frame = (0, 0, *page)

    def issue(kind, target, box, **details):
        issues.append({"kind": kind, "target": target, "bbox_pt": [round(a,2) for a in box], **details})

    if targets:
        rendered = compact("".join(text for text,_,_ in runs))
        for target, value in targets:
            if compact(value) not in rendered:
                issue("missing_edited_text", target, frame, expected=value)
    if native:
        def glyphs(strings):
            return Counter(c for s in strings for c in unicodedata.normalize("NFKC",s) if not c.isspace())
        expected = glyphs(s for s, nodes in labels.items() for _ in nodes)
        actual = glyphs(text for text, _, _ in runs)
        if expected != actual:
            issue("pdf_glyph_mismatch", "page", frame, missing=dict(expected-actual), extra=dict(actual-expected))
    sizes = []
    for text, box, size in runs:
        text = " ".join(text.split())
        if not text:
            continue
        matches = labels.get(text, [])
        el = matches[0] if len(matches) == 1 else None
        if el is None and matches and project and all(view_is_simple(node) for node in matches):
            # Select the closest baseline among repeated instances of identical labels.
            try:
                el = min(matches, key=lambda n: math.dist(project(float(n.get("x")),float(n.get("y"))),
                             ((box[0]+box[2])/2,box[3])))
            except (TypeError, ValueError):
                pass
        target = (owner(el) if el is not None else None) or text
        if size is not None:
            sizes.append(size)
            if minimum is not None and size+.01 < minimum:
                issue("font_below_minimum", target, box, observed_pt=round(size,3), required_pt=minimum)
        if outside(box, frame):
            issue("page_overflow", target, box)
        if el is not None and el.getparent() in frames and outside(box, frames[el.getparent()]):
            issue("node_text_overflow", target, box, node=owner(el.getparent()))
        for edge_id, segments in routes:
            if any(crosses(a,b,box) for a,b in segments):
                issue("edge_through_text", target, box, edge=edge_id)
        placed.append((box, target))
    # Sweep by left edge, so labels from distant columns never need a pairwise test.
    active = []
    for box, target in sorted(placed):
        active = [(other, name) for other, name in active if other[2] > box[0]]
        for other, name in active:
            if overlap(box, other):
                issue("text_overlap", target, box, other=name, other_bbox_pt=[round(a,2) for a in other])
        active.append((box, target))
    if minimum is not None and not sizes and project and native:
        # Poppler's bbox output omits font sizes. Native SVG uses numeric font sizes.
        for el in svg.iter(SVG+"text"):
            matrix = transform(el)
            size = float(el.get("font-size"))
            measured = math.dist(project(*apply(matrix,(0,0))),project(*apply(matrix,(0,size))))
            if measured+.01 < minimum:
                issue("font_below_minimum", owner(el), frame, projected_pt=round(measured,3), required_pt=minimum)
    return {"status": "issues" if issues else "checked" if placed else "review",
            "minimum_pdf_font_pt": round(min(sizes),3) if sizes else None, "required_minimum_pt": minimum,
            "reader": reader, "edited_labels_checked":len(targets),
            "pdf_text_runs": len(placed), "node_frames": len(frames),
            "polyline_routes": len(routes), "issues": issues}
