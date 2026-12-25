"""Run the public CLI against a private workspace and its real loopback server."""
import contextlib
import errno
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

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

    def test_ids_in_the_form_of_a_figma_address_name_the_expected_form(self):
        workspace, address = ('--workspace', str(self.fixture.root)), 'https://www.figma.com/design/fixturefile'
        page = ('--file-key', 'fixturefile', '--page-id', '12-1')
        for arguments in (('changes', *workspace, *page), ('first-read', *workspace, *page),
                          ('plan-run', *workspace, *page, '--kind', 'fast-read')):
            with self.subTest(command=arguments[0]):
                result = fixtures.run_fixture_cli(*arguments)
                self.assertEqual((result.returncode, result.stdout), (2, ''))
                self.assertIn('page ID required, such as 12:1', result.stderr)
        for command in (('status',), ('context',), ('profile', 'get')):
            with self.subTest(command=command):
                result = fixtures.run_fixture_cli(*command, *workspace, '--file-key', address)
                self.assertEqual((result.returncode, result.stdout), (2, ''))
                self.assertIn('file key required, not the whole address', result.stderr)
                self.assertNotIn(address, result.stderr)
        # An earlier release prepared such a task.
        with patch.object(fixtures.control, 'task', return_value={'kind': 'discover'}), self.assertRaisesRegex(
                fixtures.control.ControlDiagnostic, 'page ID required, such as 12:1'):
            fixtures.control.require_ready(self.fixture.root, 'discovery', 'read', 'fixturefile', '12-1', 'a' * 64)

    def test_a_mistake_in_the_first_setup_names_the_cause(self):
        control, root, folder = fixtures.control, self.fixture.root, self.fixture.directory
        empty, open_folder = folder / 'empty', folder / 'open'
        empty.mkdir(mode=0o700)
        open_folder.mkdir()
        (open_folder / 'identity.json').touch()
        open_folder.chmod(0o755)

        def reason(path, *arguments):
            result = fixtures.run_fixture_cli(*arguments, '--workspace', str(path))
            self.assertEqual((result.returncode, result.stdout), (2, ''))
            for private in (str(path), 'inspect private configuration'):
                self.assertNotIn(private, result.stderr)
            return result.stderr

        self.assertIn('No prepared task ran with this ID', reason(root, 'status', '--id', 'a' * 32))
        # The server of the fixture has the port, but not the lock of this workspace.
        port = control.config(root)['port']
        self.assertIn(f'cannot use port {port}: Address already in use', reason(root, 'serve'))
        (root / 'control.json').unlink()
        for command in ('serve', 'sessions', 'stop'):
            self.assertIn('Control is not enabled', reason(root, command))
        for command in (('serve',), ('sessions',), ('stop',), ('status',), ('enable', '--port', str(port))):
            for path, cause in ((folder / 'missing', 'does not exist'), (empty, 'no Draftmaru workspace'), (open_folder, 'chmod 700')):
                with self.subTest(command=command[0], path=path.name):
                    self.assertIn(cause, reason(path, *command))
        self.assertEqual(list(empty.iterdir()), [])

    def test_a_full_disk_is_named_instead_of_the_configuration(self):
        control, root = fixtures.control, str(self.fixture.root)
        server = self.fixture.start_server()
        self.fixture.enqueue()
        full = OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), root)
        with patch.object(control.private_io, 'atomic_write', side_effect=full):
            for main, arguments in ((fixtures.workspace.main, ['refresh']), (control.main, ['enable', '--port', '43777'])):
                stderr = io.StringIO()
                with self.subTest(command=arguments[0]), contextlib.redirect_stderr(stderr):
                    self.assertEqual(main([*arguments, '--workspace', root]), 2)
                    self.assertIn('No space left on device', stderr.getvalue())
                    self.assertNotIn(root, stderr.getvalue())
            code, reply = self.fixture.post_control(server, '/control/poll', {
                'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                'runtime': fixtures.workspace.current(self.fixture.root)['runtime']})
        self.assertEqual(code, 409)
        self.assertIn('No space left on device', reply['error'])

    def test_unclassified_private_error_stays_redacted(self):
        path = self.fixture.root / 'active-private-path-marker'
        result = self.run_cli('--workspace', str(path))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, '')
        self.assertNotIn(str(path), result.stderr)
        self.assertIn('rejected', result.stderr)


if __name__ == '__main__':
    unittest.main()
