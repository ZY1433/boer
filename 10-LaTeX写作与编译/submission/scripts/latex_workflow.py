#!/usr/bin/env python3
"""Traceable LaTeX build and repair. Python 3.11+, standard library only."""
from __future__ import annotations
import argparse
import difflib
import hashlib
import json
import os
import platform
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import time

SUCCESS_STATES = {"complete", "completed", "success", "succeeded", "ok", "done", "compiled"}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def is_link(path):
    # Python 3.11 has no Path.is_junction; Windows exposes all reparse points here.
    return Path(path).is_symlink() or bool(getattr(Path(path).lstat(), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 1024))


def schema_contract(contract):
    return isinstance(contract, bool) or isinstance(contract, dict) and any(
        k in contract for k in ("properties", "$schema", "type", "required", "oneOf", "anyOf", "allOf", "$ref"))


def result_status(result, contract, complete):
    strict = isinstance(contract, dict) and contract.get("additionalProperties") is False
    if strict and "status" not in contract.get("properties", {}):
        result.pop("status", None)
        return
    options = contract.get("properties", {}).get("status", {}).get("enum", []) if isinstance(contract, dict) else []
    candidates = ("complete", "completed", "success", "done", "ok", "已完成", "成功") if complete else ("partial", "incomplete", "needs_review", "待确认", "未完成")
    result["status"] = next((s for s in candidates if s in options), None) if options else candidates[0]


def inside(root, relative):
    root, relative = Path(root).resolve(), Path(relative)
    if relative.is_absolute() or relative.anchor or relative.drive or ".." in relative.parts:
        raise ValueError("Expected relative path within project: " + str(relative))
    target = root / relative
    cursor = target
    while cursor != root:
        if cursor.exists() and is_link(cursor) or cursor.is_symlink():
            raise ValueError("Symlink rejected: " + str(cursor))
        if cursor.parent == cursor:
            raise ValueError("Path escapes project")
        cursor = cursor.parent
    if not target.resolve().is_relative_to(root):
        raise ValueError("Path escapes project")
    return target


def inventory(root):
    if not Path(root).is_dir():
        raise ValueError("Project directory does not exist")
    rows = []
    for p in sorted(Path(root).rglob("*")):
        if is_link(p):
            raise ValueError("Symlink rejected: " + str(p))
        if not p.resolve().is_relative_to(Path(root).resolve()):
            raise ValueError("Path escapes project: " + str(p))
        if p.is_file():
            rows.append({"file": p.relative_to(root).as_posix(), "bytes": p.stat().st_size, "sha256": sha(p)})
    return rows


def contract_fields(contract):
    if isinstance(contract, list):
        return [x if isinstance(x, str) else x.get("name") for x in contract if isinstance(x, (str, dict))]
    if isinstance(contract, dict):
        if schema_contract(contract):
            return list(dict.fromkeys([*contract.get("properties", {}), *contract.get("required", [])]))
        if isinstance(contract.get("fields"), list):
            return contract_fields(contract["fields"])
        return list(contract)
    return []


def init(args):
    case = read(args.case)
    if not isinstance(case, dict) or "case_id" not in case:
        raise ValueError("Original case_id is required")
    out, project = Path(args.output).resolve(), Path(args.project).resolve()
    if out.is_relative_to(project) or project.is_relative_to(out):
        raise ValueError("Project and output must be non-overlapping")
    if out.exists() and any(out.iterdir()):
        raise ValueError("Output must be empty or new")
    (out / "input").mkdir(parents=True)
    shutil.copyfile(args.case, out / "input/case.json")
    shutil.copyfile(args.task, out / "input/task.md")
    result = dict.fromkeys(filter(None, contract_fields(case.get("output_contract"))))
    result["case_id"] = case["case_id"]
    result_status(result, case.get("output_contract"), False)
    save(out / "result.json", result)
    save(out / "audit.json", {"status": "partial", "uncertainty": ["Initialization incomplete"]})
    manifest = inventory(project)
    main = args.main
    if not main:
        candidates = [r["file"] for r in manifest if r["file"].endswith(".tex") and re.search(r"\\documentclass\b", (project / r["file"]).read_text(encoding="utf-8-sig"))]
        if len(candidates) != 1:
            raise ValueError(f"Specify --main: {len(candidates)} possible roots")
        main = candidates[0]
    if not inside(project, main).is_file() or not main.endswith(".tex"):
        raise ValueError("Missing main .tex file")
    shutil.copytree(project, out / "editable", symlinks=True)
    shutil.copytree(project, out / "input/original", symlinks=True)
    inventory(out / "editable")
    inventory(out / "input/original")
    save(out / "manifest.json", manifest)
    save(out / "changes.json", [])
    save(out / "state.json", {"case_id": case["case_id"], "main": main, "attempts": [], "input_project": str(project),
        "initial_inputs": inventory(out / "input"),
        "original_inputs": {k: {"path": str(Path(p).resolve()), "sha256": sha(p)} for k, p in [("case", args.case), ("task", args.task)]}})
    return {"status": "partial", "main": main, "output": str(out)}, 0


