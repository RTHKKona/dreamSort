# view core mixin: config, paths, packs, mode, chrome

import copy
import os
from PySide6.QtCore import QTimer
from ...analyzers import game_version
from ...constants import Colors, VERSION
from ...storage import read_config, write_config
from ...workers import run_in_thread
from ...redact import expand_path, redact_path, unredact_path
from ... import i18n, packs
from .. import dialogs


class ViewCoreMixin:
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
        self.theme = str(config.get("theme", "") or "")
        self.profiles = config.get("profiles", {}) or {}
        self.mod_profiles = config.get("mod_profiles", {}) or {}
        stored_folders = config.get("mod_folders")
        self.mod_folders = stored_folders if isinstance(stored_folders, dict) else {}
        self.rules_overrides = config.get("rules", {}) or {}
        stored_sort = config.get("auto_sort")
        self.auto_sort_state = (copy.deepcopy(stored_sort)
                                if isinstance(stored_sort, dict) else {})
        self.auto_sort_state.setdefault("pins", {})
        self.auto_sort_state.setdefault("rules", [])
        self.auto_sort_state.setdefault("show_unchanged", False)
        self.auto_sort_state.setdefault("last", {})
        self.auto_sort_state.setdefault("pending", {})
        self.auto_sort_state.setdefault("after_install", False)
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
            "theme": getattr(self, "theme", ""),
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
        stored_sort = read_config().get("auto_sort")
        stored_sort = (copy.deepcopy(stored_sort)
                       if isinstance(stored_sort, dict) else {})
        merged_sort = copy.deepcopy(stored_sort)
        current_sort = getattr(self, "auto_sort_state", None)
        if isinstance(current_sort, dict):
            current_copy = copy.deepcopy(current_sort)
            key_getter = getattr(self, "_folder_key", None)
            key = key_getter() if callable(key_getter) else None
            for field in ("pins", "rules", "last", "pending"):
                current_map = current_copy.get(field)
                base_map = stored_sort.get(field)
                if isinstance(current_map, dict):
                    merged_map = (dict(base_map)
                                  if isinstance(base_map, dict) else {})
                    merged_map.update(current_map)
                    if key and key not in current_map:
                        merged_map.pop(key, None)
                    merged_sort[field] = merged_map
                elif (field == "rules" and isinstance(base_map, dict)
                      and not current_map):
                    merged_sort[field] = copy.deepcopy(base_map)
            for field, value in current_copy.items():
                if field in ("pins", "rules", "last", "pending"):
                    if isinstance(value, dict):
                        continue
                    if (field == "rules" and not value
                            and isinstance(stored_sort.get("rules"), dict)):
                        continue
                merged_sort[field] = value
        config["auto_sort"] = merged_sort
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
        recomp_root = (getattr(self, "_saved_paths", {}) or {}).get("recomp") or ""
        if recomp_root and self.mode != "recomp":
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

    # chrome
    def _status(self, text):
        self.status_label.setText(text)

    def _set_state(self, state):
        # idle or working
        self.current_state = state
        updater = getattr(self, "_update_auto_sort_enabled", None)
        if callable(updater):
            updater()
        if state == "working":
            self.stack.setCurrentWidget(self.overlay_page)
        else:
            self.stack.setCurrentWidget(self.main_page)
            self.progress_bar.setValue(0)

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

    # utilities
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
