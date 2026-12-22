"""Task operations, control routes and the trusted source range stay as declared."""
import json
import subprocess
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import figma_control as control_server


class RuntimeBoundaryTraceTests(unittest.TestCase):
    def test_task_operations_routes_and_source_range_are_pinned(self):
        source = (ROOT / 'tools/figma_workspace.py').read_text(encoding='utf-8')
        expected = {
            'review': ['create'],
            'import': ['read', 'import', 'sync', 'native-summary'],
            'discover': ['read', 'native-summary', 'select-node', 'selection-info', 'viewer-history', 'viewer-language'],
            'sync': ['read', 'apply'],
            'native-edit': ['read', 'apply', 'carousel-select', 'carousel-present'],
        }
        policy = json.loads((ROOT / 'library/figma-profile/policy.json').read_bytes())
        self.assertEqual(policy['taskOperations'], expected)
        self.assertEqual(control_server.OPERATIONS, {kind: set(ops) for kind, ops in expected.items()})
        control = (ROOT / 'figma-bridge/workspace_control.js').read_text(encoding='utf-8')
        program = 'const WORKSPACE_PROFILE_POLICY = ' + json.dumps(policy) + ';\n' + control
        actual = subprocess.check_output(['node'], input=program + '\nconsole.log(JSON.stringify(controlAllowed))', text=True)
        self.assertEqual(json.loads(actual), expected)
        self.assertIn("controlRequest('poll'", control)
        self.assertIn("controlRequest('native-started'", control)
        self.assertIn("controlRequest('result'", control)
        self.assertIn("for folder in ('tools', 'figma-bridge', 'library'):", source)
        self.assertIn("path.suffix in {'.py', '.js', '.html', '.css', '.json'}", source)


if __name__ == '__main__':
    unittest.main()
