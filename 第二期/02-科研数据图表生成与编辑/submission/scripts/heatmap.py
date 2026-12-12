"""Render long-format, source-indexed numeric matrices as individual editable SVG cells."""
import math

import matplotlib as mpl
from matplotlib.patches import Patch, Rectangle
from layout import luminance

from svg_checks import SVG, coordinates, geometry, paint, text_value


def ordered_values(rows, field, requested, *, allow_absent=False):
    values = list(dict.fromkeys(r[field] for r in rows))
    if requested is None:
        return values
    if not isinstance(requested, list):
        raise ValueError(f"{field}_order must be a list")
    order = [str(v) for v in requested]
    missing, extra = set(values) - set(order), set(order) - set(values)
    if not order or len(set(order)) != len(order) or missing or (extra and not allow_absent):
        raise ValueError(f"{field}_order must include each observed category exactly once. "
                         f"Missing {sorted(missing)}, additional {sorted(extra)}")
    return order


def draw_matrix(ax, panel, rows, index):
    xs = ordered_values(rows, "x", panel.get("x_order"), allow_absent=True)
    ys = ordered_values(rows, "y", panel.get("y_order"), allow_absent=True)
    present = {}
    for row in rows:
        key = row["x"], row["y"]
        if key in present:
            raise ValueError(f"Duplicate heatmap coordinate {key} at row {row['row']}")
        present[key] = row
    observed = [r["value"] for r in rows if r["value"] is not None]
    low = float(panel.get("vmin", min(observed)))
    high = float(panel.get("vmax", max(observed)))
    if not (math.isfinite(low) and math.isfinite(high) and low <= min(observed) <= max(observed) <= high):
        raise ValueError("Heatmap scale excludes observed values")
    if low == high:
        if "vmin" in panel or "vmax" in panel:
            raise ValueError("Explicit heatmap limits must have positive span")
        pad = abs(low) * .05 or .5
        low, high = low - pad, high + pad
    scale = mpl.cm.ScalarMappable(norm=mpl.colors.Normalize(low, high),
                                  cmap=panel.get("cmap", "viridis"))
    missing_color = mpl.colors.to_hex(panel.get("missing_color", "#dddddd"))
    missing = []
    labels = {}
    for y, label_y in enumerate(ys):
        for x, label_x in enumerate(xs):
            row = present.get((label_x, label_y))
            if row is None:
                row = dict(row=None, x=label_x, y=label_y, value=None, omission="absent coordinate")
                missing.append(row)
            row.update(plot_x=x, plot_y=y)
            gid = f"p{index}-row{row['row']}" if row["row"] is not None else f"p{index}-missing{x}-{y}"
            row["id"] = gid
            color = missing_color if row["value"] is None else mpl.colors.to_hex(scale.to_rgba(row["value"]))
            ax.add_patch(Rectangle((x - .5, y - .5), 1, 1, facecolor=color, edgecolor="none", gid=gid))
            if panel.get("annotate") and row["value"] is not None:
                label_id = gid + "-value"
                labels[label_id] = str(row["raw"]["value"])
                ax.text(x, y, labels[label_id], ha="center", va="center", gid=label_id,
                        color="black" if luminance(color) > .179 else "white")
    ax.set(xlim=(-.5, len(xs)-.5), ylim=(len(ys)-.5, -.5), xlabel=panel["xlabel"],
           ylabel=panel["ylabel"], title=panel.get("title", ""))
    ax.set_xticks(range(len(xs)), xs, rotation=panel.get("rotation", 0))
    ax.set_yticks(range(len(ys)), ys)
    for channel, ticks in (("x", ax.get_xticklabels()), ("y", ax.get_yticklabels())):
        for i, tick in enumerate(ticks):
            tick.set_gid(f"p{index}-{channel}-category{i}")
            labels[tick.get_gid()] = tick.get_text()
    label = panel.get("color_label", panel["value"])
    cb = ax.figure.colorbar(scale, ax=ax, label=label)
    values = [low + (high-low)*fraction for fraction in (0, .25, .5, .75, 1)]
    tick_labels = [format(v, ".6g") for v in values]
    if len(set(tick_labels)) != len(tick_labels):
        tick_labels = [repr(v) for v in values]
    cb.set_ticks(values, labels=tick_labels)
    for i, tick in enumerate(cb.ax.get_yticklabels()):
        tick.set_gid(f"p{index}-colorbar-tick{i}")
        labels[tick.get_gid()] = tick_labels[i]
    cb.solids.set_rasterized(False)
    # Overlap adjacent vector faces to avoid antialiasing seams in PDF viewers.
    cb.solids.set_edgecolor("face")
    cb.solids.set_gid(f"p{index}-colorbar")
    cb.ax.yaxis.label.set_gid(f"p{index}-colorbar-label")
    labels[cb.ax.yaxis.label.get_gid()] = label
    if missing or any(r["value"] is None for r in rows):
        if any(mpl.colors.to_hex(scale.to_rgba(v)) == missing_color for v in observed):
            raise ValueError("missing_color collides with an observed cell color")
        ax.legend(handles=[Patch(facecolor=missing_color, label=panel.get("missing_label", "Missing"))],
                  loc="upper center", bbox_to_anchor=(.5, -.16), frameon=False)
    return dict(absent_cells=missing, svg_labels=labels,
                svg_scale=dict(vmin=low, vmax=high, cmap=scale.cmap.name, missing_color=missing_color,
                               colorbar_id=cb.solids.get_gid()))


def locate_cells(ax, panel, height):
    for row in panel["marks"] + panel["absent_cells"]:
        coords = []
        for dx, dy in ((-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5)):
            x, y = ax.transData.transform((row["plot_x"] + dx, row["plot_y"] + dy))
            coords.extend([x, height - y])
        row["svg_corners_pt"] = coords


def verify_matrix(groups, panel):
    scale = panel["svg_scale"]
    cmap = mpl.colormaps[scale["cmap"]]
    norm = mpl.colors.Normalize(scale["vmin"], scale["vmax"])
    for row in panel["marks"] + panel["absent_cells"]:
        gid = row["id"]
        shape = groups[gid].find(SVG + "path")
        geometry(coordinates(shape), row["svg_corners_pt"], gid)
        color = scale["missing_color"] if row["value"] is None else cmap(norm(row["value"]))
        paint(shape, "fill", color, gid)
    key = scale["colorbar_id"]
    paths = groups[key].findall(SVG + "path")
    if len(paths) != cmap.N:
        raise ValueError("Incomplete heatmap color scale: " + key)
    for i, path in enumerate(paths):
        paint(path, "fill", cmap((i + .5) / len(paths)), key)
    for gid, label in panel["svg_labels"].items():
        if gid not in groups or text_value(groups[gid]) != label.replace("\n", ""):
            raise ValueError(f"SVG heatmap label mismatch: {gid}")
