"""Compare two isolated Skill directories with shared synthetic inputs and real exports."""
import argparse
import copy
import json
from pathlib import Path
import subprocess
import sys

import fitz
from lxml import etree as ET

from compare_checks import variants

CURRENT = Path(__file__).resolve().parents[1] / "submission"
EXAMPLES = CURRENT / "examples"
NS = {"s":"http://www.w3.org/2000/svg"}


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    return path


def read(path):
    return json.loads(path.read_bytes())


def execute(skill, script, *args, allow_failure=False):
    cmd = [sys.executable, "-B", str(skill/"scripts"/script), *map(str,args)]
    result = subprocess.run(cmd, capture_output=True, encoding="utf8", errors="replace", timeout=120)
    if result.returncode and (not allow_failure or "Traceback" in result.stderr):
        raise RuntimeError(f"{script} failed: {result.stderr}")
    return result


def workflow(folder, count):
    folder.mkdir()
    labels = ["Select input", "Check metadata", "Mask border", "Correct offset", "Apply flat field",
              "Measure signal", "Validate fit", "Save calibration", "Archive data", "Release report"]
    names = [f"Phase {i+1}" for i in range(count)]
    method = [f"{name}: {label}" for name,label in zip(names,labels)]
    (folder/"plan.txt").write_text("\n".join(method), encoding="utf8")
    case = {**read(EXAMPLES/"stages/case.json"), "case_id":f"synthetic-{count}"}
    write(folder/"case.json", case)
    nodes, edges, refs = [], [], {}
    for i,name in enumerate(names):
        key = f"n{i}"
        refs[key] = {"file":"plan.txt","lines":[i+1,i+1]}
        nodes.append({"id":key, "shape":"step","lines":[name,labels[i]], "refs":[key],
                      "ports":{"input":["W","in"],"output":["E","out"]}})
        if i:
            edges.append({"id":f"e{i}", "kind":"sequence","from":f"n{i-1}.output",
                          "to":key+".input","refs":[f"n{i-1}",key]})
    write(folder/"recipe.json", {"case_id":case["case_id"], "title":"Calibration workflow",
          "width_mm":180, "font":"Helvetica","layout":"stages","sources":refs,"nodes":nodes,"edges":edges})


def measure_route(skill, folder, out):
    execute(skill, "run.py",folder/"case.json",folder/"recipe.json",folder,out)
    with fitz.open(out/"exports/figure.pdf") as doc:
        page = doc[0]
        spans = [s for b in page.get_text("dict")["blocks"] for line in b.get("lines",[]) for s in line["spans"]]
        body = [s for s in spans if s["text"].startswith("Phase")]
        recipe = read(folder/"recipe.json")
        if len(body) != len(recipe["nodes"]):
            raise ValueError("phase labels missing in the PDF")
        if abs(page.rect.width*25.4/72-180) > .5:
            raise ValueError("wrong print width")
        page.get_pixmap(dpi=112).save(out/"preview.png")
    saved = read(out/"recipe.json")
    if saved["edges"] != recipe["edges"]:
        raise ValueError("dependency list changed")
    report = read(out/"topology-check.json")
    if report["checked_edges"] != len(recipe["edges"]):
        raise ValueError("missing dependency check")
    return {"body_pt":round(min(s["size"] for s in body),2),
            "smallest_pt":round(min(s["size"] for s in spans),2),
            "rows":len({n["box"][1] for n in saved["nodes"]}),"edges":report["checked_edges"],
            "backend":read(out/"exports/export-check.json")["backend"]}


