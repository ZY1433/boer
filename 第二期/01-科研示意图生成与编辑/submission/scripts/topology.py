"""Place a directional relation diagram without assigning scientific meaning to positions."""
import math
from collections import Counter
from graphlib import TopologicalSorter

from label_layout import advance, metric_font, wrap
from sources import resolve_value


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


def print_budget(spec, sources, family):
    """Compute space in SVG units at the requested final physical width."""
    minimum = spec.get("min_font_pt", 6.5)
    mm = spec["width_mm"]
    if not all(math.isfinite(x) and x > 0 for x in (minimum, mm)):
        raise ValueError("positive finite min_font_pt and width_mm required")
    widths, sizes, lines = [], [], []
    for node in spec["nodes"]:
        size = node.get("size", 17)
        if not math.isfinite(size) or size <= 0:
            raise ValueError("invalid node text size")
        sizes.append(size)
        values = [resolve_value(v, sources) for v in node["lines"]]
        lines.append((values, size))
        widths.extend(advance(v, size, family) for v in values)
    labels = [e.get("display_label", e.get("label", "")) for e in spec.get("edges", [])]
    if any(labels) or spec.get("palette") or spec.get("caption"):
        sizes.append(15)
    limit = math.floor(min(*sizes, 21) * mm * 72 / (25.4 * minimum) * .995)
    if limit < 100:
        raise ValueError("target width too small at requested font size")
    desired = max(68, math.ceil(max(widths, default=0))+12)
    box_w = min(desired, 172, limit-48)
    box_h = 36
    for values, size in lines:
        parts = [part for value in values for part in wrap(value, box_w-10, size, family)]
        box_h = max(box_h, math.ceil((1 + 1.25*(len(parts)-1))*size)+12)
    edge_width = math.ceil(max((advance(label,15,family) for label in labels),default=0))
    return limit, box_w, box_h, edge_width


