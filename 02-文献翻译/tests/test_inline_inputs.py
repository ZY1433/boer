"""Synthetic inline-source regressions; no remote models or scored cases."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'submission' / 'scripts'))
import translate as tr
from contracts import pointer_get


class InlineInputTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='literature-inline-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.case_path = self.root / 'case.json'
        self.work = self.root / 'work'
        self.output = self.root / 'output'
        (self.root / 'task.md').write_text('Translate all original source material.', encoding='utf-8')

    def prepare(self, fields, material=None):
        self.case = {'case_id': 'inline-demo', **fields}
        tr.write_json(self.case_path, self.case)
        args = SimpleNamespace(case=self.case_path, task=None, material=material, work=self.work,
                               contract_schema=None, pdftotext=None, pdf_engine='auto')
        with redirect_stdout(io.StringIO()):
            tr.prepare(args)
        return tr.read_json(self.work / 'state.json')

    def pack(self):
        with redirect_stdout(io.StringIO()):
            tr.pack(SimpleNamespace(work=self.work, glossary=None, target='zh-CN', batch_chars=12000))
        return tr.read_json(self.work / 'packet.json')

    def assert_real_pointers(self, state):
        for segment in state['segments']:
            self.assertEqual(segment['location']['file'], 'case.json')
            location = segment['location']
            text = pointer_get(self.case, location['json_pointer'])
            self.assertEqual(text[location.get('char_start'):location.get('char_end')], segment['source'])

    def test_source_text_is_preserved_and_tracks_case_file(self):
        original = 'Catalytic activity\n\nAt 5 mg, no increase was observed.'
        state = self.prepare({'source_text': original})
        self.assertEqual([s['source'] for s in state['segments']], original.split('\n\n'))
        self.assert_real_pointers(state)
        self.assertEqual(state['segments'][0]['location']['json_pointer'], '/source_text')
        self.assertEqual(state['sources'][0]['path'], str(self.case_path))
        self.assertEqual(state['sources'][0]['sha256'], tr.digest(self.case_path.read_bytes()))
        self.assertFalse(state['issues'])
        self.assertEqual(len(self.pack()['segments']), 2)

    def test_explicit_segment_lists_have_value_pointers(self):
        state = self.prepare({'source_segments': [
            'Heading', {'source': 'First original paragraph.', 'location': {'json_pointer': '/fake', 'page': 3}},
            {'source_text': 'Second original paragraph.'}]})
        self.assertEqual([s['source'] for s in state['segments']],
                         ['Heading', 'First original paragraph.', 'Second original paragraph.'])
        self.assert_real_pointers(state)
        self.assertEqual([s['location']['json_pointer'] for s in state['segments']],
                         ['/source_segments/0', '/source_segments/1/source', '/source_segments/2/source_text'])

    def test_segments_objects_and_named_input_containers(self):
        state = self.prepare({'inputs': {'segments': [{'source': 'Input paragraph.'}]},
                              'documents': [{'source_text': 'Document paragraph.'}]})
        self.assertEqual(len(state['segments']), 2)
        self.assert_real_pointers(state)
        self.assertEqual(len(state['sources']), 1)

    def test_task_examples_contract_and_metadata_are_not_sources(self):
        decoy = {'source_text': 'Do not translate this example.', 'segments': [{'source': 'Not an original.'}]}
        state = self.prepare({'task': decoy, 'examples': [decoy],
                              'output_contract': {'type': 'object', 'properties': {}, 'examples': [decoy]},
                              'metadata': decoy, 'instructions': decoy, 'inputs': {'metadata': decoy}})
        self.assertEqual(state['segments'], [])
        self.assertIn('materials_missing', [issue['code'] for issue in state['issues']])

    def test_multiple_inline_representations_require_resolution(self):
        state = self.prepare({'source_text': 'Version one.', 'segments': [{'source': 'Version two.'}]})
        self.assertEqual(state['segments'], [])
        self.assertIn('inline_source_conflict', [issue['code'] for issue in state['issues']])

    def test_invalid_explicit_list_is_not_silently_truncated(self):
        state = self.prepare({'source_segments': [{'source': 'Valid paragraph.'}, {'text': 'Ambiguous paragraph.'}]})
        self.assertEqual(state['segments'], [])
        self.assertIn('invalid_inline_source', [issue['code'] for issue in state['issues']])

    def test_file_and_inline_sources_are_both_retained_with_review_issue(self):
        (self.root / 'paper.txt').write_text('File paragraph.', encoding='utf-8')
        state = self.prepare({'materials': ['paper.txt'], 'source_text': 'Inline paragraph.'})
        self.assertEqual({s['source'] for s in state['segments']}, {'File paragraph.', 'Inline paragraph.'})
        self.assertEqual({s['file'] for s in state['sources']}, {'case.json', 'paper.txt'})
        self.assertIn('mixed_input_sources', [issue['code'] for issue in state['issues']])

    def test_declared_unknown_extension_is_not_silently_dropped(self):
        state = self.prepare({'materials': ['missing.docx'], 'source_text': 'Inline paragraph.'})
        self.assertIn('file_missing', [issue['code'] for issue in state['issues']])

    def test_missing_declared_file_still_prevents_success(self):
        state = self.prepare({'materials': ['missing.txt'], 'source_text': 'Catalytic activity'})
        self.assertIn('file_missing', [issue['code'] for issue in state['issues']])
        packet = self.pack()
        self.assertEqual(len(packet['segments']), 1)
        segment = packet['segments'][0]
        target = '催化活性'
        tr.write_json(self.root / 'translations.json', {'fingerprint': packet['fingerprint'], 'translations': [{
            'id': segment['id'], 'source_hash': segment['source_hash'], 'target': target,
            'basis': 'The title describes catalytic activity.', 'review': {key: 'verified' for key in tr.REVIEW_KEYS},
            'uncertainty': [], 'sentence_alignment': [{'source_quote': segment['source'], 'target_quote': target}]}]})
        tr.write_json(self.work / 'review.json', {'scope': 'All declared sources.', 'layout_verified': True,
                                               'resolved_issues': [], 'changes': []})
        with redirect_stdout(io.StringIO()):
            code = tr.assemble(SimpleNamespace(work=self.work, output=self.output, glossary=None,
                translation=[self.root / 'translations.json'], contract_values=None, contract_map=None))
        self.assertEqual(code, 2)
        audit = tr.read_json(self.output / 'audit.json')
        self.assertEqual(audit['status'], 'partial')
        self.assertIn('file_missing', [issue['code'] for issue in audit['uncertainty']])

    def test_case_change_invalidates_prepared_inline_source(self):
        state = self.prepare({'source_text': 'Original paragraph.'})
        self.pack()
        self.case['source_text'] = 'Changed paragraph.'
        tr.write_json(self.case_path, self.case)
        with self.assertRaisesRegex(ValueError, 'material changed'):
            tr.verify_sources(state)
        with self.assertRaisesRegex(ValueError, 'material changed'):
            self.pack()

    def test_inline_source_can_complete_normal_assemble(self):
        self.prepare({'source_text': 'Catalytic activity'})
        packet = self.pack()
        segment = packet['segments'][0]
        tr.write_json(self.root / 'translations.json', {'fingerprint': packet['fingerprint'], 'translations': [{
            'id': segment['id'], 'source_hash': segment['source_hash'], 'target': '催化活性',
            'basis': 'The title describes catalytic activity.', 'review': {key: 'verified' for key in tr.REVIEW_KEYS},
            'uncertainty': [], 'sentence_alignment': [{'source_quote': 'Catalytic activity', 'target_quote': '催化活性'}]}]})
        tr.write_json(self.work / 'review.json', {'scope': 'The complete inline title.', 'layout_verified': True,
                                               'resolved_issues': [], 'changes': []})
        with redirect_stdout(io.StringIO()):
            code = tr.assemble(SimpleNamespace(work=self.work, output=self.output, glossary=None,
                translation=[self.root / 'translations.json'], contract_values=None, contract_map=None))
        self.assertEqual(code, 0)
        result = tr.read_json(self.output / 'result.json')
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['bilingual'][0]['location']['json_pointer'], '/source_text')


if __name__ == '__main__':
    unittest.main(verbosity=2)
