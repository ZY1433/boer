"""Start from the original case, build a revision, then publish its reviewed deliverables."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from result import field_names, install, read


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf8", dir=path.parent, delete=False) as tmp:
        json.dump(value, tmp, ensure_ascii=False, indent=2, allow_nan=False)
    os.replace(tmp.name, path)


def fields(case):
    contract = case["output_contract"]
    if isinstance(contract, dict):
        contract = contract.get("json_schema", contract.get("schema", contract))
    if isinstance(contract, dict) and ("properties" in contract or "$schema" in contract):
        required = set(contract.get("required", []))
    else:
        required = field_names(contract)
    known = set(required)
    if isinstance(contract, dict):
        for key in ("properties", "fields"):
            if key in contract:
                value = contract[key]
                known.update(value if isinstance(value, dict) else field_names(value))
    return known | {"case_id"}, required


def initial(case, out):
    result = out/"result.json"
    if result.exists():
        if read(result).get("case_id") != case["case_id"]:
            raise ValueError("output already belongs to another case")
        return
    names, _ = fields(case)
    base = {"case_id": case["case_id"], "status": "partial", "sources": [],
            "uncertainty": ["Original materials have not yet been inspected."]}
    save(result, {k: base.get(k) for k in sorted(names)})


def template_signature(path):
    import hashlib
    from xml.etree import ElementTree
    from zipfile import ZipFile
    from scoped_package import internal_target, rels_name
    with ZipFile(path) as archive:
        names = {n for n in archive.namelist() if n.startswith(("ppt/slideMasters/", "ppt/slideLayouts/"))}
        for part in list(names):
            rels = rels_name(part)
            if rels in names:
                for r in ElementTree.fromstring(archive.read(rels)):
                    if r.get("Type","").endswith(("/theme","/themeOverride")):
                        names.add(internal_target(part,r.get("Target")))
        return {k:hashlib.sha256(archive.read(k)).hexdigest() for k in names}


def start(args):
    case = read(args.case)
    initial(case, args.out)
    from sources import digest, index, open_template
    from revise import describe, pages_in_order
    if (args.work/"plan.json").exists():
        raise ValueError("plan already exists; continue that plan or start in a new workspace")
    task = args.task or args.case.parent/"task.md"
    inputs = {"case": str(args.case.resolve()), "case_sha256": digest(args.case),
              "task": str(task.resolve()), "task_sha256": digest(task)}
    sources, inventory = {}, {}
    for number, path in enumerate(args.source or [], 1):
        item = index(path)
        sid = f"s{number}"
        sources[sid] = {"path": item["path"], "sha256": item["sha256"]}
        inventory[sid] = item
    def file(path):
        return {"path": str(path.resolve()), "sha256": digest(path)}
    deck_path = args.parent or args.template
    if not deck_path:
        raise ValueError("supply the actual --parent for editing or --template for generation")
    existing = open_template(deck_path)
    original_pages = pages_in_order(existing)
    plan = {"case_id": case["case_id"], "inputs": inputs, "sources": sources,
            "slide_count": args.slides if args.slides is not None else case.get("slide_count"),
            "duration_seconds": args.seconds if args.seconds is not None else case.get("duration_seconds"),
            "audience": args.audience or case.get("audience"), "evidence": {}, "uncertainty": [], "changes": []}
    for key in ("audience","slide_count","duration_seconds"):
        if case.get(key) is not None and plan[key] != case[key]:
            raise ValueError(f"{key} conflicts with the explicit case value {case[key]!r}")
    inputs["requirements"] = {k:plan[k] for k in ("audience","slide_count","duration_seconds") if plan[k] is not None}
    if args.template:
        plan["template"] = file(args.template)
    if args.parent:
        plan["parent"] = file(args.parent)
        if args.template:
            template = open_template(args.template)
            inputs["master_layout_theme_bytes_match"] = (
                (template.slide_width,template.slide_height)==(existing.slide_width,existing.slide_height)
                and template_signature(args.parent)==template_signature(args.template))
        plan["actions"] = []
        plan["pages"] = []
        for n, slide in enumerate(original_pages, 1):
            title = slide.shapes.title
            plan["pages"].append({"from_page": n, "role": "", "seconds": None,
                                  "claim": {"text": title.text if title is not None else "", "refs": []}})
        if plan["slide_count"] is None:
            plan["slide_count"] = len(original_pages)
    inventory["deck"] = index(deck_path)
    inventory["deck"]["existing_slides"] = [describe(s) for s in original_pages]
    if not args.parent:
        layouts = inventory["deck"]["layouts"]
        plan["slides"] = []
        for layout in layouts:
            titles = [p["idx"] for p in layout["slots"] if p["type"] in ("TITLE","CENTER_TITLE")]
            bodies = [p["idx"] for p in layout["slots"] if p["type"] in ("BODY","OBJECT")]
            if len(titles)==1 and len(bodies)==1:
                for _ in range(plan["slide_count"] or 0):
                    plan["slides"].append({"layout":[layout["master"],layout["layout"]],"role":"","seconds":None,
                          "title":{"slot":titles[0],"text":"","refs":[]},"notes":"",
                          "blocks":[{"kind":"text","slot":bodies[0],"lines":[]}]})
                break
    if args.template and args.parent:
        inventory["requested_template"] = index(args.template)
    save(args.work/"inventory.json", inventory)
    save(args.work/"plan.json", plan)
    return {"plan": str(args.work/"plan.json"), "inventory": str(args.work/"inventory.json"),
            "source_ids": list(sources), "case_id": case["case_id"], "mode": "edit" if args.parent else "generate"}


def delivery(folder, out, report, render_report):
    from pptx import Presentation
    from revise import pages_in_order
    def rel(path):
        return path.relative_to(out).as_posix()
    pages = report["pages"]
    notes, diff, evidence_map = [], [], []
    actual = pages_in_order(Presentation(folder/"presentation.pptx"))
    for page,slide in zip(pages,actual,strict=True):
        n = page["slide"]
        title = slide.shapes.title
        heading = title.text if title is not None else page["claim"]["text"]
        refs = [*page["claim"]["refs"], *page.get("evidence",[])]
        for change in page.get("changes",[]):
            refs.extend(change.get("refs",[]))
            if isinstance(change.get("after"),dict):
                refs.extend(change["after"].get("refs",[]))
        citations = {key:report["evidence"][key] for key in dict.fromkeys(refs)}
        evidence_map.append({"slide":n,"title_on_slide":heading,"role":page.get("role"),
                             "claim":page["claim"]["text"],"seconds":page["seconds"],"evidence":citations})
        notes.extend([f"## {n}. {heading}", "",
                      f"{page.get('role') or ''} · {page['seconds']} s", "", page["notes"], ""])
        notes.extend(f"- {key} · {ev['source']} · {ev['unit']} {ev['at']} · {ev['label']}" for key,ev in citations.items())
        notes.append("")
        diff.append({k: page[k] for k in ("slide","from_page","part","layout","changes") if k in page})
    (folder/"speaker-notes.md").write_text("\n".join(notes),encoding="utf8")
    save(folder/"evidence-map.json",{"case_id":report["case_id"],"sources":report["sources"],"pages":evidence_map})
    changes = {k: report[k] for k in ("parent","template","deck_sha256","page_order","omitted_pages","structure_reason",
                                        "changed_parts","added_parts","removed_parts","changes") if k in report}
    changes["pages"] = diff
    save(folder/"changes.json", changes)
    filenames = {"editable":"presentation.pptx","evidence":"evidence-map.json","provenance":"evidence.json","plan":"replay.json",
                 "change_record":"changes.json","speaker_notes":"speaker-notes.md"}
    artifacts = {k:rel(folder/v) for k,v in filenames.items()}
    previews = []
    if render_report:
        artifacts["render_record"] = rel(folder/"render.json")
        if render_report.get("pdf_sha256") and (folder/"presentation.pdf").is_file():
            artifacts["preview"] = rel(folder/"presentation.pdf")
        previews = [rel(folder/p["preview"]) for p in render_report.get("pages",[]) if (folder/p["preview"]).is_file()]
    return {"case_id": report["case_id"], "artifacts": artifacts, "previews": previews,
            "page_count": len(pages), "pages": pages, "sources": report["sources"],
            "uncertainty": report.get("uncertainty",[]), "render_status": (render_report or {}).get("status","pending")}


def result_draft(case, facts, extra, reviewed):
    names, required = fields(case)
    art = facts["artifacts"]
    reasons = list(facts["uncertainty"])
    if facts["render_status"] != "render_checked":
        reasons.append(f"Export check: {facts['render_status']}. See the render record when available.")
    elif not reviewed:
        reasons.append("Rendered pages await visual and scientific review.")
    values = {**art, "editable_presentation": art["editable"], "evidence_map": art["evidence"],
              "main_result": art, "artifacts": art, "sources": list(facts["sources"].values()),
              "pages": facts["pages"], "page_count": facts["page_count"], "previews": facts["previews"],
              "uncertainty": reasons, "change_record": art["change_record"], **extra, "case_id": case["case_id"]}
    missing = sorted(required - values.keys() - {"status"})
    values["status"] = "complete" if reviewed and facts["render_status"]=="render_checked" and not missing else "partial"
    return {k: values[k] for k in sorted(names | set(extra)) if k in values}, missing


def run(args):
    case, plan = read(args.case), read(args.plan)
    initial(case, args.out)
    from sources import digest
    if plan["case_id"] != case["case_id"]:
        raise ValueError("plan belongs to another case")
    inputs = plan.get("inputs", {})
    if inputs and (digest(args.case) != inputs["case_sha256"] or digest(inputs["task"]) != inputs["task_sha256"]):
        raise ValueError("case or task changed after inspection")
    for key,value in inputs.get("requirements",{}).items():
        if plan.get(key) != value:
            raise ValueError(f"final plan conflicts with the inspected case requirement {key}={value!r}")
    if Path(args.revision).name != args.revision or args.revision in ("", ".", ".."):
        raise ValueError("revision must be one new directory name")
    for item in [*plan["sources"].values(), *(plan[k] for k in ("template","parent") if k in plan)]:
        if digest(args.plan.resolve().parent/item["path"]) != item["sha256"]:
            raise ValueError(f"input changed since inspection: {item['path']}")
    folder = args.out/args.revision
    if args.command == "run":
        if "parent" in plan:
            from revise import revise
            revise(args.plan, folder)
        else:
            from deck import build
            build(args.plan, folder)
    report = read(folder/"evidence.json")
    if report["plan_sha256"] != digest(args.plan) or report["deck_sha256"] != digest(folder/"presentation.pptx"):
        raise ValueError("candidate and plan do not match; choose a fresh revision")
    extra = read(args.fields) if args.fields else {}
    def publish(render_report, reviewed):
        facts = delivery(folder, args.out, report, render_report)
        facts["inputs"] = inputs
        if "template" in plan:
            facts["requested_template"] = plan["template"]
        save(folder/"delivery.json", facts)
        draft, missing = result_draft(case, facts, extra, reviewed)
        candidate = folder/"result-draft.json"
        save(candidate,draft)
        previous = read(args.out/"result.json")
        accepted = previous.get("status") == "complete"
        if missing and not accepted:
            partial = {**{k:None for k in sorted(missing)}, **draft}
            save(args.out/"result.json",partial)
        if missing:
            return {"state": "needs_fields", "required": missing, "facts": str(folder/"delivery.json")}
        if accepted and (not reviewed or facts["render_status"] != "render_checked"):
            return {"state":"partial", "candidate":str(candidate), "render_status":facts["render_status"]}
        try:
            install(args.case,candidate,args.out,[*facts["artifacts"].values(),*facts["previews"]])
        except Exception as exc:
            return {"state": "needs_fields", "error": str(exc)[:900], "facts": str(folder/"delivery.json")}
        return {"state": draft.get("status", "reviewed" if reviewed else "partial"),
                "result": str(args.out/"result.json"), "render_status": facts["render_status"]}
    if args.command == "run":
        publish(None,False)
        from render import render
        render_report = render(folder,args.office or shutil.which("soffice") or shutil.which("libreoffice"))
    else:
        render_report = read(folder/"render.json")
        if render_report["deck_sha256"] != digest(folder/"presentation.pptx"):
            raise ValueError("preview does not belong to this candidate")
    return publish(render_report,args.command=="finish" and args.reviewed)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command",required=True)
    for name in ("start","run","finish"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--case",type=Path,default=Path("/input/case.json"))
        cmd.add_argument("--out",type=Path,default=Path("/app/output"))
        if name=="start":
            cmd.add_argument("--task",type=Path)
            cmd.add_argument("--work",type=Path,default=Path("/app/work"))
            cmd.add_argument("--template",type=Path)
            cmd.add_argument("--parent",type=Path)
            cmd.add_argument("--source",action="append",type=Path)
            cmd.add_argument("--audience")
            cmd.add_argument("--seconds",type=int)
            cmd.add_argument("--slides",type=int)
        else:
            cmd.add_argument("--plan",type=Path,default=Path("/app/work/plan.json"))
            cmd.add_argument("--revision",default="r1")
            cmd.add_argument("--fields",type=Path)
            cmd.add_argument("--office")
            cmd.add_argument("--reviewed",action="store_true")
    args = parser.parse_args()
    try:
        response = start(args) if args.command=="start" else run(args)
        print(json.dumps(response,ensure_ascii=False))
        sys.exit(2 if response.get("state")=="needs_fields" else 0)
    except Exception as exc:
        sys.exit(f"{args.command}: {exc}")
