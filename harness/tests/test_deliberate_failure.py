import unittest


class DeliberateFailure(unittest.TestCase):
    def test_deliberate_failure(self) -> None:
        self.fail("Deliberate failure: proves a failing test turns the run red")
