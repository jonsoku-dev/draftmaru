from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import owned_production_workspace as workspace


class CommittedExampleTest(unittest.TestCase):
    def test_the_manifest_matches_the_committed_files(self):
        self.assertEqual(len(workspace.verify()['inputs']['files']), 9)


if __name__ == '__main__':
    unittest.main()
