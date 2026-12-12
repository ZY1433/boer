"""Apply preconditioned edits to identified SVG elements and render the edited source."""
import argparse
import io
import json
import math
from pathlib import Path
import shutil
import tempfile
from xml.dom import Node

from defusedxml.minidom import parse
from defusedxml.ElementTree import fromstring
from PIL import Image, ImageChops
from bundle import digest, seal, verify_bundle
from exports import inspect_pdf

PRESENTATION = {"fill", "stroke", "stroke-width", "font-size", "font-family",
                "font-style", "font-weight", "opacity", "stroke-dasharray"}


def apply_edits(doc, operations):
    if not isinstance(operations, list) or not operations:
        raise ValueError("Provide a nonempty list of edits")
    nodes = {}
    for node in doc.getElementsByTagName("*"):
        if node.hasAttribute("id"):
            key = node.getAttribute("id")
            if key in nodes:
                raise ValueError("Ambiguous SVG id: " + key)
            nodes[key] = node
    for op in operations:
        element = nodes[op["id"]]
        if "child" in op:
            matches = element.getElementsByTagNameNS("http://www.w3.org/2000/svg", op["child"])
            if len(matches) != 1:
                raise ValueError(f"Expected one {op['child']} below {op['id']}")
            element = matches[0]
        field, before, after = op["field"], op["before"], op["after"]
        if not isinstance(after, str) or not isinstance(op["evidence"], str) or not op["evidence"].strip():
            raise ValueError("Supply the replacement and its source or workorder location")
        if field in PRESENTATION and (";" in after or not after.strip()):
            raise ValueError("Supply one local style value")
        if field == "text":
            if element.localName not in ("text", "tspan") or len(element.childNodes) != 1:
                raise ValueError("Target a single text or tspan node")
            leaf = element.firstChild
            if leaf.nodeType != Node.TEXT_NODE or leaf.data != before:
                raise ValueError("Original text does not match")
            leaf.data = after
        elif field in PRESENTATION:
            style = element.getAttribute("style").strip().rstrip(";")
            # SVG presentation attributes lose to inline CSS. Update the effective local declaration.
            props = []
            matched = False
            for entry in style.split(";") if style else []:
                prop, value = (s.strip() for s in entry.split(":", 1))
                if prop == field:
                    if matched or before != value:
                        raise ValueError(f"Original inline {field} does not match")
                    value = after
                    matched = True
                props.append(f"{prop}: {value}")
            if not matched:
                old = element.getAttribute(field) if element.hasAttribute(field) else None
                if old != before:
                    raise ValueError(f"Original local {field} does not match")
                props.append(f"{field}: {after}")
            element.setAttribute("style", "; ".join(props))
        else:
            raise ValueError("Unsupported edit field: " + field)


def check_detached_keys(svg):
    """Verify linked glyphs even if the original SVG was renamed or exported without its ledger."""
    root = fromstring(svg)
    groups = {node.get("id"): node for node in root.iter() if node.get("id")}
    if any(node.get("data-source-sha256") for node in groups.values()):
        from svg_checks import check_visibility
        check_visibility(root)
    series = {}
    for gid, node in groups.items():
        key = node.get("data-key")
        if key and node.get("data-source-sha256"):
            series.setdefault(key, []).append(node)
    for key, nodes in series.items():
        from svg_checks import SVG, check_series
        first = nodes[0]
        kind, name = first.get("data-kind"), first.get("data-series")
        shape = groups[key].find(".//" + SVG + ("path" if kind == "bar" else "use"))
        css = dict(part.strip().split(":", 1) for part in shape.get("style", "").split(";") if ":" in part)
        color = css.get("fill", shape.get("fill", "black")).strip()
        entry = dict(name=name, handle_id=key, color=color, text_id=first.get("data-key-text"),
                     line_id=first.get("data-line"))
        check_series(groups, dict(kind=kind, svg_series=[entry],
                                  marks=[dict(id=m.get("id"), series=name) for m in nodes]))
    return len(series)


