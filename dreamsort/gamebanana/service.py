# app-scoped gb glue

import os
import shutil
import tempfile
import time

from PySide6.QtCore import QObject, Signal

from .. import app_logging
from ..gamebanana.client import GameBananaClient
from ..gamebanana.links import build_record
from ..gamebanana.policy import check_profile, check_tool_profile
from ..gamebanana.updates import (
    current_files, current_tool_files, known_ids_for, pick_installable_file,
    pick_tool_file, resolve_files,
)
from ..gamebanana.urls import parse_link
from ..helpers.layout import sanitize_name
from ..storage import config_path
from ..workers import DownloadWorker, run_in_thread, run_worker


class GameBananaService(QObject):
    # outlives the view, hands archives to whoever is showing

    profile_ready = Signal(object)
    archive_ready = Signal(object)
    failed = Signal(str)
    progress = Signal(object)
    queue_changed = Signal()
    _download_cancelled = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.client = GameBananaClient()
        # queued hop back to the gui thread; a lambda would run on the worker's
        self._download_cancelled.connect(self._on_download_cancelled)
        self._pending = None
        self._active_threads = []
        self._queue = []
        self._next_id = 1
        self._active_entry = None
        self._batches = {}
        self._next_batch_id = 1

    # urls and profile fetch

    def install_from_url(self, text, context=None):
        app_logging.debug("GameBanana install request: %r", text)
        parsed = parse_link(text)
        if not parsed:
            app_logging.warning("Not a GameBanana link: %r", text)
            self.failed.emit("That does not look like a GameBanana link.")
            return
        app_logging.debug("GameBanana link parsed: %s", parsed)
        file_id = parsed.get("file_id")
        if parsed.get("kind") == "tool" and parsed.get("mod_id"):
            run_in_thread(self, self.client.fetch_tool_profile,
                          parsed["mod_id"],
                          on_done=lambda profile: self._on_tool_profile(
                              profile, file_id, context),
                          on_error=self._on_error)
            return
        if not parsed.get("mod_id"):
            # bare download link, the cdn name is all we get
            run_in_thread(self, self._probe_file, file_id,
                          on_done=lambda file: self._on_file_probe(
                              file, context),
                          on_error=self._on_error)
            return
        run_in_thread(self, self._fetch_profile, parsed["mod_id"],
                      on_done=lambda profile: self._on_profile(
                          profile, file_id, context),
                      on_error=self._on_error)

    def _on_tool_profile(self, profile, file_id=None, context=None):
        reason = check_tool_profile(profile)
        if reason:
            self.failed.emit(reason)
            return
        file = pick_tool_file(profile, want_id=file_id)
        if not file:
            self.failed.emit("No installable file found on that page.")
            return
        pending = {"profile": profile, "file": file,
                   "context": dict(context or {}, kind="tool")}
        self._pending = pending
        self.profile_ready.emit(
            {"profile": profile, "file": file, "pending": pending})

    def queue_tool_files(self, tool_id, file_ids, client=None):
        # a tool's files: queued like a mod batch, imported by the window
        client = client or self.client
        run_in_thread(self, client.fetch_tool_profile, str(tool_id),
                      on_done=lambda profile: self._on_tool_catalog_profile(
                          profile, list(file_ids)),
                      on_error=self._on_error)

    def _on_tool_catalog_profile(self, profile, file_ids):
        reason = check_tool_profile(profile)
        if reason:
            self.failed.emit(reason)
            return
        offered = {str(item.get("id")): item
                   for item in current_tool_files(profile)}
        if any(str(value) not in offered for value in file_ids):
            self.failed.emit("A selected GameBanana file is no longer available.")
            return
        files = [offered[str(value)] for value in file_ids]
        if any(not file.get("url") for file in files):
            self.failed.emit("A selected file has no direct download link.")
            return
        self.proceed_download({
            "profile": profile, "file": files[0], "files": files,
            "context": {"hold": True, "catalog": True, "kind": "tool"},
        })

    def _fetch_profile(self, mod_id):
        return self.client.fetch_profile(mod_id)

    def _probe_file(self, file_id):
        return self.client.probe_file(file_id)

    def _on_file_probe(self, file, context=None):
        # no page to check, so no section or game gate applies
        profile = {
            "mod_id": "",
            "name": os.path.splitext(file["name"])[0],
            "author": "",
            "version": "",
            "updated_at": "",
            "page_url": "",
            "files": [file],
        }
        self._start_download({"profile": profile, "file": file,
                              "context": context})

    def _on_profile(self, profile, file_id=None, context=None):
        reason = check_profile(profile)
        if reason:
            self.failed.emit(reason)
            return
        context = context or {}
        want_id = file_id or context.get("want_file_id")
        want_files = (context.get("want_files")
                      or context.get("want_file_ids") or [])
        if want_files:
            # recorded uploads: same file id, or the part's replacement upload
            files = resolve_files(profile, want_files)
            if not files:
                self.failed.emit("A selected GameBanana file is no longer available.")
                return
            pending = {"profile": profile, "file": files[0], "files": files,
                       "context": context}
            if context.get("auto_confirm"):
                self.proceed_download(pending)
                return
            self._pending = pending
            self.profile_ready.emit(
                {"profile": profile, "file": files[0], "pending": pending})
            return
        file = pick_installable_file(profile, None, want_id=want_id)
        if not file:
            self.failed.emit("No installable file found on that page.")
            return
        if want_id and str(file.get("id")) != str(want_id):
            self.failed.emit("The selected GameBanana file is no longer available.")
            return
        pending = {"profile": profile, "file": file, "context": context}
        if context.get("update_mod_id") and not want_id:
            files = current_files(profile)
            if len(files) > 1:
                pending["options"] = files
        if context.get("auto_confirm"):
            self._start_download(pending)
        else:
            self._pending = pending
            self.profile_ready.emit(
                {"profile": profile, "file": file, "pending": pending})

    def proceed_download(self, pending=None):
        # several confirmations can be open at once, so callers pass theirs
        pending = pending or self._pending
        if not pending:
            return
        if pending is self._pending:
            self._pending = None
        files = pending.get("files") or [pending["file"]]
        if any(not file.get("url") for file in files):
            self.failed.emit("A selected file has no direct download link.")
            return
        if len(files) == 1:
            pending["file"] = files[0]
            self._start_download(pending)
            return
        batch_id = self._next_batch_id
        self._next_batch_id += 1
        downloads = os.path.join(os.path.dirname(config_path()), "downloads")
        try:
            os.makedirs(downloads, exist_ok=True)
            directory = tempfile.mkdtemp(prefix="update-", dir=downloads)
            self._batches[batch_id] = {"expected": len(files), "payloads": []}
            for index, file in enumerate(files):
                context = dict(pending.get("context") or {})
                context.update(batch_id=batch_id,
                               batch_dir=os.path.join(directory, str(index)))
                self._start_download({"profile": pending["profile"], "file": file,
                                      "context": context})
        except OSError as exc:
            self._fail_batch({"context": {"batch_id": batch_id}})
            self.failed.emit("Could not prepare update downloads: %s" % exc)

    def queue_catalog_files(self, mod_id, file_ids, client=None):
        # one mod, several files: hold the whole set as a single batch
        client = client or self.client
        run_in_thread(self, client.fetch_profile, str(mod_id),
                      on_done=lambda profile: self._on_catalog_profile(
                          profile, list(file_ids)),
                      on_error=self._on_error)

    def _on_catalog_profile(self, profile, file_ids):
        reason = check_profile(profile)
        if reason:
            self.failed.emit(reason)
            return
        offered = {str(item.get("id")): item
                   for item in current_files(profile)}
        if any(str(value) not in offered for value in file_ids):
            self.failed.emit("A selected GameBanana file is no longer available.")
            return
        files = [offered[str(value)] for value in file_ids]
        if any(not file.get("url") for file in files):
            self.failed.emit("A selected file has no direct download link.")
            return
        # proceed_download turns a multi-file pending into one held batch
        self.proceed_download({
            "profile": profile, "file": files[0], "files": files,
            "context": {"hold": True, "catalog": True},
        })

    def cancel_pending(self, pending=None):
        if pending is None or pending is self._pending:
            self._pending = None

    # download queue

    def entries(self):
        # snapshot for the ui
        return list(self._queue)

    def active_count(self):
        return sum(1 for entry in self._queue
                   if entry["status"] in ("waiting", "queued", "downloading",
                                          "fetching"))

    def waiting_count(self):
        return sum(1 for entry in self._queue if entry["status"] == "waiting")

    def has_active_file(self, file_id):
        return any(str(entry["file"].get("id")) == str(file_id)
                   and entry["status"] in ("waiting", "queued", "downloading")
                   for entry in self._queue)

    def start_waiting(self):
        # entries added with context {"hold": True} sit here until released
        for entry in self._queue:
            if entry["status"] == "waiting":
                entry["status"] = "queued"
        self.queue_changed.emit()
        self._pump()

    def install_archive(self, url, name, size=0, context=None, record=None,
                        profile=None, sha256=""):
        # a direct file from a source that is not gamebanana
        if not url:
            self.failed.emit("That release has no downloadable file.")
            return
        pending = {
            "profile": profile or {"name": os.path.splitext(name or "")[0],
                                   "mod_id": "", "version": "",
                                   "page_url": "", "files": []},
            "file": {"id": "", "name": name or "download.zip", "url": url,
                     "size": int(size or 0), "md5": "",
                     "sha256": str(sha256 or ""), "date": ""},
            "context": context,
            "record": record,
        }
        self._start_download(pending)

    def save_asset(self, url, name, size=0, sha256="", label="",
                   portable="", context=None):
        # app builds, installers and portable archives: downloaded, never installed
        if not url:
            self.failed.emit("That release has no downloadable file.")
            return
        if portable:
            context = dict(context or {}, portable=portable)
        pending = {
            "profile": {"name": label or os.path.splitext(name or "")[0],
                        "mod_id": "", "version": "", "page_url": "",
                        "files": []},
            "file": {"id": "", "name": name or "download.bin", "url": url,
                     "size": int(size or 0), "md5": "",
                     "sha256": str(sha256 or ""), "date": ""},
            "context": dict(context or {}, save_only=True),
        }
        self._start_download(pending)

    def _start_download(self, pending):
        context = pending.pop("context", None) or {}
        hold = bool(context.get("hold"))
        profile, file = pending["profile"], pending["file"]
        record = pending.get("record")
        if not file.get("url"):
            self.failed.emit("That file has no direct download link.")
            return
        dest_dir = os.path.join(os.path.dirname(config_path()), "downloads")
        if context.get("batch_dir"):
            dest_dir = context["batch_dir"]
        try:
            os.makedirs(dest_dir, exist_ok=True)
            if (context.get("update_mod_id")
                    and not context.get("batch_dir")):
                dest_dir = tempfile.mkdtemp(prefix="update-", dir=dest_dir)
        except OSError as exc:
            self._fail_batch({"context": context})
            self.failed.emit("Could not prepare download: %s" % exc)
            return
        safe_name = sanitize_name(file["name"] or ("file-%s" % file["id"]),
                                  fallback="file-%s" % file["id"])
        dest = os.path.join(dest_dir, safe_name)
        portable_path = ""
        if context.get("portable"):
            portable_path = os.path.join(
                dest_dir, sanitize_name(context["portable"],
                                        fallback="portable.7z"))
        if context.get("catalog") or context.get("batch_id"):
            # several files of one page must stay tellable apart in the queue
            label = "%s - %s" % (profile.get("name") or safe_name,
                                 file.get("name") or safe_name)
        else:
            label = profile.get("name") or safe_name
        entry = {
            "id": self._next_id,
            "label": label,
            "filename": file.get("name") or safe_name,
            "status": "waiting" if hold else "queued",
            "received": 0,
            "total": int(file.get("size") or 0),
            "text": "",
            "profile": profile,
            "file": file,
            "context": context,
            "dest": dest,
            "record": record,
            "error": "",
        }
        if portable_path:
            entry["portable_dest"] = portable_path
        self._next_id += 1
        self._queue.append(entry)
        app_logging.info(
            "Download queued: %s (file=%s size=%s) -> %s",
            label, file.get("id"), file.get("size"), dest)
        self.queue_changed.emit()
        self._pump()

    def _pump(self):
        if self._active_entry is not None:
            return
        entry = next((item for item in self._queue
                      if item["status"] == "queued"), None)
        if entry is None:
            return
        entry["status"] = "downloading"
        entry["speed"] = 0
        entry["speed_at"] = None
        self._active_entry = entry
        job = {
            "url": entry["file"]["url"],
            "dest": entry["dest"],
            "file_id": entry["file"].get("id"),
            "expected_md5": entry["file"].get("md5", ""),
            "expected_sha256": entry["file"].get("sha256", ""),
            "name": entry["file"].get("name") or "",
            "portable": entry.get("portable_dest") or "",
            "label": entry["label"],
            "profile": entry["profile"],
            "file": entry["file"],
            "context": entry["context"],
            "entry_id": entry["id"],
            "record": entry.get("record"),
        }
        worker = DownloadWorker(job)
        entry["worker"] = worker
        entry_id = entry["id"]
        run_worker(self, worker, on_done=self._on_download_done,
                   on_error=self._on_download_error,
                   on_progress=self._on_download_progress)
        worker.cancelled.connect(
            lambda _id=entry_id: self._download_cancelled.emit(_id))
        self.queue_changed.emit()

    def _on_download_cancelled(self, entry_id):
        entry = self._entry_by_id(entry_id)
        if entry is not None:
            entry["worker"] = None
            entry["status"] = "canceled"
            if entry.get("dest"):
                self._discard_archive(entry["dest"])
            self._fail_batch(entry)
        if self._active_entry is entry:
            self._active_entry = None
        self.queue_changed.emit()
        self._pump()

    def _on_download_progress(self, message):
        entry = self._entry_by_id(message.get("entry_id"))
        if entry is None or entry.get("status") != "downloading":
            self.progress.emit(message)
            return
        entry["received"] = message.get("received", entry["received"])
        entry["total"] = message.get("total", entry["total"])
        entry["text"] = message.get("text", "")
        entry["speed"] = max(0, int(message.get("speed") or 0))
        entry["speed_at"] = time.monotonic()
        self.progress.emit(message)
        self.queue_changed.emit()

    def _discard_archive(self, dest):
        # drop whatever a cancelled job left behind
        for path in (dest, dest + ".part", dest + ".part.json"):
            try:
                os.remove(path)
            except OSError:
                pass

    def _on_download_done(self, payload):
        job = payload["job"]
        entry = self._entry_by_id(job.get("entry_id"))
        canceled = entry is not None and entry["status"] == "canceled"
        if entry is not None:
            entry["worker"] = None
        if self._active_entry is entry:
            self._active_entry = None
        if canceled:
            self._discard_archive(payload["dest"])
            self.queue_changed.emit()
            self._pump()
            return
        context = job.get("context") or {}
        if context.get("save_only"):
            # app builds and installers: downloaded only, nothing to install
            bundle_error = str(payload.get("bundle_error") or "")
            if entry is not None:
                entry["status"] = "ready"
                entry["dest"] = payload["dest"]
                entry["filename"] = os.path.basename(payload["dest"])
                entry["text"] = bundle_error
            if bundle_error:
                self.failed.emit(
                    "The portable archive could not be built (%s). "
                    "The release file was kept instead." % bundle_error)
            self.queue_changed.emit()
            self._pump()
            return
        profile, file = job["profile"], job["file"]
        # a non-gamebanana source brings its own record
        if context.get("kind") == "tool":
            record = job.get("record") or {
                "kind": "tool",
                "gb_tool_id": str(profile.get("tool_id")
                                  or profile.get("mod_id") or ""),
                "page_url": profile.get("page_url") or "",
            }
        else:
            record = job.get("record") or build_record(
                profile.get("mod_id"), file.get("id"), file.get("name"),
                file.get("md5", ""), file.get("date", ""),
                file.get("version") or profile.get("version", ""),
                known_ids_for(profile),
                category=profile.get("category", ""),
                super_category=profile.get("super_category", ""),
                tags=profile.get("tags", []))
        if entry is not None:
            entry["status"] = "ready"
            entry["dest"] = payload["dest"]
            entry["record"] = record
        ready = {
            "archive": payload["dest"],
            "profile": profile,
            "file": file,
            "record": record,
            "context": job.get("context"),
            "entry_id": job.get("entry_id"),
        }
        batch_id = (job.get("context") or {}).get("batch_id")
        batch = self._batches.get(batch_id)
        if batch is not None:
            batch["payloads"].append(ready)
            if len(batch["payloads"]) == batch["expected"]:
                payloads = batch["payloads"]
                self._batches.pop(batch_id)
                ready = dict(payloads[0])
                # own copy: per-file payloads keep their single-file record
                ready["record"] = dict(ready.get("record") or {})
                ready["batch_payloads"] = payloads
                ready["record"]["gb_file_ids"] = [
                    str(item["file"].get("id") or "") for item in payloads]
                self.archive_ready.emit(ready)
        elif not batch_id:
            self.archive_ready.emit(ready)
        self.queue_changed.emit()
        self._pump()

    def _on_download_error(self, message):
        worker = self.sender()
        entry = None
        if worker is not None:
            entry = next((item for item in self._queue
                          if item.get("worker") is worker), None)
        if entry is None:
            entry = self._active_entry
        canceled = entry is not None and entry["status"] == "canceled"
        if entry is not None:
            entry["worker"] = None
            if not canceled:
                entry["status"] = "error"
                entry["error"] = str(message)
            self._fail_batch(entry)
        if self._active_entry is entry:
            self._active_entry = None
        if not canceled:
            self.failed.emit(str(message))
        self.queue_changed.emit()
        self._pump()

    def _entry_by_id(self, entry_id):
        return next((item for item in self._queue if item["id"] == entry_id),
                    None)

    def _fail_batch(self, entry):
        batch_id = (entry.get("context") or {}).get("batch_id")
        if batch_id not in self._batches:
            return
        self._batches.pop(batch_id)
        for item in self._queue:
            if (item.get("context") or {}).get("batch_id") == batch_id \
                    and item["status"] in ("queued", "waiting", "ready"):
                if item["status"] == "ready" and item.get("dest"):
                    self._discard_archive(item["dest"])
                item["status"] = "canceled"

    def cancel_download(self, entry_id):
        entry = self._entry_by_id(entry_id)
        if entry is None:
            return
        worker = entry.get("worker")
        if worker is not None and hasattr(worker, "cancel"):
            worker.cancel()
        if entry["status"] in ("waiting", "queued", "downloading"):
            entry["status"] = "canceled"
            self._fail_batch(entry)
        if self._active_entry is entry:
            if worker is None:
                self._active_entry = None
                self._pump()
        self.queue_changed.emit()

    def remove_download(self, entry_id):
        # a running download must be canceled first: its worker still reports
        # back through the entry, which has to stay until it finishes
        entry = self._entry_by_id(entry_id)
        if entry is None or entry["status"] == "downloading":
            return False
        self._queue.remove(entry)
        self.queue_changed.emit()
        return True

    def mark_installed(self, entry_id):
        entry = self._entry_by_id(entry_id)
        if entry is not None:
            entry["status"] = "installed"
            self._cleanup_install_temp(entry_id)
            self.queue_changed.emit()

    def _cleanup_install_temp(self, entry_id):
        # update downloads live in private update-* folders; drop them once used
        entry = self._entry_by_id(entry_id)
        if entry is None:
            return
        context = entry.get("context") or {}
        batch_id = context.get("batch_id")
        if batch_id is not None:
            siblings = [item for item in self._queue
                        if (item.get("context") or {}).get("batch_id")
                        == batch_id]
            if any(item["status"] not in ("installed", "canceled", "error")
                   for item in siblings):
                return
            batch_dir = context.get("batch_dir") or ""
            root = os.path.dirname(batch_dir)
            if (os.path.basename(root).startswith("update-")
                    and os.path.dirname(root)):
                shutil.rmtree(root, ignore_errors=True)
            return
        if not context.get("update_mod_id"):
            return
        dest_dir = os.path.dirname(entry.get("dest") or "")
        if os.path.basename(dest_dir).startswith("update-"):
            shutil.rmtree(dest_dir, ignore_errors=True)

    def clear_finished(self):
        self._queue = [item for item in self._queue
                        if item["status"] in ("waiting", "queued",
                                              "downloading")]
        self.queue_changed.emit()

    # update checks live in gamebanana.updater

    def shutdown(self, timeout_ms=30000):
        # stop any in-flight jobs before teardown
        for entry in list(self._queue):
            worker = entry.get("worker")
            if worker is not None and hasattr(worker, "cancel"):
                worker.cancel()
        for thread, _worker in list(getattr(self, "_active_threads", [])):
            try:
                thread.quit()
                thread.wait(timeout_ms)
            except RuntimeError:
                pass

    def _on_error(self, message):
        app_logging.warning("GameBanana service error: %s", message)
        self.failed.emit(message)
