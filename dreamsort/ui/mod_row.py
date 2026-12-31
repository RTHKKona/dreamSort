# mod row

from . import scale as ui_scale

import math

from PySide6.QtCore import QMimeData, QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor, QDrag, QFont, QFontMetricsF, QPainter, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QFrame, QHBoxLayout, QLabel, QSizePolicy,
)

from ..constants import Colors
from . import icons
from .dnd import MOD_ROW_MIME
from .theme import high_contrast, token


def drag_ghost_pixmap(text, font=None, *, max_width=280,
                      device_pixel_ratio=1.0, height=None):
    # compact pill under the cursor instead of a full-width duplicate row
    dpr = max(1.0, float(device_pixel_ratio or 1.0))
    font = font or QFont()
    metrics = QFontMetricsF(font)
    pad = float(ui_scale.px(10))
    gap = float(ui_scale.px(8))
    height = max(float(ui_scale.px(20)),
                 float(height or ui_scale.px(32)))
    glyph_w = float(ui_scale.px(14))
    limit = max(float(ui_scale.px(80)), float(ui_scale.px(max_width)))
    text_w = max(0.0, limit - pad * 2 - glyph_w - gap)
    shown = metrics.elidedText(str(text or ""), Qt.ElideRight, text_w)
    shown_w = metrics.horizontalAdvance(shown)
    width = math.ceil(pad * 2 + glyph_w + gap + shown_w)
    pixmap = QPixmap(max(1, int(math.ceil(width * dpr))),
                     max(1, int(math.ceil(height * dpr))))
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.scale(dpr, dpr)
    painter.setFont(font)
    fill = QColor(token("card"))
    fill.setAlpha(238)
    pen = QPen(QColor(token("selectedBorder")))
    pen.setWidthF(1.5)
    painter.setBrush(fill)
    painter.setPen(pen)
    painter.drawRoundedRect(
        QRectF(1.0, 1.0, width - 2.0, height - 2.0),
        height / 2.0, height / 2.0)
    baseline = (height + metrics.ascent() - metrics.descent()) / 2.0
    handle = icons.pixmap("drag-handle", token("textMuted"), dpr, size=glyph_w)
    painter.drawPixmap(QPointF(pad, (height - glyph_w) / 2.0), handle)
    painter.setPen(QColor(token("text")))
    painter.drawText(QPointF(pad + glyph_w + gap, baseline), shown)
    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


