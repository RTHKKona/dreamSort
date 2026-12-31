# auto-sort view integration tests

import unittest
from unittest import mock

from dreamsort import mod_folders, mod_presets
from dreamsort.rules.model import ModRules
from dreamsort.sorter import build_plan, SortPlan, SortSnapshot
from dreamsort.ui.view.sorting import ViewSortMixin


class FakeContainer:
    def __init__(self, ids):
        self.ids = list(ids)

    def order_ids(self):
        return list(self.ids)

    def reorder_to(self, ids):
        self.ids = list(ids)
        return True


class FakeView(ViewSortMixin):
    def __init__(self, state, ids, enabled=None):
        self.mode = "recomp"
        self.state = state
        self.mod_folders = {"recomp|test": state}
        self.root = FakeContainer(ids)
        self.enabled = {mod_id: True for mod_id in ids}
        if enabled:
            self.enabled.update(enabled)
        self.saved = 0
        self.status_calls = []
        self.order_changes = []
        self.fail_render = False
        self.auto_sort_state = {"pins": {}, "rules": [],
                                "show_unchanged": False}

    def _folder_key(self):
        return "recomp|test"

    def _reorder_container(self):
        return self.root

    def _folder_state(self):
        return self.mod_folders["recomp|test"]

    def _conflict_later_wins(self):
        return True

    def _is_mod_enabled(self, mod_id):
        return bool(self.enabled.get(mod_id, True))

    def _set_mod_enabled(self, mod_id, on, *, emit=True):
        self.enabled[mod_id] = bool(on)

    def save_config(self):
        self.saved += 1

    def _render_folder_tree(self, container, flat_ids):
        if self.fail_render:
            raise RuntimeError("boom")
        container.ids = list(flat_ids)

    def _after_order_change(self, text=None, *, edit=True):
        if edit and not getattr(self, "_sort_plan_active", False):
            invalidator = getattr(self, "_invalidate_auto_sort_undo", None)
            if callable(invalidator):
                invalidator()
        self.order_changes.append(text)

    def _status(self, text):
        self.status_calls.append(text)

    def _rules_snapshot(self):
        return ({"one", "two"}, {"one", "two"}, self.rules,
                {"one": "a/one", "two": "b/two"}, self.state)

    def _recomp_order_ids(self):
        return list(self.root.ids)

    def _preset_identity(self, mod_id):
        return {}


