"""Create or revise an editable diagram and keep auditable partial results."""
import argparse
from pathlib import Path
import sys
import time

from draw import draw
from diagram_audit import inspect_diagram
from evidence import digest, read_json, resolve_sources, write_json
from patch_svg import patch
from render import export
from revision import compare


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["draw", "edit"])
    parser.add_argument("plan", type=Path)
    parser.add_argument("--input-root", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path, help="fresh directory for this revision")
    parser.add_argument("--dpi", type=int, default=150)
    parser.add_argument("--original", type=Path, help="original SVG, relative to input root")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if any(args.out.iterdir()):
        parser.error("--out must be empty; choose a new revision directory")
    start = time.monotonic()
    report = {"version": "1.1", "status": "failed", "mode": args.mode, "artifacts": [],
              "warnings": [], "uncertainty": [], "changes": []}
    try:
        model = read_json(args.plan)
        report.update(case_id=model["case_id"], uncertainty=model.get("uncertainty", []),
                      plan_sha256=digest(args.plan))
        sources = resolve_sources(model["sources"], args.input_root)
        report["sources"] = sources
        if args.mode == "draw":
            if args.original:
                raise ValueError("use edit for an original drawing")
            svg, report["warnings"] = draw(model, sources)
            report["changes"] = [{"action": "created from source-bound model"}]
        else:
            if not args.original:
                raise ValueError("edit needs --original")
            original = (args.input_root / args.original).resolve()
            if not original.is_relative_to(args.input_root.resolve()):
                raise ValueError("original must be under input root")
            svg, edit = patch(original, model, sources)
            report.update(edit)
            for change in edit["changes"]:
                if change.get("paint_overrides"):
                    targets = ", ".join(change["paint_overrides"][:8])
                    report["warnings"].append(
                        f"{change['target_id']}: children override group {change['name']} ({targets}); verify intended targets")
            prior = original.with_name("audit.json")
            if prior.is_file() and prior.resolve().is_relative_to(args.input_root.resolve()):
                try:
                    history = read_json(prior)
                    if history.get("svg_sha256") == edit["original_sha256"]:
                        report["original_audit_sha256"] = digest(prior)
                        report["original_sources"] = history.get("original_sources", history.get("sources", {}))
                except (OSError, ValueError, AttributeError):
                    report["warnings"].append("original audit unreadable; verify source history")
        target = args.out / "figure.svg"
        target.write_bytes(svg)
        write_json(args.out / "model.json", model)
        report.update(status="partial", artifacts=["figure.svg", "model.json"],
                      svg_sha256=digest(target), model_sha256=digest(args.out/"model.json"))
        report["diagram"] = inspect_diagram(target, report["warnings"])
        render_report = export(target, args.dpi)
        report["export"] = render_report
        report["artifacts"].extend(["figure.png", "figure.pdf"])
        if args.mode == "edit":
            try:
                diff = compare(original, args.out/"figure.png", render_report, report["changes"], sources)
                report["comparison"] = diff
                if not diff["comparable"]:
                    report["warnings"].append(diff["reason"])
                elif not diff["changed_pixels"]:
                    report["warnings"].append("no visible change; check target, CSS overrides and export")
                elif diff.get("outside_node_pixels"):
                    report["warnings"].append("changed pixels outside target nodes; check text overflow and layout")
                if "batch_review" in diff:
                    report["warnings"].append(diff["batch_review"])
                for item in diff.get("change_checks", []):
                    if item["visible"] is not True:
                        reason = item.get("reason", "no visible change; check target or inherited style")
                        report["warnings"].append(f"change {item['change']} ({item['target']}): {reason}")
            except Exception as exc:
                report["warnings"].append(f"original preview comparison unavailable: {exc}")
        report["status"] = "review_required" if report["warnings"] else "rendered"
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    report["elapsed_seconds"] = round(time.monotonic()-start, 3)
    write_json(args.out / "audit.json", report)
    print(f"{report['status']} | {args.out / 'audit.json'}")
    for issue in report["warnings"]:
        print(issue, file=sys.stderr)
    if "error" in report:
        print(report["error"], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
