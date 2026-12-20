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
    def test_manifest_helpers_and_priorities(self):
        self.assertEqual(MANIFEST_NAMES, [
            "manifest.json", "manifest.txt", "mod.txt", "info.txt",
            "mod.json", "info.json", "plugin.json"])
        self.assertEqual(MANIFEST_NAMES, list(READ_ORDER))
        self.assertEqual(READ_ORDER[:2], ROOT_MANIFEST_NAMES)

        for name in ("manifest.json", "Manifest.TXT",
                     "romfs/manifest.json", "romfs\\manifest.json"):
            self.assertTrue(is_manifest_name(name), name)
        for name in ("info.txt", "manifest.jsonc"):
            self.assertFalse(is_manifest_name(name), name)
        for name in ("manifest.json", "Manifest.txt"):
            self.assertTrue(is_root_manifest(name), name)
        for name in ("romfs/manifest.json", "romfs\\manifest.json", ""):
            self.assertFalse(is_root_manifest(name), name)

        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(manifest_at_root(folder))
            open(os.path.join(folder, "info.txt"), "w").close()
            self.assertFalse(manifest_at_root(folder))
            open(os.path.join(folder, "Manifest.JSON"), "w").close()
            self.assertTrue(manifest_at_root(folder))

        with tempfile.TemporaryDirectory() as folder:
            for name in ("info.txt", "manifest.txt", "mod.txt"):
                open(os.path.join(folder, name), "w").close()
            self.assertEqual(os.path.basename(find_manifest(folder)),
                             "manifest.txt")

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

    def test_group_manifest_rules(self):
        cases = (
            ("inside",
             {"mod/romfs/data.bin": b"content",
              "mod/manifest.json": _manifest("tester/inside")},
             "mod", True, "tester/inside"),
            ("loose_root",
             {"mod/romfs/data.bin": b"content",
              "manifest.json": _manifest("tester/loose")},
             "mod", True, None),
            ("nested_not_root",
             {"mod/romfs/manifest.json": b"{}"},
             "mod", False, None),
            ("other_folder",
             {"alpha/romfs/data.bin": b"content",
              "beta/manifest.json": _manifest("tester/other")},
             "alpha", False, None),
        )
        for name, members, prefix, has_manifest, manifest_id in cases:
            with self.subTest(case=name):
                group = self._group(self._groups(members), prefix)
                self.assertEqual(group["has_manifest"], has_manifest)
                if manifest_id is None:
                    self.assertNotIn("manifest", group)
                else:
                    self.assertEqual(group["manifest"]["id"], manifest_id)


if __name__ == "__main__":
    unittest.main()