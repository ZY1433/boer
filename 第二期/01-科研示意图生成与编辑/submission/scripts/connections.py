"""Read back native SVG connections in their actual transformed coordinate systems."""
import math
import re

SVG = "{http://www.w3.org/2000/svg}"
IDENTITY = (1, 0, 0, 1, 0, 0)


def mul(m, n):
    a,b,c,d,e,f = m
    g,h,i,j,k,l = n
    return a*g+c*h, b*g+d*h, a*i+c*j, b*i+d*j, a*k+c*l+e, b*k+d*l+f


def apply(m, point):
    a,b,c,d,e,f = m
    x,y = point
    return a*x+c*y+e, b*x+d*y+f


def inverse(m):
    a,b,c,d,e,f = m
    det = a*d-b*c
    if abs(det) < 1e-12:
        raise ValueError("collapsed SVG transform")
    return d/det,-b/det,-c/det,a/det,(c*f-d*e)/det,(b*e-a*f)/det


def numbers(value):
    values = [float(s) for s in re.split(r"[\s,]+", value.strip()) if s]
    if not all(map(math.isfinite, values)):
        raise ValueError("non-finite SVG coordinates")
    return values


def transform(node):
    matrix = IDENTITY
    for el in [*reversed(list(node.iterancestors())), node]:
        if "transform:" in el.get("style","").replace(" ","") or el.tag == SVG+"svg" and el.getparent() is not None:
            raise ValueError("native connection needs an explicit SVG affine transform")
        value = el.get("transform", "").strip()
        while value:
            match = re.match(r"([A-Za-z]+)\s*\(([^()]*)\)", value)
            if not match:
                raise ValueError("invalid SVG transform")
            name, args = match[1], numbers(match[2])
            if name == "matrix" and len(args) == 6:
                m = args
            elif name == "translate" and len(args) in (1,2):
                m = (1,0,0,1,args[0],args[1] if len(args)==2 else 0)
            elif name == "scale" and len(args) in (1,2):
                m = (args[0],0,0,args[-1],0,0)
            elif name == "rotate" and len(args) in (1,3):
                angle = math.radians(args[0])
                c,s = math.cos(angle), math.sin(angle)
                x,y = args[1:] if len(args)==3 else (0,0)
                m = (c,s,-s,c,x-x*c+y*s,y-x*s-y*c)
            elif name in ("skewX","skewY") and len(args)==1:
                shear = math.tan(math.radians(args[0]))
                m = (1,0,shear,1,0,0) if name=="skewX" else (1,shear,0,1,0,0)
            else:
                raise ValueError(f"invalid native connection transform: {name}")
            matrix = mul(matrix,m)
            value = value[match.end():].lstrip(" ,\t\r\n")
    return matrix


def points(el):
    coords = numbers(el.get("points",""))
    if len(coords)<4 or len(coords)%2:
        raise ValueError("incomplete connection geometry")
    return list(zip(coords[::2],coords[1::2]))


def format_points(coords):
    return " ".join(f"{x:.8g},{y:.8g}" for x,y in coords)


def cap_points(path, kind):
    (ax,ay),(bx,by) = path[-2:]
    length = math.hypot(bx-ax,by-ay)
    if length < .01:
        raise ValueError("collapsed terminal segment")
    ux,uy = (bx-ax)/length,(by-ay)/length
    if kind == "associate":
        return []
    if kind == "inhibit":
        return [(bx-7*uy,by+7*ux),(bx+7*uy,by-7*ux)]
    if kind not in {"activate","flow","sequence"}:
        raise ValueError(f"unknown native relation type: {kind}")
    return [(bx,by), (bx-10*ux-5*uy,by-10*uy+5*ux), (bx-10*ux+5*uy,by-10*uy-5*ux)]


def native_edges(root):
    return root.xpath("//*[@data-native-layer='relations']/*[local-name()='g'] | //*[@id='layer-relations']/*[@data-from or @data-to or @data-kind]")


