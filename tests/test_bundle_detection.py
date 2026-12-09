# bundle detection: one archive or folder holding many complete mods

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
    with open(os.path.join(path, "manifest.json"), "w",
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

    def test_mutual_conflicts_make_alternatives(self):
        groups = [{"install_kind": "mod",
                   "manifest": {"id": "a", "conflicts": {"b": "*"}}},
                  {"install_kind": "mod",
                   "manifest": {"id": "b", "conflicts": {"a": "*"}}}]
        self.assertTrue(groups_are_alternatives(groups))

    def test_one_shared_page_is_enough_without_conflicts(self):
        groups = [{"install_kind": "mod",
                   "manifest": {"id": "a", "page_url": "p"}},
                  {"install_kind": "mod",
                   "manifest": {"id": "b", "page_url": "p"}}]
        self.assertTrue(groups_are_alternatives(groups))

    def test_separate_mods_are_not_alternatives(self):
        groups = [{"install_kind": "mod",
                   "manifest": {"id": "a", "page_url": "p1"}},
                  {"install_kind": "mod",
                   "manifest": {"id": "b", "page_url": "p2"}}]
        self.assertFalse(groups_are_alternatives(groups))

    def test_module_group_blocks_the_predicate(self):
        groups = [{"install_kind": "mod", "manifest": {"id": "a"}},
                  {"install_kind": "module", "manifest": {"id": "b"}}]
        self.assertFalse(groups_are_alternatives(groups))

    def test_folder_bundle_is_detected(self):
        _bundle(self.root)
        groups = inspect_package_groups(self.root)
        self.assertEqual(len(groups), 2)
        self.assertTrue(all(group["manifest"]["id"] for group in groups))
        self.assertTrue(groups_are_alternatives(groups))
        self.assertEqual(sorted(exclusive_bundle_names(self.root)),
                         ["01 - Alpha", "01 - Alphabeta"])

    def test_single_mod_is_not_a_bundle(self):
        _write_mod(self.root, "Only", "only")
        self.assertEqual(exclusive_bundle_names(self.root), [])

    def test_unrelated_mods_are_not_exclusive(self):
        # two complete mods that never mention each other can share a folder
        _write_mod(self.root, "One", "one", page="https://gamebanana.com/mods/1")
        _write_mod(self.root, "Two", "two", page="https://gamebanana.com/mods/2")
        self.assertEqual(exclusive_bundle_names(self.root), [])

    def test_zip_bundle_matches_the_folder(self):
        _bundle(self.root)
        archive = os.path.join(tempfile.mkdtemp(), "bundle.zip")
        with zipfile.ZipFile(archive, "w") as handle:
            for base, _dirs, files in os.walk(self.root):
                for name in files:
                    full = os.path.join(base, name)
                    handle.write(full, os.path.relpath(full, self.root))
        groups = inspect_package_groups(archive)
        self.assertEqual(len(groups), 2)
        self.assertTrue(groups_are_alternatives(groups))

    @unittest.skipIf(py7zr is None, "py7zr is not installed")
    def test_seven_zip_extracts_only_the_chosen_prefix(self):
        _bundle(self.root)
        archive = os.path.join(tempfile.mkdtemp(), "bundle.7z")
        with py7zr.SevenZipFile(archive, "w") as handle:
            handle.writeall(self.root, "Pack")
        target = tempfile.mkdtemp()
        # "01 - Alpha" is a string prefix of "01 - Alphabeta"
        safe_extract(archive, target, member_prefix="Pack/01 - Alpha")
        self.assertTrue(os.path.isfile(os.path.join(target, "manifest.json")))
        self.assertTrue(os.path.isdir(os.path.join(target, "romfs")))
        leaks = [name for name in os.listdir(target) if "Alphabeta" in name]
        self.assertEqual(leaks, [])


if __name__ == "__main__":
    unittest.main()
