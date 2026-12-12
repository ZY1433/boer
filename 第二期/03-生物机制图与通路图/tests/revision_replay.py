"""Replay one synthetic drawing and edit via the submitted and current CLIs."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

import fitz

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "submission"
# This tree identifies the scripts from attempt 155141 in both Git histories.
BASELINE = "999d7e1f332abc05f98e09e4f01de6db7a61ac95"


def run(scripts, folder, mode):
    editing = mode == "edit"
    plan = "relabel.json" if editing else "feedback.json"
    cmd = [sys.executable, "-B", str(scripts/"pathway.py"), mode, str(folder/"examples"/plan),
           "--input-root", str(folder if editing else folder/"examples"),
           "--out", str(folder/mode), "--dpi", "150"]
    if editing:
        cmd.extend(["--original", "draw/figure.svg"])
    proc = subprocess.run(cmd, capture_output=True, timeout=120)
    report = json.loads((folder/mode/"audit.json").read_bytes())
    if proc.returncode and not (editing and scripts.name == "baseline" and
                               "text needs a plain text element" in report.get("error", "")):
        raise RuntimeError(report)
    return report


def measure(scripts, folder):
    folder.mkdir()
    shutil.copytree(SKILL/"examples", folder/"examples")
    initial = run(scripts, folder, "draw")
    svg = ET.parse(folder/"draw/figure.svg")
    tracks = []
    for key in ("ea", "db"):
        edge = svg.find(f".//*[@id='edge-{key}']/{{*}}polyline")
        pts = [tuple(map(float, p.split(","))) for p in edge.get("points").split()]
        tracks.append([(min(x,u), max(x,u), y) for (x,y),(u,v) in zip(pts, pts[1:]) if y == v])
    overlap = sum(max(0, min(b,d)-max(a,c)) for a,b,y in tracks[0] for c,d,v in tracks[1] if y == v)
    texts = svg.findall(".//{*}text")
    edit = run(scripts, folder, "edit")
    result = {"draw_status":initial["status"], "shared_feedback_units":overlap,
              "text_ids":sum(bool(el.get("id")) for el in texts), "text_count":len(texts),
              "edit_status":edit["status"], "error":edit.get("error")}
    if "diagram" in initial:
        result["topology"] = initial["diagram"]["topology"]
    if edit["status"] != "failed":
        with fitz.open(folder/"edit/figure.pdf") as doc:
            result["changed_label_in_pdf"] = bool(doc[0].search_for("B (complex)"))
        result.update(edit["comparison"])
    return result


def replay(out):
    out.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory() as tmp:
        scripts = Path(tmp)/"baseline"
        scripts.mkdir()
        files = subprocess.check_output(["git", "ls-tree", "--full-tree", "--name-only", BASELINE], cwd=ROOT)
        for name in files.decode().splitlines():
            (scripts/name).write_bytes(subprocess.check_output(["git","show",f"{BASELINE}:{name}"], cwd=ROOT))
        before = measure(scripts, out/"before")
    after = measure(SKILL/"scripts", out/"after")
    result = json.dumps({"baseline_scripts":BASELINE, "before":before, "after":after}, indent=2)
    (out/"comparison.json").write_text(result+"\n", encoding="utf-8")
    print(result)
    if (after["draw_status"] != "rendered" or after["shared_feedback_units"]
            or set(after["topology"]["cycle_edges"]) != {"ab", "bc", "cd", "de", "ea", "db"}
            or after["text_ids"] != after["text_count"]
            or after["edit_status"] != "rendered" or not after["changed_label_in_pdf"]
            or not after["changed_pixels"] or after["outside_node_pixels"]):
        sys.exit("Inspect revised drawing and audit")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    replay(parser.parse_args().out.resolve())
