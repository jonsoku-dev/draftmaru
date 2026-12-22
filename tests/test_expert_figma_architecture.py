"""Tests for senior Figma File Architecture upgrades across Python compilers and quality gates."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import design_directions
import design_foundations
import design_quality
import design_system
import figma_draft
import web_design


class ExpertDirectionAndSolverTests(unittest.TestCase):
    def test_default_and_normalize_layout_grids(self):
        desktop = design_directions.default_layout_grids(1440)
        tablet = design_directions.default_layout_grids(768)
        mobile = design_directions.default_layout_grids(390)
        self.assertEqual(desktop[0]['count'], 12)
        self.assertEqual(tablet[0]['count'], 8)
        self.assertEqual(mobile[0]['count'], 4)
        self.assertEqual(desktop[1], {'pattern': 'GRID', 'sectionSize': 8, 'visible': False})

        normalized = design_directions.normalize_layout_grids([{'pattern': 'columns', 'count': 6, 'gutter': 20, 'margin': 24}])
        self.assertEqual(normalized, [{'pattern': 'COLUMNS', 'visible': True, 'alignment': 'STRETCH', 'count': 6, 'gutterSize': 20, 'offset': 24}])

        with self.assertRaises(ValueError):
            design_directions.normalize_layout_grids([{'pattern': 'COLUMNS', 'count': 0}])
        with self.assertRaises(ValueError):
            design_directions.normalize_layout_grids([{'pattern': 'BAD'}])

    def test_solve_container_geometry_grid_wrap_and_nested_normalizes_cleanly(self):
        fixture = {
            'layers': [
                {'id': 'heading', 'kind': 'text', 'x': 0, 'y': 0, 'w': 200, 'h': 32},
                {'id': 'card1', 'kind': 'rect', 'x': 0, 'y': 0, 'w': 120, 'h': 80, 'fill': 'surface'},
                {'id': 'card2', 'kind': 'rect', 'x': 0, 'y': 0, 'w': 120, 'h': 80, 'fill': 'surface'},
                {'id': 'card3', 'kind': 'rect', 'x': 0, 'y': 0, 'w': 120, 'h': 80, 'fill': 'surface'},
                {'id': 'card4', 'kind': 'rect', 'x': 0, 'y': 0, 'w': 120, 'h': 80, 'fill': 'surface'},
                {'id': 'tag1', 'kind': 'rect', 'x': 0, 'y': 0, 'w': 100, 'h': 32, 'fill': 'surface'},
                {'id': 'tag2', 'kind': 'rect', 'x': 0, 'y': 0, 'w': 100, 'h': 32, 'fill': 'surface'},
                {'id': 'tag3', 'kind': 'rect', 'x': 0, 'y': 0, 'w': 100, 'h': 32, 'fill': 'surface'},
            ],
            'containers': [
                {
                    'key': 'page_stack',
                    'kind': 'auto-layout',
                    'parent': None,
                    'origin': [64, 80],
                    'children': ['heading', 'cards_grid', 'tags_wrap'],
                    'layout': {'direction': 'VERTICAL', 'gap': 24, 'padding': [0, 0, 0, 0], 'width': 'hug', 'height': 'hug', 'min_width': 200, 'max_width': 640},
                },
                {
                    'key': 'cards_grid',
                    'kind': 'auto-layout',
                    'parent': 'page_stack',
                    'origin': [0, 0],
                    'children': ['card1', 'card2', 'card3', 'card4'],
                    'layout': {'direction': 'GRID', 'columns': 2, 'gap': 16, 'column_gap': 16, 'row_gap': 24, 'padding': [8, 8, 8, 8], 'width': 'fixed', 'height': 'hug'},
                },
                {
                    'key': 'tags_wrap',
                    'kind': 'auto-layout',
                    'parent': 'page_stack',
                    'origin': [0, 0],
                    'children': ['tag1', 'tag2', 'tag3'],
                    'layout': {'direction': 'HORIZONTAL', 'wrap': True, 'gap': 8, 'counter_gap': 12, 'padding': [0, 0, 0, 0], 'width': 'fixed', 'height': 'hug', 'max_width': 220},
                },
            ],
        }
        solved = design_directions.solve_container_geometry(fixture)
        by_id = {row['id']: row for row in solved['layers']}
        self.assertEqual((by_id['heading']['x'], by_id['heading']['y']), (64, 80))
        # cards_grid starts at y = 80 + 32 + 24 = 136, plus padding [8,8,8,8] => card1 at (72, 144)
        self.assertEqual((by_id['card1']['x'], by_id['card1']['y']), (72, 144))
        self.assertEqual((by_id['card2']['x'], by_id['card2']['y']), (208, 144))
        self.assertEqual((by_id['card3']['x'], by_id['card3']['y']), (72, 248))
        # tags_wrap wraps tag3 onto row 2 (max_width 220 fits 100 + 8 + 100 = 208 <= 220, 3rd wraps)
        self.assertEqual(by_id['tag1']['y'], by_id['tag2']['y'])
        self.assertEqual(by_id['tag3']['x'], 64)
        self.assertGreater(by_id['tag3']['y'], by_id['tag1']['y'])

        normalized = design_directions.normalize_layer_containers(solved)
        self.assertEqual([c['key'] for c in normalized['containers']], ['page_stack', 'cards_grid', 'tags_wrap'])

        bad_grid = copy.deepcopy(fixture)
        bad_grid['containers'][1]['layout']['columns'] = 0
        with self.assertRaises(ValueError):
            design_directions.normalize_layer_containers(bad_grid)

        bad_wrap = copy.deepcopy(fixture)
        bad_wrap['containers'][0]['layout']['wrap'] = True
        with self.assertRaises(ValueError):
            design_directions.normalize_layer_containers(bad_wrap)

    def test_figma_draft_validation_and_grid_readback(self):
        authored = {
            'assets': {},
            'candidates': [{
                'id': 'c1',
                'fonts': {'body': {'family': 'Inter', 'style': 'Regular'}},
                'colors': {'paper': '#FFFFFF', 'surface': '#F4F4F5'},
                'control_styles': {},
                'state_layouts': {
                    'desktop': {
                        'entry': {
                            'width': 1280,
                            'height': 800,
                            'layout_grids': [{'pattern': 'COLUMNS', 'count': 12, 'gutterSize': 24, 'offset': 64}],
                            'layers': [
                                {'id': 'a', 'kind': 'rect', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'fill': 'surface'},
                                {'id': 'b', 'kind': 'rect', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'fill': 'surface'},
                            ],
                            'containers': [{
                                'key': 'gridbox',
                                'kind': 'auto-layout',
                                'parent': None,
                                'origin': [64, 64],
                                'children': ['a', 'b'],
                                'layout': {'direction': 'GRID', 'columns': 2, 'gap': 16, 'column_gap': 16, 'row_gap': 24, 'padding': [0, 0, 0, 0], 'width': 'hug', 'height': 'hug'},
                            }],
                        }
                    }
                },
            }],
        }
        self.assertEqual(figma_draft.layout_errors(authored), [])
        bad_grids = copy.deepcopy(authored)
        bad_grids['candidates'][0]['state_layouts']['desktop']['entry']['layout_grids'] = 'invalid'
        self.assertTrue(any('layout_grids' in p for p in figma_draft.layout_errors(bad_grids)))

        # Readback validation for GRID + WRAP
        candidate = {
            'id': 'c1',
            'prototype': {'bindings': []},
            'colors': {'surface': '#F4F4F5'},
            'fonts': {'body': {'family': 'Inter', 'style': 'Regular'}},
            'control_styles': {'desktop': {}},
            'state_layouts': {
                'desktop': {
                    'entry': {
                        'width': 600,
                        'height': 400,
                        'layers': [{'id': 'a', 'kind': 'rect', 'x': 0, 'y': 0, 'w': 80, 'h': 40, 'fill': 'surface'}],
                        'control_boxes': {},
                        'containers': [
                            {'key': 'gridbox', 'kind': 'auto-layout', 'parent': None, 'children': ['a'],
                             'layout': {'direction': 'GRID', 'columns': 2, 'gap': 16, 'column_gap': 16, 'row_gap': 24, 'padding': [8, 8, 8, 8], 'width': 'hug', 'height': 'hug'}},
                        ],
                    }
                }
            },
        }
        frame = {'id': 'f1', 'type': 'FRAME', 'parentId': 'page', 'x': 0, 'y': 0, 'width': 600, 'height': 400, 'visible': True}
        keyed = {
            'c1.desktop.entry.gridbox': {
                'id': 'g1', 'type': 'FRAME', 'parentId': 'f1', 'x': 0, 'y': 0, 'width': 100, 'height': 60, 'visible': True,
                'layoutMode': 'GRID', 'gridColumnGap': 16, 'gridRowGap': 24,
                'paddingTop': 8, 'paddingRight': 8, 'paddingBottom': 8, 'paddingLeft': 8,
            },
            'c1.desktop.entry.a': {
                'id': 'a1', 'type': 'RECTANGLE', 'parentId': 'g1', 'x': 8, 'y': 8, 'width': 80, 'height': 40, 'visible': True,
                'layoutPositioning': 'AUTO',
            },
        }
        findings = figma_draft.native_screen_findings(candidate, 'desktop', 'entry', frame, keyed, page_id='page')
        self.assertEqual([f for f in findings if f['code'] == 'container-layout-drift'], [])


class ExpertDesignSystemAndQualityTests(unittest.TestCase):
    def test_cartesian_variants_grid_layout_and_screen_grids(self):
        source = {
            'version': 1,
            'tokens': {
                'color': {
                    'surface': {'$type': 'color', '$value': '#FFFFFF'},
                    'brand': {'$type': 'color', '$value': '#2563EB'},
                    'ink': {'$type': 'color', '$value': '#111111'},
                    'border': {'$type': 'color', '$value': '#CBD5E1'},
                },
                'space': {
                    'xs': {'$type': 'dimension', '$value': '8px'},
                    'md': {'$type': 'dimension', '$value': '16px'},
                    'minw': {'$type': 'dimension', '$value': '120px'},
                },
                'font': {'sans': {'$type': 'fontFamily', '$value': 'Inter'}},
            },
            'components': {
                'card': {
                    'layout': 'GRID',
                    'grid_columns': 2,
                    'min_width': 160,
                    'max_width': 480,
                    'cartesian_variants': {
                        'axes': {'size': ['sm', 'md'], 'tone': ['neutral', 'brand']},
                        'base': {'font-family': 'font.sans', 'font-size': 'space.md', 'color': 'color.ink'},
                        'axis_styles': {
                            'size': {'sm': {'padding': 'space.xs'}, 'md': {'padding': 'space.md'}},
                            'tone': {'neutral': {'background': 'color.surface'}, 'brand': {'background': 'color.brand'}},
                        },
                        'overrides': {'sm_neutral': {'border-color': 'color.border', 'min-width': 'space.minw', 'row-gap': 'space.xs', 'column-gap': 'space.md'}},
                    },
                },
            },
            'screens': [{
                'id': 'home',
                'title': 'Home',
                'trace': ['R1'],
                'layout_grids': [{'pattern': 'COLUMNS', 'count': 12, 'gutterSize': 24, 'offset': 64}],
                'elements': [{'kind': 'component', 'text': 'Card', 'component': 'card', 'variant': 'sm_neutral'}],
            }],
        }
        compiled = design_system.compile_design(source)
        card = compiled['components']['card']
        self.assertEqual(sorted(card['variants']), ['md_brand', 'md_neutral', 'sm_brand', 'sm_neutral'])
        self.assertEqual(card['cartesian_axes']['axes'], {'size': ['sm', 'md'], 'tone': ['neutral', 'brand']})
        self.assertEqual(card['cartesian_axes']['map']['sm_neutral'], {'size': 'sm', 'tone': 'neutral'})
        self.assertEqual(compiled['screens'][0]['layout_grids'][0]['count'], 12)

    def test_design_quality_expert_metrics_and_five_warnings(self):
        # Deliberately weak structure triggering all 5 expert warnings when expert=True
        weak_layers = [
            {'id': 'title', 'kind': 'text', 'value': 'Dashboard Title', 'x': 13, 'y': 15, 'w': 320, 'h': 36, 'size': 24, 'leading': 32, 'ink': 'ink', 'font': 'body', 'align': 'left'},
            {'id': 'hero_shape', 'kind': 'rect', 'role': 'illustration', 'x': 24, 'y': 64, 'w': 400, 'h': 180, 'fill': 'accent'},
        ]
        # 3 uncomponentized repeated cards + off-grid magic spacings (>8 unique deltas)
        y_cursor = 263
        for idx, step in enumerate((11, 13, 17, 19, 21, 23, 25, 29, 31, 37), start=1):
            weak_layers.append({'id': f'card{idx}', 'kind': 'rect', 'role': 'surface', 'x': 13, 'y': y_cursor, 'w': 120, 'h': 40, 'fill': 'surface'})
            y_cursor += 40 + step

        layout = {
            'schema': design_quality.LAYOUT_SCHEMA,
            'assets': {},
            'candidates': [{
                'id': 'c1',
                'fonts': {'body': {'family': 'Inter', 'style': 'Regular'}},
                'colors': {'paper': '#FFFFFF', 'surface': '#E2E8F0', 'ink': '#111111', 'accent': '#1D4ED8'},
                'control_styles': {},
                'state_layouts': {
                    'desktop': {
                        'entry': {
                            'width': 1280,
                            'height': 1400,
                            'bg': 'paper',
                            'layout_grids': [],  # an absent key gets the plugin's default grid; only [] turns it off
                            'layers': weak_layers,
                            'control_boxes': {},
                        }
                    }
                },
            }],
        }
        default_report = design_quality.evaluate(layout)
        self.assertNotIn('expert_architecture', default_report)
        self.assertNotIn('expert_summary', default_report)
        self.assertEqual(design_quality.expert_metrics(layout)['screen_count'], 1)
        self.assertFalse(any(w['code'] in {
            'missing-layout-grid', 'low-autolayout-coverage', 'repeated-uncomponentized-pattern',
            'off-8px-grid', 'magic-number-proliferation',
        } for w in default_report['warnings']))

        expert_report = design_quality.evaluate(layout, expert=True)
        self.assertTrue(expert_report['expert_summary']['enabled'])
        codes = {w['code'] for w in expert_report['warnings']}
        for expected_code in (
            'missing-layout-grid', 'low-autolayout-coverage', 'repeated-uncomponentized-pattern',
            'off-8px-grid', 'magic-number-proliferation',
        ):
            self.assertIn(expected_code, codes)

        # CLI --expert path check
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'layout.json'
            path.write_text(json.dumps(layout))
            cli_report = design_quality.run(path, expert=True)
            self.assertEqual(cli_report['expert_summary']['expert_warnings'], 5)

    def test_text_reflow_overlap_simulation_only_under_expert(self):
        layers = [
            {'id': 'heading', 'kind': 'text', 'value': 'Northline Route Overview Title', 'x': 24, 'y': 100, 'w': 320, 'h': 40, 'size': 32, 'leading': 38, 'ink': 'ink', 'font': 'body', 'align': 'left'},
            {'id': 'subtitle', 'kind': 'text', 'value': 'Live route tracking summary', 'x': 24, 'y': 147, 'w': 320, 'h': 48, 'size': 16, 'leading': 24, 'ink': 'ink', 'font': 'body', 'align': 'left'},
        ]
        layout = {
            'schema': design_quality.LAYOUT_SCHEMA,
            'assets': {},
            'candidates': [{
                'id': 'c1',
                'fonts': {'body': {'family': 'Inter', 'style': 'Regular'}},
                'colors': {'paper': '#FFFFFF', 'ink': '#111111', 'accent': '#1D4ED8'},
                'control_styles': {},
                'state_layouts': {'desktop': {'entry': {
                    'width': 390, 'height': 400, 'bg': 'paper', 'layers': layers, 'control_boxes': {},
                }}},
            }],
        }
        # Default evaluate() must remain unchanged (no reflow warning)
        default_report = design_quality.evaluate(layout)
        self.assertFalse(any(w['code'] == 'text-reflow-overlap-risk' for w in default_report['warnings']))

        # Expert mode flags heading -> subtitle 31px simulated overlap
        expert_report = design_quality.evaluate(layout, expert=True)
        reflow_warnings = [w for w in expert_report['warnings'] if w['code'] == 'text-reflow-overlap-risk']
        self.assertEqual(len(reflow_warnings), 1, expert_report['warnings'])
        self.assertIn('heading', reflow_warnings[0]['message'])
        self.assertIn('subtitle', reflow_warnings[0]['message'])
        self.assertIn('31', reflow_warnings[0]['message'])
        risks = expert_report['metrics']['c1/desktop/entry']['expert_architecture']['reflow_overlap_risks']
        self.assertEqual(risks[0]['source'], 'heading')
        self.assertEqual(risks[0]['target'], 'subtitle')
        self.assertEqual(risks[0]['simulated_overlap_px'], 31.0)

        # Wrapping both in a VERTICAL hug Auto Layout container shifts subtitle cleanly -> no warning
        hug_layout = json.loads(json.dumps(layout))
        hug_layout['candidates'][0]['state_layouts']['desktop']['entry']['containers'] = [{
            'key': 'stack', 'kind': 'auto-layout', 'children': ['heading', 'subtitle'],
            'layout': {'direction': 'VERTICAL', 'padding': [0, 0, 0, 0], 'gap': 7, 'width': 'fixed', 'height': 'hug'},
        }]
        hug_report = design_quality.evaluate(hug_layout, expert=True)
        self.assertFalse(any(w['code'] == 'text-reflow-overlap-risk' for w in hug_report['warnings']), hug_report['warnings'])

        # Fixed-y lower control outside the VERTICAL hug container still gets flagged on shifted overflow
        hug_layout['candidates'][0]['state_layouts']['desktop']['entry']['control_boxes'] = {
            'cta': [24, 200, 160, 44],
        }
        shifted_report = design_quality.evaluate(hug_layout, expert=True)
        shifted_risks = shifted_report['metrics']['c1/desktop/entry']['expert_architecture']['reflow_overlap_risks']
        self.assertTrue(any(r['target'] == 'cta' and r['simulated_overlap_px'] == 33.0 for r in shifted_risks), shifted_risks)

    def test_foundation_audit_reports_expert_metrics_and_supports_grid(self):
        from test_draft_foundation_audit import modeled_fixture
        sys.path.insert(0, str(ROOT / 'tools'))
        from draft_foundation_audit import audit_draft_foundations

        native, candidate = modeled_fixture()
        # Upgrade native variables/screen/grid container to carry scopes, codeSyntax, layoutGrids, and GRID mode
        for var in native['variables']:
            var['scopes'] = ['ALL_FILLS'] if var['resolvedType'] == 'COLOR' else ['GAP']
            var['codeSyntax'] = {'WEB': f"var(--{var['name'].replace('/', '-')})"}
        native['variables'].extend([
            {'id': 'prim16', 'name': 'review/primitive/16', 'resolvedType': 'FLOAT', 'variableCollectionId': 'collection', 'valuesByMode': {'mode': 16}, 'scopes': ['GAP']},
            {'id': 'gap16', 'name': 'a/space/gap', 'resolvedType': 'FLOAT', 'variableCollectionId': 'collection', 'valuesByMode': {'mode': {'type': 'VARIABLE_ALIAS', 'id': 'prim16'}}, 'scopes': ['GAP'], 'codeSyntax': {'WEB': 'var(--gap)'}},
        ])
        scene = next(n for n in native['nodes'] if n['id'] == 'scene')
        scene['layoutGrids'] = [{'pattern': 'COLUMNS', 'count': 12, 'gutterSize': 24, 'offset': 64}]
        native['nodes'].append({
            'id': 'grid_box', 'type': 'FRAME', 'parentId': 'scene',
            'absoluteBoundingBox': {'x': 10, 'y': 60, 'width': 200, 'height': 120},
            'visible': True, 'fills': [], 'strokes': [],
            'layoutMode': 'GRID', 'gridRowGap': 16, 'gridColumnGap': 16,
            'boundVariables': {
                'gridRowGap': {'type': 'VARIABLE_ALIAS', 'id': 'gap16'},
                'gridColumnGap': {'type': 'VARIABLE_ALIAS', 'id': 'gap16'},
            },
        })
        report = audit_draft_foundations(native, candidate)
        self.assertTrue(report['passed'], report['errors'])
        self.assertEqual(report['expert_architecture']['screens_with_layout_grids'], 1)
        self.assertEqual(report['expert_architecture']['grid_autolayout_containers'], 1)
        self.assertEqual(report['expert_architecture']['scoped_variable_ratio'], 1.0)
        self.assertGreater(report['expert_architecture']['code_syntax_variables'], 0)

    def test_web_design_accepts_and_forwards_expert_fields(self):
        from test_web_design import graph as base_web_graph
        g = base_web_graph()
        g['web_tokens'] = {'--brand-bg': {'type': 'color', 'value': '#2563EB'}, '--card-gap': {'type': 'dimension', 'value': 16}}
        g['auto_layout_grids'] = True
        g['component_library_section'] = True
        screen = g['nodes'][0]
        screen['layout']['layoutGrids'] = [{'pattern': 'COLUMNS', 'count': 4, 'gutterSize': 16, 'offset': 16}]
        screen['elements'].append({
            'id': 'cards', 'kind': 'frame', 'path': [], 'box': {'x': 16, 'y': 100, 'width': 358, 'height': 120},
            'layoutHints': {'mode': 'GRID', 'direction': 'GRID', 'gridColumns': 2, 'columnGap': 16, 'rowGap': 16, 'padding': [8, 8, 8, 8], 'maxWidth': 640},
        })
        screens = web_design.validate_graph(g)
        self.assertEqual(len(screens), 1)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            gpath = tmp_path / 'graph.json'
            out_path = tmp_path / 'plan.json'
            gpath.write_text(json.dumps(g))
            web_design.build_plan(gpath, 'filekey001', '1:2', out_path)
            plan = json.loads(out_path.read_text())
            self.assertEqual(plan['web_design']['web_tokens'], g['web_tokens'])
            self.assertTrue(plan['web_design']['auto_layout_grids'])
            self.assertTrue(plan['web_design']['component_library_section'])


if __name__ == '__main__':
    unittest.main()
