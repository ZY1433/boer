"""Apply localized, evidence-backed edits to an existing SVG."""
import base64
from copy import deepcopy
import mimetypes
import re

from lxml import etree as ET
from draw import stroke
from model import STYLES
from quantities import audit_label
from sources import digest, input_path, resolve_value, source_ids
from verify_topology import check_drawing, near, points

SVG = "http://www.w3.org/2000/svg"
NS = {"s": SVG}


def field_value(node, field):
    return node.text if field == "#text" else node.get(field)


def assign(node, field, value, undo):
    undo.append((node.getroottree().getelementpath(node), field, field_value(node, field), value))
    if field == "#text":
        node.text = value
    else:
        node.set(field, value)


def verify_scope(original, xml, undo):
    """Revert only recorded fields on a copy. Every other node and attribute must survive."""
    restored = deepcopy(xml)
    for path, field, before, after in reversed(undo):
        node = restored.find(path)
        if node is None or field_value(node, field) != after:
            raise ValueError(f"edited value changed outside the recorded operation: {path} {field}")
        if field == "#text":
            node.text = before
        elif before is None:
            del node.attrib[field]
        else:
            node.set(field, before)
    if ET.tostring(restored, method="c14n") != ET.tostring(original, method="c14n"):
        raise ValueError("an unrecorded object or attribute changed outside the edit scope")


def generated_flows(xml):
    """Pair every generated edge with its swatch, including pre-upgrade source files."""
    layer = xml.find(".//s:g[@id='layer.connections']", NS)
    if layer is None:
        return []
    groups = layer.findall("s:g", NS)
    if not groups or not all(g.get("data-kind") in STYLES for g in groups):
        return []
    legend = xml.find(".//s:g[@id='layer.legend']", NS)
    kinds = list(dict.fromkeys(g.get("data-kind") for g in groups))
    swatches = [] if legend is None else legend.findall("s:polyline", NS)
    if len(kinds) != len(swatches):
        raise ValueError("flow legend does not cover every connection type")
    entries = []
    for kind, line in zip(kinds, swatches):
        swatch = []
        for element in [line, *line.itersiblings()]:
            if element.tag == f"{{{SVG}}}text":
                break
            swatch.append(element)
        entries.append((kind, "layer.legend", swatch))
    for group in groups:
        ink = [el for el in group if el.tag != f"{{{SVG}}}title"]
        entries.append((group.get("data-kind"), group.get("id"), ink))
    return entries


def check_flows(entries):
    palette = {}
    for kind, name, elements in entries:
        if not elements or elements[0].tag != f"{{{SVG}}}polyline":
            raise ValueError(f"{name}: missing centerline")
        path = points(elements[0])
        if len(path) < 2:
            raise ValueError(f"{name}: incomplete path")
        for parent in elements[0].iterancestors():
            if any(k in parent.attrib for k in ("display","visibility","opacity","transform","style")):
                raise ValueError(f"{name}: review visibility or transform on flow group")
        if name == "layer.legend":
            colors = [e.get("stroke") for e in elements if e.get("stroke") not in (None,"none")]
            if len(colors) != 1:
                raise ValueError(f"{kind}: missing or ambiguous legend stroke")
            palette[kind] = colors[0]
        expected = ET.Element("g")
        stroke(expected, path, kind, palette[kind])
        if len(elements) != len(expected):
            raise ValueError(f"{name}: missing or extra strokes or arrow")
        for element, reference in zip(elements, expected):
            check_drawing(element, reference, name)


def check_port_bindings(original, revised):
    """A local SVG edit must still land on the named ports in the original drawing."""
    units = ".//s:g[@id='layer.units']/s:g"
    geometry = ("x", "y", "width", "height", "rx", "ry", "d", "points", "transform")
    for old, new in zip(original.findall(units, NS), revised.findall(units, NS)):
        old_outline = old.xpath("./s:rect | ./s:polygon | ./s:path", namespaces=NS)
        if not old_outline:
            continue
        outline = new.xpath("./s:rect | ./s:polygon | ./s:path", namespaces=NS)[0]
        if (any(old.get(k) != new.get(k) for k in ("id", "data-box", "transform"))
                or any(old_outline[0].get(k) != outline.get(k) for k in geometry)):
            raise ValueError(f"{old.get('id')}: equipment geometry changed; regenerate ports from the recipe")
    groups = ".//s:g[@id='layer.connections']/s:g"
    sockets = {}
    for old in original.findall(groups, NS):
        line = old.find("s:polyline", NS)
        if line is None or len(coords := points(line)) < 2:
            raise ValueError(f"{old.get('id')}: missing original port coordinates")
        sockets["from", old.get("data-from")] = coords[0]
        sockets["to", old.get("data-to")] = coords[-1]
    for new in revised.findall(groups, NS):
        coords = points(new.find("s:polyline", NS))
        for side, point in (("from", coords[0]), ("to", coords[-1])):
            name = new.get("data-"+side)
            expected = sockets.get((side, name))
            if expected is None or not near(point, expected):
                raise ValueError(f"{new.get('id')}: {side} endpoint does not match original port {name}")
        prefix = f"{new.get('data-from')} → {new.get('data-to')}"
        caption = new.findtext("s:title", "", NS)
        if caption.rstrip() != prefix and not caption.startswith(prefix + "   "):
            raise ValueError(f"{new.get('id')}: connection title and port names differ")


