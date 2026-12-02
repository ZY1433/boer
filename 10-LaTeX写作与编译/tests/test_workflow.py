import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("workflow", ROOT / "submission/scripts/latex_workflow.py")
w = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(w)


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="latex-workflow-test-")
        self.root = Path(self.temp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        (self.project / "main.tex").write_text(r"\documentclass{article}\begin{document}Hi\end{document}", encoding="utf-8")
        self.case = self.root / "case.json"
        w.save(self.case, {"case_id": "original-id", "output_contract": {"custom": "Required official field"}})
        self.task = self.root / "task.md"
        self.task.write_text("Change Hi to Hello", encoding="utf-8")
        self.out = self.root / "output"
        self.out.mkdir()  # Platform may pre-create an empty output directory.
        self.init_args = argparse.Namespace(case=str(self.case), task=str(self.task), project=str(self.project), main="main.tex", output=str(self.out))
        w.init(self.init_args)

    def tearDown(self):
        self.temp.cleanup()

    def args(self, **kwargs):
        return argparse.Namespace(output=str(self.out), **kwargs)

    def test_init_preserves_case_and_contract_in_empty_dir(self):
        self.assertEqual(w.read(self.out / "result.json")["case_id"], "original-id")
        self.assertIn("custom", w.read(self.out / "result.json"))
        self.assertEqual(w.sha(self.project / "main.tex"), w.sha(self.out / "editable/main.tex"))
        with self.assertRaises(ValueError):
            w.init(self.init_args)

    def test_scan_missing_citations_labels_and_bib(self):
        text = r"\documentclass{article}\cite{absent}\ref{missing}\label{dup}\label{dup}\bibliography{gone}"
        (self.out / "editable/main.tex").write_text(text, encoding="utf-8")
        report, code = w.check(self.args())
        self.assertEqual(code, 2)
        self.assertTrue({"unresolved_citation", "unresolved_reference", "duplicate_label", "missing_bibliography"}.issubset({x["kind"] for x in report["issues"]}))

    def test_inline_bibliography_and_nested_input(self):
        (self.out / "editable/part.tex").write_text(r"\label{a}\bibitem{b}Example", encoding="utf-8")
        (self.out / "editable/main.tex").write_text(r"\input{part}\ref{a}\cite{b}", encoding="utf-8")
        self.assertEqual(w.check(self.args())[1], 0)

    def test_exact_patch_requires_unique_match_and_real_quote(self):
        spec = self.root / "patch.json"
        item = {"file": "main.tex", "before": "Hi", "after": "Hello", "reason": "Task correction", "evidence": [{"file": "input/task.md", "quote": "Change Hi to Hello", "locator": "line 1"}]}
        w.save(spec, item)
        self.assertEqual(w.patch(self.args(spec=str(spec)))[1], 0)
        self.assertIn("Hello", (self.out / "editable/main.tex").read_text())
        with self.assertRaises(ValueError):
            w.patch(self.args(spec=str(spec)))
        item.update(before="Hello", after="Oops")
        item["evidence"][0]["quote"] = "Nonexistent claim"
        w.save(spec, item)
        with self.assertRaises(ValueError):
            w.patch(self.args(spec=str(spec)))
        self.assertIn("Hello", (self.out / "editable/main.tex").read_text())

    def test_path_traversal_rejected(self):
        with self.assertRaises(ValueError):
            w.inside(self.out, "../case.json")

    def test_missing_engine_keeps_sources_and_failure(self):
        with patch.object(w.shutil, "which", return_value=None):
            result, code = w.build(self.args(backend="latexmk", engine="xelatex", timeout=1, bundle=None, allow_network=False))
        self.assertEqual(code, 2)
        self.assertEqual(w.read(self.out / "build.json")["failure"], "missing_engine")
        self.assertEqual(w.read(self.out / "build.json")["engine"], "xelatex")
        self.assertTrue((self.out / "editable/main.tex").exists())

    def test_old_pdf_cannot_make_failed_build_successful(self):
        (self.out / "editable/main.pdf").write_bytes(b"%PDF-old")
        w.save(self.out / "build.json", {"status": "compiled", "pdf": "old.pdf"})
        with patch.object(w.shutil, "which", return_value=None):
            result, code = w.build(self.args(backend="latexmk", engine="pdflatex", timeout=1, bundle=None, allow_network=False))
        self.assertEqual(code, 2)
        self.assertIsNone(result["pdf"])
        self.assertEqual(w.read(self.out / "audit.json")["status"], "partial")

    def test_diagnostics_file_line_and_reference_failure(self):
        rows = w.diagnose("chapter.tex:42: Undefined control sequence.\nLaTeX Warning: Citation `x' on page 1 undefined.\nOverfull \\hbox (5pt too wide)")
        self.assertEqual(rows[0]["line"], 42)
        self.assertEqual(rows[1]["kind"], "undefined_reference")
        self.assertEqual(rows[2]["kind"], "overfull_box")

    def test_finalize_partial_keeps_contract_and_manual_diff(self):
        (self.out / "editable/main.tex").write_text("Hand-edited", encoding="utf-8")
        result, code = w.finalize(self.args(fields=None, review=None))
        self.assertEqual(code, 2)
        self.assertIn("custom", w.read(self.out / "result.json"))
        self.assertIn("Hand-edited", (self.out / "changes.diff").read_text())
        self.assertEqual(w.read(self.out / "result.json")["case_id"], "original-id")

    def test_contract_types_enum_and_limits(self):
        schema = {"type": "object", "required": ["a"], "properties": {"a": {"type": "integer", "enum": [1, 2]}}, "additionalProperties": False}
        errors, limits = w.validate_contract(schema, {"a": "bad", "extra": 1})
        self.assertEqual(len(errors), 3)
        self.assertFalse(limits)
        self.assertTrue(w.validate_contract({"properties": {"a": {"type": "string", "minLength": 4}}}, {"a": "x"})[1])

    def test_changed_source_prevents_complete(self):
        manifest = w.inventory(self.out / "editable")
        w.save(self.out / "build.json", {"status": "compiled", "input_manifest": manifest})
        (self.out / "editable/main.tex").write_text("Changed after build", encoding="utf-8")
        fields, review = self.root / "fields.json", self.root / "review.json"
        w.save(fields, {"custom": "real result"})
        w.save(review, {**{x: True for x in ["science_checked", "template_checked", "layout_checked", "contract_checked", "requirements_checked"]}, "sources": [{"source": "input/task.md:1"}], "notes": "Checked", "uncertainty": []})
        result, code = w.finalize(self.args(fields=str(fields), review=str(review)))
        self.assertEqual(code, 2)
        self.assertIn("Sources differ from latest build snapshot", result["uncertainty"])

    def test_failed_build_rejects_completed_alias(self):
        case = w.read(self.out / "input/case.json")
        case["output_contract"]["status"] = "Run status"
        w.save(self.out / "input/case.json", case)
        fields = self.root / "fields.json"
        w.save(fields, {"custom": "result", "status": "completed"})
        result, code = w.finalize(self.args(fields=str(fields), review=None))
        self.assertEqual(code, 2)
        self.assertEqual(w.read(self.out / "result.json")["status"], "partial")

    def test_deleted_pdf_prevents_complete(self):
        w.save(self.out / "build.json", {"status": "compiled", "input_manifest": w.inventory(self.out / "editable"), "pdf": "missing.pdf", "pdf_sha256": "old-hash"})
        result, code = w.finalize(self.args(fields=None, review=None))
        self.assertEqual(code, 2)
        self.assertIn("Build artifact missing or changed: pdf", result["uncertainty"])

    def test_status_contract_starts_partial(self):
        case = w.read(self.case)
        case["output_contract"]["status"] = "State"
        w.save(self.case, case)
        self.init_args.output = str(self.root / "second-output")
        w.init(self.init_args)
        self.assertEqual(w.read(self.root / "second-output/result.json")["status"], "partial")

    def test_timeout_keeps_actual_command_and_failure(self):
        import sys
        report = w.run_process([sys.executable, "-c", "import time; print('started', flush=True); time.sleep(5)"], self.root, 0.1)
        self.assertEqual(report["failure"], "timeout")
        self.assertIn("started", report["log"])

    def test_traditional_tex_log_preserves_line_and_uncertainty(self):
        rows = w.diagnose("! Undefined control sequence.\nl.12 m = \\fracc{x}{2}")
        self.assertEqual(rows[0]["line"], 12)
        self.assertIn("file_uncertainty", rows[0])


if __name__ == "__main__":
    unittest.main()
