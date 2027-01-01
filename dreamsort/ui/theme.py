# theme

import os
import sys
from string import Template

from PySide6.QtCore import QEvent, QObject, QRect, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QFont, QGuiApplication, QMovie, QPainter, QPixmap,
)
from PySide6.QtWidgets import QApplication, QDialog, QMainWindow

from . import theme_store

DEFAULT_TOKENS = theme_store.DEFAULT_TOKENS
HIGH_CONTRAST_TOKENS = theme_store.HIGH_CONTRAST_TOKENS

# padding that keeps a control the same size under its 1px and 2px borders
PAD = "4px 10px"
PAD_FOCUS = "3px 9px"

QSS = Template("""
QWidget {
    background: transparent;
    color: $text;
}
QMainWindow, QDialog { background: $window; }

QToolTip {
    background: $tooltipBg;
    color: $tooltipText;
    border: 1px solid $tooltipBorder;
    padding: 4px 6px;
}

QFrame#listPanel, QFrame#detailsPanel, QFrame#modContainer {
    background: $window;
}
QFrame#detailsPanelInner { background: $window; }

/* download strip sits on the page background */
QWidget#downloadStripHolder, QWidget#legendItem { background: transparent; }

/* legend sits in one control bar so it stays readable over backdrops */
QFrame#legendBar {
    background: $surface;
    border: 1px solid $border;
    border-radius: 6px;
}
QLabel#legendSwatch { border-radius: 2px; }
QLabel#legendSwatch[kind="wins"] { background: $success; border: 1px solid $success; }
QLabel#legendSwatch[kind="loses"] { background: $error; border: 1px solid $error; }
QLabel#legendSwatch[kind="loaded"] { background: $noConflict; border: 1px solid $noConflict; }
QLabel#legendSwatch[kind="selected"] { background: $selectedBar; border: 1px solid $selectedBar; }
QLabel#legendSwatch[kind="disabled"] { background: $disabled; border: 1px solid $disabled; }
QLabel#legendLabel { color: $textMuted; background: transparent; }

/* ---- column headings ---- */
QLabel#panelHeader {
    color: $textMuted;
    background: transparent;
    font-weight: bold;
    padding: 0 2px;
}

/* ---- mod rows: rounded via QSS, recoloured via dynamic properties ---- */
QFrame#modRow {
    background: $rowBg;
    border: 2px solid $noConflict;
    border-radius: 8px;
}
QFrame#modRow:hover { background: $rowHover; }
QFrame#modRow[conflictState="winner"]  { border-color: $success; }
QFrame#modRow[conflictState="loser"]   { border-color: $error; }
QFrame#modRow[conflictState="none"]    { border-color: $noConflict; }
QFrame#modRow[conflictState="disabled"]{ border-color: $disabled; }
QFrame#modRow[variant="cheat"]   { border-color: $cheatBorder; }
QFrame#modRow[variant="module"] { border-color: $engineModule; }
QFrame#modRow[variant="module"][conflictState="disabled"] { border-color: $disabled; }
/* group header row: sits in the list like a row, not a label */
QFrame#modRow[variant="section"] {
    background: $sectionRowBg;
    border: 2px solid $sectionRowBorder;
    border-radius: 8px;
}
QFrame#modRow[variant="section"]:hover { background: $sectionRowHover; }
QFrame#modRow[variant="section"] QLabel#modName {
    color: $cheat;
    font-weight: bold;
}
QFrame#modRow[selected="true"] {
    background: $selectedRow;
    border-color: $selectedBorder;
}
/* child rows: the recomp's plugin look, flat and indented */
QFrame#modRow[variant="child"] {
    background: transparent;
    border: none;
    border-radius: 0;
}
QFrame#modRow[variant="child"]:hover { background: $rowChildHover; }
QFrame#modRow[variant="child"][selected="true"] { background: $rowChildHover; }
QFrame#modRow[variant="child"][selected="true"] QLabel#modName {
    color: $selectedBorder;
    font-weight: bold;
}
/* source row stays in place as a muted dashed placeholder while dragging */
QFrame#modRow[dragging="true"],
QFrame#modRow[selected="true"][dragging="true"] {
    background: $rowBg;
    border: 2px dashed $border;
}
QFrame#modRow[dragging="true"] QLabel#modName,
QFrame#modRow[dragging="true"] QLabel#modIndex,
QFrame#modRow[dragging="true"] QLabel#dragHandle {
    color: $textMuted;
}

/* user folders: a header row over a nested stack */
QFrame#folderRow {
    background: $sectionRowBg;
    border: 2px solid $sectionRowBorder;
    border-radius: 8px;
}
QFrame#folderRow:hover { background: $surfaceHover; }
QFrame#folderRow[dropTarget="true"] {
    background: $selectedRow;
    border-color: $selectedBorder;
}
QFrame#folderRow[dragging="true"] {
    background: $sectionRowBg;
    border: 2px dashed $border;
}
QFrame#folderRow[dragging="true"] QLabel#folderName,
QFrame#folderRow[dragging="true"] QLabel#folderCount,
QFrame#folderRow[dragging="true"] QLabel#folderArrow {
    color: $textMuted;
}
QLabel#folderName { background: transparent; font-weight: bold; }
QLabel#folderCount, QLabel#folderArrow { background: transparent; color: $textMuted; }
QLineEdit#folderRename { padding: 1px 4px; }

QFrame#fileRow {
    background: transparent;
    border: none;
}
QFrame#fileRow:hover { background: $rowChildHover; }
QLabel#fileName { background: transparent; }
QLabel#modName {background: transparent;}
QFrame#fileRow[selected="true"] QLabel#fileName {
    color: $selectedBorder;
    font-weight: bold;
}
QFrame#fileRow[active="false"] QLabel#fileName { color: $disabled; }
QFrame#fileRow[missing="true"] QLabel#fileName { color: $disabled; }
QFrame#fileRow[muted="true"] QLabel#fileName { color: $disabled; }

QLabel#chip {
    padding: 1px 6px;
    border-radius: 6px;
    font-size: 10px;
    font-weight: bold;
    color: $chipText;
    background: $chip;
}
QLabel#chip[kind="romfs"] { background: $chipRomfs; color: $chipRomfsText; }
QLabel#chip[kind="exefs"] { background: $chipExefs; color: $chipExefsText; }
QLabel#chip[kind="forge"] { background: $chipForge; color: $chipForgeText; }
QLabel#chip[kind="module"] { background: $chipModule; color: $chipModuleText; }
QLabel#chip[kind="arc"]   { background: $chipArc; color: $chipArcText; }
QLabel#chip[kind="muted"] { background: $chipMuted; color: $chipMutedText; }
QLabel#chip[kind="update"] { background: $chipUpdate; color: $chipUpdateText; }
QLabel#chip[kind="choice"] { background: $chipChoice; color: $chipChoiceText; }
QLabel#chip[kind="none"]  { background: $noConflict; color: $chipNoneText; }

QLabel#dragHandle {
    color: $text;
    border: none;
    background: transparent;
    padding: 0px 4px;
}

/* ---- list group header ---- */
QLabel#listHeader {
    background: $sectionRowBg;
    color: $cheat;
    border: 2px solid $sectionRowBorder;
    border-radius: 8px;
    padding: 4px 8px;
    font-weight: bold;
}
QFrame#dropIndicator { background: $selectedBar; border-radius: 2px; }

/* ---- buttons: a visible edge, and a ring only when tabbing in ---- */
QPushButton {
    background: $surface;
    color: $text;
    border: $controlBorder solid $border;
    border-radius: 6px;
    padding: $pad;
    min-height: 18px;
}
QPushButton:hover    { background: $surfaceHover; border-color: $borderHover; }
QPushButton:pressed  { background: $surfacePressed; }
QPushButton:disabled { color: $textDisabled; background: $surface; }

QPushButton#primaryBtn {
    background: $primary;
    color: $primaryText;
    border-color: $primary;
    font-weight: bold;
}
QPushButton#primaryBtn:hover { background: $primaryHover; border-color: $primaryHover; }
QPushButton#primaryBtn:pressed { background: $primaryPressed; border-color: $primaryPressed; }
QPushButton#primaryBtn:disabled { color: $primaryText; }

/* plain until something is waiting to be written, then an accent outline */
QPushButton#applyBtn { font-weight: bold; }
QPushButton#applyBtn[unapplied="true"] {
    border: 2px solid $accent;
    padding: $padFocus;
    color: $accent;
}

QPushButton#viewBtn {
    background: $surface;
    color: $text;
    border-radius: 6px;
}
QPushButton#viewBtn:checked {
    background: $surfaceHover;
    border-color: $borderHover;
}

QPushButton#linkBtn {
    background: transparent;
    color: $link;
    border: none;
    border-radius: 4px;
    padding: 0 6px;
    text-decoration: underline;
    min-height: 0;
}
QPushButton#linkBtn:hover { background: $surfaceHover; }

QToolButton {
    background: $surface;
    color: $text;
    border: $controlBorder solid $border;
    border-radius: 6px;
    padding: $pad;
    min-height: 18px;
}
QToolButton:hover   { background: $surfaceHover; border-color: $borderHover; }
QToolButton:pressed { background: $surfacePressed; }
QToolButton::menu-indicator { image: none; width: 0px; }
/* line edit action buttons are QToolButtons: no padding or min-height */
QLineEdit QToolButton {
    background: transparent;
    color: $text;
    border: none;
    border-radius: 0;
    padding: 0;
    min-height: 0;
}
QLineEdit QToolButton:hover { background: transparent; }
QLineEdit QToolButton:pressed { background: $surfacePressed; }

QPushButton[kbFocus="true"], QToolButton[kbFocus="true"] {
    border: 2px solid $focus;
    padding: $padFocus;
}

/* ---- inputs ---- */
QLineEdit, QComboBox, QPlainTextEdit, QTextEdit {
    background: $surface;
    color: $text;
    border: $controlBorder solid $border;
    border-radius: 6px;
    padding: $inputPad;
    selection-background-color: $treeSelect;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus {
    border-color: $inputFocus;
}
QComboBox::drop-down { border: none; width: 18px; }
QComboBox QAbstractItemView {
    background: $surface;
    color: $text;
    border: 1px solid $border;
    selection-background-color: $surfaceHover;
}

QCheckBox { background: transparent; spacing: 6px; }
QCheckBox::indicator {
    width: 16px; height: 16px;
    border-radius: 3px;
    border: 1px solid $borderHover;
    background: $surface;
}
QCheckBox::indicator:checked {
    background: $success;
    border-color: $success;
}
QCheckBox::indicator:disabled { background: $surfacePressed; border-color: $checkboxDisabledBorder; }

/* ---- splitter / scrolling ---- */
QSplitter::handle          { background: $splitter; }
QSplitter::handle:hover    { background: $splitterHover; }
QScrollArea                { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical {
    background: $window; width: 12px; margin: 0px;
}
QScrollBar::handle:vertical {
    background: $scrollHandle; border-radius: 6px; min-height: 24px;
}
QScrollBar::handle:vertical:hover { background: $scrollHover; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }

/* ---- sections ---- */
QToolButton#sectionHeader {
    background: transparent;
    color: $textMuted;
    border: none;
    border-radius: 0;
    padding: 2px 4px;
    text-align: left;
}
QToolButton#sectionHeader:hover { color: $text; }
QToolButton#sectionHeader[kbFocus="true"] {
    border: 2px solid $focus;
    border-radius: 4px;
}

/* ---- details ---- */
QFrame#detailsCard { background: $card; border: 1px solid $cardBorder; border-radius: 8px; }
QFrame#conflictRow { background: $card; border-radius: 4px; }
QLabel#fieldLabel { color: $keyText; background: transparent; }

/* ---- details sheet: one card, so everything inside it stays clear ---- */
QFrame#detailsSheet { background: $card; border: 1px solid $cardBorder; border-radius: 12px; }
QWidget#sheetHost, QWidget#chipHost, QWidget#sectionGap, QLabel#sheetLabel, QWidget#sheetIcon,
QWidget#detailRow, QWidget#detailKey, QWidget#detailSection,
QWidget#detailRule, QWidget#sectionRule {
    background: transparent;
}
QLabel[role="key"]     { color: $keyText; }
QLabel[role="value"]   { color: $valueText; }
QLabel[role="section"] { color: $sectionText; font-weight: bold; }
QLabel[role="muted"]   { color: $textMuted; background: transparent; }
QLabel[role="disabled"] { color: $disabled; background: transparent; }
QLabel[role="empty"]   { color: $disabled; background: transparent; padding: 2px 6px; }

/* ---- selection bar / banner ---- */
QFrame#selectionBar { background: $selectedBar; border-radius: 6px; }
QLabel#selectionLabel { color: $primaryText; font-weight: bold; background: transparent; }
QLabel#warningBanner {
    background: $surface;
    color: $error;
    border-radius: 6px;
    padding: 4px 8px;
    font-weight: bold;
}
QLabel#versionBanner {
    background: $surface;
    color: $selectedBorder;
    border-radius: 6px;
    padding: 4px 8px;
    font-weight: bold;
}
QLabel#packBanner {
    background: $surface;
    color: $cheat;
    border-radius: 6px;
    padding: 4px 8px;
    font-weight: bold;
}
QLabel#statusLabel { background: transparent; }

/* ---- menus ---- */
QMenu {
    background: $menuBg;
    color: $text;
    border: 1px solid $tooltipBorder;
    padding: 4px;
}
QMenu::item { padding: 5px 24px 5px 12px; border-radius: 4px; }
QMenu::item:selected { background: $menuHover; }
QMenu::item:disabled { color: $textDisabled; }
QMenu::icon { margin-left: 4px; }
QMenu::separator { height: 1px; background: $divider; margin: 4px 8px; }

/* ---- tree ---- */
QTreeWidget {
    background: $treeBg;
    color: $text;
    border: 1px solid $border;
    alternate-background-color: $treeBg;
}
QTreeWidget::item:selected { background: $treeSelect; }
QHeaderView::section {
    background: $headerBg;
    color: $text;
    padding: 2px 6px;
    border: none;
}

/* ---- progress overlay ---- */
QFrame#progressOverlay { background: $overlay; }
QFrame#progressCard { background: $window; border: 1px solid $cardBorder; border-radius: 8px; }
QProgressBar {
    background: $card;
    border: 1px solid $borderHover;
    border-radius: 6px;
    height: 14px;
    text-align: center;
    color: $primaryText;
}
QProgressBar::chunk { background: $success; border-radius: 6px; }

/* ---- load-order number gutter: 1 loads first ---- */
QLabel#modIndex {
    color: $textMuted;
    background: transparent;
}
""")

