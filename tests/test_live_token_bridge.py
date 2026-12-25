"""Tests for the live token hot-preview bridge."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import live_token_bridge
import schema_ids


class LiveTokenBridgeTest(unittest.TestCase):
    def test_extract_and_emit_across_all_platforms(self):
        before = {'color.brand.primary': '#2563EB', 'space.md': 16, 'obsolete': '#000000'}
        after = {'color.brand.primary': '#1D4ED8', 'space.md': 16, 'radius.card': 12}
        patch = live_token_bridge.extract_token_patch(before, after)
        self.assertEqual(patch['schema'], schema_ids.ID['liveTokenPreview'])
        self.assertEqual(patch['changed_count'], 3)
        self.assertEqual(patch['changed']['color.brand.primary']['after'], '#1D4ED8')
        self.assertEqual(patch['added']['radius.card'], 12)
        self.assertEqual(patch['removed'], ['obsolete'])

        css = live_token_bridge.render_target_payload(patch, 'css')
        swiftui = live_token_bridge.render_target_payload(patch, 'swiftui')
        compose = live_token_bridge.render_target_payload(patch, 'compose')
        flutter = live_token_bridge.render_target_payload(patch, 'flutter')
        rn = live_token_bridge.render_target_payload(patch, 'react-native')
        self.assertIn('--draftmaru-color-brand-primary: #1D4ED8;', css)
        self.assertIn('public static let radiusCard: Double = 12', swiftui)
        self.assertIn('const val radiusCard: Int = 12', compose)
        self.assertIn('static const num radiusCard = 12;', flutter)
        self.assertEqual(json.loads(rn)['tokens']['color.brand.primary'], '#1D4ED8')

        with tempfile.TemporaryDirectory() as ws:
            res = live_token_bridge.emit_preview(ws, patch)
            self.assertEqual(set(res['artifacts']), set(live_token_bridge.SUPPORTED_FORMATS))
            for item in res['artifacts'].values():
                self.assertTrue(Path(item['path']).is_file())


    def test_generated_names_are_valid_and_never_collide(self):
        source = live_token_bridge.render_target_payload({'tokens': {'100.blue': 'red', '...': 1.5, 'a.b': 'x y'}}, 'compose')
        self.assertEqual(source, 'object DraftmaruTokens {\n    const val token: Double = 1.5\n'
                                 '    const val _100Blue: String = "red"\n    const val aB: String = "x y"\n}\n')
        for pair in (('color.a-b', 'color.a.b'), ('Color.A', 'color.a')):
            for target in ('css', 'swiftui', 'compose', 'flutter'):
                with self.subTest(pair, target=target), self.assertRaisesRegex(ValueError, 'same generated name'):
                    live_token_bridge.render_target_payload({'tokens': dict.fromkeys(pair, '#fff')}, target)

    def test_css_quotes_only_a_font_name_that_needs_it(self):
        tokens = {'font.body': 'Source Sans 3', 'font/list': 'Source Sans 3, Arial', 'typography.family': 'Press Start 2P', 'font.title': 'Open Sans',
                  'font.short': 'bold 16px Arial', 'font.size': 16, 'shadow.card': 'inset 0 1px 2px black', 'motion.enter': 'ease-in 2s'}
        css = live_token_bridge.render_target_payload({'tokens': tokens}, 'css')
        self.assertEqual(sorted(line.split(': ', 1)[1] for line in css.splitlines()[1:-1]), [
            '"Press Start 2P";', '"Source Sans 3", Arial;', '"Source Sans 3";', '16;', 'Open Sans;', 'bold 16px Arial;', 'ease-in 2s;', 'inset 0 1px 2px black;'])
        self.assertIn('fontBody: String = "Source Sans 3"', live_token_bridge.render_target_payload({'tokens': tokens}, 'swiftui'))

    def test_css_keeps_a_font_token_that_holds_a_size_an_angle_or_a_time(self):
        for value in ('bold 5vw Inter', 'italic 700 4vh Inter', 'bold 5dvh Inter', 'bold 5cqi Inter', 'bold 2rlh Inter', 'bold 12mm Inter',
                      'oblique 10deg', 'opacity 200ms', 'opacity 2s ease-in', 'italic 700 large Inter', 'bold 16PX Inter', 'opacity 10s'):
            with self.subTest(value):
                self.assertIn(f': {value};', live_token_bridge.render_target_payload({'tokens': {'font.hero': value}}, 'css'))
        for name in ('Rubik 80s Fade', 'M PLUS 1p', 'M PLUS Rounded 1c'):
            with self.subTest(name):
                self.assertIn(f': "{name}";', live_token_bridge.render_target_payload({'tokens': {'font.hero': name}}, 'css'))

    def test_a_name_that_collides_in_one_format_does_not_stop_the_others(self):
        tokens = {'space/1-5': 6, 'space/15': 60, 'color/onPrimary': '#fff', 'color/on-primary': '#eee'}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            (root / 'tokens.json').write_text(json.dumps(tokens))
            code, stdout, stderr = self.command('emit', '--workspace', root, '--tokens', root / 'tokens.json', '--out-dir', root / 'out')
            result = json.loads(stdout)
            self.assertEqual((code, list(result['artifacts']), result['formats']), (0, ['css', 'react-native'], ['css', 'react-native']))
            self.assertEqual(list(result['skipped']), ['swiftui', 'compose', 'flutter'])
            self.assertIn("swiftui: Design tokens 'color/on-primary' and 'color/onPrimary' produce the same generated name", stderr)
            css = (root / 'out/tokens.css').read_text()
            for line in ('--draftmaru-space-1-5: 6;', '--draftmaru-space-15: 60;', '--draftmaru-color-onprimary: #fff;', '--draftmaru-color-on-primary: #eee;'):
                self.assertIn(line, css)
            self.assertEqual(json.loads((root / 'out/tokens.rn.json').read_text())['tokens'], tokens)
            self.assertFalse((root / 'out/DraftmaruTokens.swift').exists())
            with self.assertRaisesRegex(ValueError, 'same generated name'):
                live_token_bridge.emit_preview(root, {'tokens': tokens}, formats=['swiftui'], out_dir=root / 'out')

    def test_unsafe_or_oversized_token_maps_are_refused(self):
        limit = live_token_bridge._token_limit()
        for before, after, message in (
                ([], {}, 'JSON objects'), ({}, None, 'JSON objects'), ({}, {f't{i}': 1 for i in range(limit + 1)}, 'exceeds key limit'),
                ({}, {'a b': 1}, 'Unsafe design token key'), ({}, {'a': '}</style>'}, 'Unsafe design token scalar'),
                ({}, {'a': True}, 'Unsafe design token scalar'), ({}, {'a': float('nan')}, 'Unsafe design token scalar'),
                ({'a': ['x']}, {'a': 1}, 'Unsafe design token scalar'), ({'a;b': 1}, {}, 'Unsafe design token key')):
            with self.subTest(message=message, after=str(after)[:30]), self.assertRaisesRegex(ValueError, message):
                live_token_bridge.extract_token_patch(before, after)
        with self.assertRaisesRegex(ValueError, 'Unsupported token preview format: xaml'):
            live_token_bridge.render_target_payload({}, 'xaml')
        self.assertEqual(live_token_bridge.render_target_payload({'tokens': None}, 'css'), ':root {\n}\n')

    def command(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = live_token_bridge.main([str(arg) for arg in args])
        return code, stdout.getvalue(), stderr.getvalue()

    def test_commands_diff_two_files_and_emit_into_a_real_folder_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            before, after = root / 'before.json', root / 'after.json'
            before.write_text('{"space.md": 16}')
            after.write_text('{"space.md": 20}')
            code, stdout, _ = self.command('diff', '--before', before, '--after', after)
            self.assertEqual((code, json.loads(stdout)['changed']), (0, {'space.md': {'before': 16, 'after': 20}}))
            code, stdout, _ = self.command('emit', '--workspace', root, '--tokens', after, '--out-dir', root / 'out')
            self.assertEqual(code, 0)
            self.assertEqual((root / 'out/tokens.css').read_text(), ':root {\n  --draftmaru-space-md: 20;\n}\n')
            self.assertEqual(json.loads(stdout)['artifacts']['css']['path'], str(root / 'out/tokens.css'))
            (root / 'link').symlink_to(root / 'out')
            code, _, stderr = self.command('emit', '--workspace', root, '--tokens', after, '--out-dir', root / 'link')
            self.assertEqual((code, stderr), (2, 'live-token-bridge: Refusing symlink token preview output directory\n'))
            before.write_text('not json')
            code, _, stderr = self.command('diff', '--before', before, '--after', after)
            self.assertEqual(code, 2)
            self.assertIn('live-token-bridge: Expecting value', stderr)


if __name__ == '__main__':
    unittest.main()
