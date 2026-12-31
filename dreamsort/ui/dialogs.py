# dialogs

from . import scale as ui_scale

import os
import re
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QPushButton, QRadioButton, QVBoxLayout, QWidget,
)

from .. import i18n
from .. import update_overview
from ..constants import Colors, VERSION
from ..helpers.files import format_size, open_external_url, open_in_file_explorer
from ..redact import redact_path
from . import icons


# helpers
def info(parent, title, text):
    QMessageBox.information(parent, title, text)


def warn(parent, title, text):
    QMessageBox.warning(parent, title, text)


def error(parent, title, text):
    QMessageBox.critical(parent, title, text)


def confirm(parent, title, text):
    answer = QMessageBox.question(
        parent, title, text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No)
    return answer == QMessageBox.StandardButton.Yes


def ask_text(parent, title, label, default=""):
    text, ok = QInputDialog.getText(parent, title, label, text=default)
    return text if ok else None


def ask_restart(parent, title, text, restart_label="Restart now",
                later_label="Later"):
    # startup-only settings (language): offer to relaunch right away
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setModal(True)
    ui_scale.set_limits(dialog, min_w=420)
    layout = QVBoxLayout(dialog)
    ui_scale.set_margins(layout, 18, 16, 18, 14)
    ui_scale.set_spacing(layout, 12)
    label = QLabel(text, dialog)
    label.setWordWrap(True)
    layout.addWidget(label)
    row = QHBoxLayout()
    row.addStretch(1)
    restart_btn = QPushButton(restart_label, dialog)
    restart_btn.setObjectName("primaryBtn")
    restart_btn.setDefault(True)
    restart_btn.clicked.connect(dialog.accept)
    later_btn = QPushButton(later_label, dialog)
    later_btn.clicked.connect(dialog.reject)
    row.addWidget(restart_btn)
    row.addWidget(later_btn)
    layout.addLayout(row)
    return dialog.exec() == QDialog.Accepted


def de_archive_choice(parent, name):
    # "installer" (recommended), "archive", or "cancel"
    dialog = QDialog(parent)
    dialog.setWindowTitle(i18n.t("dialog.updates.de_archive_title"))
    dialog.setModal(True)
    ui_scale.set_limits(dialog, min_w=460)
    layout = QVBoxLayout(dialog)
    ui_scale.set_margins(layout, 18, 16, 18, 14)
    ui_scale.set_spacing(layout, 12)
    label = QLabel(i18n.t("dialog.updates.de_archive_body", name=name), dialog)
    label.setWordWrap(True)
    layout.addWidget(label)
    row = QHBoxLayout()
    row.addStretch(1)
    result = {"value": "cancel"}
    installer_btn = QPushButton(i18n.t("dialog.updates.get_installer"), dialog)
    installer_btn.setObjectName("primaryBtn")
    installer_btn.setDefault(True)
    installer_btn.clicked.connect(lambda: (result.update(value="installer"),
                                           dialog.accept()))
    archive_btn = QPushButton(i18n.t("dialog.updates.install_archive_anyway"),
                              dialog)
    archive_btn.clicked.connect(lambda: (result.update(value="archive"),
                                         dialog.accept()))
    cancel_btn = QPushButton(i18n.t("dialog.common.cancel"), dialog)
    cancel_btn.clicked.connect(dialog.reject)
    row.addWidget(installer_btn)
    row.addWidget(archive_btn)
    row.addWidget(cancel_btn)
    layout.addLayout(row)
    dialog.exec()
    return result["value"]


def pick_directory(parent, title, start=""):
    return QFileDialog.getExistingDirectory(parent, title, start)


def executable_filter():
    # linux binaries have no extension, so the glob alone would hide them
    if sys.platform.startswith("linux"):
        return "Executables (*.exe *.AppImage *.appimage *.sh);;All files (*)"
    return "Executables (*.exe);;All files (*)"


def _filter_string(filetypes):
    # accept Qt filter strings or [("Label", "*.ext *.ext2"), ...]
    if isinstance(filetypes, str):
        return filetypes
    return ";;".join("%s (%s)" % (label, patterns)
                     for label, patterns in filetypes)


def pick_open_files(parent, title, filetypes):
    files, _selected = QFileDialog.getOpenFileNames(
        parent, title, "", _filter_string(filetypes))
    return list(files)


def pick_open_file(parent, title, filetypes):
    path, _selected = QFileDialog.getOpenFileName(
        parent, title, "", _filter_string(filetypes))
    return path or ""


def pick_save_file(parent, title, default_name, filetypes):
    path, _selected = QFileDialog.getSaveFileName(
        parent, title, default_name, _filter_string(filetypes))
    return path or ""


def show_about(parent):
    info(parent, i18n.t("dialog.about.title"),
         i18n.t("dialog.about.body", version=VERSION))


def _config_notice_text(note):
    # storage.config records (kind, kept_file); plain strings pass through
    if not (isinstance(note, tuple) and len(note) == 2):
        return str(note)
    kind, name = note
    kept = (i18n.t("error.msg.config_kept", name=name) if name
            else i18n.t("error.msg.config_not_moved"))
    key = ("error.msg.config_restored" if kind == "restored"
           else "error.msg.config_reset")
    return i18n.t(key, kept=kept)


def show_config_notices(parent, notes):
    if notes:
        warn(parent, i18n.t("dialog.config_recovered.title"),
             "\n\n".join(_config_notice_text(note) for note in notes))


