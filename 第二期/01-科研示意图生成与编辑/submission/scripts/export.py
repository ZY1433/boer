"""Render the SVG to a physical-size PDF and derive the PNG from that PDF."""
import argparse
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from lxml import etree as ET
from PIL import Image, ImageChops
from geometry import audit_layout
from connections import verify
from panels import expected_edges, verify_panels
from sources import digest, read_json, resolve_sources, write_json
from visible import verify_content
from svg_print import parts_in_points, print_view, render_source


def font_declarations(svg):
    declared = set()
    for node in svg.iter():
        if not isinstance(node.tag,str):
            continue
        value = node.get("font-family")
        if value:
            declared.add(value)
        style = node.get("style", "")
        for value in re.findall(r"(?:^|;)\s*font-family\s*:\s*([^;]+)", style, re.I):
            declared.add(value.strip())
    return sorted(declared)


def font_key(name):
    return re.sub(r"[\s_-]+", "", re.sub(r"^[A-Z]{6}\+", "", name)).casefold()


def convert(src, pdf, backend):
    if backend == "inkscape":
        subprocess.run(["inkscape", str(src), f"--export-filename={pdf}"],
                       check=True, capture_output=True, timeout=80)
    elif backend == "cairosvg":
        import cairosvg
        cairosvg.svg2pdf(url=str(src), write_to=str(pdf))
    else:
        import fitz
        with fitz.open(str(src)) as svg:
            pdf.write_bytes(svg.convert_to_pdf())


def inspect_pdf(pdf, png, dpi):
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
        return [float(x) for x in size.groups()], records
    with fitz.open(pdf) as doc:
        if len(doc) != 1:
            raise ValueError("expected one PDF page")
        page = doc[0]
        page.get_pixmap(dpi=dpi, alpha=False).save(png)
        fonts = []
        for xref, ext, typ, name, *_ in page.get_fonts():
            fonts.append({"name": name, "type": typ, "embedded": ext != "n/a" and bool(doc.extract_font(xref)[3])})
        return [page.rect.width, page.rect.height], fonts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("svg", type=Path)
    parser.add_argument("out", type=Path, help="new exports directory")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--min-font-pt", type=float, help="minimum physical text size in the PDF")
    parser.add_argument("--language",help="select a systemLanguage branch in the print copy")
    parser.add_argument("--edit-ledger",type=Path,help="check revised visible text against provenance.json")
    parser.add_argument("--recipe", type=Path, help="compare native edge IDs and direction to a build recipe")
    parser.add_argument("--sources", type=Path, help="original materials for verifying chart panels")
    parser.add_argument("--require-font", help="require this PDF face, e.g. Helvetica")
    parser.add_argument("--require-embedded-fonts", action="store_true")
    parser.add_argument("--backend", choices=("auto", "inkscape", "cairosvg", "pymupdf"), default="auto")
    args = parser.parse_args()
    if args.min_font_pt is not None and (not math.isfinite(args.min_font_pt) or args.min_font_pt<=0):
        parser.error("min-font-pt must be positive")
    if args.dpi <= 0:
        parser.error("dpi must be positive")
    src = args.svg.resolve()
    svg = ET.parse(str(src), ET.XMLParser(resolve_entities=False, no_network=True)).getroot()
    expected = [parts_in_points(svg.get(dim)) for dim in ("width", "height")]
    args.out.mkdir(parents=True, exist_ok=False)
    log = {"svg_sha256": digest(src), "dpi": args.dpi, "attempts": [], "status": "failed"}
    try:
        minimum = args.min_font_pt
        edits = []
        if args.edit_ledger:
            ledger = read_json(args.edit_ledger)
            if ledger.get("mode")!="edit" or ledger["svg_sha256"] != log["svg_sha256"]:
                raise ValueError("edit ledger does not match this SVG")
            edits = ledger["record"]["changes"]
        view, switches, targets = print_view(svg,args.language,edits)
        if switches:
            log["print_language"] = {"requested":args.language,"switches":switches}
        expected_connections = None
        if args.recipe:
            plan = read_json(args.recipe)
            expected_connections = expected_edges(plan)
            if "panels" in plan:
                log["panels_checked"] = verify_panels(svg, plan, args.sources or args.recipe.parent)
            if "nodes" in plan or "panels" in plan:
                minimum = max(plan.get("min_font_pt", 6.5), minimum or 0)
                evidence = resolve_sources(plan, args.sources or args.recipe.parent)
                log["content_checked"] = verify_content(svg, plan, evidence)
        if minimum is not None and (not math.isfinite(minimum) or minimum<=0):
            raise ValueError("min_font_pt must be positive")
        log["native_connections_checked"] = verify(svg, expected_connections)
    except (ValueError, TypeError, OSError, KeyError) as exc:
        log["connection_error"] = str(exc)
        write_json(args.out/"export-check.json", log)
        sys.exit(f"connection verification: {exc}")
    backends = ["inkscape", "cairosvg", "pymupdf"] if args.backend == "auto" else [args.backend]
    for backend in backends:
        try:
            with TemporaryDirectory(dir=args.out) as work:
                pdf, png = Path(work)/"figure.pdf", Path(work)/"figure.png"
                render_src = render_source(view,src,Path(work),backend,switches)
                convert(render_src, pdf, backend)
                size, fonts = inspect_pdf(pdf, png, args.dpi)
                faces = {font_key(f["name"]) for f in fonts}
                if args.require_font and font_key(args.require_font) not in faces:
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
                requested_fonts = font_declarations(view)
                unconfirmed = []
                for declaration in requested_fonts:
                    families = [font_key(f.strip(" '\"")) for f in declaration.split(",")]
                    if any(f in {"serif","sansserif","monospace","cursive","fantasy","systemui"} for f in families):
                        continue
                    if not any(face.startswith(f) for f in families for face in faces):
                        unconfirmed.append(declaration)
                layout = audit_layout(view, pdf, size, minimum, "content_checked" in log,targets)
                if minimum is not None and layout["minimum_pdf_font_pt"] is None and "content_checked" not in log:
                    raise ValueError("cannot measure required PDF font sizes; inspect with PyMuPDF")
                if any(i["kind"] in {"pdf_glyph_mismatch","missing_edited_text"} for i in layout["issues"]) and backend!=backends[-1]:
                    raise ValueError(f"PDF glyphs differ from editable text: {layout['issues'][0]}")
                # Create final files in the delivery directory so its access rules apply.
                shutil.copyfile(pdf, args.out/"figure.pdf")
                shutil.copyfile(png.with_name("print.png"), args.out/"figure.png")
                status = "needs_layout_fix" if layout["issues"] else "rendered"
                log.update(status=status, layout=layout, backend=backend, page_pt=size, fonts=fonts, png_px=pixels,
                           png_mode="RGB", expected_svg_page_pt=expected, svg_font_requests=requested_fonts,
                    font_declarations_unconfirmed=unconfirmed,
                           pdf_sha256=digest(args.out/"figure.pdf"), png_sha256=digest(args.out/"figure.png"))
                break
        except Exception as exc:
            log["attempts"].append({"backend": backend, "error": str(exc)})
    write_json(args.out/"export-check.json", log)
    if log["status"] == "needs_layout_fix":
        sys.exit(f"Layout issues in rendered preview; see {args.out/'export-check.json'}")
    if log["status"] != "rendered":
        sys.exit(f"No usable export; see {args.out/'export-check.json'}")


if __name__ == "__main__":
    main()
