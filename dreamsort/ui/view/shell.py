# view shell mixin: ui construction, menus, download strip

import os
from PySide6.QtCore import QTimer, Qt, QRectF
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu,
    QProgressBar, QPushButton, QSizePolicy, QSplitter, QStackedWidget, QVBoxLayout,
    QWidget
)
from ...gamebanana.demo import demo_enabled
from ...toolbox.launch import launch_tool
from ..download_center import read_view_prefs, write_view_prefs
from ...helpers.files import open_in_file_explorer
from ..download_panel import DownloadQueuePanel, DownloadsDialog
from ..details_panel import DetailsPanel
from ..popup_button import PopupButton
from ..tree_view import ConflictTree
from ...storage import config_path
from ...toolbox import registry as tool_registry
from ..mod_list import ModListWidget, ModScrollArea
from ...redact import redact_path
from ..icons import action_icon, set_icon
from ... import i18n
from .. import dialogs, scale as ui_scale


class AutoSortButton(QPushButton):
    # small accent dot in the corner when new mods need a sort check

    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self._accent = False

    def accent(self):
        return self._accent

    def set_accent(self, on):
        on = bool(on)
        if on == self._accent:
            return
        self._accent = on
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self._accent:
            return
        try:
            from ..theme import token
            color = QColor(token("accent"))
        except Exception:
            color = QColor("#ffb74d")
        if not color.isValid():
            color = QColor("#ffb74d")
        ui_scale_now = max(0.5, min(1.6, ui_scale.factor()))
        diameter = max(5.0, 6.0 * ui_scale_now)
        margin = max(3.0, 4.0 * ui_scale_now)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QRectF(self.width() - margin - diameter,
                                   margin, diameter, diameter))
        painter.end()


