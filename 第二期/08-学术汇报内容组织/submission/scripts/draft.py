"""Bind a selected argument to real template slots. Leave scientific judgments to the author."""
import argparse
import json
from pathlib import Path

from selection import select
from sources import digest, open_template, read


def file_ref(path):
    return {"path": str(path.resolve()), "sha256": digest(path)}


def draft(case, brief, template, sources, *, fill=False, layout=None):
    if case["case_id"] != brief["case_id"]:
        raise ValueError("case_id differs from the brief")
    for key in ("slide_count", "duration_seconds"):
        if type(case.get(key)) is int and case[key] != brief[key]:
            raise ValueError(f"check {key} against the input case")
    route = select(brief)
    deck = open_template(template)
    layouts = {(i, j): item for i, master in enumerate(deck.slide_masters)
               for j, item in enumerate(master.slide_layouts)}
    by_part = {item.part: indices for indices, item in layouts.items()}
    if fill and (layout is not None or len(deck.slides) != route["slide_count"]):
        raise ValueError("fill uses the actual page count and layouts of the starting deck")
    source_refs = {key: file_ref(path) for key, path in sources.items()}
    default_source = next(iter(sources)) if len(sources) == 1 else ""
    cards = route["selected"] + route["omitted"]
    refs = dict.fromkeys(ref for card in cards for ref in card["refs"])
    plan = {"case_id": case["case_id"], "mode": "fill" if fill else "generate",
            "template": file_ref(template), "sources": source_refs,
            "evidence": {ref: {"source": default_source, "at": None, "label": "", "quote": ""} for ref in refs},
            "slides": [], "qa": [], "uncertainty": [], "changes": []}
    for i, card in enumerate(route["selected"]):
        if fill:
            page = deck.slides[i]
            indices = by_part[page.slide_layout.part]
            if "layout" in card and list(indices) != card["layout"]:
                raise ValueError(f"{card['id']}: chosen layout differs from the original")
        else:
            indices = tuple(card.get("layout", layout) or ())
            if indices not in layouts:
                raise ValueError(f"{card['id']}: choose a valid [master, layout] from inspect or use --layout M L")
            page = layouts[indices]
        slots = [p for p in page.placeholders if p.has_text_frame]
        titles = [p for p in slots if p.placeholder_format.type.name in ("TITLE", "CENTER_TITLE")]
        bodies = [p for p in slots if p.placeholder_format.type.name in ("BODY", "OBJECT", "SUBTITLE")]
        title = {"text": card["claim"], "refs": card["refs"]}
        if titles:
            title["slot"] = titles[0].placeholder_format.idx
        blocks = []
        if bodies:
            body = max(bodies, key=lambda p: (p.width or 0)*(p.height or 0))
            blocks.append({"kind": "text", "slot": body.placeholder_format.idx,
                           "lines": [{"text": "", "refs": card["refs"]}]})
        plan["slides"].append({"id": card["id"], "layout": list(indices), "title": title,
                               "blocks": blocks, "spoken": {"text": "", "refs": card["refs"]}, "transition": ""})
    return plan


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--case", type=Path, required=True)
    cli.add_argument("--brief", type=Path, required=True)
    cli.add_argument("--template", type=Path, required=True)
    cli.add_argument("--source", nargs=2, action="append", required=True, metavar=("ID", "FILE"))
    cli.add_argument("--layout", type=int, nargs=2, metavar=("MASTER", "LAYOUT"))
    cli.add_argument("--fill", action="store_true")
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    try:
        sources = {k: Path(v) for k, v in args.source}
        if len(sources) != len(args.source):
            raise ValueError("duplicate --source ID")
        plan = draft(read(args.case), read(args.brief), args.template, sources, fill=args.fill, layout=args.layout)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as target:
            json.dump(plan, target, ensure_ascii=False, indent=2)
        print("Draft only. Complete evidence, content, spoken text, transitions, Q&A and limitations.")
        for page in plan["slides"]:
            if "slot" not in page["title"] or not page["blocks"]:
                print(page["id"], "needs manual placement. Use inspect and choose an actual shape or a justified box.")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        cli.exit(1, f"draft: {exc}\n")
