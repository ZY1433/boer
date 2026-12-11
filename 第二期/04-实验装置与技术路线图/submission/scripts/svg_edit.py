"""Apply localized, evidence-backed edits to an existing SVG."""
import base64
import mimetypes

from lxml import etree as ET
from quantities import audit_label
from sources import digest, input_path, resolve_value, source_ids

SVG = "http://www.w3.org/2000/svg"


def checked_value(value, item, sources):
    if isinstance(value, dict) and value["source"] not in item["refs"]:
        raise ValueError("bound data must be listed in refs")
    return resolve_value(value, sources)


def edit(spec, sources, root, checks):
    original = input_path(root, spec["original"])
    xml = ET.parse(str(original), ET.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=False))
    if xml.getroot().tag != f"{{{SVG}}}svg":
        raise ValueError("expected an SVG source")
    changes = []
    for op in spec["changes"]:
        refs = source_ids(op, sources)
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
        before = node.text if field == "#text" else node.get(field)
        if before != op["before"]:
            raise ValueError(f"{target} {field}: expected {op['before']!r}, found {before!r}")
        if before == value:
            raise ValueError(f"{target} {field}: edit would make no change")
        if field == "#text":
            if len(node):
                raise ValueError("target the leaf tspan to preserve nested text")
            audit_label(target, value, refs, sources, checks)
            node.text = value
        else:
            node.set(field, value)
        changes.append(dict(target=target, field=field, before=before, after=value, refs=refs))
    assets = []
    for node in xml.iter(f"{{{SVG}}}image"):
        key = "href" if "href" in node.attrib else "{http://www.w3.org/1999/xlink}href"
        href = node.get(key, "")
        if href and not href.startswith(("data:", "#")):
            asset = input_path(root, original.parent / href)
            mime = mimetypes.guess_type(asset)[0]
            if not mime or not mime.startswith("image/") or mime == "image/svg+xml":
                raise ValueError(f"resolve nested or unsupported image dependency: {href}")
            node.set(key, f"data:{mime};base64," + base64.b64encode(asset.read_bytes()).decode("ascii"))
            assets.append({"href": href, "sha256": digest(asset), "action": "embedded original bytes"})
    return xml, {"original": spec["original"], "original_sha256": digest(original),
                 "changes": changes, "packaged_images": assets}
