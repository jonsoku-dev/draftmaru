"""Exercise the projected CI install command with Knip's nested dependency layout."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINDINGS = ('oxc-parser', 'oxc-resolver')


def write_module(directory, source):
    directory.mkdir(parents=True)
    (directory / 'package.json').write_text('{"type":"module","exports":"./index.js"}')
    (directory / 'index.js').write_text(source)


@unittest.skipUnless(shutil.which('node') and shutil.which('bash'), 'Node and Bash are required')
class PanelInstallTests(unittest.TestCase):
    def test_workflow_install_requires_each_knip_binding(self):
        graph = json.loads((ROOT / 'library/delivery/graph.json').read_text())
        command = graph['inputs']['panelInstall']
        for workflow, count in (('test', 1),):
            lines = (ROOT / graph['workflows'][workflow]['output']).read_text().splitlines()
            self.assertEqual([line.strip().removeprefix('run: ') for line in lines].count(command), count)

        for missing in (*BINDINGS, None):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / 'panel-ui').mkdir()
                knip = root / 'fixture-dependencies' / 'knip'
                write_module(knip, "import 'oxc-parser'; import 'oxc-resolver';")
                for binding in BINDINGS:
                    nested = knip / 'node_modules'
                    package = f'@{binding}/binding-fixture'
                    write_module(nested / binding, f'import "{package}";')
                    if binding != missing:
                        write_module(nested / package, 'export {};')

                npm = root / 'npm'
                npm.write_text('#!/bin/sh\ncp -R fixture-dependencies panel-ui/node_modules\n')
                npm.chmod(0o755)
                env = dict(os.environ, PATH=os.pathsep.join((temporary, os.environ['PATH'])))
                result = subprocess.run(
                    ['bash', '-e', '-c', command + '\ntouch later-step'],
                    cwd=root, env=env, capture_output=True, text=True, timeout=30,
                )
                if missing:
                    assert result.returncode != 0, f'CI panel install accepted a missing Knip binding ({missing})'
                    self.assertIn(f'@{missing}/binding-fixture', result.stderr)
                    self.assertIn('Reinstall panel-ui dependencies with optional packages', result.stderr)
                    self.assertFalse((root / 'later-step').exists())
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertTrue((root / 'later-step').exists())


if __name__ == '__main__':
    PanelInstallTests().test_workflow_install_requires_each_knip_binding()
