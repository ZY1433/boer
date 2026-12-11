"""Place a directional relation diagram without assigning scientific meaning to positions."""
from graphlib import TopologicalSorter

from label_layout import advance, metric_font, wrap


def forward_dependencies(nodes, edges):
    """Remove DFS back edges only from the ranking graph, retaining all edges for drawing."""
    outgoing = {node["id"]: [] for node in nodes}
    if not outgoing or len(outgoing) != len(nodes):
        raise ValueError("topology requires unique, nonempty nodes")
    for edge in edges:
        if edge["from"] not in outgoing or edge["to"] not in outgoing:
            raise ValueError(f"unknown endpoint on {edge['id']}")
        outgoing[edge["from"]].append(edge)
    parents = {node:set() for node in outgoing}
    visited, active, feedback = set(), set(), set()
    for node in outgoing:
        if node in visited:
            continue
        active.add(node)
        visited.add(node)
        stack = [(node, iter(outgoing[node]))]
        while stack:
            current, following = stack[-1]
            edge = next(following, None)
            if edge is None:
                active.remove(current)
                stack.pop()
                continue
            target = edge["to"]
            if target in active:
                feedback.add(edge["id"])
            else:
                parents[target].add(current)
                if target not in visited:
                    visited.add(target)
                    active.add(target)
                    stack.append((target, iter(outgoing[target])))
    return parents, feedback


def arrange(spec):
    if spec.get("layout") != "topology":
        return spec
    nodes, edges = spec["nodes"], spec.get("edges", [])
    if spec.get("groups") or any("box" in node or "group" in node for node in nodes):
        raise ValueError("use explicit geometry for spatial groups or fixed positions")
    parents, feedback = forward_dependencies(nodes, edges)
    rank = {}
    for key in TopologicalSorter(parents).static_order():
        rank[key] = max((rank[p] + 1 for p in parents[key]), default=0)
    columns = [[] for _ in range(max(rank.values()) + 1)]
    for node in nodes:
        columns[rank[node["id"]]].append(node)
    box_w, box_h, gap, row_pitch = 172, 68, 150, 132
    bypass = [e["id"] for e in edges if e["id"] in feedback or rank[e["to"]] - rank[e["from"]] > 1]
    width = len(columns)*(box_w+gap)-gap+48
    family = metric_font(spec.get("font", "sans-serif"))
    heading = wrap(spec["title"], width-48, 21, family)
    caption = wrap(spec["caption"]["text"], width-48, 15, family) if spec.get("caption") else []
    top = 38 + len(heading)*26 + len(bypass)*38
    rows = max(map(len, columns))
    boxes = {}
    for i, column in enumerate(columns):
        for j, node in enumerate(column):
            x = 24 + i * (box_w + gap)
            y = top + (j + (rows - len(column)) / 2) * row_pitch
            boxes[node["id"]] = [x, y, box_w, box_h]
    def ports(endpoint, other):
        groups = {key: [] for key in boxes}
        for edge in edges:
            groups[edge[endpoint]].append(edge)
        result = {}
        for key, incident in groups.items():
            incident.sort(key=lambda e: (boxes[e[other]][1], e["id"]))
            for j, edge in enumerate(incident, 1):
                result[edge["id"]] = boxes[key][1]+box_h*j/(len(incident)+1)
        return result

    starts, ends = ports("from", "to"), ports("to", "from")
    routed = []
    for edge in edges:
        a, b = boxes[edge["from"]], boxes[edge["to"]]
        right, left = a[0] + box_w, b[0]
        ay, by = starts[edge["id"]], ends[edge["id"]]
        edge = dict(edge)
        if edge["id"] in feedback:
            edge["feedback"] = True
        edge["ports"] = [[right, ay], [left, by]]
        if edge["id"] in bypass:
            track = top - 18 - 38 * bypass.index(edge["id"])
            edge.setdefault("via", [[right+22, ay], [right+22, track], [left-22, track], [left-22, by]])
            label_y = track - 6
        else:
            edge.setdefault("via", [[right+16, ay], [left-16, by]])
            slope = abs(by-ay)/(left-right-32)
            clearance = 8 + slope*advance(edge.get("display_label", edge.get("label", "")), 15, family)/2
            label_y = (ay+by)/2 + (clearance+13 if by < ay else -clearance)
        edge.setdefault("label_xy", [(right+left)/2, label_y])
        routed.append(edge)
    bottom = top + (rows-1)*row_pitch + box_h
    categories = len(spec.get("palette", {}))
    caption_top = bottom+25+categories*22
    return dict(spec, canvas=[width, caption_top+len(caption)*21+8],
                heading_lines=heading, caption_lines=caption, caption_y=caption_top,
                legend_xy=[24, bottom+25],
                nodes=[dict(n, box=boxes[n["id"]]) for n in nodes], edges=routed)
