"""Independent review regressions; all material is explicitly synthetic."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from jsonschema import Draft202012Validator
from rdflib import Dataset, URIRef
from review_support import synthetic_review

PROJECT = Path(__file__).resolve().parents[1]
PACKAGE = PROJECT / 'submission'
SCRIPT = PACKAGE / 'scripts/nanopub.py'
spec = importlib.util.spec_from_file_location('review_nanopub', SCRIPT)
np = importlib.util.module_from_spec(spec)
spec.loader.exec_module(np)


class ReviewRegressions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.case = np.load(PACKAGE / 'examples/case.json')
        self.case['output_contract'] = ['case_id', 'status', 'assertions', 'sources', 'uncertainty', 'change_records']
        self.claims = np.load(PACKAGE / 'examples/claims.json')
        self.claims['assertions'] = self.claims['assertions'][:1]
        self.claims['uncertainty'] = []
        np.index(PACKAGE / 'examples/manifest.json', self.root / 'sources.json')
        self.sources = np.load(self.root / 'sources.json')
        self.task = self.root / 'task.md'
        self.task.write_text('SYNTHETIC: review one scoped assertion.', encoding='utf-8')

    def tearDown(self):
        self.temp.cleanup()

    def build(self, values=None, **kwargs):
        return np.build(self.case, self.sources, self.claims, values or {}, self.root / 'output', **kwargs)

    def reviewed(self, minimum=1):
        return synthetic_review(np, self.case, self.sources, self.claims, self.task, minimum)

    def test_missing_review_withholds_accepted_rdf(self):
        report = self.build(task=self.task)
        self.assertEqual(report['status'], 'partial')
        self.assertEqual(report['accepted_export_count'], 0)
        self.assertEqual((self.root / 'output/nanopublications.nq').read_text(), '')

    def test_bound_review_can_complete_the_actual_task(self):
        report = self.build(review=self.reviewed(), task=self.task)
        self.assertEqual(report['status'], 'success')
        self.assertEqual(report['accepted_export_count'], 1)
        dataset = Dataset()
        dataset.parse(self.root / 'output/nanopublications.nq', format='nquads')
        self.assertEqual(len([graph for graph in dataset.graphs() if len(graph)]), 4)

    def test_review_plan_does_not_approve_claims(self):
        template = np.review_template(self.case, self.sources, self.claims, self.task)
        self.assertFalse(template['coverage']['complete'])
        self.assertEqual(template['assertions']['A01']['decision'], 'pending')
        report = self.build(review=template, task=self.task)
        self.assertNotEqual(report['status'], 'success')
        self.assertEqual(report['accepted_export_count'], 0)

    def test_one_of_twenty_is_not_a_complete_task(self):
        self.task.write_text('SYNTHETIC: review 20 candidates.', encoding='utf-8')
        report = self.build(review=self.reviewed(minimum=20), task=self.task)
        self.assertEqual(report['status'], 'partial')
        self.assertEqual(report['accepted_export_count'], 1)
        self.assertIn('TASK_COVERAGE_INCOMPLETE', {x['code'] for x in report['warnings']})

    def test_quote_change_invalidates_previous_semantic_review(self):
        review = self.reviewed()
        evidence = self.claims['assertions'][0]['evidence'][0]
        evidence['char_start'] = evidence['quote'].index('from')
        evidence['char_end'] = evidence['char_start'] + 4
        evidence['quote'] = 'from'
        report = self.build(review=review, task=self.task)
        self.assertEqual(report['accepted_export_count'], 0)
        self.assertIn('CLAIM_REVIEW_STALE', {x['code'] for x in report['errors']})

    def test_task_change_invalidates_previous_review(self):
        review = self.reviewed()
        self.task.write_text('SYNTHETIC: now inspect all 20 candidates.', encoding='utf-8')
        report = self.build(review=review, task=self.task)
        self.assertEqual(report['accepted_export_count'], 0)
        self.assertIn('REVIEW_STALE', {x['code'] for x in report['errors']})

    def test_source_metadata_change_invalidates_previous_review(self):
        review = self.reviewed()
        self.sources['sources'][0]['version'] = 'new-version'
        report = self.build(review=review, task=self.task)
        self.assertEqual(report['accepted_export_count'], 0)
        self.assertIn('REVIEW_STALE', {x['code'] for x in report['errors']})

    def test_missing_facet_or_bad_evidence_reference_blocks_export(self):
        for change in ('missing', 'outside', 'not_applicable'):
            with self.subTest(change=change):
                review = self.reviewed()
                facets = review['assertions']['A01']['facets']
                if change == 'missing':
                    del facets['conditions']
                elif change == 'outside':
                    facets['subject']['evidence'] = [99]
                else:
                    facets['subject'].update(status='not_applicable', evidence=[])
                report = self.build(review=review, task=self.task)
                self.assertEqual(report['accepted_export_count'], 0)
                self.assertIn('EVIDENCE_REVIEW_INCOMPLETE', {x['code'] for x in report['errors']})

    def test_coverage_requires_all_claim_ids_and_evidence_units(self):
        for field in ('reviewed_claim_ids', 'reviewed_units', 'omissions'):
            with self.subTest(field=field):
                review = self.reviewed()
                review['coverage'][field] = ['Unresolved page'] if field == 'omissions' else []
                report = self.build(review=review, task=self.task)
                self.assertEqual(report['status'], 'partial')
                self.assertIn('TASK_COVERAGE_INCOMPLETE', {x['code'] for x in report['warnings']})

    def test_failed_retry_cannot_leave_previous_case_exports(self):
        self.build()
        # Use a known old artifact, independent of whether the new review gates permit export.
        np.save(self.root / 'output/nanopublications.json', {'case_id': 'OLD', 'status': 'success', 'assertions': [{'status': 'accepted'}]})
        (self.root / 'output/nanopublications.nq').write_text('OLD ACCEPTED RDF', encoding='utf8')
        self.case['case_id'] = 'NEW'
        np.save(self.root / 'case.json', self.case)
        (self.root / 'bad.json').write_text('{broken', encoding='utf8')
        result = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(SCRIPT), 'build', '--case', str(self.root/'case.json'), '--sources', str(self.root/'sources.json'), '--claims', str(self.root/'bad.json'), '--output', str(self.root/'output')], capture_output=True)
        self.assertEqual(result.returncode, 1)
        record = np.load(self.root / 'output/nanopublications.json')
        self.assertEqual(record['status'], 'failed')
        self.assertEqual(record['case_id'], 'NEW')
        self.assertEqual(record['assertions'], [])
        self.assertEqual((self.root / 'output/nanopublications.nq').read_text(), '')

    def test_values_cannot_restore_rejected_assertions(self):
        self.claims['assertions'][0]['evidence'][0]['quote'] = 'NOT IN THE SOURCE'
        report = self.build({'assertions': self.claims['assertions'], 'uncertainty': []})
        result = np.load(self.root / 'output/result.json')
        self.assertEqual(report['accepted_export_count'], 0)
        self.assertEqual(result['assertions'], [])
        self.assertTrue(any('QUOTE_NOT_FOUND' in value for value in result['uncertainty']))

    def test_main_result_claims_and_sources_cannot_bypass_validation(self):
        self.claims['assertions'][0]['evidence'][0]['quote'] = 'NOT IN THE SOURCE'
        self.case['output_contract'].append('main_result')
        self.build({'main_result': {'assertions': self.claims['assertions'], 'summary': 'Custom task field'}, 'sources': []})
        result = np.load(self.root / 'output/result.json')
        self.assertEqual(result['main_result']['assertions'], [])
        self.assertEqual(result['main_result']['summary'], 'Custom task field')
        self.assertEqual(result['sources'], self.sources['sources'])

    def test_late_contract_diagnostics_reach_result(self):
        self.case['output_contract'] = {k: 'description' for k in self.case['output_contract']}
        self.case['output_contract']['answer'] = {'summary': 'Summary', 'support': 'Evidence'}
        self.build({'answer': {'summary': 'Actual answer'}})
        result = np.load(self.root / 'output/result.json')
        self.assertNotEqual(result['status'], 'success')
        self.assertTrue(any('answer.support' in value for value in result['uncertainty']))

    def test_custom_nested_status_contract_is_preserved(self):
        self.case['output_contract'] = {'type': 'object', 'properties': {
            'case_id': {'type': 'string'}, 'status': {'type': 'object', 'properties': {
                'state': {'type': 'string'}, 'reason': {'type': 'string'}}, 'required': ['state', 'reason']}},
            'required': ['case_id', 'status'], 'additionalProperties': False}
        status = {'state': 'complete', 'reason': 'One scoped assertion reviewed'}
        report = self.build({'status': status}, review=self.reviewed(), task=self.task)
        result = np.load(self.root / 'output/result.json')
        self.assertEqual(result['status'], status)
        self.assertEqual(report['errors'], [])
        Draft202012Validator(self.case['output_contract']).validate(result)

    def test_bad_contract_retry_does_not_copy_old_result_assertions(self):
        self.build(review=self.reviewed(), task=self.task)
        self.case['case_id'] = 'NEW'
        self.case['output_contract'] = 'Unsupported contract'
        np.save(self.root / 'case.json', self.case)
        call = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(SCRIPT), 'init',
                               '--case', str(self.root/'case.json'), '--output', str(self.root/'output')], capture_output=True)
        self.assertEqual(call.returncode, 1)
        result = np.load(self.root / 'output/result.json')
        self.assertEqual(result['case_id'], 'NEW')
        self.assertEqual(result.get('assertions', []), [])

    def test_schema_additional_properties_checks_values(self):
        schema = {'type': 'object', 'additionalProperties': {'type': 'number'}}
        bad = {'quality': 'high'}
        self.assertTrue(list(Draft202012Validator(schema).iter_errors(bad)))
        self.assertTrue(np.schema_check(bad, schema))
        self.assertEqual(np.schema_check({'quality': 3}, schema), [])

    def test_unsupported_additional_property_schema_is_disclosed(self):
        schema = {'type': 'object', 'additionalProperties': {'type': 'string', 'pattern': '^ok$'}}
        self.assertTrue(np.unsupported_schema(schema))

    def test_source_version_and_creation_time_affect_export_identifier(self):
        _, _, valid = np.validate_claims(self.case, self.claims, {s['id']: s for s in self.sources['sources']})
        sources = {s['id']: s for s in self.sources['sources']}
        changed = copy.deepcopy(sources)
        changed['S1']['origin_sha256'] = 'a' * 64
        changed['S1']['version'] = 'v2'
        def parsed_uri(data):
            dataset = Dataset()
            dataset.parse(data=data, format='nquads')
            return {str(s) for s, p, o, g in dataset.quads((None, URIRef(np.RDF+'type'), URIRef(np.NP+'Nanopublication'), None))}
        first = parsed_uri(np.rdf_export(self.case['case_id'], valid, sources, '2026-12-03T00:00:00Z'))
        revised = parsed_uri(np.rdf_export(self.case['case_id'], valid, changed, '2026-12-03T00:00:00Z'))
        later = parsed_uri(np.rdf_export(self.case['case_id'], valid, sources, '2026-12-03T00:00:01Z'))
        self.assertEqual(len(first), 1)
        self.assertTrue(first.isdisjoint(revised))
        self.assertTrue(first.isdisjoint(later))


if __name__ == '__main__':
    unittest.main()
