import copy
import json
from pathlib import Path
import sys
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "submission" / "scripts"))
from formats import InputError, export_bib, export_ris, load_library, read_bib, read_ris
from manage import assemble_result, contract_fields, crossref_check, deduplicate, normalize_numeric, run


def ref(key="a", title="A precise scientific title", given="Alice", doi="10.1234/example"):
    r = {"id": key, "type": "article-journal", "title": title,
         "author": [{"family": "Smith", "given": given}], "issued": {"date-parts": [[2024]]}}
    if doi:
        r["DOI"] = doi
    return r


class DeduplicationTests(unittest.TestCase):
    def test_doi_url_and_case_normalization_merge_and_audit(self):
        a, b = ref(), ref("b", doi="https://doi.org/10.1234/EXAMPLE")
        b["volume"] = "5"
        records, aliases, events, issues = deduplicate([a, b])
        self.assertEqual(len(records), 1)
        self.assertEqual(aliases["b"], "a")
        self.assertEqual(events[0]["filled_fields"], ["volume"])
        self.assertEqual(records[0]["volume"], "5")
        self.assertFalse(issues)

    def test_same_doi_different_chapter_never_merges(self):
        records, _, _, issues = deduplicate([ref(), ref("b", title="An unrelated chapter")])
        self.assertEqual(len(records), 2)
        self.assertEqual(issues[0]["code"], "duplicate_candidate_requires_review")

    def test_given_names_and_year_conflicts_do_not_merge(self):
        self.assertEqual(len(deduplicate([ref(), ref("b", given="Bob")])[0]), 2)
        b = ref("b")
        b["issued"]["date-parts"][0][0] = 2025
        self.assertEqual(len(deduplicate([ref(), b])[0]), 2)

    def test_preprint_and_final_distinct_doi_remain(self):
        self.assertEqual(len(deduplicate([ref(), ref("b", doi="10.1234/final")])[0]), 2)

    def test_no_doi_requires_title_authors_year(self):
        a, b = ref(doi=""), ref("b", doi="")
        self.assertEqual(len(deduplicate([a, b])[0]), 1)
        b.pop("author")
        self.assertEqual(len(deduplicate([a, b])[0]), 2)

    def test_field_conflict_preserved_for_review(self):
        a, b = ref(), ref("b")
        a["page"], b["page"] = "1-3", "4-6"
        records, _, events, issues = deduplicate([a, b])
        self.assertEqual(records[0]["page"], "1-3")
        self.assertEqual(events[0]["field_conflicts"][0]["other"], "4-6")
        self.assertEqual(issues[0]["code"], "merged_field_conflict")


class FormatTests(unittest.TestCase):
    def test_bib_nested_braces_and_field_roundtrip(self):
        text = '@article{x, title={Study of {DNA}}, author={Smith, Alice and Wang, Li}, year={2024}, doi={10.1234/x}}'
        r = read_bib(text)
        again = read_bib(export_bib(r))
        self.assertEqual(again[0]["title"], "Study of {DNA}")
        self.assertEqual(again[0]["author"], r[0]["author"])
        self.assertEqual(again[0]["DOI"], "10.1234/x")

    def test_ris_roundtrip_preserves_chinese_and_authors(self):
        record = ref(title="中文题名")
        record["volume"], record["issue"], record["page"] = "2", "3", "12--19"
        reread = read_ris(export_ris([record]))[0]
        for key in ("title", "author", "DOI", "volume", "issue", "page"):
            self.assertEqual(reread[key], record[key])

    def test_malformed_input_and_bib_macro_rejected(self):
        for text in ('@article{x, title=unknown}', '@article{x, title={abc}', '@string{x={ab}}'):
            with self.assertRaises(InputError):
                read_bib(text)
        with self.assertRaises(InputError):
            read_ris('TY  - JOUR\nTI  - title')


