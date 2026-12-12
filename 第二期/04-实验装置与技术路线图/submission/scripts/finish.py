"""Merge an actual case review with the rendered artifacts and validate before replacing result.json."""
import argparse
import sys
from pathlib import Path

from check_result import check
from sources import digest, input_path, read_json, write_json


def verify_delivery(out, result, checkpoint):
    """Check the original files and any renamed copies referenced by the final review."""
    known = {}

    def validate(name, expected=None):
        if isinstance(name,dict):
            name = name.get("path")
        if not isinstance(name,str):
            return  # Custom structured fields are governed by the case contract.
        if Path(name).is_absolute() or Path(name).drive:
            raise ValueError(f"expected a relative delivery path: {name}")
        path = input_path(out,name)
        if not path.stat().st_size:
            raise ValueError(f"empty artifact: {name}")
        if expected:
            if path not in known:
                known[path] = digest(path)
            if known[path] != expected:
                raise ValueError(f"{name} changed or points to a different artifact; regenerate this version")

    hashes = dict(checkpoint.get("artifact_sha256",{}))
    for key, expected in hashes.items():
        validate(checkpoint["artifacts"][key],expected)
    exports = read_json(input_path(out,"exports/export-check.json"))
    if exports["status"] != "rendered":
        raise ValueError("resolve export issues before finalizing a rendered figure")
    hashes.update(editable_source=exports["svg_sha256"],pdf=exports["pdf_sha256"],png=exports["png_sha256"])
    validate("figure.svg",hashes["editable_source"])
    validate("exports/figure.pdf",hashes["pdf"])
    validate("exports/figure.png",hashes["png"])
    provenance = read_json(input_path(out,"provenance.json"))
    if (provenance.get("case_id") != result["case_id"]
            or provenance.get("figure_sha256") != hashes["editable_source"]):
        raise ValueError("provenance.json does not describe this case and figure")
    if isinstance(result.get("artifacts"),dict):
        for key in hashes.keys() & result["artifacts"].keys():
            validate(result["artifacts"][key],hashes[key])
    validate(result.get("editable_source"),hashes["editable_source"])
    declared = result.get("exports")
    if isinstance(declared,dict) and "path" not in declared:
        for key in ("pdf","png"):
            validate(declared.get(key),hashes[key])
    else:
        for item in declared if isinstance(declared,list) else [declared]:
            name = item.get("path") if isinstance(item,dict) else item
            if isinstance(name,str):
                validate(name,hashes.get(Path(name).suffix.lower().lstrip(".")))


def finish(case, review, out):
    result_path = out/"result.json"
    draft = read_json(result_path)
    if draft["case_id"] != case["case_id"] or review["case_id"] != case["case_id"]:
        raise ValueError("case_id mismatch")
    if not review.get("checks") or not isinstance(review["checks"],list):
        raise ValueError("record the source/figure checks actually performed")
    fields = review["fields"]
    if "case_id" in fields and fields["case_id"] != case["case_id"]:
        raise ValueError("foreign case_id in reviewed fields")
    if not fields.get("status"):
        raise ValueError("supply the status after checking the case")
    checkpoint_path = out/"draft-check.json"
    checkpoint = {}
    if checkpoint_path.is_file():
        checkpoint = read_json(checkpoint_path)
        if checkpoint["case_id"] != case["case_id"]:
            raise ValueError("draft case_id mismatch")
        pending = set(checkpoint["pending_fields"]) - fields.keys()
        if pending:
            raise ValueError(f"review must resolve draft fields: {sorted(pending)}")
    # Early drafts remain available if any export, review or contract check fails.
    result = {**draft,**fields,"case_id":case["case_id"],"review":fields.get("review","case-review.json")}
    contract = case["output_contract"]
    if isinstance(contract,dict) and contract.get("additionalProperties") is False:
        result = {k:v for k,v in result.items() if k in contract.get("properties",{})}
    check(case,result)
    verify_delivery(out,result,checkpoint)
    write_json(out/"case-review.json",review)
    write_json(result_path,result)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("case","review","out"):
        p.add_argument(arg,type=Path)
    args = p.parse_args()
    try:
        finish(read_json(args.case),read_json(args.review),args.out)
    except (ValueError,KeyError,TypeError,OSError) as exc:
        sys.exit(f"finish: {exc}")