def node_frames(root):
    frames = {}
    for edge in native_edges(root):
        for key in (edge.get("data-from"),edge.get("data-to")):
            if key in frames:
                continue
            box = root.xpath("//*[@id=$key]/*[local-name()='rect']",key=key or "")
            if len(box)!=1:
                raise ValueError(f"{edge.get('id')}: missing or ambiguous node {key}")
            rect = box[0]
            x,y,w,h = (float(rect.get(k,"0")) for k in ("x","y","width","height"))
            if w <= 0 or h <= 0:
                raise ValueError(f"invalid node box: {key}")
            frames[key] = mul(transform(rect),(w,0,0,h,x,y))
    return frames


def marker(edge, kind):
    caps = [el for el in edge if el.tag in {SVG+"line",SVG+"polygon"}]
    if kind == "associate" and not caps:
        return None
    expected = SVG+("line" if kind=="inhibit" else "polygon")
    if kind=="associate" or len(caps)!=1 or caps[0].tag!=expected:
        raise ValueError(f"{edge.get('id')}: wrong terminal for {kind}")
    return caps[0]


def verify(root, expected=None):
    edges = native_edges(root)
    identities = {e.get("id"):(e.get("data-from"),e.get("data-to"),e.get("data-kind")) for e in edges}
    if len(identities)!=len(edges) or expected is not None and identities!=expected:
        raise ValueError("rendered relation IDs, endpoints or types differ from recipe")
    frames = node_frames(root)
    for edge in edges:
        key,kind = edge.get("id"),edge.get("data-kind")
        line = edge.find(SVG+"polyline")
        if line is None:
            raise ValueError(f"{key}: missing editable route")
        path = points(line)
        matrix = transform(line)
        for field,pt in (("data-from",path[0]),("data-to",path[-1])):
            frame = frames[edge.get(field)]
            x,y = apply(mul(inverse(frame),matrix), pt)
            if not (-.0002<=x<=1.0002 and -.0002<=y<=1.0002 and min(abs(x),abs(y),abs(x-1),abs(y-1))<.0002):
                raise ValueError(f"{key}: detached or reversed {field} endpoint")
        cap = marker(edge,kind)
        if cap is not None:
            coords = (points(cap) if kind!="inhibit" else
                      [(float(cap.get("x"+i)),float(cap.get("y"+i))) for i in ("1","2")])
            actual = [apply(mul(inverse(matrix),transform(cap)),p) for p in coords]
            wanted = cap_points(path,kind)
            if len(wanted)!=len(actual) or any(math.dist(a,b)>.1 for a,b in zip(wanted,actual)):
                raise ValueError(f"{key}: terminal shape or orientation differs from route")
    return len(edges)


def relative_frames(root):
    frames = node_frames(root)
    result = {}
    for edge in native_edges(root):
        route = edge.find(SVG+"polyline")
        if route is None:
            raise ValueError(f"{edge.get('id')}: missing editable route")
        inv = inverse(transform(route))
        result[edge.get("id")] = [mul(inv,frames[edge.get(field)]) for field in ("data-from","data-to")]
    return result


def reconnect(root, before):
    """Transfer affected ports through the old and new node frames after a native edit."""
    after = relative_frames(root)
    changed = []
    for edge in native_edges(root):
        key = edge.get("id")
        if key not in before or before[key] == after[key]:
            continue
        line = edge.find(SVG+"polyline")
        path = points(line)
        frame = transform(line)
        for i,old,new in zip((0,-1),before[key],after[key]):
            if old != new:
                path[i] = apply(mul(new,inverse(old)),path[i])
        line.set("points",format_points(path))
        kind = edge.get("data-kind")
        cap = marker(edge,kind)
        if cap is not None:
            coords = [apply(mul(inverse(transform(cap)),frame),p) for p in cap_points(path,kind)]
            if kind == "inhibit":
                for i,(x,y) in enumerate(coords,1):
                    cap.set(f"x{i}",str(x))
                    cap.set(f"y{i}",str(y))
            else:
                cap.set("points",format_points(coords))
        changed.append(edge.get("id"))
    return changed
