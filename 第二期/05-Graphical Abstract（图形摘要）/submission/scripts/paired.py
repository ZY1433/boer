"""Bind a pair of measures to a shared cohort of labels, without positional joins."""
import csv

from comparison import number, rows_for
from sources import digest, input_path, source_ids

BASIC = ("label","condition","measure","value","unit")
BOUNDS = ("low","high","interval")


def bind(spec, root, sources):
    """Read the selected source table once. Retain the original row and line in each entry."""
    p = spec["result"]["pair"]
    refs = source_ids(p,sources)
    measures, cohort = p["metrics"], p["condition"]
    if (not isinstance(measures,list) or len(measures)!=2 or
            not all(isinstance(m,str) and m.strip() for m in measures) or measures[0]==measures[1]
            or not isinstance(cohort,str) or not cohort.strip()):
        raise ValueError("pair needs two distinct metric names and a condition")
    if p.get("statistic") not in ("median","mean","value"):
        raise ValueError("identify the reported statistic as median, mean or value")
    path = input_path(root,p["file"])
    fingerprint = digest(path)
    by_measure = [{},{}]
    columns = {k:k for k in (*BASIC,*BOUNDS)}
    if set(p.get("columns",{}))-columns.keys():
        raise ValueError("unrecognized pair column")
    columns.update(p.get("columns",{}))
    if len(set(columns.values()))!=len(columns):
        raise ValueError("pair roles need distinct columns")
    with path.open(encoding="utf-8-sig",newline="") as stream:
        reader = csv.DictReader(stream,delimiter="\t" if path.suffix.lower()==".tsv" else ",")
        names = reader.fieldnames or []
        if len(set(names))!=len(names) or not all(columns[k] in names for k in BASIC):
            raise ValueError("missing or duplicate pair column. Check headers and columns.")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"{p['file']} line {reader.line_num}: inconsistent fields")
            measure = row[columns["measure"]].strip()
            if row[columns["condition"]].strip()!=cohort or measure not in measures:
                continue
            group = by_measure[measures.index(measure)]
            label = row[columns["label"]].strip()
            if not label or label in group:
                raise ValueError(f"{measure}: empty or duplicate label {label!r} at line {reader.line_num}")
            key = f"pair-line-{reader.line_num}"
            if key in sources:
                raise ValueError(f"{key}: conflicting evidence id")
            sources[key] = dict(file=p["file"],sha256=fingerprint,line_end=reader.line_num,row=row,
                                check="condition, metric and label matched")
            group[label] = key
    names = list(by_measure[0])
    if set(names)!=set(by_measure[1]):
        raise ValueError(f"unpaired labels: {sorted(set(names)^set(by_measure[1]))}. Resolve missing rows.")
    if not 2<=len(names)<=5:
        raise ValueError("expected 2–5 matched settings under the selected condition")
    charts = []
    for group in by_measure:
        ids = [group[label] for label in names]
        has_bounds = any(sources[r]["row"].get(columns[k],"").strip() for r in ids for k in BOUNDS)
        fields = BASIC+BOUNDS if has_bounds else BASIC
        chart = dict(kind="measurement",rows=ids,columns={k:columns[k] for k in fields})
        items, low, high = rows_for(chart,sources)
        first = items[0]["cells"]
        for item in items:
            if has_bounds and not item["bounds"][0]<=item["value"]<=item["bounds"][1]:
                raise ValueError(f"{item['ref']}: estimate outside the reported interval. Check the statistic.")
        charts.append(dict(items=items,domain=[low,high],unit=first["unit"],measure=first["measure"],
                           columns=chart["columns"],interval=first.get("interval")))
    decision = select(p,charts,sources)
    return dict(condition=cohort,statistic=p["statistic"],refs=refs,charts=charts,decision=decision)


def select(p,charts,sources):
    """Rank only eligible rows. Keep exact ties and the empty set visible."""
    left,right = charts
    objective = p["objective"]
    if objective not in ("lower","higher"):
        raise ValueError("objective must be lower or higher for the first metric")
    rule = p.get("limit")
    checks = []
    criterion = None
    if rule is not None:
        row = sources[rule["source"]]["row"]
        measure = row[rule.get("measure_column","measure")].strip()
        unit = row[rule.get("unit_column","unit")].strip()
        if measure!=right["measure"] or unit!=right["unit"]:
            raise ValueError("criterion must match the second metric and its exact unit")
        stat,op = rule["stat"],rule["op"]
        if stat not in ("low","high","value") or op not in ("<=",">=","<",">"):
            raise ValueError("specify which second-metric value and which inequality to use")
        if stat!="value" and not right["interval"]:
            raise ValueError("criterion needs observed limits, but no interval was supplied")
        raw = row[rule["column"]].strip()
        threshold = number(raw,"criterion")
        right["domain"] = [min(right["domain"][0],threshold),max(right["domain"][1],threshold)]
        criterion = dict(source=rule["source"],column=rule["column"],stat=stat,
                         op=op,limit=raw,unit=unit,measure=measure)
    for a,b in zip(left["items"],right["items"]):
        keep, compared = True,None
        if criterion:
            compared = b["cells"][stat]
            v = number(compared,b["ref"])
            keep = {"<=":v<=threshold,">=":v>=threshold,"<":v<threshold,">":v>threshold}[op]
        checks.append(dict(label=a["cells"]["label"],primary=a["cells"]["value"],tested=compared,
                           eligible=keep,refs=[a["ref"],b["ref"]]))
    valid = [a["value"] for c,a in zip(checks,left["items"]) if c["eligible"]]
    best = (min if objective=="lower" else max)(valid) if valid else None
    chosen = [c["label"] for c,a in zip(checks,left["items"]) if c["eligible"] and a["value"]==best]
    return dict(objective=objective,criterion=criterion,rows=checks,selected=chosen)
