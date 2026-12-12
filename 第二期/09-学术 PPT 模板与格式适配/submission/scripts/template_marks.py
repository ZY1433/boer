"""Preserve recurring static margin artwork on the template's actual sample slides."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import re

from pptx.oxml.ns import qn
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

from native import rel_attributes, xml_hash


def mark_key(shape):
    node = deepcopy(shape._element)
    props = node.xpath(".//p:cNvPr")[0]
    for attr in ("id", "name"):
        props.attrib.pop(attr,None)
    for element,attr,rid in rel_attributes(node):
        rel = shape.part.rels[rid]
        if rel.is_external or rel.reltype != RT.IMAGE:
            return None
        element.set(attr,sha256(rel.target_part.blob).hexdigest())
    return xml_hash(node)


def static_marks(deck):
    """Require identical geometry, styling and contents across at least two examples."""
    if len(deck.slides)<2:
        return []
    shared = None
    width, height = deck.slide_width, deck.slide_height
    for page in deck.slides:
        one = {}
        for shape in page.shapes:
            if (shape.is_placeholder or shape._element.tag not in (qn("p:sp"), qn("p:pic")) or
                    shape._element.xpath(".//a:fld | .//a:hlinkClick | .//a:hlinkMouseOver") or shape.rotation):
                continue
            x,y,w,h = shape.left, shape.top, shape.width, shape.height
            if None in (x,y,w,h) or min(x,y,w,h)<0 or x+w>width+127 or y+h>height+127:
                continue
            if not (y+h <= .18*height or y>=.82*height or x+w<=.12*width or x>=.88*width):
                continue
            text = shape.text.strip() if shape.has_text_frame else ""
            if len(text)>80 or re.search(r"^\d+$|\b(?:sample|example|placeholder)\b|示例|占位|单击此处",text,re.I):
                continue
            identity = mark_key(shape)
            if identity:
                one[identity] = shape
        shared = one if shared is None else {k:v for k,v in shared.items() if k in one}
        if not shared:
            return []
    return list(shared.items())


def apply_marks(slide, marks, page):
    """Keep artwork below the editable content. Avoid carrying any sample slide relationships."""
    tree = slide.shapes._spTree
    next_id = max(map(int,tree.xpath(".//p:cNvPr/@id")),default=1)+1
    page["template_marks"] = []
    for key,original in marks:
        node = deepcopy(original._element)
        for element,attr,rid in rel_attributes(node):
            # Sample slides have been detached; a new paper figure may now occupy their old media path.
            blob = original.part.rels[rid].target_part.blob
            _, target_id = slide.part.get_or_add_image_part(BytesIO(blob))
            element.set(attr,target_id)
        node.xpath(".//p:cNvPr")[0].set("id",str(next_id))
        tree.insert(2+len(page["template_marks"]),node)
        text = original.text.strip() if original.has_text_frame else ""
        page["template_marks"].append({"template_id":original.shape_id,"shape_id":next_id,
            "hash":key, "text":text, "box_pt":[v/12700 for v in
                (original.left,original.top,original.width,original.height)]})
        next_id += 1
