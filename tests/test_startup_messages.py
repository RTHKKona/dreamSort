# startup message tests

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import qInstallMessageHandler, qWarning  # noqa: E402

from dreamsort.ui import theme  # noqa: E402


class QtMessageTests(unittest.TestCase):
    def test_warning_without_stderr_does_not_raise(self):
        # a windowed exe has sys.stderr == None; Qt warnings must not kill it
        previous = qInstallMessageHandler(None)
        saved = sys.stderr
        sys.stderr = None
        try:
            theme._silence_inherited_dpi_notice()
            qWarning("dreamSort startup test warning")
        finally:
            sys.stderr = saved
            qInstallMessageHandler(previous)


if __name__ == "__main__":
    unittest.main()
