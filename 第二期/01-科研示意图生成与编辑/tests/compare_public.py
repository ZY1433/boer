"""Replay the same optical-bench claims against three pinned public audit tools."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

SKILL = Path(__file__).resolve().parents[1] / "submission"
BLOBS = {"fig_check.py": "8407fa9eb57b724d002a7a2b3a2f2212b286a137",
         "fig_eye.py": "9b4bcc51203da3a7d0b0e041f7221e97ad5c99da",
         "schematic_tool.py": "709cee5a9140fd4583399103331689aa08e91091"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def run(script, *args):
    cmd = [sys.executable, "-B", str(script), *map(str, args)]
    p = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=120,
                       env=dict(os.environ, PYTHONUTF8="1"))
    return p.returncode, p.stdout, p.stderr


def verify_scripts(tools):
    for file, blob in BLOBS.items():
        data = (tools/file).read_bytes().replace(b"\r\n", b"\n")
        key = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        if key != blob:
            raise ValueError(f"{file}: expected public git blob {blob}, got {key}")


def byte_ref(path, line_number):
    lines = path.read_bytes().splitlines(keepends=True)
    quote = lines[line_number-1].rstrip(b"\r\n")
    start = sum(map(len, lines[:line_number-1]))
    return {"source_id":path.stem, "locator":{"kind":"text_bytes", "start":start,
            "end":start+len(quote), "quote":quote.decode(), "line_start":line_number, "line_end":line_number}}


def public_specs(work, spec, lamp_label, focus):
    width,height = spec["canvas"]
    plan = work/"plan.txt"
    table = work/"components.csv"
    lines = plan.read_text().splitlines()
    with table.open(newline="") as f:
        rows = list(csv.DictReader(f))
    al = {"title":{"text":spec["title"]}, "elements":[], "arrows":[]}
    jiang = {"schema_version":"1.0", "ir_version":"1", "case_id":spec["case_id"],
             "canvas":{"width":width,"height":height,"background":"#ffffff"}, "sources":[],
             "entities":[], "relations":[], "attributes":[], "uncertainties":[]}
    for path in (plan, table):
        jiang["sources"].append({"id":path.stem, "path":path.name, "media_type":"text/plain",
                                 "sha256":hashlib.sha256(path.read_bytes()).hexdigest(), "source_version":None})
    common = {"version":"1","change_record":[{"version":"1","change":"created"}]}
    for i,(node,row) in enumerate(zip(spec["nodes"],rows)):
        name = row["label"] if i else lamp_label
        x,y,w,h = node["box"]
        refs = [byte_ref(table, i+2)]
        source = {"file":table.name, "loc":f"line {i+2}"}
        if i == 0:
            refs.append(byte_ref(plan,focus))
            source = {"file":plan.name,"loc":f"line {focus}", "quote":lines[focus-1]}
        al["elements"].append({"type":"entity","id":node["id"],"label":name,"source":source,
                               "x":x/width,"y":y/height,"w":w/width,"h":h/height,"category":row["role"],
                               "fill":spec["palette"][row["role"]]})
        layout = dict(x=x,y=y,width=w,height=h)
        jiang["entities"].append(dict(common,id=node["id"],label=name,kind=row["role"],source_refs=refs,
                                      layout=layout))
    group = spec["groups"][0]
    x,y,w,h = group["box"]
    group_ref = [byte_ref(plan,2)]
    jiang["entities"].append(dict(common,id=group["id"],label=group["label"],kind="container",
                                  layout=dict(x=x,y=y,width=w,height=h),source_refs=group_ref))
    jiang["relations"].append(dict(common,id="encloses",type="containment",label=None,parent=group["id"],
                                   children=[n["id"] for n in spec["nodes"] if n.get("group")==group["id"]],
                                   source_refs=group_ref))
    al["elements"].append(dict(id=group["id"],type="group",label=group["label"],x=x/width,y=y/height,
                               w=w/width,h=h/height,source=dict(file=plan.name,loc="line 2",quote=lines[1])))
    for edge in spec["edges"]:
        src = {"file":plan.name, "loc":"line 1","quote":lines[0]}
        al["arrows"].append(dict(edge,source=src))
        jiang["relations"].append({**common,"id":edge["id"],"from":edge["from"],"to":edge["to"],
                                   "type":"upstream","label":edge["label"],"source_refs":[byte_ref(plan,1)]})
    al["elements"].append({"type":"legend","id":"legend","x":.1,"y":.75,
                           "entries":[{"label":k,"color":v} for k,v in spec["palette"].items()]})
    write(work/"alita.json", al)
    write(work/"jiang.json", jiang)


def compare(work, tools, kind, label, focus, headroom):
    shutil.copytree(SKILL/"examples", work)
    plan = work/"plan.txt"
    notes = ["The lamp operates at 520 nm."]
    if kind in {"wrong_condition", "valid_second_condition"}:
        notes.append("Under the alternate calibration, the lamp operates at 999 nm.")
    if kind == "long_label":
        notes[0] += " The component is named Broad spectrum reference illumination lamp."
    with plan.open("a",encoding="utf-8") as f:
        f.write("\n".join(notes)+"\n")
    spec = read(work/"bench.json")
    spec["canvas"][1] += headroom
    for item in [*spec["nodes"], *spec["groups"]]:
        item["box"][1] += headroom
    for edge in spec["edges"]:
        edge["label_xy"][1] += headroom
    spec["legend_xy"][1] += headroom
    spec["sources"]["measurement"] = {"file":"plan.txt","lines":[focus,focus]}
    spec["nodes"][0]["lines"] = [label]
    spec["nodes"][0]["refs"].append("measurement")
    write(work/"ours.json",spec)
    public_specs(work, spec, label, focus)
    rc, _, error = run(SKILL/"scripts/figure.py","build",work/"ours.json",work,work/"v")
    row = {"case":kind,"local_build":rc,"local_message":error.strip()}
    if not rc:
        rc, _, _ = run(SKILL/"scripts/export.py",work/"v/figure.svg",work/"print",
                       "--require-font","Helvetica","--require-embedded-fonts")
        report = read(work/"print/export-check.json")
        row.update(local_export=report["status"],layout=report.get("layout"),local_export_code=rc)
        exit_code, out, error = run(tools/"fig_eye.py","render-and-see","--svg",work/"v/figure.svg",
                                    "--pdf",work/"print/figure.pdf","--png",work/"print/figure.png",
                                    "--out-dir",work/"eye")
        if exit_code:
            raise ValueError(error)
        eye = json.loads(out)
        if not all(eye[key] and eye[key].get("inspected") for key in ("pdf_geometry_eye","png_pixel_eye")):
            raise ValueError("independent audit did not inspect actual PDF and PNG")
        row["xiasts_issues"] = eye["issues"]
    code, _, error = run(tools/"fig_check.py","--mode","schematic","--spec",work/"alita.json","--materials",
                          plan,work/"components.csv","--out",work/"alita-check.json")
    al = read(work/"alita-check.json")
    row.update(alita_status=al["status"],alita_issues=al["results"])
    code, out, err = run(tools/"schematic_tool.py","validate-ir","--ir",work/"jiang.json")
    row.update(jiang_validate_ir_code=code,jiang_output=(out+err).strip())
    code, _, err = run(tools/"schematic_tool.py","render","--ir",work/"jiang.json","--strict-design",
                       "--renderer","pymupdf","--out-dir",work/"jiang-render")
    row.update(jiang_strict_render_code=code,jiang_render_message=err.strip())
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("public_tools",type=Path,help="directory with the three unmodified public scripts")
    parser.add_argument("out",type=Path,help="new run directory")
    parser.add_argument("--headroom",type=int,default=0,help="add the same header space in each native input")
    args = parser.parse_args()
    verify_scripts(args.public_tools)
    args.out.mkdir(parents=True,exist_ok=False)
    cases = [("clean","Lamp 520 nm",3), ("wrong_number","Lamp 999 nm",3),
             ("wrong_unit","Lamp 520 µm",3), ("wrong_condition","Lamp 999 nm",3),
             ("valid_second_condition","Lamp 999 nm",4),
             ("long_label","Broad spectrum reference illumination lamp",3)]
    rows = [compare(args.out/kind,args.public_tools,kind,label,focus,args.headroom) for kind,label,focus in cases]
    write(args.out/"comparison.json",{"headroom":args.headroom,"public_blobs":BLOBS,"cases":rows})
    for row in rows:
        print(row["case"], row["local_build"], row.get("local_export"), row["alita_status"],
              row["jiang_validate_ir_code"], row["jiang_strict_render_code"], row.get("xiasts_issues"))
        if row["case"].startswith("wrong_"):
            if not row["local_build"] or "unsupported by cited evidence" not in row["local_message"]:
                raise AssertionError(row)
        elif row["local_build"] or row["local_export_code"] or row["xiasts_issues"] or row["jiang_validate_ir_code"]:
            raise AssertionError(row)


if __name__ == "__main__":
    main()
