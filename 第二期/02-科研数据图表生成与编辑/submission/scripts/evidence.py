"""Conservative cross-checks for explicit source labels, never an implicit unit conversion."""
import re
import warnings


ERROR_TYPES = {
    "SD": r"(?<![a-z])(?:s\.?d|std|stdev|stddev|standard deviation)(?![a-z])|标准差",
    "SEM": r"(?<![a-z])(?:s\.?e\.?m|se|standard error(?: of the mean)?)(?![a-z])|标准误",
    "CI": r"(?<![a-z])(?:ci|confidence interval)(?![a-z])|置信区间",
}
SAMPLE = re.compile(r"(?<![a-zA-Z])n\s*[=＝]\s*(\d+)(?![\d.])")
UNIT = re.compile(r"(?:[npuμmkM]?(?:V|A|W|Hz|Pa|M|mol|g|L|J|s|m|F)|min|h|%|°C|K)"
                  r"(?:/(?:[muμn]?L|min|s|g|kg|m[²³]?))?")
IN_BRACKETS = re.compile(r"[(\[（]\s*(" + UNIT.pattern + r")\s*[)\]）]")
SUFFIX = re.compile(r"(?:^|[_\s])(" + UNIT.pattern + r")$")


def normalize(text):
    return text.strip().replace("µ", "μ").replace("℃", "°C")


def canonical_unit(name):
    value = normalize(name)
    return value.replace("u", "μ") if UNIT.fullmatch(value) else value


def unit(text):
    text = normalize(text)
    match = IN_BRACKETS.search(text) or SUFFIX.search(text)
    return canonical_unit(match.group(1)) if match else None


def error_types(text):
    return {name for name, pattern in ERROR_TYPES.items() if re.search(pattern, text, re.I)}


def validate_evidence(panel, rows):
    matrix = panel["kind"] == "heatmap"
    checks = [("value", "color_label")] if matrix else [("y", "ylabel")]
    if not matrix and panel["kind"] != "bar" and not panel.get("categorical_x"):
        checks.append(("x", "xlabel"))
    for channel, label in checks:
        units = panel.get("units", {})
        names = [channel]
        if channel == "y":
            names.extend(k for k in ("error", "lower", "upper") if k in panel)
        # A lone A, M or s can be a sample or variable name. A suffix like signal_mV is evidence.
        known = {k: unit(panel[k]) if len(panel[k].strip()) > 1 else None for k in names}
        displayed = normalize(panel.get(label, panel[channel]))
        known[label] = unit(displayed)
        if channel in units:
            declared = canonical_unit(units[channel])
            standalone = re.search(r"(?<![a-zA-Zμ])" + re.escape(declared) + r"(?![a-zA-Zμ])", displayed)
            if not declared or (known[label] != declared and not standalone):
                raise ValueError(f"{label} is missing declared unit {declared!r}")
            known["declared"] = declared
        elif known[channel] and not known[label]:
            warnings.warn(f"{panel['source']} {panel[channel]}: check {label} {displayed!r}, "
                          f"could not confirm source unit {known[channel]}", stacklevel=2)
        if len({u for u in known.values() if u}) > 1:
            raise ValueError(f"Conflicting units for {panel[channel]}: {known}. Convert the table explicitly.")

    for key in ("error", "lower", "upper"):
        if key in panel:
            original = error_types(panel[key])
            claimed = error_types(panel["error_meaning"])
            if original and claimed and original.isdisjoint(claimed):
                raise ValueError(f"{panel[key]} conflicts with error definition {panel['error_meaning']}")
    if panel.get("show_n") and "n" not in panel:
        raise ValueError("show_n requires a source n field")
    if "n" not in panel:
        return
    sizes = set()
    for row in rows:
        if row["y"] is None:
            continue
        raw = row["raw"]["n"]
        if (raw is None or not str(raw).strip()) and not panel.get("show_n"):
            continue
        if not re.fullmatch(r"[0-9]+(?:\.0+)?", str(raw).strip()) or int(str(raw).split(".")[0]) <= 0:
            raise ValueError(f"record {row['row']}, {panel['n']}: expected a positive integer sample size")
        row["sample_size"] = int(str(raw).split(".")[0])
        sizes.add(row["sample_size"])
    for key in ("title", "xlabel", "ylabel", "error_meaning"):
        claimed = {int(value) for value in SAMPLE.findall(panel.get(key, ""))}
        if claimed and claimed != sizes:
            raise ValueError(f"{key} claims n = {sorted(claimed)}, source sample sizes are {sorted(sizes)}")


def panel_caption(panel, rows):
    parts = [panel["error_meaning"]] if "error" in panel or "lower" in panel else []
    if panel.get("show_n"):
        sizes = {row["sample_size"] for row in rows if "sample_size" in row}
        if len(sizes) == 1:
            if not any(SAMPLE.search(panel.get(key, "")) for key in ("title", "xlabel", "ylabel", "error_meaning")):
                parts.append(f"n = {next(iter(sizes))}")
        else:
            for row in rows:
                if "sample_size" in row:
                    row["sample_label"] = f"n = {row['sample_size']}"
    return "   ".join(parts)
