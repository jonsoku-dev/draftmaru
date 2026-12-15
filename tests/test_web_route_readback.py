"""Regression for graph-scoped native receipts on multi-screen page imports."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class RouteReadbackTest(unittest.TestCase):
    def test_public_scope_option(self):
        tool = Path(__file__).resolve().parents[1] / 'tools/native_edit.py'
        run = subprocess.run([sys.executable, '-B', str(tool), 'web-design', '--help'],
                             text=True, capture_output=True, check=True)
        self.assertIn('--readback-scope', run.stdout, 'owned screen discovery is unavailable')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph_path = root / 'web-graph.json'
            plan_path = root / 'plan.json'
            graph_path.write_text(json.dumps({
                'version': 1,
                'id': 'scope-fixture',
                'title': 'Scope Fixture',
                'nodes': [{
                    'id': 'WEB-home',
                    'type': 'screen',
                    'title': 'Home',
                    'status': 'observed',
                    'layout': {'width': 390, 'height': 844, 'background': '#ffffff'},
                    'elements': [{
                        'id': 'heading',
                        'kind': 'text',
                        'path': [],
                        'box': {'x': 24, 'y': 40, 'width': 300, 'height': 48},
                        'text': {
                            'characters': 'Hello',
                            'fontFamily': 'Inter',
                            'fontSize': 32,
                            'fontWeight': '700',
                            'color': '#111111',
                        },
                    }],
                }],
                'edges': [],
            }), encoding='utf-8')
            built = subprocess.run(
                [sys.executable, '-B', str(tool), 'web-design',
                 '--graph', str(graph_path), '--file-key', 'fixturefile',
                 '--page-id', '12:1', '--out', str(plan_path),
                 '--readback-scope', 'screens'],
                text=True, capture_output=True,
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            plan = json.loads(plan_path.read_text(encoding='utf-8'))
            self.assertEqual(plan['web_design'].get('readback_scope'), 'screens')
