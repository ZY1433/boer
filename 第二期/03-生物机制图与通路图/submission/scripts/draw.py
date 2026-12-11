"""Render a reviewed, source-bound mechanism model to editable SVG."""
from collections import defaultdict
from bisect import bisect_right
from math import hypot, ceil, isfinite
import re
import unicodedata
import xml.etree.ElementTree as ET

from evidence import unique, evidence

# Labels, end geometry and colour are shared by plot and legend.
STYLES = {
    "activation": ("activation", "arrow", "#176454"),
    "inhibition": ("inhibition", "bar", "#9a3443"),
    "binding": ("binding", "none", "#485970"),
    "association": ("association", "none", "#64748b"),
    "modification": ("modification", "diamond", "#76488b"),
    "transport": ("transport", "open", "#276b91"),
    "recruitment": ("recruitment", "open", "#79581f"),
    "conversion": ("conversion", "arrow", "#454d64"),
    "unknown": ("unresolved relation", "none", "#646971"),
}
INK = "#1e3448"
W, H = 188, 76
DX = 286


def el(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {k.replace("_", "-"): str(v) for k, v in attrs.items()})


def label(parent, x, y, value, size=15, **attrs):
    attrs.setdefault("fill", INK)
    el(parent, "text", x=x, y=y, font_size=size, **attrs).text = str(value)


def ink_for(fill):
    channels = [int(fill[i:i+2], 16)/255 for i in (1, 3, 5)]
    linear = [c/12.92 if c <= .04045 else ((c+.055)/1.055)**2.4 for c in channels]
    luminance = sum(c*w for c, w in zip(linear, (.2126, .7152, .0722)))
    return "#000000" if luminance > .179 else "#ffffff"


def numeric_bins(scale, sources):
    evidence(scale, sources)
    bounds = scale["bounds"]
    colors = scale["colors"]
    if (not bounds or any(type(b) not in (int, float) or not isfinite(b) for b in bounds)
            or bounds != sorted(set(bounds)) or len(colors) != len(bounds)+1
            or any(not re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in colors)):
        raise ValueError("scale needs increasing finite bounds and one more RGB color than bounds")
    titles = [f"x < {bounds[0]}"] + [f"{a} ≤ x < {b}" for a,b in zip(bounds, bounds[1:])] + [f"x ≥ {bounds[-1]}"]
    return list(zip(colors, titles))


def units(s):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def wrap(s, limit):
    lines = []
    line = ""
    for word in re.findall(r"[A-Za-z0-9_./+-]+|.", s):
        if line and units(line + word) > limit:
            lines.append(line.strip())
            line = ""
        for c in word:
            if units(line + c) > limit:
                lines.append(line.strip())
                line = ""
            line += c
    return lines + [line.strip()]


def edge_shape(g, points, kind, uncertain):
    _, end, color = STYLES[kind]
    if uncertain or kind == "unknown":
        # Explicit segments survive SVG importers that drop dasharray on polylines.
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            length = hypot(bx-ax, by-ay)
            for offset in range(0, ceil(length), 10):
                lo, hi = offset/length, min(offset+6, length)/length
                el(g, "line", x1=ax+(bx-ax)*lo, y1=ay+(by-ay)*lo,
                   x2=ax+(bx-ax)*hi, y2=ay+(by-ay)*hi, stroke=color, stroke_width=2.4)
    else:
        coords = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
        el(g, "polyline", points=coords, fill="none", stroke=color, stroke_width=2.4,
           stroke_linejoin="round")
    (x0, y0), (x, y) = points[-2:]
    length = hypot(x - x0, y - y0)
    if length == 0:
        raise ValueError("zero-length final edge segment")
    ux, uy = (x - x0) / length, (y - y0) / length

    def pt(back, side):
        return f"{x - ux * back - uy * side:.2f},{y - uy * back + ux * side:.2f}"

    if end == "bar":
        el(g, "polyline", points=f"{pt(2, 8)} {pt(2, -8)}", fill="none", stroke=color, stroke_width=3.5)
    elif end != "none":
        corners = [pt(10, 5), pt(0, 0), pt(10, -5)]
        if end == "diamond":
            corners.append(pt(17, 0))
        tag = "polyline" if end == "open" else "polygon"
        el(g, tag, points=" ".join(corners), fill="none" if end == "open" else color, stroke=color)