# only while high contrast is on; later rules win over the shared ones above
HIGH_CONTRAST_QSS = Template("""
/* ---- high contrast ---- */
QFrame#modRow[conflictState="disabled"],
QFrame#modRow[variant="module"][conflictState="disabled"] { border-color: #9a9a9a; }
QFrame#modRow[variant="section"]:hover,
QLabel#listHeader { background: #2a2a2a; color: #ffffff; border-color: #bdbdbd; }
QFrame#modRow[selected="true"],
QFrame#modRow[variant="child"][selected="true"] {
    background: #2a2a2a;
    border-color: #ffffff;
}
QFrame#modRow[variant="child"][selected="true"] {
    border: none;
}
QFrame#modRow[selected="true"] QLabel#modName,
QFrame#modRow[variant="child"][selected="true"] QLabel#modName,
QFrame#fileRow[selected="true"] QLabel#fileName {
    color: #ffffff;
    font-weight: bold;
}
QFrame#modRow[variant="child"]:hover, QFrame#fileRow:hover { background: #202020; }
QFrame#fileRow[active="false"] QLabel#fileName,
QFrame#fileRow[missing="true"] QLabel#fileName,
QFrame#modRow[conflictState="disabled"] QLabel#modName { color: #c8c8c8; }
QLabel#modIndex, QLabel#dragHandle, QLabel#fieldLabel,
QFrame#modRow[variant="section"] QLabel#modName { color: #ffffff; }
QFrame#folderRow { background: #2a2a2a; border-color: #bdbdbd; }
QFrame#folderRow[dropTarget="true"] { background: $selectedRow; border-color: #ffffff; }
QFrame#modRow[dragging="true"],
QFrame#modRow[selected="true"][dragging="true"],
QFrame#folderRow[dragging="true"] {
    background: #2a2a2a;
    border: 2px dashed #ffffff;
}
QLabel#folderName, QLabel#folderCount, QLabel#folderArrow { color: #ffffff; }
QLabel#chip[kind="muted"] { background: #c8c8c8; color: #000000; }

QFrame#detailsCard, QFrame#detailsSheet { border: 2px solid $cardBorder; }
QLabel#panelHeader { color: #ffffff; }
QFrame#selectionBar { background: #ffd08a; }
QLabel#warningBanner, QLabel#versionBanner, QLabel#packBanner {
    border: 1px solid #c8c8c8;
}
""")

