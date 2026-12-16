"""Seeded property checks for the Design sync core (`tools/graph_sync.py`).

Each test states one invariant and checks it on many generated design systems.
A failing case prints its seed so it can be replayed with `case(seed)`.
"""
import hashlib
import json
from pathlib import Path
import random
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from graph_design_system import _encode
import graph_sync
from graph_sync import build_plan, normalize, same_value, selection_manifest, verify_readback

CASES = 200
FIELDS = ('paddingLeft', 'paddingRight', 'paddingTop', 'paddingBottom')


def float32(value):
    return struct.unpack('f', struct.pack('f', value))[0]


def case(seed):
    """A random single-mode design system: scalar roots, alias tokens, bound mains and instances."""
    rng = random.Random(seed)
    tokens, components, variables, nodes = {}, {}, [], []
    roots = [f'space/{j}' for j in range(rng.randint(1, 4))]
    for j, name in enumerate(roots):
        value = rng.choice([rng.randint(0, 64), round(rng.uniform(0, 64), rng.randint(1, 3))])
        tokens[name] = {'type': 'FLOAT', 'value': value}
        variables.append({'id': f'root-{j}', 'name': name, 'resolvedType': 'FLOAT',
                          'valuesByMode': {'mode': value}, 'variableCollectionId': 'collection'})
    root_id = {name: f'root-{j}' for j, name in enumerate(roots)}
    for i in range(rng.randint(1, 5)):
        properties, bindings, values = {}, {}, {}
        for field in rng.sample(FIELDS, rng.randint(1, len(FIELDS))):
            root = rng.choice(roots)
            if rng.random() < 0.5:
                key, identity = root, root_id[root]
            else:
                key, identity = f'card/{i}/{field}', f'alias-{i}-{field}'
                tokens[key] = {'type': 'FLOAT', 'alias': root}
                variables.append({'id': identity, 'name': key, 'resolvedType': 'FLOAT',
                                  'valuesByMode': {'mode': {'type': 'VARIABLE_ALIAS', 'id': root_id[root]}},
                                  'variableCollectionId': 'collection'})
            properties[field] = key
            bindings[field] = {'type': 'VARIABLE_ALIAS', 'id': identity}
            values[field] = tokens[root]['value']
        main, instance = f'main-{i}', f'instance-{i}'
        components[f'card-{i}'] = {'properties': properties, 'web': {'selector': f'#card-{i}'},
                                   'native': {'mainKeys': [main], 'instanceKeys': [instance]}}
        for key, kind in ((main, 'COMPONENT'), (instance, 'INSTANCE')):
            nodes.append({'id': key, 'type': kind, 'parentId': 'page', 'mainComponentId': main,
                          **values, 'boundVariables': dict(bindings)})
    graph = {'design_system': {'version': 1, 'tokens': tokens, 'components': components}}
    native = {'fileKey': 'file', 'pageId': 'page', 'variables': variables, 'nodes': nodes,
              'collections': [{'id': 'collection', 'modes': [{'modeId': 'mode'}], 'defaultModeId': 'mode'}]}
    return graph, native, rng


def root_of(graph, key):
    tokens = graph['design_system']['tokens']
    while 'alias' in tokens[key]:
        key = tokens[key]['alias']
    return key


