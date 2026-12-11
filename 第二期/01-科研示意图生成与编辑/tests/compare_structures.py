"""Run structural checks on native inputs for four implementations, using benign device diagrams."""
import argparse
from copy import deepcopy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import fitz
from lxml import etree as ET

SCRIPTS = Path(__file__).resolve().parents[1]/"submission/scripts"
Q = "{http://www.w3.org/2000/svg}"
BLOBS = {
    "manager/scripts/common.py":"e829d059e46db21b42f832d50f8f750206c68ac9",
    "manager/scripts/make_schematic.py":"36b170e4bc8af2b5f3dd4726d834a91595a5663d",
    "manager/scripts/verify_svg.py":"a510e15cdfbfe71c2cf0bf932d015354cf3aea84",
    "manager/symbols/symbols.json":"d4eb0fefeddbf0f31b86f8bcaea2b88fa29bd842",
    "lisheng/scripts/layout_engine.py":"2b974bed6eb916bffefd67ca256b1611b81a10ac",
    "lisheng/scripts/verify_sources.py":"ab2154a829f2e1eba3c348733e9a0c34d3a5fafe",
    "hua/scripts/common.py":"1541bfaaf3fbb67f6970b95b05f2cecff0e2c332",
    "hua/scripts/render_figure.py":"89ee5eab82a04571a79980b248abaa3eea4095a4",
    "hua/scripts/validate_spec.py":"503db8e463fd8ed23709ead13b38fee24e5872b9",
    "hua/templates/export_presets.json":"49f26bf1066cc4e82757ae92f5bfeba5de470545",
    "hua/templates/palettes.json":"e0104534cdef772ed679515e28185ac35678b37f",
}


def put(file, data):
    file.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    return file


def get(file):
    return json.loads(file.read_text(encoding="utf-8-sig"))


def call(script, *args, python=sys.executable, success=True):
    result = subprocess.run([str(python),str(script),*map(str,args)], capture_output=True, timeout=90,
                            encoding="utf-8",errors="replace",env=dict(os.environ,PYTHONUTF8="1",PYTHONDONTWRITEBYTECODE="1"))
    if (result.returncode == 0) != success:
        raise ValueError(f"{script.name}: {result.stderr[-700:]} {result.stdout[-700:]}")
    return result


