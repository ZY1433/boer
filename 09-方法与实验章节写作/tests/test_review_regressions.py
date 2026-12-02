"""Behavioral regressions from independent review; approvals here are test fixtures."""
import unittest
from unittest.mock import patch
import test_evidence as base_tests
ev = base_tests.ev


class ReviewRegressionTest(unittest.TestCase):
    setUp = base_tests.EvidenceTest.setUp
    reset_contract = base_tests.EvidenceTest.reset_contract

    def render(self, mapping=None, approve=True, previous=None):
        ev.write_json(self.ledger_path, self.ledger)
        path = self.root / 'mapping.json'
        ev.write_json(path, {'custom': 'fixture checked'} if mapping is None else mapping)
        result = ev.compose(self.work, self.out, self.ledger_path, path, previous)
        template = self.work / 'review-template.json'
        if approve and template.exists():
            review = ev.read_json(template)
            review.update(semantic_verified=True, task_verified=True, reviewer='regression fixture',
                          reason='Synthetic approval for state-machine tests, not scientific review.')
            ev.write_json(self.work / 'review.json', review)
            result = ev.compose(self.work, self.out, self.ledger_path, path, previous,
                                self.work / 'review.json')
        return result

    def test_completed_requires_review_of_rendered_artifacts(self):
        self.assertNotEqual(self.render(approve=False)['status'], 'completed')

    def test_failed_recompose_retires_previous_success(self):
        self.assertEqual(self.render()['status'], 'completed')
        self.ledger['evidence'][0]['quote'] = 'batch_size = 999'
        with self.assertRaises(ValueError): self.render()
        self.assertNotEqual(ev.read_json(self.out / 'result.json')['status'], 'completed')
        self.assertTrue(list((self.out / 'history').glob('*/result.json')))

    def test_invalid_json_recompose_retires_previous_success(self):
        self.render()
        self.ledger_path.write_text('{broken', encoding='utf-8')
        with self.assertRaises(ValueError): ev.compose(self.work, self.out, self.ledger_path)
        self.assertNotEqual(ev.read_json(self.out / 'result.json')['status'], 'completed')

    def test_check_failure_retires_active_success(self):
        self.render()
        self.task.write_text('Changed requirements', encoding='utf-8')
        self.assertFalse(ev.check(self.work, self.out)['valid'])
        self.assertNotEqual(ev.read_json(self.out / 'result.json')['status'], 'completed')

    def test_archive_failure_cannot_leave_a_valid_success(self):
        self.render()
        with patch.object(ev.shutil, 'copyfile', side_effect=OSError('synthetic archive failure')):
            with self.assertRaises(OSError): self.render()
        self.assertNotEqual(ev.read_json(self.out / 'result.json')['status'], 'completed')
        self.assertFalse(ev.check(self.work, self.out)['valid'])

    def test_unicode_minus_is_not_a_positive_number(self):
        self.ledger['sections'][0]['paragraphs'][0]['text'] = 'The training batch size is −32.'
        self.assertNotEqual(self.render()['status'], 'completed')

    def test_reindex_cannot_hide_source_change(self):
        self.render()
        with self.source.open('a', encoding='utf-8') as stream: stream.write('\nCorrection: training was actually 16.\n')
        ev.index(self.work, [self.source])
        self.assertFalse(ev.check(self.work, self.out)['valid'])

    def test_paragraph_parameter_mismatch_prevents_completion(self):
        self.ledger['sections'][0]['paragraphs'][0]['text'] = 'The training batch size is 128.'
        self.assertNotEqual(self.render()['status'], 'completed')

    def test_chinese_numeric_mismatch_prevents_completion(self):
        self.ledger['sections'][0]['paragraphs'][0]['text'] = '训练批大小为128条。'
        self.assertNotEqual(self.render()['status'], 'completed')

    def test_empty_required_text_cannot_complete(self):
        self.assertNotEqual(self.render({'custom': ''})['status'], 'completed')

    def test_manuscript_contract_matches_actual_file(self):
        with self.assertRaises(ValueError): self.render({'custom': 'checked', 'manuscript': 'An unrelated answer.'})

    def test_boolean_schema_and_boolean_enum(self):
        self.assertTrue(ev.schema_errors({}, False))
        self.assertTrue(ev.schema_errors(True, {'enum': [1]}))
        self.assertTrue(ev.schema_errors({'x': 'bad'}, {'additionalProperties': {'type': 'integer'}}))

    def test_strict_contract_without_status_uses_provenance(self):
        self.reset_contract({'type': 'object', 'properties': {'case_id': {'type': 'string'},
            'manuscript': {'type': 'string'}}, 'required': ['case_id', 'manuscript'], 'additionalProperties': False})
        result = self.render({})
        self.assertNotIn('status', result)
        self.assertEqual(ev.read_json(self.out / 'provenance.json')['outcome'], 'completed')
        self.assertTrue(ev.check(self.work, self.out)['valid'])

    def test_success_only_enum_can_complete_after_real_review(self):
        self.reset_contract({'type': 'object', 'properties': {'case_id': {'type': 'string'},
            'status': {'enum': ['complete']}, 'manuscript': {'type': 'string'}},
            'required': ['case_id', 'status', 'manuscript'], 'additionalProperties': False})
        self.assertEqual(self.render({})['status'], 'complete')

    def test_reusing_review_after_source_reindex_stays_partial(self):
        self.render()
        with self.source.open('a', encoding='utf8') as f: f.write('\nUnrelated correction.\n')
        ev.index(self.work, [self.source])
        result = ev.compose(self.work, self.out, self.ledger_path, self.root / 'mapping.json',
                            review=self.work / 'review.json')
        self.assertNotEqual(result['status'], 'completed')

    def test_integer_evidence_does_not_round(self):
        self.assertFalse(ev.number_present(9007199254740992, 'n = 9007199254740993'))
        self.assertTrue(ev.number_present(9007199254740993, 'n = 9007199254740993'))

    def test_sentence_period_does_not_hide_decimal_evidence(self):
        self.assertTrue(ev.number_present(22.04, 'The OS is Ubuntu 22.04.'))
        self.assertTrue(ev.number_present(0.001, 'Learning rate: 1e-3.'))

    def test_non_json_python_literals_remain_indexable(self):
        self.source.write_text("allowed = {1, 2}\nblob = b'abc'\nz = 2j\n", encoding='utf8')
        path = self.root / 'code.py'
        path.write_bytes(self.source.read_bytes())
        result = ev.index(self.work, [path])
        self.assertEqual(result['sources'][0]['status'], 'indexed')
        self.assertEqual(len(result['sources'][0]['candidates']), 3)

    def test_supported_calculation_and_wrong_result(self):
        paragraph = self.ledger['sections'][0]['paragraphs'][0]
        paragraph.update(text='The batch-size difference is 32.', evidence=['E1', 'E2'],
                         calculations=[{'operation': 'subtract', 'operands': [64, 32], 'value': 32}])
        self.assertEqual(self.render()['status'], 'completed')
        paragraph['calculations'][0]['value'] = 31
        with self.assertRaises(ValueError): self.render()

    def test_plain_paragraph_presentation_has_no_audit_appendices(self):
        self.ledger['presentation'] = {'title': False, 'headings': False, 'citations': 'none', 'audit_appendix': False}
        self.render()
        self.assertEqual((self.out / 'manuscript.md').read_text(encoding='utf8').strip(),
                         'The training batch size is 32.')

    def test_scoped_edit_preserves_original_bytes(self):
        prefix = '原稿前文\r\n'.encode('utf8')
        selected = b'OLD METHOD\r\n'
        suffix = '\r\n原稿结尾\r\n'.encode('utf8')
        draft = self.root / 'draft.md'
        draft.write_bytes(prefix + selected + suffix)
        self.ledger['presentation'] = {'title': False, 'headings': False, 'citations': 'none', 'audit_appendix': False}
        self.ledger['edit'] = {'start_byte': len(prefix), 'end_byte': len(prefix) + len(selected)}
        self.render(previous=draft)
        actual = (self.out / 'manuscript.md').read_bytes()
        self.assertTrue(actual.startswith(prefix))
        self.assertTrue(actual.endswith(suffix))
        self.assertIn(b'batch size is 32', actual)


if __name__ == '__main__': unittest.main()
