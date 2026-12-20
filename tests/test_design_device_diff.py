"""Tests for tri-layer Design-vs-Device diff engine and cryptographic release sign-off."""
from __future__ import annotations

import struct
import sys
from pathlib import Path
import tempfile
import unittest
import zlib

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

    def test_swar_threshold_exhaustive_and_pure_png_up_filter_equivalence(self):
        # 1. Exhaustive verification over all 65,536 (256 x 256) byte pairs and odd lengths
        thresh = design_device_diff._PIXEL_DELTA_THRESHOLD
        all_a = bytes(a for a in range(256) for _ in range(256))
        all_b = bytes(b for _ in range(256) for b in range(256))
        mv_a, mv_b = memoryview(all_a), memoryview(all_b)
        for chunk_len in (64, 63, 65):
            for offset in range(0, len(all_a), chunk_len):
                sa = mv_a[offset:offset + chunk_len]
                sb = mv_b[offset:offset + chunk_len]
                expected = any(abs(x - y) > thresh for x, y in zip(sa, sb))
                self.assertEqual(design_device_diff._swar_has_exceeding_byte(sa, sb, thresh), expected)
        # Single-byte edge cases
        self.assertFalse(design_device_diff._swar_has_exceeding_byte(memoryview(b'\x10'), memoryview(b'\x22'), thresh))
        self.assertTrue(design_device_diff._swar_has_exceeding_byte(memoryview(b'\x10'), memoryview(b'\x23'), thresh))

        # 2. Pure-stdlib PNG scanline filter decoding equivalence (Up/Sub/Average/Paeth)
        w, h = 15, 6
        stride = w * 4
        pixels = bytearray((i * 17) & 0xFF for i in range(stride * h))
        scan = bytearray()
        for y in range(h):
            ftype = y % 5  # exercise 0, 1, 2, 3, 4 across rows (with row 5 back to 0)
            row = pixels[y * stride:(y + 1) * stride]
            prev = pixels[(y - 1) * stride:y * stride] if y > 0 else bytes(stride)
            scan.append(ftype)
            for i in range(stride):
                a = row[i - 4] if i >= 4 else 0
                b = prev[i]
                c = prev[i - 4] if i >= 4 else 0
                if ftype == 0:
                    pred = 0
                elif ftype == 1:
                    pred = a
                elif ftype == 2:
                    pred = b
                elif ftype == 3:
                    pred = (a + b) >> 1
                else:
                    pred = design_device_diff._paeth(a, b, c)
                scan.append((row[i] - pred) & 0xFF)

        def mk_chunk(tag: bytes, payload: bytes) -> bytes:
            return struct.pack('!I', len(payload)) + tag + payload + struct.pack('!I', zlib.crc32(tag + payload) & 0xFFFFFFFF)

        png_mixed = (
            b'\x89PNG\r\n\x1a\n'
            + mk_chunk(b'IHDR', struct.pack('!IIBBBBB', w, h, 8, 6, 0, 0, 0))
            + mk_chunk(b'IDAT', zlib.compress(bytes(scan), 1))
            + mk_chunk(b'IEND', b'')
        )
        orig_img, orig_chops = design_device_diff.Image, design_device_diff.ImageChops
        try:
            design_device_diff.Image = None
            design_device_diff.ImageChops = None
            dw, dh, decoded = design_device_diff.decode_png_rgba(png_mixed)
            self.assertEqual((dw, dh), (w, h))
            self.assertEqual(bytes(decoded), bytes(pixels))
        finally:
            design_device_diff.Image = orig_img
            design_device_diff.ImageChops = orig_chops

    def test_retina_subpixel_aa_fast_diff_and_connected_box_coalescing(self):
        w, h = 600, 900
        figma_buf = bytearray((248, 250, 252, 255)) * (w * h)
        device_buf = bytearray(figma_buf)
        # Global 1-LSB subpixel AA jitter everywhere (breaks naive byte-equality early exit)
        for i in range(0, len(device_buf), 16):
            device_buf[i] ^= 1
        # Two separated drifting components: badge y=[120,168) and CTA y=[720,784)
        for (x1, y1, x2, y2), rgba in [
            ((40, 120, 220, 168), (234, 88, 12, 255)),
            ((40, 720, 560, 784), (220, 38, 38, 255)),
        ]:
            span = bytes(rgba) * (x2 - x1)
            for y in range(y1, y2):
                off = (y * w + x1) * 4
                device_buf[off:off + len(span)] = span

        figma_png = design_device_diff.encode_png_rgba(w, h, figma_buf)
        device_png = design_device_diff.encode_png_rgba(w, h, device_buf)

        with tempfile.TemporaryDirectory() as ws_pure, tempfile.TemporaryDirectory() as ws_default:
            orig_img, orig_chops = design_device_diff.Image, design_device_diff.ImageChops
            try:
                design_device_diff.Image = None
                design_device_diff.ImageChops = None
                pure_res = design_device_diff.diff_visual_frames(
                    figma_png, device_png, workspace=ws_pure, chrome_masks=[[0, 0, w, 40]],
                )
                _, _, pure_heat_rgba = design_device_diff.decode_png_rgba(
                    blob_store.get_blob(ws_pure, pure_res['heatmap_sha256']),
                )
            finally:
                design_device_diff.Image = orig_img
                design_device_diff.ImageChops = orig_chops

            default_res = design_device_diff.diff_visual_frames(
                figma_png, device_png, workspace=ws_default, chrome_masks=[[0, 0, w, 40]],
            )
            _, _, default_heat_rgba = design_device_diff.decode_png_rgba(
                blob_store.get_blob(ws_default, default_res['heatmap_sha256']),
            )

            self.assertEqual(len(pure_res['diff_boxes']), 2)
            self.assertEqual(pure_res['diff_boxes'], default_res['diff_boxes'])
            self.assertEqual(pure_res['diff_pixels'], default_res['diff_pixels'])
            self.assertEqual(pure_heat_rgba, default_heat_rgba)
            self.assertEqual(pure_res['diff_boxes'][0]['bounds'], [40, 120, 224, 168])
            self.assertEqual(pure_res['diff_boxes'][1]['bounds'], [40, 720, 560, 784])

    def test_envelope_rejection_frame_sizing_preflight_aspect_mismatch_attribution_and_verdicts(self):
        # M4 outer CLI control envelope and missing nodes/elements rejected
        with self.assertRaisesRegex(ValueError, r'\.readback|\.result'):
            design_device_diff.compare_design_and_device(
                None,
                figma_frame={'plan_id': 'a' * 32, 'result': {'nodes': []}},
                device_observation={'platform': 'web', 'screen': [390, 844], 'nodes': []},
            )
        with self.assertRaisesRegex(ValueError, r'nodes|elements'):
            design_device_diff.compare_design_and_device(
                None,
                figma_frame={'id': '1:1', 'name': 'Empty'},
                device_observation={'platform': 'web', 'screen': [390, 844], 'nodes': []},
            )

        # Cross-aspect mismatch (mobile 390x844 vs desktop 1280x720) downgraded to observation_limit
        f_png = _draw_canvas(100, 200, (255, 255, 255, 255), [])
        d_png = _draw_canvas(200, 100, (20, 20, 20, 255), [])
        with tempfile.TemporaryDirectory() as ws:
            res = design_device_diff.compare_design_and_device(
                ws,
                figma_frame={
                    'id': '1:1',
                    'name': 'MobileHome',
                    'absoluteBoundingBox': {'x': 0, 'y': 0, 'width': 412, 'height': 915},
                    'nodes': [{'id': '1:2', 'semanticKey': 'cta', 'bounds': [20, 20, 180, 64]}],
                },
                device_observation={
                    'run_id': 'desktop-1',
                    'platform': 'web',
                    'screen': [1280, 720],
                    'density': 1.0,
                    'tree_status': 'unobserved',
                    'nodes': None,
                    'issues': [],
                },
                figma_png=f_png,
                device_png=d_png,
            )
            pf = res['preflight']
            self.assertEqual(pf['capture_status'], 'observed')
            self.assertEqual(pf['structure_status'], 'unobserved')
            self.assertFalse(pf['viewport_match'])
            self.assertGreater(pf['aspect_ratio_delta'], 0.15)
            for key in ('dpr_consistent', 'match_coverage_ratio', 'nesting_policy'):
                self.assertIn(key, pf)
            self.assertTrue(all(i['attribution'] in ('action_required', 'platform_difference', 'observation_limit', 'product_defect', 'unattributed') for i in res['issues']))
            self.assertTrue(any(i['attribution'] == 'observation_limit' for i in res['issues']))
            self.assertTrue(res['visual'] is None or res['visual'].get('skipped_reason') == 'viewport-aspect-mismatch')

            verdicts_in = {
                'overlay_placed': True,
                'overlay_toggled': True,
                'overlay_cleared': True,
                'source_frame_immutable': True,
                'jump_verified': True,
                'signoff_verified': True,
            }
            receipt = design_device_diff.create_signoff(
                ws,
                figma_file_key='FILE1',
                figma_page_id='0:1',
                figma_revision='a' * 64,
                graph_sha256='b' * 64,
                target_diffs=[res],
                verification_verdicts=verdicts_in,
            )
            verified = design_device_diff.verify_signoff(ws, receipt)
            for key in ('overlay_placed', 'overlay_toggled', 'overlay_cleared', 'source_frame_immutable', 'jump_verified', 'signoff_verified'):
                self.assertTrue(verified['verdicts'][key])


if __name__ == '__main__':
    unittest.main()
