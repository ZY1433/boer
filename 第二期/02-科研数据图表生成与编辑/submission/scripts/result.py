"""Install the agent-authored case result after checking contract keys and actual files."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from bundle import verify_bundle


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def field_names(contract):
    if isinstance(contract, list):
        names = [v.get("name", v.get("field")) if isinstance(v, dict) else v for v in contract]
        if any(not isinstance(name, str) for name in names):
            raise ValueError("Read the original field definitions and supply --fields with the reviewed names")
        return set(names)
    if isinstance(contract, dict):
        names = set()
        for key in ("required", "required_fields", "fields", "properties"):
            if key in contract:
                value = contract[key]
                names.update(value.keys() if isinstance(value, dict) else field_names(value))
        if names:
            return names
        if "type" not in contract and "$schema" not in contract:
            return set(contract)
    raise ValueError("Read the original output_contract and pass its field names via --fields")


def output_references(draft):
    """Only inspect explicit output collections. Source references need not live under /app/output."""
    for key in ("files", "output_files", "artifacts"):
        entries = draft.get(key, [])
        if isinstance(entries, dict) and "path" not in entries:
            entries = list(entries.values())
        if not isinstance(entries, list):
            entries = [entries]
        for item in entries:
            if isinstance(item, dict):
                if item.get("status") in ("missing", "failed", "unavailable", "not_applicable"):
                    continue
                item = item.get("path")
            if isinstance(item, str) and item.strip() and "://" not in item:
                yield item


def install(case_path, draft_path, out, files, fields=None):
    case, draft = read(case_path), read(draft_path)
    if not isinstance(draft, dict) or draft.get("case_id") != case["case_id"]:
        raise ValueError("case_id must match the input")
    contract = case["output_contract"]
    if isinstance(contract, dict):
        contract = contract.get("json_schema", contract.get("schema", contract))
    if isinstance(contract, dict) and any(k in contract for k in ("properties", "$schema", "oneOf", "allOf", "anyOf")):
        from jsonschema import validators
        from referencing import Registry
        validator = validators.validator_for(contract)
        validator.check_schema(contract)
        validator(contract, registry=Registry()).validate(draft)
        names = contract.get("required", [])
    else:
        try:
            names = field_names(contract)
        except ValueError:
            if not fields:
                raise
            names = fields
    missing = (set(names) | set(fields or [])) - draft.keys()
    if missing:
        raise ValueError("Missing original output fields: " + ", ".join(sorted(missing)))
    inspected = set()
    for name in dict.fromkeys([*files, *output_references(draft)]):
        path = (out / name).resolve()
        path.relative_to(out.resolve())
        if path.is_dir():
            verify_bundle(path, ["figure.svg", "figure.pdf", "figure.png"])
            inspected.add(path)
            continue
        if not path.is_file() or path.stat().st_size == 0:
            raise ValueError("Missing artifact: " + str(name))
        checks = path.parent / "checks.json"
        if checks.is_file() and path.parent not in inspected:
            verify_bundle(path.parent)
            inspected.add(path.parent)
    out.mkdir(parents=True, exist_ok=True)
    content = json.dumps(draft, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=out, delete=False) as tmp:
        tmp.write(content)
    os.replace(tmp.name, out / "result.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path)
    parser.add_argument("--case", type=Path, default=Path("/input/case.json"))
    parser.add_argument("--out", type=Path, default=Path("/app/output"))
    parser.add_argument("--artifact", action="append", default=[])
    parser.add_argument("--fields", nargs="+")
    args = parser.parse_args()
    install(args.case, args.draft, args.out, args.artifact, args.fields)
