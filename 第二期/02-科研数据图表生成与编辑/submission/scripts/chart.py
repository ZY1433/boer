"""Build an editable chart and a row-indexed provenance ledger from real tables."""
import argparse
import csv
import hashlib
import json
import math
import re
import shutil
import tempfile
import warnings
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

import matplotlib as mpl
mpl.use("Agg")
from matplotlib import font_manager, pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from PIL import Image
from heatmap import draw_matrix, locate_cells, verify_matrix
from svg_checks import check_series, geometry

SVG = "{http://www.w3.org/2000/svg}"
COLORS = ["#0072b2", "#d55e00", "#009e73", "#aa4499", "#665599", "#806000"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def table(path, sheet=None):
    if path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            if sheet is None and len(book.sheetnames) != 1:
                raise ValueError("Choose a worksheet explicitly: " + ", ".join(book.sheetnames))
            page = book[sheet or book.sheetnames[0]]
            rows = list(page.values)
            name = page.title
        finally:
            book.close()
    else:
        delimiters = {".csv": ",", ".tsv": "\t"}
        with path.open(encoding="utf-8-sig", newline="") as src:
            rows = list(csv.reader(src, delimiter=delimiters[path.suffix.lower()]))
        name = None
    if len(rows) < 2:
        raise ValueError(f"{path.name}: empty table")
    headers = [str(s) if s is not None else "" for s in rows[0]]
    if "" in headers or len(set(headers)) != len(headers):
        raise ValueError(f"{path.name}: missing or duplicate header")
    records = []
    for index, values in enumerate(rows[1:], 2):
        if all(v in (None, "") for v in values):
            continue
        if len(values) != len(headers):
            raise ValueError(f"{path.name}: malformed record {index}")
        records.append((index, dict(zip(headers, values))))
    if not records:
        raise ValueError(f"{path.name}: no observations")
    return name, records


def number(raw, field, row):
    try:
        value = float(raw)
        if math.isfinite(value) and not isinstance(raw, bool):
            return value
    except (TypeError, ValueError):
        pass
    raise ValueError(f"record {row}, {field}: expected finite number, found {raw!r}")


def get_rows(p, root):
    path = (root / p["source"]).resolve()
    path.relative_to(root.resolve())
    sheet, records = table(path, p.get("sheet"))
    kind = p["kind"]
    if kind not in ("bar", "scatter", "line", "heatmap"):
        raise ValueError(f"Unsupported chart kind: {kind}")
    fields = {k: p[k] for k in ("x", "y", "series", "error", "lower", "upper", "label", "n", "value") if k in p}
    if kind == "heatmap" and ("value" not in fields or fields.keys() - {"x", "y", "value"}):
        raise ValueError("Heatmap requires x, y and value fields; filter additional dimensions using where")
    if ("lower" in fields) != ("upper" in fields) or ("error" in fields and "lower" in fields):
        raise ValueError("Choose a symmetric error field or a pair of absolute lower and upper bounds")
    if ("error" in fields or "lower" in fields) and not p.get("error_meaning"):
        raise ValueError("Supply the source's error_meaning for the caption")
    rows = []
    for row, record in records:
        if any(record[k] != v for k, v in p.get("where", {}).items()):
            continue
        raw = {k: record[v] for k, v in fields.items()}
        def missing(key):
            return key in raw and (raw[key] is None or not str(raw[key]).strip())
        if missing("x") or missing("series") or (missing("y") and kind != "line"):
            raise ValueError(f"{path.name} record {row}: missing mapped value")
        if kind == "heatmap":
            value = None if missing("value") else number(raw["value"], fields["value"], row)
            rows.append(dict(row=row, raw=raw, x=str(raw["x"]), y=str(raw["y"]), value=value))
            continue
        numeric_x = kind != "bar" and not p.get("categorical_x", False)
        x = number(raw["x"], fields["x"], row) if numeric_x else str(raw["x"])
        item = dict(row=row, raw=raw, x=x, y=None if missing("y") else number(raw["y"], fields["y"], row),
                    series=str(raw.get("series", p["y"])))
        if item["y"] is None:
            item["omission"] = "missing ordinate; gap in line"
        elif missing("error") or missing("lower") or missing("upper"):
            item["uncertainty"] = "source has no error value for this observation"
        elif "error" in raw:
            item["error"] = number(raw["error"], fields["error"], row)
            if item["error"] < 0:
                raise ValueError(f"record {row}: negative uncertainty")
        elif "lower" in fields:
            lo = number(raw["lower"], fields["lower"], row)
            hi = number(raw["upper"], fields["upper"], row)
            if not lo <= item["y"] <= hi:
                raise ValueError(f"record {row}: uncertainty bounds exclude the observation")
            item["bounds"] = [lo, hi]
        rows.append(item)
    measured = "value" if kind == "heatmap" else "y"
    if not any(r[measured] is not None for r in rows):
        raise ValueError(f"{path.name}: selection has no observed values")
    return dict(source=p["source"], sha256=digest(path), sheet=sheet, fields=fields), rows


def endpoints(row):
    if "bounds" in row:
        return row["bounds"]
    error = row.get("error", 0)
    return row["y"] - error, row["y"] + error


def draw_panel(ax, panel, rows, index, colors, series_colors):
    kind = panel["kind"]
    series = list(dict.fromkeys(r["series"] for r in rows))
    categories = list(dict.fromkeys(r["x"] for r in rows))
    positions = {name: i for i, name in enumerate(categories)}
    categorical = kind == "bar" or panel.get("categorical_x", False)
    xscale, yscale = panel.get("xscale", "linear"), panel.get("yscale", "linear")
    if {xscale, yscale} - {"linear", "log"}:
        raise ValueError("Supported axis scales are linear and log")
    if xscale == "log" and (categorical or any(r["x"] <= 0 for r in rows)):
        raise ValueError("Log x axis requires positive numeric coordinates")
    if yscale == "log" and (kind == "bar" or any(endpoints(r)[0] <= 0 for r in rows if r["y"] is not None)
                            or any(v <= 0 for v in panel.get("ylim", []))):
        raise ValueError("Log y axis requires positive observations, bounds and limits; bars require zero")
    ax.set(xscale=xscale, yscale=yscale)
    width = .8 / len(series)
    if kind == "bar" and any(n > 1 for n in Counter((r["x"], r["series"]) for r in rows).values()):
        raise ValueError("Duplicate bars for one category/series. Select or explicitly aggregate with provenance.")
    handles = []
    entries = []
    for i, name in enumerate(series):
        if name not in series_colors:
            series_colors[name] = colors[len(series_colors) % len(colors)]
        color = mpl.colors.to_hex(series_colors[name])
        entry = {"name": name, "color": color}
        group = [r for r in rows if r["series"] == name]
        xs, ys = [], []
        for r in group:
            x = positions[r["x"]] if categorical else r["x"]
            y = r["y"]
            if y is None:
                xs.append(x)
                ys.append(math.nan)
                continue
            if kind == "bar":
                x += (i - (len(series) - 1) / 2) * width
                artist = ax.bar(x, y, width * .94, color=color)[0]
            else:
                artist, = ax.plot([x], [y], linestyle="none", marker="o", ms=4, color=color)
            gid = f"p{index}-row{r['row']}"
            artist.set_gid(gid)
            r.update(id=gid, plot_x=x)
            lo, hi = endpoints(r)
            if "error" in r or "bounds" in r:
                bars = ax.errorbar(x, y, yerr=[[y-lo], [hi-y]], fmt="none", ecolor="#383838", lw=1, capsize=2)
                for j, segment in enumerate([*bars.lines[2], *bars.lines[1]]):
                    segment.set_gid(f"{gid}-error{j}")
            if r["raw"].get("label") not in (None, ""):
                label = ax.annotate(str(r["raw"]["label"]), (x, hi),
                                    xytext=(0, 4), textcoords="offset points", ha="center")
                label.set_gid(gid + "-label")
            xs.append(x)
            ys.append(y)
        if kind == "line":
            line, = ax.plot(xs, ys, color=color, lw=1.3, zorder=1)
            line.set_gid(f"p{index}-series{i}")
            entry["line_id"] = line.get_gid()
        entries.append(entry)
        handles.append(Patch(color=color) if kind == "bar" else
                       Line2D([], [], color=color, marker="o", ls="-" if kind == "line" else "none"))
    if categorical:
        ax.set_xticks(range(len(categories)), [str(c) for c in categories], rotation=panel.get("rotation", 0))
    if "series" in panel:
        legend = ax.legend(handles, series, loc="best", frameon=False, fontsize="small")
        for i, (handle, label, entry) in enumerate(zip(legend.legend_handles, legend.get_texts(), entries)):
            entry["handle_id"] = f"p{index}-legend{i}-key"
            entry["text_id"] = f"p{index}-legend{i}-text"
            handle.set_gid(entry["handle_id"])
            label.set_gid(entry["text_id"])
    ax.set(xlabel=panel["xlabel"], ylabel=panel["ylabel"], title=panel.get("title", ""))
    if "ylim" in panel:
        ax.set_ylim(*panel["ylim"])
    low, high = sorted(ax.get_ylim())
    if any(not (low <= a <= b <= high) for a, b in (endpoints(r) for r in rows if r["y"] is not None)):
        raise ValueError("y limits clip observations or uncertainty bounds")
    if kind == "bar" and not low <= 0 <= high:
        raise ValueError("bar axis omits baseline")
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_axisbelow(True)
    ax.grid(axis="y", linewidth=.4, color="#dddddd")
    return {"svg_series": entries}


def verify_svg(path, panels):
    root = ET.parse(path).getroot()
    groups = {e.get("id"): e for e in root.iter() if e.get("id")}
    for panel in panels:
        if panel["kind"] == "heatmap":
            verify_matrix(groups, panel)
            continue
        for mark in panel["marks"]:
            group = groups[mark["id"]]
            x, y = mark["svg_point_pt"]
            if panel["kind"] == "bar":
                d = group.find(SVG + "path").attrib["d"]
                coords = [float(s) for s in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", d)]
                if len(coords) != 8:
                    raise ValueError("Unexpected SVG bar path: " + mark["id"])
                actual = ((coords[0] + coords[2]) / 2, coords[5], coords[1])
                expected = (x, y, panel["svg_zero_y_pt"])
            else:
                point = group.find(".//" + SVG + "use")
                actual = (float(point.attrib["x"]), float(point.attrib["y"]))
                expected = (x, y)
            if any(abs(a - b) > .03 for a, b in zip(actual, expected)):
                raise ValueError("Exported geometry disagrees with source: " + mark["id"])
            if "error" in mark or "bounds" in mark:
                error_path = groups[mark["id"] + "-error0"].find(SVG + "path")
                coords = [float(s) for s in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", error_path.attrib["d"])]
                a, b = mark["svg_error_y_pt"]
                if len(coords) != 4 or any(abs(v - w) > .03 for v, w in zip(coords, (x, a, x, b))):
                    raise ValueError("Exported uncertainty disagrees with source: " + mark["id"])
                for j, ycap in enumerate((a, b), 1):
                    gid = f"{mark['id']}-error{j}"
                    cap = groups[gid].find(".//" + SVG + "use")
                    geometry([float(cap.attrib["x"]), float(cap.attrib["y"])], [x, ycap], gid)
        check_series(groups, panel)
    if not list(root.iter(SVG + "text")):
        raise ValueError("Missing editable text")
    return sum(len(panel["marks"]) for panel in panels)


def build(spec_path, root, output):
    spec = load_json(spec_path)
    panels = spec["panels"]
    style = spec.get("style", {})
    ncols = min(style.get("columns", 1), len(panels))
    nrows = math.ceil(len(panels) / ncols)
    width, height = style.get("size_mm", [145, 92 * nrows])
    dpi = style.get("dpi", 300)
    fonts = {f.name for f in font_manager.fontManager.ttflist}
    candidates = [style.get("font"), "Noto Sans CJK SC", "Microsoft YaHei", "SimHei", "DejaVu Sans"]
    font = next(name for name in candidates if name in fonts)
    notices = []
    if style.get("font") and font != style["font"]:
        notices.append(f"Requested font {style['font']} unavailable, selected {font}")
    settings = {"svg.fonttype": "none", "pdf.fonttype": 42, "font.family": font,
                "font.size": style.get("font_pt", 9), "svg.hashsalt": "source-chart",
                "text.usetex": False, "text.parse_math": False}
    with mpl.rc_context(settings), warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", UserWarning)
        fig, axes = plt.subplots(nrows, ncols, figsize=(width / 25.4, height / 25.4),
                                 dpi=72, layout="constrained", squeeze=False)
        try:
            ledger = []
            series_colors = {}
            for i, (ax, p) in enumerate(zip(axes.flat, panels), 1):
                source, marks = get_rows(p, root)
                if p["kind"] == "heatmap":
                    rendered = draw_matrix(ax, p, marks, i)
                else:
                    rendered = draw_panel(ax, p, marks, i, style.get("colors", COLORS), series_colors)
                labels = rendered.setdefault("svg_labels", {})
                for channel, label in (("x", ax.xaxis.label), ("y", ax.yaxis.label)):
                    if label.get_text():
                        label.set_gid(f"p{i}-{channel}-label")
                        labels[label.get_gid()] = label.get_text()
                ledger.append(dict(**source, **rendered, kind=p["kind"], marks=[r for r in marks if "id" in r],
                                   gaps=[r for r in marks if "omission" in r]))
            for ax in list(axes.flat)[len(panels):]:
                ax.remove()
            caption = "\n".join(dict.fromkeys(p["error_meaning"] for p in panels if "error" in p or "lower" in p))
            if caption:
                fig.supxlabel(caption, fontsize="small")
            fig.canvas.draw()
            fig.set_layout_engine("none")
            figure_height = fig.get_figheight() * 72
            for ax, panel in zip(axes.flat, ledger):
                if panel["kind"] == "heatmap":
                    locate_cells(ax, panel, figure_height)
                    continue
                if panel["kind"] == "bar":
                    panel["svg_zero_y_pt"] = figure_height - ax.transData.transform((0, 0))[1]
                for mark in panel["marks"]:
                    x, y = ax.transData.transform((mark["plot_x"], mark["y"]))
                    mark["svg_point_pt"] = [x, figure_height - y]
                    if "error" in mark or "bounds" in mark:
                        mark["svg_error_y_pt"] = [
                            figure_height - ax.transData.transform((mark["plot_x"], endpoint))[1]
                            for endpoint in endpoints(mark)]
            for ext in ("svg", "pdf", "png"):
                meta = {"svg": {"Date": None}, "pdf": {"CreationDate": None}, "png": {}}[ext]
                fig.savefig(output / ("figure." + ext), dpi=dpi, metadata=meta)
            checked = verify_svg(output / "figure.svg", ledger)
        finally:
            plt.close(fig)
    with Image.open(output / "figure.png") as image:
        image.load()
        export = dict(pixel_size=list(image.size), mode=image.mode, dpi=image.info.get("dpi"))
    notices.extend(dict.fromkeys(str(w.message) for w in caught))
    write_json(output / "mapping.json", ledger)
    shutil.copyfile(spec_path, output / "spec.json")
    replay = output / "replay"
    replay.mkdir(exist_ok=True)
    for name in ("chart.py", "svg_checks.py", "heatmap.py", "audit_chart.py"):
        shutil.copyfile(Path(__file__).with_name(name), replay / name)
    heat_cells = sum(len(p["marks"]) for p in ledger if p["kind"] == "heatmap")
    write_json(output / "checks.json", dict(verified_source_marks=checked,
               verified_mark_centres_or_bar_tops=checked - heat_cells, verified_source_heatmap_cells=heat_cells,
               font=font, matplotlib=mpl.__version__, size_mm=[width, height], png=export, warnings=notices,
               artifacts={f.name: digest(f) for f in sorted(output.iterdir()) if f.is_file()}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--input", type=Path, default=Path("/input"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--previous", type=Path, help="Verify a style revision against an earlier chart bundle")
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.exists():
        parser.error("Use a fresh output directory for each revision")
    with tempfile.TemporaryDirectory(dir=args.out.parent) as scratch:
        staged = Path(scratch) / "chart"
        staged.mkdir()
        build(args.spec, args.input, staged)
        if args.previous:
            previous = load_json(args.previous / "mapping.json")
            current = load_json(staged / "mapping.json")
            def scientific_mapping(panels):
                if isinstance(panels, list):
                    return [scientific_mapping(p) for p in panels]
                if isinstance(panels, dict):
                    return {k: scientific_mapping(v) for k, v in panels.items() if not k.startswith("svg_")}
                return panels
            if scientific_mapping(previous) != scientific_mapping(current):
                raise ValueError("Style revision changed the source version or data encoding")
            original_spec = load_json(args.previous / "spec.json")
            new_spec = load_json(args.spec)
            def meaning(spec):
                return [{k: v for k, v in p.items() if k not in ("rotation", "title", "ylim", "cmap", "missing_color")}
                        for p in spec["panels"]]
            if meaning(original_spec) != meaning(new_spec):
                raise ValueError("Style revision changed scientific labels or field definitions")
            write_json(staged / "revision.json", {
                "previous_svg_sha256": digest(args.previous / "figure.svg"),
                "previous_spec": original_spec, "new_spec": new_spec, "data_mapping_equal": True})
        staged.rename(args.out)


if __name__ == "__main__":
    main()
