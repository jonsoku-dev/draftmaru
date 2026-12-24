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
    def test_build_check_rejects_incomplete_documentation(self):
        cases = (
            ('library/docs-site/user/quickstart/index.html', 'quickstart'),
            ('library/docs-site/user/quickstart.md', 'quickstart'),
            ('library/docs-site/search/index.html', 'search'),
        )
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            for path in ('docs/site/docs', 'library/docs-site'):
                shutil.copytree(ROOT / path, fixture / path)
            for path in ('docs/site/build.mjs', 'CHANGELOG.md', 'library/figma-profile/policy.json',
                         *(p.relative_to(ROOT) for p in SITE.glob('*.cjs'))):
                target = fixture / path
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / path, target)
            command = ['node', str(fixture / 'docs/site/build.mjs'), '--check']
            result = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(0, result.returncode, result.stderr)
            for relative, expected in cases:
                with self.subTest(missing=relative):
                    missing = fixture / relative
                    original = missing.read_bytes()
                    missing.unlink()
                    try:
                        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
                        self.assertNotEqual(0, result.returncode, relative)
                        self.assertIn(expected, result.stderr)
                    finally:
                        missing.write_bytes(original)

            index = fixture / 'library/docs-site/llms.txt'
            original = index.read_text(encoding='utf-8')
            index.write_text('\n'.join(line for line in original.splitlines()
                                      if '/user/quickstart.md' not in line), encoding='utf-8')
            result = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertNotEqual(0, result.returncode)
            self.assertIn('/user/quickstart.md', result.stderr)

            for href in ('/user/missing.md', 'https://example.com/user/quickstart.md'):
                with self.subTest(href=href):
                    index.write_text(f'{original}\n- [Invalid link]({href})\n', encoding='utf-8')
                    result = subprocess.run(command, capture_output=True, text=True, timeout=10)
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn(href.lstrip('/'), result.stderr)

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

    def test_documentation_is_english(self):
        cjk = re.compile(r'[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]')
        for path in (*PAGES, *(SITE / 'src').rglob('*.js*'), BUNDLE / 'llms.txt', BUNDLE / 'llms-full.txt'):
            with self.subTest(path=path.name):
                self.assertNotRegex(path.read_text(encoding='utf-8'), cjk)

    def test_packaged_repository_links_match_newest_release(self):
        # The bundle links to release tags; a fork may give its own package any other version.
        changelog = (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8')
        version = re.search(r'^## (\S+) ·', changelog, re.MULTILINE).group(1)
        unreleased = re.search(r'^## Unreleased$', changelog, re.MULTILINE)
        target, other = ('main', 'v' + version) if unreleased else ('v' + version, 'main')
        blob = 'https://github.com/jonsoku-dev/figma-flow/blob/'
        for name in ('dev/architecture/index.html', 'dev/architecture.md', 'llms-full.txt'):
            with self.subTest(path=name):
                text = (BUNDLE / name).read_text(encoding='utf-8')
                self.assertNotIn(blob + other + '/', text)
                self.assertIn(blob + target + '/', text)
        quickstart = (BUNDLE / 'user/quickstart.md').read_text(encoding='utf-8')
        self.assertIn('https://github.com/jonsoku-dev/figma-flow/releases)', quickstart)
        self.assertIn(f'describes v{version}', quickstart)
        self.assertNotIn('{{PLUGIN_VERSION}}', quickstart)
        quickstart_html = (BUNDLE / 'user/quickstart/index.html').read_text(encoding='utf-8')
        self.assertIn(f'describes v{version}', quickstart_html)
        self.assertNotIn('{{PLUGIN_VERSION}}', quickstart_html)

    def test_section_ids_are_built_and_no_raw_id_syntax_remains(self):
        for source in PAGES:
            slug = slug_of(source)
            with self.subTest(slug=slug):
                html_text = (BUNDLE / slug / 'index.html').read_text(encoding='utf-8')
                self.assertEqual(SOURCE_ID.findall(source.read_text(encoding='utf-8')), HEADING_ID.findall(html_text))
                self.assertNotIn('{#', html_text)
                self.assertNotIn('{#', (BUNDLE / f'{slug}.md').read_text(encoding='utf-8'))
        self.assertNotIn('{#', (BUNDLE / 'llms-full.txt').read_text(encoding='utf-8'))

    def test_bundle_contains_regular_files_and_no_fonts(self):
        self.assertFalse(BUNDLE.is_symlink())
        for path in BUNDLE.rglob('*'):
            self.assertFalse(path.is_symlink(), path)
            self.assertTrue(path.is_file() or path.is_dir(), path)
            self.assertNotIn(path.suffix, {'.woff', '.woff2', '.ttf', '.otf'}, path)
        css = '\n'.join(path.read_text(encoding='utf-8') for path in (BUNDLE / 'assets' / 'css').glob('*.css'))
        self.assertEqual({'system-ui'}, set(re.findall(r'--ifm-font-family-base:\s*([^,;}]+)', css)))
        self.assertNotIn('@font-face', css)

    def test_notices_name_the_copyright_holder(self):
        text = (BUNDLE / 'LICENSES.txt').read_text(encoding='utf-8')
        entries = {entry.split(' ', 1)[0]: entry for entry in text.split('\n' + '-' * 72 + '\n\n')}
        for name, holder in (('infima', 'Copyright (c) Facebook, Inc. and its affiliates.'),
                             ('isarray', 'Copyright (c) 2013 Julian Gruber'),
                             ('webpack', 'Copyright JS Foundation and other contributors')):
            with self.subTest(name=name):
                self.assertIn(holder, entries[name])
                self.assertIn('Permission is hereby granted', entries[name])
        self.assertNotIn('ships no licen', text)

    def test_a_package_without_a_license_file_needs_a_fixed_notice(self):
        script = 'process.stdout.write(require(process.argv[1]).licenseEntry(process.argv[2]))'
        with tempfile.TemporaryDirectory() as directory:
            def entry(name, license='"MIT"'):
                (Path(directory) / 'package.json').write_text(f'{{"name": "{name}", "version": "1.0.0", "license": {license}}}')
                return subprocess.run(['node', '-e', script, str(SITE / 'licenses-plugin.cjs'), directory],
                                      capture_output=True, text=True, timeout=10)
            self.assertIn('Copyright (c) Facebook, Inc.', entry('infima').stdout)
            for name, license, message in (('unknown', '"MIT"', 'unknown@1.0.0 has no license file'),
                                           ('toString', '"MIT"', 'toString@1.0.0 has no license file'),
                                           ('infima', 'null', 'No license declared by infima@1.0.0')):
                with self.subTest(name=name):
                    result = entry(name, license)
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn(message, result.stderr)
            (Path(directory) / 'LICENSE').write_text('Own text\n')
            self.assertEqual('unknown 1.0.0 (MIT)\n\nOwn text\n', entry('unknown').stdout)


if __name__ == '__main__':
    unittest.main()