# mode selector
class ModeSelectorDialog(QDialog):
    # startup / mode dialog

    def __init__(self, current_mode="ryujinx", remember=False, parent=None):
        super().__init__(parent)
        self.mode = None
        self.remember = bool(remember)

        t = i18n.t
        self.setWindowTitle(t("dialog.mode.title"))
        self.setModal(True)
        ui_scale.set_limits(self, min_w=420)
        self._fixed_widths = []

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 24, 20, 24, 16)
        ui_scale.set_spacing(layout, 10)

        title = QLabel(t("dialog.mode.heading"), self)
        font = title.font()
        font.setPointSizeF(ui_scale.pt(13))
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title)

        self.ryujinx_radio = QRadioButton(t("dialog.mode.ryujinx"), self)
        self.eden_radio = QRadioButton(t("dialog.mode.eden"), self)
        self.recomp_radio = QRadioButton(t("dialog.mode.recomp"), self)
        current = {"recomp": self.recomp_radio,
                   "eden": self.eden_radio}.get(current_mode, self.ryujinx_radio)
        current.setChecked(True)
        layout.addWidget(self.ryujinx_radio)
        layout.addWidget(self.eden_radio)
        layout.addWidget(self.recomp_radio)

        self.remember_box = QCheckBox(t("dialog.mode.remember"), self)
        self.remember_box.setChecked(bool(remember))
        layout.addSpacing(6)
        layout.addWidget(self.remember_box)
        layout.addSpacing(8)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.continue_btn = QPushButton(t("dialog.common.continue"), self)
        ui_scale.set_limits(self.continue_btn, min_w=120)
        self.cancel_btn = QPushButton(t("dialog.common.cancel"), self)
        ui_scale.set_limits(self.cancel_btn, min_w=120)
        self.continue_btn.clicked.connect(self.accept)
        self.cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(self.continue_btn)
        buttons.addWidget(self.cancel_btn)
        layout.addLayout(buttons)

        self.continue_btn.setDefault(True)

    def accept(self):
        if self.recomp_radio.isChecked():
            self.mode = "recomp"
        elif self.eden_radio.isChecked():
            self.mode = "eden"
        else:
            self.mode = "ryujinx"
        self.remember = self.remember_box.isChecked()
        super().accept()

    @classmethod
    def ask(cls, parent, current_mode="ryujinx", remember=False):
        dialog = cls(current_mode, remember, parent)
        if parent is not None:
            dialog.adjustSize()
        accepted = dialog.exec() == QDialog.Accepted
        return (dialog.mode if accepted else None), dialog.remember


StartupModeDialog = ModeSelectorDialog


# folder picker
class FolderPickerDialog(QDialog):
    # pick a mods folder

    def __init__(self, candidates, parent=None,
                 title="Choose Ryujinx Mods Folder",
                 caption="Multiple Ryujinx mods folders found. Pick one:"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.resize(620, 320)
        self.selected = None

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 12, 12, 12, 10)
        ui_scale.set_spacing(layout, 8)

        label = QLabel(caption, self)
        font = label.font()
        font.setBold(True)
        label.setFont(font)
        layout.addWidget(label)

        self.list = QListWidget(self)
        for path in candidates:
            QListWidgetItem(path, self.list)
        if candidates:
            self.list.setCurrentRow(0)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        layout.addWidget(self.list, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        use_btn = QPushButton(i18n.t("dialog.folder.use_this"), self)
        use_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton(i18n.t("dialog.common.cancel"), self)
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(use_btn)
        buttons.addWidget(cancel_btn)
        layout.addLayout(buttons)

    def accept(self):
        item = self.list.currentItem()
        if item is not None:
            self.selected = item.text()
        super().accept()

    @classmethod
    def ask(cls, parent, candidates, title=None, caption=None):
        kwargs = {}
        if title:
            kwargs["title"] = title
        if caption:
            kwargs["caption"] = caption
        dialog = cls(candidates, parent, **kwargs)
        if dialog.exec() == QDialog.Accepted:
            return dialog.selected
        return None


# import mods
class ImportModsDialog(QDialog):
    # archives or a folder

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(i18n.t("shell.import"))
        self.setModal(True)
        self.result_kind = None
        self.result_items = []

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 16, 14, 16, 12)
        ui_scale.set_spacing(layout, 8)

        title = QLabel(i18n.t("dialog.import.heading"), self)
        font = title.font()
        font.setPointSizeF(ui_scale.pt(10))
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title)

        row = QHBoxLayout()
        archives_btn = QPushButton(i18n.t("dialog.import.archive"), self)
        ui_scale.set_fixed(archives_btn, w=160)
        archives_btn.clicked.connect(self._pick_archives)
        folder_btn = QPushButton(i18n.t("dialog.import.folder"), self)
        ui_scale.set_fixed(folder_btn, w=160)
        folder_btn.clicked.connect(self._pick_folder)
        row.addWidget(archives_btn)
        row.addWidget(folder_btn)
        row.addStretch(1)
        layout.addLayout(row)

        tip = QLabel(i18n.t("dialog.import.tip"), self)
        tip.setStyleSheet("color: %s;" % Colors.TEXT_MUTED)
        layout.addWidget(tip)

    def _pick_archives(self):
        files = pick_open_files(
            self, "Select mod archives (zip / 7z)",
            [("Mod archives", "*.zip *.7z"), ("All files", "*.*")])
        if files:
            self.result_kind = "archives"
            self.result_items = files
            self.accept()

    def _pick_folder(self):
        folder = pick_directory(self, "Select a mod folder")
        if folder:
            self.result_kind = "folder"
            self.result_items = [folder]
            self.accept()

    @classmethod
    def ask(cls, parent):
        dialog = cls(parent)
        if dialog.exec() == QDialog.Accepted:
            return dialog.result_kind, dialog.result_items
        return None, []