def run(work, peers, mpl):
    work.mkdir(parents=True, exist_ok=False)
    for name, expected in BLOBS.items():
        raw = (peers/name).read_bytes()
        assert hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest() == expected, name
    phrase = "In low mode the switch activates the lamp."
    negative = "In high mode the switch inhibits the lamp."
    feedback = "The lamp signals its state back to the switch."
    (work/"notes.txt").write_text("\n".join((phrase,negative,feedback))+"\n",encoding="utf-8")
    evidence = [{"source":"notes","locator":"notes.txt#line=1","quote":phrase}]
    nodes = [{"id":"switch","lines":["Switch"],"box":[30,55,100,40],"refs":["low"]},
             {"id":"lamp","lines":["Lamp"],"box":[350,55,100,40],"refs":["low"]}]
    edge = {"id":"power","from":"switch","to":"lamp","kind":"activate","refs":["low"]}
    spec = {"case_id":"instrument","width_mm":150,"canvas":[480,150],"font":"Helvetica","title":"Switch and lamp",
            "sources":{"low":{"file":"notes.txt","lines":[1,1]},"high":{"file":"notes.txt","lines":[2,2]}},
            "nodes":nodes,"edges":[edge]}
    recipe = put(work/"recipe.json", spec)
    case = put(work/"case.json",{"case_id":"instrument","output_contract":{
        "type":"object","properties":{"status":{"type":"string"},"editable_file":{"type":"string"}},
        "required":["case_id","status","editable_file"]}})
    handoff = {"dpi":120, "partial":{"status":"partial"}, "result":{"status":"complete","editable_file":{"$file":"svg"}}}
    manifest = put(work/"delivery.json",handoff)
    def deliver(recipe, manifest, dest, error=None):
        process = call(SCRIPTS/"deliver.py","build",case,recipe,manifest,dest,success=error is None)
        if error:
            assert error in process.stderr, process.stderr
        return get(dest/"result.json")
    ok = deliver(recipe,manifest,work/"baseline")
    assert (work/"baseline"/ok["editable_file"]).is_file()
    bad = deepcopy(handoff)
    bad["result"]["editable_file"] = "before-revision.svg"
    stale = deliver(recipe,put(work/"wrong-path.json",bad),work/"wrong-path", "before-revision.svg")
    assert stale["status"]=="partial" and not (work/"wrong-path/before-revision.svg").exists()
    output = {"result_path":{"control_resolves":True,"stale_result_status":stale["status"],
                             "stale_svg_exists":False}}

    # Page-only references are used for diagrams without a quotable text span.
    with fitz.open() as source:
        source.new_page().insert_text((70,90),"Switch and lamp, panel A")
        source.save(work/"drawing.pdf")
    unresolved = deepcopy(spec)
    unresolved["sources"]["low"] = {"file":"drawing.pdf","page":99,"locator":"panel A"}
    unresolved["uncertainty"] = ["The cited panel still needs visual verification."]
    missing_page = deliver(put(work/"absent-page.json",unresolved),manifest,work/"absent-page","outside 1..1")
    unresolved["sources"]["low"]["page"] = 1
    pending = deliver(put(work/"pending-page.json",unresolved),manifest,work/"pending-page","needs review")
    assert missing_page["status"]==pending["status"]=="partial"
    output["unchecked_visual_source"] = {"actual_pages":1,"invalid_page_rejected":99,
        "final_status":missing_page["status"],"valid_page_pending_review":pending["status"]}

    # Move a native node group as requested. The arrow remains a separate drawable.
    (work/"edit.txt").write_text("Move the lamp 20 units right and keep its connection.",encoding="utf-8")
    edit = {"case_id":"instrument","original":"baseline/figure.svg",
            "sources":{"req":{"file":"edit.txt","lines":[1,1]}},
            "changes":[{"id":"lamp","field":"transform","before":None,
                        "after":"translate(20 0)","refs":["req"]}]}
    call(SCRIPTS/"deliver.py","edit",case,put(work/"move.json",edit),manifest,work/"moved")
    moved = ET.parse(str(work/"moved/figure.svg"))
    target = moved.xpath("//*[@id='lamp']")[0]
    assert target.get("transform") == "translate(20 0)"
    end = moved.xpath("//*[@id='power']")[0].find(Q+"polyline").get("points").split()[-1]
    gap = float(target.find(Q+"rect").get("x"))+20-float(end.split(",")[0])
    output["native_edit"]={"final_status":get(work/"moved/result.json")["status"],
        "endpoint_gap_svg_units":gap,"layout_issues":get(work/"moved/export-check.json")["layout"]["issues"]}
    assert gap == 0 and output["native_edit"]["layout_issues"]==[]

    # Reverse only the emitted geometrical arrow; leave model, metadata, and both node labels intact.
    doc = ET.parse(str(work/"baseline/figure.svg"))
    group = doc.xpath("//*[@id='power']")[0]
    poly, tip = group.find(Q+"polyline"), group.find(Q+"polygon")
    points = [tuple(map(float,v.split(","))) for v in poly.get("points").split()]
    start, end = points[0],points[-1]
    poly.set("points"," ".join(f"{x},{y}" for x,y in reversed(points)))
    tip.set("points"," ".join(f"{start[0]+end[0]-float(v.split(',')[0])},{v.split(',')[1]}" for v in tip.get("points").split()))
    wrong_svg = work/"reversed.svg"
    doc.write(str(wrong_svg),encoding="UTF-8")
    call(SCRIPTS/"export.py",wrong_svg,work/"reversed-export","--dpi","120",success=False)
    audit = dict(spec, original=wrong_svg.name)
    call(SCRIPTS/"audit_svg.py",put(work/"audit.json",audit),work,work/"svg-audit.json",success=False)

    manager = peers/"manager/scripts"
    model = {"schema_version":"evidence-schematic/v1","case_id":"instrument","title":"Switch and lamp",
             "entities":[{"id":n["id"],"label":n["lines"][0],"kind":"device","evidence":evidence} for n in nodes],
             "relations":[{"id":"power","source":"switch","target":"lamp","type":"activates","direction":"forward","evidence":evidence}],
             "groups":[],"sources":[],"uncertainty":[]}
    model_file = put(work/"manager.json",model)
    call(manager/"make_schematic.py",model_file,"--out",work/"manager.svg","--report",work/"manager-layout.json")
    call(manager/"verify_svg.py",model_file,"--svg",work/"manager.svg","--out",work/"manager-control.json")
    peer_doc = ET.parse(str(work/"manager.svg"))
    line = peer_doc.xpath("//*[@data-role='edge-geometry']")[0]
    for a,b in (("x1","x2"),("y1","y2")):
        first,last = line.get(a),line.get(b)
        line.set(a,last)
        line.set(b,first)
    peer_doc.write(str(work/"manager-reversed.svg"),encoding="UTF-8")
    call(manager/"verify_svg.py",model_file,"--svg",work/"manager-reversed.svg","--out",work/"manager-bad.json",success=False)
    export_report = get(work/"reversed-export/export-check.json")
    assert "detached or reversed" in export_report["connection_error"]
    output["reversed_arrow"] = {"local_export":export_report["status"],"reason":export_report["connection_error"],
                                "local_svg_audit":get(work/"svg-audit.json")["status"],
                                "peer_control_ok":get(work/"manager-control.json")["ok"],
                                "peer_errors":[e["code"] for e in get(work/"manager-bad.json")["errors"]]}

    peer_nodes = [{"id":n["id"],"label":n["lines"][0],"source":phrase} for n in nodes]
    two = [{"from":"switch","to":"lamp","type":"activates","source":phrase},
           {"from":"switch","to":"lamp","type":"inhibits","source":negative}]
    polar = deepcopy(spec)
    polar["layout"]="topology"
    for n in polar["nodes"]:
        n.pop("box")
    polar["edges"].append(dict(edge,id="limit",kind="inhibit",refs=["high"]))
    local_polar = deliver(put(work/"polar.json",polar),manifest,work/"polar","opposite effects")
    conditions = deepcopy(polar)
    for e in conditions["edges"]:
        e["condition"] = "low"
    same = deliver(put(work/"same.json",conditions),manifest,work/"same","opposite effects")
    conditions["edges"][1]["condition"]="high"
    valid = deliver(put(work/"distinct.json",conditions),manifest,work/"distinct")
    drawn = ET.parse(str(work/"distinct/figure.svg")).xpath("//*[@id='layer-relations']//*[local-name()='text']/text()")
    assert drawn==["low","high"] and valid["status"]=="complete" and same["status"]==local_polar["status"]=="partial"
    peer_polar = {"entities":peer_nodes,"relationships":two}
    source_check = peers/"lisheng/scripts/verify_sources.py"
    def warn(conditions):
        p = deepcopy(peer_polar)
        for e,c in zip(p["relationships"],conditions):
            e["condition"]=c
        call(source_check,"--spec",put(work/"conditions.json",p),"--material",work/"notes.txt","--out",work/"condition-check.json")
        return [w["kind"] for w in get(work/"condition-check.json")["warnings"]]
    output["opposite_signs"]={"local_unlabelled_status":local_polar["status"],
        "local_identical_status":same["status"],"local_distinct_visible":drawn,
        "peer_missing_conditions":warn(["",""]),"peer_distinct_conditions":warn(["low","high"]),
        "peer_same_condition":warn(["low","low"])}
    cyclic = deepcopy(polar)
    cyclic["sources"]["feedback"]={"file":"notes.txt","lines":[3,3]}
    cyclic["edges"][1].update({"from":"lamp","to":"switch","kind":"flow","refs":["feedback"]})
    cycle = deliver(put(work/"cyclic.json",cyclic),manifest,work/"cyclic")
    record = get(work/"cyclic/provenance.json")["record"]
    assert cycle["status"]=="complete" and record["limit"]["feedback"]
    assert (record["limit"]["from"],record["limit"]["to"])==("lamp","switch")
    two[1].update({"from":"lamp","to":"switch","type":"signals","source":feedback})
    engine = importlib.util.spec_from_file_location("peer_layout",peers/"lisheng/scripts/layout_engine.py")
    module = importlib.util.module_from_spec(engine)
    engine.loader.exec_module(module)
    layout = module.compute_layout(peer_polar,8,5,{"node_label":10,"node_sublabel":8},{})
    output["feedback"]={"local_auto":cycle["status"],"local_checked_edges":get(work/"cyclic/export-check.json")["native_connections_checked"],
                        "peer_boxes":len(layout["node_boxes"]),
                        "peer_edges":len(layout["edges"]),"peer_back_edges":layout["back_edge_indices"]}

    # Match the task, using each renderer's supported interface.
    (work/"task.md").write_text("Deliver one editable figure with two panels. A shows switch to lamp. "
                                "B plots the signal in data.csv for Idle and Active.",encoding="utf-8")
    (work/"data.csv").write_text("condition,signal\nIdle,2\nActive,7\n",encoding="utf-8")
    panel_a = {"figure":{"type":"schematic","panel_label":"a"},
        "entities":[{"id":n["id"],"label":n["lines"][0],"kind":"device"} for n in nodes],
        "relations":[{"id":"power","type":"activates","from":"switch","to":"lamp"}]}
    panel_b = {"figure":{"type":"chart","panel_label":"b"},"chart":{"data_file":"data.csv","kind":"bar",
               "x":"condition","y":["signal"],"xlabel":"Mode","ylabel":"Measured signal"}}
    combined = {"case_id":"instrument","figure":{"width_mm":170,"dpi":120,"panel_grid":[1,2]},
                "panels":[panel_a,panel_b]}
    call(peers/"hua/scripts/render_figure.py","--spec",put(work/"hua-panels.json",combined),
         "--outdir",work/"hua-panels","--report",work/"hua-report.json",python=mpl)
    peer_svg = ET.parse(str(work/"hua-panels/figure.svg"))
    text = " ".join(peer_svg.xpath("//*[local-name()='text']//text()"))
    assert all(t in text for t in ("Switch","Lamp","Idle","Active","Measured signal")), text[:700]
    assert all((work/"hua-panels"/f"figure.{ext}").stat().st_size for ext in ("svg","pdf","png"))
    extended = dict(spec,panels=[panel_b])
    local_panels = deliver(put(work/"extra-panel.json",extended),manifest,work/"extra-panel")
    local_svg = ET.parse(str(work/"extra-panel/figure.svg"))
    output["mixed_panels"]={"peer_has_chart_and_schematic":True,
        "local_panels_checked":get(work/"extra-panel/export-check.json")["panels_checked"],"local_status":local_panels["status"],
        "local_bar_values":local_svg.xpath("//@data-value"),
        "local_contains_chart_axis":"Measured signal" in "".join(local_svg.getroot().itertext())}
    assert "marker_geometry_reversed" in output["reversed_arrow"]["peer_errors"]
    assert output["mixed_panels"]["local_contains_chart_axis"] and local_svg.xpath("//@data-value")==["2","7"]
    put(work/"comparison.json", output)
    print(json.dumps(output,ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("peers","mpl_python","new_work"):
        parser.add_argument(name,type=Path)
    args = parser.parse_args()
    run(args.new_work.resolve(),args.peers.resolve(),args.mpl_python.resolve())
