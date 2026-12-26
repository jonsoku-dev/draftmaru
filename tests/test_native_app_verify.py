"""Unit and end-to-end mocked tests for generic native iOS/Android app verification."""
import errno
import io
import json
import os
from pathlib import Path
import plistlib
import random
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))

import figma_feature
import native_app_tree
import native_app_verify
import platform_fakes as fakes
import platform_setup


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack('>I', len(payload)) + tag + payload + struct.pack('>I', crc)


def make_png(width: int = 1080, height: int = 2400) -> bytes:
    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    raw_scanlines = b'\x00' + (b'\xff\xff\xff' * min(width, 4))
    compressed = zlib.compress(raw_scanlines)
    return b'\x89PNG\r\n\x1a\n' + _png_chunk(b'IHDR', ihdr) + _png_chunk(b'IDAT', compressed) + _png_chunk(b'IEND', b'')


def reply(stdout: str | bytes = '', stderr: str | bytes = '', code: int = 0):
    return subprocess.CompletedProcess([], code, stdout, stderr)


ANDROID_SAMPLE_XML = """noise before xml
<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" package="com.android.systemui" class="android.widget.FrameLayout" bounds="[0,0][1080,80]">
    <node index="0" package="com.android.systemui" text="12:00" class="android.widget.TextView" bounds="[20,10][120,60]" />
  </node>
  <node index="1" package="com.example.shop" resource-id="com.example.shop:id/root" class="android.widget.LinearLayout" bounds="[0,80][1080,2400]">
    <node index="0" package="com.example.shop" resource-id="com.example.shop:id/header" text="주문 확인" class="android.widget.TextView" bounds="[48,120][400,200]" />
    <node index="1" package="com.example.shop" resource-id="com.example.shop:id/btn_next" text="다음 단계" content-desc="다음으로" clickable="true" class="android.widget.Button" bounds="[100,500][300,600]" />
  </node>
</hierarchy>
trailing noise
""".encode('utf-8')


