"""Inspect actual inputs and build an editable, template-bound presentation."""
import argparse
import io
import shutil
import sys
import tempfile
from pathlib import Path

import fitz
import pptx
from pptx import Presentation
from pptx.enum.text import MSO_AUTO_SIZE, MSO_ANCHOR
from pptx.util import Inches, Pt

from charts import add_chart
from comparisons import bind
from sources import check_claim, checked_evidence, digest, index, open_template, read, shape_info, shape_texts, write
from talk import evidence_usage, prepare, rehearsal


def geometry(obj):
    return tuple(int(v) for v in (obj.left, obj.top, obj.width, obj.height))


def slot(slide, spec, canvas):
    if "shape_id" in spec:
        matches = [s for s in slide.shapes if s.shape_id == spec["shape_id"]]
        if len(matches) != 1:
            raise ValueError(f"expected one shape with ID {spec['shape_id']!r}, found {len(matches)}")
        shape = matches[0]
    elif "shape_name" in spec:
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


def write_text(shape, lines, block):
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    if "vertical" in block:
        frame.vertical_anchor = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE,
                                 "bottom": MSO_ANCHOR.BOTTOM}[block["vertical"]]
    for i, text in enumerate(lines):
        p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        p.text = text
        if block.get("pt"):
            p.font.size = Pt(block["pt"])
        if "gap_pt" in block and i < len(lines)-1:
            p.space_after = Pt(block["gap_pt"])


