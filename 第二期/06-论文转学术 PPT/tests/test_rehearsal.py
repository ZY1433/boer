import sys
import tempfile
import unittest
from pathlib import Path

from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"submission"/p) for p in ("scripts","examples")]
from deck import build
from make_example import generate
from rehearse import rehearsal, revise, schedule
from sources import read, write


class Pacing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        generate(self.root)
        self.path = self.root/"plan.json"
        plan = read(self.path)
        plan["slides"][0]["notes"] = {"emphasis": "Explain the bench.", "transition": "Read the plot next.",
                                     "backup": "This comparison concerns one sensor only."}
        write(self.path, plan)
        self.out = self.root/"output"
        build(self.path,self.out)
        self.deck = Presentation(self.out/"presentation.pptx")
        self.mapping = read(self.out/"evidence.json")
        self.measured = {"deck_sha256": self.mapping["deck_sha256"], "pages": [
            {"slide": n, "speech_seconds": t} for n,t in enumerate([26, 25.1, 19],1)]}

    def test_separation_and_redistribution(self):
        page = read(self.out/"rehearsal.json")["pages"][0]
        self.assertNotIn("sensor only",page["spoken"])
        self.assertIn(page["spoken"],self.deck.slides[0].notes_slide.notes_text_frame.text)
        self.assertIn("sensor only",page["backup"][0])
        result = rehearsal(self.mapping, self.deck, self.measured)
        self.assertEqual(result["over_budget_pages"],[1])
        path = self.root/"reallocated.json"
        revise(result,self.mapping,self.path,path)
        plan = read(path)
        self.assertEqual(sum(s["seconds"] for s in plan["slides"]),90)
        self.assertEqual(read(self.path)["slides"][0]["seconds"],20)
        self.assertTrue(all(s["seconds"]>=m["speech_seconds"]+1.5
                            for s,m in zip(plan["slides"],self.measured["pages"])))

    def test_infeasible_or_stale_measurements(self):
        self.assertIsNone(schedule([20.2,10.2],31))
        self.measured["pages"][0]["speech_seconds"]=95
        result=rehearsal(self.mapping,self.deck,self.measured)
        with self.assertRaisesRegex(ValueError,"shorten"):
            revise(result,self.mapping,self.path,self.root/"other.json")
        self.measured["deck_sha256"]="wrong"
        with self.assertRaisesRegex(ValueError, "another deck"):
            rehearsal(self.mapping,self.deck,self.measured)
        self.deck.slides[1].notes_slide.notes_text_frame.text="new notes"
        with self.assertRaisesRegex(ValueError, "reopened"):
            rehearsal(self.mapping,self.deck)

    def test_measurement_and_plan_must_be_complete(self):
        self.measured["pages"].pop()
        with self.assertRaisesRegex(ValueError,"every slide"):
            rehearsal(self.mapping,self.deck,self.measured)
        write(self.path, {**read(self.path),"changes":["edited"]})
        with self.assertRaisesRegex(ValueError,"plan changed"):
            revise(rehearsal(self.mapping,self.deck),self.mapping,self.path,self.root/"new.json")


if __name__ == "__main__":
    unittest.main()
