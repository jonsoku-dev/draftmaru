import copy
import errno
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import apply_figma_change
from apply_figma_change import run
from design_system import compile_design, render
from test_sync_figma_tokens import fixture_export


class ChangeWorkflowTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = self.root/'cards'
        shutil.copytree(ROOT/'examples/review-cards', self.app)
        model = compile_design(json.loads((self.app/'design.json').read_text()))
        self.resolved = self.root/'resolved.json'
        self.resolved.write_text(json.dumps(model))
        before = fixture_export(model,hashlib.sha256(self.resolved.read_bytes()).hexdigest())
        after = copy.deepcopy(before)
        var = next(v for v in after['variables'] if v['semantic_id']=='palette.blue')
        var['valuesByMode']['default']={'r':0,'g':1,'b':0,'a':1}
        self.before, self.after = self.root/'before.json', self.root/'after.json'
        self.before.write_text(json.dumps(before)); self.after.write_text(json.dumps(after))

    def changes(self, folder, apply=False):
        return run(self.app,self.resolved,self.before,self.after,'main:page',self.root/folder, apply)

    def test_plan_apply_and_chain(self):
        design = self.app/'design.json'
        before = design.read_bytes()
        planned = self.changes('plan')
        self.assertEqual(planned['status'],'planned')
        self.assertEqual(design.read_bytes(),before)
        self.assertEqual(set(planned['planned_files']),{'design.json','app/tokens.css'})
        self.assertEqual(self.changes('apply',True)['status'],'applied')
        self.assertIn('--palette-blue: #00ff00;', (self.app/'app/tokens.css').read_text())
        verified = run(self.app,self.resolved,self.after,self.after,'main:page',self.root/'recheck',prior_sync=self.root/'apply')
        self.assertEqual(verified['planned_files'],[])

    def test_values_of_a_single_token_mode_apply_and_chain(self):
        design = self.app/'design.json'
        data = json.loads(design.read_text())
        data['token_modes'] = ['Dark']
        data['tokens']['palette']['blue']['$valuesByMode'] = {'Dark':'#0000ff'}
        data['tokens']['color']['text']['$valuesByMode'] = {'Dark':'{palette.blue}'}
        # It refers to a changed token, but shows its own value in the mode.
        data['tokens']['color']['brand']['$valuesByMode'] = {'Dark':'#123456'}
        design.write_text(json.dumps(data))
        model = compile_design(data)
        (self.app/'app/tokens.css').write_text(render(model,True)[1])
        self.resolved.write_text(json.dumps(model))
        def export(blue):
            result = fixture_export(model,hashlib.sha256(self.resolved.read_bytes()).hexdigest())
            result['collections'][0]['token_mode'] = 'Dark'
            values = {'palette.blue':blue, 'color.brand':{'r':0x12/255,'g':0x34/255,'b':0x56/255,'a':1},
                      'color.text':{'type':'VARIABLE_ALIAS','id':'main:variable:palette.blue'}}
            for variable in result['variables']:
                if variable['semantic_id'] in values:
                    variable['valuesByMode']['default'] = values[variable['semantic_id']]
            return json.dumps(result)
        self.before.write_text(export({'r':0,'g':0,'b':1,'a':1})); self.after.write_text(export({'r':0,'g':1,'b':0,'a':1}))
        self.assertEqual(self.changes('apply',True)['status'],'applied')
        self.assertEqual(json.loads((self.root/'apply/token-plan/impact.json').read_text())['affected_tokens'],['color.text','palette.blue'])
        blue = json.loads(design.read_text())['tokens']['palette']['blue']
        self.assertEqual((blue['$value'],blue['$valuesByMode']),('#425cc7',{'Dark':'#00ff00'}))
        third = self.root/'third.json'; third.write_text(export({'r':1,'g':0,'b':0,'a':1}))
        run(self.app,self.resolved,self.after,third,'main:page',self.root/'next',True,prior_sync=self.root/'apply')
        self.assertIn('--palette-blue: #ff0000;',(self.app/'app/tokens.css').read_text())

    def test_stale_generated_css_preserves_both_inputs(self):
        design = self.app/'design.json'; before=design.read_bytes()
        css = self.app/'app/tokens.css'; css.write_text(css.read_text()+'/* keep my work */')
        with self.assertRaises(ValueError):
            self.changes('drift',True)
        self.assertEqual(design.read_bytes(),before)
        self.assertTrue(css.read_text().endswith('/* keep my work */'))

    def test_inputs_and_report_folder_are_checked_before_anything_is_written(self):
        design = self.app/'design.json'; before = design.read_bytes()
        for folder in (self.app, self.app/'report'):
            with self.subTest(folder=folder), self.assertRaisesRegex(ValueError, 'outside the project'):
                run(self.app,self.resolved,self.before,self.after,'main:page',folder,True)
        self.assertFalse((self.app/'report').exists())
        link = self.root/'linked.json'; link.symlink_to(self.before)
        with self.assertRaisesRegex(ValueError, 'regular JSON files of at most 2 MB'):
            run(self.app,self.resolved,link,self.after,'main:page',self.root/'linked')
        self.assertFalse((self.root/'linked').exists())
        with self.assertRaisesRegex(ValueError, 'regular JSON files of at most 2 MB'):
            apply_figma_change._file_sha(link)
        self.assertEqual(design.read_bytes(), before)

    def test_prior_run_must_be_applied_to_the_same_page_and_unchanged(self):
        self.changes('plan')
        self.changes('apply', True)
        def recheck(prior, page='main:page'):
            return run(self.app,self.resolved,self.after,self.after,page,self.root/'recheck',prior_sync=self.root/prior)
        for prior, page in (('plan','main:page'), ('apply','other:page')):
            with self.subTest(prior=prior, page=page), self.assertRaisesRegex(ValueError, 'applied and belong to the selected page'):
                recheck(prior, page)
        impact = self.root/'apply/token-plan/impact.json'
        impact.write_text(impact.read_text()+' ')
        with self.assertRaisesRegex(ValueError, 'report digest differs'):
            recheck('apply')
        self.assertFalse((self.root/'recheck').exists())

    def test_a_plan_that_does_not_agree_with_itself_changes_no_project_file(self):
        design = self.app/'design.json'; before = design.read_bytes()
        analyze, sync_tokens = apply_figma_change.code.analyze, apply_figma_change.sync.sync_tokens
        def other_tokens(*args):
            return {**analyze(*args), 'changed_tokens': []}
        def other_path(*args, **options):
            impact = sync_tokens(*args, **options)
            return {**impact, 'changed_roots': []}
        def edited_meanwhile(*args):
            self.after.write_text(self.after.read_text()+' ')
            return analyze(*args)
        for name, target, attribute, replacement, message in (
                ('scope', apply_figma_change.code, 'analyze', other_tokens, 'Disagreement between graph and compiled token changes'),
                ('roots', apply_figma_change.sync, 'sync_tokens', other_path, 'Unexpected graph path origin'),
                ('inputs', apply_figma_change.code, 'analyze', edited_meanwhile, 'Inputs changed during planning')):
            with self.subTest(name), patch.object(target, attribute, replacement), self.assertRaisesRegex(ValueError, message):
                self.changes(name, True)
            receipt = json.loads((self.root/name/'result.json').read_text())
            self.assertEqual((receipt['status'], receipt['applied']), ('failed', False))
            self.assertIn(message, receipt['error'])
            self.assertEqual(design.read_bytes(), before)

    def test_a_full_disk_never_leaves_an_applied_change_without_its_receipt(self):
        design = self.app/'design.json'; before = design.read_bytes(); write = Path.write_text
        def full(path, data, **options):
            if 'result.json' in path.name:
                path.touch()
                raise OSError(errno.ENOSPC, 'No space left on device')
            return write(path, data, **options)
        with patch.object(Path, 'write_text', full), self.assertRaisesRegex(OSError, 'No space left'):
            self.changes('full', True)
        self.assertEqual(design.read_bytes(), before)
        def rollback_failed(*_):
            patcher.start()
            raise RuntimeError('rollback skipped or failed')
        patcher = patch.object(Path, 'write_text', full)
        with patch.object(apply_figma_change.code, 'apply_changes', rollback_failed), self.assertRaisesRegex(RuntimeError, 'rollback skipped'):
            try: self.changes('rollback', True)
            finally: patcher.stop()
        self.assertEqual(self.changes('retry', True)['status'], 'applied')
        self.assertEqual(sorted(path.name for path in (self.root/'retry').iterdir()), ['code-scope.json', 'impact.html', 'result.json', 'token-plan'])

    def test_command_plans_then_reports_a_refusal_on_one_line(self):
        command = [sys.executable, '-B', str(ROOT/'tools/apply_figma_change.py'), '--project', self.app, '--resolved', self.resolved,
                   '--before', self.before, '--after', self.after, '--page-id', 'main:page', '--out', self.root/'cli']
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['status'], 'planned')
        self.assertEqual(json.loads(result.stdout), json.loads((self.root/'cli/result.json').read_text()))
        again = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual((again.returncode, again.stdout), (1, ''))
        self.assertRegex(again.stderr, r'\Aapply-figma-change: .*File exists.*\n\Z')
