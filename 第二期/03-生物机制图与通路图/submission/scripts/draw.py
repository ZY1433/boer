"""Render a reviewed, source-bound mechanism model to editable SVG."""
from collections import defaultdict
from functools import partial
from math import hypot, ceil, isfinite
import re
import unicodedata
import xml.etree.ElementTree as ET

from evidence import unique, evidence
from routing import branch_path, branch_ports, parallel_slots, place_label, route_edge
from table_evidence import measurement

# Labels, end geometry and colour are shared by plot and legend.
STYLES = {
    "activation": ("activation", "arrow", "#176454"),
    "inhibition": ("inhibition", "bar", "#9a3443"),
    "binding": ("binding", "none", "#485970"),
    "association": ("association", "none", "#64748b"),
    "modification": ("modification", "diamond", "#76488b"),
    "phosphorylation": ("phosphorylation", "diamond", "#76488b"),
    "ubiquitination": ("ubiquitination", "diamond", "#83421f"),
    "transport": ("transport", "open", "#276b91"),
    "recruitment": ("recruitment", "open", "#79581f"),
    "conversion": ("conversion", "arrow", "#454d64"),
    "unknown": ("unresolved relation", "none", "#646971"),
}
INK = "#1e3448"
UNBINNED = "#e5e7eb"
MIN_WIDTH, H = 188, 76
MIN_GAP = 98


def el(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {k.replace("_", "-"): str(v) for k, v in attrs.items()})


def label(parent, x, y, value, size=15, **attrs):
    attrs.setdefault("fill", INK)
    if "id" not in attrs:
        attrs["id"] = f"label{len(parent.findall('text'))+1}-{parent.get('id', 'heading')}"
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


def text_width(text, size):
    """Estimate glyph advances before routing, without requiring an installed font."""
    em = 0
    for ch in str(text):
        if unicodedata.combining(ch):
            continue
        if unicodedata.east_asian_width(ch) in "WF" or ch in "MW@%":
            em += 1
        elif ch in " .,:;|!'iltI":
            em += .34
        elif ch.isupper() or ch in "mw":
            em += .8
        else:
            em += .6
    return ceil(em*size)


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


def edge_shape(g, points, kind, uncertain, key):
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
        el(g, "polyline", id="path-"+key, points=coords, fill="none", stroke=color, stroke_width=2.4,
           stroke_linejoin="round")
    (x0, y0), (x, y) = points[-2:]
    length = hypot(x - x0, y - y0)
    if length == 0:
        raise ValueError("zero-length final edge segment")
    ux, uy = (x - x0) / length, (y - y0) / length

    def pt(back, side):
        return f"{x - ux * back - uy * side:.2f},{y - uy * back + ux * side:.2f}"

    if end == "bar":
        el(g, "polyline", id="tip-"+key, points=f"{pt(2, 8)} {pt(2, -8)}", fill="none", stroke=color, stroke_width=3.5)
    elif end != "none":
        corners = [pt(10, 5), pt(0, 0), pt(10, -5)]
        if end == "diamond":
            corners.append(pt(17, 0))
        tag = "polyline" if end == "open" else "polygon"
        el(g, tag, id="tip-"+key, points=" ".join(corners), fill="none" if end == "open" else color, stroke=color)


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


def port(c, dest, h, width):
    dx, dy = dest[0] - c[0], dest[1] - c[1]
    factor = max(abs(dx) / (width / 2 + 2), abs(dy) / (h / 2 + 2))
    if factor == 0:
        raise ValueError("edge needs a distinct bend or endpoint")
    return (c[0] + dx / factor, c[1] + dy / factor)


def transport_route(edge, nodes, lanes):
    """Only evidenced physical lanes can imply a transport direction on the diagram."""
    a, b = (nodes[edge[k]]["lane"] for k in ("from", "to"))
    if edge.get("from_lane", a) != a or edge.get("to_lane", b) != b:
        raise ValueError(f"{edge['id']}: declared transport direction conflicts with endpoint lanes")
    if any(lanes[k].get("kind") not in {"compartment", "membrane"} for k in (a,b)):
        return "transport location unresolved; use evidenced physical lanes for known endpoints"
    if a == b and not edge.get("location_note", "").strip():
        return "within-lane transport needs a location_note describing the observed movement"
    return None


