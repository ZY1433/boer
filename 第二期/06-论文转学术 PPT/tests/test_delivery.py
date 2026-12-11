"""Run against fresh synthetic materials. Set SOFFICE to include the actual export."""
import copy
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import fitz
from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"submission"/name) for name in ("scripts", "examples")]
from deck import build
from make_example import generate
from render import inspect_pdf, render
from result import install
from sources import checked_evidence, digest, index, read, write


class Delivery(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.src = self.work/"src"
        self.out = self.work/"output"
        self.revision = self.out/"v1"
        generate(self.src)
        self.path = self.src/"plan.json"
        self.plan = read(self.path)

    def make(self):
        write(self.path, self.plan)
        build(self.path, self.revision)

    def test_template_notes_and_editable_objects(self):
        self.make()
        deck = Presentation(self.revision/"presentation.pptx")
        self.assertEqual(len(deck.slides), 3)
        self.assertEqual(deck.slides[1].slide_layout.name, "Lab paired evidence")
        self.assertEqual(deck.slides[1].shapes.title.placeholder_format.idx, 0)
        self.assertTrue(any(s.shape_type.name == "PICTURE" for s in deck.slides[1].shapes))
        self.assertIn("PDF page 2", deck.slides[1].notes_slide.notes_text_frame.text)
        table = next(s.table for s in deck.slides[2].shapes if s.has_table)
        self.assertEqual(table.cell(2, 1).text, "12 ms")
        self.assertEqual(index(self.src/"timing-note.pdf")["unit"], "PDF page")
        with self.assertRaisesRegex(ValueError, "empty revision"):
            self.make()

    def test_wrong_page_unit_hash_time_and_crop(self):
        mutations = [
            (lambda p: p["evidence"]["result"].update(at=1), "quote absent"),
            (lambda p: p["slides"][1]["title"].update(text="Error fell to 12 s"), "number/unit"),
            (lambda p: p["sources"]["paper"].update(sha256="wrong"), "hash differs"),
            (lambda p: p.update(duration_seconds=88), "speaking times"),
            (lambda p: p["evidence"]["figure"].update(crop=[0, 0, 1.1, 0.4]), "invalid normalized"),
        ]
        for change, msg in mutations:
            with self.subTest(msg):
                plan = copy.deepcopy(self.plan)
                change(plan)
                write(self.path, plan)
                with self.assertRaisesRegex(ValueError, msg):
                    build(self.path, self.revision)
                self.assertFalse((self.revision/"presentation.pptx").exists())

    def test_record_and_column_match(self):
        path = self.src/"记录.csv"
        path.write_text('组别,延时,量程\n"乙,对照",12 ms,18 ms\n', encoding="utf-8")
        plan = {"sources": {"原表": {"path": path.name, "sha256": digest(path)}},
                "evidence": {"数值": {"source": "原表", "at": 2, "column": "延时", "quote": "12 ms"}}}
        _, entries = checked_evidence(plan, self.src)
        self.assertEqual(entries["数值"]["check"], "source cell verified")
        plan["evidence"]["数值"]["quote"] = "18 ms"
        with self.assertRaisesRegex(ValueError, "value differs"):
            checked_evidence(plan, self.src)

    def test_pdf_cell_checks_the_actual_region(self):
        path = self.src/"timing-note.pdf"
        with fitz.open(path) as doc:
            page = doc[1]
            box = page.search_for("18 ms")[-1] + (-1, -1, 1, 1)
            width, height = page.rect.width, page.rect.height
        self.plan["evidence"]["initial"] = {"label": "Fig. 1 Before", "source": "paper", "at": 2,
            "quote": "18 ms", "cell_box": [box.x0/width, box.y0/height, box.x1/width, box.y1/height]}
        _, refs = checked_evidence(self.plan, self.src)
        self.assertEqual(refs["initial"]["check"], "PDF cell verified")
        self.plan["evidence"]["initial"]["quote"] = "12 ms"
        with self.assertRaisesRegex(ValueError, "PDF cell"):
            checked_evidence(self.plan, self.src)

    def test_revision_reads_cited_ranges_and_inspect_still_reads_full_paper(self):
        path = self.src/"three-pages.pdf"
        with fitz.open() as doc:
            for sentence in ("Background only", "Start of result", "Continuation of result"):
                doc.new_page().insert_text((55, 80), sentence)
            doc.save(path)
        plan = {"sources": {"s": {"path": path.name, "sha256": digest(path)}}, "evidence": {
            "r": {"source": "s", "at": 2, "through": 3, "quote": "Start of result Continuation of result"}}}
        sources, entries = checked_evidence(plan, self.src)
        self.assertEqual(sources["s"]["units"][0], "")
        self.assertEqual(entries["r"]["through"], 3)
        self.assertIn("Background only", index(path)["units"][0])
        plan["evidence"]["r"]["at"] = 3
        with self.assertRaisesRegex(ValueError, "quote absent"):
            checked_evidence(plan, self.src)

    def test_signed_line_missing_reading_and_unit(self):
        readings = self.src/"offset.csv"
        readings.write_text("group,offset\nA,-1.5 mV\nB,NA\nC,0 mV\n", encoding="utf8")
        self.plan["sources"]["offset"] = {"path": readings.name, "sha256": digest(readings)}
        ids = ["a", "b", "c"]
        for pos, (key, quote) in enumerate(zip(ids, ["-1.5 mV", "NA", "0 mV"]), 2):
            self.plan["evidence"][key] = {"label": key, "source": "offset", "at": pos,
                                         "column": "offset", "quote": quote}
        points = [{"ref": k, "value": v} for k, v in zip(ids, [-1.5, None, 0])]
        plot = {"kind": "chart", "slot": 2, "type": "line", "unit": "mV", "categories": list("ABC"),
                "series": [{"name": "Offset", "points": points}]}
        self.plan["slides"][1]["blocks"][1] = plot
        self.make()
        deck = Presentation(self.revision/"presentation.pptx")
        chart = next(s.chart for s in deck.slides[1].shapes if s.has_chart)
        self.assertEqual(tuple(chart.series[0].values), (-1.5, None, 0))
        self.revision = self.out/"v2"
        plot["unit"] = "V"
        with self.assertRaisesRegex(ValueError, "source unit"):
            self.make()
        plot["unit"] = "mV"
        points[0]["ref"] = "c"
        with self.assertRaisesRegex(ValueError, "differs from source cell"):
            self.make()

    def test_fill_keeps_starter_objects_and_reports_missing_office(self):
        starter_path = self.src/"lab-template.pptx"
        starter = Presentation(starter_path)
        badge = starter.slides[0].shapes.add_textbox(100000, 5600000, 1700000, 230000)
        badge.text = "Lab series"
        starter.save(starter_path)
        self.plan["mode"] = "fill"
        self.plan["template"]["sha256"] = digest(starter_path)
        self.plan["slides"] = [self.plan["slides"][1]]
        self.plan.update(slide_count=1, duration_seconds=45)
        self.make()
        deck = Presentation(self.revision/"presentation.pptx")
        self.assertIn("Lab series", [s.text for s in deck.slides[0].shapes if s.has_text_frame])
        report = render(self.revision, None)
        self.assertEqual(report["status"], "partial")
        self.assertFalse((self.revision/"presentation.pdf").exists())

    def test_result_contract(self):
        self.out.mkdir()
        case = self.src/"case.json"
        final = self.work/"final.json"
        draft = {"case_id": "synthetic-timing", "status": "partial", "main_result": {},
                 "sources": [], "uncertainty": ["Pending export"]}
        write(final, draft)
        install(case, final, self.out, [])
        self.assertEqual(read(self.out/"result.json"), draft)
        del draft["sources"]
        write(final, draft)
        with self.assertRaisesRegex(ValueError, "Missing original"):
            install(case, final, self.out, [])

    @unittest.skipUnless(os.getenv("SOFFICE") or shutil.which("soffice"), "Office renderer unavailable")
    def test_export_regions_and_swapped_cell_values(self):
        self.make()
        report = render(self.revision, os.getenv("SOFFICE") or shutil.which("soffice"))
        self.assertEqual(report["status"], "render_checked", report["issues"])
        self.assertEqual(len(report["pages"]), 3)
        mapping = read(self.revision/"evidence.json")
        pdf = self.revision/"presentation.pdf"
        # Simulate a rendering regression where both data cells are present but transposed.
        changed = self.work/"changed.pdf"
        with fitz.open(pdf) as doc:
            page = doc[2]
            for before in ["18 ms", "12 ms"]:
                for rect in page.search_for(before):
                    page.add_redact_annot(rect)
            page.apply_redactions()
            cells = mapping["pages"][2]["objects"][2]["cells"]
            for cell in cells:
                if cell["row"] > 1 and cell["column"] == 2:
                    x, y, w, h = cell["box_pt"]
                    page.insert_text((x+4, y+h/2), "12 ms" if cell["row"] == 2 else "18 ms")
            doc.save(changed)
        bad = inspect_pdf(changed, mapping, self.work/"wrong-previews")
        self.assertTrue(any("cell (2, 2)" in msg for msg in bad["issues"]))
        self.assertTrue(any("cell (3, 2)" in msg for msg in bad["issues"]))
        draft = {"case_id": "synthetic-timing", "status": "complete", "sources": ["v1/evidence.json"],
                 "uncertainty": self.plan["uncertainty"], "main_result": {"deck": "v1/presentation.pptx"}}
        draft_path = self.work/"final.json"
        write(draft_path, draft)
        files = ["v1/presentation.pptx", "v1/presentation.pdf"]
        install(self.src/"case.json", draft_path, self.out, files)
        shutil.copyfile(changed, pdf)
        with self.assertRaisesRegex(ValueError, "changed after verification"):
            install(self.src/"case.json", draft_path, self.out, files)


if __name__ == "__main__":
    unittest.main()
