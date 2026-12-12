"""Compose an evidence-linked single-page graphical abstract from a case-specific plan."""
import argparse
import math
import sys
from pathlib import Path

from lxml import etree as ET

from comparison import rows_for, summary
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

    def text(self, parent, text, box, size=21, color=DARK, bold=False, valign="top", right=False):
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
            el = tag(parent, "text", x=x+w if right else x, y=y+size*(1+1.25*i), fill=color,
                     font_size=size, font_family=self.font, font_weight="bold" if bold else "normal")
            if right:
                el.set("text-anchor","end")
            el.text = line
        return y+size*(1+1.25*(len(rows)-1))

    def claim(self, parent, name, claim, box, **style):
        refs = source_ids(claim, self.evidence)
        value = claim["text"]
        audit_label(name, value, refs, self.evidence, self.checks)
        group = self.group(parent, name, refs, text=value)
        return self.text(group, value, box, **style)


def comparison(page, parent, chart, box, column=False):
    x, y, w, h = box
    items, low, high = rows_for(chart, page.evidence)
    first = items[0]["cells"]
    group = page.group(parent, "comparison-context", chart["rows"], columns=chart["columns"])
    heading = " · ".join(first[k] for k in ("measure","condition","interval") if k in first)
    font = max(24,page.min_size)
    cursor = page.text(group, heading, (x, y, w, h if column else 54),
                       size=font*1.05 if column else 23, bold=True)
    has_limits = "interval" in first
    pitch = (h-60-(24 if has_limits else 0))/len(items)
    inline = not column and pitch < 38
    chart_x = x+w*.25 if inline else x
    chart_w = w if column else w*(.36 if inline else .54 if has_limits else .62)
    def point(value):
        return chart_x + (float((value-low)/(high-low)) * chart_w if high > low else 0)
    zero = point(0)
    page.scale = dict(domain=[str(low), str(high)], range_svg=[chart_x, chart_x+chart_w], zero_x=zero,
                      unit=first["unit"], formula="100 * numerator / denominator" if chart["kind"] == "fraction" else "identity")
    if has_limits and not column:
        page.text(group, "0 "+first["unit"], (zero-4,y+h-23, x+w-zero,24),size=14)
    for i, row in enumerate(items):
        top = y+58+i*pitch
        bar_y = top+pitch*.5-5 if inline else top+min(pitch*.62, 35)
        cells = row["cells"]
        end = point(row["value"])
        bar = page.group(parent, f"result-row-{i+1}", [row["ref"]], cells=cells, columns=chart["columns"],
                         numeric_value=str(row["value"]), displayed=row["display"], zero_x=zero, end_x=end)
        if column:
            top = cursor+.64*font
            split = .43 if has_limits else .52
            a = page.text(bar,cells["label"],(x,top,split*w-8,h),size=font)
            b = page.text(bar,row["display"],(x+split*w,top,(1-split)*w,h),size=font,bold=True,right=True)
            bar_y = max(a,b)+.4*font
            cursor = bar_y+12
        else:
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
        if column:
            continue
        value_x = chart_x+chart_w+14
        if has_limits and not inline:
            page.text(bar, f"{cells['value']} {cells['unit']}", (value_x,top,x+w-value_x,28),size=19,bold=True)
            page.text(bar, f"[{cells['low']}, {cells['high']}]", (value_x,top+28,x+w-value_x,pitch-28),size=17)
        else:
            page.text(bar, row["display"], (value_x, top, x+w-value_x, pitch if inline else pitch-4), size=19, bold=True)
    if column:
        # This label refers to the true zero, including on signed scales.
        right = zero>x+w/2
        cursor = page.text(group,"0 "+first["unit"],
                           (zero-w/2 if right else zero,cursor+font*.18,w/2,h),
                           size=font,color=ACCENT,right=right)
        return cursor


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


def conclusion_parts(spec, evidence):
    conclusion = spec["conclusion"]
    if "compare" not in conclusion:
        return conclusion["text"], source_ids(conclusion,evidence), None, None
    if conclusion["compare"] != "two_groups":
        raise ValueError("conclusion.compare must be two_groups")
    chart = spec["result"]["chart"]
    claim, proof = summary(chart, evidence, conclusion.get("direction","higher"),
                           conclusion.get("gap",False),spec.get("language","en"))
    scope = conclusion["scope"]
    if not isinstance(scope["text"],str) or not scope["text"].strip():
        raise ValueError("state the observed scope of the comparison")
    refs = list(dict.fromkeys(chart["rows"]+source_ids(scope, evidence)))
    return claim,refs,scope,proof


