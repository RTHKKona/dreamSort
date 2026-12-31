from html import escape

from . import scale as ui_scale
from html.parser import HTMLParser

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget,
)

from .. import i18n
from ..gamebanana.packages import root_group_label
from ..helpers.files import format_size

_SAFE_HTML_TAGS = {
    "b", "blockquote", "br", "code", "del", "div", "em", "h1", "h2",
    "h3", "h4", "h5", "h6", "hr", "i", "li", "ol", "p", "pre", "s",
    "section", "small", "strong", "sub", "sup", "table", "tbody", "td",
    "tfoot", "th", "thead", "tr", "u", "ul",
}
_VOID_HTML_TAGS = {"br", "hr"}
_BLOCKED_HTML_TAGS = {
    "audio", "iframe", "object", "script", "style", "svg", "video",
}


class _SafeHtml(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.open_tags = []
        self.blocked = []

    def handle_starttag(self, tag, _attrs):
        tag = tag.lower()
        if self.blocked:
            if tag in _BLOCKED_HTML_TAGS:
                self.blocked.append(tag)
            return
        if tag in _BLOCKED_HTML_TAGS:
            self.blocked.append(tag)
            return
        if tag not in _SAFE_HTML_TAGS:
            return
        self.parts.append("<%s>" % tag)
        if tag not in _VOID_HTML_TAGS:
            self.open_tags.append(tag)

    def handle_startendtag(self, tag, _attrs):
        self.handle_starttag(tag, _attrs)
        if not self.blocked and tag.lower() not in _VOID_HTML_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.blocked:
            if tag == self.blocked[-1]:
                self.blocked.pop()
            return
        if tag not in self.open_tags:
            return
        while self.open_tags:
            opened = self.open_tags.pop()
            self.parts.append("</%s>" % opened)
            if opened == tag:
                break

    def handle_data(self, data):
        if not self.blocked:
            self.parts.append(escape(data))

    def result(self):
        while self.open_tags:
            self.parts.append("</%s>" % self.open_tags.pop())
        return "".join(self.parts)


def _safe_html(markup):
    parser = _SafeHtml()
    parser.feed(str(markup or ""))
    parser.close()
    return parser.result()


class GameBananaPackageDialog(QDialog):
    def __init__(self, profile, groups, parent=None, single_selection=False,
                 prompt=None):
        super().__init__(parent)
        self.groups = groups
        self.single_selection = single_selection
        self.selected_groups = []
        self.generate_manifest = True
        # mutually exclusive flavours: ticking one clears the others
        self._exclusive = bool(single_selection)
        self.setWindowTitle("Select GameBanana content")
        self.setModal(True)
        # tall enough to show every variant, limited by the screen
        rows = max(1, len(groups))
        screen = QGuiApplication.primaryScreen()
        limit = screen.availableGeometry().height() - 80 if screen else 900
        self.resize(760, max(360, min(limit, 200 + 32 * rows)))
        self.setMinimumSize(560, 360)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            prompt or
            ("Choose one content folder to replace the installed mod from %s:"
             if single_selection else
             "Choose the content folders to install from %s:")
            % (profile.get("name") or "this mod"), self))
        self.group_list = QListWidget(self)
        self.group_checks = []
        self.group_types = []
        for group in groups:
            item = QListWidgetItem(self.group_list)
            row = QWidget(self.group_list)
            row_layout = QHBoxLayout(row)
            ui_scale.set_margins(row_layout, 6, 2, 6, 2)
            label = root_group_label(profile, group)
            check = QCheckBox(label, row)
            check.setChecked(group.get("default_enabled", True))
            kind = group.get("install_kind", "unknown")
            check.setText("%s [%s]" % (
                label,
                {"mod": "Mod", "module": "Recomp Module",
                 "unknown": "Type unknown"}.get(kind, kind)))
            row_layout.addWidget(check, 1)
            if self._exclusive:
                check.toggled.connect(self._exclusive_toggled)
            type_picker = None
            if kind == "unknown":
                type_picker = QComboBox(row)
                type_picker.addItem("Choose type", "")
                type_picker.addItem("Mod", "mod")
                type_picker.addItem("Recomp Module", "module")
                ui_scale.set_limits(type_picker, min_w=150)
                row_layout.addWidget(type_picker)
            self.group_list.setItemWidget(item, row)
            item.setSizeHint(row.sizeHint())
            self.group_checks.append(check)
            self.group_types.append(type_picker)
        if self._exclusive:
            self._sync_exclusive()
        layout.addWidget(self.group_list, 1)
        needs_manifest_choice = any(
            group.get("install_kind") != "module"
            and not group.get("has_manifest", False)
            for group in groups)
        self.generate_manifest_check = None
        if needs_manifest_choice:
            self.generate_manifest_check = QCheckBox(
                "Generate manifest_dreamsort.json if the selected mod has no manifest",
                self)
            self.generate_manifest_check.setChecked(True)
            self.generate_manifest_check.setToolTip(
                "Uses the GameBanana name, author, version and page link. "
                "An existing manifest is never replaced.")
            layout.addWidget(self.generate_manifest_check)
        self.status = QLabel("", self)
        layout.addWidget(self.status)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, self)
        self.select_all_btn = QPushButton(i18n.t("dialog.picker.select_all"), self)
        self.select_none_btn = QPushButton(i18n.t("dialog.picker.select_none"), self)
        self.select_all_btn.clicked.connect(self.select_all)
        self.select_none_btn.clicked.connect(self.select_none)
        buttons.addButton(self.select_all_btn,
                          QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.select_none_btn,
                          QDialogButtonBox.ButtonRole.ActionRole)
        buttons.accepted.connect(self._accept_selection)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _exclusive_toggled(self, checked):
        # radio behaviour: ticking one clears siblings without disabling them
        check = self.sender()
        if not isinstance(check, QCheckBox) or check not in self.group_checks:
            return
        self.status.setText("")
        if checked:
            self._sync_exclusive(check)

    def _sync_exclusive(self, active=None):
        if active is None:
            active = next(
                (check for check in self.group_checks if check.isChecked()), None)
        for check in self.group_checks:
            check.setEnabled(True)
            check.setToolTip("")
            if check is not active and check.isChecked():
                check.blockSignals(True)
                check.setChecked(False)
                check.blockSignals(False)

    def select_all(self):
        if self._exclusive:
            active = next(
                (check for check in self.group_checks if check.isChecked()), None)
            active = active or (
                self.group_checks[0] if self.group_checks else None)
            for check in self.group_checks:
                check.setChecked(check is active)
            self.status.setText(
                "Only one content folder can be chosen at a time.")
        else:
            for check in self.group_checks:
                check.setChecked(True)
            self.status.setText("")

    def select_none(self):
        for check in self.group_checks:
            check.setChecked(False)
        self.status.setText("")

    def _accept_selection(self):
        self.selected_groups = []
        self.generate_manifest = bool(
            self.generate_manifest_check
            and self.generate_manifest_check.isChecked())
        for index, check in enumerate(self.group_checks):
            if not check.isChecked():
                continue
            group = dict(self.groups[index])
            picker = self.group_types[index]
            if picker is not None:
                install_kind = picker.currentData()
                if install_kind not in ("mod", "module"):
                    self.status.setText(
                        "Choose Mod or Recomp Module for unknown content.")
                    return
                group["install_kind"] = install_kind
                if install_kind == "module":
                    names = [
                        path.rsplit("/", 1)[-1]
                        for path in group.get("member_paths", [])
                        if path.lower().endswith((".dll", ".so"))
                    ]
                    if len(names) == 1:
                        group["module_name"] = names[0].rsplit(".", 1)[0]
            group["generate_manifest"] = (
                self.generate_manifest
                and group.get("install_kind") != "module"
                and not group.get("has_manifest", False))
            self.selected_groups.append(group)
        if self.single_selection and len(self.selected_groups) > 1:
            self.status.setText("Select exactly one content folder.")
        elif self.selected_groups:
            self.accept()
        else:
            self.status.setText("Select at least one content folder.")


