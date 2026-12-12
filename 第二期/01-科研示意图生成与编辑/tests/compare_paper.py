"""Reproduce the published-paper comparison using an actual PDF and pinned peer script."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import fitz
from lxml import etree as ET
from PIL import Image

CURRENT = Path(__file__).resolve().parents[1]/"submission/scripts"
PAPER_SHA = "bdfaa68d8984f0dc02beaca527b76f207d99b666d31d1da728ee0728182df697"
PEER_BLOB = "57b3cd5ee3f16b88f8a6b976a46607d8b4ce23bd"
OLD_TREE = "67ec2c29d9a50517c96a2a86cd8401a5ac6525a7"


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def command(*args, ok=True, env_update=None):
    p = subprocess.run(list(map(str,args)), capture_output=True, encoding="utf-8", errors="replace",
                       env=dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1") | (env_update or {}), timeout=100)
    if ok != (p.returncode == 0):
        raise AssertionError(p.stderr[-1600:])
    return p


def check_files(svg, pdf, png):
    root = ET.parse(str(svg))
    texts = root.xpath("//*[local-name()='text']")
    assert texts, "no native editable SVG text"
    with fitz.open(pdf) as doc, Image.open(png) as raster:
        assert len(doc) == 1
        raster.load()
        assert raster.convert("L").getextrema()[0] < 200
        return {"svg_text_elements": len(texts), "pdf_pages": len(doc), "png_px": list(raster.size),
                "pdf_mm": [round(n*25.4/72, 2) for n in doc[0].rect.br]}


def paper_plan():
    refs = {
        "overview": {"file":"paper.pdf", "page":3, "locator":"Figure 1, decoder stack and encoder output",
                     "visual_review":{"sha256":PAPER_SHA, "observation":"Figure 1 shows a connection from the encoder output into the decoder's middle attention block."}},
        "q": {"file":"paper.pdf", "page":5, "quote":"the queries come from the previous decoder layer"},
        "kv": {"file":"paper.pdf", "page":5, "quote":"memory keys and values come from the output of the encoder"},
    }
    nodes = [{"id":"dec","lines":["Decoder state"],"refs":["q"]},
             {"id":"enc","lines":["Encoder output"],"refs":["kv"]},
             {"id":"cross","lines":["Cross-attention"],"refs":["overview","q","kv"]}]
    edges = [{"id":"query","from":"dec","to":"cross","kind":"flow","label":"queries (Q)","refs":["q"]},
             {"id":"memory","from":"enc","to":"cross","kind":"flow","label":"keys / values (K, V)","refs":["kv"]}]
    edges[0]["evidence_terms"] = {"ref":"q", "from":["decoder"], "label":["queries"]}
    edges[1]["evidence_terms"] = {"ref":"kv", "from":["encoder"], "label":["keys","values"]}
    return {"case_id":"paper-cross-attention", "title":"Input roles in decoder cross-attention",
            "caption":{"text":"Only the two input streams to decoder cross-attention are shown.",
                       "refs":["overview","q","kv"]},
            "width_mm":170,"layout":"topology","font":"Helvetica","nodes":nodes,"edges":edges,"sources":refs}


def peer_model(plan):
    def locate(k):
        src = plan["sources"][k]
        return f"paper.pdf p.{src['page']} " + src.get("quote", src.get("locator",""))
    return {"title": plan["title"], "nodes":[{"id":n["id"],"label":n["lines"][0],
            "source":" | ".join(map(locate,n["refs"]))} for n in plan["nodes"]],
            "edges":[{"from":e["from"],"to":e["to"],"kind":"dependency","label":e["label"],
                      "source":locate(e["refs"][0])} for e in plan["edges"]]}


def manual_plan(plan):
    # Supply the additional geometry required by the 61-point version.
    plan = json.loads(json.dumps(plan))
    plan.pop("layout")
    plan["canvas"] = [540, 240]
    for n, box in zip(plan["nodes"], ([20,18,164,64], [20,158,164,64], [348,88,172,64])):
        n["box"] = box
    for e, xy in zip(plan["edges"], ([263,57], [259,181])):
        e["label_xy"] = xy
    return plan


def edit_external(out, edit_pythonpath):
    root = out/"edit-input"
    root.mkdir()
    original = root/"peer-original.svg"
    shutil.copyfile(out/"peer/figure.svg", original)
    before = original.read_bytes()
    task = "Rename Decoder state to Decoder hidden state. Preserve every other SVG object."
    (root/"task.md").write_text(task, encoding="utf-8")
    case = {"case_id":"external-edit", "output_contract":["status","files","change"]}
    write(root/"case.json", case)
    target = "//*[local-name()='text' and text()='Decoder state']"
    write(out/"edit.json", {"case_id":case["case_id"],"original":original.name,
          "sources":{"request":{"file":"task.md","lines":[1,1]}},
          "changes":[{"xpath":target,"field":"#text","before":"Decoder state","after":"Decoder hidden state",
                      "refs":["request"]}]})
    with fitz.open(out/"peer/figure.pdf") as peer_pdf:
        original_fonts = {f[3].split("+")[-1] for f in peer_pdf[0].get_fonts()}
    face = min(original_fonts, key=len)
    delivery = {"require_font":face,"require_embedded_fonts":True,
                "partial":{"status":"partial"}, "result":{"status":"complete",
                "files":[{"$file":k} for k in ("svg","pdf","png","provenance")],
                "change":"Renamed one decoder label."}}
    write(out/"edit-delivery.json", delivery)
    destination = out/"edited"
    command(sys.executable,CURRENT/"deliver.py","edit",root/"case.json",out/"edit.json",
            out/"edit-delivery.json",destination,
            env_update={"PYTHONPATH":str(edit_pythonpath.resolve())} if edit_pythonpath else None)
    doc = ET.parse(str(destination/"figure.svg"))
    targets = doc.xpath("//*[local-name()='text' and text()='Decoder hidden state']")
    assert len(targets) == 1 and not doc.xpath(target)
    targets[0].text = "Decoder state"
    assert ET.tostring(doc,method="c14n") == ET.tostring(ET.parse(str(original)),method="c14n")
    assert original.read_bytes() == before
    with fitz.open(destination/"figure.pdf") as pdf:
        assert "Decoder hidden state" in pdf[0].get_text()
        assert {f[3].split("+")[-1] for f in pdf[0].get_fonts()} == original_fonts
    assert read(destination/"provenance.json")["record"]["original_sha256"] == hashlib.sha256(before).hexdigest()
    return {"external_generator":"pinned Matplotlib peer", "changed_leaf_texts":1,
            "all_other_xml_preserved":True, "original_hash_unchanged":True,
            "new_label_found_in_pdf":True, "pdf_faces_preserved":sorted(original_fonts), "exports":check_files(
                destination/"figure.svg",destination/"figure.pdf",destination/"figure.png")}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("paper", "old_scripts", "peer_script", "peer_python", "out"):
        p.add_argument(name, type=Path)
    p.add_argument("--edit-pythonpath",type=Path,help="optional CairoSVG installation for strict original-font export")
    args = p.parse_args()
    out = args.out.resolve()
    old = args.old_scripts.resolve()
    old_tree = command("git", "-C", old, "rev-parse", "HEAD:第二期/01-科研示意图生成与编辑/submission")
    assert old_tree.stdout.strip() == OLD_TREE
    assert hashlib.sha256(args.paper.read_bytes()).hexdigest() == PAPER_SHA
    raw = args.peer_script.read_bytes()
    assert hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest() == PEER_BLOB
    out.mkdir(parents=True, exist_ok=False)
    inputs = out/"input"
    inputs.mkdir()
    shutil.copyfile(args.paper, inputs/"paper.pdf")
    plan = paper_plan()
    case = {"case_id":plan["case_id"],"output_contract":{"fields":{"figure":{"type":"object"},
            "explanation":{"type":"string"},"status":{"type":"string"}}, "required_fields":["figure","explanation","status"]}}
    write(inputs/"case.json",case)
    (inputs/"task.md").write_text("From Figure 1 and section 3.2.3, show only the two input streams to decoder cross-attention. "
        "Identify their roles, keep labels editable, export at 170 mm and 300 DPI, and supply the result contract.",
        encoding="utf-8")
    result = {"figure":{k:{"$file":k} for k in ("svg","pdf","png","provenance")},
              "explanation":"The decoder supplies queries. The encoder output supplies the memory keys and values.",
              "status":"complete"}
    write(out/"delivery.json", {"partial":{"status":"partial","figure":{},"explanation":"Figure delivery pending."},
                                "result":result})
    write(out/"plan.json",plan)
    inventory = command(sys.executable, CURRENT/"read_case.py", inputs/"case.json", "--find","encoder-decoder attention",
                        "--preview","paper.pdf","3",out/"source-page.png")
    assert any(m["page"] == 5 for item in json.loads(inventory.stdout)["materials"] for m in item.get("matches", []))
    def run_local(mode, scripts, recipe, dest, ok=True):
        return command(sys.executable, scripts/"figure.py", mode, recipe, inputs, dest, ok=ok)

    bare = run_local("build",old,out/"plan.json",out/"old-automatic",ok=False)
    write(out/"manual.json",manual_plan(plan))
    run_local("build",old,out/"manual.json",out/"old")
    command(sys.executable,old/"export.py",out/"old/figure.svg",out/"old-print")
    old_assets = check_files(out/"old/figure.svg", out/"old-print/figure.pdf", out/"old-print/figure.png")

    command(sys.executable,CURRENT/"deliver.py","build",inputs/"case.json",out/"plan.json",
            out/"delivery.json",out/"new")
    new = out/"new"
    new_assets = check_files(new/"figure.svg",new/"figure.pdf",new/"figure.png")
    assert abs(new_assets["pdf_mm"][0]-170)<0.2
    assert abs(new_assets["png_px"][0]-170/25.4*300)<2
    delivered = read(new/"result.json")
    assert delivered["case_id"] == case["case_id"] and all((new/f).is_file() for f in delivered["figure"].values())
    command(sys.executable,old/"check_result.py",inputs/"case.json",new/"result.json",*delivered["figure"].values(),ok=False)
    check = read(new/"export-check.json")
    assert check["layout"]["status"] == "checked"
    expected = {("dec","cross","queries (Q)"), ("enc","cross","keys / values (K, V)")}
    doc = ET.parse(str(new/"figure.svg"))
    actual = {(g.get("data-from"), g.get("data-to"), "".join(g.xpath("./*[local-name()='text']/text()")))
              for g in doc.xpath("//*[@data-from]")}
    assert actual == expected
    write(out/"peer.json",peer_model(plan))
    command(args.peer_python,args.peer_script,out/"peer.json",out/"peer")
    peer_assets = check_files(out/"peer/figure.svg",out/"peer/figure.pdf",out/"peer/figure.png")
    saved_peer = read(out/"peer/figure-model.json")
    assert {(e["from"],e["to"],e["label"]) for e in saved_peer["edges"]} == expected

    # A bad page and a semantic swap are different failure modes.
    plan["sources"]["q"]["page"] = 1
    write(out/"bad-page.json",plan)
    run_local("build",CURRENT,out/"bad-page.json",out/"invalid",ok=False)
    write(out/"bad-page-old.json",manual_plan(plan))
    run_local("build",old,out/"bad-page-old.json",out/"invalid-old",ok=False)
    write(out/"bad-page-peer.json",peer_model(plan))
    command(args.peer_python,args.peer_script,out/"bad-page-peer.json",out/"invalid-peer")
    plan["sources"]["q"]["page"] = 5
    plan["edges"][0]["label"],plan["edges"][1]["label"] = plan["edges"][1]["label"],plan["edges"][0]["label"]
    write(out/"swapped.json",plan)
    failed = run_local("build",CURRENT,out/"swapped.json",out/"swapped-bound",ok=False)
    assert "label term" in failed.stderr
    write(out/"swapped-old.json",manual_plan(plan))
    run_local("build",old,out/"swapped-old.json",out/"swapped-old")
    write(out/"swapped-peer.json",peer_model(plan))
    command(args.peer_python,args.peer_script,out/"swapped-peer.json",out/"swapped-peer")
    for edge in plan["edges"]:
        edge.pop("evidence_terms")
    write(out/"swapped-unbound.json",plan)
    rejected = run_local("build",CURRENT,out/"swapped-unbound.json",out/"swapped",ok=False)
    assert "possible swapped roles" in rejected.stderr
    swapped = {(e["from"],e["to"],e["label"]) for e in plan["edges"]}
    assert len(expected - swapped) == 2
    plan["edges"][0]["label"],plan["edges"][1]["label"] = plan["edges"][1]["label"],plan["edges"][0]["label"]
    write(out/"correct-unbound.json",plan)
    run_local("build",CURRENT,out/"correct-unbound.json",out/"correct-unbound")
    report = {"paper_sha256":PAPER_SHA,"peer_blob":PEER_BLOB,"old_submission_tree":OLD_TREE,
              "edit":edit_external(out,args.edit_pythonpath),
              "source_figure": "PDF page 3, Figure 1","source_roles":"PDF page 5, section 3.2.3",
              "old":{"exports":old_assets, "coordinate_free":not bool(bare.returncode),
                     "extra_geometry_supplied":{"canvas":1,"node_boxes":3,"edge_label_positions":2},
                     "wrapped_contract_validated":False,"wrong_pdf_page_rejected":True,
                     "role_swap_rejected":False},
              "peer":{"exports":peer_assets,"coordinate_free":True,"correct_role_edges_in_model":2,
                      "wrong_pdf_page_rejected":False,"role_swap_rejected":False},
              "new":{"exports":new_assets,"coordinate_free":True,"correct_role_edges_in_svg":2,
                     "wrong_pdf_page_rejected":True,"wrapped_contract_validated":True,
                     "final_artifact_references_checked":len(delivered["figure"]),
                     "layout_issues":check["layout"]["issues"],"dpi":check["dpi"],
                     "role_swap_rejected_with_source_terms":True,"role_swap_rejected_without_terms":True,
                     "correct_unbound_roles_accepted":True,
                     "swapped_roles_detected_by_independent_paper_key":len(expected-swapped)}}
    write(out/"comparison.json",report)
    print(json.dumps(report,ensure_ascii=False))


if __name__ == "__main__":
    main()
