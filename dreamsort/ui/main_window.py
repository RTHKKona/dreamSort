# main window

from . import scale as ui_scale

import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
import webbrowser

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction, QActionGroup, QCursor, QDesktopServices, QGuiApplication, QIcon,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QDialog, QFrame,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu,
    QMessageBox, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
    QSplitter, QStackedWidget, QToolTip, QVBoxLayout, QWidget, QApplication,
)
from .. import app_logging
from .. import i18n
from .. import mod_folders
from .. import packs
from .. import update_overview
from ..analyzers import eden_config
from ..analyzers import game_version
from ..analyzers import recomp_log
from ..analyzers import trimmed as trimmed_arcs
from ..analyzers import EdenAnalyzer, RecompAnalyzer, RyujinxAnalyzer
from ..constants import Colors, VERSION
from ..gamebanana.client import GameBananaClient
from ..gamebanana.demo import demo_client, demo_enabled
from ..gamebanana.links import (
    build_record, gamebanana_records, read_record, update_record, write_record,
)
from ..gamebanana import profiles as gb_profiles
from ..gamebanana.packages import (ROOT_GROUP_NAME,
                                   batch_holds_separate_mods,
                                   groups_are_alternatives,
                                   inspect_package_groups,
                                   is_root_group,
                                   root_group_label,
                                   separate_mod_name)
from ..gamebanana.service import GameBananaService
from ..gamebanana.policy import (
    generated_manifest_metadata, is_recomp_module, mode_for_profile,
)
from ..gamebanana.updater import Updater
from ..gamebanana.updates import known_ids_for, pick_installable_file
from ..gamebanana.urls import page_url, parse_link
from ..github import records as github_records
from ..github.client import GitHubClient, GitHubError
from ..github.demo import github_demo_client
from ..github.service import GitHubUpdates
from ..github.updates import pick_asset as pick_github_asset
from ..github.urls import parse_repo
from ..rules import forge as rules_forge
from ..rules import manifest as rules_manifest
from ..rules import resolver as rules_resolver
from ..rules import sniffer as rules_sniffer
from ..rules import store as rules_store
from ..rules.model import ModRules, clean_folder
from ..rules.versions import satisfies
from ..helpers.files import is_process_running, open_in_file_explorer
from ..helpers.layout import is_mode_mismatch, sanitize_name
from ..install.commit import STAGING_PREFIX, recover_interrupted, sweep_dir
from ..launchers import launch_eden, launch_recomp, launch_ryujinx
from ..launchers import exit_codes
from ..launchers.process_watcher import ProcessWatcher
from ..redact import expand_path, redact_path, unredact_path
from ..workers import autofind as autofind_job
from .ini_editor import IniEditorDialog, plugin_ini_names, save_dir as plugin_save_dir
from .progress_dialog import AutoFindProgressDialog

# dependency names arrive as manifest ids, folder names, or plugin file names
_DEP_SUFFIXES = (".nro", ".arc", ".nsp", ".xci", ".kip", ".elf", ".nso", ".pchtxt")
_DEP_VERSION = re.compile(r"[-_\s]?[\[(]\s*v?\d[\w.\- ]*[\])]\s*$|v\d+(?:\.\d+)?$"
                          r"|[-_\s]\d+(?:\.\d+)+$", re.I)


def dep_key(text):
    # author/name, folder or file name -> one comparison key
    value = str(text or "").strip().lower().replace("\\", "/").rsplit("/", 1)[-1]
    for suffix in _DEP_SUFFIXES:
        if value.endswith(suffix):
            value = value[:-len(suffix)]
            break
    value = clean_folder(value)
    value = _DEP_VERSION.sub("", value)
    return re.sub(r"[^a-z0-9]", "", value)
from ..security import scan_paths
from ..storage import atomic_write_text, config_path, read_config, write_config
from ..storage.config import (
    language_preference, set_language_preference,
    set_ui_scale_preference, ui_scale_preference,
)
from ..restart import relaunch
from ..toolbox import registry as tool_registry
from ..toolbox.launch import launch_tool
from ..workers import InstallWorker, PY7ZR_SUPPORT, QueueBridge, run_in_thread, run_worker
from . import dialogs
from .arcbarber_dialog import ArcBarberDialog
from .details_panel import (
    ACTION, ChipCell, ClickLabel, ConflictGroupCell, DetailsPanel,
    LocationRow, SheetRow, middle_ellipsis, page_link, wrap_path_text,
)
from .conflict_groups import ConflictRow, plan_conflicts
from .download_panel import DownloadsDialog, DownloadQueuePanel
from .download_center import (
    DownloadCenterDialog, read_github_sources, read_view_prefs,
    write_custom_sources, write_view_prefs,
)
from .dnd import MOD_ROW_MIME
from .gamebanana_catalog import GameBananaPackageDialog, GameBananaFilesDialog
from .icons import action_icon, set_icon
from .mod_folder import ModFolderItem
from .mod_list import ModListWidget, ModScrollArea
from .mod_row import CheckMark, ChildRow, FileRow, ModRow
from .popup_button import PopupButton
from .profile_dialog import ModProfilesDialog
from .recomp_issues_overlay import RecompIssuesOverlay
from .recomp_watch import RecompWatch, snapshot_log
from .reorder import project_subset_move, target_for_move
from .sections import CollapsibleSection
from .theme import apply_theme, high_contrast
from .. import app_update
from .update_dialog import (
    ProgressBridge, UpdateAvailableDialog, UpdateProgressDialog,
)
from .tree_view import ConflictTree

FILE_TAG_PRIORITY = {"conflict": 0, "enable_conflict": 1, "override": 2, "safe": 3}

# a dependency chip's mark follows its status colour
DEP_MARKS = {Colors.CONFLICT: "\u2715", Colors.DRAG_HIGHLIGHT: "\u26a0"}
ENGINE_MODULE_UPDATE_PREFIX = update_overview.ENGINE_MODULE_PREFIX


def dep_note(text):
    # "0.33.0 \u2713" -> "0.33.0 installed"; plain states stay as they are
    body = re.sub(r"\s*[\u2713\u2715\u26a0]", "", text).strip()
    head, _sep, rest = body.partition(" ")
    if not head[:1].isdigit():
        return body
    note = head + " installed"
    if rest and not rest.startswith("needs"):
        rest = "satisfies " + rest
    return note + (" \u00b7 " + rest if rest else "")


