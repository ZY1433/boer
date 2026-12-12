"""Render the shared retry workflow and measure six page widths in one isolated version."""
import argparse
from itertools import combinations, pairwise
import json
from pathlib import Path
import random
import subprocess
import sys

import fitz


EXAMPLE = Path(__file__).resolve().parents[1]/"submission/examples/retry"


def measure_lines(xml):
    """Count interior crossings and positive collinear overlaps directly from SVG."""
    paths = {}
    for el in xml.xpath("//*[@id='layer.connections']/*/*[local-name()='polyline']"):
        pts = [tuple(map(float,point.split(","))) for point in el.get("points").split()]
        paths[el.getparent().get("id")] = pts
    crosses = shared = 0
    for first,second in combinations(paths.values(),2):
        for a,b in pairwise(first):
            for c,d in pairwise(second):
                # Intersect both projected intervals. Endpoints alone are not crossings.
                same_axis = (a[0] == b[0]) == (c[0] == d[0])
                if same_axis:
                    i = int(a[0] == b[0])
                    shared += (a[1-i] == c[1-i] and
                               max(min(a[i],b[i]),min(c[i],d[i])) < min(max(a[i],b[i]),max(c[i],d[i])))
                else:
                    u,v,s,t = (a,b,c,d) if a[1] == b[1] else (c,d,a,b)
                    crosses += min(u[0],v[0]) < s[0] < max(u[0],v[0]) and min(s[1],t[1]) < u[1] < max(s[1],t[1])
    return paths,crosses,shared


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill",type=Path,help="one submission directory containing scripts/")
    parser.add_argument("out",type=Path,help="new output directory")
    args = parser.parse_args()
    scripts = args.skill.resolve()/"scripts"
    sys.path.insert(0,str(scripts))
    from draw import render
    from model import analyze
    from sources import read_json, resolve_sources, write_json
    from stage_layout import place_stages
    from verify_topology import verify

    args.out.mkdir(parents=True)
    source = read_json(EXAMPLE/"recipe.json")
    refs = resolve_sources(source,EXAMPLE)
    expected = {edge["id"]:(edge["from"],edge["to"]) for edge in source["edges"]}
    summary = {}
    for mm in (90,130,160,180,210,240):
        job = {**source,"width_mm":mm}
        recipe = args.out/f"{mm}.json"
        write_json(recipe,job)
        out = args.out/str(mm)
        subprocess.run([sys.executable,"-B",str(scripts/"run.py"),str(EXAMPLE/"case.json"),
                        str(recipe),str(EXAMPLE),str(out),"--require-embedded-fonts"],check=True,timeout=120)
        with fitz.open(out/"exports/figure.pdf") as doc:
            page = doc[0]
            if abs(page.rect.width*25.4/72-mm) > .5:
                raise ValueError("unexpected printed width")
            height = round(page.rect.height*25.4/72,2)
            size = min(run["size"] for run in page.get_texttrace() if run["chars"] and run["type"] != 3)
        variants, crossings, overlaps = set(),[],[]
        for seed in range(8):
            order = random.Random(seed).sample(source["edges"],len(expected))
            spec = place_stages({**job,"edges":order})
            routes = analyze(spec,refs,EXAMPLE)[0]
            xml = render(spec,routes)
            report = verify(spec,xml,EXAMPLE)
            actual = {g.get("id"):(g.get("data-from"),g.get("data-to"))
                      for g in xml.xpath("//*[@id='layer.connections']/*[@data-from]")}
            paths,cross,shared = measure_lines(xml)
            if actual != expected or set(paths) != expected.keys() or report["checked_edges"] != len(expected):
                raise ValueError(f"changed connection at {mm} mm, seed {seed}")
            variants.add(json.dumps(paths,sort_keys=True))
            crossings.append(cross)
            overlaps.append(shared)
        summary[mm] = {"min_font_pt":round(size,3),"height_mm":height,"checked_edges":len(expected),
                       "path_variants":len(variants),"crossings":crossings,"overlaps":overlaps}
    write_json(args.out/"measurements.json",summary)


if __name__ == "__main__":
    main()
