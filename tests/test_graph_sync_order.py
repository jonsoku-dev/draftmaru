"""Preserve Design readback identity, traversal and selection order across indexing."""
from copy import deepcopy
import unittest

from tests.test_graph_sync import build_plan, fixture, normalize, verify_readback
from graph_sync import selection_manifest


class GraphSyncOrderTests(unittest.TestCase):
    def setUp(self):
        self.graph, self.native = fixture()
        self.plan = build_plan(self.graph, self.native)

    def test_cross_parent_text_order_follows_native_rows_at_each_depth(self):
        text = self.native['nodes'][1]
        self.native['nodes'].extend([
            {'id': 'a', 'parentId': 'main', 'type': 'FRAME'},
            {'id': 'b', 'parentId': 'main', 'type': 'FRAME'},
            {**text, 'id': 'second-parent', 'parentId': 'b'},
            {**text, 'id': 'first-parent', 'parentId': 'a'},
        ])
        group = normalize(self.native, self.plan)['components'][0]
        self.assertEqual([c['node_id'] for c in group['consumers'] if c['field'] == 'fontSize'],
                         ['main.text', 'second-parent', 'first-parent'])

    def test_same_row_can_own_both_keys_but_collisions_are_ambiguous(self):
        self.native['nodes'].append({'id': 'extra', 'semanticKey': 'main'})
        with self.assertRaisesRegex(ValueError, 'ambiguous main'):
            build_plan(self.graph, self.native)
        with self.assertRaisesRegex(ValueError, 'ambiguous component'):
            normalize(self.native, self.plan)

    def test_duplicate_readback_rows_do_not_count_as_coverage(self):
        for key, label in [('tokens', 'token'), ('components', 'component')]:
            actual = normalize(self.native, self.plan)
            actual[key][-1] = deepcopy(actual[key][0])
            with self.assertRaisesRegex(ValueError, label + ' coverage mismatch'):
                verify_readback(self.plan, actual)

    def test_duplicate_native_variable_names_are_ambiguous(self):
        self.native['variables'].append(deepcopy(self.native['variables'][0]))
        with self.assertRaisesRegex(ValueError, 'ambiguous native token'):
            build_plan(self.graph, self.native)

    def test_alias_targets_follow_fields_even_when_keys_sort_differently(self):
        root, alias, padding = self.plan['tokens']
        root['value'] = alias['value'] = 20
        self.plan['tokens'] = [alias, padding, root]
        self.plan['components'][0]['properties']['paddingRight'] = root['key']
        changes = selection_manifest(self.plan)['changes']
        self.assertEqual([item['name'] for item in changes],
                         [root['variable_name'], 'button.fontSize', 'button.paddingRight'])
        self.assertEqual(changes[0]['targets'], [row['name'] for row in changes[1:]])
        self.assertEqual(changes[0]['token_keys'], sorted((root['key'], alias['key'])))
        self.assertEqual(len({row['group'] for row in changes}), 1)
