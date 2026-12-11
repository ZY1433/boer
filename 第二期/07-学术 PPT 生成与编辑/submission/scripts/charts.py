"""Build a native PowerPoint category chart from individually sourced values."""
import math
import re
import unicodedata
from collections import defaultdict
from decimal import Decimal

from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.util import Pt


def point_value(point, entries, unit):
    ref = point["ref"]
    record = entries[ref]
    quoted = unicodedata.normalize("NFKC", record.get("quote", "")).strip().replace("−", "-")
    value = point["value"]
    if value is None and quoted.casefold() in {"na", "n/a", "missing", "缺测", "—"}:
        return None
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{ref}: chart needs a finite number or an explicitly missing observation")
    match = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*)", quoted)
    if not match or Decimal(match[1]) != Decimal(str(value)):
        raise ValueError(f"{ref}: chart value {value} differs from source cell {quoted!r}")
    if match[2] and match[2] != unicodedata.normalize("NFKC", unit):
        raise ValueError(f"{ref}: source unit {match[2]!r} differs from chart unit {unit!r}")
    return value


def category_columns(block, entries, sources, labels):
    """Resolve the group column per source. Old plans can be inferred from exact labels."""
    expected = defaultdict(set)
    measures = defaultdict(set)
    for series in block["series"]:
        for label, point in zip(labels, series["points"], strict=True):
            entry = entries[point["ref"]]
            expected[entry["source"]].add(label)
            measures[entry["source"]].add(entry.get("column"))

    columns = {}
    for source, groups in expected.items():
        rows = sources[source].get("records", [])
        header = rows[0] if rows else []
        if "category_column" in block:
            name = block["category_column"]
            if not isinstance(name, str) or not name.strip() or header.count(name) != 1:
                raise ValueError(f"{source}: expected one category column named {name!r}")
            columns[source] = (header.index(name), "declared")
            continue
        candidates = []
        for i, name in enumerate(header):
            if name in measures[source] or header.count(name) != 1:
                continue
            observed = {row[i].strip() for row in rows[1:] if len(row) > i}
            if groups <= observed:
                candidates.append(i)
        if len(candidates) == 1:
            columns[source] = (candidates[0], "inferred")
    return columns


def chart_bindings(block, entries, sources):
    displayed = [str(category).strip() for category in block["categories"]]
    aliases = block.get("category_aliases", {})
    if not isinstance(aliases, dict) or set(aliases) - set(displayed):
        raise ValueError("category_aliases must map actual display labels to their source labels")
    if aliases and ("category_column" not in block or any(not isinstance(v, str) or not v.strip() for v in aliases.values())):
        raise ValueError("translated labels need category_column and nonempty source labels")
    labels = [aliases.get(label, label).strip() for label in displayed]
    columns = category_columns(block, entries, sources, labels)
    bindings = []
    for series in block["series"]:
        for shown, expected, point in zip(displayed, labels, series["points"], strict=True):
            ref = point["ref"]
            entry = entries[ref]
            source = entry["source"]
            rows = sources[source].get("records", [])
            value_column = entry.get("column")
            requested = series.get("value_column")
            if requested is None and value_column and rows and series["name"] in rows[0]:
                requested = series["name"]
            if requested is not None and (not value_column or requested != value_column):
                raise ValueError(f"{ref}: series {series['name']!r} expects value column {requested!r}, cited {value_column!r}")
            binding = {"category": shown, "series": series["name"], "value": point["value"], "ref": ref,
                       "source": source, "at": entry["at"], "value_column": value_column,
                       "value_column_matched": requested is not None, "category_check": "review"}
            if "category_column" in block and not value_column:
                raise ValueError(f"{ref}: bind the value to a CSV/TSV record and column")
            if source in columns and value_column:
                idx, method = columns[source]
                row = rows[entry["at"] - 1]
                actual = row[idx] if idx < len(row) else None
                if actual is None or expected != actual.strip():
                    raise ValueError(f"{ref}: chart category {shown!r} expects {expected!r}, "
                                     f"but {source} record {entry['at']}, column {rows[0][idx]!r} contains {actual!r}")
                binding.update(category_check=method, category_column=rows[0][idx], source_category=actual)
            bindings.append(binding)
    return bindings


def add_chart(slide, target, block, entries, sources):
    types = {"column": XL_CHART_TYPE.COLUMN_CLUSTERED, "line": XL_CHART_TYPE.LINE_MARKERS}
    categories, series, unit = block["categories"], block["series"], block["unit"]
    if not categories or not series or not unit.strip() or any(not str(c).strip() for c in categories):
        raise ValueError("chart requires categories, named series and a measurement unit")
    data = CategoryChartData()
    data.categories = categories
    refs = []
    texts = [str(c) for c in categories] + [unit]
    for item in series:
        points = item["points"]
        if not item["name"].strip() or len(points) != len(categories):
            raise ValueError("each chart series needs a name and one point per category")
        data.add_series(item["name"], [point_value(p, entries, unit) for p in points])
        refs.extend(p["ref"] for p in points)
        texts.append(item["name"])
    bindings = chart_bindings(block, entries, sources)
    chart = slide.shapes.add_chart(types[block["type"]], target.left, target.top,
                                   target.width, target.height, data).chart
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.BOTTOM
    chart.legend.include_in_layout = False
    chart.value_axis.has_title = True
    chart.value_axis.axis_title.text_frame.text = unit
    # Proportional bar comparisons need a zero baseline. Retain automatic bounds for signed data.
    if block["type"] == "column" and all(p["value"] is None or p["value"] >= 0
                                         for s in series for p in s["points"]):
        chart.value_axis.minimum_scale = 0
    if block.get("show_values", True):
        chart.plots[0].has_data_labels = True
        labels = chart.plots[0].data_labels
        labels.show_value = True
        labels.position = XL_LABEL_POSITION.OUTSIDE_END if block["type"] == "column" else XL_LABEL_POSITION.ABOVE
        labels.font.size = Pt(12)
    target._element.getparent().remove(target._element)
    return texts, refs, bindings
