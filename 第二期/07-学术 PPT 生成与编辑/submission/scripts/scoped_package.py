"""Publish only intentional OPC changes over the original package, including opaque parts."""
from copy import copy, deepcopy
from pathlib import PurePosixPath
from zipfile import ZipFile

from lxml import etree


def rels_name(part):
    path = PurePosixPath(part)
    return str(path.parent / "_rels" / (path.name + ".rels"))


def append_definitions(original, before, after):
    """Keep original relationship/content type declarations, including unsupported ones."""
    root = etree.fromstring(original)

    def key(node):
        return node.tag, node.get("Id") or node.get("Extension") or node.get("PartName")

    def entries(xml):
        return {key(node): node for node in etree.fromstring(xml)}

    old, new = entries(before), entries(after)
    existing = {key(node): node for node in root}
    for name, node in old.items():
        if name not in new or node.attrib != new[name].attrib:
            raise ValueError(f"existing package definition changed: {name}")
    for name in new.keys() - old.keys():
        if name in existing and existing[name].attrib != new[name].attrib:
            raise ValueError(f"package definition collision: {name}")
        if name not in existing:
            root.append(deepcopy(new[name]))
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)


def overlay(source, model_before, model_after, destination, permitted):
    """Diff two serializations of the same model to filter library round-trip noise."""
    with ZipFile(source) as original, ZipFile(model_before) as before, ZipFile(model_after) as after:
        old, new = set(before.namelist()), set(after.namelist())
        orig = set(original.namelist())
        if len(orig) != len(original.namelist()) or old - new or (new - old) & orig:
            raise ValueError("ambiguous package, removed parts, or a new part collides with an original")
        changed = {p for p in old if before.read(p) != after.read(p)}
        added = new - old
        allowed = set(permitted) | {rels_name(p) for p in permitted} | {"[Content_Types].xml"}
        if changed - allowed:
            raise ValueError(f"unexpected package edits: {sorted(changed - allowed)}")
        if not changed <= orig | {p for p in changed if p.endswith(".rels")}:
            raise ValueError("model and original package disagree on edited part names")
        with ZipFile(destination, "w") as output:
            output.comment = original.comment
            for info in original.infolist():
                name = info.filename
                data = original.read(info)
                if name in changed:
                    if name.endswith(".rels") or name == "[Content_Types].xml":
                        data = append_definitions(data, before.read(name), after.read(name))
                    else:
                        data = after.read(name)
                output.writestr(copy(info), data)
            for name in sorted(added | (changed - orig)):
                output.writestr(copy(after.getinfo(name)), after.read(name))
        with ZipFile(destination) as saved:
            actual = sorted(p for p in orig if original.read(p) != saved.read(p))
            return {"changed_parts": actual, "added_parts": sorted(set(saved.namelist()) - orig),
                    "identical_original_parts": len(orig) - len(actual)}