def chain_layout(spec, ordered, family, limit, w, h, label_w):
    """Pack a simple path into rows. Adjacent rows share a vertical end port."""
    gap = max(24, label_w + 18)
    cols = min(len(ordered), max(1, (limit-24+gap)//(w+gap)))
    # Balance the final two rows instead of putting a single box on its own.
    rows = math.ceil(len(ordered)/cols)
    cols = math.ceil(len(ordered)/rows)
    if cols == 1:
        w = max(w, label_w+36)
    span = cols*w + (cols-1)*gap
    width = max(span+24, min(limit, 360))
    if width > limit:
        raise ValueError("relation label too wide at print size; shorten it or use numbered keys")
    heading = wrap(spec["title"], width-48, 21, family)
    top = 12 + 26*len(heading)
    boxes = {}
    for i, node in enumerate(ordered):
        row, col = divmod(i, cols)
        if row%2:
            col = cols-1-col
        boxes[node["id"]] = [(width-span)/2+col*(w+gap), top+row*(h+46), w, h]
    edges = []
    for edge in spec["edges"]:
        x,y,_,_ = boxes[edge["from"]]
        u,v,_,_ = boxes[edge["to"]]
        if y == v:
            a,b = ([x+w,y+h/2],[u,y+h/2]) if x<u else ([x,y+h/2],[u+w,y+h/2])
            label = [(a[0]+b[0])/2, a[1]-7]
        else:
            # Keep turn labels on the inside of the figure, clear of the route.
            side = 1 if x < width/2-w/2 or cols == 1 else -1
            port_x = x+(12 if side==1 else w-12)
            a,b = [port_x,y+h],[port_x,v]
            label = [port_x+side*(label_w/2+10), (a[1]+b[1])/2+5]
        edges.append(dict(edge, ports=[a,b], label_xy=label))
    bottom = top+rows*h+(rows-1)*46
    caption = wrap(spec["caption"]["text"],width-48,15,family) if spec.get("caption") else []
    caption_y = bottom+25+len(spec.get("palette",{}))*22
    height = caption_y+len(caption)*21+8 if caption or spec.get("palette") else bottom+10
    return dict(spec, canvas=[width,height], heading_lines=heading, caption_lines=caption,
                caption_y=caption_y, legend_xy=[24,bottom+25], edges=edges,
                nodes=[dict(n, box=boxes[n["id"]]) for n in spec["nodes"]])


def stacked_layout(spec, levels, family, limit, needed_w, needed_h, label_w):
    """Use top-to-bottom ranks for a narrow acyclic graph with adjacent levels."""
    breadth = max(map(len, levels))
    gutter = 36
    margins = 48+(breadth-1)*gutter
    width = min(limit, max(410, margins+breadth*max(needed_w,132), 4*label_w+100))
    w = min(max(needed_w,148),(width-margins)//breadth)
    if w<needed_w:
        raise ValueError("too many nodes across the same rank; split the panel or use explicit geometry")
    h = max(46,needed_h)
    heading = wrap(spec["title"],width-48,21,family)
    gap = 70 if label_w else 46
    y0 = 23+26*len(heading)
    boxes = {}
    for i,level in enumerate(levels):
        for j,node in enumerate(level):
            x = (width-w)/2 + (j-(len(level)-1)/2)*(w+gutter)
            boxes[node["id"]] = [x,y0+i*(h+gap),w,h]

    def port_positions(endpoint,other):
        incident = {key:[] for key in boxes}
        for e in spec["edges"]:
            incident[e[endpoint]].append(e)
        ports = {}
        for key,items in incident.items():
            items.sort(key=lambda e:(boxes[e[other]][0],e["id"]))
            for j,item in enumerate(items,1):
                ports[item["id"]] = boxes[key][0]+w*j/(len(items)+1)
        return ports

    starts,ends = port_positions("from","to"),port_positions("to","from")
    edges = []
    for edge in spec["edges"]:
        sx,dx = starts[edge["id"]], ends[edge["id"]]
        sy,dy = boxes[edge["from"]][1]+h,boxes[edge["to"]][1]
        # A straight terminal segment keeps the arrow out of the destination label.
        bends = [[sx,sy+12],[dx,dy-12]] if sx!=dx else []
        side = -1 if sx+dx < width else 1
        tx = (sx+dx)/2 + side*(label_w/2 + 10 + abs(dx-sx)*12/(gap-24))
        edges.append(dict(edge,ports=[[sx,sy],[dx,dy]],via=bends,label_xy=[tx,(sy+dy)/2+5]))
    bottom = y0+(len(levels)-1)*(h+gap)+h
    caption = wrap(spec["caption"]["text"],width-48,15,family) if spec.get("caption") else []
    caption_y = bottom+25+len(spec.get("palette",{}))*22
    height = caption_y+len(caption)*21+8 if caption or spec.get("palette") else bottom+20
    return dict(spec,canvas=[width,height],heading_lines=heading,caption_lines=caption,
                caption_y=caption_y,legend_xy=[24,bottom+25],edges=edges,
                nodes=[dict(n,box=boxes[n["id"]]) for n in spec["nodes"]])


def arrange(spec, sources):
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
    bypass = [e["id"] for e in edges if e["id"] in feedback or rank[e["to"]] - rank[e["from"]] > 1]
    family = metric_font(spec.get("font", "sans-serif"))
    limit, needed_w, needed_h, label_w = print_budget(spec,sources,family)
    box_w, box_h, gap = 172, max(68,needed_h), max(150,label_w+18)
    if "port_spacing" in spec:
        spacing = spec["port_spacing"]
        if not math.isfinite(spacing) or spacing <= 0:
            raise ValueError("port_spacing must be finite and positive")
        counts = Counter((k,e[k]) for e in edges for k in ("from","to"))
        box_h = max(box_h, (1+max(counts.values(),default=0))*spacing)
    width = len(columns)*(box_w+gap)-gap+48
    if width > limit:
        if (not bypass and len(columns)==len(nodes)==len(edges)+1 and
                all("via" not in e and "label_xy" not in e for e in edges)):
            return chain_layout(spec,[col[0] for col in columns],family,limit,needed_w,needed_h,label_w)
        gap = max(56 if bypass else 40, label_w+18)
        box_w = max(needed_w, min(box_w,(limit-48-gap*(len(columns)-1))//len(columns)))
        width = len(columns)*(box_w+gap)-gap+48
        if width>limit:
            if not bypass and all("via" not in e and "label_xy" not in e for e in edges):
                return stacked_layout(spec,columns,family,limit,needed_w,needed_h,label_w)
            raise ValueError("branching diagram exceeds print width; split panels or supply explicit coordinates")
    row_pitch = box_h+64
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
    targets = {key:set() for key in boxes}
    for edge in edges:
        if edge["id"] not in bypass:
            targets[edge["from"]].add(edge["to"])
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
            # Offset toward the outside of a fan. Labels on the inside of a
            # split collide near the shared port, especially in short gaps.
            text_w = advance(edge.get("display_label",edge.get("label","")),15,family)
            diagonal = left-right-32
            clearance = 8 + abs(by-ay)*min(text_w/diagonal,1)/2
            split = len(targets[edge["from"]])>1
            below = by>ay if split else by<ay
            label_y = (ay+by)/2 + (clearance+13 if below else -clearance)
        edge.setdefault("label_xy", [(right+left)/2, label_y])
        routed.append(edge)
    bottom = top + (rows-1)*row_pitch + box_h
    categories = len(spec.get("palette", {}))
    caption_top = bottom+25+categories*22
    return dict(spec, canvas=[width, caption_top+len(caption)*21+8],
                heading_lines=heading, caption_lines=caption, caption_y=caption_top,
                legend_xy=[24, bottom+25],
                nodes=[dict(n, box=boxes[n["id"]]) for n in nodes], edges=routed)
