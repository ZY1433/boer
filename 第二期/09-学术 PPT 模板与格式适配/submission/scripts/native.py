"""Move scientific objects between real decks while preserving their editable data."""
from copy import deepcopy
from hashlib import sha256
import math
from pathlib import PurePosixPath

from lxml import etree
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn


REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def xml_hash(node):
    return sha256(etree.tostring(node, method="c14n", exclusive=True)).hexdigest()


def shape_at(deck, location):
    page, sid = location
    if not 1 <= page <= len(deck.slides):
        raise ValueError(f"starting page out of range: {page}")
    for shape in deck.slides[page - 1].shapes:
        if shape.shape_id == sid:
            return shape
    raise ValueError(f"no shape {sid} on starting page {page}")


def kind(shape):
    if shape.has_chart:
        return "chart"
    if shape.has_table:
        return "table"
    if shape._element.tag == qn("p:pic"):
        return "picture"
    if shape._element.tag == qn("p:grpSp"):
        return "group"
    raise ValueError(f"{shape.name}: native transfer supports charts, tables, pictures and groups")


def rebind_group(node, root_id, first_child):
    members = node.xpath(".//p:cNvPr")
    old = [m.get("id") for m in members]
    if len(old) != len(set(old)) or None in old:
        raise ValueError("group contains missing or duplicate shape IDs")
    new = [str(root_id), *(str(first_child+i) for i in range(len(old)-1))]
    ids = dict(zip(old, new, strict=True))
    for edge in node.xpath(".//a:stCxn | .//a:endCxn"):
        if edge.get("id") not in ids:
            raise ValueError("group connector points outside the group")
        edge.set("id", ids[edge.get("id")])
    for member, value in zip(members, new, strict=True):
        member.set("id", value)


def rel_attributes(element):
    for node in element.iter():
        for key, value in node.attrib.items():
            if key.startswith(REL):
                yield node, key, value


def clone_part(source, package, copies, occupied):
    if source in copies:
        return copies[source]
    path = PurePosixPath(str(source.partname))
    n = len(copies) + 1
    while True:
        name = PackURI(str(path.with_name(f"adapt{n}_{path.name}")))
        if name not in occupied:
            break
        n += 1
    occupied.add(name)
    new = Part(name, source.content_type, package, source.blob)
    copies[source] = new
    children = {}
    for rel in source.rels.values():
        if rel.is_external:
            raise ValueError(f"external dependency requires review: {rel.reltype}")
        if rel.reltype.rsplit("/", 1)[-1] in {"slide", "slideLayout", "slideMaster", "presentation"}:
            raise ValueError("object depends on a source slide or master; edit in the original deck")
        children[rel.target_partname] = clone_part(rel.target_part, package, copies, occupied)
    # Preserve rIds inside opaque chart and style XML. Both parts share the original directory.
    new.rels.load_from_xml(name.baseURI, parse_xml(source.rels.xml), children)
    return new


def part_fingerprint(part, active=()):
    if part in active:
        raise ValueError("cyclic native object dependency; use native editing")
    return {"type": part.content_type, "sha256": sha256(part.blob).hexdigest(),
            "dependencies": {r.rId: [r.reltype, r.target_ref if r.is_external else
                part_fingerprint(r.target_part, (*active, part))] for r in part.rels.values()}}


def fingerprint(shape):
    """Exclude placement metadata, keep the scientific payload and all linked parts."""
    typ = kind(shape)
    element = deepcopy(shape._element)
    roots = {"chart": ".//c:chart", "table": ".//a:tbl", "picture": ".//p:blipFill"}
    if typ == "group":
        content = element
        rebind_group(content, 1, 2)
        for coord in content.xpath("./p:grpSpPr/a:xfrm/a:off | ./p:grpSpPr/a:xfrm/a:ext"):
            coord.getparent().remove(coord)
    else:
        content = element.xpath(roots[typ])[0]
        for col in content.xpath(".//a:gridCol"):
            col.attrib.pop("w", None)
        for row in content.xpath(".//a:tr"):
            row.attrib.pop("h", None)
    parts = []
    for node, key, rid in rel_attributes(content):
        rel = shape.part.rels[rid]
        parts.append([rel.reltype, rel.target_ref if rel.is_external else part_fingerprint(rel.target_part)])
        node.set(key, f"resource{len(parts)}")
    return {"kind": typ, "payload": xml_hash(content), "resources": parts}


