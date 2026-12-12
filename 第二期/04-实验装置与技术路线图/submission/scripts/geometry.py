"""Inspect PDF text extents and the corresponding editable SVG geometry."""
from collections import defaultdict
import math
import subprocess

from lxml import etree as ET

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
                         tuple(float(line.get(k)) for k in ("xMin", "yMin", "xMax", "yMax"))))
        return "pdftotext", rows, None
    with fitz.open(pdf) as doc:
        rows = []
        sizes = []
        for run in doc[0].get_texttrace():
            if run["type"] == 3 or run.get("opacity", 1) == 0:
                continue
            if run["chars"] and run["size"] > 0:
                sizes.append(run["size"])
            if abs(run["dir"][1]) > .01 or run["dir"][0] < 0:
                rows.append(("".join(chr(c[0]) for c in run["chars"]), run["bbox"]))
                continue
            # A PDF span can hold several independently positioned text runs.
            previous = None
            chars = []
            for glyph, _, origin, bounds in run["chars"]:
                if previous and (abs(origin[1]-previous[1]) > run["size"]*.35
                                 or abs(origin[0]-previous[2]) > run["size"]*.8):
                    rows.append(join_chars(chars))
                    chars = []
                chars.append((chr(glyph), bounds))
                previous = (origin[0], origin[1], bounds[2])
            if chars:
                rows.append(join_chars(chars))
        return "PyMuPDF", rows, min(sizes, default=None)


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


def diamond_extent(box, frame):
    """Maximum normalized distance of a text corner. The diamond edge is at 1."""
    x,y,r,b = frame
    return (max(abs(2*v-x-r) for v in box[::2])/(r-x)
            + max(abs(2*v-y-b) for v in box[1::2])/(b-y))


def overlap(a, b):
    w = min(a[2], b[2])-max(a[0], b[0])
    h = min(a[3], b[3])-max(a[1], b[1])
    area = min((a[2]-a[0])*(a[3]-a[1]), (b[2]-b[0])*(b[3]-b[1]))
    return w > 1 and h > 1 and w*h > .15*area


def crosses(a, b, box):
    # Clip the segment to the interior of the label, allowing a 1 pt margin.
    lo, hi = 0., 1.
    for i in (0, 1):
        lower, upper = box[i]+1, box[i+2]-1
        delta = b[i]-a[i]
        if lower >= upper:
            return False
        if abs(delta) < 1e-9:
            if not lower < a[i] < upper:
                return False
            continue
        t1, t2 = sorted(((lower-a[i])/delta, (upper-a[i])/delta))
        lo, hi = max(lo, t1), min(hi, t2)
    return lo < hi


def audit_layout(svg, pdf, page, min_font_pt=None):
    reader, runs, smallest = pdf_text(pdf)
    project = svg_projection(svg, page)
    labels = defaultdict(list)
    frames = {}
    routes = []
    for el in svg.iter(SVG+"text"):
        string = " ".join("".join(el.itertext()).split())
        if string:
            labels[string].append(el)
    for unit in svg.xpath("//*[@id='layer.units']/*[@data-box]"):
        if project and view_is_simple(unit):
            x, y, w, h = map(float, unit.get("data-box").split())
            frames[unit] = (*project(x,y), *project(x+w,y+h))
    if project:
        for edge in svg.xpath("//*[@id='layer.connections']//*[local-name()='polyline']"):
            if view_is_simple(edge):
                coords = list(map(float, edge.get("points", "").replace(",", " ").split()))
                points = [project(x,y) for x,y in zip(coords[::2], coords[1::2])]
                routes.append((owner(edge), list(zip(points, points[1:]))))

    issues, placed = [], []
    frame = (0, 0, *page)

    def issue(kind, target, box, **details):
        issues.append({"kind": kind, "target": target, "bbox_pt": [round(a,2) for a in box], **details})

    for text, box in runs:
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
        if outside(box, frame):
            issue("page_overflow", target, box)
        if el is not None and el.getparent() in frames:
            node = el.getparent()
            diamond = node.get("data-shape") == "decision"
            if outside(box, frames[node]) or (diamond and diamond_extent(box,frames[node]) > 1):
                issue("node_text_overflow", target, box, node=owner(node))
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
    warnings = []
    threshold = min_font_pt if min_font_pt is not None else 7.0
    if smallest is None or smallest + .01 < threshold:
        finding = {"kind":"font_size_unverified" if smallest is None else "small_print",
                   "minimum_pt":smallest, "threshold_pt":threshold}
        if min_font_pt is None:
            warnings.append(finding)
        else:
            issues.append(finding)
    return {"status": "issues" if issues else "review" if warnings or not placed else "checked",
            "minimum_font_pt":smallest, "warnings":warnings,
            "reader": reader, "pdf_text_runs": len(placed), "node_frames": len(frames),
            "polyline_routes": len(routes), "issues": issues}
