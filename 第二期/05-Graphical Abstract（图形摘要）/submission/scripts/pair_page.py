"""One setting per row, two independent linear scales and explicit interval semantics."""
from decimal import Decimal

from figure import layer,tag
from label_layout import advance,fit_label,metric_font
from paired import bind

INK="#193548"
TEAL="#00665E"
RULE="#A34717"
LINE="#BFCECE"
LIGHT="#E9F2F1"


def word(model,english,chinese):
    return chinese if model.get("zh") else english


def title(chart):
    return f"{chart['measure']} ({chart['unit']})"


def stat_name(model):
    return {"value":word(model,"value","数值"),"median":word(model,"median","中位数"),
            "mean":word(model,"mean","均值")}[model["statistic"]]


def rule_text(model):
    rule = model["decision"]["criterion"]
    if not rule:
        return ""
    what = {"value":stat_name(model),"high":word(model,"upper end","上界"),
            "low":word(model,"lower end","下界")}[rule["stat"]]
    if model["charts"][1]["interval"]=="min-max":
        what = {"high":word(model,"maximum","最大值"),"low":word(model,"minimum","最小值")}.get(rule["stat"],what)
    return f"{rule['measure']} · {what} {rule['op']} {rule['limit']} {rule['unit']}"


def finding(model):
    d=model["decision"]
    chosen=d["selected"]
    if not chosen:
        return word(model,"No setting met the stated limit.","没有一组满足指定限值。")
    main=model["charts"][0]
    value=next(c["primary"] for c in d["rows"] if c["label"]==chosen[0])
    amount=f"{value} {main['unit']}"
    rank=word(model,"lowest","最低") if d["objective"]=="lower" else word(model,"highest","最高")
    metric=main["measure"]
    metric=metric[:1].lower()+metric[1:] if metric[1:].islower() else metric
    if model.get("zh"):
        prefix="满足条件的各组中，" if d["criterion"] else ""
        return f"{prefix}{'、'.join(chosen)}的{metric}{stat_name(model)}{'并列' if len(chosen)>1 else ''}{rank}（{amount}）。"
    qualify=" qualifying" if d["criterion"] else ""
    verb="tied for" if len(chosen)>1 else "had"
    return f"{', '.join(chosen)} {verb} the {rank}{qualify} {stat_name(model)} for {metric} ({amount})."


def status(model,check):
    if check["label"] in model["decision"]["selected"]:
        return word(model,"Selected","选中")
    if not check["eligible"]:
        return word(model,"Fails","不满足")
    return word(model,"Meets","满足") if model["decision"]["criterion"] else ""


def coord(scale,value):
    lo,hi=map(Decimal,scale["domain"])
    x,end=scale["range_svg"]
    return x+(end-x)*float((value-lo)/(hi-lo)) if hi!=lo else (x+end)/2


def stroke(group,x1,x2,y,color,width=2,**style):
    tag(group,"line",x1=x1,x2=x2,y1=y,y2=y,stroke=color,stroke_width=width,**style)


def dot(group,x,y,r=6):
    tag(group,"circle",cx=x,cy=y,r=r,fill=INK)


def whisker(group,a,b,y):
    stroke(group,a,b,y,TEAL,3.5)
    for x in (a,b):
        tag(group,"line",x1=x,x2=x,y1=y-8,y2=y+8,stroke_width=2,stroke=TEAL)


def values(item):
    c=item["cells"]
    return [c["value"]]+([f"[{c['low']}, {c['high']}]"] if "bounds" in item else [])


def height(page,text,width,height_limit,size):
    item=dict(id="paired text",box=(0,0,width,height_limit),size=size)
    lines,actual=fit_label(item,[text],page.font,page.min_size)
    return actual*(1+1.25*(len(lines)-1))