class NativeAppTreeTests(unittest.TestCase):
    def test_validate_png_accepts_valid_and_rejects_corrupted_images(self):
        valid = make_png(390, 844)
        self.assertEqual(native_app_tree.validate_png(valid), (390, 844))
        for bad in (
            b'not-a-png',
            valid[:-4],
            valid[:25] + b'\xff' + valid[26:],
            b'\x89PNG\r\n\x1a\n' + _png_chunk(b'IHDR', struct.pack('>IIBBBBB', 10, 10, 8, 2, 0, 0, 0)) + _png_chunk(b'IEND', b''),
        ):
            with self.assertRaises(ValueError):
                native_app_tree.validate_png(bad)

    def test_parse_android_hierarchy_scopes_package_handles_noise_and_rejects_unsafe_xml(self):
        nodes = native_app_tree.parse_android_hierarchy(ANDROID_SAMPLE_XML, 'com.example.shop')
        self.assertEqual(len(nodes), 3)
        self.assertTrue(all('12:00' not in node['text'] for node in nodes))
        self.assertEqual(nodes[1]['text'], '주문 확인')
        self.assertEqual(nodes[1]['parent_bounds'], [0, 80, 1080, 2400])
        self.assertTrue(nodes[1]['is_leaf_text'])
        self.assertTrue(nodes[2]['clickable'])

        xxe = b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><hierarchy></hierarchy>'
        with self.assertRaisesRegex(ValueError, 'Unsafe XML'):
            native_app_tree.parse_android_hierarchy(xxe, 'com.example.shop')

    def test_normalize_ios_tree_accepts_frame_or_bounds_and_flags(self):
        nodes = native_app_tree.normalize_ios_tree([
            {'identifier': 'titleLabel', 'value': '확인...', 'elementType': 'StaticText',
             'frame': {'x': 16, 'y': 40, 'width': 200, 'height': 30}, 'hittable': False},
            {'id': 'payBtn', 'text': '결제', 'bounds': [20, 700, 370, 750], 'clickable': True},
        ])
        self.assertEqual(nodes[0]['bounds'], [16, 40, 216, 70])
        self.assertTrue(nodes[0]['truncated'])
        self.assertEqual(nodes[1]['id'], 'payBtn')
        self.assertTrue(nodes[1]['clickable'])

    def test_find_target_node_resolves_short_id_occurrence_and_errors(self):
        nodes = native_app_tree.parse_android_hierarchy(ANDROID_SAMPLE_XML, 'com.example.shop')
        target = native_app_tree.find_target_node(nodes, {'id': 'btn_next'})
        self.assertEqual(target['bounds'], [100, 500, 300, 600])

        dup = [
            {**nodes[1], 'index': 0, 'text': '선택', 'id': 'item'},
            {**nodes[2], 'index': 1, 'text': '선택', 'id': 'item'},
        ]
        with self.assertRaisesRegex(ValueError, 'Ambiguous'):
            native_app_tree.find_target_node(dup, {'text': '선택'})
        for place, index in ((0, 0), (1, 1), (-1, 1), (-2, 0)):
            self.assertEqual(native_app_tree.find_target_node(dup, {'text': '선택', 'occurrence': place})['index'], index)
        with self.assertRaisesRegex(ValueError, 'not found'):
            native_app_tree.find_target_node(dup, {'id': 'missing'})

    def test_evaluate_step_detects_all_layout_and_assertion_failures(self):
        screen = (400, 800)
        parent = [0, 0, 400, 800]
        bad_nodes = [
            {'index': 0, 'id': 'card', 'text': '', 'label': '', 'class_name': 'Box',
             'bounds': [20, 20, 200, 120], 'parent_bounds': parent, 'clickable': False,
             'enabled': True, 'visible': True, 'clipped': False, 'truncated': False, 'is_leaf_text': False},
            {'index': 1, 'id': 'badge', 'text': 'NEW', 'label': '', 'class_name': 'Text',
             'bounds': [24, 24, 80, 50], 'parent_bounds': [20, 20, 200, 120], 'clickable': False,
             'enabled': True, 'visible': True, 'clipped': False, 'truncated': False, 'is_leaf_text': True},
            {'index': 2, 'id': 'title', 'text': '길어서 잘린 제목…', 'label': '', 'class_name': 'Text',
             'bounds': [10, 200, 350, 240], 'parent_bounds': [20, 190, 300, 250], 'clickable': False,
             'enabled': True, 'visible': True, 'clipped': False, 'truncated': True, 'is_leaf_text': True},
            {'index': 3, 'id': 'sub', 'text': '겹치는 문구', 'label': '', 'class_name': 'Text',
             'bounds': [50, 210, 220, 245], 'parent_bounds': [20, 190, 300, 250], 'clickable': False,
             'enabled': True, 'visible': True, 'clipped': False, 'truncated': False, 'is_leaf_text': True},
            {'index': 4, 'id': 'zero', 'text': '0폭', 'label': '', 'class_name': 'Text',
             'bounds': [10, 300, 10, 320], 'parent_bounds': parent, 'clickable': False,
             'enabled': True, 'visible': True, 'clipped': False, 'truncated': False, 'is_leaf_text': True},
            {'index': 5, 'id': 'wide', 'text': '화면밖', 'label': '', 'class_name': 'Text',
             'bounds': [350, 400, 440, 430], 'parent_bounds': parent, 'clickable': False,
             'enabled': True, 'visible': True, 'clipped': False, 'truncated': False, 'is_leaf_text': True},
            {'index': 6, 'id': 'bad_copy', 'text': '오류 발생', 'label': '', 'class_name': 'Text',
             'bounds': [10, 500, 120, 530], 'parent_bounds': parent, 'clickable': False,
             'enabled': True, 'visible': True, 'clipped': False, 'truncated': False, 'is_leaf_text': True},
        ]
        result = native_app_tree.evaluate_step(bad_nodes, screen, {
            'checks': {'expect_text': ['결제 완료'], 'expect_id': ['pay_btn'], 'forbid_text': ['오류']},
        })
        self.assertEqual(result['tree_status'], 'observed')
        self.assertEqual(
            result['failures'],
            ['clipped', 'forbidden-text:오류', 'missing-id:pay_btn', 'missing-text:결제 완료', 'offscreen', 'overlap', 'zero-area'],
        )

        # Nested text inside its parent container box is not flagged as sibling overlap.
        clean_nodes = [
            {'index': 0, 'id': 'outer', 'text': '카드 제목', 'label': '', 'class_name': 'Text',
             'bounds': [20, 20, 300, 120], 'parent_bounds': parent, 'clickable': False,
             'enabled': True, 'visible': True, 'clipped': False, 'truncated': False, 'is_leaf_text': True},
            {'index': 1, 'id': 'inner', 'text': '뱃지', 'label': '', 'class_name': 'Text',
             'bounds': [250, 30, 290, 55], 'parent_bounds': [20, 20, 300, 120], 'clickable': False,
             'enabled': True, 'visible': True, 'clipped': False, 'truncated': False, 'is_leaf_text': True},
        ]
        clean = native_app_tree.evaluate_step(clean_nodes, screen, {'checks': {'expect_text': ['카드 제목']}})
        self.assertEqual(clean['failures'], [])

    def test_damaged_device_answers_are_refused(self):
        header = b'\x89PNG\r\n\x1a\n'
        ihdr = _png_chunk(b'IHDR', struct.pack('>IIBBBBB', 0, 10, 8, 2, 0, 0, 0))
        for message, raw in (('Missing PNG header', header + _png_chunk(b'IDAT', b'x' * 13)), ('Invalid PNG screen dimensions', header + ihdr), ('Truncated PNG chunk', make_png(10, 10)[:33] + b'\xff' * 12)):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                native_app_tree.validate_png(raw)
        for message, raw, package in (('must be bytes', '<hierarchy/>', 'a'), ('exceeds size limit', b' ' * (native_app_tree.MAX_XML_BYTES + 1), 'a'), ('package name required', b'<hierarchy></hierarchy>', ''),
                                      ('hierarchy unavailable', b'ERROR: could not get idle state.', 'a'), ('Invalid Android hierarchy XML', b'<hierarchy><node></hierarchy>', 'a')):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                native_app_tree.parse_android_hierarchy(raw, package)
        no_place = native_app_tree.parse_android_hierarchy(b'<hierarchy><node package="a" text="x" /><node package="a" text="y" bounds="[1,2]" /></hierarchy>', 'a')
        self.assertFalse(any(node.get('bounds') and node['bounds'][2:] > [0, 0] for node in no_place))
        for message, rows in (('list of nodes', {}), ('exceeds node limit', [{}] * (native_app_tree.MAX_TREE_NODES + 1)), ('must be an object', ['x']), ('requires numeric bounds', [{'frame': {'x': 1}}]), ('requires numeric bounds', [{'bounds': [1, 2]}])):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                native_app_tree.normalize_ios_tree(rows)

    def test_a_target_is_chosen_by_its_label_or_part_of_its_text(self):
        nodes = native_app_tree.normalize_ios_tree([{'id': 'pay', 'text': 'Pay now', 'label': 'Confirm payment', 'role': 'button', 'bounds': [0, 0, 100, 50]}, {'id': 'later', 'text': 'Later', 'label': 'Skip', 'bounds': [0, 60, 100, 110]}])
        self.assertEqual(nodes[0]['role'], 'button')
        for selector, found in (({'label': 'Skip'}, 'later'), ({'text_contains': 'payment'}, 'pay'), ({'id': 'pay', 'text': 'Pay now'}, 'pay')):
            self.assertEqual(native_app_tree.find_target_node(nodes, selector)['id'], found)
        for message, selector in (('at least one matching key', {'color': 'red'}), ('must be an integer', {'id': 'pay', 'occurrence': '1'}), ('not found', {'id': 'pay', 'occurrence': -4}), ('not found', {'id': 'pay', 'occurrence': 4}), ('not found', {'id': 'pay', 'text': 'Later'})):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                native_app_tree.find_target_node(nodes, selector)

    def test_named_exceptions_and_the_keyboard_height_decide_the_layout_findings(self):
        nodes = native_app_tree.normalize_ios_tree([
            {'id': 'tiny', 'text': 'x', 'clickable': True, 'bounds': [10, 60, 30, 80]}, {'id': 'off', 'text': 'Off', 'clickable': True, 'enabled': False, 'bounds': [10, 90, 30, 110]},
            {'id': 'send', 'text': 'Send', 'clickable': True, 'bounds': [10, 700, 200, 760]}, {'id': '', 'text': '', 'bounds': [0, 0, 400, 20]}, {'id': 'banner', 'text': 'Banner', 'bounds': [0, 0, 400, 30]}])

        def failures(checks, **step):
            return native_app_tree.evaluate_step(nodes, (400, 800), {**step, 'checks': checks})['failures']
        self.assertEqual(failures({'check_touch_targets': True}), ['small-touch-target'])
        self.assertEqual(failures({'check_touch_targets': True, 'allow_small_targets': ['tiny']}), [])
        self.assertEqual(failures({'check_keyboard_occlusion': True, 'keyboard_height_px': 300}), ['keyboard-occlusion'])
        self.assertEqual(failures({'check_keyboard_occlusion': True, 'keyboard_height_px': 0}), [])
        self.assertEqual(failures({'check_safe_area': True}, safe_area_insets={'top': 44}), ['safe-area-violation'])
        self.assertEqual(failures({'check_safe_area': True, 'allow_unsafe_area': ['banner']}, safe_area_insets={'top': 44}), [])
        for message, size, step in (('Screen dimensions', (0, 800), {}), ('Device density', (400, 800), {'density': 0, 'checks': {'check_touch_targets': True}}), ('Tolerance', (400, 800), {'checks': {'check_touch_targets': True, 'min_touch_target_pt': -1}})):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                native_app_tree.evaluate_step(nodes, size, step)

    def test_evaluate_step_treats_unobserved_tree_honestly(self):
        with_assert = native_app_tree.evaluate_step(None, (390, 844), {'checks': {'expect_text': ['홈']}})
        self.assertEqual(with_assert['tree_status'], 'unobserved')
        self.assertEqual(with_assert['failures'], ['tree-unobserved'])

        shot_only = native_app_tree.evaluate_step(None, (390, 844), {'checks': {}})
        self.assertEqual(shot_only['tree_status'], 'unobserved')
        self.assertEqual(shot_only['failures'], [])
        self.assertEqual(shot_only['warnings'], ['tree-unobserved'])
        rows = native_app_tree.normalize_ios_tree([{'text': 'Pay', 'bounds': [0, 0, 99, 99]}])
        for nodes, checks, step, expected in (
                (None, {}, {}, ['view-tree']), ([], {}, {}, ['view-tree']), (rows, {}, {}, []),
                # A step that opts out of the tree cannot ask for a check of the content.
                (None, {'require_tree': False}, {}, []), (None, {'require_tree': False, 'check_overlap': True}, {}, ['view-tree']),
                (rows, {'check_keyboard_occlusion': True}, {}, ['keyboard']), (rows, {'check_keyboard_occlusion': True}, {'keyboard_bounds': None}, []),
                (rows, {'check_keyboard_occlusion': True, 'keyboard_height_px': 0}, {}, []),
                (rows, {'check_safe_area': True}, {}, ['safe-area']), (rows, {'check_safe_area': True}, {'safe_area_insets': {'top': 0}}, []),
                (rows, {'check_touch_targets': True}, {'density': None}, ['density']),
                (rows * native_app_tree.MAX_TREE_NODES, {'check_overlap': False}, {}, ['whole-tree'])):
            with self.subTest(checks=checks, step=step, expected=expected):
                found = native_app_tree.evaluate_step(nodes, (390, 844), {**step, 'checks': checks})
                self.assertEqual((found['failures'], [item['code'] for item in found['unobserved']]), ([], expected))
                self.assertEqual(native_app_tree.verdict([found]), 'unverified' if expected else 'passed')

    def test_parse_android_hierarchy_handles_deep_nesting_and_nested_text_leaves(self):
        depth = 1200
        parts = ['<hierarchy rotation="0">']
        for i in range(depth):
            text = 'Deep leaf' if i == depth - 1 else ''
            parts.append(f'<node package="com.example.shop" text="{text}" bounds="[0,0][1080,2400]">')
        parts.extend(['</node>'] * depth)
        parts.append('</hierarchy>')
        nodes = native_app_tree.parse_android_hierarchy(''.join(parts).encode('utf-8'), 'com.example.shop')
        self.assertEqual(len(nodes), depth)
        self.assertFalse(nodes[0]['is_leaf_text'])
        self.assertEqual(nodes[1]['parent_bounds'], [0, 0, 1080, 2400])
        self.assertTrue(nodes[-1]['is_leaf_text'])

        nested_xml = (
            b'<hierarchy rotation="0">'
            b'<node package="com.example.shop" text="Outer" bounds="[0,0][1080,2400]">'
            b'<wrapper><node package="com.example.shop" text="Inner" bounds="[10,10][200,50]" /></wrapper>'
            b'</node></hierarchy>'
        )
        nested = native_app_tree.parse_android_hierarchy(nested_xml, 'com.example.shop')
        self.assertEqual(len(nested), 2)
        self.assertFalse(nested[0]['is_leaf_text'])
        self.assertTrue(nested[1]['is_leaf_text'])
        self.assertEqual(nested[1]['parent_bounds'], [0, 0, 1080, 2400])

    def test_evaluate_step_sweepline_matches_bruteforce_and_caps_issues(self):
        rng = random.Random(20261217)
        parent_a = [0, 0, 500, 1000]
        parent_b = [50, 50, 450, 950]
        sample_nodes = []
        for idx in range(90):
            x = rng.randint(0, 400)
            y = rng.randint(0, 900)
            w = rng.randint(10, 120)
            h = rng.randint(10, 60)
            pb = parent_a if idx % 3 else parent_b
            sample_nodes.append({
                'index': idx,
                'id': f'n_{idx}',
                'text': f'Label {idx}',
                'label': '',
                'class_name': 'TextView',
                'bounds': [x, y, x + w, y + h],
                'parent_bounds': pb,
                'clickable': False,
                'enabled': True,
                'visible': True,
                'clipped': False,
                'truncated': False,
                'is_leaf_text': True,
            })

        def brute_overlaps(nodes, tol=2):
            pairs = []
            for i, first in enumerate(nodes):
                ax1, ay1, ax2, ay2 = first['bounds']
                for second in nodes[i + 1:]:
                    bx1, by1, bx2, by2 = second['bounds']
                    if min(ax2, bx2) - max(ax1, bx1) <= tol or min(ay2, by2) - max(ay1, by1) <= tol:
                        continue
                    diff_parent = first.get('parent_bounds') != second.get('parent_bounds')
                    box_a = first['bounds']
                    box_b = second['bounds']
                    a_in_b = box_b[0] <= box_a[0] and box_b[1] <= box_a[1] and box_b[2] >= box_a[2] and box_b[3] >= box_a[3]
                    b_in_a = box_a[0] <= box_b[0] and box_a[1] <= box_b[1] and box_a[2] >= box_b[2] and box_a[3] >= box_b[3]
                    if (a_in_b or b_in_a) and diff_parent:
                        continue
                    pairs.append((first['index'], second['index']))
            return pairs

        oracle_pairs = brute_overlaps(sample_nodes)
        self.assertGreater(len(oracle_pairs), 10)
        self.assertLess(len(oracle_pairs), native_app_tree.MAX_STEP_ISSUES)
        ev = native_app_tree.evaluate_step(sample_nodes, (600, 1200), {
            'checks': {'check_offscreen': False, 'check_clipping': False},
        })
        got_pairs = [(row['first_index'], row['second_index']) for row in ev['issues'] if row['code'] == 'overlap']
        self.assertEqual(got_pairs, oracle_pairs)

        non_overlapping = [{
            'index': i, 'id': f'r_{i}', 'text': f'Row {i}', 'label': '', 'class_name': 'TextView',
            'bounds': [16, i * 40, 1000, i * 40 + 30], 'parent_bounds': [0, 0, 1080, 160000],
            'clickable': False, 'enabled': True, 'visible': True, 'clipped': False, 'truncated': False, 'is_leaf_text': True,
        } for i in range(4000)]
        clean = native_app_tree.evaluate_step(non_overlapping, (1080, 160000), {})
        self.assertEqual(clean['failures'], [])
        self.assertEqual(len(clean['issues']), 0)

        dense_overlap = [{
            'index': i, 'id': f'd_{i}', 'text': f'Dense {i}', 'label': '', 'class_name': 'TextView',
            'bounds': [10, 10 + (i % 10), 400, 50 + (i % 10)], 'parent_bounds': [0, 0, 1080, 2400],
            'clickable': False, 'enabled': True, 'visible': True, 'clipped': False, 'truncated': False, 'is_leaf_text': True,
        } for i in range(4000)]
        capped = native_app_tree.evaluate_step(dense_overlap, (1080, 2400), {})
        self.assertEqual(capped['failures'], ['overlap'])
        self.assertLessEqual(len(capped['issues']), native_app_tree.MAX_STEP_ISSUES)


