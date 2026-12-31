# themed icons, bundled as svg with per-user overrides

import math
import os
import re
import sys

from PySide6.QtCore import QByteArray, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QAbstractButton, QLabel

from . import theme

SIZE = 18
ICON_EXTENSIONS = (".svg", ".png", ".ico", ".jpg", ".jpeg", ".webp")
README_FILENAME = "README.txt"
_HELP_MARKER = "# dreamSort custom icons"
_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_CURRENT_COLOUR = re.compile(r"currentColor", re.IGNORECASE)

SYMBOLS = {
    "import-mods": "Import Mods toolbar button",
    "download": "Download button and download menu actions",
    "refresh": "Refresh button",
    "auto-sort": "Auto-Sort button",
    "cheats": "Cheats toolbar button",
    "github": "GitHub status icon in the top-right menu bar corner",
    "more": "More button",
    "check": "Apply Changes check mark and status marks",
    "play": "Launch button",
    "open-folder": "Open folder menu actions and the details folder button",
    "auto-find": "Auto-find mods menu action",
    "disable": "Disable mods and disable all cheats menu actions",
    "scan": "Scan menu action and status marks",
    "scissors": "arcBarber menu action",
    "view-list": "Mod Downloader list layout button",
    "view-columns2": "Mod Downloader two-column layout button",
    "view-columns3": "Mod Downloader three-column layout button",
    "view-columns4": "Mod Downloader four-column layout button",
    "details-check": "Enabled status pill in details",
    "details-cross": "Disabled status pill in details",
    "copy": "Copy path button in details",
    "eye": "Reveal button beside masked debug values",
    "eye-off": "Hide button beside revealed debug values",
    "chevron-right": "Collapsed folder arrow",
    "chevron-down": "Expanded folder arrow",
    "drag-handle": "Drag handle dots on rows and the drag ghost",
    "checkbox-check": "Tick inside checked checkboxes",
    "category-folder": "Folder glyph on category rows (optional override)",
}

_cache = {}
_warned = set()


def _warn(message):
    if message in _warned:
        return
    _warned.add(message)
    try:
        from .. import app_logging
        app_logging.warning(message)
    except Exception:
        pass


def assets_dir():
    base = getattr(sys, "_MEIPASS", "")
    if base:
        candidate = os.path.join(base, "dreamsort", "assets", "icons")
        if os.path.isdir(candidate):
            return candidate
    return os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "assets", "icons")


def icons_dir(create=False):
    override = os.environ.get("DREAMSORT_ICONS_DIR", "").strip()
    if override:
        root = os.path.abspath(override)
    else:
        from ..storage import config_path
        # beside config.json, so portable builds keep icons next to the exe
        root = os.path.join(os.path.dirname(config_path()), "icons")
    if create:
        try:
            os.makedirs(root, exist_ok=True)
            _write_help(root)
        except OSError as exc:
            from .. import app_logging
            app_logging.warning("Could not create icons folder %s: %s", root, exc)
    return root


def ensure_dir():
    return icons_dir(create=True)


def help_text():
    lines = [
        _HELP_MARKER,
        "",
        "Put an image named after a symbol in this folder to replace that icon.",
        "Supported formats: .svg, .png, .ico, .jpg, .jpeg, .webp",
        "Example: import-mods.svg replaces the Import Mods button icon.",
        "",
        "SVG tips:",
        "  Use a square viewBox (24x24 works well); icons are drawn around 18 px.",
        "  Use currentColor for strokes/fills to follow the active theme text",
        "  colour. Explicit colours are kept as drawn (good for full-colour icons).",
        "  Reload from View > Custom Icons > Reload Icons after editing files.",
        "",
        "Symbols:",
    ]
    for name, description in SYMBOLS.items():
        lines.append("  %-18s %s" % (name, description))
    lines.append("")
    return "\n".join(lines)


def _write_help(root):
    path = os.path.join(root, README_FILENAME)
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8-sig") as handle:
                first = handle.readline()
            if not first.startswith(_HELP_MARKER):
                return
        with open(path, "w", encoding="utf-8", newline="\r\n") as handle:
            handle.write(help_text())
    except OSError as exc:
        from .. import app_logging
        app_logging.warning("Could not write icons guide %s: %s", path, exc)


def _valid(name):
    return bool(isinstance(name, str) and _NAME.match(name))


def custom_icon_path(name):
    if not _valid(name):
        return ""
    root = icons_dir()
    for ext in ICON_EXTENSIONS:
        candidate = os.path.join(root, name + ext)
        if os.path.isfile(candidate):
            return candidate
    return ""


def has_custom(name):
    return bool(custom_icon_path(name))


def bundled_icon_path(name):
    if not _valid(name):
        return ""
    candidate = os.path.join(assets_dir(), name + ".svg")
    return candidate if os.path.isfile(candidate) else ""


def icon_path(name):
    return custom_icon_path(name) or bundled_icon_path(name)


def _load_svg(renderer, path, colour):
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            text = handle.read()
    except OSError as exc:
        _warn("Icon %s could not be read: %s" % (path, exc))
        return False
    if _CURRENT_COLOUR.search(text):
        text = _CURRENT_COLOUR.sub(QColor(colour).name(), text)
    renderer.load(QByteArray(text.encode("utf-8")))
    if not renderer.isValid():
        _warn("Icon %s is not a valid SVG." % path)
        return False
    return True


