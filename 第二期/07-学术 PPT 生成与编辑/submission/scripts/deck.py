"""Inspect actual inputs and build an editable, template-bound presentation."""
import argparse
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
from sources import check_claim, checked_evidence, digest, index, open_template, read, write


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
            scale = min(w / pix.width, h / pix.height)
            pw, ph = int(scale * pix.width), int(scale * pix.height)
            slide.shapes.add_picture(io.BytesIO(pix.tobytes("png")), x + (w-pw)//2, y + (h-ph)//2, pw, ph)
    # Removing the unused slot leaves the original layout/master intact.
    target._element.getparent().remove(target._element)
    return cells


def make_slide(deck, spec, sources, entries, number, fill, slide=None):
    master, layout = spec["layout"]
    if min(master, layout) < 0:
        raise ValueError("master/layout indices start at zero")
    binding = deck.slide_masters[master].slide_layouts[layout]
    if slide is None:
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
        record = {"kind": kind, "box_pt": box, "binding": block}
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
        elif kind == "chart":
            texts, point_refs, record["chart_points"] = add_chart(slide, shape, block, entries, sources)
            refs.extend(point_refs)
        elif kind == "table":
            cells = insert_visual(slide, shape, block, sources, entries)
            for row in block["rows"]:
                for claim in row:
                    refs.extend(claim["refs"])
        elif kind == "template_text":
            # Fixed conference label, date or page number; never use for scientific claims.
            texts = [block["text"]]
            write_text(shape, texts, block.get("pt"))
        else:
            raise ValueError(f"unknown block kind {kind}")
        records.append({**record, "texts": texts, "cells": cells})
    notes = spec["notes"].strip()
    if not notes or notes == title["text"]:
        raise ValueError("supply real speaker notes")
    unique = list(dict.fromkeys(refs))
    locations = [
        f"{key} — {entries[key]['source']} · {entries[key]['unit']} {entries[key]['at']}"
        + (f"–{entries[key]['through']}" if "through" in entries[key] else "")
        + f" · {entries[key]['label']}" for key in unique]
    frame = slide.notes_slide.notes_text_frame
    if frame is None:
        raise ValueError("template notes master lacks a notes body")
    frame.text = notes + "\n\n" + "\n".join(locations)
    return {"slide": number, "role": spec.get("role"), "claim": title, "layout": slide.slide_layout.name,
            "layout_part": str(slide.slide_layout.part.partname), "seconds": spec["seconds"],
            "notes": frame.text, "evidence": unique, "objects": records}


def build(plan_path, out):
    plan = read(plan_path)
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
        for page, actual in zip(pages, reopened.slides, strict=True):
            if page["notes"] != actual.notes_slide.notes_text_frame.text:
                raise ValueError(f"slide {page['slide']}: notes changed on reopening")
        replay = {**plan, "template": {**plan["template"], "path": str(template.resolve())},
                  "sources": {k: {"path": v["path"], "sha256": v["sha256"]} for k,v in sources.items()}}
        write(stage/"replay.json", replay)
        write(stage/"evidence.json", {"case_id": plan["case_id"], "audience": plan["audience"],
              "sources": {k: {"path": v["path"], "sha256": v["sha256"]} for k, v in sources.items()},
              "template": plan["template"], "plan_sha256": digest(plan_path), "deck_sha256": digest(target),
              "pptx_version": pptx.__version__, "python_version": sys.version.split()[0],
              "pymupdf_version": fitz.VersionBind, "evidence": entries, "pages": pages,
              "uncertainty": plan["uncertainty"], "changes": plan["changes"]})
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
