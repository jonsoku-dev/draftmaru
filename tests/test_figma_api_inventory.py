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

    def test_links_to_the_api_reference_name_a_page(self):
        folder = 'https://developers.figma.com/docs/plugins/api/'  # This address itself has no page.
        self.assertIn(f' * @see {folder}figma\n', (inventory.LIBRARY / 'plugin-api.d.ts').read_text(encoding='utf-8'))
        self.assertEqual(self.catalog['source']['documentation'], folder + 'figma/')
        for path in (*ROOT.glob('docs/*.md'), *ROOT.glob('skills/**/*.md'), *ROOT.glob('tools/*.py'), inventory.LIBRARY / 'source.json'):
            self.assertNotRegex(path.read_text(encoding='utf-8'), re.escape(folder) + r'(?!\w)', path.name)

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

    def test_source_pin_detects_modified_declaration(self):
        import re
        import shutil
        import tempfile
        source = json.loads((inventory.LIBRARY / 'source.json').read_text())
        for name in source['files']:
            with self.subTest(file=name), tempfile.TemporaryDirectory() as tmp:
                copied = Path(tmp) / 'figma-api'
                shutil.copytree(inventory.LIBRARY, copied)
                target = copied / name
                raw = bytearray(target.read_bytes())
                raw[0] ^= 0x01
                target.write_bytes(bytes(raw))
                with patch.object(inventory, 'LIBRARY', copied):
                    with self.assertRaisesRegex(ValueError, f'Pinned source hash mismatch: {re.escape(name)}'):
                        inventory.verify_source()

    def test_static_coverage_separates_qualified_and_ambiguous_references(self):
        compiler = os.environ.get('FIGMA_API_TYPESCRIPT')
        if not compiler:
            self.skipTest('Set FIGMA_API_TYPESCRIPT to run AST source occurrence checks')
        source = """// figma.createEllipse();
        const example = 'figma.createPolygon()';
        figma['createRectangle']();
        figma.variables?.createVariable('sample', collection, 'COLOR');
        unrelated.resize(10, 10);
        figma.currentPage.selection;
        """
        report = inventory.coverage(self.catalog, compiler, [{'path': 'fixture.js', 'text': source}])
        rows = {(row['owner'], row['name']): row for row in report['members']}
        self.assertEqual(rows['PluginAPI', 'createRectangle']['status'], 'qualified-static-reference')
        self.assertEqual(rows['VariablesAPI', 'createVariable']['status'], 'qualified-static-reference')
        self.assertEqual(rows['PluginAPI', 'createEllipse']['status'], 'no-static-reference')
        self.assertEqual(rows['PluginAPI', 'createPolygon']['status'], 'no-static-reference')
        self.assertEqual(rows['LayoutMixin', 'resize']['status'], 'unresolved-receiver-name-reference')
        self.assertEqual(rows['LayoutMixin', 'resize']['qualified_references'], [])
        self.assertEqual(sum(report['counts'].values()), len(self.catalog['members']))
        self.assertTrue(all(row['implementation'] == 'unverified' and row['runtime_acceptance'] == 'unverified'
                            for row in report['members']))
        self.assertNotIn('source text', json.dumps(report['sources']))

    def test_regeneration_is_byte_identical_with_pinned_ast_parser(self):
        compiler = os.environ.get('FIGMA_API_TYPESCRIPT')
        if not compiler:
            self.skipTest('Set FIGMA_API_TYPESCRIPT to TypeScript 7.1.2 lib/tsc.js for regeneration check')
        self.assertEqual(inventory.INDEX.read_text(), inventory.canonical(inventory.build(compiler)))
        self.assertGreater(len(self.catalog['declarations']), 350)
        self.assertGreater(len(self.catalog['members']), 1300)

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

    def test_the_index_is_derived_from_the_parser_output_and_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / 'figma-api'
            shutil.copytree(inventory.LIBRARY, library)
            index = library / 'index.json'
            derived = {'documented_editors', 'required_permissions', 'restricted_access', 'value_restrictions', 'source_url', 'routes', 'execution', 'context'}
            parsed = {'declarations': self.catalog['declarations'], 'members': [{key: value for key, value in row.items() if key not in derived} for row in self.catalog['members']]}
            with patch.object(inventory, 'LIBRARY', library), patch.object(inventory, 'INDEX', index), self.fake_parser(library, parsed):
                self.assertEqual(self.run_main('verify')[:2], (0, 'Verified pinned sources and deterministic inventory\n'))
                index.write_text('{"source": {}}')
                self.assertIn('differs from deterministic regeneration', self.run_main('verify')[2])
                self.assertIn('provenance does not match', self.run_main('nodes')[2])
                self.assertEqual(self.run_main('generate', '--typescript', str(library / 'tsc.js'))[0], 0)
                self.assertEqual((Path(tmp) / 'argv').read_text().split(), [str(library / 'generate.cjs'), str((library / 'tsc.js').resolve())])
                self.assertEqual(json.loads(index.read_text()), self.catalog)
                with self.fake_parser(library, {}, code=3):
                    self.assertEqual(self.run_main('verify'), (1, '', 'figma-api-inventory: parser failed\n\n'))

    def test_static_coverage_baseline_is_written_and_compared(self):
        references = [{'qualified': 'figma.createRectangle', 'name': 'createRectangle', 'path': 'a.js', 'line': 1}, {'qualified': 'node.resize', 'name': 'resize', 'path': 'a.js', 'line': 2}]
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / 'figma-api'
            shutil.copytree(inventory.LIBRARY, library)
            with patch.object(inventory, 'LIBRARY', library), self.fake_parser(library, references):
                rows = {(row['owner'], row['name']): row['status'] for row in json.loads(self.run_main('coverage', '--typescript', 'tsc.js')[1])['members']}
                self.assertEqual((rows['PluginAPI', 'createRectangle'], rows['LayoutMixin', 'resize'], rows['PluginAPI', 'createEllipse']), ('qualified-static-reference', 'unresolved-receiver-name-reference', 'no-static-reference'))
                self.assertIn('regenerate and review coverage-baseline.json', self.run_main('coverage', '--check-baseline')[2])
                self.assertEqual(json.loads(self.run_main('coverage', '--write-baseline')[1])['baseline'], 'written')
                self.assertEqual(json.loads(self.run_main('coverage', '--check-baseline')[1])['baseline'], 'verified')


if __name__ == '__main__':
    unittest.main()
