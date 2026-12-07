# dialog filter tests

import ast
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication  # noqa: E402

from dreamsort.ui import dialogs  # noqa: E402

DIALOGS_PY = Path(dialogs.__file__)


class FilterStringTests(unittest.TestCase):
    def test_pairs_become_qt_filter(self):
        self.assertEqual(
            dialogs._filter_string([("Mod archives", "*.zip *.7z"),
                                    ("All files", "*.*")]),
            "Mod archives (*.zip *.7z);;All files (*.*)")

    def test_plain_string_passes_through(self):
        self.assertEqual(dialogs._filter_string("JSON (*.json)"), "JSON (*.json)")


class StaticArgTests(unittest.TestCase):
    # Qt static methods take a str filter, never a list of (label, glob)
    def test_pick_open_files_sends_str(self):
        with patch.object(dialogs, "QFileDialog") as dialog:
            dialog.getOpenFileNames.return_value = (["a.zip"], "")
            files = dialogs.pick_open_files(
                None, "t", [("Mod archives", "*.zip *.7z")])
        self.assertEqual(files, ["a.zip"])
        self.assertIsInstance(dialog.getOpenFileNames.call_args.args[3], str)

    def test_pick_open_file_sends_str(self):
        with patch.object(dialogs, "QFileDialog") as dialog:
            dialog.getOpenFileName.return_value = ("a.json", "")
            dialogs.pick_open_file(None, "t", [("JSON", "*.json")])
        self.assertIsInstance(dialog.getOpenFileName.call_args.args[3], str)

    def test_pick_save_file_sends_str(self):
        with patch.object(dialogs, "QFileDialog") as dialog:
            dialog.getSaveFileName.return_value = ("a.json", "")
            dialogs.pick_save_file(None, "t", "a.json", [("JSON", "*.json")])
        self.assertIsInstance(dialog.getSaveFileName.call_args.args[3], str)

    def test_every_static_call_goes_through_helper(self):
        # raw QFileDialog.get* calls would bypass the str conversion
        tree = ast.parse(DIALOGS_PY.read_text(encoding="utf-8"))
        helpers = {"pick_open_files", "pick_open_file", "pick_save_file",
                   "pick_directory"}
        offenders = []
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef) or node.name in helpers:
                continue
            for call in ast.walk(node):
                if (isinstance(call, ast.Call)
                        and isinstance(call.func, ast.Attribute)
                        and isinstance(call.func.value, ast.Name)
                        and call.func.value.id == "QFileDialog"):
                    offenders.append("%s -> %s" % (node.name, call.func.attr))
        self.assertEqual(offenders, [])


class ImportModsDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_pick_archives_opens_picker(self):
        dialog = dialogs.ImportModsDialog(None)
        with patch.object(dialogs, "QFileDialog") as picker:
            picker.getOpenFileNames.return_value = (["a.zip"], "")
            dialog._pick_archives()
        self.assertIsInstance(picker.getOpenFileNames.call_args.args[3], str)
        self.assertEqual(dialog.result_kind, "archives")
        self.assertEqual(dialog.result_items, ["a.zip"])


if __name__ == "__main__":
    unittest.main()
