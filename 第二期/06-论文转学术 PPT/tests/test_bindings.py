"""Axis labels must remain bound to their original cells, not their numeric values."""
from pathlib import Path
import sys
import tempfile
import unittest

import fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"submission"/"scripts"))
from bindings import audit_grid
from sources import checked_evidence, digest, locate_cells, quote_present


class Bindings(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        path = self.root/"study.pdf"
        refs = {}
        with fitz.open() as doc:
            page = doc.new_page(width=400, height=300)
            for x, label in [(130, "Dry"), (225, "Wet")]:
                page.insert_text((x, 60), label)
            for y, group, values in [(82, "Group A", ["12", "12"]), (105, "Group B", ["14", "10"])]:
                page.insert_text((40, y), group)
                for x, col, val in zip([130, 225], ["d", "w"], values):
                    page.insert_text((x, y), val)
                    refs[group[-1]+col] = {"source": "s", "at": 1, "label": "Table 1", "quote": val,
                        "cell_box": [(x-1)/400, (y-12)/300, (x+16)/400, (y+4)/300]}
            doc.save(path)
        self.sources, self.refs = checked_evidence({"sources": {"s": {"path": path.name, "sha256": digest(path)}},
                                                    "evidence": refs}, self.root)
        self.block = {"kind": "chart", "categories": ["Dry", "Wet"],
                      "series": [{"name": "Group "+label, "points": [{"ref": label+c} for c in "dw"]}
                                 for label in "AB"]}

    def check(self, block):
        return audit_grid(block, self.refs, self.sources)

    def test_locate_returns_both_duplicate_cells_and_no_guess(self):
        path = self.root/"study.pdf"
        hits = locate_cells(path, 1, ["12", "13"])
        self.assertEqual(len(hits["12"]), 2)
        self.assertEqual(hits["13"], [])
        self.assertIn("Group A", hits["12"][0]["row_hint"])
        self.assertLess(hits["12"][0]["cell_box"][0], hits["12"][1]["cell_box"][0])
        refs = {str(i): {**cell, "source": "s"} for i,cell in enumerate(hits["12"])}
        checked_evidence({"sources": {"s": {"path": path.name, "sha256": digest(path)}},
                          "evidence": refs}, self.root)

    def test_pdf_column_order_is_page_scoped(self):
        path = self.root/"columns.pdf"
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((50, 80), "This continues\nin the same column.")
            page.insert_text((310, 80), "Unrelated\ncontent.")
            doc.new_page().insert_text((45, 45), "other page")
            doc.save(path)
        plan = {"sources": {"s": {"path": path.name, "sha256": digest(path)}},
                "evidence": {"q": {"source": "s", "at": 1, "quote": "continues in the same column."}}}
        checked_evidence(plan, self.root)
        plan["evidence"]["q"]["at"] = 2
        with self.assertRaisesRegex(ValueError, "quote absent"):
            checked_evidence(plan, self.root)
        self.assertTrue(quote_present("12", "18 12 19"))
        self.assertFalse(quote_present("12", "18 12.3 19"))
        self.assertFalse(quote_present("12", "18 -12 19"))

    def test_repeated_values_and_transposed_order(self):
        self.assertEqual([x["status"] for x in self.check(self.block)], ["matched"]*4)
        self.block["series"][0]["points"].reverse()
        with self.assertRaisesRegex(ValueError, "axis mismatch"):
            self.check(self.block)
        self.block["series"][1]["points"].reverse()
        self.block["categories"].reverse()
        self.block["series"].reverse()
        self.assertEqual([x["status"] for x in self.check(self.block)], ["matched"]*4)

    def test_table_labels_translated_or_unknown(self):
        def row(label, *keys):
            return [{"text": label}] + [{"refs": [key]} for key in keys]
        table = {"kind": "table", "rows": [[{"text": t} for t in ["单位", "干燥", "潮湿"]],
                                         row("Group A", "Ad", "Aw"), row("Group B", "Bd", "Bw")]}
        self.assertTrue(all(e["status"] == "review" for e in self.check(table)))
        table["source_labels"] = {"干燥": "Dry", "潮湿": "Wet"}
        self.assertTrue(all(e["status"] == "matched" for e in self.check(table)))
        table["rows"][1][0]["text"] = "Group B"
        table["rows"][2][0]["text"] = "Group A"
        with self.assertRaisesRegex(ValueError, "axis mismatch"):
            self.check(table)

    def test_csv_rows_as_categories(self):
        csv = self.root/"data.csv"
        csv.write_text("run,group,count\n1,Arm A,2\n2,Arm B,2\n", encoding="utf8")
        self.sources, self.refs = checked_evidence({"sources": {"s": {"path": csv.name, "sha256": digest(csv)}},
            "evidence": {k: {"source": "s", "at": i, "column": "count", "quote": "2"} for i,k in enumerate("ab",2)}},self.root)
        chart = {"kind": "chart", "categories": ["Arm A", "Arm B"], "row_key": "group",
                 "series": [{"name": "Count", "points": [{"ref": "a"}, {"ref": "b"}]}]}
        self.assertTrue(all(e["status"] == "matched" for e in self.check(chart)))
        chart["categories"].reverse()
        with self.assertRaisesRegex(ValueError, "axis mismatch"):
            self.check(chart)


if __name__ == "__main__":
    unittest.main()
