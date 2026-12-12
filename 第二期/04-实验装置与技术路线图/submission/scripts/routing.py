"""Orthogonal routing between physical anchors on rectangular equipment envelopes."""
from heapq import heappop, heappush
from itertools import pairwise
from dataclasses import dataclass
from math import dist, sqrt

SIDES = {"W": (-1, 0), "E": (1, 0), "N": (0, -1), "S": (0, 1)}


@dataclass(frozen=True)
class Port:
    node: str
    role: str
    side: str
    envelope: tuple
    surface: tuple


def node_ports(node):
    """Locate named nozzles on the exact SVG contour and on its routing envelope."""
    x,y,w,h = node["box"]
    ports = {}
    for name, declaration in node.get("ports",{}).items():
        if not name or not isinstance(declaration,list) or len(declaration) not in (2,3):
            raise ValueError(f"{node['id']}.{name}: expected [side, role, optional fraction]")
        side,role = declaration[:2]
        fraction = declaration[2] if len(declaration)==3 else 0.5
        if side not in SIDES or role not in ("in","out","both"):
            raise ValueError(f"{node['id']}.{name}: invalid port side or role")
        if type(fraction) not in (int,float) or not 0 < fraction < 1:
            raise ValueError(f"{node['id']}.{name}: port fraction must be between 0 and 1")
        horizontal = side in ("N","S")
        along = w if horizontal else h
        depth = h if horizontal else w
        px = x + (w*fraction if horizontal else w*(side=="E"))
        py = y + (h*(side=="S") if horizontal else h*fraction)
        inset = contour_inset(node["shape"], w,h, along,depth, fraction,horizontal)
        dx,dy = SIDES[side]
        surface = (px-dx*inset,py-dy*inset)
        if any(dist(surface,p.surface) < 9 for p in ports.values() if p.side == side):
            raise ValueError(f"{node['id']}.{name}: overlapping ports; separate their fractions or enlarge node")
        ports[node["id"]+"."+name] = Port(node["id"],role,side,(px,py),surface)
    return ports


def contour_inset(shape, w,h, along,depth, fraction,horizontal):
    """Distance from a bounding-box edge to the drawn outline along its inward normal."""
    if shape == "decision":
        return depth*abs(fraction-.5)
    if shape == "vessel":
        rx,ry = w/2,min(h/6,10)
    else:
        radius = h/2 if shape == "milestone" else 5
        rx,ry = min(w/2,radius),min(h/2,radius)
    run,rise = (rx,ry) if horizontal else (ry,rx)
    # Inside the straight span the inset is zero. In a corner use the ellipse.
    t = max(0.0, 1 - along*min(fraction,1-fraction)/run)
    return rise*(1-sqrt(1-t*t))


def stub(point, side):
    return tuple(c + 14*d for c, d in zip(point, SIDES[side]))


def clear(a, b, boxes):
    x, y = a
    xx, yy = b
    if x != xx and y != yy:
        return False
    for left, top, w, h in boxes:
        if x == xx and left < x < left+w and min(y, yy) < top+h and max(y, yy) > top:
            return False
        if y == yy and top < y < top+h and min(x, xx) < left+w and max(x, xx) > left:
            return False
    return True


def overlap(a, b, c, d):
    for axis in (0, 1):
        other = 1-axis
        if a[axis] == b[axis] == c[axis] == d[axis]:
            lo = max(min(a[other], b[other]), min(c[other], d[other]))
            hi = min(max(a[other], b[other]), max(c[other], d[other]))
            return max(0, hi-lo)
    return 0


def crossing(a, b, c, d):
    """Locate an orthogonal intersection in the interior of the existing segment c-d."""
    axis = 0 if a[1] == b[1] else 1
    other = 1-axis
    if c[axis] != d[axis] or not min(c[other],d[other]) < a[other] < max(c[other],d[other]):
        return None
    # A grid vertex can split an otherwise straight segment. Count that vertex once.
    if c[axis] == a[axis] or not min(a[axis],b[axis]) <= c[axis] <= max(a[axis],b[axis]):
        return None
    return (c[0],a[1]) if axis == 0 else (a[0],c[1])


def route(start, start_side, end, end_side, boxes, used, via=None):
    first, last = stub(start, start_side), stub(end, end_side)
    if not clear(start, first, boxes) or not clear(last, end, boxes):
        raise ValueError("blocked port: move the adjacent units apart")
    if via is not None:
        path = [first, *map(tuple, via), last]
        if any(not clear(a, b, boxes) for a, b in pairwise(path)):
            raise ValueError("manual via enters equipment or creates a diagonal")
    else:
        # Include lanes around each obstacle and both port stubs on a visibility grid.
        xs, ys = {first[0], last[0]}, {first[1], last[1]}
        for x, y, w, h in boxes:
            xs.update((x-14, x+w+14))
            ys.update((y-14, y+h+14))
        # Supply a second lane around earlier routes, including perimeter loops.
        for a,b in used:
            if a[0] == b[0]:
                xs.update((a[0]-14,a[0]+14))
            else:
                ys.update((a[1]-14,a[1]+14))
        xs, ys = sorted(xs), sorted(ys)
        nodes = {(x, y) for x in xs for y in ys if not any(
            bx < x < bx+bw and by < y < by+bh for bx, by, bw, bh in boxes)}
        ix, iy = {v:i for i,v in enumerate(xs)}, {v:i for i,v in enumerate(ys)}
        padded = [(a-2,b-2,w+4,h+4) for a,b,w,h in boxes]
        initial = (first, "v" if start_side in "NS" else "h")
        # The remaining Manhattan distance underestimates the cost even with
        # bends and crossings. Avoid exploring the whole grid for short links.
        dist, parent, queue = {initial: 0}, {}, [(0, 0, initial)]
        while queue:
            _, cost, state = heappop(queue)
            if cost != dist[state]:
                continue
            (x, y), direction = state
            if (x, y) == last:
                break
            for dx, dy in SIDES.values():
                i, j = ix[x]+dx, iy[y]+dy
                if not (0 <= i < len(xs) and 0 <= j < len(ys)):
                    continue
                dest = (xs[i], ys[j])
                if dest not in nodes or not clear((x,y), dest, boxes):
                    continue
                # Stay off the equipment outline, including unrelated port boundaries.
                if not clear((x,y), dest, padded):
                    continue
                axis = "h" if dx else "v"
                reuse = sum(overlap((x,y), dest, a,b) for a,b in used)
                crossings = sum(crossing((x,y), dest, a,b) is not None for a,b in used)
                # Prefer a clear detour around a workflow column to cutting through a fork.
                score = cost + abs(x-dest[0]) + abs(y-dest[1]) + 24*(axis != direction) + 4*reuse + 240*crossings
                next_state = (dest, axis)
                if score < dist.get(next_state, float("inf")):
                    dist[next_state], parent[next_state] = score, state
                    remaining = abs(last[0]-dest[0]) + abs(last[1]-dest[1])
                    heappush(queue, (score+remaining, score, next_state))
        else:
            raise ValueError("no clear orthogonal route; increase node spacing")
        path = []
        while state != initial:
            path.append(state[0])
            state = parent[state]
        path = [first, *reversed(path)]
    points = []
    for p in [start, *path, end]:
        if points and p == points[-1]:
            continue
        if len(points) >= 2:
            a, b = points[-2:]
            if any(a[i] == b[i] == p[i] for i in (0, 1)):
                if (b[0]-a[0])*(p[0]-b[0]) + (b[1]-a[1])*(p[1]-b[1]) < 0:
                    raise ValueError("path doubles back over a port; change side or via points")
                points.pop()
        points.append(p)
    return points
