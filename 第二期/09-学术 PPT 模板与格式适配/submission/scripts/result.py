"""Install the agent-authored case result after checking contract keys and actual files."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def is_schema(contract):
    return isinstance(contract, dict) and (
        (contract.get("type") == "object" and not {"fields", "required_fields"}.intersection(contract)) or
        any(k in contract for k in ("properties", "$schema", "$ref", "oneOf", "allOf", "anyOf")))


def page_map(mapping, rendered, prefix):
    reviews = {p["slide"]: p for p in rendered.get("pages", [])}
    rows = []
    for page in mapping["pages"]:
        slide = page["slide"]
        locators = []
        for key in page["evidence"]:
            entry = mapping["evidence"][key]
            locators.append({"ref": key, "file": Path(mapping["sources"][entry["source"]]["path"]).name,
                             **{k: entry[k] for k in ("source","unit","at","through","label","quote","crop",
                                                       "visual_observation","column","cell_box","pdf_block","check") if k in entry},
                             **({"cell_context": entry["cell_context"]} if entry.get("cell_context") else {})})
        row = {"slide": slide, "claim": page["claim"]["text"], "claim_refs": page["claim"]["refs"],
               "role": page.get("role"), "seconds": page["seconds"], "layout": page["layout"],
               "locators": locators, "notes_issues": page["notes_issues"]}
        adjusted = [{"shape_id":obj["shape_id"], **obj["font_change"]} for obj in page["objects"] if "font_change" in obj]
        if adjusted:
            row["font_changes"] = adjusted
        chart_checks = [{"shape_id": obj["shape_id"], **obj["chart_review"]}
                        for obj in page["objects"] if "chart_review" in obj]
        if chart_checks:
            row["chart_checks"] = chart_checks
        table_checks = [{"shape_id":obj["shape_id"], **obj["table_review"]}
                        for obj in page["objects"] if "table_review" in obj]
        if table_checks:
            row["table_checks"] = table_checks
        if slide in reviews:
            row.update(preview=prefix+reviews[slide]["preview"], render_issues=reviews[slide]["issues"])
        rows.append(row)
    return rows


def shape_for_schema(value, spec):
    if not isinstance(spec, dict):
        return value
    if isinstance(value, list):
        return [shape_for_schema(v, spec.get("items")) for v in value]
    if isinstance(value, dict):
        properties = spec.get("properties", {})
        # Leave unions, references and patterns for the real JSON Schema validator.
        closed = spec.get("additionalProperties") is False and not spec.get("patternProperties")
        shaped = {}
        for key, v in value.items():
            if closed and key not in properties:
                continue
            field = properties.get(key)
            typ = field.get("type") if isinstance(field, dict) else None
            if v is None and typ and "null" not in typ and key not in spec.get("required", []):
                continue
            shaped[key] = shape_for_schema(v, field)
        return shaped
    return value


def bind_draft(value, facts):
    """A draft may point at measured facts with a JSON Pointer, including the current revision's paths."""
    if isinstance(value, dict) and set(value) == {"$run"}:
        pointer = value["$run"]
        if not isinstance(pointer, str) or not pointer.startswith("/"):
            raise ValueError("a $run reference needs an absolute JSON Pointer")
        item = facts
        for raw in pointer[1:].split("/"):
            key = raw.replace("~1", "/").replace("~0", "~")
            if isinstance(item, dict):
                item = item.get(key)
            elif isinstance(item, list) and key.isdecimal() and int(key) < len(item):
                item = item[int(key)]
            else:
                return None
        return item
    if isinstance(value, dict):
        return {k: bind_draft(v, facts) for k,v in value.items()}
    if isinstance(value, list):
        return [bind_draft(v, facts) for v in value]
    return value


