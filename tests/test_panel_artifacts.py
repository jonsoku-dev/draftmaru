"""Which files the panel loads, and that an edit on disk is seen at once."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import panel_artifacts

NAMES = {'script': 'app.js', 'shellStyle': 'shell.css', 'licenses': 'lic.txt'}


class PanelArtifactTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.contract = self.root / panel_artifacts.CONTRACT_PATH
        self.script = self.root / panel_artifacts.ASSET_DIR / 'app.js'
        self.contract.parent.mkdir()
        self.script.parent.mkdir(parents=True)
        self.enterContext(patch.object(panel_artifacts, 'ROOT', self.root))

    def test_roles_need_distinct_plain_file_names(self):
        paths = panel_artifacts.artifact_paths({'panelArtifacts': NAMES})
        self.assertEqual({'script': 'app.js', 'shellStyle': 'shell.css', 'licenses': 'lic.txt', 'bundleStyle': 'app.css',
                          'legalComments': 'app.js.LEGAL.txt'}, {role: path.name for role, path in paths.items()})
        for names, message in ((None, 'Declare the script'), ({'script': 'app.js'}, 'Declare the script'),
                               ({**NAMES, 'script': '../app.js'}, 'filename for script'), ({**NAMES, 'licenses': 3}, 'filename for licenses'),
                               ({**NAMES, 'shellStyle': 'app.css'}, 'distinct filename')):
            with self.subTest(names=names), self.assertRaisesRegex(ValueError, message):
                panel_artifacts.artifact_paths({'panelArtifacts': names})

    def test_a_file_is_read_until_it_disappears(self):
        self.contract.write_text(json.dumps({'panelArtifacts': NAMES}), encoding='utf-8')
        for text in ('one', 'two'):
            self.script.write_text(text, encoding='utf-8')
            self.assertEqual(text, panel_artifacts.read_panel_artifact(self.root, 'script'))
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
            manifest.write_text(json.dumps({'extensions': {'com.openai': {'interface': {'displayName': value}}}}), encoding='utf-8')
            return panel_artifacts.display_name()
        self.assertEqual('Flow', name('Flow'))
        self.assertEqual('New Flow', name('New Flow'))
        for value in (' ', None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'displayName required'):
                name(value)


if __name__ == '__main__':
    unittest.main()
