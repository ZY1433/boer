"""Resolve an id-less horizontal bar from a printed heading, row, scale and value."""
import math
import re

from lxml import etree as ET

from comparison import number
from sources import digest, input_path, resolve_sources, source_ids


SVG="{http://www.w3.org/2000/svg}"
NUM=r"[+\-−]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
MOVE=re.compile(r"(translate|scale|matrix)\s*\(([^()]*)\)")


def only(items,kind):
    if len(items)!=1:
        raise ValueError(f"expected one {kind}, found {len(items)}. Inspect the master or use explicit changes.")
    return items[0]


def transform(el):
    """Compose a chain of axis-aligned SVG matrices, including flipped page Y axes."""
    sx=sy=1.
    tx=ty=0.
    for n in [*reversed(list(el.iterancestors())),el]:
        style=n.get("style","")
        if (re.search(r"(?:^|;)\s*(?:transform|display|visibility|opacity|x|y|width|height)\s*:",style,re.I)
                or n.get("display")=="none" or n.get("visibility") or n.get("opacity") is not None
                or n.get("mask") or (n.tag==SVG+"svg" and n.getparent() is not None)):
            raise ValueError("styled geometry or visibility needs explicit review")
        expr=n.get("transform","").strip()
        while expr:
            m=MOVE.match(expr)
            if not m:
                raise ValueError("only translate, scale and axis-aligned matrix are supported")
            parts=re.split(r"[ ,\t\r\n]+",m[2].strip())
            v=list(map(float,parts))
            if m[1]=="translate" and len(v) in (1,2):
                a,d,dx,dy=1,1,v[0],v[1] if len(v)>1 else 0
            elif m[1]=="scale" and len(v) in (1,2):
                a,d,dx,dy=v[0],v[-1],0,0
            elif m[1]=="matrix" and len(v)==6 and v[1]==v[2]==0:
                a,d,dx,dy=v[0],v[3],v[4],v[5]
            else:
                raise ValueError("rotated, skewed or malformed transform needs explicit review")
            tx,ty=tx+sx*dx,ty+sy*dy
            sx,sy=sx*a,sy*d
            expr=expr[m.end():].lstrip(" ,\t\r\n")
    if sx<=0 or sy==0 or not all(math.isfinite(v) for v in (sx,sy,tx,ty)):
        raise ValueError("invalid or mirrored horizontal axis")
    return sx,sy,tx,ty


def position(el):
    if any(el.get(k) for k in ("dx","dy","rotate","textLength")) or (el.tag==SVG+"text" and len(el)):
        raise ValueError("expected plain positioned text")
    sx,sy,x,y=transform(el)
    return x+sx*float(el.get("x",0)),y+sy*float(el.get("y",0)),sx,sy


def printed(el):
    return " ".join("".join(el.itertext()).split())


