"""Malformed generated JSON must produce actionable CLI errors, not tracebacks."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "submission/scripts/evidence_graph.py"
EXAMPLES = ROOT / "submission/examples"
spec = importlib.util.spec_from_file_location("input_graph", SCRIPT)
kg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kg)


class InputErrorTests(unittest.TestCase):
    def setUp(self):
        (ROOT / ".tmp").mkdir(exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / ".tmp")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        graph = kg.build(kg.read_json(EXAMPLES / "corpus.json"), kg.read_json(EXAMPLES / "records.json"), EXAMPLES)
        self.data = {"graph": graph, "case": kg.read_json(EXAMPLES / "case.json"),
                     "answers": kg.read_json(EXAMPLES / "answers.json"),
                     "specs": kg.read_json(EXAMPLES / "queries.json"), "records": kg.read_json(EXAMPLES / "records.json")}
        self.data["queries"] = kg.query_batch(graph, self.data["specs"])

    def invoke(self, command, data, names, extra=()):
        args = [sys.executable, "-X", "utf8", "-B", str(SCRIPT), command]
        for name in names:
            path = self.root / (name + ".json")
            kg.write_json(path, data[name])
            args.extend(["--" + name, str(path)])
        out = self.root / "out.json"
        checkpoint = {"case_id": "synthetic-example-only", "status": "partial", "reason": "Current synthetic checkpoint"}
        kg.write_json(out, checkpoint)
        args.extend(extra)
        args.extend(["--out", str(out)])
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        error = json.loads(proc.stderr)
        self.assertEqual(error["status"], "error")
        self.assertTrue(error["reason"])
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(kg.read_json(out), checkpoint)

    def test_query_text_and_identifier_types(self):
        for key, value in (("term", 7), ("term", None), ("node_id", []), ("source_id", {}), ("relation", False)):
            with self.subTest(key=key, value=value):
                data = copy.deepcopy(self.data)
                data["specs"] = [{"id": "q", "kind": "neighbors", "question": "Synthetic", "term": "Foil assay", key: value}]
                self.invoke("query", data, ("graph", "specs"))

    def test_finalization_object_inputs(self):
        for name in ("case", "graph", "queries", "answers"):
            with self.subTest(name=name):
                data = copy.deepcopy(self.data)
                data[name] = []
                self.invoke("finalize", data, ("case", "graph", "queries", "answers"))

    def test_query_graph_nested_types(self):
        for field, value in (("redirects", []), ("nodes", [None])):
            with self.subTest(field=field):
                data = copy.deepcopy(self.data)
                data["graph"][field] = value
                self.invoke("query", data, ("graph", "specs"))
        data = copy.deepcopy(self.data)
        data["graph"]["nodes"][0]["aliases"] = [7]
        self.invoke("query", data, ("graph", "specs"))

    def test_invalid_base_is_not_treated_as_new_graph(self):
        for base in ([], {}, {"schema_version": "1.0", "case_id": "synthetic-example-only", "sources": [], "records": []}):
            with self.subTest(base=base):
                data = dict(self.data, base=base)
                self.invoke("build", data, ("records", "base"),
                            ("--corpus", str(EXAMPLES / "corpus.json"), "--source-root", str(EXAMPLES)))

    def test_review_must_be_an_object(self):
        data = dict(self.data, review=["invalid"])
        self.invoke("finalize", data, ("case", "graph", "queries", "answers", "review"))

    def test_export_validates_rows_before_writing(self):
        graph = copy.deepcopy(self.data["graph"])
        graph["edges"] = [None]
        kg.write_json(self.root / "graph.json", graph)
        out = self.root / "export"
        out.mkdir()
        (out / "nodes.csv").write_text("previous nodes", encoding="utf-8")
        proc = subprocess.run([sys.executable, "-X", "utf8", "-B", str(SCRIPT), "export", "--graph", str(self.root / "graph.json"),
                               "--out-dir", str(out)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertEqual(json.loads(proc.stderr)["status"], "error")
        self.assertEqual((out / "nodes.csv").read_text(encoding="utf-8"), "previous nodes")

    def test_non_json_numbers_fail_at_read_boundary(self):
        for number in ("NaN", "Infinity", "-Infinity", "1e9999"):
            with self.subTest(number=number):
                path = self.root / "bad.json"
                path.write_text('{"value":' + number + '}', encoding="utf-8")
                with self.assertRaises(kg.Invalid):
                    kg.read_json(path)

    def test_library_roots_fail_explicitly(self):
        for call in (lambda: kg.run_query([], {}), lambda: kg.run_query(self.data["graph"], []),
                     lambda: kg.combine_records([], {}), lambda: kg.export_csv([], self.root / "bad-export")):
            with self.subTest(call=call), self.assertRaises(kg.Invalid):
                call()


if __name__ == "__main__":
    unittest.main()
