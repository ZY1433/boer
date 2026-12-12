"""Compare editable text and color keys with the cited data, independently of SVG metadata."""
from PIL import ImageColor

from connections import require_visible
from meaning import check_name, check_role_pairs, signed_evidence
from panels import panel_specs
from relations import conditioned_edges, check_terms, check_row
from sources import resolve_value

SVG = "{http://www.w3.org/2000/svg}"


def color(value):
    try:
        rgb = ImageColor.getrgb(value.strip().lower())
        if len(rgb)==4 and rgb[3]!=255:
            raise ValueError("translucent category")
        return rgb[:3]
    except (ValueError, AttributeError):
        raise ValueError(f"unsupported native category color {value!r}; use a solid RGB color") from None


def distinct_colors(palette, categories):
    seen = {}
    for category in categories:
        rgb = color(palette[category])
        if rgb in seen:
            raise ValueError(f"legend color shared by {seen[rgb]!r} and {category!r}; choose distinct fills")
        seen[rgb] = category


def visible_fill(node):
    if node is None:
        raise ValueError("missing color swatch")
    require_visible(node,"category","fill")
    style = dict(part.split(":", 1) for part in node.get("style", "").split(";") if ":" in part)
    return color({k.strip(): v.strip() for k, v in style.items()}.get("fill", node.get("fill")))


def verify_content(svg, plan, sources):
    specs = panel_specs(plan) if "panels" in plan else [("schematic", plan, None)]
    ids = {}
    for node in svg.iter():
        key = node.get("id")
        if node.tag == SVG+"text":
            require_visible(node,key or node.text,"fill")
        if key:
            if key in ids:
                raise ValueError(f"duplicate rendered ID {key}")
            ids[key] = node
    counts = {"entities": 0, "legend_entries": 0, "relations": 0}
    for number, (kind, sub, _) in enumerate(specs, 1):
        if kind != "schematic":
            continue
        prefix = f"p{number}." if "panels" in plan else ""
        expected = {}
        names = {}
        entities = ids[prefix + "layer-entities"].findall(SVG + "g")
        if {n.get("id") for n in entities} != {prefix + n["id"] for n in sub["nodes"]}:
            raise ValueError(f"{prefix}entity IDs differ from recipe")
        for item in sub["nodes"]:
            key = prefix + item["id"]
            group = ids[key]
            lines = [resolve_value(v, sources) for v in item["lines"]]
            check_name(item, lines, sources)
            names[item["id"]] = {"resolved_lines": lines}
            parts = group.findall(SVG + "text")
            consumed = 0
            for i, line in enumerate(lines, 1):
                base = f"{key}.text.{i}"
                chunks = [n.text or "" for n in parts if n.get("id") == base
                          or n.get("id", "").startswith(base + ".part.")]
                if not chunks or line not in (" ".join(chunks), "".join(chunks)):
                    raise ValueError(f"{base}: visible label {chunks} differs from source {line!r}")
                consumed += len(chunks)
            if consumed != len(parts) or group.get("data-sources", "").split() != item["refs"]:
                raise ValueError(f"{key}: unexpected text or changed evidence")
            if "category" in item:
                category = resolve_value(item["category"], sources)
                expected[category] = color(sub["palette"][category])
                if visible_fill(group.find(SVG + "rect")) != expected[category]:
                    raise ValueError(f"{key}: fill differs from {category!r}")
            counts["entities"] += 1
        distinct_colors(sub.get("palette", {}), expected)
        entries = ids[prefix + "layer-legend"].findall(SVG + "g")
        entries = [g for g in entries if g.get("id") != prefix + "figure-caption"]
        legend = {g.findtext(SVG + "text"): visible_fill(g.find(SVG + "rect")) for g in entries}
        if len(entries) != len(expected) or legend != expected:
            raise ValueError(f"{prefix}visible legend differs from category colors: {legend} vs {expected}")
        counts["legend_entries"] += len(entries)
        check_role_pairs(sub.get("edges", []), sources)
        for edge in conditioned_edges(sub.get("edges", []), sources):
            key = prefix + edge["id"]
            if "evidence_terms" in edge:
                check_terms(edge, sources, names)
            if "evidence_row" in edge:
                check_row(edge, sources)
            signed_evidence(edge, names, sources)
            label = edge.get("display_label", edge.get("label"))
            if [n.text for n in ids[key].findall(SVG+"text")] != ([label] if label else []):
                raise ValueError(f"{key}: visible relation or condition differs from recipe")
            counts["relations"] += 1
    return counts
