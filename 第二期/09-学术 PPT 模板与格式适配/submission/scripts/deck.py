"""Inspect actual inputs and build an editable, template-bound presentation."""
import argparse
from copy import deepcopy
import io
import math
import shutil
import sys
import tempfile
from pathlib import Path

import fitz
import pptx
from pptx import Presentation
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.util import Inches, Pt

from charts import add_chart
from comparisons import chart_review, table_bindings
from measurements_grid import compare_title, visual_grid
from template_marks import static_marks, apply_marks
from native import insert, shape_at, visible_box_pt
from pagination import ensure_footer, number_blocks, number_holder, write_number
from verify import verify
from coverage_map import account_for_start
from sources import check_claim, check_notes, checked_evidence, digest, index, open_template, read, write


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
    # Paragraph.text would turn embedded newlines into soft breaks on save.
    for i, text in enumerate(part for line in lines for part in line.split("\n")):
        p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        p.text = text
        if pt:
            p.font.size = Pt(pt)


def insert_visual(slide, target, spec, sources, entries):
    x, y, w, h = geometry(target)
    cells = []
    if spec["kind"] == "table":
        rows = spec["rows"]
        if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
            raise ValueError("native table needs a nonempty rectangular grid")
        row_goal = Pt(spec.get("row_pt", max(36, 2 * spec.get("pt", 18))))
        h = min(h, len(rows) * row_goal)
        table = slide.shapes.add_table(len(rows), len(rows[0]), x, y, w, h).table
        top = y
        for r, row in enumerate(rows):
            left = x
            for c, claim in enumerate(row):
                value = check_claim(claim, entries)
                cell = table.cell(r, c)
                cell.text = value
                cell.text_frame.word_wrap = True
                if spec.get("pt"):
                    cell.text_frame.paragraphs[0].font.size = Pt(spec["pt"])
                width, height = table.columns[c].width, table.rows[r].height
                cells.append({"row": r+1, "column": c+1, "text": value,
                              "box_pt": [v / 12700 for v in (left, top, width, height)]})
                left += width
            top += table.rows[r].height
        table.first_row = True
    else:
        evidence = entries[spec["evidence"]]
        x0, y0, x1, y1 = evidence["crop"]
        with fitz.open(sources[evidence["source"]]["path"]) as doc:
            page = doc[evidence["at"] - 1]
            bounds = page.rect
            clip = fitz.Rect(bounds.width*x0, bounds.height*y0, bounds.width*x1, bounds.height*y1)
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=clip, alpha=False)
            if not pix.width or not pix.height or pix.is_unicolor:
                raise ValueError(f"{spec['evidence']}: blank or solid-color crop on PDF page {evidence['at']}; "
                                 "check normalized bounds against the actual figure")
            scale = min(w / pix.width, h / pix.height)
            pw, ph = int(scale * pix.width), int(scale * pix.height)
            slide.shapes.add_picture(io.BytesIO(pix.tobytes("png")), x + (w-pw)//2, y + (h-ph)//2, pw, ph)
    # Removing the unused slot leaves the original layout/master intact.
    target._element.getparent().remove(target._element)
    return cells


def make_slide(deck, spec, sources, entries, number, fill, starting, min_font_pt=None):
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
        cells, texts = [], []
        record = {"kind": kind, "box_pt": box, "binding": block, "shape_id": shape.shape_id}
        requested = block.get("pt")
        if (min_font_pt and kind in {"text","template_text","table","page_number"} and
                ((type(requested) in (int,float) and 0 < requested < min_font_pt)
                 or (requested is None and kind in {"page_number","template_text"}))):
            block = {**block, "pt": min_font_pt}
            record["font_change"] = {"requested_pt": requested, "applied_pt": min_font_pt}
        if kind == "text":
            claims = block["lines"]
            if not claims:
                raise ValueError("empty text block")
            texts = [check_claim(claim, entries) for claim in claims]
            write_text(shape, texts, block.get("pt"))
            for claim in claims:
                refs.extend(claim["refs"])
        elif kind == "figure":
            refs.append(block["evidence"])
            insert_visual(slide, shape, block, sources, entries)
        elif kind == "native":
            if starting is None or not block.get("refs"):
                raise ValueError("native objects require starting_deck, origin and scientific refs")
            refs.extend(block["refs"])
            original = shape_at(starting, block["origin"])
            placed = insert(slide, shape, original)
            record["target_box_pt"] = box
            record["box_pt"] = visible_box_pt(placed)
            if placed.has_table:
                texts = [cell.text for cell in placed.table.iter_cells() if cell.text and not cell.is_spanned]
            elif placed._element.tag.endswith("}pic"):
                record["kind"] = "figure"
            elif placed._element.tag.endswith("}grpSp"):
                record["kind"] = "group"
                texts = block.get("render_labels", placed._element.xpath(".//p:txBody/a:p/a:r/a:t/text()"))
            else:
                texts = block.get("render_labels", [])
        elif kind == "chart":
            texts, point_refs, record["chart_points"] = add_chart(slide, shape, block, entries, sources)
            refs.extend(point_refs)
        elif kind == "table":
            cells = insert_visual(slide, shape, block, sources, entries)
            record["table_bindings"] = table_bindings(block["rows"], entries)
            for row in block["rows"]:
                for claim in row:
                    refs.extend(claim["refs"])
        elif kind == "page_number" or (kind == "template_text" and number_holder(shape)
                                        and block["text"].strip().isdecimal()):
            ordinal = int(deck.part._element.get("firstSlideNum", "1")) + number - 1
            write_number(shape, ordinal, block.get("pt"))
            texts, record["kind"] = [str(ordinal)], "page_number"
        elif kind == "template_text":
            texts = [block["text"]]
            write_text(shape, texts, block.get("pt"))
        else:
            raise ValueError(f"unknown block kind {kind}")
        if kind in {"figure", "chart", "table"}:
            created = slide.shapes[-1]
            if shape.is_placeholder:
                created._element.xpath(".//p:nvPr")[0].insert(0, deepcopy(shape._element.xpath(".//p:ph")[0]))
            record["shape_id"] = created.shape_id
            record["box_pt"] = [v / 12700 for v in geometry(created)]
        records.append({**record, "texts": texts, "cells": cells})
    notes = spec["notes"].strip()
    if (not notes and not spec.get("keep_notes_from")) or notes == title["text"]:
        raise ValueError("supply real speaker notes")
    unique = list(dict.fromkeys(refs + spec.get("speaking_refs", [])))
    notes, notes_issues = check_notes(notes, spec.get("speaking_refs", unique), entries)
    locations = [
        f"{key} — {entries[key]['source']} · {entries[key]['unit']} {entries[key]['at']}"
        + (f"–{entries[key]['through']}" if "through" in entries[key] else "")
        + f" · {entries[key]['label']}" for key in unique]
    frame = slide.notes_slide.notes_text_frame
    if frame is None:
        raise ValueError("template notes master lacks a notes body")
    original_notes = []
    for page in spec.get("keep_notes_from", []):
        if starting is None or not 1 <= page <= len(starting.slides):
            raise ValueError(f"unknown original notes page {page}")
        src = starting.slides[page-1]
        if src.has_notes_slide and src.notes_slide.notes_text_frame is not None:
            original_notes.append(src.notes_slide.notes_text_frame.text)
    if not notes and not any(t.strip() and t.strip() != title["text"] for t in original_notes):
        raise ValueError("supply real speaker notes or retain substantive notes from the starting deck")
    frame.text = "\n\n".join(filter(None, [notes, *original_notes, "\n".join(locations)]))
    return {"slide": number, "role": spec.get("role"), "claim": title, "layout": slide.slide_layout.name,
            "layout_part": str(slide.slide_layout.part.partname), "seconds": spec["seconds"],
            "notes": frame.text, "notes_issues": notes_issues, "evidence": unique, "objects": records}


def build(plan_path, out, page_numbers=None, min_font_pt=None, footer=None):
    plan = read(plan_path)
    if isinstance(footer, str) and footer.strip():
        plan["footer"] = footer.strip()
    if page_numbers is not None:
        plan["page_numbers"] = page_numbers
    floors = [f for f in (min_font_pt, plan.get("min_font_pt")) if f is not None]
    if floors:
        if any(type(f) not in (int, float) or not math.isfinite(f) or f <= 0 for f in floors):
            raise ValueError("min_font_pt must be a positive number of points; use min_render_pt on individual blocks for role-specific floors")
        plan["min_font_pt"] = max(floors)
    slides = plan["slides"]
    if not slides or len(slides) != plan["slide_count"]:
        raise ValueError("slide count differs from plan constraints")
    times = [slide["seconds"] for slide in slides]
    budget = plan["duration_seconds"]
    if (type(budget) not in (int, float) or
        any(type(t) not in (int, float) or t <= 0 or not math.isfinite(t) for t in times)
        or not math.isclose(sum(times), budget)):
        raise ValueError("page speaking times must be positive and sum to the planned duration")
    if not plan["audience"].strip():
        raise ValueError("specify audience from the case")
    base = plan_path.resolve().parent
    starting, crosswalk = account_for_start(plan, base)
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
    marks = static_marks(deck) if not fill and plan.get("preserve_template_marks", True) else []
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
            ensure_footer(deck, plan, slide, number-1)
            slide = {**slide, "blocks": number_blocks(deck, plan, slide, number-1)}
            pages.append(make_slide(deck, slide, sources, entries, number, fill, starting, plan.get("min_font_pt")))
            if marks:
                apply_marks(deck.slides[number-1],marks,pages[-1])
        except (KeyError, AttributeError, TypeError, ValueError, IndexError) as exc:
            raise ValueError(f"slide {number}: {exc}") from exc
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        stage = Path(temp)
        target = stage / "presentation.pptx"
        deck.save(target)
        reopened = Presentation(target)
        for page, actual in zip(pages, reopened.slides, strict=True):
            if page["notes"] != actual.notes_slide.notes_text_frame.text:
                raise ValueError(f"slide {page['slide']}: notes changed on reopening")
            visuals = {s.shape_id: s for s in actual.shapes if s.has_chart or s.has_table}
            for obj in page["objects"]:
                if obj["kind"] != "native" or obj["shape_id"] not in visuals:
                    continue
                shape = visuals[obj["shape_id"]]
                refs = obj["binding"]["refs"]
                grid = visual_grid(shape, refs, entries, sources)
                compare_title(page["claim"]["text"], grid)
                if shape.has_chart:
                    citations = [(k, entries[k].get("quote", "")) for k in refs]
                    review = chart_review(shape.chart, citations, page["claim"]["text"])
                    if grid:
                        review["grid"] = grid
                        review["issues"].extend(grid["issues"])
                        review["status"] = "conflict" if review["issues"] else grid["status"]
                    obj["chart_review"] = review
                elif grid:
                    obj["table_review"] = grid
        replay = {**plan, "template": {**plan["template"], "path": str(template.resolve())},
                  "sources": {k: {"path": v["path"], "sha256": v["sha256"]} for k,v in sources.items()}}
        if starting is not None:
            replay["starting_deck"] = {**plan["starting_deck"], "path": str((base / plan["starting_deck"]["path"]).resolve())}
        write(stage/"replay.json", replay)
        write(stage/"evidence.json", {"case_id": plan["case_id"], "audience": plan["audience"],
              "sources": {k: {"path": v["path"], "sha256": v["sha256"]} for k, v in sources.items()},
              "template": plan["template"], "plan_sha256": digest(plan_path), "deck_sha256": digest(target),
              "pptx_version": pptx.__version__, "python_version": sys.version.split()[0],
              "pymupdf_version": fitz.VersionBind, "evidence": entries, "pages": pages,
              "starting_objects": crosswalk, "page_numbers": plan.get("page_numbers"), "min_font_pt": plan.get("min_font_pt"),
              "footer": plan.get("footer"), "uncertainty": plan["uncertainty"], "changes": plan["changes"]})
        verify(stage/"replay.json", stage)
        for item in stage.iterdir():
            shutil.move(item, out/item.name)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("inspect")
    scan.add_argument("paths", nargs="+", type=Path)
    scan.add_argument("--out", type=Path, required=True)
    make = sub.add_parser("build")
    make.add_argument("plan", type=Path)
    make.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    try:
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
