"""Check the actual output files. PDF rendering is optional and reported explicitly."""
from PIL import Image


def inspect_png(path, size_mm, dpi, mode):
    with Image.open(path) as image:
        image.load()
        pixel_size, resolution = list(image.size), image.info.get("dpi")
        if any(abs(mm * dpi / 25.4 - px) > 1.01 for px, mm in zip(pixel_size, size_mm)):
            raise ValueError(f"PNG size {pixel_size} differs from {size_mm} mm at {dpi} dpi")
        if not resolution or any(abs(v-dpi) > .03 for v in resolution):
            raise ValueError(f"PNG resolution mismatch: {resolution}")
        if mode not in ("RGB", "RGBA"):
            raise ValueError("Choose RGB or RGBA for png_mode")
        if mode == "RGB" and image.mode == "RGBA":
            white = Image.new("RGB", image.size, "white")
            white.paste(image, mask=image.getchannel("A"))
        else:
            white = None
    if white is not None:
        white.save(path, dpi=(dpi, dpi))
    with Image.open(path) as final:
        if final.mode != mode or not any(low < high for low, high in final.getextrema()[:3]):
            raise ValueError(f"Unexpected color mode or blank PNG: {final.mode}")
        return dict(pixel_size=list(final.size), mode=final.mode, dpi=final.info.get("dpi"))


def inspect_pdf(path, size_mm, tolerance_mm=.05):
    with path.open("rb") as src:
        if src.read(5) != b"%PDF-":
            raise ValueError("Invalid PDF header")
    try:
        import pymupdf
    except ImportError:
        return dict(rendered=False, reason="PyMuPDF unavailable, checked header only")
    with pymupdf.open(path) as doc:
        if len(doc) != 1:
            raise ValueError("Expected a single-page figure")
        page = doc[0]
        dims = [v * 25.4 / 72 for v in (page.rect.width, page.rect.height)]
        if any(abs(a-b) > tolerance_mm for a, b in zip(dims, size_mm)):
            raise ValueError(f"PDF physical size mismatch: {dims} mm")
        raster = page.get_pixmap(dpi=96, colorspace=pymupdf.csGRAY)
        if raster.is_unicolor:
            raise ValueError("PDF preview is blank")
        return dict(rendered=True, size_mm=dims, page_count=len(doc), preview_dpi=96,
                    preview_pixels=[raster.width, raster.height],
                    fonts=sorted({font[3] for font in page.get_fonts()}),
                    extracted_characters=len(page.get_text().strip()))
