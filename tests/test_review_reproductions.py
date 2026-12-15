from pathlib import Path
import subprocess
import sys
import unittest


class ReviewReproductions(unittest.TestCase):
    def test_review_contracts(self):
        for script in ('reproduce_origin_bytes.py', 'reproduce_review_scope.py',
                       'reproduce_receipt.cjs', 'reproduce_shared_receipt.py'):
            with self.subTest(script=script):
                runner = ['node'] if script.endswith('.cjs') else [sys.executable, '-B']
                subprocess.run([*runner, Path(__file__).with_name(script)], check=True)
