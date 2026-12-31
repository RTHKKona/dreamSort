# title-id auto-find and bundle detection tests

from types import SimpleNamespace
from unittest.mock import patch
import json
import os
import shutil
import tempfile
import unittest
import zipfile

from dreamsort.gamebanana.packages import (exclusive_bundle_names,
                                           groups_are_alternatives,
                                           inspect_package_groups)
from dreamsort.helpers.archive import safe_extract
from dreamsort.manifest_files import PRIMARY_MANIFEST_NAME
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

try:
    import py7zr
except ImportError:  # optional backend
    py7zr = None

MANIFEST = {
    "manifest_version": 3,
    "id": "tester/%s",
    "name": "Variant %s",
    "version": "1.0",
    "gamebananalink": "https://gamebanana.com/mods/1",
    "requires": {},
    "conflicts": {},
}


def _manifest(slug, conflicts=()):
    data = dict(MANIFEST)
    data["id"] = MANIFEST["id"] % slug
    data["name"] = "Variant %s" % slug
    data["conflicts"] = {ref: "*" for ref in conflicts}
    return data


def _write_mod(root, folder, slug, conflicts=(), page=None):
    path = os.path.join(root, folder)
    os.makedirs(os.path.join(path, "romfs", "nativeNX", "partial", folder))
    data = _manifest(slug, conflicts)
    if page:
        data["gamebananalink"] = page
    with open(os.path.join(path, PRIMARY_MANIFEST_NAME), "w",
              encoding="utf-8") as handle:
        json.dump(data, handle)
    with open(os.path.join(path, "romfs", "nativeNX", "partial", folder,
                           "x.arc"), "wb") as handle:
        handle.write(folder.encode("utf-8") * 8)


def _bundle(root):
    # two flavours that declare each other; "01 - Alpha" is also a string
    # prefix of "01 - Alphabeta", the case that breaks a directory-prefix match
    _write_mod(root, "01 - Alpha", "alpha", ["tester/alphabeta"])
    _write_mod(root, "01 - Alphabeta", "alphabeta", ["tester/alpha"])


class BundleDetectionTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="ds_bundle_")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_alternative_predicates(self):
        groups = [{"install_kind": "mod",
                   "manifest": {"id": "a", "conflicts": {"b": "*"}}},
                  {"install_kind": "mod",
                   "manifest": {"id": "b", "conflicts": {"a": "*"}}}]
        self.assertTrue(groups_are_alternatives(groups))
        groups = [{"install_kind": "mod",
                   "manifest": {"id": "a", "page_url": "p"}},
                  {"install_kind": "mod",
                   "manifest": {"id": "b", "page_url": "p"}}]
        self.assertTrue(groups_are_alternatives(groups))
        groups = [{"install_kind": "mod",
                   "manifest": {"id": "a", "page_url": "p1"}},
                  {"install_kind": "mod",
                   "manifest": {"id": "b", "page_url": "p2"}}]
        self.assertFalse(groups_are_alternatives(groups))
        groups = [{"install_kind": "mod", "manifest": {"id": "a"}},
                  {"install_kind": "module", "manifest": {"id": "b"}}]
        self.assertFalse(groups_are_alternatives(groups))

    def test_folder_and_zip_bundle_detection(self):
        _bundle(os.path.join(self.root, "folder"))
        folder_root = os.path.join(self.root, "folder")
        groups = inspect_package_groups(folder_root)
        self.assertEqual(len(groups), 2)
        self.assertTrue(all(group["manifest"]["id"] for group in groups))
        self.assertTrue(groups_are_alternatives(groups))
        self.assertEqual(sorted(exclusive_bundle_names(folder_root)),
                         ["01 - Alpha", "01 - Alphabeta"])

        single = os.path.join(self.root, "single")
        os.makedirs(single)
        _write_mod(single, "Only", "only")
        self.assertEqual(exclusive_bundle_names(single), [])

        unrelated = os.path.join(self.root, "unrelated")
        os.makedirs(unrelated)
        # two complete mods that never mention each other can share a folder
        _write_mod(unrelated, "One", "one",
                   page="https://gamebanana.com/mods/1")
        _write_mod(unrelated, "Two", "two",
                   page="https://gamebanana.com/mods/2")
        self.assertEqual(exclusive_bundle_names(unrelated), [])

        archive_root = tempfile.mkdtemp(dir=self.root)
        archive = os.path.join(archive_root, "bundle.zip")
        with zipfile.ZipFile(archive, "w") as handle:
            for base, _dirs, files in os.walk(folder_root):
                for name in files:
                    full = os.path.join(base, name)
                    handle.write(full, os.path.relpath(full, folder_root))
        groups = inspect_package_groups(archive)
        self.assertEqual(len(groups), 2)
        self.assertTrue(groups_are_alternatives(groups))

    @unittest.skipIf(py7zr is None, "py7zr is not installed")
    def test_seven_zip_extracts_only_the_chosen_prefix(self):
        _bundle(self.root)
        archive = os.path.join(self.root, "bundle.7z")
        with py7zr.SevenZipFile(archive, "w") as handle:
            handle.writeall(self.root, "Pack")
        target = os.path.join(self.root, "out")
        # "01 - Alpha" is a string prefix of "01 - Alphabeta"
        safe_extract(archive, target, member_prefix="Pack/01 - Alpha")
        self.assertTrue(os.path.isfile(
            os.path.join(target, PRIMARY_MANIFEST_NAME)))
        self.assertTrue(os.path.isdir(os.path.join(target, "romfs")))
        leaks = [name for name in os.listdir(target) if "Alphabeta" in name]
        self.assertEqual(leaks, [])

if __name__ == "__main__":
    unittest.main()