class NativeAppSpecValidationTests(unittest.TestCase):
    def test_rejects_bad_inputs_symlinks_and_unsupported_direct_ios_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target_apk = root / 'real.apk'
            target_apk.write_bytes(b'apk-bytes')
            link_apk = root / 'link.apk'
            os.symlink(target_apk, link_apk)

            base_android = {
                'schema': native_app_verify.SPEC_SCHEMA,
                'id': 'shop-app',
                'title': '쇼핑 앱 검수',
                'platform': 'android',
                'app': {'package': 'com.example.shop', 'activity': '.MainActivity', 'apk': 'real.apk', 'install': True},
                'steps': [{'name': '실행', 'action': 'launch'}],
            }
            validated = native_app_verify.validate_spec(base_android, root)
            self.assertEqual(validated['app']['package'], 'com.example.shop')

            for bad_patch in (
                {'schema': 'draftmaru-wrong-v1'},
                {'id': 'Bad_ID'},
                {'steps': [{'name': '탭먼저', 'action': 'tap', 'coords': [10, 10]}]},
                {'app': {'package': 'invalid', 'activity': '.MainActivity'}},
                {'app': {'package': 'com.example.shop', 'activity': 'bad/act'}},
                {'app': {'package': 'com.example.shop', 'activity': '.MainActivity', 'apk': 'link.apk'}},
                {'steps': [{'name': '실행', 'action': 'launch'}, {'name': '링크', 'action': 'open_url', 'url': 'javascript:alert(1)'}]},
            ):
                candidate = {**base_android, **bad_patch}
                with self.assertRaises(ValueError):
                    native_app_verify.validate_spec(candidate, root)

            ios_app = root / 'Demo.app'
            ios_app.mkdir()
            (ios_app / 'Info.plist').write_bytes(plistlib.dumps({
                'CFBundleIdentifier': 'com.example.demo',
                'CFBundleExecutable': 'Demo',
            }))
            (ios_app / 'Demo').write_bytes(b'macho-bin')
            bad_ios_tap = {
                'schema': native_app_verify.SPEC_SCHEMA,
                'id': 'demo-ios',
                'title': 'iOS 검수',
                'platform': 'ios',
                'app': {'bundle_id': 'com.example.demo', 'app_path': 'Demo.app'},
                'steps': [
                    {'name': '실행', 'action': 'launch'},
                    {'name': '직접탭', 'action': 'tap', 'coords': [100, 200]},
                ],
            }
            with self.assertRaisesRegex(ValueError, 'xctest'):
                native_app_verify.validate_spec(bad_ios_tap, root)


