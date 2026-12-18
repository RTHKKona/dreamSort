# folder rows for the load order panel

from PySide6.QtCore import QMimeData, QPoint, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QVBoxLayout, QWidget,
)

from .dnd import FOLDER_MIME
from .mod_list import ModListWidget
from .theme import token


class _FolderGlyph(QWidget):
    # small outline folder, drawn in code like the other icons
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(16, 14)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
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
    renameRequested = Signal(str)
    renameCommitted = Signal(str, str)
    contextRequested = Signal(str, object)

    def __init__(self, folder_id, name, count, collapsed, parent=None):
        super().__init__(parent)
        self.folder_id = folder_id
        self._name = name
        self.edit = None
        self.setObjectName("folderRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setProperty("dropTarget", False)
        self.setFixedHeight(30)
        self.setCursor(Qt.PointingHandCursor)

        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(8, 4, 8, 4)
        self._layout.setSpacing(6)

        self.arrow = QLabel("", self)
        self.arrow.setObjectName("folderArrow")
        self.arrow.setFixedWidth(10)
        self.arrow.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._layout.addWidget(self.arrow)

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

        self.handle = QLabel("\u2261", self)
        self.handle.setObjectName("dragHandle")
        self.handle.setFixedWidth(18)
        self.handle.setAlignment(Qt.AlignCenter)
        self.handle.setCursor(Qt.SizeAllCursor)
        self.handle.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._layout.addWidget(self.handle)

        self.collapsed = bool(collapsed)
        self.arrow.setText("\u25b8" if self.collapsed else "\u25be")
        self.set_count(count)

    def set_collapsed(self, collapsed):
        self.collapsed = bool(collapsed)
        self.arrow.setText("\u25b8" if self.collapsed else "\u25be")

    def set_count(self, count):
        self.count_label.setText("(%d)" % int(count or 0))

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
        self.edit.setFixedHeight(22)
        self.name_label.hide()
        self._layout.insertWidget(2, self.edit, 1)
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
                self._start_drag()
                event.accept()
                return
            self.clicked.emit(self.folder_id)
            event.accept()
            return
        super().mousePressEvent(event)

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
        pixmap = self.grab()
        drag.setPixmap(pixmap)
        drag.setHotSpot(QPoint(pixmap.width() // 2, pixmap.height() // 2))
        drag.exec(Qt.MoveAction)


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
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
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

    def member_count(self):
        return len(self.body.order_ids())