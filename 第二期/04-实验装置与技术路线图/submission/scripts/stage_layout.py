"""Place workflow nodes in dependency columns, preserving any supplied boxes."""
from collections import defaultdict
from graphlib import CycleError, TopologicalSorter
from math import isfinite


def fold_workflow(spec, columns, heights):
    """Wrap dependency columns as a group. Physical equipment keeps its original geometry."""
    if (any(e["kind"] != "sequence" or "via" in e for e in spec["edges"])
            or any(n["shape"] not in {"step", "milestone", "decision"} for n in spec["nodes"])):
        return False
    width_pt = spec.get("width_mm", 180) * 72 / 25.4
    # Allow for both page margins and reserve the smallest legend type at print scale.
    budget = width_pt * 13 / 7 - 48
    widths = [max(w for _, w, _ in columns[r]) for r in range(len(columns))]
    if sum(widths) + 104 * (len(widths)-1) <= budget:
        return False
    bands = [[]]
    used = 0
    for r, width in enumerate(widths):
        if bands[-1] and used + 104 + width > budget:
            bands.append([])
            used = 0
        if bands[-1]:
            used += 104
        bands[-1].append(r)
        used += width
    band_width = max(sum(widths[r] for r in row) + 104*(len(row)-1) for row in bands)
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
                ports = node.get("ports", {})
                # Only rotate conventional logical ports. Preserve named physical sides,
                # fractional positions, and any explicitly fixed port arrangement.
                if (spec.get("fixed_ports") or len(ports) > 2
                        or any(p not in (["W","in"], ["E","out"]) for p in ports.values())):
                    continue
                inlet = "N" if index and r == row[0] else ("E" if reverse else "W")
                outlet = "S" if index+1 < len(bands) and r == row[-1] else ("W" if reverse else "E")
                node["ports"] = {name: [inlet if role == "in" else outlet, role]
                                 for name, (_, role) in ports.items()}
            x += (-1 if reverse else 1) * (widths[r] + 104)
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
            w,h = node.get("size",[216,max(82,24+24*len(node["lines"]))])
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
