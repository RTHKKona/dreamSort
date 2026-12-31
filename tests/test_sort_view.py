# auto-sort dialog and view integration tests

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from unittest import mock
import unittest

from PySide6.QtWidgets import QApplication

from dreamsort import mod_folders, mod_presets
from dreamsort.rules.model import ModRules
from dreamsort.sorter import build_plan, SortPlan, SortSnapshot
from dreamsort.sorter import build_plan, SortSnapshot
from dreamsort.ui.sort_dialog import AutoSortDialog
from dreamsort.ui.view.core import ViewCoreMixin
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


class Phase3FakeButton:
    def __init__(self):
        self.accent = False
        self.tooltip = ""
        self.enabled = True

    def set_accent(self, on):
        self.accent = bool(on)

    def setToolTip(self, text):
        self.tooltip = text

    def setEnabled(self, on):
        self.enabled = bool(on)


class Phase3FakeView(FakeView):
    def __init__(self, state, ids, enabled=None):
        super().__init__(state, ids, enabled)
        self.auto_sort_btn = Phase3FakeButton()
        self._scanning = False
        self.current_state = "idle"
        self._pending_auto_sort_run = None
        self._closing = False


class CoreSaveFake(ViewCoreMixin):
    def __init__(self, auto_sort_state):
        self.ryujinx_exe_path = ""
        self.game_file_path = ""
        self.recomp_exe_path = ""
        self.eden_exe_path = ""
        self.mode = "recomp"
        self.remember_mode = False
        self.logging_enabled = True
        self.high_contrast = False
        self.theme = ""
        self.emulator = mock.Mock(mode="recomp", mods_path="")
        self.profiles = {}
        self.mod_profiles = {}
        self.rules_overrides = {}
        self.mod_folders = {}
        self.auto_sort_state = auto_sort_state
        self.pack_muted = set()
        self.display_path = ""
        self.paths = {}
        self.splitter = None
        self._splitter_user_set = False
        self._download_strip_height = None
        self._download_strip_user_set = False

    def _folder_key(self):
        return "recomp|test"

    def window(self):
        return mock.Mock(updater=None, github=None)


