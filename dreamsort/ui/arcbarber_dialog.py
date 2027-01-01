# arcBarber v2 dialog
# one window over the five cuts; the engine runs on a worker thread and its
# console lines stream into the log pane

from . import scale as ui_scale

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QDialog, QFileDialog,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPlainTextEdit, QProgressBar, QPushButton, QStackedWidget, QVBoxLayout,
    QWidget,
)

from ..arcbarber import service
from ..constants import Colors
from ..helpers.files import open_in_file_explorer
from ..redact import expand_path, redact_path
from ..storage import read_config, write_config
from ..workers import Worker, run_worker
from . import dialogs
from .theme import token

SOURCE_FILTER = "Mod archives (*.zip *.7z);;All files (*)"
BROWSE_WIDTH = 84
SIDE_BUTTON_WIDTH = 104
MODE_BUTTON_WIDTH = 96


def _pick_file(parent, title, start, filter_text):
    path, _selected = QFileDialog.getOpenFileName(
        parent, title, start, str(filter_text))
    return path or ""


def _start_dir(text):
    # folder a picker opens in for what is typed in its field
    value = expand_path(text)
    if not value:
        return ""
    if os.path.isdir(value):
        return value
    parent = os.path.dirname(value)
    return parent if os.path.isdir(parent) else ""


