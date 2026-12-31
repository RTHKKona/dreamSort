# gui thread owner of github checks

import random
import time

from PySide6.QtCore import QObject, Signal

from ..workers import run_in_thread
from . import cache, installer_watch
from .catalog import sha256_of
from .client import GitHubClient, GitHubError
from .plan import ERROR_TTL, badges, build
from .updates import CHOICE, UPDATE

COOLDOWN = 15 * 60           # after a rate limit, leave the api alone a while
TTL = 24 * 60 * 60


class GitHubUpdates(QObject):
    # one check at a time, states out of the cached releases

    statuses_ready = Signal(object)
    busy_changed = Signal(bool)
    failed = Signal(str)

    def __init__(self, token="", prefs=None, save_prefs=None, parent=None):
        super().__init__(parent)
        self.token = str(token or "").strip()
        self.prefs = prefs if isinstance(prefs, dict) else {}
        self._save_prefs = save_prefs
        self.items = {}
        self.installer_items = {}
        self.summary = {"updates": 0, "current": 0, "linked": 0}
        self.error = ""
        self._mode = ""
        self._root = ""
        self._records = {}
        self._releases = {}
        self._checked_at = 0
        self._busy = False
        self._pending = None
        self._cooldown = 0.0
        self._installer_roots = []

    # prefs

    def on_launch(self):
        # off means only an explicit check touches the network
        return bool(self.prefs.get("on_launch", True))

    def set_on_launch(self, on):
        # one switch covers both sources
        self.prefs["on_launch"] = bool(on)
        self._save()

    def _save(self):
        if self._save_prefs is not None:
            self._save_prefs()

    def busy(self):
        return self._busy

    # checks

    def check(self, mode, root, records, force=False, only=None,
              installer_roots=None):
        # refresh what the cache cannot answer, then publish what we know
        if installer_roots is not None:
            self._installer_roots = list(installer_roots)
        if self._busy:
            self._pending = {"mode": mode, "root": root,
                             "records": dict(records or {}), "force": force,
                             "only": only, "installer_roots": None}
            return False
        installer_pairs = self._installer_pairs()
        if not root or (not records and not installer_pairs):
            self._pending = None
            self._mode, self._root = mode, root or self._root
            self._records = dict(records or {})
            self.items = {}
            self.summary = {"updates": 0, "current": 0, "linked": 0}
            self.installer_items = self._build_installer_items(installer_pairs)
            self.statuses_ready.emit(self._payload())
            return False
        self._pending = None
        self._mode, self._root = mode, root
        self._records = dict(records)
        self.error = ""
        data = cache.load(mode, root)
        self._releases, self._checked_at = data["releases"], data["checked_at"]
        plan = self._publish()
        due = [str(only)] if only else plan["due"]
        installer_due = self._installer_due(installer_pairs, only)
        fetch_due = list(dict.fromkeys(list(due) + installer_due))
        if not fetch_due:
            return False
        if not force:
            if not self.on_launch():
                return False
            if time.time() < self._cooldown:
                return False
        self._start(fetch_due)
        return True

    def _installer_pairs(self):
        # only sources whose local install we can find get notices
        pairs = []
        if not self._installer_roots:
            return pairs
        for source in installer_watch.installer_sources():
            local = installer_watch.local_installed(source, self._installer_roots)
            if local.get("installed_version"):
                pairs.append((source, local))
        return pairs

    def _installer_due(self, pairs, only):
        now = time.time()
        due = []
        for source, _local in pairs:
            key = "%s/%s" % (str(source["owner"]).lower(),
                             str(source["repo"]).lower())
            if only and str(only).lower() != key:
                continue
            entry = self._releases.get(key) or {}
            ttl = ERROR_TTL if entry.get("error") else TTL
            if not entry or now - int(entry.get("fetched_at") or 0) > ttl:
                due.append(key)
        return due

    def _build_installer_items(self, pairs):
        out = {}
        for source, local in pairs:
            key = "%s/%s" % (str(source["owner"]).lower(),
                             str(source["repo"]).lower())
            row = installer_watch.build_item(source, self._releases.get(key), local)
            out[row["folder_id"]] = row
        return out

    def _payload(self):
        return {"items": self.items, "summary": self.summary,
                "installer_items": self.installer_items, "error": self.error}

    def _start(self, due):
        self._busy = True
        self.busy_changed.emit(True)
        run_in_thread(self, self._fetch_many, due,
                      on_done=self._on_releases, on_error=self._on_error)

    def _fetch_many(self, keys):
        # worker thread, one request per repo
        client = GitHubClient(self.token)
        result = {}
        for index, key in enumerate(keys):
            owner, _, repo = key.partition("/")
            try:
                release, _meta = client.latest_release(owner, repo, force=True)
                result[key] = {"release": release}
            except GitHubError as exc:
                result[key] = {"error": "rate" if exc.rate_limited
                               else "failed", "message": str(exc)}
                if exc.rate_limited:
                    # a batch never keeps going after a rate limit
                    break
            if index < len(keys) - 1:
                time.sleep(random.uniform(0.2, 0.5))
        return result

    def _on_releases(self, result):
        now = time.time()
        result = result or {}
        cache.merge(self._releases, result, now)
        self._checked_at = int(now)
        self._releases = cache.prune(self._releases, self._checked_at)
        if self._mode and self._root:
            cache.save(self._mode, self._root, {"checked_at": self._checked_at,
                                                "releases": self._releases})
        if any(entry.get("error") == "rate" for entry in result.values()):
            self._cooldown = time.time() + COOLDOWN
        self.error = ""
        self._finish()
        pending = self._pending
        self._pending = None
        if pending is not None:
            self.check(**pending)
        else:
            self._publish()

    def _on_error(self, message):
        self._finish()
        self.error = str(message)
        pending = self._pending
        self._pending = None
        if pending is not None:
            self.check(**pending)
            return
        self.failed.emit(self.error)
        self.statuses_ready.emit(self._payload())

    def _finish(self):
        self._busy = False
        self.busy_changed.emit(False)

    def _publish(self):
        plan = build(self._records, self._releases, self.prefs, time.time())
        self.items, self.summary = plan["items"], plan["summary"]
        self.installer_items = self._build_installer_items(
            self._installer_pairs())
        self.statuses_ready.emit(self._payload())
        return plan

    def republish(self):
        # after a link change, no network
        self._publish()

    # prefs and ui helpers

    def ignore(self, folder_id):
        # skip the release tag being offered, not the whole repo
        item = self.items.get(folder_id) or {}
        repo, tag = item.get("repo") or "", item.get("tag") or ""
        if not repo or not tag or item.get("status") not in (UPDATE, CHOICE):
            return False
        ignored = self.prefs.setdefault("ignored", {})
        ignored[repo] = {"ignored_tag": tag}
        self._save()
        self.republish()
        return True

    def unignore(self, page_id):
        ignored = self.prefs.get("ignored") or {}
        key = str(page_id or "").lower()
        if key in ignored and isinstance(ignored[key], dict) \
                and "ignored_tag" in ignored[key]:
            ignored.pop(key)
            self._save()
            self.republish()
            return True
        return False

    def badges(self):
        return badges(self.items)

    def item(self, folder_id):
        return self.items.get(folder_id)

    def installer_item(self, folder_id):
        return self.installer_items.get(folder_id)

    def prepare_install(self, folder_id, want_asset=""):
        # what the download queue needs to replace this install, or None
        item = self.items.get(folder_id)
        if not item or item.get("status") not in (UPDATE, CHOICE):
            return None
        release = item.get("release") or {}
        asset = item.get("asset") or {}
        if want_asset:
            found = next((a for a in release.get("assets") or []
                          if a.get("name") == want_asset), None)
            if found is not None:
                asset = found
        if not asset.get("url"):
            return None
        owner, _, repo = str(item.get("repo") or "").partition("/")
        tag = release.get("tag") or ""
        sha256 = sha256_of(asset)
        github = {"owner": owner, "repo": repo, "tag": tag,
                  "asset": asset.get("name") or "",
                  "asset_id": int(asset.get("id") or 0),
                  "sha256": sha256}
        record = {"github": github,
                  "filename": asset.get("name") or "",
                  "version": tag,
                  "page_url": release.get("html_url") or "",
                  "installed_at": int(time.time())}
        profile = {"name": item.get("name") or repo or owner,
                   "version": tag,
                   "page_url": release.get("html_url") or "",
                   "mod_id": ""}
        return {"url": asset["url"],
                "name": asset.get("name") or ("%s-%s.zip" % (repo, tag)),
                "size": int(asset.get("size") or 0),
                "sha256": sha256,
                "context": {"update_mod_id": folder_id},
                "record": record,
                "profile": profile}

    def shutdown(self):
        pass
