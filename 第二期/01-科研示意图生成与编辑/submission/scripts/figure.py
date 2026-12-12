"""Build evidence-linked SVGs, or patch selected elements of an existing SVG."""
import argparse
import base64
import math
import mimetypes
import re
import sys
from copy import deepcopy
from pathlib import Path

from lxml import etree as ET
from quantities import audit_label
from label_layout import fit_label
from topology import arrange
from panels import compose
from relations import check_row, check_terms, conditioned_edges
from meaning import check_name, check_role_pairs, signed_evidence
from edit_guard import verify_edit
from svg_print import size_page
from visible import distinct_colors
from connections import cap_points, crosses, relative_frames, reconnect, verify
from sources import digest, input_path, read_json, resolve_sources, resolve_value, source_ids, write_json

SVG = "http://www.w3.org/2000/svg"
INK = "http://www.inkscape.org/namespaces/inkscape"
TEXT = "#203447"
LINE = "#365268"
KINDS = {"flow", "activate", "inhibit", "associate", "sequence"}


def tag(parent, name, **attrs):
    return ET.SubElement(parent, f"{{{SVG}}}{name}", {k.replace("_", "-"): str(v) for k, v in attrs.items()})


def layer(svg, name):
    node = tag(svg, "g", id="layer-" + name)
    node.set(f"{{{INK}}}groupmode", "layer")
    node.set(f"{{{INK}}}label", name)
    node.set("data-native-layer", name)
    return node


def label(parent, x, y, value, size, anchor="start"):
    text = tag(parent, "text", x=x, y=y, fill=TEXT, font_size=size, text_anchor=anchor)
    # Some SVG-to-PDF renderers ignore font-family inherited from the root.
    text.set("font-family", parent.getroottree().getroot().get("font-family"))
    text.text = value
    return text


def terminal(parent, points, kind):
    if kind not in KINDS:
        raise ValueError(f"unsupported edge kind {kind}")
    cap = cap_points(points, kind)
    coords = " ".join(f"{x:.3f},{y:.3f}" for x, y in points)
    tag(parent, "polyline", points=coords, fill="none", stroke=LINE, stroke_width=2.2)
    if kind == "associate":
        return
    if kind == "inhibit":
        (ax,ay),(bx,by) = cap
        tag(parent, "line", x1=ax, y1=ay, x2=bx, y2=by, stroke=LINE, stroke_width=3)
    else:
        tag(parent, "polygon", points=" ".join(f"{x},{y}" for x,y in cap), fill=LINE)


def port(box, toward):
    x, y, w, h = box
    cx, cy = x + w/2, y + h/2
    dx, dy = toward[0] - cx, toward[1] - cy
    scale = max(abs(dx)/(w/2), abs(dy)/(h/2))
    if not scale:
        raise ValueError("coincident edge anchors; provide explicit via points")
    return cx + dx/scale, cy + dy/scale


def center(box):
    x, y, w, h = box
    return (x+w/2, y+h/2)


def detour(item, boxes, width, height, start, end):
    """Keep fixed boxes in place and find a clear two-bend route if the direct segment is blocked."""
    frames = {k:(x,y,x+w,y+h) for k,(x,y,w,h) in boxes.items()}
    a,b = item["from"],item["to"]
    if not any(crosses(start,end,box,.01) for key,box in frames.items() if key not in (a,b)):
        return None
    possible = []
    for axis,extent in ((1,height),(0,width)):
        tracks = {v for box in frames.values() for v in (box[axis]-18,box[axis+2]+18)}
        for coordinate in sorted(tracks):
            if not 6<=coordinate<=extent-6:
                continue
            turns = []
            for key in (a,b):
                p = list(center(boxes[key]))
                p[axis] = coordinate
                turns.append(p)
            if any(frames[key][axis]-12 < coordinate < frames[key][axis+2]+12 for key in (a,b)):
                continue
            if math.dist(*turns)<12:
                continue
            path = [port(boxes[a],turns[0]),*turns,port(boxes[b],turns[1])]
            segments = list(zip(path,path[1:]))
            if any(crosses(p,q,box,.01) for p,q in segments for box in frames.values()):
                continue
            possible.append((sum(math.dist(p,q) for p,q in segments),path))
    if not possible:
        raise ValueError(f"{item['id']}: no clear two-bend path; supply via points")
    return min(possible,key=lambda option:option[0])[1]


