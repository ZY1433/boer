"""Read a pair of scalar table cells by their headers and verbalise the measured difference."""
import copy
from decimal import Decimal
import re

import fitz

from sources import normalized


def unique(items, label):
    if len(items) != 1:
        raise ValueError(f"{label}: expected one match, found {len(items)}")
    return items[0]


def pdf_pair(path, page_number, region, pairs):
    if not (len(region) == 4 and 0 <= region[0] < region[2] <= 1 and 0 <= region[1] < region[3] <= 1):
        raise ValueError("table_box must bound a single table in normalised page coordinates")
    with fitz.open(path) as doc:
        page = doc[page_number - 1]
        width, height = page.rect.width, page.rect.height
        clip = fitz.Rect(region[0]*width, region[1]*height, region[2]*width, region[3]*height) * page.derotation_matrix
        words = page.get_text("words", clip=clip)

        def header(label):
            matches = []
            for rect in page.search_for(label, clip=clip):
                # search_for also finds substrings inside words. Require full
                # printed labels, so 'plain' cannot silently bind to 'plain-34'.
                inside = [w[4] for w in words if rect.contains(fitz.Point((w[0]+w[2])/2, (w[1]+w[3])/2))]
                if normalized(" ".join(inside)) == normalized(label):
                    matches.append(rect)
            return unique(matches, f"PDF page {page_number} header {label!r}")

        cells = []
        for row, column in pairs:
            row_box, col_box = header(row), header(column)
            hits = []
            row_tokens = []
            for x0, y0, x1, y1, text, *_ in words:
                cy, cx = (y0 + y1)/2, (x0 + x1)/2
                if x0 < row_box.x1 or y0 < col_box.y1 or not row_box.y0 <= cy <= row_box.y1:
                    continue
                row_tokens.append(text)
                if col_box.x0 <= cx <= col_box.x1 or x0 <= (col_box.x0+col_box.x1)/2 <= x1:
                    rect = fitz.Rect(x0, y0, x1, y1) * page.rotation_matrix
                    hits.append({"raw": text, "cell_box": [rect.x0/width, rect.y0/height,
                                                            rect.x1/width, rect.y1/height]})
            # Uncertainty often sits just to the right of a narrow column title.
            # Retain the original table if a one-number reading would omit it.
            row_text = " ".join(row_tokens)
            if re.search(r"±|\+/[-−]|\bCI\b|[\[(]\s*[−+\-]?\d|\d\s*[–—]\s*\d", row_text, flags=re.I):
                raise ValueError(f"PDF page {page_number} row {row!r} includes uncertainty or a range; retain the original table")
            cell = unique(hits, f"PDF page {page_number} [{row}, {column}]")
            cells.append({**cell, "row": row, "column": column, "at": page_number})
        return cells


def csv_pair(records, row_key, pairs):
    headings = records[0]
    def column_index(label):
        return unique([i for i, h in enumerate(headings) if h == label], f"CSV header {label!r}")
    key = column_index(row_key)
    cells = []
    for row, column in pairs:
        col = column_index(column)
        at, record = unique([(i, r) for i, r in enumerate(records[1:], 2) if key < len(r) and r[key] == row],
                            f"CSV {row_key}={row!r}")
        if col >= len(record):
            raise ValueError(f"CSV record {at} lacks column {column!r}")
        cells.append({"row": row, "column": column, "raw": record[col], "at": at})
    return cells


