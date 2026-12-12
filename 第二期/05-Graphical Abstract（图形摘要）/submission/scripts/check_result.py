"""Check case identity, contract fields and named artifacts before handoff."""
import argparse
import sys
from pathlib import Path

from sources import input_path, read_json


def descriptors(fields):
    if isinstance(fields, dict):
        return fields
    if not isinstance(fields, list):
        raise ValueError("expected named fields or descriptors in output_contract")
    indexed = {}
    for item in fields:
        name = item.get("name") if isinstance(item, dict) else item
        if not isinstance(name, str) or not name or name in indexed:
            raise ValueError(f"missing or duplicate field name: {name}")
        indexed[name] = item if isinstance(item, dict) else {}
    return indexed


def check(case, result, *, draft=False):
    if result.get("case_id") != case["case_id"]:
        raise ValueError("case_id mismatch")
    contract = case["output_contract"]
    if isinstance(contract, dict) and ("properties" in contract or "$schema" in contract):
        schema = contract
    else:
        spec = contract if isinstance(contract, dict) else {"fields":contract}
        required = spec.get("required_fields", spec.get("required"))
        fields = descriptors(spec.get("fields", spec if required is None else required))
        properties = {}
        defaults = []
        for name, desc in fields.items():
            desc = dict(desc) if isinstance(desc, dict) else {}
            if desc.get("required") is not False:
                defaults.append(name)
            if isinstance(desc.get("required"),bool):
                del desc["required"]
            if "type" in desc or "enum" in desc or "properties" in desc:
                properties[name] = desc
        schema = {"type":"object", "properties":properties,
                  "required":defaults if required is None else list(descriptors(required))}
    missing = set(schema.get("required", [])) - result.keys()
    if missing:
        raise ValueError(f"missing contract fields: {sorted(missing)}")
    if draft or not schema.get("properties") and set(schema) <= {"type","properties","required"}:
        return
    try:
        import jsonschema
    except ImportError as exc:
        raise ValueError("JSON Schema validation requires jsonschema") from exc
    try:
        jsonschema.validate(result, schema)
    except (jsonschema.ValidationError, jsonschema.SchemaError) as exc:
        raise ValueError(f"output_contract {exc.json_path}: {exc.message}") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("result", type=Path)
    parser.add_argument("artifacts", nargs="+", help="actual paths relative to result.json")
    args = parser.parse_args()
    check(read_json(args.case), read_json(args.result))
    for name in args.artifacts:
        if not input_path(args.result.parent, name).stat().st_size:
            raise ValueError(f"empty artifact: {name}")
    print(f"Case identity, contract fields and {len(args.artifacts)} named files checked.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, TypeError) as exc:
        sys.exit(f"result check: {exc}")
