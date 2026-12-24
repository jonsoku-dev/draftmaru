"""Behavior witnesses for the release configuration as installed from a source ZIP."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
import delivery_config as delivery


def run(cwd, *args, **options):
    if args and args[0] == 'git' and 'env' not in options:
        options = {**options, 'env': {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}}
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, **options)


def block(source, marker):
    """Read a literal run/env block without evaluating GitHub expression syntax."""
    lines = source.splitlines()
    index = next(i for i, line in enumerate(lines) if line.strip() == marker)
    indent = len(lines[index]) - len(lines[index].lstrip())
    result = []
    for line in lines[index + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        result.append(line[indent + 2:])
    return '\n'.join(result)


class DeliveryReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.graph = json.loads((ROOT/delivery.GRAPH).read_bytes())

    def copy_graph(self):
        for name in ('library/delivery', '.github/workflows', '.agents/plugins'):
            shutil.copytree(ROOT/name, self.tmp/name)
        for name in ('plugin.json', self.graph['inputs']['typescript']['source'],
                     self.graph['inputs']['appCi']['deploymentSource']):
            target = self.tmp/name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/name,target)

    def test_git_keeps_local_state_and_other_lock_file_formats_out_of_distribution(self):
        shutil.copyfile(ROOT/'.gitignore',self.tmp/'.gitignore')
        run(self.tmp,'git','init','-q',check=True)
        for path in ('.figma-flow/workspace/control.json','.codex/config.toml','app/.env.production',
                     'node_modules/p/index.js','.references/input.zip',
                     'evidence/raw.json','draftmaru-plugin-1.0.0.zip','tmp/scratch',
                     'pkg/__pycache__/cache','pkg/a.pyc','.DS_Store','env/.venv/bin/tool',
                     'pkg/npm-shrinkwrap.json','pkg/pnpm-lock.yaml','pkg/yarn.lock','pkg/bun.lock','pkg/bun.lockb',
                     '.env','.herdr/a','.private/a','private/a','.local/a','_references/a','reference-zips/a',
                     'local-reference/a','scratch/a','.tmp/a','captures/a','receipts/a','a.tmp','a.bak','a.orig',
                     'a.sha256'):
            self.assertEqual(run(self.tmp,'git','check-ignore','-q','--no-index',path).returncode,0,path)
        for path in ('app/.env.example','tools/plugin_startup.py','specs/codex-relay/graph.json',
                     'panel-ui/package-lock.json','docs/site/package-lock.json'):
            self.assertEqual(run(self.tmp,'git','check-ignore','-q','--no-index',path).returncode,1,path)

    def test_optional_requirements_resolve_compatible_packages_without_network(self):
        requirements = ROOT/'requirements-optional.txt'
        wheels = self.tmp/'wheels'
        wheels.mkdir()
        versions = {}
        declarations = {}
        old_versions = {'pillow': '12.2.0', 'fonttools': '4.59.1', 'brotli': '1.2.0'}

        def make_wheel(package, version, extra):
            dist = package.replace('-', '_')
            meta = f'{dist}-{version}.dist-info'
            path = wheels/f'{dist}-{version}-py3-none-any.whl'
            with zipfile.ZipFile(path, 'w') as z:
                info = f'Metadata-Version: 2.1\nName: {package}\nVersion: {version}\n'
                z.writestr(meta+'/METADATA', info+(f'Provides-Extra: {extra}\n' if extra else ''))
                z.writestr(meta+'/WHEEL', 'Wheel-Version: 1.0\nGenerator: delivery-test\nRoot-Is-Purelib: true\nTag: py3-none-any\n')
                z.writestr(meta+'/RECORD','')
            return path

        for line in requirements.read_text().splitlines():
            match = re.fullmatch(r'([A-Za-z0-9-]+)(?:\[([a-z]+)\])?>=([0-9.]+),<(\d+)'
                                 r'(?:; implementation_name == "([a-z]+)")?', line)
            self.assertIsNotNone(match, line)
            package, extra, low, high, implementation = match.groups()
            name = package.lower()
            declarations[name] = package, extra, low
            if implementation is None or implementation == sys.implementation.name:
                versions[name] = low
            make_wheel(package, low, extra)
            make_wheel(package, high+'.0', extra)
            if name in old_versions:
                make_wheel(package, old_versions[name], extra)
        self.assertEqual(set(declarations), {'networkx', 'pillow', 'fonttools', 'tinycss2', 'brotli'})
        self.assertEqual('brotli' in versions, sys.implementation.name == 'cpython')

        def resolve(dest):
            return run(self.tmp,sys.executable,'-m','pip','--isolated','--disable-pip-version-check','download',
                       '--no-index','--no-deps','--no-cache-dir','--find-links',str(wheels),
                       '--dest',str(dest),'-r',str(requirements))
        dest = self.tmp/'allowed'
        resolved = resolve(dest)
        self.assertEqual(resolved.returncode, 0, resolved.stderr)
        self.assertEqual({p.name.lower().split('-')[0]:p.name.split('-')[1] for p in dest.iterdir()}, versions)
        for name in ['networkx', *(name for name in old_versions if name in versions)]:
            with self.subTest(package=name):
                package, extra, low = declarations[name]
                wheel = make_wheel(package, low, extra)
                wheel.unlink()
                try:
                    self.assertNotEqual(resolve(self.tmp/f'rejected-{name}').returncode, 0)
                finally:
                    make_wheel(package, low, extra)

if __name__ == '__main__':
    unittest.main()
