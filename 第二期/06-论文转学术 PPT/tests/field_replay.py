"""Replay the local paper trials. Notes are loaded only AFTER indexing the original PDFs."""
import argparse
import copy
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import fitz
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
CASES = {
    "cool": ("2011.01161", "材料科学研究生组会", 6, 135, "材料与能源  /  组会报告", "087969"),
    "wave": ("1602.03837", "物理学本科生", 5, 115, "观测物理  /  文献讨论", "2747A6"),
}
STRESS = "1510.00149"
STRESS_SHA = "248044bef68e27e22384583a39d0bee743fd614d00e88a8dda6b331b5fd218d3"
# Manually checked physical pages. Supplemental figures follow the five main figures.
CAPTIONS = {"cool": {"Fig": [5, 8, 9, 11, 14], "FigS": [21, 22]},
            "wave": {"Fig": [2, 3, 4, 6], "Table": [7]},
            "stress": {"Fig": [2, 3, 3, 4, 5, 8, 8, 8, 9, 9, 10], "Table": [6, 6, 6, 7, 7, 10, 11, 14, 14]}}


def fixtures(name, folder):
    number, audience, count, seconds, section, color = CASES[name]
    case = {"case_id": "raw-"+number, "constraints": {
        "slide_count": count, "duration_seconds": seconds, "audience": audience},
        "output_contract": {"required_fields": ["main_result", "sources", "uncertainty", "status", "changes"]}}
    folder.mkdir(parents=True)
    (folder/"case.json").write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf8")
    task = (f"面向{audience}做{seconds}秒、{count}页的中文组会报告。从原始论文选择问题、方法、最有说服力的结果与适用边界。"
            "至少展示一张可查回原文的图。明确区分直接观测与推算。使用起始稿和已有页眉页脚。"
            "需可编辑演示、逐页讲稿、来源映射、PDF 和渲染记录。")
    (folder/"task.md").write_text(task, encoding="utf8")
    deck = Presentation()
    deck.slide_width = Inches(13.33333)
    for i in (1, 3):
        layout = deck.slide_layouts[i]
        layout.name = "Main insight" if i == 1 else "Evidence pair"
        boxes = [(.68, .76, 12, .84), (.78, 1.95, 11.7, 4.45)] if i == 1 else [
            (.68, .76, 12, .84), (.7, 1.79, 4.16, 4.88), (5.22, 1.8, 7.40, 4.84)]
        for shape in layout.placeholders:
            idx = shape.placeholder_format.idx
            if idx < len(boxes):
                shape.left, shape.top, shape.width, shape.height = map(Inches, boxes[idx])
    for i in range(count):
        cover = i in (0, count-1)
        s = deck.slides.add_slide(deck.slide_layouts[1 if cover else 3])
        s.shapes.title.text = "本页标题"
        s.placeholders[1].text = "在此处填写本页要点"
        if not cover:
            s.placeholders[2].text = "替换此处示例图"
        for x, y, w, h, c in [(.72,.34,.16,.16,color), (.72,6.93,11.9,.012,"CEDADF")]:
            a = s.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.RECTANGLE, *map(Inches, [x,y,w,h]))
            a.line.fill.background()
            a.fill.solid()
            a.fill.fore_color.rgb = RGBColor.from_string(c)
        for j, (x, y, w, t) in enumerate([(1, .22, 7, section), (.65, 6.99, 8, "arXiv  /  "+number),
                                          (11.29, 6.99, 1.45, f"{i+1:02}    /    {count:02}")]):
            box = s.shapes.add_textbox(*map(Inches, (x, y, w, .34)))
            box.name = ["section", "source", "page"][j]
            box.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
            para = box.text_frame.paragraphs[0]
            para.text = t
            para.font.size = Pt(12)
            para.font.color.rgb = RGBColor.from_string(color if j == 0 else "405265")
            para.font.bold = j == 0
            para.alignment = PP_ALIGN.RIGHT if j == 2 else PP_ALIGN.LEFT
    deck.save(folder/"starter.pptx")


