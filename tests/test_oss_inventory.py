"""docs/oss-inventory.md names every declared library, vendored source and CI action with its current version."""
import contextlib
import csv
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
from pathlib import Path
import re
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from tools import oss_packages
from tools.oss_packages import NOTICES, PIP_FILES, notice_names, pip_names

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = (ROOT / 'docs' / 'oss-inventory.md').read_text(encoding='utf-8')
NPM_FILES = ('panel-ui/package.json', 'docs/site/package.json', 'library/figma-api/package.json')


def read_json(path):
    return json.loads((ROOT / path).read_text(encoding='utf-8'))


def npm_declared(value):
    for name, version in value.items():
        if isinstance(version, dict):
            yield from npm_declared(version)
        else:
            yield name, version.lstrip('^~')


def table_rows(name):
    return [line for line in INVENTORY.splitlines() if line.startswith(f'| {name} |')]


class OssInventoryTests(unittest.TestCase):
    def assert_listed(self, name, version, source):
        rows = table_rows(name)
        self.assertTrue(rows, f'{source}: add {name} to docs/oss-inventory.md')
        if version:
            self.assertTrue(any(version in row for row in rows),
                            f'{source}: docs/oss-inventory.md does not list {name} {version}')

    def test_every_picture_and_font_is_in_a_listed_folder(self):
        table = INVENTORY.split('## Fonts and images')[1].split('\n## ')[0]
        folders = tuple(name + '/' for name in re.findall(r'`([a-z][\w./-]*/[\w./-]+)`', table) if '.' not in name)
        media = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg', '.ico', '.woff', '.woff2', '.ttf', '.otf'}
        skip = {'node_modules', 'venv', 'build'}
        for folder, names, files in os.walk(ROOT):
            names[:] = [name for name in names if name not in skip and not name.startswith('.')]
            for name in files:
                path = (Path(folder) / name).relative_to(ROOT).as_posix()
                if Path(name).suffix.lower() in media:
                    self.assertTrue(path.startswith(folders), f'add the folder of {path} to docs/oss-inventory.md')

    def test_every_declared_npm_package_is_listed(self):
        for path in NPM_FILES:
            manifest = read_json(path)
            for section in ('dependencies', 'devDependencies', 'overrides'):
                for name, version in npm_declared(manifest.get(section, {})):
                    with self.subTest(path=path, name=name):
                        self.assert_listed(name, version, path)

    def test_every_declared_python_package_is_listed(self):
        for path in PIP_FILES:
            for name, version in pip_names((ROOT / path).read_text(encoding='utf-8')):
                with self.subTest(path=path, name=name):
                    self.assert_listed(name, version, path)

    def test_every_vendored_source_is_listed(self):
        for name, row in read_json('vendor/skills/manifest.json')['skills'].items():
            with self.subTest(name=name):
                self.assert_listed(name, row['source']['commit'], 'vendor/skills/manifest.json')
        for path in filter(Path.is_dir, (ROOT / 'vendor').iterdir()):
            self.assertTrue(f'`vendor/{path.name}' in INVENTORY, f'add vendor/{path.name} to docs/oss-inventory.md')
        self.assert_listed('acorn', re.match(r'Acorn (\S+)', (ROOT / 'vendor/acorn/PROVENANCE.txt').read_text())[1], 'vendor/acorn')
        for path in ('library/figma-api', 'library/figma-widget'):
            package = read_json(f'{path}/upstream-package.json')
            self.assert_listed(package['name'], package['version'], path)
        self.assert_listed('figma/rest-api-spec', read_json('library/figma-rest/source.json')['version'], 'library/figma-rest')

    def test_every_ci_action_is_listed(self):
        for name, commit in read_json('library/delivery/graph.json')['inputs']['actions'].items():
            self.assert_listed(f'actions/{name}', commit, 'library/delivery/graph.json')

    def test_shipped_packages_have_a_notice(self):
        with (ROOT / 'docs' / 'oss-packages.csv').open(encoding='utf-8', newline='') as stream:
            rows = list(csv.DictReader(stream))
        for project, path in NOTICES.items():
            noticed = {name for name, _version in notice_names((ROOT / path).read_text(encoding='utf-8'))}
            shipped = {row['name'] for row in rows if row['used_by'] == project and row['shipped'] == 'yes'}
            self.assertTrue(shipped)
            self.assertEqual(noticed, shipped, f'{path} and docs/oss-packages.csv differ; run tools/oss_packages.py')


