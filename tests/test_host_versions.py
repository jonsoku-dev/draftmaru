"""Commands find a Python that fits, and a too old Python or Codex is named."""
import ast
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import host_versions
import publish_guard

RECORD = '#!/bin/sh\necho "$@"\nexit 7\n'


class PythonTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def start(self, *arguments, environment=RECORD, made_with='3.13.3', version=(3, 9), **variables):
        """Start a command as an unsuitable Python would. The stand-in environment prints what it is asked to run."""
        script = self.home / 'command.py'
        script.write_text(f'import sys\nsys.path.insert(0, {str(ROOT / "tools")!r})\nimport host_versions\n'
                          f'sys.version_info = {version}\nhost_versions.PACKAGES = {("absent_package",)!r}\nhost_versions.use_environment()\nprint("here")\n', encoding='utf-8')
        if environment:
            python = self.home / 'draftmaru/venv/bin/python'
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_text(environment, encoding='utf-8')
            python.chmod(0o700)
            (python.parents[1] / 'pyvenv.cfg').write_text(f'home = /usr/bin\nversion = {made_with}\n', encoding='utf-8')
        return subprocess.run([sys.executable, '-B', str(script), *arguments], capture_output=True, text=True,
                              env={**os.environ, 'XDG_DATA_HOME': str(self.home), **variables})

    def test_the_command_goes_on_in_the_environment_of_the_setup(self):
        for version in ((3, 9), (3, 13)):
            result = self.start('--name', 'two words', version=version)
            self.assertEqual((result.returncode, result.stdout), (7, f'-B {self.home}/command.py --name two words\n'), result.stderr)

    def test_it_restarts_only_once(self):
        result = self.start(version=(3, 13), **{host_versions.RESTARTED: '1'})
        self.assertEqual((result.returncode, result.stdout), (0, 'here\n'))

    def test_an_environment_that_does_not_work_here_is_left_alone(self):
        for broken in ({'made_with': '3.12.11'}, {'made_with': '3.14.1'}, {'environment': '\x7fELF of another processor'}):
            with self.subTest(**broken):
                self.assertEqual(self.start(version=(3, 13), **broken).stdout, 'here\n')
                self.assertIn('Python 3.13 or newer is needed', self.start(**broken).stderr)

    def test_finding_the_python_adds_no_file_to_the_installed_folder(self):
        tools = self.home / 'tools'
        shutil.copytree(ROOT / 'tools', tools, ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copy2(ROOT / 'plugin.json', self.home)
        for name in ('library', 'figma-bridge', 'vendor'):
            (self.home / name).symlink_to(ROOT / name)
        env = {key: value for key, value in os.environ.items() if key not in ('PYTHONDONTWRITEBYTECODE', 'PYTHONPYCACHEPREFIX')}
        # These load no other module of the plugin at their start, so before this block they left nothing.
        for name in ('campaign_forms', 'figma_api_inventory', 'figma_follow', 'figma_rest_inventory', 'review_api_coverage',
                     'skill_dependencies', 'web_design_canvas_crop', 'workspace_recipes'):
            with self.subTest(name=name):
                result = subprocess.run([sys.executable, str(tools / f'{name}.py'), '--help'], capture_output=True, text=True, env=env)
                self.assertEqual((result.returncode, list(tools.glob('__pycache__/*'))), (0, []), result.stderr)

    def test_no_command_that_the_documentation_names_adds_a_file_to_the_installed_folder(self):
        # Most commands load other modules of the plugin. Without -B that leaves __pycache__ in the install, and the startup check blocks.
        plain = re.compile(r"""(?:\bpython3|\$PY") (?:[^\s`-]\S*\.py\b|-m unittest\b)|sys\.executable, ['"]tools/""")
        for command in ('python3 tools/graph_sync.py', 'python3 "$TOOLS/design_actions.py" graph', '"$PY" "$PLUGIN_ROOT/tools/graph_sync.py"', 'python3 -m unittest tests.test_graph'):
            self.assertRegex(command, plain)
            self.assertNotRegex(command.replace(' ', ' -B ', 1), plain)
        # The changelog is a record, and vendor/ holds the text of others. The tools print the next command.
        found = [f'{path}: {command}' for path, data in publish_guard.staged_files()
                 if path.endswith('.md') and path != 'CHANGELOG.md' and not path.startswith('vendor/') or path.startswith('tools/') and path.endswith('.py')
                 for command in plain.findall(data.decode('utf-8'))]
        self.assertEqual(found, [])

    def test_without_an_environment_only_the_version_matters(self):
        self.assertEqual(self.start(environment=None, version=(3, 13)).stdout, 'here\n')
        result = self.start(environment=None)
        self.assertEqual((result.returncode, result.stdout), (1, ''))
        self.assertIn('Python 3.13 or newer is needed', result.stderr)
        self.assertIn('tools/quick_setup.py', result.stderr)

    def test_every_command_that_the_skills_and_the_user_documentation_name_uses_it(self):
        contributors = {'oss-inventory.md', 'handover.md', 'release-lineage.md', 'maintenance-verification.md'}
        pages = [*(ROOT / 'skills').rglob('*.md'), *(path for path in (ROOT / 'docs').glob('*.md') if path.name not in contributors)]
        named = {name for path in pages for name in re.findall(r'\b([a-z][a-z0-9_]*\.py)\b', path.read_text(encoding='utf-8'))}
        self.assertGreater(len(named), 60)
        missing = []
        for name in sorted(named - {'quick_setup.py', 'publish_guard.py'}):  # The guard also runs alone, copied into another repository.
            path = ROOT / 'tools' / name
            source = path.read_text(encoding='utf-8') if path.is_file() else ''
            if re.search(r'^if __name__\s*==\s*[\'"]__main__', source, re.M) and 'host_versions.use_environment(' not in source:
                missing.append(name)
        self.assertEqual(missing, [])

    def test_the_first_lines_of_the_setup_are_readable_for_the_python_of_macos(self):
        for name in ('host_versions.py', 'quick_setup.py'):
            ast.parse((ROOT / 'tools' / name).read_text(encoding='utf-8'), feature_version=(3, 9))

    def test_the_packages_are_those_of_the_requirements_file(self):
        rows = [row for row in (ROOT / 'requirements-optional.txt').read_text(encoding='utf-8').splitlines() if row and not row.startswith('#')]
        modules = {'pillow': 'PIL', 'fonttools': 'fontTools'}
        names = [re.match(r'[A-Za-z0-9-]+', row).group().lower() for row in rows]
        self.assertEqual(tuple(modules.get(name, name) for name in names), host_versions.PACKAGES)

    def test_the_documentation_names_the_same_ranges(self):
        def text(version):
            return '.'.join(map(str, version))
        rows = {row.split('|')[1].strip(): row for row in (ROOT / 'docs/installation.md').read_text(encoding='utf-8').splitlines() if ' or newer' in row and row.startswith('|')}
        self.assertIn(f'| {text(host_versions.PYTHON)} or newer | {", ".join(map(text, host_versions.PYTHON_BROKEN))} | {host_versions.PYTHON_TESTED} |', rows['Python'])
        self.assertIn(f'| {text(host_versions.CODEX["plugins"])} or newer |', rows['Codex CLI'])
        chat = rows['Codex CLI, for messages into an open chat']
        self.assertTrue(text(host_versions.CODEX['queue']) in chat and text(host_versions.CODEX['resume']) in chat)
        installer = (ROOT / 'install.sh').read_text(encoding='utf-8')
        self.assertIn(f'sys.version_info < {host_versions.PYTHON} or sys.version_info[:3] == {host_versions.PYTHON_BROKEN[0]}', installer)


class CodexTests(unittest.TestCase):
    def note(self, output, feature='plugins'):
        with tempfile.TemporaryDirectory() as folder:
            codex = Path(folder) / 'codex'
            codex.write_text(f'#!/bin/sh\necho "{output}"\n', encoding='utf-8')
            codex.chmod(0o700)
            with mock.patch.dict(os.environ, {'PATH': folder}):
                return host_versions.codex_note(feature).replace(folder, '')

    def test_only_an_old_codex_is_called_too_old(self):
        self.assertIn('Codex 0.138.9 at /codex is too old', self.note('codex-cli 0.138.9'))
        self.assertEqual(self.note('codex-cli 0.139.0'), 'Codex 0.139.0 at /codex was used.')
        self.assertIn('0.166.0 or newer', self.note('codex-cli 0.150.0', 'resume'))
        self.assertEqual(self.note('codex-cli 2.0.0-beta.1'), 'Codex 2.0.0 at /codex was used.')
        self.assertEqual(self.note('unknown'), '')
        with mock.patch.dict(os.environ, {'PATH': ''}):
            self.assertEqual(host_versions.codex_note(), '')


if __name__ == '__main__':
    unittest.main()
