"""Verify actual target-layout bindings and scientific objects against the two original decks."""
import argparse
from pathlib import Path

from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

from native import fingerprint, shape_at, visible_box_pt, xml_hash
from pagination import number_blocks
from sources import digest, open_template, read, write
from template_marks import mark_key, static_marks


def lineage(layout):
    master = layout.slide_master
    theme = master.part.part_related_by(RT.THEME)
    from hashlib import sha256
    return {"layout": xml_hash(layout._element), "master": xml_hash(master._element),
            "theme": sha256(theme.blob).hexdigest()}


def verify(plan_path, folder):
    plan = read(plan_path)
    template = open_template(plan_path.parent / plan["template"]["path"])
    source = None
    if plan.get("starting_deck"):
        start = plan_path.parent / plan["starting_deck"]["path"]
        if digest(start) != plan["starting_deck"]["sha256"]:
            raise ValueError("starting deck hash differs")
        source = Presentation(start)
    if digest(plan_path.parent / plan["template"]["path"]) != plan["template"]["sha256"]:
        raise ValueError("template hash differs")
    deck = Presentation(folder / "presentation.pptx")
    marks = dict(static_marks(template)) if plan.get("mode")!="fill" and plan.get("preserve_template_marks",True) else {}
    evidence = read(folder / "evidence.json")
    pages = evidence["pages"]
    observed = []
    if (deck.slide_width, deck.slide_height) != (template.slide_width, template.slide_height):
        raise ValueError("template canvas changed")
    for i, (spec, page, slide) in enumerate(zip(plan["slides"], pages, deck.slides, strict=True), 1):
        m, n = spec["layout"]
        actual = lineage(slide.slide_layout)
        if actual != lineage(template.slide_masters[m].slide_layouts[n]):
            raise ValueError(f"slide {i}: layout/master/theme differs from requested template")
        if page["notes"] != slide.notes_slide.notes_text_frame.text:
            raise ValueError(f"slide {i}: notes differ from evidence map")
        checks = []
        ids = slide._element.xpath(".//p:cNvPr/@id")
        if len(ids) != len(set(ids)):
            raise ValueError(f"slide {i}: duplicate shape IDs")
        shapes = {s.shape_id: s for s in slide.shapes}
        if {r["hash"] for r in page.get("template_marks",[])} != set(marks):
            raise ValueError(f"slide {i}: missing repeated template artwork")
        for record in page.get("template_marks",[]):
            if record["shape_id"] not in shapes or mark_key(shapes[record["shape_id"]]) != record["hash"]:
                raise ValueError(f"slide {i}: template artwork changed on reopening")
        blocks = number_blocks(template, {**plan, "page_numbers": evidence.get("page_numbers", plan.get("page_numbers"))}, spec, i-1)
        for block, record in zip([spec["title"], *blocks], page["objects"], strict=True):
            dest = shapes[record["shape_id"]]
            box = [v / 12700 for v in (dest.left, dest.top, dest.width, dest.height)]
            if block.get("kind") == "native":
                box = visible_box_pt(dest)
                target_box = record.get("target_box_pt", record["box_pt"])
                left, top, width, height = target_box
                x, y, w, h = box
                if x < left-.01 or y < top-.01 or x+w > left+width+.01 or y+h > top+height+.01:
                    raise ValueError(f"slide {i}, {dest.name}: rotated object extends beyond its target slot")
            if box != record["box_pt"]:
                raise ValueError(f"slide {i}, {dest.name}: placement differs from the recorded template fit")
            if block.get("kind") == "native":
                src = shape_at(source, block["origin"])
                if src.rotation != dest.rotation:
                    raise ValueError(f"slide {i}, {src.name}: rotation changed")
                if fingerprint(src) != fingerprint(dest):
                    raise ValueError(f"slide {i}, {src.name}: native object or linked data changed")
                checks.append({"source": block["origin"], "target_id": dest.shape_id, **fingerprint(dest)})
            elif record["kind"] == "page_number":
                value = str(int(template.part._element.get("firstSlideNum", "1")) + i - 1)
                fields = dest._element.xpath('.//a:fld[@type="slidenum"]/a:t/text()')
                if fields != [value] or dest.text != value:
                    raise ValueError(f"slide {i}: page number is not a dynamic field with value {value}")
            elif record["kind"] in {"text", "template_text"}:
                if dest.text != "\n".join(record["texts"]):
                    raise ValueError(f"slide {i}, {dest.name}: visible text changed")
            elif block.get("kind") == "table":
                expected = [[cell["text"] for cell in row] for row in block["rows"]]
                if not dest.has_table or [[cell.text for cell in row.cells] for row in dest.table.rows] != expected:
                    raise ValueError(f"slide {i}, {dest.name}: generated table values changed")
            if record["kind"] == "group" and "slot" in block:
                # A group has no placeholder binding. Verify the exact original slot it replaced.
                layout = template.slide_masters[m].slide_layouts[n]
                holder = layout.placeholders.get(idx=block["slot"])
                if plan.get("mode") == "fill":
                    try:
                        holder = template.slides[i-1].placeholders[block["slot"]]
                    except KeyError:
                        pass
                if holder is None or [v / 12700 for v in (holder.left, holder.top, holder.width, holder.height)] != record["target_box_pt"]:
                    raise ValueError(f"slide {i}, {dest.name}: original group slot geometry changed")
            elif "slot" in block and (not dest.is_placeholder or dest.placeholder_format.idx != block["slot"]):
                raise ValueError(f"slide {i}, {dest.name}: placeholder binding changed")
        observed.append({"slide": i, "layout_name": slide.slide_layout.name, **actual, "native": checks,
                         "verified_marks":len(marks)})
    actual_digest = digest(folder/"presentation.pptx")
    if actual_digest != evidence["deck_sha256"]:
        raise ValueError("PPTX changed since the evidence map was built; rebuild from the revised plan")
    write(folder/"inheritance.json", {"deck_sha256": actual_digest, "pages": observed})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", type=Path)
    cli.add_argument("folder", type=Path)
    args = cli.parse_args()
    verify(args.plan, args.folder)