def across_conditions(spec, sources, entries):
    """Hold the metric and pair constant; compare within each named stratum only."""
    axis = spec["across"]
    if axis not in ("rows", "columns"):
        raise ValueError("across must be rows or columns")
    keys = spec[axis]
    pair_axis = "columns" if axis == "rows" else "rows"
    if (not isinstance(keys, list) or len(keys) < 2
            or not all(isinstance(k, str) and k.strip() for k in keys)
            or len(set(map(normalized, keys))) != len(keys)
            or len(spec[pair_axis]) != 2):
        raise ValueError("across needs distinct conditions and exactly two common groups")
    single = {k: v for k, v in spec.items() if k != "across"}
    parts = [comparison({**single, axis: [key]}, sources, entries) for key in keys]
    first = parts[0]
    a, b = first["labels"]
    metric, unit = first["metric"], first["difference_unit"]
    signs = {}
    values = []
    for part in parts:
        val = Decimal(part["difference"])
        values.append(val)
        signs.setdefault((val > 0) - (val < 0), part["fixed"])
    zh = spec.get("lang", "zh") == "zh"
    if -1 in signs and 1 in signs:
        pattern = "reversal"
        title = f"{metric}的高低次序在不同条件下反转" if zh else f"The ordering of {metric} reverses across conditions"
        speech = (f"在{signs[-1]}时，{b}更低。换成{signs[1]}，更低的却是{a}。只看其中一行就会错过这个反例。"
                  if zh else f"{b} is lower for {signs[-1]}, but {a} is lower for {signs[1]}. Read the two rows together.")
    elif len(signs) == 1 and 0 in signs:
        pattern = "all_tied"
        title = f"所列条件下两组的{metric}读数均相同" if zh else f"{metric} matches in every row shown"
        speech = ("逐行看，两列在表中精度下都相同。更小的差别还要看原始读数。"
                  if zh else "The values match at the precision shown. Smaller differences would require the original readings.")
    else:
        lower, other = (b, a) if -1 in signs else (a, b)
        if 0 in signs:
            pattern = "partial_tie"
            title = (f"所列条件下{lower}的{metric}较低或持平" if zh else
                     f"{lower} has lower or equal {metric} in the rows shown")
            speech = (f"{signs[0]}时两组读数相同。其余所列条件下，{lower}低于{other}。"
                      if zh else f"The groups tie for {signs[0]}. In the other rows shown, {lower} is lower than {other}.")
        else:
            pattern = "consistent"
            title = (f"所列条件下{lower}的{metric}均较低" if zh else f"{lower} has lower {metric} in each row shown")
            speech = (f"先在每个条件内比较，{lower}都低于{other}。没有测到的条件仍需另行核实。"
                      if zh else f"Within each row {lower} is lower than {other}. Untested conditions remain open.")
    question = (f"在不同条件下，{a}与{b}的{metric}相差多少？" if zh
                else f"How does {metric} differ between {a} and {b} in each condition?")
    suffix = {"个百分点": "百分点", "percentage points": "pp"}.get(unit, unit)
    forms = {"headline": title, "reading": speech, "question": question, "condition": "条件" if zh else "Condition",
             "detail": ("" if zh else " ").join(p["derived_text"] for p in parts),
             "metric": metric, "first_label": a, "second_label": b,
             "delta_label": ("后−前" if zh else "Right − left") + (f" ({suffix})" if suffix else "")}
    if zh and pattern == "reversal":
        lower = values[keys.index(signs[-1])]
        higher = values[keys.index(signs[1])]
        gaps = list(map(abs, values))
        smallest = min(gaps)
        middle = ""
        nearest = keys[gaps.index(smallest)]
        if smallest and gaps.count(smallest) == 1 and nearest not in (signs[-1], signs[1]):
            middle = f"{nearest}时，差距最小，只有 {smallest} {unit}。"
        forms["walkthrough"] = (f"沿最后一列找正负号变化的位置。以{a}为参照，"
                                f"{signs[-1]}时，{b}低 {abs(lower)} {unit}。"
                                f"到了{signs[1]}，同一组反而高 {higher} {unit}。{middle}"
                                "把这些条件合成一个数，就看不出排序反转。")
    for i, (part, value) in enumerate(zip(parts, values), 1):
        forms.update({f"row{i}": part["fixed"], f"left{i}": part["forms"]["first"],
                      f"right{i}": part["forms"]["second"], f"delta{i}": f"{value:+f}" if value else "0"})
    cells = [cell for part in parts for cell in part["cells"]]
    lo, hi = min(c["at"] for c in cells), max(c["at"] for c in cells)
    return {"source": first["source"], "at": lo, **({"through": hi} if hi != lo else {}),
            "label": " · ".join([metric, f"{a} / {b}", " / ".join(keys)]),
            "unit": first["unit"], "sha256": first["sha256"], "check": "within-condition contrasts",
            "metric_ref": first["metric_ref"], "cells": cells, "pattern": pattern, "metric": metric,
            "conditions": [{"label": k, "difference": str(v)} for k, v in zip(keys, values)],
            "difference_unit": unit, "labels": [a, b], "forms": forms, "derived_text": forms["detail"]}


