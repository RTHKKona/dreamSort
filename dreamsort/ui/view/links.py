# view links mixin: gamebanana/github links and updates

import os
import threading
from ...gamebanana.updates import known_ids_for, pick_installable_file
from ...gamebanana.client import GameBananaClient
from ...gamebanana.links import (
    build_record, gamebanana_records, read_record, write_record
)
from ...gamebanana.urls import page_url, parse_link
from ...github.updates import pick_asset as pick_github_asset
from ...github.catalog import is_installer_repo, sha256_of
from ...rules.manifest import read_manifest
from ...install.commit import recover_interrupted, sweep_dir
from ...github.client import GitHubClient, GitHubError
from ...helpers.files import is_process_running, open_external_url
from ...github.urls import parse_repo
from ...workers import run_in_thread
from ...github import records as github_records
from .common import ENGINE_MODULE_UPDATE_PREFIX, game_running_warning
from ... import i18n, update_overview
from .. import dialogs


def _manifest_for(view, mod_id):
    loader = getattr(view, "_load_manifest_raw", None)
    return loader(mod_id) if callable(loader) else None


class ViewLinksMixin:
    def _open_gb_page(self, mod_id):
        record = self._mod_record(mod_id)
        if record and record.get("page_url"):
            open_external_url(record["page_url"])

    def _link_gb(self, mod_id):
        path = self._mod_folder(mod_id)
        if not path or not os.path.isdir(path):
            return
        url = dialogs.ask_text(self, "Link to GameBanana",
                               "Paste the mod's GameBanana page link:")
        if not url:
            return
        parsed = parse_link(url)
        if not parsed:
            dialogs.error(self, i18n.t("error.title.link_failed"),
                          i18n.t("error.msg.gamebanana_link_invalid"))
            return
        client = GameBananaClient()

        def fetch():
            return client.fetch_profile(parsed["mod_id"])

        def done(profile):
            file = pick_installable_file(profile, None)
            record = build_record(
                parsed["mod_id"], file["id"] if file else "",
                file["name"] if file else "",
                file.get("md5", "") if file else "",
                file.get("date", "") if file else "",
                profile.get("version", ""), known_ids_for(profile),
                category=profile.get("category", ""),
                super_category=profile.get("super_category", ""),
                tags=profile.get("tags", []))
            write_record(path, record)
            self._status("Linked to '%s'." % profile.get("name", mod_id))
            self.run_scan()

        run_in_thread(self, fetch, on_done=done,
                      on_error=lambda exc: dialogs.error(
                          self, i18n.t("error.title.link_failed"), str(exc)))

    def _check_update(self, mod_id):
        record = github_records.with_manifest(
            self._mod_record(mod_id), _manifest_for(self, mod_id))
        has_gb = bool(record and record.get("gb_mod_id"))
        has_gh = bool(github_records.source(record))
        if not has_gb and not has_gh:
            dialogs.info(self, "Updates",
                         "This mod has no GameBanana page or GitHub release "
                         "linked yet.")
            return
        if has_gb:
            self.check_updates(force=True, only=record.get("gb_mod_id"))
        if has_gh:
            source = github_records.source(record)
            self.check_github_updates(
                force=True,
                only=("%s/%s" % (source["owner"], source["repo"])).lower())

    def _update_mod(self, mod_id, file_id=None, queue_update=False):
        record = self._mod_record(mod_id)
        if not record or not record.get("gb_mod_id"):
            dialogs.info(self, "GameBanana",
                         "This mod is not linked to a GameBanana page yet.")
            return
        if self._emulator_running():
            title, message = game_running_warning(self.mode, "update")
            dialogs.warn(self, title, message)
            return
        update_id = str(mod_id)
        module_update = update_id.startswith(ENGINE_MODULE_UPDATE_PREFIX)
        module_id = (update_id[len(ENGINE_MODULE_UPDATE_PREFIX):]
                     if module_update else update_id)
        existing = (self._module_folder(module_id)
                    if (module_update or (self.mode == "recomp"
                                          and module_id in self.recomp.modules))
                    else self._mod_folder(module_id))
        if not existing or not os.path.isdir(existing):
            dialogs.error(self, i18n.t("error.title.update"), i18n.t("error.msg.mod_folder_missing"))
            return
        service = getattr(self.window(), "gb_service", None)
        if service is None:
            return
        self._status("Updating '%s'..." % mod_id)
        context = {"update_mod_id": update_id,
                   "update_dir": existing,
                   "update_mode": self.mode,
                   "update_root": self._updates_root(),
                   "queue_update": queue_update,
                   "always_replace": bool(
                       self.window().updater.prefs.get("always_replace", False)),
                   "want_file_id": ("" if isinstance(file_id, list)
                                    else str(file_id or "")),
                   **({"want_file_ids": file_id}
                      if isinstance(file_id, list) else {}),
                   "gb_group_id": str(record.get("gb_group_id") or "")}
        if file_id is None:
            # row-menu update: stay on the part this folder came from
            wanted = {"id": str(record.get("gb_file_id") or ""),
                      "filename": record.get("filename") or ""}
            if wanted["id"] or wanted["filename"]:
                context["want_files"] = [wanted]
        service.install_from_url(
            record.get("page_url") or page_url(record["gb_mod_id"]),
            context=context)

    def _link_github(self, mod_id):
        # a repo or a release link, the tag we install is the one recorded
        path = self._mod_folder(mod_id)
        if not path or not os.path.isdir(path):
            return
        text = dialogs.ask_text(
            self, "Link to GitHub",
            "Paste the repository link (github.com/owner/repo):")
        if not text:
            return
        parsed = parse_repo(text)
        if not parsed:
            dialogs.error(self, i18n.t("error.title.link_failed"),
                          i18n.t("error.msg.github_repo_link_invalid"))
            return
        github = getattr(self.window(), "github", None)
        client = GitHubClient(getattr(github, "token", ""))

        def fetch():
            # failures come back as text, the thread wrapper reports tracebacks
            try:
                release, _meta = client.latest_release(
                    parsed["owner"], parsed["repo"], force=True)
            except GitHubError as exc:
                return {"error": str(exc)}
            return {"release": release}

        def done(result):
            if result.get("error"):
                dialogs.error(self, i18n.t("error.title.link_failed"), result["error"])
                return
            release = result["release"]
            asset = pick_github_asset(release, "")
            if asset is None:
                dialogs.error(
                    self, i18n.t("error.title.link_failed"),
                    i18n.t("error.msg.no_installable_asset"))
                return
            github_records.link(path, parsed["owner"], parsed["repo"],
                                release.get("tag", ""),
                                asset["name"],
                                asset_id=asset.get("id") or 0,
                                sha256=sha256_of(asset))
            self._status("Linked to %s/%s at %s."
                         % (parsed["owner"], parsed["repo"],
                            release.get("tag", "") or "the newest release"))
            self.run_scan()

        run_in_thread(self, fetch, on_done=done,
                      on_error=lambda _exc: dialogs.error(
                          self, i18n.t("error.title.link_failed"),
                          i18n.t("error.msg.github_unreachable")))

    def _unlink_github(self, mod_id):
        path = self._mod_folder(mod_id)
        if path and github_records.unlink(path):
            self._status("Removed the GitHub link for '%s'." % mod_id)
            self.run_scan()

    def _check_github_update(self, mod_id):
        record = github_records.with_manifest(
            self._mod_record(mod_id), _manifest_for(self, mod_id))
        source = github_records.source(record)
        if not source:
            dialogs.info(self, "GitHub",
                         "This mod has no GitHub release linked yet.")
            return
        self.check_github_updates(
            force=True,
            only=("%s/%s" % (source["owner"], source["repo"])).lower())

    def _update_from_github(self, mod_id, want_asset=""):
        # same download + install path as gamebanana, different record
        github = getattr(self.window(), "github", None)
        if github is None:
            return
        if self._emulator_running():
            title, message = game_running_warning(self.mode, "update")
            dialogs.warn(self, title, message)
            return
        update_id = str(mod_id)
        module_update = update_id.startswith(ENGINE_MODULE_UPDATE_PREFIX)
        module_id = (update_id[len(ENGINE_MODULE_UPDATE_PREFIX):]
                     if module_update else update_id)
        existing = (self._module_folder(module_id)
                    if (module_update or (self.mode == "recomp"
                                          and module_id in self.recomp.modules))
                    else self._mod_folder(module_id))
        if not existing or not os.path.isdir(existing):
            dialogs.error(self, i18n.t("error.title.update"), i18n.t("error.msg.mod_folder_missing"))
            return
        plan = github.prepare_install(mod_id, want_asset=want_asset)
        if not plan:
            dialogs.info(self, "GitHub",
                         "No GitHub release is pending for this mod.")
            return
        plan["record"] = github_records.keep_gamebanana(existing,
                                                        plan["record"])
        plan["context"].update(
            update_mod_id=update_id,
            update_dir=existing, update_mode=self.mode,
            update_root=self._updates_root(),
            always_replace=bool(
                self.window().updater.prefs.get("always_replace", False)))
        service = getattr(self.window(), "gb_service", None)
        if service is None:
            return
        self._status("Updating '%s' from GitHub..." % module_id)
        service.install_archive(**plan)

    def _update_installer(self, folder_id):
        # download the repo's own installer; never unpack into load order
        github = getattr(self.window(), "github", None)
        item = github.installer_item(folder_id) if github is not None else None
        asset = (item or {}).get("asset") or {}
        service = getattr(self.window(), "gb_service", None)
        if not asset.get("url") or service is None:
            dialogs.info(self, i18n.t("error.title.github"),
                         i18n.t("dialog.updates.no_installer_asset"))
            return
        service.save_asset(
            asset["url"], asset.get("name") or "installer.exe",
            size=int(asset.get("size") or 0), sha256=sha256_of(asset),
            label="%s installer" % (item.get("name") or "DE"),
            context={"installer": True})
        self._status(i18n.t("status.github.installer_queued",
                            name=item.get("name") or "DE"))

    def _update_from_list(self, source, folder_id, file_id="", queue_update=False):
        # the updates dialog reports the row it acted on
        if source == "github":
            want = file_id if isinstance(file_id, str) else ""
            self._update_from_github(folder_id, want_asset=want)
        elif source == "installer":
            self._update_installer(folder_id)
        else:
            self._update_mod(folder_id, file_id, queue_update)

    def check_updates(self, force=True, only=None):
        # refresh the badges, force ignores the 24h gate
        updater = getattr(self.window(), "updater", None)
        root = self._updates_root()
        if updater is None or not root:
            if force:
                self._status("Select a mods folder first.")
            return
        busy = updater.busy()
        started = updater.check(self.mode, root, self._update_records(),
                                force=force, only=only)
        if force and not started:
            if busy:
                self._status("An update check is already running.")
            else:
                self._status("Nothing to check on GameBanana right now.")
        elif force:
            self._status("Checking GameBanana for updates...")

    def _maybe_check_updates(self):
        # after a scan, at most once per day
        self.check_updates(force=False)
        self.check_github_updates(force=False)

    def check_github_updates(self, force=True, only=None):
        # the release side, only for mods with a repo in their sidecar
        github = getattr(self.window(), "github", None)
        root = self._updates_root()
        if github is None or not root:
            if force:
                self._status("Select a mods folder first.")
            return
        busy = github.busy()
        started = github.check(self.mode, root, self._github_records(),
                               force=force, only=only,
                               installer_roots=self._installer_mod_roots())
        if force and not started:
            if busy:
                self._status("A GitHub check is already running.")
            else:
                self._status("Nothing to check on GitHub right now.")
        elif force:
            self._status("Checking GitHub for updates...")

    def _update_records(self):
        folders = {}
        if self.mode == "recomp":
            folders.update({
                mod_id: self._mod_folder(mod_id)
                for mod_id in self.recomp.mods
            })
            for mod_id in self.recomp.modules:
                folders[ENGINE_MODULE_UPDATE_PREFIX + mod_id] = (
                    self._module_folder(mod_id))
        else:
            for mod_id in self._rows_by_id:
                folders[mod_id] = self._mod_folder(mod_id)
        return gamebanana_records(folders)

    def _installer_mod_roots(self):
        # scan both emulator and recomp mods folders for local DE installs
        roots = [getattr(self.recomp, "mods_path", ""),
                 getattr(self.emulator, "mods_path", "")]
        return [root for root in roots if root]

    def _github_records(self):
        # rows that carry a github release source, including manifest links
        # installer-managed repos (DE) update through their own installer
        folders = {}
        if getattr(self, "mode", "") == "recomp":
            recomp = getattr(self, "recomp", None)
            for mod_id in getattr(recomp, "mods", ()) or ():
                folders[mod_id] = self._mod_folder(mod_id)
            for mod_id in getattr(recomp, "modules", ()) or ():
                folders[ENGINE_MODULE_UPDATE_PREFIX + mod_id] = (
                    self._module_folder(mod_id))
        for mod_id in (getattr(self, "_rows_by_id", None)
                       or getattr(self, "mod_rows", ()) or ()):
            folders.setdefault(mod_id, self._mod_folder(mod_id))
        for mod_id in (getattr(self, "module_rows", None) or ()):
            folders.setdefault(ENGINE_MODULE_UPDATE_PREFIX + mod_id,
                               self._module_folder(mod_id))
        records = {}
        for mod_id, folder in folders.items():
            record = read_record(folder) if folder else None
            manifest = _manifest_for(self, mod_id) or {}
            if not manifest and folder and os.path.isdir(folder):
                manifest = read_manifest(folder)[0] or {}
            record = github_records.with_manifest(record, manifest)
            source = github_records.source(record)
            if not source or is_installer_repo(source.get("owner"),
                                              source.get("repo")):
                continue
            records[mod_id] = record
        return records

    def _updates_root(self):
        if self.mode == "recomp":
            return self.recomp.root_path or ""
        return self.emulator.mods_path or ""

    def refresh_update_badges(self):
        # every mode shows the same badges from the merged update view
        updater = getattr(self.window(), "updater", None)
        github = getattr(self.window(), "github", None)
        states = update_overview.badges(
            (updater.items if updater is not None else {}) or {},
            (github.items if github is not None else {}) or {})
        for mod_id, row in self.mod_rows.items():
            text, kind = states.get(mod_id, ("", "none"))
            if hasattr(row, "set_badge"):
                row.set_badge(text, kind)
        for mod_id, row in self.module_rows.items():
            text, kind = states.get(
                ENGINE_MODULE_UPDATE_PREFIX + mod_id, ("", "none"))
            if hasattr(row, "set_badge"):
                row.set_badge(text, kind)
        self._refresh_updates_btn()

    def _refresh_updates_btn(self):
        # the button opens the list, so both sources count here
        updater = getattr(self.window(), "updater", None)
        github = getattr(self.window(), "github", None)
        counts = update_overview.counts(
            (updater.items if updater is not None else {}) or {},
            (github.items if github is not None else {}) or {})
        pending = counts.get("updates", 0)
        if pending:
            self.updates_btn.setText(
                i18n.t("shell.updates_badge", count=pending))
        else:
            self.updates_btn.setText(i18n.t("shell.check_updates"))
        linked = counts.get("linked", 0)
        tip = i18n.t("shell.check_updates.linked", count=linked)
        de_pending = sum(
            1 for item in (getattr(github, "installer_items", None) or {}).values()
            if item.get("status") == "update_available")
        if de_pending:
            tip += "\n" + i18n.t("shell.updates.installer_tip")
        self.updates_btn.setToolTip(tip)

    def show_updates(self):
        updater = getattr(self.window(), "updater", None)
        if updater is None:
            return
        github = getattr(self.window(), "github", None)
        dialog = dialogs.UpdatesDialog(
            self, updater,
            check=lambda: (self.check_updates(True),
                           self.check_github_updates(True)),
            github=github)
        dialog.exec()
        requests = dialog.requests
        dialog.deleteLater()
        for request in requests:
            self._update_from_list(*request, queue_update=len(requests) > 1)
        self.refresh_update_badges()

    def _sweep_staging(self):
        # clean leftovers before the next scan; deletion runs in the
        # background so a 2 GB staging tree cannot stall the scan
        if self.mode == "recomp":
            dirs = [self.recomp.mods_path] if self.recomp.mods_path else []
        else:
            dirs = [self.emulator.mods_path] if self.emulator.mods_path else []
        for directory in dirs:
            recover_interrupted(directory)
            threading.Thread(target=sweep_dir, args=(directory,),
                             daemon=True).start()

    def _emulator_running(self):
        if self.mode == "recomp":
            return any(is_process_running(n) for n in self.recomp.EXE_NAMES)
        names = ("ryujinx",) if self.mode == "ryujinx" else ("eden",)
        return any(is_process_running(n) for n in names)

    def import_mods_popup(self):
        kind, items = dialogs.ImportModsDialog.ask(self)
        if kind is None or not items:
            return
        self._begin_install(items)

    def open_gamebanana_catalog(self):
        self.window().open_gamebanana_catalog()