def fit_lengths(items, prop, available):
    original = [getattr(item, prop) for item in items]
    total = sum(original)
    if total <= 0:
        raise ValueError("source table has zero total size")
    used = 0
    for i, item in enumerate(items):
        value = available - used if i == len(original)-1 else round(available * original[i] / total)
        setattr(item, prop, value)
        used += value


def rotated_size(width, height, degrees):
    radians = math.radians(degrees)
    c, s = abs(math.cos(radians)), abs(math.sin(radians))
    return width*c + height*s, width*s + height*c


def visible_box_pt(shape):
    w, h = shape.width, shape.height
    rw, rh = rotated_size(w, h, shape.rotation)
    return [v / 12700 for v in (shape.left + (w-rw)/2, shape.top + (h-rh)/2, rw, rh)]


def insert(slide, target, original):
    typ = kind(original)
    node = deepcopy(original._element)
    if typ == "group":
        if node.xpath(".//a:graphicData[not(c:chart or a:tbl)] | .//p:contentPart | .//p:ph"):
            raise ValueError("group contains a nonportable graphic or inherited placeholder")
        members = set(node.xpath(".//p:cNvPr/@id"))
        for edge in original.part._element.xpath(".//a:stCxn | .//a:endCxn"):
            if edge.get("id") in members and original._element not in edge.iterancestors():
                raise ValueError("a connector outside the group points to a group member")
        first_child = 1 + max(map(int, slide._element.xpath(".//p:cNvPr/@id")))
        rebind_group(node, target.shape_id, first_child)
    occupied = {p.partname for p in slide.part.package.iter_parts()}
    copies = {}
    for owner, key, rid in rel_attributes(node):
        rel = original.part.rels[rid]
        if rel.is_external or rel.reltype.rsplit("/", 1)[-1] in {"slide", "slideLayout", "slideMaster"}:
            raise ValueError(f"{original.name}: external or navigation link requires separate review")
        part = clone_part(rel.target_part, slide.part.package, copies, occupied)
        owner.set(key, slide.part.relate_to(part, rel.reltype))
    node.xpath(".//p:cNvPr")[0].set("id", str(target.shape_id))
    nv = node.xpath(".//p:nvPr")[0]
    for ph in nv.xpath("./p:ph"):
        nv.remove(ph)
    if target.is_placeholder and typ != "group":
        nv.insert(0, deepcopy(target._element.xpath(".//p:ph")[0]))
    x, y, w, h = target.left, target.top, target.width, target.height
    if typ in {"group", "picture"}:
        cropped_w, cropped_h = original.width, original.height
    if typ == "picture":
        image_w, image_h = original.image.size
        cropped_w = image_w * (1-original.crop_left-original.crop_right)
        cropped_h = image_h * (1-original.crop_top-original.crop_bottom)
    if typ in {"group", "picture"}:
        if min(cropped_w, cropped_h) <= 0:
            raise ValueError("empty source group or picture crop")
        projected_w, projected_h = rotated_size(cropped_w, cropped_h, original.rotation)
        scale = min(w/projected_w, h/projected_h)
        width, height = round(cropped_w*scale), round(cropped_h*scale)
        x, y, w, h = x+(w-width)//2, y+(h-height)//2, width, height
    target._element.getparent().replace(target._element, node)
    placed = next(obj for obj in slide.shapes if obj._element is node)
    if typ == "table":
        # Keep source row heights when a sparse table moves into a tall body slot.
        h = min(h, original.height)
        fit_lengths(placed.table.columns, "width", w)
        fit_lengths(placed.table.rows, "height", h)
    placed.left, placed.top, placed.width, placed.height = x, y, w, h
    return placed
