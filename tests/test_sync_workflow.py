"""Generated workflow files are written from the graph and never replace authored files."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import sync_workflow


class SyncWorkflowTests(unittest.TestCase):
    def run_main(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, 'argv', ['sync_workflow.py', *args]), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = sync_workflow.main()
            except SystemExit as exc:
                code = exc.code
        return code, stdout.getvalue(), stderr.getvalue()

    def test_drift_is_reported_then_regenerated_without_replacing_authored_files(self):
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(sync_workflow, 'ROOT', Path(temp)):
            script, guide = sync_workflow.artifacts()
            code, out, _ = self.run_main('--check')
            self.assertEqual((code, json.loads(out)['drift']), (1, [str(script), str(guide)]))
            code, out, _ = self.run_main()
            self.assertEqual((code, json.loads(out)['generated']), (0, [str(script), str(guide)]))
            self.assertIn('stateDiagram', guide.read_text())
            self.assertEqual(self.run_main('--check')[0], 0)
            script.write_text(script.read_text() + '// edited\n')
            self.assertEqual(self.run_main()[0], 0)
            self.assertEqual(self.run_main('--check')[0], 0)
            script.write_text('// written by hand\n')
            code, _, err = self.run_main()
            self.assertEqual((code, err), (1, f'Refuse to overwrite a non-generated file: {script}\n'))
            self.assertEqual(script.read_text(), '// written by hand\n')


if __name__ == '__main__':
    unittest.main()
