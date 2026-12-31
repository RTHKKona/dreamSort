# single-group GameBanana archives must strip their wrapper folder on install

import json
import os
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

import py7zr
from PySide6.QtWidgets import QDialog

from dreamsort.gamebanana.packages import inspect_package_groups
from dreamsort.helpers.layout import find_mod_root
from dreamsort.install.commit import commit_mod
from dreamsort.ui.main_window import DreamSortView, MainWindow

JUKEBOX_PROFILE = {
    "mod_id": "603812",
    "name": "MHRisebreak G-Rank Jukebox",
    "category": "Music",
    "super_category": "Mods",
    "author": "Handburger",
    "page_url": "https://gamebanana.com/mods/603812",
}


def write_7z(path, members):
    with py7zr.SevenZipFile(path, "w",
                            filters=[{"id": py7zr.FILTER_COPY}]) as archive:
        for name, data in members:
            archive.writestr(data, name)


def write_zip(path, members):
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members:
            archive.writestr(name, data)


class FakePackageDialog:
    instances = []
    auto_generate = True

    def __init__(self, profile, groups, parent=None, single_selection=False,
                 prompt=None):
        self.groups = groups
        self.selected_groups = [
            dict(group, generate_manifest=(
                self.auto_generate and not group.get("has_manifest", False)))
            for group in (groups[:1] if single_selection else groups)]
        FakePackageDialog.instances.append(self)

    def exec(self):
        return QDialog.Accepted if self.selected_groups else 0

    def deleteLater(self):
        pass


