import http.client
import os
from pathlib import Path
from queue import SimpleQueue
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from urllib.parse import urlsplit


SOURCE = Path(__file__).resolve().parents[1]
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

    @staticmethod
    def request(port, route, method='GET', headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
        try:
            connection.request(method, route, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read().decode('utf-8')
        finally:
            connection.close()
