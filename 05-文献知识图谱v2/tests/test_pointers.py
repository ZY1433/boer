"""RFC 6901 anchors must be replayable without Python indexing extensions."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "submission/scripts/evidence_graph.py"
spec = importlib.util.spec_from_file_location("pointer_graph", SCRIPT)
kg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kg)


class PointerTests(unittest.TestCase):
    def test_array_index_grammar(self):
        for token in ("-1", "01", "+1", " 1", "1 ", "١", "-", "1.0"):
            with self.subTest(token=token), self.assertRaises(kg.Invalid):
                kg.pointer_value({"p": ["first", "last"]}, "/p/" + token)
        self.assertEqual(kg.pointer_value({"p": ["first", "last"]}, "/p/1"), "last")

    def test_escape_grammar(self):
        for key in ("~2", "~", "a~x"):
            with self.subTest(key=key), self.assertRaises(kg.Invalid):
                kg.pointer_value({key: "SYNTHETIC"}, "/" + key)

    def test_escaped_and_numeric_object_keys(self):
        document = {"a/b": {"~name": "SYNTHETIC 中文"}, "~1": "tilde one", "-1": "object key", "01": "leading zero key"}
        for pointer, expected in (("/a~1b/~0name", "SYNTHETIC 中文"), ("/~01", "tilde one"),
                                  ("/-1", "object key"), ("/01", "leading zero key")):
            self.assertEqual(kg.pointer_value(document, pointer), expected)
        self.assertEqual(kg.pointer_value("whole text", ""), "whole text")

    def test_missing_out_of_range_and_scalar_traversal(self):
        for data, pointer in (({"p": ["text"]}, "/p/1"), ({"p": "text"}, "/p/0"), ({}, "/missing")):
            with self.subTest(pointer=pointer), self.assertRaises(kg.Invalid):
                kg.pointer_value(data, pointer)

    def test_bad_anchor_cli_does_not_replace_valid_catalog(self):
        (ROOT / ".tmp").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as directory:
            root = Path(directory)
            (root / "paper.json").write_text(json.dumps({"p": ["SYNTHETIC first", "SYNTHETIC last"]}), encoding="utf-8")
            corpus = {"case_id": "synthetic-pointer", "sources": [{"id": "a", "path": "paper.json", "paragraphs": [
                {"id": "p", "locator": {"pointer": "/p/0"}}]}]}
            out = root / "catalog.json"
            kg.write_json(out, kg.catalog(corpus, root))
            previous = out.read_bytes()
            corpus["sources"][0]["paragraphs"][0]["locator"]["pointer"] = "/p/-1"
            kg.write_json(root / "corpus.json", corpus)
            proc = subprocess.run([sys.executable, "-X", "utf8", "-B", str(SCRIPT), "catalog", "--corpus", str(root / "corpus.json"),
                                   "--source-root", str(root), "--out", str(out)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(proc.returncode, 2, proc.stdout)
            self.assertEqual(json.loads(proc.stderr)["status"], "error")
            self.assertEqual(out.read_bytes(), previous)


if __name__ == "__main__":
    unittest.main()
