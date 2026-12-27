# GitHub account sign-in and rate-limit dialogs

import threading
import webbrowser

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from .. import i18n
from ..constants import Colors
from ..github import oauth
from ..workers import run_in_thread
from . import scale as ui_scale


def _start_code():
    try:
        return True, oauth.start_device_flow()
    except oauth.GitHubAuthError as exc:
        return False, exc


def _poll_code(device_code, interval, expires_in, cancel_event):
    try:
        return True, oauth.wait_for_token(device_code, interval, expires_in,
                                          cancel_event)
    except oauth.GitHubAuthError as exc:
        return False, exc


class GitHubAccountDialog(QDialog):
    # connect a GitHub session for the higher authenticated API quota

    def __init__(self, token="", parent=None):
        super().__init__(parent)
        t = i18n.t
        self.token = str(token or "").strip()
        self.action = None
        self.code = ""
        self._device_code = ""
        self._interval = 5
        self._expires_in = 900
        self._cancel_event = None
        self._closed = False

        self.setWindowTitle(t("dialog.github.title"))
        self.setModal(True)
        ui_scale.set_limits(self, min_w=520)

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 20, 18, 20, 16)
        ui_scale.set_spacing(layout, 10)

        self.heading = QLabel(self)
        font = self.heading.font()
        font.setBold(True)
        font.setPointSizeF(ui_scale.pt(12))
        self.heading.setFont(font)
        layout.addWidget(self.heading)

        self.body = QLabel(self)
        self.body.setWordWrap(True)
        layout.addWidget(self.body)

        self.status_label = QLabel(self)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet(
            "color: %s; background: transparent;" % Colors.TEXT_MUTED)
        self.status_label.hide()
        layout.addWidget(self.status_label)

        self.error_label = QLabel(self)
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(
            "color: %s; background: transparent;" % Colors.CONFLICT)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.device_panel = QWidget(self)
        device_layout = QVBoxLayout(self.device_panel)
        ui_scale.set_margins(device_layout, 0, 0, 0, 0)
        ui_scale.set_spacing(device_layout, 8)

        self.code_field = QLabel(self.device_panel)
        self.code_field.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.code_field.setAlignment(Qt.AlignmentFlag.AlignCenter)
        code_font = QFont("Consolas")
        code_font.setStyleHint(QFont.StyleHint.Monospace)
        code_font.setBold(True)
        code_font.setPointSizeF(ui_scale.pt(16))
        self.code_field.setFont(code_font)
        self.code_field.setStyleSheet(
            "QLabel { background: %s; color: %s; border: 1px solid %s; "
            "border-radius: 4px; padding: 6px; }"
            % (Colors.WIDGET_BG, Colors.TEXT, Colors.BORDER))
        self.code_field.setSizePolicy(QSizePolicy.Policy.Expanding,
                                      QSizePolicy.Policy.Fixed)
        ui_scale.set_fixed(self.code_field, h=46)
        device_layout.addWidget(self.code_field)

        actions = QHBoxLayout()
        ui_scale.set_spacing(actions, 8)
        self.open_btn = QPushButton(t("dialog.github.open_github"),
                                    self.device_panel)
        self.open_btn.clicked.connect(self._open_github)
        actions.addWidget(self.open_btn)
        self.copy_btn = QPushButton(t("dialog.github.copy_code"),
                                    self.device_panel)
        self.copy_btn.clicked.connect(self._copy_code)
        actions.addWidget(self.copy_btn)
        self.copied_label = QLabel(self.device_panel)
        self.copied_label.setStyleSheet(
            "color: %s; background: transparent;" % Colors.TEXT_MUTED)
        self.copied_label.hide()
        actions.addWidget(self.copied_label)
        actions.addStretch(1)
        device_layout.addLayout(actions)

        self.waiting_label = QLabel(t("dialog.github.waiting"),
                                    self.device_panel)
        self.waiting_label.setStyleSheet(
            "color: %s; background: transparent;" % Colors.TEXT_MUTED)
        device_layout.addWidget(self.waiting_label)

        self.device_panel.hide()
        layout.addWidget(self.device_panel)
        layout.addStretch(1)

        buttons = QHBoxLayout()
        ui_scale.set_spacing(buttons, 8)
        self.sign_out_btn = QPushButton(t("dialog.github.sign_out"), self)
        self.sign_out_btn.clicked.connect(self._sign_out)
        buttons.addWidget(self.sign_out_btn)
        self.token_btn = QPushButton(t("dialog.github.use_token"), self)
        self.token_btn.clicked.connect(self._use_token)
        buttons.addWidget(self.token_btn)
        buttons.addStretch(1)
        self.close_btn = QPushButton(t("dialog.common.close"), self)
        self.close_btn.clicked.connect(self._close_clicked)
        buttons.addWidget(self.close_btn)
        self.sign_btn = QPushButton(t("dialog.github.sign_in"), self)
        self.sign_btn.setObjectName("primaryBtn")
        self.sign_btn.clicked.connect(self._sign_in)
        buttons.addWidget(self.sign_btn)
        layout.addLayout(buttons)

        self._show_start_state()

    def _host(self):
        parent = self.parent()
        return parent if parent is not None else QApplication.instance()

    def _show_start_state(self):
        t = i18n.t
        self.device_panel.hide()
        self.status_label.hide()
        self.close_btn.setText(t("dialog.common.close"))
        self.close_btn.setEnabled(True)
        connected = bool(self.token)
        if connected:
            self.heading.setText(t("dialog.github.connected_heading"))
            self.body.setText(t("dialog.github.connected"))
            self.sign_out_btn.show()
            self.token_btn.hide()
            self.sign_btn.hide()
        else:
            self.heading.setText(t("dialog.github.heading_signed_out"))
            self.body.setText(t("dialog.github.intro"))
            self.sign_out_btn.hide()
            self.token_btn.show()
            self.sign_btn.show()
        self.token_btn.setEnabled(True)
        self.sign_btn.setEnabled(True)

    def _close_clicked(self):
        self.reject()

    def _sign_in(self):
        if self._closed:
            return
        self.error_label.hide()
        self.status_label.setText(i18n.t("dialog.github.connecting"))
        self.status_label.show()
        self.sign_btn.hide()
        self.token_btn.hide()
        self.sign_out_btn.hide()
        self.close_btn.setText(i18n.t("dialog.common.cancel"))
        self._cancel_event = threading.Event()
        run_in_thread(self._host(), _start_code,
                      on_done=self._on_start_result,
                      on_error=self._on_worker_error)

    def _on_start_result(self, result):
        if self._closed:
            return
        ok, payload = result
        if not ok:
            self._fail(payload)
            return
        self._device_code = payload["device_code"]
        self._interval = payload["interval"]
        self._expires_in = payload["expires_in"]
        self.code = payload["user_code"]
        self.code_field.setText(self.code)
        self.copied_label.hide()
        self.status_label.hide()
        self.sign_btn.hide()
        self.token_btn.hide()
        self.sign_out_btn.hide()
        self.heading.setText(i18n.t("dialog.github.device_heading"))
        self.body.setText(i18n.t("dialog.github.device_hint"))
        self.device_panel.show()
        self.close_btn.setText(i18n.t("dialog.common.cancel"))
        run_in_thread(self._host(), _poll_code, self._device_code,
                      self._interval, self._expires_in, self._cancel_event,
                      on_done=self._on_poll_result,
                      on_error=self._on_worker_error)

    def _on_poll_result(self, result):
        if self._closed:
            return
        ok, payload = result
        if not ok:
            if isinstance(payload, oauth.GitHubAuthError) \
                    and payload.kind == "cancelled":
                return
            self._fail(payload)
            return
        self.token = str(payload or "").strip()
        self.action = "signed_in"
        self.accept()

    def _on_worker_error(self, message):
        if self._closed:
            return
        self._fail(message)

    def _error_text(self, error):
        t = i18n.t
        if isinstance(error, oauth.GitHubAuthError):
            if error.kind == "expired":
                return t("dialog.github.error_expired")
            if error.kind == "denied":
                return t("dialog.github.error_denied")
            if error.kind == "network":
                return t("dialog.github.error_network")
            return t("dialog.github.error_failed",
                     error=error.message or str(error))
        return t("dialog.github.error_failed", error=str(error))

    def _fail(self, error):
        self.error_label.setText(self._error_text(error))
        self.error_label.show()
        self._show_start_state()

    def _use_token(self):
        text, ok = QInputDialog.getText(
            self, i18n.t("dialog.github.token_title"),
            i18n.t("dialog.github.token_prompt"),
            QLineEdit.EchoMode.Password)
        if not ok:
            return
        self.token = str(text or "").strip()
        self.action = "token"
        self.accept()

    def _sign_out(self):
        self.token = ""
        self.action = "sign_out"
        self.accept()

    def _copy_code(self):
        QApplication.clipboard().setText(self.code)
        self.copied_label.setText(i18n.t("dialog.github.copied"))
        self.copied_label.show()

    def _open_github(self):
        webbrowser.open(oauth.VERIFY_URL)

    def accept(self):
        self._closed = True
        if self._cancel_event is not None:
            self._cancel_event.set()
        super().accept()

    def reject(self):
        self._closed = True
        if self._cancel_event is not None:
            self._cancel_event.set()
        super().reject()

    def closeEvent(self, event):
        self._closed = True
        if self._cancel_event is not None:
            self._cancel_event.set()
        super().closeEvent(event)


