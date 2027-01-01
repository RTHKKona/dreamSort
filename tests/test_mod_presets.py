# preset folder sorting, ordering and gamebanana categories

import json
import os
import tempfile
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from dreamsort import mod_folders, mod_presets
from dreamsort.analyzers.recomp import RecompAnalyzer
from dreamsort.gamebanana.links import read_record, write_record
from dreamsort.storage import config
from dreamsort.ui.view import presets as presets_view
from dreamsort.ui.mod_folder import ModFolderItem
from dreamsort.ui.main_window import DreamSortView


def row_labels(state, flat_ids):
    return [row["mod_id"] if row["kind"] == "mod" else row["folder"]["name"]
            for row in mod_folders.flatten(state, flat_ids)]


class PresetClassifyTests(unittest.TestCase):
    def test_known_mods_and_framework_order(self):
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

    def test_classification_precedence(self):
        # plugin mods mention Forge in their name; that must not bin them as Forge
        self.assertIsNone(mod_presets.classify(
            {"names": ["High FPS helper (Forge plugin)"]}))
        self.assertEqual(
            mod_presets.classify(
                {"names": ["Modern Weapon trees/Armor Trees/Wishlist"]}),
            "ui")
        self.assertIsNone(mod_presets.classify({"names": ["Wishlist"]}))
        self.assertEqual(
            mod_presets.classify({"gb_mod_id": "737929",
                                  "gb_category": "Overhaul"}),
            "ui")
        self.assertEqual(
            mod_presets.classify({"category": "music",
                                  "gb_category": "UI"}),
            "music")
        self.assertEqual(
            mod_presets.classify({"category": "Frameworks/Libraries"}),
            "frameworks")
        self.assertEqual(
            mod_presets.classify({"category": "music",
                                  "names": ["Guard Cancelling"]}),
            "gameplay")
        self.assertEqual(
            mod_presets.classify({"category": "music",
                                  "gb_mod_id": "732712"}),
            "frameworks")

    def test_gamebanana_category_mapping(self):
        self.assertEqual(mod_presets.classify({"gb_category": "UI"}), "ui")
        self.assertEqual(mod_presets.classify({
            "gb_category": "Armours",
            "gb_super_category": "Equipment"}), "skins")
        self.assertEqual(mod_presets.classify({
            "gb_category": "Mechanics",
            "gb_super_category": "Gameplay"}), "gameplay")
        self.assertEqual(mod_presets.classify({
            "gb_category": "Compatibility Patches",
            "gb_super_category": "Technical"}), "bugfixes")
        self.assertEqual(mod_presets.classify({
            "gb_category": "Libraries",
            "gb_super_category": "Technical"}), "frameworks")
        self.assertEqual(mod_presets.classify({
            "gb_super_category": "Plugins"}), "qol")
        self.assertEqual(mod_presets.classify({
            "gb_category": "Palicoes",
            "gb_super_category": "Content"}), "follower")
        self.assertEqual(mod_presets.classify({
            "gb_category": "Custom Maps",
            "gb_super_category": "Content"}), "quests")
        self.assertEqual(mod_presets.classify({
            "gb_category": "Overhaul",
            "gb_super_category": "Visuals"}), "textures")
        self.assertEqual(mod_presets.classify({
            "gb_category": "Bugfix",
            "gb_super_category": "Gameplay"}), "bugfixes")
        self.assertEqual(mod_presets.classify({
            "gb_category": "Unknown Leaf",
            "gb_super_category": "Interface"}), "ui")
        self.assertEqual(mod_presets.classify({
            "gb_category": "Unknown Leaf",
            "gb_super_category": "Visuals"}), "textures")
        self.assertEqual(mod_presets.classify({
            "gb_category": "Unknown Leaf",
            "gb_super_category": "Content"}), "gameplay")
        self.assertEqual(mod_presets.classify({
            "gb_super_category": "Equipment"}), "weapons")
        self.assertEqual(mod_presets.classify({
            "gb_super_category": "Technical"}), "frameworks")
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
        self.assertEqual(mod_presets.classify({"gb_mod_id": "752694"}),
                         "weapons")
        self.assertEqual(mod_presets.classify({"gb_mod_id": "736027"}),
                         "weapons")
        self.assertEqual(mod_presets.classify({"gb_mod_id": "447835"}),
                         "gameplay")
        self.assertEqual(mod_presets.classify({"gb_category": "Joke/Funny"}),
                         "joke")
        self.assertEqual(mod_presets.classify({"gb_mod_id": "763859"}),
                         "joke")
        self.assertEqual(mod_presets.classify({"gb_mod_id": "749005"}),
                         "joke")
        self.assertEqual(mod_presets.classify({"names": ["Big Head Mode"]}),
                         "joke")
        self.assertEqual(mod_presets.classify(
            {"names": ["Dance Gesture Pack"]}), "joke")
        self.assertEqual(mod_presets.category_blocked(
            {"gb_category": "MHXX-Recomp"}), "MHXX")
        self.assertEqual(mod_presets.category_blocked(
            {"gb_super_category": "MHXX-Recomp"}), "MHXX")
        self.assertIsNone(mod_presets.classify(
            {"gb_category": "MHXX-Recomp", "gb_mod_id": "732712"}))

    def test_active_gamebanana_roots_and_leaves_are_classified(self):
        # live MHGU category tree (2027-01-01), excluding blocked MHXX-Recomp
        roots = {
            "Content": "gameplay", "Equipment": "weapons",
            "Gameplay": "gameplay", "Interface": "ui", "Joke/Funny": "joke",
            "Music": "music", "Other/Misc": "qol", "Technical": "frameworks",
            "Visuals": "textures",
        }
        leaves = {
            ("Content", "Custom Maps"): "quests",
            ("Content", "Followers"): "follower",
            ("Content", "Monsters"): "monsters",
            ("Content", "Palicoes"): "follower",
            ("Content", "Quests"): "quests",
            ("Equipment", "Armours"): "skins",
            ("Equipment", "Items"): "qol",
            ("Equipment", "Weapons"): "weapons",
            ("Gameplay", "Bugfixes"): "bugfixes",
            ("Gameplay", "FPS"): "qol",
            ("Gameplay", "Mechanics"): "gameplay",
            ("Gameplay", "Quality-of-Life"): "qol",
            ("Interface", "Localization"): "ui",
            ("Interface", "UI"): "ui",
            ("Technical", "Compatibility Patches"): "bugfixes",
            ("Technical", "Libraries"): "frameworks",
            ("Visuals", "EFX"): "textures",
            ("Visuals", "Models"): "textures",
            ("Visuals", "Overhaul"): "textures",
            ("Visuals", "Skins"): "skins",
            ("Visuals", "Textures"): "textures",
        }
        for super_category, folder in roots.items():
            self.assertEqual(mod_presets.classify({
                "gb_super_category": super_category}), folder, super_category)
        for (super_category, category), folder in leaves.items():
            self.assertEqual(mod_presets.classify({
                "gb_category": category,
                "gb_super_category": super_category}), folder, category)

    def test_real_modlist_names_are_classified(self):
        cases = {
            "Weakness Icons English": "ui",
            "Quest Timer": "ui",
            "Quest Icon Fix": "ui",
            "GU-RewardBox": "ui",
            "FasterFieldHunter": "qol",
            "instant_area_transitions": "qol",
            "NoFlinch": "qol",
            "field-qol": "qol",
            "Starry Night (Christmas update!) - Starry Night": "textures",
            "HDNintendoLayout-Trimmed-1.2": "textures",
            "Zip-MHGU-Definitive-Edition-HD-6.1.0-pre.2": "textures",
            "1-frontier-weapons": "weapons",
            "MHXR Monsters": "monsters",
            "Estrellian": "monsters",
            "Elzelion MHGU": "monsters",
            "2-frontier-monsters": "monsters",
            "Zenith Deviants": "monsters",
            "MHGU Definitive Edition": "gameplay",
            "Consistent Monster Stats": "gameplay",
            "Deviant Sockets": "gameplay",
            "Titanbreak - Endemic Life Standard": "gameplay",
            "Titanbreak - Very Hard + Loot": "gameplay",
            "Favorites&Recents": "quests",
            "Custom Quest": "quests",
            "mhxx-usj-restoration": "quests",
            "3-frontier-maps": "quests",
            "DeviantBgm": "music",
            "SDK Monster Memory Fix": "bugfixes",
            "Titanbreak DE CompatPatch (VeryHard+Loot)": "bugfixes",
            "GuKu": "follower",
            "online-roaming": "gameplay",
        }
        for name, category in cases.items():
            with self.subTest(name=name):
                self.assertEqual(
                    mod_presets.classify({"names": [name]}), category)
        self.assertIsNone(mod_presets.classify({"names": ["Extra"]}))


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
            ["Frameworks/Libraries", "UI", "QoL", "Gameplay", "Quests",
             "Weapons", "Monsters", "Follower", "Textures", "Skins",
             "Joke/Funny", "Music", "Bugfixes"])
        by_key = {folder["preset"]: folder for folder in state["folders"]}
        self.assertIsNone(by_key["gameplay"]["parent"])
        for child in ("quests", "weapons", "monsters"):
            self.assertEqual(by_key[child]["parent"],
                             by_key["gameplay"]["id"])
        self.assertEqual(new_ids,
                         ["KatLib", "BetterBox", "Skin1", "Loose", "Mystery"])
        self.assertEqual(summary["placed"], 3)
        self.assertEqual(summary["unclassified"], 2)
        self.assertEqual(summary["counts"]["frameworks"], 1)
        self.assertEqual(summary["counts"]["qol"], 1)
        self.assertEqual(summary["counts"]["skins"], 1)
        self.assertEqual(
            row_labels(state, new_ids),
            ["Frameworks/Libraries", "KatLib", "UI", "QoL", "BetterBox",
             "Gameplay", "Quests", "Weapons", "Monsters", "Follower",
             "Textures", "Skins", "Skin1", "Joke/Funny", "Music", "Bugfixes",
             "Loose", "Mystery"])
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
        self.assertEqual(len(state["folders"]), 13)

    def test_adopts_matching_folder_and_removes_emptied_custom_folder(self):
        state = mod_folders.new_state()
        ui_id = mod_folders.create_folder(state, "ui", None, ["Mystery"])
        mod_folders.create_folder(state, "Helpers", None, ["KatLib"])
        custom_id = mod_folders.create_folder(state, "Experimental", None,
                                              ["Loose"])
        flat = ["Mystery", "KatLib", "Loose", "BetterBox"]
        new_ids, summary = mod_presets.apply_preset(
            state, flat,
            lambda name: self.classify_names({"names": [name]}))
        ui_folder = mod_folders.find_folder(state, ui_id)
        self.assertEqual(ui_folder["preset"], "ui")
        self.assertEqual(ui_folder["slot"], 1)
        self.assertEqual(
            [folder["name"] for folder in state["folders"]
             if folder.get("preset") == "ui"], ["ui"])
        names = [folder["name"] for folder in state["folders"]]
        self.assertNotIn("Helpers", names)
        self.assertIn("Experimental", names)
        self.assertEqual(summary["removed_folders"], 1)
        self.assertEqual(state["assign"]["Mystery"], ui_id)
        self.assertEqual(state["assign"]["Loose"], custom_id)
        self.assertEqual(new_ids, ["KatLib", "Mystery", "BetterBox", "Loose"])

    def test_legacy_framework_folders_are_adopted_and_renamed(self):
        state = mod_folders.new_state()
        folder_id = mod_folders.create_folder(state, "Libraries", None,
                                              ["KatLib"])
        ids = mod_presets.ensure_preset(state)
        folder = mod_folders.find_folder(state, folder_id)
        self.assertEqual(ids["frameworks"], folder_id)
        self.assertEqual(folder["name"], "Frameworks/Libraries")
        self.assertEqual(folder["preset"], "frameworks")
        self.assertEqual(folder["slot"], 0)
        self.assertEqual(state["assign"]["KatLib"], folder_id)

        state = mod_folders.new_state()
        folder_id = mod_folders.create_folder(state, "Frameworks", None,
                                              ["KatLib"])
        folder = mod_folders.find_folder(state, folder_id)
        folder["preset"] = "frameworks"
        folder["slot"] = 0
        ids = mod_presets.ensure_preset(state)
        self.assertEqual(ids["frameworks"], folder_id)
        self.assertEqual(folder["name"], "Frameworks/Libraries")

    def test_adopts_nested_preset_folder_and_reparents_it(self):
        state = mod_folders.new_state()
        parent_id = mod_folders.create_folder(state, "Sort Me", None, [])
        folder_id = mod_folders.create_folder(state, "Weapons", parent_id,
                                              ["SwitchAxe"])
        ids = mod_presets.ensure_preset(state)
        folder = mod_folders.find_folder(state, folder_id)
        gameplay = mod_folders.find_folder(state, ids["gameplay"])
        self.assertEqual(ids["weapons"], folder_id)
        self.assertEqual(folder["parent"], gameplay["id"])
        self.assertEqual(folder["slot"], 5)
        self.assertEqual(state["assign"]["SwitchAxe"], folder_id)
        self.assertEqual(mod_folders.find_folder(state, parent_id)["parent"],
                         None)

    def test_order_preset_blocks_normalizes_priority(self):
        state = mod_folders.new_state()
        ids = mod_presets.ensure_preset(state)
        custom_id = mod_folders.create_folder(state, "Custom", None,
                                              ["CustomMod"])
        state["assign"].update({
            "UiMod": ids["ui"],
            "QuestMod": ids["quests"],
            "Purple-lib": ids["frameworks"],
            "KatLib": ids["frameworks"],
            "PlayMod": ids["gameplay"],
        })
        flat = ["Loose", "UiMod", "QuestMod", "Purple-lib", "KatLib",
                "PlayMod", "CustomMod"]
        new_ids = mod_presets.order_preset_blocks(
            state, flat,
            lambda name, key: mod_presets.member_rank(
                key, {"names": [name]}))
        self.assertEqual(new_ids, ["KatLib", "Purple-lib", "UiMod", "PlayMod",
                                   "QuestMod", "Loose", "CustomMod"])
        self.assertEqual(state["assign"]["CustomMod"], custom_id)

    def test_renamed_preset_folder_keeps_its_slot(self):
        state = mod_folders.new_state()
        ids = mod_presets.ensure_preset(state)
        self.assertTrue(mod_folders.rename_folder(state, ids["frameworks"],
                                                  "Libraries"))
        new_ids, _summary = mod_presets.apply_preset(
            state, ["KatLib", "Mystery"],
            lambda name: self.classify_names({"names": [name]}))
        self.assertEqual(state["assign"]["KatLib"], ids["frameworks"])
        self.assertEqual(new_ids, ["KatLib", "Mystery"])
        labels = row_labels(state, new_ids)
        self.assertEqual(labels[:2], ["Libraries", "KatLib"])
        self.assertEqual(labels[-1], "Mystery")

    def test_empty_preset_folders_hold_their_slots(self):
        state = mod_folders.new_state()
        mod_presets.ensure_preset(state)
        self.assertEqual(
            row_labels(state, ["A", "B"]),
            ["Frameworks/Libraries", "UI", "QoL", "Gameplay", "Quests",
             "Weapons", "Monsters", "Follower", "Textures", "Skins",
             "Joke/Funny", "Music", "Bugfixes", "A", "B"])
        state = mod_folders.new_state()
        new_ids, _summary = mod_presets.apply_preset(
            state, ["A", "B"],
            lambda name: "ui" if name == "A" else None)
        self.assertEqual(new_ids, ["A", "B"])
        self.assertEqual(
            row_labels(state, new_ids),
            ["Frameworks/Libraries", "UI", "A", "QoL", "Gameplay",
             "Quests", "Weapons", "Monsters", "Follower", "Textures", "Skins",
             "Joke/Funny", "Music", "Bugfixes", "B"])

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

    def _make_view(self, mode, extra_config=None, mods=None):
        tmp = tempfile.mkdtemp()
        cfg = os.path.join(tmp, "config.json")
        data = {"logging_enabled": False}
        data.update(extra_config or {})
        with open(cfg, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        old_path = config.config_path
        config.config_path = lambda: cfg
        self.addCleanup(lambda: setattr(config, "config_path", old_path))
        view = DreamSortView(mode)
        view.run_scan = lambda: None
        view._recomp_recolor_all = lambda: None
        view._renumber_mod_rows = lambda: None
        self.addCleanup(lambda: (
            view.shutdown(1000), view.hide(), view.deleteLater(),
            self.app.processEvents()))
        return view, tmp, mods or os.path.join(tmp, "mods")

    def test_populate_precreates_folders_for_empty_lists(self):
        names = [name for _key, name in mod_presets.PRESET_FOLDERS]
        view, _tmp, mods = self._make_view("recomp")
        os.makedirs(mods)
        view.recomp = SimpleNamespace(
            get_ordered_mods=lambda: [], get_current_mod_path=lambda _m: "",
            plugins=[], patches=[], cheats={}, modules={},
            engine_modules_path="", mods_path=mods)
        view.populate_recomp_list()
        state = view._folder_state()
        self.assertEqual([folder["name"] for folder in state["folders"]],
                         names)
        body = view.recomp_mods_section.body
        self.assertEqual(len(body.findChildren(ModFolderItem)), 13)
        self.assertEqual(body.order_ids(), [])
        self.assertFalse(view._unapplied)

        view, _tmp, mods = self._make_view("ryujinx")
        os.makedirs(mods)
        view.emulator = SimpleNamespace(
            load_order=[], special_cheats_folder_name="",
            cheat_only_mods=set(), mod_labels={}, mods_path=mods,
            strip_prefix=lambda name: name)
        view.populate_mod_list()
        state = view._folder_state()
        self.assertEqual([folder["name"] for folder in state["folders"]],
                         names)
        body = view.mod_section.body
        self.assertEqual(len(body.findChildren(ModFolderItem)), 13)
        self.assertEqual(body.order_ids(), [])

    def test_populate_adopts_existing_folders_and_orders_blocks(self):
        tmp = tempfile.mkdtemp()
        mods = os.path.join(tmp, "mods")
        for name in ("Mystery", "Loose", "KatLib", "Purple-lib"):
            os.makedirs(os.path.join(mods, name))
        norm = os.path.normcase(os.path.abspath(mods)).replace("\\", "/")
        key = "recomp|" + norm
        folders = {
            key: {
                "folders": [
                    {"id": "u1", "name": "UI", "parent": None,
                     "collapsed": False},
                    {"id": "l1", "name": "Libraries", "parent": None,
                     "collapsed": False},
                ],
                "assign": {"Mystery": "u1", "KatLib": "l1",
                           "Purple-lib": "l1"},
            },
        }
        view, _tmp, _mods = self._make_view(
            "recomp", {"mod_folders": folders}, mods)
        ordered = [(name, {"enabled": True, "has_romfs": False})
                   for name in ("Mystery", "Loose", "KatLib", "Purple-lib")]
        view.recomp = SimpleNamespace(
            get_ordered_mods=lambda: ordered,
            get_current_mod_path=lambda mod_id: os.path.join(mods, mod_id),
            plugins=[], patches=[], cheats={}, modules={},
            engine_modules_path="", mods_path=mods)
        view.populate_recomp_list()
        state = view._folder_state()
        self.assertEqual(len(state["folders"]), 13)
        by_preset = {folder["preset"]: folder
                     for folder in state["folders"]}
        self.assertEqual(by_preset["frameworks"]["id"], "l1")
        self.assertEqual(by_preset["frameworks"]["name"],
                         "Frameworks/Libraries")
        self.assertEqual(by_preset["ui"]["id"], "u1")
        self.assertEqual(state["assign"]["Mystery"], "u1")
        self.assertEqual(state["assign"]["KatLib"], "l1")
        body = view.recomp_mods_section.body
        self.assertEqual(body.order_ids(),
                         ["KatLib", "Purple-lib", "Mystery", "Loose"])
        self.assertTrue(view._unapplied)

    def test_populate_auto_fills_presets_and_folder_toggles_subtree(self):
        tmp = tempfile.mkdtemp()
        mods = os.path.join(tmp, "mods")
        names = ["Forge", "Guard Cancelling",
                 "360\u00b0 Backroll (Post-Attack Evade Redirection)",
                 "Switch Axe Overhaul", "7-Star Hub Quest Replacements",
                 "Monster Weakness Icons", "Custom HUD"]
        for name in names:
            os.makedirs(os.path.join(mods, name))
        with open(os.path.join(mods, "Custom HUD", "manifest.json"), "w",
                  encoding="utf-8") as handle:
            json.dump({"manifest_version": 4, "id": "tester/custom-hud",
                       "name": "Custom HUD", "category": "ui"}, handle)
        view, _tmp, _mods = self._make_view("ryujinx", mods=mods)
        view.emulator = SimpleNamespace(
            load_order=list(names), special_cheats_folder_name="",
            cheat_only_mods=set(), mod_labels={}, mods_path=mods,
            conflicts={}, strip_prefix=lambda name: name)
        view._load_numbers = lambda: {}
        view.refresh_update_badges = lambda: None
        view.populate_mod_list()
        state = view._folder_state()
        folders = {folder["preset"]: folder["id"]
                   for folder in state["folders"]}
        self.assertEqual(state["assign"]["Forge"], folders["frameworks"])
        self.assertEqual(state["assign"]["Guard Cancelling"],
                         folders["gameplay"])
        self.assertEqual(state["assign"]["Switch Axe Overhaul"],
                         folders["weapons"])
        self.assertEqual(state["assign"]["7-Star Hub Quest Replacements"],
                         folders["quests"])
        self.assertEqual(state["assign"]["Monster Weakness Icons"],
                         folders["ui"])
        self.assertEqual(state["assign"]["Custom HUD"], folders["ui"])
        body = view.mod_section.body
        self.assertEqual(body.order_ids(), [
            "Forge", "Monster Weakness Icons", "Custom HUD",
            "Guard Cancelling",
            "360\u00b0 Backroll (Post-Attack Evade Redirection)",
            "7-Star Hub Quest Replacements", "Switch Axe Overhaul"])
        items = {item.folder_id: item
                 for item in body.findChildren(ModFolderItem)}
        gameplay = items[folders["gameplay"]]
        self.assertTrue(gameplay.header.checkbox.isChecked())
        self.assertFalse(gameplay.header.checkbox.is_partial())
        # one child off makes the parent partial; clicking it enables all
        view.mod_rows["Guard Cancelling"].checkbox.setChecked(False)
        self.assertFalse(gameplay.header.checkbox.isChecked())
        self.assertTrue(gameplay.header.checkbox.is_partial())
        self.assertTrue(items[folders["weapons"]].header.checkbox.isChecked())
        self.assertTrue(items[folders["quests"]].header.checkbox.isChecked())
        gameplay.header.checkbox.setChecked(True)
        for mod_id in ("Guard Cancelling",
                       "360\u00b0 Backroll (Post-Attack Evade Redirection)",
                       "Switch Axe Overhaul",
                       "7-Star Hub Quest Replacements"):
            self.assertTrue(view._is_mod_enabled(mod_id))
        self.assertTrue(gameplay.header.checkbox.isChecked())
        self.assertFalse(gameplay.header.checkbox.is_partial())
        # clicking the folder tick off disables the whole subtree
        gameplay.header.checkbox.setChecked(False)
        for mod_id in ("Guard Cancelling",
                       "360\u00b0 Backroll (Post-Attack Evade Redirection)",
                       "Switch Axe Overhaul",
                       "7-Star Hub Quest Replacements"):
            self.assertFalse(view._is_mod_enabled(mod_id))
        self.assertFalse(gameplay.header.checkbox.isChecked())
        self.assertFalse(gameplay.header.checkbox.is_partial())
        self.assertFalse(items[folders["weapons"]].header.checkbox.isChecked())
        self.assertFalse(items[folders["quests"]].header.checkbox.isChecked())
        self.assertTrue(view._is_mod_enabled("Forge"))
        self.assertIn("Folder 'Gameplay' disabled (4 mods)",
                      view.status_label.text())

    def test_preset_sort_and_category_refresh_offscreen(self):
        tmp = tempfile.mkdtemp()
        mods = os.path.join(tmp, "mods")
        view, _tmp, _mods = self._make_view("recomp", mods=mods)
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
                ["Frameworks/Libraries", "UI", "QoL", "Gameplay", "Quests",
                 "Weapons", "Monsters", "Follower", "Textures", "Skins",
                 "Joke/Funny", "Music", "Bugfixes"])
            by_preset = {folder.get("preset"): folder
                         for folder in state["folders"]}
            self.assertEqual(by_preset["quests"]["parent"],
                             by_preset["gameplay"]["id"])
            body = view.recomp_mods_section.body
            self.assertEqual(body.order_ids(),
                             ["forge-v2.0.0", "KatLib", "Loose", "Skin1",
                              "Mystery"])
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
                             ["forge-v2.0.0", "KatLib", "Loose", "Skin1",
                              "Mystery"])
            self.assertIn("categories refreshed",
                          view.status_label.text())
        finally:
            presets_view.GameBananaClient = old_client
            presets_view.run_in_thread = old_thread

    def test_existing_load_order_survives_first_preset_provision(self):
        root = tempfile.mkdtemp()
        mods = os.path.join(root, "mods")
        os.makedirs(mods)
        names = ["Forge", "Guard Cancelling", "Switch Axe Overhaul",
                 "Monster Weakness Icons"]
        for name in names:
            os.makedirs(os.path.join(mods, name))
        raw_order = list(reversed(names))
        with open(os.path.join(mods, "load_order.txt"), "w",
                  encoding="utf-8") as handle:
            handle.write("# dreamSort load order\n"
                         + "\n".join(raw_order) + "\n")
        analyzer = RecompAnalyzer()
        analyzer.set_root(root)
        analyzer.scan()
        view, _tmp, _mods = self._make_view("recomp", mods=mods)
        view.recomp = analyzer
        view.refresh_update_badges = lambda: None
        view.populate_recomp_list()
        self.assertEqual(view.recomp_mods_section.body.order_ids(),
                         raw_order)
        self.assertEqual(view.raw_widget.order_ids(), raw_order)
        self.assertFalse(view._unapplied)
        self.assertEqual(
            len(view._folder_state()["folders"]),
            len(mod_presets.PRESET_FOLDERS))

    def test_category_refresh_without_links_keeps_raw_order(self):
        tmp = tempfile.mkdtemp()
        mods = os.path.join(tmp, "mods")
        names = ["Forge", "Guard Cancelling", "Switch Axe Overhaul"]
        for name in names:
            os.makedirs(os.path.join(mods, name))
        view, _tmp, _mods = self._make_view("recomp", mods=mods)
        ordered = [(name, {"enabled": True, "has_romfs": True})
                   for name in names]
        view.recomp = SimpleNamespace(
            get_ordered_mods=lambda: ordered,
            get_current_mod_path=lambda mod_id: os.path.join(mods, mod_id),
            plugins=[], patches=[], cheats={}, modules={},
            engine_modules_path="", mods_path=mods)
        view.populate_recomp_list()
        body = view.recomp_mods_section.body
        view._on_reorder_requested("Switch Axe Overhaul", 0, body)
        expected = ["Switch Axe Overhaul", "Forge", "Guard Cancelling"]
        self.assertEqual(body.order_ids(), expected)
        view._preset_update_categories()
        self.assertEqual(body.order_ids(), expected)
        self.assertIn("No GameBanana-linked mods", view.status_label.text())


if __name__ == "__main__":
    unittest.main()