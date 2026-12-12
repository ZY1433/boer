"""Compose an evidence-linked single-page graphical abstract from a case-specific plan."""
import argparse
import math
import sys
from pathlib import Path

from lxml import etree as ET

from comparison import rows_for
from figure import SVG, INK, layer, tag, terminal
from label_layout import fit_label
from quantities import audit_label
from sources import digest, read_json, resolve_sources, source_ids, write_json

DARK = "#193548"
ACCENT = "#09645c"
LIGHT = "#dce9e7"
CAPTIONS = {
    "en": ("RESEARCH QUESTION", "APPROACH", "KEY RESULT", "INTERPRETATION"),
    "zh": ("研究问题", "研究方法", "核心结果", "结论与边界"),
}


class Page:
    def __init__(self, spec, evidence):
        width, height = (float(v) for v in spec.get("size_mm", [180, 100]))
        if not all(math.isfinite(v) and v > 0 for v in (width, height)):
            raise ValueError("size_mm: positive, finite width and height required")
        self.height = 1000 * height / width
        self.font = spec.get("font", "Helvetica")
        self.min_size = float(spec.get("min_font_pt", 6.5)) * 25.4 * 1000 / (72 * width)
        if not math.isfinite(self.min_size) or self.min_size <= 0:
            raise ValueError("min_font_pt must be positive and finite")
        self.svg = ET.Element(f"{{{SVG}}}svg", nsmap={None: SVG, "inkscape": INK},
                              width=f"{width}mm", height=f"{height}mm", viewBox=f"0 0 1000 {self.height:g}")
        self.svg.set("font-family", self.font)
        self.svg.set("data-check-live-text", "true")
        self.evidence = evidence
        self.elements = {}
        self.checks = []
        self.scale = None
        tag(self.svg, "rect", width=1000, height=self.height, fill="white")

    def group(self, parent, name, refs, **fields):
        el = tag(parent, "g", id=name, data_sources=" ".join(refs))
        self.elements[name] = dict(refs=refs, **fields)
        return el

    def text(self, parent, text, box, size=21, color=DARK, bold=False, valign="top"):
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"{parent.get('id')}: empty label")
        x, y, w, h = box
        if min(w, h) <= 0:
            raise ValueError("canvas is too small for this layout")
        item = dict(id=parent.get("id"), box=box, size=max(size, self.min_size))
        rows, size = fit_label(item, [text], self.font, self.min_size)
        if valign != "top":
            free = h-size*(1+1.25*(len(rows)-1))
            y += free/2 if valign == "middle" else free
        for i, (_, _, line) in enumerate(rows):
            tag(parent, "text", x=x, y=y+size*(1+1.25*i), fill=color,
                font_size=size, font_family=self.font, font_weight="bold" if bold else "normal").text = line

    def claim(self, parent, name, claim, box, **style):
        refs = source_ids(claim, self.evidence)
        value = claim["text"]
        audit_label(name, value, refs, self.evidence, self.checks)
        group = self.group(parent, name, refs, text=value)
        self.text(group, value, box, **style)


