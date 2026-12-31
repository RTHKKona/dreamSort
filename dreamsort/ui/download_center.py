# download shelf: GameBanana catalog and GitHub releases, swappable layouts

from . import scale as ui_scale

import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from html import escape
import math
from string import Template

from PySide6.QtCore import (
    QBuffer, QByteArray, QEvent, QIODevice, QObject, QRectF, QSize, Qt,
    QTimer, Signal,
)
from PySide6.QtGui import (
    QColor, QFontMetrics, QFontMetricsF, QIcon,
    QImageReader, QPainter, QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog,
    QFrame, QHBoxLayout, QHeaderView, QLabel, QLayout, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QScrollArea, QSizePolicy,
    QSplitter, QSplitterHandle, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget, QWidgetItem,
)

from .. import app_logging, i18n
from ..gamebanana.client import (
    GBError, MAX_IMAGE_BYTES, MAX_PREVIEW_IMAGE_BYTES,
)
from ..gamebanana.demo import demo_client, is_unreachable_message
from ..gamebanana.policy import (
    check_profile, check_tool_profile, is_recomp_module, strip_marker,
)
from ..gamebanana.updates import current_files, current_tool_files
from ..github import catalog as github_catalog
from ..github.client import GitHubClient, GitHubError
from ..github.demo import github_demo_client
from ..github.modlist import (
    SOURCE as LIST_SOURCE, is_list_image, is_listed,
)
from ..github.urls import parse_repo
from ..helpers.archive import archive_kind
from ..helpers.files import format_size, open_external_url
from ..storage import read_config, write_config
from ..workers import run_in_thread, run_worker
from ..workers.thread_worker import Worker
from . import dialogs, icons, theme
from .gamebanana_catalog import _safe_html

PREVIEW_SIZE = QSize(104, 60)
PREVIEW_ROW_MARGIN = 6
PREVIEW_COLUMN_MARGIN = 8
RESULTS_PER_PAGE = 24      # divisible by 2 and 3, so both card grids fill rows exactly
DEFAULT_COLUMN_WIDTHS = (
    PREVIEW_SIZE.width() + PREVIEW_COLUMN_MARGIN,
    230,
    92,
    100,
    105,
)
CAROUSEL_INTERVAL_MS = 10000
CAROUSEL_HEIGHT = 282
DESC_COLLAPSED_LINES = 4
OPTIONS_HEIGHT = 92
SEG_PAD_X = 10
LAYOUTS = ("list", "cards2", "cards3", "cards4")
LAYOUT_ICONS = {"list": "view-list", "cards2": "view-columns2",
                "cards3": "view-columns3", "cards4": "view-columns4"}


def _layout_labels():
    return ((i18n.t("dl.layout.list"), "list"),
            (i18n.t("dl.layout.cards2"), "cards2"),
            (i18n.t("dl.layout.cards3"), "cards3"),
            (i18n.t("dl.layout.cards4"), "cards4"))
VIEW_DEFAULTS = {"layout": "cards3", "desc_minimised": False,
                 "gh_source": "", "gb_kind": "mods", "demo": False}
_IMAGE_CACHE_LIMIT = QSize(1040, 620)

