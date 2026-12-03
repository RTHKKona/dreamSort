from concurrent.futures import ThreadPoolExecutor
from html import escape
from html.parser import HTMLParser

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QHBoxLayout, QLabel, QHeaderView, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton,
    QScrollArea, QSplitter, QTableWidget, QTableWidgetItem, QTextBrowser,
    QVBoxLayout, QWidget,
)

from ..gamebanana.client import GBError, MAX_PREVIEW_IMAGE_BYTES
from ..gamebanana.policy import check_profile
from ..gamebanana.updates import current_files
from ..workers import run_in_thread

PREVIEW_SIZE = QSize(104, 60)
PREVIEW_ROW_MARGIN = 6
PREVIEW_COLUMN_MARGIN = 8
DEFAULT_COLUMN_WIDTHS = (
    PREVIEW_SIZE.width() + PREVIEW_COLUMN_MARGIN,
    280,
    120,
    125,
)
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


class _GalleryThumbnail(QLabel):
    clicked = Signal()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class GameBananaCatalogDialog(QDialog):
    def __init__(self, parent, client):
        super().__init__(parent)
        self.client = client
        self._active_threads = []
        self._profile = None
        self._selected_mod_id = ""
        self._search_generation = 0
        self._gallery_images = {}
        self.selected_file_ids = []
        self.selected_downloads = []
        self._queue = []
        self.setWindowTitle("Download from GameBanana")
        self.setModal(True)
        self.resize(1120, 720)
        self.setMinimumSize(960, 620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        search_row = QHBoxLayout()
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("Search MHGU mods on GameBanana")
        self.search_edit.returnPressed.connect(self.search)
        search_row.addWidget(self.search_edit, 1)
        self.search_btn = QPushButton("Search", self)
        self.search_btn.clicked.connect(self.search)
        search_row.addWidget(self.search_btn)
        layout.addLayout(search_row)

        split = QSplitter(Qt.Horizontal, self)
        self.results = QTableWidget(0, 4, split)
        self.results.setHorizontalHeaderLabels(
            ("Preview", "Mod", "ID", "Updated"))
        self.results.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.results.setSelectionMode(QAbstractItemView.SingleSelection)
        self.results.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.results.verticalHeader().hide()
        self.results.setIconSize(PREVIEW_SIZE)
        self.results.verticalHeader().setDefaultSectionSize(
            PREVIEW_SIZE.height() + PREVIEW_ROW_MARGIN)
        self.results.verticalHeader().setMinimumSectionSize(
            PREVIEW_SIZE.height() + PREVIEW_ROW_MARGIN)
        header = self.results.horizontalHeader()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(80)
        for column, width in enumerate(DEFAULT_COLUMN_WIDTHS):
            header.setSectionResizeMode(
                column, QHeaderView.ResizeMode.Interactive)
            self.results.setColumnWidth(column, width)
        self.results.itemSelectionChanged.connect(self._selection_changed)
        split.addWidget(self.results)

        details = QWidget(split)
        detail_layout = QVBoxLayout(details)
        detail_layout.setContentsMargins(10, 4, 2, 4)
        self.title = QLabel("Select a mod to view its details.", details)
        self.title.setWordWrap(True)
        font = self.title.font()
        font.setBold(True)
        font.setPointSize(font.pointSize() + 1)
        self.title.setFont(font)
        detail_layout.addWidget(self.title)
        self.gallery = QWidget(details)
        self.gallery_layout = QHBoxLayout(self.gallery)
        self.gallery_layout.setContentsMargins(2, 2, 2, 2)
        self.gallery_layout.setSpacing(8)
        self.gallery_scroll = QScrollArea(details)
        self.gallery_scroll.setWidgetResizable(True)
        self.gallery_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAsNeeded)
        self.gallery_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff)
        self.gallery_scroll.setFixedHeight(112)
        self.gallery_scroll.setWidget(self.gallery)
        detail_layout.addWidget(self.gallery_scroll)
        self.gallery_hint = QLabel(
            "Select a mod to view its images.", details)
        detail_layout.addWidget(self.gallery_hint)
        self.description = QTextBrowser(details)
        self.description.setOpenLinks(False)
        self.description.setOpenExternalLinks(False)
        self.description.setMaximumHeight(240)
        detail_layout.addWidget(self.description, 1)
        self.file_hint = QLabel("Available downloads", details)
        detail_layout.addWidget(self.file_hint)
        self.files = QListWidget(details)
        self.files.setSelectionMode(QAbstractItemView.NoSelection)
        self.files.itemChanged.connect(self._update_download_state)
        detail_layout.addWidget(self.files, 2)
        split.addWidget(details)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([660, 430])
        layout.addWidget(split, 1)

        self.status = QLabel("", self)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        buttons = QHBoxLayout()
        self.queue_label = QLabel("", self)
        buttons.addWidget(self.queue_label)
        buttons.addStretch(1)
        self.queue_btn = QPushButton("Add to queue", self)
        self.queue_btn.setEnabled(False)
        self.queue_btn.clicked.connect(self._add_to_queue)
        buttons.addWidget(self.queue_btn)
        self.download_btn = QPushButton("Download selected files", self)
        self.download_btn.setEnabled(False)
        self.download_btn.clicked.connect(self._accept_selection)
        buttons.addWidget(self.download_btn)
        close = QPushButton("Close", self)
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        layout.addLayout(buttons)

    def search(self):
        query = self.search_edit.text().strip()
        self._search_generation += 1
        self.search_btn.setEnabled(False)
        self.status.setText("Searching GameBanana…")
        self.results.setRowCount(0)
        self._profile = None
        self._selected_mod_id = ""
        self.files.clear()
        self._update_download_state()
        self._clear_gallery("Select a mod to view its images.")
        run_in_thread(self, self.client.search_mods, query,
                      on_done=self._show_results,
                      on_error=self._show_error)

    def _show_results(self, items):
        self.search_btn.setEnabled(True)
        self._search_generation += 1
        generation = self._search_generation
        self.results.setSortingEnabled(False)
        self.results.setRowCount(len(items))
        preview_urls = {}
        for row, item in enumerate(items):
            mod_id = str(item.get("mod_id") or "")
            preview_url = str(item.get("preview_image_url") or "")
            preview = QTableWidgetItem(
                "Loading…" if preview_url else "—")
            preview.setData(Qt.UserRole, mod_id)
            self.results.setItem(row, 0, preview)
            title = QTableWidgetItem(item.get("name") or "")
            title.setData(Qt.UserRole, mod_id)
            self.results.setItem(row, 1, title)
            self.results.setItem(row, 2, QTableWidgetItem(mod_id))
            self.results.setItem(
                row, 3, QTableWidgetItem(item.get("updated_at", "")))
            if mod_id and preview_url:
                preview_urls[mod_id] = preview_url
        self.results.resizeRowsToContents()
        for row in range(self.results.rowCount()):
            self.results.setRowHeight(
                row, PREVIEW_SIZE.height() + PREVIEW_ROW_MARGIN)
        self.results.setSortingEnabled(True)
        self.status.setText("%d result(s)." % len(items))
        if preview_urls:
            run_in_thread(
                self, self._download_previews, preview_urls,
                on_done=lambda result, request_generation=generation:
                self._show_search_images(result, request_generation),
                on_error=self._show_error)
        if items:
            self.results.selectRow(0)

    def _selection_changed(self, *_args):
        rows = self.results.selectionModel().selectedRows()
        if not rows:
            return
        mod_id = self.results.item(rows[0].row(), 0).data(Qt.UserRole)
        if not mod_id:
            return
        self._selected_mod_id = str(mod_id)
        self.files.clear()
        self._profile = None
        self._update_download_state()
        self._clear_gallery("Loading images…")
        self.title.setText("Loading mod details…")
        self.description.clear()
        run_in_thread(self, self.client.fetch_profile, self._selected_mod_id,
                      on_done=lambda profile, selected_id=self._selected_mod_id:
                      self._show_profile(profile, selected_id),
                      on_error=self._show_error)

    def _show_profile(self, profile, selected_id):
        if selected_id != self._selected_mod_id:
            return
        self._profile = profile
        self.title.setText("%s  ·  GameBanana ID %s"
                           % (profile.get("name") or "Unknown mod",
                              profile.get("mod_id") or ""))
        description_html = (
            profile.get("text") or profile.get("description") or
            "No description provided.")
        self.description.setHtml(_safe_html(description_html))
        image_urls = profile.get("screenshot_urls") or []
        if image_urls:
            run_in_thread(
                self, self._download_images,
                {"image-%d" % index: url
                 for index, url in enumerate(image_urls)},
                on_done=lambda result, selected_id=selected_id:
                self._show_gallery(result, selected_id),
                on_error=lambda message, selected_id=selected_id:
                self._show_gallery_error(message, selected_id))
        else:
            self._clear_gallery("No images available.")
        reason = check_profile(profile)
        if reason:
            self.file_hint.setText(reason)
            self.status.setText(reason)
            return

        usable = current_files(profile)
        self.file_hint.setText("Select one or more files to install:")
        for index, file in enumerate(usable):
            size = self._format_size(file.get("size"))
            label = file.get("name") or ("File %s" % file.get("id", ""))
            if size:
                label += "  ·  " + size
            item = QListWidgetItem(label, self.files)
            item.setData(Qt.UserRole, str(file.get("id") or ""))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if index == 0 else Qt.Unchecked)
        if not usable:
            self.file_hint.setText("No supported archive files are available.")
        self.status.setText("")
        self._update_download_state()

    def _checked_files(self):
        if self._profile is None:
            return []
        mod_id = self._selected_mod_id
        name = self._profile.get("name") or mod_id
        return [(mod_id, self.files.item(i).data(Qt.UserRole), name)
                for i in range(self.files.count())
                if self.files.item(i).checkState() == Qt.Checked]

    def _update_download_state(self, *_args):
        has_checked = bool(self._checked_files())
        self.queue_btn.setEnabled(has_checked)
        self.download_btn.setEnabled(has_checked or bool(self._queue))
        count = len(self._queue)
        self.queue_label.setText(
            "Queue: %d file%s" % (count, "" if count == 1 else "s")
            if count else "")
        self.queue_label.setToolTip("\n".join(
            "%s (file %s)" % (name, file_id)
            for _mod, file_id, name in self._queue))

    def _add_to_queue(self):
        queued = {(mod_id, file_id) for mod_id, file_id, _name in self._queue}
        added = 0
        for entry in self._checked_files():
            if entry[:2] not in queued:
                self._queue.append(entry)
                queued.add(entry[:2])
                added += 1
        for index in range(self.files.count()):
            self.files.item(index).setCheckState(Qt.Unchecked)
        self.status.setText(
            "%d file(s) added to the queue." % added if added
            else "Those files are already in the queue.")
        self._update_download_state()

    def _accept_selection(self):
        # the queue plus whatever is still checked on the current mod
        downloads = list(self._queue)
        queued = {(mod_id, file_id) for mod_id, file_id, _name in downloads}
        for entry in self._checked_files():
            if entry[:2] not in queued:
                downloads.append(entry)
        if not downloads:
            return
        self.selected_downloads = [
            (mod_id, file_id) for mod_id, file_id, _name in downloads]
        self.selected_file_ids = [file_id for _mod, file_id in
                                  self.selected_downloads]
        self.accept()

    @property
    def selected_mod_id(self):
        return self._selected_mod_id

    def _show_error(self, message):
        self.search_btn.setEnabled(True)
        self.status.setText(str(message))

    def _download_images(self, images):
        def download(entry):
            key, url = entry
            try:
                return key, self.client.fetch_image(url), ""
            except GBError as exc:
                return key, None, str(exc)

        with ThreadPoolExecutor(max_workers=4) as pool:
            downloaded = list(pool.map(download, images.items()))
        return {
            "images": {key: data for key, data, error in downloaded if data},
            "errors": [(key, error) for key, _data, error in downloaded
                       if error],
        }

    def _download_previews(self, images):
        def download(entry):
            key, url = entry
            try:
                data = self.client.fetch_image(
                    url, max_bytes=MAX_PREVIEW_IMAGE_BYTES)
                image = self._image_from_bytes(data, PREVIEW_SIZE)
                return key, image, ""
            except (GBError, ValueError) as exc:
                return key, None, str(exc)

        with ThreadPoolExecutor(max_workers=4) as pool:
            downloaded = list(pool.map(download, images.items()))
        return {
            "images": {key: image for key, image, error in downloaded
                       if image is not None},
            "errors": [(key, error) for key, _image, error in downloaded
                       if error],
        }

    def _show_search_images(self, result, generation):
        if generation != self._search_generation:
            return
        errors = list(result["errors"])
        for mod_id, image in result["images"].items():
            row = self._find_result_row(mod_id)
            if row is None:
                continue
            pixmap = QPixmap.fromImage(image)
            preview = self.results.item(row, 0)
            preview.setText("")
            preview.setIcon(QIcon(pixmap))
            preview.setToolTip("Click the mod to view its image gallery.")
            self.results.setRowHeight(
                row, PREVIEW_SIZE.height() + PREVIEW_ROW_MARGIN)
        if errors:
            self.status.setText(
                "%d preview image(s) could not be loaded." % len(errors))

    def _find_result_row(self, mod_id):
        for row in range(self.results.rowCount()):
            item = self.results.item(row, 1)
            if item is not None and item.data(Qt.UserRole) == mod_id:
                return row
        return None

    def _show_gallery(self, result, selected_id):
        if selected_id != self._selected_mod_id:
            return
        self._clear_gallery("")
        errors = list(result["errors"])
        self._gallery_images = result["images"]
        added = 0
        for image_key, data in self._gallery_images.items():
            try:
                pixmap = self._pixmap_from_bytes(data, QSize(144, 80))
            except ValueError as exc:
                errors.append((image_key, str(exc)))
                continue
            thumbnail = _GalleryThumbnail(self.gallery)
            thumbnail.setPixmap(pixmap)
            thumbnail.setFixedSize(148, 88)
            thumbnail.setAlignment(Qt.AlignCenter)
            thumbnail.setCursor(Qt.PointingHandCursor)
            thumbnail.setToolTip("Click to view the full-size image.")
            thumbnail.clicked.connect(
                lambda key=image_key: self._show_full_image(key, selected_id))
            self.gallery_layout.addWidget(thumbnail)
            added += 1
        self.gallery_layout.addStretch(1)
        if not added:
            self.gallery_hint.setText("No images available.")
        else:
            self.gallery_hint.setText(
                "Click an image to view it larger.")
        if errors:
            self.status.setText(
                "%d gallery image(s) could not be loaded." % len(errors))

    def _show_gallery_error(self, message, selected_id):
        if selected_id != self._selected_mod_id:
            return
        self._clear_gallery("Images could not be loaded.")
        self.status.setText(str(message))

    def _clear_gallery(self, hint):
        while self.gallery_layout.count():
            item = self.gallery_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._gallery_images = {}
        self.gallery_hint.setText(hint)

    def _show_full_image(self, image_key, selected_id):
        if selected_id != self._selected_mod_id:
            return
        data = self._gallery_images.get(image_key)
        if not data:
            return
        try:
            pixmap = self._pixmap_from_bytes(data, QSize(1020, 660))
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(self.title.text())
        dialog.resize(1100, 760)
        layout = QVBoxLayout(dialog)
        image = QLabel(dialog)
        image.setAlignment(Qt.AlignCenter)
        image.setPixmap(pixmap)
        layout.addWidget(image, 1)
        close = QPushButton("Close", dialog)
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignRight)
        dialog.exec()

    @staticmethod
    def _pixmap_from_bytes(data, max_size):
        return QPixmap.fromImage(
            GameBananaCatalogDialog._image_from_bytes(data, max_size))

    @staticmethod
    def _image_from_bytes(data, max_size):
        buffer = QBuffer()
        buffer.setData(QByteArray(data))
        if not buffer.open(QIODevice.ReadOnly):
            raise ValueError("The image could not be opened.")
        reader = QImageReader(buffer)
        reader.setAutoTransform(True)
        image_size = reader.size()
        if image_size.isValid():
            reader.setScaledSize(image_size.scaled(
                max_size, Qt.KeepAspectRatio))
        image = reader.read()
        if image.isNull():
            raise ValueError(reader.errorString() or
                             "The image format is invalid.")
        return image

    def closeEvent(self, event):
        if any(thread.isRunning() for thread, _worker in self._active_threads):
            self.status.setText("Waiting for the GameBanana request to finish…")
            event.ignore()
            return
        super().closeEvent(event)

    @staticmethod
    def _format_size(value):
        try:
            size = int(value or 0)
        except (TypeError, ValueError):
            return ""
        if size <= 0:
            return ""
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024 or unit == "GB":
                return "%.1f %s" % (size, unit)
            size /= 1024
        return ""


