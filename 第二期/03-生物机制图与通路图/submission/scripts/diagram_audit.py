"""Read back the editable figure and check its displayed keys against the legend."""
from collections import defaultdict
from math import dist
import xml.etree.ElementTree as ET

from draw import STYLES, edge_shape
from patch_svg import paint_declarations


RELATIONS = {style[0]:key for key, style in STYLES.items()}
RELATIONS.update({"激活":"activation", "抑制":"inhibition", "结合":"binding", "关联":"association",
                  "修饰":"modification", "磷酸化":"phosphorylation", "泛素化":"ubiquitination",
                  "转运":"transport", "募集":"recruitment", "转化":"conversion"})


def contradictory_label(label, kind):
    # A free-form caption cannot establish the mechanism. Check only exact terms.
    term = RELATIONS.get(label.strip().casefold())
    if not term or term == kind:
        return False
    pair = {kind, term}
    return not ("modification" in pair and pair & {"phosphorylation", "ubiquitination"})


def color(value):
    value = (value or "").strip().lower()
    if value.startswith("#") and len(value) == 4:
        return "#" + "".join(c*2 for c in value[1:])
    return value


def paint(obj, name, warnings):
    """Read simple inline paint first and surface conflicts between SVG importers."""
    raw = obj.get(name)
    declarations = paint_declarations(obj.get("style", ""), name)
    if not declarations:
        return raw
    value = declarations[-1][1].strip()
    if len(declarations) > 1 or (raw is not None and color(raw) != color(value)):
        note = f"{obj.get('id', 'shape')}: conflicting inline {name}; check SVG and export"
        if note not in warnings:
            warnings.append(note)
    return value


def points(obj):
    return [tuple(map(float, p.split(","))) for p in obj.get("points", "").split()]


def on_port(point, rect):
    x, y = point
    left, top, width, height = (float(rect.get(k)) for k in ("x", "y", "width", "height"))
    # The renderer leaves a two-unit gap at the edge of each node.
    gap = max(left-x, top-y, x-left-width, y-top-height)
    return abs(gap-2) <= .05


def aligned(items, name, a, b, symbol, tip):
    """Check the actual path against both node boundaries and its oriented end cap."""
    try:
        path = items["path-"+name]
        start, end = items["shape-node-"+a], items["shape-node-"+b]
        if any(el is not None and el.get("transform") for el in
               (items[name], path, tip, start, end, items["node-"+a], items["node-"+b])):
            return False
        line = points(path)
        if len(line) < 2 or not on_port(line[0], start) or not on_port(line[-1], end):
            return False
        if tip is None:
            return STYLES[symbol][1] == "none"
        sample = ET.Element("g")
        edge_shape(sample, line[-2:], symbol, False, "check")
        reference = sample.find("*[@id='tip-check']")
        if reference is None:
            return False
        actual, target = points(tip), points(reference)
        return len(actual) == len(target) and all(dist(p,q) <= .1 for p,q in zip(actual, target))
    except (KeyError, ValueError, TypeError):
        return False


def endpoint(shape):
    if shape is None:
        return "none"
    count = len(shape.get("points", "").split())
    tag = shape.tag.split("}")[-1]
    return {("polyline", 2):"bar", ("polyline", 3):"open",
            ("polygon", 3):"arrow", ("polygon", 4):"diamond"}.get((tag, count), "invalid")


def topology(edges):
    """Report graph structure only. An undirected binding cannot close a directed loop."""
    outgoing = defaultdict(set)
    directed = {}
    for key, edge in edges.items():
        style = STYLES.get(edge["kind"])
        if (not style or edge["dashed"] or edge.get("geometry_ok") is False or edge["endpoint"] == "none" or
                edge["endpoint"] != style[1] or not edge["from"] or not edge["to"]):
            continue
        start, end = edge["from"], edge["to"]
        outgoing[start].add(end)
        directed[key] = (start, end)

    cycles = []
    for key, (start, end) in directed.items():
        # An edge is on a cycle iff its target can reach its source.
        seen = set()
        pending = [end]
        while pending:
            node = pending.pop()
            if node == start:
                cycles.append(key)
                break
            if node not in seen:
                seen.add(node)
                pending.extend(outgoing.get(node, ()))
    branches = {key:sorted(targets) for key, targets in outgoing.items() if len(targets) > 1}
    return {"branches":branches, "cycle_edges":cycles,
            "excluded_edges":[key for key in edges if key not in directed]}


