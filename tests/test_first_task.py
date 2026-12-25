"""The first suggestions come from the user's own project and chats, and from nothing else."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import first_task
from test_claude_transcript import HUMAN, Chat


def git(folder, *arguments):
    subprocess.run(['git', '-C', str(folder), '-c', 'user.name=t', '-c', 'user.email=t@example.com', *arguments], check=True, capture_output=True)


class FirstTask(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.project = self.home / 'shop'
        self.project.mkdir()
        git(self.project, 'init', '-q')

    def write(self, name, text='x'):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self, *names):
        for name in names:
            self.write(name)
        git(self.project, 'add', '.')
        git(self.project, 'commit', '-qm', 'work')

    def look(self, folder=None, chats=True, **environment):
        hosts = ('CODEX_THREAD_ID', 'CLAUDECODE', 'CLAUDE_CODE_SESSION_ID')
        with patch.dict(os.environ, {'CODEX_HOME': str(self.home / 'codex'), 'CLAUDE_CONFIG_DIR': str(self.home / 'claude'), **environment}):
            for name in hosts:
                if name not in environment:
                    os.environ.pop(name, None)
            return first_task.look(folder or self.project, chats)

    def codex(self, name, *messages, folder=None, source='vscode'):
        path = self.home / 'codex/sessions/2026/12/20' / f'{name}.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [{'type': 'session_meta', 'payload': {'id': name, 'cwd': str(folder or self.project), 'source': source}}]
        for message in messages:
            text, kind = message if isinstance(message, tuple) else (message, 'user.text')
            rows.append({'type': 'response_item', 'payload': {
                'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': text}],
                'internal_chat_message_metadata_passthrough': {'content_item_kinds': [kind]}}})
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))

    def claude(self, name, *messages):
        path = self.home / 'claude/projects/shop' / f'{name}.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        chat = Chat(path)
        for text in messages:
            chat.add('user', cwd=str(self.project), message={'role': 'user', 'content': text}, **HUMAN)

    def wrote(self, **environment):
        return [chat['user_wrote'] for chat in self.look(**environment)['recent_chats']]

    def test_codex_chats_of_this_project_only(self):
        self.codex('a', ('# AGENTS.md rules', 'agents_md.instructions'), 'Build the cart', 'one', 'two', 'three', 'Fix the total')
        self.codex('current', 'the chat that runs now')
        self.codex('helper', 'an order of another agent', source={'subagent': {}})
        self.codex('script', 'an order of a program', source='exec')
        elsewhere = self.home / 'diary'
        elsewhere.mkdir()
        self.codex('b', 'something private', folder=elsewhere)
        self.assertEqual(self.wrote(CODEX_THREAD_ID='current'), [['Build the cart', 'two', 'three', 'Fix the total']])

    def test_each_host_sees_only_its_own_chats(self):
        self.codex('a', 'Said to Codex')
        self.claude('b', 'Said to Claude')
        self.assertEqual(self.wrote(CODEX_THREAD_ID='x'), [['Said to Codex']])
        self.assertEqual(self.wrote(CLAUDECODE='1'), [['Said to Claude']])
        self.assertEqual(self.wrote(), [])
        self.assertEqual(self.look(chats=False, CLAUDECODE='1')['recent_chats'], [])

    def test_no_secret_and_no_home_path_is_repeated(self):
        self.codex('a', 'Look at /Users/someone/shop/cart.tsx', 'password: hunter2hunter2')
        self.assertEqual(self.wrote(CODEX_THREAD_ID='x'), [['Look at ~/shop/cart.tsx']])

    def test_a_damaged_chat_does_not_stop_the_suggestions(self):
        self.codex('a', 'Build the cart')
        (self.home / 'codex/sessions/2026/12/20/b.jsonl').write_bytes(b'\xff\xfe\n[]\n{"type": "session_meta"}\n{"type"')
        self.assertEqual(self.wrote(CODEX_THREAD_ID='x'), [['Build the cart']])

    def test_outside_a_project_it_names_the_projects_of_recent_chats(self):
        self.codex('a', 'Build the cart')
        plain = self.home / 'notes'
        plain.mkdir()
        found = self.look(plain, CODEX_THREAD_ID='x')
        self.assertEqual((found['project'], found['recent_chats'], found['other_projects']), (None, [], [str(self.project)]))
        self.assertIn('--project', found['next'])
        self.assertEqual(len(found['tasks']), 2)

    def test_changed_screens_leave_out_tests_and_generated_output(self):
        self.commit('src/Old.tsx', 'src/Cart.test.tsx', 'api/server.py')
        self.commit(*(f'site/page{number}.html' for number in range(12)))
        self.write('src/장바구니.tsx')
        self.assertEqual(self.look()['changed_screens'], ['src/장바구니.tsx', 'src/Old.tsx'])

    def test_a_plain_page_can_be_imported_and_a_template_cannot(self):
        self.commit('index.html')
        self.assertIn(str(self.project / 'index.html'), self.look()['tasks'][0]['command'])
        self.write('index.html', '<h1>{{ title }}</h1>')
        self.assertNotIn('index.html', self.look()['tasks'][0].get('command', ''))

    def test_a_project_with_a_start_script_is_started_first(self):
        self.write('index.html')
        self.write('package.json', '{"scripts": {"build": "b", "dev": "vite"}}')
        self.assertIn('script "dev"', self.look()['tasks'][0]['task'])
        self.write('package.json', 'not json')
        self.assertIsNone(self.look()['start_script'])

    @contextmanager
    def server(self, folder):
        code = ('import http.server; s = http.server.HTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler); '
                'print(s.server_port, flush=True); s.serve_forever()')
        with subprocess.Popen([sys.executable, '-c', code], cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as process:
            try:
                yield f'http://localhost:{int(process.stdout.readline())}'
            finally:
                process.kill()

    @unittest.skipUnless(shutil.which('lsof'), 'lsof finds the servers')
    def test_only_a_server_started_in_the_project_is_offered(self):
        elsewhere = self.home / 'other'
        elsewhere.mkdir()
        with self.server(self.project) as page, self.server(elsewhere):
            found = self.look()
        self.assertEqual(found['running_pages'], [page])
        self.assertEqual(found['tasks'][0]['command'], f'python3 -B tools/import_page.py {page}')

    @unittest.skipUnless(shutil.which('lsof'), 'lsof finds the servers')
    def test_a_server_that_the_sandbox_does_not_let_it_open_is_still_offered(self):
        refused = urllib.error.URLError(PermissionError(1, 'Operation not permitted'))
        with self.server(self.project) as page, patch('urllib.request.OpenerDirector.open', side_effect=refused):
            self.assertEqual(self.look()['running_pages'], [page])

    def test_it_works_without_git_and_lsof(self):
        self.write('index.html')
        with patch.dict(os.environ, {'PATH': str(self.home)}):
            self.assertEqual(len(self.look()['tasks']), 2)


if __name__ == '__main__':
    unittest.main()
