"""State-machine fixtures are explicitly not real compilations or visual approvals."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
import test_workflow as base
w = base.w


class ReviewRegressionTest(unittest.TestCase):
    setUp = base.WorkflowTest.setUp
    tearDown = base.WorkflowTest.tearDown
    args = base.WorkflowTest.args

    def build_fixture(self, name='first'):
        pdf = self.out / f'{name}.pdf'
        pdf.write_bytes(b'%PDF-test-fixture-not-a-real-compile-' + name.encode())
        report = {'status': 'compiled', 'input_manifest': w.inventory(self.out / 'editable'),
                  'pdf': pdf.name, 'pdf_sha256': w.sha(pdf), 'diagnostics': []}
        w.save(self.out / 'build.json', report)

    def approve_fixture(self):
        self.fields = self.root / 'fields.json'; self.review = self.root / 'review.json'
        w.save(self.fields, {'custom': 'synthetic result'})
        w.finalize(self.args(fields=str(self.fields), review=None))
        review = w.read(self.out / 'review-template.json') if (self.out / 'review-template.json').exists() else {}
        review.update({k: True for k in ['science_checked','template_checked','layout_checked','contract_checked','requirements_checked']})
        review.update(notes='Synthetic state-machine fixture, not scientific/visual approval.', sources=[{'source':'input/task.md:1','output':'editable/main.tex:1'}], uncertainty=[])
        w.save(self.review, review)
        return w.finalize(self.args(fields=str(self.fields), review=str(self.review)))

    def test_unbound_review_cannot_complete(self):
        self.build_fixture();self.approve_fixture()
        review=w.read(self.review);review.pop('binding',None);w.save(self.review,review)
        self.assertEqual(w.finalize(self.args(fields=str(self.fields),review=str(self.review)))[1],2)

    def test_rebuild_cannot_reuse_old_review(self):
        self.build_fixture();self.assertEqual(self.approve_fixture()[1],0)
        (self.out/'editable/main.tex').write_text('Changed scientific value 999',encoding='utf8')
        self.build_fixture('second')
        self.assertEqual(w.finalize(self.args(fields=str(self.fields),review=str(self.review)))[1],2)

    def test_mapping_change_cannot_reuse_review(self):
        self.build_fixture();self.approve_fixture();w.save(self.fields,{'custom':'different answer'})
        self.assertEqual(w.finalize(self.args(fields=str(self.fields),review=str(self.review)))[1],2)

    def test_changed_original_task_cannot_complete(self):
        self.build_fixture();self.approve_fixture();self.task.write_text('New requirement',encoding='utf8')
        self.assertEqual(w.finalize(self.args(fields=str(self.fields),review=str(self.review)))[1],2)

    def test_failed_build_preparation_cannot_revive_old_pdf(self):
        self.build_fixture();self.approve_fixture()
        with patch.object(w.shutil,'copytree',side_effect=OSError('copy failure fixture')):
            with self.assertRaises(OSError):w.build(self.args(backend='tectonic',engine='pdflatex',timeout=1,bundle=None,allow_network=False))
        self.assertEqual(w.finalize(self.args(fields=str(self.fields),review=str(self.review)))[1],2)

    def test_invalid_finalize_retires_success(self):
        self.build_fixture();self.approve_fixture();self.fields.write_text('{broken',encoding='utf8')
        with self.assertRaises(ValueError):w.finalize(self.args(fields=str(self.fields),review=str(self.review)))
        self.assertNotEqual(w.read(self.out/'result.json').get('status'),'complete')
        self.assertEqual(w.read(self.out/'audit.json')['status'],'partial')

    def test_check_retires_success_after_manual_source_change(self):
        self.build_fixture();self.approve_fixture()
        (self.out/'editable/main.tex').write_text(r'\documentclass{article}\begin{document}New text\end{document}',encoding='utf8')
        w.check(self.args())
        self.assertEqual(w.read(self.out/'audit.json')['status'],'partial')
        self.assertNotEqual(w.read(self.out/'result.json')['status'],'complete')

    def test_patch_preserves_bom_and_mixed_newlines(self):
        target=self.out/'editable/main.tex';original=b'\xef\xbb\xbfBefore\r\nHi\nAfter\r\n';target.write_bytes(original)
        spec=self.root/'patch.json';w.save(spec,{'file':'main.tex','before':'Hi','after':'Hello','reason':'Task',
            'evidence':[{'file':'input/task.md','quote':'Change Hi to Hello','locator':'line 1'}]})
        w.patch(self.args(spec=str(spec)))
        self.assertEqual(target.read_bytes(),original.replace(b'Hi',b'Hello'))

    def test_warning_own_input_line_precedes_later_error(self):
        issues=w.diagnose("LaTeX Warning: Reference `x' on page 1 undefined on input line 10.\n! Undefined control sequence.\nl.12 \\fracc")
        self.assertEqual(issues[0]['line'],10);self.assertEqual(issues[1]['line'],12)

    def test_schema_required_without_properties(self):
        schema={'type':'object','required':['custom']}
        self.assertEqual(w.contract_fields(schema),['custom'])
        self.assertTrue(w.validate_contract(schema,{})[0])

    def test_empty_required_text_is_unfilled(self):
        self.assertTrue(w.validate_contract({'custom':'required text'},{'custom':''})[0])

    def test_miktex_environment_failures_are_diagnosed(self):
        for message in ["The package database is locked and cannot be accessed.",
                        "The program 'latexmk' could not be found.",
                        "MiKTeX could not find the script engine 'perl' which is required to execute 'latexmk'."]:
            with self.subTest(message=message):
                self.assertTrue(any(row['kind']=='tool_setup' and row['severity']=='error' for row in w.diagnose(message)))

    def test_nonzero_exit_keeps_failure_diagnostic(self):
        def failed_process(command, cwd, timeout, env=None):
            return {'command':command,'returncode':1,'failure':None,'seconds':0,
                    'log':'Sorry, but latexmk.EXE did not succeed. See the local engine log.'}
        with patch.object(w.shutil,'which',return_value='synthetic-latexmk'),patch.object(w,'run_process',side_effect=failed_process):
            result,code=w.build(self.args(backend='latexmk',engine='pdflatex',timeout=1,bundle=None,allow_network=False))
        self.assertEqual(code,2)
        self.assertTrue(any(row['severity']=='error' for row in result['diagnostics']))

    def test_bibliography_failure_blocks_clean_tex_pass(self):
        def fake_process(command, cwd, timeout, env=None):
            if '--outdir' in command:
                products=Path(command[command.index('--outdir')+1])
                (products/'main.pdf').write_bytes(b'%PDF-synthetic-bibliography-failure-fixture')
                (products/'main.log').write_text('Output written on main.xdv (1 page).',encoding='utf8')
                (products/'main.blg').write_text("I couldn't open style file missing.bst\nI found no style file---while reading file main.aux\n(There were 2 error messages)",encoding='utf8')
            return {'command':command,'returncode':0,'failure':None,'seconds':0,'log':'Synthetic process fixture'}
        with patch.object(w.shutil,'which',side_effect=lambda name: 'synthetic-tectonic' if name=='tectonic' else None),patch.object(w,'run_process',side_effect=fake_process):
            result,code=w.build(self.args(backend='tectonic',engine='pdflatex',timeout=1,bundle=None,allow_network=False))
        self.assertEqual(code,2)
        self.assertIn('bibliography_error',{x['kind'] for x in result['diagnostics']})

    @unittest.skipUnless(os.name=='nt','Windows rooted-path semantics')
    def test_windows_rooted_path_rejected_without_hang(self):
        code='import importlib.util,sys; s=importlib.util.spec_from_file_location("w",sys.argv[1]); w=importlib.util.module_from_spec(s); s.loader.exec_module(w)\ntry:w.inside(sys.argv[2],r"\\outside.tex")\nexcept ValueError:sys.exit(0)\nsys.exit(1)'
        r=subprocess.run([sys.executable,'-B','-c',code,str(base.ROOT/'submission/scripts/latex_workflow.py'),str(self.out)],timeout=2,capture_output=True)
        self.assertEqual(r.returncode,0)

    @unittest.skipUnless(os.name=='nt','Windows junction boundary')
    def test_junction_never_copied_into_build(self):
        outside=self.root/'outside';outside.mkdir();(outside/'sentinel.txt').write_text('outside project',encoding='utf8')
        link=self.out/'editable/linked'
        r=subprocess.run(['cmd','/c','mklink','/J',str(link),str(outside)],capture_output=True)
        self.assertEqual(r.returncode,0,r.stderr)
        try:
            with patch.object(w.shutil,'which',return_value=None):
                with self.assertRaises(ValueError):w.build(self.args(backend='tectonic',engine='pdflatex',timeout=1,bundle=None,allow_network=False))
            self.assertFalse(list((self.out/'builds').rglob('sentinel.txt')))
        finally:link.rmdir()  # Remove only the junction entry; the target is a test temp directory.


if __name__=='__main__':unittest.main()
