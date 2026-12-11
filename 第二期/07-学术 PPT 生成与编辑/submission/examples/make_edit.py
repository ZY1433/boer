"""Create a synthetic starting deck with a transposed value inside styled text."""
import argparse
from pathlib import Path
import sys

from pptx import Presentation

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from deck import build
from make_example import generate
from sources import digest, read, write


def make_edit(folder):
    generate(folder)
    plan = read(folder/"plan.json")
    build(folder/"plan.json", folder/"generated")
    deck = Presentation(folder/"generated"/"presentation.pptx")
    shape = deck.slides[1].shapes.title
    p = shape.text_frame.paragraphs[0]
    p.clear()
    for value, bold, italic in [("Median error fell from 18 ms to ", False, False),
                               ("21", True, False), (" ms", False, True)]:
        run = p.add_run()
        run.text = value
        run.font.bold, run.font.italic = bold, italic
    start = folder/"starting.pptx"
    deck.save(start)
    spec = {key: plan[key] for key in ("case_id", "audience", "duration_seconds", "slide_count",
                                         "sources", "evidence", "uncertainty")}
    spec["parent"] = {"path": start.name, "sha256": digest(start)}
    spec["pages"] = [{"role": role, "seconds": slide["seconds"], "claim": slide["title"]}
                     for role, slide in zip(["question", "result", "scope"], plan["slides"])]
    spec["actions"] = [{"page": 2, "shape_id": shape.shape_id, "kind": "text",
                        "before": "21 ms", "after": {"text": "12 ms", "refs": ["result"]},
                        "reason": "Correct the transposed result against the original Results paragraph."}]
    write(folder/"edit.json", spec)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    make_edit(parser.parse_args().folder)
