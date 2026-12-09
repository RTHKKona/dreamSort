# one home for manifest names, pinned to the old behavior

import json
import os
import tempfile
import unittest
import zipfile

from dreamsort.gamebanana.packages import inspect_package_groups
from dreamsort.gamebanana.policy import archive_usable, manifest_at_root
from dreamsort.manifest_files import (READ_ORDER, ROOT_MANIFEST_NAMES,
                                      is_manifest_name, is_root_manifest)
from dreamsort.rules.manifest import MANIFEST_NAMES, find_manifest


def _manifest(mod_id):
    return json.dumps({"manifest_version": 3, "id": mod_id, "name": mod_id})


class ManifestNameTests(unittest.TestCase):
    def test_read_order_keeps_the_documented_priority(self):
        self.assertEqual(MANIFEST_NAMES, [
            "manifest.json", "manifest.txt", "mod.txt", "info.txt",
            "mod.json", "info.json", "plugin.json"])
        self.assertEqual(MANIFEST_NAMES, list(READ_ORDER))
        self.assertEqual(READ_ORDER[:2], ROOT_MANIFEST_NAMES)

    def test_is_manifest_name_ignores_case_and_folders(self):
        self.assertTrue(is_manifest_name("manifest.json"))
        self.assertTrue(is_manifest_name("Manifest.TXT"))
        self.assertTrue(is_manifest_name("romfs/manifest.json"))
        self.assertTrue(is_manifest_name("romfs\\manifest.json"))
        self.assertFalse(is_manifest_name("info.txt"))
        self.assertFalse(is_manifest_name("manifest.jsonc"))

    def test_is_root_manifest_rejects_nested_paths(self):
        self.assertTrue(is_root_manifest("manifest.json"))
        self.assertTrue(is_root_manifest("Manifest.txt"))
        self.assertFalse(is_root_manifest("romfs/manifest.json"))
        self.assertFalse(is_root_manifest("romfs\\manifest.json"))
        self.assertFalse(is_root_manifest(""))

    def test_manifest_at_root_accepts_only_the_two_generated_names(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(manifest_at_root(folder))
            open(os.path.join(folder, "info.txt"), "w").close()
            self.assertFalse(manifest_at_root(folder))
            open(os.path.join(folder, "Manifest.JSON"), "w").close()
            self.assertTrue(manifest_at_root(folder))

    def test_find_manifest_keeps_its_priority(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("info.txt", "manifest.txt", "mod.txt"):
                open(os.path.join(folder, name), "w").close()
            self.assertEqual(os.path.basename(find_manifest(folder)),
                             "manifest.txt")

    def test_archive_usable_goes_through_the_kind(self):
        self.assertTrue(archive_usable("mod.zip"))
        self.assertTrue(archive_usable("mod.7Z"))
        self.assertFalse(archive_usable("mod.txt"))


class GroupManifestMatrixTests(unittest.TestCase):
    # the two old prefix-walkers agreed here; the single helper must too

    def _groups(self, members):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "package.zip")
            with zipfile.ZipFile(path, "w") as archive:
                for name, data in members.items():
                    archive.writestr(name, data)
            return inspect_package_groups(path)

    @staticmethod
    def _group(groups, prefix):
        return next(group for group in groups
                    if group["member_prefix"] == prefix)

    def test_manifest_inside_the_group_owns_it(self):
        groups = self._groups({
            "mod/romfs/data.bin": b"content",
            "mod/manifest.json": _manifest("tester/inside"),
        })
        group = self._group(groups, "mod")
        self.assertTrue(group["has_manifest"])
        self.assertEqual(group["manifest"]["id"], "tester/inside")

    def test_loose_root_manifest_only_proves_the_group_has_one(self):
        groups = self._groups({
            "mod/romfs/data.bin": b"content",
            "manifest.json": _manifest("tester/loose"),
        })
        group = self._group(groups, "mod")
        self.assertTrue(group["has_manifest"])
        self.assertNotIn("manifest", group)

    def test_nested_manifest_is_not_a_root_manifest(self):
        groups = self._groups({"mod/romfs/manifest.json": b"{}"})
        group = self._group(groups, "mod")
        self.assertFalse(group["has_manifest"])

    def test_manifest_in_another_folder_does_not_count(self):
        groups = self._groups({
            "alpha/romfs/data.bin": b"content",
            "beta/manifest.json": _manifest("tester/other"),
        })
        group = self._group(groups, "alpha")
        self.assertFalse(group["has_manifest"])


if __name__ == "__main__":
    unittest.main()
