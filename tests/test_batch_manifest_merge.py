# batch installs where every part carries its own root manifest

import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import py7zr

from dreamsort.gamebanana.packages import inspect_package_groups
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
    # the shipped 5-file shape: main, monsters, three layouts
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
                "hdproject/monsters", "HD Project (Trimmed) Monsters",
                requires={"hdproject/main": ">=1.0"})),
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
                        "page_url": "https://gamebanana.com/mods/737441"},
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
    return results[0], os.path.join(target_dir, LABEL)


class BatchManifestMergeTests(unittest.TestCase):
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
            payloads = [{"archive": path, "entry_id": index + 1}
                        for index, path in enumerate(paths)]
        return _run_install(self.target, paths, groups, payloads)

    def test_maximal_selection_merges_every_part(self):
        result, mod_dir = self.install(["main", "monsters", "layout-a"])
        self.assertEqual(result["errors"], [])
        for relative in ("romfs/nativeNX/main.bin",
                         "romfs/nativeNX/monsters.bin",
                         "romfs/ui/cmn/layout.arc"):
            self.assertTrue(
                os.path.isfile(os.path.join(mod_dir, *relative.split("/"))),
                relative)
        manifest, warnings = read_manifest(mod_dir)
        self.assertEqual(warnings, [])
        self.assertEqual(manifest["id"], "hdproject/main")
        self.assertEqual(manifest["name"], "HD Project (Trimmed) Main")
        self.assertEqual(manifest["requires"], {
            "morerokk/partial-archives": {"version": "*",
                                          "targets": ["game"]},
            "hdproject/main": ">=1.0"})
        self.assertEqual(manifest["conflicts"], {})
        self.assertEqual(manifest["load_after"], ("hdproject/main",))
        self.assertEqual(manifest["description"], "Controller layout A")
        self.assertTrue(
            os.path.isfile(os.path.join(mod_dir, ".dreamsort.json")))
        self.assertEqual(result["done"][0]["entry_ids"], [1, 2, 3])

    def test_monsters_alone_installs_as_its_own_mod(self):
        result, mod_dir = self.install(["monsters"])
        self.assertEqual(result["errors"], [])
        manifest, _warnings = read_manifest(mod_dir)
        self.assertEqual(manifest["id"], "hdproject/monsters")
        self.assertTrue(os.path.isfile(
            os.path.join(mod_dir, "romfs", "nativeNX", "monsters.bin")))

    def test_main_alone_keeps_main_identity(self):
        result, mod_dir = self.install(["main"])
        self.assertEqual(result["errors"], [])
        manifest, _warnings = read_manifest(mod_dir)
        self.assertEqual(manifest["id"], "hdproject/main")

    def test_layout_alone_installs_as_its_own_mod(self):
        result, mod_dir = self.install(["layout-b"])
        self.assertEqual(result["errors"], [])
        manifest, _warnings = read_manifest(mod_dir)
        self.assertEqual(manifest["id"], "hdproject/layouts")
        self.assertTrue(os.path.isfile(
            os.path.join(mod_dir, "romfs", "ui", "cmn", "layout.arc")))

    def test_main_and_monsters_merge_under_main_identity(self):
        result, mod_dir = self.install(["main", "monsters"])
        self.assertEqual(result["errors"], [])
        manifest, _warnings = read_manifest(mod_dir)
        self.assertEqual(manifest["id"], "hdproject/main")
        self.assertEqual(manifest["requires"], {
            "morerokk/partial-archives": {"version": "*",
                                          "targets": ["game"]},
            "hdproject/main": ">=1.0"})
        self.assertTrue(os.path.isfile(
            os.path.join(mod_dir, "romfs", "nativeNX", "monsters.bin")))

    def test_layout_folds_into_main_without_changing_identity(self):
        result, mod_dir = self.install(["main", "layout-b"])
        self.assertEqual(result["errors"], [])
        manifest, _warnings = read_manifest(mod_dir)
        self.assertEqual(manifest["id"], "hdproject/main")
        self.assertEqual(manifest["load_after"], ("hdproject/main",))
        self.assertEqual(manifest["description"], "Controller layout B")
        self.assertTrue(os.path.isfile(
            os.path.join(mod_dir, "romfs", "ui", "cmn", "layout.arc")))

    def test_two_layouts_still_conflict_on_the_payload(self):
        result, mod_dir = self.install(["layout-a", "layout-b"])
        self.assertEqual(len(result["errors"]), 1)
        self.assertTrue(result["errors"][0].startswith(
            "Could not install '%s':\n" % LABEL))
        self.assertIn("Selected archives contain conflicting files:",
                      result["errors"][0])
        self.assertIn("layout.arc", result["errors"][0])
        self.assertFalse(os.path.isdir(mod_dir))

    def test_same_payload_with_different_bytes_still_aborts(self):
        one = os.path.join(self.folder, "guard-one.7z")
        two = os.path.join(self.folder, "guard-two.7z")
        write_archive(one, [
            ("romfs/nativeNX/shared.bin", b"one"),
            ("manifest.json", part_manifest("tester/one", "One")),
        ])
        write_archive(two, [
            ("romfs/nativeNX/shared.bin", b"two"),
            ("manifest.json", part_manifest("tester/two", "Two")),
        ])
        groups = [inspect_package_groups(path, {"category": "Mods"})[0]
                  for path in (one, two)]
        result, mod_dir = _run_install(
            self.target, [one, two], groups,
            [{"archive": one, "entry_id": 1}, {"archive": two, "entry_id": 2}])
        self.assertEqual(len(result["errors"]), 1)
        self.assertIn("shared.bin", result["errors"][0])
        self.assertFalse(os.path.isdir(mod_dir))

    def test_identical_manifests_are_not_rewritten(self):
        text = part_manifest("tester/shared", "Shared")
        one = os.path.join(self.folder, "same-one.7z")
        two = os.path.join(self.folder, "same-two.7z")
        write_archive(one, [("romfs/one.bin", b"one"),
                            ("manifest.json", text)])
        write_archive(two, [("romfs/two.bin", b"two"),
                            ("manifest.json", text)])
        groups = [inspect_package_groups(path, {"category": "Mods"})[0]
                  for path in (one, two)]
        result, mod_dir = _run_install(
            self.target, [one, two], groups,
            [{"archive": one, "entry_id": 1}, {"archive": two, "entry_id": 2}])
        self.assertEqual(result["errors"], [])
        path = os.path.join(mod_dir, "manifest.json")
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), text)

    def test_txt_manifests_merge_by_key(self):
        one = os.path.join(self.folder, "txt-one.7z")
        two = os.path.join(self.folder, "txt-two.7z")
        write_archive(one, [
            ("romfs/one.bin", b"one"),
            ("manifest.txt", "id=tester/base\nname=Base\n"),
        ])
        write_archive(two, [
            ("romfs/two.bin", b"two"),
            ("manifest.txt",
             "id=tester/extra\nversion=2\ndescription=Extra\n"),
        ])
        groups = [inspect_package_groups(path, {"category": "Mods"})[0]
                  for path in (one, two)]
        result, mod_dir = _run_install(
            self.target, [one, two], groups,
            [{"archive": one, "entry_id": 1}, {"archive": two, "entry_id": 2}])
        self.assertEqual(result["errors"], [])
        path = os.path.join(mod_dir, "manifest.txt")
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines(), [
                "id=tester/base", "name=Base", "version=2",
                "description=Extra"])
        manifest, _warnings = read_manifest(mod_dir)
        self.assertEqual(manifest["id"], "tester/base")


class GameBananaSeamTests(unittest.TestCase):
    def test_service_batch_keeps_page_order_and_installs(self):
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
            result, mod_dir = _run_install(target, archives, groups, payloads)
            self.assertEqual(result["errors"], [])
            manifest, _warnings = read_manifest(mod_dir)
            self.assertEqual(manifest["id"], "hdproject/main")
            self.assertEqual(result["done"][0]["entry_ids"],
                             [item["entry_id"] for item in payloads])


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
