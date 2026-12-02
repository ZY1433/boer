"""Regression and independent format tests. Not an end-to-end semantic benchmark."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from rdflib import Dataset, URIRef
from jsonschema import Draft202012Validator
from review_support import synthetic_review

PROJECT = Path(__file__).resolve().parents[1]
PACKAGE = PROJECT / 'submission'
SCRIPT = PACKAGE / 'scripts/nanopub.py'
spec = importlib.util.spec_from_file_location('nanopub_local', SCRIPT)
np = importlib.util.module_from_spec(spec)
spec.loader.exec_module(np)


class NanopubTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=PROJECT / 'tests')
        self.root = Path(self.temp.name)
        self.case = np.load(PACKAGE / 'examples/case.json')
        self.claims = np.load(PACKAGE / 'examples/claims.json')
        self.values = np.load(PACKAGE / 'examples/contract-values.json')
        np.index(PACKAGE / 'examples/manifest.json', self.root / 'sources.json')
        self.sources = np.load(self.root / 'sources.json')
        self.task = PACKAGE / 'examples/task.md'
        self.minimum = 20
    def tearDown(self):
        self.temp.cleanup()
    def run_build(self):
        review = synthetic_review(np, self.case, self.sources, self.claims, self.task, self.minimum)
        return np.build(self.case, self.sources, self.claims, self.values, self.root / 'output', review, self.task)
    def codes(self):
        return {e['code'] for e in self.run_build()['errors']}
    def success_input(self):
        self.claims['assertions'] = self.claims['assertions'][:1]
        self.claims['uncertainty'] = []
        self.minimum = 1
        self.task = self.root / 'one-claim-task.md'
        self.task.write_text('SYNTHETIC: inspect the first assertion only.', encoding='utf-8')
    def test_synthetic_example_and_real_rdf_parser(self):
        report = self.run_build()
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['accepted_export_count'], 17)
        self.assertEqual(report['status'], 'partial')
        dataset = Dataset()
        dataset.parse(self.root / 'output/nanopublications.nq', format='nquads')
        graphs = [g for g in dataset.graphs() if len(g)]
        self.assertEqual(len(graphs), 68)
        head_graphs = [g for g in graphs if str(g.identifier).endswith(':head')]
        self.assertEqual(len(head_graphs), 17)
        for graph in head_graphs:
            for predicate in ('hasAssertion', 'hasProvenance', 'hasPublicationInfo'):
                targets = list(graph.objects(None, URIRef(np.NP + predicate)))
                self.assertEqual(len(targets), 1)
                self.assertGreater(len(dataset.graph(targets[0])), 0)
        self.assertNotIn('human survival', (self.root / 'output/nanopublications.nq').read_text(encoding='utf-8'))
    def test_json_schema_independent_validator(self):
        schema = np.load(PACKAGE / 'references/schema.json')
        Draft202012Validator.check_schema(schema)
        self.assertEqual(list(Draft202012Validator(schema).iter_errors(self.claims)), [])
    def test_unknown_source(self):
        self.claims['assertions'][0]['evidence'][0]['source_id'] = 'S999'
        self.assertIn('UNKNOWN_SOURCE', self.codes())
    def test_unknown_paragraph(self):
        self.claims['assertions'][0]['evidence'][0]['unit_id'] = 'p1.para999'
        self.assertIn('UNKNOWN_UNIT', self.codes())
    def test_wrong_page(self):
        self.claims['assertions'][0]['evidence'][0]['locator']['page'] = 3
        self.assertIn('LOCATOR_MISMATCH', self.codes())
    def test_wrong_paragraph_metadata(self):
        self.claims['assertions'][0]['evidence'][0]['locator']['paragraph'] = 3
        self.assertIn('LOCATOR_MISMATCH', self.codes())
    def test_quote_absent(self):
        self.claims['assertions'][0]['evidence'][0]['quote'] = 'fabricated quotation'
        report = self.run_build()
        self.assertIn('QUOTE_NOT_FOUND', {e['code'] for e in report['errors']})
        self.assertEqual(report['accepted_export_count'], 16)
    def test_ambiguous_quote(self):
        self.claims['assertions'][0]['evidence'][0]['quote'] = 'from'
        self.assertIn('QUOTE_AMBIGUOUS', self.codes())
    def test_ambiguous_quote_explicit_offset(self):
        item = self.claims['assertions'][0]['evidence'][0]
        text = self.sources['sources'][0]['units'][1]['text']
        item.update(quote='from', char_start=text.index('from'), char_end=text.index('from') + 4)
        self.assertEqual(self.run_build()['errors'], [])
    def test_invalid_offset(self):
        self.claims['assertions'][0]['evidence'][0].update(char_start=0, char_end=1)
        self.assertIn('QUOTE_OFFSET_MISMATCH', self.codes())
    def test_duplicate_assertion_id(self):
        self.claims['assertions'][1]['id'] = self.claims['assertions'][0]['id']
        self.assertIn('DUPLICATE_ASSERTION_ID', self.codes())
        self.assertEqual((self.root / 'output/nanopublications.nq').read_text(), '')
    def test_duplicate_source_id(self):
        self.sources['sources'].append(copy.deepcopy(self.sources['sources'][0]))
        self.assertIn('DUPLICATE_SOURCE_ID', self.codes())
    def test_review_compound_claim(self):
        self.claims['assertions'][0]['review']['atomic'] = False
        self.assertIn('REVIEW_NOT_ACCEPTED', self.codes())
    def test_review_lost_conditions(self):
        self.claims['assertions'][0]['review']['scope_preserved'] = False
        self.assertIn('REVIEW_NOT_ACCEPTED', self.codes())
    def test_inference_not_accepted(self):
        self.claims['assertions'][0]['review']['entailment'] = 'indirect'
        self.assertIn('REVIEW_NOT_ACCEPTED', self.codes())
    def test_no_evidence(self):
        self.claims['assertions'][0]['evidence'] = []
        self.assertIn('NO_SUPPORT', self.codes())
    def test_contradiction_not_accepted(self):
        self.claims['assertions'][0]['evidence'][0]['role'] = 'contradicts'
        self.assertIn('CONFLICT_ACCEPTED', self.codes())
    def test_case_id_type_preserved(self):
        self.case['case_id'] = 7
        self.claims['case_id'] = '7'
        self.assertIn('CASE_ID_MISMATCH', self.codes())
        result = np.load(self.root / 'output/result.json')
        self.assertIs(type(result['case_id']), int)
        self.assertEqual(result['case_id'], 7)
    def test_case_id_override_rejected(self):
        self.values['case_id'] = 'fake'
        self.assertIn('CASE_ID_OVERRIDE', self.codes())
        self.assertEqual(np.load(self.root / 'output/result.json')['case_id'], 'SYNTHETIC-20')
    def test_source_text_and_index_tampering(self):
        self.sources['sources'][0]['units'][0]['text'] = 'tampered'
        self.assertIn('INDEX_CHANGED', self.codes())
    def test_source_hash_tampering(self):
        self.sources['sources'][0]['origin_sha256'] = '0' * 64
        self.assertIn('SOURCE_CHANGED', self.codes())
    def test_missing_source_file(self):
        self.sources['sources'][0]['path'] = str(self.root / 'missing.txt')
        self.assertIn('SOURCE_UNAVAILABLE', self.codes())
    def test_unknown_contract_field_retained(self):
        self.success_input()
        self.case['output_contract']['new_field'] = 'Undocumented task value'
        report = self.run_build()
        result = np.load(self.root / 'output/result.json')
        self.assertIn('new_field', result)
        self.assertIsNone(result['new_field'])
        self.assertEqual(report['status'], 'partial')
    def test_nested_template_retained(self):
        self.success_input()
        self.case['output_contract']['answer'] = {'text': 'Answer', 'evidence': 'Evidence'}
        self.values['answer'] = {'text': 'Actual scoped answer'}
        report = self.run_build()
        self.assertEqual(np.load(self.root / 'output/result.json')['answer'], {'text': 'Actual scoped answer', 'evidence': None})
        self.assertEqual(report['status'], 'partial')
    def test_nested_schema_retained_and_validated(self):
        self.case['output_contract'] = {'type': 'object', 'properties': {'case_id': {'type': 'string'},
            'answer': {'type': 'object', 'properties': {'text': {'type': 'string'}, 'evidence': {'type': 'array'}},
                       'required': ['text', 'evidence']}}, 'required': ['case_id', 'answer']}
        self.values = {'answer': {'text': 'Actual answer'}}
        self.assertIn('SCHEMA_TYPE', self.codes())
        self.assertIn('evidence', np.load(self.root / 'output/result.json')['answer'])
    def test_unsupported_schema_honestly_partial(self):
        self.success_input()
        self.case['output_contract'] = {'type': 'object', 'properties': {'case_id': {'type': 'string', 'pattern': '.*'}}}
        self.values = {}
        report = self.run_build()
        self.assertEqual(report['status'], 'partial')
        self.assertIn('CONTRACT_SCHEMA_PARTIAL', {x['code'] for x in report['warnings']})
    def test_success_only_complete_input(self):
        self.success_input()
        self.assertEqual(self.run_build()['status'], 'success')
    def test_json_duplicate_keys_rejected(self):
        path = self.root / 'bad.json'
        path.write_text('{"case_id":"a","case_id":"b"}')
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            np.load(path)
    def test_rdf_escape_controls(self):
        self.success_input()
        self.claims['assertions'][0]['text'] += ' "quoted" \\ \b\f 中文'
        self.run_build()
        self.assertTrue((self.root / 'output/nanopublications.nq').stat().st_size)
        Dataset().parse(self.root / 'output/nanopublications.nq', format='nquads')
    def test_cli_offline_run(self):
        call = subprocess.run([sys.executable, str(SCRIPT), 'build', '--case', str(PACKAGE / 'examples/case.json'),
            '--sources', str(self.root / 'sources.json'), '--claims', str(PACKAGE / 'examples/claims.json'),
            '--review', str(PACKAGE / 'examples/review.json'),
            '--values', str(PACKAGE / 'examples/contract-values.json'), '--output', str(self.root / 'cli')], capture_output=True, text=True)
        self.assertEqual(call.returncode, 0, call.stderr)
        self.assertEqual(json.loads(call.stdout)['accepted'], 17)
    def test_cli_malformed_claims_leaves_failed_result(self):
        bad = self.root / 'bad.json'
        bad.write_text('{broken')
        call = subprocess.run([sys.executable, str(SCRIPT), 'build', '--case', str(PACKAGE / 'examples/case.json'),
            '--sources', str(self.root / 'sources.json'), '--claims', str(bad), '--output', str(self.root / 'cli')], capture_output=True, text=True)
        self.assertEqual(call.returncode, 1)
        self.assertEqual(np.load(self.root / 'cli/result.json')['status'], 'failed')
    def test_index_blank_source_rejected(self):
        blank = self.root / 'blank.txt'
        blank.write_text('  \n\n\f')
        np.save(self.root / 'manifest.json', {'sources': [{'id': 'S1', 'path': 'blank.txt'}]})
        with self.assertRaisesRegex(ValueError, 'No readable text'):
            np.index(self.root / 'manifest.json', self.root / 'index.json')


if __name__ == '__main__':
    unittest.main(verbosity=2)
