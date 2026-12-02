import copy
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("evidence", ROOT / "submission/scripts/evidence.py")
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.case, self.task = self.root / "case.json", self.root / "task.md"
        ev.write_json(self.case, {"case_id": "test", "output_contract": {"manuscript": "text", "custom": "author review"}})
        self.task.write_text("Write based on supplied material.", encoding="utf-8")
        self.work, self.out = self.root / "work", self.root / "output"
        ev.init(self.case, self.task, self.work, self.out)
        self.source = self.root / "config.toml"
        self.source.write_text("[train]\nbatch_size = 32\n[test]\nbatch_size = 64\n", encoding="utf-8")
        self.idx = ev.index(self.work, [self.source])
        self.ledger = {"title": "Test", "reviewed": True, "requested_status": "completed",
          "evidence": [{"id":"E1","source_id":"S1","line_start":1,"line_end":2,"quote":"batch_size = 32"},
                       {"id":"E2","source_id":"S1","line_start":3,"line_end":4,"quote":"batch_size = 64"}],
          "sections": [{"category":"settings","paragraphs":[{"text":"The training batch size is 32.","evidence":["E1"]}]}],
          "parameters": [{"name":"batch_size","value":32,"unit":"samples","target":"A","phase":"train","run_id":"r1","evidence":["E1"]}],
          "not_applicable": {key:"Scoped configuration audit only." for key in ev.CATEGORIES if key != "settings"},
          "uncertainty": [], "changes": [{"action":"create"}]}
        self.ledger_path = self.root / "ledger.json"

    def compose(self, mapping=None):
        ev.write_json(self.ledger_path, self.ledger)
        path = None
        if mapping is not None:
            path = self.root / "mapping.json"
            ev.write_json(path, mapping)
        ev.compose(self.work, self.out, self.ledger_path, path)
        # Synthetic approvals only test lifecycle behavior, not scientific meaning.
        review = ev.read_json(self.work / "review-template.json")
        review.update(semantic_verified=True, task_verified=True, reviewer="test fixture",
                      reason="Synthetic regression approval for known fixture text.")
        review_path = self.work / "review.json"
        ev.write_json(review_path, review)
        return ev.compose(self.work, self.out, self.ledger_path, path, review=review_path)

    def test_init_retains_unknown_fields_and_partial(self):
        result = ev.read_json(self.out / "result.json")
        self.assertEqual(result["status"], "partial")
        self.assertIn("custom", result)
        self.assertIsNone(result["custom"])
        self.assertEqual(ev.read_json(self.work / "context.json")["case"], ev.read_json(self.case))

    def test_unknown_contract_requires_explicit_mapping(self):
        self.assertEqual(self.compose()["status"], "partial")
        self.assertEqual(self.compose({"custom":{"review":"checked","nested":[1,2]}})["status"], "completed")
        self.assertEqual(ev.read_json(self.out / "result.json")["custom"]["nested"], [1,2])

    def test_scope_separates_phase_and_run(self):
        p = copy.deepcopy(self.ledger["parameters"][0])
        p.update(value=64, phase="test", evidence=["E2"])
        self.ledger["parameters"].append(p)
        q = copy.deepcopy(p)
        q.update(phase="train", run_id="r2")
        self.ledger["parameters"].append(q)
        self.assertFalse(ev.validate_ledger(self.ledger, self.idx)[2])

    def test_same_scope_conflict_keeps_both_values(self):
        p = copy.deepcopy(self.ledger["parameters"][0])
        p.update(value=64, evidence=["E2"])
        self.ledger["parameters"].append(p)
        self.assertEqual(self.compose({"custom":"checked"})["status"], "partial")
        conflicts = ev.read_json(self.out / "provenance.json")["conflicts"]
        self.assertEqual([x["value"] for x in conflicts[0]["observations"]], [32,64])

    def test_bad_quote_preserves_initial_partial(self):
        self.ledger["evidence"][0]["quote"] = "batch_size = 999"
        with self.assertRaisesRegex(ValueError, "quote does not match"):
            self.compose()
        self.assertEqual(ev.read_json(self.out / "result.json")["status"], "partial")

    def test_missing_and_changed_source(self):
        self.source.write_text("changed", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "source changed"):
            self.compose()
        self.source.unlink()
        with self.assertRaisesRegex(ValueError, "source unavailable"):
            self.compose()

    def test_missing_input_recorded_not_silently_ignored(self):
        idx = ev.index(self.work, [self.source, self.root / "absent.txt"])
        self.assertEqual(len(idx["sources"]), 2)
        self.assertEqual(idx["sources"][1]["status"], "unread")
        self.assertEqual(self.compose({"custom":"checked"})["status"], "partial")

    def test_unreviewed_candidates_cannot_complete(self):
        self.ledger["reviewed"] = False
        self.assertEqual(self.compose({"custom":"checked"})["status"], "partial")
        self.ledger["sections"] = []
        self.assertEqual(self.compose({"custom":"checked"})["status"], "partial")

    def test_parameter_not_in_evidence_rejected(self):
        self.ledger["parameters"][0]["value"] = 3
        with self.assertRaisesRegex(ValueError, "value absent"):
            self.compose()

    def test_scientific_notation_equivalence(self):
        self.assertTrue(ev.number_present(0.001, "lr=1e-3"))
        self.assertFalse(ev.number_present(3, "size = 32"))

    def test_unknown_reference_and_out_of_range(self):
        self.ledger["sections"][0]["paragraphs"][0]["evidence"] = ["E99"]
        with self.assertRaisesRegex(ValueError, "unknown evidence"):
            self.compose()
        self.ledger["sections"][0]["paragraphs"][0]["evidence"] = ["E1"]
        self.ledger["evidence"][0]["line_end"] = 900
        with self.assertRaisesRegex(ValueError, "invalid line range"):
            self.compose()

    def test_schema_nested_contract_and_unsupported_keyword(self):
        schema = {"type":"object","properties":{"custom":{"type":"array","items":{"type":"integer"}}},"required":["custom"]}
        self.assertFalse(ev.schema_errors({"custom":[1,2]}, schema))
        self.assertTrue(ev.schema_errors({"custom":["bad"]}, schema))
        self.assertTrue(ev.schema_errors("abc", {"type":"string","pattern":"a"}))

    def reset_contract(self, contract):
        case = ev.read_json(self.case)
        case["output_contract"] = contract
        ev.write_json(self.case, case)
        context = ev.read_json(self.work / "context.json")
        context.update(case=case, case_sha256=ev.digest(self.case))
        ev.write_json(self.work / "context.json", context)

    def test_schema_status_enum_complete_and_nested_mapping(self):
        self.reset_contract({"type":"object", "required":["case_id","status","custom"],
            "properties":{"case_id":{"type":"string"}, "status":{"enum":["complete","partial"],"type":"string"},
                          "custom":{"type":"object","required":["path"],"properties":{"path":{"type":"string"}}}},
            "additionalProperties":False})
        result = self.compose({"custom":{"path":"manuscript.md"}})
        self.assertEqual(result["status"], "complete")
        self.assertTrue(ev.check(self.work, self.out)["valid"])

    def test_prose_contract_keeps_supplied_mapping_and_partial(self):
        self.reset_contract("Return deliverable paths and an author review note.")
        result = self.compose({"deliverable_paths":["manuscript.md"],"review_note":"checked"})
        self.assertEqual(result["deliverable_paths"], ["manuscript.md"])
        self.assertEqual(result["status"], "partial")

    def test_advanced_schema_does_not_silently_pass(self):
        self.reset_contract({"oneOf":[{"type":"object"}]})
        self.assertEqual(self.compose({"draft":"manuscript.md"})["status"], "partial")
        self.assertFalse(ev.check(self.work, self.out)["valid"])

    def test_required_fields_descriptor_contract(self):
        self.assertEqual(ev.contract_fields({"required_fields":[{"name":"x"},"y"]}), ["x","y"])

    def test_result_tamper_and_task_change_detected(self):
        self.compose({"custom":"checked"})
        result = ev.read_json(self.out / "result.json")
        result["custom"] = "changed"
        ev.write_json(self.out / "result.json", result)
        self.assertFalse(ev.check(self.work, self.out)["valid"])
        self.task.write_text("changed task", encoding="utf-8")
        self.assertIn("task changed since init", ev.check(self.work, self.out)["errors"])

    def test_post_compose_tamper_detected(self):
        self.compose({"custom":"checked"})
        self.assertTrue(ev.check(self.work, self.out)["valid"])
        (self.out / "manuscript.md").write_text("tampered", encoding="utf-8")
        self.assertFalse(ev.check(self.work, self.out)["valid"])

    def test_case_id_cannot_be_overridden(self):
        with self.assertRaisesRegex(ValueError, "cannot override"):
            self.compose({"case_id":"other"})

    def test_package_is_text_and_small(self):
        self.assertTrue(ev.package_check(ROOT / "submission")["valid"])

    def test_python_static_extraction_does_not_execute(self):
        code = "x = 42\nraise RuntimeError('must not execute')\n"
        self.assertEqual(ev.candidates(code, ".py")[0]["value"], 42)


if __name__ == "__main__":
    unittest.main()
