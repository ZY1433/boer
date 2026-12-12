"""Recover numeric coordinates from the actual SVG ticks without reusing transData."""
import math
import re

from matplotlib.ticker import FixedLocator, FuncFormatter, MaxNLocator, NullFormatter

from svg_checks import SVG, text_value


def configure_log(axis):
    # With parse_math=False the default log formatter prints literal TeX in all three files.
    low, high = sorted(axis.get_view_interval())
    if math.log10(high) - math.log10(low) < 1.5:
        ticks = [v for v in MaxNLocator(nbins=5).tick_values(low, high) if low <= v <= high]
        if len(ticks) >= 2:
            axis.set_major_locator(FixedLocator(ticks))
    axis.set_major_formatter(FuncFormatter(lambda v, pos: f"{v:.12g}"))
    axis.set_minor_formatter(NullFormatter())


def calibration(ax, index, panel):
    """Attach stable IDs to the visible tick strokes and text, not the containing axis."""
    axes = {}
    for key, axis in (("x", ax.xaxis), ("y", ax.yaxis)):
        if key == "x" and (panel["kind"] == "bar" or panel.get("categorical_x")):
            continue
        low, high = sorted(axis.get_view_interval())
        ticks = []
        for tick in axis.get_major_ticks():
            if low <= tick.get_loc() <= high and tick.label1.get_text():
                gid = f"p{index}-{key}-tick{len(ticks)}"
                tick.tick1line.set_gid(gid)
                tick.label1.set_gid(gid+"-label")
                ticks.append(dict(id=gid, label=tick.label1.get_text()))
        offset = axis.get_offset_text()
        offset.set_gid(f"p{index}-{key}-offset")
        # Read the displayed multiplier and additive offset, e.g. 1e−3+1e6.
        text = offset.get_text().replace("−", "-")
        match = re.fullmatch(r"(1e[+-]?\d+)?([+-][\d.]+(?:e[+-]?\d+)?)?", text)
        if not match:
            raise ValueError(f"Unrecognized axis offset {text!r} on panel {index}, {key}")
        axes[key] = dict(scale=axis.get_scale(), ticks=ticks, factor=float(match[1] or 1),
                         offset=float(match[2] or 0), offset_id=offset.get_gid(),
                         offset_label=offset.get_text())
    return axes


def read_axes(groups, panel, report):
    result = {}
    for key, info in panel.get("svg_calibration", {}).items():
        oid = info["offset_id"]
        if (text_value(groups[oid]) if oid in groups else "") != info["offset_label"]:
            raise ValueError(f"SVG axis exponent or offset differs: {oid}")
        ticks = []
        logarithmic = info["scale"] == "log"
        for tick in info["ticks"]:
            gid = tick["id"]
            label = gid + "-label"
            if gid not in groups or label not in groups or text_value(groups[label]) != tick["label"]:
                raise ValueError(f"SVG tick label mismatch: {gid}")
            pos = float(groups[gid].find(".//"+SVG+"use").get(key))
            raw = float(text_value(groups[label]).replace("−", "-"))
            value = raw * info["factor"] + info["offset"]
            ticks.append((pos, math.log10(value) if logarithmic else value))
        if len(ticks) < 2 or ticks[0][1] == ticks[-1][1] or ticks[0][0] == ticks[-1][0]:
            report["uncalibrated_axes"].append(oid.removesuffix("-offset"))
            continue
        p0, v0 = ticks[0]
        pn, vn = ticks[-1]
        slope = (vn - v0) / (pn - p0)
        for pos, value in ticks[1:-1]:
            if abs((value - v0) / slope - (pos - p0)) > .03:
                raise ValueError(f"SVG ticks are inconsistent: {oid.removesuffix('-offset')}")
        result[key] = (p0, v0, slope, logarithmic)
    return result


def recover(axes, report, mark, positions):
    example = {"id": mark["id"]}
    for name, (pos, expected) in positions.items():
        axis = "x" if name == "x" else "y"
        if axis not in axes:
            continue
        p0, v0, slope, logarithmic = axes[axis]
        v = math.log10(expected) if logarithmic else expected
        error_pt = abs((v - v0) / slope - (pos - p0))
        if not math.isfinite(error_pt) or error_pt > .03:
            raise ValueError(f"Tick-based recovery disagrees with source: {mark['id']} {name}")
        observed = v0 + (pos - p0) * slope
        example[name] = 10.**observed if logarithmic else observed
        report["verified_values"] += 1
        report["max_error_pt"] = max(report["max_error_pt"], error_pt)
    if len(report["examples"]) < 6 and len(example) > 1:
        report["examples"].append(example)
