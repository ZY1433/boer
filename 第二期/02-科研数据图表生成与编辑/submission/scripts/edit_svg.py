"""Apply preconditioned edits to identified SVG elements and render the edited source."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from xml.dom import Node

from defusedxml.minidom import parse
from PIL import Image

PRESENTATION = {"fill", "stroke", "stroke-width", "font-size", "font-family",
                "font-style", "font-weight", "opacity", "stroke-dasharray"}


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
        if not isinstance(after, str) or not str(op["evidence"]).strip():
            raise ValueError("Supply the replacement and its source or workorder location")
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


def edit(source, patch, out, dpi):
    import cairosvg
    if dpi <= 0:
        raise ValueError("DPI must be positive")
    operations = json.loads(patch.read_text(encoding="utf-8-sig"))
    with parse(str(source)) as doc:
        if doc.documentElement.localName != "svg":
            raise ValueError("Expected SVG document")
        apply_edits(doc, operations)
        svg = doc.toxml(encoding="utf-8")
    (out / "figure.svg").write_bytes(svg)
    cairosvg.svg2pdf(bytestring=svg, write_to=str(out / "figure.pdf"))
    png = out / "figure.png"
    cairosvg.svg2png(bytestring=svg, scale=dpi / 96, write_to=str(png))
    with Image.open(png) as img:
        img.load()
        pixels = img.size
        decoded = img.copy()
    decoded.save(png, dpi=(dpi, dpi))
    shutil.copyfile(patch, out / "edit.json")
    log = dict(source=source.name, source_sha256=checksum(source), edited_sha256=checksum(out / "figure.svg"),
               changes=operations, png_pixels=pixels, dpi=dpi, renderer=f"CairoSVG {cairosvg.__version__}")
    (out / "revision.json").write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("patch", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--dpi", default=300, type=int)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Use a fresh output directory for each revision")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
        staged = Path(tmp) / "edit"
        staged.mkdir()
        edit(args.source, args.patch, staged, args.dpi)
        staged.rename(args.out)


if __name__ == "__main__":
    main()
