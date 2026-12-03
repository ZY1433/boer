"""Self-authored polarity regressions; no external model or platform calls."""
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
import unittest
import uuid

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "submission" / "scripts" / "translate.py"
sys.path.insert(0, str(SCRIPT.parent))
from quality import review_translation
RUN = ROOT / "tests" / "quality-runs" / ("v12-" + datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6])


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


class QualityV12Tests(unittest.TestCase):
    def setUp(self):
        self.root = RUN / self._testMethodName
        self.root.mkdir(parents=True)
        self.work = self.root / "work"
        self.output = self.root / "output"

    def cli(self, stage, *args):
        proc = subprocess.run([sys.executable, "-X", "utf8", "-B", str(SCRIPT), stage, "--work", str(self.work), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8")
        with (self.root / (stage + ".log")).open("a", encoding="utf-8") as stream:
            stream.write(proc.stdout + proc.stderr)
        return proc

    def prepare(self, source, target_language="zh-CN"):
        self.source = source
        (self.root / "paper.txt").write_text(source, encoding="utf-8")
        (self.root / "task.md").write_text("Translate all text into " + target_language, encoding="utf-8")
        write(self.root / "case.json", {"case_id": self._testMethodName, "materials": ["paper.txt"],
              "output_contract": {"fields": ["case_id", "status", "bilingual", "uncertainty"]}})
        proc = self.cli("prepare", "--case", self.root / "case.json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        proc = self.cli("pack", "--target", target_language)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.packet = read(self.work / "packet.json")
        write(self.work / "review.json", {"scope": "Full self-authored example", "layout_verified": True,
                                         "resolved_issues": [], "changes": []})

    def assemble(self, target, alignment=None):
        segment = self.packet["segments"][0]
        protected = target
        for mark in segment["protection"]:
            protected = protected.replace(mark["target"], mark["token"], 1)
        write(self.root / "translations.json", {"fingerprint": self.packet["fingerprint"], "translations": [{
            "id": segment["id"], "source_hash": segment["source_hash"], "target": protected,
            "basis": "Controlled test fixture for polarity preservation, not a claim about model quality.",
            "review": {key: "verified" for key in ("negation", "conditions", "causality", "referents", "numbers_units", "formula_citations", "coverage")},
            "uncertainty": [], "sentence_alignment": alignment or [{"source_quote": self.source, "target_quote": target}]
        }]})
        proc = self.cli("assemble", "--translation", self.root / "translations.json", "--output", self.output)
        audit = read(self.output / "audit.json")
        return proc, audit

    def test_significance_negation_flip_is_flagged_then_corrected(self):
        self.prepare("The response was not statistically significant at 5 mg.")
        proc, audit = self.assemble("在 5 mg 时，该反应具有统计学显著性。")
        write(self.root / "before-correction.json", audit)
        self.assertEqual(audit["status"], "partial")
        self.assertEqual(proc.returncode, 2)
        row = audit["bilingual"][0]
        self.assertEqual(row["status"], "needs_review")
        issue = next(x for x in row["uncertainty"] if x.get("code") == "significance_negation_suspect")
        self.assertIn("not statistically significant", issue["source_quote"])
        self.assertEqual(issue["alignment_index"], 1)
        self.assertTrue(issue["suggestion"])
        proc, repaired = self.assemble("在 5 mg 时，该反应未达到统计学显著性。")
        self.assertEqual(repaired["status"], "success", proc.stdout + proc.stderr)
        self.assertEqual(proc.returncode, 0)
        self.assertTrue(repaired["revision_history"])

    def test_no_significant_difference_is_not_positive_evidence(self):
        self.prepare("No statistically significant difference was observed.")
        proc, audit = self.assemble("观察到了具有统计学意义的差异。")
        self.assertEqual(audit["status"], "partial", proc.stdout + proc.stderr)
        self.assertEqual(audit["bilingual"][0]["status"], "needs_review")

    def test_unrelated_sentence_negation_does_not_mask_flip(self):
        self.prepare("The effect was not significant. The model was not calibrated.")
        proc, audit = self.assemble("该效应显著。模型未经校准。", [
            {"source_quote": "The effect was not significant.", "target_quote": "该效应显著。"},
            {"source_quote": "The model was not calibrated.", "target_quote": "模型未经校准。"}])
        self.assertEqual(audit["status"], "partial", proc.stdout + proc.stderr)
        self.assertTrue(any(x.get("alignment_index") == 1 for x in audit["bilingual"][0]["uncertainty"]))

    def test_not_only_is_not_a_negative_significance_statement(self):
        self.prepare("The response was not only statistically significant but also robust.")
        proc, audit = self.assemble("该反应既具有统计学显著性，也很稳健。")
        self.assertEqual(audit["status"], "success", proc.stdout + proc.stderr)

    def test_common_negative_renderings_are_accepted(self):
        self.prepare("No significant difference was observed.")
        for target in ("未观察到显著差异。", "差异没有统计学意义。", "差异尚未达到显著水平。", "兩組之間無顯著差異。"):
            with self.subTest(target=target):
                proc, audit = self.assemble(target)
                self.assertEqual(audit["status"], "success", proc.stdout + proc.stderr)

    def test_positive_not_only_idiom_does_not_suppress_warning(self):
        self.prepare("The response was not significant.")
        proc, audit = self.assemble("该反应不仅显著，而且可靠。")
        self.assertEqual(audit["status"], "partial", proc.stdout + proc.stderr)

    def test_non_chinese_target_is_outside_rule_scope(self):
        self.prepare("The effect was not significant.", "de")
        proc, audit = self.assemble("Der Effekt war nicht signifikant.")
        self.assertEqual(audit["status"], "success", proc.stdout + proc.stderr)

    def test_literal_code_label_is_not_a_statistical_claim(self):
        self.prepare("The output label is `not significant`.")
        proc, audit = self.assemble("输出标签为 `not significant`。")
        self.assertEqual(audit["status"], "success", proc.stdout + proc.stderr)

    def test_same_sentence_group_negation_swap_then_corrected(self):
        self.prepare("Group A was statistically significant, whereas group B was not statistically significant.")
        proc, audit = self.assemble("A组不具有统计学显著性，而B组具有统计学显著性。")
        write(self.root / "group-swap-before-correction.json", audit)
        self.assertEqual(audit["status"], "partial", proc.stdout + proc.stderr)
        self.assertEqual(audit["bilingual"][0]["status"], "needs_review")
        issues = [x for x in audit["bilingual"][0]["uncertainty"] if x.get("code") == "group_significance_polarity_suspect"]
        self.assertEqual({x["group_id"] for x in issues}, {"A", "B"})
        self.assertTrue(all(x["source_clause"] and x["target_clause"] for x in issues))
        proc, audit = self.assemble("B组未达到统计学显著性，而A组具有统计学显著性。")
        self.assertEqual(audit["status"], "success", proc.stdout + proc.stderr)
        self.assertTrue(audit["revision_history"])

    def group_warnings(self, source, target, language="zh-CN"):
        return review_translation([{"source_quote": source, "target_quote": target}], language)

    def test_group_mapping_accepts_reordering_and_equivalent_negative_forms(self):
        source = "Group A was statistically significant, whereas group B was not statistically significant."
        for target in ("A组差异有统计学意义，B组差异没有统计学意义。",
                       "B組未達到統計顯著性，而A組達到了統計顯著性。",
                       "B组未观察到显著差异，而A组观察到显著差异。",
                       "A组不仅显著，而且稳定；B组不显著。"):
            with self.subTest(target=target):
                self.assertEqual(self.group_warnings(source, target), [])

    def test_group_mapping_works_with_postposed_labels_in_other_discipline(self):
        source = "The spectral shift was statistically significant in sample A, but not significant in sample B."
        warnings = self.group_warnings(source, "样本A的光谱偏移不显著，但样本B的光谱偏移显著。")
        self.assertEqual({x.get("group_id") for x in warnings}, {"A", "B"})
        self.assertEqual(self.group_warnings(source, "样本B的光谱偏移不显著，但样本A的光谱偏移显著。"), [])

    def test_group_mapping_handles_explicit_negative_copula_ellipsis(self):
        source = "Group A was statistically significant, whereas group B was not."
        warnings = self.group_warnings(source, "A组不显著，B组显著。")
        self.assertEqual({x.get("group_id") for x in warnings}, {"A", "B"})

    def test_repeated_same_group_local_claims_are_not_collapsed(self):
        source = "Group A was statistically significant at baseline, but group A was not statistically significant after adjustment."
        self.assertEqual(self.group_warnings(source, "A组基线时显著，但调整后A组不显著。"), [])

    def test_joint_comparison_does_not_assign_polarity_to_individual_groups(self):
        source = "The difference between group A and group B was not statistically significant."
        self.assertEqual(self.group_warnings(source, "A组和B组之间的差异没有统计学意义。"), [])

    def test_unmatched_or_ambiguous_group_labels_are_not_guessed(self):
        source = "Group A was statistically significant, whereas group B was not statistically significant."
        for target in ("甲组显著，乙组不显著。", "A组和B组相比不显著。", "A组可能显著，B组不显著。",
                       "A组的非吸烟者显示统计学显著性，B组未显示统计学显著性。"):
            with self.subTest(target=target):
                self.assertFalse(any(x["code"] == "group_significance_polarity_suspect" for x in self.group_warnings(source, target)))

    def test_non_statistical_significance_is_not_treated_as_a_group_test(self):
        source = "Group A has a significant role in the story, whereas group B has no significant role."
        self.assertEqual(self.group_warnings(source, "A组在故事中举足轻重，B组只是配角。"), [])

    def test_group_checker_does_not_claim_other_language_support(self):
        source = "Group A was statistically significant, whereas group B was not statistically significant."
        self.assertEqual(self.group_warnings(source, "Gruppe B war nicht signifikant, Gruppe A hingegen schon.", "de"), [])


if __name__ == "__main__":
    RUN.mkdir(parents=True)
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(QualityV12Tests))
    print("Quality v1.2 artifacts:", RUN)
    raise SystemExit(0 if result.wasSuccessful() else 1)
