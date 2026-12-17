"""Hidden invariants of the canonical graph and the Design sync core.

Every test states one property the code relies on without saying so, checks it on generated
inputs against an expectation worked out independently of the code under test, and where it
makes sense feeds a deliberately broken input to show the check can fail.

`test_counterexample_*` tests are properties that do not hold today. Each asserts the property,
so it fails now (`expectedFailure`) and reports an unexpected success once the code is fixed.
A failing generated case prints its seed; replay it with the generator the test uses
(`design_case(seed)`, `web_case(seed)`, `field_case(random.Random(seed))`).

IDs continue after I1-I6 in `test_graph_sync_invariants.py` and do not repeat them.
"""
import array
import contextlib
import copy
import hashlib
import io
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import conditional_publish
from graph_design_system import (_encode, emit_web_module, load_graph, resolve_design_system,
                                 update_graph_values, web_module_source)
from graph_document import decode_json
import graph_sync
from graph_sync import (build_plan, commit_component_fields, import_values, normalize, receipt, same_value,
                        selection_manifest, verify_readback)

CASES = 200
NODE = shutil.which('node')
BRIDGE = ROOT / 'figma-bridge' / 'graph_token_sync.js'
NODE_FLOAT_FIELDS = ('paddingLeft', 'paddingRight', 'paddingTop', 'paddingBottom', 'gap', 'borderRadius', 'minWidth')
TEXT_FIELDS = ('fontSize', 'fontFamily', 'color')
FIELD_KIND = {**dict.fromkeys(NODE_FLOAT_FIELDS, 'FLOAT'), 'fontSize': 'FLOAT', 'fontFamily': 'STRING',
              'color': 'COLOR', 'backgroundColor': 'COLOR', 'visible': 'BOOLEAN'}
CSS_NAME = {'paddingLeft': 'padding-left', 'paddingRight': 'padding-right', 'paddingTop': 'padding-top',
            'paddingBottom': 'padding-bottom', 'gap': 'gap', 'borderRadius': 'border-radius', 'minWidth': 'min-width',
            'fontSize': 'font-size', 'fontFamily': 'font-family', 'color': 'color',
            'backgroundColor': 'background-color'}


def float32(value):
    """Nearest 32-bit float, by a route that shares nothing with `graph_sync` (which uses `struct`)."""
    return array.array('f', [value])[0]


def figma_number(value):
    """A number after a trip through Figma: stored at 32-bit precision, printed by JavaScript (which
    writes whole numbers without a decimal point) and read back by Python."""
    stored = float32(value)
    return int(stored) if stored == int(stored) else stored


def alias_to(identity):
    return {'type': 'VARIABLE_ALIAS', 'id': identity}


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def design_case(seed):
    """A random paired design system and the Figma file that matches it.

    Typed roots (FLOAT, COLOR, STRING, BOOLEAN), alias chains of any depth, components bound through
    node-level and text-level fields, one or two mains and instances, plus unrelated native rows.
    Returns `(graph, native, truth, rng)`; `truth[key]` is `(root key, root value)`, known by
    construction and never derived from the code under test."""
    rng = random.Random(seed)
    tokens, truth, variables, variable_id = {}, {}, [], {}

    def declare(key, kind, value=None, alias=None):
        variable_id[key] = f'V:{len(variable_id)}'
        if alias is None:
            tokens[key], truth[key], stored = {'type': kind, 'value': value}, (key, value), value
        else:
            tokens[key], truth[key], stored = {'type': kind, 'alias': alias}, truth[alias], alias_to(variable_id[alias])
        variables.append({'id': variable_id[key], 'name': key, 'resolvedType': kind,
                          'valuesByMode': {'mode': stored}, 'variableCollectionId': 'collection'})

    def channel():
        return rng.choice([0, 1, 0.5, 0.2, round(rng.random(), 3)])

    for j in range(rng.randint(2, 4)):
        declare(f'space/{j}', 'FLOAT', rng.choice([rng.randint(1, 64), round(rng.uniform(1, 64), rng.randint(1, 3))]))
    for j in range(rng.randint(1, 2)):
        declare(f'paint/{j}', 'COLOR', {'r': channel(), 'g': channel(), 'b': channel(), **rng.choice([{}, {'a': 1}])})
    declare('font/0', 'STRING', rng.choice(['Inter', 'Noto Sans KR', 'Roboto Mono', 'IBM Plex Sans']))
    declare('flag/0', 'BOOLEAN', rng.choice([True, False]))
    for j in range(rng.randint(1, 6)):
        target = rng.choice(sorted(tokens))
        declare(f'alias/{j}', tokens[target]['type'], alias=target)
    of_kind = {kind: sorted(key for key in tokens if tokens[key]['type'] == kind)
               for kind in ('FLOAT', 'COLOR', 'STRING', 'BOOLEAN')}

    def bind(node, field, key):
        value, binding = truth[key][1], alias_to(variable_id[key])
        bound = node.setdefault('boundVariables', {})
        if field in ('color', 'backgroundColor'):
            node['fills'] = [{'type': 'SOLID', 'color': {c: value[c] for c in 'rgb'}, 'boundVariables': {'color': binding}}]
        elif field == 'fontFamily':
            node['fontName'], bound['fontFamily'] = {'family': value, 'style': 'Regular'}, binding
        elif field == 'fontSize':
            node['fontSize'], bound['fontSize'] = value, rng.choice([binding, [binding]])
        elif field == 'gap':
            node['itemSpacing'], bound['itemSpacing'] = value, binding
        elif field == 'borderRadius':
            node['cornerRadius'], bound['cornerRadius'] = value, binding
        else:
            node[field], bound[field] = value, binding

    components, nodes = {}, [{'id': 'frame', 'type': 'FRAME', 'parentId': 'page'}]
    for i in range(rng.randint(1, 4)):
        fields = rng.sample(NODE_FLOAT_FIELDS, rng.randint(1, 4))
        fields += ['backgroundColor'] * (rng.random() < 0.5) + ['visible'] * (rng.random() < 0.3)
        text_fields = rng.sample(TEXT_FIELDS, rng.randint(1, 3)) if rng.random() < 0.5 else []
        properties = {field: rng.choice(of_kind[FIELD_KIND[field]]) for field in fields + text_fields}
        properties = dict(rng.sample(sorted(properties.items()), len(properties)))
        mains = [f'main-{i}-{m}' for m in range(rng.randint(1, 2))]
        instances = [f'instance-{i}-{m}' for m in range(rng.randint(1, 2))]
        components[f'card-{i}'] = {'properties': properties, 'web': {'selector': f'#card-{i}'},
                                   'native': {'mainKeys': mains, 'instanceKeys': instances}}
        labels = rng.randint(1, 2) if text_fields else 0
        for identity in mains + instances:
            node = {'id': identity, 'type': 'COMPONENT' if identity in mains else 'INSTANCE',
                    'parentId': rng.choice(['page', 'frame']),
                    'mainComponentId': identity if identity in mains else rng.choice(mains)}
            children = [{'id': f'{identity}/text-{t}', 'type': 'TEXT', 'parentId': identity} for t in range(labels)]
            for field, key in properties.items():
                for target in (children if field in TEXT_FIELDS else [node]):
                    bind(target, field, key)
            nodes += [node] + children
    variables.append({'id': 'V:noise', 'name': 'noise/0', 'resolvedType': 'FLOAT',
                      'valuesByMode': {'light': 4, 'dark': 8}, 'variableCollectionId': 'other'})
    nodes.append({'id': 'noise', 'type': 'FRAME', 'parentId': 'page', 'paddingLeft': 4,
                  'boundVariables': {'paddingLeft': alias_to('V:noise')}})
    tokens = dict(rng.sample(sorted(tokens.items()), len(tokens)))
    graph = {'design_system': {'version': 1, 'tokens': tokens, 'components': components}}
    native = {'fileKey': 'file', 'pageId': 'page', 'variables': rng.sample(variables, len(variables)),
              'nodes': rng.sample(nodes, len(nodes)),
              'collections': [{'id': 'other', 'modes': [{'modeId': 'light'}, {'modeId': 'dark'}], 'defaultModeId': 'light'},
                              {'id': 'collection', 'modes': [{'modeId': 'mode'}], 'defaultModeId': 'mode'}]}
    return graph, native, truth, rng


def fresh_value(kind, rng, old):
    """A valid value of `kind` that differs from `old` by more than any tolerance the sync allows."""
    if kind == 'FLOAT':
        return rng.choice([value for value in (rng.randint(1, 64), round(rng.uniform(65, 128), 2)) if value != old])
    if kind == 'COLOR':
        return {'r': (old['r'] + 0.5) % 1, 'g': rng.choice([0, 0.25, 1]), 'b': rng.choice([0, 0.75, 1])}
    if kind == 'STRING':
        return rng.choice([name for name in ('Inter', 'Noto Sans KR', 'Roboto Mono', 'IBM Plex Sans', 'Pretendard') if name != old])
    return not old


def shuffled_dict(mapping, rng):
    return dict(rng.sample(list(mapping.items()), len(mapping)))


def set_native_root(native, truth, root, value):
    """Edit the file as a designer would: give one root variable a new value; every bound layer follows."""
    family = {variable['id'] for variable in native['variables'] if truth.get(variable['name'], (None,))[0] == root}
    for variable in native['variables']:
        if variable['name'] == root:
            variable['valuesByMode']['mode'] = value
    for node in native['nodes']:
        for field, binding in node.get('boundVariables', {}).items():
            if (binding[0] if isinstance(binding, list) else binding)['id'] in family:
                if field == 'fontFamily':
                    node['fontName'] = {**node['fontName'], 'family': value}
                else:
                    node[field] = value
        for paint in node.get('fills', []):
            if paint['boundVariables']['color']['id'] in family:
                paint['color'] = {c: value[c] for c in 'rgb'}


def as_figma_stores_it(native):
    """The same file as Figma reports it: numbers at 32-bit precision, colours with an explicit alpha."""
    stored = copy.deepcopy(native)
    for variable in stored['variables']:
        for mode, value in variable['valuesByMode'].items():
            if variable['resolvedType'] == 'FLOAT' and not isinstance(value, dict):
                variable['valuesByMode'][mode] = figma_number(value)
            elif variable['resolvedType'] == 'COLOR' and 'r' in value:
                variable['valuesByMode'][mode] = {**{c: float32(value[c]) for c in 'rgb'}, 'a': 1}
    for node in stored['nodes']:
        for field, value in node.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                node[field] = figma_number(value)
        for paint in node.get('fills', []):
            paint['color'] = {c: float32(paint['color'][c]) for c in 'rgb'}
    return stored


