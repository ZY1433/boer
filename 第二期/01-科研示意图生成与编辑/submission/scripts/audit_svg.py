"""Check numeric annotations in an independently authored SVG against cited evidence."""
import argparse
from pathlib import Path
import sys

from lxml import etree as ET
from quantities import audit_label
from connections import verify
from visible import verify_content
from panels import expected_edges, verify_panels
from sources import digest, input_path, read_json, resolve_sources, source_ids, write_json

SVG = "{http://www.w3.org/2000/svg}"


def inspect(spec, root):
    path = input_path(root, spec["original"])
    xml = ET.parse(str(path), ET.XMLParser(resolve_entities=False, no_network=True))
    if xml.getroot().tag != SVG+"svg":
        raise ValueError("expected SVG")
    sources = resolve_sources(spec, root)
    assignments = spec.get("elements", {})
    for key, refs in assignments.items():
        if len(xml.xpath("//*[@id=$key]", key=key)) != 1:
            raise ValueError(f"ambiguous or missing SVG id: {key}")
        source_ids({"refs":refs}, sources)
    checks, errors = [], []
    try:
        expected = None
        if "panels" in spec or "edges" in spec:
            expected = expected_edges(spec)
        if "panels" in spec:
            verify_panels(xml, spec, root, sources)
        verify(xml, expected)
        if "nodes" in spec or "panels" in spec:
            verify_content(xml, spec, sources)
    except (ValueError, TypeError, KeyError) as exc:
        errors.append({"issue":str(exc), "kind":"connection"})
    for label in xml.iter(SVG+"text"):
        chain = [label, *label.iterancestors()]
        if any(el.tag in (SVG+"defs", SVG+"clipPath", SVG+"mask") or el.get("display") == "none"
               for el in chain):
            continue
        refs = []
        for el in chain:
            if el.get("id") in assignments:
                refs = assignments[el.get("id")]
                break
            if el.get("data-sources"):
                refs = source_ids({"refs":el.get("data-sources").split()}, sources)
                break
        target = next((el.get("id") for el in chain if el.get("id")), xml.getpath(label))
        text = "".join(label.itertext())
        try:
            audit_label(target, text, refs, sources, checks)
        except ValueError as exc:
            errors.append({"target":target, "text":text, "refs":refs, "issue":str(exc)})
    review = any(check["status"] == "review" for check in checks)
    return {"case_id":spec["case_id"],"svg_sha256":digest(path),"sources":sources,"quantity_checks":checks,
            "issues":errors,"status":"issues" if errors else "review" if review else "checked"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("spec",type=Path)
    p.add_argument("sources",type=Path)
    p.add_argument("report",type=Path)
    args = p.parse_args()
    report = inspect(read_json(args.spec), args.sources)
    if args.report.exists():
        raise ValueError("report path already exists; use a new version")
    args.report.parent.mkdir(exist_ok=True,parents=True)
    write_json(args.report, report)
    if report["status"] != "checked":
        sys.exit(f"{report['status']}: inspect {args.report}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, ET.XMLSyntaxError) as exc:
        sys.exit(f"audit_svg: {exc}")
