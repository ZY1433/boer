"""Create an editable page plan from actual files and fixed case constraints."""
import argparse
import json
from math import floor
from pathlib import Path
import unicodedata

import fitz

from sources import case_constraints, digest, index, read
from migration import seed_transfer
from story import role_key, seed_paper


TITLES = {"TITLE", "CENTER_TITLE", "VERTICAL_TITLE"}
TEXT = {"BODY", "VERTICAL_BODY", "OBJECT", "SUBTITLE"}
VISUAL = {"chart": "CHART", "table": "TABLE", "picture": "PICTURE", "group": "OBJECT"}


def propose_slots(layout, needs):
    slots = [s for s in layout["slots"] if all(v is not None for v in s["box_inches"])
             and min(s["box_inches"][2:]) > 0]
    bindings = {}
    area = 0
    # Place specialized visuals first so ordinary text cannot consume their only slot.
    for pos in sorted(range(len(needs)), key=lambda i: needs[i] == "text"):
        kind = needs[pos]
        types = TITLES if kind == "title" else TEXT if kind == "text" else {"OBJECT", VISUAL[kind]}
        choices = [s for s in slots if s["type"] in types]
        if not choices:
            continue
        best = max(choices, key=lambda s: (s["type"] == VISUAL.get(kind),
                                          s["box_inches"][2] * s["box_inches"][3]))
        bindings[pos] = best["idx"]
        area += best["box_inches"][2] * best["box_inches"][3]
        slots.remove(best)
    return bindings, area


def visual_options(plan, target, units, captions):
    # Only propose co-located captions. Panel relevance and the crop need inspection.
    if not captions:
        return []
    choices = []
    for layout in target["layouts"]:
        bindings, area = propose_slots(layout, ["title", "text", "picture"])
        if len(bindings) == 3:
            ref = [layout["master"], layout["layout"]]
            sample = any(p["layout_indices"] == ref for p in target["existing_slides"])
            choices.append(((sample, area), ref, bindings))
    if not choices:
        return []
    _, layout_ref, slots = max(choices, key=lambda choice: choice[0])
    suggestions = []
    for i, page in enumerate(plan["slides"], 1):
        refs = [key for block in page["blocks"] for claim in block.get("lines", [])
                for key in claim.get("refs", [])]
        direct = [k for k in captions if k in refs]
        if not refs or (not direct and role_key(page["role"]) != "result"):
            continue
        result = plan["evidence"][(direct or refs)[0]]
        if units[result["source"]]["unit"] != "PDF page":
            continue
        for key in direct or captions:
            caption = plan["evidence"][key]
            if result["source"] == caption["source"] and result["at"] == caption["at"]:
                suggestions.append({"slide": i, "caption_ref": key, "layout": layout_ref,
                                    "title_slot": slots[0], "body_slot": slots[1], "figure_slot": slots[2]})
    return suggestions


def page_content(original, number, review):
    title = {"text": "", "refs": []}
    blocks, needs = [], ["title"]
    for shape in original.get("shapes", []):
        origin = [number, shape["id"]]
        text = shape["text"]
        if shape["id"] == original.get("title_id") and not shape["native_kind"] and text and text.strip():
            title.update(text=text or "", origin=origin, change_reason="")
        elif shape["native_kind"]:
            blocks.append({"kind": "native", "origin": origin, "refs": []})
            needs.append(shape["native_kind"])
        elif text and text.strip():
            blocks.append({"kind": "text", "origin": origin, "change_reason": "",
                           "lines": [{"text": text, "refs": []}]})
            needs.append("text")
        elif not (shape["placeholder"] and text is not None):
            review.append({"origin": origin, "name": shape["name"], "action": "review transfer or explain omission"})
    if "text" not in needs:
        blocks.append({"kind": "text", "lines": [{"text": "", "refs": []}]})
        needs.append("text")
    return title, blocks, needs


