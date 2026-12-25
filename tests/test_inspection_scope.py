import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class InspectionScopeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        project = self.root / 'project'
        shutil.copytree(ROOT / 'tests/fixtures/local_project', project)
        brief = project / 'brief.md'
        brief.write_text('기존 화면을 검토해 주세요. 앱 개발은 제외합니다.\n')
        self.inputs = ['--init', '--brief', brief, '--graph', project / 'graph.json',
                       '--bindings', project / 'bindings.json']

    def check(self, out, *args):
        return subprocess.run([sys.executable, '-B', ROOT / 'tools/check_project.py', *args, '--out', out],
                              capture_output=True, text=True)

    def test_inspection_survives_manifest_recheck_without_claiming_design_completion(self):
        initial = self.root / 'initial'
        for out, args in [(initial, [*self.inputs, '--intent', 'inspect']),
                          (self.root / 'recheck', [initial / 'manifest-001.json'])]:
            result = self.check(out, *args)
            self.assertEqual(result.returncode, 0, result.stderr)
            summary = json.loads((out / 'summary.json').read_text())
            self.assertEqual(summary['design_intent'], 'inspect')
            self.assertEqual(summary['design_completion'], 'not-claimed')
            self.assertEqual(summary['acceptance_claim'], 'not-established')
            self.assertIsNone(summary['direction_selection'])

    def test_technical_and_frontend_creation_still_require_admission(self):
        for intent in ('technical', 'create', 'auto'):
            with self.subTest(intent=intent):
                out = self.root / intent
                result = self.check(out, *self.inputs, '--intent', intent)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('WAIT_SELECTION', result.stderr)
                self.assertFalse(out.exists())
