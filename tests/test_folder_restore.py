# standard folder order tests

import unittest

from dreamsort import mod_folders, mod_presets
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
        self.assertEqual(out, ["CustomMod", "KatLib", "GP1", "Quest1",
                               "Weapon1", "Monster1", "Skin1", "Skin2"])
        rows = [row["folder"]["name"] for row in
                mod_folders.flatten(state, out) if row["kind"] == "folder"]
        self.assertEqual(rows[:3], ["Custom", "Frameworks/Libraries", "UI"])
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
        self.assertEqual(top[0], "Bugfixes")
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
        # custom block renders at the bottom in mirrored order
        self.assertEqual(ids[-1], "CustomMod")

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
        self.assertEqual(view.flat, ["Loose", "KatLib", "Skin2", "Skin1"])

    def test_ryujinx_restore_emits_mirrored(self):
        state = StandardOrderTests()._state()
        view = FakeRestoreView(
            state, ["Skin1", "KatLib", "Monster1", "GP1"], later_wins=False)
        changed = ViewPresetsMixin._restore_preset_folder_order(view)
        self.assertTrue(changed)
        self.assertLess(view.flat.index("Monster1"), view.flat.index("GP1"))
        self.assertLess(view.flat.index("GP1"), view.flat.index("KatLib"))
        self.assertLess(view.flat.index("Skin1"), view.flat.index("KatLib"))


if __name__ == "__main__":
    unittest.main()
