#!/usr/bin/env python3
"""Compile reviewed Design recipes and statically share production property helpers."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

LIBRARY = Path(__file__).resolve().parent
ROOT = LIBRARY.parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from design_system import compile_design
from workspace_recipes import design_recipes, registered_actions
from design_type_review_graph import build_graph as build_type_review_graph
import recipe_design_graph as design_graph
from review_graph import project_graph, selection_sha256, typescript_projection


def digest(data):
    return hashlib.sha256(data).hexdigest()


def copied(source, folder):
    return Path(shutil.copy(source, folder))


def compile_scripts(compiler, folder, output, declarations, sources, *flags):
    subprocess.run(['node', str(compiler), '--ignoreConfig', '--strict', '--target', 'ES2020', '--lib', 'ES2020',
        '--module', 'commonjs', '--verbatimModuleSyntax', '--noEmitOnError', '--rootDir', str(folder), '--outDir', str(folder / 'out'), *flags,
        *map(str, declarations), *map(str, sources)], check=True)
    subprocess.run(['node', str(LIBRARY / 'join.cjs'), str(output),
        *(str(folder / 'out' / (source.stem + '.js')) for source in sources)], check=True)


def build(compiler):
    compiler = Path(compiler).resolve()
    package = json.loads((compiler.parent.parent / 'package.json').read_text())
    if package.get('name') != 'typescript' or package.get('version') != '7.1.2' or compiler.name != 'tsc.js':
        raise ValueError('Use the pinned TypeScript 7.1.2 lib/tsc.js')
    runtime = (ROOT / 'figma-bridge/code.js').read_text()
    visual_graph_path = design_graph.GRAPH_PATH
    visual_graph_raw = visual_graph_path.read_bytes()
    visual_graph = design_graph.parse_graph(visual_graph_raw)
    design_graph.validate_graph(visual_graph)
    complete_visual_projection = design_graph.typescript_projection(visual_graph)
    component_payload = design_graph.payload_projection(visual_graph)
    payload_path = ROOT / 'tests/fixtures/declared-component-properties.json'
    payload_path.parent.mkdir(parents=True, exist_ok=True)
    payload_path.write_text(component_payload, encoding='utf-8')
    names = ['metadata', 'info', 'bindOwnedLabelProperty', 'validateDeclaredComponentProperties',
             'hasValidPropertyKey', 'resolveCollisionSafePropertyName', 'addDeclaredPropertySafely',
             'markComponentSlot', 'markImportedInstanceSlots', 'bindDeclaredComponentProperties', 'applyDeclaredInstanceProperties']
    starts = list(re.finditer(r'^(?:async )?function ([A-Za-z0-9_]+)\(', runtime, re.M))
    functions = []
    for name in names:
        hits = [i for i, match in enumerate(starts) if match.group(1) == name]
        if len(hits) != 1:
            raise ValueError('Expected one production helper ' + name)
        index = hits[0]
        end = starts[index + 1].start() if index + 1 < len(starts) else len(runtime)
        functions.append(runtime[starts[index].start():end].rstrip())
    fixture = json.loads(component_payload)
    payload = compile_design(fixture)
    helpers = 'const KEY="draftmaru";\nconst PAYLOAD=' + json.dumps(payload, ensure_ascii=False) + ';\n' + '\n\n'.join(functions) + '\n'
    helpers_path = LIBRARY / 'component-properties.helpers.js'
    helpers_path.write_text(helpers)
    assert all(helpers.count(function) == 1 for function in functions)
    assert 'importDesign(' not in helpers and 'figma.createPage(' not in helpers and '.remove(' not in helpers
    subprocess.run(['node', '--check', str(helpers_path)], check=True)
    rows = []
    ids = registered_actions()
    sdk_graph_recipes = []
    sdk_entries = [row for row in design_recipes(LIBRARY) if row.get('editorType') == 'figma'
                   and row.get('reviewGraph') is True and row.get('requiresFileKey') is True
                   and row.get('id') not in ids]
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory).resolve()
        globals = temp / 'globals.d.ts'
        globals.write_text('declare const figma: PluginAPI;\n')
        declarations = [ROOT / 'library/figma-api/plugin-api.d.ts', globals]
        for recipe in sdk_entries:
            if recipe.get('entry') != 'design-type-review.ts':
                raise ValueError('Unexpected file-scoped graph recipe; add an explicit reviewed build adapter.')
            source = LIBRARY / recipe['entry']
            graph_path = temp / 'design-type-review.graph.json'
            graph = build_type_review_graph('FILE_KEY_PLACEHOLDER', '1:1')
            graph_path.write_text(json.dumps(graph, ensure_ascii=False, sort_keys=True, indent=2) + '\n')
            projected_graph, graph_sha = project_graph(graph_path, [])
            projection = typescript_projection(projected_graph, graph_sha)
            graph_types = temp / 'review-graph.ts'
            graph_types.write_text(projection)
            output = temp / 'design-type-review.js'
            visuals = temp / 'design-type-review-visuals.ts'
            visual_projection = design_graph.typescript_projection(visual_graph, {recipe['id']})
            visuals.write_text(visual_projection, encoding='utf-8')
            compile_scripts(compiler, temp, output, declarations, [graph_types, visuals, copied(source, temp)])
            code = output.read_bytes()
            scope = json.loads(next(node['detail'] for node in graph['nodes'] if node['id'] == 'scope:lab'))
            sdk_graph_recipes.append({'id': recipe['id'], 'source': source.name,
                'sourceSha256': digest(source.read_bytes()), 'graphTemplate': 'design-type-review.graph.json',
                'graphTemplateSha256': digest((LIBRARY / 'design-type-review.graph.json').read_bytes()),
                'graphProjectionSha256': digest(projection.encode()), 'graphSha256': graph_sha,
                'visualProjectionSha256': digest(visual_projection.encode()),
                'selectionSha256': selection_sha256(projected_graph),
                'priorityInventorySha256': scope['priorityInventorySha256'],
                'compiledSha256': digest(code)})
        for recipe in ids:
            source = LIBRARY / (recipe + '.ts')
            output = temp / (recipe + '.js')
            visuals = temp / (recipe + '-visuals.ts')
            visual_projection = design_graph.typescript_projection(visual_graph, {recipe})
            visuals.write_text(visual_projection, encoding='utf-8')
            shared = recipe == 'design-component-properties'
            compile_scripts(compiler, temp, output, declarations,
                            [*([copied(helpers_path, temp)] if shared else []), visuals, copied(source, temp)],
                            *(['--allowJs'] if shared else []))
            code = output.read_text()
            row = {'id': recipe, 'source': source.name, 'sourceSha256': digest(source.read_bytes()),
                   'entry': 'bundled/' + recipe + '.js',
                   'visualProjectionSha256': digest(visual_projection.encode())}
            if recipe == 'design-component-properties':
                row.update(helpers=helpers_path.name, helpersSha256=digest(helpers_path.read_bytes()),
                           productionFunctions=names,
                           productionFunctionSha256={name: digest(function.encode()) for name, function in zip(names, functions)},
                           productionSourceSha256=digest(runtime.encode()))
            assert 'figma.createPage(' not in code
            assert 'node.remove()' in code and 'owned' in code
            target = LIBRARY / row['entry']
            target.parent.mkdir(exist_ok=True)
            target.write_text(code)
            subprocess.run(['node', '--check', str(target)], check=True)
            row['jsSha256'] = digest(target.read_bytes())
            rows.append(row)
    bundle = {'schemaVersion': 1, 'typescriptVersion': '7.1.2',
        'designGraph': {'source': visual_graph_path.name, 'sourceSha256': digest(visual_graph_raw),
                        'projectionSha256': digest(complete_visual_projection.encode()),
                        'componentPayloadSource': 'tests/fixtures/declared-component-properties.json',
                        'componentPayloadSha256': digest(component_payload.encode())},
        'recipes': rows, 'sdkGraphRecipes': sdk_graph_recipes}
    (LIBRARY / 'bundle.json').write_text(json.dumps(bundle, indent=2) + '\n')
    print(f'Compiled {len(rows)} Design menu recipes and {len(sdk_graph_recipes)} scoped SDK graph recipe(s).')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--typescript', required=True, help='Trusted TypeScript 7.1.2 lib/tsc.js')
    build(parser.parse_args().typescript)
