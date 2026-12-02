"""Synthetic invariants, not formal-case performance evaluation."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from xml.etree import ElementTree as ET

sys.dont_write_bytecode = True
PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "submission" / "scripts"))
import evidence_graph as eg


class EvidenceGraphTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=PROJECT / "tests")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sample = eg.read(PROJECT / "submission" / "references" / "synthetic-example.json")
        eg.write(self.root / "corpus-manifest.json", self.sample["manifest"])
        for name, value in self.sample["materials"].items():
            eg.write(self.root / name, value)
        self.corpus = eg.prepare(self.root, self.sample["spec"])
        self.extract = self.sample["extraction"]
        self.graph = eg.build(self.corpus, self.extract)

    def reject(self, data):
        with self.assertRaises(eg.Invalid):
            eg.build(self.corpus, data)

    def test_unknown_source(self):
        self.extract["nodes"][0]["source_id"] = "absent"
        self.reject(self.extract)

    def test_unknown_paragraph(self):
        self.extract["nodes"][0]["evidence"][0]["paragraph_id"] = "absent"
        self.reject(self.extract)

    def test_nonverbatim_quote(self):
        self.extract["edges"][0]["evidence"][0]["quote"] = "Invented evidence"
        self.reject(self.extract)

    def test_quote_wrong_source(self):
        self.extract["nodes"][0]["evidence"][0].update(source_id="paper-b", paragraph_id="b1")
        self.reject(self.extract)

    def test_missing_evidence(self):
        self.extract["edges"][0]["evidence"] = []
        self.reject(self.extract)

    def test_dangling_endpoint(self):
        self.extract["edges"][0]["to"] = "missing"
        self.reject(self.extract)

    def test_cross_paper_edge_rejected(self):
        self.extract["edges"][0]["to"] = "paper-b:method"
        self.reject(self.extract)

    def test_instances_never_merge(self):
        self.extract["alignments"][1].update(decision="merge", basis="definition_match")
        self.reject(self.extract)

    def test_name_only_merge_rejected(self):
        self.extract["alignments"][0]["basis"] = "name_only"
        self.reject(self.extract)

    def test_alignment_requires_both_sources(self):
        self.extract["alignments"][0]["evidence"] = self.extract["alignments"][0]["evidence"][:1]
        self.reject(self.extract)

    def test_direction_and_conditions(self):
        result = eg.query(self.graph, self.sample["requests"][1])
        self.assertEqual(len(result["subgraph"]["edges"]), 1)
        edge = result["subgraph"]["edges"][0]
        self.assertEqual(edge["from"], eg.uid("n_", ["paper-a", "method"]))
        self.assertEqual(edge["to"], eg.uid("n_", ["paper-a", "baseline"]))
        self.assertEqual(edge["conditions"]["value"], "0.90 versus 0.80")
        reverse = eg.query(self.graph, {"kind":"path", "from":"paper-a:baseline", "to":"paper-a:sample"})
        self.assertEqual(reverse["status"], "no_match")

    def test_negative_and_cited_retained(self):
        negative = eg.query(self.graph, {"kind":"relations", "filters":{"polarity":"negative"}})
        self.assertEqual(negative["subgraph"]["edges"][0]["source_id"], "paper-b")
        cited = eg.query(self.graph, {"kind":"relations", "filters":{"attribution":"cited"}})
        self.assertEqual(cited["subgraph"]["edges"][0]["polarity"], "uncertain")

    def test_three_queries_and_empty(self):
        results = [eg.query(self.graph, q) for q in self.sample["requests"]]
        self.assertTrue(all(r["evidence"] and r["subgraph"]["nodes"] for r in results[:3]))
        self.assertEqual(results[-1]["status"], "no_match")
        self.assertEqual(results[-1]["evidence"], [])
        self.assertTrue(results[-1]["uncertainty"])

    def test_same_label_samples_stay_distinct(self):
        samples = [n for n in self.graph["nodes"] if n["label"] == "Sample X"]
        self.assertEqual(len(samples), 2)
        self.assertNotEqual(eg.canonical(self.graph, samples[0]["id"]), eg.canonical(self.graph, samples[1]["id"]))

    def test_repeat_import_idempotent(self):
        self.assertEqual(self.graph, eg.build(self.corpus, self.extract, self.graph))

    def test_incremental_preserves_ids(self):
        a_corpus = {**self.corpus, "sources":self.corpus["sources"][:1], "paragraphs":[p for p in self.corpus["paragraphs"] if p["source_id"] == "paper-a"]}
        a_extract = {"nodes":[n for n in self.extract["nodes"] if n["source_id"] == "paper-a"], "edges":[e for e in self.extract["edges"] if e["source_id"] == "paper-a"]}
        first = eg.build(a_corpus, a_extract)
        after = eg.build(self.corpus, self.extract, first)
        old = {n["id"] for n in first["nodes"]}
        self.assertTrue(old <= {n["id"] for n in after["nodes"]})
        method = eg.uid("n_", ["paper-a", "method"])
        self.assertEqual(eg.canonical(after, method), method)

    def test_manifest_append_third_paper(self):
        self.sample["manifest"]["papers"].append({"source_id":"paper-c","doi":"synthetic:c","title":"C","authors":["C"],"license":"CC0"})
        eg.write(self.root / "corpus-manifest.json", self.sample["manifest"])
        eg.write(self.root / "c.json", {"paragraphs":[{"paragraph_id":"c1","text":"Method Z is reported."}]})
        self.sample["spec"]["sources"].append({"source_id":"paper-c","manifest_pointer":"/papers/2","paragraph_sets":[{"path":"c.json","pointer":"/paragraphs"}]})
        corpus = eg.prepare(self.root, self.sample["spec"])
        extra = {"nodes":[{"key":"z","source_id":"paper-c","label":"Z","type":"method","level":"concept","evidence":[{"source_id":"paper-c","paragraph_id":"c1","quote":"Method Z is reported."}]}]}
        after = eg.build(corpus, extra, self.graph)
        self.assertEqual(len(after["sources"]), 3)
        self.assertEqual(after["nodes"][:7], self.graph["nodes"])

    def test_existing_source_change_rejected(self):
        self.corpus["paragraphs"][0]["text"] += " CHANGED"
        with self.assertRaises(eg.Invalid):
            eg.build(self.corpus, {}, self.graph)

    def test_duplicate_doi_not_cross_paper(self):
        self.sample["manifest"]["papers"][1]["doi"] = "synthetic:paper-a"
        eg.write(self.root / "corpus-manifest.json", self.sample["manifest"])
        with self.assertRaises(eg.Invalid):
            eg.prepare(self.root, self.sample["spec"])

    def test_metadata_not_propagated(self):
        self.assertEqual(self.corpus["sources"][1]["authors"], ["Example B"])
        self.assertNotEqual(self.corpus["sources"][0]["doi"], self.corpus["sources"][1]["doi"])

    def test_fake_page_rejected(self):
        self.sample["spec"]["sources"][0]["paragraph_sets"][0]["location_kind"] = "pdf_page"
        with self.assertRaises(eg.Invalid):
            eg.prepare(self.root, self.sample["spec"])

    def test_hash_mismatch(self):
        self.sample["spec"]["sources"][0]["paragraph_sets"][0]["expected_sha256"] = "0" * 64
        with self.assertRaises(eg.Invalid):
            eg.prepare(self.root, self.sample["spec"])

    def test_output_unknown_fields_and_case_id(self):
        self.sample["case"]["output_contract"]["nested"] = {"new_field":"string"}
        payload = {**self.sample["payload"], "case_id":"fake", "status":"success"}
        result = eg.finalize(self.sample["case"], self.graph, self.sample["requests"], payload)
        self.assertEqual(result["case_id"], self.sample["case"]["case_id"])
        self.assertEqual(result["nested"], {"new_field":None})
        self.assertEqual(result["status"], "partial")

    def test_strict_contract_sidecar(self):
        case = {"case_id":"strict", "output_contract":{"type":"object","additionalProperties":False,"required":["case_id","answer","status"],"properties":{"case_id":{"type":"string"},"answer":{"type":"string"},"status":{"type":"string"}}}}
        result = eg.finalize(case, self.graph, self.sample["requests"], {"answer":"synthetic", "status":"success"}, self.root / "workflow.json")
        self.assertEqual(set(result), {"case_id","answer","status"})
        self.assertEqual(result["status"], "partial")
        self.assertEqual(eg.read(self.root / "workflow.json")["status"], "partial")

    def test_contract_nested_cannot_disappear(self):
        with self.assertRaises(eg.Invalid):
            eg.merge_fields({"a":{"b":None}}, {"a":None})

    def test_exports_parse_and_keep_evidence(self):
        eg.export(self.graph, self.root / "out")
        tree = ET.parse(self.root / "out" / "graph.graphml")
        self.assertEqual(len(tree.findall(".//{*}edge")), 5)
        self.assertEqual(eg.read(self.root / "out" / "graph.json"), self.graph)
        self.assertIn("a1", (self.root / "out" / "edges.csv").read_text(encoding="utf-8"))

    def test_xml_preserves_id_and_linearization(self):
        (self.root / "source.xml").write_text('<article><body><p id="x1">Use H<sub>2</sub>O.</p></body></article>', encoding="utf-8")
        spec = copy.deepcopy(self.sample["spec"])
        spec["sources"] = spec["sources"][:1]
        spec["sources"][0]["paragraph_sets"] = [{"path":"source.xml"}]
        corpus = eg.prepare(self.root, spec)
        self.assertEqual(corpus["paragraphs"][0]["text"], "Use H2O.")
        self.assertEqual(corpus["paragraphs"][0]["paragraph_id"], "x1")
        self.assertEqual(corpus["paragraphs"][0]["location_kind"], "jats_paragraph")

    def test_cli_error_does_not_overwrite_result(self):
        eg.write(self.root / "corpus.json", self.corpus)
        self.extract["edges"][0]["to"] = "missing"
        eg.write(self.root / "bad.json", self.extract)
        target = self.root / "result.json"
        target.write_text('{"sentinel":true}', encoding="utf-8")
        command = [sys.executable, "-B", str(PROJECT / "submission/scripts/evidence_graph.py"), "build", "--corpus", str(self.root / "corpus.json"), "--extraction", str(self.root / "bad.json"), "--out", str(target)]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(eg.read(target), {"sentinel":True})

    def test_original_source_recheck(self):
        report = eg.verify_sources(self.graph, self.root)
        self.assertEqual(report["status"], "verified")
        self.assertEqual(report["paragraph_count"], 5)
        result = eg.query(self.graph, self.sample["requests"][-1], self.root)
        self.assertEqual(result["status"], "no_match")
        self.assertEqual(result["source_verification"]["status"], "verified")

    def test_self_consistent_forgery_rejected_by_original(self):
        forged = copy.deepcopy(self.graph)
        # Graph and all quotes agree with one another, but not the actual paper.
        text = json.dumps(forged).replace("20 C", "99 C")
        forged = json.loads(text)
        self.assertTrue(eg.validate_graph(forged)["valid"])
        with self.assertRaisesRegex(eg.Invalid, "paragraph_mismatch"):
            eg.verify_sources(forged, self.root)

    def test_changed_source_file_rejected(self):
        path = self.root / "primary-material.json"
        path.write_text(path.read_text(encoding="utf-8").replace("20 C", "99 C"), encoding="utf-8")
        with self.assertRaisesRegex(eg.Invalid, "hash_mismatch"):
            eg.query(self.graph, self.sample["requests"][-1], self.root)

    def test_custom_json_keys_rechecked(self):
        eg.write(self.root / "custom.json", {"blocks":[{"pid":"z1","body":"Actual custom text.","paper":"paper-a"}]})
        spec = copy.deepcopy(self.sample["spec"])
        spec["sources"] = spec["sources"][:1]
        spec["sources"][0]["paragraph_sets"] = [{"path":"custom.json","pointer":"/blocks","id_key":"pid","text_key":"body","source_key":"paper","source_value":"paper-a"}]
        graph = eg.build(eg.prepare(self.root, spec), {})
        self.assertEqual(eg.verify_sources(graph, self.root)["status"], "verified")
        graph["paragraphs"][0]["mapping"]["source_value"] = "paper-b"
        with self.assertRaisesRegex(eg.Invalid, "source_filter_mismatch"):
            eg.verify_sources(graph, self.root)

    def test_xml_recheck_and_unique_locator(self):
        (self.root / "source.xml").write_text('<article><p id="x1">Use H<sub>2</sub>O.</p></article>', encoding="utf-8")
        spec = copy.deepcopy(self.sample["spec"])
        spec["sources"] = spec["sources"][:1]
        spec["sources"][0]["paragraph_sets"] = [{"path":"source.xml"}]
        graph = eg.build(eg.prepare(self.root, spec), {})
        self.assertEqual(eg.verify_sources(graph, self.root)["status"], "verified")
        graph["paragraphs"][0]["origin"]["xml_id"] = "other"
        with self.assertRaisesRegex(eg.Invalid, "locator_invalid"):
            eg.verify_sources(graph, self.root)

    def test_legacy_mapping_unverified_and_upgrade_stable(self):
        old = copy.deepcopy(self.graph)
        for p in old["paragraphs"]:
            del p["mapping"]
        with self.assertRaisesRegex(eg.Invalid, "mapping_missing"):
            eg.verify_sources(old, self.root)
        self.assertEqual(eg.query(old, self.sample["requests"][0])["source_verification"]["status"], "snapshot_only")
        upgraded = eg.build(self.corpus, self.extract, old)
        self.assertEqual(eg.verify_sources(upgraded, self.root)["status"], "verified")
        self.assertEqual([n["id"] for n in old["nodes"]], [n["id"] for n in upgraded["nodes"]])
        self.assertEqual([e["id"] for e in old["edges"]], [e["id"] for e in upgraded["edges"]])
        self.assertEqual(len(upgraded["changes"][-1]["mapping_updates"]), 5)

    def test_read_window_change_rejected(self):
        original = Path.read_bytes
        calls = 0
        path = self.root / "primary-material.json"
        def changing_read(p):
            nonlocal calls
            raw = original(p)
            if p == path:
                calls += 1
                if calls > 1:
                    return raw + b" "
            return raw
        with patch.object(Path, "read_bytes", changing_read):
            with self.assertRaisesRegex(eg.Invalid, "changed_during_read"):
                eg.verify_sources(self.graph, self.root)

    def test_prepare_read_window_change_rejected(self):
        original = Path.read_bytes
        calls = 0
        def changing_read(p):
            nonlocal calls
            raw = original(p)
            if p.name == "primary-material.json":
                calls += 1
                return raw if calls == 1 else raw + b" "
            return raw
        with patch.object(Path, "read_bytes", changing_read):
            with self.assertRaisesRegex(eg.Invalid, "changed during prepare"):
                eg.prepare(self.root, self.sample["spec"])

    def test_query_end_recheck_even_for_no_match(self):
        original = eg.verify_sources
        calls = 0
        def recheck(graph, root):
            nonlocal calls
            calls += 1
            if calls == 2:
                path = self.root / "primary-material.json"
                path.write_bytes(path.read_bytes() + b" ")
            return original(graph, root)
        with patch.object(eg, "verify_sources", recheck):
            with self.assertRaisesRegex(eg.Invalid, "hash_mismatch"):
                eg.query(self.graph, self.sample["requests"][-1], self.root)

    def test_snapshot_only_cannot_claim_fresh_source(self):
        result = eg.query(self.graph, self.sample["requests"][0])
        self.assertEqual(result["source_verification"]["status"], "snapshot_only")
        self.assertTrue(any("not reopened" in x for x in result["uncertainty"] if isinstance(x, str)))

    def test_finalize_rechecks_instead_of_trusting_saved_report(self):
        queries = [eg.query(self.graph, q, self.root) for q in self.sample["requests"]]
        self.assertEqual(queries[0]["source_verification"]["status"], "verified")
        path = self.root / "primary-material.json"
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(eg.Invalid, "hash_mismatch"):
            eg.finalize(self.sample["case"], self.graph, queries, self.sample["payload"], input_root=self.root)

    def test_query_resource_limits_fail_explicitly(self):
        for name in ("max_nodes", "max_edges", "max_evidence", "max_scan", "max_bytes"):
            with self.subTest(limit=name):
                with self.assertRaisesRegex(eg.Invalid, "query_limit_exceeded"):
                    eg.query(self.graph, {"kind":"cross_source", "limits":{name:1}})

    def test_path_scan_budget_checked_during_search(self):
        initial = len(self.graph["nodes"]) + len(self.graph["edges"]) + len(self.graph["alignments"])
        request = {**self.sample["requests"][3], "limits":{"max_scan":initial}}
        with self.assertRaisesRegex(eg.Invalid, "during path search"):
            eg.query(self.graph, request)

    def test_limit_types_are_validated(self):
        for value in (True, 0, -1, "3", 2001):
            with self.subTest(value=value):
                with self.assertRaisesRegex(eg.Invalid, "Invalid query limit"):
                    eg.query(self.graph, {"kind":"relations", "limits":{"max_nodes":value}})

    def test_cli_limit_does_not_write_false_empty_result(self):
        eg.write(self.root / "graph.json", self.graph)
        eg.write(self.root / "request.json", [{"kind":"cross_source","limits":{"max_nodes":1}}])
        target = self.root / "queries.json"
        eg.write(target, {"previous_valid_result":True})
        result = subprocess.run([sys.executable,"-X","utf8","-B",str(PROJECT / "submission/scripts/evidence_graph.py"),"query","--graph",str(self.root / "graph.json"),"--requests",str(self.root / "request.json"),"--out",str(target)],capture_output=True,encoding="utf-8")
        self.assertEqual(result.returncode, 2)
        self.assertIn("query_limit_exceeded", result.stderr)
        self.assertEqual(eg.read(target), {"previous_valid_result":True})


if __name__ == "__main__":
    unittest.main()