def conclusion_block(page, parent, parts, box, column=False):
    claim,refs,scope,proof = parts
    if scope is None:
        return page.claim(parent,"conclusion",dict(text=claim,refs=refs),box,size=22)
    # Scope is free prose. Neither a group identifier nor the derived gap
    # is evidence for a new number introduced in that prose.
    audit_label("scope",scope["text"],scope["refs"],page.evidence,page.checks)
    page.checks.append(dict(target="conclusion",status="calculated",**proof))
    full = claim+" "+scope["text"]
    group = page.group(parent,"conclusion",refs,text=full,comparison=proof,scope=scope)
    x,y,w,h = box
    if column:
        font = max(page.min_size,24)
        bottom = page.text(group,claim,box,size=font*1.08,bold=True)
        return page.text(group,scope["text"],(x,bottom+.35*font,w,h),size=font)
    head, note = max(23,page.min_size), max(18,page.min_size)
    for _ in range(32):
        rows, _ = fit_label(dict(id="conclusion",box=(x,y,w,1e6),size=head),[claim],page.font,page.min_size)
        notes, _ = fit_label(dict(id="scope",box=(x,y,w,1e6),size=note),[scope["text"]],page.font,page.min_size)
        height = head*(1+1.25*(len(rows)-1))+5
        if height+5+note*(1+1.25*(len(notes)-1))+5 <= h:
            page.text(group,claim,(x,y,w,height),size=head,bold=True)
            page.text(group,scope["text"],(x,y+height+5,w,h-height-5),size=note)
            return
        if max(head,note) <= page.min_size:
            break
        head,note = (max(page.min_size,sz-.5) for sz in (head,note))
    page.text(group,full,box,size=22)


def relationship_height(page, items, width, method):
    """Fit each lane at the print floor, accounting for padding in each node."""
    size = page.min_size
    def needed(value, lane):
        item = dict(id="relation",box=(0,0,lane,1e6),size=size)
        rows,_ = fit_label(item,[value],page.font,size)
        return size*(1+1.25*(len(rows)-1))+5

    height = 4*size
    for rel in items:
        if method:
            height = max(height,(needed(rel["subject"],width*.29-10)+6)/.64,
                         (needed(rel["object"],width*.36-10)+6)/.64,
                         (needed(rel["predicate"],width*.34)+10)/.55)
        else:
            height = max(height,needed(rel["subject"],width*.35)/.53,
                         needed(rel["object"],width*.36)/.53,
                         needed(rel["predicate"],width)/.42)
    return len(items)*height


def column_page(spec, evidence, spacing):
    """Flow the four sections in physical reading order without truncating a claim."""
    page = Page(spec, evidence)
    page.svg.set("data-layout","column")
    f = max(page.min_size,24)
    left,w = 40,920
    y = f*.65
    names = CAPTIONS[spec.get("language","en")]
    for index,key in enumerate(("question","method","result","conclusion")):
        panel = layer(page.svg,key)
        if index:
            y += spacing/2
            tag(panel,"line",x1=left,x2=left+w,y1=y,y2=y,stroke=ACCENT if index==3 else LIGHT,stroke_width=3)
            y += spacing/2
        y = page.text(panel,names[index],(left,y,w,page.height),size=f,color=ACCENT,bold=True)+.29*f
        if key=="question":
            y = page.claim(panel,key,spec[key],(left,y,w,page.height),size=f*1.48,bold=True)
        elif key=="method" and isinstance(spec[key],list):
            if not 1<=len(spec[key])<=4:
                raise ValueError("method: use 1–4 evidence-bound steps")
            for i,step in enumerate(spec[key]):
                if i:
                    y += f*.37
                tag(panel,"circle",cx=left+6,cy=y+.65*f,r=5,fill=ACCENT)
                y = page.claim(panel,f"method-{i+1}",step,(left+28,y,w-28,page.height),size=f)
        elif key in ("method","result") and set(spec[key])=={"relations"}:
            items = spec[key]["relations"]
            height = relationship_height(page,items,w,key=="method")
            relations(page,panel,items,(left,y,w,height),method=key=="method")
            y += height
        elif key=="result" and set(spec[key])=={"chart"}:
            y = comparison(page,panel,spec[key]["chart"],(left,y,w,page.height),column=True)
        elif key=="conclusion":
            y = conclusion_block(page,panel,conclusion_parts(spec,evidence),(left,y,w,page.height),column=True)
        else:
            raise ValueError(f"{key}: unsupported panel structure")
    return page,page.height-y-.85*f


def compose(spec, evidence):
    page = Page(spec, evidence)
    height = page.height
    if page.min_size>20:
        # Fixed heading boxes cannot honour the type floor on a single column.
        f = max(page.min_size,24)
        column,remaining = column_page(spec,evidence,f*.9)
        if remaining>=0:
            return column_page(spec,evidence,f*.9+remaining/3)[0]
        raise ValueError(f"column exceeds page by {-remaining:.1f} units at requested type size. "
                         "Shorten labels while preserving conditions, units and scope.")
    q, m, r, c = [layer(page.svg, key) for key in ("question", "method", "result", "conclusion")]
    captions = CAPTIONS[spec.get("language", "en")]
    start, footer = height*.25, height*.795
    for panel, label, x, y in zip((q,m,r,c), captions, (30,30,445,30), (16,start,start,footer+8)):
        page.text(panel, label, (x, y, 420, 24), size=14, color=ACCENT, bold=True)
    page.claim(q, "question", spec["question"], (30, 45, 940, start-53), size=33, bold=True)
    tag(m, "line", x1=418, x2=418, y1=start, y2=footer-15, stroke=LIGHT, stroke_width=2)
    tag(c, "line", x1=30, x2=970, y1=footer, y2=footer, stroke=ACCENT, stroke_width=2)
    conclusion_block(page, c, conclusion_parts(spec,page.evidence), (30, footer+35, 940, height-footer-42))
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
    if "pair" in spec["result"]:
        from pair_page import draw
        page = draw(Page(spec,sources),spec,args.material_root)
    else:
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
