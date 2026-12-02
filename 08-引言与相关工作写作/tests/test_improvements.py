"""Regression tests for actual forward-use failures, using synthetic inputs only."""
import copy
import shutil
import tempfile
import unittest
from pathlib import Path
from test_workflow import ROOT, w


class ImprovementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="intro-improve-")
        self.root = Path(self.temp.name)
        self.inputs, self.work, self.out = self.root / "input", self.root / "work", self.root / "out"
        shutil.copytree(ROOT / "examples/input", self.inputs)
        self.work.mkdir()
        self.ledger = w.read_json(ROOT / "examples/ledger.json")
        self.ledger_path = self.work / "ledger.json"

    def tearDown(self):
        self.temp.cleanup()

    def audit(self):
        return w.audit(self.ledger, self.inputs, self.work)

    def run_phase(self, phase):
        args = [phase, "--work", str(self.work), "--output", str(self.out)]
        if phase != "build":
            args += ["--case", str(self.inputs / "case.json")]
        if phase == "prepare":
            args += ["--task", str(self.inputs / "task.md")]
        else:
            args += ["--ledger", str(self.ledger_path), "--input-root", str(self.inputs)]
        if phase == "finalize":
            args += ["--native", str(ROOT / "examples/native-result.json")]
        return w.main(args)

    def prepare_review(self):
        w.save_json(self.ledger_path, self.ledger)
        self.assertEqual(self.run_phase("prepare"), 0)
        self.assertEqual(self.run_phase("build"), 0)
        review = w.read_json(self.work / "final-review-template.json")
        review.update(semantic_verified=True, language_format_verified=True,
                      reviewer="automated regression fixture", reason="Testing snapshot protocol only")
        w.save_json(self.work / "final-review.json", review)

    def scope_related(self):
        self.ledger["task_scope"] = {"required_sections": ["related_work"], "instruction_quote": "只改写相关工作。"}
        (self.inputs / "task.md").write_text("只改写相关工作。保持其余内容不变。", encoding="utf-8")
        self.ledger["sections"] = [s for s in self.ledger["sections"] if s["key"] == "related_work"]
        self.ledger["claims"] = [c for c in self.ledger["claims"] if c["id"] == "C2"]
        self.ledger["gaps"], self.ledger["contributions"] = [], []
        self.ledger["presentation"] = {"headings": False, "include_title": False, "bibliography": "sidecar"}

    def derivation(self):
        self.ledger["claims"][-1]["text"] += " 绝对下降为4个百分点。"
        self.ledger["derivations"] = [{"id": "D1", "claim_id": "C4", "operation": "subtract",
            "operands": [
                {"evidence_id": "E6", "text": "12%", "unit": "percent", "context_quote": "固定阈值误报率为12%"},
                {"evidence_id": "E6", "text": "8%", "unit": "percent", "context_quote": "校准方法为8%"}],
            "result": {"text": "4个百分点", "unit": "percentage_points"},
            "interpretation": "绝对差值，由两项原始观测计算，不是新增测量。"}]

    def test_related_work_only_passes_without_extra_sections(self):
        self.scope_related()
        self.prepare_review()
        self.assertEqual(self.run_phase("finalize"), 0)
        text = (self.out / "manuscript.md").read_text(encoding="utf-8")
        self.assertNotIn("研究背景", text)
        self.assertNotIn("本文贡献", text)
        self.assertNotIn("#", text)

    def test_scope_cannot_add_unrequested_sections(self):
        self.scope_related()
        self.ledger["sections"].append({"key": "gap", "claim_ids": ["C2"]})
        self.assertTrue(any("outside requested" in e for e in self.audit()["errors"]))

    def test_scope_quote_must_match_actual_task(self):
        self.scope_related()
        self.ledger["task_scope"]["instruction_quote"] = "invented task instruction"
        w.save_json(self.ledger_path, self.ledger)
        self.run_phase("prepare")
        self.assertEqual(self.run_phase("build"), 2)

    def test_two_paragraphs_without_headings_or_appended_references(self):
        self.ledger["presentation"] = {"headings": False, "include_title": False, "bibliography": "sidecar",
                                       "paragraphs": [["C1", "C2"], ["C3", "C4"]], "citation_labels": {"A": "[@L1]", "B": "[@L2]", "OWN": "[@Study]"}}
        self.prepare_review()
        text = (self.out / "manuscript.md").read_text(encoding="utf-8")
        self.assertEqual(len(text.strip().split("\n\n")), 2)
        self.assertNotIn("#", text)
        self.assertIn("[@L1]", text)
        self.assertNotIn("[1]", text)
        self.assertIn("[@L1]", (self.out / "references.md").read_text(encoding="utf-8"))

    def test_paragraph_plan_cannot_omit_claims(self):
        self.ledger["presentation"] = {"paragraphs": [["C1", "C2"]]}
        self.assertTrue(any("each used claim" in e for e in self.audit()["errors"]))

    def test_legitimate_percentage_point_derivation_passes(self):
        self.derivation()
        result = self.audit()
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["derivations"][0]["value"], "4")

    def test_derivation_rejects_wrong_result(self):
        self.derivation()
        self.ledger["derivations"][0]["result"]["text"] = "5个百分点"
        self.assertTrue(any("exact decimal" in e for e in self.audit()["errors"]))

    def test_derivation_rejects_wrong_units(self):
        self.derivation()
        self.ledger["derivations"][0]["result"] = {"text": "4%", "unit": "percent"}
        self.assertTrue(any("result unit mismatch" in e for e in self.audit()["errors"]))

    def test_derivation_rejects_invented_operand(self):
        self.derivation()
        self.ledger["derivations"][0]["operands"][0]["text"] = "13%"
        self.assertTrue(any("quantity not found" in e for e in self.audit()["errors"]))

    def test_derivation_cannot_use_unbound_evidence(self):
        self.derivation()
        self.ledger["derivations"][0]["operands"][0]["evidence_id"] = "E1"
        self.assertTrue(any("not bound" in e for e in self.audit()["errors"]))

    def test_derivation_rejects_arbitrary_formula(self):
        self.derivation()
        self.ledger["derivations"][0]["operation"] = "eval"
        self.assertTrue(any("only subtract" in e for e in self.audit()["errors"]))

    def test_source_erratum_invalidates_review_even_if_old_quote_survives(self):
        self.prepare_review()
        source = self.inputs / "our_study.txt"
        source.write_text(source.read_text(encoding="utf-8") + "\n更正：校准方法应为12%，原值转录错误。", encoding="utf-8")
        self.assertEqual(self.run_phase("finalize"), 2)
        self.assertTrue(any("input snapshot changed" in e for e in w.read_json(self.out / "audit.json")["errors"]))

    def test_extracted_text_change_invalidates_review(self):
        source = self.ledger["sources"][0]
        raw = self.inputs / "paper_a.raw"
        raw.write_bytes((self.inputs / "paper_a.txt").read_bytes())
        source.update(path="paper_a.raw", extracted_path="paper_a.txt", original_sha256=w.sha(raw),
                      extraction_verified=True, extraction_method="synthetic extraction fixture")
        self.prepare_review()
        text = self.inputs / "paper_a.txt"
        text.write_text(text.read_text(encoding="utf-8") + "\nNew extraction note.", encoding="utf-8")
        self.assertEqual(self.run_phase("finalize"), 2)

    def test_task_change_invalidates_review(self):
        self.prepare_review()
        task = self.inputs / "task.md"
        task.write_text(task.read_text(encoding="utf-8") + "\n要求改成英文。", encoding="utf-8")
        self.assertEqual(self.run_phase("finalize"), 2)

    def test_case_change_invalidates_review(self):
        self.prepare_review()
        case_path = self.inputs / "case.json"
        case = w.read_json(case_path)
        case["new_constraint"] = "exactly two paragraphs"
        w.save_json(case_path, case)
        self.assertEqual(self.run_phase("finalize"), 2)

    def test_unchanged_inputs_complete_and_repeated_finalize_stable(self):
        self.prepare_review()
        self.assertEqual(self.run_phase("finalize"), 0)
        self.assertEqual(self.run_phase("finalize"), 0)

    def protected_edit(self):
        self.scope_related()
        prefix, body, suffix = "标题\r\n保持前文。\r\n".encode(), "旧相关工作。\r\n".encode(), "\r\n方法\r\n保留12%。\r\n".encode()
        original = self.inputs / "draft.md"
        original.write_bytes(prefix + body + suffix)
        self.ledger["edit"] = {"source_path": "draft.md", "original_sha256": w.sha(original), "start_byte": len(prefix), "end_byte": len(prefix) + len(body)}
        return prefix, suffix

    def test_partial_edit_preserves_protected_bytes_including_crlf(self):
        prefix, suffix = self.protected_edit()
        self.prepare_review()
        data = (self.out / "manuscript.md").read_bytes()
        self.assertTrue(data.startswith(prefix))
        self.assertTrue(data.endswith(suffix))
        self.assertEqual(self.run_phase("finalize"), 0)

    def test_protected_change_rejected_even_with_new_manuscript_review_hash(self):
        self.protected_edit()
        self.prepare_review()
        manuscript = self.out / "manuscript.md"
        manuscript.write_bytes(b"corrupt" + manuscript.read_bytes())
        review = w.read_json(self.work / "final-review.json")
        review["manuscript_sha256"] = w.sha(manuscript)
        w.save_json(self.work / "final-review.json", review)
        self.assertEqual(self.run_phase("finalize"), 2)
        self.assertTrue(any("Protected bytes" in e for e in w.read_json(self.out / "audit.json")["errors"]))

    def test_edit_range_cannot_split_utf8_character(self):
        self.protected_edit()
        self.ledger["edit"]["start_byte"] = 1
        self.assertTrue(self.audit()["errors"])

    def test_disclosed_evidence_backed_limitation_is_nonblocking(self):
        self.ledger["limitations"] = [{"claim_id": "C4", "evidence_ids": ["E7"],
            "disclosed_text": "跨传感器迁移效果尚未评估", "reason": "任务不要求证明迁移，现有材料限制已如实披露。"}]
        self.assertEqual(self.audit()["status"], "complete")

    def test_missing_material_cannot_be_relabelled_as_limitation(self):
        self.ledger["limitations"] = [{"claim_id": "C4", "evidence_ids": ["MISSING"],
            "disclosed_text": "跨传感器迁移效果尚未评估", "reason": "Missing source"}]
        self.assertTrue(any("limitation lacks" in e for e in self.audit()["errors"]))


if __name__ == "__main__":
    unittest.main()
