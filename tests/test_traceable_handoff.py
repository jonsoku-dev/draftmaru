"""Normal CLI and relay tests using synthetic native reads."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(ROOT / 'skills/draftmaru/scripts'))
import figma_control as control
import figma_workspace as workspace
from metrics_hub_cleanup import register_metrics_hub_cleanup
import schema_ids
import traceable_handoff


class TraceableHandoffTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.source = self.directory / 'project'
        self.workspace = self.directory / 'workspace'
        register_metrics_hub_cleanup(self, self.workspace)
        assigned = self.directory / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(self.workspace, assigned)
        self.prepared = self.prepare('Inspect Design frame')
        control.enable(self.workspace, 49198)
        shutil.copytree(ROOT / 'tests/fixtures/local_project', self.source)
        self.edit('graph.json', lambda graph: next(row for row in graph['nodes'] if row['id'] == 'CODE-001').update(source='app/app.js#render'))
        self.edit('bindings.json', lambda bindings: bindings.update(traceable_handoff={'targets': {'SCR-001': {
            'figma': {'file_key': 'fixturefile', 'page_id': '12:1', 'node_id': '13:4'}, 'code_node': 'CODE-001'}}}))
        self.base = self.directory / 'base'
        report = self.init_project(self.base)
        self.assertEqual(self.status(report), 'missing-getter')
        self.manifest = self.base / 'manifest-001.json'
        self.pin = json.loads(self.manifest.read_text())['manifest_sha256']

    def edit(self, name, change):
        path = self.source / name
        data = json.loads(path.read_text())
        change(data)
        path.write_text(json.dumps(data))

    def prepare(self, title, **kwargs):
        return workspace.prepare(self.workspace, 'design', title, 'discover',
                                 ['--file-key', 'fixturefile', '--page-id', '12:1'], **kwargs)

    def exec_cli(self, script, *args):
        return subprocess.run([sys.executable, '-B', ROOT / script, *args], capture_output=True, text=True)

    def init_project(self, out):
        result = self.exec_cli('tools/check_project.py', '--init', '--intent', 'inspect',
                               '--brief', self.source / 'brief.md', '--graph', self.source / 'graph.json',
                               '--bindings', self.source / 'bindings.json', '--out', out)
        self.assertEqual(result.returncode, 2, result.stderr)
        return json.loads((out / 'traceable-handoff.json').read_text())

    def check_project(self, name, operations, expected=2):
        options = ['--handoff-workspace', self.workspace]
        for operation in operations:
            options.extend(('--handoff-operation', operation))
        out = self.directory / name
        result = self.exec_cli('tools/check_project.py', self.manifest, '--out', out, *options)
        self.assertEqual(result.returncode, expected, result.stderr)
        report = json.loads((out / 'traceable-handoff.json').read_text())
        summary = json.loads((out / 'summary.json').read_text())
        self.assertEqual(summary['traceable_handoff_status'], report['status'])
        return report, (out / 'traceable-handoff.md').read_text()

    def read_selection(self, *, pin=None, node='13:4', native_started=True, readback_page='12:1', rows=None):
        request = control.enqueue(self.workspace, 'design', 'selection-info', 'fixturefile', '12:1',
                                  self.prepared['revision'], 20, handoff_manifest_sha256=pin)
        runtime = workspace.current(self.workspace)['runtime']
        claimed = control.poll(self.workspace, {'session_id': 'synthetic-design', 'file_key': 'fixturefile',
                                                'page_id': '12:1', 'runtime': runtime})['operation']
        payload = {key: claimed[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')}
        if native_started:
            control.note_native_started(self.workspace, {**payload, 'runtime': runtime})
        selection = {
            'schema': schema_ids.ID['viewerResult'], 'operation': 'selection-info',
            'fileKey': 'fixturefile', 'pageId': readback_page,
            'selection': {'fileKey': 'fixturefile', 'page': {'id': readback_page}, 'nodes': [
                {'id': node, 'type': 'FRAME', 'name': 'Private Design label', 'x': 0, 'y': 0, 'width': 12, 'height': 34}
            ] if node else []},
        }
        if rows is not None:
            selection['selection']['nodes'] = rows
        control.result(self.workspace, {**payload, 'status': 'ok', 'readback_json': json.dumps(selection)})
        return request['id']

    def status(self, report):
        return next(row['status'] for row in report['targets'] if row['target'] == 'SCR-001')

    def test_complete_uses_the_actual_project_symbol_and_exact_selection(self):
        operation = self.read_selection(pin=self.pin)
        report, markdown = self.check_project('complete', [operation], expected=0)
        self.assertEqual(self.status(report), 'complete')
        self.assertEqual(report['targets'][0]['code']['line'], 3)
        self.assertEqual(report['targets'][0]['code']['symbol'], 'render')
        self.assertEqual(report['targets'][0]['figma']['type'], 'FRAME')
        self.assertIn('app/app.js#render', markdown)
        self.assertIn('node-id=13-4', markdown)
        self.assertNotIn('Private Design label', json.dumps(report) + markdown)

        latest = self.read_selection(pin=self.pin, node=None)
        report, _ = self.check_project('selection-removed', [latest, operation])
        self.assertEqual(self.status(report), 'missing-getter')

    def test_drift_and_unbound_targets_have_separate_statuses(self):
        operation = self.read_selection(pin='f' * 64)
        self.assertEqual(self.status(self.check_project('different-manifest', [operation])[0]), 'stale')
        operation = self.read_selection(pin=self.pin)
        source = self.source / 'app/app.js'
        source.write_text(source.read_text().replace('function render()', 'function renderUpdated()'))
        self.assertEqual(self.status(self.check_project('source-changed', [operation])[0]), 'stale')

        graph_path = self.source / 'graph.json'
        data = json.loads(graph_path.read_text())
        next(row for row in data['nodes'] if row['id'] == 'CODE-001')['source'] = 'app/app.js#referenceOnly'
        graph_path.write_text(json.dumps(data))
        with source.open('a') as stream:
            stream.write('\n// function referenceOnly() {}\n')
        report = self.init_project(self.directory / 'fake-symbol')
        self.assertEqual(self.status(report), 'missing-binding')

        bindings_path = self.source / 'bindings.json'
        bindings = json.loads(bindings_path.read_text())
        bindings['traceable_handoff']['targets']['SCR-002'] = None
        bindings_path.write_text(json.dumps(bindings))
        report = self.init_project(self.directory / 'missing-binding')
        self.assertEqual([row['status'] for row in report['targets']], ['missing-binding', 'missing-binding'])

    def test_unsigned_getter_relabelled_scope_and_rehashed_bytes_are_denied(self):
        operation = self.read_selection()
        self.assertEqual(self.status(self.check_project('legacy-unsigned', [operation])[0]), 'missing-getter')
        operation = self.read_selection(pin=self.pin, readback_page='12:2')
        self.assertEqual(self.status(self.check_project('foreign-page', [operation])[0]), 'missing-getter')
        operation = self.read_selection(pin=self.pin)
        directory = self.workspace / '.control'
        filename = operation + '.json'
        readback = directory / 'readbacks' / filename
        changed = readback.read_text().replace('"width": 12', '"width": 19').encode()
        readback.write_bytes(changed)
        report, _ = self.check_project('replaced-getter-bytes', [operation])
        self.assertIn('differs from the signed result bytes', report['errors'][0])
        changed_receipt = json.loads((directory / 'receipts' / filename).read_text())
        changed_receipt['handoff_readback_sha256'] = hashlib.sha256(changed).hexdigest()
        (directory / 'requests' / filename).write_text(json.dumps(changed_receipt))
        (directory / 'receipts' / filename).write_text(json.dumps(changed_receipt))
        report, _ = self.check_project('rehashed-getter', [operation])
        self.assertIn('No authenticated handoff receipt', report['errors'][0])

    def test_pinned_getter_requires_native_start_and_current_task(self):
        operation = self.read_selection(pin=self.pin)
        old_revision = self.prepared['revision']
        self.prepared = self.prepare('Replacement read', replace_expected=old_revision)
        self.assertNotEqual(self.prepared['revision'], old_revision)
        self.assertEqual(self.status(self.check_project('task-replaced', [operation])[0]), 'stale')
        with self.assertRaisesRegex(ValueError, 'requires the verified native start'):
            self.read_selection(pin=self.pin, native_started=False)

    def test_a_malformed_or_misplaced_native_row_is_not_accepted_as_proof(self):
        good = {'id': '13:4', 'type': 'FRAME', 'x': 0, 'y': 0, 'width': 12, 'height': 34}
        operations = [self.read_selection(pin=self.pin, rows=rows) for rows in ({}, [good, good], [{**good, 'width': -1}], [{**good, 'type': 'PAGE'}])]
        report, _markdown = self.check_project('malformed', ['x', *operations])
        self.assertEqual(self.status(report), 'missing-getter')
        self.assertEqual([error.split(': ', 1)[1] for error in report['errors']],
                         ['Exact control operation ID required', 'Native selection rows are malformed', *['Native selection has a malformed or duplicate node'] * 3])
        self.workspace = self.directory / 'nowhere'
        report, _markdown = self.check_project('no-workspace', [operations[0]])
        self.assertIn('Could not open signed Figma workspace', report['errors'][0])

    def test_each_unusable_binding_names_what_to_bind(self):
        graph_path = self.source / 'graph.json'
        data = json.loads(graph_path.read_text())
        manifest = json.loads(self.manifest.read_text())
        good = json.loads((self.source / 'bindings.json').read_text())['traceable_handoff']['targets']['SCR-001']
        figma = good['figma']

        def reason(binding, change=None, target='SCR-001'):
            graph = json.loads(json.dumps(data))
            if change:
                change(next(row for row in graph['nodes'] if row['id'] == good['code_node']))
            report = traceable_handoff.evaluate(graph, {'targets': {target: binding}}, graph_path, manifest, self.manifest.parent, {'inputs': manifest['inputs']}, None, ())
            return report['targets'][0]['status'], report['targets'][0]['reason']
        for expected, args in (
                ('graph code node', ({'figma': figma},)), ('file key, page ID, and node ID', ({**good, 'figma': {}},)), ('exact Figma scene node ID', ({**good, 'figma': {**figma, 'node_id': 'home'}},)),
                ('implemented by edge', ({**good, 'code_node': 'SCR-001'},)), ('implemented by edge', (good, None, 'SCR-404')), ('must end with an exact #symbol', (good, lambda node: node.update(source='app/app.js'))),
                ('unavailable within the project', (good, lambda node: node.update(source='app/none.js#render')))):
            with self.subTest(expected):
                status, text = reason(*args)
                self.assertEqual((status, expected in text), ('missing-binding', True), text)
        (self.source / 'app/app.js').unlink()
        self.assertEqual(reason(good), ('stale', 'Pinned source file is unavailable'))
        for declaration in ({}, {'targets': {'': good}}):
            self.assertIn('at least one graph target', traceable_handoff.evaluate(data, declaration, graph_path, manifest, self.manifest.parent, {'inputs': manifest['inputs']}, None, ())['errors'][0])

    def test_a_symbol_is_found_only_as_one_top_level_declaration(self):
        for name, source, symbol, line in (('a.py', b'import os\n\nclass Card:\n    def render(self): pass\n', 'Card', 3), ('a.py', b'async def load(): pass\n', 'load', 1), ('a.mjs', b'\nexport function render() {}\n', 'render', 2)):
            self.assertEqual(traceable_handoff.source_line(Path(name), source, symbol), line)
        for name, source, message in (('a.py', b'class Card:\n    def render(self): pass\n', 'one top-level declaration'), ('a.js', b'function (', 'could not be parsed'), ('a.css', b'.render {}', 'requires JavaScript or Python')):
            with self.subTest(name), self.assertRaisesRegex(ValueError, message):
                traceable_handoff.source_line(Path(name), source, 'render')
        with mock.patch('subprocess.run', side_effect=subprocess.TimeoutExpired('node', 10)), self.assertRaises(TimeoutError):
            traceable_handoff.source_line(Path('a.js'), b'', 'render')

    def test_changed_queued_manifest_never_dispatches(self):
        request = control.enqueue(self.workspace, 'design', 'selection-info', 'fixturefile', '12:1',
                                  self.prepared['revision'], 20, handoff_manifest_sha256=self.pin)
        request['handoff_manifest_sha256'] = 'f' * 64
        request_path = self.workspace / '.control/requests' / (request['id'] + '.json')
        request_path.write_bytes(workspace.encode(request))
        runtime = workspace.current(self.workspace)['runtime']
        poll = control.poll(self.workspace, {'session_id': 'synthetic-design', 'file_key': 'fixturefile',
                                             'page_id': '12:1', 'runtime': runtime})
        self.assertIsNone(poll['operation'])
        self.assertEqual(control.status(self.workspace, request['id'])['state'], 'error')