def fit_transfer_titles(plan, target):
    """Use a common title scale for slides sharing a master/style. PDF measurements remain decisive."""
    slots = {(layout["master"],layout["layout"],s["idx"]):s for layout in target["layouts"] for s in layout["slots"]}
    lower = max(28,plan.get("min_font_pt",0))
    sizes, groups = {}, {}
    font = fitz.Font("helv")
    for page in plan["slides"]:
        title = page["title"]
        slot = slots.get((*page["layout"],title.get("slot")))
        if not slot or not slot["first_level_pt"] or not title["text"] or "pt" in title:
            continue
        group = (page["layout"][0],slot["type"],slot["first_level_pt"])
        groups.setdefault(group,[]).append(page)
        width,height = [72*v for v in slot["box_inches"][2:]]
        em = max(sum(1 if unicodedata.east_asian_width(c) in {"F","W"} else font.glyph_advance(ord(c))
                     for c in line) for line in title["text"].splitlines())
        base = slot["first_level_pt"]
        if base <= lower or not em:
            continue
        fit = (width-16)/em
        if (fit<base or "\n" in title["text"]) and 2*base*1.22 > height:
            two_lines = (height-4)/2.44
            limit = two_lines if "\n" in title["text"] else max(fit,two_lines)
            sizes[group] = min(sizes.get(group,base),max(lower,2*floor(limit/2)))
    for group, size in sizes.items():
        for page in groups[group]:
            page["title"]["pt"] = size
            for block in page["blocks"]:
                if block["kind"] != "text" or "pt" in block:
                    continue
                slot = slots.get((*page["layout"],block.get("slot")))
                if slot and (slot["first_level_pt"] or 0) > size-4:
                    block["pt"] = max(plan.get("min_font_pt",0),size-4)
        plan["changes"].append(f"Master {group[0]}: fit {len(groups[group])} {group[1]} slots at "
                               f"{size} pt (template {group[2]} pt). Confirm the actual PDF text extents.")


