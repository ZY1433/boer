"""Build or revise a figure in a fresh case output directory and finalize its result."""
import argparse
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from check_result import check, check_artifacts
from sources import digest, read_json, write_json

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


def fingerprints(paths):
    return {str(role):digest(path) for role,path in paths.items() if path.is_file()}


def retry(mode, case_path, recipe_path, delivery_path, out, paths, partial, incomplete):
    """Only promote a fully verified retry of this exact failed delivery."""
    result, marker = out/"result.json", out/".retry.json"
    if (not result.is_file() or result.is_symlink() or marker.is_symlink()
            or str(partial.get("status","")).lower() not in incomplete or read_json(result)!=partial):
        raise ValueError("use a fresh version directory; existing deliverables would be overwritten")
    targets = {p.relative_to(out).as_posix():p for p in paths.values()}
    recorded = read_json(marker) if marker.is_file() else {}

    def unchanged():
        if (read_json(result)!=partial or any(p.is_symlink() for p in targets.values())
                or fingerprints(targets)!=recorded):
            raise ValueError("partial outputs changed outside this delivery; use a fresh version directory")

    unchanged()
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        run(mode,case_path,recipe_path,delivery_path,stage)
        if str(read_json(stage/"result.json").get("status","")).lower() in incomplete:
            raise ValueError("retry is still incomplete; previous deliverables retained")
        unchanged()
        prior = Path(mkdtemp(prefix="previous-",dir=out))
        for rel in [*recorded,"result.json"]:
            backup = prior/rel
            backup.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(out/rel,backup)
        # Keep the old result visible until every published file has been promoted.
        moved = []
        try:
            for rel, target in targets.items():
                target.parent.mkdir(parents=True,exist_ok=True)
                (stage/rel).replace(target)
                moved.append(rel)
            if marker.is_file():
                marker.replace(prior/marker.name)
            (stage/"result.json").replace(result)
        except OSError:
            if (prior/marker.name).exists():
                shutil.copy2(prior/marker.name,marker)
            for rel in reversed(moved):
                if rel in recorded:
                    shutil.copy2(prior/rel,out/rel)
                else:
                    (out/rel).replace(stage/rel)
            raise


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
    marker = out / ".retry.json"
    if (any(Path(name).is_absolute() for name in files.values())
            or any(not p.is_relative_to(out) or p == out for p in paths.values())
            or any(out/files[role] != path for role,path in paths.items())
            or any(reserved in p.parents or marker in p.parents for p in paths.values())
            or len(set(paths.values()) | {reserved,marker}) != len(files)+2):
        raise ValueError("artifact destinations must be distinct relative paths under output")
    if any(a in b.parents for a in [reserved, *paths.values()] for b in [reserved, *paths.values()]):
        raise ValueError("artifact file cannot also be a directory")
    out.mkdir(parents=True, exist_ok=True)
    partial = dict(handoff.get("partial", {}), case_id=case["case_id"])
    incomplete = {"partial", "blocked", "incomplete", "failed", "needs_review"}
    if "status" in partial and str(partial["status"]).lower() in {"complete", "completed", "success", "done"}:
        raise ValueError("partial result must describe unfinished work")
    if reserved.exists() or marker.exists() or any(path.exists() for path in paths.values()):
        return retry(mode,case_path,recipe_path,delivery_path,out,paths,partial,incomplete)
    with reserved.open("x", encoding="utf-8") as stream:
        json.dump(partial, stream, ensure_ascii=False, indent=2)
    try:
        render(mode,case_path,recipe_path,out,paths,case,handoff,files,incomplete)
    except (ValueError,KeyError,OSError,TypeError,subprocess.CalledProcessError):
        hashes = fingerprints({p.relative_to(out).as_posix():p for p in paths.values()})
        if hashes:
            with marker.open("x", encoding="utf-8") as stream:
                json.dump(hashes,stream)
        raise


def render(mode,case_path,recipe_path,out,paths,case,handoff,files,incomplete):
    reserved = out/"result.json"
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
        plan = read_json(recipe_path)
        requested = [d["width_mm"] for d in (case,handoff,plan) if "width_mm" in d]
        if requested and any(v!=requested[0] for v in requested):
            raise ValueError("requested width_mm differs between work order, recipe and delivery")
        limits = [d["min_font_pt"] for d in (case,handoff,plan) if d.get("min_font_pt") is not None]
        if any(type(v) not in (int,float) or not math.isfinite(v) or v<=0 for v in limits):
            raise ValueError("min_font_pt must be a positive number")
        if limits and mode=="build" and plan.get("min_font_pt") is None:
            limits.append(6.5)
        effective = {}
        if requested:
            effective["width_mm"] = requested[0]
        if limits:
            effective["min_font_pt"] = max(limits)
        if any(plan.get(k)!=v for k,v in effective.items()):
            plan.update(effective)
            recipe_path = work/"print-plan.json"
            write_json(recipe_path,plan)
        options = ["--dpi", str(handoff.get("dpi", 300))]
        language = handoff.get("language",plan.get("language"))
        if language:
            options.extend(["--language",language])
        if handoff.get("require_font"):
            options.extend(["--require-font", handoff["require_font"]])
        if limits:
            options.extend(["--min-font-pt",str(effective["min_font_pt"])])
        if handoff.get("require_embedded_fonts"):
            options.append("--require-embedded-fonts")

        def attempt(recipe, suffix):
            native, exports = work/("native"+suffix), work/("print"+suffix)
            subprocess.run([sys.executable, str(SCRIPTS/"figure.py"), mode, str(recipe),
                            str(case_path.parent), str(native), "--case", str(case_path)], check=True)
            if not suffix:
                for role in ("svg", "recipe", "provenance"):
                    publish(role, native)
            args = [sys.executable, str(SCRIPTS/"export.py"), str(native/"figure.svg"), str(exports), *options]
            if mode == "build":
                args.extend(["--recipe", str(recipe), "--sources", str(case_path.parent)])
            else:
                args.extend(["--edit-ledger",str(native/"provenance.json")])
            return native, exports, subprocess.run(args,stderr=subprocess.PIPE)

        native, exports, rendered = attempt(recipe_path,"")
        report_file = exports/FILES["export"]
        if (rendered.returncode and report_file.is_file() and mode=="build"
                and plan.get("layout")=="topology" and "panels" not in plan
                and "port_spacing" not in plan and "canvas" not in plan
                and all("via" not in e and "label_xy" not in e for e in plan.get("edges",[]))):
            report = read_json(report_file)
            issues = report.get("layout",{}).get("issues",[])
            if issues and all(i["kind"] in {"edge_through_text","text_overlap"} for i in issues):
                # Retry geometry only. Never rewrite scientific assertions or relax the checks.
                adjusted = work/"spaced.json"
                write_json(adjusted,dict(plan,port_spacing=32))
                trial_native, trial_exports, trial = attempt(adjusted,"-spaced")
                repair = {"initial_issues":issues, "port_spacing":32, "accepted":trial.returncode==0}
                if trial.returncode==0:
                    native, exports, rendered = trial_native, trial_exports, trial
                    for role in ("svg","recipe","provenance"):
                        publish(role,native)
                chosen = read_json(exports/FILES["export"])
                write_json(exports/FILES["export"],dict(chosen,layout_retry=repair))
        if (exports/FILES["export"]).is_file():
            publish("export", exports)
        if rendered.returncode:
            sys.stderr.buffer.write(rendered.stderr)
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
