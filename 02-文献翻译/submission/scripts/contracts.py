"""Conservative output-contract projection; unknown fields never get invented values."""
import copy
import math


def complete_required(schema):
    schema = copy.deepcopy(schema)
    if isinstance(schema, bool):
        return schema
    if not isinstance(schema, dict):
        raise ValueError("Schema nodes must be objects or booleans")
    if schema.get("type") == "object" or "properties" in schema or "required" in schema:
        schema.setdefault("type", "object")
        schema.setdefault("properties", {})
        for name in schema.get("required", []):
            schema["properties"].setdefault(name, {})
        schema["properties"] = {k: complete_required(v) for k, v in schema["properties"].items()}
    if isinstance(schema.get("items"), (dict, bool)):
        schema["items"] = complete_required(schema["items"])
    return schema


def schema_for(contract):
    if contract is False:
        raise ValueError("A false output_contract forbids every result; inspect the original contract")
    if contract is True:
        return {"type": "object", "properties": {}}
    if not contract:
        return {"type": "object", "properties": {}}
    if isinstance(contract, list):
        fields = contract
    elif isinstance(contract, dict):
        if "properties" in contract or contract.get("type") == "object" or isinstance(contract.get("required"), list):
            return complete_required(contract)
        if "fields" in contract:
            fields = contract["fields"]
        elif "required_fields" in contract:
            fields = contract["required_fields"]
        else:
            fields = contract
    else:
        raise ValueError("Unrecognized output_contract; provide --contract-schema after reading the original")
    props = {}
    if isinstance(fields, list):
        for field in fields:
            if isinstance(field, str):
                props[field] = {}
            elif isinstance(field, dict) and isinstance(field.get("name"), str):
                props[field["name"]] = {k: v for k, v in field.items() if k != "name"}
            else:
                raise ValueError("Contract field list requires names or named descriptors")
    elif isinstance(fields, dict):
        props = {k: v if isinstance(v, dict) else {"description": str(v)} for k, v in fields.items()}
    else:
        raise ValueError("Invalid contract fields")
    return {"type": "object", "properties": props, "required": list(props)}


def pointer_get(obj, pointer):
    if pointer == "":
        return copy.deepcopy(obj)
    if not pointer.startswith("/"):
        raise ValueError("JSON pointers must start with /")
    for token in pointer[1:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        obj = obj[int(token)] if isinstance(obj, list) else obj[token]
    return copy.deepcopy(obj)


def pointer_token(token):
    return token.replace("~", "~0").replace("/", "~1")


def project(schema, canonical, supplied=None, mapping=None):
    """Preserve exact contract field names, allow explicit nested mapping."""
    supplied, mapping, missing = supplied or {}, mapping or {}, []
    if "" in mapping:
        raise ValueError("Map individual contract fields; whole-document mapping is not supported")
    absent = object()

    def visit(node, path, local):
        root_name = path.split("/")[1].replace("~1", "/").replace("~0", "~") if path else None
        authoritative = root_name in canonical if root_name is not None else False
        if authoritative and path.count("/") == 1:
            # Supplemental values and remapping must not overwrite observed status/evidence.
            local = canonical[root_name]
        if path in mapping and not authoritative:
            return pointer_get(canonical, mapping[path])
        if isinstance(node, bool):
            if local is not absent:
                return copy.deepcopy(local)
            missing.append(path)
            return None
        if local is not absent:
            if not isinstance(local, dict) or "properties" not in node:
                return copy.deepcopy(local)
        if node.get("type") == "object" or "properties" in node:
            out = {}
            for name, child in node.get("properties", {}).items():
                if child is False and name not in node.get("required", []) and not (
                        isinstance(local, dict) and name in local):
                    continue
                child_path = path + "/" + pointer_token(name)
                value = local.get(name, absent) if isinstance(local, dict) else absent
                if value is absent and not path and name in canonical:
                    value = canonical[name]
                out[name] = visit(child, child_path, value)
            if isinstance(local, dict):
                for key, value in local.items():
                    if key not in out:
                        out[key] = copy.deepcopy(canonical[key] if not path and key in canonical else value)
            return out
        if local is not absent:
            return copy.deepcopy(local)
        missing.append(path)
        return None

    result = visit(schema, "", supplied)
    if not isinstance(result, dict):
        raise ValueError("The final result contract must describe an object")
    result["case_id"] = canonical["case_id"]
    return result, missing


def json_equal(left, right):
    """JSON equality keeps booleans distinct from numbers, including nested values."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(json_equal(left[k], right[k]) for k in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(json_equal(a, b) for a, b in zip(left, right))
    return left == right


def json_errors(value, path):
    if isinstance(value, float) and not math.isfinite(value):
        return [f"{path or '/'}: non-finite number is not valid JSON"]
    if isinstance(value, dict):
        return [error for key, item in value.items() for error in json_errors(item, path + "/" + pointer_token(key))]
    if isinstance(value, list):
        return [error for i, item in enumerate(value) for error in json_errors(item, f"{path}/{i}")]
    return []


def validate(value, schema, path=""):
    return json_errors(value, path) + _validate(value, schema, path)


def _validate(value, schema, path=""):
    """Validate supported JSON Schema subset, report rather than ignore advanced keywords."""
    if isinstance(schema, bool):
        return [] if schema else [f"{path or '/'}: false schema rejects every value"]
    if not isinstance(schema, dict):
        return [f"{path or '/'}: schema must be an object or boolean"]
    errors = []
    supported = {"type", "properties", "required", "items", "enum", "const", "description", "title",
                 "additionalProperties", "minItems", "maxItems", "minLength", "maxLength", "$schema",
                 "default", "examples", "name", "minimum", "maximum"}
    for key in schema:
        if key not in supported:
            errors.append(f"{path or '/'}: unsupported schema keyword {key}; validate with an available full validator")
    types = {"object": dict, "array": list, "string": str, "boolean": bool,
             "integer": int, "number": (int, float), "null": type(None)}
    expected = schema.get("type")
    if expected:
        choices = expected if isinstance(expected, list) else [expected]
        ok = any(t in types and (isinstance(value, types[t]) or
                 (t == "integer" and isinstance(value, float) and math.isfinite(value) and value.is_integer())) and not
                 (t in ("integer", "number") and isinstance(value, bool)) for t in choices)
        if not ok:
            return errors + [f"{path or '/'}: expected {expected}, got {type(value).__name__}"]
    if "enum" in schema and not any(json_equal(value, candidate) for candidate in schema["enum"]):
        errors.append(f"{path}: value not in enum")
    if "const" in schema and not json_equal(value, schema["const"]):
        errors.append(f"{path}: value differs from const")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}/{key}: missing required field")
        for key, item in value.items():
            if key in schema.get("properties", {}):
                errors.extend(_validate(item, schema["properties"][key], path + "/" + pointer_token(key)))
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}/{key}: additional field not allowed")
            elif isinstance(schema.get("additionalProperties"), dict):
                errors.extend(_validate(item, schema["additionalProperties"], path + "/" + pointer_token(key)))
    if isinstance(value, list):
        for i, item in enumerate(value):
            errors.extend(_validate(item, schema.get("items", {}), f"{path}/{i}"))
        for key, compare in (("minItems", lambda a, b: a < b), ("maxItems", lambda a, b: a > b)):
            if key in schema and compare(len(value), schema[key]):
                errors.append(f"{path}: {key} violated")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", float("inf")):
            errors.append(f"{path}: string length outside bounds")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value < schema.get("minimum", -float("inf")) or value > schema.get("maximum", float("inf")):
            errors.append(f"{path}: numeric bound violated")
    return errors