def crosses(p, q, center, width, height):
    # Parametric segment clipped against the interior of a label box.
    lo, hi = 0.0, 1.0
    for a, b, c, half in zip(p, q, center, (width / 2, height / 2)):
        if a == b:
            if abs(a - c) >= half:
                return False
        else:
            i, j = sorted(((c - half - a) / (b - a), (c + half - a) / (b - a)))
            lo, hi = max(lo, i), min(hi, j)
    return lo < hi


def port(c, dest, h):
    dx, dy = dest[0] - c[0], dest[1] - c[1]
    factor = max(abs(dx) / (W / 2 + 2), abs(dy) / (h / 2 + 2))
    if factor == 0:
        raise ValueError("edge needs a distinct bend or endpoint")
    return (c[0] + dx / factor, c[1] + dy / factor)


def draw(model, sources):
    nodes, edges = unique(model["nodes"]), unique(model["edges"])
    lanes = unique(model["lanes"])
    if not nodes or not lanes:
        raise ValueError("at least one node and layout lane required")
    palette = unique(model.get("palette", []))
    scale = model.get("scale")
    bins = numeric_bins(scale, sources) if scale is not None else []
    for item in palette.values():
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", item["fill"]):
            raise ValueError(f"invalid RGB colour {item['fill']}")
        evidence(item, sources)
    cells = defaultdict(list)
    heights, lines = {}, {}
    for key, n in nodes.items():
        evidence(n, sources)
        if n["lane"] not in lanes or type(n["column"]) is not int or n["column"] < 0:
            raise ValueError(f"{key}: invalid lane or column")
        if "class" in n and n["class"] not in palette:
            raise ValueError(f"{key}: unknown palette class")
        if "measurement" in n and (not bins or "class" in n or "value" in n or
                type(n["measurement"]) not in (int, float) or not isfinite(n["measurement"])):
            raise ValueError(f"{key}: measurement requires a finite value and its own numeric scale")
        cells[n["lane"], n["column"]].append(key)
        lines[key] = wrap(n["label"], 17)
        heights[key] = H + 22 * (len(lines[key]) - 1)
    columns = max(n["column"] for n in nodes.values()) + 1
    width = max(760, 140 + DX * columns)
    svg = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "font-family": model.get("font", "sans-serif")})
    el(svg, "title").text = model["title"]
    bg = el(svg, "rect", width="100%", height="100%", fill="#ffffff")
    compartments = el(svg, "g", id="compartments")
    arcs = el(svg, "g", id="interactions")
    entities = el(svg, "g", id="entities")
    legend = el(svg, "g", id="legend")
    header = wrap(model["title"], max(32, int((width - 80) / 16)))
    for i, line in enumerate(header):
        label(svg, 36, 42 + 30*i, line, 25, font_weight="bold")
    y = 68 + 30*(len(header)-1)
    centers = {}
    for i, (key, lane) in enumerate(lanes.items()):
        columns_here = [(c, ids) for (k, c), ids in cells.items() if k == key]
        lane_height = 94 + max((sum(heights[n] + 40 for n in ids) for _, ids in columns_here), default=40)
        group = el(compartments, "g", id="lane-" + key)
        if "evidence" in lane:
            group.set("data-evidence", evidence(lane, sources))
        el(group, "rect", x=24, y=y, width=width-48, height=lane_height, rx=12,
           fill=["#eef4f8", "#f2f6f1"][i % 2], stroke="#cad6db")
        label(group, 40, y+26, lane["label"], 15, font_weight="bold")
        for col, ids in columns_here:
            top = y + 70
            for n in ids:
                centers[n] = (154 + DX*col, top + heights[n]/2)
                top += heights[n] + 40
        y += lane_height + 12
    for key, n in nodes.items():
        x, cy = centers[key]
        h = heights[key]
        fill = palette[n["class"]]["fill"] if "class" in n else "#ffffff"
        value = n.get("value")
        if "measurement" in n:
            value = f"{n['measurement']} {scale.get('unit', '')}".strip()
            fill = bins[bisect_right(scale["bounds"], n["measurement"])][0]
        color = ink_for(fill)
        g = el(entities, "g", id="node-" + key, data_evidence=evidence(n, sources), data_lane=n["lane"])
        el(g, "title").text = n["label"] + " | " + " ".join(n["evidence"])
        el(g, "rect", x=x-W/2, y=cy-h/2, width=W, height=h, rx=12, fill=fill, stroke=INK, stroke_width=1.6)
        label(g, x, cy-h/2+19, n["kind"], 12, text_anchor="middle", fill=color)
        for i, line in enumerate(lines[key]):
            label(g, x, cy-h/2+45+22*i, line, 17, font_weight="bold", text_anchor="middle", fill=color)
        if value is not None:
            label(g, x, cy+h/2-8, value, 13, text_anchor="middle", fill=color)
    warnings = []
    used = {}
    for key, e in edges.items():
        a, b, kind = e["from"], e["to"], e["kind"]
        if kind not in STYLES or a not in centers or b not in centers:
            raise ValueError(f"{key}: unknown endpoint or relation type")
        g = el(arcs, "g", id="edge-" + key, data_from=a, data_to=b, data_kind=kind,
               data_evidence=evidence(e, sources))
        start, end = centers[a], centers[b]
        bends = [tuple(p) for p in e.get("via", [])]
        if not bends and start[0] >= end[0] and start[1] == end[1]:
            roof = start[1] - max(heights[a], heights[b])/2 - 20
            bends = [(start[0]+32, roof), (end[0]-32, roof)]
        route = [start, *bends, end]
        route[0] = port(start, route[1], heights[a])
        route[-1] = port(end, route[-2], heights[b])
        if any(not (0 <= x <= width and 0 <= yy <= y) for x, yy in route):
            raise ValueError(f"{key}: waypoint outside drawing")
        edge_shape(g, route, kind, e.get("uncertain", False))
        for other, c in centers.items():
            if other not in (a, b) and any(crosses(p, q, c, W, heights[other]) for p, q in zip(route, route[1:])):
                warnings.append(f"{key} crosses node {other}; adjust via or columns")
        tag = e.get("label", STYLES[kind][0])
        el(g, "title").text = tag
        used[kind] = True
        p, q = max(zip(route, route[1:]), key=lambda pair: hypot(pair[1][0]-pair[0][0], pair[1][1]-pair[0][1]))
        lx, ly = e.get("label_at", [(p[0]+q[0])/2, (p[1]+q[1])/2-5])
        label(g, lx, ly, tag, 12, text_anchor="middle", font_weight="bold")
    y += 20
    label(legend, 36, y, model.get("legend_title", "Legend"), 16, font_weight="bold")
    items = [("edge", k, STYLES[k][0]) for k in used]
    if any(e.get("uncertain") or e["kind"] == "unknown" for e in edges.values()):
        items.append(("uncertain", None, "uncertain"))
    items += [("fill", v["fill"], v["label"]) for v in palette.values()]
    if bins:
        items += [("fill", color, f"{scale['variable']} ({scale['unit']}) · {title}") for color, title in bins]
    cols = max(1, int((width - 72) / max(180, max((70+9*units(s) for _, _, s in items), default=180))))
    for i, (typ, key, title) in enumerate(items):
        x = 36 + (i % cols) * ((width-72)/cols)
        yy = y + 26 + (i // cols)*29
        if typ == "fill":
            el(legend, "rect", x=x, y=yy-8, width=32, height=16, fill=key, stroke=INK)
        else:
            edge_shape(legend, [(x, yy), (x+32, yy)], key or "unknown", typ=="uncertain")
        label(legend, x+43, yy+5, title, 14)
    height = int(y + 30 + 29 * ceil(len(items)/cols))
    svg.attrib.update(width=str(width), height=str(height), viewBox=f"0 0 {width} {height}")
    bg.attrib.update(width=str(width), height=str(height))
    return ET.tostring(svg, encoding="utf-8", xml_declaration=True), warnings
