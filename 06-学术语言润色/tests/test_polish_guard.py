import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "submission/scripts/polish_guard.py"
spec = importlib.util.spec_from_file_location("guard", SCRIPT)
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)


def bundle(text, glossary=None, contract=None, literals=None):
    return g.prepare({"case_id": "test", "output_contract": contract or {}}, text, "source.md", glossary or [], literals or [])


def proposal(data, transform=lambda x: x):
    return {"source_sha256": data["source_sha256"], "reviews": [
        {"id": u["id"], "original": u["text"], "replacement": transform(u["text"]),
         "category": "grammar" if transform(u["text"]) != u["text"] else "unchanged",
         "reason": "Test reviewer checked this segment", "reviewed": True,
         "meaning_preserved": True, "meaning_note": "Test review: same subject, object and scientific claim"}
        for u in data["units"] if u["requires_review"]]}


class AuditTests(unittest.TestCase):
    def test_grammar_complete_full_text(self):
        data = bundle("The results suggests an association.\n\n结论可能有效。\n")
        result = g.finalize(data, proposal(data, lambda x: x.replace("suggests", "suggest")))
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["main_result"]["text"], data["source"].replace("suggests", "suggest"))
        self.assertEqual(len(result["change_records"]), len(data["units"]))

    def assert_rejected(self, before, after):
        data = bundle(before)
        result = g.finalize(data, proposal(data, lambda x: after))
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["main_result"]["text"], before)

    def test_numbers_same_multiset_reordered_rejected(self):
        self.assert_rejected("A received 5 mg and B received 10 mg.", "A received 10 mg and B received 5 mg.")

    def test_mass_unit_change_rejected(self):
        self.assert_rejected("The dose was 5 mg.", "The dose was 5 kg.")

    def test_time_unit_change_rejected(self):
        self.assert_rejected("The test ran for 5 min.", "The test ran for 5 h.")

    def test_sentence_period_is_not_unit_product(self):
        self.assertEqual(g.signature("5 mg. A result."), g.signature("5 mg. The result."))

    def test_compound_unit_change_rejected(self):
        self.assert_rejected("The dose was 5 mmol/L.", "The dose was 5 mmol/mL.")

    def test_exponent_unit_change_rejected(self):
        self.assert_rejected("The speed was 5 m s^-1.", "The speed was 5 m s^-2.")
        self.assert_rejected("The area was 5 cm².", "The area was 5 cm³.")

    def test_citation_move_between_sentences_rejected(self):
        data = bundle("A improved [1]. B improved [2].")
        result = g.finalize(data, proposal(data, lambda x: x.replace("[1]", "[3]").replace("[2]", "[1]").replace("[3]", "[2]")))
        self.assertEqual(result["main_result"]["text"], data["source"])

    def test_math_refs_code_protected(self):
        self.assert_rejected(r"The equation $x=2$ uses \cite{smith}.", r"The equation $x=3$ uses \cite{smith}.")

    def test_hedge_escalation_requires_specific_review(self):
        self.assert_rejected("This may improve accuracy.", "This will improve accuracy.")

    def test_negation_deletion_rejected(self):
        self.assert_rejected("The result is not significant.", "The result is significant.")

    def test_missing_semantic_review_rejected(self):
        data = bundle("The results suggests an association.")
        edit = proposal(data, lambda x: x.replace("suggests", "suggest"))
        edit["reviews"][0].pop("meaning_note")
        self.assertEqual(g.finalize(data, edit)["status"], "partial")

    def test_incomplete_coverage_partial(self):
        data = bundle("A is present. B is present.")
        edit = proposal(data)
        edit["reviews"].pop()
        self.assertEqual(g.finalize(data, edit)["validation"]["coverage"], {"total": 2, "reviewed": 1})
        self.assertEqual(g.finalize(data, edit)["status"], "partial")

    def test_unicode_offsets_and_crlf_lossless(self):
        data = bundle("😀中文结果。\r\n\r\nThe value is 1.5 mg, e.g. in Fig. 2.\r\n")
        self.assertEqual("".join(u["text"] for u in data["units"]), data["source"])
        for unit in data["units"]:
            self.assertEqual(data["source"][unit["start"]:unit["end"]], unit["text"])
        self.assertEqual(g.finalize(data, proposal(data))["main_result"]["text"], data["source"])

    def test_no_split_in_formula(self):
        data = bundle("Evaluate $x = 1. a = 2$. Then stop.")
        self.assertIn("$x = 1. a = 2$", data["units"][0]["text"])

    def test_glossary_conflict_and_cycle(self):
        for terms in ([{"canonical": "A", "aliases": ["x"]}, {"canonical": "B", "aliases": ["x"]}], [{"canonical": "A", "aliases": ["B"]}, {"canonical": "B", "aliases": ["A"]}]):
            with self.assertRaises(g.InputError):
                bundle("test", terms)

    def test_glossary_boundaries_and_cjk(self):
        terms = [{"canonical": "model", "aliases": ["net"]}, {"canonical": "神经网络", "aliases": ["神经网路"]}]
        self.assertEqual([x["alias"] for x in g.term_findings("internet net 神经网路", terms)], ["net", "神经网路"])

    def test_glossary_sweep(self):
        data = bundle("A machine learning model.", [{"canonical": "machine-learning model", "aliases": ["machine learning model"]}])
        self.assertEqual(g.finalize(data, proposal(data))["status"], "partial")
        self.assertEqual(g.finalize(data, proposal(data, lambda x: x.replace("machine learning", "machine-learning")))["status"], "completed")

    def test_literal_protection(self):
        data = bundle("The CO2 level remains stable.", literals=["CO2"])
        self.assertEqual(g.finalize(data, proposal(data, lambda x: x.replace("CO2", "oxygen")))["main_result"]["text"], data["source"])

    def test_stale_hash(self):
        data = bundle("A result.")
        edit = proposal(data)
        edit["source_sha256"] = "stale"
        with self.assertRaises(g.InputError):
            g.finalize(data, edit)

    def test_tampered_segment(self):
        data = bundle("A result.")
        data["units"][0]["start"] = 1
        with self.assertRaises(g.InputError):
            g.finalize(data, proposal(data))

    def test_duplicate_and_unknown_ids(self):
        data = bundle("A result.")
        edit = proposal(data)
        edit["reviews"].append(edit["reviews"][0])
        with self.assertRaises(g.InputError):
            g.finalize(data, edit)
        edit = proposal(data)
        edit["reviews"][0]["id"] = "unknown"
        with self.assertRaises(g.InputError):
            g.finalize(data, edit)

    def test_exact_original_required(self):
        data = bundle("A result. ")
        edit = proposal(data)
        edit["reviews"][0]["original"] = "A result."
        with self.assertRaises(g.InputError):
            g.finalize(data, edit)

    def test_contract_preserved_missing_field_partial(self):
        contract = {"properties": {"custom_report": {"type": "string"}}, "required": ["custom_report"]}
        data = bundle("A result.", contract=contract)
        result = g.finalize(data, proposal(data))
        self.assertEqual(result["output_contract"], contract)
        self.assertIsNone(result["custom_report"])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(g.finalize(data, proposal(data), {"custom_report": "Actual result"})["status"], "completed")

    def test_contract_required_without_properties(self):
        data = bundle("A result.", contract={"type": "object", "properties": {}, "required": ["mandatory"]})
        result = g.finalize(data, proposal(data))
        self.assertEqual(result["status"], "partial")
        self.assertIn("mandatory", result)

    def test_contract_required_without_properties_key(self):
        data = bundle("A result.", contract={"type": "object", "required": ["mandatory"]})
        result = g.finalize(data, proposal(data))
        self.assertEqual(result["status"], "partial")
        self.assertIn("mandatory", result)

    def test_nested_contract_type_validation(self):
        contract = {"properties": {"report": {"type": "object", "properties": {"count": {"type": "integer"}}, "required": ["count"]}}}
        data = bundle("A result.", contract=contract)
        self.assertEqual(g.finalize(data, proposal(data), {"report": {"count": True}})["status"], "partial")

    def test_audit_cannot_be_overwritten(self):
        data = bundle("A result.")
        with self.assertRaises(g.InputError):
            g.finalize(data, proposal(data), {"status": "completed"})

    def test_repeat_run_identical(self):
        data = bundle("A result.")
        self.assertEqual(g.finalize(data, proposal(data)), g.finalize(data, proposal(data)))

    def test_long_text_and_mixed_language(self):
        data = bundle("This may be correct.\n" * 1000)
        self.assertEqual(g.finalize(data, proposal(data))["status"], "completed")
        japanese = bundle("これは結果です。")
        self.assertEqual(g.finalize(japanese, proposal(japanese))["status"], "partial")

    def test_invalid_input_empty_corrupt_oversize(self):
        for source in ("", "\ufffd", "\x00", "x" * (g.MAX_CHARS + 1)):
            with self.assertRaises(g.InputError):
                bundle(source)

    def test_cli_failure_has_honest_status_and_case_id(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            g.write_json(root / "case.json", {"case_id": "broken", "output_contract": ["extra"]})
            proc = subprocess.run([sys.executable, str(SCRIPT), "prepare", "--case", str(root / "case.json"), "--source", str(root / "missing.md"), "--work", str(root / "work")], capture_output=True)
            self.assertEqual(proc.returncode, 1)
            result = g.read_json(root / "work/result.json")
            self.assertEqual((result["case_id"], result["status"]), ("broken", "failed"))
            self.assertIn("extra", result)

    def test_cli_crlf_end_to_end(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            original = "The results suggests a relation.\r\n\r\nNo causation is claimed.\r\n"
            g.write_text(root / "source.md", original)
            g.write_json(root / "case.json", {"case_id": "crlf"})
            self.assertEqual(g.main(["prepare", "--case", str(root / "case.json"), "--source", str(root / "source.md"), "--work", str(root / "work")]), 0)
            data = g.read_json(root / "work/bundle.json")
            g.write_json(root / "work/proposal.json", proposal(data, lambda x: x.replace("suggests", "suggest")))
            self.assertEqual(g.main(["finalize", "--bundle", str(root / "work/bundle.json"), "--proposal", str(root / "work/proposal.json"), "--output", str(root / "output")]), 0)
            self.assertEqual((root / "output/polished.md").read_bytes(), original.replace("suggests", "suggest").encode())
            self.assertEqual((root / "source.md").read_bytes(), original.encode())


if __name__ == "__main__":
    unittest.main()
