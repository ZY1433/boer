"""Independent source pages and swapped facts, without a stored answer deck."""
import sys
import tempfile
import unittest
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"submission"/"scripts"))
from sources import check_claim, checked_evidence, digest
from reading import guide


class Reading(unittest.TestCase):
    def test_chart_label_merged_with_caption_and_explicit_scope(self):
        with tempfile.TemporaryDirectory() as work:
            f = Path(work)/"study.pdf"
            with fitz.open() as doc:
                page = doc.new_page()
                page.insert_text((44, 64), "Sensor output (volts)\nFigure 5: The signal recorded after heating.")
                page.insert_text((44, 148), "The analysis is shown in\nTable I. Here we focus on the second row.")
                page.insert_text((44, 210), "Prior et al. (2018) reduced energy consumption by 71%.")
                page.insert_text((44, 280), "We reduced sample size by 3x from 45 MB to 15 MB.")
                page.insert_text((44, 330), "PAPER AUTHORS\nsomeone@example.org\nABSTRACT")
                page.insert_text((44, 400), "The prototype has not yet been evaluated with other sensors.")
                doc.save(f)
            result = guide(f, "s1")
            self.assertEqual([e["label"] for e in result["exhibits"]], ["Fig. 5"])
            self.assertTrue(result["exhibits"][0]["quote"].startswith("Figure 5:"))
            self.assertIn("not yet", result["passages"]["scope"][0]["quote"])
            self.assertTrue(result["passages"]["result"][0]["quote"].startswith("We reduced"))
            self.assertNotIn("someone@", str(result))
            self.assertNotIn("Prior et al", str(result))

    def test_real_image_region_and_mismatched_label(self):
        with tempfile.TemporaryDirectory() as work:
            base = Path(work)
            f = base/"study.pdf"
            with fitz.open() as doc:
                page = doc.new_page(width=400, height=500)
                page.insert_text((36, 46), "Not the figure: results on another test.")
                pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 300, 150), 0)
                pix.clear_with(150)
                pix.set_rect(fitz.IRect(8,10,120,90), (80, 110, 160))
                page.insert_image(fitz.Rect(40, 90, 340, 240), pixmap=pix)
                page.insert_text((40, 255), "Figure 3. Size distribution of a separate sample.")
                doc.save(f)
            fig = guide(f, "src")["exhibits"][0]
            plan = {"sources": {"src": {"path": f.name, "sha256": digest(f)}}, "evidence": {"fig": fig}}
            def inspect():
                return checked_evidence(plan, base)[1]["fig"]["visual_check"]["status"]
            self.assertEqual(inspect(), "matched")
            fig["label"] = "图 9"
            with self.assertRaisesRegex(ValueError, "contradicts quoted"):
                inspect()
            fig.update(label="Fig. 3", crop=[.1,.2,.4,.4])
            self.assertEqual(inspect(), "review")
            fig.update(crop=[.03,.01,.90,.15])
            with self.assertRaisesRegex(ValueError, "crop misses"):
                inspect()

    def test_dimension_and_figure_references(self):
        entries = {"a": {"label": "Fig. 3", "quote": "Figure 3. Measured 117 W/m2 at noon."},
                   "b": {"label": "Fig. 2", "quote": "Figure 2. Setup details."}}
        def verify(text):
            return check_claim({"text": text, "refs": ["a"]}, entries)
        for label in ("图 3", "Fig. 3", "Figure 3"):
            verify(label+" 显示 117 W/m²")
            verify(label+" 显示 117 W/m^2")
        for unit in ("W/m", "W/m³", "W"):
            with self.assertRaisesRegex(ValueError, "number/unit"):
                verify(f"图 3 显示 117 {unit}")
        with self.assertRaisesRegex(ValueError, "exhibit labels"):
            verify("错误引用图 2")


if __name__ == "__main__":
    unittest.main()
