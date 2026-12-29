# folder rows for the load order panel

from . import icons
from . import scale as ui_scale

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QSizePolicy,
    QVBoxLayout, QWidget,
)

from .dnd import FOLDER_MIME
from .mod_list import ModListWidget
from .mod_row import CheckMark, drag_ghost_pixmap
from .theme import token


class _FolderGlyph(QWidget):
    # small outline folder, drawn in code like the other icons
    DESIGN_W = 16.0
    DESIGN_H = 14.0

    def __init__(self, parent=None):
        super().__init__(parent)
        ui_scale.set_fixed(self, w=int(self.DESIGN_W), h=int(self.DESIGN_H))
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def paintEvent(self, _event):
        if self.width() <= 0 or self.height() <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        if icons.has_custom("category-folder"):
            # a user override replaces the built-in folder outline
            side = float(min(self.width(), self.height()))
            image = icons.pixmap("category-folder", token("textMuted"),
                                 self.devicePixelRatioF(), size=side)
            painter.drawPixmap(QPointF((self.width() - side) / 2.0,
                                       (self.height() - side) / 2.0), image)
            return
        # stretch the design-space path and pen to the zoomed widget size
        painter.scale(self.width() / self.DESIGN_W,
                      self.height() / self.DESIGN_H)
        pen = QPen(QColor(token("textMuted")))
        pen.setWidthF(1.3)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        path = QPainterPath()
        path.moveTo(1.5, 12.5)
        path.lineTo(1.5, 2.5)
        path.lineTo(5.5, 2.5)
        path.lineTo(7.0, 4.2)
        path.lineTo(14.5, 4.2)
        path.lineTo(14.5, 12.5)
        path.closeSubpath()
        painter.drawPath(path)


class _RenameEdit(QLineEdit):
    cancelled = Signal()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.cancelled.emit()
            return
        super().keyPressEvent(event)


