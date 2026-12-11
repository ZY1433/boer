"""Build a revision, export it, and checkpoint the case-specific result."""
import argparse
import shutil
import sys
from pathlib import Path

from deck import build
from render import render
from result import field_names, install
from sources import read, write


def check_constraints(case, plan):
    constraints = case.get("constraints", {})
    if not isinstance(constraints, dict):
        return
    for key in ("slide_count", "duration_seconds", "audience"):
        actual = constraints.get(key)
        scalar = isinstance(actual, str) if key == "audience" else type(actual) in (int, float)
        if scalar and plan[key] != actual:
            raise ValueError(f"{key}: plan differs from the fixed case constraint {actual!r}")
    if constraints.get("requires_starting_deck") is True and not plan.get("starting_deck"):
        raise ValueError("this case requires the actual starting deck")
    numbering = constraints.get("page_numbers")
    if isinstance(numbering, bool) and "page_numbers" in plan and plan["page_numbers"] != numbering:
        raise ValueError("page_numbers differs from fixed case constraint")


def deliver(case_path, plan_path, out, office, draft_path=None):
    case = read(case_path)
    plan = read(plan_path)
    if plan["case_id"] != case["case_id"]:
        raise ValueError("plan case_id differs from the organizer case")
    out.mkdir(parents=True, exist_ok=True)
    prior = out/"result.json"
    previous = read(prior) if prior.is_file() else None
    if previous is not None and previous.get("case_id") != case["case_id"]:
        raise ValueError("output contains a result for a different case")
    contract = case["output_contract"]
    schema = contract.get("json_schema", contract.get("schema", contract)) if isinstance(contract, dict) else contract
    required = field_names(schema)
    result = {name: None for name in required}
    if draft_path:
        result.update(read(draft_path))
    sources = {key: {**spec, "path": str((plan_path.parent / spec["path"]).resolve())}
               for key, spec in plan["sources"].items()}
    result.update(case_id=case["case_id"], status="partial", sources=sources,
                  uncertainty=plan.get("uncertainty", []), changes=plan.get("changes", []))
    revision = 1
    while (out/f"v{revision}").exists():
        revision += 1
    folder = out/f"v{revision}"
    folder.mkdir()
    checkpoint = folder/"checkpoint.json"
    result["main_result"] = None
    def save():
        write(checkpoint, result)
        # Keep the last delivered result usable while a new revision is in flight.
        if previous is None:
            write(prior, result)
    save()
    try:
        check_constraints(case, plan)
        constraints = case.get("constraints")
        policy = constraints.get("page_numbers") if isinstance(constraints, dict) else None
        build(plan_path, folder/"deck", policy if isinstance(policy, bool) else None)
        prefix = folder.name + "/deck/"
        result.update(main_result=prefix+"presentation.pptx", evidence=prefix+"evidence.json",
                      inheritance=prefix+"inheritance.json")
        save()
        report = render(folder/"deck", office)
        result["render_report"] = prefix+"render.json"
        files = [result["main_result"], result["evidence"], result["inheritance"], result["render_report"]]
        if "pdf_sha256" in report:
            result["pdf"] = prefix+"presentation.pdf"
            files.append(result["pdf"])
        result["status"] = report["status"] if not report["issues"] else "partial"
        result["uncertainty"] = [*result["uncertainty"], *report["issues"]]
        for page in read(folder/"deck"/"evidence.json")["pages"]:
            for issue in page["notes_issues"]:
                result["status"] = "partial"
                result["uncertainty"].append(
                    f"Slide {page['slide']} speaker notes: {issue['unsupported']} absent from "
                    f"{issue['refs']}. Withheld sentence: {issue['sentence']}")
        if report["status"] == "render_checked":
            result["uncertainty"].append("Automated render checks passed; confirm scientific interpretation and visual quality page by page.")
        missing = [k for k in sorted(required) if result.get(k) is None]
        if missing:
            result["status"] = "partial"
            result["uncertainty"].append("Original contract fields need case-specific content: " + ", ".join(missing))
        save()
        final = dict(result)
        if isinstance(schema, dict) and schema.get("additionalProperties") is False:
            final = {k: v for k, v in result.items() if k in schema.get("properties", {})}
        write(folder/"candidate.json", final)
        keep_previous = False
        if result["status"] == "partial" and previous and previous.get("status") == "render_checked":
            path = previous.get("main_result")
            if isinstance(path, str):
                editable = out/path
                keep_previous = editable.is_file() and editable.with_suffix(".pdf").is_file()
        install(case_path, folder/"candidate.json", out, files, publish=not keep_previous)
        if keep_previous:
            print(f"Previous checked result retained. New partial delivery: {checkpoint}", file=sys.stderr)
        return result["status"]
    except Exception as exc:
        result["status"] = "partial"
        result["uncertainty"] = [*result["uncertainty"], str(exc)]
        save()
        raise


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", type=Path)
    cli.add_argument("--case", type=Path, default=Path("/input/case.json"))
    cli.add_argument("--out", type=Path, default=Path("/app/output"))
    cli.add_argument("--draft", type=Path, help="additional fields from this case's original contract")
    cli.add_argument("--office", default=shutil.which("soffice") or shutil.which("libreoffice"))
    args = cli.parse_args()
    try:
        status = deliver(args.case, args.plan, args.out, args.office, args.draft)
        print(status)
        sys.exit(0 if status == "render_checked" else 2)
    except Exception as exc:
        sys.exit(str(exc))
