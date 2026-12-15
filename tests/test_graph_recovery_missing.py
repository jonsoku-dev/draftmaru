import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests import test_graph_sync as graph_tests


class MissingProjectionTests(unittest.TestCase):
    def test_removed_projection_is_rejected_before_graph_publication(self):
        fixture = graph_tests.GraphSyncTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        graph_tests.emit_web_module(fixture.path, fixture.web)
        before = fixture.path.read_bytes()
        expected_web = hashlib.sha256(fixture.web.read_bytes()).hexdigest()
        output = fixture.directory / "missing-projection"

        def remove_before_publishing(*args, **kwargs):
            if kwargs.get("web_module") == fixture.web:
                fixture.web.unlink()
            return graph_tests.update_graph_values(*args, **kwargs)

        refusal = None
        with patch("graph_sync.update_graph_values", side_effect=remove_before_publishing):
            try:
                graph_tests.import_values(fixture.path, fixture.pairing,
                                          fixture.changed("b/size/button", 24), fixture.web, output, True,
                                          expected_web_sha256=expected_web)
            except (RuntimeError, ValueError) as error:
                refusal = error
        self.assertEqual(fixture.path.read_bytes(), before)
        self.assertFalse(fixture.web.exists())
        self.assertIsInstance(refusal, ValueError, "removed projection must be a stale input, not a recovery failure")
        self.assertIn("stale web projection", str(refusal))

    def test_noop_staging_drift_does_not_admit_a_recovery_journal(self):
        fixture = graph_tests.GraphSyncTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        graph_tests.emit_web_module(fixture.path, fixture.web)
        before_web = fixture.web.read_bytes()
        output = fixture.directory / "noop-drift"

        def merge_then_edit(*args):
            updates = graph_tests.merge_roots(*args)
            graph = graph_tests.load_graph(fixture.path)
            graph_tests.update_graph_values(fixture.path, {"b/space/padding-16": 30}, graph.source_sha256)
            return updates

        with patch("graph_sync.merge_roots", side_effect=merge_then_edit):
            with self.assertRaisesRegex(ValueError, "stale graph"):
                graph_tests.import_values(fixture.path, fixture.pairing, fixture.focused, fixture.web, output, True)
        self.assertFalse((output / "recovery.json").exists(), "staging drift must not prepare a recovery journal")
        self.assertEqual(fixture.web.read_bytes(), before_web)


if __name__ == "__main__":
    for name in ("test_removed_projection_is_rejected_before_graph_publication",
                 "test_noop_staging_drift_does_not_admit_a_recovery_journal"):
        case = MissingProjectionTests(name)
        try:
            getattr(case, name)()
        finally:
            case.doCleanups()
