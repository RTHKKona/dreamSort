# preset folder sorting, ordering and gamebanana categories

import json
import os
import tempfile
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from dreamsort import mod_folders, mod_presets
from dreamsort.gamebanana.links import read_record, write_record
from dreamsort.storage import config
from dreamsort.ui.view import presets as presets_view
from dreamsort.ui.main_window import DreamSortView


def row_labels(state, flat_ids):
    return [row["mod_id"] if row["kind"] == "mod" else row["folder"]["name"]
            for row in mod_folders.flatten(state, flat_ids)]


class PresetClassifyTests(unittest.TestCase):
    def test_known_mods_by_id_name_and_plugin(self):
        self.assertEqual(mod_presets.classify({"gb_mod_id": "732712"}),
                         "frameworks")
        self.assertEqual(mod_presets.classify({"names": ["KatLib"]}),
                         "frameworks")
        self.assertEqual(
            mod_presets.classify({"names": ["katlib-shared-library.nro"]}),
            "frameworks")
        self.assertEqual(
            mod_presets.classify({"names": ["KatSmithy - Smithy Overhaul"]}),
            "ui")
        self.assertEqual(
            mod_presets.classify({"names": ["Monster Health Bar"]}), "ui")
        self.assertEqual(
            mod_presets.classify({"names": ["High FPS fixes"]}), "bugfixes")
        self.assertEqual(mod_presets.classify({"names": ["Forge"]}),
                         "frameworks")
        self.assertEqual(mod_presets.classify({"names": ["0-mhgu-sdk"]}),
                         "frameworks")
        self.assertEqual(mod_presets.classify({"names": ["mhgu-sdk.nro"]}),
                         "frameworks")

    def test_framework_members_have_fixed_rank(self):
        rank = mod_presets.member_rank
        # the view adds a literal "forge" name for release folders with loader files
        self.assertEqual(
            rank("frameworks", {"names": ["forge-v2.0.0", "forge"]}), 0)
        self.assertEqual(rank("frameworks", {"names": ["KatLib"]}), 1)
        self.assertEqual(
            rank("frameworks", {"names": ["Purple-lib (Forge plugin)"]}), 2)
        self.assertEqual(rank("frameworks", {"names": ["0-mhgu-sdk"]}), 3)
        self.assertEqual(rank("frameworks", {"names": ["mhgu-sdk.nro"]}), 3)
        self.assertIsNone(
            rank("frameworks", {"names": ["Partial Arc Support"]}))
        self.assertIsNone(rank("ui", {"names": ["KatLib"]}))

    def test_forge_alias_is_exact_only(self):
        # plugin mods mention Forge in their name; that must not bin them as Forge
        self.assertIsNone(mod_presets.classify(
            {"names": ["High FPS helper (Forge plugin)"]}))

    def test_exact_name_wins_over_substring(self):
        self.assertEqual(
            mod_presets.classify(
                {"names": ["Modern Weapon trees/Armor Trees/Wishlist"]}),
            "ui")
        self.assertIsNone(mod_presets.classify({"names": ["Wishlist"]}))

    def test_known_mod_beats_gamebanana_category(self):
        self.assertEqual(
            mod_presets.classify({"gb_mod_id": "737929",
                                  "gb_category": "Overhaul"}),
            "ui")

    def test_gamebanana_categories_map_to_folders(self):
        self.assertEqual(mod_presets.classify({"gb_category": "UI"}), "ui")
        self.assertEqual(mod_presets.classify({"gb_super_category": "Plugins"}),
                         "qol")
        self.assertEqual(mod_presets.classify({"gb_category": "Skins"}),
                         "skins")
        self.assertEqual(mod_presets.classify({"gb_category": "Monsters"}),
                         "monsters")
        self.assertEqual(mod_presets.classify({"gb_category": "Music"}),
                         "music")
        self.assertEqual(mod_presets.classify({"gb_category": "Weapons"}),
                         "weapons")
        self.assertEqual(mod_presets.classify({"gb_category": "EFX"}),
                         "textures")
        self.assertIsNone(mod_presets.classify({"gb_category": "MHXX-Recomp"}))
        self.assertIsNone(mod_presets.classify({"names": ["Brand New Mod"]}))

    def test_weapon_mods_are_split_from_gameplay(self):
        self.assertEqual(mod_presets.classify({"gb_mod_id": "752694"}),
                         "weapons")
        self.assertEqual(mod_presets.classify({"gb_mod_id": "736027"}),
                         "weapons")
        self.assertEqual(mod_presets.classify({"gb_mod_id": "447835"}),
                         "gameplay")