class CheckMark(QAbstractButton):
    # boxed tick
    def __init__(self, parent=None, size=16):
        super().__init__(parent)
        self._base = max(1, int(size))
        self.setCheckable(True)
        ui_scale.set_fixed(self, w=self._base, h=self._base)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        self.setMouseTracking(True)
        self._partial = False

    def set_partial(self, partial):
        # mixed state: filled box with a dash instead of a tick
        partial = bool(partial)
        if self._partial == partial:
            return
        self._partial = partial
        self.update()

    def is_partial(self):
        return self._partial

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        if self.width() <= 0 or self.height() <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        # strokes keep their 100% proportions at every zoom level
        ratio = self.width() / float(self._base)
        box = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        on = self.isChecked()
        live = self.isEnabled()
        partial = self._partial
        if on or partial:
            fill = QColor(Colors.PRIMARY if live else Colors.DISABLED)
            painter.setPen(Qt.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(box, 3.0 * ratio, 3.0 * ratio)
            width, height = float(self.width()), float(self.height())
            if partial:
                pen = QPen(QColor(Colors.PRIMARY_TEXT if live else Colors.BG))
                pen.setWidthF(1.6 * ratio)
                painter.setPen(pen)
                painter.drawLine(QPointF(width * 0.28, height * 0.52),
                                 QPointF(width * 0.72, height * 0.52))
                return
            ink = Colors.PRIMARY_TEXT if live else Colors.BG
            tick = width * 0.76
            image = icons.pixmap("checkbox-check", ink,
                                 self.devicePixelRatioF(), size=tick)
            painter.drawPixmap(QPointF((width - tick) / 2.0,
                                       (height - tick) / 2.0), image)
            return
        border = QColor(Colors.TEXT_MUTED if self.underMouse() else
                        (Colors.DISABLED if live else Colors.BORDER))
        painter.setBrush(Qt.NoBrush)
        pen = QPen(border)
        pen.setWidthF(1.0 * ratio)
        painter.setPen(pen)
        painter.drawRoundedRect(box, 3.0 * ratio, 3.0 * ratio)


class ElidedLabel(QLabel):
    # keeps the full name for layout, shows an ellipsis when the row narrows
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._full_text = text

    def setText(self, text):
        self._full_text = str(text or "")
        self._apply_elide()

    def fullText(self):
        return self._full_text

    def _apply_elide(self):
        shown = self._full_text
        if self.width() > 0:
            shown = self.fontMetrics().elidedText(
                self._full_text, Qt.ElideRight, self.width())
        if shown != super().text():
            super().setText(shown)
        self.setToolTip(self._full_text if shown != self._full_text else "")

    def sizeHint(self):
        base = super().sizeHint()
        full = self.fontMetrics().horizontalAdvance(self._full_text)
        return QSize(full + 2, base.height())

    def minimumSizeHint(self):
        return QSize(0, super().minimumSizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_elide()


class ModRow(QFrame):
    # one mod row

    toggled = Signal(str, bool)          # mod_id, enabled
    activated = Signal(str)              # left click
    ctrlClicked = Signal(str)            # ctrl click
    contextRequested = Signal(str, object)  # mod_id, global pos

    def __init__(self, mod_id, name, *, checkbox=True, chips=(),
                 variant="romfs", bold=False, draggable=True, index=None,
                 parent=None):
        super().__init__(parent)
        self.mod_id = mod_id
        self.display_name = name
        self.variant = variant
        self.draggable = draggable
        self._index = None
        self._drag_origin = None

        self.setObjectName("modRow")
        # needed for the qss background
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFrameShape(QFrame.NoFrame)
        self.setProperty("conflictState", "none")
        self.setProperty("variant", variant)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)

        self._layout = QHBoxLayout(self)
        ui_scale.set_margins(self._layout, 8, 4, 8, 4)
        ui_scale.set_spacing(self._layout, 8)

        # order gutter
        self.index_label = QLabel("", self)
        self.index_label.setObjectName("modIndex")
        ui_scale.set_fixed(self.index_label, w=18)
        self.index_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.index_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.index_label.hide()
        self._layout.addWidget(self.index_label, 0)
        if index is not None:
            self.set_index(index)

        self.checkbox = None
        if checkbox:
            self.checkbox = CheckMark(self, size=18)
            self.checkbox.toggled.connect(self._on_toggled)
            self._layout.addWidget(self.checkbox, 0)

        self.name_label = ElidedLabel(name, self)
        self.name_label.setObjectName("modName")
        self.name_label.setSizePolicy(QSizePolicy.Expanding,
                                      QSizePolicy.Preferred)
        self.name_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        if bold:
            font = self.name_label.font()
            font.setBold(True)
            self.name_label.setFont(font)
        self._layout.addWidget(self.name_label, 1)

        self.handle = None
        self.chip_labels = []
        self.badge_chip = None
        for spec in chips:
            self._add_chip(spec)

        if draggable:
            self.handle = icons.IconLabel("drag-handle", "textMuted", size=16,
                                          parent=self)
            self.handle.setObjectName("dragHandle")
            ui_scale.set_fixed(self.handle, w=18)
            self.handle.setCursor(Qt.SizeAllCursor)
            self._layout.addWidget(self.handle, 0)

    # chips
    def _add_chip(self, spec):
        if isinstance(spec, str):
            text, kind, is_bold = spec, "none", False
        else:
            text, kind, is_bold = (list(spec) + [None, None, None])[:3]
            kind = kind or "none"
            is_bold = bool(is_bold)
        chip = QLabel(text, self)
        chip.setObjectName("chip")
        chip.setProperty("kind", kind)
        chip.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        chip.setAlignment(Qt.AlignCenter)
        if is_bold:
            font = chip.font()
            font.setBold(True)
            chip.setFont(font)
        self._layout.insertWidget(self._layout.count() - (1 if self.handle
                                                          else 0), chip)
        self.chip_labels.append(chip)

    # setters
    def set_badge(self, text, kind="update"):
        # live state chip, kept apart from the fixed chips
        if getattr(self, "_badge_state", None) == (text, kind):
            return
        self._badge_state = (text, kind)
        if not text:
            if self.badge_chip is not None:
                self.badge_chip.hide()
            return
        if self.badge_chip is None:
            self.badge_chip = QLabel("", self)
            self.badge_chip.setObjectName("chip")
            self.badge_chip.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self.badge_chip.setAlignment(Qt.AlignCenter)
            spot = self._layout.indexOf(self.handle) if self.handle else -1
            if spot < 0:
                self._layout.addWidget(self.badge_chip, 0)
            else:
                self._layout.insertWidget(spot, self.badge_chip)
        self.badge_chip.setText(text)
        self.badge_chip.setProperty("kind", kind)
        style = self.badge_chip.style()
        style.unpolish(self.badge_chip)
        style.polish(self.badge_chip)
        self.badge_chip.show()
        # the chip arrives after the row was laid out
        self._layout.activate()
        self.updateGeometry()

    def _repolish(self):
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    def set_name(self, name):
        self.display_name = name
        self.name_label.setText(name)

    def set_index(self, index, reserve=False):
        # position, reserve = no number
        self._index = index
        self.index_label.setText("" if index is None else str(index))
        self.index_label.setVisible(index is not None or reserve)

    def set_mod_enabled(self, enabled):
        # enabled flag
        if self.checkbox is not None and self.checkbox.isChecked() != bool(enabled):
            self.checkbox.blockSignals(True)
            self.checkbox.setChecked(bool(enabled))
            self.checkbox.blockSignals(False)
        self.set_conflict_state("none" if enabled else "disabled")

    def set_conflict_state(self, state):
        # state
        if self.property("conflictState") == state:
            return
        self.setProperty("conflictState", state)
        self._repolish()

    def set_selected(self, selected):
        state = "selected" if selected else (
            "none" if self.is_enabled_state() else "disabled")
        self.setProperty("selected", bool(selected))
        self.set_conflict_state(state)

    def is_enabled_state(self):
        if self.checkbox is None:
            return True
        return self.checkbox.isChecked()

    def _on_toggled(self, checked):
        self.set_conflict_state("none" if checked else "disabled")
        self.toggled.emit(self.mod_id, checked)

    # events
    def paintEvent(self, event):
        super().paintEvent(event)
        # high contrast: an accent bar marks the selected row at a glance
        if not (high_contrast() and self.property("selected")):
            return
        ratio = ui_scale.factor()
        left = 0.0 if self.variant == "child" else 3.5 * ratio
        margin = 4.0 * ratio
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(token("primary")))
        painter.drawRoundedRect(
            QRectF(left, margin, 4.0 * ratio,
                   max(0.0, self.height() - 2.0 * margin)),
            2.0 * ratio, 2.0 * ratio)

    def _set_dragging(self, active):
        value = "true" if active else "false"
        if self.property("dragging") == value:
            return
        self.setProperty("dragging", value)
        self._repolish()

    def _on_handle(self, pos) -> bool:
        if self.handle is None:
            return False
        return self.handle.geometry().contains(pos)

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.contextRequested.emit(self.mod_id,
                                       event.globalPosition().toPoint())
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            if self.draggable and self._on_handle(pos):
                self._drag_origin = event.globalPosition().toPoint()
                event.accept()
                return
            if event.modifiers() & Qt.ControlModifier:
                self.ctrlClicked.emit(self.mod_id)
            else:
                self.activated.emit(self.mod_id)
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

    def _start_drag(self):
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(MOD_ROW_MIME, str(self.mod_id).encode("utf-8"))
        mime.setText(self.display_name)
        drag.setMimeData(mime)
        pixmap = drag_ghost_pixmap(
            self.display_name, self.name_label.font(),
            device_pixel_ratio=self.devicePixelRatioF(),
            height=self.height())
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


