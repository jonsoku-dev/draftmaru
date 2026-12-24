from pathlib import Path
import subprocess
import sys
import unittest


class ReviewReproductions(unittest.TestCase):
    def test_review_contracts(self):
        subprocess.run([sys.executable, '-B', Path(__file__).with_name('reproduce_review_scope.py')], check=True)
