"""Render the SVG to a physical-size PDF and derive the PNG from that PDF."""
import argparse
import math
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory

from lxml import etree as ET
from PIL import Image, ImageChops
from audit_svg import reference_issues
from geometry import audit_layout, pdf_text
from sources import digest, write_json


def parts_in_points(length):
    match = re.fullmatch(r"\s*([0-9.]+)\s*(mm|cm|in|pt|pc|px)?\s*", length or "")
    if match:
        return float(match[1]) * {"mm": 72/25.4, "cm": 72/2.54, "in": 72,
                                  "pt": 1, "pc": 12, "px": .75, None: .75}[match[2]]
    return None


def materialize_font_family(root):
    # MuPDF can drop presentation attributes inherited from the root or a
    # group. Expand only plain family declarations on the rendering copy.
    if root.xpath("//*[local-name()='style']"):
        return
    for label in root.xpath("//*[local-name()='text' or local-name()='tspan']"):
        if label.get("font-family"):
            continue
        for el in [label, *label.iterancestors()]:
            if re.search(r"(?:^|;)\s*font(?:-family)?\s*:",el.get("style",""),re.I):
                break
            if el.get("font-family"):
                label.set("font-family",el.get("font-family"))
                break


def convert(src, pdf, backend):
    if backend == "inkscape":
        subprocess.run(["inkscape", str(src), f"--export-filename={pdf}"],
                       check=True, capture_output=True, timeout=80)
    elif backend == "cairosvg":
        import cairosvg
        cairosvg.svg2pdf(url=str(src), write_to=str(pdf))
    else:
        import fitz
        # MuPDF's SVG reader treats a root px as a point. Supply the CSS
        # viewport in points and keep the document's coordinate system.
        tree = ET.parse(str(src), ET.XMLParser(resolve_entities=False, no_network=True))
        root = tree.getroot()
        materialize_font_family(root)
        width, height = (parts_in_points(root.get(dim)) for dim in ("width", "height"))
        if width and height:
            if not root.get("viewBox"):
                root.set("viewBox", f"0 0 {width/.75:g} {height/.75:g}")
            root.set("width", f"{width:.12g}pt")
            root.set("height", f"{height:.12g}pt")
        document = fitz.open(stream=ET.tostring(tree), filetype="svg")
        with document as svg:
            pdf.write_bytes(svg.convert_to_pdf())


def rendered_type(page, minimum):
    spans = [s for s in page.get_texttrace() if s["type"]!=3 and s.get("opacity",1)>0
             and any(not chr(c[0]).isspace() for c in s["chars"])]
    if not spans:
        return dict(status="review",minimum_pt=minimum,reason="No measurable live PDF text")
    smallest = min(spans,key=lambda s:s["size"])
    actual = smallest["size"]
    status = "below_floor" if minimum and actual < minimum-.01 else "checked"
    return dict(status=status,minimum_pt=minimum,smallest_pt=round(actual,3),
                rendered_faces=sorted({s["font"] for s in spans}),
                example="".join(chr(c[0]) for c in smallest["chars"])[:60],
                bbox_pt=[round(x,2) for x in smallest["bbox"]])


