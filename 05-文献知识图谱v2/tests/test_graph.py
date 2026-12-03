"""Synthetic behavior tests; none are official task cases or performance scores."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
(ROOT / ".tmp").mkdir(exist_ok=True)
SCRIPT = ROOT / "submission/scripts/evidence_graph.py"
EXAMPLES = ROOT / "submission/examples"
spec = importlib.util.spec_from_file_location("evidence_graph", SCRIPT)
kg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kg)


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.corpus = kg.read_json(EXAMPLES / "corpus.json")
        self.records = kg.read_json(EXAMPLES / "records.json")

    def graph(self):
        return kg.build(self.corpus, self.records, EXAMPLES)

    def test_grounded_graph_and_conservative_alignment(self):
        graph = self.graph()
        self.assertEqual(len(graph["nodes"]), 5)
        self.assertEqual(len(graph["edges"]), 5)
        self.assertEqual(graph["redirects"], {"m-b": "m-a", "y-b": "y-a"})
        self.assertNotIn("s-b", graph["redirects"])
        for item in graph["nodes"] + graph["edges"]:
            for evidence in item["evidence"]:
                source = next(s for s in graph["sources"] if s["id"] == evidence["source_id"])
                p = next(p for p in source["paragraphs"] if p["id"] == evidence["paragraph_id"])
                self.assertEqual(p["text"][evidence["start"]:evidence["end"]], evidence["quote"])

    def test_reject_invented_quote_and_false_source(self):
        for field, value in (("quote", "imaginary measurement"), ("source_id", "missing-paper"), ("paragraph_id", "fake")):
            with self.subTest(field=field):
                records = copy.deepcopy(self.records)
                records["nodes"][0]["evidence"][0][field] = value
                with self.assertRaises(kg.Invalid):
                    kg.build(self.corpus, records, EXAMPLES)

    def test_reject_ungrounded_mention(self):
        self.records["nodes"][0]["evidence"][0]["mention"] = "Invented assay"
        with self.assertRaisesRegex(kg.Invalid, "mention absent"):
            self.graph()

    def test_repeated_quotes_need_explicit_character_offset(self):
        paragraphs = {("s", "p"): ({"text": "A A", "locator": {"start": 0, "end": 3}}, "hash")}
        ev = {"source_id": "s", "paragraph_id": "p", "quote": "A"}
        with self.assertRaisesRegex(kg.Invalid, "repeated quote"):
            kg.grounded([ev], paragraphs, "test")
        ev["start"] = 2
        self.assertEqual(kg.grounded([ev], paragraphs, "test")[0]["end"], 3)
        ev["start"] = 1
        with self.assertRaisesRegex(kg.Invalid, "offset mismatch"):
            kg.grounded([ev], paragraphs, "test")

    def test_cross_paper_instance_merge_rejected(self):
        self.records["alignments"][2]["decision"] = "merge"
        with self.assertRaisesRegex(kg.Invalid, "instances across papers"):
            self.graph()

    def test_instance_cannot_directly_smuggle_multiple_sources(self):
        self.records["nodes"][1]["evidence"].extend(self.records["nodes"][4]["evidence"])
        with self.assertRaisesRegex(kg.Invalid, "instance cannot span"):
            self.graph()

    def test_transitive_conflicting_decisions_rejected(self):
        decision = copy.deepcopy(self.records["alignments"][0])
        decision.update(id="separate-method", decision="keep_separate")
        self.records["alignments"].append(decision)
        with self.assertRaisesRegex(kg.Invalid, "merge contradicts"):
            self.graph()

    def test_duplicate_and_dangling_ids_rejected(self):
        self.records["nodes"].append(self.records["nodes"][0])
        with self.assertRaisesRegex(kg.Invalid, "duplicate"):
            self.graph()
        self.records["nodes"].pop()
        self.records["edges"][0]["object"] = "unknown"
        with self.assertRaisesRegex(kg.Invalid, "dangling"):
            self.graph()

    def test_relation_requires_endpoint_mention_in_its_source(self):
        self.records["edges"][0]["subject"] = "s-b"
        with self.assertRaisesRegex(kg.Invalid, "endpoint lacks"):
            self.graph()

    def test_direction_negation_hypothesis_conditions_survive_query(self):
        graph = self.graph()
        q = {"id": "q", "question": "synthetic", "kind": "neighbors", "node_id": "m-b", "direction": "out"}
        result = kg.run_query(graph, q)
        self.assertEqual({e["id"] for e in result["edges"]}, {"e-yield-a", "e-yield-b", "e-st-b"})
        negative = next(e for e in result["edges"] if e["id"] == "e-yield-b")
        self.assertEqual(negative["polarity"], "negated")
        self.assertIn("60 C", negative["conditions"])
        q.update(attribution="direct", polarity="affirmed")
        self.assertEqual([e["id"] for e in kg.run_query(graph, q)["edges"]], ["e-yield-a"])
        q["direction"] = "in"
        self.assertEqual({e["id"] for e in kg.run_query(graph, q)["edges"]}, {"e-use-a", "e-use-b"})

    def test_shared_and_no_result(self):
        queries = kg.query_batch(self.graph(), kg.read_json(EXAMPLES / "queries.json"))
        shared = queries["results"][1]
        self.assertTrue({"m-a", "y-a"} <= {n["id"] for n in shared["nodes"]})
        self.assertEqual(set(shared["matched_node_ids"]), {"m-a", "y-a"})
        self.assertEqual(queries["results"][3]["status"], "no_result")
        self.assertTrue(queries["results"][3]["uncertainty"])

    def test_duplicate_paper_formats_not_cross_paper_evidence(self):
        self.corpus["sources"][0]["doi"] = "https://doi.org/10.synthetic/ABC"
        self.corpus["sources"][1]["doi"] = "doi:10.synthetic/abc"
        with self.assertRaisesRegex(kg.Invalid, "same DOI"):
            self.graph()
        for source in self.corpus["sources"]:
            source["doi"] = None
        self.corpus["sources"][1]["path"] = "paper-a.json"
        with self.assertRaisesRegex(kg.Invalid, "same original file"):
            self.graph()

    def test_shared_unknown_source_is_no_result(self):
        query = {"id": "q", "question": "synthetic", "kind": "shared", "source_id": "missing"}
        result = kg.run_query(self.graph(), query)
        self.assertEqual(result["status"], "no_result")
        self.assertEqual(result["nodes"], [])

    def test_invalid_query_filter_is_error_not_empty_answer(self):
        q = {"id": "q", "question": "synthetic", "kind": "neighbors", "node_id": "m-a", "direction": "forward"}
        with self.assertRaises(kg.Invalid):
            kg.run_query(self.graph(), q)

    def test_incremental_identity_and_idempotence(self):
        initial_corpus = copy.deepcopy(self.corpus)
        initial_corpus["sources"] = initial_corpus["sources"][:1]
        initial = {"nodes": self.records["nodes"][:3], "edges": self.records["edges"][:2]}
        graph_a = kg.build(initial_corpus, initial, EXAMPLES)
        graph_ab = kg.build(self.corpus, self.records, EXAMPLES, graph_a)
        self.assertEqual(graph_ab["redirects"]["m-b"], "m-a")
        self.assertTrue({e["id"] for e in graph_a["edges"]} <= {e["id"] for e in graph_ab["edges"]})
        self.assertEqual(len(graph_ab["change_records"]), 2)
        self.assertEqual(kg.build(self.corpus, self.records, EXAMPLES, graph_ab), graph_ab)

    def test_prior_records_are_immutable(self):
        graph = self.graph()
        self.records["edges"][0]["polarity"] = "negated"
        with self.assertRaisesRegex(kg.Invalid, "immutable"):
            kg.build(self.corpus, self.records, EXAMPLES, graph)

    def test_source_revision_not_silently_overwritten(self):
        graph = self.graph()
        self.corpus["sources"][0]["title"] = "Different paper"
        with self.assertRaisesRegex(kg.Invalid, "base source changed"):
            kg.build(self.corpus, self.records, EXAMPLES, graph)

    def test_hash_missing_material_and_path_escape(self):
        for path, sha in (("../outside.json", None), ("not-here.json", None), ("paper-a.json", "0" * 64)):
            corpus = copy.deepcopy(self.corpus)
            corpus["sources"][0]["path"] = path
            corpus["sources"][0]["sha256"] = sha
            with self.assertRaises(kg.Invalid):
                kg.catalog(corpus, EXAMPLES)

    def test_xml_and_text_locators(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as directory:
            root = Path(directory)
            (root / "paper.xml").write_text('<article><p id="p1">H<sub>2</sub>O method.</p></article>', encoding="utf-8")
            (root / "paper.txt").write_text("中文 paragraph", encoding="utf-8")
            corpus = {"case_id": "synthetic", "sources": [
                {"id": "x", "path": "paper.xml", "paragraphs": [{"id": "p1", "locator": {"xml_id": "p1"}}]},
                {"id": "t", "path": "paper.txt", "paragraphs": [{"id": "chars", "locator": {"start": 0, "end": 2}}]}
            ]}
            cat = kg.catalog(corpus, root)
            self.assertEqual(cat["sources"][0]["paragraphs"][0]["text"], "H2O method.")
            self.assertEqual(cat["sources"][1]["paragraphs"][0]["text"], "中文")

    def test_conflicts_return_original_edges_and_evidence(self):
        # Synthetic declaration tests storage, not a scientific conclusion about different temperatures.
        self.records["conflicts"] = [{"id": "test-conflict", "edge_ids": ["e-yield-a", "e-yield-b"], "reason": "Synthetic conflict storage probe only"}]
        result = kg.run_query(self.graph(), {"id": "q", "question": "synthetic", "kind": "conflicts"})
        self.assertEqual(len(result["edges"]), 2)
        self.assertEqual(len(result["conflicts"]), 1)
        self.assertTrue(result["evidence"])

    def test_final_contract_fields_and_stale_query(self):
        graph = self.graph()
        queries = kg.query_batch(graph, kg.read_json(EXAMPLES / "queries.json"))
        case = kg.read_json(EXAMPLES / "case.json")
        answers = kg.read_json(EXAMPLES / "answers.json")
        final = kg.finalize(case, graph, queries, answers)
        self.assertEqual(final["custom_case_field"], answers["custom_case_field"])
        self.assertTrue(set(case["output_contract"]["required"]) <= set(final))
        del answers["custom_case_field"]
        with self.assertRaisesRegex(kg.Invalid, "missing output_contract"):
            kg.finalize(case, graph, queries, answers)
        graph["edges"][0]["conditions"] = "tampered"
        with self.assertRaisesRegex(kg.Invalid, "stale"):
            kg.finalize(case, graph, queries, answers)

    def test_cli_failure_preserves_previous_output(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as directory:
            root = Path(directory)
            out = root / "graph.json"
            out.write_text("previous partial", encoding="utf-8")
            bad = root / "bad.json"
            bad.write_text('{"nodes":[],"nodes":[]}', encoding="utf-8")
            proc = subprocess.run([sys.executable, str(SCRIPT), "build", "--corpus", str(EXAMPLES / "corpus.json"),
                                   "--source-root", str(EXAMPLES), "--records", str(bad), "--out", str(out)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(json.loads(proc.stderr)["status"], "error")
            self.assertEqual(out.read_text(encoding="utf-8"), "previous partial")

    def test_strict_contract_adds_no_internal_fields(self):
        graph = self.graph()
        queries = kg.query_batch(graph, kg.read_json(EXAMPLES / "queries.json"))
        answers = kg.read_json(EXAMPLES / "answers.json")
        allowed = set(answers) | {"case_id"}
        case = {"case_id": graph["case_id"], "output_contract": {"type": "object", "properties": {k: {} for k in allowed},
                "required": sorted(allowed), "additionalProperties": False}}
        result = kg.finalize(case, graph, queries, answers)
        self.assertEqual(set(result), allowed)
        del case["output_contract"]["properties"]["semantic_review"]
        case["output_contract"]["required"].remove("semantic_review")
        self.assertNotIn("semantic_review", kg.finalize(case, graph, queries, answers))

    def test_query_results_must_be_complete_and_replayable(self):
        graph = self.graph()
        case = kg.read_json(EXAMPLES / "case.json")
        answers = kg.read_json(EXAMPLES / "answers.json")
        queries = kg.query_batch(graph, kg.read_json(EXAMPLES / "queries.json"))
        for results in ([{}, {}, {}], [queries["results"][0]] * 3):
            corrupted = dict(queries, results=results)
            with self.assertRaises(kg.Invalid):
                kg.finalize(case, graph, corrupted, answers)
        queries["results"][0]["evidence"] = []
        with self.assertRaisesRegex(kg.Invalid, "deterministic replay"):
            kg.finalize(case, graph, queries, answers)

    def test_nested_contract_types_and_unsupported_constraints(self):
        with self.assertRaisesRegex(kg.Invalid, "expected type"):
            kg.validate_schema({"items": [{"count": "3"}]}, {"type": "object", "properties": {
                "items": {"type": "array", "items": {"type": "object", "properties": {"count": {"type": "integer"}}}}}})
        with self.assertRaisesRegex(kg.Invalid, "unsupported schema"):
            kg.validate_schema("anything", {"type": "string", "pattern": "x+"})


if __name__ == "__main__":
    (ROOT / ".tmp").mkdir(exist_ok=True)
    unittest.main()
