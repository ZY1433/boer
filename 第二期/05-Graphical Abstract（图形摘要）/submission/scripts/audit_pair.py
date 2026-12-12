"""Rejoin the rows from disk and compare the serialized dots, endpoints and labels."""
from decimal import Decimal
import math
from lxml import etree as ET

from paired import bind
from pair_page import finding,rule_text,stat_name,status,title,values
from sources import read_json,resolve_sources,digest


def inspect_pair(master,root):
    spec=read_json(master/"recipe.json")
    ledger=read_json(master/"provenance.json")
    src=resolve_sources(spec,root)
    model=bind(spec,root,src)
    model["zh"]=spec.get("language")=="zh"
    d=model["decision"]
    path=master/"figure.svg"
    tree=ET.parse(str(path),ET.XMLParser(resolve_entities=False,no_network=True))
    marks=[]
    def get(key):
        result=tree.xpath("//*[@id=$id]",id=key)
        if len(result)!=1:
            raise ValueError(f"expected one paired element {key}")
        return result[0]

    def visible(key,expected):
        el=get(key)
        value="".join(node.text or "" for node in el.findall("{*}text"))
        if "".join(value.split())!="".join(expected.split()):
            raise ValueError(f"{key}: expected {expected!r}, got {value!r}")

    def check(el,attr,expected,key):
        if not math.isclose(float(el.attrib[attr]),expected,abs_tol=.01):
            raise ValueError(f"{key}: {attr} not at expected position {expected:g}")

    if ledger["sources"]!=src:
        raise ValueError("paired sources changed since composition")
    visible("conclusion",finding(model))
    visible("scope",spec["conclusion"]["scope"]["text"])
    interval=next((c["interval"] for c in model["charts"] if c["interval"]),None)
    visible("key",stat_name(model).capitalize()+(f" [{interval}]" if interval else ""))
    for i,row in enumerate(d["rows"],1):
        visible(f"setting-{i}",row["label"])
        if status(model,row):
            visible(f"decision-{i}",status(model,row))
    centers=[]
    last=0
    for k,ch in enumerate(model["charts"],1):
        scale=ledger["scale"][k-1]
        start,end=scale["range_svg"]
        lo,hi=ch["domain"]
        if not last<start<end<=1000 or list(map(Decimal,scale["domain"]))!=[lo,hi]:
            raise ValueError("paired scales overlap or use a different domain")
        last=end
        def pos(v):
            return start+float((v-lo)/(hi-lo))*(end-start) if hi!=lo else (start+end)/2
        axis="0" if lo==hi else str(lo)+str(hi)
        visible(f"metric-{k}", title(ch)+axis)
        if k==2 and d["criterion"]:
            visible("rule",rule_text(model))
            x=pos(Decimal(d["criterion"]["limit"].replace("−","-")))
            segments=get("criterion").findall("{*}line")
            if len(segments)!=len(d["rows"])+1:
                raise ValueError("missing criterion guide")
            for seg in segments:
                check(seg,"x1",x,"criterion")
                check(seg,"x2",x,"criterion")
        for i,row in enumerate(ch["items"],1):
            key=f"metric-{k}-row-{i}"
            group=get(key)
            if group.get("data-sources")!=row["ref"]:
                raise ValueError(f"{key}: wrong source")
            visible(key,"".join(values(row)))
            dot,=group.findall("{*}circle")
            y=float(dot.attrib["cy"])
            if k==1:
                if centers and y<=centers[-1]:
                    raise ValueError("unordered rows")
                centers.append(y)
            check(dot,"cy",centers[i-1],key)
            check(dot,"cx",pos(row["value"]),key)
            track,*limits=group.findall("{*}line")
            check(track,"x1",start,key)
            check(track,"x2",end,key)
            bounds=[]
            if "bounds" in row:
                bar,lower,upper=limits
                bounds=[pos(v) for v in row["bounds"]]
                for j,node in enumerate((lower,upper)):
                    check(bar,"x"+str(j+1),bounds[j],key)
                    check(node,"x1",bounds[j],key)
                    check(node,"x2",bounds[j],key)
                    if not float(node.get("y1"))<y<float(node.get("y2")):
                        raise ValueError(f"{key}: misplaced end cap")
            elif limits:
                raise ValueError(f"{key}: unexplained interval")
            for node in [track,*limits[:1]]:
                check(node,"y1",y,key)
                check(node,"y2",y,key)
            marks.append(dict(id=key,ref=row["ref"],label=row["cells"]["label"],x=pos(row["value"]),bounds=bounds))
    return dict(case_id=spec["case_id"],status="checked",svg_sha256=digest(path),decision=d,
                mark_checks=marks,issues=[])
