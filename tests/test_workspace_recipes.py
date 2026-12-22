import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import workspace_recipes as recipes


class WorkspaceRecipeTest(unittest.TestCase):
    def test_only_static_design_actions_are_bundled(self):
        self.assertEqual(set(recipes.ACTIONS), {
            'design-shapes', 'design-grid', 'design-motion', 'design-component-properties'})
        self.assertEqual(set(recipes.bundled_actions()), set(recipes.ACTIONS))

    def test_changed_source_or_javascript_blocks_bundle(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary).resolve() / 'recipes'
            shutil.copytree(recipes.LIBRARY, folder)
            with patch.object(recipes, 'LIBRARY', folder):
                target = folder / 'bundled/design-grid.js'
                target.write_text(target.read_text() + '\nthrow Error("tampered");')
                with self.assertRaisesRegex(ValueError, 'changed'):
                    recipes.bundled_actions()

    def test_each_bundle_row_that_leaves_its_pin_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary).resolve() / 'recipes'
            shutil.copytree(recipes.LIBRARY, folder)
            good = json.loads((folder / 'bundle.json').read_text())

            def row(bundle, key='design-grid'):
                return next(row for row in bundle['recipes'] if row['id'] == key)
            for change, reason in (
                    (lambda b: b.update(typescriptVersion='6.0.0'), 'pinned TypeScript'),
                    (lambda b: b.update(designGraph=None), 'no canonical visual values graph'),
                    (lambda b: b['designGraph'].update(sourceSha256='0' * 64), 'does not match the canonical'),
                    (lambda b: b['recipes'].pop(), 'differs from the static Design allowlist'),
                    (lambda b: row(b).update(visualProjectionSha256='0' * 64), 'visual values differ'),
                    (lambda b: row(b).update(entry='../design-grid.js'), 'entry differs from the static path'),
                    (lambda b: row(b).update(helpers='x.js'), 'Unexpected helpers'),
                    (lambda b: row(b, 'design-component-properties').update(helpers='x.js'), 'reviewed production helpers'),
                    (lambda b: b.update(sdkGraphRecipes=[]), 'SDK recipe set differs'),
                    (lambda b: b['sdkGraphRecipes'][0].update(visualProjectionSha256='0' * 64), 'SDK recipe visual values differ')):
                bundle = json.loads(json.dumps(good))
                change(bundle)
                (folder / 'bundle.json').write_text(json.dumps(bundle))
                with self.subTest(reason), patch.object(recipes, 'LIBRARY', folder), self.assertRaisesRegex(ValueError, reason):
                    recipes.bundled_actions()
            (folder / 'bundle.json').write_text(json.dumps(good))
            (folder / 'design-grid.ts').rename(folder / 'real.ts')
            (folder / 'design-grid.ts').symlink_to(folder / 'real.ts')
            with patch.object(recipes, 'LIBRARY', folder), self.assertRaisesRegex(ValueError, 'cannot contain symlinks'):
                recipes.bundled_actions()

    def test_an_example_needs_a_known_recipe_and_a_real_page(self):
        good = {'--recipe': 'design-grid', '--file-key': 'FILE123', '--page-id': '1:2'}
        with tempfile.TemporaryDirectory() as temporary:
            for change, reason in (({'--extra': '1'}, 'requires exactly'), ({'--page-id': 'page'}, 'real Design file key'),
                                   ({'--file-key': 'a/b'}, 'real Design file key'), ({'--recipe': 'absent'}, 'Unknown bundled example')):
                output = Path(temporary) / 'out'
                with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                    recipes.prepare_relay_example({**good, **change}, output, '123')
                self.assertFalse(output.exists())

    def test_runtime_publication_uses_pins_while_explicit_ci_checks_only_helper_dependencies(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            (root / 'figma-bridge').mkdir()
            helpers = (recipes.LIBRARY / 'component-properties.helpers.js').read_text()
            production = root / 'figma-bridge/code.js'
            production.write_text(helpers + '\nfunction unrelatedImporter() { return 1; }\n')
            with patch.object(recipes, 'ROOT', root):
                recipes.verify_production_helpers()
                production.write_text(production.read_text().replace('return 1;', 'return 2;'))
                recipes.verify_production_helpers()
                source = production.read_text()
                offset = source.index('{', source.index('function metadata(')) + 1
                production.write_text(source[:offset] + '/* helper drift */' + source[offset:])
                self.assertEqual(set(recipes.bundled_actions()), set(recipes.ACTIONS))
                with self.assertRaisesRegex(ValueError, 'Required production helpers changed'):
                    recipes.verify_production_helpers()

    def test_inventory_npm_install_outputs_do_not_change_native_runtime_identity(self):
        import figma_workspace as workspace
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bridge = root / 'figma-bridge'
            bridge.mkdir()
            for name in workspace.runtime_module_names():
                (bridge / name).write_text('// runtime module\n')
            (root / 'tools').mkdir()
            (root / 'tools/compiler.py').write_text('# generator\n')
            library = root / 'library/figma-api'
            library.mkdir(parents=True)
            (library / 'package.json').write_text('{"devDependencies":{"typescript":"7.1.2"}}')
            generator = library / 'generate.cjs'
            generator.write_text('// AST generator\n')
            recipe = root / 'library/figma-recipes'
            (recipe / 'bundled').mkdir(parents=True)
            (recipe / 'design-grid.ts').write_text('// authored recipe\n')
            (recipe / 'bundled/design-grid.js').write_text('// compiled recipe\n')
            with patch.object(workspace, 'ROOT', root):
                before = workspace.trusted_sources()
                installed = library / 'node_modules/typescript/lib'
                installed.mkdir(parents=True)
                (installed / 'tsc.js').write_text('// installed compiler\n')
                (library / 'package-lock.json').write_text('{"lockfileVersion":3}')
                cache = library / '.cache'
                cache.mkdir()
                (cache / 'tool.json').write_text('{"mutable":true}')
                self.assertEqual(workspace.trusted_sources(), before)
                for path in [generator, recipe / 'design-grid.ts', recipe / 'bundled/design-grid.js']:
                    original = path.read_text()
                    path.write_text(original + '// actual input changed\n')
                    self.assertNotEqual(workspace.trusted_sources(), before)
                    path.write_text(original)

    def test_trusted_sources_stat_cache_hits_only_when_settled_and_detects_all_mutations(self):
        import builtins
        import time
        import figma_workspace as workspace
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bridge = root / 'figma-bridge'
            bridge.mkdir()
            for name in workspace.runtime_module_names():
                (bridge / name).write_text('// runtime\n')
            (root / 'tools').mkdir()
            target = root / 'tools/compiler.py'
            target.write_text('# v1\n')
            (root / 'library').mkdir()
            with patch.object(workspace, 'ROOT', root), patch.object(workspace, '_TRUSTED_SOURCES_CACHE', None):
                base_ns = time.time_ns()
                # Within 2s racy window: cache must not be used even for same-length overwrites.
                with patch.object(workspace.time, 'time_ns', return_value=base_ns):
                    d1 = workspace.trusted_sources()
                    target.write_text('# v2\n')
                    d2 = workspace.trusted_sources()
                    self.assertNotEqual(d1, d2)
                    self.assertIsNone(workspace._TRUSTED_SOURCES_CACHE)
                # After >2s settle: second call hits cache without opening source files.
                settled_ns = base_ns + 5_000_000_000
                with patch.object(workspace.time, 'time_ns', return_value=settled_ns):
                    d_settled = workspace.trusted_sources()
                    self.assertEqual(d_settled, d2)
                    self.assertIsNotNone(workspace._TRUSTED_SOURCES_CACHE)
                    real_open = builtins.open
                    opened = []
                    def counting_open(file, *args, **kwargs):
                        opened.append(file)
                        return real_open(file, *args, **kwargs)
                    with patch('builtins.open', side_effect=counting_open):
                        self.assertEqual(workspace.trusted_sources(), d_settled)
                    self.assertEqual(opened, [])
                    # Same-length in-place edit invalidates cache via mtime/ctime & racy guard.
                    target.write_text('# v3\n')
                    d3 = workspace.trusted_sources()
                    self.assertNotEqual(d3, d_settled)
                    # Extra file invalidates cache even when clock advances further.
                    extra = root / 'tools/extra.py'
                    extra.write_text('# extra\n')
                    with patch.object(workspace.time, 'time_ns', return_value=settled_ns + 5_000_000_000):
                        d4 = workspace.trusted_sources()
                        self.assertNotEqual(d4, d3)
                        extra.unlink()
                        self.assertEqual(workspace.trusted_sources(), d3)
                    # Symlink check still runs even when a cache entry exists.
                    target.unlink()
                    target.symlink_to(bridge / workspace.runtime_module_names()[0])
                    with self.assertRaisesRegex(ValueError, 'symlink'):
                        workspace.trusted_sources()

    @unittest.skipUnless(os.environ.get('FIGMA_SDK_TEST_TYPESCRIPT'), 'Set FIGMA_SDK_TEST_TYPESCRIPT for independent bundle regeneration')
    def test_bundled_javascript_matches_real_pinned_compiler(self):
        import figma_sdk_project as sdk
        with tempfile.TemporaryDirectory() as temporary:
            for key in recipes.ACTIONS:
                project = Path(temporary).resolve() / key
                sdk.initialize(project, 'figma', recipe=key)
                sdk.compile_project(project, build=True, typescript=os.environ['FIGMA_SDK_TEST_TYPESCRIPT'])
                self.assertEqual((project / 'dist/code.js').read_bytes(),
                                 (recipes.LIBRARY / 'bundled' / (key + '.js')).read_bytes())
                # The documented npm script builds the same file without our CLI.
                (project / 'dist/code.js').unlink()
                script = json.loads((project / 'package.json').read_text())['scripts']['build']
                self.assertTrue(script.startswith('tsc && '))
                subprocess.run(['node', os.environ['FIGMA_SDK_TEST_TYPESCRIPT']], cwd=project, check=True)
                subprocess.run(script.removeprefix('tsc && ').split(), cwd=project, check=True)
                self.assertEqual((project / 'dist/code.js').read_bytes(),
                                 (recipes.LIBRARY / 'bundled' / (key + '.js')).read_bytes())

    def test_discover_in_process_matches_subprocess_and_rejects_invalid_options(self):
        import re
        import figma_workspace as workspace
        real_run = subprocess.run
        with tempfile.TemporaryDirectory() as temporary:
            temp = Path(temporary)
            issued = temp / 'issued.json'
            issued.write_text('{"id":"12345"}')
            ws = temp / 'workspace'
            workspace.init(ws, issued)
            args = ['--file-key', 'F', '--page-id', '1:2', '--include-page-id', '1:3', '--include-page-id', '1:4']
            with patch.object(workspace.subprocess, 'run', side_effect=AssertionError('unexpected subprocess spawn')):
                task = workspace.prepare(ws, 'disc', 'Discover', 'discover', args, infer_thread=False)
                with self.assertRaisesRegex(ValueError, 'Trusted generator rejected the task'):
                    workspace.prepare(ws, 'bad-disc', 'Bad', 'discover', ['--file-key', 'F', '--page-id', '1:2', '--read-measure', 'bogus'], infer_thread=False)
                with self.assertRaisesRegex(ValueError, 'Trusted generator rejected the task'):
                    workspace.generate('sync', ['--graph', str(temp / 'missing.json')], {'--graph': str(temp / 'missing.json')}, temp / 'sync-out', '12345')
            sub_out = temp / 'sub-out'
            real_run([sys.executable, '-B', str(ROOT / 'tools/graph_sync.py'), 'discover', *args, '--out', str(sub_out), '--plugin-id', '12345'],
                     cwd=ROOT, check=True, capture_output=True)
            inproc_dir = Path(task['artifacts'])
            self.assertEqual((inproc_dir / 'manifest.json').read_bytes(), (sub_out / 'manifest.json').read_bytes())
            scrub_ui = lambda raw: re.sub(r'"session":\s*"[^"]+"', '"session": "SESSION"', raw)
            self.assertEqual(scrub_ui((inproc_dir / 'ui.html').read_text(encoding='utf-8')),
                             scrub_ui((sub_out / 'ui.html').read_text(encoding='utf-8')))
            scrub = lambda raw: re.sub(r'const GRAPH_PANEL_SESSION = "[^"]+";', 'const GRAPH_PANEL_SESSION = "SESSION";', raw)
            inproc_code = (inproc_dir / 'code.js').read_text(encoding='utf-8')
            self.assertIn('"allowed_page_ids": ["1:2", "1:3", "1:4"]', inproc_code)
            self.assertEqual(scrub(inproc_code), scrub((sub_out / 'code.js').read_text(encoding='utf-8')))


if __name__ == '__main__':
    unittest.main()
