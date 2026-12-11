"""Merge an actual case review with the rendered artifacts and validate before replacing result.json."""
import argparse
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from check_result import check
from sources import digest, read_json


def finish(case, review, out):
    import json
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
    # Early drafts remain available if any export, review or contract check fails.
    exports = read_json(out/"exports/export-check.json")
    if exports["status"] != "rendered":
        raise ValueError("resolve export issues before finalizing a rendered figure")
    for path,key in (("figure.svg","svg_sha256"),("exports/figure.pdf","pdf_sha256"),
                     ("exports/figure.png","png_sha256")):
        if digest(out/path) != exports[key]:
            raise ValueError(f"{path} changed after export; regenerate this version")
    result = {**draft,**fields,"case_id":case["case_id"],"review":fields.get("review","case-review.json")}
    contract = case["output_contract"]
    if isinstance(contract,dict) and contract.get("additionalProperties") is False:
        result = {k:v for k,v in result.items() if k in contract.get("properties",{})}
    check(case,result)
    for path,value in ((out/"case-review.json",review),(result_path,result)):
        with NamedTemporaryFile("w",encoding="utf-8",dir=out,delete=False) as f:
            json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False)
            f.write("\n")
        os.replace(f.name,path)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("case","review","out"):
        p.add_argument(arg,type=Path)
    args = p.parse_args()
    try:
        finish(read_json(args.case),read_json(args.review),args.out)
    except (ValueError,KeyError,TypeError,OSError) as exc:
        sys.exit(f"finish: {exc}")
