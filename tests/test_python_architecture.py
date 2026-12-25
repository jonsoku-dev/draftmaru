from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / 'skills/python-modular-architecture/scripts/audit_python_architecture.py'


def audit(root):
    return subprocess.run([sys.executable, '-B', AUDIT, '--root', root, '--check'], capture_output=True, text=True)


class PythonArchitectureTests(unittest.TestCase):
    def test_a_folder_without_python_files_fails_the_check(self):
        with tempfile.TemporaryDirectory() as folder:
            result = audit(folder)
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn('No Python files', result.stderr)
            tools = Path(folder) / 'tools'
            tools.mkdir()
            (tools / 'one.py').write_text('VALUE = 1\n', encoding='utf-8')
            self.assertEqual(audit(folder).returncode, 0)


if __name__ == '__main__':
    unittest.main()
