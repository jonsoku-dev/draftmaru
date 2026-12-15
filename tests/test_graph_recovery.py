import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests import test_graph_sync as graph_tests


class GraphRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = graph_tests.GraphSyncTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def interrupted_publish(self, *, web_exists, after_web_write=False):
        fixture = self.fixture
        if web_exists:
            graph_tests.emit_web_module(fixture.path, fixture.web)
        pairing = json.dumps(fixture.pairing, sort_keys=True)
        output = fixture.directory / "interrupted"

        def fail_web(path, raw):
            if Path(path) == fixture.web:
                if after_web_write:
                    graph_tests._atomic_write(path, raw)
                raise OSError("injected web publication failure")
            return graph_tests._atomic_write(path, raw)

        with patch("graph_design_system._atomic_write", side_effect=fail_web):
            with self.assertRaisesRegex(RuntimeError, "recover"):
                graph_tests.import_values(fixture.path, fixture.pairing,
                                          fixture.changed("b/size/button", 24), fixture.web, output, True)
        self.assertEqual(json.dumps(fixture.pairing, sort_keys=True), pairing)
        saved = json.loads(fixture.path.read_bytes())
        self.assertEqual(saved["design_system"]["tokens"]["b/size/button"]["value"], 24)
        return output / "recovery.json"

    def test_interrupted_recovery_preserves_a_newer_web_file(self):
        journal = self.interrupted_publish(web_exists=True, after_web_write=True)
        fixture = self.fixture
        replacement = b"// A separate editor replaced the projection after interruption.\n"
        fixture.web.write_bytes(replacement)
        graph_before, journal_before = fixture.path.read_bytes(), journal.read_bytes()

        refusal = None
        try:
            graph_tests.recover_projection(journal)
        except ValueError as error:
            refusal = error
        self.assertEqual(fixture.web.read_bytes(), replacement, "recovery must preserve a newer web projection")
        self.assertIsInstance(refusal, ValueError)
        self.assertIn("stale web projection", str(refusal))
        self.assertEqual(fixture.path.read_bytes(), graph_before)
        self.assertEqual(journal.read_bytes(), journal_before)

    def test_recovery_without_an_original_web_file_is_idempotent(self):
        journal = self.interrupted_publish(web_exists=False)
        fixture = self.fixture
        first = graph_tests.recover_projection(journal)
        desired = fixture.web.read_bytes()
        artifacts = (journal, fixture.web, fixture.path)
        before = tuple((path.read_bytes(), path.stat().st_ino) for path in artifacts)
        self.assertEqual(graph_tests.recover_projection(journal), first)
        self.assertEqual(tuple((path.read_bytes(), path.stat().st_ino) for path in artifacts), before)
        self.assertEqual(fixture.web.read_bytes(), desired)
        self.assertFalse(first["pairing_advanced"])

    def test_recovery_rejects_a_new_file_when_the_original_was_absent(self):
        journal = self.interrupted_publish(web_exists=False)
        self.fixture.web.write_bytes(b"new local projection\n")
        with self.assertRaisesRegex(ValueError, "stale web projection"):
            graph_tests.recover_projection(journal)
        self.assertEqual(self.fixture.web.read_bytes(), b"new local projection\n")

    def test_legacy_journal_uses_its_original_web_snapshot(self):
        journal = self.interrupted_publish(web_exists=True)
        legacy = json.loads(journal.read_bytes())
        legacy.pop("web_before_sha256", None)
        journal.write_text(json.dumps(legacy))
        self.assertTrue(graph_tests.recover_projection(journal)["recovered"])
        self.assertIn("24px", self.fixture.web.read_text())


if __name__ == "__main__":
    case = GraphRecoveryTests("test_interrupted_recovery_preserves_a_newer_web_file")
    case.setUp()
    try:
        case.test_interrupted_recovery_preserves_a_newer_web_file()
    finally:
        case.doCleanups()
