from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import set_home  # noqa: E402


class SetHome(unittest.TestCase):
    def moved(self, **options):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root, old = Path(folder.name), 'first/draftmaru'
        files = {'policy.py': f"SLUG = '{old}'\n", 'README.md': f'curl -fsSL https://raw.githubusercontent.com/{old}/main/install.sh | sh\n'
                 f'curl -fsSLO https://raw.githubusercontent.com/{old}/main/install.sh\nhttps://github.com/{old}.git and {old}-next\n',
                 'CHANGELOG.md': old, 'library/docs-site/index.html': old, '.github/push-accounts.json': '{"%s": ["one"]}' % old, '.github/CODEOWNERS': '* @one\n'}
        for name, text in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text, encoding='utf-8')
        (root / 'picture.png').write_bytes(b'\xff\xfe' + old.encode())
        for command in (['init', '-q'], ['add', '-A']):
            subprocess.run(['git', *command], cwd=root, check=True)
        changed = set_home.move(root, old, 'New-Org/tool', **options)
        return changed, {name: (root / name).read_text(encoding='utf-8') for name in files}

    def test_every_file_but_the_records_gets_the_new_address(self):
        changed, files = self.moved(accounts=['two', 'three'])
        self.assertEqual(sorted(changed), ['.github/CODEOWNERS', '.github/push-accounts.json', 'README.md', 'policy.py'])
        self.assertEqual(files['policy.py'], "SLUG = 'New-Org/tool'\n")
        self.assertEqual(files['README.md'].splitlines(), ['curl -fsSL https://raw.githubusercontent.com/New-Org/tool/main/install.sh | sh',
                         'curl -fsSLO https://raw.githubusercontent.com/New-Org/tool/main/install.sh', 'https://github.com/New-Org/tool.git and first/draftmaru-next'])
        self.assertEqual((json.loads(files['.github/push-accounts.json']), files['.github/CODEOWNERS']), ({'New-Org/tool': ['two', 'three']}, '* @two @three\n'))

    def test_a_private_home_downloads_the_installer_with_a_sign_in(self):
        _, files = self.moved(private=True)
        fetch = 'gh api -H "Accept: application/vnd.github.raw" repos/New-Org/tool/contents/install.sh'
        self.assertEqual(files['README.md'].splitlines()[:2], [fetch + ' | sh', fetch + ' > install.sh'])

    def test_the_command_refuses_a_wrong_address_and_builds_the_documentation_after_a_right_one(self):
        for wrong in ('tool', 'https://github.com/New-Org/tool', 'New-Org/tool.git'):
            done = subprocess.run([sys.executable, '-B', ROOT / 'tools/set_home.py', wrong], capture_output=True, text=True)
            self.assertEqual((done.returncode, 'OWNER/REPO' in done.stderr), (2, True), wrong)
        with patch.object(set_home, 'move', return_value=['a']) as move, patch.object(set_home.subprocess, 'run') as run, patch('builtins.print'):
            set_home.main(['New-Org/tool', '--private', '--accounts', 'two,three'])
        move.assert_called_once_with(set_home.ROOT, set_home.CANONICAL_SLUG, 'New-Org/tool', True, ['two', 'three'])
        self.assertEqual(run.call_args.args, (set_home.DOCS_BUILD,))

    def test_the_address_in_the_documents_is_the_one_in_the_code(self):
        slug = set_home.CANONICAL_SLUG
        for name in ('README.md', 'docs/installation.md'):
            text = (ROOT / name).read_text(encoding='utf-8')
            self.assertTrue(any(set_home.installer(slug, private) + ' | sh' in text for private in (False, True)), name)


if __name__ == '__main__':
    unittest.main()
