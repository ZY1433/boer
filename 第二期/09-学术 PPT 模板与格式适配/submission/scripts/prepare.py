"""Create an editable page plan from actual files and fixed case constraints."""
import argparse
import json
from pathlib import Path

from sources import index, read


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


def prepare(case_path, template_path, source_paths, start_path=None, fill=False):
    case = read(case_path)
    constraints = case.get("constraints", {})
    constraints = constraints if isinstance(constraints, dict) else {}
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
    for i, path in enumerate(source_paths or ([start_path] if start_path else []), 1):
        item = inventory(path)
        key = f"src{i}"
        sources[key] = file(item)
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
            ranked.append(((len(bindings), 0 in bindings, sample, area), ref, bindings, layout))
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
    return plan


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--case", type=Path, required=True)
    cli.add_argument("--template", type=Path, required=True)
    cli.add_argument("--start", type=Path)
    cli.add_argument("--source", type=Path, action="append", default=[])
    cli.add_argument("--fill", action="store_true")
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    draft = prepare(args.case, args.template, args.source, args.start, args.fill)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation protects an edited plan and original input files.
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(draft, stream, ensure_ascii=False, indent=2)
