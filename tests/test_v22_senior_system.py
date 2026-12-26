#!/usr/bin/env python3
"""Tests for Draftmaru v2.2.0 Senior Figma System Python extensions."""
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import design_actions
import design_adoption
import design_quality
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
        # Figma names the changed field of a radius, a font family and an instance swap differently from the graph.
        for field, native in (('borderRadius', 'cornerRadius'), ('borderRadius', 'topLeftRadius'),
                              ('fontFamily', 'fontName'), ('instanceSwap', 'componentProperties')):
            covered = figma_follow.touched_roots(
                {'plan': {'components': [{'id': 'card', 'properties': {field: 'token'}}]},
                 'consumer_ids': {f'card:m1:{field}': ['n1']}, 'primitive_roots': {'token': 'root'}},
                {'affected_components': [{'component': 'card', 'main_ids': ['m1'], 'instance_ids': [], 'fields': [field]}]},
                [{'type': 'PROPERTY_CHANGE', 'node_id': 'n1', 'properties': [native]}])
            self.assertEqual(covered, {'root'}, (field, native))

    def test_multimode_effects_explicit_mode_compile_validate_and_compare_import(self):
        source = {
            'version': 1,
            'token_modes': ['light', 'dark'],
            'tokens': {
                'color': {
                    'surface': {
                        'light': {'$type': 'color', '$value': '#ffffff'},
                        'dark': {'$type': 'color', '$value': '#0f172a'},
                    },
                    'bg': {
                        '$type': 'color',
                        '$value': '#ffffff',
                        '$valuesByMode': {'light': '{color.surface.light}', 'dark': '{color.surface.dark}'},
                    },
                    'ink': {
                        '$type': 'color',
                        '$value': '#111827',
                        '$valuesByMode': {'light': '#111827', 'dark': '#f8fafc'},
                    },
                },
                'type': {
                    'body': {'$type': 'fontFamily', '$value': 'Inter'},
                    'md': {'$type': 'dimension', '$value': '16px'},
                },
                'space': {
                    'pad': {'$type': 'dimension', '$value': '16px', '$valuesByMode': {'light': '16px', 'dark': '24px'}},
                },
            },
            'components': {
                'card': {
                    'effects': [{'type': 'DROP_SHADOW', 'radius': 8, 'offset': {'x': 0, 'y': 2}, 'color': {'r': 0, 'g': 0, 'b': 0, 'a': 0.15}}],
                    'variants': {'default': {'background': 'color.bg', 'color': 'color.ink', 'padding': 'space.pad', 'font-size': 'type.md', 'font-family': 'type.body'}},
                },
            },
            'screens': [{
                'id': 'home',
                'title': 'Home',
                'trace': ['REQ-1'],
                'explicit_mode': 'dark',
                'effects': [{'type': 'LAYER_BLUR', 'radius': 4}],
                'elements': [{'id': 'card_1', 'kind': 'component', 'component': 'card', 'variant': 'default', 'text': 'Hello'}],
            }],
        }
        compiled = design_system.compile_design(source)
        self.assertEqual(compiled['token_modes'], ['light', 'dark'])
        self.assertEqual(compiled['tokens']['color.bg']['values_by_mode'], {'light': {'alias': 'color.surface.light'}, 'dark': {'alias': 'color.surface.dark'}})
        self.assertEqual(compiled['tokens']['color.ink']['values_by_mode'], {'light': '#111827', 'dark': '#f8fafc'})
        self.assertEqual(compiled['tokens']['space.pad']['values_by_mode'], {'light': '16px', 'dark': '24px'})
        self.assertEqual(compiled['screens'][0]['explicit_mode'], 'dark')

        values = figma_bridge.validate(compiled)
        self.assertIn('color.bg', values)

        # Verify compile_plugin converts values_by_mode literals into native RGBA / floats in reviewed-payload.json
        with tempfile.TemporaryDirectory() as td:
            src_path = Path(td) / 'design.json'
            raw_bytes = json.dumps(compiled).encode('utf-8')
            src_path.write_bytes(raw_bytes)
            out_dir = Path(td) / 'plugin'
            figma_bridge.compile_plugin(
                src_path, hashlib.sha256(raw_bytes).hexdigest(), out_dir, '12345',
                technical_existing=True,
                local_sync={'url': 'http://localhost:43123/sync', 'preview_url': 'http://localhost:43123/', 'file_key': 'file123', 'page_id': '1:1', 'token': 'tok'},
            )
            payload_doc = json.loads((out_dir / 'reviewed-payload.json').read_text(encoding='utf-8'))
            dark_ink = payload_doc['tokens']['color.ink']['values_by_mode']['dark']
            self.assertAlmostEqual(dark_ink['r'], 0xf8 / 255, places=4)
            self.assertEqual(payload_doc['tokens']['space.pad']['values_by_mode']['dark'], 24.0)

        # Multi-mode compare_import checks each mode independently
        col_id = 'col:1'
        collections = {col_id: {'id': col_id, 'defaultModeId': 'm:light', 'modes': [{'modeId': 'm:light', 'name': 'light'}, {'modeId': 'm:dark', 'name': 'dark'}]}}
        def _rgba(hex_s):
            return figma_bridge.variable_value({'type': 'color', 'value': hex_s})[1]
        variables = {
            'v:s_l': {'id': 'v:s_l', 'name': 'color/surface/light', 'semantic_id': 'color.surface.light', 'variableCollectionId': col_id, 'resolvedType': 'COLOR', 'valuesByMode': {'m:light': _rgba('#ffffff'), 'm:dark': _rgba('#ffffff')}},
            'v:s_d': {'id': 'v:s_d', 'name': 'color/surface/dark', 'semantic_id': 'color.surface.dark', 'variableCollectionId': col_id, 'resolvedType': 'COLOR', 'valuesByMode': {'m:light': _rgba('#0f172a'), 'm:dark': _rgba('#0f172a')}},
            'v:bg': {'id': 'v:bg', 'name': 'color/bg', 'semantic_id': 'color.bg', 'variableCollectionId': col_id, 'resolvedType': 'COLOR', 'valuesByMode': {'m:light': {'type': 'VARIABLE_ALIAS', 'id': 'v:s_l'}, 'm:dark': {'type': 'VARIABLE_ALIAS', 'id': 'v:s_d'}}},
            'v:ink': {'id': 'v:ink', 'name': 'color/ink', 'semantic_id': 'color.ink', 'variableCollectionId': col_id, 'resolvedType': 'COLOR', 'valuesByMode': {'m:light': _rgba('#111827'), 'm:dark': _rgba('#f8fafc')}},
            'v:body': {'id': 'v:body', 'name': 'type/body', 'semantic_id': 'type.body', 'variableCollectionId': col_id, 'resolvedType': 'STRING', 'valuesByMode': {'m:light': 'Inter', 'm:dark': 'Inter'}},
            'v:md': {'id': 'v:md', 'name': 'type/md', 'semantic_id': 'type.md', 'variableCollectionId': col_id, 'resolvedType': 'FLOAT', 'valuesByMode': {'m:light': 16.0, 'm:dark': 16.0}},
            'v:pad': {'id': 'v:pad', 'name': 'space/pad', 'semantic_id': 'space.pad', 'variableCollectionId': col_id, 'resolvedType': 'FLOAT', 'valuesByMode': {'m:light': 16.0, 'm:dark': 24.0}},
        }
        digest = 'a' * 64
        page = {'id': '0:1', 'name': 'Page', 'source_sha256': digest, 'collection_id': col_id, 'annotations': [], 'children': []}
        res_ok = figma_bridge.compare_import(page, compiled, digest, variables, collections)
        tok_bg = next(t for t in res_ok['token_checks'] if t['token'] == 'color.bg')
        tok_pad = next(t for t in res_ok['token_checks'] if t['token'] == 'space.pad')
        self.assertEqual(tok_bg['status'], 'match')
        self.assertEqual(tok_pad['status'], 'match')

        # Drift dark mode pad triggers 'changed' on m:dark while m:light remains 'match'
        variables['v:pad']['valuesByMode']['m:dark'] = 16.0
        res_drift = figma_bridge.compare_import(page, compiled, digest, variables, collections)
        tok_pad_drift = next(t for t in res_drift['token_checks'] if t['token'] == 'space.pad')
        self.assertEqual(tok_pad_drift['status'], 'changed')
        self.assertEqual(tok_pad_drift['modes']['m:light']['status'], 'match')
        self.assertEqual(tok_pad_drift['modes']['m:dark']['status'], 'changed')

        # Validation rejects unknown mode, negative effect radius, and unknown explicit_mode
        bad_mode = json.loads(json.dumps(source))
        bad_mode['tokens']['color']['ink']['$valuesByMode'] = {'sepia': '#111827'}
        with self.assertRaises(ValueError):
            design_system.compile_design(bad_mode)
        bad_eff = json.loads(json.dumps(source))
        bad_eff['components']['card']['effects'][0]['radius'] = -1
        with self.assertRaises(ValueError):
            design_system.compile_design(bad_eff)
        bad_exp = json.loads(json.dumps(source))
        bad_exp['screens'][0]['explicit_mode'] = 'sepia'
        with self.assertRaises(ValueError):
            design_system.compile_design(bad_exp)

    def test_design_quality_aesthetic_quality_flag_and_design_actions_cli(self):
        layout = {
            'schema': 'draftmaru-authored-native-layout-v1',
            'aesthetic_quality': True,
            'candidates': [{
                'id': 'c1',
                'colors': {'bg': '#ffffff', 'ink': '#111827', 'accent': '#0f766e'},
                'state_layouts': {
                    'desktop': {
                        'default': {
                            'width': 1280, 'height': 800,
                            'layers': [
                                {'id': 'bg', 'kind': 'rect', 'role': 'background', 'x': 0, 'y': 0, 'w': 1280, 'h': 800, 'fill': 'bg'},
                                {'id': 'title', 'kind': 'text', 'x': 64, 'y': 80, 'w': 400, 'h': 48, 'size': 32, 'ink': 'ink', 'value': 'Welcome'},
                                {'id': 'body', 'kind': 'text', 'x': 64, 'y': 144, 'w': 420, 'h': 32, 'size': 16, 'ink': 'ink', 'value': 'Subcopy here'},
                            ],
                        },
                    },
                },
            }],
        }
        report = design_quality.evaluate(layout)
        self.assertIn('aesthetic_summary', report)
        self.assertTrue(report['aesthetic_summary']['enabled'])

        with tempfile.TemporaryDirectory() as td:
            mpath = Path(td) / 'manifest.json'
            mpath.write_text('{}', encoding='utf-8')
            fake_report = {'passed': True, 'errors': [], 'warnings': [], 'summary': {'warning_codes': {}}}
            with mock.patch.object(design_actions.directions, 'assert_workflow_sync'), \
                 mock.patch.object(design_quality, 'manifest_layout', return_value=mpath), \
                 mock.patch.object(design_quality, 'run', return_value=fake_report) as run_mock, \
                 mock.patch('sys.stdout', new_callable=io.StringIO):
                code = design_actions.main(['quality', '--manifest', str(mpath), '--expert', '--aesthetic'])
            self.assertEqual(code, 0)
            run_mock.assert_called_once_with(mpath, strict=False, expert=True, aesthetic=True)

    def test_senior_layout_props_bridge_css_svg_web_probe_and_cartesian_axis_collision(self):
        source = {
            'version': 1,
            'token_modes': ['light', 'dark'],
            'tokens': {
                'color': {'bg': {'$type': 'color', '$value': '#ffffff', '$valuesByMode': {'light': '#ffffff', 'dark': '#0f172a'}},
                          'ink': {'$type': 'color', '$value': '#111827', '$valuesByMode': {'light': '#111827', 'dark': '#f8fafc'}}},
                'space': {'rgap': {'$type': 'dimension', '$value': '12px'},
                          'cgap': {'$type': 'dimension', '$value': '16px'},
                          'wrap': {'$type': 'dimension', '$value': '10px'},
                          'minw': {'$type': 'dimension', '$value': '120px'},
                          'maxw': {'$type': 'dimension', '$value': '480px'},
                          'minh': {'$type': 'dimension', '$value': '44px'},
                          'maxh': {'$type': 'dimension', '$value': '320px'}},
                'type': {'body': {'$type': 'fontFamily', '$value': 'Inter'},
                         'md': {'$type': 'dimension', '$value': '16px'}},
            },
            'components': {
                'tile': {
                    'layout': 'GRID',
                    'grid_columns': 2,
                    'wrap': True,
                    'min_width': 120,
                    'max_width': 480,
                    'effects': [{'type': 'DROP_SHADOW', 'radius': 8, 'offset': {'x': 0, 'y': 2}, 'color': {'r': 0, 'g': 0, 'b': 0, 'a': 0.2}}],
                    'variants': {
                        'default': {
                            'background': 'color.bg', 'color': 'color.ink',
                            'row-gap': 'space.rgap', 'column-gap': 'space.cgap', 'counter-gap': 'space.wrap',
                            'min-width': 'space.minw', 'max-width': 'space.maxw',
                            'min-height': 'space.minh', 'max-height': 'space.maxh',
                            'font-size': 'type.md', 'font-family': 'type.body',
                        },
                    },
                },
            },
            'screens': [{
                'id': 'home',
                'title': 'Home',
                'trace': ['REQ-1'],
                'explicit_mode': 'dark',
                'elements': [{'id': 'tile_1', 'kind': 'component', 'component': 'tile', 'variant': 'default', 'text': 'Tile'}],
            }],
        }
        compiled = design_system.compile_design(source)
        css_comp = design_system.components_css(compiled)
        self.assertIn('display: grid', css_comp)
        self.assertIn('grid-template-columns: repeat(2, minmax(0, 1fr))', css_comp)
        self.assertIn('flex-wrap: wrap', css_comp)
        self.assertIn('box-shadow:', css_comp)
        html_out, tokens_css = design_system.render(compiled, True)
        self.assertIn('[data-mode="dark"]', tokens_css)
        self.assertIn('data-mode="dark"', html_out)
        svg_dark = design_system.render_svg(compiled, compiled['screens'][0], True)
        self.assertIn('#0f172a', svg_dark)

        # Standalone validate() catches bad effects and unknown explicit_mode
        bad_standalone = json.loads(json.dumps(compiled))
        bad_standalone['screens'][0]['explicit_mode'] = 'sepia'
        with self.assertRaises(ValueError):
            figma_bridge.validate(bad_standalone)

        # cartesian_axes axis-name collision rejected by validate_component_properties
        colliding = json.loads(json.dumps(compiled))
        colliding['components']['tile']['cartesian_axes'] = {'axes': {'tone': ['default']}, 'map': {'default': {'tone': 'default'}}}
        colliding['components']['tile']['properties'] = {'tone': {'type': 'TEXT', 'target': 'label', 'default_value': 'x'}}
        with self.assertRaisesRegex(ValueError, 'collide with variant axes'):
            figma_bridge.validate_component_properties(colliding['components'], colliding['screens'])

        # expected_handoff + production_contract handle all 7 senior layout properties
        handoff = figma_bridge.expected_handoff(compiled)
        fields = {b['property'] for b in handoff['screens'][0]['controls'][0]['token_bindings']}
        self.assertTrue({'gridRowGap', 'gridColumnGap', 'counterAxisSpacing', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight'} <= fields)

        # graph_design_system CSS mapping + web_probe support row-gap/column-gap & maxWidth/maxHeight
        self.assertIn('maxWidth', graph_design_system._FLOAT_PROPERTIES)
        self.assertIn('maxHeight', graph_design_system._FLOAT_PROPERTIES)
        self.assertEqual(graph_design_system._CSS_PROPERTY_NAMES['gridRowGap'], 'row-gap')
        self.assertEqual(graph_design_system._CSS_PROPERTY_NAMES['gridColumnGap'], 'column-gap')
        self.assertEqual(graph_design_system._CSS_PROPERTY_NAMES['counterAxisSpacing'], 'row-gap')
        probe_src = graph_sync.web_probe({'design_system': {'components': {'c1': {'web': {'selector': '#c1'}, 'properties': {'counterAxisSpacing': 'g1'}}}}})
        self.assertIn("style.rowGap ?? style[field]", probe_src)


if __name__ == '__main__':
    unittest.main()