def recall(landmarks, key):
    truth = set()
    for kind, pages in CAPTIONS[key].items():
        for i, at in enumerate(pages, 1):
            n = "I" if key == "wave" and kind == "Table" else ("S" if kind == "FigS" else "") + str(i)
            truth.add((at, kind[:3].lower(), n))
    found = set()
    for row in landmarks:
        m = re.match(r"^(Fig(?:ure)?\.?|Table)\s*(S?\d+|I)[.:]\s", row["line"], re.I)
        if m:
            found.add((row["at"], m[1][:3].lower(), m[2].upper()))
    return {"total": len(truth), "located": len(found & truth), "missing": sorted(truth-found)}


def apply_notes(plan, paper, author, revised):
    if plan["sources"]["s1"]["sha256"] != author["sha256"]:
        raise ValueError(f"unexpected revision of {paper.name}")
    plan["sources"]["s1"]["display"] = author["display"]
    plan["uncertainty"] = author["uncertainty"]
    plan["changes"] = ["从原始 PDF 和空白模板复放本地阅读笔记。"]
    if revised:
        plan["changes"].append("根据试读时长和预览调整裁图、提词、单位、引用及秒数。")
    entries = dict(author["initial_evidence"])
    if revised:
        entries.update(author["revised_evidence"])
    with fitz.open(paper) as doc:
        for key, item in entries.items():
            a, b = item["span"]
            text = " ".join(doc[item["at"]-1].get_text().split())
            evidence = {k: v for k, v in item.items() if k != "span"}
            plan["evidence"][key] = {**evidence, "source": "s1", "quote": text[a:b]}
    for i, s in enumerate(plan["slides"]):
        note = dict(author["initial_slides"][i])
        if revised:
            note.update(author["revised_slides"][i])
            s["seconds"] = author["seconds"][i]
        s["title"] = {"slot": 0, "pt": 28, "text": note["title"], "refs": note["refs"]}
        s["notes"] = {k: note[k] for k in ["emphasis", "transition", "backup"]}
        s["blocks"] = [{"kind": "text", "slot": 1, "focus": True, "cite": note["cite"],
                        "pt": 18 if "visual" in note else 24,
                        "lines": [{"text": note[k], "refs": note["refs"]} for k in ("focus", "detail")]}]
        if "visual" in note:
            s["blocks"].append(note["visual"])
    return plan


def faults(plans, folder):
    from deck import build
    from sources import write
    p, w = plans["cool"], plans["wave"]
    trials = [
        ("clean_cool", p, lambda v: None),
        ("clean_wave", w, lambda v: None),
        ("area_to_length", p, lambda v: v["slides"][3]["blocks"][0]["lines"][0].update(text="薄膜平均制冷功率为 117 W/m")),
        ("area_to_volume", p, lambda v: v["slides"][3]["blocks"][0]["lines"][0].update(text="薄膜平均制冷功率为 117 W/m³")),
        ("wrong_caption", p, lambda v: v["evidence"]["field"].update(label="Fig. 4")),
        ("other_text_crop", p, lambda v: v["evidence"]["field"].update(crop=[.12,.10,.85,.28])),
        ("wrong_figure_in_notes", w, lambda v: v["slides"][2]["notes"].update(backup="图 5 的背景事件更集中。")),
        ("swapped_sample_in_notes", p, lambda v: v["slides"][2]["notes"].update(backup="丙烯酸涂料的太阳反射率为 97.6%。")),
        ("swapped_sample_on_slide", p, lambda v: v["slides"][2]["blocks"][0]["lines"][0].update(text="丙烯酸涂料的太阳反射率为 97.6%")),
        ("correct_label_in_notes", p, lambda v: v["slides"][2]["notes"].update(backup="丙烯酸涂料的太阳反射率为 98.1%。")),
        ("unchanged_sample", p, lambda v: v["slides"][1]["blocks"].pop()),
        ("vector_figure", w, lambda v: v["slides"][2]["notes"].update(backup="图 4 展示检索结果。"))]
    result = {}
    for name, original, edit in trials:
        variant = copy.deepcopy(original)
        edit(variant)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            plan = Path(tmp)/"case.json"
            write(plan, variant)
            try:
                build(plan, Path(tmp)/"test")
            except ValueError as exc:
                result[name] = str(exc)
            else:
                result[name] = ""
    return result


