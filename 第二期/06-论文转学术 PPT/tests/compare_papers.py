"""Three additional papers, with the same author choices supplied to both builders.

The reading notes are local fixtures outside the submission. No LLM is simulated.
Only compare editing, verification and real Office delivery with those choices fixed.
"""
import argparse
import io
import json
from pathlib import Path
import subprocess
import sys
import time
import zipfile

import fitz
import openpyxl
from pptx import Presentation
from pptx.util import Inches, Pt

from paper_benchmark import sha, write

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads(Path(__file__).with_name("holdout_readings.json").read_text(encoding="utf8"))
FIELDS = ["main_result", "status", "sources", "uncertainty", "changes"]


def make_template(folder, case):
    deck = Presentation()
    deck.slide_width = Inches(13.333)
    for i in (1, 3):
        layout = deck.slide_layouts[i]
        layout.name = "Lab / " + ("Argument" if i == 1 else "Evidence")
        for p in layout.placeholders:
            slot = p.placeholder_format.idx
            if slot > 2:
                continue
            if slot == 0:
                box = (.6, .3, 12.1, .85)
            elif i == 1:
                box = (.8, 1.65, 11.6, 4.9)
            else:
                box = (.65, 1.6, 5, 5.1) if slot == 1 else (5.9, 1.45, 6.8, 5.35)
            p.left, p.top, p.width, p.height = map(Inches, box)
    fill = case["format"] == "starter"
    for i, layout in enumerate([1, 3, 3, 1] if fill else [1], 1):
        slide = deck.slides.add_slide(deck.slide_layouts[layout])
        slide.shapes.title.text = "Example"
        if fill:
            shape = slide.shapes.add_textbox(*map(Inches, (.7, 6.92, 4.3, .38)))
            shape.text = f"Systems seminar  /  {i:02}"
            shape.text_frame.paragraphs[0].font.size = Pt(12)
    path = folder/"lab.pptx"
    deck.save(path)
    if case["format"] == "potx":
        dest = path.with_suffix(".potx")
        with zipfile.ZipFile(path) as src, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as out:
            for part in src.namelist():
                data = src.read(part)
                if part == "[Content_Types].xml":
                    data = data.replace(b"presentationml.presentation.main+xml", b"presentationml.template.main+xml")
                out.writestr(part, data)
        return dest
    return path


def fixtures(case, paper_dir, folder):
    from sources import locate_cells
    folder.mkdir(parents=True)
    paper = paper_dir/(case["id"]+".pdf")
    if sha(paper) != case["sha"]:
        raise ValueError(f"{paper.name} does not match {case['rev']}")
    template = make_template(folder, case).resolve()
    write(folder/"case.json", {"case_id": case["study"], "constraints": {"slide_count": 4,
          "audience": case["audience"], "duration_seconds": 120}, "output_contract": {"required_fields": FIELDS}})
    page, label, title, region = case["table"]
    fig_page, fig_label, fig_text, crop = case["figure"]
    with fitz.open(paper) as doc:
        def relative(rect, page):
            w, h = doc[page-1].rect.width, doc[page-1].rect.height
            return [v/s for v,s in zip(rect, (w,h,w,h))]
        clip, region = relative(crop, fig_page), relative(region, page)
    def evidence(at, loc, text, **kw):
        return {"source": "s1", "at": at, "label": loc, "quote": text, **kw}
    refs = {"intro": evidence(1, "Abstract", case["intro"][0]),
            "fig": evidence(fig_page, fig_label, fig_text, crop=clip),
            "protocol": evidence(page, label+" / protocol", case["scope"][0]),
            "table": evidence(page, label, title)}
    hits = locate_cells(paper, page, [v for row in case["grid"][1:] for v in row[1:]])
    for i,row in enumerate(case["grid"][1:]):
        for j,value in enumerate(row[1:]):
            candidates = [x["cell_box"] for x in hits[value] if
                          region[0] <= sum(x["cell_box"][::2])/2 <= region[2] and
                          region[1] <= sum(x["cell_box"][1::2])/2 <= region[3]]
            if len(candidates) != 1:
                raise ValueError(f"check {label}: {value} has {len(candidates)} matches")
            refs[f"v{i}{j}"] = evidence(page, label+f" / {row[0]} / {case['grid'][0][j+1]}", value,
                                        cell_box=candidates[0])
    write(folder/"fixture.json", {"paper": str(paper), "template": str(template), "evidence": refs})


