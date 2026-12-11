"""Inspect an actual starting deck, then issue a source-bound, object-scoped revision."""
import argparse
from difflib import SequenceMatcher
import math
from pathlib import Path
import sys
import tempfile
import unicodedata

from pptx import Presentation
from pptx.parts.slide import SlidePart
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

from charts import add_chart
from deck import geometry, insert_visual, make_slide
from scoped_package import overlay, package_diff, sequence
from sources import QUANTITY, check_claim, checked_evidence, digest, read, write


def pages_in_order(deck):
    # Presentation.slides renumbers part names on first access; retain physical identity.
    ids = deck._element.sldIdLst
    return [] if ids is None else [deck.part.related_slide(item.rId) for item in ids]


def part_name(part):
    return str(part.partname).lstrip("/")


def describe(slide):
    shapes = []
    for shape in slide.shapes:
        row = {"id": shape.shape_id, "name": shape.name, "type": shape.shape_type.name}
        if shape.has_text_frame:
            row["text"] = shape.text
        if shape.has_table:
            row["table"] = [[cell.text for cell in r.cells] for r in shape.table.rows]
        shapes.append(row)
    notes = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
    return {"part": part_name(slide.part), "layout": slide.slide_layout.name, "shapes": shapes,
            "notes": notes.text if notes is not None else ""}


def replace_fragment(frame, old, new):
    """Edit only differing characters. Equal characters retain their original rich-text run."""
    if not old or old == new or any(c in old + new for c in "\r\n\v"):
        raise ValueError("use one nonempty original fragment and one changed, single-paragraph replacement")
    matches = []
    for paragraph in frame.paragraphs:
        offset = paragraph.text.find(old)
        if offset >= 0:
            if paragraph.text.find(old, offset + 1) >= 0:
                raise ValueError("old text occurs more than once; include adjacent context")
            matches.append((paragraph, offset))
    if len(matches) != 1:
        raise ValueError(f"expected one paragraph matching {old!r}, found {len(matches)}")
    paragraph, offset = matches[0]
    runs = list(paragraph.runs)
    if "".join(r.text for r in runs) != paragraph.text:
        raise ValueError("paragraph contains a field or line break; select another paragraph or edit natively")
    offsets = []
    pos = 0
    for run in runs:
        offsets.append((pos, pos + len(run.text)))
        pos += len(run.text)
    # Work right to left: original offsets left of a completed splice remain valid.
    for kind, i, j, a, b in reversed(SequenceMatcher(None, old, new, autojunk=False).get_opcodes()):
        if kind == "equal":
            continue
        left, right = offset + i, offset + j
        if left == right:
            anchor = left - 1 if i > 0 else left
            idx = next(k for k,(start,end) in enumerate(offsets) if start <= anchor < end)
            cut = left - offsets[idx][0]
            runs[idx].text = runs[idx].text[:cut] + new[a:b] + runs[idx].text[cut:]
            continue
        first = True
        for run, (start, end) in zip(runs, offsets):
            if end <= left or start >= right or start == end:
                continue
            kept = run.text[:max(0, left-start)] + (new[a:b] if first else "") + run.text[min(end,right)-start:]
            run.text = kept
            first = False
    # A numeric-only edit inherits the adjacent unit; validate the complete quantity.
    full = unicodedata.normalize("NFKC", paragraph.text)
    start, stop = [len(unicodedata.normalize("NFKC", paragraph.text[:i])) for i in (offset, offset+len(new))]
    return [m.group() for m in QUANTITY.finditer(full) if m.end() > start and m.start() < stop]


def change_text(frame, action, evidence):
    claim = action["after"]
    new = claim["text"]
    if not new.strip():
        raise ValueError("replacement text is empty")
    old = frame.text
    quantities = replace_fragment(frame, action["before"], new)
    check_claim({**claim, "text": " | ".join(quantities) if quantities else new}, evidence)
    return {"object_before": old, "object_after": frame.text}


def locate(slide, shape_id):
    shapes = [s for s in slide.shapes if s.shape_id == shape_id]
    if len(shapes) != 1:
        raise ValueError(f"expected exactly one top-level shape with ID {shape_id}")
    return shapes[0]


