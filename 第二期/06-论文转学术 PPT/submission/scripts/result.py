"""Install the agent-authored case result after checking contract keys and actual files."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile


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


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


PRODUCTS = {"presentation.pptx", "presentation.pdf", "evidence.json", "outline.json", "render.json", "rehearsal.json"}


def product_refs(item):
    if isinstance(item, dict):
        for child in item.values():
            yield from product_refs(child)
    elif isinstance(item, list):
        for child in item:
            yield from product_refs(child)
    elif isinstance(item, str) and Path(item).name in PRODUCTS:
        yield item


def verify_products(out, files, draft, case_path):
    """Follow references in the final answer as well as explicit CLI attachments."""
    complete = str(draft.get("status", "")).casefold() in {"complete", "completed", "success", "ok", "done"}
    folders = set()
    for name in (*files, *product_refs(draft)):
        path = (out / name).resolve()
        path.relative_to(out.resolve())
        if not path.is_file() or path.stat().st_size == 0:
            raise ValueError("Missing artifact: " + str(name))
        if path.name in PRODUCTS:
            folders.add(path.parent)
    if len(folders) > 1:
        raise ValueError("Artifacts refer to more than one revision")
    if complete and not folders:
        raise ValueError("Complete results need verified presentation artifacts")
    for folder in folders:
        mapping = folder/"evidence.json"
        evidence = read(mapping)
        if evidence["case_id"] != draft["case_id"]:
            raise ValueError("Presentation case_id differs from the input")
        if evidence.get("case_sha256") and evidence["case_sha256"] != sha256(case_path):
            raise ValueError("Case constraints changed since preparation")
        outline = folder/"outline.json"
        if not outline.is_file() or sha256(outline) != evidence["outline_sha256"]:
            raise ValueError("Missing or mismatched outline revision")
        if evidence.get("rehearsal_sha256") and sha256(folder/"rehearsal.json") != evidence["rehearsal_sha256"]:
            raise ValueError("Mismatched rehearsal revision")
        deck = folder/"presentation.pptx"
        if sha256(deck) != evidence["deck_sha256"]:
            raise ValueError("Artifact changed after verification: " + str(deck))
        manifest, pdf = folder/"render.json", folder/"presentation.pdf"
        if not manifest.exists() and not complete and not pdf.exists():
            continue
        if not manifest.exists():
            raise ValueError("Missing render.json; save a partial result or export this revision first")
        report = read(manifest)
        if (report["case_id"] != draft["case_id"] or report["deck_sha256"] != evidence["deck_sha256"]
                or report["evidence_sha256"] != sha256(mapping)):
            raise ValueError("Preview belongs to another case, deck or evidence revision")
        if complete and (report["status"] != "render_checked" or report.get("issues")):
            raise ValueError("Export has unresolved issues; correct them or record a partial result")
        if complete or pdf.exists() or report.get("pdf_sha256"):
            if not pdf.is_file() or sha256(pdf) != report.get("pdf_sha256"):
                raise ValueError("Artifact missing or changed after verification: " + str(pdf))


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
    verify_products(out, files, draft, case_path)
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
