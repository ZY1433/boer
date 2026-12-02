import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("workflow", ROOT / "submission/scripts/workflow.py")
w = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(w)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.ledger = w.read_json(ROOT / "examples/ledger.json")
        self.case = w.read_json(ROOT / "examples/input/case.json")
        self.native = w.read_json(ROOT / "examples/native-result.json")
        self.tmp = tempfile.TemporaryDirectory(prefix="intro-test-")
        self.work = Path(self.tmp.name) / "work"
        self.out = Path(self.tmp.name) / "output"
        self.work.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def audit(self):
        return w.audit(self.ledger, ROOT / "examples/input", self.work)

    def test_complete_synthetic_evidence(self):
        result = self.audit()
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["warnings"], [])
        self.assertEqual(len(result["source_files"]), 3)
        self.assertEqual(len(result["source_files"]["A"]["sha256"]), 64)

    def test_empty_library(self):
        self.ledger["sources"] = []
        self.assertIn("Empty literature library", self.audit()["errors"])

    def test_missing_source(self):
        self.ledger["sources"][0]["path"] = "absent.txt"
        self.assertTrue(any("does not exist" in e for e in self.audit()["errors"]))

    def test_quote_mismatch(self):
        self.ledger["evidence"][0]["quote"] = "unavailable evidence"
        self.assertTrue(any("quote not found" in e for e in self.audit()["errors"]))

    def test_locator_out_of_bounds(self):
        self.ledger["evidence"][0]["end_line"] = 999
        self.assertTrue(any("out of bounds" in e for e in self.audit()["errors"]))

    def test_contribution_only_external(self):
        self.ledger["contributions"][0]["own_evidence_ids"] = ["E1"]
        self.assertTrue(any("external/missing" in e for e in self.audit()["errors"]))

    def test_unbound_own_evidence(self):
        self.ledger["claims"][-1]["evidence_ids"] = ["E1"]
        self.assertTrue(any("not bound" in e for e in self.audit()["errors"]))

    def test_gap_without_premise(self):
        self.ledger["gaps"][0]["premise_claim_ids"] = []
        self.assertTrue(any("premises" in e for e in self.audit()["errors"]))

    def test_gap_cannot_support_itself(self):
        self.ledger["gaps"][0]["premise_claim_ids"] = ["C3"]
        self.assertTrue(any("circular" in e for e in self.audit()["errors"]))

    def test_numeric_invention(self):
        self.ledger["claims"][-1]["text"] += " The result is 99%."
        self.assertTrue(any("99%" in e for e in self.audit()["warnings"]))

    def test_chinese_numeric_invention(self):
        self.ledger["claims"][-1]["text"] += "效果达到99%。"
        self.assertTrue(any("99%" in e for e in self.audit()["warnings"]))

    def test_unreviewed_claim_stays_partial(self):
        self.ledger["claims"][0]["review"] = {}
        self.assertEqual(self.audit()["status"], "partial")

    def test_required_source_coverage(self):
        extra = copy.deepcopy(self.ledger["sources"][0])
        extra["id"] = "UNCITED"
        self.ledger["sources"].append(extra)
        self.assertTrue(any("required source not cited" in e for e in self.audit()["errors"]))

    def test_duplicate_ids_rejected(self):
        self.ledger["claims"].append(copy.deepcopy(self.ledger["claims"][0]))
        self.assertTrue(any("Duplicate" in e for e in self.audit()["errors"]))

    def test_source_path_cannot_escape(self):
        self.ledger["sources"][0]["path"] = "../../README.md"
        self.assertTrue(any("outside permitted" in e for e in self.audit()["errors"]))

    def test_citation_formats_keep_all_sources(self):
        for style in ("numeric", "author-year", "source-key"):
            self.ledger["citation_style"] = style
            text = w.render(self.ledger)
            for sid in ("A", "B", "OWN"):
                self.assertIn("source: " + sid, text)
            self.assertIn("12%和8%", text)

    def test_unknown_contract_field_is_required(self):
        del self.native["custom_review_note"]
        result = w.contract_check(self.case["output_contract"], self.native)
        self.assertFalse(result["verified"])
        self.assertTrue(any("custom_review_note" in e for e in result["errors"]))

    def test_unsupported_schema_is_not_silent_success(self):
        self.case["output_contract"]["allOf"] = [{"required": ["another"]}]
        result = w.contract_check(self.case["output_contract"], self.native)
        self.assertFalse(result["verified"])
        self.assertTrue(any("allOf" in e for e in result["manual_checks"]))

    def test_prose_contract_stays_unverified(self):
        self.assertFalse(w.contract_check("Return all required fields in task.md", self.native)["verified"])

    def test_schema_checks_nested_types_and_no_extra(self):
        self.native["custom_review_note"] = "wrong type"
        self.native["extra"] = 1
        errors = w.contract_check(self.case["output_contract"], self.native)["errors"]
        self.assertTrue(any("type mismatch" in e for e in errors))
        self.assertTrue(any("extra fields" in e for e in errors))

    def args(self, command):
        common = [command, "--work", str(self.work), "--output", str(self.out)]
        if command == "prepare":
            return common + ["--case", str(ROOT / "examples/input/case.json"), "--task", str(ROOT / "examples/input/task.md")]
        args = common + ["--ledger", str(ROOT / "examples/ledger.json"), "--input-root", str(ROOT / "examples/input")]
        if command == "finalize":
            args += ["--case", str(ROOT / "examples/input/case.json"), "--native", str(ROOT / "examples/native-result.json")]
        return args

    def review_fixture(self):
        review = w.read_json(self.work / "final-review-template.json")
        review.update(semantic_verified=True, language_format_verified=True,
                      reviewer="automated test fixture", reason="Synthetic regression fixture, not actual independent peer review")
        w.save_json(self.work / "final-review.json", review)

    def test_end_to_end_preserves_contract_and_original(self):
        self.assertEqual(w.main(self.args("prepare")), 0)
        original = w.read_json(self.work / "original-case.json")
        self.assertEqual(original, self.case)
        self.assertEqual(w.read_json(self.out / "result.json")["status"], "partial")
        self.assertEqual(w.main(self.args("build")), 0)
        self.review_fixture()
        self.assertEqual(w.main(self.args("finalize")), 0)
        self.assertEqual(w.read_json(self.out / "result.json"), self.native)
        self.assertTrue((self.out / "changes.diff").read_text(encoding="utf-8").startswith("--- before.md"))
        self.assertTrue(w.read_json(self.out / "contract-check.json")["verified"])

    def test_modified_manuscript_invalidates_review(self):
        w.main(self.args("prepare"))
        w.main(self.args("build"))
        self.review_fixture()
        (self.out / "manuscript.md").write_text("Unreviewed replacement", encoding="utf-8")
        self.assertEqual(w.main(self.args("finalize")), 2)
        self.assertTrue(any("hash" in e for e in w.read_json(self.out / "audit.json")["errors"]))
        self.assertIn("Unreviewed replacement", (self.out / "changes.diff").read_text(encoding="utf-8"))

    def test_rejected_rerun_clears_stale_complete(self):
        w.main(self.args("prepare"))
        w.main(self.args("build"))
        self.review_fixture()
        self.assertEqual(w.main(self.args("finalize")), 0)
        (self.out / "manuscript.md").write_text("Changed after success", encoding="utf-8")
        self.assertEqual(w.main(self.args("finalize")), 2)
        self.assertEqual(w.read_json(self.out / "result.json")["status"], "partial")
        self.assertEqual(w.read_json(self.out / "previous-result.json")["status"], "complete")

    def test_success_alias_does_not_bypass_audit(self):
        w.main(self.args("prepare"))
        self.native["status"] = "success"
        candidate = self.work / "native.json"
        w.save_json(candidate, self.native)
        args = self.args("finalize")
        args[args.index("--native") + 1] = str(candidate)
        self.assertEqual(w.main(args), 2)
        self.assertEqual(w.read_json(self.out / "result.json")["status"], "partial")

    def test_description_contract_requires_hash_bound_review(self):
        self.case["output_contract"] = {key: "Return " + key for key in self.native}
        case_path = self.work / "case.json"
        w.save_json(case_path, self.case)
        prep = self.args("prepare")
        prep[prep.index("--case") + 1] = str(case_path)
        w.main(prep)
        w.main(self.args("build"))
        self.review_fixture()
        args = self.args("finalize")
        args[args.index("--case") + 1] = str(case_path)
        self.assertEqual(w.main(args), 2)
        review = w.read_json(self.work / "final-review.json")
        import hashlib
        review["contract_review"] = {
            "contract_sha256": hashlib.sha256(json.dumps(self.case["output_contract"], ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest(),
            "native_sha256": w.sha(ROOT / "examples/native-result.json"),
            "reviewed_fields": list(self.native),
            "obligations": [{"requirement": text, "output_field": key, "reason": "Synthetic fixture field checked"} for key, text in self.case["output_contract"].items()]}
        w.save_json(self.work / "final-review.json", review)
        self.assertEqual(w.main(args), 0)

    def test_false_complete_not_published(self):
        w.main(self.args("prepare"))
        args = self.args("finalize")
        self.assertEqual(w.main(args), 2)  # no manuscript built
        self.assertEqual(w.read_json(self.out / "result.json")["status"], "partial")
        self.assertTrue((self.out / "rejected-native-result.json").exists())

    def test_failed_json_saves_honest_status(self):
        broken = self.work / "broken.json"
        broken.write_text("{", encoding="utf-8")
        args = self.args("build")
        args[args.index("--ledger") + 1] = str(broken)
        self.assertEqual(w.main(args), 1)
        self.assertEqual(w.read_json(self.out / "execution-status.json")["status"], "failed")


if __name__ == "__main__":
    unittest.main()