class ModFolderHeader(QFrame):
    clicked = Signal(str)
    toggleRequested = Signal(str, bool)
    renameRequested = Signal(str)
    renameCommitted = Signal(str, str)
    contextRequested = Signal(str, object)

    def __init__(self, folder_id, name, count, collapsed, parent=None):
        super().__init__(parent)
        self.folder_id = folder_id
        self._name = name
        self.edit = None
        self._drag_origin = None
        self.setObjectName("folderRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setProperty("dropTarget", False)
        ui_scale.set_fixed(self, h=30)
        self.setCursor(Qt.PointingHandCursor)

        self._layout = QHBoxLayout(self)
        ui_scale.set_margins(self._layout, 8, 4, 8, 4)
        ui_scale.set_spacing(self._layout, 8)

        self.arrow = icons.IconLabel("chevron-right", "textMuted", size=14,
                                     parent=self)
        self.arrow.setObjectName("folderArrow")
        ui_scale.set_fixed(self.arrow, w=18)
        self._layout.addWidget(self.arrow)

        self.checkbox = CheckMark(self, size=18)
        self.checkbox.setToolTip("Enable or disable all mods in this folder")
        self.checkbox.toggled.connect(self._on_toggled)
        self._layout.addWidget(self.checkbox)

        self.glyph = _FolderGlyph(self)
        self._layout.addWidget(self.glyph)

        self.name_label = QLabel(name, self)
        self.name_label.setObjectName("folderName")
        self.name_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.name_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._layout.addWidget(self.name_label, 1)

        self.count_label = QLabel("", self)
        self.count_label.setObjectName("folderCount")
        self.count_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._layout.addWidget(self.count_label)

        self.handle = icons.IconLabel("drag-handle", "textMuted", size=14,
                                      parent=self)
        self.handle.setObjectName("dragHandle")
        ui_scale.set_fixed(self.handle, w=18)
        self.handle.setCursor(Qt.SizeAllCursor)
        self._layout.addWidget(self.handle)

        self.collapsed = bool(collapsed)
        self.arrow.set_icon_name("chevron-right" if self.collapsed
                                 else "chevron-down")
        self.set_count(count)

    def set_collapsed(self, collapsed):
        self.collapsed = bool(collapsed)
        self.arrow.set_icon_name("chevron-right" if self.collapsed
                                 else "chevron-down")

    def set_count(self, count):
        self.count_label.setText("(%d)" % int(count or 0))

    def set_folder_enabled(self, all_enabled, partial):
        self.checkbox.blockSignals(True)
        self.checkbox.setChecked(bool(all_enabled))
        self.checkbox.blockSignals(False)
        self.checkbox.set_partial(partial)

    def _on_toggled(self, checked):
        self.toggleRequested.emit(self.folder_id, bool(checked))

    def set_drop_target(self, active):
        value = "true" if active else "false"
        if self.property("dropTarget") == value:
            return
        self.setProperty("dropTarget", value)
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    # inline rename
    def begin_rename(self):
        if self.edit is not None:
            return
        self.edit = _RenameEdit(self)
        self.edit.setObjectName("folderRename")
        self.edit.setText(self._name)
        ui_scale.set_fixed(self.edit, h=22)
        self.name_label.hide()
        self._layout.insertWidget(self._layout.indexOf(self.name_label),
                                  self.edit, 1)
        self.edit.selectAll()
        self.edit.setFocus(Qt.MouseFocusReason)
        self.edit.editingFinished.connect(self._finish_rename)
        self.edit.cancelled.connect(self._cancel_rename)

    def _finish_rename(self):
        if self.edit is None:
            return
        text = self.edit.text().strip()
        self._close_edit()
        if text and text != self._name:
            self.renameCommitted.emit(self.folder_id, text)

    def _cancel_rename(self):
        self._close_edit()

    def _close_edit(self):
        edit = self.edit
        self.edit = None
        if edit is not None:
            edit.deleteLater()
        self.name_label.show()

    def set_name(self, name):
        self._name = name
        self.name_label.setText(name)

    def _set_dragging(self, active):
        value = "true" if active else "false"
        if self.property("dragging") == value:
            return
        self.setProperty("dragging", value)
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    # events
    def _on_handle(self, pos):
        return self.handle.geometry().contains(pos)

    def mousePressEvent(self, event):
        if self.edit is not None:
            super().mousePressEvent(event)
            return
        if event.button() == Qt.RightButton:
            self.contextRequested.emit(self.folder_id,
                                       event.globalPosition().toPoint())
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            if self._on_handle(pos):
                self._drag_origin = event.globalPosition().toPoint()
                event.accept()
                return
            self.clicked.emit(self.folder_id)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_origin is not None and event.buttons() & Qt.LeftButton:
            moved = (event.globalPosition().toPoint() - self._drag_origin
                     ).manhattanLength()
            if moved >= QApplication.startDragDistance():
                self._drag_origin = None
                self._start_drag()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._drag_origin is not None:
            self._drag_origin = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.edit is None:
            self.renameRequested.emit(self.folder_id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _start_drag(self):
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(FOLDER_MIME, str(self.folder_id).encode("utf-8"))
        mime.setText(self._name)
        drag.setMimeData(mime)
        pixmap = drag_ghost_pixmap(
            self._name, self.name_label.font(),
            device_pixel_ratio=self.devicePixelRatioF())
        drag.setPixmap(pixmap)
        drag.setHotSpot(QPoint(pixmap.width() // 2, pixmap.height() // 2))
        self._set_dragging(True)
        try:
            drag.exec(Qt.MoveAction)
        finally:
            try:
                self._set_dragging(False)
            except RuntimeError:
                pass


class ModFolderItem(QWidget):
    # header plus a nested row stack; the body is just another ModListWidget
    is_folder = True

    def __init__(self, folder, depth, count, parent=None):
        super().__init__(parent)
        self.folder_id = folder["id"]
        self.name = folder["name"]
        self.depth = int(depth)
        self.collapsed = bool(folder.get("collapsed"))

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 0, 0, 0, 0)
        ui_scale.set_spacing(layout, 3)
        self.header = ModFolderHeader(folder["id"], folder["name"], count,
                                      self.collapsed, self)
        layout.addWidget(self.header)
        self.body = ModListWidget(self)
        self.body.folder_id = folder["id"]
        self.body.set_folder_depth(self.depth + 1)
        self.body.setVisible(not self.collapsed)
        layout.addWidget(self.body)

    def set_collapsed(self, collapsed):
        self.collapsed = bool(collapsed)
        self.header.set_collapsed(self.collapsed)
        self.body.setVisible(not self.collapsed)

    def begin_rename(self):
        self.header.begin_rename()
