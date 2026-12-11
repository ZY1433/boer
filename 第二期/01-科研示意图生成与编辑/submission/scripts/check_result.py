"""Check case identity, contract fields and named artifacts before handoff."""
import argparse
import sys
from pathlib import Path

from sources import input_path, read_json


def check_artifacts(result, root, declared=(), published=None):
    """Open output references in the result itself, including nested artifact records."""
    path_keys = {"svg", "pdf", "png", "editable_file", "editable_source", "editable",
                 "preview", "print", "output_file", "output_path"}
    containers = {"products", "artifacts", "outputs", "files", "figure", "figures", "deliverables"}

    def visit(value, key="", inside=False):
        if isinstance(value, dict):
            for name, item in value.items():
                visit(item, name, inside or key in containers)
        elif isinstance(value, list):
            for item in value:
                visit(item, key, inside)
        elif isinstance(value, str):
            bare_path = bool(Path(value).suffix) and "\n" not in value and not value.endswith(".")
            if (key in path_keys or key in declared or key in containers and bare_path
                    or inside and key in {"file", "path", "filename", "relative_path", "provenance", "recipe", "export"}):
                path = input_path(root, value)
                roles = {"svg":"svg", "pdf":"pdf", "png":"png", "editable_file":"svg"}
                if published and key in roles and path != published[roles[key]]:
                    raise ValueError(f"{key} does not reference the published {roles[key]} file: {value}")
                with path.open("rb") as stream:
                    if not stream.read(1):
                        raise ValueError(f"empty result artifact: {value}")
    visit(result)


def field_names(items):
    if isinstance(items, dict):
        return set(items)
    if isinstance(items, list):
        names = [i.get("name") if isinstance(i, dict) else i for i in items]
        if all(isinstance(name, str) and name for name in names):
            return set(names)
    raise ValueError("expected contract field names or named descriptors")


def check_template(template, actual, location):
    if not isinstance(actual, dict):
        raise ValueError(f"{location}: expected an object")
    for name, value in template.items():
        if name not in actual:
            raise ValueError(f"{location}: missing {name}")
        if isinstance(value, dict) and "type" in value:
            validate_schema(actual[name], value)
        elif isinstance(value, dict):
            check_template(value, actual[name], f"{location}.{name}")


def validate_schema(value, schema):
    try:
        import jsonschema
    except ImportError as exc:
        raise ValueError("JSON Schema validation requires jsonschema") from exc
    try:
        jsonschema.validate(value, schema)
    except (jsonschema.ValidationError, jsonschema.SchemaError) as exc:
        raise ValueError(f"contract violation at {list(exc.path)}: {exc.message}") from exc


def check(case, result):
    if result["case_id"] != case["case_id"]:
        raise ValueError("case_id mismatch")
    contract = case["output_contract"]
    if isinstance(contract, dict) and ("properties" in contract or "$schema" in contract or contract.get("type") == "object"):
        validate_schema(result, contract)
        return
    if isinstance(contract, list):
        keys = field_names(contract)
    elif isinstance(contract, dict) and ({"fields", "required", "required_fields"} & contract.keys()):
        fields = contract.get("fields", {})
        required = contract.get("required_fields", contract.get("required"))
        keys = field_names(fields if required is None else required)
        if isinstance(fields, list):
            fields = {f["name"]: f for f in fields if isinstance(f, dict) and "name" in f}
        for name, descriptor in fields.items():
            if name in result and isinstance(descriptor, dict) and "type" in descriptor:
                schema = dict(descriptor)
                schema.pop("name", None)
                if isinstance(schema.get("required"), bool):
                    schema.pop("required")
                validate_schema(result[name], schema)
    elif isinstance(contract, dict):
        check_template(contract, result, "result")
        return
    else:
        raise ValueError("inspect this output_contract structure and validate its fields directly")
    missing = set(keys) - result.keys()
    if missing:
        raise ValueError(f"missing contract fields: {sorted(missing)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("result", type=Path)
    parser.add_argument("artifacts", nargs="+", help="actual paths relative to result.json")
    args = parser.parse_args()
    case, result = read_json(args.case), read_json(args.result)
    check(case, result)
    check_artifacts(result, args.result.parent)
    for name in args.artifacts:
        if not input_path(args.result.parent, name).stat().st_size:
            raise ValueError(f"empty artifact: {name}")
    print(f"Case identity, contract fields and {len(args.artifacts)} named files checked.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, TypeError) as exc:
        sys.exit(f"result check: {exc}")
