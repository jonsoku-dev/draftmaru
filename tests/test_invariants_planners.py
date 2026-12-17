"""Seeded property checks for the planners that sit between a design source and a Figma write.

Each test states one invariant in its docstring, with an ID, and checks it through public entry points against
an expectation computed by a small reference model in this file. IDs: S = `sync_figma_tokens`, N = `native_edit`
(Python validator, prepared bundle and the JavaScript executor it feeds), F = `family_provision` / `starter_cta`,
A = `design_adoption`, T = `token_code_scope`, V = `native_value_paths`.

A test named `test_counterexample_*` is a confirmed violation kept as an expected failure: its body asserts the
invariant, so it fails today and reports an unexpected success once the source is fixed.
A failing generated case prints its seed; replay it by calling the generator with that seed.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for _extra in (ROOT / 'tools', ROOT / 'tests'):
    if str(_extra) not in sys.path:
        sys.path.insert(0, str(_extra))

import design_adoption
from design_system import compile_design
import family_provision
from figma_bridge import variable_value
import native_edit
import native_value_paths
import starter_cta
import sync_figma_tokens
import token_code_scope
from test_family_provision import sample_six_family_design

CASES = 200
SCHEMA_IDS = {name: row['id'] for name, row in json.loads((ROOT / 'library/schema-ids.json').read_text('utf-8'))['ids'].items()}
EDIT_CONTRACT = json.loads((ROOT / 'figma-bridge/edit-contract.json').read_text('utf-8'))['nodeEdits']
MAX_ROOTS = json.loads((ROOT / 'library/runtime-limits.json').read_text('utf-8'))['nativeEdit']['maxRoots']
NODE = shutil.which('node')


def float32(value):
    """The value Figma hands back for a number it stored as binary32."""
    return struct.unpack('f', struct.pack('f', value))[0]


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def tree(root):
    """Every file below `root` as relative path -> (bytes, permission bits)."""
    return {path.relative_to(root).as_posix(): (path.read_bytes(), stat.S_IMODE(path.lstat().st_mode))
            for path in sorted(Path(root).rglob('*')) if path.is_file() or path.is_symlink()}


def leaves(value, path=()):
    if isinstance(value, dict):
        for key in value:
            yield from leaves(value[key], path + (key,))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from leaves(item, path + (index,))
    else:
        yield path, value


def tampered(plan, path):
    """A copy of `plan` with exactly one leaf changed to another value of the same JSON type."""
    changed = copy.deepcopy(plan)
    holder = changed
    for key in path[:-1]:
        holder = holder[key]
    old = holder[path[-1]]
    if isinstance(old, bool):
        holder[path[-1]] = not old
    elif isinstance(old, (int, float)):
        holder[path[-1]] = old + 1
    elif isinstance(old, str):
        holder[path[-1]] = old + 'x'
    else:
        holder[path[-1]] = 'x'
    return changed


# ----------------------------------------------------------------------------------------------------------------
# S: sync_figma_tokens.sync_tokens
# ----------------------------------------------------------------------------------------------------------------

SYNC_GRAPH = {'version': 1,
              'nodes': [{'id': 'req', 'type': 'requirement', 'title': 'r', 'status': 'observed'},
                        {'id': 'S', 'type': 'screen', 'title': 'S', 'status': 'observed'}],
              'edges': [{'from': 'req', 'to': 'S', 'type': 'appears on'}]}
FONTS = ('Inter', 'Noto Sans', 'IBM Plex Mono', 'Arial')


def quarter(amount):
    """Source text of a multiple of 1/4 without exponent or trailing zeros."""
    return ('%.2f' % amount).rstrip('0').rstrip('.')


def sync_design(seed):
    """A random design: direct colour, dimension (px and rem), number and font tokens plus aliases of them."""
    rng = random.Random(seed)
    tokens = {'palette': {'$type': 'color'}, 'space': {'$type': 'dimension'}, 'ratio': {'$type': 'number'}}
    for index in range(rng.randint(1, 3)):
        tokens['palette'][f'c{index}'] = {'$value': '#%06X' % rng.randrange(1 << 24)}
    for index in range(rng.randint(1, 3)):
        tokens['space'][f's{index}'] = {'$value': quarter(rng.randint(0, 96) / 4) + rng.choice(['px', 'rem'])}
    for index in range(rng.randint(0, 2)):
        tokens['ratio'][f'n{index}'] = {'$value': rng.choice([rng.randint(-5, 50), rng.randint(-40, 400) / 8])}
    if len(tokens['ratio']) == 1:
        del tokens['ratio']
    if rng.random() < 0.5:
        tokens['font'] = {'$type': 'fontFamily', 'body': {'$value': rng.choice(FONTS)}}
    tokens['color'] = {'$type': 'color', 'brand': {'$value': '{palette.c0}'}}
    if rng.random() < 0.5:
        tokens['gap'] = {'$type': 'dimension', '$value': '{space.s0}'}
    variant = {'padding': 'gap' if 'gap' in tokens else 'space.s0', 'background': 'color.brand'}
    return {'version': 1, 'tokens': tokens, 'components': {'card': {'variants': {'primary': variant}}},
            'screens': [{'id': 'S', 'title': 'Start', 'trace': ['req'],
                         'elements': [{'kind': 'component', 'component': 'card', 'variant': 'primary', 'text': 'Card'}]}]}


def token_leaf(design, path):
    target = design['tokens']
    for part in path.split('.'):
        target = target[part]
    return target


def color_channels(rng, byte_values):
    """One 8-bit colour as Figma may export it: each channel either the double or its float32 neighbour."""
    return {key: (byte / 255 if rng.random() < 0.5 else float32(byte / 255)) for key, byte in zip('rgba', byte_values)}


def color_bytes(channels):
    return [round(channels.get(key, 1) * 255) for key in 'rgba']


def native_equal(kind, left, right):
    """Reference equality of two exported values: colours by their 8-bit bytes, everything else exactly."""
    return color_bytes(left) == color_bytes(right) if kind == 'color' else left == right


def sync_edits(seed, resolved):
    """Random new native values for about half of the direct tokens (always representable in the source)."""
    rng = random.Random(seed ^ 0xF16A)
    values = {}
    for path, token in resolved['tokens'].items():
        if token['alias'] or rng.random() < 0.5:
            continue
        if token['type'] == 'color':
            alpha = 255 if rng.random() < 0.8 else rng.randrange(256)
            values[path] = color_channels(rng, [rng.randrange(256), rng.randrange(256), rng.randrange(256), alpha])
        elif token['type'] == 'dimension':
            amount = rng.randint(0, 400) / 4
            values[path] = int(amount) if amount == int(amount) and rng.random() < 0.5 else amount
        elif token['type'] == 'number':
            values[path] = rng.choice([rng.randint(-9, 99), rng.randint(-80, 800) / 8])
        else:
            values[path] = rng.choice(FONTS)
    return values


def sync_export(resolved, digest, values=None, tag='main'):
    """A bridge export of the imported page: one variable per token, aliases as VARIABLE_ALIAS."""
    variables = []
    for path, token in resolved['tokens'].items():
        kind, value = variable_value(token)
        if token['alias']:
            value = {'type': 'VARIABLE_ALIAS', 'id': f'{tag}:variable:{token["alias"]}'}
        elif values and path in values:
            value = values[path]
        variables.append({'id': f'{tag}:variable:{path}', 'semantic_id': path, 'name': path.replace('.', '/'),
                          'resolvedType': kind, 'variableCollectionId': f'{tag}:collection',
                          'valuesByMode': {'default': value}})
    return {'format': SCHEMA_IDS['readback'],
            'pages': [{'id': f'{tag}:page', 'source_sha256': digest,
                       'declared_metadata': {'collection_id': f'{tag}:collection'}, 'children': []}],
            'variables': variables,
            'collections': [{'id': f'{tag}:collection', 'defaultModeId': 'default',
                             'modes': [{'modeId': 'default', 'name': 'Mode 1'}]}]}


class SyncBench:
    """Runs `sync_tokens` on in-memory inputs inside one temporary directory."""

    def __init__(self, base):
        self.base, self.count = Path(base).resolve(), 0

    def stage(self, design, resolved_text=None):
        self.count += 1
        work = self.base / f'run{self.count}'
        work.mkdir()
        resolved = compile_design(design)
        (work / 'design.json').write_text(json.dumps(design), encoding='utf-8')
        (work / 'resolved.json').write_text(resolved_text or json.dumps(resolved), encoding='utf-8')
        (work / 'graph.json').write_text(json.dumps(SYNC_GRAPH), encoding='utf-8')
        return work, resolved, sha256((work / 'resolved.json').read_bytes())

    def run(self, work, before, after, check_inputs=False):
        (work / 'before.json').write_text(json.dumps(before), encoding='utf-8')
        (work / 'after.json').write_text(json.dumps(after), encoding='utf-8')
        inputs = tree(work) if check_inputs else None
        report = sync_figma_tokens.sync_tokens(work / 'design.json', work / 'resolved.json', work / 'before.json',
                                               work / 'after.json', 'main:page', work / 'graph.json', work / 'out')
        files = {name: data for name, (data, _mode) in tree(work / 'out').items()}
        untouched = check_inputs and inputs == {name: row for name, row in tree(work).items() if not name.startswith('out/')}
        return report, files, untouched


def sync_plan_problems(design, resolved, wanted, report, out_design):
    """Reference check of one plan: every way the output fails to be `design` moved to the `wanted` values."""
    problems = []
    out_resolved = compile_design(out_design)
    expected_changes = set()
    for path, token in resolved['tokens'].items():
        new = out_resolved['tokens'][path]
        if token['alias']:
            if new['alias'] != token['alias'] or token_leaf(out_design, path) != token_leaf(design, path):
                problems.append(f'alias {path} was rewritten')
            continue
        original = variable_value(token)[1]
        target = wanted.get(path, original)
        if not native_equal(token['type'], variable_value(new)[1], target):
            problems.append(f'{path}: output exports {variable_value(new)[1]!r}, Figma holds {target!r}')
        if not native_equal(token['type'], original, target):
            expected_changes.add(path)
        if token['type'] == 'dimension' and new['value'][-2:] != token['value'][-2:]:
            problems.append(f'{path}: unit changed from {token["value"]} to {new["value"]}')
    listed = [change['token'] for change in report['changes']]
    if sorted(listed) != sorted(expected_changes):
        problems.append(f'changes list {sorted(listed)} != changed tokens {sorted(expected_changes)}')
    patched = copy.deepcopy(design)
    for change in report['changes']:
        if change['before'] != token_leaf(design, change['token'])['$value']:
            problems.append(f'{change["token"]}: reported before value is not the source value')
        if change['after'] != token_leaf(out_design, change['token'])['$value']:
            problems.append(f'{change["token"]}: reported after value is not the written value')
        token_leaf(patched, change['token'])['$value'] = change['after']
    if patched != out_design:
        problems.append('something other than the $value of a changed token differs')
    return problems


class SyncFigmaTokensInvariants(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bench = SyncBench(self.tmp.name)

    def forward(self, seed, check_inputs=False):
        design = sync_design(seed)
        work, resolved, digest = self.bench.stage(design)
        wanted = sync_edits(seed, resolved)
        report, files, untouched = self.bench.run(work, sync_export(resolved, digest),
                                                  sync_export(resolved, digest, wanted), check_inputs)
        return design, resolved, wanted, report, files, untouched

    def test_plan_moves_the_source_exactly_to_the_edited_figma_values(self):
        """S1: the written design.json is the input design with only the `$value` of the edited direct tokens
        replaced, it compiles to exactly the edited Figma values (unit kept), `changes` lists exactly those
        tokens, the inputs are not modified, and the receipt hashes are the hashes of the files written."""
        edits = 0
        for seed in range(CASES):
            with self.subTest(seed=seed):
                design, resolved, wanted, report, files, untouched = self.forward(seed, check_inputs=True)
                out_design = json.loads(files['design.json'])
                self.assertEqual(sync_plan_problems(design, resolved, wanted, report, out_design), [])
                self.assertTrue(untouched, 'an input file was modified')
                self.assertEqual(json.loads(files['resolved.json']), compile_design(out_design))
                self.assertEqual(report['receipt']['artifacts'],
                                 {name: sha256(data) for name, data in files.items() if name != 'impact.json'})
                self.assertEqual(json.loads(files['impact.json']), report)
                edits += len(report['changes'])
        self.assertGreater(edits, CASES)
        # Negative control: the reference check notices a plan that lands on a different value or hides a change.
        design, resolved, wanted, report, files, _ = next(row for row in map(self.forward, range(CASES)) if row[3]['changes'])
        out_design = json.loads(files['design.json'])
        path = report['changes'][0]['token']
        kind = resolved['tokens'][path]['type']
        other = {'r': 0, 'g': 0, 'b': 0, 'a': 0} if kind == 'color' else 'Other' if kind == 'fontFamily' else 1000.25
        self.assertTrue(sync_plan_problems(design, resolved, {**wanted, path: other}, report, out_design))
        self.assertTrue(sync_plan_problems(design, resolved, wanted, {**report, 'changes': report['changes'][1:]}, out_design))

    def test_unchanged_export_is_an_empty_plan_for_either_colour_encoding(self):
        """S2: before == after gives no changes and the same design, also when every colour channel of each
        export is independently the double or the float32 encoding of its byte."""
        for seed in range(CASES):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                design = sync_design(seed)
                work, resolved, digest = self.bench.stage(design)

                def encoded():
                    return {path: color_channels(rng, color_bytes(variable_value(token)[1]))
                            for path, token in resolved['tokens'].items() if token['type'] == 'color' and not token['alias']}
                report, files, _ = self.bench.run(work, sync_export(resolved, digest, encoded()),
                                                  sync_export(resolved, digest, encoded()))
                self.assertEqual(report['changes'], [])
                self.assertEqual(json.loads(files['design.json']), design)

    def test_reverse_plan_restores_the_original_figma_values(self):
        """S3: syncing A -> B and then, from that output, B -> A lists the same tokens with before/after swapped
        and yields a design that exports exactly the original values."""
        for seed in range(CASES):
            with self.subTest(seed=seed):
                design, resolved, wanted, report, files, _ = self.forward(seed)
                moved = json.loads(files['design.json'])
                work, moved_resolved, digest = self.bench.stage(moved, files['resolved.json'].decode('utf-8'))
                original = {path: variable_value(token)[1] for path, token in resolved['tokens'].items() if not token['alias']}
                back, back_files, _ = self.bench.run(work, sync_export(moved_resolved, digest, wanted),
                                                     sync_export(moved_resolved, digest, original))
                self.assertEqual([(row['token'], row['before']) for row in back['changes']],
                                 [(row['token'], row['after']) for row in report['changes']])
                restored = compile_design(json.loads(back_files['design.json']))
                for path, token in resolved['tokens'].items():
                    self.assertTrue(native_equal(token['type'], variable_value(restored['tokens'][path])[1],
                                                 variable_value(token)[1]), path)

    def test_plan_ignores_list_order_and_everything_outside_the_selected_collection(self):
        """S4: shuffling the export lists, adding another page with its own collection and variables, changing
        those between the two exports, and changing the selected page's layers leaves the written design,
        resolved tokens, CSS and dependency files byte-identical and `changes` equal."""
        stable = ('design.json', 'resolved.json', 'dependencies.json', 'assets/tokens.css', 'assets/components.css')
        for seed in range(CASES):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                design = sync_design(seed)
                work, resolved, digest = self.bench.stage(design)
                wanted = sync_edits(seed, resolved)
                before, after = sync_export(resolved, digest), sync_export(resolved, digest, wanted)
                base_report, base_files, _ = self.bench.run(work, before, after)
                noisy = []
                for export, shade in ((before, 0.25), (after, 0.75)):
                    export = copy.deepcopy(export)
                    export['pages'][0]['children'] = [{'id': f'9:{rng.randrange(99)}', 'name': str(shade)}]
                    export['pages'].append({'id': 'other:page', 'source_sha256': 'f' * 64,
                                            'declared_metadata': {'collection_id': 'other:collection'}, 'children': []})
                    export['collections'].append({'id': 'other:collection', 'defaultModeId': 'm',
                                                  'modes': [{'modeId': 'm', 'name': 'Mode 1'}]})
                    export['variables'].append({'id': 'other:variable', 'name': 'palette/c0', 'resolvedType': 'FLOAT',
                                                'variableCollectionId': 'other:collection', 'valuesByMode': {'m': shade}})
                    for key in ('pages', 'collections', 'variables'):
                        rng.shuffle(export[key])
                    noisy.append(export)
                work, _, _ = self.bench.stage(design)
                report, files, _ = self.bench.run(work, *noisy)
                self.assertEqual(report['changes'], base_report['changes'])
                for name in stable:
                    self.assertEqual(files[name], base_files[name], name)
                self.assertTrue(report['ignored_changes']['outside_selected_collection_paths'])
        # Negative control: one more in-scope edit does change the written design.
        design = sync_design(0)
        work, resolved, digest = self.bench.stage(design)
        _, files, _ = self.bench.run(work, sync_export(resolved, digest),
                                     sync_export(resolved, digest, {'palette.c0': {'r': 0, 'g': 0, 'b': 0, 'a': 1}}))
        self.assertNotEqual(json.loads(files['design.json']), design)

    def test_a_figma_string_never_reaches_tokens_css_as_css_structure(self):
        """S5: a font-family string read from Figma is either refused (ValueError, no output directory) or
        written as exactly one declaration: the stylesheet equals the baseline with only that value replaced
        and the value has no character that can end or open a CSS construct. Plain names are not refused."""
        fragments = [';', '}', '{', '; } * { color: red', '\n', '\r', '\f', '*/', '/*', '</style>', '"', "'", '\\',
                     'url(x)', 'var(--x)', '(', ')', '[', ']', ',', ':', '<', '>', '/', '\t', '\x00', '\u2028',
                     '\x7f', '\x85', '!important', '@import', '\\3b ', '\u037e']
        design = {'version': 1, 'tokens': {'font': {'$type': 'fontFamily', 'body': {'$value': 'Inter'}},
                                           'palette': {'$type': 'color', 'c0': {'$value': '#AABBCC'}}},
                  'components': {'card': {'variants': {'primary': {'font-family': 'font.body', 'background': 'palette.c0'}}}},
                  'screens': sync_design(0)['screens']}
        work, resolved, digest = self.bench.stage(design)
        _, base_files, _ = self.bench.run(work, sync_export(resolved, digest), sync_export(resolved, digest))
        base_css = base_files['assets/tokens.css'].decode('utf-8')
        self.assertEqual(base_css.count('--font-body: Inter;'), 1)
        accepted = refused = 0
        for seed in range(CASES):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                plain = rng.random() < 0.25
                value = ' '.join(rng.choice(['Noto', 'Sans', 'IBM', 'Plex', 'Mono', 'Display2']) for _ in range(rng.randint(1, 3)))
                if not plain:
                    at = rng.randint(0, len(value))
                    value = value[:at] + rng.choice(fragments) + value[at:]
                work, resolved, digest = self.bench.stage(design)
                try:
                    _, files, _ = self.bench.run(work, sync_export(resolved, digest),
                                                 sync_export(resolved, digest, {'font.body': value}))
                except ValueError:
                    self.assertFalse(plain, f'plain font name refused: {value!r}')
                    self.assertFalse((work / 'out').exists(), 'a refused plan left an output directory')
                    refused += 1
                    continue
                css = files['assets/tokens.css'].decode('utf-8')
                self.assertEqual(css, base_css.replace('--font-body: Inter;', f'--font-body: {value};'), repr(value))
                self.assertIsNone(re.search(r'[;{}()\[\]"\'\\<>@!\x00-\x1f\x7f\x85\u2028\u2029]|/\*|\*/', value), repr(value))
                accepted += 1
        self.assertGreater(accepted, 20)
        self.assertGreater(refused, 20)

    @unittest.expectedFailure
    def test_counterexample_float32_readback_of_a_fractional_number_is_called_stale(self):
        """S6 (violated): an unchanged export is an empty plan whichever way Figma encodes the unchanged value.

        Input: token `space.a = 12.1px`; both exports carry 12.100000381469727, the binary32 value Figma
        returns for a FLOAT variable set to 12.1 (colours already accept that encoding, see S2).
        Expected: no changes. Observed: ValueError `stale baseline token value: space.a`; the same happens
        for `1.1rem` (17.600000381469727) and the number `0.1`. Values exact in binary32 (12, 12.5) work.
        Why it matters: a designer who imported a design with any fractional size cannot sync a later edit
        from Figma at all; the tool reports the untouched baseline as stale."""
        design = {'version': 1, 'tokens': {'space': {'$type': 'dimension', 'a': {'$value': '12.1px'}}},
                  'components': {'card': {'variants': {'primary': {'padding': 'space.a'}}}},
                  'screens': sync_design(0)['screens']}
        work, resolved, digest = self.bench.stage(design)
        export = sync_export(resolved, digest, {'space.a': float32(12.1)})
        report, _files, _ = self.bench.run(work, export, export)
        self.assertEqual(report['changes'], [])


# ----------------------------------------------------------------------------------------------------------------
# N: native_edit (Python validator, prepared bundle, JavaScript executor)
# ----------------------------------------------------------------------------------------------------------------

NODE_DRIVER = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const out = [];
  if (input.mode === 'validate') {
    // "Accepted by the executor's validator" is observed as: the run gets as far as the file/page scope check.
    const source = fs.readFileSync(path.join(input.root, 'figma-bridge/native_edit.js'), 'utf8');
    for (const text of input.plans) {
      let calls = 0;
      const figma = { fileKey: 'another-file', currentPage: { id: '0:0' },
        getNodeByIdAsync: async () => { calls++; return null; } };
      const context = vm.createContext({ NATIVE_EDIT_SHA256: 'x', NATIVE_EDIT_PLAN_SCHEMA: input.schema });
      vm.runInContext(source, context);
      let message = 'RETURNED';
      try { await context.runNativeEdit(figma, JSON.parse(text)); } catch (error) { message = String(error && error.message || error); }
      out.push([message, calls]);
    }
  } else {
    // Load a prepared bundle the way Figma does and report the constants the plugin would execute.
    for (const file of input.bundles) {
      const context = vm.createContext({ figma: { showUI() {}, ui: {} }, __html__: '' });
      vm.runInContext(fs.readFileSync(file, 'utf8'), context);
      out.push(vm.runInContext('JSON.stringify({plan: NATIVE_EDIT_PLAN, sha: NATIVE_EDIT_SHA256, session: NATIVE_EDIT_SESSION})', context));
    }
  }
  process.stdout.write(JSON.stringify(out));
})();
"""
JS_ACCEPTED = 'Wrong native edit file or page'
TEXT_FIELDS = ('fontSize', 'fontFamily', 'color')
COLOR_FIELDS = ('backgroundColor', 'color')


