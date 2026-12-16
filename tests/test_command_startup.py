"""A command starts without loading what only some commands use."""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CommandStartupTests(unittest.TestCase):
    def test_start_loads_no_input_record_code_and_builds_no_network_opener(self):
        code = ('import sys; import figma_control, figma_workspace; from metrics import destinations, feedback; '
                "print('input_effect' in sys.modules, feedback._OPENER, destinations._OPENER)")
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.split(), ['False', 'None', 'None'])

    def test_control_and_workspace_defer_heavy_modules_and_hashes(self):
        code = (
            'import sys, figma_control, figma_workspace; '
            "print("
            "'metrics' in sys.modules, "
            "'plugin_panel' in sys.modules, "
            "'http.client' in sys.modules, "
            "'plugin_startup' in sys.modules, "
            "'LOADED_IMPLEMENTATION' in vars(figma_control), "
            "'LOADED_NATIVE_IMPLEMENTATION' in vars(figma_control))"
        )
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.split(), ['False'] * 6)

    def test_control_lazy_attributes_resolve_and_cache(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        import figma_control
        self.assertEqual(len(figma_control.LOADED_IMPLEMENTATION), 64)
        self.assertEqual(len(figma_control.LOADED_NATIVE_IMPLEMENTATION), 64)
        self.assertIsNotNone(figma_control.Handler)
        self.assertIsNotNone(figma_control.ThreadingHTTPServer)

    def test_each_opener_is_built_once_and_keeps_its_own_handlers(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        from metrics import destinations, feedback
        opener = destinations._opener()
        self.assertIs(destinations._opener(), opener)
        self.assertIsNot(feedback._opener(vars(feedback), feedback._NoRedirect), opener)
        kinds = [type(handler).__name__ for handler in opener.handlers]
        self.assertIn('_NoRedirect', kinds)
        self.assertNotIn('ProxyHandler', kinds)


if __name__ == '__main__':
    unittest.main()
