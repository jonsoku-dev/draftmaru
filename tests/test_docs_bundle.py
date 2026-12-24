import http.client
from pathlib import Path
from queue import SimpleQueue
import re
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / 'library' / 'docs-site'
SITE = ROOT / 'docs' / 'site'
PAGES = sorted((SITE / 'docs').rglob('*.md*'))
INDEX_LINK = re.compile(r'^- \[(?:\\.|[^\]])+\]\(([^)\s]+)\)', re.MULTILINE)
HEADING_ID = re.compile(r'<h[2-6][^>]*\bid="([^"]+)"')
SOURCE_ID = re.compile(r'^#{2,6} .*\{#([\w-]+)\}$', re.MULTILINE)


def slug_of(source):
    return re.search(r'^slug: /(\S+)$', source.read_text(encoding='utf-8'), re.MULTILINE)[1]


class DocsBundleTests(unittest.TestCase):
    def test_cli_serves_every_documentation_route(self):
        command = [sys.executable, '-B', str(ROOT / 'tools/open_docs.py'), '--no-open']
        with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as process:
            try:
                ready = SimpleQueue()
                Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True).start()
                url = urlsplit(ready.get(timeout=5).strip())
                self.assertEqual(('http', '127.0.0.1', '/'), (url.scheme, url.hostname, url.path))
                connection = http.client.HTTPConnection(url.hostname, url.port, timeout=5)
                try:
                    routes = {'/', '/search/', '/llms.txt', '/llms-full.txt'}
                    for source in PAGES:
                        slug = '/' + slug_of(source)
                        routes.update((slug + '/', slug + '.md'))
                    routes.update(INDEX_LINK.findall((BUNDLE / 'llms.txt').read_text(encoding='utf-8')))
                    for route in sorted(routes):
                        with self.subTest(route=route):
                            target = BUNDLE / route.lstrip('/')
                            if route.endswith('/'):
                                target /= 'index.html'
                            connection.request('GET', route)
                            response = connection.getresponse()
                            contents = response.read()
                            self.assertEqual(200, response.status)
                            self.assertEqual(target.read_bytes(), contents)
                            if target.suffix == '.html':
                                self.assertRegex(contents.decode('utf-8'), r'<html\b[^>]*\blang="en"')
                finally:
                    connection.close()
            finally:
                process.terminate()
                process.wait(timeout=5)

    def test_llm_text_covers_every_page(self):
        index = (BUNDLE / 'llms.txt').read_text(encoding='utf-8')
        full_text = (BUNDLE / 'llms-full.txt').read_text(encoding='utf-8')
        self.assertGreater(len(full_text), len(index))
        self.assertNotRegex(full_text, r'https?://127\.0\.0\.1/')

        for href in INDEX_LINK.findall(index):
            url = urlsplit(href)
            self.assertEqual((url.scheme, url.netloc), ('', ''), href)
            target = BUNDLE / unquote(url.path).lstrip('/')
            self.assertTrue(target.is_file(), href)
            self.assertTrue(target.resolve().is_relative_to(BUNDLE), href)

        for source in PAGES:
            with self.subTest(source=source.name):
                title = re.search(r'^title: (.+)$', source.read_text(encoding='utf-8'), re.MULTILINE)[1]
                self.assertIn(f'/{slug_of(source)}.md', INDEX_LINK.findall(index))
                self.assertIn(title, index)
                self.assertIn(title, full_text)

if __name__ == '__main__':
    unittest.main()
