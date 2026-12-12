"""Render equipment geometry and routed connections into an editable layered SVG."""
import math
import re
import unicodedata
from collections import Counter
from itertools import pairwise

from lxml import etree as ET
from model import STYLES

SVG = "http://www.w3.org/2000/svg"
INK = "http://www.inkscape.org/namespaces/inkscape"
DARK = "#233c47"
FILL = "#edf4f3"
# Schematic, editable symbols centred on the local origin inside a labelled unit.
SYMBOLS = {
    "valve": "M-12,-8 L12,8 V-8 L-12,8 Z M0,0 V-12 M-6,-12 H6",
    "mixer": "M-12,-9 V9 Q-12,13 -8,13 H8 Q12,13 12,9 V-9 M0,-13 V6 M-8,3 L8,9 M-8,9 L8,3",
    "exchanger": "M-12,0 A12,12 0 1 0 12,0 A12,12 0 1 0 -12,0 M-14,0 H-8 L-4,-6 L4,6 L8,0 H14",
}


def mark(parent, tag, **attrs):
    return ET.SubElement(parent, f"{{{SVG}}}{tag}", {
        k.replace("_","-"): str(v) for k,v in attrs.items()
    })


def layer(root, name):
    group = mark(root, "g", id="layer."+name)
    group.set(f"{{{INK}}}groupmode","layer")
    group.set(f"{{{INK}}}label",name)
    return group


def width(value, size):
    return size * sum(1.05 if unicodedata.east_asian_width(c) in "WF" else
                      0.92 if c in "MW@%Q" else 0.64 for c in value)


def text(parent, x,y, value, size, anchor="start", **attrs):
    node = mark(parent,"text",x=x,y=y,font_size=size,text_anchor=anchor,fill=DARK,
                font_family=parent.getroottree().getroot().get("font-family"),**attrs)
    node.text = value


def wrap(value, usable, size):
    """Break on word boundaries or between CJK characters, preserving identifiers."""
    lines = []
    for paragraph in value.splitlines():
        current = ""
        for token in re.findall(r"[\u2e80-\u9fff]|[^\s\u2e80-\u9fff]+|\s+",paragraph):
            if current.strip() and token.strip() and width(current+token,size) > usable:
                lines.append(current.rstrip())
                current = ""
            current += token
        if current.strip():
            lines.append(current.strip())
    return lines


def fit_lines(original, usable, room, node_id, diamond=None):
    for size in range(17,10,-1):
        lines = [line for paragraph in original for line in wrap(paragraph,usable,size)]
        widest = max((width(s,size) for s in lines),default=0)
        height = len(lines)*1.22*size
        if not lines or height > room or widest > usable:
            continue
        # Keep the corners of the text block away from the four sloping edges.
        if diamond and widest/diamond[0] + height/diamond[1] > .96:
            continue
        return lines,size
    raise ValueError(f"{node_id}: enlarge box or split its label")


def shape(group, n):
    x,y,w,h = n["box"]
    cx,cy = x+w/2, y+h/2
    kind = n["shape"]
    outline = dict(stroke=DARK,stroke_width=1.7,fill=FILL)
    gutter = 0
    usable = w-16
    if kind == "vessel":
        cap = min(h/6,10)
        mark(group,"path",d=f"M{x},{y+cap} A{w/2},{cap} 0 0 1 {x+w},{y+cap} V{y+h-cap} A{w/2},{cap} 0 0 1 {x},{y+h-cap} Z",**outline)
        mark(group,"path",d=f"M{x},{y+cap} A{w/2},{cap} 0 0 0 {x+w},{y+cap}",fill="none",stroke=DARK)
    elif kind == "decision":
        group.set("data-shape","decision")
        # Some SVG-to-PDF backends fill an open polygon but omit its closing stroke.
        mark(group,"polygon",points=f"{cx},{y} {x+w},{cy} {cx},{y+h} {x},{cy} {cx},{y}",**outline)
        usable = w*.60
    else:
        mark(group,"rect",x=x,y=y,width=w,height=h,rx=h/2 if kind=="milestone" else 5,**outline)
        if kind in SYMBOLS:
            if h < 32:
                raise ValueError(f"{n['id']}: increase symbol box height to at least 32")
            gutter = 38
            mark(group,"path",id=n["id"]+".symbol",d=SYMBOLS[kind],
                 transform=f"translate({x+23} {cy})",stroke=DARK,stroke_width=1.8,
                 stroke_linejoin="round",fill="none")
            usable -= gutter
        elif kind in ("pump","sensor","filter"):
            gutter = 35
            ix = x+21
            if kind == "filter":
                mark(group,"rect",x=ix-9,y=cy-14,width=18,height=28,fill="#ffffff",stroke=DARK)
                for d in (-8,0,8):
                    mark(group,"path",d=f"M{ix-8},{cy+d+4} l16,-8",stroke=DARK,fill="none")
            else:
                mark(group,"circle",cx=ix,cy=cy,r=13,fill="#ffffff",stroke=DARK)
                if kind == "pump":
                    mark(group,"polygon",points=f"{ix-6},{cy-8} {ix+9},{cy} {ix-6},{cy+8}",fill="#337a73")
                else:
                    mark(group,"path",d=f"M{ix-7},{cy+6} l7,-9 l5,-3",stroke=DARK,fill="none")
            usable -= gutter
    room = h*(0.50 if kind=="decision" else 0.57 if kind=="vessel" else .82)
    lines, size = fit_lines(n["lines"],usable,room,n["id"],(w,h) if kind=="decision" else None)
    baseline = cy + (5 if kind=="vessel" else 0) + size*.34 - (len(lines)-1)*size*.61
    for i,line in enumerate(lines):
        text(group,cx+gutter/2,baseline+i*size*1.22,line,size,"middle",
             id=f"{n['id']}.text.{i+1}",font_weight="bold" if i==0 else "normal")


