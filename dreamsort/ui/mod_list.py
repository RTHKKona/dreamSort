# mod list

from . import scale as ui_scale

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from .dnd import (
    folder_id_from_mime, has_folder, has_local_urls, has_mod_row,
    mod_id_from_mime, paths_from_mime,
)
from .mod_row import ModRow


class ModListWidget(QWidget):
    # row stack; folder bodies are stacks of their own

    dropPaths = Signal(list)          # install
    reorderRequested = Signal(str, int)  # mod id, insert index in this stack
    folderMoved = Signal(str, object, int)  # folder id, into folder or "", index
    modIntoFolder = Signal(str, str)  # mod id, folder id dropped on its header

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
        # (flat start index, widget, top, bottom) in this stack's coordinates
        entries = []
        counter = [0]

        def walk(container):
            for widget in container._items:
                if isinstance(widget, ModRow):
                    start = counter[0]
                    counter[0] += 1
                    if widget.isVisible():
                        top = widget.mapTo(self, QPoint(0, 0)).y()
                        entries.append((start, widget, top,
                                        top + widget.height()))
                    continue
                if not self._is_folder(widget):
                    continue
                body = widget.body
                if widget.collapsed:
                    start = counter[0]
                    counter[0] += len(body.order_ids())
                    if widget.isVisible():
                        header = widget.header
                        top = header.mapTo(self, QPoint(0, 0)).y()
                        entries.append((start, widget, top,
                                        top + header.height()))
                else:
                    walk(body)

        walk(self)
        return entries

    def _index_at(self, y):
        entries = self._visible_entries()
        for start, _widget, top, bottom in entries:
            if y < top + (bottom - top) / 2:
                return start
        return len(self.order_ids())

    def _mod_drop_index(self, source_id, index):
        # _index_at counts the dragged row; reorderRequested expects it removed
        ids = self.order_ids()
        if source_id in ids and index > ids.index(source_id):
            return index - 1
        return index

    def _show_indicator(self, index):
        if self._indicator is None:
            self._indicator = QFrame(self)
            self._indicator.setObjectName("dropIndicator")
            ui_scale.set_fixed(self._indicator, h=3)
            self._indicator.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        entries = self._visible_entries()
        y = None
        for start, _widget, top, _bottom in entries:
            if start >= index:
                y = top - 4
                break
        if y is None:
            y = (entries[-1][3] + 3) if entries else 2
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

    def _folder_at(self, pos):
        # visible folder header under a point in this stack's coordinates
        for widget in self._items:
            if not self._is_folder(widget):
                continue
            header = widget.header
            if header.isVisible():
                top = header.mapTo(self, QPoint(0, 0))
                if QRect(top, header.size()).contains(pos):
                    return widget
            if not widget.collapsed and widget.isVisible():
                inner = widget.body.mapFrom(self, pos)
                found = widget.body._folder_at(inner)
                if found is not None:
                    return found
        return None

    def _clear_drop_marks(self):
        self._hide_indicator()
        self._set_drop_target(None)
        self._drop_index = None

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
        pos = event.position().toPoint()
        if has_folder(mime):
            target = self._folder_at(pos)
            if target is not None:
                self._hide_indicator()
                self._drop_index = None
                self._set_drop_target(target)
                event.acceptProposedAction()
                return
            self._set_drop_target(None)
            index = self._index_at(pos.y())
            self._drop_index = index
            self._show_indicator(index)
            event.acceptProposedAction()
            return
        if has_mod_row(mime):
            target = self._folder_at(pos)
            if target is not None:
                self._hide_indicator()
                self._drop_index = None
                self._set_drop_target(target)
                event.acceptProposedAction()
                return
            self._set_drop_target(None)
            index = self._index_at(pos.y())
            self._drop_index = index
            self._show_indicator(index)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event):
        self._clear_drop_marks()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        mime = event.mimeData()
        pos = event.position().toPoint()
        self._hide_indicator()
        if has_folder(mime):
            folder_id = folder_id_from_mime(mime)
            target = self._folder_at(pos)
            self._set_drop_target(None)
            index = self._drop_index
            self._drop_index = None
            if target is not None:
                self.folderMoved.emit(folder_id, target.folder_id, 0)
                event.acceptProposedAction()
                return
            if index is None:
                index = self._index_at(pos.y())
            self.folderMoved.emit(folder_id, "", index)
            event.acceptProposedAction()
            return
        if has_mod_row(mime):
            source_id = mod_id_from_mime(mime)
            target = self._folder_at(pos)
            self._set_drop_target(None)
            index = self._drop_index
            self._drop_index = None
            if target is not None:
                self.modIntoFolder.emit(source_id, target.folder_id)
                event.acceptProposedAction()
                return
            if index is None:
                index = self._index_at(pos.y())
            index = self._mod_drop_index(source_id, index)
            self.reorderRequested.emit(source_id, index)
            event.acceptProposedAction()
            return
        if has_local_urls(mime):
            self._drop_index = None
            self.dropPaths.emit(paths_from_mime(mime))
            event.acceptProposedAction()
            return
        event.ignore()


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
