"""Make a page-by-page spoken script and test its pacing against the fixed time budget."""
import argparse
import math
from pathlib import Path
import re
import unicodedata

from pptx import Presentation

from sources import digest, read, write


def estimate(text, cpm, wpm):
    """A planning estimate. Short cues and the duration of a human talk can differ."""
    text = unicodedata.normalize("NFKC", text)
    zh = len(re.findall(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]", text))
    words = re.findall(r"[A-Za-z]+(?:[-'][A-Za-z]+)*|[0-9]+(?:[.,][0-9]+)*", text)
    # For other scripts with no matching token use a cue, never fail a valid build.
    return 60*(zh/cpm + len(words)/wpm) if zh or words else 60*max(1,len(text.split()))/wpm


def schedule(needs, total):
    minimum = [math.ceil(t) for t in needs]
    spare = int(total)-sum(minimum)
    if spare < 0 or int(total) != total:
        return None
    # Distribute remaining whole seconds proportionally without rounding away time.
    weights = [max(1, n) for n in minimum]
    raw = [spare*n/sum(weights) for n in weights]
    result = [n+int(r) for n, r in zip(minimum, raw)]
    order = sorted(range(len(raw)), key=lambda j: int(raw[j])-raw[j])
    for i in order[:int(total)-sum(result)]:
        result[i] += 1
    return result


def rehearsal(mapping, deck, measured=None, *, cpm=225, wpm=135, pause=1.5):
    if not all(math.isfinite(x) and x > 0 for x in (cpm, wpm)) or not math.isfinite(pause) or pause < 0:
        raise ValueError("choose positive reading rates and a nonnegative pause")
    pages = mapping["pages"]
    if measured is not None:
        if measured.get("deck_sha256") != mapping["deck_sha256"]:
            raise ValueError("measurements belong to another deck")
        if [p["slide"] for p in measured["pages"]] != list(range(1, len(pages)+1)):
            raise ValueError("measurements must contain every slide once in order")
    rows, needs = [], []
    for i, (page, slide) in enumerate(zip(pages, deck.slides, strict=True)):
        actual = slide.notes_slide.notes_text_frame.text
        if page["notes"] != actual:
            raise ValueError(f"slide {i+1}: reopened notes differ from evidence")
        notes = page["note_claims"]
        if any(n["text"].strip() not in actual for n in notes):
            raise ValueError(f"slide {i+1}: speaker text absent from notes")
        spoken = "\n".join(n["text"].strip() for n in notes if n["role"] != "backup")
        reserve = [n["text"].strip() for n in notes if n["role"] == "backup"]
        seconds = (measured["pages"][i]["speech_seconds"] if measured is not None else
                   estimate(spoken, cpm, wpm))
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0:
            raise ValueError(f"slide {i+1}: supply a positive duration for the spoken text")
        needs.append(seconds + pause)
        status = "over" if needs[-1] > page["seconds"] else (
            "short_cue" if needs[-1] < page["seconds"]*.55 else "within")
        rows.append({"slide": i+1, "claim": page["claim"], "spoken": spoken, "backup": reserve,
                     "seconds": page["seconds"], "speech_seconds": round(seconds, 3),
                     "headroom_seconds": round(page["seconds"]-needs[-1], 3), "status": status})
    total = sum(p["seconds"] for p in pages)
    allocation = schedule(needs, total)
    return {"case_id": mapping["case_id"], "deck_sha256": mapping["deck_sha256"],
            "source": "measured" if measured is not None else "estimate",
            "timing": ({"voice": measured.get("voice"), "rate": measured.get("rate")}
                       if measured is not None else {"characters_per_minute": cpm, "words_per_minute": wpm}),
            "pause_per_page": pause, "duration_seconds": total,
            "required_seconds": round(sum(needs), 3), "suggested_seconds": allocation,
            "over_budget_pages": [r["slide"] for r in rows if r["status"] == "over"], "pages": rows}


def revise(report, mapping, plan_path, target):
    if target.exists() or target.resolve().parent != plan_path.resolve().parent:
        raise ValueError("choose a new plan file next to the original to preserve relative paths")
    if digest(plan_path) != mapping["plan_sha256"]:
        raise ValueError("plan changed since the rehearsal; build it again")
    if report["suggested_seconds"] is None:
        raise ValueError("cannot redistribute within the fixed budget; shorten the script or check timing")
    plan = read(plan_path)
    for page, t in zip(plan["slides"], report["suggested_seconds"], strict=True):
        page["seconds"] = t
    plan["changes"].append(f"Reallocated slide time from {report['source']} speech durations, "
                           f"allowing {report['pause_per_page']} s per page.")
    write(target, plan)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--measurements", type=Path)
    parser.add_argument("--cpm", type=float, default=225)
    parser.add_argument("--wpm", type=float, default=135)
    parser.add_argument("--pause", type=float, default=1.5)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--write-plan", type=Path)
    args = parser.parse_args()
    if bool(args.plan) != bool(args.write_plan):
        parser.error("supply --plan and --write-plan together")
    if args.report.exists():
        parser.error("choose a new report path")
    mapping = read(args.folder/"evidence.json")
    deck_path = args.folder/"presentation.pptx"
    if digest(deck_path) != mapping["deck_sha256"]:
        parser.error("PPTX changed since build")
    report = rehearsal(mapping, Presentation(deck_path), read(args.measurements) if args.measurements else None,
                       cpm=args.cpm, wpm=args.wpm, pause=args.pause)
    write(args.report, report)
    print(report["source"], "over budget:", report["over_budget_pages"], "proposed:", report["suggested_seconds"])
    if args.plan:
        revise(report, mapping, args.plan, args.write_plan)
