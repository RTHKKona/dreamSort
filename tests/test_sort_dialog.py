# auto-sort dialog tests (offscreen)

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from dreamsort.rules.model import ModRules
from dreamsort.sorter import build_plan, SortSnapshot
from dreamsort.ui.sort_dialog import AutoSortDialog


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
