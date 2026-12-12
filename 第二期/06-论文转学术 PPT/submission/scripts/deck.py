"""Inspect actual inputs and build an editable, template-bound presentation."""
import argparse
import hashlib
import io
import math
import re
import shutil
import sys
import tempfile
from pathlib import Path

import fitz
import pptx
from pptx import Presentation
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from bindings import audit_grid
from charts import add_chart
from claims import check_group_trend, check_sample_facts, speaker_notes, validate_before_after, validate_comparisons
from reading import thumbnail
from rehearse import rehearsal
from sources import QUANTITY, check_claim, checked_evidence, digest, index, locate_cells, open_template, read, write


def geometry(obj):
    return tuple(int(v) for v in (obj.left, obj.top, obj.width, obj.height))


def slot(slide, spec, canvas):
    if "shape_name" in spec:
        matches = [shape for shape in slide.shapes if shape.name == spec["shape_name"]]
        if len(matches) != 1:
            raise ValueError(f"expected one shape named {spec['shape_name']!r}, found {len(matches)}")
        shape = matches[0]
    elif "slot" in spec:
        idx = spec["slot"]
        try:
            shape = slide.placeholders[idx]
        except KeyError:
            slide.shapes.clone_placeholder(slide.slide_layout.placeholders.get(idx=idx))
            shape = slide.placeholders[idx]
    else:
        # A rectangle is allowed only when the template lacks a suitable slot.
        if not spec.get("placement_reason"):
            raise ValueError("a free box needs placement_reason and box in slide inches")
        shape = slide.shapes.add_textbox(*(Inches(v) for v in spec["box"]))
    x, y, w, h = geometry(shape)
    if min(x, y) < -127 or min(w, h) <= 0 or x + w > canvas[0] + 127 or y + h > canvas[1] + 127:
        raise ValueError(f"{shape.name}: slot outside slide")
    return shape


def write_text(shape, lines, pt=None):
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    for i, text in enumerate(lines):
        p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        p.text = text
        if pt:
            p.font.size = Pt(pt)


def focus_text(shape, texts, block, entries, sources):
    """Keep an editable takeaway, explanation and source within the actual text slot."""
    if not 1 <= len(texts) <= 3:
        raise ValueError("focus needs one to three short lines; split a longer argument")
    refs = block["cite"]
    if not refs or any(key not in {r for claim in block["lines"] for r in claim["refs"]} for key in refs):
        raise ValueError("cite must select evidence IDs used by these lines")
    locators = []
    for key in refs:
        e = entries[key]
        name = sources[e["source"]].get("display", e["source"])
        unit = "p." if e["unit"] == "PDF page" else e["unit"]
        end = f"–{e['through']}" if "through" in e else ""
        locators.append(f"{name}   ·   {unit} {e['at']}{end}   ·   {e['label']}")
    # Keep "117 W/m²" together in narrow template columns.
    texts[:] = [QUANTITY.sub(lambda m: m.group().replace(" ", "\u00a0"), t) for t in texts]
    texts.append("     /     ".join(dict.fromkeys(locators)))
    write_text(shape, texts)
    frame = shape.text_frame
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    wide = shape.width >= Inches(7)
    size = block.get("pt", 23 if wide else 19)
    for i, paragraph in enumerate(frame.paragraphs):
        properties = paragraph._p.get_or_add_pPr()
        properties.set("marL", "0")
        properties.set("indent", "0")
        for tag in ("buNone", "buChar", "buAutoNum", "buBlip"):
            for el in properties.xpath("./a:"+tag):
                properties.remove(el)
        properties.insert_element_before(OxmlElement("a:buNone"), "a:tabLst", "a:defRPr", "a:extLst")
        citation = i == len(texts)-1
        paragraph.space_before = Pt(0 if i == 0 else 22 if citation else 14)
        paragraph.space_after = Pt(0)
        paragraph.font.size = Pt(14 if citation else size+(7 if wide else 3) if i == 0 else size)
        paragraph.font.bold = i == 0
        if i == 0 or citation:
            paragraph.font.color.theme_color = MSO_THEME_COLOR.ACCENT_1


