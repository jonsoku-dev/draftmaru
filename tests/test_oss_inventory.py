"""docs/oss-inventory.md names every declared library, vendored source and CI action with its current version."""
import csv
import json
from pathlib import Path
import re
import unittest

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


if __name__ == '__main__':
    unittest.main()
