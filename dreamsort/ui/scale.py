# app-wide ui scaling

import re
import weakref

from PySide6.QtCore import QEvent, QObject, QPoint, QTimer, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget

PRESETS = (75, 80, 90, 100, 110, 125, 150)
DEFAULT_PERCENT = 100
BASE_FONT_PT = 9.0

_percent = DEFAULT_PERCENT
_records = {}
_next_key = 0
_length = re.compile(r"(\d+(?:\.\d+)?)(px|pt)\b")


def current_percent():
    return _percent


def factor():
    return _percent / 100.0


def px(value, minimum=0):
    # logical pixel -> current pixel
    try:
        scaled = int(round(float(value) * factor()))
    except (TypeError, ValueError):
        return minimum
    return max(minimum, scaled)


def pt(value):
    return max(1.0, float(value) * factor())


def sanitize_percent(value):
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return DEFAULT_PERCENT
    if number <= 0:
        return DEFAULT_PERCENT
    return min(PRESETS, key=lambda item: abs(item - number))


def step_percent(percent=None, direction=1):
    current = sanitize_percent(_percent if percent is None else percent)
    try:
        index = PRESETS.index(current)
    except ValueError:
        index = PRESETS.index(DEFAULT_PERCENT)
    index = max(0, min(len(PRESETS) - 1, index + (1 if direction > 0 else -1)))
    return PRESETS[index]


def scale_qss(text, factor_value=None):
    # scale css lengths and leave colours/urls alone
    ratio = factor() if factor_value is None else float(factor_value)
    def replace(match):
        raw, unit = match.group(1), match.group(2)
        number = float(raw)
        if unit == "px":
            if number == 0:
                return "0px"
            if number <= 1.0:
                return "1px"
            return "%dpx" % max(1, int(round(number * ratio)))
        return "%.2fpt" % max(1.0, number * ratio)
    chunks = re.split(r"(url\([^)]*\))", str(text or ""))
    for index in range(0, len(chunks), 2):
        chunks[index] = _length.sub(replace, chunks[index])
    return "".join(chunks)


def _register(owner, setter):
    global _next_key
    key = _next_key
    _next_key += 1
    try:
        ref = weakref.ref(owner)
    except TypeError:
        return
    _records[key] = (ref, setter)

    def drop(*_args, _key=key):
        _records.pop(_key, None)

    try:
        owner.destroyed.connect(drop)
    except Exception:
        pass


def _alive(ref):
    value = ref()
    if value is None:
        return None
    try:
        from shiboken6 import isValid
        if not isValid(value):
            return None
    except Exception:
        pass
    return value


def set_fixed(widget, w=None, h=None):
    if widget is None:
        return
    def apply():
        if w is not None:
            widget.setFixedWidth(px(w))
        if h is not None:
            widget.setFixedHeight(px(h))
    apply()
    _register(widget, apply)


def set_limits(widget, min_w=None, min_h=None, max_w=None, max_h=None):
    if widget is None:
        return
    def apply():
        if min_w is not None:
            widget.setMinimumWidth(px(min_w))
        if min_h is not None:
            widget.setMinimumHeight(px(min_h))
        if max_w is not None:
            widget.setMaximumWidth(px(max_w))
        if max_h is not None:
            widget.setMaximumHeight(px(max_h))
    apply()
    _register(widget, apply)


def set_margins(layout, left, top, right, bottom):
    if layout is None:
        return
    def apply():
        layout.setContentsMargins(px(left), px(top), px(right), px(bottom))
    apply()
    _register(layout, apply)


def set_spacing(layout, spacing):
    if layout is None:
        return
    def apply():
        layout.setSpacing(px(spacing))
    apply()
    _register(layout, apply)


def set_handle_width(splitter, width):
    if splitter is None:
        return
    def apply():
        splitter.setHandleWidth(px(width))
    apply()
    _register(splitter, apply)


def set_stretch(layout, index, stretch):
    layout.setStretch(index, stretch)


def make_font(family=None, size=BASE_FONT_PT, bold=None, mono=False):
    font = QFont(family or ("Consolas" if mono else QApplication.font().family()))
    if mono:
        font.setStyleHint(QFont.Monospace)
    font.setPointSizeF(pt(size))
    if bold is not None:
        font.setBold(bool(bold))
    return font


def track_font(widget, size, *, family=None, mono=False, bold=None):
    base_size = float(size)
    def apply():
        font = QFont(family or ("Consolas" if mono else widget.font().family()))
        if mono:
            font.setStyleHint(QFont.Monospace)
        font.setPointSizeF(pt(base_size))
        if bold is not None:
            font.setBold(bool(bold))
        widget.setFont(font)
    apply()
    _register(widget, apply)