def insert_panels(slide, target, block, sources, entries):
    """Fit each original crop without stretching, preserving an editable image per panel."""
    if "panels" in block:
        ids = block["panels"]
        if ("evidence" in block or not isinstance(ids, list) or len(ids) != 2
                or not all(isinstance(k, str) for k in ids) or ids[0] == ids[1]):
            raise ValueError("use two distinct evidence IDs in panels or one figure evidence ID")
    else:
        ids = [block["evidence"]]
    x, y, width, height = geometry(target)
    gap = Pt(10) if len(ids) > 1 else 0
    row_h = (height-gap)//len(ids)
    images = []
    for row, key in enumerate(ids):
        evidence = entries[key]
        x0, y0, x1, y1 = evidence["crop"]
        with fitz.open(sources[evidence["source"]]["path"]) as doc:
            page = doc[evidence["at"]-1]
            w, h = page.rect.width, page.rect.height
            clip = fitz.Rect(w*x0, h*y0, w*x1, h*y1)
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=clip, alpha=False)
        if min(pix.width, pix.height) < 2 or pix.is_unicolor:
            raise ValueError(f"{key}: blank or empty crop on page {evidence['at']}")
        scale = min(width/pix.width, row_h/pix.height)
        pw, ph = int(scale*pix.width), int(scale*pix.height)
        top = y + row*(row_h+gap) + (row_h-ph)//2
        image = slide.shapes.add_picture(io.BytesIO(pix.tobytes("png")), x+(width-pw)//2, top, pw, ph)
        record = {"evidence": key, "shape_id": image.shape_id,
                  "box_pt": [v/12700 for v in geometry(image)],
                  "rgb_sha256": hashlib.sha256(pix.samples_mv).hexdigest(),
                  "gray_40x24": thumbnail(pix).hex()}
        if images and record["rgb_sha256"] == images[0]["rgb_sha256"]:
            raise ValueError(f"both panels show the same crop: {ids}")
        images.append(record)
    target._element.getparent().remove(target._element)
    return images


def verify_panels(deck, pages):
    for slide, page in zip(deck.slides, pages, strict=True):
        shapes = {s.shape_id: s for s in slide.shapes}
        for obj in page["objects"]:
            for panel in obj.get("images", []):
                saved = shapes[panel["shape_id"]]
                pixels = fitz.Pixmap(saved.image.blob)
                if (hashlib.sha256(pixels.samples_mv).hexdigest() != panel["rgb_sha256"]
                        or [v/12700 for v in geometry(saved)] != panel["box_pt"]):
                    raise ValueError(f"slide {page['slide']}: saved image differs from crop {panel['evidence']}")


def insert_table(slide, target, spec, entries):
    x, y, w, h = geometry(target)
    cells = []
    rows = spec["rows"]
    if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("native table needs a nonempty rectangular grid")
    validate_before_after(rows, entries)
    row_goal = Pt(spec.get("row_pt", max(36, 2 * spec.get("pt", 18))))
    table_height = min(h, len(rows) * row_goal)
    if spec.get("center"):
        y += (h-table_height)//2
    h = table_height
    table = slide.shapes.add_table(len(rows), len(rows[0]), x, y, w, h).table
    top = y
    for r, row in enumerate(rows):
        left = x
        for c, claim in enumerate(row):
            value = check_claim(claim, entries)
            cell = table.cell(r, c)
            cell.text = value
            cell.text_frame.word_wrap = True
            if spec.get("center"):
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            if spec.get("pt"):
                cell.text_frame.paragraphs[0].font.size = Pt(spec["pt"])
            width, height = table.columns[c].width, table.rows[r].height
            cells.append({"row": r+1, "column": c+1, "text": value,
                          "box_pt": [v / 12700 for v in (left, top, width, height)]})
            left += width
        top += table.rows[r].height
    table.first_row = True
    # Removing the unused slot leaves the original layout/master intact.
    target._element.getparent().remove(target._element)
    return cells


def make_slide(deck, spec, sources, entries, number, fill):
    master, layout = spec["layout"]
    if min(master, layout) < 0:
        raise ValueError("master/layout indices start at zero")
    binding = deck.slide_masters[master].slide_layouts[layout]
    slide = deck.slides[number-1] if fill else deck.slides.add_slide(binding)
    if slide.slide_layout.part != binding.part:
        raise ValueError("starting slide and requested layout differ")
    canvas = (deck.slide_width, deck.slide_height)
    records, used, refs = [], set(), []
    title = spec["title"]
    for block in [{"kind": "text", **title, "lines": [title]}, *spec["blocks"]]:
        shape = slot(slide, block, canvas)
        if shape.shape_id in used:
            raise ValueError(f"duplicate slot or shape {shape.name}")
        used.add(shape.shape_id)
        box = [v / 12700 for v in geometry(shape)]  # PDF points
        kind = block["kind"]
        cells, texts, comparisons = [], [], []
        if kind == "text":
            claims = block["lines"]
            if not claims:
                raise ValueError("empty text block")
            texts = [check_claim(claim, entries) for claim in claims]
            if block.get("focus"):
                focus_text(shape, texts, block, entries, sources)
            else:
                write_text(shape, texts, block.get("pt"))
            for claim in claims:
                refs.extend(claim["refs"])
                comparisons.extend(validate_comparisons(claim, entries))
        elif kind == "figure":
            images = insert_panels(slide, shape, block, sources, entries)
            refs.extend(panel["evidence"] for panel in images)
        elif kind == "chart":
            texts, point_refs = add_chart(slide, shape, block, entries)
            refs.extend(point_refs)
        elif kind == "table":
            cells = insert_table(slide, shape, block, entries)
            for row in block["rows"]:
                for claim in row:
                    refs.extend(claim["refs"])
        elif kind == "template_text":
            # Fixed conference label, date or page number; never use for scientific claims.
            texts = [block["text"]]
            write_text(shape, texts, block.get("pt"))
        else:
            raise ValueError(f"unknown block kind {kind}")
        record = {"kind": kind, "box_pt": box, "texts": texts, "cells": cells, "binding": block}
        if kind == "figure":
            record["images"] = images
        if kind in {"chart", "table"}:
            record["axis_checks"] = audit_grid(block, entries, sources)
            check_group_trend(title, block)
        if comparisons:
            record["comparison_checks"] = comparisons
        records.append(record)
    if fill:
        for obj in slide.placeholders:
            if obj.shape_id in used or not obj.has_text_frame:
                continue
            if re.search(r"^(?:在此处?填写|替换此处|单击此处|点击添加|click to (?:edit|add)|"
                         r"insert .+ here|replace (?:this|with)|lorem ipsum)", obj.text.strip(), re.I):
                raise ValueError(f"unreplaced prompt in starter slot {obj.placeholder_format.idx}: {obj.text[:60]}")
    notes, note_claims = speaker_notes(spec, list(dict.fromkeys(refs)), entries)
    check_sample_facts(spec, note_claims)
    for claim in note_claims:
        refs.extend(claim["refs"])
    unique = list(dict.fromkeys(refs))
    locations = [
        f"{key} — {entries[key]['source']} · {entries[key]['unit']} {entries[key]['at']}"
        + (f"–{entries[key]['through']}" if "through" in entries[key] else "")
        + f" · {entries[key]['label']}" for key in unique]
    frame = slide.notes_slide.notes_text_frame
    if frame is None:
        raise ValueError("template notes master lacks a notes body")
    frame.text = notes + "\n\n" + "\n".join(locations)
    return {"slide": number, "layout": slide.slide_layout.name,
            "layout_part": str(slide.slide_layout.part.partname), "seconds": spec["seconds"],
            "role": spec.get("role", ""), "claim": title["text"], "note_claims": note_claims,
            "notes": frame.text, "evidence": unique, "objects": records}


def build(plan_path, out):
    plan = read(plan_path)
    if "case" in plan:
        from prepare import verify_case
        verify_case(plan, plan_path.resolve().parent)
    slides = plan["slides"]
    if not slides or len(slides) != plan["slide_count"]:
        raise ValueError("slide count differs from plan constraints")
    times = [slide["seconds"] for slide in slides]
    if any(t <= 0 or not math.isfinite(t) for t in times) or not math.isclose(sum(times), plan["duration_seconds"]):
        raise ValueError("page speaking times must be positive and sum to the planned duration")
    if not plan["audience"].strip():
        raise ValueError("specify audience from the case")
    base = plan_path.resolve().parent
    sources, entries = checked_evidence(plan, base)
    template = base / plan["template"]["path"]
    if digest(template) != plan["template"]["sha256"]:
        raise ValueError("template hash differs; inspect the actual template")
    if out.exists() and any(out.iterdir()):
        raise ValueError("choose an empty revision folder to keep the previous deck and preview together")
    deck = open_template(template)
    mode = plan.get("mode", "generate")
    if mode not in {"generate", "fill"}:
        raise ValueError("mode must be generate or fill")
    fill = mode == "fill"
    if fill:
        if len(deck.slides) != len(slides):
            raise ValueError("fill mode preserves the existing slide order and count")
    else:
        for item in list(deck.slides._sldIdLst):
            deck.part.drop_rel(item.rId)
            deck.slides._sldIdLst.remove(item)
    pages = []
    for number, slide in enumerate(slides, 1):
        try:
            pages.append(make_slide(deck, slide, sources, entries, number, fill))
        except (KeyError, AttributeError, TypeError, ValueError, IndexError) as exc:
            raise ValueError(f"slide {number}: {exc}") from exc
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        stage = Path(temp)
        target = stage / "presentation.pptx"
        deck.save(target)
        reopened = Presentation(target)
        verify_panels(reopened, pages)
        deck_sha = digest(target)
        pacing = rehearsal({"case_id": plan["case_id"], "deck_sha256": deck_sha, "pages": pages}, reopened)
        write(stage/"rehearsal.json", pacing)
        visual_review = [{"slide": page["slide"], "ref": key, **entries[key]["visual_check"]}
                         for page in pages for key in page["evidence"]
                         if entries[key].get("visual_check", {}).get("status") == "review"]
        write(stage/"outline.json", {"case_id": plan["case_id"], "audience": plan["audience"],
              "duration_seconds": sum(times), "pages": [
                  {key: page[key] for key in ("slide", "role", "claim", "seconds", "evidence", "note_claims")}
                  for page in pages], "review": visual_review + [
                      {"slide": page["slide"], **check}
                      for page in pages for obj in page["objects"] for check in obj.get("axis_checks", [])
                      if check["status"] == "review"]})
        write(stage/"evidence.json", {"case_id": plan["case_id"], "audience": plan["audience"],
              "case_sha256": plan.get("case", {}).get("sha256"), "duration_seconds": sum(times),
              "sources": {k: {field: v[field] for field in ("path", "sha256", "display") if field in v}
                          for k, v in sources.items()},
              "template": plan["template"], "plan_sha256": digest(plan_path), "deck_sha256": deck_sha,
              "rehearsal_sha256": digest(stage/"rehearsal.json"),
              "outline_sha256": digest(stage/"outline.json"),
              "pptx_version": pptx.__version__, "python_version": sys.version.split()[0],
              "pymupdf_version": fitz.VersionBind, "evidence": entries, "pages": pages,
              "uncertainty": plan["uncertainty"], "changes": plan["changes"]})
        for item in stage.iterdir():
            if sys.platform == "win32":
                # Moving from TemporaryDirectory retains its owner-only ACL.
                # Create a sibling under the chosen output ACL before publishing.
                with tempfile.NamedTemporaryFile(dir=out, delete=False) as tmp, item.open("rb") as src:
                    shutil.copyfileobj(src, tmp)
                Path(tmp.name).rename(out/item.name)
            else:
                item.rename(out/item.name)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("inspect")
    scan.add_argument("paths", nargs="+", type=Path)
    scan.add_argument("--out", type=Path, required=True)
    locate = sub.add_parser("locate")
    locate.add_argument("pdf", type=Path)
    locate.add_argument("values", nargs="+")
    locate.add_argument("--page", type=int, required=True)
    locate.add_argument("--out", type=Path, required=True)
    make = sub.add_parser("build")
    make.add_argument("plan", type=Path)
    make.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    try:
        if args.command == "locate":
            matches = locate_cells(args.pdf, args.page, args.values)
            write(args.out, matches)
            sys.exit(int(any(not cells for cells in matches.values())))
        if args.command == "inspect":
            items = []
            for path in args.paths:
                try:
                    items.append(index(path))
                except Exception as exc:
                    items.append({"path": str(path), "error": str(exc)})
            write(args.out, items)
            sys.exit(int(any("error" in item for item in items)))
        build(args.plan, args.out)
    except Exception as exc:
        sys.exit(f"{args.command}: {exc}")
