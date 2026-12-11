"""Validate the case-specific result and referenced render before publishing result.json."""
import argparse
from pathlib import Path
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
        for field in fields:
            if isinstance(field, str):
                props[field] = {}
            elif isinstance(field, dict) and isinstance(field.get("name"), str):
                props[field["name"]] = {k:v for k,v in field.items() if k not in ("name", "required")}
            else:
                raise ValueError("inspect unsupported output_contract field descriptor")
    elif isinstance(fields, dict):
        props = {}
        for key, spec in fields.items():
            if isinstance(spec, dict):
                props[key] = spec
            elif isinstance(spec, str) and spec in JSON_TYPES:
                props[key] = {"type":spec}
            else:
                props[key] = {}
    else:
        raise ValueError("inspect output_contract manually; unrecognized contract format")
    required = contract.get("required", list(props)) if isinstance(contract, dict) else list(props)
    return {"type":"object", "properties":props, "required":required}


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
    folder = audit_path.parent
    for name in audit["artifacts"]:
        if not (folder / name).is_file():
            raise ValueError(f"missing artifact {name}")
    hashes = {"figure.svg": audit.get("svg_sha256"),
              "figure.pdf": audit.get("export", {}).get("pdf_sha256"),
              "figure.png": audit.get("export", {}).get("png_sha256")}
    for name, expected in hashes.items():
        if expected and digest(folder / name) != expected:
            raise ValueError(f"{name} changed after audit; regenerate from the final revision")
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