# only while a background image is active; panels go transparent so the image shows through
BACKDROP_QSS = """
QMainWindow, QDialog { background: transparent; }
QMenuBar { background: transparent; }
QWidget#themeRoot, QWidget#themeView, QStackedWidget#themeStack,
QStackedWidget, QWidget#themePage, QWidget#themeTopBar, QWidget#themeBottomBar,
QSplitter, QFrame#listPanel, QFrame#detailsPanel, QWidget#modContainer,
QFrame#detailsPanelInner, QScrollArea > QWidget#qt_scrollarea_viewport {
    background: transparent;
}
QMainWindow QLabel, QDialog QLabel { background: transparent; }
"""

_tokens = dict(DEFAULT_TOKENS)
_high_contrast = False
_theme_id = ""
_theme_spec = theme_store.default_spec()
_backdrop_pixmap = None
_backdrop_mode = "cover"
_backdrop_opacity = 1.0
_backdrop_overlay = theme_store.DEFAULT_OVERLAY
_backdrop_filter = None
_backdrop_movie = None


def tokens():
    # the colours in use right now
    return dict(_tokens)


def token(name):
    # one colour of the theme in use
    return _tokens[name]


def high_contrast():
    return _high_contrast


def current_theme_id():
    return _theme_id


def current_theme_name():
    return _theme_spec.name


