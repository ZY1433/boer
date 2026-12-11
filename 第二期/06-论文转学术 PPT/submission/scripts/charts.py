"""Build a native PowerPoint category chart from individually sourced values."""
import math
import re
import unicodedata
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


def add_chart(slide, target, block, entries):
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
    return texts, refs
