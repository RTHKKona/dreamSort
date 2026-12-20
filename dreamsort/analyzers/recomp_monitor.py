# incremental reader for one recomp launch's log session

from __future__ import annotations

import os
import time

from .recomp_log import FindingCollector, _HEADER, _TIMESTAMP

MAX_READ_PER_POLL = 256 * 1024
MAX_BUFFER = 64 * 1024


def snapshot_log(path):
    # state before launch, used to tell the new session from an old log
    try:
        stat = os.stat(path)
    except OSError:
        return {"exists": False, "size": 0, "dev": 0, "ino": 0}
    return {
        "exists": True,
        "size": int(stat.st_size),
        "dev": int(getattr(stat, "st_dev", 0) or 0),
        "ino": int(getattr(stat, "st_ino", 0) or 0),
    }


def _identity(stat):
    return (int(getattr(stat, "st_dev", 0) or 0),
            int(getattr(stat, "st_ino", 0) or 0))


def _same_file(first, second):
    return bool(first[0] and first[1] and first == second)


class RecompLogSession:
    # polls only bytes appended by the current launch

    def __init__(self, path, before=None, clock=time.monotonic,
                 header_grace=3.0, max_findings=25):
        self.path = path
        self.before = dict(before or snapshot_log(path))
        self.clock = clock
        self.header_grace = float(header_grace)
        self.collector = FindingCollector(max_findings=max_findings)
        self.offset = 0
        self.partial = b""
        self.pending_lines = []
        self.waiting_header = False
        self._wait_started = None
        self._initialized = False
        self._identity = None
        self._grace_elapsed = False
        self.line_number = 0
        self.done = False

    def _reset_for_new_file(self):
        self.offset = 0
        self.partial = b""
        self.pending_lines = []
        self.waiting_header = False
        self._wait_started = None
        self._grace_elapsed = False

    def _initialize(self, stat):
        self._initialized = True
        self._identity = _identity(stat)
        before = self.before
        if not before.get("exists") or int(before.get("size", 0)) <= 0:
            self.offset = 0
            self.waiting_header = False
            return
        same = _same_file((before.get("dev", 0), before.get("ino", 0)),
                          self._identity)
        if same and stat.st_size >= int(before.get("size", 0)):
            # appended log: wait for the new session header
            self.offset = int(before.get("size", 0))
            self.waiting_header = True
            self._wait_started = self.clock()
        else:
            # truncated or replaced from the start
            self.offset = 0
            self.waiting_header = False

    def _header_seen(self, line):
        stripped = _TIMESTAMP.sub("", line, count=1).strip()
        return bool(_HEADER.match(stripped))

    def _emit_lines(self, lines, out):
        for line in lines:
            if not line.strip():
                continue
            self.line_number += 1
            finding = self.collector.feed_line(line, self.line_number)
            if finding is not None:
                out.append(finding)

    def _release_expired_header(self, out):
        if (self.waiting_header and self._wait_started is not None
                and self.clock() - self._wait_started >= self.header_grace):
            self.waiting_header = False
            self._grace_elapsed = True
            held = self.pending_lines
            self.pending_lines = []
            self._emit_lines(held, out)

    def _consume(self, lines, out):
        if not self.waiting_header:
            self._emit_lines(lines, out)
            return
        self.pending_lines.extend(lines)
        for index, line in enumerate(self.pending_lines):
            if self._header_seen(line):
                self.waiting_header = False
                rest = self.pending_lines[index + 1:]
                self.pending_lines = []
                self._emit_lines(rest, out)
                return
        # cap the wait if a build writes no header
        self._release_expired_header(out)
        if self.waiting_header and len(self.pending_lines) > 200:
            self.pending_lines = self.pending_lines[-200:]

    def poll(self):
        # return newly seen, deduplicated findings from this launch
        if self.done:
            return []
        try:
            stat = os.stat(self.path)
        except OSError:
            return []
        if not self._initialized:
            self._initialize(stat)
        else:
            identity = _identity(stat)
            if (self._identity and any(identity) and any(self._identity)
                    and identity != self._identity):
                self._reset_for_new_file()
                self._identity = identity
            elif stat.st_size < self.offset:
                self._reset_for_new_file()
        out = []
        try:
            with open(self.path, "rb") as handle:
                handle.seek(self.offset)
                chunk = handle.read(MAX_READ_PER_POLL)
        except OSError:
            return out
        if not chunk:
            self._release_expired_header(out)
            return out
        self.offset += len(chunk)
        self.partial += chunk
        if b"\n" in self.partial:
            complete, self.partial = self.partial.rsplit(b"\n", 1)
            lines = [part.decode("utf-8", "replace")
                     for part in complete.split(b"\n")]
            self._consume(lines, out)
        if len(self.partial) > MAX_BUFFER:
            self.partial = self.partial[-MAX_BUFFER:]
        return out

    def finish(self):
        # one last read plus any unterminated final line
        out = self.poll()
        if self.done:
            return out
        if self.partial:
            tail = self.partial.decode("utf-8", "replace")
            self.partial = b""
            if self.waiting_header:
                self._consume([tail], out)
            else:
                self._emit_lines([tail], out)
        if self.waiting_header and self.pending_lines:
            # no header before the process ended: only trust it if one arrived
            for index, line in enumerate(self.pending_lines):
                if self._header_seen(line):
                    self._emit_lines(self.pending_lines[index + 1:], out)
                    break
            self.pending_lines = []
        self.done = True
        return out

    def findings(self):
        return self.collector.result()