"""The test launcher gives each run its own configuration folder and leaves no process behind."""
import contextlib
import io
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1]
TOOL = SOURCE / 'tools/test_env.py'
sys.path.insert(0, str(SOURCE / 'tools'))
import test_env


class TestEnvironmentTests(unittest.TestCase):
    def run_main(self, *argv):
        err = io.StringIO()
        with patch.object(test_env, 'warn_without_hooks'), contextlib.redirect_stderr(err):
            return test_env.main(list(argv)), err.getvalue()

    def python(self, code, *argv):
        return self.run_main(sys.executable, '-c', code, *argv)

    def test_usage_missing_command_and_exit_codes(self):
        self.assertEqual((2, 'Usage: test_env.py COMMAND [ARG ...]\n'), self.run_main())
        code, message = self.run_main(str(SOURCE / 'no-such-command'))
        self.assertEqual(127, code)
        self.assertIn('test_env: ', message)
        self.assertEqual((7, ''), self.python('raise SystemExit(7)'))
        if os.name == 'posix':
            self.assertEqual((128 + signal.SIGKILL, ''), self.python('import os, signal; os.kill(os.getpid(), signal.SIGKILL)'))

    def test_command_gets_an_empty_config_folder_that_is_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / 'out'
            code = "import os, pathlib, sys; p = pathlib.Path(os.environ['XDG_CONFIG_HOME']); pathlib.Path(sys.argv[1]).write_text(f'{p}\\n{list(p.iterdir())}')"
            self.assertEqual((0, ''), self.python(code, str(out)))
            folder, content = out.read_text().splitlines()
        self.assertNotEqual(os.environ.get('XDG_CONFIG_HOME'), folder)
        self.assertEqual('[]', content)
        self.assertFalse(Path(folder).exists())

    @unittest.skipUnless(os.name == 'posix', 'uses process groups')
    def test_terminating_the_launcher_stops_the_command(self):
        code = 'import os, time; print(os.getpid(), flush=True); time.sleep(30)'
        with subprocess.Popen([sys.executable, '-B', str(TOOL), sys.executable, '-c', code], stdout=subprocess.PIPE, text=True) as launcher:
            child = int(launcher.stdout.readline())
            launcher.send_signal(signal.SIGTERM)
            self.assertEqual(128 + signal.SIGTERM, launcher.wait(timeout=10))
        deadline = time.monotonic() + 5
        with self.assertRaises(ProcessLookupError):
            while time.monotonic() < deadline:
                os.kill(child, 0)

    def test_hook_reminder_never_stops_a_test_run(self):
        for loaded, expected in ((lambda: 'turn the hooks on', 'test_env: turn the hooks on\n'), (lambda: None, ''), (lambda: 1 / 0, '')):
            spec = types.SimpleNamespace(loader=types.SimpleNamespace(exec_module=lambda module, loaded=loaded: setattr(module, 'hooks_reminder', loaded)))
            with (self.subTest(expected=expected), patch.object(test_env.importlib.util, 'spec_from_file_location', return_value=spec),
                  patch.object(test_env.importlib.util, 'module_from_spec', return_value=types.SimpleNamespace()),
                  contextlib.redirect_stderr(io.StringIO()) as err):
                test_env.warn_without_hooks()
            self.assertEqual(expected, err.getvalue())


if __name__ == '__main__':
    unittest.main()
