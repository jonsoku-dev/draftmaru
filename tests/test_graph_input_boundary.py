"""One malformed graph must be refused by all supported graph readers."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'skills/draftmaru/scripts')]

import graph_design_system
import graph_document
import review_graph
import spec_graph_coverage
import ssot
import trace_report


class GraphInputBoundaryTests(unittest.TestCase):
    def test_ambiguous_fields_and_nonfinite_numbers_are_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            graph = Path(temp) / 'graph.json'
            for token, reason in [
                ('"version":1,"version":1', 'Duplicate JSON key'),
                ('"version":1,"meta":{"source":"first","source":"second"}', 'Duplicate JSON key'),
                ('"version":1,"meta":NaN', 'Non-finite JSON number'),
                ('"version":1,"meta":1e400', 'Non-finite JSON number'),
            ]:
                graph.write_text('{' + token + ',"nodes":[],"edges":[]}', encoding='utf-8')
                cli = subprocess.run(
                    [sys.executable, '-B', str(ROOT/'skills/draftmaru/scripts/graph.py'), 'validate', str(graph)],
                    capture_output=True, text=True, check=False,
                )
                self.assertTrue(cli.returncode != 0 and reason in cli.stderr,
                                'The portable graph CLI must reject ambiguous JSON before validation')
                for load in (graph_design_system.load_graph, graph_document.read_json, spec_graph_coverage._load,
                             lambda path: review_graph.project_graph(path, []),
                             lambda path: ssot.read_input(path, ssot.locator(path.parent)),
                             lambda path: trace_report.prepare(path, path)):
                    with self.assertRaisesRegex(ValueError, reason):
                        load(graph)

    def test_the_document_reader_starts_without_the_skills_and_reads_strictly_once_they_are_there(self):
        spec = importlib.util.spec_from_file_location('early_graph_document', graph_document.__file__)
        early = importlib.util.module_from_spec(spec)
        with patch.object(Path, 'is_file', return_value=False):
            spec.loader.exec_module(early)
        self.assertIsNone(early.contract)
        self.assertEqual(early.decode_json(b'{"nodes":[]}'), {'nodes': []})
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON key'):
            early.decode_json(b'{"a":1,"a":2}')


if __name__ == '__main__':
    unittest.main()
