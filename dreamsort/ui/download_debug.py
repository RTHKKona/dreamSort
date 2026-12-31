# hidden download diagnostics dialog and data collection

import json
import os
import platform
import sys
import time

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from .. import app_logging, i18n
from ..constants import VERSION
from ..gamebanana.demo import demo_enabled
from ..gamebanana.links import SIDECAR_NAME, read_record
from ..helpers.files import format_size
from ..redact import expand_path
from ..storage import config_path, read_config
from . import icons, scale as ui_scale, theme

REVEAL_SECONDS = 10
MAX_FILE_ROWS = 120
PROXY_KEYS = {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"}


def _json_text(value):
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return str(value)


def _row(label, value, secret=False):
    return {"label": str(label), "value": str(value if value is not None else ""),
            "secret": bool(secret)}


def _time_text(stamp):
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S",
                             time.localtime(float(stamp)))
    except (TypeError, ValueError, OSError):
        return str(stamp or "")


def _duration_text(seconds):
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        return str(seconds or "")
    minutes, rest = divmod(max(seconds, 0), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return "%d h %d min" % (hours, minutes)
    if minutes:
        return "%d min %d s" % (minutes, rest)
    return "%d s" % rest


def _configured_roots(config, view):
    roots = []

    def add(raw):
        down = expand_path(str(raw or "").strip())
        if not down:
            return
        key = os.path.normcase(os.path.abspath(down))
        if key not in seen:
            seen.add(key)
            roots.append(down)

    seen = set()
    if view is not None:
        getter = getattr(view, "_updates_root", None)
        if callable(getter):
            try:
                add(getter())
            except Exception:
                pass
        emulator = getattr(view, "emulator", None)
        add(getattr(emulator, "mods_path", "") if emulator is not None else "")
        recomp = getattr(view, "recomp", None)
        add(getattr(recomp, "mods_path", "") if recomp is not None else "")
    for key in (config.get("mod_folders") or {}):
        add(str(key).split("|", 1)[1] if "|" in str(key) else key)
    for key in ("mods_path", "eden_path", "recomp_root", "recomp_path"):
        add(config.get(key))
    return roots


def _entry_payload(entry):
    payload = {}
    for key, value in (entry or {}).items():
        if key == "worker":
            continue
        payload[key] = value
    return payload


def _progress_text(entry):
    total = int(entry.get("total") or 0)
    received = int(entry.get("received") or 0)
    amount = format_size(received, zero="0.0 B")
    if total:
        percent = min(max(int(received / total * 100), 0), 100)
        return "%s / %s (%d%%)" % (
            amount, format_size(total, zero="0.0 B"), percent)
    return amount


def _installed_records(config, view):
    found = {}

    def add(path):
        if not path:
            return
        full = os.path.abspath(path)
        key = os.path.normcase(full)
        if key in found:
            return
        record = read_record(full)
        if isinstance(record, dict) and record:
            found[key] = (full, record)

    if view is not None:
        mod_rows = getattr(view, "mod_rows", None) or {}
        folder_of = getattr(view, "_mod_folder", None)
        if callable(folder_of):
            for mod_id in list(mod_rows):
                try:
                    add(folder_of(mod_id))
                except Exception:
                    pass
        module_rows = getattr(view, "module_rows", None) or {}
        module_of = getattr(view, "_module_folder", None)
        if callable(module_of):
            for mod_id in list(module_rows):
                try:
                    add(module_of(mod_id))
                except Exception:
                    pass

    for root in _configured_roots(config, view):
        if not os.path.isdir(root):
            continue
        base_depth = root.rstrip(os.sep).count(os.sep)
        try:
            walker = os.walk(root)
            for folder, dirnames, filenames in walker:
                if SIDECAR_NAME in filenames:
                    add(folder)
                depth = folder.rstrip(os.sep).count(os.sep) - base_depth
                if depth >= 2:
                    dirnames[:] = []
        except OSError:
            continue
    return [found[key] for key in sorted(
        found, key=lambda item: found[item][0].casefold())]


def _file_tree_rows(root, max_rows=MAX_FILE_ROWS):
    if not root or not os.path.isdir(root):
        return ["(missing)"]
    lines = []
    count = 0
    total = 0
    more = 0
    base_depth = root.rstrip(os.sep).count(os.sep)
    try:
        walker = os.walk(root)
        for folder, dirnames, filenames in walker:
            dirnames.sort()
            depth = folder.rstrip(os.sep).count(os.sep) - base_depth
            if depth >= 3:
                dirnames[:] = []
            for filename in sorted(filenames):
                full = os.path.join(folder, filename)
                try:
                    stat = os.stat(full)
                except OSError:
                    continue
                total += stat.st_size
                if count >= max_rows:
                    more += 1
                    continue
                relative = os.path.relpath(full, root)
                lines.append("%s  (%s, %s)" % (
                    relative, format_size(stat.st_size, zero="0 B"),
                    time.strftime("%Y-%m-%d %H:%M",
                                  time.localtime(stat.st_mtime))))
                count += 1
    except OSError:
        return ["(unreadable)"]
    if not lines:
        return ["(empty)"]
    lines.insert(0, "%d shown, %d total, %s%s" % (
        count, count + more, format_size(total, zero="0 B"),
        ", %d more hidden" % more if more else ""))
    return lines


def _cache_summary(path):
    if not path.lower().endswith(".json"):
        return ""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return "invalid JSON"
    if not isinstance(data, dict):
        return "JSON %s" % type(data).__name__
    parts = []
    if "checked_at" in data:
        stamp = data.get("checked_at") or 0
        parts.append("checked_at=%s" % _time_text(stamp))
        try:
            parts[-1] += " (%s ago)" % _duration_text(
                max(int(time.time()) - int(stamp), 0))
        except (TypeError, ValueError):
            pass
    for key in ("pages", "releases"):
        if isinstance(data.get(key), dict):
            parts.append("%s=%d" % (key, len(data[key])))
    if not parts:
        parts.append("keys=%s" % ",".join(sorted(str(key) for key in data)))
    return ", ".join(parts)


def _cache_rows(cache_dir):
    if not cache_dir or not os.path.isdir(cache_dir):
        return ["(missing)"]
    lines = []
    try:
        for folder, dirnames, filenames in os.walk(cache_dir):
            dirnames.sort()
            for filename in sorted(filenames):
                full = os.path.join(folder, filename)
                try:
                    stat = os.stat(full)
                except OSError:
                    continue
                relative = os.path.relpath(full, cache_dir)
                summary = _cache_summary(full)
                line = "%s  (%s, %s)" % (
                    relative, format_size(stat.st_size, zero="0 B"),
                    time.strftime("%Y-%m-%d %H:%M",
                                  time.localtime(stat.st_mtime)))
                if summary:
                    line += "  %s" % summary
                lines.append(line)
    except OSError:
        return ["(unreadable)"]
    return lines or ["(empty)"]


def _transfer_text(cache_dir):
    if not cache_dir:
        return ""
    path = os.path.join(cache_dir, "transfers.json")
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return _json_text(json.load(handle))
    except (OSError, ValueError) as exc:
        return "(unreadable: %s)" % exc


def collect_download_debug(window=None, config=None, config_file=None):
    config_file = str(config_file or config_path())
    config = read_config() if config is None else dict(config)
    base_dir = os.path.dirname(config_file)
    downloads_dir = os.path.join(base_dir, "downloads")
    cache_dir = os.path.join(base_dir, "update_cache")
    view = getattr(window, "view", None)
    t = i18n.t
    sections = []

    general = []
    app_value = "%s (%s %s)" % (VERSION, sys.platform, platform.machine())
    general.append(_row(t("dialog.download_debug.app"), app_value))
    mode = getattr(view, "mode", "") or str(config.get("mode") or "")
    general.append(_row(t("dialog.download_debug.mode"), mode))
    general.append(_row(t("dialog.download_debug.config_file"),
                        config_file, True))
    general.append(_row(t("dialog.download_debug.downloads_dir"),
                        downloads_dir, True))
    general.append(_row(t("dialog.download_debug.cache_dir"),
                        cache_dir, True))
    try:
        log_path = app_logging.log_path()
    except Exception:
        log_path = ""
    general.append(_row(t("dialog.download_debug.log_file"),
                        log_path or t("dialog.download_debug.empty"),
                        bool(log_path)))
    roots = _configured_roots(config, view)
    general.append(_row(t("dialog.download_debug.mod_roots"),
                        _json_text(roots) if roots
                        else t("dialog.download_debug.empty"), bool(roots)))
    sections.append({"title": t("dialog.download_debug.section.general"),
                     "rows": general})

    accounts = []
    token = ""
    github = getattr(window, "github", None) if window is not None else None
    if github is not None:
        token = str(getattr(github, "token", "") or "").strip()
    if not token:
        token = str(config.get("github_token") or "").strip()
    if token:
        accounts.append(_row(t("dialog.download_debug.github_token"),
                             token, True))
    else:
        accounts.append(_row(t("dialog.download_debug.github_token"),
                             t("dialog.download_debug.not_signed_in")))
    sources = config.get("github_sources") or []
    accounts.append(_row(t("dialog.download_debug.github_sources"),
                         _json_text(sources) if sources
                         else t("dialog.download_debug.empty"), bool(sources)))
    proxy = {key: value for key, value in sorted(os.environ.items())
             if key.upper() in PROXY_KEYS and value}
    accounts.append(_row(t("dialog.download_debug.proxy_env"),
                         _json_text(proxy) if proxy
                         else t("dialog.download_debug.system_default"),
                         bool(proxy)))
    sections.append({"title": t("dialog.download_debug.section.accounts"),
                     "rows": accounts})

    prefs = []
    download_prefs = {
        "download_view": config.get("download_view", {}),
        "download_strip_height": config.get("download_strip_height"),
        "download_strip_user_set": bool(
            config.get("download_strip_user_set")),
        "demo_catalog": bool(demo_enabled()),
    }
    prefs.append(_row(
        t("dialog.download_debug.download_prefs"),
        _json_text(download_prefs),
        bool((config.get("download_view") or {}).get("gh_source"))))
    prefs.append(_row(t("dialog.download_debug.update_prefs"),
                      _json_text(config.get("update_prefs") or {})))
    prefs.append(_row(t("dialog.download_debug.app_update"),
                      _json_text(config.get("app_update") or {})))
    sections.append({"title": t("dialog.download_debug.section.prefs"),
                     "rows": prefs})

    service = getattr(window, "gb_service", None) if window is not None else None
    queue_rows = []
    entries = []
    if service is not None:
        try:
            entries = list(service.entries())
        except Exception:
            entries = []
        active = waiting = 0
        try:
            active = int(service.active_count())
        except Exception:
            active = sum(1 for entry in entries
                         if entry.get("status") in (
                             "waiting", "queued", "downloading", "fetching"))
        try:
            waiting = int(service.waiting_count())
        except Exception:
            waiting = sum(1 for entry in entries
                          if entry.get("status") == "waiting")
        queue_rows.append(_row(t("dialog.download_debug.activity"),
                               "%d / %d" % (active, waiting)))
    sections.append({"title": t("dialog.download_debug.section.queue"),
                     "rows": queue_rows})
    for entry in entries:
        rows = []
        rows.append(_row(t("dialog.download_debug.label"),
                         entry.get("label") or ""))
        rows.append(_row(t("dialog.download_debug.status"),
                         entry.get("status") or ""))
        rows.append(_row(t("dialog.download_debug.filename"),
                         entry.get("filename") or ""))
        rows.append(_row(t("dialog.download_debug.progress"),
                         _progress_text(entry)))
        speed = "-"
        if entry.get("status") == "downloading":
            speed = "%s/s" % format_size(
                int(entry.get("speed") or 0), zero="0.0 B")
        rows.append(_row(t("dialog.download_debug.speed"), speed))
        if entry.get("dest"):
            rows.append(_row(t("dialog.download_debug.destination"),
                             entry.get("dest"), True))
        rows.append(_row(t("dialog.download_debug.entry_data"),
                         _json_text(_entry_payload(entry)), True))
        sections.append({
            "title": t("dialog.download_debug.queue_entry",
                       id=entry.get("id", "")),
            "rows": rows,
        })

    record_rows = []
    for path, record in _installed_records(config, view):
        name = os.path.basename(path.rstrip("\\/")) or path
        record_rows.append(_row(
            t("dialog.download_debug.record_entry", name=name),
            _json_text(record)))
        record_rows.append(_row(t("dialog.download_debug.folder"),
                                path, True))
    sections.append({"title": t("dialog.download_debug.section.records"),
                     "rows": record_rows})

    sections.append({
        "title": t("dialog.download_debug.section.files"),
        "rows": [_row(t("dialog.download_debug.files"),
                      "\n".join(_file_tree_rows(downloads_dir)))],
    })

    cache_rows = [_row(t("dialog.download_debug.cache_files"),
                       "\n".join(_cache_rows(cache_dir)))]
    transfer = _transfer_text(cache_dir)
    if transfer:
        cache_rows.append(_row(t("dialog.download_debug.transfer_ledger"),
                               transfer, True))
    sections.append({"title": t("dialog.download_debug.section.cache"),
                     "rows": cache_rows})
    return sections


class SecretValueField(QWidget):
    # password-style value with an eye toggle that re-masks on a timer

    def __init__(self, value, parent=None):
        super().__init__(parent)
        self._value = str(value or "")
        self.revealed = False
        layout = QHBoxLayout(self)
        ui_scale.set_margins(layout, 0, 0, 0, 0)
        ui_scale.set_spacing(layout, 4)
        self.edit = QLineEdit(self._value, self)
        self.edit.setReadOnly(True)
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setCursorPosition(0)
        self.edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        layout.addWidget(self.edit, 1)
        self.eye = QToolButton(self)
        self.eye.setAutoRaise(False)
        ui_scale.set_fixed(self.eye, w=30, h=30)
        self.eye.setIconSize(QSize(ui_scale.px(16), ui_scale.px(16)))
        layout.addWidget(self.eye)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REVEAL_SECONDS * 1000)
        self._timer.timeout.connect(self.hide_value)
        self.eye.clicked.connect(self.toggle)
        self.hide_value()

    def _set_icon(self, name):
        self.eye.setIcon(icons.icon(
            name, theme.token("text"), theme.token("textDisabled")))

    def toggle(self):
        if self.revealed:
            self.hide_value()
        else:
            self.reveal()

    def reveal(self):
        self.revealed = True
        self.edit.setEchoMode(QLineEdit.EchoMode.Normal)
        self._set_icon("eye-off")
        self.eye.setToolTip(i18n.t("dialog.download_debug.hide"))
        self._timer.start()

    def hide_value(self):
        self._timer.stop()
        self.revealed = False
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setCursorPosition(0)
        self._set_icon("eye")
        self.eye.setToolTip(i18n.t("dialog.download_debug.reveal"))


