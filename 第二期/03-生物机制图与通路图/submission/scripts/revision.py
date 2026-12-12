"""Compare real renders of an SVG revision on a common pixel grid."""
from math import ceil, floor
from pathlib import Path
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

from evidence import digest
from patch_svg import patch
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


def check_each_change(original, changes, sources, work, export, final):
    """Omit one requested edit at a time to test its effect in the final drawing."""
    checks = []
    for index, change in enumerate(changes):
        check = {"change":index+1, "target":change.get("target_id"), "visible":None}
        checks.append(check)
        remaining = changes[:index] + changes[index+1:]
        try:
            content, _ = patch(original, {"changes":remaining}, sources)
            variant = work/f"omit-{index}.svg"
            variant.write_bytes(content)
            external_assets(variant)
            png = variant.with_suffix(".png")
            render(export["backend"], variant, png, variant.with_suffix(".pdf"), export["requested_dpi"])
            check["visible"] = pixels(png) != final
        except Exception as exc:
            # A later edit may need the ID or value introduced by the omitted one.
            check["reason"] = str(exc)
    return checks


def compare(original, revised_png, export, changes, sources):
    external_assets(original)
    with TemporaryDirectory(dir=revised_png.parent) as work:
        before = Path(work)/"original.png"
        render(export["backend"], original, before, Path(work)/"original.pdf", export["requested_dpi"])
        w, h, channels, old = pixels(before)
        final = pixels(revised_png)
        width, height, depth, new = final
        result = {"original_png_sha256": digest(before), "original_pixels": [w, h]}
        if 1 < len(changes) <= 8:
            result["change_checks"] = check_each_change(original, changes, sources, Path(work), export, final)
        elif len(changes) > 8:
            result["batch_review"] = "more than 8 changes; inspect each requested change in the preview"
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
