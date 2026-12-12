"""Read back the editable figure and check its displayed keys against the legend."""
from collections import defaultdict
import xml.etree.ElementTree as ET

from draw import STYLES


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
        if (not style or edge["dashed"] or edge["endpoint"] == "none" or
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
            legend[code]["fill"] = swatch.get("fill")

    nodes = {}
    for group in items["entities"].findall("{*}g"):
        name = group.get("id", "")
        if "shape-"+name not in items or "kind-"+name not in items:
            warnings.append(f"unmapped entity group {name}; inspect added artwork")
            continue
        key = name.removeprefix("node-")
        labels = [el.text or "" for el in group.findall("{*}text") if el.get("id", "").startswith("label")]
        fill = items["shape-"+name].get("fill")
        lane = group.get("data-lane")
        if "lane-"+str(lane) not in items:
            warnings.append(f"{name}: missing lane {lane}")
        code = group.get("data-legend")
        if code and fill != legend.get(code, {}).get("fill"):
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
        if not expected or code not in legend or actual != endpoint(key_tip) or actual != expected[1]:
            warnings.append(f"{name}: endpoint differs from relation or legend {code}")
        dashed = group.find("{*}line") is not None
        if dashed != (group.get("data-uncertain") == "true"):
            warnings.append(f"{name}: uncertainty and line style differ")
        if expected and any(el.get("stroke") != expected[2] for el in group if "stroke" in el.attrib):
            warnings.append(f"{name}: line colour differs from relation {code}")
        for sample in (key_tip, items.get("path-legend-"+code)):
            if sample is not None and expected and sample.get("stroke") != expected[2]:
                warnings.append(f"{name}: legend colour differs from relation {code}")
        edges[name.removeprefix("edge-")] = {
            "from":a, "to":b, "kind":kind, "label":items["label-"+name].text,
            "endpoint":actual, "dashed":dashed, "legend":code,
            "sources":group.get("data-evidence","").split()}
    return {"scope":"generated SVG", "nodes":nodes, "edges":edges, "legend":legend,
            "topology":topology(edges)}
