"""Place workflow nodes in dependency columns, preserving any supplied boxes."""
from collections import defaultdict
from graphlib import CycleError, TopologicalSorter
from math import ceil, isfinite

from draw import wrap

WORKFLOW = {"step", "milestone", "decision"}


def stage_size(node, w=216):
    if "size" in node:
        return node["size"]
    h = max(82, 24 + 24*len(node["lines"]))
    if node["shape"] in WORKFLOW:
        # Reserve enough height for wrapped words before routing. A diamond only
        # has a narrow rectangular area in the middle of its bounding box.
        decision = node["shape"] == "decision"
        usable = w*.60 if decision else w-16
        lines = sum(len(wrap(line, usable, 14)) for line in node["lines"])
        h = max(h, ceil(lines*1.22*14 / (.36 if decision else .82)))
    return w,h


def turn_ports(node, inlet, outlet, returns, reverse):
    ports = node.get("ports", {})
    anchors = {port[0] for name,port in ports.items()
               if node["id"]+"."+name in returns or port not in (["W","in"], ["E","out"])}
    if inlet in anchors:
        inlet = "E" if reverse else "W"
    if outlet in anchors:
        outlet = "W" if reverse else "E"
    rotated = {}
    for name, port in ports.items():
        if node["id"]+"."+name not in returns:
            if port == ["W","in"]:
                port = [inlet,"in"]
            elif port == ["E","out"]:
                port = [outlet,"out"]
        rotated[name] = port
    # A reserved loop port or an explicitly positioned nozzle can occupy the
    # desired side. Retain the original layout in that case.
    occupied = {p[0] for name,p in ports.items() if rotated[name] == p}
    if all(p == ports[name] or p[0] not in occupied for name,p in rotated.items()):
        node["ports"] = rotated


def vertical_workflow(columns, budget):
    """Keep a narrow split and join together by transposing the dependency axis."""
    transpose = {"W":"N", "E":"S", "N":"W", "S":"E"}
    top = 0
    for rank in sorted(columns):
        group = columns[rank]
        gaps = 60*(len(group)-1)
        width = min(216, max(152, int((budget-28-gaps)/len(group))))
        row = [(n,*stage_size(n,width)) for n,_,_ in group]
        left = -(sum(w for _,w,_ in row)+gaps)/2
        height = max(h for _,_,h in row)
        for node,w,h in row:
            node["box"] = [left, top+(height-h)/2, w, h]
            node["ports"] = {name:[transpose[p[0]],*p[1:]] for name,p in node.get("ports",{}).items()}
            left += w+60
        # Two 14-unit terminal stubs plus space for a turn between ranks.
        top += height+44


def fold_workflow(spec, columns, heights):
    """Wrap dependency columns as a group. Physical equipment keeps its original geometry."""
    if (any(e["kind"] not in {"sequence","return"} or "via" in e for e in spec["edges"])
            or any(n["shape"] not in WORKFLOW for n in spec["nodes"])):
        return False
    width_pt = spec.get("width_mm", 180) * 72 / 25.4
    # Allow for both page margins and reserve the smallest legend type at print scale.
    budget = width_pt * 13 / 7 - 48
    widths = [max(w for _, w, _ in columns[r]) for r in range(len(columns))]
    if sum(widths) + 104 * (len(widths)-1) <= budget:
        return False
    # Try a smaller column gap before turning the whole workflow vertically.
    # Keep room for terminal stubs, a short label and an outer return lane.
    gap = 104
    forks = [sum(widths[r-1:r+2]) for r in range(1,len(widths)-1) if len(columns[r]) > 1]
    if forks and not spec.get("fixed_ports"):
        lane = 14 if any(e["kind"] == "return" for e in spec["edges"]) else 0
        gap = min(gap,int((budget-lane-max(forks))/2))
        if gap < 60:
            vertical_workflow(columns, budget)
            return True
    returns = {edge[key] for edge in spec["edges"] if edge["kind"] == "return"
               for key in ("from","to")}
    bands = [[]]
    used = 0
    for r, width in enumerate(widths):
        if bands[-1] and used + gap + width > budget:
            bands.append([])
            used = 0
        if bands[-1]:
            used += gap
        bands[-1].append(r)
        used += width
    band_width = max(sum(widths[r] for r in row) + gap*(len(row)-1) for row in bands)
    top = 0
    for index, row in enumerate(bands):
        reverse = index % 2 == 1
        x = band_width if reverse else 0
        height = max(heights[r] for r in row)
        for r in row:
            y = top + (height-heights[r])/2
            for node, w, h in columns[r]:
                node["box"] = [x-w if reverse else x, y, w, h]
                y += h + 64
                if not spec.get("fixed_ports"):
                    inlet = "N" if index and r == row[0] else ("E" if reverse else "W")
                    outlet = "S" if index+1 < len(bands) and r == row[-1] else ("W" if reverse else "E")
                    turn_ports(node, inlet, outlet, returns, reverse)
            x += (-1 if reverse else 1) * (widths[r] + gap)
        top += height + 104
    return True


def place_stages(spec):
    if spec.get("layout") != "stages" or all("box" in n for n in spec["nodes"]):
        return spec
    nodes = [dict(node) for node in spec["nodes"]]
    predecessors = {node["id"]:set() for node in nodes}
    for edge in spec["edges"]:
        if edge["kind"] == "sequence":
            src,dst = (edge[k].partition(".")[0] for k in ("from","to"))
            if src not in predecessors or dst not in predecessors:
                raise ValueError(f"{edge['id']}: sequence references an unknown stage")
            predecessors[dst].add(src)
    rank = {}
    try:
        for stage in TopologicalSorter(predecessors).static_order():
            rank[stage] = max((rank[p]+1 for p in predecessors[stage]),default=0)
    except CycleError as exc:
        raise ValueError("cyclic step precedence: check sequence vs explicit return") from exc

    columns = defaultdict(list)
    occupied = []
    for node in nodes:
        if "box" in node:
            x,y,w,h = node["box"]
            occupied.append((x,y,w,h))
        else:
            w,h = stage_size(node)
        if not all(isfinite(v) and v > 0 for v in (w,h)):
            raise ValueError(f"{node['id']}: invalid stage size")
        columns[rank[node["id"]]].append((node,w,h))
    row_gap, col_gap = 64,104
    heights = {r:sum(h for _,_,h in col)+row_gap*(len(col)-1) for r,col in columns.items()}
    if not occupied and columns and fold_workflow(spec, columns, heights):
        return {**spec, "nodes":nodes}
    x = 0
    for r in sorted(columns):
        y = (max(heights.values())-heights[r])/2
        for node,w,h in columns[r]:
            if "box" not in node:
                # Explicit boxes may cross columns. Skip their space before placing a new box.
                while True:
                    blockers = [by+bh for bx,by,bw,bh in occupied
                                if x < bx+bw and bx < x+w and y < by+bh and by < y+h]
                    if not blockers:
                        break
                    y = max(blockers)+row_gap
                node["box"] = [x,y,w,h]
                occupied.append(node["box"])
            y += h+row_gap
        x += max(w for _,w,_ in columns[r])+col_gap
    return {**spec,"nodes":nodes}
