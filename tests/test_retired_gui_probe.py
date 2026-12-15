from pathlib import Path
import unittest


class RetiredGuiProbeTests(unittest.TestCase):
    def test_retired_gui_probe_is_absent_from_the_release_tree(self):
        root = Path(__file__).resolve().parents[1]
        self.assertFalse((root / 'tools/browser_probes.js').exists(),
                         'retired GUI probe is still included in the release source')
