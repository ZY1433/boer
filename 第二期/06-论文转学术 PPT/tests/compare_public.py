"""Compare the documented build entry points on one correct and one corrupted unit."""
import argparse
from pathlib import Path
import subprocess
import sys

from pptx import Presentation

SKILL = Path(__file__).resolve().parents[1]/"submission"
sys.path[:0] = [str(SKILL/"scripts"), str(SKILL/"examples")]
from make_example import generate
from sources import digest, read, write


def compare(peer, work):
    src = work/"inputs"
    generate(src)
    plan = read(src/"plan.json")
    slide = plan["slides"][1]
    slide["layout"] = [0, 1]
    slide["blocks"] = [{"kind": "text", "slot": 1, "lines": [
        {"text": "The bench used the same sensor.", "refs": ["setup"]}]}]
    plan.update(slides=[slide], slide_count=1, duration_seconds=slide["seconds"])
    report = {"peer_script_sha256": digest(peer), "runs": []}
    for unit in ("ms", "s"):
        title = "Median error fell from 18 ms to 12 " + unit
        slide["title"]["text"] = title
        own_plan = src/f"own-{unit}.json"
        write(own_plan, plan)
        peer_plan = src/f"peer-{unit}.json"
        write(peer_plan, {"required_slides": 1, "audience": plan["audience"],
              "duration_seconds": slide["seconds"], "slides": [{"title": title,
              "role": "result", "layout_index": 1, "seconds": slide["seconds"],
              "body": [slide["blocks"][0]["lines"][0]["text"]], "notes": slide["notes"],
              "evidence": ["timing-note.pdf, p.2: "+plan["evidence"]["result"]["quote"],
                           "timing-note.pdf, p.1: "+plan["evidence"]["setup"]["quote"]]}]})
        own_folder = work/f"own-{unit}"
        peer_deck = work/f"peer-{unit}.pptx"
        jobs = [
            ("own", [SKILL/"scripts"/"deck.py", "build", own_plan, "--out", own_folder], own_folder/"presentation.pptx"),
            ("peer", [peer, "build", peer_plan, peer_deck, "--template", src/"lab-template.pptx"], peer_deck),
        ]
        for name, args, artifact in jobs:
            run = subprocess.run([sys.executable, "-B", *args], capture_output=True, text=True)
            observed = None
            if artifact.exists():
                observed = Presentation(artifact).slides[0].shapes.title.text
            report["runs"].append({"builder": name, "unit": unit, "exit": run.returncode,
                                   "title_read_back": observed, "stderr": run.stderr.strip()})
    write(work/"comparison.json", report)
    print(report)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("peer", type=Path, help="slides.py at commit 490bae863a61c100e5e807039b729eae59f7f263")
    cli.add_argument("work", type=Path)
    args = cli.parse_args()
    compare(args.peer.resolve(), args.work.resolve())
