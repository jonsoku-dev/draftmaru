#!/usr/bin/env python3
"""Tests for the quantitative Anti-Slop aesthetic gate in tools/design_quality.py."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import design_quality

HANGUL = re.compile('[가-힣]')
EXPECTED_ITEM_KEYS = {'code', 'severity', 'candidate', 'viewport', 'state', 'layer', 'message', 'fix'}


def _base_layout(layers, colors=None, control_boxes=None, control_styles=None, width=1280, height=800):
    return {
        'schema': design_quality.LAYOUT_SCHEMA,
        'assets': {},
        'candidates': [{
            'id': 'cand',
            'fonts': {
                'display': {'family': 'Inter', 'style': 'Bold'},
                'body': {'family': 'Inter', 'style': 'Regular'},
            },
            'colors': colors or {
                'paper': '#FFFFFF',
                'surface': '#F4F4F5',
                'ink': '#111827',
                'muted': '#4B5563',
                'brand': '#0F766E',
                'brandInk': '#FFFFFF',
                'ghostInk': '#111827',
            },
            'control_styles': control_styles or {
                'desktop': {
                    'primary': {'fill': 'brand', 'ink': 'brandInk', 'font': 'body', 'fontSize': 16, 'minHeight': 44, 'maxWidth': 260, 'paddingX': 20, 'paddingY': 12, 'radius': 8},
                    'secondary': {'fill': 'surface', 'ink': 'ghostInk', 'font': 'body', 'fontSize': 16, 'minHeight': 44, 'maxWidth': 200, 'paddingX': 16, 'paddingY': 12, 'radius': 8},
                },
            },
            'state_layouts': {
                'desktop': {
                    'entry': {
                        'width': width,
                        'height': height,
                        'bg': 'paper',
                        'layers': layers,
                        'control_boxes': control_boxes if control_boxes is not None else {},
                    }
                }
            },
        }],
    }


class AestheticGateTests(unittest.TestCase):
    def test_default_evaluate_unchanged_even_on_slop_signals(self):
        layers = [
            {'id': 'h1', 'kind': 'text', 'value': 'Title', 'x': 40, 'y': 40, 'w': 240, 'h': 30, 'size': 16, 'leading': 22, 'ink': 'ink', 'font': 'body', 'align': 'left'},
            {'id': 'p1', 'kind': 'text', 'value': 'Body text', 'x': 40, 'y': 90, 'w': 240, 'h': 26, 'size': 14, 'leading': 20, 'ink': 'ink', 'font': 'body', 'align': 'left'},
            {'id': 'g1', 'kind': 'gradient', 'role': 'illustration', 'x': 40, 'y': 140, 'w': 600, 'h': 220, 'direction': 'horizontal',
             'stops': [{'position': 0, 'color': '#6366F1', 'opacity': 1}, {'position': 1, 'color': '#8B5CF6', 'opacity': 1}]},
        ]
        for idx in range(4):
            layers.append({'id': f'c{idx}', 'kind': 'rect', 'role': 'surface', 'x': 40 + idx * 180, 'y': 400, 'w': 160, 'h': 120, 'fill': 'surface', 'radius': 16})
        doc = _base_layout(layers)
        default_report = design_quality.evaluate(doc)
        self.assertNotIn('aesthetic_quality', default_report)
        self.assertNotIn('aesthetic_summary', default_report)
        codes = {w['code'] for w in default_report['warnings']}
        self.assertFalse(codes & set(design_quality._AESTHETIC_WARNING_CODES))

    def test_triggers_all_five_aesthetic_warnings_and_structured_remediations(self):
        # 1) weak-type-hierarchy (16/14 = 1.14x & cramped leading 14/14 = 1.0)
        # 2) text-overcrowding (>55% area)
        # 3) ai-slop-pattern (violet gradient + 4 uniform cards with radius=16)
        # 4) whitespace-imbalance (<20% remaining)
        # 5) weak-cta-hierarchy (two competing primary buttons with identical fill)
        layers = [
            {'id': 't1', 'kind': 'text', 'value': 'Heading', 'x': 24, 'y': 24, 'w': 1220, 'h': 280, 'size': 16, 'leading': 22, 'ink': 'ink', 'font': 'display', 'align': 'left'},
            {'id': 't2', 'kind': 'text', 'value': 'Dense wall of text', 'x': 24, 'y': 312, 'w': 1220, 'h': 300, 'size': 14, 'leading': 14, 'ink': 'ink', 'font': 'body', 'align': 'left'},
            {'id': 'hero_grad', 'kind': 'gradient', 'role': 'illustration', 'x': 24, 'y': 620, 'w': 1220, 'h': 160, 'direction': 'horizontal',
             'stops': [{'position': 0, 'color': '#6366F1', 'opacity': 1}, {'position': 1, 'color': '#9333EA', 'opacity': 1}]},
        ]
        for idx in range(4):
            layers.append({'id': f'card_{idx}', 'kind': 'rect', 'role': 'surface', 'x': 24 + idx * 300, 'y': 200, 'w': 260, 'h': 140, 'fill': 'surface', 'radius': 16, 'shadows': [{'x': 0, 'y': 8, 'blur': 24, 'color': '#6366F1', 'opacity': 0.2}]})
        doc = _base_layout(
            layers,
            control_boxes={'cta_a': [24, 720, 220, 48], 'cta_b': [280, 720, 220, 48]},
        )
        doc['candidates'][0]['variants'] = {'cta_a': 'primary', 'cta_b': 'primary'}
        report = design_quality.evaluate(doc, aesthetic=True)
        self.assertTrue(report['aesthetic_summary']['enabled'])
        self.assertEqual(report['aesthetic_summary']['aesthetic_warnings'], 5)
        codes = {w['code'] for w in report['warnings']}
        for code in design_quality._AESTHETIC_WARNING_CODES:
            self.assertIn(code, codes)
        for item in report['warnings']:
            self.assertEqual(set(item), EXPECTED_ITEM_KEYS)
            self.assertRegex(item['message'], HANGUL)
            self.assertRegex(item['fix'], HANGUL)
            if item['code'] == 'ai-slop-pattern':
                self.assertEqual(item['severity'], 'warning')
        rem_codes = {r['code'] for r in report['aesthetic_quality']['remediations']}
        self.assertEqual(rem_codes, set(design_quality._AESTHETIC_WARNING_CODES))

    def test_weak_primary_cta_contrast_and_barren_entry_whitespace(self):
        barren = _base_layout(
            [
                {'id': 'eyebrow', 'kind': 'text', 'value': 'Tiny', 'x': 40, 'y': 40, 'w': 120, 'h': 22, 'size': 12, 'leading': 18, 'ink': 'ink', 'font': 'body', 'align': 'left'},
                {'id': 'title', 'kind': 'text', 'value': 'Sparse Hero', 'x': 40, 'y': 72, 'w': 180, 'h': 36, 'size': 24, 'leading': 32, 'ink': 'ink', 'font': 'display', 'align': 'left'},
            ],
            colors={'paper': '#FFFFFF', 'surface': '#F4F4F5', 'ink': '#111827', 'lowCta': '#E5E7EB', 'brandInk': '#111827'},
            control_styles={'desktop': {'primary': {'fill': 'lowCta', 'ink': 'brandInk', 'font': 'body', 'fontSize': 16, 'minHeight': 44, 'maxWidth': 260, 'paddingX': 16, 'paddingY': 12, 'radius': 8}}},
            control_boxes={'primary_btn': [40, 140, 180, 48]},
        )
        barren['candidates'][0]['variants'] = {'primary_btn': 'primary'}
        report = design_quality.evaluate(barren, aesthetic=True)
        codes = {w['code'] for w in report['warnings']}
        self.assertIn('whitespace-imbalance', codes)
        self.assertIn('weak-cta-hierarchy', codes)

    def test_balanced_crafted_design_passes_aesthetic_and_cli_flag(self):
        layers = [
            {'id': 'panel', 'kind': 'rect', 'role': 'surface', 'x': 64, 'y': 64, 'w': 560, 'h': 420, 'fill': 'surface', 'radius': 12},
            {'id': 'art', 'kind': 'ellipse', 'role': 'illustration', 'x': 700, 'y': 100, 'w': 320, 'h': 320, 'fill': 'brand'},
            {'id': 'eyebrow', 'kind': 'text', 'value': 'WORKSHOP STUDIO', 'x': 96, 'y': 96, 'w': 260, 'h': 22, 'size': 12, 'leading': 18, 'ink': 'muted', 'font': 'body', 'align': 'left'},
            {'id': 'headline', 'kind': 'text', 'value': 'Design Tokens', 'x': 96, 'y': 132, 'w': 480, 'h': 56, 'size': 40, 'leading': 48, 'ink': 'ink', 'font': 'display', 'align': 'left'},
            {'id': 'copy', 'kind': 'text', 'value': 'Structured layout grids and scoped tokens.', 'x': 96, 'y': 208, 'w': 460, 'h': 64, 'size': 16, 'leading': 26, 'ink': 'ink', 'font': 'body', 'align': 'left'},
        ]
        doc = _base_layout(
            layers,
            control_boxes={'go': [96, 320, 220, 48], 'more': [332, 320, 140, 48]},
        )
        # Write annotations-equivalent variant map via candidate control_boxes naming: single primary + secondary via cli flag
        metrics = design_quality.aesthetic_metrics(doc)
        self.assertGreaterEqual(metrics['avg_type_contrast_ratio'], 2.5)
        self.assertLessEqual(metrics['max_text_density'], 0.55)
        self.assertGreaterEqual(metrics['avg_whitespace_ratio'], 0.20)
        self.assertLessEqual(metrics['avg_whitespace_ratio'], 0.88)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'layout.json'
            path.write_text(json.dumps(doc))
            report = design_quality.run(path, aesthetic=True)
            self.assertTrue(report['passed'])
            self.assertFalse(set(report['summary']['warning_codes']) & {'weak-type-hierarchy', 'text-overcrowding', 'ai-slop-pattern', 'whitespace-imbalance'})


if __name__ == '__main__':
    unittest.main()
