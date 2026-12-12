"""Compose editable schematic and source-bound CSV bar panels on one print canvas."""
import csv
import math

from lxml import etree as ET
from connections import require_visible
from label_layout import metric_font, wrap
from sources import digest, input_path

SVG = "{http://www.w3.org/2000/svg}"


def panel_specs(plan):
    extra = plan["panels"]
    if not isinstance(extra,list) or not extra:
        raise ValueError("panels must contain at least one panel specification")
    specs = []
    if plan.get("nodes"):
        specs.append(("schematic", {k:v for k,v in plan.items() if k!="panels"}, None))
    for item in extra:
        if not isinstance(item,dict):
            raise ValueError("each panel needs a specification")
        options = item.get("figure", {})
        kind = options.get("type", item.get("type", "chart" if "chart" in item else "schematic"))
        if kind not in {"chart","schematic"}:
            raise ValueError(f"unsupported panel type {kind}")
        specs.append((kind,item,options.get("panel_label",item.get("panel_label"))))
    lowercase = any(isinstance(label,str) and len(label)==1 and label.islower() for _,_,label in specs)
    alphabet = ord("a" if lowercase else "A")
    return [(kind,item,str(label if label is not None else
                           chr(alphabet+i) if i<26 else i+1))
            for i,(kind,item,label) in enumerate(specs)]


def expected_edges(plan):
    if "panels" not in plan:
        return {e["id"]:(e["from"],e["to"],e["kind"]) for e in plan.get("edges",[])}
    result = {}
    for i,(kind,sub,_) in enumerate(panel_specs(plan),1):
        if kind=="schematic":
            prefix = f"p{i}."
            for e in sub.get("edges",[]):
                result[prefix+e["id"]] = (prefix+e["from"],prefix+e["to"],e["kind"])
    return result


def child(parent, name, **attrs):
    return ET.SubElement(parent,SVG+name,{k.replace("_","-"):str(v) for k,v in attrs.items()})


def text(parent,x,y,value,size=15,anchor="start"):
    node = child(parent,"text",x=x,y=y,font_size=size,text_anchor=anchor,fill="#203447",
                 font_family=parent.getroottree().getroot().get("font-family","sans-serif"))
    node.text = str(value)
    return node


def read_series(chart, root):
    if chart.get("kind","bar")!="bar" or set(chart)-{"kind","data_file","x","y","xlabel","ylabel"}:
        raise ValueError("unsupported chart options; use a native custom panel for this chart")
    columns = chart["y"]
    if isinstance(columns,str):
        columns = [columns]
    if not isinstance(columns,list) or len(columns)!=1:
        raise ValueError("bar panel needs exactly one y column")
    x,y = chart["x"],columns[0]
    path = input_path(root,chart["data_file"])
    suffix = path.suffix.lower()
    if suffix not in {".csv",".tsv"}:
        raise ValueError("bar panel needs a CSV or TSV data source")
    rows = []
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream,delimiter="\t" if suffix==".tsv" else ",")
        fields = reader.fieldnames or []
        if len(set(fields))!=len(fields) or x not in fields or y not in fields or x==y:
            raise ValueError(f"invalid chart columns: {x}, {y}")
        for row in reader:
            category = (row[x] or "").strip()
            if not category or category in seen or not row[y] or None in row:
                raise ValueError(f"missing or ambiguous chart row at line {reader.line_num}")
            value = float(row[y])
            if not math.isfinite(value):
                raise ValueError("non-finite chart value")
            rows.append((category,value,row,reader.line_num))
            seen.add(category)
    if not rows:
        raise ValueError("empty chart data")
    return x,y,rows,digest(path)


def register_row(sources, key, chart, file_hash, column, row, line):
    if key in sources:
        raise ValueError(f"chart source ID collision: {key}")
    sources[key] = {"file":chart["data_file"],"sha256":file_hash,"select":[column,row[column]],
                    "row":row,"line_end":line,"check":"row matched"}


