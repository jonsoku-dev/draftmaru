import contextlib
import copy
import hashlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests import test_graph_sync as graph_tests
from graph_design_system import web_module_source


class RecoveryReceiptTests(unittest.TestCase):
    def setUp(self):
        self.fixture = graph_tests.GraphSyncTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        graph_tests.emit_web_module(self.fixture.path, self.fixture.web)
        self.output = self.fixture.directory / 'imported'
        self.journal = self.output / 'recovery.json'
        self.report = self.output / 'import-report.json'
        self.pairing = self.fixture.directory / 'pairing.json'
        self.pairing.write_text(json.dumps(self.fixture.pairing))
        self.edited = copy.deepcopy(self.fixture.focused)
        repair = next(field for group in self.edited['components'] if group['node_id'] == 'main'
                      for field in group['consumers'] if field['field'] == 'paddingLeft')
        repair.update(value=24, binding=None)

    def import_changes(self):
        fixture = self.fixture
        return graph_tests.import_values(fixture.path, fixture.pairing, self.edited, fixture.web,
                                         self.output, True, 'component')

    def interrupt_web(self):
        def fail_web(path, raw):
            if Path(path) == self.fixture.web:
                raise OSError('injected failure before updating the generated web module')
            return graph_tests._atomic_write(path, raw)

        with patch('graph_design_system._atomic_write', side_effect=fail_web):
            with self.assertRaisesRegex(RuntimeError, 'recover'):
                self.import_changes()
        report = json.loads(self.report.read_bytes())
        self.assertFalse(report['applied'])
        self.assertTrue(report['repair_bindings'])
        self.assertEqual(hashlib.sha256(self.fixture.path.read_bytes()).hexdigest(), report['graph_sha256_after'])

    def export_repair(self):
        fixture = self.fixture
        native = fixture.directory / 'readback.json'
        native.write_text(json.dumps(self.edited))
        output = fixture.directory / 'native-repair'
        errors = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
            result = graph_tests.main(['export', '--graph', str(fixture.path), '--pairing', str(self.pairing),
                                       '--native-readback', str(native), '--import-report', str(self.report),
                                       '--out', str(output), '--web-module', str(fixture.web)])
        return result, errors.getvalue(), output

    def test_recover_accepted_import_then_export_exact_native_repair(self):
        self.interrupt_web()
        pairing = self.pairing.read_bytes()
        fixture = self.fixture
        graph = fixture.path.read_bytes()
        original = json.loads(self.report.read_bytes())
        graph_tests.recover_projection(self.journal)
        result, error, output = self.export_repair()
        self.assertEqual(result, 0, error)
        report = json.loads(self.report.read_bytes())
        self.assertEqual(report, {**original, 'applied': True})
        plan = json.loads((output / 'native-plan.json').read_bytes())
        self.assertEqual(plan['repair_bindings'], report['repair_bindings'])
        self.assertEqual(plan['graph_sha256'], report['graph_sha256_after'])
        expected_web = web_module_source(graph_tests.resolve_design_system(graph_tests.load_graph(fixture.path)))
        self.assertEqual(fixture.web.read_bytes(), expected_web.encode('utf-8'))
        self.assertEqual(fixture.path.read_bytes(), graph)
        self.assertEqual(self.pairing.read_bytes(), pairing)
        artifacts = (self.report, self.journal, fixture.web)
        first = tuple((path.read_bytes(), path.stat().st_ino) for path in artifacts)
        graph_tests.recover_projection(self.journal)
        self.assertEqual(tuple((path.read_bytes(), path.stat().st_ino) for path in artifacts), first)
        self.assertEqual(json.loads(self.journal.read_bytes())['state'], 'complete')

    def test_recover_acceptance_does_not_authorize_changed_native_readback(self):
        self.interrupt_web()
        graph_tests.recover_projection(self.journal)
        self.edited['observed_at'] = '2026-12-03T00:00:00Z'
        result, error, output = self.export_repair()
        self.assertNotEqual(result, 0)
        self.assertIn('stale or unaccepted direct-node import report', error)
        self.assertFalse(output.exists())

    def test_convergent_writer_cannot_accept_a_rejected_import(self):
        fixture = self.fixture

        def competing_write(path, updates, expected_sha256, **kwargs):
            if kwargs.get('web_module') == fixture.web:
                graph_tests.update_graph_values(path, updates, expected_sha256)
            return graph_tests.update_graph_values(path, updates, expected_sha256, **kwargs)

        with patch('graph_sync.update_graph_values', side_effect=competing_write):
            with self.assertRaisesRegex(ValueError, 'stale graph'):
                self.import_changes()
        report = self.report.read_bytes()
        graph_tests.recover_projection(self.journal)
        self.assertEqual(self.report.read_bytes(), report)
        result, error, output = self.export_repair()
        self.assertNotEqual(result, 0)
        self.assertIn('unaccepted', error)
        self.assertFalse(output.exists())

    def test_legacy_journal_recovers_web_without_granting_native_repair(self):
        self.interrupt_web()
        new_journal = json.loads(self.journal.read_bytes())
        fields = ('graph_path', 'web_module', 'before_sha256', 'after_sha256', 'projection_path',
                  'projection_sha256', 'web_before_sha256', 'state')
        self.journal.write_text(json.dumps({field: new_journal[field] for field in fields}))
        report = self.report.read_bytes()
        graph_tests.recover_projection(self.journal)
        self.assertEqual(self.report.read_bytes(), report)
        self.assertIn('24px', self.fixture.web.read_text())

    def test_recovery_refuses_missing_or_modified_report_for_accepted_import(self):
        self.interrupt_web()
        original = self.report.read_bytes()
        modified = json.loads(original)
        modified['readback_sha256'] = '0' * 64
        protected = (self.fixture.path, self.fixture.web, self.journal, self.pairing)
        before = tuple(path.read_bytes() for path in protected)
        for label, report in [('missing', None), ('replacement', json.dumps(modified).encode()),
                              ('different bytes', original + b'\n')]:
            with self.subTest(label=label):
                if report is None:
                    self.report.unlink()
                else:
                    self.report.write_bytes(report)
                with self.assertRaisesRegex(ValueError, 'import report'):
                    graph_tests.recover_projection(self.journal)
                self.assertEqual(tuple(path.read_bytes() for path in protected), before)
                self.assertEqual(self.report.read_bytes() if self.report.exists() else None, report)


if __name__ == '__main__':
    unittest.main()
