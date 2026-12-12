"""Check case identity, contract fields and named artifacts before handoff."""
import argparse
import sys
from pathlib import Path

from sources import input_path, read_json, write_json


TYPES = {"object":dict, "array":list, "string":str, "boolean":bool,
         "integer":int, "number":(int,float), "null":type(None)}
ALIASES = {"list":"array", "dict":"object", "str":"string", "bool":"boolean",
           "int":"integer", "float":"number"}


def declarations(items):
    if isinstance(items, dict):
        for key, value in items.items():
            yield key, value if isinstance(value,dict) else {"type":value}
        return
    if not isinstance(items, list):
        raise ValueError("inspect unsupported field declaration")
    for item in items:
        if isinstance(item, str):
            yield item, {}
        elif isinstance(item, dict):
            key = item.get("name") or item.get("field") or item.get("key")
            if not isinstance(key, str):
                raise ValueError("missing contract field name")
            yield key, item
        else:
            raise ValueError("unrecognized contract field")


def is_schema(contract):
    return isinstance(contract,dict) and ("properties" in contract or "$schema" in contract)


def contract_fields(contract):
    if is_schema(contract):
        return contract.get("properties",{}), set(contract.get("required",[]))
    sections = ("fields","required","required_fields")
    if isinstance(contract,dict) and any(k in contract for k in sections):
        groups = [(k,contract[k]) for k in sections if k in contract]
    else:
        groups = [("fields",contract)]
    fields, required = {}, set()
    for section, items in groups:
        for key, meta in declarations(items):
            fields.setdefault(key,{}).update(meta)
            if section != "fields" or meta.get("required") is not False:
                required.add(key)
    return fields, required


def declared_types(meta):
    if not isinstance(meta,dict):
        return []
    raw = meta.get("type")
    names = raw if isinstance(raw,list) else [raw]
    names = [ALIASES.get(name,name) for name in names if isinstance(name,str)]
    return [name for name in names if name in TYPES]


def compatible(value, types):
    return not types or any(isinstance(value,TYPES[t]) and
                            not (isinstance(value,bool) and t in ("integer","number")) for t in types)


def partial_fields(case, progress):
    """Keep the actual contract shape while leaving unknown observations unasserted."""
    contract = case.get("output_contract",[])
    fields, required = contract_fields(contract)
    closed = is_schema(contract) and contract.get("additionalProperties") is False
    result = {k:v for k,v in progress.items() if not closed or k in fields}
    pending = []
    for key in sorted(required | (result.keys() & fields.keys())):
        types = declared_types(fields.get(key))
        if key in result and compatible(result[key],types):
            continue
        kind = types[0] if types else None
        result[key] = {"array":[], "object":{}, "string":""}.get(kind)
        pending.append(key)
    result["case_id"] = case["case_id"]
    return result, pending


def initial_result(case):
    return partial_fields(case, {"case_id":case["case_id"], "status":"partial",
                                 "artifacts":{}, "uncertainty":[],
                                 "review":"awaiting case-specific review"})[0]


def check(case, result):
    if result["case_id"] != case["case_id"]:
        raise ValueError("case_id mismatch")
    contract = case["output_contract"]
    fields, keys = contract_fields(contract)
    missing = keys - result.keys()
    if missing:
        raise ValueError(f"missing contract fields: {sorted(missing)}")
    if is_schema(contract):
        try:
            import jsonschema
        except ImportError:
            raise ValueError("install jsonschema or validate the supplied JSON Schema with an available validator")
        try:
            jsonschema.validate(result, contract)
        except (jsonschema.ValidationError,jsonschema.SchemaError) as exc:
            raise ValueError(f"contract {exc.json_path}: {exc.message}") from exc
        return
    for key in result.keys() & fields.keys():
        types = declared_types(fields[key])
        if not compatible(result[key], types):
            raise ValueError(f"{key}: expected {types}, got {type(result[key]).__name__}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("result", type=Path)
    parser.add_argument("artifacts", nargs="*", help="actual paths relative to result.json")
    parser.add_argument("--init", action="store_true", help="reserve a fresh partial result before extraction")
    args = parser.parse_args()
    case = read_json(args.case)
    if args.init:
        if args.artifacts or args.result.exists():
            parser.error("initialization requires a new result path and no artifact arguments")
        args.result.parent.mkdir(parents=True,exist_ok=True)
        write_json(args.result,initial_result(case))
        return
    if not args.artifacts:
        parser.error("supply at least one actual artifact path")
    check(case, read_json(args.result))
    for name in args.artifacts:
        if not input_path(args.result.parent, name).stat().st_size:
            raise ValueError(f"empty artifact: {name}")
    print(f"Case identity, contract fields and {len(args.artifacts)} named files checked.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, TypeError) as exc:
        sys.exit(f"result check: {exc}")
