"""The first suggestions come from the user's own project and chats, and from nothing else."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import first_task
from test_claude_transcript import HUMAN, Chat


def git(folder, *arguments):
    subprocess.run(['git', '-C', str(folder), '-c', 'user.name=t', '-c', 'user.email=t@example.com', *arguments], check=True, capture_output=True)


RECORDER = '''class Recorder(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        open('visited', 'w').close()'''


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
        long = 'a1B2' * 6
        for number, secret in enumerate((
                'password: hunter2', 'DB_PASSWORD=hunter2', 'FIGMA_TOKEN=abc', 'aws_secret_access_key = abc', '비밀번호: abc', 'postgres://admin:pw@host',
                'https://shop.example/?token=abc', 'use sk_' + 'live_' + long, 'github_' + 'pat_' + long, 'xoxb-' + long, 'AIza' + long, 'npm_' + long,
                'eyJ' + long + '.eyJ' + long)):
            with self.subTest(secret):
                self.codex(f'chat{number}', 'Look at /Users/someone/shop/cart.tsx', secret)
                self.assertEqual(self.wrote(CODEX_THREAD_ID='x')[0], ['Look at ~/shop/cart.tsx'])
                (self.home / f'codex/sessions/2026/12/20/chat{number}.jsonl').unlink()

    def test_worktrees_are_one_project_and_an_inner_repository_is_another(self):
        self.commit('index.html')
        inner, worktree = self.project / 'vendor-app', self.home / 'shop-fix'
        inner.mkdir()
        git(inner, 'init', '-q')
        git(self.project, 'worktree', 'add', '-q', str(worktree))
        self.codex('a', 'Said in the worktree', folder=worktree)
        self.codex('b', 'Said in the other repository', folder=inner)
        self.assertEqual(self.wrote(CODEX_THREAD_ID='x'), [['Said in the worktree']])

    def test_a_home_folder_under_git_is_no_project(self):
        git(self.home, 'init', '-q')
        notes, diary = self.home / 'notes', self.home / 'diary'
        notes.mkdir()
        diary.mkdir()
        self.codex('a', 'something private', folder=diary)
        with patch.object(Path, 'home', return_value=self.home):
            found = self.look(notes, CODEX_THREAD_ID='x')
        self.assertEqual((found['project'], found['recent_chats'], found['other_projects']), (None, [], []))

    def test_a_damaged_chat_does_not_stop_the_suggestions(self):
        self.codex('a', 'Build the cart')
        chats = self.home / 'codex/sessions/2026/12/20'
        (chats / 'b.jsonl').write_bytes(b'\xff\xfe\n[]\n{"type": "session_meta"}\n{"type"')
        (chats / 'gone.jsonl').symlink_to(self.home / 'missing')
        (chats / 'folder.jsonl').mkdir()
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

    def test_the_named_file_is_a_screen(self):
        self.commit('app/globals.css', 'app/layout.test.tsx', 'app/page.tsx', 'ios/AppDelegate.swift', 'ios/CartView.swift', 'lib/cart_repository.dart',
                    'lib/cart_screen.dart', 'src/App.js', 'src/server.js')
        self.assertEqual(self.look()['changed_screens'],
                         ['app/page.tsx', 'ios/CartView.swift', 'lib/cart_screen.dart', 'src/App.js'])

    def test_a_file_name_cannot_run_a_command(self):
        name = 'my $(touch PWNED) page.html'
        self.write(name)
        command = self.look()['tasks'][0]['command']
        self.assertEqual(shlex.split(command)[-1], str(self.project / name))
        subprocess.run(['sh', '-c', command.replace('python3', 'true', 1)], cwd=self.project, check=True)
        self.assertFalse((self.project / 'PWNED').exists())

    def test_the_command_names_the_installed_tool(self):
        self.assertEqual(shlex.split(self.look()['tasks'][0]['command'])[2], str(ROOT / 'tools/import_page.py'))

    def test_a_site_without_recent_changes_still_offers_its_page(self):
        site = self.home / 'site'
        site.mkdir()
        (site / 'index.html').write_text('<h1>Site</h1>')
        self.assertIn('index.html', self.look(site)['tasks'][0]['task'])

    def test_a_plain_page_can_be_imported_and_a_template_cannot(self):
        self.commit('index.html')
        self.assertIn(str(self.project / 'index.html'), self.look()['tasks'][0]['command'])
        self.write('index.html', '<h1>{{ title }}</h1>')
        self.assertNotIn('index.html', self.look()['tasks'][0].get('command', ''))

    def test_a_project_with_a_start_script_is_started_first(self):
        self.write('index.html')
        self.write('package.json', '{"scripts": {"build": "b", "dev": "vite"}}')
        self.assertIn('script "dev"', self.look()['tasks'][0]['task'])
        self.write('package.json', '{"scripts": {"start": "expo start"}}')
        self.assertIsNone(self.look()['start_script'])
        self.write('package.json', 'not json')
        self.assertIsNone(self.look()['start_script'])

    def test_a_service_without_screens_is_not_put_into_figma(self):
        self.write('package.json', '{"scripts": {"start": "node server.js"}}')
        self.commit('server.js')
        self.assertIsNone(self.look()['start_script'])

    @contextmanager
    def server(self, folder, handler='http.server.SimpleHTTPRequestHandler', before=''):
        code = ('import http.server\n' + before + '\n'
                f's = http.server.HTTPServer(("127.0.0.1", 0), {handler}); '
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
        self.assertEqual(shlex.split(found['tasks'][0]['command'])[-1], page)

    @unittest.skipUnless(shutil.which('lsof'), 'lsof finds the servers')
    def test_a_folder_name_that_is_not_english(self):
        shop = self.home / '한글 가게'
        shop.mkdir()
        (shop / 'index.html').write_text('x')
        with self.server(shop) as page, patch.dict(os.environ):
            for name in ('LANG', 'LC_ALL', 'LC_CTYPE'):
                os.environ.pop(name, None)
            self.assertEqual(self.look(shop)['running_pages'], [page])

    @unittest.skipUnless(shutil.which('lsof'), 'lsof finds the servers')
    def test_a_redirect_is_a_page_and_is_not_followed(self):
        with self.server(self.home, before=RECORDER, handler='Recorder') as other:
            before = f'''class Away(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(302); self.send_header('Location', '{other}/login'); self.end_headers()'''
            with self.server(self.project, before=before, handler='Away') as page:
                self.assertEqual(self.look()['running_pages'], [page])
        self.assertFalse((self.home / 'visited').exists())

    @unittest.skipUnless(shutil.which('lsof'), 'lsof finds the servers')
    def test_a_server_that_the_sandbox_does_not_let_it_open_is_still_offered(self):
        refused = urllib.error.URLError(PermissionError(1, 'Operation not permitted'))
        with self.server(self.project) as page, patch('urllib.request.OpenerDirector.open', side_effect=refused):
            self.assertEqual(self.look()['running_pages'], [page])

    def test_the_command_prints_the_tasks_and_reads_no_chat_when_told(self):
        self.write('index.html')
        self.codex('one', 'Make the cart screen')
        environment = {**os.environ, 'HOME': str(self.home), 'CODEX_HOME': str(self.home / 'codex'), 'CODEX_THREAD_ID': 'now'}

        def command(*arguments):
            return subprocess.run([sys.executable, '-B', str(ROOT / 'tools/first_task.py'), '--project', *arguments], env=environment, capture_output=True, text=True)
        for more, wrote in (((), ['Make the cart screen']), (('--no-chats',), [])):
            with self.subTest(more):
                found = json.loads(command(str(self.project), *more).stdout)
                self.assertEqual([text for chat in found['recent_chats'] for text in chat['user_wrote']], wrote)
                self.assertIn('index.html', found['tasks'][0]['task'])
        refused = command(str(self.home / 'missing'))
        self.assertEqual(refused.returncode, 2)
        self.assertIn('--project must be a folder', refused.stderr)

    def test_it_names_the_three_projects_that_were_used_last(self):
        for number in range(5):
            shop = self.home / f'shop{number}'
            shop.mkdir()
            git(shop, 'init', '-q')
            self.codex(f'chat{number}', 'x', folder=shop)
            os.utime(self.home / f'codex/sessions/2026/12/20/chat{number}.jsonl', (time.time() - number,) * 2)
        elsewhere = self.home / 'notes'
        elsewhere.mkdir()
        found = self.look(elsewhere, CODEX_THREAD_ID='now')
        self.assertEqual(found['other_projects'], [str(self.home / f'shop{number}') for number in range(first_task.CHATS)])

    def test_it_works_without_git_and_lsof(self):
        self.write('index.html')
        with patch.dict(os.environ, {'PATH': str(self.home)}):
            self.assertIn('index.html', self.look()['tasks'][0]['task'])


if __name__ == '__main__':
    unittest.main()