def checked_value(value, item, sources):
    if isinstance(value, dict) and value["source"] not in item["refs"]:
        raise ValueError("bound data must be listed in refs")
    return resolve_value(value, sources)


def build(spec, sources, checks):
    spec = arrange(dict(spec, edges=conditioned_edges(spec.get("edges", []), sources)), sources)
    width, height = spec["canvas"]
    mm = spec["width_mm"]
    if not all(math.isfinite(n) and n > 0 for n in (width, height, mm)):
        raise ValueError("positive finite canvas and print width required")
    svg = ET.Element(f"{{{SVG}}}svg", nsmap={None: SVG, "inkscape": INK},
                     width=f"{mm}mm", height=f"{mm*height/width:g}mm", viewBox=f"0 0 {width} {height}")
    svg.set("font-family", spec.get("font", "sans-serif"))
    tag(svg, "title").text = spec["title"]
    tag(svg, "rect", width=width, height=height, fill="white")
    groups, edges, nodes, legend = [layer(svg, k) for k in ("groups", "relations", "entities", "legend")]
    index = {}
    reserved = {e.get("id") for e in svg.iter() if e.get("id")}

    def element(parent, item):
        key = item["id"]
        if key in reserved or not re.fullmatch(r"[A-Za-z_][\w.-]*", key):
            raise ValueError(f"duplicate or invalid SVG id: {key}")
        reserved.add(key)
        refs = source_ids(item, sources)
        index[key] = dict(item)
        return tag(parent, "g", id=key, data_sources=" ".join(refs))

    boxes = {}
    frames = {}
    used = {}
    if spec.get("layout") == "topology":
        for i, row in enumerate(spec["heading_lines"]):
            label(groups, min(n["box"][0] for n in spec["nodes"]), 28+i*26, row, 21).set("font-weight", "bold")
        if spec["caption_lines"]:
            caption = spec["caption"]
            g = element(legend, dict(caption, id="figure-caption"))
            audit_label("figure-caption", caption["text"], caption["refs"], sources, checks)
            for i, row in enumerate(spec["caption_lines"]):
                label(g, 24, spec["caption_y"]+i*21, row, 15)
    for item in [*spec.get("groups", []), *spec["nodes"]]:
        x, y, w, h = item["box"]
        if not (0 <= x < x+w <= width and 0 <= y < y+h <= height):
            raise ValueError(f"{item['id']}: box outside canvas")
    for item in spec.get("groups", []):
        x, y, w, h = frames[item["id"]] = item["box"]
        g = element(groups, item)
        audit_label(item["id"], item["label"], item["refs"], sources, checks)
        tag(g, "rect", x=x, y=y, width=w, height=h, rx=7, fill="#f5f8fa", stroke="#9baeb8")
        label(g, x+10, y+22, item["label"], 16)
    for item in spec["nodes"]:
        box = boxes[item["id"]] = item["box"]
        x, y, w, h = box
        if "group" in item:
            a, b, c, d = frames[item["group"]]
            if not (a <= x and b <= y and x+w <= a+c and y+h <= b+d):
                raise ValueError(f"{item['id']}: outside declared group")
        g = element(nodes, item)
        fill = "#edf3f6"
        if "category" in item:
            cat = checked_value(item["category"], item, sources)
            audit_label(item["id"], cat, item["refs"], sources, checks)
            fill = spec["palette"][cat]
            used.setdefault(cat, set()).update(item["refs"])
            index[item["id"]]["resolved_category"] = cat
        tag(g, "rect", x=x, y=y, width=w, height=h, rx=5, fill=fill, stroke=LINE, stroke_width=1.5)
        lines = [checked_value(v, item, sources) for v in item["lines"]]
        check_name(item, lines, sources)
        for line in lines:
            audit_label(item["id"], line, item["refs"], sources, checks)
        min_size = spec.get("min_font_pt", 6.5) * width * 25.4 / (mm*72)
        rows, size = fit_label(item, lines, svg.get("font-family"), min_size)
        index[item["id"]]["resolved_lines"] = lines
        if len(rows) != len(lines) or size != item.get("size", 17):
            index[item["id"]]["typesetting"] = {"lines": [row[2] for row in rows], "size": size}
        for i, (logical, part, line) in enumerate(rows):
            text = label(g, x+w/2, y+h/2+(i-(len(rows)-1)/2)*size*1.25+size*0.32, line, size, "middle")
            text_id = f"{item['id']}.text.{logical}"
            text.set("id", text_id if part == 1 else f"{text_id}.part.{part}")
            if text.get("id") in reserved:
                raise ValueError(f"duplicate text id: {text.get('id')}")
            reserved.add(text.get("id"))
    for item in spec.get("edges", []):
        a, b = boxes[item["from"]], boxes[item["to"]]
        route = None
        via = item.get("via", [])
        label_pos = item.get("label_xy")
        if spec.get("layout") != "topology" and item.get("condition") and not via:
            siblings = [e for e in spec["edges"] if (e["from"],e["to"])==(item["from"],item["to"])]
            if len(siblings)>1:
                ax,ay = center(a)
                bx,by = center(b)
                length = math.hypot(bx-ax,by-ay)
                if not length:
                    raise ValueError("coincident conditional endpoints need explicit via points")
                offset = (siblings.index(item)-(len(siblings)-1)/2)*42
                mid = [(ax+bx)/2-(by-ay)*offset/length, (ay+by)/2+(bx-ax)*offset/length]
                via = [mid]
                if label_pos is None:
                    label_pos = [mid[0],mid[1]+(18 if mid[1]>(ay+by)/2 else -8)]
        if spec.get("layout") == "topology":
            start, end = item["ports"]
        else:
            start, end = port(a, via[0] if via else center(b)), port(b, via[-1] if via else center(a))
            if not via and "via" not in item:
                route = detour(item,boxes,width,height,start,end)
                if route:
                    start,*via,end = route
                    if label_pos is None:
                        x,y = ((p+q)/2 for p,q in zip(*via))
                        label_pos = [x,y-8] if via[0][1]==via[1][1] else [x+12+len(item.get("label",""))*4.5,y]
        points = [start, *via, end]
        g = element(edges, item)
        if route:
            index[item["id"]]["auto_detour"] = True
        if via:
            index[item["id"]]["via"] = via
        if "evidence_terms" in item:
            index[item["id"]]["term_check"] = check_terms(item, sources, index)
        if "evidence_row" in item:
            index[item["id"]]["relation_check"] = check_row(item,sources)
        sign = signed_evidence(item, index, sources)
        if sign:
            index[item["id"]]["effect_check"] = sign
        g.set("data-from", item["from"])
        g.set("data-to", item["to"])
        g.set("data-kind", item["kind"])
        terminal(g, points, item["kind"])
        if item.get("certainty") == "inferred":
            if not item.get("label"):
                raise ValueError(f"{item['id']}: label the inferred relation with its uncertainty")
            g.find(f"{{{SVG}}}polyline").set("stroke-dasharray", "6 4")
        display = item.get("display_label", item.get("label"))
        if display:
            audit_label(item["id"], display, item["refs"], sources, checks)
            pos = label_pos
            if pos is None:
                pos = [(start[0]+end[0])/2, (start[1]+end[1])/2-9]
            label(g, *pos, display, 15, "middle")
    check_role_pairs(spec.get("edges", []), sources)
    if used:
        distinct_colors(spec["palette"], used)
        x, y = spec["legend_xy"]
        for cat, refs in used.items():
            g = tag(legend, "g", data_sources=" ".join(sorted(refs)))
            tag(g, "rect", x=x, y=y-12, width=16, height=14, fill=spec["palette"][cat], stroke=LINE)
            label(g, x+24, y, cat, 15)
            y += 22
        if y-22 > height:
            raise ValueError("legend exceeds canvas")
    return ET.ElementTree(svg), index