def node(payload):
    result = subprocess.run([NODE, '-e', NODE_DRIVER], input=json.dumps(payload), capture_output=True, text=True,
                            encoding='utf-8', timeout=60, check=True)
    return json.loads(result.stdout)


def edit_plan(edits):
    return {'schema': SCHEMA_IDS['nativeEditPlan'], 'file_key': 'file', 'page_id': '1:1', 'edits': edits}


def edit_value(rng, field, valid):
    """A value for `field`: a valid one, or a near miss that both validators are specified to refuse."""
    if field == 'fontFamily':
        if valid:
            return rng.choice(['Inter', 'Noto Sans', 'IBM Plex Mono', 'x' * 200, 'a(b)', 'Hiragino \u89d2\u30b4', 'A\x7fB', 'a\u200bb'])
        return rng.choice(['', ' Inter', 'Inter ', '   ', 'A, B', 'a;b', 'a:b', 'a{b', 'a}b', 'a\\b', 'a"b', "a'b", 'a<b',
                           'a>b', 'a/b', 'a\tb', 'a\nb', 'x' * 201, '\u00a0Inter', 'Inter\u3000', 12, None, ['Inter']])
    if field in COLOR_FIELDS:
        color = {key: rng.choice([0, 1, rng.randrange(256) / 255, rng.random()]) for key in 'rgb'}
        if valid:
            return {**color, **rng.choice([{}, {'a': 1}, {'a': 1.0}])}
        return rng.choice([{**color, 'a': 0.5}, {**color, 'a': 0}, {**color, 'r': 1.5}, {**color, 'g': -0.1},
                           {key: color[key] for key in 'rg'}, {**color, 'x': 1}, {**color, 'b': '0.5'},
                           {**color, 'r': True}, [0, 0, 0], None, '#ffffff', 1])
    if valid:
        low = 0 if field != 'fontSize' else 1
        return rng.choice([rng.randint(low, 400), rng.randint(low * 4, 1600) / 4, 0.1, 1e-9, 2 ** 53 - 1, 1e300])
    return rng.choice([-1, -0.25, True, None, '12', [12], {}] + ([0, 0.0] if field == 'fontSize' else []))