def column_layout(edges, positions, ports, node_width):
    """Reserve space for the actual label in each inter-column gap."""
    gaps = {}
    step = node_width + MIN_GAP
    for key, edge in edges.items():
        lane, a = positions[edge["from"]]
        other_lane, b = positions[edge["to"]]
        if lane != other_lane or abs(a-b) != 1:
            continue
        text = edge.get("label", STYLES[edge["kind"]][0])
        turn = ports[key][3] if key in ports else 0
        spacing = node_width + turn + ceil(units(text)*7.1) + 12
        index = min(a,b)
        gaps[index] = max(gaps.get(index, step), spacing)
    columns = sorted({col for lane, col in positions.values()})
    offsets = {}
    extra = 0
    for col in columns:
        offsets[col] = 60 + node_width/2 + step*col + extra
        extra += gaps.get(col, step) - step
    return offsets, max(760, 140 + step*(columns[-1]+1) + extra)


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
    heights, lines, measurements = {}, {}, {}
    warnings = []
    for lane in lanes.values():
        if lane.get("kind") in {"compartment", "membrane"}:
            evidence(lane, sources)
    occupied = defaultdict(set)
    node_width = MIN_WIDTH
    for key, n in nodes.items():
        evidence(n, sources)
        if n["lane"] not in lanes or type(n["column"]) is not int or n["column"] < 0:
            raise ValueError(f"{key}: invalid lane or column")
        if "class" in n and n["class"] not in palette:
            raise ValueError(f"{key}: unknown palette class")
        reading = measurement(n, sources, scale)
        if reading:
            measurements[key] = reading
            if reading.review:
                warnings.append(f"{key}: {reading.review}")
        col = n["column"]
        layer = lanes[n["lane"]]
        placement = n.get("placement")
        if placement is not None and (placement not in {"spanning", "upper-face", "lower-face"} or layer.get("kind") != "membrane"):
            raise ValueError(f"{key}: membrane placement needs a membrane lane and a supported position")
        if layer.get("kind") == "membrane":
            if placement is None:
                warnings.append(f"{key}: membrane association known; spanning or surface placement unresolved")
            else:
                evidence({"id":key, "evidence":n.get("placement_evidence")}, sources)
            while col in occupied[n["lane"]]:
                col += 1
            occupied[n["lane"]].add(col)
        cells[n["lane"], col].append(key)
        lines[key] = wrap(n["label"], 17)
        # A common width keeps box size independent of scientific values.
        value = reading.text if reading else n.get("value", "")
        widest = max(text_width(n["kind"], 12), text_width(value, 13),
                     *(text_width(line, 17) for line in lines[key]))
        node_width = max(node_width, widest + 20)
        heights[key] = H + 22 * (len(lines[key]) - 1)
    for key, edge in edges.items():
        if edge["kind"] not in STYLES:
            raise ValueError(f"{key}: unknown relation type")
    slots = parallel_slots(edges)
    positions, ports = branch_ports(cells, edges, slots, heights)
    offsets, width = column_layout(edges, positions, ports, node_width)
    clip = partial(port, width=node_width)
    svg = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "font-family": model.get("font", "sans-serif")})
    svg.set("data-generator", "draw-evidence-pathway")
    el(svg, "title", id="drawing-title").text = model["title"]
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
        stacks = {c:sum(heights[n] + 40 for n in ids) for c, ids in columns_here}
        tallest_stack = max(stacks.values(), default=40)
        lane_height = 94 + tallest_stack
        is_membrane = lane.get("kind") == "membrane"
        if is_membrane:
            tallest = max((heights[n] for _, ids in columns_here for n in ids), default=H)
            mid_y = y+54+tallest
            lane_height = 80 + 2*tallest
        group = el(compartments, "g", id="lane-" + key, data_kind=lane.get("kind", "panel"))
        if "evidence" in lane:
            group.set("data-evidence", evidence(lane, sources))
        el(group, "rect", x=24, y=y, width=width-48, height=lane_height, rx=12,
           fill=["#eef4f8", "#f2f6f1"][i % 2], stroke="#cad6db")
        label(group, 40, y+26, lane["label"], 15, font_weight="bold")
        if is_membrane:
            for off in (-6, 6):
                el(group, "line", x1=36, x2=width-36, y1=mid_y+off, y2=mid_y+off,
                   stroke="#628480", stroke_width=2)
        for col, ids in columns_here:
            top = y + 70 + (tallest_stack-stacks[col])/2
            for n in ids:
                node_y = top + heights[n]/2
                if is_membrane:
                    pos = nodes[n].get("placement")
                    if pos == "spanning":
                        node_y = mid_y
                    elif pos == "lower-face":
                        node_y = mid_y + 6 + heights[n]/2
                    else:
                        # A gap avoids asserting membrane contact if topology is unresolved.
                        node_y = mid_y - (6 if pos == "upper-face" else 18) - heights[n]/2
                centers[n] = (offsets[col], node_y)
                top += heights[n] + 40
        y += lane_height + 12
    for key, n in nodes.items():
        x, cy = centers[key]
        h = heights[key]
        fill = palette[n["class"]]["fill"] if "class" in n else "#ffffff"
        value = n.get("value")
        reading = measurements.get(key)
        if reading:
            value = reading.text
            fill = UNBINNED if reading.bin_index is None else bins[reading.bin_index][0]
        color = ink_for(fill)
        g = el(entities, "g", id="node-" + key, data_evidence=evidence(n, sources), data_lane=n["lane"])
        if reading:
            g.set("data-legend", "missing" if reading.bin_index is None else f"bin-{reading.bin_index}")
            g.set("data-reading", reading.text)
            if reading.review:
                g.set("data-review", reading.review)
            if reading.source:
                g.set("data-measurement-source", reading.source)
        elif "class" in n:
            g.set("data-legend", "class-"+n["class"])
        if n.get("placement"):
            g.set("data-placement", n["placement"])
            g.set("data-placement-evidence", " ".join(n["placement_evidence"]))
        el(g, "title", id="title-node-"+key).text = n["label"] + " | " + " ".join(n["evidence"])
        kind = n["kind"].casefold()
        radius = {"gene": 2, "基因": 2, "metabolite": h/2, "代谢物": h/2,
                  "small molecule": h/2, "小分子": h/2}.get(kind, 12)
        el(g, "rect", id="shape-node-"+key, x=x-node_width/2, y=cy-h/2, width=node_width, height=h,
           rx=radius, fill=fill, stroke=INK, stroke_width=1.6)
        if kind in {"complex", "protein complex", "复合物", "蛋白复合物"}:
            el(g, "rect", id="outline-node-"+key, x=x-node_width/2+4, y=cy-h/2+4,
               width=node_width-8, height=h-8, rx=9, fill="none", stroke=color)
        label(g, x, cy-h/2+19, n["kind"], 12, id="kind-node-"+key, text_anchor="middle", fill=color)
        for i, line in enumerate(lines[key]):
            style = {"font_style":"italic"} if kind in {"gene", "基因"} else {}
            label(g, x, cy-h/2+45+22*i, line, 17, id=f"label{i+1}-node-{key}",
                  font_weight="bold", text_anchor="middle", fill=color, **style)
        if value is not None:
            label(g, x, cy+h/2-8, value, 13, id="value-node-"+key, text_anchor="middle", fill=color)
    used = {}
    label_obstacles = [(k, (x-node_width/2, cy-heights[k]/2, x+node_width/2, cy+heights[k]/2))
                       for k, (x, cy) in centers.items()]
    for group in compartments:
        heading = group.find("text")
        x, cy = float(heading.get("x")), float(heading.get("y"))
        label_obstacles.append((group.get("id"), (x, cy-15, x+units(heading.text or "")*8.5, cy+3)))
        boundary = group.find("rect")
        top = float(boundary.get("y"))
        levels = [top, top+float(boundary.get("height"))]
        levels.extend(float(line.get("y1")) for line in group.findall("line"))
        for level in levels:
            label_obstacles.append((group.get("id")+"-boundary", (24, level-2, width-24, level+2)))
    annotations = []
    strokes = []
    # Lay out fixed bends and branch rails before choosing routes for long returns.
    order = sorted(edges, key=lambda k: (not edges[k].get("via"), k not in ports))
    for key in order:
        e = edges[key]
        a, b, kind = e["from"], e["to"], e["kind"]
        g = el(arcs, "g", id="edge-" + key, data_from=a, data_to=b, data_kind=kind,
               data_evidence=evidence(e, sources))
        location_issue = transport_route(e, nodes, lanes) if kind == "transport" else None
        if location_issue:
            warnings.append(f"{key}: {location_issue}")
            g.set("data-review", "location-unresolved")
            g.set("data-review-note", location_issue)
        shown_kind = "unknown" if location_issue else kind
        preferred = branch_path(ports[key], a, centers, node_width) if key in ports else None
        route, hits, overlaps = route_edge(e, slots[key], centers, heights, node_width, (width, y),
                                          crosses, clip, strokes, preferred)
        for other, length in overlaps.items():
            warnings.append(f"{key} shares {length:.2f} SVG units with edge {other}; adjust via or columns")
        g.set("data-symbol", shown_kind)
        g.set("data-uncertain", str(bool(e.get("uncertain") or shown_kind == "unknown")).lower())
        edge_shape(g, route, shown_kind, e.get("uncertain", False), "edge-"+key)
        warnings.extend(f"{key} crosses node {other}; adjust via or columns" for other in hits)
        tag = e.get("label", STYLES[kind][0])
        if location_issue:
            tag += " (?)"
        el(g, "title", id="title-edge-"+key).text = tag
        used[shown_kind] = True
        strokes.extend((key,p,q) for p,q in zip(route,route[1:]))
        annotations.append((key,g,e,route,tag))
    for key, g, e, route, tag in annotations:
        lx, ly, box, hits = place_label(e, route, max(8, units(tag)*7.1), label_obstacles, strokes, crosses, (width,y))
        label_obstacles.append(("label-" + key, box))
        if hits:
            warnings.append(f"{key} label overlaps {', '.join(hits)}; adjust label_at")
        label(g, lx, ly, tag, 12, id="label-edge-"+key, text_anchor="middle", font_weight="bold")
    y += 20
    label(legend, 36, y, model.get("legend_title", "Legend"), 16, font_weight="bold")
    items = [("edge-"+k, None, STYLES[k][0]) for k in used]
    if any(e.get("uncertain") or e["kind"] == "unknown" for e in edges.values()):
        items.append(("uncertain", None, "uncertain"))
    items += [("class-"+k, v["fill"], v["label"]) for k,v in palette.items()]
    if bins:
        items += [(f"bin-{i}", color, f"{scale['variable']} ({scale['unit']}) · {title}")
                  for i, (color, title) in enumerate(bins)]
        if any(m.bin_index is None for m in measurements.values()):
            items.append(("missing", UNBINNED, "No bin assigned"))
    cols = max(1, int((width - 72) / max(180, max((70+9*units(s) for _, _, s in items), default=180))))
    for i, (code, fill, title) in enumerate(items):
        x = 36 + (i % cols) * ((width-72)/cols)
        yy = y + 26 + (i // cols)*29
        if fill:
            el(legend, "rect", id="swatch-"+code, x=x, y=yy-8, width=32, height=16, fill=fill, stroke=INK)
        else:
            kind = "unknown" if code == "uncertain" else code.removeprefix("edge-")
            edge_shape(legend, [(x, yy), (x+32, yy)], kind, code == "uncertain", "legend-"+code)
        label(legend, x+43, yy+5, title, 14, id="legend-"+code, data_caption=title)
    height = int(y + 30 + 29 * ceil(len(items)/cols))
    svg.attrib.update(width=str(width), height=str(height), viewBox=f"0 0 {width} {height}")
    bg.attrib.update(width=str(width), height=str(height))
    return ET.tostring(svg, encoding="utf-8", xml_declaration=True), warnings
