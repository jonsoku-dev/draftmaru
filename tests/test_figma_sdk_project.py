from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import errno
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import figma_sdk_project as sdk

FAKE_COMPILER = '''const fs = require('node:fs'), path = require('node:path');
const args = process.argv.slice(2), at = args.indexOf('--outDir');
if (fs.readFileSync(args.find(name => /code\\.tsx?$/.test(name)), 'utf8').includes('BROKEN')) process.exit(2);
if (at >= 0 && !args.includes('--noEmit')) for (const name of args.slice(at + 2).filter(name => /\\.(tsx?|js)$/.test(name) && !name.endsWith('.d.ts'))) {
  const target = path.join(args[at + 1], name).replace(/\\.tsx?$/, '.js');
  fs.mkdirSync(path.dirname(target), {recursive: true});
  fs.writeFileSync(target, `"use strict";\\n// ${name}\\n`);
}
'''


def fake_typescript(folder, version=sdk.TYPESCRIPT, name='typescript'):
    """A stand-in for the pinned compiler: it fails on BROKEN and writes one script per input."""
    package = folder / 'node_modules/typescript'
    (package / 'lib').mkdir(parents=True, exist_ok=True)
    (package / 'package.json').write_text(json.dumps({'name': name, 'version': version}))
    (package / 'lib/tsc.js').write_text(FAKE_COMPILER)
    return package / 'lib/tsc.js'


def run_main(module, *arguments):
    """Run one command and return its exit code, printed result and message."""
    output, errors = StringIO(), StringIO()
    code = 0
    with redirect_stdout(output), redirect_stderr(errors):
        try:
            module.main([str(value) for value in arguments])
        except SystemExit as stop:
            code = stop.code
    return code, output.getvalue(), errors.getvalue()



class SDKProjectTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.parent = Path(self.temp.name).resolve()
        self.project = self.parent / 'plugin'

    def tearDown(self):
        self.temp.cleanup()

    def test_no_fabricated_id_and_pinned_source(self):
        sdk.initialize(self.project, 'figma')
        manifest = json.loads((self.project / 'manifest.template.json').read_text())
        self.assertNotIn('id', manifest)
        self.assertFalse((self.project / 'manifest.json').exists())
        self.assertEqual(manifest['editorType'], ['figma'])
        self.assertEqual(manifest['networkAccess'], {'allowedDomains': ['none']})
        self.assertNotIn('permissions', manifest)
        for name in sdk.verify_source()['files']:
            self.assertEqual((self.project / 'vendor' / name).read_bytes(), (sdk.LIBRARY / name).read_bytes())
        self.assertIn('Figma, Inc.', (self.project / 'vendor/LICENSE').read_text())
        self.assertEqual((self.project / 'vendor/LICENSE-draftmaru.txt').read_bytes(), (ROOT / 'LICENSE').read_bytes())
        self.assertEqual(json.loads((self.project / 'package.json').read_text())['devDependencies'], {'typescript': '7.1.2'})

    def test_a_full_disk_does_not_block_the_next_try(self):
        with patch.object(sdk.shutil, 'copyfile', side_effect=OSError(errno.ENOSPC, 'No space left on device')), self.assertRaisesRegex(OSError, 'No space left'):
            sdk.initialize(self.project, 'figma')
        self.assertFalse(self.project.exists())
        sdk.initialize(self.project, 'figma')

    def test_existing_path_and_symlink_are_preserved(self):
        self.project.mkdir()
        sentinel = self.project / 'manifest.json'
        sentinel.write_text('registered workspace')
        with self.assertRaisesRegex(ValueError, 'already exists'):
            sdk.initialize(self.project, 'figma')
        self.assertEqual(sentinel.read_text(), 'registered workspace')
        alias = self.parent / 'alias'
        alias.symlink_to(self.project, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'symlinks'):
            sdk.initialize(alias / 'new', 'figma')
        self.assertFalse((self.project / 'new').exists())

    def test_modes_and_id_are_explicit(self):
        for editor in ('dev', 'figjam', 'slides', 'buzz', 'not-an-editor'):
            with self.assertRaisesRegex(ValueError, 'supported editor'):
                sdk.initialize(self.project, editor)
        with self.assertRaisesRegex(ValueError, 'Figma Design/default'):
            sdk.initialize(self.project, 'figma', mode='codegen')
        with self.assertRaisesRegex(ValueError, 'numeric ID'):
            sdk.initialize(self.project, 'figma', plugin_id='fake-id')
        sdk.initialize(self.project, 'figma', plugin_id='123456789')
        manifest = json.loads((self.project / 'manifest.json').read_text())
        self.assertEqual(manifest['id'], '123456789')
        self.assertEqual(manifest['editorType'], ['figma'])
        self.assertNotIn('capabilities', manifest)
        self.assertIn("figma.editorType !== 'figma'", (self.project / 'src/code.ts').read_text())

    def test_parent_traversal_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'traversal'):
            sdk.initialize(self.parent / '..' / 'unexpected-plugin', 'figma')

    def test_recipe_copies_reviewable_source_and_requires_matching_editor(self):
        recipes = self.parent / 'recipes'
        recipes.mkdir()
        code = (ROOT / 'library/figma-recipes/design-component-properties.ts').read_text()
        (recipes / 'design-component-properties.ts').write_text(code)
        shutil.copyfile(ROOT / 'library/figma-recipes/component-properties.helpers.js', recipes / 'component-properties.helpers.js')
        shutil.copyfile(ROOT / 'library/figma-recipes/design-examples.graph.json', recipes / 'design-examples.graph.json')
        (recipes / 'manifest.json').write_text(json.dumps({'recipes': [
            {'id': 'design-component-properties', 'entry': 'design-component-properties.ts', 'editorType': 'other',
             'mode': 'default', 'runtimeHelpers': 'component-properties.helpers.js', 'designGraph': 'design-examples.graph.json'}]}))
        with patch.object(sdk, 'RECIPES', recipes):
            with self.assertRaisesRegex(ValueError, 'editor/mode differs'):
                sdk.initialize(self.project, 'figma', recipe='design-component-properties')
            (recipes / 'manifest.json').write_text(json.dumps({'recipes': [
                {'id': 'design-component-properties', 'entry': 'design-component-properties.ts', 'editorType': 'figma',
                 'mode': 'default', 'runtimeHelpers': 'component-properties.helpers.js', 'designGraph': 'design-examples.graph.json'}]}))
            sdk.initialize(self.project, 'figma', recipe='design-component-properties')
        self.assertEqual((self.project / 'src/code.ts').read_text(), code)
        self.assertTrue((self.project / 'src/recipe-visuals.ts').is_file())
        self.assertTrue((self.project / 'vendor/design-examples.graph.json').is_file())
        self.assertTrue(json.loads((self.project / 'tsconfig.json').read_text())['compilerOptions']['allowJs'])
        (self.project / 'vendor/recipe-runtime.js').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'Pinned recipe helpers changed'):
            sdk.compile_project(self.project)

    def test_build_rejects_symlink_output_without_writing(self):
        sdk.initialize(self.project, 'figma')
        outside = self.parent / 'outside.js'
        outside.write_text('preserve')
        (self.project / 'dist').mkdir()
        (self.project / 'dist/code.js').symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'Symlink not allowed'):
            sdk.compile_project(self.project, build=True)
        self.assertEqual(outside.read_text(), 'preserve')

    def test_commands_start_check_and_build_a_recipe_project(self):
        compiler = fake_typescript(self.parent)
        code, output, _ = run_main(sdk, 'init', self.project, '--editor', 'figma', '--recipe', 'design-component-properties')
        self.assertEqual((code, json.loads(output)['manifest']), (0, 'manifest.template.json'))
        code, output, _ = run_main(sdk, 'check', self.project, '--typescript', compiler)
        self.assertEqual((code, json.loads(output)['status']), (0, 'typechecked'))
        self.assertFalse((self.project / 'dist').exists())
        code, output, _ = run_main(sdk, 'build', self.project, '--typescript', compiler)
        self.assertEqual((code, json.loads(output)['status']), (0, 'built'))
        self.assertEqual([line[3:] for line in (self.project / 'dist/code.js').read_text().splitlines()[1:]],
                         ['vendor/recipe-runtime.js', 'src/recipe-visuals.ts', 'src/code.ts'])
        (self.project / 'src/code.ts').write_text('BROKEN')
        self.assertEqual(run_main(sdk, 'check', self.project, '--typescript', compiler),
                         (1, '', 'figma-sdk-project: TypeScript compilation failed\n'))
        code, _, message = run_main(sdk, 'check', self.project)
        self.assertEqual(code, 1)
        self.assertIn('package.json', message)

    def test_review_recipe_keeps_the_selected_graph_projection(self):
        graph = ROOT / 'examples/owned-production-workspace/graph.json'
        with self.assertRaisesRegex(ValueError, 'require --review-graph'):
            sdk.initialize(self.project, 'figma', recipe='design-type-review')
        self.assertFalse(self.project.exists())
        sdk.initialize(self.project, 'figma', recipe='design-type-review', review_graph=graph, selected_ids=['SCR-OPS-QUEUE'])
        self.assertTrue(json.loads((self.project / 'manifest.template.json').read_text())['enablePrivatePluginApi'])
        projection = self.project / 'src/review-graph.ts'
        self.assertIn('SCR-OPS-QUEUE', projection.read_text())
        self.assertNotIn('SCR-OPS-REVIEW', projection.read_text())
        compiler = fake_typescript(self.parent)
        sdk.compile_project(self.project, build=True, typescript=compiler)
        self.assertIn('// src/review-graph.ts', (self.project / 'dist/code.js').read_text())
        projection.write_text(projection.read_text() + '\n')
        with self.assertRaisesRegex(ValueError, 'Review graph projection changed'):
            sdk.compile_project(self.project, typescript=compiler)

    def test_start_refuses_unusable_places_and_recipes(self):
        for options, message in (({'path': self.parent / 'missing/plugin'}, 'parent must already exist'), ({'recipe': 'no-such-recipe'}, 'Unknown or ambiguous recipe'),
                                 ({'recipe': 'design-shapes', 'selected_ids': ['A']}, 'does not consume a review graph')):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                sdk.initialize(**{'path': self.project, 'editor': 'figma', **options})
        recipes = self.parent / 'recipes'
        recipes.mkdir()
        shutil.copyfile(sdk.RECIPES / 'design-shapes.ts', recipes / 'shapes.ts')
        (recipes / 'design-examples.graph.json').symlink_to(sdk.RECIPES / 'design-examples.graph.json')
        (recipes / 'linked.ts').symlink_to(recipes / 'shapes.ts')
        row = {'id': 'design-shapes', 'entry': 'shapes.ts', 'editorType': 'figma', 'designGraph': 'design-examples.graph.json'}
        with patch.object(sdk, 'RECIPES', recipes):
            for change, message in (({'entry': '../shapes.ts'}, 'Unsafe recipe entry'), ({'entry': 'linked.ts'}, 'Unsafe recipe entry'), ({}, 'visual graph cannot be a symlink')):
                (recipes / 'manifest.json').write_text(json.dumps({'recipes': [{**row, **change}]}))
                with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                    sdk.initialize(self.project, 'figma', recipe='design-shapes')
            (recipes / 'design-examples.graph.json').unlink()
            shutil.copyfile(ROOT / 'library/figma-recipes/design-examples.graph.json', recipes / 'design-examples.graph.json')
            (recipes / 'manifest.json').write_text(json.dumps({'recipes': [{**row, 'runtimeHelpers': 'linked.ts'}]}))
            with self.assertRaisesRegex(ValueError, 'Unsafe recipe helpers'):
                sdk.initialize(self.project, 'figma', recipe='design-shapes')
        self.assertFalse(self.project.exists())

    def test_check_names_each_changed_project_pin(self):
        compiler = fake_typescript(self.parent)
        sdk.initialize(self.project, 'figma', recipe='design-component-properties')
        metadata = json.loads((self.project / 'sdk-project.json').read_text())
        design = metadata['recipeDesign']
        for name, value, message in (
                ('vendor/source.json', {}, 'typings provenance differs'),
                ('sdk-project.json', {**metadata, 'typescript': '1.0.0'}, 'Unexpected TypeScript version'),
                ('sdk-project.json', {**metadata, 'recipeDesign': None}, 'must retain its authored visual graph'),
                ('sdk-project.json', {**metadata, 'recipeDesign': {**design, 'graph': 'other.json'}}, 'Unexpected recipe visual graph projection paths'),
                ('sdk-project.json', {**metadata, 'recipeDesign': {**design, 'graphSha256': '0' * 64}}, 'projection changed; regenerate'),
                ('sdk-project.json', {**metadata, 'recipe': None}, 'cannot declare a recipe visual graph'),
                ('sdk-project.json', {**metadata, 'runtimeHelpers': {'path': 'other.js'}}, 'Unexpected recipe helper path')):
            path = self.project / name
            original = path.read_bytes()
            path.write_text(json.dumps(value))
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                sdk.compile_project(self.project, typescript=compiler)
            path.write_bytes(original)
        for options in ({'version': '1.0.0'}, {'name': 'other'}):
            with self.assertRaisesRegex(ValueError, 'Compiler must be TypeScript'):
                sdk.compile_project(self.project, typescript=fake_typescript(self.parent, **options))
        self.assertEqual(sdk.compile_project(self.project, typescript=fake_typescript(self.parent))['status'], 'typechecked')

    @unittest.skipUnless(os.environ.get('FIGMA_SDK_TEST_TYPESCRIPT'), 'Set FIGMA_SDK_TEST_TYPESCRIPT to pinned lib/tsc.js for real compilation')
    def test_real_compiler_all_editors_and_rejects_invalid_api(self):
        compiler = os.environ['FIGMA_SDK_TEST_TYPESCRIPT']
        self.assertEqual(sdk.EDITORS, ('figma',))
        for editor in sdk.EDITORS:
            project = self.parent / editor
            sdk.initialize(project, editor)
            sdk.compile_project(project, build=True, typescript=compiler)
            self.assertTrue((project / 'dist/code.js').is_file())
            self.assertNotIn('declare const', (project / 'dist/code.js').read_text())
        invalid = self.parent / 'figma'
        (invalid / 'src/code.ts').write_text('figma.thisMemberDoesNotExist();\n')
        with self.assertRaisesRegex(ValueError, 'compilation failed'):
            sdk.compile_project(invalid, typescript=compiler)
        (invalid / 'src/code.ts').write_text('export const value = 1;\n')
        with self.assertRaisesRegex(ValueError, 'compilation failed'):
            sdk.compile_project(invalid, typescript=compiler)
        (invalid / 'vendor/plugin-api.d.ts').write_text('interface PluginAPI {}\n')
        with self.assertRaisesRegex(ValueError, 'Pinned typings changed'):
            sdk.compile_project(invalid, typescript=compiler)


if __name__ == '__main__':
    unittest.main()