# import cheat
class ImportCheatDialog(QDialog):
    # paste a cheat and name it

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(i18n.t("dialog.cheat.import_title"))
        self.setModal(True)
        self.resize(640, 480)
        self.result_name = ""
        self.result_body = ""

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 12, 12, 12, 10)
        ui_scale.set_spacing(layout, 8)

        name_row = QHBoxLayout()
        name_row.addWidget(QLabel(i18n.t("dialog.cheat.name"), self), 0)
        self.name_edit = QLineEdit(self)
        name_row.addWidget(self.name_edit, 1)
        layout.addLayout(name_row)

        layout.addWidget(QLabel(i18n.t("dialog.cheat.paste_hint"), self))

        self.editor = QPlainTextEdit(self)
        self.editor.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.editor.textChanged.connect(self._autofill_name)
        layout.addWidget(self.editor, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        import_btn = QPushButton(i18n.t("dialog.common.import"), self)
        import_btn.clicked.connect(self._on_import)
        cancel_btn = QPushButton(i18n.t("dialog.common.cancel"), self)
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(import_btn)
        buttons.addWidget(cancel_btn)
        layout.addLayout(buttons)

    def _autofill_name(self):
        if self.name_edit.text().strip():
            return
        match = re.match(r"^\s*\[([^\]]+)\]", self.editor.toPlainText())
        if match:
            self.name_edit.setText(match.group(1).strip())

    def _on_import(self):
        body = self.editor.toPlainText().strip()
        if not body:
            warn(self, i18n.t("dialog.common.empty"),
                 i18n.t("dialog.cheat.paste_empty"))
            return
        self.result_name = self.name_edit.text().strip()
        self.result_body = body
        self.accept()

    @classmethod
    def ask(cls, parent):
        dialog = cls(parent)
        if dialog.exec() == QDialog.Accepted:
            return dialog.result_name, dialog.result_body
        return None, None


# cheat code box
class CheatCodeDialog(QDialog):
    # view or edit one block

    def __init__(self, title, content, editable=False, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.resize(700, 500 if editable else 400)
        self.edited_content = None

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 10, 10, 10, 10)
        ui_scale.set_spacing(layout, 8)

        self.editor = QPlainTextEdit(self)
        self.editor.setPlainText(content)
        self.editor.setReadOnly(not editable)
        layout.addWidget(self.editor, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        if editable:
            save_btn = QPushButton(i18n.t("dialog.common.save"), self)
            save_btn.clicked.connect(self._on_save)
            buttons.addWidget(save_btn)
        close_btn = QPushButton(
            i18n.t("dialog.common.close") if not editable
            else i18n.t("dialog.common.cancel"), self)
        close_btn.clicked.connect(self.reject)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

    def _on_save(self):
        self.edited_content = self.editor.toPlainText()
        self.accept()

    @classmethod
    def view(cls, parent, title, content):
        dialog = cls(title, content, editable=False, parent=parent)
        dialog.exec()

    @classmethod
    def edit(cls, parent, title, content):
        dialog = cls(title, content, editable=True, parent=parent)
        if dialog.exec() == QDialog.Accepted:
            return dialog.edited_content
        return None


# updates
ORDER = {"update_available": 0, "needs_choice": 1, "no_asset": 2,
         "installed_gone": 3, "unknown": 4, "up_to_date": 5, "unlinked": 6}
class UpdatesDialog(QDialog):
    # what both sources found, and the buttons that act on it

    def __init__(self, parent, updater, check=None, github=None):
        super().__init__(parent)
        self.updater = updater
        self.github = github
        self._check = check
        self._rows = []
        self._shown = []
        self._counts = {}
        self._closed = False
        self.request = None          # (source, folder_id, file_id)
        self.requests = []
        self.setWindowTitle(i18n.t("dialog.updates.title"))
        self.setModal(True)
        self.resize(680, 440)

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 14, 12, 14, 12)
        ui_scale.set_spacing(layout, 8)

        self.head = QLabel("", self)
        self.head.setWordWrap(True)
        layout.addWidget(self.head)

        self.list = QListWidget(self)
        layout.addWidget(self.list, 1)

        self.replace_box = QCheckBox(i18n.t("dialog.updates.always_replace"),
                                     self)
        self.replace_box.setToolTip(
            i18n.t("dialog.updates.always_replace.tip"))
        self.replace_box.setChecked(bool(updater.prefs.get("always_replace", False)))
        self.replace_box.toggled.connect(self._on_replace_toggled)
        layout.addWidget(self.replace_box)

        self.launch_box = QCheckBox(i18n.t("dialog.updates.launch_check"),
                                    self)
        self.launch_box.setChecked(bool(updater.on_launch()))
        self.launch_box.toggled.connect(self._on_launch_toggled)
        layout.addWidget(self.launch_box)

        buttons = QHBoxLayout()
        self.check_btn = QPushButton(i18n.t("dialog.updates.check_now"), self)
        ui_scale.set_fixed(self.check_btn, w=120)
        self.check_btn.clicked.connect(self._on_check)
        buttons.addWidget(self.check_btn)
        self.update_all_btn = QPushButton(i18n.t("dialog.updates.update_all"),
                                          self)
        self.update_all_btn.setToolTip(
            i18n.t("dialog.updates.update_all.tip"))
        self.update_all_btn.clicked.connect(self._on_update_all)
        buttons.addWidget(self.update_all_btn)
        buttons.addStretch(1)
        close_btn = QPushButton(i18n.t("dialog.common.close"), self)
        ui_scale.set_fixed(close_btn, w=100)
        close_btn.clicked.connect(self.accept)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

        # a check finishing while the window is open should show up here
        for service in (updater, github):
            if service is not None:
                service.statuses_ready.connect(self.refresh)
        self.refresh()

    def refresh(self, *_args):
        # rebuild from both services, one logical row per mod
        if self._closed:
            return
        gb_items = (self.updater.items if self.updater is not None else {}) or {}
        gh_items = (self.github.items if self.github is not None else {}) or {}
        merged = update_overview.rows(gb_items, gh_items)
        self._counts = update_overview.counts(gb_items, gh_items, merged)
        self._rows = []
        for group in merged:
            if group["source"] == "gamebanana":
                self._rows.append(
                    self._gb_row(group["item"], group["folder_ids"]))
            else:
                self._rows.append(
                    self._gh_row(group["item"], group["folder_ids"]))
        self._decorate_rows()
        installer_rows = [
            self._installer_row(item)
            for item in sorted((getattr(self.github, "installer_items", None) or {}).values(),
                               key=lambda it: (it.get("status") != "update_available",
                                               (it.get("name") or "").lower()))
            if item.get("status") != "not_installed"
        ]
        self._shown = installer_rows + sorted(
            self._rows,
            key=lambda row: (ORDER.get(row["status"], 9),
                             (row["name"] or "").lower()))
        self.list.clear()
        for index, row in enumerate(self._shown):
            entry = QListWidgetItem(self.list)
            entry.setData(Qt.UserRole, index)
            widget = self._row_widget(row)
            entry.setSizeHint(widget.sizeHint())
            self.list.setItemWidget(entry, widget)
        self.head.setText(self._head_text())
        self.check_btn.setEnabled(bool(self._check))
        self.update_all_btn.setEnabled(bool(self._update_all_rows()))

    def _decorate_rows(self):
        # explain multi-part rows and tell same-named targets apart
        name_counts = {}
        for row in self._rows:
            name = row["name"]
            name_counts[name] = name_counts.get(name, 0) + 1
        for row in self._rows:
            extras = []
            if len(row["folder_ids"]) > 1:
                parts = row["folder_ids"]
                extras.append("%d parts: %s" % (len(parts),
                                                _parts_summary(parts)))
            if name_counts.get(row["name"], 0) > 1 and len(row["folder_ids"]) == 1:
                extras.append(update_overview.target_label(row["folder_id"]))
            if extras:
                row["detail"] += "  \u00b7  " + "  \u00b7  ".join(extras)

    @staticmethod
    def _installer_row(item):
        tag = item.get("tag") or "?"
        installed = item.get("installed_tag") or "?"
        status = item.get("status") or "unknown"
        if status == "update_available":
            detail = ("release %s is out, installed %s; run its installer "
                      "to update (not in Update all)" % (tag, installed))
        elif status == "up_to_date":
            detail = "installer version %s matches release %s" % (
                installed, tag)
        else:
            detail = item.get("error") or "last release check failed"
        return {"source": "installer", "folder_id": item.get("folder_id") or "",
                "folder_ids": [], "page_id": "", "status": status,
                "name": item.get("name") or "Installer",
                "detail": detail, "file_id": "", "options": [],
                "asset": item.get("asset"), "page_url": item.get("page_url") or "",
                "actionable": bool((item.get("asset") or {}).get("url")),
                "ignored": False}

    def _row_widget(self, row):
        widget = QWidget(self.list)
        layout = QHBoxLayout(widget)
        ui_scale.set_margins(layout, 8, 5, 8, 5)
        status = row["status"]
        icon_name, color = {
            "up_to_date": ("check", Colors.RESOLVED_CONFLICT),
            "update_available": ("download", Colors.NO_CONFLICT_FILL),
            "installed_gone": ("download", Colors.NO_CONFLICT_FILL),
            "needs_choice": ("auto-find", Colors.DRAG_HIGHLIGHT),
            "no_asset": ("disable", Colors.CONFLICT),
            "unknown": ("scan", Colors.CHEAT_MOD),
            "unlinked": ("disable", Colors.DISABLED),
        }.get(status, ("scan", Colors.TEXT_MUTED))
        mark = QLabel(widget)
        mark.setPixmap(icons.pixmap(icon_name, color, widget.devicePixelRatioF()))
        mark.setToolTip(row["detail"])
        layout.addWidget(mark)
        text = QVBoxLayout()
        ui_scale.set_spacing(text, 2)
        name = QLabel(row["name"], widget)
        name.setStyleSheet("font-weight: bold;")
        detail = QLabel("%s  ·  %s" % (
            row["detail"], "GameBanana" if row["source"] == "gamebanana"
            else ("GitHub installer" if row["source"] == "installer"
                  else "GitHub")), widget)
        detail.setStyleSheet("color: %s;" % Colors.TEXT_MUTED)
        text.addWidget(name)
        text.addWidget(detail)
        layout.addLayout(text, 1)
        if row["source"] == "installer":
            if row["actionable"]:
                label = i18n.t("dialog.updates.get_installer")
                button = QPushButton(label, widget)
                button.setAccessibleName("%s %s" % (label, row["name"]))
                button.clicked.connect(lambda _checked=False, r=row:
                                       self._on_update_clicked(r))
                layout.addWidget(button)
            if row.get("page_url"):
                page_btn = QPushButton(
                    i18n.t("dialog.updates.release_page"), widget)
                page_btn.clicked.connect(
                    lambda _checked=False, u=row["page_url"]:
                    open_external_url(u))
                layout.addWidget(page_btn)
            return widget
        if row["actionable"]:
            label = (i18n.t("dialog.updates.choose_files") if row["options"]
                     else i18n.t("dialog.updates.redownload")
                     if row.get("redownload")
                     else i18n.t("dialog.updates.update"))
            button = QPushButton(label, widget)
            button.setAccessibleName("%s %s" % (label, row["name"]))
            button.clicked.connect(lambda _checked=False, r=row:
                                   self._on_update_clicked(r))
            layout.addWidget(button)
        if (row["source"] in ("gamebanana", "github")
                and status == "update_available"
                and (row["source"] == "github" or row["file_id"])):
            button = QPushButton(i18n.t("dialog.updates.ignore"), widget)
            button.setAccessibleName(
                i18n.t("dialog.updates.ignore.accessible", name=row["name"]))
            button.setToolTip(i18n.t("dialog.updates.ignore.tip"))
            button.clicked.connect(lambda _checked=False, r=row:
                                   self._on_ignore(r))
            layout.addWidget(button)
        if row["source"] in ("gamebanana", "github") and row.get("ignored"):
            button = QPushButton(i18n.t("dialog.updates.unignore"), widget)
            button.setAccessibleName(
                i18n.t("dialog.updates.unignore.accessible", name=row["name"]))
            button.setToolTip(i18n.t("dialog.updates.unignore.tip"))
            button.clicked.connect(lambda _checked=False, r=row:
                                   self._on_unignore(r))
            layout.addWidget(button)
        return widget

    def _head_text(self):
        counts = self._counts or {}
        updates = counts.get("updates", 0)
        choices = counts.get("choices", 0)
        redownloads = counts.get("redownloads", 0)
        failed = counts.get("failed", 0)
        if updates:
            head = "%d update%s available" % (
                updates, "" if updates == 1 else "s")
            if choices:
                head += ", %d to choose from" % choices
            head += "."
            if redownloads:
                head += (" %d mod%s cannot be version-compared; redownload "
                         "available." % (redownloads,
                                         "" if redownloads == 1 else "s"))
        elif redownloads:
            head = ("%d mod%s cannot be version-compared; redownload "
                    "available." % (redownloads,
                                    "" if redownloads == 1 else "s"))
        elif failed:
            head = "Some linked mods could not be checked."
        else:
            linked = counts.get("linked", 0)
            if linked:
                notes = []
                gone = counts.get("gone", 0)
                if gone:
                    notes.append("%d page%s gone"
                                 % (gone, "" if gone == 1 else "s"))
                no_asset = counts.get("no_asset", 0)
                if no_asset:
                    notes.append("%d release%s without an installable archive"
                                 % (no_asset, "" if no_asset == 1 else "s"))
                unknown = counts.get("unknown", 0)
                if unknown:
                    notes.append("%d unknown version%s"
                                 % (unknown, "" if unknown == 1 else "s"))
                ignored = counts.get("ignored", 0)
                if ignored:
                    notes.append("%d ignored" % ignored)
                head = ("Nothing to update: %d linked mod%s checked"
                        % (linked, "" if linked == 1 else "s"))
                head += " (%s)." % ", ".join(notes) if notes else "."
            else:
                head = ("No mods are linked to a GameBanana page or GitHub "
                        "release yet.")
        if failed and (updates or redownloads):
            head += " %d check%s failed." % (failed,
                                             "" if failed == 1 else "s")
        errors = [text for text in (getattr(self.updater, "error", ""),
                                    getattr(self.github, "error", "")) if text]
        installer_count = sum(
            1 for row in self._shown
            if row["source"] == "installer"
            and row["status"] == "update_available")
        if installer_count:
            head += ("\n%d installer-managed update%s available; "
                     "use Get installer (not Update all)." % (
                         installer_count,
                         "" if installer_count == 1 else "s"))
        return head + ("  (%s)" % "; ".join(errors) if errors else "")

    @staticmethod
    def _gb_row(item, folder_ids=None):
        status = item.get("status") or ""
        file = item.get("file") or {}
        options = item.get("options") or []
        redownload = status == "unknown" and bool(options)
        if redownload and len(options) == 1:
            file, options = options[0], []
        actionable = bool(options) or (
            status in ("update_available", "installed_gone", "unknown")
            and bool(file.get("id")))
        folder_id = item.get("folder_id") or (
            folder_ids[0] if folder_ids else None)
        targets = list(folder_ids) if folder_ids else (
            [folder_id] if folder_id else [])
        return {"source": "gamebanana", "folder_id": folder_id,
                "folder_ids": targets, "page_id": item.get("page_id") or "",
                "status": status, "name": item.get("name") or
                folder_id or "", "detail": _gb_detail(item),
                "file_id": "" if options else str(file.get("id") or ""),
                "options": options, "actionable": actionable,
                "redownload": redownload,
                "ignored": bool(item.get("ignored"))}

    @staticmethod
    def _gh_row(item, folder_ids=None):
        status = item.get("status") or ""
        asset = item.get("asset") or {}
        options = item.get("options") or []
        folder_id = item.get("folder_id") or (
            folder_ids[0] if folder_ids else None)
        targets = list(folder_ids) if folder_ids else (
            [folder_id] if folder_id else [])
        return {"source": "github", "folder_id": folder_id,
                "folder_ids": targets, "page_id": item.get("repo") or "",
                "status": status, "name": item.get("name") or
                item.get("repo") or folder_id or "",
                "detail": _gh_detail(item), "file_id": "", "options": options,
                "actionable": status in ("update_available", "needs_choice")
                              and bool(options or asset.get("url")),
                "ignored": bool(item.get("ignored"))}

    def _on_check(self):
        if self._check is not None:
            self._check()
            self.refresh()

    def _requests_for_row(self, row):
        if not row or not row.get("actionable"):
            return []
        if row.get("source") == "installer":
            return [("installer", row["folder_id"], "")]
        if row.get("redownload") and not confirm(
                self, i18n.t("dialog.updates.redownload_title"),
                i18n.t("dialog.updates.redownload_body")):
            return []
        file_id = row.get("file_id") or ""
        options = row.get("options") or []
        if options and row.get("source") == "github":
            labels = ["%s (%s)" % (opt.get("name") or "",
                                   format_size(opt.get("size") or 0))
                      for opt in options]
            choice, ok = QInputDialog.getItem(
                self, i18n.t("dialog.updates.select_files_title",
                             name=row["name"]),
                i18n.t("dialog.updates.choose_asset_label"),
                labels, 0, False)
            if not ok or not choice:
                return []
            index = labels.index(choice)
            file_id = str(options[index].get("name") or "")
        elif options:
            from .gamebanana_catalog import GameBananaFilesDialog
            picker = GameBananaFilesDialog(options, self)
            picker.setWindowTitle(i18n.t("dialog.updates.select_files_title",
                                         name=row["name"]))
            accepted = picker.exec() == QDialog.Accepted
            selected = picker.selected_ids
            picker.deleteLater()
            if not accepted:
                return []
            file_id = selected[0] if len(selected) == 1 else selected
        targets = row.get("folder_ids") or [row["folder_id"]]
        return [(row["source"], folder_id, file_id) for folder_id in targets]

    def _on_update_clicked(self, row):
        requests = self._requests_for_row(row)
        if not requests:
            return
        self.request = requests[0]
        self.requests = requests
        self.accept()

    def _update_all_rows(self):
        rows = [row for row in self._shown if row["actionable"]
                and row["source"] != "installer"
                and row["status"] in
                ("update_available", "installed_gone", "needs_choice")]
        rows.sort(key=lambda row: row["source"] != "gamebanana")
        return rows

    def _on_update_all(self):
        requests = []
        for row in self._update_all_rows():
            row_requests = self._requests_for_row(row)
            if not row_requests:
                return
            requests.extend(row_requests)
        if requests:
            self.requests = requests
            self.accept()

    def _on_ignore(self, row):
        if not row:
            return
        if row.get("source") == "github" and self.github is not None:
            if self.github.ignore(row.get("folder_id")):
                self.refresh()
        elif self.updater.ignore(row.get("folder_id")):
            self.refresh()

    def _on_unignore(self, row):
        if not row:
            return
        if row.get("source") == "github" and self.github is not None:
            if self.github.unignore(row.get("page_id")):
                self.refresh()
        elif self.updater.unignore(row.get("page_id")):
            self.refresh()

    def _on_replace_toggled(self, on):
        self.updater.set_always_replace(bool(on))

    def _on_launch_toggled(self, on):
        self.updater.set_on_launch(bool(on))
        if self.github is not None:
            self.github.set_on_launch(bool(on))

    def done(self, result):
        self._closed = True
        super().done(result)


def _parts_summary(folder_ids):
    modules = sum(1 for folder_id in folder_ids if str(folder_id).startswith(
        update_overview.ENGINE_MODULE_PREFIX))
    mods = len(folder_ids) - modules
    if mods == 1 and modules == 1:
        return "mod + engine module"
    parts = []
    if mods:
        parts.append("%d mod folder%s" % (mods, "" if mods == 1 else "s"))
    if modules:
        parts.append("%d engine module%s" % (modules, "" if modules == 1 else "s"))
    return " + ".join(parts)


def _gb_detail(item):
    status = item.get("status")
    file = item.get("file") or {}
    if status == "update_available":
        return "new file: %s" % (file.get("name") or "?")
    if status == "needs_choice":
        return "choose from %d files" % len(item.get("options") or [])
    if status == "installed_gone":
        if file.get("name"):
            return "new file: %s" % file["name"]
        return "GameBanana page not found"
    if status == "unknown":
        if item.get("knowledge") == "failed":
            return "last check failed"
        return ("cannot compare versions; redownload available"
                if item.get("options") else "cannot compare versions")
    if status == "up_to_date":
        if item.get("ignored"):
            return "ignored (version skipped)"
        return "up to date"
    return "not linked"


def _gh_detail(item):
    status = item.get("status")
    if status == "update_available":
        return "release %s, was %s" % (item.get("tag") or "?",
                                       item.get("installed_tag") or "?")
    if status == "needs_choice":
        return "release %s offers %d matching archives; pick one" % (
            item.get("tag") or "?", len(item.get("options") or []))
    if status == "no_asset":
        return "release %s has no installable archive" % (
            item.get("tag") or "?")
    if status == "unknown":
        return item.get("error") or "last check failed"
    if status == "up_to_date":
        return "ignored (release skipped)" if item.get("ignored") else "up to date"
    return "not linked"


# unusual mod install
class ScriptRiskDialog(QDialog):
    # a mod that ships scripts gets one more question

    def __init__(self, findings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(i18n.t("dialog.risk.title"))
        self.setModal(True)
        self.resize(660, 470)

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 16, 14, 16, 12)
        ui_scale.set_spacing(layout, 8)

        count = len(findings)
        self.head = QLabel(i18n.t("dialog.risk.head", count=count), self)
        font = self.head.font()
        font.setPointSizeF(ui_scale.pt(11))
        font.setBold(True)
        self.head.setFont(font)
        layout.addWidget(self.head)

        body = QLabel(i18n.t("dialog.risk.body"), self)
        body.setWordWrap(True)
        body.setStyleSheet("color: %s;" % Colors.TEXT_MUTED)
        layout.addWidget(body)

        self.list = QListWidget(self)
        for entry in findings:
            row = QListWidgetItem(_risk_line(entry), self.list)
            row.setToolTip(redact_path(entry.get("where")
                                       or entry.get("name") or ""))
        layout.addWidget(self.list, 1)

        self.confirm_box = QCheckBox(i18n.t("dialog.risk.confirm"), self)
        self.confirm_box.toggled.connect(self._on_toggled)
        layout.addWidget(self.confirm_box)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.install_btn = QPushButton(
            i18n.t("dialog.risk.install_anyway"), self)
        self.install_btn.setObjectName("primaryBtn")
        ui_scale.set_limits(self.install_btn, min_w=160)
        self.install_btn.setEnabled(False)
        self.install_btn.clicked.connect(self.accept)
        buttons.addWidget(self.install_btn)
        self.cancel_btn = QPushButton(i18n.t("dialog.common.cancel"), self)
        ui_scale.set_limits(self.cancel_btn, min_w=120)
        self.cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_btn)
        layout.addLayout(buttons)

        self.cancel_btn.setDefault(True)
        self.cancel_btn.setFocus()

    def _on_toggled(self, on):
        self.install_btn.setEnabled(bool(on))

    @classmethod
    def ask(cls, parent, findings):
        if not findings:
            return True
        dialog = cls(findings, parent)
        return dialog.exec() == QDialog.Accepted


