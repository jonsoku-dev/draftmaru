from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
ZERO = '0' * 40
GH_HELP_TEXT = 'gh auth login 후 다시 푸시'
# Built at run time so this file itself passes the guard.
USERS, HOME = '/Users/' + 'realname', '/home/' + 'realname'
# Text encodings that put NUL bytes between ASCII characters. Windows PowerShell redirection writes the first one.
WIDE_TEXT = {
    'UTF-16 LE with BOM': lambda text: b'\xff\xfe' + text.encode('utf-16-le'),
    'UTF-16 BE with BOM': lambda text: b'\xfe\xff' + text.encode('utf-16-be'),
    'UTF-16 LE': lambda text: text.encode('utf-16-le'),
    'UTF-16 BE': lambda text: text.encode('utf-16-be'),
    'UTF-32 LE with BOM': lambda text: b'\xff\xfe\0\0' + text.encode('utf-32-le'),
    'UTF-32 BE with BOM': lambda text: b'\0\0\xfe\xff' + text.encode('utf-32-be'),
    'UTF-32 LE': lambda text: text.encode('utf-32-le'),
    'UTF-32 BE': lambda text: text.encode('utf-32-be'),
}
FAKE_GH = '''#!/bin/sh
set -eu
[ -n "${FAKE_GH_LOGIN:-}" ] || exit 1
if [ "${1:-}" = "api" ] && [ "${2:-}" = "user" ] && [ "$#" -eq 2 ]; then
    if [ -n "${FAKE_GH_USER_JSON:-}" ]; then
        printf '%s\\n' "$FAKE_GH_USER_JSON"
    else
        printf '{"login":"%s","id":%s}\\n' "$FAKE_GH_LOGIN" "${FAKE_GH_ID:-7}"
    fi
    exit 0
fi
if [ "${1:-}" = "api" ]; then
    case "${2:-}" in
        orgs/*/members/*)
            rest=${2#orgs/}
            org=${rest%%/members/*}
            user=${rest#*/members/}
            case ",${FAKE_GH_MEMBERS:-}," in
                *",$org:$user,"*) exit 0 ;;
            esac
            exit 1
            ;;
    esac
fi
exit 1
'''


