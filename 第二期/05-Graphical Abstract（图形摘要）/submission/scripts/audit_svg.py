"""Check numeric annotations in an independently authored SVG against cited evidence."""
import argparse
from collections import Counter
import math
from pathlib import Path
import re
import sys

from lxml import etree as ET
from comparison import number, rows_for, summary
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


def bar_rect(xml, bar):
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
    return rect


def bar_coordinates(bar, value):
    target = bar["id"]
    axis = bar["axis"]
    if axis not in ("x","y"):
        raise ValueError("axis must be x or y")
    low, high = map(float, bar["domain"])
    start, end = map(float, bar["range"])
    if (not all(map(math.isfinite,(low, high, start, end, value))) or start == end
            or not low <= 0 <= high or low >= high or not low <= value <= high):
        raise ValueError(f"{target}: invalid linear domain, range or bound value")
    zero = start+(0-low)/(high-low)*(end-start)
    tip = start+(value-low)/(high-low)*(end-start)
    return min(zero,tip),abs(tip-zero)


def check_bar(xml, bar, sources, previous=None):
    target, axis = bar["id"], bar["axis"]
    rect = bar_rect(xml, bar)
    value = (float(number(sources[bar["source"]]["row"][bar["column"]],target))
             if previous is None else previous)
    expected, extent = bar_coordinates(bar,value)
    position = float(rect.get(axis, "0"))
    length = float(rect.attrib["width" if axis == "x" else "height"])
    # Tolerate at most half a viewBox unit of coordinate rounding.
    if not math.isclose(position, expected, abs_tol=.5) or not math.isclose(length, extent, abs_tol=.5):
        raise ValueError(f"{target}: expected position {expected:g}, length {extent:g}; found {position:g}, {length:g}")
    return dict(id=target, source=bar["source"], column=bar["column"], value=value,
                axis=axis, domain=list(map(float,bar["domain"])), range=list(map(float,bar["range"])),
                position=position, length=length)


def bound_label(xml, bar, sources):
    nodes = xml.xpath("//*[@id=$key]",key=bar["label_id"])
    if len(nodes) != 1:
        raise ValueError(f"{bar['label_id']}: expected one editable label")
    label = nodes[0]
    if label.tag not in (SVG+"text", SVG+"tspan") or len(label):
        raise ValueError("label_id must identify one leaf text or tspan")
    row = sources[bar["source"]]["row"]
    unit = row[bar["unit_column"]].strip() if "unit_column" in bar else ""
    if "unit_column" in bar and not unit:
        raise ValueError("missing source unit")
    suffix = (" "+unit) if unit else ""
    return label, row[bar["column"]].strip()+suffix, suffix


def revise_bars(xml, spec, sources):
    changes, seen = [], set()
    for bar in spec.get("bar_updates", []):
        rect = bar_rect(xml, bar)
        label, text, suffix = bound_label(xml, bar, sources)
        if label in seen or rect in seen:
            raise ValueError("multiple updates target the same label or rectangle")
        seen.update((label,rect))
        if label.text != bar["before"] or not label.text.endswith(suffix):
            raise ValueError(f"{bar['id']}: expected label {bar['before']!r} with source unit, found {label.text!r}")
        previous = float(number(label.text.removesuffix(suffix),bar["label_id"]))
        check_bar(xml,bar,sources,previous)
        value = float(number(sources[bar["source"]]["row"][bar["column"]],bar["id"]))
        pos, size = bar_coordinates(bar,value)
        axis = bar["axis"]
        for field, new in [(axis,pos),("width" if axis=="x" else "height",size)]:
            old = rect.get(field)
            if old is None or float(old) != new:
                rect.set(field,format(new,".15g"))
                changes.append(dict(target=bar["id"],field=field,before=old,after=rect.get(field),refs=[bar["source"]]))
        changes.append(dict(target=bar["label_id"],field="#text",before=label.text,after=text,refs=[bar["source"]]))
        label.text = text
    return changes


def inspect_updates(spec, root, path):
    xml = ET.parse(str(path),ET.XMLParser(resolve_entities=False,no_network=True))
    sources = resolve_sources(spec,root)
    checks = []
    for bar in spec["bar_updates"]:
        result = check_bar(xml,bar,sources)
        node, text, _ = bound_label(xml,bar,sources)
        if node.text != text:
            raise ValueError(f"{bar['label_id']}: expected label {text!r}, found {node.text!r}")
        checks.append(dict(result,label=text,label_id=bar["label_id"]))
    return dict(case_id=spec["case_id"],svg_sha256=digest(path),status="checked",bar_checks=checks,issues=[])


