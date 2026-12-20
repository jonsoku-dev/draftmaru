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
