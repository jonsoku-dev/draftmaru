import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch


script = Path(__file__).resolve().parents[1] / "tools/run_local.py"
sys.path[:0] = [str(script.parent), str(script.parents[1] / 'skills/draftmaru/scripts')]
spec = importlib.util.spec_from_file_location("figma_flow_example", script)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


@unittest.skipUnless(shutil.which("node"), "requires Node to execute the bundled example")
class ExampleRunnerTests(unittest.TestCase):
    def test_delivers_views_and_refuses_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            runner.run_example(out)
            result = json.loads((out / "run.json").read_text())
            self.assertEqual(result["status"], "passed")
            self.assertGreater(result["fresh_node_tests"], 0)
            self.assertEqual(result["browser_evidence"], {"historical": 9, "current": 10})
            self.assertTrue((out / "trace.html").is_file())
            original = (out / "manifest-001.json").read_bytes()
            with self.assertRaises(FileExistsError):
                runner.run_example(out)
            self.assertEqual(original, (out / "manifest-001.json").read_bytes())

if __name__ == "__main__":
    unittest.main()
