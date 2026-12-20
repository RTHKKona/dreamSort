# post-launch recomp findings over a soft-blurred main window


from __future__ import annotations
from . import scale as ui_scale

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFrame, QGraphicsBlurEffect, QGraphicsPixmapItem,
    QGraphicsScene, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from .. import i18n
from ..constants import Colors
from . import theme

_SEVERITY_ORDER = {"critical": 0, "error": 1, "warning": 2, "info": 3}


def blur_pixmap(pixmap: QPixmap, factor=3, radius=4.5) -> QPixmap:
    # bake a soft blur once; never leave a live effect on the window tree
    if pixmap.isNull():
        return pixmap
    small = pixmap.scaled(
        max(1, pixmap.width() // factor),
        max(1, pixmap.height() // factor),
        Qt.KeepAspectRatio, Qt.SmoothTransformation)
    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(small)
    effect = QGraphicsBlurEffect()
    effect.setBlurRadius(radius)
    effect.setBlurHints(QGraphicsBlurEffect.QualityHint)
    item.setGraphicsEffect(effect)
    scene.addItem(item)
    bounds = scene.itemsBoundingRect()
    out = QPixmap(small.size())
    out.fill(Qt.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    scene.render(painter, QRectF(out.rect()), bounds)
    painter.end()
    return out.scaled(pixmap.size(), Qt.IgnoreAspectRatio,
                      Qt.SmoothTransformation)


class RecompIssuesOverlay(QWidget):
    # in-window modal panel; Close is the only way out

    closed = Signal()
    open_folder_requested = Signal()

    def __init__(self, parent_window, log_folder=""):
        super().__init__(parent_window)
        self.parent_window = parent_window
        self.log_folder = log_folder or ""
        self.findings = []
        self.exit_info = None
        self._background = None
        self._blocked_widgets = []
        self._blocked_actions = []
        self._previous_focus = None
        self._active = False
        self._closing = False
        self.setObjectName("recompIssuesOverlay")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.hide()

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self.refresh_background)

        self.card = QFrame(self)
        self.card.setObjectName("recompOverlayCard")
        self.card.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        card_layout = QVBoxLayout(self.card)
        ui_scale.set_margins(card_layout, 24, 20, 24, 18)
        ui_scale.set_spacing(card_layout, 10)

        self.title_label = QLabel("", self.card)
        self.title_label.setObjectName("recompOverlayTitle")
        self.title_label.setWordWrap(True)
        self.title_label.setTextFormat(Qt.PlainText)
        title_font = self.title_label.font()
        title_font.setPointSizeF(ui_scale.pt(14))
        title_font.setBold(True)
        self.title_label.setFont(title_font)
        card_layout.addWidget(self.title_label)

        self.lead_label = QLabel("", self.card)
        self.lead_label.setObjectName("recompOverlayLead")
        self.lead_label.setWordWrap(True)
        self.lead_label.setTextFormat(Qt.PlainText)
        card_layout.addWidget(self.lead_label)

        self.exit_label = QLabel("", self.card)
        self.exit_label.setObjectName("recompOverlayExit")
        self.exit_label.setWordWrap(True)
        self.exit_label.setTextFormat(Qt.PlainText)
        self.exit_label.hide()
        card_layout.addWidget(self.exit_label)

        self.scroll = QScrollArea(self.card)
        self.scroll.setObjectName("recompOverlayScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.findings_host = QWidget(self.scroll)
        self.findings_host.setObjectName("recompOverlayFindings")
        self.findings_layout = QVBoxLayout(self.findings_host)
        ui_scale.set_margins(self.findings_layout, 0, 0, 4, 0)
        ui_scale.set_spacing(self.findings_layout, 8)
        self.scroll.setWidget(self.findings_host)
        card_layout.addWidget(self.scroll, 1)

        footer = QHBoxLayout()
        ui_scale.set_margins(footer, 0, 2, 0, 0)
        ui_scale.set_spacing(footer, 8)
        self.open_btn = QPushButton(i18n.t("overlay.open_folder"), self.card)
        self.open_btn.setAutoDefault(False)
        self.open_btn.setDefault(False)
        self.open_btn.clicked.connect(
            lambda _checked=False: self.open_folder_requested.emit())
        self.open_btn.setVisible(bool(self.log_folder))
        footer.addWidget(self.open_btn)
        footer.addStretch(1)
        self.close_btn = QPushButton(i18n.t("dialog.common.close"), self.card)
        self.close_btn.setObjectName("primaryBtn")
        ui_scale.set_limits(self.close_btn, min_w=112)
        self.close_btn.setAutoDefault(True)
        self.close_btn.setDefault(True)
        self.close_btn.clicked.connect(lambda _checked=False: self.dismiss())
        footer.addWidget(self.close_btn)
        card_layout.addLayout(footer)

        self._apply_card_style()
        parent_window.installEventFilter(self)

    # presentation
    def _apply_card_style(self):
        colors = theme.tokens()
        text = colors.get("text", "#ffebcd")
        muted = colors.get("textMuted", "#b3a998")
        card = colors.get("card", "#3c3c3c")
        border = colors.get("cardBorder", "#555555")
        rule = colors.get("divider", "#505050")
        surface = colors.get("surface", "#363636")
        border_width = "2px" if theme.high_contrast() else "1px"
        ui_scale.track_style(self.card, """
QFrame#recompOverlayCard {
    background: %(card)s;
    border: %(bw)s solid %(border)s;
    border-radius: 14px;
}
QFrame#recompOverlayCard QLabel {
    background: transparent;
    color: %(text)s;
}
QLabel#recompOverlayLead, QLabel#recompOverlayExit {
    color: %(muted)s;
}
QLabel#recompFindingSuggestion {
    color: %(text)s;
}
QLabel#recompFindingRaw, QLabel#recompFindingCount {
    color: %(muted)s;
}
QLabel#recompFindingRaw {
    background: %(surface)s;
    border: 1px solid %(rule)s;
    border-radius: 4px;
    padding: 4px 6px;
}
QScrollArea#recompOverlayScroll, QWidget#recompOverlayFindings {
    background: transparent;
    border: none;
}
QFrame#recompFindingRow {
    background: transparent;
    border: none;
}
QFrame#recompFindingRule {
    background: %(rule)s;
    border: none;
}
""" % {"card": card, "bw": border_width, "border": border, "text": text,
       "muted": muted, "rule": rule, "surface": surface})

    def _clear_findings(self):
        while self.findings_layout.count():
            item = self.findings_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _severity_colour(self, severity):
        colors = theme.tokens()
        if severity in ("critical", "error"):
            return Colors.CONFLICT
        if severity == "warning":
            return colors.get("accent", Colors.DRAG_HIGHLIGHT)
        return colors.get("textMuted", Colors.TEXT_MUTED)

    def _add_finding(self, finding):
        from ..analyzers.recomp_log import localize_finding, severity_label
        shown = localize_finding(finding) if "title" not in finding else dict(finding)
        row = QFrame(self.findings_host)
        row.setObjectName("recompFindingRow")
        layout = QVBoxLayout(row)
        ui_scale.set_margins(layout, 0, 0, 0, 0)
        ui_scale.set_spacing(layout, 4)

        top = QHBoxLayout()
        ui_scale.set_spacing(top, 8)
        bar = QFrame(row)
        bar.setObjectName("recompFindingBar")
        ui_scale.set_fixed(bar, w=3)
        bar.setStyleSheet("background: %s; border: none; border-radius: 1px;"
                          % self._severity_colour(finding.get("severity")))
        top.addWidget(bar)
        severity = QLabel(shown.get("severity_label") or
                          severity_label(finding.get("severity")), row)
        severity.setObjectName("recompFindingSeverity")
        severity.setTextFormat(Qt.PlainText)
        severity.setStyleSheet(
            "color: %s; background: transparent; font-weight: bold;"
            % self._severity_colour(finding.get("severity")))
        top.addWidget(severity, 0, Qt.AlignTop)
        title = QLabel(shown.get("title", ""), row)
        title.setObjectName("recompFindingTitle")
        title.setWordWrap(True)
        title.setTextFormat(Qt.PlainText)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        top.addWidget(title, 1)
        layout.addLayout(top)

        suggestion = QLabel(shown.get("suggestion", ""), row)
        suggestion.setObjectName("recompFindingSuggestion")
        suggestion.setWordWrap(True)
        suggestion.setTextFormat(Qt.PlainText)
        ui_scale.set_margins(suggestion, 11, 0, 0, 0)
        layout.addWidget(suggestion)

        if finding.get("line"):
            raw = QLabel(finding.get("line", ""), row)
            raw.setObjectName("recompFindingRaw")
            raw.setWordWrap(True)
            raw.setTextFormat(Qt.PlainText)
            raw.setFocusPolicy(Qt.NoFocus)
            raw.setTextInteractionFlags(Qt.TextSelectableByMouse)
            raw_font = QFont("Consolas")
            raw_font.setStyleHint(QFont.Monospace)
            raw_font.setPointSizeF(ui_scale.pt(8))
            raw.setFont(raw_font)
            ui_scale.set_margins(raw, 11, 0, 0, 0)
            layout.addWidget(raw)

        count = int(finding.get("count", 1) or 1)
        if count > 1:
            more = QLabel(i18n.t("overlay.repeated", count=count), row)
            more.setObjectName("recompFindingCount")
            more.setTextFormat(Qt.PlainText)
            ui_scale.set_margins(more, 11, 0, 0, 0)
            layout.addWidget(more)
        return row

    def _rebuild_content(self):
        self._clear_findings()
        ordered = sorted(
            self.findings,
            key=lambda item: _SEVERITY_ORDER.get(item.get("severity"), 9))
        for index, finding in enumerate(ordered):
            if index:
                rule = QFrame(self.findings_host)
                rule.setObjectName("recompFindingRule")
                ui_scale.set_fixed(rule, h=1)
                self.findings_layout.addWidget(rule)
            self.findings_layout.addWidget(self._add_finding(finding))
        self.findings_layout.addStretch(1)

        count = len(ordered)
        self.title_label.setText(i18n.t("overlay.title", count=count))
        if self.exit_info:
            code = self.exit_info.get("code", "")
            exit_title = self.exit_info.get("title", "")
            self.exit_label.setText(
                i18n.t("overlay.exit_line", code=code, title=exit_title))
            self.exit_label.show()
            self.lead_label.setText(i18n.t("overlay.lead.exited"))
        else:
            self.exit_label.hide()
            self.lead_label.setText(i18n.t("overlay.lead.running"))
        self.open_btn.setVisible(bool(self.log_folder))
        self.open_btn.setText(i18n.t("overlay.open_folder"))
        self.close_btn.setText(i18n.t("dialog.common.close"))
        self._apply_card_style()
        self._layout_card()

    def set_report(self, findings, exit_info=None, log_folder=None):
        self.findings = [dict(item) for item in (findings or [])]
        self.exit_info = dict(exit_info) if exit_info else None
        if log_folder is not None:
            self.log_folder = log_folder or ""
        if self._active:
            self._rebuild_content()

    def _layout_card(self):
        if not self._active:
            return
        width = max(380, min(680, self.width() - 96))
        self.card.setFixedWidth(width)
        max_height = max(220, int(self.height() * 0.72))
        content_h = self.findings_host.sizeHint().height()
        scroll_h = min(max(content_h, 90), max(90, max_height - 180))
        self.scroll.setFixedHeight(scroll_h)
        layout = self.card.layout()
        if layout is not None:
            layout.activate()
        height = min(max(self.card.sizeHint().height(), 240), max_height)
        self.card.setFixedHeight(height)
        x = max(0, (self.width() - width) // 2)
        y = max(0, (self.height() - height) // 2)
        self.card.move(x, y)

    def _capture_background(self):
        try:
            shot = self.parent_window.grab()
        except Exception:
            shot = QPixmap()
        if shot.isNull():
            self._background = None
            return
        blurred = blur_pixmap(shot)
        blurred.setDevicePixelRatio(1.0)
        self._background = blurred

    def refresh_background(self):
        if not self._active:
            return
        was_visible = self.isVisible()
        if was_visible:
            self.hide()
        self._capture_background()
        if was_visible:
            self.show()
            self.raise_()
            self._layout_card()

    # lifecycle
    def present(self, findings, exit_info=None, log_folder=None):
        self.findings = [dict(item) for item in (findings or [])]
        self.exit_info = dict(exit_info) if exit_info else None
        if log_folder is not None:
            self.log_folder = log_folder or ""
        self._closing = False
        self._capture_background()
        self._block_background()
        self.setGeometry(self.parent_window.rect())
        self._active = True
        self._rebuild_content()
        self.show()
        self.raise_()
        if self.parent_window.isActiveWindow():
            self.close_btn.setFocus(Qt.OtherFocusReason)
        QApplication.instance().installEventFilter(self)

    def _block_background(self):
        window = self.parent_window
        self._previous_focus = QApplication.focusWidget()
        candidates = []
        for widget in (getattr(window, "container", None),
                       window.centralWidget() if hasattr(
                           window, "centralWidget") else None,
                       window.menuBar() if hasattr(window, "menuBar")
                       else None):
            if widget is not None and widget not in candidates:
                candidates.append(widget)
        for widget in candidates:
            self._blocked_widgets.append((widget, widget.isEnabled()))
            widget.setEnabled(False)
        try:
            from PySide6.QtGui import QAction
            for action in window.findChildren(QAction):
                if action.isEnabled():
                    self._blocked_actions.append((action, True))
                    action.setEnabled(False)
        except Exception:
            pass

    def _unblock_background(self):
        for action, enabled in self._blocked_actions:
            try:
                action.setEnabled(enabled)
            except RuntimeError:
                pass
        self._blocked_actions = []
        for widget, enabled in self._blocked_widgets:
            try:
                widget.setEnabled(enabled)
            except RuntimeError:
                pass
        self._blocked_widgets = []
        previous = self._previous_focus
        self._previous_focus = None
        if previous is not None and self.parent_window.isActiveWindow():
            try:
                previous.setFocus(Qt.OtherFocusReason)
            except RuntimeError:
                pass

    def dismiss(self):
        if not self._active or self._closing:
            return
        self._closing = True
        self._active = False
        app = QApplication.instance()
        if app is not None:
            try:
                app.removeEventFilter(self)
            except Exception:
                pass
        self._unblock_background()
        self.hide()
        self.closed.emit()

    def is_active(self):
        return self._active

    # events
    def paintEvent(self, event):
        painter = QPainter(self)
        if self._background is not None and not self._background.isNull():
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            painter.drawPixmap(self.rect(), self._background)
        else:
            painter.fillRect(self.rect(), QColor(theme.token("window")))
        scrim = QColor(0, 0, 0, 185 if theme.high_contrast() else 155)
        painter.fillRect(self.rect(), scrim)
        painter.end()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._active:
            self._layout_card()
            self._refresh_timer.start(60)

    def mousePressEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        event.accept()

    def wheelEvent(self, event):
        event.accept()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def eventFilter(self, watched, event):
        if not self._active:
            return False
        if watched is self.parent_window and event.type() in (
                QEvent.Resize, QEvent.Show, QEvent.WindowStateChange):
            if self.parent_window.isMinimized():
                self.hide()
                return False
            self.setGeometry(self.parent_window.rect())
            if not self.isVisible():
                self.show()
            self.raise_()
            self._layout_card()
            if event.type() == QEvent.Resize:
                self._refresh_timer.start(60)
            return False
        if event.type() == QEvent.KeyPress:
            key = event.key()
            if key == Qt.Key_Escape:
                event.accept()
                return True
            if key in (Qt.Key_Tab, Qt.Key_Backtab):
                self._cycle_focus(back=(key == Qt.Key_Backtab))
                event.accept()
                return True
        return False

    def _cycle_focus(self, back=False):
        chain = [widget for widget in (self.open_btn, self.close_btn)
                 if widget.isVisible() and widget.isEnabled()]
        if not chain:
            return
        current = QApplication.focusWidget()
        try:
            index = chain.index(current)
        except ValueError:
            index = -1 if not back else 0
        step = -1 if back else 1
        chain[(index + step) % len(chain)].setFocus(
            Qt.BacktabFocusReason if back else Qt.TabFocusReason)