def stroke(group, points, kind, color=None):
    default, dash, _ = STYLES[kind]
    color = default if color is None else color
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError(f"{kind}: use a six-digit hex flow color")
    mark(group,"polyline",points=" ".join(f"{x},{y}" for x,y in points),
         fill="none",stroke="none" if dash else color,stroke_width=2.6,stroke_linejoin="round")
    if dash:
        # Some PDF backends silently render polyline dash arrays as a solid stroke.
        # Draw the visible dashes as one editable path with explicit subpaths.
        pattern = list(map(float,dash.split()))
        index, left, commands = 0, pattern[0], []
        for (a,b),(x,y) in pairwise(points):
            length = math.hypot(x-a,y-b)
            pos = 0
            while pos < length:
                end = min(length,pos+left)
                if index % 2 == 0:
                    commands.append(f"M{a+(x-a)*pos/length:g},{b+(y-b)*pos/length:g} L{a+(x-a)*end/length:g},{b+(y-b)*end/length:g}")
                left -= end-pos
                pos = end
                if left < 1e-8:
                    index = (index+1) % len(pattern)
                    left = pattern[index]
        mark(group,"path",d=" ".join(commands),fill="none",stroke=color,stroke_width=2.6)
    if kind != "assembly":
        (a,b),(x,y) = points[-2:]
        dx,dy = (x>a)-(x<a), (y>b)-(y<b)
        mark(group,"polygon",points=f"{x},{y} {x-10*dx+4*dy},{y-10*dy-4*dx} {x-10*dx-4*dy},{y-10*dy+4*dx}",fill=color)


def legend_rows(legend, captions, available, small):
    """Pack swatches and flow descriptions without widening the entire figure."""
    entries = []
    left, top, row_height = 0, 0, 0
    for kind, value in legend:
        lines = wrap(value, available-35, small)
        if not lines:
            raise ValueError(f"{kind}: supply a visible legend label")
        used = 35 + max(width(line, small) for line in lines)
        if left and left+used > available:
            top += row_height
            row_height = left = 0
        entries.append((kind, left, top, lines))
        left += used+27
        row_height = max(row_height, 20*len(lines))
    notes = []
    for name, caption in captions.items():
        indent = width(name+"   ",14)
        for index, line in enumerate(wrap(caption, available-indent, 14)):
            notes.append((indent, line) if index else (0, f"{name}   {line}"))
    return entries, top+max(0,row_height-20), notes


def branch_caption(label):
    """Quote short conditions verbatim. Do not infer a condition from the route."""
    label = label.strip()
    if width(label, 13) <= 68 and "\n" not in label:
        return label
    match = re.match(r"(yes|no|pass|fail|是|否|通过|未通过|合格|不合格)\s*[:：,，]",label,re.I)
    return match[1] if match else ""


def place_tag(labels, edge, points, occupied, bounds, tag_size, condition):
    left, upper, right, lower = bounds
    segments = list(pairwise(points))
    name = edge["id"]
    # Prefer the first segment out of a decision. Fall back to the reference
    # alone when the longer tag would obscure a nearby unit or another line.
    for tag in ([f"{name} {condition}",name] if condition else [name]):
        if tag == name:
            segments.sort(key=lambda s: -math.dist(*s))
        tag_w = width(tag,tag_size)+4
        for (a,b),(c,d) in segments:
            for t in (.5,.3,.7):
                mx,my = a+(c-a)*t,b+(d-b)*t
                for tx,ty in ([(mx,my-5),(mx,my+tag_size+4)] if b==d else
                              [(mx+6+tag_w/2,my+4),(mx-6-tag_w/2,my+4)]):
                    l,r,top,bt = tx-tag_w/2,tx+tag_w/2,ty-tag_size,ty+3
                    if not (left <= l and r <= right and upper <= top and bt <= lower):
                        continue
                    if any(l<x+bw and x<r and top<y+bh and y<bt for x,y,bw,bh in occupied):
                        continue
                    occupied.append((l,top,r-l,bt-top))
                    text(labels,tx,ty,tag,tag_size,"middle")
                    return
    raise ValueError(f"{name}: widen spacing for the connection label")