def comparison(page, parent, chart, box):
    x, y, w, h = box
    items, low, high = rows_for(chart, page.evidence)
    first = items[0]["cells"]
    group = page.group(parent, "comparison-context", chart["rows"], columns=chart["columns"])
    heading = " · ".join(first[k] for k in ("measure","condition","interval") if k in first)
    page.text(group, heading, (x, y, w, 54), size=23, bold=True)
    has_limits = "interval" in first
    pitch = (h-60-(24 if has_limits else 0))/len(items)
    inline = pitch < 38
    chart_x = x+w*.25 if inline else x
    chart_w = w*(.36 if inline else .54 if has_limits else .62)
    def point(value):
        return chart_x + (float((value-low)/(high-low)) * chart_w if high > low else 0)
    zero = point(0)
    page.scale = dict(domain=[str(low), str(high)], range_svg=[chart_x, chart_x+chart_w], zero_x=zero,
                      unit=first["unit"], formula="100 * numerator / denominator" if chart["kind"] == "fraction" else "identity")
    if has_limits:
        page.text(group, "0 "+first["unit"], (zero-4,y+h-23, x+w-zero,24),size=14)
    for i, row in enumerate(items):
        top = y+58+i*pitch
        bar_y = top+pitch*.5-5 if inline else top+min(pitch*.62, 35)
        cells = row["cells"]
        end = point(row["value"])
        bar = page.group(parent, f"result-row-{i+1}", [row["ref"]], cells=cells, columns=chart["columns"],
                         numeric_value=str(row["value"]), displayed=row["display"], zero_x=zero, end_x=end)
        label_box = (x, top, chart_x-x-5, pitch) if inline else (x, top, chart_w, bar_y-top)
        page.text(bar, cells["label"], label_box, size=17)
        tag(bar, "line", x1=chart_x, x2=chart_x+chart_w, y1=bar_y+5, y2=bar_y+5, stroke=LIGHT, stroke_width=1)
        if "bounds" in row:
            left, right = map(point, row["bounds"])
            tag(bar, "line", id=f"result-row-{i+1}-interval", x1=left,x2=right,
                y1=bar_y+5,y2=bar_y+5,stroke=ACCENT,stroke_width=3)
            for limit in (left,right):
                tag(bar,"line",x1=limit,x2=limit,y1=bar_y,y2=bar_y+10,stroke=ACCENT,stroke_width=2)
            tag(bar,"circle",cx=end,cy=bar_y+5,r=5,fill=DARK)
        else:
            tag(bar, "rect", x=min(zero, end), y=bar_y, width=abs(end-zero), height=10, fill=ACCENT)
        tag(bar, "line", x1=zero, x2=zero, y1=bar_y-2, y2=bar_y+12, stroke=DARK, stroke_width=1.5)
        value_x = chart_x+chart_w+14
        if has_limits and not inline:
            page.text(bar, f"{cells['value']} {cells['unit']}", (value_x,top,x+w-value_x,28),size=19,bold=True)
            page.text(bar, f"[{cells['low']}, {cells['high']}]", (value_x,top+28,x+w-value_x,pitch-28),size=17)
        else:
            page.text(bar, row["display"], (value_x, top, x+w-value_x, pitch if inline else pitch-4), size=19, bold=True)


def relations(page, parent, items, box, method=False):
    if not isinstance(items, list) or not 1 <= len(items) <= 3:
        raise ValueError("supply 1–3 supported relationships for this layout")
    x, y, w, h = box
    row_h = h/len(items)
    shared = method and len(items) > 1 and len({r["object"] for r in items}) == 1
    if shared:
        refs = list(dict.fromkeys(key for rel in items for key in source_ids(rel, page.evidence)))
        target = page.group(parent, "method-target", refs, text=items[0]["object"])
        method_node(page, target, items[0]["object"], (x+w*.64, y+row_h*.18, w*.36, h-row_h*.36), True)
    for i, rel in enumerate(items):
        refs = source_ids(rel, page.evidence)
        name = f"method-edge-{i+1}" if method else f"relationship-{i+1}"
        node = page.group(parent, name, refs, **{k: rel[k] for k in ("subject", "predicate", "object", "kind")})
        for key in ("subject", "predicate", "object"):
            audit_label(name, rel[key], refs, page.evidence, page.checks)
        top = y+i*row_h
        if method:
            cy = top+row_h*.55
            method_node(page, node, rel["subject"], (x, top+row_h*.18, w*.29, row_h*.64))
            page.text(node, rel["predicate"], (x+w*.30, top, w*.34, row_h*.55-10),
                      size=16, color=ACCENT, bold=True, valign="bottom")
            terminal(node, [(x+w*.30,cy),(x+w*.63,cy)], rel["kind"])
            if not shared:
                method_node(page, node, rel["object"], (x+w*.64,top+row_h*.18,w*.36,row_h*.64), True)
            continue
        page.text(node, rel["predicate"], (x, top, w, row_h*.42), size=18, color=ACCENT, bold=True)
        cy = top+row_h*.62
        page.text(node, rel["subject"], (x, top+row_h*.43, w*.35, row_h*.53), size=22)
        terminal(node, [(x+w*.37, cy), (x+w*.60, cy)], rel["kind"])
        page.text(node, rel["object"], (x+w*.64, top+row_h*.43, w*.36, row_h*.53), size=22)


