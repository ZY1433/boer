"""Compare real PPTX, embedded workbook and Office PDF from three documented builders.

The arXiv v7 paper, public scripts and a fresh output directory are supplied by the caller.
Every builder receives the same authored claims. This measures delivery, not model authorship.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import zipfile

import fitz
import openpyxl
from pptx import Presentation

BASE = Path(__file__).resolve().parents[1]
DIGESTS = {"paper": "bdfaa68d8984f0dc02beaca527b76f207d99b666d31d1da728ee0728182df697",
           "jiang": "56319206e5a98add93e5b1841bacfdf9662728f5bdab07ed6bc131e47a9f8b09",
           "small": "484ee84d1b718dd8bc3b845b76f038050351ad0d66f2246f1d4e86194d903065"}
TITLES = ["注意力可以替代循环层", "大模型在两个翻译方向得分更高", "英法结果的两处报告需要区分"]
BODIES = ["编码器和解码器使用多头自注意力。", "表 2 的 BLEU 按翻译方向分别比较。", "英法大模型在表 2 为 41.8，正文报告 41.0。"]
NOTES = ["先解释编码与解码的分工，再看两个翻译方向。", "先在同一列比较模型，再检查原文是否给出了相同的数值。",
         "两个位置都保留，原因未由本文明确解释。"]
ROWS = [["BLEU", "EN-DE", "EN-FR"], ["Base", "27.3", "38.1"], ["Big", "28.4", "41.8"]]
EVIDENCE = {"method": (10, "Conclusion", "multi-headed self-attention"),
            "figure": (3, "Fig. 1", "The Transformer - model architecture."),
            "table": (8, "Table 2", "Table 2:"), "text": (8, "Section 6.1", "41.0,"),
            "base": (8, "Table 2 / base", "Transformer (base model)"),
            "big": (8, "Table 2 / big", "Transformer (big)")}
for key, number in zip(["bd", "bf", "ld", "lf"], ["27.3", "38.1", "28.4", "41.8"]):
    EVIDENCE[key] = (8, f"Table 2 / {key}", number)
PAGE_REFS = [["method", "figure"], ["table", "base", "big", "bd", "bf", "ld", "lf"], ["table", "lf", "text"]]
ATTENTION = dict(titles=TITLES, bodies=BODIES, notes=NOTES, rows=ROWS, evidence=EVIDENCE,
                 crop=(125, 68, 485), marker="Figure 1:", xs=(289, 330), ys=(218, 229.5),
                 span=(36, 11), unit="BLEU", scope="WMT translation tasks")
RESNET = dict(
    titles=["残差连接改变了深层网络的学习目标", "加深网络在两种结构上产生相反结果", "比较范围限于相同的验证条件"],
    bodies=["捷径将输入与残差分支相加。", "表 2 比较普通网络与残差网络，错误率越低越好。",
            "两组均在 ImageNet 验证集上采用十裁剪分类测试。"],
    notes=["先看恒等捷径如何跨过权重层，再比较加深网络的效果。",
           "沿每列从浅到深阅读。在相同深度再横向比较两种架构。",
           "表中是验证集分类错误率。集成模型和测试集结果需要另外说明。"],
    rows=[["Top-1 (%)", "Plain", "ResNet"], ["18 layers", "27.94", "27.88"], ["34 layers", "28.54", "25.03"]],
    evidence={"method": (2, "Fig. 2", "identity"), "figure": (2, "Fig. 2", "a building block."),
              "table": (5, "Table 2", "Table 2. Top-1 error (%, 10-crop testing)"), "text": (5, "Protocol", "ImageNet validation."),
              "base": (5, "Table 2 / depth", "18 layers"), "big": (5, "Table 2 / depth", "34 layers"),
              **{k: (5, "Table 2 / "+k, v) for k, v in zip(("bd","bf","ld","lf"), ("27.94","27.88","28.54","25.03"))}},
    crop=(68, 51, 284), marker="Figure 2.", xs=(159, 210), ys=(456, 468), span=(25, 11),
    unit="Top-1 (%)", scope="ImageNet validation, 10-crop testing")
RESNET_SHA = "1e0651b6810ecba34a3dbc5b5b0209226f889004607c1f203540a48d64e5a93a"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")


def templates(work):
    pptx = work/"lab.pptx"
    deck = Presentation()
    deck.slide_layouts[3].name = "Lab comparison"
    deck.slides.add_slide(deck.slide_layouts[3]).shapes.title.text = "Template example"
    deck.save(pptx)
    potx = work/"lab.potx"
    with zipfile.ZipFile(pptx) as src, zipfile.ZipFile(potx, "w", zipfile.ZIP_DEFLATED) as dst:
        for entry in src.infolist():
            data = src.read(entry)
            if entry.filename == "[Content_Types].xml":
                data = data.replace(b"presentationml.presentation.main+xml", b"presentationml.template.main+xml")
            dst.writestr(entry, data)
    return pptx, potx


def crop_figure(paper, folder, spec):
    with fitz.open(paper) as doc:
        page = doc[spec["evidence"]["figure"][0]-1]
        caption = page.search_for(spec["marker"])[0]
        box = fitz.Rect(*spec["crop"], caption.y1+3)
        png = folder/"figure.png"
        page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=box).save(png)
        return png, [box.x0/page.rect.width, box.y0/page.rect.height, box.x1/page.rect.width, box.y1/page.rect.height]


def adapters(paper, template, picture, crop, chart, spec):
    rows = spec["rows"]
    refs = {k: {"source": "paper", "at": p, "label": label, "quote": quote}
            for k, (p, label, quote) in spec["evidence"].items()}
    # Bind each numeric evidence entry to the source cell by physical coordinates
    # from the PDF table, rather than searching the whole paper for its value.
    for key, col, row in [("bd", 0, 0), ("bf", 1, 0), ("ld", 0, 1), ("lf", 1, 1)]:
        x, y = spec["xs"][col], spec["ys"][row]
        w, h = spec["span"]
        refs[key]["cell_box"] = [x/612, y/792, (x+w)/612, (y+h)/792]
    refs["figure"]["crop"] = crop
    small, jiang, own = [], [], []
    def claim(text, keys):
        return {"text": text, "refs": keys}
    for i, (title, body, notes, keys) in enumerate(zip(spec["titles"], spec["bodies"], spec["notes"], PAGE_REFS)):
        page = {"layout": [0, 3], "title": {**claim(title, keys), "slot": 0, "pt": 30},
                "blocks": [{"kind": "text", "slot": 1, "lines": [claim(body, keys)], "pt": 20}],
                "notes": notes, "seconds": 30}
        sp = {"title": title, "role": "result", "body": [body], "layout_index": 3, "seconds": 30,
              "notes": notes, "evidence": [f"paper p.{refs[k]['at']} {refs[k]['label']}" for k in keys]}
        jp = {"slide_number": i+1, "slide_id": f"s{i+1}", "role": "result", "claim": title,
              "audience_takeaway": body, "time_seconds": 30, "bullets": [body], "layout_name": "Lab comparison",
              "notes": {"transition": notes, "emphasis": body, "backup": notes},
              "evidence": [{"source_id": "paper", "support": "direct", "pdf_page": refs[k]["at"],
                            "section": refs[k]["label"], "object": refs[k]["label"], "verbatim": refs[k]["quote"],
                            "evidence_kind": "reported material", "strength": "directly reported",
                            "limitations": spec["scope"]} for k in keys]}
        if i == 0:
            page["blocks"].append({"kind": "figure", "slot": 2, "evidence": "figure"})
            sp["visual"] = {"type": "image", "path": str(picture)}
            jp["visual"] = {"kind": "source_figure", "asset_path": str(picture), "source_id": "paper"}
        if i == 1:
            row_keys = [["table"]*3, ["base", "bd", "bf"], ["big", "ld", "lf"]]
            if chart:
                series = [{"name": row[0], "points": [{"value": float(v), "ref": key}
                          for v, key in zip(row[1:], rk[1:])]} for row, rk in zip(rows[1:], row_keys[1:])]
                page["blocks"].append({"kind": "chart", "slot": 2, "type": "column", "unit": spec["unit"],
                                      "categories": rows[0][1:], "series": series})
                sp["visual"] = {"type": "bar", "categories": rows[0][1:],
                                "series": [{"name": r[0], "values": list(map(float, r[1:]))} for r in rows[1:]]}
            else:
                page["blocks"].append({"kind": "table", "slot": 2, "pt": 15, "rows": [
                    [claim(v, [k]) for v, k in zip(r, rk)] for r, rk in zip(rows, row_keys)]})
                sp["visual"] = {"type": "table", "rows": rows}
            # Jiang documents a native table. Give it its supported editable alternative.
            jp["visual"] = {"kind": "editable_table", "source_id": "paper",
                            "table": {"headers": rows[0], "rows": rows[1:]}}
        small.append(sp)
        jiang.append(jp)
        own.append(page)
    return {"own": {"case_id": "paper-local", "sources": {"paper": {"path": str(paper), "sha256": sha(paper)}},
                    "template": {"path": str(template), "sha256": sha(template)}, "evidence": refs,
                    "slides": own, "slide_count": 3, "audience": "机器学习组会", "duration_seconds": 90,
                    "uncertainty": [spec["bodies"][-1]], "changes": []},
            "small": {"required_slides": 3, "duration_seconds": 90, "audience": "机器学习组会", "slides": small},
            "jiang": {"schema_version": "1.0", "case_id": "paper-local", "constraints": {
                "slide_count": 3, "duration_minutes": 1.5, "audience": "机器学习组会"},
                "sources": [{"source_id": "paper", "path": str(paper), "sha256": sha(paper),
                             "bytes": paper.stat().st_size}], "slides": jiang}}


def audit(deck_path, pdf_path, chart, template, picture, spec):
    rows = spec["rows"]
    deck = Presentation(deck_path)
    pages = list(deck.slides)
    def notes_match(i, slide):
        notes = slide.notes_slide.notes_text_frame.text
        if spec["notes"][i] not in notes:
            return False
        for key in PAGE_REFS[i]:
            page, label, _ = spec["evidence"][key]
            if not any(citation in notes for citation in (
                    f"paper p.{page} {label}", f"paper, PDF p. {page}, {label},",
                    f"paper · PDF page {page} · {label}")):
                return False
        return True
    tests = {"pages_and_layout": len(pages) == 3 and all(p.slide_layout.name == "Lab comparison" for p in pages),
             "editable_titles": [p.shapes.title.text for p in pages] == spec["titles"],
             "notes_and_locators": all(notes_match(i, p) for i, p in enumerate(pages)),
             "figure": any(s.shape_type.name == "PICTURE" and
                           fitz.Pixmap(s.image.blob).digest == fitz.Pixmap(picture).digest
                           for s in pages[0].shapes)}
    with zipfile.ZipFile(template) as source, zipfile.ZipFile(deck_path) as output:
        parts = [n for n in source.namelist() if n.startswith(("ppt/slideMasters/slideMaster", "ppt/theme/theme"))]
        tests["master_and_theme"] = bool(parts) and all(source.read(n) == output.read(n) for n in parts)
    if chart:
        charts = [s.chart for s in pages[1].shapes if s.has_chart]
        tests["native_data"] = False
        if charts:
            c = charts[0]
            workbook = openpyxl.load_workbook(io.BytesIO(c.part.chart_workbook.xlsx_part.blob), read_only=True)
            try:
                expected = [(r[0], list(map(float, r[1:]))) for r in rows[1:]]
                workbook_rows = [(None, *(name for name, _ in expected)),
                                 *((cat, *(values[i] for _, values in expected)) for i, cat in enumerate(rows[0][1:]))]
                tests["native_data"] = ([str(cat.label) for cat in c.plots[0].categories] == rows[0][1:]
                    and [(s.name, list(s.values)) for s in c.series] == expected
                    and list(workbook.active.values) == workbook_rows)
            finally:
                workbook.close()
    else:
        tables = [s.table for s in pages[1].shapes if s.has_table]
        tests["native_data"] = bool(tables) and [[c.text for c in r.cells] for r in tables[0].rows] == rows
    with fitz.open(pdf_path) as pdf:
        text = ["".join(page.get_text().split()) for page in pdf]
        tests["rendered_claims"] = len(pdf) == 3 and all(
            "".join(t.split()) in p and "".join(b.split()) in p for t, b, p in zip(spec["titles"], spec["bodies"], text))
        tests["rendered_visual"] = bool(pdf[0].get_image_info()) and all(
            "".join(s.split()) in text[1] for s in (rows[0][1:] + [r[0] for r in rows[1:]] if chart else sum(rows, [])))
    return tests


def run(args):
    files = {k: getattr(args, k).resolve() for k in DIGESTS}
    spec = RESNET if sha(files["paper"]) == RESNET_SHA else ATTENTION
    digests = {**DIGESTS, "paper": RESNET_SHA if spec is RESNET else DIGESTS["paper"]}
    for k, path in files.items():
        if sha(path) != digests[k]:
            raise ValueError(f"input differs from pinned revision: {k}")
    work = args.out.resolve()
    work.mkdir(parents=True, exist_ok=False)
    if args.fixtures:
        pptx, potx = (args.fixtures.resolve()/name for name in ("lab.pptx", "lab.potx"))
    else:
        pptx, potx = templates(work)
    picture, crop = crop_figure(files["paper"], work, spec)
    summary = {"inputs": {**digests, "pptx": sha(pptx), "potx": sha(potx), "figure": sha(picture)}, "runs": []}
    office = [args.office, "-env:UserInstallation="+(work/"lo-profile").as_uri(), "--headless"]
    # Creating a fresh Office profile cost several seconds in the initial runs.
    # Give all three builders the same already initialized renderer.
    subprocess.run([*office, "--convert-to", "pdf", "--outdir", work, pptx],
                   check=True, timeout=90, capture_output=True)
    if not (work/pptx.with_suffix(".pdf").name).is_file():
        raise RuntimeError("renderer warm-up did not export the template")
    for case, template in [("paper", pptx), ("template", potx), ("native-chart", pptx)]:
        plans = adapters(files["paper"], template, picture, crop, case == "native-chart", spec)
        for name in args.builders:
            run_dir = work/case/name
            run_dir.mkdir(parents=True)
            plan = run_dir/"plan.json"
            write(plan, plans[name])
            target = run_dir/"presentation.pptx"
            if name == "own":
                target = run_dir/"built"/target.name
                cmd = [args.own/"deck.py", "build", plan, "--out", target.parent]
            elif name == "jiang":
                cmd = [files[name], "--plan", plan, "--template", template, "--output", target,
                       "--resolved-plan", run_dir/"resolved.json", "--build-report", run_dir/"build.json"]
            else:
                cmd = [files[name], "build", plan, target, "--template", template]
            started = time.monotonic()
            proc = subprocess.run([sys.executable, "-B", *cmd], capture_output=True, timeout=90,
                                  env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            row = {"case": case, "builder": name, "build_exit": proc.returncode}
            if proc.returncode:
                row["error"] = proc.stderr.decode("utf8", errors="replace").strip().splitlines()[-1]
            else:
                pdf = target.with_suffix(".pdf")
                subprocess.run([*office, "--convert-to", "pdf", "--outdir", target.parent, target], check=True, timeout=90,
                               capture_output=True)
                row["checks"] = audit(target, pdf, case == "native-chart", template, picture, spec)
            row["seconds"] = round(time.monotonic()-started, 2)
            summary["runs"].append(row)
            write(work/"report.json", summary)
            print(case, name, row, flush=True)
    return all(r["build_exit"] == 0 and all(r["checks"].values())
               for r in summary["runs"] if r["builder"] == "own")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("paper", "jiang", "small", "out", "office"):
        cli.add_argument("--"+key, required=True, type=Path)
    cli.add_argument("--own", type=Path, default=BASE/"submission"/"scripts")
    cli.add_argument("--fixtures", type=Path, help="reuse the same template bytes from the first run")
    cli.add_argument("--builders", nargs="+", choices=["own", "jiang", "small"], default=["own", "jiang", "small"])
    sys.exit(0 if run(cli.parse_args()) else 1)
