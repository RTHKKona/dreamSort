# single-instance greeting tests

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dreamsort.main import _live_greeting  # noqa: E402


class GreetingTests(unittest.TestCase):
    def test_windowed_instance_is_live(self):
        self.assertTrue(_live_greeting("ready pid=42 visible=1 platform=windows"))

    def test_offscreen_instance_is_not_live(self):
        # a headless smoke test must never absorb a real launch
        self.assertFalse(_live_greeting("ready pid=42 visible=1 platform=offscreen"))

    def test_minimal_instance_is_not_live(self):
        self.assertFalse(_live_greeting("ready pid=42 visible=1 platform=minimal"))

    def test_hidden_window_is_not_live(self):
        self.assertFalse(_live_greeting("ready pid=42 visible=0 platform=windows"))

    def test_garbage_is_not_live(self):
        self.assertFalse(_live_greeting(""))
        self.assertFalse(_live_greeting("pong"))


if __name__ == "__main__":
    unittest.main()
