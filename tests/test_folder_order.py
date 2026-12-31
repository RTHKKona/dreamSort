# standard folder restore and disabled mod folder tests

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace
import json
import queue
import tempfile
import unittest

from PySide6.QtWidgets import QApplication

from dreamsort import mod_folders
from dreamsort import mod_folders, mod_presets
from dreamsort.analyzers.recomp import RecompAnalyzer
from dreamsort.storage import config
from dreamsort.ui.main_window import DreamSortView
from dreamsort.ui.view.presets import ViewPresetsMixin

def preset_keys(state):
    return {folder.get("preset"): folder["id"]
            for folder in state["folders"]}


class StandardOrderTests(unittest.TestCase):
    def _state(self):
        state = mod_folders.new_state()
        keys = preset_keys(state)
        self.assertTrue(mod_presets.ensure_preset(state))
        keys = preset_keys(state)
        state["assign"].update({
            "Loose": keys["gameplay"],  # overwritten below with custom/loose
        })
        state["assign"] = {}
        custom = {"id": "custom1", "name": "Custom", "parent": None,
                  "collapsed": False}
        state["folders"].append(custom)
        state["assign"].update({
            "KatLib": keys["frameworks"],
            "Skin1": keys["skins"],
            "Skin2": keys["skins"],
            "GP1": keys["gameplay"],
            "Quest1": keys["quests"],
            "Weapon1": keys["weapons"],
            "Monster1": keys["monsters"],
            "CustomMod": "custom1",
        })
        return state

    def test_recomp_standard_order_canonical_p(self):
        state = self._state()
        original = ["CustomMod", "Skin1", "Monster1", "GP1", "Skin2",
                    "Weapon1", "KatLib", "Quest1"]
        out = mod_presets.standard_flat_order(state, original,
                                              later_wins=True)
        self.assertEqual(out, ["KatLib", "GP1", "Quest1", "Weapon1",
                               "Monster1", "Skin1", "Skin2", "CustomMod"])
        rows = [row["folder"]["name"] for row in
                mod_folders.flatten(state, out) if row["kind"] == "folder"]
        self.assertEqual(rows[:2], ["Frameworks/Libraries", "UI"])
        self.assertEqual(rows[-1], "Custom")
        self.assertLess(rows.index("Joke/Funny"), rows.index("Music"))

    def test_ryujinx_mirrored_at_every_level(self):
        state = self._state()
        original = ["CustomMod", "KatLib", "Skin1", "Skin2", "GP1",
                    "Quest1", "Weapon1", "Monster1"]
        screen = list(reversed(original))
        out = mod_presets.standard_flat_order(state, screen,
                                              later_wins=False)
        top = [row["folder"]["name"] for row in
               mod_folders.flatten(state, out, reverse_slots=True)
               if row["kind"] == "folder"]
        self.assertEqual(top[0], "Custom")
        self.assertEqual(top[1], "Bugfixes")
        gameplay_children = top[
            top.index("Gameplay") + 1:top.index("Gameplay") + 4]
        self.assertEqual(gameplay_children,
                         ["Monsters", "Weapons", "Quests"])
        # direct gameplay mod after its preset children on screen
        ids = [row.get("mod_id") for row in
               mod_folders.flatten(state, out, reverse_slots=True)
               if row["kind"] == "mod"]
        self.assertLess(ids.index("Monster1"), ids.index("GP1"))
        self.assertLess(ids.index("Weapon1"), ids.index("GP1"))
        self.assertLess(ids.index("Quest1"), ids.index("GP1"))
        # custom block loads last in P, so it renders at the top on Ryujinx
        self.assertEqual(ids[0], "CustomMod")

    def test_renamed_preset_keeps_name_and_slot(self):
        state = self._state()
        for folder in state["folders"]:
            if folder.get("preset") == "skins":
                folder["name"] = "Makeup"
        out = mod_presets.standard_flat_order(
            state, ["Skin2", "Skin1", "KatLib"], later_wins=True)
        self.assertEqual(out, ["KatLib", "Skin2", "Skin1"])
        names = [row["folder"]["name"] for row in
                 mod_folders.flatten(state, out) if row["kind"] == "folder"]
        self.assertIn("Makeup", names)

    def test_empty_state_creates_presets(self):
        state = mod_folders.new_state()
        out = mod_presets.standard_flat_order(state, [], later_wins=True)
        self.assertEqual(out, [])
        self.assertEqual(len(state["folders"]), 13)


