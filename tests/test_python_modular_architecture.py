"""Tests for the embedded python-modular-architecture skill and AST auditor."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / 'skills' / 'python-modular-architecture'
AUDIT_SCRIPT = SKILL_DIR / 'scripts' / 'audit_python_architecture.py'


class PythonModularArchitectureTests(unittest.TestCase):
    def _run_audit(self, target: Path, *extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, '-B', str(AUDIT_SCRIPT), '--root', str(target), '--json', *extra],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_agents_skills_json_registers_skills_dir(self):
        cfg = json.loads((ROOT / '.agents' / 'skills.json').read_text(encoding='utf-8'))
        self.assertEqual(cfg, {'entries': [{'path': 'skills'}]})
        self.assertTrue((ROOT / 'skills').is_dir())
        self.assertFalse((ROOT / '.agents' / 'skills.json').is_symlink())

    def test_skill_frontmatter_and_references_exist(self):
        skill_md = (SKILL_DIR / 'SKILL.md').read_text(encoding='utf-8')
        self.assertTrue(skill_md.startswith('---\n'))
        self.assertIn('name: python-modular-architecture', skill_md)
        self.assertIn('description:', skill_md)
        self.assertLess(len(skill_md.encode('utf-8')), 24_000)
        self.assertTrue((SKILL_DIR / 'references' / 'module-boundaries.md').is_file())
        self.assertTrue(AUDIT_SCRIPT.is_file())

    def test_auditor_catches_line_limit_wildcard_cycle_and_missing_graph_def(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            tools = repo / 'tools'
            tools.mkdir(parents=True)
            (tools / 'big.py').write_text('\n'.join(f'x_{i} = {i}' for i in range(25)) + '\n', encoding='utf-8')
            (tools / 'mod_a.py').write_text('import mod_b\nfrom json import *\n', encoding='utf-8')
            (tools / 'mod_b.py').write_text('import mod_a\n', encoding='utf-8')
            (tools / 'declared.py').write_text('helper = lambda x: x\n', encoding='utf-8')
            (tools / 'maintenance-contract.json').write_text(
                json.dumps({'graphDecoding': {'tools/declared.py': ['required_fn']}}),
                encoding='utf-8',
            )
            res = self._run_audit(repo, '--max-lines', '20', '--check')
            self.assertEqual(res.returncode, 1)
            report = json.loads(res.stdout)
            codes = {item['code'] for item in report['errors']}
            self.assertIn('line-limit-exceeded', codes)
            self.assertIn('wildcard-import', codes)
            self.assertIn('top-level-import-cycle', codes)
            self.assertIn('missing-graph-decoding-def', codes)

    def _repository(self, files):
        repo = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, text in files.items():
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return repo

    def test_unreadable_sources_are_reported_and_the_rest_is_still_audited(self):
        repo = self._repository({
            'tools/empty.py': '', 'tools/broken.py': 'def', 'tools/latin.py': b'# \xff\n',
            'tools/wild.py': 'from json import *\n', 'tools/__pycache__/old.py': 'def',
            'skills/one/scripts/helper.py': 'import wild\n', 'docs/bad.py': 'def', 'docs/latin.py': b'# \xff\n',
            'docs/good.py': 'def load(): pass\n',
            'tools/maintenance-contract.json': json.dumps({'graphDecoding': {
                'docs/absent.py': ['load'], 'docs/bad.py': ['load'], 'docs/latin.py': ['load'], 'docs/good.py': ['load', 'save']}}),
        })
        report = json.loads(self._run_audit(repo).stdout)
        self.assertEqual(sorted((row['code'], row['path']) for row in report['errors']), [
            ('missing-graph-decoding-def', 'docs/good.py'), ('missing-graph-decoding-file', 'docs/absent.py'),
            ('parse-error', 'tools/broken.py'), ('parse-error', 'tools/latin.py'),
            ('syntax-error', 'docs/bad.py'), ('syntax-error', 'docs/latin.py'), ('wildcard-import', 'tools/wild.py')])
        self.assertEqual(report['scanned_files'], 5, 'a cache folder is not source')
        self.assertIn({'path': 'tools/empty.py', 'lines': 0}, report['largest_files'])

    def test_cycles_are_found_through_every_top_level_import_form(self):
        repo = self._repository({
            'tools/a.py': 'from . import b\n',
            'tools/b.py': 'try:\n    import c\nexcept* ValueError:\n    pass\n',
            'tools/c.py': 'if True:\n    from .a import name\n',
            'tools/d.py': 'import typing\nif typing.TYPE_CHECKING:\n    import e\n',
            'tools/e.py': 'import d\nfrom . import unknown\n',
        })
        self.assertEqual(json.loads(self._run_audit(repo).stdout)['cycles'], [['a', 'b', 'c', 'a']])

    def test_a_damaged_contract_is_an_error_and_one_without_graph_rules_is_not(self):
        for contract, codes in (('{', ['invalid-maintenance-contract']), ('{}', [])):
            with self.subTest(contract=contract):
                repo = self._repository({'tools/maintenance-contract.json': contract})
                report = json.loads(self._run_audit(repo).stdout)
                self.assertEqual([row['code'] for row in report['errors']], codes)
        self.assertEqual(json.loads(self._run_audit(self._repository({})).stdout)['scanned_files'], 0)

    def test_text_report_separates_errors_from_warnings(self):
        repo = self._repository({'tools/long.py': 'x = 1\n' * 12, 'tools/wild.py': 'from json import *\n'})
        command = [sys.executable, '-B', str(AUDIT_SCRIPT), '--root', str(repo), '--warn-lines', '10']
        result = subprocess.run([*command, '--check'], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 1)
        self.assertIn('scanned=2 errors=1 warnings=1', result.stdout)
        self.assertIn('WARN  [line-limit-warning] tools/long.py has 12 lines', result.stdout)
        self.assertEqual(result.stderr, 'ERROR [wildcard-import] Wildcard import from json in tools/wild.py:1\n')
        self.assertEqual(subprocess.run(command, capture_output=True, timeout=30).returncode, 0)

    def test_auditor_allows_function_local_imports_and_type_checking(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            tools = repo / 'tools'
            tools.mkdir(parents=True)
            (tools / 'a.py').write_text(
                'from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import b\n'
                'def fn():\n    import b\n    return b\n',
                encoding='utf-8',
            )
            (tools / 'b.py').write_text('import a\n', encoding='utf-8')
            res = self._run_audit(repo, '--max-lines', '100', '--check')
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            report = json.loads(res.stdout)
            self.assertTrue(report['ok'])
            self.assertEqual(report['cycles'], [])

    def test_repository_passes_architecture_audit(self):
        res = self._run_audit(ROOT, '--max-lines', '1200', '--check')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        report = json.loads(res.stdout)
        self.assertTrue(report['ok'])


if __name__ == '__main__':
    unittest.main()