def edit(spec, sources, root, checks, case):
    original = input_path(root, spec["original"])
    xml = ET.parse(str(original), ET.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=False))
    if xml.getroot().tag != f"{{{SVG}}}svg":
        raise ValueError("expected an SVG source")
    original_frames = relative_frames(xml)
    before_tree = deepcopy(xml)
    text_order = {n:i for i,n in enumerate(xml.iter(f"{{{SVG}}}text",f"{{{SVG}}}tspan"))}
    changes = []
    for op in spec["changes"]:
        refs = source_ids(op, sources)
        target = op.get("id") or op["xpath"]
        if "id" in op:
            matches = xml.xpath("//*[@id=$id]", id=target)
        else:
            matches = xml.xpath(target, namespaces={"s": SVG})
        if len(matches) != 1 or not isinstance(matches[0], ET._Element):
            raise ValueError(f"expected one SVG element: {target}")
        node = matches[0]
        field = op["field"]
        value = checked_value(op["after"], op, sources)
        before = node.text if field == "#text" else node.get(field)
        if before != op["before"]:
            raise ValueError(f"{target} {field}: expected {op['before']!r}, found {before!r}")
        if field == "#text":
            if len(node):
                raise ValueError("target the leaf tspan to preserve nested text")
            audit_label(target, value, refs, sources, checks)
            node.text = value
        else:
            node.set(field, value)
        changes.append(dict(target=target, field=field, before=before, after=value, refs=refs))
        if field=="#text" and node in text_order:
            changes[-1]["text_index"] = text_order[node]
    page_changes = {}
    if "width_mm" in spec:
        page = xml.getroot()
        size_page(page,spec["width_mm"])
        for name in ("width","height","viewBox"):
            old = before_tree.getroot().get(name)
            if page.get(name)!=old:
                page_changes[name] = {"before":old,"after":page.get(name)}
    reconnected = reconnect(xml, original_frames)
    verify(xml)
    task = case.get("task", "")
    if not isinstance(task,str):
        task = ""
    if (root/"task.md").is_file():
        task += "\n"+input_path(root,"task.md").read_text(encoding="utf-8-sig")
    if not task.strip():
        task = "\n".join(sources[ref].get("excerpt","") for op in spec["changes"] for ref in op["refs"])
    contract = case.get("edit_contract", spec.get("edit_contract", {}))
    acceptance = verify_edit(before_tree,xml,contract,task,reconnected,page_changes)
    assets = []
    for node in xml.iter(f"{{{SVG}}}image"):
        key = "href" if "href" in node.attrib else "{http://www.w3.org/1999/xlink}href"
        href = node.get(key, "")
        if href and not href.startswith(("data:", "#")):
            asset = input_path(root, original.parent / href)
            mime = mimetypes.guess_type(asset)[0]
            if not mime or not mime.startswith("image/") or mime == "image/svg+xml":
                raise ValueError(f"resolve nested or unsupported image dependency: {href}")
            node.set(key, f"data:{mime};base64," + base64.b64encode(asset.read_bytes()).decode("ascii"))
            assets.append({"href": href, "sha256": digest(asset), "action": "embedded original bytes"})
    return xml, {"original": spec["original"], "original_sha256": digest(original),
                 "changes": changes, "reconnected_edges": reconnected, "packaged_images": assets,
                 "edit_verification": acceptance, "print_viewport":page_changes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("build", "edit"))
    parser.add_argument("--case",type=Path,help="independent work order for an edit")
    parser.add_argument("spec", type=Path)
    parser.add_argument("sources", type=Path)
    parser.add_argument("out", type=Path, help="new version directory")
    args = parser.parse_args()
    spec = read_json(args.spec)
    evidence = resolve_sources(spec, args.sources)
    checks = []
    if args.mode == "edit":
        if "panels" in spec:
            raise ValueError("edit existing panel objects by ID or XPath")
        case = read_json(args.case) if args.case else {}
        if case and case["case_id"] != spec["case_id"]:
            raise ValueError("edit case_id differs from work order")
        xml, record = edit(spec, evidence, args.sources, checks, case)
    elif "panels" in spec:
        xml, record = compose(spec, evidence, checks, args.sources, build)
    else:
        xml, record = build(spec, evidence, checks)
    args.out.mkdir(parents=True, exist_ok=False)
    path = args.out / "figure.svg"
    xml.write(str(path), encoding="utf-8", xml_declaration=True)
    write_json(args.out / "recipe.json", spec)
    write_json(args.out / "provenance.json", {
        "case_id": spec["case_id"], "mode": args.mode, "sources": evidence, "record": record,
        "svg_sha256": digest(path), "quantity_checks": checks, "uncertainty": spec.get("uncertainty", []),
    })


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, TypeError, OSError, ET.XMLSyntaxError) as exc:
        sys.exit(f"figure: {exc}")
