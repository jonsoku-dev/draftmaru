"""Use the same admission result for an installed local tool and the process that executes it."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import plugin_startup as startup


class ProductDispatchTests(unittest.TestCase):
    def test_blocked_workflow_never_executes_local_target(self):
        for state in ('blocked', 'ready'):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / 'tools').mkdir()
                (root / 'tools/sample.py').write_text('import pathlib, sys\npathlib.Path(sys.argv[1]).write_text(sys.argv[2])')
                output = root / 'result'
                args = ['require', '--workspace', directory, '--figma-access', 'allowed', '--',
                        'tools/sample.py', str(output), 'value with spaces']
                with patch.object(startup, 'ROOT', root), patch.object(startup, 'HostAdapter'), \
                        patch.object(startup, 'require', return_value={'status':state}), \
                        contextlib.redirect_stdout(io.StringIO()):
                    code = startup.main(args)
                if state == 'blocked':
                    self.assertNotEqual(0, code)
                    self.assertFalse(output.exists())
                else:
                    self.assertEqual(0, code)
                    self.assertEqual('value with spaces', output.read_text())

    def test_launch_rejects_external_program(self):
        with self.assertRaises(SystemExit) as failure, contextlib.redirect_stderr(io.StringIO()):
            startup.main(['require', '--', '../outside.py'])
        self.assertNotEqual(0, failure.exception.code)


if __name__ == '__main__':
    unittest.main()
