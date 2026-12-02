"""Regressions from concrete v0.1.0 data-loss probes, not official cases."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'submission' / 'scripts'))
from formats import export_bib, export_ris, read_bib, read_ris
from manage import deduplicate, edit_manuscript, render_numeric


def record(**extra):
    return {'id': 'a', 'type': 'article-journal', 'title': 'Measured results',
            'author': [{'family': 'Smith', 'given': 'Alice'}],
            'issued': {'date-parts': [[2024]]}, **extra}


class IdentityFidelity(unittest.TestCase):
    def test_family_and_given_boundaries_are_identity(self):
        a = record(author=[{'family': 'Li', 'given': 'Na'}])
        b = record(id='b', author=[{'family': 'Lin', 'given': 'A'}])
        self.assertEqual(len(deduplicate([a, b])[0]), 2)

    def test_mathematical_title_symbols_are_identity(self):
        for first, second in [('dose < 5 mg', 'dose > 5 mg'), ('charge -1', 'charge +1'),
                              ('p = 0.05', 'p = 005'), ('A/B ratio', 'AB ratio')]:
            with self.subTest(first=first):
                self.assertEqual(len(deduplicate([record(title=first), record(id='b', title=second)])[0]), 2)

    def test_normal_spacing_case_terminal_punctuation_still_merge(self):
        self.assertEqual(len(deduplicate([record(), record(id='b', title=' MEASURED   results. ')])[0]), 1)


class ExchangeFidelity(unittest.TestCase):
    def test_literal_author_and_and_group_roundtrip(self):
        r = record(author=[{'literal': 'Research and Development Group'}, {'family': 'Smith', 'given': 'Alice'}])
        self.assertEqual(read_bib(export_bib([r]))[0]['author'], r['author'])
        imported = read_bib('@article{a, title={Title}, author={{Research and Development Group} and Smith, Alice}, year={2024}}')
        self.assertEqual(imported[0]['author'], r['author'])

    def test_ris_single_author_tag_does_not_split_and(self):
        r = read_ris('TY  - JOUR\nID  - a\nTI  - Title\nAU  - Research and Development Group,\nPY  - 2024\nER  -')[0]
        self.assertEqual(r['author'], [{'literal': 'Research and Development Group'}])

    def test_ris_literal_author_roundtrip(self):
        r = record(author=[{'literal': 'Research and Development Group'}])
        self.assertEqual(read_ris(export_ris([r]))[0]['author'], r['author'])

    def test_ris_isbn_abstract_pages_preserved(self):
        r = record(type='book', ISBN='9781234567890', abstract='Summary & findings.', page='12--19')
        ris = export_ris([r])
        self.assertIn('SP  - 12\n', ris)
        self.assertIn('EP  - 19\n', ris)
        imported = read_ris(ris)[0]
        for field in ('ISBN', 'abstract', 'page'):
            self.assertEqual(imported[field], r[field])

    def test_bib_already_mapped_fields_not_lost(self):
        r = record(ISBN='9781234567890', abstract='Summary & findings.')
        imported = read_bib(export_bib([r]))[0]
        for field in ('ISBN', 'abstract'):
            self.assertEqual(imported[field], r[field])

    @unittest.skipUnless(shutil.which('pandoc'), 'Requires independent parser')
    def test_bib_special_characters_with_independent_parser(self):
        r = record(title=r'Accuracy 95% & A_B {test} #1 $2 \path', author=[{'literal': 'Research and Development Group'}])
        result = subprocess.run(['pandoc', '-f', 'bibtex', '-t', 'csljson'], input=export_bib([r]),
                                capture_output=True, text=True, encoding='utf-8', check=True)
        imported = json.loads(result.stdout)[0]
        self.assertEqual(imported['title'], r['title'])
        self.assertEqual(imported['author'], r['author'])

    def test_exported_special_characters_roundtrip_locally(self):
        r = record(title=r'Accuracy 95% & A_B {test} #1 $2 \path')
        self.assertEqual(read_bib(export_bib([r]))[0]['title'], r['title'])

    @unittest.skipUnless(shutil.which('pandoc'), 'Requires independent parser')
    def test_imported_tex_author_preserves_raw_and_warns(self):
        source = r"@article{a,title={Study},author={Garc{\'i}a, Jos{\'e}},year={2024}}"
        imported = read_bib(source)
        self.assertTrue(any(w['field'] == 'author' for w in imported[0].get('_format_warnings', [])))
        def external(text):
            result = subprocess.run(['pandoc', '-f', 'bibtex', '-t', 'csljson'], input=text,
                                    capture_output=True, text=True, encoding='utf-8', check=True)
            return json.loads(result.stdout)[0]['author']
        self.assertEqual(external(export_bib(imported)), external(source))


class CitationFidelity(unittest.TestCase):
    def test_code_and_link_contexts_not_rewritten(self):
        examples = ['[site](https://example.org/[@a])', '    [@a]\n',
                    '  ```text\n[@a]\n  ```\n', '```text\n[@a]',
                    '`` code ` [@a] ``', '<https://example.org/[@a]>', r'\[@a]']
        for text in examples:
            with self.subTest(text=text):
                issues = []
                rendered, _, order, mapping = render_numeric(text, {'a': record()}, {'a': 'a'}, [], issues)
                self.assertEqual(rendered, text)
                self.assertEqual(order, [])
                self.assertEqual(mapping, [])

    def test_multiline_claim_evidence_matches_complete_sentence(self):
        text = 'Measured\nresult. [@a]'
        evidence = [{'reference_id': 'a', 'claim': 'Measured\nresult.', 'status': 'quote_located', 'agent_assessment': 'supports'}]
        issues = []
        _, _, _, mapping = render_numeric(text, {'a': record()}, {'a': 'a'}, evidence, issues)
        self.assertEqual(mapping[0]['support_status'], 'agent_assessed_support_with_quote')
        self.assertEqual(issues, [])

    def test_mathematical_comparison_is_prose_not_html(self):
        text = 'Dose < 5 mg was tested. [@a] Dose > 10 mg was excluded.'
        evidence = [{'reference_id': 'a', 'claim': 'Dose < 5 mg was tested.',
                     'status': 'quote_located', 'agent_assessment': 'supports'}]
        issues = []
        rendered, _, order, mapping = render_numeric(text, {'a': record()}, {'a': 'a'}, evidence, issues)
        self.assertEqual(order, ['a'])
        self.assertEqual(rendered, text.replace('[@a]', '[1]'))
        self.assertEqual(mapping[0]['support_status'], 'agent_assessed_support_with_quote')

    def test_legal_html_tag_attributes_remain_protected(self):
        text = '<span title="[@a]">Label</span> Real claim. [@a]'
        rendered, _, order, mapping = render_numeric(text, {'a': record()}, {'a': 'a'}, [], [])
        self.assertIn('title="[@a]"', rendered)
        self.assertEqual(order, ['a'])
        self.assertEqual(len(mapping), 1)

    def test_unsupported_narrative_locator_footnote_reported(self):
        for text in ['A narrative @a reports evidence.', 'Claim [-@a].', 'Claim [@a, p. 4].', r'Claim \citep[p. 4]{a}.', 'Claim [^1].']:
            with self.subTest(text=text):
                issues = []
                edit_manuscript(text, {}, {'a': 'a'}, {'a': record()}, Path('.'), [], issues, [])
                self.assertTrue(any(i['code'] == 'unsupported_citation_syntax' for i in issues))


if __name__ == '__main__':
    unittest.main()