class ViewShellMixin:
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
        for button, text in ((self.import_mods_btn, i18n.t("shell.import")),
                             (self.gamebanana_btn, i18n.t("shell.download")),
                             (self.refresh_btn, i18n.t("shell.refresh")),
                             (self.cheat_btn, i18n.t("shell.cheats")),
                             (self.more_btn, i18n.t("shell.more"))):
            button.setText(text if wide else "")

    # ui
    def _build_ui(self):
        root = QVBoxLayout(self)
        ui_scale.set_margins(root, 0, 0, 0, 0)
        ui_scale.set_spacing(root, 0)

        self.stack = QStackedWidget(self)
        self.stack.setObjectName("themeStack")
        root.addWidget(self.stack)

        self.main_page = QWidget(self.stack)
        self.main_page.setObjectName("themePage")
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
        bar.setObjectName("themeTopBar")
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
        set_icon(self.import_mods_btn, "import-mods")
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

        self.auto_sort_btn = AutoSortButton(t("shell.auto_sort"), bar)
        set_icon(self.auto_sort_btn, "auto-sort")
        self.auto_sort_btn.setToolTip(t("shell.auto_sort.tooltip"))
        self.auto_sort_btn.setEnabled(False)
        self.auto_sort_btn.clicked.connect(self.open_auto_sort)
        actions.addWidget(self.auto_sort_btn)

        # one Cheats dropdown where the three fixed buttons were
        self.cheat_menu = QMenu(bar)
        self.cheat_menu.setToolTipsVisible(True)
        self.cheat_menu.aboutToShow.connect(self._fill_cheat_menu)
        self.cheat_btn = PopupButton(t("shell.cheats"), self.cheat_menu, bar)
        self.cheat_btn.setText(t("shell.cheats"))
        set_icon(self.cheat_btn, "cheats")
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
        menu.addAction(action_icon("disable"),
                       i18n.t("menu.cheats.disable_all"),
                       self.clear_all_cheats)

    def _fill_more_menu(self):
        # filled on each open, so the icons follow the theme in use
        menu = self.more_menu
        menu.clear()
        for text, icon, tip, slot in (
                (i18n.t("menu.more.scan"), "scan",
                 i18n.t("menu.more.scan.tip"), self.run_scan),
                (i18n.t("menu.more.open_mods"), "open-folder",
                 i18n.t("menu.more.open_mods.tip"), self.open_mod_directory),
                (i18n.t("menu.more.autofind"), "auto-find",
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
        after_enabled = False
        after_check = getattr(self, "_auto_sort_after_install_enabled", None)
        if callable(after_check):
            after_enabled = after_check()
        after_action = menu.addAction(
            action_icon("auto-sort"),
            i18n.t("menu.more.auto_sort_after_install"),
            self._toggle_auto_sort_after_install)
        after_action.setCheckable(True)
        after_action.setChecked(bool(after_enabled))
        after_action.setToolTip(
            i18n.t("menu.more.auto_sort_after_install.tip"))
        undo_check = getattr(self, "_can_undo_auto_sort", None)
        if callable(undo_check) and undo_check():
            undo_slot = getattr(self, "_undo_auto_sort", None)
            if callable(undo_slot):
                menu.addAction(action_icon("auto-sort"),
                               i18n.t("menu.more.undo_auto_sort"),
                               undo_slot).setToolTip(
                    i18n.t("menu.more.undo_auto_sort.tip"))
        menu.addAction(action_icon("disable"), i18n.t("menu.more.disable_mods"),
                       self.clear_all_mods).setToolTip(
            i18n.t("menu.more.disable_mods.tip"))

    def _toggle_demo_catalog(self, checked=None):
        # persists in download_view so the next dialog opens in demo mode
        prefs = read_view_prefs()
        prefs["demo"] = (not prefs.get("demo") if checked is None
                         else bool(checked))
        write_view_prefs(prefs)
        self._status(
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

    def _legend_item(self, kind, text, parent):
        holder = QWidget(parent)
        holder.setObjectName("legendItem")
        box = QHBoxLayout(holder)
        ui_scale.set_margins(box, 0, 0, 0, 0)
        ui_scale.set_spacing(box, 4)
        swatch = QLabel(holder)
        swatch.setObjectName("legendSwatch")
        swatch.setProperty("kind", kind)
        ui_scale.set_fixed(swatch, w=10, h=10)
        box.addWidget(swatch)
        label = QLabel(text, holder)
        label.setObjectName("legendLabel")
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
        self.raw_button = QPushButton(t("shell.raw_view"), panel)
        self.raw_button.setObjectName("viewBtn")
        self.raw_button.setCheckable(True)
        ui_scale.set_limits(self.raw_button, min_w=90)
        self.view_group.addButton(self.list_button)
        self.view_group.addButton(self.tree_button)
        self.view_group.addButton(self.raw_button)
        self.list_button.clicked.connect(lambda: self.switch_view("list"))
        self.tree_button.clicked.connect(lambda: self.switch_view("tree"))
        self.raw_button.clicked.connect(lambda: self.switch_view("raw"))
        view_row.addWidget(self.list_button)
        view_row.addWidget(self.tree_button)
        view_row.addWidget(self.raw_button)
        view_row.addStretch(1)
        layout.addLayout(view_row, 0)

        legend_bar = QFrame(panel)
        legend_bar.setObjectName("legendBar")
        legend = QHBoxLayout(legend_bar)
        ui_scale.set_margins(legend, 8, 4, 8, 4)
        ui_scale.set_spacing(legend, 10)
        for kind, text in (
                ("wins", t("shell.legend.wins")),
                ("loses", t("shell.legend.loses")),
                ("loaded", t("shell.legend.loaded")),
                ("selected", t("shell.legend.selected")),
                ("disabled", t("shell.legend.disabled"))):
            item = self._legend_item(kind, text, legend_bar)
            self._legend_items.append(item)
            legend.addWidget(item)
        legend.addStretch(1)
        layout.addWidget(legend_bar, 0)

        self.view_stack = QStackedWidget(panel)
        self.list_widget = ModListWidget(accept_drops=True)
        self.list_widget.dropPaths.connect(self._on_paths_dropped)
        self.list_widget.reorderRequested.connect(
            lambda mod_id, index: self._on_reorder_requested(mod_id, index,
                                                             self.list_widget))
        self.list_scroll = ModScrollArea(self.list_widget)
        self.list_scroll.stepRequested.connect(self._step_selection)
        self.raw_widget = ModListWidget(accept_drops=True)
        self.raw_widget.dropPaths.connect(self._on_paths_dropped)
        self.raw_widget.entryDropped.connect(self._on_raw_entry_dropped)
        self.raw_widget.reorderRequested.connect(
            self._on_raw_reorder_requested)
        self.raw_scroll = ModScrollArea(self.raw_widget)
        self.raw_scroll.stepRequested.connect(self._step_selection)
        self.tree = ConflictTree(panel)
        self.view_stack.addWidget(self.list_scroll)
        self.view_stack.addWidget(self.tree)
        self.view_stack.addWidget(self.raw_scroll)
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
        self.download_summary.setProperty("role", "muted")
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
        bar.setObjectName("themeBottomBar")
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
        profile_label.setProperty("role", "muted")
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
        self.progress_detail.setProperty("role", "muted")
        card_layout.addWidget(self.progress_detail)

        layout.addWidget(card, 0, Qt.AlignHCenter)
        layout.addStretch(1)
        return overlay