class DreamSortView(QWidget):
    # one mode's ui

    def __init__(self, mode="ryujinx", parent=None):
        super().__init__(parent)
        self.mode = mode
        app_logging.debug("DreamSortView init: mode=%s", mode)
        self.emulator = (EdenAnalyzer() if mode == "eden" else RyujinxAnalyzer())
        self.recomp = RecompAnalyzer()

        # state
        self.pending_cheat_selections = {}
        self.cheat_files_model = []   # cheat files
        self._dir_stats_cache = {}    # sizes
        self._rules_cache = {}        # mod_id -> ModRules
        self._manifest_cache = {}     # mod_id -> raw manifest dict
        self.current_details_mod = None
        self._pending_details_cheat = None
        self._conflict_expanded = {}
        self.mod_rows = {}            # rows
        self._rows_by_id = {}         # rows
        self.mod_enabled = {}         # enabled
        self.cheat_rows = {}
        self.eden_cheat_rows = {}
        self.eden_cheat_states = {}
        self._eden_switch_noted = set()
        self.patch_rows = {}
        self.plugin_rows = {}
        self.module_rows = {}
        self.module_enabled = {}
        self.file_rows = {}
        self.selected_files = set()
        self.selected_mods = set()
        self.recomp_mods_section = None
        self.recomp_romfs_section = None
        self.recomp_plugin_mods_section = None
        self.mod_section = None
        self.view_mode = "list"
        self.current_state = "idle"
        self._unapplied = False      # disk differs from the rows
        self.display_path = ""
        self._last_real_path = ""
        self._scanning = False
        self._closing = False        # set after shutdown
        self._apply_reported = False
        self._install_staging = []
        self._install_context = None
        self._drop_context = None
        self._legend_items = []
        self.game_info = None
        self._pack_finding = None
        self.pack_muted = set()
        # post-launch recomp watch + overlay state
        self._recomp_watch = None
        self._recomp_watcher = None
        self._recomp_overlay = None
        self._recomp_log_root = ""
        self._recomp_watch_shown = False
        self._recomp_watch_closed = False
        self._recomp_exit_info = None
        self._pending_recomp_report = None

        # config
        self.ryujinx_exe_path = ""
        self.game_file_path = ""
        self.recomp_exe_path = ""
        self.eden_exe_path = ""
        self.profiles = {}
        self.mod_profiles = {}
        self.mod_folders = {}
        self.remember_mode = False
        self._splitter_sizes = None
        self._splitter_user_set = False
        self._splitter_centered = False
        self._download_strip_height = None
        self._download_strip_user_set = False
        self._wide_actions = None     # action row at full width
        self._actions_wide = True
        self.load_config()
        app_logging.debug("DreamSortView config loaded: mode=%s paths=%s",
                          self.mode, self._saved_paths)

        # widgets
        self._build_ui()
        app_logging.debug("DreamSortView UI built")
        self._apply_mode_initial()
        self._refresh_profile_menu()
        self._set_state("idle")

        # first scan once the window is up
        QTimer.singleShot(200, self.run_scan)

    # config
    def load_config(self):
        config = read_config()
        self.ryujinx_exe_path = config.get("ryujinx_exe_path", "")
        self.game_file_path = config.get("game_file_path", "")
        self.recomp_exe_path = config.get("recomp_exe_path", "")
        self.eden_exe_path = config.get("eden_exe_path", "")
        self.remember_mode = bool(config.get("remember_mode", False))
        self.logging_enabled = bool(config.get("logging_enabled", True))
        self.high_contrast = bool(config.get("high_contrast", False))
        self.profiles = config.get("profiles", {}) or {}
        self.mod_profiles = config.get("mod_profiles", {}) or {}
        stored_folders = config.get("mod_folders")
        self.mod_folders = stored_folders if isinstance(stored_folders, dict) else {}
        self.rules_overrides = config.get("rules", {}) or {}
        self.pack_muted = set(config.get("pack_muted", []) or [])
        self._saved_paths = {
            "ryujinx": expand_path(config.get("mods_path", "") or ""),
            "eden": expand_path(config.get("eden_path", "") or ""),
            "recomp": expand_path(config.get("recomp_root", "")
                                  or config.get("recomp_path", "") or ""),
        }
        # only restore a real drag
        sizes = config.get("splitter_sizes")
        if (isinstance(sizes, list) and len(sizes) == 2
                and config.get("splitter_user_set")):
            self._splitter_sizes = sizes
            self._splitter_user_set = True
        height = config.get("download_strip_height")
        if isinstance(height, int) and config.get("download_strip_user_set"):
            self._download_strip_height = height
            self._download_strip_user_set = True

    def save_config(self):
        config = {
            "ryujinx_exe_path": self.ryujinx_exe_path,
            "game_file_path": self.game_file_path,
            "recomp_exe_path": self.recomp_exe_path,
            "eden_exe_path": self.eden_exe_path,
            "mode": self.mode,
            "remember_mode": self.remember_mode,
            "logging_enabled": self.logging_enabled,
            "high_contrast": self.high_contrast,
        }
        if self.emulator.mods_path and self.mode == "ryujinx":
            config["mods_path"] = redact_path(self.emulator.mods_path)
        elif self.emulator.mods_path and self.mode == "eden":
            config["eden_path"] = redact_path(self.emulator.mods_path)
        elif self.mode == "recomp" and self.display_path:
            config["recomp_root"] = self.display_path
        config["profiles"] = self.profiles
        config["mod_profiles"] = self.mod_profiles
        config["rules"] = self.rules_overrides
        # folders belong to a mode and path, keep the other views' trees too
        stored_folders = read_config().get("mod_folders")
        merged_folders = dict(stored_folders) if isinstance(stored_folders, dict) else {}
        merged_folders.update(self.mod_folders)
        config["mod_folders"] = merged_folders
        # other views share the file, so keep their mutes too
        muted = set(read_config().get("pack_muted", []) or [])
        config["pack_muted"] = sorted(muted | self.pack_muted)
        # self-updater settings live in their own key
        app_update_prefs = read_config().get("app_update")
        if app_update_prefs is not None:
            config["app_update"] = app_update_prefs
        # download shelf prefs, language and custom GitHub repositories
        for key in ("download_view", "github_sources", "language", "ui_scale"):
            stored = read_config().get(key)
            if stored is not None:
                config[key] = stored
        # arcBarber's advanced modpack-root override lives in its own key
        arcbarber_prefs = read_config().get("arcbarber")
        if arcbarber_prefs is not None:
            config["arcbarber"] = arcbarber_prefs
        updater = getattr(self.window(), "updater", None)
        if updater is not None:
            config["update_prefs"] = updater.prefs
        github = getattr(self.window(), "github", None)
        if github is not None and github.token:
            config["github_token"] = github.token
        if self.mode == "recomp":
            config["recomp_path"] = self.display_path
        # kept in every mode: the recomp dump is the reference the trimmed
        # arc check in the emulator modes compares mods against
        recomp_root = (getattr(self, "paths", {}) or {}).get("recomp") or ""
        if recomp_root:
            config["recomp_root"] = redact_path(recomp_root)
        try:
            if self.splitter is not None and self._splitter_user_set:
                config["splitter_sizes"] = list(self.splitter.sizes())
                config["splitter_user_set"] = True
        except Exception:
            pass
        try:
            if (self._download_strip_height and self._download_strip_user_set
                    and getattr(self, "download_strip", None) is not None):
                config["download_strip_height"] = int(self._download_strip_height)
                config["download_strip_user_set"] = True
        except Exception:
            pass
        write_config(config)

    # paths
    # path helpers
    def _update_path_display(self, path):
        if path:
            self._last_real_path = path
            self.display_path = redact_path(path)
            self.path_edit.setText(self.display_path)
        else:
            self._last_real_path = ""
            self.display_path = ""
            self.path_edit.setText("")
        self._refresh_structure_sign()

    def _get_current_path(self):
        entry = self.path_edit.text().strip()
        if entry != self.display_path:
            return os.path.expanduser(unredact_path(entry))
        return self._last_real_path

    def _current_display_path(self):
        return self.display_path

    def _scanned_path_matches_entry(self):
        entry = self._get_current_path()
        if not entry:
            return False
        if self.mode in ("ryujinx", "eden"):
            scanned = self.emulator.mods_path
        else:
            scanned = self.recomp.root_path
        if not scanned:
            return False
        try:
            return os.path.normcase(os.path.abspath(entry)) == os.path.normcase(
                os.path.abspath(scanned))
        except Exception:
            return False

    def _arc_reference_root(self):
        # the recomp's dumped game files are the only local copy of the
        # original arcs the emulators make us compare a mod's against
        root = (getattr(self, "paths", {}) or {}).get("recomp") or ""
        if not root:
            return None
        for candidate in (root, os.path.join(root, "data", "romfs"),
                          os.path.join(root, "romfs"),
                          os.path.join(root, "data")):
            if candidate and os.path.isdir(candidate):
                return candidate
        return None

    def _refresh_structure_sign(self):
        path = self._get_current_path()
        if not path:
            self.structure_warning.hide()
        elif self.mode == "recomp":
            ok, message, _suggested = self.recomp.structure_status(path)
            self._set_structure_sign(ok, message)
        else:
            ok, message, _suggested = self.emulator.structure_status(path)
            self._set_structure_sign(ok, message)
        self._refresh_game_sign()

    def _set_structure_sign(self, ok, message):
        if ok:
            self.structure_warning.hide()
        else:
            self.structure_warning.setText("\u26a0  " + message)
            self.structure_warning.show()

    def _refresh_game_sign(self):
        # the game the emulator loads, not the emulator build: mods and
        # cheats here are written for MHGU 1.4.0
        if self.mode == "recomp":
            self.game_info = None
            self.game_warning.hide()
            return None
        info = game_version.report(self.mode, self.emulator.mods_path)
        self.game_info = info
        message = info.message()
        if message:
            self.game_warning.setText("\u26a0  " + message)
            self.game_warning.setToolTip(info.tooltip())
            self.game_warning.show()
        else:
            self.game_warning.hide()
        return info

    # known packs
    def _pack_root(self):
        if self.mode == "recomp":
            return self.recomp.mods_path
        return self.emulator.mods_path

    def _check_pack(self):
        # packaging fingerprint, runs beside the scan
        root = self._pack_root()
        if not root or packs.folder_key(root) in self.pack_muted:
            self._pack_finding = None
            self._refresh_pack_sign()
            return
        if (self._pack_finding and packs.folder_key(
                self._pack_finding["where"]) != packs.folder_key(root)):
            self._pack_finding = None
            self._refresh_pack_sign()
        run_in_thread(self, packs.scan_root, root,
                      on_done=self._on_pack_scanned,
                      on_error=lambda _error: None)

    def _on_pack_scanned(self, finding):
        if self._closing:
            return
        root = self._pack_root() or ""
        if finding and packs.folder_key(finding["where"]) != packs.folder_key(root):
            return
        self._pack_finding = finding
        self._refresh_pack_sign()

    def _refresh_pack_sign(self):
        finding = self._pack_finding
        if not finding or packs.folder_key(finding["where"]) in self.pack_muted:
            self.pack_warning.hide()
            return
        self.pack_warning.setText(
            "\u26a0  Looks like <b>%s</b> \u2014 a repack of other authors' "
            "mods.  <a href=\"details\" style=\"color:%s;\">details</a>"
            % (finding["name"], Colors.CHEAT_MOD))
        self.pack_warning.setToolTip(finding["note"])
        self.pack_warning.show()

    def _pack_gate(self, action):
        # the banner is easy to miss, so apply and launch ask once more;
        # rescan here rather than trust the finding from the last scan
        root = self._pack_root()
        if not root or packs.folder_key(root) in self.pack_muted:
            return True
        finding = packs.scan_root(root)
        self._pack_finding = finding
        self._refresh_pack_sign()
        if not finding:
            return True
        return dialogs.PackWarningDialog.proceed(self, finding, action)

    def _show_pack_details(self, _link=None):
        finding = self._pack_finding
        if not finding:
            return
        if dialogs.PackWarningDialog.details(self, [finding]):
            self.pack_muted.add(packs.folder_key(finding["where"]))
            self._refresh_pack_sign()
            self.save_config()

    def show_game_version_report(self):
        # explicit check, the banner only speaks up when something is off
        if self.mode == "recomp":
            dialogs.info(self, "MHGU Version",
                         "This check reads the game the emulators load. "
                         "Recomp mode runs its own copy of the game.")
            return
        if not self.emulator.mods_path:
            dialogs.info(self, "MHGU Version", "Set the mods folder first.")
            return
        info = game_version.report(self.mode, self.emulator.mods_path)
        expected = game_version.EXPECTED
        lines = []
        if info.verdict == "ok":
            lines.append("MHGU %s is installed." % info.version)
            lines.append("Mods and cheats expect %s, so this matches." % expected)
        elif info.verdict == "old":
            if info.version:
                lines.append("MHGU %s is installed, but mods and cheats here "
                             "expect %s." % (info.version, expected))
            else:
                lines.append("The MHGU program on this install is not the "
                             "%s build." % expected)
            lines.append("")
            lines.append("Install the %s update in %s, then rescan. "
                         "Cheats key off the build id, so an older game "
                         "will not load them." % (expected, info.name))
        elif info.verdict == "unverified":
            lines.append("An MHGU update is installed, but dreamSort cannot "
                         "read its version from %s's files." % info.name)
            lines.append("Check the game's update in %s: it should be %s."
                         % (info.name, expected))
        else:
            lines.append("The game files were not found next to the mods "
                         "folder, so the version is unknown.")
            lines.append("Ryujinx keeps them in games\\%s, Eden under "
                         "nand\\user\\Contents\\registered."
                         % game_version.TITLE_ID)
        detail = info.tooltip()
        if detail:
            lines.append("")
            lines.append(detail)
        dialogs.info(self, "MHGU Version", "\n".join(lines))


    def _on_path_edited(self):
        self._pack_finding = None
        self._refresh_pack_sign()
        self._structure_timer.start(250)

    def refresh_details(self):
        # the open sheet fixes its colours when it is drawn, so draw it
        # again after a theme change, without asking the window for room
        if not self.current_details_mod or self.current_state == "working":
            return
        self.details.quiet = True
        try:
            self.show_details(self.current_details_mod)
        finally:
            QTimer.singleShot(200, lambda: setattr(self.details, "quiet", False))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # the page still has its old width here, so look again once laid out
        QTimer.singleShot(0, self._fit_action_row)

    def _fit_action_row(self):
        # a narrow window keeps the left buttons as icons; tooltips stay
        bar = getattr(self, "top_bar", None)
        if bar is None or not bar.isVisible():
            return
        if self._wide_actions is None:
            self._wide_actions = self.action_row.sizeHint().width()
        edges = bar.layout().contentsMargins()
        room = bar.width() - edges.left() - edges.right()
        # strict: the wide row cannot shrink below its own width, so that
        # is already too narrow
        wide = self._wide_actions < room
        if wide == self._actions_wide:
            return
        self._actions_wide = wide
        for button, text in ((self.import_mods_btn, "Import Mods"),
                             (self.gamebanana_btn, "Download"),
                             (self.refresh_btn, "Refresh"),
                             (self.more_btn, "More")):
            button.setText(text if wide else "")

    # ui
    def _build_ui(self):
        root = QVBoxLayout(self)
        ui_scale.set_margins(root, 0, 0, 0, 0)
        ui_scale.set_spacing(root, 0)

        self.stack = QStackedWidget(self)
        root.addWidget(self.stack)

        self.main_page = QWidget(self.stack)
        page = QVBoxLayout(self.main_page)
        ui_scale.set_margins(page, 10, 8, 10, 8)
        ui_scale.set_spacing(page, 6)

        page.addWidget(self._build_top_bar(), 0)

        self.splitter = QSplitter(Qt.Horizontal, self.main_page)
        ui_scale.set_handle_width(self.splitter, 6)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self._build_list_panel())
        self.splitter.addWidget(self._build_details_column())
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.splitterMoved.connect(self._on_splitter_moved)
        self.download_strip = self._build_download_strip()

        # list area over the strip, so the strip's edge can be dragged
        self.content_splitter = QSplitter(Qt.Vertical, self.main_page)
        ui_scale.set_handle_width(self.content_splitter, 6)
        self.content_splitter.setChildrenCollapsible(False)
        self.content_splitter.addWidget(self.splitter)
        self.content_splitter.addWidget(self.download_strip)
        self.content_splitter.setStretchFactor(0, 1)
        self.content_splitter.setStretchFactor(1, 0)
        self.content_splitter.splitterMoved.connect(self._on_content_splitter_moved)
        page.addWidget(self.content_splitter, 1)

        page.addWidget(self._build_bottom_bar(), 0)

        self.overlay_page = self._build_overlay()
        self.stack.addWidget(self.main_page)
        self.stack.addWidget(self.overlay_page)
        self.stack.setCurrentWidget(self.main_page)

        self._structure_timer = QTimer(self)
        self._structure_timer.setSingleShot(True)
        self._structure_timer.timeout.connect(self._refresh_structure_sign)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self.save_config)

    def _build_top_bar(self):
        t = i18n.t
        bar = QWidget(self.main_page)
        self.top_bar = bar
        layout = QVBoxLayout(bar)
        ui_scale.set_margins(layout, 0, 0, 0, 0)
        ui_scale.set_spacing(layout, 4)

        path_row = QHBoxLayout()
        ui_scale.set_spacing(path_row, 4)
        self.path_edit = QLineEdit(bar)
        self.path_edit.setPlaceholderText(t("shell.path.mods"))
        self.path_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.path_edit.textChanged.connect(self._on_path_edited)
        path_row.addWidget(self.path_edit, 1)

        self.browse_btn = QPushButton("\U0001f4c1", bar)
        ui_scale.set_fixed(self.browse_btn, w=44)
        self.browse_btn.setToolTip(t("shell.browse.tooltip"))
        self.browse_btn.clicked.connect(self.select_folder)
        path_row.addWidget(self.browse_btn)
        layout.addLayout(path_row)

        # one row: the four buttons in use, the rest under More
        actions = QHBoxLayout()
        ui_scale.set_spacing(actions, 6)
        self.action_row = actions

        self.import_mods_btn = QPushButton(t("shell.import"), bar)
        set_icon(self.import_mods_btn, "folder")
        self.import_mods_btn.setToolTip(t("shell.import.tooltip"))
        self.import_mods_btn.clicked.connect(self.import_mods_popup)
        actions.addWidget(self.import_mods_btn)

        self.gamebanana_btn = QPushButton(t("shell.download"), bar)
        set_icon(self.gamebanana_btn, "download")
        self.gamebanana_btn.setToolTip(t("shell.download.tooltip"))
        self.gamebanana_btn.clicked.connect(self.open_gamebanana_catalog)
        actions.addWidget(self.gamebanana_btn)

        self.refresh_btn = QPushButton(t("shell.refresh"), bar)
        set_icon(self.refresh_btn, "refresh")
        self.refresh_btn.setToolTip(t("shell.refresh.tooltip"))
        self.refresh_btn.clicked.connect(self.refresh_mods)
        actions.addWidget(self.refresh_btn)

        # one Cheats dropdown where the three fixed buttons were
        self.cheat_menu = QMenu(bar)
        self.cheat_menu.setToolTipsVisible(True)
        self.cheat_menu.aboutToShow.connect(self._fill_cheat_menu)
        self.cheat_btn = PopupButton(t("shell.cheats"), self.cheat_menu, bar)
        self.cheat_btn.setText(t("shell.cheats.dropdown"))
        self.cheat_btn.setToolTip(t("shell.cheats.tooltip"))
        actions.addWidget(self.cheat_btn)

        # eden cheat switch
        self.eden_settings_btn = QPushButton(t("shell.eden_settings"), bar)
        ui_scale.set_limits(self.eden_settings_btn, min_w=140)
        self.eden_settings_btn.setToolTip(t("shell.eden_settings.tooltip"))
        self.eden_settings_btn.clicked.connect(self.eden_settings_popup)
        self.eden_settings_btn.hide()
        actions.addWidget(self.eden_settings_btn)

        # the overflow button sits at the end of the left group
        self.more_menu = QMenu(bar)
        self.more_menu.setToolTipsVisible(True)
        self.more_menu.aboutToShow.connect(self._fill_more_menu)
        self.more_btn = PopupButton(t("shell.more"), self.more_menu, bar)
        set_icon(self.more_btn, "more")
        self.more_btn.setToolTip(t("shell.more.tooltip"))
        actions.addWidget(self.more_btn)

        actions.addStretch(1)

        self.apply_btn = QPushButton(t("shell.apply"), bar)
        self.apply_btn.setObjectName("applyBtn")
        set_icon(self.apply_btn, "check")
        self.apply_btn.setToolTip(t("shell.apply.tooltip"))
        self.apply_btn.clicked.connect(self.apply_changes)
        actions.addWidget(self.apply_btn)

        self.launch_btn = QPushButton(t("shell.launch"), bar)
        self.launch_btn.setObjectName("primaryBtn")
        set_icon(self.launch_btn, "play")
        self.launch_btn.setToolTip(t("shell.launch.tooltip"))
        self.launch_btn.clicked.connect(self.launch_game)
        actions.addWidget(self.launch_btn)
        layout.addLayout(actions)

        self.structure_warning = QLabel("", bar)
        self.structure_warning.setObjectName("warningBanner")
        self.structure_warning.setWordWrap(True)
        self.structure_warning.hide()
        layout.addWidget(self.structure_warning)

        self.game_warning = QLabel("", bar)
        self.game_warning.setObjectName("versionBanner")
        self.game_warning.setWordWrap(True)
        self.game_warning.hide()
        layout.addWidget(self.game_warning)

        self.pack_warning = QLabel("", bar)
        self.pack_warning.setObjectName("packBanner")
        self.pack_warning.setWordWrap(True)
        self.pack_warning.setTextFormat(Qt.RichText)
        self.pack_warning.linkActivated.connect(self._show_pack_details)
        self.pack_warning.hide()
        layout.addWidget(self.pack_warning)
        return bar

    def _fill_cheat_menu(self):
        # filled on each open, so the items follow the mode in use
        menu = self.cheat_menu
        menu.clear()
        if self.mode == "ryujinx":
            menu.addAction(action_icon("check"),
                           i18n.t("menu.cheats.preview_enabled"),
                           self.preview_enabled_cheats_popup)
            menu.addSeparator()
        elif self.mode == "eden":
            menu.addAction(action_icon("check"),
                           i18n.t("menu.cheats.preview"),
                           self.preview_enabled_cheats_popup)
            menu.addSeparator()
        menu.addAction(action_icon("download"), i18n.t("menu.cheats.import"),
                       self.import_cheat_popup)
        menu.addAction(action_icon("ban"),
                       i18n.t("menu.cheats.disable_all"),
                       self.clear_all_cheats)

    def _fill_more_menu(self):
        # filled on each open, so the icons follow the theme in use
        menu = self.more_menu
        menu.clear()
        for text, icon, tip, slot in (
                (i18n.t("menu.more.scan"), "scan",
                 i18n.t("menu.more.scan.tip"), self.run_scan),
                (i18n.t("menu.more.open_mods"), "folder",
                 i18n.t("menu.more.open_mods.tip"), self.open_mod_directory),
                (i18n.t("menu.more.autofind"), "find",
                 i18n.t("menu.more.autofind.tip"), self._auto_find_mods),
                ("arcBarber\u2026", "scissors",
                 "Fade, clip, trim, regrow and comb .arc mods (arcBarber v2)",
                 self.open_arcbarber)):
            menu.addAction(action_icon(icon), text, slot).setToolTip(tip)
        # debug switch: serve the offline bootleg showcase in the downloader
        demo = menu.addAction(action_icon("download"),
                              i18n.t("menu.more.demo"),
                              self._toggle_demo_catalog)
        demo.setCheckable(True)
        demo.setChecked(demo_enabled())
        demo.setToolTip(i18n.t("menu.more.demo.tip"))
        menu.addSeparator()
        tools = self._imported_tools()
        if tools:
            tools_menu = menu.addMenu(i18n.t("menu.more.tools"))
            for record in tools:
                action = tools_menu.addAction(
                    record.get("name") or str(record.get("tool_id") or "Tool"),
                    lambda _checked=False, item=record: self._launch_tool(item))
                action.setToolTip(i18n.t(
                    "menu.more.launch_tip",
                    name=record.get("name") or "tool"))
            tools_menu.addSeparator()
            folder_menu = tools_menu.addMenu(i18n.t("menu.more.tool_folder"))
            for record in tools:
                folder_menu.addAction(
                    record.get("name") or str(record.get("tool_id") or "Tool"),
                    lambda _checked=False, item=record:
                    self._open_tool_folder(item))
            menu.addSeparator()
        menu.addAction(action_icon("ban"), i18n.t("menu.more.disable_mods"),
                       self.clear_all_mods).setToolTip(
            i18n.t("menu.more.disable_mods.tip"))

    def _toggle_demo_catalog(self, checked=None):
        # persists in download_view so the next dialog opens in demo mode
        prefs = read_view_prefs()
        prefs["demo"] = (not prefs.get("demo") if checked is None
                         else bool(checked))
        write_view_prefs(prefs)
        if self.view is not None:
            self.view._status(
                "Offline demo catalog enabled: the Mod Downloader will serve "
                "the bootleg showcase." if prefs["demo"] else
                "Offline demo catalog disabled: the Mod Downloader will use "
                "GameBanana.")

    def _imported_tools(self):
        tools = []
        try:
            registry = tool_registry.read_registry()
        except Exception:
            registry = {}
        for record in registry.values():
            if not isinstance(record, dict) or record.get("bundled"):
                continue
            if not record.get("entry") or not tool_registry.tool_dir(record):
                continue
            tools.append(record)
        return sorted(tools, key=lambda item: str(item.get("name") or "").casefold())

    def _launch_tool(self, record):
        if not launch_tool(record):
            dialogs.warn(self, i18n.t("error.title.tool_missing"),
                         i18n.t("error.msg.tool_cannot_start", name=record.get("name") or "That tool"))
            return
        self._status("Launched tool '%s'." % record.get("name", ""))

    def _open_tool_folder(self, record):
        folder = tool_registry.tool_dir(record)
        if folder and os.path.isdir(folder):
            open_in_file_explorer(folder)
        else:
            dialogs.warn(self, i18n.t("error.title.not_found"), i18n.t("error.msg.tool_folder_missing", path=redact_path(folder)))

    def _legend_item(self, color, text, parent):
        holder = QWidget(parent)
        box = QHBoxLayout(holder)
        ui_scale.set_margins(box, 0, 0, 0, 0)
        ui_scale.set_spacing(box, 4)
        swatch = QLabel(holder)
        ui_scale.set_fixed(swatch, w=10, h=10)
        swatch.setStyleSheet("background:%s; border:1px solid %s; border-radius:2px;"
                             % (color, color))
        box.addWidget(swatch)
        label = QLabel(text, holder)
        label.setStyleSheet("color: %s; background: transparent;" % Colors.TEXT_MUTED)
        box.addWidget(label)
        return holder

    def _build_list_panel(self):
        t = i18n.t
        panel = QFrame(self.main_page)
        panel.setObjectName("listPanel")
        layout = QVBoxLayout(panel)
        ui_scale.set_margins(layout, 4, 4, 4, 4)
        ui_scale.set_spacing(layout, 4)

        header = QLabel(t("shell.load_order"), panel)
        header.setObjectName("panelHeader")
        layout.addWidget(header, 0)

        view_row = QHBoxLayout()
        ui_scale.set_spacing(view_row, 4)
        self.view_group = QButtonGroup(self)
        self.view_group.setExclusive(True)
        self.list_button = QPushButton(t("shell.list_view"), panel)
        self.list_button.setObjectName("viewBtn")
        self.list_button.setCheckable(True)
        self.list_button.setChecked(True)
        ui_scale.set_limits(self.list_button, min_w=90)
        self.tree_button = QPushButton(t("shell.tree_view"), panel)
        self.tree_button.setObjectName("viewBtn")
        self.tree_button.setCheckable(True)
        ui_scale.set_limits(self.tree_button, min_w=90)
        self.view_group.addButton(self.list_button)
        self.view_group.addButton(self.tree_button)
        self.list_button.clicked.connect(lambda: self.switch_view("list"))
        self.tree_button.clicked.connect(lambda: self.switch_view("tree"))
        view_row.addWidget(self.list_button)
        view_row.addWidget(self.tree_button)
        view_row.addStretch(1)
        layout.addLayout(view_row, 0)

        legend = QHBoxLayout()
        ui_scale.set_spacing(legend, 10)
        for color, text in (
                (Colors.RESOLVED_CONFLICT, t("shell.legend.wins")),
                (Colors.CONFLICT, t("shell.legend.loses")),
                (Colors.NO_CONFLICT_FILL, t("shell.legend.loaded")),
                (Colors.DRAG_HIGHLIGHT, t("shell.legend.selected")),
                (Colors.DISABLED, t("shell.legend.disabled"))):
            item = self._legend_item(color, text, panel)
            self._legend_items.append(item)
            legend.addWidget(item)
        legend.addStretch(1)
        layout.addLayout(legend, 0)

        self.view_stack = QStackedWidget(panel)
        self.list_widget = ModListWidget(accept_drops=True)
        self.list_widget.dropPaths.connect(self._on_paths_dropped)
        self.list_widget.reorderRequested.connect(
            lambda mod_id, index: self._on_reorder_requested(mod_id, index,
                                                             self.list_widget))
        self.list_scroll = ModScrollArea(self.list_widget)
        self.list_scroll.stepRequested.connect(self._step_selection)
        self.tree = ConflictTree(panel)
        self.view_stack.addWidget(self.list_scroll)
        self.view_stack.addWidget(self.tree)
        layout.addWidget(self.view_stack, 1)

        self.selection_bar = QFrame(panel)
        self.selection_bar.setObjectName("selectionBar")
        bar_layout = QHBoxLayout(self.selection_bar)
        ui_scale.set_margins(bar_layout, 10, 4, 8, 4)
        ui_scale.set_spacing(bar_layout, 8)
        self.selection_label = QLabel("", self.selection_bar)
        self.selection_label.setObjectName("selectionLabel")
        bar_layout.addWidget(self.selection_label, 1)
        self.selection_clear_btn = QPushButton(
            i18n.t("shell.clear_selection"), self.selection_bar)
        ui_scale.set_limits(self.selection_clear_btn, min_w=130)
        self.selection_clear_btn.clicked.connect(self.clear_selection)
        bar_layout.addWidget(self.selection_clear_btn)
        self.selection_bar.hide()
        layout.addWidget(self.selection_bar, 0)
        return panel

    def _build_details_column(self):
        frame = QFrame(self.main_page)
        frame.setObjectName("detailsPanel")
        layout = QVBoxLayout(frame)
        ui_scale.set_margins(layout, 4, 4, 4, 4)
        ui_scale.set_spacing(layout, 4)

        header = QLabel(i18n.t("shell.details"), frame)
        header.setObjectName("panelHeader")
        layout.addWidget(header, 0)

        self.download_summary = QLabel("", frame)
        self.download_summary.setStyleSheet("color: %s; background: transparent;"
                                             % Colors.TEXT_MUTED)
        layout.addWidget(self.download_summary, 0)

        self.details = DetailsPanel(frame)
        self.details.overflow.connect(self._grow_for_details)
        self.details.placeholder()
        layout.addWidget(self.details, 1)
        return frame

    def _grow_for_details(self, deficit):
        # the sheet's last row must not sit on the window border
        window = self.window()
        if window is None or window.isMaximized() or window.isFullScreen():
            return
        screen = window.screen()
        if screen is None:
            return
        room = screen.availableGeometry().bottom() - window.frameGeometry().bottom()
        grow = min(deficit, room)
        if grow > 0:
            window.resize(window.width(), window.height() + grow)

    def _build_download_strip(self):
        # the strip sits flush under the splitter handle
        holder = QWidget(self.main_page)
        holder.setObjectName("downloadStripHolder")
        ui_scale.set_limits(holder, min_h=104)
        box = QVBoxLayout(holder)
        ui_scale.set_margins(box, 0, 0, 0, 0)
        ui_scale.set_spacing(box, 0)

        frame = QFrame(holder)
        frame.setObjectName("listPanel")
        service = getattr(self.window(), "gb_service", None)
        self.download_panel = None
        layout = QVBoxLayout(frame)
        ui_scale.set_margins(layout, 4, 4, 4, 4)
        if service is not None:
            self._known_download_ids = {entry["id"] for entry in service.entries()}
            self.download_panel = DownloadQueuePanel(service, frame)
            self.download_panel.open_folder_requested.connect(
                self._open_downloads_folder)
            service.queue_changed.connect(self._refresh_download_summary)
            layout.addWidget(self.download_panel)

        box.addWidget(frame)
        holder.hide()
        return holder

    def _refresh_download_summary(self):
        service = getattr(self.window(), "gb_service", None)
        if service is None:
            return
        entries = service.entries()
        entry_ids = {entry["id"] for entry in entries}
        added = entry_ids - self._known_download_ids
        self._known_download_ids = entry_ids
        if added and self.download_strip.isHidden():
            self._set_download_strip_open(True)
        active = service.active_count()
        ready = sum(1 for e in entries if e["status"] == "ready")
        if active:
            self.download_summary.setText("Downloads: %d active" % active)
        elif ready:
            self.download_summary.setText("Downloads: %d ready to install" % ready)
        else:
            self.download_summary.setText("")

    def _toggle_download_strip(self):
        self._set_download_strip_open(self.download_strip.isHidden())

    def _set_download_strip_open(self, opened):
        self.download_strip.setVisible(opened)
        self.downloads_btn.setText("Downloads \u25be" if opened
                                   else "Downloads \u25b4")
        self.downloads_btn.setAccessibleName(
            "Close downloads" if opened else "Open downloads")
        if opened:
            self._apply_download_strip_height()

    def _on_content_splitter_moved(self, _pos, _index):
        # a real drag is worth remembering
        self._download_strip_height = self.download_strip.height()
        self._download_strip_user_set = True
        self._save_timer.start(500)

    def _apply_download_strip_height(self):
        # reopen at the last dragged height, leaving room for the list
        strip = self.download_strip
        total = self.content_splitter.height()
        height = self._download_strip_height or 200
        if total > 0:
            height = min(height, total - 120)
        height = max(height, strip.minimumHeight())
        self.content_splitter.setSizes([max(1, total - height), height])
        self._download_strip_height = height

    def _open_downloads_dialog(self):
        service = getattr(self.window(), "gb_service", None)
        if service is None:
            return
        self._downloads_dialog = DownloadsDialog(service, self)
        self._downloads_dialog.panel.open_folder_requested.connect(
            self._open_downloads_folder)
        self._downloads_dialog.open()

    def _open_downloads_folder(self):
        directory = os.path.join(os.path.dirname(config_path()), "downloads")
        os.makedirs(directory, exist_ok=True)
        open_in_file_explorer(directory)

    def _build_bottom_bar(self):
        bar = QWidget(self.main_page)
        layout = QHBoxLayout(bar)
        ui_scale.set_margins(layout, 2, 2, 2, 0)
        ui_scale.set_spacing(layout, 6)

        self.status_label = QLabel("", bar)
        self.status_label.setObjectName("statusLabel")
        self.status_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        layout.addWidget(self.status_label, 1)

        self.updates_btn = QPushButton(i18n.t("shell.check_updates"), bar)
        ui_scale.set_limits(self.updates_btn, min_w=120)
        self.updates_btn.setToolTip(i18n.t("shell.check_updates.tooltip"))
        self.updates_btn.clicked.connect(self.show_updates)
        self.updates_progress_label = QLabel(
            i18n.t("shell.checking_updates"), bar)
        self.updates_progress_label.hide()
        layout.addWidget(self.updates_progress_label, 0)
        self.updates_progress = QProgressBar(bar)
        self.updates_progress.setRange(0, 0)
        self.updates_progress.setTextVisible(False)
        ui_scale.set_fixed(self.updates_progress, w=80)
        self.updates_progress.hide()
        layout.addWidget(self.updates_progress, 0)
        layout.addWidget(self.updates_btn, 0)

        self.downloads_btn = QPushButton(i18n.t("shell.downloads"), bar)
        ui_scale.set_limits(self.downloads_btn, min_w=110)
        self.downloads_btn.setAccessibleName(i18n.t("shell.downloads.accessible"))
        self.downloads_btn.clicked.connect(self._toggle_download_strip)
        layout.addWidget(self.downloads_btn, 0)

        profile_label = QLabel(i18n.t("shell.layout"), bar)
        profile_label.setStyleSheet("color: %s; background: transparent;"
                                    % Colors.TEXT_MUTED)
        layout.addWidget(profile_label, 0)

        self.profile_combo = QComboBox(bar)
        ui_scale.set_fixed(self.profile_combo, w=180)
        self.profile_combo.activated.connect(self._on_profile_selected)
        layout.addWidget(self.profile_combo, 0)

        self.profile_btn = QPushButton(i18n.t("shell.profile"), bar)
        ui_scale.set_limits(self.profile_btn, min_w=96)
        self.profile_btn.clicked.connect(self._show_profile_menu)
        layout.addWidget(self.profile_btn, 0)
        return bar

    def _build_overlay(self):
        overlay = QFrame(self.main_page)
        overlay.setObjectName("progressOverlay")
        layout = QVBoxLayout(overlay)
        ui_scale.set_margins(layout, 40, 40, 40, 40)
        ui_scale.set_spacing(layout, 10)
        layout.addStretch(1)

        card = QFrame(overlay)
        card.setObjectName("progressCard")
        ui_scale.set_limits(card, min_w=460)
        ui_scale.set_limits(card, max_w=560)
        card_layout = QVBoxLayout(card)
        ui_scale.set_margins(card_layout, 24, 20, 24, 20)
        ui_scale.set_spacing(card_layout, 12)

        self.progress_header = QLabel(i18n.t("shell.applying"), card)
        header_font = self.progress_header.font()
        header_font.setPointSizeF(ui_scale.pt(15))
        header_font.setBold(True)
        self.progress_header.setFont(header_font)
        self.progress_header.setWordWrap(True)
        card_layout.addWidget(self.progress_header)

        self.progress_bar = QProgressBar(card)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        card_layout.addWidget(self.progress_bar)

        self.progress_detail = QLabel(i18n.t("shell.initializing"), card)
        self.progress_detail.setWordWrap(True)
        self.progress_detail.setStyleSheet("color: %s; background: transparent;"
                                          % Colors.TEXT_MUTED)
        card_layout.addWidget(self.progress_detail)

        layout.addWidget(card, 0, Qt.AlignHCenter)
        layout.addStretch(1)
        return overlay

    # mode
    def _default_path_for_mode(self):
        saved = (self._saved_paths or {}).get(self.mode, "")
        if saved:
            return expand_path(saved)
        if self.mode == "recomp":
            if self.recomp_exe_path:
                return os.path.dirname(self.recomp_exe_path)
            return ""
        if self.mode == "eden":
            # only the installed profile
            appdata = os.environ.get("APPDATA", "")
            title = getattr(self.emulator, "TITLE_ID", "")
            if appdata and title:
                candidate = os.path.join(appdata, "eden", "load", title)
                if os.path.isdir(candidate):
                    return candidate
            return ""
        if self.ryujinx_exe_path:
            root = os.path.dirname(self.ryujinx_exe_path)
            candidate = os.path.join(root, "mods", "contents")
            title = str(getattr(self.emulator, "TITLE_ID", "")).lower()
            if os.path.isdir(candidate) and title:
                try:
                    for child in sorted(os.listdir(candidate), key=str.lower):
                        sub = os.path.join(candidate, child)
                        if child.lower() == title and os.path.isdir(sub):
                            return sub
                except OSError:
                    pass
            return root
        return ""

    def _apply_mode_initial(self):
        t = i18n.t
        self.eden_settings_btn.setVisible(self.mode == "eden")
        if self.mode == "recomp":
            self.path_edit.setPlaceholderText(t("shell.path.recomp"))
            self.details.placeholder(t("shell.placeholder.recomp"))
        elif self.mode == "eden":
            self.path_edit.setPlaceholderText(t(
                "shell.path.eden",
                title=getattr(self.emulator, "TITLE_ID", "")))
            self.details.placeholder(t("shell.placeholder.eden"))
        else:
            self.path_edit.setPlaceholderText(t("shell.path.ryujinx"))
            self.details.placeholder(t("shell.placeholder.ryujinx"))
        default_path = self._default_path_for_mode()
        if default_path:
            self._update_path_display(default_path)
        else:
            self._refresh_game_sign()
        self._update_window_title()

    def _mode_label(self):
        return {"recomp": "MHGU Recomp", "eden": "Eden"}.get(
            self.mode, "Ryujinx")

    def _update_window_title(self):
        window = self.window()
        if window is not None:
            window.setWindowTitle(i18n.t(
                "app.window_title_mode", version=VERSION,
                mode=self._mode_label()))

    # scanning
    def refresh_mods(self):
        # same as Scan, but reads the disk again first
        if self._closing or self._scanning or self.current_state == "working":
            return
        app_logging.debug("Refresh requested (mode=%s)", self.mode)
        self._rules_cache.clear()
        self._manifest_cache.clear()
        self._dir_stats_cache.clear()
        self._pack_finding = None
        self._refresh_pack_sign()
        self.run_scan()

    def run_scan(self):
        if self._closing:
            return
        if self._scanning or self.current_state == "working":
            app_logging.debug("Scan skipped (busy or closing)")
            return
        app_logging.debug("Scan requested (mode=%s)", self.mode)
        self._rules_cache = {}
        self._manifest_cache = {}
        if self.mode == "recomp":
            self._scan_recomp()
        else:
            self._scan_ryujinx()

    def _scan_ryujinx(self):
        path = self._get_current_path()
        app_logging.debug("Scan path: %s", path)
        if not path or not os.path.isdir(path):
            app_logging.warning("Scan path is not a folder: %r", path)
            self.emulator.clear_mods_path()
            self._clear_scan_results()
            self._status(i18n.t("status.invalid_path"))
            self._refresh_structure_sign()
            return
        ok, message, suggested = self.emulator.structure_status(path)
        app_logging.debug("Scan structure: ok=%s message=%s suggested=%s",
                          ok, message, suggested)
        if not ok:
            app_logging.warning("Invalid mods folder: %s", path)
            self.emulator.clear_mods_path()
            self._clear_scan_results()
            status = i18n.t("structure.invalid.mods", message=message)
            if suggested:
                status += i18n.t("structure.try", path=suggested)
            self._status(status)
            self._refresh_structure_sign()
            return
        if not self.emulator.set_mods_path(path):
            app_logging.error("Could not open mods folder: %s", path)
            self.emulator.clear_mods_path()
            self._clear_scan_results()
            self._status(i18n.t("status.open_mods_failed"))
            return

        self.current_details_mod = None
        self.details.placeholder(i18n.t("shell.placeholder.ryujinx"))
        self._status(i18n.t("status.scanning"))
        self._scanning = True
        app_logging.info("Scan started: %s", path)
        run_in_thread(self, self._scan_emulator_job, path,
                      on_done=self._on_emulator_scanned,
                      on_error=self._on_scan_error)

    def _scan_emulator_job(self, _path):
        app_logging.debug("Scan job running: %s", _path)
        self._dir_stats_cache.clear()
        self._sweep_staging()
        self.emulator.scan_and_analyze()
        self._initialize_pending_cheats()
        return dict(self.pending_cheat_selections)

    def _on_emulator_scanned(self, pending_cheats):
        self._scanning = False
        if self._closing:
            # window already closed
            return
        self._clear_unapplied()
        self.pending_cheat_selections = pending_cheats
        self.populate_mod_list()
        order_adjusted = self._apply_manifest_load_order()
        self.update_all_border_colors()
        if order_adjusted:
            self._renumber_mod_rows()
        if self.view_mode == "tree":
            self.populate_mod_tree()
        focus_cheat = self._pending_details_cheat
        self._pending_details_cheat = None
        if (focus_cheat and self.mode == "eden"
                and focus_cheat in self.emulator.cheat_states()):
            self._show_eden_cheat_details(focus_cheat)
        count = len(self.emulator.load_order)
        conflict_count = len(self._live_conflict_mod_ids())
        app_logging.info("Scan complete: %d mods, %d conflicts",
                         count, conflict_count)
        if conflict_count:
            message = i18n.t("status.loaded.mods_conflicts", mods=count,
                             conflicts=conflict_count)
        else:
            message = i18n.t("status.loaded.mods_ok", mods=count)
        if self.mode == "eden":
            states = self.emulator.cheat_states()
            on = sum(1 for value in states.values() if value)
            message = i18n.t("status.loaded.eden", mods=count,
                             conflicts=conflict_count, cheats_on=on,
                             cheats_total=len(states),
                             variant=self.emulator.variant_label())
            self._note_eden_switch(on)
        elif self.emulator.mods_json_path:
            message += "  mods.json: " + redact_path(self.emulator.mods_json_path)
        else:
            message += "  " + i18n.t("status.mods_json_missing")
        self._refresh_structure_sign()
        self._check_pack()
        if self.game_info is not None and self.game_info.version:
            message += "  MHGU " + self.game_info.version
        if order_adjusted:
            self._mark_unapplied(
                message + "  " + i18n.t("status.load_adjusted"))
        else:
            self._status(message)
        self.save_config()
        self._maybe_check_updates()

    def _on_scan_error(self, error_text):
        self._scanning = False
        self._status(i18n.t("status.scan_failed",
                            error=error_text.splitlines()[-1]))
        dialogs.error(self, i18n.t("error.title.scan_failed"), error_text)
        self.save_config()

    # eden switch
    def _eden_cheat_switch(self):
        # eden enables cheats in its ini
        if self.mode != "eden" or not self.emulator.mods_path:
            return None
        return eden_config.cheat_switch(self.emulator.config_dir,
                                        self.emulator.TITLE_ID)

    def _note_eden_switch(self, enabled_cheats=0):
        # warn once per folder
        if not enabled_cheats:
            return
        state = self._eden_cheat_switch()
        if state is None or state["enabled"]:
            return
        folder = self.emulator.mods_path
        if folder in self._eden_switch_noted:
            return
        self._eden_switch_noted.add(folder)
        # deferred
        QTimer.singleShot(0, lambda: self._offer_enable_eden_cheats(state))

    def eden_settings_popup(self):
        state = self._eden_cheat_switch()
        if state is None:
            dialogs.warn(self, i18n.t("error.title.eden_settings"),
                         i18n.t("error.msg.eden_load_folder_first"))
            return
        if state["enabled"]:
            dialogs.info(self, "Eden settings",
                         "Eden starts games with cheats enabled.\n\n"
                         "Source: %s\nGlobal ini: %s"
                         % (state["source"], state["global_path"]))
            return
        self._offer_enable_eden_cheats(state)

    def _offer_enable_eden_cheats(self, state):
        places = [state["global_path"]]
        if state["per_game_present"] and not state["use_global"]:
            places.append(state["per_game_path"])
        answer = dialogs.confirm(
            self, "Eden has cheats switched off",
            "Eden ignores every cheat at startup while its own switch is off, "
            "however the folders are arranged.\n\n"
            "Read from:\n%s\n\n"
            "dreamSort can set enable_cheats_by_default=true there. Close Eden "
            "first, because it writes that file again when it exits.\n\n"
            "Write it now? A .dreamsort.bak copy stays beside the original."
            % "\n".join(places))
        if not answer:
            self._status("Eden's cheat switch was left as it is.")
            return
        ok, message = eden_config.set_enabled(self.emulator.config_dir,
                                              self.emulator.TITLE_ID, True)
        if ok:
            dialogs.info(self, "Eden settings", message)
            self._status("Eden cheats switched on in its own config.")
        else:
            dialogs.error(self, i18n.t("error.title.eden_settings"), message)

    def _scan_recomp(self):
        path = self._get_current_path()
        if not path or not os.path.isdir(path):
            self.recomp.clear_root()
            self._clear_scan_results()
            self._status(i18n.t("status.invalid_path"))
            return
        ok, message, suggested = self.recomp.structure_status(path)
        if not ok:
            self.recomp.clear_root()
            self._clear_scan_results()
            status = i18n.t("structure.invalid.recomp", message=message)
            if suggested:
                status += i18n.t("structure.try", path=suggested)
            self._status(status)
            self._refresh_structure_sign()
            return
        if not self.recomp.set_root(path):
            self.recomp.clear_root()
            self._clear_scan_results()
            self._status(i18n.t("status.open_recomp_failed"))
            return

        self.current_details_mod = None
        self.details.placeholder(i18n.t("shell.placeholder.select"))
        self._status(i18n.t("status.scanning.recomp"))
        self._scanning = True
        run_in_thread(self, self._scan_recomp_job,
                      on_done=self._on_recomp_scanned,
                      on_error=self._on_scan_error)

    def _scan_recomp_job(self):
        self._sweep_staging()
        self.recomp.scan()
        return True

    def _on_recomp_scanned(self, _result):
        self._scanning = False
        self._clear_unapplied()
        view_state = self._capture_list_view_state()
        self.populate_recomp_list(view_state)
        order_adjusted = self._apply_manifest_load_order()
        if order_adjusted:
            # rebuild so both sections follow the adjusted order
            for index, clean in enumerate(self._recomp_load_order_ids()):
                data = self.recomp.mods.get(clean)
                if data is not None:
                    data["order"] = index
            self.populate_recomp_list(view_state)
        if self.view_mode == "tree":
            self.populate_recomp_tree()
        status = i18n.t(
            "status.loaded.recomp",
            mods=len(self.recomp.mods), cheats=len(self.recomp.cheats),
            plugins=len(self.recomp.plugins),
            patches=len(self.recomp.patches),
            modules=len(self.recomp.modules))
        if order_adjusted:
            self._mark_unapplied(
                status + "  " + i18n.t("status.load_adjusted"))
        else:
            self._status(status)
        self._refresh_structure_sign()
        self._check_pack()
        self.save_config()
        self._maybe_check_updates()

    def _clear_scan_results(self):
        self.list_widget.clear_items()
        self.recomp_mods_section = None
        self.recomp_romfs_section = None
        self.recomp_plugin_mods_section = None
        self.mod_section = None
        self.mod_rows = {}
        self._rows_by_id = {}
        self.mod_enabled = {}
        self.cheat_rows = {}
        self.patch_rows = {}
        self.plugin_rows = {}
        self.module_rows = {}
        self.module_enabled = {}
        self.file_rows = {}
        self.selected_files = set()
        self.pending_cheat_selections = {}
        self.tree.clear_items()
        self.selected_mods.clear()
        self._update_selection_bar()
        self.details.clear()
        self.details.placeholder(i18n.t("shell.placeholder.select"))
        self._pack_finding = None
        self._refresh_pack_sign()

    def _capture_list_view_state(self):
        sections = {}
        for widget in getattr(self.list_widget, "_items", ()):
            if isinstance(widget, CollapsibleSection):
                sections[widget.title_text] = bool(widget.collapsed)
        bar = self.list_scroll.verticalScrollBar()
        maximum = bar.maximum()
        return {
            "sections": sections,
            "scroll": bar.value(),
            "bottom": bool(maximum > 0 and bar.value() >= maximum),
        }

    def _restore_list_view_state(self, state):
        if not state or not state.get("sections"):
            return

        def apply_scroll():
            try:
                bar = self.list_scroll.verticalScrollBar()
            except RuntimeError:
                return
            target = (bar.maximum() if state.get("bottom")
                      else state.get("scroll", 0))
            bar.setValue(max(0, min(int(target), bar.maximum())))

        self.list_widget._layout.activate()
        self.list_widget.adjustSize()
        apply_scroll()
        QTimer.singleShot(0, apply_scroll)

    # populate (ryujinx)
    def populate_mod_list(self, keep_state=None):
        view_state = (self._capture_list_view_state()
                      if keep_state is None else keep_state)
        section_states = view_state.get("sections", {})
        self.list_widget.clear_items()
        self.mod_section = None
        self.mod_rows = {}
        self._rows_by_id = {}
        self.mod_enabled = {}
        self.eden_cheat_rows = {}
        self.selected_mods.clear()
        self._update_selection_bar()

        analyzer = self.emulator
        all_mods = analyzer.load_order
        special = analyzer.special_cheats_folder_name
        romfs_mods = [m for m in all_mods
                      if m != special and m not in analyzer.cheat_only_mods]

        def mod_is_on(mod_name):
            # disabled prefix
            if self.mode == "eden":
                return analyzer.is_mod_enabled(mod_name)
            return not mod_name.startswith("~")

        # orderable stack, in the order the loader reads
        mods_title = i18n.t("shell.section.mods", count=len(romfs_mods))
        mods_section = CollapsibleSection(
            mods_title, collapsed=section_states.get(mods_title, False),
            body=ModListWidget())
        mods_section.body.dropPaths.connect(self._on_paths_dropped)
        mods_section.body.reorderRequested.connect(
            lambda mod_id, index: self._on_reorder_requested(
                mod_id, index, mods_section.body))
        mods_section.body.folderMoved.connect(
            lambda folder_id, into, index, body=mods_section.body:
            self._on_folder_moved(folder_id, into, index, body))
        mods_section.body.modIntoFolder.connect(
            lambda mod_id, folder_id, body=mods_section.body:
            self._on_mod_dropped_into_folder(mod_id, folder_id, body))
        self.list_widget.add_item(mods_section)
        self.mod_section = mods_section

        labels = getattr(analyzer, "mod_labels", {})
        for mod_name in romfs_mods:
            marks = labels.get(mod_name) or {}
            chips = []
            if marks.get("romfs"):
                chips.append(("romFS", "romfs", False))
            if marks.get("exefs"):
                chips.append(("exefs", "exefs", False))
            if marks.get("forge"):
                chips.append(("forge", "forge", False))
            if marks.get("arc"):
                chips.append(("arc", "arc", True))
            row = ModRow(mod_name, analyzer.strip_prefix(mod_name),
                         checkbox=True, draggable=True, chips=chips)
            row.set_mod_enabled(mod_is_on(mod_name))
            row.toggled.connect(self._on_row_toggled)
            row.activated.connect(self._on_row_activated)
            row.ctrlClicked.connect(self._on_row_ctrl_clicked)
            row.contextRequested.connect(self._on_row_context_menu)
            mods_section.body.add_row(row)
            self._register_row(row)
            self.mod_enabled[mod_name] = mod_is_on(mod_name)
        if not romfs_mods:
            mods_section.body.add_item(
                self._empty_label(i18n.t("shell.empty.mods_installed")))
        else:
            self._render_folder_tree(mods_section.body)

        if special:
            # the header and the folder it points at are one row
            title = ("Ryujinx Enabled Cheats" if self.mode == "ryujinx"
                     else "Enabled Cheats")
            row = ModRow(special, title, checkbox=False,
                         chips=[(analyzer.strip_prefix(special), "muted",
                                 False)],
                         variant="section", bold=True, draggable=False)
            row.activated.connect(self._on_row_activated)
            row.contextRequested.connect(self._on_row_context_menu)
            self.list_widget.add_row(row)
            self._register_row(row)

        # cheats: the recomp's plugin row look, one indent per cheat
        cheat_mods = [m for m in all_mods if m in analyzer.cheat_only_mods]
        if cheat_mods or self.mode == "ryujinx":
            cheats_title = i18n.t("shell.section.cheats", count=len(cheat_mods))
            cheats_section = CollapsibleSection(
                cheats_title, collapsed=section_states.get(cheats_title, False),
                body=ModListWidget())
            cheats_section.body.dropPaths.connect(self._on_paths_dropped)
            for mod_name in cheat_mods:
                row = ChildRow(mod_name, analyzer.strip_prefix(mod_name))
                row.activated.connect(self._on_row_activated)
                row.contextRequested.connect(self._on_row_context_menu)
                cheats_section.body.add_row(row)
                self._register_row(row)
            if not cheat_mods:
                cheats_section.body.add_item(
                    self._empty_label(i18n.t("shell.empty.cheats")))
            self.list_widget.add_item(cheats_section)

        if self.mode == "eden":
            self._populate_eden_cheats(analyzer, section_states)

        self._renumber_mod_rows()
        self._restore_list_view_state(view_state)

    def _populate_eden_cheats(self, analyzer, section_states=None):
        # one folder per cheat
        self.eden_cheat_rows = {}
        states = analyzer.cheat_states()
        self.eden_cheat_states = dict(states)
        title = i18n.t("shell.section.cheats", count=len(states))
        section = CollapsibleSection(
            title, collapsed=(section_states or {}).get(title, False),
            body=ModListWidget())
        section.body.dropPaths.connect(self._on_paths_dropped)
        for name, enabled in states.items():
            row = FileRow(name, "  \u2514 " + name, checked=enabled)
            if not enabled:
                row.set_note("(in disabled_cheats)")
            row.toggled.connect(
                lambda key, checked: self._on_eden_cheat_toggled(key, checked))
            row.activated.connect(
                lambda key: self._show_eden_cheat_details(key))
            section.body.add_item(row)
            self.eden_cheat_rows[name] = row
        if not states:
            section.body.add_item(
                self._empty_label(i18n.t("shell.empty.cheats_installed")))
        self.list_widget.add_item(section)

    def _on_eden_cheat_toggled(self, name, checked):
        self.eden_cheat_states[name] = bool(checked)
        self._status("Cheat '%s' %s. Click 'Apply Changes' to save."
                     % (name, "enabled" if checked else "disabled"))

    def _show_eden_cheat_details(self, name):
        self.list_scroll.setFocus(Qt.MouseFocusReason)
        self._drop_mod_selection()
        self._clear_file_selection()
        self.selected_files.add(name)
        row = self.eden_cheat_rows.get(name)
        if row is not None:
            row.set_selected(True)
        self.current_details_mod = None
        self.details.clear()
        enabled = self.eden_cheat_states.get(name, True)
        self.details.heading("Cheat: %s" % name)
        folder = self.emulator.cheat_folder_path(name)
        code_path = self.emulator.cheat_code_path(name)
        rows = [
            ("State", "Enabled" if enabled else "Disabled (in disabled_cheats)"),
            ("Folder", redact_path(folder)),
            ("Cheat file", redact_path(code_path) if code_path else "(none)"),
        ]
        self.details.card(rows, open_path=folder)

        # one row per block
        files = self.emulator.cheat_code_files(name)
        entries = []
        raw_text = None
        for path in files:
            try:
                with open(path, "r", encoding="utf-8",
                          errors="replace") as handle:
                    text = handle.read()
            except Exception as exc:
                self.details.hint("Could not read %s: %s"
                                  % (os.path.basename(path),
                                     redact_path(str(exc))))
                continue
            if raw_text is None:
                raw_text = text
            for index, (title, block) in enumerate(
                    self.emulator.cheat_blocks(text)):
                entries.append((path, index, title, block))

        if not entries:
            if files:
                self.details.hint("No [Title] header in this cheat's .txt, so "
                                  "there is no entry to list or edit.")
            else:
                self.details.hint("No .txt inside this cheat's cheats/ folder.")
            return

        self.details.label("Cheat entries (%d)" % len(entries), bold=True)
        if len(files) > 1:
            self.details.hint("This folder holds %d .txt files; the code box "
                              "below shows %s." % (len(files),
                                                   os.path.basename(files[0])))
        for path, index, title, block in entries:
            holder, box = self.details.row()
            label = QLabel(title, holder)
            label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            box.addWidget(label, 1)
            view_btn = QPushButton("View Code", holder)
            ui_scale.set_fixed(view_btn, w=100)
            view_btn.clicked.connect(
                lambda _checked=False, t=title, b=block:
                dialogs.CheatCodeDialog.view(self, t, b))
            box.addWidget(view_btn, 0)
            edit_btn = QPushButton("Edit", holder)
            ui_scale.set_fixed(edit_btn, w=70)
            edit_btn.clicked.connect(
                lambda _checked=False, n=name, p=path, i=index, t=title:
                self._edit_eden_cheat_block(n, p, i, t))
            box.addWidget(edit_btn, 0)
        self.details.hint("Eden has no per-entry switch: a cheat is enabled or "
                          "disabled as a folder (tick it in the list, then "
                          "Apply). Split a multi-block file to get separate "
                          "ticks.")

        if raw_text is not None:
            self.details.label("Cheat code", bold=True)
            self.details.code_area(raw_text, height=220)
            blocks = self.emulator.cheat_blocks(raw_text)
            if len(blocks) > 1:
                self.details.hint("This one file holds %d cheat blocks; Eden "
                                  "lists them as a single cheat entry."
                                  % len(blocks))
                holder, box = self.details.row()
                box.addStretch(1)
                split_btn = QPushButton(
                    "Split into %d separate cheats" % len(blocks), holder)
                split_btn.setToolTip(
                    "Create one cheat folder per [Title] block, then park the "
                    "original in disabled_cheats/ so the codes are not loaded "
                    "twice.")
                split_btn.clicked.connect(
                    lambda _checked=False, n=name, c=len(blocks):
                    self._split_eden_cheat(n, c))
                box.addWidget(split_btn, 0)

    def _edit_eden_cheat_block(self, cheat_name, path, index, title):
        try:
            with open(path, "r", encoding="utf-8",
                      errors="replace") as handle:
                text = handle.read()
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.read_failed"), str(exc))
            return
        blocks = self.emulator.cheat_blocks(text)
        if not 0 <= index < len(blocks):
            dialogs.warn(self, i18n.t("error.title.not_found"),
                         i18n.t("error.msg.cheat_entry_gone"))
            return
        current = blocks[index][1]
        edited = dialogs.CheatCodeDialog.edit(self, title, current)
        if edited is None or edited == current:
            return
        try:
            self.emulator.update_cheat_block(path, index, edited)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.write_failed"), str(exc))
            return
        self._status("Saved cheat entry '%s'." % title)
        self._show_eden_cheat_details(cheat_name)

    def _split_eden_cheat(self, name, count):
        enabled = self.eden_cheat_states.get(name, True)
        extra = ("" if enabled else
                 "\nThe original is disabled, so the new folders go into "
                 "disabled_cheats/ too; tick them and Apply to turn them on.")
        if not dialogs.confirm(
                self, "Split Cheat",
                "'%s' holds %d cheat blocks in one file.\n\n"
                "Split it into %d separate cheat folders, one per block, so "
                "each can be ticked on its own?\n\n"
                "The new folders are created next to the original, and the "
                "original is moved to disabled_cheats/ (still on disk, just "
                "not loaded) so the same codes are not applied twice.%s"
                % (name, count, count, extra)):
            return
        try:
            created = self.emulator.split_cheat_entry(name)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.split_failed"), str(exc))
            return
        self._status("Split '%s' into %d cheats: %s"
                     % (name, len(created), ", ".join(created)))
        self._pending_details_cheat = created[0] if created else None
        self.run_scan()

    def _register_row(self, row, primary=True):
        self._rows_by_id.setdefault(row.mod_id, []).append(row)
        if primary:
            self.mod_rows[row.mod_id] = row

    def _rows_for(self, mod_id):
        return list(self._rows_by_id.get(mod_id, []))

    def _list_rows(self, container=None):
        # rows in a stack, sections walked in place
        rows = []
        for widget in (container or self.list_widget).items():
            if isinstance(widget, ModRow):
                rows.append(widget)
                continue
            body = getattr(widget, "body", None)
            if isinstance(body, ModListWidget):
                rows.extend(self._list_rows(body))
        return rows

    def _row_stack(self, mod_id):
        # stack that owns a row, nested folder bodies included
        row = self.mod_rows.get(mod_id)
        container = row.parentWidget() if row is not None else None
        while container is not None:
            if isinstance(container, ModListWidget):
                return container
            container = container.parentWidget()
        for widget in self.list_widget.items():
            body = getattr(widget, "body", None)
            if isinstance(body, ModListWidget):
                found = body.find_row(mod_id)
                if found is not None:
                    return found.parentWidget()
        return None

    def _order_ids(self):
        return [row.mod_id for row in self._list_rows()]

    def _orderable_ids(self):
        return [row.mod_id for row in self._list_rows()
                if row.checkbox is not None]

    def _manifest_sorted_ids(self, ids, rules, aliases):
        canon = [aliases.get(mod_id, mod_id) for mod_id in ids]
        enabled = {canon[index] for index, mod_id in enumerate(ids)
                   if self._is_mod_enabled(mod_id)}
        ordered = rules_resolver.order_with_load_rules(
            canon, enabled, rules, aliases)
        by_id = {}
        for mod_id, key in zip(ids, canon):
            by_id.setdefault(key, []).append(mod_id)
        return [by_id[key].pop(0) for key in ordered if by_id.get(key)]

    def _merged_load_order(self, content_ids, plugin_ids, rules, aliases):
        # keep both section orders; pull plugin deps ahead of dependents
        if not content_ids or not plugin_ids:
            return list(content_ids) + list(plugin_ids)

        def canon(mod_id):
            return aliases.get(mod_id, mod_id)

        plugin_canon = [canon(mod_id) for mod_id in plugin_ids]
        plugin_enabled = {
            key for mod_id, key in zip(plugin_ids, plugin_canon)
            if self._is_mod_enabled(mod_id)}

        content_canon = {}
        content_enabled = set()
        for mod_id in content_ids:
            key = canon(mod_id)
            content_canon[mod_id] = key
            if self._is_mod_enabled(mod_id):
                content_enabled.add(key)
        required = {}
        for mod_id in content_ids:
            key = content_canon[mod_id]
            rule = rules.get(key) if key in content_enabled else None
            if not rule:
                continue
            for ref in rule.load_after:
                target = aliases.get(ref, ref)
                if target in plugin_enabled:
                    required.setdefault(key, set()).add(target)
        for mod_id, key in zip(plugin_ids, plugin_canon):
            rule = rules.get(key) if key in plugin_enabled else None
            if not rule:
                continue
            for ref in rule.load_before:
                target = aliases.get(ref, ref)
                if target in content_enabled:
                    required.setdefault(target, set()).add(key)
        if not required:
            return list(content_ids) + list(plugin_ids)

        remaining = list(plugin_ids)
        out = []
        for mod_id in content_ids:
            key = content_canon[mod_id]
            need = required.get(key) if key in content_enabled else None
            if need:
                last = -1
                for index, pid in enumerate(remaining):
                    if canon(pid) in need:
                        last = index
                if last >= 0:
                    out.extend(remaining[:last + 1])
                    remaining = remaining[last + 1:]
            out.append(mod_id)
        out.extend(remaining)
        return out

    def _apply_manifest_load_order(self):
        # load_after/load_before reorder enabled rows only, other rows stay put
        container = self._reorder_container()
        if container is None or self.current_state == "working":
            return False
        ids = container.order_ids()
        plugin_section = (getattr(self, "recomp_plugin_mods_section", None)
                          if self.mode == "recomp" else None)
        plugin_ids = (plugin_section.body.order_ids()
                      if plugin_section is not None else [])
        if len(ids) < 2 and len(plugin_ids) < 2:
            return False
        _installed, _enabled, rules, aliases, _folders = self._rules_snapshot()
        changed = False
        if len(ids) >= 2:
            new_ids = self._manifest_sorted_ids(ids, rules, aliases)
            if new_ids != ids:
                state = self._folder_state()
                if state["folders"]:
                    projected = mod_folders.project_flat_order(state, new_ids)
                    if projected is None:
                        self._status("Load order rules cross the current "
                                     "folders; move the affected mods into "
                                     "one folder.")
                        return False
                    changed = self._apply_flat_order(container, projected)
                else:
                    changed = container.reorder_to(new_ids)
        if len(plugin_ids) >= 2:
            new_plugin_ids = self._manifest_sorted_ids(
                plugin_ids, rules, aliases)
            if new_plugin_ids != plugin_ids:
                plugin_section.body.reorder_to(new_plugin_ids)
                changed = True
        return changed

    def _load_numbers(self):
        # numbers only for loadable mods
        ids = self._recomp_order_ids() if self.mode == "recomp" else self._order_ids()
        numbers = {}
        for mod_id in ids:
            row = self.mod_rows.get(mod_id)
            if row is None or row.checkbox is None:
                continue
            if getattr(row, "variant", "") != "romfs":
                continue
            if not self.mod_enabled.get(mod_id, row.checkbox.isChecked()):
                continue
            numbers[mod_id] = len(numbers) + 1
        return numbers

    def _renumber_mod_rows(self):
        numbers = self._load_numbers()
        for mod_id, rows in list(self._rows_by_id.items()):
            value = numbers.get(mod_id)
            for row in rows:
                if not hasattr(row, "set_index"):
                    continue
                # gutter stays hidden
                mod_row = getattr(row, "variant", "") == "romfs"
                row.set_index(value, reserve=mod_row and row.checkbox is not None)
        self.refresh_update_badges()

    # folders: view-only grouping over the same flat load order

    def _folder_key(self):
        if self.mode == "recomp":
            base = getattr(self.recomp, "mods_path", "") or self.recomp.root_path
        else:
            base = getattr(self.emulator, "mods_path", "")
        if not base:
            return None
        norm = os.path.normcase(os.path.abspath(base)).replace("\\", "/")
        return "%s|%s" % (self.mode, norm)

    def _folder_state(self):
        key = self._folder_key()
        if not key:
            return mod_folders.new_state()
        raw = self.mod_folders.get(key)
        if raw is None:
            return mod_folders.new_state()
        state = mod_folders.clean_state(raw)
        if self.mode == "recomp":
            mods = getattr(getattr(self, "recomp", None), "mods", {}) or {}
            for mod_id, data in mods.items():
                if not data.get("orderable", True):
                    state["assign"].pop(mod_id, None)
        self.mod_folders[key] = state
        return state

    def _save_folder_state(self, state):
        key = self._folder_key()
        if key:
            self.mod_folders[key] = state
        self.save_config()

    def _detach_folder_rows(self, container):
        # empty a stack tree, keeping the ModRow objects and dropping shells
        rows = []
        for widget in list(container._items):
            container._layout.removeWidget(widget)
            if isinstance(widget, ModRow):
                widget.hide()
                widget.setParent(None)
                rows.append(widget)
                continue
            body = getattr(widget, "body", None)
            if isinstance(body, ModListWidget):
                rows.extend(self._detach_folder_rows(body))
            widget.hide()
            widget.deleteLater()
        container._items = []
        container.rows = {}
        return rows

    def _render_folder_tree(self, container, flat_ids=None):
        # rebuild folder widgets around the existing ModRow objects
        if container is None:
            return
        rows = self._detach_folder_rows(container)
        by_id = {}
        for row in rows:
            by_id.setdefault(row.mod_id, row)
        if flat_ids is None:
            flat_ids = [row.mod_id for row in rows]
        keep = set(by_id)
        flat_ids = [mod_id for mod_id in flat_ids if mod_id in keep]
        state = self._folder_state()
        # collapsed folders keep their rows in the body, just hidden
        plan = mod_folders.flatten(state, flat_ids, visible=False)
        stack = [container]
        for entry in plan:
            depth = entry["depth"]
            stack = stack[:depth + 1]
            if not stack:
                stack = [container]
            target = stack[-1]
            if entry["kind"] == "folder":
                item = ModFolderItem(entry["folder"], depth, entry["count"])
                item.header.clicked.connect(self._on_folder_clicked)
                item.header.renameRequested.connect(self._begin_folder_rename)
                item.header.renameCommitted.connect(self._commit_folder_rename)
                item.header.contextRequested.connect(self._on_folder_context_menu)
                item.body.dropPaths.connect(self._on_paths_dropped)
                item.body.reorderRequested.connect(
                    lambda mod_id, index, body=item.body:
                    self._on_reorder_requested(mod_id, index, body))
                item.body.folderMoved.connect(
                    lambda folder_id, into, index, body=item.body:
                    self._on_folder_moved(folder_id, into, index, body))
                item.body.modIntoFolder.connect(
                    lambda mod_id, folder_id, body=item.body:
                    self._on_mod_dropped_into_folder(mod_id, folder_id, body))
                target.add_item(item)
                stack.append(item.body)
            else:
                row = by_id.get(entry["mod_id"])
                if row is not None:
                    target.add_row(row)
                    row.show()

    def _folder_item(self, folder_id):
        container = self._reorder_container()
        if container is None:
            return None
        for item in container.findChildren(ModFolderItem):
            if item.folder_id == folder_id:
                return item
        return None

    def _on_folder_clicked(self, folder_id):
        state = self._folder_state()
        folder = mod_folders.find_folder(state, folder_id)
        if folder is None:
            return
        mod_folders.set_collapsed(state, folder_id, not folder["collapsed"])
        self._save_folder_state(state)
        self._render_folder_tree(self._reorder_container())

    def _begin_folder_rename(self, folder_id):
        item = self._folder_item(folder_id)
        if item is not None:
            item.begin_rename()

    def _commit_folder_rename(self, folder_id, name):
        state = self._folder_state()
        folder = mod_folders.find_folder(state, folder_id)
        container = self._reorder_container()
        if folder is None or container is None:
            return
        name = str(name or "").strip()
        if not name or mod_folders.sibling_name_taken(
                state, name, folder["parent"], exclude_id=folder_id):
            self._status("A folder named '%s' already exists here." % name)
            self._render_folder_tree(container)
            return
        mod_folders.rename_folder(state, folder_id, name)
        self._save_folder_state(state)
        self._render_folder_tree(container)
        self._status("Folder renamed to '%s'." % name)

    def _new_folder(self, parent_id=None, mod_ids=()):
        container = self._reorder_container()
        if container is None:
            return
        state = self._folder_state()
        parent = mod_folders.find_folder(state, parent_id)
        if parent is not None and (mod_folders.folder_depth(state, parent_id)
                                   >= mod_folders.MAX_DEPTH):
            self._status("Folders can only be nested %d levels deep." % mod_folders.MAX_DEPTH)
            return
        prompt = ("Subfolder name:" if parent is not None else "Folder name:")
        name = dialogs.ask_text(self, "New Folder", prompt, "")
        name = str(name or "").strip()
        if not name:
            return
        parent_key = parent["id"] if parent is not None else None
        if mod_folders.sibling_name_taken(state, name, parent_key):
            self._status("A folder named '%s' already exists here." % name)
            return
        flat_ids = container.order_ids()
        move_ids = [mod_id for mod_id in (mod_ids or ()) if mod_id in flat_ids]
        mod_folders.create_folder(state, name, parent_key, move_ids)
        new_ids = mod_folders.order_ids(state, flat_ids)
        self._save_folder_state(state)
        self._render_folder_tree(container, new_ids)
        if move_ids:
            self._after_order_change(
                "Folder '%s' created. Click 'Apply Changes' to save." % name)
        else:
            self._status("Folder '%s' created." % name)

    def _delete_folder(self, folder_id):
        container = self._reorder_container()
        if container is None:
            return
        state = self._folder_state()
        folder = mod_folders.find_folder(state, folder_id)
        if folder is None:
            return
        members = mod_folders.subtree_mod_ids(state, container.order_ids(),
                                              folder_id)
        if members and not dialogs.confirm(
                self, "Delete Folder",
                "Delete folder '%s'?\n\nIts %d mod%s stay installed and keep "
                "their load order." % (folder["name"], len(members),
                                       "" if len(members) == 1 else "s")):
            return
        mod_folders.delete_folder(state, folder_id)
        self._save_folder_state(state)
        self._render_folder_tree(container)
        self._status("Folder '%s' deleted; its mods stay in place."
                     % folder["name"])

    def _move_folder_to_top(self, folder_id):
        container = self._reorder_container()
        if container is None:
            return
        state = self._folder_state()
        flat_ids = container.order_ids()
        new_ids = mod_folders.move_folder(state, flat_ids, folder_id, None)
        if new_ids is None:
            self._status("That folder cannot be moved there.")
            return
        after = mod_folders.order_ids(state, new_ids)
        changed = after != flat_ids
        self._save_folder_state(state)
        self._render_folder_tree(container, after)
        message = "Folder moved to top level."
        if changed:
            self._after_order_change(
                message + " Click 'Apply Changes' to save.")
        else:
            self._status(message)

    def _folder_choices(self, state, parent=None, prefix=""):
        choices = []
        for folder in state["folders"]:
            if folder["parent"] != parent:
                continue
            label = ("%s / %s" % (prefix, folder["name"])
                     if prefix else folder["name"])
            choices.append((folder["id"], label))
            choices.extend(self._folder_choices(
                state, folder["id"], label))
        return choices

    def _move_mods_to_folder(self, mod_ids, folder_id):
        container = self._reorder_container()
        if container is None:
            return
        state = self._folder_state()
        flat_ids = container.order_ids()
        targets = [mod_id for mod_id in mod_ids if mod_id in flat_ids]
        if self.mode == "recomp":
            targets = [mod_id for mod_id in targets
                       if self._is_recomp_orderable(mod_id)]
        if not targets:
            return
        before_assign = {mod_id: state["assign"].get(mod_id) for mod_id in targets}
        mod_folders.assign_mods(state, targets, folder_id)
        new_ids = mod_folders.order_ids(state, flat_ids)
        changed = new_ids != flat_ids or any(
            before_assign[mod_id] != state["assign"].get(mod_id)
            for mod_id in targets)
        self._save_folder_state(state)
        self._render_folder_tree(container, new_ids)
        folder = mod_folders.find_folder(state, folder_id)
        where = folder["name"] if folder is not None else "top level"
        message = ("Moved %d mod%s to '%s'." % (
            len(targets), "" if len(targets) == 1 else "s", where))
        if changed:
            self._after_order_change(
                message + " Click 'Apply Changes' to save.")
        else:
            self._status(message)

    def _on_folder_context_menu(self, folder_id, global_pos):
        state = self._folder_state()
        folder = mod_folders.find_folder(state, folder_id)
        if folder is None:
            return
        menu = QMenu(self)
        depth = mod_folders.folder_depth(state, folder_id)
        if depth < mod_folders.MAX_DEPTH:
            menu.addAction(i18n.t("menu.new_subfolder"),
                           lambda: self._new_folder(folder_id))
        menu.addAction(i18n.t("menu.rename"),
                       lambda: self._begin_folder_rename(folder_id))
        if folder.get("parent"):
            menu.addAction(i18n.t("menu.move_to_top_level"),
                           lambda: self._move_folder_to_top(folder_id))
        menu.addSeparator()
        menu.addAction(i18n.t("menu.delete_folder"),
                       lambda: self._delete_folder(folder_id))
        menu.exec(global_pos)

    def _on_folder_moved(self, folder_id, into_folder_id, index, container):
        root = self._reorder_container()
        if root is None:
            return
        state = self._folder_state()
        flat_ids = root.order_ids()
        if into_folder_id:
            new_ids = mod_folders.move_folder(state, flat_ids, folder_id,
                                              into_folder_id)
        else:
            target_parent = getattr(container, "folder_id", None)
            block = set(mod_folders.subtree_mod_ids(state, flat_ids, folder_id))
            cid = [mod_id for mod_id in container.order_ids()
                   if mod_id not in block]
            index = max(0, min(int(index or 0), len(cid)))
            anchor_id = anchor_after = prev_id = None
            if index < len(cid):
                anchor_id = cid[index]
            elif cid:
                anchor_id, anchor_after = cid[-1], True
            else:
                subs = (mod_folders.subtree_folder_ids(state, target_parent)
                        if target_parent else None)
                siblings = [mod_id for mod_id in flat_ids
                            if mod_id not in block
                            and (subs is None
                                 or state["assign"].get(mod_id) in subs)]
                prev_id = siblings[-1] if siblings else None
            new_ids = mod_folders.move_folder(
                state, flat_ids, folder_id, target_parent,
                anchor_id=anchor_id, anchor_after=anchor_after,
                prev_id=prev_id)
        if new_ids is None:
            self._status("That folder cannot be moved there.")
            return
        after = mod_folders.order_ids(state, new_ids)
        changed = after != flat_ids
        self._save_folder_state(state)
        self._render_folder_tree(root, after)
        message = "Folder moved."
        if changed:
            self._after_order_change(
                message + " Click 'Apply Changes' to save.")
        else:
            self._status(message)

    def _on_mod_dropped_into_folder(self, mod_id, folder_id, container):
        root = self._reorder_container()
        if root is None:
            return
        state = self._folder_state()
        folder = mod_folders.find_folder(state, folder_id)
        flat_ids = root.order_ids()
        if folder is None or mod_id not in flat_ids:
            return
        old = state["assign"].get(mod_id)
        others = [item for item in mod_folders.subtree_mod_ids(
            state, flat_ids, folder_id) if item != mod_id]
        if others:
            moved = mod_folders.move_mod(
                state, flat_ids, mod_id, folder_id,
                anchor_id=others[-1], anchor_after=True)
        else:
            prev = mod_folders.prev_mod_before_folder(state, flat_ids,
                                                      folder_id)
            moved = mod_folders.move_mod(state, flat_ids, mod_id, folder_id,
                                         prev_id=prev)
        new_ids = mod_folders.order_ids(state, moved)
        if new_ids == flat_ids and state["assign"].get(mod_id) == old:
            return
        self._save_folder_state(state)
        self._render_folder_tree(root, new_ids)
        self._after_order_change(
            "Moved '%s' into folder '%s'. Click 'Apply Changes' to save."
            % (mod_id, folder["name"]))

    def _apply_flat_order(self, container, new_ids):
        # flat order from rules/profiles projected onto the folder tree
        state = self._folder_state()
        current = container.order_ids()
        if not state["folders"]:
            return container.reorder_to(new_ids)
        known = set(current)
        wanted = ([mod_id for mod_id in new_ids if mod_id in known]
                  + [mod_id for mod_id in current if mod_id not in set(new_ids)])
        projected = mod_folders.project_flat_order(state, wanted)
        if projected is None:
            return False
        self._render_folder_tree(container, projected)
        return True

    # populate (recomp)
    def populate_recomp_list(self, keep_state=None):
        view_state = (self._capture_list_view_state()
                      if keep_state is None else keep_state)
        section_states = view_state.get("sections", {})
        self.list_widget.clear_items()
        self.recomp_mods_section = None
        self.recomp_romfs_section = None
        self.recomp_plugin_mods_section = None
        self.mod_rows = {}
        self._rows_by_id = {}
        self.mod_enabled = {}
        self.cheat_rows = {}
        self.patch_rows = {}
        self.plugin_rows = {}
        self.module_rows = {}
        self.module_enabled = {}
        self.file_rows = {}
        self.selected_files.clear()
        self.selected_mods.clear()
        self._update_selection_bar()

        analyzer = self.recomp
        all_mods = analyzer.get_ordered_mods()
        ordered = [(n, d) for n, d in all_mods if d.get("orderable", True)]
        plugin_mods = [(n, d) for n, d in all_mods
                       if not d.get("orderable", True)]

        # orderable content mods carry the load order; bundled plugins ride along
        order_title = i18n.t("shell.section.mods", count=len(ordered))
        order_section = CollapsibleSection(
            order_title, collapsed=section_states.get(order_title, False),
            body=ModListWidget())
        order_section.body.dropPaths.connect(self._on_paths_dropped)
        order_section.body.reorderRequested.connect(
            lambda mod_id, index: self._on_reorder_requested(
                mod_id, index, order_section.body))
        order_section.body.folderMoved.connect(
            lambda folder_id, into, index, body=order_section.body:
            self._on_folder_moved(folder_id, into, index, body))
        order_section.body.modIntoFolder.connect(
            lambda mod_id, folder_id, body=order_section.body:
            self._on_mod_dropped_into_folder(mod_id, folder_id, body))
        self._build_recomp_mod_rows(order_section.body, ordered, analyzer,
                                    draggable=True, primary=True)
        if not ordered:
            order_section.body.add_item(
                self._empty_label(i18n.t("shell.empty.mods")))
        else:
            self._render_folder_tree(order_section.body)
        self.list_widget.add_item(order_section)
        self.recomp_mods_section = order_section

        # romfs mods, a read-only view of the list above
        romfs_mods = [(n, d) for n, d in ordered if d.get("has_romfs")]
        romfs_title = i18n.t("shell.section.romfs_mods", count=len(romfs_mods))
        romfs_section = CollapsibleSection(
            romfs_title, collapsed=section_states.get(romfs_title, True),
            body=ModListWidget())
        romfs_section.body.dropPaths.connect(self._on_paths_dropped)
        romfs_section.body.reorderRequested.connect(
            lambda mod_id, index, body=romfs_section.body:
            self._apply_recomp_visible_move(mod_id, index, body))
        self._build_recomp_mod_rows(romfs_section.body, romfs_mods, analyzer,
                                    draggable=True, primary=False)
        if not romfs_mods:
            romfs_section.body.add_item(
                self._empty_label(i18n.t("shell.empty.romfs_mods")))
        self.list_widget.add_item(romfs_section)
        self.recomp_romfs_section = romfs_section

        # plugin-only mods: toggleable and drag-reorderable, manifest rules still win
        plugin_title = i18n.t("shell.section.plugin_mods",
                              count=len(plugin_mods))
        plugin_section = CollapsibleSection(
            plugin_title, collapsed=section_states.get(plugin_title, False),
            body=ModListWidget())
        plugin_section.body.dropPaths.connect(self._on_paths_dropped)
        plugin_section.body.reorderRequested.connect(
            lambda mod_id, index, body=plugin_section.body:
            self._on_reorder_requested(mod_id, index, body))
        self._build_recomp_mod_rows(
            plugin_section.body, plugin_mods, analyzer,
            draggable=True, primary=True, variant="plugin")
        if not plugin_mods:
            plugin_section.body.add_item(self._empty_label(
                i18n.t("shell.empty.plugin_mods")))
        self.list_widget.add_item(plugin_section)
        self.recomp_plugin_mods_section = plugin_section

        # forge plugins
        plugins_title = i18n.t("shell.section.forge_plugins",
                               count=len(analyzer.plugins))
        plugins_section = CollapsibleSection(
            plugins_title, collapsed=section_states.get(plugins_title, False),
            body=ModListWidget())
        plugins_section.body.dropPaths.connect(self._on_paths_dropped)
        for entry in analyzer.plugins:
            key = (entry["mod"], entry["rel_path"])
            row = FileRow(key, "  \u2514 " + entry["filename"],
                          checked=entry["enabled"],
                          muted=entry.get("ignored_by_recomp"))
            row.setToolTip("Click the tick to enable or disable this file "
                           "(Apply moves it in or out of disabled/); click "
                           "the row for its details.")
            row.set_note(self._plugin_note(entry))
            row.toggled.connect(self._file_toggled)
            row.activated.connect(
                lambda _k, own=key: self._on_file_activated(own))
            plugins_section.body.add_item(row)
            self.plugin_rows[key] = row
            self.file_rows[key] = row
        if not analyzer.plugins:
            plugins_section.body.add_item(
                self._empty_label(i18n.t("shell.empty.forge_plugins")))
        self.list_widget.add_item(plugins_section)

        # exefs patches
        patches_title = i18n.t("shell.section.exefs_patches",
                               count=len(analyzer.patches))
        patches_section = CollapsibleSection(
            patches_title, collapsed=section_states.get(patches_title, False),
            body=ModListWidget())
        patches_section.body.dropPaths.connect(self._on_paths_dropped)
        for entry in analyzer.patches:
            key = (entry["mod"], entry["rel_path"])
            row = FileRow(key, "  \u2514 " + entry["filename"],
                          checked=entry["enabled"],
                          muted=entry.get("ignored_by_recomp"))
            row.setToolTip("Click the tick to enable or disable this file "
                           "(Apply moves it in or out of disabled/); click "
                           "the row for its details.")
            if entry.get("ignored_by_recomp"):
                row.set_note("(not loaded by the recomp)")
            row.toggled.connect(self._file_toggled)
            row.activated.connect(
                lambda _k, own=key: self._on_file_activated(own))
            patches_section.body.add_item(row)
            self.patch_rows[key] = row
            self.file_rows[key] = row
        if not analyzer.patches:
            patches_section.body.add_item(
                self._empty_label(i18n.t("shell.empty.exefs_patches")))
        self.list_widget.add_item(patches_section)

        # cheats
        cheats_title = i18n.t("shell.section.cheats", count=len(analyzer.cheats))
        cheats_section = CollapsibleSection(
            cheats_title, collapsed=section_states.get(cheats_title, False),
            body=ModListWidget())
        cheats_section.body.dropPaths.connect(self._on_paths_dropped)
        for clean_name in sorted(analyzer.cheats, key=lambda n: n.lower()):
            data = analyzer.cheats[clean_name]
            row = FileRow(clean_name, "  \u2514 " + clean_name,
                          checked=data.get("enabled", True))
            row.activated.connect(
                lambda _k, own=clean_name: self._on_file_activated(own))
            cheats_section.body.add_item(row)
            self.cheat_rows[clean_name] = row
            self.file_rows[clean_name] = row
        if not analyzer.cheats:
            cheats_section.body.add_item(
                self._empty_label(i18n.t("shell.empty.cheat_files")))
        self.list_widget.add_item(cheats_section)

        # engine modules: native code for the port, never a Forge plugin
        modules_title = i18n.t("shell.section.engine_modules",
                               count=len(analyzer.modules))
        modules_section = CollapsibleSection(
            modules_title, collapsed=section_states.get(modules_title, False),
            body=ModListWidget())
        modules_section.body.dropPaths.connect(self._module_drop_hint)
        for name in sorted(analyzer.modules, key=str.lower):
            data = analyzer.modules[name]
            chips = [("module", "module", True)]
            if not data.get("binary"):
                chips.append(("no binary", "muted", False))
            row = ModRow(name, name, checkbox=True, chips=chips,
                         variant="module", draggable=False)
            row.set_mod_enabled(bool(data.get("enabled")))
            row.toggled.connect(self._module_toggled)
            row.activated.connect(self._on_row_activated)
            row.setToolTip("Native code the recomp loads into its own process. "
                           "Not a Forge plugin; never installed on Eden or "
                           "Ryujinx. Apply writes engine_modules/enabled.txt.")
            modules_section.body.add_row(row)
            self._register_row(row, primary=False)
            self.module_rows[name] = row
            self.module_enabled[name] = bool(data.get("enabled"))
        if not analyzer.modules:
            modules_section.body.add_item(self._empty_label(
                i18n.t("shell.empty.engine_modules")
                if os.path.isdir(analyzer.engine_modules_path)
                else i18n.t("shell.empty.engine_modules_folder")))
        self.list_widget.add_item(modules_section)

        self._recomp_recolor_all()
        self._renumber_mod_rows()
        self._restore_list_view_state(view_state)

    def _empty_label(self, text):
        label = QLabel(text, self.list_widget)
        ui_scale.track_style(
            label, "color: %s; background: transparent; padding: 2px 6px;"
            % Colors.DISABLED)
        return label

    def _build_recomp_mod_rows(self, container, entries, analyzer, *,
                               draggable, primary, variant="romfs"):
        for clean_name, data in entries:
            chips = []
            if data.get("has_romfs"):
                chips.append(("romFS", "romfs", False))
            if data.get("has_exefs"):
                chips.append(("exefs", "exefs", False))
            if data.get("has_plugins"):
                chips.append(("forge", "forge", False))
            if data.get("has_arc"):
                chips.append(("arc", "arc", True))
            row = ModRow(clean_name, clean_name, checkbox=True, chips=chips,
                         variant=variant, draggable=draggable)
            if variant == "plugin":
                row.setToolTip(
                    "Plugin-only mod. Drag to reorder it; manifest load rules "
                    "still move dependencies ahead of what needs them. Its "
                    ".nro files stay listed under Forge Plugins and can be "
                    "toggled there.")
            row.set_mod_enabled(bool(data.get("enabled", True)))
            if primary:
                row.toggled.connect(self._recomp_mod_toggled)
                row.activated.connect(self._on_row_activated)
                row.ctrlClicked.connect(self._on_row_ctrl_clicked)
                row.contextRequested.connect(
                    lambda mid, pos, body=container:
                    self._on_row_context_menu(mid, pos, reorder_body=body))
            else:
                row.toggled.connect(self._recomp_mod_toggled)
                row.activated.connect(self._on_row_activated)
                row.ctrlClicked.connect(self._on_row_ctrl_clicked)
                row.contextRequested.connect(
                    lambda mid, pos, body=container:
                    self._on_row_context_menu(mid, pos, reorder_body=body))
            container.add_row(row)
            self._register_row(row, primary=primary)
            if primary:
                self.mod_enabled[clean_name] = bool(data.get("enabled", True))

    @staticmethod
    def _version_pill(version):
        # the header pill form of a manifest version
        text = str(version or "").strip()
        if not text:
            return ""
        return text if text.lower().startswith("v") else "v" + text

    @staticmethod
    def _plugin_name(entry):
        # manifest name when the release ships one, else the file stem
        raw = entry.get("manifest") or {}
        return ((raw.get("name") or "").strip()
                or os.path.splitext(str(entry.get("filename") or ""))[0])

    def _plugin_note(self, entry):
        # manifest version and author, shown beside the file name
        raw = entry.get("manifest") or {}
        authors = ", ".join(str(a) for a in (raw.get("authors") or []))
        parts = [self._version_pill(raw.get("version")), authors]
        if entry.get("ignored_by_recomp"):
            parts.append("(not loaded by the recomp)")
        return " \u00b7 ".join(part for part in parts if part)

    def _recomp_mod_toggled(self, mod_id, checked):
        self.mod_enabled[mod_id] = checked
        for row in self._rows_for(mod_id):
            if row.checkbox is not None and row.checkbox.isChecked() != checked:
                row.checkbox.blockSignals(True)
                row.checkbox.setChecked(checked)
                row.checkbox.blockSignals(False)
        order_adjusted = self._apply_manifest_load_order()
        self._recomp_recolor_all()
        self._renumber_mod_rows()
        if self.view_mode == "tree":
            self.populate_recomp_tree()
        message = ("'%s' %s. Click 'Apply Changes' to save."
                   % (mod_id, "enabled" if checked else "disabled"))
        if order_adjusted:
            message += "  Load order adjusted for manifest rules."
        self._mark_unapplied(message)

    def _module_drop_hint(self, _paths):
        # a module is a native library, not something mods/ can hold
        dialogs.info(self, "Engine modules",
                     "A module is not a mod: put its folder in engine_modules/ "
                     "beside mods/, so each <name>/ holds <name>.dll, then Scan "
                     "again.\n\nThe recomp loads it only while "
                     "engine_modules/enabled.txt lists that folder.")

    def _module_toggled(self, name, checked):
        # modules are not load-order items, they only go in or out of enabled.txt
        self.module_enabled[name] = checked
        self._mark_unapplied("Module '%s' %s. Click 'Apply Changes' to save."
                             % (name, "enabled" if checked else "disabled"))
        if self.view_mode == "tree":
            self.populate_recomp_tree()

    def _recomp_recolor_all(self):
        view = self._recomp_conflict_view()
        index_of = self._recomp_order_index()
        for mod_id, rows in list(self._rows_by_id.items()):
            if mod_id in self.module_rows:
                continue  # module rows carry their own accent
            enabled = self.mod_enabled.get(mod_id, True)
            if mod_id in self.selected_mods:
                state = "selected"
            elif not enabled:
                state = "disabled"
            elif mod_id not in view:
                state = "none"
            else:
                state = self._recomp_win_state(mod_id, view, index_of)
            for row in rows:
                row.set_conflict_state(state)

    def _recomp_order_ids(self):
        if self.recomp_mods_section is None:
            return []
        return self.recomp_mods_section.body.order_ids()

    def _is_recomp_orderable(self, mod_id):
        mods = getattr(getattr(self, "recomp", None), "mods", {}) or {}
        data = mods.get(mod_id)
        return True if data is None else bool(data.get("orderable", True))

    def _recomp_plugin_mod_ids(self):
        section = getattr(self, "recomp_plugin_mods_section", None)
        if section is not None:
            return section.body.order_ids()
        mods = getattr(getattr(self, "recomp", None), "mods", {}) or {}
        return sorted(
            (mid for mid, data in mods.items()
             if not data.get("orderable", True)),
            key=lambda name: (name.lower(), name))

    def _recomp_load_order_ids(self):
        content_ids = self._recomp_order_ids()
        plugin_ids = self._recomp_plugin_mod_ids()
        if not content_ids or not plugin_ids:
            return content_ids + plugin_ids
        _installed, _enabled, rules, aliases, _folders = self._rules_snapshot()
        return self._merged_load_order(content_ids, plugin_ids, rules, aliases)

    def _recomp_enabled(self, mod_id):
        return bool(self.mod_enabled.get(mod_id, True))

    def _recomp_conflict_view(self):
        # parked rivals do not count
        return self.recomp.conflict_view(self._recomp_enabled)

    def _recomp_order_index(self):
        return {name: i for i, name in enumerate(self._recomp_order_ids())}

    def _recomp_latest(self, mods, index_of):
        # later mod wins
        return self.recomp.latest_mod(mods, index_of)

    def _recomp_win_state(self, mod_id, view, index_of):
        return self.recomp.win_state(mod_id, view, index_of)

    def _recomp_conflict_warning(self):
        # confirm what gets overridden
        view = self._recomp_conflict_view()
        if not view:
            return ""
        index_of = self._recomp_order_index()
        lines = []
        for mod in sorted(view):
            rel, cell = sorted(view[mod].items())[0]
            winner = self._recomp_latest([mod] + cell["rivals"], index_of)
            lines.append("  \u2022 %s: %s vs %s \u2014 %s"
                         % (mod, rel, ", ".join(cell["rivals"]),
                            "yours" if winner == mod else winner + "'s"))
        text = ("\n\n%d mod(s) share changed content with another enabled "
                "mod; the later one wins:\n%s"
                % (len(view), "\n".join(lines[:8])))
        if len(lines) > 8:
            text += "\n  ... and %d more mod(s)" % (len(lines) - 8)
        return text

    # colours and toggling
    def _conflict_later_wins(self):
        # who wins differs per runtime
        return self.mode != "ryujinx"

    def update_all_border_colors(self):
        order = self._order_ids()
        order_index = {name: i for i, name in enumerate(order)}
        later_wins = self._conflict_later_wins()
        conflicts = getattr(self.emulator, "conflicts", {}) or {}
        for mod_id, row in list(self.mod_rows.items()):
            if mod_id in self.selected_mods:
                row.set_selected(True)
                continue
            if row.checkbox is None:
                row.set_conflict_state("none")
                continue
            if not self.mod_enabled.get(mod_id, True):
                row.set_conflict_state("disabled")
                continue

            # one vote per contested path
            wins = 0
            losses = 0
            for rivals in conflicts.get(mod_id, {}).values():
                contenders = [
                    name for name in [mod_id] + list(rivals)
                    if name == mod_id or self.mod_enabled.get(name, True)
                ]
                contenders = [name for name in contenders
                              if name in order_index]
                if len(contenders) < 2:
                    continue
                pick = max if later_wins else min
                holder = pick(contenders, key=lambda name: order_index[name])
                if holder == mod_id:
                    wins += 1
                else:
                    losses += 1

            if losses and wins <= losses:
                row.set_conflict_state("loser")
            elif wins:
                row.set_conflict_state("winner")
            else:
                row.set_conflict_state("none")

    def _on_row_toggled(self, mod_id, checked):
        self.mod_enabled[mod_id] = checked
        for row in self._rows_for(mod_id):
            if row.checkbox is not None and row.checkbox.isChecked() != checked:
                row.checkbox.blockSignals(True)
                row.checkbox.setChecked(checked)
                row.checkbox.blockSignals(False)
        order_adjusted = self._apply_manifest_load_order()
        message = ("'%s' %s. Click 'Apply Changes' to save."
                   % (mod_id, "enabled" if checked else "disabled"))
        if order_adjusted:
            message += "  Load order adjusted for manifest rules."
        self._after_order_change(message)

    def _set_mod_enabled(self, mod_id, enabled, *, emit=True):
        self.mod_enabled[mod_id] = bool(enabled)
        for row in self._rows_for(mod_id):
            if row.checkbox is None:
                continue
            if row.checkbox.isChecked() == bool(enabled):
                continue
            if emit:
                row.checkbox.setChecked(bool(enabled))
            else:
                row.checkbox.blockSignals(True)
                row.checkbox.setChecked(bool(enabled))
                row.checkbox.blockSignals(False)

    def _is_mod_enabled(self, mod_id):
        if mod_id in self.mod_enabled:
            return bool(self.mod_enabled[mod_id])
        row = self.mod_rows.get(mod_id)
        if row is not None:
            if row.checkbox is None:
                return True
            return row.checkbox.isChecked()
        # a plugin-only mod has no row in the romFS section, only in All Mods
        data = self.recomp.mods.get(mod_id) if self.mode == "recomp" else None
        return bool((data or {}).get("enabled", False))

    def _live_conflicts(self, mod_id):
        # only enabled rivals
        conflicts = getattr(self.emulator, "conflicts", {}) or {}
        live = {}
        for rel_path, rivals in (conflicts.get(mod_id, {}) or {}).items():
            active = [name for name in rivals if self._is_mod_enabled(name)]
            if active:
                live[rel_path] = active
        return live

    def _live_conflict_mod_ids(self):
        return [mod_id for mod_id in self._order_ids()
                if self._is_mod_enabled(mod_id) and self._live_conflicts(mod_id)]

    def _on_reorder_requested(self, mod_id, index, container):
        if container is None:
            return
        if self.mode == "recomp" and not self._is_recomp_orderable(mod_id):
            if self._reorder_plugin_mod(mod_id, index, container):
                self._after_order_change(
                    "Order changed. Click 'Apply Changes' to save.")
            return
        if index is not None and index < 0:
            # dropped beside a stack: end of the row's own stack
            container = self._row_stack(mod_id) or container
            index = len(container.order_ids())
        root = self._reorder_container()
        state = self._folder_state()
        if not state["folders"] or root is None:
            if container.move_row(mod_id, index):
                self._after_order_change(
                    "Order changed. Click 'Apply Changes' to save.")
            return
        flat_ids = root.order_ids()
        if mod_id not in flat_ids:
            return
        cid = [item for item in container.order_ids() if item != mod_id]
        index = max(0, min(int(index or 0), len(cid)))
        target = getattr(container, "folder_id", None)
        anchor_id = anchor_after = prev_id = None
        if index < len(cid):
            anchor_id = cid[index]
        elif cid:
            anchor_id, anchor_after = cid[-1], True
        elif target:
            prev_id = mod_folders.prev_mod_before_folder(state, flat_ids,
                                                          target)
        old_assigned = state["assign"].get(mod_id)
        moved_ids = mod_folders.move_mod(
            state, flat_ids, mod_id, target, anchor_id=anchor_id,
            anchor_after=anchor_after, prev_id=prev_id)
        new_ids = mod_folders.order_ids(state, moved_ids)
        if new_ids == flat_ids and state["assign"].get(mod_id) == old_assigned:
            return
        self._save_folder_state(state)
        self._render_folder_tree(root, new_ids)
        self._after_order_change(
            "Moved '%s'. Click 'Apply Changes' to save." % mod_id)

    def _reorder_plugin_mod(self, mod_id, index, container):
        # plugin stack has no folders; index is an insert slot in its own list
        visible = container.order_ids()
        if index is None:
            index = len(visible)
        target = target_for_move(visible, mod_id, index)
        if target is None:
            return False
        anchor, after = target
        moved = [item for item in visible if item != mod_id]
        moved.insert(moved.index(anchor) + (1 if after else 0), mod_id)
        if moved == visible:
            return False
        container.reorder_to(moved)
        return True

    def _on_recomp_romfs_reorder(self, mod_id, index, container):
        self._apply_recomp_visible_move(mod_id, index, container)

    def _apply_recomp_visible_move(self, mod_id, index, container):
        root = self._reorder_container()
        if root is None or container is None:
            return
        full_ids = root.order_ids()
        visible_ids = container.order_ids()
        target = target_for_move(visible_ids, mod_id, index)
        if target is None:
            return
        new_full = project_subset_move(full_ids, visible_ids, mod_id, index)
        if new_full == full_ids:
            return
        state = self._folder_state()
        if state["folders"]:
            anchor_id, anchor_after = target
            folder_id = state["assign"].get(anchor_id)
            moved_ids = mod_folders.move_mod(
                state, full_ids, mod_id, folder_id,
                anchor_id=anchor_id, anchor_after=anchor_after)
            new_ids = mod_folders.order_ids(state, moved_ids)
            if new_ids == full_ids:
                return
            self._save_folder_state(state)
            self._render_folder_tree(root, new_ids)
        else:
            root.reorder_to(new_full)
        self._after_order_change(
            "Moved '%s'. Click 'Apply Changes' to save." % mod_id)

    def _move_recomp_visible(self, mod_id, action, container):
        visible = container.order_ids() if container is not None else []
        if mod_id not in visible:
            return
        at = visible.index(mod_id)
        if action == "up":
            index = at - 1
        elif action == "down":
            index = at + 2
        elif action == "top":
            index = 0
        else:
            index = len(visible)
        plugin_section = getattr(self, "recomp_plugin_mods_section", None)
        if (plugin_section is not None and container is plugin_section.body):
            self._on_reorder_requested(mod_id, index, container)
            return
        self._apply_recomp_visible_move(mod_id, index, container)

    def _sync_recomp_romfs_order(self):
        section = self.recomp_romfs_section
        if section is None:
            return
        body = section.body
        current = body.order_ids()
        if not current:
            return
        visible = set(current)
        wanted = [item for item in self._recomp_order_ids() if item in visible]
        if wanted != current:
            body.reorder_to(wanted)

    def _after_order_change(self, status_text=None):
        if self.mode == "recomp":
            self._sync_recomp_romfs_order()
            self._recomp_recolor_all()
            self._renumber_mod_rows()
            if self.current_details_mod is not None:
                self.refresh_details()
            if self.view_mode == "tree":
                self.populate_recomp_tree()
        else:
            self.update_all_border_colors()
            self._renumber_mod_rows()
            if self.view_mode == "tree":
                self.populate_mod_tree()
        self._mark_unapplied(status_text)

    def _mark_unapplied(self, status_text=None):
        # nothing is on disk yet, so flag the commit button
        self._unapplied = True
        self.apply_btn.setProperty("unapplied", True)
        self.apply_btn.style().unpolish(self.apply_btn)
        self.apply_btn.style().polish(self.apply_btn)
        self._status(status_text
                     or "Unapplied changes. Click 'Apply Changes' to save.")

    def _clear_unapplied(self):
        self._unapplied = False
        self.apply_btn.setProperty("unapplied", False)
        self.apply_btn.style().unpolish(self.apply_btn)
        self.apply_btn.style().polish(self.apply_btn)

    # selection
    def _on_row_activated(self, mod_id):
        if self.current_state == "working":
            return
        self.list_scroll.setFocus(Qt.MouseFocusReason)
        self._clear_file_selection()
        if len(self.selected_mods) == 1 and mod_id in self.selected_mods:
            self.clear_selection()
        else:
            self.clear_selection()
            self.selected_mods.add(mod_id)
            for row in self._rows_for(mod_id):
                row.set_selected(True)
            self._update_selection_bar()
        self.show_details(mod_id)

    def _on_row_ctrl_clicked(self, mod_id):
        self.list_scroll.setFocus(Qt.MouseFocusReason)
        self._clear_file_selection()
        if mod_id in self.selected_mods:
            self.selected_mods.discard(mod_id)
            for row in self._rows_for(mod_id):
                row.set_selected(False)
        else:
            self.selected_mods.add(mod_id)
            for row in self._rows_for(mod_id):
                row.set_selected(True)
        self._update_selection_bar()
        self._after_order_change()

    def _on_file_activated(self, key):
        # child row details
        if self.current_state == "working":
            return
        self.list_scroll.setFocus(Qt.MouseFocusReason)
        repeat = len(self.selected_files) == 1 and key in self.selected_files
        self._clear_file_selection()
        if not repeat:
            self.selected_files.add(key)
            if key in self.file_rows:
                self.file_rows[key].set_selected(True)
            self._drop_mod_selection()
        self.show_details(key)

    # keyboard navigation
    def _nav_rows(self):
        # selectable rows in visual order, collapsed branches skipped
        rows = []

        def walk(container):
            for widget in container.items():
                if isinstance(widget, (ModRow, FileRow)):
                    if widget.isVisibleTo(self.list_widget):
                        rows.append(widget)
                elif not getattr(widget, "collapsed", False):
                    body = getattr(widget, "body", None)
                    if isinstance(body, ModListWidget):
                        walk(body)

        walk(self.list_widget)
        return rows

    def _selected_nav_row(self, rows):
        # first visible row that belongs to the current selection
        wanted = set()
        for mod_id in self.selected_mods:
            row = self.mod_rows.get(mod_id)
            if row is not None:
                wanted.add(id(row))
            for extra in self._rows_for(mod_id):
                wanted.add(id(extra))
        for key in self.selected_files:
            row = self.file_rows.get(key)
            if row is None:
                row = self.eden_cheat_rows.get(key)
            if row is not None:
                wanted.add(id(row))
        for row in rows:
            if id(row) in wanted:
                return row
        return None

    def _step_selection(self, step):
        # arrow keys: move the single selection one visible row
        if self.current_state == "working" or self.view_mode != "list":
            return
        rows = self._nav_rows()
        if not rows:
            return
        current = self._selected_nav_row(rows)
        if current is None:
            target = rows[0] if step > 0 else rows[-1]
        else:
            index = next(i for i, row in enumerate(rows) if row is current)
            index = max(0, min(len(rows) - 1, index + step))
            target = rows[index]
            if target is current:
                return
        self._select_nav_row(target)
        self.list_scroll.ensureWidgetVisible(target, 0, 24)

    def _select_nav_row(self, row):
        # highlight the row and follow it in the details panel
        if isinstance(row, FileRow):
            for name, cheat_row in self.eden_cheat_rows.items():
                if cheat_row is row:
                    self._show_eden_cheat_details(name)
                    return
            self._clear_file_selection()
            self.selected_files.add(row.key)
            row.set_selected(True)
            self._drop_mod_selection()
            self.show_details(row.key)
            return
        self._clear_file_selection()
        if self.selected_mods != {row.mod_id}:
            for mod_id in list(self.selected_mods):
                for extra in self._rows_for(mod_id):
                    extra.set_selected(False)
            self.selected_mods.clear()
            self.selected_mods.add(row.mod_id)
            for extra in self._rows_for(row.mod_id):
                extra.set_selected(True)
            self._update_selection_bar()
        self.show_details(row.mod_id)

    def _file_toggled(self, key, checked):
        # a tick on a plugin or patch row is a pending change for Apply
        self._mark_unapplied("'%s' %s. Click 'Apply Changes' to save."
                             % (os.path.basename(str(key[1])),
                                "enabled" if checked else "disabled"))
        if self.current_details_mod == key:
            self.show_details(key)

    def _drop_mod_selection(self):
        # do not rebuild the clicked row
        if not self.selected_mods:
            return
        selected = list(self.selected_mods)
        self.selected_mods.clear()
        for mod_id in selected:
            for row in self._rows_for(mod_id):
                row.set_selected(False)
        self._update_selection_bar()

    def _clear_file_selection(self):
        if not self.selected_files:
            return
        self.selected_files.clear()
        for row in list(self.file_rows.values()):
            row.set_selected(False)
        for row in list(self.eden_cheat_rows.values()):
            row.set_selected(False)

    def clear_selection(self):
        selected = list(self.selected_mods)
        self.selected_mods.clear()
        for mod_id in selected:
            for row in self._rows_for(mod_id):
                row.set_selected(False)
        self._update_selection_bar()
        self._after_order_change()

    def _update_selection_bar(self):
        count = len(self.selected_mods)
        if count:
            self.selection_label.setText("%d mod%s selected" %
                                         (count, "" if count == 1 else "s"))
            self.selection_bar.show()
        else:
            self.selection_bar.hide()

    def _bulk_enable(self, want):
        if not self.selected_mods:
            return
        count = 0
        for mod_id in list(self.selected_mods):
            if self.mode == "recomp":
                if mod_id not in self.mod_rows:
                    continue
                row = self.mod_rows[mod_id]
                if row.checkbox is None:
                    continue
                row.checkbox.setChecked(want)
            else:
                if mod_id in self.emulator.cheat_only_mods:
                    continue
                if self.emulator.special_cheats_folder_name == mod_id:
                    continue
                self._set_mod_enabled(mod_id, want)
            count += 1
        self._after_order_change("%s %d mod%s." %
                                 ("Enabled" if want else "Disabled", count,
                                  "" if count == 1 else "s"))

    def _bulk_delete(self):
        names = sorted(self.selected_mods)
        if not names:
            return
        if not dialogs.confirm(
                self, "Delete Selected",
                "Permanently delete %d selected mod%s?" %
                (len(names), "" if len(names) == 1 else "s")):
            return
        deleted = 0
        for mod_id in names:
            if self._delete_mod_path(mod_id, ask=False):
                deleted += 1
        self._after_order_change("Deleted %d mod%s." %
                                 (deleted, "" if deleted == 1 else "s"))

    def _delete_mod_path(self, mod_id, *, ask=True):
        path = self._module_folder(mod_id) if self.mode == "recomp" else None
        if path is None:
            path = self._mod_folder(mod_id)
        if not path or not os.path.isdir(path):
            dialogs.error(self, i18n.t("error.title.delete_failed"), i18n.t("error.msg.mod_folder_missing_for", mod=mod_id))
            return False
        if ask and not dialogs.confirm(self, "Delete Mod",
                                       "Delete '%s'?\n\n%s" % (mod_id, path)):
            return False
        try:
            shutil.rmtree(path)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.delete_failed"),
                          i18n.t("error.msg.delete_failed", mod=mod_id, error=exc))
            return False
        self._remove_rows(mod_id)
        return True

    def _mod_folder(self, mod_id):
        if self.mode == "recomp":
            return self.recomp.get_current_mod_path(mod_id)
        if self.mode == "eden" and not self.emulator.is_mod_enabled(mod_id):
            # parked one level down
            return os.path.join(self.emulator.disabled_mods_path, mod_id)
        if not self.emulator.mods_path:
            return ""
        return os.path.join(self.emulator.mods_path, mod_id)

    def _module_folder(self, mod_id):
        # engine modules live outside mods/, never a load-order entry
        data = self.recomp.modules.get(mod_id)
        return data.get("path") if data else None

    def _remove_rows(self, mod_id):
        rows = self._rows_for(mod_id)
        for row in rows:
            container = row.parentWidget()
            while container is not None and not isinstance(container,
                                                          ModListWidget):
                container = container.parentWidget()
            if isinstance(container, ModListWidget):
                container.remove_row(row)
        self._rows_by_id.pop(mod_id, None)
        self.mod_rows.pop(mod_id, None)
        self.mod_enabled.pop(mod_id, None)
        self.module_rows.pop(mod_id, None)
        self.module_enabled.pop(mod_id, None)
        self.selected_mods.discard(mod_id)
        self.cheat_rows.pop(mod_id, None)
        self._update_selection_bar()
        if self.mod_section is not None or getattr(self, "recomp_mods_section", None) is not None:
            if self._folder_state()["folders"]:
                self._render_folder_tree(self._reorder_container())

    def _add_folder_menu(self, menu, targets):
        state = self._folder_state()
        choices = self._folder_choices(state)
        if choices:
            submenu = menu.addMenu(i18n.t("menu.move_to_folder"))
            current = {state["assign"].get(mod_id) for mod_id in targets}
            for folder_id, label in choices:
                action = submenu.addAction(label)
                action.triggered.connect(
                    lambda _checked=False, fid=folder_id:
                    self._move_mods_to_folder(targets, fid))
            top = submenu.addAction(i18n.t("menu.top_level"))
            top.setEnabled(bool(current - {None}))
            top.triggered.connect(
                lambda _checked=False: self._move_mods_to_folder(targets, None))
            submenu.addSeparator()
        menu.addAction(i18n.t("menu.new_folder"),
                       lambda: self._new_folder(None, targets))

    # context menus
    def _build_row_context_menu(self, menu, mod_id, reorder_body=None):
        multi = len(self.selected_mods) > 1 and mod_id in self.selected_mods
        if multi:
            menu.addAction(
                i18n.t("menu.enable_selected", count=len(self.selected_mods)),
                lambda: self._bulk_enable(True))
            menu.addAction(
                i18n.t("menu.disable_selected", count=len(self.selected_mods)),
                lambda: self._bulk_enable(False))
            menu.addSeparator()

        menu.addAction(i18n.t("menu.open_mod_folder"),
                       lambda: self._open_mod_folder(mod_id))

        record = self._mod_record(mod_id)
        if record and record.get("gb_mod_id"):
            menu.addAction(i18n.t("menu.update"),
                           lambda: self._update_mod(mod_id))
        if record and record.get("page_url"):
            menu.addAction(i18n.t("menu.open_mod_page"),
                           lambda: self._open_gb_page(mod_id))
        menu.addAction(i18n.t("menu.link_gb"), lambda: self._link_gb(mod_id))
        menu.addAction(i18n.t("menu.check_update"),
                       lambda: self._check_update(mod_id))

        gh_source = github_records.source(record)
        if gh_source:
            service = getattr(self.window(), "github", None)
            state = service.item(mod_id) if service is not None else None
            if state and state.get("status") == "update_available":
                menu.addAction(i18n.t("menu.update_from_github"),
                               lambda: self._update_from_github(mod_id))
                if state.get("page_url"):
                    menu.addAction(i18n.t("menu.open_github_release"),
                                   lambda: webbrowser.open(state["page_url"]))
            menu.addAction(i18n.t("menu.check_github_update"),
                           lambda: self._check_github_update(mod_id))
            menu.addAction(i18n.t("menu.remove_github_link"),
                           lambda: self._unlink_github(mod_id))
        else:
            menu.addAction(i18n.t("menu.link_github"),
                           lambda: self._link_github(mod_id))

        if self.mode == "recomp" and mod_id in self._orderable_ids():
            body = reorder_body or self._reorder_container()
            if body is not None and mod_id not in body.order_ids():
                # plugin-only rows live in their own stack
                stack = self._row_stack(mod_id)
                if stack is not None and mod_id in stack.order_ids():
                    body = stack
            ids = body.order_ids() if body is not None else []
            if mod_id in ids:
                menu.addAction(i18n.t("menu.move_up"),
                               lambda: self._move_recomp_visible(
                                   mod_id, "up", body))
                menu.addAction(i18n.t("menu.move_down"),
                               lambda: self._move_recomp_visible(
                                   mod_id, "down", body))
                menu.addAction(i18n.t("menu.move_to_top"),
                               lambda: self._move_recomp_visible(
                                   mod_id, "top", body))
                menu.addAction(i18n.t("menu.move_to_bottom"),
                               lambda: self._move_recomp_visible(
                                   mod_id, "bottom", body))
                menu.addSeparator()

        if self.mode == "ryujinx" and mod_id in self._orderable_ids():
            menu.addAction(i18n.t("menu.move_to_top"),
                           lambda: self._move_mod_to_edge(mod_id, "top"))
            menu.addAction(i18n.t("menu.move_to_bottom"),
                           lambda: self._move_mod_to_edge(mod_id, "bottom"))
            menu.addSeparator()

        can_folder = mod_id in self._orderable_ids()
        if self.mode == "recomp":
            can_folder = can_folder and self._is_recomp_orderable(mod_id)
        if can_folder:
            targets = ([m for m in self._reorder_container().order_ids()
                        if m in self.selected_mods] if multi else [mod_id])
            if self.mode == "recomp":
                targets = [item for item in targets
                           if self._is_recomp_orderable(item)]
            self._add_folder_menu(menu, targets)

        if multi:
            menu.addAction(
                i18n.t("menu.delete_selected", count=len(self.selected_mods)),
                self._bulk_delete)
        else:
            menu.addAction(i18n.t("menu.delete_mod"),
                           lambda: self._delete_mod(mod_id))

    def _on_row_context_menu(self, mod_id, global_pos, reorder_body=None):
        menu = QMenu(self)
        self._build_row_context_menu(menu, mod_id, reorder_body)
        menu.exec(global_pos)

    def _delete_mod(self, mod_id):
        if self._delete_mod_path(mod_id):
            shown = getattr(self, "current_details_mod", None)
            # a plugin or patch shows as (mod, rel_path)
            if shown == mod_id or (isinstance(shown, tuple)
                                   and shown[:1] == (mod_id,)):
                self.current_details_mod = None
                self.details.clear()
                self.details.hint(i18n.t("shell.placeholder.select"))
            self._after_order_change("Deleted '%s'." % mod_id)

    def _open_mod_folder(self, mod_id):
        path = self._mod_folder(mod_id)
        if path and os.path.isdir(path):
            open_in_file_explorer(path)
        else:
            dialogs.warn(self, i18n.t("error.title.not_found"), i18n.t("error.msg.folder_not_found", path=redact_path(path)))

    def _move_mod_to_edge(self, mod_id, side):
        container = self._reorder_container()
        if container is None:
            return
        state = self._folder_state()
        if not state["folders"]:
            ids = [i for i in container.order_ids() if i != mod_id]
            index = 0 if side == "top" else len(ids)
            if container.move_row(mod_id, index):
                self._after_order_change(
                    "Order changed. Click 'Apply Changes' to save.")
            return
        flat_ids = container.order_ids()
        if mod_id not in flat_ids:
            return
        ids = [i for i in flat_ids if i != mod_id]
        ids.insert(0 if side == "top" else len(ids), mod_id)
        old = state["assign"].get(mod_id)
        state["assign"].pop(mod_id, None)
        after = mod_folders.order_ids(state, ids)
        if after == flat_ids and old is None:
            return
        self._save_folder_state(state)
        self._render_folder_tree(container, after)
        self._after_order_change(
            "Order changed. Click 'Apply Changes' to save.")

    def _move_mod_relative(self, mod_id, target_id, below):
        # put mod right before/after target; joins target's folder when nested
        container = self._reorder_container()
        if container is None:
            return False
        flat_ids = container.order_ids()
        if target_id not in flat_ids:
            self._status("Cannot reorder: '%s' is not in the load order."
                         % target_id)
            return False
        state = self._folder_state()
        if not state["folders"]:
            ids = [i for i in flat_ids if i != mod_id]
            index = ids.index(target_id) + (1 if below else 0)
            return container.move_row(mod_id, index)
        target_folder = state["assign"].get(target_id)
        old = state["assign"].get(mod_id)
        moved_ids = mod_folders.move_mod(
            state, flat_ids, mod_id, target_folder,
            anchor_id=target_id, anchor_after=below)
        new_ids = mod_folders.order_ids(state, moved_ids)
        if new_ids == flat_ids and state["assign"].get(mod_id) == old:
            return False
        self._save_folder_state(state)
        self._render_folder_tree(container, new_ids)
        return True

    def _move_mod_above(self, mod_id, target_id):
        if self._move_mod_relative(mod_id, target_id, False):
            self._status("'%s' set to win over '%s'. Click 'Apply Changes'."
                         % (mod_id, target_id))
            self._after_order_change()

    def _move_mod_below(self, mod_id, target_id):
        # later mod wins
        if self._move_mod_relative(mod_id, target_id, True):
            self._status("'%s' now loads after '%s' (later wins). "
                         "Click 'Apply Changes'." % (mod_id, target_id))
            self._after_order_change()

    def _recomp_make_win(self, mod_id, rivals):
        container = self._reorder_container()
        if container is None:
            return
        index_of = {name: i for i, name in enumerate(container.order_ids())}
        live = [r for r in rivals if r != mod_id and r in index_of]
        if live:
            self._move_mod_below(mod_id, self._recomp_latest(live, index_of))

    def _reorder_container(self):
        if self.mode == "recomp":
            if self.recomp_mods_section is None:
                return None
            return self.recomp_mods_section.body
        if self.mod_section is None:
            return None
        return self.mod_section.body

    # details (ryujinx)
    def show_details(self, mod_id):
        if self.current_state == "working":
            return
        if self.mode == "recomp":
            self._show_recomp_details(mod_id)
            return
        self.current_details_mod = mod_id
        if mod_id == self.emulator.special_cheats_folder_name:
            self._show_enabled_cheats_preview()
        elif mod_id in self.emulator.cheat_only_mods:
            self._show_cheat_manager(mod_id)
        else:
            self._show_conflict_details(mod_id)

    def _display_name(self, mod_id, fallback):
        # manifest name wins, folder name is the fallback
        raw = self._load_manifest_raw(mod_id) or {}
        return (raw.get("name") or "").strip() or fallback

    def _show_conflict_details(self, mod_name):
        self.current_details_mod = mod_name
        self.details.clear()
        clean = self.emulator.strip_prefix(mod_name)
        display = self._display_name(mod_name, clean)
        raw = self._load_manifest_raw(mod_name) or {}
        rule = self._load_mod_rules(mod_name)
        version = (raw.get("version") or "") if raw else (
            rule.version if rule is not None else "")
        version = str(version or "").strip()
        badge = self._version_pill(version)
        mod_id = rule.mod_id if rule is not None else ""
        path = self._mod_folder(mod_name)
        if not path:
            path = os.path.join(self.emulator.mods_path, mod_name)
        page = (raw.get("page_url") or "") if raw else ""
        if rule is not None:
            page = page or rule.page_url
        record = read_record(path) if path else None
        page = page or ((record or {}).get("page_url") or "")
        description = (raw.get("description") or "") if raw else ""
        if rule is not None:
            description = description or rule.description

        self.details.sheet()
        self.details.sheet_header(
            display, version=badge, enabled=self._is_mod_enabled(mod_name),
            on_toggle=lambda: self._details_toggle_mod(mod_name),
            menu=[("Check update", lambda: self._check_update(mod_name)),
                  ("Copy path", lambda: self._copy_mod_path(path)),
                  None,
                  ("Uninstall", lambda: self._delete_mod(mod_name))])
        link = page_link(page) if page else None
        self.details.sheet_byline([link] if link else [])
        if mod_id:
            self.details.sheet_text(mod_id, mono=True, colour=Colors.TEXT_MUTED)
        if description:
            self.details.sheet_text(description, top=8, wrap=True)

        requires_rows, conflict_rows, _counts = self._rule_status_rows(rule, raw)
        self.details.sheet_group("Dependencies")
        self.details.sheet_fields(
            self._order_fields(mod_name, rule)
            + self._dep_fields("Requires", requires_rows, "None")
            + self._conflict_fields(conflict_rows, mod_name))

        stats = (getattr(self.emulator, "mod_stats", None) or {}).get(mod_name)
        if stats is None:
            stats = self._dir_stats(path)
        file_count, size = stats
        full_path = redact_path(path)
        self.details.sheet_group("Installed")
        self.details.sheet_fields([
            ("Location", LocationRow(
                middle_ellipsis(full_path, 44), tooltip=full_path,
                on_copy=lambda: self._copy_mod_path(path),
                on_open=lambda: open_in_file_explorer(path)), {}),
            ("Files", SheetRow("%d file%s" % (
                file_count, "" if file_count == 1 else "s"), controls=[
                    ClickLabel("View list",
                              lambda: self._show_mod_files(mod_name, display),
                              None, color=Colors.NO_CONFLICT_TEXT,
                              underline=False)]), {}),
            ("Size", self._format_size(size), {}),
        ])

        conflicts = self._live_conflicts(mod_name)
        if conflicts:
            self.details.sheet_group("%d conflicting file%s" % (
                len(conflicts), "" if len(conflicts) == 1 else "s"))
            for rel_path in sorted(conflicts)[:40]:
                rivals = conflicts[rel_path]
                win_btn = QPushButton("Make mine win")
                win_btn.setFixedHeight(ACTION)
                # move above or below the rival
                move = (self._move_mod_below if self._conflict_later_wins()
                        else self._move_mod_above)
                win_btn.clicked.connect(
                    lambda _checked=False, t=rivals[0]: move(mod_name, t))
                self.details.sheet_block(SheetRow(
                    rel_path, mono=True, controls=[
                        self.details.sheet_tag("vs " + ", ".join(rivals)[:60]),
                        win_btn]))
            if len(conflicts) > 40:
                self.details.sheet_text("(%d more not shown)" % (
                    len(conflicts) - 40), colour=Colors.TEXT_MUTED)
        else:
            self.details.sheet_group("Conflicting Files")
            shared = (getattr(self.emulator, "conflicts", {}) or {}).get(
                mod_name) or {}
            self.details.sheet_text(
                ("%d shared file%s overlap%s only with mods that are "
                 "switched off." % (len(shared), "" if len(shared) == 1 else "s",
                                    "s" if len(shared) == 1 else ""))
                if shared else "None detected.",
                colour=Colors.TEXT_MUTED, wrap=True)

        files = [entry for entry in self.cheat_files_model
                 if entry["owner"] == mod_name]
        if files:
            count = sum(len(entry["entries"]) for entry in files)
            self.details.sheet_group("Cheat entries (%d)" % count)
            self._cheat_group_rows(files, show_file_label=len(files) > 1,
                                   sheet=True)
            self.details.sheet_text(
                "Ryujinx loads these from this mod's cheats/ folder even "
                "when the mod itself is disabled.",
                top=2, colour=Colors.TEXT_MUTED, wrap=True)

    def _order_fields(self, mod_name, rule):
        # the gutter number, then the rule's own ordering
        rows = []
        position = self._load_numbers().get(mod_name)
        if position:
            rows.append(("Position", "#%d of %d" % (
                position, len(self._load_numbers())), {"tooltip": (
                    "Larger load numbers win conflicts."
                    if self._conflict_later_wins()
                    else "Smaller load numbers win conflicts.")}))
        rows.append(("Load order", self._load_order_text(rule), {}))
        return rows

    def _details_toggle_mod(self, mod_name):
        enabled = self._is_mod_enabled(mod_name)
        if self._rows_for(mod_name):
            self._set_mod_enabled(mod_name, not enabled)
        else:
            self.mod_enabled[mod_name] = not enabled
            self._after_order_change("'%s' %s." % (
                mod_name, "enabled" if not enabled else "disabled"))
        self._show_conflict_details(mod_name)

    def _copy_mod_path(self, path):
        QGuiApplication.clipboard().setText(str(path))
        self._status("Copied the mod path.")

    def _show_mod_files(self, mod_name, display):
        files = sorted(getattr(self.emulator, "mod_files", {}).get(
            mod_name, set()) or set())
        if not files:
            dialogs.info(self, "Files",
                         "No game files were found for this mod.")
            return
        shown = files[:400]
        body = "\n".join(shown)
        if len(files) > len(shown):
            body += "\n... %d more" % (len(files) - len(shown))
        dialogs.CheatCodeDialog.view(
            self, "Files in %s (%d)" % (display, len(files)), body)

    def _friendly_name(self, rule, fallback):
        return (rule.name if rule is not None and rule.name else "") or fallback

    @staticmethod
    def _extra_constraint(constraint, have):
        # a satisfied constraint is only worth showing when it says something
        # the installed version does not already
        body = str(constraint or "").strip()
        for op in (">=", "<=", "==", "!=", ">", "<"):
            if body.startswith(op):
                body = body[len(op):].strip()
                break
        if body in ("", "*") or body == str(have):
            return ""
        return str(constraint).strip()

    def _rule_status_rows(self, rule, raw=None):
        counts = {"requires": 0, "issues": 0, "conflicts": 0, "active": 0}
        if rule is None:
            return [], [], counts
        _installed, enabled, rules, aliases, folders = self._rules_snapshot()
        requires_rows, conflict_rows = [], []
        for ref, constraint in (rule.requires or {}).items():
            canonical = aliases.get(ref, ref)
            dep = rules.get(canonical)
            folder = folders.get(canonical)
            name = self._friendly_name(dep, canonical)
            counts["requires"] += 1
            need = "any version" if constraint in ("", "*") else constraint
            if folder is None:
                counts["issues"] += 1
                requires_rows.append((name, "not installed \u2715",
                                      Colors.CONFLICT, canonical))
            elif canonical not in enabled:
                counts["issues"] += 1
                requires_rows.append((name, "installed, disabled \u26a0",
                                      Colors.DRAG_HIGHLIGHT, canonical))
            else:
                ok, warn = satisfies(dep.version if dep else None,
                                     constraint)
                have = (dep.version if dep else "") or "unknown"
                if ok:
                    shown = self._extra_constraint(constraint, have)
                    requires_rows.append(
                        (name, "%s \u2713%s" % (have, " " + shown if shown else ""),
                         Colors.RESOLVED_CONFLICT, canonical))
                else:
                    counts["issues"] += 1
                    requires_rows.append(
                        (name, "%s %s needs %s"
                         % (have, "\u26a0" if warn else "\u2715", need),
                         Colors.DRAG_HIGHLIGHT if warn else Colors.CONFLICT,
                         canonical))
        conflict_by = {}
        conflict_order = []
        for ref, constraint in (rule.conflicts or {}).items():
            canonical = aliases.get(ref, ref)
            if canonical == rule.mod_id:
                continue
            dep = rules.get(canonical)
            folder = folders.get(canonical)
            name = self._friendly_name(dep, canonical)
            active = False
            if folder is None:
                text, colour = "not installed \u2713", Colors.RESOLVED_CONFLICT
            elif canonical not in enabled:
                text, colour = "disabled \u2713", Colors.RESOLVED_CONFLICT
            else:
                match, _warn = satisfies(dep.version if dep else None, constraint)
                if match:
                    active = True
                    text, colour = "active \u2715", Colors.CONFLICT
                else:
                    have = dep.version if dep else ""
                    text = ("%s \u2713 outside range" % have if have
                            else "outside range \u2713")
                    colour = Colors.RESOLVED_CONFLICT
            row = ConflictRow(
                name=name, text=text, colour=colour,
                ident="" if name == canonical else canonical,
                active=active, ref=canonical)
            if canonical not in conflict_by:
                conflict_by[canonical] = row
                conflict_order.append(canonical)
            elif active and not conflict_by[canonical].active:
                conflict_by[canonical] = row
        conflict_rows = [conflict_by[key] for key in conflict_order]
        counts["conflicts"] = len(conflict_rows)
        counts["active"] = sum(1 for row in conflict_rows if row.active)

        if raw:
            # Forge is filtered out of the rules on Recomp, so say why it is
            # not listed as a missing dependency
            target = rules_store.target_for_mode(self.mode)
            for _finding in rules_sniffer.audit(raw.get("requires"), target):
                if _finding["kind"] != rules_sniffer.PROVIDED:
                    continue
                counts["requires"] += 1
                requires_rows.append(("Forge", "provided by the Recomp \u2713",
                                      Colors.RESOLVED_CONFLICT, ""))

        def _dedupe(rows):
            # only show the id when it differs from the display name
            return [(name, text, color, "" if name == ident else ident)
                    for name, text, color, ident in rows]

        return _dedupe(requires_rows), conflict_rows, counts

    def _rule_names(self, refs, rules, aliases, enabled, folders):
        names = []
        for ref in refs:
            canonical = aliases.get(ref, ref)
            name = self._friendly_name(rules.get(canonical), canonical)
            if canonical in folders and canonical not in enabled:
                name += " (disabled)"
            names.append(name)
        return ", ".join(names) or "any"

    def _show_enabled_cheats_preview(self):
        folder = self.emulator.special_cheats_folder_name
        self.details.clear()
        self.details.heading("Ryujinx Cheats: %s" % self.emulator.strip_prefix(folder))
        path = self.emulator.cheat_enabled_path()
        content = ""
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as handle:
                    content = handle.read()
            except Exception as exc:
                content = "Could not read enabled.txt:\n%s" % redact_path(str(exc))
        else:
            content = "(enabled.txt has not been written yet)"
        self.details.label("Applied cheat list", bold=True)
        self.details.code_area(content or "(empty)", height=260)
        files = [entry for entry in self.cheat_files_model
                 if entry["owner"] == ""]
        if files:
            self.details.label("Cheat entries in this folder (%d file%s)"
                               % (len(files), "" if len(files) == 1 else "s"),
                               bold=True)
            self._cheat_group_rows(files, show_file_label=len(files) > 1)
        self.details.hint("Location: %s" % wrap_path_text(redact_path(path)))

    def _show_cheat_manager(self, mod_name):
        self.current_details_mod = mod_name
        self.details.clear()
        clean = self.emulator.strip_prefix(mod_name)
        self.details.heading("Cheat Mod: %s" % clean)
        files = [entry for entry in self.cheat_files_model
                 if entry["owner"] == mod_name]
        if not files:
            self.details.hint("No cheat file (.txt named after a 16-digit "
                              "build id) inside this mod.")
            return
        self.details.label("Tick the cheat entries you want in enabled.txt:",
                           bold=True)
        self._cheat_group_rows(files)
        self.details.hint("Ryujinx switches cheats on per entry: enabled.txt "
                          "gets one \"<build id>-<name Cheat>\" line per ticked "
                          "entry.")

    def _cheat_group_rows(self, files, *, show_file_label=True, sheet=False):
        # one group per cheat file; the sheet form uses SheetRow lines
        for entry in files:
            if show_file_label:
                if sheet:
                    self.details.sheet_text(entry["rel"], top=4, mono=True,
                                            colour=Colors.TEXT_MUTED)
                else:
                    self.details.label(entry["rel"], bold=True, mono=True)
            for item in entry["entries"]:
                check = CheckMark(None, size=16)
                states = self.pending_cheat_selections.get(entry["path"], {})
                check.setChecked(bool(states.get(item["key"], False)))
                check.toggled.connect(
                    lambda checked, p=entry["path"], k=item["key"]:
                    self._on_cheat_toggled(p, k, checked))
                view_btn = QPushButton("View Code")
                view_btn.clicked.connect(
                    lambda _checked=False, p=entry["path"], i=item["index"]:
                    self._show_cheat_code(p, i))
                edit_btn = QPushButton("Edit")
                edit_btn.clicked.connect(
                    lambda _checked=False, p=entry["path"], i=item["index"]:
                    self._edit_cheat_code(p, i))
                if sheet:
                    view_btn.setFixedHeight(ACTION)
                    edit_btn.setFixedHeight(ACTION)
                    self.details.sheet_block(SheetRow(
                        item["title"], lead=check,
                        controls=[view_btn, edit_btn]), top=4)
                    continue
                holder, box = self.details.row()
                box.addWidget(check, 0)
                label = QLabel(item["title"], holder)
                label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
                label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
                box.addWidget(label, 1)
                ui_scale.set_fixed(view_btn, w=100)
                box.addWidget(view_btn, 0)
                ui_scale.set_fixed(edit_btn, w=70)
                box.addWidget(edit_btn, 0)

    def _on_cheat_toggled(self, path, key, checked):
        # keep both panels in step
        for stored, states in self.pending_cheat_selections.items():
            if key in states:
                states[key] = bool(checked)
        self.pending_cheat_selections.setdefault(path, {})[key] = bool(checked)
        name = key.split("-", 1)[-1]
        self._mark_unapplied("%s %s. Click 'Apply Changes' to save."
                             % (name, "enabled" if checked else "disabled"))

    def _cheat_section(self, path, index):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.read_failed"), str(exc))
            return None
        sections = self.emulator.cheat_sections(text)
        if not 0 <= index < len(sections):
            dialogs.warn(self, i18n.t("error.title.not_found"),
                         i18n.t("error.msg.cheat_entry_rescan"))
            return None
        title, start, end = sections[index][0], sections[index][1], sections[index][2]
        return title, text[start:end].rstrip() + "\n"

    def _show_cheat_code(self, path, index):
        section = self._cheat_section(path, index)
        if section is None:
            return
        dialogs.CheatCodeDialog.view(self, section[0], section[1])

    def _edit_cheat_code(self, path, index):
        section = self._cheat_section(path, index)
        if section is None:
            return
        title, body = section
        edited = dialogs.CheatCodeDialog.edit(self, title, body)
        if edited is None or edited == body:
            return
        try:
            self.emulator.update_cheat_section(path, index, edited)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.write_failed"), str(exc))
            return
        # re-read after a rename
        self._load_cheat_model(keep_states=True)
        self.show_details(self.current_details_mod)
        self._status("Saved cheat entry '%s'. Entries re-read from disk." % title)

    # details (recomp)
    def _show_recomp_details(self, mod_id):
        self.current_details_mod = mod_id
        if mod_id in self.recomp.mods:
            self._show_recomp_mod_details(mod_id)
        elif mod_id in self.recomp.cheats:
            self._show_recomp_cheat_details(mod_id)
        elif mod_id in self.recomp.modules:
            self._show_recomp_module_details(mod_id)
        else:
            self._show_recomp_file_details(mod_id)

    def _show_recomp_module_details(self, name):
        self.details.clear()
        data = self.recomp.modules.get(name, {})
        binary = data.get("binary")
        folder = data.get("path") or ""
        full_path = redact_path(folder)

        self.details.sheet()
        self.details.sheet_header(
            name, enabled=self.module_enabled.get(name, data.get("enabled")),
            on_toggle=lambda: self._toggle_module(name),
            menu=[("Copy path", lambda: self._copy_mod_path(folder))])
        self.details.sheet_text("Native code that extends the recomp itself, "
                                "not the game.", colour=Colors.TEXT_MUTED,
                                wrap=True)
        self.details.sheet_group("Installed")
        self.details.sheet_fields([
            ("Folder", LocationRow(
                middle_ellipsis(full_path, 44), tooltip=full_path,
                on_copy=lambda: self._copy_mod_path(folder),
                on_open=(lambda: open_in_file_explorer(folder))
                if folder else None), {}),
            ("Binary", os.path.basename(binary) if binary
             else "missing (%s.dll)" % name,
             {"mono": bool(binary), "color": None if binary else Colors.CONFLICT}),
        ])
        if not binary:
            self.details.sheet_banner(
                "No binary in that folder, so the port logs it as missing "
                "and loads nothing.")

    def _toggle_module(self, name):
        # the row's tick carries the state; its signal marks Apply
        row = self.module_rows.get(name)
        if row is None or row.checkbox is None:
            return
        row.checkbox.setChecked(not row.checkbox.isChecked())
        self.show_details(name)

    def _show_recomp_mod_details(self, clean_name):
        self.details.clear()
        data = self.recomp.mods.get(clean_name, {})
        path = self.recomp.get_current_mod_path(clean_name) or ""
        display = self._display_name(clean_name, clean_name)
        raw = self._load_manifest_raw(clean_name)
        rule = self._load_mod_rules(clean_name)
        record = read_record(path) if path else None
        version = str((raw or {}).get("version")
                      or (rule.version if rule is not None else "")
                      or (record or {}).get("version") or "").strip()
        page = str((raw or {}).get("page_url")
                   or (rule.page_url if rule is not None else "")
                   or (record or {}).get("page_url") or "").strip()
        description = str((raw or {}).get("description")
                          or (rule.description if rule is not None else "")
                          or "").strip()
        enabled = self.mod_enabled.get(clean_name, True)

        # the page a mod came from, gamebanana or a github release
        byline = []
        authors = ", ".join(str(a) for a in ((raw or {}).get("authors") or ()))
        if rule is not None:
            authors = authors or ", ".join(rule.authors)
        if authors:
            byline.append("by " + authors)
        link = page_link(page) if page else None
        if link:
            byline.append(link)
        source = github_records.source(record)
        if source:
            repo = "%s/%s" % (source["owner"], source["repo"])
            byline.append(("GitHub: " + repo, "https://github.com/" + repo))
            if source.get("tag"):
                byline.append("Release: " + source["tag"])

        self.details.sheet()
        self.details.sheet_header(
            display, version=self._version_pill(version), enabled=enabled,
            on_toggle=lambda: self._toggle_recomp_mod(clean_name),
            menu=[("Check update", lambda: self._check_update(clean_name)),
                  ("Copy path", lambda: self._copy_mod_path(path)),
                  None,
                  ("Uninstall", lambda: self._delete_mod(clean_name))])
        self.details.sheet_byline(byline)
        if description:
            self.details.sheet_text(description, top=8, wrap=True)

        requires_rows, conflict_rows, _counts = self._rule_status_rows(rule, raw)
        index_of = self._recomp_order_index()
        order = []
        if clean_name in index_of:
            order.append(("Order", "#%d of %d" % (
                index_of[clean_name] + 1, len(index_of)),
                {"tooltip": "Later mods win a shared .arc entry they "
                            "change differently."}))
        self.details.sheet_group("Dependencies")
        self.details.sheet_fields(
            self._dep_fields("Requires", requires_rows, "None")
            + self._conflict_fields(conflict_rows, clean_name)
            + order + [("Load order", self._load_order_text(rule), {})])
        if not data.get("orderable", True):
            self.details.sheet_text(
                "Plugin-only mod. Drag it in Plugin Mods to set its order; "
                "manifest load rules still pull it ahead of mods that need it.",
                top=4, colour=Colors.TEXT_MUTED, wrap=True)

        contents = []
        if data.get("has_romfs"):
            contents.append("romFS")
        if data.get("has_exefs"):
            contents.append("exefs")
        if data.get("has_plugins"):
            contents.append("forge plugin")
        if data.get("has_arc"):
            contents.append(".arc archive")
        self.details.sheet_group("Installed")
        self.details.sheet_fields([
            ("Location", LocationRow(
                middle_ellipsis(redact_path(path), 44), tooltip=redact_path(path),
                on_copy=lambda: self._copy_mod_path(path),
                on_open=lambda: open_in_file_explorer(path)), {}),
            ("Contents", ", ".join(contents) or "unknown", {}),
        ])

        view = self._recomp_conflict_view()
        conflicts = view.get(clean_name, {})
        if conflicts:
            self.details.sheet_group("%d conflicting file%s" % (
                len(conflicts), "" if len(conflicts) == 1 else "s"))
            self.details.sheet_text(
                "Recomp merges a shared .arc entry by entry; a later mod "
                "wins an entry it changes differently. Per-entry clashes "
                "are in grey.", colour=Colors.TEXT_MUTED, wrap=True)
            for rel_path in sorted(conflicts)[:40]:
                cell = conflicts[rel_path]
                rivals = cell["rivals"]
                winner = self._recomp_latest([clean_name] + rivals, index_of)
                state = ("yours is used" if winner == clean_name
                         else "%s is used" % winner)
                win_btn = QPushButton("Make mine win")
                win_btn.setFixedHeight(ACTION)
                win_btn.clicked.connect(
                    lambda _checked=False, m=clean_name, r=list(rivals):
                    self._recomp_make_win(m, r))
                self.details.sheet_block(SheetRow(
                    rel_path, mono=True, controls=[
                        self.details.sheet_tag("vs " + ", ".join(rivals)[:60]),
                        self.details.sheet_tag(
                            state, Colors.RESOLVED_CONFLICT
                            if winner == clean_name else Colors.CONFLICT),
                        win_btn]))
                for key, key_rivals in list(cell["entries"].items())[:8]:
                    if key is None or not key_rivals:
                        continue
                    key_winner = self._recomp_latest(
                        [clean_name] + key_rivals, index_of)
                    self.details.sheet_text(
                        "%s  vs %s  \u2192 %s"
                        % (self._entry_label(key), ", ".join(key_rivals),
                           "yours" if key_winner == clean_name
                           else key_winner + "'s"),
                        mono=True, colour=Colors.TEXT_MUTED)
            if len(conflicts) > 40:
                self.details.sheet_text("(%d more not shown)" % (
                    len(conflicts) - 40), colour=Colors.TEXT_MUTED)
        else:
            self.details.sheet_group("Conflicting Files")
            self.details.sheet_text("No conflicts detected for this mod.",
                                    colour=Colors.TEXT_MUTED)

        mergeable = self.recomp.mergeable_arcs.get(clean_name, {})
        mergeable = {rel: [r for r in rivals if self._recomp_enabled(r)]
                     for rel, rivals in mergeable.items()}
        mergeable = {rel: rivals for rel, rivals in mergeable.items() if rivals}
        if mergeable:
            self.details.sheet_group(
                "%d mergeable .arc file%s (no manual merge needed)"
                % (len(mergeable), "" if len(mergeable) == 1 else "s"))
            for rel_path in sorted(mergeable)[:12]:
                self.details.sheet_block(SheetRow(
                    rel_path, mono=True, controls=[self.details.sheet_tag(
                        "merges with " + ", ".join(mergeable[rel_path]))]))

    def _toggle_recomp_mod(self, mod_id):
        self._recomp_mod_toggled(mod_id, not self.mod_enabled.get(mod_id, True))
        self.show_details(mod_id)

    @staticmethod
    def _entry_label(key):
        if not key:
            return "(whole file)"
        return "%s [type %d]" % (key[0], key[1])

    def _show_recomp_cheat_details(self, clean_name):
        self.details.clear()
        data = self.recomp.cheats.get(clean_name, {})
        raw_name = data.get("raw_name") or clean_name + ".txt"
        path = data.get("path") or os.path.join(
            self.recomp.cheats_path, raw_name)
        enabled = bool(data.get("enabled", True))
        self.details.heading("Cheat: %s" % clean_name)
        rows = [
            ("Folder", redact_path(self.recomp.cheats_path)),
            ("File", raw_name),
            ("State", "Enabled" if enabled
             else "Disabled (file name starts with '_')"),
        ]
        self.details.card(rows, open_path=self.recomp.cheats_path,
                          open_label="Open cheats folder")

        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except Exception as exc:
            self.details.hint("Could not read this cheat: %s"
                              % redact_path(str(exc)))
            return

        entries = [(title, text[start:end])
                   for title, start, end in self._cheat_block_spans(text)]
        if not entries:
            self.details.hint("No [Title] header in this file, so there is no "
                              "entry to list or edit. The recomp reads the hex "
                              "code lines as they are.")
        else:
            self.details.label("Cheat entries (%d)" % len(entries), bold=True)
            for title, block in entries:
                holder, box = self.details.row()
                label = QLabel(title, holder)
                label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
                box.addWidget(label, 1)
                view_btn = QPushButton("View Code", holder)
                ui_scale.set_fixed(view_btn, w=100)
                view_btn.clicked.connect(
                    lambda _checked=False, t=title, b=block:
                    dialogs.CheatCodeDialog.view(self, t, b))
                box.addWidget(view_btn, 0)
                edit_btn = QPushButton("Edit", holder)
                ui_scale.set_fixed(edit_btn, w=70)
                edit_btn.clicked.connect(
                    lambda _checked=False, n=clean_name, t=title:
                    self._edit_recomp_cheat_block(n, t))
                box.addWidget(edit_btn, 0)
            self.details.hint("The recomp has no per-entry switch: the whole "
                              "file is on or off, and off means a '_' in front "
                              "of the file name. Tick it in the Cheats section, "
                              "then Apply.")

        self.details.label("Cheat code", bold=True)
        self.details.code_area(text, height=220)
        if enabled:
            self.details.hint("A {Master} block in this file runs before the "
                              "other cheats and stays on in the recomp's own "
                              "settings menu.")

    def _cheat_block_spans(self, text):
        # [Title] starts a block; spans keep the file layout intact
        spans = []
        title = None
        start = 0
        offset = 0
        for line in str(text).splitlines(keepends=True):
            match = re.match(r"^\s*\[([^\]]+)\]", line)
            if match:
                if title is not None:
                    spans.append((title, start, offset))
                title = match.group(1).strip()
                start = offset
            offset += len(line)
        if title is not None:
            spans.append((title, start, len(text)))
        return spans

    def _edit_recomp_cheat_block(self, clean_name, title):
        data = self.recomp.cheats.get(clean_name, {})
        path = data.get("path") or ""
        if not path or not os.path.isfile(path):
            dialogs.warn(self, i18n.t("error.title.not_found"),
                         i18n.t("error.msg.cheat_file_gone"))
            return
        try:
            with open(path, "r", encoding="utf-8",
                      errors="replace") as handle:
                text = handle.read()
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.read_failed"), redact_path(str(exc)))
            return
        target = None
        for span in self._cheat_block_spans(text):
            if span[0] == title:
                target = span
                break
        if target is None:
            dialogs.warn(self, i18n.t("error.title.not_found"),
                         i18n.t("error.msg.cheat_entry_gone"))
            return
        block = text[target[1]:target[2]]
        edited = dialogs.CheatCodeDialog.edit(self, title, block.rstrip("\r\n"))
        if edited is None or edited.strip() == block.strip():
            return
        if not re.match(r"^\s*\[", edited):
            edited = "[%s]\n%s" % (title, edited)
        problems = self._recomp_cheat_problems(edited)
        if problems:
            dialogs.error(self, i18n.t("error.title.cheats"),
                          i18n.t("error.msg.cheat_edit_invalid", problems="\n".join(problems)))
            return
        merged = text[:target[1]] + edited.rstrip("\r\n") + "\n"
        rest = text[target[2]:]
        merged += ("\n" + rest.lstrip("\r\n")) if rest.strip() else ""
        try:
            atomic_write_text(path, merged)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.write_failed"), redact_path(str(exc)))
            return
        self._status("Saved cheat entry '%s'." % title)
        self._show_recomp_cheat_details(clean_name)

    def _show_recomp_file_details(self, key):
        plugin = next((item for item in self.recomp.plugins
                       if (item["mod"], item["rel_path"]) == key), None)
        if plugin is not None:
            self._show_recomp_plugin_details(plugin)
            return
        self.details.clear()
        entry = next((item for item in self.recomp.patches
                      if (item["mod"], item["rel_path"]) == key), None)
        if entry is None:
            self.details.heading("Details unavailable")
            self.details.hint("Re-scan the folder to refresh this entry.")
            return
        self.details.heading("File: %s" % entry["filename"])
        row = self.patch_rows.get(key)
        enabled = (row.checkbox.isChecked()
                   if row is not None and row.checkbox is not None
                   else bool(entry["enabled"]))
        rows = [
            ("Mod", entry["mod"]),
            ("Relative path", entry["rel_path"]),
            ("Location", redact_path(entry["path"])),
            ("State", "Enabled" if enabled else "Disabled"),
        ]
        if entry.get("ignored_by_recomp"):
            rows.append(("Note", "Not loaded by the recomp"))
        self.details.card(rows, open_path=os.path.dirname(entry["path"]))

    def _show_recomp_plugin_details(self, entry):
        # a plugin presents the manifest of the release it came from
        self.details.clear()
        raw = entry.get("manifest") or {}
        name = self._plugin_name(entry)
        enabled = self._plugin_enabled((entry["mod"], entry["rel_path"]), entry)
        location = os.path.dirname(entry["path"])
        full_path = redact_path(location)
        rule = rules_store.rules_from_manifest(raw, self.mode)
        requires_rows, conflict_rows, _counts = self._rule_status_rows(rule, raw)

        mod_folder = self.recomp.get_current_mod_path(entry["mod"]) or ""
        record = read_record(mod_folder) if mod_folder else None
        page = str(raw.get("page_url") or "").strip()
        record_page = str((record or {}).get("page_url") or "")
        byline = []
        authors = ", ".join(str(a) for a in (raw.get("authors") or []))
        if authors:
            byline.append("by " + authors)
        # the install record's page only matters when it differs
        for url in (page, record_page if record_page != page else ""):
            link = page_link(url) if url else None
            if link:
                byline.append(link)

        self.details.sheet()
        self.details.sheet_header(
            name, version=self._version_pill(str(raw.get("version") or "")),
            enabled=enabled, on_toggle=lambda: self._toggle_plugin(entry),
            menu=[("Check update", lambda: self._check_update(entry["mod"])),
                  ("Copy path", lambda: self._copy_mod_path(location)),
                  ("Edit Plugin INI", lambda: self._open_plugin_ini(entry)),
                  None,
                  ("Uninstall", lambda: self._delete_mod(entry["mod"]))])
        self.details.sheet_byline(byline)
        ident = str(raw.get("id") or "").strip()
        if ident:
            self.details.sheet_text(ident, mono=True, colour=Colors.TEXT_MUTED)
        description = str(raw.get("description") or "").strip()
        if description:
            self.details.sheet_text(description, top=8, wrap=True)

        self.details.sheet_group("Dependencies")
        self.details.sheet_fields(
            self._dep_fields("Requires", requires_rows, "None")
            + self._conflict_fields(conflict_rows, str(entry.get("mod") or name))
            + [("Load order", self._load_order_text(rule), {})])

        self.details.sheet_group("Installed")
        self.details.sheet_fields([
            ("Type", "Forge plugin (.nro)", {}),
            ("File", entry["filename"], {"mono": True}),
            ("Location", LocationRow(
                middle_ellipsis(full_path, 44), tooltip=full_path,
                on_copy=lambda: self._copy_mod_path(location),
                on_open=lambda: open_in_file_explorer(location)), {}),
        ])
        if entry.get("ignored_by_recomp"):
            self.details.sheet_banner(
                "Not loaded: the recomp reads .nro files only from "
                "romfs/nativeNX/plugins/")

        # plugin inis live beside the save, not next to the .nro
        ini_folder = plugin_save_dir(self.recomp.root_path)
        matched, _all_names = plugin_ini_names(
            ini_folder, entry["filename"])
        self.details.sheet_group("Plugin config")
        self.details.sheet_fields([
            ("INI file", matched[0] if matched else "(no INI yet)",
             {"mono": bool(matched), "placeholder": not matched}),
            ("Folder", LocationRow(
                middle_ellipsis(redact_path(ini_folder), 44),
                tooltip=redact_path(ini_folder),
                on_copy=lambda: QApplication.clipboard().setText(ini_folder),
                on_open=lambda: open_in_file_explorer(ini_folder)), {}),
        ])

    def _open_plugin_ini(self, entry):
        folder = plugin_save_dir(self.recomp.root_path)
        matched, all_names = plugin_ini_names(folder, entry["filename"])
        names = matched or all_names
        if not names:
            dialogs.warn(
                self, i18n.t("error.title.no_ini"),
                i18n.t("error.msg.no_ini_files", path=redact_path(folder)))
            return
        name = names[0]
        if len(names) > 1:
            chosen, ok = QInputDialog.getItem(
                self, "Choose plugin INI",
                "Which INI do you want to edit?", names, 0, False)
            if not ok:
                return
            name = chosen
        IniEditorDialog(os.path.join(folder, name), self).exec()

    def _plugin_enabled(self, key, entry):
        # the tick is the live state; the scan value is the fallback
        row = self.plugin_rows.get(key)
        if row is not None and row.checkbox is not None:
            return row.checkbox.isChecked()
        return bool(entry.get("enabled"))

    def _toggle_plugin(self, entry):
        # the tick carries the state; its signal marks Apply and redraws
        row = self.plugin_rows.get((entry["mod"], entry["rel_path"]))
        if row is not None and row.checkbox is not None:
            row.checkbox.setChecked(not row.checkbox.isChecked())

    def _toggle_conflict_group(self, mod_id, key, expanded):
        opened = self._conflict_expanded.setdefault(str(mod_id), set())
        if expanded:
            opened.add(key)
        else:
            opened.discard(key)
        QTimer.singleShot(0, self.details.refit)

    def _conflict_fields(self, status_rows, mod_id):
        if not status_rows:
            return [("Conflicts", "None declared", {"placeholder": True})]
        active, families = plan_conflicts(status_rows)
        fields = []
        for row in active:
            mark = DEP_MARKS.get(row.colour, "\u2713")
            fields.append((
                "Conflicts" if not fields else "",
                ChipCell([("%s %s" % (mark, row.ident or row.name), row.colour)],
                         dep_note(row.text)), {}))
        opened = self._conflict_expanded.get(str(mod_id), set())
        for family in families:
            chips = []
            for row in family.rows:
                mark = DEP_MARKS.get(row.colour, "\u2713")
                chips.append((
                    "%s %s" % (mark, row.ident or row.name),
                    "%s \u2014 %s" % (row.ref or row.name, row.text),
                    row.colour))
            cell = ConflictGroupCell(
                family.label, len(family.rows), chips,
                expanded=family.key in opened,
                on_toggle=lambda checked, key=family.key:
                self._toggle_conflict_group(mod_id, key, checked))
            fields.append((
                "Conflicts" if not fields else "", cell, {}))
        return fields

    @staticmethod
    def _dep_fields(title, status_rows, empty):
        # rule rows -> one chip line per reference
        if not status_rows:
            return [(title, empty, {"placeholder": True})]
        fields = []
        for index, row in enumerate(status_rows):
            name, text, colour, ident = row
            mark = DEP_MARKS.get(colour, "\u2713")
            fields.append((title if index == 0 else "",
                           ChipCell([("%s %s" % (mark, ident or name), colour)],
                                    dep_note(text)), {}))
        return fields

    def _load_order_text(self, rule):
        if rule is None or not (rule.load_after or rule.load_before):
            return "No rules"
        _installed, enabled, rules, aliases, folders = self._rules_snapshot()
        parts = []
        if rule.load_after:
            parts.append("loads after " + self._rule_names(
                rule.load_after, rules, aliases, enabled, folders))
        if rule.load_before:
            parts.append("loads before " + self._rule_names(
                rule.load_before, rules, aliases, enabled, folders))
        return "; ".join(parts)

    # tree
    def switch_view(self, mode):
        self.view_mode = mode
        self.list_button.setChecked(mode == "list")
        self.tree_button.setChecked(mode == "tree")
        if mode == "list":
            self.view_stack.setCurrentWidget(self.list_scroll)
        else:
            self.view_stack.setCurrentWidget(self.tree)
            if self.mode == "recomp":
                self.populate_recomp_tree()
            else:
                self.populate_mod_tree()

    def _build_emulator_tree_data(self):
        conflicts = self.emulator.conflicts
        mod_files = self.emulator.mod_files
        current_ids = self._order_ids()
        order_index = {name: i for i, name in enumerate(current_ids)}
        all_mod_ids = set(current_ids)

        file_status = {}
        for mod_id in current_ids:
            enabled = self._is_mod_enabled(mod_id)
            for rel_path in (mod_files.get(mod_id, set()) or set()):
                if rel_path not in file_status:
                    file_status[rel_path] = {
                        "mods": [], "enabled_mods": [], "disabled_mods": [],
                        "conflict": False, "enable_conflict": False,
                    }
                info = file_status[rel_path]
                info["mods"].append(mod_id)
                if enabled:
                    info["enabled_mods"].append(mod_id)
                else:
                    info["disabled_mods"].append(mod_id)
                # rivals for this path
                rivals = (conflicts.get(mod_id) or {}).get(rel_path) or ()
                if enabled and any(name in all_mod_ids and self._is_mod_enabled(name)
                                   for name in rivals):
                    info["conflict"] = True
                    info["enable_conflict"] = True

        enabled_ids = [m for m in current_ids if self._is_mod_enabled(m)]
        entries = []
        for rel_path, info in file_status.items():
            active = info["enabled_mods"]
            if not active:
                tag = "disabled"
                status = i18n.t("tree.status.disabled_mod_off")
                winner = info["disabled_mods"][0] if info["disabled_mods"] else None
            elif info["enable_conflict"]:
                tag = "conflict"
                winner = min(active, key=lambda m: order_index.get(m, 10_000))
                status = i18n.t("tree.status.load_order_conflict")
            else:
                tag = "safe"
                winner = active[0]
                status = i18n.t("tree.status.no_conflict")
            entries.append({
                "file": rel_path,
                "tag": tag,
                "status": status,
                "winner": winner,
                "order": order_index.get(winner, 10_000),
            })
        entries.sort(key=lambda item: (FILE_TAG_PRIORITY.get(item["tag"], 9),
                                       item["file"].lower()))

        grouped = {}
        for entry in entries:
            grouped.setdefault(entry["tag"], []).append(entry)

        # one node per mod
        root_entries = []
        for mod_id in enabled_ids:
            children = [item for tag in ("conflict", "safe")
                        for item in grouped.get(tag, ()) if item["winner"] == mod_id]
            if not children:
                continue
            conflicts_n = sum(1 for item in children if item["tag"] == "conflict")
            files_n = len(children)
            if conflicts_n:
                status = i18n.t("tree.file_count_conflicts",
                                count=files_n, conflicts=conflicts_n)
            else:
                status = i18n.t("tree.file_count", count=files_n)
            root_entries.append({
                "name": self.emulator.strip_prefix(mod_id),
                "mod": mod_id,
                "tag": "loaded",
                "status": status,
                "children": children,
            })
        orphans = [item for tag in ("conflict", "safe")
                   for item in grouped.get(tag, ()) if item["winner"] not in enabled_ids]
        for item in orphans:
            root_entries.append({
                "name": item["file"],
                "tag": item["tag"],
                "status": item["status"],
                "winner": item["winner"],
                "children": [],
            })

        disabled = grouped.get("disabled") or []
        if disabled:
            root_entries.append({
                "name": i18n.t("tree.disabled_mods"),
                "tag": "disabled",
                "status": i18n.t("tree.file_count", count=len(disabled)),
                "children": disabled,
            })

        if self.mode == "eden":
            cheat_entries = [{
                "name": name if on else i18n.t("tree.disabled_suffix",
                                               name=name),
                "tag": "cheat" if on else "disabled",
                "status": i18n.t("tree.status.cheat"),
                "special": True,
                "children": [],
            } for name, on in self.emulator.cheat_states().items()]
        else:
            cheat_entries = [{
                "name": i18n.t(
                    "tree.ryujinx_enabled_cheats",
                    name=self.emulator.strip_prefix(
                        self.emulator.special_cheats_folder_name)),
                "tag": "loaded",
                "status": i18n.t("tree.status.special_cheats"),
                "children": [],
            }] if self.emulator.special_cheats_folder_name else []

            for mod_id in self.emulator.cheat_only_mods:
                if mod_id in current_ids:
                    cheat_entries.append({
                        "name": i18n.t(
                            "tree.cheat_only",
                            name=self.emulator.strip_prefix(mod_id)),
                        "tag": "cheat",
                        "status": self.emulator.strip_prefix(mod_id),
                        "special": True,
                        "children": [],
                    })
        return root_entries + cheat_entries

    def populate_mod_tree(self):
        self.tree.clear_items()
        try:
            data = self._build_emulator_tree_data()
        except Exception:
            traceback.print_exc()
            return
        enabled_children = [d for d in data if not d.get("special")]
        numbers = self._load_numbers()
        for entry in data:
            special = entry.get("special")
            name = entry["name"]
            number = numbers.get(entry.get("mod"))
            if number is not None:
                name = "%d  %s" % (number, name)
            top = self.tree.add_item(None, name,
                                     "" if special else entry["status"],
                                     entry["tag"])
            for child in entry.get("children", []):
                self.tree.add_item(top, child["file"], child["status"],
                                   child["tag"])
            if entry["tag"] == "loaded" and entry["children"]:
                top.setExpanded(True)
            elif entry["tag"] == "disabled":
                top.setExpanded(False)
        for index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(index)
            if item.childCount() == 0:
                item.setExpanded(False)

    def populate_recomp_tree(self):
        self.tree.clear_items()
        analyzer = self.recomp
        view = self._recomp_conflict_view()
        index_of = self._recomp_order_index()

        numbers = self._load_numbers()
        for clean_name, data in analyzer.get_ordered_mods():
            if not data.get("has_romfs"):
                continue
            enabled = self.mod_enabled.get(clean_name, True)
            conflicts = view.get(clean_name, {})
            overridden = False
            overridden_by = False
            for rel_path, cell in conflicts.items():
                for other in cell["rivals"]:
                    if (index_of.get(other, 10_000)
                            > index_of.get(clean_name, 10_000)):
                        overridden = True
                    else:
                        overridden_by = True
            if not enabled:
                tag, status = "disabled", i18n.t("tree.status.disabled")
            elif overridden:
                tag, status = "loser", i18n.t("tree.status.overridden")
            elif overridden_by:
                tag, status = "winner", i18n.t("tree.status.wins")
            else:
                tag, status = "loaded", i18n.t("tree.status.loaded")
            name = clean_name
            if numbers.get(clean_name):
                name = "%d  %s" % (numbers[clean_name], name)
            top = self.tree.add_item(None, name, status, tag)
            for rel_path in sorted(conflicts)[:50]:
                cell = conflicts[rel_path]
                winner = self._recomp_latest(
                    [clean_name] + cell["rivals"], index_of)
                rel_item = self.tree.add_item(
                    top, rel_path, "vs " + ", ".join(cell["rivals"])[:40],
                    "winner" if winner == clean_name else "loser")
                for key, key_rivals in list(cell["entries"].items())[:6]:
                    if key is None or not key_rivals:
                        continue
                    key_winner = self._recomp_latest(
                        [clean_name] + key_rivals, index_of)
                    rivals_text = ", ".join(key_rivals)[:30]
                    if key_winner == clean_name:
                        key_status = i18n.t("tree.you", rivals=rivals_text)
                    else:
                        key_status = i18n.t("tree.rival", name=key_winner,
                                            rivals=rivals_text)
                    self.tree.add_item(
                        rel_item, "  " + self._entry_label(key), key_status,
                        "winner" if key_winner == clean_name else "loser")
            top.setExpanded(bool(conflicts))

        for entry in analyzer.plugins:
            tag = "loaded" if entry["enabled"] else "disabled"
            self.tree.add_item(None,
                               i18n.t("tree.plugin",
                                      name=self._plugin_name(entry)),
                               entry["mod"], tag)
        for entry in analyzer.patches:
            tag = "loaded" if entry["enabled"] else "disabled"
            self.tree.add_item(None,
                               i18n.t("tree.patch", name=entry["filename"]),
                               entry["mod"], tag)
        for clean_name in sorted(analyzer.cheats):
            enabled = analyzer.cheats[clean_name].get("enabled", True)
            self.tree.add_item(
                None, i18n.t("tree.cheat", name=clean_name),
                i18n.t("details.enabled") if enabled
                else i18n.t("details.disabled"),
                "cheat" if enabled else "disabled")
        for name in sorted(analyzer.modules, key=str.lower):
            enabled = self.module_enabled.get(
                name, analyzer.modules[name].get("enabled"))
            self.tree.add_item(
                None, i18n.t("tree.module", name=name),
                i18n.t("details.enabled") if enabled
                else i18n.t("details.disabled"),
                "module" if enabled else "disabled")

    # importing
    def _on_paths_dropped(self, paths):
        if not paths:
            return
        self._begin_install([str(path) for path in paths])

    def _begin_install(self, items):
        # one gate for every entry point: a drop, the Import Mods dialog and
        # downloaded archives all have to notice a container that holds several
        # complete mods before anything is copied
        if self.current_state == "working" or not items:
            return
        if self._drop_context is not None:
            return  # the previous package is still being inspected
        items = [str(item) for item in items]
        self._drop_context = {"items": items}
        self._status("Checking the selected mods...")
        run_in_thread(self, self._inspect_drop, items,
                      on_done=self._on_drop_inspected,
                      on_error=self._on_drop_inspect_error)

    @staticmethod
    def _drop_looks_like_container(path):
        # cheap gate: a mod root holds content markers itself
        markers = {"romfs", "exefs", "nativnx", "arc", "scenes",
                   "engine_modules", "cheats"}
        try:
            entries = list(os.scandir(path))
        except OSError:
            return False
        if any(entry.is_file() and entry.name.lower().startswith("manifest.")
               for entry in entries):
            return False
        if any(entry.is_dir() and entry.name.lower() in markers
               for entry in entries):
            return False
        return sum(1 for entry in entries if entry.is_dir()) > 1

    @staticmethod
    def _inspect_drop(items):
        results = []
        for item in items:
            info = {"groups": [], "alternatives": False}
            try:
                if os.path.isdir(item):
                    if not DreamSortView._drop_looks_like_container(item):
                        results.append(info)
                        continue
                elif os.path.splitext(item)[1].lower() not in (".zip", ".7z"):
                    results.append(info)
                    continue
                groups = inspect_package_groups(item)
                if len(groups) > 1:
                    info["groups"] = groups
                    info["alternatives"] = groups_are_alternatives(groups)
            except Exception:
                pass  # the installer reports the real error
            results.append(info)
        return results

    def _on_drop_inspected(self, results):
        context = self._drop_context
        self._drop_context = None
        if self._closing or not context:
            return
        items = list(context["items"])
        chosen_groups = []
        for index, item in enumerate(items):
            info = results[index] if index < len(results) else None
            group = None
            if info and info.get("alternatives"):
                group = self._ask_drop_variant(item, info["groups"])
                if group is None:
                    self._status("Install cancelled.")
                    return
                if os.path.isdir(item) and group.get("member_prefix"):
                    # a folder drop: install only the chosen subtree
                    items[index] = os.path.join(
                        item, *[part for part in group["member_prefix"].split("/")
                                if part])
                    group = None
            chosen_groups.append(group)
        meta = None
        if any(chosen_groups):
            meta = {"batch_groups": [
                group or {"id": "__root__", "name": ROOT_GROUP_NAME,
                          "member_prefix": "", "install_kind": "mod"}
                for group in chosen_groups]}
        self._install_mod_items(items, meta)

    def _ask_drop_variant(self, item, groups):
        name = os.path.basename(str(item).rstrip("\\/")) or "this package"
        # nothing is the default answer to "which one"
        groups = [dict(group, default_enabled=False) for group in groups]
        dialog = GameBananaPackageDialog(
            {"name": name}, groups, self, single_selection=True,
            prompt="%s holds %d separate mods. Install which one?"
                   % (name, len(groups)))
        accepted = dialog.exec() == QDialog.Accepted
        selected = dialog.selected_groups
        dialog.deleteLater()
        if not accepted or not selected:
            return None
        return selected[0]

    def _on_drop_inspect_error(self, message):
        context = self._drop_context
        self._drop_context = None
        if self._closing:
            return
        # inspection is a convenience; let the installer speak for a bad file
        self._install_mod_items((context or {}).get("items") or [])

    def _install_mod_items(self, items, gb_meta=None):
        if not items:
            return
        if self.mode == "recomp":
            if not self.recomp.root_path:
                dialogs.error(self, i18n.t("error.title.install"), i18n.t("error.msg.select_recomp_folder"))
                return
            root = self._get_current_path()
            ok, message, _suggested = self.recomp.structure_status(root)
            if not ok:
                dialogs.error(self, i18n.t("error.title.install"), message)
                return
            target_dir = self.recomp.mods_path
        else:
            if not self.emulator.mods_path:
                dialogs.error(self, i18n.t("error.title.install"), i18n.t("error.msg.select_mods_folder"))
                return
            target_dir = self.emulator.mods_path
        try:
            os.makedirs(target_dir, exist_ok=True)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.install"), i18n.t("error.msg.create_mods_folder_failed", error=redact_path(str(exc))))
            return

        # the checks walk the whole drop, so they run off the UI thread
        groups_per_item = self._install_groups_per_item(items, gb_meta or {})
        self._install_context = {"items": list(items),
                                 "gb_meta": gb_meta or {},
                                 "target_dir": target_dir,
                                 "groups_per_item": groups_per_item}
        self.progress_header.setText("Checking Mods...")
        self.progress_detail.setText(
            "Reading archives, scripts and pack markers...")
        self.progress_bar.setRange(0, 0)
        self._set_state("working")
        run_in_thread(self, self._check_install_items,
                      self._install_context["items"],
                      self._arc_reference_root(), self.mode != "recomp",
                      self.mode,
                      self._install_context["groups_per_item"],
                      on_done=self._on_install_checked,
                      on_error=self._on_install_check_error)

    @staticmethod
    def _install_groups_per_item(items, gb_meta):
        # the group choice _build_install_jobs will install
        batch = gb_meta.get("batch_groups") or []
        selected = gb_meta.get("selected_groups") or []
        groups = []
        for index in range(len(items)):
            if batch and index < len(batch):
                groups.append([batch[index]])
            else:
                groups.append(list(selected))
        return groups

    @staticmethod
    def _check_install_items(items, reference_root, check_trimmed, mode,
                             groups_per_item):
        # full trees and every .arc header, the slow part of a drop
        pack_hits = packs.scan_inputs(items)
        result = {"scripts": scan_paths(items),
                  "packs": pack_hits,
                  "pack_errors": [packs.pixelpack_error(h)
                                  for h in pack_hits],
                  "trimmed": [],
                  "forge": []}
        if check_trimmed:
            result["trimmed"] = trimmed_arcs.scan_paths(items, reference_root)
        if mode == "recomp":
            result["forge"] = DreamSortView._forge_install_hits(
                items, groups_per_item)
        return result

    @staticmethod
    def _forge_install_hits(items, groups_per_item):
        # anything that would put the Switch loader under mods/
        hits = []
        for index, item in enumerate(items):
            groups = (groups_per_item[index]
                      if index < len(groups_per_item or ()) else [])
            for group in groups or (None,):
                if (group or {}).get("install_kind") == "module":
                    continue
                if rules_forge.blocks_install(
                        "recomp", item,
                        (group or {}).get("member_prefix") or "",
                        (group or {}).get("member_paths")):
                    hits.append(os.path.basename(
                        str(item).rstrip("\\/")) or str(item))
                    break
        return hits

    def _on_install_checked(self, result):
        if self._closing:
            return
        context = self._install_context
        if not context:
            self._set_state("idle")
            return
        if result.get("forge"):
            app_logging.warning("Blocked Forge install on Recomp: %s",
                                ", ".join(result["forge"]))
            dialogs.warn(
                self, i18n.t("error.title.forge_on_recomp"),
                i18n.t("error.msg.forge_on_recomp", warning=rules_forge.RECOMP_WARNING))
            self._cancel_install(
                "Install blocked: %s" % rules_forge.RECOMP_WARNING)
            return
        if result.get("scripts") and not dialogs.ScriptRiskDialog.ask(
                self, result["scripts"]):
            self._cancel_install(
                "Install cancelled: the mod ships script files.")
            return
        if result.get("trimmed") and not dialogs.TrimmedArcDialog.ask(
                self, result["trimmed"]):
            self._cancel_install(
                "Install cancelled: the mod ships trimmed .arc files.")
            return
        context["trimmed_items"] = {str(hit.get("item") or "")
                                    for hit in result.get("trimmed") or ()}
        if result.get("packs") and not dialogs.PackWarningDialog.ask(
                self, result["packs"]):
            # the 1337 line is shown in the status bar
            self._cancel_install(str(result["pack_errors"][0]))
            return
        self._install_context = None
        context["allow_scripts"] = bool(result.get("scripts"))
        try:
            self._build_install_jobs(context)
        except Exception as exc:
            self._cancel_install("")
            dialogs.error(self, i18n.t("error.title.install"), str(exc))

    def _on_install_check_error(self, message):
        self._install_context = None
        self._cancel_install("")
        dialogs.error(self, i18n.t("error.title.install"), message)

    def _cancel_install(self, status=""):
        self._install_context = None
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self._set_state("idle")
        if status:
            self._status(status)

    def _build_install_jobs(self, context):
        items = context["items"]
        gb_meta = context["gb_meta"]
        target_dir = context["target_dir"]
        record = gb_meta.get("record")
        profile = gb_meta.get("profile") or {}
        update_dir = gb_meta.get("update_dir")
        if update_dir and not os.path.isdir(update_dir):
            raise FileNotFoundError("The mod folder to update was not found.")
        payloads = gb_meta.get("batch_payloads") or []
        # a batch of whole mods stays a batch of folders: folding them into
        # one would bury every mod behind the first one's manifest
        separate = (bool(payloads) and not update_dir
                    and batch_holds_separate_mods(
                        gb_meta.get("batch_groups") or []))
        used_names = set()
        jobs = []
        handled = False
        for item_index, item in enumerate(items):
            item = item.strip().strip('"')
            payload = (payloads[item_index]
                       if separate and item_index < len(payloads) else None)
            item_record = (payload or {}).get("record") or record
            if not os.path.exists(item):
                dialogs.error(self, i18n.t("error.title.install"), i18n.t("error.msg.path_not_found", path=redact_path(item)))
                continue
            base = os.path.basename(item.rstrip("\\/"))
            lower = base.lower()
            if os.path.isfile(item) and lower.endswith(".txt"):
                if self.mode == "recomp":
                    self._install_recomp_cheat_txt(item)
                elif self.mode == "eden":
                    self._install_eden_cheat_txt(item)
                else:
                    self.import_cheat_file(item)
                handled = True
                continue
            extension = os.path.splitext(base)[1].lower()
            if self.mode == "recomp":
                pack = self._recomp_cheat_archive_pack(item)
                if pack:
                    if not dialogs.confirm(
                            self, "Cheat Pack",
                            "%s holds %d cheat .txt file%s.\n\nInstall them "
                            "into cheats/ instead of mods/?"
                            % (base, len(pack), "" if len(pack) == 1 else "s")):
                        continue
                    for member, text in sorted(pack.items()):
                        self._save_recomp_cheat_pack(
                            member, text, member, refresh=False)
                    handled = True
                    continue
            if extension == ".7z" and not PY7ZR_SUPPORT:
                dialogs.error(self, i18n.t("error.title.install"),
                              i18n.t("error.msg.install_py7zr"))
                continue
            stem = os.path.splitext(base)[0]
            kind = ("zip" if extension == ".zip" else
                    "7z" if extension == ".7z" else
                    "rar" if extension == ".rar" else "copy_tree")
            if self.mode == "recomp":
                dest_name = re.sub(r"^\d+_", "", stem).strip()
                if not dest_name:
                    continue
            else:
                dest_name = stem
            batch_groups = gb_meta.get("batch_groups")
            groups = ([batch_groups[item_index]] if batch_groups else
                      gb_meta.get("selected_groups")) or [{
                "id": "__root__", "name": ROOT_GROUP_NAME,
                "member_prefix": "",
                "install_kind": "mod",
            }]
            for group in groups:
                install_kind = group.get("install_kind", "mod")
                if install_kind == "unknown":
                    raise ValueError(
                        "Choose whether this GameBanana content is a mod or "
                        "a Recomp Module before installing.")
                if install_kind == "module" and self.mode != "recomp":
                    raise ValueError(
                        "Recomp Modules can only be installed in MHGU Recomp "
                        "mode.")
                group_record = dict(item_record) if item_record else None
                if group_record is not None:
                    # a fresh install re-decides this; only _on_install_finished
                    # sets it back when the new files are trimmed
                    group_record.pop("trimmed", None)
                group_id = str(group.get("id") or "__root__")
                group_name = root_group_label(profile, group)
                if group_record and group_record.get("gb_mod_id"):
                    group_record["gb_group_id"] = group_id
                    group_record["gb_group_name"] = group_name

                group_target = (self.recomp.engine_modules_path
                                if install_kind == "module"
                                else target_dir)
                module_name = str(group.get("module_name") or "")
                if install_kind == "module" and not module_name:
                    raise ValueError(
                        "Could not determine the Recomp Module name from "
                        "this archive.")
                if update_dir and os.path.isdir(update_dir):
                    commit_target = os.path.dirname(update_dir)
                    commit_name = os.path.basename(update_dir)
                elif install_kind == "module":
                    commit_target = group_target
                    commit_name = module_name
                    destination = os.path.join(group_target, commit_name)
                    if os.path.exists(destination) and not dialogs.confirm(
                            self, "Recomp Module Already Exists",
                            "Recomp Module '%s' already exists.\n\n"
                            "Overwrite it?" % commit_name):
                        continue
                else:
                    commit_target = group_target
                    profile_name = profile.get("name") or dest_name
                    display_name = profile_name
                    if not is_root_group(group) and not group.get("exclusive"):
                        display_name = "%s - %s" % (display_name, group_name)
                    if separate:
                        display_name = separate_mod_name(
                            profile_name, display_name, group, used_names)
                        used_names.add(sanitize_name(display_name))
                    commit_name = display_name
                    destination = os.path.join(group_target, commit_name)
                    if os.path.exists(destination):
                        if not dialogs.confirm(
                                self, "Content Already Exists",
                                "'%s' already exists.\n\nOverwrite it?"
                                % commit_name):
                            continue

                staging = tempfile.mkdtemp(
                    prefix=STAGING_PREFIX, dir=target_dir)
                self._install_staging.append(staging)
                jobs.append({
                    "kind": kind,
                    "src": item,
                    "dest": staging,
                    "label": commit_name,
                    "entry_id": ((payload or {}).get("entry_id")
                                 or gb_meta.get("entry_id")),
                    "trimmed": (install_kind != "module"
                                and item in (context.get("trimmed_items")
                                             or ())),
                    "require_manifest": (
                        # gamebanana archives have to carry a manifest, a
                        # github release is whatever the author attached
                        bool(item_record and item_record.get("gb_mod_id"))
                        and install_kind != "module"),
                    "allow_scripts": bool(context.get("allow_scripts")),
                    "member_prefix": group.get("member_prefix") or "",
                    "member_paths": group.get("member_paths"),
                    "allow_module": install_kind == "module",
                    "generate_manifest": bool(
                        group.get("generate_manifest")),
                    "commit": {
                        "target_dir": commit_target,
                        "dest_name": commit_name,
                        "install_kind": install_kind,
                        "forbid_forge": self.mode == "recomp",
                        "module_name": module_name,
                        "manifest_metadata": (
                            generated_manifest_metadata(
                                {**profile, "version": (
                                    (gb_meta.get("file") or {}).get("version")
                                    or profile.get("version", ""))}, group,
                                (gb_meta.get("file") or {}).get("id"))
                            if group.get("generate_manifest")
                            and install_kind != "module" else None),
                        "record": group_record,
                        "display_name": "" if update_dir else commit_name,
                        "replace_existing": bool(update_dir),
                    },
                })

        if gb_meta.get("batch_payloads") and jobs and not separate:
            if len(jobs) != len(items):
                raise ValueError("Every selected update archive must be installed.")
            if any(job["commit"]["install_kind"] != jobs[0]["commit"]["install_kind"]
                   for job in jobs):
                raise ValueError("Update content types do not match.")
            staging = tempfile.mkdtemp(prefix=STAGING_PREFIX, dir=target_dir)
            self._install_staging.append(staging)
            combined = dict(jobs[0])
            combined["kind"] = "combined"
            combined["dest"] = staging
            combined["components"] = jobs
            combined["entry_ids"] = [
                item.get("entry_id") for item in gb_meta["batch_payloads"]]
            combined["trimmed"] = any(job.get("trimmed") for job in jobs)
            combined["generate_manifest"] = any(
                job.get("generate_manifest") for job in jobs)
            jobs = [combined]

        if not jobs:
            if handled:
                # cheats landed directly; read them once the overlay is gone
                self._cancel_install("")
                self.run_scan()
            else:
                self._cancel_install("Nothing to install.")
            return
        self.progress_header.setText("Installing Mods...")
        self.progress_detail.setText("Preparing...")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        worker = InstallWorker(jobs)
        run_worker(self, worker,
                   on_done=self._on_install_finished,
                   on_error=self._on_install_error,
                   on_progress=self._on_install_progress)

    def _on_install_progress(self, message):
        total = max(message.get("total", 1), 1)
        index = message.get("index", 1)
        fraction = message.get("fraction")
        if fraction is None:
            fraction = index / total
        self.progress_bar.setValue(int(min(max(fraction, 0.0), 1.0) * 100))
        self.progress_detail.setText("Installing %s (%d/%d)"
                                     % (message.get("text", ""), index, total))

    def _on_install_finished(self, payload):
        installed = len(payload.get("done", []))
        mismatched = []
        for job in payload.get("done", []):
            if is_mode_mismatch(self.mode, job.get("layout_kind")):
                mismatched.append(job.get("label", ""))
        self._install_staging = []
        self._set_state("idle")
        errors = payload.get("errors") or []
        service = getattr(self.window(), "gb_service", None)
        for job in payload.get("done", []):
            entry_ids = job.get("entry_ids") or [job.get("entry_id")]
            if service is not None:
                for entry_id in entry_ids:
                    if entry_id is not None:
                        service.mark_installed(entry_id)
        # remember trimmed arcs so emulator rules keep asking for the plugin
        for job in payload.get("done", []):
            dest = job.get("final_dest") or ""
            if not job.get("trimmed") or not dest or not os.path.isdir(dest):
                continue
            record = read_record(dest) or {}
            if not record.get("trimmed"):
                record["trimmed"] = True
                write_record(dest, record)
        if errors:
            dialogs.error(self, i18n.t("error.title.install_failed"), "\n\n".join(errors))
            self.run_scan()
        if mismatched:
            dialogs.warn(self, i18n.t("error.title.mode_mismatch"),
                         i18n.t("error.msg.mode_mismatch", mods=", ".join(m for m in mismatched if m)))
        if installed:
            self._status("Installed %d mod%s. Refreshing..."
                         % (installed, "" if installed == 1 else "s"))
            self.run_scan()
        elif not errors:
            self._status("Nothing was installed.")

    def _on_install_error(self, error_text):
        # the next scan sweeps whatever is left in staging
        self._install_staging = []
        self._set_state("idle")
        dialogs.error(self, i18n.t("error.title.install_failed"), error_text)
        self.run_scan()

    def _install_downloaded(self, archive, meta):
        # archive handed over by the gb service
        if self._emulator_running():
            dialogs.warn(self, i18n.t("error.title.emulator_running"),
                         i18n.t("error.msg.close_emulator_install"))
            return
        if not archive or not os.path.exists(archive):
            dialogs.error(self, i18n.t("error.title.install"), i18n.t("error.msg.downloaded_archive_missing"))
            return
        batch = meta.get("batch_payloads")
        self._install_mod_items(
            [item["archive"] for item in batch] if batch else [archive],
            gb_meta=meta)

    # gamebanana hooks
    def _mod_record(self, mod_id):
        module_id = str(mod_id)
        if module_id.startswith(ENGINE_MODULE_UPDATE_PREFIX):
            module_id = module_id[len(ENGINE_MODULE_UPDATE_PREFIX):]
            path = self._module_folder(module_id)
        else:
            path = (self._module_folder(module_id)
                    if self.mode == "recomp"
                    and module_id in self.recomp.modules
                    else self._mod_folder(module_id))
        if not path or not os.path.isdir(path):
            return None
        return update_record(path)

    def _open_gb_page(self, mod_id):
        record = self._mod_record(mod_id)
        if record and record.get("page_url"):
            webbrowser.open(record["page_url"])

    def _link_gb(self, mod_id):
        path = self._mod_folder(mod_id)
        if not path or not os.path.isdir(path):
            return
        url = dialogs.ask_text(self, "Link to GameBanana",
                               "Paste the mod's GameBanana page link:")
        if not url:
            return
        parsed = parse_link(url)
        if not parsed:
            dialogs.error(self, i18n.t("error.title.link_failed"),
                          i18n.t("error.msg.gamebanana_link_invalid"))
            return
        client = GameBananaClient()

        def fetch():
            return client.fetch_profile(parsed["mod_id"])

        def done(profile):
            file = pick_installable_file(profile, None)
            record = build_record(
                parsed["mod_id"], file["id"] if file else "",
                file["name"] if file else "",
                file.get("md5", "") if file else "",
                file.get("date", "") if file else "",
                profile.get("version", ""), known_ids_for(profile))
            write_record(path, record)
            self._status("Linked to '%s'." % profile.get("name", mod_id))
            self.run_scan()

        run_in_thread(self, fetch, on_done=done,
                      on_error=lambda exc: dialogs.error(
                          self, i18n.t("error.title.link_failed"), str(exc)))

    def _check_update(self, mod_id):
        record = self._mod_record(mod_id)
        has_gb = bool(record and record.get("gb_mod_id"))
        has_gh = bool(github_records.source(record))
        if not has_gb and not has_gh:
            dialogs.info(self, "Updates",
                         "This mod has no GameBanana page or GitHub release "
                         "linked yet.")
            return
        if has_gb:
            self.check_updates(force=True, only=record.get("gb_mod_id"))
        if has_gh:
            source = github_records.source(record)
            self.check_github_updates(
                force=True,
                only=("%s/%s" % (source["owner"], source["repo"])).lower())

    def _update_mod(self, mod_id, file_id=None, queue_update=False):
        record = self._mod_record(mod_id)
        if not record or not record.get("gb_mod_id"):
            dialogs.info(self, "GameBanana",
                         "This mod is not linked to a GameBanana page yet.")
            return
        if self._emulator_running():
            dialogs.warn(self, i18n.t("error.title.emulator_running"),
                         i18n.t("error.msg.close_emulator_update"))
            return
        update_id = str(mod_id)
        module_update = update_id.startswith(ENGINE_MODULE_UPDATE_PREFIX)
        module_id = (update_id[len(ENGINE_MODULE_UPDATE_PREFIX):]
                     if module_update else update_id)
        existing = (self._module_folder(module_id)
                    if (module_update or (self.mode == "recomp"
                                          and module_id in self.recomp.modules))
                    else self._mod_folder(module_id))
        if not existing or not os.path.isdir(existing):
            dialogs.error(self, i18n.t("error.title.update"), i18n.t("error.msg.mod_folder_missing"))
            return
        service = getattr(self.window(), "gb_service", None)
        if service is None:
            return
        self._status("Updating '%s'..." % mod_id)
        context = {"update_mod_id": update_id,
                   "update_dir": existing,
                   "update_mode": self.mode,
                   "update_root": self._updates_root(),
                   "queue_update": queue_update,
                   "always_replace": bool(
                       self.window().updater.prefs.get("always_replace", False)),
                   "want_file_id": ("" if isinstance(file_id, list)
                                    else str(file_id or "")),
                   **({"want_file_ids": file_id}
                      if isinstance(file_id, list) else {}),
                   "gb_group_id": str(record.get("gb_group_id") or "")}
        if file_id is None:
            # row-menu update: stay on the part this folder came from
            wanted = {"id": str(record.get("gb_file_id") or ""),
                      "filename": record.get("filename") or ""}
            if wanted["id"] or wanted["filename"]:
                context["want_files"] = [wanted]
        service.install_from_url(
            record.get("page_url") or page_url(record["gb_mod_id"]),
            context=context)

    def _link_github(self, mod_id):
        # a repo or a release link, the tag we install is the one recorded
        path = self._mod_folder(mod_id)
        if not path or not os.path.isdir(path):
            return
        text = dialogs.ask_text(
            self, "Link to GitHub",
            "Paste the repository link (github.com/owner/repo):")
        if not text:
            return
        parsed = parse_repo(text)
        if not parsed:
            dialogs.error(self, i18n.t("error.title.link_failed"),
                          i18n.t("error.msg.github_repo_link_invalid"))
            return
        github = getattr(self.window(), "github", None)
        client = GitHubClient(getattr(github, "token", ""))

        def fetch():
            # failures come back as text, the thread wrapper reports tracebacks
            try:
                release, _meta = client.latest_release(
                    parsed["owner"], parsed["repo"], force=True)
            except GitHubError as exc:
                return {"error": str(exc)}
            return {"release": release}

        def done(result):
            if result.get("error"):
                dialogs.error(self, i18n.t("error.title.link_failed"), result["error"])
                return
            release = result["release"]
            asset = pick_github_asset(release, "")
            if asset is None:
                dialogs.error(
                    self, i18n.t("error.title.link_failed"),
                    i18n.t("error.msg.no_installable_asset"))
                return
            github_records.link(path, parsed["owner"], parsed["repo"],
                                release.get("tag", ""),
                                asset["name"])
            self._status("Linked to %s/%s at %s."
                         % (parsed["owner"], parsed["repo"],
                            release.get("tag", "") or "the newest release"))
            self.run_scan()

        run_in_thread(self, fetch, on_done=done,
                      on_error=lambda _exc: dialogs.error(
                          self, i18n.t("error.title.link_failed"),
                          i18n.t("error.msg.github_unreachable")))

    def _unlink_github(self, mod_id):
        path = self._mod_folder(mod_id)
        if path and github_records.unlink(path):
            self._status("Removed the GitHub link for '%s'." % mod_id)
            self.run_scan()

    def _check_github_update(self, mod_id):
        source = github_records.source(self._mod_record(mod_id))
        if not source:
            dialogs.info(self, "GitHub",
                         "This mod has no GitHub release linked yet.")
            return
        self.check_github_updates(
            force=True,
            only=("%s/%s" % (source["owner"], source["repo"])).lower())

    def _update_from_github(self, mod_id):
        # same download + install path as gamebanana, different record
        github = getattr(self.window(), "github", None)
        if github is None:
            return
        if self._emulator_running():
            dialogs.warn(self, i18n.t("error.title.emulator_running"),
                         i18n.t("error.msg.close_emulator_update"))
            return
        existing = self._mod_folder(mod_id)
        if not existing or not os.path.isdir(existing):
            dialogs.error(self, i18n.t("error.title.update"), i18n.t("error.msg.mod_folder_missing"))
            return
        plan = github.prepare_install(mod_id)
        if not plan:
            dialogs.info(self, "GitHub",
                         "No GitHub release is pending for this mod.")
            return
        plan["record"] = github_records.keep_gamebanana(existing,
                                                        plan["record"])
        plan["context"].update(
            update_dir=existing, update_mode=self.mode,
            update_root=self._updates_root(),
            always_replace=bool(
                self.window().updater.prefs.get("always_replace", False)))
        service = getattr(self.window(), "gb_service", None)
        if service is None:
            return
        self._status("Updating '%s' from GitHub..." % mod_id)
        service.install_archive(**plan)

    def _update_from_list(self, source, folder_id, file_id="", queue_update=False):
        # the updates dialog reports the row it acted on
        if source == "github":
            self._update_from_github(folder_id)
        else:
            self._update_mod(folder_id, file_id, queue_update)

    def check_updates(self, force=True, only=None):
        # refresh the badges, force ignores the 24h gate
        updater = getattr(self.window(), "updater", None)
        root = self._updates_root()
        if updater is None or not root:
            if force:
                self._status("Select a mods folder first.")
            return
        busy = updater.busy()
        started = updater.check(self.mode, root, self._update_records(),
                                force=force, only=only)
        if force and not started:
            if busy:
                self._status("An update check is already running.")
            else:
                self._status("Nothing to check on GameBanana right now.")
        elif force:
            self._status("Checking GameBanana for updates...")

    def _maybe_check_updates(self):
        # after a scan, at most once per day
        self.check_updates(force=False)
        self.check_github_updates(force=False)

    def check_github_updates(self, force=True, only=None):
        # the release side, only for mods with a repo in their sidecar
        github = getattr(self.window(), "github", None)
        root = self._updates_root()
        if github is None or not root:
            if force:
                self._status("Select a mods folder first.")
            return
        busy = github.busy()
        started = github.check(self.mode, root, self._github_records(),
                               force=force, only=only)
        if force and not started:
            if busy:
                self._status("A GitHub check is already running.")
            else:
                self._status("Nothing to check on GitHub right now.")
        elif force:
            self._status("Checking GitHub for updates...")

    def _update_records(self):
        folders = {}
        if self.mode == "recomp":
            folders.update({
                mod_id: self._mod_folder(mod_id)
                for mod_id in self.recomp.mods
            })
            for mod_id in self.recomp.modules:
                folders[ENGINE_MODULE_UPDATE_PREFIX + mod_id] = (
                    self._module_folder(mod_id))
        else:
            for mod_id in self._rows_by_id:
                folders[mod_id] = self._mod_folder(mod_id)
        return gamebanana_records(folders)

    def _github_records(self):
        # rows that carry a github release source
        records = {}
        for mod_id in list(self.mod_rows):
            folder = self._mod_folder(mod_id)
            record = read_record(folder) if folder else None
            if github_records.source(record):
                records[mod_id] = record
        return records

    def _updates_root(self):
        if self.mode == "recomp":
            return self.recomp.root_path or ""
        return self.emulator.mods_path or ""

    def refresh_update_badges(self):
        # every mode shows the same badges from the merged update view
        updater = getattr(self.window(), "updater", None)
        github = getattr(self.window(), "github", None)
        states = update_overview.badges(
            (updater.items if updater is not None else {}) or {},
            (github.items if github is not None else {}) or {})
        for mod_id, row in self.mod_rows.items():
            text, kind = states.get(mod_id, ("", "none"))
            if hasattr(row, "set_badge"):
                row.set_badge(text, kind)
        for mod_id, row in self.module_rows.items():
            text, kind = states.get(
                ENGINE_MODULE_UPDATE_PREFIX + mod_id, ("", "none"))
            if hasattr(row, "set_badge"):
                row.set_badge(text, kind)
        self._refresh_updates_btn()

    def _refresh_updates_btn(self):
        # the button opens the list, so both sources count here
        updater = getattr(self.window(), "updater", None)
        github = getattr(self.window(), "github", None)
        counts = update_overview.counts(
            (updater.items if updater is not None else {}) or {},
            (github.items if github is not None else {}) or {})
        pending = counts.get("updates", 0)
        if pending:
            self.updates_btn.setText(
                i18n.t("shell.updates_badge", count=pending))
        else:
            self.updates_btn.setText(i18n.t("shell.check_updates"))
        linked = counts.get("linked", 0)
        self.updates_btn.setToolTip(
            i18n.t("shell.check_updates.linked", count=linked))

    def show_updates(self):
        updater = getattr(self.window(), "updater", None)
        if updater is None:
            return
        github = getattr(self.window(), "github", None)
        dialog = dialogs.UpdatesDialog(
            self, updater,
            check=lambda: (self.check_updates(True),
                           self.check_github_updates(True)),
            github=github)
        dialog.exec()
        requests = dialog.requests
        dialog.deleteLater()
        for request in requests:
            self._update_from_list(*request, queue_update=len(requests) > 1)
        self.refresh_update_badges()

    def _sweep_staging(self):
        # clean leftovers before the next scan; deletion runs in the
        # background so a 2 GB staging tree cannot stall the scan
        if self.mode == "recomp":
            dirs = [self.recomp.mods_path] if self.recomp.mods_path else []
        else:
            dirs = [self.emulator.mods_path] if self.emulator.mods_path else []
        for directory in dirs:
            recover_interrupted(directory)
            threading.Thread(target=sweep_dir, args=(directory,),
                             daemon=True).start()

    def _emulator_running(self):
        if self.mode == "recomp":
            return any(is_process_running(n) for n in self.recomp.EXE_NAMES)
        names = ("ryujinx",) if self.mode == "ryujinx" else ("eden",)
        return any(is_process_running(n) for n in names)

    def import_mods_popup(self):
        kind, items = dialogs.ImportModsDialog.ask(self)
        if kind is None or not items:
            return
        self._begin_install(items)

    def open_gamebanana_catalog(self):
        self.window().open_gamebanana_catalog()

    # cheats
    def _parse_cheat_blocks(self, text):
        blocks = {}
        current = None
        buffer = []
        for line in str(text).splitlines():
            match = re.match(r"^\[([^\]]+)\]", line.strip())
            if match:
                if current is not None:
                    blocks[current] = "\n".join(buffer).strip()
                current = match.group(1).strip()
                buffer = [line]
            elif current is not None:
                buffer.append(line)
        if current is not None:
            blocks[current] = "\n".join(buffer).strip()
        return blocks

    def _merge_cheat_blocks(self, text, source_label, raw_mod_name, build_id=None):
        if not self.emulator.mods_path:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.select_mods_folder"))
            return
        blocks = self._parse_cheat_blocks(text)
        if not blocks:
            dialogs.error(self, i18n.t("error.title.cheats"),
                          i18n.t("error.msg.no_cheat_blocks", source=source_label))
            return
        if self.mode == "eden":
            self._write_eden_cheat_folders(blocks, source_label)
            return
        # ryujinx wants one build-id file
        target_dir = os.path.join(self.emulator.mods_path, "cheats")
        try:
            os.makedirs(target_dir, exist_ok=True)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.cheats"),
                          i18n.t("error.msg.cheats_create_failed", error=exc))
            return

        build_id = build_id or self.emulator.preferred_cheat_build_id()
        path = os.path.join(target_dir, build_id + ".txt")
        text = ""
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as handle:
                    text = handle.read()
            except Exception as exc:
                dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.cheats_read_failed", path=redact_path(path), error=redact_path(str(exc))))
                return

        written = 0
        for name, code in blocks.items():
            body = (code if code.lstrip().startswith("[")
                    else "[%s]\n%s" % (name, code)).strip("\r\n") + "\n"
            sections = self.emulator.cheat_sections(text)
            match = next((section for section in sections
                          if section[0] == name), None)
            if match:
                tail = text[match[2]:]
                text = (text[:match[1]] + body
                        + ("\n" if tail and not tail.startswith("\n") else "")
                        + tail)
            else:
                if text and not text.endswith("\n\n"):
                    text += "\n" if text.endswith("\n") else "\n\n"
                text += body
            written += 1
        try:
            atomic_write_text(path, text)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.cheats_write_failed", path=redact_path(path), error=redact_path(str(exc))))
            return
        self._status("Merged %d cheat entr%s into %s."
                     % (written, "y" if written == 1 else "ies",
                        os.path.join("cheats", build_id + ".txt")))
        self.run_scan()

    def import_cheat_popup(self):
        if self.mode == "recomp":
            if not self.recomp.root_path:
                dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.select_recomp_folder"))
                return
            name, body = dialogs.ImportCheatDialog.ask(self)
            if body is None:
                return
            self._save_recomp_cheat_pack(
                name or "Imported Cheat", body, "the paste box")
            return
        if not self.emulator.mods_path:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.select_mods_folder"))
            return
        name, body = dialogs.ImportCheatDialog.ask(self)
        if body is None:
            return
        if name and not re.match(r"^\[", body):
            body = "[%s]\n%s" % (name, body)
        folder = self.emulator.special_cheats_folder_name or "cheats"
        self._merge_cheat_blocks(body, "the paste box", folder)

    def import_cheat_file(self, path):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                body = handle.read()
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.cheats_read_failed", path=redact_path(path), error=redact_path(str(exc))))
            return
        folder = self.emulator.special_cheats_folder_name or "cheats"
        stem = os.path.splitext(os.path.basename(path))[0].upper()
        known = stem if self.emulator.CHEAT_ID_RE.match(stem) else None
        self._merge_cheat_blocks(body, os.path.basename(path), folder, known)

    def _install_eden_cheat_txt(self, path):
        # eden wants one folder per cheat
        if not self.emulator.mods_path:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.select_eden_folder"))
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                body = handle.read()
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.cheats_read_failed", path=redact_path(path), error=redact_path(str(exc))))
            return
        blocks = self._parse_cheat_blocks(body)
        if not blocks:
            dialogs.error(self, i18n.t("error.title.cheats"),
                          i18n.t("error.msg.no_cheat_blocks", source=os.path.basename(path)))
            return
        self._write_eden_cheat_folders(blocks, os.path.basename(path),
                                      self._eden_build_id_from_name(
                                          os.path.basename(path)))

    @staticmethod
    def _eden_build_id_from_name(filename):
        # keep a build-id pack name
        stem = os.path.splitext(filename)[0]
        if re.fullmatch(r"[0-9A-Fa-f]{16}", stem):
            return stem.upper()
        if re.fullmatch(r"[0-9A-Fa-f]{32}", stem):
            return stem[:16].upper()
        return ""

    def _write_eden_cheat_folders(self, blocks, source_label, build_id=""):
        build_id = build_id or self.emulator.CHEAT_BUILD_ID
        written = 0
        for name, code in blocks.items():
            safe = re.sub(r'[<>:"/\\|?*]', "_", name).strip() or "Cheat"
            folder = os.path.join(self.emulator.mods_path, safe,
                                  self.emulator.CHEATS_FOLDER)
            path = os.path.join(folder, build_id + ".txt")
            if os.path.exists(path):
                if not dialogs.confirm(
                        self, "Cheat Exists",
                        "Cheat '%s' already exists.\n\nOverwrite it?" % safe):
                    continue
            try:
                os.makedirs(folder, exist_ok=True)
                atomic_write_text(path, code + "\n")
                written += 1
            except Exception as exc:
                dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.cheat_write_failed", name=safe, error=redact_path(str(exc))))
                return
        self._status("Imported %d cheat%s from %s into Eden cheat folders."
                     % (written, "" if written == 1 else "s", source_label))
        self.run_scan()

    def _install_recomp_cheat_txt(self, path):
        if not self.recomp.root_path:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.select_recomp_folder"))
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                content = handle.read()
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.cheats_read_failed", path=redact_path(path), error=redact_path(str(exc))))
            return
        name = os.path.basename(path)
        if name.lower() == "_off.txt":
            dialogs.info(self, "Cheats",
                         "'_off.txt' is the recomp's own per-cheat off list, "
                         "not a cheat pack.\n\nTick the cheats here and Apply "
                         "to add or drop a file's '_' prefix.")
            return
        if name.startswith("_"):
            name = name[1:]
        self._save_recomp_cheat_pack(name, content, name)

    def _recomp_cheat_problems(self, text):
        # what the recomp loader actually accepts
        problems = []
        blocks = self._parse_cheat_blocks(text)
        if not blocks:
            return ["No '[Cheat Name]' block found."]
        for title, body in blocks.items():
            codes = [line.strip() for line in body.splitlines()[1:]
                     if line.strip() and not line.strip().startswith(("#", "//"))]
            if not any(re.match(r"^[0-9A-Fa-f]{8}\s+[0-9A-Fa-f]{8}", line)
                       for line in codes):
                problems.append("'%s' has no 8-hex code words." % title)
        return problems[:3]

    def _save_recomp_cheat_pack(self, name, text, source, refresh=True):
        # one .txt per pack, enabled (no '_' prefix)
        if not self.recomp.root_path:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.select_recomp_folder"))
            return
        problems = self._recomp_cheat_problems(text)
        if problems:
            dialogs.error(self, i18n.t("error.title.cheats"),
                          i18n.t("error.msg.cheat_not_readable", source=source, problems="\n".join(problems)))
            return
        stem = os.path.splitext(str(name or "").strip())[0].lstrip("_")
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", stem).strip(" .")
        filename = (stem or "Imported Cheat") + ".txt"
        target = os.path.join(self.recomp.cheats_path, filename)
        if os.path.exists(target) and not dialogs.confirm(
                self, "Cheat Exists",
                "'%s' already exists.\n\nOverwrite it?" % filename):
            return
        try:
            os.makedirs(self.recomp.cheats_path, exist_ok=True)
            atomic_write_text(target, text.rstrip("\r\n") + "\n")
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.cheat_write_failed", name=filename, error=redact_path(str(exc))))
            return
        self._status("Cheat '%s' installed. Refreshing..." % filename)
        if refresh:
            self.run_scan()

    def _recomp_cheat_archive_pack(self, path):
        # a zip/7z that holds only .txt cheats at its top level
        ext = os.path.splitext(path)[1].lower()
        if ext not in (".zip", ".7z"):
            return None
        try:
            if ext == ".zip":
                import zipfile
                with zipfile.ZipFile(path) as archive:
                    names = [n for n in archive.namelist() if not n.endswith("/")]
                if not self._looks_like_cheat_names(names):
                    return None
                with zipfile.ZipFile(path) as archive:
                    texts = {n: archive.read(n).decode("utf-8", "replace")
                             for n in names}
            else:
                if not PY7ZR_SUPPORT:
                    return None
                import py7zr
                import shutil
                import tempfile
                with py7zr.SevenZipFile(path) as archive:
                    names = [n for n in archive.getnames() if not n.endswith("/")]
                if not self._looks_like_cheat_names(names):
                    return None
                # py7zr 1.x has no in-memory read, so unpack somewhere safe
                work = tempfile.mkdtemp(prefix="dreamsort-cheats-")
                try:
                    with py7zr.SevenZipFile(path) as archive:
                        archive.extractall(path=work)
                    texts = {}
                    for name in names:
                        target = os.path.join(work, name)
                        if not os.path.isfile(target):
                            continue
                        with open(target, "r", encoding="utf-8",
                                  errors="replace") as handle:
                            texts[name] = handle.read()
                finally:
                    shutil.rmtree(work, ignore_errors=True)
        except Exception:
            return None
        if not texts:
            return None
        if not any(self._parse_cheat_blocks(text) for text in texts.values()):
            return None
        return texts

    def _looks_like_cheat_names(self, names):
        # flat .txt only, and no name that could escape the temp folder
        if not names:
            return False
        for name in names:
            if not name or name in (".", ".."):
                return False
            if any(char in name for char in '\\/:*?"<>|'):
                return False
            if not name.lower().endswith(".txt"):
                return False
        return True

    def clear_all_cheats(self):
        if self.mode == "eden":
            if not self.eden_cheat_rows:
                self._status("No cheats loaded.")
                return
            if not dialogs.confirm(self, "Disable All",
                                   "Disable every cheat?\n\n"
                                   "Click 'Apply Changes' to save."):
                return
            for row in self.eden_cheat_rows.values():
                row.checkbox.setChecked(False)
            self._status("All cheats disabled. Click 'Apply Changes' to save.")
            return
        if self.mode == "recomp":
            if not self.recomp.cheats:
                self._status("No cheats loaded.")
                return
            if not dialogs.confirm(self, "Disable All",
                                   "Disable every cheat?\n\n"
                                   "Click 'Apply Changes' to save."):
                return
            for row in self.cheat_rows.values():
                row.checkbox.setChecked(False)
            self._status("All cheats disabled. Click 'Apply Changes' to save.")
            return
        if not self.cheat_files_model:
            self._status("No cheat files loaded.")
            return
        if not dialogs.confirm(self, "Disable All",
                               "Disable all cheat entries?\n\nClears pending "
                               "selections. You must click 'Apply Changes' "
                               "to save."):
            return
        self._load_cheat_model()
        for states in self.pending_cheat_selections.values():
            for key in states:
                states[key] = False
        if self.current_details_mod in self.emulator.cheat_only_mods:
            self.show_details(self.current_details_mod)
        self._status("All cheats cleared. Click 'Apply Changes' to save.")

    def _load_cheat_model(self, keep_states=False):
        # re-read the model, ticks beside it
        self.cheat_files_model = self.emulator.discover_cheat_files()
        enabled = self.emulator.cheat_enabled_keys()
        self._enabled_cheat_names = enabled
        old = self.pending_cheat_selections if keep_states else {}
        pending = {}
        for entry in self.cheat_files_model:
            previous = old.get(entry["path"], {})
            states = {}
            for item in entry["entries"]:
                states[item["key"]] = previous.get(item["key"],
                                                   item["key"] in enabled)
            if states:
                pending[entry["path"]] = states
        self.pending_cheat_selections = pending

    def _initialize_pending_cheats(self):
        if self.mode == "eden":
            # eden: the scan is the truth
            self.pending_cheat_selections = {}
            self._enabled_cheat_names = set()
            self.eden_cheat_states = self.emulator.cheat_states()
            return
        self._load_cheat_model()

    def preview_enabled_cheats_popup(self):
        if self.mode == "eden":
            states = self.eden_cheat_states or self.emulator.cheat_states()
            if not states:
                dialogs.info(self, "No Cheats", "No cheats installed.")
                return
            lines = ["%s  %s" % ("on " if on else "off", name)
                     for name, on in sorted(states.items())]
            dialogs.CheatCodeDialog.view(
                self, "Eden cheats",
                "\n".join(lines) + "\n\nBits are moved into disabled_cheats/"
                " as you untick them, then applied.")
            return
        if not self.emulator.mods_path:
            dialogs.info(self, "No Cheats", "No mods folder selected.")
            return
        path = self.emulator.cheat_enabled_path()
        if not os.path.isfile(path):
            dialogs.info(self, "No enabled.txt",
                         "enabled.txt has not been written yet.\n\n"
                         "Tick cheats, then click Apply Changes.")
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                content = handle.read()
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.read_failed"), str(exc))
            return
        dialogs.CheatCodeDialog.view(self, "enabled.txt", content or "(empty)")

    def clear_all_mods(self):
        if not self.mod_rows:
            self._status("No mods loaded.")
            return
        if not dialogs.confirm(self, "Disable All",
                               "Disable all mods except the cheats folder?\n\n"
                               "You must click 'Apply Changes' to save."):
            return
        count = 0
        for mod_id, row in self.mod_rows.items():
            if row.checkbox is None:
                continue
            if self.mode == "ryujinx" and mod_id in self.emulator.cheat_only_mods:
                continue
            self._set_mod_enabled(mod_id, False)
            count += 1
        self._after_order_change("Disabled %d mod%s. Click 'Apply Changes'."
                                 % (count, "" if count == 1 else "s"))

    # apply
    def apply_changes(self):
        if self.current_state == "working" or self._scanning:
            return
        if not self._pack_gate("Apply"):
            return
        if self.mode == "recomp":
            self._apply_changes_recomp()
        else:
            self._apply_changes_emulator()

    def _apply_changes_emulator(self):
        if not self.emulator.mods_path:
            dialogs.error(self, i18n.t("error.title.error"), i18n.t("error.msg.no_mods_folder_selected"))
            return
        if not self._scanned_path_matches_entry():
            dialogs.error(self, i18n.t("error.title.folder_changed"),
                          i18n.t("error.msg.folder_changed"))
            return
        ok, message, _suggested = self.emulator.structure_status()
        if not ok:
            dialogs.error(self, i18n.t("error.title.invalid_folder"), message)
            return

        rule_notes = self._rule_gate()
        if rule_notes is None:
            return

        config = {}
        for mod_id in self._order_ids():
            config[mod_id] = self._is_mod_enabled(mod_id)

        cheat_states = self.pending_cheat_selections
        if self.mode == "eden":
            # one reserved key
            cheat_states = {
                self.emulator.CHEAT_STATE_KEY: dict(self.eden_cheat_states)
            }

        live_conflicts = self._live_conflict_mod_ids()
        if live_conflicts or rule_notes:
            sample = "\n".join("  \u2022 " + name for name in
                               sorted(live_conflicts)[:10])
            rule = ("Later mods win." if self._conflict_later_wins()
                    else "Earlier mods win.")
            text = ""
            if live_conflicts:
                text += ("Some mods share files. %s\n\n%s\n\n"
                         % (rule, sample))
            if rule_notes:
                text += rule_notes + "\n\n"
            text += "Apply the new load order now?"
            if not dialogs.confirm(self, "Confirm Apply", text):
                return

        self.progress_header.setText("Applying Load Order...")
        self._set_state("working")
        self.progress_bar.setValue(0)
        self.progress_detail.setText("Initializing...")
        self._apply_reported = False
        bridge = QueueBridge(self)
        bridge.message.connect(self._on_apply_message)
        self._apply_bridge = bridge
        run_in_thread(self, self.emulator.apply_new_order_threaded,
                      config, cheat_states, bridge,
                      on_done=self._on_apply_thread_done,
                      on_error=self._on_apply_thread_error)

    def _apply_changes_recomp(self):
        if not self.recomp.root_path:
            dialogs.error(self, i18n.t("error.title.error"), i18n.t("error.msg.no_recomp_root_selected"))
            return
        if not self._scanned_path_matches_entry():
            dialogs.error(self, i18n.t("error.title.folder_changed"),
                          i18n.t("error.msg.folder_changed"))
            return
        ok, message, _suggested = self.recomp.structure_status()
        if not ok:
            dialogs.error(self, i18n.t("error.title.invalid_folder"), message)
            return

        rule_notes = self._rule_gate()
        if rule_notes is None:
            return

        ordered_mods = list(self._recomp_load_order_ids())
        all_mod_ids = list(getattr(self.recomp, "mods", {}) or {})
        for mod_id in self._recomp_plugin_mod_ids():
            if mod_id not in all_mod_ids:
                all_mod_ids.append(mod_id)
        mod_enabled = {name: self._is_mod_enabled(name) for name in all_mod_ids}
        cheat_states = {name: row.checkbox.isChecked()
                        for name, row in self.cheat_rows.items()
                        if row.checkbox is not None}
        patch_states = {key: row.checkbox.isChecked()
                        for key, row in self.patch_rows.items()
                        if row.checkbox is not None}
        plugin_states = {key: row.checkbox.isChecked()
                         for key, row in self.plugin_rows.items()
                         if row.checkbox is not None}
        module_states = {name: row.checkbox.isChecked()
                         for name, row in self.module_rows.items()
                         if row.checkbox is not None}

        enabled_mods = sum(1 for value in mod_enabled.values() if value)
        disabled_mods = len(mod_enabled) - enabled_mods
        enabled_cheats = sum(1 for value in cheat_states.values() if value)
        enabled_patches = sum(1 for value in patch_states.values() if value)
        enabled_plugins = sum(1 for value in plugin_states.values() if value)
        enabled_modules = sum(1 for value in module_states.values() if value)

        if not dialogs.confirm(
                self, "Confirm Apply",
                ("Apply changes to MHGU Recomp?\n\n"
                 "Enabled mods: %d (disabled: %d)\n"
                 "Enabled cheats: %d\n"
                 "Enabled patches: %d\n"
                 "Enabled plugins: %d\n"
                 "Enabled engine modules: %d\n\n"
                 "This will:\n"
                 "  \u2022 write mods/load_order.txt (native settings-menu format; "
                 "plugin-only mods keep their Plugin Mods order, manifest load "
                 "rules pull dependencies ahead of dependents)\n"
                 "  \u2022 write engine_modules/enabled.txt (module load list)\n"
                 "  \u2022 rename cheat .txt files with '_' to match their state\n"
                 "  \u2022 move patches/plugins into/out of a 'disabled/' subfolder\n"
                 "  \u2022 migrate any old mods_disabled/ folder back into mods/\n\n"
                 "No mod folder is renamed. Restart MHGU Recomp to apply."
                 % (enabled_mods, disabled_mods, enabled_cheats,
                    enabled_patches, enabled_plugins, enabled_modules))
                + self._recomp_conflict_warning()
                + ("\n\n" + rule_notes if rule_notes else "")):
            return

        self.progress_header.setText("Applying Recomp Changes...")
        self._set_state("working")
        self.progress_bar.setValue(0)
        self.progress_detail.setText("Initializing...")
        self._apply_reported = False
        bridge = QueueBridge(self)
        bridge.message.connect(self._on_apply_message)
        self._apply_bridge = bridge
        run_in_thread(self, self.recomp.apply_changes_threaded,
                      ordered_mods, mod_enabled, cheat_states, patch_states,
                      plugin_states, bridge, module_states=module_states,
                      on_done=self._on_apply_thread_done,
                      on_error=self._on_apply_thread_error)

    def _on_apply_message(self, message):
        if not isinstance(message, dict):
            return
        kind = message.get("type")
        if kind == "progress":
            value = float(message.get("value", 0) or 0)
            percent = value * 100 if value <= 1.0 else value
            self.progress_bar.setValue(int(max(0, min(100, percent))))
            text = message.get("text")
            if text:
                self.progress_detail.setText(text)
        elif kind == "status":
            text = message.get("text", "")
            if text:
                self.progress_detail.setText(text)
        elif kind == "error":
            self._apply_reported = True
            self._set_state("idle")
            dialogs.error(self, i18n.t("error.title.apply_failed"), message.get("message", ""))
            self._status("Apply failed. Rescanning...")
            QTimer.singleShot(300, self.run_scan)
        elif kind == "done":
            self._apply_reported = True
            self._set_state("idle")
            self._clear_unapplied()
            dialogs.info(self, "Apply Complete",
                         message.get("message") or "Changes applied.")
            self._status("Changes applied. Rescanning...")
            QTimer.singleShot(300, self.run_scan)

    def _on_apply_thread_done(self, _result):
        if self._apply_reported:
            return
        self._apply_reported = True
        self._set_state("idle")
        dialogs.error(self, i18n.t("error.title.apply_failed"),
                      i18n.t("error.msg.apply_stopped"))
        QTimer.singleShot(300, self.run_scan)

    def _on_apply_thread_error(self, error_text):
        self._apply_reported = True
        self._set_state("idle")
        dialogs.error(self, i18n.t("error.title.apply_failed"),
                      i18n.t("error.msg.apply_unexpected", error=error_text))
        QTimer.singleShot(300, self.run_scan)

    # launching
    def launch_game(self):
        if not self._pack_gate("Launch"):
            return
        if self.mode == "eden":
            self._launch_eden()
            return
        if self.mode == "recomp":
            self._launch_recomp()
        else:
            self._launch_ryujinx()

    def _launch_eden(self):
        exe = self.eden_exe_path
        if not exe or not os.path.exists(exe):
            exe = self._guess_eden_exe()
        if not exe:
            exe = dialogs.pick_open_file(self, "Select Eden executable",
                                         dialogs.executable_filter())
            if not exe:
                return
        if exe != self.eden_exe_path:
            self.eden_exe_path = exe
            self.save_config()
        self._refresh_game_sign()
        try:
            launch_eden(exe)
        except Exception as exc:
            dialogs.error(self, i18n.t("dialog.launch_failed.title"), str(exc))
            return
        if not self._scanned_path_matches_entry():
            self.run_scan()

    def _guess_eden_exe(self):
        # portable layouts keep the exe a few levels above the load folder
        base = self.emulator.mods_path or self._get_current_path() or ""
        for _level in range(4):
            if not base:
                break
            for name in ("eden.exe", "eden"):
                candidate = os.path.join(base, name)
                if os.path.isfile(candidate):
                    return candidate
            parent = os.path.dirname(base.rstrip("\\/"))
            if parent == base:
                break
            base = parent
        return ""

    def _launch_recomp(self):
        exe = self.recomp_exe_path
        if not exe or not os.path.exists(exe):
            start_dir = self.recomp.root_path or (
                self._get_current_path() if self._get_current_path() else "")
            exe = dialogs.pick_open_file(
                self, "Select MHGU Recomp executable",
                dialogs.executable_filter())
            if not exe:
                return
            if not os.path.isabs(exe):
                exe = os.path.join(start_dir, exe)
            self.recomp_exe_path = exe
            self.save_config()
        try:
            log_root = self._recomp_log_root_for_exe(exe)
            log_path = os.path.join(log_root, recomp_log.LOG_NAME)
            before = snapshot_log(log_path)
            process, _command = launch_recomp(exe)
        except Exception as exc:
            dialogs.error(self, i18n.t("dialog.launch_failed.title"), str(exc))
            return
        # watch for the new exit-code handling
        watcher = ProcessWatcher(self)
        watcher.process_exited.connect(self._on_recomp_process_exited)
        watcher.watch(process)
        self._recomp_watcher = watcher
        self._begin_recomp_watch(log_root, log_path, before)
        if not self._scanned_path_matches_entry():
            self.run_scan()

    @staticmethod
    def _recomp_log_root_for_exe(exe):
        # same folder recomp_analyzer uses; launch_recomp starts with this cwd
        return os.path.dirname(os.path.abspath(exe))

    def _stop_recomp_watch(self):
        watch = self._recomp_watch
        if watch is not None:
            try:
                watch.stop()
            except RuntimeError:
                pass

    def _begin_recomp_watch(self, log_root, log_path, before):
        self._stop_recomp_watch()
        self._recomp_log_root = log_root
        self._recomp_watch_shown = False
        self._recomp_watch_closed = False
        self._recomp_exit_info = None
        self._pending_recomp_report = None
        watch = RecompWatch(log_path, before=before, parent=self)
        watch.ready.connect(self._on_recomp_findings_ready)
        watch.updated.connect(self._on_recomp_findings_updated)
        self._recomp_watch = watch
        watch.start()

    def _on_recomp_findings_ready(self, findings):
        if self._recomp_watch_closed:
            return
        self._present_recomp_report(findings, self._recomp_exit_info)

    def _on_recomp_findings_updated(self, findings):
        if self._recomp_watch_closed:
            return
        self._pending_recomp_report = (list(findings), self._recomp_exit_info)
        overlay = self._recomp_overlay
        if overlay is not None and overlay.is_active():
            overlay.set_report(findings, self._recomp_exit_info,
                               self._recomp_log_root)
            self._pending_recomp_report = None
            return
        if not self._recomp_watch_shown:
            self._present_recomp_report(findings, self._recomp_exit_info)

    def _recomp_top_window(self):
        window = self.window()
        return window if window is not None else self

    def _present_recomp_report(self, findings, exit_info=None):
        if self._recomp_watch_closed or not findings:
            return
        top = self._recomp_top_window()
        self._recomp_watch_shown = True
        self._pending_recomp_report = (list(findings), exit_info)
        if not top.isVisible() or top.isMinimized():
            QApplication.alert(top, 0)
            return
        if (QApplication.activeModalWidget() is not None
                and (self._recomp_overlay is None
                     or not self._recomp_overlay.is_active())):
            QTimer.singleShot(500, self._maybe_present_pending_recomp_report)
            return
        overlay = self._recomp_overlay
        if overlay is None:
            overlay = RecompIssuesOverlay(
                top, log_folder=self._recomp_log_root)
            overlay.closed.connect(self._on_recomp_overlay_closed)
            overlay.open_folder_requested.connect(self._open_recomp_log_folder)
            self._recomp_overlay = overlay
            overlay.present(findings, exit_info, self._recomp_log_root)
        elif not overlay.is_active():
            overlay.present(findings, exit_info, self._recomp_log_root)
        else:
            overlay.set_report(findings, exit_info, self._recomp_log_root)
        self._pending_recomp_report = None
        if not top.isActiveWindow():
            QApplication.alert(top, 0)

    def _maybe_present_pending_recomp_report(self):
        pending = self._pending_recomp_report
        top = self._recomp_top_window()
        if (pending is None or self._recomp_watch_closed
                or not top.isVisible() or top.isMinimized()):
            return
        findings, exit_info = pending
        self._present_recomp_report(findings, exit_info)

    def _open_recomp_log_folder(self):
        root = self._recomp_log_root
        if root and os.path.isdir(root):
            open_in_file_explorer(root)

    def _on_recomp_overlay_closed(self):
        self._recomp_watch_closed = True
        self._pending_recomp_report = None
        overlay = self.sender()
        if overlay is None:
            overlay = self._recomp_overlay
        if overlay is self._recomp_overlay:
            self._recomp_overlay = None
        if overlay is not None:
            try:
                overlay.deleteLater()
            except RuntimeError:
                pass

    def _on_recomp_process_exited(self, code):
        root = self._recomp_log_root or self.recomp.root_path or \
            self._saved_paths.get("recomp", "")
        title, colour, meaning = exit_codes.describe(code)
        self._recomp_exit_info = {
            "code": exit_codes.label(code),
            "title": title,
            "meaning": meaning,
        }
        watch = self._recomp_watch
        if watch is not None:
            try:
                popup_findings = watch.finish()
            except Exception:
                app_logging.exception("Recomp log watcher failed to finish")
                popup_findings = watch.popup_findings()
            overlay = self._recomp_overlay
            if overlay is not None and overlay.is_active():
                overlay.set_report(popup_findings, self._recomp_exit_info,
                                   self._recomp_log_root)
                self._pending_recomp_report = None
            elif self._pending_recomp_report is not None and \
                    not self._recomp_watch_closed:
                self._pending_recomp_report = (
                    list(popup_findings), self._recomp_exit_info)
            if not exit_codes.is_quiet(code):
                self._maybe_present_pending_recomp_report()
        if exit_codes.is_quiet(code):
            if code == 31:
                self._status(i18n.t("status.recomp_restart"))
            self._recomp_watch = None
            return
        overlay = self._recomp_overlay
        if ((overlay is not None and overlay.is_active())
                or (self._pending_recomp_report is not None
                    and not self._recomp_watch_closed)):
            self._recomp_watch = None
            return
        excerpt = self._recomp_log_tail(root, code, title)
        dialog = dialogs.ExitCodeDialog(
            code, title, colour, meaning, excerpt,
            on_open_folder=lambda: open_in_file_explorer(root) if root else None,
            on_analyze=self._analyze_current_log, parent=self)
        app_logging.info("Recomp exited with code %s (%s)" % (code, title))
        self._recomp_watch = None
        dialog.exec()

    def _recomp_log_tail(self, root, code, title):
        if root:
            path = os.path.join(root, "log.txt")
            try:
                with open(path, "rb") as handle:
                    handle.seek(0, os.SEEK_END)
                    size = handle.tell()
                    handle.seek(max(0, size - 4096))
                    text = handle.read().decode("utf-8", errors="replace")
                lines = [line.strip() for line in text.splitlines()
                         if line.strip()]
                for line in reversed(lines):
                    if "[exit]" in line:
                        return line
                if lines:
                    return lines[-1]
            except OSError:
                pass
        return "[exit] code %s (%s)" % (exit_codes.label(code), title.lower())

    def _analyze_current_log(self):
        root = self._recomp_log_root or self.recomp.root_path or \
            self._saved_paths.get("recomp", "")
        if not root:
            dialogs.info(
                self, i18n.t("recomp.log.title"),
                i18n.t("recomp.log.set_folder"))
            return
        report = recomp_log.analyze(root)
        if not report["found"]:
            dialogs.info(
                self, i18n.t("recomp.log.title"),
                report["summary"] + "\n\n" +
                i18n.t("recomp.log.expected_at")
                + redact_path(report["path"]))
            return
        dialogs.RecompLogDialog.show_report(self, report)

    def _launch_ryujinx(self):
        exe = self.ryujinx_exe_path
        game = self.game_file_path
        need_exe = not exe or not os.path.exists(exe)
        need_game = not game or not os.path.exists(game)
        if need_exe:
            exe = dialogs.pick_open_file(self, "Select Ryujinx executable",
                                         dialogs.executable_filter())
            if not exe:
                return
            self.ryujinx_exe_path = exe
        if need_game:
            game = dialogs.pick_open_file(
                self, "Select game file", "NSP (*.nsp);;XCI (*.xci);;All (*.*)")
            if not game:
                return
            self.game_file_path = game
        self.save_config()
        self._refresh_game_sign()
        try:
            launch_ryujinx(exe, game)
        except Exception as exc:
            dialogs.error(self, i18n.t("dialog.launch_failed.title"), str(exc))

    # searching
    def select_folder(self):
        title = ("Select MHGU Recomp folder" if self.mode == "recomp"
                 else "Select Ryujinx Mods folder")
        current = self._get_current_path() or ""
        start = current if os.path.isdir(current) else ""
        folder = dialogs.pick_directory(self, title, start)
        if not folder:
            return
        self._update_path_display(folder)
        self.run_scan()

    def open_mod_directory(self):
        folder = (self.recomp.root_path if self.mode == "recomp"
                  else self.emulator.mods_path)
        if folder and os.path.isdir(folder):
            open_in_file_explorer(folder)
        else:
            dialogs.warn(self, i18n.t("error.title.not_found"), i18n.t("error.msg.no_folder_loaded"))

    def open_arcbarber(self):
        dialog = ArcBarberDialog(self, game_root=self._arcbarber_game_root())
        dialog.exec()
        dialog.deleteLater()

    def _arcbarber_game_root(self):
        # arcBarber diffs against the game's own arcs; the recomp dump is
        # the only local copy of them
        root = (self.recomp.root_path
                or (self._saved_paths or {}).get("recomp", "")
                or (self._get_current_path() if self.mode == "recomp" else ""))
        if not root:
            return ""
        for candidate in (os.path.join(root, "data", "romfs"),
                          os.path.join(root, "romfs")):
            if os.path.isdir(candidate):
                return candidate
        return root if os.path.isdir(root) else ""

    def _auto_find_mods(self):
        if self.mode == "recomp":
            self._auto_find_recomp_root()
        else:
            self._auto_find_ryujinx_mods()

    def _auto_find_recomp_root(self):
        # the port keeps mhgurecomp next to mods/ and cheats/
        home = os.path.expanduser("~")
        user_roots = []
        program_roots = []

        if self.recomp_exe_path:
            user_roots.append(os.path.dirname(self.recomp_exe_path))
        current = self._get_current_path()
        if current:
            user_roots.append(current)
        try:
            user_roots.append(os.path.dirname(os.path.abspath(sys.argv[0])))
        except Exception:
            pass
        for folder in ("Desktop", "Downloads", "Download", "Documents", "Games"):
            user_roots.append(os.path.join(home, folder))
        for env in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
            base = os.environ.get(env, "")
            if base:
                program_roots.append(base)

        # the walk runs on a worker thread so the GUI keeps painting
        self._autofind_cancel = threading.Event()
        dialog = AutoFindProgressDialog(self)
        self._autofind_dialog = dialog
        run_in_thread(
            self, autofind_job.search_recomp_roots,
            user_roots, program_roots, RecompAnalyzer.EXE_NAMES,
            self._autofind_cancel,
            on_done=self._on_autofind_done,
            on_error=self._on_autofind_error,
            on_progress=dialog.update_progress)
        dialog.exec()

    def _on_autofind_done(self, result):
        dialog = getattr(self, "_autofind_dialog", None)
        if dialog is not None:
            dialog.accept()
        if result.get("cancelled"):
            return
        # structure validation stays on the GUI thread
        valid = []
        for path in result.get("found", []):
            ok, _message, _suggested = self.recomp.structure_status(path)
            if ok and path not in valid:
                valid.append(path)
        self._finish_autofind(valid)

    def _on_autofind_error(self, error_text):
        dialog = getattr(self, "_autofind_dialog", None)
        if dialog is not None:
            dialog.accept()
        self._status("Auto-find failed.")
        dialogs.error(self, i18n.t("error.title.autofind_failed"), error_text)

    def _finish_autofind(self, found):
        if not found:
            self._status("Auto-find failed: set the MHGU Recomp folder manually.")
            dialogs.warn(self, i18n.t("error.title.not_found"),
                         i18n.t("error.msg.recomp_not_found"))
            return
        if len(found) == 1:
            self._update_path_display(found[0])
            self.run_scan()
            return
        chosen = dialogs.FolderPickerDialog.ask(
            self, found, title="Choose MHGU Recomp Folder",
            caption="Multiple MHGU Recomp folders found. Pick one:")
        if chosen:
            self._update_path_display(chosen)
            self.run_scan()

    def _auto_find_ryujinx_mods(self):
        if self.mode == "eden":
            self._auto_find_eden_mods()
            return
        title = str(getattr(self.emulator, "TITLE_ID", "")).lower()

        def collect(roots):
            found = []
            seen = set()
            if not title:
                return found
            for root in roots:
                if not root or not os.path.isdir(root):
                    continue
                contents = os.path.join(root, "mods", "contents")
                if not os.path.isdir(contents):
                    continue
                try:
                    children = os.listdir(contents)
                except OSError:
                    continue
                for child in sorted(children, key=str.lower):
                    if child.lower() != title:
                        continue
                    sub = os.path.join(contents, child)
                    if not os.path.isdir(sub):
                        continue
                    key = os.path.normcase(os.path.abspath(sub))
                    if key in seen:
                        continue
                    seen.add(key)
                    found.append(sub)
            return found

        if self.ryujinx_exe_path:
            roots = [os.path.dirname(self.ryujinx_exe_path)]
            if os.path.basename(self.ryujinx_exe_path).lower() == "ryujinx.app":
                roots.append(os.path.dirname(os.path.dirname(self.ryujinx_exe_path)))
            found = collect(roots)
            if found:
                self._update_path_display(found[0])
                self.run_scan()
                return

        launched_dir = ""
        found = collect([launched_dir]) if launched_dir else []

        home = os.path.expanduser("~")
        roots = [
            os.path.join(home, "AppData", "Roaming", "Ryujinx"),
            os.path.join(home, ".config", "Ryujinx"),
            os.path.join(home, "Library", "Application Support", "Ryujinx"),
            os.environ.get("RYUJINX_DATA_DIR", ""),
        ]
        found = collect(roots)
        if not found:
            self._status("Auto-find failed: set Ryujinx path manually.")
            dialogs.warn(self, i18n.t("error.title.not_found"),
                         i18n.t("error.msg.ryujinx_not_found"))
            return
        self._update_path_display(found[0])
        self.run_scan()

    def _auto_find_eden_mods(self):
        # portable copy is picked by hand
        title = str(getattr(self.emulator, "TITLE_ID", "")).lower()
        home = os.path.expanduser("~")
        roots = [
            os.path.join(home, "AppData", "Roaming", "eden"),
            os.path.join(home, ".local", "share", "eden"),
            os.path.join(home, "Library", "Application Support", "eden"),
        ]
        found = []
        seen = set()
        for root in roots:
            for load_dir in (os.path.join(root, "load"),
                             os.path.join(root, "user", "load")):
                if not title or not os.path.isdir(load_dir):
                    continue
                try:
                    children = os.listdir(load_dir)
                except OSError:
                    continue
                for child in sorted(children, key=str.lower):
                    if child.lower() != title:
                        continue
                    sub = os.path.join(load_dir, child)
                    if not os.path.isdir(sub):
                        continue
                    key = os.path.normcase(os.path.abspath(sub))
                    if key in seen:
                        continue
                    seen.add(key)
                    found.append(sub)
        if not found:
            self._status("Auto-find failed: set the Eden load folder manually.")
            dialogs.warn(self, i18n.t("error.title.not_found"),
                         i18n.t("error.msg.eden_not_found", path="<eden folder>"))
            return
        self._update_path_display(found[0])
        self.run_scan()

    # profiles
    def _refresh_profile_menu(self):
        names = sorted(self.profiles.keys(), key=lambda n: n.lower())
        current = self.profile_combo.currentText()
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItem(i18n.t("shell.profile.none"))
        for name in names:
            self.profile_combo.addItem(name)
        index = self.profile_combo.findText(current)
        self.profile_combo.setCurrentIndex(index if index >= 0 else 0)
        self.profile_combo.blockSignals(False)

    def _show_profile_menu(self):
        menu = QMenu(self)
        menu.addAction(i18n.t("profile.menu.save"), self.save_profile)
        current = self.profile_combo.currentText()
        if current and current != i18n.t("shell.profile.none"):
            menu.addAction(i18n.t("profile.menu.load", name=current),
                           lambda: self.load_profile(current))
            menu.addAction(i18n.t("profile.menu.delete", name=current),
                           lambda: self.delete_profile(current))
        menu.addSeparator()
        menu.addAction(i18n.t("profile.menu.export"), self.export_profiles)
        menu.addAction(i18n.t("profile.menu.import"), self.import_profiles)
        menu.addSeparator()
        menu.addAction(i18n.t("profile.menu.mod_sets"),
                       self._open_mod_profiles)
        menu.addAction(i18n.t("profile.menu.downloads"),
                       self._open_downloads_dialog)
        menu.exec(self.profile_btn.mapToGlobal(
            self.profile_btn.rect().bottomLeft()))

    def _on_profile_selected(self, _index):
        name = self.profile_combo.currentText()
        if name and name != i18n.t("shell.profile.none") and name in self.profiles:
            self.load_profile(name, refresh_combo=False)

    def _layout_snapshot(self):
        container = self._reorder_container()
        if container is None:
            return {}
        snapshot = {mod_id: self._is_mod_enabled(mod_id)
                    for mod_id in container.order_ids()}
        if self.mode == "recomp":
            for mod_id in self._recomp_plugin_mod_ids():
                snapshot.setdefault(mod_id, self._is_mod_enabled(mod_id))
        return snapshot

    def save_profile(self):
        if self._reorder_container() is None:
            self._status(i18n.t("profile.status.scan_before_save"))
            return
        default = (self.profile_combo.currentText()
                   if self.profile_combo.currentText() != i18n.t("shell.profile.none")
                   else i18n.t("shell.profile.default_name"))
        name = dialogs.ask_text(self, i18n.t("profile.save.title"),
                                i18n.t("profile.save.prompt"), default)
        if not name:
            return
        name = name.strip()
        if not name:
            return
        self.profiles[name] = self._layout_snapshot()
        self.save_config()
        self._refresh_profile_menu()
        self.profile_combo.setCurrentText(name)
        self._status(i18n.t("profile.status.saved", name=name))

    def load_profile(self, name, refresh_combo=True):
        profile = self.profiles.get(name)
        if not profile:
            self._status(i18n.t("profile.status.not_found", name=name))
            return
        container = self._reorder_container()
        if container is None:
            self._status(i18n.t("profile.status.scan_before_load"))
            return
        known = set(container.order_ids())
        content_known = set(known)
        if self.mode == "recomp":
            known.update(self._recomp_plugin_mod_ids())
        order = [mod_id for mod_id in profile.keys() if mod_id in content_known]
        applied = True
        if order:
            applied = self._apply_flat_order(container, order)
        for mod_id, enabled in profile.items():
            if mod_id in known:
                self._set_mod_enabled(mod_id, bool(enabled), emit=False)
        order_adjusted = self._apply_manifest_load_order()
        message = i18n.t("profile.status.loaded", name=name)
        if not applied:
            message += "  " + i18n.t("profile.status.grouping")
        if order_adjusted:
            message += "  " + i18n.t("status.load_adjusted")
        self._after_order_change(message)
        if refresh_combo:
            index = self.profile_combo.findText(name)
            if index >= 0:
                self.profile_combo.blockSignals(True)
                self.profile_combo.setCurrentIndex(index)
                self.profile_combo.blockSignals(False)

    def delete_profile(self, name):
        if name not in self.profiles:
            return
        if not dialogs.confirm(self, i18n.t("profile.delete.title"),
                               i18n.t("profile.delete.prompt", name=name)):
            return
        self.profiles.pop(name, None)
        self.save_config()
        self._refresh_profile_menu()
        self._status(i18n.t("profile.status.deleted", name=name))

    def export_profiles(self):
        if not self.profiles:
            self._status(i18n.t("profile.status.none_export"))
            return
        path = dialogs.pick_save_file(self, "Export Profiles",
                                      "dreamsort_profiles.json",
                                      "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"profiles": self.profiles}, handle, indent=2)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.export_failed"), str(exc))
            return
        self._status(i18n.t("profile.status.exported",
                            path=redact_path(path)))

    def import_profiles(self):
        path = dialogs.pick_open_file(self, "Import Profiles", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.import_failed"), str(exc))
            return
        profiles = payload.get("profiles") if isinstance(payload, dict) else None
        if not isinstance(profiles, dict):
            dialogs.error(self, i18n.t("error.title.import_failed"),
                          i18n.t("error.msg.import_no_profiles"))
            return
        self.profiles.update({str(k): dict(v) for k, v in profiles.items()
                              if isinstance(v, dict)})
        self.save_config()
        self._refresh_profile_menu()
        self._status(i18n.t("profile.status.imported",
                            count=len(profiles)))

    # rules: manifests, overrides and validation

    def _load_manifest_raw(self, mod_id):
        if mod_id in self._manifest_cache:
            return self._manifest_cache[mod_id]
        folder = self._mod_folder(mod_id)
        data = None
        if folder:
            data, _warnings = rules_manifest.read_manifest(folder)
        self._manifest_cache[mod_id] = data
        return data

    def _load_mod_rules(self, mod_id):
        if mod_id in self._rules_cache:
            return self._rules_cache[mod_id]
        raw = self._load_manifest_raw(mod_id)
        rules = (rules_store.rules_from_manifest(raw, self.mode)
                 if raw else None)
        folder = self._mod_folder(mod_id)
        if rules is None and folder:
            # Forge ships no manifest; recognize its on-disk layout instead
            rules = rules_forge.rules_for_folder(folder)
        record = read_record(folder) if folder else None
        if (self.mode != "recomp" and record and record.get("trimmed")):
            # trimmed arcs only load through the plugin on Switch and emulators
            rules = rules_store.with_partial_arc(
                rules or rules_store.ModRules(mod_id=mod_id))
        self._rules_cache[mod_id] = rules
        return rules

    def _rules_snapshot(self):
        # identities, not folder names: a manifest id usually differs from
        # the folder it sits in, and a dependency can be a forge plugin
        installed, enabled = set(), set()
        rules = {}
        aliases = {}
        folders = {}
        for mod_id in self._order_ids():
            on = self._is_mod_enabled(mod_id)
            mod_rules = self._load_mod_rules(mod_id)
            canonical = mod_rules.mod_id if mod_rules is not None else mod_id
            if mod_rules is not None:
                rules[canonical] = mod_rules
            folder = self._mod_folder(mod_id)
            folders.setdefault(canonical, folder)
            folders.setdefault(mod_id, folder)
            for identity in (mod_id, canonical, clean_folder(mod_id),
                             clean_folder(canonical)):
                if not identity:
                    continue
                installed.add(identity)
                if on:
                    enabled.add(identity)
                aliases.setdefault(identity, canonical)
            aliases[canonical] = canonical
            record = read_record(folder) if folder else None
            if record and record.get("gb_mod_id"):
                aliases[str(record["gb_mod_id"])] = canonical
        for entry in self._forge_plugin_identities():
            identity, path, on, plugin_raw = entry
            rules.setdefault(identity, ModRules(
                mod_id=identity,
                version=str(plugin_raw.get("version") or "").strip() or None,
                name=str(plugin_raw.get("name") or "").strip()
                or os.path.basename(path)))
            folders.setdefault(identity, path)
            installed.add(identity)
            if on:
                enabled.add(identity)
            aliases.setdefault(identity, identity)
            aliases.setdefault(clean_folder(identity), identity)
        rules = rules_store.merge_overrides(rules, self.rules_overrides,
                                            self.mode)
        if self.mode == "recomp":
            # unknown builtin version turns versioned requirements into warnings
            for identity in rules_store.BUILTIN_PROVIDES["recomp"]:
                rules.setdefault(identity, ModRules(mod_id=identity))
                installed.add(identity)
                enabled.add(identity)
                aliases.setdefault(identity, identity)
        # resolve leftover refs by their name tail: manifests may name the
        # dependency by its page id while the folder or plugin differs
        for rule in list(rules.values()):
            for ref in list(rule.requires or ()) + list(rule.conflicts or ()):
                if ref in aliases:
                    continue
                if self.mode == "recomp" and rules_store.is_builtin(
                        ref, self.mode):
                    aliases[ref] = ref.rsplit("/", 1)[-1]
                    continue
                match = self._match_identity(ref, folders)
                if match:
                    aliases[ref] = match
        aliases = rules_store.link_partial_arc_ids(aliases)
        return installed, enabled, rules, aliases, folders

    def _forge_plugin_identities(self):
        # a forge plugin can satisfy a dependency that ships as a .nro
        if self.mode != "recomp":
            return []
        out = []
        for entry in getattr(self.recomp, "plugins", ()):
            name = os.path.basename(str(entry.get("filename") or ""))
            key = dep_key(name)
            if not key:
                continue
            identity = "forge/" + re.sub(r"[^a-z0-9._-]+", "-", key)
            on = bool(entry.get("enabled")) and not entry.get("ignored_by_recomp")
            out.append((identity, entry.get("path") or name, on,
                        entry.get("manifest") or {}))
        return out

    def _match_identity(self, ref, folders):
        # unique match on the normalised name, otherwise stay undecided
        key = dep_key(ref)
        if not key:
            return None
        hits = [identity for identity in folders if dep_key(identity) == key]
        targets = {folders[identity] for identity in hits}
        if len(targets) != 1:
            # a plugin file nested inside its folder mod is the same target
            loose = set()
            for path in targets:
                here = os.path.normcase(os.path.abspath(path))
                if any(here.startswith(os.path.normcase(os.path.abspath(t))
                                       + os.sep)
                       for t in targets if t != path):
                    loose.add(path)
            if len(targets - loose) != 1:
                return None
            # the mod owns the release, its plugin file does not
            hits = [identity for identity in hits
                    if folders[identity] not in loose]
        preferred = [identity for identity in hits if "/" in identity]
        return sorted(preferred or hits)[0]

    def _rule_violations(self):
        installed, enabled, rules, aliases, _folders = self._rules_snapshot()
        # one node per mod, or every folder alias reports the same error
        installed = {aliases.get(identity, identity) for identity in installed}
        enabled = {aliases.get(identity, identity) for identity in enabled}
        order = self._order_ids()
        if self.mode == "recomp" and hasattr(self, "_recomp_load_order_ids"):
            order = self._recomp_load_order_ids()
        return rules_resolver.validate(installed, enabled, rules, aliases,
                                       order)

    def _rule_gate(self):
        # None blocks apply; empty string means clean; otherwise notes text
        violations = self._rule_violations()
        errors = [v for v in violations if v.severity == "error"]
        warnings = [v for v in violations if v.severity == "warning"]
        if errors:
            hard = [v for v in errors
                    if v.kind not in rules_resolver.REQUIREMENT_ERROR_KINDS]
            if hard:
                dialogs.error(
                    self, i18n.t("error.title.rule_conflicts"),
                    i18n.t("error.msg.rule_conflicts", items="\n".join(
                        "  \u2022 %s: %s" % (v.mod, v.message)
                        for v in errors)))
                return None
            # only unmet requirements: let the user run it and see
            if not dialogs.RuleGateDialog.ask(
                    self, rules_resolver.requirement_errors(violations)):
                return None
            notes = "Requirements ignored by request:\n" + "\n".join(
                "  \u2022 %s: %s" % (v.mod, v.message) for v in errors)
            if warnings:
                notes += "\n" + "\n".join(
                    "  \u2022 %s" % v.message for v in warnings[:10])
            return notes
        if not warnings:
            return ""
        return "Rule warnings:\n" + "\n".join(
            "  \u2022 %s" % v.message for v in warnings[:10])

    # mod profiles, matched by uploaded file identity

    def _current_installed(self):
        container = self._reorder_container()
        ids = container.order_ids() if container is not None else self._order_ids()
        installed = []
        for order, mod_id in enumerate(ids):
            folder = self._mod_folder(mod_id)
            record = read_record(folder) if folder else None
            installed.append({"mod_id": mod_id, "record": record,
                              "enabled": self._is_mod_enabled(mod_id),
                              "order": order})
        return installed

    def mod_profile_names(self):
        return sorted(self.mod_profiles.keys())

    def save_mod_profile(self, name):
        entries = [gb_profiles.entry_from_record(item["record"], item["enabled"],
                                                 item["order"])
                   for item in self._current_installed() if item["record"]]
        self.mod_profiles[name] = gb_profiles.build_profile(entries, self.mode)
        self.save_config()
        self._status(i18n.t("profile.status.modset_saved", name=name))

    def compare_mod_profile(self, name):
        data = gb_profiles.normalize_profile(self.mod_profiles.get(name))
        if data is None:
            return None
        return gb_profiles.compare(data["entries"], self._current_installed())

    def apply_mod_profile(self, name):
        report = self.compare_mod_profile(name)
        if report is None:
            return "Mod set not found."
        container = self._reorder_container()
        order_map = {}
        for item in report["matched"]:
            entry, inst = item["entry"], item["installed"]
            self._set_mod_enabled(inst["mod_id"],
                                  bool(entry.get("enabled", True)), emit=False)
            order_map[inst["mod_id"]] = entry.get("order", 0)
        if container is not None and order_map:
            order = sorted(container.order_ids(),
                           key=lambda mid: order_map.get(mid, 1 << 30))
            container.reorder_to(order)
        self._apply_manifest_load_order()
        service = getattr(self.window(), "gb_service", None)
        queued = 0
        pages = {}
        for entry in report["missing"]:
            if not entry.get("gb_mod_id"):
                continue
            pages.setdefault(str(entry["gb_mod_id"]), []).append(entry)
        for mod_id, entries in pages.items():
            if service is None:
                continue
            url = entries[0].get("page_url") or page_url(mod_id)
            wanted = [{"id": str(entry.get("gb_file_id") or ""),
                       "filename": entry.get("filename") or ""}
                      for entry in entries
                      if entry.get("gb_file_id") or entry.get("filename")]
            context = {"auto_confirm": True, "profile": name}
            if wanted:
                # one page can hold several missing parts: queue them as one
                # batch with each entry's own upload, not the page default
                context["want_files"] = wanted
            service.install_from_url(url, context=context)
            queued += len(entries)
        self._after_order_change(
            "Mod set '%s' applied: %d matched, %d missing queued, "
            "%d mismatched, %d extra." % (
                name, len(report["matched"]), queued,
                len(report["mismatched"]), len(report["extra"])))
        return ("%d matched, %d missing queued for download, %d mismatched, "
                "%d extra." % (len(report["matched"]), queued,
                               len(report["mismatched"]), len(report["extra"])))

    def delete_mod_profile(self, name):
        if name not in self.mod_profiles:
            return
        if not dialogs.confirm(self, i18n.t("profile.modset_delete.title"),
                                i18n.t("profile.modset_delete.prompt",
                                       name=name)):
            return
        self.mod_profiles.pop(name, None)
        self.save_config()

    def rename_mod_profile(self, old, new):
        if old not in self.mod_profiles:
            return
        if new != old and new in self.mod_profiles:
            dialogs.warn(self, i18n.t("error.title.rename"),
                         i18n.t("error.msg.mod_set_exists", name=new))
            return
        self.mod_profiles[new] = self.mod_profiles.pop(old)
        self.save_config()

    def copy_mod_profile(self, source, dest):
        if source not in self.mod_profiles:
            return
        data = gb_profiles.normalize_profile(self.mod_profiles[source])
        if data is None:
            return
        self.mod_profiles[dest] = gb_profiles.build_profile(
            [dict(entry) for entry in data["entries"]], data["mode"])
        self.save_config()

    def export_mod_profiles(self):
        if not self.mod_profiles:
            self._status(i18n.t("profile.status.modset_none_export"))
            return
        path = dialogs.pick_save_file(self, "Export Mod Sets",
                                      "dreamsort_mod_profiles.json",
                                      "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"mod_profiles": self.mod_profiles}, handle, indent=2)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.export_failed"), str(exc))
            return
        self._status(i18n.t("profile.status.modset_exported",
                            path=redact_path(path)))

    def import_mod_profiles(self):
        path = dialogs.pick_open_file(self, "Import Mod Sets",
                                      "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.import_failed"), str(exc))
            return
        incoming = payload.get("mod_profiles") if isinstance(payload, dict) else None
        if not isinstance(incoming, dict):
            dialogs.error(self, i18n.t("error.title.import_failed"),
                          i18n.t("error.msg.import_no_mod_profiles"))
            return
        count = 0
        for key, value in incoming.items():
            data = gb_profiles.normalize_profile(value)
            if data is not None:
                self.mod_profiles[str(key)] = data
                count += 1
        self.save_config()
        self._status(i18n.t("profile.status.modset_imported", count=count))

    def _open_mod_profiles(self):
        self._mod_profiles_dialog = ModProfilesDialog(self, self)
        self._mod_profiles_dialog.open()

    # chrome
    def _status(self, text):
        self.status_label.setText(text)

    def _set_state(self, state):
        # idle or working
        self.current_state = state
        if state == "working":
            self.stack.setCurrentWidget(self.overlay_page)
        else:
            self.stack.setCurrentWidget(self.main_page)
            self.progress_bar.setValue(0)

    def set_ui_state(self, state):
        self._set_state(state)

    def _on_splitter_moved(self, _pos, _index):
        # only a real drag counts
        self._splitter_user_set = True
        self._save_timer.start(500)

    def apply_splitter_layout(self):
        # middle, or a saved ratio
        width = self.splitter.width()
        if width <= 0:
            return
        usable = width - self.splitter.handleWidth()
        if self._splitter_user_set and self._splitter_sizes:
            total = sum(self._splitter_sizes) or 1
            left = int(round(usable * self._splitter_sizes[0] / total))
            self.splitter.setSizes([left, usable - left])
        else:
            self.splitter.setSizes([usable // 2, usable - usable // 2])

    def showEvent(self, event):
        super().showEvent(event)
        if not self._splitter_centered:
            self._splitter_centered = True
            # wait for the layout pass
            QTimer.singleShot(0, self.apply_splitter_layout)

    def shutdown(self, timeout_ms=5000):
        # join threads before teardown
        self._closing = True
        self._scanning = False
        remaining = []
        for thread, worker in list(getattr(self, "_active_threads", [])):
            try:
                thread.quit()
                finished = thread.wait(timeout_ms)
            except RuntimeError:
                finished = True
            if not finished:
                remaining.append((thread, worker))
        self._active_threads = remaining
        if not remaining:
            self._teardown_recomp_watch()
        return not remaining

    def _teardown_recomp_watch(self):
        self._stop_recomp_watch()
        self._recomp_watch = None
        self._recomp_watch_closed = True
        self._pending_recomp_report = None
        overlay = self._recomp_overlay
        self._recomp_overlay = None
        if overlay is not None:
            try:
                overlay.dismiss()
                overlay.deleteLater()
            except RuntimeError:
                pass

    def closeEvent(self, event):
        # scan may still be running
        if not self.shutdown():
            self._status("A background job is still finishing. Try closing again.")
            event.ignore()
            return
        try:
            self.save_config()
        except Exception:
            pass
        super().closeEvent(event)

    # utilities
    @staticmethod
    def _format_size(num_bytes):
        size = float(num_bytes)
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024 or unit == "GB":
                return "%.1f %s" % (size, unit)
            size /= 1024
        return "%.1f GB" % size

    def _dir_stats(self, path):
        # fallback sizes, cached
        cached = self._dir_stats_cache.get(path)
        if cached is not None:
            return cached
        total = 0
        count = 0
        for root, _dirs, files in os.walk(path):
            for filename in files:
                try:
                    total += os.path.getsize(os.path.join(root, filename))
                    count += 1
                except OSError:
                    continue
        self._dir_stats_cache[path] = (count, total)
        return count, total

    @staticmethod
    def _read_mod_metadata(path):
        # read mod metadata
        for name in ("info.ini", "Info.ini", "mod.ini", "README.txt"):
            candidate = os.path.join(path, name)
            if not os.path.isfile(candidate):
                continue
            try:
                with open(candidate, "r", encoding="utf-8", errors="replace") as handle:
                    return handle.read()
            except Exception:
                return ""
        return ""


class MainWindow(QMainWindow):
    # window shell

    def __init__(self):
        super().__init__()
        app_logging.debug("MainWindow init")
        self.setWindowTitle(i18n.t("app.window_title", version=VERSION))
        self._apply_icon()
        self._startup_centered = False
        self._startup_area = None

        self.container = QWidget(self)
        self.container_layout = QVBoxLayout(self.container)
        ui_scale.set_margins(self.container_layout, 0, 0, 0, 0)
        ui_scale.set_spacing(self.container_layout, 0)
        self.setCentralWidget(self.container)

        config = read_config()
        mode = config.get("mode", "ryujinx")
        if not config.get("remember_mode") or mode not in (
                "ryujinx", "eden", "recomp"):
            mode = "ryujinx"
        app_logging.debug("MainWindow mode=%s remember_mode=%s",
                          mode, bool(config.get("remember_mode")))
        self._orphaned_views = []
        self.view = None
        self._pending_urls = []
        self._pending_archives = []
        self._gb_prompting = False
        self._gb_catalog_dialog = None
        self._protocol_sockets = []
        self.gb_service = GameBananaService(self)
        self.gb_service.profile_ready.connect(self._on_gb_profile)
        self.gb_service.archive_ready.connect(self._on_gb_archive)
        self.gb_service.failed.connect(self._on_gb_failed)
        self.gb_service.progress.connect(self._on_gb_progress)
        self.update_prefs = config.get("update_prefs") or {}
        self.updater = Updater(self.gb_service.client, self.update_prefs,
                               self._save_update_prefs, self)
        self.updater.statuses_ready.connect(self._on_updater_statuses)
        self.updater.busy_changed.connect(self._on_updater_busy)
        self.github = GitHubUpdates(config.get("github_token", ""),
                                    self.update_prefs,
                                    self._save_update_prefs, self)
        self.github.statuses_ready.connect(self._on_updater_statuses)
        self.github.busy_changed.connect(self._on_updater_busy)
        self.github.failed.connect(self._on_github_failed)
        saved_scale = ui_scale.sanitize_percent(
            config.get("ui_scale", ui_scale.current_percent()))
        if saved_scale != ui_scale.current_percent():
            ui_scale._percent = saved_scale
            apply_theme(QApplication.instance(), high_contrast())
        self._build_view(mode)
        app_logging.debug("MainWindow view built")

        self._apply_startup_geometry()
        app_logging.debug("MainWindow startup geometry=%s",
                          self.geometry().getRect())

        self._build_menus()
        app_logging.debug("MainWindow menus built")
        self._scale_filter = ui_scale.WheelScaleFilter(
            self._apply_ui_scale, self)
        QApplication.instance().installEventFilter(self._scale_filter)

        # startup prompts
        self._startup_timer = QTimer(self)
        self._startup_timer.setSingleShot(True)
        self._startup_timer.timeout.connect(self._maybe_prompt_startup)
        self._startup_timer.start(250)

        # self-updater check, quiet and throttled by the 24h ttl
        QTimer.singleShot(10000, self._auto_check_app_update)

    # window frame
    def _startup_screen(self):
        # screen under the cursor
        screen = QGuiApplication.screenAt(QCursor.pos())
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        return screen

    def _apply_startup_geometry(self):
        """Open on the screen under the cursor."""
        screen = self._startup_screen()
        area = screen.availableGeometry() if screen else None
        if area is None or not area.isValid():
            self.resize(1280, 800)
            return
        self._startup_area = area
        width = min(1600, max(900, int(area.width() * 0.8)),
                    area.width() - 40)
        height = min(900, max(600, int(area.height() * 0.8)),
                     area.height() - 40)
        self.resize(width, height)
        self.setMinimumSize(min(1000, width), min(640, height))
        self._center_on_area(area)

    def _center_on_area(self, area):
        frame = self.frameGeometry()
        frame.moveCenter(area.center())
        # clamp to the usable desktop
        frame.moveLeft(max(area.left(),
                           min(frame.left(), area.right() - frame.width() + 1)))
        frame.moveTop(max(area.top(),
                          min(frame.top(), area.bottom() - frame.height() + 1)))
        self.move(frame.topLeft())

    def showEvent(self, event):
        super().showEvent(event)
        # redo it once the margins are known
        if not self._startup_centered and self._startup_area is not None:
            self._startup_centered = True
            self._center_on_area(self._startup_area)
        if self.view is not None:
            self.view._maybe_present_pending_recomp_report()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange and self.view is not None:
            if not self.isMinimized() and self.isVisible():
                QTimer.singleShot(
                    0, self.view._maybe_present_pending_recomp_report)

    # chrome
    def _apply_icon(self):
        here = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        for candidate in (os.path.join(here, "icon.ico"),
                          os.path.join(here, "icon.png")):
            if os.path.exists(candidate):
                self.setWindowIcon(QIcon(candidate))
                return

    def _build_menus(self):
        menu_bar = self.menuBar()
        t = i18n.t

        file_menu = menu_bar.addMenu(t("menu.file"))
        switch = QAction(t("menu.file.switch_mode"), self)
        switch.triggered.connect(self.prompt_mode_switch)
        file_menu.addAction(switch)

        gb_action = QAction(t("menu.file.install_gb"), self)
        gb_action.triggered.connect(self._install_from_gb)
        file_menu.addAction(gb_action)

        token_action = QAction(t("menu.file.github_token"), self)
        token_action.triggered.connect(self._set_github_token)
        file_menu.addAction(token_action)

        save = QAction(t("menu.file.save_config"), self)
        save.triggered.connect(self._save_app_config)
        file_menu.addAction(save)

        self.log_toggle = QAction(t("menu.file.file_logging"), self)
        self.log_toggle.setCheckable(True)
        self.log_toggle.setChecked(app_logging.is_enabled())
        self.log_toggle.triggered.connect(self._toggle_file_logging)
        file_menu.addAction(self.log_toggle)

        file_menu.addSeparator()
        quit_action = QAction(t("menu.file.exit"), self)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        view_menu = menu_bar.addMenu(t("menu.view"))
        self.contrast_toggle = QAction(t("menu.view.high_contrast"), self)
        self.contrast_toggle.setCheckable(True)
        self.contrast_toggle.setChecked(high_contrast())
        self.contrast_toggle.toggled.connect(self._toggle_high_contrast)
        view_menu.addAction(self.contrast_toggle)
        view_menu.addSeparator()
        self.zoom_in_action = QAction(t("menu.view.zoom_in"), self)
        self.zoom_in_action.setShortcut(QKeySequence("Ctrl+="))
        self.zoom_in_action.triggered.connect(lambda: self._zoom_step(1))
        view_menu.addAction(self.zoom_in_action)
        self.zoom_out_action = QAction(t("menu.view.zoom_out"), self)
        self.zoom_out_action.setShortcut(QKeySequence("Ctrl+-"))
        self.zoom_out_action.triggered.connect(lambda: self._zoom_step(-1))
        view_menu.addAction(self.zoom_out_action)
        self.zoom_reset_action = QAction(t("menu.view.zoom_reset"), self)
        self.zoom_reset_action.setShortcut(QKeySequence("Ctrl+0"))
        self.zoom_reset_action.triggered.connect(self._reset_ui_scale)
        view_menu.addAction(self.zoom_reset_action)
        self.scale_percent_action = QAction(
            t("menu.view.zoom_percent",
              percent=ui_scale.current_percent()), self)
        self.scale_percent_action.setEnabled(False)
        view_menu.addAction(self.scale_percent_action)

        self.language_menu = menu_bar.addMenu(t("menu.language"))
        self._language_group = QActionGroup(self)
        self._language_group.setExclusive(True)
        self._language_actions = {}
        stored_pref = language_preference()
        current_check = ("auto" if str(stored_pref).lower() == "auto"
                         else i18n.normalize_locale(stored_pref))
        self._add_language_action("auto", t("menu.language.auto"),
                                  current_check == "auto")
        languages = []
        for info in i18n.enabled_locales():
            localized = t("locale.name." + info.code)
            label = info.name if localized == "locale.name." + info.code else localized
            languages.append((label, info))
        # English stays on top; the rest follow the labels shown in the menu
        languages.sort(key=lambda item: (item[1].code != "en",
                                         item[0].casefold()))
        for label, info in languages:
            self._add_language_action(
                info.code, label, current_check == info.code)

        help_menu = menu_bar.addMenu(t("menu.help"))
        update_action = QAction(t("menu.help.check_updates"), self)
        update_action.triggered.connect(self._manual_check_app_update)
        help_menu.addAction(update_action)

        checker = QAction(t("menu.help.check_game_version"), self)
        checker.triggered.connect(self._check_game_version)
        help_menu.addAction(checker)

        recomp_log_action = QAction(t("menu.help.analyze_recomp_log"), self)
        recomp_log_action.triggered.connect(self._analyze_recomp_log)
        help_menu.addAction(recomp_log_action)

        open_log = QAction(t("menu.help.open_dreamsort_log"), self)
        open_log.triggered.connect(self._open_log_file)
        help_menu.addAction(open_log)

        about = QAction(t("menu.help.about"), self)
        about.triggered.connect(lambda: dialogs.show_about(self))
        help_menu.addAction(about)

    def _add_language_action(self, code, label, checked):
        action = QAction(label, self)
        action.setCheckable(True)
        action.setChecked(bool(checked))
        action.triggered.connect(
            lambda _checked=False, value=code: self._change_language(value))
        self._language_group.addAction(action)
        self.language_menu.addAction(action)
        self._language_actions[code] = action
        return action

    def _change_language(self, code):
        if str(language_preference()).lower() != "auto" and \
                i18n.normalize_locale(language_preference()) == code:
            return
        if code == "auto" and str(language_preference()).lower() == "auto":
            return
        set_language_preference(code)
        resolved = i18n.resolve_preference(code)
        if dialogs.ask_restart(
                self, i18n.t("dialog.language.title"),
                i18n.t("dialog.language.restart",
                       language=i18n.language_name(resolved)),
                restart_label=i18n.t("dialog.language.restart_now"),
                later_label=i18n.t("dialog.language.later")):
            if not self._restart_application():
                dialogs.info(
                    self, i18n.t("dialog.language.title"),
                    i18n.t("dialog.language.restart",
                           language=i18n.language_name(resolved)))

    def _restart_application(self):
        # save first so the next process opens with what is on screen
        if self.view is not None:
            try:
                self.view.save_config()
            except Exception:
                pass
        if not relaunch():
            return False
        QApplication.quit()
        return True

    def _open_log_file(self):
        if not app_logging.is_enabled():
            dialogs.info(self, "File logging is off",
                         "Enable File Logging from the File menu first.")
            return
        path = app_logging.log_path()
        if not os.path.isfile(path):
            dialogs.warn(self, i18n.t("error.title.no_log_file_yet"),
                         i18n.t("error.msg.no_log_file_yet"))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _toggle_file_logging(self, checked):
        app_logging.set_enabled(checked)
        if self.view is not None:
            self.view.logging_enabled = app_logging.is_enabled()
            self.view.save_config()

    def _zoom_step(self, direction):
        target = ui_scale.step_percent(ui_scale.current_percent(), direction)
        if target != ui_scale.current_percent():
            self._apply_ui_scale(target)

    def _reset_ui_scale(self):
        self._apply_ui_scale(ui_scale.DEFAULT_PERCENT)

    def _apply_ui_scale(self, percent):
        target = ui_scale.sanitize_percent(percent)
        view = self.view
        sizes = None
        content_sizes = None
        if view is not None:
            try:
                sizes = list(view.splitter.sizes())
                content_sizes = list(view.content_splitter.sizes())
            except Exception:
                sizes = content_sizes = None
            view.details.quiet = True

        def finish(_value):
            set_ui_scale_preference(target)
            if getattr(self, "scale_percent_action", None) is not None:
                self.scale_percent_action.setText(i18n.t(
                    "menu.view.zoom_percent", percent=target))
            if view is not None:
                def settle():
                    try:
                        if sizes and sum(sizes) > 0:
                            total = view.splitter.width() - view.splitter.handleWidth()
                            left = int(round(total * sizes[0] / sum(sizes)))
                            view.splitter.setSizes([left, total - left])
                        if content_sizes and sum(content_sizes) > 0:
                            total = (view.content_splitter.height()
                                     - view.content_splitter.handleWidth())
                            top = int(round(total * content_sizes[0] / sum(content_sizes)))
                            view.content_splitter.setSizes([top, total - top])
                        view._wide_actions = None
                        view._fit_action_row()
                        view.details.quiet = False
                        view.details._fresh = True
                        view.details._fit()
                        view.refresh_details()
                        area = self.screen().availableGeometry() if self.screen() else None
                        if area is not None:
                            self.setMinimumSize(
                                min(ui_scale.px(1000), area.width()),
                                min(ui_scale.px(640), area.height()))
                    finally:
                        if view is not None:
                            view.details.quiet = False
                QTimer.singleShot(0, settle)
            text = i18n.t("status.ui_scale", percent=target)
            QToolTip.showText(QCursor.pos(), text, self)

        ui_scale.apply_scale(target, QApplication.instance(), on_done=finish)

    def _toggle_high_contrast(self, checked):
        # live: no restart, and the choice is kept with the other settings
        apply_theme(QApplication.instance(), checked)
        if self.view is not None:
            self.view.high_contrast = bool(checked)
            self.view.save_config()
            self.view.refresh_details()

    # self-updater
    def _manual_check_app_update(self):
        self._check_app_updates(manual=True)

    def _auto_check_app_update(self):
        self._check_app_updates(manual=False)

    def _check_app_updates(self, manual=False):
        prefs = app_update.load_settings()
        if not manual:
            if not prefs.get("check", True):
                return
            if time.time() - int(prefs.get("last_check", 0)) \
                    < app_update.settings.CHECK_TTL:
                return
        token = self.github.token if self.github is not None else ""
        run_in_thread(
            self, app_update.fetch_update, token, True,
            prefs.get("skipped_version", ""),
            on_done=lambda info: self._on_app_update_checked(info, manual),
            on_error=lambda msg: self._on_app_update_error(msg, manual))

    def _on_app_update_checked(self, info, manual):
        prefs = app_update.load_settings()
        prefs["last_check"] = int(time.time())
        app_update.save_settings(prefs)
        if info is None:
            if manual:
                dialogs.info(self, "Up to date",
                             "You are using the latest version of dreamSort.")
            return
        if getattr(self, "_app_update_dialog", None) is not None:
            return
        dialog = UpdateAvailableDialog(info, self)
        dialog.update_btn.clicked.connect(
            lambda: self._download_app_update(info, dialog))
        dialog.finished.connect(
            lambda: setattr(self, "_app_update_dialog", None))
        self._app_update_dialog = dialog
        dialog.show()

    def _on_app_update_error(self, message, manual):
        if manual:
            dialogs.error(self, i18n.t("error.title.update_check_failed"), str(message))

    def _download_app_update(self, info, dialog):
        dialog.close()
        cancel_event = threading.Event()
        progress = UpdateProgressDialog(info, cancel_event, self)
        bridge = ProgressBridge(self)
        bridge.tick.connect(progress.update_progress)
        run_in_thread(
            self, app_update.download_asset, info,
            on_done=lambda path: self._on_app_update_downloaded(
                path, info, progress),
            on_error=lambda msg: self._on_app_update_download_failed(
                msg, progress),
            progress=bridge.tick.emit, cancel_event=cancel_event)
        progress.show()

    def _on_app_update_downloaded(self, path, info, progress):
        progress.accept()
        if not app_update.can_apply():
            webbrowser.open(info.html_url)
            dialogs.info(
                self, "Update downloaded",
                "The install folder cannot be replaced automatically, so "
                "the release page has been opened.")
            return
        if not dialogs.confirm(
                self, "Restart dreamSort",
                "The update passed SHA-256 verification. Restart dreamSort "
                "now to apply it?"):
            return
        app_update.stage_and_relaunch(path)
        QApplication.quit()

    def _on_app_update_download_failed(self, message, progress):
        progress.reject()
        dialogs.error(self, i18n.t("error.title.update_failed"), str(message))

    def _skip_app_version(self, tag):
        prefs = app_update.load_settings()
        prefs["skipped_version"] = str(tag)
        app_update.save_settings(prefs)

    def _recomp_analysis_root(self):
        # live recomp view first, then the path saved in config
        if self.view is not None and self.view.recomp.root_path:
            return self.view.recomp.root_path
        if self.view is not None:
            return self.view._saved_paths.get("recomp", "")
        return ""

    def _analyze_recomp_log(self):
        root = self._recomp_analysis_root()
        if not root:
            dialogs.info(
                self, i18n.t("recomp.log.title"),
                i18n.t("recomp.log.set_folder"))
            return
        report = recomp_log.analyze(root)
        if not report["found"]:
            dialogs.info(
                self, i18n.t("recomp.log.title"),
                report["summary"] + "\n\n" +
                i18n.t("recomp.log.expected_at")
                + redact_path(report["path"]))
            return
        dialogs.RecompLogDialog.show_report(self, report)

    def _build_view(self, mode):
        app_logging.info("Building view: mode=%s", mode)
        old = self.view
        if old is not None:
            old.hide()
            old.setParent(None)
            if old.shutdown(5000):
                old.deleteLater()
            else:
                # keep the object alive
                # TODO: never pruned
                self._orphaned_views.append(old)
        self.view = DreamSortView(mode, self.container)
        self.container_layout.addWidget(self.view)
        self._on_updater_busy(False)
        self._flush_pending_urls()
        self._flush_pending_archives()
        app_logging.info("View ready: mode=%s", mode)

    # gamebanana / protocol
    def open_gamebanana_catalog(self):
        if self.view is None:
            return
        # double-clicking the toolbar button must not stack two dialogs
        if self._gb_catalog_dialog is not None:
            self._gb_catalog_dialog.raise_()
            self._gb_catalog_dialog.activateWindow()
            return
        dialog = DownloadCenterDialog(
            self, (demo_client() if demo_enabled()
                   else self.gb_service.client),
            self.github.token if self.github is not None else "",
            prefs=read_view_prefs(), save_prefs=write_view_prefs,
            github_sources=read_github_sources(),
            save_sources=write_custom_sources,
            github_client=(github_demo_client() if demo_enabled()
                           else None))
        self._gb_catalog_dialog = dialog

        def sync_waiting():
            dialog.set_queued_count(self.gb_service.waiting_count())

        dialog.add_requested.connect(self._queue_gb_catalog_files)
        dialog.tool_requested.connect(self._queue_gb_tool_files)
        dialog.github_requested.connect(self._queue_github_requests)
        self.gb_service.queue_changed.connect(sync_waiting)
        sync_waiting()
        dialog.start()
        accepted = dialog.exec() == QDialog.Accepted
        self.gb_service.queue_changed.disconnect(sync_waiting)
        self._gb_catalog_dialog = None
        dialog.dispose()
        if accepted:
            self.gb_service.start_waiting()

    def _queue_github_requests(self, requests):
        if self.view is None:
            return
        for request in requests or []:
            kind = request.get("kind")
            if kind == "install":
                ready = (self.view.recomp.mods_path
                         if self.view.mode == "recomp"
                         else self.view.emulator.mods_path)
                if not ready:
                    dialogs.info(
                        self._gb_dialog_parent(), "Mod Downloader",
                        "Select a valid mods folder before installing a mod.")
                    return
                self.gb_service.install_archive(
                    request.get("url") or "", request.get("name") or "",
                    size=request.get("size") or 0,
                    sha256=request.get("sha256") or "",
                    context={"hold": True, "catalog": True},
                    record=request.get("record"),
                    profile=request.get("profile"))
            elif kind == "portable":
                self.gb_service.save_asset(
                    request.get("url") or "", request.get("name") or "",
                    size=request.get("size") or 0,
                    sha256=request.get("sha256") or "",
                    label=request.get("label") or "",
                    portable=request.get("portable") or "",
                    context={"hold": True})
            else:
                self.gb_service.save_asset(
                    request.get("url") or "", request.get("name") or "",
                    size=request.get("size") or 0,
                    sha256=request.get("sha256") or "",
                    label=request.get("label") or "",
                    context={"hold": True})

    def _queue_gb_catalog_files(self, mod_id, file_ids):
        if self.view is None:
            return
        ready = (self.view.recomp.mods_path if self.view.mode == "recomp"
                 else self.view.emulator.mods_path)
        if not ready:
            dialogs.info(
                self._gb_dialog_parent(), "GameBanana",
                "Select a valid mods folder before downloading a mod.")
            return
        pending_ids = [file_id for file_id in file_ids
                       if not self.gb_service.has_active_file(file_id)]
        if pending_ids:
            # one mod's files are held together and merged on install
            self.gb_service.queue_catalog_files(
                mod_id, pending_ids, client=self._gb_demo_client())

    def _queue_gb_tool_files(self, tool_id, file_ids):
        # tools import next to the app, so no mods folder is required
        pending_ids = [file_id for file_id in file_ids
                       if not self.gb_service.has_active_file(file_id)]
        if pending_ids:
            self.gb_service.queue_tool_files(
                tool_id, pending_ids, client=self._gb_demo_client())

    def _gb_demo_client(self):
        # the open dialog knows whether it fell back to the demo catalog
        dialog = self._gb_catalog_dialog
        if dialog is not None and dialog.demo_active():
            return demo_client()
        return None

    def _gb_dialog_parent(self):
        # the catalog is modal, so prompts raised meanwhile must sit above it
        return self._gb_catalog_dialog or self

    def _install_from_gb(self):
        url = dialogs.ask_text(self, "GameBanana Link",
                               "Paste a GameBanana mod link:")
        if url:
            self.gb_service.install_from_url(url)

    def _on_gb_profile(self, payload):
        profile = payload["profile"]
        file = payload["file"]
        pending = payload.get("pending")
        parent = self._gb_dialog_parent()
        if profile.get("kind") == "tool":
            size = (self.view._format_size(file.get("size") or 0)
                    if self.view is not None else "?")
            text = ("Import this GameBanana tool into dreamSort?\n\n"
                    "Name: %s\nAuthor: %s\nFile: %s\nSize: %s\n\n"
                    "It is unpacked into dreamSort's own tools folder and "
                    "added to More > Tools; nothing runs by itself."
                    % (profile.get("name", ""), profile.get("author") or "n/a",
                       file.get("name", ""), size))
            if dialogs.confirm(parent, "Import from GameBanana", text):
                self.gb_service.proceed_download(pending)
            else:
                self.gb_service.cancel_pending(pending)
            return
        options = (pending or {}).get("options") or []
        if options:
            picker = GameBananaFilesDialog(options, parent)
            accepted = picker.exec() == QDialog.Accepted
            selected = set(picker.selected_ids)
            picker.deleteLater()
            if not accepted:
                self.gb_service.cancel_pending(pending)
                return
            pending["files"] = [option for option in options
                                if str(option.get("id")) in selected]
            file = pending["files"][0]
            pending["file"] = file
        if (is_recomp_module(profile)
                and os.path.splitext(file.get("name") or "")[1].lower()
                != ".zip"):
            self.gb_service.cancel_pending(pending)
            dialogs.warn(
                parent, i18n.t("error.title.recomp_module"),
                i18n.t("error.msg.recomp_module_zip_only"))
            return
        want_mode = mode_for_profile(profile)
        if (want_mode and self.view is not None
                and self.view.mode != want_mode):
            if ((pending or {}).get("context") or {}).get("update_mod_id"):
                self.gb_service.cancel_pending(pending)
                dialogs.warn(parent, i18n.t("error.title.update"),
                             i18n.t("error.msg.update_mode_mismatch"))
                return
            # this section is only read by the recomp; do not install elsewhere
            if not dialogs.confirm(
                    parent, "Wrong Mode",
                    "'%s' is in %s, which only MHGU Recomp loads.\n\n"
                    "dreamSort is in %s mode right now. Switch to MHGU Recomp "
                    "and install it there?\n\n"
                    "No cancels this install; nothing is downloaded."
                    % (profile.get("name") or file.get("name") or "That mod",
                       profile.get("category") or "a Recomp section",
                       self.view._mode_label())):
                self.gb_service.cancel_pending(pending)
                return
            self._build_view(want_mode)
            self.view.save_config()
        size = (self.view._format_size(file.get("size") or 0)
                if self.view is not None else "?")
        files = (pending or {}).get("files") or [file]
        text = ("Name: %s\nAuthor: %s\nFile(s): %s\nSize: %s"
                % (profile.get("name", ""), profile.get("author", ""),
                   ", ".join(item.get("name", "") for item in files),
                   size if len(files) == 1 else "See selected files"))
        context = (pending or {}).get("context") or {}
        if context.get("queue_update") or dialogs.confirm(
                parent, "Install from GameBanana", text):
            self.gb_service.proceed_download(pending)
        else:
            self.gb_service.cancel_pending(pending)

    def _on_gb_archive(self, payload):
        ctx = payload.get("context") or {}
        if ctx.get("kind") == "tool":
            self._import_tool_archive(payload)
            return
        update_mod_id = ctx.get("update_mod_id")
        if update_mod_id and self.view is not None:
            update_id = str(update_mod_id)
            if update_id.startswith(ENGINE_MODULE_UPDATE_PREFIX):
                module_id = update_id[len(ENGINE_MODULE_UPDATE_PREFIX):]
                payload["update_dir"] = self.view._module_folder(module_id)
            else:
                payload["update_dir"] = (
                    self.view._module_folder(update_id)
                    if (self.view.mode == "recomp"
                        and update_id in self.view.recomp.modules)
                    else self.view._mod_folder(update_id))
            if (ctx.get("update_dir") and (
                    ctx["update_dir"] != payload.get("update_dir")
                    or ctx.get("update_mode") != self.view.mode)):
                dialogs.warn(self, i18n.t("error.title.update"),
                             i18n.t("error.msg.update_folder_changed"))
                return
            if (payload.get("update_dir") and payload.get("record")
                    and not payload["record"].get("github")):
                old_record = read_record(payload["update_dir"]) or {}
                if old_record.get("github"):
                    payload["record"]["github"] = old_record["github"]
        if (self.view is not None
                and (self.view._scanning
                     or self.view.current_state == "working")):
            self._pending_archives.append(payload)
            QTimer.singleShot(250, self._flush_pending_archives)
        elif self.view is not None:
            self._prepare_gb_package(payload)
        else:
            self._pending_archives.append(payload)

    def _import_tool_archive(self, payload):
        parent = self._gb_dialog_parent()
        profile = payload.get("profile") or {}
        file_payload = payload.get("file") or {}
        archive = payload.get("archive") or ""
        tool_id = str(profile.get("tool_id") or profile.get("mod_id") or "")
        service = getattr(self.window(), "gb_service", None)
        if tool_id == tool_registry.SELF_TOOL_ID:
            dialogs.info(parent, "Import Tool",
                         "That is dreamSort itself; it cannot be imported.")
            return
        if tool_id == tool_registry.BUNDLED_ARC:
            record = tool_registry.record_bundled_arcbarber(profile,
                                                            file_payload)
            if self.view is not None:
                self.view._status(
                    "arcBarber %s is bundled in dreamSort; use More > "
                    "arcBarber\u2026" % (record.get("version") or ""))
            return
        try:
            info = tool_registry.inspect_archive(archive)
        except ValueError as exc:
            dialogs.error(parent, i18n.t("error.title.import_tool"), str(exc))
            return
        if not info["entries"]:
            dialogs.error(parent, i18n.t("error.title.import_tool"),
                          i18n.t("error.msg.archive_no_executable"))
            return
        entry = tool_registry.default_entry(info, profile.get("name"))
        if tool_registry.needs_entry_choice(info, profile.get("name")):
            choices = [
                name for name in tool_registry.rank_entries(
                    info["entries"], profile.get("name"))
                if name.lower().endswith(".exe")]
            choices += [name for name in info["entries"]
                        if name not in choices]
            picked, ok = QInputDialog.getItem(
                parent, "Choose Tool Entry",
                "Executables in this archive:", choices, 0, False)
            if not ok or not picked:
                return
            entry = picked
        folder = tool_registry.tool_folder_name(profile)
        executables = ", ".join(info["executables"][:8]) or "none"
        text = ("Import tool '%s'%s?\n\n"
                "Target folder: tools/%s/\nEntry point: %s\n"
                "Executable files: %s\n\n"
                "Nothing runs until you launch it from More > Tools."
                % (profile.get("name", ""),
                   (" " + profile["version"]) if profile.get("version") else "",
                   folder, entry, executables))
        if not dialogs.confirm(parent, "Import Tool", text):
            return
        try:
            record = tool_registry.import_tool(archive, profile, file_payload,
                                               entry)
        except Exception as exc:
            dialogs.error(parent, i18n.t("error.title.import_tool"), str(exc))
            return
        if service is not None and payload.get("entry_id") is not None:
            service.mark_installed(payload["entry_id"])
        if self.view is not None:
            self.view._status("Imported tool '%s'. Open it from More > Tools."
                              % record["name"])

    def _prepare_gb_package(self, payload):
        if payload.get("batch_payloads"):
            run_in_thread(
                self, self._inspect_gb_batch, payload["batch_payloads"],
                on_done=lambda groups: self._on_gb_package_groups(payload, groups),
                on_error=self._on_gb_package_error)
            return
        profile = payload.get("profile") or {}
        archive = payload.get("archive") or ""
        extension = os.path.splitext(archive)[1].lower()
        is_zip = extension == ".zip"
        if is_recomp_module(profile) and not is_zip:
            self._on_gb_package_error(
                "Recomp Modules are currently supported from ZIP archives "
                "only. Choose a ZIP file for this GameBanana page.")
            return
        if extension in (".zip", ".7z"):
            def inspected(groups):
                # a plain 7z stays a single mod: that is what used to happen
                if extension == ".7z" and len(groups) <= 1:
                    groups = [{"id": "__root__", "name": ROOT_GROUP_NAME,
                               "member_prefix": "", "install_kind": "mod",
                               "has_manifest": False}]
                self._on_gb_package_groups(payload, groups)
            run_in_thread(
                self, inspect_package_groups, archive, profile,
                on_done=inspected,
                on_error=lambda message: self._on_gb_package_error(message))
            return
        self._on_gb_package_groups(payload, [{
            "id": "__root__", "name": ROOT_GROUP_NAME,
            "member_prefix": "",
            "install_kind": "mod",
            "has_manifest": False,
        }])

    @staticmethod
    def _inspect_gb_batch(payloads):
        result = []
        for item in payloads:
            archive = item.get("archive") or ""
            profile = item.get("profile") or {}
            if os.path.splitext(archive)[1].lower() in (".zip", ".7z"):
                result.append(inspect_package_groups(archive, profile))
            elif is_recomp_module(profile):
                raise ValueError("Recomp Modules require ZIP archives.")
            else:
                result.append([{"id": "__root__", "name": ROOT_GROUP_NAME,
                                "member_prefix": "", "install_kind": "mod",
                                "has_manifest": False}])
        return result

    def _on_gb_package_groups(self, payload, groups):
        # downloads finish while earlier prompts or installs are still open;
        # handle one archive at a time
        if self._gb_prompting or (
                self.view is not None
                and (self.view._scanning
                     or self.view.current_state == "working")):
            QTimer.singleShot(
                250, lambda: self._on_gb_package_groups(payload, groups))
            return
        self._gb_prompting = True
        try:
            self._resolve_gb_package_groups(payload, groups)
        finally:
            self._gb_prompting = False
            if self._pending_archives:
                QTimer.singleShot(250, self._flush_pending_archives)

    def _resolve_gb_package_groups(self, payload, groups):
        context = payload.get("context") or {}
        update_mod_id = context.get("update_mod_id")
        batch = payload.get("batch_payloads")
        group_sets = groups if batch else [groups]
        selected_sets = []
        for index, group_set in enumerate(group_sets):
            archive = ""
            if batch and index < len(batch):
                archive = ((batch[index].get("file") or {}).get("name")
                           or os.path.basename(batch[index].get("archive") or ""))
            selected = self._choose_gb_groups(payload, group_set, archive)
            if selected is None:
                return
            if not selected:
                dialogs.error(self, i18n.t("error.title.update"), i18n.t("error.msg.update_nothing_selected"))
                return
            selected_sets.append(selected)
        if update_mod_id:
            if not payload.get("update_dir") or not os.path.isdir(payload["update_dir"]):
                dialogs.error(self, i18n.t("error.title.update"), i18n.t("error.msg.mod_folder_missing"))
                return
            if (context.get("update_dir") and (
                    self.view is None
                    or self.view.mode != context.get("update_mode")
                    or self.view._updates_root() != context["update_root"])):
                dialogs.warn(self, i18n.t("error.title.update"),
                             i18n.t("error.msg.update_folder_changed"))
                return
            if not context.get("always_replace") and not dialogs.confirm(
                    self, "Replace mod content",
                    "Replace the installed mod content with the selected "
                    "downloaded content? The existing folder will be kept "
                    "until the replacement is ready."):
                return
        selected = selected_sets[0]
        if update_mod_id and self.view is not None:
            update_id = str(update_mod_id)
            is_module = update_id.startswith(ENGINE_MODULE_UPDATE_PREFIX)
            if (not is_module and self.view.mode == "recomp"
                    and update_id in self.view.recomp.modules):
                is_module = True
            if any((group.get("install_kind") == "module") != is_module
                   for selection in selected_sets for group in selection):
                dialogs.warn(self, i18n.t("error.title.update"),
                             i18n.t("error.msg.update_type_mismatch"))
                return
        if batch:
            if any(len(selection) != 1 for selection in selected_sets):
                dialogs.error(self, i18n.t("error.title.update"),
                              i18n.t("error.msg.update_pick_one_each"))
                return
            kinds = {selection[0].get("install_kind")
                     for selection in selected_sets}
            if len(kinds) != 1:
                dialogs.error(self, i18n.t("error.title.update"),
                              i18n.t("error.msg.update_same_type"))
                return
            payload["batch_groups"] = [selection[0]
                                       for selection in selected_sets]
        if any(group.get("install_kind") == "module" for group in selected):
            if self.view is not None and self.view.mode != "recomp":
                if update_mod_id:
                    dialogs.warn(self, i18n.t("error.title.update"),
                                 i18n.t("error.msg.update_module_cannot_replace"))
                    return
                if not dialogs.confirm(
                        self, "Switch to MHGU Recomp",
                        "This archive contains a Recomp Module, which cannot "
                        "be loaded by this setup. Switch to MHGU Recomp mode "
                        "before installing it?"):
                    return
                self._build_view("recomp")
                self.view.save_config()
        payload["selected_groups"] = selected
        if self.view is not None:
            self.view._install_downloaded(payload["archive"], payload)
        else:
            self._pending_archives.append(payload)

    def _choose_gb_groups(self, payload, groups, archive=""):
        context = payload.get("context") or {}
        update_mod_id = context.get("update_mod_id")
        wanted_id = str(context.get("gb_group_id") or "")
        is_github = bool((payload.get("record") or {}).get("github"))
        if is_github:
            # release archives carry their own manifest; never stamp ours over it
            groups = [dict(group, has_manifest=True) for group in groups]
        exclusive = bool(groups) and not update_mod_id and \
            groups_are_alternatives(groups)
        if exclusive:
            # an update already knows its folder; a bundle picks one of N
            groups = [dict(group, default_enabled=False) for group in groups]
        if wanted_id:
            selected = [group for group in groups
                        if str(group.get("id")) == wanted_id]
            if not selected:
                dialogs.info(self, "Update",
                             "The update changed its content folders. "
                             "Choose the replacement content.")
        else:
            selected = []
        if not selected and (wanted_id or len(groups) > 1
              or any(group.get("install_kind") == "unknown"
                     for group in groups)
              or any(group.get("install_kind") != "module"
                     and not group.get("has_manifest", False)
                     for group in groups)):
            prompt = None
            if archive:
                # batch downloads open one picker per archive: name it
                prompt = ("Choose one content folder to install from %s:"
                          % archive)
            dialog = GameBananaPackageDialog(
                payload.get("profile") or {}, groups, self,
                single_selection=bool(update_mod_id) or exclusive,
                prompt=prompt)
            accepted = dialog.exec() == QDialog.Accepted
            selected = dialog.selected_groups
            dialog.deleteLater()
            if not accepted:
                return None
        elif not selected:
            selected = list(groups)
        if update_mod_id:
            for group in selected:
                group["generate_manifest"] = (
                    group.get("install_kind") != "module"
                    and not group.get("has_manifest", False))
        elif is_github:
            for group in selected:
                group["generate_manifest"] = False
            if len(selected) == 1:
                selected[0]["exclusive"] = True
        elif exclusive:
            for group in selected:
                # one stable folder per mod, the variant lives in the record
                group["exclusive"] = True
        return selected

    def _on_gb_package_error(self, message):
        dialogs.error(self, i18n.t("error.title.gamebanana_archive"), message)
        if self._pending_archives:
            QTimer.singleShot(250, self._flush_pending_archives)

    def _on_gb_failed(self, message):
        dialogs.warn(self, i18n.t("error.title.downloads"), message)

    def _on_updater_statuses(self, payload):
        if self.view is not None:
            self.view.refresh_update_badges()
        if payload.get("error"):
            self.view and self.view._status(
                "Update check failed: %s" % payload["error"])

    def _on_updater_busy(self, busy):
        if self.view is None:
            return
        github = getattr(self, "github", None)
        busy_now = self.updater.busy() or (github is not None
                                           and github.busy())
        self.view.updates_btn.setEnabled(not busy_now)
        self.view.updates_progress_label.setVisible(busy_now)
        self.view.updates_progress.setVisible(busy_now)

    def _on_github_failed(self, message):
        dialogs.warn(self, i18n.t("error.title.github"), message)

    def _save_update_prefs(self):
        # cheap, and the next start reads it back
        if self.view is not None:
            self.view.save_config()

    def _on_gb_progress(self, message):
        if self.view is not None:
            self.view._status("Downloading %s..." % message.get("text", ""))

    def enqueue_protocol_url(self, url):
        self._pending_urls.append(url)
        self._flush_pending_urls()

    def attach_protocol_connection(self, socket):
        self._protocol_sockets.append(socket)
        socket.readyRead.connect(lambda: self._read_protocol_socket(socket))

    def _read_protocol_socket(self, socket):
        data = bytes(socket.readAll()).decode("utf-8", errors="replace")
        if data.strip():
            self.enqueue_protocol_url(data.strip())

    def _flush_pending_urls(self):
        if self.view is None:
            return
        while self._pending_urls:
            url = self._pending_urls.pop(0)
            self.gb_service.install_from_url(url)

    def _flush_pending_archives(self):
        if self.view is None:
            return
        if (self._gb_prompting or self.view._scanning
                or self.view.current_state == "working"):
            QTimer.singleShot(250, self._flush_pending_archives)
            return
        if self._pending_archives:
            payload = self._pending_archives.pop(0)
            self._prepare_gb_package(payload)

    def _save_app_config(self):
        if self.view is not None:
            self.view.save_config()
        dialogs.info(self, "Saved", "Settings written to:\n%s"
                     % redact_path(config_path()))

    def _set_github_token(self):
        # read-only token lifts the unauthenticated hourly quota
        github = getattr(self, "github", None)
        if github is None:
            return
        token = dialogs.ask_text(
            self, "GitHub Token",
            "A read-only token raises the 60 requests/hour limit.\n"
            "Leave empty to send none:", github.token)
        if token is None:
            return
        github.token = token.strip()
        self._save_update_prefs()
        if self.view is not None:
            self.view._status("GitHub token saved." if github.token
                              else "GitHub token cleared.")

    def _check_game_version(self):
        if self.view is not None:
            self.view.show_game_version_report()

    def _maybe_prompt_startup(self):
        if not self.isVisible():
            return
        from ..storage.config import CONFIG_NOTICES
        if CONFIG_NOTICES:
            dialogs.show_config_notices(self, list(CONFIG_NOTICES))
            CONFIG_NOTICES.clear()
        config = read_config()
        if not config.get("remember_mode"):
            self.prompt_mode_switch()
        self._flush_pending_urls()
        self._flush_pending_archives()

    def prompt_mode_switch(self):
        if self.view is None:
            return
        config = read_config()
        remember = bool(config.get("remember_mode", False))
        app_logging.debug("Mode switch requested: current=%s remember=%s",
                          self.view.mode, remember)
        mode, remember_now = dialogs.ModeSelectorDialog.ask(
            self, self.view.mode, remember)
        if mode is None:
            app_logging.debug("Mode switch cancelled")
            return
        self.view.remember_mode = remember_now
        config = read_config()
        config["mode"] = mode
        config["remember_mode"] = remember_now
        try:
            write_config(config)
        except OSError as exc:
            app_logging.warning("Could not save mode switch: %s", exc)
        app_logging.info("Mode switch: %s -> %s (remember=%s)",
                         self.view.mode, mode, remember_now)
        if mode != self.view.mode:
            self._build_view(mode)
            self.view.remember_mode = remember_now

    def closeEvent(self, event):
        app_logging.info("Closing main window")
        timer = getattr(self, "_startup_timer", None)
        if timer is not None:
            timer.stop()
        if self.view is not None:
            try:
                self.view.save_config()
            except Exception:
                app_logging.exception("Could not save config on close")
            try:
                self.view.shutdown(30000)
            except Exception:
                app_logging.exception("Could not shut down the view")
        for view in getattr(self, "_orphaned_views", []):
            try:
                view.shutdown(30000)
            except Exception:
                app_logging.exception("Could not shut down an orphaned view")
        try:
            self.gb_service.shutdown(30000)
        except Exception:
            app_logging.exception("Could not shut down the GameBanana service")
        try:
            self.github.shutdown()
        except Exception:
            app_logging.exception("Could not shut down the GitHub service")
        super().closeEvent(event)
        app_logging.info("Main window closed")
