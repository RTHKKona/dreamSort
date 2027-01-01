# release notes staleness check tests

import importlib.util
import io
import pathlib
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch


def load_script():
    root = pathlib.Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "release_notes_check", root / "scripts" / "check_release_notes.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ReleaseNotesCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.check = load_script()

    def test_warns_when_app_files_change_without_notes(self):
        message = self.check.stale_message(
            ["dreamsort/ui/theme.py", "tests/test_helpers.py"], "v8.1.8")
        self.assertIn("v8.1.8", message)
        self.assertIn("RELEASE_NOTES.md", message)

    def test_accepts_notes_update_with_app_changes(self):
        self.assertEqual(self.check.stale_message(
            ["dreamsort/ui/theme.py", "RELEASE_NOTES.md"], "v8.1.8"), "")

    def test_ignores_docs_only_changes(self):
        self.assertEqual(self.check.stale_message(
            ["AUTO-SORT.md", "tests/test_helpers.py"], "v8.1.8"), "")

    def test_main_prints_warning_annotation(self):
        stream = io.StringIO()
        with patch.object(self.check, "changed_files",
                          return_value=["dreamsort/ui/theme.py"]), \
                patch.object(self.check.sys, "argv", ["check", "v8.1.8"]), \
                redirect_stdout(stream):
            code = self.check.main()
        self.assertEqual(code, 0)
        self.assertIn("::warning title=Release notes unchanged::",
                      stream.getvalue())

    def test_main_skips_when_git_is_unavailable(self):
        stream = io.StringIO()
        with patch.object(self.check.subprocess, "run",
                          side_effect=FileNotFoundError("git")), \
                patch.object(self.check.sys, "argv", ["check"]), \
                redirect_stdout(stream):
            code = self.check.main()
        self.assertEqual(code, 0)
        self.assertIn("skipped", stream.getvalue())


if __name__ == "__main__":
    unittest.main()
