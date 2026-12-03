"""Acceptance regressions from the independent review; synthetic inputs only."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "submission/scripts"))
import evidence_graph as eg


class ReviewRegressions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=PROJECT / "tests")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sample = eg.read(PROJECT / "submission/references/synthetic-example.json")
        eg.write(self.root / "corpus-manifest.json", self.sample["manifest"])
        for name, value in self.sample["materials"].items():
            eg.write(self.root / name, value)
        self.corpus = eg.prepare(self.root, self.sample["spec"])
        self.extraction = copy.deepcopy(self.sample["extraction"])
        # Entity mentions need not repeat the definition used for cross-paper identity.
        for node in self.extraction["nodes"]:
            if node["key"] == "method":
                node["evidence"][0]["quote"] = "Spectral method"
        self.graph = eg.build(self.corpus, self.extraction)
        self.path = {"kind": "path", "from": "paper-a:sample", "to": "paper-b:baseline", "max_hops": 2}

    def test_template_schema_named_fields_are_not_dropped(self):
        graph = copy.deepcopy(self.graph)
        graph["uncertainty"] = []
        for field in ("description", "type", "$ref", "properties"):
            with self.subTest(field=field):
                case = {"case_id": "template", "output_contract": {
                    "answer": {field: "Describe result", "sources": "List sources"}, "status": "status"}}
                payload = {"answer": {field: "Synthetic result"}, "status": "success",
                           "semantic_review": {"completed": True, "notes": "Synthetic fixture checked"}}
                result = eg.finalize(case, graph, self.sample["requests"], payload, input_root=self.root)
                self.assertEqual(result["answer"], {field: "Synthetic result", "sources": None})
                self.assertEqual(result["status"], "partial")
                self.assertIn({"unfilled_contract_fields": ["answer.sources"]}, result["_workflow"]["uncertainty"])

    def test_json_schema_properties_keep_schema_meaning(self):
        case = {"case_id": "schema", "output_contract": {"type": "object", "additionalProperties": False,
            "description": "Schema metadata, not an output field", "required": ["case_id", "answer", "status"],
            "properties": {"case_id": {"type": "string"}, "status": {"type": "string"},
                "answer": {"type": "object", "required": ["description", "sources"],
                           "properties": {"description": {"type": "string"}, "sources": {"type": "array"}}}}}}
        result = eg.finalize(case, self.graph, self.sample["requests"],
            {"answer": {"description": "Synthetic", "sources": []}, "status": "success"}, self.root / "workflow.json", self.root)
        self.assertEqual(set(result), {"case_id", "answer", "status"})
        self.assertEqual(result["answer"], {"description": "Synthetic", "sources": []})
        self.assertEqual(result["status"], "partial")
        with self.assertRaisesRegex(eg.Invalid, "contract_validation_failed"):
            eg.finalize(case, self.graph, self.sample["requests"],
                        {"answer": {"description": "Synthetic"}, "status": "success"}, input_root=self.root)

    def assert_alignment_proof(self, graph, result, expected_count):
        merges = result["subgraph"]["alignments"]
        self.assertEqual(len(merges), expected_count)
        self.assertTrue(all(a["decision"] == "merge" for a in merges))
        self.assertTrue({a["id"] for a in merges} <= {a["id"] for a in graph["alignments"]})
        key = lambda e: (e["source_id"], e["paragraph_id"], e["quote"])
        self.assertTrue({key(e) for a in merges for e in a["evidence"]} <= {key(e) for e in result["evidence"]})
        ids = {n["id"] for n in result["subgraph"]["nodes"]}
        self.assertTrue(all(a["left"] in ids and a["right"] in ids for a in merges))
        self.assertTrue(all(k in ids and v in ids for k, v in result["subgraph"]["redirects"].items()))

    def test_cross_paper_path_returns_identity_proof(self):
        result = eg.query(self.graph, self.path, self.root)
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["source_verification"]["status"], "verified")
        self.assert_alignment_proof(self.graph, result, 1)

    def test_transitive_alignment_chain_is_complete(self):
        sample = copy.deepcopy(self.sample)
        sample["manifest"]["papers"].append({"source_id": "paper-c", "doi": "synthetic:paper-c",
            "title": "Synthetic C", "authors": ["C"], "license": "CC0 synthetic fixture"})
        eg.write(self.root / "corpus-manifest.json", sample["manifest"])
        eg.write(self.root / "third.json", {"paragraphs": [
            {"paragraph_id": "c1", "text": "Spectral method (SM) estimates spectra."},
            {"paragraph_id": "c2", "text": "SM outperformed comparator C under protocol R."}]})
        sample["spec"]["sources"].append({"source_id": "paper-c", "manifest_pointer": "/papers/2",
            "paragraph_sets": [{"path": "third.json", "pointer": "/paragraphs"}]})
        ex = copy.deepcopy(self.extraction)
        for key, label, pid, quote in (("method", "Spectral method", "c1", "Spectral method"),
                                       ("baseline", "comparator C", "c2", "comparator C")):
            ex["nodes"].append({"key": key, "source_id": "paper-c", "label": label, "type": "method", "level": "concept",
                "evidence": [{"source_id": "paper-c", "paragraph_id": pid, "quote": quote}]})
        edge = copy.deepcopy(ex["edges"][2])
        edge.update(source_id="paper-c", **{"from": "paper-c:method", "to": "paper-c:baseline"},
                    conditions={"protocol": "R"}, evidence=[{"source_id": "paper-c", "paragraph_id": "c2",
                    "quote": "SM outperformed comparator C under protocol R."}])
        ex["edges"].append(edge)
        alignment = copy.deepcopy(ex["alignments"][0])
        alignment.update(left="paper-b:method", right="paper-c:method", evidence=[
            {"source_id": "paper-b", "paragraph_id": "b1", "quote": "Spectral method (SM) estimates spectra."},
            {"source_id": "paper-c", "paragraph_id": "c1", "quote": "Spectral method (SM) estimates spectra."}])
        ex["alignments"].append(alignment)
        graph = eg.build(eg.prepare(self.root, sample["spec"]), ex)
        result = eg.query(graph, {**self.path, "to": "paper-c:baseline"}, self.root)
        self.assertEqual(len(result["subgraph"]["edges"]), 2)
        self.assert_alignment_proof(graph, result, 2)

    def test_missing_merge_record_cannot_prove_path(self):
        self.graph["alignments"] = [a for a in self.graph["alignments"] if a["decision"] != "merge"]
        with self.assertRaisesRegex(eg.Invalid, "alignment.*proof"):
            eg.query(self.graph, self.path, self.root)

    def test_expanded_neighborhood_returns_identity_proof(self):
        result = eg.query(self.graph, {"kind": "neighborhood", "entity": "paper-a:method", "direction": "out"}, self.root)
        self.assert_alignment_proof(self.graph, result, 1)

    def test_alignment_evidence_counts_towards_limits(self):
        result = eg.query(self.graph, self.path, self.root)
        evidence = []
        for item in result["subgraph"]["nodes"] + result["subgraph"]["edges"]:
            eg.unique_extend(evidence, item["evidence"])
        with self.assertRaisesRegex(eg.Invalid, "max_evidence"):
            eg.query(self.graph, {**self.path, "limits": {"max_evidence": len(evidence)}}, self.root)

    def test_incremental_evidence_is_audited_and_idempotent(self):
        node = copy.deepcopy(self.extraction["nodes"][0])
        node["evidence"].append({"source_id": "paper-a", "paragraph_id": "a2", "quote": "SM outperformed baseline B"})
        patch = {"nodes": [node]}
        updated = eg.build(self.corpus, patch, self.graph)
        self.assertNotEqual(updated["changes"], self.graph["changes"])
        change = updated["changes"][-1]["updated_nodes"][0]
        self.assertEqual(change["id"], eg.uid("n_", ["paper-a", "method"]))
        self.assertEqual([e["quote"] for e in change["added_evidence"]], ["SM outperformed baseline B"])
        self.assertEqual(change["added_aliases"], [])
        self.assertEqual(updated, eg.build(self.corpus, patch, updated))

    def test_incremental_alias_is_audited_and_idempotent(self):
        node = copy.deepcopy(next(n for n in self.extraction["nodes"] if n["source_id"] == "paper-b" and n["key"] == "method"))
        node["aliases"] = [{"label": "SM", "evidence": [{"source_id": "paper-b", "paragraph_id": "b1", "quote": "Spectral method (SM)"}]}]
        patch = {"nodes": [node]}
        updated = eg.build(self.corpus, patch, self.graph)
        self.assertNotEqual(updated["changes"], self.graph["changes"])
        change = updated["changes"][-1]["updated_nodes"][0]
        self.assertEqual(change["added_evidence"], [])
        self.assertEqual([a["label"] for a in change["added_aliases"]], ["SM"])
        self.assertEqual(updated, eg.build(self.corpus, patch, updated))

    def test_uncertainty_only_update_is_audited(self):
        patch = {"uncertainty": ["Synthetic follow-up limitation"]}
        updated = eg.build(self.corpus, patch, self.graph)
        self.assertNotEqual(updated["changes"], self.graph["changes"])
        self.assertEqual(updated["changes"][-1]["added_uncertainty"], patch["uncertainty"])
        self.assertEqual(updated, eg.build(self.corpus, patch, updated))


if __name__ == "__main__":
    unittest.main()
