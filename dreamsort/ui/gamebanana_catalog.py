from concurrent.futures import ThreadPoolExecutor, as_completed
from html import escape
from html.parser import HTMLParser

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSize, Qt, Signal, QUrl
from PySide6.QtGui import (
    QDesktopServices, QGuiApplication, QIcon, QImage, QImageReader, QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QHBoxLayout, QLabel, QHeaderView, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton,
    QScrollArea, QSplitter, QTableWidget, QTableWidgetItem, QTextBrowser,
    QVBoxLayout, QWidget,
)

from ..gamebanana.client import GBError, MAX_IMAGE_BYTES, MAX_PREVIEW_IMAGE_BYTES
from ..gamebanana.policy import check_profile, strip_marker
from ..gamebanana.updates import current_files
from ..workers import run_in_thread, run_worker
from ..workers.thread_worker import Worker

PREVIEW_SIZE = QSize(104, 60)
PREVIEW_ROW_MARGIN = 6
PREVIEW_COLUMN_MARGIN = 8
RESULTS_PER_PAGE = 20
DEFAULT_COLUMN_WIDTHS = (
    PREVIEW_SIZE.width() + PREVIEW_COLUMN_MARGIN,
    230,
    92,
    100,
    105,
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


class _ImageWorker(Worker):
    def __init__(self, client, keys):
        super().__init__(None)
        self.client = client
        self.keys = keys

    def work(self):
        def download(key):
            url, limit = key
            try:
                data = self.client.fetch_image(url, max_bytes=limit)
                GameBananaCatalogDialog._image_from_bytes(data, PREVIEW_SIZE)
                return key, data, ""
            except (GBError, ValueError) as exc:
                return key, None, str(exc)
        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = [pool.submit(download, key) for key in self.keys]
                for future in as_completed(futures):
                    self.progress.emit(future.result())
        except Exception as exc:
            self.fail(exc)
            return
        self.finished.emit(None)


class _GalleryThumbnail(QLabel):
    clicked = Signal()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class GameBananaCatalogDialog(QDialog):
    add_requested = Signal(str, list)  # mod id, file ids

    def __init__(self, parent, client):
        super().__init__(parent)
        self.client = client
        self._active_threads = []
        self._profile = None
        self._selected_mod_id = ""
        self._search_generation = 0
        self._gallery_images = {}
        self._gallery_urls = {}
        self._preview_urls = {}
        self._image_cache = {}
        self._image_pending = set()
        self._size_cache = {}
        self._all_categories = set()
        self._items = []
        self._filtered_items = []
        self._page = 0
        self._restricted = False
        self._queued_count = 0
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

        filters = QHBoxLayout()
        filters.addWidget(QLabel("Category:", self))
        self.category = QComboBox(self)
        self.category.addItem("All categories")
        self.category.currentIndexChanged.connect(self._apply_filters)
        filters.addWidget(self.category)
        filters.addWidget(QLabel("Order by:", self))
        self.sort = QComboBox(self)
        self.sort.addItems(["Recently updated", "Newest", "A–Z", "Z–A",
                            "File size"])
        self.sort.currentIndexChanged.connect(self._apply_filters)
        filters.addWidget(self.sort)
        self.blur_nsfw = QCheckBox("Blur sensitive images", self)
        self.blur_nsfw.setChecked(True)
        self.blur_nsfw.toggled.connect(self._refresh_images)
        filters.addWidget(self.blur_nsfw)
        filters.addStretch(1)
        layout.addLayout(filters)

        split = QSplitter(Qt.Horizontal, self)
        self.results = QTableWidget(0, 5, split)
        self.results.setHorizontalHeaderLabels(
            ("Preview", "Mod", "File size", "Category", "Updated"))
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
        self.title = _GalleryThumbnail("Select a mod to view its details.", details)
        self.title.setTextFormat(Qt.PlainText)
        self.title.setWordWrap(True)
        font = self.title.font()
        font.setBold(True)
        font.setPointSize(font.pointSize() + 1)
        self.title.setFont(font)
        self.title.clicked.connect(self._open_mod_link)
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

        pages = QHBoxLayout()
        self.previous_btn = QPushButton("Previous", self)
        self.previous_btn.clicked.connect(lambda: self._change_page(-1))
        pages.addWidget(self.previous_btn)
        self.page_label = QLabel("Page 1 of 1", self)
        pages.addWidget(self.page_label)
        self.next_btn = QPushButton("Next", self)
        self.next_btn.clicked.connect(lambda: self._change_page(1))
        pages.addWidget(self.next_btn)
        pages.addStretch(1)
        layout.addLayout(pages)
        self.previous_btn.setEnabled(False)
        self.next_btn.setEnabled(False)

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
        self.download_btn = QPushButton("Start download queue", self)
        self.download_btn.setEnabled(False)
        self.download_btn.clicked.connect(self.accept)
        buttons.addWidget(self.download_btn)
        close = QPushButton("Close", self)
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        layout.addLayout(buttons)

    def search(self):
        if not self.search_btn.isEnabled():
            return
        self._search_generation += 1
        self.search_btn.setEnabled(False)
        self.category.setEnabled(False)
        self.sort.setEnabled(False)
        self.blur_nsfw.setEnabled(False)
        self.previous_btn.setEnabled(False)
        self.next_btn.setEnabled(False)
        self.status.setText("Searching GameBanana…")
        self.results.setRowCount(0)
        self._profile = None
        self._selected_mod_id = ""
        self.files.clear()
        self._update_download_state()
        self._clear_gallery("Select a mod to view its images.")
        self._gallery_urls = {}
        run_in_thread(self, self.client.search_mods, "",
                      on_done=self._show_results,
                      on_error=self._show_error)

    def _show_results(self, items):
        self.search_btn.setEnabled(True)
        self.category.setEnabled(True)
        self.sort.setEnabled(True)
        self.blur_nsfw.setEnabled(True)
        self._items = items
        self._all_categories.update(item.get("category") for item in items
                                    if item.get("category"))
        selected_category = self.category.currentText()
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem("All categories")
        self.category.addItems(sorted(self._all_categories, key=str.casefold))
        self.category.setCurrentText(selected_category)
        self.category.blockSignals(False)
        self._apply_filters()

    def _apply_filters(self, *_args):
        category = self.category.currentText()
        query = self.search_edit.text().strip().casefold()
        self._filtered_items = [item for item in self._items
                                if (category == "All categories"
                                    or item.get("category") == category)
                                and (not query or query in item.get(
                                    "searchable", item.get("name", "")).casefold())]
        if self.sort.currentText() == "Newest":
            self._filtered_items.sort(
                key=lambda item: item.get("created_at") or 0,
                reverse=True)
        elif self.sort.currentText() in ("A–Z", "Z–A"):
            self._filtered_items.sort(
                key=lambda item: item.get("name", "").casefold(),
                reverse=self.sort.currentText() == "Z–A")
        elif self.sort.currentText() == "File size":
            missing = [str(item["mod_id"]) for item in self._filtered_items
                       if str(item["mod_id"]) not in self._size_cache]
            if missing:
                self.search_btn.setEnabled(False)
                self.category.setEnabled(False)
                self.sort.setEnabled(False)
                self.status.setText("Loading file sizes for sorting…")
                run_in_thread(self, self._load_sizes, missing,
                              on_done=self._finish_size_sort,
                              on_error=self._show_error)
                return
            self._filtered_items.sort(
                key=lambda item: self._size_cache[str(item["mod_id"])][0],
                reverse=True)
        else:
            self._filtered_items.sort(
                key=lambda item: item.get("modified_at") or 0, reverse=True)
        self._page = 0
        self._render_page()

    def _finish_size_sort(self, sizes):
        self._show_sizes(sizes, self._search_generation)
        self.search_btn.setEnabled(True)
        self.category.setEnabled(True)
        self.sort.setEnabled(True)
        self._apply_filters()

    def _change_page(self, delta):
        self._page += delta
        self._render_page()

    def _render_page(self):
        count = len(self._filtered_items)
        pages = max(1, (count + RESULTS_PER_PAGE - 1) // RESULTS_PER_PAGE)
        self._page = max(0, min(self._page, pages - 1))
        self.previous_btn.setEnabled(self._page > 0)
        self.next_btn.setEnabled(self._page + 1 < pages)
        self.page_label.setText("Page %d of %d" % (self._page + 1, pages))
        items = self._filtered_items[
            self._page * RESULTS_PER_PAGE:(self._page + 1) * RESULTS_PER_PAGE]
        self._search_generation += 1
        generation = self._search_generation
        self._selected_mod_id = ""
        self._profile = None
        self.files.clear()
        self._update_download_state()
        self._clear_gallery("Select a mod to view its images.")
        self._gallery_urls = {}
        self.title.setText("Select a mod to view its details.")
        font = self.title.font()
        font.setUnderline(False)
        self.title.setFont(font)
        self.title.unsetCursor()
        self.title.setToolTip("")
        self.description.clear()
        self.results.setSortingEnabled(False)
        self.results.setRowCount(len(items))
        self._preview_urls = {}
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
            cached = self._size_cache.get(mod_id)
            self.results.setItem(row, 2, QTableWidgetItem(
                (self._format_size(cached[0]) or "Unknown")
                if cached else "Loading…"))
            if cached:
                self.results.item(row, 2).setToolTip(
                    cached[1] or "Total size of available current-version files")
            category = QTableWidgetItem(item.get("category") or "—")
            category.setToolTip(str(item.get("category") or ""))
            self.results.setItem(row, 3, category)
            self.results.setItem(
                row, 4, QTableWidgetItem(item.get("updated_at", "")))
            if mod_id and preview_url:
                self._preview_urls[mod_id] = preview_url
        self.results.resizeRowsToContents()
        for row in range(self.results.rowCount()):
            self.results.setRowHeight(
                row, PREVIEW_SIZE.height() + PREVIEW_ROW_MARGIN)
        self.status.setText("%d result(s)." % count)
        missing_sizes = [str(item["mod_id"]) for item in items
                         if str(item["mod_id"]) not in self._size_cache]
        if missing_sizes:
            run_in_thread(self, self._load_sizes,
                          missing_sizes,
                          on_done=lambda result, request_generation=generation:
                          self._show_sizes(result, request_generation),
                          on_error=lambda message, request_generation=generation:
                          self._show_result_error(message, request_generation))
        self._request_images(self._preview_urls.values(), MAX_PREVIEW_IMAGE_BYTES)
        self._refresh_images()
        if items:
            self.results.selectRow(0)

    def _open_mod_link(self):
        if self._profile and self._selected_mod_id.isdigit():
            QDesktopServices.openUrl(QUrl(
                "https://gamebanana.com/mods/%s" % self._selected_mod_id))

    def _load_sizes(self, mod_ids):
        def load(mod_id):
            try:
                files = current_files(self.client.fetch_profile(mod_id))
                sizes = [int(file.get("size") or 0) for file in files]
                return mod_id, sum(sizes) if sizes and all(sizes) else 0, ""
            except (GBError, TypeError, ValueError) as exc:
                return mod_id, 0, str(exc)
        with ThreadPoolExecutor(max_workers=4) as pool:
            return list(pool.map(load, mod_ids))

    def _show_sizes(self, sizes, generation):
        for mod_id, size, error in sizes:
            self._size_cache[mod_id] = (size, error)
        if generation != self._search_generation:
            return
        errors = 0
        for mod_id, size, error in sizes:
            row = self._find_result_row(mod_id)
            if row is not None:
                self.results.item(row, 2).setText(
                    self._format_size(size) or "Unknown")
                self.results.item(row, 2).setToolTip(
                    error or "Total size of available current-version files")
            errors += bool(error)
        if errors:
            self.status.setText("%d file size(s) could not be loaded." % errors)

    def _selection_changed(self, *_args):
        rows = self.results.selectionModel().selectedRows()
        if not rows:
            return
        mod_id = self.results.item(rows[0].row(), 0).data(Qt.UserRole)
        if not mod_id:
            return
        self._selected_mod_id = str(mod_id)
        self._restricted = next(
            (item.get("restricted", True) for item in self._filtered_items
             if str(item.get("mod_id")) == self._selected_mod_id), True)
        self.files.clear()
        self._profile = None
        self._update_download_state()
        self._clear_gallery("Loading images…")
        self._gallery_urls = {}
        self.title.setText("Loading mod details…")
        font = self.title.font()
        font.setUnderline(False)
        self.title.setFont(font)
        self.title.unsetCursor()
        self.title.setToolTip("")
        self.description.clear()
        run_in_thread(self, self.client.fetch_profile, self._selected_mod_id,
                      on_done=lambda profile, selected_id=self._selected_mod_id:
                      self._show_profile(profile, selected_id),
                      on_error=lambda message, request_generation=self._search_generation:
                      self._show_result_error(message, request_generation))

    def _show_profile(self, profile, selected_id):
        if selected_id != self._selected_mod_id:
            return
        self._profile = profile
        self._restricted = self._restricted or profile.get("restricted", True)
        self.title.setText(profile.get("name") or "Unknown mod")
        font = self.title.font()
        font.setUnderline(True)
        self.title.setFont(font)
        self.title.setCursor(Qt.PointingHandCursor)
        self.title.setToolTip("Open on GameBanana")
        description_html = (
            profile.get("text") or profile.get("description") or
            "No description provided.")
        self.description.setHtml(_safe_html(strip_marker(description_html)))
        image_urls = profile.get("screenshot_urls") or []
        if image_urls:
            self._gallery_urls = {"image-%d" % index: url
                                  for index, url in enumerate(image_urls)}
            self._request_images(image_urls, MAX_IMAGE_BYTES)
            self._refresh_images()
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
            label = file.get("name") or "Unnamed file"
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

    def _checked_file_ids(self):
        if self._profile is None:
            return []
        return [self.files.item(i).data(Qt.UserRole)
                for i in range(self.files.count())
                if self.files.item(i).checkState() == Qt.Checked]

    def _update_download_state(self, *_args):
        self.queue_btn.setEnabled(bool(self._checked_file_ids()))
        self.download_btn.setEnabled(self._queued_count > 0)

    def set_queued_count(self, count):
        # files waiting in the app's downloads queue, fed by the main window
        self._queued_count = count
        self.queue_label.setText(
            "Waiting in downloads queue: %d" % count if count else "")
        self._update_download_state()

    def _add_to_queue(self):
        file_ids = self._checked_file_ids()
        if not file_ids:
            return
        for index in range(self.files.count()):
            self.files.item(index).setCheckState(Qt.Unchecked)
        self.add_requested.emit(self._selected_mod_id, file_ids)

    def _show_error(self, message):
        self.search_btn.setEnabled(True)
        self.category.setEnabled(True)
        self.sort.setEnabled(True)
        self.blur_nsfw.setEnabled(True)
        self.status.setText(str(message))

    def _show_result_error(self, message, generation):
        if generation == self._search_generation:
            self.status.setText(str(message))

    def _request_images(self, urls, limit):
        keys = {(url, limit) for url in urls if url}
        keys -= self._image_cache.keys()
        keys -= self._image_pending
        if not keys:
            return
        self._image_pending.update(keys)
        worker = _ImageWorker(self.client, keys)
        def failed(message):
            self._image_pending.difference_update(keys)
            self.status.setText(str(message))
        run_worker(self, worker, on_progress=self._image_loaded,
                   on_error=failed)

    def _image_loaded(self, result):
        key, data, error = result
        self._image_pending.discard(key)
        self._image_cache[key] = (data, error)
        self._refresh_images()
        if error and (key[0] in self._preview_urls.values()
                      or key[0] in self._gallery_urls.values()):
            self.status.setText("An image could not be loaded: %s" % error)

    def _show_search_images(self, result, generation):
        if generation != self._search_generation:
            return
        errors = list(result["errors"])
        for mod_id, image in result["images"].items():
            row = self._find_result_row(mod_id)
            if row is None:
                continue
            pixmap = QPixmap.fromImage(image)
            restricted = next(
                (item.get("restricted", True) for item in self._filtered_items
                 if str(item.get("mod_id")) == mod_id), True)
            if restricted and self.blur_nsfw.isChecked():
                pixmap = self._blur_pixmap(pixmap)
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
            if self._restricted and self.blur_nsfw.isChecked():
                pixmap = self._blur_pixmap(pixmap)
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
        if self._restricted and self.blur_nsfw.isChecked():
            self.status.setText("Disable sensitive image blur to view this image.")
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

    def _refresh_images(self, *_args):
        previews = {}
        for mod_id, url in self._preview_urls.items():
            data, _error = self._image_cache.get(
                (url, MAX_PREVIEW_IMAGE_BYTES), (None, ""))
            if data:
                previews[mod_id] = self._image_from_bytes(data, PREVIEW_SIZE)
        self._show_search_images({"images": previews, "errors": []},
                                 self._search_generation)
        if self._gallery_urls:
            images = {key: self._image_cache[(url, MAX_IMAGE_BYTES)][0]
                      for key, url in self._gallery_urls.items()
                      if (url, MAX_IMAGE_BYTES) in self._image_cache
                      and self._image_cache[(url, MAX_IMAGE_BYTES)][0]}
            if images:
                self._show_gallery({"images": images, "errors": []},
                                   self._selected_mod_id)
            elif all((url, MAX_IMAGE_BYTES) in self._image_cache
                     for url in self._gallery_urls.values()):
                self._clear_gallery("Images could not be loaded.")

    @staticmethod
    def _blur_pixmap(pixmap):
        return pixmap.scaled(5, 3, Qt.IgnoreAspectRatio,
                             Qt.SmoothTransformation).scaled(
                                 pixmap.size(), Qt.IgnoreAspectRatio,
                                 Qt.SmoothTransformation)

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

    def dispose(self):
        # Close/reject never reach closeEvent, and deleting the dialog while a
        # request is in flight destroys its QThread children mid-run (abort).
        # Ignore late results and delete once every thread has finished.
        self._search_generation += 1
        self._selected_mod_id = ""
        self.hide()
        if not self._active_threads:
            self.deleteLater()
            return
        for thread, _worker in list(self._active_threads):
            thread.finished.connect(self._delete_when_idle)

    def _delete_when_idle(self):
        if not self._active_threads:
            self.deleteLater()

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
    def __init__(self, profile, groups, parent=None, single_selection=False,
                 prompt=None):
        super().__init__(parent)
        self.groups = groups
        self.single_selection = single_selection
        self.selected_groups = []
        self.generate_manifest = True
        # mutually exclusive flavours: ticking one greys the others out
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
            row_layout.setContentsMargins(6, 2, 6, 2)
            check = QCheckBox(group.get("name") or "Mod principal", row)
            check.setChecked(group.get("default_enabled", True))
            kind = group.get("install_kind", "unknown")
            check.setText("%s [%s]" % (
                group.get("name") or "Mod principal",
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
                type_picker.setMinimumWidth(150)
                row_layout.addWidget(type_picker)
            self.group_list.setItemWidget(item, row)
            item.setSizeHint(row.sizeHint())
            self.group_checks.append(check)
            self.group_types.append(type_picker)
        if self._exclusive:
            chosen = [check for check in self.group_checks if check.isChecked()]
            if len(chosen) == 1:
                self._grey_except(chosen[0])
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

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self._accept_selection)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _exclusive_toggled(self, checked):
        # only one content folder can win: a tick greys every sibling
        check = self.sender()
        if not isinstance(check, QCheckBox) or check not in self.group_checks:
            return
        self._grey_except(check if checked else None)

    def _grey_except(self, active):
        for check in self.group_checks:
            check.setEnabled(active is None or check is active)
            if active is None or check is active:
                check.setToolTip("")
            else:
                check.setToolTip(
                    "Conflicts with %s - clear it to choose another."
                    % active.text().rsplit(" [", 1)[0])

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
            size = GameBananaCatalogDialog._format_size(file.get("size"))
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
        buttons.accepted.connect(self._accept_selection)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _accept_selection(self):
        self.selected_ids = [
            self.files.item(index).data(Qt.UserRole)
            for index in range(self.files.count())
            if self.files.item(index).checkState() == Qt.Checked]
        if not self.selected_ids:
            self.status.setText("Select at least one file.")
            return
        self.accept()
