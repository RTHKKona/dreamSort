# drag geometry, mod row handles, and filtered reorder tests

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace
import json
import tempfile
import unittest

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from dreamsort import mod_folders
from dreamsort.storage import config
from dreamsort.ui import reorder
from dreamsort.ui import theme
from dreamsort.ui.dnd import DropTarget, FOLDER_MIME, MOD_ROW_MIME
from dreamsort.ui.main_window import DreamSortView
from dreamsort.ui.mod_folder import ModFolderItem
from dreamsort.ui.mod_list import ModListWidget
from dreamsort.ui.mod_row import ModRow, drag_ghost_pixmap

class ReorderProjectionTests(unittest.TestCase):
    def test_reorder_projection_cases(self):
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

        full = ["A", "X", "B", "Y", "C"]
        visible = ["A", "B", "C"]
        # inserting before C lands just before C, after the hidden Y
        self.assertEqual(
            reorder.project_subset_move(full, visible, "A", 2),
            ["X", "B", "Y", "A", "C"])
        self.assertEqual(
            reorder.project_subset_move(full, visible, "C", 0),
            ["C", "A", "X", "B", "Y"])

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

    def test_mod_row_name_elides_then_restores_full_text(self):
        name = "A very long mod name " * 6
        row = ModRow("long", name, checkbox=True, draggable=True)
        row.resize(240, max(30, row.sizeHint().height()))
        row.show()
        self.app.processEvents()
        label = row.name_label
        self.assertEqual(label.fullText(), name)
        self.assertTrue(label.text().endswith("\u2026"))
        self.assertEqual(label.toolTip(), name)
        row.resize(4000, row.height())
        self.app.processEvents()
        self.assertEqual(label.text(), name)
        self.assertEqual(label.toolTip(), "")
        row.deleteLater()

    def test_drag_starts_after_threshold_and_uses_compact_ghost(self):
        pinned = ModRow("b", "B", checkbox=True, draggable=False)
        self.assertIsNone(pinned.handle)
        pinned.deleteLater()
        row = ModRow("a", "Alpha", checkbox=True, draggable=True)
        self.assertIsNotNone(row.handle)
        row.resize(320, max(30, row.sizeHint().height()))
        row.show()
        self.app.processEvents()
        calls = []
        row._start_drag = lambda: calls.append(1)
        press_pos = row.handle.geometry().center()
        press = QMouseEvent(
            QEvent.MouseButtonPress, QPointF(press_pos),
            QPointF(row.mapToGlobal(press_pos)), Qt.LeftButton,
            Qt.LeftButton, Qt.NoModifier)
        row.mousePressEvent(press)
        self.assertEqual(calls, [])
        self.assertIsNotNone(row._drag_origin)
        move_pos = press_pos - QPoint(30, 0)
        move = QMouseEvent(
            QEvent.MouseMove, QPointF(move_pos),
            QPointF(row.mapToGlobal(move_pos)), Qt.NoButton,
            Qt.LeftButton, Qt.NoModifier)
        row.mouseMoveEvent(move)
        self.assertEqual(calls, [1])
        self.assertIsNone(row._drag_origin)

        pixmap = drag_ghost_pixmap(
            "A very long mod name " * 8, row.name_label.font(),
            max_width=180, device_pixel_ratio=1.0)
        self.assertFalse(pixmap.isNull())
        self.assertLessEqual(pixmap.width(), 182)
        self.assertGreater(pixmap.height(), 0)
        image = pixmap.toImage()
        self.assertGreater(image.pixelColor(
            max(1, image.width() // 2), image.height() // 2).alpha(), 0)

        row._set_dragging(True)
        self.assertEqual(row.property("dragging"), "true")
        row._set_dragging(False)
        self.assertEqual(row.property("dragging"), "false")
        self.assertIn("QFrame#dropIndicator",
                      theme.build_qss(theme.tokens(), False))
        sized = drag_ghost_pixmap("A", row.name_label.font(),
                                  device_pixel_ratio=1.0, height=row.height())
        self.assertEqual(sized.height(), row.height())

        idle = ModRow("b", "Beta", checkbox=True, draggable=True)
        idle.resize(320, max(30, idle.sizeHint().height()))
        idle.show()
        self.app.processEvents()
        idle_calls = []
        idle._start_drag = lambda: idle_calls.append(1)
        pos = idle.handle.geometry().center()
        idle.mousePressEvent(QMouseEvent(
            QEvent.MouseButtonPress, QPointF(pos),
            QPointF(idle.mapToGlobal(pos)), Qt.LeftButton,
            Qt.LeftButton, Qt.NoModifier))
        idle.mouseReleaseEvent(QMouseEvent(
            QEvent.MouseButtonRelease, QPointF(pos),
            QPointF(idle.mapToGlobal(pos)), Qt.LeftButton,
            Qt.NoButton, Qt.NoModifier))
        self.assertIsNone(idle._drag_origin)
        idle.mouseMoveEvent(QMouseEvent(
            QEvent.MouseMove, QPointF(pos - QPoint(30, 0)),
            QPointF(idle.mapToGlobal(pos - QPoint(30, 0))), Qt.NoButton,
            Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(idle_calls, [])
        row.deleteLater()
        idle.deleteLater()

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

    def test_rescan_keeps_romfs_section_and_scroll(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "config.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"logging_enabled": False}, handle)
        old_path = config.config_path
        config.config_path = lambda: path
        view = DreamSortView("recomp")
        view.run_scan = lambda: None
        try:
            ordered = [("Mod%02d" % i, {"enabled": True,
                                       "has_romfs": i % 2 == 0})
                       for i in range(30)]
            view.recomp = SimpleNamespace(
                get_ordered_mods=lambda: ordered,
                plugins=[], patches=[], cheats={}, modules={},
                engine_modules_path="", mods_path=tmp)
            view._recomp_recolor_all = lambda: None
            view._renumber_mod_rows = lambda: None
            view.resize(700, 480)
            view.show()
            self.app.processEvents()
            view.populate_recomp_list()
            self.app.processEvents()

            romfs = view.recomp_romfs_section
            self.assertTrue(romfs.collapsed)
            romfs.toggle()
            self.app.processEvents()
            bar = view.list_scroll.verticalScrollBar()
            self.assertGreater(bar.maximum(), 0)
            bar.setValue(min(romfs.y(), bar.maximum()))
            self.app.processEvents()
            saved = bar.value()
            self.assertGreater(saved, 0)

            view.populate_recomp_list()
            self.app.processEvents()
            self.assertFalse(view.recomp_romfs_section.collapsed)
            self.assertGreater(view.list_scroll.verticalScrollBar().value(), 0)
            self.assertEqual(view.list_scroll.verticalScrollBar().value(), saved)

            # section collapse state also survives when it is the user's view
            view.recomp_mods_section.toggle()
            self.app.processEvents()
            view.populate_recomp_list()
            self.app.processEvents()
            self.assertTrue(view.recomp_mods_section.collapsed)
            self.assertFalse(view.recomp_romfs_section.collapsed)
        finally:
            config.config_path = old_path
            view.shutdown(1000)
            view.hide()
            view.deleteLater()
            self.app.processEvents()

class DropEvent:
    def __init__(self, mime, y):
        self._mime = mime
        self._y = float(y)

    def position(self):
        return QPointF(20, self._y)

    def mimeData(self):
        return self._mime

    def acceptProposedAction(self):
        pass

    def ignore(self):
        pass


def mod(row_id):
    return ModRow(row_id, row_id, checkbox=True, draggable=True)


def folder(folder_id, name, collapsed=False):
    return ModFolderItem({"id": folder_id, "name": name,
                          "collapsed": collapsed,
                          "parent": None}, 0, 0)


class DragGeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _flat(self):
        widget = ModListWidget()
        widget.resize(420, 260)
        for row_id in ("A", "B", "C", "D"):
            widget.add_row(mod(row_id))
        widget.show()
        self.app.processEvents()
        self.addCleanup(widget.deleteLater)
        self.addCleanup(widget.hide)
        return widget

    def test_top_drop_positions_land_before_first(self):
        widget = self._flat()
        first = widget.find_row("A")
        top = first.mapTo(widget, first.rect().topLeft()).y()
        midpoint = top + first.height() / 2.0
        ghost = drag_ghost_pixmap("A", first.name_label.font(),
                                  device_pixel_ratio=1.0,
                                  height=first.height())
        ghost_pointer = top + ghost.height() / 2.0
        for y in (0, top, midpoint, ghost_pointer):
            target = widget._target_for_point(type("P", (), {"y": lambda s, v=y: v})())
            self.assertEqual(target, DropTarget("before", "mod", "A"),
                             "y=%s" % y)

    def test_drop_event_resolves_fresh_and_ignores_stale_index(self):
        widget = self._flat()
        seen = []
        widget.entryDropped.connect(
            lambda kind, source, target: seen.append((kind, source, target)))
        widget._drop_index = 99
        mime = QMimeData()
        mime.setData(MOD_ROW_MIME, b"D")
        widget.dropEvent(DropEvent(mime, 0))
        self.assertEqual(seen, [("mod", "D",
                                 DropTarget("before", "mod", "A"))])

    def test_folder_header_zones(self):
        widget = ModListWidget()
        widget.resize(420, 300)
        folders = [folder("f1", "One"), folder("f2", "Two"),
                   folder("f3", "Three")]
        for item in folders:
            widget.add_item(item)
        widget.show()
        self.app.processEvents()
        self.addCleanup(widget.deleteLater)
        self.addCleanup(widget.hide)

        header = folders[0].header
        top = header.mapTo(widget, header.rect().topLeft()).y()
        height = header.height()
        cases = [
            (top, "before"),
            (top + 1, "before"),
            # sticky top band covers the first header's upper half
            (top + height * 0.5, "before"),
            (top + height * 0.75, "into"),
            (top + height - 2, "after"),
        ]
        for y, kind in cases:
            target = widget._target_for_point(
                type("P", (), {"y": lambda s, v=y: v})())
            self.assertEqual(target, DropTarget(kind, "folder", "f1"),
                             "y=%s" % y)
        second = folders[1].header
        second_top = second.mapTo(widget, second.rect().topLeft()).y()
        target = widget._target_for_point(
            type("P", (), {"y": lambda s, v=second_top + second.height() / 2: v})())
        self.assertEqual(target, DropTarget("into", "folder", "f2"))

    def test_folder_drop_emits_typed_target(self):
        widget = ModListWidget()
        widget.resize(420, 300)
        first = folder("f1", "One")
        widget.add_item(first)
        widget.add_item(folder("f2", "Two"))
        widget.show()
        self.app.processEvents()
        self.addCleanup(widget.deleteLater)
        self.addCleanup(widget.hide)
        seen = []
        widget.entryDropped.connect(
            lambda kind, source, target: seen.append((kind, source, target)))
        header = first.header
        top = header.mapTo(widget, header.rect().topLeft()).y()
        mime = QMimeData()
        mime.setData(FOLDER_MIME, b"f2")
        widget.dropEvent(DropEvent(mime, top + 1))
        self.assertEqual(seen, [("folder", "f2",
                                 DropTarget("before", "folder", "f1"))])

    def test_collapsed_and_empty_folders_are_visible_targets(self):
        widget = ModListWidget()
        widget.resize(420, 300)
        collapsed = folder("f1", "Collapsed", collapsed=True)
        empty = folder("f2", "Empty")
        widget.add_item(collapsed)
        widget.add_item(empty)
        widget.show()
        self.app.processEvents()
        self.addCleanup(widget.deleteLater)
        self.addCleanup(widget.hide)
        entries = widget._visible_entries()
        self.assertEqual([entry[0] for entry in entries], ["f1", "f2"])
        self.assertFalse(collapsed.body.isVisible())

if __name__ == "__main__":
    unittest.main()
