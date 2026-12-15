import unittest
from tests.reproduce_avd_selection import exercise


class SelectedEmulator(unittest.TestCase):
    def test_selection_matrix(self):
        exercise()
