"""Synthetic original deck, target template, independent source note and adaptation plan."""
import argparse
import sys
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.oxml import parse_xml
from pptx.util import Inches, Pt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import digest, write


def generate(folder):
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError("choose an empty example folder")
    note = folder/"bench.txt"
    note.write_text("A paired fixture test compares timing on one sensor.\n"
                    "Figure 1. Median timing error: Before 18 ms, After 12 ms. Whiskers show a fixed 2 ms instrument tolerance.\n"
                    "Table 1. Only one sensor at room temperature was tested.\n", encoding="utf-8")
    old = Presentation()
    pg = old.slides.add_slide(old.slide_layouts[5])
    pg.shapes.title.text = "Fixture test"
    data = CategoryChartData()
    data.categories = ["Before", "After"]
    data.add_series("Median error (ms)", [18, 12])
    chart = pg.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(2), Inches(5), Inches(3), data)
    chart.chart.has_title = True
    chart.chart.chart_title.text_frame.text = "Median error (ms)"
    series = chart.chart._chartSpace.xpath(".//c:ser")[0]
    series.insert(list(series).index(series.xpath("./c:cat")[0]), parse_xml(
        '<c:errBars xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart">'
        '<c:errDir val="y"/><c:errBarType val="both"/><c:errValType val="fixedVal"/><c:val val="2"/></c:errBars>'))
    pg.notes_slide.notes_text_frame.text = "The whiskers show instrument tolerance."
    limit = old.slides.add_slide(old.slide_layouts[5])
    limit.shapes.title.text = "Scope"
    frame = limit.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(5), Inches(1.8))
    tab = frame.table
    tab.cell(0, 0).merge(tab.cell(0, 1))
    for r, c, label in [(0, 0, "Table 1. Test scope"), (1, 0, "One sensor"), (1, 1, "Room temperature")]:
        tab.cell(r, c).text = label
        tab.cell(r, c).text_frame.paragraphs[0].font.size = Pt(20)
    old.save(folder/"original.pptx")
    target = Presentation()
    target.slide_width = Inches(12)
    layout = target.slide_layouts[3]
    layout.name = "Lab / evidence beside interpretation"
    for idx, x, width in [(0, .5, 11), (1, .55, 4), (2, 4.95, 6.5)]:
        holder = layout.placeholders.get(idx=idx)
        top, height = holder.top, holder.height
        holder.left, holder.width = Inches(x), Inches(width)
        holder.top, holder.height = top, height
    target.slides.add_slide(layout).shapes.title.text = "Template demonstration"
    target.save(folder/"target.pptx")

    def file(name):
        return {"path": name, "sha256": digest(folder/name)}

    def page(number, heading, sentence, ref, shape, seconds, notes):
        return {"layout": [0, 3], "seconds": seconds, "notes": notes, "keep_notes_from": [number],
                "title": {"slot": 0, "origin": [number, 2], "change_reason": "Replace topic label with sourced conclusion",
                          "text": heading, "refs": [ref], "pt": 32},
                "blocks": [{"kind": "text", "slot": 1, "pt": 22, "lines": [{"text": sentence, "refs": [ref]}]},
                           {"kind": "native", "slot": 2, "origin": [number, shape.shape_id], "refs": [ref]}]}

    quotes = note.read_text(encoding="utf-8").splitlines()
    plan = {"case_id": "synthetic-transfer", "audience": "instrument team", "slide_count": 2, "duration_seconds": 60,
            "template": file("target.pptx"), "starting_deck": file("original.pptx"),
            "sources": {"bench": file("bench.txt")}, "evidence": {
                k: {"source": "bench", "at": i, "quote": quotes[i-1], "label": label}
                for k, i, label in [("setting", 1, "Design"), ("result", 2, "Figure 1"), ("scope", 3, "Table 1")]},
            "uncertainty": ["Repeatability across other sensors is unknown."],
            "changes": ["Apply the lab layout to both original slides and preserve the chart workbook and merged table."],
            "slides": [page(1, "Median timing error fell from 18 ms to 12 ms",
                           "Figure 1. Whiskers show the fixed 2 ms instrument tolerance.", "result", chart, 35,
                           "The paired fixture test reads the same sensor twice. Read the two bars against the tolerance marks."),
                       page(2, "The test covers one sensor", "Table 1 limits this result to room temperature.",
                            "scope", frame, 25, "Testing other sensors or temperatures would require additional measurements.")]}
    plan["slides"][0]["blocks"][1]["render_labels"] = ["Before", "After", "Median error (ms)"]
    plan["slides"][0]["speaking_refs"] = ["setting", "result"]
    write(folder/"plan.json", plan)
    write(folder/"case.json", {"case_id": plan["case_id"], "output_contract": {
        "required_fields": ["status", "main_result", "sources", "uncertainty", "changes"]}})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    generate(cli.parse_args().folder)
