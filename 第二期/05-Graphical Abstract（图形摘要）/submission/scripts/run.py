"""Run one case against its own delivery contract and preserve usable early artifacts."""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from check_result import check
from sources import digest, read_json

HERE = Path(__file__).resolve().parent


def atomic_json(path, value):
    data = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    with NamedTemporaryFile(dir=path.parent, delete=False, suffix=".tmp") as temporary:
        temporary.write(data.encode("utf-8"))
    Path(temporary.name).replace(path)


def expand(template, facts):
    if isinstance(template, dict):
        return {key: expand(value, facts) for key, value in template.items()}
    if isinstance(template, list):
        return [expand(value, facts) for value in template]
    if isinstance(template, str) and template.startswith("@run."):
        return facts[template[5:]]
    return template


def execute(args):
    case, spec, fields = map(read_json, (args.case, args.plan, args.fields))
    if spec["case_id"] != case["case_id"]:
        raise ValueError("plan and case have different case_id")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.revision):
        raise ValueError("invalid revision name")
    args.out.mkdir(parents=True, exist_ok=True)
    result = args.out/"result.json"
    if result.exists() and read_json(result).get("case_id") != case["case_id"]:
        raise ValueError("output contains another case")
    stage = args.out/args.revision
    stage.mkdir(exist_ok=False)
    facts = dict(case_id=case["case_id"], status="partial", svg=None, pdf=None, png=None,
                 provenance=None, export_check=None, recipe=None, audit=None, artifacts=[], errors=[],
                 uncertainty=list(spec.get("uncertainty", [])))
    facts["uncertainty"].append("Scientific interpretation and final appearance require review against the work order.")
    atomic_json(stage/"field-map.json", fields)
    def checkpoint():
        record = expand(fields, facts)
        record["case_id"] = facts["case_id"]
        atomic_json(stage/"run.json", facts)
        atomic_json(result, record)

    def register(key, path):
        if path.is_file() and path.stat().st_size:
            relative = path.relative_to(args.out).as_posix()
            facts[key] = relative
            facts["artifacts"].append(relative)

    def call(script, *params):
        command = [sys.executable, "-B", str(HERE/script), *map(str, params)]
        proc = subprocess.run(command, capture_output=True, text=True, errors="replace",
                              env={**os.environ, "PYTHONUTF8": "1"}, timeout=420)
        if proc.returncode:
            raise ValueError((proc.stderr or proc.stdout).strip() or f"{script} failed")

    checkpoint()
    try:
        if args.mode == "abstract":
            call("abstract.py", args.plan, args.materials, stage/"master")
        else:
            call("figure.py", args.mode, args.plan, args.materials, stage/"master")
        for key, name in (("svg","figure.svg"), ("provenance","provenance.json"), ("recipe","recipe.json")):
            register(key, stage/"master"/name)
        checkpoint()
        if args.mode == "edit" and spec.get("bar_updates"):
            from audit_svg import inspect_updates
            updates = inspect_updates(spec, args.materials, stage/"master/figure.svg")
            path = stage/("updated-bars.json" if args.audit_map else "audit.json")
            atomic_json(path, updates)
            if args.audit_map:
                facts["artifacts"].append(path.relative_to(args.out).as_posix())
            else:
                register("audit",path)
        if args.audit_map:
            if read_json(args.audit_map)["case_id"] != case["case_id"]:
                raise ValueError("audit mapping belongs to another case")
            try:
                call("audit_svg.py", args.audit_map, args.materials, stage/"audit.json",
                     "--svg", stage/"master/figure.svg")
            finally:
                register("audit", stage/"audit.json")
        elif args.mode == "abstract" and "chart" in spec["result"]:
            from audit_svg import inspect_chart
            audit = inspect_chart(stage/"master", args.materials)
            atomic_json(stage/"audit.json", audit)
            register("audit", stage/"audit.json")
            if audit["issues"]:
                raise ValueError(f"comparison audit: {audit['issues'][0]}")
        try:
            options = ["--dpi", str(args.dpi), "--backend", args.backend]
            if args.require_font:
                options.extend(["--require-font", args.require_font])
            if args.require_embedded_fonts:
                options.append("--require-embedded-fonts")
            call("export.py", stage/"master/figure.svg", stage/"print", *options)
        finally:
            for key, name in (("pdf","figure.pdf"), ("png","figure.png"), ("export_check","export-check.json")):
                register(key, stage/"print"/name)
        # The checkpoint can legitimately contain a state outside a final-only
        # enum. Enforce required keys now, then the full schema at finalization.
        check(case, expand(fields, facts) | {"case_id": facts["case_id"]}, draft=True)
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        facts["errors"].append(str(exc))
        if not facts["svg"]:
            facts["status"] = "failed"
        raise
    finally:
        checkpoint()
    print(f"Rendered {args.revision}. Inspect the previews and evidence, then finalize the case result.")


def finalize(args):
    case, candidate = read_json(args.case), read_json(args.candidate)
    check(case, candidate)
    run = read_json(args.run)
    out = args.run.parent.parent
    if run["case_id"] != case["case_id"]:
        raise ValueError("run belongs to a different case")
    if run["errors"]:
        raise ValueError("run has unresolved errors; keep its partial result or repair in a new revision")
    report = read_json(out/run["export_check"])
    for key in ("svg", "pdf", "png"):
        if digest(out/run[key]) != report[key+"_sha256"]:
            raise ValueError(f"{key} has changed since export inspection")
    if read_json(out/run["provenance"])["svg_sha256"] != report["svg_sha256"]:
        raise ValueError("source mapping refers to another SVG")
    if run.get("audit"):
        audit = read_json(out/run["audit"])
        if audit["status"] != "checked" or audit["svg_sha256"] != report["svg_sha256"]:
            raise ValueError("geometry audit is unresolved or belongs to another SVG")
    def verify_paths(template, value):
        if isinstance(template, dict):
            for key, item in template.items():
                verify_paths(item, value[key])
        elif isinstance(template, list):
            for i, item in enumerate(template):
                verify_paths(item, value[i])
        elif isinstance(template, str) and template in {
            "@run.svg", "@run.pdf", "@run.png", "@run.recipe", "@run.export_check",
            "@run.provenance", "@run.artifacts", "@run.audit"
        } and value != expand(template, run):
            raise ValueError(f"reviewed result points to the wrong artifact for {template}")
    verify_paths(read_json(args.run.parent/"field-map.json"), candidate)
    atomic_json(out/"result.json", candidate)
    print("Contract checked and reviewed result saved.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    make = subs.add_parser("make")
    make.add_argument("mode", choices=("abstract", "edit", "build"))
    for field in ("case","plan","materials","fields","out"):
        make.add_argument(field, type=Path)
    make.add_argument("--revision", default="v1")
    make.add_argument("--dpi", type=int, default=300)
    make.add_argument("--backend", choices=("auto","inkscape","cairosvg","pymupdf"), default="auto")
    make.add_argument("--require-font")
    make.add_argument("--require-embedded-fonts", action="store_true")
    make.add_argument("--audit-map", type=Path, help="independent element/data mapping for the revised master")
    finish = subs.add_parser("finalize")
    for field in ("case", "candidate", "run"):
        finish.add_argument(field, type=Path)
    args = parser.parse_args()
    if args.action == "make":
        execute(args)
    else:
        finalize(args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, IndexError, TypeError, subprocess.TimeoutExpired) as exc:
        sys.exit(f"delivery: {exc}")
