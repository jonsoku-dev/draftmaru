"""State constants come from the product graph; hand-written names and unregistered consumers are refused."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import app_states

GRAPH = {'nodes': [{'type': 'state', 'id': 'search-empty', 'title': '결과 없음'}, {'type': 'state', 'id': 'paid', 'symbol': 'PAYMENT_DONE'}, {'type': 'screen', 'id': 's1'}]}


class AppStatesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.graph = self.root / 'graph.json'
        self.graph.write_text(json.dumps(GRAPH))

    def command(self, *args):
        stderr = io.StringIO()
        with mock.patch.object(sys, 'argv', ['app_states.py', '--graph', str(self.graph), *map(str, args)]), contextlib.redirect_stderr(stderr):
            try:
                app_states.main()
            except SystemExit as exc:
                return exc.code, stderr.getvalue()
        return 0, stderr.getvalue()

    def test_command_writes_checks_and_updates_its_own_export_only(self):
        out = self.root / 'src/states.cjs'
        self.assertEqual(self.command('--out', out, '--format', 'cjs', '--check'), (1, 'State export drift\n'))
        self.assertEqual(self.command('--out', out, '--format', 'cjs'), (0, ''))
        text = out.read_text()
        self.assertIn('const AppState = Object.freeze({"PAYMENT_DONE":"paid","SEARCH_EMPTY":"search-empty"})', text)
        self.assertIn('"search-empty":"결과 없음"', text)
        self.assertIn('module.exports = {AppState,AppStateLabel,STATE_GRAPH_SHA256}', text)
        self.assertEqual(self.command('--out', out, '--format', 'cjs', '--check'), (0, ''))
        self.assertEqual(self.command('--out', out, '--check'), (1, 'State export drift\n'))
        self.assertEqual(self.command('--out', out), (0, ''))
        self.assertIn('export const AppState', out.read_text())
        out.write_text('export const AppState = {};')
        self.assertEqual(self.command('--out', out), (1, 'Refuse to overwrite handwritten state definitions\n'))
        self.assertEqual(out.read_text(), 'export const AppState = {};')

    @unittest.skipUnless(os.name == 'posix', 'RLIMIT_FSIZE stands in for a full disk')
    def test_a_write_that_fails_keeps_the_earlier_export(self):
        import resource
        target = self.root / 'target.js'
        (self.root / 'link').symlink_to(self.root)
        self.assertEqual(self.command('--out', target), (0, ''))
        text = target.read_text()
        target.chmod(0o664)
        out = self.root / 'link/target.js'  # A project can be under a link.
        failed = subprocess.run([sys.executable, '-B', app_states.__file__, '--graph', self.graph, '--out', out, '--format', 'cjs'],
                                capture_output=True, preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0)))
        self.assertEqual(failed.returncode, 1)
        self.assertEqual(target.read_text(), text)
        self.assertEqual(self.command('--out', out, '--format', 'cjs'), (0, ''))
        self.assertIn('module.exports', target.read_text())
        self.assertEqual(target.stat().st_mode & 0o777, 0o664)
        self.assertEqual({path.name for path in self.root.iterdir()}, {'graph.json', 'target.js', 'link'})

    def test_graphs_without_unique_named_states_are_refused(self):
        def state(**values):
            return {'type': 'state', **values}
        for nodes, message in ((None, 'graph nodes required'), ([1], 'graph nodes required'), ([state()], 'nonempty string'),
                               ([state(id='a-b'), state(id='a_b')], 'unique'), ([state(id='a'), state(id='a', symbol='OTHER')], 'unique'),
                               ([state(id='a', symbol='lower case')], 'unique'), ([state(id='1st')], 'unique')):
            with self.subTest(nodes=nodes):
                self.graph.write_text(json.dumps({'nodes': nodes}))
                code, stderr = self.command('--out', self.root / 'out.js')
                self.assertEqual(code, 1)
                self.assertIn(message, stderr)
                self.assertFalse((self.root / 'out.js').exists())
        with self.assertRaisesRegex(ValueError, 'esm or cjs'):
            self.graph.write_text(json.dumps(GRAPH))
            app_states.render(self.graph, 'umd')

    def test_a_graph_without_states_passes_without_a_declaration(self):
        self.graph.write_text('{"nodes":[]}')
        report = app_states.validate(self.graph, None, self.root)
        self.assertEqual((report['passed'], report['scope']), (True, 'no-product-states-declared'))

    def test_each_wrong_declaration_names_its_problem(self):
        (self.root / 'states.js').write_text(app_states.render(self.graph))
        (self.root / 'app.js').write_text("import {AppState} from './states.js'; AppState.PAYMENT_DONE;")
        (self.root / 'plain.js').write_text('const paid = true;')
        exports = [{'path': 'states.js'}]
        for declaration, message in (
                (None, 'require app_state_ssot'), ({'exports': exports}, 'require app_state_ssot'),
                ({'exports': exports, 'consumers': [{'path': '../app.js', 'export': 'states.js'}]}, 'Invalid current state consumer'),
                ({'exports': exports, 'consumers': [{'path': 'app.js'}]}, 'registered canonical export'),
                ({'exports': exports, 'consumers': [{'path': 'plain.js', 'export': 'states.js'}]}, 'does not import/use'),
                ({'exports': exports, 'consumers': [{'path': 'gone.js', 'export': 'states.js'}]}, 'gone.js')):
            with self.subTest(message):
                report = app_states.validate(self.graph, declaration, self.root)
                self.assertFalse(report['passed'])
                self.assertIn(message, report['errors'][0])
        report = app_states.validate(self.graph, {'exports': exports, 'consumers': [{'path': 'app.js', 'export': 'states.js'}]}, self.root)
        self.assertEqual((report['passed'], report['errors'], len(report['consumers'])), (True, [], 1))


if __name__ == '__main__':
    unittest.main()