def _risk_line(entry):
    # file, then what was found inside it
    risks = entry.get("risks") or []
    if risks:
        detail = "; ".join(risks)
    elif entry.get("inspected"):
        detail = "no risky command found, but it still runs on your PC"
    else:
        detail = "contents could not be read before install"
    return "%s  \u00b7  %s" % (entry.get("name") or "?", detail)


class TrimmedArcDialog(QDialog):
    # a mod cut down with arcBarber only loads where partial arcs merge

    def __init__(self, findings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(i18n.t("dialog.trimmed.title"))
        self.setModal(True)
        self.resize(660, 440)

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 16, 14, 16, 12)
        ui_scale.set_spacing(layout, 8)

        count = len(findings)
        self.head = QLabel(i18n.t("dialog.trimmed.head", count=count), self)
        font = self.head.font()
        font.setPointSizeF(ui_scale.pt(11))
        font.setBold(True)
        self.head.setFont(font)
        layout.addWidget(self.head)

        body = QLabel(i18n.t("dialog.trimmed.body"), self)
        body.setWordWrap(True)
        body.setStyleSheet("color: %s;" % Colors.TEXT_MUTED)
        layout.addWidget(body)

        self.list = QListWidget(self)
        for entry in findings:
            row = QListWidgetItem(_trimmed_line(entry), self.list)
            row.setToolTip(redact_path(entry.get("where") or ""))
        layout.addWidget(self.list, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.install_btn = QPushButton(
            i18n.t("dialog.risk.install_anyway"), self)
        self.install_btn.setObjectName("primaryBtn")
        ui_scale.set_limits(self.install_btn, min_w=160)
        self.install_btn.clicked.connect(self.accept)
        buttons.addWidget(self.install_btn)
        self.cancel_btn = QPushButton(i18n.t("dialog.common.cancel"), self)
        ui_scale.set_limits(self.cancel_btn, min_w=120)
        self.cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_btn)
        layout.addLayout(buttons)

        self.cancel_btn.setDefault(True)
        self.cancel_btn.setFocus()

    @classmethod
    def ask(cls, parent, findings):
        if not findings:
            return True
        dialog = cls(findings, parent)
        return dialog.exec() == QDialog.Accepted


