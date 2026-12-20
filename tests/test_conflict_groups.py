# conflict declaration grouping and disclosure behavior

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QPoint
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMenu

from dreamsort import i18n
from dreamsort.constants import Colors
from dreamsort.ui import main_window as mw
from dreamsort.ui import scale
from dreamsort.ui.conflict_groups import (
    ConflictRow, family_key, group_resolved, plan_conflicts,
)
from dreamsort.ui.details_panel import (
    ChipCell, ConflictGroupCell, DetailsPanel, RowGroup, SectionHeader,
)
from dreamsort.ui.main_window import DreamSortView


def resolved(ref, name=None):
    return ConflictRow(name or ref, "not installed \u2713",
                       Colors.RESOLVED_CONFLICT, ref, False, ref)


class ConflictGroupingTests(unittest.TestCase):
    def test_titanbreak_variants_share_one_family(self):
        rows = [resolved("handburger/titanbreak-" + tail, tail) for tail in (
            "master-hp", "master-loot", "veteran", "veryhard-loot-hp",
            "standard-hp", "easy-loot", "scaredycat-hp")]
        active, families = plan_conflicts(rows)
        self.assertEqual(active, [])
        self.assertEqual(len(families), 1)
        self.assertEqual(families[0].key, "handburger/titanbreak")
        self.assertEqual(len(families[0].rows), len(rows))
        self.assertEqual(families[0].label, "handburger/titanbreak*")

    def test_unrelated_same_author_refs_do_not_group(self):
        self.assertNotEqual(
            family_key("handburger/questlog"),
            family_key("handburger/titanbreak-veteran"))
        rows = [resolved("handburger/questlog"),
                resolved("handburger/titanbreak-veteran")]
        families = group_resolved(rows)
        self.assertEqual(len(families), 1)
        self.assertEqual(families[0].key, "__other__")
        self.assertEqual(len(families[0].rows), 2)

    def test_active_rows_first_and_remaining_family_collapsed(self):
        rows = [resolved("handburger/titanbreak-default"),
                resolved("handburger/titanbreak-veteran"),
                ConflictRow("Master", "active \u2715", Colors.CONFLICT,
                            "titanbreak-master", True,
                            "handburger/titanbreak-master")]
        active, families = plan_conflicts(rows)
        self.assertEqual([row.name for row in active], ["Master"])
        self.assertEqual(len(families), 1)
        self.assertEqual(len(families[0].rows), 2)

    def test_chinese_labels_use_capital_codes(self):
        i18n.initialize("en")
        self.assertIn("(chS)", i18n.t("locale.name.zh-Hans"))
        self.assertIn("(chT)", i18n.t("locale.name.zh-Hant"))


class ConflictDisclosureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        scale._percent = 100

    def test_height_changes_when_expanded(self):
        toggles = []
        cell = ConflictGroupCell(
            "handburger/titanbreak", 4,
            [("\u2713 item %d" % i, "tooltip", Colors.RESOLVED_CONFLICT)
             for i in range(4)],
            expanded=False, on_toggle=toggles.append)
        cell.resize(240, 200)
        collapsed = cell.heightForWidth(180)
        self.assertFalse(cell.wrap.isVisible())
        cell.toggle.setChecked(True)
        self.assertTrue(toggles[-1])
        expanded = cell.heightForWidth(180)
        self.assertGreater(expanded, collapsed)
        cell.toggle.setChecked(False)
        self.assertFalse(toggles[-1])
        self.assertEqual(cell.heightForWidth(180), collapsed)
        cell.deleteLater()

    def test_sheet_fields_accepts_disclosure_cell(self):
        panel = DetailsPanel()
        panel.sheet()
        cell = ConflictGroupCell(
            "handburger/titanbreak", 2,
            [("\u2713 a", "a", Colors.RESOLVED_CONFLICT),
             ("\u2713 b", "b", Colors.RESOLVED_CONFLICT)])
        panel.sheet_fields([("Conflicts", cell, {})])
        panel.resize(420, 320)
        panel.show()
        self.app.processEvents()
        self.assertGreater(panel._body.minimumHeight(), 0)
        panel.close()
        panel.deleteLater()

    def test_separators_follow_conflict_disclosure(self):
        panel = DetailsPanel()
        panel.resize(900, 1000)
        panel.show()
        panel.sheet()
        panel.sheet_group("Dependencies")
        cell = ConflictGroupCell(
            "handburger/titanbreak", 27,
            [("\u2713 handburger/titanbreak-de-%02d" % i, "tip",
              Colors.RESOLVED_CONFLICT) for i in range(27)])
        panel.sheet_fields([
            ("Requires", ChipCell([
                ("\u2713 scrimas/mhgu-definitive-edition",
                 Colors.RESOLVED_CONFLICT)]), {}),
            ("Conflicts", cell, {}),
            ("Order", "#1 of 30", {}),
            ("Load order", "No rules", {}),
        ])
        panel.sheet_group("Installed")
        panel.sheet_fields([
            ("Location", "C:\\Users\\H\\x\\Mod", {}),
            ("Contents", "romFS, exefs", {}),
        ])
        panel.sheet_group("Conflicting Files")
        panel.sheet_text("No conflicts detected for this mod.",
                         colour=Colors.TEXT_MUTED)
        self.app.processEvents()
        self.app.processEvents()

        def assert_rules_aligned():
            for group in panel._body.findChildren(RowGroup):
                for index, rule in enumerate(group.rules):
                    row = group.rows[index]
                    self.assertEqual(
                        rule.y(),
                        group.y() + row.y() + row.height() - 1)
            for header in panel._body.findChildren(SectionHeader):
                self.assertEqual(
                    header.rule.y(),
                    header.y() + header.title.y()
                    + header.title.height() - 1)

        assert_rules_aligned()
        cell.toggle.setChecked(True)
        self.app.processEvents()
        self.app.processEvents()
        panel.refit()
        self.app.processEvents()
        assert_rules_aligned()
        installed = panel._body.findChildren(RowGroup)[1]
        conflict_bottom = cell.mapTo(panel._body, QPoint(0, cell.height())).y()
        self.assertGreater(installed.y(), conflict_bottom)
        self.assertGreater(installed.rules[0].y(), conflict_bottom)

        cell.toggle.setChecked(False)
        self.app.processEvents()
        self.app.processEvents()
        panel.refit()
        self.app.processEvents()
        assert_rules_aligned()
        panel.close()
        panel.deleteLater()

    def test_clear_hides_old_sheet_without_top_level_flash(self):
        panel = DetailsPanel()
        panel.resize(400, 300)
        panel.show()
        sheet = panel.sheet()
        panel.sheet_text("old content")
        QApplication.processEvents()
        self.assertTrue(sheet.isVisible())
        panel.clear()
        self.assertFalse(sheet.isVisible())
        self.assertFalse(sheet.isWindow())
        panel.deleteLater()

    def test_more_menu_tools_helpers_live_on_view(self):
        for name in ("_imported_tools", "_launch_tool", "_open_tool_folder"):
            self.assertTrue(callable(getattr(DreamSortView, name, None)), name)
        view = DreamSortView.__new__(DreamSortView)
        view.more_menu = QMenu()
        view.mode = "recomp"
        for name in ("run_scan", "open_mod_directory", "_auto_find_mods",
                     "open_arcbarber", "clear_all_mods"):
            setattr(view, name, lambda: None)
        with patch.object(mw.tool_registry, "read_registry", return_value={}), \
                patch.object(mw, "action_icon", return_value=QIcon()):
            DreamSortView._fill_more_menu(view)
            self.assertEqual(DreamSortView._imported_tools(view), [])
        self.assertTrue(view.more_menu.actions())

    def test_rule_status_rows_builds_conflict_entries(self):
        rule = SimpleNamespace(
            mod_id="self", requires={},
            conflicts={"handburger/titanbreak-master-hp": "*"})
        fake = SimpleNamespace(
            _rules_snapshot=lambda: ({}, set(), {}, {}, {}),
            _friendly_name=lambda _dep, ident: ident)
        _requires, conflicts, counts = DreamSortView._rule_status_rows(
            fake, rule)
        self.assertEqual(len(conflicts), 1)
        self.assertIsInstance(conflicts[0], ConflictRow)
        self.assertEqual(conflicts[0].ref,
                         "handburger/titanbreak-master-hp")
        self.assertEqual(counts["conflicts"], 1)


if __name__ == "__main__":
    unittest.main()