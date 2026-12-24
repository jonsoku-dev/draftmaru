"""A panel render sees one consistent set of translations, refreshed on the next call."""
from collections import Counter
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import plugin_panel as panel


class PanelCatalogueTests(unittest.TestCase):
    def test_render_refreshes_both_shell_and_runtime_without_reopening_catalogues(self):
        html = (panel.BRIDGE / 'graph-panel.html').read_text()
        paths = sorted((panel.BRIDGE / 'locales').glob('*.json'))
        workspace = panel.BRIDGE / 'locales/workspace.json'
        original = Path.read_text
        reads = Counter()

        def read(path, *args, **kwargs):
            value = original(path, *args, **kwargs)
            if path in paths:
                reads[path] += 1
            if path == workspace:
                entries = json.loads(value)
                entries['workspace.language']['ko'] = label
                return json.dumps(entries)
            return value

        with patch.object(Path, 'read_text', read):
            for label in ('LanguageOne', 'LanguageTwo'):
                reads.clear()
                output = panel.render_panel(html)
                self.assertIn('>' + label + '</label>', output)
                self.assertIn('"ko":"' + label + '"', output)
                self.assertEqual(reads, Counter(paths))

    def test_inconsistent_unused_locale_still_fails_validation(self):
        html = (panel.BRIDGE / 'graph-panel.html').read_text()
        original = Path.read_text

        def read(path, *args, **kwargs):
            if path == panel.BRIDGE / 'locales/review.json':
                return '{"review.invalid":{"ko":"only"}}'
            return original(path, *args, **kwargs)

        with patch.object(Path, 'read_text', read), self.assertRaisesRegex(ValueError, 'Locale catalogues disagree'):
            panel.render_panel(html)

    def bridge(self):
        """Render from a copy of the bridge folder that a test may damage."""
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(panel.BRIDGE, root / 'figma-bridge')
        for name in ('library', 'panel-ui'):
            (root / name).symlink_to(panel.ROOT / name, target_is_directory=True)
        self.enterContext(patch.object(panel, 'BRIDGE', root / 'figma-bridge'))
        return root / 'figma-bridge'

    def test_each_damaged_catalogue_is_named(self):
        locales = self.bridge() / 'locales'
        for path in locales.iterdir():
            path.unlink()
        with self.assertRaisesRegex(ValueError, 'Locale catalogues required'):
            panel.load_locales()
        for text, message in [
            ('[]', 'Empty locale catalogue: common.json'), ('{}', 'Empty locale catalogue: common.json'),
            ('{"title":{}}', 'Incomplete panel translation: title'),
            ('{"title":{"ko":" "}}', 'Incomplete panel translation: title'),
            ('{"title":{"ko":"a","en":"b"},"text":{"ko":"a"}}', 'Locale catalogues disagree: text'),
        ]:
            (locales / 'common.json').write_text(text, encoding='utf-8')
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, message):
                panel.load_locales()
        (locales / 'common.json').write_text('{"title":{"ko":"a {count}","en":"b {total}"}}', encoding='utf-8')
        self.assertEqual(panel.supported_locales(), ('ko', 'en'))
        with self.assertRaisesRegex(FileNotFoundError, 'workspace.json'):
            panel.panel_messages('graph')
        (locales / 'workspace.json').write_text('{"workspace.language":{"ko":"언어","en":"Language"}}', encoding='utf-8')
        (locales / 'graph.json').write_text('{"title":{"ko":"a {count}","en":"b {total}"}}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Inconsistent translation parameters: title'):
            panel.panel_messages('graph')

    def test_panel_page_needs_its_markers_and_a_known_view(self):
        style = '/* FIGMA_FLOW_PANEL_CSS */'
        page = f'<html data-flow-view="graph"><style>{style}</style><!-- FLOW_SHELL --><!-- FLOW_STATUS -->'
        for html, message in [
            ('<html>', 'exactly one shared stylesheet marker'),
            (page + style, 'exactly one shared stylesheet marker'),
            (page.replace('graph', 'absent'), 'Unknown shared panel component view'),
            (page, 'has no script entry'),
        ]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                panel.render_panel(html)
        plain = panel.render_panel(f'<html><style>{style}</style>')
        self.assertEqual(plain, '<html><style>' + panel.read_panel_artifact(panel.ROOT, 'shellStyle') + '</style>',
                         'a page without a view gets the shared style only')
        with self.assertRaisesRegex(ValueError, 'Unknown Figma app view'):
            panel.render_app('absent')
        self.assertIn('<script type="application/json" id="flow-model">{}</script>', panel.render_app('relay'))

    def test_every_view_carries_the_license_of_all_code_in_it(self):
        third_party = panel.read_panel_artifact(panel.ROOT, 'licenses')
        for name in ('react', 'lucide-react', '@tanstack/store', 'alien-signals', 'is-plain-object'):
            self.assertIn(name, third_party)
        for view in panel.VIEW_REGISTRY:
            with self.subTest(view=view):
                comment, page = re.fullmatch(r'(?s)<!doctype html><html[^>]*><head><meta[^>]*>.*?<!--(.*?)-->(.*)', panel.render_app(view)).groups()
                for notice in ((panel.ROOT / 'LICENSE').read_text(encoding='utf-8'), third_party):
                    self.assertIn(panel.comment_text(notice).strip(), comment)
                self.assertIn('</head>', page)
                self.assertNotIn('--', comment)

    def test_a_notice_cannot_end_its_comment(self):
        root = self.bridge().parent
        shutil.copytree(panel.ROOT / 'tools', root / 'tools', ignore=lambda _folder, names: set(names) - {'maintenance-contract.json'})
        (root / 'LICENSE').write_text('Mine\n\nCopyright (c) A\nCopyright (c) B\n---> --!> <!-- </head>\n', encoding='utf-8')
        page = panel.render_app('relay')
        self.assertEqual(1, page.count('-->'))
        self.assertLess(page.index('- - -> - -!> <!- - </head>'), page.index('-->'))
        self.assertEqual('/*! ' + panel.display_name() + '. Mine. Copyright (c) A. Copyright (c) B. '
                         'The full license text is in ui.html in this folder. */\n', panel.script_notice())

    def test_standalone_style_accepts_only_its_contract_and_one_breakpoint_for_both_themes(self):
        tokens = json.loads((panel.ROOT / 'library/panel-design/tokens.json').read_text(encoding='utf-8'))['tokens']
        breakpoint_ = next(token for token in tokens if token['kind'] == 'breakpoint')
        colour = next(token for token in tokens if token['light'] != token['dark'])
        path = self.bridge() / 'standalone-views.json'
        style = {'schema': 'figma-flow-standalone-style-v1', 'views': {'chat': {'values': {'width': '4px'}, 'css': []}}}

        def css(text, **changes):
            style['views']['chat']['css'] = [text]
            path.write_text(json.dumps({**style, **changes}), encoding='utf-8')
            return panel.standalone_view_css('chat', panel.BRIDGE)

        self.assertEqual(css('a{{local:width}} b{{token:%s}} c{{media:%s}}' % (colour['id'], breakpoint_['id'])),
                         f"a4px bvar(--{colour['id']}) c{breakpoint_['light']}")
        with self.assertRaisesRegex(ValueError, 'theme-independent breakpoint'):
            css('{{media:%s}}' % colour['id'])
        with self.assertRaisesRegex(ValueError, 'Unsupported standalone view style contract'):
            css('', schema='other')

    def test_an_unchanged_runtime_file_is_read_once_and_a_missing_one_is_an_error(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'runtime.js'
        with self.assertRaises(FileNotFoundError):
            panel._read_cached_text(path, None)
        path.write_text('first', encoding='utf-8')
        self.assertEqual(panel._read_cached_text(path, None), ('first', None), 'a fresh file may still change')
        os.utime(path, (1, 1))
        info = path.stat()
        later = info.st_ctime_ns + 3_000_000_000
        with patch.object(panel.time, 'time_ns', return_value=later):
            text, cache = panel._read_cached_text(path, None)
            self.assertEqual((text, cache[1]), ('first', 'first'))
            with patch.object(Path, 'read_text', side_effect=AssertionError('read again')):
                self.assertEqual(panel._read_cached_text(path, cache), ('first', cache))