class DownloadDebugDialog(QDialog):
    # read-only snapshot with per-field reveal for sensitive rows

    def __init__(self, sections, parent=None):
        super().__init__(parent)
        self.secret_fields = []
        self.setWindowTitle(i18n.t("dialog.download_debug.title"))
        self.setModal(True)
        ui_scale.set_limits(self, min_w=760, min_h=480)
        self.resize(ui_scale.px(920), ui_scale.px(680))

        layout = QVBoxLayout(self)
        ui_scale.set_margins(layout, 18, 16, 18, 14)
        ui_scale.set_spacing(layout, 10)

        heading = QLabel(i18n.t("dialog.download_debug.heading"), self)
        font = heading.font()
        font.setBold(True)
        font.setPointSizeF(ui_scale.pt(13))
        heading.setFont(font)
        layout.addWidget(heading)

        hint = QLabel(i18n.t(
            "dialog.download_debug.hint", seconds=REVEAL_SECONDS), self)
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget(scroll)
        body_layout = QVBoxLayout(body)
        ui_scale.set_margins(body_layout, 0, 0, 8, 0)
        ui_scale.set_spacing(body_layout, 10)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)

        for section in sections or []:
            body_layout.addWidget(self._section_card(section, body))
        body_layout.addStretch(1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close_btn = QPushButton(i18n.t("dialog.common.close"), self)
        close_btn.setObjectName("primaryBtn")
        ui_scale.set_limits(close_btn, min_w=110)
        close_btn.clicked.connect(self.accept)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)
        close_btn.setDefault(True)

    def _section_card(self, section, parent):
        title = section.get("title") or ""
        rows = section.get("rows") or []
        card = QFrame(parent)
        card.setObjectName("detailsSheet")
        layout = QVBoxLayout(card)
        ui_scale.set_margins(layout, 14, 12, 14, 12)
        ui_scale.set_spacing(layout, 8)
        if title:
            label = QLabel(title, card)
            label.setProperty("role", "section")
            label.setWordWrap(True)
            layout.addWidget(label)
        if not rows:
            empty = QLabel(i18n.t("dialog.download_debug.empty"), card)
            empty.setProperty("role", "empty")
            layout.addWidget(empty)
            return card
        for row in rows:
            layout.addWidget(self._row_widget(row, card))
        return card

    def _row_widget(self, row, parent):
        widget = QWidget(parent)
        widget.setObjectName("detailRow")
        layout = QHBoxLayout(widget)
        ui_scale.set_margins(layout, 0, 0, 0, 0)
        ui_scale.set_spacing(layout, 8)
        key = QLabel(row.get("label") or "", widget)
        key.setProperty("role", "key")
        key.setWordWrap(True)
        key.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        ui_scale.set_fixed(key, w=190)
        layout.addWidget(key)
        value_text = str(row.get("value") or "")
        if row.get("secret"):
            field = SecretValueField(value_text, widget)
            self.secret_fields.append(field)
            layout.addWidget(field, 1)
        else:
            value = QLabel(value_text, widget)
            value.setProperty("role", "value")
            value.setTextFormat(Qt.PlainText)
            value.setWordWrap(True)
            value.setTextInteractionFlags(Qt.TextSelectableByMouse)
            value.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            value.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            layout.addWidget(value, 1)
        return widget