class GeneratedCases(unittest.TestCase):
    def for_each_case(self, check, cases=CASES):
        for seed in range(cases):
            with self.subTest(seed=seed):
                check(*design_case(seed))


class ResolveInvariants(GeneratedCases):
    def test_every_token_resolves_to_the_value_of_its_non_alias_root(self):
        """G1: resolving gives each token the exact value (and JSON type) of the root its alias chain
        ends at; roots are non-alias tokens and are their own root; an alias has its target's type."""
        def check(graph, _, truth, rng):
            definitions = graph['design_system']['tokens']
            result = resolve_design_system(graph)
            self.assertEqual(result['primitiveRoots'], {key: root for key, (root, _) in truth.items()})
            self.assertEqual(_encode(result['tokens']), _encode({key: truth[key][1] for key in result['tokens']}))
            for key, root in result['primitiveRoots'].items():
                self.assertNotIn('alias', definitions[root])
                self.assertEqual(result['primitiveRoots'][root], root)
                self.assertEqual(definitions[key]['type'], definitions[root]['type'])
            for name, component in graph['design_system']['components'].items():
                self.assertEqual(result['components'][name],
                                 {field: truth[key][1] for field, key in component['properties'].items()})
            # Negative control: an alias whose type differs from its target must not resolve.
            alias = rng.choice([key for key in definitions if 'alias' in definitions[key]])
            broken = copy.deepcopy(graph)
            broken['design_system']['tokens'][alias]['type'] = 'STRING' if definitions[alias]['type'] != 'STRING' else 'FLOAT'
            with self.assertRaises(ValueError):
                resolve_design_system(broken)
        self.for_each_case(check)

    def test_resolution_does_not_depend_on_declaration_order(self):
        """G2: tokens, components and roots resolve the same whatever order the graph lists them in;
        the stylesheet keeps one line per component and only its line order follows the graph."""
        def check(graph, _, __, rng):
            first = resolve_design_system(graph)
            design = graph['design_system']
            reordered = {'design_system': {**design, 'tokens': shuffled_dict(design['tokens'], rng),
                                           'components': {name: {**component, 'properties': shuffled_dict(component['properties'], rng)}
                                                          for name, component in shuffled_dict(design['components'], rng).items()}}}
            second = resolve_design_system(reordered)
            for part in ('tokens', 'components', 'primitiveRoots'):
                self.assertEqual(first[part], second[part], part)
            rules = lambda sheet: {selector: set(body.rstrip('; }').split('; '))
                                   for selector, body in (line.split(' { ') for line in sheet.split('\n'))}
            self.assertEqual(rules(first['graphStylesheet']), rules(second['graphStylesheet']))
        self.for_each_case(check)

    def test_alias_cycles_of_any_length_are_rejected(self):
        """G3: a graph whose aliases loop never resolves, wherever the loop is entered from."""
        def check(graph, _, __, rng):
            definitions = graph['design_system']['tokens']
            length = rng.randint(1, 8)
            ring = [f'ring/{i}' for i in range(length)]
            for i, key in enumerate(ring):
                definitions[key] = {'type': 'FLOAT', 'alias': ring[(i + 1) % length]}
            for tail in range(rng.randint(0, 3)):
                definitions[f'tail/{tail}'] = {'type': 'FLOAT', 'alias': rng.choice(ring)}
            graph['design_system']['tokens'] = shuffled_dict(definitions, rng)
            with self.assertRaisesRegex(ValueError, 'cycle'):
                resolve_design_system(graph)
        self.for_each_case(check)
        # A loop far longer than the interpreter's recursion limit must still end in a refusal.
        ring = {f'ring/{i}': {'type': 'FLOAT', 'alias': f'ring/{(i + 1) % 3000}'} for i in range(3000)}
        with self.assertRaises((ValueError, RecursionError)):
            resolve_design_system({'design_system': {'version': 1, 'tokens': ring, 'components': {}}})

    @unittest.expectedFailure
    def test_counterexample_deep_alias_chain_resolves_only_in_one_order(self):
        """G2 does not hold for long chains: resolution recurses once per alias hop.

        Input: 3000 FLOAT tokens, `t0` = 1 and `t{i}` aliases `t{i-1}`. Listed root-first the graph
        resolves; the same tokens listed leaf-first raise RecursionError (not ValueError).
        Expected: the same result in both orders. Reachable with input the validators accept (no
        depth limit), but only for chains of roughly 1000 hops, so it does not affect real files."""
        chain = {'t0': {'type': 'FLOAT', 'value': 1}, **{f't{i}': {'type': 'FLOAT', 'alias': f't{i - 1}'} for i in range(1, 3000)}}
        resolve = lambda tokens: resolve_design_system({'design_system': {'version': 1, 'tokens': tokens, 'components': {}}})
        expected = resolve(chain)['tokens']
        self.assertEqual(set(expected.values()), {1})
        try:
            actual = resolve(dict(reversed(chain.items())))['tokens']
        except RecursionError:
            self.fail('leaf-first order of the same 3000 tokens hit the recursion limit')
        self.assertEqual(actual, expected)


def root_variable(native, truth, key):
    """The native id of the root `key` resolves to, read from the fixture's names and ground truth."""
    return next(variable['id'] for variable in native['variables'] if variable['name'] == truth[key][0])


class PlanInvariants(GeneratedCases):
    def test_plan_and_pairing_evidence_ignore_native_row_order(self):
        """G4: the plan bytes and the consumer identities a pairing stores do not change when the
        native getter lists nodes, variables or collections in another order (I1 only moves variables)."""
        def check(graph, native, _, rng):
            plan = build_plan(graph, native)
            evidence = verify_readback(plan, normalize(native, plan))
            for _ in range(1):
                moved = {**native, **{rows: rng.sample(native[rows], len(native[rows]))
                                      for rows in ('nodes', 'variables', 'collections')}}
                self.assertEqual(_encode(build_plan(graph, moved)), _encode(plan))
                self.assertEqual(verify_readback(plan, normalize(moved, plan)), evidence)
        self.for_each_case(check)

    def test_plan_content_ignores_graph_declaration_order(self):
        """G5: reordering the graph's tokens, components and properties changes only the order of the
        plan's rows (and the graph hash); every token row, component row and selection identity stays."""
        def check(graph, native, _, rng):
            design = graph['design_system']
            other = {'design_system': {**design, 'tokens': shuffled_dict(design['tokens'], rng),
                                       'components': {name: {**component, 'properties': shuffled_dict(component['properties'], rng)}
                                                      for name, component in shuffled_dict(design['components'], rng).items()}}}
            first, second = build_plan(graph, native), build_plan(other, native)
            rows = lambda plan, part, key: sorted(plan[part], key=lambda row: row[key])
            self.assertEqual(rows(first, 'tokens', 'key'), rows(second, 'tokens', 'key'))
            self.assertEqual(rows(first, 'components', 'id'), rows(second, 'components', 'id'))
            self.assertEqual({key: value for key, value in first.items() if key not in ('tokens', 'components', 'graph_sha256')},
                             {key: value for key, value in second.items() if key not in ('tokens', 'components', 'graph_sha256')})
            for plan in (first, second):
                changed = {token['root_variable_id'] for token in rows(plan, 'tokens', 'key')[:2]}
                for token in plan['tokens']:
                    if token['root_variable_id'] in changed:
                        token['value'] = fresh_value(token['type'], random.Random(token['root_variable_id']), token['before'])
            identities = lambda plan: sorted(change['identity'] for change in selection_manifest(plan)['changes'])
            self.assertEqual(identities(first), identities(second))
        self.for_each_case(check)

    def test_manifest_groups_are_whole_root_closures_for_any_component_name(self):
        """G6: for any set of changed roots and any component names (dots, colons, quotes, non-ASCII),
        the manifest holds one token row per changed root and one row per component field bound to it;
        rows share a `group` exactly when they share a root, and identities and field names never collide."""
        odd = ['a', 'a.b', 'b.c', 'a.b.c', 'a:b', 'a"b', 'a\\b', 'a b', '카드', '__proto__',
               'a' + chr(0x2028) + 'b', '{}', '</script>']
        def check(graph, native, truth, rng):
            design = graph['design_system']
            names = rng.sample(odd, len(design['components']))
            design['components'] = dict(zip(names, design['components'].values()))
            plan = build_plan(graph, native)
            roots = sorted({root for root, _ in truth.values()})
            changed = set(rng.sample(roots, rng.randint(1, len(roots))))
            for token in plan['tokens']:
                if truth[token['key']][0] in changed:
                    token['value'] = fresh_value(token['type'], random.Random(truth[token['key']][0]), token['before'])
            changes = selection_manifest(plan)['changes']
            token_rows = [change for change in changes if change['kind'] == 'token']
            field_rows = [change for change in changes if change['kind'] == 'component_field']
            self.assertEqual(sorted(change['root'] for change in token_rows), sorted(root_variable(native, truth, root) for root in changed))
            self.assertCountEqual([(change['component_id'], change['field'], change['root']) for change in field_rows],
                                  [(name, field, root_variable(native, truth, key))
                                   for name, component in design['components'].items()
                                   for field, key in component['properties'].items() if truth[key][0] in changed])
            for change in changes:
                self.assertEqual(change['token_keys'], sorted(key for key in truth if root_variable(native, truth, key) == change['root']))
            self.assertEqual(len({change['group'] for change in changes}), len(changed))
            self.assertEqual({change['group']: change['root'] for change in changes},
                             {change['group']: change['root'] for change in token_rows})
            self.assertEqual(len({change['identity'] for change in changes}), len(changes))
            self.assertEqual(len({change['name'] for change in field_rows}), len(field_rows))
            for change in field_rows:
                native_keys = design['components'][change['component_id']]['native']
                self.assertEqual(change['targets'], native_keys['mainKeys'] + native_keys['instanceKeys'])
        self.for_each_case(check)
        # Negative control: a plan that names one component twice must show up as a repeated identity.
        graph, native, _, _ = design_case(0)
        plan = build_plan(graph, native)
        plan['components'].append(copy.deepcopy(plan['components'][0]))
        for token in plan['tokens']:
            token['value'] = fresh_value(token['type'], random.Random(0), token['before'])
        changes = selection_manifest(plan)['changes']
        self.assertLess(len({change['identity'] for change in changes}), len(changes))

    def test_plan_hash_changes_with_any_single_plan_edit_and_survives_reloading(self):
        """G7: `plan_sha256` is the same after the plan is saved and read back, and differs after any
        single edit to a token value, a before value, an identity or a component binding."""
        def check(graph, native, _, rng):
            plan = build_plan(graph, native)
            digest = selection_manifest(plan)['plan_sha256']
            self.assertEqual(selection_manifest(json.loads(_encode(plan)))['plan_sha256'], digest)
            edits = [(token, field) for token in plan['tokens'] for field in ('value', 'before', 'variable_id', 'root_variable_id', 'key')]
            for token, field in rng.sample(edits, 6):
                edited = copy.deepcopy(plan)
                target = edited['tokens'][plan['tokens'].index(token)]
                target[field] = (fresh_value(token['type'], rng, token[field]) if field in ('value', 'before') else token[field] + '~')
                self.assertNotEqual(selection_manifest(edited)['plan_sha256'], digest, field)
            edited = copy.deepcopy(plan)
            component = rng.choice(edited['components'])
            field = rng.choice(sorted(component['properties']))
            kind = FIELD_KIND[field]
            component['properties'][field] = rng.choice([token['key'] for token in plan['tokens']
                                                         if token['type'] == kind and token['key'] != component['properties'][field]]
                                                        or [component['properties'][field] + '~'])
            self.assertNotEqual(selection_manifest(edited)['plan_sha256'], digest)
            # 1 and 1.0 are the same number to the sync but not the same plan.
            edited = copy.deepcopy(plan)
            number = next(token for token in edited['tokens'] if token['type'] == 'FLOAT')
            number['value'] = float(number['value']) if isinstance(number['value'], int) else number['value'] + 1
            self.assertNotEqual(selection_manifest(edited)['plan_sha256'], digest)
        self.for_each_case(check)