def condition_rows(key, entry):
    def row(*fields):
        return [{"comparison": key, "form": field} for field in fields]
    return [row("condition", "first_label", "second_label", "delta_label")] + [
        row(f"row{i}", f"left{i}", f"right{i}", f"delta{i}") for i in range(1, len(entry["conditions"])+1)]


def comparison(spec, sources, entries):
    if "across" in spec:
        return across_conditions(spec, sources, entries)
    source = sources[spec["source"]]
    metric_ref = entries[spec["metric_ref"]]
    metric, unit = spec["metric"], spec.get("unit", "")
    if (not isinstance(metric, str) or not metric.strip() or metric_ref["source"] != spec["source"]
            or any(normalized(s) not in normalized(metric_ref.get("quote", "")) for s in (metric, unit))):
        raise ValueError("metric and unit need a verified original heading or caption")
    rows, columns = spec["rows"], spec["columns"]
    if (not isinstance(rows, list) or not isinstance(columns, list)
            or (len(rows), len(columns)) not in {(1, 2), (2, 1)}
            or any(not isinstance(s, str) or not s.strip() for s in rows + columns)
            or len(set(rows)) != len(rows) or len(set(columns)) != len(columns)):
        raise ValueError("compare two distinct rows within one column or two distinct columns within one row")
    pairs = [(r, c) for r in rows for c in columns]
    if source["unit"] == "PDF page":
        at = spec["at"]
        if type(at) is not int or not 1 <= at <= len(source["units"]) or metric_ref["at"] != at:
            raise ValueError("table and metric evidence must share a valid physical PDF page")
        cells = pdf_pair(source["path"], at, spec["table_box"], pairs)
    elif source["unit"] == "record":
        cells = csv_pair(source["records"], spec["row_key"], pairs)
    else:
        raise ValueError("a computed comparison needs a text PDF table or CSV/TSV records")
    values = []
    for cell in cells:
        raw = cell["raw"].strip().replace("−", "-")
        if unit and raw.endswith(unit):
            raw = raw[:-len(unit)].strip()
        if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", raw):
            raise ValueError(f"{cell['row']} / {cell['column']}: expected one scalar, found {cell['raw']!r}")
        values.append(Decimal(raw))
    diff = values[1] - values[0]
    labels, fixed = (columns, rows[0]) if len(rows) == 1 else (rows, columns[0])
    lang = spec.get("lang", "zh")
    if lang not in ("zh", "en"):
        raise ValueError("comparison lang must be zh or en")
    gap_unit = (" 个百分点" if lang == "zh" else " percentage points") if unit == "%" else unit
    stated_in_metric = normalized(fixed) in {normalized(metric), normalized(f"{metric} ({unit})")}
    if lang == "zh":
        difference = "两者相同" if not diff else f"后者{'高' if diff > 0 else '低'} {abs(diff)}{gap_unit}"
        prefix = "" if stated_in_metric else f"{fixed} 条件下，"
        statement = f"{prefix}{labels[0]}的{metric}为 {values[0]}{unit}，{labels[1]}为 {values[1]}{unit}，{difference}。"
        direction = "相同" if not diff else ("高" if diff > 0 else "低")
        headline = (f"{labels[1]}与{labels[0]}的{metric}相同" if not diff else
                    f"{labels[1]}的{metric}比{labels[0]}{direction} {abs(diff)}{gap_unit}")
        axis = "行" if len(rows) == 1 else "列"
        guide = f"请看{metric}。" if stated_in_metric else f"请看 {fixed} 这一{axis}。"
        reading = f"{guide}比较{labels[0]}和{labels[1]}，{difference}。"
        question = f"{prefix}{labels[0]}与{labels[1]}的{metric}相差多少？"
    else:
        difference = "The values are equal." if not diff else f"The latter is {abs(diff)}{gap_unit} {'higher' if diff > 0 else 'lower'}."
        prefix = "" if stated_in_metric else f"For {fixed}, "
        statement = f"{prefix}{metric} was {values[0]}{unit} for {labels[0]} and {values[1]}{unit} for {labels[1]}. {difference}"
        headline = (f"{labels[1]} and {labels[0]} have equal {metric}" if not diff else
                    f"{metric} is {abs(diff)}{gap_unit} {'higher' if diff > 0 else 'lower'} for {labels[1]} than for {labels[0]}")
        reading = (f"{prefix}start with {labels[0]} at {values[0]}{unit}. Now read the same metric for "
                   f"{labels[1]} at {values[1]}{unit}. {difference}")
        reading = reading[0].upper() + reading[1:]
        context = "" if stated_in_metric else f" for {fixed}"
        question = f"How does {metric} differ between {labels[0]} and {labels[1]}{context}?"
    if not stated_in_metric:
        headline = f"{fixed} · {headline}"
    locators = sorted(cell["at"] for cell in cells)
    label = " · ".join(dict.fromkeys([metric, fixed, f"{labels[0]} / {labels[1]}"]))
    return {"source": spec["source"], "at": locators[0], **({"through": locators[1]} if locators[0] != locators[1] else {}),
            "label": label, "unit": source["unit"], "sha256": source["sha256"],
            "check": "computed from addressed table cells", "metric_ref": spec["metric_ref"], "cells": cells,
            "difference": str(diff), "difference_unit": gap_unit.strip(), "derived_text": statement,
            "labels": labels, "metric": metric, "fixed": fixed,
            "forms": {"detail": statement, "headline": headline, "reading": reading, "question": question,
                      "first_label": labels[0], "second_label": labels[1], "metric": metric,
                      "first": f"{values[0]}{unit}", "second": f"{values[1]}{unit}"}}


