"""Resolve the values, denominators, conditions and labels of one comparison from its source rows."""
from decimal import Decimal, InvalidOperation, localcontext


def number(cell, location):
    try:
        value = Decimal(cell.strip().replace("−", "-"))
    except (AttributeError, InvalidOperation):
        raise ValueError(f"{location}: expected a numeric cell, got {cell!r}") from None
    if not value.is_finite():
        raise ValueError(f"{location}: non-finite data")
    return value


def rows_for(chart, sources):
    refs = chart["rows"]
    if not isinstance(refs, list) or not 1 <= len(refs) <= 5 or len(set(refs)) != len(refs):
        raise ValueError("comparison needs 1–5 distinct row references; use a custom figure for a larger dataset")
    kind = chart["kind"]
    if kind not in ("measurement", "fraction"):
        raise ValueError(f"unknown chart kind: {kind}")
    cols = chart["columns"]
    needed = {"label", "condition", "measure"} | ({"unit", "value"} if kind == "measurement" else {"numerator", "denominator"})
    interval = {"low", "high", "interval"}
    if interval & cols.keys():
        if kind != "measurement" or not interval <= cols.keys():
            raise ValueError("an interval requires measurement columns low, high and interval (source type)")
        needed.update(interval)
    if needed != cols.keys() or len({cols[k] for k in needed}) != len(needed):
        raise ValueError(f"{kind}: supply distinct columns for {sorted(needed)}")
    items = []
    for ref in refs:
        if ref not in sources or "row" not in sources[ref]:
            raise ValueError(f"{ref}: select a unique CSV/TSV row or a PDF table cell")
        raw = sources[ref]["row"]
        cells = {k: (raw.get(cols[k]) or "").strip() for k in needed}
        if not all(cells.values()):
            raise ValueError(f"{ref}: missing column or empty cell in {cols}")
        if kind == "fraction":
            a = number(cells["numerator"], ref)
            b = number(cells["denominator"], ref)
            if not 0 <= a <= b or b <= 0 or a != a.to_integral_value() or b != b.to_integral_value():
                raise ValueError(f"{ref}: count fraction requires integer 0 <= numerator <= positive denominator")
            with localcontext() as ctx:
                ctx.prec = 36
                value = 100 * a / b
            display = f"{value:.1f}% ({a:f}/{b:f})"
            cells["unit"] = "%"
        else:
            value = number(cells["value"], ref)
            display = f"{cells['value']} {cells['unit']}"
        item = dict(ref=ref, cells=cells, value=value, display=display)
        if "interval" in needed:
            lower, upper = (number(cells[k], ref) for k in ("low","high"))
            if lower > upper:
                raise ValueError(f"{ref}: interval endpoints are reversed")
            item.update(bounds=(lower,upper), display=f"{display} [{cells['low']}, {cells['high']}]")
        items.append(item)
    common = ["condition", "measure", "unit"]
    if "interval" in needed:
        common.append("interval")
    for key in common:
        if len({r["cells"][key] for r in items}) != 1:
            raise ValueError(f"mixed {key}: split the comparison or provide a documented conversion")
    if len({r["cells"]["label"] for r in items}) != len(items):
        raise ValueError("repeated group label: include its distinguishing condition or make a separate panel")
    values = [r["value"] for r in items]
    values.extend(bound for row in items for bound in row.get("bounds", ()))
    low = min(Decimal(0), *values)
    high = Decimal(100) if kind == "fraction" else max(Decimal(0), *values)
    # A zero-only measurement has no nonzero scale; render its baseline and labels.
    return items, low, high