class PackageIndex(BaseHTTPRequestHandler):
    """The two public services the tool asks, with one vulnerable package."""
    packages = {
        '/pypi/alpha/1.0/json': {'name': 'Alpha', 'version': '1.0', 'license_expression': 'MIT', 'classifiers': []},
        '/pypi/beta/json': {'name': 'beta', 'version': '2.1', 'license': 'BSD text\nmore', 'classifiers': []},
        '/pypi/gamma/3/json': {'name': 'gamma', 'version': '3', 'classifiers': ['License :: OSI Approved :: Apache Software License', 'Topic :: Text']},
        '/pypi/delta/4/json': {'name': 'delta', 'version': '4', 'classifiers': []},
    }

    def log_message(self, *_):
        pass

    def reply(self, value):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(value).encode())

    def do_GET(self):
        self.reply({'info': self.packages[self.path]})

    def do_POST(self):
        queries = json.loads(self.rfile.read(int(self.headers['Content-Length'])))['queries']
        self.server.batches.append(queries)
        self.reply({'results': [{'vulns': [{'id': 'OSV-1'}, {'id': 'OSV-2'}]} if row['package']['name'] in self.server.vulnerable else {}
                                for row in queries]})


class PackageListTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.server = self.enterContext(HTTPServer(('127.0.0.1', 0), PackageIndex))
        self.server.batches, self.server.vulnerable = [], {'left'}
        Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        base = f'http://127.0.0.1:{self.server.server_port}'
        for path, text in {
                'app/package-lock.json': json.dumps({'packages': {
                    '': {'name': 'app'}, 'node_modules/left': {'version': '1.1.0', 'license': 'ISC'},
                    'node_modules/left/node_modules/@scope/right': {'version': '2.0.0'},
                    'node_modules/alias': {'name': 'real', 'version': '3.0.0', 'license': 'MIT'}}}),
                'app/NOTICE': 'left\n\nreal 9.9.9 (MIT)\n',
                'one.txt': 'alpha[extra]==1.0\n# note\nbeta\n', 'two.txt': 'gamma==3 ; python_version > "3"\ndelta==4\n'}.items():
            (self.root / path).parent.mkdir(exist_ok=True)
            (self.root / path).write_text(text)
        self.enterContext(patch.multiple(
            oss_packages, ROOT=self.root, OUTPUT=self.root / 'list.csv', NPM_PROJECTS=('app',), NOTICES={'app': 'app/NOTICE'},
            PIP_FILES=('one.txt', 'two.txt'), PIP_EXTRA={'two.txt': ('beta',)}, PYPI=base + '/pypi/', OSV=base + '/osv', OSV_BATCH=3))

    def run_main(self):
        with patch('sys.argv', ['oss_packages.py']), contextlib.redirect_stdout(io.StringIO()) as out:
            code = oss_packages.main()
        with (self.root / 'list.csv').open(encoding='utf-8', newline='') as stream:
            return code, out.getvalue(), list(csv.DictReader(stream))

    def test_list_has_every_package_with_licence_use_and_vulnerabilities(self):
        code, printed, rows = self.run_main()
        self.assertEqual(1, code)
        self.assertEqual([
            ('npm', '@scope/right', '2.0.0', '', 'app', 'no', ''),
            ('npm', 'left', '1.1.0', 'ISC', 'app', 'yes', 'OSV-1 OSV-2'),
            ('npm', 'real', '3.0.0', 'MIT', 'app', 'no', ''),
            ('PyPI', 'Alpha', '1.0', 'MIT', 'one.txt', 'no', ''),
            ('PyPI', 'beta', '2.1', 'BSD text', 'one.txt', 'no', ''),
            ('PyPI', 'beta', '2.1', 'BSD text', 'two.txt', 'no', ''),
            ('PyPI', 'delta', '4', '', 'two.txt', 'no', ''),
            ('PyPI', 'gamma', '3', 'Apache Software License', 'two.txt', 'no', '')], [tuple(row.values()) for row in rows])
        self.assertIn('8 packages written to list.csv; 1 with known vulnerabilities', printed)
        self.assertIn('app: left 1.1.0 OSV-1 OSV-2', printed)
        self.assertIn('two.txt: delta 4 declares no licence', printed)
        self.assertEqual([3, 3, 2], [len(batch) for batch in self.server.batches])
        self.assertEqual({'package': {'name': 'left', 'ecosystem': 'npm'}, 'version': '1.1.0'}, self.server.batches[0][0])

    def test_a_checked_license_replaces_only_an_empty_or_vague_one(self):
        checked = {('npm', '@scope/right'): 'MIT', ('npm', 'left'): 'MIT', ('PyPI', 'gamma'): 'Apache-2.0', ('npm', 'delta'): 'MIT'}
        with patch.multiple(oss_packages, CHECKED_LICENSES=checked, VAGUE_LICENSES=('', 'Apache Software License')):
            _code, printed, rows = self.run_main()
        licenses = {row['name']: row['license'] for row in rows}
        self.assertEqual({'@scope/right': 'MIT', 'left': 'ISC', 'gamma': 'Apache-2.0', 'delta': ''},
                         {name: licenses[name] for name in ('@scope/right', 'left', 'gamma', 'delta')})
        self.assertNotIn('@scope/right 2.0.0 declares no licence', printed)

    def test_no_known_vulnerability_succeeds(self):
        self.server.vulnerable = set()
        code, printed, rows = self.run_main()
        self.assertEqual((0, {''}), (code, {row['vulnerabilities'] for row in rows}))
        self.assertIn('; 0 with known vulnerabilities', printed)


if __name__ == '__main__':
    unittest.main()
