"""Which files the panel loads, and that an edit on disk always wins over the cache."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import panel_artifacts

NAMES = {'script': 'app.js', 'shellStyle': 'shell.css', 'licenses': 'lic.txt'}
OLD = 1_600_000_000


class PanelArtifactTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.contract = self.root / panel_artifacts.CONTRACT_PATH
        self.script = self.root / panel_artifacts.ASSET_DIR / 'app.js'
        self.contract.parent.mkdir()
        self.script.parent.mkdir(parents=True)
        self.enterContext(patch.multiple(panel_artifacts, ROOT=self.root, _PANEL_ARTIFACT_CACHE={}, _DISPLAY_NAME_CACHE=None))

    def save(self, path, text):
        path.write_text(text, encoding='utf-8')
        os.utime(path, (OLD, OLD))

    def test_roles_need_distinct_plain_file_names(self):
        paths = panel_artifacts.artifact_paths({'panelArtifacts': NAMES})
        self.assertEqual({'script': 'app.js', 'shellStyle': 'shell.css', 'licenses': 'lic.txt', 'bundleStyle': 'app.css',
                          'legalComments': 'app.js.LEGAL.txt'}, {role: path.name for role, path in paths.items()})
        for names, message in ((None, 'Declare the script'), ({'script': 'app.js'}, 'Declare the script'),
                               ({**NAMES, 'script': '../app.js'}, 'filename for script'), ({**NAMES, 'licenses': 3}, 'filename for licenses'),
                               ({**NAMES, 'shellStyle': 'app.css'}, 'distinct filename')):
            with self.subTest(names=names), self.assertRaisesRegex(ValueError, message):
                panel_artifacts.artifact_paths({'panelArtifacts': names})

    def test_settled_file_is_reused_until_it_changes_or_disappears(self):
        self.save(self.contract, json.dumps({'panelArtifacts': NAMES}))
        self.save(self.script, 'one')
        # Status-change times cannot be set back, so move the clock instead.
        with patch.object(panel_artifacts.time, 'time_ns', return_value=panel_artifacts.time.time_ns() + 10 ** 11):
            self.assertEqual('one', panel_artifacts.read_panel_artifact(self.root, 'script'))
            with patch.object(panel_artifacts, 'artifact_paths', side_effect=AssertionError('read again')):
                self.assertEqual('one', panel_artifacts.read_panel_artifact(self.root, 'script'))
            self.save(self.script, 'two')
            self.assertEqual('two', panel_artifacts.read_panel_artifact(self.root, 'script'))
            self.script.unlink()
            with self.assertRaises(FileNotFoundError):
                panel_artifacts.read_panel_artifact(self.root, 'script')

    def test_missing_contract_is_reported(self):
        with self.assertRaises(FileNotFoundError):
            panel_artifacts.read_panel_artifact(self.root, 'script')

    def test_display_name_follows_the_manifest(self):
        manifest = self.root / 'plugin.json'
        with self.assertRaises(FileNotFoundError):
            panel_artifacts.display_name()

        def name(value):
            self.save(manifest, json.dumps({'extensions': {'com.openai': {'interface': {'displayName': value}}}}))
            return panel_artifacts.display_name()
        self.assertEqual('Fresh Flow', name('Fresh Flow'))
        with patch.object(panel_artifacts.time, 'time_ns', return_value=panel_artifacts.time.time_ns() + 10 ** 11):
            self.assertEqual('Flow', name('Flow'))
            with patch.object(panel_artifacts.json, 'loads', side_effect=AssertionError('read again')):
                self.assertEqual('Flow', panel_artifacts.display_name())
            self.assertEqual('New Flow', name('New Flow'))
            for value in (' ', None):
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'displayName required'):
                    name(value)


if __name__ == '__main__':
    unittest.main()