class SortViewApplyTests(unittest.TestCase):
    def _state(self):
        state = mod_folders.new_state()
        keys = mod_presets.ensure_preset(state)
        state["assign"]["one"] = keys["frameworks"]
        state["assign"]["two"] = keys["skins"]
        return state

    def test_collect_snapshot(self):
        view = FakeView(self._state(), ["two", "one"])
        view.rules = {"a/one": ModRules("a/one")}
        snapshot = view._collect_sort_snapshot()
        self.assertEqual(snapshot.screen_ids, ["two", "one"])
        self.assertEqual(snapshot.enabled, {"two": True, "one": True})
        self.assertEqual(snapshot.target, "recomp")
        self.assertIsInstance(snapshot, SortSnapshot)

    def test_apply_plan_installs_order_state_and_enabled(self):
        state = self._state()
        view = FakeView(state, ["two", "one"])
        plan = build_plan(SortSnapshot(
            folder_key="recomp|test", mode="recomp", later_wins=True,
            screen_ids=["two", "one"],
            enabled={"two": True, "one": True},
            installed={"one", "two"}, folders=state,
            identities={"one": {"gb_mod_id": "732712"},
                        "two": {"gb_category": "Skins"}},
            target="recomp"))
        old_plan_enabled = dict(plan.enabled)
        plan.enabled["two"] = False
        self.assertTrue(view._apply_sort_plan(plan, status_text="ok"))
        self.assertEqual(view.root.ids, plan.screen_order)
        self.assertEqual(view.mod_folders["recomp|test"]["assign"],
                         plan.folder_state["assign"])
        self.assertFalse(view.enabled["two"])
        self.assertEqual(view.saved, 1)
        self.assertEqual(view.order_changes, ["ok"])

    def test_apply_plan_reverts_when_render_fails(self):
        state = self._state()
        view = FakeView(state, ["two", "one"])
        original_state = mod_folders.clean_state(state)
        plan = build_plan(SortSnapshot(
            folder_key="recomp|test", mode="recomp", later_wins=True,
            screen_ids=["two", "one"],
            enabled={"two": True, "one": True},
            installed={"one", "two"}, folders=state,
            identities={"one": {"gb_mod_id": "732712"},
                        "two": {"gb_category": "Skins"}},
            target="recomp"))
        plan.enabled["two"] = False
        view.fail_render = True
        with mock.patch("dreamsort.ui.view.sorting.dialogs.error") as err:
            self.assertFalse(view._apply_sort_plan(plan))
            self.assertTrue(err.called)
        self.assertEqual(view.root.ids, ["two", "one"])
        self.assertTrue(view.enabled["two"])
        self.assertEqual(mod_folders.clean_state(
            view.mod_folders["recomp|test"]), original_state)

    def test_projection_failure_rejected_without_trim(self):
        state = mod_folders.new_state()
        keys = mod_presets.ensure_preset(state)
        state["assign"].update({
            "one": keys["frameworks"], "two": keys["ui"],
            "three": keys["frameworks"]})
        view = FakeView(state, ["one", "two", "three"])
        plan = SortPlan(
            mode="recomp", later_wins=True, folder_key="recomp|test",
            screen_order=["one", "two", "three"],
            enabled={"one": True, "two": True, "three": True},
            folder_state=state)
        with mock.patch("dreamsort.ui.view.sorting.dialogs.error") as err:
            self.assertFalse(view._apply_sort_plan(plan))
            self.assertTrue(err.called)
        self.assertEqual(view.root.ids, ["one", "two", "three"])
        self.assertEqual(view.saved, 0)

    def test_pin_toggles_config_and_snapshot_reads_pins(self):
        state = self._state()
        view = FakeView(state, ["two", "one"])
        view.rules = {}
        self.assertFalse(view._is_mod_pinned("one"))
        view._toggle_pin("one")
        self.assertTrue(view._is_mod_pinned("one"))
        self.assertEqual(view.auto_sort_state["pins"]["recomp|test"], ["one"])
        self.assertEqual(view.saved, 1)
        snapshot = view._collect_sort_snapshot()
        self.assertEqual(snapshot.pins, {"one"})
        view._toggle_pin("one")
        self.assertFalse(view._is_mod_pinned("one"))
        self.assertNotIn("recomp|test", view.auto_sort_state["pins"])
        self.assertEqual(view.saved, 2)

    def test_sort_only_undo_restores_order_enabled_and_folders(self):
        state = self._state()
        view = FakeView(state, ["two", "one"], enabled={"two": False})
        old_state = mod_folders.clean_state(state)
        plan = build_plan(SortSnapshot(
            folder_key="recomp|test", mode="recomp", later_wins=True,
            screen_ids=["two", "one"],
            enabled={"two": False, "one": True},
            installed={"one", "two"}, folders=state,
            identities={"one": {"gb_mod_id": "732712"},
                        "two": {"gb_category": "Skins"}},
            target="recomp"))
        plan.enabled["two"] = True
        plan.enabled["one"] = False
        self.assertTrue(view._apply_sort_plan(plan, record_undo=True))
        self.assertTrue(view._can_undo_auto_sort())
        self.assertEqual(view.root.ids, plan.screen_order)
        self.assertFalse(view._is_mod_enabled("one"))
        self.assertTrue(view._undo_auto_sort())
        self.assertEqual(view.root.ids, ["two", "one"])
        self.assertTrue(view._is_mod_enabled("one"))
        self.assertFalse(view._is_mod_enabled("two"))
        self.assertEqual(mod_folders.clean_state(
            view.mod_folders["recomp|test"]), old_state)
        self.assertFalse(view._can_undo_auto_sort())

    def test_undo_invalidated_by_later_edit_or_apply_plan(self):
        state = self._state()
        view = FakeView(state, ["two", "one"])
        plan = build_plan(SortSnapshot(
            folder_key="recomp|test", mode="recomp", later_wins=True,
            screen_ids=["two", "one"],
            enabled={"two": True, "one": True},
            installed={"one", "two"}, folders=state,
            identities={"one": {"gb_mod_id": "732712"},
                        "two": {"gb_category": "Skins"}},
            target="recomp"))
        self.assertTrue(view._apply_sort_plan(plan, record_undo=True))
        self.assertTrue(view._can_undo_auto_sort())
        view._after_order_change("edited")
        self.assertFalse(view._can_undo_auto_sort())
        self.assertTrue(view._apply_sort_plan(plan, record_undo=True))
        self.assertTrue(view._can_undo_auto_sort())
        self.assertTrue(view._apply_sort_plan(plan))
        self.assertFalse(view._can_undo_auto_sort())


if __name__ == "__main__":
    unittest.main()
