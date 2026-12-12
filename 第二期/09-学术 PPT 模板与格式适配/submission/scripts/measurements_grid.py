"""Reconcile the values in a native visual with an aligned numeric PDF table."""
import re

import fitz

from sources import QUANTITY, endpoint, normalized


def center(word):
    return (word[0]+word[2])/2


def lines(words):
    rows = []
    for w in sorted(words, key=lambda w: (w[1], w[0])):
        if not rows or abs(rows[-1][0][1]-w[1]) > 2:
            rows.append([])
        rows[-1].append(w)
    return [sorted(group,key=center) for group in rows]


def key(text):
    return normalized(text).casefold()


def read_columns(page, entry, labels):
    """Read only full, unambiguous rows in the *cited* block. Never choose by output values."""
    textpage = page.get_textpage(flags=fitz.TEXTFLAGS_TEXT)
    blocks = [b for b in page.get_text("blocks", textpage=textpage) if b[6]==0]
    block = blocks[entry["pdf_block"]-1]
    words = page.get_text("words", textpage=textpage)
    wanted = [key(name) for name in labels]
    if len(wanted) < 2 or not all(wanted) or len(set(wanted)) != len(wanted):
        return None
    members = {}
    for row in lines(w for w in words if w[5]==block[5]):
        for j in range(1,len(row)):
            name = key(" ".join(w[4] for w in row[:j]))
            if name not in wanted:
                continue
            values = row[j:]
            if (name in members or any(not QUANTITY.fullmatch(w[4]) or not endpoint(w[4]) for w in values)
                    or key(" ".join(w[4] for w in row)) not in key(entry["quote"])):
                return None
            members[name] = values
            break
    if set(members) != set(wanted) or len({len(v) for v in members.values()}) != 1:
        return None
    columns = list(zip(*(members[name] for name in wanted), strict=True))
    centers = [sum(map(center,col))/len(col) for col in columns]
    if any(max(map(center,col))-min(map(center,col))>12 for col in columns):
        return None
    # Only look directly above this block and within its horizontal extent: another
    # table can share the same y coordinates in a two-column paper.
    top = min(w[1] for col in columns for w in col)
    size = max(w[3]-w[1] for col in columns for w in col)
    header = [w for w in words if top-3.3*size < w[1] < top-2 and
              block[0]-3 < center(w) < block[2]+size*1.3]
    result = []
    for idx,(mid,col) in enumerate(zip(centers,columns,strict=True)):
        left = (centers[idx-1]+mid)/2 if idx else mid - (min(centers[1]-mid, 5*size)/2 if len(centers)>1 else 3*size)
        right = (centers[idx+1]+mid)/2 if idx+1<len(centers) else block[2]+size*1.3
        heading = " ".join(w[4] for row in lines(header) for w in row if left <= center(w) < right)
        result.append({"header":heading, "column":idx+1, "cells":[
            {"category":label,"source_text":w[4],
             "box_pt":[round(float(v),2) for v in w[:4]]} for label,w in zip(labels,col,strict=True)]})
    return result


def units(text):
    unit = re.search(r"[(（\[]([^()（）\[\]]+)[)）\]]\s*$",text)
    word = normalized(unit[1]) if unit else ""
    return {"seconds":"s","second":"s","sec":"s","秒":"s","milliseconds":"ms",
            "minutes":"min","minutes.":"min","毫秒":"ms","percent":"%"}.get(word.lower(),word)


def header_score(name, header):
    def tokens(text):
        return set(re.findall(r"[^\W_]+",re.split(r"[(（\[]", text)[0].casefold()))
    a,b = tokens(name),tokens(header)
    hits = sum(any(u==v or min(len(u),len(v))>=3 and (u.startswith(v) or v.startswith(u))
                   for v in b) for u in a)
    return (10 if a and a==b else 0) + 2*hits + int(bool(units(name)) and units(name)==units(header))


