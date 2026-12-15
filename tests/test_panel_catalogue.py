"""A panel render sees one consistent set of translations, refreshed on the next call."""
from collections import Counter
import json
from pathlib import Path
import sys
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
