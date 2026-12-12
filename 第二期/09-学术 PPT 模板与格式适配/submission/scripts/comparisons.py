"""Cross-check the association of values with the displayed experimental groups."""
from decimal import Decimal
import re

from sources import (QUANTITY, endpoint, measurements, normalized, ordered_changes,
                     quantity_tokens, supported_quantity)


def label(text):
    return normalized(text).casefold()


def table_bindings(rows, entries):
    """Allow transposed tables. Infer an axis only from distinct labels in the same source."""
    observations = []
    for r, row in enumerate(rows[1:], 1):
        for c, cell in enumerate(row[1:], 1):
            matches = [key for key in cell["refs"] if entries[key].get("cell_context")]
            tokens = quantity_tokens(measurements(cell["text"]))
            if len(matches) != 1 or not tokens:
                continue
            key = matches[0]
            entry = entries[key]
            # A cell has to support the actual magnitude even if a second citation contains other numbers.
            if len(tokens) == 1 and len(quantity_tokens(measurements(entry["quote"]))) == 1:
                unit_notes = [entries[k].get("quote", "") for k in cell["refs"] if k != key]
                if not supported_quantity(next(iter(tokens)), [entry["quote"]],
                                          bool(cell.get("quantity_explanation", "").strip()), unit_notes):
                    raise ValueError(f"table cell ({r+1},{c+1}) {cell['text']!r} differs from {key} {entry['quote']!r}")
            observations.append({"row": r, "column": c, "ref": key, "source": entry["source"],
                                 "context": entry["cell_context"], "matched": []})
    for obs in observations:
        r, c = obs["row"], obs["column"]
        for axis, head, fixed in (("row", rows[r][0], "column"), ("column", rows[0][c], "row")):
            name = label(head.get("source_label", head["text"]))
            if not name:
                continue
            peers = [o for o in observations if o["source"] == obs["source"] and o[fixed] == obs[fixed]]
            for source_axis, actual in obs["context"].items():
                observed = {label(o["context"].get(source_axis, "")) for o in peers} - {""}
                if label(actual) == name:
                    obs["matched"].append(f"{axis}={source_axis}")
                elif len(observed) > 1 and name in observed:
                    raise ValueError(f"table cell ({r+1},{c+1}), {obs['ref']}: {axis} {head['text']!r} "
                                     f"conflicts with source {source_axis} {actual!r}; check group/value pairing")
    return [{**o, "row": o["row"]+1, "column": o["column"]+1,
             "status": "matched" if o["matched"] else "review labels"} for o in observations]


def named_values(categories, excerpt):
    """Only use an explicit condition-value association or a directional before/after pair."""
    text = measurements(excerpt)
    values = []
    for name in categories:
        pattern = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(name) +
                             r"(?![A-Za-z_])\s*(?:[:=：]|为|是|was\b|is\b)?\s*", re.I)
        hits = set()
        for match in pattern.finditer(text):
            m = QUANTITY.match(text, match.end())
            if m:
                # A run of numbers is a table row, not a named measurement.
                if re.match(r"\s+[+−-]?\d", text[m.end():]):
                    return None
                hits.add(endpoint(m.group()))
        if len(hits) != 1 or None in hits:
            break
        values.append(hits.pop())
    if len(values) == len(categories):
        return tuple(values)
    if len(categories) == 2:
        names = [label(n) for n in categories]
        before = {"before","baseline","前","调整前","处理前","干预前","实验前","基线"}
        after = {"after","follow-up","后","调整后","处理后","干预后","实验后","随访"}
        pairs = {(a,b) for a,b,_ in ordered_changes(text)}
        if len(pairs) == 1:
            pair = pairs.pop()
            if names[0] in before and names[1] in after:
                return pair
            if names[1] in before and names[0] in after:
                return pair[::-1]
    return None


def chart_review(chart, citations, title):
    """Inspect a copied chart without changing its data, workbook, error bars or style."""
    if len(chart.plots) != 1 or len(chart.series) != 1:
        return {"status":"review", "reason":"check each series separately", "issues":[]}
    try:
        categories = [str(c.label).strip() for c in chart.plots[0].categories]
        series = chart.series[0]
        actual = list(series.values)
        name = series.name or ""
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        return {"status":"review", "reason":"no readable category/value pairs", "issues":[]}
    result = {"series":name, "categories":categories, "values":actual,
              "comparisons":[], "issues":[], "status":"review"}
    if (len(categories) < 2 or len(categories) != len(actual) or not all(categories)
            or len(set(categories)) != len(categories)):
        return result
    unit = re.search(r"[(（\[]([^()（）\[\]]+)[)）\]]\s*$", name)
    unit = normalized(unit[1]) if unit else None
    for ref, text in [*citations, ("slide title",title)]:
        expected = named_values(categories, text)
        if not expected:
            continue
        result["comparisons"].append({"ref":ref, "values":[str(n)+u for n,u in expected]})
        for category, value, (number, suffix) in zip(categories, actual, expected, strict=True):
            # Native percentages may be stored as fractions. Do not infer a scale from the name alone.
            if suffix in ("%", "‰") and value is not None and Decimal(str(value)) * (100 if suffix == "%" else 1000) == number:
                result["issues"].append(f"{name}, {category}: verify percentage axis scale vs {ref} {number}{suffix}")
            elif ((unit and suffix and suffix != unit) or value is None or Decimal(str(value)) != number):
                result["issues"].append(f"{name}, {category}: chart {value} vs {ref} {number}{suffix}")
    if result["issues"]:
        result["status"] = "conflict"
    elif any(c["ref"] != "slide title" for c in result["comparisons"]):
        result["status"] = "matched"
    return result