class _FlowLayout(QLayout):
    # wraps controls instead of clipping when a locale is wide
    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []
        self._gap = 8
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def addWidget(self, widget, stretch=0):
        self.addChildWidget(widget)
        item = QWidgetItem(widget)
        self.addItem(item)
        if stretch:
            widget.setProperty("flowStretch", True)
        widget.show()

    def addStretch(self, stretch=0):
        pass

    def setSpacing(self, spacing):
        self._gap = int(spacing)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Orientation(0))

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._layout(QRectF(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._layout(QRectF(rect), False)

    def sizeHint(self):
        width = self._preferred_width()
        return QSize(width, self.heightForWidth(max(1, width)))

    def minimumSize(self):
        size = QSize()
        for item in self._visible_items():
            widget = item.widget()
            minimum = (widget.minimumSizeHint() if widget is not None
                       else item.sizeHint())
            size = size.expandedTo(QSize(
                minimum.width(),
                minimum.height() + (self.contentsMargins().top()
                                    + self.contentsMargins().bottom())))
        return size

    def _visible_items(self):
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            yield item

    def _metrics(self, item):
        widget = item.widget()
        hint = widget.sizeHint() if widget is not None else item.sizeHint()
        if widget is not None:
            min_hint = widget.minimumSizeHint()
            minimum = max(min_hint.width(), 1)
            if widget.minimumWidth() > 0:
                minimum = max(widget.minimumWidth(), 1)
            preferred = max(hint.width(), minimum)
            height = max(hint.height(), min_hint.height())
            stretch = bool(widget.property("flowStretch"))
        else:
            minimum = preferred = max(1, item.sizeHint().width())
            height = max(1, item.sizeHint().height())
            stretch = False
        return widget, preferred, minimum, height, stretch

    def _preferred_width(self):
        items = list(self._visible_items())
        if not items:
            return 0
        gap = float(ui_scale.px(self._gap))
        total = 0.0
        for item in items:
            _widget, preferred, _minimum, _height, _stretch = self._metrics(item)
            total += preferred
        margins = self.contentsMargins()
        return int(total + gap * (len(items) - 1)
                   + margins.left() + margins.right())

    def _lines(self, available, gap):
        items = list(self._visible_items())
        if not items:
            return []
        metrics = [self._metrics(item) for item in items]
        total = sum(entry[1] for entry in metrics) + gap * max(0, len(items) - 1)
        if total <= available:
            return [items]
        # shrink stretch widgets before wrapping if that restores one line
        widths = [entry[1] for entry in metrics]
        deficit = total - available
        for index, entry in enumerate(metrics):
            if not entry[4] or deficit <= 0:
                continue
            take = min(deficit, max(0.0, widths[index] - entry[2]))
            widths[index] -= take
            deficit -= take
        if deficit <= 0:
            return [items]
        lines = []
        line = []
        width = 0.0
        for item, entry in zip(items, metrics):
            preferred = entry[1]
            if line and width + gap + preferred > available:
                lines.append(line)
                line = []
                width = 0.0
            line.append(item)
            width += (gap if len(line) > 1 else 0.0) + preferred
        if line:
            lines.append(line)
        return lines

    def _item_height(self, item, width):
        widget, _preferred, _minimum, height, _stretch = self._metrics(item)
        if widget is not None and widget.hasHeightForWidth():
            try:
                height = max(height, widget.heightForWidth(max(1, int(width))))
            except (AttributeError, TypeError, RuntimeError):
                pass
        elif item.hasHeightForWidth():
            try:
                height = max(height, item.heightForWidth(max(1, int(width))))
            except (AttributeError, TypeError, RuntimeError):
                pass
        return height

    def _layout(self, rect, test_only):
        gap = float(ui_scale.px(self._gap))
        margins = self.contentsMargins()
        left = rect.x() + margins.left()
        right = rect.x() + rect.width() - margins.right()
        available = max(1.0, right - left)
        lines = self._lines(available, gap)
        y = rect.y() + margins.top()
        for line in lines:
            entries = [self._metrics(item) for item in line]
            widths = [entry[1] for entry in entries]
            count = len(entries)
            total = sum(widths) + gap * max(0, count - 1)
            # shrink stretch widgets first, then any widget if it alone overflows
            if total > available:
                deficit = total - available
                for index, entry in enumerate(entries):
                    if not entry[4] or deficit <= 0:
                        continue
                    minimum = entry[2]
                    take = min(deficit, max(0.0, widths[index] - minimum))
                    widths[index] -= take
                    deficit -= take
                total = sum(widths) + gap * max(0, count - 1)
            if total > available and count > 1:
                # push overflowing tail items to the next line
                new_lines = self._lines(available, gap)
                if len(new_lines) > len(lines):
                    return self._layout(rect, test_only)
            elif total < available:
                slack = available - total
                stretch = [i for i, entry in enumerate(entries) if entry[4]]
                if stretch:
                    share = slack / len(stretch)
                    for index in stretch:
                        widths[index] += share
            line_widths = []
            line_heights = []
            for index, (widget, _preferred, _minimum, _height, _stretch) in enumerate(entries):
                width = min(widths[index], available) if count == 1 else widths[index]
                line_widths.append(width)
                line_heights.append(self._item_height(line[index], width))
            line_height = max(line_heights or [0.0])
            x = left
            for index, _entry in enumerate(entries):
                width = line_widths[index]
                height = line_heights[index]
                if not test_only:
                    top = y + (line_height - height) / 2.0
                    rect_item = QRectF(x, top, width, height).toRect()
                    line[index].setGeometry(rect_item)
                x += width + gap
            y += line_height + gap
        if lines:
            y -= gap
        return int(y - rect.y() + margins.bottom())


class _FlowHost(QWidget):
    # container that reports wrapped height to its parent layout
    def __init__(self, parent=None):
        super().__init__(parent)
        self.flow = _FlowLayout(self)
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def addWidget(self, widget, stretch=0):
        self.flow.addWidget(widget, stretch)

    def addStretch(self, stretch=0):
        pass

    def setSpacing(self, spacing):
        self.flow.setSpacing(spacing)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self.flow.heightForWidth(width)

    def sizeHint(self):
        return self.flow.sizeHint()



DIALOG_QSS = Template("""
QPushButton#segBtn { padding: 4px 10px; border-radius: 6px; }
QPushButton#segBtn[iconOnly="true"] { padding: 4px 8px; }
QPushButton#segBtn:checked {
    background: $selectedRow; border-color: $selectedBorder; font-weight: bold;
}
QFrame#downloadCard {
    background: $card; border: 1px solid $cardBorder; border-radius: 8px;
}
QFrame#downloadCard:hover { border-color: $borderHover; }
QFrame#downloadCard[selected="true"] {
    background: $selectedRow; border: 2px solid $selectedBorder;
}
QLabel#cardTitle { background: transparent; font-weight: bold; }
QLabel#versionBadge {
    background: $chipBg; border: 1px solid $border; border-radius: 4px;
    padding: 1px 6px; color: $textMuted; font-size: 10px;
}
QLabel#mutedLabel { color: $textMuted; background: transparent; }
QLabel#optionHint { color: $textMuted; background: transparent; font-size: 10pt; }
QLabel#sectionHeading {
    color: $sectionText; font-weight: bold; background: transparent;
    font-size: 11pt;
}
QFrame#railCard {
    background: $card; border: 1px solid $cardBorder; border-radius: 8px;
}
QLabel#railTitle { font-size: 13pt; font-weight: bold; background: transparent; }
QLabel#railTitle[link="true"] { color: $link; text-decoration: underline; }
QFrame#carouselFrame {
    background: $card; border: 1px solid $cardBorder; border-radius: 8px;
}
QLabel#carouselImage { background: transparent; }
QPushButton#carouselArrow {
    background: rgba(20, 20, 20, 170); color: $text;
    border: 1px solid $border; border-radius: 15px; padding: 0;
    font-size: 15pt; font-weight: bold;
}
QPushButton#carouselArrow:hover { background: rgba(60, 60, 60, 220); }
QPushButton#linkBtn {
    background: transparent; color: $link; border: none; border-radius: 4px;
    padding: 0 4px; min-height: 0; font-size: 8pt;
}
QPushButton#linkBtn:hover { background: $surfaceHover; }
QListWidget#optionFiles { font-size: 10.5pt; }
QListWidget#optionList {
    background: $surface; border: 1px solid $border; border-radius: 8px;
    padding: 4px; font-size: 10pt;
}
QListWidget#optionList::item { border-radius: 4px; }
QListWidget#optionList::item:selected { background: $surfaceHover; }
QLabel#optionRole {
    background: transparent; font-weight: bold; font-size: 10.5pt;
}
QLabel#optionRole[disabled="true"] { color: $textDisabled; font-weight: normal; }
QLabel#optionFile { color: $textMuted; background: transparent; font-size: 9.5pt; }
QLabel#optionSize { color: $textMuted; background: transparent; font-size: 9.5pt; }
QLabel#optionHeader {
    color: $textMuted; background: transparent; font-weight: bold;
    font-size: 10pt;
}
QLabel#dividerRule, QFrame#dividerRule { background: $divider; }
QScrollBar:vertical {
    background: transparent; width: 8px; margin: 0px;
}
QScrollBar::handle:vertical {
    background: $scrollHandle; border-radius: 4px; min-height: 24px;
}
QScrollBar::handle:vertical:hover { background: $scrollHover; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
QSplitter::handle { background: transparent; }
QSplitter::handle:hover { background: transparent; }
""")


def _meta_slot(prefix, value, suffix=""):
    # one fixed metadata slot: n/a keeps the line shape when a field is missing
    text = str(value or "").strip()
    if not text:
        return "%sn/a" % prefix
    return "%s%s%s" % (prefix, text, suffix)


def _category_path(category, super_category=""):
    # GameBanana parent category -> leaf category
    leaf = str(category or "").strip()
    parent = str(super_category or "").strip()
    if leaf and parent and parent.casefold() != leaf.casefold():
        return "%s > %s" % (parent, leaf)
    return leaf or parent


def _item_category_path(item):
    return _category_path(item.get("category"), item.get("super_category"))


def read_view_prefs():
    data = read_config().get("download_view")
    merged = dict(VIEW_DEFAULTS)
    if isinstance(data, dict):
        merged.update({key: data[key] for key in VIEW_DEFAULTS if key in data})
    return merged


def write_view_prefs(prefs):
    config = read_config()
    config["download_view"] = dict(prefs)
    write_config(config)


def read_github_sources():
    custom = []
    for item in read_config().get("github_sources") or []:
        if isinstance(item, dict) and item.get("owner") and item.get("repo"):
            custom.append({
                "owner": str(item["owner"]),
                "repo": str(item["repo"]),
                "name": str(item.get("name") or item["repo"]),
                "kind": "mod",
                "builtin": False,
            })
    return [dict(source) for source in github_catalog.BUILTIN_SOURCES] + custom


def write_custom_sources(sources):
    custom = [{"owner": source["owner"], "repo": source["repo"],
               "name": source.get("name") or source["repo"]}
              for source in sources if not source.get("builtin")]
    config = read_config()
    config["github_sources"] = custom
    write_config(config)


def _repolish(widget):
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def _fit_seg_button(button):
    # checked state paints bold; reserve the bold advance, scaled padding and
    # spare room so stylesheet borders never clip the label
    def apply():
        font = ui_scale.make_font(bold=True)
        advance = QFontMetricsF(font).horizontalAdvance(button.text())
        pad = ui_scale.px(SEG_PAD_X)
        slack = ui_scale.px(8)
        button.setMinimumWidth(
            int(math.ceil(advance)) + 2 * pad + ui_scale.px(4) + slack)
    apply()
    ui_scale._register(button, apply)


def _fit_icon_seg_button(button, icon_name):
    # icon-only toggle; the glyph is redrawn and resized with the ui scale
    def apply():
        values = theme.tokens()
        button.setIcon(icons.icon(icon_name, values["text"],
                                  values["textDisabled"]))
        size = ui_scale.px(16)
        button.setIconSize(QSize(size, size))
        button.setFixedWidth(size + 2 * ui_scale.px(8) + ui_scale.px(4))
    apply()
    ui_scale._register(button, apply)


def _clear_card_rows(layout):
    while layout.count():
        entry = layout.takeAt(0)
        widget = entry.widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()
    host = layout.parentWidget()
    if host is not None:
        host._card_grid_state = None


def _stable_grid_width(scroll):
    # viewport width with the scrollbar showing; keeping it when the bar is
    # hidden stops show/hide from resizing cards and toggling itself again
    bar = scroll.verticalScrollBar()
    return scroll.width() - 2 * scroll.frameWidth() - bar.sizeHint().width()


def _size_card_rows(rows, cards, columns, spacing, viewport_width):
    host = viewport_width if viewport_width >= 80 else 680
    avail = max(120, host - 8)      # grid margins: 2 left + 6 right
    full_width = max(120, (avail - spacing * (columns - 1)) // columns)
    for index, row in enumerate(rows):
        row_cards = cards[index * columns:(index + 1) * columns]
        count = len(row_cards)
        width = (full_width if count == columns else
                 max(120, (avail - spacing * (count - 1)) // count))
        for card in row_cards:
            card.set_card_width(width)


def _fill_card_rows(layout, host_widget, cards, columns, spacing,
                    viewport_width, empty_text=""):
    # one row widget per grid row; a partial last row splits the full width.
    # rows are rebuilt only when the card set or column count changes; a
    # width-only relayout resizes cards in place, so tearing the layout down
    # mid-resize cannot reset the size hint to the margins and loop forever
    signature = (columns, spacing, empty_text if not cards else "",
                 tuple(id(card) for card in cards))
    state = getattr(host_widget, "_card_grid_state", None)
    if state is None or state["signature"] != signature:
        old = []
        while layout.count():
            entry = layout.takeAt(0)
            widget = entry.widget()
            if widget is not None:
                widget.hide()
                old.append(widget)
        layout.setSpacing(spacing)
        rows = []
        if not cards and empty_text:
            label = QLabel(empty_text, host_widget)
            label.setObjectName("mutedLabel")
            label.setAlignment(Qt.AlignCenter)
            ui_scale.set_limits(label, min_h=140)
            layout.addWidget(label)
        for start in range(0, len(cards), columns):
            row = QWidget(host_widget)
            row_box = QHBoxLayout(row)
            ui_scale.set_margins(row_box, 0, 0, 0, 0)
            row_box.setSpacing(spacing)
            for card in cards[start:start + columns]:
                card.setParent(row)
                row_box.addWidget(card, 1, Qt.AlignTop)
            layout.addWidget(row)
            rows.append(row)
        layout.addStretch(1)
        state = {"signature": signature, "rows": rows}
        host_widget._card_grid_state = state
        for widget in old:
            widget.deleteLater()
    _size_card_rows(state["rows"], cards, columns, spacing, viewport_width)


class _ClickableLabel(QLabel):
    clicked = Signal()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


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
                _image_from_bytes(data, QSize(64, 64))
                return key, data, ""
            except (GBError, GitHubError, ValueError) as exc:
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


def _image_from_bytes(data, max_size):
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    if not buffer.open(QIODevice.ReadOnly):
        raise ValueError(i18n.t("dl.image.open_failed"))
    reader = QImageReader(buffer)
    reader.setAutoTransform(True)
    image_size = reader.size()
    if image_size.isValid():
        reader.setScaledSize(image_size.scaled(max_size, Qt.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        raise ValueError(reader.errorString() or i18n.t("dl.image.invalid"))
    return image


def _blur_image(image):
    return image.scaled(5, 3, Qt.IgnoreAspectRatio,
                        Qt.SmoothTransformation).scaled(
                            image.size(), Qt.IgnoreAspectRatio,
                            Qt.SmoothTransformation)


def _cover_pixmap(image, width, height, radius=6):
    if image is None or image.isNull() or width <= 0 or height <= 0:
        return QPixmap()
    scaled = image.scaled(width, height, Qt.KeepAspectRatioByExpanding,
                          Qt.SmoothTransformation)
    x = max(0, (scaled.width() - width) // 2)
    y = max(0, (scaled.height() - height) // 2)
    cropped = scaled.copy(x, y, width, height)
    out = QPixmap(width, height)
    out.fill(Qt.transparent)
    from PySide6.QtGui import QPainter, QPainterPath
    from PySide6.QtCore import QRectF
    painter = QPainter(out)
    painter.setRenderHint(QPainter.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, width, height), radius, radius)
    painter.setClipPath(path)
    painter.drawImage(0, 0, cropped)
    painter.end()
    return out


class _ModCard(QFrame):
    clicked = Signal(str)

    def __init__(self, mod_id, title, parent=None):
        super().__init__(parent)
        self.mod_id = str(mod_id)
        self._title_text = str(title or "")
        self._image = None
        self._loading = False
        self._card_width = 240
        self.setObjectName("downloadCard")
        self.setProperty("selected", "false")
        self.setCursor(Qt.PointingHandCursor)
        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 8, 8, 8, 8)
        ui_scale.set_spacing(layout, 6)
        self.image = QLabel(self)
        self.image.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.image)
        self.source = QLabel(self.image)
        self.source.setObjectName("versionBadge")
        self.source.setVisible(False)
        row = QHBoxLayout()
        ui_scale.set_spacing(row, 6)
        self.title = QLabel(self)
        self.title.setObjectName("cardTitle")
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        row.addWidget(self.title, 1)
        self.version = QLabel(self)
        self.version.setObjectName("versionBadge")
        self.version.setVisible(False)
        row.addWidget(self.version, 0, Qt.AlignVCenter)
        layout.addLayout(row)
        self.set_card_width(240)

    def set_card_width(self, width):
        width = max(120, int(width))
        image_height = max(48, round((width - 16) * 9 / 16))
        self._card_width = width
        self.setFixedSize(width, image_height + 46)
        self.image.setFixedSize(width - 16, image_height)
        metrics = QFontMetrics(self.title.font())
        self.title.setText(metrics.elidedText(
            self._title_text, Qt.ElideRight, max(width - 16 - 62, 24)))
        self._apply_image()

    def set_version(self, version):
        text = str(version or "").strip()
        if text:
            badge = text if text[:1].lower() == "v" else "v" + text
        else:
            badge = i18n.t("dl.na")
        self.version.setText(badge)
        self.version.setVisible(True)

    def set_source(self, text):
        # sits on the picture, so the title keeps its width
        self.source.setText(str(text or ""))
        self.source.adjustSize()
        self.source.move(ui_scale.px(6), ui_scale.px(6))
        self.source.setVisible(bool(text))

    def set_image(self, image):
        self._image = image
        self._loading = False
        self._apply_image()

    def set_loading(self, loading):
        self._loading = bool(loading)
        self._apply_image()

    def _apply_image(self):
        if self._image is not None and not self._image.isNull():
            self.image.setText("")
            self.image.setPixmap(_cover_pixmap(
                self._image, self.image.width(), self.image.height()))
            return
        self.image.setPixmap(QPixmap())
        self.image.setText(i18n.t("dl.loading") if self._loading else "—")

    def set_selected(self, selected):
        value = "true" if selected else "false"
        if self.property("selected") != value:
            self.setProperty("selected", value)
            _repolish(self)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.mod_id)
        super().mousePressEvent(event)


class ImageCarousel(QFrame):
    image_clicked = Signal(int)
    index_changed = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("carouselFrame")
        self.setFixedHeight(CAROUSEL_HEIGHT + 2)
        self._pixmaps = []
        self._index = 0
        self._image = _ClickableLabel(self)
        self._image.setObjectName("carouselImage")
        self._image.setAlignment(Qt.AlignCenter)
        self._image.clicked.connect(
            lambda: self.image_clicked.emit(self._index))
        self._prev = QPushButton("‹", self)
        self._prev.setObjectName("carouselArrow")
        self._next = QPushButton("›", self)
        self._next.setObjectName("carouselArrow")
        for button in (self._prev, self._next):
            ui_scale.set_fixed(button, w=30, h=30)
            button.setCursor(Qt.PointingHandCursor)
        self._prev.clicked.connect(lambda: self._step(-1))
        self._next.clicked.connect(lambda: self._step(1))
        self._timer = QTimer(self)
        self._timer.setInterval(CAROUSEL_INTERVAL_MS)
        self._timer.timeout.connect(lambda: self._step(1))
        self._update_nav()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_children()
        self._render()

    def _layout_children(self):
        width, height = self.width(), self.height()
        self._image.setGeometry(1, 1, max(width - 2, 10),
                                max(height - 2, 10))
        middle = (height - 30) // 2
        self._prev.move(8, middle)
        self._next.move(max(width - 38, 8), middle)

    def set_pixmaps(self, pixmaps):
        self._pixmaps = [pixmap for pixmap in pixmaps
                         if pixmap is not None and not pixmap.isNull()]
        self._index = 0
        self._update_nav()
        self._render()
        self.index_changed.emit(self._index, len(self._pixmaps))
        self._restart_timer()

    def count(self):
        return len(self._pixmaps)

    def _step(self, delta):
        if len(self._pixmaps) < 2:
            return
        self._index = (self._index + delta) % len(self._pixmaps)
        self._render()
        self.index_changed.emit(self._index, len(self._pixmaps))
        self._restart_timer()

    def _render(self):
        size = self._image.size()
        if not self._pixmaps or size.width() < 10 or size.height() < 10:
            self._image.setPixmap(QPixmap())
            return
        self._image.setPixmap(self._pixmaps[self._index].scaled(
            size, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _update_nav(self):
        many = len(self._pixmaps) > 1
        self._prev.setVisible(many)
        self._next.setVisible(many)

    def _restart_timer(self):
        if len(self._pixmaps) > 1 and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._restart_timer()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._timer.stop()


class _ResizeWatcher(QObject):
    def __init__(self, callback, parent=None):
        super().__init__(parent)
        self._callback = callback

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Resize:
            self._callback()
        return False


class _PanelDivider(QSplitterHandle):
    # short tinted grip, so the splitter never reads as a scrollbar thumb
    GRIP_WIDTH = 3
    GRIP_LENGTH = 44

    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        self.setAttribute(Qt.WA_Hover, True)
        self._hover = False

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):
        if theme.high_contrast():
            color = QColor(theme.token("splitterHover"))
        else:
            color = QColor(theme.token("textMuted"))
            color.setAlpha(210 if self._hover else 95)
        length = min(ui_scale.px(self.GRIP_LENGTH),
                     max(ui_scale.px(16), self.height() - ui_scale.px(24)))
        grip = max(1, ui_scale.px(self.GRIP_WIDTH))
        rect = QRectF((self.width() - grip) / 2.0,
                      (self.height() - length) / 2.0,
                      grip, length)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        radius = grip / 2.0
        painter.drawRoundedRect(rect, radius, radius)


class _PanelSplitter(QSplitter):
    def createHandle(self):
        return _PanelDivider(self.orientation(), self)


class GameBananaPane(QWidget):
    # GameBanana mods and tools; the mods side also takes in the GitHub list
    add_requested = Signal(str, list)
    tool_requested = Signal(str, list)
    github_requested = Signal(object)
    status_changed = Signal(str)
    options_changed = Signal()
    offlineFallback = Signal()

    def __init__(self, parent, client, prefs, save_prefs, mod_list=None):
        super().__init__(parent)
        self.client = client
        self.mod_list = mod_list
        self._list_items = []
        self._list_error = ""
        self._list_loading = False
        self._list_generation = 0
        self._gb_loading = False
        self._gb_error = ""
        self._keep_place = (0, "")
        self.prefs = prefs
        self._save_prefs = save_prefs
        self.kind = "tools" if prefs.get("gb_kind") == "tools" else "mods"
        self._profile = None
        self._profile_loading = False
        self._selected_mod_id = ""
        self._search_generation = 0
        self._gallery_images = {}
        self._gallery_urls = {}
        self._gallery_keys = []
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
        self._status_text = ""
        self._active_threads = []
        self._desc_collapsed = bool(prefs.get("desc_minimised", False))
        self.layout_mode = self._normalised_layout(prefs.get("layout"))
        self.cards = {}
        self.results = None
        self.description = None
        self.files = None
        self.title = None
        self.meta_label = None
        self.carousel = None
        self.gallery_scroll = None
        self.gallery = None
        self.gallery_layout = None
        self.gallery_hint = None
        self.file_hint = None
        self.desc_toggle = None
        self.dot_labels = []
        self.previous_btn = None
        self.page_label = None
        self.next_btn = None
        self._scroll = None
        self._grid = None
        self._rail_box = None
        self._resize_watcher = None

        # the bar itself sits in the dialog header row next to the source
        # switch, so the top of the dialog stays one line
        self.toolbar = _FlowHost(self)
        toolbar = self.toolbar.flow
        ui_scale.set_margins(toolbar, 0, 0, 0, 0)
        ui_scale.set_spacing(toolbar, 8)
        self.kind_group = QButtonGroup(self)
        self.kind_group.setExclusive(True)
        self.kind_buttons = {}
        for index, (key, kind) in enumerate((("dl.gb.kind.mods", "mods"),
                                             ("dl.gb.kind.tools", "tools"))):
            button = QPushButton(i18n.t(key), self.toolbar)
            button.setObjectName("segBtn")
            button.setCheckable(True)
            _fit_seg_button(button)
            button.setCursor(Qt.PointingHandCursor)
            self.kind_group.addButton(button, index)
            self.kind_buttons[kind] = button
            toolbar.addWidget(button)
        self.kind_buttons[self.kind].setChecked(True)
        self.kind_group.idClicked.connect(self._kind_selected)
        self.search_edit = QLineEdit(self.toolbar)
        self.search_edit.setPlaceholderText(self._search_placeholder())
        self.search_edit.returnPressed.connect(self.search)
        # the magnifier sits inside the field, so no extra Search button
        self.search_action = self.search_edit.addAction(
            icons.icon("scan", theme.token("textMuted"),
                       theme.token("textDisabled")),
            QLineEdit.TrailingPosition)
        self.search_action.setToolTip(i18n.t("dl.gb.search"))
        self.search_action.triggered.connect(self.search)
        toolbar.addWidget(self.search_edit, 1)
        self.source = QComboBox(self.toolbar)
        self.source.setToolTip(i18n.t("dl.gb.source.tip"))
        self.source.addItem(i18n.t("dl.gb.source.all"), "")
        self.source.addItem("GameBanana", "gamebanana")
        self.source.addItem("GitHub", LIST_SOURCE)
        self.source.currentIndexChanged.connect(self._apply_filters)
        toolbar.addWidget(self.source)
        self.source.setVisible(self._uses_list())
        self.category = QComboBox(self.toolbar)
        self.category.setToolTip(i18n.t("dl.gb.category.tip"))
        self.category.addItem(i18n.t("dl.gb.category.all"), "")
        self.category.currentIndexChanged.connect(self._apply_filters)
        toolbar.addWidget(self.category)
        self.sort = QComboBox(self.toolbar)
        self.sort.setToolTip(i18n.t("dl.gb.sort.tip"))
        for order, key in (("updated", "dl.gb.sort.updated"),
                           ("newest", "dl.gb.sort.newest"),
                           ("az", "dl.gb.sort.az"),
                           ("za", "dl.gb.sort.za"),
                           ("size", "dl.gb.sort.size")):
            self.sort.addItem(i18n.t(key), order)
        self.sort.currentIndexChanged.connect(self._apply_filters)
        toolbar.addWidget(self.sort)
        self.blur_nsfw = QCheckBox(i18n.t("dl.gb.blur"), self.toolbar)
        self.blur_nsfw.setChecked(True)
        self.blur_nsfw.toggled.connect(self._refresh_images)
        toolbar.addWidget(self.blur_nsfw)
        root = QVBoxLayout(self)
        ui_scale.set_margins(root, 0, 0, 0, 0)
        self._body_holder = QVBoxLayout()
        ui_scale.set_margins(self._body_holder, 0, 0, 0, 0)
        root.addLayout(self._body_holder, 1)
        self.body = None
        self._rebuild_body()

    @staticmethod
    def _normalised_layout(value):
        return value if value in LAYOUTS else "cards3"

    @staticmethod
    def _normalised_columns(value):
        return {"cards2": 2, "cards3": 3, "cards4": 4}.get(value, 3)

    def _search_placeholder(self):
        if self._is_demo():
            return i18n.t("dl.gb.search.demo_tools" if self.kind == "tools"
                          else "dl.gb.search.demo_mods")
        if self.kind == "tools":
            return i18n.t("dl.gb.search.tools")
        return i18n.t("dl.gb.search.all" if self._uses_list()
                      else "dl.gb.search.mods")

    def _is_demo(self):
        # the offline bootleg catalog stands in for the live client
        return bool(getattr(self.client, "is_demo", False))

    def _uses_list(self):
        # tools and the offline demo stay GameBanana only
        return (self.mod_list is not None and self.kind == "mods"
                and not self._is_demo())

    def _kind_selected(self, index):
        kind = "tools" if index == 1 else "mods"
        if kind == self.kind:
            return
        self.kind = kind
        self.prefs["gb_kind"] = kind
        if self._save_prefs is not None:
            self._save_prefs(dict(self.prefs))
        self.search_edit.setPlaceholderText(self._search_placeholder())
        # mod and tool ids are separate spaces; never reuse a cached size
        self._size_cache = {}
        self.search()

    # layout shell

    def _clear_body(self):
        if self.body is not None:
            self._body_holder.removeWidget(self.body)
            self.body.hide()
            self.body.deleteLater()
            self.body = None
        for name in ("cards",):
            self.cards = {}
        self.results = None
        self.description = None
        self.files = None
        self.title = None
        self.meta_label = None
        self.carousel = None
        self.gallery_scroll = None
        self.gallery = None
        self.gallery_layout = None
        self.gallery_hint = None
        self.file_hint = None
        self.desc_toggle = None
        self.dot_labels = []
        self.previous_btn = None
        self.page_label = None
        self.next_btn = None
        self._scroll = None
        self._grid = None
        self._rail_box = None

    def _rebuild_body(self):
        self._clear_body()
        self.body = QWidget(self)
        splitter = _PanelSplitter(Qt.Horizontal, self.body)
        ui_scale.set_handle_width(splitter, 6)
        splitter.setChildrenCollapsible(False)
        if self.layout_mode == "list":
            self._build_list_body(splitter)
        else:
            self._build_cards_body(splitter)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([760, 520])
        body_layout = QVBoxLayout(self.body)
        ui_scale.set_margins(body_layout, 0, 0, 0, 0)
        body_layout.addWidget(splitter)
        self._body_holder.addWidget(self.body)
        if self._items:
            self._render_page(select_mod_id=self._selected_mod_id or None)
        else:
            self._update_download_state()

    def _build_pager(self, parent_layout):
        pager = QHBoxLayout()
        ui_scale.set_spacing(pager, 10)
        pager.addStretch(1)
        self.previous_btn = QPushButton(i18n.t("dl.page.previous"), self.body)
        self.previous_btn.clicked.connect(lambda: self._change_page(-1))
        self.previous_btn.setEnabled(False)
        pager.addWidget(self.previous_btn)
        self.page_label = QLabel(
            i18n.t("dl.page.status", current=1, total=1), self.body)
        pager.addWidget(self.page_label)
        self.next_btn = QPushButton(i18n.t("dl.page.next"), self.body)
        self.next_btn.clicked.connect(lambda: self._change_page(1))
        self.next_btn.setEnabled(False)
        pager.addWidget(self.next_btn)
        pager.addStretch(1)
        parent_layout.addLayout(pager)

    def _build_cards_body(self, splitter):
        left = QWidget(splitter)
        left_box = QVBoxLayout(left)
        ui_scale.set_margins(left_box, 0, 0, 0, 0)
        ui_scale.set_spacing(left_box, 8)
        self._scroll = QScrollArea(left)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._grid_host = QWidget(self._scroll)
        self._grid = QVBoxLayout(self._grid_host)
        ui_scale.set_margins(self._grid, 2, 2, 6, 2)
        self._scroll.setWidget(self._grid_host)
        left_box.addWidget(self._scroll, 1)
        self._build_pager(left_box)
        splitter.addWidget(left)
        self._resize_watcher = _ResizeWatcher(self._relayout_cards, self)
        self._scroll.viewport().installEventFilter(self._resize_watcher)

        rail = QWidget(splitter)
        rail_box = QVBoxLayout(rail)
        ui_scale.set_margins(rail_box, 10, 0, 0, 3)
        ui_scale.set_spacing(rail_box, 8)
        self._rail_box = rail_box
        self.carousel = ImageCarousel(rail)
        self.carousel.image_clicked.connect(self._open_full_at)
        self.carousel.index_changed.connect(self._carousel_index_changed)
        rail_box.addWidget(self.carousel)

        dots_row = QHBoxLayout()
        ui_scale.set_spacing(dots_row, 3)
        self.dot_labels = []
        for _index in range(12):
            dot = QLabel("●", rail)
            dot.setStyleSheet("background: transparent; color: %s;"
                              % theme.token("divider"))
            dot.setVisible(False)
            dots_row.addWidget(dot)
            self.dot_labels.append(dot)
        self.gallery_hint = QLabel("", rail)
        self.gallery_hint.setObjectName("mutedLabel")
        dots_row.addWidget(self.gallery_hint)
        dots_row.addStretch(1)
        rail_box.addLayout(dots_row)

        title_card = QFrame(rail)
        title_card.setObjectName("railCard")
        title_box = QVBoxLayout(title_card)
        ui_scale.set_margins(title_box, 12, 8, 12, 8)
        ui_scale.set_spacing(title_box, 2)
        self.title = _ClickableLabel(title_card)
        self.title.setObjectName("railTitle")
        self.title.setProperty("link", "false")
        self.title.setWordWrap(True)
        self.title.clicked.connect(self._open_mod_link)
        title_box.addWidget(self.title)
        self.meta_label = QLabel("", title_card)
        self.meta_label.setObjectName("mutedLabel")
        self.meta_label.setWordWrap(True)
        title_box.addWidget(self.meta_label)
        rail_box.addWidget(title_card)

        self._build_description_block(rail, rail_box, with_header=True)
        rail_box.addLayout(self._options_heading(rail))
        self.file_hint = QLabel("", rail)
        self.file_hint.setObjectName("optionHint")
        self.file_hint.setWordWrap(True)
        self.file_hint.linkActivated.connect(
            lambda _link: self._open_mod_link())
        rail_box.addWidget(self.file_hint)
        rail_box.addWidget(self._build_files(rail), 0)
        self._apply_description_state()

    def _build_description_block(self, rail, rail_box, with_header):
        if with_header:
            head = QHBoxLayout()
            ui_scale.set_margins(head, 2, 0, 2, 0)
            head.addWidget(self._small_caption(i18n.t("dl.gb.description"), rail))
            head.addStretch(1)
            self.desc_toggle = QPushButton(rail)
            self.desc_toggle.setObjectName("linkBtn")
            self.desc_toggle.setCursor(Qt.PointingHandCursor)
            self.desc_toggle.clicked.connect(self._toggle_description)
            head.addWidget(self.desc_toggle)
            rail_box.addLayout(head)
        self.description = QTextBrowser(rail)
        self.description.setOpenLinks(False)
        self.description.setOpenExternalLinks(False)
        self.description.setSizePolicy(QSizePolicy.Expanding,
                                       QSizePolicy.Expanding)
        rail_box.addWidget(self.description, 0)
        rail_box.setStretchFactor(self.description, 1)

    def _build_files(self, parent):
        self.files = QListWidget(parent)
        self.files.setObjectName("optionFiles")
        self.files.setSelectionMode(QAbstractItemView.NoSelection)
        self.files.itemChanged.connect(self._update_download_state)
        self.files.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        return self.files

    def _small_caption(self, text, parent):
        label = QLabel(text, parent)
        label.setObjectName("optionHeader")
        return label

    def _options_heading(self, parent):
        head = QHBoxLayout()
        ui_scale.set_margins(head, 2, 0, 2, 0)
        heading = QLabel(i18n.t("dl.options.heading"), parent)
        heading.setObjectName("sectionHeading")
        head.addWidget(heading)
        head.addStretch(1)
        return head

    def _build_list_body(self, splitter):
        self.results = QTableWidget(0, 5, splitter)
        self.results.setHorizontalHeaderLabels((
            i18n.t("dl.gb.col.preview"), i18n.t("dl.gb.col.mod"),
            i18n.t("dl.gb.col.size"), i18n.t("dl.gb.col.category"),
            i18n.t("dl.gb.col.updated")))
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
        left = QWidget(splitter)
        left_box = QVBoxLayout(left)
        ui_scale.set_margins(left_box, 0, 0, 0, 0)
        ui_scale.set_spacing(left_box, 8)
        self.results.setParent(left)
        left_box.addWidget(self.results, 1)
        self._build_pager(left_box)
        splitter.addWidget(left)

        details = QWidget(splitter)
        detail_layout = QVBoxLayout(details)
        ui_scale.set_margins(detail_layout, 10, 0, 0, 3)
        ui_scale.set_spacing(detail_layout, 6)
        self.title = _ClickableLabel(details)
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
        ui_scale.set_margins(self.gallery_layout, 2, 2, 2, 2)
        ui_scale.set_spacing(self.gallery_layout, 8)
        self.gallery_scroll = QScrollArea(details)
        self.gallery_scroll.setWidgetResizable(True)
        self.gallery_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAsNeeded)
        self.gallery_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        ui_scale.set_fixed(self.gallery_scroll, h=112)
        self.gallery_scroll.setWidget(self.gallery)
        detail_layout.addWidget(self.gallery_scroll)
        self.gallery_hint = QLabel(i18n.t("dl.gb.select_images"), details)
        detail_layout.addWidget(self.gallery_hint)
        self.description = QTextBrowser(details)
        self.description.setOpenLinks(False)
        self.description.setOpenExternalLinks(False)
        ui_scale.set_limits(self.description, max_h=240)
        detail_layout.addWidget(self.description, 1)
        self.file_hint = QLabel(i18n.t("dl.gb.available"), details)
        self.file_hint.setObjectName("optionHint")
        self.file_hint.setWordWrap(True)
        self.file_hint.linkActivated.connect(
            lambda _link: self._open_mod_link())
        detail_layout.addWidget(self.file_hint)
        detail_layout.addWidget(self._build_files(details), 2)
        splitter.addWidget(details)

    def set_queued_count(self, count):
        self._queued_count = count
        self._update_download_state()

    # status

    def set_status(self, text):
        self._status_text = str(text or "")
        self.status_changed.emit(self._status_text)

    def status_text(self):
        return self._status_text

    def can_add(self):
        return bool(self._checked_file_ids())

    # search / filter

    def search(self):
        if not self.search_action.isEnabled():
            return
        self._search_generation += 1
        self.search_action.setEnabled(False)
        self.source.setVisible(self._uses_list())
        self.source.setEnabled(False)
        self.category.setEnabled(False)
        self.sort.setEnabled(False)
        self.blur_nsfw.setEnabled(False)
        if self.previous_btn is not None:
            self.previous_btn.setEnabled(False)
        if self.next_btn is not None:
            self.next_btn.setEnabled(False)
        self.set_status(i18n.t("dl.gb.status.demo_loading") if self._is_demo()
                        else i18n.t("dl.gb.status.searching"))
        self._items = []
        self._filtered_items = []
        self._clear_cards()
        if self.results is not None:
            self.results.setRowCount(0)
        self._profile = None
        self._selected_mod_id = ""
        self.files.clear()
        self._update_download_state()
        self._clear_gallery(i18n.t("dl.gb.select_images"))
        self._gallery_urls = {}
        self._gb_loading = True
        self._gb_error = ""
        self._load_list()
        search = (self.client.search_tools if self.kind == "tools"
                  else self.client.search_mods)
        run_in_thread(self, search, "",
                      on_done=self._show_results,
                      on_error=self._search_failed)

    # GitHub mod list: its own request, so GameBanana never waits for it

    def _load_list(self):
        self._list_generation += 1
        self._list_items = []
        self._list_error = ""
        self._list_loading = self._uses_list()
        if self._list_loading:
            run_in_thread(
                self, self._fetch_list,
                on_done=lambda result, generation=self._list_generation:
                self._show_list(result, generation))

    def _fetch_list(self):
        try:
            return self.mod_list.list_mods(), ""
        except Exception as exc:
            app_logging.warning("GitHub mod list failed: %s", exc)
            return [], i18n.t("dl.gb.status.list_failed")

    def _show_list(self, result, generation):
        if generation != self._list_generation:
            return
        self._list_loading = False
        self._list_items, self._list_error = result
        if self._gb_error:
            self._search_failed(self._gb_error)
        elif self._gb_loading:
            return
        elif self._list_items:
            # GameBanana is already on screen: keep the page and selection
            self._keep_place = (self._page, self._selected_mod_id)
            self._show_results(self._items)
        else:
            self.set_status(self._results_text())

    def _search_failed(self, message):
        self._gb_loading = False
        self._gb_error = str(message)
        if self._list_loading:
            return
        if self._list_items:
            # the list still works, so show it instead of the offline demo
            self._show_results([])
            return
        self._show_error(message)

    def _results_text(self):
        # the count, plus whichever source could not be reached
        text = i18n.t("dl.gb.status.results", count=len(self._filtered_items))
        notes = [note for note in (self._gb_error, self._list_error) if note]
        return " · ".join([text] + notes)

    def _show_results(self, items):
        self._gb_loading = False
        self.search_action.setEnabled(True)
        self.source.setEnabled(True)
        self.category.setEnabled(True)
        self.sort.setEnabled(True)
        self.blur_nsfw.setEnabled(True)
        listed = self._list_items if self._uses_list() else []
        for item in listed:
            # the list already knows both, so no page has to be loaded
            self._size_cache[item["mod_id"]] = {
                "size": item["size"], "version": item["version"], "error": ""}
        self._items = list(items) + listed
        self._all_categories.update(
            path for item in self._items
            if (path := _item_category_path(item)))
        selected_category = self.category.currentData() or ""
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem(i18n.t("dl.gb.category.all"), "")
        for name in sorted(self._all_categories, key=str.casefold):
            self.category.addItem(name, name)
        index = self.category.findData(selected_category)
        self.category.setCurrentIndex(index if index >= 0 else 0)
        self.category.blockSignals(False)
        self._apply_filters()

    def _in_source(self, item, source, gb_ids):
        listed = item.get("source") == LIST_SOURCE
        if source:
            return listed == (source == LIST_SOURCE)
        # a mod on both sites shows once, under its GameBanana page
        return not (listed and item["gb_mod_id"] in gb_ids)

    def _apply_filters(self, *_args):
        if self._list_items:
            source = self.source.currentData() or ""
            gb_ids = {str(item.get("mod_id")) for item in self._items}
            items = [item for item in self._items
                     if self._in_source(item, source, gb_ids)]
        else:
            items = self._items
        category = self.category.currentData() or ""
        query = self.search_edit.text().strip().casefold()
        self._filtered_items = [item for item in items
                                if (not category
                                    or _item_category_path(item) == category)
                                and (not query or query in item.get(
                                    "searchable", item.get("name", "")).casefold())]
        order = self.sort.currentData()
        if order == "newest":
            self._filtered_items.sort(
                key=lambda item: item.get("created_at") or 0, reverse=True)
        elif order in ("az", "za"):
            self._filtered_items.sort(
                key=lambda item: item.get("name", "").casefold(),
                reverse=order == "za")
        elif order == "size":
            missing = [str(item["mod_id"]) for item in self._filtered_items
                       if str(item["mod_id"]) not in self._size_cache]
            if missing:
                self.search_action.setEnabled(False)
                self.source.setEnabled(False)
                self.category.setEnabled(False)
                self.sort.setEnabled(False)
                self.set_status(i18n.t("dl.gb.status.sizes_loading"))
                run_in_thread(self, self._load_sizes, missing,
                              on_done=self._finish_size_sort,
                              on_error=self._show_error)
                return
            self._filtered_items.sort(
                key=lambda item: self._size_cache[str(item["mod_id"])]["size"],
                reverse=True)
        else:
            self._filtered_items.sort(
                key=lambda item: item.get("modified_at") or 0, reverse=True)
        self._page, selected = self._keep_place
        self._keep_place = (0, "")
        self._render_page(select_mod_id=selected)

    def _finish_size_sort(self, sizes):
        self._store_sizes(sizes)
        self.search_action.setEnabled(True)
        self.source.setEnabled(True)
        self.category.setEnabled(True)
        self.sort.setEnabled(True)
        self._apply_filters()

    def _change_page(self, delta):
        self._page += delta
        self._render_page()

    # page rendering

    def _render_page(self, select_mod_id=None):
        count = len(self._filtered_items)
        pages = max(1, (count + RESULTS_PER_PAGE - 1) // RESULTS_PER_PAGE)
        self._page = max(0, min(self._page, pages - 1))
        if self.previous_btn is not None:
            self.previous_btn.setEnabled(self._page > 0)
        if self.next_btn is not None:
            self.next_btn.setEnabled(self._page + 1 < pages)
        if self.page_label is not None:
            self.page_label.setText(i18n.t(
                "dl.page.status", current=self._page + 1, total=pages))
        items = self._filtered_items[
            self._page * RESULTS_PER_PAGE:(self._page + 1) * RESULTS_PER_PAGE]
        self._search_generation += 1
        generation = self._search_generation
        wanted = str(select_mod_id or "")
        self._selected_mod_id = ""
        self._profile = None
        self.files.clear()
        self._update_download_state()
        self._clear_gallery(i18n.t("dl.gb.select_images"))
        self._gallery_urls = {}
        self._set_title_state(i18n.t("dl.gb.select_details"), linked=False)
        if self.meta_label is not None:
            self.meta_label.setText("")
        self.description.clear()
        self._preview_urls = {}
        if self.layout_mode == "list":
            self._render_table(items)
        else:
            self._render_cards(items)
        self.set_status(self._results_text())
        missing_sizes = [str(item["mod_id"]) for item in items
                         if str(item["mod_id"]) not in self._size_cache]
        if missing_sizes:
            run_in_thread(self, self._load_sizes, missing_sizes,
                          on_done=lambda result, request_generation=generation:
                          self._show_sizes(result, request_generation),
                          on_error=lambda message, request_generation=generation:
                          self._show_result_error(message, request_generation))
        self._request_images(self._preview_urls.values(),
                             MAX_PREVIEW_IMAGE_BYTES)
        self._refresh_images()
        if items:
            target = wanted if any(
                str(item.get("mod_id")) == wanted for item in items) else str(
                    items[0].get("mod_id") or "")
            if target:
                self._select_mod(target)
                if self.results is not None:
                    row = self._find_result_row(target)
                    if row is not None:
                        self.results.blockSignals(True)
                        self.results.selectRow(row)
                        self.results.blockSignals(False)

    def _render_table(self, items):
        self.results.setSortingEnabled(False)
        self.results.setRowCount(len(items))
        for row, item in enumerate(items):
            mod_id = str(item.get("mod_id") or "")
            preview_url = str(item.get("preview_image_url") or "")
            preview = QTableWidgetItem(
                i18n.t("dl.loading") if preview_url else "—")
            preview.setData(Qt.UserRole, mod_id)
            self.results.setItem(row, 0, preview)
            name = item.get("name") or ""
            if item.get("source") == LIST_SOURCE:
                name += "  ·  GitHub"
            title = QTableWidgetItem(name)
            title.setData(Qt.UserRole, mod_id)
            self.results.setItem(row, 1, title)
            cached = self._size_cache.get(mod_id)
            self.results.setItem(row, 2, QTableWidgetItem(
                (format_size(cached.get("size")) or i18n.t("dl.na"))
                if cached else i18n.t("dl.loading")))
            if cached:
                self.results.item(row, 2).setToolTip(
                    cached.get("error") or i18n.t("dl.gb.size_tooltip"))
            category_path = _item_category_path(item)
            category = QTableWidgetItem(item.get("category") or i18n.t("dl.na"))
            category.setToolTip(category_path)
            self.results.setItem(row, 3, category)
            self.results.setItem(row, 4, QTableWidgetItem(
                item.get("updated_at") or i18n.t("dl.na")))
            if mod_id and preview_url:
                self._preview_urls[mod_id] = preview_url
        self.results.resizeRowsToContents()
        for row in range(self.results.rowCount()):
            self.results.setRowHeight(
                row, PREVIEW_SIZE.height() + PREVIEW_ROW_MARGIN)

    def _render_cards(self, items):
        self._clear_cards()
        cards = []
        for item in items:
            mod_id = str(item.get("mod_id") or "")
            if not mod_id:
                continue
            card = _ModCard(mod_id, item.get("name") or "", self._grid_host)
            card.clicked.connect(self._select_mod)
            if item.get("source") == LIST_SOURCE:
                card.set_source("GitHub")
            cached = self._size_cache.get(mod_id)
            if cached:
                card.set_version(cached.get("version"))
            preview_url = str(item.get("preview_image_url") or "")
            if preview_url:
                self._preview_urls[mod_id] = preview_url
                card.set_loading(True)
            self.cards[mod_id] = card
            cards.append(card)
        self._card_items = cards
        self._layout_card_grid()

    def _card_columns(self):
        return self._normalised_columns(self.layout_mode)

    def _layout_card_grid(self, viewport_width=None):
        if self._grid is None:
            return
        cards = list(self.cards.values())
        columns = self._card_columns()
        spacing = 14 if columns == 2 else 12
        if viewport_width is None:
            host = _stable_grid_width(self._scroll) if self._scroll else 0
        else:
            host = viewport_width
        _fill_card_rows(self._grid, self._grid_host, cards, columns, spacing,
                        host, empty_text=i18n.t("dl.gb.no_mods"))

    def _relayout_cards(self):
        if self.layout_mode != "list" and self.cards:
            self._layout_card_grid()

    def _clear_cards(self):
        self.cards = {}
        if self._grid is not None:
            _clear_card_rows(self._grid)

    def _load_sizes(self, mod_ids):
        fetch = (self.client.fetch_tool_profile if self.kind == "tools"
                 else self.client.fetch_profile)

        def load(mod_id):
            try:
                profile = fetch(mod_id)
                files = (current_tool_files(profile) if self.kind == "tools"
                         else current_files(profile))
                sizes = [int(file.get("size") or 0) for file in files]
                total = sum(sizes) if sizes and all(sizes) else 0
                return mod_id, total, str(profile.get("version") or ""), ""
            except (GBError, TypeError, ValueError) as exc:
                return mod_id, 0, "", str(exc)
        with ThreadPoolExecutor(max_workers=4) as pool:
            return list(pool.map(load, mod_ids))

    def _store_sizes(self, sizes):
        for entry in sizes:
            mod_id, size, version, error = entry
            self._size_cache[mod_id] = {
                "size": int(size or 0), "version": version, "error": error}

    def _show_sizes(self, sizes, generation):
        self._store_sizes(sizes)
        if generation != self._search_generation:
            return
        errors = 0
        for mod_id, size, version, error in sizes:
            errors += bool(error)
            if self.results is not None:
                row = self._find_result_row(mod_id)
                if row is not None:
                    self.results.item(row, 2).setText(
                        format_size(size) or i18n.t("dl.na"))
                    self.results.item(row, 2).setToolTip(
                        error or i18n.t("dl.gb.size_tooltip"))
            card = self.cards.get(mod_id)
            if card is not None:
                card.set_version(version)
        if errors:
            self.set_status(i18n.t("dl.gb.status.sizes_failed", count=errors))

    def _find_result_row(self, mod_id):
        if self.results is None:
            return None
        for row in range(self.results.rowCount()):
            item = self.results.item(row, 1)
            if item is not None and item.data(Qt.UserRole) == mod_id:
                return row
        return None

    # selection and details

    def _selection_changed(self, *_args):
        if self.results is None:
            return
        rows = self.results.selectionModel().selectedRows()
        if not rows:
            return
        mod_id = self.results.item(rows[0].row(), 0).data(Qt.UserRole)
        if mod_id:
            self._select_mod(str(mod_id))

    def _select_mod(self, mod_id):
        mod_id = str(mod_id or "")
        if not mod_id:
            return
        if mod_id == self._selected_mod_id and (
                self._profile is not None or self._profile_loading):
            return
        self._selected_mod_id = mod_id
        self._profile_loading = True
        for card in self.cards.values():
            card.set_selected(card.mod_id == mod_id)
        self._restricted = next(
            (item.get("restricted", True) for item in self._filtered_items
             if str(item.get("mod_id")) == mod_id), True)
        self.files.clear()
        self._profile = None
        self._update_download_state()
        self._clear_gallery(i18n.t("dl.gb.status.images_loading"))
        self._gallery_urls = {}
        self._set_title_state(i18n.t("dl.gb.status.details_loading"),
                              linked=False)
        if self.meta_label is not None:
            self.meta_label.setText("")
        self.description.clear()
        if is_listed(mod_id):
            fetch = self.mod_list.fetch_profile
        else:
            fetch = (self.client.fetch_tool_profile if self.kind == "tools"
                     else self.client.fetch_profile)
        run_in_thread(self, fetch, mod_id,
                      on_done=lambda profile, selected_id=mod_id:
                      self._show_profile(profile, selected_id),
                      on_error=lambda message,
                      request_generation=self._search_generation:
                      self._show_result_error(message, request_generation))

    def _set_title_state(self, text, linked):
        self.title.setText(text)
        self.title.setProperty("link", "true" if linked else "false")
        _repolish(self.title)
        if linked:
            self.title.setCursor(Qt.PointingHandCursor)
            self.title.setToolTip(i18n.t(
                "menu.open_github_release" if is_listed(self._selected_mod_id)
                else "dl.gb.open_page"))
        else:
            self.title.unsetCursor()
            self.title.setToolTip("")

    def _open_mod_link(self):
        if self._is_demo():
            return
        if self._profile and self._profile.get("source") == LIST_SOURCE:
            open_external_url(self._profile["page_url"])
            return
        if not self._profile or not self._selected_mod_id.isdigit():
            return
        host = ("https://gamebanana.com/tools/%s"
                if self._profile.get("kind") == "tool"
                else "https://gamebanana.com/mods/%s")
        open_external_url(host % self._selected_mod_id)

    def _show_profile(self, profile, selected_id):
        if selected_id != self._selected_mod_id:
            return
        self._profile = profile
        self._profile_loading = False
        self._restricted = self._restricted or profile.get("restricted", True)
        self._set_title_state(profile.get("name") or i18n.t("dl.gb.unknown_mod"),
                              linked=not self._is_demo())
        is_tool = profile.get("kind") == "tool"
        if self.meta_label is not None:
            files = (current_tool_files(profile) if is_tool
                     else current_files(profile))
            sizes = [int(file.get("size") or 0) for file in files]
            total = sum(sizes) if sizes and all(sizes) else 0
            version = profile.get("version") or ""
            category_path = _category_path(profile.get("category"),
                                           profile.get("super_category"))
            bits = [
                _meta_slot(i18n.t("dl.meta.by"), profile.get("author")),
                _meta_slot("", github_catalog_version(version) if version else ""),
                _meta_slot("", format_size(total) if total else ""),
                _meta_slot("", category_path),
                _meta_slot(i18n.t("dl.meta.updated"), profile.get("updated_at")),
            ]
            tags = list(profile.get("tags") or [])
            if tags:
                bits.append(_meta_slot(i18n.t("dl.meta.tags"),
                                       ", ".join(str(tag) for tag in tags)))
            self.meta_label.setText(" · ".join(bits))
        description_html = (
            profile.get("text") or profile.get("description") or
            i18n.t("dl.gb.no_description"))
        self.description.setHtml(_safe_html(strip_marker(description_html)))
        image_urls = profile.get("screenshot_urls") or []
        if image_urls:
            self._gallery_urls = {"image-%d" % index: url
                                  for index, url in enumerate(image_urls)}
            self._request_images(image_urls, MAX_IMAGE_BYTES)
            self._refresh_images()
        else:
            self._clear_gallery(i18n.t("dl.gb.no_images"))
        reason = check_tool_profile(profile) if is_tool else check_profile(profile)
        listed = profile.get("source") == LIST_SOURCE
        module = listed and is_recomp_module(profile)
        archive = archive_kind(profile["asset"]["name"]) if listed else ""
        blocked = ("dl.gb.list_module_zip" if module and archive != "zip" else
                   "dl.gb.list_rar" if reason and archive == "rar" else "")
        if blocked:
            reason = i18n.t(blocked)
            self.file_hint.setText(
                '%s <a href="page" style="color: %s;">%s</a>' % (
                    escape(reason), theme.token("link"),
                    escape(i18n.t("menu.open_github_release"))))
            self.set_status(reason)
            return
        if reason:
            self.file_hint.setText(reason)
            self.set_status(reason)
            return
        usable = current_tool_files(profile) if is_tool else current_files(profile)
        prompt = i18n.t("dl.gb.prompt.import" if is_tool
                        else "dl.gb.prompt.install")
        if module:
            prompt = i18n.t("dl.gb.list_module") + "\n" + prompt
        if self.layout_mode == "list":
            self.file_hint.setText(prompt)
        else:
            self.file_hint.setText(
                prompt if usable else i18n.t("dl.gb.no_files"))
        for index, file in enumerate(usable):
            size = format_size(file.get("size"))
            label = ((file.get("name") or i18n.t("dl.unnamed_file"))
                     + "  ·  " + (size or i18n.t("dl.na")))
            item = QListWidgetItem(label, self.files)
            item.setData(Qt.UserRole, str(file.get("id") or ""))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if index == 0 else Qt.Unchecked)
        if not usable and self.layout_mode == "list":
            self.file_hint.setText(i18n.t("dl.gb.no_files"))
        self.set_status(self._results_text())
        self._update_download_state()

    def _checked_file_ids(self):
        if self._profile is None or self.files is None:
            return []
        return [self.files.item(i).data(Qt.UserRole)
                for i in range(self.files.count())
                if self.files.item(i).checkState() == Qt.Checked]

    def _update_download_state(self, *_args):
        self.options_changed.emit()

    def add_to_queue(self):
        file_ids = self._checked_file_ids()
        if not file_ids:
            return
        for index in range(self.files.count()):
            self.files.item(index).setCheckState(Qt.Unchecked)
        is_tool = (self.kind == "tools"
                   or (self._profile or {}).get("kind") == "tool")
        if self._profile.get("source") == LIST_SOURCE:
            # same request, checksum and record as the GitHub side's files
            release = {"tag": self._profile["tag"],
                       "html_url": self._profile["page_url"]}
            self.github_requested.emit([GitHubPane._request_for(
                {"role": "install", "asset": self._profile["asset"]},
                release, self._profile)])
        elif is_tool:
            self.tool_requested.emit(self._selected_mod_id, file_ids)
        else:
            self.add_requested.emit(self._selected_mod_id, file_ids)
        self._update_download_state()

    def _show_error(self, message):
        self.search_action.setEnabled(True)
        self.source.setEnabled(True)
        self.category.setEnabled(True)
        self.sort.setEnabled(True)
        self.blur_nsfw.setEnabled(True)
        self.set_status(str(message))
        if not self._is_demo() and is_unreachable_message(message):
            # the dialog may swap in the offline bootleg catalog
            self.offlineFallback.emit()

    def _show_result_error(self, message, generation):
        if generation == self._search_generation:
            self._profile_loading = False
            self.set_status(str(message))

    # images

    def _request_images(self, urls, limit):
        keys = {(url, limit) for url in urls if url}
        keys -= self._image_cache.keys()
        keys -= self._image_pending
        if not keys:
            return
        self._image_pending.update(keys)

        def failed(message):
            self._image_pending.difference_update(keys)
            self.set_status(str(message))

        listed = {key for key in keys
                  if self.mod_list is not None and is_list_image(key[0])}
        for client, batch in ((self.client, keys - listed),
                              (self.mod_list, listed)):
            if batch:
                run_worker(self, _ImageWorker(client, batch),
                           on_progress=self._image_loaded, on_error=failed)

    def _image_loaded(self, result):
        key, data, error = result
        self._image_pending.discard(key)
        self._image_cache[key] = (data, error)
        self._refresh_images()
        if error and (key[0] in self._preview_urls.values()
                      or key[0] in self._gallery_urls.values()):
            self.set_status(i18n.t("dl.image.load_failed", error=error))

    def _refresh_images(self, *_args):
        # previews in the grid/table
        if self.layout_mode == "list" and self.results is not None:
            for mod_id, url in self._preview_urls.items():
                data, _error = self._image_cache.get(
                    (url, MAX_PREVIEW_IMAGE_BYTES), (None, ""))
                if not data:
                    continue
                row = self._find_result_row(mod_id)
                if row is None:
                    continue
                try:
                    image = _image_from_bytes(data, PREVIEW_SIZE)
                except ValueError:
                    continue
                restricted = next(
                    (item.get("restricted", True)
                     for item in self._filtered_items
                     if str(item.get("mod_id")) == mod_id), True)
                if restricted and self.blur_nsfw.isChecked():
                    image = _blur_image(image)
                preview = self.results.item(row, 0)
                preview.setText("")
                preview.setIcon(QIcon(QPixmap.fromImage(image)))
                preview.setToolTip(i18n.t("dl.gb.preview_tip"))
        elif self.cards:
            for mod_id, card in self.cards.items():
                url = self._preview_urls.get(mod_id)
                if not url:
                    continue
                data, _error = self._image_cache.get(
                    (url, MAX_PREVIEW_IMAGE_BYTES), (None, ""))
                if not data:
                    continue
                try:
                    image = _image_from_bytes(data, QSize(720, 420))
                except ValueError:
                    continue
                restricted = next(
                    (item.get("restricted", True)
                     for item in self._filtered_items
                     if str(item.get("mod_id")) == mod_id), True)
                if restricted and self.blur_nsfw.isChecked():
                    image = _blur_image(image)
                card.set_image(image)
        self._refresh_gallery()

    def _refresh_gallery(self):
        if not self._gallery_urls:
            return
        images = {}
        missing = False
        for key, url in self._gallery_urls.items():
            cached = self._image_cache.get((url, MAX_IMAGE_BYTES))
            if cached is None:
                missing = True
                continue
            if cached[0]:
                images[key] = cached[0]
        if not images and missing:
            return
        if not images:
            self._clear_gallery(i18n.t("dl.gb.images_failed"))
            return
        self._gallery_images = images
        self._apply_gallery_images()

    def _apply_gallery_images(self):
        keys = [key for key in self._gallery_urls if key in self._gallery_images]
        self._gallery_keys = keys
        if not keys:
            return
        if self.layout_mode == "list":
            self._build_gallery_thumbnails(keys)
            return
        pixmaps = []
        for key in keys:
            try:
                image = _image_from_bytes(self._gallery_images[key],
                                          _IMAGE_CACHE_LIMIT)
            except ValueError:
                continue
            if self._restricted and self.blur_nsfw.isChecked():
                image = _blur_image(image)
            pixmaps.append(QPixmap.fromImage(image))
        self.carousel.set_pixmaps(pixmaps)
        if not pixmaps:
            self._clear_gallery(i18n.t("dl.gb.images_failed"))
        else:
            self.gallery_hint.setText("")

    def _build_gallery_thumbnails(self, keys):
        while self.gallery_layout.count():
            entry = self.gallery_layout.takeAt(0)
            widget = entry.widget()
            if widget is not None:
                widget.deleteLater()
        added = 0
        for key in keys:
            try:
                image = _image_from_bytes(self._gallery_images[key],
                                          QSize(144, 80))
            except ValueError:
                continue
            if self._restricted and self.blur_nsfw.isChecked():
                image = _blur_image(image)
            thumbnail = _ClickableLabel(self.gallery)
            thumbnail.setPixmap(QPixmap.fromImage(image))
            ui_scale.set_fixed(thumbnail, w=148, h=88)
            thumbnail.setAlignment(Qt.AlignCenter)
            thumbnail.setCursor(Qt.PointingHandCursor)
            thumbnail.setToolTip(i18n.t("dl.gb.thumb_tip"))
            thumbnail.clicked.connect(
                lambda image_key=key:
                self._show_full_image(image_key, self._selected_mod_id))
            self.gallery_layout.addWidget(thumbnail)
            added += 1
        self.gallery_layout.addStretch(1)
        self.gallery_hint.setText(
            i18n.t("dl.gb.gallery_tip") if added else
            i18n.t("dl.gb.no_images"))

    def _carousel_index_changed(self, index, count):
        for position, dot in enumerate(self.dot_labels):
            visible = position < min(count, len(self.dot_labels))
            dot.setVisible(visible)
            if visible:
                colour = (theme.token("accent") if position == index
                          else theme.token("divider"))
                dot.setStyleSheet(
                    "background: transparent; color: %s;" % colour)

    def _clear_gallery(self, hint):
        self._gallery_images = {}
        self._gallery_keys = []
        if self.carousel is not None:
            self.carousel.set_pixmaps([])
        if self.gallery_layout is not None:
            while self.gallery_layout.count():
                entry = self.gallery_layout.takeAt(0)
                widget = entry.widget()
                if widget is not None:
                    widget.deleteLater()
        if self.gallery_hint is not None:
            self.gallery_hint.setText(hint)

    def _open_full_at(self, index):
        if 0 <= index < len(self._gallery_keys):
            self._show_full_image(self._gallery_keys[index],
                                  self._selected_mod_id)

    def _show_full_image(self, image_key, selected_id):
        if selected_id != self._selected_mod_id:
            return
        if self._restricted and self.blur_nsfw.isChecked():
            self.set_status(i18n.t("dl.gb.blur_block"))
            return
        data = self._gallery_images.get(image_key)
        if not data:
            return
        try:
            image = _image_from_bytes(data, QSize(1020, 660))
        except ValueError as exc:
            self.set_status(str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(self._profile.get("name", "")
                              if self._profile else "")
        dialog.resize(1100, 760)
        layout = QVBoxLayout(dialog)
        label = QLabel(dialog)
        label.setAlignment(Qt.AlignCenter)
        label.setPixmap(QPixmap.fromImage(image))
        layout.addWidget(label, 1)
        close = QPushButton(i18n.t("dialog.common.close"), dialog)
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignRight)
        dialog.exec()

    # description minimise

    def _toggle_description(self):
        self._desc_collapsed = not self._desc_collapsed
        self.prefs["desc_minimised"] = self._desc_collapsed
        if self._save_prefs is not None:
            self._save_prefs(self.prefs)
        self._apply_description_state()

    def _apply_description_state(self):
        if self.layout_mode == "list" or self.description is None:
            return
        if self._desc_collapsed:
            metrics = QFontMetrics(self.description.font())
            self.description.setFixedHeight(
                metrics.lineSpacing() * DESC_COLLAPSED_LINES + 14)
            self.desc_toggle.setText(i18n.t("dl.desc.expand"))
            self._rail_box.setStretchFactor(self.description, 0)
            ui_scale.set_limits(self.files, min_h=0)
            ui_scale.set_limits(self.files, max_h=16777215)
            self._rail_box.setStretchFactor(self.files, 1)
        else:
            ui_scale.set_limits(self.description, min_h=60)
            ui_scale.set_limits(self.description, max_h=16777215)
            self.desc_toggle.setText(i18n.t("dl.desc.minimise"))
            self._rail_box.setStretchFactor(self.description, 1)
            self.files.setFixedHeight(OPTIONS_HEIGHT)
            self._rail_box.setStretchFactor(self.files, 0)

    def cancel(self):
        self._search_generation += 1
        self._list_generation += 1
        self._selected_mod_id = ""
        if self.carousel is not None:
            self.carousel.hide()


def github_catalog_version(version):
    text = str(version or "").strip()
    if not text:
        return ""
    return text if text[:1].lower() == "v" else "v" + text


def _inline_markdown(text):
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    return text


def release_notes_html(markdown):
    # small markdown subset, then the same safe-HTML filter GameBanana uses
    text = str(markdown or "").replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        return ""
    lines = []
    in_code = False
    for raw in text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            lines.append("<pre>%s</pre>" % escape(raw))
            continue
        if not stripped:
            continue
        if re.match(r"^</?(details|summary)\b", stripped):
            continue
        heading = re.match(r"^#{1,6}\s+(.*)$", stripped)
        if heading:
            lines.append("<h4>%s</h4>" % _inline_markdown(
                escape(heading.group(1))))
            continue
        if stripped.startswith(("- ", "* ")):
            lines.append("<p>• %s</p>" % _inline_markdown(
                escape(stripped[2:].strip())))
            continue
        if stripped.startswith(">"):
            stripped = stripped.lstrip("> ").strip()
        lines.append("<p>%s</p>" % _inline_markdown(escape(stripped)))
    return _safe_html("\n".join(lines))


class GitHubPane(QWidget):
    github_requested = Signal(object)
    status_changed = Signal(str)
    options_changed = Signal()
    demoFallback = Signal()

    def __init__(self, parent, token, sources, save_sources, prefs,
                 save_prefs, client=None):
        super().__init__(parent)
        self.token = str(token or "")
        self.client = (client if client is not None
                       else GitHubClient(self.token))
        self.sources = list(sources or [])
        self._save_sources = save_sources
        self.prefs = prefs
        self._save_prefs = save_prefs
        self._releases = []
        self._all_releases = []
        self._source = None
        self._cover = b""
        self._selected_tag = ""
        self._generation = 0
        self._loading = False
        self._status_text = ""
        self._options_preferred_height = OPTIONS_HEIGHT
        self._option_rows = []
        self._option_item_heights = []
        ui_scale._register(self, self._update_option_heights)
        self._active_threads = []
        self._desc_collapsed = bool(prefs.get("desc_minimised", False))
        self.layout_mode = GameBananaPane._normalised_layout(
            prefs.get("layout"))
        self.cards = {}
        self.results = None
        self.description = None
        self.title = None
        self.meta_label = None
        self.carousel = None
        self.file_hint = None
        self.desc_toggle = None
        self.desc_head_widgets = []
        self.notes_box = None
        self.options = None
        self.footer = None
        self.dot_labels = []
        self.gallery_hint = None
        self._scroll = None
        self._grid = None
        self._grid_host = None
        self._rail_box = None
        self._resize_watcher = None

        # bar lives in the dialog header row, like the GameBanana one
        self.toolbar = _FlowHost(self)
        toolbar = self.toolbar.flow
        ui_scale.set_margins(toolbar, 0, 0, 0, 0)
        ui_scale.set_spacing(toolbar, 8)
        toolbar.addWidget(QLabel(i18n.t("dl.gh.repository"), self.toolbar))
        self.repo_combo = QComboBox(self.toolbar)
        ui_scale.set_limits(self.repo_combo, min_w=360)
        toolbar.addWidget(self.repo_combo, 1)
        self.add_btn = QPushButton(i18n.t("dl.gh.add_repo"), self.toolbar)
        self.add_btn.clicked.connect(self._add_repository)
        toolbar.addWidget(self.add_btn)
        self.pre_releases = QCheckBox(i18n.t("dl.gh.prereleases"),
                                      self.toolbar)
        self.pre_releases.toggled.connect(self._render_releases)
        toolbar.addWidget(self.pre_releases)
        toolbar.addStretch(1)
        root = QVBoxLayout(self)
        ui_scale.set_margins(root, 0, 0, 0, 0)
        self._body_holder = QVBoxLayout()
        ui_scale.set_margins(self._body_holder, 0, 0, 0, 0)
        root.addLayout(self._body_holder, 1)
        self.body = None
        self._fill_source_combo()
        self._rebuild_body()
        self._refresh_source_choice()

    # sources

    def _fill_source_combo(self):
        self.repo_combo.blockSignals(True)
        self.repo_combo.clear()
        for source in self.sources:
            self.repo_combo.addItem("%s — %s/%s" % (
                source.get("name") or source["repo"],
                source["owner"], source["repo"]))
        wanted = str(self.prefs.get("gh_source") or "")
        index = 0
        for position, source in enumerate(self.sources):
            key = "%s/%s" % (source["owner"], source["repo"])
            if key.lower() == wanted.lower():
                index = position
                break
        if self.sources:
            self.repo_combo.setCurrentIndex(index)
        self.repo_combo.blockSignals(False)
        self._refresh_source_choice()

    def _refresh_source_choice(self):
        # the checkbox blurb is only useful where prereleases exist
        source = self.current_source()
        if source:
            self.pre_releases.setVisible(True)

    def current_source(self):
        index = self.repo_combo.currentIndex()
        if 0 <= index < len(self.sources):
            return self.sources[index]
        return None

    def _add_repository(self):
        url = dialogs.ask_text(
            self, i18n.t("dl.gh.add_repo.title"),
            i18n.t("dl.gh.add_repo.prompt"))
        if not url:
            return
        parsed = parse_repo(url)
        if not parsed:
            dialogs.error(self, i18n.t("error.title.add_repository"),
                          i18n.t("error.msg.github_repo_link_invalid"))
            return
        for source in self.sources:
            if (source["owner"].lower() == parsed["owner"].lower()
                    and source["repo"].lower() == parsed["repo"].lower()):
                self.repo_combo.setCurrentIndex(self.sources.index(source))
                return
        source = {"owner": parsed["owner"], "repo": parsed["repo"],
                  "name": parsed["repo"], "kind": "mod", "builtin": False}
        self.sources.append(source)
        if self._save_sources is not None:
            self._save_sources(self.sources)
        self._fill_source_combo()
        self.repo_combo.setCurrentIndex(len(self.sources) - 1)

    def _on_source_changed(self, _index):
        source = self.current_source()
        if source is None:
            return
        self.prefs["gh_source"] = "%s/%s" % (source["owner"], source["repo"])
        if self._save_prefs is not None:
            self._save_prefs(self.prefs)
        self.load_repo()

    def start(self):
        if self.repo_combo.count() and not self._all_releases and \
                not self._loading:
            self.load_repo()

    def load_repo(self):
        source = self.current_source()
        if source is None:
            return
        self._generation += 1
        self._loading = True
        generation = self._generation
        self.set_status(i18n.t("dl.gh.status.demo_loading")
                        if self._is_demo() else i18n.t("dl.gh.status.loading"))
        self._all_releases = []
        self._releases = []
        self._clear_cards()
        if self.results is not None:
            self.results.setRowCount(0)
        run_in_thread(
            self, self._fetch_repo, dict(source),
            on_done=lambda payload, request_generation=generation:
            self._show_repo(payload, request_generation),
            on_error=lambda message, request_generation=generation:
            self._show_repo_error(message, request_generation))

    def _is_demo(self):
        # the offline bootleg releases stand in for the live client
        return bool(getattr(self.client, "is_demo", False))

    def _fetch_repo(self, source):
        releases = self.client.list_releases(source["owner"], source["repo"])
        cover = b""
        try:
            cover = self._fetch_cover(source["owner"], source["repo"])
        except Exception:
            cover = b""
        return {"source": source, "releases": releases, "cover": cover}

    def _fetch_cover(self, owner, repo):
        # the demo client draws its own cover instead of githubassets
        if self._is_demo():
            return self.client.cover_image(owner, repo)
        return self._fetch_site_cover(owner, repo)

    @staticmethod
    def _fetch_site_cover(owner, repo):
        import urllib.request
        from ..network import https_context
        url = "https://opengraph.githubassets.com/1/%s/%s" % (owner, repo)
        request = urllib.request.Request(url, headers={
            "User-Agent": "dreamSort (mod manager)"})
        with urllib.request.urlopen(request, timeout=15,
                                    context=https_context()) as response:
            return response.read(2 * 1024 * 1024)

    def _show_repo(self, payload, generation):
        if generation != self._generation:
            return
        self._loading = False
        self._source = payload["source"]
        self._all_releases = payload["releases"]
        self._cover = payload["cover"]
        self._render_releases()

    def _show_repo_error(self, message, generation):
        if generation != self._generation:
            return
        self._loading = False
        self.set_status(str(message))
        if not self._is_demo() and is_unreachable_message(message):
            # the dialog may swap in the offline bootleg releases
            self.demoFallback.emit()

    def _render_releases(self, *_args):
        include_pre = self.pre_releases.isChecked()
        self._releases = [release for release in self._all_releases
                          if include_pre or not release.get("prerelease")]
        self._releases.sort(key=lambda release: release.get("published_at") or "",
                            reverse=True)
        self._selected_tag = ""
        self._clear_cards()
        self._render_release_view()
        self.set_status(i18n.t("dl.gh.status.releases",
                               count=len(self._releases)))
        if self._releases:
            self._select_release(self._releases[0]["tag"])
        else:
            self.title.setText(i18n.t("dl.gh.no_releases"))
            self.meta_label.setText("")
            self._populate_options(None)

    def _render_release_view(self):
        source = self._source or {}
        name = source.get("name") or source.get("repo") or ""
        if self.layout_mode == "list":
            self.results.setRowCount(len(self._releases))
            for row, release in enumerate(self._releases):
                title = QTableWidgetItem(
                    release.get("name") or release.get("tag") or "")
                title.setData(Qt.UserRole, release.get("tag") or "")
                self.results.setItem(row, 0, title)
                self.results.setItem(row, 1, QTableWidgetItem(
                    release.get("tag") or ""))
                self.results.setItem(row, 2, QTableWidgetItem(
                    release.get("published_at") or ""))
                self.results.setItem(row, 3, QTableWidgetItem(
                    "%d" % len(release.get("assets") or [])))
            self.results.resizeRowsToContents()
            return
        for release in self._releases:
            tag = release.get("tag") or ""
            badge = tag + (i18n.t("dl.gh.pre_badge")
                           if release.get("prerelease") else "")
            card = _ModCard(tag, name, self._grid_host)
            card.set_version(badge)
            if self._cover:
                try:
                    image = _image_from_bytes(self._cover, QSize(720, 420))
                    card.set_image(image)
                except ValueError:
                    pass
            card.clicked.connect(self._select_release)
            self.cards[tag] = card
        self._layout_release_grid()

    def _layout_release_grid(self):
        if self._grid is None:
            return
        cards = list(self.cards.values())
        columns = GameBananaPane._normalised_columns(self.layout_mode)
        spacing = 14 if columns == 2 else 12
        host = _stable_grid_width(self._scroll) if self._scroll else 0
        _fill_card_rows(self._grid, self._grid_host, cards, columns, spacing,
                        host)

    def _relayout_cards(self):
        if self.layout_mode != "list" and self.cards:
            self._layout_release_grid()

    def _clear_cards(self):
        self.cards = {}
        if self._grid is not None:
            _clear_card_rows(self._grid)

    # layout shell

    def _clear_body(self):
        if self.body is not None:
            self._body_holder.removeWidget(self.body)
            self.body.hide()
            self.body.deleteLater()
            self.body = None
        self.cards = {}
        self.results = None
        self.description = None
        self.title = None
        self.meta_label = None
        self.carousel = None
        self.file_hint = None
        self.desc_toggle = None
        self.notes_box = None
        self.options = None
        self.footer = None
        self.dot_labels = []
        self.gallery_hint = None
        self._scroll = None
        self._grid = None
        self._grid_host = None
        self._rail_box = None
        self._option_rows = []

    def _rebuild_body(self):
        self._clear_body()
        self.body = QWidget(self)
        splitter = _PanelSplitter(Qt.Horizontal, self.body)
        ui_scale.set_handle_width(splitter, 6)
        splitter.setChildrenCollapsible(False)
        if self.layout_mode == "list":
            left = QWidget(splitter)
            left_box = QVBoxLayout(left)
            ui_scale.set_margins(left_box, 0, 0, 0, 0)
            self.results = QTableWidget(0, 4, left)
            self.results.setHorizontalHeaderLabels((
                i18n.t("dl.gh.col.release"), i18n.t("dl.gh.col.tag"),
                i18n.t("dl.gh.col.published"), i18n.t("dl.gh.col.assets")))
            self.results.setSelectionBehavior(QAbstractItemView.SelectRows)
            self.results.setSelectionMode(QAbstractItemView.SingleSelection)
            self.results.setEditTriggers(QAbstractItemView.NoEditTriggers)
            self.results.verticalHeader().hide()
            self.results.horizontalHeader().setStretchLastSection(False)
            self.results.setColumnWidth(0, 260)
            self.results.setColumnWidth(1, 110)
            self.results.setColumnWidth(2, 120)
            self.results.itemSelectionChanged.connect(
                self._table_selection_changed)
            left_box.addWidget(self.results, 1)
            splitter.addWidget(left)
        else:
            left = QWidget(splitter)
            left_box = QVBoxLayout(left)
            ui_scale.set_margins(left_box, 0, 0, 0, 0)
            self._scroll = QScrollArea(left)
            self._scroll.setWidgetResizable(True)
            self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            host = QWidget(self._scroll)
            self._grid_host = host
            self._grid = QVBoxLayout(host)
            ui_scale.set_margins(self._grid, 2, 2, 6, 2)
            self._scroll.setWidget(host)
            left_box.addWidget(self._scroll, 1)
            splitter.addWidget(left)
            self._resize_watcher = _ResizeWatcher(self._relayout_cards, self)
            self._scroll.viewport().installEventFilter(self._resize_watcher)

        rail = QWidget(splitter)
        rail_box = QVBoxLayout(rail)
        ui_scale.set_margins(rail_box, 10, 0, 0, 3)
        ui_scale.set_spacing(rail_box, 8)
        self._rail_box = rail_box
        self.carousel = ImageCarousel(rail)
        self.carousel.image_clicked.connect(lambda _index: None)
        rail_box.addWidget(self.carousel)
        dots_row = QHBoxLayout()
        ui_scale.set_spacing(dots_row, 3)
        self.dot_labels = []
        for _index in range(12):
            dot = QLabel("●", rail)
            dot.setStyleSheet("background: transparent; color: %s;"
                              % theme.token("divider"))
            dot.setVisible(False)
            dots_row.addWidget(dot)
            self.dot_labels.append(dot)
        self.gallery_hint = QLabel("", rail)
        self.gallery_hint.setObjectName("mutedLabel")
        dots_row.addWidget(self.gallery_hint)
        dots_row.addStretch(1)
        self._dots_row = dots_row
        rail_box.addLayout(dots_row)

        title_card = QFrame(rail)
        title_card.setObjectName("railCard")
        title_box = QVBoxLayout(title_card)
        ui_scale.set_margins(title_box, 12, 8, 12, 8)
        ui_scale.set_spacing(title_box, 2)
        self.title = _ClickableLabel(title_card)
        self.title.setObjectName("railTitle")
        self.title.setProperty("link", "true")
        self.title.setWordWrap(True)
        self.title.clicked.connect(self._open_release_page)
        title_box.addWidget(self.title)
        self.meta_label = QLabel("", title_card)
        self.meta_label.setObjectName("mutedLabel")
        self.meta_label.setWordWrap(True)
        title_box.addWidget(self.meta_label)
        rail_box.addWidget(title_card)

        # description / release notes, same minimisable box as GameBanana
        head = QHBoxLayout()
        ui_scale.set_margins(head, 2, 0, 2, 0)
        self._notes_caption = QLabel(i18n.t("dl.gh.notes"), rail)
        self._notes_caption.setObjectName("optionHeader")
        head.addWidget(self._notes_caption)
        head.addStretch(1)
        self.desc_toggle = QPushButton(rail)
        self.desc_toggle.setObjectName("linkBtn")
        self.desc_toggle.setCursor(Qt.PointingHandCursor)
        self.desc_toggle.clicked.connect(self._toggle_description)
        head.addWidget(self.desc_toggle)
        rail_box.addLayout(head)
        self.notes_box = QTextBrowser(rail)
        self.notes_box.setOpenLinks(False)
        self.notes_box.setOpenExternalLinks(False)
        self.notes_box.setSizePolicy(QSizePolicy.Expanding,
                                     QSizePolicy.Expanding)
        rail_box.addWidget(self.notes_box, 1)
        rail_box.setStretchFactor(self.notes_box, 1)

        heading = QLabel(i18n.t("dl.options.heading"), rail)
        heading.setObjectName("sectionHeading")
        rail_box.addWidget(heading)
        self.file_hint = QLabel("", rail)
        self.file_hint.setObjectName("optionHint")
        self.file_hint.setWordWrap(True)
        rail_box.addWidget(self.file_hint)
        self.options = QListWidget(rail)
        self.options.setObjectName("optionList")
        self.options.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.options.setFocusPolicy(Qt.NoFocus)
        self.options.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        rail_box.addWidget(self.options, 0)
        self.footer = QLabel("", rail)
        self.footer.setObjectName("mutedLabel")
        self.footer.setWordWrap(True)
        rail_box.addWidget(self.footer)

        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([760, 520])
        body_layout = QVBoxLayout(self.body)
        ui_scale.set_margins(body_layout, 0, 0, 0, 0)
        body_layout.addWidget(splitter)
        self._body_holder.addWidget(self.body)
        self._apply_notes_state()
        if self._releases:
            self._render_release_view()
            if self._selected_tag:
                self._select_release(self._selected_tag)

    def _toggle_description(self):
        self._desc_collapsed = not self._desc_collapsed
        self.prefs["desc_minimised"] = self._desc_collapsed
        if self._save_prefs is not None:
            self._save_prefs(self.prefs)
        self._apply_notes_state()

    def _apply_notes_state(self):
        if self.layout_mode == "list" or self.notes_box is None:
            return
        self.desc_toggle.setText(i18n.t("dl.desc.expand")
                                 if self._desc_collapsed
                                 else i18n.t("dl.desc.minimise"))
        self._fit_rail()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_rail()

    def _fit_rail(self):
        # options take their natural height first, the notes box gets the rest
        if self.layout_mode == "list" or self.options is None:
            return
        rail = self._rail_box.parentWidget() if self._rail_box else None
        if rail is None:
            return
        available = rail.height()
        if available <= 0:
            return
        other = 0
        layout = self._rail_box
        for index in range(layout.count()):
            item = layout.itemAt(index)
            widget = item.widget()
            if widget is None:
                other += max(item.sizeHint().height(), 0)
                continue
            if widget in (self.notes_box, self.options):
                continue
            if widget.isHidden():
                continue
            if (widget.minimumHeight() == widget.maximumHeight()
                    and widget.minimumHeight() > 0):
                other += widget.minimumHeight()
                continue
            hint = max(widget.sizeHint().height(),
                       widget.minimumSizeHint().height(), 0)
            live = widget.height()
            if 0 < live < 16000000:
                other += max(live, widget.minimumHeight())
            else:
                other += max(hint, widget.minimumHeight())
        other += layout.spacing() * max(layout.count() - 1, 0) + 4
        room = max(OPTIONS_HEIGHT, available - other)
        metrics = QFontMetrics(self.notes_box.font())
        collapsed_h = metrics.lineSpacing() * DESC_COLLAPSED_LINES + 14
        notes_visible = not self.notes_box.isHidden()
        if self._desc_collapsed:
            if notes_visible:
                self.notes_box.setFixedHeight(collapsed_h)
                room_after = max(OPTIONS_HEIGHT, room - collapsed_h)
            else:
                room_after = room
            self.options.setFixedHeight(room_after)
        else:
            notes_min = 46 if notes_visible else 0
            options_h = min(self._options_preferred_height,
                            max(OPTIONS_HEIGHT, room - notes_min))
            self.options.setFixedHeight(options_h)
            if notes_visible:
                ui_scale.set_limits(self.notes_box, min_h=46)
                ui_scale.set_limits(self.notes_box, max_h=16777215)

    # release selection

    def _table_selection_changed(self):
        if self.results is None:
            return
        rows = self.results.selectionModel().selectedRows()
        if not rows:
            return
        item = self.results.item(rows[0].row(), 0)
        if item is not None:
            self._select_release(str(item.data(Qt.UserRole) or ""))

    def _select_release(self, tag):
        tag = str(tag or "")
        release = next((item for item in self._releases
                        if str(item.get("tag") or "") == tag), None)
        if release is None:
            return
        self._selected_tag = tag
        for card_tag, card in self.cards.items():
            card.set_selected(card_tag == tag)
        if self.results is not None:
            for row in range(self.results.rowCount()):
                item = self.results.item(row, 0)
                if item is not None and str(item.data(Qt.UserRole)) == tag:
                    self.results.blockSignals(True)
                    self.results.selectRow(row)
                    self.results.blockSignals(False)
                    break
        self._populate_rail(release)

    def _populate_rail(self, release):
        source = self._source or {}
        owner, repo = source.get("owner") or "", source.get("repo") or ""
        name = release.get("name") or ""
        tag = release.get("tag") or ""
        if not name or name == tag:
            name = "%s %s" % (source.get("name") or repo, tag.lstrip("v"))
        self.title.setText(name)
        self.title.setProperty("link",
                               "false" if self._is_demo() else "true")
        _repolish(self.title)
        repo_name = "%s/%s" % (owner, repo) if (owner or repo) else ""
        published = str(release.get("published_at") or "")[:10]
        bits = [
            _meta_slot("", repo_name),
            _meta_slot("", tag),
            _meta_slot("", published),
        ]
        self.meta_label.setText(" · ".join(bits))

        # cover image
        if self.carousel is not None:
            if self._cover:
                try:
                    image = _image_from_bytes(self._cover, _IMAGE_CACHE_LIMIT)
                    self.carousel.set_pixmaps([QPixmap.fromImage(image)])
                    self.gallery_hint.setText("")
                except ValueError:
                    self.carousel.set_pixmaps([])
            else:
                self.carousel.set_pixmaps([])
                self.gallery_hint.setText("")

        notes = release_notes_html(release.get("body"))
        self._notes_caption.setVisible(bool(notes))
        self.desc_toggle.setVisible(bool(notes))
        self.notes_box.setVisible(bool(notes))
        if notes:
            self.notes_box.setHtml(notes)
        else:
            self.notes_box.clear()
        self._apply_notes_state()
        QTimer.singleShot(0, self._fit_rail)
        self._populate_options(release)

    def _populate_options(self, release):
        self.options.clear()
        self._option_rows = []
        self._option_item_heights = []
        if release is None:
            self.file_hint.setText("")
            self.file_hint.setVisible(False)
            self.footer.setText("")
            self.options_changed.emit()
            return
        source = self._source or {}
        rows = github_catalog.release_options(release, source)
        for row in rows:
            item = QListWidgetItem(self.options)
            widget = QWidget(self.options)
            widget.setStyleSheet("background: transparent;")
            box = QHBoxLayout(widget)
            ui_scale.set_margins(box, 6, 3, 8, 3)
            ui_scale.set_spacing(box, 8)
            if row["role"] == "header":
                label = QLabel(row["title"], widget)
                label.setObjectName("optionHeader")
                box.addWidget(label)
                self._option_item_heights.append((item, 26))
                self.options.setItemWidget(item, widget)
                self._option_rows.append((row, None))
                continue
            check = QCheckBox(widget)
            enabled = row["role"] in ("install", "save", "portable", "tool")
            check.setChecked(bool(row.get("checked")) and enabled)
            check.setEnabled(enabled)
            check.toggled.connect(self._options_changed)
            box.addWidget(check, 0, Qt.AlignTop)
            texts = QVBoxLayout()
            ui_scale.set_spacing(texts, 0)
            top = QHBoxLayout()
            ui_scale.set_spacing(top, 8)
            role_label = QLabel(row["title"], widget)
            role_label.setObjectName("optionRole")
            role_label.setProperty("disabled", "false" if enabled else "true")
            top.addWidget(role_label)
            top.addStretch(1)
            size_text = format_size(row.get("size") or row.get("source_size"))
            if row["role"] == "portable":
                size_text = ("≈ " + size_text) if size_text else ""
            if size_text:
                size_label = QLabel(size_text, widget)
                size_label.setObjectName("optionSize")
                top.addWidget(size_label)
            texts.addLayout(top)
            if row.get("filename"):
                file_label = QLabel(widget)
                file_label.setObjectName("optionFile")
                font = ui_scale.make_font(size=9.5)
                file_label.setText(QFontMetrics(font).elidedText(
                    row["filename"], Qt.ElideRight, 420))
                texts.addWidget(file_label)
            box.addLayout(texts, 1)
            self._option_item_heights.append(
                (item, 44 if row.get("filename") else 30))
            self.options.setItemWidget(item, widget)
            self._option_rows.append((row, check))
        self._update_option_heights()
        if (source.get("kind") or "mod") == "app":
            self.file_hint.setText("")
            self.file_hint.setVisible(False)
            self.footer.setText(i18n.t("dl.gh.footer.app"))
        elif source.get("kind") == "tool":
            self.file_hint.setText("")
            self.file_hint.setVisible(False)
            self.footer.setText(i18n.t("dl.gh.footer.tool"))
        else:
            self.file_hint.setText(i18n.t("dl.gh.footer.mod"))
            self.file_hint.setVisible(True)
            self.footer.setText(i18n.t("dl.gh.footer.installers"))
        self._apply_notes_state()
        self.options_changed.emit()
        QTimer.singleShot(0, self._fit_rail)

    def _update_option_heights(self):
        if self.options is None:
            return
        total = 12
        for item, base in self._option_item_heights:
            height = ui_scale.px(base)
            item.setSizeHint(QSize(10, height))
            total += height
        self._options_preferred_height = max(
            OPTIONS_HEIGHT, min(total, 320))
        if self.options.isVisible():
            QTimer.singleShot(0, self._fit_rail)

    def _options_changed(self, *_args):
        self.options_changed.emit()

    def has_checked(self):
        return bool(self.selected_requests())

    def selected_requests(self):
        if self._source is None or not self._selected_tag:
            return []
        release = next((item for item in self._releases
                        if str(item.get("tag") or "") == self._selected_tag),
                       None)
        if release is None:
            return []
        requests = []
        for row, check in self._option_rows:
            if check is None or not check.isEnabled() or not check.isChecked():
                continue
            request = self._request_for(row, release, self._source)
            if request:
                requests.append(request)
        return requests

    def add_to_queue(self):
        requests = self.selected_requests()
        if not requests:
            return
        for _row, check in self._option_rows:
            if check is None:
                continue
            check.blockSignals(True)
            check.setChecked(False)
            check.blockSignals(False)
        self.github_requested.emit(requests)
        self.options_changed.emit()

    @staticmethod
    def _request_for(row, release, source):
        asset = row.get("asset") or {}
        role = row.get("role")
        owner = source.get("owner") or ""
        repo = source.get("repo") or ""
        tag = release.get("tag") or ""
        page_url = release.get("html_url") or ""
        sha256 = github_catalog.sha256_of(asset)
        display = source.get("name") or repo
        label = "%s %s — %s" % (display, tag, row.get("title") or "")
        if role == "install":
            profile = {
                "name": display, "author": owner, "version": tag,
                "page_url": page_url, "mod_id": "", "description": "",
                "text": "",
            }
            record = {
                "github": {"owner": owner, "repo": repo, "tag": tag,
                           "asset": asset.get("name") or "",
                           "asset_id": int(asset.get("id") or 0),
                           "sha256": sha256,
                           "linked_at": int(time.time())},
                "filename": asset.get("name") or "",
                "version": tag,
                "page_url": page_url,
                "installed_at": int(time.time()),
            }
            return {"kind": "install", "url": asset.get("url") or "",
                    "name": asset.get("name") or "", "sha256": sha256,
                    "size": int(asset.get("size") or 0),
                    "label": "%s %s" % (display, tag),
                    "profile": profile, "record": record}
        if role == "tool":
            gh_info = {"owner": owner, "repo": repo, "tag": tag,
                       "asset": asset.get("name") or "",
                       "asset_id": int(asset.get("id") or 0),
                       "sha256": sha256}
            profile = {
                "tool_id": "github:%s/%s" % (owner.lower(), repo.lower()),
                "mod_id": "",
                "name": display, "version": tag,
                "page_url": page_url, "kind": "tool",
                "github": gh_info, "files": [],
            }
            record = {"kind": "tool", "github": gh_info,
                      "filename": asset.get("name") or "",
                      "version": tag, "page_url": page_url,
                      "installed_at": int(time.time())}
            return {"kind": "tool", "url": asset.get("url") or "",
                    "name": asset.get("name") or "", "sha256": sha256,
                    "size": int(asset.get("size") or 0),
                    "label": label, "profile": profile, "record": record}
        if role == "portable":
            return {"kind": "portable", "url": asset.get("url") or "",
                    "name": row.get("source_name") or "",
                    "portable": row.get("filename") or "",
                    "sha256": sha256,
                    "size": int(row.get("source_size") or 0),
                    "label": label}
        return {"kind": "save", "url": asset.get("url") or "",
                "name": asset.get("name") or "", "sha256": sha256,
                "size": int(asset.get("size") or 0), "label": label}

    def _open_release_page(self):
        if self._is_demo():
            return
        release = next((item for item in self._releases
                        if str(item.get("tag") or "") == self._selected_tag),
                       None)
        if release and release.get("html_url"):
            open_external_url(release["html_url"])

    def set_status(self, text):
        self._status_text = str(text or "")
        self.status_changed.emit(self._status_text)

    def status_text(self):
        return self._status_text

    def can_add(self):
        return self.has_checked()

    def cancel(self):
        self._generation += 1
        self._selected_tag = ""
        if self.carousel is not None:
            self.carousel.hide()


class DownloadCenterDialog(QDialog):
    add_requested = Signal(str, list)
    tool_requested = Signal(str, list)
    github_requested = Signal(object)

    def __init__(self, parent, gb_client, github_token="", prefs=None,
                 save_prefs=None, github_sources=None, save_sources=None,
                 github_client=None, mod_list=None):
        super().__init__(parent)
        self.prefs = dict(prefs or {})
        self._save_prefs = save_prefs
        self._layout = GameBananaPane._normalised_layout(
            self.prefs.get("layout"))
        self._queued_count = 0
        self.setWindowTitle(i18n.t("dl.title"))
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() | Qt.WindowMinimizeButtonHint
                            | Qt.WindowMaximizeButtonHint)
        self.resize(1320, 840)
        self.setMinimumSize(1080, 680)
        ui_scale.track_style(self, DIALOG_QSS.substitute(**theme.tokens()))

        sources = github_sources if github_sources is not None else [
            dict(source) for source in github_catalog.BUILTIN_SOURCES]
        root = QVBoxLayout(self)
        ui_scale.set_margins(root, 14, 12, 14, 12)
        ui_scale.set_spacing(root, 10)

        self.stack = QStackedWidget(self)
        self.gb_pane = GameBananaPane(
            self.stack, gb_client, self.prefs, self._persist_prefs,
            mod_list=mod_list)
        self.gh_pane = GitHubPane(
            self.stack, github_token, sources, save_sources, self.prefs,
            self._persist_prefs, client=github_client)
        self.gh_pane.repo_combo.currentIndexChanged.connect(
            self.gh_pane._on_source_changed)
        self.stack.addWidget(self.gb_pane)
        self.stack.addWidget(self.gh_pane)
        self.gb_pane.offlineFallback.connect(self._fallback_to_demo)
        self.gh_pane.demoFallback.connect(self._fallback_gh_to_demo)

        # toolbar wraps to a second row when the locale is wide
        self.header = _FlowHost(self)
        header = self.header.flow
        ui_scale.set_spacing(header, 8)
        self.source_group = QButtonGroup(self)
        self.source_group.setExclusive(True)
        self.gb_btn = QPushButton(i18n.t("dl.mod_sites"), self)
        self.gb_btn.setToolTip(i18n.t("dl.mod_sites.tip"))
        self.gh_btn = QPushButton("GitHub", self)
        for index, button in enumerate((self.gb_btn, self.gh_btn)):
            button.setObjectName("segBtn")
            button.setCheckable(True)
            _fit_seg_button(button)
            button.setCursor(Qt.PointingHandCursor)
            self.source_group.addButton(button, index)
            header.addWidget(button)
        header.addWidget(self._toolbar_rule())
        header.addWidget(self.gb_pane.toolbar, 1)
        header.addWidget(self.gh_pane.toolbar, 1)
        header.addWidget(self._toolbar_rule())
        self.layout_group = QButtonGroup(self)
        self.layout_group.setExclusive(True)
        self.layout_buttons = {}
        for index, (label, mode) in enumerate(_layout_labels()):
            button = QPushButton(self)
            button.setObjectName("segBtn")
            button.setProperty("iconOnly", True)
            button.setCheckable(True)
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.setCursor(Qt.PointingHandCursor)
            _fit_icon_seg_button(button, LAYOUT_ICONS[mode])
            self.layout_group.addButton(button, index)
            self.layout_buttons[mode] = button
            header.addWidget(button)
        self.layout_buttons[self._layout].setChecked(True)
        # tab through the row in reading order; hidden source controls skip
        order = [self.gb_btn, self.gh_btn,
                 self.gb_pane.kind_buttons["mods"],
                 self.gb_pane.kind_buttons["tools"],
                 self.gb_pane.search_edit, self.gb_pane.source,
                 self.gb_pane.category,
                 self.gb_pane.sort, self.gb_pane.blur_nsfw,
                 self.gh_pane.repo_combo, self.gh_pane.add_btn,
                 self.gh_pane.pre_releases,
                 self.layout_buttons["list"], self.layout_buttons["cards2"],
                 self.layout_buttons["cards3"], self.layout_buttons["cards4"]]
        for first, second in zip(order, order[1:]):
            QWidget.setTabOrder(first, second)
        root.addWidget(self.header)
        root.addWidget(self.stack, 1)
        self.gh_pane.toolbar.hide()

        bottom = QHBoxLayout()
        ui_scale.set_spacing(bottom, 12)
        self.count_label = QLabel("", self)
        self.count_label.setObjectName("statusLabel")
        bottom.addWidget(self.count_label)
        rule = QFrame(self)
        rule.setObjectName("dividerRule")
        ui_scale.set_fixed(rule, w=1, h=16)
        bottom.addSpacing(4)
        bottom.addWidget(rule)
        bottom.addSpacing(4)
        self.queue_label = QLabel("", self)
        self.queue_label.setObjectName("mutedLabel")
        bottom.addWidget(self.queue_label)
        bottom.addStretch(1)
        self.queue_btn = QPushButton(i18n.t("dl.queue.add"), self)
        self.queue_btn.setEnabled(False)
        self.queue_btn.clicked.connect(self._add_to_queue)
        bottom.addWidget(self.queue_btn)
        self.download_btn = QPushButton(i18n.t("dl.queue.start"), self)
        self.download_btn.setObjectName("primaryBtn")
        self.download_btn.setEnabled(False)
        self.download_btn.clicked.connect(self.accept)
        bottom.addWidget(self.download_btn)
        close = QPushButton(i18n.t("dialog.common.close"), self)
        close.clicked.connect(self.reject)
        bottom.addWidget(close)
        root.addLayout(bottom)

        self.gb_btn.setChecked(True)
        self.source_group.idClicked.connect(self._source_selected)
        self.layout_group.idClicked.connect(self._layout_selected)
        for pane in (self.gb_pane, self.gh_pane):
            pane.status_changed.connect(self._pane_status_changed)
            pane.options_changed.connect(self._refresh_add_button)
        self.gb_pane.add_requested.connect(self.add_requested.emit)
        self.gb_pane.tool_requested.connect(self.tool_requested.emit)
        for pane in (self.gb_pane, self.gh_pane):
            pane.github_requested.connect(self.github_requested.emit)
        self.gb_pane.set_queued_count(0)
        self._refresh_add_button()
        self._apply_demo_markers()

    def _persist_prefs(self, prefs):
        data = dict(prefs)
        self.prefs.clear()
        self.prefs.update(data)
        if self._save_prefs is not None:
            self._save_prefs(data)

    def _toolbar_rule(self):
        # thin vertical divider between toolbar groups
        rule = QFrame(self)
        rule.setObjectName("dividerRule")
        ui_scale.set_fixed(rule, w=1, h=16)
        return rule

    def active_pane(self):
        return self.gb_pane if self.stack.currentIndex() == 0 else self.gh_pane

    def _source_selected(self, index):
        self.gb_pane.toolbar.setVisible(index == 0)
        self.gh_pane.toolbar.setVisible(index == 1)
        self.stack.setCurrentIndex(index)
        self._refresh_status_label()
        if index == 1:
            self.gh_pane.start()
        self._refresh_add_button()

    def _layout_selected(self, index):
        labels = _layout_labels()
        if not 0 <= index < len(labels):
            return
        mode = labels[index][1]
        if mode == self._layout:
            return
        self._layout = mode
        self.prefs["layout"] = mode
        if self._save_prefs is not None:
            self._save_prefs(dict(self.prefs))
        for pane in (self.gb_pane, self.gh_pane):
            pane.layout_mode = mode
            pane._rebuild_body()
        self._refresh_add_button()

    def demo_active(self):
        # true while the GameBanana pane serves the offline bootleg catalog
        return bool(getattr(self.gb_pane.client, "is_demo", False))

    def gh_demo_active(self):
        # true while the GitHub pane serves the offline bootleg releases
        return bool(getattr(self.gh_pane.client, "is_demo", False))

    def _apply_demo_markers(self):
        if self.demo_active() or self.gh_demo_active():
            self.setWindowTitle(i18n.t("dl.title.demo"))
        else:
            self.setWindowTitle(i18n.t("dl.title"))
        self._refresh_status_label()

    def _fallback_to_demo(self):
        # GameBanana unreachable: keep the dialog usable with the demo catalog
        if self.demo_active():
            return
        self.gb_pane.client = demo_client()
        self.gb_pane._size_cache = {}
        self.gb_pane.search_edit.setPlaceholderText(
            self.gb_pane._search_placeholder())
        self._apply_demo_markers()
        self.gb_pane.search()

    def _fallback_gh_to_demo(self):
        # GitHub unreachable: serve the offline bootleg releases instead
        if self.gh_demo_active():
            return
        self.gh_pane.client = github_demo_client()
        self._apply_demo_markers()
        self.gh_pane.load_repo()

    def _pane_status_changed(self, text):
        if self.sender() is self.active_pane() or self.sender() is None:
            self._set_status_label(self.active_pane(), text)

    def _refresh_status_label(self):
        # tab switches and demo swaps must not rely on whoever emitted last
        self._set_status_label(self.active_pane(),
                               self.active_pane().status_text())

    def _set_status_label(self, pane, text):
        text = str(text or "")
        if text and pane._is_demo():
            text = i18n.t("dl.demo.status", text=text)
        self.count_label.setText(text)

    def _refresh_add_button(self, *_args):
        self.queue_btn.setEnabled(bool(self.active_pane().can_add()))

    def _add_to_queue(self):
        self.active_pane().add_to_queue()
        self._refresh_add_button()

    def set_queued_count(self, count):
        # files waiting in the app's downloads queue, fed by the main window
        self._queued_count = int(count or 0)
        self.queue_label.setText(
            i18n.t("dl.queue.waiting", count=self._queued_count)
            if self._queued_count else "")
        self.download_btn.setEnabled(self._queued_count > 0)
        self.gb_pane.set_queued_count(self._queued_count)

    def start(self):
        self.gb_pane.search()
        self.gh_pane.start()

    def dispose(self):
        # Close/reject never reach closeEvent, and deleting the dialog while a
        # request is in flight destroys its QThread children mid-run (abort).
        self._cancel_panes()
        self.hide()
        if not self._all_threads():
            self.deleteLater()
            return
        for thread, _worker in self._all_threads():
            thread.finished.connect(self._delete_when_idle)

    def _cancel_panes(self):
        for pane in (self.gb_pane, self.gh_pane):
            pane.cancel()

    def _all_threads(self):
        threads = list(getattr(self, "_active_threads", []))
        for pane in (self.gb_pane, self.gh_pane):
            threads.extend(getattr(pane, "_active_threads", []))
        return threads

    def _delete_when_idle(self):
        if not self._all_threads():
            self.deleteLater()

    def closeEvent(self, event):
        self._cancel_panes()
        super().closeEvent(event)
