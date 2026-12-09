# multi-file GameBanana installs: whole mods stay apart, parts fold together

import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import py7zr

from dreamsort.gamebanana.packages import (batch_holds_separate_mods,
                                           inspect_package_groups,
                                           separate_mod_name)
from dreamsort.gamebanana.service import GameBananaService
from dreamsort.install.merge import merge_manifest_files
from dreamsort.rules.manifest import read_manifest
from dreamsort.ui.main_window import DreamSortView

LABEL = "HD Project (Trimmed)"
PAGE = "https://gamebanana.com/mods/737441"
PART_BYTES = 1024 * 1024


def payload(tag):
    # ~1 MB per part: the uploaded bundle is 500 MB and stays off CI
    return (tag.encode("ascii") * (PART_BYTES // len(tag) + 1))[:PART_BYTES]


def part_manifest(mod_id, name, **extra):
    data = {"manifest_version": 3, "id": mod_id, "name": name,
            "version": "1.0", "page_url": PAGE}
    data.update(extra)
    return json.dumps(data, indent=2)


def write_archive(path, members):
    with py7zr.SevenZipFile(path, "w",
                            filters=[{"id": py7zr.FILTER_COPY}]) as archive:
        for name, data in members:
            archive.writestr(data, name)


def hdproject_parts():
    # the shipped 5-file shape: main, monsters, three layouts, one manifest
    # per file, and the three layouts are flavours of one mod
    parts = [
        ("main", "hdprojectmain-trimmed.7z", [
            ("romfs/nativeNX/main.bin", payload("MAIN")),
            ("manifest.json", part_manifest(
                "hdproject/main", "HD Project (Trimmed) Main",
                requires={"morerokk/partial-archives": {
                    "version": "*", "targets": ["game"]}})),
        ]),
        ("monsters", "hdprojectmonsters-trimmed.7z", [
            ("romfs/nativeNX/monsters.bin", payload("MONSTERS")),
            ("manifest.json", part_manifest(
                "hdproject/monsters", "HD Project (Trimmed) - Monsters",
                requires={"morerokk/partial-archives": {
                    "version": "*", "targets": ["game"]}})),
        ]),
    ]
    for letter in ("a", "b", "c"):
        parts.append(("layout-" + letter, "hdprojectlayout-%s.7z" % letter, [
            ("romfs/ui/cmn/layout.arc", payload("LAYOUT-" + letter.upper())),
            ("manifest.json", part_manifest(
                "hdproject/layouts", "HD Project Layout " + letter.upper(),
                load_after=["hdproject/main"],
                description="Controller layout " + letter.upper())),
        ]))
    return parts


def write_parts(folder):
    os.makedirs(folder, exist_ok=True)
    paths = {}
    for key, filename, members in hdproject_parts():
        path = os.path.join(folder, filename)
        write_archive(path, members)
        paths[key] = path
    return paths


def _run_install(target_dir, paths, groups, payloads=None):
    # the same view surface test_manifest_updates fakes for install jobs
    view = SimpleNamespace(
        mode="ryujinx", _install_staging=[], progress_header=Mock(),
        progress_detail=Mock(), progress_bar=Mock(),
        _on_install_finished=Mock(), _on_install_error=Mock(),
        _on_install_progress=Mock())
    context = {
        "items": list(paths),
        "target_dir": target_dir,
        "gb_meta": {
            "profile": {"mod_id": "737441", "name": LABEL, "files": [],
                        "page_url": PAGE},
            "record": {"gb_mod_id": "737441"},
            "update_dir": None,
            "selected_groups": [groups[0]],
            "batch_groups": groups if payloads else None,
            "batch_payloads": payloads,
        },
    }
    with patch("dreamsort.ui.main_window.run_worker") as run:
        DreamSortView._build_install_jobs(view, context)
    worker = run.call_args.args[1]
    results = []
    worker.finished.connect(results.append)
    worker.work()
    return results[0]


class WholeModsBatchTests(unittest.TestCase):
    # one page, several complete mods: every one of them gets its own folder

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = self._tmp.name
        self.target = os.path.join(self.folder, "mods")
        os.makedirs(self.target)
        self.parts = write_parts(os.path.join(self.folder, "parts"))

    def tearDown(self):
        self._tmp.cleanup()

    def install(self, keys):
        paths = [self.parts[key] for key in keys]
        groups = []
        for path in paths:
            found = inspect_package_groups(path, {"category": "Mods"})
            self.assertEqual(len(found), 1, path)
            groups.append(found[0])
        payloads = None
        if len(paths) > 1:
            payloads = [{"archive": path, "entry_id": index + 1, "record": {
                "gb_mod_id": "737441", "gb_file_id": str(9000 + index),
                "filename": os.path.basename(path)}}
                for index, path in enumerate(paths)]
        return _run_install(self.target, paths, groups, payloads)

    def installed(self, name):
        path = os.path.join(self.target, name)
        self.assertTrue(os.path.isdir(path), name)
        return path

    def test_maximal_selection_installs_every_mod_separately(self):
        result = self.install(["main", "monsters", "layout-a"])
        self.assertEqual(result["errors"], [])
        self.assertEqual(len(result["done"]), 3)
        main = self.installed("HD Project (Trimmed) Main")
        monsters = self.installed("HD Project (Trimmed) - Monsters")
        layout = self.installed("HD Project Layout A")
        self.assertTrue(os.path.isfile(
            os.path.join(main, "romfs", "nativeNX", "main.bin")))
        self.assertTrue(os.path.isfile(
            os.path.join(monsters, "romfs", "nativeNX", "monsters.bin")))
        self.assertTrue(os.path.isfile(
            os.path.join(layout, "romfs", "ui", "cmn", "layout.arc")))
        # each folder keeps its own identity and its own page file
        for path, mod_id in ((main, "hdproject/main"),
                             (monsters, "hdproject/monsters"),
                             (layout, "hdproject/layouts")):
            manifest, warnings = read_manifest(path)
            self.assertEqual(warnings, [])
            self.assertEqual(manifest["id"], mod_id)
        self.assertEqual(
            [job["entry_id"] for job in result["done"]], [1, 2, 3])

    def test_every_folder_tracks_its_own_gamebanana_file(self):
        result = self.install(["monsters", "layout-b"])
        self.assertEqual(result["errors"], [])
        files = []
        for name in ("HD Project (Trimmed) - Monsters", "HD Project Layout B"):
            path = self.installed(name)
            with open(os.path.join(path, ".dreamsort.json"),
                      encoding="utf-8") as handle:
                files.append(json.load(handle)["gb_file_id"])
        self.assertEqual(files, ["9000", "9001"])

    def test_monsters_alone_installs_as_its_own_mod(self):
        result = self.install(["monsters"])
        self.assertEqual(result["errors"], [])
        # alone it keeps the plain page name, like any single archive
        path = os.path.join(self.target, LABEL)
        manifest, _warnings = read_manifest(path)
        self.assertEqual(manifest["id"], "hdproject/monsters")
        self.assertTrue(os.path.isfile(
            os.path.join(path, "romfs", "nativeNX", "monsters.bin")))

    def test_main_alone_keeps_main_identity(self):
        result = self.install(["main"])
        self.assertEqual(result["errors"], [])
        manifest, _warnings = read_manifest(os.path.join(self.target, LABEL))
        self.assertEqual(manifest["id"], "hdproject/main")

    def test_layout_alone_installs_as_its_own_mod(self):
        result = self.install(["layout-b"])
        self.assertEqual(result["errors"], [])
        manifest, _warnings = read_manifest(os.path.join(self.target, LABEL))
        self.assertEqual(manifest["id"], "hdproject/layouts")

    def test_main_and_monsters_keep_both_identities(self):
        result = self.install(["main", "monsters"])
        self.assertEqual(result["errors"], [])
        main, _ = read_manifest(self.installed("HD Project (Trimmed) Main"))
        monsters, _ = read_manifest(
            self.installed("HD Project (Trimmed) - Monsters"))
        self.assertEqual(main["id"], "hdproject/main")
        self.assertEqual(monsters["id"], "hdproject/monsters")
        self.assertNotIn("hdproject/monsters", main.get("requires") or {})

    def test_layout_does_not_fold_into_main(self):
        result = self.install(["main", "layout-a"])
        self.assertEqual(result["errors"], [])
        main, _ = read_manifest(self.installed("HD Project (Trimmed) Main"))
        layout, _ = read_manifest(self.installed("HD Project Layout A"))
        self.assertEqual(main["id"], "hdproject/main")
        self.assertEqual(layout["id"], "hdproject/layouts")
        # the layout keeps its own load order, it is not absorbed as main's
        self.assertEqual(layout["load_after"], ("hdproject/main",))

    def test_two_layout_flavours_still_conflict_on_the_payload(self):
        # both declare hdproject/layouts, so they are one mod in two flavours
        result = self.install(["layout-a", "layout-b"])
        self.assertEqual(len(result["errors"]), 1)
        self.assertTrue(result["errors"][0].startswith(
            "Could not install '%s':\n" % LABEL))
        self.assertIn("Selected archives contain conflicting files:",
                      result["errors"][0])
        self.assertIn("layout.arc", result["errors"][0])
        self.assertFalse(
            os.path.isdir(os.path.join(self.target, "HD Project Layout A")))


class BatchShapeTests(unittest.TestCase):
    # which selections are whole mods and which are parts of one

    def test_whole_mods_are_detected_by_their_own_manifest(self):
        self.assertTrue(batch_holds_separate_mods([
            {"manifest": {"id": "a/one"}}, {"manifest": {"id": "a/two"}}]))

    def test_parts_sharing_one_identity_are_not_separate_mods(self):
        self.assertFalse(batch_holds_separate_mods([
            {"manifest": {"id": "a/one"}}, {"manifest": {"id": "a/one"}}]))

    def test_a_part_without_a_manifest_is_not_a_separate_mod(self):
        self.assertFalse(batch_holds_separate_mods([
            {"manifest": {"id": "a/one"}}, {}]))

    def test_a_single_archive_is_never_split(self):
        self.assertFalse(batch_holds_separate_mods([{"manifest": {"id": "a"}}]))

    def test_names_stay_unique_when_two_mods_share_a_page_name(self):
        taken = set()
        first = separate_mod_name("Page", "Page", {"manifest": {"name": "One"}},
                                  taken)
        taken.add(first)
        second = separate_mod_name("Page", "Page", {"manifest": {"name": "Two"}},
                                   taken)
        taken.add(second)
        third = separate_mod_name("Page", "Page", {}, taken)
        self.assertEqual([first, second], ["One", "Two"])
        self.assertEqual(third, "Page")

    def test_a_part_keeps_the_name_it_would_get_alone(self):
        # this is the real HD Project shape: the archive carries a wrapper
        # folder, so the folder name is what a single install produces
        group = {"name": "HDXboxLayout-Trimmed-1.2",
                 "manifest": {"name": "HD Project Xbox Layout (Trimmed)"}}
        self.assertEqual(
            separate_mod_name("HD Project (Trimmed)",
                              "HD Project (Trimmed) - HDXboxLayout-Trimmed-1.2",
                              group, set()),
            "HD Project (Trimmed) - HDXboxLayout-Trimmed-1.2")


class PartBatchMergeTests(unittest.TestCase):
    # parts of one mod still land in a single folder

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = self._tmp.name
        self.target = os.path.join(self.folder, "mods")
        os.makedirs(self.target)

    def tearDown(self):
        self._tmp.cleanup()

    def install_pair(self, one_members, two_members, record=None):
        one = os.path.join(self.folder, "one.7z")
        two = os.path.join(self.folder, "two.7z")
        write_archive(one, one_members)
        write_archive(two, two_members)
        groups = [inspect_package_groups(path, {"category": "Mods"})[0]
                  for path in (one, two)]
        payloads = [{"archive": one, "entry_id": 1},
                    {"archive": two, "entry_id": 2}]
        result = _run_install(self.target, [one, two], groups, payloads)
        return result, os.path.join(self.target, LABEL)

    def test_parts_sharing_one_identity_fold_into_one_mod(self):
        result, mod_dir = self.install_pair(
            [("romfs/nativeNX/base.bin", b"base"),
             ("manifest.json", part_manifest("tester/base", "Base"))],
            [("romfs/nativeNX/extra.bin", b"extra"),
             ("manifest.json", part_manifest("tester/base", "Base"))])
        self.assertEqual(result["errors"], [])
        manifest, _warnings = read_manifest(mod_dir)
        self.assertEqual(manifest["id"], "tester/base")
        for relative in ("romfs/nativeNX/base.bin", "romfs/nativeNX/extra.bin"):
            self.assertTrue(
                os.path.isfile(os.path.join(mod_dir, *relative.split("/"))))
        self.assertEqual(result["done"][0]["entry_ids"], [1, 2])

    def test_part_without_a_manifest_folds_into_the_one_that_has_it(self):
        result, mod_dir = self.install_pair(
            [("romfs/nativeNX/base.bin", b"base"),
             ("manifest.json", part_manifest("tester/base", "Base"))],
            [("romfs/nativeNX/patch.bin", b"patch")])
        self.assertEqual(result["errors"], [])
        manifest, _warnings = read_manifest(mod_dir)
        self.assertEqual(manifest["id"], "tester/base")
        self.assertTrue(os.path.isfile(
            os.path.join(mod_dir, "romfs", "nativeNX", "patch.bin")))

    def test_same_payload_with_different_bytes_still_aborts(self):
        result, mod_dir = self.install_pair(
            [("romfs/nativeNX/shared.bin", b"one"),
             ("manifest.json", part_manifest("tester/base", "Base"))],
            [("romfs/nativeNX/shared.bin", b"two"),
             ("manifest.json", part_manifest("tester/base", "Base"))])
        self.assertEqual(len(result["errors"]), 1)
        self.assertIn("shared.bin", result["errors"][0])
        self.assertFalse(os.path.isdir(mod_dir))

    def test_identical_manifests_are_not_rewritten(self):
        text = part_manifest("tester/shared", "Shared")
        result, mod_dir = self.install_pair(
            [("romfs/one.bin", b"one"), ("manifest.json", text)],
            [("romfs/two.bin", b"two"), ("manifest.json", text)])
        self.assertEqual(result["errors"], [])
        with open(os.path.join(mod_dir, "manifest.json"),
                  encoding="utf-8") as handle:
            self.assertEqual(handle.read(), text)

    def test_txt_manifests_merge_by_key(self):
        result, mod_dir = self.install_pair(
            [("romfs/one.bin", b"one"),
             ("manifest.txt", "id=tester/base\nname=Base\n")],
            [("romfs/two.bin", b"two"),
             ("manifest.txt", "id=tester/base\nversion=2\n"
                              "description=Extra\n")])
        self.assertEqual(result["errors"], [])
        with open(os.path.join(mod_dir, "manifest.txt"),
                  encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines(), [
                "id=tester/base", "name=Base", "version=2",
                "description=Extra"])
        manifest, _warnings = read_manifest(mod_dir)
        self.assertEqual(manifest["id"], "tester/base")


class GameBananaSeamTests(unittest.TestCase):
    def test_service_batch_keeps_page_order_and_installs_apart(self):
        with tempfile.TemporaryDirectory() as folder:
            parts = write_parts(os.path.join(folder, "parts"))
            target = os.path.join(folder, "mods")
            os.makedirs(target)
            service = GameBananaService()
            service._pump = Mock()
            emitted = []
            service.archive_ready.connect(emitted.append)
            files = [
                {"id": "9001", "name": os.path.basename(parts["main"]),
                 "url": "https://example/main"},
                {"id": "9002", "name": os.path.basename(parts["monsters"]),
                 "url": "https://example/monsters"},
                {"id": "9003", "name": os.path.basename(parts["layout-a"]),
                 "url": "https://example/layout"},
            ]
            profile = {"mod_id": "737441", "name": LABEL, "files": files}
            config = os.path.join(folder, "config.json")
            with patch("dreamsort.gamebanana.service.config_path",
                       return_value=config):
                service.proceed_download({
                    "profile": profile, "file": files[0], "files": files,
                    "context": {"update_mod_id": "737441"}})
                entries = service.entries()
                keys = ("main", "monsters", "layout-a")
                for entry, key in zip(entries, keys):
                    shutil.copyfile(parts[key], entry["dest"])
                    service._on_download_done({
                        "dest": entry["dest"], "job": {
                            "profile": entry["profile"], "file": entry["file"],
                            "context": entry["context"],
                            "entry_id": entry["id"]}})
            self.assertEqual(len(emitted), 1)
            payloads = emitted[0]["batch_payloads"]
            self.assertEqual([item["file"]["id"] for item in payloads],
                             ["9001", "9002", "9003"])
            self.assertEqual(emitted[0]["record"]["gb_file_ids"],
                             ["9001", "9002", "9003"])
            archives = [item["archive"] for item in payloads]
            groups = [inspect_package_groups(path, profile)[0]
                      for path in archives]
            result = _run_install(target, archives, groups, payloads)
            self.assertEqual(result["errors"], [])
            self.assertEqual(len(result["done"]), 3)
            for name, mod_id in (
                    ("HD Project (Trimmed) Main", "hdproject/main"),
                    ("HD Project (Trimmed) - Monsters", "hdproject/monsters"),
                    ("HD Project Layout A", "hdproject/layouts")):
                manifest, _warnings = read_manifest(os.path.join(target, name))
                self.assertEqual(manifest["id"], mod_id)


class MergeHelperTests(unittest.TestCase):
    def test_unparsable_duplicate_keeps_the_first(self):
        with tempfile.TemporaryDirectory() as folder:
            base_dir = os.path.join(folder, "base")
            extra_dir = os.path.join(folder, "extra")
            os.makedirs(base_dir)
            os.makedirs(extra_dir)
            base = os.path.join(base_dir, "manifest.json")
            extra = os.path.join(extra_dir, "manifest.json")
            original = part_manifest("tester/base", "Base")
            with open(base, "w", encoding="utf-8") as handle:
                handle.write(original)
            with open(extra, "w", encoding="utf-8") as handle:
                handle.write("{not json")
            self.assertFalse(merge_manifest_files(base, extra))
            with open(base, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), original)

    def test_oversized_duplicate_keeps_the_first_intact(self):
        with tempfile.TemporaryDirectory() as folder:
            base = os.path.join(folder, "manifest.json")
            extra = os.path.join(folder, "incoming.json")
            original = part_manifest("tester/base", "Base")
            with open(base, "w", encoding="utf-8") as handle:
                handle.write(original)
            with open(extra, "w", encoding="utf-8") as handle:
                handle.write('{"id": "tester/huge", "description": "'
                             + "x" * (128 * 1024) + '"}')
            self.assertFalse(merge_manifest_files(base, extra))
            with open(base, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), original)

    def test_json_merge_keeps_base_scalars_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as folder:
            base = os.path.join(folder, "manifest.json")
            extra = os.path.join(folder, "incoming.json")
            with open(base, "w", encoding="utf-8") as handle:
                handle.write(json.dumps({
                    "id": "tester/base", "name": "Base",
                    "requires": {"tester/x": ">=1"}}))
            with open(extra, "w", encoding="utf-8") as handle:
                handle.write(json.dumps({
                    "id": "tester/extra", "name": "Extra",
                    "requires": {"tester/y": "*"},
                    "conflicts": {"tester/z": "*"}}))
            self.assertTrue(merge_manifest_files(base, extra))
            with open(base, encoding="utf-8") as handle:
                first = handle.read()
            merged = json.loads(first)
            self.assertEqual(merged["id"], "tester/base")
            self.assertEqual(merged["name"], "Base")
            self.assertEqual(merged["requires"],
                             {"tester/x": ">=1", "tester/y": "*"})
            self.assertEqual(merged["conflicts"], {"tester/z": "*"})
            self.assertTrue(merge_manifest_files(base, extra))
            with open(base, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), first)


if __name__ == "__main__":
    unittest.main()