def generated_edit_plan(seed):
    """1-6 edits on unique targets with one font edit per text at most; half the plans hold one near-miss value."""
    rng = random.Random(seed)
    targets = []
    for main in range(rng.randint(1, 3)):
        for field in EDIT_CONTRACT['fields']:
            if field not in TEXT_FIELDS:
                targets.append((f'{10 + main}:1', None, field))
        for text in range(rng.randint(0, 2)):
            targets.append((f'{10 + main}:{2 + text}', f'{10 + main}:1', rng.choice(['fontSize', 'fontFamily'])))
            targets.append((f'{10 + main}:{2 + text}', f'{10 + main}:1', 'color'))
    chosen = rng.sample(targets, rng.randint(1, min(6, len(targets))))
    bad = rng.randrange(len(chosen) * 2) if rng.random() < 0.5 else -1
    edits = []
    for index, (node_id, main_id, field) in enumerate(chosen):
        row = {'node_id': node_id, 'field': field, 'before': edit_value(rng, field, bad != index * 2),
               'after': edit_value(rng, field, bad != index * 2 + 1)}
        if main_id:
            row['main_id'] = main_id
        edits.append(row)
    return edit_plan(edits), bad >= 0


def python_accepts(plan):
    try:
        native_edit.validate_plan(copy.deepcopy(plan))
        return True
    except ValueError:
        return False