def is_default_theme_id(theme_id):
    return theme_store.is_default_theme_id(theme_id)


def font_size():
    return _theme_spec.font_size


def font_scale():
    return _theme_spec.font_size / theme_store.DEFAULT_FONT_SIZE


def font_bold():
    return _theme_spec.font_bold


def font_family(mono=False):
    if mono:
        return _theme_spec.mono_family or theme_store.DEFAULT_MONO_FAMILY
    return _theme_spec.font_family


def background_active():
    return _backdrop_pixmap is not None and not _high_contrast


def background_is_animated():
    return _backdrop_movie is not None and not _high_contrast


def available_themes():
    return theme_store.discover()


def themes_dir(create=False):
    return theme_store.themes_dir(create=create)


def ensure_themes_dir():
    return theme_store.ensure_dir()


def build_qss(values, hc=False, scale_factor=1.0, backdrop=False):
    # the stylesheet for one theme
    from . import scale as ui_scale
    pad = dict(values)
    wide = pad["controlBorder"] == "2px"
    # a thicker border takes the room back from the padding
    pad["pad"] = PAD_FOCUS if wide else PAD
    pad["padFocus"] = PAD_FOCUS
    pad["inputPad"] = "3px 7px" if wide else "4px 8px"
    qss = QSS.substitute(**pad)
    if hc:
        qss += HIGH_CONTRAST_QSS.substitute(**pad)
    if backdrop:
        qss += BACKDROP_QSS
    return ui_scale.scale_qss(qss, scale_factor)