def render(spec,routes):
    boxes = [n["box"] for n in spec["nodes"]]
    coords = [(x,y) for x,y,_,_ in boxes] + [(x+w,y+h) for x,y,w,h in boxes]
    coords.extend(p for path in routes.values() for p in path)
    x0,y0 = min(x for x,y in coords)-24, min(y for x,y in coords)-78
    right,bottom = max(x for x,y in coords)+24,max(y for x,y in coords)+26
    kinds = list(dict.fromkeys(e["kind"] for e in spec["edges"]))
    colors = spec.get("flow_colors", {})
    if set(colors) - set(STYLES):
        raise ValueError("unknown flow type in flow_colors")
    legend = [(kind,spec.get("legend",{}).get(kind, STYLES[kind][2])) for kind in kinds]
    multiport = set()
    for node in spec["nodes"]:
        ports = node.get("ports",{})
        side_counts = Counter(port[0] for port in ports.values())
        multiport.update(node["id"]+"."+name for name,port in ports.items() if side_counts[port[0]]>1)
    captions = {}
    for edge in spec["edges"]:
        caption = edge.get("label","")
        if multiport.intersection((edge["from"],edge["to"])):
            sep = " — " if caption else ""
            caption += f"{sep}{edge['from']} → {edge['to']}"
        if caption:
            captions[edge["id"]] = caption
    legend_width = sum(width(v,13)+62 for _,v in legend)+24
    mm = spec.get("width_mm",180)
    if not math.isfinite(mm) or mm <= 0:
        raise ValueError("width_mm must be positive")
    width_pt = mm*72/25.4
    label_width = max((width(f"{k}   {v}",14)+48 for k,v in captions.items()),default=0)
    preferred = max(width(spec["title"],23)+48, legend_width, label_width)
    w = max(right-x0, min(preferred, width_pt*13/7))
    title_lines = wrap(spec["title"], w-48, 23)
    if not title_lines:
        raise ValueError("supply a visible title")
    y0 -= 28*(len(title_lines)-1)
    tag_size = min(14, max(12, math.ceil(7*w/width_pt)))
    key_size = max(13, tag_size)
    entries, extra, notes = legend_rows(legend, captions, w-48, key_size)
    h = bottom-y0 + 52 + extra + 22*len(notes)
    root = ET.Element(f"{{{SVG}}}svg", nsmap={None:SVG,"inkscape":INK},
                      viewBox=f"{x0:g} {y0:g} {w:g} {h:g}",width=f"{mm}mm",height=f"{mm*h/w:.5f}mm")
    root.set("font-family",spec.get("font","sans-serif"))
    mark(root,"title").text = spec["title"]
    mark(root,"rect",x=x0,y=y0,width=w,height=h,fill="#ffffff")
    heading = layer(root,"title")
    for index, line in enumerate(title_lines):
        text(heading,x0+24,y0+36+28*index,line,23,font_weight="bold")
    wires,units,labels,key = [layer(root,k) for k in ("connections","units","annotations","legend")]
    for n in spec["nodes"]:
        group = mark(units,"g",id=n["id"],data_sources=" ".join(n["refs"]),
                     data_box=" ".join(map(str,n["box"])))
        mark(group,"title").text = n["id"] + " | " + " · ".join(n["lines"])
        shape(group,n)
    decisions = {node["id"] for node in spec["nodes"] if node["shape"] == "decision"}
    occupied = list(boxes)
    occupied.extend((min(x,a)-1.5,min(y,b)-1.5,abs(x-a)+3,abs(y-b)+3)
                    for path in routes.values() for (x,y),(a,b) in pairwise(path))
    bounds = x0+2,y0+40+28*(len(title_lines)-1),x0+w-2,bottom
    for e in spec["edges"]:
        group = mark(wires,"g",id=e["id"],data_from=e["from"],data_to=e["to"],
                     data_kind=e["kind"],data_sources=" ".join(e["refs"]))
        points = routes[e["id"]]
        stroke(group,points,e["kind"],colors.get(e["kind"]))
        mark(group,"title").text = f"{e['from']} → {e['to']}   {e.get('label','')}"
        if e["id"] in captions:
            decision = e["from"].partition(".")[0] in decisions
            condition = branch_caption(e.get("label","")) if decision else ""
            place_tag(labels,e,points,occupied,bounds,tag_size,condition)
    mark(key,"line",x1=x0+20,x2=x0+w-20,y1=bottom,y2=bottom,stroke="#c3d2d4")
    for kind,left,top,lines in entries:
        sx, sy = x0+24+left, bottom+top+21
        stroke(key,[(sx,sy),(sx+28,sy)],kind,colors.get(kind))
        for i,line in enumerate(lines):
            text(key,sx+35,sy+4+20*i,line,key_size)
    for i,(indent,line) in enumerate(notes):
        text(key,x0+24+indent,bottom+49+extra+i*22,line,14)
    return ET.ElementTree(root)
