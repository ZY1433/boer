"""Exercise real finalization against synthetic JSON Schema contracts."""
import copy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "submission/scripts"))
import evidence_graph as eg


class OutputContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=PROJECT / "tests")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sample = eg.read(PROJECT / "submission/references/synthetic-example.json")
        eg.write(self.root / "corpus-manifest.json", self.sample["manifest"])
        for name, value in self.sample["materials"].items():
            eg.write(self.root / name, value)
        self.graph = eg.build(eg.prepare(self.root, self.sample["spec"]), self.sample["extraction"])
        self.schema = {"type": "object", "properties": {"case_id": {"type": "string"},
            "answer": {"type": "array", "items": {"type": "string"}}},
            "required": ["case_id", "answer"], "additionalProperties": False}
        self.case = {"case_id": "synthetic-contract", "output_contract": self.schema}

    def finalize(self, answer, **extra):
        return eg.finalize(self.case, self.graph, self.sample["requests"],
                           {"answer": answer, **extra}, input_root=self.root)

    def test_rejects_string_instead_of_array(self):
        with self.assertRaisesRegex(eg.Invalid, "contract_validation_failed"):
            self.finalize("wrong type")

    def test_nested_required_field_and_item_type_are_checked(self):
        self.schema["properties"]["answer"] = {"type": "array", "items": {"type": "object",
            "properties": {"quote": {"type": "string"}}, "required": ["quote"], "additionalProperties": False}}
        for answer in ([{}], [{"quote": 5}], [{"quote": "literal", "invented": True}]):
            with self.subTest(answer=answer), self.assertRaises(eg.Invalid):
                self.finalize(answer)

    def test_enum_is_checked_after_partial_status_adjustment(self):
        self.schema["properties"]["status"] = {"enum": ["success", "partial"]}
        self.assertEqual(self.finalize([], status="success")["status"], "partial")
        with self.assertRaises(eg.Invalid):
            self.finalize([], status="invented_status")

    def test_optional_fields_are_not_inserted_as_invalid_null(self):
        self.schema["properties"]["optional_count"] = {"type": "integer"}
        result = self.finalize([])
        self.assertNotIn("optional_count", result)

    def test_local_ref_and_combinators_are_evaluated(self):
        self.schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
        self.schema["$defs"] = {"answer": {"oneOf": [{"type": "string", "minLength": 1}, {"type": "array", "minItems": 1}]}}
        self.schema["properties"]["answer"] = {"$ref": "#/$defs/answer"}
        self.assertEqual(self.finalize("valid")["answer"], "valid")
        with self.assertRaises(eg.Invalid):
            self.finalize([])

    def test_external_refs_are_rejected_without_network(self):
        self.schema["properties"]["answer"] = {"$ref": "https://example.invalid/private-schema"}
        with self.assertRaisesRegex(eg.Invalid, "external.*ref"):
            self.finalize([])

    def test_unknown_schema_dialect_is_not_silently_accepted(self):
        self.schema["$schema"] = "https://example.invalid/custom-dialect"
        with self.assertRaisesRegex(eg.Invalid, "Unsupported.*dialect"):
            self.finalize([])

    def test_malformed_schema_is_rejected(self):
        self.schema["properties"]["answer"]["type"] = "invented-type"
        with self.assertRaisesRegex(eg.Invalid, "schema_invalid"):
            self.finalize([])

    def test_missing_validator_is_explicit(self):
        with patch.dict(sys.modules, {"jsonschema": None}), self.assertRaisesRegex(eg.Invalid, "jsonschema.*required"):
            self.finalize([])

    def test_internal_workflow_is_not_added_to_schema_result(self):
        self.schema.pop("additionalProperties")
        self.schema["unevaluatedProperties"] = False
        self.assertEqual(set(self.finalize([])), {"case_id", "answer"})

    def test_boolean_is_not_an_integer(self):
        self.schema["properties"]["answer"] = {"type": "integer"}
        with self.assertRaises(eg.Invalid):
            self.finalize(True)

    def test_nonfinite_number_cannot_be_written_as_json(self):
        self.schema["properties"]["answer"] = {"type": "number"}
        with self.assertRaisesRegex(eg.Invalid, "non-finite"):
            self.finalize(float("nan"))

    def test_cli_invalid_payload_keeps_previous_result_and_records_field_path(self):
        case = self.root / "case.json"
        graph = self.root / "graph.json"
        queries = self.root / "queries.json"
        payload = self.root / "payload.json"
        output = self.root / "result.json"
        eg.write(case, self.case)
        eg.write(graph, self.graph)
        eg.write(queries, self.sample["requests"])
        eg.write(payload, {"answer": "wrong type"})
        eg.write(output, {"case_id": self.case["case_id"], "answer": ["previous"]})
        eg.write(self.root / "workflow.json", {"marker": "previous"})
        before = output.read_bytes()
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(PROJECT / "submission/scripts/evidence_graph.py"),
            "finalize", "--case", str(case), "--graph", str(graph), "--queries", str(queries),
            "--payload", str(payload), "--input-root", str(self.root), "--out", str(output)], capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(output.read_bytes(), before)
        self.assertEqual(eg.read(self.root / "workflow.json"), {"marker": "previous"})
        diagnostic = eg.read(self.root / "finalize-diagnostics.json")
        self.assertEqual(diagnostic["validation_errors"][0]["instance_path"], "/answer")


if __name__ == "__main__":
    unittest.main()
