# conflict declaration grouping and disclosure behavior

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

from PySide6.QtWidgets import QApplication

from dreamsort import i18n
from dreamsort.constants import Colors
from dreamsort.ui import scale
from dreamsort.ui.conflict_groups import (
    ConflictRow, family_key, group_resolved, plan_conflicts,
)
from dreamsort.ui.details_panel import ConflictGroupCell, DetailsPanel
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