def random_json(rng, depth=0):
    """Any JSON document the graph file format can hold: awkward numbers, awkward text, nesting."""
    text = lambda: ''.join(rng.choice(JSON_TEXT) for _ in range(rng.randint(0, 6)))
    kind = rng.randrange(9 if depth < 3 else 7)
    if kind == 0:
        return rng.choice([None, True, False])
    if kind in (1, 2):
        return rng.choice([0, -1, 2 ** 53 + 1, -10 ** 30, 10 ** 400, rng.randint(-10 ** 6, 10 ** 6)])
    if kind in (3, 4):
        return rng.choice([0.0, -0.0, 0.1, 12.1, 5e-324, 1.7976931348623157e308, 1e-7, 1e16, rng.uniform(-1e6, 1e6)])
    if kind in (5, 6):
        return text()
    if kind == 7:
        return [random_json(rng, depth + 1) for _ in range(rng.randint(0, 4))]
    return {text(): random_json(rng, depth + 1) for _ in range(rng.randint(0, 4))}


JSON_TEXT = ['a', 'Z', '0', ' ', '"', '\\', '/', '<', '>', '&', "'", '</script>', 'é', '한', chr(0), chr(0x1f), chr(0x7f),
             chr(0x85), chr(0x2028), chr(0x2029), chr(0xfeff), chr(0x1f600), chr(10), chr(13), chr(9)]


def typed(value):
    """`value` with every scalar tagged by its exact type and text, so 1, 1.0, True and -0.0 all differ."""
    if isinstance(value, dict):
        return {key: typed(item) for key, item in value.items()}
    if isinstance(value, list):
        return [typed(item) for item in value]
    return type(value).__name__, repr(value)


class GraphFileInvariants(GeneratedCases):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()

    def stored(self, seed, graph, rng):
        """Write the graph as a hand-edited file would look: extra sections, arbitrary spacing."""
        path = self.directory / f'graph-{seed}.json'
        document = {'nodes': [{'id': 'N-1', 'title': 'kept “as is”'}], **graph, 'edges': [], 'note': 12.1}
        raw = json.dumps(document, ensure_ascii=rng.random() < 0.5, indent=rng.choice([None, 1, 4])).encode('utf-8')
        path.write_bytes(raw)
        return path, raw

    def test_graph_encoding_round_trips_exactly(self):
        """G9: for every document the graph reader accepts (valid Unicode), writing it and reading it
        back gives the same document with the same JSON types, and writing it again gives the same bytes."""
        rng = random.Random(9)
        for _ in range(1500):
            document = random_json(rng)
            raw = _encode(document)
            self.assertEqual(typed(decode_json(raw)), typed(document))
            self.assertEqual(_encode(decode_json(raw)), raw)
            self.assertEqual(typed(decode_json(b'\xef\xbb\xbf' + raw)), typed(document))
        # Negative control: what the reader refuses, the writer refuses too, so nothing unreadable is ever written.
        for unreadable in (b'{"a": 1, "a": 1}', b'[{"k": {"x": 1, "x": 2}}]', b'NaN', b'[Infinity]', b'[-Infinity]', b'1e999'):
            with self.assertRaises(ValueError):
                decode_json(unreadable)
        for unwritable in (float('nan'), float('inf'), [-float('inf')]):
            with self.assertRaises(ValueError):
                _encode(unwritable)
        self.assertNotEqual(typed(decode_json(b'[1]')), typed(decode_json(b'[1.0]')))

    def test_accepted_update_moves_one_root_and_nothing_else(self):
        """G10: after `update_graph_values` accepts `{token: value}`, the root of that token holds the
        value, every token sharing the root resolves to it, every other definition and every other
        section of the file is unchanged, the hash handed to `on_graph_accepted` is the SHA-256 of the
        bytes on disk, and repeating the update writes the same bytes again."""
        def check(graph, _, truth, rng, seed):
            path, raw = self.stored(seed, graph, rng)
            before = decode_json(raw)
            key = rng.choice(sorted(truth))
            root, old = truth[key]
            value = fresh_value(graph['design_system']['tokens'][key]['type'], rng, old)
            accepted, listing = [], set(os.listdir(self.directory))
            result = update_graph_values(path, {key: value}, sha256(raw), on_graph_accepted=accepted.append)
            written = path.read_bytes()
            self.assertEqual(accepted, [sha256(written)])
            self.assertEqual(result['graphSha256'], sha256(written))
            after = decode_json(written)
            expected = copy.deepcopy(before)
            expected['design_system']['tokens'][root]['value'] = value
            self.assertEqual(typed(after), typed(expected))
            self.assertEqual(list(after), list(before))
            self.assertEqual(list(after['design_system']['tokens']), list(before['design_system']['tokens']))
            self.assertEqual(result['tokens'], {name: value if origin == root else kept for name, (origin, kept) in truth.items()})
            update_graph_values(path, {key: value}, sha256(written), on_graph_accepted=accepted.append)
            self.assertEqual(path.read_bytes(), written)
            self.assertEqual(accepted, [sha256(written)] * 2)
            self.assertEqual(set(os.listdir(self.directory)), listing | {path.name + '.lock'})
        for seed in range(CASES):
            with self.subTest(seed=seed):
                check(*design_case(seed), seed)

    def test_refused_update_leaves_the_file_untouched(self):
        """G11: an update that is refused for any reason (stale hash, hash of other bytes with the same
        meaning, unknown token, value of the wrong kind, value a bound property cannot take, two values
        for one root, nothing to do) raises ValueError, calls nothing back, and leaves the directory as it was."""
        def check(graph, _, truth, rng, seed):
            path, raw = self.stored(seed, graph, rng)
            definitions = graph['design_system']['tokens']
            number = rng.choice([key for key in truth if definitions[key]['type'] == 'FLOAT'])
            bound = rng.choice([key for component in graph['design_system']['components'].values()
                                for field, key in component['properties'].items() if FIELD_KIND[field] == 'FLOAT'])
            sibling = next(key for key in sorted(truth) if truth[key][0] == truth[number][0])
            current = sha256(raw)
            update_graph_values(path, {number: truth[number][1]}, current)  # creates the lock file; the value is unchanged
            raw = path.read_bytes()
            current, listing = sha256(raw), sorted(os.listdir(self.directory))
            refusals = [
                ({number: 7}, sha256(raw + b' ')),
                ({number: 7}, sha256(_encode(decode_json(raw)) + b'\n')),
                ({number: 7}, None),
                ({'no/such/token': 7}, current),
                ({number: '7'}, current),
                ({number: True}, current),
                ({number: float('nan')}, current),
                ({bound: -1}, current),
                ({number: 7, 'no/such/token': 7}, current),
                ({}, current),
                ([number, 7], current),
            ]
            if sibling != number:
                refusals.append(({number: 7, sibling: 8}, current))
            for updates, expected_hash in rng.sample(refusals, 6):
                called = []
                with self.assertRaises(ValueError, msg=(updates, expected_hash)):
                    update_graph_values(path, updates, expected_hash, on_graph_accepted=called.append)
                self.assertEqual(called, [])
                self.assertEqual(path.read_bytes(), raw)
                self.assertEqual(sorted(os.listdir(self.directory)), listing)
        for seed in range(CASES):
            with self.subTest(seed=seed):
                check(*design_case(seed), seed)

    @unittest.expectedFailure
    def test_counterexample_same_colour_spelled_two_ways_is_a_conflict(self):
        """Hidden rule: two updates for one root conflict only when the sync sees different values.

        Input: COLOR root `paint` with aliases `fill` and `text`; updates
        `{'fill': {'r': 0, 'g': 0, 'b': 0}, 'text': {'r': 0, 'g': 0, 'b': 0, 'a': 1}}`.
        Observed: ValueError 'conflicting alias updates: paint' (the check is `!=`).
        Expected: accepted, because `same_value` (used by `merge_roots` and by
        `sync_selected_component_fields` before they call this) treats the two as one colour; Figma
        reports colours with `a`, graphs usually omit it. The same happens for 12.1 next to its
        32-bit readback 12.100000381469727. Reachable with validated input through
        `sync_selected_component_fields` when two fields bound to aliases of one root are selected;
        the effect is a refused update, never a wrong write."""
        graph = {'design_system': {'version': 1, 'components': {}, 'tokens': {
            'paint': {'type': 'COLOR', 'value': {'r': 1, 'g': 1, 'b': 1}},
            'fill': {'type': 'COLOR', 'alias': 'paint'}, 'text': {'type': 'COLOR', 'alias': 'paint'}}}}
        path = self.directory / 'graph.json'
        path.write_bytes(_encode(graph))
        first, second = {'r': 0, 'g': 0, 'b': 0}, {'r': 0, 'g': 0, 'b': 0, 'a': 1}
        self.assertTrue(same_value(first, second))
        result = update_graph_values(path, {'fill': first, 'text': second}, sha256(path.read_bytes()))
        self.assertTrue(same_value(result['tokens']['paint'], first))

    def test_half_a_surrogate_pair_is_refused_before_anything_is_written(self):
        """G12: G9 stops at valid Unicode. A graph holding half of a surrogate pair (text cut by UTF-16
        unit) is readable JSON, yet it can be neither exported nor updated: each call raises ValueError
        and leaves the graph bytes, and any existing web module, exactly as they were."""
        path, module = self.directory / 'graph.json', self.directory / 'tokens.mjs'
        raw = (b'{"design_system": {"version": 1, "components": {}, "tokens": '
               b'{"label": {"type": "STRING", "value": "ok \\ud83d"}, "size": {"type": "FLOAT", "value": 4}}}}')
        path.write_bytes(raw)
        module.write_bytes(b'// earlier export\n')
        self.assertEqual(len(decode_json(raw)['design_system']['tokens']['label']['value']), 4)
        for attempt in (lambda: emit_web_module(path, module),
                        lambda: update_graph_values(path, {'size': 8}, sha256(raw)),
                        lambda: update_graph_values(path, {'size': 8}, sha256(raw), web_module=module)):
            with self.assertRaises(ValueError):
                attempt()
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(module.read_bytes(), b'// earlier export\n')


