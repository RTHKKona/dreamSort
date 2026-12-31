# manual folder moves survive Apply and folder reloads

import json
import os
import queue
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from dreamsort import mod_folders, mod_presets
from dreamsort.analyzers.recomp import RecompAnalyzer
from dreamsort.storage import config
from dreamsort.ui.main_window import DreamSortView
from dreamsort.ui.mod_list import DropTarget


class FolderReloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.mods = os.path.join(self.root, "mods")
        os.makedirs(self.mods)
        for name in ("Lib", "SkinA", "OffSkin", "SkinB", "GpMod"):
            os.makedirs(os.path.join(self.mods, name, "romfs"))
        analyzer = RecompAnalyzer()
        with open(os.path.join(self.mods, "load_order.txt"), "w",
                  encoding="utf-8") as handle:
            handle.write(
                f"{analyzer.LOAD_ORDER_MARK}\n"
                "Lib\nSkinA\n# off: OffSkin\nSkinB\nGpMod\n")
        self.tmp_cfg = tempfile.mkdtemp()
        path = os.path.join(self.tmp_cfg, "config.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"remember_mode": True, "mode": "recomp",
                       "logging_enabled": False}, handle)
        self.old_path = config.config_path
        config.config_path = lambda: path

        self.analyzer = RecompAnalyzer()
        self.analyzer.set_root(self.root)
        self.analyzer.scan()

        self.view = DreamSortView("recomp")
        self.view.run_scan = lambda: None
        self.view.refresh_update_badges = lambda: None
        self.view.recomp = self.analyzer
        key = "recomp|" + os.path.normcase(
            os.path.abspath(self.mods)).replace("\\", "/")
        state = mod_folders.new_state()
        pids = mod_presets.ensure_preset(state)
        state["assign"] = {
            "Lib": pids["frameworks"],
            "SkinA": pids["skins"], "OffSkin": pids["skins"],
            "SkinB": pids["skins"], "GpMod": pids["gameplay"],
        }
        self.view.mod_folders[key] = state
        self.view.populate_recomp_list()

    def tearDown(self):
        self.view.shutdown(1000)
        self.view.hide()
        self.view.deleteLater()
        self.app.processEvents()
        config.config_path = self.old_path

    def _preset_ids(self, state):
        return {folder["preset"]: folder["id"]
                for folder in state["folders"] if folder.get("preset")}

    def _folder_labels(self):
        state = self.view._folder_state()
        by_id = {folder["id"]: folder
                 for folder in state["folders"]}
        names = []
        for row in mod_folders.flatten(
                state, self.view.recomp_mods_section.body.order_ids()):
            if row["kind"] == "folder":
                folder = by_id[row["folder"]["id"]]
                names.append(folder.get("preset") or folder["name"])
        return names

    def test_folder_move_with_disabled_member_survives_apply_and_reload(self):
        labels = self._folder_labels()
        self.assertLess(labels.index("frameworks"), labels.index("skins"))
        self.assertLess(labels.index("skins"), labels.index("gameplay"))
        state = self.view._folder_state()
        pids = self._preset_ids(state)
        body = self.view.recomp_mods_section.body

        self.view._drop_folder_target(
            pids["skins"], DropTarget("after", "folder", pids["gameplay"]),
            body, state, body.order_ids())

        self.assertTrue(self.view._unapplied)
        labels = self._folder_labels()
        self.assertGreater(labels.index("skins"), labels.index("gameplay"))
        expected_flat = body.order_ids()
        expected_skins = [m for m in expected_flat
                          if m in ("SkinA", "OffSkin", "SkinB")]
        self.assertEqual(self.view._recomp_load_order_ids(), expected_flat)

        enabled = {name: self.view._is_mod_enabled(name)
                   for name in self.analyzer.mods}
        self.analyzer.apply_changes_threaded(
            self.view._recomp_load_order_ids(), enabled, {}, {}, {},
            queue.Queue())
        self.analyzer.scan()
        self.view.populate_recomp_list()

        flat = self.view.recomp_mods_section.body.order_ids()
        skins_members = [m for m in flat if m in ("SkinA", "OffSkin", "SkinB")]
        self.assertEqual(skins_members, expected_skins)
        self.assertEqual(flat[flat.index("SkinA"):flat.index("SkinA") + 3],
                         expected_skins)
        self.assertGreater(flat.index("SkinA"), flat.index("GpMod"))
        self.assertFalse(self.view._is_mod_enabled("OffSkin"))
        labels = self._folder_labels()
        self.assertGreater(labels.index("skins"), labels.index("gameplay"))
        assign = self.view._folder_state()["assign"]
        for name in ("SkinA", "SkinB", "OffSkin"):
            self.assertEqual(assign.get(name), pids["skins"])

    def test_manual_reparent_and_empty_folder_move_survive_reload(self):
        state = self.view._folder_state()
        pids = self._preset_ids(state)
        empty_id = mod_folders.create_folder(state, "EmptyBox")
        self.view._save_folder_state(state)
        self.view.populate_recomp_list()

        state = self.view._folder_state()
        pids = self._preset_ids(state)
        body = self.view.recomp_mods_section.body
        self.view._drop_folder_target(
            pids["weapons"], DropTarget("after", "folder", pids["skins"]),
            body, state, body.order_ids())
        self.view._drop_folder_target(
            empty_id, DropTarget("before", "folder", pids["skins"]),
            self.view.recomp_mods_section.body, self.view._folder_state(),
            body.order_ids())

        self.view.populate_recomp_list()

        state = self.view._folder_state()
        weapons = mod_folders.find_folder(state, pids["weapons"])
        self.assertIsNone(weapons["parent"])
        labels = self._folder_labels()
        self.assertLess(labels.index("EmptyBox"), labels.index("skins"))
        self.assertGreater(labels.index("weapons"), labels.index("skins"))

        self.view._restore_preset_folder_order()
        state = self.view._folder_state()
        weapons = mod_folders.find_folder(state, pids["weapons"])
        self.assertEqual(weapons["parent"], pids["gameplay"])


if __name__ == "__main__":
    unittest.main()
