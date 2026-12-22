"""The everyday commands never write into the installed package and never run compiled code from a shared place."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLIS = ('design_craft', 'design_kit', 'design_lint', 'design_ops', 'design_ops_coverage', 'design_patterns', 'design_preview',
        'figma_control', 'figma_workspace')


class PackageBytesTests(unittest.TestCase):
    def test_commands_leave_no_bytecode_even_without_the_b_flag(self):
        with tempfile.TemporaryDirectory() as folder:
            package, temp = Path(folder).resolve() / 'package', Path(folder).resolve() / 'tmp'
            temp.mkdir()
            for name in ('tools', 'library', 'specs'):
                shutil.copytree(ROOT / name, package / name, ignore=shutil.ignore_patterns('__pycache__', 'node_modules'))
            shutil.copy2(ROOT / 'plugin.json', package / 'plugin.json')
            env = {key: value for key, value in os.environ.items() if key not in ('PYTHONDONTWRITEBYTECODE', 'PYTHONPYCACHEPREFIX')}
            for name in CLIS:
                # What the sandbox can write, such as TMPDIR, must never hold code that a command outside the sandbox runs.
                done = subprocess.run([sys.executable, '-v', str(package / 'tools' / f'{name}.py'), '--help'], cwd=package,
                                      env={**env, 'TMPDIR': str(temp)}, capture_output=True, text=True)
                with self.subTest(command=name):
                    self.assertEqual(done.returncode, 0, done.stderr[-2000:])
                    self.assertEqual([path.name for path in Path(folder).rglob('*.pyc')], [])
                    self.assertNotIn(str(temp), done.stderr)


if __name__ == '__main__':
    unittest.main()
