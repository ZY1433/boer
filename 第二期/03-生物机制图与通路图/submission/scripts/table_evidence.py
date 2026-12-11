"""Resolve measurements in UTF-8 CSV/TSV tables by column names and row keys."""
from bisect import bisect_right
import csv
from decimal import Decimal, InvalidOperation
import hashlib
from io import StringIO
import re
from typing import NamedTuple


class Reading(NamedTuple):
    text: str
    bin_index: int | None
    source: str | None
    review: str | None


def table_delimiter(filename):
    name = str(filename).lower()
    if name.endswith((".tsv", ".tab.txt")):
        return "\t"
    if name.endswith(".csv"):
        return ","
    return None


class SourceTable:
    def __init__(self, path):
        data = path.read_bytes()
        self.sha256 = hashlib.sha256(data).hexdigest()
        delimiter = table_delimiter(path.name)
        if delimiter is None:
            raise ValueError(f"unsupported table format: {path.name}")
        reader = csv.reader(StringIO(data.decode("utf-8-sig"), newline=""), delimiter=delimiter, strict=True)
        self.header = next(reader, [])
        self.rows = []
        for number, row in enumerate(reader, 2):
            if not row:
                continue
            if len(row) != len(self.header):
                raise ValueError(f"{path.name}: record {number} has {len(row)} fields, expected {len(self.header)}")
            self.rows.append((number, row))
        self.indices = {}

    def column(self, name):
        if not isinstance(name, str) or not name or self.header.count(name) != 1:
            raise ValueError(f"missing or ambiguous table column {name!r}")
        return self.header.index(name)

    def cell(self, spec):
        if not isinstance(spec, dict) or set(spec) - {"match", "column", "unit_column", "unit_in_header"}:
            raise ValueError("invalid cell selector fields")
        if "unit_in_header" in spec and type(spec["unit_in_header"]) is not bool:
            raise ValueError("unit_in_header must be a boolean")
        match = spec["match"]
        if not isinstance(match, dict) or not match or not all(isinstance(v, str) for v in match.values()):
            raise ValueError("cell.match needs column names and exact string keys")
        names = sorted(match)
        columns = tuple(self.column(name) for name in names)
        if columns not in self.indices:
            index = {}
            for number, row in self.rows:
                key = tuple(row[i] for i in columns)
                index[key] = None if key in index else (number, row)
            self.indices[columns] = index
        key = tuple(match[name] for name in names)
        index = self.indices[columns]
        if key not in index:
            raise ValueError(f"no table record matches {match!r}")
        if index[key] is None:
            raise ValueError(f"multiple table records match {match!r}; include a condition or replicate key")
        number, row = index[key]
        name = spec["column"]
        value = row[self.column(name)].strip()
        # A unit column or an explicitly bracketed header can substantiate the unit.
        unit = None
        if "unit_column" in spec:
            unit = row[self.column(spec["unit_column"])].strip()
        if spec.get("unit_in_header"):
            suffix = re.search(r"(?:\[([^\[\]]+)\]|\(([^()]+)\))\s*$", name)
            if not suffix:
                raise ValueError(f"no bracketed unit at the end of header {name!r}")
            header_unit = (suffix[1] or suffix[2]).strip()
            if unit and header_unit != unit:
                raise ValueError(f"unit column {unit!r} differs from header unit {header_unit!r}")
            unit = header_unit
        return {"record":number, "column":name, "match":match, "text":value, "unit":unit}


def measurement(node, sources, scale):
    """Return printed text, bin index, verified source ID and any review note."""
    refs = node["evidence"]
    bound = [ref for ref in refs if "resolved_cell" in sources[ref]]
    ref = node.get("measurement_source")
    manual = "measurement" in node
    if ref is None and not manual:
        return None
    if scale is None or "value" in node or "class" in node:
        raise ValueError(f"{node['id']}: measurement needs a numeric scale and exclusive use of the fill channel")
    if ref is None and bound:
        if len(bound) != 1:
            raise ValueError(f"{node['id']}: select one measurement_source from the cell references")
        ref = bound[0]
    if ref is not None and ref not in bound:
        raise ValueError(f"{node['id']}: measurement_source {ref!r} must be a resolved cell in node evidence")
    unit = scale["unit"]
    if not isinstance(unit, str):
        raise ValueError("scale.unit must be a string")
    reported = None
    if manual:
        if type(node["measurement"]) not in (int, float):
            raise ValueError(f"{node['id']}: expected a numeric measurement")
        reported = Decimal(str(node["measurement"]))
        if not reported.is_finite():
            raise ValueError(f"{node['id']}: nonfinite measurement")
    issue = None
    if ref is None:
        raw = str(node["measurement"])
        actual = reported
        if any(table_delimiter(sources[r].get("file", "")) for r in refs):
            issue = "tabular measurement lacks a resolved cell; verify the row, column and unit"
    else:
        cell = sources[ref]["resolved_cell"]
        raw = cell["text"]
        location = f"{node['id']}: {ref} record {cell['record']}, column {cell['column']!r}"
        observed_unit = cell["unit"]
        if observed_unit and observed_unit != unit:
            raise ValueError(f"{location}: source unit {observed_unit!r} differs from scale unit {unit!r}")
        if raw.casefold() in {"", "na", "n/a", "nan", "null", "nd", "—"}:
            if manual:
                raise ValueError(f"{location}: supplied measurement contradicts missing source value {raw!r}")
            # Preserve the source's exact missing/censored code. ND need not mean zero.
            return Reading(raw or "No value", None, ref, f"source has no numeric value ({raw!r}); no bin assigned")
        try:
            actual = Decimal(raw)
        except InvalidOperation as exc:
            raise ValueError(f"{location}: expected a numeric cell, found {raw!r}") from exc
        if not actual.is_finite():
            raise ValueError(f"{location}: nonfinite source value {raw!r}")
        if manual and reported != actual:
            raise ValueError(f"{location}: supplied {reported} differs from source {raw}")
        if unit and not observed_unit:
            return Reading(raw, None, ref, "source unit is unavailable; verify before assigning a bin")
    thresholds = [Decimal(str(value)) for value in scale["bounds"]]
    return Reading(f"{raw} {unit}".strip(), bisect_right(thresholds, actual), ref, issue)