def mutations(original):
    yield from variants(original)
    for name, selector, field, value in (
        ("no_visible_return","//*[@id='R1']/s:path","remove",None),
        ("hidden_feed","//*[@id='F1']","display","none"),
        ("wrong_name","//*[@id='pump.text.1']","text","Feed tank"),
        ("displaced_tank","//*[@id='tank']","transform","translate(0 15)"),
        ("wrong_color","//*[@id='F1']/s:polyline","stroke","#ff0000"),
        ("wrong_legend","//*[@id='layer.legend']/s:text[1]","text","Gas"),
    ):
        variant = copy.deepcopy(original)
        target, = variant.xpath(selector,namespaces=NS)
        if field == "remove":
            target.getparent().remove(target)
        elif field == "text":
            target.text = value
        else:
            target.set(field,value)
        yield name, variant


def exercise(skill, shared, out):
    out.mkdir()
    report = {"routes":{}, "svg":{}}
    for size in (3,5,8,10):
        report["routes"][size] = measure_route(skill,shared/str(size),out/str(size))
    for path in sorted(shared.glob("*.svg")):
        result = execute(skill,"verify_topology.py",EXAMPLES/"loop.json",path,EXAMPLES,allow_failure=True)
        report["svg"][path.stem] = result.stderr.strip() or "accepted"
    if report["svg"]["control"] != "accepted":
        raise ValueError("unexpected rejection of the unmodified control")
    report["caught"] = sum(value != "accepted" for value in report["svg"].values())
    execute(skill,"run.py",EXAMPLES/"case.json",shared/"rename.json",shared,out/"rename")
    revised = ET.parse(str(out/"rename/figure.svg"))
    title = revised.xpath("string(//*[@id='pump']/s:title)",namespaces=NS)
    label = revised.xpath("string(//*[@id='pump.text.1'])")
    report["rename_synced"] = label == "Feed pump" and label in title and "Loop pump" not in title
    bad = execute(skill,"run.py",EXAMPLES/"case.json",shared/"lost.json",shared,out/"lost",allow_failure=True)
    report["loss_blocked"] = "R1" in bad.stderr and bad.returncode != 0
    for name in ("valid","wrong"):
        result = execute(skill,"check_result.py",shared/"typed.json",shared/(name+".json"),
                         "control.svg", allow_failure=True)
        report[name+"_types_accepted"] = result.returncode == 0
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline",type=Path,help="previous submission directory with scripts/")
    parser.add_argument("out",type=Path,help="new directory for reports, input files and rendered previews")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    baseline = args.baseline.resolve()
    shared = out/"shared"
    shared.mkdir()
    for size in (3,5,8,10):
        workflow(shared/str(size),size)
    execute(baseline,"run.py",EXAMPLES/"case.json",EXAMPLES/"loop.json",EXAMPLES,out/"original")
    original = ET.parse(str(out/"original/figure.svg"))
    for name,variant in mutations(original):
        variant.write(str(shared/(name+".svg")),encoding="utf8")
    (shared/"request.txt").write_text("Rename Loop pump to Feed pump. Adjust the return route.",encoding="utf8")
    edit = {"case_id":"demo-water-loop","original":"control.svg",
            "sources":{"req":{"file":"request.txt","lines":[1,1]}}}
    write(shared/"rename.json",{**edit,"changes":[{"id":"pump.text.1","field":"#text","before":"Loop pump",
          "after":"Feed pump","refs":["req"]}]})
    selector = "//*[@id='R1']/s:path"
    old = original.xpath(selector,namespaces=NS)[0].get("d")
    write(shared/"lost.json",{**edit,"changes":[{"xpath":selector,"field":"d","before":old,
          "after":"M 0,0","refs":["req"]}]})
    write(shared/"typed.json",{"case_id":"typed","output_contract":{"fields":[
        {"name":"exports","type":"array"},{"name":"sources","type":"array"}]}})
    write(shared/"valid.json",{"case_id":"typed","exports":["control.svg"],"sources":["request.txt"]})
    write(shared/"wrong.json",{"case_id":"typed","exports":"control.svg","sources":None})
    results = {"before":exercise(baseline,shared,out/"before"),"after":exercise(CURRENT,shared,out/"after")}
    write(out/"comparison.json",results)
    print(json.dumps(results,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
