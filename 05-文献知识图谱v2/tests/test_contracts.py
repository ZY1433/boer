"""Regression tests for contract-shaped outputs; all inputs are synthetic."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "submission/examples"
SCRIPT = ROOT / "submission/scripts/evidence_graph.py"
spec = importlib.util.spec_from_file_location("contract_graph", SCRIPT)
kg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kg)


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.graph = kg.build(kg.read_json(EXAMPLES / "corpus.json"),
                              kg.read_json(EXAMPLES / "records.json"), EXAMPLES)
        self.queries = kg.query_batch(self.graph, kg.read_json(EXAMPLES / "queries.json"))
        self.answers = kg.read_json(EXAMPLES / "answers.json")
        self.properties = {k: {} for k in self.answers}
        self.properties["case_id"] = {"type": "string"}
        self.case = {"case_id": self.graph["case_id"], "output_contract": {
            "type": "object", "properties": self.properties,
            "required": list(self.properties), "additionalProperties": False}}

    def finish(self, **kwargs):
        return kg.finalize(self.case, self.graph, self.queries, self.answers, **kwargs)

    def test_optional_property_is_not_required(self):
        self.properties["optional_note"] = {"type": "string"}
        self.assertNotIn("optional_note", self.finish())

    def test_root_composition_does_not_become_output_fields(self):
        original = copy.deepcopy(self.case["output_contract"])
        for kind in ("allOf", "anyOf", "oneOf"):
            with self.subTest(kind=kind):
                self.case["output_contract"] = {kind: [original]}
                self.assertEqual(set(self.finish()), set(self.properties))

    def test_schema_permitted_null_is_retained(self):
        self.properties["measurement"] = {"type": ["number", "null"]}
        self.answers["measurement"] = None
        self.assertIsNone(self.finish()["measurement"])

    def test_structured_status_is_retained(self):
        self.properties["status"] = {"type": "object", "properties": {
            "state": {"enum": ["success"]}, "reason": {"type": "string"}},
            "required": ["state", "reason"], "additionalProperties": False}
        self.answers["status"] = {"state": "success", "reason": "Synthetic reviewed"}
        self.assertEqual(self.finish()["status"], self.answers["status"])

    def test_json_integral_number_and_numeric_equality(self):
        for constraint in ({"type": "integer"}, {"enum": [2]}, {"const": 2}):
            with self.subTest(constraint=constraint):
                self.properties["count"] = constraint
                self.answers["count"] = 2.0
                self.assertEqual(self.finish()["count"], 2.0)

    def test_json_boolean_is_not_number_or_numeric_enum(self):
        for schema in ({"type": "integer"}, {"type": "number"}, {"enum": [1]}, {"const": 1}):
            with self.subTest(schema=schema), self.assertRaises(kg.Invalid):
                kg.validate_schema(True, schema)
        kg.validate_schema({"nested": [2.0]}, {"const": {"nested": [2]}})

    def test_unknown_constraint_is_rejected_even_in_unused_branch(self):
        schemas = [
            {"properties": {"absent": {"pattern": "x"}}},
            {"anyOf": [True, {"properties": {"absent": {"format": "email"}}}]},
            {"items": {"$ref": "https://invalid.example/schema"}},
        ]
        for schema in schemas:
            with self.subTest(schema=schema), self.assertRaisesRegex(kg.Invalid, "unsupported schema"):
                kg.validate_schema({}, schema)

    def test_invalid_schema_keyword_value_is_rejected(self):
        for schema in ({"required": "status"}, {"minItems": True}, {"type": []},
                       {"anyOf": []}, {"additionalProperties": 7}):
            with self.subTest(schema=schema), self.assertRaises(kg.Invalid):
                kg.validate_schema({}, schema)

    def test_review_file_does_not_occupy_official_fields(self):
        review = {"status": "success", "reason": "Synthetic review", "uncertainty": [], "semantic_review": True}
        self.answers = {"status": {"code": "complete"}, "uncertainty": {"reported": []}, "semantic_review": "official value"}
        self.case["output_contract"] = {"type": "object", "properties": {
            "case_id": {"type": "string"}, "status": {"const": {"code": "complete"}},
            "uncertainty": {"type": "object"}, "semantic_review": {"type": "string"}},
            "required": ["case_id", "status", "uncertainty", "semantic_review"], "additionalProperties": False}
        result = self.finish(review=review)
        self.assertEqual(result, dict(self.answers, case_id=self.case["case_id"]))
        review["semantic_review"] = False
        with self.assertRaisesRegex(kg.Invalid, "semantic_review"):
            self.finish(review=review)

    def test_legacy_controls_removed_through_composition(self):
        schema = {"type": "object", "properties": {"case_id": {}, "main_result": {}, "custom_case_field": {}, "evidence": {}},
                  "required": ["case_id", "main_result"], "additionalProperties": False}
        self.case["output_contract"] = {"allOf": [schema]}
        result = self.finish()
        self.assertEqual(set(result), set(schema["properties"]))

    def test_required_artifacts_and_optional_artifacts(self):
        self.case["output_contract"] = {"allOf": [{"required": ["case_id", "change_records"]}],
                                        "properties": {"graph": {"type": "array"}}}
        result = self.finish()
        self.assertEqual(result["change_records"], self.graph["change_records"])
        self.assertNotIn("graph", result)

    def test_explicit_review_cli_and_actual_contract(self):
        review = {"status": "success", "reason": "Synthetic review", "uncertainty": [], "semantic_review": True}
        self.answers = {"status": "ok", "main_result": "SYNTHETIC"}
        self.case["output_contract"] = {"type": "object", "properties": {
            "case_id": {"type": "string"}, "status": {"enum": ["ok"]}, "main_result": {"type": "string"}},
            "required": ["case_id", "status", "main_result"], "additionalProperties": False}
        (ROOT / ".tmp").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as directory:
            out = Path(directory)
            command = [sys.executable, "-X", "utf8", "-B", str(SCRIPT), "finalize"]
            for name, data in (("case", self.case), ("graph", self.graph), ("queries", self.queries),
                               ("answers", self.answers), ("review", review)):
                path = out / (name + ".json")
                path.write_text(json.dumps(data), encoding="utf-8")
                command.extend(["--" + name, str(path)])
            proc = subprocess.run(command + ["--out", str(out / "result.json")], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(kg.read_json(out / "result.json"), dict(self.answers, case_id=self.case["case_id"]))


if __name__ == "__main__":
    unittest.main()