def page_sequence(specs, count):
    explicit = any("from_page" in page or "new_slide" in page for page in specs)
    if not explicit:
        if len(specs) != count:
            raise ValueError("page count changed; identify each retained from_page or supply new_slide")
        return list(range(1, count+1))
    order = []
    for page in specs:
        if ("from_page" in page) == ("new_slide" in page):
            raise ValueError("give each final page exactly one of from_page or new_slide")
        origin = page.get("from_page")
        if "from_page" in page and (type(origin) is not int or not 1 <= origin <= count or origin in order):
            raise ValueError(f"invalid or repeated from_page {origin}")
        order.append(origin)
    return order


def add_planned_slide(deck, page, sources, entries, number):
    spec = {**page["new_slide"], "seconds": page["seconds"], "role": page["role"]}
    master, layout = spec["layout"]
    if min(master, layout) < 0:
        raise ValueError("master and layout indices start at zero")
    layout = deck.slide_masters[master].slide_layouts[layout]
    package = deck.part.package
    part = SlidePart.new(package.next_partname("/ppt/slides/slide%d.xml"), package, layout.part)
    rid = deck.part.relate_to(part, RT.SLIDE)
    deck._element.sldIdLst.add_sldId(rid)
    slide = part.slide
    slide.shapes.clone_layout_placeholders(layout)
    record = make_slide(deck, spec, sources, entries, number, False, slide)
    return slide, {**record, "from_page": None, "part": part_name(part), "changes": [{"kind":"insert"}]}


def apply_action(slide, action, sources, evidence):
    kind = action["kind"]
    if not action["reason"].strip():
        raise ValueError("supply the revision reason")
    old = action["before"]
    record = dict(action)
    if kind == "notes":
        frame = slide.notes_slide.notes_text_frame
        if frame is None:
            raise ValueError("notes master has no notes body")
        if old:
            record.update(change_text(frame, action, evidence))
        elif not frame.text:
            frame.text = check_claim(action["after"], evidence)
        else:
            raise ValueError("notes already exist; select the fragment to revise")
        return record, slide.notes_slide.part, None

    shape = locate(slide, action["shape_id"])
    record["shape_name"] = shape.name
    x, y, w, h = geometry(shape)
    obj = {"kind": kind, "box_pt": [v/12700 for v in (x,y,w,h)], "texts": [], "cells": []}
    if kind in {"text", "cell"}:
        if kind == "cell":
            table = shape.table
            r, c = action["row"] - 1, action["column"] - 1
            if not (0 <= r < len(table.rows) and 0 <= c < len(table.columns)):
                raise ValueError("cell address outside table; row and column start at 1")
            cell = table.cell(r,c)
            if cell.is_spanned or cell.is_merge_origin:
                raise ValueError("merged cell needs native review")
            frame = cell.text_frame
            left = x + sum(table.columns[i].width for i in range(c))
            top = y + sum(table.rows[i].height for i in range(r))
            bounds = [v/12700 for v in (left, top, table.columns[c].width, table.rows[r].height)]
        else:
            frame = shape.text_frame
        record.update(change_text(frame, action, evidence))
        if kind == "cell":
            obj["cells"].append({"row": r+1, "column": c+1, "text": frame.text, "box_pt": bounds})
        else:
            obj["texts"] = [p.text for p in frame.paragraphs if p.text]
    elif kind in {"table", "figure", "chart"}:
        if not shape.has_text_frame or shape.text != old:
            raise ValueError("visual insertion requires a designated text slot and its exact old contents")
        if kind == "chart":
            obj["texts"], record["refs"], obj["chart_points"] = add_chart(slide, shape, action, evidence, sources)
        else:
            obj["cells"] = insert_visual(slide, shape, action, sources, evidence)
            record["refs"] = ([action["evidence"]] if kind == "figure" else
                              list(dict.fromkeys(k for row in action["rows"] for claim in row for k in claim["refs"])))
    else:
        raise ValueError(f"unsupported action {kind}")
    return record, slide.part, obj


