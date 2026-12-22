import hashlib
import http.client
import json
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
AUDIENCES = ('user', 'dev')
def load_locales():
    config = (SITE / 'docusaurus.config.js').read_text(encoding='utf-8')
    default_match = re.search(r"defaultLocale:\s*'([^']+)'", config)
    locales_match = re.search(r'locales:\s*\[([^\]]+)\]', config)
    if not default_match or not locales_match:
        raise AssertionError('Could not read i18n locales from docs/site/docusaurus.config.js')
    default_locale = default_match.group(1)
    locale_list = re.findall(r"'([^']+)'", locales_match.group(1))
    return {locale: ('' if locale == default_locale else f'{locale}/') for locale in locale_list}


LOCALES = load_locales()
INDEX_LINK = re.compile(r'^- \[(?:\\.|[^\]])+\]\(([^)\s]+)\)', re.MULTILINE)
HEADING_ID = re.compile(r'<h[2-6][^>]*\bid="([^"]+)"')


class DocsBundleTests(unittest.TestCase):
    def test_build_check_rejects_incomplete_documentation(self):
        cases = (
            ('library/docs-site/ja/user/quickstart/index.html', 'quickstart'),
            ('library/docs-site/ja/user/quickstart.md', 'quickstart'),
            ('library/docs-site/ja/search/index.html', 'search'),
            ('docs/site/i18n/ja/docusaurus-plugin-content-docs/current/user/quickstart.md',
             'quickstart'),
        )
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            for path in ('docs/site/docs', 'docs/site/i18n', 'docs/site/static/fonts',
                         'library/docs-site'):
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

            index = fixture / 'library/docs-site/ja/llms.txt'
            original = index.read_text(encoding='utf-8')
            index.write_text('\n'.join(line for line in original.splitlines()
                                      if '/ja/user/quickstart.md' not in line), encoding='utf-8')
            result = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertNotEqual(0, result.returncode)
            self.assertIn('/ja/user/quickstart.md', result.stderr)

            for href in ('/ja/user/missing.md', '/user/quickstart.md'):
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
                    for locale, prefix in LOCALES.items():
                        routes = {'/', '/search/', '/llms.txt', '/llms-full.txt'}
                        sources = SITE / 'docs' if locale == 'ko' else (
                            SITE / 'i18n' / locale / 'docusaurus-plugin-content-docs' / 'current')
                        for source in (SITE / 'docs').rglob('*.md*'):
                            translation = sources / source.relative_to(SITE / 'docs')
                            slug = re.search(r'^slug: (/.+)$',
                                             translation.read_text(encoding='utf-8'), re.MULTILINE)
                            self.assertIsNotNone(slug, translation)
                            routes.update((slug[1] + '/', slug[1] + '.md'))
                        expected = {'/' + prefix + route.lstrip('/') for route in routes}
                        index = (BUNDLE / prefix / 'llms.txt').read_text(encoding='utf-8')
                        expected.update(INDEX_LINK.findall(index))
                        for route in sorted(expected):
                            with self.subTest(route=route):
                                target = BUNDLE / unquote(urlsplit(route).path).lstrip('/')
                                if urlsplit(route).path.endswith('/'):
                                    target /= 'index.html'
                                connection.request('GET', route)
                                response = connection.getresponse()
                                contents = response.read()
                                self.assertEqual(200, response.status)
                                self.assertEqual(target.read_bytes(), contents)
                                if target.suffix == '.html':
                                    self.assertRegex(contents.decode('utf-8'),
                                                     rf'<html\b[^>]*\blang="{locale}"')
                finally:
                    connection.close()
            finally:
                process.terminate()
                process.wait(timeout=5)

    def test_localized_pages_and_llm_text(self):
        for locale, prefix in LOCALES.items():
            with self.subTest(locale=locale):
                for relative in ('', *(f'{audience}/' for audience in AUDIENCES)):
                    page = BUNDLE / prefix / relative / 'index.html'
                    self.assertRegex(page.read_text(encoding='utf-8'), rf'<html\b[^>]*\blang="{locale}"')

                index = (BUNDLE / prefix / 'llms.txt').read_text(encoding='utf-8')
                full_text = (BUNDLE / prefix / 'llms-full.txt').read_text(encoding='utf-8')
                self.assertGreater(len(full_text), len(index))
                self.assertNotRegex(full_text, r'https?://127\.0\.0\.1/')

                pages = set()
                for href in INDEX_LINK.findall(index):
                    url = urlsplit(href)
                    self.assertEqual((url.scheme, url.netloc), ('', ''), href)
                    path = unquote(url.path)
                    self.assertTrue(path.startswith('/' + prefix), href)
                    target = BUNDLE / path.lstrip('/')
                    if path.endswith('/'):
                        target /= 'index.html'
                    self.assertTrue(target.is_file(), href)
                    self.assertTrue(target.resolve().is_relative_to(BUNDLE), href)
                    pages.add(path[1:].removesuffix('.md').rstrip('/'))

                for audience in AUDIENCES:
                    self.assertIn(prefix + audience, pages)
                    docs = SITE / 'docs' if locale == 'ko' else (
                        SITE / 'i18n' / locale / 'docusaurus-plugin-content-docs' / 'current')
                    source = (docs / audience / 'index.md').read_text(encoding='utf-8')
                    title = re.search(r'^title: (.+)$', source, re.MULTILINE).group(1)
                    self.assertIn(title, index)
                    self.assertIn(title, full_text)

    def test_packaged_repository_links_match_newest_release(self):
        # The bundle links to release tags; a fork may give its own package any other version.
        version = re.search(r'^## (\S+) ·', (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8'), re.MULTILINE).group(1)
        blob = 'https://github.com/jonsoku-dev/figma-flow/blob/'
        for prefix in LOCALES.values():
            for path in (BUNDLE / prefix / 'dev/architecture/index.html',
                         BUNDLE / prefix / 'dev/architecture.md',
                         BUNDLE / prefix / 'llms-full.txt'):
                with self.subTest(path=path):
                    text = path.read_text(encoding='utf-8')
                    self.assertNotIn(blob + 'main/', text)
                    self.assertIn(blob + 'v' + version + '/', text)
            quickstart = (BUNDLE / prefix / 'user/quickstart.md').read_text(encoding='utf-8')
            self.assertIn('https://github.com/jonsoku-dev/figma-flow/releases)', quickstart)
            self.assertIn(f'`v{version}`', quickstart)
            self.assertNotIn('{{PLUGIN_VERSION}}', quickstart)
            quickstart_html = (BUNDLE / prefix / 'user/quickstart/index.html').read_text(encoding='utf-8')
            self.assertIn(f'<code>v{version}</code>', quickstart_html)
            self.assertNotIn('{{PLUGIN_VERSION}}', quickstart_html)

    def test_heading_anchor_parity_and_no_raw_id_syntax(self):
        self.assertIn('ko', LOCALES)
        self.assertIn('ja', LOCALES)
        source_files = sorted(
            path.relative_to(SITE / 'docs') for path in (SITE / 'docs').rglob('*.md*')
        )
        slugs = []
        for source in source_files:
            text = (SITE / 'docs' / source).read_text(encoding='utf-8')
            slug = re.search(r'^slug: (/[^\s]+)$', text, re.MULTILINE)
            self.assertIsNotNone(slug, source)
            slugs.append(slug[1].lstrip('/'))

        for slug in slugs:
            heading_ids = {}
            for locale, prefix in LOCALES.items():
                html_path = BUNDLE / prefix / slug / 'index.html'
                md_path = BUNDLE / prefix / f'{slug}.md'
                html_text = html_path.read_text(encoding='utf-8')
                md_text = md_path.read_text(encoding='utf-8')
                self.assertNotIn('{#', html_text, f'Raw heading id leaked into {html_path}')
                self.assertNotIn('{#', md_text, f'Raw heading id leaked into {md_path}')
                heading_ids[locale] = HEADING_ID.findall(html_text)
            with self.subTest(slug=slug):
                expected = heading_ids['ko']
                for locale, actual in heading_ids.items():
                    self.assertEqual(expected, actual, f'{slug}: {locale} heading ids differ from ko')

        for locale, prefix in LOCALES.items():
            full_text = (BUNDLE / prefix / 'llms-full.txt').read_text(encoding='utf-8')
            self.assertNotIn('{#', full_text, f'Raw heading id leaked into {locale} llms-full.txt')

    def test_bundle_contains_regular_files_and_original_fonts(self):
        self.assertFalse(BUNDLE.is_symlink())
        for path in BUNDLE.rglob('*'):
            self.assertFalse(path.is_symlink(), path)
            self.assertTrue(path.is_file() or path.is_dir(), path)

        sources = SITE / 'static' / 'fonts'
        shipped = BUNDLE / 'fonts'
        for name in ('OFL.txt', 'SOURCES.txt'):
            self.assertEqual((sources / name).read_bytes(), (shipped / name).read_bytes())
        pins = dict(re.findall(r'^[47]00\s+(\S+\.woff2)\s+([a-f0-9]{64})$',
                               (sources / 'SOURCES.txt').read_text(encoding='utf-8'), re.MULTILINE))
        self.assertEqual(set(pins), {
            'LINESeedKR-Rg.woff2', 'LINESeedKR-Bd.woff2',
            'LINESeedJP-Regular.woff2', 'LINESeedJP-Bold.woff2',
        })
        self.assertEqual(set(BUNDLE.rglob('*.woff2')), {shipped / name for name in pins})
        self.assertFalse((BUNDLE / 'ja' / 'fonts').exists())
        for prefix in LOCALES.values():
            stylesheets = (BUNDLE / prefix / 'assets' / 'css').glob('*.css')
            css = '\n'.join(path.read_text(encoding='utf-8') for path in stylesheets)
            references = set(re.findall(r'url\(["\']?([^)"\']+)', css))
            self.assertEqual({path for path in references if path.endswith('.woff2')},
                             {f'/fonts/{name}' for name in pins})
        for name, digest in pins.items():
            with self.subTest(font=name):
                original = (sources / name).read_bytes()
                self.assertEqual(hashlib.sha256(original).hexdigest(), digest)
                self.assertEqual((shipped / name).read_bytes(), original)


if __name__ == '__main__':
    unittest.main()
