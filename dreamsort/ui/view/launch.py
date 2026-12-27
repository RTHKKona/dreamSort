# view launch mixin: launching games and recomp watch

import os
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from ...launchers.process_watcher import ProcessWatcher
from ..recomp_issues_overlay import RecompIssuesOverlay
from ...helpers.files import open_in_file_explorer
from ..recomp_watch import RecompWatch, snapshot_log
from ...analyzers import recomp_log
from ...launchers import exit_codes, launch_eden, launch_recomp, launch_ryujinx
from ...redact import redact_path
from ... import app_logging, i18n
from .. import dialogs


class ViewLaunchMixin:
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
