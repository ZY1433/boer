"""Export the actual final SVG, with fallback backends and independent decoding."""
from pathlib import Path
import shutil
import re
import struct
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from evidence import digest


def external_assets(path):
    for obj in ET.parse(path).iter():
        for k, val in obj.attrib.items():
            if k.split("}")[-1] == "href" and val and not val.startswith(("#", "data:")) and obj.tag.split("}")[-1] != "a":
                raise ValueError(f"embed linked asset before export: {val}")


def page_points(svg):
    root = ET.parse(svg).getroot()
    factors = {"": .75, "px": .75, "pt": 1, "pc": 12, "in": 72, "mm": 72/25.4, "cm": 72/2.54}
    dims = []
    for dim in ("width", "height"):
        match = re.fullmatch(r"\s*(\d*\.?\d+)\s*(px|pt|pc|in|mm|cm)?\s*", root.get(dim, ""))
        if not match:
            return None
        dims.append(float(match[1]) * factors[match[2] or ""])
    return dims


def render(backend, svg, png, pdf, dpi):
    if backend == "inkscape":
        for target in (pdf, png):
            subprocess.run(["inkscape", str(svg), "--export-filename=" + str(target),
                            "--export-dpi=" + str(dpi)], check=True, capture_output=True, timeout=90)
    elif backend == "cairosvg":
        import cairosvg
        cairosvg.svg2pdf(url=str(svg), write_to=str(pdf))
        cairosvg.svg2png(url=str(svg), write_to=str(png), scale=dpi/96)
    elif backend == "pymupdf":
        import fitz
        with fitz.open(str(svg)) as doc:
            with fitz.open("pdf", doc.convert_to_pdf()) as raw, fitz.open() as fitted:
                dimensions = page_points(svg) or (raw[0].rect.width, raw[0].rect.height)
                page = fitted.new_page(width=dimensions[0], height=dimensions[1])
                page.show_pdf_page(page.rect, raw, 0)
                fitted.save(str(pdf))
        with fitz.open(str(pdf)) as doc:
            doc[0].get_pixmap(dpi=dpi, alpha=False).save(str(png))


def check(png, pdf, dpi):
    data = png.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[-8:-4] != b"IEND":
        raise ValueError("incomplete PNG")
    w, h = struct.unpack(">II", data[16:24])
    if not pdf.read_bytes().startswith(b"%PDF-"):
        raise ValueError("invalid PDF header")
    try:
        import fitz
    except ImportError:
        from PIL import Image
        with Image.open(png) as image:
            image.load()
            if all(a == b for a, b in image.convert("RGB").getextrema()):
                raise ValueError("uniform PNG")
        details = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, check=True).stdout
        match = re.search(r"Page size:\s*([\d.]+) x ([\d.]+) pts", details)
        if not match or not re.search(r"Pages:\s*1\b", details):
            raise ValueError("cannot verify single-page PDF geometry")
        pw, ph = map(float, match.groups())
    else:
        with fitz.open(str(pdf)) as doc:
            if len(doc) != 1:
                raise ValueError("expected one figure page")
            pw, ph = doc[0].rect.width, doc[0].rect.height
            pix = doc[0].get_pixmap(matrix=fitz.Matrix(0.5, 0.5))
            if pix.is_unicolor:
                raise ValueError("uniform PDF preview")
        with fitz.open(str(png)) as doc:
            if doc[0].get_pixmap().is_unicolor:
                raise ValueError("uniform PNG")
    actual = [w*72/pw, h*72/ph]
    if abs(w-pw*dpi/72) > 2 or abs(h-ph*dpi/72) > 2:
        raise ValueError(f"PNG size disagrees with physical PDF at {dpi} dpi: {actual}")
    return {"png_pixels": [w, h], "pdf_points": [pw, ph], "effective_dpi": actual,
            "png_sha256": digest(png), "pdf_sha256": digest(pdf)}


def export(svg, dpi):
    if not isinstance(dpi, int) or dpi <= 0:
        raise ValueError("DPI must be a positive integer")
    external_assets(svg)
    errors = []
    available = (["inkscape"] if shutil.which("inkscape") else []) + ["cairosvg", "pymupdf"]
    with tempfile.TemporaryDirectory(dir=svg.parent) as tmp:
        for backend in available:
            work = Path(tmp) / backend
            work.mkdir()
            png, pdf = work / "figure.png", work / "figure.pdf"
            try:
                render(backend, svg, png, pdf, dpi)
                report = check(png, pdf, dpi)
                expected = page_points(svg)
                if expected and any(abs(a-b) > 1 for a, b in zip(expected, report["pdf_points"])):
                    raise ValueError("physical PDF page size differs from SVG viewport")
            except Exception as exc:
                errors.append(f"{backend}: {exc}")
                continue
            png.replace(svg.with_suffix(".png"))
            pdf.replace(svg.with_suffix(".pdf"))
            return dict(report, backend=backend, requested_dpi=dpi, fallback_errors=errors)
    raise ValueError("export failed: " + " | ".join(errors))
