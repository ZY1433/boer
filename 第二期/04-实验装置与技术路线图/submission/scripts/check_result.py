"""Check case identity, contract fields and named artifacts before handoff."""
import argparse
import sys
from pathlib import Path

from sources import input_path, read_json


def field_names(items):
    if isinstance(items, dict):
        return set(items)
    if not isinstance(items, list):
        raise ValueError("inspect unsupported field declaration")
    names = set()
    for item in items:
        if isinstance(item, str):
            names.add(item)
        elif isinstance(item, dict):
            key = item.get("name") or item.get("field") or item.get("key")
            if not isinstance(key, str):
                raise ValueError("missing contract field name")
            names.add(key)
        else:
            raise ValueError("unrecognized contract field")
    return names


def check(case, result):
    if result["case_id"] != case["case_id"]:
        raise ValueError("case_id mismatch")
    contract = case["output_contract"]
    if isinstance(contract, dict) and ("properties" in contract or "$schema" in contract):
        try:
            import jsonschema
        except ImportError:
            raise ValueError("install jsonschema or validate the supplied JSON Schema with an available validator")
        jsonschema.validate(result, contract)
        keys = contract.get("required", [])
    elif isinstance(contract, list):
        keys = field_names(contract)
    elif isinstance(contract, dict) and ({"fields", "required", "required_fields"} & contract.keys()):
        keys = set().union(*(field_names(contract[k]) for k in ("fields","required","required_fields") if k in contract))
    elif isinstance(contract, dict) and not ({"fields", "required", "required_fields"} & contract.keys()):
        keys = contract.keys()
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
