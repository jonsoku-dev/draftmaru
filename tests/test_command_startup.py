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
        self.assertIs(figma_control.SCHEMA, local_endpoint.CONTROL_SCHEMA)
        self.assertIs(web_design.valid_png, web_design_media.valid_png)

    def test_input_effect_defers_design_analyzers_and_bridge(self):
        code = (
            'import sys, input_effect; '
            "print("
            "'design_directions' in sys.modules, "
            "'design_system' in sys.modules, "
            "'figma_bridge' in sys.modules)"
        )
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.split(), ['False'] * 3)

    def test_metrics_package_defers_hub_adapters_and_network_modules(self):
        code_emit = (
            'import sys, metrics; '
            "assert metrics.emit_cli_source_event('/nonexistent-workspace', 'workspace', {}) is False; "
            "print("
            "'metrics.hub' in sys.modules, "
            "'metrics.adapters' in sys.modules, "
            "'urllib.request' in sys.modules, "
            "'http.client' in sys.modules)"
        )
        result = subprocess.run([sys.executable, '-B', '-c', code_emit], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.split(), ['False'] * 4)
        code_hub = (
            'import sys, metrics; _ = metrics.MetricsHub; '
            "print('urllib.request' in sys.modules, 'http.client' in sys.modules)"
        )
        result = subprocess.run([sys.executable, '-B', '-c', code_hub], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.split(), ['False', 'False'])
        sys.path.insert(0, str(ROOT / 'tools'))
        import metrics
        for name in metrics.__all__:
            self.assertIsNotNone(getattr(metrics, name), name)

    def test_workspace_prepare_discover_defers_control_metrics_and_design_analyzers(self):
        code = (
            'import json, sys, tempfile\n'
            'from pathlib import Path\n'
            'import figma_workspace as ws\n'
            'with tempfile.TemporaryDirectory() as tmp:\n'
            '    root = Path(tmp)\n'
            '    assigned = root / "assigned.json"\n'
            '    assigned.write_text(\'{"id":"12345"}\')\n'
            '    ws.init(root / "ws", assigned)\n'
            '    ws.prepare(root / "ws", "d0", "d0", "discover", ["--file-key", "fixturefile", "--page-id", "12:1"])\n'
            '    no_input = ["figma_control", "metrics", "input_effect", "design_directions", "design_system", "figma_bridge", "urllib.request"]\n'
            '    first = [name in sys.modules for name in no_input]\n'
            '    import input_effect\n'
            '    page = root / "index.html"\n'
            '    page.write_text("<h1>A</h1>")\n'
            '    rec = {"schema": input_effect.RESULT_SCHEMA, "channels": {"html": {"assets": []}}, '
            '"sources": [{"path": "index.html", "sha256": input_effect.digest(page.read_bytes())}]}\n'
            '    ws.prepare(root / "ws", "d1", "d1", "discover", ["--file-key", "fixturefile", "--page-id", "12:1"], '
            'input_record=rec, input_root=root)\n'
            '    with_input = ["figma_control", "metrics", "design_directions", "design_system", "figma_bridge", "urllib.request"]\n'
            '    second = [name in sys.modules for name in with_input]\n'
            '    print(json.dumps({"first": first, "second": second}))\n'
        )
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        import json
        observed = json.loads(result.stdout)
        self.assertEqual(observed['first'], [False] * 7)
        self.assertEqual(observed['second'], [False] * 6)

    def test_affected_tests_defers_audit_sandbox_and_subprocess_modules(self):
        code = (
            'import sys, affected_tests; '
            "print("
            "'safe_node_tests' in sys.modules, "
            "'audit_project' in sys.modules, "
            "'audit_dependencies' in sys.modules, "
            "'audit_brief' in sys.modules, "
            "'subprocess' in sys.modules)"
        )
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.split(), ['False'] * 5)

    def test_figma_draft_defers_http_panel_and_design_analyzers(self):
        code = (
            'import sys, figma_draft; '
            "print("
            "'http.server' in sys.modules, "
            "'design_directions' in sys.modules, "
            "'design_quality' in sys.modules, "
            "'plugin_panel' in sys.modules, "
            "'report_appearance' in sys.modules, "
            "'draft_foundation_audit' in sys.modules, "
            "'draft_token_plan' in sys.modules, "
            "'embedded_assets' in sys.modules, "
            "'annotation_contract' in sys.modules, "
            "'specification_contract' in sys.modules, "
            "'zipfile' in sys.modules)"
        )
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.split(), ['False'] * 11)
        sys.path.insert(0, str(ROOT / 'tools'))
        import figma_draft
        self.assertIsNotNone(figma_draft.DraftReceiver)
        self.assertIs(figma_draft.DraftReceiver, figma_draft.DraftReceiver)
        self.assertIsNotNone(figma_draft.design_directions)

    def test_figma_follow_defers_control_graph_and_subprocess_on_import_and_manage(self):
        code = (
            'import io, json, sys, tempfile\n'
            'from contextlib import redirect_stdout\n'
            'from pathlib import Path\n'
            'import figma_follow\n'
            'on_import = [m in sys.modules for m in ("figma_control", "figma_workspace", "graph_design_system", "conditional_publish", "subprocess")]\n'
            'with tempfile.TemporaryDirectory() as tmp:\n'
            '    sd = Path(tmp) / "state"\n'
            '    sd.mkdir(mode=0o700)\n'
            '    running = sd / "running.json"\n'
            '    running.write_text(json.dumps({"instance": "a", "scope": {"file_key": "f", "page_id": "1:2"}, "pid": 1}))\n'
            '    running.chmod(0o600)\n'
            '    with redirect_stdout(io.StringIO()):\n'
            '        figma_follow.manage("latest", ["--state-dir", str(sd)])\n'
            '        figma_follow.manage("status", ["--state-dir", str(sd)])\n'
            'on_manage = [m in sys.modules for m in ("figma_control", "graph_design_system", "conditional_publish", "relay_view")]\n'
            'print(json.dumps({"on_import": on_import, "on_manage": on_manage}))\n'
        )
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        import json
        observed = json.loads(result.stdout)
        self.assertEqual(observed['on_import'], [False] * 5)
        self.assertEqual(observed['on_manage'], [False] * 4)
        sys.path.insert(0, str(ROOT / 'tools'))
        import figma_follow
        self.assertIsNotNone(figma_follow.control)
        self.assertIs(figma_follow.control, figma_follow.control)
        self.assertIsNotNone(figma_follow.workspace)

    def test_design_evidence_and_traceable_handoff_defer_control_and_workspace(self):
        code = (
            # dataclasses loads ast by itself from Python 3.14; count only what these modules add.
            'import sys, dataclasses; loaded = set(sys.modules); import design_evidence, traceable_handoff; '
            "assert design_evidence.drift_kind({'reason': 'overlap'}) == 'overlap'; "
            "assert design_evidence.claims({}) == {}; "
            "rep = traceable_handoff.evaluate({'nodes': [], 'edges': []}, {}, None, {'manifest_sha256': '0'*64}, None, {'inputs': {'graph': {'sha256': '0'*64}}}, None, ()); "
            "assert rep['status'] == 'incomplete'; "
            "print("
            "'figma_control' in sys.modules, "
            "'figma_workspace' in sys.modules, "
            "'asset_exchange_io' in sys.modules, "
            "'ast' in set(sys.modules) - loaded, "
            "'subprocess' in sys.modules)"
        )
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.split(), ['False'] * 5)

    def test_figma_control_help_defers_metrics_package(self):
        code = (
            'import contextlib, io, sys, figma_control\n'
            'for argv in (["--help"], ["setup-status", "--help"]):\n'
            '    buf = io.StringIO()\n'
            '    with contextlib.redirect_stdout(buf):\n'
            '        try:\n'
            '            figma_control.main(argv)\n'
            '        except SystemExit as exc:\n'
            '            assert exc.code == 0\n'
            '    assert "metrics" in buf.getvalue() or argv[0] == "setup-status"\n'
            'print("metrics" in sys.modules, "metrics.cli" in sys.modules, '
            '"urllib.request" in sys.modules, "http.client" in sys.modules)\n'
        )
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.split(), ['False'] * 4)

    def test_metrics_cli_destinations_feedback_and_registry_defer_hub_and_network(self):
        code = (
            'import contextlib, io, json, sys, tempfile\n'
            'from pathlib import Path\n'
            'from metrics import cli, destinations, feedback, registry\n'
            'on_import = [m in sys.modules for m in ('
            '"metrics.hub", "metrics.adapters", "metrics.ports", "metrics.types", "metrics.config", '
            '"metrics.secrets", "urllib.request", "http.client", "platform", "uuid")]\n'
            'with tempfile.TemporaryDirectory() as tmp:\n'
            '    ws = Path(tmp) / "ws"\n'
            '    ws.mkdir(mode=0o700)\n'
            '    import argparse\n'
            '    parser = argparse.ArgumentParser()\n'
            '    cli.register_metrics_subparser(parser.add_subparsers(dest="command", required=True))\n'
            '    args = parser.parse_args(["metrics", "destination", "list", "--workspace", str(ws)])\n'
            '    rc, out = cli.run_metrics_cli(args)\n'
            '    assert rc == 0 and json.loads(out) == {"destinations": []}\n'
            'after_dest = [m in sys.modules for m in ("metrics.hub", "metrics.adapters", "urllib.request", "http.client")]\n'
            'print(json.dumps({"on_import": on_import, "after_dest": after_dest}))\n'
        )
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', capture_output=True, text=True, check=True)
        import json
        observed = json.loads(result.stdout)
        self.assertEqual(observed['on_import'], [False] * 10)
        self.assertEqual(observed['after_dest'], [False] * 4)
        sys.path.insert(0, str(ROOT / 'tools'))
        from metrics import cli as metrics_cli, destinations, feedback
        self.assertIsNotNone(metrics_cli.MetricsHub)
        self.assertIsNotNone(metrics_cli.default_registry)
        self.assertIsNotNone(metrics_cli.feedback)
        self.assertIsNotNone(destinations.SecretResolver)
        self.assertIsNotNone(feedback._NoRedirect)
        self.assertIn('unknown', feedback.GAP_REASONS)


if __name__ == '__main__':
    unittest.main()