def inspect(folder, plan, output):
    from sources import read, write
    deck = Presentation(output/"presentation.pptx")
    evidence = read(output/"evidence.json")
    starter = Presentation(folder/"starter.pptx")
    oral = []
    for slide, prior, row in zip(deck.slides, starter.slides, evidence["pages"], strict=True):
        assert slide.slide_layout.name == prior.slide_layout.name
        assert slide.shapes.title.text == row["claim"]
        assert slide.notes_slide.notes_text_frame.text == row["notes"]
        assert all(c["text"] in row["notes"] for c in row["note_claims"])
        def fixed(page):
            return [(s.name, s.text, s.left, s.top, s.width, s.height)
                    for s in page.shapes if s.name in ["section", "source", "page"]]
        assert len(fixed(slide)) == 3 and fixed(slide) == fixed(prior)
        assert not any(re.search("替换此处|在此处填写|本页标题", s.text)
                       for s in slide.shapes if s.has_text_frame)
        oral.append({"slide": row["slide"], "seconds": row["seconds"],
                     "spoken": "\n".join(c["text"] for c in row["note_claims"] if c["role"] != "backup")})
    assert sum(r["seconds"] for r in oral) == plan["duration_seconds"]
    path = output/"rehearsal.json"
    if not path.exists():
        # External extraction on the old version. The old builder did not provide this file.
        write(path, {"deck_sha256": evidence["deck_sha256"], "pages": oral})
    else:
        assert all(all(a[k] == b[k] for k in a)
                   for a, b in zip(oral, read(path)["pages"], strict=True))
    return {"pages": len(oral), "seconds": [r["seconds"] for r in oral],
            "images": sum(s.shape_type.name == "PICTURE" for page in deck.slides for s in page.shapes),
            "native_tables": sum(s.has_table for page in deck.slides for s in page.shapes)}


def worker(args):
    version = args.worker
    sys.path.insert(0, str((args.baseline if version == "old" else ROOT/"submission")/"scripts"))
    from deck import build
    from prepare import prepare
    from render import render
    from sources import digest, read, write
    work = args.out/version
    materials = args.out/"input"
    assert digest(args.papers/(STRESS+".pdf")) == STRESS_SHA
    report = {"captions": {}, "talks": {}}
    plans, originals = {}, {}
    for key, (number, *_) in CASES.items():
        folder = materials/key
        paper = args.papers/(number+".pdf")
        inputs = [paper] if key == "wave" else [paper, args.papers/(STRESS+".pdf")]
        # The third article gets its own indexing pass, with no effect on the talk.
        for i, path in enumerate(inputs):
            item = key if i == 0 else "stress"
            draft = work/"draft"/item
            blank = prepare(folder/"case.json", [path], folder/"starter.pptx", draft, fill=True)
            assert not any(s["title"]["text"] for s in blank["slides"])
            report["captions"][item] = recall(read(draft/"brief.json")["landmarks"]["s1"], item)
            if i == 0:
                originals[key] = (blank, paper)
    notes = read(ROOT/"tests/field_notes.json")
    for key, (blank, paper) in originals.items():
        plans[key] = apply_notes(copy.deepcopy(blank), paper, notes[key], False)
        adopted = apply_notes(blank, paper, notes[key], version == "new")
        target = work/key
        path = work/"draft"/key/"talk.json"
        write(path, adopted)
        build(path, target)
        report["talks"][key] = inspect(materials/key, adopted, target)
        if args.office:
            delivery = render(target, args.office)
            assert delivery["status"] == "render_checked", delivery["issues"]
            report["talks"][key]["office_version"] = delivery["office_version"]
    report["trials"] = faults(plans, work)
    write(work/"checks.json", report)
    print(version, report["captions"], "blocked", [k for k,v in report["trials"].items() if v], flush=True)
    controls = {"clean_cool", "clean_wave", "correct_label_in_notes", "vector_figure"}
    assert not any(report["trials"][k] for k in controls)
    if version == "new":
        assert all(not c["missing"] for c in report["captions"].values())
        assert all(v for k,v in report["trials"].items() if k not in controls)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True, help="af5d76d submission directory")
    parser.add_argument("--papers", type=Path, required=True, help="PDF files named by arXiv ID")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--office", help="path to soffice")
    parser.add_argument("--worker", choices=("old", "new"))
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.baseline = args.baseline.resolve()
    args.papers = args.papers.resolve()
    if args.worker:
        worker(args)
    else:
        args.out.mkdir(parents=True)
        for key in CASES:
            fixtures(key, args.out/"input"/key)
        for name in ("old", "new"):
            subprocess.run([sys.executable, "-B", __file__, *sys.argv[1:], "--worker", name], check=True)
