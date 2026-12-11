"""Replay identical public and synthetic work orders through the baseline and current CLI."""
import argparse
from copy import deepcopy
import json
from math import ceil, hypot
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

import fitz

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "d59ffa9"


def write(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def baseline_scripts(work):
    prefix = subprocess.check_output(["git", "rev-parse", "--show-prefix"], cwd=ROOT).decode().strip()
    tree = f"{BASELINE}:{prefix}submission/scripts"
    names = subprocess.check_output(["git", "ls-tree", "--full-tree", "--name-only", tree], cwd=ROOT).decode().splitlines()
    work.mkdir()
    for name in names:
        (work/name).write_bytes(subprocess.check_output(["git","show",f"{tree}/{name}"], cwd=ROOT))
    return work


def synthetic():
    model = json.loads((ROOT/"submission/examples/model.json").read_text(encoding="utf-8"))
    model.update(case_id="synthetic-parallel", title="Synthetic interaction layout",
                 uncertainty=[], sources=[{"id":"s","file":"notes.txt","locator":"synthetic work order, line 1"}])
    for obj in model["nodes"]:
        obj["evidence"] = ["s"]
    model["edges"] = [
        {"id":key, "from":"r", "to":end, "kind":kind, "label":label, "evidence":["s"]}
        for key,end,kind,label in [("e1","b","binding","Binding"),("e2","b","modification","Modification"),
                                   ("branch","s","activation","Activation")]]
    return model


def run_case(scripts, input_root, model, folder):
    folder.mkdir(parents=True)
    write(folder/"plan.json",model)
    assets = folder/"figure"
    subprocess.run([sys.executable,"-B",str(scripts/"pathway.py"),"draw",str(folder/"plan.json"),
                    "--input-root",str(input_root),"--out",str(assets),"--dpi","150"],check=True)
    audit = json.loads((assets/"audit.json").read_text(encoding="utf-8"))
    contract = {"type":"object","required":["case_id","status","svg","pdf","png","sources","limits"]}
    write(folder/"case.json",{"case_id":model["case_id"],"output_contract":contract})
    result = {"case_id":model["case_id"],"status":audit["status"],"sources":audit["sources"],
              "limits":model["uncertainty"]+audit["warnings"]}
    result.update({suffix:f"figure/figure.{suffix}" for suffix in ("svg","pdf","png")})
    write(folder/"draft.json",result)
    subprocess.run([sys.executable,"-B",str(scripts/"finish.py"),"--case",str(folder/"case.json"),
                    "--draft",str(folder/"draft.json"),"--audit",str(assets/"audit.json"),
                    "--output",str(folder/"result.json")],check=True)
    return assets, audit


def intersects_box(points, box):
    """Independently sample the rendered polyline in source coordinates (≤1 px apart)."""
    coords = [tuple(map(float,p.split(","))) for p in points.split()]
    for (x1,y1),(x2,y2) in zip(coords,coords[1:]):
        steps = max(1,ceil(hypot(x2-x1,y2-y1)))
        for i in range(steps+1):
            t = i/steps
            if (x1+t*(x2-x1),y1+t*(y2-y1)) in box:
                return True
    return False


def measure(scripts, inputs, out):
    model = synthetic()
    assets, audit = run_case(scripts, inputs, model, out/"parallel")
    svg = ET.parse(assets/"figure.svg")
    lines = [svg.find(f".//*[@id='edge-{key}']/{{*}}polyline").get("points") for key in ("e1","e2")]
    # The first text matches are the edge labels. Legend items use lower case.
    with fitz.open(str(assets/"figure.pdf")) as pdf:
        words = {w[4]:fitz.Rect(w[:4]) for w in pdf[0].get_text("words")}
        intersect = (words["Binding"] & words["Modification"]).get_area()
    branch = svg.find(".//*[@id='edge-branch']/{*}polyline").get("points")
    rect = svg.find(".//*[@id='node-b']/{*}rect")
    x,y,w,h = [float(rect.get(k)) for k in ("x","y","width","height")]
    metrics = {"identical_parallel_edge_paths":lines[0]==lines[1],
               "parallel_label_overlap_pt2":round(intersect,2),
               "branch_crosses_node_b":intersects_box(branch,fitz.Rect(x,y,x+w,y+h)),
               "branch_crossing_reported":any("crosses node b" in w for w in audit["warnings"])}
    unknown = deepcopy(model)
    unknown["case_id"] = "synthetic-unlocated"
    unknown["edges"] = [dict(model["edges"][0],kind="transport",label="Transfer")]
    _, audit = run_case(scripts, inputs, unknown, out/"unlocated")
    metrics["unlocated_transport_status"] = audit["status"]
    real = json.loads((ROOT/"tests/fixtures/phyb-fig8.json").read_text(encoding="utf-8"))
    assets, audit = run_case(scripts, inputs, real, out/"public")
    svg = ET.parse(assets/"figure.svg")
    with fitz.open(str(assets/"figure.pdf")) as pdf:
        [label] = pdf[0].search_for("Nuclear accumulation")
        label *= float(svg.getroot().get("width"))/pdf[0].rect.width
    points = svg.find(".//*[@id='edge-import']/{*}polyline").get("points")
    metrics.update(public_status=audit["status"],public_png_pixels=audit["export"]["png_pixels"],
                   public_arrow_crosses_printed_label=intersects_box(points,label),
                   public_pdf_page=audit["sources"]["light"]["page"],source_sha256=audit["sources"]["light"]["sha256"])
    return metrics


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pdf",required=True,type=Path,help="original PMC2185089 PDF")
    p.add_argument("--out",required=True,type=Path,help="new output directory")
    args = p.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    inputs = args.out/"input"
    inputs.mkdir()
    shutil.copyfile(args.pdf,inputs/"source.pdf")
    (inputs/"notes.txt").write_text("Synthetic work orders: R binds and modifies B and activates S. "
                                   "In a separate case R and B mark an observed transfer with locations unspecified.",
                                   encoding="utf-8")
    with TemporaryDirectory() as tmp:
        old = measure(baseline_scripts(Path(tmp)/"baseline"),inputs,args.out/"before")
    new = measure(ROOT/"submission/scripts",inputs,args.out/"after")
    write(args.out/"comparison.json", {"baseline":BASELINE,"before":old,"after":new})
    if (new["identical_parallel_edge_paths"] or new["parallel_label_overlap_pt2"] or new["branch_crossing_reported"]
            or new["branch_crosses_node_b"] or new["public_arrow_crosses_printed_label"]
            or new["unlocated_transport_status"]!="review_required" or new["public_status"]!="rendered"):
        sys.exit("Acceptance failed; inspect comparison.json and figures")
