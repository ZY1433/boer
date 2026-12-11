"""Check numeric annotations in an independently authored SVG against cited evidence."""
import argparse
from collections import Counter
import math
from pathlib import Path
import re
import sys

from lxml import etree as ET
from quantities import audit_label
from sources import digest, input_path, read_json, resolve_sources, source_ids, write_json

SVG = "{http://www.w3.org/2000/svg}"
URL_ID = re.compile(r"""url\(\s*['"]?#([^\s)'"]+)['"]?\s*\)""")


def reference_issues(root):
    ids = Counter(el.get("id") for el in root.iter() if el.get("id"))
    issues = [{"target":key, "issue":"duplicate SVG id"} for key, count in ids.items() if count > 1]
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        for key, value in el.attrib.items():
            targets = URL_ID.findall(value)
            if ET.QName(key).localname == "href" and value.startswith("#"):
                targets.append(value[1:])
            for target in targets:
                if target not in ids:
                    issues.append({"target":el.get("id") or el.getroottree().getpath(el),
                                   "issue":f"missing SVG reference #{target}"})
        if el.tag == SVG+"style":
            for target in URL_ID.findall(el.text or ""):
                if target not in ids:
                    issues.append({"target":"style", "issue":f"missing SVG reference #{target}"})
    return issues


def check_bar(xml, bar, sources):
    target = bar["id"]
    nodes = xml.xpath("//*[@id=$key]", key=target)
    if len(nodes) != 1:
        raise ValueError(f"{target}: expected one bar target")
    node = nodes[0]
    rects = [node] if node.tag == SVG+"rect" else node.findall(SVG+"rect")
    if len(rects) != 1:
        raise ValueError(f"{target}: identify a single editable rectangle")
    rect = rects[0]
    if any(el.get("transform") or "transform:" in el.get("style", "") for el in [rect, *rect.iterancestors()]):
        raise ValueError(f"{target}: transformed marks need a coordinate-aware review")
    axis = bar["axis"]
    if axis not in ("x","y"):
        raise ValueError("axis must be x or y")
    low, high = map(float, bar["domain"])
    start, end = map(float, bar["range"])
    value = float(sources[bar["source"]]["row"][bar["column"]])
    if (not all(map(math.isfinite,(low, high, start, end, value))) or start == end
            or not low <= 0 <= high or low >= high or not low <= value <= high):
        raise ValueError(f"{target}: invalid linear domain, range or bound value")
    zero = start+(0-low)/(high-low)*(end-start)
    tip = start+(value-low)/(high-low)*(end-start)
    position = float(rect.get(axis, "0"))
    length = float(rect.attrib["width" if axis == "x" else "height"])
    # Tolerate at most half a viewBox unit of coordinate rounding.
    if not math.isclose(position, min(zero, tip), abs_tol=.5) or not math.isclose(length, abs(tip-zero), abs_tol=.5):
        raise ValueError(f"{target}: expected position {min(zero,tip):g}, length {abs(tip-zero):g}; found {position:g}, {length:g}")
    return dict(id=target, source=bar["source"], column=bar["column"], value=value,
                axis=axis, domain=[low,high], range=[start,end], position=position, length=length)


def inspect(spec, root, svg_path=None):
    path = svg_path if svg_path is not None else input_path(root, spec["original"])
    xml = ET.parse(str(path), ET.XMLParser(resolve_entities=False, no_network=True))
    if xml.getroot().tag != SVG+"svg":
        raise ValueError("expected SVG")
    sources = resolve_sources(spec, root)
    assignments = spec.get("elements", {})
    for key, refs in assignments.items():
        if len(xml.xpath("//*[@id=$key]", key=key)) != 1:
            raise ValueError(f"ambiguous or missing SVG id: {key}")
        source_ids({"refs":refs}, sources)
    checks, errors = [], reference_issues(xml.getroot())
    bars = []
    for bar in spec.get("bars", []):
        try:
            bars.append(check_bar(xml, bar, sources))
        except (KeyError, ValueError, TypeError) as exc:
            errors.append({"target":bar.get("id"), "issue":str(exc)})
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
            "bar_checks":bars,"issues":errors,"status":"issues" if errors else "review" if review else "checked"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("spec",type=Path)
    p.add_argument("sources",type=Path)
    p.add_argument("report",type=Path)
    p.add_argument("--svg", type=Path, help="audit the delivered master against this mapping")
    args = p.parse_args()
    report = inspect(read_json(args.spec), args.sources, args.svg)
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
