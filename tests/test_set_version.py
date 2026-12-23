"""One command brings every place that states the current version to the same one."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / 'tools'))
import plugin_manifest
import set_version

HISTORY = '## 1.0.0 · 2026-01-01\n\nSince 1.0.0 this works.\n'


class SetVersionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for path in ('plugin.json', plugin_manifest.CATALOG):
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SOURCE / path, self.root / path)
        (self.root / 'library/docs-site').mkdir(parents=True)
        self.changelog(HISTORY)
        self.docs('1.0.0')
        set_version.write(self.root, '1.0.0', '2026-01-01')

    def changelog(self, text):
        (self.root / 'CHANGELOG.md').write_text('# Changelog\n\n' + text, encoding='utf-8')

    def docs(self, version):
        (self.root / 'library/docs-site/index.html').write_text(f'<a href="https://example.com/o/r/blob/v{version}/README.md"><p class="footer__copyright">Figma Flow {version}</p>', encoding='utf-8')

    def codes(self):
        return [row['code'] for row in set_version.check(self.root)]

    def test_a_new_version_reaches_every_place_and_leaves_history(self):
        self.assertEqual(self.codes(), [])
        self.changelog('## Unreleased\n\nNew.\n\n' + HISTORY)
        self.assertEqual(self.codes(), ['docs-version-drift'], 'unreleased pages link to main')
        set_version.write(self.root, '1.1.0', '2026-02-02')
        for path in ('plugin.json', '.codex-plugin/plugin.json', '.claude-plugin/plugin.json'):
            self.assertEqual(json.loads((self.root / path).read_text(encoding='utf-8'))['version'], '1.1.0', path)
        self.assertEqual((self.root / 'CHANGELOG.md').read_text(encoding='utf-8'),
                         '# Changelog\n\n## 1.1.0 · 2026-02-02\n\nNew.\n\n' + HISTORY)
        self.assertEqual(self.codes(), ['docs-version-drift'])
        self.docs('1.1.0')
        self.assertEqual(self.codes(), [])

    def test_the_footer_of_the_documentation_states_the_version_too(self):
        page = self.root / 'library/docs-site/index.html'
        page.write_text(page.read_text(encoding='utf-8').replace('Figma Flow 1.0.0', 'Figma Flow 0.9.0'), encoding='utf-8')
        self.assertEqual(self.codes(), ['docs-version-drift'])

    def test_a_version_without_notes_or_an_old_version_changes_nothing(self):
        self.changelog('## 1.1.0 · 2026-02-02\n\n' + HISTORY)
        before = (self.root / 'plugin.json').read_bytes()
        for version in ('1.0.0', '1.2.0'):
            with self.assertRaises(ValueError):
                set_version.write(self.root, version, '2026-03-03')
        self.assertEqual((self.root / 'plugin.json').read_bytes(), before)
        self.assertEqual(self.codes(), ['version-behind-changelog', 'docs-version-drift'])

    def test_this_repository_agrees_with_itself(self):
        # A copy may use its own version without a changelog entry.
        self.assertEqual([row for row in set_version.check(SOURCE) if row['code'] != 'changelog-entry-missing'], [])


if __name__ == '__main__':
    unittest.main()
