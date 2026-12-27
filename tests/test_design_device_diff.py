"""Tests for tri-layer Design-vs-Device diff engine and cryptographic release sign-off."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import random
import struct
import sys
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import blob_store
import design_device_diff
import device_diff_imaging
import local_endpoint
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
    return device_diff_imaging.encode_png_rgba(width, height, buf)


PILLOW = device_diff_imaging.Image, device_diff_imaging.ImageChops


def _plain_visual_diff(w, h, one, two, masks):
    """The visual layer by its definition: SSIM of 8x8 tiles, changes over 18, masked pixels left out."""
    def hidden(x, y):
        return any(x1 <= x < x2 and y1 <= y < y2 for x1, y1, x2, y2 in masks)

    ssims, tiles, visible, changed = [], [], 0, 0
    heatmap = bytearray(w * h * 4)
    for top in range(0, h, 8):
        rows = range(top, min(h, top + 8))
        band_masked = any(hidden(x, y) for y in rows for x in range(w))
        for left in range(0, w, 8):
            xs, ys, count = [], [], 0
            for y in rows:
                for x in range(left, min(w, left + 8)):
                    at = 4 * (y * w + x)
                    if hidden(x, y):
                        heatmap[at:at + 4] = (56, 189, 248, 72)
                        continue
                    a, b = one[at:at + 3], two[at:at + 3]
                    xs.append(0.299 * a[0] + 0.587 * a[1] + 0.114 * a[2])
                    ys.append(0.299 * b[0] + 0.587 * b[1] + 0.114 * b[2])
                    delta = max(abs(p - q) for p, q in zip(a, b))
                    if delta > 18:
                        count += 1
                        heatmap[at:at + 4] = (239, 68, 68, min(220, 96 + delta // 2))
            n = len(xs)
            if not n:
                continue
            ssim = 1.0
            if count or band_masked:
                mx, my = sum(xs) / n, sum(ys) / n
                vx, vy = sum((v - mx) ** 2 for v in xs) / n, sum((v - my) ** 2 for v in ys) / n
                cov = sum((a - mx) * (b - my) for a, b in zip(xs, ys)) / n
                c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
                ssim = (2 * mx * my + c1) * (2 * cov + c2) / ((mx * mx + my * my + c1) * (vx + vy + c2))
            ssims.append(ssim)
            visible += n
            changed += count
            if count and (ssim < 0.96 or count / n > 0.005):
                tiles.append({'bounds': [left, top, min(w, left + 8), rows[-1] + 1], 'ssim': round(ssim, 4),
                              'diff_pixels': count})
    return {
        'mean_ssim': round(sum(ssims) / len(ssims), 5) if ssims else 1.0,
        'diff_pixels': changed, 'unmasked_pixels': visible, 'masked_pixels': w * h - visible,
        'diff_boxes': device_diff_imaging._coalesce_diff_boxes(tiles, 8),
    }, heatmap


class DesignDeviceDiffTest(unittest.TestCase):
    def test_pure_png_roundtrip_and_ciede2000_accuracy(self):
        png = _draw_canvas(24, 16, bg=(240, 240, 245, 255), rects=[((4, 4, 12, 10), (37, 99, 235, 255))])
        w, h, rgba = device_diff_imaging.decode_png_rgba(png)
        self.assertEqual((w, h), (24, 16))
        self.assertEqual(tuple(rgba[(5 * 24 + 5) * 4:(5 * 24 + 5) * 4 + 4]), (37, 99, 235, 255))

        self.assertAlmostEqual(device_diff_imaging.ciede2000((37, 99, 235), (37, 99, 235)), 0.0, places=5)
        self.assertGreater(device_diff_imaging.ciede2000((37, 99, 235), (220, 38, 38)), 40.0)
        self.assertLess(device_diff_imaging.ciede2000((37, 99, 235), (37, 99, 236)), 0.5)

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
                    {'index': 1, 'text': '할인 혜택', 'bounds': [16, 130, 104, 150], 'visible': True},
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
        thresh = device_diff_imaging._PIXEL_DELTA_THRESHOLD
        all_a = bytes(a for a in range(256) for _ in range(256))
        all_b = bytes(b for _ in range(256) for b in range(256))
        mv_a, mv_b = memoryview(all_a), memoryview(all_b)
        for chunk_len in (64, 63, 65):
            for offset in range(0, len(all_a), chunk_len):
                sa = mv_a[offset:offset + chunk_len]
                sb = mv_b[offset:offset + chunk_len]
                expected = any(abs(x - y) > thresh for x, y in zip(sa, sb))
                self.assertEqual(device_diff_imaging._swar_has_exceeding_byte(sa, sb, thresh), expected)
        # Single-byte edge cases
        self.assertFalse(device_diff_imaging._swar_has_exceeding_byte(memoryview(b'\x10'), memoryview(b'\x22'), thresh))
        self.assertTrue(device_diff_imaging._swar_has_exceeding_byte(memoryview(b'\x10'), memoryview(b'\x23'), thresh))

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
                    pred = device_diff_imaging._paeth(a, b, c)
                scan.append((row[i] - pred) & 0xFF)

        def mk_chunk(tag: bytes, payload: bytes) -> bytes:
            return struct.pack('!I', len(payload)) + tag + payload + struct.pack('!I', zlib.crc32(tag + payload) & 0xFFFFFFFF)

        png_mixed = (
            b'\x89PNG\r\n\x1a\n'
            + mk_chunk(b'IHDR', struct.pack('!IIBBBBB', w, h, 8, 6, 0, 0, 0))
            + mk_chunk(b'IDAT', zlib.compress(bytes(scan), 1))
            + mk_chunk(b'IEND', b'')
        )
        orig_img, orig_chops = device_diff_imaging.Image, device_diff_imaging.ImageChops
        try:
            device_diff_imaging.Image = None
            device_diff_imaging.ImageChops = None
            dw, dh, decoded = device_diff_imaging.decode_png_rgba(png_mixed)
            self.assertEqual((dw, dh), (w, h))
            self.assertEqual(bytes(decoded), bytes(pixels))
        finally:
            device_diff_imaging.Image = orig_img
            device_diff_imaging.ImageChops = orig_chops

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

        figma_png = device_diff_imaging.encode_png_rgba(w, h, figma_buf)
        device_png = device_diff_imaging.encode_png_rgba(w, h, device_buf)

        with tempfile.TemporaryDirectory() as ws_pure, tempfile.TemporaryDirectory() as ws_default:
            orig_img, orig_chops = device_diff_imaging.Image, device_diff_imaging.ImageChops
            try:
                device_diff_imaging.Image = None
                device_diff_imaging.ImageChops = None
                pure_res = device_diff_imaging.diff_visual_frames(
                    figma_png, device_png, workspace=ws_pure, chrome_masks=[[0, 0, w, 40]],
                )
                _, _, pure_heat_rgba = device_diff_imaging.decode_png_rgba(
                    blob_store.get_blob(ws_pure, pure_res['heatmap_sha256']),
                )
            finally:
                device_diff_imaging.Image = orig_img
                device_diff_imaging.ImageChops = orig_chops

            default_res = device_diff_imaging.diff_visual_frames(
                figma_png, device_png, workspace=ws_default, chrome_masks=[[0, 0, w, 40]],
            )
            _, _, default_heat_rgba = device_diff_imaging.decode_png_rgba(
                blob_store.get_blob(ws_default, default_res['heatmap_sha256']),
            )

            self.assertEqual(len(pure_res['diff_boxes']), 2)
            self.assertEqual(pure_res['diff_boxes'], default_res['diff_boxes'])
            self.assertEqual(pure_res['diff_pixels'], default_res['diff_pixels'])
            self.assertEqual(pure_heat_rgba, default_heat_rgba)
            self.assertEqual(pure_res['diff_boxes'][0]['bounds'], [40, 120, 224, 168])
            self.assertEqual(pure_res['diff_boxes'][1]['bounds'], [40, 720, 560, 784])

    def test_envelope_rejection_frame_sizing_preflight_aspect_mismatch_attribution_and_verdicts(self):
        # Outer CLI control envelope and missing nodes/elements rejected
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


def _plain_png(width, height, rows, *, depth=8, color=6, interlace=0):
    """A PNG from raw scanlines, each with its filter byte."""
    def chunk(tag, data):
        return struct.pack('!I', len(data)) + tag + data + struct.pack('!I', zlib.crc32(tag + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!IIBBBBB', width, height, depth, color, 0, 0, interlace))
            + chunk(b'tEXt', b'a\0b') + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


class ImagingTests(unittest.TestCase):
    def without_pillow(self):
        self.enterContext(patch.multiple(device_diff_imaging, Image=None, ImageChops=None))

    def test_every_colour_type_decodes_like_pillow(self):
        for color, row in ((0, b'\x00\x0a\xc8'), (2, b'\x00\x01\x02\x03\x04\x05\x06'), (4, b'\x00\x0a\x80\xc8\xff')):
            png = _plain_png(2, 1, row, color=color)
            expected = device_diff_imaging.decode_png_rgba(png)
            with self.subTest(color=color), patch.multiple(device_diff_imaging, Image=None, ImageChops=None):
                self.assertEqual(device_diff_imaging.decode_png_rgba(png), expected)

    def test_picture_that_cannot_be_read_is_refused(self):
        limit = patch.object(device_diff_imaging, '_max_pixels', return_value=3)
        with limit, self.assertRaisesRegex(ValueError, 'maximum pixel limit'):
            device_diff_imaging.decode_png_rgba(_plain_png(2, 2, b'\0' * 18))
        self.without_pillow()
        with limit, self.assertRaisesRegex(ValueError, 'maximum pixel limit'):
            device_diff_imaging.decode_png_rgba(_plain_png(2, 2, b'\0' * 18))
        for png, message in ((_plain_png(1, 1, b'\0\0', color=3), 'depth=8, type=3'), (_plain_png(1, 1, b'\0' * 9, depth=16), 'depth=16'),
                             (_plain_png(1, 1, b'\0' * 5, interlace=1), 'non-interlaced'), (_plain_png(2, 2, b'\0' * 9), 'Truncated PNG pixel data'),
                             (_plain_png(1, 1, b'\x07\0\0\0\0'), 'scanline filter: 7')):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                device_diff_imaging.decode_png_rgba(png)
        with self.assertRaisesRegex(ValueError, 'Invalid RGBA buffer'):
            device_diff_imaging.encode_png_rgba(2, 2, b'\0')

    def test_a_larger_device_picture_is_scaled_and_masks_follow(self):
        small = _draw_canvas(16, 16, rects=[((0, 0, 8, 16), (0, 0, 0, 255))])
        large = _draw_canvas(32, 32, rects=[((0, 0, 16, 32), (0, 0, 0, 255)), ((16, 0, 32, 32), (255, 0, 0, 255))])
        mask = {'x': 16, 'y': 0, 'width': 16, 'height': 32}
        for pillow in (True, False):
            if not pillow:
                self.without_pillow()
            seen = device_diff_imaging.diff_visual_frames(small, large)
            self.assertEqual([box['bounds'] for box in seen['diff_boxes']], [[8, 0, 16, 16]])
            hidden = device_diff_imaging.diff_visual_frames(small, large, chrome_masks=[mask, 'status bar', [5, 5, 5, 9]])
            self.assertEqual((hidden['diff_boxes'], hidden['chrome_masks_applied']), ([], [[8, 0, 16, 16]]))

    def test_tiles_match_a_plain_count_of_every_pixel(self):
        """Repeated, hidden and cut-off tiles must give what a scan of each pixel gives, with and without Pillow."""
        rng = random.Random(8)
        for case in range(60):
            w, h = rng.randint(1, 34), rng.randint(1, 34)
            colors = [rng.randbytes(3) + b'\xff' for _ in range(2)]
            one = bytearray(b''.join(rng.choices(colors, k=w * h)) if case % 3 else colors[0] * (w * h))
            # Every fifth picture has one color, so only the masks tell its tiles apart.
            two = bytearray(one if case % 5 else colors[1] * (w * h))
            for _ in range(rng.choice((0, 1, 9, w * h)) if case % 5 else 0):
                at = 4 * rng.randrange(w * h) + rng.randrange(3)
                two[at] = min(255, max(0, two[at] + rng.choice((-255, -19, -18, 18, 19, 255))))
            x, y = rng.randrange(w), rng.randrange(h)
            masks = ([], [[0, 0, w, min(h, 5)]], [[x, y, w, h], [0, y, x + 1, h]], [[0, 0, w, h]])[case % 4]
            pictures = [device_diff_imaging.encode_png_rgba(w, h, rgba) for rgba in (one, two)]
            for codec, limit in ((PILLOW, 4096), (PILLOW, 1), ((None, None), 4096)):
                with self.subTest(case=case, size=(w, h), masks=masks, codec=codec[0], limit=limit), \
                        tempfile.TemporaryDirectory() as folder, \
                        patch.multiple(device_diff_imaging, Image=codec[0], ImageChops=codec[1], _MAX_SCORED_TILES=limit):
                    expected, heatmap = _plain_visual_diff(w, h, one, two, masks)
                    result = device_diff_imaging.diff_visual_frames(*pictures, chrome_masks=masks, workspace=folder)
                    self.assertEqual({key: result[key] for key in expected}, expected)
                    stored = blob_store.get_blob(folder, result['heatmap_sha256'])
                    self.assertEqual(device_diff_imaging.decode_png_rgba(stored)[2], heatmap)

    def test_neighbouring_tiles_become_one_box(self):
        changed = [((16, 0, 24, 8), (255, 0, 0, 255)), ((8, 8, 16, 16), (255, 0, 0, 255)), ((32, 24, 40, 32), (255, 0, 0, 255))]
        seen = device_diff_imaging.diff_visual_frames(_draw_canvas(40, 32), _draw_canvas(40, 32, rects=changed))
        self.assertEqual([(box['bounds'], box['tile_count']) for box in seen['diff_boxes']], [([8, 0, 24, 16], 2), ([32, 24, 40, 32], 1)])

    def test_mask_caches_stay_bounded(self):
        for length in range(1, 70):
            row = bytes(range(length))
            self.assertFalse(device_diff_imaging._swar_has_exceeding_byte(memoryview(row), memoryview(row), 18))
            self.assertEqual(device_diff_imaging._swar_up_decode_row(memoryview(row), 0)[1], row)
        self.assertLessEqual(max(len(device_diff_imaging._SWAR_MASK_CACHE), len(device_diff_imaging._SWAR_UP_MASK_CACHE)), 64)

    def test_colours(self):
        red = {'r': 1, 'g': 0, 'b': 0}
        white, black = ({'type': 'SOLID', 'color': dict.fromkeys('rgb', level)} for level in (1, 0))
        photo = {'type': 'IMAGE', 'scaleMode': 'FILL'}
        for value, expected in (
                (red, (255, 0, 0)), ({'r': 255, 'g': 16, 'b': 0}, (255, 16, 0)), ({'color': red}, (255, 0, 0)), ({}, None),
                ([{'color': '#111'}, {'color': '#222'}, {'visible': False, 'color': '#333'}], (34, 34, 34)), ([{'visible': False, 'color': '#333'}], None),
                ([white, {**black, 'opacity': .02}], (250, 250, 250)), ([white, {**black, 'opacity': 0}], (255, 255, 255)),
                ([white, {'color': {**black['color'], 'a': .5}, 'opacity': .5}], (191, 191, 191)), ([white, {**black, 'opacity': .5}, {**white, 'opacity': .5}], (191, 191, 191)),
                ([{**black, 'opacity': .02}], (0, 0, 0)), ([{**black, 'opacity': 0}], None), ({'r': 0, 'g': 0, 'b': 0, 'a': 0}, None),
                ([photo, white], (255, 255, 255)), ([photo, {**white, 'opacity': .5}], None), ([white, photo], None), ([white, {**photo, 'opacity': 0}], (255, 255, 255)),
                ([{'color': '#fff'}, {'color': 'rgba(0, 0, 0, 0.02)'}], (250, 250, 250)), ([{'color': '#fff'}, {'color': '#00000000'}], (255, 255, 255)),
                ([{'color': '#fff'}, {'color': '#00000080'}], (127, 127, 127)), ([], None), ('#abc', (170, 187, 204)), ('#0a0b0cff', (10, 11, 12)), ('rgb(1, 2, 3)', (1, 2, 3)), ('rgba(1, 2, 3, 0.5)', (1, 2, 3)),
                ('rgba(0, 0, 0, 0)', None), ('red', None), (7, None)):
            with self.subTest(value=value):
                self.assertEqual(device_diff_imaging.parse_color(value), expected)

    def test_a_faint_tint_over_a_solid_fill_is_not_drift(self):
        fills = [{'type': 'SOLID', 'color': dict.fromkeys('rgb', 1)}, {'type': 'SOLID', 'color': dict.fromkeys('rgb', 0), 'opacity': .02}]
        device = {'index': 0, 'text': 'Pay', 'computed_style': {'background_hex': '#fafafa', 'color_hex': '#fafafa'}}
        pair = {'figma': {'id': '1:3', 'text': 'Pay', 'background': fills, 'fills': fills}, 'device': device}
        self.assertEqual(design_device_diff.diff_tokens_and_styles([pair], platform='web'), [])

    def test_colour_distance_is_symmetric_across_hues(self):
        for first, second in (((0, 0, 0), (255, 255, 255)), ((255, 0, 80), (255, 80, 0)), ((255, 0, 0), (0, 255, 255)), ((0, 0, 255), (255, 200, 0)),
                              ((255, 0, 200), (200, 255, 0))):
            with self.subTest(first=first, second=second):
                forward, back = device_diff_imaging.ciede2000(first, second), device_diff_imaging.ciede2000(second, first)
                self.assertAlmostEqual(forward, back)
                self.assertGreater(forward, 20)
        self.assertAlmostEqual(device_diff_imaging.ciede2000((0, 0, 0), (255, 255, 255)), 100, places=3)


class CompareTests(unittest.TestCase):
    FRAME = {'id': '1:2', 'nodes': [{'id': '1:3', 'text': 'Pay', 'bounds': [0, 0, 100, 40]}]}

    def compare(self, frame=None, device=None, **options):
        return design_device_diff.compare_design_and_device(options.pop('workspace', None), figma_frame={**self.FRAME, **(frame or {})},
                                                            device_observation={'platform': 'web', 'nodes': [], **(device or {})}, **options)

    def test_figma_layer_named_with_an_id_meets_the_device_element(self):
        nodes = [{'id': '1:3', 'name': 'id:pay', 'x': 0, 'y': 0, 'width': 100, 'height': 40}, {'id': '1:4', 'x': 300, 'y': 700, 'width': 9, 'height': 9}]
        device = [{'index': 0, 'semantic_id': 'com.example:id/pay', 'text': '결제', 'bounds': [0, 0, 100, 40], 'computed_style': {'background_hex': 'rgba(0, 0, 0, 0)'}},
                  {'index': 1, 'text': 'Other'}]
        seen = self.compare({'nodes': [{**nodes[0], 'style': {'background': '#fff'}}, nodes[1]]}, {'nodes': device})
        self.assertEqual([(pair['semantic_id'], pair['matched_by']) for pair in seen['matching']['pairs']], [('pay', 'semantic-id')])
        self.assertEqual((seen['matching']['unmatched_figma'], seen['matching']['unmatched_device'], seen['issues']), (1, 1, []))

    def test_nearest_element_wins_and_far_ones_stay_apart(self):
        figma = [{'id': f'1:{n}', 'text': 'Row', 'bounds': [0, y, 100, y + 40]} for n, y in ((3, 0), (4, 60), (5, 800))]
        device = [{'index': 0, 'text': 'A', 'bounds': [0, 4, 100, 44]}, {'index': 1, 'text': 'B', 'bounds': [0, 62, 100, 102]}, {'index': 2, 'visible': False}]
        pairs = self.compare({'nodes': [*figma, {'id': '1:6'}]}, {'nodes': device})['matching']['pairs']
        self.assertEqual({(pair['figma_node_id'], pair['device_index'], pair['matched_by']) for pair in pairs}, {('1:3', 0, 'heuristic'), ('1:4', 1, 'heuristic')})

    def test_style_differences_and_their_limit(self):
        style = {'color_hex': '#000', 'fontSize': 16, 'cornerRadius': 4, 'padding': {'top': 4, 'left': 4}}
        near = {'color_hex': '#010101', 'font_size_px': 16, 'corner_radius': 4, 'padding': {'top': 4, 'left': 'auto'}}
        far = {'color_hex': '#ff0000', 'font_size_px': 30, 'corner_radius': 40, 'padding': {'top': 40}}

        def codes(count, computed):
            figma = [{'id': f'1:{n}', 'semanticKey': f'k{n}', 'style': style} for n in range(count)]
            device = [{'index': n, 'semantic_id': f'k{n}', 'computed_style': computed} for n in range(count)]
            return [issue['code'] for issue in self.compare({'nodes': figma}, {'nodes': device})['issues']]
        self.assertEqual(codes(1, near), [])
        self.assertEqual(codes(1, far), ['color-drift', 'font-size-drift', 'radius-drift', 'padding-drift'])
        self.assertEqual(len(codes(200, far)), min(800, design_device_diff._diff_limits()['maxIssuesPerTarget']))

    def test_a_native_read_compares_the_padding_of_an_auto_layout_frame(self):
        def drift(**fields):
            node = {'id': '1:2', 'semanticKey': 'pay', 'paddingTop': 12, 'paddingRight': 24, 'paddingBottom': 12, 'paddingLeft': 24, **fields}
            issues = self.compare({'nodes': [node]}, {'nodes': [{'index': 0, 'semantic_id': 'pay', 'computed_style': {'padding': {'top': 12, 'right': 8, 'bottom': 12, 'left': 24}}}]})['issues']
            return [(issue['code'], issue['sides']) for issue in issues]
        self.assertEqual(drift(layoutMode='HORIZONTAL'), [('padding-drift', {'right': {'expected': 24.0, 'actual': 8.0, 'delta': 16.0}})])
        self.assertEqual(drift(layoutMode='HORIZONTAL', paddingRight=8), [])
        self.assertEqual(drift(layoutMode='NONE'), [], 'without auto layout the padding of a frame does nothing')

    def test_a_native_read_compares_fills_and_places_as_they_are_drawn(self):
        def row(node, kind, parent, box, fill, **fields):
            x, y, width, height = box
            return {'id': node, 'type': kind, 'parentId': parent, 'x': 0, 'y': 0, 'width': width, 'height': height,
                    'absoluteBoundingBox': {'x': x, 'y': y, 'width': width, 'height': height}, 'fills': [{'type': 'SOLID', 'color': fill}], **fields}
        blue, white = {'r': 0, 'g': 0, 'b': 1}, {'r': 1, 'g': 1, 'b': 1}
        frame = {'nodes': [{'id': '0:1', 'type': 'PAGE', 'parentId': '0:0'}, row('1:2', 'FRAME', '0:1', (1000, 0, 390, 844), white),
                           row('1:3', 'FRAME', '1:2', (1020, 700, 350, 48), blue, name='id:pay'),
                           row('1:4', 'TEXT', '1:3', (1170, 714, 50, 20), white, characters='Pay')]}

        def seen(background):
            style = {'color_hex': 'rgb(255, 255, 255)', 'background_hex': background}
            nodes = [{'index': 0, 'semantic_id': 'pay', 'bounds': [20, 700, 370, 748], 'computed_style': style},
                     {'index': 1, 'text': '결제', 'bounds': [170, 714, 220, 734], 'computed_style': {'color_hex': 'rgb(255, 255, 255)'}}]
            return design_device_diff.compare_design_and_device(None, figma_frame=frame, device_observation={'platform': 'web', 'nodes': nodes})
        same = seen('rgb(0, 0, 255)')
        self.assertEqual((same['status'], same['issues']), ('passed', []))
        self.assertEqual({pair['figma_node_id']: pair['figma_bounds'] for pair in same['matching']['pairs']},
                         {'1:3': [20.0, 700.0, 370.0, 748.0], '1:4': [170.0, 714.0, 220.0, 734.0]})
        self.assertEqual([(issue['code'], issue['figma_node_id']) for issue in seen('rgb(255, 0, 0)')['issues']], [('background-drift', '1:3')])
        icon = {'width': 390, 'height': 844, 'nodes': [row('1:5', 'VECTOR', '1:2', (0, 0, 24, 24), {'r': 1, 'g': 0, 'b': 0}, name='id:cart')]}
        for color, codes in (('rgb(0, 0, 255)', ['color-drift']), ('rgb(255, 0, 0)', [])):
            style = {'color_hex': color, 'background_hex': 'rgb(255, 255, 255)'}
            device = {'platform': 'web', 'nodes': [{'index': 0, 'semantic_id': 'cart', 'bounds': [0, 0, 24, 24], 'computed_style': style}]}
            result = design_device_diff.compare_design_and_device(None, figma_frame=icon, device_observation=device)
            self.assertEqual([issue['code'] for issue in result['issues']], codes)
        child = {**row('1:2', 'FRAME', '1:1', (516, 100, 10, 10), white), 'x': 16, 'y': 100}
        for frame in ({'id': '1:1', 'width': 390, 'height': 844}, {'width': 390, 'height': 844}, {'id': '1:1'}):
            self.assertEqual(design_device_diff._placed_in_frame(frame, [child]), [child], 'a child of the frame is not the screen')

    def test_policy_applies_only_where_it_says(self):
        device = {'issues': ['broken', {'code': 'overlap', 'id': 'card.title', 'index': 0}], 'axis': {'font_scale': 1.0}}
        for rule, verdict, attribution in (
                ({'platform': 'ios'}, 'fix-required', 'action_required'), ({'code': 'clipped'}, 'fix-required', 'action_required'),
                ({'semantic_id_glob': 'nav.*'}, 'fix-required', 'action_required'), ({'font_scale_min': 1.2}, 'fix-required', 'action_required'),
                ({'platform': 'web', 'code': 'overlap', 'semantic_id_glob': 'card.*', 'font_scale_min': 1}, 'platform-variance', 'platform_difference')):
            with self.subTest(rule=rule):
                seen = self.compare(device=device, policy={'rules': [rule]})
                self.assertEqual([(row['verdict'], row['attribution']) for row in seen['issues']], [(verdict, attribution)])

    def test_two_overlaps_of_one_text_are_two_issues(self):
        device = {'issues': [{'code': 'overlap', 'first_index': 3, 'second_index': second} for second in (4, 9)]}
        issues = self.compare(device=device)['issues']
        self.assertEqual(len({row['fingerprint'] for row in issues}), 2)
        self.assertEqual([row['semantic_id'] for row in issues], ['idx-3', 'idx-3'])

    def test_screen_size_sources_and_missing_pictures(self):
        for frame, size in (({'size': [100, 200]}, (100, 200)), ({'width': 100, 'height': 200}, (100, 200)), ({'size': ['a', 1]}, (390, 844)),
                            ({'absoluteBoundingBox': {'width': 100, 'height': 200}}, (100, 200)), ({'absoluteBoundingBox': {'width': 0, 'height': 1}}, (390, 844))):
            with self.subTest(frame=frame):
                self.assertEqual(design_device_diff._extract_figma_screen(frame), size)
        png = _draw_canvas(39, 84)
        with tempfile.TemporaryDirectory() as folder:
            sha = blob_store.put_blob(folder, png, media_type='image/png')['sha256']
            seen = self.compare({'screenshot_sha256': sha}, {'screenshot_sha256': sha}, workspace=folder)
            self.assertEqual((seen['preflight']['capture_status'], seen['visual']['mean_ssim']), ('observed', 1.0))
            self.assertEqual(self.compare(device={'screenshot_sha256': sha}, workspace=folder)['preflight']['capture_status'], 'partial')
        for frame, device, message in (([], {}, 'figma_frame must be'), ({}, [], 'device_observation must be'), ({}, {}, 'nodes or elements list')):
            with self.assertRaisesRegex(ValueError, message):
                design_device_diff.compare_design_and_device(None, figma_frame=frame, device_observation=device)


class ReviewRecordTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.folder.chmod(0o700)

    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = design_device_diff.main([str(arg) for arg in args])
        return code, json.loads(out.getvalue()) if out.getvalue() else None, err.getvalue()

    def signoff(self, **change):
        return design_device_diff.create_signoff(self.folder, **{
            'figma_file_key': 'KEY', 'figma_page_id': '0:1', 'figma_revision': 'r1', 'graph_sha256': 'g1', 'target_diffs': [{'tree_observed': True}], **change})

    def test_compare_and_waive_commands(self):
        for name, data in (('figma', {'nodes': [{'id': '1:3', 'semanticKey': 'pay', 'bounds': [0, 0, 100, 40]}]}),
                           ('device', {'nodes': [{'index': 0, 'semantic_id': 'pay', 'bounds': [0, 0, 100, 90]}]})):
            (self.folder / name).write_text(json.dumps(data))
        (self.folder / 'png').write_bytes(_draw_canvas(39, 84))
        paths = ('--workspace', self.folder, '--figma-json', self.folder / 'figma', '--device-json', self.folder / 'device')
        code, report, _ = self.main('compare', *paths, '--figma-png', self.folder / 'png', '--device-png', self.folder / 'png', '--out', self.folder / 'report')
        self.assertEqual((code, report['status'], [row['code'] for row in report['issues']]), (1, 'failed', ['size-drift']))
        self.assertEqual(json.loads((self.folder / 'report').read_text()), report)
        code, entry, _ = self.main('waive', '--workspace', self.folder, '--fingerprint', report['issues'][0]['fingerprint'], '--status', 'approved', '--reason', 'agreed')
        self.assertEqual((code, entry['reason']), (0, 'agreed'))
        code, report, _ = self.main('compare', *paths)
        self.assertEqual((code, report['status'], report['issues'][0]['attribution']), (0, 'passed', 'platform_difference'))
        self.assertEqual(self.main('compare', *paths[:4], '--device-json', self.folder / 'none')[0], 2)
        (self.folder / 'device').write_text('{"nodes": null}')
        code, report, error = self.main('compare', *paths)
        self.assertEqual((code, report['status']), (3, 'unverified'))
        self.assertIn('not observed: view-tree. ', error)

    def test_a_comparison_that_saw_only_a_part_does_not_pass(self):
        pay = {'id': '1:3', 'semantic_id': 'pay', 'bounds': [0, 0, 100, 40]}
        clean, wide = _draw_canvas(39, 84), _draw_canvas(84, 39)

        def compare(design, seen, *pictures):
            return design_device_diff.compare_design_and_device(None, figma_frame={'nodes': design}, device_observation=seen,
                                                                **dict(zip(('figma_png', 'device_png'), pictures)))
        run_lacks = {'unobserved': [{'code': 'touch-effect', 'how': 'Raise wait_sec.'}, {'code': 'view-tree', 'how': ''}]}
        for name, report, expected in (
                ('all of it', compare([pay], {'nodes': [pay]}, clean, clean), []), ('only values were asked', compare([pay], {'nodes': [pay]}), []),
                ('only pictures were asked', compare([], {'nodes': []}, clean, clean), []),
                ('no view tree', compare([pay], {'nodes': None}, clean, clean), ['view-tree']),
                ('another screen', compare([pay], {'nodes': [{**pay, 'semantic_id': 'terms', 'bounds': [0, 700, 300, 800]}]}, clean, clean), ['matching-elements']),
                ('another shape', compare([pay], {'nodes': [pay], 'screen': [844, 390]}, clean, wide), ['viewport-aspect-mismatch']),
                ('a run that lacked something', compare([], {'nodes': [], **run_lacks}, clean, clean), ['touch-effect'])):
            with self.subTest(name):
                self.assertEqual([item['code'] for item in report['unobserved']], expected)
                self.assertEqual(report['status'], 'unverified' if expected else 'passed')
                # A saved report of an earlier version does not name what is missing.
                if name != 'a run that lacked something':
                    old = {**{key: value for key, value in report.items() if key != 'unobserved'}, 'status': 'passed'}
                    self.assertEqual(design_device_diff.apply_verdicts(self.folder, old)['status'], report['status'])

    def test_a_layer_that_was_not_found_leaves_the_comparison_open(self):
        design = [{'id': '1:1', 'type': 'FRAME', 'name': 'Card'}, *(
            {'id': f'1:{n}', 'type': 'TEXT', 'parentId': '1:1', 'characters': f'Row {n}', 'bounds': [0, n * 60, 100, n * 60 + 20]} for n in range(2, 14))]
        seen = [{'index': 0, 'text': 'Row 2', 'bounds': [0, 120, 100, 140]}]

        def compare(*more, nodes=seen):
            return design_device_diff.compare_design_and_device(None, figma_frame={'nodes': [*design[:2], *more]}, device_observation={'nodes': nodes})
        report = compare(*design[2:])
        lack, = report['unobserved']
        self.assertEqual((report['status'], report['matching']['matched_count'], lack['code']), ('unverified', 1, 'design-layers'))
        self.assertIn("11 layers of the design were not found on the device: 'Row 3', 'Row 4'", lack['how'])
        self.assertIn("'Row 12' and 1 more.", lack['how'])
        self.assertEqual(self.signoff(target_diffs=[report])['release_gate'], 'unverified')
        old = {**{key: value for key, value in report.items() if key != 'unobserved'}, 'status': 'passed'}
        self.assertEqual(self.signoff(target_diffs=[old])['release_gate'], 'unverified')

        far = {'bounds': [300, 700, 340, 720]}
        for name, layer, nodes, expected in (
                ('a named layer', {'id': '2:1', 'name': 'id:pay', **far}, seen, 'unverified'), ('a plain box', {'id': '2:1', 'name': 'Shadow', **far}, seen, 'passed'),
                ('a hidden text', {'id': '2:1', 'text': 'Sold out', 'visible': False, **far}, seen, 'passed'),
                ('a text in a hidden box', {'id': '2:1', 'text': 'Sold out', 'parentId': '2:0', **far}, seen, 'passed'),
                ('a text inside another word', {'id': '2:1', 'text': 'Row', **far}, seen, 'unverified'),
                ('a text that a row of the app reads', {'id': '2:1', 'text': '12  EUR', **far}, [*seen, {'index': 1, 'label': 'Total, 12 EUR'}], 'passed')):
            with self.subTest(name):
                self.assertEqual(compare({'id': '2:0', 'type': 'FRAME', 'visible': False}, layer, nodes=nodes)['status'], expected)

    def test_one_picture_alone_leaves_the_comparison_open(self):
        png, pay = _draw_canvas(39, 84), {'id': '1:3', 'index': 0, 'semantic_id': 'pay', 'bounds': [0, 0, 100, 40]}
        sha = blob_store.put_blob(self.folder, png, media_type='image/png')['sha256']

        def compare(frame=(), device=(), workspace=self.folder, **pictures):
            return design_device_diff.compare_design_and_device(
                workspace, figma_frame={'nodes': [pay], **dict(frame)}, device_observation={'nodes': [pay], **dict(device)}, **pictures)
        named = {'screenshot_sha256': sha}
        for name, report, option in (
                ('only the design', compare(figma_png=png), '--device-png'), ('only the device', compare(device_png=png), '--figma-png'),
                ('only the design, by name', compare(named), '--device-png'), ('a name without a workspace', compare(named, named, None), '--figma-png and --device-png')):
            with self.subTest(name):
                lack, = report['unobserved']
                self.assertEqual((report['status'], lack['code']), ('unverified', 'picture'))
                self.assertIn(f'because {option} is missing', lack['how'])
        # A run on a device always names its picture. Alone, it does not ask for a comparison of the pictures.
        for report in (compare(named, named), compare(device=named)):
            self.assertEqual((report['status'], report['unobserved']), ('passed', []))
        old = {**{key: value for key, value in compare(figma_png=png).items() if key != 'unobserved'}, 'status': 'passed'}
        self.assertEqual(design_device_diff.apply_verdicts(self.folder, old)['status'], 'unverified')

    def test_values_that_the_device_does_not_give_leave_the_comparison_open(self):
        png = _draw_canvas(39, 84)
        for style, computed, pictures, expected in (({'fontSize': 16}, None, {}, ['style-values']), ({'fontSize': 16}, {'font_size_px': 16}, {}, []), ({}, None, {}, []),
                                                    ({'fontSize': 16}, None, {'figma_png': png, 'device_png': png}, [])):
            with self.subTest(style=style, computed=computed, pictures=bool(pictures)):
                report = design_device_diff.compare_design_and_device(
                    None, figma_frame={'nodes': [{'id': '1:3', 'text': 'Pay', **style}]},
                    device_observation={'nodes': [{'index': 0, 'text': 'Pay', 'computed_style': computed}]}, **pictures)
                self.assertEqual([item['code'] for item in report['unobserved']], expected)

    def test_an_approval_of_an_earlier_version_is_judged_again(self):
        passed, open_ = {'tree_observed': True}, {'tree_observed': False}
        for targets, gate, code in (([passed], 'approved', 0), ([passed, open_], 'unverified', 3), ([passed, {**passed, 'counts': {'fix-required': 1}}], 'blocked', 1)):
            with self.subTest(gate), patch.object(design_device_diff, '_release_gate', return_value='approved'):
                receipt = self.signoff(target_diffs=targets)
            self.assertEqual(receipt['release_gate'], 'approved')
            (self.folder / 'receipt.json').write_text(json.dumps(receipt))
            answer_code, answer, _ = self.main('verify-signoff', '--workspace', self.folder, '--receipt', self.folder / 'receipt.json')
            self.assertEqual((answer_code, answer['verified'], answer['release_gate']), (code, True, gate))

    def test_one_target_without_evidence_leaves_the_sign_off_open(self):
        seen = {'tree_observed': True}
        for targets, gate, code in (([seen], 'approved', 0), ([seen, {'tree_observed': False}], 'unverified', 3),
                                    ([{'tree_observed': False}, {**seen, 'counts': {'fix-required': 1}}], 'blocked', 1)):
            with self.subTest(gate):
                receipt = self.signoff(target_diffs=targets)
                (self.folder / 'receipt.json').write_text(json.dumps(receipt))
                self.assertEqual((receipt['release_gate'], self.main('verify-signoff', '--workspace', self.folder, '--receipt', self.folder / 'receipt.json')[0]), (gate, code))

    def test_a_verdict_counts_only_for_its_frame(self):
        clean, red = _draw_canvas(39, 84), _draw_canvas(39, 84, rects=[((4, 4, 30, 30), (220, 38, 38, 255))])

        def compare(frame):
            return design_device_diff.compare_design_and_device(
                self.folder, figma_frame={'id': frame, 'width': 390, 'height': 844, 'nodes': []}, device_observation={'nodes': []},
                figma_png=clean, device_png=red)
        login, pay = compare('1:1'), compare('2:2')
        self.assertEqual([row['code'] for row in login['issues']], ['visual-regression'])
        design_device_diff.record_verdict(self.folder, fingerprint=login['issues'][0]['fingerprint'], status='approved')
        self.assertEqual((compare('1:1')['status'], compare('2:2')['status']), ('passed', 'failed'))
        self.assertEqual(design_device_diff.apply_verdicts(self.folder, pay)['status'], 'failed')
        # Verdicts of an earlier release do not name a frame: an approval is asked again, a refusal stays.
        large = {'axis': {'font_scale': 1.3}, 'nodes': [{'index': 0, 'semantic_id': 'pay', 'bounds': [0, 0, 9, 90]}]}
        frame = {'id': '3:3', 'nodes': [{'semantic_id': 'pay', 'bounds': [0, 0, 9, 9]}]}
        old = design_device_diff.issue_fingerprint('tokens-style', 'size-drift', 'ios', 'pay', large['axis'])
        for status, verdict in (('approved', 'platform-variance'), ('fix-required', 'fix-required')):
            design_device_diff.record_verdict(self.folder, fingerprint=old, status=status)
            row, = design_device_diff.compare_design_and_device(self.folder, figma_frame=frame, device_observation=large)['issues']
            self.assertEqual((row['verdict'], row['verdict_source']), (verdict, 'variance-policy' if status == 'approved' else 'reviewer-waiver'))

    def test_oldest_verdicts_are_dropped(self):
        limits = {**design_device_diff._diff_limits(), 'maxVerdictsRetained': 2}
        with patch.object(design_device_diff, '_diff_limits', return_value=limits):
            for name in ('a', 'b', 'c'):
                design_device_diff.record_verdict(self.folder, fingerprint=name, status='approved')
            self.assertEqual(set(design_device_diff.load_verdicts(self.folder)), {'b', 'c'})
        for fingerprint, status, message in ((' ', 'approved', 'must be non-empty'), ('a', 'fine', 'Unsupported verdict status: fine')):
            with self.assertRaisesRegex(ValueError, message):
                design_device_diff.record_verdict(self.folder, fingerprint=fingerprint, status=status)

    def test_a_saved_verdict_file_can_be_read_again(self):
        limits = {**design_device_diff._diff_limits(), 'maxStudioBodyBytes': 512}
        with patch.object(design_device_diff, '_diff_limits', return_value=limits):
            for n in range(12):
                design_device_diff.record_verdict(self.folder, fingerprint=f'issue-{n}', status='approved', reason='글꼴 차이')
                kept = design_device_diff.load_verdicts(self.folder)
                self.assertIn(f'issue-{n}', kept)
            self.assertEqual(list(kept)[0], 'issue-11')
            self.assertGreater(len(kept), 5)
            with self.assertRaisesRegex(ValueError, 'reason of this verdict is too long'):
                design_device_diff.record_verdict(self.folder, fingerprint='long', status='approved', reason='x' * 2048)
            self.assertEqual(design_device_diff.load_verdicts(self.folder), kept)

    def test_verdicts_given_at_the_same_time_are_all_kept(self):
        names = [f'issue-{n}' for n in range(8)]
        start, load = threading.Barrier(len(names)), design_device_diff.load_verdicts

        def slow_load(workspace):
            found = load(workspace)
            time.sleep(0.02)
            return found

        def record(name):
            start.wait(5)
            design_device_diff.record_verdict(self.folder, fingerprint=name, status='approved')
        with patch.object(design_device_diff, 'load_verdicts', slow_load), ThreadPoolExecutor(len(names)) as pool:
            list(pool.map(record, names))
        self.assertEqual(set(load(self.folder)), set(names))

    def test_receipt_is_bound_to_its_design_and_workspace(self):
        for key in ('figma_file_key', 'figma_page_id', 'figma_revision', 'graph_sha256', 'target_diffs'):
            with self.subTest(key), self.assertRaisesRegex(ValueError, 'Sign-off requires'):
                self.signoff(**{key: ''})
        receipt = self.signoff()
        path = self.folder / 'receipt.json'
        path.write_text(json.dumps(receipt))
        verify = ('verify-signoff', '--workspace', self.folder, '--receipt', path)
        code, answer, _ = self.main(*verify, '--expected-revision', 'r1', '--expected-graph-sha256', 'g1')
        self.assertEqual((code, answer['verified'], answer['release_gate']), (0, True, 'approved'))
        for options, message in ((('--expected-revision', 'r2'), 'Figma revision mismatch'), (('--expected-graph-sha256', 'g2'), 'graph digest mismatch')):
            code, _, error = self.main(*verify, *options)
            self.assertEqual(code, 2)
            self.assertIn(message, error)
        # Setting up the control server later must not void the receipt.
        endpoint = self.folder / 'control.json'
        endpoint.write_text(json.dumps({'schema': local_endpoint.CONTROL_SCHEMA, 'port': 45123, 'token': '0a' * 32}))
        endpoint.chmod(0o600)
        self.assertIsNotNone(local_endpoint.read_endpoint(self.folder))
        self.assertEqual(self.main(*verify)[0], 0)
        self.assertNotEqual(self.signoff()['signature_hmac_sha256'], receipt['signature_hmac_sha256'])
        self.assertTrue(design_device_diff.verify_signoff(self.folder, self.signoff())['verified'])
        endpoint.unlink()
        key = self.folder / '.control/signoff.key'
        for change, message in ((lambda: key.write_text('00' * 32), 'HMAC signature invalid'),
                                (lambda: (key.rename(self.folder / 'moved'), key.symlink_to(self.folder / 'moved')), 'Refusing symlink signoff key'),
                                (lambda: (self.folder / 'moved').unlink(), 'Refusing symlink signoff key'),
                                (lambda: path.write_text('{}'), 'Invalid release sign-off receipt schema')):
            change()
            code, _, error = self.main(*verify)
            self.assertEqual(code, 2)
            self.assertIn(message, error)


if __name__ == '__main__':
    unittest.main()