class NativeAppExecutionAndReportTests(unittest.TestCase):
    def _write_json(self, path: Path, data: dict) -> Path:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        return path

    def test_approval_gate_blocks_execution_without_matching_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apk = root / 'app.apk'
            apk.write_bytes(b'dummy-apk-v1')
            spec_path = self._write_json(root / 'spec.json', {
                'schema': native_app_verify.SPEC_SCHEMA,
                'id': 'dry-run-test',
                'title': '승인 전 드라이런',
                'platform': 'android',
                'app': {'package': 'com.example.shop', 'activity': '.MainActivity', 'apk': 'app.apk', 'install': True},
                'steps': [{'name': '첫 화면', 'action': 'launch'}],
            })
            readiness = {'state': 'ready', 'device': 'Draftmaru-AVD', 'serial': 'emulator-5558',
                         'port': 5138, 'adb': '/sdk/adb', 'display': 'responsive'}

            def adb_side_effect(*args, **kwargs):
                if args[:3] == ('shell', 'getprop', 'ro.boot.qemu.avd_name'):
                    return b'Draftmaru-AVD\n'
                if args[:3] == ('shell', 'getprop', 'ro.build.version.sdk'):
                    return b'34\n'
                raise AssertionError(f'Unexpected device command during dry-run: {args}')

            with patch.object(platform_setup, 'inspect', return_value=readiness), \
                    patch.object(native_app_verify, '_adb', side_effect=adb_side_effect):
                code, dry = native_app_verify.run_spec(spec_path)
                self.assertEqual(code, 0)
                self.assertEqual(dry['status'], 'approval-required')
                self.assertEqual(len(dry['approve']), 64)

                with self.assertRaisesRegex(ValueError, 'Review the current app spec'):
                    native_app_verify.run_spec(spec_path, approve='0' * 64, out=root / 'out')
                self.assertFalse((root / 'out').exists())

    def test_end_to_end_mocked_android_run_verify_and_report_tamper_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apk = root / 'shop.apk'
            apk_bytes = b'fake-android-apk-payload'
            apk.write_bytes(apk_bytes)
            spec_path = self._write_json(root / 'spec.json', {
                'schema': native_app_verify.SPEC_SCHEMA,
                'id': 'shop-android',
                'title': '쇼핑 앱 <script>alert(1)</script>',
                'platform': 'android',
                'app': {'package': 'com.example.shop', 'activity': '.MainActivity', 'apk': 'shop.apk', 'install': True},
                'steps': [
                    {'name': '런치 <홈>', 'action': 'launch', 'checks': {'expect_text': ['주문 확인'], 'expect_id': ['btn_next']}},
                    {'name': '버튼 탭', 'action': 'tap', 'target': {'id': 'btn_next'}},
                    {'name': '검색 입력', 'action': 'input_text', 'text': 'hello world'},
                    {'name': '딥링크 이동', 'action': 'open_url', 'url': 'myapp://order?id=7&mode=edit'},
                    {'name': '뒤로가기', 'action': 'back', 'checks': {'expect_text': ['주문 확인']}},
                ],
            })
            readiness = {'state': 'ready', 'device': 'Draftmaru-AVD', 'serial': 'emulator-5558',
                         'port': 5138, 'adb': '/sdk/adb', 'display': 'responsive'}
            png = make_png(1080, 2400)
            calls = []
            font_scale_history = []
            installed = {'done': False}

            def fake_adb(*args, **kwargs):
                calls.append(args)
                if args[:3] == ('shell', 'getprop', 'ro.boot.qemu.avd_name'):
                    return b'Draftmaru-AVD\n'
                if args[:3] == ('shell', 'getprop', 'ro.build.version.sdk'):
                    return b'34\n'
                if args[0] == 'install':
                    installed['done'] = True
                    return b'Success\n'
                if args[:3] == ('shell', 'pm', 'path'):
                    self.assertTrue(installed['done'])
                    return b'package:/data/app/com.example.shop-1/base.apk\n'
                if args[:2] == ('exec-out', 'cat'):
                    return apk_bytes
                if args[:4] == ('shell', 'settings', 'get', 'system'):
                    return b'1.0\n'
                if args[:4] == ('shell', 'settings', 'put', 'system'):
                    font_scale_history.append(args[5])
                    return b''
                if args == ('exec-out', 'uiautomator', 'dump', '/dev/tty'):
                    taps = sum(call[:2] == ('shell', 'input') for call in calls)
                    return ANDROID_SAMPLE_XML.replace('다음 단계'.encode(), f'다음 단계 {taps}'.encode())
                if args == ('exec-out', 'screencap', '-p'):
                    return png
                return b''

            with patch.object(platform_setup, 'inspect', return_value=readiness), \
                    patch.object(platform_setup, 'android_environment', return_value={
                        'ANDROID_HOME': '/sdk', 'ANDROID_ADB_SERVER_PORT': '5138',
                        'DRAFTMARU_ANDROID_SERIAL': 'emulator-5558', 'PATH': '/usr/bin',
                    }), \
                    patch('platform_target.remember'), \
                    patch.object(native_app_verify, '_adb', side_effect=fake_adb):
                _, dry = native_app_verify.run_spec(spec_path, large_override=True)
                out_dir = root / 'run-out'
                code, res = native_app_verify.run_spec(spec_path, approve=dry['approve'], out=out_dir, large_override=True)
                self.assertEqual(code, 0)
                self.assertEqual(res['status'], 'passed')
                self.assertEqual(res['steps'], 5)

            # Font scale switched to 1.3 and restored cleanly to 1.0 in finally.
            self.assertEqual(font_scale_history, ['1.3', '1.0'])
            # Selector center tap hit (200, 550); space encoded cleanly; URL quoted safely.
            self.assertIn(('shell', 'input', 'tap', '200', '550'), calls)
            self.assertIn(('shell', 'input', 'text', 'hello%sworld'), calls)
            self.assertTrue(any(c[:5] == ('shell', 'am', 'start', '-W', '-a') and "'myapp://order?id=7&mode=edit'" in c for c in calls))

            report_html = (out_dir / 'report.html').read_text(encoding='utf-8')
            self.assertIn("default-src 'none'; img-src data:; style-src 'unsafe-inline'", report_html)
            self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', report_html)
            self.assertNotIn('<script>alert(1)</script>', report_html)

            verified = native_app_verify.verify_report(out_dir / 'result.json', spec_path)
            self.assertEqual(verified['status'], 'passed')
            self.assertEqual(native_app_verify.main(['verify', '--result', str(out_dir / 'result.json'), '--spec', str(spec_path)]), 0)
            standalone_html = root / 'standalone-report.html'
            self.assertEqual(native_app_verify.main([
                'report', '--result', str(out_dir / 'result.json'), '--spec', str(spec_path), '--out', str(standalone_html),
            ]), 0)
            self.assertIn("default-src 'none'", standalone_html.read_text(encoding='utf-8'))

            # Tampering with result failures or PNG must fail independent verification.
            tampered_result = out_dir / 'result.json'
            data = json.loads(tampered_result.read_text(encoding='utf-8'))
            data['steps'][0]['failures'] = ['fake']
            tampered_result.write_text(json.dumps(data), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'evaluation mismatch'):
                native_app_verify.verify_report(tampered_result, spec_path)

            # Even on mid-run failure, large font scale must be restored.
            font_scale_history.clear()
            def failing_adb(*args, **kwargs):
                if args[:3] == ('shell', 'am', 'start'):
                    raise subprocess.CalledProcessError(1, args)
                return fake_adb(*args, **kwargs)
            with patch.object(platform_setup, 'inspect', return_value=readiness), \
                    patch.object(platform_setup, 'android_environment', return_value={
                        'ANDROID_HOME': '/sdk', 'ANDROID_ADB_SERVER_PORT': '5138',
                        'DRAFTMARU_ANDROID_SERIAL': 'emulator-5558', 'PATH': '/usr/bin',
                    }), \
                    patch('platform_target.remember'), \
                    patch.object(native_app_verify, '_adb', side_effect=failing_adb):
                with self.assertRaises(subprocess.CalledProcessError):
                    native_app_verify.run_spec(spec_path, approve=dry['approve'], out=root / 'fail-out', large_override=True)
            self.assertEqual(font_scale_history, ['1.3', '1.0'])

    def test_end_to_end_mocked_ios_direct_mode_and_bundle_id_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_dir = root / 'DemoApp.app'
            app_dir.mkdir()
            (app_dir / 'Info.plist').write_bytes(plistlib.dumps({
                'CFBundleIdentifier': 'com.example.demo',
                'CFBundleExecutable': 'DemoApp',
            }))
            (app_dir / 'DemoApp').write_bytes(b'macho-arm64-slice')
            spec_path = self._write_json(root / 'ios_spec.json', {
                'schema': native_app_verify.SPEC_SCHEMA,
                'id': 'ios-direct',
                'title': 'iOS Direct 검수',
                'platform': 'ios',
                'app': {
                    'bundle_id': 'com.example.demo',
                    'app_path': 'DemoApp.app',
                    'install': True,
                    'launch_args': ['-uitest'],
                    'launch_env': {'DEMO_MODE': 'review'},
                },
                'steps': [
                    {'name': '앱 시작', 'action': 'launch'},
                    {'name': '딥링크 화면', 'action': 'open_url', 'url': 'demoapp://checkout'},
                ],
            })
            readiness = {'state': 'ready', 'device': 'SIM-UDID-1', 'runtime': 'iOS-19-2', 'display': 'responsive'}
            png = make_png(390, 844)
            cmds = []

            def fake_ios_cmd(*argv, timeout=20, env=None, binary=False):
                cmds.append((argv, env))
                if argv[:2] == ('xcodebuild', '-version'):
                    return reply('Xcode 18.0\n')
                if argv[:4] == ('xcrun', 'simctl', 'io', 'SIM-UDID-1') and 'screenshot' in argv:
                    return reply(png)
                return reply('')

            with patch.object(platform_setup, 'inspect', return_value=readiness), \
                    patch.object(platform_setup, 'command', side_effect=fake_ios_cmd), \
                    patch('platform_target.remember'):
                _, dry = native_app_verify.run_spec(spec_path, large_override=True)
                out_dir = root / 'ios-out'
                code, res = native_app_verify.run_spec(spec_path, approve=dry['approve'], out=out_dir, large_override=True)
                self.assertEqual(code, 3)
                self.assertEqual(res['status'], 'unverified')

            argv_list = [argv for argv, _ in cmds]
            self.assertIn(('xcrun', 'simctl', 'install', 'SIM-UDID-1', str(app_dir.resolve())), argv_list)
            self.assertIn(('xcrun', 'simctl', 'ui', 'SIM-UDID-1', 'content_size', 'accessibility-extra-large'), argv_list)
            self.assertIn(('xcrun', 'simctl', 'ui', 'SIM-UDID-1', 'content_size', 'large'), argv_list)
            self.assertIn(('xcrun', 'simctl', 'openurl', 'SIM-UDID-1', 'demoapp://checkout'), argv_list)
            launch_envs = [env for argv, env in cmds if argv[:3] == ('xcrun', 'simctl', 'launch')]
            self.assertEqual(launch_envs[0].get('SIMCTL_CHILD_DEMO_MODE'), 'review')

            html = (out_dir / 'report.html').read_text(encoding='utf-8')
            self.assertIn('트리 미관찰(direct mode)', html)
            record = native_app_verify.verify_report(out_dir / 'result.json', spec_path)
            self.assertEqual(record['steps'][0]['tree_status'], 'unobserved')

            # Bundle identifier mismatch in Info.plist must fail before running.
            (app_dir / 'Info.plist').write_bytes(plistlib.dumps({
                'CFBundleIdentifier': 'com.example.other',
                'CFBundleExecutable': 'DemoApp',
            }))
            with patch.object(platform_setup, 'inspect', return_value=readiness), \
                    patch.object(platform_setup, 'command', side_effect=fake_ios_cmd):
                with self.assertRaisesRegex(ValueError, 'bundle identifier mismatch'):
                    native_app_verify.run_spec(spec_path)

    def test_end_to_end_mocked_ios_xctest_detects_clipped_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / 'Demo.xcodeproj'
            proj.mkdir()
            (proj / 'project.pbxproj').write_text('// pbxproj\n', encoding='utf-8')
            spec_path = self._write_json(root / 'xc_spec.json', {
                'schema': native_app_verify.SPEC_SCHEMA,
                'id': 'ios-xc',
                'title': 'iOS XCUITest 검수',
                'platform': 'ios',
                'app': {
                    'bundle_id': 'com.example.demo',
                    'xctest': {'project': 'Demo.xcodeproj', 'scheme': 'DemoUITests', 'only_testing': 'DemoUITests/testFlow'},
                },
                'steps': [{'name': '결제 화면', 'action': 'launch', 'checks': {'expect_text': ['총액']}}],
            })
            readiness = {'state': 'ready', 'device': 'SIM-UDID-2', 'runtime': 'iOS-19-2', 'display': 'responsive'}
            png = make_png(390, 844)

            def fake_xc_cmd(*argv, timeout=20, env=None, binary=False):
                if argv[:2] == ('xcodebuild', '-version'):
                    return reply('Xcode 18.0\n')
                if argv[:2] == ('xcodebuild', 'test'):
                    return reply('')
                if argv[:4] == ('xcrun', 'xcresulttool', 'export', 'attachments'):
                    out_att = Path(argv[argv.index('--output-path') + 1])
                    out_att.mkdir(parents=True, exist_ok=True)
                    (out_att / 's0.png').write_bytes(png)
                    (out_att / 't0.json').write_text(json.dumps([
                        {'identifier': 'total', 'value': '총액 1,200,000...', 'frame': {'x': 16, 'y': 100, 'width': 120, 'height': 24}},
                    ]), encoding='utf-8')
                    (out_att / 'manifest.json').write_text(json.dumps([
                        {'attachments': [
                            {'suggestedHumanReadableName': 'app-0-screen', 'exportedFileName': 's0.png', 'deviceId': 'SIM-UDID-2'},
                            {'suggestedHumanReadableName': 'app-0-tree', 'exportedFileName': 't0.json', 'deviceId': 'SIM-UDID-2'},
                        ]},
                    ]), encoding='utf-8')
                    return reply('')
                return reply('')

            with patch.object(platform_setup, 'inspect', return_value=readiness), \
                    patch.object(platform_setup, 'command', side_effect=fake_xc_cmd), \
                    patch('platform_target.remember'):
                _, dry = native_app_verify.run_spec(spec_path)
                out_dir = root / 'xc-out'
                code, res = native_app_verify.run_spec(spec_path, approve=dry['approve'], out=out_dir)
                self.assertEqual(code, 1)
                self.assertEqual(res['status'], 'failed')
                self.assertEqual(res['failures'][0]['failures'], ['clipped'])

            verified = native_app_verify.verify_report(out_dir / 'result.json', spec_path)
            self.assertEqual(verified['status'], 'failed')

    def test_cli_init_verify_report_and_feature_routing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            android_spec = root / 'android-app.json'
            ios_spec = root / 'ios-app.json'
            self.assertEqual(native_app_verify.main([
                'init', '--platform', 'android', '--package', 'com.example.wallet',
                '--activity', '.MainActivity', '--out', str(android_spec),
            ]), 0)
            self.assertEqual(native_app_verify.main([
                'init', '--platform', 'ios', '--bundle-id', 'com.example.wallet',
                '--out', str(ios_spec),
            ]), 0)
            self.assertEqual(native_app_verify.validate_spec(json.loads(android_spec.read_text()), root)['platform'], 'android')
            self.assertEqual(native_app_verify.validate_spec(json.loads(ios_spec.read_text()), root)['platform'], 'ios')

            buf = io.StringIO()
            with patch('sys.stderr', buf):
                self.assertEqual(native_app_verify.main(['init', '--platform', 'ios', '--out', str(ios_spec)]), 2)

            def refused(error):
                buf = io.StringIO()
                with patch('sys.stderr', buf), patch.object(native_app_verify, 'run_spec', side_effect=error):
                    self.assertEqual(native_app_verify.main(['run', '--spec', str(ios_spec)]), 2)
                answer = json.loads(buf.getvalue())
                return answer['reason'], answer['next_action']
            self.assertEqual(refused(FileExistsError(errno.EEXIST, 'File exists', 'again')), ("[Errno %d] File exists: 'again'" % errno.EEXIST, 'choose-new-output'))
            self.assertEqual(refused(OSError(errno.ENOSPC, 'No space left on device')), ('[Errno %d] No space left on device' % errno.ENOSPC, 'choose-new-output'))
            self.assertEqual(refused(FileNotFoundError(errno.ENOENT, 'No such file or directory', 'adb')),
                             ("[Errno %d] No such file or directory: 'adb'" % errno.ENOENT, 'inspect-app-spec'))
            self.assertEqual(refused(subprocess.TimeoutExpired('adb', 20)), ('TimeoutExpired', 'inspect-app-spec'))

        with patch.object(platform_setup, 'inspect', return_value=platform_setup.status('ready')):
            web_route = figma_feature.route('웹 예약 검수')
            self.assertEqual(web_route['routes'][0]['next_steps'], ['python3 -B tools/platform_verify.py web --large'])
            android_route = figma_feature.route('안드로이드 앱 검수')
            self.assertTrue(any('native_app_verify.py' in step for step in android_route['routes'][0]['next_steps']))
        generic_route = figma_feature.route('네이티브 앱 검수')
        self.assertEqual([r['id'] for r in generic_route['routes']], ['native-app-verify'])

    def test_android_remote_sha256_prefers_on_device_hash_and_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apk = root / 'app.apk'
            apk_bytes = b'on-device-sha-test-apk'
            apk.write_bytes(apk_bytes)
            digest = native_app_verify.sha(apk_bytes)
            spec_path = self._write_json(root / 'spec.json', {
                'schema': native_app_verify.SPEC_SCHEMA,
                'id': 'sha-fast-path',
                'title': 'APK 해시 단축',
                'platform': 'android',
                'app': {'package': 'com.example.shop', 'activity': '.MainActivity', 'apk': 'app.apk', 'install': False},
                'steps': [{'name': '실행', 'action': 'launch'}],
            })
            readiness = {'state': 'ready', 'device': 'Draftmaru-AVD', 'serial': 'emulator-5558',
                         'port': 5138, 'adb': '/sdk/adb', 'display': 'responsive'}
            spec = native_app_verify.validate_spec(json.loads(spec_path.read_text(encoding='utf-8')), root)

            seen_fast = []

            def fast_adb(*args, **kwargs):
                seen_fast.append(args)
                if args[:3] == ('shell', 'getprop', 'ro.boot.qemu.avd_name'):
                    return b'Draftmaru-AVD\n'
                if args[:3] == ('shell', 'getprop', 'ro.build.version.sdk'):
                    return b'34\n'
                if args[:3] == ('shell', 'pm', 'path'):
                    return b'package:/data/app/com.example.shop-1/base.apk\n'
                if args[:2] == ('shell', 'sha256sum'):
                    return f'{digest}  /data/app/com.example.shop-1/base.apk\n'.encode()
                raise AssertionError(f'Unexpected fallback call: {args}')

            with patch.object(native_app_verify, '_adb', side_effect=fast_adb):
                ident = native_app_verify.inspect_app_identity(spec, readiness)
            self.assertEqual(ident['build'], digest)
            self.assertFalse(any(call[:2] == ('exec-out', 'cat') for call in seen_fast))

            seen_fallback = []

            def fallback_adb(*args, **kwargs):
                seen_fallback.append(args)
                if args[:2] == ('shell', 'sha256sum'):
                    raise subprocess.CalledProcessError(1, args)
                if args[:2] == ('exec-out', 'cat'):
                    return apk_bytes
                return b'ok\n'

            with patch.object(native_app_verify, '_adb', side_effect=fallback_adb):
                self.assertEqual(
                    native_app_verify._android_remote_sha256('/data/app/com.example.shop-1/base.apk', readiness),
                    digest,
                )
            self.assertTrue(any(call[:2] == ('exec-out', 'cat') for call in seen_fallback))

    def test_ios_identity_reuses_readiness_xcode_and_run_writes_result_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_dir = root / 'DemoApp.app'
            app_dir.mkdir()
            (app_dir / 'Info.plist').write_bytes(plistlib.dumps({
                'CFBundleIdentifier': 'com.example.demo',
                'CFBundleExecutable': 'DemoApp',
            }))
            (app_dir / 'DemoApp').write_bytes(b'macho-bin')
            spec_path = self._write_json(root / 'ios_spec.json', {
                'schema': native_app_verify.SPEC_SCHEMA,
                'id': 'ios-once',
                'title': 'iOS 1회 기록',
                'platform': 'ios',
                'app': {'bundle_id': 'com.example.demo', 'app_path': 'DemoApp.app'},
                'steps': [
                    {'name': '시작', 'action': 'launch'},
                    {'name': '링크', 'action': 'open_url', 'url': 'demoapp://next'},
                    {'name': '대기', 'action': 'wait'},
                ],
            })
            readiness = {
                'state': 'ready', 'device': 'SIM-UDID-9', 'runtime': 'iOS-19-2',
                'display': 'responsive', 'xcode': 'Xcode 18.0\nBuild version 18A1',
            }
            png = make_png(390, 844)
            cmds = []

            def fake_ios_cmd(*argv, timeout=20, env=None, binary=False):
                cmds.append(argv)
                if argv[:2] == ('xcodebuild', '-version'):
                    raise AssertionError('xcodebuild -version should not rerun when readiness includes xcode')
                if argv[2] == 'get_app_container':
                    return reply(str(app_dir))
                if argv[:4] == ('xcrun', 'simctl', 'io', 'SIM-UDID-9') and 'screenshot' in argv:
                    return reply(png)
                return reply('')

            write_targets = []
            orig_write_json = native_app_verify.private_io.atomic_write_json

            def record_write_json(path, data, **kwargs):
                write_targets.append(Path(path).name)
                return orig_write_json(path, data, **kwargs)

            with patch.object(platform_setup, 'inspect', return_value=readiness), \
                    patch.object(platform_setup, 'command', side_effect=fake_ios_cmd), \
                    patch('platform_target.remember'), \
                    patch.object(native_app_verify.private_io, 'atomic_write_json', side_effect=record_write_json):
                _, dry = native_app_verify.run_spec(spec_path)
                out_dir = root / 'once-out'
                code, res = native_app_verify.run_spec(spec_path, approve=dry['approve'], out=out_dir)
            self.assertEqual(code, 3)
            self.assertEqual(res['steps'], 3)
            self.assertEqual(write_targets, ['result.json'])

            def failing_ios_cmd(*argv, timeout=20, env=None, binary=False):
                if argv[:3] == ('xcrun', 'simctl', 'openurl'):
                    raise subprocess.CalledProcessError(1, argv)
                return fake_ios_cmd(*argv, timeout=timeout, env=env, binary=binary)

            fail_dir = root / 'fail-once-out'
            with patch.object(platform_setup, 'inspect', return_value=readiness), \
                    patch.object(platform_setup, 'command', side_effect=failing_ios_cmd), \
                    patch('platform_target.remember'):
                with self.assertRaises(subprocess.CalledProcessError):
                    native_app_verify.run_spec(spec_path, approve=dry['approve'], out=fail_dir)
            partial = json.loads((fail_dir / 'result.json').read_text(encoding='utf-8'))
            self.assertEqual(partial['status'], 'incomplete')
            self.assertEqual(partial['failure'], 'CalledProcessError')
            self.assertEqual(len(partial['steps']), 1)

    def test_ios_xctest_supports_derived_data_cache_and_test_without_building(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / 'Demo.xcodeproj'
            proj.mkdir()
            (proj / 'project.pbxproj').write_text('// pbxproj\n', encoding='utf-8')
            cache_dir = root / 'derived-cache'
            spec_obj = {
                'schema': native_app_verify.SPEC_SCHEMA,
                'id': 'ios-xc-cache',
                'title': 'iOS XCUITest 캐시',
                'platform': 'ios',
                'app': {
                    'bundle_id': 'com.example.demo',
                    'xctest': {
                        'project': 'Demo.xcodeproj',
                        'scheme': 'DemoUITests',
                        'derived_data': 'derived-cache',
                    },
                },
                'steps': [{'name': '홈', 'action': 'launch', 'checks': {'expect_text': ['홈']}}],
            }
            spec_path = self._write_json(root / 'xc_cache.json', spec_obj)
            readiness = {'state': 'ready', 'device': 'SIM-UDID-3', 'runtime': 'iOS-19-2',
                         'display': 'responsive', 'xcode': 'Xcode 18.0'}
            png = make_png(390, 844)
            seen_cmds = []

            def fake_xc(*argv, timeout=20, env=None, binary=False):
                seen_cmds.append(argv)
                if argv[:2] == ('xcodebuild', 'test') or argv[:2] == ('xcodebuild', 'test-without-building'):
                    return reply('')
                if argv[:4] == ('xcrun', 'xcresulttool', 'export', 'attachments'):
                    out_att = Path(argv[argv.index('--output-path') + 1])
                    out_att.mkdir(parents=True, exist_ok=True)
                    (out_att / 's0.png').write_bytes(png)
                    (out_att / 't0.json').write_text(json.dumps([
                        {'identifier': 'home', 'value': '홈', 'frame': {'x': 16, 'y': 100, 'width': 80, 'height': 24}},
                    ]), encoding='utf-8')
                    (out_att / 'manifest.json').write_text(json.dumps([
                        {'attachments': [
                            {'suggestedHumanReadableName': 'app-0-screenshot_0_00000000-0000-0000-0000-000000000000.png', 'exportedFileName': 's0.png', 'deviceId': 'SIM-UDID-3'},
                            {'suggestedHumanReadableName': 'app-0-screen_0_11111111-2222-3333-4444-555555555555.png', 'exportedFileName': 's0.png', 'deviceId': 'SIM-UDID-3'},
                            {'suggestedHumanReadableName': 'app-0-tree_0_11111111-2222-3333-4444-555555555556.json', 'exportedFileName': 't0.json', 'deviceId': 'SIM-UDID-3'},
                        ]},
                    ]), encoding='utf-8')
                    return reply('')
                return reply('')

            self.assertIsNone(native_app_verify.IOS_XCRESULT_RE.search('app-0-screenshot_0_00000000-0000-0000-0000-000000000000.png'))
            self.assertIsNotNone(native_app_verify.IOS_XCRESULT_RE.search('app-0-screen_0_11111111-2222-3333-4444-555555555555.png'))

            with patch.object(platform_setup, 'inspect', return_value=readiness), \
                    patch.object(platform_setup, 'command', side_effect=fake_xc), \
                    patch('platform_target.remember'):
                _, dry_build = native_app_verify.run_spec(spec_path)
                code, _ = native_app_verify.run_spec(spec_path, approve=dry_build['approve'], out=root / 'out-1')
            self.assertEqual(code, 0)
            self.assertTrue(cache_dir.is_dir())
            build_cmd = next(c for c in seen_cmds if c[:2] == ('xcodebuild', 'test'))
            self.assertEqual(build_cmd[build_cmd.index('-derivedDataPath') + 1], str(cache_dir.resolve()))

            # Second run with test_without_building changes approval digest and calls test-without-building.
            seen_cmds.clear()
            spec_obj['app']['xctest']['test_without_building'] = True
            self._write_json(spec_path, spec_obj)
            with patch.object(platform_setup, 'inspect', return_value=readiness), \
                    patch.object(platform_setup, 'command', side_effect=fake_xc), \
                    patch('platform_target.remember'):
                _, dry_nobuild = native_app_verify.run_spec(spec_path)
                self.assertNotEqual(dry_nobuild['approve'], dry_build['approve'])
                code, _ = native_app_verify.run_spec(spec_path, approve=dry_nobuild['approve'], out=root / 'out-2')
            self.assertEqual(code, 0)
            nobuild_cmd = next(c for c in seen_cmds if c[:2] == ('xcodebuild', 'test-without-building'))
            self.assertEqual(nobuild_cmd[nobuild_cmd.index('-derivedDataPath') + 1], str(cache_dir.resolve()))

            # Reject missing derived_data, non-existent directory for test_without_building, and symlinks.
            for bad_xc in (
                {'project': 'Demo.xcodeproj', 'scheme': 'DemoUITests', 'test_without_building': True},
                {'project': 'Demo.xcodeproj', 'scheme': 'DemoUITests', 'derived_data': 'missing-dir', 'test_without_building': True},
            ):
                bad_spec = {**spec_obj, 'app': {'bundle_id': 'com.example.demo', 'xctest': bad_xc}}
                with self.assertRaises(ValueError):
                    native_app_verify.validate_spec(bad_spec, root)

            sym_cache = root / 'sym-cache'
            os.symlink(cache_dir, sym_cache)
            bad_sym = {**spec_obj, 'app': {'bundle_id': 'com.example.demo', 'xctest': {
                'project': 'Demo.xcodeproj', 'scheme': 'DemoUITests', 'derived_data': 'sym-cache',
            }}}
            with self.assertRaisesRegex(ValueError, 'Symlink'):
                native_app_verify.validate_spec(bad_sym, root)


class LargeTextTests(fakes.Target):
    """The device has its own text size again after every end of a run with large text."""

    def test_a_stopped_run(self):
        self.prepare('ios')
        size, launched = self.home / 'size', self.home / 'launched'
        size.write_text('medium')
        xcrun = self.bin / 'xcrun'
        fakes.executable(xcrun, xcrun.read_text().replace('case "$*" in\n', f"""case "$*" in
  "simctl ui {fakes.UDID} content_size") cat "{size}"; exit;;
  "simctl ui {fakes.UDID} content_size "*) printf "$5" > "{size}"; exit;;
  "simctl launch "*) touch "{launched}"; exec sleep 60;;
  "simctl terminate "*) exit;;
  "simctl get_app_container "*) echo "$PWD/Demo.app"; exit;;
""", 1))
        app = Path('Demo.app')
        app.mkdir()
        (app / 'Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier': 'com.example.demo', 'CFBundleExecutable': 'Demo'}))
        (app / 'Demo').write_bytes(b'binary')
        native_app_verify.init_spec('ios', Path('spec.json'), bundle_id='com.example.demo', app_path='Demo.app')
        Path('spec.json').write_text(Path('spec.json').read_text().replace('"install": true', '"install": false'))
        command = [sys.executable, '-B', str(ROOT / 'tools/native_app_verify.py'), 'run', '--spec', 'spec.json', '--large']
        approval = json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)['approve']
        run = subprocess.Popen([*command, '--approve', approval, '--out', 'out'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        limit = time.monotonic() + 30
        while not launched.exists() and run.poll() is None and time.monotonic() < limit:
            time.sleep(.02)
        self.assertEqual(size.read_text(), 'accessibility-extra-large')
        run.terminate()
        self.assertNotEqual(run.wait(30), 0)
        self.assertEqual(size.read_text(), 'medium')

    def test_a_change_that_works_but_answers_too_late(self):
        sizes = {'ios': 'medium', 'android': '1.15'}

        def device(platform, *argv, **_):
            if argv[-1] in ('content_size', 'font_scale'):
                return reply(sizes[platform]) if platform == 'ios' else sizes[platform].encode()
            sizes[platform] = argv[-1]
            if argv[-1] in ('accessibility-extra-large', '1.3'):
                raise subprocess.TimeoutExpired(argv, 20)
        with patch.object(platform_setup, 'command', side_effect=lambda *argv, **options: device('ios', *argv, **options)), \
                patch.object(native_app_verify, '_adb', side_effect=lambda *argv, **options: device('android', *argv, **options)):
            with self.assertRaises(subprocess.TimeoutExpired):
                native_app_verify._run_ios({'app': {'bundle_id': 'com.example.demo', 'install': False}}, {'device': 'SIM-1'}, True, None)
            with self.assertRaises(subprocess.TimeoutExpired):
                native_app_verify._run_android({'app': {'package': 'com.example.demo', 'activity': '.Main', 'install': False}}, {}, True, '', None)
        self.assertEqual(sizes, {'ios': 'medium', 'android': '1.15'})


if __name__ == '__main__':
    unittest.main()
