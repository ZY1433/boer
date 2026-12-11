"""Publish only intentional OPC changes over the original package, including opaque parts."""
from copy import copy, deepcopy
from pathlib import PurePosixPath
import posixpath
from urllib.parse import unquote
from zipfile import ZipFile

from lxml import etree


def rels_name(part):
    path = PurePosixPath(part)
    return str(path.parent / "_rels" / (path.name + ".rels"))


def internal_target(part, target):
    path = unquote(target.split("#", 1)[0])
    return posixpath.normpath(posixpath.join(posixpath.dirname(part), path)).lstrip("/")


def sequence(source, destination, main, order):
    """Keep physical IDs for retained pages and remove only parts orphaned by omitted pages."""
    with ZipFile(source) as archive:
        members = set(archive.namelist())
        xml = etree.fromstring(archive.read(main))
        page_list = xml.find("{*}sldIdLst")
        main_rels = rels_name(main)
        rels = etree.fromstring(archive.read(main_rels))
        by_rid = {r.get("Id"): r for r in rels}
        id_attr = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        by_part = {internal_target(main, by_rid[n.get(id_attr)].get("Target")): n for n in page_list}
        if not order or len(set(order)) != len(order) or not set(order) <= by_part.keys():
            raise ValueError("requested sequence must name distinct existing slide parts")
        if any(xml.findall(".//{*}" + name) for name in ("custShow", "sectionLst")):
            raise ValueError("deck uses a custom show or sections; revise their page membership in a native editor")
        omitted = set(by_part) - set(order)
        removed_rids = {by_part[p].get(id_attr) for p in omitted}
        parts = {p for p in members if p != "[Content_Types].xml" and not p.endswith((".rels", "/"))}
        def reachable(roots, skip):
            pending = list(roots)
            seen = set()
            while pending:
                part = pending.pop()
                if part in seen:
                    continue
                seen.add(part)
                relname = rels_name(part) if part else "_rels/.rels"
                if relname not in members:
                    continue
                for r in etree.fromstring(archive.read(relname)):
                    if r.get("TargetMode") == "External" or (part == main and r.get("Id") in skip):
                        continue
                    target = internal_target(part, r.get("Target"))
                    if target in parts:
                        pending.append(target)
            return seen
        removed = set()
        if omitted:
            # Pre-existing opaque/orphaned parts still keep any private dependencies they refer to.
            roots = {""} | (parts - reachable([""], set()))
            removed = parts - reachable(roots, removed_rids)
            if not omitted <= removed:
                raise ValueError("a retained object links to an omitted slide; resolve the link or keep that page")
        for node in list(page_list):
            page_list.remove(node)
        for part in order:
            page_list.append(by_part[part])
        updated = {main: xml}
        if omitted:
            for rid in removed_rids:
                rels.remove(by_rid[rid])
            updated[main_rels] = rels
            types = etree.fromstring(archive.read("[Content_Types].xml"))
            for item in list(types):
                if item.get("PartName", "").lstrip("/") in removed:
                    types.remove(item)
            updated["[Content_Types].xml"] = types
        deleted = removed | {rels_name(p) for p in removed}
        with ZipFile(destination, "w") as output:
            output.comment = archive.comment
            for item in archive.infolist():
                name = item.filename
                if name in deleted:
                    continue
                data = (etree.tostring(updated[name], encoding="UTF-8", xml_declaration=True, standalone=True)
                        if name in updated else archive.read(item))
                output.writestr(copy(item), data)


def package_diff(parent, target):
    with ZipFile(parent) as before, ZipFile(target) as after:
        first, last = set(before.namelist()), set(after.namelist())
        changed = sorted(n for n in first & last if before.read(n) != after.read(n))
        return {"changed_parts": changed, "added_parts": sorted(last-first), "removed_parts": sorted(first-last),
                "identical_original_parts": len(first & last)-len(changed)}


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
