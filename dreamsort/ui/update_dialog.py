# self-updater dialogs

from . import scale as ui_scale

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout,
)

from ..constants import Colors
from ..helpers.files import format_size


class ProgressBridge(QObject):
    # thread-safe hop from the worker to the gui
    tick = Signal(int, int)


class UpdateAvailableDialog(QDialog):
    # modeless: never blocks the manager
    def __init__(self, info, parent=None):
        super().__init__(parent)
        self.info = info
        self.setWindowTitle("dreamSort Update")
        self.setModal(False)
        ui_scale.set_limits(self, min_w=420)

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 22, 18, 22, 16)
        ui_scale.set_spacing(layout, 10)

        head = QLabel("A new version of dreamSort is available", self)
        font = head.font()
        font.setBold(True)
        font.setPointSizeF(ui_scale.pt(12))
        head.setFont(font)
        layout.addWidget(head)

        body = QLabel(
            "Version %s  (%s)\n\nUpdate now to replace the current build "
            "after a restart. The download is verified with SHA-256 before "
            "it is applied." % (info.version_text,
                                format_size(info.size, zero="0 B",
                                            whole_bytes=True)),
            self)
        body.setWordWrap(True)
        layout.addWidget(body)

        row = QHBoxLayout()
        ui_scale.set_spacing(row, 8)
        self.update_btn = QPushButton("Update now", self)
        self.update_btn.setDefault(True)
        self.skip_btn = QPushButton("Skip this version", self)
        self.later_btn = QPushButton("Remind me later", self)
        row.addWidget(self.update_btn)
        row.addWidget(self.skip_btn)
        row.addWidget(self.later_btn)
        layout.addLayout(row)

        self.skip_btn.clicked.connect(self._skip)
        self.later_btn.clicked.connect(self.close)

    def _skip(self):
        parent = self.parent()
        if parent is not None:
            parent._skip_app_version(self.info.tag)
        self.close()


class UpdateProgressDialog(QDialog):
    # modal download with cancel
    def __init__(self, info, cancel_event, parent=None):
        super().__init__(parent)
        self.cancel_event = cancel_event
        self.setWindowTitle("Downloading update")
        self.setModal(True)
        ui_scale.set_limits(self, min_w=440)

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 22, 18, 22, 16)
        ui_scale.set_spacing(layout, 10)

        head = QLabel("Downloading dreamSort %s…" % info.version_text, self)
        font = head.font()
        font.setBold(True)
        head.setFont(font)
        layout.addWidget(head)

        self.bar = QProgressBar(self)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        layout.addWidget(self.bar)

        self.label = QLabel("0%%  (%s)"
                            % format_size(info.size, zero="0 B",
                                          whole_bytes=True), self)
        muted = "color: %s; background: transparent;" % Colors.TEXT_MUTED
        self.label.setStyleSheet(muted)
        layout.addWidget(self.label)

        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_btn = QPushButton("Cancel", self)
        ui_scale.set_fixed(self.cancel_btn, w=100)
        self.cancel_btn.clicked.connect(self._cancel)
        row.addWidget(self.cancel_btn)
        layout.addLayout(row)

    def _cancel(self):
        self.cancel_event.set()
        self.cancel_btn.setEnabled(False)
        self.label.setText("Canceling…")

    def update_progress(self, received, total):
        if total:
            percent = min(int(received * 100 / total), 100)
            self.bar.setValue(percent)
            self.label.setText("%d%%  (%s / %s)" % (
                percent, format_size(received, zero="0 B", whole_bytes=True),
                format_size(total, zero="0 B", whole_bytes=True)))
        else:
            self.label.setText(format_size(received, zero="0 B",
                                           whole_bytes=True))