class PresetApplyTests(unittest.TestCase):
    def classify_names(self, identity):
        return mod_presets.classify(identity)

    def test_apply_creates_ordered_folders_and_blocks(self):
        state = mod_folders.new_state()
        flat = ["Loose", "KatLib", "BetterBox", "Skin1", "Mystery"]
        table = {
            "KatLib": {"gb_mod_id": "732712"},
            "BetterBox": {"names": ["Better Box"]},
            "Skin1": {"gb_category": "Skins"},
        }
        new_ids, summary = mod_presets.apply_preset(
            state, flat, lambda name: self.classify_names(table.get(name, {})))
        self.assertEqual(
            [folder["name"] for folder in state["folders"]],
            ["Frameworks/Libraries", "Gameplay", "Quests", "Weapons",
             "Monsters", "UI", "QoL", "Follower", "Textures", "Skins", "Music",
             "Bugfixes"])
        by_key = {folder["preset"]: folder for folder in state["folders"]}
        self.assertIsNone(by_key["gameplay"]["parent"])
        for child in ("quests", "weapons", "monsters"):
            self.assertEqual(by_key[child]["parent"],
                             by_key["gameplay"]["id"])
        self.assertEqual(new_ids,
                         ["Loose", "Mystery", "KatLib", "BetterBox", "Skin1"])
        self.assertEqual(summary["placed"], 3)
        self.assertEqual(summary["unclassified"], 2)
        self.assertEqual(summary["counts"]["frameworks"], 1)
        self.assertEqual(summary["counts"]["qol"], 1)
        self.assertEqual(summary["counts"]["skins"], 1)
        self.assertEqual(
            row_labels(state, new_ids),
            ["Loose", "Mystery", "Frameworks/Libraries", "KatLib", "Gameplay",
             "Quests", "Weapons", "Monsters", "UI", "QoL", "BetterBox",
             "Follower", "Textures", "Skins", "Skin1", "Music", "Bugfixes"])
        # saved state survives the config round trip
        restored = mod_folders.clean_state(json.loads(json.dumps(state)))
        self.assertEqual(row_labels(restored, new_ids),
                         row_labels(state, new_ids))
        # a second sort changes nothing
        again, summary2 = mod_presets.apply_preset(
            state, new_ids,
            lambda name: self.classify_names(table.get(name, {})))
        self.assertEqual(again, new_ids)
        self.assertEqual(summary2["removed_folders"], 0)
        self.assertEqual(len(state["folders"]), 12)

    def test_adopts_matching_folder_and_removes_emptied_custom_folder(self):
        state = mod_folders.new_state()
        ui_id = mod_folders.create_folder(state, "ui", None, ["Mystery"])
        mod_folders.create_folder(state, "Libraries", None, ["KatLib"])
        custom_id = mod_folders.create_folder(state, "Experimental", None,
                                              ["Loose"])
        flat = ["Mystery", "KatLib", "Loose", "BetterBox"]
        new_ids, summary = mod_presets.apply_preset(
            state, flat,
            lambda name: self.classify_names({"names": [name]}))
        ui_folder = mod_folders.find_folder(state, ui_id)
        self.assertEqual(ui_folder["preset"], "ui")
        self.assertEqual(ui_folder["slot"], 5)
        self.assertEqual(
            [folder["name"] for folder in state["folders"]
             if folder.get("preset") == "ui"], ["ui"])
        names = [folder["name"] for folder in state["folders"]]
        self.assertNotIn("Libraries", names)
        self.assertIn("Experimental", names)
        self.assertEqual(summary["removed_folders"], 1)
        self.assertEqual(state["assign"]["Mystery"], ui_id)
        self.assertEqual(state["assign"]["Loose"], custom_id)
        self.assertEqual(new_ids, ["Loose", "KatLib", "Mystery", "BetterBox"])

    def test_renamed_preset_folder_keeps_its_slot(self):
        state = mod_folders.new_state()
        ids = mod_presets.ensure_preset(state)
        self.assertTrue(mod_folders.rename_folder(state, ids["frameworks"],
                                                  "Libraries"))
        new_ids, _summary = mod_presets.apply_preset(
            state, ["KatLib", "Mystery"],
            lambda name: self.classify_names({"names": [name]}))
        self.assertEqual(state["assign"]["KatLib"], ids["frameworks"])
        self.assertEqual(new_ids, ["Mystery", "KatLib"])
        labels = row_labels(state, new_ids)
        self.assertEqual(labels[:2], ["Mystery", "Libraries"])

    def test_legacy_frameworks_folder_is_renamed(self):
        state = mod_folders.new_state()
        folder_id = mod_folders.create_folder(state, "Frameworks", None,
                                              ["KatLib"])
        folder = mod_folders.find_folder(state, folder_id)
        folder["preset"] = "frameworks"
        folder["slot"] = 0
        ids = mod_presets.ensure_preset(state)
        self.assertEqual(ids["frameworks"], folder_id)
        self.assertEqual(folder["name"], "Frameworks/Libraries")

    def test_empty_preset_folders_hold_their_slots(self):
        state = mod_folders.new_state()
        mod_presets.ensure_preset(state)
        self.assertEqual(
            row_labels(state, ["A", "B"]),
            ["Frameworks/Libraries", "Gameplay", "Quests", "Weapons",
             "Monsters", "UI", "QoL", "Follower", "Textures", "Skins", "Music",
             "Bugfixes", "A", "B"])
        state = mod_folders.new_state()
        new_ids, _summary = mod_presets.apply_preset(
            state, ["A", "B"],
            lambda name: "ui" if name == "A" else None)
        self.assertEqual(new_ids, ["B", "A"])
        self.assertEqual(
            row_labels(state, new_ids),
            ["B", "Frameworks/Libraries", "Gameplay", "Quests", "Weapons",
             "Monsters", "UI", "A", "QoL", "Follower", "Textures", "Skins",
             "Music", "Bugfixes"])

    def test_frameworks_block_keeps_fixed_member_order(self):
        state = mod_folders.new_state()
        table = {
            "OtherLib": {"names": ["OtherLib"]},
            "0-mhgu-sdk": {"names": ["0-mhgu-sdk"]},
            "Purple-lib": {"names": ["Purple-lib"]},
            "KatLib": {"names": ["KatLib"]},
            "Forge": {"names": ["Forge"]},
        }
        flat = ["OtherLib", "0-mhgu-sdk", "Purple-lib", "KatLib", "Forge"]
        new_ids, _summary = mod_presets.apply_preset(
            state, flat, lambda name: "frameworks",
            lambda name, key: mod_presets.member_rank(key, table[name]))
        self.assertEqual(new_ids, ["Forge", "KatLib", "Purple-lib",
                                   "0-mhgu-sdk", "OtherLib"])

    def test_clean_state_drops_bad_preset_fields(self):
        state = mod_folders.clean_state({
            "folders": [
                {"id": "f1", "name": "UI", "preset": " ui ", "slot": 2},
                {"id": "f2", "name": "Odd", "preset": "", "slot": True},
                {"id": "f3", "name": "Bad", "slot": "x"},
            ],
            "assign": {},
        })
        by_id = {folder["id"]: folder for folder in state["folders"]}
        self.assertEqual(by_id["f1"].get("preset"), "ui")
        self.assertEqual(by_id["f1"].get("slot"), 2)
        self.assertNotIn("preset", by_id["f2"])
        self.assertNotIn("slot", by_id["f2"])
        self.assertNotIn("slot", by_id["f3"])


class PresetViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_preset_sort_and_category_refresh_offscreen(self):
        tmp = tempfile.mkdtemp()
        cfg = os.path.join(tmp, "config.json")
        with open(cfg, "w", encoding="utf-8") as handle:
            json.dump({"logging_enabled": False}, handle)
        old_path = config.config_path
        config.config_path = lambda: cfg
        view = DreamSortView("recomp")
        view.run_scan = lambda: None
        mods = os.path.join(tmp, "mods")
        records = {
            "KatLib": {"gb_mod_id": "732712"},
            "Skin1": {"gb_mod_id": "900001"},
            "Mystery": {"gb_mod_id": "900002"},
            "Loose": {},
        }
        for name, record in records.items():
            path = os.path.join(mods, name)
            os.makedirs(path)
            if record:
                write_record(path, record)
        forge = os.path.join(mods, "forge-v2.0.0")
        os.makedirs(os.path.join(forge, "exefs"))
        os.makedirs(os.path.join(forge, "romfs", "nativeNX", "forge"))
        with open(os.path.join(forge, "exefs", "subsdk9"), "w",
                  encoding="utf-8"):
            pass
        ordered = [(name, {"enabled": True, "has_romfs": name == "Skin1"})
                   for name in ("forge-v2.0.0", "Loose", "KatLib", "Skin1",
                                "Mystery")]
        view.recomp = SimpleNamespace(
            get_ordered_mods=lambda: ordered,
            get_current_mod_path=lambda mod_id: os.path.join(mods, mod_id),
            plugins=[], patches=[], cheats={}, modules={},
            engine_modules_path="", mods_path=mods)
        view._recomp_recolor_all = lambda: None
        view._renumber_mod_rows = lambda: None

        class FakeClient:
            def fetch_profile(self, mod_id):
                return {
                    "732712": {"category": "Plugins",
                               "super_category": "Mods"},
                    "900001": {"category": "Skins", "super_category": "Mods"},
                    "900002": {"category": "UI", "super_category": "Mods"},
                }[str(mod_id)]

        old_client = presets_view.GameBananaClient
        old_thread = presets_view.run_in_thread
        presets_view.GameBananaClient = FakeClient
        presets_view.run_in_thread = (
            lambda parent, fn, on_done=None, on_error=None: on_done(fn()))
        try:
            view.resize(700, 480)
            view.show()
            self.app.processEvents()
            view.populate_recomp_list()
            self.app.processEvents()

            view._apply_preset_folders()
            state = view._folder_state()
            self.assertEqual(
                [folder["name"] for folder in state["folders"]],
                ["Frameworks/Libraries", "Gameplay", "Quests", "Weapons",
                 "Monsters", "UI", "QoL", "Follower", "Textures", "Skins",
                 "Music", "Bugfixes"])
            by_preset = {folder.get("preset"): folder
                         for folder in state["folders"]}
            self.assertEqual(by_preset["quests"]["parent"],
                             by_preset["gameplay"]["id"])
            body = view.recomp_mods_section.body
            self.assertEqual(body.order_ids(),
                             ["Loose", "Skin1", "Mystery", "forge-v2.0.0",
                              "KatLib"])
            self.assertTrue(view._unapplied)
            self.assertIn("Sorted 2 mods", view.status_label.text())

            view._preset_update_categories()
            self.app.processEvents()
            self.assertEqual(read_record(os.path.join(mods, "Skin1"))
                             .get("gb_category"), "Skins")
            self.assertEqual(read_record(os.path.join(mods, "Mystery"))
                             .get("gb_category"), "UI")
            state = view._folder_state()
            folders = {folder["name"]: folder["id"]
                       for folder in state["folders"]}
            self.assertEqual(state["assign"].get("Mystery"), folders["UI"])
            self.assertEqual(state["assign"].get("Skin1"),
                             folders["Skins"])
            self.assertEqual(state["assign"].get("forge-v2.0.0"),
                             folders["Frameworks/Libraries"])
            self.assertEqual(body.order_ids(),
                             ["Loose", "forge-v2.0.0", "KatLib", "Mystery",
                              "Skin1"])
            self.assertIn("categories refreshed",
                          view.status_label.text())
        finally:
            presets_view.GameBananaClient = old_client
            presets_view.run_in_thread = old_thread
            config.config_path = old_path
            view.shutdown(1000)
            view.hide()
            view.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()