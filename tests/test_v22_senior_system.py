#!/usr/bin/env python3
"""Tests for Figma Flow v2.2.0 Senior Figma System Python extensions."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import design_adoption
import design_system
import figma_bridge
import figma_follow
import graph_design_system
import graph_sync
import relay_view
import token_code_scope


class V22SeniorSystemTests(unittest.TestCase):
    def test_multi_mode_design_adoption_viewport_and_theme(self):
        compiled = design_adoption.compile_adoption(
            {
                'collection': 'Spacing/Responsive',
                'modes': {
                    'Desktop': {'space': {'gap': {'$type': 'dimension', '$value': {'unit': 'px', 'value': 24}}}},
                    'Tablet': {'space': {'gap': {'$type': 'dimension', '$value': {'unit': 'px', 'value': 16}}}},
                    'Mobile': {'space': {'gap': {'$type': 'dimension', '$value': {'unit': 'px', 'value': 12}}}},
                },
                'bindings': [{
                    'main': '1:10',
                    'node': '1:10',
                    'instances': ['2:10'],
                    'field': 'gap',
                    'token': 'space/gap',
                    'before': 16,
                }],
            },
            re.compile(r'\d+:\d+'),
        )
        self.assertEqual(compiled['modes'], ['Desktop', 'Tablet', 'Mobile'])
        self.assertEqual(compiled['tokens'][0]['values'], {'Desktop': 24, 'Tablet': 16, 'Mobile': 12})

    def test_exposed_instances_validation_and_readback_compare(self):
        source = {
            'version': 1,
            'tokens': {
                'color': {'bg': {'$type': 'color', '$value': '#ffffff'}, 'ink': {'$type': 'color', '$value': '#111111'}},
                'type': {'body': {'$type': 'fontFamily', '$value': 'Inter'}, 'md': {'$type': 'dimension', '$value': '16px'}},
                'space': {'sm': {'$type': 'dimension', '$value': '8px'}},
                'radius': {'sm': {'$type': 'dimension', '$value': '4px'}},
            },
            'components': {
                'icon_star': {
                    'variants': {'default': {'color': 'color.ink'}},
                },
                'icon_heart': {
                    'variants': {'default': {'color': 'color.ink'}},
                },
                'action_chip': {
                    'exposed_instances': ['icon'],
                    'swap_targets': ['icon_star', 'icon_heart'],
                    'properties': {
                        'iconSwap': {
                            'type': 'INSTANCE_SWAP',
                            'name': 'Icon',
                            'target': 'icon',
                            'default_value': {'component': 'icon_star', 'variant': 'default'},
                            'preferred_values': [{'component': 'icon_heart', 'variant': 'default'}],
                        }
                    },
                    'variants': {'primary': {'background': 'color.bg', 'color': 'color.ink', 'font-size': 'type.md', 'font-family': 'type.body'}},
                },
            },
            'screens': [{
                'id': 'home',
                'title': 'Home',
                'trace': ['REQ-1'],
                'elements': [{'id': 'chip_1', 'kind': 'component', 'component': 'action_chip', 'variant': 'primary', 'text': 'Save'}],
            }],
        }
        compiled = design_system.compile_design(source)
        self.assertEqual(compiled['components']['action_chip']['exposed_instances'], ['icon'])

        # Reject invalid non-slot entry in exposed_instances
        bad = json.loads(json.dumps(compiled))
        bad['components']['action_chip']['exposed_instances'] = ['missing_slot']
        with self.assertRaises(ValueError):
            figma_bridge.validate_component_properties(bad['components'], bad['screens'])

        # Readback check verifies isExposedInstance
        page_readback = {
            'id': '0:1',
            'semantic_id': 'page',
            'type': 'PAGE',
            'children': [
                {'id': '1:1', 'semantic_id': 'component:icon_star/default', 'component_key': 'k_star', 'type': 'COMPONENT', 'children': []},
                {'id': '1:2', 'semantic_id': 'component:icon_heart/default', 'component_key': 'k_heart', 'type': 'COMPONENT', 'children': []},
                {
                    'id': '2:0',
                    'type': 'COMPONENT_SET',
                    'componentPropertyDefinitions': {
                        'Icon#1:0': {'type': 'INSTANCE_SWAP', 'defaultValue': '1:1', 'preferredValues': [{'type': 'COMPONENT', 'key': 'k_heart'}]}
                    },
                    'children': [{
                        'id': '2:1',
                        'semantic_id': 'component:action_chip/primary',
                        'type': 'COMPONENT',
                        'declared_metadata': {
                            'declared_property_keys': {'iconSwap': 'Icon#1:0'},
                            'declared_property_contracts': {'iconSwap': {'id': 'iconSwap', 'name': 'Icon', 'actual_key': 'Icon#1:0', 'type': 'INSTANCE_SWAP'}},
                        },
                        'children': [{
                            'id': '2:2',
                            'semantic_id': 'component:action_chip/primary/slot:icon',
                            'type': 'INSTANCE',
                            'main_component_id': '1:1',
                            'isExposedInstance': True,
                            'componentPropertyReferences': {'mainComponent': 'Icon#1:0'},
                        }],
                    }],
                },
                {
                    'id': '3:1',
                    'semantic_id': 'chip_1',
                    'type': 'INSTANCE',
                    'main_component_id': '2:1',
                    'componentProperties': {'Icon#1:0': {'type': 'INSTANCE_SWAP', 'value': '1:1'}},
                    'children': [{
                        'id': '3:2',
                        'semantic_id': 'chip_1/slot:icon',
                        'type': 'INSTANCE',
                        'main_component_id': '1:1',
                    }],
                },
            ],
        }
        checks = figma_bridge.compare_declared_component_properties(page_readback, compiled)
        exposed_checks = [c for c in checks if c['scope'] == 'exposed-instance']
        self.assertEqual(len(exposed_checks), 1)
        self.assertEqual(exposed_checks[0]['status'], 'match')

    def test_inspect_fields_graph_properties_and_css_diff_proposals(self):
        for field in ('gridRowGap', 'gridColumnGap', 'counterAxisSpacing', 'gridStyleId', 'effectStyleId', 'textStyleId', 'layoutGrids'):
            self.assertIn(field, relay_view.INSPECT_FIELDS)
        for field in ('gridRowGap', 'gridColumnGap', 'counterAxisSpacing'):
            self.assertEqual(graph_design_system.SUPPORTED_PROPERTY_TYPES[field], 'FLOAT')

        proposals = token_code_scope.build_css_diff_proposals(
            {'color.brand.primary': {'r': 0.0, 'g': 0.5, 'b': 0.4, 'a': 1}, 'space.gridRow': 24},
            code_syntax_map={'color.brand.primary': 'var(--brand-accent)'},
        )
        self.assertEqual(len(proposals), 2)
        self.assertEqual(proposals[0]['css_var'], '--brand-accent')
        self.assertEqual(proposals[0]['proposed_value'], '#008066')
        self.assertFalse(proposals[0]['applied'])
        self.assertEqual(proposals[1]['css_var'], '--space-gridrow')
        self.assertEqual(proposals[1]['proposed_value'], '24px')

        # touched_roots covers 2D grid gaps and styles
        pairing = {
            'plan': {'components': [{'id': 'card', 'properties': {'gridRowGap': 'space.gridRow', 'gridStyleId': 'grid.main'}}]},
            'consumer_ids': {'card:m1:gridRowGap': ['n1'], 'card:m1:gridStyleId': ['f1']},
            'primitive_roots': {'space.gridRow': 'root.gap', 'grid.main': 'root.grid'},
        }
        report = {'affected_components': [{'component': 'card', 'main_ids': ['m1'], 'instance_ids': [], 'fields': ['gridRowGap', 'gridStyleId']}]}
        covered = figma_follow.touched_roots(
            pairing,
            report,
            [{'type': 'PROPERTY_CHANGE', 'node_id': 'n1', 'properties': ['gridRowGap']},
             {'type': 'PROPERTY_CHANGE', 'node_id': 'f1', 'properties': ['layoutGrids']}],
        )
        self.assertEqual(covered, {'root.gap', 'root.grid'})


if __name__ == '__main__':
    unittest.main()
