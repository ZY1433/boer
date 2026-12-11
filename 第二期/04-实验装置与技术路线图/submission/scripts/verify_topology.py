"""Verify our generated SVG's drawn terminals against its recipe and optional original line table."""
import argparse
import math
import re
import sys
from itertools import pairwise
from pathlib import Path

from lxml import etree as ET
from model import table_check
from routing import SIDES, clear, node_ports
from sources import read_json
from stage_layout import place_stages

NS = {"s":"http://www.w3.org/2000/svg"}


def verify_references(xml):
    ids = xml.xpath("//@id")
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate SVG object ID")
    targets = set()
    for el in xml.getroot().iter():
        if not isinstance(el.tag,str):
            continue
        values = list(el.attrib.values())
        if ET.QName(el).localname == "style":
            values.append(el.text or "")
        for value in values:
            targets.update(re.findall(r"""url\(\s*['"]?#([^'"\s)]+)['"]?\s*\)""",value))
        for key,value in el.attrib.items():
            if ET.QName(key).localname == "href" and value.startswith("#"):
                targets.add(value[1:])
    missing = targets.difference(ids)
    if missing:
        raise ValueError(f"unresolved SVG reference: {sorted(missing)}")


def points(element):
    coords = list(map(float, element.get("points","").replace(","," ").split()))
    if len(coords) % 2 or not all(math.isfinite(v) for v in coords):
        raise ValueError("invalid SVG coordinates")
    return list(zip(coords[::2],coords[1::2]))


def near(a,b):
    return math.dist(a,b) < .01


def verify(spec, xml, root):
    spec = place_stages(spec)
    verify_references(xml)
    table = table_check(spec,root)
    units = {g.get("id"):g for g in xml.xpath("//s:g[@id='layer.units']/s:g",namespaces=NS)}
    if set(units) != {n["id"] for n in spec["nodes"]}:
        raise ValueError("rendered equipment IDs differ from recipe")
    boxes, ports = [], {}
    for n in spec["nodes"]:
        if units[n["id"]].get("data-sources") != " ".join(n["refs"]):
            raise ValueError(f"{n['id']}: rendered source refs differ from recipe")
        box = n["box"]
        boxes.append(box)
        ports.update(node_ports(n))
    groups = xml.xpath("//s:g[@id='layer.connections']/s:g",namespaces=NS)
    edges = {e["id"]:e for e in spec["edges"]}
    if sorted(e.get("id") for e in groups) != sorted(edges):
        raise ValueError("rendered connection IDs differ from recipe")
    for g in groups:
        name = g.get("id")
        edge = edges[name]
        if g.get("data-sources") != " ".join(edge["refs"]):
            raise ValueError(f"{name}: rendered source refs differ from recipe")
        for key in ("from","to","kind"):
            if g.get("data-"+key) != edge[key]:
                raise ValueError(f"{name}: rendered {key} differs")
        lines = g.findall("s:polyline",NS)
        if len(lines) != 1:
            raise ValueError(f"{name}: expected one connection centerline")
        coords = points(lines[0])
        start,end = ports[edge["from"]],ports[edge["to"]]
        if len(coords)<2 or not near(coords[0],start.surface) or not near(coords[-1],end.surface):
            raise ValueError(f"{name}: rendered endpoints differ from source ports")
        for port,neighbor in ((start,coords[1]),(end,coords[-2])):
            dx,dy = SIDES[port.side]
            vx,vy = neighbor[0]-port.envelope[0],neighbor[1]-port.envelope[1]
            if vx*dx + vy*dy <= 0 or abs(vx*dy-vy*dx) > .01:
                raise ValueError(f"{name}: route approaches {port.node} from the wrong side")
        outer = [start.envelope,*coords[1:-1],end.envelope]
        if any(not clear(a,b,boxes) for a,b in pairwise(outer)):
            raise ValueError(f"{name}: route enters equipment or is diagonal")
        arrows = g.findall("s:polygon",NS)
        if edge["kind"] == "assembly" and not arrows:
            continue
        if edge["kind"] == "assembly" or len(arrows) != 1:
            raise ValueError(f"{name}: wrong arrow count")
        triangle = points(arrows[0])
        if len(triangle)!=3 or not near(triangle[0],coords[-1]):
            raise ValueError(f"{name}: arrow tip is not at destination")
        dx,dy = (b-a for a,b in zip(coords[-2],coords[-1]))
        tip,left,right = triangle
        if any((tip[0]-p[0])*dx+(tip[1]-p[1])*dy <= 0 for p in (left,right)):
            raise ValueError(f"{name}: reversed arrowhead")
    return {"checked_edges":len(edges),"source_table":table}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("recipe","svg","input"):
        p.add_argument(key,type=Path)
    args = p.parse_args()
    try:
        xml = ET.parse(str(args.svg), ET.XMLParser(resolve_entities=False,no_network=True))
        print(verify(read_json(args.recipe),xml,args.input))
    except (ValueError, KeyError, OSError, ET.XMLSyntaxError) as exc:
        sys.exit(f"topology: {exc}")