def bar_panel(group, prefix, chart, root, width, sources):
    xcol,ycol,rows,file_hash = read_series(chart,root)
    left,right,top,bottom = 28,width-28,70,220
    span = (right-left)/len(rows)
    if span<24:
        raise ValueError("too many categories for this panel width")
    low = min(0,*(r[1] for r in rows))
    high = max(0,*(r[1] for r in rows))
    if low==high:
        high = 1
    def ordinate(v):
        return bottom-(v-low)/(high-low)*(bottom-top)
    origin = ordinate(0)
    text(group,left,26,chart.get("ylabel",ycol),17)
    child(group,"line",x1=left,y1=origin,x2=right,y2=origin,stroke="#365268")
    font = metric_font(group.getroottree().getroot().get("font-family","sans-serif"))
    max_lines = 1
    series = []
    for i,(category,value,row,line) in enumerate(rows):
        source = f"{prefix}row{i+1}"
        register_row(sources,source,chart,file_hash,xcol,row,line)
        bar = child(group,"g",id=f"{prefix}bar{i+1}",data_sources=source,
                    data_category=category,data_value=row[ycol])
        center, val_y = left+span*(i+.5),ordinate(value)
        child(bar,"rect",x=center-span*.28,y=min(val_y,origin),width=span*.56,
              height=abs(origin-val_y),fill="#41849a")
        text(bar,center,val_y-6 if value>=0 else val_y+16,row[ycol],15,"middle")
        lines = wrap(category,span-8,15,font)
        max_lines = max(max_lines,len(lines))
        for j,label in enumerate(lines):
            text(bar,center,bottom+40+20*j,label,15,"middle")
        series.append({"category":category,"value":row[ycol],"ref":source})
    axis_y = bottom+50+20*max_lines
    text(group,width/2,axis_y,chart.get("xlabel",xcol),15,"middle")
    return axis_y+15, {"file":chart["data_file"],"sha256":file_hash,"x":xcol,"y":ycol,"series":series}


def compose(plan, sources, checks, source_root, build):
    panels = panel_specs(plan)
    width = panel_width(plan)
    mm = plan["width_mm"]
    if not all(math.isfinite(v) and v>0 for v in (width,mm)) or width<=100:
        raise ValueError("invalid multi-panel canvas width")
    svg = ET.Element(SVG+"svg",nsmap={None:SVG[1:-1]},attrib={"width":f"{mm}mm","font-family":plan.get("font","sans-serif")})
    child(svg,"title").text = plan["title"]
    background = child(svg,"rect",x=0,y=0,width=width,fill="white")
    y = 0
    records = {}
    labels = set()
    for number,(kind,sub,label) in enumerate(panels,1):
        prefix = f"p{number}."
        if not label.strip() or label in labels:
            raise ValueError(f"duplicate or empty panel label: {label}")
        labels.add(label)
        group = child(svg,"g",id=f"panel-{number}",transform=f"translate(0 {y})",
                      data_panel_type=kind,data_panel_label=label)
        text(group,10,22,label,18).set("font-weight","bold")
        body = child(group,"g",transform="translate(0 30)")
        if kind=="chart":
            height, detail = bar_panel(body,prefix,sub["chart"],source_root,width,sources)
        else:
            if "panels" in sub or not sub.get("nodes"):
                raise ValueError("schematic panel requires its own nonempty nodes")
            inherited = {k:plan[k] for k in ("width_mm","font","title","min_font_pt") if k in plan}
            native, detail = build(inherited | sub,sources,checks)
            panel_svg = native.getroot()
            _,_,w,h = map(float,panel_svg.get("viewBox").split())
            scale = width/w
            body.set("transform", f"translate(0 30) scale({scale:.12g})")
            for node in panel_svg.iter():
                for name in ("id","data-from","data-to"):
                    if node.get(name):
                        node.set(name,prefix+node.get(name))
            for item in list(panel_svg):
                body.append(item)
            height = h*scale
        records[f"panel-{number}"] = {"type":kind,"label":label,"content":detail}
        y += height+45
    svg.set("height",f"{mm*y/width:.10g}mm")
    svg.set("viewBox",f"0 0 {width} {y}")
    background.set("height",str(y))
    return ET.ElementTree(svg), records


