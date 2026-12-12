"""Guarded edits on a copy of the original DOM, including namespaces, defs and IDs."""
from copy import deepcopy
from pathlib import Path
import re
from xml.dom import Node, minidom

from draw import ink_for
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


def plain_label(scope, old):
    matches = []
    for obj in scope.getElementsByTagName("*"):
        if obj.localName not in {"text", "tspan"}:
            continue
        if (len(obj.childNodes) == 1 and obj.firstChild.nodeType == Node.TEXT_NODE
                and obj.firstChild.data == old):
            matches.append(obj)
    if len(matches) != 1:
        raise ValueError(f"found {len(matches)} matching labels; supply a unique SVG id or group")
    return matches[0]


def target_element(doc, lookup, change):
    key = change.get("id")
    if key is None and change["op"] == "text":
        return plain_label(doc, change["old"])
    if key not in lookup:
        raise ValueError(f"missing SVG id {key!r}; inspect original IDs before editing")
    obj = lookup[key]
    if obj.localName != "g":
        return obj
    if doc.documentElement.getAttribute("data-generator") != "draw-evidence-pathway":
        if change["op"] == "text":
            return plain_label(obj, change["old"])
        return obj
    if key.startswith("node-"):
        if change["op"] == "attribute" and change["name"] == "fill":
            return lookup["shape-"+key]
        if change["op"] == "text":
            if "label2-"+key in lookup:
                raise ValueError(f"wrapped label: target label1-{key}, label2-{key}, ... separately")
            return lookup["label1-"+key]
    if change["op"] == "text" and key.startswith("edge-"):
        return lookup["label-"+key]
    return obj


def sync_node(obj, lookup, change):
    """Keep the accessible title and text contrast in sync with generated node edits."""
    group = obj.parentNode
    if group.nodeType != Node.ELEMENT_NODE or not group.getAttribute("id").startswith("node-"):
        return []
    key = group.getAttribute("id")
    changed = []
    if change["op"] == "text" and obj.getAttribute("id").startswith("label"):
        labels = [t.firstChild.data for t in group.getElementsByTagName("text")
                  if t.getAttribute("id").startswith("label") and t.firstChild]
        title = lookup["title-"+key]
        title.firstChild.data = " ".join(labels) + " | " + group.getAttribute("data-evidence")
        changed.append(title.getAttribute("id"))
    if (change["op"] == "attribute" and change["name"] == "fill" and obj.localName == "rect"
            and re.fullmatch(r"#[0-9a-fA-F]{6}", change["new"])):
        ink = ink_for(change["new"])
        outline = lookup.get("outline-"+key)
        if outline is not None:
            outline.setAttribute("stroke", ink)
            changed.append(outline.getAttribute("id"))
        for text in group.getElementsByTagName("text"):
            if text.getAttribute("fill") != ink:
                text.setAttribute("fill", ink)
                changed.append(text.getAttribute("id"))
    return changed


INHERITED_PAINT = {"fill", "stroke", "stroke-width", "fill-opacity", "stroke-opacity"}


def paint_declarations(style, name):
    """Locate simple inline paint declarations without reformatting neighbouring styles."""
    return list(re.finditer(rf"(?:^|;)\s*{re.escape(name)}\s*:\s*([^;!]+)", style, re.I))


def group_overrides(group, name):
    overrides = []
    for child in group.getElementsByTagName("*"):
        inline = paint_declarations(child.getAttribute("style"), name)
        value = inline[-1][1].strip() if inline else child.getAttribute(name)
        if value and value.lower() not in {"inherit", "unset"}:
            overrides.append(child.getAttribute("id") or f"<{child.localName}>")
    return overrides


def update_attribute(obj, name, before, after):
    if name == "id" or name.startswith("xmlns"):
        raise ValueError("keep original IDs and namespaces")
    actual = obj.getAttribute(name) if obj.hasAttribute(name) else None
    style = obj.getAttribute("style")
    inline = None
    if name in INHERITED_PAINT or name == "opacity":
        declarations = paint_declarations(style, name)
        if len(declarations) > 1 or (declarations and ("/*" in style or "data:" in style.lower())):
            raise ValueError(f"ambiguous inline {name}; edit the complete style using its exact old value")
        if declarations:
            inline = declarations[0]
    # Both XML attributes and inline paint can be present. Keep the two in sync
    # so the browser and the export backend cannot choose different colours.
    if inline:
        previous = inline[1].rstrip()
        if previous != before:
            raise ValueError(f"old inline {name} mismatch for {obj.getAttribute('id')}: found {previous!r}")
        start = inline.start(1)
        obj.setAttribute("style", style[:start] + after + style[start+len(previous):])
    elif actual != before:
        raise ValueError(f"old attribute mismatch for {obj.getAttribute('id')} {name}: found {actual!r}")
    obj.setAttribute(name, after)
    log = {"old_style":style, "old_attribute":actual} if inline else {}
    if obj.localName == "g" and name in INHERITED_PAINT:
        overrides = group_overrides(obj, name)
        if overrides:
            log["paint_overrides"] = overrides
    return log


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
        obj = target_element(doc, lookup, change)
        op = change["op"]
        before = change.get("old")
        after = change["new"]
        entry = deepcopy(change)
        if op == "text":
            if obj.localName not in {"text", "tspan", "title", "desc"} or any(
                n.nodeType != Node.TEXT_NODE for n in obj.childNodes
            ):
                raise ValueError("text needs a plain text element; target the innermost tspan")
            if "".join(n.data for n in obj.childNodes) != before:
                raise ValueError(f"old text mismatch for {obj.getAttribute('id')}")
            while obj.firstChild:
                obj.removeChild(obj.firstChild)
            obj.appendChild(doc.createTextNode(after))
        elif op == "attribute":
            entry.update(update_attribute(obj, change["name"], before, after))
        elif op == "append":
            child = minidom.parseString(after).documentElement
            if not child.hasAttribute("id") or child.getAttribute("id") in lookup:
                raise ValueError("an appended fragment needs a new element ID")
            obj.appendChild(doc.importNode(child, True))
        else:
            raise ValueError(f"unknown edit {op}")
        entry["target_id"] = obj.getAttribute("id") or None
        if not entry["target_id"]:
            entry["element_index"] = list(doc.getElementsByTagName("*")).index(obj)
        if doc.documentElement.getAttribute("data-generator") == "draw-evidence-pathway":
            entry["synchronized"] = sync_node(obj, lookup, change)
            if op == "text" and obj.getAttribute("id").startswith("label-edge-"):
                title = lookup["title-"+obj.parentNode.getAttribute("id")]
                title.firstChild.data = after
                entry["synchronized"].append(title.getAttribute("id"))
        changes.append(entry)
    elements(doc)
    return doc.toxml(encoding="utf-8"), {"source_svg": Path(source).name,
                                        "original_sha256": digest(source), "changes": changes}