def locate(xml,op,src):
    ref=op["source"]
    row=src[ref]["row"]
    name=row[op.get("label_column","label")].strip()
    metric=row[op.get("measure_column","measure")].strip()
    unit=row[op.get("unit_column","unit")].strip()
    raw=row[op["column"]].strip()
    if row.get(op["column"]+"_unit",unit).strip()!=unit:
        raise ValueError("source column uses a different unit")
    if not name or not metric or not unit:
        raise ValueError("required row label, metric or unit is empty")
    value=number(raw,ref)
    heading=op.get("panel",f"{metric} ({unit})")
    if metric not in heading:
        raise ValueError("panel title must identify the source metric")
    if xml.xpath("//*[local-name()='style' or local-name()='use']"):
        raise ValueError("CSS stylesheets or reusable symbols need an explicit edit")
    tags={el for el in xml.iter(SVG+"text") if not any(n.tag in (SVG+"defs",SVG+"clipPath",SVG+"mask",
          SVG+"symbol") for n in el.iterancestors())}
    title=only([t for t in tags if printed(t)==heading],f"heading {heading!r}")
    transform(title)
    # Never fall through an ambiguous inner panel to search another column.
    for panel in title.iterancestors():
        if panel.tag not in (SVG+"g",SVG+"svg"):
            continue
        labels=[t for t in panel.iter(SVG+"text") if t in tags]
        matches=[t for t in labels if printed(t)==name]
        if matches or (any(t is not title and re.fullmatch(NUM,printed(t)) for t in labels)
                       and any(True for _ in panel.iter(SVG+"rect"))):
            break
    else:
        raise ValueError(f"no row {name!r} in the named panel")
    category=only(matches,f"setting {name!r} in {heading!r}")
    if op.get("context"):
        only([t for t in labels if printed(t)==op["context"]],"statistic or condition caption")
    xx,yy,_,_=position(category)
    values=[]
    ticks=[]
    for t in labels:
        content=printed(t)
        with_unit=re.fullmatch(f"({NUM})(\\s*){re.escape(unit)}",content)
        if not with_unit and not re.fullmatch(NUM,content):
            continue
        x,y,_,_=position(t)
        if with_unit and x>xx and abs(y-yy)<=.5:
            values.append((t,x,with_unit))
        elif not with_unit and x>xx and abs(y-yy)>.5:
            ticks.append((x,y,float(number(content,"tick"))))
    label,label_x,match=only(values,f"direct value with unit {unit!r} on {name!r}")
    if "before" in op and label.text!=op["before"]:
        raise ValueError("supplied before text is stale")
    old=number(match[1],"old label")
    if old<0 or value<0:
        raise ValueError("signed edits need explicit scale anchors")
    candidates=[]
    for origin,base,v in ticks:
        if v!=0:
            continue
        row_ticks=sorted((x,n) for x,y,n in ticks if abs(y-base)<=.5 and x<label_x)
        end,high=row_ticks[-1] if row_ticks else (origin,0)
        if len(row_ticks)<2 or high<=0 or end<=origin or row_ticks[0]!=(origin,0):
            continue
        factor=(end-origin)/high
        if (all(math.isfinite(v) for v in (origin,end,high,factor)) and factor>0
                and len(set(x for x,_ in row_ticks))==len(row_ticks)
                and all(abs(x-origin-n*factor)<=.25 for x,n in row_ticks)):
            candidates.append((origin,end,high,factor,row_ticks))
    zero,end,maximum,factor,scale=only(candidates,"linear tick row starting at zero")
    if max(float(old),float(value))>maximum:
        raise ValueError("value outside the printed scale. Review the range before editing.")
    bars=[]
    for node in panel.iter(SVG+"rect"):
        if any(n.tag in (SVG+"defs",SVG+"clipPath",SVG+"mask") for n in node.iterancestors()):
            continue
        x,y,sx,sy=position(node)
        width=float(node.get("width"))*sx
        height=float(node.get("height"))*sy
        offset=(yy-y-height/2)
        if (abs(x-zero)<=.25 and abs(offset)<=abs(height)*.9 and height and width>=0
                and abs(width-float(old)*factor)<=.25):
            bars.append((node,sx))
    rect,sx=only(bars,f"calibrated rectangle for {name!r}")
    proof=dict(source=ref,setting=name,heading=heading,ticks=scale,unit=unit,
               old=match[1],value=raw,column=op["column"],svg_width_per_unit=factor/sx,
               bar_path=xml.getpath(rect),text_path=xml.getpath(label))
    return rect,label,format(float(value)*factor/sx,".14g"),raw+match[2]+unit,proof


def apply(xml,spec,src):
    if spec.get("bar_updates") or spec.get("changes"):
        raise ValueError("use an isolated match_bars revision to preserve everything else")
    pending=[]
    seen=set()
    for op in spec["match_bars"]:
        refs=list(dict.fromkeys([op["source"],*source_ids(op,src)])) if "refs" in op else [op["source"]]
        rect,label,width,text,proof=locate(xml,op,src)
        if rect in seen or label in seen:
            raise ValueError("duplicate inferred edit target")
        seen.update((rect,label))
        pending.append((rect,label,width,text,proof,refs))
    changes=[]
    for rect,label,width,text,proof,refs in pending:
        for target,field,old,new in [(rect,"width",rect.get("width"),width),(label,"#text",label.text,text)]:
            if old==new or field=="width" and float(old)==float(new):
                continue
            changes.append(dict(target=xml.getpath(target),field=field,before=old,after=new,refs=refs))
            if field=="width":
                rect.set("width",new)
            else:
                label.text=new
    if not changes:
        raise ValueError("matched labels and lengths already agree with the table")
    return changes,[entry[4] for entry in pending]


def inspect(spec,root,path):
    """Re-read both versions. Restore just the intended fields, then compare every subtree."""
    src=resolve_sources(spec,root)
    parser=ET.XMLParser(resolve_entities=False,no_network=True)
    original=ET.parse(str(input_path(root,spec["original"])),parser)
    revised=ET.parse(str(path),parser)
    checks=[]
    for op in spec["match_bars"]:
        a,b,width,text,proof=locate(original,op,src)
        r,t,_,_,fresh=locate(revised,{k:v for k,v in op.items() if k!="before"},src)
        if (proof["bar_path"]!=fresh["bar_path"] or proof["text_path"]!=fresh["text_path"]
                or not math.isclose(float(r.get("width")),float(width),abs_tol=1e-8) or t.text!=text):
            raise ValueError("label, rectangle or scale changed unexpectedly")
        r.set("width",a.get("width"))
        t.text=b.text
        checks.append(proof)
    if ET.tostring(original,method="c14n")!=ET.tostring(revised,method="c14n"):
        raise ValueError("unexpected modification outside the inferred label and bar length")
    return dict(case_id=spec["case_id"],svg_sha256=digest(path),status="checked",matches=checks,
                original_restored=True,issues=[])
