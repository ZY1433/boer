"""Export the actual deck and compare its rendered pages to planned object regions."""
import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import fitz

from reading import thumbnail
from sources import digest, normalized, read, write


def glyph_centers(page, textpage):
    # The font ascent/descent of a CJK glyph can span adjacent table rows.
    # Bucket each glyph exactly once, in the original content stream order.
    for block in page.get_text("rawdict", textpage=textpage)["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                for char in span["chars"]:
                    x0, y0, x1, y1 = char["bbox"]
                    yield (x0+x1)/2, (y0+y1)/2, char["c"]


def inspect_pdf(pdf, mapping, previews):
    report = {"pages": [], "issues": []}
    previews.mkdir(parents=True, exist_ok=True)
    with fitz.open(pdf) as document:
        if len(document) != len(mapping["pages"]):
            report["issues"].append(f"expected {len(mapping['pages'])} PDF pages, found {len(document)}")
        for page, planned in zip(document, mapping["pages"]):
            issues, rects = [], []
            textpage = page.get_textpage()
            glyphs = list(glyph_centers(page, textpage)) if any(o.get("cells") for o in planned["objects"]) else []
            for obj in planned["objects"]:
                x, y, w, h = obj["box_pt"]
                region = fitz.Rect(x, y, x+w, y+h)
                if any((region & prior).get_area() > 0.07 * min(region.get_area(), prior.get_area()) for prior in rects):
                    issues.append(f"two planned content regions overlap near {x:.0f},{y:.0f} pt")
                rects.append(region)
                # Small allowance for glyph ascenders and export rounding.
                clipped = region + (-2, -2, 2, 2)
                found = normalized(page.get_textbox(clipped, textpage=textpage))
                for expected in obj["texts"]:
                    if normalized(expected) not in found:
                        issues.append(f"text missing in assigned region: {expected}")
                for cell in obj.get("cells", []):
                    left, top, width, height = cell["box_pt"]
                    actual = normalized("".join(c for cx, cy, c in glyphs
                                                if left <= cx < left+width and top <= cy < top+height))
                    if actual != normalized(cell["text"]):
                        issues.append(f"cell ({cell['row']}, {cell['column']}) expected "
                                      f"{cell['text']!r}, rendered {actual!r}")
                if obj["kind"] == "figure":
                    images = page.get_image_info()
                    if not obj.get("images") and not any((fitz.Rect(i["bbox"]) & region).get_area()
                                                         > 0.02 * region.get_area() for i in images):
                        issues.append("source figure not detected in its assigned region")
                    for panel in obj.get("images", []):
                        a, b, pw, ph = panel["box_pt"]
                        rect = fitz.Rect(a, b, a+pw, b+ph)
                        if not any((fitz.Rect(i["bbox"]) & rect).get_area() > .9*pw*ph for i in images):
                            issues.append(f"{panel['evidence']}: image missing in assigned region")
                            continue
                        actual = thumbnail(page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=rect, alpha=False))
                        before = bytes.fromhex(panel["gray_40x24"])
                        difference = sum(abs(l-r) for l, r in zip(before, actual, strict=True))/len(before)
                        # Tolerate export resampling. Flag gross swaps and occlusion for manual review.
                        if difference > 6:
                            issues.append(f"{panel['evidence']}: rendered crop differs (mean gray error {difference:.1f})")
            name = f"slide-{page.number+1:02}.png"
            pix = page.get_pixmap(matrix=fitz.Matrix(1.4, 1.4), alpha=False)
            pix.save(previews/name)
            report["pages"].append({"slide": page.number+1, "preview": "previews/"+name,
                                    "fonts_in_pdf": sorted({font[3] for font in page.get_fonts()}),
                                    "issues": issues})
            report["issues"].extend(f"slide {page.number+1}: {issue}" for issue in issues)
    return report


def render(folder, office):
    deck = folder/"presentation.pptx"
    mapping = read(folder/"evidence.json")
    report = {"status": "partial", "case_id": mapping["case_id"], "deck_sha256": digest(deck),
              "evidence_sha256": digest(folder/"evidence.json"), "issues": []}
    try:
        if mapping["deck_sha256"] != report["deck_sha256"]:
            raise ValueError("PPTX changed since evidence mapping; rebuild the revision")
        if not office:
            raise ValueError("LibreOffice unavailable; retain the editable deck and record the missing export")
        with tempfile.TemporaryDirectory(prefix="slide-export-") as temp:
            stage = Path(temp)
            cmd = [str(office), "-env:UserInstallation="+(stage/"profile").resolve().as_uri(), "--headless"]
            report["office_version"] = subprocess.check_output(cmd+["--version"], timeout=20).decode(errors="replace").strip()
            # Use an untagged projection preview. Some Impress table exports emit
            # inconsistent structure trees that produce errors when rasterized.
            pdf_filter = 'pdf:impress_pdf_Export:{"UseTaggedPDF":{"type":"boolean","value":"false"}}'
            report["pdf_filter"] = pdf_filter
            subprocess.run(cmd+["--convert-to", pdf_filter, "--outdir", str(stage), str(deck.resolve())],
                           check=True, timeout=100, capture_output=True)
            pdf = stage/"presentation.pdf"
            if not pdf.is_file():
                raise ValueError("LibreOffice returned without producing a PDF")
            report.update(inspect_pdf(pdf, mapping, stage/"previews"))
            report["pdf_sha256"] = digest(pdf)
            shutil.copyfile(pdf, folder/pdf.name)
            shutil.copytree(stage/"previews", folder/"previews", dirs_exist_ok=True)
            report["status"] = "needs_review" if report["issues"] else "render_checked"
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        report["issues"].append(str(exc))
    write(folder/"render.json", report)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--office", default=shutil.which("soffice") or shutil.which("libreoffice"))
    args = cli.parse_args()
    outcome = render(args.folder, args.office)
    print(outcome["status"], *outcome["issues"], sep="\n")
    sys.exit(int(outcome["status"] != "render_checked"))