class GameBananaPackageDialog(QDialog):
    def __init__(self, profile, groups, parent=None):
        super().__init__(parent)
        self.groups = groups
        self.selected_groups = []
        self.generate_manifest = True
        self.setWindowTitle("Select GameBanana content")
        self.setModal(True)
        self.resize(460, 320)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Choose the content folders to install from %s:"
            % (profile.get("name") or "this mod"), self))
        self.group_list = QListWidget(self)
        self.group_checks = []
        self.group_types = []
        for group in groups:
            item = QListWidgetItem(self.group_list)
            row = QWidget(self.group_list)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(6, 2, 6, 2)
            check = QCheckBox(group.get("name") or "Mod principal", row)
            check.setChecked(group.get("default_enabled", True))
            kind = group.get("install_kind", "unknown")
            check.setText("%s [%s]" % (
                group.get("name") or "Mod principal",
                {"mod": "Mod", "module": "Recomp Module",
                 "unknown": "Type unknown"}.get(kind, kind)))
            row_layout.addWidget(check, 1)
            type_picker = None
            if kind == "unknown":
                type_picker = QComboBox(row)
                type_picker.addItem("Choose type", "")
                type_picker.addItem("Mod", "mod")
                type_picker.addItem("Recomp Module", "module")
                type_picker.setMinimumWidth(150)
                row_layout.addWidget(type_picker)
            self.group_list.setItemWidget(item, row)
            item.setSizeHint(row.sizeHint())
            self.group_checks.append(check)
            self.group_types.append(type_picker)
        layout.addWidget(self.group_list, 1)
        needs_manifest_choice = any(
            group.get("install_kind") != "module"
            and not group.get("has_manifest", False)
            for group in groups)
        self.generate_manifest_check = None
        if needs_manifest_choice:
            self.generate_manifest_check = QCheckBox(
                "Generate manifest.json if the selected mod has no manifest",
                self)
            self.generate_manifest_check.setChecked(True)
            self.generate_manifest_check.setToolTip(
                "Uses the GameBanana name, author, version and page link. "
                "An existing manifest is never replaced.")
            layout.addWidget(self.generate_manifest_check)
        self.status = QLabel("", self)
        layout.addWidget(self.status)
        layout.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self._accept_selection)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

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
        if self.selected_groups:
            self.accept()
        else:
            self.status.setText("Select at least one content folder.")
