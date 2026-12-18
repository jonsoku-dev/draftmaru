"""Tests for tri-layer Design-vs-Device diff engine and cryptographic release sign-off."""
from __future__ import annotations

import sys
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import blob_store
import design_device_diff
import schema_ids


def _draw_canvas(width: int, height: int, bg=(255, 255, 255, 255), rects=()):
    buf = bytearray(bg) * (width * height)
    for (x1, y1, x2, y2), rgba in rects:
        cx1, cy1 = max(0, x1), max(0, y1)
        cx2, cy2 = min(width, x2), min(height, y2)
        for y in range(cy1, cy2):
            off = y * width * 4
            for x in range(cx1, cx2):
                p = off + x * 4
                buf[p:p + 4] = bytes(rgba)
    return design_device_diff.encode_png_rgba(width, height, buf)


class DesignDeviceDiffTest(unittest.TestCase):
    def test_pure_png_roundtrip_and_ciede2000_accuracy(self):
        png = _draw_canvas(24, 16, bg=(240, 240, 245, 255), rects=[((4, 4, 12, 10), (37, 99, 235, 255))])
        w, h, rgba = design_device_diff.decode_png_rgba(png)
        self.assertEqual((w, h), (24, 16))
        self.assertEqual(tuple(rgba[(5 * 24 + 5) * 4:(5 * 24 + 5) * 4 + 4]), (37, 99, 235, 255))

        self.assertAlmostEqual(design_device_diff.ciede2000((37, 99, 235), (37, 99, 235)), 0.0, places=5)
        self.assertGreater(design_device_diff.ciede2000((37, 99, 235), (220, 38, 38)), 40.0)
        self.assertLess(design_device_diff.ciede2000((37, 99, 235), (37, 99, 236)), 0.5)

    def test_tri_layer_diff_os_chrome_masking_waivers_and_signed_receipt(self):
        # Status bar occupies y=[0, 20), primary content card y=[40, 120)
        figma_png = _draw_canvas(120, 160, rects=[
            ((0, 0, 120, 20), (15, 23, 42, 255)),
            ((16, 40, 104, 120), (37, 99, 235, 255)),
        ])
        # Device PNG differs ONLY inside status bar y=[0, 20) -> chrome mask must prevent false positives!
        masked_only_device_png = _draw_canvas(120, 160, rects=[
            ((0, 0, 120, 20), (255, 0, 128, 255)),
            ((16, 40, 104, 120), (37, 99, 235, 255)),
        ])
        # Regressed device PNG changes the primary content box color -> must fail visual SSIM & generate diff box.
        regressed_device_png = _draw_canvas(120, 160, rects=[
            ((0, 0, 120, 20), (255, 0, 128, 255)),
            ((16, 40, 104, 120), (220, 38, 38, 255)),
        ])

        figma_frame = {
            'id': '10:20',
            'name': 'CheckoutScreen',
            'screen': [120, 160],
            'nodes': [
                {
                    'id': '10:21',
                    'semanticKey': 'cta.pay',
                    'text': '결제하기',
                    'bounds': [16, 40, 104, 120],
                    'style': {
                        'color_hex': '#FFFFFF',
                        'background_hex': '#2563EB',
                        'font_size_px': 16,
                        'corner_radius': 12,
                        'padding': {'top': 12, 'right': 20, 'bottom': 12, 'left': 20},
                    },
                },
                {
                    'id': '10:22',
                    'name': 'Unnamed Badge',
                    'text': '할인 혜택',
                    'bounds': [16, 130, 80, 148],
                },
            ],
        }

        with tempfile.TemporaryDirectory() as ws:
            clean_obs = {
                'run_id': 'ios-main',
                'platform': 'ios',
                'tree_status': 'observed',
                'screen': [120, 160],
                'chrome_masks': [[0, 0, 120, 20]],
                'nodes': [
                    {
                        'index': 0, 'id': 'cta.pay', 'semantic_id': 'cta.pay', 'text': '결제하기',
                        'bounds': [16, 40, 104, 120], 'visible': True, 'clickable': True,
                        'computed_style': {
                            'color_hex': '#FFFFFF', 'background_hex': '#2563EB',
                            'font_size_px': 16, 'corner_radius': 12,
                            'padding': {'top': 12, 'right': 20, 'bottom': 12, 'left': 20},
                        },
                    },
                    {
                        'index': 1, 'id': '', 'semantic_id': '', 'text': '할인 혜택',
                        'bounds': [16, 130, 80, 148], 'visible': True, 'clickable': False,
                    },
                ],
                'issues': [],
            }
            clean_diff = design_device_diff.compare_design_and_device(
                ws, figma_frame=figma_frame, device_observation=clean_obs,
                figma_png=figma_png, device_png=masked_only_device_png,
            )
            self.assertEqual(clean_diff['status'], 'passed')
            self.assertEqual(clean_diff['visual']['mean_ssim'], 1.0)
            self.assertEqual(clean_diff['visual']['diff_boxes'], [])
            self.assertTrue(blob_store.has_blob(ws, clean_diff['visual']['heatmap_sha256']))

            drifted_obs = {
                'run_id': 'android-main/font_scale=1.3',
                'platform': 'android',
                'axis': {'font_scale': 1.3},
                'tree_status': 'observed',
                'screen': [120, 160],
                'chrome_masks': [[0, 0, 120, 20]],
                'nodes': [
                    {
                        'index': 0, 'id': 'cta.pay', 'semantic_id': 'cta.pay', 'text': '결제하기',
                        'bounds': [16, 40, 114, 120], 'visible': True, 'clickable': True,
                        'computed_style': {
                            'color_hex': '#FFFFFF', 'background_hex': '#DC2626',
                            'font_size_px': 17, 'corner_radius': 4,
                            'padding': {'top': 4, 'right': 20, 'bottom': 12, 'left': 20},
                        },
                    },
                ],
                'issues': [{'code': 'small-touch-target', 'index': 0, 'id': 'cta.pay', 'bounds': [16, 40, 114, 120]}],
            }
            drifted_diff = design_device_diff.compare_design_and_device(
                ws, figma_frame=figma_frame, device_observation=drifted_obs,
                figma_png=figma_png, device_png=regressed_device_png,
            )
            self.assertEqual(drifted_diff['status'], 'failed')
            codes = {row['code']: row for row in drifted_diff['issues']}
            self.assertIn('background-drift', codes)
            self.assertIn('font-size-drift', codes)
            self.assertIn('padding-drift', codes)
            self.assertIn('small-touch-target', codes)
            self.assertIn('visual-regression', codes)
            # size-drift under font_scale=1.3 is auto-classified as platform-variance by default policy!
            self.assertEqual(codes['size-drift']['verdict'], 'platform-variance')

            # Waive every fix-required issue, rerun diff, and mint verifiable signoff.
            for row in drifted_diff['issues']:
                if row['verdict'] == 'fix-required':
                    design_device_diff.record_verdict(
                        ws,
                        fingerprint=row['fingerprint'],
                        status='approved',
                        reason='Reviewed in verification studio',
                        reviewer='designer-lead',
                    )
            waived_diff = design_device_diff.compare_design_and_device(
                ws, figma_frame=figma_frame, device_observation=drifted_obs,
                figma_png=figma_png, device_png=regressed_device_png,
            )
            self.assertEqual(waived_diff['status'], 'passed')
            self.assertEqual(waived_diff['counts']['fix-required'], 0)

            receipt = design_device_diff.create_signoff(
                ws,
                figma_file_key='FILEKEYEXAMPLE123',
                figma_page_id='0:1',
                figma_revision='a' * 64,
                graph_sha256='b' * 64,
                target_diffs=[clean_diff, waived_diff],
                reviewer='designer-lead',
                notes='All platforms checked',
            )
            self.assertEqual(receipt['schema'], schema_ids.ID['releaseSignoff'])
            self.assertEqual(receipt['release_gate'], 'approved')
            verified = design_device_diff.verify_signoff(
                ws, receipt, expected_figma_revision='a' * 64, expected_graph_sha256='b' * 64,
            )
            self.assertTrue(verified['verified'])

            tampered = {**receipt, 'notes': 'forged release approval'}
            with self.assertRaisesRegex(ValueError, 'payload digest mismatch'):
                design_device_diff.verify_signoff(ws, tampered)

    def test_heuristic_matcher_and_blocked_signoff_gate(self):
        figma_nodes = [
            {'id': 'f-1', 'name': 'Card Button', 'bounds': [20, 400, 180, 456], 'style': {'background_hex': '#111827'}},
        ]
        device_nodes = [
            {
                'index': 0, 'id': '', 'semantic_id': '', 'text': '', 'bounds': [22, 402, 182, 458],
                'visible': True, 'clickable': True,
                'computed_style': {'background_hex': '#FFFFFF'},
            }
        ]
        matched = design_device_diff.match_nodes(
            figma_nodes, device_nodes, figma_screen=(390, 844), device_screen=(390, 844),
        )
        self.assertEqual(len(matched['matched']), 1)
        self.assertEqual(matched['matched'][0]['matched_by'], 'heuristic')
        with tempfile.TemporaryDirectory() as ws:
            diff_res = design_device_diff.compare_design_and_device(
                ws,
                figma_frame={'id': '1:1', 'name': 'Home', 'screen': [390, 844], 'nodes': figma_nodes},
                device_observation={'run_id': 'ios-1', 'platform': 'ios', 'screen': [390, 844],
                                    'tree_status': 'observed', 'nodes': device_nodes, 'issues': []},
            )
            self.assertEqual(diff_res['status'], 'failed')
            blocked = design_device_diff.create_signoff(
                ws, figma_file_key='FILE1', figma_page_id='0:1',
                figma_revision='c' * 64, graph_sha256='d' * 64, target_diffs=[diff_res],
            )
            self.assertEqual(blocked['release_gate'], 'blocked')


if __name__ == '__main__':
    unittest.main()
