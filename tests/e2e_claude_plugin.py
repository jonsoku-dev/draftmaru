"""Claude Code accepts the tracked plugin, runs the status pane's own tests, and answers its command without a model."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('claude'), 'Claude Code is not installed')
class ClaudePluginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory(prefix='draftmaru-claude-')
        cls.addClassCleanup(temporary.cleanup)
        cls.home, cls.plugin = Path(temporary.name).resolve() / 'home', Path(temporary.name).resolve() / 'plugin'
        cls.home.mkdir()
        # Only what a commit would hold: files such as .DS_Store on this disk are not submitted.
        names = subprocess.run(['git', 'ls-files', '-co', '--exclude-standard', '-z'], cwd=ROOT, capture_output=True, check=True).stdout
        for name in names.decode().split('\0'):
            if name and (ROOT / name).is_file():
                (cls.plugin / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / name, cls.plugin / name)

    def claude(self, *args):
        env = {key: value for key, value in os.environ.items() if not key.startswith(('CLAUDE', 'ANTHROPIC'))}
        env.update(HOME=str(self.home), CLAUDE_CONFIG_DIR=str(self.home / '.claude'))
        return subprocess.run(['claude', *args], cwd=self.home, env=env, capture_output=True, text=True, timeout=120)

    def test_the_directory_profile_has_no_finding(self):
        reply = self.claude('plugin', 'validate', str(self.plugin), '--profile', 'directory', '--strict')
        self.assertEqual(reply.returncode, 0, reply.stdout + reply.stderr)

    def test_the_status_pane_passes_its_own_tests(self):
        reply = self.claude('plugin', 'test', str(self.plugin))
        self.assertEqual(reply.returncode, 0, reply.stdout + reply.stderr)

    def test_the_status_command_answers_on_a_computer_without_a_workspace(self):
        reply = self.claude('-p', '--plugin-dir', str(self.plugin), '--output-format', 'json', '/draftmaru-status')
        self.assertIn('Not connected to Figma', json.loads(reply.stdout)['result'], reply.stderr)


if __name__ == '__main__':
    unittest.main()