def compare_title(title, grid):
    """Test an explicit two-group direction only on an identified, unambiguous metric."""
    if not grid or len(grid["columns"])!=1 or grid["ambiguous"]:
        return
    text = title.casefold()
    if re.search(r"[?？;；]|\b(?:not|never|no|without|might|may|could|would|if|except|unlikely|barely)\b"
                 r"|n['’]t|不|没|未|可能|是否|若|假设", text):
        return
    column, = grid["columns"]
    names = {cell["category"].casefold():cell for cell in column["cells"]}
    pattern = "|".join(re.escape(n) for n in sorted(names,key=len,reverse=True))
    matches = list(re.finditer(r"(?<![a-z0-9])(?:"+pattern+r")(?![a-z0-9])",text))
    if len(matches)!=2 or matches[0].group()==matches[1].group():
        return
    left,right = matches
    a,b = names[left.group()], names[right.group()]
    between = text[left.end():right.start()].strip()
    predicate = between
    if between=="比":
        predicate = text[right.end():].strip()
    header = column["header"].casefold()
    sign = 0
    if re.search(r"\b(?:score|accuracy|precision|recall|f1|auc)\b|得分|准确率|召回率",header):
        if re.fullmatch(r"(?:significantly )?(?:outperforms|beats|surpasses|trails|lags behind)|优于|领先于|落后于",predicate):
            sign = -1 if re.search("trails|lags behind|落后于",predicate) else 1
    elif re.search(r"\b(?:time|latency|duration|delay)\b|时延|延迟|耗时",header):
        timing = re.search(r"\b(faster|slower) than$|^(更?快|更?慢)$",predicate)
        if timing:
            sign = -1 if re.search("faster|快",timing[0]) else 1
    if not sign:
        return
    v1,v2 = (endpoint(cell["source_text"])[0] for cell in (a,b))
    agreed = (v1-v2)*sign > 0
    grid["title_check"] = {"left":a["category"],"right":b["category"],
                           "expected_relation":">" if sign>0 else "<","agrees":agreed}
    if not agreed:
        grid["status"] = "conflict"
        grid["issues"].append(f"title direction conflicts with {column['ref']} {column['header']}: "
                              f"{a['category']} {v1}, {b['category']} {v2}")


def compare_grid(labels, series, refs, evidence, sources):
    """Bind by group name and column heading, even when the slide reorders the groups."""
    checks, issues, undecided = [], [], []
    for ref in refs:
        entry = evidence[ref]
        if not entry.get("pdf_block") or not all(key(s) in key(entry["quote"]) for s in labels):
            continue
        with fitz.open(sources[entry["source"]]["path"]) as doc:
            columns = read_columns(doc[entry["at"]-1],entry,labels)
        if not columns:
            continue
        for name,values in series:
            scores = [header_score(name,col["header"]) for col in columns]
            if max(scores)==0 or scores.count(max(scores))!=1:
                undecided.append({"ref":ref, "series":name, "headings":[c["header"] for c in columns]})
                continue
            column = columns[scores.index(max(scores))]
            unit, original = units(name), units(column["header"])
            checks.append({"ref":ref, "source":entry["source"], "at":entry["at"],
                           "pdf_block":entry["pdf_block"], "series":name, **column})
            if unit and original and unit != original:
                issues.append(f"{name}: unit differs from {ref} {column['header']}")
            for value, cell in zip(values,column["cells"],strict=True):
                raw = endpoint(cell["source_text"])
                shown = endpoint(str(value))
                if (not shown or raw[0] != shown[0] or
                        (raw[1] or original) and (shown[1] or unit) and (raw[1] or original)!=(shown[1] or unit)):
                    issues.append(f"{name}, {cell['category']}: {value} vs {ref} "
                                  f"{column['header']} {cell['source_text']}")
    if not checks and not undecided:
        return None
    complete = len({c["series"] for c in checks}) == len(series) and not undecided
    return {"status":"conflict" if issues else "matched" if complete else "review",
            "columns":checks, "ambiguous":undecided, "issues":issues}


def visual_grid(shape, refs, entries, sources):
    if shape.has_table:
        data = [[cell.text.strip() for cell in row.cells] for row in shape.table.rows]
        if len(data)<3 or len(data[0])<2:
            return None
        labels = [r[0] for r in data[1:]]
        series = [(title,[row[j] for row in data[1:]]) for j,title in enumerate(data[0]) if j]
    elif shape.has_chart:
        try:
            chart = shape.chart
            if len(chart.plots) != 1:
                return None
            labels = [str(c.label).strip() for c in chart.plots[0].categories]
            series = [(s.name or "",list(s.values)) for s in chart.series]
        except (ValueError, TypeError, AttributeError, KeyError, IndexError):
            return None
    else:
        return None
    if not series or any(len(v) != len(labels) for _,v in series):
        return None
    return compare_grid(labels,series,refs,entries,sources)