def updated_title(original, group):
    """Preserve spaces and paragraph separators that are not part of wrapped SVG labels."""
    previous = original.find(group.getroottree().getelementpath(group))
    title = previous.findtext("s:title", "", NS)
    cursor = len(group.get("id")) + 3
    parts = [title[:cursor]]
    for old, new in zip(previous.findall("s:text", NS), group.findall("s:text", NS)):
        pos = title.find(old.text, cursor)
        if pos < 0:
            raise ValueError(f"{group.get('id')}: label no longer matches the original title")
        parts.extend((title[cursor:pos], new.text))
        cursor = pos + len(old.text)
    return "".join(parts) + title[cursor:]


def recolor(entries, kind, before, after, undo):
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", after) or before == after:
        raise ValueError("flow-color needs a new six-digit hex color")
    targets = []
    for category, name, elements in entries:
        if category != kind:
            continue
        for element in elements:
            field = "fill" if element.tag == f"{{{SVG}}}polygon" else "stroke"
            if element.get(field) == "none":
                continue
            if element.get(field) != before:
                raise ValueError(f"{name}: inconsistent previous {kind} color")
            assign(element, field, after, undo)
        targets.append(name)
    if not targets:
        raise ValueError(f"no generated flow of kind {kind}")
    return targets


def checked_value(value, item, sources):
    if isinstance(value, dict) and value["source"] not in item["refs"]:
        raise ValueError("bound data must be listed in refs")
    return resolve_value(value, sources)


def edit(spec, sources, root, checks):
    original = input_path(root, spec["original"])
    xml = ET.parse(str(original), ET.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=False))
    if xml.getroot().tag != f"{{{SVG}}}svg":
        raise ValueError("expected an SVG source")
    pristine = deepcopy(xml)
    original_flows = generated_flows(pristine)
    undo = []
    changes = []
    titles = {}
    for op in spec["changes"]:
        refs = source_ids(op, sources)
        if op["field"] == "flow-color":
            targets = recolor(generated_flows(xml), op["kind"], op["before"], op["after"], undo)
            changes.append({**op, "targets":targets})
            continue
        target = op.get("id") or op["xpath"]
        if "id" in op:
            matches = xml.xpath("//*[@id=$id]", id=target)
        else:
            matches = xml.xpath(target, namespaces={"s": SVG})
        if len(matches) != 1 or not isinstance(matches[0], ET._Element):
            raise ValueError(f"expected one SVG element: {target}")
        node = matches[0]
        field = op["field"]
        value = checked_value(op["after"], op, sources)
        before = field_value(node, field)
        if before != op["before"]:
            raise ValueError(f"{target} {field}: expected {op['before']!r}, found {before!r}")
        if before == value:
            raise ValueError(f"{target} {field}: edit would make no change")
        if field == "#text":
            if len(node):
                raise ValueError("target the leaf tspan to preserve nested text")
            audit_label(target, value, refs, sources, checks)
            group = node.getparent()
            if (group is not None and group.get("data-box") and group.getparent() is not None
                    and group.getparent().get("id") == "layer.units" and node.tag == f"{{{SVG}}}text"):
                titles.setdefault(group, []).extend(refs)
        assign(node, field, value, undo)
        changes.append(dict(target=target, field=field, before=before, after=value, refs=refs))
    for group, refs in titles.items():
        title = group.find("s:title", NS)
        if title is not None and (title.text or "").startswith(group.get("id")+" | "):
            updated = updated_title(pristine, group)
            changes.append(dict(target=group.get("id"),field="title",before=title.text,
                                after=updated,refs=sorted(set(refs)),derived=True))
            assign(title, "#text", updated, undo)
    assets = []
    for node in xml.iter(f"{{{SVG}}}image"):
        key = "href" if "href" in node.attrib else "{http://www.w3.org/1999/xlink}href"
        href = node.get(key, "")
        if href and not href.startswith(("data:", "#")):
            asset = input_path(root, original.parent / href)
            mime = mimetypes.guess_type(asset)[0]
            if not mime or not mime.startswith("image/") or mime == "image/svg+xml":
                raise ValueError(f"resolve nested or unsupported image dependency: {href}")
            assign(node, key, f"data:{mime};base64," + base64.b64encode(asset.read_bytes()).decode("ascii"), undo)
            assets.append({"href": href, "sha256": digest(asset), "action": "embedded original bytes"})
    verify_scope(pristine, xml, undo)
    flows = generated_flows(xml)
    if original_flows and not flows:
        raise ValueError("edit removed the generated flow structure")
    check_flows(flows)
    if original_flows:
        check_port_bindings(pristine, xml)
    return xml, {"original": spec["original"], "original_sha256": digest(original),
                 "scope_check":{"restored_original":True,"field_edits":len(undo),
                                "generated_flow_check":bool(flows)},
                 "changes": changes, "packaged_images": assets}