class FakeContainer:
    def __init__(self, ids):
        self.ids = list(ids)

    def order_ids(self):
        return list(self.ids)


class FakeRestoreView:
    def __init__(self, state, flat, later_wins=True):
        self.state = state
        self.flat = list(flat)
        self.later_wins = later_wins
        self.container = FakeContainer(self.flat)
        self.unapplied = False
        self.saved = 0
        self.status_text = ""
        self.rendered = None

    def _reorder_container(self):
        return self.container

    def _folder_state(self):
        return self.state

    def _conflict_later_wins(self):
        return self.later_wins

    def _save_folder_state(self, state):
        self.saved += 1

    def _render_folder_tree(self, container, flat):
        self.rendered = list(flat)
        container.ids = list(flat)
        self.flat = list(flat)

    def _after_order_change(self, text=None):
        self.unapplied = True
        self.status_text = text or ""

    def _status(self, text):
        self.status_text = text


class RestoreHandlerTests(unittest.TestCase):
    def test_noop_when_already_standard(self):
        state = StandardOrderTests()._state()
        flat = mod_presets.standard_flat_order(
            state, ["KatLib", "Skin1", "Skin2"], later_wins=True)
        view = FakeRestoreView(state, flat)
        changed = ViewPresetsMixin._restore_preset_folder_order(view)
        self.assertFalse(changed)
        self.assertFalse(view.unapplied)
        self.assertEqual(view.saved, 0)
        self.assertIn("already", view.status_text)

    def test_restore_marks_unapplied_and_preserves_members(self):
        state = StandardOrderTests()._state()
        original = ["Skin2", "KatLib", "Skin1", "Loose"]
        view = FakeRestoreView(state, original)
        changed = ViewPresetsMixin._restore_preset_folder_order(view)
        self.assertTrue(changed)
        self.assertTrue(view.unapplied)
        self.assertEqual(view.saved, 1)
        self.assertEqual(view.flat, ["KatLib", "Skin2", "Skin1", "Loose"])

    def test_ryujinx_restore_emits_mirrored(self):
        state = StandardOrderTests()._state()
        view = FakeRestoreView(
            state, ["Skin1", "KatLib", "Monster1", "GP1"], later_wins=False)
        changed = ViewPresetsMixin._restore_preset_folder_order(view)
        self.assertTrue(changed)
        self.assertLess(view.flat.index("Monster1"), view.flat.index("GP1"))
        self.assertLess(view.flat.index("GP1"), view.flat.index("KatLib"))
        self.assertLess(view.flat.index("Skin1"), view.flat.index("KatLib"))

class DisabledFolderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _make_view(self, mode, mods, folders):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "config.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({
                "logging_enabled": False,
                "mode": mode,
                "mod_folders": folders,
            }, handle)
        old = config.config_path
        config.config_path = lambda: path
        self.addCleanup(lambda: setattr(config, "config_path", old))
        view = DreamSortView(mode)
        view.run_scan = lambda: None
        view.refresh_update_badges = lambda: None
        view.resize(700, 480)
        view.show()
        self.app.processEvents()
        self.addCleanup(view.deleteLater)
        self.addCleanup(view.hide)
        return view, path

    def _folder_key(self, mode, mods):
        norm = os.path.normcase(os.path.abspath(mods)).replace("\\", "/")
        return "%s|%s" % (mode, norm)

    def test_recomp_disabled_mod_stays_in_folder_after_apply(self):
        root = tempfile.mkdtemp()
        mods = os.path.join(root, "mods")
        for name in ("Alpha", "Beta", "Gamma"):
            os.makedirs(os.path.join(mods, name, "romfs"))
            with open(os.path.join(mods, name, "romfs", f"{name}.bin"),
                      "w", encoding="utf-8") as handle:
                handle.write(name)
        with open(os.path.join(mods, "load_order.txt"), "w",
                  encoding="utf-8") as handle:
            handle.write("# dreamSort load order\nAlpha\nBeta\nGamma\n")
        analyzer = RecompAnalyzer()
        analyzer.set_root(root)
        analyzer.scan()
        key = self._folder_key("recomp", mods)
        folders = {
            key: {
                "folders": [{"id": "f1", "name": "Custom",
                             "parent": None, "collapsed": False}],
                "assign": {"Alpha": "f1", "Beta": "f1", "Gamma": "f1"},
            },
        }
        view, _path = self._make_view("recomp", mods, folders)
        view.recomp = analyzer
        view.populate_recomp_list()
        self.assertEqual(view.recomp_mods_section.body.order_ids(),
                         ["Alpha", "Beta", "Gamma"])

        view.mod_rows["Beta"].checkbox.setChecked(False)
        self.assertFalse(view._is_mod_enabled("Beta"))
        messages = queue.Queue()
        analyzer.apply_changes_threaded(
            view._recomp_load_order_ids(),
            {name: view._is_mod_enabled(name) for name in analyzer.mods},
            {}, {}, {}, messages)
        self.assertFalse([m for m in queue_drain(messages)
                          if m.get("type") == "error"])

        view.populate_recomp_list()
        state = view._folder_state()
        self.assertEqual(state["assign"].get("Beta"), "f1")
        self.assertEqual(view.recomp_mods_section.body.order_ids(),
                         ["Alpha", "Beta", "Gamma"])

        # raw list also keeps the disabled line slot
        view.switch_view("raw")
        self.assertEqual(view.raw_widget.order_ids(),
                         ["Alpha", "Beta", "Gamma"])

    def test_emulator_disabled_mod_stays_in_folder(self):
        root = tempfile.mkdtemp()
        mods = os.path.join(root, "mods")
        for name in ("Alpha", "Beta", "Gamma"):
            os.makedirs(os.path.join(mods, name, "romfs"))
        key = self._folder_key("ryujinx", mods)
        folders = {
            key: {
                "folders": [{"id": "f1", "name": "Custom",
                             "parent": None, "collapsed": False}],
                "assign": {"Alpha": "f1", "Beta": "f1", "Gamma": "f1"},
            },
        }
        view, _path = self._make_view("ryujinx", mods, folders)
        states = {"Alpha": True, "~Beta": False, "Gamma": True}
        view.emulator = SimpleNamespace(
            load_order=["Alpha", "Gamma", "~Beta"],
            special_cheats_folder_name="",
            cheat_only_mods=set(),
            mod_labels={},
            mods_path=mods,
            conflicts={},
            strip_prefix=lambda name: (name[1:] if name.startswith("~")
                                       else name),
            mods_json_path="",
            is_mod_enabled=lambda name: states.get(name, True),
        )
        view.populate_mod_list()
        state = view._folder_state()
        self.assertEqual(state["assign"].get("~Beta"), "f1")
        ids = view.mod_section.body.order_ids()
        rows = mod_folders.flatten(state, ids)
        beta = next(row for row in rows if row.get("mod_id") == "~Beta")
        self.assertEqual(beta["depth"], 1)


def queue_drain(messages):
    items = []
    while True:
        try:
            items.append(messages.get_nowait())
        except queue.Empty:
            return items

if __name__ == "__main__":
    unittest.main()
