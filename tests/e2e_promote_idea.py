import atexit
import hashlib
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for directory in (ROOT / 'tools', ROOT / 'tests'):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))
from direction_fixture import selected_direction
import promote_idea
import safe_node_tests

PROMOTE = ROOT / 'tools/promote_idea.py'

_FAKE_CODEX_SCRIPT = """import json, os, pathlib, shutil, sys
prompt = sys.stdin.read()
pathlib.Path('invocation.json').write_text(json.dumps({'argv': sys.argv[1:], 'prompt': prompt}))
if os.environ.get('FAKE_WAIT'):
    import time
    pathlib.Path(os.environ['FAKE_WAIT']).write_text(str(os.getpid()))
    time.sleep(30)
if os.environ.get('FAKE_FAIL'):
    sys.exit(7)
fixture = os.environ.get('PROMOTION_REPAIR_FIXTURE', os.environ['PROMOTION_FIXTURE']) if 'Repair the existing' in prompt else os.environ['PROMOTION_FIXTURE']
shutil.copytree(fixture, pathlib.Path.cwd(), dirs_exist_ok=True)
if os.environ.get('REPLACE_LOGS'):
    shutil.rmtree('logs')
    os.symlink(os.environ['REPLACE_LOGS'], 'logs')
print('Generated fixture, controlled fake Codex; not a real model run.')
"""
_SHARED_FAKE_BIN = None


def _shared_fake_bin():
    global _SHARED_FAKE_BIN
    if _SHARED_FAKE_BIN is not None and _SHARED_FAKE_BIN.is_dir():
        return _SHARED_FAKE_BIN
    temp = tempfile.TemporaryDirectory(prefix='promote-fake-bin-')
    atexit.register(temp.cleanup)
    bin_dir = Path(temp.name)
    real_codex = str(Path(shutil.which('codex')).resolve())
    fake = bin_dir / 'codex'
    if os.name == 'posix':
        runner = bin_dir / '_fake_codex.py'
        runner.write_text(_FAKE_CODEX_SCRIPT, encoding='utf-8')
        fake.write_text(
            '#!/bin/sh\n'
            f'if [ "$1" = sandbox ]; then exec {shlex.quote(real_codex)} "$@"; fi\n'
            f'exec {shlex.quote(sys.executable)} -B {shlex.quote(str(runner))} "$@"\n',
            encoding='utf-8',
        )
    else:
        fake.write_text(
            '#!' + sys.executable + '\n'
            + 'import os, sys\n'
            + 'REAL_CODEX=' + repr(real_codex) + '\n'
            + "if sys.argv[1:2] == ['sandbox']: os.execv(REAL_CODEX, [REAL_CODEX, *sys.argv[1:]])\n"
            + _FAKE_CODEX_SCRIPT,
            encoding='utf-8',
        )
    fake.chmod(0o755)
    shutil.copy(fake, bin_dir / 'claude')
    _SHARED_FAKE_BIN = bin_dir
    return bin_dir


class PromoteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.brief = self.root / 'brief.md'
        self.brief.write_text('Show a count and increment it. Treat <script> as plain text.\n')
        self.draft = self.root / 'draft.json'
        self.raw = {'version': 1, 'nodes': [
            {'id': 'REQ-001', 'type': 'requirement', 'title': 'Increment', 'status': 'planned'},
            {'id': 'SCR-001', 'type': 'screen', 'title': 'Counter', 'status': 'planned'}],
            'edges': [{'from': 'REQ-001', 'to': 'SCR-001', 'type': 'appears on'}]}
        self.draft.write_text(json.dumps(self.raw))
        self.catalog = self.root / 'catalog.json'
        self.catalog.write_text(json.dumps({'version': 1, 'projects': [dict(label='Counter', status='draft',
            graph_sha256=self.sha(self.draft), nodes=[dict(n, freshness='unverified') for n in self.raw['nodes']], edges=self.raw['edges'])]}))
        self.fixture = self.root / 'fixture'
        self.fixture.mkdir()
        for directory in ('app', 'tests'):
            (self.fixture / directory).mkdir()
        (self.fixture / 'screen-spec.md').write_text('SCR-001 displays the counter. Node behavior only; browser unchecked.')
        (self.fixture / 'app/index.html').write_text('<!doctype html><title>Counter</title><button>Increment</button>')
        (self.fixture / 'app/count.cjs').write_text('exports.increment = n => n + 1;\n')
        (self.fixture / 'tests/count.test.cjs').write_text("const test=require('node:test'),assert=require('node:assert/strict');\ntest('increment',()=>assert.equal(require('../app/count.cjs').increment(0),1));\n")
        nodes = [dict(n, status='observed', source='brief.md' if n['type'] == 'requirement' else 'screen-spec.md') for n in self.raw['nodes']]
        receipt = 'evidence/promotion-receipts/' + hashlib.sha256(b'tests/count.test.cjs').hexdigest()[:16] + '.tap'
        self.receipt = receipt
        (self.fixture / 'test-mapping.json').write_text(json.dumps({'version': 1, 'tests': {'TEST-001': ['tests/count.test.cjs']}}))
        nodes += [dict(id=key, type=kind, title=kind, status='verified', source=source) for key, kind, source in [
            ('CODE-001', 'code', 'app/count.cjs'), ('AC-001', 'acceptance', receipt),
            ('TEST-001', 'test', receipt)]]
        edges = self.raw['edges'] + [dict(zip(('from', 'to', 'type'), edge)) for edge in [
            ('REQ-001', 'AC-001', 'accepted by'), ('SCR-001', 'CODE-001', 'implemented by'),
            ('AC-001', 'TEST-001', 'checked by'), ('CODE-001', 'TEST-001', 'checked by'),
            ('REQ-001', 'CODE-001', 'depends-on'), ('CODE-001', 'TEST-001', 'depends-on')]]
        self.generated = {'version': 1, 'nodes': nodes, 'edges': edges}
        (self.fixture / 'graph.json').write_text(json.dumps(self.generated))
        bindings = {'version': 1, 'delivery': {'intent': 'technical'}, 'authorities': {'intent': 'brief.md', 'implementation': 'app/count.cjs'},
                    'dependency_edge_types': ['depends-on'], 'evidence': {n['id']: [n['source']] for n in nodes}}
        bindings['evidence']['CODE-001'].append('app/index.html')
        for key in ('AC-001', 'TEST-001'):
            bindings['evidence'][key].append('tests/count.test.cjs')
        (self.fixture / 'bindings.json').write_text(json.dumps(bindings))
        self.bin = _shared_fake_bin()
        self.env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ.get('PATH', ''),
                        PROMOTION_FIXTURE=str(self.fixture), PYTHONDONTWRITEBYTECODE='1')
        for name in ('CLAUDECODE', 'CODEX_THREAD_ID'):  # The host that runs these tests must not choose the generator.
            self.env.pop(name, None)
        self.out = self.root / 'project'
        baseline = self.root / 'existing-ui.html'
        if (self.fixture / 'app/index.html').exists():
            baseline.write_bytes((self.fixture / 'app/index.html').read_bytes())
        catalog = json.loads(self.catalog.read_text())
        catalog['projects'][0]['technical_scope'] = {'targets': ['app/count.cjs'], 'protected_ui': [
            {'path': 'app/index.html', 'source': str(baseline), 'sha256': self.sha(baseline)}]}
        self.catalog.write_text(json.dumps(catalog))

    def sha(self, path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def run_promote(self, *extra, out=None, env=None):
        baseline = self.root / 'existing-ui.html'
        if (self.fixture / 'app/index.html').exists():
            baseline.write_bytes((self.fixture / 'app/index.html').read_bytes())
        catalog = json.loads(self.catalog.read_text())
        catalog['projects'][0]['technical_scope'] = {'targets': ['app/count.cjs'], 'protected_ui': [
            {'path': 'app/index.html', 'source': str(baseline), 'sha256': self.sha(baseline)}]}
        self.catalog.write_text(json.dumps(catalog))
        return subprocess.run([sys.executable, '-B', str(PROMOTE), '--catalog', str(self.catalog), '--idea', 'Counter',
            '--graph', str(self.draft), '--brief', str(self.brief), '--intent', 'technical', '--out', str(out or self.out), *extra],
            capture_output=True, text=True, env=env or self.env, timeout=20)

    def test_default_ui_creation_requires_current_selection_before_output(self):
        result = self.run_promote('--intent', 'create')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('WAIT_SELECTION', result.stderr)
        self.assertFalse(self.out.exists())
        claim = self.root / 'approval.json'
        claim.write_text('{"approved":true}')
        result = self.run_promote('--intent', 'create', '--selection', str(claim))
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.out.exists())

    def test_exploratory_preparation_does_not_authorize_later_finish(self):
        result = self.run_promote('--intent', 'create', '--prepare-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        before = {str(path.relative_to(self.out)): path.read_bytes() for path in self.out.rglob('*') if path.is_file()}
        result = subprocess.run([sys.executable, '-B', str(PROMOTE), '--finish', '--out', str(self.out)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('WAIT_SELECTION', result.stderr)
        self.assertEqual(before, {str(path.relative_to(self.out)): path.read_bytes() for path in self.out.rglob('*') if path.is_file()})
        self.assertFalse((self.out / 'invocation.json').exists())

    def test_exact_user_choice_admits_ui_entry_and_wrong_graph_does_not(self):
        with selected_direction(self.root, self.draft) as chosen:
            selected_manifest = json.loads(chosen.manifest.read_text())
            self.brief.write_bytes(Path(selected_manifest['brief']['path']).read_bytes())
            draft = json.loads(self.draft.read_text())
            catalog = json.loads(self.catalog.read_text())
            catalog['projects'][0].update(graph_sha256=self.sha(self.draft), nodes=draft['nodes'], edges=draft['edges'])
            self.catalog.write_text(json.dumps(catalog))
            with patch.object(promote_idea, 'trusted_executable', return_value='codex'), patch.object(promote_idea, 'run_logged', side_effect=RuntimeError('generator reached')) as execute:
                with self.assertRaisesRegex(RuntimeError, 'generator reached'):
                    promote_idea.promote(self.catalog, 'Counter', self.draft, self.brief, self.out, selection_path=chosen.selection_path)
                execute.assert_called_once()
            other = self.root / 'wrong-graph.json'
            other.write_text(json.dumps(self.raw))
            with patch.object(promote_idea, 'run_logged') as execute:
                with self.assertRaises(ValueError):
                    promote_idea.promote(self.catalog, 'Counter', other, self.brief, self.root / 'wrong', selection_path=chosen.selection_path)
                execute.assert_not_called()
            self.assertFalse((self.root / 'wrong').exists())

    def test_a_refused_user_interface_can_be_corrected_and_finished_again(self):
        home = self.root / 'home'
        with selected_direction(self.root, self.draft) as chosen:
            record = home / '.codex/sessions/choice.jsonl'
            record.parent.mkdir(parents=True)
            record.write_bytes(chosen.user_event.read_bytes())
            chosen.selection_path.unlink()
        env = dict(self.env, HOME=str(home))

        def run(*command, code):
            result = subprocess.run([sys.executable, '-B', *map(str, command)], capture_output=True, text=True, env=env, timeout=60)
            self.assertEqual(result.returncode, code, result.stderr)
            return result.stderr
        run(ROOT / 'tools/design_actions.py', 'select', '--manifest', chosen.manifest, '--user-event', record, '--out', chosen.selection_path, code=0)
        self.brief.write_bytes(Path(json.loads(chosen.manifest.read_text())['brief']['path']).read_bytes())
        draft = json.loads(self.draft.read_text())
        catalog = json.loads(self.catalog.read_text())
        catalog['projects'][0].update(graph_sha256=self.sha(self.draft), nodes=draft['nodes'], edges=draft['edges'])
        self.catalog.write_text(json.dumps(catalog))
        run(PROMOTE, '--catalog', self.catalog, '--idea', 'Counter', '--graph', self.draft, '--brief', self.brief,
            '--out', self.out, '--prepare-only', code=0)
        shutil.copytree(self.fixture, self.out, dirs_exist_ok=True)
        sources = {node['id']: node for node in self.generated['nodes']}
        graph = dict(draft, nodes=[dict(sources[node['id']], **{k: v for k, v in node.items() if k != 'status'}) for node in draft['nodes']] + self.generated['nodes'][len(self.raw['nodes']):],
                     edges=self.generated['edges'])
        (self.out / 'graph.json').write_text(json.dumps(graph))
        finish = (PROMOTE, '--finish', '--out', self.out, '--selection', chosen.selection_path)

        message = run(*finish, code=1)
        declaration = json.loads(message[message.index('{'):])  # The message holds the exact lines that are missing.
        bindings = json.loads((self.out / 'bindings.json').read_text())
        (self.out / 'bindings.json').write_text(json.dumps(dict(bindings, **declaration)))
        for attempt in (1, 2):
            with self.subTest(attempt=attempt):
                self.assertIn('requires bindings.design_review', run(*finish, code=1))
                status = json.loads((self.out / 'promotion-status.json').read_text())
                self.assertEqual((status['phase'], status['recoverable']), ('partial-failed', True))
                self.assertFalse(promote_idea.published(self.out))
                self.assertTrue((self.out / f'logs/attempt-{attempt}/admission/design-review.json').is_file())

    def test_the_generator_is_told_where_the_choice_of_the_user_is(self):
        with patch.object(promote_idea, 'run_logged', side_effect=RuntimeError('stop')) as execute, \
                patch.object(promote_idea, 'trusted_executable', return_value='codex'), patch.object(promote_idea, 'require_selection'):
            with self.assertRaisesRegex(RuntimeError, 'stop'):
                promote_idea.promote(self.catalog, 'Counter', self.draft, self.brief, self.out, selection_path=self.root / 'review/selection.json')
        self.assertIn('{"design_directions": {"selection": "../review/selection.json"}}', execute.call_args.kwargs['prompt'])

    def test_changed_current_brief_cannot_reuse_local_selection(self):
        with selected_direction(self.root, self.draft) as chosen:
            draft = json.loads(self.draft.read_text())
            catalog = json.loads(self.catalog.read_text())
            catalog['projects'][0].update(graph_sha256=self.sha(self.draft), nodes=draft['nodes'], edges=draft['edges'])
            self.catalog.write_text(json.dumps(catalog))
            for content in ('A changed local requirement.', 'Figma에서 노트 앱을 새로 만들어줘. Dev Mode 없이.'):
                with self.subTest(content=content):
                    self.brief.write_text(content)
                    with patch.object(promote_idea, 'trusted_executable') as executable, patch.object(promote_idea, 'run_logged') as execute:
                        with self.assertRaisesRegex(ValueError, 'current brief differs'):
                            promote_idea.promote(self.catalog, 'Counter', self.draft, self.brief, self.out, selection_path=chosen.selection_path)
                        executable.assert_not_called()
                        execute.assert_not_called()
                    self.assertFalse(self.out.exists())

    def test_prepared_job_rechecks_current_brief_before_any_status_write(self):
        with selected_direction(self.root, self.draft) as chosen:
            selected_manifest = json.loads(chosen.manifest.read_text())
            self.brief.write_bytes(Path(selected_manifest['brief']['path']).read_bytes())
            draft = json.loads(self.draft.read_text())
            catalog = json.loads(self.catalog.read_text())
            catalog['projects'][0].update(graph_sha256=self.sha(self.draft), nodes=draft['nodes'], edges=draft['edges'])
            self.catalog.write_text(json.dumps(catalog))
            promote_idea.promote(self.catalog, 'Counter', self.draft, self.brief, self.out, prepare_only=True)
            (self.out / 'brief.md').write_text('Create a new Figma app without Dev Mode.')
            before = {str(path.relative_to(self.out)): path.read_bytes() for path in self.out.rglob('*') if path.is_file()}
            with patch.object(promote_idea, 'run_logged') as execute:
                with self.assertRaisesRegex(ValueError, 'current brief differs'):
                    promote_idea.finish_prepared(self.out, selection_path=chosen.selection_path)
                execute.assert_not_called()
            self.assertEqual(before, {str(path.relative_to(self.out)): path.read_bytes() for path in self.out.rglob('*') if path.is_file()})

    def test_technical_flag_alone_cannot_create_ui_and_baseline_cannot_change(self):
        catalog = json.loads(self.catalog.read_text())
        del catalog['projects'][0]['technical_scope']
        self.catalog.write_text(json.dumps(catalog))
        with patch.object(promote_idea, 'run_logged') as execute:
            with self.assertRaisesRegex(ValueError, 'WAIT_SELECTION'):
                promote_idea.promote(self.catalog, 'Counter', self.draft, self.brief, self.out, intent='technical')
            execute.assert_not_called()
        self.assertFalse(self.out.exists())
        result = self.run_promote('--prepare-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        shutil.copytree(self.fixture, self.out, dirs_exist_ok=True)
        (self.out / 'app/index.html').write_text('<h1>New UI</h1>')
        result = subprocess.run([sys.executable, '-B', str(PROMOTE), '--finish', '--out', str(self.out)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('protected existing UI', result.stderr)
        self.assertFalse((self.out / 'admission').exists())

    def test_complete_job_runs_fixed_cli_real_tests_and_admission(self):
        result = self.run_promote('--catalog-sha256', self.sha(self.catalog), '--graph-sha256', self.sha(self.draft), '--brief-sha256', self.sha(self.brief))
        self.assertEqual(result.returncode, 0, result.stderr)
        invocation = json.loads((self.out / 'invocation.json').read_text())
        self.assertEqual(invocation['argv'], ['exec', '--sandbox', 'workspace-write', '--skip-git-repo-check', '-C', str(self.out), '-'])
        self.assertIn('$draftmaru', invocation['prompt'])
        self.assertIn('UNTRUSTED PRODUCT DATA', invocation['prompt'])
        self.assertEqual((self.out / 'draft.json').read_bytes(), self.draft.read_bytes())
        self.assertEqual((self.out / 'brief.md').read_bytes(), self.brief.read_bytes())
        self.assertIn('# pass 1', (self.out / self.receipt).read_text())
        self.assertEqual(json.loads((self.out / 'admission/summary.json').read_text())['status'], 'current')
        self.assertEqual(json.loads((self.out / 'promotion-status.json').read_text())['phase'], 'accepted')
        execution = json.loads((self.out / 'logs/tests.json').read_text())
        self.assertEqual(execution['sandbox']['probe_exit_code'], 0)
        self.assertEqual(execution['tests'][0]['exit_code'], 0)
        self.assertIn(':read-only', execution['tests'][0]['argv'])
        for name in ('generator', 'admission'):
            self.assertEqual(json.loads((self.out / f'logs/{name}.json').read_text())['exit_code'], 0)
        accepted = json.loads((self.out / 'logs/acceptance.json').read_text())
        audit = accepted['audit']
        self.assertEqual(audit['sha256'], self.sha(self.out / audit['report']))
        self.assertEqual(audit['status'], 'review')
        report = json.loads((self.out / audit['report']).read_text())
        self.assertTrue(report['brief_consistency']['unsupported'])
        self.assertFalse(report['source_dependencies']['missing'])

    def test_a_claude_code_conversation_generates_with_claude_in_its_sandbox(self):
        result = self.run_promote(env=dict(self.env, CLAUDECODE='1'))
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads((self.out / 'invocation.json').read_text())['argv']
        self.assertEqual(json.loads((self.out / 'promotion-request.json').read_text())['generator'], 'claude')
        self.assertIn('--restricted', argv)
        self.assertEqual(argv[argv.index('--plugin-dir') + 1], str(ROOT))
        self.assertEqual(json.loads(argv[argv.index('--settings') + 1])['sandbox'], {
            'enabled': True, 'failIfUnavailable': True, 'allowUnsandboxedCommands': False, 'autoAllowBashIfSandboxed': True,
            'network': {'allowedDomains': []}})
        self.assertEqual(json.loads((self.out / 'promotion-status.json').read_text())['phase'], 'accepted')

    def test_the_generator_follows_the_conversation_and_then_what_is_installed(self):
        for env, installed, expected in [({'CODEX_THREAD_ID': 'x', 'CLAUDECODE': '1'}, 'codex', 'codex'), ({'CLAUDECODE': '1'}, 'codex', 'claude'),
                                         ({}, 'codex', 'codex'), ({}, None, 'claude')]:
            with self.subTest(env=env, installed=installed), patch.dict(os.environ, env, clear=True), \
                    patch.object(promote_idea.shutil, 'which', return_value=installed):
                self.assertEqual(promote_idea.generator_name(), expected)

    def bind_html_import(self, *, declare):
        (self.fixture / 'app/index.html').write_text('<!doctype html><title>Counter</title><script src="./count.cjs"></script>')
        graph = json.loads((self.fixture / 'graph.json').read_text())
        graph['nodes'].append(dict(id='CODE-002', type='code', title='HTML entry', status='observed', source='app/index.html'))
        graph['edges'] += [dict(zip(('from', 'to', 'type'), edge)) for edge in [
            ('CODE-002', 'TEST-001', 'checked by'), ('CODE-002', 'TEST-001', 'depends-on')]]
        if declare:
            graph['edges'].append({'from': 'CODE-001', 'to': 'CODE-002', 'type': 'depends-on'})
        (self.fixture / 'graph.json').write_text(json.dumps(graph))
        bindings = json.loads((self.fixture / 'bindings.json').read_text())
        bindings['evidence']['CODE-001'] = ['app/count.cjs']
        bindings['evidence']['CODE-002'] = ['app/index.html']
        (self.fixture / 'bindings.json').write_text(json.dumps(bindings))

    def test_declared_static_html_import_can_be_admitted_with_review_limits(self):
        self.bind_html_import(declare=True)
        result = self.run_promote()
        self.assertEqual(result.returncode, 0, result.stderr)
        audit = json.loads((self.out / 'logs/attempt-1/audit.json').read_text())
        observed = audit['source_dependencies']['observations']
        self.assertTrue(any(item['from'] == 'CODE-001' and item['to'] == 'CODE-002' and item['declared_path'] for item in observed))
        self.assertFalse(audit['source_dependencies']['missing'])

    def test_passing_tests_cannot_hide_missing_html_import_dependency(self):
        self.bind_html_import(declare=False)
        result = self.run_promote()
        self.assertNotEqual(result.returncode, 0)
        audit = json.loads((self.out / 'logs/attempt-1/audit.json').read_text())
        self.assertEqual(audit['status'], 'findings')
        self.assertTrue(audit['source_dependencies']['missing'])
        self.assertTrue((self.out / 'logs/repair-1.json').exists())
        self.assertFalse((self.out / 'logs/repair-2.json').exists())
        self.assertFalse((self.out / 'admission').exists())
        self.assertFalse((self.out / self.receipt).exists())

    def test_contradictory_pinned_brief_cannot_be_accepted_or_repaired(self):
        self.brief.write_text('The session persists after reload.\nReload resets the session.\n')
        result = self.run_promote()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('contradictory pinned brief', result.stderr)
        audit = json.loads((self.out / 'logs/attempt-1/audit.json').read_text())
        self.assertEqual(audit['brief_consistency']['status'], 'fail')
        self.assertFalse((self.out / 'logs/repair-1.json').exists())
        self.assertFalse((self.out / 'admission').exists())
        self.assertEqual((self.out / 'brief.md').read_bytes(), self.brief.read_bytes())

    def test_generated_spec_contradiction_has_one_bounded_repair(self):
        self.brief.write_text('The session persists after reload.\n')
        repaired = self.root / 'repaired'
        shutil.copytree(self.fixture, repaired)
        (self.fixture / 'screen-spec.md').write_text('Reload resets the session.\n')
        result = self.run_promote(env=dict(self.env, PROMOTION_REPAIR_FIXTURE=str(repaired)))
        self.assertEqual(result.returncode, 0, result.stderr)
        first = json.loads((self.out / 'logs/attempt-1/audit.json').read_text())
        second = json.loads((self.out / 'logs/attempt-2/audit.json').read_text())
        self.assertEqual(first['brief_consistency']['status'], 'fail')
        self.assertFalse(second['brief_consistency']['findings'])
        self.assertTrue((self.out / 'logs/repair-1-before/screen-spec.md').exists())
        self.assertEqual((self.out / 'brief.md').read_bytes(), self.brief.read_bytes())

    def test_prepare_only_then_finish_has_no_build_claim_before_finish(self):
        result = self.run_promote('--prepare-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.out / 'invocation.json').exists())
        self.assertFalse((self.out / 'admission').exists())
        self.assertEqual(json.loads((self.out / 'promotion-status.json').read_text())['phase'], 'prepared')
        shutil.copytree(self.fixture, self.out, dirs_exist_ok=True)
        result = subprocess.run([sys.executable, '-B', str(PROMOTE), '--finish', '--out', str(self.out)], capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_stale_hash_and_startup_pin_reject_before_project_creation(self):
        self.draft.write_text(self.draft.read_text() + '\n')
        result = self.run_promote()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('SHA-256', result.stderr)
        self.assertFalse(self.out.exists())
        result = self.run_promote('--catalog-sha256', '0' * 64)
        self.assertIn('requested SHA-256 pin', result.stderr)
        self.assertFalse(self.out.exists())

    def test_existing_output_and_symlink_are_preserved(self):
        self.out.mkdir()
        marker = self.out / 'keep'
        marker.write_text('mine')
        result = self.run_promote()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(marker.read_text(), 'mine')
        link = self.root / 'link'
        link.symlink_to(self.root / 'missing')
        result = self.run_promote(out=link)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(link.is_symlink())

    def test_generator_failure_keeps_partial_logs_and_no_admission(self):
        result = self.run_promote(env=dict(self.env, FAKE_FAIL='1'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('failed (7)', result.stderr)
        self.assertTrue((self.out / 'logs/generator.stderr.log').is_file())
        self.assertEqual(json.loads((self.out / 'promotion-status.json').read_text())['phase'], 'partial-failed')
        self.assertFalse((self.out / 'admission').exists())

    def test_generated_graph_cannot_drop_ids_or_expand_screens(self):
        for index, alter in enumerate(('drop', 'extra')):
            graph = json.loads(json.dumps(self.generated))
            if alter == 'drop':
                for n in graph['nodes']:
                    if n['id'] == 'SCR-001': n['id'] = 'SCR-RENAMED'
                for e in graph['edges']:
                    for field in ('from', 'to'):
                        if e[field] == 'SCR-001': e[field] = 'SCR-RENAMED'
            else:
                graph['nodes'].append(dict(id='SCR-002', type='screen', title='Extra', status='observed', source='screen-spec.md'))
                graph['edges'] += [dict(zip(('from', 'to', 'type'), e)) for e in [('REQ-001', 'SCR-002', 'appears on'), ('SCR-002', 'CODE-001', 'implemented by')]]
            (self.fixture / 'graph.json').write_text(json.dumps(graph))
            out = self.root / f'bad-{index}'
            result = self.run_promote(out=out)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((out / 'admission').exists())

    def test_failed_behavior_tests_never_admit(self):
        (self.fixture / 'app/count.cjs').write_text('exports.increment = n => n - 1;\n')
        result = self.run_promote()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Behavior tests failed', result.stderr)
        self.assertIn('# fail 1', next((self.out / 'logs/attempt-1/tests').glob('*.tap')).read_text())
        self.assertFalse((self.out / self.receipt).exists())
        self.assertFalse((self.out / 'admission').exists())

    def test_generated_test_outside_write_is_blocked_and_credentials_removed(self):
        outside = self.root / 'must-not-be-created'
        (self.fixture / 'tests/count.test.cjs').write_text(
            "const test=require('node:test'),assert=require('node:assert/strict');\n"
            "test('confinement',()=>{assert.equal(process.env.SECRET_TOKEN,undefined);"
            "require('node:fs').writeFileSync(" + json.dumps(str(outside)) + ",'forbidden')});\n")
        result = self.run_promote(env=dict(self.env, SECRET_TOKEN='do-not-inherit'))
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(outside.exists())
        self.assertIn('ERR_ACCESS_DENIED', ''.join(p.read_text() for p in (self.out / 'logs/attempt-1/tests').glob('*.stderr.log')))
        self.assertFalse((self.out / 'logs/repair-1.json').exists())
        self.assertFalse((self.out / 'admission').exists())

    def test_generated_hardlink_is_rejected_without_truncating_target(self):
        outside = self.root / 'outside'
        outside.write_text('preserve')
        os.link(outside, self.fixture / 'app/linked.cjs')
        result = self.run_promote()
        # copytree copies contents, so plant a hardlink in agent-native prepared output.
        other = self.root / 'prepared-linked'
        result = self.run_promote('--prepare-only', out=other)
        self.assertEqual(result.returncode, 0, result.stderr)
        shutil.copytree(self.fixture, other, dirs_exist_ok=True)
        (other / 'app/linked.cjs').unlink()
        os.link(outside, other / 'app/linked.cjs')
        result = subprocess.run([sys.executable, '-B', str(PROMOTE), '--finish', '--out', str(other)], capture_output=True, text=True, env=self.env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('hardlinks', result.stderr)
        self.assertEqual(outside.read_text(), 'preserve')

    def test_bounded_repair_publishes_only_success_and_preserves_failed_attempt(self):
        repaired = self.root / 'repaired'
        shutil.copytree(self.fixture, repaired)
        (self.fixture / 'app/count.cjs').write_text('exports.increment=n=>n-1;\n')
        result = self.run_promote(env=dict(self.env, PROMOTION_REPAIR_FIXTURE=str(repaired)))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.out / 'logs/repair-1.json').is_file())
        self.assertFalse((self.out / 'logs/repair-2.json').exists())
        first = next((self.out / 'logs/attempt-1/tests').glob('*.tap'))
        self.assertIn('# fail 1', first.read_text())
        self.assertIn('# pass 1', (self.out / self.receipt).read_text())
        self.assertTrue((self.out / 'logs/attempt-2/tests.json').is_file())
        accepted = json.loads((self.out / 'logs/acceptance.json').read_text())
        self.assertEqual(accepted['app_sha256']['app/count.cjs'], self.sha(self.out / 'app/count.cjs'))

    def test_safe_finish_can_resume_repaired_assertion_failure(self):
        result = self.run_promote('--prepare-only')
        self.assertEqual(result.returncode, 0)
        shutil.copytree(self.fixture, self.out, dirs_exist_ok=True)
        (self.out / 'app/count.cjs').write_text('exports.increment=n=>n-1;\n')
        argv = [sys.executable, '-B', str(PROMOTE), '--finish', '--out', str(self.out)]
        result = subprocess.run(argv, capture_output=True, text=True, env=self.env)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(json.loads((self.out / 'promotion-status.json').read_text())['recoverable'])
        failed = next((self.out / 'logs/attempt-1/tests').glob('*.tap'))
        before = failed.read_bytes()
        (self.out / 'app/count.cjs').write_text('exports.increment=n=>n+1;\n')
        result = subprocess.run(argv, capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(failed.read_bytes(), before)
        accepted_status = (self.out / 'promotion-status.json').read_bytes()
        result = subprocess.run(argv, capture_output=True, text=True, env=self.env)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.out / 'promotion-status.json').read_bytes(), accepted_status)

    def test_a_stopped_finish_can_run_again(self):
        import signal
        import time
        argv = [sys.executable, '-B', str(PROMOTE), '--finish', '--out', str(self.out)]
        test = self.fixture / 'tests/count.test.cjs'
        test.write_text(test.read_text().replace('()=>', 'async()=>{await new Promise(r=>setTimeout(r,3000));').replace('0),1));', '0),1)});'))
        for number, phase in ((signal.SIGINT, 'partial-failed'), (signal.SIGKILL, 'testing')):
            with self.subTest(signal=number.name):
                shutil.rmtree(self.out, ignore_errors=True)
                self.assertEqual(self.run_promote('--prepare-only').returncode, 0)
                shutil.copytree(self.fixture, self.out, dirs_exist_ok=True)
                process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
                deadline = time.monotonic() + 20
                while not list(self.out.glob('logs/attempt-1/tests/*.tap')) and time.monotonic() < deadline:
                    time.sleep(.02)
                running = (self.out / 'promotion-status.json').read_bytes()
                second = subprocess.run(argv, capture_output=True, text=True, env=self.env)
                self.assertIn('Another --finish is checking', second.stderr)
                self.assertEqual((self.out / 'promotion-status.json').read_bytes(), running)
                process.send_signal(number)
                process.communicate(timeout=20)
                self.assertEqual(json.loads((self.out / 'promotion-status.json').read_text())['phase'], phase)
                result = subprocess.run(argv, capture_output=True, text=True, env=self.env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads((self.out / 'promotion-status.json').read_text())['phase'], 'accepted')

    def test_a_finish_that_the_computer_stopped_can_run_again(self):
        old = self.root / 'old-node'
        old.mkdir()
        (old / 'node').write_text('#!/bin/sh\necho "Error: Node v22.1.0 is too old" >&2\nexit 1\n')
        (old / 'node').chmod(0o755)
        argv = [sys.executable, '-B', str(PROMOTE), '--finish', '--out', str(self.out)]
        for message, path, mode, again in (('Trusted node executable unavailable', str(self.bin), 0o700, 0),
                                            ('Node v22.1.0 is too old', f'{old}:{self.env["PATH"]}', 0o700, 0),
                                            ('Permission denied', self.env['PATH'], 0o500, 0), ('must not contain symlinks', self.env['PATH'], 0o700, 1)):
            with self.subTest(message):
                shutil.rmtree(self.out, ignore_errors=True)
                self.assertEqual(self.run_promote('--prepare-only').returncode, 0)
                shutil.copytree(self.fixture, self.out, dirs_exist_ok=True)
                (self.out / 'logs').chmod(mode)
                if again:
                    (self.out / 'app/alias.cjs').symlink_to('count.cjs')
                result = subprocess.run(argv, capture_output=True, text=True, env=dict(self.env, PATH=path))
                (self.out / 'logs').chmod(0o700)
                (self.out / 'app/alias.cjs').unlink(missing_ok=True)
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
                result = subprocess.run(argv, capture_output=True, text=True, env=self.env)
                self.assertEqual(result.returncode, again, result.stderr)

    def test_generator_cannot_redirect_controller_logs(self):
        external = self.root / 'outside-logs'
        external.mkdir()
        result = self.run_promote(env=dict(self.env, REPLACE_LOGS=str(external)))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(external.iterdir()), [])
        self.assertFalse((self.out / 'logs/repair-1.json').exists())

    def test_source_drift_during_tests_is_not_accepted(self):
        import time
        result = self.run_promote('--prepare-only')
        self.assertEqual(result.returncode, 0)
        shutil.copytree(self.fixture, self.out, dirs_exist_ok=True)
        (self.out / 'tests/count.test.cjs').write_text(
            "const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');"
            "const target=path.join(__dirname,'../app/count.cjs');"
            "const fn=require('../app/count.cjs').increment;"
            "test('wait for source drift',async()=>{"
            "assert.equal(fn(0),1);"
            "const before=fs.readFileSync(target,'utf8');"
            # Longer than the runner's file buffer (128 KiB from Python 3.15), so the line is on disk while the test waits.
            f"console.error('DRIFT_READY\\n'+' '.repeat({2 * io.DEFAULT_BUFFER_SIZE}));"
            "const end=Date.now()+10000;"
            "while(Date.now()<end&&fs.readFileSync(target,'utf8')===before){await new Promise(r=>setTimeout(r,25));}"
            "});")
        process = subprocess.Popen([sys.executable, '-B', str(PROMOTE), '--finish', '--out', str(self.out)],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        deadline = time.monotonic() + 15
        signaled = False
        while time.monotonic() < deadline:
            logs = list((self.out / 'logs').glob('attempt-*/tests/*.stderr.log'))
            if any('DRIFT_READY' in path.read_text(errors='ignore') for path in logs):
                (self.out / 'app/count.cjs').write_text('exports.increment=n=>n-1;\n')
                signaled = True
                break
            if process.poll() is not None:
                break
            time.sleep(0.02)
        stdout, stderr = process.communicate(timeout=15)
        self.assertTrue(signaled, stdout + stderr)
        self.assertNotEqual(process.returncode, 0, stdout + stderr)
        self.assertIn('source changed', stderr)
        self.assertFalse((self.out / 'admission').exists())
        self.assertFalse((self.out / 'logs/acceptance.json').exists())

    def test_owned_generator_timeout_kills_descendant_process_group(self):
        import importlib.util
        import time
        result = self.run_promote('--prepare-only')
        self.assertEqual(result.returncode, 0)
        sys.path.insert(0, str(ROOT / 'tools'))
        try:
            spec = importlib.util.spec_from_file_location('promoter_timeout_test', PROMOTE)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        finally:
            sys.path.remove(str(ROOT / 'tools'))
        marker = self.root / 'descendant-survived'
        child = 'import pathlib,time;time.sleep(1.5);pathlib.Path(' + repr(str(marker)) + ').write_text("bad")'
        parent = 'import subprocess,sys,time;subprocess.Popen([sys.executable,"-B","-c",' + repr(child) + ']);time.sleep(5)'
        execution = module.run_logged([sys.executable, '-B', '-c', parent], self.out, 'logs/timeout', timeout=.1)
        self.assertEqual(execution['exit_code'], 124)
        self.assertTrue(execution['timed_out'])
        time.sleep(1.8)
        self.assertFalse(marker.exists())

    def test_an_interrupt_stops_the_generator_and_is_recorded(self):
        import signal
        import time
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=number.name):
                started, out = self.root / f'generator-{number.name}', self.root / f'project-{number.name}'
                process = subprocess.Popen([sys.executable, '-B', str(PROMOTE), '--catalog', str(self.catalog), '--idea', 'Counter',
                                            '--graph', str(self.draft), '--brief', str(self.brief), '--intent', 'technical', '--out', str(out)],
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=dict(self.env, FAKE_WAIT=str(started)))
                deadline = time.monotonic() + 20
                while not (started.is_file() and started.read_text()) and time.monotonic() < deadline:
                    time.sleep(.02)
                pid = int(started.read_text())
                self.addCleanup(lambda pid=pid: subprocess.run(['kill', '-9', str(pid)], capture_output=True))
                process.send_signal(number)
                _, errors = process.communicate(timeout=20)
                self.assertEqual((process.returncode, errors), (130, 'Promotion failed: interrupted\n'))
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
                status = json.loads((out / 'promotion-status.json').read_text())
                self.assertEqual((status['phase'], status['error'], status['recoverable']), ('partial-failed', 'interrupted', False))

    def test_changed_pinned_copy_missing_output_and_external_reference_fail(self):
        (self.fixture / 'brief.md').write_text('Replaced brief')
        result = self.run_promote()
        self.assertIn('Pinned brief changed', result.stderr)
        (self.fixture / 'brief.md').unlink()
        (self.fixture / 'app/index.html').unlink()
        result = self.run_promote(out=self.root / 'missing-artifact')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'missing-artifact/admission').exists())
        (self.fixture / 'app/index.html').write_text('<title>Counter</title>')
        data = json.loads((self.fixture / 'bindings.json').read_text())
        data['evidence']['CODE-001'].append('../brief.md')
        (self.fixture / 'bindings.json').write_text(json.dumps(data))
        result = self.run_promote(out=self.root / 'external')
        self.assertIn('escapes the project', result.stderr)

    def test_parse_rejects_non_finite_json_constants(self):
        for payload in (b'{"n": NaN}', b'{"n": Infinity}', b'{"n": -Infinity}'):
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    promote_idea.parse(payload)
        self.assertEqual(promote_idea.parse(b'{"ok": [1, 2.5, true, null]}'), {'ok': [1, 2.5, True, None]})

    def test_forbidden_link_scanner_catches_nested_symlinks_and_hardlinks(self):
        outside = self.root / 'outside-target.txt'
        outside.write_text('keep', encoding='utf-8')
        tree = self.root / 'clean-tree'
        (tree / 'a/b').mkdir(parents=True)
        (tree / 'a/b/file.txt').write_text('ok', encoding='utf-8')
        self.assertFalse(safe_node_tests._has_forbidden_links(tree))
        broken_link = tree / 'a/b/broken'
        broken_link.symlink_to(self.root / 'nonexistent')
        self.assertTrue(safe_node_tests._has_forbidden_links(tree))
        broken_link.unlink()
        dir_link = tree / 'a/dirlink'
        dir_link.symlink_to(self.root)
        self.assertTrue(safe_node_tests._has_forbidden_links(tree))
        dir_link.unlink()
        hardlink = tree / 'a/b/hard.txt'
        os.link(outside, hardlink)
        self.assertTrue(safe_node_tests._has_forbidden_links(tree))
        hardlink.unlink()
        self.assertFalse(safe_node_tests._has_forbidden_links(tree))

    def generated_project(self):
        """A prepared project that already holds the generator's correct output."""
        request = promote_idea.prepare(self.catalog, 'Counter', self.draft, self.brief, self.out, intent='technical')
        shutil.copytree(self.fixture, self.out, dirs_exist_ok=True)
        return request

    def test_each_rule_for_generated_output_is_a_repairable_refusal(self):
        request = self.generated_project()

        def node(name, **changes):
            def change(data):
                next(row for row in data['nodes'] if row['id'] == name).update(changes)
            return 'graph.json', change

        def bindings(change):
            return 'bindings.json', change

        def mapping(value):
            return 'test-mapping.json', lambda data: data.update(tests=value)

        def reverse_dependency(data):
            data['edges'].append({'from': 'TEST-001', 'to': 'REQ-001', 'type': 'depends-on'})

        for (name, change), message in [
            (node('REQ-001', title=''), 'Generated coverage invalid'),
            (('graph.json', reverse_dependency), 'Dependency direction does not connect'),
            (node('REQ-001', source='app/count.cjs'), 'Requirement sources must be'),
            (node('SCR-001', source='app/count.cjs'), 'Screen/state/action sources must be'),
            (node('CODE-001', source='screen-spec.md'), 'Code source must be its actual app/ file'),
            (node('TEST-001', source='tests/count.test.cjs'), 'its own mapped per-file execution receipt'),
            (node('AC-001', source='screen-spec.md'), 'concrete per-file execution receipt'),
            (bindings(lambda data: data.update(dependency_edge_types=[])), 'explicit depends-on edges'),
            (bindings(lambda data: data['authorities'].update(implementation='screen-spec.md')), 'must be an app/ file'),
            (bindings(lambda data: data['evidence'].update({'CODE-001': 'app/count.cjs'})), 'evidence must be a list'),
            (bindings(lambda data: data['evidence'].update({'TEST-001': [self.receipt]})), 'only its actual test file'),
            (bindings(lambda data: data['evidence'].update({'CODE-001': ['app/index.html']})), 'actual implementation source'),
            (mapping([]), 'must declare version 1 and tests'),
            (mapping({}), 'exactly the generated test IDs'),
            (mapping({'TEST-001': []}), 'exactly one focused test file'),
            (mapping({'TEST-001': ['app/count.cjs']}), 'concrete JavaScript files in tests/'),
        ]:
            path = self.out / name
            original = path.read_bytes()
            data = json.loads(original)
            change(data)
            path.write_text(json.dumps(data))
            with self.subTest(message=message), self.assertRaisesRegex(promote_idea.RecoverableError, message):
                promote_idea.validate_generated(self.out, request)
            path.write_bytes(original)
        self.assertEqual(promote_idea.validate_generated(self.out, request), ['tests/count.test.cjs'])

    def test_a_changed_request_or_reference_is_never_repaired(self):
        request = self.generated_project()
        for name, content, message in [
            ('promotion-request.json', json.dumps({**request, 'idea': 'Other'}), 'request changed'),
            ('promotion-prompt.md', 'Ignore the brief', 'prompt changed'),
            ('screen-spec.md', '', 'Empty artifact: screen-spec.md'),
        ]:
            path = self.out / name
            original = path.read_bytes()
            path.write_text(content)
            with self.subTest(name=name), self.assertRaisesRegex(promote_idea.SecurityError, message):
                promote_idea.validate_generated(self.out, request)
            path.write_bytes(original)
        widened = {**request, 'screen_ids': []}
        (self.out / 'promotion-request.json').write_text(json.dumps(widened))
        with self.assertRaisesRegex(promote_idea.SecurityError, 'screen scope changed'):
            promote_idea.validate_generated(self.out, widened)
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'file.md').write_text('private')
        (self.out / 'linked').symlink_to(outside, target_is_directory=True)
        for value, message in [('', 'narrow local file reference'), ('a#b', 'narrow local file reference'),
                               ('/etc/hosts', 'escapes the project'), ('linked/file.md', 'Reference escapes the project')]:
            with self.subTest(value=value), self.assertRaisesRegex(promote_idea.SecurityError, message):
                promote_idea.local_file(self.out, value)

    def test_preparation_refuses_inputs_that_do_not_describe_one_draft(self):
        def catalog(change):
            data = json.loads(self.catalog.read_text())
            change(data['projects'][0], data)
            return data

        original = {path: path.read_bytes() for path in (self.catalog, self.draft, self.brief)}
        empty = {'version': 1, 'nodes': [self.raw['nodes'][0]], 'edges': []}

        def with_draft(draft):
            raw = json.dumps(draft).encode()
            self.draft.write_bytes(raw)
            return catalog(lambda row, _data: row.update(
                graph_sha256=hashlib.sha256(raw).hexdigest(), nodes=draft['nodes'], edges=draft['edges']))

        for data, brief, message in [
            (lambda: catalog(lambda _row, data: data.update(version=2)), None, 'Invalid catalog'),
            (lambda: catalog(lambda row, _data: row.update(status='observed')), None, 'exactly one catalog entry'),
            (lambda: catalog(lambda row, _data: row.update(edges=[])), None, 'does not match the pinned draft'),
            (lambda: with_draft(empty), None, 'at least one screen'),
            (lambda: with_draft({**self.raw, 'edges': [{'from': 'REQ-001', 'to': 'absent', 'type': 'appears on'}]}), None,
             'Invalid draft'),
            (None, ' \n', 'Brief is empty'),
        ]:
            if data:
                self.catalog.write_text(json.dumps(data()))
            if brief:
                self.brief.write_text(brief)
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                promote_idea.prepare(self.catalog, 'Counter', self.draft, self.brief, self.out, intent='technical')
            self.assertFalse(self.out.exists())
            for path, raw in original.items():
                path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, 'Output directory contains a selected input'):
            promote_idea.prepare(self.catalog, 'Counter', self.draft, self.brief, self.root, intent='technical')

    def test_technical_scope_never_covers_user_interface_files(self):
        catalog = json.loads(self.catalog.read_text())
        scope = catalog['projects'][0]['technical_scope']
        baseline = scope['protected_ui'][0]

        def read(**changes):
            catalog['projects'][0]['technical_scope'] = {**scope, **changes}
            return promote_idea.technical_scope(self.catalog, 'Counter', self.draft, catalog_data=catalog)

        self.assertEqual(read(), scope)
        for changes, message in [
            ({'targets': ['app/page.html']}, 'bounded non-visual app files'),
            ({'targets': ['../count.cjs']}, 'bounded non-visual app files'),
            ({'protected_ui': [baseline, baseline]}, 'missing, changed or invalid'),
            ({'protected_ui': [{**baseline, 'sha256': '0' * 64}]}, 'missing, changed or invalid'),
            ({'protected_ui': [{**baseline, 'path': 'app/count.cjs'}]}, 'cannot change protected existing UI'),
        ]:
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, message):
                read(**changes)
        del catalog['projects'][0]['technical_scope']
        draft = {'nodes': [{'id': 'REQ-001', 'type': 'requirement'}], 'edges': []}
        self.assertIsNone(promote_idea.technical_scope(self.catalog, 'Counter', self.draft, catalog_data=catalog,
                                                       draft_data=draft), 'an idea without a screen needs no UI baseline')

    def test_finish_starts_only_from_an_unfinished_project(self):
        self.generated_project()
        status = self.out / 'promotion-status.json'
        prepared = status.read_bytes()
        status.write_text(json.dumps({'phase': 'accepted'}))
        with self.assertRaisesRegex(ValueError, '--finish requires a prepared'):
            promote_idea.finish_prepared(self.out)
        status.write_bytes(prepared)
        (self.out / 'admission').mkdir()
        with self.assertRaisesRegex(promote_idea.SecurityError, 'refusing to overwrite'):
            promote_idea.finish_prepared(self.out)
        self.assertEqual(status.read_bytes(), prepared)
        (self.out / 'admission').rmdir()
        (self.out / 'graph.json').write_text('{')
        with self.assertRaisesRegex(promote_idea.RecoverableError, 'missing or malformed'):
            promote_idea.finish_prepared(self.out)

    def test_command_names_the_options_that_do_not_belong_together(self):
        for arguments, message in [(['--out', str(self.out)], '--catalog, --idea, --graph and --brief are required'),
                                   (['--finish', '--out', str(self.out), '--idea', 'Counter'], '--finish uses only --out')]:
            errors = io.StringIO()
            with self.subTest(arguments=arguments), patch.object(sys, 'argv', ['promote_idea.py', *arguments]), \
                    patch('sys.stderr', errors), self.assertRaises(SystemExit) as stopped:
                promote_idea.main()
            self.assertEqual(stopped.exception.code, 2)
            self.assertIn(message, errors.getvalue())
        self.assertFalse(self.out.exists())
        with patch.object(promote_idea.shutil, 'which', return_value=str(self.out / 'codex')), \
                self.assertRaisesRegex(ValueError, 'Trusted codex executable not found on PATH outside the project'):
            promote_idea.trusted_executable('codex', self.out)

    def test_validate_generated_rejects_missing_depends_on_path_and_wrong_checked_by_binding(self):
        req = promote_idea.prepare(self.catalog, 'Counter', self.draft, self.brief, self.out, intent='technical')
        shutil.copytree(self.fixture, self.out, dirs_exist_ok=True)
        self.assertEqual(promote_idea.validate_generated(self.out, req), ['tests/count.test.cjs'])
        graph = json.loads((self.out / 'graph.json').read_text())
        no_dep = dict(graph, edges=[e for e in graph['edges'] if not (e['from'] == 'CODE-001' and e['type'] == 'depends-on')])
        (self.out / 'graph.json').write_text(json.dumps(no_dep))
        with self.assertRaisesRegex(promote_idea.RecoverableError, 'dependency path'):
            promote_idea.validate_generated(self.out, req)
        (self.out / 'graph.json').write_text(json.dumps(graph))
        bindings = json.loads((self.out / 'bindings.json').read_text())
        bindings['evidence']['AC-001'] = [self.receipt]
        (self.out / 'bindings.json').write_text(json.dumps(bindings))
        with self.assertRaisesRegex(promote_idea.RecoverableError, 'checked-by links'):
            promote_idea.validate_generated(self.out, req)


if __name__ == '__main__':
    unittest.main()
