"""Guarded edits on a copy of the original DOM, including namespaces, defs and IDs."""
from copy import deepcopy
from pathlib import Path
from xml.dom import Node, minidom

from evidence import evidence, digest


def elements(doc):
    result = {}
    for obj in doc.getElementsByTagName("*"):
        if obj.hasAttribute("id"):
            key = obj.getAttribute("id")
            if key in result:
                raise ValueError(f"duplicate SVG id {key!r}")
            result[key] = obj
    return result


def patch(source, plan, sources):
    doc = minidom.parse(str(source))
    if doc.documentElement.localName != "svg":
        raise ValueError("input is not an SVG drawing")
    changes = []
    if not plan["changes"]:
        raise ValueError("edit plan has no changes")
    for change in plan["changes"]:
        evidence(change, sources)
        lookup = elements(doc)
        obj = lookup[change["id"]]
        op = change["op"]
        before = change.get("old")
        after = change["new"]
        if op == "text":
            if obj.localName not in {"text", "tspan", "title", "desc"} or any(
                n.nodeType != Node.TEXT_NODE for n in obj.childNodes
            ):
                raise ValueError("text needs a plain text element; target the innermost tspan")
            if "".join(n.data for n in obj.childNodes) != before:
                raise ValueError(f"old text mismatch for {change['id']}")
            while obj.firstChild:
                obj.removeChild(obj.firstChild)
            obj.appendChild(doc.createTextNode(after))
        elif op == "attribute":
            name = change["name"]
            if name == "id" or name.startswith("xmlns"):
                raise ValueError("keep original IDs and namespaces")
            actual = obj.getAttribute(name) if obj.hasAttribute(name) else None
            if actual != before:
                raise ValueError(f"old attribute mismatch for {change['id']} {name}")
            obj.setAttribute(name, after)
        elif op == "append":
            child = minidom.parseString(after).documentElement
            if not child.hasAttribute("id") or child.getAttribute("id") in lookup:
                raise ValueError("an appended fragment needs a new element ID")
            obj.appendChild(doc.importNode(child, True))
        else:
            raise ValueError(f"unknown edit {op}")
        changes.append(deepcopy(change))
    elements(doc)
    return doc.toxml(encoding="utf-8"), {"source_svg": Path(source).name,
                                        "original_sha256": digest(source), "changes": changes}