def revise(plan_path, out):
    plan = read(plan_path)
    base = plan_path.resolve().parent
    source = base / plan["parent"]["path"]
    if digest(source) != plan["parent"]["sha256"]:
        raise ValueError("parent SHA-256 mismatch; inspect the current deck")
    sources, evidence = checked_evidence(plan, base)
    deck = Presentation(source)
    originals = pages_in_order(deck)
    specs = plan["pages"]
    if not specs or len(specs) != plan["slide_count"]:
        raise ValueError("final page count and requested slide count must agree")
    order = page_sequence(specs, len(originals))
    structural = order != list(range(1,len(originals)+1))
    if not plan["actions"] and not structural:
        raise ValueError("specify the scoped changes")
    if (not plan["audience"].strip() or any(not math.isfinite(p["seconds"]) or p["seconds"] <= 0 for p in specs)
            or not math.isclose(sum(p["seconds"] for p in specs), plan["duration_seconds"])):
        raise ValueError("check the audience and page timings")
    for n, spec in enumerate(specs, 1):
        if "new_slide" not in spec:
            check_claim(spec["claim"], evidence)
        if not spec["role"].strip():
            raise ValueError(f"page {n}: supply narrative role")
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        raise ValueError("choose a new revision directory")
    with tempfile.TemporaryDirectory(dir=out.parent) as workspace:
        work = Path(workspace)
        stage = work/"revision"
        stage.mkdir()
        deck.save(work/"before.pptx")
        permitted = {part_name(deck.part)} if structural else set()
        slides, records = [], []
        for n,(origin,spec) in enumerate(zip(order,specs), 1):
            if origin is None:
                slide, record = add_planned_slide(deck, spec, sources, evidence, n)
            else:
                slide = originals[origin-1]
                record = {**spec, "slide": n, "from_page": origin, "layout": slide.slide_layout.name,
                          "part": part_name(slide.part), "changes": [], "objects": []}
            slides.append(slide)
            records.append(record)
        # Several edits may address the same object. Verify its final state only.
        visual_checks = {}
        for action in plan["actions"]:
            n = action["page"]
            if type(n) != int or not 1 <= n <= len(slides):
                raise ValueError(f"invalid page {n}")
            slide = slides[n-1]
            had_notes = slide.has_notes_slide
            try:
                change, part, obj = apply_action(slide, action, sources, evidence)
            except (ValueError, KeyError, AttributeError, IndexError) as exc:
                raise ValueError(f"page {n}, {action['kind']}: {exc}") from exc
            permitted.add(part_name(part))
            if action["kind"] == "notes" and not had_notes:
                permitted.update([part_name(slide.part), part_name(deck.part)])
            records[n-1]["changes"].append(change)
            if obj:
                key = (n, action["shape_id"], action.get("row"), action.get("column"))
                visual_checks[key] = obj
        for (n, *_), obj in visual_checks.items():
            records[n-1]["objects"].append(obj)
        deck.save(work/"after.pptx")
        target = stage/"presentation.pptx"
        interim = work/"with-edits.pptx" if structural else target
        delta = overlay(source, work/"before.pptx", work/"after.pptx", interim, permitted)
        if structural:
            sequence(interim, target, part_name(deck.part), [p["part"] for p in records])
            delta = package_diff(source, target)
        actual = pages_in_order(Presentation(target))
        for page, slide in zip(records, actual, strict=True):
            if page["part"] != part_name(slide.part):
                raise ValueError("physical slide identity or order changed")
            frame = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
            page["notes"] = frame.text if frame is not None else ""
        manifest = {"case_id": plan["case_id"], "audience": plan["audience"], "mode": "edit",
                    "parent": {"path": str(source.resolve()), "sha256": digest(source)},
                    "plan_sha256": digest(plan_path), "deck_sha256": digest(target),
                    "sources": {k: {"path": v["path"], "sha256": v["sha256"]} for k,v in sources.items()},
                    "evidence": evidence, "pages": records, "uncertainty": plan["uncertainty"],
                    "parent_count": len(originals), "page_order": order,
                    "omitted_pages": [n for n in range(1,len(originals)+1) if n not in order],
                    "structure_reason": plan.get("structure_reason"), **delta}
        replay = {**plan, "parent": manifest["parent"], "sources": manifest["sources"]}
        write(stage/"replay.json", replay)
        manifest["replay_sha256"] = digest(stage/"replay.json")
        write(stage/"evidence.json", manifest)
        stage.rename(out)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command", choices=["inspect", "apply"])
    cli.add_argument("input", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    try:
        if args.command == "inspect":
            deck = Presentation(args.input)
            write(args.out, {"sha256": digest(args.input), "pages": [describe(s) for s in pages_in_order(deck)]})
        else:
            revise(args.input, args.out)
    except Exception as exc:
        sys.exit(f"{args.command}: {exc}")
