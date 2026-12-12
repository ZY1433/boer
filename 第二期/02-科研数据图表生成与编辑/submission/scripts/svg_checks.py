"""Read the visible elements emitted by the chart renderer; coordinates are SVG points."""
import math
import re

from matplotlib import colors

SVG = "{http://www.w3.org/2000/svg}"
NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def coordinates(path):
    return [float(s) for s in NUMBER.findall(path.attrib["d"])]


def geometry(actual, expected, identifier):
    if len(actual) != len(expected) or any(not math.isfinite(a) or abs(a - b) > .03 for a, b in zip(actual, expected)):
        raise ValueError(f"SVG geometry mismatch: {identifier}")


def local_style(node):
    style = {}
    for item in node.get("style", "").split(";"):
        if ":" in item:
            name, value = item.split(":", 1)
            style[name.strip()] = value.strip()
    return style


def paint(node, channel, expected, identifier):
    style = local_style(node)
    actual = style.get(channel, node.get(channel, "black" if channel == "fill" else "none"))
    if actual == "none" or colors.to_hex(actual) != colors.to_hex(expected):
        raise ValueError(f"SVG {channel} mismatch: {identifier} expected {expected}, found {actual}")


def text_value(node):
    return "".join("".join(t.itertext()) for t in node.iter(SVG + "text"))


def invisible_size(value):
    match = re.fullmatch(r"([+-]?[\d.]+(?:e[+-]?\d+)?)(?:px|pt|mm|cm|in|em|%)?", value.strip(), re.I)
    return match and float(match[1]) <= 0


def invisible_paint(value, white=False):
    if value.lower() in ("none", "transparent"):
        return True
    if colors.is_color_like(value):
        rgba = colors.to_rgba(value)
        return rgba[3] == 0 or white and rgba[:3] == (1., 1., 1.)
    return False


def check_visibility(root):
    """Check the supported inline presentation styles in our own SVG, including parent groups."""
    inherited = ("stroke", "stroke-width", "stroke-opacity", "fill", "fill-opacity", "font-size", "visibility")

    def visit(node, parent, gid, hidden):
        ident = node.get("id", "")
        if re.match(r"p\d+-", ident):
            gid = ident
        style = local_style(node)
        props = {k: style.get(k, node.get(k, parent.get(k, ""))) for k in inherited}
        if (invisible_size(style.get("opacity", node.get("opacity", "1"))) or
                style.get("display", node.get("display")) == "none"):
            hidden = ident or gid or "ancestor"
        if gid:
            if hidden or props["visibility"] in ("hidden", "collapse"):
                raise ValueError(f"SVG invisible group: {gid} under {hidden or gid}")
            if node.tag == SVG+"text":
                if (invisible_size(props["font-size"]) or invisible_size(props["fill-opacity"]) or
                        invisible_paint(props["fill"], white=not gid.endswith("-value"))):
                    raise ValueError(f"SVG invisible text: {gid}")
            if node.tag in (SVG+"path", SVG+"use"):
                if re.search(r"-(?:series\d+|error\d+)$", gid):
                    if (invisible_size(props["stroke-width"]) or invisible_size(props["stroke-opacity"])
                            or invisible_paint(props["stroke"], white=True)):
                        raise ValueError(f"SVG invisible stroke: {gid}")
                elif re.search(r"-row\d+$", gid) and invisible_size(props["fill-opacity"]):
                    raise ValueError(f"SVG invisible mark: {gid}")
        for child in node:
            if child.tag != SVG+"defs":
                visit(child, props, gid, hidden)

    visit(root, {}, None, None)


def check_connector(path, entry, points):
    """Require exactly the intended vertices and gap restarts for an unsimplified polyline."""
    expected, commands = [], []
    start = True
    for gid in entry["vertices"]:
        if gid is None:
            start = True
        else:
            commands.append("M" if start else "L")
            expected.extend(points[gid])
            start = False
    d = path.get("d", "")
    if "".join(NUMBER.sub("", d).split()) != "".join(commands):
        raise ValueError(f"SVG connector or gap mismatch: {entry['line_id']}")
    geometry([float(n) for n in NUMBER.findall(d)], expected, entry["line_id"])


def check_series(groups, panel):
    """Check the exported data glyphs and the corresponding visible legend handles/text."""
    kind = panel["kind"]
    points = {m["id"]: m.get("svg_point_pt") for m in panel["marks"]}
    for entry in panel.get("svg_series", []):
        color = entry["color"]
        if kind == "line":
            line = groups[entry["line_id"]].find(SVG + "path")
            paint(line, "stroke", color, entry["line_id"])
            if "vertices" in entry:
                check_connector(line, entry, points)
        if "handle_id" in entry:
            handle_id = entry["handle_id"]
            handle = groups[handle_id]
            if kind == "bar":
                paint(handle.find(SVG + "path"), "fill", color, handle_id)
                paint(handle.find(SVG + "path"), "stroke", color, handle_id)
            else:
                marker = handle.find(".//" + SVG + "use")
                paint(marker, "fill", color, handle_id)
                paint(marker, "stroke", color, handle_id)
                line = handle.find(SVG + "path")
                if kind == "line":
                    paint(line, "stroke", color, handle_id)
                elif line is not None and "stroke:" in line.get("style", "") and "stroke: none" not in line.get("style", ""):
                    raise ValueError(f"Unexpected legend line: {handle_id}")
            if text_value(groups[entry["text_id"]]) != entry["name"]:
                raise ValueError(f"SVG legend label mismatch: {entry['text_id']}")
    series = {s["name"]: s["color"] for s in panel.get("svg_series", [])}
    for mark in panel["marks"]:
        if mark.get("series") not in series:
            continue
        node = groups[mark["id"]]
        glyph = node.find(SVG + "path") if kind == "bar" else node.find(".//" + SVG + "use")
        paint(glyph, "fill", series[mark["series"]], mark["id"])
        if kind != "bar":
            paint(glyph, "stroke", series[mark["series"]], mark["id"])
    for gid, label in panel.get("svg_labels", {}).items():
        if gid not in groups or text_value(groups[gid]) != label.replace("\n", ""):
            raise ValueError(f"SVG label mismatch: {gid}")
