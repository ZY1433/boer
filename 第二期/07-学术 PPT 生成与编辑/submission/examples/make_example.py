"""Create an explicitly synthetic, offline input and replayable plan in a new folder."""
import argparse
from pathlib import Path
import sys

import fitz
from pptx import Presentation

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import digest, write


def generate(folder):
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
            "audience": "lab engineers", "slide_count": 3, "duration_seconds": 90,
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
    for slide, role in zip(plan["slides"], ["question", "result", "scope"], strict=True):
        slide["role"] = role
    write(folder/"plan.json", plan)
    write(folder/"case.json", {"case_id": plan["case_id"],
          "output_contract": {"required_fields": ["main_result", "sources", "status", "uncertainty"]}})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    generate(cli.parse_args().folder)