class GameBananaFilesDialog(QDialog):
    def __init__(self, files, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Select update files")
        self.resize(480, 300)
        self.selected_ids = []
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Select the files to combine into the replacement mod:", self))
        self.files = QListWidget(self)
        for file in files:
            label = file.get("name") or "Unnamed file"
            size = format_size(file.get("size"))
            if size:
                label += "  ·  " + size
            item = QListWidgetItem(label, self.files)
            item.setData(Qt.UserRole, str(file.get("id") or ""))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
        layout.addWidget(self.files)
        self.status = QLabel("", self)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        self.select_all_btn = QPushButton(i18n.t("dialog.picker.select_all"), self)
        self.select_none_btn = QPushButton(i18n.t("dialog.picker.select_none"), self)
        self.select_all_btn.clicked.connect(self.select_all)
        self.select_none_btn.clicked.connect(self.select_none)
        buttons.addButton(self.select_all_btn,
                          QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.select_none_btn,
                          QDialogButtonBox.ButtonRole.ActionRole)
        self.files.itemChanged.connect(lambda *_args: self.status.setText(""))
        buttons.accepted.connect(self._accept_selection)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def select_all(self):
        for index in range(self.files.count()):
            self.files.item(index).setCheckState(Qt.Checked)
        self.status.setText("")

    def select_none(self):
        for index in range(self.files.count()):
            self.files.item(index).setCheckState(Qt.Unchecked)
        self.status.setText("")

    def _accept_selection(self):
        self.selected_ids = [
            self.files.item(index).data(Qt.UserRole)
            for index in range(self.files.count())
            if self.files.item(index).checkState() == Qt.Checked]
        if not self.selected_ids:
            self.status.setText("Select at least one file.")
            return
        self.accept()