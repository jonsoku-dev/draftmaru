"""Run the public CLI against a private workspace and its real loopback server."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_figma_control as fixtures
from metrics_hub_cleanup import close_metrics_hub


class RunRejectionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ControlTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.start_server()
        self.fixture.claim()

    def run_cli(self, *extra):
        return fixtures.run_fixture_cli(*self.fixture.run_args('--no-wait', *extra))

    def reject(self, *extra):
        close_metrics_hub(self.fixture.root)
        before = self.fixture.snapshot()
        result = self.run_cli(*extra)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, '')
        self.assertEqual(self.fixture.snapshot(), before)
        for private in (str(self.fixture.root), fixtures.control.config(self.fixture.root)['token'],
                        'fixturefile', self.fixture.prepared['revision']):
            self.assertNotIn(private, result.stderr)
        return result.stderr

    def test_busy_file_offers_scoped_status(self):
        first = self.run_cli()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(json.loads(first.stdout)['state'], 'pending')
        self.assertEqual(first.stderr, '')
        message = self.reject()
        self.assertIn('already active', message, 'busy file must identify the active operation')
        self.assertIn('status --workspace', message)
        self.assertIn('--file-key', message)

    def test_stale_write_offers_revision_lookup(self):
        message = self.reject('--operation', 'apply', '--expected-revision', 'f' * 64)
        self.assertIn('figma_workspace.py list', message)
        self.assertIn('--expected-revision', message)

    def test_uncertain_write_requires_readback(self):
        self.fixture.uncertain_mutation()
        message = self.reject('--operation', 'apply', '--key', 'mutation',
                              '--expected-revision', self.fixture.mutating['revision'])
        self.assertIn('uncertain', message)
        self.assertIn('read', message)
        self.assertIn('status --workspace', message)

    def test_a_wrong_argument_is_named(self):
        root, revision = str(self.fixture.root), self.fixture.prepared['revision']
        page = ('--file-key', 'fixturefile', '--page-id', '12:1')
        run = ('run', *page, '--key', 'discovery', '--expected-revision', revision, '--operation')
        for arguments, reason in (
                ((*run, 'select-node'), 'exact Design scene node ID'),
                ((*run, 'viewer-language', '--language', 'fr'), 'Unsupported viewer language'),
                ((*run, 'selection-info', '--inspect-node-id', '1:2'), 'Choose supported fields'),
                ((*run, 'read', '--node-id', '1:2'), 'Viewer flags do not match'),
                ((*run, 'read', '--timeout', '0.5'), 'Timeout must be between 1 and'),
                ((*run, 'read', '--fresh'), 'Fresh import is available only for import'),
                ((*run, 'apply'), 'not admitted for this task kind'),
                (('changes', *page, '--timeout', '90'), 'between 0 and 60 seconds'),
                (('changes', *page, '--cursor', '{private'), '--cursor'),
                (('profile', 'status'), '--request-id'),
                (('profile', 'set'), '--expected-context'),
                (('status', '--id', 'private'), 'Invalid operation ID'),
                (('setup-status', '--key', 'discovery'), '--expected-revision'),
                (('setup-status', '--key', 'discovery', '--expected-revision', 'private'), 'revision'),
                (('enable', '--port', '80'), 'port')):
            with self.subTest(arguments=[value for value in arguments if value != revision]):
                result = fixtures.run_fixture_cli(*arguments, '--workspace', root)
                self.assertEqual((result.returncode, result.stdout), (2, ''))
                self.assertIn(reason, result.stderr)
                self.assertNotIn('inspect private configuration', result.stderr)
                for private in (root, revision, 'fixturefile', 'private'):
                    self.assertNotIn(private, result.stderr)

    def test_unclassified_private_error_stays_redacted(self):
        path = self.fixture.root / 'active-private-path-marker'
        result = self.run_cli('--workspace', str(path))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, '')
        self.assertNotIn(str(path), result.stderr)
        self.assertIn('rejected', result.stderr)


if __name__ == '__main__':
    unittest.main()