def uncomment(text):
    return "\n".join(re.split(r"(?<!\\)%", x, maxsplit=1)[0] for x in text.splitlines())


def scan(project, main):
    issues, labels, refs, cites, numbers, bibkeys = [], {}, [], [], [], set()
    for p in project.rglob("*.bib"):
        bibkeys.update(re.findall(r"@(?!(?:comment|string|preamble)\b)\w+\s*\{\s*([^,\s]+)", p.read_text(encoding="utf-8-sig"), re.I))
    pending, visited = [main], set()
    while pending:
        rel = pending.pop()
        if rel in visited:
            continue
        visited.add(rel)
        file = inside(project, rel)
        if not file.exists():
            issues.append({"kind": "missing_source", "file": rel})
            continue
        text = uncomment(file.read_text(encoding="utf-8-sig"))
        for m in re.finditer(r"\\(?:input|include)\s*\{([^{}]+)\}", text):
            child = m[1]
            if "\\" in child or "#" in child:
                issues.append({"kind": "dynamic_input", "file": rel})
                continue
            if not Path(child).suffix:
                child += ".tex"
            child = (Path(main).parent / child).as_posix()
            inside(project, child)
            pending.append(child)
        for m in re.finditer(r"\\(?:bibliography|addbibresource)(?:\[[^\]]*\])?\s*\{([^{}]+)\}", text):
            for bib in m[1].split(","):
                bib = bib.strip()
                if not Path(bib).suffix:
                    bib += ".bib"
                if not inside(project, (Path(main).parent / bib).as_posix()).exists():
                    issues.append({"kind": "missing_bibliography", "file": rel, "target": bib})
        bibkeys.update(re.findall(r"\\bibitem(?:\[[^\]]*\])?\s*\{([^{}]+)\}", text))
        for m in re.finditer(r"\\(label|(?:eq|auto|page|c|C)?ref|[A-Za-z]*cite\w*)\*?(?:\[[^\]]*\])*\s*\{([^{}]+)\}", text):
            for key in m[2].split(","):
                loc = {"file": rel, "line": text.count("\n", 0, m.start()) + 1, "key": key.strip()}
                if m[1] == "label":
                    labels.setdefault(key.strip(), []).append(loc)
                else:
                    (cites if "cite" in m[1] else refs).append(loc)
        for line, content in enumerate(text.splitlines(), 1):
            numbers.extend({"file": rel, "line": line, "literal": m[0], "classification": "unreviewed_numeric_token"} for m in re.finditer(r"\d+(?:\.\d+)?", content))
    for key, locations in labels.items():
        if len(locations) > 1:
            issues.append({"kind": "duplicate_label", "key": key, "locations": locations})
    for kind, locations, known in [("reference", refs, labels), ("citation", cites, bibkeys)]:
        issues.extend({"kind": "unresolved_" + kind, **loc} for loc in locations if loc["key"] not in known and loc["key"] != "*")
    return {"files": sorted(visited), "issues": issues, "source_locations": {"labels": labels, "references": refs, "citations": cites, "numbers": numbers}, "limitations": ["Literal scan, not a TeX parser: macros/conditionals/verbatim require review", "Numeric tokens are not verified facts"]}


def check(args):
    out = Path(args.output).resolve()
    report = scan(out / "editable", read(out / "state.json")["main"])
    if (out / "build.json").exists() and read(out / "build.json").get("input_manifest") != inventory(out / "editable"):
        invalidate(out, "Editable sources differ from the latest build; rebuild and fresh review required")
    if report["issues"]:
        invalidate(out, "Static checks found unresolved issues")
    save(out / "static-check.json", report)
    return report, 2 if report["issues"] else 0


def invalidate(out, reason):
    save(out / "audit.json", {"status": "partial", "uncertainty": [reason]})
    result = read(out / "result.json")
    result_status(result, read(out / "input/case.json").get("output_contract"), False)
    save(out / "result.json", result)


def patch(args):
    out, spec = Path(args.output).resolve(), read(args.spec)
    if not spec.get("before") or not spec.get("reason") or not spec.get("evidence"):
        raise ValueError("Patch requires before, reason and evidence")
    for evidence in spec["evidence"]:
        if not evidence.get("quote") or not evidence.get("locator") or evidence["quote"] not in inside(out, evidence["file"]).read_text(encoding="utf-8-sig"):
            raise ValueError("Evidence quote/locator missing or quote absent from actual source")
    target = inside(out / "editable", spec["file"])
    content = target.read_bytes().decode("utf-8")
    if content.count(spec["before"]) != 1:
        raise ValueError("before must match exactly once; no changes made")
    updated = content.replace(spec["before"], spec["after"], 1)
    record = {**spec, "line": content[:content.index(spec["before"])].count("\n") + 1, "before_sha256": sha(target)}
    invalidate(out, "Source patch started; rebuild and fresh review required")
    target.write_bytes(updated.encode("utf-8"))
    record["after_sha256"] = sha(target)
    changes = read(out / "changes.json")
    changes.append(record)
    save(out / "changes.json", changes)
    invalidate(out, "Source changed; rebuild required")
    return {"status": "partial", "change": record}, 0


def run_process(command, cwd, timeout, env=None):
    started = time.monotonic()
    try:
        proc = subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, start_new_session=os.name != "nt")
    except OSError as exc:
        return {"command": command, "returncode": None, "failure": "start_failed", "log": str(exc), "seconds": 0}
    failure = None
    try:
        stdout, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        failure = "timeout"
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=10)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
        proc.kill()
        stdout, _ = proc.communicate()
    return {"command": command, "returncode": proc.returncode, "failure": failure, "log": stdout.decode("utf-8", errors="replace"), "seconds": round(time.monotonic() - started, 3)}


PATTERNS = [
    ("missing_package_or_class", r"File [`'].*\.(?:sty|cls)['`] not found", "error"),
    ("missing_font", r"font .* (?:not found|cannot be found)", "error"),
    ("undefined_command", r"Undefined control sequence", "error"),
    ("math_syntax", r"Missing \$ inserted|Missing \} inserted|Runaway argument", "error"),
    ("undefined_reference", r"(?:Reference|Citation) .+ undefined|There were undefined (?:references|citations)", "error"),
    ("bibliography_error", r"I couldn't open (?:style|database) file|I found no (?:style|database) file|There (?:was|were) \d+ error message|Warning--I didn't find a database entry|\bERROR - ", "error"),
    ("duplicate_label", r"multiply defined", "error"),
    ("rerun_required", r"Rerun to get|Please \(re\)run (?:Biber|BibTeX)|Label\(s\) may have changed", "error"),
    ("overfull_box", r"Overfull \\[hv]box", "review"),
    ("tool_setup", r"fresh TeX installation|finish the setup|could not find.*perl|package database is locked|(?:program .+|script engine) could not be found", "error"),
    ("dependency_version", r"versions are incompatible|control file version", "error"),
    ("missing_resource", r"failed to download|bundle.*(?:not found|failed)|Permission denied|Access is denied", "error"),
]


def diagnose(text):
    findings = []
    lines = text.splitlines()
    for number, line in enumerate(lines, 1):
        loc = re.search(r"(?:^|error: )(.+\.(?:tex|sty|cls)):(\d+):\s*(.*)", line)
        for kind, pattern, severity in PATTERNS:
            if re.search(pattern, line, re.I):
                item = {"kind": kind, "severity": severity, "log_line": number, "message": line.strip()}
                if loc:
                    item.update(file=loc[1], line=int(loc[2]))
                else:
                    own_line = re.search(r"on input line (\d+)", line, re.I)
                    following = own_line or re.search(r"(?m)^l\.(\d+)\s", "\n".join(lines[number:number + 6]))
                    if following:
                        item["line"] = int(following[1])
                        item["file_uncertainty"] = "Traditional TeX log: inspect inclusion stack to identify file"
                findings.append(item)
    return findings


