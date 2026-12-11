"""Compare emitted SVG connection points on a synthetic two-outlet filter."""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

from lxml import etree as ET

BASE = Path(__file__).resolve().parents[1]/"submission"
sys.path.insert(0,str(BASE/"scripts"))
from draw import render
from model import analyze
from sources import read_json, resolve_sources
from verify_topology import points


def public_figure(script, spec):
    loader = importlib.util.spec_from_file_location("reference_graphics04",script)
    peer = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(peer)
    parts = [
        {**n,"name":n["lines"][0],"qty":1,"group":None,"source":{"locator":"method.txt"},
         "ports":list(n["ports"]),"port_positions":n["ports"]}
        for n in spec["nodes"]
    ]
    connections = [
        {**e,"from_id":e["from"].split(".")[0],"to_id":e["to"].split(".")[0],
         "interface":f"{e['from']} → {e['to']}", "medium":"material","drawable":True,
         "source":{"locator":e["refs"][0]}}
        for e in spec["edges"]
    ]
    sketch = peer.Sketch()
    height = peer.panel_device(sketch,{"parts":parts,"conns":connections},0,1440)
    return ET.fromstring(peer.dump_svg(sketch,1440,height,spec["title"]).encode("utf-8"))


def measure(root, node, line_xpath):
    box = root.xpath("//*[@id=$name]",name=node)[0]
    if "data-box" in box.attrib:
        _,y,_,h = map(float,box.get("data-box").split())
    else:
        y,h = float(box.get("y")),float(box.get("height"))
    result = {}
    for outlet in ("R1","F3"):
        path = root.xpath(line_xpath,name=outlet)[0]
        start = points(path)[0]
        result[outlet] = {"xy":start,"fraction_from_top":(start[1]-y)/h}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("svg_export",type=Path,help="local copy of Richard-He graphics-04/scripts/svg_export.py at 4d3a7be")
    args = parser.parse_args()
    inputs = BASE/"examples"
    spec = read_json(inputs/"loop.json")
    spec["nodes"][2]["ports"].update(reject=["E","out",0.25],filtrate=["E","out",0.75])
    routes,_,_ = analyze(spec,resolve_sources(spec,inputs),inputs)
    ours = render(spec,routes)
    theirs = public_figure(args.svg_export,spec)
    print(json.dumps({
        "requested":{"R1":0.25,"F3":0.75},
        "public_renderer":measure(theirs,"filter","//*[@id=$name]"),
        "local_renderer":measure(ours,"filter","//*[@id=$name]/*[local-name()='polyline']")
    },indent=2))
