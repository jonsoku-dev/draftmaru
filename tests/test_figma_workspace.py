"""Private compiler tests use real normal generators; no live Figma evidence is implied."""
import contextlib
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import figma_workspace as workspace
import schema_ids
from test_graph_sync import fixture as graph_fixture
from test_figma_bridge import design

THREAD = '12345678-abcd-4abc-9abc-123456789abc'


@unittest.skipUnless(os.name == 'posix', 'Private workspace permissions currently require POSIX')
class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / 'workspace'
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from metrics_hub_cleanup import register_metrics_hub_cleanup
        register_metrics_hub_cleanup(self, self.path)
        self.identity = self.root / 'assigned.json'
        self.identity.write_text('{"id":"12345"}')
        workspace.init(self.path, self.identity)

    def prepare(self, key='read-test', title='Read Figma', **kwargs):
        return workspace.prepare(self.path, key, title, 'discover', ['--file-key', 'fixturefile', '--page-id', '12:1'], thread_id=kwargs.pop('thread_id', THREAD), **kwargs)

    def active(self):
        manifest = json.loads((self.path / 'manifest.json').read_text())
        return manifest, (self.path / manifest['main']).read_text(), (self.path / manifest['ui']).read_text()

    def test_prepared_native_edit_keeps_exact_scope_and_standard_panel(self):
        plan = self.root / 'edit.json'
        plan.write_text(json.dumps({'schema':'draftmaru-native-edit-plan-v1',
            'file_key':'FILE123','page_id':'1:2',
            'edits':[{'node_id':'3:4','field':'paddingLeft','before':12,'after':20}]}))
        result = workspace.prepare(self.path, 'native-edit', 'Edit scoped values', 'native-edit',
            ['--plan', str(plan)])
        task = next(row for row in workspace.current(self.path)['tasks'] if row['key'] == 'native-edit')
        self.assertEqual((task['fileKey'], task['pageId']), ('FILE123','1:2'))
        self.assertEqual(task['revision'], result['revision'])
        self.assertIn('NATIVE_EDIT_PLAN', (workspace.task_artifacts(self.path, task) / 'code.js').read_text())

    def test_init_preserves_assigned_identity_private_permissions_and_network_none(self):
        manifest, code, html = self.active()
        self.assertEqual(manifest['name'], 'Draftmaru')
        self.assertEqual(manifest['id'], '12345')
        self.assertEqual(manifest['networkAccess'], {'allowedDomains': ['none']})
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o700)
        self.assertTrue(all(path.stat().st_mode & 0o077 == 0 for path in self.path.rglob('*')))
        self.assertIn('const FLOW_TASKS = []', code)
        self.assertIn('Draftmaru', html)
        before = (self.path / 'manifest.json').read_bytes()
        workspace.init(self.path, self.identity)
        self.assertEqual((self.path / 'manifest.json').read_bytes(), before)
        self.identity.write_text('{"id":"99999"}')
        with self.assertRaisesRegex(ValueError, 'different plugin'):
            workspace.init(self.path, self.identity)
        self.assertEqual((self.path / 'manifest.json').read_bytes(), before)

    def test_unrelated_files_and_source_symlinks_are_not_admitted(self):
        other = self.root / 'other'
        other.mkdir(mode=0o700)
        original = other / 'code.js'
        original.write_text('unrelated content')
        with self.assertRaisesRegex(ValueError, 'unrelated'):
            workspace.init(other, self.identity)
        self.assertEqual(original.read_text(), 'unrelated content')
        linked = self.root / 'linked.json'
        linked.symlink_to(self.identity)
        with self.assertRaises(ValueError):
            workspace.init(self.root / 'linked-workspace', linked)

    def test_workspace_alias_manifest_name_and_passive_constant(self):
        ws = self.root / 'aliased-ws'
        init_res = workspace.init(ws, self.identity, alias='qa-r2')
        self.assertEqual(init_res['alias'], 'qa-r2')
        self.assertEqual(init_res['manifest_name'], 'Draftmaru (qa-r2)')
        manifest = json.loads((ws / 'manifest.json').read_text())
        self.assertEqual(manifest['name'], 'Draftmaru (qa-r2)')
        code = (ws / manifest['main']).read_text()
        self.assertIn('const WORKSPACE_ALIAS = "qa-r2";', code)
        self.assertRegex(code, r'\A/\*! Draftmaru\. MIT License\. Copyright .+ \*/\n')
        self.assertIn('Permission is hereby granted', (ws / manifest['ui']).read_text())
        # WORKSPACE_RUNTIME must stay strictly 3 keys.
        rt_line = next(line for line in code.splitlines() if line.startswith('const WORKSPACE_RUNTIME = '))
        rt_json = json.loads(rt_line.split('=', 1)[1].strip().rstrip(';'))
        self.assertEqual(set(rt_json), {'version', 'implementation', 'generation'})
        # Invalid/reserved aliases rejected.
        for bad in ('Draftmaru', 'bad alias!', '../x', ''):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                workspace.validate_alias(bad)
        # Refresh preserves alias; updating alias rewrites manifest name.
        refreshed = workspace.refresh(ws)
        self.assertEqual(refreshed['alias'], 'qa-r2')
        self.assertEqual(json.loads((ws / 'manifest.json').read_text())['name'], 'Draftmaru (qa-r2)')

    def test_prepare_preview_and_generation_retention_fields(self):
        plan = self.root / 'edit-preview.json'
        plan.write_text(json.dumps({
            'schema': 'draftmaru-native-edit-plan-v1',
            'file_key': 'FILE123', 'page_id': '1:2',
            'edits': [{'node_id': '3:4', 'field': 'paddingLeft', 'before': 12, 'after': 20}],
        }))
        manifest_before = (self.path / 'manifest.json').read_bytes()
        gens_before = sorted(p.name for p in (self.path / '.generations').iterdir())
        preview = workspace.prepare(self.path, 'preview-task', 'Preview', 'native-edit', ['--plan', str(plan)], preview=True)
        self.assertTrue(preview['preview'])
        self.assertTrue(preview['would_add_generation'])
        self.assertTrue(preview['reopen_required'])
        self.assertEqual(preview['preserved_generations'], gens_before)
        self.assertEqual(preview['would_prune_generations'], [])
        self.assertEqual((self.path / 'manifest.json').read_bytes(), manifest_before)
        self.assertEqual(sorted(p.name for p in (self.path / '.generations').iterdir()), gens_before)
        # Create enough generations to trigger retention pruning (keep 1 new + 5 old = 6).
        for _ in range(6):
            r = workspace.refresh(self.path)
            self.assertTrue(r['reopen_required'])
            self.assertIn('added_generation', r)
            self.assertIn('preserved_generations', r)
            self.assertIn('pruned_generations', r)
        self.assertEqual(len(r['preserved_generations']), 6)
        self.assertEqual(len(r['pruned_generations']), 1)

    def test_the_command_reports_kept_and_removed_generations_when_control_is_on(self):
        import figma_control
        self.prepare()
        figma_control.enable(self.path, 49183)
        for _ in range(6):
            completed = subprocess.run([sys.executable, str(ROOT / 'tools/figma_workspace.py'), 'refresh',
                '--workspace', str(self.path)], check=True, capture_output=True, text=True)
        result = json.loads(completed.stdout)
        self.assertEqual((len(result['preserved_generations']), len(result['pruned_generations'])), (6, 1))

    def test_stale_task_inputs_error_reports_pin_diff_and_recovery_commands(self):
        plan = self.root / 'pin-edit.json'
        plan.write_text(json.dumps({
            'schema': 'draftmaru-native-edit-plan-v1',
            'file_key': 'FILE123', 'page_id': '1:2',
            'edits': [{'node_id': '3:4', 'field': 'paddingLeft', 'before': 12, 'after': 20}],
        }))
        res = workspace.prepare(self.path, 'pin-task', 'Pin', 'native-edit', ['--plan', str(plan)])
        plan.write_text(json.dumps({
            'schema': 'draftmaru-native-edit-plan-v1',
            'file_key': 'FILE123', 'page_id': '1:2',
            'edits': [{'node_id': '3:4', 'field': 'paddingLeft', 'before': 12, 'after': 32}],
        }))
        cat = workspace.current(self.path)
        task = next(row for row in cat['tasks'] if row['key'] == 'pin-task')
        with self.assertRaises(workspace.StaleTaskInputsError) as raised:
            workspace.task_artifacts(self.path, task)
        diag = raised.exception.diagnostic
        self.assertEqual(diag['task_key'], 'pin-task')
        self.assertEqual(diag['current_revision'], res['revision'])
        self.assertEqual(len(diag['changed_pins']), 1)
        self.assertEqual(diag['changed_pins'][0]['flag'], '--plan')
        self.assertEqual(diag['changed_pins'][0]['basename'], 'pin-edit.json')
        self.assertNotIn(str(self.root), json.dumps(diag))
        self.assertIn('--replace-expected ' + res['revision'], diag['action'])

    def test_several_tasks_with_changed_inputs_can_be_handled_one_by_one_after_the_named_refresh(self):
        def write(key, after):
            path = self.root / f'{key}.json'
            path.write_text(json.dumps({'schema': 'draftmaru-native-edit-plan-v1', 'file_key': 'FILE123', 'page_id': '1:2',
                                        'edits': [{'node_id': '3:4', 'field': 'paddingLeft', 'before': 12, 'after': after}]}))
            return ['--plan', str(path)]
        rows = {key: workspace.prepare(self.path, key, key, 'native-edit', write(key, 20)) for key in ('first', 'second')}
        for key in rows:
            write(key, 32)
        with self.assertRaises(workspace.StaleTaskInputsError) as raised:
            workspace.prepare(self.path, 'first', 'first', 'native-edit', write('first', 32), replace_expected=rows['first']['revision'])
        self.assertIn('figma_workspace.py refresh --workspace', str(raised.exception))
        workspace.refresh(self.path)
        self.assertFalse(workspace.prepare(self.path, 'first', 'first', 'native-edit', write('first', 32),
                                           replace_expected=rows['first']['revision'])['unchanged'])
        workspace.retire(self.path, self.retirement_selection([{'key': 'second', 'revision': rows['second']['revision']}]))
        self.assertEqual([row['key'] for row in workspace.current(self.path)['tasks']], ['first'])

    def test_private_dir_reports_octal_mode_and_chmod_hint(self):
        open_dir = self.root / 'open-ws'
        open_dir.mkdir(mode=0o755)
        open_dir.chmod(0o755)
        with self.assertRaisesRegex(ValueError, r'0o755') as raised:
            workspace.private_dir(open_dir)
        self.assertIn('chmod 700', str(raised.exception))

    def test_network_admission_accepts_only_bounded_exact_unprivileged_localhost_origins(self):
        for origin in ('https://example.com', 'http://127.0.0.1:49187', 'http://localhost:80', 'http://localhost:65536', 'http://localhost:49187/path', 'http://user:secret@localhost:49187'):
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                workspace.network({'networkAccess': {'allowedDomains': ['none'], 'devAllowedDomains': [origin]}})
        self.assertEqual(workspace.network({'networkAccess': {'allowedDomains': ['none'], 'devAllowedDomains': ['http://localhost:49187']}}), ['http://localhost:49187'])

    def test_foreign_generated_manifest_is_rejected_before_publication(self):
        before = (self.path / 'manifest.json').read_bytes()
        def write_foreign(out):
            out.mkdir()
            (out / 'manifest.json').write_text(json.dumps({'id': '99999', 'main': 'code.js', 'ui': 'ui.html'}))
            (out / 'code.js').write_text('throw Error("foreign")')
            (out / 'ui.html').write_text('<p>Foreign</p>')
        def foreign_inproc(kind, options, out, plugin_id):
            write_foreign(out)
            return out
        def foreign_subprocess(command, **kwargs):
            write_foreign(Path(command[command.index('--out') + 1]))
            return subprocess.CompletedProcess(command, 0, b'', b'')
        with patch.object(workspace, '_run_graph_sync', side_effect=foreign_inproc), self.assertRaisesRegex(ValueError, 'identity'):
            self.prepare()
        with patch.object(workspace, '_INSTALL_ROOT', None), patch.object(workspace.subprocess, 'run', side_effect=foreign_subprocess), self.assertRaisesRegex(ValueError, 'identity'):
            self.prepare()
        self.assertEqual((self.path / 'manifest.json').read_bytes(), before)
        self.assertEqual(workspace.list_tasks(self.path)['tasks'], [])

    def test_real_discovery_is_composed_without_eval_and_identical_retry_is_idempotent(self):
        title = 'Read </script><img src=x> "quoted"'
        result = self.prepare(title=title, project='Project <unsafe>')
        manifest, code, _ = self.active()
        self.assertIn('run":function(){const figma=workspaceTaskFigma();const __html__="";', code)
        self.assertIn('discoverGraphNative', code)
        self.assertNotIn('new Function(', code)
        self.assertNotIn('eval(', code)
        self.assertEqual(workspace.list_tasks(self.path)['tasks'][0]['title'], title)
        self.assertEqual(workspace.list_tasks(self.path)['tasks'][0]['threadId'], THREAD)
        before = (self.path / 'manifest.json').read_bytes()
        again = self.prepare(title=title, project='Project <unsafe>')
        self.assertTrue(again['unchanged'])
        self.assertEqual(again['revision'], result['revision'])
        self.assertEqual((self.path / 'manifest.json').read_bytes(), before)
        if shutil.which('node'):
            subprocess.run(['node', '--check', str(self.path / manifest['main'])], check=True, capture_output=True)

    def test_explicit_replacement_is_cas_and_does_not_reuse_stale_revision(self):
        first = self.prepare()
        before = (self.path / 'manifest.json').read_bytes()
        with self.assertRaisesRegex(ValueError, 'already exists'):
            self.prepare(title='Changed title')
        self.assertEqual((self.path / 'manifest.json').read_bytes(), before)
        second = self.prepare(title='Changed title', replace_expected=first['revision'])
        self.assertNotEqual(first['revision'], second['revision'])
        with self.assertRaisesRegex(ValueError, 'Stale'):
            self.prepare(title='Further edit', replace_expected=first['revision'])
        self.assertEqual(workspace.list_tasks(self.path)['tasks'][0]['title'], 'Changed title')

    def test_offline_tasks_allow_missing_thread_but_malformed_thread_is_rejected(self):
        with patch.dict(os.environ, {}, clear=True):
            result = workspace.prepare(self.path, 'offline', 'Offline discovery', 'discover', ['--file-key', 'fixturefile', '--page-id', '12:1'])
        self.assertTrue(result['revision'])
        self.assertIsNone(workspace.list_tasks(self.path)['tasks'][0]['threadId'])
        with self.assertRaisesRegex(ValueError, 'UUID'):
            self.prepare(key='bad-thread', thread_id='not-a-uuid')

    def test_activity_cli_reports_exact_scope_counts_navigation_and_native_history_boundary(self):
        self.prepare()
        command = [sys.executable, str(ROOT / 'tools/figma_workspace.py'), 'activity',
            '--workspace', str(self.path), '--file-key', 'fixturefile', '--page-id', '12:1']
        completed = subprocess.run(command, check=True, capture_output=True, text=True)
        result = json.loads(completed.stdout)
        self.assertEqual(result['scope']['fileKey'], 'fixturefile')
        self.assertEqual(result['scope']['pageId'], '12:1')
        self.assertEqual(result['taskCounts'], {'total': 1})
        self.assertEqual(result['operationCounts'], {'state': {}, 'phase': {}, 'classification': {}})
        self.assertEqual(result['nextAction'], 'open-matching-task')
        self.assertFalse(result['clientStorageHistory']['available'])
        self.assertIn('viewer-history', result['clientStorageHistory']['reason'])

    def test_activity_cli_rejects_non_exact_scope(self):
        self.prepare()
        with self.assertRaises(ValueError):
            workspace.activity(self.path, 'fixturefile', 'not-a-page')

    def command(self, *arguments):
        """Run the command in process; return its exit code, its JSON result and its error text."""
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = workspace.main([str(value) for value in arguments])
        return code, json.loads(output.getvalue()) if output.getvalue() else None, errors.getvalue()

    def test_only_prepare_takes_generator_arguments(self):
        scope = ('--file-key', 'fixturefile', '--page-id', '12:1')
        before = self.snapshot()
        for name, arguments in {
            'init': ('--id-from', self.identity), 'remember': (), 'refresh': (), 'list': (), 'replay-batch': (),
            'replay': ('--key', 'read-test', '--expected-revision', '0' * 64),
            'retire': ('--tasks', self.root / 'absent.json'), 'activity': scope,
            'history-detail': (*scope, '--operation-id', '0' * 32, '--task-key', 'read-test', '--revision', '0' * 64),
        }.items():
            with self.subTest(command=name):
                code, result, errors = self.command(name, '--workspace', self.path, *arguments, '--', '--unexpected')
                self.assertEqual((code, result), (2, None))
                self.assertRegex(errors, f'^figma-workspace: {name} does not accept')
        code, _, errors = self.command('prepare', '--workspace', self.path, '--key', 'read-test', '--title', 'Read',
                                       '--kind', 'discover')
        self.assertEqual(code, 2)
        self.assertIn('requires literal --', errors)
        self.assertEqual(self.snapshot(), before)

    def test_prepare_says_why_the_generator_refused(self):
        plan = self.root / 'plan.json'
        edit = {'node_id': '1:2', 'field': 'opacityy', 'before': 1, 'after': 0.5}
        plan.write_text(json.dumps({'schema': schema_ids.ID['nativeEditPlan'], 'file_key': 'fixturefile', 'page_id': '12:1', 'edits': [edit]}))
        packet = self.root / 'packet.json'
        packet.write_text('{}')
        for kind, arguments, reason in (
                ('native-edit', ('--plan', plan), 'Native edit changes only fontSize'),
                ('import', ('--input', packet, '--reviewed-sha256', '0' * 64), 'figma-bridge: '),
                ('review', ('--manifest', packet, '--layout', packet), 'direction workflow graph'),
                ('discover', ('--file-key', 'fixturefile', '--page-id', '12:1', '--read-measure', 'x'), 'timing or getter-counts')):
            with self.subTest(kind=kind):
                code, _, errors = self.command('prepare', '--workspace', self.path, '--key', 'refused', '--title', 'Refused',
                                               '--kind', kind, '--', *arguments)
                self.assertEqual(code, 2)
                self.assertIn('Trusted generator rejected the task: ', errors)
                self.assertIn(reason, errors)
                self.assertNotIn('source pins', errors)

    def test_prepare_refuses_ids_in_the_form_of_a_figma_address(self):
        before = self.snapshot()
        for file_key, page_ids, reason in (
                ('fixturefile', ('12-1',), 'page ID required, such as 12:1'),
                ('fixturefile', ('12:1', '--include-page-id', '12-2'), 'page ID required, such as 12:1'),
                ('https://www.figma.com/design/abc', ('12:1',), 'file key required, not the whole address')):
            with self.subTest(file_key=file_key, page_ids=page_ids):
                code, _, errors = self.command('prepare', '--workspace', self.path, '--key', 'refused', '--title', 'Refused',
                                               '--kind', 'discover', '--', '--file-key', file_key, '--page-id', *page_ids)
                self.assertEqual(code, 2)
                self.assertIn(reason, errors)
        self.assertEqual(self.snapshot(), before)

    def test_commands_prepare_list_rename_and_replay_a_task(self):
        code, prepared, _ = self.command('prepare', '--workspace', self.path, '--key', 'read-test', '--title', 'Read',
                                         '--kind', 'discover', '--', '--file-key', 'fixturefile', '--page-id', '12:1')
        self.assertEqual((code, prepared['key']), (0, 'read-test'))
        code, listed, _ = self.command('list', '--workspace', self.path)
        self.assertEqual([(row['key'], row['revision'], row['fileKey'], row['pageId']) for row in listed['tasks']],
                         [('read-test', prepared['revision'], 'fixturefile', '12:1')])
        code, renamed, _ = self.command('refresh', '--workspace', self.path, '--alias', 'Shop')
        self.assertEqual((code, renamed['manifest_name']), (0, 'Draftmaru (Shop)'))
        self.assertEqual(json.loads((self.path / 'identity.json').read_text())['alias'], 'Shop')
        self.assertEqual(self.active()[0]['name'], 'Draftmaru (Shop)')
        catalogue = self.root / 'expected.json'
        catalogue.touch(mode=0o600)
        for options in ((), ('--catalogue', catalogue)):
            catalogue.write_bytes((self.path / 'catalogue.json').read_bytes())
            with self.subTest(options=options):
                code, result, errors = self.command('replay-batch', '--workspace', self.path, *options)
                self.assertEqual((code, errors), (0, ''))
                self.assertEqual(workspace.current(self.path)['tasks'][0]['revision'], prepared['revision'])

    def test_a_title_may_contain_a_task_number_but_not_an_api_key(self):
        self.assertEqual(workspace.label('Review task-0123456789abcdef', 'task title', 160), 'Review task-0123456789abcdef')
        for key in ('sk-0123456789abcdef', 'KEY_sk-0123456789abcdef'):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'Credentials'):
                workspace.label(key, 'task title', 160)

    def test_a_new_alias_and_its_manifest_change_together(self):
        task = self.prepare()
        renamed = workspace.init(self.path, self.identity, alias='Shop')
        self.assertEqual((renamed['alias'], renamed['manifest_name'], renamed['tasks']), ('Shop', 'Draftmaru (Shop)', 1))
        self.assertEqual(workspace.current(self.path)['tasks'][0]['revision'], task['revision'])
        kept = ('identity.json', 'manifest.json', 'catalogue.json')
        before = [(self.path / name).read_bytes() for name in kept]
        real = workspace.private_io.atomic_write

        def full_disk(path, raw, **options):
            if Path(path).name == 'manifest.json':
                raise OSError('disk full')
            return real(path, raw, **options)

        with patch.object(workspace.private_io, 'atomic_write', side_effect=full_disk), self.assertRaises(OSError):
            workspace.refresh(self.path, alias='Other')
        self.assertEqual([(self.path / name).read_bytes() for name in kept], before)
        self.assertEqual(workspace.refresh(self.path)['alias'], 'Shop')

    def test_a_manifest_of_another_plugin_is_refused(self):
        self.prepare()
        manifest = json.loads((self.path / 'manifest.json').read_text())
        workspace.atomic(self.path / 'manifest.json', workspace.encode({**manifest, 'name': 'Another plugin'}))
        with self.assertRaisesRegex(ValueError, 'Foreign plugin identity'):
            workspace.current(self.path)

    def test_unreadable_selection_is_reported_without_its_private_path(self):
        unreadable = self.root / 'private-name.json'
        unreadable.write_text('{}')
        unreadable.chmod(0)
        code, _, errors = self.command('retire', '--workspace', self.path, '--tasks', unreadable)
        self.assertEqual(code, 2)
        self.assertIn('preparation rejected', errors)
        self.assertNotIn('private-name', errors)

    def test_activity_counts_only_this_page_and_names_the_next_step(self):
        import figma_control as control
        source = self.prepare('source')
        artifact = workspace.current(self.path)['tasks'][0]['artifact_hashes']['code.js']
        edge = {'task_key': 'source', 'revision': source['revision'], 'relation': 'uses-output',
                'artifact': 'code.js', 'artifact_sha256': artifact}
        self.prepare('consumer', depends_on=[edge])
        requests = self.path / '.control/requests'
        for folder in (requests.parent, requests):
            folder.mkdir(mode=0o700, exist_ok=True)

        def request(number, state, **changes):
            identity = f'{number:032x}'
            workspace.atomic(requests / f'{identity}.json', workspace.encode({
                'schema': control.SCHEMA, 'id': identity, 'key': 'source', 'revision': source['revision'],
                'operation': 'read', 'file_key': 'fixturefile', 'page_id': '12:1', 'state': state, **changes}))

        def activity():
            return workspace.activity(self.path, 'fixturefile', '12:1')

        request(1, 'uncertain', page_id='9:9')
        request(2, 'uncertain', operation='unknown')
        workspace.atomic(requests / 'notes.json', b'not JSON')
        self.assertEqual((activity()['operations'], activity()['nextAction']), ([], 'open-matching-task'))
        self.assertEqual(activity()['relatedTasks'], [{
            'taskKey': 'consumer', 'relatedTaskKey': 'source', 'revision': source['revision'],
            'relation': 'uses-output', 'artifact': 'code.js', 'artifactSha256': artifact, 'available': True}])
        for number, state, action in ((3, 'pending', 'wait-for-native-operation'),
                                      (4, 'uncertain', 'resolve-uncertain-operation')):
            request(number, state)
            os.utime(requests / f'{number:032x}.json', (number, 4_000_000_000 + number))
            with self.subTest(state=state):
                self.assertEqual(activity()['nextAction'], action)
        for number in range(5, 95):
            request(number, 'succeeded')
        self.assertEqual(len(activity()['operations']), 80, 'the list is bounded')
        self.assertEqual(workspace.activity(self.path, 'otherfile', '1:1')['nextAction'], 'prepare-task-for-scope')

    def test_history_detail_requires_exact_identifiers(self):
        for file_key, page_id, operation, message in [
            ('not/a/key', '12:1', '0' * 32, 'Exact Figma file key'),
            ('fixturefile', 'page', '0' * 32, 'Exact Figma file key'),
            ('fixturefile', '12:1', '../catalogue', 'Exact control operation ID'),
        ]:
            with self.subTest(file_key=file_key, page_id=page_id), self.assertRaisesRegex(ValueError, message):
                workspace.history_detail(self.path, file_key, page_id, operation, 'read-test', '0' * 64)

    def test_history_detail_cli_projects_exact_operation_and_rejects_foreign_scope(self):
        task = self.prepare()
        import figma_control
        workspace.atomic(self.path / 'control.json', workspace.encode({'schema':figma_control.SCHEMA,
            'port':49183,'token':'a' * 64}))
        request = figma_control.enqueue(self.path, 'read-test', 'read', 'fixturefile', '12:1', task['revision'], 30)
        command = [sys.executable, str(ROOT / 'tools/figma_workspace.py'), 'history-detail',
            '--workspace', str(self.path), '--file-key', 'fixturefile', '--page-id', '12:1',
            '--operation-id', request['id'], '--task-key', 'read-test', '--revision', task['revision']]
        completed = subprocess.run(command, check=True, capture_output=True, text=True)
        detail = json.loads(completed.stdout)
        self.assertTrue(detail['readOnly'])
        self.assertEqual(detail['operationId'], request['id'])
        command[command.index('--page-id') + 1] = '12:2'
        rejected = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(rejected.returncode, 2)

    def test_exact_flags_own_output_identity_and_reject_abbreviations_and_code_inputs(self):
        for args in (['--out=/tmp/other'], ['--plugin-id', '999'], ['--plugin=999'], ['--file-k', 'file'], ['--code', 'evil.js'], ['--ui.html', 'evil'], ['python', 'tools/graph_sync.py'], ['--adopt=true']):
            with self.subTest(args=args), self.assertRaises(ValueError):
                workspace.prepare(self.path, 'invalid', 'Invalid task', 'discover', args, thread_id=THREAD)
        self.assertEqual(workspace.list_tasks(self.path)['tasks'], [])
        for key in ('../escape', 'UpperCase', 'space key', 'double--dash', 'a' * 65):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.prepare(key=key)

    def test_normal_sync_preserves_native_plan_and_exposes_compiler_owned_web_artifact(self):
        graph, native = graph_fixture()
        source, baseline = self.root / 'graph.json', self.root / 'native.json'
        source.write_text(json.dumps(graph))
        baseline.write_text(json.dumps(native))
        result = workspace.prepare(self.path, 'sync-button', 'Sync button', 'sync', ['--graph=' + str(source), '--native-readback', str(baseline)], thread_id=THREAD)
        artifact = Path(result['artifacts'])
        plan = json.loads((artifact / 'native-plan.json').read_text())
        self.assertEqual(plan['file_key'], 'file')
        self.assertEqual(plan['components'][0]['main_keys'], ['main'])
        self.assertEqual(plan['tokens'][1]['alias_chain'], ['alias', 'root'])
        self.assertEqual(Path(result['web_module']).parent, artifact)
        self.assertIn('18px', Path(result['web_module']).read_text())
        task = workspace.list_tasks(self.path)['tasks'][0]
        self.assertEqual((task['fileKey'], task['pageId']), ('file', 'page'))

    def test_production_import_cannot_bypass_human_selected_admission(self):
        source = self.root / 'resolved.json'
        source.write_text(json.dumps(design()))
        sha = hashlib.sha256(source.read_bytes()).hexdigest()
        before = (self.path / 'manifest.json').read_bytes()
        with self.assertRaisesRegex(ValueError, 'generator rejected'):
            workspace.prepare(self.path, 'import-design', 'Import', 'import', ['--input', str(source), '--reviewed-sha256', sha], thread_id=THREAD)
        self.assertEqual((self.path / 'manifest.json').read_bytes(), before)
        self.assertEqual(workspace.list_tasks(self.path)['tasks'], [])

    def review_inputs(self):
        spec = importlib.util.spec_from_file_location('workspace_review_demo', ROOT / 'examples/native-direction-review/demo.py')
        demo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(demo)
        result = demo.instantiate(self.root / 'review-project')
        return result['manifest']

    def test_real_review_portable_and_explicit_private_receiver_preserve_normal_packet(self):
        manifest = self.review_inputs()
        pair = self.root / 'review-pair'
        result = workspace.prepare(self.path, 'review-layout', 'Review layouts', 'review', ['--manifest', str(manifest), '--file-key', 'fixturefile', '--pair-dir', str(pair), '--receiver-port', '49185'], thread_id=THREAD)
        artifact = Path(result['artifacts'])
        token = (pair / 'capability').read_text()
        packet = json.loads((artifact / 'packet.json').read_text())
        self.assertFalse(packet['production_admitted'])
        self.assertEqual(packet['fileKey'], 'fixturefile')
        self.assertEqual((pair / 'capability').stat().st_mode & 0o777, 0o600)
        self.assertNotIn(token, (artifact / 'plugin/ui.html').read_text())
        self.assertIn(token, (artifact / 'paired-plugin/ui.html').read_text())
        self.assertEqual(self.active()[0]['networkAccess']['devAllowedDomains'], ['http://localhost:49185'])
        self.assertNotIn(token, (self.path / 'catalogue.json').read_text())
        self.assertNotIn(token, json.dumps(workspace.list_tasks(self.path)))
        with self.assertRaisesRegex(ValueError, 'different file, packet'):
            workspace.prepare(self.path, 'foreign-review', 'Other target', 'review', ['--manifest', str(manifest), '--file-key', 'anotherfile', '--pair-dir', str(pair), '--receiver-port', '49185'], thread_id=THREAD)

    def test_paired_import_authenticates_existing_endpoint_and_preserves_owner_pins(self):
        source = self.root / 'resolved.json'
        source.write_text(json.dumps(design()))
        sha, token = hashlib.sha256(source.read_bytes()).hexdigest(), 'a' * 64
        observations = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_POST(self):
                observations.append((self.path, self.headers.get('Authorization'), self.rfile.read(int(self.headers['Content-Length']))))
                body = b'{"error":"Expected the paired native snapshot."}'
                self.send_response(409 if self.headers.get('Authorization') == 'Bearer ' + token else 403)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        state, project = self.root / 'paired', self.root / 'app'
        state.mkdir(mode=0o700)
        project.mkdir()
        connection = {'identity': {'project': str(project), 'resolved_sha256': sha, 'plugin_id': '12345', 'file_key': 'fixturefile', 'page_id': '12:1'}, 'token': token, 'sync_port': server.server_port, 'preview_port': 49186}
        workspace.atomic(state / 'connection.json', workspace.encode(connection))
        args = ['--input', str(source), '--reviewed-sha256', sha, '--paired-state', str(state)]
        result = workspace.prepare(self.path, 'paired-import', 'Paired import', 'import', args, thread_id=THREAD)
        self.assertEqual(observations, [('/sync', 'Bearer ' + token, b'{}')])
        self.assertNotIn(token, json.dumps(result))
        self.assertNotIn(token, json.dumps(workspace.list_tasks(self.path)))
        self.assertNotIn(token, (self.path / 'catalogue.json').read_text())
        payload = json.loads((Path(result['artifacts']) / 'reviewed-payload.json').read_text())
        self.assertTrue(payload['technical_existing_only'])
        connection['identity']['plugin_id'] = '99999'
        workspace.atomic(state / 'connection.json', workspace.encode(connection))
        with self.assertRaisesRegex(ValueError, 'identity'):
            workspace.prepare(self.path, 'foreign-pair', 'Foreign pair', 'import', args, thread_id=THREAD)

    def test_symlinked_artifact_and_forged_catalogue_never_become_executable(self):
        result = self.prepare()
        artifact = Path(result['artifacts'])
        code = artifact / 'code.js'
        code.unlink()
        code.symlink_to(self.root / 'untrusted.js')
        (self.root / 'untrusted.js').write_text('throw Error("untrusted")')
        with self.assertRaises(ValueError):
            self.prepare(key='another')
        manifest = self.active()[0]
        generation = self.path / Path(manifest['main']).parent / 'catalogue.json'
        catalogue = json.loads(generation.read_text())
        catalogue['tasks'][0]['artifact_hashes']['code.js'] = '0' * 64
        workspace.atomic(generation, workspace.encode(catalogue))
        with self.assertRaisesRegex(ValueError, 'signature'):
            workspace.list_tasks(self.path)

    def test_failed_manifest_publish_does_not_admit_unpublished_task_revision(self):
        initial = self.prepare()
        before = (self.path / 'manifest.json').read_bytes()
        original = workspace.atomic
        def fail_manifest(path, raw):
            if Path(path) == self.path / 'manifest.json':
                raise OSError('injected publication failure')
            return original(path, raw)
        with patch.object(workspace, 'atomic', side_effect=fail_manifest), self.assertRaises(OSError):
            self.prepare(title='Replacement', replace_expected=initial['revision'])
        self.assertEqual((self.path / 'manifest.json').read_bytes(), before)
        tasks = workspace.list_tasks(self.path)['tasks']
        self.assertEqual(tasks[0]['revision'], initial['revision'])
        self.assertEqual(json.loads((self.path / 'catalogue.json').read_text())['tasks'][0]['revision'], initial['revision'])

    def test_concurrent_prepares_preserve_both_tasks(self):
        failures = []
        def prepare(key):
            try:
                self.prepare(key=key)
            except Exception as error:
                failures.append(error)
        threads = [threading.Thread(target=prepare, args=(key,)) for key in ('read-one', 'read-two')]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
            self.assertFalse(thread.is_alive())
        self.assertEqual(failures, [])
        self.assertEqual({task['key'] for task in workspace.list_tasks(self.path)['tasks']}, {'read-one', 'read-two'})

    def retirement_selection(self, rows):
        path = self.root / 'retirement.json'
        path.write_text(json.dumps({'schema': 'draftmaru-workspace-retirement-v1', 'tasks': rows}))
        return path

    def snapshot(self):
        return {str(path.relative_to(self.path)): path.read_bytes() if path.is_file() else None
                for path in self.path.rglob('*')}

    def test_retirement_unblocks_stale_sources_without_removing_artifacts_or_history(self):
        for key in ('edit-one', 'edit-two'):
            plan = self.root / (key + '.json')
            plan.write_text(json.dumps({'schema': 'draftmaru-native-edit-plan-v1',
                'file_key': 'FILE123', 'page_id': '1:2',
                'edits': [{'node_id': '3:4', 'field': 'paddingLeft', 'before': 12, 'after': 20}]}))
            workspace.prepare(self.path, key, key, 'native-edit', ['--plan', str(plan)])
        self.prepare(key='keep-read')
        before = workspace.current(self.path)
        selected = [{'key': row['key'], 'revision': row['revision']} for row in before['tasks'] if row['kind'] == 'native-edit']
        receipts = self.path / '.readbacks'
        receipts.mkdir(mode=0o700)
        workspace.atomic(receipts / 'receipt.json', b'{"preserved":true}')
        preserved = self.snapshot()
        for key in ('edit-one', 'edit-two'):
            (self.root / (key + '.json')).write_text('{}')
        with self.assertRaisesRegex(ValueError, 'inputs changed'):
            self.prepare(key='fresh-read')
        self.assertEqual(len(workspace.current(self.path)['tasks']), 3)
        partial = self.retirement_selection(selected[:1])
        with self.assertRaisesRegex(ValueError, 'inputs changed'):
            workspace.retire(self.path, partial)
        self.assertFalse((self.path / '.retired').exists())
        selection = self.retirement_selection(selected)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(workspace.main(['retire', '--workspace', str(self.path), '--tasks', str(selection)]), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result['retired'], selected)
        self.assertNotEqual(result['generation'], before['generation'])
        record = workspace.read(result['record'], private=True)
        self.assertEqual(record['catalogue_before'], before)
        self.assertEqual(record['before_generation'], before['generation'])
        self.assertEqual(record['retired_tasks'], before['tasks'][:2])
        self.assertTrue(record['created_at'])
        self.assertEqual(Path(result['record']).stat().st_mode & 0o777, 0o600)
        self.assertEqual(Path(result['record']).parent.stat().st_mode & 0o777, 0o700)
        for path, content in preserved.items():
            if path.startswith(('.tasks/', '.generations/', '.readbacks/')) and content is not None:
                self.assertEqual((self.path / path).read_bytes(), content)
        self.assertEqual([row['key'] for row in workspace.current(self.path)['tasks']], ['keep-read'])
        self.assertFalse(self.prepare(key='fresh-read')['unchanged'])
        snapshot = self.snapshot()
        with self.assertRaisesRegex(ValueError, 'conflict'):
            workspace.retire(self.path, selection)
        self.assertEqual(self.snapshot(), snapshot)

    def test_retirement_rejects_entire_invalid_selection_without_changes(self):
        task = self.prepare()
        row = {'key': task['key'], 'revision': task['revision']}
        for rows in ([], [row] * 129, [row, row], [row, {'key': 'missing', 'revision': task['revision']}],
                     [{**row, 'revision': '0' * 64}], [{**row, 'extra': True}], [{'key': [], 'revision': task['revision']}],
                     [{**row, 'revision': 'invalid'}]):
            with self.subTest(rows=rows[:2]):
                selection = self.retirement_selection(rows)
                before = self.snapshot()
                with self.assertRaises(ValueError):
                    workspace.retire(self.path, selection)
                self.assertEqual(self.snapshot(), before)
        selection.write_text('{"schema":"wrong","tasks":[]}')
        with self.assertRaisesRegex(ValueError, 'schema'):
            workspace.retire(self.path, selection)
        self.assertEqual(self.snapshot(), before)

    def test_retirement_blocks_claims_and_unresolved_mutations_but_allows_recovered_history(self):
        import figma_control as control
        task = self.prepare()
        selection = self.retirement_selection([{'key': task['key'], 'revision': task['revision']}])
        control.enable(self.path, 49198)
        directory = self.path / '.control'
        request_path = directory / 'requests' / 'synthetic.json'
        for state in ('claimed', 'uncertain'):
            workspace.atomic(request_path, workspace.encode({'schema': control.SCHEMA, 'state': state, 'operation': 'native-edit'}))
            before = self.snapshot()
            with self.assertRaisesRegex(ValueError, 'blocked'):
                workspace.retire(self.path, selection)
            self.assertEqual(self.snapshot(), before)
        marker = directory / 'uncertainty.json'
        workspace.atomic(marker, workspace.encode({'schema': control.SCHEMA, 'operations': {'original': {'operation': 'native-edit'}}}))
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, 'uncertain'):
            workspace.retire(self.path, selection)
        self.assertEqual(self.snapshot(), before)
        workspace.atomic(marker, workspace.encode({'schema': control.SCHEMA, 'operations': []}))
        with self.assertRaisesRegex(ValueError, 'Invalid private uncertainty marker'):
            workspace.retire(self.path, selection)
        workspace.atomic(marker, workspace.encode({'schema': control.SCHEMA, 'operations': {}}))
        workspace.retire(self.path, selection)
        self.assertEqual(workspace.current(self.path)['tasks'], [])

    def test_retirement_keeps_remaining_bundle_validation_strict(self):
        retired = self.prepare(key='retire-read')
        self.prepare(key='keep-read')
        kept = workspace.current(self.path)['tasks'][1]
        bundle = workspace.task_artifacts(self.path, kept)
        workspace.atomic(bundle / 'code.js', b'tampered')
        before = self.snapshot()
        selection = self.retirement_selection([{'key': retired['key'], 'revision': retired['revision']}])
        with self.assertRaisesRegex(ValueError, 'artifacts changed'):
            workspace.retire(self.path, selection)
        self.assertEqual(self.snapshot(), before)

    def test_retirement_allows_uncertain_read_without_mutation_marker(self):
        import figma_control as control
        task = self.prepare()
        selection = self.retirement_selection([{'key': task['key'], 'revision': task['revision']}])
        control.enable(self.path, 49198)
        workspace.atomic(self.path / '.control/requests/read.json', workspace.encode(
            {'schema': control.SCHEMA, 'state': 'uncertain', 'operation': 'read'}))
        workspace.retire(self.path, selection)
        self.assertEqual(workspace.current(self.path)['tasks'], [])

    def test_failed_retirement_publication_restores_catalogue_and_retains_intent_record(self):
        task = self.prepare()
        selection = self.retirement_selection([{'key': task['key'], 'revision': task['revision']}])
        before = workspace.current(self.path)
        manifest = (self.path / 'manifest.json').read_bytes()
        original = workspace.atomic
        def fail_manifest(path, raw):
            if Path(path) == self.path / 'manifest.json':
                raise OSError('injected publication failure')
            return original(path, raw)
        with patch.object(workspace, 'atomic', side_effect=fail_manifest), self.assertRaises(OSError):
            workspace.retire(self.path, selection)
        self.assertEqual((self.path / 'manifest.json').read_bytes(), manifest)
        self.assertEqual(workspace.read(self.path / 'catalogue.json', private=True), before)
        self.assertEqual(workspace.current(self.path), before)
        records = list((self.path / '.retired').glob('*.json'))
        self.assertEqual(len(records), 1)
        self.assertEqual(workspace.read(records[0], private=True)['catalogue_before'], before)

    def test_cached_publish_matches_cold_publish_and_artifact_cache_sees_edits(self):
        import panel_artifacts
        cat = workspace.current(self.path)
        workspace._PUBLISH_STATIC_CACHE = None
        workspace._TRUSTED_SOURCES_CACHE = None
        cold = workspace.publish(self.path, cat)
        warm = workspace.publish(self.path, cat)
        cold_dir = self.path / '.generations' / cold['generation']
        warm_dir = self.path / '.generations' / warm['generation']
        self.assertEqual((cold_dir / 'ui.html').read_bytes(), (warm_dir / 'ui.html').read_bytes())
        self.assertEqual(
            (cold_dir / 'code.js').read_text().replace(cold['generation'], '<GEN>'),
            (warm_dir / 'code.js').read_text().replace(warm['generation'], '<GEN>'),
        )
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'tools').mkdir()
            (root / 'figma-bridge/assets').mkdir(parents=True)
            contract = {'panelArtifacts': {'script': 'app.js', 'shellStyle': 'shell.css', 'licenses': 'lic.txt'}}
            (root / 'tools/maintenance-contract.json').write_text(json.dumps(contract), encoding='utf-8')
            (root / 'figma-bridge/assets/app.js').write_text('console.log(1);', encoding='utf-8')
            self.assertEqual(panel_artifacts.read_panel_artifact(root, 'script'), 'console.log(1);')
            (root / 'figma-bridge/assets/app.js').write_text('console.log(2);', encoding='utf-8')
            self.assertEqual(panel_artifacts.read_panel_artifact(root, 'script'), 'console.log(2);')


if __name__ == '__main__':
    unittest.main()