class SingleGroupWrapperTests(unittest.TestCase):
    def setUp(self):
        FakePackageDialog.instances = []
        FakePackageDialog.auto_generate = True

    def run_gb_download(self, archive, profile, target_dir, mode="recomp",
                        context=None):
        payload = {
            "archive": archive,
            "profile": profile,
            "record": {"gb_mod_id": str(profile.get("mod_id") or "")},
            "context": context or {},
        }
        window = SimpleNamespace(
            view=None, _gb_prompting=False, _pending_archives=[],
            _inspect_gb_batch=MainWindow._inspect_gb_batch,
            _on_gb_package_groups=lambda *a: MainWindow._on_gb_package_groups(
                window, *a),
            _resolve_gb_package_groups=lambda *a: (
                MainWindow._resolve_gb_package_groups(window, *a)),
            _choose_gb_groups=lambda *a: MainWindow._choose_gb_groups(
                window, *a))

        def run_sync(_owner, fn, *args, on_done=None, on_error=None):
            on_done(fn(*args))

        def build_jobs(archive_path, meta):
            os.makedirs(target_dir, exist_ok=True)
            items = [archive_path]
            view = window.view
            ctx = {"items": items, "target_dir": target_dir, "gb_meta": meta}
            with patch("dreamsort.ui.view.install.run_worker") as run:
                DreamSortView._build_install_jobs(view, ctx)
            worker = run.call_args.args[1]
            results = []
            worker.finished.connect(results.append)
            worker.work()
            if not results or results[0].get("errors") or not results[0].get("done"):
                self.fail("Install failed: %r" % (results,))
            return results[0]

        view = SimpleNamespace(
            mode=mode, _install_staging=[], progress_header=Mock(),
            progress_detail=Mock(), progress_bar=Mock(),
            _on_install_finished=Mock(), _on_install_error=Mock(),
            _on_install_progress=Mock(), _scanning=False, current_state="idle",
            _recomp_cheat_archive_pack=Mock(return_value=None),
            _status=Mock(), _cancel_install=Mock(),
            _install_downloaded=build_jobs)
        window.view = view
        with patch("dreamsort.ui.main_window.run_in_thread", side_effect=run_sync), \
                patch("dreamsort.ui.main_window.GameBananaPackageDialog",
                      FakePackageDialog):
            MainWindow._prepare_gb_package(window, payload)
        return window

    def test_dot_wrapper_7z_installs_clean_root_and_updates_match(self):
        for mode in ("recomp", "ryujinx"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                archive = os.path.join(temp, "mhrisebreakostmix.7z")
                write_7z(archive, [
                    (".MHRisebreakOSTMix/romfs/nativeNX/eng/arc/result_eng.arc",
                     b"result"),
                    (".MHRisebreakOSTMix/romfs/nativeNX/sound/bgm/map/v07/bgm.stqr",
                     b"bgm"),
                ])
                mods = os.path.join(temp, "mods")
                self.run_gb_download(archive, JUKEBOX_PROFILE, mods, mode=mode)

                installed = os.path.join(mods, "MHRisebreak G-Rank Jukebox")
                self.assertTrue(os.path.isfile(os.path.join(
                    installed, "romfs", "nativeNX", "eng", "arc",
                    "result_eng.arc")))
                self.assertFalse(os.path.exists(
                    os.path.join(installed, ".MHRisebreakOSTMix")))
                with open(os.path.join(installed, "manifest_dreamsort.json"),
                          encoding="utf-8") as handle:
                    manifest = json.load(handle)
                self.assertEqual(manifest["name"],
                                 "MHRisebreak G-Rank Jukebox")
                self.assertEqual(manifest["id"], "gamebanana/mod-603812")
                self.assertEqual(len(FakePackageDialog.instances), 1)
                self.assertFalse(FakePackageDialog.instances[0].groups[0]
                                 ["member_prefix"] == "")

                with open(os.path.join(installed, ".dreamsort.json"),
                          encoding="utf-8") as handle:
                    sidecar = json.load(handle)
                group_ids = [g["id"] for g in inspect_package_groups(archive)]
                self.assertIn(sidecar.get("gb_group_id"), group_ids)

                # follow-up update must match wanted_id with no picker prompt
                FakePackageDialog.instances = []
                with patch("dreamsort.ui.main_window.GameBananaPackageDialog",
                           FakePackageDialog):
                    selected = MainWindow._choose_gb_groups(
                        SimpleNamespace(), {
                            "profile": JUKEBOX_PROFILE,
                            "context": {
                                "update_mod_id": "603812",
                                "gb_group_id": sidecar["gb_group_id"],
                            },
                        }, inspect_package_groups(archive))
                self.assertEqual(len(selected), 1)
                self.assertTrue(selected[0]["generate_manifest"])
                self.assertEqual(FakePackageDialog.instances, [])

    def test_normal_wrapper_single_group_named_after_mod(self):
        for suffix, writer in ((".7z", write_7z), (".zip", write_zip)):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as temp:
                archive = os.path.join(temp, "pack" + suffix)
                writer(archive, [
                    ("CoolWrapper/romfs/nativeNX/file.bin", b"data"),
                ])
                mods = os.path.join(temp, "mods")
                self.run_gb_download(archive, JUKEBOX_PROFILE, mods,
                                     mode="ryujinx")
                installed = os.path.join(mods, "MHRisebreak G-Rank Jukebox")
                self.assertTrue(os.path.isfile(
                    os.path.join(installed, "romfs", "nativeNX", "file.bin")))
                self.assertFalse(os.path.exists(
                    os.path.join(installed, "CoolWrapper")))

    def test_wrapper_manifest_kept_and_picker_skipped(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = os.path.join(temp, "withmanifest.7z")
            write_7z(archive, [
                ("CoolWrapper/manifest_dreamsort.json", json.dumps({
                    "manifest_version": 4, "id": "author/cool",
                    "name": "Original Manifest Name"}) .encode("utf-8")),
                ("CoolWrapper/romfs/nativeNX/file.bin", b"data"),
            ])
            mods = os.path.join(temp, "mods")
            self.run_gb_download(archive, JUKEBOX_PROFILE, mods)
            installed = os.path.join(mods, "MHRisebreak G-Rank Jukebox")
            self.assertEqual(FakePackageDialog.instances, [])
            with open(os.path.join(installed, "manifest_dreamsort.json"),
                      encoding="utf-8") as handle:
                manifest = json.load(handle)
            self.assertEqual(manifest["id"], "author/cool")
            self.assertTrue(os.path.isfile(
                os.path.join(installed, "romfs", "nativeNX", "file.bin")))

    def test_find_mod_root_dot_wrapper_and_manual_commit(self):
        with tempfile.TemporaryDirectory() as temp:
            staging = os.path.join(temp, "staging")
            os.makedirs(os.path.join(staging, ".ds_pull", "decoy", "romfs"))
            with open(os.path.join(staging, ".ds_pull", "decoy", "romfs",
                                  "junk.bin"), "wb") as handle:
                handle.write(b"junk")
            os.makedirs(os.path.join(staging, ".git"))
            wrapper = os.path.join(staging, ".MHRisebreakOSTMix")
            os.makedirs(os.path.join(wrapper, "romfs", "nativeNX"))
            with open(os.path.join(wrapper, "romfs", "nativeNX", "bgm.bin"),
                      "wb") as handle:
                handle.write(b"bgm")

            found = find_mod_root(staging)
            self.assertEqual(os.path.normcase(found["source"]),
                             os.path.normcase(wrapper))
            mods = os.path.join(temp, "mods")
            destination = commit_mod(found["source"], mods, "Jukebox")
            self.assertTrue(os.path.isfile(
                os.path.join(destination, "romfs", "nativeNX", "bgm.bin")))
            self.assertFalse(os.path.exists(
                os.path.join(destination, ".MHRisebreakOSTMix")))
            self.assertFalse(os.path.exists(os.path.join(destination, ".ds_pull")))


if __name__ == "__main__":
    unittest.main()
