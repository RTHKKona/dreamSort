# file logging tests

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dreamsort import app_logging  # noqa: E402
from dreamsort.errors import DreamSortError, ErrorCode  # noqa: E402


class LoggingToggleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        app_logging.init_logging(True, log_dir=self.tmp)

    def test_enabled_writes_file(self):
        self.assertTrue(app_logging.is_enabled())
        app_logging.info("hello %s", "world")
        path = app_logging.log_path()
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn("hello world", content)

    def test_disable_keeps_file_but_stops_writes(self):
        app_logging.warning("first")
        path = app_logging.log_path()
        size_before = os.path.getsize(path)

        app_logging.set_enabled(False)
        self.assertFalse(app_logging.is_enabled())
        app_logging.warning("after off")
        # handler detached; file stays on disk, no new content
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(os.path.getsize(path), size_before)

    def test_reenable_appends(self):
        app_logging.set_enabled(False)
        app_logging.set_enabled(True)
        self.assertTrue(app_logging.is_enabled())
        app_logging.info("back on")
        with open(app_logging.log_path(), encoding="utf-8") as handle:
            self.assertIn("back on", handle.read())

    def test_init_replaces_old_log_and_backups(self):
        path = app_logging.log_path()
        app_logging.set_enabled(False)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("old session\n")
        for suffix in (".1", ".2", ".beat"):
            with open(path + suffix, "w", encoding="utf-8") as handle:
                handle.write("old\n")

        app_logging.init_logging(True, log_dir=self.tmp)

        with open(path, encoding="utf-8") as handle:
            content = handle.read()
        self.assertNotIn("old session", content)
        for suffix in (".1", ".2", ".beat"):
            self.assertFalse(os.path.exists(path + suffix))

    def test_log_error_records_code(self):
        err = DreamSortError(ErrorCode.PIXELPACK_DETECTED, context="HD Pixel Pack")
        app_logging.log_error(err)
        with open(app_logging.log_path(), encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn("[E1337]", content)
        self.assertIn("Pixelpack", content)

    def test_crashed_session_log_is_kept_once(self):
        path = app_logging.log_path()
        app_logging.set_enabled(False)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("crash evidence\n")
        with open(app_logging.session_marker_path(path), "w",
                  encoding="utf-8") as handle:
            handle.write("999999")

        app_logging.init_logging(True, log_dir=self.tmp)
        previous = app_logging.previous_log_path(path)
        with open(previous, encoding="utf-8") as handle:
            self.assertIn("crash evidence", handle.read())
        with open(path, encoding="utf-8") as handle:
            self.assertNotIn("crash evidence", handle.read())

        # a clean exit drops the marker, so the next launch drops the copy
        app_logging.shutdown()
        self.assertFalse(os.path.exists(app_logging.session_marker_path(path)))
        app_logging.init_logging(True, log_dir=self.tmp)
        self.assertFalse(os.path.exists(previous))


if __name__ == "__main__":
    unittest.main()
