"""Restart a Design watcher after the graph committed and the web write failed."""
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests import test_graph_sync as graph_tests
import figma_follow
import graph_design_system


class LiveRecoveryRoundTripTests(unittest.TestCase):
    def setUp(self):
        fixture = graph_tests.GraphSyncTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        graph_tests.emit_web_module(fixture.path, fixture.web)
        pairing = fixture.directory / 'pairing.json'
        pairing.write_text(json.dumps(fixture.pairing))
        self.args = SimpleNamespace(inspect_task=None, read_task='verified-read', revision='pinned', apply_clean=True,
                                    graph=fixture.path, web_module=fixture.web, pairing=pairing)
        scope = {'file_key': 'file', 'page_id': 'page', 'generation': 'generation', 'session_id': 'session'}
        cursor = {'epoch': 'feed', 'seq': 1}
        self.batch = {'scope': scope, 'cursor': cursor, 'source_cursor': cursor,
                      'gap': None, 'status': 'available', 'offline': False,
                      'events': [{'scope': scope, 'type': 'PROPERTY_CHANGE', 'node_id': 'main.text',
                                  'properties': ['fontSize'], 'origin': 'unknown'}]}
        self.directory = fixture.directory / 'follower'
        self.event_dir = self.directory / figma_follow.digest((scope, cursor))
        self.event_dir.mkdir(mode=0o700, parents=True)
        self.directory.chmod(0o700)
        self.publication = self.event_dir / 'graph-apply'
        figma_follow.save(self.event_dir / 'apply-read.json',
                          {'operation_id': 'original-signed-read', 'state': 'preview'})
        original = graph_design_system._emit_web_module_locked

        def interrupted(path, target):
            if Path(target).resolve() == fixture.web.resolve():
                raise OSError('web file was not written')
            return original(path, target)

        with patch.object(graph_design_system, '_emit_web_module_locked', side_effect=interrupted):
            with self.assertRaisesRegex(RuntimeError, 'recover canonical files'):
                graph_tests.import_values(
                    fixture.path, fixture.pairing, fixture.changed('b/size/button', 24),
                    fixture.web, self.publication, apply=True,
                    expected_web_sha256=hashlib.sha256(fixture.web.read_bytes()).hexdigest(),
                )
        self.assertNotIn('24px', fixture.web.read_text())

    def test_resume_reports_original_accepted_publication(self):
        protected = (self.fixture.path.read_bytes(), self.args.pairing.read_bytes())
        with patch.object(figma_follow, 'read_operation', side_effect=ValueError('avoid a redundant native read')) as read:
            path = figma_follow.handle_batch(self.args, self.directory, None, self.batch)
        record = json.loads(path.read_bytes())['read']
        self.assertEqual(record['state'], 'applied', 'the interrupted accepted publication was not recovered')
        self.assertEqual(record['operation_id'], 'original-signed-read')
        self.assertTrue(record['applied'])
        self.assertFalse(record['pairing_advanced'])
        read.assert_not_called()
        self.assertIn('24px', self.fixture.web.read_text())
        self.assertTrue(json.loads((self.publication / 'import-report.json').read_bytes())['applied'])
        self.assertEqual((self.fixture.path.read_bytes(), self.args.pairing.read_bytes()), protected)

    def test_resume_retains_publication_conflict_for_review(self):
        self.fixture.web.write_bytes(b'newer web edit')
        with patch.object(figma_follow, 'read_operation') as read:
            with self.assertRaisesRegex(ValueError, 'Pending local publication needs recovery'):
                figma_follow.handle_batch(self.args, self.directory, None, self.batch)
        read.assert_not_called()
        self.assertEqual(self.fixture.web.read_bytes(), b'newer web edit')
        record = json.loads((self.event_dir / 'event.json').read_bytes())['read']
        self.assertEqual(record['state'], 'recovery-required')
        self.assertTrue(Path(record['recovery']).is_file())
        self.assertFalse(json.loads((self.publication / 'import-report.json').read_bytes())['applied'])


if __name__ == '__main__':
    unittest.main()
