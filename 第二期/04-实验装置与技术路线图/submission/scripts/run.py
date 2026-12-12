"""Build or edit an apparatus figure and record real exports in a new delivery directory."""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from lxml import etree as ET
from draw import render
from model import analyze
from sources import digest, read_json, resolve_sources, write_json
from svg_edit import edit
from stage_layout import place_stages
from verify_topology import verify, verify_references


def run(args):
    case, spec = read_json(args.case), read_json(args.spec)
    if spec["case_id"] != case["case_id"]:
        raise ValueError("case_id mismatch")
    out = args.out
    out.mkdir(exist_ok=True, parents=True)
    if any(out.iterdir()):
        raise ValueError("select an empty output directory for this version")
    draft = {"case_id": case["case_id"], "status":"partial", "artifacts":{},
             "uncertainty":list(spec.get("uncertainty", [])), "review":"awaiting case-specific review"}
    result = out/"result.json"
    write_json(result,draft)
    try:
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
        write_json(result,draft)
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
        write_json(result,draft)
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