def method_node(page, parent, text, box, target=False):
    x,y,w,h = box
    tag(parent, "rect", x=x, y=y, width=w, height=h, rx=7, fill=DARK if target else LIGHT)
    page.text(parent, text, (x+7,y+3,w-10,h-6), size=18, color="white" if target else DARK,
              valign="middle")


def interpretation(spec, evidence):
    conclusion = spec["conclusion"]
    if "compare" not in conclusion:
        return conclusion
    if conclusion["compare"] != "two_groups":
        raise ValueError("conclusion.compare must be two_groups")
    chart = spec["result"]["chart"]
    items, _, _ = rows_for(chart, evidence)
    if len(items) != 2:
        raise ValueError("a generated two-group conclusion requires exactly two rows")
    first, second = sorted(items, key=lambda row: row["value"], reverse=True)
    left, right = first["cells"]["label"], second["cells"]["label"]
    measure = first["cells"]["measure"]
    equal = first["value"] == second["value"]
    if spec.get("language") == "zh":
        claim = f"{left}与{right}的{measure}相同。" if equal else f"{left}的{measure}高于{right}。"
    else:
        claim = f"{measure} was equal for {left} and {right}." if equal else f"{measure} was higher for {left} than for {right}."
    scope = conclusion["scope"]
    return dict(text=claim+" "+scope["text"], refs=list(dict.fromkeys(chart["rows"]+source_ids(scope, evidence))))


def compose(spec, evidence):
    page = Page(spec, evidence)
    height = page.height
    q, m, r, c = [layer(page.svg, key) for key in ("question", "method", "result", "conclusion")]
    captions = CAPTIONS[spec.get("language", "en")]
    start, footer = height*.25, height*.795
    for panel, label, x, y in zip((q,m,r,c), captions, (30,30,445,30), (16,start,start,footer+8)):
        page.text(panel, label, (x, y, 420, 24), size=14, color=ACCENT, bold=True)
    page.claim(q, "question", spec["question"], (30, 45, 940, start-53), size=33, bold=True)
    tag(m, "line", x1=418, x2=418, y1=start, y2=footer-15, stroke=LIGHT, stroke_width=2)
    tag(c, "line", x1=30, x2=970, y1=footer, y2=footer, stroke=ACCENT, stroke_width=2)
    page.claim(c, "conclusion", interpretation(spec, evidence), (30, footer+35, 940, height-footer-42), size=22)
    steps = spec["method"]
    if isinstance(steps, dict) and set(steps) == {"relations"}:
        relations(page, m, steps["relations"], (30,start+31,369,footer-start-45), method=True)
    elif isinstance(steps, list) and 1 <= len(steps) <= 4:
        pitch = (footer-start-38)/len(steps)
        for i, claim in enumerate(steps):
            top = start+33+i*pitch
            tag(m, "circle", cx=36, cy=top+13, r=4, fill=ACCENT)
            page.claim(m, f"method-{i+1}", claim, (54, top, 345, pitch-4), size=21)
    else:
        raise ValueError("method: use 1–4 evidence-bound steps or 1–3 relations")
    box = (445, start+31, 524, footer-start-45)
    result = spec["result"]
    if set(result) == {"chart"}:
        comparison(page, r, result["chart"], box)
    elif set(result) == {"relations"}:
        relations(page, r, result["relations"], box)
    else:
        raise ValueError("result: specify one evidence-bound chart or relations")
    return page


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("material_root", type=Path)
    parser.add_argument("out", type=Path, help="a new version directory")
    args = parser.parse_args()
    spec = read_json(args.spec)
    case_id = spec["case_id"]
    sources = resolve_sources(spec, args.material_root)
    page = compose(spec, sources)
    args.out.mkdir(parents=True, exist_ok=False)
    path = args.out/"figure.svg"
    ET.ElementTree(page.svg).write(str(path), encoding="UTF-8", xml_declaration=True)
    write_json(args.out/"recipe.json", spec)
    write_json(args.out/"provenance.json", dict(case_id=case_id, sources=sources, elements=page.elements,
               scale=page.scale, svg_sha256=digest(path), quantity_checks=page.checks,
               uncertainty=spec.get("uncertainty", []), reading_order=["question","method","result","conclusion"]))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, OSError, ArithmeticError, TypeError) as exc:
        sys.exit(f"graphical abstract: {exc}")
