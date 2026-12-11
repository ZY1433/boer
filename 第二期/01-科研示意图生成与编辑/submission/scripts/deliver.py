"""Build or revise a figure in a fresh case output directory and finalize its result."""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from check_result import check, check_artifacts
from sources import read_json, write_json

SCRIPTS = Path(__file__).resolve().parent
FILES = {"svg": "figure.svg", "recipe": "recipe.json", "provenance": "provenance.json",
         "pdf": "figure.pdf", "png": "figure.png", "export": "export-check.json"}


def substitute(value, files):
    if isinstance(value, dict):
        if value.keys() == {"$file"}:
            return files[value["$file"]]
        return {key: substitute(item, files) for key, item in value.items()}
    if isinstance(value, list):
        return [substitute(item, files) for item in value]
    return value


def run(mode, case_path, recipe_path, delivery_path, out):
    case, recipe, handoff = map(read_json, (case_path, recipe_path, delivery_path))
    if recipe["case_id"] != case["case_id"]:
        raise ValueError("recipe case_id differs from input case_id")
    files = FILES | handoff.get("files", {})
    if files.keys() != FILES.keys():
        raise ValueError("unknown artifact role in files")
    out = out.resolve()
    paths = {role: (out / name).resolve() for role, name in files.items()}
    reserved = out / "result.json"
    if (any(Path(name).is_absolute() for name in files.values())
            or any(not p.is_relative_to(out) or p == out for p in paths.values())
            or len(set(paths.values()) | {reserved}) != len(files)+1):
        raise ValueError("artifact destinations must be distinct relative paths under output")
    if any(a in b.parents for a in [reserved, *paths.values()] for b in [reserved, *paths.values()]):
        raise ValueError("artifact file cannot also be a directory")
    out.mkdir(parents=True, exist_ok=True)
    if reserved.exists() or any(path.exists() for path in paths.values()):
        raise ValueError("use a fresh version directory; existing deliverables would be overwritten")
    partial = dict(handoff.get("partial", {}), case_id=case["case_id"])
    incomplete = {"partial", "blocked", "incomplete", "failed", "needs_review"}
    if "status" in partial and str(partial["status"]).lower() in {"complete", "completed", "success", "done"}:
        raise ValueError("partial result must describe unfinished work")
    with reserved.open("x", encoding="utf-8") as stream:
        json.dump(partial, stream, ensure_ascii=False, indent=2)
    result = substitute(handoff["result"], files)
    if "case_id" in result and result["case_id"] != case["case_id"]:
        raise ValueError("draft case_id differs from input case_id")
    result["case_id"] = case["case_id"]
    check(case, result)

    def publish(role, directory):
        path = paths[role]
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(directory / FILES[role], path)

    with TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        native, exports = work / "native", work / "print"
        subprocess.run([sys.executable, str(SCRIPTS/"figure.py"), mode, str(recipe_path),
                        str(case_path.parent), str(native)], check=True)
        for role in ("svg", "recipe", "provenance"):
            publish(role, native)
        args = [sys.executable, str(SCRIPTS/"export.py"), str(native/"figure.svg"), str(exports),
                "--dpi", str(handoff.get("dpi", 300))]
        if handoff.get("require_font"):
            args.extend(["--require-font", handoff["require_font"]])
        if mode == "build":
            args.extend(["--recipe", str(recipe_path), "--sources", str(case_path.parent)])
        if handoff.get("require_embedded_fonts"):
            args.append("--require-embedded-fonts")
        rendered = subprocess.run(args)
        if (exports/FILES["export"]).is_file():
            publish("export", exports)
        if rendered.returncode:
            # A layout failure can still yield a useful preview for repair.
            for role in ("png", "pdf"):
                if (exports/FILES[role]).is_file():
                    publish(role, exports)
            raise ValueError("export incomplete; inspect the partial output and export report")
        for role in ("pdf", "png"):
            publish(role, exports)
        check_artifacts(result, out, handoff.get("artifact_fields", ()), paths)
        ledger = read_json(native/"provenance.json")
        def used_refs(value):
            if isinstance(value, dict):
                refs = value.get("refs")
                if isinstance(refs, list):
                    yield from (ref for ref in refs if isinstance(ref,str) and ref in ledger["sources"])
                for part in value.values():
                    yield from used_refs(part)
            elif isinstance(value, list):
                for part in value:
                    yield from used_refs(part)

        used = set(used_refs(ledger["record"]))
        pending = [key for key in sorted(used) if ledger["sources"][key].get("needs_visual_review")]
        if pending and str(result.get("status", "")).lower() not in incomplete:
            raise ValueError(f"visual evidence needs review before completion: {pending}")
        write_json(work/"final.json", result)
        (work/"final.json").replace(reserved)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("build", "edit"))
    for name in ("case", "recipe", "delivery", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    run(args.mode, args.case, args.recipe, args.delivery, args.output)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"delivery: {exc}")
