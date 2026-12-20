# filtered reorder mapping and mod row drag handles

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from dreamsort import mod_folders
from dreamsort.ui import reorder
from dreamsort.ui.main_window import DreamSortView
from dreamsort.ui.mod_list import ModListWidget
from dreamsort.ui.mod_row import ModRow


class ReorderProjectionTests(unittest.TestCase):
    def test_move_down_and_up_use_drop_index(self):
        full = ["A", "B", "C", "D"]
        self.assertEqual(
            reorder.project_subset_move(full, full, "A", 2),
            ["B", "A", "C", "D"])
        self.assertEqual(
            reorder.project_subset_move(full, full, "B", 0),
            ["B", "A", "C", "D"])
        self.assertEqual(
            reorder.project_subset_move(full, full, "D", 0),
            ["D", "A", "B", "C"])
        self.assertEqual(
            reorder.project_subset_move(full, full, "A", 4),
            ["B", "C", "D", "A"])

    def test_filtered_visible_anchors_keep_hidden_rows(self):
        full = ["A", "X", "B", "Y", "C"]
        visible = ["A", "B", "C"]
        # inserting before C lands just before C, after the hidden Y
        self.assertEqual(
            reorder.project_subset_move(full, visible, "A", 2),
            ["X", "B", "Y", "A", "C"])
        self.assertEqual(
            reorder.project_subset_move(full, visible, "C", 0),
            ["C", "A", "X", "B", "Y"])

    def test_folder_anchor_moves_mod_into_anchor_folder(self):
        state = mod_folders.new_state()
        fid = mod_folders.create_folder(state, "Group", None, ["B"])
        full = ["A", "B", "C"]
        visible = ["A", "B", "C"]
        anchor, after = reorder.target_for_move(visible, "C", 0)
        moved = mod_folders.move_mod(
            state, full, "C", state["assign"].get(anchor),
            anchor_id=anchor, anchor_after=after)
        self.assertEqual(moved, ["C", "A", "B"])
        self.assertEqual(state["assign"].get("C"), None)
        # moving C just before its own old slot drops after B and adopts B's folder
        anchor, after = reorder.target_for_move(visible, "C", 2)
        moved = mod_folders.move_mod(
            state, full, "C", state["assign"].get(anchor),
            anchor_id=anchor, anchor_after=after)
        self.assertEqual(moved, ["A", "B", "C"])
        self.assertEqual(state["assign"].get("C"), fid)


class ReorderWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_list(self, ids):
        widget = ModListWidget()
        for item in ids:
            row = ModRow(item, item, checkbox=True, draggable=True)
            widget.add_row(row)
        return widget

    def test_handle_only_for_draggable_rows(self):
        movable = ModRow("a", "A", checkbox=True, draggable=True)
        pinned = ModRow("b", "B", checkbox=True, draggable=False)
        self.assertIsNotNone(movable.handle)
        self.assertIsNone(pinned.handle)
        movable.deleteLater()
        pinned.deleteLater()

    def test_visible_reorder_updates_both_sections(self):
        root = self.make_list(["A", "B", "C", "D"])
        romfs = self.make_list(["A", "C", "D"])
        fake = SimpleNamespace(
            mode="recomp", mod_rows={}, mod_folders={},
            recomp_mods_section=SimpleNamespace(body=root),
            recomp_romfs_section=SimpleNamespace(body=romfs))
        fake._reorder_container = lambda: root
        fake._recomp_order_ids = lambda: root.order_ids()
        fake._folder_state = lambda: mod_folders.new_state()
        fake._after_order_change = lambda _msg=None: (
            DreamSortView._sync_recomp_romfs_order(fake))
        fake._apply_recomp_visible_move = lambda mod, idx, cont: (
            DreamSortView._apply_recomp_visible_move(fake, mod, idx, cont))
        DreamSortView._apply_recomp_visible_move(fake, "D", 0, romfs)
        self.assertEqual(root.order_ids(), ["D", "A", "B", "C"])
        self.assertEqual(romfs.order_ids(), ["D", "A", "C"])
        DreamSortView._move_recomp_visible(fake, "D", "down", romfs)
        # hidden B stays before C; visible order is A, D, C
        self.assertEqual(root.order_ids(), ["A", "B", "D", "C"])
        self.assertEqual(romfs.order_ids(), ["A", "D", "C"])
        root.deleteLater()
        romfs.deleteLater()


if __name__ == "__main__":
    unittest.main()