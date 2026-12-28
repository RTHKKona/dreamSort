# Forge on Recomp: warn and allow instead of blocking

import os
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from dreamsort.rules import forge as rules_forge
from dreamsort.ui.main_window import DreamSortView
from dreamsort.workers.install import InstallWorker


def forge_folder(root, name="forge-v2.0.0"):
    folder = os.path.join(root, name)
    os.makedirs(os.path.join(folder, "exefs"))
    os.makedirs(os.path.join(folder, "romfs", "nativeNX", "forge"))
    with open(os.path.join(folder, "exefs", "subsdk9"), "wb"):
        pass
    return folder


def forge_zip(root, name="forge-v2.0.0.zip"):
    path = os.path.join(root, name)
    with zipfile.ZipFile(path, "w") as handle:
        handle.writestr("forge-v2.0.0/exefs/subsdk9", "")
        handle.writestr("forge-v2.0.0/romfs/nativeNX/forge/.keep", "")
    return path


class ForgeRecompInstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_forge_detection_only_warns_on_recomp(self):
        with tempfile.TemporaryDirectory() as root:
            folder = forge_folder(root)
            archive = forge_zip(root)
            self.assertTrue(rules_forge.install_is_forge(folder))
            self.assertTrue(rules_forge.install_is_forge(archive))
            for mode in ("recomp", "Recomp", " recomp "):
                self.assertTrue(rules_forge.warns_install(mode, folder))
                self.assertTrue(rules_forge.warns_install(mode, archive))
            for mode in ("ryujinx", "eden", None, ""):
                self.assertFalse(rules_forge.warns_install(mode, folder))

    def test_forge_install_hits_skip_engine_modules(self):
        with tempfile.TemporaryDirectory() as root:
            folder = forge_folder(root)
            hits = DreamSortView._forge_install_hits(
                [folder], [[{"install_kind": "module"}]])
            self.assertEqual(hits, [])
            hits = DreamSortView._forge_install_hits(
                [folder], [[{"install_kind": "mod"}]])
            self.assertEqual(hits, ["forge-v2.0.0"])

    def test_worker_commits_forge_only_when_confirmed(self):
        with tempfile.TemporaryDirectory() as root:
            staging = forge_folder(root, "staging")
            target = os.path.join(root, "mods")
            os.makedirs(target)
            worker = InstallWorker([])
            job = {"dest": staging, "commit": {
                "target_dir": target, "dest_name": "Forge",
                "install_kind": "mod", "forbid_forge": True}}
            with self.assertRaises(ValueError):
                worker._commit_job(job)
            self.assertFalse(os.path.exists(os.path.join(target, "Forge")))
            job["commit"]["allow_forge"] = True
            destination = worker._commit_job(job)
            self.assertEqual(destination, os.path.join(target, "Forge"))
            self.assertTrue(os.path.isfile(os.path.join(
                destination, "exefs", "subsdk9")))

    def test_install_check_warns_and_allows_on_confirm(self):
        result = {"forge": ["forge-v2.0.0.zip"], "scripts": [], "trimmed": [],
                  "packs": [], "pack_errors": []}
        context = {"items": [], "gb_meta": {}, "target_dir": "",
                   "groups_per_item": []}
        view = SimpleNamespace(
            _closing=False, _install_context=context,
            _build_install_jobs=Mock(), _cancel_install=Mock(),
            _set_state=Mock())
        with patch("dreamsort.ui.view.install.dialogs.ForgeOnRecompDialog.ask",
                   return_value=True) as ask, \
                patch("dreamsort.ui.view.install.app_logging.warning"):
            DreamSortView._on_install_checked(view, result)
        ask.assert_called_once_with(view, ["forge-v2.0.0.zip"])
        self.assertTrue(context.get("allow_forge"))
        view._build_install_jobs.assert_called_once_with(context)
        view._cancel_install.assert_not_called()

    def test_install_check_cancels_when_warning_declined(self):
        result = {"forge": ["forge-v2.0.0.zip"], "scripts": [], "trimmed": [],
                  "packs": [], "pack_errors": []}
        context = {"items": [], "gb_meta": {}, "target_dir": "",
                   "groups_per_item": []}
        view = SimpleNamespace(
            _closing=False, _install_context=context,
            _build_install_jobs=Mock(), _cancel_install=Mock(),
            _set_state=Mock())
        with patch("dreamsort.ui.view.install.dialogs.ForgeOnRecompDialog.ask",
                   return_value=False), \
                patch("dreamsort.ui.view.install.app_logging.warning"):
            DreamSortView._on_install_checked(view, result)
        self.assertNotIn("allow_forge", context)
        view._build_install_jobs.assert_not_called()
        view._cancel_install.assert_called_once()
        self.assertIn("Install cancelled",
                      view._cancel_install.call_args.args[0])

    def test_install_jobs_carry_the_confirmation_flag(self):
        with tempfile.TemporaryDirectory() as root:
            folder = forge_folder(root)
            target = os.path.join(root, "mods")
            os.makedirs(target)
            view = SimpleNamespace(
                mode="recomp", _install_staging=[], progress_header=Mock(),
                progress_detail=Mock(), progress_bar=Mock(),
                _on_install_finished=Mock(), _on_install_error=Mock(),
                _on_install_progress=Mock(),
                _recomp_cheat_archive_pack=lambda _item: {})
            context = {"items": [folder], "target_dir": target,
                       "gb_meta": {}, "allow_forge": True}
            with patch("dreamsort.ui.view.install.run_worker") as run:
                DreamSortView._build_install_jobs(view, context)
            worker = run.call_args.args[1]
            commit = worker.jobs[0]["commit"]
            self.assertTrue(commit["forbid_forge"])
            self.assertTrue(commit["allow_forge"])


if __name__ == "__main__":
    unittest.main()