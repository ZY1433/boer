"""Place workflow nodes in dependency columns, preserving any supplied boxes."""
from collections import defaultdict
from graphlib import CycleError, TopologicalSorter
from math import isfinite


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
            w,h = node.get("size",[216,max(82,24+24*len(node["lines"]))])
        if not all(isfinite(v) and v > 0 for v in (w,h)):
            raise ValueError(f"{node['id']}: invalid stage size")
        columns[rank[node["id"]]].append((node,w,h))
    row_gap, col_gap = 64,104
    heights = {r:sum(h for _,_,h in col)+row_gap*(len(col)-1) for r,col in columns.items()}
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