def _paint_backdrop(widget):
    pix = _backdrop_pixmap
    if pix is None or pix.isNull():
        return
    rect = widget.rect()
    if rect.isEmpty():
        return
    painter = QPainter(widget)
    if not painter.isActive():
        return
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.fillRect(rect, QColor(token("window")))
    width = max(1, rect.width())
    height = max(1, rect.height())
    pw = max(1, pix.width())
    ph = max(1, pix.height())
    mode = _backdrop_mode
    if mode == "tile":
        painter.setOpacity(_backdrop_opacity)
        painter.drawTiledPixmap(rect, pix)
    elif mode == "center":
        x = rect.x() + (width - pw) / 2.0
        y = rect.y() + (height - ph) / 2.0
        painter.setOpacity(_backdrop_opacity)
        painter.drawPixmap(QRectF(x, y, pw, ph), pix, QRectF(pix.rect()))
    elif mode == "stretch":
        painter.setOpacity(_backdrop_opacity)
        painter.drawPixmap(QRectF(rect), pix, QRectF(pix.rect()))
    elif mode == "contain":
        scale = min(width / pw, height / ph)
        dw, dh = pw * scale, ph * scale
        x = rect.x() + (width - dw) / 2.0
        y = rect.y() + (height - dh) / 2.0
        painter.setOpacity(_backdrop_opacity)
        painter.drawPixmap(QRectF(x, y, dw, dh), pix, QRectF(pix.rect()))
    else:
        scale = max(width / pw, height / ph)
        src_w = min(pw, width / scale)
        src_h = min(ph, height / scale)
        src = QRectF((pw - src_w) / 2.0, (ph - src_h) / 2.0,
                     src_w, src_h)
        painter.setOpacity(_backdrop_opacity)
        painter.drawPixmap(QRectF(rect), pix, src)
    painter.setOpacity(1.0)
    if _backdrop_overlay > 0:
        veil = QColor(token("window"))
        veil.setAlphaF(_backdrop_overlay)
        painter.fillRect(rect, veil)
    painter.end()


