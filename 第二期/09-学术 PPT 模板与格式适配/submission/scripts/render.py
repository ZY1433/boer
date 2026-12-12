"""Export the actual deck and compare its rendered pages to planned object regions."""
import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import fitz

from sources import digest, normalized, read, write


def inspect_pdf(pdf, mapping, previews):
    floor = mapping.get("min_font_pt")
    report = {"pages": [], "issues": [], "min_font_pt": floor}
    previews.mkdir(parents=True, exist_ok=True)
    with fitz.open(pdf) as document:
        if len(document) != len(mapping["pages"]):
            report["issues"].append(f"expected {len(mapping['pages'])} PDF pages, found {len(document)}")
        for page, planned in zip(document, mapping["pages"]):
            issues, rects = [], []
            typography = []
            textpage = page.get_textpage()
            for mark in planned.get("template_marks", []):
                x,y,w,h = mark["box_pt"]
                region = fitz.Rect(x-2,y-2,x+w+2,y+h+2)
                if mark["text"] and normalized(mark["text"]) not in normalized(page.get_textbox(region,textpage=textpage)):
                    issues.append(f"template mark {mark['shape_id']} missing from its original region")
            footer = mapping.get("footer")
            if isinstance(footer, str) and footer.strip():
                locations = []
                for obj in planned["objects"]:
                    if obj["kind"] == "template_text" and footer.strip() in obj["texts"]:
                        x, y, w, h = obj["box_pt"]
                        locations.append(fitz.Rect(x-2, y-2, x+w+2, y+h+2))
                if not locations:
                    locations = [fitz.Rect(0, .75*page.rect.height, page.rect.width, page.rect.height)]
                if not any(normalized(footer) in normalized(page.get_textbox(loc, textpage=textpage))
                           for loc in locations):
                    issues.append(f"required footer {footer!r} missing; choose a template_text location")
            spans = [s for block in page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)["blocks"]
                     for line in block.get("lines", []) for s in line["spans"] if s["text"].strip()]
            too_small = [{"pt":round(s["size"],2), "text":s["text"], "box_pt":list(s["bbox"])}
                         for s in spans if floor and s["size"] + .1 < floor]
            if too_small:
                smallest = min(too_small, key=lambda s: (s["pt"], -len(s["text"])))
                issues.append(f"exported text below {floor} pt: {smallest['pt']} pt for {smallest['text']!r}")
            for position,obj in enumerate(planned["objects"]):
                x, y, w, h = obj["box_pt"]
                region = fitz.Rect(x, y, x+w, y+h)
                if any((region & prior).get_area() > 0.07 * min(region.get_area(), prior.get_area()) for prior in rects):
                    issues.append(f"two planned content regions overlap near {x:.0f},{y:.0f} pt")
                rects.append(region)
                # Small allowance for glyph ascenders and export rounding.
                clipped = region + (-2, -2, 2, 2)
                found = normalized(page.get_textbox(clipped, textpage=textpage))
                visible = [s for s in spans if region.contains((fitz.Rect(s["bbox"]).tl + fitz.Rect(s["bbox"]).br) / 2)]
                minimum = min((round(s["size"], 2) for s in visible), default=None)
                if position==0 and planned.get("claim") and visible:
                    title = normalized(planned["claim"]["text"])
                    actual = normalized("".join(s["text"] for s in visible))
                    if actual == title:
                        bounds = fitz.Rect(visible[0]["bbox"])
                        for span in visible[1:]:
                            bounds |= fitz.Rect(span["bbox"])
                        if not clipped.contains(bounds):
                            issues.append("title exceeds its template slot; shorten it or use a wider layout")
                typography.append({"object_id": obj["shape_id"], "min_rendered_pt": minimum,
                                   "fonts": sorted({s["font"] for s in visible})})
                local_floor = obj["binding"].get("min_render_pt")
                if local_floor and (minimum is None or minimum + 0.1 < local_floor):
                    issues.append(f"object {obj['shape_id']}: minimum rendered size {minimum} pt, required {local_floor}")
                for expected in obj["texts"]:
                    cursor = 0
                    for paragraph in expected.splitlines():
                        phrase = normalized(paragraph)
                        offset = found.find(phrase, cursor)
                        if offset < 0:
                            issues.append(f"text missing in assigned region: {paragraph}")
                            break
                        cursor = offset + len(phrase)
                for cell in obj.get("cells", []):
                    left, top, width, height = cell["box_pt"]
                    cell_rect = fitz.Rect(left, top, left+width, top+height) + (-1, -1, 1, 1)
                    actual = normalized(page.get_textbox(cell_rect, textpage=textpage))
                    if actual != normalized(cell["text"]):
                        issues.append(f"cell ({cell['row']}, {cell['column']}) expected "
                                      f"{cell['text']!r}, rendered {actual!r}")
                if obj["kind"] == "figure":
                    images = [fitz.Rect(info["bbox"]) & region for info in page.get_image_info()]
                    visible_images = [area for area in images if area.get_area() > 0.02 * region.get_area()]
                    if not visible_images:
                        issues.append("source figure not detected in its assigned region")
                    elif all(page.get_pixmap(clip=(r + (1,1,-1,-1) if min(r.width, r.height)>3 else r),
                                             alpha=False).is_unicolor for r in visible_images):
                        issues.append(f"object {obj['shape_id']}: blank or solid-color image in exported PDF")
            name = f"slide-{page.number+1:02}.png"
            pix = page.get_pixmap(matrix=fitz.Matrix(1.4, 1.4), alpha=False)
            pix.save(previews/name)
            report["pages"].append({"slide": page.number+1, "preview": "previews/"+name,
                                    "fonts_in_pdf": sorted({font[3] for font in page.get_fonts()}),
                                    "typography": typography, "below_min_font": too_small,
                                    "issues": issues})
            report["issues"].extend(f"slide {page.number+1}: {issue}" for issue in issues)
    return report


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
