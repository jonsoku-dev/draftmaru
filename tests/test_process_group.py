import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))

import process_group  # noqa: E402


@unittest.skipUnless(os.name == 'posix', 'process groups')
class EndGroup(unittest.TestCase):
    def test_a_child_that_missed_the_first_signal_gets_the_next_one(self):
        for gone in (ProcessLookupError, PermissionError):
            process, sent = Mock(pid=7), Mock(side_effect=[None, None, gone])
            with patch.object(process_group.os, 'killpg', sent):
                process_group.end_group(process)
            self.assertEqual([call.args for call in sent.call_args_list], [(7, signal.SIGKILL)] * 3)
            self.assertTrue(process.wait.called)

    def test_the_program_and_its_child_are_gone(self):
        script = 'import subprocess,sys; child=subprocess.Popen(["sleep","60"]); print(child.pid,flush=True); child.wait()'
        with subprocess.Popen([sys.executable, '-c', script], stdout=subprocess.PIPE, text=True, start_new_session=True) as process:
            child = int(process.stdout.readline())
            process_group.end_group(process)
        self.assertEqual(process.returncode, -signal.SIGKILL)
        with self.assertRaises(ProcessLookupError):
            for _ in range(500):  # The system removes the entry of the child a moment later.
                os.kill(child, 0)
                time.sleep(.01)

    def test_a_system_without_groups_ends_the_program_itself(self):
        for running in (None, 0):
            process = Mock(**{'poll.return_value': running})
            with patch.object(process_group.os, 'name', 'nt'):
                process_group.end_group(process)
            self.assertEqual((process.kill.called, process.wait.called), (running is None, True))


if __name__ == '__main__':
    unittest.main()