def insert_visual(slide, target, spec, sources, entries):
    x, y, w, h = geometry(target)
    cells = []
    if spec["kind"] == "table":
        rows = spec["rows"]
        if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
            raise ValueError("native table needs a nonempty rectangular grid")
        row_goal = Pt(spec.get("row_pt", max(36, 2 * spec.get("pt", 18))))
        h = min(h, len(rows) * row_goal)
        frame = slide.shapes.add_table(len(rows), len(rows[0]), x, y, w, h)
        table = frame.table
        top = y
        for r, row in enumerate(rows):
            left = x
            for c, claim in enumerate(row):
                value = check_claim(claim, entries)
                cell = table.cell(r, c)
                cell.text = value
                if spec.get("vertical") == "middle":
                    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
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
        frame = slide.shapes.add_picture(io.BytesIO(pix.tobytes("png")), x + (w-pw)//2, y + (h-ph)//2, pw, ph)
    # Removing the unused slot leaves the original layout/master intact.
    target._element.getparent().remove(target._element)
    return cells, [v / 12700 for v in geometry(frame)]


def review_originals(originals, used, decisions, entries, records, refs):
    """Keep unresolved objects in the working copy, but make the export require review."""
    by_id = {item["shape_id"]: item for item in decisions}
    if len(by_id) != len(decisions):
        raise ValueError("duplicate decisions for a starting shape")
    log = []
    for shape in originals:
        key = shape.shape_id
        if key in used:
            log.append({"shape_id": key, "name": shape.name, "action": "replaced"})
            continue
        obj = shape_info(shape)
        texts = list(shape_texts(obj))
        decision = by_id.pop(key, None)
        if decision is None:
            if not texts and obj["type"] in ("PLACEHOLDER", "TEXT_BOX", "AUTO_SHAPE", "LINE") and not (
                    shape.has_table or shape.has_chart or shape._element.tag.endswith("}pic")):
                continue
            log.append({**obj, "action": "review"})
            continue
        action, reason = decision["action"], decision["reason"]
        if not isinstance(reason, str) or not reason.strip() or action not in ("omit", "keep", "decoration"):
            raise ValueError(f"starting shape {key} needs an action and reason")
        info = {"shape_id": key, "name": shape.name, "action": action, "reason": reason}
        if action != "keep" and "refs" in decision:
            raise ValueError(f"only retained content can count as evidence for shape {key}")
        if action == "omit":
            shape._element.getparent().remove(shape._element)
        elif action == "keep":
            cited = decision["refs"]
            if not isinstance(cited, list) or not cited or any(k not in entries for k in cited):
                raise ValueError(f"starting shape {key} needs evidence references")
            for text in texts:
                check_claim({**decision, "text": text}, entries)
            refs.extend(cited)
            info["refs"] = cited
            records.append({"kind": "retained", "box_pt": [v / 12700 for v in geometry(shape)],
                            "texts": texts, "binding": decision})
        log.append(info)
    if by_id:
        raise ValueError(f"starting objects absent or already replaced: {sorted(by_id)}")
    return log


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
    originals = list(slide.shapes) if fill else []
    if not fill and spec.get("originals"):
        raise ValueError("originals requires fill mode")
    title = spec["title"]
    for block in [{"kind": "text", **title, "lines": [title]}, *spec["blocks"]]:
        shape = slot(slide, block, canvas)
        if shape.shape_id in used:
            raise ValueError(f"duplicate slot or shape {shape.name}")
        used.add(shape.shape_id)
        box = [v / 12700 for v in geometry(shape)]  # PDF points
        kind = block["kind"]
        cells, texts = [], []
        if kind == "text":
            claims = block["lines"]
            if not claims:
                raise ValueError("empty text block")
            texts = [check_claim(claim, entries) for claim in claims]
            write_text(shape, texts, block)
            for claim in claims:
                refs.extend(claim["refs"])
        elif kind == "figure":
            refs.append(block["evidence"])
            cells, box = insert_visual(slide, shape, block, sources, entries)
        elif kind == "chart":
            texts, point_refs = add_chart(slide, shape, block, entries)
            refs.extend(point_refs)
        elif kind == "table":
            cells, box = insert_visual(slide, shape, block, sources, entries)
            for row in block["rows"]:
                for claim in row:
                    refs.extend(claim["refs"])
        elif kind == "template_text":
            # Fixed conference label, date or page number; never use for scientific claims.
            texts = [block["text"]]
            write_text(shape, texts, block)
        else:
            raise ValueError(f"unknown block kind {kind}")
        records.append({"kind": kind, "box_pt": box, "texts": texts, "cells": cells, "binding": block})
    decisions = review_originals(originals, used, spec.get("originals", []), entries, records, refs)
    visible = list(dict.fromkeys(refs))
    unique = list(dict.fromkeys(refs + spec["speaking_refs"]))
    return {"slide": number, "layout": slide.slide_layout.name,
            "layout_part": str(slide.slide_layout.part.partname), "seconds": spec["seconds"],
            "id": spec["id"], "spoken": spec["spoken"], "transition": spec["transition"],
            "timing": spec["timing"], "evidence": unique, "visible_evidence": visible, "objects": records,
            "starting_objects": decisions}


def build(plan_path, brief_path, out):
    original = read(plan_path)
    brief = read(brief_path)
    base = plan_path.resolve().parent
    sources, entries = checked_evidence(original, base)
    plan = bind(original, sources, entries)
    route, slides = prepare(brief, plan, entries)
    template = base / plan["template"]["path"]
    if digest(template) != plan["template"]["sha256"]:
        raise ValueError("template hash differs; inspect the actual template")
    if out.exists():
        raise ValueError("choose a new revision folder to keep the previous deck and preview together")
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
            record = make_slide(deck, slide, sources, entries, number, fill)
            if "strength" in slide:
                record["strength"] = slide["strength"]
            visible = set(record["visible_evidence"])
            if not set(route["selected"][number-1]["refs"]).issubset(visible):
                raise ValueError("the chosen card evidence must appear in the visible slide's source map")
            for item in plan["qa"]:
                if item["page_id"] == slide["id"] and item["about"] not in visible:
                    raise ValueError(f"question anchor {item['about']!r} does not support this page")
            pages.append(record)
        except (KeyError, AttributeError, TypeError, ValueError, IndexError) as exc:
            raise ValueError(f"slide {number}: {exc}") from exc
    usage = evidence_usage(pages, route, plan["qa"], entries)
    guide = rehearsal(route, slides, pages, plan["qa"], entries, usage)
    for page, slide in zip(pages, deck.slides, strict=True):
        frame = slide.notes_slide.notes_text_frame
        if frame is None:
            raise ValueError("template notes master lacks a notes body")
        frame.text = page["notes"]
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp) / "revision"
        stage.mkdir()
        target = stage / "presentation.pptx"
        deck.save(target)
        reopened = Presentation(target)
        for page, actual in zip(pages, reopened.slides, strict=True):
            if page["notes"] != actual.notes_slide.notes_text_frame.text:
                raise ValueError(f"slide {page['slide']}: notes changed on reopening")
        write(stage/"evidence.json", {"case_id": plan["case_id"], "audience": route["audience"],
              "sources": {k: {"path": v["path"], "sha256": v["sha256"]} for k, v in sources.items()},
              "template": plan["template"], "input_plan_sha256": digest(plan_path), "deck_sha256": digest(target),
              "pptx_version": pptx.__version__, "python_version": sys.version.split()[0],
              "pymupdf_version": fitz.VersionBind, "evidence": entries, "pages": pages,
              "brief_sha256": digest(brief_path), "selection": route, "qa": plan["qa"], "evidence_usage": usage,
              "uncertainty": plan["uncertainty"], "changes": plan["changes"]})
        shutil.copyfile(brief_path, stage/"brief.json")
        # Keep the delivered plan replayable from its new directory.
        replay = {**original, "template": {**plan["template"], "path": str(template.resolve())},
                  "sources": {k: {**spec, "path": sources[k]["path"]} for k, spec in plan["sources"].items()}}
        write(stage/"plan.json", replay)
        (stage/"rehearsal.md").write_text(guide, encoding="utf-8")
        stage.rename(out)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("inspect")
    scan.add_argument("paths", nargs="+", type=Path)
    scan.add_argument("--out", type=Path, required=True)
    make = sub.add_parser("build")
    make.add_argument("plan", type=Path)
    make.add_argument("--brief", required=True, type=Path)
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
        elif args.command == "build":
            build(args.plan, args.brief, args.out)
            for page in read(args.out / "evidence.json")["pages"]:
                for obj in page["starting_objects"]:
                    if obj["action"] == "review":
                        print(f"Review slide {page['slide']} original shape {obj['shape_id']} ({obj['name']})",
                              file=sys.stderr)
    except Exception as exc:
        sys.exit(f"{args.command}: {exc}")