class _BackdropFilter(QObject):
    # paints the theme image behind transparent top-level window panels
    def eventFilter(self, watched, event):
        if (_backdrop_pixmap is not None and event.type() == QEvent.Paint
                and isinstance(watched, (QMainWindow, QDialog))
                and watched.isWindow()):
            try:
                _paint_backdrop(watched)
            except RuntimeError:
                pass
        return False


def _on_backdrop_frame(_index):
    global _backdrop_pixmap
    movie = _backdrop_movie
    if movie is None:
        return
    pix = movie.currentPixmap()
    if pix.isNull():
        return
    _backdrop_pixmap = pix
    for widget in QApplication.topLevelWidgets():
        try:
            if (isinstance(widget, (QMainWindow, QDialog))
                    and widget.isWindow() and widget.isVisible()
                    and not widget.isMinimized()):
                widget.update()
        except RuntimeError:
            continue


def _stop_backdrop_movie():
    global _backdrop_movie
    movie = _backdrop_movie
    _backdrop_movie = None
    if movie is not None:
        try:
            movie.stop()
            movie.frameChanged.disconnect(_on_backdrop_frame)
        except (RuntimeError, TypeError):
            pass
        try:
            movie.deleteLater()
        except RuntimeError:
            pass


def _start_backdrop_movie(path):
    global _backdrop_movie, _backdrop_pixmap
    movie = QMovie(path, b"gif")
    movie.setCacheMode(QMovie.CacheMode.CacheNone)
    if not movie.isValid():
        movie.stop()
        return False
    movie.jumpToFrame(0)
    first = movie.currentPixmap()
    if first.isNull():
        movie.stop()
        return False
    _backdrop_movie = movie
    _backdrop_pixmap = first
    movie.frameChanged.connect(_on_backdrop_frame)
    movie.start()
    return True


def _repair_widget_fonts(app, old_spec, old_app_family, new_spec):
    # update fonts that widgets copied explicitly before a theme change
    new_ui = app.font().family()
    old_ui = old_spec.font_family or old_app_family
    old_mono = old_spec.mono_family or theme_store.DEFAULT_MONO_FAMILY
    new_mono = new_spec.mono_family or theme_store.DEFAULT_MONO_FAMILY
    ratio = (new_spec.font_size / old_spec.font_size
             if old_spec.font_size else 1.0)
    try:
        widgets = app.allWidgets()
    except RuntimeError:
        return
    for widget in widgets:
        try:
            font = widget.font()
        except RuntimeError:
            continue
        family = font.family()
        target = ""
        if family == old_mono and new_mono != family:
            target = new_mono
        elif family == old_ui and new_ui != family:
            target = new_ui
        changed = False
        if target:
            font.setFamily(target)
            changed = True
        point = font.pointSizeF()
        if abs(ratio - 1.0) > 1e-6 and point > 0:
            font.setPointSizeF(max(1.0, point * ratio))
            changed = True
        if old_spec.font_bold != new_spec.font_bold:
            if family in (old_ui, old_mono) and font.bold() != new_spec.font_bold:
                font.setBold(new_spec.font_bold)
                changed = True
        if changed:
            try:
                widget.setFont(font)
            except RuntimeError:
                pass


class _KeyboardFocus(QObject):
    # marks buttons reached by keyboard, where a focus ring belongs
    def eventFilter(self, watched, event):
        if watched.inherits("QAbstractButton"):
            if event.type() == QEvent.FocusOut:
                self._mark(watched, False)
            elif event.type() == QEvent.MouseButtonPress:
                # a click on the focused button is still a mouse action
                self._mark(watched, False)
            elif event.type() == QEvent.FocusIn:
                self._mark(watched, event.reason() in (
                    Qt.TabFocusReason, Qt.BacktabFocusReason,
                    Qt.ShortcutFocusReason))
        return False

    @staticmethod
    def _mark(widget, tabbed):
        if widget.property("kbFocus") != tabbed:
            widget.setProperty("kbFocus", tabbed)
            style = widget.style()
            style.unpolish(widget)
            style.polish(widget)