def inspect_chart(master, materials):
    """Read the serialized chart and rebind its marks to the actual materials."""
    spec = read_json(master/"recipe.json")
    ledger = read_json(master/"provenance.json")
    source = resolve_sources(spec, materials)
    rows, low, high = rows_for(spec["result"]["chart"], source)
    path = master/"figure.svg"
    xml = ET.parse(str(path), ET.XMLParser(resolve_entities=False, no_network=True))
    start, end = ledger["scale"]["range_svg"]
    if not 0 <= start < end <= 1000:
        raise ValueError("invalid comparison range")
    def point(value):
        return start + (end-start)*float((value-low)/(high-low)) if high > low else start

    def compact(text):
        return "".join(text.split())

    checks, errors = [], reference_issues(xml.getroot())
    for index, row in enumerate(rows, 1):
        key, ref = f"result-row-{index}", row["ref"]
        try:
            if source[ref]["sha256"] != ledger["sources"][ref]["sha256"]:
                raise ValueError("input changed since composition")
            group, = xml.xpath("//*[@id=$key]", key=key)
            if group.get("data-sources") != ref:
                raise ValueError("source link mismatch")
            text = "".join("".join(t.itertext()) for t in group.findall(SVG+"text"))
            if compact(text) != compact(row["cells"]["label"]+row["display"]):
                raise ValueError("rendered row label or value differs from evidence")
            coords = {}
            def measure(node, attr, expected, name):
                actual = float(node.attrib[attr])
                if not math.isclose(actual, expected, abs_tol=.01):
                    raise ValueError(f"{name}: expected {expected:g}, found {actual:g}")
                coords[name] = actual
            zero, tip = point(0), point(row["value"])
            if "bounds" in row:
                dot, = group.findall(SVG+"circle")
                wick, = group.xpath("./*[@id=$key]",key=key+"-interval")
                measure(dot, "cx", tip, "estimate")
                for attr, bound in zip(("x1","x2"),row["bounds"]):
                    measure(wick, attr, point(bound), "interval_"+attr)
            else:
                rect, = group.findall(SVG+"rect")
                measure(rect, "x", min(zero,tip), "position")
                measure(rect, "width", abs(tip-zero), "length")
            checks.append(dict(id=key, source=ref, displayed=row["display"], coordinates=coords))
        except (ValueError, TypeError, KeyError) as exc:
            errors.append(dict(target=key, issue=str(exc)))
    conclusion = spec["conclusion"]
    if conclusion.get("compare") == "two_groups":
        sentence,proof = summary(spec["result"]["chart"],source,conclusion.get("direction","higher"),
                                 conclusion.get("gap",False),spec.get("language","en"))
        words = xml.xpath("//*[@id='conclusion']//*[local-name()='text']/text()")
        if (compact("".join(words)) != compact(sentence+conclusion["scope"]["text"])
                or ledger["elements"]["conclusion"].get("comparison") != proof):
            errors.append(dict(target="conclusion",issue="comparison or scope differs from source plan"))
    return dict(case_id=spec["case_id"], svg_sha256=digest(path), scale=ledger["scale"],
                mark_checks=checks, issues=errors, status="issues" if errors else "checked")


def inspect(spec, root, svg_path=None, comparison_plan=None):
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
    finding = None
    if comparison_plan is not None:
        from edit_checks import comparison_for, label as read_label, node
        if comparison_plan["case_id"]!=spec["case_id"]:
            raise ValueError("comparison plan belongs to a different case")
        key = comparison_plan["edit_checks"]["conclusion"]["id"]
        finding = node(xml,key)
        expected, proof = comparison_for(comparison_plan,sources)
        if key in assignments and not set(proof["refs"]).issubset(assignments[key]):
            raise ValueError(f"{key}: comparison audit needs both source rows")
        if read_label(xml,key) != " ".join(expected.split()):
            errors.append(dict(target=key,issue=f"expected conclusion {expected}"))
        else:
            checks.append(dict(target=key,status="calculated",**proof))
    bars = []
    for bar in spec.get("bars", []):
        try:
            bars.append(check_bar(xml, bar, sources))
        except (KeyError, ValueError, TypeError) as exc:
            errors.append({"target":bar.get("id"), "issue":str(exc)})
    for label in xml.iter(SVG+"text"):
        if label is finding:
            continue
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
    p.add_argument("--comparison-plan",type=Path,help="recompute the linked sentence from audit rows")
    args = p.parse_args()
    plan = read_json(args.comparison_plan) if args.comparison_plan else None
    report = inspect(read_json(args.spec), args.sources, args.svg,plan)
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