class ForgeOnRecompDialog(QDialog):
    # Forge can break every mod on Recomp, but some niche mods need it

    def __init__(self, findings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(i18n.t("dialog.forge_recomp.title"))
        self.setModal(True)
        self.resize(660, 400)

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 16, 14, 16, 12)
        ui_scale.set_spacing(layout, 8)

        self.head = QLabel(i18n.t("dialog.forge_recomp.head"), self)
        font = self.head.font()
        font.setPointSizeF(ui_scale.pt(11))
        font.setBold(True)
        self.head.setFont(font)
        self.head.setWordWrap(True)
        layout.addWidget(self.head)

        self.body = QLabel(i18n.t("dialog.forge_recomp.body"), self)
        self.body.setWordWrap(True)
        self.body.setStyleSheet("color: %s;" % Colors.TEXT_MUTED)
        layout.addWidget(self.body)

        self.list = QListWidget(self)
        for name in findings:
            self.list.addItem(QListWidgetItem(redact_path(str(name))))
        layout.addWidget(self.list, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.install_btn = QPushButton(
            i18n.t("dialog.risk.install_anyway"), self)
        self.install_btn.setObjectName("primaryBtn")
        ui_scale.set_limits(self.install_btn, min_w=160)
        self.install_btn.clicked.connect(self.accept)
        buttons.addWidget(self.install_btn)
        self.cancel_btn = QPushButton(i18n.t("dialog.common.cancel"), self)
        ui_scale.set_limits(self.cancel_btn, min_w=120)
        self.cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_btn)
        layout.addLayout(buttons)

        self.cancel_btn.setDefault(True)
        self.cancel_btn.setFocus()

    @classmethod
    def ask(cls, parent, findings):
        if not findings:
            return True
        dialog = cls(findings, parent)
        return dialog.exec() == QDialog.Accepted