_focus_filter = None


DPI_NOTICE_PREFIXES = (
    "SetProcessDpiAwarenessContext() failed",
    "Qt's default DPI awareness context is "
    "DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2",
)


def _qt_message_text(context, message):
    # include Qt's category when it provides one
    category = getattr(context, "category", "") or ""
    return "%s%s" % (category + ": " if category else "", message)


def _silence_inherited_dpi_notice():
    # drop the dpi advisory
    from PySide6.QtCore import qInstallMessageHandler

    def _handler(_mode, context, message):
        if message and message.startswith(DPI_NOTICE_PREFIXES):
            return
        text = _qt_message_text(context, message)
        # a windowed build has no stderr; a Qt message must never kill startup
        if sys.stderr is not None:
            try:
                sys.stderr.write(text + "\n")
            except Exception:
                pass
        try:
            from .. import app_logging
            app_logging.log_qt_message(_mode, context, message)
        except Exception:
            pass

    qInstallMessageHandler(_handler)


def configure_high_dpi():
    # before QApplication exists; install the safe handler first so even the
    # policy call cannot reach Qt's stderr default in a windowed build
    _silence_inherited_dpi_notice()
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )


def apply_theme(app, hc=False, theme_id=None):
    # install the font and stylesheet; safe to call again for a theme change
    global _tokens, _high_contrast, _focus_filter, _backdrop_filter
    global _theme_id, _theme_spec, _backdrop_pixmap, _backdrop_mode
    global _backdrop_opacity, _backdrop_overlay
    requested = _theme_id if theme_id is None else str(theme_id or "")
    try:
        spec = theme_store.load_theme(requested)
    except theme_store.ThemeError as exc:
        try:
            from .. import app_logging
            app_logging.warning("Theme %r could not be loaded: %s",
                                requested, exc)
        except Exception:
            pass
        spec = theme_store.default_spec()
    old_spec = _theme_spec
    old_app_family = app.font().family()
    _theme_spec = spec
    _theme_id = spec.id
    _high_contrast = bool(hc)
    _tokens = dict(DEFAULT_TOKENS)
    if _high_contrast:
        # high contrast ignores custom colors, including tokens it leaves alone
        _tokens.update(HIGH_CONTRAST_TOKENS)
    else:
        _tokens.update(spec.colors)
    _stop_backdrop_movie()
    _backdrop_pixmap = None
    _backdrop_mode = spec.background_mode
    _backdrop_opacity = spec.background_opacity
    _backdrop_overlay = spec.background_overlay
    if spec.background_image and not _high_contrast:
        if (spec.background_image.lower().endswith(".gif")
                and _start_backdrop_movie(spec.background_image)):
            app.aboutToQuit.connect(_stop_backdrop_movie, Qt.UniqueConnection)
        else:
            pix = QPixmap(spec.background_image)
            if pix.isNull():
                try:
                    from .. import app_logging
                    app_logging.warning("Theme background image could not be read: %s",
                                        spec.background_image)
                except Exception:
                    pass
            else:
                _backdrop_pixmap = pix
    from . import scale as ui_scale
    font = QFont()
    if spec.font_family:
        font.setFamily(spec.font_family)
    font.setPointSizeF(ui_scale.pt(spec.font_size))
    if spec.font_bold:
        font.setBold(True)
    app.setFont(font)
    _repair_widget_fonts(app, old_spec, old_app_family, spec)
    app.setStyle("Fusion")
    app.setStyleSheet(build_qss(
        _tokens, _high_contrast, ui_scale.factor(),
        backdrop=_backdrop_pixmap is not None))
    if _focus_filter is None:
        _focus_filter = _KeyboardFocus(app)
        app.installEventFilter(_focus_filter)
    if _backdrop_filter is None:
        _backdrop_filter = _BackdropFilter(app)
        app.installEventFilter(_backdrop_filter)
    from . import icons
    icons.refresh_icons()
    for widget in app.topLevelWidgets():
        try:
            widget.update()
        except RuntimeError:
            pass
