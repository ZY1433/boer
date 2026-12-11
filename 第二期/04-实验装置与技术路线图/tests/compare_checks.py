"""Compare two scoped checks on identical synthetic SVGs. Example in README."""
import argparse
import copy
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

from lxml import etree as ET

BASE = Path(__file__).resolve().parents[1] / "submission"
sys.path.insert(0, str(BASE/"scripts"))
from verify_topology import verify
from sources import read_json


def variants(svg):
    yield "control", svg
    wrong = copy.deepcopy(svg)
    arrow = wrong.xpath("//*[@id='F1']/*[local-name()='polygon']")[0]
    xy = [tuple(map(float,s.split(","))) for s in arrow.get("points").split()]
    # Point the arrow towards the tank, keeping the head inside the same inter-unit gap.
    tip, left, right = xy
    arrow.set("points",f"{left[0]},{tip[1]} {tip[0]},{left[1]} {tip[0]},{right[1]}")
    yield "reversed_head",wrong
    missing = copy.deepcopy(svg)
    r1 = missing.xpath("//*[@id='R1']")[0]
    r1.getparent().remove(r1)
    yield "missing_return",missing
    bad_ref = copy.deepcopy(svg)
    bad_ref.xpath("//*[@id='F1']/*[local-name()='polyline']")[0].set("marker-end","url(#absent)")
    yield "missing_marker_definition",bad_ref
    wrong_source = copy.deepcopy(svg)
    wrong_source.xpath("//*[@id='F1']")[0].set("data-sources","F2")
    yield "wrong_source_row_in_svg",wrong_source


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("svg",type=Path)
    p.add_argument("fig_eye",type=Path,help="reviewed Xiasts v8 fig_eye.py from the pinned commit")
    p.add_argument("--recipe",type=Path,help="recipe used to generate this water-loop SVG")
    args = p.parse_args()
    module_spec = importlib.util.spec_from_file_location("xiasts_eye",args.fig_eye)
    eye = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(eye)
    sibling = args.svg.with_name("recipe.json")
    recipe = read_json(args.recipe or (sibling if sibling.is_file() else BASE/"examples/loop.json"))
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for name,svg in variants(ET.parse(str(args.svg))):
            path = Path(tmp)/(name+".svg")
            svg.write(str(path),encoding="utf-8")
            _,issues,warnings = eye._audit_svg_static(path,"workflow")
            try:
                verify(recipe,svg,BASE/"examples")
                ours = []
            except ValueError as exc:
                ours = [str(exc)]
            rows.append({"fixture":name,"Xiasts_static":issues,"Xiasts_warnings":warnings,"our_topology":ours})
    print(json.dumps(rows,indent=2,ensure_ascii=False))


if __name__ == "__main__":
    main()