def load_guard():
    spec = importlib.util.spec_from_file_location('publish_guard', ROOT / 'tools/publish_guard.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_GUARD = load_guard()


class PublishGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._template = Path(tempfile.mkdtemp(prefix='publish-guard-template-'))
        try:
            cls._template_repo = repo = cls._template / 'repo'
            (repo / 'tools').mkdir(parents=True)
            (repo / '.github').mkdir()
            for tool in ('publish_guard.py', 'test_env.py'):
                shutil.copy(ROOT / 'tools' / tool, repo / 'tools' / tool)
            (repo / 'tools/publish-guard-allow.json').write_text(json.dumps({
                'placeholderNames': ['example-designer'],
                'tokens': [{'file': 'fixture.py', 'line': 2}],
            }))
            (repo / '.github/push-accounts.json').write_text(json.dumps({'Origin-Owner/figma-flow': ['helper']}))
            cls._template_bin = bin_dir = cls._template / 'bin'
            bin_dir.mkdir()
            (bin_dir / 'git').symlink_to(shutil.which('git'))
            gh = bin_dir / 'gh'
            gh.write_text(FAKE_GH)
            gh.chmod(0o755)
            home = cls._template / 'home'
            home.mkdir()
            env = {
                'PATH': str(bin_dir), 'HOME': str(home), 'GIT_CONFIG_NOSYSTEM': '1',
                'GIT_CONFIG_GLOBAL': str(cls._template / 'gitconfig'),
                'GIT_AUTHOR_NAME': 'a', 'GIT_COMMITTER_NAME': 'a',
                'GIT_AUTHOR_EMAIL': '7+origin-owner@users.noreply.github.com',
                'GIT_COMMITTER_EMAIL': '7+origin-owner@users.noreply.github.com',
            }
            for args in (
                ('init', '-q', '-b', 'main'),
                ('remote', 'add', 'origin', 'git@github.com:origin-owner/figma-flow.git'),
            ):
                subprocess.run(['git', *args], cwd=repo, env=env, capture_output=True, text=True, check=True)
            (repo / 'README.md').write_text('clean\n')
            for args in (('add', '-A'), ('commit', '-q', '-m', 'README.md')):
                subprocess.run(['git', *args], cwd=repo, env=env, capture_output=True, text=True, check=True)
        except BaseException:
            shutil.rmtree(cls._template, ignore_errors=True)
            raise

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._template, ignore_errors=True)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='publish-guard-'))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / 'repo'
        shutil.copytree(self._template_repo, self.repo)
        self.bin = self.tmp / 'bin'
        self.bin.mkdir()
        for entry in self._template_bin.iterdir():
            (self.bin / entry.name).symlink_to(entry.resolve())
        self.home = self.tmp / 'home'
        self.home.mkdir()
        self.env = {
            'PATH': str(self.bin), 'HOME': str(self.home), 'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_CONFIG_GLOBAL': str(self.tmp / 'gitconfig'), 'FAKE_GH_LOGIN': 'origin-owner', 'FAKE_GH_ID': '7',
            'GIT_AUTHOR_EMAIL': '7+origin-owner@users.noreply.github.com',
            'GIT_COMMITTER_EMAIL': '7+origin-owner@users.noreply.github.com',
        }

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env={**self.env, 'GIT_AUTHOR_NAME': 'a', 'GIT_COMMITTER_NAME': 'a'},
                              capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, path, text, email='7+origin-owner@users.noreply.github.com'):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        self.git('add', '-A')
        self.env.update(GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_EMAIL=email)
        self.git('commit', '-q', '-m', path)
        return self.git('rev-parse', 'HEAD')

    def guard_cli(self, *args, stdin='', cwd=None, **env):
        cwd = cwd or self.repo
        result = subprocess.run([sys.executable, '-B', str(cwd / 'tools/publish_guard.py'), *args], cwd=cwd, input=stdin,
                                env={**self.env, **env}, capture_output=True, text=True, check=False)
        return result.returncode, result.stdout + result.stderr

    def guard(self, *args, stdin='', cwd=None, **env):
        target = Path(cwd or self.repo).resolve()
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(_GUARD, 'ROOT', target), patch.dict(os.environ, {**self.env, **env}, clear=True), \
             redirect_stdout(stdout), redirect_stderr(stderr):
            code = _GUARD.main(list(args), stdin=io.StringIO(stdin))
        return code, stdout.getvalue() + stderr.getvalue()

    def push(self, url='git@github.com:origin-owner/figma-flow.git', cli=False, **env):
        head = self.git('rev-parse', 'HEAD')
        runner = self.guard_cli if cli else self.guard
        return runner('push', 'origin', url, stdin=f'refs/heads/main {head} refs/heads/main {ZERO}\n', **env)

    def assertBlocked(self, outcome, text):
        code, output = outcome
        self.assertEqual(code, 1, output)
        self.assertIn(text, output)

    def assertClean(self, outcome):
        code, output = outcome
        self.assertEqual(code, 0, output)
        self.assertIn('publish_guard: clean', output)

    def test_clean_tree_and_clean_push_pass(self):
        self.assertClean(self.guard_cli('tree'))
        self.assertClean(self.push(cli=True))

    def test_internal_record_paths_fail(self):
        for path in ('docs/llm-wiki/page.md', 'specs/app/tasks.md', 'docs/next-roadmap/plan.md', '.design-gate/gate.mjs', 'evidence/run.json'):
            with self.subTest(path=path):
                target = self.repo / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('x\n')
                self.git('add', '-f', path)
                self.assertBlocked(self.guard('tree'), f'{path}: ')
                self.git('rm', '-q', '--cached', path)

    def test_personal_home_paths_fail_and_placeholders_pass(self):
        (self.repo / 'paths.txt').write_text('see /Users/example-designer/file and /home/example-designer\n')
        self.git('add', 'paths.txt')
        self.assertClean(self.guard('tree'))
        for leak in (USERS + '/x', HOME + '/x', 'C:\\Us' + 'ers\\realname\\x'):
            with self.subTest(leak=leak):
                (self.repo / 'paths.txt').write_text(f'{leak}\n')
                self.git('add', 'paths.txt')
                self.assertBlocked(self.guard('tree'), 'paths.txt:1: personal home path')

    def test_tokens_fail_unless_the_file_and_line_are_allowed(self):
        token = 'ghp_' + 'A1' * 18
        (self.repo / 'fixture.py').write_text(f'x = 1\ny = "{token}"\n')
        self.git('add', 'fixture.py')
        self.assertClean(self.guard('tree'))
        (self.repo / 'fixture.py').write_text(f'y = "{token}"\n')
        self.git('add', 'fixture.py')
        self.assertBlocked(self.guard('tree'), 'fixture.py:1: GitHub token')

    def test_every_token_kind_is_found_on_its_own_line_and_carries_the_text_its_pattern_needs(self):
        guard = load_guard()
        body = 'A1' * 18
        samples = {
            'GitHub token': [f'{kind}_{body}' for kind in ('ghp', 'gho', 'ghu', 'ghs', 'ghr', 'github_pat')],
            'AWS access key': ['AKIA' + 'A1' * 8],
            'private key': ['-----BEGIN ' + 'PRIVATE KEY-----', '-----BEGIN RSA ' + 'PRIVATE KEY-----'],
            'Slack token': [f'xox{kind}-{body}' for kind in 'abposr'],
            'API secret key': [f'sk-{kind}{body}' for kind in ('', 'ant-', 'proj-')],
            'Figma token': ['figd_' + body],
            'Google API key': ['AIza' + body[:35]],
        }
        self.assertEqual({label for _, label, _ in guard.TOKENS}, set(samples))
        lines = ['clean']
        for pattern, label, marks in guard.TOKENS:
            for sample in samples[label]:
                # A file is searched only when it holds one of the marks, so every match must carry one.
                self.assertTrue(pattern.search(sample) and any(mark.decode() in sample for mark in marks), sample)
                lines += [f'key = "{sample}"', 'clean']
        (self.repo / 'tokens.txt').write_text('\n'.join(lines))
        self.git('add', 'tokens.txt')
        code, output = self.guard('tree')
        self.assertEqual(code, 1, output)
        self.assertEqual([line.split('. ')[0] for line in output.splitlines() if ' tokens.txt:' in line],
                         [f'publish_guard: tokens.txt:{2 * number}: {label}' for number, label in
                          enumerate((label for _, label, _ in guard.TOKENS for _ in samples[label]), 1)])

    def test_private_terms_come_from_the_secret_or_the_local_file_and_are_skipped_without_either(self):
        (self.repo / 'notes.md').write_text('Built for Secret-Team\n')
        self.git('add', 'notes.md')
        code, output = self.guard('tree')
        self.assertEqual(code, 0, output)
        self.assertIn('private terms skipped', output)
        self.assertBlocked(self.guard('tree', PUBLISH_GUARD_TERMS='other\nsecret-team\n'), 'notes.md:1: private term')
        terms = self.home / '.config/figma-flow/guard-terms'
        terms.parent.mkdir(parents=True)
        terms.write_text('# comment\nSECRET-TEAM\n')
        self.assertBlocked(self.guard('tree'), 'notes.md:1: private term')

    def allow_email(self, email):
        self.git('config', '--add', 'figmaflow.allowedEmail', email)

    def test_push_account_must_be_the_owner_or_an_org_member(self):
        self.assertClean(self.push(FAKE_GH_LOGIN='ORIGIN-OWNER'))
        self.assertBlocked(self.push(FAKE_GH_LOGIN='stranger'), 'gh is logged in as stranger')
        self.allow_email('7+origin-owner@users.noreply.github.com')
        self.assertClean(self.push(FAKE_GH_LOGIN='member', FAKE_GH_ID='9', FAKE_GH_MEMBERS='origin-owner:member'))
        self.assertBlocked(self.push(FAKE_GH_LOGIN='member', FAKE_GH_ID='9', FAKE_GH_MEMBERS='other-org:member'), 'gh is logged in as member')

    def test_registered_push_accounts_apply_only_to_their_repository(self):
        self.allow_email('7+origin-owner@users.noreply.github.com')
        self.assertClean(self.push(FAKE_GH_LOGIN='HELPER', FAKE_GH_ID='8'))
        self.assertBlocked(self.push(FAKE_GH_LOGIN='unlisted', FAKE_GH_ID='8'), 'gh is logged in as unlisted')
        fork = 'git@github.com:fork-owner/figma-flow.git'
        self.assertClean(self.push(fork, FAKE_GH_LOGIN='helper', FAKE_GH_ID='8'))
        self.assertEqual(self.guard('accounts', 'add', 'fork-owner/figma-flow', 'fork-helper')[0], 0)
        self.assertBlocked(self.push(fork, FAKE_GH_LOGIN='helper', FAKE_GH_ID='8'), 'may not push to fork-owner/figma-flow')
        self.assertClean(self.push(fork, FAKE_GH_LOGIN='Fork-Helper', FAKE_GH_ID='8'))
        self.assertClean(self.push(fork, FAKE_GH_LOGIN='fork-owner', FAKE_GH_ID='8'))

    def test_gh_missing_or_logged_out_blocks_the_push(self):
        self.assertBlocked(self.push(FAKE_GH_LOGIN=''), 'gh auth login 후 다시 푸시')
        (self.bin / 'gh').unlink()
        self.assertBlocked(self.push(), 'gh auth login 후 다시 푸시')

    def test_account_uses_single_gh_api_user_call_and_rejects_malformed_payloads(self):
        calls = []

        def fake_gh(*args):
            calls.append(args)
            return json.dumps({'login': 'origin-owner', 'id': 7})

        with patch.object(_GUARD, 'gh', side_effect=fake_gh):
            self.assertEqual(_GUARD.account(), ('origin-owner', '7'))
        self.assertEqual(calls, [('api', 'user')])

        for bad in ('not-json', '[]', '{}', '{"login":"","id":7}', '{"login":"ok","id":true}', '{"login":"ok","id":null}'):
            with self.subTest(payload=bad):
                self.assertBlocked(self.push(FAKE_GH_USER_JSON=bad), GH_HELP_TEXT)

    def test_hooks_reminder_short_circuits_when_hooks_enabled_or_no_guarded_repos(self):
        self.git('config', 'core.hooksPath', '.githooks')
        calls = []
        real_git = _GUARD.git

        def spy_git(*args, **kwargs):
            calls.append(args)
            return real_git(*args, **kwargs)

        with patch.object(_GUARD, 'ROOT', self.repo.resolve()), patch.dict(os.environ, self.env, clear=True), \
             patch.object(_GUARD, 'git', side_effect=spy_git):
            self.assertIsNone(_GUARD.hooks_reminder())
        self.assertEqual(calls, [('config', 'core.hooksPath')])

        calls.clear()
        (self.repo / '.github/push-accounts.json').write_text('{}\n')
        with patch.object(_GUARD, 'ROOT', self.repo.resolve()), patch.dict(os.environ, self.env, clear=True), \
             patch.object(_GUARD, 'git', side_effect=spy_git):
            self.assertIsNone(_GUARD.hooks_reminder())
        self.assertEqual(calls, [])

    def test_remote_url_forms(self):
        guard = load_guard()
        for url, host in (('https://github.com/Owner/repo.git', 'github.com'), ('https://user@github.com/Owner/repo', 'github.com'),
                          ('ssh://git@github.com:22/Owner/repo.git', 'github.com'), ('git@github.com:Owner/repo.git', 'github.com'),
                          ('git@github-work:Owner/repo.git', 'github-work'), ('github-alias:Owner/repo', 'github-alias'),
                          ('https://gitlab.example/Owner/repo.git', 'gitlab.example')):
            with self.subTest(url=url):
                self.assertEqual(guard._remote_repo_with_scheme(url)[1:], (host, 'Owner', 'repo'))
        with self.assertRaises(guard.Blocked):
            guard._remote_repo_with_scheme('/srv/git/repo.git')

    def test_pushed_commit_emails_must_be_allowed(self):
        self.commit('a.txt', 'a\n', email='someone@example.com')
        self.assertBlocked(self.push(), 'author email is not allowed')
        self.allow_email('someone@example.com')
        self.assertClean(self.push())

    def test_a_leak_in_an_earlier_pushed_commit_blocks_even_when_removed_later(self):
        self.commit('leak.txt', USERS + '/project\n')
        self.commit('leak.txt', 'fixed\n')
        self.assertClean(self.guard('tree'))
        self.assertBlocked(self.push(), 'leak.txt:1: personal home path')

    def test_commits_checks_emails_only_when_the_secret_is_set(self):
        self.commit('a.txt', 'a\n', email='someone@example.com')
        code, output = self.guard('commits', 'HEAD')
        self.assertEqual(code, 0, output)
        self.assertIn('author emails skipped', output)
        self.assertBlocked(self.guard('commits', 'HEAD', PUBLISH_GUARD_EMAILS='7+origin-owner@users.noreply.github.com'), 'email is not allowed')

    def test_batched_commit_scan_handles_empty_merge_and_metadata_leaks(self):
        base = self.git('rev-parse', 'HEAD')
        self.git('commit', '-q', '--allow-empty', '--allow-empty-message', '-m', '')
        self.assertClean(self.guard('commits', f'{base}..HEAD'))
        self.git('checkout', '-q', '-b', 'side')
        token = 'ghp_' + 'A1' * 18
        side_commit = self.commit('side.txt', f'token = "{token}"\n')
        self.git('checkout', '-q', 'main')
        self.commit('main.txt', 'clean\n')
        self.git('merge', '-q', '--no-ff', 'side', '-m', 'merge side branch')
        merge_commit = self.git('rev-parse', 'HEAD')
        self.git('mv', 'main.txt', 'moved.txt')
        self.git('commit', '-q', '-m', f'see {USERS}/notes')
        msg_commit = self.git('rev-parse', 'HEAD')
        code, output = self.guard('commits', f'{base}..HEAD')
        self.assertEqual(code, 1, output)
        self.assertIn(f'{side_commit[:12]} side.txt:1: GitHub token', output)
        self.assertIn(f'{merge_commit[:12]} side.txt:1: GitHub token', output)
        self.assertIn(f'{msg_commit[:12]} <commit-message>:1: personal home path', output)
        push_code, push_out = self.push()
        self.assertEqual(push_code, 1, push_out)
        self.assertIn(f'{msg_commit[:12]} <commit-message>:1: personal home path', push_out)

    def test_scan_commits_isolates_allowlist_budget_across_commits_sharing_a_blob(self):
        token = 'ghp_' + 'A1' * 18
        body = f'x = 1\ny = "{token}"\n'
        base = self.git('rev-parse', 'HEAD')
        self.commit('fixture.py', body)
        self.commit('other.txt', 'clean\n')
        copy_commit = self.commit('copy.py', body)
        code, output = self.guard('commits', f'{base}..HEAD')
        self.assertEqual(code, 1, output)
        self.assertNotIn('fixture.py:2: GitHub token', output)
        self.assertIn(f'{copy_commit[:12]} copy.py:2: GitHub token', output)

    def test_accounts_subcommand_adds_and_removes_logins(self):
        self.assertEqual(self.guard('accounts', 'add', 'origin-owner/FIGMA-FLOW', 'second')[0], 0)
        table = json.loads((self.repo / '.github/push-accounts.json').read_text())
        self.assertEqual(table, {'Origin-Owner/figma-flow': ['helper', 'second']})
        self.guard('accounts', 'remove', 'Origin-Owner/figma-flow', 'HELPER')
        self.guard('accounts', 'remove', 'Origin-Owner/figma-flow', 'second')
        self.assertEqual(json.loads((self.repo / '.github/push-accounts.json').read_text()), {})

    def stage(self, path, text):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        self.git('add', '-f', path)

    def test_forks_mirrors_and_other_hosts_skip_maintainer_checks_but_keep_home_path_and_token_checks(self):
        self.stage('docs/llm-wiki/page.md', 'Built for secret-team\n')
        terms = {'PUBLISH_GUARD_TERMS': 'secret-team'}
        self.assertBlocked(self.guard('tree', **terms), 'docs/llm-wiki/page.md: internal wiki')
        for url in ('git@github.com:fork-owner/figma-flow.git', 'https://gitlab.example/origin-owner/figma-flow.git',
                    'git@git.corp.example:origin-owner/figma-flow.git', 'https://github.example.com/origin-owner/figma-flow'):
            with self.subTest(url=url):
                self.git('remote', 'set-url', 'origin', url)
                code, output = self.guard('tree', **terms)
                self.assertEqual(code, 0, output)
                self.assertIn('maintainer checks skipped', output)
        self.stage('leak.txt', USERS + '/x\n')
        self.assertBlocked(self.guard('tree'), 'leak.txt:1: personal home path')
        self.git('remote', 'remove', 'origin')
        self.assertBlocked(self.guard('tree'), 'leak.txt:1: personal home path')

    def test_pushes_to_forks_and_non_github_hosts_need_no_gh(self):
        (self.bin / 'gh').unlink()
        self.commit('a.txt', 'a\n', email='someone@example.com')
        self.assertBlocked(self.push(), GH_HELP_TEXT)
        for url in ('git@github.com:fork-owner/figma-flow.git', 'ssh://git@gitlab.example/origin-owner/figma-flow.git',
                    'https://git.corp.example/origin-owner/figma-flow.git'):
            with self.subTest(url=url):
                self.assertClean(self.push(url))
        self.commit('b.txt', 'C:\\Us' + 'ers\\realname\\x\n')
        self.assertBlocked(self.push('https://git.corp.example/origin-owner/figma-flow.git'), 'b.txt:1: personal home path')

    def test_ci_runs_maintainer_checks_only_in_the_listed_repository(self):
        self.stage('specs/app/plan.md', 'x\n')
        ci = {'GITHUB_ACTIONS': 'true', 'GITHUB_SERVER_URL': 'https://github.com'}
        self.assertBlocked(self.guard('tree', GITHUB_REPOSITORY='origin-owner/FIGMA-FLOW', **ci), 'agent plan or task document')
        self.assertClean(self.guard('tree', GITHUB_REPOSITORY='fork-owner/figma-flow', **ci))
        self.assertClean(self.guard('tree', GITHUB_REPOSITORY='origin-owner/figma-flow', **{**ci, 'GITHUB_SERVER_URL': 'https://ghe.example'}))

    def test_without_git_the_tree_check_scans_files_on_disk(self):
        copy = self.tmp / 'zip-copy'
        shutil.copytree(self.repo, copy, ignore=shutil.ignore_patterns('.git'))
        (copy / 'docs/llm-wiki').mkdir(parents=True)
        (copy / 'docs/llm-wiki/page.md').write_text('ok\n')
        code, output = self.guard_cli('tree', cwd=copy)
        self.assertEqual(code, 0, output)
        self.assertIn('no Git checkout: scanned the files on disk', output)
        (copy / 'leak.txt').write_text(HOME + '/x\n')
        self.assertBlocked(self.guard('tree', cwd=copy), 'leak.txt:1: personal home path')
        (self.bin / 'git').unlink()
        (self.repo / 'leak.txt').write_text(HOME + '\n')
        self.assertBlocked(self.guard('tree'), 'leak.txt:1: personal home path')

    def test_a_copy_inside_another_repository_and_a_shallow_clone_are_scanned(self):
        outer = self.tmp / 'monorepo'
        shutil.copytree(self.repo, outer / 'vendor/figma-flow', ignore=shutil.ignore_patterns('.git'))
        subprocess.run(['git', 'init', '-q'], cwd=outer, env=self.env, check=True)
        (outer / 'vendor/figma-flow/leak.txt').write_text(USERS + '/x\n')
        self.assertBlocked(self.guard('tree', cwd=outer / 'vendor/figma-flow'), 'leak.txt:1: personal home path')
        subprocess.run(['git', 'add', '-A'], cwd=outer, env=self.env, check=True)
        self.assertBlocked(self.guard('tree', cwd=outer / 'vendor/figma-flow'), 'leak.txt:1: personal home path')
        shallow = self.tmp / 'shallow'
        self.commit('later.txt', 'later\n')
        subprocess.run(['git', 'clone', '-q', '--depth', '1', self.repo.as_uri(), str(shallow)], env=self.env, check=True)
        self.assertClean(self.guard('tree', cwd=shallow))
        self.assertClean(self.guard('commits', 'HEAD', cwd=shallow))

    def test_hooks_reminder_appears_only_in_a_maintainer_clone(self):
        def reminder(cwd):
            result = subprocess.run([sys.executable, '-B', str(cwd / 'tools/test_env.py'), sys.executable, '-c', 'pass'],
                                    cwd=cwd, env=self.env, capture_output=True, text=True, check=True)
            return 'hooks are off' in result.stderr
        self.assertTrue(reminder(self.repo))
        self.git('config', 'core.hooksPath', '.githooks')
        self.assertFalse(reminder(self.repo))
        self.git('config', '--unset', 'core.hooksPath')
        self.git('remote', 'set-url', 'origin', 'https://gitlab.example/origin-owner/figma-flow.git')
        self.assertFalse(reminder(self.repo))
        copy = self.tmp / 'zip-copy'
        shutil.copytree(self.repo, copy, ignore=shutil.ignore_patterns('.git'))
        self.assertFalse(reminder(copy))
        (self.bin / 'git').unlink()
        self.assertFalse(reminder(self.repo))

    def test_files_subcommand_scans_untracked_files_and_warns_on_images(self):
        note = self.tmp / 'transcript.md'
        note.write_text('clean transcript\n', encoding='utf-8')
        img = self.tmp / 'capture.png'
        img.write_bytes(b'\x89PNG\r\n\x1a\n')
        code, output = self.guard_cli('files', str(note), str(img), cwd=self.repo)
        self.assertEqual(code, 0, output)
        self.assertIn('visually redact', output)
        note.write_text(HOME + '/private.json\n', encoding='utf-8')
        code, output = self.guard_cli('files', str(note), cwd=self.repo)
        self.assertEqual(code, 1, output)
        self.assertIn('personal home path', output)

    def stage_bytes(self, path, data):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        self.git('add', '-f', path)

    def test_tokens_and_home_paths_in_utf16_and_utf32_text_fail(self):
        token = 'ghp_' + 'A1' * 18
        folder = '/Users/' + chr(0xD64D) + chr(0xAE38)  # a home folder named in Hangul
        leaky = f'first line\r\nkey = "{token}"\r\nopened {folder}/design.fig\r\n'
        clean = 'first line\r\nsee /Users/example-designer/file\r\nthird line\r\n'
        for label, encode in WIDE_TEXT.items():
            with self.subTest(encoding=label):
                self.stage_bytes('wide.txt', encode(clean))
                self.assertClean(self.guard('tree'))
                self.stage_bytes('wide.txt', encode(leaky))
                code, output = self.guard('tree')
                self.assertEqual(code, 1, output)
                self.assertIn('wide.txt:2: GitHub token', output)
                self.assertIn('wide.txt:3: personal home path', output)
                self.assertIn('blocked by 2 finding(s)', output)

    def test_a_token_stored_as_utf16_inside_a_binary_file_fails(self):
        token = 'ghp_' + 'A1' * 18
        noise = random.Random(7).randbytes(60_000) + b'\0' * 4_000
        self.stage_bytes('plain.bin', noise)
        self.assertClean(self.guard('tree'))
        for codec in ('utf-16-le', 'utf-16-be'):
            strings = ''.join(text + '\0' for text in ('Title', token, 'Comment')).encode(codec)  # NUL-terminated
            for offset in (0, 1):  # a string table may start at an even or an odd byte
                with self.subTest(codec=codec, offset=offset):
                    self.stage_bytes('strings.bin', noise[:1000 + offset] + strings + noise)
                    code, output = self.guard('tree')
                    self.assertEqual(code, 1, output)
                    self.assertRegex(output, r'strings\.bin:\d+: GitHub token')

    def tag(self, name, message, target='HEAD', tagger='a'):
        subprocess.run(['git', 'tag', '-a', name, '-m', message, target], cwd=self.repo, capture_output=True, text=True,
                       check=True, env={**self.env, 'GIT_AUTHOR_NAME': 'a', 'GIT_COMMITTER_NAME': tagger})
        return self.git('rev-parse', f'refs/tags/{name}')

    def push_tag(self, name, **env):
        ref = f'refs/tags/{name}'
        return self.guard('push', 'origin', 'git@github.com:origin-owner/figma-flow.git',
                          stdin=f'{ref} {self.git("rev-parse", ref)} {ref} {ZERO}\n', **env)

    def test_a_pushed_annotated_tag_is_scanned_like_a_commit_message(self):
        token = 'ghp_' + 'A1' * 18
        self.tag('v1.0.0', 'First release\n\nNotes for everyone.')
        self.assertClean(self.push_tag('v1.0.0'))
        self.git('tag', 'light')  # a lightweight tag is a second name for a commit and carries no text of its own
        self.assertClean(self.push_tag('light'))
        leaky = self.tag('v1.0.1', f'Second release\n\nretry with {token}')
        self.assertBlocked(self.push_tag('v1.0.1'), f'{leaky[:12]} <tag-message>:3: GitHub token')
        pathy = self.tag('v1.0.2', f'built in {USERS}/work')
        self.assertBlocked(self.push_tag('v1.0.2'), f'{pathy[:12]} <tag-message>:1: personal home path')
        named = self.tag('v1.0.3', 'clean notes', tagger=token)
        self.assertBlocked(self.push_tag('v1.0.3'), f'{named[:12]} <tag-tagger>:1: GitHub token')

    def test_a_tag_that_points_at_another_tag_publishes_both(self):
        inner = self.tag('inner', 'retry with ' + 'ghp_' + 'A1' * 18)
        self.tag('outer', 'clean notes', target='refs/tags/inner')
        self.assertBlocked(self.push_tag('outer'), f'{inner[:12]} <tag-message>:1: GitHub token')

    def test_one_push_reports_a_tag_once_and_keeps_scanning_its_commits(self):
        self.commit('leak.txt', USERS + '/project\n')
        leaky = self.tag('v2.0.0', 'retry with ' + 'ghp_' + 'A1' * 18)
        head, ref = self.git('rev-parse', 'HEAD'), 'refs/tags/v2.0.0'
        code, output = self.guard('push', 'origin', 'git@github.com:origin-owner/figma-flow.git',
                                  stdin=f'refs/heads/main {head} refs/heads/main {ZERO}\n{ref} {leaky} {ref} {ZERO}\n'
                                        f'refs/tags/again {leaky} refs/tags/again {ZERO}\n')
        self.assertEqual(code, 1, output)
        self.assertEqual(output.count('<tag-message>:1: GitHub token'), 1, output)
        self.assertEqual(output.count('leak.txt:1: personal home path'), 1, output)
        self.assertIn('blocked by 2 finding(s)', output)

class RepositoryGuardTest(unittest.TestCase):
    def test_hooks_run_the_guard(self):
        for hook, command in (('pre-commit', 'publish_guard.py tree'), ('pre-push', 'publish_guard.py push "$1" "$2"')):
            path = ROOT / '.githooks' / hook
            self.assertTrue(os.access(path, os.X_OK), hook)
            self.assertIn(command, path.read_text())

if __name__ == '__main__':
    unittest.main()
