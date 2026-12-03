"""Synthetic regressions for checkpoints and CLI failure diagnostics."""
import contextlib
import io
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


class RuntimeReliability(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=PROJECT / "tests")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.inputs = self.root / "input"
        self.case = self.inputs / "case.json"
        self.output = self.root / "output/result.json"
        eg.write(self.case, {"case_id": "synthetic-runtime", "output_contract": {"answer": "answer", "status": "status"}})

    def cli(self, *args):
        return subprocess.run([sys.executable, "-B", "-X", "utf8", str(PROJECT / "submission/scripts/evidence_graph.py"),
                               *map(str, args)], cwd=self.root, capture_output=True, encoding="utf-8")

    def test_auto_discovers_task_next_to_case(self):
        (self.inputs / "task.md").write_text("Synthetic input task", encoding="utf-8")
        result = self.cli("inspect", "--case", self.case, "--out", self.output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Synthetic input task", result.stdout)

    def test_auto_discovers_task_in_case_parent_directory(self):
        (self.root / "task.md").write_text("Synthetic workspace task", encoding="utf-8")
        result = self.cli("inspect", "--case", self.case, "--out", self.output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Synthetic workspace task", result.stdout)

    def test_explicit_missing_task_preserves_checkpoint_and_diagnostic(self):
        (self.inputs / "task.md").write_text("Must not replace an explicitly selected task", encoding="utf-8")
        result = self.cli("inspect", "--case", self.case, "--task", self.root / "missing.md", "--out", self.output)
        self.assertEqual(result.returncode, 2)
        checkpoint = eg.read(self.output)
        self.assertEqual(checkpoint["case_id"], "synthetic-runtime")
        self.assertEqual(checkpoint["status"], "partial")
        diagnostic = eg.read(self.output.with_name("inspect-diagnostics.json"))
        self.assertEqual(diagnostic["status"], "error")
        self.assertIn("missing.md", diagnostic["error"])
        self.assertIn("Traceback", diagnostic["traceback"])

    def test_failed_inspection_does_not_replace_existing_result(self):
        previous = {"case_id": "synthetic-runtime", "answer": "Existing reviewed result", "status": "success"}
        eg.write(self.output, previous)
        eg.write(self.output.with_name("workflow.json"), {"status": "success", "marker": "existing"})
        before = self.output.read_bytes()
        result = self.cli("inspect", "--case", self.case, "--task", self.root / "missing.md", "--out", self.output)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.output.read_bytes(), before)
        self.assertEqual(eg.read(self.output.with_name("workflow.json"))["marker"], "existing")

    def test_unreadable_case_keeps_diagnostic_without_inventing_case_id(self):
        result = self.cli("inspect", "--case", self.root / "absent.json", "--out", self.output)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.output.exists())
        self.assertEqual(eg.read(self.output.with_name("inspect-diagnostics.json"))["exception_type"], "FileNotFoundError")

    def test_finalization_input_failure_still_has_checkpoint(self):
        result = self.cli("finalize", "--case", self.case, "--graph", self.root / "absent-graph.json",
                          "--queries", self.root / "queries.json", "--payload", self.root / "payload.json", "--out", self.output)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(eg.read(self.output)["case_id"], "synthetic-runtime")
        self.assertEqual(eg.read(self.output)["status"], "partial")
        self.assertIn("absent-graph", eg.read(self.output.with_name("finalize-diagnostics.json"))["error"])

    def test_unexpected_error_records_original_traceback(self):
        target = self.root / "work/corpus.json"
        spec = self.root / "spec.json"
        eg.write(spec, {})
        with patch.object(sys, "argv", ["evidence_graph.py", "prepare", "--spec", str(spec), "--out", str(target)]), \
                patch.object(eg, "prepare", side_effect=RuntimeError("synthetic unexpected failure")), \
                contextlib.redirect_stderr(io.StringIO()):
            code = eg.main()
        self.assertEqual(code, 1)
        diagnostic = eg.read(target.with_name("prepare-diagnostics.json"))
        self.assertEqual(diagnostic["exception_type"], "RuntimeError")
        self.assertIn("synthetic unexpected failure", diagnostic["traceback"])


if __name__ == "__main__":
    unittest.main()
