"""Validate a targeted edit against the original tree and a separate work order."""
import re

from lxml import etree as ET

SVG = "http://www.w3.org/2000/svg"
TITLE = re.compile(
    r"""(?:\b(?:change|set|rename|update)\s+(?:the\s+)?(?:figure\s+)?title\s+(?:to|as)|"""
    r"""(?:将|把)?(?:图题|标题)\s*(?:改为|改成|设为|修改为|替换为))\s*['"“‘「]([^'"”’」\n]+)['"”’」]""", re.I)


def value(el, field):
    return el.text if field == "#text" else el.get(field)


def select(tree, spec):
    if "id" in spec:
        matches = tree.xpath("//*[@id=$key]", key=spec["id"])
    else:
        matches = tree.xpath(spec["xpath"], namespaces={"s": SVG})
    if not isinstance(matches, list) or not matches or any(not isinstance(n, ET._Element) for n in matches):
        raise ValueError(f"missing original edit target: {spec}")
    return matches


def protected_context(el, pairs, page_changes):
    """A use/paint reference or inherited transform can change an intact subtree."""
    root = el.getroottree().getroot()
    pending = [el]
    seen = set()
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        if ET.tostring(current,with_tail=False) != ET.tostring(pairs[current],with_tail=False):
            raise ValueError(f"protected SVG object or dependency changed: {current.get('id')}")
        ancestors = list(current.iterancestors())
        for parent in ancestors:
            changed = {k for k in set(parent.attrib) | set(pairs[parent].attrib)
                       if parent.get(k)!=pairs[parent].get(k)}
            if parent is root:
                changed.difference_update(page_changes)
            if changed:
                raise ValueError(f"protected SVG object inherits change from {parent.get('id')}: {sorted(changed)}")
        refs = set()
        for node in [*current.iter(), *ancestors]:
            for name, text in node.attrib.items():
                if name in {"href","{http://www.w3.org/1999/xlink}href"} and text.startswith("#"):
                    refs.add(text[1:])
                refs.update(re.findall(r"""url\(\s*['"]?#([^\s'")]+)""",text))
        for ref in refs:
            deps = root.xpath("//*[@id=$k]", k=ref)
            if len(deps)!=1:
                raise ValueError(f"protected SVG dependency missing or ambiguous: {ref}")
            pending.append(deps[0])
    return len(seen)-1


def verify_edit(before, after, contract, task, reconnected, page_changes):
    # The patcher changes attributes and leaf text only. Pair by original position
    # so a selector such as text()='old' still identifies the renamed object.
    pairs = dict(zip(before.iter(), after.iter(), strict=True))
    if any(a.tag != b.tag or a.tail != b.tail for a,b in pairs.items()):
        raise ValueError("unexpected change to the structure of the source SVG")
    allowed = set()
    protected = 0
    dependencies = 0
    required = list(contract.get("required", []))
    preserve = list(contract.get("preserve", []))
    titles = set(TITLE.findall(task))
    if len(titles) == 1:
        title = titles.pop()
        old = before.getroot().findtext(f"{{{SVG}}}title")
        headings = before.xpath("//s:text[@id='title' or @id='figure-title' or @data-role='title']",
                                namespaces={"s":SVG})
        if not headings and old:
            headings = before.xpath("//s:text[text()=$old]", old=old, namespaces={"s":SVG})
        if not headings:
            headings = before.xpath("//s:g[@data-native-layer='groups']/s:text[@font-weight='bold']",
                                    namespaces={"s":SVG})
        if len(headings) == 1:
            allowed.add((headings[0], "#text"))
            if "".join(pairs[headings[0]].itertext()) != title:
                raise ValueError(f"requested visible title was not set to {title!r}")
        elif not required:
            raise ValueError("ambiguous visible title; identify the required element in edit_contract")
    if re.search(r"keep (?:all |the )?category labels (?:intact|unchanged)|(?:保持|保留).*?类别标签不变", task, re.I):
        bars = before.xpath("//*[@data-category]")
        for bar in bars:
            for label in bar.findall(f"{{{SVG}}}text")[1:]:
                dependencies += protected_context(label,pairs,page_changes)
                protected += 1
    for rule in required:
        matches = select(before, rule)
        if len(matches) != 1:
            raise ValueError(f"ambiguous required edit: {rule}")
        el = matches[0]
        field = rule["field"]
        if ("before" in rule and value(el,field) != rule["before"]) or value(pairs[el],field) != rule["after"]:
            raise ValueError(f"required edit differs from work order: {rule}")
        allowed.add((el,field))
    for rule in preserve:
        for el in select(before,rule):
            field = rule.get("field")
            if not field:
                dependencies += protected_context(el,pairs,page_changes)
            elif value(el,field) != value(pairs[el],field):
                raise ValueError(f"protected SVG object changed: {rule}")
            protected += 1
    if protected and any(ET.tostring(n)!=ET.tostring(pairs[n]) for n in before.iter(f"{{{SVG}}}style")):
        raise ValueError("stylesheet change may affect protected SVG objects")
    if contract.get("only_listed") or re.search(r"only (?:change|edit|update) (?:the )?title|只(?:修改|改)标题", task, re.I):
        for a,b in pairs.items():
            for field in set(a.attrib) | set(b.attrib) | {"#text"}:
                if value(a,field)==value(b,field) or (a,field) in allowed:
                    continue
                if a is before.getroot() and field in page_changes:
                    continue
                if (a.getparent() is not None and a.getparent().get("id") in reconnected and
                        field in {"points","x1","y1","x2","y2"}):
                    continue
                raise ValueError(f"unrequested change to {before.getpath(a)} {field}")
    return {"required_fields_checked": len(allowed), "protected_objects_checked": protected,
            "protected_references_checked":dependencies,
            "scope": "specified constraints" if allowed or protected else "patch preconditions only"}