def inspect_diagram(path, warnings):
    root = ET.parse(path).getroot()
    if root.get("data-generator") != "draw-evidence-pathway":
        return {"scope":"external SVG; use the edit log and the rendered comparison"}
    items = {el.get("id"):el for el in root.iter() if el.get("id")}
    if len(items) != sum("id" in el.attrib for el in root.iter()):
        raise ValueError("duplicate diagram IDs")
    legend = {}
    for text in items["legend"].findall("{*}text[@data-caption]"):
        code = text.get("id").removeprefix("legend-")
        if text.text != text.get("data-caption"):
            warnings.append(f"{code}: legend wording changed; verify mapping against the model")
        swatch = items.get("swatch-"+code)
        legend[code] = {"label":text.text}
        if swatch is not None:
            legend[code]["fill"] = paint(swatch, "fill", warnings)

    nodes = {}
    for group in items["entities"].findall("{*}g"):
        name = group.get("id", "")
        if "shape-"+name not in items or "kind-"+name not in items:
            warnings.append(f"unmapped entity group {name}; inspect added artwork")
            continue
        key = name.removeprefix("node-")
        labels = [el.text or "" for el in group.findall("{*}text") if el.get("id", "").startswith("label")]
        fill = paint(items["shape-"+name], "fill", warnings)
        lane = group.get("data-lane")
        if "lane-"+str(lane) not in items:
            warnings.append(f"{name}: missing lane {lane}")
        code = group.get("data-legend")
        if code and (not fill or color(fill) != color(legend.get(code, {}).get("fill"))):
            warnings.append(f"{name}: fill differs from legend {code}")
        value = group.findtext(f"{{*}}text[@id='value-{name}']")
        if group.get("data-reading") is not None and value != group.get("data-reading"):
            warnings.append(f"{name}: displayed value differs from source reading")
        if group.get("data-review"):
            note = f"{key}: {group.get('data-review')}"
            if note not in warnings:
                warnings.append(note)
        nodes[key] = {"label":" ".join(labels), "kind":items["kind-"+name].text,
                      "lane":lane, "placement":group.get("data-placement"),
                      "sources":group.get("data-evidence","").split(),
                      "value":value, "measurement_source":group.get("data-measurement-source"),
                      "fill":fill, "legend":code}

    edges = {}
    for group in items["interactions"].findall("{*}g"):
        name = group.get("id", "")
        if "label-"+name not in items:
            warnings.append(f"unmapped interaction group {name}; inspect added artwork")
            continue
        a, b = group.get("data-from"), group.get("data-to")
        kind = group.get("data-kind")
        symbol = group.get("data-symbol")
        if a not in nodes or b not in nodes:
            warnings.append(f"{name}: unknown endpoint {a} or {b}")
        if group.get("data-review"):
            note = f"{name.removeprefix('edge-')}: {group.get('data-review-note', group.get('data-review'))}"
            if note not in warnings:
                warnings.append(note)
        elif kind != symbol:
            warnings.append(f"{name}: declared relation and displayed symbol differ")
        code = "edge-"+str(symbol)
        tip = items.get("tip-"+name)
        key_tip = items.get("tip-legend-"+code)
        actual = endpoint(tip)
        expected = STYLES.get(symbol)
        label = "".join(items["label-"+name].itertext())
        if contradictory_label(label, kind):
            warnings.append(f"{name}: label contradicts declared relation {kind}; verify direction and evidence")
        if not expected or code not in legend or actual != endpoint(key_tip) or actual != expected[1]:
            warnings.append(f"{name}: endpoint differs from relation or legend {code}")
        dashed = group.find("{*}line") is not None
        geometry_ok = None if dashed else aligned(items, name, a, b, symbol, tip)
        if geometry_ok is False:
            warnings.append(f"{name}: check endpoint geometry against path and nodes {a}, {b}")
        if dashed != (group.get("data-uncertain") == "true"):
            warnings.append(f"{name}: uncertainty and line style differ")
        strokes = group.findall("{*}line") + group.findall("{*}polyline") + group.findall("{*}polygon")
        if expected and any(color(paint(el, "stroke", warnings)) != expected[2] for el in strokes):
            warnings.append(f"{name}: line colour differs from relation {code}")
        for sample in (key_tip, items.get("path-legend-"+code)):
            if sample is not None and expected and color(paint(sample, "stroke", warnings)) != expected[2]:
                warnings.append(f"{name}: legend colour differs from relation {code}")
        if expected:
            target = expected[2] if expected[1] in {"arrow", "diamond"} else "none"
            for shape, prefix in ((tip, ""), (key_tip, "legend ")):
                if shape is not None and color(paint(shape, "fill", warnings)) != target:
                    warnings.append(f"{name}: {prefix}endpoint fill differs from relation {code}")
        edges[name.removeprefix("edge-")] = {
            "from":a, "to":b, "kind":kind, "label":label,
            "endpoint":actual, "geometry_ok":geometry_ok, "dashed":dashed, "legend":code,
            "sources":group.get("data-evidence","").split()}
    return {"scope":"generated SVG", "nodes":nodes, "edges":edges, "legend":legend,
            "topology":topology(edges)}