def check_direction(text, refs, entries):
    """Catch explicit reversed labels. Free-form explanations still require human review."""
    for key in refs:
        item = entries[key]
        if "forms" not in item or text in item["forms"].values() or "conditions" in item:
            continue
        a, b = item["labels"]
        metric, diff = item["metric"], Decimal(item["difference"])
        for label, delta in ((a, -diff), (b, diff)):
            subject = re.escape(label) + r"\s*的?\s*" + re.escape(metric)
            for token, sign in ((r"高|大", 1), (r"低|小", -1)):
                if sign * delta > 0:
                    continue
                zh = subject + rf"\s*(?:更|较)(?:{token})"
                en = re.escape(label) + r"\s+(?:has|had)\s+" + ("higher" if sign > 0 else "lower") + r"\s+" + re.escape(metric)
                if re.search(zh + "|" + en, text, re.I):
                    raise ValueError(f"{key}: direction conflicts with table; use a bound headline or check {text!r}")


def bind(plan, sources, entries):
    """Expand only claim fields; keep the original replay program and source quotations intact."""
    if not plan.get("comparisons"):
        return plan
    for key, spec in plan["comparisons"].items():
        if key in entries:
            raise ValueError(f"duplicate evidence ID {key}")
        try:
            entries[key] = comparison(spec, sources, entries)
        except (KeyError, ValueError) as exc:
            raise ValueError(f"comparison {key}: {exc}") from exc
    bound = copy.deepcopy(plan)
    claims = []
    for question in bound["qa"]:
        claims.append(question["answer"])
        if isinstance(question["question"], dict):
            key = question["question"]["comparison"]
            if key != question["about"] or key not in plan["comparisons"]:
                raise ValueError("an automatic question must use the anchored comparison")
            question["question"] = entries[key]["forms"]["question"]
    for slide in bound["slides"]:
        claims.extend((slide["title"], slide["spoken"]))
        for block in slide["blocks"]:
            claims.extend(block.get("lines", []))
            for row in block.get("rows", []):
                claims.extend(row)
    for claim in claims:
        if "comparison" in claim:
            key = claim["comparison"]
            entry = entries[key]
            form = claim.get("form", "detail")
            if form not in entry["forms"] or form == "question":
                raise ValueError(f"{key}: invalid comparison form {form!r}")
            expected = entry["forms"][form]
            if "text" in claim and claim["text"] != expected:
                raise ValueError(f"{key}: supplied text differs from the source-derived comparison")
            claim.update(text=expected, refs=list(dict.fromkeys([key, entry["metric_ref"], *claim.get("refs", [])])))
        elif "refs" in claim:
            check_direction(claim["text"], claim["refs"], entries)
    return bound
