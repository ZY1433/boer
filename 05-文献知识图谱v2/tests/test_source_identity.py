"""A paragraph identifier is not an independent paper identity."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "submission/scripts/evidence_graph.py"
spec = importlib.util.spec_from_file_location("identity_graph", SCRIPT)
kg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kg)


class SourceIdentityTests(unittest.TestCase):
    def setUp(self):
        (ROOT / ".tmp").mkdir(exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / ".tmp")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / "paper.json").write_text(json.dumps({"p": ["SYNTHETIC first passage", "SYNTHETIC second passage"]}), encoding="utf-8")
        self.corpus = {"case_id": "synthetic-identity", "sources": [
            {"id": "a", "path": "paper.json", "paragraphs": [{"id": "p1", "locator": {"pointer": "/p/0"}}]},
            {"id": "b", "path": "paper.json", "paragraphs": [{"id": "p2", "locator": {"pointer": "/p/1"}}]},
        ]}

    def test_disjoint_paragraphs_of_same_file_rejected(self):
        with self.assertRaisesRegex(kg.Invalid, "same original file"):
            kg.catalog(self.corpus, self.root)

    def test_byte_identical_copy_with_different_name_rejected(self):
        (self.root / "copy.json").write_bytes((self.root / "paper.json").read_bytes())
        self.corpus["sources"][1]["path"] = "copy.json"
        with self.assertRaisesRegex(kg.Invalid, "same source content"):
            kg.catalog(self.corpus, self.root)

    def test_conflicting_doi_does_not_turn_a_copy_into_another_paper(self):
        (self.root / "copy.json").write_bytes((self.root / "paper.json").read_bytes())
        self.corpus["sources"][1]["path"] = "copy.json"
        for source in self.corpus["sources"]:
            source["doi"] = "10.synthetic/" + source["id"]
        with self.assertRaisesRegex(kg.Invalid, "same source content"):
            kg.catalog(self.corpus, self.root)

    def test_path_alias_rejected(self):
        (self.root / "sub").mkdir()
        self.corpus["sources"][1]["path"] = "sub/../paper.json"
        with self.assertRaisesRegex(kg.Invalid, "same original file"):
            kg.catalog(self.corpus, self.root)

    def test_multiple_paragraphs_under_one_source_are_valid(self):
        self.corpus["sources"][0]["paragraphs"] += self.corpus["sources"][1]["paragraphs"]
        self.corpus["sources"].pop()
        catalog = kg.catalog(self.corpus, self.root)
        self.assertEqual(len(catalog["sources"]), 1)
        self.assertEqual(len(catalog["sources"][0]["paragraphs"]), 2)

    def test_existing_snapshot_cannot_claim_duplicate_source_as_shared(self):
        examples = ROOT / "submission/examples"
        graph = kg.build(kg.read_json(examples / "corpus.json"), kg.read_json(examples / "records.json"), examples)
        for field in ("path", "sha256"):
            with self.subTest(field=field):
                altered = copy.deepcopy(graph)
                altered["sources"][1][field] = altered["sources"][0][field]
                with self.assertRaises(kg.Invalid):
                    kg.run_query(altered, {"id": "q", "question": "Synthetic shared concepts", "kind": "shared"})

    def test_incremental_addition_of_copy_is_rejected(self):
        initial = dict(self.corpus, sources=self.corpus["sources"][:1])
        base = kg.build(initial, {}, self.root)
        (self.root / "copy.json").write_bytes((self.root / "paper.json").read_bytes())
        self.corpus["sources"][1]["path"] = "copy.json"
        with self.assertRaisesRegex(kg.Invalid, "same source content"):
            kg.build(self.corpus, {}, self.root, base)


if __name__ == "__main__":
    unittest.main()
