# the mode view: per-concern mixins assembled into one widget

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget
from ...analyzers import EdenAnalyzer, RecompAnalyzer, RyujinxAnalyzer
from ... import app_logging


from .core import ViewCoreMixin
from .shell import ViewShellMixin
from .scanning import ViewScanMixin
from .list_emulator import ViewEmulatorListMixin
from .list_recomp import ViewRecompListMixin
from .toggling import ViewTogglingMixin
from .selection import ViewSelectionMixin
from .details import ViewDetailsMixin
from .details_recomp import ViewRecompDetailsMixin
from .tree import ViewTreeMixin
from .install import ViewInstallMixin
from .links import ViewLinksMixin
from .presets import ViewPresetsMixin
from .raw_list import ViewRawListMixin
from .cheats import ViewCheatsMixin
from .apply import ViewApplyMixin
from .launch import ViewLaunchMixin
from .profiles import ViewProfilesMixin
from .rules import ViewRulesMixin
from .sorting import ViewSortMixin


class DreamSortView(
        ViewCoreMixin, ViewShellMixin, ViewScanMixin, ViewEmulatorListMixin,
        ViewRecompListMixin, ViewTogglingMixin, ViewSelectionMixin,
        ViewDetailsMixin, ViewRecompDetailsMixin, ViewTreeMixin,
        ViewInstallMixin, ViewLinksMixin, ViewPresetsMixin, ViewRawListMixin,
        ViewCheatsMixin,
        ViewApplyMixin,
        ViewLaunchMixin, ViewProfilesMixin, ViewRulesMixin,
        ViewSortMixin, QWidget,):
    # one mode's ui
    def __init__(self, mode="ryujinx", parent=None):
        super().__init__(parent)
        self.setObjectName("themeView")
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
        self.raw_rows = {}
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
        self._pending_auto_sort_run = None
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

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # the page still has its old width here, so look again once laid out
        QTimer.singleShot(0, self._fit_action_row)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._splitter_centered:
            self._splitter_centered = True
            # wait for the layout pass
            QTimer.singleShot(0, self.apply_splitter_layout)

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
