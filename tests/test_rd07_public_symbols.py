"""One module defines each control transport function of the runtime."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PublicRuntimeSymbolTests(unittest.TestCase):
    def test_each_transport_function_has_one_definition(self):
        sources = {path.name: path.read_text(encoding='utf-8') for path in (ROOT / 'figma-bridge').glob('*.js')}
        for name, owner in (('controlRequest', 'workspace_transport.js'), ('controlExecute', 'workspace_control.js'),
                            ('workspaceControlTick', 'workspace_control.js')):
            self.assertEqual([file for file, text in sources.items() if 'async function ' + name + '(' in text], [owner])


if __name__ == '__main__':
    unittest.main()
