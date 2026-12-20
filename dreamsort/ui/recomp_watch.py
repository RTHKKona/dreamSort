# debounced post-launch watcher around one recomp log session

from __future__ import annotations
from . import scale as ui_scale

import time

from PySide6.QtCore import QObject, QTimer, Signal

from ..analyzers.recomp_monitor import RecompLogSession, snapshot_log


class RecompWatch(QObject):
    # emits one ready batch per launch, then live updates while open
    ready = Signal(list)
    updated = Signal(list)

    def __init__(self, log_path, before=None, parent=None, poll_ms=500,
                 quiet_ms=1500, max_wait_ms=4000, clock=time.monotonic,
                 header_grace=3.0):
        super().__init__(parent)
        self.log_path = log_path
        self.session = RecompLogSession(
            log_path, before=before, clock=clock, header_grace=header_grace)
        self._clock = clock
        self._quiet_s = quiet_ms / 1000.0
        self._max_wait_s = max_wait_ms / 1000.0
        self._ready_emitted = False
        self._first_actionable = None
        self._last_action = None
        self._critical_seen = False
        self._timer = QTimer(self)
        self._timer.setInterval(int(poll_ms))
        self._timer.timeout.connect(self.poll_once)

    def start(self):
        self._timer.start()

    def stop(self):
        self._timer.stop()

    def popup_findings(self):
        return [finding for finding in self.session.findings()
                if finding.get("include", True)]

    def has_actionable(self):
        return any(finding.get("notify") and finding.get("include", True)
                   for finding in self.session.findings())

    def _absorb(self, new_findings):
        now = self._clock()
        changed = False
        for finding in new_findings:
            if not (finding.get("notify") and finding.get("include", True)):
                continue
            changed = True
            if self._first_actionable is None:
                self._first_actionable = now
            self._last_action = now
            if finding.get("severity") == "critical":
                self._critical_seen = True
        if not changed:
            return
        if self._ready_emitted:
            self.updated.emit(self.popup_findings())

    def _emit_ready(self):
        if self._ready_emitted:
            return
        self._ready_emitted = True
        self.ready.emit(self.popup_findings())

    def _maybe_ready(self):
        if self._ready_emitted or self._first_actionable is None:
            return
        if not self.has_actionable():
            return
        now = self._clock()
        quiet = self._last_action is not None and \
            now - self._last_action >= self._quiet_s
        waited = now - self._first_actionable >= self._max_wait_s
        if self._critical_seen or quiet or waited:
            self._emit_ready()

    def poll_once(self):
        new_findings = self.session.poll()
        self._absorb(new_findings)
        self._maybe_ready()
        return new_findings

    def finish(self):
        # flush the tail and show immediately when the process is gone
        self._timer.stop()
        new_findings = self.session.finish()
        self._absorb(new_findings)
        if not self._ready_emitted and self.has_actionable():
            self._emit_ready()
        return self.popup_findings()


__all__ = ["RecompWatch", "snapshot_log"]