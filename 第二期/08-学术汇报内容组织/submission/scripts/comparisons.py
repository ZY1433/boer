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


def comparison(spec, sources, entries):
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
    else:
        difference = "The values are equal." if not diff else f"The latter is {abs(diff)}{gap_unit} {'higher' if diff > 0 else 'lower'}."
        prefix = "" if stated_in_metric else f"For {fixed}, "
        statement = f"{prefix}{metric} was {values[0]}{unit} for {labels[0]} and {values[1]}{unit} for {labels[1]}. {difference}"
    locators = sorted(cell["at"] for cell in cells)
    label = " · ".join(dict.fromkeys([metric, fixed, f"{labels[0]} / {labels[1]}"]))
    return {"source": spec["source"], "at": locators[0], **({"through": locators[1]} if locators[0] != locators[1] else {}),
            "label": label, "unit": source["unit"], "sha256": source["sha256"],
            "check": "computed from addressed table cells", "metric_ref": spec["metric_ref"], "cells": cells,
            "difference": str(diff), "difference_unit": gap_unit.strip(), "derived_text": statement}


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
    claims = [q["answer"] for q in bound["qa"]]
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
            expected = entry["derived_text"]
            if "text" in claim and claim["text"] != expected:
                raise ValueError(f"{key}: supplied text differs from the source-derived comparison")
            claim.update(text=expected, refs=list(dict.fromkeys([key, entry["metric_ref"], *claim.get("refs", [])])))
    return bound