@unittest.skipUnless(NODE, 'node is required for the Python/JavaScript differential checks')
class NativeEditTwoValidatorInvariants(unittest.TestCase):
    def test_python_and_javascript_admit_the_same_edit_plans(self):
        """N1: on well-formed edit plans (exact keys, valid IDs, unique targets) whose values are valid or one
        near miss, `native_edit.validate_plan` accepts exactly the plans the JavaScript executor's validator
        accepts, and the executor has made no document call by the time it reaches its file/page check.
        Outside this domain: U+FEFF/U+0085 at a name's edge, astral characters, integers beyond 2**53 (see N5-N7)."""
        plans = [generated_edit_plan(seed) for seed in range(2 * CASES)]
        results = node({'mode': 'validate', 'root': str(ROOT), 'schema': SCHEMA_IDS['nativeEditPlan'],
                        'plans': [json.dumps(plan) for plan, _ in plans]})
        accepted = refused = 0
        for seed, ((plan, has_near_miss), (message, calls)) in enumerate(zip(plans, results)):
            with self.subTest(seed=seed):
                verdict = python_accepts(plan)
                self.assertEqual(verdict, not has_near_miss, 'the reference expectation and Python disagree')
                self.assertEqual(message == JS_ACCEPTED, verdict, f'JavaScript said {message!r}')
                self.assertEqual(calls, 0)
                accepted += verdict
                refused += not verdict
        self.assertGreater(accepted, CASES // 2)
        self.assertGreater(refused, CASES // 2)

    def test_edit_count_limit_is_one_number_in_python_json_and_javascript(self):
        """N2: both validators accept exactly 1..maxEdits edits, where maxEdits is the number in
        figma-bridge/edit-contract.json; one more is refused, never truncated."""
        limit = EDIT_CONTRACT['maxEdits']

        def plan(count):
            return edit_plan([{'node_id': f'7:{index}', 'field': 'paddingLeft', 'before': 0, 'after': 1} for index in range(count)])
        counts = [0, 1, limit - 1, limit, limit + 1, limit * 2]
        results = node({'mode': 'validate', 'root': str(ROOT), 'schema': SCHEMA_IDS['nativeEditPlan'],
                        'plans': [json.dumps(plan(count)) for count in counts]})
        for count, (message, _calls) in zip(counts, results):
            with self.subTest(count=count):
                self.assertEqual(python_accepts(plan(count)), 1 <= count <= limit)
                self.assertEqual(message == JS_ACCEPTED, 1 <= count <= limit, message)

    def test_prepared_bundle_executes_exactly_the_bytes_that_were_hashed(self):
        """N3: for any accepted plan file, however it is formatted, `prepare` reports sha256(file bytes), copies
        those bytes unchanged, and the plan constant the plugin would execute equals the parsed file. Two
        prepares of one file differ only in the random 32-hex session nonce. Nothing is executed by `prepare`."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            cases = []
            for seed in range(24):
                rng = random.Random(seed)
                plan = next(plan for plan, bad in map(generated_edit_plan, range(seed * 40, seed * 40 + 40)) if not bad)
                raw = json.dumps(plan, indent=rng.choice([None, 2, 4]), ensure_ascii=rng.random() < 0.5,
                                 sort_keys=rng.random() < 0.5).encode('utf-8') + rng.choice([b'', b'\n', b' \n\n'])
                (base / f'plan{seed}.json').write_bytes(raw)
                outs = [base / f'bundle{seed}{suffix}' for suffix in 'ab']
                reports = [native_edit.prepare(base / f'plan{seed}.json', out) for out in outs]
                cases.append((seed, raw, outs, reports))
            evaluated = [json.loads(text) for text in node({'mode': 'bundle', 'bundles': [
                str(out / 'code.js') for _seed, _raw, outs, _reports in cases for out in outs]})]
            sessions = set()
            for index, (seed, raw, outs, reports) in enumerate(cases):
                with self.subTest(seed=seed):
                    scrubbed = []
                    for out, report, loaded in zip(outs, reports, evaluated[index * 2:index * 2 + 2]):
                        self.assertEqual(report['plan_sha256'], sha256(raw))
                        self.assertEqual(report['status'], 'prepared-not-executed')
                        self.assertEqual((out / 'native-edit-plan.json').read_bytes(), raw)
                        self.assertEqual(loaded['sha'], sha256(raw))
                        self.assertEqual(loaded['plan'], json.loads(raw))
                        self.assertRegex(loaded['session'], r'\A[0-9a-f]{32}\Z')
                        sessions.add(loaded['session'])
                        scrubbed.append({name: data.replace(loaded['session'].encode(), b'<session>')
                                         for name, (data, _mode) in tree(out).items()})
                    self.assertEqual(scrubbed[0], scrubbed[1])
            self.assertEqual(len(sessions), len(cases) * 2, 'a session nonce repeated')
            # Negative control: a bundle whose embedded plan differs by one character is noticed.
            seed, raw, outs, _ = cases[0]
            code = (outs[0] / 'code.js').read_text('utf-8')
            forged_code, count = re.subn(r'("file_key":\s*)"file"', r'\1"fill"', code)
            self.assertGreaterEqual(count, 1)
            (base / 'forged.js').write_text(forged_code, encoding='utf-8')
            forged = json.loads(node({'mode': 'bundle', 'bundles': [str(base / 'forged.js')]})[0])
            self.assertNotEqual(forged['plan'], json.loads(raw))

    @unittest.expectedFailure
    def test_counterexample_font_name_accepted_by_python_is_refused_by_the_executor(self):
        """N5 (violated): a plan `validate_plan` accepts is not refused by the executor's own validator.

        Input: one fontFamily edit whose new name is 'Inter' + U+FEFF, or 101 astral characters
        (101 code points, 202 UTF-16 units). Observed: Python accepts both (str.strip() keeps U+FEFF and len()
        counts code points); JavaScript throws 'Unsupported, duplicate or invalid native edit' (trim() strips
        U+FEFF and .length counts UTF-16 units). Expected: one verdict.
        Why it matters: `prepare` builds and hashes a bundle that can only fail inside Figma with a generic
        message. It fails closed (nothing is written), and such font names are unlikely in practice."""
        names = ['Inter\ufeff', '\U0001F600' * 101]
        plans = [edit_plan([{'node_id': '2:2', 'main_id': '2:1', 'field': 'fontFamily', 'before': 'Inter', 'after': name}])
                 for name in names]
        results = node({'mode': 'validate', 'root': str(ROOT), 'schema': SCHEMA_IDS['nativeEditPlan'],
                        'plans': [json.dumps(plan) for plan in plans]})
        for plan, (message, _calls) in zip(plans, results):
            self.assertEqual(python_accepts(plan), message == JS_ACCEPTED, message)

    @unittest.expectedFailure
    def test_counterexample_integer_beyond_2_53_is_hashed_as_one_number_and_executed_as_another(self):
        """N6 (violated): the plan the plugin executes equals the plan whose bytes were hashed (N3).

        Input: `{"node_id": "2:1", "field": "paddingLeft", "before": 16, "after": 9007199254740993}`.
        Observed: Python validates and hashes the integer 9007199254740993; the bundle's JavaScript constant is
        9007199254740992. Expected: equal, or the plan refused.
        Why it matters: only as a gap in the "hash covers what runs" claim; no sane padding is that large."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            plan = edit_plan([{'node_id': '2:1', 'field': 'paddingLeft', 'before': 16, 'after': 2 ** 53 + 1}])
            (base / 'plan.json').write_text(json.dumps(plan), encoding='utf-8')
            native_edit.prepare(base / 'plan.json', base / 'bundle')
            loaded = json.loads(node({'mode': 'bundle', 'bundles': [str(base / 'bundle' / 'code.js')]})[0])
            self.assertEqual(loaded['plan'], plan)


class NativeEditPrepareInvariants(unittest.TestCase):
    def test_plan_byte_bound_is_exact_and_refuses_instead_of_truncating(self):
        """N4: a node-edit plan file of exactly 128,000 bytes is prepared with all of its bytes; one byte more
        is refused with ValueError before the output directory exists."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            body = json.dumps(edit_plan([{'node_id': '2:1', 'field': 'paddingLeft', 'before': 16, 'after': 24}])).encode()
            for size, accepted in ((127_999, True), (128_000, True), (128_001, False), (256_000, False)):
                with self.subTest(size=size):
                    raw = body + b' ' * (size - len(body))
                    (base / f'plan{size}.json').write_bytes(raw)
                    out = base / f'bundle{size}'
                    if accepted:
                        report = native_edit.prepare(base / f'plan{size}.json', out)
                        self.assertEqual(report['plan_sha256'], sha256(raw))
                        self.assertEqual((out / 'native-edit-plan.json').read_bytes(), raw)
                    else:
                        with self.assertRaises(ValueError):
                            native_edit.prepare(base / f'plan{size}.json', out)
                        self.assertFalse(out.exists())

    @unittest.expectedFailure
    def test_counterexample_cli_crashes_on_a_huge_integer_instead_of_reporting_blocked(self):
        """N7 (violated): `native_edit.py prepare` answers any plan file with either a prepared bundle or exit 1
        and one JSON line `{"status": "blocked", "error": ...}` on stdout.

        Input: a paddingLeft edit whose `after` is the integer 1 followed by 309 zeros.
        Observed: exit 1, empty stdout, a Python traceback (`OverflowError: int too large to convert to float`).
        Expected: the blocked JSON line. Nothing is written either way.
        Why it matters: a caller that parses stdout gets nothing to parse for a file the JSON parser accepts."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            text = json.dumps(edit_plan([{'node_id': '2:1', 'field': 'paddingLeft', 'before': 16, 'after': 7}]))
            (base / 'plan.json').write_text(text.replace('"after": 7', '"after": 1' + '0' * 309), encoding='utf-8')
            result = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/native_edit.py'), 'prepare', '--plan',
                                     str(base / 'plan.json'), '--out', str(base / 'bundle')],
                                    capture_output=True, text=True, timeout=60)
            self.assertFalse((base / 'bundle').exists())
            self.assertEqual(result.returncode, 1)
            self.assertEqual(json.loads(result.stdout)['status'], 'blocked')