class _ModeForm(QWidget):
    # one cut's inputs, built from its field list in service.MODES

    def __init__(self, spec, dialog, label_width, control_height, parent=None):
        super().__init__(parent)
        self.spec = spec
        self._dialog = dialog
        self._label_width = label_width
        self._control_height = control_height
        self._entries = {}
        self._order = [field["key"] for field in spec["fields"]]

        self._layout = QVBoxLayout(self)
        ui_scale.set_margins(self._layout, 0, 0, 0, 0)
        ui_scale.set_spacing(self._layout, 10)
        for field in spec["fields"]:
            self._add_field(field)
        self._layout.addStretch(1)

    def has_field(self, key):
        return key in self._entries

    # build

    def _hint_label(self, text):
        label = QLabel(text, self)
        label.setWordWrap(True)
        label.setStyleSheet(
            "color: %s; background: transparent;" % token("textMuted"))
        return label

    def _field_label(self, text):
        label = QLabel(text, self)
        label.setFixedWidth(self._label_width)
        label.setFixedHeight(self._control_height)
        label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        return label

    def _add_field(self, field):
        kind = field["kind"]
        if kind == "check":
            box = QCheckBox(field["label"], self)
            box.setCursor(Qt.PointingHandCursor)
            hint = field.get("hint") or ""
            if hint:
                box.setToolTip(hint)
            self._entries[field["key"]] = {
                "kind": kind, "check": box, "focus": box, "widgets": [box]}
            right = QVBoxLayout()
            ui_scale.set_margins(right, 0, 0, 0, 0)
            ui_scale.set_spacing(right, 3)
            right.addWidget(box, 0, Qt.AlignLeft)
            if hint:
                right.addWidget(self._hint_label(hint))
            row = QHBoxLayout()
            ui_scale.set_margins(row, 0, 0, 0, 0)
            row.addSpacing(self._label_width + ui_scale.px(8))
            row.addLayout(right, 1)
            self._layout.addLayout(row)
            return

        right = QVBoxLayout()
        ui_scale.set_margins(right, 0, 0, 0, 0)
        ui_scale.set_spacing(right, 3)

        if kind == "sources":
            lister = QListWidget(self)
            lister.setSelectionMode(QAbstractItemView.ExtendedSelection)
            lister.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            lister.setTextElideMode(Qt.ElideMiddle)
            lister.setFixedHeight(self._control_height * 3 + ui_scale.px(8))
            if field.get("hint"):
                lister.setToolTip(field["hint"])
            side = QVBoxLayout()
            ui_scale.set_margins(side, 0, 0, 0, 0)
            ui_scale.set_spacing(side, 4)
            add_files = QPushButton("Add files\u2026", self)
            add_folder = QPushButton("Add folder\u2026", self)
            remove = QPushButton("Remove", self)
            for button in (add_files, add_folder, remove):
                button.setFixedHeight(self._control_height)
                ui_scale.set_fixed(button, w=SIDE_BUTTON_WIDTH)
                side.addWidget(button)
            side.addStretch(1)
            add_files.clicked.connect(
                lambda _=False, w=lister: self._add_source_files(w))
            add_folder.clicked.connect(
                lambda _=False, w=lister: self._add_source_folder(w))
            remove.clicked.connect(
                lambda _=False, w=lister: self._remove_sources(w))
            controls = QHBoxLayout()
            ui_scale.set_margins(controls, 0, 0, 0, 0)
            ui_scale.set_spacing(controls, 6)
            controls.addWidget(lister, 1)
            controls.addLayout(side)
            right.addLayout(controls)
            self._entries[field["key"]] = {
                "kind": kind, "list": lister, "focus": lister,
                "widgets": [lister, add_files, add_folder, remove]}
        else:
            edit = QLineEdit(self)
            edit.setFixedHeight(self._control_height)
            edit.setPlaceholderText(field.get("placeholder") or "")
            if field.get("hint"):
                edit.setToolTip(field["hint"])
            controls = QHBoxLayout()
            ui_scale.set_margins(controls, 0, 0, 0, 0)
            ui_scale.set_spacing(controls, 6)
            controls.addWidget(edit, 1)
            if kind == "file":
                button = QPushButton("Browse\u2026", self)
                button.setFixedHeight(self._control_height)
                ui_scale.set_fixed(button, w=BROWSE_WIDTH)
                button.clicked.connect(
                    lambda _=False, e=edit, f=field: self._browse_file(e, f))
                controls.addWidget(button)
            elif kind in ("dir", "out"):
                button = QPushButton("Browse\u2026", self)
                button.setFixedHeight(self._control_height)
                ui_scale.set_fixed(button, w=BROWSE_WIDTH)
                button.clicked.connect(
                    lambda _=False, e=edit, f=field: self._browse_dir(e, f))
                controls.addWidget(button)
            elif kind == "source":
                file_btn = QPushButton("File\u2026", self)
                folder_btn = QPushButton("Folder\u2026", self)
                width = max(file_btn.sizeHint().width(),
                            folder_btn.sizeHint().width())
                for button in (file_btn, folder_btn):
                    button.setFixedHeight(self._control_height)
                    button.setFixedWidth(width)
                    controls.addWidget(button)
                file_btn.clicked.connect(
                    lambda _=False, e=edit: self._browse_source_file(e))
                folder_btn.clicked.connect(
                    lambda _=False, e=edit: self._browse_source_dir(e))
            right.addLayout(controls)
            widgets = [controls.itemAt(i).widget()
                       for i in range(controls.count())]
            self._entries[field["key"]] = {
                "kind": kind, "edit": edit, "focus": edit,
                "widgets": [w for w in widgets if w is not None]}

        hint = field.get("hint") or ""
        if hint:
            right.addWidget(self._hint_label(hint))
        label = self._field_label(field["label"])
        self._entries[field["key"]]["label"] = label
        row = QHBoxLayout()
        ui_scale.set_margins(row, 0, 0, 0, 0)
        ui_scale.set_spacing(row, 8)
        row.addWidget(label, 0, Qt.AlignTop)
        row.addLayout(right, 1)
        self._layout.addLayout(row)

    # field state

    def set_field_enabled(self, key, enabled):
        entry = self._entries.get(key)
        if entry is None:
            return
        for widget in entry.get("widgets", ()):
            widget.setEnabled(bool(enabled))

    def set_field_label(self, key, text):
        entry = self._entries.get(key)
        label = entry.get("label") if entry else None
        if label is not None:
            label.setText(text)

    # values

    def values(self):
        out = {}
        for key in self._order:
            entry = self._entries[key]
            kind = entry["kind"]
            if kind == "check":
                out[key] = entry["check"].isChecked()
            elif kind == "sources":
                lister = entry["list"]
                out[key] = [lister.item(i).data(Qt.UserRole)
                            for i in range(lister.count())]
            elif kind == "text":
                out[key] = entry["edit"].text().strip()
            else:
                out[key] = expand_path(entry["edit"].text().strip())
        return out

    def set_value(self, key, value):
        entry = self._entries.get(key)
        if entry is None:
            return
        kind = entry["kind"]
        if kind == "check":
            entry["check"].setChecked(bool(value))
        elif kind == "sources":
            lister = entry["list"]
            lister.clear()
            for item in value or []:
                self._append_source(lister, str(item))
        elif kind == "text":
            entry["edit"].setText(str(value or ""))
        else:
            entry["edit"].setText(redact_path(str(value or "")) if value else "")

    def focus_field(self, key):
        entry = self._entries.get(key)
        if entry is None:
            return
        entry["focus"].setFocus()
        edit = entry.get("edit")
        if edit is not None:
            edit.selectAll()

    # pickers

    def _browse_file(self, edit, field):
        start = _start_dir(edit.text()) or self._dialog.start_dir()
        path = _pick_file(self, field["label"], start,
                          field.get("filter") or "All files (*)")
        if path:
            edit.setText(redact_path(path))

    def _browse_dir(self, edit, field):
        start = _start_dir(edit.text()) or self._dialog.start_dir()
        path = dialogs.pick_directory(self, field["label"], start)
        if path:
            edit.setText(redact_path(path))

    def _browse_source_file(self, edit):
        start = _start_dir(edit.text()) or self._dialog.start_dir()
        path = _pick_file(self, "Mod archive", start, SOURCE_FILTER)
        if path:
            edit.setText(redact_path(path))

    def _browse_source_dir(self, edit):
        start = _start_dir(edit.text()) or self._dialog.start_dir()
        path = dialogs.pick_directory(self, "Mod folder", start)
        if path:
            edit.setText(redact_path(path))

    def _append_source(self, lister, path):
        norm = os.path.normcase(os.path.abspath(path))
        for index in range(lister.count()):
            other = lister.item(index).data(Qt.UserRole)
            if os.path.normcase(os.path.abspath(other)) == norm:
                return
        shown = redact_path(path)
        item = QListWidgetItem(shown)
        item.setData(Qt.UserRole, path)
        item.setToolTip(shown)
        lister.addItem(item)

    def _add_source_files(self, lister):
        start = self._dialog.start_dir()
        paths, _selected = QFileDialog.getOpenFileNames(
            self, "Add mod archives", start, SOURCE_FILTER)
        for path in paths:
            self._append_source(lister, path)

    def _add_source_folder(self, lister):
        folder = dialogs.pick_directory(
            self, "Add mod folder", self._dialog.start_dir())
        if folder:
            self._append_source(lister, folder)

    def _remove_sources(self, lister):
        for item in lister.selectedItems():
            lister.takeItem(lister.row(item))