class GraphSyncInvariants(unittest.TestCase):
    def for_each_case(self, check):
        for seed in range(CASES):
            with self.subTest(seed=seed):
                check(*case(seed))

    def test_plan_is_a_pure_function_of_graph_and_native_order(self):
        """I1: the plan bytes depend only on the inputs, not on how the native lists are ordered."""
        def check(graph, native, rng):
            first = _encode(build_plan(graph, native))
            self.assertEqual(first, _encode(build_plan(graph, native)))
            shuffled = {**native, 'variables': rng.sample(native['variables'], len(native['variables']))}
            self.assertEqual(first, _encode(build_plan(graph, shuffled)))
        self.for_each_case(check)

    def test_unchanged_native_round_trips_through_normalize_and_verify(self):
        """I2: reading back an untouched file always verifies, and its values are the graph values."""
        def check(graph, native, _):
            plan = build_plan(graph, native)
            before, _ = verify_readback(plan, normalize(native, plan))
            for key, value in before.items():
                self.assertTrue(same_value(value, graph['design_system']['tokens'][root_of(graph, key)]['value']))
        self.for_each_case(check)

    def test_manifest_is_the_exact_root_consumer_closure(self):
        """I3: one token change per changed root, one field change per bound consumer, unique identities."""
        def check(graph, native, rng):
            plan = build_plan(graph, native)
            changed = set(rng.sample(sorted({t['root_variable_id'] for t in plan['tokens']}), 1))
            for token in plan['tokens']:
                if token['root_variable_id'] in changed:
                    token['value'] = token['value'] + 1
            manifest = selection_manifest(plan)
            changes = manifest['changes']
            by_key = {t['key']: t for t in plan['tokens']}
            expected_fields = {(c['id'], field) for c in plan['components'] for field, key in c['properties'].items()
                               if by_key[key]['root_variable_id'] in changed}
            self.assertEqual(sum(c['kind'] == 'token' for c in changes), len(changed))
            self.assertEqual({(c['component_id'], c['field']) for c in changes if c['kind'] == 'component_field'},
                             expected_fields)
            self.assertEqual(len({c['identity'] for c in changes}), len(changes))
            self.assertEqual(manifest['plan_sha256'], hashlib.sha256(_encode(plan)).hexdigest())
        self.for_each_case(check)

    def test_manifest_shows_each_value_exactly_as_json_prints_it(self):
        """I4b: the before/after text of every change is the JSON text of that exact value."""
        graph, native, _ = case(0)
        plan = build_plan(graph, native)
        values = [0.0, 1, -0.0, 2.5, True, 'x', None, {'r': 0, 'g': 0, 'b': 0}, 1.0, 7]
        plan['tokens'] = [{**plan['tokens'][0], 'key': f'k{i}', 'root_variable_id': f'r{i}', 'variable_id': f'r{i}',
                           'before': before, 'value': after}
                          for i, (before, after) in enumerate(zip(values, values[1:] + values[:1]))]
        plan['components'] = []
        shown = json.JSONEncoder(ensure_ascii=False).encode
        for change in selection_manifest(plan)['changes']:
            token = next(t for t in plan['tokens'] if t['root_variable_id'] == change['root'])
            self.assertEqual(change['before'], shown(token['before']))
            self.assertEqual(change['after'], shown(token['value']))

    def test_fast_identity_equals_the_canonical_graph_encoding(self):
        """I4: the manifest's direct identity bytes equal `_encode` of the same dict for any string."""
        alphabet = 'aZ09 _-/."\\\n\t\x00\x1f\x7fé  한\U0001f600'
        rng = random.Random(4)
        for _ in range(2000):
            pairs = tuple((key, ''.join(rng.choice(alphabet) for _ in range(rng.randint(0, 12))))
                          for key in rng.sample(['kind', 'root', 'component', 'field'], rng.randint(1, 3)))
            self.assertEqual(graph_sync._flat_identity(*pairs), hashlib.sha256(_encode(dict(pairs))).hexdigest())
        for odd in (None, 7, 1.5, True, {'nested': 'x'}):
            self.assertEqual(graph_sync._flat_identity(('root', odd)), hashlib.sha256(_encode({'root': odd})).hexdigest())

    def test_same_value_is_reflexive_and_symmetric(self):
        """I5: same_value is reflexive and symmetric on every value kind the sync compares."""
        rng = random.Random(5)
        def value():
            kind = rng.randrange(5)
            if kind == 0:
                return rng.uniform(-1e6, 1e6)
            if kind == 1:
                return rng.randint(-1000, 1000)
            if kind == 2:
                return rng.choice([True, False])
            if kind == 3:
                return rng.choice(['Inter', 'Roboto', ''])
            return {c: rng.random() for c in 'rgb'}
        for _ in range(3000):
            a, b = value(), value()
            self.assertTrue(same_value(a, a))
            self.assertEqual(same_value(a, b), same_value(b, a))
        self.assertFalse(same_value(True, 1))
        self.assertFalse(same_value(0, False))

    def test_same_value_color_tolerance_is_not_transitive(self):
        """Counterexample: the 1e-6 colour tolerance is not an equivalence relation.

        Pairwise checks such as verify_readback's per-root consistency compare each row with the
        previous one, so a chain of rows can drift further than the tolerance. This pins the
        behaviour so a future change to it is deliberate."""
        a, b, c = ({'r': r, 'g': 0, 'b': 0} for r in (0.0, 0.0000009, 0.0000018))
        self.assertTrue(same_value(a, b))
        self.assertTrue(same_value(b, c))
        self.assertFalse(same_value(a, c))

    def test_fractional_float_matches_its_figma_float32_readback(self):
        """I6 (was a counterexample): Figma stores FLOAT variables at 32-bit precision.

        A graph value such as 12.1 reads back as 12.100000381469727. Before the fix the sync
        treated that as a different value, so readback verification failed and an unchanged
        token kept showing as a pending change."""
        rng = random.Random(6)
        for _ in range(2000):
            value = round(rng.uniform(-4096, 4096), rng.randint(1, 4))
            self.assertTrue(same_value(value, float32(value)), value)
            self.assertTrue(same_value(float32(value), value), value)
        self.assertFalse(same_value(12.1, 12.2))
        self.assertFalse(same_value(16, 17))
        self.assertTrue(same_value(3.4e39, 3.4e39))
        self.assertFalse(same_value(3.4e39, 3.5e39))

    def test_float32_readback_verifies_against_expected_graph_values(self):
        def check(graph, native, _):
            plan = build_plan(graph, native)
            stored = json.loads(json.dumps(native))
            for variable in stored['variables']:
                value = variable['valuesByMode']['mode']
                if isinstance(value, (int, float)):
                    variable['valuesByMode']['mode'] = float32(value)
            for node in stored['nodes']:
                for field in FIELDS:
                    if field in node:
                        node[field] = float32(node[field])
            expected = {t['key']: graph['design_system']['tokens'][root_of(graph, t['key'])]['value'] for t in plan['tokens']}
            verify_readback(plan, normalize(stored, plan), expected=expected)
        self.for_each_case(check)

    def test_native_alias_cycle_is_rejected(self):
        """Regression: a stored plan whose native aliases form a cycle must not loop or verify."""
        graph, native, _ = case(0)
        plan = build_plan(graph, native)
        first = native['variables'][0]
        first['valuesByMode']['mode'] = {'type': 'VARIABLE_ALIAS', 'id': first['id']}
        with self.assertRaisesRegex(ValueError, 'native alias cycle'):
            normalize(native, plan)


if __name__ == '__main__':
    unittest.main()
