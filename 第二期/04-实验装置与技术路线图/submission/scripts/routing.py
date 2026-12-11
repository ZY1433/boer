"""Orthogonal routing between physical anchors on rectangular equipment envelopes."""
from heapq import heappop, heappush
from itertools import pairwise

SIDES = {"W": (-1, 0), "E": (1, 0), "N": (0, -1), "S": (0, 1)}


def anchor(box, side):
    x, y, w, h = box
    dx, dy = SIDES[side]
    return (x + w * (dx + 1) / 2, y + h * (dy + 1) / 2)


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
        xs, ys = sorted(xs), sorted(ys)
        nodes = {(x, y) for x in xs for y in ys if not any(
            bx < x < bx+bw and by < y < by+bh for bx, by, bw, bh in boxes)}
        ix, iy = {v:i for i,v in enumerate(xs)}, {v:i for i,v in enumerate(ys)}
        initial = (first, "v" if start_side in "NS" else "h")
        dist, parent, queue = {initial: 0}, {}, [(0, initial)]
        while queue:
            cost, state = heappop(queue)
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
                if not clear((x,y), dest, [(a-2,b-2,w+4,h+4) for a,b,w,h in boxes]):
                    continue
                axis = "h" if dx else "v"
                reuse = sum(overlap((x,y), dest, a,b) for a,b in used)
                score = cost + abs(x-dest[0]) + abs(y-dest[1]) + 24*(axis != direction) + 4*reuse
                next_state = (dest, axis)
                if score < dist.get(next_state, float("inf")):
                    dist[next_state], parent[next_state] = score, state
                    heappush(queue, (score, next_state))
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
