"""Route editable polylines and place edge labels in SVG coordinates."""
from collections import defaultdict
from math import hypot


def parallel_slots(edges):
    groups = defaultdict(list)
    for key, edge in edges.items():
        groups[tuple(sorted((edge["from"], edge["to"])))].append(key)
    return {key: (i - (len(group)-1)/2, len(group))
            for group in groups.values() for i, key in enumerate(group)}


def clipped(start, end, bends, ha, hb, port):
    route = [start, *bends, end]
    route[0] = port(start, route[1], ha)
    route[-1] = port(end, route[-2], hb)
    return route


def shared_length(p, q, a, b):
    """Project collinear strokes onto the first segment, independent of direction."""
    dx, dy = q[0]-p[0], q[1]-p[1]
    length = hypot(dx, dy)
    if not length:
        return 0
    ux, uy = dx/length, dy/length
    ends = []
    for x, y in (a, b):
        x, y = x-p[0], y-p[1]
        if abs(x*uy - y*ux) > 0.01:
            return 0
        ends.append(x*ux + y*uy)
    return max(0, min(length, max(ends)) - max(0, min(ends)))


def route_edge(edge, slot, centers, heights, node_width, canvas, crosses, port, strokes=()):
    a, b = edge["from"], edge["to"]
    start, end = centers[a], centers[b]
    ha, hb = heights[a], heights[b]
    index, count = slot
    ax, ay = start
    bx, by = end
    width, height = canvas
    routes = []
    if edge.get("via"):
        routes.append(clipped(start, end, [tuple(p) for p in edge["via"]], ha, hb, port))
    elif a == b:
        lift = ha/2 + 20 + 18*abs(index)
        side = -1 if index <= 0 else 1
        bends = [(ax+40+index*4, ay+side*lift), (ax-40-index*4, ay+side*lift)]
        routes.append(clipped(start, end, bends, ha, hb, port))
    else:
        dx, dy = bx-ax, by-ay
        length = hypot(dx, dy)
        # A canonical normal keeps A→B and B→A in separate tracks.
        sign = 1 if a < b else -1
        offset = index * 36 * sign
        mid = ((ax+bx)/2 - dy/length*offset, (ay+by)/2 + dx/length*offset)
        if count > 1 or bx > ax or by != ay:
            routes.append(clipped(start, end, [mid] if offset else [], ha, hb, port))
        levels = {cy + side*(heights[k]/2 + gap + abs(index)*16)
                  for k, (_, cy) in centers.items() for side in (-1, 1) for gap in (22, 40)}
        for level in sorted(levels, key=lambda v: (abs(v-ay)+abs(v-by), v)):
            if ax == bx or abs(level-ay) <= ha/2+2 or abs(level-by) <= hb/2+2:
                continue
            routes.append(clipped(start, end, [(ax, level), (bx, level)], ha, hb, port))
        # Vertical transitions sometimes require a clear corridor to either side.
        if ay != by:
            sides = {cx + side*(node_width/2 + 24 + abs(index)*16)
                     for cx, _ in centers.values() for side in (-1, 1)}
            for side_x in sorted(sides, key=lambda v: (abs(v-ax)+abs(v-bx), v)):
                if min(abs(side_x-ax), abs(side_x-bx)) > node_width/2+2:
                    routes.append(clipped(start, end, [(side_x, ay), (side_x, by)], ha, hb, port))
    best = None
    best_cost = None
    for route in routes:
        if any(not (0 <= x <= width and 0 <= y <= height) for x, y in route):
            continue
        hits = [other for other, center in centers.items() if other not in (a, b)
                and any(crosses(p, q, center, node_width+4, heights[other]+4)
                        for p, q in zip(route, route[1:]))]
        # A geometrically clear route can still erase an earlier feedback edge.
        overlaps = defaultdict(float)
        for p, q in zip(route, route[1:]):
            for key, r, s in strokes:
                length = shared_length(p, q, r, s)
                if length > 0.01:
                    overlaps[key] += length
        cost = (len(hits), sum(overlaps.values()))
        if best is None or cost < best_cost:
            best_cost = cost
            best = route, hits, dict(overlaps)
        if not hits and not overlaps:
            break
    if best is None:
        raise ValueError(f"{edge['id']}: route outside drawing; inspect via points")
    return best


def place_label(edge, route, text_width, boxes, strokes, crosses, canvas):
    width, height = canvas
    candidates = []
    if "label_at" in edge:
        candidates.append(edge["label_at"])
    else:
        segments = sorted(zip(route, route[1:]),
                          key=lambda pq: -hypot(pq[1][0]-pq[0][0], pq[1][1]-pq[0][1]))
        for off, pad in ((0,-7), (0,17), (0,-24), (0,34),
                         (text_width/2+8,-7), (-text_width/2-8,-7),
                         (text_width/2+8,17), (-text_width/2-8,17)):
            for (x1,y1), (x2,y2) in segments:
                for t in (.5, .33, .67):
                    candidates.append((x1+(x2-x1)*t+off, y1+(y2-y1)*t+pad))
        # The middle of a short fanned edge is often its bend, between two segments.
        candidates.extend((x, y-7) for x,y in route[1:-1])
    best = None
    for x, y in candidates:
        box = (x-text_width/2-2, y-13, x+text_width/2+2, y+3)
        hits = [key for key, (l,t,r,b) in boxes if box[0]<r and l<box[2] and box[1]<b and t<box[3]]
        center = (x, (box[1]+box[3])/2)
        hits.extend(key for key,p,q in strokes if crosses(p,q,center,box[2]-box[0],box[3]-box[1]))
        if box[0]<0 or box[1]<0 or box[2]>width or box[3]>height:
            hits.append("canvas boundary")
        if best is None or len(hits) < len(best[3]):
            best = (x, y, box, hits)
        if not hits:
            break
    return best