def author(case, inputs, folder, current):
    from sources import index, read
    material = read(inputs/"fixture.json")
    paper, template = map(Path, [material["paper"], material["template"]])
    if current:
        from prepare import prepare
        p = prepare(inputs/"case.json", [paper], template, folder/"work", fill=case["format"]=="starter")
    else:
        # The older workflow needs the hashes, master indices and timing filled by the author.
        paper_index, layout = index(paper), index(template)
        p = {"case_id": case["study"], "template": {"path": str(template), "sha256": layout["sha256"]},
             "sources": {"s1": {"path": str(paper), "sha256": paper_index["sha256"]}},
             "mode": "fill" if case["format"] == "starter" else "generate", "slide_count": 4,
             "audience": case["audience"], "duration_seconds": 120,
             "slides": [{"layout": [0, n], "seconds": t} for n,t in zip([1,3,3,1],[22,33,43,22])]}
    p["evidence"] = material["evidence"]
    p["changes"] = ["按指定听众重组为问题、方法、证据与适用范围四页。"]
    p["uncertainty"] = [case["slides"][-1][-1]]
    def statement(text, refs):
        return {"text": text, "refs": refs}
    results = ["table", "protocol", "v00", "v01", "v10", "v11"]
    for i, slide in enumerate(p["slides"]):
        title, a, b, *spoken = case["slides"][i]
        refs = [["intro", "table", "protocol"], ["fig", "intro"], results, results][i]
        slide["title"] = {**statement(title, refs), "slot": 0, "pt": 30}
        slide["blocks"] = [{"kind": "text", "slot": 1, "pt": 22,
                            "lines": [statement(line, refs) for line in (a,b)]}]
        slide["notes"] = (dict(zip(["emphasis", "backup", "transition"], spoken, strict=True))
                          if current else "\n".join(spoken))
    p["slides"][1]["blocks"].append({"kind": "figure", "slot": 2, "evidence": "fig"})
    grid = case["grid"]
    if case.get("chart"):
        visual = {"kind": "chart", "slot": 2, "type": "column", "unit": grid[0][0],
                  "categories": grid[0][1:], "series": [{"name": row[0],
                  "points": [{"ref": f"v{i}{j}", "value": float(v)} for j,v in enumerate(row[1:])]}
                  for i,row in enumerate(grid[1:])]}
    else:
        visual = {"kind": "table", "slot": 2, "pt": 15, "row_pt": 48, "source_labels": case["source_labels"],
                  "rows": [[statement(v, ["table" if not i or not j else f"v{i-1}{j-1}"])
                            for j,v in enumerate(row)] for i,row in enumerate(grid)]}
    p["slides"][2]["blocks"].append(visual)
    if current:
        p["slides"][2]["title"]["comparisons"] = [
            {"before": "v0"+str(j), "after": "v1"+str(j),
             "direction": "increase" if float(grid[2][j+1].strip("%")) > float(grid[1][j+1].strip("%")) else "decrease"}
            for j in range(2)]
    return p


def inspect(folder, case, plan, current):
    from sources import read, normalized
    deck = Presentation(folder/"presentation.pptx")
    grid = case["grid"]
    checks = {"layout": len(deck.slides) == 4 and [s.slide_layout.name for s in deck.slides] ==
              ["Lab / "+role for role in ("Argument", "Evidence", "Evidence", "Argument")],
              "budget": sum(s["seconds"] for s in plan["slides"]) == 120,
              "editable_titles": all(s.shapes.title.text == t[0] for s,t in zip(deck.slides, case["slides"])),
              "notes": all(all(msg in s.notes_slide.notes_text_frame.text for msg in [*t[3:], "PDF page"])
                           for s,t in zip(deck.slides, case["slides"])),
              "source_image": any(s.shape_type.name == "PICTURE" for s in deck.slides[1].shapes)}
    if case["format"] == "starter":
        checks["preserved"] = all(any(s.has_text_frame and s.text == f"Systems seminar  /  {i:02}"
                                      for s in slide.shapes) for i,slide in enumerate(deck.slides,1))
    data = deck.slides[2].shapes
    if case.get("chart"):
        chart = next(s.chart for s in data if s.has_chart)
        workbook = openpyxl.load_workbook(io.BytesIO(chart.part.chart_workbook.xlsx_part.blob), read_only=True)
        expected = [(None, grid[1][0], grid[2][0]), *((grid[0][j],float(grid[1][j]),float(grid[2][j])) for j in (1,2))]
        checks["native_data"] = (list(workbook.active.values) == expected and
               [c.label for c in chart.plots[0].categories] == grid[0][1:] and
               [(s.name, *s.values) for s in chart.series] == [(r[0],*map(float,r[1:])) for r in grid[1:]])
        workbook.close()
    else:
        table = next(s.table for s in data if s.has_table)
        checks["native_data"] = [[c.text for c in row.cells] for row in table.rows] == grid
    if current:
        axis = read(folder/"evidence.json")["pages"][2]["objects"][-1]["axis_checks"]
        checks["labels"] = len(axis)==4 and all(c["status"]=="matched" for c in axis)
        checks["outline"] = len(read(folder/"outline.json")["pages"]) == 4
    if (folder/"presentation.pdf").exists():
        with fitz.open(folder/"presentation.pdf") as pdf:
            checks["pdf"] = (len(pdf) == 4 and all(normalized(t[0]) in normalized(page.get_text())
                             for t,page in zip(case["slides"],pdf)) and bool(pdf[1].get_image_info())
                             and all(normalized(v) in normalized(pdf[2].get_text()) for r in grid[1:] for v in r))
    return checks


