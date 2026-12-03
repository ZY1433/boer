"""Rebatch editable drafts without resurrecting old translations."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
import test_editable_drafts as fixture

read, write = fixture.read, fixture.write
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'submission' / 'scripts'))
import translate as tr


class RebatchTests(unittest.TestCase):
    setUp = fixture.EditableDraftTest.setUp
    cli = fixture.EditableDraftTest.cli
    prepare = fixture.EditableDraftTest.prepare
    current_draft = fixture.EditableDraftTest.current_draft
    assemble = fixture.EditableDraftTest.assemble

    def start(self, chars=10000):
        self.prepare('First source paragraph.\n\nSecond source paragraph.\n\nThird source paragraph.')
        return self.pack(chars)

    def pack(self, chars, *extra, expected=0):
        self.cli('pack', '--batch-chars', chars, *extra, expected=expected)
        return read(self.work / 'batch-index.json')

    def paths(self):
        return [self.work / path for path in read(self.work / 'batch-index.json')['draft_files']]

    def rows(self):
        return [row for path in self.paths() for row in read(path)['translations']]

    def edit(self, sid, target):
        for path in self.paths():
            data = read(path)
            for row in data['translations']:
                if row['id'] == sid:
                    row['sentences'][0]['target'] = target
                    row.update(basis='Reviewed the original paragraph.', reviewed_all=True)
                    write(path, data)
                    return
        self.fail('Missing current segment ' + sid)

    def test_filled_rows_survive_smaller_batches_and_assemble(self):
        self.start()
        for row, target in zip(self.rows(), ['第一段原文。', '第二段原文。', '第三段原文。']):
            self.edit(row['id'], target)
        old = {path: path.read_bytes() for path in self.paths()}
        expected = self.rows()
        self.pack(1)
        self.assertEqual(self.rows(), expected)
        self.assertEqual(len(self.paths()), 3)
        self.assertTrue(all(path.read_bytes() == data for path, data in old.items()))
        self.assertEqual(self.assemble()['status'], 'success')

    def test_round_trips_preserve_latest_edits_including_clear(self):
        self.start()
        first, second, third = [row['id'] for row in self.rows()]
        self.edit(first, 'Original translation')
        first_paths = self.paths()
        self.pack(1)
        self.edit(first, '')
        self.edit(second, 'New second translation')
        expected = self.rows()
        self.pack(10000)
        self.assertEqual(self.rows(), expected)
        self.assertNotEqual(self.paths(), first_paths)
        self.edit(third, 'Latest third translation')
        expected = self.rows()
        self.pack(1)
        self.assertEqual(self.rows(), expected)
        self.assertEqual(self.rows()[0]['sentences'][0]['target'], '')

    def test_same_layout_retry_keeps_paths_and_bytes(self):
        self.start(1)
        self.edit(self.rows()[0]['id'], 'Editing in progress')
        index = read(self.work / 'batch-index.json')
        before = {path: path.read_bytes() for path in self.paths()}
        self.pack(1)
        self.assertEqual(read(self.work / 'batch-index.json'), index)
        self.assertTrue(all(path.read_bytes() == data for path, data in before.items()))

    def test_language_glossary_and_scope_changes_do_not_migrate(self):
        self.start()
        sid = self.rows()[0]['id']
        self.edit(sid, 'Original target')
        old = {path: path.read_bytes() for path in self.paths()}
        self.pack(1, '--target', 'de')
        self.assertFalse(any(row['sentences'][0]['target'] for row in self.rows()))
        self.edit(sid, 'German target')
        write(self.work / 'glossary.json', [{'source': 'source', 'target': 'Quelle'}])
        self.pack(10000, '--target', 'de')
        self.assertFalse(any(row['sentences'][0]['target'] for row in self.rows()))
        self.edit(sid, 'Locked target')
        write(self.root / 'scope.json', {'ids': [sid], 'reason': 'Only requested first paragraph'})
        self.pack(1, '--target', 'de', '--scope-file', self.root / 'scope.json')
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.rows()[0]['sentences'][0]['target'], '')
        self.assertTrue(all(path.read_bytes() == data for path, data in old.items()))

    def test_changed_material_cannot_rebatch(self):
        self.start()
        self.edit(self.rows()[0]['id'], 'Keep this draft')
        before = {path: path.read_bytes() for path in self.paths()}
        (self.root / 'paper.txt').write_text('Changed material.', encoding='utf-8')
        self.pack(1, expected=1)
        self.assertTrue(all(path.read_bytes() == data for path, data in before.items()))

    def test_modified_source_or_hash_is_rejected_without_rewriting_work(self):
        self.start()
        path = self.paths()[0]
        original = read(path)
        for field in ['source', 'source_hash', 'id']:
            data = read(path)
            if field == 'source':
                data['translations'][0]['sentences'][0]['source'] = 'Forged original.'
            else:
                data['translations'][0][field] = 'forged'
            write(path, data)
            before = {p: p.read_bytes() for p in [path, self.work / 'packet.json', self.work / 'batch-index.json']}
            self.pack(1, expected=1)
            self.assertTrue(all(p.read_bytes() == raw for p, raw in before.items()))
            write(path, original)

    def test_duplicate_or_missing_rows_are_explicit_conflicts(self):
        self.start()
        path = self.paths()[0]
        original = read(path)
        for rows in [original['translations'][:-1], original['translations'] + [original['translations'][0]]]:
            write(path, {**original, 'translations': rows})
            before = (self.work / 'batch-index.json').read_bytes()
            self.pack(1, expected=1)
            self.assertEqual((self.work / 'batch-index.json').read_bytes(), before)

    def test_legacy_index_initializes_empty_without_importing_old_translations(self):
        self.prepare('Original paragraph.')
        state = read(self.work / 'state.json')
        fingerprint = tr.digest([state['source_fingerprint'], [], 'zh-CN'])
        write(self.work / 'batch-index.json', {'fingerprint': fingerprint, 'files': ['batch-001.json']})
        legacy = self.root / 'translations.json'
        write(legacy, {'fingerprint': fingerprint, 'translations': [{'target': 'Legacy translation'}]})
        before = legacy.read_bytes()
        self.pack(1)
        self.assertEqual(self.rows()[0]['sentences'][0]['target'], '')
        self.assertEqual(legacy.read_bytes(), before)

    def test_index_missing_draft_files_is_not_mistaken_for_legacy(self):
        self.start()
        index = read(self.work / 'batch-index.json')
        del index['draft_files']
        write(self.work / 'batch-index.json', index)
        before = (self.work / 'batch-index.json').read_bytes()
        self.pack(1, expected=1)
        self.assertEqual((self.work / 'batch-index.json').read_bytes(), before)

    def test_valid_manual_sentence_boundaries_are_preserved(self):
        self.start()
        path = self.paths()[0]
        data = read(path)
        data['translations'][0]['sentences'] = [
            {'source': 'First source', 'target': '第一段'}, {'source': 'paragraph.', 'target': '原文。'}]
        write(path, data)
        expected = self.rows()
        self.pack(1)
        self.assertEqual(self.rows(), expected)

    def test_splitting_a_protected_token_is_rejected(self):
        self.prepare('Dose 5 mg.\n\nOther source paragraph.')
        self.pack(10000)
        path = self.paths()[0]
        data = read(path)
        row = data['translations'][0]
        token = next(iter(row['locks']))
        text = row['sentences'][0]['source']
        offset = text.index(token) + 2
        row['sentences'] = [{'source': text[:offset], 'target': ''}, {'source': text[offset:], 'target': ''}]
        write(path, data)
        before = path.read_bytes()
        self.pack(1, expected=1)
        self.assertEqual(path.read_bytes(), before)

    def test_reformatted_packet_does_not_create_a_false_conflict(self):
        self.start()
        path = self.work / 'packet.json'
        write(path, read(path))
        before = path.read_bytes()
        self.pack(1)
        self.assertEqual(path.read_bytes(), before)

    def test_missing_current_file_does_not_become_an_empty_draft(self):
        self.start()
        path = self.paths()[0]
        path.rename(path.with_suffix('.saved'))
        before = (self.work / 'batch-index.json').read_bytes()
        self.pack(1, expected=1)
        self.assertEqual((self.work / 'batch-index.json').read_bytes(), before)
        self.assertFalse(path.exists())

    def test_packet_identity_change_does_not_migrate(self):
        self.start()
        path = self.work / 'packet.json'
        packet = read(path)
        packet['segments'][0]['id'] = 'changed-identity'
        write(path, packet)
        before = path.read_bytes()
        index_before = (self.work / 'batch-index.json').read_bytes()
        self.pack(1, expected=1)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual((self.work / 'batch-index.json').read_bytes(), index_before)

    def test_interrupted_copy_retry_preserves_current_work(self):
        self.start()
        sid = self.rows()[0]['id']
        self.edit(sid, 'Work before interruption')
        old = {path: path.read_bytes() for path in self.paths()}
        index_before = (self.work / 'batch-index.json').read_bytes()
        original_write = tr.write_json

        def interrupted(path, value):
            original_write(path, value)
            raise OSError('synthetic interrupted write')

        with patch.object(tr, 'write_json', side_effect=interrupted), self.assertRaisesRegex(OSError, 'interrupted'):
            tr.pack(SimpleNamespace(work=self.work, glossary=None, target='zh-CN', batch_chars=1, scope_file=None))
        self.assertEqual((self.work / 'batch-index.json').read_bytes(), index_before)
        self.assertTrue(all(path.read_bytes() == raw for path, raw in old.items()))
        self.edit(sid, '')
        expected = self.rows()
        self.pack(1)
        self.assertEqual(self.rows(), expected)

    def test_concurrent_edit_keeps_current_index_and_is_preserved_on_retry(self):
        self.start()
        sid = self.rows()[0]['id']
        index_before = (self.work / 'batch-index.json').read_bytes()
        original_write = tr.write_json

        def concurrent(path, value):
            original_write(path, value)
            self.edit(sid, 'Latest concurrent edit')

        with patch.object(tr, 'write_json', side_effect=concurrent), self.assertRaisesRegex(ValueError, 'changed while packing'):
            tr.pack(SimpleNamespace(work=self.work, glossary=None, target='zh-CN', batch_chars=1, scope_file=None))
        self.assertEqual((self.work / 'batch-index.json').read_bytes(), index_before)
        expected = self.rows()
        self.pack(1)
        self.assertEqual(self.rows(), expected)


if __name__ == '__main__':
    unittest.main(verbosity=2)