def measure_change(before_png, after, regions):
    """Compare both versions with the same renderer, including alpha-only changes."""
    with Image.open(io.BytesIO(before_png)) as before:
        if before.size != after.size:
            raise ValueError("The SVG edit changed the canvas size")
        diff = ImageChops.difference(before.convert("RGBA"), after.convert("RGBA"))
    # getbbox() on an RGBA image can miss RGB-only changes on an opaque background.
    red, green, blue, alpha = diff.split()
    delta = ImageChops.lighter(ImageChops.lighter(red, green), ImageChops.lighter(blue, alpha))
    w, h = after.size
    changed = w*h - delta.histogram()[0]
    bounds = delta.getbbox()
    for left, top, right, bottom in regions or []:
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            raise ValueError("Allowed regions must be nonempty normalized left, top, right, bottom boxes")
        delta.paste(0, (math.floor(w*left), math.floor(h*top), math.ceil(w*right), math.ceil(h*bottom)))
    outside = w*h - delta.histogram()[0] if regions else None
    if outside:
        raise ValueError(f"Edit changed {outside} pixels outside the allowed regions at {delta.getbbox()}. "
                         "Check shared definitions, inheritance and text overflow.")
    if regions and not changed:
        raise ValueError("No visible pixel change in the requested region. Check the target and inherited styles.")
    return dict(changed_pixels=changed, bbox_px=bounds, allowed_regions=regions, outside_pixels=outside)


def edit(source, patch, out, dpi, regions=None):
    import cairosvg
    if dpi <= 0:
        raise ValueError("DPI must be positive")
    changes = json.loads(patch.read_text(encoding="utf-8-sig"))
    if not isinstance(changes, list):
        raise ValueError("Provide a list of edits")
    operations = []
    for op in changes:
        if "ids" not in op:
            operations.append(op)
            continue
        ids = op.pop("ids")
        if "id" in op or not isinstance(ids, list) or not ids or len(set(ids)) != len(ids):
            raise ValueError("Use either id or a list of distinct linked ids")
        operations.extend(dict(op, id=gid) for gid in ids)
    ledger = None
    mapping = source.with_name("mapping.json")
    if source.name == "figure.svg" and mapping.is_file() and source.with_name("checks.json").is_file():
        from chart import verify_svg
        verify_bundle(source.parent, ["figure.svg", "mapping.json"])
        ledger = json.loads(mapping.read_text(encoding="utf-8-sig"))
        verify_svg(source, ledger)
    with parse(str(source)) as doc:
        if doc.documentElement.localName != "svg":
            raise ValueError("Expected SVG document")
        apply_edits(doc, operations)
        svg = doc.toxml(encoding="utf-8")
    if ledger is not None:
        verify_svg(io.BytesIO(svg), ledger)
    verified_keys = check_detached_keys(svg)
    with Image.open(io.BytesIO(cairosvg.svg2png(bytestring=svg, scale=dpi/96))) as img:
        decoded = img.copy()
    pixels = decoded.size
    change = measure_change(cairosvg.svg2png(bytestring=source.read_bytes(), scale=dpi/96), decoded, regions)
    warnings = []
    if not change["changed_pixels"]:
        warnings.append("No visible pixel change. Review the target and inherited styles before claiming an edit.")
    if ledger is not None:
        shutil.copyfile(mapping, out / "mapping.json")
    (out / "figure.svg").write_bytes(svg)
    cairosvg.svg2pdf(bytestring=svg, write_to=str(out / "figure.pdf"))
    pdf = inspect_pdf(out / "figure.pdf", [v*25.4/dpi for v in pixels], tolerance_mm=25.4/dpi+.01)
    if not pdf["rendered"]:
        warnings.append(pdf["reason"])
    png = out / "figure.png"
    decoded.save(png, dpi=(dpi, dpi))
    shutil.copyfile(patch, out / "edit.json")
    log = dict(source=source.name, source_sha256=digest(source), edited_sha256=digest(out / "figure.svg"),
               changes=operations, visual_change=change, png_pixels=pixels, dpi=dpi, renderer=f"CairoSVG {cairosvg.__version__}")
    (out / "revision.json").write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")
    details = dict(kind="svg_edit", mapping_verified=ledger is not None, verified_linked_keys=verified_keys,
                   png_pixels=pixels, dpi=dpi, pdf=pdf, warnings=warnings, visual_change=change,
                   edited_ids=sorted({op["id"] for op in operations}))
    seal(out, details)
    return details


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("patch", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--dpi", default=300, type=int)
    parser.add_argument("--allow-region", type=float, nargs=4, action="append",
                        metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"),
                        help="Require a visible change confined to this normalized box. Repeat to allow a union.")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Use a fresh output directory for each revision")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
        staged = Path(tmp) / "edit"
        staged.mkdir()
        report = edit(args.source, args.patch, staged, args.dpi, args.allow_region)
        staged.rename(args.out)
    print(json.dumps({key: report[key] for key in ("mapping_verified", "verified_linked_keys", "visual_change",
                                                 "warnings")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