def prepare(case_path, template_path, source_paths, start_path=None, fill=False, task_path=None, focus=""):
    case = read(case_path)
    constraints = case_constraints(case)
    cache = {}

    def inventory(path):
        absolute = Path(path).resolve()
        if absolute not in cache:
            cache[absolute] = index(absolute)
        return cache[absolute]

    def file(item):
        return {key: item[key] for key in ("path", "sha256")}

    target = inventory(template_path)
    original = inventory(start_path)["existing_slides"] if start_path else []
    target_pages = target["existing_slides"]
    count = constraints.get("slide_count")
    fixed_count = type(count) is int and count > 0
    duration = constraints.get("duration_seconds")
    audience = constraints.get("audience")
    n = count if fixed_count else len(target_pages) if fill else len(original) or 1
    if fill and (not target_pages or n != len(target_pages)):
        raise ValueError("fill needs the existing target slide count; use generate to change it")
    if constraints.get("requires_starting_deck") is True and start_path is None:
        raise ValueError("case requires --start with the actual starting deck")
    issues, candidates, sources, units = [], [], {}, {}
    materials = []
    for i, path in enumerate(source_paths or ([start_path] if start_path else []), 1):
        item = inventory(path)
        key = f"src{i}"
        sources[key] = file(item)
        materials.append((key, item))
        units[key] = {"unit": item["unit"], "count": len(item["units"])}
    plan = {"case_id": case["case_id"], "mode": "fill" if fill else "generate",
            "audience": audience if isinstance(audience, str) else "",
            "slide_count": n if fixed_count or fill or original else None,
            "duration_seconds": duration if type(duration) in (int, float) and duration > 0 else None,
            "template": file(target), "sources": sources, "evidence": {}, "slides": [],
            "changes": [], "uncertainty": []}
    if start_path:
        plan["starting_deck"] = file(inventory(start_path))
    if isinstance(constraints.get("page_numbers"), bool):
        plan["page_numbers"] = constraints["page_numbers"]
    if type(constraints.get("min_font_pt")) in (int,float):
        plan["min_font_pt"] = constraints["min_font_pt"]
    for i in range(n):
        source_page = original[i] if i < len(original) else {}
        title, blocks, needs = page_content(source_page, i+1, issues)
        ranked = []
        for layout in target["layouts"]:
            ref = [layout["master"], layout["layout"]]
            if fill and ref != target_pages[i]["layout_indices"]:
                continue
            bindings, area = propose_slots(layout, needs)
            sample = any(page["layout_indices"] == ref for page in target_pages)
            # A single long body on a sample two-column layout wastes the second column.
            prefer_space = needs == ["title","text"] and len(blocks[0]["lines"][0]["text"]) >= 90
            body = next((s["box_inches"] for s in layout["slots"] if s["idx"] == bindings.get(1)), None)
            space = body[2]*body[3] if body and prefer_space else 0
            ranked.append(((len(bindings), 0 in bindings, space, sample, area),
                           ref, bindings, layout))
        ranked.sort(key=lambda x: x[0], reverse=True)
        _, ref, bindings, layout = ranked[0]
        for j, block in enumerate([title, *blocks]):
            if j in bindings:
                block["slot"] = bindings[j]
            else:
                issues.append({"slide": i+1, "object": j, "action": "select a layout or specify box and placement_reason"})
        footer = constraints.get("footer")
        if isinstance(footer, str) and footer.strip():
            slots = [s["idx"] for s in layout["slots"] if s["type"] == "FOOTER"]
            label = {"kind": "template_text", "text": footer}
            if len(slots) == 1:
                label["slot"] = slots[0]
            else:
                issues.append({"slide": i+1, "action": "choose a footer location"})
            blocks.append(label)
        page = {"layout": ref, "seconds": None, "title": title, "blocks": blocks, "notes": ""}
        if source_page.get("notes", "").strip():
            page["keep_notes_from"] = [i+1]
        plan["slides"].append(page)
        candidates.append([{"layout": choice, "name": l["name"], "mapped": len(mapping), "needed": len(needs)}
                           for _, choice, mapping, l in ranked[:3]])
    for i in range(n, len(original)):
        issues.append({"source_slide": i+1, "objects": [s["id"] for s in original[i]["shapes"]],
                       "action": "redistribute or account for these objects and notes in the fixed page count"})
    plan["draft_review"] = {"source_units": units, "layout_choices": candidates, "unresolved": issues}
    brief = Path(task_path) if task_path else Path(case_path).with_name("task.md")
    query = ""
    if task_path or brief.is_file():
        query = brief.read_text(encoding="utf-8-sig")
        plan["draft_review"]["task"] = {"path":str(brief.resolve()), "sha256":digest(brief)}
    if focus.strip():
        query = plan["draft_review"]["focus"] = focus.strip()
    if start_path:
        options = seed_transfer(plan, original, materials, constraints.get("slide_roles"), query)
        fit_transfer_titles(plan, target)
    else:
        options = seed_paper(plan, materials, constraints.get("slide_roles"), query)
    plan["draft_review"]["source_candidates"] = options
    if not fill:
        plan["draft_review"]["visual_options"] = visual_options(plan, target, units, options.get("visual", []))
    return plan


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--case", type=Path, required=True)
    cli.add_argument("--template", type=Path, required=True)
    cli.add_argument("--start", type=Path)
    cli.add_argument("--source", type=Path, action="append", default=[])
    cli.add_argument("--fill", action="store_true")
    cli.add_argument("--task", type=Path, help="task brief, defaults to task.md beside the case")
    cli.add_argument("--focus", default="", help="narrow ranking to a specific figure, table or research question")
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    draft = prepare(args.case, args.template, args.source, args.start, args.fill, args.task, args.focus)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation protects an edited plan and original input files.
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(draft, stream, ensure_ascii=False, indent=2)
