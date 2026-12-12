"""Build a revision, export it, and checkpoint the case-specific result."""
import argparse
import shutil
import sys
from pathlib import Path

from deck import build
from render import render
from result import case_view, field_names, install, output_schema, page_map
from sources import case_constraints, read, write


def check_constraints(case, plan):
    constraints = case_constraints(case)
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


def keep_checked_revision(out, previous, revision):
    if previous is None:
        return False
    # A strict schema may rename or omit the public status and the asset paths.
    # Locate the same published payload, then verify the canonical internal record.
    for i in range(revision-1, 0, -1):
        folder = out/f"v{i}"
        candidate, checkpoint = folder/"candidate.json", folder/"checkpoint.json"
        if not candidate.is_file() or not checkpoint.is_file() or read(candidate) != previous:
            continue
        prior = read(checkpoint)
        if prior.get("status") == "render_checked" and all(
            isinstance(prior.get(key), str) and (out/prior[key]).is_file() for key in ("main_result", "pdf")
        ):
            return True
    return False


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
    schema = output_schema(case["output_contract"])
    required = field_names(schema)
    authored = read(draft_path) if draft_path else {}
    if not isinstance(authored, dict) or authored.get("case_id", case["case_id"]) != case["case_id"]:
        raise ValueError("result draft must be an object for the same case")
    result = {name: None for name in required if name not in authored}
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
        if previous is None and result.get("status") == "partial":
            write(prior, case_view(result, schema, authored))
    save()
    try:
        check_constraints(case, plan)
        constraints = case_constraints(case)
        policy = constraints.get("page_numbers")
        floor = constraints.get("min_font_pt")
        build(plan_path, folder/"deck", policy if isinstance(policy, bool) else None,
              floor if type(floor) in (int,float) else None, constraints.get("footer"))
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
        mapping = read(folder/"deck"/"evidence.json")
        result["changes"] = mapping["changes"]
        result["page_map"] = page_map(mapping, report, prefix)
        for row in result["page_map"]:
            if "preview" in row:
                files.append(row["preview"])
            for kind in ("chart", "table"):
                for visual in row.get(kind+"_checks", []):
                    for issue in visual["issues"]:
                        result["status"] = "partial"
                        result["uncertainty"].append(f"Slide {row['slide']}, {kind} {visual['shape_id']}: {issue}. "
                                                     "Original data retained. Reconcile with the source before use.")
        for page in mapping["pages"]:
            for issue in page["notes_issues"]:
                result["status"] = "partial"
                reason = (" / ".join(issue["unsupported"]) if issue.get("reason") == "comparison" else
                          f"{issue['unsupported']} absent from cited excerpts")
                result["uncertainty"].append(f"Slide {page['slide']} speaker notes, refs {issue['refs']}: "
                                             f"{reason}. Withheld sentence: {issue['sentence']}")
        if report["status"] == "render_checked":
            result["uncertainty"].append("Automated render checks passed; confirm scientific interpretation and visual quality page by page.")
        final = case_view(result, schema, authored)
        missing = [k for k in sorted(required) if final.get(k) is None]
        if missing:
            result["status"] = "partial"
            result["uncertainty"].append("Original contract fields need case-specific content: " + ", ".join(missing))
            final = case_view(result, schema, authored)
        save()
        write(folder/"candidate.json", final)
        keep_previous = result["status"] == "partial" and keep_checked_revision(out, previous, revision)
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
