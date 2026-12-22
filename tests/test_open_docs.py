import contextlib
import http.client
import io
import os
from pathlib import Path
from queue import SimpleQueue
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit


SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / 'tools'))
import open_docs
PAGES = ('/', '/user/', '/dev/', '/ja/', '/ja/user/', '/ja/dev/')


class OpenDocsTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        root = Path(self.temp_dir.name) / 'installed plugin'
        launcher = root / 'tools' / 'open_docs.py'
        for path in ('tools/open_docs.py', 'tools/local_endpoint.py', 'tools/schema_ids.py',
                     'tools/relay_limits.py', 'tools/runtime_limits.py', 'library/schema-ids.json',
                     'library/runtime-limits.json', 'library/figma-profile/policy.json',
                     'library/figma-profile/read-limits.json'):
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SOURCE / path, target)
        self.command = [sys.executable, '-B', str(launcher)]
        self.docs = root / 'library' / 'docs-site'
        for route in PAGES:
            index = self.docs / route.lstrip('/') / 'index.html'
            index.parent.mkdir(parents=True, exist_ok=True)
            index.write_text(f'<h1>{route}</h1>', encoding='utf-8')

    def test_installed_site_serves_all_routes_and_only_bundled_files(self):
        (self.docs / 'llms.txt').write_text('사용자 문서', encoding='utf-8')
        (self.docs / 'ja' / 'llms-full.txt').write_text('開発者向け文書', encoding='utf-8')
        (self.docs / 'assets').mkdir()
        (self.docs / 'assets' / 'guide.css').write_text('h1 { margin: 0 }', encoding='utf-8')
        (self.docs.parent / 'outside.txt').write_text('outside', encoding='utf-8')
        blocked = ['/missing/', '/assets/', '/%2e%2e/outside.txt', '/%252e%252e/outside.txt',
                   '/..%5coutside.txt', '/tools/open_docs.py']
        if os.name != 'nt':
            (self.docs / 'outside.txt').symlink_to(self.docs.parent / 'outside.txt')
            blocked.append('/outside.txt')

        worker = """import runpy, socket, sys
from pathlib import Path
from unittest.mock import patch
script = Path(sys.argv[1])
sys.argv = sys.argv[1:]
sys.path.insert(0, str(script.parent))
with patch.object(socket, 'getfqdn', side_effect=RuntimeError('unexpected reverse lookup')):
    runpy.run_path(str(script), run_name='__main__')
"""
        argv = [*self.command[:-1], '-c', worker, self.command[-1],
                '--locale', 'ja', '--audience', 'dev', '--no-open']
        with subprocess.Popen(argv, cwd=self.temp_dir.name, stdout=subprocess.PIPE,
                              text=True) as process:
            try:
                ready = SimpleQueue()
                Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True).start()
                line = ready.get(timeout=5).strip()
                self.assertTrue(line, 'documentation must serve without reverse DNS')
                url = urlsplit(line)
                self.assertEqual(('http', '127.0.0.1', '/ja/dev/'), (url.scheme, url.hostname, url.path))
                with self.subTest('published pages and assets'):
                    for route in PAGES:
                        self.assertEqual((200, f'<h1>{route}</h1>'), self.request(url.port, route))
                    self.assertEqual((200, '사용자 문서'), self.request(url.port, '/llms.txt'))
                    self.assertEqual((200, '開発者向け文書'), self.request(url.port, '/ja/llms-full.txt'))
                    self.assertEqual((200, 'h1 { margin: 0 }'), self.request(url.port, '/assets/guide.css?v=1'))
                    self.assertEqual((200, ''), self.request(url.port, '/ja/dev/', method='HEAD'))
                for route in blocked:
                    with self.subTest(route=route):
                        self.assertEqual(404, self.request(url.port, route)[0])
                self.assertEqual(400, self.request(url.port, '/', headers={'Host': 'unrelated.test'})[0])
            finally:
                process.terminate()
                process.wait(timeout=5)

    def test_missing_route_in_other_locale_blocks_launch(self):
        (self.docs / 'ja' / 'dev' / 'index.html').unlink()
        result = subprocess.run([*self.command, '--locale', 'ko', '--no-open'], cwd=self.temp_dir.name,
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(1, result.returncode)
        self.assertEqual('', result.stdout)
        self.assertIn('Bundled documentation is incomplete at /ja/dev/', result.stderr)

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with (patch.object(open_docs, 'ROOT', self.docs.resolve()), patch.object(sys, 'argv', ['open_docs.py', *argv]),
              contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)):
            code = open_docs.main()
        return code, out.getvalue(), err.getvalue()

    def fake_browser(self, body):
        folder = Path(self.temp_dir.name) / 'bin'
        folder.mkdir()
        browser = folder / ('open' if sys.platform == 'darwin' else 'xdg-open')
        browser.write_text('#!/bin/sh\n' + body)
        browser.chmod(0o755)
        self.enterContext(patch.dict(os.environ, PATH=f'{folder}{os.pathsep}{os.environ["PATH"]}'))

    def test_only_plain_bundled_paths_resolve(self):
        root = self.docs.resolve()
        (root / '.hidden').write_text('secret')
        self.assertEqual(root / 'user/index.html', open_docs.bundled_file(root, '/user/?from=chat'))
        for path in ('user/', '*', '/a\\b', '/a:b', '/%25', '/%00', '/%ff', '//user/', '/.hidden', '/user/../dev/', '/user', '/none'):
            with self.subTest(path=path):
                self.assertIsNone(open_docs.bundled_file(root, path))

    @unittest.skipIf(os.name == 'nt', 'uses POSIX executables')
    def test_launch_prints_the_served_url_and_opens_it(self):
        opened = Path(self.temp_dir.name) / 'opened'
        self.fake_browser(f'printf %s "$1" > "{opened}"\n')
        started = []
        popen = subprocess.Popen

        def start(argv, **options):
            # Run the installed copy, so the served pages are the ones from this test.
            started.append(popen([*self.command, *argv[3:]], **options) if argv[0] == sys.executable else popen(argv, **options))
            return started[-1]
        # The first start of a new script can take macOS longer than the product waits.
        with patch.object(open_docs, 'START_TIMEOUT', 60), patch.object(open_docs.subprocess, 'Popen', side_effect=start):
            code, out, err = self.run_main('--locale', 'ja', '--audience', 'user')
        self.addCleanup(started[0].wait)
        self.addCleanup(started[0].kill)
        self.assertEqual((0, ''), (code, err))
        url = out.strip()
        self.assertEqual(url, opened.read_text())
        self.assertEqual((200, '<h1>/ja/user/</h1>'), self.request(urlsplit(url).port, urlsplit(url).path))

    @unittest.skipIf(os.name == 'nt', 'uses POSIX executables')
    def test_launch_failures_are_reported_and_leave_no_server(self):
        self.fake_browser('exit 3\n')
        popen = subprocess.Popen
        for body, timeout, message in (
                ('', 60, 'exited before it was ready'),
                ('import time; time.sleep(30)', 0.05, 'did not start in time'),
                ("print('http://127.0.0.1:9/')", 60, 'returned non-zero exit status 3')):
            children = []

            def start(argv, body=body, children=children, **options):
                command = [sys.executable, '-c', body] if argv[0] == sys.executable else argv
                children.append(popen(command, **options))
                return children[-1]
            with (self.subTest(message=message), patch.object(open_docs, 'START_TIMEOUT', timeout),
                  patch.object(open_docs.subprocess, 'Popen', side_effect=start)):
                code, _, err = self.run_main()
                self.assertEqual(1, code)
                self.assertIn(message, err)
                self.assertIsNotNone(children[0].wait(timeout=5))

    def test_incomplete_bundle_and_interrupt_exit_codes(self):
        with patch.object(open_docs, 'serve', side_effect=KeyboardInterrupt) as serve:
            self.assertEqual((0, '', ''), self.run_main('--no-open', '--locale', 'ja', '--audience', 'dev'))
        serve.assert_called_once_with('/ja/dev/')
        (self.docs / 'dev/index.html').unlink()
        code, out, err = self.run_main('--no-open')
        self.assertEqual((1, ''), (code, out))
        self.assertIn('Bundled documentation is incomplete at /dev/', err)

    @unittest.skipIf(os.name == 'nt' or os.geteuid() == 0, 'needs file permissions')
    def test_server_stops_when_idle_and_hides_unreadable_files(self):
        root = self.docs.resolve()
        (root / 'private.txt').write_text('x')
        (root / 'private.txt').chmod(0)
        printed = SimpleQueue()
        with (patch.object(open_docs, 'ROOT', root), patch.object(open_docs, 'IDLE_SECONDS', 0.6),
              patch('builtins.print', side_effect=lambda line, **_: printed.put(line))):
            thread = Thread(target=open_docs.serve, args=('/',), daemon=True)
            thread.start()
            port = urlsplit(printed.get(timeout=5)).port
            for hidden in ('/private.txt', '/missing/'):
                self.assertEqual(404, self.request(port, hidden)[0])
            self.assertEqual(400, self.request(port, '/', headers={'Host': 'other.test'})[0])
            self.assertEqual((200, ''), self.request(port, '/', method='HEAD'))
            self.assertEqual((200, '<h1>/</h1>'), self.request(port, '/'))
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())

    @staticmethod
    def request(port, route, method='GET', headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
        try:
            connection.request(method, route, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read().decode('utf-8')
        finally:
            connection.close()
