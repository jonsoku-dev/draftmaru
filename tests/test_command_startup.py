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
            "'plugin_startup' in sys.modules)"
        )
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.split(), ['False'] * 4)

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

    def test_asset_exchange_and_media_defer_control_web_and_network_modules(self):
        code = (
            'import sys, asset_exchange, asset_exchange_io, web_design_media; '
            "print("
            "'figma_control' in sys.modules, "
            "'web_design' in sys.modules, "
            "'web_design_source' in sys.modules, "
            "'urllib.request' in sys.modules, "
            "'http.client' in sys.modules, "
            "'xml.etree.ElementTree' in sys.modules)"
        )
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.split(), ['False'] * 6)

    def test_promote_idea_and_check_project_defer_heavy_phase_modules(self):
        code_promote = (
            'import sys, promote_idea; '
            "print("
            "'check_project' in sys.modules, "
            "'audit_project' in sys.modules, "
            "'safe_node_tests' in sys.modules, "
            "'design_directions' in sys.modules, "
            "'workflow' in sys.modules)"
        )
        result = subprocess.run([sys.executable, '-B', '-c', code_promote], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.split(), ['False'] * 5)
        code_check = (
            'import sys, check_project; '
            "print("
            "'graph_diff' in sys.modules, "
            "'trace_report' in sys.modules, "
            "'native_handoff' in sys.modules, "
            "'design_review' in sys.modules, "
            "'design_directions' in sys.modules, "
            "'app_states' in sys.modules, "
            "'workflow' in sys.modules)"
        )
        result = subprocess.run([sys.executable, '-B', '-c', code_check], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.split(), ['False'] * 7)

    def test_reexported_control_and_media_contracts_keep_single_source_of_truth(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        import figma_control
        import local_endpoint
        import web_design
        import web_design_media
        for name in ('MAX_FILE_KEY_LENGTH', 'FILE_KEY', 'LIFECYCLE_FIELDS', 'PHASES',
                     'identity', 'scope', 'lifecycle_present', 'validate_lifecycle'):
            self.assertIs(getattr(figma_control, name), getattr(local_endpoint, name), name)
        self.assertIs(web_design.valid_png, web_design_media.valid_png)


if __name__ == '__main__':
    unittest.main()