class RateLimitDialog(QDialog):
    # explain the GitHub quota and offer sign-in when anonymous

    def __init__(self, signed_in=False, parent=None):
        super().__init__(parent)
        t = i18n.t
        self.sign_in_requested = False
        self.setWindowTitle(t("dialog.github.rate_limit.title"))
        self.setModal(True)
        ui_scale.set_limits(self, min_w=480)

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 20, 18, 20, 16)
        ui_scale.set_spacing(layout, 10)

        self.heading = QLabel(t("dialog.github.rate_limit." + (
            "heading_signed_in" if signed_in else "heading_anonymous")), self)
        font = self.heading.font()
        font.setBold(True)
        font.setPointSizeF(ui_scale.pt(12))
        self.heading.setFont(font)
        layout.addWidget(self.heading)

        self.body = QLabel(t("dialog.github.rate_limit." + (
            "body_signed_in" if signed_in else "body_anonymous")), self)
        self.body.setWordWrap(True)
        layout.addWidget(self.body)
        layout.addStretch(1)

        buttons = QHBoxLayout()
        ui_scale.set_spacing(buttons, 8)
        buttons.addStretch(1)
        self.close_btn = QPushButton(t("dialog.common.close"), self)
        self.close_btn.clicked.connect(self.reject)
        buttons.addWidget(self.close_btn)
        self.sign_in_btn = None
        if not signed_in:
            self.sign_in_btn = QPushButton(t("dialog.github.sign_in"), self)
            self.sign_in_btn.setObjectName("primaryBtn")
            self.sign_in_btn.clicked.connect(self._sign_in)
            buttons.addWidget(self.sign_in_btn)
        else:
            self.close_btn.setObjectName("primaryBtn")
        layout.addLayout(buttons)

    def _sign_in(self):
        self.sign_in_requested = True
        self.accept()

    @classmethod
    def ask(cls, parent, signed_in=False):
        dialog = cls(signed_in, parent)
        dialog.exec()
        return dialog.sign_in_requested