# ----------------------------------------------------------------------------------------------------------------
# F: family_provision and starter_cta
# ----------------------------------------------------------------------------------------------------------------

def frame_row(node_id, parent, x, y, width, height, kind='FRAME', name='Frame', key=None):
    return {'id': node_id, 'parentId': parent, 'type': kind, 'name': name, 'semanticKey': key, 'x': x, 'y': y,
            'width': width, 'height': height, 'absoluteBoundingBox': {'x': x, 'y': y, 'width': width, 'height': height}}


def discovery(file_key, page_id, rows):
    return {'schema': SCHEMA_IDS['graphNativeDiscovery'], 'fileKey': file_key, 'pageId': page_id,
            'allowed_page_ids': [page_id], 'collections': [], 'variables': [],
            'nodes': [{'id': page_id, 'parentId': '0:0', 'type': 'PAGE', 'name': 'Page', 'semanticKey': None}, *rows]}


def page_rows(seed, page_id='10:1'):
    """0-6 top-level nodes with mixed number types and negative coordinates, some with nested children."""
    rng = random.Random(seed)
    rows = []
    for index in rng.sample(range(2, 40), rng.randint(0, 6)):
        x, y = rng.choice([rng.randint(-900, 2400), rng.randint(-3600, 9600) / 4]), rng.randint(-500, 500)
        width, height = rng.choice([rng.randint(1, 1600), rng.randint(4, 6400) / 4]), rng.randint(1, 900)
        rows.append(frame_row(f'11:{index}', page_id, x, y, width, height, rng.choice(['FRAME', 'COMPONENT', 'SECTION', 'TEXT']),
                              f'Root {index}', rng.choice([None, None, f'screen/{index}'])))
        for child in range(rng.randint(0, 2)):
            rows.append(frame_row(f'12:{index * 10 + child}', f'11:{index}', x + 5000, y, 9000, 10, name='Nested'))
    return rows


def expected_roots(rows, page_id):
    """Reference model: the page's direct children, projected, in ID order."""
    fields = ('id', 'type', 'name', 'semanticKey', 'x', 'y', 'width', 'height', 'absoluteBoundingBox')
    return sorted(({field: row[field] for field in fields} for row in rows if row['parentId'] == page_id),
                  key=lambda row: row['id'])


def expected_x(roots, gap):
    return max(row['absoluteBoundingBox']['x'] + row['absoluteBoundingBox']['width'] for row in roots) + gap


