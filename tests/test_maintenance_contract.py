"""Prove lints detect real violations and verify records reflect actual execution."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import maintenance


class MaintenanceContractTests(unittest.TestCase):
    def test_rejects_raw_json_decoders_under_direct_and_module_aliases(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'tools').mkdir()
            (root/maintenance.CONTRACT).write_text(json.dumps({
                'schema':'figma-flow-maintenance-v1',
                'graphDecoding':{'tools/read.py':['load_graph']},
            }))
            code = root/'tools/read.py'
            for imported, call in [('import json as wire','wire.loads(raw)'),
                                   ('from json import loads as unmarshal','unmarshal(raw)')]:
                code.write_text(f'{imported}\ndef load_graph(raw):\n    return {call}\n')
                findings = maintenance.graph_decode_findings(root)
                self.assertEqual(len(findings),1)
                self.assertEqual(findings[0]['line'],3)
                self.assertIn('Use graph_document',findings[0]['message'])
            code.write_text('from graph_document import decode_json\ndef load_graph(raw):\n    return decode_json(raw)\n')
            self.assertEqual(maintenance.graph_decode_findings(root),[])

    def test_record_retains_failed_step_and_refuses_output_reuse(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'repo'
            root.mkdir()
            (root/'tools').mkdir()
            (root/maintenance.CONTRACT).write_text(json.dumps({
                'schema':'figma-flow-maintenance-v1',
                'profiles':{'cli':[{'id':'probe','argv':['python3','-B','probe.py']}]},
            }))
            (root/'probe.py').write_text('print("observable result")\nraise SystemExit(2)\n')
            out=Path(temp)/'out'
            with patch.object(maintenance,'ROOT',root):
                self.assertEqual(maintenance.verify('cli',out),1)
                with self.assertRaises(FileExistsError):
                    maintenance.verify('cli',out)
            record=json.loads((out/'evidence.json').read_bytes())
            self.assertEqual(record['status'],'incomplete')
            self.assertEqual(record['steps'][0]['status'],'failed')
            self.assertEqual({p.name for p in out.iterdir()}, {'evidence.json'})
            self.assertEqual(record['steps'][0]['output']['sha256'], hashlib.sha256(b'observable result\n').hexdigest())

    def test_ci_and_maintainer_handoff_use_the_declared_evidence_profiles(self):
        from tools import delivery_config
        root = maintenance.ROOT
        output = delivery_config.templates(root)
        self.assertIn('tools/maintenance.py check', output[Path('.github/workflows/test.yml')])
        self.assertIn('tools/maintenance.py verify --profile release', output[Path('.github/workflows/test.yml')])
        self.assertIn('graph-properties', {s['id'] for s in maintenance.policy(root)['profiles']['release']})
        for page in ('CONTRIBUTING.md', 'skills/figma-flow/SKILL.md', '.github/pull_request_template.md'):
            self.assertIn('maintenance-verification.md', (root/page).read_text(), page)


    def test_audit_is_read_only_and_reports_rule_and_comment_locations(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'tools').mkdir()
            (root/maintenance.CONTRACT).write_text(json.dumps({
                'schema':'figma-flow-maintenance-v1','graphDecoding':{},
            }))
            (root/'AGENTS.md').write_text('# Project\n\n## Cleanup\n')
            (root/'tools/probe.py').write_text('# TODO: confirm ownership\nimport json\njson.loads("{}")\n')
            git_env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
            subprocess.run(['git','init','-q',root],check=True,env=git_env)
            subprocess.run(['git','-C',root,'add','AGENTS.md','tools'],check=True,env=git_env)
            before = maintenance.fingerprint(root)
            result=maintenance.audit(root)
            self.assertEqual(maintenance.fingerprint(root),before)
            self.assertIn({'path':'AGENTS.md','line':3,'heading':'Cleanup'},result['rules'])
            self.assertIn({'path':'tools/probe.py','line':1,'hint':'review-possible-workaround'},result['pythonComments'])
            self.assertIn({'path':'tools/probe.py','line':3,'graphFunctions':[]},result['rawDecoderCandidates'])

    def test_check_reuses_parsed_asts_across_ssot_scan_and_graph_decoding(self):
        import ast
        from tools import ssot_scan
        scoped_paths = frozenset(maintenance.policy(maintenance.ROOT)['graphDecoding'])
        parsed = {}
        self.assertEqual(ssot_scan.check(maintenance.ROOT, parsed=parsed, parsed_paths=scoped_paths), [])
        self.assertEqual(set(parsed), scoped_paths)
        expected = maintenance.graph_decode_findings(maintenance.ROOT, parsed=parsed)
        parsed_subset = {name: tree for name, tree in parsed.items() if name != 'skills/figma-flow/scripts/graph.py'}
        orig_parse = ast.parse
        reparsed = []
        def tracking_parse(source, filename='<unknown>', *args, **kwargs):
            reparsed.append(filename)
            return orig_parse(source, filename=filename, *args, **kwargs)
        with patch('ast.parse', side_effect=tracking_parse):
            actual = maintenance.graph_decode_findings(maintenance.ROOT, parsed=parsed_subset)
        self.assertEqual(actual, expected)
        self.assertEqual(reparsed, ['skills/figma-flow/scripts/graph.py'])
        reparsed.clear()
        with patch('ast.parse', side_effect=tracking_parse):
            self.assertEqual(maintenance.graph_decode_findings(maintenance.ROOT, parsed=parsed), expected)
        self.assertEqual(reparsed, [])

    def test_graph_decode_findings_checks_conditional_and_local_imports_only_in_scope(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'tools').mkdir()
            (root / maintenance.CONTRACT).write_text(json.dumps({
                'schema': 'figma-flow-maintenance-v1',
                'graphDecoding': {'tools/read.py': ['load_graph']},
            }))
            code = root / 'tools/read.py'
            code.write_text('if True:\n    import json as wire\ndef load_graph(raw):\n    return wire.loads(raw)\n')
            self.assertEqual([f['line'] for f in maintenance.graph_decode_findings(root)], [4])
            code.write_text('def load_graph(raw):\n    from json import loads as unmarshal\n    return unmarshal(raw)\n')
            self.assertEqual([f['line'] for f in maintenance.graph_decode_findings(root)], [3])
            code.write_text('def other():\n    import json as wire\n    return wire\ndef load_graph(wire):\n    return wire.loads("{}")\n')
            self.assertEqual(maintenance.graph_decode_findings(root), [])


class MaintenanceCommandTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.temp/'repo'
        (self.root/'tools').mkdir(parents=True)
        self.out = self.temp/'out'
        self.enterContext(patch.object(maintenance, 'ROOT', self.root))
        self.enterContext(patch.dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1'))

    def contract(self, steps=(), profile='cli', **values):
        (self.root/maintenance.CONTRACT).write_text(json.dumps({
            'schema':'figma-flow-maintenance-v1', 'graphDecoding':{}, 'profiles':{profile:list(steps)}, **values}))

    def python(self, code, **values):
        return {'id':'probe', 'argv':['python3','-B','-c',code], **values}

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, 'argv', ['maintenance.py', *map(str, argv)]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = maintenance.main()
            except SystemExit as stopped:
                code = stopped.code
        return code, out.getvalue(), err.getvalue()

    def verify(self, profile='cli', *extra):
        code, _, err = self.run_main('verify', '--profile', profile, '--out', self.out, *extra)
        return code, json.loads((self.out/'evidence.json').read_bytes()) if (self.out/'evidence.json').is_file() else err

    def test_verify_passes_and_records_skipped_counts(self):
        self.contract([self.python("print('OK (skipped=3)')")])
        code, record = self.verify()
        self.assertEqual((0, 'passed', 3), (code, record['status'], record['steps'][0]['skipped']))

    def test_steps_that_cannot_finish_are_never_a_pass(self):
        for step, status, reason in (({'id':'probe', 'argv':['no-such-command-here']}, 'unavailable', 'executable-missing'),
                                     (self.python('import time; time.sleep(30)', timeoutSeconds=0.05), 'unavailable', 'timeout')):
            with self.subTest(reason=reason):
                self.contract([step])
                self.out = self.temp/reason
                code, record = self.verify()
                self.assertEqual((1, 'incomplete', status, reason),
                                 (code, record['status'], record['steps'][0]['status'], record['steps'][0]['reason']))

    def test_a_step_that_edits_the_source_invalidates_the_run(self):
        self.contract([self.python("open('new.txt', 'w').write('x')")])
        code, record = self.verify()
        self.assertEqual((1, 'source-changed', 'passed'), (code, record['status'], record['steps'][0]['status']))

    def test_ui_evidence_needs_a_base_and_a_real_screenshot(self):
        shot = "import os; open(os.environ['FIGMA_FLOW_PANEL_WORKSPACE_SCREENSHOT'], 'wb').write(b'png')"
        self.contract([{**self.python(shot + "; open('seen', 'w')"), 'id':'panel-before'}, {**self.python('pass'), 'id':'panel-after'}], 'ui')
        code, message = self.verify('ui')
        self.assertEqual((1, 'maintenance: UI evidence needs --base PATH for before/after verification\n'), (code, message))
        base = self.temp/'base'
        base.mkdir()
        code, record = self.verify('ui', '--base', base)
        self.assertTrue((base/'seen').exists(), 'the before step runs in the base checkout')
        self.assertEqual((1, 'source-changed'), (code, record['status']))
        self.assertEqual({'sha256':hashlib.sha256(b'png').hexdigest(), 'bytes':3}, record['steps'][0]['screenshot'])
        self.assertEqual(('unavailable', 'screenshot-missing'), (record['steps'][1]['status'], record['steps'][1]['reason']))

    def test_refused_runs_leave_no_output_folder(self):
        for values, step, message in (({}, {'id':'../escape', 'argv':['true']}, "Invalid verification step ID: '../escape'"),
                                      ({'artifactRetention':{'receiptBytes':10}}, self.python('pass'), 'exceeds the declared byte limit'),
                                      ({'schema':'v0'}, self.python('pass'), None)):
            with self.subTest(message=message):
                self.contract([step], **values)
                if message is None:
                    with self.assertRaisesRegex(ValueError, 'Unknown maintenance contract'):
                        self.verify()
                    continue
                code, err = self.verify()
                self.assertEqual(1, code)
                self.assertIn(message, err)
                self.assertFalse(self.out.exists())

    @unittest.skipUnless(os.name == 'posix', 'uses signals')
    def test_cancelling_stops_the_step_and_removes_the_output(self):
        previous = signal.signal(signal.SIGINT, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGINT, previous)
        pid = self.temp/'pid'
        self.contract([self.python(f"import os, signal, time; open({str(pid)!r}, 'w').write(str(os.getpid())); os.kill(os.getppid(), signal.SIGINT); time.sleep(30)")])
        with self.assertRaises(KeyboardInterrupt):
            self.verify()
        self.assertFalse(self.out.exists())
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid.read_text()), 0)

    def test_audit_skips_vendored_files_and_lists_unreadable_ones(self):
        self.contract()
        (self.root/'vendor').mkdir()
        for name, text in (('vendor/other.py', '# TODO: theirs\n'), ('tools/bad.py', 'def x x\n'), ('tools/gone.py', '# gone\n'),
                           ('tools/good.py', '#!/usr/bin/env python3\n# plain note\n')):
            (self.root/name).write_text(text)
        subprocess.run(['git','init','-q',self.root],check=True)
        subprocess.run(['git','-C',self.root,'add','.'],check=True)
        (self.root/'tools/gone.py').unlink()
        code, printed, _ = self.run_main('audit')
        report = json.loads(printed)
        self.assertEqual(0, code)
        self.assertEqual([{'path':'tools/bad.py','reason':'SyntaxError'}], report['unclassified'])
        self.assertEqual([{'path':'tools/good.py','line':1,'hint':'external-constraint'}, {'path':'tools/good.py','line':2,'hint':'review'}], report['pythonComments'])

    def test_check_prints_each_finding_with_its_line(self):
        from tools import ssot_scan
        self.enterContext(patch.dict(sys.modules, ssot_scan=ssot_scan))
        self.contract(graphDecoding={'tools/read.py':['load_graph','renamed']})
        (self.root/'tools/read.py').write_text('from json import dumps, loads\ndef load_graph(raw):\n    return loads(raw)\n')
        with patch.object(ssot_scan, 'check', return_value=[{'path':'a.py','line':7,'message':'Second value'}]):
            code, _, err = self.run_main('check')
        self.assertEqual(1, code)
        lines = err.splitlines()
        self.assertTrue(lines[0].startswith('tools/read.py:3: Raw JSON decoding'), err)
        self.assertEqual(['tools/read.py:1: Register the replacement for graph boundary renamed.', 'a.py:7: Second value'], lines[1:])
        self.contract()
        with patch.object(ssot_scan, 'check', return_value=[]):
            self.assertEqual((0, '', ''), self.run_main('check'))


if __name__ == '__main__':
    unittest.main()
