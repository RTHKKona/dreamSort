# drag and drop geometry tests

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtWidgets import QApplication

from dreamsort.ui.dnd import DropTarget, FOLDER_MIME, MOD_ROW_MIME
from dreamsort.ui.mod_folder import ModFolderItem
from dreamsort.ui.mod_list import ModListWidget
from dreamsort.ui.mod_row import ModRow, drag_ghost_pixmap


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

    def test_ghost_matches_row_height(self):
        row = mod("A")
        row.resize(320, max(24, row.sizeHint().height()))
        row.show()
        self.app.processEvents()
        self.addCleanup(row.deleteLater)
        self.addCleanup(row.hide)
        ghost = drag_ghost_pixmap("A", row.name_label.font(),
                                  device_pixel_ratio=1.0, height=row.height())
        self.assertEqual(ghost.height(), row.height())


if __name__ == "__main__":
    unittest.main()