class PublishInvariants(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()

    def publish(self, name, data, baseline, **options):
        with conditional_publish.root_directory(self.directory, write=True) as parent:
            return conditional_publish.publish(parent, name, data, baseline, temporary_prefix='.staging-',
                                               **{'write': True, **options})

    def on_disk(self):
        """Everything in the directory: `{name: (bytes, permission bits)}`; anything else fails the test."""
        found = {}
        for name in os.listdir(self.directory):
            info = os.lstat(self.directory / name)
            self.assertTrue(os.path.isfile(self.directory / name) and not os.path.islink(self.directory / name), name)
            found[name] = ((self.directory / name).read_bytes(), info.st_mode & 0o777)
        return found

    def test_publish_is_a_compare_and_swap_that_leaves_nothing_behind(self):
        """G13: `publish` behaves like this model for any sequence of calls. Same bytes: 'unchanged'.
        Otherwise a baseline that is not the hash of the current bytes (None for a missing file):
        'conflict' and no change. Otherwise 'ready' without `write`, or 'written' with the new bytes,
        keeping an existing file's permissions and giving a new file `new_mode`. The reported
        before/after hashes are the real ones, and the directory never holds anything but the targets."""
        payloads = [b'', b'{}\n', b'export const a = 1;\n', b'\x00\xff binary', b'x' * 5000]
        statuses = set()
        for seed in range(CASES):
            for name in os.listdir(self.directory):
                os.unlink(self.directory / name)
            rng, model = random.Random(seed), {}
            with self.subTest(seed=seed):
                for _ in range(6):
                    name, data = rng.choice(['graph.json', 'tokens.mjs', 'report']), rng.choice(payloads)
                    current = model.get(name, (None, None))[0]
                    truth = None if current is None else sha256(current)
                    baseline = rng.choice([truth, truth, truth, None, sha256(rng.choice(payloads)), sha256(b'never written')])
                    write, mode = rng.random() < 0.8, rng.choice([0o644, 0o600, 0o640])
                    if current == data:
                        expected = 'unchanged'
                    elif baseline != truth:
                        expected = 'conflict'
                    elif not write:
                        expected = 'ready'
                    else:
                        expected, model[name] = 'written', (data, model[name][1] if name in model else mode)
                    result = self.publish(name, data, baseline, write=write, new_mode=mode)
                    statuses.add(result['status'])
                    after = model.get(name, (None, None))[0]
                    self.assertEqual(result, {'status': expected, 'before_sha256': truth,
                                              'after_sha256': None if after is None else sha256(after),
                                              **({'reason': result.get('reason')} if expected == 'conflict' else {})})
                    self.assertTrue(expected != 'conflict' or result['reason'])
                    self.assertEqual(self.on_disk(), model)
        self.assertEqual(statuses, {'unchanged', 'conflict', 'ready', 'written'})
        # Negative control: one leftover staging file would have failed the directory comparison.
        (self.directory / '.staging').write_bytes(b'')
        self.assertNotEqual(self.on_disk(), model)

    def test_publish_never_writes_through_a_link_or_onto_a_non_file(self):
        """G14: `publish` replaces only a plain file with one name. A symlink at the target is not
        followed (the call fails and the file it points to keeps its bytes), a hard-linked file is a
        conflict (replacing it would detach the other name), and a directory, an over-long file or a
        name with a path in it is refused. Nothing is created or removed in any of these cases."""
        (self.directory / 'real.json').write_bytes(b'original')
        os.symlink('real.json', self.directory / 'link.json')
        os.symlink('missing.json', self.directory / 'dangling.json')
        os.link(self.directory / 'real.json', self.directory / 'twin.json')
        os.mkdir(self.directory / 'folder')
        listing = sorted(os.listdir(self.directory))
        baseline = sha256(b'original')

        def unchanged():
            self.assertEqual(sorted(os.listdir(self.directory)), listing)
            self.assertEqual((self.directory / 'real.json').read_bytes(), b'original')
            self.assertEqual(os.readlink(self.directory / 'link.json'), 'real.json')
            self.assertEqual(os.readlink(self.directory / 'dangling.json'), 'missing.json')
            self.assertEqual(os.listdir(self.directory / 'folder'), [])

        for name, guess in (('link.json', baseline), ('dangling.json', None), ('folder', None), ('folder', baseline)):
            with self.assertRaises((OSError, ValueError), msg=name):
                self.publish(name, b'replacement', guess)
            unchanged()
        for name in ('real.json', 'twin.json'):
            result = self.publish(name, b'replacement', baseline)
            self.assertEqual((result['status'], result['after_sha256']), ('conflict', baseline))
            unchanged()
        for name in ('', '.', '..', 'folder/new.json', '../escape.json', str(self.directory / 'absolute.json')):
            with self.assertRaises((OSError, ValueError), msg=name):
                self.publish(name, b'replacement', None)
            unchanged()
        os.unlink(self.directory / 'twin.json')
        listing.remove('twin.json')
        with self.assertRaises(ValueError):
            self.publish('real.json', b'replacement', baseline, limit=3)
        unchanged()
        # Control: the same call without the obstacle does replace the file.
        self.assertEqual(self.publish('real.json', b'replacement', baseline, limit=64)['status'], 'written')
        self.assertEqual((self.directory / 'real.json').read_bytes(), b'replacement')
        self.assertEqual(sorted(os.listdir(self.directory)), listing)


FONT_TEXT = list('AZaz09 !@#$%&*+-.=?^_`|~') + ['é', '한', chr(0x7f), chr(0xa0), chr(0x2028), chr(0x2029), chr(0xfeff), chr(0x1f600)]
LABEL_TEXT = FONT_TEXT + list('"\'\\/<>{}[]();:,') + ['</script>', '*/', '${x}', '`']
WEB_FIELDS = {'paddingLeft': 'FLOAT', 'gap': 'FLOAT', 'borderRadius': 'FLOAT', 'borderWidth': 'FLOAT', 'width': 'FLOAT',
              'minHeight': 'FLOAT', 'fontSize': 'FLOAT', 'color': 'COLOR', 'backgroundColor': 'COLOR', 'borderColor': 'COLOR',
              'fontFamily': 'STRING', 'characters': 'TEXT', 'visible': 'BOOLEAN'}
WEB_CSS = {**CSS_NAME, 'borderWidth': 'border-width', 'width': 'width', 'minHeight': 'min-height', 'borderColor': 'border-color'}


def web_case(seed, component_names=None):
    """A graph-only design system whose strings come from everything the validators let through.

    Font families use every character the font-family rule allows except brackets; labels use any
    printable text; selectors are built from the selector alphabet with balanced parentheses.
    Returns `(graph, expected rules, rng)`: the rules a browser must see, as
    `[(selector, [(css name, token value or 'none'/'solid')])]`, worked out from the inputs alone."""
    rng = random.Random(seed)
    text = lambda alphabet, most: ''.join(rng.choice(alphabet) for _ in range(rng.randint(1, most))).strip() or 'x'
    values = {'FLOAT': lambda: rng.choice([0.5, 1, 16, 12.1, 1e-7, 1e16, 1 / 3, rng.randint(1, 512), round(rng.uniform(0.1, 99), 4)]),
              'COLOR': lambda: {c: rng.choice([0, 1, 0.1, 0.2, 1 / 3, round(rng.random(), 5)]) for c in 'rgb'},
              'STRING': lambda: text(FONT_TEXT, 12), 'TEXT': lambda: text(LABEL_TEXT, 24),
              'BOOLEAN': lambda: rng.choice([True, False])}

    def selector(depth=0):
        simple = lambda: rng.choice(['#', '.', '', '*', 'a:', '::']) + text('abcXYZ019_-', 6)
        parts = [simple() for _ in range(rng.randint(1, 3))]
        if depth < 2 and rng.random() < 0.4:
            parts.append(rng.choice([':is(', ':not(', ':where(', '(']) + selector(depth + 1) + ')')
        return rng.choice([' ', ' > ', ' + ', ' ~ ', ', ', '']).join(parts)

    tokens, components, rules = {}, {}, []
    names = component_names or [text('abcXYZ019._:/"\\ <>{}', 8) + f'#{i}' for i in range(rng.randint(1, 4))]
    for name in names:
        properties, declarations = {}, []
        for field in rng.sample(sorted(WEB_FIELDS), rng.randint(1, 6)):
            kind = WEB_FIELDS[field]
            key = f'{name}/{field}'
            tokens[key] = {'type': 'STRING' if kind == 'TEXT' else kind, 'value': values[kind]()}
            properties[field] = key
            if field == 'visible':
                declarations += [('display', 'none')] * (tokens[key]['value'] is False)
            elif field != 'characters':
                declarations.append((WEB_CSS[field], tokens[key]['value']))
        if 'borderWidth' in properties:
            declarations.append(('border-style', 'solid'))
        components[name] = {'properties': properties}
        if rng.random() < 0.85:
            components[name]['web'] = {'selector': selector()}
            if declarations:
                rules.append((components[name]['web']['selector'].strip(), declarations))
    return {'design_system': {'version': 1, 'tokens': tokens, 'components': components}}, rules, rng


def css_rules(sheet):
    """Split a stylesheet the way a CSS parser does. `{}`, `()` and `[]` nest; inside a block only
    its own closer ends it, so a bracket opened in a value swallows the `;` and `}` after it.
    Returns `(rules, clean)`: `[(selector, [declaration text])]` and whether the sheet ended between
    rules. Quotes, comments and escapes are not modelled; the caller checks none can occur."""
    closer = {'{': '}', '(': ')', '[': ']'}
    rules, stack, prelude, body, piece = [], [], '', None, ''
    for char in sheet:
        nested = bool(stack)
        if stack and char == stack[-1]:
            stack.pop()
        elif char in closer and (nested or body is not None or char != '{'):
            stack.append(closer[char])
        if body is None:
            if char == '{' and not nested:
                body = []
            else:
                prelude += char
        elif nested or char not in ';}':
            piece += char
        else:
            body += [piece.strip()] if piece.strip() else []
            piece = ''
            if char == '}':
                rules.append((prelude.strip(), body))
                prelude, body = '', None
    return rules, body is None and not prelude.strip() and not stack


def css_value(name, text):
    """Read a declaration value back into the token value it was printed from."""
    if name in ('font-family', 'display', 'border-style'):
        return text
    colour = re.fullmatch(r'rgba\((\S+), (\S+), (\S+), 1\)', text)
    length = re.fullmatch(r'(\S+)px', text)
    if name.endswith('color') and colour:
        return dict(zip('rgb', map(float, colour.groups())))
    return float(length[1]) if length else text  # text no reader of this sheet expects stays as it is and fails the comparison


def browser_view(sheet):
    """The stylesheet as `[(selector, [(css name, value)])]`, or None when it does not end cleanly."""
    rules, clean = css_rules(sheet)
    if not clean:
        return None
    return [(selector, [(name, css_value(name, value)) for name, value in (item.split(': ', 1) for item in body)])
            for selector, body in rules]


def printed(rules):
    """Expected rules with each value as the stylesheet prints it: colours as 0-255 channels."""
    return [(selector, [(name, {c: value[c] * 255 for c in 'rgb'} if isinstance(value, dict) else value)
                        for name, value in declarations]) for selector, declarations in rules]


@unittest.skipUnless(NODE, 'Node is required to evaluate the generated module and the plugin twin')
class NodeHarness(unittest.TestCase):
    @staticmethod
    def node(script, payload, *arguments):
        result = subprocess.run([NODE, '-e', script, *map(str, arguments)], input=json.dumps(payload), capture_output=True,
                                text=True, encoding='utf-8', timeout=60, check=False)
        if result.returncode:
            raise AssertionError(result.stderr[-2000:])
        return json.loads(result.stdout)


IMPORT_MODULES = r"""
const {pathToFileURL} = require('node:url');
let input = '';
process.stdin.on('data', chunk => input += chunk).on('end', async () => {
  const out = [];
  for (const file of JSON.parse(input)) {
    const exported = await import(pathToFileURL(file).href);
    out.push(Object.fromEntries(Object.keys(exported).map(name => [name, exported[name]])));
  }
  process.stdout.write(JSON.stringify(out));
});
"""


class WebProjectionInvariants(unittest.TestCase):
    PARTS = ('graphSha256', 'tokens', 'components', 'muiComponents', 'primitiveRoots', 'graphStylesheet')

    def test_stylesheet_is_one_closed_rule_per_styled_web_component(self):
        """G15: for any selector, font family and number the validators accept (brackets in font
        families aside, see the counterexample), a CSS parser sees exactly one rule per component
        that has a web selector and at least one style property, in graph order, with exactly the
        declared properties and the exact token values; nothing a value contains opens or closes a
        rule or adds a declaration."""
        styled = 0
        for seed in range(CASES):
            with self.subTest(seed=seed):
                graph, rules, _ = web_case(seed)
                sheet = resolve_design_system(graph)['graphStylesheet']
                self.assertFalse(set('"\'\\/\r\f') & set(sheet))  # so the parser model needs no strings, comments or escapes
                self.assertEqual(sheet.count('\n'), max(len(rules) - 1, 0))  # a line break only between rules
                self.assertEqual(browser_view(sheet), printed(rules))
                self.assertEqual(sheet.count('{'), len(rules))
                self.assertEqual(sheet.count('}'), len(rules))
                styled += len(rules)
        self.assertGreater(styled, CASES)
        # Negative control 1: the parser model notices an injected declaration, rule or unclosed block.
        for injected in ('x; color: red', 'x; } body { display: none', 'x(', 'x['):
            self.assertNotEqual(browser_view(f'#a {{ font-family: {injected}; }}\n#b {{ gap: 1px; }}'),
                                [('#a', [('font-family', injected)]), ('#b', [('gap', 1.0)])], injected)
        # Negative control 2: the validators are what keeps those strings out.
        base = lambda family, selector: {'design_system': {'version': 1, 'tokens': {'f': {'type': 'STRING', 'value': family}},
                                                          'components': {'c': {'properties': {'fontFamily': 'f'}, 'web': {'selector': selector}}}}}
        self.assertEqual(resolve_design_system(base('Inter', '#a'))['graphStylesheet'], '#a { font-family: Inter; }')
        for bad in ',;:{}\\"\'<>/':
            with self.assertRaises(ValueError, msg=bad):
                resolve_design_system(base('Inter' + bad + 'x', '#a'))
        for bad in ['#a {', '#a }', '#a; b', '#a"', "#a'", '#a\\', '#a/**/', '#a[b]', '@media', '#a\n', '#a(', '#a)', ')(', ' ', '']:
            with self.assertRaises(ValueError, msg=bad):
                resolve_design_system(base('Inter', bad))

    @unittest.expectedFailure
    def test_counterexample_open_bracket_in_font_family_swallows_later_rules(self):
        """G15 fails for font families with an unmatched `(` or `[`.

        Input: STRING token `A(` bound to `fontFamily` of component `a` (selector `#a`), and a
        second component `b` (selector `#b`) with `paddingLeft` 4. The validators accept it.
        Observed stylesheet: `#a { font-family: A(; }` then `#b { padding-left: 4px; }`. In CSS an
        open parenthesis starts a block that runs to its `)` or the end of the sheet, so the browser
        drops `#b` and every rule after it. Expected: two closed rules (reject or escape the bracket).
        Reachable with validated input; needs a font family name with an unbalanced bracket, so it is
        unlikely by accident, but one token can silently unstyle every later component."""
        for family in ('A(', 'A['):
            graph = {'design_system': {'version': 1, 'tokens': {'font': {'type': 'STRING', 'value': family}, 'space': {'type': 'FLOAT', 'value': 4}},
                                       'components': {'a': {'properties': {'fontFamily': 'font'}, 'web': {'selector': '#a'}},
                                                      'b': {'properties': {'paddingLeft': 'space'}, 'web': {'selector': '#b'}}}}}
            try:
                sheet = resolve_design_system(graph)['graphStylesheet']
            except ValueError:
                continue  # refusing the family is one way to keep the rule
            self.assertEqual(browser_view(sheet), [('#a', [('font-family', family)]), ('#b', [('padding-left', 4.0)])])

    def test_web_module_lines_read_back_as_the_resolved_data(self):
        """G16: the generated module is a comment plus one `export const NAME = JSON;` line per part,
        and each JSON text reads back as exactly the resolved value (same types), whatever the labels,
        names and selectors contain: quotes, backslashes, `</script>`, U+2028/U+2029, emoji."""
        for seed in range(CASES):
            with self.subTest(seed=seed):
                graph, _, _ = web_case(seed)
                result = resolve_design_system(graph)
                lines = web_module_source(result).split('\n')
                self.assertEqual(len(lines), len(self.PARTS) + 2)
                self.assertTrue(lines[0].startswith('//'))
                self.assertEqual(lines[-1], '')
                for name, line in zip(self.PARTS, lines[1:]):
                    prefix = f'export const {name} = '
                    self.assertTrue(line.startswith(prefix) and line.endswith(';'), line[:60])
                    self.assertEqual(typed(json.loads(line[len(prefix):-1])), typed(result[name]))
        # Negative control: the read-back comparison tells 16 from 16.0 and one label from another.
        self.assertNotEqual(typed(json.loads('{"a": 16}')), typed({'a': 16.0}))


class WebModuleInNode(NodeHarness):
    PARTS = WebProjectionInvariants.PARTS

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()

    def exports(self, graphs):
        files, results = [], []
        for index, graph in enumerate(graphs):
            results.append(resolve_design_system(graph))
            files.append(str(self.directory / f'tokens-{index}.mjs'))
            Path(files[-1]).write_text(web_module_source(results[-1]), encoding='utf-8')
        return results, self.node(IMPORT_MODULES, files)

    def test_module_evaluated_by_a_javascript_engine_exports_the_resolved_data(self):
        """G17: importing the generated module in JavaScript gives, for every part, the same data the
        resolver produced (numbers below 2**53), for any text in labels, selectors and names."""
        results, exported = self.exports([web_case(seed)[0] for seed in range(60)])
        for seed, (result, module) in enumerate(zip(results, exported)):
            with self.subTest(seed=seed):
                self.assertEqual(sorted(module), sorted(self.PARTS))
                for name in self.PARTS:
                    self.assertEqual(module[name], result[name], name)
        # Negative control: a number JavaScript cannot hold exactly is reported as a difference.
        graph = {'design_system': {'version': 1, 'tokens': {'big': {'type': 'FLOAT', 'value': 2 ** 53 + 1}}, 'components': {}}}
        results, exported = self.exports([graph])
        self.assertNotEqual(exported[0]['tokens'], results[0]['tokens'])

    @unittest.expectedFailure
    def test_counterexample_token_or_component_named_proto_vanishes_from_the_module(self):
        """G17 fails for the name `__proto__`.

        Input: FLOAT token `__proto__` = 4 bound to `paddingLeft` of a component named `__proto__`
        (both names pass every validator, including the `ssot/<id>` native name pattern).
        Observed in JavaScript: `tokens` and `primitiveRoots` have no such key, `components` is `{}`
        and `components.paddingLeft === 4` through the prototype. The module prints
        `{"__proto__": ...}` as an object literal, where that key sets the prototype instead of
        defining a property. Expected: `tokens.__proto__ === 4` as an own key, as in the resolved
        data. Reachable with validated input, but only with that exact name."""
        graph = {'design_system': {'version': 1, 'tokens': {'__proto__': {'type': 'FLOAT', 'value': 4}},
                                   'components': {'__proto__': {'properties': {'paddingLeft': '__proto__'}}}}}
        results, exported = self.exports([graph])
        for name in ('tokens', 'components', 'primitiveRoots'):
            self.assertEqual(exported[0][name], results[0][name], name)


def is_leaf(value):
    return (not isinstance(value, (dict, list)) or
            isinstance(value, dict) and (value.get('type') == 'VARIABLE_ALIAS' or set('rgb') <= set(value)) or
            isinstance(value, list) and all(isinstance(item, str) for item in value))


def leaf_slots(value):
    """Every `(container, key)` holding a scalar, a colour, a binding or an id list."""
    if is_leaf(value):
        return
    for key, item in (value.items() if isinstance(value, dict) else enumerate(value)):
        if is_leaf(item):
            yield value, key
        else:
            yield from leaf_slots(item)


def row_lists(value):
    if isinstance(value, dict) and not is_leaf(value):
        for item in value.values():
            yield from row_lists(item)
    elif isinstance(value, list) and not is_leaf(value):
        yield value
        for item in value:
            yield from row_lists(item)


def wrong_values(value):
    """Replacements that differ from `value` by more than any tolerance the sync allows."""
    if isinstance(value, bool):
        return [not value]
    if isinstance(value, str):
        return [value + '~', '']
    if isinstance(value, (int, float)):
        return [value + 1]
    if value is None:
        return ['~']
    if isinstance(value, list):
        return [value + ['~'], value[::-1] if len(value) > 1 else []]
    if value.get('type') == 'VARIABLE_ALIAS':
        return [{**value, 'id': value['id'] + '~'}, {**value, 'type': 'ALIAS'}, None]
    return [{**value, 'r': (value['r'] + 0.5) % 1}]


class ReadbackInvariants(GeneratedCases):
    def mutations(self, data):
        """Yield a label after applying each single-field or single-row change; undo it afterwards."""
        for container, key in list(leaf_slots(data)):
            original = container[key]
            for wrong in wrong_values(original):
                container[key] = wrong
                yield f'set {key!r} to {wrong!r}'
            del container[key]
            yield f'remove {key!r}'
            container[key] = original
            if isinstance(container, list):  # `del` shifted the list; put the item back in place
                container.pop()
                container.insert(key, original)
        for rows in list(row_lists(data)):
            for index in range(len(rows)):
                row = rows.pop(index)
                yield f'drop row {index}'
                rows.insert(index, row)
                rows.append(copy.deepcopy(row))
                yield f'repeat row {index}'
                rows.pop()

    def test_any_single_change_to_a_verified_readback_is_refused(self):
        """G8: `verify_readback` is fail-closed. Given the expected values and the paired consumer
        identities, changing, removing, dropping or repeating any one field or row of a correct
        readback raises (ValueError, or KeyError when a required field is gone).

        Outside the property, accepted by design and checked by hand: without `identities` consumer
        node ids are taken on first use; an instance may report any of its component's mains; consumer
        rows for fields the component does not declare are ignored."""
        tried = 0
        def check(graph, native, truth, rng, rate):
            nonlocal tried
            plan = build_plan(graph, native)
            data = normalize(native, plan)
            expected = {key: value for key, (_, value) in truth.items()}
            _, identities = verify_readback(plan, data, expected)
            snapshot = copy.deepcopy(data)
            for label in self.mutations(data):
                if rng.random() < rate:
                    tried += 1
                    with self.assertRaises((ValueError, KeyError), msg=label):
                        verify_readback(plan, data, expected, identities)
            self.assertEqual(data, snapshot)
            verify_readback(plan, data, expected, identities)
        for seed in range(CASES):
            with self.subTest(seed=seed):
                check(*design_case(seed), rate=1 if seed < 2 else 0.02)  # every change on two files, a sample on the rest
        self.assertGreater(tried, 4000)

    def test_a_no_op_change_is_still_accepted(self):
        """G8 control: the refusals above are not blanket. A readback that differs only by 32-bit
        rounding, by an explicit alpha of 1 or by row order still verifies."""
        def check(graph, native, truth, rng):
            plan = build_plan(graph, native)
            data = normalize(native, plan)
            expected = {key: value for key, (_, value) in truth.items()}
            _, identities = verify_readback(plan, data, expected)
            for token in data['tokens']:
                if token['type'] == 'FLOAT':
                    token['resolved'] = float32(token['resolved'])
                elif token['type'] == 'COLOR':
                    token['resolved'] = {**{c: float32(token['resolved'][c]) for c in 'rgb'}, 'a': 1}
            rng.shuffle(data['tokens'])
            rng.shuffle(data['components'])
            for component in data['components']:
                rng.shuffle(component['consumers'])
            self.assertEqual(verify_readback(plan, data, expected, identities)[1], identities)
        self.for_each_case(check)



EQUAL_MATRIX = r"""
const {graphSyncEqual} = require(process.argv[1]);
let input = '';
process.stdin.on('data', chunk => input += chunk).on('end', () => {
  const values = JSON.parse(input);
  process.stdout.write(JSON.stringify(values.map(a => values.map(b => graphSyncEqual(a, b) ? 1 : 0).join(''))));
});
"""


def model_equal(first, second):
    """"The same value" as the sync means it, written from the rule alone: booleans and text match
    exactly, colours within 1e-6 per channel, numbers when equal or when Figma's 32-bit storage
    cannot tell them apart."""
    if isinstance(first, bool) or isinstance(second, bool):
        return first is second
    if isinstance(first, dict) and isinstance(second, dict):
        return all(abs(first[channel] - second[channel]) <= 1e-6 for channel in 'rgb')
    if isinstance(first, (str, dict)) or isinstance(second, (str, dict)):
        return type(first) is type(second) and first == second
    stored = float32(first), float32(second)
    return float(first) == float(second) or (math.isfinite(stored[0]) and stored[0] == stored[1])


def equality_corpus(rng):
    """Token values crowded around the places where "the same" could flip: both sides of 32-bit
    rounding boundaries and of the 32-bit range, the 1e-6 colour tolerance, look-alike text."""
    top = 3.4028234663852886e38  # largest 32-bit float
    numbers = [0, -0.0, 1, 1.0, 12.1, 0.1, 1 / 3, 16777216, 16777217, 2 ** 53, 2 ** 53 + 1, 2 ** 127, top, 3.4028235e38,
               3.4028236e38, 1e39, 1e300, 1e-45, 7e-46, 5e-324, -12.1]
    for _ in range(36):
        value = rng.choice([rng.uniform(-1000, 1000), rng.random(), round(rng.uniform(0, 512), rng.randint(0, 3)),
                            rng.randint(-10 ** 6, 10 ** 6), rng.uniform(1, 9) * 10 ** rng.randint(-40, 37)])
        stored = float32(value)
        neighbour = float32(stored * (1 + 2.0 ** -22))  # a different 32-bit float close by
        halfway = (stored + neighbour) / 2              # where rounding changes direction
        numbers += [value, stored, neighbour, math.nextafter(halfway, -math.inf), math.nextafter(halfway, math.inf)]
    colours = []
    for _ in range(12):
        base = {channel: rng.choice([0, 1, 0.5, round(rng.uniform(0.001, 0.999), 6)]) for channel in 'rgb'}
        colours += [base, {**base, 'a': 1}, dict(reversed(list(base.items())))]
        for delta in (9e-7, 1e-6, 1.1e-6, 9e-6):
            channel = rng.choice('rgb')
            colours.append({**base, channel: base[channel] + (delta if base[channel] + delta <= 1 else -delta)})
    text = ['Inter', 'inter', 'Inter ', '1', '12.1', 'true', 'null', '{"r":0,"g":0,"b":0}', 'é', 'e' + chr(0x301), '한',
            chr(0x1f600), 'a' + chr(0x2028)]
    return [value for value in numbers if math.isfinite(value)] + colours + text + [True, False]


def value_kind(value):
    return 'BOOLEAN' if isinstance(value, bool) else 'COLOR' if isinstance(value, dict) else 'STRING' if isinstance(value, str) else 'FLOAT'


def graph_of(values):
    return {'design_system': {'version': 1, 'components': {},
                              'tokens': {f'token/{index}': {'type': value_kind(value), 'value': value} for index, value in enumerate(values)}}}


class EqualityTwins(NodeHarness):
    def test_python_and_plugin_agree_on_which_token_values_are_the_same(self):
        """G18: for every pair of token values the validators accept, `same_value` (Python) and
        `graphSyncEqual` (plugin) give the same answer, and it is the answer of the rule itself:
        exact for booleans and text, 1e-6 per colour channel, 32-bit rounding for numbers.
        (I5/I6 check the Python side only, on reflexivity, symmetry and one rounding example.)"""
        pairs = 0
        for seed in range(2):
            with self.subTest(seed=seed):
                values = equality_corpus(random.Random(seed))
                resolve_design_system(graph_of(values))  # every value is one a graph may hold
                plugin = self.node(EQUAL_MATRIX, values, BRIDGE)
                for row, first in enumerate(values):
                    for column, second in enumerate(values):
                        expected = model_equal(first, second)
                        if same_value(first, second) is not expected or plugin[row][column] != '01'[expected]:
                            self.fail(f'{first!r} vs {second!r}: rule {expected}, Python {same_value(first, second)}, plugin {plugin[row][column]}')
                pairs += len(values) ** 2
        self.assertGreater(pairs, 100000)
        # Negative control: the corpus tells the rule from its near misses (plain equality, a looser
        # or tighter colour tolerance, rounding without the range check).
        values = equality_corpus(random.Random(0))
        numbers = [value for value in values if value_kind(value) == 'FLOAT']
        colours = [value for value in values if value_kind(value) == 'COLOR']
        gap = lambda first, second: max(abs(first[channel] - second[channel]) for channel in 'rgb')
        self.assertTrue(any(model_equal(a, b) and a != b for a in numbers for b in numbers))
        self.assertTrue(any(not model_equal(a, b) and float32(a) == float32(b) for a in numbers for b in numbers))
        self.assertTrue(any(model_equal(a, b) and 5e-7 < gap(a, b) for a in colours for b in colours))
        self.assertTrue(any(not model_equal(a, b) and gap(a, b) < 2e-6 for a in colours for b in colours))

    @unittest.expectedFailure
    def test_counterexample_integer_beyond_32_bit_range_crashes_the_comparison(self):
        """G18 fails for integers of 2**128 and above.

        Input: a FLOAT token written as the integer 340282366920938463463374607431768211456 (2**128;
        the validators accept any finite integer) compared with 5. Observed: `same_value` raises
        `struct.error: int too large to convert`, which nothing catches, so `import` and `export`
        end in a traceback. Expected: False, which is what the plugin answers and what Python
        already answers for the float 3.5e38. Reachable with validated input, but only with a
        design value no real file has; it fails closed (nothing is written)."""
        big = 2 ** 128
        try:
            resolve_design_system(graph_of([big]))
        except ValueError:
            return  # refusing such a token is the other way to keep the invariant
        self.assertEqual(self.node(EQUAL_MATRIX, [big, 5], BRIDGE), ['10', '01'])
        self.assertFalse(same_value(big, 5))


def small_pair(kind, field, value):
    """The smallest paired system: one token bound to one field of one main and one instance.
    Returns the graph and a function giving the Figma file in which the token holds `stored`."""
    graph = {'design_system': {'version': 1, 'tokens': {'token': {'type': kind, 'value': value}},
                               'components': {'card': {'properties': {field: 'token'},
                                                       'native': {'mainKeys': ['main'], 'instanceKeys': ['instance']}}}}}

    def file(stored):
        nodes = []
        for identity, node_type in (('main', 'COMPONENT'), ('instance', 'INSTANCE')):
            node = {'id': identity, 'type': node_type, 'parentId': 'page', 'mainComponentId': 'main'}
            if kind == 'COLOR':
                node['fills'] = [{'type': 'SOLID', 'color': {c: stored[c] for c in 'rgb'}, 'boundVariables': {'color': alias_to('V:0')}}]
            else:
                node.update({field: stored, 'boundVariables': {field: alias_to('V:0')}})
            nodes.append(node)
        return {'fileKey': 'file', 'pageId': 'page', 'nodes': nodes,
                'variables': [{'id': 'V:0', 'name': 'token', 'resolvedType': kind, 'valuesByMode': {'mode': stored},
                               'variableCollectionId': 'collection'}],
                'collections': [{'id': 'collection', 'modes': [{'modeId': 'mode'}], 'defaultModeId': 'mode'}]}
    return graph, file


def slots(value):
    """Every `(container, key)` in a JSON value, at any depth."""
    for key, item in (value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()):
        yield value, key
        yield from slots(item)


JUNK = [None, True, False, 0, -1, 1.5, '', ' ', 'x', [], {}, [1], {'a': 1}, {'id': 'x'}, {'type': 'VARIABLE_ALIAS', 'id': 'x'},
        {'r': 0, 'g': 0, 'b': 0}, 'token/0', 'alias/0']


class PairedFiles(GeneratedCases):
    """A graph on disk together with the pairing receipt of the Figma file that matches it."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()

    def pair(self, graph, native):
        folder = Path(tempfile.mkdtemp(dir=self.directory))
        path = folder / 'graph.json'
        path.write_bytes(_encode(graph))
        loaded = load_graph(path)
        plan = build_plan(loaded, native)
        pairing = receipt(loaded, plan, normalize(native, plan))
        (folder / 'pairing.json').write_bytes(_encode(pairing))
        return folder, path, pairing

    def command(self, *arguments):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = graph_sync.main([str(argument) for argument in arguments])
        return code, out.getvalue(), err.getvalue()

    def status(self, folder, readback=None):
        arguments = ['status', '--graph', folder / 'graph.json', '--pairing', folder / 'pairing.json']
        if readback is not None:
            (folder / 'readback.json').write_bytes(_encode(readback))
            arguments += ['--readback', folder / 'readback.json']
        return self.command(*arguments)

    def designer_edit(self, graph, native, truth, rng):
        """The file after one to three root variables got new values: `(file, {root: new value})`."""
        roots = sorted({root for root, _ in truth.values()})
        changed = {root: fresh_value(graph['design_system']['tokens'][root]['type'], rng, truth[root][1])
                   for root in rng.sample(roots, rng.randint(1, min(3, len(roots))))}
        file = copy.deepcopy(native)
        for root, value in changed.items():
            set_native_root(file, truth, root, value)
        return file, changed

    def apply_import(self, path, pairing, file, out):
        with contextlib.redirect_stderr(io.StringIO()):
            return import_values(path, pairing, file, path.parent / 'tokens.mjs', out, True)

    def test_import_moves_exactly_the_edited_roots_and_then_settles(self):
        """G19: after a designer changes some root variables, `import --apply`
        (a) reports exactly those roots, each with the value the file holds,
        (b) leaves a graph that differs from the old one in those values only (same keys, same order),
        (c) reports the SHA-256 of the graph bytes now on disk,
        (d) leaves the web module equal to the projection of that graph, and
        (e) has reached a fixed point: importing the same file again reports no updates and changes
            no byte, and a plan of the new graph against the same file has nothing to sync."""
        def check(graph, native, truth, rng):
            folder, path, pairing = self.pair(graph, native)
            file, changed = self.designer_edit(graph, native, truth, rng)
            if rng.random() < 0.5:
                file = as_figma_stores_it(file)
            held = {root: next(variable['valuesByMode']['mode'] for variable in file['variables'] if variable['name'] == root)
                    for root in changed}
            report = self.apply_import(path, pairing, file, folder / 'first')
            self.assertEqual(typed(report['updates']), typed(held))
            expected = copy.deepcopy(graph)
            for root, value in held.items():
                expected['design_system']['tokens'][root]['value'] = value
            after = json.loads(path.read_bytes())
            self.assertEqual(typed(after), typed(expected))
            self.assertEqual(list(after['design_system']['tokens']), list(graph['design_system']['tokens']))
            self.assertEqual((report['applied'], report['graph_sha256_after']), (True, sha256(path.read_bytes())))
            web = folder / 'tokens.mjs'
            self.assertEqual(web.read_bytes(), web_module_source(resolve_design_system(load_graph(path))).encode('utf-8'))
            settled = path.read_bytes(), web.read_bytes()
            self.assertEqual(self.apply_import(path, pairing, file, folder / 'second')['updates'], {})
            self.assertEqual((path.read_bytes(), web.read_bytes()), settled)
            self.assertEqual(selection_manifest(build_plan(load_graph(path), file))['changes'], [])
        self.for_each_case(check, cases=40)  # each applied import syncs about nine files to disk; G10 and G20 run 200

    def test_status_reports_drift_exactly_when_import_would_change_the_graph(self):
        """G20: `status --readback` prints `native_matches_graph: true` exactly when a dry-run
        `import` of the same readback reports no updates, and those updates are exactly the roots
        the designer changed, with their new values. Proven for readbacks that repeat the graph's
        values literally (true, no updates) and for files with edited roots (false, those roots).
        For the values Figma really returns, see the counterexample below."""
        seen = {True: 0, False: 0}
        def check(graph, native, truth, rng):
            folder, path, pairing = self.pair(graph, native)
            file, changed = self.designer_edit(graph, native, truth, rng)
            readback, expected = rng.choice([(native, {}), (file, changed)])
            code, out, err = self.status(folder, readback)
            self.assertEqual((code, err), (0, ''))
            updates = import_values(path, pairing, readback, folder / 'tokens.mjs', folder / 'import')['updates']
            self.assertEqual(typed(updates), typed(expected))
            self.assertIs(json.loads(out)['native_matches_graph'], not updates)
            seen[not updates] += 1
        self.for_each_case(check)
        self.assertGreater(min(seen.values()), 60)

    @unittest.expectedFailure
    def test_counterexample_status_calls_an_untouched_figma_file_drifted(self):
        """G20 fails for the values Figma actually returns.

        Input: graph FLOAT token 12.1 bound to `paddingLeft`; the readback of the untouched file
        holds 12.100000381469727, because Figma stores 32-bit floats. Likewise a COLOR token
        {r, g, b} read back with the alpha Figma adds, {r, g, b, a: 1}.
        Observed: `status --readback` prints `native_matches_graph: false`, although `import` of the
        same readback reports no updates and the pairing verified against those very values.
        Expected: true. `status` compares with `==` where every other path uses `same_value`.
        Reachable with ordinary validated input: any size that is not exactly a 32-bit float, any
        colour. Nothing is written, but the command reports drift that does not exist."""
        for kind, field, value, stored in (('FLOAT', 'paddingLeft', 12.1, float32(12.1)),
                                           ('COLOR', 'backgroundColor', {'r': 0, 'g': 0.5, 'b': 1}, {'r': 0, 'g': 0.5, 'b': 1, 'a': 1})):
            graph, file = small_pair(kind, field, value)
            folder, path, pairing = self.pair(graph, file(value))
            self.assertEqual(import_values(path, pairing, file(stored), folder / 'tokens.mjs', folder / 'import')['updates'], {})
            code, out, _ = self.status(folder, file(stored))
            self.assertEqual((code, json.loads(out)['native_matches_graph']), (0, True), kind)

    def test_a_corrupted_graph_is_refused_or_reported_changed_never_crashed_on(self):
        """G21: with any one field of the graph file replaced by a wrong value or removed, `status`
        (which checks the graph against its pairing) either refuses (exit 2, one `graph_sync:` line
        on stderr, nothing on stdout) or answers (exit 0, one JSON line) that the graph no longer
        matches its pairing; it never raises and never calls a changed graph matching. A root
        given another valid value is always answered, never refused."""
        refused = answered = 0
        def check(graph, native, truth, rng):
            nonlocal refused, answered
            folder, path, _ = self.pair(graph, native)
            original = path.read_bytes()
            for valid_edit in (False, rng.random() < 0.5):
                damaged = copy.deepcopy(graph)
                if valid_edit:
                    label = rng.choice(sorted({root for root, _ in truth.values()}))
                    token = damaged['design_system']['tokens'][label]
                    token['value'] = fresh_value(token['type'], rng, token['value'])
                else:
                    container, key = rng.choice(list(slots(damaged)))
                    label = key, rng.choice([value for value in JUNK if value != container[key]] + (['REMOVE'] if isinstance(container, dict) else []))
                    if label[1] == 'REMOVE':
                        del container[key]
                    else:
                        container[key] = label[1]
                path.write_bytes(_encode(damaged))
                code, out, err = self.status(folder)
                if code == 2:
                    refused += 1
                    self.assertEqual((out, err.count('\n'), valid_edit), ('', 1, False), label)
                    self.assertTrue(err.startswith('graph_sync: '), err)
                else:
                    answered += 1
                    self.assertEqual((code, err, out.count('\n')), (0, '', 1), label)
                    self.assertEqual(json.loads(out)['graph_matches_pairing'], path.read_bytes() == original)
        self.for_each_case(check)
        self.assertGreater(refused, 200)
        self.assertGreater(answered, 60)
        # Negative control: the undamaged graph is answered, and answered as matching.
        graph, native, _, _ = design_case(0)
        self.assertEqual(json.loads(self.status(self.pair(graph, native)[0])[1])['graph_matches_pairing'], True)

    @unittest.expectedFailure
    def test_counterexample_huge_integer_in_the_graph_is_a_crash_not_a_refusal(self):
        """G21 fails when the wrong value is a huge integer.

        Input: a FLOAT token whose value is the integer 10**400 (legal JSON; `decode_json` reads it).
        Observed: `status`, `export` and `import` raise OverflowError `int too large to convert to
        float` from the value check, which the command line does not catch: a traceback instead of
        exit 2. Expected: the usual refusal, `invalid FLOAT token value`. Reachable only by writing a
        400-digit number into the graph by hand; it fails closed (nothing is written)."""
        graph, file = small_pair('FLOAT', 'paddingLeft', 4)
        folder, path, _ = self.pair(graph, file(4))
        graph['design_system']['tokens']['token']['value'] = 10 ** 400
        path.write_bytes(_encode(graph))
        self.assertEqual(self.status(folder)[0], 2)

    @unittest.expectedFailure
    def test_counterexample_malformed_readback_is_a_crash_not_a_refusal(self):
        """The same contract for the readback file: G8 shows a wrong value or a missing row is
        refused, but a wrong shape is not.

        Input: a readback in which one layer has `"boundVariables": null` (or a layer that is a
        number). Observed: AttributeError `'NoneType' object has no attribute 'get'`, uncaught by
        `status`, `export` and `import`: a traceback instead of exit 2. Expected: exit 2 with one
        line. Not reachable with a readback the plugin wrote; only a damaged or hand-made file gets
        here, and it fails closed (nothing is written)."""
        graph, file = small_pair('FLOAT', 'paddingLeft', 4)
        folder, _, _ = self.pair(graph, file(4))
        readback = file(4)
        readback['nodes'][0]['boundVariables'] = None
        self.assertEqual(self.status(folder, readback)[0], 2)


COMMIT_FIELDS = r"""
const {commitComponentFields} = require(process.argv[1]);
let input = '';
process.stdin.on('data', chunk => input += chunk).on('end', () => {
  process.stdout.write(JSON.stringify(JSON.parse(input).map(([spec, selection, observed]) => {
    try { return {accepted: commitComponentFields(spec, selection, observed)}; } catch (error) { return {refused: String(error.message)}; }
  })));
});
"""
FIELD_VALUES = {'FLOAT': [4, 12.1, 0, -3.5, 1e-7], 'STRING': ['Inter', 'é 한', 'x'], 'BOOLEAN': [True, False],
                'TEXT': ['Buy now', '“as is”', 'a' * 2000, 'né' + chr(0x1f600)],
                'COLOR': [{'r': 0, 'g': 0.5, 'b': 1}, {'r': 1, 'g': 1, 'b': 1, 'a': 1}], 'INSTANCE_SWAP': ['1:2', 'icon/close', 'Icon.Close-2']}
WRONG_VALUES = {'FLOAT': ['4', True, None], 'STRING': ['', '  ', 4, 'a\tb'], 'BOOLEAN': [0, 'true'],
                'TEXT': ['x' * 2001, ' ', 'key sk-' + 'a1' * 8, 'line\nbreak'],
                'COLOR': [{'r': 0, 'g': 0}, {'r': 2, 'g': 0, 'b': 0}, {'r': 0, 'g': 0, 'b': 0, 'a': 0.5}, '#fff'],
                'INSTANCE_SWAP': ['https://x', ' 1:2', 'a b', '']}
FAULTS = ['schema', 'component', 'duplicate field', 'no after', 'property key', 'value', 'type', 'unknown field', 'field twice',
          'nothing selected', 'half a token group', 'stale', 'not observed', 'observed is a list']


def field_case(rng):
    """A component-field selection as both twins receive it, with at most one planted fault.
    Returns `(spec, selection, observed, fault, result)`; `result` is what an accepted call must
    return, built from the request alone."""
    fields, observed, kinds, groups = [], {}, {}, {}
    shared = rng.random() < 0.5
    for index, name in enumerate(rng.sample(['paddingLeft', 'paddingRight', 'label', 'visible', 'fill', 'icon', '한', 'a.b'], rng.randint(2, 5))):
        kind = kinds[name] = 'FLOAT' if shared and index < 2 else rng.choice(sorted(FIELD_VALUES))
        before, after = rng.choice(FIELD_VALUES[kind]), rng.choice(FIELD_VALUES[kind])
        item = {'field': name, 'before': before, 'after': after, **rng.choice([{'type': kind}, {'type': kind}, {}])}
        if shared and index < 2:
            item['token'] = 'space/shared'
        elif rng.random() < 0.3:
            item['token'] = rng.choice([None, f'token/{index}'])
        if rng.random() < 0.3:
            item['property_key'] = f'Prop {index}#1:{index}'
        if kind == 'INSTANCE_SWAP' and 'type' in item and rng.random() < 0.5:
            item['allowed_swap_ids'] = FIELD_VALUES[kind]
        fields.append(item)
        groups.setdefault(item.get('token') or name, []).append(name)
        observed[name] = figma_number(before) if kind == 'FLOAT' and rng.random() < 0.5 else before
    selection = [name for group in rng.sample(sorted(groups), rng.randint(1, len(groups))) for name in groups[group]]
    rng.shuffle(selection)
    spec = {'schema': 'figma-flow-component-field-v1', 'fields': fields,
            'component': {'id': 'card', 'node_id': '1:2', 'main_component_id': '1:1'}}
    picked = [item for item in fields if item['field'] in selection]
    result = {'node_id': '1:2', 'main_component_id': '1:1',
              'applied': [{'id': 'card', 'field': item['field'], 'value': item['after'],
                           **({'property_key': item['property_key']} if 'property_key' in item else {})} for item in picked],
              'skipped': [{'field': item['field']} for item in fields if item not in picked],
              'values': {**observed, **{item['field']: item['after'] for item in picked}},
              'baseline': {item['field']: item['after'] for item in picked}, 'full_apply': len(picked) == len(fields)}
    result['readback'] = result['values']
    fault, target = rng.choice([None] * 6 + FAULTS), rng.choice(fields)
    if fault == 'schema':
        spec['schema'] = 'figma-flow-component-field-v2'
    elif fault == 'component':
        spec['component'][rng.choice(['id', 'node_id', 'main_component_id'])] = rng.choice(['', '  ', 7])
    elif fault == 'duplicate field':
        fields.append(dict(target))
    elif fault == 'no after':
        del target[rng.choice(['before', 'after'])]
    elif fault == 'property key':
        target['property_key'] = rng.choice(['NoHash', '#1:2', 'Name#', ' #1', 7])
    elif fault == 'value':
        target.update({'type': kinds[target['field']], rng.choice(['before', 'after']): rng.choice(WRONG_VALUES[kinds[target['field']]])})
    elif fault == 'type':
        target['type'] = 'VECTOR'
    elif fault == 'unknown field':
        selection.append('nope')
    elif fault == 'field twice':
        selection.append(selection[0])
    elif fault == 'nothing selected':
        selection = []
    elif fault == 'half a token group' and shared:
        selection = [name for name in selection if name not in groups['space/shared']] + [groups['space/shared'][0]]
    elif fault == 'stale':
        observed[selection[0]] = fresh_value(kinds[selection[0]] if kinds[selection[0]] in ('FLOAT', 'COLOR', 'BOOLEAN') else 'STRING',
                                             rng, observed[selection[0]])
    elif fault == 'not observed':
        del observed[selection[0]]
    elif fault == 'observed is a list':
        observed = []
    else:
        fault = None
    return spec, selection, observed, fault, result


class ComponentFieldTwins(NodeHarness):
    def test_python_and_plugin_commit_the_same_component_fields(self):
        """G22: for the same request, `commit_component_fields` (Python) and `commitComponentFields`
        (plugin) both refuse or both return the same result; a request with one planted fault is
        refused, and a clean one is accepted with exactly the selected fields set to their `after`
        values, the rest listed as skipped, and nothing else changed. (Existing tests compare the
        twins on one hand-written request.)"""
        cases = [field_case(random.Random(seed)) for seed in range(400)]
        plugin = self.node(COMMIT_FIELDS, [case[:3] for case in cases], BRIDGE)
        accepted = 0
        for seed, ((spec, selection, observed, fault, result), answer) in enumerate(zip(cases, plugin)):
            with self.subTest(seed=seed, fault=fault):
                if fault:
                    with self.assertRaises(ValueError):
                        commit_component_fields(spec, selection, observed)
                    self.assertIn('refused', answer)
                else:
                    self.assertEqual(typed(commit_component_fields(spec, selection, observed)), typed(result))
                    self.assertEqual(answer, {'accepted': result})
                    accepted += 1
        self.assertGreater(accepted, 100)
        self.assertEqual({case[3] for case in cases}, {None, *FAULTS})

    @unittest.expectedFailure
    def test_counterexample_long_emoji_label_is_accepted_by_python_and_refused_by_the_plugin(self):
        """G22 fails for TEXT between the two ways of counting 2000.

        Input: a TEXT field whose new value is 1001 emoji: 1001 characters to Python's `len`, 2002
        UTF-16 units to JavaScript's `.length`; the limit `componentFields.maxTextLength` is 2000.
        Observed: Python accepts the request, the plugin twin throws `invalid component field
        value`. Expected: one verdict. Reachable with ordinary validated input (a long label with
        emoji). Impact today is small: only the Python twin is called in production
        (`sync_selected_component_fields`); the plugin twin is exported but not wired in."""
        label = chr(0x1f600) * 1001
        request = [{'schema': 'figma-flow-component-field-v1', 'component': {'id': 'card', 'node_id': '1:2', 'main_component_id': '1:1'},
                    'fields': [{'field': 'label', 'type': 'TEXT', 'before': 'Buy', 'after': label}]}, ['label'], {'label': 'Buy'}]
        try:
            python = {'accepted': commit_component_fields(*request)}
        except ValueError:
            python = {'refused': True}
        self.assertEqual(sorted(python), sorted(self.node(COMMIT_FIELDS, [request], BRIDGE)[0]))

if __name__ == '__main__':
    unittest.main()
