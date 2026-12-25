import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class InspectionPathTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir='/tmp' if sys.platform == 'darwin' else None)
        self.addCleanup(temp.cleanup)
        self.alias = Path(temp.name)
        self.physical = self.alias.resolve()
        shutil.copytree(ROOT / 'tests/fixtures/local_project', self.physical / 'project')

    def check(self, out, *args):
        result = subprocess.run([sys.executable, '-B', ROOT / 'tools/check_project.py', *args, '--out', out],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads((out / 'summary.json').read_text())
        self.assertEqual(summary['freshness_status'], 'current')

    def initialize(self, project, out):
        self.check(out, '--init', '--intent', 'inspect', '--brief', project / 'brief.md',
                   '--graph', project / 'graph.json', '--bindings', project / 'bindings.json')
        manifest = json.loads((out / 'manifest-001.json').read_text())
        self.assertEqual(manifest['inputs']['brief']['path'], f'../{project.name}/brief.md')

    def test_mixed_temporary_root_spellings_round_trip(self):
        for name, source, target in [('first', self.physical, self.alias), ('second', self.alias, self.physical)]:
            with self.subTest(name=name):
                self.initialize(source / 'project', target / name)
                self.check(target / (name + '-recheck'), source / name / 'manifest-001.json')

    def test_custom_symlink_remains_the_declared_locator(self):
        link = self.physical / 'linked-project'
        link.symlink_to('project', target_is_directory=True)
        self.initialize(link, self.physical / 'baseline')
