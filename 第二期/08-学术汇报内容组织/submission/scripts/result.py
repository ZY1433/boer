"""Install the agent-authored case result after checking contract keys and actual files."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


REVISION_FILES = {"presentation.pptx", "presentation.pdf", "render.json", "evidence.json", "rehearsal.md"}


def check_pairing(paths):
    """A generated companion must belong to a deck in the same delivery group."""
    decks = {p.parent for p in paths if p.name == "presentation.pptx"}
    if decks:
        for path in paths:
            if path.parent not in decks:
                raise ValueError(f"{path.name} belongs to a different revision: {path.parent.name}")


def revision_links(value, complete_root=None):
    """Also validate generated paths in nested result fields, even if omitted from --artifact."""
    if isinstance(value, (dict, list)):
        items = value.values() if isinstance(value, dict) else value
        links = [link for item in items for link in revision_links(item, complete_root)]
        # Check each audience separately before merging a multi-deck result.
        if complete_root is not None and isinstance(value, dict):
            check_pairing([(complete_root / name).resolve() for name in links])
        return links
    if isinstance(value, str) and not value.startswith(("http:", "https:")) and Path(value).name in REVISION_FILES:
        return [value]
    return []


def verify_file(path, expected):
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"missing or changed artifact: {path.name}")


def verify_revision(folder, case_id, complete, pdf_requested):
    mapping = read(folder/"evidence.json")
    if mapping["case_id"] != case_id:
        raise ValueError(f"{folder.name}: slide evidence belongs to another case_id")
    verify_file(folder/"presentation.pptx", mapping["deck_sha256"])
    if not complete and not pdf_requested:
        return
    if not (folder/"render.json").is_file():
        raise ValueError("render.json missing; export first or report the incomplete delivery")
    report = read(folder/"render.json")
    if report.get("case_id") != case_id or report["deck_sha256"] != mapping["deck_sha256"]:
        raise ValueError("render belongs to a different case or editable revision")
    if complete and (report["status"] != "render_checked" or report["issues"]):
        raise ValueError(f"unresolved export ({report['status']}); correct it or report a partial result")
    verify_file(folder/"evidence.json", report["evidence_sha256"])
    verify_file(folder/"rehearsal.md", report["rehearsal_sha256"])
    verify_file(folder/"presentation.pdf", report.get("pdf_sha256"))
    if complete:
        if len(report["pages"]) != len(mapping["pages"]):
            raise ValueError("preview count differs from the slide count")
        for i, page in enumerate(report["pages"], 1):
            if page["slide"] != i or page["preview"] != f"previews/slide-{i:02}.png" or page["issues"]:
                raise ValueError(f"invalid preview record for slide {i}")
            verify_file(folder/page["preview"], page["preview_sha256"])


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
    complete = str(draft.get("status", "")).casefold() in {"complete", "completed", "success", "ok", "已完成"}
    revisions = {}
    for name in dict.fromkeys([*files, *revision_links(draft, out if complete else None)]):
        path = (out / name).resolve()
        path.relative_to(out.resolve())
        if not path.is_file() or path.stat().st_size == 0:
            raise ValueError("Missing artifact: " + str(name))
        if path.name in REVISION_FILES:
            revisions.setdefault(path.parent, set()).add(path.name)
    if complete and not files and not revisions:
        raise ValueError("a completed result needs verified artifacts")
    if complete:
        check_pairing([folder / name for folder, names in revisions.items() for name in names])
    for folder, names in revisions.items():
        verify_revision(folder, case["case_id"], complete, "presentation.pdf" in names)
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
