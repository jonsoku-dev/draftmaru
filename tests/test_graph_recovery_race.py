import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests import test_graph_recovery as recovery_tests


class GraphRecoveryRaceTests(unittest.TestCase):
    def test_recovery_retains_bytes_saved_after_the_last_target_stat(self):
        case = recovery_tests.GraphRecoveryTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        journal = case.interrupted_publish(web_exists=True)
        fixture = case.fixture
        before_journal = journal.read_bytes()
        before_graph = fixture.path.read_bytes()
        editor = fixture.directory / "editor.tmp"
        replacement = b"newer bytes saved by an independent editor\n"
        editor.write_bytes(replacement)
        original_stat = os.stat
        target_path = fixture.web.resolve()

        def replace_after_stat(path, *args, **kwargs):
            result = original_stat(path, *args, **kwargs)
            addressed_target = os.fspath(path) == os.fspath(target_path) or (
                path == fixture.web.name and kwargs.get("dir_fd") is not None
            )
            if addressed_target and editor.exists():
                os.replace(editor, fixture.web)
            return result

        refusal = None
        with patch.object(os, "stat", side_effect=replace_after_stat):
            try:
                recovery_tests.graph_tests.recover_projection(journal)
            except ValueError as error:
                refusal = error
        self.assertFalse(editor.exists(), "the editor must save during the recovery window")
        candidates = [fixture.web, *fixture.directory.glob(".graph-recovery-*/tokens.mjs")]
        self.assertIn(replacement, [path.read_bytes() for path in candidates],
                      "recovery must retain bytes from a racing editor")
        self.assertIsInstance(refusal, ValueError)
        self.assertEqual(fixture.path.read_bytes(), before_graph)
        self.assertEqual(journal.read_bytes(), before_journal)
        if fixture.web.read_bytes() != replacement:
            retained = next(path for path in candidates if path.read_bytes() == replacement)
            self.assertEqual(retained.parent.stat().st_mode & 0o777, 0o700)
            self.assertIn(str(retained), str(refusal))


if __name__ == "__main__":
    case = GraphRecoveryRaceTests("test_recovery_retains_bytes_saved_after_the_last_target_stat")
    try:
        case.test_recovery_retains_bytes_saved_after_the_last_target_stat()
    finally:
        case.doCleanups()
