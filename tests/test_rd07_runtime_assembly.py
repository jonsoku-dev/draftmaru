"""Publisher assembly and trusted sources share one runtime module list."""
import unittest
from pathlib import Path
import sys
import json

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import figma_workspace as workspace


class RuntimeAssemblyTests(unittest.TestCase):
    def test_publisher_and_trusted_sources_share_the_module_list(self):
        source = (ROOT / 'tools/figma_workspace.py').read_text(encoding='utf-8')
        names = workspace.runtime_module_names()
        self.assertEqual(names, ('workspace_transport.js', 'workspace_control.js', 'workspace_host.js'))
        bridge = ROOT / 'figma-bridge'
        activity_graph = json.loads((ROOT / 'specs/workspace-activity/graph.json').read_text(encoding='utf-8'))
        activity = next(node for node in activity_graph['nodes'] if node['id'] == 'CONTRACT-ACTIVITY-01')
        expected = 'globalThis.WORKSPACE_ACTIVITY_CONTRACT = ' + json.dumps(activity, ensure_ascii=True, allow_nan=False, separators=(',', ':')) + ';\n'
        expected += '\n'.join((bridge / name).read_text(encoding='utf-8') for name in names)
        self.assertEqual(workspace.assemble_shared_runtime(bridge), expected)
        trusted = source[source.index('def trusted_sources'):source.index('def arguments')]
        self.assertIn('runtime_module_names()', trusted)
        publish = source[source.index('def publish'):source.index('def init')]
        self.assertIn('assemble_shared_runtime(bridge)', publish)
        self.assertRegex(workspace.trusted_sources(), r'^[a-f0-9]{64}$')


if __name__ == '__main__':
    unittest.main()