def case_view(facts, schema, authored):
    bound = bind_draft(authored, facts)
    values = {**bound, **facts}
    props = schema.get("properties", {}) if is_schema(schema) else {}
    def wants(key, typ):
        spec = props.get(key, {})
        if not isinstance(spec, dict):
            return False
        expected = spec.get("type")
        return expected == typ or (isinstance(expected, list) and typ in expected) or (
            expected is None and ("properties" if typ == "object" else "items") in spec)
    if wants("main_result", "object"):
        extra = authored.get("main_result", {})
        values["main_result"] = {**(bind_draft(extra, facts) if isinstance(extra, dict) and "$run" not in extra else {}),
                                 "pptx": facts.get("main_result"), "pdf": facts.get("pdf")}
    if wants("sources", "array"):
        items = props["sources"].get("items")
        paths_only = isinstance(items, dict) and items.get("type") == "string"
        values["sources"] = [s["path"] if paths_only else {**s, "id": sid}
                             for sid,s in facts.get("sources", {}).items()]
    status_spec = props.get("status", {})
    allowed = status_spec.get("enum", []) if isinstance(status_spec, dict) else []
    if allowed and facts["status"] not in allowed:
        equivalents = ("complete","completed") if facts["status"] == "render_checked" else ("partial","incomplete")
        values["status"] = next((s for s in equivalents if s in allowed), facts["status"])
    # Explicit bindings let a case use its own structure, e.g. evidence as a nested
    # object. Run state and case identity always come from the verified execution.
    for key in authored:
        if key not in {"case_id","status"} and bound[key] != authored[key]:
            values[key] = bound[key]
    return shape_for_schema(values, schema) if is_schema(schema) else values


def field_names(contract):
    if is_schema(contract):
        return set(contract.get("required", []))
    if isinstance(contract, list):
        names = [v.get("name", v.get("field")) if isinstance(v, dict) else v for v in contract]
        if any(not isinstance(name, str) for name in names):
            raise ValueError("Read the original field definitions and supply --fields with the reviewed names")
        return set(names)
    if isinstance(contract, dict):
        for key in ("required_fields","required"):
            if key in contract:
                value = contract[key]
                return set(value) if isinstance(value,dict) else field_names(value)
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


def output_schema(contract):
    if not isinstance(contract,dict):
        return contract
    raw = contract.get("json_schema",contract.get("schema",contract))
    if not isinstance(raw,dict) or is_schema(raw) or not isinstance(raw.get("fields"),dict):
        return raw
    properties = {}
    required = field_names(raw)
    for name, description in raw["fields"].items():
        spec = {}
        if isinstance(description,dict):
            spec = dict(description)
            if isinstance(spec.get("required"), bool):
                if not spec.pop("required") and not {"required","required_fields"}.intersection(raw):
                    required.discard(name)
        elif isinstance(description,str) and description in {"string","number","integer","object","array","boolean","null"}:
            spec = {"type":description}
        properties[name] = spec
    schema = {"type":"object","properties":properties,"required":sorted(required)}
    if "additionalProperties" in raw:
        schema["additionalProperties"] = raw["additionalProperties"]
    return schema


def install(case_path, draft_path, out, files, fields=None, *, publish=True):
    case, draft = read(case_path), read(draft_path)
    if not isinstance(draft, dict) or draft.get("case_id") != case["case_id"]:
        raise ValueError("case_id must match the input")
    contract = output_schema(case["output_contract"])
    if is_schema(contract):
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
    for name in files:
        path = (out / name).resolve()
        path.relative_to(out.resolve())
        if not path.is_file() or path.stat().st_size == 0:
            raise ValueError("Missing artifact: " + str(name))
        if path.name in {"presentation.pptx", "presentation.pdf"}:
            editable = path.suffix == ".pptx"
            manifest = path.parent / ("evidence.json" if editable else "render.json")
            expected = read(manifest)["deck_sha256" if editable else "pdf_sha256"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise ValueError("Artifact changed after verification: " + str(name))
            if not editable:
                deck = path.parent / "presentation.pptx"
                if hashlib.sha256(deck.read_bytes()).hexdigest() != read(manifest)["deck_sha256"]:
                    raise ValueError("PDF belongs to a different editable revision")
    if not publish:
        return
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
