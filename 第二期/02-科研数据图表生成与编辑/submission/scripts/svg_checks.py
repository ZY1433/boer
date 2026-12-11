"""Read the visible elements emitted by the chart renderer; coordinates are SVG points."""
import re

from matplotlib import colors

SVG = "{http://www.w3.org/2000/svg}"
NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def coordinates(path):
    return [float(s) for s in NUMBER.findall(path.attrib["d"])]


def geometry(actual, expected, identifier):
    if len(actual) != len(expected) or any(abs(a - b) > .03 for a, b in zip(actual, expected)):
        raise ValueError(f"SVG geometry mismatch: {identifier}")


def paint(node, channel, expected, identifier):
    style = {}
    for item in node.get("style", "").split(";"):
        if ":" in item:
            name, value = item.split(":", 1)
            style[name.strip()] = value.strip()
    actual = style.get(channel, node.get(channel, "black" if channel == "fill" else "none"))
    if actual == "none" or colors.to_hex(actual) != colors.to_hex(expected):
        raise ValueError(f"SVG {channel} mismatch: {identifier} expected {expected}, found {actual}")


def text_value(node):
    return "".join("".join(t.itertext()) for t in node.iter(SVG + "text"))


def check_series(groups, panel):
    """Check the exported data glyphs and the corresponding visible legend handles/text."""
    kind = panel["kind"]
    for entry in panel.get("svg_series", []):
        color = entry["color"]
        if kind == "line":
            line = groups[entry["line_id"]].find(SVG + "path")
            paint(line, "stroke", color, entry["line_id"])
        if "handle_id" in entry:
            handle_id = entry["handle_id"]
            handle = groups[handle_id]
            if kind == "bar":
                paint(handle.find(SVG + "path"), "fill", color, handle_id)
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
    for gid, label in panel.get("svg_labels", {}).items():
        if text_value(groups[gid]) != label:
            raise ValueError(f"SVG axis label mismatch: {gid}")