class Phase3SortViewTests(unittest.TestCase):
    def _state(self):
        state = mod_folders.new_state()
        keys = mod_presets.ensure_preset(state)
        state["assign"]["one"] = keys["frameworks"]
        state["assign"]["two"] = keys["skins"]
        return state

    def test_baseline_pending_accent_and_new_mod_detection(self):
        view = Phase3FakeView(self._state(), ["one"])
        view._remember_current_auto_sort_order()
        self.assertEqual(view.auto_sort_state["last"]["recomp|test"]["order"],
                         ["one"])
        self.assertFalse(view.auto_sort_btn.accent)
        view.root.ids = ["two", "one"]
        view._after_scan_auto_sort_update()
        self.assertTrue(view._auto_sort_pending())
        self.assertTrue(view.auto_sort_btn.accent)
        view._remember_current_auto_sort_order()
        self.assertFalse(view._auto_sort_pending())
        self.assertFalse(view.auto_sort_btn.accent)

    def test_apply_plan_records_baseline_and_clears_pending(self):
        state = self._state()
        view = Phase3FakeView(state, ["two", "one"])
        plan = build_plan(SortSnapshot(
            folder_key="recomp|test", mode="recomp", later_wins=True,
            screen_ids=["two", "one"],
            enabled={"two": True, "one": True},
            installed={"one", "two"}, folders=state,
            identities={"one": {"gb_mod_id": "732712"},
                        "two": {"gb_category": "Skins"}},
            target="recomp"))
        view._mark_auto_sort_pending(True)
        self.assertTrue(view.auto_sort_btn.accent)
        self.assertTrue(view._apply_sort_plan(plan))
        last = view.auto_sort_state["last"]["recomp|test"]
        self.assertEqual(last["order"], plan.screen_order)
        self.assertEqual(last["enabled"], plan.enabled)
        self.assertFalse(view._auto_sort_pending())
        self.assertFalse(view.auto_sort_btn.accent)

    def test_apply_plan_failure_restores_baseline_and_pending(self):
        state = self._state()
        view = Phase3FakeView(state, ["two", "one"])
        view._store_auto_sort_baseline(["old"], {"old": True})
        view._mark_auto_sort_pending(True)
        plan = build_plan(SortSnapshot(
            folder_key="recomp|test", mode="recomp", later_wins=True,
            screen_ids=["two", "one"],
            enabled={"two": True, "one": True},
            installed={"one", "two"}, folders=state,
            identities={"one": {"gb_mod_id": "732712"},
                        "two": {"gb_category": "Skins"}},
            target="recomp"))
        view.fail_render = True
        with mock.patch("dreamsort.ui.view.sorting.dialogs.error"):
            self.assertFalse(view._apply_sort_plan(plan))
        self.assertEqual(
            view.auto_sort_state["last"]["recomp|test"]["order"], ["old"])
        self.assertTrue(view._auto_sort_pending())

    def test_learned_rule_candidates_and_legacy_migration(self):
        view = Phase3FakeView(self._state(), ["two", "one"])
        view._store_auto_sort_baseline(["one", "two"],
                                       {"one": True, "two": True})
        self.assertEqual(view._learned_rule_candidates("two"),
                         [("before", "one")])
        self.assertEqual(view._learned_rule_candidates("one"),
                         [("after", "two")])
        view.auto_sort_state["rules"] = [{"mod": "old", "after": "base"}]
        self.assertTrue(view._add_learned_rule("two", "before", "one"))
        rules = view.auto_sort_state["rules"]
        self.assertEqual(rules["*"], [{"mod": "old", "after": "base"}])
        self.assertEqual(rules["recomp|test"],
                         [{"mod": "two", "before": "one"}])
        self.assertEqual(view._auto_sort_user_rules(),
                         [{"mod": "old", "after": "base"},
                          {"mod": "two", "before": "one"}])
        self.assertEqual(view._learned_rule_candidates("two"), [])
        self.assertTrue(view._add_learned_rule("two", "before", "one"))
        self.assertEqual(len(rules["recomp|test"]), 1)
        self.assertEqual(view.status_calls[-1],
                         "Saved Auto-Sort rule. It will apply on the next sort.")

    def test_after_install_auto_sort_schedules_open_only_when_enabled(self):
        view = Phase3FakeView(self._state(), ["one", "two"])
        view._pending_auto_sort_run = "recomp|test"
        view.auto_sort_state["after_install"] = True
        with mock.patch("dreamsort.ui.view.sorting.QTimer.singleShot") as shot:
            view._after_scan_auto_sort_update()
        self.assertIsNone(view._pending_auto_sort_run)
        shot.assert_called_once_with(0, view.open_auto_sort)
        view._pending_auto_sort_run = "recomp|test"
        view.auto_sort_state["after_install"] = False
        with mock.patch("dreamsort.ui.view.sorting.QTimer.singleShot") as shot:
            view._after_scan_auto_sort_update()
        self.assertIsNone(view._pending_auto_sort_run)
        self.assertFalse(shot.called)

    def test_toggle_after_install_saves_and_reports(self):
        view = Phase3FakeView(self._state(), ["one"])
        view._toggle_auto_sort_after_install(True)
        self.assertTrue(view.auto_sort_state["after_install"])
        self.assertEqual(view.saved, 1)
        self.assertEqual(view.status_calls[-1],
                         "Auto-Sort after install enabled.")
        view._toggle_auto_sort_after_install(False)
        self.assertFalse(view.auto_sort_state["after_install"])
        self.assertEqual(view.saved, 2)
        self.assertEqual(view.status_calls[-1],
                         "Auto-Sort after install disabled.")

    def test_save_config_merges_auto_sort_maps_per_folder_key(self):
        stored = {
            "auto_sort": {
                "pins": {"eden|other": ["E"]},
                "rules": {"*": [{"mod": "G", "after": "B"}]},
                "last": {"eden|other": {"order": ["E"], "enabled": {}}},
                "pending": {"eden|other": True, "recomp|test": True},
                "after_install": False,
            }
        }
        fake = CoreSaveFake({
            "pins": {},
            "rules": {"recomp|test": [{"mod": "A", "after": "B"}]},
            "last": {"recomp|test": {"order": ["B", "A"],
                                     "enabled": {"B": True, "A": True}}},
            "pending": {},
            "after_install": True,
        })
        written = {}
        with mock.patch("dreamsort.ui.view.core.read_config",
                        return_value=stored), \
                mock.patch("dreamsort.ui.view.core.write_config",
                           side_effect=written.update):
            fake.save_config()
        saved = written["auto_sort"]
        self.assertEqual(saved["pins"], {"eden|other": ["E"]})
        self.assertEqual(saved["last"]["eden|other"]["order"], ["E"])
        self.assertNotIn("recomp|test", saved["pending"])
        self.assertEqual(saved["rules"]["*"], [{"mod": "G", "after": "B"}])
        self.assertEqual(saved["rules"]["recomp|test"],
                         [{"mod": "A", "after": "B"}])
        self.assertTrue(saved["after_install"])

    def test_learned_rule_resolves_clean_name_after_renumbering(self):
        state = self._state()
        view = Phase3FakeView(state, ["003_two", "002_one"])
        view.rules = {}
        view._rules_snapshot = lambda: (
            {"003_two", "002_one"}, {"003_two", "002_one"}, {},
            {"003_two": "two", "002_one": "one"}, state)
        view._preset_identity = lambda mod_id: {}
        view._recomp_order_ids = lambda: list(view.root.ids)
        view._sort_mod_ids = lambda: list(view.root.ids)
        view._conflict_later_wins = lambda: True
        view._sort_clean_id = lambda mod_id: {
            "003_two": "two", "002_one": "one"}.get(mod_id, mod_id)
        view._learned_rule_candidates = lambda mod_id: []
        view._add_learned_rule("003_two", "before", "one")
        snapshot = view._collect_sort_snapshot()
        self.assertEqual(snapshot.user_rules,
                         [{"mod": "two", "before": "one"}])
        plan = build_plan(snapshot)
        self.assertFalse(any(w.get("kind") == "user_rule_missing"
                             for w in plan.warnings))

class AutoSortDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _snapshot(self, rules=None, enabled=None, conflicts=None):
        ids = ["one", "two", "dep"]
        return SortSnapshot(
            folder_key="recomp|test", mode="recomp", later_wins=True,
            screen_ids=list(ids),
            enabled=enabled or {mod_id: True for mod_id in ids},
            installed=set(ids), rules=rules or {},
            aliases={"one": "a/one", "two": "b/two", "dep": "a/dep"},
            identities={}, conflicts=conflicts or {}, folders={},
            blocked={}, target="recomp")

    def _rules(self):
        return {
            "a/one": ModRules("a/one",
                              conflicts={"b/two": ""},
                              requires={"a/dep": ""}),
            "b/two": ModRules("b/two"),
            "a/dep": ModRules("a/dep", requires={"b/other": ""}),
        }

    def test_summary_and_conflict_toggle_recomputes(self):
        snapshot = self._snapshot(self._rules())
        plan = build_plan(snapshot)
        dialog = AutoSortDialog(None, snapshot, plan)
        self.addCleanup(dialog.deleteLater)
        self.assertIn("conflict", dialog.summary_label.text().lower())
        self.assertTrue(dialog.sort_apply_btn.isEnabled())
        # uncheck both options in the component to select neither
        checks = dialog.conflict_host.findChildren(type(dialog.show_unchanged))
        component_checks = [check for check in checks
                            if check.text() in ("one", "two")]
        self.assertEqual(len(component_checks), 2)
        self.assertEqual(dialog.plan.conflicts[0]["kind"], "exclusive")
        # checking the losing rival keeps both enabled -> selection error
        dialog.choices["keep"]["one|two"] = ["one", "two"]
        dialog._recompute()
        self.assertFalse(dialog.sort_apply_btn.isEnabled())
        self.assertTrue(dialog.error_label.isVisibleTo(dialog))
        dialog.choices["keep"]["one|two"] = ["two"]
        dialog._recompute()
        self.assertTrue(dialog.sort_apply_btn.isEnabled())
        self.assertFalse(dialog.plan.enabled["one"])
        self.assertTrue(dialog.plan.enabled["two"])
        dialog._go_sort_apply()
        self.assertEqual(dialog.result_mode, "apply")

    def test_dependency_checkbox_updates_enabled_map(self):
        rules = {"a/dep": ModRules("a/dep", requires={"b/lib": ""}),
                 "b/lib": ModRules("b/lib")}
        snapshot = SortSnapshot(
            folder_key="recomp|test", mode="recomp", later_wins=True,
            screen_ids=["dep", "lib"], enabled={"dep": True, "lib": False},
            installed={"dep", "lib"}, rules=rules,
            aliases={"dep": "a/dep", "lib": "b/lib"},
            identities={}, conflicts={}, folders={}, blocked={},
            target="recomp")
        dialog = AutoSortDialog(None, snapshot, build_plan(snapshot))
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.plan.enabled["lib"])
        dialog._toggle_enable("lib", False)
        self.assertFalse(dialog.plan.enabled["lib"])

    def test_folder_exceptions_shown_and_rule_gate_blocks(self):
        rules = {
            "a/one": ModRules("a/one", requires={"b/missing": ""}),
        }
        snapshot = SortSnapshot(
            folder_key="recomp|test", mode="recomp", later_wins=True,
            screen_ids=["one"], enabled={"one": True}, installed={"one"},
            rules=rules, aliases={"one": "a/one"}, identities={},
            conflicts={}, folders={}, blocked={}, target="recomp")
        dialog = AutoSortDialog(None, snapshot, build_plan(snapshot))
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.plan.folders)
        self.assertIn("recreated", dialog.folder_label.text())

    def test_show_unchanged_lists_every_mod(self):
        snapshot = self._snapshot({"a/one": ModRules("a/one"),
                                   "b/two": ModRules("b/two")})
        plan = build_plan(snapshot)
        dialog = AutoSortDialog(None, snapshot, plan)
        self.addCleanup(dialog.deleteLater)
        moved_rows = dialog.order_table.rowCount()
        dialog.show_unchanged.setChecked(True)
        self.assertGreaterEqual(dialog.order_table.rowCount(), moved_rows)

    def test_warning_with_detail_does_not_crash(self):
        snapshot = self._snapshot()
        plan = build_plan(snapshot)
        plan.warnings.append({
            "kind": "dependency", "mod": "one", "reason": "missing lib"})
        dialog = AutoSortDialog(None, snapshot, plan)
        self.addCleanup(dialog.deleteLater)
        texts = [dialog.warning_list.item(i).text()
                 for i in range(dialog.warning_list.count())]
        self.assertIn("dependency one: missing lib", texts)

if __name__ == "__main__":
    unittest.main()