def inspect_pdf(pdf, png, dpi, minimum=None):
    try:
        import fitz
    except ImportError:
        # Harbor also exposes Poppler for PDF inspection and rendering.
        info = subprocess.check_output(["pdfinfo", str(pdf)], text=True, timeout=30)
        size = re.search(r"Page size:\s+([\d.]+) x ([\d.]+) pts", info)
        if not size or not re.search(r"Pages:\s+1\s", info):
            raise ValueError("expected a single sized PDF page")
        subprocess.run(["pdftoppm", "-r", str(dpi), "-singlefile", "-png",
                        str(pdf), str(png.with_suffix(""))], check=True, timeout=90)
        fonts = subprocess.check_output(["pdffonts", str(pdf)], text=True, timeout=30)
        records = []
        for line in fonts.splitlines()[2:]:
            cols = line.split()
            if len(cols) >= 7:
                records.append({"name": cols[0], "embedded": cols[-5] == "yes"})
        return [float(x) for x in size.groups()], records, dict(
            status="review",minimum_pt=minimum,reason="Verify type size visually or use PyMuPDF")
    with fitz.open(pdf) as doc:
        if len(doc) != 1:
            raise ValueError("expected one PDF page")
        page = doc[0]
        page.get_pixmap(dpi=dpi, alpha=False).save(png)
        fonts = []
        for xref, ext, typ, name, *_ in page.get_fonts():
            fonts.append({"name": name, "type": typ, "embedded": ext != "n/a" and bool(doc.extract_font(xref)[3])})
        return [page.rect.width, page.rect.height], fonts, rendered_type(page,minimum)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("svg", type=Path)
    parser.add_argument("out", type=Path, help="new exports directory")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--require-font", help="require this PDF face, e.g. Helvetica")
    parser.add_argument("--require-embedded-fonts", action="store_true")
    parser.add_argument("--min-font-pt",type=float)
    parser.add_argument("--backend", choices=("auto", "inkscape", "cairosvg", "pymupdf"), default="auto")
    args = parser.parse_args()
    if args.dpi <= 0:
        parser.error("dpi must be positive")
    if args.min_font_pt is not None and not (0 < args.min_font_pt < math.inf):
        parser.error("minimum font size must be positive and finite")
    src = args.svg.resolve()
    svg = ET.parse(str(src), ET.XMLParser(resolve_entities=False, no_network=True)).getroot()
    expected = [parts_in_points(svg.get(dim)) for dim in ("width", "height")]
    args.out.mkdir(parents=True, exist_ok=False)
    log = {"svg_sha256": digest(src), "dpi": args.dpi, "attempts": [], "status": "failed"}
    issues = reference_issues(svg)
    if issues:
        log["svg_issues"] = issues
        write_json(args.out/"export-check.json", log)
        sys.exit(f"Invalid editable SVG: {issues[0]}")
    backends = ["inkscape", "cairosvg", "pymupdf"] if args.backend == "auto" else [args.backend]
    for backend in backends:
        try:
            with TemporaryDirectory(dir=args.out) as work:
                pdf, png = Path(work)/"figure.pdf", Path(work)/"figure.png"
                convert(src, pdf, backend)
                size, fonts, type_check = inspect_pdf(pdf, png, args.dpi,args.min_font_pt)
                log["type_check"] = type_check
                if type_check["status"]=="below_floor":
                    raise ValueError(f"PDF font {type_check['smallest_pt']} pt below {args.min_font_pt} pt "
                                     f"at {type_check['example']!r}")
                if svg.get("data-check-live-text") == "true":
                    def compact(value):
                        return "".join(unicodedata.normalize("NFKC", value).split())
                    _, spans = pdf_text(pdf)
                    printed = compact("".join(value for value, _ in spans))
                    labels = (compact("".join(el.itertext())) for el in svg.iter("{http://www.w3.org/2000/svg}text"))
                    missing = [label for label in labels if label and label not in printed]
                    if missing:
                        raise ValueError(f"PDF text missing or substituted: {missing[:4]}")
                faces = {re.sub(r"^[A-Z]{6}\+", "", f["name"]).casefold() for f in fonts}
                if args.require_font and args.require_font.casefold() not in faces:
                    raise ValueError(f"required face {args.require_font!r}; rendered faces: {sorted(faces)}")
                if args.require_embedded_fonts and (not fonts or not all(f["embedded"] for f in fonts)):
                    raise ValueError("PDF contains missing or unembedded fonts")
                for got, wanted in zip(size, expected):
                    if wanted is not None and abs(got-wanted) > max(.6, wanted*.002):
                        raise ValueError(f"PDF dimension {got:.2f} pt; expected {wanted:.2f} pt")
                with Image.open(png) as im:
                    im.load()
                    pixels = im.size
                    rgb = im.convert("RGB")
                    if ImageChops.difference(rgb, Image.new("RGB", pixels, rgb.getpixel((0, 0)))).getbbox() is None:
                        raise ValueError("uniform raster")
                    if any(abs(px-pt*args.dpi/72) > 2 for px, pt in zip(pixels, size)):
                        raise ValueError("raster size differs from PDF scale")
                    rgb.save(png.with_name("print.png"), dpi=(args.dpi, args.dpi))
                requested_fonts = sorted({node.get("font-family") for node in svg.iter()
                                          if node.get("font-family")})
                layout = audit_layout(svg, pdf, size)
                # Create final files in the delivery directory so its access rules apply.
                shutil.copyfile(pdf, args.out/"figure.pdf")
                shutil.copyfile(png.with_name("print.png"), args.out/"figure.png")
                status = "needs_layout_fix" if layout["issues"] else "rendered"
                log.update(status=status, layout=layout, backend=backend, page_pt=size, fonts=fonts, png_px=pixels,
                           png_mode="RGB", expected_svg_page_pt=expected, svg_font_requests=requested_fonts,
                           pdf_sha256=digest(args.out/"figure.pdf"), png_sha256=digest(args.out/"figure.png"))
                break
        except Exception as exc:
            log["attempts"].append({"backend": backend, "error": str(exc)})
    write_json(args.out/"export-check.json", log)
    if log["status"] == "needs_layout_fix":
        sys.exit(f"Layout issues in rendered preview; see {args.out/'export-check.json'}")
    if log["status"] != "rendered":
        detail = log["attempts"][-1]["error"][:240] if log["attempts"] else "no renderer"
        sys.exit(f"No usable export. {detail}. See {args.out/'export-check.json'}")


if __name__ == "__main__":
    main()
