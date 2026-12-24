"""Declaration coverage and context routing are separate from Figma runtime acceptance."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import figma_api_inventory as inventory


class FigmaAPIInventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = inventory.load()

    def cli(self, *args):
        result = subprocess.run([sys.executable, str(ROOT / 'tools/figma_api_inventory.py'), *args],
                                capture_output=True, text=True, cwd=ROOT, check=True)
        return json.loads(result.stdout)

    def test_offline_search_covers_global_namespaces_and_overloads(self):
        rows = inventory.search(self.catalog, 'createRectangle')['rows']
        self.assertTrue(any('figma.createRectangle' in row['routes'] for row in rows))
        rows = inventory.search(self.catalog, owner='VariablesAPI', limit=0)['rows']
        self.assertTrue(any('figma.variables.createVariable' in row['routes'] for row in rows))
        overloads = [row for row in self.catalog['members'] if row['owner'] == 'PluginAPI' and row['name'] == 'on']
        self.assertGreater(len(overloads), 5)
        self.assertEqual(len(overloads), len({row['id'] for row in overloads}))

    def test_inheritance_nodes_aliases_and_source_locations(self):
        rows = inventory.inherited_members(self.catalog, 'RectangleNode')
        self.assertTrue({'fills', 'resize', 'remove', 'type'} <= {row['name'] for row in rows})
        self.assertTrue(any(row['owner'] != 'RectangleNode' for row in rows))
        aliases = {row['name']: row for row in self.catalog['node_aliases']}
        self.assertIn('SceneNode', aliases)
        self.assertIn('RectangleNode', aliases['SceneNode']['references'])
        self.assertIn('NodeType', aliases)
        self.assertTrue(any(node['name'] == 'SlideNode' for node in self.catalog['nodes']))
        lines = (inventory.LIBRARY / 'plugin-api.d.ts').read_text().splitlines()
        for row in self.catalog['members']:
            self.assertIn(row['signature'], '\n'.join(lines[row['line'] - 1:row['end_line']]))
            self.assertIn(self.catalog['source']['ref'], row['source_url'])
            self.assertEqual(row['execution'], 'not-executed')
        names = {row['name'] for row in self.catalog['declarations']}
        for row in self.catalog['declarations']:
            self.assertTrue(set(row['extends']) <= names | {'Omit'}, row['name'])
        extended = inventory.inherited_members(self.catalog, 'ExtendedVariableCollection')
        self.assertIn('name', {row['name'] for row in extended})
        self.assertNotIn('addMode', {row['name'] for row in extended})

    def test_context_blocks_known_incompatible_editors_and_permissions(self):
        sticky = self.cli('route', 'figma.createSticky', '--editor', 'figma')
        self.assertEqual(sticky['routes'][0]['status'], 'blocked')
        user = self.cli('route', 'figma.currentUser', '--editor', 'figma')
        self.assertIn('currentuser', user['routes'][0]['member']['required_permissions'])
        self.assertEqual(user['routes'][0]['status'], 'blocked')
        user = self.cli('route', 'figma.currentUser', '--editor', 'figma', '--permission', 'currentuser')
        self.assertEqual(user['routes'][0]['status'], 'documentation-review-required')
        mode = self.cli('route', 'figma.mode', '--editor', 'figma')
        self.assertEqual(mode['routes'][0]['status'], 'documentation-review-required')
        self.assertFalse(mode['routes'][0]['member']['restricted_access'])
        self.assertTrue(mode['routes'][0]['member']['value_restrictions'])
        private = self.cli('route', 'figma.devResources', '--editor', 'dev')
        self.assertEqual(private['routes'][0]['status'], 'blocked')
        inherited = self.cli('route', 'RectangleNode.resize', '--editor', 'figma')
        self.assertEqual(inherited['routes'][0]['member']['name'], 'resize')
        public = self.cli('route', 'figma.createRectangle', '--editor', 'figma')
        self.assertEqual(public['execution'], 'not-executed')
        self.assertEqual(public['routes'][0]['runtime_support'], 'unverified')

    def run_main(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = inventory.main(list(args)) or 0
            except SystemExit as exc:
                code = exc.code
        return code, stdout.getvalue(), stderr.getvalue()

    def test_offline_commands_list_the_catalog_and_refuse_unknown_names(self):
        self.assertEqual(json.loads(self.run_main('summary')[1])['members'], len(self.catalog['members']))
        self.assertEqual(json.loads(self.run_main('nodes')[1])['nodes'], self.catalog['nodes'])
        found = json.loads(self.run_main('search', 'resize', '--owner', 'RectangleNode', '--kind', 'MethodSignature', '--limit', '1')[1])
        self.assertEqual(found['rows'][0]['name'], 'resize')
        for args, message in ((('search', '--limit', '-1'), 'limit must be nonnegative'), (('search', '--owner', 'Nothing'), 'Unknown interface: Nothing'), (('route', 'figma.nothing', '--editor', 'figma'), 'Unknown API symbol: figma.nothing')):
            with self.subTest(args=args):
                self.assertEqual(self.run_main(*args), (1, '', f'figma-api-inventory: {message}\n'))

    def fake_parser(self, library, output, code=0):
        tools = library.parent / 'bin'
        tools.mkdir(exist_ok=True)
        (library.parent / 'parser.json').write_text(json.dumps(output))
        node = tools / 'node'
        node.write_text(f'#!/bin/sh\ncase "$1" in *scan.cjs) cat >/dev/null ;; esac\necho "$@" > "{library.parent}/argv"\n[ {code} = 0 ] || echo "parser failed" >&2\ncat "{library.parent}/parser.json"\nexit {code}\n')
        node.chmod(0o755)
        return patch.dict(os.environ, PATH=f'{tools}:/usr/bin:/bin')

if __name__ == '__main__':
    unittest.main()