class RuleGateDialog(QDialog):
    # unmet requirements block apply unless the user explicitly bypasses

    def __init__(self, violations, parent=None):
        super().__init__(parent)
        self.setWindowTitle(i18n.t("dialog.rules.title"))
        self.setModal(True)
        self.resize(680, 420)

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 16, 14, 16, 12)
        ui_scale.set_spacing(layout, 8)

        head = QLabel(i18n.t("dialog.rules.head"), self)
        font = head.font()
        font.setPointSizeF(ui_scale.pt(11))
        font.setBold(True)
        head.setFont(font)
        layout.addWidget(head)

        body = QLabel(i18n.t("dialog.rules.body"), self)
        body.setWordWrap(True)
        body.setStyleSheet("color: %s;" % Colors.TEXT_MUTED)
        layout.addWidget(body)

        self.list = QListWidget(self)
        for violation in violations:
            row = QListWidgetItem("%s: %s" % (violation.mod, violation.message),
                                  self.list)
            row.setToolTip(violation.kind)
        layout.addWidget(self.list, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.run_btn = QPushButton(i18n.t("dialog.rules.run_anyway"), self)
        self.run_btn.setObjectName("primaryBtn")
        ui_scale.set_limits(self.run_btn, min_w=150)
        self.run_btn.clicked.connect(self.accept)
        buttons.addWidget(self.run_btn)
        self.cancel_btn = QPushButton(i18n.t("dialog.common.cancel"), self)
        ui_scale.set_limits(self.cancel_btn, min_w=120)
        self.cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_btn)
        layout.addLayout(buttons)

        self.cancel_btn.setDefault(True)
        self.cancel_btn.setFocus()

    @classmethod
    def ask(cls, parent, violations):
        if not violations:
            return True
        return cls(violations, parent).exec() == QDialog.Accepted


