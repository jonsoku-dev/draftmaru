"""Regression checks for the owned production workspace URL scan and serve snapshot boundaries."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import http.client
from io import StringIO
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'examples' / 'owned-production-workspace'
sys.path.insert(0, str(ROOT / 'tools'))

import owned_production_workspace as workspace  # noqa: E402


def copy_fixture(test):
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    base = Path(tmp.name)
    root = base / 'examples' / 'owned-production-workspace'
    shutil.copytree(FIXTURE, root, ignore=shutil.ignore_patterns('.DS_Store', '__pycache__'))
    return base, root


def repin(root, rel):
    manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
    for entry in manifest['files']:
        if entry['path'] == rel:
            entry['sha256'] = hashlib.sha256((root / rel).read_bytes()).hexdigest()
    (root / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')


def problems_after(root):
    try:
        workspace.verify(root)
    except workspace.WorkspaceError as error:
        return error.problems
    return []


class SchemeRelativeUrlTest(unittest.TestCase):
    def test_rejects_scheme_relative_and_escaped_external_urls(self):
        cases = (
            ('graph.json', lambda text: text.replace('"Design handoff operations"', '"See //cdn.example.test/asset.js"')),
            ('renderer.js', lambda text: text + 'location.assign("//cdn.example.test/x");\n'),
            ('graph.json', lambda text: text.replace('"Design handoff operations"', '"See https:\\/\\/cdn.example.test\\/kit"')),
            ('graph.json', lambda text: text.replace('"Design handoff operations"', '"See \\/\\/cdn.example.test\\/kit"')),
        )
        for rel, change in cases:
            with self.subTest(rel=rel, change=change):
                _, root = copy_fixture(self)
                path = root / rel
                changed = change(path.read_text(encoding='utf-8'))
                self.assertNotEqual(changed, path.read_text(encoding='utf-8'))
                path.write_text(changed, encoding='utf-8')
                repin(root, rel)
                problems = problems_after(root)
                self.assertTrue(any('external URL' in problem and rel in problem for problem in problems),
                                f'scheme-relative or escaped external URL accepted in {rel}: {problems}')

    def test_keeps_namespace_loopback_query_and_relative_references(self):
        self.assertEqual(problems_after(FIXTURE), [])
        for text in (
            '<svg xmlns="http://www.w3.org/2000/svg"/>',
            '{"svg": "<svg xmlns=\\"http://www.w3.org/2000/svg\\">"}',
            '"http://127.0.0.1:8893/index.html#/review?package=pkg-field-input"',
            '"http://localhost:8893/index.html?view=1"',
            '"//127.0.0.1:8893/index.html"',
            "fetch('./graph.json'); href: '#/queue/empty?package=pkg-selection'",
            "const ROUTE = /^#\\/([a-z-]+)(?:\\/([a-z-]+))?$/;",
            '// a line comment about the renderer\nconst x = 1; // trailing comment',
            'media/queue-empty.svg ../../LICENSE',
        ):
            with self.subTest(text=text):
                self.assertEqual(workspace.scan_text('sample.js', text), [])


class RefusalTest(unittest.TestCase):
    """Every rule of the manifest, the approved bytes and the graph names what broke it."""

    def assertProblem(self, root, message):
        problems = problems_after(root)
        self.assertTrue(any(message in problem for problem in problems), f'{message!r} not in {problems}')

    def test_each_manifest_rule_names_the_field(self):
        _, root = copy_fixture(self)
        path = root / 'manifest.json'
        original = json.loads(path.read_text(encoding='utf-8'))
        entry = original['files'][0]
        for change, message in (
                ({'files': []}, 'files must be a nonempty list'), ({'files': ['graph.json']}, 'files[0] must be an object'), ({'files': [{**entry, 'path': None}]}, 'path must be a nonempty string'),
                ({'files': [entry, entry]}, 'files[1]: duplicate or self-referencing path graph.json'), ({'files': [{**entry, 'license': 'GPL'}]}, "files[0].license must be 'MIT'"), ({'files': [{**entry, 'role': ''}]}, 'files[0].role is required'),
                ({'files': [{**entry, 'sha256': 'ABC'}]}, 'files[0].sha256 must be 64'), ({'files': [{**entry, 'serve': 1}]}, 'files[0].serve must be a boolean'), ({'files': [{**entry, 'media_type': 'text/plain'}]}, 'files[0].media_type does not match'),
                ({'ownership': 'MIT'}, 'repository MIT LICENSE'), ({'private_generated_outputs': {'a': 1}}, 'must list the untracked runtime outputs'), ({'schema': 'other'}, 'manifest schema must be'), ({'ownership': {**original['ownership'], 'license': 'GPL'}}, 'repository MIT LICENSE'), ({'ownership': {**original['ownership'], 'authored_in_repo': 1}}, 'authored_in_repo must be true'),
                ({'ownership': {**original['ownership'], 'third_party_sources': ['kit']}}, 'third_party_sources must be empty'), ({'ownership': {**original['ownership'], 'external_font_requests': 1}}, 'external_font_requests must be 0'), ({'artifact_layers': {}}, 'artifact_layers must be exactly'),
                ({'private_generated_outputs': []}, 'must list the untracked runtime outputs'), ({'private_generated_outputs': [{**original['private_generated_outputs'][0], 'git_tracked': True}]}, 'private_generated_outputs[0] must be private'),
                ({'private_generated_outputs': ['receipt.json']}, 'private_generated_outputs[0] must be private'), ({'id': 'other'}, 'manifest id must equal the graph id'), ({'canonical_graph': 'missing.json'}, 'is not an approved readable file')):
            with self.subTest(message=message):
                path.write_text(json.dumps({**original, **change}), encoding='utf-8')
                self.assertProblem(root, message)

    def test_unreadable_manifest_and_root_are_refused(self):
        base, root = copy_fixture(self)
        path = root / 'manifest.json'
        for content, message in ((b'{', 'is not JSON'), (b'\xff', 'is not JSON'), (b'[]', 'must hold a JSON object')):
            path.write_bytes(content)
            self.assertProblem(root, message)
        path.unlink()
        self.assertProblem(root, 'must be a regular file')
        (base / 'linked').symlink_to(root, target_is_directory=True)
        self.assertProblem(base / 'linked', 'fixture root must be a real directory')

    def test_approved_paths_must_hold_bounded_regular_text(self):
        for rel, change, message in (
                ('styles.css', lambda path: path.unlink(), 'approved file missing: styles.css'), ('styles.css', lambda path: (path.unlink(), path.mkdir()), 'not a regular file: styles.css'),
                ('styles.css', lambda path: path.write_bytes(b' ' * (workspace.MAX_BYTES + 1)), 'file exceeds'), ('styles.css', lambda path: path.write_bytes(b'\xff'), 'not UTF-8 text: styles.css'),
                ('graph.json', lambda path: path.write_bytes(b'{'), 'canonical graph is not JSON'), ('graph.json', lambda path: path.write_bytes(b'{"id": 1, "id": 2}'), 'canonical graph is not JSON'), ('graph.json', lambda path: path.write_bytes(b'[]'), 'canonical graph must hold a JSON object'),
                ('graph.json', lambda path: path.write_bytes(b'{"id": "owned-production-workspace"}'), 'graph: ')):
            with self.subTest(message=message):
                _, root = copy_fixture(self)
                change(root / rel)
                if (root / rel).is_file():
                    repin(root, rel)
                self.assertProblem(root, message)
        with self.assertRaises(workspace.WorkspaceError) as refused:
            workspace.read_approved(FIXTURE, '../LICENSE', '0' * 64)
        self.assertEqual(refused.exception.status, 404)

    def test_each_graph_rule_names_the_node(self):
        def edit(identity, **values):
            return lambda graph: next(node for node in graph['nodes'] if node['id'] == identity).update(values)

        for change, message in (
                (edit('CMP-DATA-TABLE', layer='other'), 'CMP-DATA-TABLE has no declared layer'), (edit('CMP-DATA-TABLE', layer='generated-private-output'), 'CMP-DATA-TABLE in the private layer must be a planned figma node'), (edit('CMP-DATA-TABLE', source='notes.md#x'), 'source is not a manifest path: notes.md#x'),
                (edit('STATE-QUEUE-EMPTY', initial=True), 'SCR-OPS-QUEUE needs exactly one initial state'), (edit('STATE-QUEUE-EMPTY', route='ready'), 'SCR-OPS-QUEUE state routes must be unique'),
                (lambda graph: graph['workspace']['tokens'].update(accent='red'), 'token accent must be a lowercase sRGB hex color'), (lambda graph: graph['workspace']['empty_media'].update(asset='README.md'), 'graph media is not an approved served manifest asset: README.md')):
            with self.subTest(message=message):
                _, root = copy_fixture(self)
                graph = json.loads((root / 'graph.json').read_text(encoding='utf-8'))
                change(graph)
                (root / 'graph.json').write_text(json.dumps(graph), encoding='utf-8')
                repin(root, 'graph.json')
                self.assertProblem(root, message)

    def test_only_web_loopback_authorities_are_allowed(self):
        for text in ('"ftp://localhost/x"', '"http://localhost:port/x"', '"http://[::1/x"', '"http://user@127.0.0.1/x"'):
            self.assertTrue(any('external URL' in problem for problem in workspace.scan_text('index.html', text)), text)
        self.assertEqual(workspace.scan_text('index.html', 'a "//" b'), [])
        self.assertEqual(workspace.scan_text('data.json', '{broken'), [])

    def test_finder_files_are_ignored_and_other_files_are_not(self):
        _, root = copy_fixture(self)
        (root / '.DS_Store').write_bytes(b'\0')
        self.assertEqual(problems_after(root), [])
        (root / 'media/new.svg').write_text('<svg/>', encoding='utf-8')
        self.assertEqual(problems_after(root), ['undeclared file: media/new.svg'])


class CommandTest(unittest.TestCase):
    def run_main(self, *arguments):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = workspace.main([str(value) for value in arguments])
        return code, output.getvalue(), errors.getvalue()

    def test_serve_reports_its_address_until_it_is_stopped(self):
        seen = []

        def stop(server):
            seen.append(server)
            raise KeyboardInterrupt

        with patch.object(workspace.ThreadingHTTPServer, 'serve_forever', autospec=True, side_effect=stop):
            code, output, _ = self.run_main('serve', '--port', '0')
        self.assertEqual(code, 0)
        self.assertRegex(output, r'^Serving \d+ approved files at http://127\.0\.0\.1:\d+/\n$')
        self.assertEqual(seen[0].socket.fileno(), -1)

    def test_failures_are_messages(self):
        base, root = copy_fixture(self)
        (root / 'styles.css').write_text('a{}', encoding='utf-8')
        code, output, errors = self.run_main('verify', '--root', root)
        self.assertEqual((code, output), (1, ''))
        self.assertIn('owned-production-workspace: digest drift for styles.css', errors)
        code, _, errors = self.run_main('verify', '--receipt', base / 'missing/receipt.json')
        self.assertEqual(code, 1)
        self.assertIn('No such file', errors)

    def test_head_answers_without_a_body(self):
        server, _ = workspace.make_server(FIXTURE, '127.0.0.1', 0)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=5)
        self.addCleanup(connection.close)
        with redirect_stderr(StringIO()):
            connection.request('HEAD', '/index.html')
            response = connection.getresponse()
        self.assertEqual((response.status, response.read()), (200, b''))
        self.assertEqual(int(response.getheader('Content-Length')), (FIXTURE / 'index.html').stat().st_size)


class ServeSnapshotTest(unittest.TestCase):
    def test_serves_the_manifest_snapshot_that_verify_approved(self):
        base, root = copy_fixture(self)
        original = workspace._read_manifest
        calls = []

        def unreviewed_write():
            if 'written' in calls:
                return
            calls.append('written')
            manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
            with (root / 'styles.css').open('a', encoding='utf-8') as handle:
                handle.write('.unreviewed { display: none; }\n')
            for entry in manifest['files']:
                if entry['path'] == 'README.md':
                    entry['serve'] = True
                if entry['path'] == 'styles.css':
                    entry['sha256'] = hashlib.sha256((root / 'styles.css').read_bytes()).hexdigest()
            (root / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')

        def read_after_verification(path):
            calls.append('read')
            if calls.count('read') > 1:
                unreviewed_write()
            return original(path)

        workspace._read_manifest = read_after_verification
        self.addCleanup(setattr, workspace, '_read_manifest', original)
        server, receipt = workspace.make_server(root, '127.0.0.1', 0, base / 'served.jsonl')
        unreviewed_write()
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def status(path):
            connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=5)
            try:
                connection.request('GET', path)
                response = connection.getresponse()
                response.read()
                return response.status
            finally:
                connection.close()

        served = {item['path'] for item in receipt['inputs']['files'] if item['serve']}
        self.assertNotIn('README.md', served)
        self.assertEqual(status('/index.html'), 200)
        self.assertEqual(status('/README.md'), 404, 'serve must use the verified manifest snapshot')
        self.assertEqual(status('/styles.css'), 409, 'serve must keep the verified digest for styles.css')


if __name__ == '__main__':
    unittest.main()
