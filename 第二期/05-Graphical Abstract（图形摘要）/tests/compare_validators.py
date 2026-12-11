"""Replay identical editable SVGs through jiang's pinned checkers and the local export/audit tools."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import fitz
from lxml import etree as ET

REFERENCE = {
    "validate_ir.py": "8455247a004741abfdea94aa98766c048ccd386a0dc43a7f864c2e1df32cfc05",
    "validate_svg.py": "716ef1e2bc130f87eb46bfa4a11de7f27e89a07b9a77a120de05e27a21288177",
    "synthetic_minimal.json": "020e0182771a5a690702cb7441c58d94014437068e7d5825d71a7057f72d6325",
    "synthetic_minimal.svg": "4bd0a06bbcc2a0dc1f431de48f57ba60f0aed963cccba3e67a5ba2bc3924d346",
}
S = "{http://www.w3.org/2000/svg}"


def run(script, *args):
    proc = subprocess.run([sys.executable, "-B", str(script), *map(str,args)], capture_output=True,
                          env={**os.environ, "PYTHONUTF8":"1"}, encoding="utf-8", errors="replace", timeout=90)
    return dict(code=proc.returncode, message=(proc.stdout+proc.stderr).strip())


def make_case(src, dest, variant, ir):
    doc = ET.parse(str(src))
    def group(name):
        return doc.xpath("//*[@id=$id]", id=name)[0]
    # Make a clean shared control. Move the overflowing legend and align the
    # printed upper tick with the author's declared 0–120 user-unit mark range.
    if variant != "original":
        legend = group("layer-legend")
        for el in legend:
            el.set("x", str(int(el.get("x"))-24))
        group("visual-V_RESULT").find(S+"line").set("x2","240")
        group("visual-V_RESULT").findall(S+"text")[1].set("x","240")
    rect = group("visual-V_RESULT").find(S+"rect")
    if variant == "duplicate-id":
        rect.set("id", "syn-desc")
    elif variant == "missing-arrowhead":
        group("arrowhead").set("id","unused-marker")
    elif variant == "missing-result":
        group("visual-V_RESULT").getparent().remove(group("visual-V_RESULT"))
    elif variant == "incorrect-number":
        group("visual-V_RESULT").findall(S+"text")[1].text = "9 synthetic-unit"
    elif variant == "incorrect-bar-length":
        rect.set("width","60")
    elif variant == "bar-off-origin":
        rect.set("x","90")
    elif variant == "restyle":
        rect.set("fill","#2455a5")
        group("layer-legend").find(S+"rect").set("fill","#2455a5")
    elif variant == "half-signal":
        rect.set("width","60")
        for text in group("layer-labels").iter(S+"text"):
            text.text = text.text.replace("of 2 synthetic-unit","of 1 synthetic-unit")
        claim = next(item for item in ir["claims"] if item["id"] == "CL_RESULT")
        claim["text"] = claim["text"].replace("2 synthetic-unit","1 synthetic-unit")
        next(item for item in ir["evidence"] if item["id"] == "EV_RESULT")["value"] = 1
    dest.mkdir()
    doc.write(str(dest/"figure.svg"),encoding="utf-8",xml_declaration=True)
    # The reference method uses its unchanged IR. Our adapter cites its
    # published evidence value and supplies its bar scale in SVG user units.
    evidence = next(item for item in ir["evidence"] if item["id"] == "EV_RESULT")
    (dest/"signal.csv").write_text(f"group,value,unit\nsignal,{evidence['value']},{evidence['unit']}\n", encoding="utf-8")
    (dest/"order.txt").write_text("Panel indices: 1, 2, 3, 4. Axis ticks: 0 and 2.", encoding="utf-8")
    mapping = ir["data_mappings"][0]
    refs = {"signal":{"file":"signal.csv","select":["group","signal"]}, "order":{"file":"order.txt","lines":[1,1]}}
    assignments = {"panel-"+p["id"]:["order"] for p in ir["panels"]}
    assignments.update({"visual-"+p["id"]:["order","signal"] for p in ir["visual_elements"]})
    assignments["layer-labels"] = ["signal","order"]
    spec = dict(case_id=ir["case_id"], original="figure.svg", sources=refs, elements=assignments,
                bars=[dict(id="visual-"+mapping["element_id"], source="signal", column="value", axis="x",
                           domain=mapping["domain"], range=[120+x for x in mapping["range"]])])
    (dest/"map.json").write_text(json.dumps(spec),encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("reference", type=Path)
    p.add_argument("work", type=Path)
    p.add_argument("--skill", type=Path, default=Path(__file__).resolve().parents[1]/"submission")
    p.add_argument("--observe", action="store_true", help="record historical outcomes even if a local case fails")
    args = p.parse_args()
    ref, work = args.reference, args.work
    for name, sha in REFERENCE.items():
        if hashlib.sha256((ref/name).read_bytes()).hexdigest() != sha:
            raise ValueError(f"unexpected reference: {name}")
    ir_path = ref/"synthetic_minimal.json"
    work.mkdir(parents=True,exist_ok=False)
    results = {}
    for name in ("control","restyle","half-signal","original","duplicate-id","missing-arrowhead","missing-result",
                 "incorrect-number","incorrect-bar-length","bar-off-origin"):
        dest = work/name
        ir = json.loads(ir_path.read_text(encoding="utf-8"))
        make_case(ref/"synthetic_minimal.svg",dest,name,ir)
        (dest/"ir.json").write_text(json.dumps(ir),encoding="utf-8")
        ir_check = run(ref/"validate_ir.py",dest/"ir.json","--strict")
        if ir_check["code"]:
            raise ValueError(ir_check)
        svg = dest/"figure.svg"
        # Independent common rendering for the reference checker and geometric
        # observations. Normalize CSS px explicitly to 900 x 506.25 PDF points.
        canonical = ET.parse(str(svg))
        canonical.getroot().attrib.update({"width":"900pt","height":"506.25pt"})
        with fitz.open(stream=ET.tostring(canonical),filetype="svg") as vector:
            (dest/"common.pdf").write_bytes(vector.convert_to_pdf())
        with fitz.open(dest/"common.pdf") as pdf:
            pdf[0].get_pixmap(dpi=150,alpha=False).save(dest/"common.png")
        public = run(ref/"validate_svg.py",svg,"--ir",dest/"ir.json","--png",dest/"common.png","--pdf",dest/"common.pdf",
                     "--png-size","1875x1055","--expect-width","1200","--expect-height","675")
        local = run(args.skill/"scripts/audit_svg.py",dest/"map.json",dest,dest/"audit.json")
        rendered = run(args.skill/"scripts/export.py",svg,dest/"prints","--backend","pymupdf","--dpi",150)
        report = json.loads((dest/"prints/export-check.json").read_text(encoding="utf-8"))
        results[name] = dict(should_accept=name in ("control","restyle","half-signal"), public_accept=not public["code"],
                             local_accept=not (local["code"] or rendered["code"]), public_message=public["message"],
                             local_audit_code=local["code"], export_status=report["status"],
                             render_issues=report.get("layout",{}).get("issues",[]))
        print(name, results[name]["public_accept"], results[name]["local_accept"])
    (work/"results.json").write_text(json.dumps(results, indent=2)+"\n", encoding="utf-8")
    missed = [k for k, v in results.items() if v["local_accept"] != v["should_accept"]]
    if missed and not args.observe:
        raise SystemExit("Local decisions differ from expected on: "+", ".join(missed))


if __name__ == "__main__":
    main()