class _ArcBarberWorker(Worker):
    # streams engine lines while the cut runs on a worker thread
    line = Signal(str)

    def __init__(self, mode, values):
        super().__init__(service.run, mode, values)
        self._mode = mode
        self._values = values

    def work(self):
        try:
            code, lines = service.run(self._mode, self._values,
                                      on_line=self.line.emit)
        except Exception as exc:
            self.fail(exc)
            return
        self.finished.emit({"code": code, "lines": lines,
                            "mode": self._mode, "values": self._values})


class ArcBarberDialog(QDialog):
    # arcBarber v2 window: pick a cut, fill the fields, run and read the log

    def __init__(self, parent=None, game_root="", mode="trim", sources=None):
        super().__init__(parent)
        self.setWindowTitle("arcBarber v2")
        self.setModal(True)
        self.resize(760, 736)

        self._game_root = game_root or ""
        self._running = False
        self._thread = None
        self._worker = None
        self._last_out = ""
        self._current_mode = ""

        probe_edit = QLineEdit()
        probe_button = QPushButton("Browse\u2026")
        self._control_height = max(probe_edit.sizeHint().height(),
                                   probe_button.sizeHint().height())
        probe_edit.deleteLater()
        probe_button.deleteLater()

        metrics = QFontMetrics(self.font())
        labels = [field["label"]
                  for spec in service.MODES for field in spec["fields"]
                  if field["kind"] != "check"]
        widest = max([metrics.horizontalAdvance(text) for text in labels] or [0])
        self._label_width = widest + 12

        root = QVBoxLayout(self)
        ui_scale.set_margins(root, 16, 14, 16, 12)
        ui_scale.set_spacing(root, 8)

        head = QHBoxLayout()
        ui_scale.set_spacing(head, 8)
        title = QLabel("arcBarber", self)
        font = title.font()
        font.setPointSizeF(ui_scale.pt(13))
        font.setBold(True)
        title.setFont(font)
        head.addWidget(title, 0, Qt.AlignVCenter)
        chip = QLabel("v2", self)
        chip.setObjectName("chip")
        chip.setProperty("kind", "muted")
        head.addWidget(chip, 0, Qt.AlignVCenter)
        head.addStretch(1)
        root.addLayout(head)

        blurb = QLabel(
            "Work with MT Framework .arc mods: fade one file into an arc, "
            "clip loose files, trim full mods, regrow partials or comb "
            "an old trimmed mod into the v2 layout.", self)
        blurb.setWordWrap(True)
        blurb.setStyleSheet(
            "color: %s; background: transparent;" % token("textMuted"))
        root.addWidget(blurb)

        mode_row = QHBoxLayout()
        ui_scale.set_spacing(mode_row, 6)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_buttons = {}
        for spec in service.MODES:
            button = QPushButton(spec["title"], self)
            button.setObjectName("viewBtn")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setFixedHeight(self._control_height)
            ui_scale.set_fixed(button, w=MODE_BUTTON_WIDTH)
            button.clicked.connect(
                lambda _=False, m=spec["id"]: self._select_mode(m))
            self.mode_group.addButton(button)
            self.mode_buttons[spec["id"]] = button
            mode_row.addWidget(button)
        mode_row.addStretch(1)
        root.addLayout(mode_row)

        self.blurb = QLabel("", self)
        self.blurb.setWordWrap(True)
        self.blurb.setStyleSheet(
            "color: %s; background: transparent;" % token("textMuted"))
        self.blurb.setMinimumHeight(
            QFontMetrics(self.blurb.font()).lineSpacing() * 2)
        root.addWidget(self.blurb)

        override_tip = (
            "Diff against a larger modpack's romfs tree instead of the game's "
            "own arcs. Only use this when the mod sits on top of that pack: "
            "the output then holds only differences from the pack.")
        override_row = QHBoxLayout()
        ui_scale.set_spacing(override_row, 8)
        self.override_check = QCheckBox(
            "Advanced: use a modpack as the base root", self)
        self.override_check.setCursor(Qt.PointingHandCursor)
        self.override_check.setToolTip(override_tip)
        self.override_edit = QLineEdit(self)
        self.override_edit.setFixedHeight(self._control_height)
        self.override_edit.setPlaceholderText("modpack romfs root")
        self.override_edit.setToolTip(override_tip)
        self.override_btn = QPushButton("Browse\u2026", self)
        self.override_btn.setFixedHeight(self._control_height)
        ui_scale.set_fixed(self.override_btn, w=BROWSE_WIDTH)
        self.override_btn.clicked.connect(self._browse_override)
        override_row.addWidget(self.override_check, 0, Qt.AlignVCenter)
        override_row.addWidget(self.override_edit, 1)
        override_row.addWidget(self.override_btn)
        root.addLayout(override_row)
        self.override_edit.hide()
        self.override_btn.hide()
        self.override_check.toggled.connect(self._on_override_toggled)
        self.override_edit.textChanged.connect(self._mirror_override)

        self.stack = QStackedWidget(self)
        self._forms = {}
        for spec in service.MODES:
            form = _ModeForm(spec, self, self._label_width,
                             self._control_height, self.stack)
            self._forms[spec["id"]] = form
            self.stack.addWidget(form)
        root.addWidget(self.stack, 0)

        self.log = QPlainTextEdit(self)
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("arcBarber output appears here.")
        self.log.setFont(ui_scale.make_font(size=9, mono=True))
        ui_scale.set_limits(self.log, min_h=130)
        root.addWidget(self.log, 1)

        self.bar = QProgressBar(self)
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.hide()
        root.addWidget(self.bar)

        self.status = QLabel("", self)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(
            QFontMetrics(self.status.font()).lineSpacing() + 2)
        self.status.setStyleSheet(
            "color: %s; background: transparent;" % token("textMuted"))
        root.addWidget(self.status)

        footer = QHBoxLayout()
        ui_scale.set_spacing(footer, 8)
        self.open_btn = QPushButton("Open output folder", self)
        self.open_btn.setFixedHeight(self._control_height)
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self._open_output)
        footer.addWidget(self.open_btn)
        footer.addStretch(1)
        self.close_btn = QPushButton("Close", self)
        self.close_btn.setFixedHeight(self._control_height)
        ui_scale.set_limits(self.close_btn, min_w=96)
        self.close_btn.clicked.connect(self.reject)
        footer.addWidget(self.close_btn)
        self.run_btn = QPushButton("Run", self)
        self.run_btn.setObjectName("primaryBtn")
        self.run_btn.setFixedHeight(self._control_height)
        ui_scale.set_limits(self.run_btn, min_w=110)
        self.run_btn.clicked.connect(self._run)
        footer.addWidget(self.run_btn)
        root.addLayout(footer)

        default_out = self._default_output()
        for form in self._forms.values():
            if form.has_field("game"):
                form.set_value("game", self._game_root)
            if form.has_field("out") and default_out:
                form.set_value("out", default_out)
            if form.has_field("mods") and sources:
                form.set_value("mods", sources)

        prefs = self._load_prefs()
        saved_root = expand_path(str(prefs.get("modpack_root") or ""))
        self.override_edit.blockSignals(True)
        self.override_edit.setText(redact_path(saved_root) if saved_root else "")
        self.override_edit.blockSignals(False)
        self.override_check.blockSignals(True)
        self.override_check.setChecked(bool(prefs.get("modpack_override")))
        self.override_check.blockSignals(False)

        if service.mode_spec(mode) is None:
            mode = service.MODES[0]["id"]
        self._select_mode(mode)
        self._on_override_toggled(self.override_check.isChecked())

        # Enter inside a field must not fire Close or Run by accident
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

    # helpers

    def start_dir(self):
        # where pickers open when a field is still empty
        if self._game_root and os.path.isdir(self._game_root):
            return self._game_root
        return ""

    def _default_output(self):
        root = self._game_root.rstrip("\\/")
        if not root:
            return ""
        return os.path.join(os.path.dirname(root), "arcBarber")

    def _load_prefs(self):
        try:
            prefs = read_config().get("arcbarber")
        except Exception:
            prefs = None
        return prefs if isinstance(prefs, dict) else {}

    def _save_prefs(self):
        root = service.clean_path(expand_path(self.override_edit.text()))
        try:
            config = read_config()
            config["arcbarber"] = {
                "modpack_override": bool(self.override_check.isChecked()),
                "modpack_root": redact_path(root) if root else "",
            }
            write_config(config)
        except Exception:
            pass

    def _on_override_toggled(self, checked):
        checked = bool(checked)
        self.override_edit.setVisible(checked)
        self.override_btn.setVisible(checked)
        if checked:
            self._mirror_override()
        else:
            for form in self._forms.values():
                if form.has_field("game"):
                    form.set_field_enabled("game", True)
                    form.set_field_label("game", "Game romfs root")
                    form.set_value("game", self._game_root)
        self._sync_override_enabled()

    def _mirror_override(self, *_):
        if not self.override_check.isChecked():
            return
        root = expand_path(self.override_edit.text().strip())
        for form in self._forms.values():
            if form.has_field("game"):
                form.set_field_enabled("game", False)
                form.set_field_label("game", "Base romfs root")
                form.set_value("game", root)

    def _sync_override_enabled(self):
        usable = (not self._running and self._current_mode != ""
                  and self._forms[self._current_mode].has_field("game"))
        checked = self.override_check.isChecked()
        self.override_check.setEnabled(usable)
        self.override_edit.setEnabled(usable and checked)
        self.override_btn.setEnabled(usable and checked)

    def _browse_override(self):
        start = _start_dir(self.override_edit.text()) or self.start_dir()
        folder = dialogs.pick_directory(
            self, "Select modpack romfs root", start)
        if folder:
            self.override_edit.setText(redact_path(folder))

    def _select_mode(self, mode):
        spec = service.mode_spec(mode)
        if spec is None or self._running:
            return
        self._current_mode = mode
        self.mode_buttons[mode].setChecked(True)
        self.stack.setCurrentWidget(self._forms[mode])
        self.blurb.setText(spec["blurb"])
        self._sync_override_enabled()

    def _set_status(self, text, kind="muted"):
        colours = {"muted": token("textMuted"),
                   "ok": Colors.RESOLVED_CONFLICT,
                   "error": Colors.CONFLICT}
        self.status.setText(text)
        self.status.setStyleSheet(
            "color: %s; background: transparent;" % colours.get(kind, colours["muted"]))

    def _set_running(self, running):
        self._running = bool(running)
        for button in self.mode_buttons.values():
            button.setEnabled(not running)
        self.stack.setEnabled(not running)
        self.run_btn.setEnabled(not running)
        self.run_btn.setText("Running\u2026" if running else "Run")
        self.close_btn.setEnabled(not running)
        self.bar.setVisible(bool(running))
        if running:
            self.open_btn.setEnabled(False)
        self._sync_override_enabled()

    # run

    def _run(self):
        if self._running:
            return
        mode = self._current_mode
        form = self._forms.get(mode)
        if form is None:
            return
        if form.has_field("game") and self.override_check.isChecked():
            override_root = service.clean_path(
                expand_path(self.override_edit.text()))
            if not override_root:
                self._set_status(
                    "Modpack romfs root is required when the override is on.",
                    "error")
                self.override_edit.setFocus()
                return
            if not os.path.isdir(override_root):
                self._set_status(
                    "Modpack romfs root: folder not found: %s" % override_root,
                    "error")
                self.override_edit.setFocus()
                return
        values = form.values()
        errors = service.validate(mode, values)
        if errors:
            field, message = next(iter(errors.items()))
            self._set_status(message, "error")
            form.focus_field(field)
            return
        self._last_out = ""
        self.open_btn.setEnabled(False)
        self.log.clear()
        spec = service.mode_spec(mode)
        self._set_running(True)
        self._set_status("Running %s\u2026" % spec["title"], "muted")
        worker = _ArcBarberWorker(mode, values)
        worker.line.connect(self._on_line)
        self._worker = worker
        self._thread, _worker = run_worker(
            self, worker, on_done=self._on_done, on_error=self._on_error)

    def _on_line(self, line):
        self.log.appendPlainText(line)

    def _on_done(self, result):
        self._set_running(False)
        self._thread = None
        self._worker = None
        result = result or {}
        code = result.get("code", 2)
        mode = result.get("mode") or ""
        values = result.get("values") or {}
        if code != 0:
            self._set_status("Stopped with errors \u2014 see the log above.", "error")
            return
        out = service.clean_path(values.get("out"))
        if mode == "comb" and not (out and os.path.isdir(out)):
            # folder sources are re-parted in place, out stays untouched
            dirs = [service.clean_path(item)
                    for item in values.get("mods") or []
                    if os.path.isdir(service.clean_path(item))]
            if len(dirs) == 1:
                out = dirs[0]
        self._last_out = out if out and os.path.isdir(out) else ""
        self.open_btn.setEnabled(bool(self._last_out))
        if self._last_out:
            self._set_status(
                "Done. Output is in %s" % redact_path(self._last_out), "ok")
        else:
            self._set_status("Done.", "ok")

    def _on_error(self, message):
        self._set_running(False)
        self._thread = None
        self._worker = None
        self._set_status("Stopped: %s" % message, "error")

    def _open_output(self):
        if self._last_out and os.path.isdir(self._last_out):
            open_in_file_explorer(self._last_out)

    def reject(self):
        if self._running:
            return
        self._save_prefs()
        super().reject()