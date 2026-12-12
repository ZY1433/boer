"""Adversarial plans must not become polished but contradictory presentations."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"submission"/name) for name in ("scripts", "examples")]
from claims import check_group_trend, check_sample_facts, validate_comparisons
from deck import build
from make_example import generate
from sources import read, write


class Claims(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        generate(self.work)
        self.plan = read(self.work/"plan.json")

    def make(self, p):
        path = self.work/"test.json"
        write(path, p)
        build(path, self.work/"deck")

    def test_pre_render_mutations(self):
        def swap_cells(p):
            rows = p["slides"][2]["blocks"][1]["rows"]
            rows[1][1], rows[2][1] = rows[2][1], rows[1][1]

        for mutate, message in [
            (lambda p: p["slides"][1]["title"].update(text="Median error rose from 12 ms to 18 ms"), "reversed"),
            (lambda p: p["slides"][1]["title"].update(text="中位误差从18 ms升至12 ms"), "contradicts"),
            (lambda p: p["evidence"]["result"].update(quote="2 ms after alignment."), "quote absent"),
            (swap_cells, "table .*Before"),
            (lambda p: p["slides"][1].update(notes="Median reached 120 ms in 40 sensors."), "notes: .*number/unit"),
            (lambda p: p["slides"][1].update(notes=p["slides"][1]["blocks"][0]["lines"][0]["text"]), "repeat"),
            (lambda p: p["evidence"]["figure"].update(crop=[.075,.65,.68,.85]), "blank"),
        ]:
            with self.subTest(message):
                plan = copy.deepcopy(self.plan)
                mutate(plan)
                with self.assertRaisesRegex(ValueError, message):
                    self.make(plan)
                self.assertFalse((self.work/"deck"/"presentation.pptx").exists())

    def test_note_only_source_and_page_cue(self):
        self.plan["slides"][1]["notes"] = {
            "emphasis": "Compare the values on slide 2, from 18 ms to 12 ms.",
            "backup": {"text": "Only one sensor at room temperature was tested.", "refs": ["scope"]},
            "transition": "How far can we generalize?"}
        self.make(self.plan)
        page = read(self.work/"deck"/"evidence.json")["pages"][1]
        self.assertIn("scope", page["evidence"])
        self.assertIn("Scope", page["notes"])
        self.assertEqual(page["note_claims"][1]["refs"], ["scope"])

    def test_explicit_comparison_direction_unit_and_coverage(self):
        refs = {"cold": {"quote": "−2 mV"}, "warm": {"quote": "0 mV"}}
        pair = {"before": "cold", "after": "warm", "direction": "increase"}
        claim = {"text": "信号上升", "refs": list(refs), "comparisons": [pair]}
        self.assertEqual(validate_comparisons(claim, refs)[0]["values"], ["-2mV", "0mV"])
        with self.assertRaisesRegex(ValueError, "conflicts"):
            validate_comparisons({**claim, "text": "信号下降"}, refs)
        with self.assertRaisesRegex(ValueError, "needs both"):
            validate_comparisons({**claim, "refs": ["cold"]}, refs)
        refs["warm"]["quote"] = "0 V"
        with self.assertRaisesRegex(ValueError, "matching units"):
            validate_comparisons(claim, refs)

    def test_mixed_trend(self):
        block = {"kind": "chart", "categories": ["A", "B"],
                 "series": [{"points": [{"value": a}, {"value": b}]} for a,b in [(3, 7), (4, 5)]]}
        for title in ("加深网络使两种模型的错误率都下降", "Both error rates fell"):
            with self.assertRaisesRegex(ValueError, "mixed change"):
                check_group_trend({"text": title}, block)
        for title in ("两组的变化方向相反", "两组并非都下降", "Both rates did not increase"):
            check_group_trend({"text": title}, block)

    def test_table_value_belongs_to_another_sample(self):
        table = self.plan["slides"][2]
        wrong = {"role": "backup", "text": "The result after alignment was 18 ms."}
        with self.assertRaisesRegex(ValueError, "sample mismatch"):
            check_sample_facts(table, [wrong])
        for text in ("After alignment the error was 12 ms.", "After was not 18 ms.",
                     "Before 18 ms, after 12 ms.", "After was lower than the baseline of 18 ms."):
            check_sample_facts(table, [{"text": text}])
        table["blocks"][1]["rows"][2][1]["text"] = "18 ms"
        check_sample_facts(table, [wrong])


if __name__ == "__main__":
    unittest.main()
