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
    report = {"pages": [], "issues": []}
    previews.mkdir(parents=True, exist_ok=True)
    with fitz.open(pdf) as document:
        if len(document) != len(mapping["pages"]):
            report["issues"].append(f"expected {len(mapping['pages'])} PDF pages, found {len(document)}")
        for page, planned in zip(document, mapping["pages"]):
            issues, rects, tips = [], [], []
            textpage = page.get_textpage()
            words = textpage.extractWORDS() if any(o.get("cells") for o in planned["objects"]) else []
            for original in planned.get("starting_objects", []):
                if original["action"] == "review":
                    issues.append(f"unreviewed starting object {original['shape_id']} ({original['name']})")
            for obj in planned["objects"]:
                x, y, w, h = obj["box_pt"]
                region = fitz.Rect(x, y, x+w, y+h)
                if any((region & prior).get_area() > 0.07 * min(region.get_area(), prior.get_area()) for prior in rects):
                    issues.append(f"two planned content regions overlap near {x:.0f},{y:.0f} pt")
                rects.append(region)
                # Small allowance for glyph ascenders and export rounding.
                clipped = region + (-2, -2, 2, 2)
                rendered = page.get_textbox(clipped, textpage=textpage)
                found = normalized(rendered)
                # deck.make_slide records the native title first. Some intentional
                # line breaks are short too, so flag them for the speaker's eye.
                if len(rects) == 1 and obj["kind"] == "text" and obj["texts"]:
                    lines = [normalized(line) for line in rendered.splitlines() if line.strip()]
                    if (len(lines) > 1 and len(lines[-1]) <= 2 and len(lines[-2]) >= 8
                            and found == normalized(obj["texts"][0])):
                        tips.append(f"check short last title line {lines[-1]!r} in preview")
                for expected in obj["texts"]:
                    if normalized(expected) not in found:
                        issues.append(f"text missing in assigned region: {expected}")
                for cell in obj.get("cells", []):
                    left, top, width, height = cell["box_pt"]
                    # CJK font extents can span adjacent rows. Assign each word to one
                    # cell by its centre and still flag text that spills across columns.
                    content = [word for word in words
                               if left <= (word[0]+word[2])/2 < left+width
                               and top <= (word[1]+word[3])/2 < top+height]
                    actual = normalized(" ".join(word[4] for word in content))
                    if any(word[0] < left-1 or word[2] > left+width+1 for word in content):
                        issues.append(f"cell ({cell['row']}, {cell['column']}) text extends past column")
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
                                    "preview_sha256": digest(previews/name),
                                    "fonts_in_pdf": sorted({font[3] for font in page.get_fonts()}),
                                    "issues": issues, "tips": tips})
            report["issues"].extend(f"slide {page.number+1}: {issue}" for issue in issues)
    return report


def render(folder, office):
    deck = folder/"presentation.pptx"
    mapping = read(folder/"evidence.json")
    report = {"status": "partial", "deck_sha256": digest(deck), "issues": [],
              "evidence_sha256": digest(folder/"evidence.json"), "case_id": mapping["case_id"],
              "rehearsal_sha256": digest(folder/"rehearsal.md")}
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
    for page in outcome.get("pages", []):
        for tip in page.get("tips", []):
            print(f"slide {page['slide']}: {tip}")
    sys.exit(int(outcome["status"] != "render_checked"))
