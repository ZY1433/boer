"""Optional semantic checks for explicitly mapped parts of a supplied SVG."""
import hashlib
import re

from lxml import etree as ET

from comparison import summary

SVG = "{http://www.w3.org/2000/svg}"


def node(doc, key):
    matches = doc.xpath("//*[@id=$key]", key=key)
    if len(matches) != 1:
        raise ValueError(f"expected one SVG element for {key!r}")
    return matches[0]


def label(doc, key):
    el = node(doc, key)
    if el.tag not in {SVG+"text",SVG+"tspan"}:
        raise ValueError(f"expected a live text label for {key!r}")
    return " ".join("".join(el.itertext()).split())


def signature(el):
    # Keep the subtree as well as ancestor presentation attributes and placement.
    tree = el.getroottree()
    record = hashlib.sha256(ET.tostring(el,method="c14n"))
    record.update(tree.getpath(el).encode("utf-8"))
    for parent in el.iterancestors():
        record.update(repr(sorted(parent.attrib.items())).encode("utf-8"))
    return record.hexdigest()


def paint(doc, key, field):
    el = node(doc,key)
    if field not in {"fill","stroke"} or any(n.get("style") or n.get("class")
                                               for n in [el,*el.iterancestors()]):
        raise ValueError(f"legend {key}: inspect styled artwork in the original renderer")
    color = el.get(field,"").strip().lower()
    if not re.fullmatch("#[0-9a-f]{6}",color):
        raise ValueError(f"legend {key}: expected an explicit six-digit {field} color")
    return color


def comparison_for(spec, sources):
    rule = spec["edit_checks"]["conclusion"]
    return summary(rule["chart"],sources,rule.get("direction","higher"),rule.get("gap",False),
                   spec.get("language","en"))


def verify(svg, original, spec, sources):
    rules = spec["edit_checks"]
    unknown = set(rules)-{"keep","legend","conclusion"}
    if unknown or not rules:
        raise ValueError(f"edit_checks expects keep, legend or conclusion, unknown keys {sorted(unknown)}")
    result = {"protected":{}, "legend":[]}
    if rules.get("keep"):
        before = ET.parse(str(original),ET.XMLParser(resolve_entities=False,no_network=True))
        for key in rules["keep"]:
            previous = signature(node(before,key))
            if signature(node(svg,key)) != previous:
                raise ValueError(f"protected SVG element {key} changed")
            result["protected"][key] = previous
    if rules.get("legend") and next(svg.iter(SVG+"style"),None) is not None:
        raise ValueError("legend: inspect stylesheet-driven colors in the original renderer")
    for rule in rules.get("legend",[]):
        role = rule["source"]
        expected = sources[role]["row"][rule["column"]]
        if not expected.strip() or label(svg,rule["label"]) != " ".join(expected.split()):
            raise ValueError(f"legend {role}: label disagrees with its source row")
        color = paint(svg,rule["swatch"],rule.get("swatch_field","fill"))
        marks = rule["marks"]
        if not isinstance(marks,list) or not marks or rule["swatch"] in marks:
            raise ValueError("legend: specify separate mark and swatch IDs")
        for key in marks:
            if paint(svg,key,rule.get("field","fill")) != color:
                raise ValueError(f"legend {role}: {key} disagrees with {rule['swatch']}")
        result["legend"].append(dict(rule,color=color,text=expected))
    if "conclusion" in rules:
        key = rules["conclusion"]["id"]
        statement, proof = comparison_for(spec,sources)
        if label(svg,key) != " ".join(statement.split()):
            raise ValueError(f"conclusion {key} is stale. Expected {statement}")
        result["conclusion"] = dict(id=key,text=statement,**proof)
    return result
