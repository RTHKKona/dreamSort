# resumable download

import hashlib
import http.client
import json
import os
import time
import urllib.error
import urllib.request

from PySide6.QtCore import Signal

from .. import app_logging
from ..constants import VERSION
from ..errors import ErrorCode
from ..github.portable import build_portable
from ..network import https_context
from .thread_worker import Worker

CHUNK = 64 * 1024
MAX_ATTEMPTS = 3
ROUNDS = 2
PROGRESS_INTERVAL = 0.1


class DownloadWorker(Worker):
    # one file, resumed from the .part if possible

    cancelled = Signal()

    def __init__(self, job):
        super().__init__(lambda: None)
        self.job = job
        self._label = "DownloadWorker"
        self._cancel = False
        self._last_progress_at = None
        self._speed = 0.0
        self._sample_at = None
        self._sample_bytes = 0

    def cancel(self):
        self._cancel = True

    def _state_path(self):
        return self.job["dest"] + ".part.json"

    def _partial_path(self):
        return self.job["dest"] + ".part"

    def _load_state(self):
        try:
            with open(self._state_path(), "r", encoding="utf-8") as handle:
                state = json.load(handle)
        except (OSError, ValueError):
            return {}
        return state if isinstance(state, dict) else {}

    def _save_state(self, state):
        try:
            with open(self._state_path(), "w", encoding="utf-8") as handle:
                json.dump(state, handle)
        except OSError:
            pass

    def _discard_partial(self):
        # a bad body must not be resumed
        for path in (self._partial_path(), self._state_path()):
            try:
                os.remove(path)
            except OSError:
                pass

    def _fetch_once(self, headers):
        request = urllib.request.Request(self.job["url"], headers=headers)
        return urllib.request.urlopen(request, timeout=self.job.get("timeout", 30),
                                      context=https_context())

    def _emit_progress(self, received, total, *, force=False):
        now = time.monotonic()
        if (not force and self._last_progress_at is not None
                and now - self._last_progress_at < PROGRESS_INTERVAL):
            return
        if not force and self._sample_at is not None and now > self._sample_at:
            instant = (received - self._sample_bytes) / (now - self._sample_at)
            if instant >= 0:
                self._speed = (instant if self._speed <= 0
                               else self._speed * 0.65 + instant * 0.35)
        self._sample_at = now
        self._sample_bytes = received
        self._last_progress_at = now
        self.progress.emit({
            "received": received,
            "total": total,
            "speed": int(self._speed),
            "text": self.job.get("label", "Downloading"),
            "entry_id": self.job.get("entry_id"),
        })

    def work(self):
        dest = self.job["dest"]
        url = self.job["url"]
        label = self.job.get("label", "Downloading")
        app_logging.info("Download start: %s -> %s", label, dest)
        expected_md5 = (self.job.get("expected_md5") or "").lower()
        expected_sha256 = (self.job.get("expected_sha256") or "").lower()
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        state = self._load_state()
        if state.get("url") != url:
            state = {}
        message = "Download failed."
        for round_index in range(ROUNDS):
            if round_index:
                # the previous body did not survive the checksum
                app_logging.warning("Download retry from scratch: %s", label)
                self._discard_partial()
                state = {}
            outcome, message = self._attempt(url, expected_md5, expected_sha256,
                                              state)
            if outcome == "cancel":
                app_logging.info("Download cancelled: %s", label)
                self.cancelled.emit()
                return
            if outcome == "ok":
                os.replace(self._partial_path(), dest)
                try:
                    os.remove(self._state_path())
                except OSError:
                    pass
                app_logging.info("Download complete: %s (%d bytes)",
                                 label, os.path.getsize(dest))
                final, bundle_error = self._finish_bundle(dest)
                self.finished.emit({"dest": final, "job": self.job,
                                    "bundle_error": bundle_error})
                return
        app_logging.error("Download failed: %s (%s)", label, message)
        self._discard_partial()
        code = (ErrorCode.CHECKSUM_MISMATCH if "checksum" in message.lower()
                else ErrorCode.DOWNLOAD_FAILED)
        self.fail(message, code=code)

    def _finish_bundle(self, dest):
        # app downloads can be wrapped into their portable folder archive
        portable = self.job.get("portable") or ""
        if not portable:
            return dest, ""
        try:
            os.makedirs(os.path.dirname(portable), exist_ok=True)
            raw_name = self.job.get("name") or os.path.basename(dest)
            build_portable(dest, raw_name, portable)
            try:
                os.remove(dest)
            except OSError:
                pass
            app_logging.info("Portable archive ready: %s", portable)
            return portable, ""
        except Exception as exc:
            app_logging.warning("Portable archive failed: %s (%s)",
                                portable, exc)
            return dest, str(exc)

    def _attempt(self, url, expected_md5, expected_sha256, state):
        # one burst of resumes, then the caller may restart clean
        partial = self._partial_path()
        for attempt in range(MAX_ATTEMPTS):
            if self._cancel:
                return "cancel", ""
            start = os.path.getsize(partial) if os.path.exists(partial) else 0
            headers = {"User-Agent": "dreamSort/%s" % VERSION.lstrip("v")}
            if start:
                headers["Range"] = "bytes=%d-" % start
                if state.get("etag"):
                    headers["If-Range"] = state["etag"]
            try:
                response = self._fetch_once(headers)
            except (urllib.error.URLError, urllib.error.HTTPError,
                    TimeoutError, OSError, http.client.HTTPException) as exc:
                app_logging.debug("Download attempt %d failed: %s (%s)",
                                  attempt + 1, url, exc)
                if attempt == MAX_ATTEMPTS - 1:
                    return "bad", "Download failed: %s" % exc
                time.sleep(0.6 * (attempt + 1))
                continue

            with response:
                status = getattr(response, "status", 200)
                existing = start if status == 206 else 0
                total_header = response.headers.get("Content-Length")
                total = existing + int(total_header) if total_header else 0
                app_logging.debug(
                    "Download HTTP %s: %s (resume=%d total=%d)",
                    status, url, existing, total)
                state["url"] = url
                state["etag"] = response.headers.get("ETag", "")
                self._save_state(state)
                # a new response starts a fresh speed window
                self._speed = 0.0
                self._sample_at = None

                mode = "ab" if existing else "wb"
                received = existing
                incomplete = False
                try:
                    with open(partial, mode) as out:
                        while True:
                            if self._cancel:
                                return "cancel", ""
                            chunk = response.read(CHUNK)
                            if not chunk:
                                break
                            out.write(chunk)
                            received += len(chunk)
                            self._emit_progress(received, total)
                except (OSError, http.client.HTTPException):
                    # a dropped connection otherwise looks like a clean eof
                    incomplete = True
                if not incomplete and total and received < total:
                    incomplete = True
                if incomplete:
                    if attempt == MAX_ATTEMPTS - 1:
                        return "bad", "Download failed: the connection kept dropping."
                    time.sleep(0.6 * (attempt + 1))
                    continue
            break
        else:
            return "bad", "Download failed after retries."

        if expected_md5:
            # read the finished file back, resumed pieces cannot be trusted
            actual = _hash_file(partial).hexdigest()
            if actual.lower() != expected_md5:
                return "bad", "Downloaded file failed the checksum."
        if expected_sha256:
            actual = _hash_file(partial, "sha256").hexdigest()
            if actual.lower() != expected_sha256:
                return "bad", "Downloaded file failed the checksum."
        self._emit_progress(received, total, force=True)
        return "ok", ""


def _hash_file(path, algorithm="md5"):
    digest = hashlib.new(algorithm)
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest
