"""Validate the case-specific result and referenced render before publishing result.json."""
import argparse
from pathlib import Path, PureWindowsPath
import sys

from evidence import digest, read_json, write_json

JSON_TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}


def schema_for(contract):
    if isinstance(contract, dict):
        for key in ("json_schema", "schema"):
            if isinstance(contract.get(key), dict):
                return schema_for(contract[key])
        if any(k in contract for k in ("properties", "$schema", "anyOf", "allOf", "oneOf")) or contract.get("type") == "object":
            return contract
        fields = contract.get("fields", contract.get("required_fields", contract.get("required", contract)))
    else:
        fields = contract
    if isinstance(fields, list):
        props = {}
        required_fields = []
        for field in fields:
            if isinstance(field, str):
                props[field] = {}
                required_fields.append(field)
            elif isinstance(field, dict) and isinstance(field.get("name"), str):
                props[field["name"]] = {k:v for k,v in field.items() if k not in ("name", "required")}
                if field.get("required", True):
                    required_fields.append(field["name"])
            else:
                raise ValueError("inspect unsupported output_contract field descriptor")
    elif isinstance(fields, dict):
        props = {}
        required_fields = []
        for key, spec in fields.items():
            if not isinstance(spec, dict) or spec.get("required", True) is not False:
                required_fields.append(key)
            if isinstance(spec, dict):
                props[key] = dict(spec)
                if isinstance(spec.get("required"), bool):
                    del props[key]["required"]
            elif isinstance(spec, str) and spec in JSON_TYPES:
                props[key] = {"type":spec}
            else:
                props[key] = {}
    else:
        raise ValueError("inspect output_contract manually; unrecognized contract format")
    required = required_fields
    if isinstance(contract, dict) and ("fields" in contract or "required_fields" in contract):
        required = contract.get("required", required_fields)
    return {"type":"object", "properties":props, "required":required}


def artifact_path(root, name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("empty artifact path")
    relative = name.replace("\\", "/")
    if PureWindowsPath(relative).drive or relative.startswith("/") or ".." in Path(relative).parts:
        raise ValueError(f"invalid relative artifact path: {name}")
    path = (root/relative).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"missing or empty artifact: {name}")
    return path


def output_references(value, field="", in_outputs=False):
    """Read output paths without treating citations or input filenames as deliverables."""
    if field in {"sources", "source_files", "evidence", "inputs", "references", "changes", "original"}:
        return
    if field.startswith(("input_", "original_", "reference_")):
        return
    in_outputs = in_outputs or field in {"outputs", "artifacts", "deliverables", "exports", "files",
                                         "figures", "figure", "editable_source", "preview"}
    if isinstance(value, dict):
        for name, item in value.items():
            yield from output_references(item, name.lower(), in_outputs)
    elif isinstance(value, list):
        for item in value:
            yield from output_references(item, field, in_outputs)
    elif isinstance(value, str):
        direct = field in {"svg", "pdf", "png", "source_svg"}
        path_field = field.endswith(("_path", "_file", "_svg", "_pdf", "_png"))
        if (direct or path_field or in_outputs) and field not in {"description", "notes", "caption", "title"}:
            if Path(value).suffix.lower() in {".svg", ".pdf", ".png", ".json", ".drawio", ".pptx"}:
                yield field, value


def verify_delivery(result, audit, folder, root):
    stage = audit.get("status")
    status = str(result.get("status", "")).strip().lower()
    partial = status in {"partial", "failed", "error", "incomplete", "blocked", "部分完成", "失败"}
    if (stage in {"failed", "partial"} or audit.get("error")) and not partial:
        raise ValueError("failed or partial artwork needs an explicit partial or failed result")
    if not audit["artifacts"] and not partial:
        raise ValueError("cannot complete a result without artifacts")
    for name in audit["artifacts"]:
        artifact_path(folder, name)
    hashes = {"figure.svg": audit.get("svg_sha256"),
              "figure.pdf": audit.get("export", {}).get("pdf_sha256"),
              "figure.png": audit.get("export", {}).get("png_sha256"),
              "model.json": audit.get("model_sha256")}
    for name, expected in hashes.items():
        if expected and digest(artifact_path(folder, name)) != expected:
            raise ValueError(f"{name} changed after audit; regenerate from the final revision")
    for field, name in output_references(result):
        path = artifact_path(root, name)
        suffix = path.suffix.lower()
        if field in {"svg", "pdf", "png"} and suffix != "."+field:
            raise ValueError(f"wrong file type for {field}: {name}")
        expected = hashes.get("figure"+suffix)
        main_field = field.removesuffix("_path").removesuffix("_file")
        if main_field in {"svg", "pdf", "png", "figure", "editable_source"} and expected and digest(path) != expected:
            raise ValueError(f"{field} points to a different revision: {name}")


def finish(case_path, draft_path, audit_path, target):
    from jsonschema import validators
    from referencing import Registry

    case, result, audit = map(read_json, (case_path, draft_path, audit_path))
    if result.get("case_id") != case["case_id"] or audit.get("case_id") != case["case_id"]:
        raise ValueError("case_id mismatch between case, result and artwork")
    schema = schema_for(case["output_contract"])
    validator = validators.validator_for(schema)
    validator.check_schema(schema)
    validator(schema, registry=Registry()).validate(result)
    if not audit_path.resolve().is_relative_to(target.parent.resolve()):
        raise ValueError("put final artwork and audit under output before finalizing")
    verify_delivery(result, audit, audit_path.parent, target.parent)
    write_json(target, result)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--case", type=Path, required=True)
    p.add_argument("--draft", type=Path, required=True)
    p.add_argument("--audit", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True, help="path to final result.json")
    args = p.parse_args()
    try:
        finish(args.case, args.draft, args.audit, args.output)
    except Exception as error:
        sys.exit(f"result validation failed: {error}")
    print(args.output)
