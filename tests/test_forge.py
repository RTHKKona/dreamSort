# Forge detection, requirements, and Recomp install warning tests

import os
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from dreamsort.rules import forge as rules_forge
from dreamsort.rules import sniffer, store
from dreamsort.rules.forge import rules_for_folder
from dreamsort.rules.resolver import validate
from dreamsort.ui.main_window import DreamSortView
from dreamsort.workers.install import InstallWorker

FORGE_ONLY = {
    "id": "test/mod",
    "requires": {"fexty12573/forge": ">=2.0.0"},
}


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

    def test_install_confirmation_flow_and_job_flag(self):
        result = {"forge": ["forge-v2.0.0.zip"], "scripts": [], "trimmed": [],
                  "packs": [], "pack_errors": []}
        for answer in (True, False):
            context = {"items": [], "gb_meta": {}, "target_dir": "",
                       "groups_per_item": []}
            view = SimpleNamespace(
                _closing=False, _install_context=context,
                _build_install_jobs=Mock(), _cancel_install=Mock(),
                _set_state=Mock())
            with patch("dreamsort.ui.view.install.dialogs.ForgeOnRecompDialog.ask",
                       return_value=answer) as ask, \
                    patch("dreamsort.ui.view.install.app_logging.warning"):
                DreamSortView._on_install_checked(view, result)
            ask.assert_called_once_with(view, ["forge-v2.0.0.zip"])
            if answer:
                self.assertTrue(context.get("allow_forge"))
                view._build_install_jobs.assert_called_once_with(context)
                view._cancel_install.assert_not_called()
            else:
                self.assertNotIn("allow_forge", context)
                view._build_install_jobs.assert_not_called()
                view._cancel_install.assert_called_once()
                self.assertIn("Install cancelled",
                              view._cancel_install.call_args.args[0])

        with tempfile.TemporaryDirectory() as root:
            target = os.path.join(root, "mods")
            os.makedirs(target)
            view = SimpleNamespace(
                mode="recomp", _install_staging=[], progress_header=Mock(),
                progress_detail=Mock(), progress_bar=Mock(),
                _on_install_finished=Mock(), _on_install_error=Mock(),
                _on_install_progress=Mock(),
                _recomp_cheat_archive_pack=lambda _item: {})
            context = {"items": [forge_folder(root)], "target_dir": target,
                       "gb_meta": {}, "allow_forge": True}
            with patch("dreamsort.ui.view.install.run_worker") as run:
                DreamSortView._build_install_jobs(view, context)
            commit = run.call_args.args[1].jobs[0]["commit"]
            self.assertTrue(commit["forbid_forge"])
            self.assertTrue(commit["allow_forge"])


class ForgeSnifferTests(unittest.TestCase):
    def test_forge_spellings_expectation_and_validation(self):
        for ref in ("fexty12573/forge", "Forge", "FORGE.NRO", "forge"):
            self.assertTrue(sniffer.is_forge(ref), ref)
        self.assertFalse(sniffer.is_forge("katt404/katlib"))
        self.assertEqual(sniffer.canonical("forge.nro"), sniffer.FORGE_ID)

        self.assertEqual(sniffer.expectation("recomp"), sniffer.PROVIDED)
        self.assertEqual(sniffer.expectation("game"), sniffer.REQUIRED)
        self.assertEqual(sniffer.expectation(None), sniffer.UNKNOWN)

        rules = store.rules_from_manifest(
            {"id": "test/mod",
             "requires": {"fexty12573/forge": ">=2.0.0", "katt404/katlib": "*"},
             "conflicts": {"forge": "*"}}, "recomp")
        self.assertEqual(set(rules.requires), {"katt404/katlib"})
        self.assertEqual(rules.conflicts, {})
        rules = store.rules_from_manifest(FORGE_ONLY, "ryujinx")
        self.assertEqual(rules.requires.get("fexty12573/forge"), ">=2.0.0")
        rules = store.rules_from_manifest(FORGE_ONLY, None)
        self.assertIn("fexty12573/forge", rules.requires)

        provided = sniffer.audit(FORGE_ONLY["requires"], "recomp")
        self.assertEqual([f["kind"] for f in provided], [sniffer.PROVIDED])
        self.assertIn("built into the Recomp", provided[0]["message"])
        required = sniffer.audit(FORGE_ONLY["requires"], "game")
        self.assertEqual([f["kind"] for f in required], [sniffer.REQUIRED])
        rules = {"test/mod": store.rules_from_manifest(FORGE_ONLY, "recomp")}
        self.assertEqual(validate({"test/mod"}, {"test/mod"}, rules), [])

        with tempfile.TemporaryDirectory() as root:
            forge = rules_for_folder(forge_folder(root, "01_forge-v2.0.0"))
            mod = store.rules_from_manifest(FORGE_ONLY, "ryujinx")
            rules = {"fexty12573/forge": forge, "test/mod": mod}
            self.assertEqual(validate(set(rules), set(rules), rules), [])

if __name__ == "__main__":
    unittest.main()
