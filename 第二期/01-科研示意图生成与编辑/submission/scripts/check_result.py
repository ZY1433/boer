"""Check case identity, contract fields and named artifacts before handoff."""
import argparse
import sys
from pathlib import Path

from sources import input_path, read_json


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
        keys = contract.get("properties", {}).keys()
    elif isinstance(contract, list) and all(isinstance(item, str) for item in contract):
        keys = contract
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
