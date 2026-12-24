"""Exercise the public workspace compiler with exact file, page, item and output pins."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class RegisteredAssetTests(unittest.TestCase):
    def test_workspace_prepares_a_signed_export(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            ws = folder / 'workspace'
            identity = folder / 'assigned.json'
            identity.write_text('{"id":"12345"}')
            cli = [sys.executable, '-B', str(ROOT / 'tools/figma_workspace.py')]
            subprocess.run([*cli, 'init', '--workspace', str(ws), '--id-from', str(identity)],
                           check=True, capture_output=True)
            plan = folder / 'plan.json'
            plan.write_text(json.dumps({
                'schema': 'figma-flow-native-edit-plan-v1', 'file_key': 'AssetLab', 'page_id': '0:1',
                'asset_exchange': {'mode': 'export', 'selection': 'current', 'items': [
                    {'node_id': '1:7', 'format': 'SVG', 'filename': 'marker.svg'}]},
            }))
            args = [*cli, 'prepare', '--workspace', str(ws), '--key', 'markers', '--title', 'Trail',
                    '--kind', 'native-edit', '--', '--plan', str(plan)]
            result = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, 'registered Draftmaru must prepare pinned asset exports')
            task, = json.loads((ws / 'catalogue.json').read_text())['tasks']
            self.assertEqual((task['fileKey'], task['pageId']), ('AssetLab', '0:1'))
            bundle = ws / task['artifact_dir'] / task['bundle_relative']
            self.assertEqual(task['input_pins']['--plan'], hashlib.sha256(plan.read_bytes()).hexdigest())
            self.assertEqual((bundle / 'native-edit-plan.json').read_bytes(), plan.read_bytes())
            self.assertIn('asset_receipt', (bundle / 'ui.html').read_text())
            self.assertIn('node.exportAsync(settings)', (bundle / 'code.js').read_text())


if __name__ == '__main__':
    unittest.main()
