"""plugin.json is the one source of the Codex and Claude Code package files."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / 'tools'))
import plugin_manifest


class PluginManifestTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / plugin_manifest.CATALOG).parent.mkdir(parents=True)
        for path in ('plugin.json', plugin_manifest.CATALOG):
            shutil.copyfile(SOURCE / path, self.root / path)
        self.enterContext(patch.object(plugin_manifest, 'ROOT', self.root))

    def run_main(self, *argv):
        with patch.object(sys, 'argv', ['plugin_manifest.py', *argv]), contextlib.redirect_stdout(io.StringIO()) as out:
            code = plugin_manifest.main()
        return code, [(row['code'], row['path']) for row in json.loads(out.getvalue())]

    def test_write_creates_the_shipped_files_and_check_finds_every_later_edit(self):
        paths = list(plugin_manifest.projections(self.root))
        self.assertEqual((1, [('manifest-projection-drift', path) for path in paths]), self.run_main())
        self.assertEqual((0, []), self.run_main('--write'))
        for path in paths:
            self.assertEqual((SOURCE / path).read_bytes(), (self.root / path).read_bytes())
            self.assertEqual(0o644, stat.S_IMODE((self.root / path).stat().st_mode))
        edited = self.root / paths[1]
        edited.write_text(json.dumps({**json.loads(edited.read_bytes()), 'version': '0.0.0'}))
        self.assertEqual((1, [('manifest-projection-drift', paths[1])]), self.run_main())

    def test_license_and_repository_reach_only_the_manifest_that_documents_them(self):
        source = json.loads((SOURCE / 'plugin.json').read_bytes())
        self.assertEqual('MIT', source['license'])
        self.assertRegex(source['repository'], r'^https://')
        made = plugin_manifest.projections(self.root)
        for path, expected in (('.claude-plugin/plugin.json', {k: source[k] for k in ('license', 'repository')}), ('.codex-plugin/plugin.json', {})):
            self.assertEqual(expected, {k: v for k, v in made[path].items() if k in ('license', 'repository')})
        (self.root / 'plugin.json').write_text(json.dumps({k: v for k, v in source.items() if k not in ('license', 'repository')}))
        self.assertNotIn('license', plugin_manifest.projections(self.root)['.claude-plugin/plugin.json'])

    def test_codex_section_cannot_rename_the_plugin(self):
        source = self.root / 'plugin.json'
        manifest = json.loads(source.read_bytes())
        manifest['extensions']['com.openai']['version'] = '9.9.9'
        source.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, 'cannot override shared manifest identity'):
            self.run_main('--write')
        self.assertFalse((self.root / '.codex-plugin').exists())


if __name__ == '__main__':
    unittest.main()
