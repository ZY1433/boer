"""Build or edit an apparatus figure and record real exports in a new delivery directory."""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from lxml import etree as ET
from check_result import initial_result, partial_fields
from draw import render
from model import analyze
from sources import digest, read_json, resolve_sources, write_json
from svg_edit import edit
from stage_layout import place_stages
from verify_topology import verify, verify_references


def checkpoint(case, progress, path):
    result, pending = partial_fields(case,progress)
    write_json(path, result)
    # The renderer already records SVG, PDF and PNG hashes in the export report.
    files = progress["artifacts"]
    hashes = {key:digest(path.parent/files[key])
              for key in ("recipe","provenance","topology_check","export_check") if key in files}
    write_json(path.with_name("draft-check.json"),
               {"case_id":case["case_id"], "pending_fields":pending,
                "artifacts":files, "artifact_sha256":hashes, "uncertainty":progress["uncertainty"]})


def run(args):
    case = read_json(args.case)
    out = args.out
    out.mkdir(exist_ok=True, parents=True)
    result = out/"result.json"
    existing = list(out.iterdir())
    if existing and (existing != [result] or not result.is_file() or result.is_symlink()
                     or read_json(result) != initial_result(case)):
        raise ValueError("select an empty output directory or a fresh --init draft for this version")
    draft = {"case_id": case["case_id"], "status":"partial", "artifacts":{},
             "uncertainty":[], "review":"awaiting case-specific review"}
    checkpoint(case,draft,result)
    try:
        spec = read_json(args.spec)
        if spec["case_id"] != case["case_id"]:
            raise ValueError("case_id mismatch")
        draft["uncertainty"].extend(spec.get("uncertainty", []))
        sources = resolve_sources(spec,args.input)
        checks = []
        if "original" in spec:
            if not spec.get("changes"):
                raise ValueError("edit requires at least one requested change")
            xml, record = edit(spec,sources,args.input,checks)
            mode = "edit"
        else:
            spec = place_stages(spec)
            routes, checks, table = analyze(spec,sources,args.input)
            xml = render(spec,routes)
            record = {"elements":spec["nodes"],"connections":spec["edges"],"paths":routes,"source_table":table}
            mode = "build"
        svg = out/"figure.svg"
        xml.write(str(svg),encoding="utf-8",xml_declaration=True)
        if mode == "build" and spec.get("layout") == "stages":
            write_json(out/"recipe.json",spec)
        else:
            shutil.copyfile(args.spec,out/"recipe.json")
        write_json(out/"provenance.json",{"case_id":case["case_id"],"mode":mode,"sources":sources,
                   "record":record,"quantity_checks":checks,"figure_sha256":digest(svg),
                   "human_confirmation":spec.get("human_confirmation"),"uncertainty":draft["uncertainty"]})
        draft["artifacts"].update(editable_source="figure.svg", recipe="recipe.json", provenance="provenance.json")
        draft.update(editable_source="figure.svg", sources="provenance.json", exports=[])
        checkpoint(case,draft,result)
        if mode == "build":
            check = verify(spec,ET.parse(str(svg)),args.input)
            write_json(out/"topology-check.json",check)
            draft["artifacts"]["topology_check"] = "topology-check.json"
        else:
            verify_references(xml)
        cmd = [sys.executable,"-B",str(Path(__file__).with_name("export.py")),str(svg),str(out/"exports"),
               "--dpi",str(args.dpi)]
        if args.require_embedded_fonts:
            cmd.append("--require-embedded-fonts")
        if args.require_font:
            cmd.extend(["--require-font",args.require_font])
        if args.min_font_pt is not None:
            cmd.extend(["--min-font-pt",str(args.min_font_pt)])
        subprocess.run(cmd,check=True)
        draft["artifacts"].update(pdf="exports/figure.pdf",png="exports/figure.png",
                                  export_check="exports/export-check.json")
        draft["exports"] = ["exports/figure.pdf","exports/figure.png"]
        draft["review"] = "inspect the preview, check source semantics and fill the original output_contract"
    except Exception as exc:
        draft["uncertainty"].append({"stage":"execution","detail":str(exc)})
        if (out/"exports/export-check.json").is_file():
            draft["artifacts"]["export_check"] = "exports/export-check.json"
        raise
    finally:
        checkpoint(case,draft,result)
    print(f"Rendered {svg}. Complete the case-specific review in {result}.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("case","spec","input","out"):
        p.add_argument(arg,type=Path)
    p.add_argument("--dpi",type=int,default=300)
    p.add_argument("--require-font")
    p.add_argument("--require-embedded-fonts",action="store_true")
    p.add_argument("--min-font-pt",type=float)
    try:
        run(p.parse_args())
    except (KeyError,ValueError,OSError,TypeError,IndexError,subprocess.SubprocessError,ET.XMLSyntaxError) as exc:
        sys.exit(f"apparatus: {exc}")