def track_style(widget, template):
    def apply():
        widget.setStyleSheet(scale_qss(template))
    apply()
    _register(widget, apply)


def _scroll_anchors(app):
    anchors = []
    cursor = app.instance() and None
    try:
        from PySide6.QtGui import QCursor
        cursor = QCursor.pos()
    except Exception:
        cursor = None
    for area in app.allWidgets():
        if not isinstance(area, QScrollArea) or not area.isVisible():
            continue
        vbar = area.verticalScrollBar()
        hbar = area.horizontalScrollBar()
        item = {
            "area": area,
            "vr": vbar.value() / vbar.maximum() if vbar.maximum() else 0.0,
            "hr": hbar.value() / hbar.maximum() if hbar.maximum() else 0.0,
            "widget": None,
            "local": None,
            "voffset": None,
            "hoffset": None,
        }
        if cursor is not None and area.viewport().rect().contains(
                area.viewport().mapFromGlobal(cursor)):
            local = area.viewport().mapFromGlobal(cursor)
            item["voffset"] = local.y()
            item["hoffset"] = local.x()
            target = area.viewport().childAt(local)
            while target is not None and target is area.viewport():
                target = target.parentWidget()
            if target is area.widget():
                target = area.viewport().childAt(local)
            if target is not None and target is not area.viewport():
                item["widget"] = weakref.ref(target)
                item["local"] = QPoint(local.x(), local.y())
        anchors.append(item)
    return anchors


def _restore_scrolls(anchors):
    for item in anchors:
        area = item["area"]
        try:
            from shiboken6 import isValid
            if not isValid(area):
                continue
        except Exception:
            pass
        vbar = area.verticalScrollBar()
        hbar = area.horizontalScrollBar()
        target = item["widget"]() if item["widget"] is not None else None
        if target is not None:
            try:
                from shiboken6 import isValid
                if not isValid(target):
                    target = None
            except Exception:
                target = None
        if target is not None and item["local"] is not None:
            pos = target.mapTo(area.viewport(), QPoint(0, 0))
            anchor_y = pos.y() + item["local"].y()
            anchor_x = pos.x() + item["local"].x()
            vbar.setValue(vbar.value() + anchor_y - item["voffset"])
            hbar.setValue(hbar.value() + anchor_x - item["hoffset"])
        else:
            if vbar.maximum():
                vbar.setValue(int(round(item["vr"] * vbar.maximum())))
            if hbar.maximum():
                hbar.setValue(int(round(item["hr"] * hbar.maximum())))


def apply_scale(percent, app=None, on_done=None):
    # update live widgets in place
    global _percent
    app = app or QApplication.instance()
    new_percent = sanitize_percent(percent)
    if new_percent == _percent and on_done is None:
        return _percent
    anchors = _scroll_anchors(app) if app is not None else []
    _percent = new_percent
    for key in list(_records):
        ref, setter = _records[key]
        owner = _alive(ref)
        if owner is None:
            _records.pop(key, None)
            continue
        try:
            setter()
        except Exception:
            _records.pop(key, None)
    if app is not None:
        font = QFont()
        font.setPointSizeF(pt(BASE_FONT_PT))
        app.setFont(font)
        from . import theme
        theme.apply_theme(app, theme.high_contrast())
        for widget in app.allWidgets():
            try:
                widget.updateGeometry()
            except Exception:
                pass
        app.processEvents()
        _restore_scrolls(anchors)
        app.processEvents()
    if on_done is not None:
        on_done(_percent)
    return _percent


class WheelScaleFilter(QObject):
    # ctrl+wheel zooms the app, never editors or lists

    def __init__(self, callback, parent=None):
        super().__init__(parent)
        self._callback = callback
        self._pending = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(110)
        self._timer.timeout.connect(self._flush)

    def request(self, direction):
        base = self._pending if self._pending is not None else _percent
        nxt = step_percent(base, direction)
        if nxt == base:
            self._pending = None
            return
        self._pending = nxt
        self._timer.start()

    def reset(self):
        self._pending = DEFAULT_PERCENT
        self._timer.start(0)

    def _flush(self):
        value = self._pending
        self._pending = None
        if value is not None:
            self._callback(value)

    def eventFilter(self, watched, event):
        if event.type() != QEvent.Wheel:
            return False
        app = QApplication.instance()
        if app is not None and app.activePopupWidget() is not None:
            return False
        mods = event.modifiers()
        if not (mods & Qt.ControlModifier):
            return False
        if mods & (Qt.AltModifier | Qt.MetaModifier):
            return False
        delta = event.angleDelta().y()
        if not delta:
            return False
        self.request(1 if delta > 0 else -1)
        event.accept()
        return True