class PackWarningDialog(QDialog):
    # a known repack, flagged by its packaging rather than its mods

    def __init__(self, findings, parent=None, install=False, action="Install"):
        super().__init__(parent)
        self.mute_box = None
        self.setWindowTitle(i18n.t("dialog.pack.title"))
        self.setModal(True)
        self.resize(680, 470)

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 16, 14, 16, 12)
        ui_scale.set_spacing(layout, 8)

        name = findings[0]["name"] if findings else "a known pack"
        self.head = QLabel(i18n.t("dialog.pack.head", name=name), self)
        font = self.head.font()
        font.setPointSizeF(ui_scale.pt(11))
        font.setBold(True)
        self.head.setFont(font)
        layout.addWidget(self.head)

        note = findings[0].get("note") if findings else ""
        body = QLabel((note + "\n\n" if note else "")
                      + i18n.t("dialog.pack.body"), self)
        body.setWordWrap(True)
        body.setStyleSheet("color: %s;" % Colors.TEXT_MUTED)
        layout.addWidget(body)

        self.list = QListWidget(self)
        for finding in findings:
            row = QListWidgetItem(redact_path(finding.get("where") or "?"))
            row.setToolTip("\n".join(finding.get("signals") or []))
            self.list.addItem(row)
            for signal in finding.get("signals") or []:
                line = QListWidgetItem("    " + signal)
                line.setForeground(QColor(Colors.TEXT_MUTED))
                self.list.addItem(line)
        layout.addWidget(self.list, 1)

        if install:
            buttons = QHBoxLayout()
            buttons.addStretch(1)
            verb = {"install": i18n.t("dialog.pack.action.install"),
                    "apply": i18n.t("dialog.pack.action.apply"),
                    "launch": i18n.t("dialog.pack.action.launch")}.get(
                        str(action or "install").lower(),
                        i18n.t("dialog.pack.action.install"))
            self.install_btn = QPushButton(
                i18n.t("dialog.pack.anyway", action=verb), self)
            self.install_btn.setObjectName("primaryBtn")
            ui_scale.set_limits(self.install_btn, min_w=160)
            self.install_btn.clicked.connect(self.accept)
            buttons.addWidget(self.install_btn)
            self.cancel_btn = QPushButton(i18n.t("dialog.common.cancel"), self)
            ui_scale.set_limits(self.cancel_btn, min_w=120)
            self.cancel_btn.clicked.connect(self.reject)
            buttons.addWidget(self.cancel_btn)
            layout.addLayout(buttons)
            self.cancel_btn.setDefault(True)
            self.cancel_btn.setFocus()
        else:
            self.mute_box = QCheckBox(i18n.t("dialog.pack.mute"), self)
            layout.addWidget(self.mute_box)
            buttons = QHBoxLayout()
            buttons.addStretch(1)
            self.close_btn = QPushButton(i18n.t("dialog.common.close"), self)
            self.close_btn.setObjectName("primaryBtn")
            ui_scale.set_limits(self.close_btn, min_w=120)
            self.close_btn.clicked.connect(self.accept)
            buttons.addWidget(self.close_btn)
            layout.addLayout(buttons)

    @classmethod
    def ask(cls, parent, findings):
        if not findings:
            return True
        dialog = cls(findings, parent, install=True, action="Install")
        return dialog.exec() == QDialog.Accepted

    @classmethod
    def proceed(cls, parent, finding, action):
        # apply / launch gate; the folder can be muted from the banner
        if not finding:
            return True
        dialog = cls([finding], parent, install=True, action=action)
        return dialog.exec() == QDialog.Accepted

    @classmethod
    def details(cls, parent, findings):
        # returns True when the user opted out for this folder
        if not findings:
            return False
        dialog = cls(findings, parent, install=False)
        dialog.exec()
        return bool(dialog.mute_box and dialog.mute_box.isChecked())