def verify_panels(svg, plan, source_root, sources=None):
    actual = svg.xpath("//*[@data-panel-type]")
    specs = panel_specs(plan)
    if len(actual)!=len(specs):
        raise ValueError("rendered panel count differs from recipe")
    for number,(group,(kind,sub,label)) in enumerate(zip(actual,specs),1):
        if (group.get("data-panel-type")!=kind or group.get("data-panel-label")!=label
                or group.findtext(SVG+"text")!=label):
            raise ValueError("rendered panel type or label differs from recipe")
        if kind=="chart":
            x,y,rows,file_hash = read_series(sub["chart"],source_root)
            low,high = min(0,*(r[1] for r in rows)),max(0,*(r[1] for r in rows))
            scale = 150/(high-low or 1)
            zero = 220+low*scale
            bars = group.xpath(".//*[@data-category]")
            body = group.find(SVG+"g")
            chart = sub["chart"]
            if body is None or [t.text for t in body.findall(SVG+"text")] != [
                    chart.get("ylabel",y), chart.get("xlabel",x)]:
                raise ValueError(f"panel {label}: visible axis label or unit differs from recipe")
            width = panel_width(plan)
            span = (width-56)/len(rows)
            font = metric_font(plan.get("font", "sans-serif"))
            if len(bars)!=len(rows):
                raise ValueError("missing or extra bars in rendered panel")
            for i,(bar,(category,value,row,line)) in enumerate(zip(bars,rows),1):
                ref = f"p{number}.row{i}"
                if sources is not None:
                    register_row(sources,ref,sub["chart"],file_hash,x,row,line)
                if (bar.get("data-category"),bar.get("data-value"))!=(category,row[y]):
                    raise ValueError("chart categories or values differ from source")
                rect = bar.find(SVG+"rect")
                center = 28+span*(i-.5)
                texts = bar.findall(SVG+"text")
                if [n.text for n in texts] != [row[y], *wrap(category,span-8,15,font)]:
                    raise ValueError(f"{ref}: visible category or value differs from {category!r}, {row[y]!r}")
                ys = [zero-value*scale + (-6 if value>=0 else 16), *[260+j*20 for j in range(len(texts)-1)]]
                if rect is None or bar.get("transform") or any(n.get("transform") for n in [rect,*texts]):
                    raise ValueError(f"{ref}: missing or transformed bar or labels")
                require_visible(rect,ref,"fill")
                if any(not math.isfinite(float(n.get(k))) for n in [rect,*texts]
                       for k in (("x","y","width","height") if n is rect else ("x","y"))):
                    raise ValueError(f"{ref}: non-finite bar geometry")
                if (abs(float(rect.get("x"))-(center-span*.28))>.001
                        or abs(float(rect.get("width"))-span*.56)>.001
                        or any(abs(float(n.get("x"))-center)>.001 or abs(float(n.get("y"))-pos)>.001
                               for n,pos in zip(texts,ys))):
                    raise ValueError(f"{ref}: visible bar or label position differs from source row")
                if (bar.get("data-sources")!=ref or abs(float(rect.get("height"))-abs(value)*scale)>.001
                        or abs(float(rect.get("y"))-min(zero,zero-value*scale))>.001):
                    raise ValueError("bar geometry or row binding differs from source")
    return len(actual)


def panel_width(plan):
    if plan.get("canvas"):
        return plan["canvas"][0]
    minimum = plan.get("min_font_pt", 6.5)
    if not math.isfinite(minimum) or minimum <= 0:
        raise ValueError("positive min_font_pt required")
    return min(600, math.floor(plan["width_mm"] * 72 * 15 / (25.4 * minimum) * .995))