def trial(case, root, version, office):
    from deck import build
    from render import render
    from result import install
    from sources import read
    current = version=="candidate"
    inputs = root.parent/"input"
    folder = root/version
    folder.mkdir()
    started = time.perf_counter()
    p = author(case, inputs, folder, current)
    problems = []
    out = folder/"v1"
    path = folder/"plan.json"
    for _ in range(3):
        write(path, p)
        try:
            build(path, out)
            break
        except ValueError as exc:
            key = str(exc).split(":")[0]
            if "quote absent" not in str(exc) or key not in ("intro","protocol") or key in problems:
                raise
            problems.append(key)
            p["evidence"][key]["quote"] = case["intro" if key=="intro" else "scope"][1]
    else:
        raise RuntimeError("repair budget exhausted")
    result = {"case": case["study"], "version": version, "shortened_quotes": problems,
              "build_seconds": round(time.perf_counter()-started,3)}
    if office:
        report = render(out, office)
        result.update(render=report["status"], issues=report["issues"])
        if report["status"] == "render_checked":
            write(folder/"final.json", {"case_id": p["case_id"], "status": "complete", "sources": ["v1/evidence.json"],
                  "uncertainty": p["uncertainty"], "changes": p["changes"],
                  "main_result": {"deck":"v1/presentation.pptx", "pdf":"v1/presentation.pdf"}})
            install(inputs/"case.json", folder/"final.json", folder, ["v1/"+name for name in
                    ("presentation.pptx","presentation.pdf","render.json","evidence.json")])
        result.update(seconds=round(time.perf_counter()-started,3))
    result["checks"] = inspect(out, case, p, current)
    result["common_file_checks"] = all(v for key,v in result["checks"].items() if key not in {"labels", "outline"})
    if office and "pdf" not in result["checks"]:
        result["common_file_checks"] = False
    result["timing_per_slide"] = [s["seconds"] for s in p["slides"]]
    result["accepted"] = all(result["checks"].values()) and (not office or
                         (result["render"] == "render_checked" and result["checks"].get("pdf", False)
                          and read(folder/"result.json")["status"] == "complete"))
    write(folder/"audit.json", result)
    print(result, flush=True)


def run(args):
    sys.path.insert(0,str(ROOT/"submission"/"scripts"))
    args.out.mkdir(parents=True)
    results = []
    for i, case in enumerate(CASES):
        root = args.out/case["study"]
        fixtures(case, args.papers.resolve(), root/"input")
        for n in range(args.runs):
            order = ["published", "candidate"]
            if (n+i)%2:
                order.reverse()
            for version in order:
                package = ROOT/"submission" if version=="candidate" else args.baseline.resolve()
                args_dir = root/f"run-{n+1}"
                args_dir.mkdir(exist_ok=True)
                cmd = [sys.executable,"-B",__file__,"--baseline", package,"--out",args_dir,
                       "--worker",version,"--case",str(i)]
                if args.office:
                    cmd.extend(["--office",args.office])
                subprocess.run(cmd,check=True,timeout=160)
                results.append(json.loads((args_dir/version/"audit.json").read_text(encoding="utf8")))
                write(args.out/"results.json", results)
    for i in range(0,len(results),2):
        if results[i]["timing_per_slide"] != results[i+1]["timing_per_slide"]:
            raise ValueError("non-identical speaking budgets")
    if not all(row["accepted"] for row in results if row["version"] == "candidate"):
        raise SystemExit("inspect the failed checks")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--baseline", required=True, type=Path)
    cli.add_argument("--papers", type=Path)
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--office")
    cli.add_argument("--runs", type=int, default=3)
    cli.add_argument("--case", type=int)
    cli.add_argument("--worker", choices=["published","candidate"])
    args = cli.parse_args()
    if args.worker:
        sys.path.insert(0,str(args.baseline/"scripts"))
        trial(CASES[args.case], args.out.resolve(), args.worker, args.office)
    else:
        run(args)