def build(args):
    out = Path(args.output).resolve()
    invalidate(out, "Build running or incomplete")
    save(out / "build.json", {"status": "partial", "failure": "build_incomplete", "pdf": None})
    try:
        return build_current(args)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        report = {"status": "partial", "failure": "build_exception", "error": str(exc), "pdf": None}
        save(out / "build.json", report)
        state = read(out / "state.json")
        if state.get("active_attempt"):
            save(inside(out, state["active_attempt"]), report)
        raise


def build_current(args):
    out = Path(args.output).resolve()
    state = read(out / "state.json")
    index = len(state["attempts"]) + 1
    while (out / "builds" / f"attempt-{index:03d}").exists():
        index += 1
    attempt = out / "builds" / f"attempt-{index:03d}"
    attempt.mkdir(parents=True)
    state["active_attempt"] = (attempt / "build.json").relative_to(out).as_posix()
    state["attempts"].append(state["active_attempt"])
    save(out / "state.json", state)
    save(attempt / "build.json", {"status": "partial", "failure": "build_incomplete", "pdf": None})
    # Use a separate output directory for every build. Old PDFs never satisfy new success.
    workspace, products = attempt / "project", attempt / "products"
    inventory(out / "editable")  # Reject links/junctions before any traversal or copy.
    shutil.copytree(out / "editable", workspace, symlinks=True)
    snapshot_manifest = inventory(workspace)
    products.mkdir()
    main = inside(workspace, state["main"])
    tool = shutil.which(args.backend)
    version = run_process([tool, *(["-norc", "-v"] if args.backend == "latexmk" else ["--version"])], main.parent, 15) if tool else {"returncode": None, "log": "Executable not found"}
    engine_tool = shutil.which(args.engine) if args.backend == "latexmk" else tool
    engine_version = run_process([engine_tool, "--version"], main.parent, 15) if engine_tool else {"returncode": None, "log": "Engine executable not found"}
    env = os.environ.copy()
    env.update(openin_any="p", openout_any="p", shell_escape="f")
    if args.backend == "latexmk":
        switch = {"pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}[args.engine]
        command = [tool or "latexmk", "-norc", switch, "-interaction=nonstopmode", "-file-line-error", "-no-shell-escape", "-recorder", f"-outdir={products}", main.name]
    else:
        command = [tool or "tectonic", "--untrusted", "--keep-logs", "--keep-intermediates", "--print", "--outdir", str(products), "--makefile-rules", str(attempt / "dependencies.mk")]
        if not args.allow_network:
            command.append("--only-cached")
        if args.bundle:
            command.extend(["--bundle", str(Path(args.bundle).resolve())])
        command.append(main.name)
    run = run_process(command, main.parent, args.timeout, env) if tool else {"command": command, "returncode": None, "failure": "missing_engine", "log": "Executable not found", "seconds": 0}
    console = run.pop("log")
    (attempt / "console.log").write_text(console, encoding="utf-8")
    texlog = products / (main.stem + ".log")
    # Use only final pass warnings. Earlier console warnings may already be resolved.
    findings = diagnose(texlog.read_text(encoding="utf-8", errors="replace") if texlog.exists() else console)
    # Bibliography tools can fail even when the final TeX pass and process exit cleanly.
    biblog = products / (main.stem + ".blg")
    if biblog.is_file():
        findings.extend({**item, "log_file": biblog.relative_to(out).as_posix()} for item in diagnose(biblog.read_text(encoding="utf-8", errors="replace")))
    if (run["returncode"] != 0 or run.get("failure")) and not any(x["severity"] == "error" for x in findings):
        findings.append({"kind": "compiler_process", "severity": "error", "returncode": run["returncode"],
                         "failure": run.get("failure"), "log_file": (attempt / "console.log").relative_to(out).as_posix(),
                         "message": "Compiler process failed; inspect this attempt's console log and referenced engine log"})
    pdf = products / (main.stem + ".pdf")
    valid_pdf = pdf.is_file() and pdf.read_bytes().startswith(b"%PDF-")
    success = run["returncode"] == 0 and not run["failure"] and valid_pdf and not any(x["severity"] == "error" for x in findings)
    dependencies = []
    fls = products / (main.stem + ".fls")
    if fls.exists():
        for name in sorted(set(re.findall(r"^INPUT (.+)$", fls.read_text(encoding="utf-8", errors="replace"), re.M))):
            path = Path(name)
            if not path.is_absolute():
                path = main.parent / path
            if path.is_file():
                dependencies.append({"path": str(path.resolve()), "sha256": sha(path)})
    preview, renderer = None, shutil.which("pdftoppm")
    if valid_pdf and renderer:
        rendering = run_process([renderer, "-f", "1", "-singlefile", "-scale-to", "1400", "-png", str(pdf), str(attempt / "preview")], attempt, 45)
        (attempt / "preview.log").write_text(rendering.pop("log"), encoding="utf-8")
        save(attempt / "preview-command.json", rendering)
        if rendering["returncode"] == 0 and (attempt / "preview.png").exists():
            preview = (attempt / "preview.png").relative_to(out).as_posix()
    passes = re.findall(r"Run number \d+ of rule ['\"](?:pdf|xe|lua)?latex|Running TeX|Rerunning TeX", console)
    report = {**run, "status": "compiled" if success else "partial", "backend": args.backend,
              "engine": args.engine if args.backend == "latexmk" else "tectonic-xetex", "tool_version": version,
              "engine_version": engine_version, "python_version": platform.python_version(), "platform": platform.platform(),
              "source_date_epoch": env.get("SOURCE_DATE_EPOCH"), "tectonic_cache_dir": env.get("TECTONIC_CACHE_DIR"),
              "pdf": pdf.relative_to(out).as_posix() if valid_pdf else None, "preview": preview,
              "pdf_sha256": sha(pdf) if valid_pdf else None,
              "preview_sha256": sha(out / preview) if preview else None,
              "diagnostics": findings, "passes_observed": len(passes) or None, "dependencies": dependencies,
              "input_manifest": snapshot_manifest, "console_log": (attempt / "console.log").relative_to(out).as_posix(),
              "dependency_limit": "Recorded fls files" if fls.exists() else "Full package/font list unavailable; inspect bundle and logs",
              "bundle": str(Path(args.bundle).resolve()) if args.bundle else None,
              "bundle_sha256": sha(args.bundle) if args.bundle and Path(args.bundle).is_file() else None}
    save(attempt / "build.json", report)
    save(out / "state.json", state)
    save(out / "build.json", report)
    return {"status": report["status"], "returncode": report["returncode"], "pdf": report["pdf"], "diagnostics": findings}, 0 if success else 2


def validate_contract(contract, result):
    errors, limits = [], []
    for field in filter(None, contract_fields(contract)):
        if field not in result or result[field] is None or isinstance(result[field], str) and not result[field].strip():
            errors.append("Missing or unfilled original output_contract field: " + field)
    def walk(schema, value, path):
        if schema is True:
            return
        if schema is False:
            errors.append(path + ": false schema rejects all values")
            return
        if not isinstance(schema, dict):
            limits.append(path + ": non-object schema")
            return
        known = {"type", "required", "properties", "items", "enum", "description", "title", "$schema", "additionalProperties"}
        limits.extend(path + ": " + key for key in schema if key not in known)
        types = {"string": str, "object": dict, "array": list, "number": (int, float), "integer": int, "boolean": bool, "null": type(None)}
        expected = schema.get("type")
        if expected and (not isinstance(expected, str) or expected not in types):
            limits.append(path + ": union/unknown type")
        elif expected and (not isinstance(value, types[expected]) or expected in ("integer", "number") and isinstance(value, bool)):
            errors.append(path + ": incorrect type " + expected)
        if "enum" in schema and not any(type(value) is type(x) and value == x or
                type(value) in (int, float) and type(x) in (int, float) and value == x for x in schema["enum"]):
            errors.append(path + ": invalid enum")
        if isinstance(value, dict):
            errors.extend(path + "." + key + ": required" for key in schema.get("required", []) if key not in value)
            for key, sub in schema.get("properties", {}).items():
                if key in value:
                    walk(sub, value[key], path + "." + key)
            if schema.get("additionalProperties") is False:
                errors.extend(path + "." + key + ": additional property" for key in value.keys() - schema.get("properties", {}).keys())
            elif isinstance(schema.get("additionalProperties"), dict):
                limits.append(path + ": schema additionalProperties")
        if isinstance(value, list) and "items" in schema:
            for index, item in enumerate(value):
                walk(schema["items"], item, f"{path}[{index}]")
    if schema_contract(contract):
        walk(contract, result, "$")
    elif isinstance(contract, str):
        limits.append("Natural-language contract needs Agent review")
    return errors, limits


def finalize(args):
    out = Path(args.output).resolve()
    invalidate(out, "Final verification pending or failed")
    return finalize_current(args)


def finalize_current(args):
    out = Path(args.output).resolve()
    case, state = read(out / "input/case.json"), read(out / "state.json")
    fields = read(args.fields) if args.fields else {}
    review = read(args.review) if args.review else {}
    if not isinstance(fields, dict) or not isinstance(review, dict):
        raise ValueError("fields/review must be objects")
    current = inventory(out / "editable")
    baseline, latest = {x["file"]: x for x in read(out / "manifest.json")}, {x["file"]: x for x in current}
    changes, diffs = [], []
    for name in sorted(baseline.keys() | latest.keys()):
        if baseline.get(name) == latest.get(name):
            continue
        changes.append({"file": name, "before": baseline.get(name), "after": latest.get(name)})
        try:
            before = (out / "input/original" / name).read_text(encoding="utf-8").splitlines(keepends=True) if name in baseline else []
            after = (out / "editable" / name).read_text(encoding="utf-8").splitlines(keepends=True) if name in latest else []
            diffs.extend(difflib.unified_diff(before, after, fromfile="original/" + name, tofile="editable/" + name))
        except UnicodeError:
            diffs.append("Binary asset changed: " + name + "\n")
    (out / "changes.diff").write_text("".join(diffs), encoding="utf-8")
    save(out / "file-changes.json", changes)
    evidence = read(out / "build.json") if (out / "build.json").exists() else {}
    uncertainty = list(review.get("uncertainty", []))
    inputs = inventory(out / "input")
    if state.get("initial_inputs") != inputs:
        uncertainty.append("Original input copies changed or snapshot unavailable; initialize a fresh run")
    for kind, source in state.get("original_inputs", {}).items():
        if not Path(source["path"]).is_file() or sha(source["path"]) != source["sha256"]:
            uncertainty.append("Original " + kind + " changed or became unavailable; initialize a fresh run")
    if evidence.get("status") != "compiled":
        uncertainty.append("Latest build did not pass")
    if evidence.get("input_manifest") != current:
        uncertainty.append("Sources differ from latest build snapshot")
    for artifact in ["pdf", "preview"]:
        path = evidence.get(artifact)
        expected_hash = evidence.get(artifact + "_sha256")
        if artifact == "preview" and not path:
            continue  # Other platform renderers can be used and reviewed by the Agent.
        if not path or not expected_hash or not inside(out, path).is_file() or sha(inside(out, path)) != expected_hash:
            uncertainty.append("Build artifact missing or changed: " + artifact)
    binding = {"sources": current, "inputs": inputs, "build": sha(out / "build.json") if (out / "build.json").exists() else None,
               "fields": hashlib.sha256(json.dumps(fields, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest(),
               "changes": sha(out / "changes.json"),
               "evidence": inventory(out / "evidence") if (out / "evidence").exists() else [],
               "artifacts": {k: sha(inside(out, evidence[k])) if evidence.get(k) and inside(out, evidence[k]).is_file() else None for k in ["pdf", "preview"]}}
    save(out / "review-template.json", {"binding": binding,
        **{k: False for k in ["science_checked", "template_checked", "layout_checked", "contract_checked", "requirements_checked"]},
        "notes": "", "sources": [], "uncertainty": []})
    if review.get("binding") != binding:
        uncertainty.append("Review is not bound to the current inputs, build, artifacts and result fields")
    for key in ["science_checked", "template_checked", "layout_checked", "contract_checked", "requirements_checked"]:
        if review.get(key) is not True:
            uncertainty.append("Agent review missing: " + key)
    if not review.get("sources"):
        uncertainty.append("Source-to-output mapping absent")
    if not review.get("notes"):
        uncertainty.append("Review locations/findings absent")
    contract = case.get("output_contract")
    names = contract_fields(contract)
    result = dict.fromkeys(filter(None, names))
    result.update(fields)
    result["case_id"] = case["case_id"]
    strict = isinstance(contract, dict) and contract.get("additionalProperties") is False
    if not strict:
        for key, value in {"artifacts": {"editable": "editable", "pdf": evidence.get("pdf"), "audit": "audit.json", "diff": "changes.diff"}, "sources": review.get("sources", []), "changes": changes}.items():
            if key not in names:
                result.setdefault(key, value)
    result_status(result, contract, not uncertainty)
    errors, limits = validate_contract(contract, result)
    uncertainty.extend(errors)
    uncertainty.extend("Contract validation incomplete: " + x for x in limits)
    status = "partial" if uncertainty else "complete"
    result_status(result, contract, status == "complete")
    # Validate again after honest status normalization, since enum constraints may reject partial.
    final_errors, _ = validate_contract(contract, result)
    for error in final_errors:
        if error not in errors:
            errors.append(error)
            uncertainty.append(error)
    if errors:
        status = "partial"
    if "uncertainty" not in names and not strict:
        result["uncertainty"] = uncertainty
    save(out / "audit.json", {"case_id": case["case_id"], "status": status, "uncertainty": uncertainty,
         "contract_errors": errors, "contract_validation_limits": limits, "build_evidence": state["attempts"],
         "file_changes": changes, "patch_records": read(out / "changes.json"), "agent_attestation": review,
         "sources": review.get("sources", []), "original_contract": contract, "final_manifest": current})
    save(out / "result.json", result)
    return {"status": status, "uncertainty": uncertainty}, 0 if status == "complete" else 2


def validate_package(args):
    root = Path(args.path)
    files, errors = inventory(root), []
    if len(files) > 50 or sum(x["bytes"] for x in files) > 2_000_000:
        errors.append("Package count/size exceeded")
    for item in files:
        if item["bytes"] > 500_000:
            errors.append(item["file"] + ": oversized")
        try:
            text = (root / item["file"]).read_text(encoding="utf-8")
            if "\x00" in text:
                errors.append(item["file"] + ": binary data")
        except UnicodeError:
            errors.append(item["file"] + ": not UTF-8 text")
    front = re.match(r"\A---\n(.*?)\n---\n", (root / "SKILL.md").read_text(encoding="utf-8"), re.S)
    if not front or not re.search(r"(?m)^name: [a-z0-9-]{1,64}$", front[1]) or not re.search(r"(?m)^description: .+", front[1]):
        errors.append("Missing valid name/description frontmatter")
    return {"files": len(files), "bytes": sum(x["bytes"] for x in files), "errors": errors}, 1 if errors else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("init")
    for key in ["case", "task", "project", "output"]:
        p.add_argument("--" + key, required=True)
    p.add_argument("--main")
    for action in ["check", "patch", "build", "finalize"]:
        p = sub.add_parser(action)
        p.add_argument("--output", required=True)
        if action == "patch":
            p.add_argument("--spec", required=True)
        if action == "build":
            p.add_argument("--backend", choices=["latexmk", "tectonic"], default="latexmk")
            p.add_argument("--engine", choices=["pdflatex", "xelatex", "lualatex"], default="pdflatex")
            p.add_argument("--timeout", type=int, choices=range(1, 601), default=180, metavar="SECONDS")
            p.add_argument("--allow-network", action="store_true")
            p.add_argument("--bundle")
        if action == "finalize":
            p.add_argument("--fields")
            p.add_argument("--review")
    p = sub.add_parser("validate-package")
    p.add_argument("--path", required=True)
    args = parser.parse_args(argv)
    try:
        result, code = globals()[args.action.replace("-", "_")](args)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        result, code = {"status": "failed", "error": str(exc)}, 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