def _render(name, colour, logical, ratio, opacity):
    # try the user override first, then the bundled svg
    for path in (custom_icon_path(name), bundled_icon_path(name)):
        if not path:
            continue
        image = QPixmap(math.ceil(logical * ratio), math.ceil(logical * ratio))
        if image.isNull():
            continue
        image.fill(Qt.transparent)
        image.setDevicePixelRatio(ratio)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.setOpacity(opacity)
        target = QRectF(0.0, 0.0, logical, logical)
        if path.lower().endswith(".svg"):
            renderer = QSvgRenderer()
            if not _load_svg(renderer, path, colour):
                painter.end()
                continue
            renderer.render(painter, target)
        else:
            source = QPixmap(path)
            if source.isNull():
                _warn("Icon %s could not be read." % path)
                painter.end()
                continue
            scaled = source.scaled(image.size(), Qt.KeepAspectRatio,
                                   Qt.SmoothTransformation)
            scaled.setDevicePixelRatio(ratio)
            x = (logical - scaled.width() / ratio) / 2.0
            y = (logical - scaled.height() / ratio) / 2.0
            painter.drawPixmap(QPointF(x, y), scaled)
        painter.end()
        return image
    image = QPixmap(1, 1)
    image.fill(Qt.transparent)
    return image


def _is_tinted(path, name):
    # svgs with currentColor follow the colour we pass in; others keep their own
    if path:
        if not path.lower().endswith(".svg"):
            return False
        try:
            with open(path, "r", encoding="utf-8-sig") as handle:
                return bool(_CURRENT_COLOUR.search(handle.read()))
        except OSError:
            return False
    return bool(bundled_icon_path(name))


def pixmap(name, colour, ratio=1.0, size=None):
    # a tinted icon, crisp on the given screen and current ui scale
    from . import scale as ui_scale
    ratio = max(1.0, float(ratio or 1.0))
    logical = float(size if size is not None else SIZE * ui_scale.factor())
    key = (name, str(colour), ratio, round(logical, 3))
    if key not in _cache:
        _cache[key] = _render(name, colour, logical, ratio, 1.0)
    return _cache[key]


def _disabled_pixmap(name, colour, ratio=1.0, size=None):
    # full-colour user icons fade instead of changing colour
    from . import scale as ui_scale
    ratio = max(1.0, float(ratio or 1.0))
    logical = float(size if size is not None else SIZE * ui_scale.factor())
    path = icon_path(name)
    if _is_tinted(path, name) or not path:
        return pixmap(name, colour, ratio, logical)
    key = (name, "disabled", ratio, round(logical, 3))
    if key not in _cache:
        _cache[key] = _render(name, colour, logical, ratio, 0.45)
    return _cache[key]


def icon(name, colour, disabled=None, ratio=1.0):
    # normal and disabled looks, so a greyed button keeps a greyed icon
    made = QIcon()
    dim = disabled or colour
    for mode, tint in ((QIcon.Normal, colour), (QIcon.Active, colour)):
        made.addPixmap(pixmap(name, tint, ratio), mode)
    made.addPixmap(_disabled_pixmap(name, dim, ratio), QIcon.Disabled)
    return made


def action_icon(name):
    # an icon in the theme's text colour, for a menu action
    values = theme.tokens()
    return icon(name, values["text"], values["textDisabled"])


def set_icon(widget, name):
    # the widget keeps its icon name, so a theme change can tint it again
    widget.setProperty("iconName", name)
    _apply(widget, name)


def _apply(widget, name):
    values = theme.tokens()
    on_primary = widget.objectName() == "primaryBtn"
    colour = values["primaryText"] if on_primary else values["text"]
    dim = values["primaryText"] if on_primary else values["textDisabled"]
    widget.setIcon(icon(name, colour, dim, widget.devicePixelRatioF()))
    from . import scale as ui_scale
    icon_px = ui_scale.px(SIZE)
    widget.setIconSize(QSize(icon_px, icon_px))


class IconLabel(QLabel):
    # small fixed icon label for arrows and drag handles
    def __init__(self, name, colour_role="textMuted", size=14, parent=None):
        super().__init__(parent)
        self._colour_role = colour_role
        self._icon_size = size
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAlignment(Qt.AlignCenter)
        self.setProperty("iconName", name)
        self.refresh_icon()

    def refresh_icon(self):
        from . import scale as ui_scale
        name = self.property("iconName")
        values = theme.tokens()
        colour = values.get(self._colour_role, self._colour_role)
        px = ui_scale.px(self._icon_size)
        self.setPixmap(pixmap(name, colour, self.devicePixelRatioF(), size=px))

    def set_icon_name(self, name):
        if self.property("iconName") == name:
            return
        self.setProperty("iconName", name)
        self.refresh_icon()


def refresh_icons():
    # after a theme change or icon reload; gone widgets are skipped
    _cache.clear()
    for widget in QApplication.allWidgets():
        try:
            name = widget.property("iconName")
            if name and isinstance(widget, IconLabel):
                widget.refresh_icon()
            elif name and isinstance(widget, QAbstractButton):
                _apply(widget, name)
            widget.update()
        except RuntimeError:
            continue