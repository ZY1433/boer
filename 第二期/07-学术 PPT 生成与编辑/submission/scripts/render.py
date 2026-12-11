"""Export the actual deck and compare its rendered pages to planned object regions."""
import argparse
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import fitz
from PIL import Image, ImageChops, ImageDraw

from sources import digest, normalized, read, write


def inspect_pdf(pdf, mapping, previews):
    report = {"pages": [], "issues": []}
    previews.mkdir(parents=True, exist_ok=True)
    with fitz.open(pdf) as document:
        if len(document) != len(mapping["pages"]):
            report["issues"].append(f"expected {len(mapping['pages'])} PDF pages, found {len(document)}")
        for page, planned in zip(document, mapping["pages"]):
            issues, rects = [], []
            textpage = page.get_textpage()
            for obj in planned["objects"]:
                x, y, w, h = obj["box_pt"]
                region = fitz.Rect(x, y, x+w, y+h)
                if mapping.get("mode") != "edit" and any((region & prior).get_area() > 0.07 * min(region.get_area(), prior.get_area()) for prior in rects):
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
                    cell_rect = fitz.Rect(left, top, left+width, top+height) + (-1, -1, 1, 1)
                    actual = normalized(page.get_textbox(cell_rect, textpage=textpage))
                    if actual != normalized(cell["text"]):
                        issues.append(f"cell ({cell['row']}, {cell['column']}) expected "
                                      f"{cell['text']!r}, rendered {actual!r}")
                if obj["kind"] == "figure":
                    if not any((fitz.Rect(info["bbox"]) & region).get_area() > 0.02 * region.get_area()
                               for info in page.get_image_info()):
                        issues.append("source figure not detected in its assigned region")
            name = f"slide-{page.number+1:02}.png"
            pix = page.get_pixmap(matrix=fitz.Matrix(1.4, 1.4), alpha=False)
            pix.save(previews/name)
            report["pages"].append({"slide": page.number+1, "preview": "previews/"+name,
                                    "fonts_in_pdf": sorted({font[3] for font in page.get_fonts()}),
                                    "issues": issues})
            report["issues"].extend(f"slide {page.number+1}: {issue}" for issue in issues)
    return report


def compare_parent(parent_pdf, final_pdf, mapping, report):
    with fitz.open(parent_pdf) as parent, fitz.open(final_pdf) as final:
        if len(parent) != mapping.get("parent_count", len(final)) or len(final) != len(mapping["pages"]):
            report["issues"].append("exported page count differs from the recorded parent or final page order")
            return
        for b, page, result in zip(final, mapping["pages"], report["pages"]):
            origin = page.get("from_page", page["slide"])
            result["compared_to_parent_page"] = origin
            if origin is None:
                result["comparison"] = "inserted slide; inspected against its planned objects"
                continue
            a = parent[origin-1]
            left, right = (p.get_pixmap(alpha=False) for p in (a, b))
            size = (left.width, left.height)
            issue = None
            if size != (right.width, right.height):
                issue = "slide dimensions changed"
            else:
                before, after = (Image.frombytes("RGB", size, pix.samples) for pix in (left, right))
                difference = ImageChops.difference(before, after)
                delta = difference.getbbox()
                result["pixel_diff_box_72dpi"] = delta
                visible_edit = any(c["kind"] != "notes" for c in page["changes"])
                if delta and not visible_edit:
                    issue = "rendered pixels changed on a page without an authorized visible edit"
                elif delta:
                    # A whole-page diff can hide a second, unrelated edit on the same slide.
                    mask = ImageDraw.Draw(difference)
                    for obj in page["objects"]:
                        boxes = ([c["box_pt"] for c in obj["cells"]] if obj["kind"] == "cell" else [obj["box_pt"]])
                        for x, y, w, h in boxes:
                            mask.rectangle((math.floor(x)-2, math.floor(y)-2,
                                            math.ceil(x+w)+2, math.ceil(y+h)+2), fill="black")
                    outside = difference.getbbox()
                    result["outside_edit_boxes_72dpi"] = outside
                    if outside:
                        issue = f"rendered pixels changed outside requested object regions: {outside}"
                if not delta and visible_edit:
                    issue = "visible edit produced identical rendered pixels; inspect visibility"
            if issue:
                result["issues"].append(issue)
                report["issues"].append(f"slide {page['slide']}: {issue}")


def convert(cmd, source, dest, pdf_filter):
    dest.mkdir(exist_ok=True)
    subprocess.run(cmd+["--convert-to", pdf_filter, "--outdir", str(dest), str(source.resolve())],
                   check=True, timeout=100, capture_output=True)
    pdf = dest/(source.stem + ".pdf")
    if not pdf.is_file():
        raise ValueError("LibreOffice returned without producing a PDF")
    return pdf


def render(folder, office):
    deck = folder/"presentation.pptx"
    mapping = read(folder/"evidence.json")
    report = {"status": "partial", "deck_sha256": digest(deck), "issues": []}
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
            pdf = convert(cmd, deck, stage, pdf_filter)
            report.update(inspect_pdf(pdf, mapping, stage/"previews"))
            report["pdf_sha256"] = digest(pdf)
            shutil.copyfile(pdf, folder/pdf.name)
            shutil.copytree(stage/"previews", folder/"previews", dirs_exist_ok=True)
            if mapping.get("mode") == "edit":
                parent = Path(mapping["parent"]["path"])
                if digest(parent) != mapping["parent"]["sha256"]:
                    raise ValueError("parent changed before render comparison")
                prior = convert(cmd, parent, stage/"parent", pdf_filter)
                compare_parent(prior, pdf, mapping, report)
                report["parent_pdf_sha256"] = digest(prior)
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
