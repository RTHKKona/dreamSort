# mod list

from . import scale as ui_scale

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from .dnd import (
    DropTarget, folder_id_from_mime, has_folder, has_local_urls, has_mod_row,
    mod_id_from_mime, paths_from_mime,
)
from .mod_row import ModRow


class ModListWidget(QWidget):
    # row stack; folder bodies are stacks of their own

    dropPaths = Signal(list)          # install
    reorderRequested = Signal(str, int)  # keyboard/button move, pre-removal index
    folderMoved = Signal(str, object, int)  # legacy folder drop
    modIntoFolder = Signal(str, str)  # legacy folder drop
    entryDropped = Signal(str, str, object)  # source kind, source id, DropTarget

    def __init__(self, parent=None, accept_drops=True):
        super().__init__(parent)
        self.setObjectName("modContainer")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self._layout = QVBoxLayout(self)
        ui_scale.set_margins(self._layout, 5, 2, 5, 2)
        ui_scale.set_spacing(self._layout, 4)
        self._layout.addStretch(1)

        self._items = []          # rows and folder items
        self.rows = {}            # mod_id -> row (direct children)
        self.folder_id = None
        self._drop_index = None
        self._drop_folder = None
        self._drop_target = None
        self._indicator = None
        self.setAcceptDrops(accept_drops)

    # contents
    def items(self):
        return list(self._items)

    def set_folder_depth(self, depth):
        # indent the whole stack one level per folder depth
        self._layout.setContentsMargins(5 + int(depth) * 14, 2, 5, 2)

    def add_item(self, widget):
        self._items.append(widget)
        self._layout.insertWidget(self._layout.count() - 1, widget)

    def add_row(self, row):
        self.rows[row.mod_id] = row
        self.add_item(row)

    def clear_items(self):
        for widget in self._items:
            self._layout.removeWidget(widget)
            widget.hide()
            widget.deleteLater()
        self._items = []
        self.rows = {}
        self._drop_index = None
        self._drop_folder = None
        self._drop_target = None
        self._hide_indicator()

    def remove_row(self, row, delete=True):
        if row is None or row not in self._items:
            return False
        self._items.remove(row)
        self._layout.removeWidget(row)
        self.rows.pop(row.mod_id, None)
        if delete:
            row.hide()
            row.deleteLater()
        return True

    @staticmethod
    def _is_folder(widget):
        return (not isinstance(widget, ModRow)
                and isinstance(getattr(widget, "body", None), ModListWidget))

    def row_widgets(self):
        rows = []
        for widget in self._items:
            if isinstance(widget, ModRow):
                rows.append(widget)
            elif self._is_folder(widget):
                rows.extend(widget.body.row_widgets())
        return rows

    def sortable_rows(self):
        # orderable rows, folder members included, in display order
        return [row for row in self.row_widgets() if row.checkbox is not None]

    def order_ids(self):
        return [row.mod_id for row in self.row_widgets()]

    def find_row(self, mod_id):
        row = self.rows.get(mod_id)
        if row is not None:
            return row
        for widget in self._items:
            if self._is_folder(widget):
                found = widget.body.find_row(mod_id)
                if found is not None:
                    return found
        return None

    # reorder (flat stacks; folder trees go through the window)

    def _sync_layout(self):
        for widget in self._items:
            self._layout.removeWidget(widget)
        for index, widget in enumerate(self._items):
            self._layout.insertWidget(index, widget)

    def move_row(self, mod_id, target_index):
        # move to index
        row = self.rows.get(mod_id)
        if row is None or row not in self._items:
            return False
        if row.checkbox is None:
            # not orderable
            return False
        rows = self.sortable_rows()
        others = [w for w in rows if w is not row]
        target_index = max(0, min(int(target_index), len(others)))
        # keep the rest in order
        if target_index >= len(others):
            anchor = None
        else:
            anchor = others[target_index]
        self._items.remove(row)
        if anchor is None:
            # past the last row
            if rows:
                last = others[-1] if others else None
                if last is not None:
                    position = self._items.index(last) + 1
                else:
                    position = 0
            else:
                position = 0
            self._items.insert(position, row)
        else:
            self._items.insert(self._items.index(anchor), row)
        self._sync_layout()
        return True

    def reorder_to(self, ordered_ids):
        # top, in this order
        rows = {w.mod_id: w for w in self.sortable_rows()}
        head = [rows[i] for i in ordered_ids if i in rows]
        if not head:
            return False
        sortable = self.sortable_rows()
        sortable_ids = {id(w) for w in sortable}
        rest = [w for w in sortable if w not in head]
        kept = [w for w in self._items if id(w) not in sortable_ids]
        self._items = head + rest + kept
        self._sync_layout()
        return True

    # drag and drop
    def _visible_entries(self):
        # direct child rows and folder headers, including empty/collapsed ones
        entries = []
        for widget in self._items:
            if not widget.isVisible():
                continue
            if isinstance(widget, ModRow):
                top = widget.mapTo(self, QPoint(0, 0)).y()
                entries.append((widget.mod_id, "mod", widget, top,
                                top + widget.height()))
            elif self._is_folder(widget):
                header = widget.header
                if not header.isVisible():
                    continue
                top = header.mapTo(self, QPoint(0, 0)).y()
                entries.append((widget.folder_id, "folder", widget, top,
                                top + header.height()))
        return entries

    def _target_for_point(self, pos):
        entries = self._visible_entries()
        if not entries:
            return DropTarget("after", "end", "")
        y = pos.y()
        for index, (target_id, kind, widget, top, bottom) in enumerate(entries):
            if y > bottom and index < len(entries) - 1:
                continue
            if y < top and index > 0:
                continue
            height = max(1, bottom - top)
            if kind == "mod":
                if y <= top + height / 2.0:
                    return DropTarget("before", "mod", target_id)
                return DropTarget("after", "mod", target_id)
            top_band = height * 0.25
            if index == 0:
                # sticky top band beats the folder header's upper half
                top_band = max(top_band, float(ui_scale.px(18)))
            if y <= top + top_band:
                return DropTarget("before", "folder", target_id)
            if y >= bottom - height * 0.2:
                return DropTarget("after", "folder", target_id)
            return DropTarget("into", "folder", target_id)
        target_id, kind, _widget, top, bottom = entries[-1]
        return DropTarget("after", kind, target_id)

    def _target_rect(self, target):
        for target_id, kind, widget, top, bottom in self._visible_entries():
            if target_id == target.target_id and kind == target.target_type:
                return top, bottom, widget
        return None

    def _show_target(self, target):
        self._drop_target = target
        if target is None:
            self._hide_indicator()
            self._set_drop_target(None)
            return
        if target.target_type == "folder" and target.kind == "into":
            _top, _bottom, widget = self._target_rect(target)
            self._hide_indicator()
            self._set_drop_target(widget)
            return
        self._set_drop_target(None)
        entries = self._visible_entries()
        if not entries:
            y = max(1, self.height() - 4)
        elif target.target_type == "end":
            y = entries[-1][4] + 1
        else:
            rect = self._target_rect(target)
            if rect is None:
                self._hide_indicator()
                return
            y = rect[1] + 1 if target.kind == "after" else rect[0] - 2
        if self._indicator is None:
            self._indicator = QFrame(self)
            self._indicator.setObjectName("dropIndicator")
            ui_scale.set_fixed(self._indicator, h=3)
            self._indicator.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._indicator.setGeometry(4, max(0, int(y)),
                                    max(10, self.width() - 8), 3)
        self._indicator.show()
        self._indicator.raise_()

    def _hide_indicator(self):
        if self._indicator is not None:
            self._indicator.hide()

    def _set_drop_target(self, item):
        current = getattr(self, "_drop_folder", None)
        if current is item:
            return
        if current is not None:
            try:
                current.header.set_drop_target(False)
            except RuntimeError:
                pass
        self._drop_folder = item
        if item is not None:
            item.header.set_drop_target(True)

    def _clear_drop_marks(self):
        self._drop_target = None
        self._hide_indicator()
        self._set_drop_target(None)
        self._drop_index = None

    def _source_from_mime(self, mime):
        if has_folder(mime):
            return "folder", folder_id_from_mime(mime)
        if has_mod_row(mime):
            return "mod", mod_id_from_mime(mime)
        return None, None

    def dragEnterEvent(self, event):
        mime = event.mimeData()
        if has_mod_row(mime) or has_folder(mime) or has_local_urls(mime):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event):
        mime = event.mimeData()
        if has_local_urls(mime):
            event.acceptProposedAction()
            return
        source_kind, _source_id = self._source_from_mime(mime)
        if source_kind is None:
            event.ignore()
            return
        self._show_target(self._target_for_point(event.position().toPoint()))
        event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self._clear_drop_marks()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        mime = event.mimeData()
        pos = event.position().toPoint()
        if has_local_urls(mime):
            self._clear_drop_marks()
            self.dropPaths.emit(paths_from_mime(mime))
            event.acceptProposedAction()
            return
        source_kind, source_id = self._source_from_mime(mime)
        if source_kind is None:
            event.ignore()
            return
        # resolve fresh at drop time; never commit a stale drag-move target
        target = self._target_for_point(pos)
        self._clear_drop_marks()
        if target is not None:
            self.entryDropped.emit(source_kind, source_id, target)
        event.acceptProposedAction()


class ModScrollArea(QScrollArea):
    # scroll wrapper

    stepRequested = Signal(int)  # arrow keys: -1 up, +1 down

    def __init__(self, content: ModListWidget, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setWidgetResizable(True)
        self.setWidget(content)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.viewport().setAutoFillBackground(False)

    def keyPressEvent(self, event):
        step = {Qt.Key_Up: -1, Qt.Key_Down: 1}.get(event.key())
        if step and event.modifiers() in (Qt.NoModifier, Qt.KeypadModifier):
            self.stepRequested.emit(step)
            event.accept()
            return
        super().keyPressEvent(event)
