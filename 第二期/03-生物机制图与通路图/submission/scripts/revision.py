"""Compare real renders of an SVG revision on a common pixel grid."""
from math import ceil, floor
from pathlib import Path
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

from evidence import digest
from render import external_assets, render


def pixels(path):
    try:
        import fitz
    except ImportError:
        from PIL import Image
        with Image.open(path) as image:
            rgba = image.convert("RGBA")
            return rgba.width, rgba.height, 4, rgba.tobytes()
    pix = fitz.Pixmap(str(path))
    return pix.width, pix.height, pix.n, pix.samples


def node_regions(original, changes, width, height):
    """Only infer local bounds for our untransformed, pixel-sized node renderer."""
    root = ET.parse(original).getroot()
    if root.get("data-generator") != "draw-evidence-pathway":
        return []
    targets = {c.get("target_id") for c in changes}
    if None in targets or any(c["op"] not in {"text", "attribute"} for c in changes):
        return []
    regions = []
    sx, sy = width / float(root.get("width")), height / float(root.get("height"))
    for group in root.findall("./{*}g[@id='entities']/{*}g"):
        ids = {child.get("id") for child in group}
        if targets.isdisjoint(ids):
            continue
        rect = group.find("{*}rect")
        x, y, w, h = (float(rect.get(k)) for k in ("x", "y", "width", "height"))
        regions.append([floor((x-2)*sx), floor((y-2)*sy), ceil((x+w+2)*sx), ceil((y+h+2)*sy)])
        targets.difference_update(ids)
    return [] if targets else regions


def compare(original, revised_png, export, changes):
    external_assets(original)
    with TemporaryDirectory(dir=revised_png.parent) as work:
        before = Path(work)/"original.png"
        render(export["backend"], original, before, Path(work)/"original.pdf", export["requested_dpi"])
        w, h, channels, old = pixels(before)
        width, height, depth, new = pixels(revised_png)
        result = {"original_png_sha256": digest(before), "original_pixels": [w, h]}
    if (w, h, channels) != (width, height, depth):
        return dict(result, comparable=False, reason="preview dimensions or channels changed")
    regions = node_regions(original, changes, w, h)
    left, top, right, bottom = w, h, 0, 0
    changed = outside = 0
    stride = w*channels
    for y in range(h):
        start = y*stride
        if old[start:start+stride] == new[start:start+stride]:
            continue
        for i in range(start, start+stride, channels):
            if old[i:i+channels] == new[i:i+channels]:
                continue
            x = (i-start)//channels
            changed += 1
            left, top = min(left, x), min(top, y)
            right, bottom = max(right, x+1), max(bottom, y+1)
            if regions and not any(l <= x < r and t <= y < b for l,t,r,b in regions):
                outside += 1
    result.update(comparable=True, changed_pixels=changed,
                  changed_bounds_px=[left, top, right, bottom] if changed else None)
    if regions:
        result.update(node_regions_px=regions, outside_node_pixels=outside)
    return result
