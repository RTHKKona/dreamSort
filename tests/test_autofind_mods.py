# title-id filtering for Ryujinx and Eden auto-find

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from dreamsort.ui import main_window as mw
from dreamsort.ui.main_window import DreamSortView


class AutoFindModsTests(unittest.TestCase):
    def make_view(self, mode="ryujinx", exe_path=""):
        view = DreamSortView.__new__(DreamSortView)
        view.mode = mode
        view.emulator = SimpleNamespace(TITLE_ID="0100770008DD8000")
        view.ryujinx_exe_path = exe_path
        view._saved_paths = {}
        view.updated = []
        view.scans = []
        view.statuses = []
        view._update_path_display = view.updated.append
        view.run_scan = lambda: view.scans.append(1)
        view._status = view.statuses.append
        return view

    def test_ryujinx_autofind_selects_and_reports_missing_title(self):
        with tempfile.TemporaryDirectory() as root:
            contents = os.path.join(root, "mods", "contents")
            target = os.path.join(contents, "0100770008dd8000")
            os.makedirs(target)
            os.makedirs(os.path.join(contents, "0100b04011742000"))
            view = self.make_view(exe_path=os.path.join(root, "Ryujinx.exe"))
            with patch.object(mw.dialogs.FolderPickerDialog, "ask") as ask:
                DreamSortView._auto_find_ryujinx_mods(view)
            self.assertEqual(view.updated, [target])
            self.assertEqual(view.scans, [1])
            ask.assert_not_called()

        with tempfile.TemporaryDirectory() as root:
            contents = os.path.join(root, "mods", "contents")
            os.makedirs(os.path.join(contents, "0100b04011742000"))
            home = os.path.join(root, "home")
            os.makedirs(home)
            view = self.make_view(exe_path=os.path.join(root, "Ryujinx.exe"))
            with patch.object(mw.os.path, "expanduser", return_value=home), \
                    patch.dict(mw.os.environ, {"RYUJINX_DATA_DIR": ""}), \
                    patch.object(mw.dialogs, "warn") as warn, \
                    patch.object(mw.dialogs.FolderPickerDialog, "ask") as ask:
                DreamSortView._auto_find_ryujinx_mods(view)
            self.assertEqual(view.updated, [])
            self.assertEqual(view.scans, [])
            warn.assert_called_once()
            ask.assert_not_called()

    def test_eden_autofind_and_default_ryujinx_path(self):
        with tempfile.TemporaryDirectory() as home:
            load = os.path.join(home, "AppData", "Roaming", "eden", "load")
            target = os.path.join(load, "0100770008DD8000")
            os.makedirs(target)
            os.makedirs(os.path.join(load, "0100b04011742000"))
            view = self.make_view(mode="eden")
            with patch.object(mw.os.path, "expanduser", return_value=home), \
                    patch.object(mw.dialogs.FolderPickerDialog, "ask") as ask:
                DreamSortView._auto_find_eden_mods(view)
            self.assertEqual(view.updated, [target])
            self.assertEqual(view.scans, [1])
            ask.assert_not_called()

        with tempfile.TemporaryDirectory() as root:
            contents = os.path.join(root, "mods", "contents")
            target = os.path.join(contents, "0100770008dd8000")
            os.makedirs(target)
            os.makedirs(os.path.join(contents, "0100b04011742000"))
            view = self.make_view(exe_path=os.path.join(root, "Ryujinx.exe"))
            self.assertEqual(DreamSortView._default_path_for_mode(view), target)


if __name__ == "__main__":
    unittest.main()