class ProvisionPlanInvariants(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.count = 0
        (self.base / 'design.json').write_text(json.dumps(sample_six_family_design()), encoding='utf-8')

    def family(self, rows):
        self.count += 1
        readback, out = self.base / f'readback{self.count}.json', self.base / f'family{self.count}.json'
        readback.write_text(json.dumps(discovery('sample_file_01', '10:1', rows)), encoding='utf-8')
        result = family_provision.prepare(self.base / 'design.json', readback, 'sample_file_01', '10:1', out)
        return result, json.loads(out.read_bytes()), out

    def starter(self, rows):
        self.count += 1
        readback, out = self.base / f'readback{self.count}.json', self.base / f'starter{self.count}.json'
        readback.write_text(json.dumps(discovery('fixture', '1:1', rows)), encoding='utf-8')
        result = starter_cta.prepare(ROOT / 'apps/little-hands/design/graph.json', readback, 'fixture', '1:1', out)
        return result, json.loads(out.read_bytes()), out

    def test_family_plan_snapshots_exactly_the_page_roots_and_places_right_of_them(self):
        """F1: whatever the order of the readback rows, the family plan's `page_roots` is exactly the page's
        direct children (nested nodes excluded) in ID order with their bounds unchanged, and a new workbench
        goes to x = max(right edge) + 96, y = 0, or to (0, 0) on an empty page."""
        for seed in range(CASES):
            with self.subTest(seed=seed):
                rows = page_rows(seed)
                random.Random(seed).shuffle(rows)
                result, plan, _ = self.family(rows)
                roots = expected_roots(rows, '10:1')
                provision = plan['provision']
                self.assertEqual(provision['page_roots'], roots)
                self.assertEqual(provision['position'], {'x': expected_x(roots, 96), 'y': 0} if roots else {'x': 0, 'y': 0})
                self.assertEqual(result['position'], provision['position'])
                self.assertFalse(result['existing_workbench'])
                self.assertEqual(provision['readback_sha256'], sha256((self.base / f'readback{self.count}.json').read_bytes()))

    def test_family_plan_is_a_fixed_point_once_its_workbench_exists(self):
        """F2: after a workbench frame with the planned key sits at the planned position, planning again keeps
        that position, reports the workbench as existing and snapshots the same other roots, so the workbench
        never walks to the right on repeated runs."""
        for seed in range(0, CASES, 2):
            with self.subTest(seed=seed):
                rows = page_rows(seed)
                _, first, _ = self.family(rows)
                provision = first['provision']
                bounds = provision['workbench_bounds']
                bench = frame_row('77:1', '10:1', provision['position']['x'], provision['position']['y'],
                                  bounds['width'], bounds['height'], name='Workbench', key=provision['frame_key'])
                result, second, _ = self.family([*rows, bench])
                self.assertTrue(result['existing_workbench'])
                self.assertEqual(second['provision']['position'], provision['position'])
                self.assertEqual(second['provision']['page_roots'], provision['page_roots'])

    def test_family_plan_refuses_every_single_field_tamper(self):
        """F3: changing any one leaf of a prepared family plan makes `native_edit.validate_plan` refuse it, with
        one documented exception: the workbench display name, a free label that is fed back into the recompile."""
        _, plan, _ = self.family(page_rows(5) or [frame_row('11:2', '10:1', 0, 0, 10, 10)])
        native_edit.validate_plan(copy.deepcopy(plan))
        survivors, checked = [], 0
        for path, _value in leaves(plan):
            checked += 1
            try:
                native_edit.validate_plan(tampered(plan, path))
                survivors.append(path)
            except (ValueError, TypeError, KeyError, OSError):
                pass
        self.assertGreater(checked, 300)
        self.assertEqual(survivors, [('provision', 'contract', 'workbench', 'name')])

    def test_root_snapshot_limit_is_the_runtime_limit_and_never_truncates(self):
        """F4: both provision planners accept a page with exactly `nativeEdit.maxRoots` (library/runtime-limits.json)
        top-level nodes and list every one of them; one more is refused with ValueError and no plan file."""
        def rows(count, page_id):
            return [frame_row(f'11:{index}', page_id, index, 0, 5, 5) for index in range(count)]
        for name, planner, page_id in (('family', self.family, '10:1'), ('starter', self.starter, '1:1')):
            with self.subTest(planner=name):
                _, plan, _ = planner(rows(MAX_ROOTS, page_id))
                self.assertEqual(plan['provision']['page_roots'], expected_roots(rows(MAX_ROOTS, page_id), page_id))
                with self.assertRaises(ValueError):
                    planner(rows(MAX_ROOTS + 1, page_id))
                self.assertFalse((self.base / f'{name}{self.count}.json').exists())

    def test_starter_plan_snapshots_the_page_roots_and_never_overwrites_a_plan(self):
        """F5: the starter plan's `page_roots` and position follow the same reference model as F1 (with the
        starter's own canvas gap), independent of readback order, and `prepare` refuses to replace an existing
        plan file, leaving its bytes unchanged."""
        gap = starter_cta.STARTER['canvasGap']
        for seed in range(10):
            with self.subTest(seed=seed):
                rows = [row for row in page_rows(seed, '1:1')] or [frame_row('11:2', '1:1', 3, 4, 50, 60)]
                random.Random(seed).shuffle(rows)
                result, plan, out = self.starter(rows)
                roots = expected_roots(rows, '1:1')
                self.assertEqual(plan['provision']['page_roots'], roots)
                self.assertEqual(plan['provision']['position'], {'x': expected_x(roots, gap), 'y': 0})
                self.assertEqual(result['status'], 'prepared-not-executed')
                native_edit.validate_plan(copy.deepcopy(plan))
        before = out.read_bytes()
        with self.assertRaises(FileExistsError):
            starter_cta.prepare(ROOT / 'apps/little-hands/design/graph.json', self.base / f'readback{self.count}.json',
                                'fixture', '1:1', out)
        self.assertEqual(out.read_bytes(), before)

    @unittest.expectedFailure
    def test_counterexample_starter_plan_content_is_not_bound_to_its_pinned_sources(self):
        """F6 (violated): like the family plan (F3), a starter plan with one changed content field is refused.

        Input: a prepared starter plan with `provision.labels.main` changed by one character (the same holds
        for both colours within 0..1, `file_key`, `position`, the branch labels and every `page_roots` field
        but `id`: 17 of the 42 leaves of a one-root plan).
        Observed: `native_edit.validate_plan` accepts it. Expected: ValueError, because the labels and position
        are derived from the files whose SHA-256 the plan pins.
        Why it matters: the pins look like tamper evidence but do not cover what is drawn. Reaching this needs a
        hand-edited plan file; the plugin still checks file, page and current page roots before writing."""
        _, plan, _ = self.starter([frame_row('1:2', '1:1', 20, 10, 70, 35)])
        native_edit.validate_plan(copy.deepcopy(plan))
        with self.assertRaises(ValueError):
            native_edit.validate_plan(tampered(plan, ('provision', 'labels', 'main')))

    @unittest.expectedFailure
    def test_counterexample_starter_plan_for_a_large_page_cannot_be_bundled(self):
        """F7 (violated): every plan `starter_cta.prepare` writes can be turned into a bundle by `native_edit.prepare`.

        Input: a page with 500 top-level frames (limit is `maxRoots` = 4000; the smallest failing count with
        these row names is 386, a 128,050-byte plan).
        Observed: `starter_cta.prepare` returns 'prepared-not-executed'; `native_edit.prepare` then raises
        ValueError 'Bounded plan JSON required', because only family plans get the 2,000,000-byte bound and
        every other plan is held to 128,000 bytes. Expected: one limit, so the planner refuses or the bundler accepts.
        Why it matters: on a busy page the starter flow stops at the second step with a message about size that
        no option can fix. It fails closed; nothing is written to Figma."""
        _, _plan, out = self.starter([frame_row(f'11:{index}', '1:1', index, 0, 5, 5) for index in range(500)])
        native_edit.prepare(out, self.base / 'bundle')


# ----------------------------------------------------------------------------------------------------------------
# A: design_adoption.compile_adoption
# ----------------------------------------------------------------------------------------------------------------

FLOAT_FIELDS = ('borderRadius', 'gap', 'width', 'height', 'paddingLeft', 'paddingRight', 'paddingTop', 'paddingBottom')


def adoption_case(seed):
    """Light (and often Dark) token trees with aliases, 1-4 bindings, and in half the cases one planted fault."""
    rng = random.Random(seed)

    def mode_tokens():
        colors = {f'c{index}': {'$value': '#%06x' % rng.randrange(1 << 24)} for index in range(rng.randint(1, 3))}
        sizes = {f's{index}': {'$value': {'unit': 'px', 'value': rng.choice([rng.randint(1, 64), rng.randint(1, 256) / 4])}}
                 for index in range(rng.randint(1, 3))}
        return {'color': {'$type': 'color', **colors, 'brand': {'$value': '{color.c0}'}, 'cta': {'$value': '{color.brand}'}},
                'size': {'$type': 'dimension', **sizes, 'card': {'pad': {'$value': '{size.s0}'}},
                         'count': {'$type': 'number', '$value': rng.randint(1, 9)}}}
    light = mode_tokens()
    modes = {'Light': light}
    if rng.random() < 0.6:
        dark = mode_tokens()
        # Dark has the same token set: copy Light's structure, keep Dark's own values where the name exists.
        merged = copy.deepcopy(light)
        for group in ('color', 'size'):
            for name, row in dark[group].items():
                if name in merged[group] and name not in ('brand', 'cta', 'card', '$type'):
                    merged[group][name] = row
        modes['Dark'] = merged
    bindings = []
    for index in range(rng.randint(1, 4)):
        if rng.random() < 0.4:
            field, token = rng.choice(['backgroundColor', 'color']), rng.choice(['color/c0', 'color/brand', 'color/cta'])
            before = {'r': 0.5, 'g': 0.25, 'b': 1}
        else:
            field, token = rng.choice(FLOAT_FIELDS), rng.choice(['size/s0', 'size/card/pad', 'size/count'])
            before = rng.randint(1, 40)
        bindings.append({'main': '5:1', 'node': f'5:{index + 2}', 'instances': [f'6:{index}'][:rng.randint(0, 1)],
                         'field': field, 'token': token, 'before': before})
    data = {'collection': f'Adopted {seed}', 'modes': modes, 'bindings': bindings}
    fault = None if rng.random() < 0.5 else rng.choice([
        'missing-alias', 'cycle', 'self', 'cross-type', 'dark-missing', 'dark-extra', 'dark-type', 'field-type',
        'zero-size', 'negative-padding', 'unknown-token', 'duplicate-field'])
    victim = rng.choice(list(modes))
    if fault == 'missing-alias':
        modes[victim]['color']['brand'] = {'$value': '{color.nowhere}'}
    elif fault == 'cycle':
        modes[victim]['color']['c0'] = {'$value': '{color.cta}'}
    elif fault == 'self':
        modes[victim]['size']['s0'] = {'$value': '{size.s0}'}
    elif fault == 'cross-type':
        modes[victim]['color']['brand'] = {'$value': '{size.s0}'}
    elif fault == 'dark-missing':
        modes.setdefault('Dark', copy.deepcopy(light))['color'].pop('cta')
    elif fault == 'dark-extra':
        modes.setdefault('Dark', copy.deepcopy(light))['color']['extra'] = {'$value': '#000000'}
    elif fault == 'dark-type':
        modes.setdefault('Dark', copy.deepcopy(light))['size']['count'] = {'$type': 'color', '$value': '#000000'}
    elif fault == 'field-type':
        bindings[0].update(field='backgroundColor', token='size/s0', before={'r': 0, 'g': 0, 'b': 0})
    elif fault == 'zero-size':
        modes[victim]['size']['s0'] = {'$value': {'unit': 'px', 'value': 0}}
        bindings[0].update(field=rng.choice(['width', 'height']), token='size/card/pad', before=4)
    elif fault == 'negative-padding':
        modes[victim]['size']['s0'] = {'$value': {'unit': 'px', 'value': -1}}
        bindings[0].update(field='paddingLeft', token='size/card/pad', before=4)
    elif fault == 'unknown-token':
        bindings[-1]['token'] = 'size/nowhere'
    elif fault == 'duplicate-field' and len(bindings) > 1:
        bindings[1].update(node=bindings[0]['node'], field=bindings[0]['field'], token=bindings[0]['token'],
                           before=bindings[0]['before'])
    return data


def adoption_model(data):
    """Reference model: expected {token: (type, {mode: value})} or None when the declaration must be refused."""
    def flat(group, prefix='', inherited=None):
        kind = group.get('$type', inherited)
        if '$value' in group:
            value = group['$value']
            if isinstance(value, str) and value.startswith('{'):
                yield prefix, kind, ('alias', value[1:-1].replace('.', '/'))
            elif kind == 'color':
                yield prefix, kind, {'r': int(value[1:3], 16) / 255, 'g': int(value[3:5], 16) / 255,
                                     'b': int(value[5:7], 16) / 255, 'a': 1}
            else:
                yield prefix, kind, value['value'] if kind == 'dimension' else value
            return
        for name, row in group.items():
            if name != '$type':
                yield from flat(row, f'{prefix}/{name}' if prefix else name, kind)
    order = [mode for mode in ('Light', 'Dark') if mode in data['modes']]
    tables = {mode: {key: (kind, value) for key, kind, value in flat(data['modes'][mode])} for mode in order}
    first = tables['Light']
    resolved = {}
    for mode in order:
        table = tables[mode]
        if table.keys() != first.keys() or any(table[key][0] != first[key][0] for key in table):
            return None
        for key, (kind, value) in table.items():
            seen = set()
            while isinstance(value, tuple):
                target = value[1]
                if target in seen or target not in table or table[target][0] != kind:
                    return None
                seen.add(target)
                value = table[target][1]
            resolved[key, mode] = value
    used = set()
    for row in data['bindings']:
        if row['token'] not in first or (row['node'], row['field']) in used:
            return None
        used.add((row['node'], row['field']))
        is_color = first[row['token']][0] == 'color'
        if is_color != (row['field'] in ('backgroundColor', 'color')):
            return None
        for mode in order:
            value = resolved[row['token'], mode]
            if not is_color and (value < 0 or row['field'] in ('width', 'height') and value <= 0):
                return None
    return {key: ('COLOR' if kind == 'color' else 'FLOAT',
                  {mode: ({'alias': tables[mode][key][1][1]} if isinstance(tables[mode][key][1], tuple) else tables[mode][key][1])
                   for mode in order}) for key, (kind, _value) in first.items()}


def compile_adoption(data):
    return design_adoption.compile_adoption(copy.deepcopy(data), native_edit.ID)


class DesignAdoptionInvariants(unittest.TestCase):
    def test_compiled_adoption_matches_the_reference_model_or_is_refused(self):
        """A1: `compile_adoption` returns every declared token once with its type and per-mode value (aliases
        kept as aliases), modes ordered Light then Dark, bindings unchanged; it refuses exactly the declarations
        the model refuses: missing, cyclic or cross-type aliases, token sets or types that differ between
        modes, a binding whose field type differs from its token, an unknown token, a repeated node/field, and a
        size or padding whose alias-resolved value is not allowed in some mode."""
        compiled = refused = 0
        for seed in range(CASES):
            with self.subTest(seed=seed):
                data = adoption_case(seed)
                expected = adoption_model(data)
                if expected is None:
                    with self.assertRaises(ValueError):
                        compile_adoption(data)
                    refused += 1
                    continue
                result = compile_adoption(data)
                self.assertEqual(result['modes'], [mode for mode in ('Light', 'Dark') if mode in data['modes']])
                self.assertEqual(len(result['tokens']), len(expected))
                self.assertEqual({row['name']: (row['type'], row['values']) for row in result['tokens']}, expected)
                self.assertEqual(result['bindings'], data['bindings'])
                self.assertEqual(result['collection'], data['collection'])
                compiled += 1
        self.assertGreater(compiled, CASES // 4)
        self.assertGreater(refused, CASES // 4)

    def test_compiled_adoption_does_not_depend_on_dark_mode_key_order(self):
        """A2: reordering the keys inside the Dark tree, or listing Dark before Light, compiles to the same result."""
        def shuffled(group, rng):
            keys = list(group)
            rng.shuffle(keys)
            return {key: shuffled(group[key], rng) if isinstance(group[key], dict) and '$value' not in group[key] else group[key]
                    for key in keys}
        checked = 0
        for seed in range(CASES):
            data = adoption_case(seed)
            if 'Dark' not in data['modes'] or adoption_model(data) is None:
                continue
            with self.subTest(seed=seed):
                other = copy.deepcopy(data)
                other['modes'] = {'Dark': shuffled(data['modes']['Dark'], random.Random(seed)), 'Light': data['modes']['Light']}
                self.assertEqual(compile_adoption(other), compile_adoption(data))
                checked += 1
        self.assertGreater(checked, 30)

    def test_adoption_bounds_refuse_instead_of_truncating(self):
        """A3: 128 tokens, 128 bindings, 128 instances, a 120-character token path, an 80-character path segment
        and a 100-character collection name compile with nothing dropped; one more of any of them, or zero
        tokens or bindings, is refused with ValueError."""
        def build(tokens=1, bindings=1, instances=0, path=None, name='Adopted'):
            group = {'$type': 'number', **{f't{index}': {'$value': index} for index in range(tokens)}}
            if path:
                node = group
                for part in path[:-1]:
                    node = node.setdefault(part, {})
                node[path[-1]] = {'$value': 1}
            return {'collection': name, 'modes': {'Light': group} if tokens or path else {'Light': {}},
                    'bindings': [{'main': '5:1', 'node': f'5:{index + 2}', 'instances': [f'6:{item}' for item in range(instances)],
                                  'field': 'gap', 'token': '/'.join(path) if path else 't0', 'before': 1} for index in range(bindings)]}
        deep = lambda total: ['a' * 60, 'b' * (total - 61)]  # 60 characters, one separator, the rest
        accepted = {'tokens': build(tokens=128), 'bindings': build(bindings=128), 'instances': build(instances=128),
                    'path': build(tokens=0, path=deep(120)), 'segment': build(tokens=0, path=['s' * 80]),
                    'name': build(name='n' * 100)}
        refused = {'tokens': build(tokens=129), 'no tokens': build(tokens=0), 'bindings': build(bindings=129),
                   'no bindings': build(bindings=0), 'instances': build(instances=129),
                   'path': build(tokens=0, path=deep(121)), 'segment': build(tokens=0, path=['s' * 81]),
                   'name': build(name='n' * 101), 'blank name': build(name='   ')}
        self.assertEqual(len('/'.join(deep(120))), 120)
        for label, data in accepted.items():
            with self.subTest(accepted=label):
                result = compile_adoption(data)
                self.assertEqual(len(result['tokens']), len(list(leaves(data['modes']['Light']))) - 1)
                self.assertEqual(result['bindings'], data['bindings'])
                self.assertEqual(result['collection'], data['collection'])
        for label, data in refused.items():
            with self.subTest(refused=label):
                with self.assertRaises(ValueError):
                    compile_adoption(data)


# ----------------------------------------------------------------------------------------------------------------
# T: token_code_scope
# ----------------------------------------------------------------------------------------------------------------

SCOPE_FILES = ('design.json', 'app/tokens.css', 'app/components.css')


class TokenCodeScopeInvariants(unittest.TestCase):
    def project(self, base, seed):
        """A project directory holding the three admitted files plus bystanders, with random bytes and modes."""
        rng = random.Random(seed)
        root = base / f'project{seed}'
        (root / 'app').mkdir(parents=True)
        for name in (*SCOPE_FILES, 'app/site.css', 'notes.txt'):
            (root / name).write_bytes(''.join(rng.choice('abc{}:;\r\n /*é') for _ in range(rng.randint(0, 60))).encode('utf-8'))
            if os.name != 'nt':
                os.chmod(root / name, rng.choice([0o644, 0o600, 0o664, 0o640]))
        return root

    def test_apply_changes_is_all_or_nothing_and_touches_only_the_listed_files(self):
        """T1: `apply_changes` either writes every listed file to exactly the given content, keeping its mode,
        or raises and leaves every file byte-identical; in both cases no other file changes and no staging file
        remains. Checked with a fault at a random position: stale preimage, a path outside the three admitted
        files, a traversal path, a repeated path, non-text content, a hard-linked or symlinked target, and
        `os.replace` failing at the k-th commit."""
        faults = ['none', 'none', 'stale', 'outside', 'traversal', 'duplicate', 'not-text', 'hardlink', 'symlink', 'replace']
        seen = dict.fromkeys(faults, 0)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            for seed in range(CASES):
                with self.subTest(seed=seed):
                    rng = random.Random(seed)
                    root = self.project(base, seed)
                    names = rng.sample(SCOPE_FILES, rng.randint(1, 3))
                    changes = [{'path': name, 'preimage_sha256': sha256((root / name).read_bytes()),
                                'content': ''.join(rng.choice('xyz{}\r\n é') for _ in range(rng.randint(0, 40)))} for name in names]
                    fault, at = rng.choice(faults), rng.randrange(len(changes))
                    if os.name == 'nt' and fault in ('hardlink', 'symlink'):
                        fault = 'stale'
                    seen[fault] += 1
                    if fault == 'stale':
                        changes[at]['preimage_sha256'] = sha256(b'something else')
                    elif fault == 'outside':
                        changes[at]['path'] = 'app/site.css'
                        changes[at]['preimage_sha256'] = sha256((root / 'app/site.css').read_bytes())
                    elif fault == 'traversal':
                        changes[at]['path'] = rng.choice(['../design.json', 'app/../design.json', str(root / 'design.json'), './design.json'])
                    elif fault == 'duplicate':
                        changes.insert(rng.randint(0, len(changes)), dict(changes[at]))
                    elif fault == 'not-text':
                        changes[at]['content'] = rng.choice([None, b'bytes', 7, ['x']])
                    elif fault == 'hardlink':
                        os.link(root / changes[at]['path'], root / 'second-name')
                    elif fault == 'symlink':
                        target = root / changes[at]['path']
                        target.rename(root / 'real-file')
                        target.symlink_to(root / 'real-file')
                    before = tree(root)
                    if fault == 'none':
                        token_code_scope.apply_changes(root, changes)
                        expected = dict(before)
                        for change in changes:
                            expected[change['path']] = (change['content'].encode('utf-8'), before[change['path']][1])
                        self.assertEqual(tree(root), expected)
                        continue
                    real_replace, calls = os.replace, []

                    def failing_replace(source, target, *args, **kwargs):
                        calls.append(target)
                        if len(calls) == at + 1:
                            raise OSError('injected replace failure')
                        return real_replace(source, target, *args, **kwargs)
                    with mock.patch.object(token_code_scope.os, 'replace', failing_replace if fault == 'replace' else real_replace):
                        with self.assertRaises((ValueError, OSError, TypeError, KeyError)):
                            token_code_scope.apply_changes(root, changes)
                    self.assertEqual(tree(root), before, f'{fault} at {at} left a partial write')
        for fault, count in seen.items():
            self.assertGreater(count, 2 if os.name != 'nt' or fault not in ('hardlink', 'symlink') else -1, fault)

    def test_analyze_is_read_only_and_apply_is_idempotent_reversible_and_refuses_hand_edits(self):
        """T2: on a copy of examples/review-cards, for a chain of random token edits: `analyze` without `apply`
        changes no file; with `apply` it changes exactly the files in its plan to the planned content; the same
        call again plans nothing; and once generated CSS carries any hand edit (appended rule, CRLF line ends,
        dropped final newline) `analyze` refuses with ValueError and leaves every byte as it was. Reversing the
        whole chain restores the original tree."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / 'project'
            shutil.copytree(ROOT / 'examples/review-cards', root)
            original = tree(root)
            first = current = json.loads((root / 'design.json').read_text('utf-8'))
            applied = 0
            for seed in range(40):
                with self.subTest(seed=seed):
                    rng = random.Random(seed)
                    after = copy.deepcopy(current)
                    after['tokens']['palette'][rng.choice(['ink', 'blue', 'white', 'pale'])]['$value'] = '#%06x' % rng.randrange(1 << 24)
                    before_tree = tree(root)
                    plan = token_code_scope.analyze(root, current, after)['plan']
                    self.assertEqual(tree(root), before_tree, 'analyze without apply wrote to the project')
                    if seed % 6 == 5 and plan:
                        path = root / plan[0]['path']
                        text = path.read_bytes()
                        path.write_bytes(rng.choice([text + b'\n.mine { color: red; }\n', text.replace(b'\n', b'\r\n'), text.rstrip(b'\n')]))
                        edited = tree(root)
                        with self.assertRaises(ValueError):
                            token_code_scope.analyze(root, current, after, apply=True)
                        self.assertEqual(tree(root), edited, 'a refused apply changed the project')
                        path.write_bytes(text)
                        continue
                    result = token_code_scope.analyze(root, current, after, apply=True)
                    expected = dict(before_tree)
                    for change in result['plan']:
                        expected[change['path']] = (change['content'].encode('utf-8'), before_tree[change['path']][1])
                    self.assertEqual(tree(root), expected)
                    self.assertEqual(result['plan'], plan)
                    if seed % 4 == 0:
                        self.assertEqual(token_code_scope.analyze(root, current, after, apply=True)['plan'], [])
                        self.assertEqual(tree(root), expected)
                    applied += bool(plan)
                    current = after
            self.assertGreater(applied, 20)
            token_code_scope.analyze(root, current, first, apply=True)
            self.assertEqual(tree(root), original)


# ----------------------------------------------------------------------------------------------------------------
# V: native_value_paths.build_observation_graph
# ----------------------------------------------------------------------------------------------------------------

def projected_ok(value, depth=0):
    """Reference model of an admissible observed value: small, shallow, enum-like strings, bounded numbers."""
    if depth > 8:
        return False
    if value is None or isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return value == value and abs(value) < 1e12
    if isinstance(value, str):
        return len(value) <= 80 and re.fullmatch(r'[A-Z0-9_.:-]*', value) is not None
    if isinstance(value, list):
        return len(value) <= 16 and all(projected_ok(item, depth + 1) for item in value)
    return (len(value) <= 32 and all(re.fullmatch(r'[a-zA-Z][A-Za-z0-9_]{0,63}', key) for key in value)
            and all(projected_ok(item, depth + 1) for item in value.values()))


def nested(depth, leaf):
    for _ in range(depth):
        leaf = [leaf]
    return leaf


class NativeValuePathInvariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _graph, report = native_value_paths.build_graph()
        cls.policy = json.loads(native_value_paths.POLICY.read_bytes())
        cls.member = report['candidates'][0]
        cls.plan = {'graph_sha256': report['graph_sha256'], 'policy_sha256': report['policy_sha256'],
                    'api_source_ref': report['declaration_ref'], 'candidate_members': report['candidates']}
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.base = Path(cls.tmp.name).resolve()
        (cls.base / 'plan.json').write_text(json.dumps(cls.plan), encoding='utf-8')

    def receipt(self, value, **member):
        row = {**{key: self.member[key] for key in ('member_id', 'owner', 'name', 'route')}, **member}
        return {'schema': 'figma-flow-native-value-observation-v2', 'graph_sha256': self.plan['graph_sha256'],
                'policy_sha256': self.plan['policy_sha256'], 'api_source_ref': self.plan['api_source_ref'],
                'observed_at': '2020-01-01T00:00:00+00:00',
                'getter_counts': {'success': 1, 'unavailable': 0, 'runtime_error': 0, 'unsupported': 0},
                'scenarios': [{'route': route['id'], 'status': 'created', 'assignments_attempted': 1,
                               'assignments_succeeded': 1, 'assignments_failed': 0, 'readback_objects': 1}
                              for route in self.policy['routes']],
                'observations': [{**row, 'status': 'success', 'value': value}],
                'union_coverage': {name: {'observed': []} for route in self.policy['routes'] for name in route['unions']}}

    def admitted(self, receipt):
        path = self.base / 'receipt.json'
        path.write_text(json.dumps(receipt), encoding='utf-8')
        try:
            native_value_paths.build_observation_graph(path, self.base / 'plan.json')
            return True
        except ValueError:
            return False

    def test_receipt_values_outside_the_bounded_enum_shape_are_refused(self):
        """V1: an observation receipt is admitted only if its value is None, a boolean, a number below 1e12 in
        magnitude, an enum-like string of at most 80 characters, or a list (<=16) / object (<=32 safe keys) of
        those nested at most 8 deep; each generated value breaks exactly one of these and must be refused,
        and the boundary values just inside each limit are admitted. A row naming a member, owner or route
        other than the planned one is refused too."""
        self.assertTrue(self.admitted(self.receipt({'value': 0.25})), 'the baseline receipt must be admitted')
        breakers = [lambda rng: 'lower', lambda rng: 'A' * rng.randint(81, 200), lambda rng: 'HAS SPACE',
                    lambda rng: rng.choice(['12:34;5', 'https://X', 'A/B', 'É', 'A\n', 'x' * 3]),
                    lambda rng: rng.choice([1e12, -1e12, 1.5e300, -2.5e15]), lambda rng: [0] * rng.randint(17, 40),
                    lambda rng: {f'k{index}': 0 for index in range(rng.randint(33, 50))},
                    lambda rng: {rng.choice(['__proto__', '0abc', 'a-b', 'a b', '', 'k' * 65, 'é']): 1},
                    lambda rng: nested(rng.randint(9, 12), 'DEEP')]
        for seed in range(CASES):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                bad = rng.choice(breakers)(rng)
                value = rng.choice([lambda: bad, lambda: {'value': bad}, lambda: {'value': [1, 'OK', bad]},
                                    lambda: [{'kind': 'SOLID', 'inner': bad}]])()
                self.assertFalse(projected_ok(value), 'the generator produced an admissible value')
                self.assertFalse(self.admitted(self.receipt(value)), repr(value)[:80])
        inside = [{'value': 'A' * 80}, {'value': 999999999999.0}, {'value': [0] * 16}, nested(7, {'kind': 'DEEP'}),
                  {f'k{index}': None for index in range(32)}, {'k' * 64: True, 'value': -999999999999}]
        for value in inside:
            with self.subTest(inside=repr(value)[:40]):
                self.assertTrue(projected_ok(value))
                self.assertTrue(self.admitted(self.receipt(value)))
        outside = [{'value': 'A' * 81}, {'value': 1e12}, {'value': -1e12}, {'value': [0] * 17}, nested(8, {'kind': 'DEEP'}),
                   {f'k{index}': None for index in range(33)}, {'k' * 65: True}]
        for value in outside:
            with self.subTest(outside=repr(value)[:40]):
                self.assertFalse(projected_ok(value))
                self.assertFalse(self.admitted(self.receipt(value)))
        for field in ('member_id', 'owner', 'name', 'route'):
            with self.subTest(field=field):
                self.assertFalse(self.admitted(self.receipt({'value': 1}, **{field: self.member[field] + 'x'})))

    @unittest.expectedFailure
    def test_counterexample_numeric_bound_depends_on_how_the_number_is_spelled(self):
        """V2 (violated): a receipt number at or above 1e12 in magnitude is refused (V1).

        Input: observation value `{"value": 1000000000000}`. Observed: admitted, as is 10**30, while the same
        quantity spelled `1e12` or `1000000000000.0` is refused; the bound is applied to floats only.
        `JSON.stringify` prints every integral double below 1e21 without a decimal point, so any integral
        value from a JavaScript producer takes the unbounded path. Expected: refused.
        Why it matters: low. The shipped collector clamps to 1e9, so this needs a hand-made or forged receipt,
        which is exactly the input this validator exists to bound."""
        self.assertFalse(projected_ok({'value': 10 ** 12}))
        self.assertFalse(self.admitted(self.receipt({'value': 10 ** 12})))


if __name__ == '__main__':
    unittest.main()
