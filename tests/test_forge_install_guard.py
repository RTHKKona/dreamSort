import os
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from dreamsort.rules import forge
from dreamsort.ui.main_window import DreamSortView
from dreamsort.workers.install import InstallWorker


def forge_tree(root, name="forge-v2.0.0"):
    folder = os.path.join(root, name)
    os.makedirs(os.path.join(folder, "exefs"))
    os.makedirs(os.path.join(folder, "romfs", "nativeNX", "forge"))
    open(os.path.join(folder, "exefs", "subsdk9"), "wb").close()
    return folder


def make_zip(path, entries):
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return path


def forge_entries(prefix=""):
    return [
        (prefix + "exefs/subsdk9", b""),
        (prefix + "romfs/nativeNX/forge/plugins/example.nro", b""),
    ]


class ForgeInstallGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = self.temporary.name

    def test_folder_layouts(self):
        mod = forge_tree(self.root)
        self.assertTrue(forge.install_is_forge(mod))
        self.assertTrue(forge.install_is_forge(self.root))
        self.assertTrue(forge.install_is_forge(self.root, "forge-v2.0.0"))

    def test_container_folder_with_several_mods(self):
        forge_tree(self.root, "Forge-v2.0.1")
        texture = os.path.join(self.root, "Texture Mod")
        os.makedirs(os.path.join(texture, "romfs", "nativeNX", "plugins"))
        self.assertTrue(forge.install_is_forge(self.root))

    def test_non_forge_folder(self):
        folder = os.path.join(self.root, "texture-mod")
        os.makedirs(os.path.join(folder, "romfs", "nativeNX", "plugins"))
        self.assertFalse(forge.install_is_forge(folder))

    def test_only_recomp_blocks(self):
        mod = forge_tree(self.root)
        self.assertTrue(forge.blocks_install("recomp", mod))
        for mode in ("ryujinx", "eden", None, ""):
            self.assertFalse(forge.blocks_install(mode, mod), mode)

    def test_archive_at_root_and_wrapped(self):
        flat = make_zip(os.path.join(self.root, "flat.zip"), forge_entries())
        wrapped = make_zip(os.path.join(self.root, "wrapped.zip"),
                           forge_entries("Forge-v2.0.1/"))
        self.assertTrue(forge.install_is_forge(flat))
        self.assertTrue(forge.install_is_forge(wrapped))

    def test_bundle_only_blocks_the_forge_group(self):
        path = make_zip(os.path.join(self.root, "bundle.zip"), [
            *forge_entries("Forge-v2.0.1/"),
            ("Texture Mod/romfs/nativeNX/plugins/tex.nro", b""),
        ])
        # no group at all: the whole archive is the install
        self.assertTrue(forge.install_is_forge(path))
        self.assertTrue(forge.install_is_forge(path, "Forge-v2.0.1"))
        self.assertFalse(forge.install_is_forge(path, "Texture Mod"))
        self.assertFalse(forge.install_is_forge(
            path, "Texture Mod",
            ["Texture Mod/romfs/nativeNX/plugins/tex.nro"]))

    def test_plugin_and_module_archives_are_not_forge(self):
        plugins = make_zip(os.path.join(self.root, "plugins.zip"), [
            ("MyMod/romfs/nativeNX/plugins/foo.nro", b""),
        ])
        module = make_zip(os.path.join(self.root, "module.zip"), [
            ("engine_modules/my_module/my_module.dll", b""),
        ])
        self.assertFalse(forge.install_is_forge(plugins))
        self.assertFalse(forge.install_is_forge(module))

    def test_ui_checks_respect_the_selected_group(self):
        path = make_zip(os.path.join(self.root, "bundle.zip"), [
            *forge_entries("Forge-v2.0.1/"),
            ("Texture Mod/romfs/nativeNX/plugins/tex.nro", b""),
        ])
        groups = [{"install_kind": "mod", "member_prefix": "Texture Mod"}]
        hits = DreamSortView._forge_install_hits([path], [groups])
        self.assertEqual(hits, [])
        groups = [{"install_kind": "mod", "member_prefix": "Forge-v2.0.1"}]
        hits = DreamSortView._forge_install_hits([path], [groups])
        self.assertEqual(hits, ["bundle.zip"])

    def test_ui_check_skips_modules(self):
        path = make_zip(os.path.join(self.root, "module.zip"), [
            ("engine_modules/my_module/my_module.dll", b""),
        ])
        groups = [{"install_kind": "module"}]
        hits = DreamSortView._forge_install_hits([path], [groups])
        self.assertEqual(hits, [])

    def test_check_stage_reports_forge_on_recomp(self):
        path = make_zip(os.path.join(self.root, "Forge.zip"), forge_entries())
        result = DreamSortView._check_install_items(
            [path], "", False, "recomp", [[]])
        self.assertEqual(result["forge"], ["Forge.zip"])
        result = DreamSortView._check_install_items(
            [path], "", False, "ryujinx", [[]])
        self.assertEqual(result["forge"], [])

    def test_worker_refuses_a_forge_tree_before_commit(self):
        staging = forge_tree(self.root, "staged")
        worker = InstallWorker([])
        job = {"dest": staging, "commit": {
            "target_dir": os.path.join(self.root, "mods"),
            "dest_name": "Forge", "install_kind": "mod",
            "forbid_forge": True,
        }}
        with self.assertRaisesRegex(
                ValueError, "Forge should not be installed on Recomp"):
            worker._commit_job(job)
        destination = os.path.join(self.root, "mods", "Forge")
        self.assertFalse(os.path.exists(destination))

    def test_worker_also_checks_a_multi_mod_container(self):
        # rar archives cannot be listed before extraction
        staging = os.path.join(self.root, "container")
        forge_tree(staging, "Forge")
        other = os.path.join(staging, "Texture Mod")
        os.makedirs(os.path.join(other, "romfs", "nativeNX", "plugins"))
        job = {"dest": staging, "commit": {
            "target_dir": os.path.join(self.root, "mods"),
            "dest_name": "Bundle", "install_kind": "mod",
            "forbid_forge": True,
        }}
        with self.assertRaisesRegex(ValueError, forge.RECOMP_WARNING):
            InstallWorker([])._commit_job(job)
        self.assertFalse(os.path.exists(
            os.path.join(self.root, "mods", "Bundle")))

    def test_ui_warning_cancels_before_any_install_job(self):
        view = SimpleNamespace(
            _closing=False, _install_context={"items": ["forge.zip"]},
            _set_state=Mock(), _cancel_install=Mock(),
            _build_install_jobs=Mock())
        with patch("dreamsort.ui.main_window.dialogs.warn") as warn:
            DreamSortView._on_install_checked(
                view, {"forge": ["forge.zip"]})
        self.assertIn(forge.RECOMP_WARNING, warn.call_args.args[2])
        view._cancel_install.assert_called_once()
        view._build_install_jobs.assert_not_called()


if __name__ == "__main__":
    unittest.main()
