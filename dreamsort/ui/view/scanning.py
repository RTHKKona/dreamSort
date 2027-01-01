# view scanning mixin: scans, eden switch, auto-find

import os
import sys
import threading
from PySide6.QtCore import QTimer
from ..arcbarber_dialog import ArcBarberDialog
from ..progress_dialog import AutoFindProgressDialog
from ...helpers.files import open_in_file_explorer
from ...analyzers import RecompAnalyzer, eden_config
from ...workers import autofind as autofind_job, run_in_thread
from ..sections import CollapsibleSection
from ...redact import redact_path
from ... import app_logging, i18n
from .. import dialogs


class ViewScanMixin:
    # scanning
    def refresh_mods(self):
        # same as Scan, but reads the disk again first
        if self._closing or self._scanning or self.current_state == "working":
            return
        invalidator = getattr(self, "_invalidate_auto_sort_undo", None)
        if callable(invalidator):
            invalidator()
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
        invalidator = getattr(self, "_invalidate_auto_sort_undo", None)
        if callable(invalidator):
            invalidator()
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
        refresh_sort = getattr(self, "_after_scan_auto_sort_update", None)
        if callable(refresh_sort):
            refresh_sort()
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
            # rebuild so the list follows the adjusted order
            for index, clean in enumerate(self._recomp_load_order_ids()):
                data = self.recomp.mods.get(clean)
                if data is not None:
                    data["order"] = index
            self.populate_recomp_list(view_state)
            self._sync_raw_widget_order(
                self.recomp_mods_section.body.order_ids())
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
        refresh_sort = getattr(self, "_after_scan_auto_sort_update", None)
        if callable(refresh_sort):
            refresh_sort()
        self.save_config()
        self._maybe_check_updates()

    def _clear_scan_results(self):
        self.list_widget.clear_items()
        self.recomp_mods_section = None
        self.recomp_romfs_section = None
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
        self.raw_widget.clear_items()
        self.raw_rows = {}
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

    def open_arcbarber(self, mode="trim", sources=None):
        dialog = ArcBarberDialog(self, game_root=self._arcbarber_game_root(),
                                 mode=mode, sources=sources)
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
