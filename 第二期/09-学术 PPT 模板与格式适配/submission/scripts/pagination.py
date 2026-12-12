"""Bind requested numbering to the template and write a real DrawingML field."""
from copy import deepcopy
from uuid import uuid4

from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Pt


def number_holder(shape):
    return (shape is not None and shape.is_placeholder and
            shape.placeholder_format.type == PP_PLACEHOLDER.SLIDE_NUMBER)


def ensure_footer(deck, plan, spec, index):
    """Use only an unambiguous template location. Always verify visibility after export."""
    footer = plan.get("footer")
    if not isinstance(footer, str) or not footer.strip():
        return
    text = footer.strip()
    blocks = spec["blocks"]
    if any(b["kind"] == "template_text" and b["text"].strip() == text for b in blocks):
        return
    master, layout = spec["layout"]
    design = deck.slide_masters[master].slide_layouts[layout]
    holders = [s for s in design.placeholders if s.placeholder_format.type == PP_PLACEHOLDER.FOOTER]
    if len(holders) != 1:
        return
    holder = holders[0]
    idx = holder.placeholder_format.idx
    if any(b.get("slot") == idx for b in [spec["title"], *blocks]):
        return
    if plan.get("mode") == "fill":
        existing = deck.slides[index].shapes
        if any(s.has_text_frame and s.text.strip() == text for s in existing):
            return
        if any(s.is_placeholder and s.placeholder_format.idx == idx and
               (not s.has_text_frame or s.text.strip() or any(b.get("shape_name") == s.name for b in blocks))
               for s in existing):
            return
    if any(v is None for v in (holder.left, holder.top, holder.width, holder.height)):
        return
    blocks.append({"kind":"template_text", "slot":idx, "text":text})
    plan.setdefault("changes", []).append(f"Slide {index+1}: added case footer in template slot {idx}.")


def number_blocks(deck, plan, spec, index):
    blocks = list(spec["blocks"])
    policy = plan.get("page_numbers")
    if not isinstance(policy, bool):
        return blocks
    master, layout = spec["layout"]
    design = deck.slide_masters[master].slide_layouts[layout]
    slide = deck.slides[index] if plan.get("mode") == "fill" else None
    holders = [s for s in design.placeholders if number_holder(s)]
    slots = {s.placeholder_format.idx for s in holders}
    existing = [] if slide is None else [s for s in slide.shapes if number_holder(s) or
                                         s._element.xpath('.//a:fld[@type="slidenum"]')]
    mapped = [b for b in blocks if b["kind"] == "page_number" or b.get("slot") in slots or
              any(s.name == b.get("shape_name") for s in existing)]
    if not policy:
        if mapped or existing:
            raise ValueError("page_numbers is false but the plan or fill slide contains a number location; reconcile it with the case")
        return blocks
    if len(mapped) > 1 or len(existing) > 1:
        raise ValueError("ambiguous page number fields; select a single template location")
    if mapped:
        item = mapped[0]
        if item["kind"] not in {"page_number", "template_text"}:
            raise ValueError("page number location is occupied by other content")
        if existing and item.get("shape_name") != existing[0].name and not (
                number_holder(existing[0]) and item.get("slot") == existing[0].placeholder_format.idx):
            raise ValueError("requested number duplicates an existing page number field")
        blocks[blocks.index(item)] = {**item, "kind": "page_number"}
    elif existing:
        blocks.append({"kind": "page_number", "shape_name": existing[0].name})
    elif len(holders) == 1:
        blocks.append({"kind": "page_number", "slot": holders[0].placeholder_format.idx})
    else:
        raise ValueError("choose a page_number block and location for this layout")
    return blocks


def write_number(shape, number, pt):
    frame = shape.text_frame
    paragraph = frame.paragraphs[0]
    node = paragraph._p
    field = OxmlElement("a:fld")
    field.set("id", "{" + str(uuid4()).upper() + "}")
    field.set("type", "slidenum")
    formatting = node.xpath("./a:fld/a:rPr | ./a:r/a:rPr")
    if formatting:
        field.append(deepcopy(formatting[0]))
    text = OxmlElement("a:t")
    text.text = str(number)
    field.append(text)
    for extra in frame.paragraphs[1:]:
        extra._p.getparent().remove(extra._p)
    paragraph.clear()
    node.insert_element_before(field, "a:endParaRPr")
    if pt:
        paragraph.font.size = Pt(pt)
