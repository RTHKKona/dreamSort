# main window

import os
import threading
import time
from PySide6.QtCore import QEvent, QRectF, Qt, QSize, QTimer
from PySide6.QtGui import (
    QAction, QActionGroup, QColor, QCursor, QGuiApplication, QIcon,
    QKeySequence, QPainter, QPixmap
)
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QInputDialog, QMainWindow, QPushButton,
    QToolTip, QVBoxLayout, QWidget
)
from ..gamebanana.packages import (
    ROOT_GROUP_NAME, groups_are_alternatives, inspect_package_groups
)
from ..helpers.files import (
    format_size, open_external_path, open_external_url, open_in_file_explorer
)
from ..gamebanana.service import GameBananaService
from ..gamebanana.updater import Updater
from ..gamebanana.policy import is_recomp_module, mode_for_profile
from .gamebanana_catalog import GameBananaFilesDialog, GameBananaPackageDialog
from ..gamebanana.links import read_record
from ..gamebanana.demo import demo_client, demo_enabled
from ..github import records as github_records
from ..github.catalog import installer_asset, is_installer_repo, sha256_of
from ..github.client import GitHubClient
from ..github.service import GitHubUpdates
from ..storage.config import (
    language_preference, set_language_preference, set_ui_scale_preference
)
from .download_center import (
    DownloadCenterDialog, read_github_sources, read_view_prefs,
    write_custom_sources, write_view_prefs
)
from .update_dialog import ProgressBridge, UpdateAvailableDialog, UpdateProgressDialog
from .github_dialog import GitHubAccountDialog, RateLimitDialog
from ..errors import ErrorCode
from ..github.demo import github_demo_client
from ..github.modlist import ModListClient
from .view.common import ENGINE_MODULE_UPDATE_PREFIX
from ..analyzers import recomp_log
from ..constants import VERSION
from ..restart import relaunch
from ..storage import config_path, read_config, write_config
from ..toolbox import registry as tool_registry
from ..workers import run_in_thread
from ..redact import redact_path
from .theme import apply_theme, high_contrast
from . import theme as theme_ui
from .. import app_logging, app_update, i18n
from . import dialogs, icons, scale as ui_scale
from .view import DreamSortView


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
        self.container.setObjectName("themeRoot")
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
        self._announced_installers = set()
        self.gb_service.queue_changed.connect(self._notify_ready_installers)
        self.update_prefs = config.get("update_prefs") or {}
        self.updater = Updater(self.gb_service.client, self.update_prefs,
                               self._save_update_prefs, self)
        self.updater.statuses_ready.connect(self._on_updater_statuses)
        self.updater.busy_changed.connect(self._on_updater_busy)
        self.github = GitHubUpdates(config.get("github_token", ""),
                                    self.update_prefs,
                                    self._save_update_prefs, self)
        self._de_notified_tags = set()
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
        self._init_github_status_icon()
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
        self._update_check_timer = QTimer(self)
        self._update_check_timer.setSingleShot(True)
        self._update_check_timer.timeout.connect(self._auto_check_app_update)
        self._update_check_timer.start(10000)

    # window frame
    def _startup_screen(self):
        # screen under the cursor
        screen = QGuiApplication.screenAt(QCursor.pos())
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        return screen

    def _apply_startup_geometry(self):
        # Open on the screen under the cursor.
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

    def _init_github_status_icon(self):
        holder = QWidget(self.menuBar())
        holder.setObjectName("githubStatusCorner")
        layout = QHBoxLayout(holder)
        layout.setSpacing(0)
        button = QPushButton(holder)
        button.setObjectName("githubStatusBtn")
        button.setFlat(True)
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet(
            "QPushButton { border: none; background: transparent; padding: 0px; }")
        button.clicked.connect(
            lambda _checked=False: self._open_github_account())
        layout.addWidget(button, 0, Qt.AlignVCenter)
        self.menuBar().setCornerWidget(holder, Qt.TopRightCorner)
        self.github_status_btn = button
        self._refresh_github_status_icon()

    def _refresh_github_status_icon(self):
        button = getattr(self, "github_status_btn", None)
        if button is None:
            return
        values = theme_ui.tokens()
        github = getattr(self, "github", None)
        signed_in = bool(github is not None and github.token)
        icon_px = ui_scale.px(16)
        dpr = button.devicePixelRatioF() or 1.0
        colour = values.get("text") if signed_in else values.get("textMuted")
        base = icons.pixmap("github", colour or "#ffebcd", dpr, size=icon_px)
        logical = icon_px
        pix = QPixmap(base.size())
        pix.setDevicePixelRatio(dpr)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.drawPixmap(0, 0, base)
        dot_d = max(5.0, logical * 0.42)
        ring = max(1.0, dot_d * 0.2)
        cx, cy = logical - dot_d / 2.0 - 0.3, logical - dot_d / 2.0 - 0.3
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(values.get("menuBg") or values.get("window")))
        painter.drawEllipse(QRectF(cx - dot_d / 2.0, cy - dot_d / 2.0,
                                   dot_d, dot_d))
        inner = dot_d - 2 * ring
        painter.setBrush(QColor(values.get("success" if signed_in else "accent")))
        painter.drawEllipse(QRectF(cx - inner / 2.0, cy - inner / 2.0,
                                   inner, inner))
        painter.end()
        button.setIcon(QIcon(pix))
        button.setIconSize(QSize(icon_px, icon_px))
        button.setFixedSize(ui_scale.px(26), ui_scale.px(24))
        holder = button.parentWidget()
        lay = holder.layout() if holder is not None else None
        if lay is not None:
            lay.setContentsMargins(0, 0, ui_scale.px(8), 0)
        tip = i18n.t("status.github.icon_signed_in" if signed_in
                     else "status.github.icon_anonymous")
        button.setToolTip(tip)
        button.setAccessibleName(tip)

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

        account_action = QAction(t("menu.file.github_account"), self)
        account_action.triggered.connect(
            lambda _checked=False: self._open_github_account())
        file_menu.addAction(account_action)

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
        self.theme_menu = view_menu.addMenu(t("menu.view.theme"))
        self.theme_menu.aboutToShow.connect(self._refresh_theme_menu)
        self._theme_group = None
        self._theme_actions = []
        self._refresh_theme_menu()
        self.icons_menu = view_menu.addMenu(t("menu.view.icons"))
        open_icons = QAction(t("menu.view.icons_folder"), self)
        open_icons.triggered.connect(self._open_icons_folder)
        self.icons_menu.addAction(open_icons)
        reload_icons = QAction(t("menu.view.icons_reload"), self)
        reload_icons.triggered.connect(self._reload_icons)
        self.icons_menu.addAction(reload_icons)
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

        self.help_menu = menu_bar.addMenu(t("menu.help"))
        help_menu = self.help_menu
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

        # hidden unless Shift is held while opening Help
        self.help_debug_menu = help_menu.addMenu(t("menu.help.debug"))
        self._help_debug_action = self.help_debug_menu.menuAction()
        self._help_debug_action.setVisible(False)
        debug_download = QAction(t("menu.help.download_debug"), self)
        debug_download.triggered.connect(self._open_download_debug)
        self.help_debug_menu.addAction(debug_download)
        help_menu.aboutToShow.connect(self._sync_help_debug_menu)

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
        open_external_path(path)

    def _sync_help_debug_menu(self):
        self._set_help_debug_visible(QApplication.keyboardModifiers())

    def _set_help_debug_visible(self, modifiers):
        visible = bool(modifiers & Qt.ShiftModifier)
        self._help_debug_action.setVisible(visible)
        return visible

    def _open_download_debug(self):
        from .download_debug import DownloadDebugDialog, collect_download_debug
        dialog = DownloadDebugDialog(collect_download_debug(self), self)
        dialog.exec()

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
            self._refresh_github_status_icon()
            text = i18n.t("status.ui_scale", percent=target)
            QToolTip.showText(QCursor.pos(), text, self)

        ui_scale.apply_scale(target, QApplication.instance(), on_done=finish)

    def _toggle_high_contrast(self, checked):
        # live: no restart, and the choice is kept with the other settings
        apply_theme(QApplication.instance(), checked)
        self._refresh_github_status_icon()
        if self.view is not None:
            self.view.high_contrast = bool(checked)
            self.view.save_config()
            self.view.refresh_details()

    def _refresh_theme_menu(self):
        if getattr(self, "theme_menu", None) is None:
            return
        self.theme_menu.clear()
        for action in getattr(self, "_theme_actions", []):
            try:
                action.deleteLater()
            except RuntimeError:
                pass
        if self._theme_group is not None:
            try:
                self._theme_group.deleteLater()
            except RuntimeError:
                pass
        group = QActionGroup(self)
        group.setExclusive(True)
        actions = []
        current = theme_ui.current_theme_id()

        def add_theme(label, theme_id):
            action = QAction(label, self)
            action.setCheckable(True)
            action.setData(theme_id)
            action.setChecked(
                theme_id == current
                or (not current and theme_ui.is_default_theme_id(theme_id)))
            action.triggered.connect(
                lambda _checked=False, value=theme_id:
                self._select_theme(value))
            group.addAction(action)
            self.theme_menu.addAction(action)
            actions.append(action)

        try:
            entries = theme_ui.available_themes()
        except Exception as exc:
            app_logging.warning("Could not list themes: %s", exc)
            entries = []
        for entry in entries:
            add_theme(entry.name, entry.id)
        if not entries:
            add_theme(theme_ui.current_theme_name(), "")
        self.theme_menu.addSeparator()
        reload_action = QAction(i18n.t("menu.view.theme_reload"), self)
        reload_action.triggered.connect(self._reload_themes)
        self.theme_menu.addAction(reload_action)
        actions.append(reload_action)
        folder_action = QAction(i18n.t("menu.view.theme_folder"), self)
        folder_action.triggered.connect(self._open_themes_folder)
        self.theme_menu.addAction(folder_action)
        actions.append(folder_action)
        self._theme_group = group
        self._theme_actions = actions

    def _sync_theme_checks(self):
        current = theme_ui.current_theme_id()
        for action in getattr(self, "_theme_actions", []):
            if action.isCheckable():
                action.setChecked(
                    action.data() == current
                    or (not current
                        and theme_ui.is_default_theme_id(action.data())))

    def _select_theme(self, theme_id):
        apply_theme(QApplication.instance(), high_contrast(), theme_id)
        self._refresh_github_status_icon()
        if self.view is not None:
            self.view.theme = theme_ui.current_theme_id()
            self.view.save_config()
            self.view.refresh_details()
        self._sync_theme_checks()

    def _reload_themes(self):
        apply_theme(QApplication.instance(), high_contrast(),
                    theme_ui.current_theme_id())
        self._refresh_github_status_icon()
        if self.view is not None:
            current = theme_ui.current_theme_id()
            if getattr(self.view, "theme", "") != current:
                self.view.theme = current
                self.view.save_config()
            self.view.refresh_details()
        self._refresh_theme_menu()

    def _open_themes_folder(self):
        path = theme_ui.ensure_themes_dir()
        open_in_file_explorer(path)

    def _open_icons_folder(self):
        path = icons.ensure_dir()
        open_in_file_explorer(path)

    def _reload_icons(self):
        icons.refresh_icons()
        if self.view is not None:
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
            on_error_info=lambda err: self._on_app_update_error_info(
                err, manual))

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

    def _on_app_update_error_info(self, error, manual):
        rate_limited = getattr(error, "code", None) == ErrorCode.RATE_LIMITED
        if not manual:
            if rate_limited and self.view is not None:
                signed_in = bool(getattr(self, "github", None)
                                 and self.github.token)
                key = ("status.github.rate_limited_signed_in" if signed_in
                       else "status.github.rate_limited")
                self.view._status(i18n.t(key))
            return
        if rate_limited:
            self._show_github_rate_limit()
            return
        dialogs.error(self, i18n.t("error.title.update_check_failed"),
                      str(error))

    def _show_github_rate_limit(self):
        github = getattr(self, "github", None)
        signed_in = bool(github is not None and github.token)
        if RateLimitDialog.ask(self, signed_in):
            if self._open_github_account(retry_check=True):
                self._check_app_updates(manual=True)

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
            open_external_url(info.html_url)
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
                           else None),
            mod_list=(None if demo_enabled() else ModListClient(
                modules=self.view.mode == "recomp")))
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
                gh_info = (request.get("record") or {}).get("github") or {}
                if is_installer_repo(gh_info.get("owner"), gh_info.get("repo")):
                    choice = dialogs.de_archive_choice(
                        self, request.get("label") or request.get("name") or "")
                    if choice == "cancel":
                        continue
                    if choice == "installer":
                        self._download_repo_installer(
                            gh_info.get("owner"), gh_info.get("repo"))
                        continue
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
            elif kind == "tool":
                self.gb_service.install_archive(
                    request.get("url") or "", request.get("name") or "",
                    size=request.get("size") or 0,
                    sha256=request.get("sha256") or "",
                    context={"hold": True, "catalog": True, "kind": "tool"},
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
                name = request.get("name") or ""
                save_context = {"hold": True}
                if name.lower().endswith((".exe", ".msi")):
                    save_context["installer"] = True
                self.gb_service.save_asset(
                    request.get("url") or "", name,
                    size=request.get("size") or 0,
                    sha256=request.get("sha256") or "",
                    label=request.get("label") or "",
                    context=save_context)

    def _download_repo_installer(self, owner, repo):
        # fetch latest release in the background, then queue its installer exe
        if not owner or not repo:
            return
        token = self.github.token if self.github is not None else ""

        def fetch():
            release, _meta = GitHubClient(token).latest_release(owner, repo)
            return release

        def done(release):
            asset = installer_asset(release or {})
            if not asset:
                dialogs.warn(self, i18n.t("error.title.github"),
                             i18n.t("dialog.updates.no_installer_asset"))
                return
            self.gb_service.save_asset(
                asset["url"], asset.get("name") or "installer.exe",
                size=int(asset.get("size") or 0),
                sha256=sha256_of(asset), label="%s/%s" % (owner, repo),
                context={"installer": True})
            if self.view is not None:
                self.view._status(i18n.t("status.github.installer_queued",
                                         name="%s/%s" % (owner, repo)))

        run_in_thread(self, fetch, on_done=done,
                      on_error=lambda exc: dialogs.warn(
                          self, i18n.t("error.title.github"), str(exc)))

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
            size = (format_size(file.get("size") or 0, zero="0.0 B")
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
        size = (format_size(file.get("size") or 0, zero="0.0 B")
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
                    payload["record"]["github"] = github_records.after_gamebanana(
                        old_record["github"], payload["record"].get("version"))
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
                # the new view knows its folder only once it has scanned
                self.view.run_scan()
                payload["selected_groups"] = selected
                self._install_after_scan(payload)
                return
        payload["selected_groups"] = selected
        if self.view is not None:
            self.view._install_downloaded(payload["archive"], payload)
        else:
            self._pending_archives.append(payload)

    def _install_after_scan(self, payload):
        if self.view is None:
            return
        if self.view._scanning or self.view.current_state == "working":
            QTimer.singleShot(250, lambda: self._install_after_scan(payload))
            return
        self.view._install_downloaded(payload["archive"], payload)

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
        installer_items = (payload or {}).get("installer_items") or {}
        fresh = [row for row in installer_items.values()
                 if row.get("status") == "update_available"
                 and row.get("tag")
                 and row["tag"] not in self._de_notified_tags]
        if fresh:
            self._de_notified_tags.update(row["tag"] for row in fresh)
            if self.isVisible():
                QTimer.singleShot(
                    500, lambda rows=fresh: self._warn_de_updates(rows))

    def _warn_de_updates(self, rows):
        # one prompt per new DE release; ignored while busy or modal is open
        if self.view is None or not self.isVisible():
            return
        if (self.view._scanning or self.view.current_state == "working"
                or QApplication.activeModalWidget() is not None):
            QTimer.singleShot(1500, lambda: self._warn_de_updates(rows))
            return
        row = rows[0]
        text = i18n.t("dialog.updates.de_notice_body",
                      name=row.get("name") or "DE",
                      tag=row.get("tag") or "?",
                      installed=row.get("installed_tag") or "?")
        if dialogs.confirm(self, i18n.t("dialog.updates.de_notice_title"), text):
            self.view._update_from_list("installer", row["folder_id"])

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

    def _notify_ready_installers(self):
        # one prompt per finished installer download; menu action stays available
        ready = []
        for entry in self.gb_service.entries():
            if entry.get("status") != "ready" or entry["id"] in self._announced_installers:
                continue
            if not (entry.get("context") or {}).get("installer"):
                continue
            dest = str(entry.get("dest") or "")
            if not os.path.isfile(dest) or not dest.lower().endswith((".exe", ".msi")):
                continue
            self._announced_installers.add(entry["id"])
            ready.append(entry)
        if not ready or not self.isVisible():
            return
        if QApplication.activeModalWidget() is not None:
            for entry in ready:
                self._announced_installers.discard(entry["id"])
            QTimer.singleShot(2000, self._notify_ready_installers)
            return
        entry = ready[0]
        if dialogs.confirm(self, i18n.t("dialog.updates.run_installer_title"),
                           i18n.t("dialog.updates.run_installer_body",
                                  name=entry.get("filename") or "")):
            open_external_path(entry["dest"])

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

    def _open_github_account(self, retry_check=False):
        # device-flow sign-in or a read-only token lifts the anonymous quota
        github = getattr(self, "github", None)
        if github is None:
            return False
        refresh = getattr(self, "_refresh_github_status_icon", None)
        before = github.token
        dialog = GitHubAccountDialog(before, self)
        if dialog.exec() != QDialog.Accepted:
            if callable(refresh):
                refresh()
            return False
        token = str(dialog.token or "").strip()
        github.token = token
        self._save_update_prefs()
        if callable(refresh):
            refresh()
        if self.view is not None:
            if dialog.action == "signed_in":
                key = "status.github.signed_in"
            elif dialog.action == "sign_out":
                key = "status.github.signed_out"
            elif token:
                key = "status.github.token_saved"
            else:
                key = "status.github.token_cleared"
            self.view._status(i18n.t(key))
        return bool(retry_check and token and token != before)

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
        timer = getattr(self, "_update_check_timer", None)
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
