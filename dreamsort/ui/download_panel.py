# download queue panel

import os
import time

from . import scale as ui_scale

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu,
    QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from .. import i18n
from ..helpers.files import (
    format_size, open_external_path, open_in_file_explorer,
)

SPEED_STALE = 1.5

STATE_KEYS = {
    "waiting": "dl.state.waiting",
    "queued": "dl.state.queued",
    "downloading": "dl.state.downloading",
    "ready": "dl.state.ready",
    "installed": "dl.state.installed",
    "error": "dl.state.error",
    "canceled": "dl.state.canceled",
}


def state_text(status):
    key = STATE_KEYS.get(status)
    return i18n.t(key) if key else str(status or "")


def _percent_text(entry):
    total = entry.get("total") or 0
    if not total:
        return ""
    received = entry.get("received") or 0
    return "%d%%" % min(max(int(received / total * 100), 0), 100)


class DownloadQueuePanel(QWidget):
    # shared by the bottom strip and the dialog

    open_folder_requested = Signal()

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self._rows = {}

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 4, 4, 4, 4)
        ui_scale.set_spacing(layout, 4)

        header = QHBoxLayout()
        ui_scale.set_spacing(header, 8)
        self.title = QLabel(i18n.t("dl.queue.title"), self)
        self.title.setProperty("role", "muted")
        header.addWidget(self.title)
        self.speed = QLabel("", self)
        header.addWidget(self.speed)
        header.addStretch(1)
        self.start_btn = QPushButton(i18n.t("dl.queue.start"), self)
        self.start_btn.clicked.connect(self.service.start_waiting)
        header.addWidget(self.start_btn)
        self.clear_btn = QPushButton(i18n.t("dl.queue.clear"), self)
        ui_scale.set_fixed(self.clear_btn, w=120)
        self.clear_btn.clicked.connect(self.service.clear_finished)
        header.addWidget(self.clear_btn)
        layout.addLayout(header)

        self.list = QListWidget(self)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        QShortcut(QKeySequence(Qt.Key_Delete), self.list,
                  activated=self._remove_selected,
                  context=Qt.WidgetShortcut)
        layout.addWidget(self.list, 1)

        self._speed_timer = QTimer(self)
        self._speed_timer.setInterval(250)
        self._speed_timer.timeout.connect(self._update_speed)

        service.queue_changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        entries = self.service.entries()
        entry_ids = {entry["id"] for entry in entries}
        for entry_id in set(self._rows) - entry_ids:
            item, _widgets = self._rows.pop(entry_id)
            row_widget = self.list.itemWidget(item)
            self.list.removeItemWidget(item)
            row = self.list.row(item)
            if row >= 0:
                self.list.takeItem(row)
            if row_widget is not None:
                row_widget.deleteLater()
        for entry in entries:
            row = self._rows.get(entry["id"])
            if row is None:
                row = self._add_row(entry)
                self._rows[entry["id"]] = row
            self._update_row(entry, row[1])
        active = self.service.active_count()
        self.title.setText(i18n.t("dl.queue.title.active", count=active)
                           if active else i18n.t("dl.queue.title"))
        self._update_speed(entries)
        if any(entry["status"] == "downloading" for entry in entries):
            if not self._speed_timer.isActive():
                self._speed_timer.start()
        else:
            self._speed_timer.stop()
        waiting = self.service.waiting_count()
        self.start_btn.setEnabled(waiting > 0)
        self.start_btn.setText(
            i18n.t("dl.queue.start_count", count=waiting) if waiting
            else i18n.t("dl.queue.start"))

    def _update_speed(self, entries=None):
        # sum of live transfers, goes quiet when no progress arrived lately
        if entries is None:
            entries = self.service.entries()
        now = time.monotonic()
        downloading = False
        total = 0
        for entry in entries:
            if entry.get("status") != "downloading":
                continue
            downloading = True
            stamp = entry.get("speed_at")
            if stamp is not None and now - stamp <= SPEED_STALE:
                total += max(int(entry.get("speed") or 0), 0)
        self.speed.setText("%s/s" % format_size(total, zero="0.0 B")
                           if downloading else "")

    def _remove_selected(self):
        for item in self.list.selectedItems():
            self.service.remove_download(item.data(Qt.UserRole))

    def _add_row(self, entry):
        item = QListWidgetItem()
        item.setData(Qt.UserRole, entry["id"])
        row = QWidget(self.list)
        row_layout = QHBoxLayout(row)
        ui_scale.set_margins(row_layout, 6, 3, 6, 3)
        ui_scale.set_spacing(row_layout, 8)

        name = QLabel(entry.get("label", ""), row)
        status = QLabel(state_text(entry["status"]), row)
        ui_scale.set_fixed(status, w=92)
        bar = QProgressBar(row)
        bar.setTextVisible(False)
        total = entry.get("total") or 0
        received = entry.get("received") or 0
        if entry["status"] == "downloading" and not total:
            bar.setRange(0, 0)
        else:
            bar.setRange(0, 100)
            bar.setValue(int(received / total * 100) if total else 0)
        percent = QLabel(_percent_text(entry), row)
        ui_scale.set_fixed(percent, w=44)
        percent.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        size = QLabel(format_size(received, zero="0.0 B"), row)
        ui_scale.set_fixed(size, w=90)

        row_layout.addWidget(name, 1)
        row_layout.addWidget(status, 0)
        row_layout.addWidget(bar, 1)
        row_layout.addWidget(percent, 0)
        row_layout.addWidget(size, 0)
        item.setSizeHint(row.sizeHint())
        self.list.addItem(item)
        self.list.setItemWidget(item, row)
        return item, (name, status, bar, percent, size)

    @staticmethod
    def _update_row(entry, widgets):
        name, status, bar, percent, size = widgets
        name.setText(entry.get("label", ""))
        status.setText(state_text(entry["status"]))
        total = entry.get("total") or 0
        received = entry.get("received") or 0
        if entry["status"] == "downloading" and not total:
            bar.setRange(0, 0)
        else:
            bar.setRange(0, 100)
            bar.setValue(int(received / total * 100) if total else 0)
        percent.setText(_percent_text(entry))
        size.setText(format_size(received, zero="0.0 B"))

    def _menu(self, pos):
        item = self.list.itemAt(pos)
        if item is None:
            return
        entry_id = item.data(Qt.UserRole)
        entry = next((entry for entry in self.service.entries()
                      if entry["id"] == entry_id), None)
        if entry is None:
            return
        menu = QMenu(self)
        if entry["status"] in ("waiting", "queued", "downloading"):
            menu.addAction(i18n.t("dialog.common.cancel"),
                           lambda: self.service.cancel_download(entry["id"]))
        if entry["status"] != "downloading":
            menu.addAction(i18n.t("dl.queue.menu.remove"),
                           lambda: self.service.remove_download(entry["id"]))
        if entry["status"] == "ready" and entry.get("dest"):
            dest = entry["dest"]
            low = str(dest).lower()
            if (entry.get("context") or {}).get("installer") \
                    or low.endswith((".exe", ".msi")):
                menu.addAction(i18n.t("dl.queue.menu.run_installer"),
                               lambda p=dest: open_external_path(p))
            menu.addAction(i18n.t("dl.queue.menu.file_folder"),
                           lambda p=dest: open_in_file_explorer(os.path.dirname(p)))
        menu.addAction(i18n.t("dl.queue.menu.open_folder"),
                       self.open_folder_requested.emit)
        menu.exec(self.list.viewport().mapToGlobal(pos))


class DownloadsDialog(QDialog):
    # standalone window over the same queue

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.setWindowTitle(i18n.t("dl.queue.window_title"))
        self.resize(580, 380)
        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 6, 6, 6, 6)
        self.panel = DownloadQueuePanel(service, self)
        layout.addWidget(self.panel)
