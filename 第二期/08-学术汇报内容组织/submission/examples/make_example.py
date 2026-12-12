"""Create an explicitly synthetic, offline input and replayable plan in a new folder."""
import argparse
from pathlib import Path
import sys

import fitz
from pptx import Presentation

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import digest, write
from selection import select


def generate(folder, audience="reviewers"):
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError("use an empty example folder")
    paper = folder/"timing-note.pdf"
    with fitz.open() as doc:
        first = doc.new_page()
        first.insert_text((55, 80), "Synthetic timing note: fixture alignment")
        first.insert_text((55, 130), "Aim: assess how alignment changes timing error on the bench.")
        first.insert_text((55, 161), "Method: the same sensor was read before and after alignment.")
        second = doc.new_page()
        second.insert_text((55, 80), "Results: median error fell from 18 ms to 12 ms after alignment.")
        second.insert_text((55, 115), "Scope: only one sensor was tested at room temperature.")
        second.insert_text((55, 220), "Figure 1. Median timing error (ms)")
        for y, label, val in [(265, "Before", 18), (325, "After", 12)]:
            second.insert_text((56, y+14), label)
            second.draw_rect((112, y, 112+val*11, y+18), color=None, fill=(0.1, 0.37, 0.49))
            second.insert_text((124+val*11, y+14), f"{val} ms")
        doc.save(paper)
    template = folder/"lab-template.pptx"
    deck = Presentation()
    # A genuine, named layout and a sample slide exercise template replacement.
    layout = deck.slide_layouts[3]
    layout.name = "Lab paired evidence"
    deck.slides.add_slide(layout).shapes.title.text = "Template sample"
    deck.save(template)
    def claim(text, *refs):
        return {"text": text, "refs": list(refs)}

    def line(slot, *items):
        return {"slot": slot, "kind": "text", "lines": list(items), "pt": 22}

    def heading(text, *refs):
        return {**claim(text, *refs), "slot": 0, "pt": 31}

    evidence = {
        "question": (1, "Aim", "assess how alignment changes timing error on the bench."),
        "setup": (1, "Method", "the same sensor was read before and after alignment."),
        "result": (2, "Results", "median error fell from 18 ms to 12 ms after alignment."),
        "scope": (2, "Scope", "only one sensor was tested at room temperature."),
        "figure": (2, "Fig. 1", "Figure 1. Median timing error (ms)"),
    }
    plan = {"case_id": "synthetic-timing", "template": {"path": template.name, "sha256": digest(template)},
            "sources": {"paper": {"path": paper.name, "sha256": digest(paper)}},
            "changes": ["Initial build from synthetic note"], "uncertainty": ["Repeatability across sensors is unknown."],
            "evidence": {k: {"source": "paper", "at": v[0], "label": v[1], "quote": v[2]} for k, v in evidence.items()}}
    plan["evidence"]["figure"]["crop"] = [.075, .235, .68, .425]
    plan["slides"] = [
        {"layout": [0, 1], "seconds": 20, "title": heading("Can alignment reduce timing error?", "question"),
         "blocks": [line(1, claim("Compare the same sensor before and after alignment.", "setup"))],
         "notes": "Introduce the bench decision. Holding the sensor fixed makes this a within-sensor comparison."},
        {"layout": [0, 3], "seconds": 45, "title": heading("Median error fell from 18 ms to 12 ms", "result"),
         "blocks": [line(1, claim("Median timing error, in milliseconds (Fig. 1).", "figure")),
                    {"kind": "figure", "slot": 2, "evidence": "figure"}],
         "notes": "Read the two bars against the printed values. Median error describes timing on this bench; no variability estimate is given."},
        {"layout": [0, 3], "seconds": 25, "title": heading("The evidence covers one sensor", "scope"),
         "blocks": [line(1, claim("The trial covered room temperature only.", "scope")),
                    {"kind": "table", "slot": 2, "pt": 19, "rows": [
                        [claim("Condition", "setup"), claim("Median error", "result")],
                        [claim("Before", "setup"), claim("18 ms", "result")],
                        [claim("After", "setup"), claim("12 ms", "result")]]}],
         "notes": "The table recaps the same comparison. A second sensor or temperature would be a new experiment."}]
    opener, result, limits = plan.pop("slides")
    method = {"layout": [0, 1], "title": heading("The comparison holds the sensor fixed", "setup"),
              "blocks": [line(1, claim("Read the sensor before and after alignment.", "setup"))]}
    def card(key, claim_text, ref, concern, seconds, why):
        return {"id": key, "claim": claim_text, "refs": [ref], "concerns": [concern],
                "min_seconds": seconds, "why": why}
    first = card("question", opener["title"]["text"], "question", "core", 14, "Define the timing question.")
    design = card("setup", method["title"]["text"], "setup", "replication", 22, "Replicators need the paired design.")
    generality = card("scope", limits["title"]["text"], "scope", "validity", 24, "Reviewers need the generalisation boundary.")
    finding = card("result", result["title"]["text"], "result", "core", 28, "Show the measured comparison.")
    reviewers = audience == "reviewers"
    brief = {"case_id": plan["case_id"], "audience": audience, "lang": "en",
             "goal": "Judge support for wider use." if reviewers else "Plan a bench replication.",
             "slide_count": 3, "duration_seconds": 90, "reserve_seconds": 5, "must_show": ["result"],
             "focus": {"core": 3, "validity": 4 if reviewers else 1, "replication": 1 if reviewers else 4},
             "pace": {"words_per_min": 135, "han_chars_per_min": 230},
             "stages": [{"role": "question", "required": True, "options": [first]},
                        {"role": "design", "required": False, "options": [design]},
                        {"role": "result", "required": True, "options": [finding]},
                        {"role": "scope", "required": False, "options": [generality]}]}
    pages = {
        "question": (opener, "Suppose we align the fixture before the next reading. The question for this bench is whether timing error changes. Listen for what is held fixed in the comparison.", "question",
                     "Consider the comparison behind that question."),
        "setup": (method, "Point to the two readings in the procedure. Keep the device fixed while switching from before to after alignment. If a replication used different sensors for each reading, it would also change what is being compared.", "setup",
                  "Now read the paired measurements."),
        "result": (result, "Start with the before bar and read its printed value, 18 ms. Then follow the after bar to 12 ms. Both labels describe median timing error. On this bench the median moved down after alignment. The bars tell us the direction of that change. They do not tell us how much individual readings varied.", "result",
                   "Consider how far the evidence travels." if reviewers else "Use this paired comparison to plan the replication."),
        "scope": (limits, "The comparison used one sensor at room temperature. Both readings belong to that setting. If our decision concerns a different sensor or temperature, this table cannot resolve it. Repeating the comparison under the proposed conditions would answer a different question.", "scope",
                  "That boundary sets the next test.")}
    plan["slides"] = []
    for chosen in select(brief)["selected"]:
        key = chosen["id"]
        slide, spoken, ref, bridge = pages[key]
        slide.pop("notes", None)
        slide.pop("seconds", None)
        plan["slides"].append({**slide, "id": key, "spoken": claim(spoken, ref), "transition": bridge})
    plan["qa"] = [{"page_id": "result", "about": "result", "question": "Does this hold on other sensors?",
                   "answer": claim("Only one sensor was tested at room temperature.", "scope"),
                   "status": "unknown", "missing": "A cross-sensor comparison is missing."}]
    result_page = next(s for s in plan["slides"] if s["id"] == "result")
    result_page["strength"] = {"kind": "reported", **claim("The medians describe this bench only.", "result")}
    write(folder/"brief.json", brief)
    write(folder/"plan.json", plan)
    write(folder/"case.json", {"case_id": plan["case_id"],
          "output_contract": {"required_fields": ["main_result", "sources", "status", "uncertainty"]}})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--audience", choices=["reviewers", "engineers"], default="reviewers")
    args = cli.parse_args()
    generate(args.folder, args.audience)
