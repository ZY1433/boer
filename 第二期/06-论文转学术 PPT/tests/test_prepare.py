"""Prepare from files, fill the author's fields, and validate against the original case."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"submission"/name) for name in ("scripts", "examples")]
from deck import build
from make_example import generate
from prepare import prepare
from reading import guide
from sources import read, write


class Prepare(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root/"source"
        generate(self.src)
        self.case = self.src/"case.json"
        self.template = self.src/"lab-template.pptx"
        self.paper = self.src/"timing-note.pdf"
        self.work = self.root/"work"
        case = read(self.case)
        case["constraints"] = {"slide_count": 3, "duration_minutes": 1.5, "audience": "lab engineers"}
        write(self.case, case)

    def generate(self, **kwargs):
        return prepare(self.case, [self.paper], self.template, self.work, **kwargs)

    def test_documented_cli(self):
        scripts = ROOT/"submission"/"scripts"
        subprocess.run([sys.executable, "-B", scripts/"prepare.py", self.paper, "--case", self.case,
                        "--template", self.template, "--out", self.work], check=True, capture_output=True)
        self.assertEqual(read(self.work/"plan.json")["case_id"], "synthetic-timing")
        subprocess.run([sys.executable, "-B", scripts/"deck.py", "locate", self.paper, "18", "12",
                        "--page", "2", "--out", self.work/"hits.json"], check=True, capture_output=True)
        self.assertEqual(len(read(self.work/"hits.json")["12"]), 2)

    def test_exhibits_and_limitations_are_linked_to_the_original(self):
        path = self.root/"two-column.pdf"
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((32,90), "Figure 2b. This is an inline panel reference.")
            page.insert_text((32,180), "We tested the device for 3 days. The result was 48%.")
            page.insert_text((320,180), "TABLE III. Device performance")
            page.insert_text((320,260), "FIG. 2. Validation on a second day.")
            page = doc.new_page()
            page.insert_text((40,45), "As shown in\nTable IV. This line continues a sentence.")
            page = doc.new_page()
            page.insert_text((40,60), "References")
            page.insert_text((40,100), "Using prior results, we achieved 78% accuracy.")
            doc.save(path)
        leads = guide(path, "s1")
        self.assertEqual([(item["label"], item["at"]) for item in leads["exhibits"]],
                         [("Table III", 1), ("Fig. 2", 1)])
        self.assertIn("3 days", leads["passages"]["scope"][0]["quote"])
        self.assertNotIn("78%", str(leads))
        self.assertNotIn("continues a sentence", str(leads["exhibits"]))
        self.assertTrue(all("crop" not in e for e in leads["exhibits"]))

    def test_draft_and_completed_outline(self):
        plan = self.generate()
        self.assertEqual([s["role"] for s in plan["slides"]], ["question", "result", "scope"])
        self.assertEqual(sum(s["seconds"] for s in plan["slides"]), 90)
        self.assertEqual(plan["slides"][1]["layout"], [0, 3])
        self.assertIn("Figure 1.", str(read(self.work/"brief.json")["landmarks"]["s1"]))
        self.assertEqual(len(read(self.work/"inventory.json")["sources"]["s1"]["units"]), 2)
        with self.assertRaisesRegex(ValueError, "empty working"):
            self.generate()
        with self.assertRaisesRegex(ValueError, "missing text"):
            build(self.work/"plan.json", self.root/"out")
        example = read(self.src/"plan.json")
        plan["evidence"] = {k: {**e, "source": "s1"} for k,e in example["evidence"].items()}
        for slide, filled in zip(plan["slides"], example["slides"]):
            slide.update(filled)
        write(self.work/"plan.json", plan)
        build(self.work/"plan.json", self.root/"out")
        outline = read(self.root/"out"/"outline.json")
        self.assertEqual(outline["pages"][1]["claim"], example["slides"][1]["title"]["text"])
        self.assertEqual(outline["pages"][2]["role"], "scope")
        plan["duration_seconds"] = 91
        plan["slides"][0]["seconds"] += 1
        write(self.work/"plan.json", plan)
        with self.assertRaisesRegex(ValueError, "duration_seconds differs"):
            build(self.work/"plan.json", self.root/"other")
        write(self.case, {**read(self.case), "case_id": "different"})
        with self.assertRaisesRegex(ValueError, "case_id"):
            build(self.work/"plan.json", self.root/"other")

    def test_upper_bound_and_existing_layout(self):
        write(self.case, {**read(self.case), "constraints": {"max_slides": 2, "duration_seconds": 60}})
        with self.assertRaisesRegex(ValueError, "max_slides"):
            self.generate(slides=3, audience="researchers")
        plan = self.generate(audience="researchers", fill=True)
        self.assertEqual(plan["slides"][0]["layout"], [0, 3])
        self.assertEqual(plan["mode"], "fill")
        self.assertEqual(plan["slide_count"], 1)

    def test_missing_or_conflicting_constraints(self):
        with self.assertRaisesRegex(ValueError, "audience differs"):
            self.generate(audience="other")
        write(self.case, {"case_id": "no-count", "output_contract": ["slides"]})
        with self.assertRaisesRegex(ValueError, "--slides"):
            self.generate()
        plan = self.generate(audience="students", slides=5, seconds=127)
        self.assertEqual(sum(s["seconds"] for s in plan["slides"]), 127)
        self.assertGreater(plan["slides"][2]["seconds"], plan["slides"][0]["seconds"])


if __name__ == "__main__":
    unittest.main()