def draw(page,spec,root):
    model=bind(spec,root,page.evidence)
    model["zh"]=spec.get("language")=="zh"
    d=model["decision"]
    steps=spec["method"]
    if not isinstance(steps,list) or not 1<=len(steps)<=3:
        raise ValueError("pair: supply 1–3 short method steps")
    if set(spec["result"])!={"pair"} or set(spec["conclusion"])!={"scope"}:
        raise ValueError("pair computes its own finding. Supply only conclusion.scope and its refs.")
    charts=model["charts"]
    f=max(16,page.min_size)
    if f>20:
        raise ValueError("pair needs two legible scales. Use a wider sheet or a single-metric chart.")
    page.svg.set("data-layout","paired")
    q,m,r,c=[layer(page.svg,key) for key in ("question","method","result","conclusion")]
    criterion=d["criterion"]
    refs=model["refs"]+[key for row in d["rows"] for key in row["refs"]]
    if criterion:
        refs.append(criterion["source"])
    context=page.group(q,"context",refs,condition=model["condition"])
    page.text(context,word(model,"RESEARCH QUESTION","研究问题"),(30,12,300,26),size=f,color=TEAL,bold=True)
    page.text(context,model["condition"],(360,12,610,26),size=f,color=TEAL,right=True)
    headline=spec["question"]["text"]
    size=next((s for s in range(29,23,-1) if advance(headline,s,metric_font(page.font))<=925),29)
    y=page.claim(q,"question",spec["question"],(30,40,940,72),size=size,bold=True)+15
    h=3.45*f
    tag(m,"rect",x=26,y=y,width=948,height=h,rx=7,fill=LIGHT)
    cell=942/len(steps)
    for i,step in enumerate(steps):
        x=30+i*cell
        tag(m,"circle",cx=x+22,cy=y+h/2,r=14,fill=TEAL)
        tag(m,"text",x=x+22,y=y+h/2+.35*f,text_anchor="middle",font_size=f,fill="white",
            font_family=page.font,font_weight="bold").text=str(i+1)
        page.claim(m,f"method-{i+1}",step,(x+45,y,cell-50,h),size=f+1,valign="middle")
    y+=h+12
    # Each bracket has one meaning across the page, even if only one metric has limits.
    intervals={ch["interval"] for ch in charts if ch["interval"]}
    if len(intervals)>1:
        raise ValueError("pair needs a single shared interval definition. Use separate legends in a custom figure.")
    key=page.group(r,"key",refs,statistic=model["statistic"],interval=next(iter(intervals),None))
    if intervals:
        whisker(key,34,82,y+f*.65)
    dot(key,58,y+f*.65)
    key_text=stat_name(model).capitalize()
    if intervals:
        key_text+=f"  [{next(iter(intervals))}]"
    page.text(key,key_text,(96,y,346 if criterion else 850,f+7),size=f)
    if criterion:
        label=rule_text(model)
        rule=page.group(r,"rule",[criterion["source"],*model["refs"]],text=label,criterion=criterion)
        tag(rule,"line",x1=453,x2=453,y1=y,y2=y+1.24*f,stroke=RULE,stroke_width=3,stroke_dasharray="5 3")
        page.text(rule,label,(466,y,504,f+7),size=f,bold=True,color=RULE)
    y+=f+14
    page.text(r,word(model,"Setting","设置"),(36,y,158,31),size=f+1,bold=True)
    page.text(r,word(model,"Decision","判断"),(872,y,102,31),size=f,bold=True)
    top=y+2*f
    # Lay out the actual interpretation first to reserve its full height.
    explanation=finding(model)
    claim=page.group(c,"conclusion",refs,text=explanation,comparison=d)
    scope=spec["conclusion"]["scope"]
    footer=(page.height-1.3*f-18-height(page,explanation,940,3.2*f,22)
            -height(page,scope["text"],940,3*f,f))
    end=page.text(claim,explanation,(30,footer+10,940,3.2*f),size=22,bold=True)
    page.claim(c,"scope",scope,(30,end+8,940,3*f),size=f)
    stroke(c,30,970,footer,TEAL,2.5)
    count=len(d["rows"])
    pitch=(footer-top-2.45*f)/count
    if pitch<2.95*f:
        raise ValueError("insufficient height for all paired rows. Increase height, keep both metrics and units.")
    scales=[]
    for i,check in enumerate(d["rows"]):
        row=page.group(r,f"setting-{i+1}",check["refs"],label=check["label"],eligible=check["eligible"])
        lead=check["label"] in d["selected"]
        yy=top+pitch*i
        if lead:
            tag(row,"rect",x=26,y=yy,width=948,height=pitch,fill=LIGHT)
            tag(row,"rect",x=26,y=yy,width=5,height=pitch,fill=TEAL)
        stroke(row,30,970,yy,LINE,1.2)
        page.text(row,check["label"],(36,yy,158,pitch),size=f+1,bold=lead,valign="middle")
        if status(model,check):
            mark=page.group(row,f"decision-{i+1}",check["refs"]+([criterion["source"]] if criterion else []),
                            text=status(model,check))
            page.text(mark,status(model,check),(872,yy,104,pitch),size=f,bold=lead,valign="middle",
                      color=TEAL if lead else (INK if check["eligible"] else RULE))
    stroke(r,30,970,top+pitch*count,LINE,1.2)
    for k,(ch,(left,right)) in enumerate(zip(charts,[(202,494),(515,850)]),1):
        colrefs=[item["ref"] for item in ch["items"]]
        col=page.group(r,f"metric-{k}",colrefs,columns=ch["columns"],text=title(ch))
        page.text(col,title(ch),(left,y,right-left,2*f-1),size=f+2,bold=True)
        width=max(advance(t,f,metric_font(page.font)) for item in ch["items"] for t in values(item))+16
        tip=right-width-16
        if tip-left<95:
            raise ValueError("paired numeric labels leave too little room for a scale. Use shorter source units.")
        scale=dict(domain=list(map(str,ch["domain"])),range_svg=[left,tip],unit=ch["unit"],measure=ch["measure"])
        scales.append(scale)
        if k==2 and criterion:
            xx=coord(scale,Decimal(criterion["limit"].replace("−","-")))
            # Some SVG importers drop dash arrays. Leave physical gaps at the
            # whiskers so a point near the cutoff remains independently visible.
            grid=page.group(col,"criterion",[criterion["source"],*colrefs],text=rule_text(model))
            for j in range(count+1):
                cy=top+pitch*j
                tag(grid,"line",x1=xx,x2=xx,y1=cy-(pitch/2-10 if j else 0),
                    y2=cy+(pitch/2-10 if j<count else 0),stroke=RULE,stroke_width=2.6)
        for i,item in enumerate(ch["items"]):
            row=page.group(col,f"metric-{k}-row-{i+1}",[item["ref"]],cells=item["cells"])
            mid=top+(i+.5)*pitch
            stroke(row,left,tip,mid,LINE,1.7)
            if "bounds" in item:
                a,b=[coord(scale,v) for v in item["bounds"]]
                whisker(row,a,b,mid)
            dot(row,coord(scale,item["value"]),mid)
            lines=values(item)
            for j,line in enumerate(lines):
                ty=mid+(j-len(lines)/2)*1.30*f
                page.text(row,line,(right-width,ty,width,1.3*f),size=f,right=True,bold=j==0,valign="middle")
        bottom=top+pitch*count+4
        if scale["domain"][0]==scale["domain"][1]:
            page.text(col,"0",((left+tip)/2-5,bottom,40,1.5*f),size=f)
        else:
            for j,t in enumerate(scale["domain"]):
                page.text(col,t,(left+(tip-left)*j/2,bottom,(tip-left)/2,1.5*f),size=f,right=bool(j))
    page.scale=scales
    page.checks.append(dict(target="conclusion",status="calculated",**d))
    return page
