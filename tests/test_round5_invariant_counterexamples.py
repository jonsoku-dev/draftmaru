"""Regression suite for Round 5 adversarial invariant & counterexample hardening."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tools'
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import change_journal
import design_directions
import design_foundations
import design_quality
import design_system
import figma_control
import figma_live_accept
import figma_refactor
import figma_sync_session
import figma_workspace
import graph_design_system
import graph_sync
import native_edit
import private_io
import publish_guard
import web_design


def _init_private_workspace(parent, name='ws'):
    ws = Path(parent) / name
    id_file = Path(parent) / f'{name}-id.json'
    id_file.write_text(json.dumps({'id': '1234567890'}), encoding='utf-8')
    figma_workspace.init(ws, id_file)
    return ws


class Round5PythonInvariantCounterexamplesTest(unittest.TestCase):
    def test_pg_denied_paths_case_insensitive_and_remote_ssh_host(self):
        for candidate in ('DOCS/LLM-WIKI/note.md', 'EVIDENCE/run.json', '.DESIGN-GATE/gate.mjs', 'SPECS/app/TASKS.MD'):
            self.assertTrue(
                any(rx.search(candidate) for rx, _ in publish_guard.DENIED_PATHS),
                candidate,
            )
        self.assertEqual(
            publish_guard._remote_repo_with_scheme('https://ssh.github.com./Org/Repo.git')[1:],
            ('ssh.github.com', 'Org', 'Repo'),
        )
        self.assertEqual(
            publish_guard._remote_repo_with_scheme('ssh://git@ssh.github.com:443/Org/Repo.git')[1:],
            ('ssh.github.com', 'Org', 'Repo'),
        )

    def test_pg_wide_offset_allowlist_shadow_and_symlink_target_tree_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / 'repo'
            (repo / 'tools').mkdir(parents=True)
            (repo / 'good.txt').write_text('clean\n', encoding='utf-8')

            # PG-2: line 1 has allowlisted placeholder, line 2 has odd-offset UTF-16 LE secret -> must still flag!
            secret = 'ghp_' + 'A1' * 18
            placeholder = 'ghp_' + 'Z9' * 18
            (repo / 'tools' / 'publish-guard-allow.json').write_text(json.dumps({
                'tokens': [{'file': 'wide.bin', 'line': 1}],
            }), encoding='utf-8')
            wide_blob = (
                b'\xff\xfe'
                + (placeholder + '\n').encode('utf-16-le')
                + b'x'
                + ('\n' + secret).encode('utf-16-le')
            )
            (repo / 'wide.bin').write_bytes(wide_blob)

            # PG-5: symlinked path leaking personal home path in link target
            leak_target = '/' + 'Users/' + 'alice/private/key.txt'
            os.symlink(leak_target, repo / 'link.txt')

            subprocess.run(['git', 'init', '-q'], cwd=repo, check=True)
            subprocess.run(['git', 'add', 'good.txt', 'wide.bin', 'link.txt', 'tools/publish-guard-allow.json'], cwd=repo, check=True)

            buf = io.StringIO()
            with patch.object(publish_guard, 'ROOT', repo.resolve()), patch.dict(os.environ, {}, clear=False):
                with redirect_stdout(buf), redirect_stderr(buf):
                    code = publish_guard.main(['tree'])
            out = buf.getvalue()
            self.assertEqual(code, 1, out)
            self.assertIn('link.txt:1: personal home path', out)
            self.assertIn('wide.bin', out)
            self.assertIn('GitHub token', out)

    def test_cj_overflow_gap_contiguous_ordering_and_symlink_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath = Path(tmp) / 'ws' / 'changes.json'
            jpath.parent.mkdir(mode=0o700)
            os.symlink('/tmp/nonexistent-journal.json', jpath)
            with self.assertRaises(ValueError):
                change_journal.query(jpath, 'FileKey123', '1:2')
            jpath.unlink()

            scope = {'file_key': 'FileKey123', 'page_id': '1:2', 'generation': 'a' * 32, 'session_id': 's1'}
            epoch = 'e' * 32
            change_journal.ingest(
                jpath,
                {
                    'scope': scope,
                    'cursor': {'epoch': epoch, 'seq': 1},
                    'events': [{'seq': 1, 'node_id': '1:10', 'type': 'CREATE', 'properties': [], 'origin': 'figma-flow-plugin'}],
                    'gap': None,
                    'status': 'available',
                    'reason': None,
                },
                scope,
            )
            change_journal.ingest(
                jpath,
                {
                    'scope': scope,
                    'cursor': {'epoch': epoch, 'seq': 5},
                    'events': [
                        {'seq': 2, 'node_id': '1:11', 'type': 'CREATE', 'properties': [], 'origin': 'figma-flow-plugin'},
                        {'seq': 5, 'node_id': '1:12', 'type': 'CREATE', 'properties': [], 'origin': 'figma-flow-plugin'},
                    ],
                    'gap': {'from': 3, 'to': 4},
                    'status': 'available',
                    'reason': None,
                },
                scope,
            )
            q2_tail = change_journal.query(jpath, 'FileKey123', '1:2', active_scope=scope)
            self.assertEqual(q2_tail['high_water']['seq'], 4)
            self.assertEqual(q2_tail['source_cursor']['seq'], 5)
            q2 = change_journal.query(
                jpath,
                'FileKey123',
                '1:2',
                cursor={'epoch': q2_tail['high_water']['epoch'], 'seq': 0},
                active_scope=scope,
            )
            self.assertEqual(q2['gap'], {'from': 3, 'to': 4, 'reason': 'native_overflow'})
            stored = private_io.read_private_json(jpath, limit=100_000)
            stream = next(iter(stored['streams'].values()))
            self.assertEqual(
                [row['source_seq'] if row['kind'] == 'change' else row['gap']['reason'] for row in stream['events']],
                [1, 2, 'native_overflow', 5],
            )
            # Disconnected future gap (gap['from'] > accepted + 1) must fail closed.
            with self.assertRaises(ValueError):
                change_journal.ingest(
                    jpath,
                    {
                        'scope': scope,
                        'cursor': {'epoch': epoch, 'seq': 9},
                        'events': [{'seq': 9, 'node_id': '1:13', 'type': 'CREATE', 'properties': [], 'origin': 'figma-flow-plugin'}],
                        'gap': {'from': 7, 'to': 8},
                        'status': 'available',
                        'reason': None,
                    },
                    scope,
                )

    def test_private_io_rejects_symlink_and_allows_system_var(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            regular = root / 'ok.json'
            private_io.atomic_write_json(regular, {'ok': True})
            self.assertEqual(private_io.read_private_json(regular, limit=4096), {'ok': True})

            link_dir = root / 'sublink'
            real_dir = root / 'realdir'
            real_dir.mkdir(mode=0o700)
            os.symlink(real_dir, link_dir)
            self.assertTrue(private_io.has_user_symlink_ancestor(link_dir / 'file.json'))
            with self.assertRaises(ValueError):
                private_io.atomic_write(link_dir / 'file.json', b'{}')

    def test_figma_sync_session_atomic_bootstrap_and_recover_missing_slot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / 'proj'
            (project / 'app').mkdir(parents=True)
            (project / 'graph.json').write_text(json.dumps({'version': 1, 'id': 'g1', 'title': 'G', 'nodes': [], 'edges': []}), encoding='utf-8')
            (project / 'bindings.json').write_text(json.dumps({}), encoding='utf-8')
            (project / 'design.json').write_text('{"version": 1}\n', encoding='utf-8')
            (project / 'app/tokens.css').write_text(':root {}\n', encoding='utf-8')
            (project / 'app/components.css').write_text('/* components */\n', encoding='utf-8')
            resolved = root / 'resolved.json'
            resolved.write_text(json.dumps({'values': {}}), encoding='utf-8')

            sess_dir = root / 'state'
            session = figma_sync_session.SyncSession(project, resolved, '1:2', sess_dir)
            pending = session.directory / 'pending.json'
            missing_slot = session.directory / ('run-' + 'a' * 32)
            private_io.atomic_write_json(pending, {
                'identity': session._identity(),
                'slot': str(missing_slot),
                'before': session._hashes(),
                'baseline': False,
            })
            # Missing run-* slot with before-hashes already matching removes stale pending.json cleanly.
            session._recover({})
            self.assertFalse(pending.exists())

            bs_path = sess_dir / 'bootstrap.json'
            session._write(bs_path, {'schema': 'test'})
            self.assertEqual(stat.S_IMODE(bs_path.stat().st_mode), 0o600)

    def test_figma_workspace_lock_non_regular_and_retire_manifest_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = _init_private_workspace(tmp)
            lock_path = ws / '.workspace.lock'
            if lock_path.exists():
                lock_path.unlink()
            os.mkfifo(lock_path, 0o600)
            with self.assertRaises((ValueError, OSError)):
                with figma_workspace.locked(ws):
                    pass
            lock_path.unlink()

            plan_path = Path(tmp) / 'plan.json'
            plan_path.write_text(json.dumps({
                'schema': native_edit.PLAN_SCHEMA,
                'file_key': 'FileKey123',
                'page_id': '1:2',
                'edits': [{
                    'node_id': '1:3',
                    'main_id': '1:4',
                    'field': 'fontSize',
                    'before': 14,
                    'after': 16,
                }],
            }), encoding='utf-8')
            prepared = figma_workspace.prepare(ws, 't-one', 'Task One', 'native-edit', ['--plan', str(plan_path)])
            sel_path = Path(tmp) / 'retire.json'
            sel_path.write_text(json.dumps({
                'schema': 'figma-flow-workspace-retirement-v1',
                'tasks': [{'key': 't-one', 'revision': prepared['revision']}],
            }), encoding='utf-8')

            orig_publish = figma_workspace.publish

            def commit_then_fail(root_arg, cat_arg):
                orig_publish(root_arg, cat_arg)
                raise RuntimeError('post-manifest synthetic error')

            with patch.object(figma_workspace, 'publish', side_effect=commit_then_fail):
                with self.assertRaisesRegex(RuntimeError, 'post-manifest synthetic error'):
                    figma_workspace.retire(ws, sel_path)
            committed_cat = figma_workspace.read(ws / 'catalogue.json', private=True)
            self.assertEqual(committed_cat['tasks'], [])

    def test_figma_control_sessions_lock_scope_and_dynamic_plan_uncertain_on_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = _init_private_workspace(tmp)
            figma_control.enable(ws, 43991)
            runtime = figma_workspace.current(ws)['runtime']
            root_key = str(ws.resolve())
            try:
                now = figma_control.time.time()
                figma_control._record_native_session(root_key, 'sess-p1', 'FileKey123', '1:1', runtime, now)
                figma_control._record_native_session(root_key, 'sess-p2', 'FileKey123', '1:2', runtime, now)
                self.assertIsNotNone(figma_control._native_client(root_key, file_key='FileKey123', session_id='sess-p1'))
                self.assertIsNotNone(figma_control._native_client(root_key, file_key='FileKey123', session_id='sess-p2'))
                self.assertIsNone(figma_control._native_client(root_key, file_key='OtherFile456', session_id='sess-p2'))

                rec = {
                    'plan_id': 'a' * 32,
                    'envelope': {'kind': 'device-overlay', 'file_key': 'FileKey123', 'page_id': '1:1', 'payload': {'action': 'place'}},
                    'file_key': 'FileKey123',
                    'page_id': '1:1',
                    'state': 'claimed',
                    'created_at': now - 10,
                    'deadline': now - 1,
                }
                expired_mutating = []
                figma_control._expire_dynamic_plan_unlocked(rec, now, expired_mutating)
                self.assertEqual(rec['state'], 'uncertain')
                self.assertEqual(len(expired_mutating), 1)
                figma_control._record_dynamic_plan_uncertainties(ws, expired_mutating)
                self.assertIn('a' * 32, figma_control.uncertainties_for_file(figma_control.state_dir(ws), 'FileKey123'))
                with self.assertRaises(figma_control.ControlDiagnostic):
                    figma_control.enqueue(ws, 'k1', 'apply', 'FileKey123', '1:1', '0' * 64, 10)
            finally:
                with figma_control.NATIVE_SESSIONS_LOCK:
                    for key in [k for k in figma_control.NATIVE_SESSIONS if k[0] == root_key]:
                        figma_control.NATIVE_SESSIONS.pop(key, None)
                    figma_control.NATIVE_CLIENTS.pop(root_key, None)

    def test_native_edit_atomic_staging_modes_and_utf16_len(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_json = Path(tmp) / 'bad.json'
            bad_json.write_text('123', encoding='utf-8')
            with self.assertRaises(ValueError):
                native_edit.prepare(bad_json, Path(tmp) / 'out-bad')

            plan_path = Path(tmp) / 'plan.json'
            plan_path.write_text(json.dumps({
                'schema': native_edit.PLAN_SCHEMA,
                'file_key': 'FileKey123',
                'page_id': '1:2',
                'edits': [{
                    'node_id': '1:3',
                    'main_id': '1:4',
                    'field': 'fontSize',
                    'before': 14,
                    'after': 16,
                }],
            }), encoding='utf-8')
            real_sub = Path(tmp) / 'real_sub'
            real_sub.mkdir()
            sym_sub = Path(tmp) / 'sym_sub'
            os.symlink(real_sub, sym_sub)
            with self.assertRaises(ValueError):
                native_edit.prepare(plan_path, sym_sub / 'bundle')

            graph_file = Path(tmp) / 'graph.json'
            graph_file.write_text(json.dumps({
                'version': 1,
                'id': 'g1',
                'title': 'G',
                'nodes': [{'id': 'n1', 'type': 'screen', 'title': 'Home', 'status': 'verified', 'source': 'spec'}],
                'edges': [],
            }), encoding='utf-8')
            out_review = Path(tmp) / 'review-plan.json'
            native_edit.build_graph_review_plan(graph_file, ['n1'], 'FileKey123', '1:2', out_review)
            self.assertEqual(stat.S_IMODE(out_review.stat().st_mode), 0o600)

        with self.assertRaises(ValueError):
            graph_design_system._validate_property('characters', 'STRING', '\U0001f600' * 1001)

    def test_phase_b_bool_nan_empty_alias_grid_and_live_accept_checks(self):
        with self.assertRaises(ValueError):
            design_directions.normalize_layer_containers({
                'layers': [{'id': 'a', 'x': 0, 'y': 0, 'w': 10, 'h': 10}],
                'containers': [{'key': 'g', 'kind': 'auto-layout', 'parent': None, 'children': ['a'],
                                'layout': {'direction': 'GRID', 'columns': 0, 'gap': 8, 'padding': [0, 0, 0, 0]}}],
            })
        with self.assertRaises(ValueError):
            design_directions.normalize_layer_containers({
                'layers': [{'id': 'a', 'x': 0, 'y': 0, 'w': 10, 'h': 10}],
                'containers': [{'key': 'g', 'kind': 'auto-layout', 'parent': None, 'children': ['a'],
                                'layout': {'direction': 'GRID', 'columns': True, 'gap': 8, 'padding': [0, 0, 0, 0]}}],
            })

        with self.assertRaises(ValueError):
            design_system.compile_design({'version': True})
        with self.assertRaises(ValueError):
            design_system.compile_design({'version': 1, 'token_modes': [' default ']})

        self.assertTrue(design_foundations._finite(1))
        self.assertFalse(design_foundations._finite(True))
        self.assertFalse(design_foundations._finite(float('nan')))

        with self.assertRaises(ValueError):
            graph_sync.native_property({
                'id': 'n1',
                'fills': [{'type': 'SOLID', 'visible': True, 'opacity': True, 'color': {'r': 0, 'g': 0, 'b': 0}}],
            }, 'backgroundColor')
        with self.assertRaises(ValueError):
            graph_sync.native_property({
                'id': 'n1',
                'topLeftRadius': 0, 'topRightRadius': 0, 'bottomLeftRadius': 0, 'bottomRightRadius': False,
            }, 'borderRadius')

        with self.assertRaises(ValueError):
            figma_refactor.validate_refactor_plan({
                'schema': figma_refactor.schema_ids.ID['nativeRefactorPlan'],
                'readback_sha256': 'a' * 64,
                'variable_promotions': [
                    {'token_name': 'a', 'type': 'FLOAT', 'value': 8, 'bindings': [{'node_id': '1:2', 'field': 'paddingTop', 'before': 8}]},
                    {'token_name': 'b', 'type': 'FLOAT', 'value': 8, 'bindings': [{'node_id': '1:2', 'field': 'paddingTop', 'before': 8}]},
                ],
                'component_extractions': [],
                'auto_layout_conversions': [],
            })

        with self.assertRaises(ValueError):
            design_quality._finite_float(float('nan'), 'text size')
        with self.assertRaises(ValueError):
            design_quality._finite_float(True, 'opacity')

        with tempfile.TemporaryDirectory() as tmp:
            real_d = Path(tmp) / 'real'
            real_d.mkdir()
            sym_d = Path(tmp) / 'sym'
            os.symlink(real_d, sym_d)
            with self.assertRaises(ValueError):
                web_design._write_new_private_file(sym_d / 'out.json', '{}', 'test')

        with tempfile.TemporaryDirectory() as tmp:
            rb = Path(tmp) / 'rb.json'
            rb.write_text(json.dumps({'fileKey': 'RealKey999', 'pageId': '1:2', 'nodes': [{'id': '1:2', 'type': 'PAGE'}]}), encoding='utf-8')
            sha = hashlib.sha256(rb.read_bytes()).hexdigest()
            partial_report = {
                'schema': figma_live_accept.REPORT_SCHEMA,
                'evidence': [{
                    'id': 'first-read-bounds',
                    'status': 'observed',
                    'session_id': 'sess-1',
                    'operation_id': 'a' * 32,
                    'file_key': 'RealKey999',
                    'page_id': '1:2',
                    'journal_phases': ['native-started', 'result-received'],
                    'readback_path': str(rb),
                    'readback_sha256': sha,
                    'notes': 'ok',
                }],
            }
            ver = figma_live_accept.verify_evidence(partial_report, require_all=True)
            self.assertFalse(ver['passed'])
            self.assertIn('missing-required-live-scenarios', ver['errors'])


if __name__ == '__main__':
    unittest.main()