class ChildRow(ModRow):
    # plugin-style child row: indented, no tick
    def __init__(self, mod_id, name, *, glyph="\u2514", parent=None):
        super().__init__(mod_id, "  %s %s" % (glyph, name), checkbox=False,
                         variant="child", draggable=False, parent=parent)
        ui_scale.set_margins(self._layout, 8, 2, 8, 2)


class FileRow(QFrame):
    # small row

    toggled = Signal(object, bool)   # key
    activated = Signal(object)       # key

    def __init__(self, key, text, *, checked=True, enabled=True, muted=False,
                 parent=None):
        super().__init__(parent)
        self.key = key

        self.setObjectName("fileRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFrameShape(QFrame.NoFrame)
        self.setProperty("active", bool(checked))
        self.setProperty("missing", False)
        self.setProperty("selected", False)
        self.setProperty("muted", bool(muted))
        self.setCursor(Qt.PointingHandCursor)

        layout = QHBoxLayout(self)
        ui_scale.set_margins(layout, 8, 2, 8, 2)
        ui_scale.set_spacing(layout, 6)

        self.checkbox = CheckMark(self, size=16)
        self.checkbox.setChecked(bool(checked) and enabled)
        self.checkbox.setEnabled(enabled)
        self.checkbox.toggled.connect(self._on_toggled)
        layout.addWidget(self.checkbox, 0)

        self.label = QLabel(text, self)
        self.label.setObjectName("fileName")
        self.label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.label, 1)

        self.note = QLabel("", self)
        self.note.setProperty("role", "disabled")
        self.note.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.note.hide()
        layout.addWidget(self.note, 0)

    def _repolish(self):
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    def set_active(self, active):
        self.setProperty("active", bool(active))
        self._repolish()

    def set_selected(self, selected):
        if bool(self.property("selected")) == bool(selected):
            return
        self.setProperty("selected", bool(selected))
        # repolish the label too
        for widget in (self, self.label):
            style = widget.style()
            style.unpolish(widget)
            style.polish(widget)
        self.update()

    def set_note(self, text):
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def _on_toggled(self, checked):
        self.set_active(checked)
        self.toggled.emit(self.key, checked)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            # press selects, the tick is separate
            self.activated.emit(self.key)
            event.accept()
            return
        super().mousePressEvent(event)