class NumericTests(unittest.TestCase):
    def test_only_selected_occurrence_rewritten(self):
        text = 'Array [1,2]. Claim [1,2]. `code [1]`'
        issues = []
        result = normalize_numeric(text, {"1": "a", "2": "b"},
                                   [{"start": text.index("[1,2]", 12), "marker": "[1,2]"}], issues)
        self.assertEqual(result, 'Array [1,2]. Claim [@a; @b]. `code [1]`')
        self.assertFalse(issues)

    def test_stale_offset_and_reverse_range_not_silenced(self):
        issues = []
        self.assertEqual(normalize_numeric("x [3-1]", {"1": "a"}, [{"start": 2, "marker": "[3-1]"}], issues), "x [3-1]")
        self.assertEqual(issues[0]["code"], "invalid_numeric_range")
        issues = []
        normalize_numeric("x [1]", {"1": "a"}, [{"start": 0, "marker": "[1]"}], issues)
        self.assertEqual(issues[0]["code"], "numeric_occurrence_mismatch")


class ContractTests(unittest.TestCase):
    def test_contract_shapes(self):
        shapes = [{"foo": "description"}, ["foo"], [{"name": "foo", "type": "string"}],
                  {"fields": ["foo"]}, {"type": "object", "properties": {"foo": {"type": "string"}}}]
        for shape in shapes:
            self.assertEqual(contract_fields(shape), ["foo"])
            payload = {"status": "complete", "uncertainty": [], "main_result": {"x": 1}}
            result = assemble_result({"case_id": "c", "output_contract": shape}, payload, {})
            self.assertIn("foo", result)
            self.assertIsNone(result["foo"])
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["output_contract"], shape)


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.case = self.base / "case.json"
        self.job = self.base / "job.json"
        self.manuscript = self.base / "draft.md"
        self.library = self.base / "library.json"
        self.source = self.base / "source.txt"
        self.dump(self.case, {"case_id": "test", "output_contract": {"extra": "output path"}})
        self.dump(self.library, [ref(), ref("copy")])
        self.source.write_text("Measured result. Another result.", encoding="utf-8")
        self.manuscript.write_text("Measured result. [@copy]\n\nAnother result.\n\n`[@unknown]`\n", encoding="utf-8")
        self.plan = {"manuscript_path": "draft.md", "library_path": "library.json",
                     "contract_bindings": {"extra": "main_result"},
                     "insertions": [{"anchor": "Another result.", "reference_ids": ["a"]}],
                     "evidence": [{"reference_id": rid, "claim": claim, "source_path": "source.txt",
                                   "locator": "line 1", "quote": claim, "assessment": "supports"}
                                  for rid, claim in [("copy", "Measured result."), ("a", "Another result.")]]}
        self.dump(self.job, self.plan)

    def tearDown(self):
        self.temp.cleanup()

    def dump(self, path, value):
        path.write_text(json.dumps(value), encoding="utf-8")

    def execute(self, suffix="out"):
        return run(self.case, self.job, self.base / suffix)

    def test_happy_path_outputs_and_idempotent_keyed_rerun(self):
        before = self.manuscript.read_bytes()
        result = self.execute()
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["counts"]["canonical_records"], 1)
        self.assertEqual(result["counts"]["citation_points"], 2)
        self.assertEqual(self.manuscript.read_bytes(), before)
        self.assertEqual(result["extra"], result["main_result"])
        out = self.base / "out"
        self.assertIn("`[@unknown]`", (out / "manuscript.md").read_text(encoding="utf-8"))
        self.plan["manuscript_path"] = "out/manuscript-keyed.md"
        self.plan["library_path"] = "out/library.json"
        self.plan["insertions"] = []
        self.plan["evidence"][0]["reference_id"] = "a"
        self.dump(self.job, self.plan)
        rerun = self.execute("rerun")
        self.assertEqual(rerun["status"], "complete")
        self.assertEqual((out / "manuscript.md").read_bytes(), (self.base / "rerun/manuscript.md").read_bytes())

    def test_wrong_quote_blocks_insertion_and_reports_partial(self):
        self.plan["evidence"][1]["quote"] = "Not present in source"
        self.dump(self.job, self.plan)
        result = self.execute()
        self.assertEqual(result["status"], "partial")
        self.assertTrue(any(i["code"] == "insertion_missing_support_evidence" for i in result["uncertainty"]))
        self.assertNotIn("Another result. [1]", (self.base / "out/manuscript.md").read_text(encoding="utf-8"))

    def test_unknown_reference_preserved_and_partial(self):
        self.manuscript.write_text("Unknown [@missing].", encoding="utf-8")
        result = self.execute()
        self.assertEqual(result["status"], "partial")
        self.assertIn("UNRESOLVED:missing", (self.base / "out/manuscript.md").read_text(encoding="utf-8"))

    def test_duplicate_or_missing_id_failure_has_contract_and_case(self):
        for i, library in enumerate(([ref(), ref()], [{"title": "no id"}])):
            self.dump(self.library, library)
            result = self.execute("bad" + str(i))
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["case_id"], "test")
            self.assertIn("extra", result)
            self.assertTrue((self.base / ("bad" + str(i)) / "result.json").is_file())

    def test_missing_file_and_invalid_json_produce_failed_result(self):
        self.plan["library_path"] = "absent.json"
        self.dump(self.job, self.plan)
        self.assertEqual(self.execute()["status"], "failed")
        self.job.write_text("{broken", encoding="utf-8")
        self.assertEqual(self.execute("broken")["status"], "failed")

    def test_malformed_author_is_structured_failure(self):
        broken = ref()
        broken["author"] = [None]
        self.dump(self.library, [broken])
        result = self.execute()
        self.assertEqual(result["status"], "failed")
        self.assertIn("Invalid CSL author", result["uncertainty"][0]["message"])

    def test_fresh_output_required(self):
        self.execute()
        with self.assertRaises(InputError):
            self.execute()

    def test_named_standard_without_csl_is_partial(self):
        self.plan["target_style"] = "APA 7"
        self.dump(self.job, self.plan)
        result = self.execute()
        self.assertEqual(result["status"], "partial")
        self.assertTrue(any(i["code"] == "named_style_requires_exact_csl" for i in result["uncertainty"]))

    def test_offline_required_verification_explicitly_partial(self):
        self.plan["require_online_verification"] = True
        self.dump(self.job, self.plan)
        result = self.execute()
        self.assertEqual(result["metadata_verification"], [])
        self.assertTrue(any(i["code"] == "online_verification_not_run" for i in result["uncertainty"]))

    @unittest.skipUnless(shutil.which("pandoc"), "Pandoc is optional")
    def test_real_pandoc_citeproc_with_installed_default_style(self):
        style = subprocess.run(["pandoc", "--print-default-data-file=default.csl"],
                               capture_output=True, text=True, encoding="utf-8", check=True)
        (self.base / "installed-default.csl").write_text(style.stdout, encoding="utf-8")
        self.plan["csl_path"] = "installed-default.csl"
        self.plan["target_style"] = "installed-pandoc-default-test-only"
        self.dump(self.job, self.plan)
        result = self.execute()
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["main_result"]["style_status"], "rendered_with_provided_csl")
        rendered = (self.base / "out/manuscript-styled.md").read_text(encoding="utf-8")
        self.assertIn("Smith", rendered)
        self.assertIn("2024", rendered)
        self.assertNotIn("[@a]", rendered)


class NetworkStateTests(unittest.TestCase):
    def test_404_not_fabrication_and_network_failure_separate(self):
        import urllib.error
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.HTTPError("url", 404, "not found", {}, None)):
            self.assertEqual(crossref_check(ref())["status"], "not_found_in_crossref")
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError("timeout")):
            self.assertEqual(crossref_check(ref())["status"], "service_error")


if __name__ == "__main__":
    unittest.main()