def _trimmed_line(entry):
    # archive, then how much of it is left
    entries = entry.get("entries") or 0
    if entry.get("compared"):
        detail = "%d entr%s, a partial of the game's archive" % (
            entries, "y" if entries == 1 else "ies")
    else:
        detail = ("%d entr%s, no original archive to compare against"
                  % (entries, "y" if entries == 1 else "ies"))
    return "%s  \u00b7  %s" % (redact_path(entry.get("where") or "?"), detail)


class ExitCodeDialog(QDialog):
    # what dreamSort says when the recomp closes with a nonzero code

    def __init__(self, code, title, colour, meaning, log_excerpt,
                 on_open_folder, on_analyze, parent=None):
        super().__init__(parent)
        from ..launchers import exit_codes
        t = i18n.t
        self.setWindowTitle(t("dialog.exit.window_title",
                              code=exit_codes.label(code)))
        self.setModal(True)
        self.resize(620, 330)

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 16, 14, 16, 14)
        ui_scale.set_spacing(layout, 8)

        head = QLabel(title)
        font = head.font()
        font.setBold(True)
        font.setPointSizeF(ui_scale.pt(12))
        head.setFont(font)
        head.setStyleSheet(
            "color: %s; background: transparent;" % colour)
        layout.addWidget(head)

        line = QLabel(t("dialog.exit.exit_code", code=exit_codes.label(code)))
        line.setStyleSheet(
            "color: %s; background: transparent;" % Colors.TEXT_MUTED)
        layout.addWidget(line)

        body = QLabel(meaning)
        body.setWordWrap(True)
        layout.addWidget(body)
        layout.addSpacing(6)

        tail = QLabel(t("dialog.exit.log_ends"))
        tail.setStyleSheet(
            "color: %s; background: transparent;" % Colors.TEXT_MUTED)
        layout.addWidget(tail)
        excerpt = QPlainTextEdit(self)
        excerpt.setFont(ui_scale.make_font(size=9, mono=True))
        excerpt.setPlainText(log_excerpt)
        ui_scale.set_fixed(excerpt, h=72)
        excerpt.setReadOnly(True)
        layout.addWidget(excerpt)
        layout.addStretch(1)

        row = QHBoxLayout()
        folder_btn = QPushButton(t("dialog.common.open_log_folder"), self)
        folder_btn.clicked.connect(lambda _checked=False: on_open_folder())
        row.addWidget(folder_btn)
        analyze_btn = QPushButton(t("dialog.common.analyze_log"), self)
        analyze_btn.clicked.connect(lambda _checked=False: on_analyze())
        row.addWidget(analyze_btn)
        row.addStretch(1)
        close_btn = QPushButton(t("dialog.common.close"), self)
        close_btn.setObjectName("primaryBtn")
        ui_scale.set_limits(close_btn, min_w=110)
        close_btn.clicked.connect(self.accept)
        row.addWidget(close_btn)
        layout.addLayout(row)


class RecompLogDialog(QDialog):
    # recomp log findings with suggested fixes

    def __init__(self, report, parent=None):
        from ..analyzers import recomp_log
        super().__init__(parent)
        t = i18n.t
        self.setWindowTitle(t("recomp.log.title"))
        self.setModal(True)
        self.resize(720, 560)
        self.report = report

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 16, 14, 16, 12)
        ui_scale.set_spacing(layout, 8)

        self.summary = QLabel(report.get("summary", ""), self)
        self.summary.setWordWrap(True)
        font = self.summary.font()
        font.setBold(True)
        self.summary.setFont(font)
        layout.addWidget(self.summary)

        if report.get("path"):
            where = QLabel(redact_path(report["path"]), self)
            where.setWordWrap(True)
            where.setStyleSheet("color: %s;" % Colors.TEXT_MUTED)
            layout.addWidget(where)

        self.list = QListWidget(self)
        for finding in report.get("findings", []):
            shown = (finding if "severity_label" in finding
                     else recomp_log.localize_finding(finding))
            head = QListWidgetItem("%s   (%s)" % (
                shown["title"], shown["severity_label"]))
            head_font = head.font()
            head_font.setBold(True)
            head.setFont(head_font)
            self.list.addItem(head)
            if finding.get("line"):
                raw = QListWidgetItem("    " + finding["line"])
                raw.setForeground(QColor(Colors.TEXT_MUTED))
                self.list.addItem(raw)
            count = int(finding.get("count", 1) or 1)
            if count > 1:
                self.list.addItem(QListWidgetItem(
                    "    " + t("overlay.repeated", count=count)))
            self.list.addItem(QListWidgetItem(
                "    -> " + shown["suggestion"]))
        layout.addWidget(self.list, 1)

        buttons = QHBoxLayout()
        self.open_btn = QPushButton(t("dialog.common.open_log_folder"), self)
        self.open_btn.clicked.connect(self._open_folder)
        buttons.addWidget(self.open_btn)
        buttons.addStretch(1)
        self.close_btn = QPushButton(t("dialog.common.close"), self)
        self.close_btn.setObjectName("primaryBtn")
        ui_scale.set_limits(self.close_btn, min_w=120)
        self.close_btn.clicked.connect(self.accept)
        buttons.addWidget(self.close_btn)
        layout.addLayout(buttons)

    def _open_folder(self):
        folder = os.path.dirname(self.report.get("path", "") or "")
        if folder:
            open_in_file_explorer(folder)

    @classmethod
    def show_report(cls, parent, report):
        cls(report, parent).exec()
