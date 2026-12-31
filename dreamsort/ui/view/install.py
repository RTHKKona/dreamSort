# view install mixin: drop handling and install jobs

import os
import re
import tempfile
from PySide6.QtWidgets import QDialog
from ...gamebanana.packages import (
    ROOT_GROUP_NAME, batch_holds_separate_mods, groups_are_alternatives,
    inspect_package_groups, is_root_group, root_group_label, separate_mod_name
)
from ...gamebanana.policy import generated_manifest_metadata
from ..gamebanana_catalog import GameBananaPackageDialog
from ...gamebanana.links import read_record, update_record, write_record
from ...helpers.layout import is_mode_mismatch, sanitize_name
from ...install.commit import STAGING_PREFIX
from ...analyzers import trimmed as trimmed_arcs
from ...security import scan_paths
from ...workers import InstallWorker, PY7ZR_SUPPORT, run_in_thread, run_worker
from ...redact import redact_path
from ...rules import forge as rules_forge
from .common import ENGINE_MODULE_UPDATE_PREFIX, game_running_warning
from ... import app_logging, i18n, packs
from .. import dialogs


class ViewInstallMixin:
    # importing
    def _on_paths_dropped(self, paths):
        if not paths:
            return
        self._begin_install([str(path) for path in paths])

    def _begin_install(self, items):
        # one gate for every entry point: a drop, the Import Mods dialog and
        # downloaded archives all have to notice a container that holds several
        # complete mods before anything is copied
        if self.current_state == "working" or not items:
            return
        if self._drop_context is not None:
            return  # the previous package is still being inspected
        items = [str(item) for item in items]
        self._drop_context = {"items": items}
        self._status("Checking the selected mods...")
        run_in_thread(self, self._inspect_drop, items,
                      on_done=self._on_drop_inspected,
                      on_error=self._on_drop_inspect_error)

    @staticmethod
    def _drop_looks_like_container(path):
        # cheap gate: a mod root holds content markers itself
        markers = {"romfs", "exefs", "nativnx", "arc", "scenes",
                   "engine_modules", "cheats"}
        try:
            entries = list(os.scandir(path))
        except OSError:
            return False
        if any(entry.is_file() and entry.name.lower().startswith("manifest.")
               for entry in entries):
            return False
        if any(entry.is_dir() and entry.name.lower() in markers
               for entry in entries):
            return False
        return sum(1 for entry in entries if entry.is_dir()) > 1

    @staticmethod
    def _inspect_drop(items):
        results = []
        for item in items:
            info = {"groups": [], "alternatives": False}
            try:
                if os.path.isdir(item):
                    if not ViewInstallMixin._drop_looks_like_container(item):
                        results.append(info)
                        continue
                elif os.path.splitext(item)[1].lower() not in (".zip", ".7z"):
                    results.append(info)
                    continue
                groups = inspect_package_groups(item)
                if len(groups) > 1:
                    info["groups"] = groups
                    info["alternatives"] = groups_are_alternatives(groups)
            except Exception:
                pass  # the installer reports the real error
            results.append(info)
        return results

    def _on_drop_inspected(self, results):
        context = self._drop_context
        self._drop_context = None
        if self._closing or not context:
            return
        items = list(context["items"])
        chosen_groups = []
        for index, item in enumerate(items):
            info = results[index] if index < len(results) else None
            group = None
            if info and info.get("alternatives"):
                group = self._ask_drop_variant(item, info["groups"])
                if group is None:
                    self._status("Install cancelled.")
                    return
                if os.path.isdir(item) and group.get("member_prefix"):
                    # a folder drop: install only the chosen subtree
                    items[index] = os.path.join(
                        item, *[part for part in group["member_prefix"].split("/")
                                if part])
                    group = None
            chosen_groups.append(group)
        meta = None
        if any(chosen_groups):
            meta = {"batch_groups": [
                group or {"id": "__root__", "name": ROOT_GROUP_NAME,
                          "member_prefix": "", "install_kind": "mod"}
                for group in chosen_groups]}
        self._install_mod_items(items, meta)

    def _ask_drop_variant(self, item, groups):
        name = os.path.basename(str(item).rstrip("\\/")) or "this package"
        # nothing is the default answer to "which one"
        groups = [dict(group, default_enabled=False) for group in groups]
        dialog = GameBananaPackageDialog(
            {"name": name}, groups, self, single_selection=True,
            prompt="%s holds %d separate mods. Install which one?"
                   % (name, len(groups)))
        accepted = dialog.exec() == QDialog.Accepted
        selected = dialog.selected_groups
        dialog.deleteLater()
        if not accepted or not selected:
            return None
        return selected[0]

    def _on_drop_inspect_error(self, message):
        context = self._drop_context
        self._drop_context = None
        if self._closing:
            return
        # inspection is a convenience; let the installer speak for a bad file
        self._install_mod_items((context or {}).get("items") or [])

    def _install_mod_items(self, items, gb_meta=None):
        if not items:
            return
        if self.mode == "recomp":
            if not self.recomp.root_path:
                dialogs.error(self, i18n.t("error.title.install"), i18n.t("error.msg.select_recomp_folder"))
                return
            root = self._get_current_path()
            ok, message, _suggested = self.recomp.structure_status(root)
            if not ok:
                dialogs.error(self, i18n.t("error.title.install"), message)
                return
            target_dir = self.recomp.mods_path
        else:
            if not self.emulator.mods_path:
                dialogs.error(self, i18n.t("error.title.install"), i18n.t("error.msg.select_mods_folder"))
                return
            target_dir = self.emulator.mods_path
        try:
            os.makedirs(target_dir, exist_ok=True)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.install"), i18n.t("error.msg.create_mods_folder_failed", error=redact_path(str(exc))))
            return

        # the checks walk the whole drop, so they run off the UI thread
        groups_per_item = self._install_groups_per_item(items, gb_meta or {})
        self._install_context = {"items": list(items),
                                 "gb_meta": gb_meta or {},
                                 "target_dir": target_dir,
                                 "groups_per_item": groups_per_item}
        self.progress_header.setText("Checking Mods...")
        self.progress_detail.setText(
            "Reading archives, scripts and pack markers...")
        self.progress_bar.setRange(0, 0)
        self._set_state("working")
        run_in_thread(self, self._check_install_items,
                      self._install_context["items"],
                      self._arc_reference_root(), self.mode != "recomp",
                      self.mode,
                      self._install_context["groups_per_item"],
                      on_done=self._on_install_checked,
                      on_error=self._on_install_check_error)

    @staticmethod
    def _install_groups_per_item(items, gb_meta):
        # the group choice _build_install_jobs will install
        batch = gb_meta.get("batch_groups") or []
        selected = gb_meta.get("selected_groups") or []
        groups = []
        for index in range(len(items)):
            if batch and index < len(batch):
                groups.append([batch[index]])
            else:
                groups.append(list(selected))
        return groups

    @staticmethod
    def _check_install_items(items, reference_root, check_trimmed, mode,
                             groups_per_item):
        # full trees and every .arc header, the slow part of a drop
        pack_hits = packs.scan_inputs(items)
        result = {"scripts": scan_paths(items),
                  "packs": pack_hits,
                  "pack_errors": [packs.pixelpack_error(h)
                                  for h in pack_hits],
                  "trimmed": [],
                  "forge": []}
        if check_trimmed:
            result["trimmed"] = trimmed_arcs.scan_paths(items, reference_root)
        if mode == "recomp":
            result["forge"] = ViewInstallMixin._forge_install_hits(
                items, groups_per_item)
        return result

    @staticmethod
    def _forge_install_hits(items, groups_per_item):
        # anything that would put the Switch loader under mods/
        hits = []
        for index, item in enumerate(items):
            groups = (groups_per_item[index]
                      if index < len(groups_per_item or ()) else [])
            for group in groups or (None,):
                if (group or {}).get("install_kind") == "module":
                    continue
                if rules_forge.warns_install(
                        "recomp", item,
                        (group or {}).get("member_prefix") or "",
                        (group or {}).get("member_paths")):
                    hits.append(os.path.basename(
                        str(item).rstrip("\\/")) or str(item))
                    break
        return hits

    def _on_install_checked(self, result):
        if self._closing:
            return
        context = self._install_context
        if not context:
            self._set_state("idle")
            return
        if result.get("forge"):
            app_logging.warning("Forge on Recomp install: %s",
                                ", ".join(result["forge"]))
            if not dialogs.ForgeOnRecompDialog.ask(self, result["forge"]):
                self._cancel_install(
                    "Install cancelled: %s" % rules_forge.RECOMP_WARNING)
                return
            context["allow_forge"] = True
        if result.get("scripts") and not dialogs.ScriptRiskDialog.ask(
                self, result["scripts"]):
            self._cancel_install(
                "Install cancelled: the mod ships script files.")
            return
        if result.get("trimmed") and not dialogs.TrimmedArcDialog.ask(
                self, result["trimmed"]):
            self._cancel_install(
                "Install cancelled: the mod ships trimmed .arc files.")
            return
        context["trimmed_items"] = {str(hit.get("item") or "")
                                    for hit in result.get("trimmed") or ()}
        if result.get("packs") and not dialogs.PackWarningDialog.ask(
                self, result["packs"]):
            # the 1337 line is shown in the status bar
            self._cancel_install(str(result["pack_errors"][0]))
            return
        self._install_context = None
        context["allow_scripts"] = bool(result.get("scripts"))
        try:
            self._build_install_jobs(context)
        except Exception as exc:
            self._cancel_install("")
            dialogs.error(self, i18n.t("error.title.install"), str(exc))

    def _on_install_check_error(self, message):
        self._install_context = None
        self._cancel_install("")
        dialogs.error(self, i18n.t("error.title.install"), message)

    def _cancel_install(self, status=""):
        self._install_context = None
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self._set_state("idle")
        if status:
            self._status(status)

    def _build_install_jobs(self, context):
        items = context["items"]
        gb_meta = context["gb_meta"]
        target_dir = context["target_dir"]
        record = gb_meta.get("record")
        profile = gb_meta.get("profile") or {}
        update_dir = gb_meta.get("update_dir")
        if update_dir and not os.path.isdir(update_dir):
            raise FileNotFoundError("The mod folder to update was not found.")
        payloads = gb_meta.get("batch_payloads") or []
        # a batch of whole mods stays a batch of folders: folding them into
        # one would bury every mod behind the first one's manifest
        separate = (bool(payloads) and not update_dir
                    and batch_holds_separate_mods(
                        gb_meta.get("batch_groups") or []))
        fold_batch = (bool(payloads) and len(items) > 1
                      and not update_dir and not separate)
        fold_name = None
        if fold_batch:
            # parts of one mod fold into one folder, so ask once about that
            # final folder rather than per part against sibling staging trees
            first_stem = os.path.splitext(
                os.path.basename(str(items[0]).rstrip("\\/")))[0]
            if self.mode == "recomp":
                first_stem = re.sub(r"^\d+_", "", first_stem).strip() or first_stem
            fold_name = profile.get("name") or first_stem
            if os.path.exists(os.path.join(target_dir, fold_name)) and \
                    not dialogs.confirm(
                        self, "Content Already Exists",
                        "'%s' already exists.\n\nOverwrite it?" % fold_name):
                self._cancel_install("")
                return
        used_names = set()
        reserved_targets = set()
        jobs = []
        handled = False
        for item_index, item in enumerate(items):
            item = item.strip().strip('"')
            payload = (payloads[item_index]
                       if separate and item_index < len(payloads) else None)
            item_record = (payload or {}).get("record") or record
            if not os.path.exists(item):
                dialogs.error(self, i18n.t("error.title.install"), i18n.t("error.msg.path_not_found", path=redact_path(item)))
                continue
            base = os.path.basename(item.rstrip("\\/"))
            lower = base.lower()
            if os.path.isfile(item) and lower.endswith(".txt"):
                if self.mode == "recomp":
                    self._install_recomp_cheat_txt(item)
                elif self.mode == "eden":
                    self._install_eden_cheat_txt(item)
                else:
                    self.import_cheat_file(item)
                handled = True
                continue
            extension = os.path.splitext(base)[1].lower()
            if self.mode == "recomp":
                pack = self._recomp_cheat_archive_pack(item)
                if pack:
                    if not dialogs.confirm(
                            self, "Cheat Pack",
                            "%s holds %d cheat .txt file%s.\n\nInstall them "
                            "into cheats/ instead of mods/?"
                            % (base, len(pack), "" if len(pack) == 1 else "s")):
                        continue
                    for member, text in sorted(pack.items()):
                        self._save_recomp_cheat_pack(
                            member, text, member, refresh=False)
                    handled = True
                    continue
            if extension == ".7z" and not PY7ZR_SUPPORT:
                dialogs.error(self, i18n.t("error.title.install"),
                              i18n.t("error.msg.install_py7zr"))
                continue
            stem = os.path.splitext(base)[0]
            kind = ("zip" if extension == ".zip" else
                    "7z" if extension == ".7z" else
                    "rar" if extension == ".rar" else "copy_tree")
            if self.mode == "recomp":
                dest_name = re.sub(r"^\d+_", "", stem).strip()
                if not dest_name:
                    continue
            else:
                dest_name = stem
            batch_groups = gb_meta.get("batch_groups")
            groups = ([batch_groups[item_index]] if batch_groups else
                      gb_meta.get("selected_groups")) or [{
                "id": "__root__", "name": ROOT_GROUP_NAME,
                "member_prefix": "",
                "install_kind": "mod",
            }]
            for group in groups:
                install_kind = group.get("install_kind", "mod")
                if install_kind == "unknown":
                    raise ValueError(
                        "Choose whether this GameBanana content is a mod or "
                        "a Recomp Module before installing.")
                if install_kind == "module" and self.mode != "recomp":
                    raise ValueError(
                        "Recomp Modules can only be installed in MHGU Recomp "
                        "mode.")
                group_record = dict(item_record) if item_record else None
                if group_record is not None:
                    # a fresh install re-decides this; only _on_install_finished
                    # sets it back when the new files are trimmed
                    group_record.pop("trimmed", None)
                group_id = str(group.get("id") or "__root__")
                group_name = root_group_label(profile, group)
                if group_record and group_record.get("gb_mod_id"):
                    group_record["gb_group_id"] = group_id
                    group_record["gb_group_name"] = group_name

                group_target = (self.recomp.engine_modules_path
                                if install_kind == "module"
                                else target_dir)
                module_name = str(group.get("module_name") or "")
                if install_kind == "module" and not module_name:
                    raise ValueError(
                        "Could not determine the Recomp Module name from "
                        "this archive.")
                if update_dir and os.path.isdir(update_dir):
                    commit_target = os.path.dirname(update_dir)
                    commit_name = os.path.basename(update_dir)
                elif install_kind == "module":
                    commit_target = group_target
                    commit_name = module_name
                    destination = os.path.join(group_target, commit_name)
                    if os.path.exists(destination) and not dialogs.confirm(
                            self, "Recomp Module Already Exists",
                            "Recomp Module '%s' already exists.\n\n"
                            "Overwrite it?" % commit_name):
                        continue
                else:
                    commit_target = group_target
                    profile_name = profile.get("name") or dest_name
                    display_name = fold_name if fold_batch else profile_name
                    if not fold_batch and not is_root_group(group) \
                            and not group.get("exclusive") \
                            and not group.get("single_mod"):
                        display_name = "%s - %s" % (display_name, group_name)
                    if separate and not fold_batch:
                        display_name = separate_mod_name(
                            profile_name, display_name, group, used_names)
                        used_names.add(sanitize_name(display_name))
                    commit_name = display_name
                    destination = os.path.join(group_target, commit_name)
                    if not fold_batch:
                        on_disk = os.path.exists(destination)
                        existing_record = (read_record(destination)
                                           if on_disk else None)
                        incoming_file_id = str(
                            (item_record or {}).get("gb_file_id")
                            or (gb_meta.get("file") or {}).get("id") or "")
                        existing_file_id = str(
                            (existing_record or {}).get("gb_file_id") or "")
                        incoming_mod_id = str(
                            (item_record or {}).get("gb_mod_id")
                            or profile.get("mod_id") or "")
                        sibling_part = bool(
                            existing_record and incoming_mod_id
                            and str(existing_record.get("gb_mod_id") or "")
                            == incoming_mod_id
                            and incoming_file_id and existing_file_id
                            and existing_file_id != incoming_file_id)
                        target_key = os.path.normcase(
                            os.path.abspath(destination))
                        if sibling_part or (target_key in reserved_targets
                                            and not on_disk):
                            # a different download of this page already owns
                            # the folder: keep this part in its own folder
                            taken = set(used_names)
                            if os.path.isdir(group_target):
                                for name in os.listdir(group_target):
                                    taken.add(name)
                                    taken.add(sanitize_name(name))
                            for job in jobs:
                                taken.add(sanitize_name(
                                    job["commit"]["dest_name"]))
                            commit_name = separate_mod_name(
                                profile_name, display_name, group, taken)
                            used_names.add(sanitize_name(commit_name))
                            destination = os.path.join(
                                group_target, commit_name)
                        elif on_disk:
                            if not dialogs.confirm(
                                    self, "Content Already Exists",
                                    "'%s' already exists.\n\nOverwrite it?"
                                    % commit_name):
                                continue
                        reserved_targets.add(os.path.normcase(
                            os.path.abspath(destination)))

                staging = tempfile.mkdtemp(
                    prefix=STAGING_PREFIX, dir=target_dir)
                self._install_staging.append(staging)
                jobs.append({
                    "kind": kind,
                    "src": item,
                    "dest": staging,
                    "label": commit_name,
                    "entry_id": ((payload or {}).get("entry_id")
                                 or gb_meta.get("entry_id")),
                    "trimmed": (install_kind != "module"
                                and item in (context.get("trimmed_items")
                                             or ())),
                    "require_manifest": (
                        # gamebanana archives have to carry a manifest, a
                        # github release is whatever the author attached
                        bool(item_record and item_record.get("gb_mod_id"))
                        and install_kind != "module"),
                    "allow_scripts": bool(context.get("allow_scripts")),
                    "member_prefix": group.get("member_prefix") or "",
                    "member_paths": group.get("member_paths"),
                    "allow_module": install_kind == "module",
                    "generate_manifest": bool(
                        group.get("generate_manifest")),
                    "commit": {
                        "target_dir": commit_target,
                        "dest_name": commit_name,
                        "install_kind": install_kind,
                        "forbid_forge": self.mode == "recomp",
                        "allow_forge": bool(context.get("allow_forge")),
                        "module_name": module_name,
                        "manifest_metadata": (
                            generated_manifest_metadata(
                                {**profile, "version": (
                                    (gb_meta.get("file") or {}).get("version")
                                    or profile.get("version", ""))}, group,
                                (gb_meta.get("file") or {}).get("id"))
                            if group.get("generate_manifest")
                            and install_kind != "module" else None),
                        "record": group_record,
                        "display_name": "" if update_dir else commit_name,
                        "replace_existing": bool(update_dir),
                    },
                })

        if gb_meta.get("batch_payloads") and jobs and not separate:
            if len(jobs) != len(items):
                raise ValueError("Every selected update archive must be installed.")
            if any(job["commit"]["install_kind"] != jobs[0]["commit"]["install_kind"]
                   for job in jobs):
                raise ValueError("Update content types do not match.")
            staging = tempfile.mkdtemp(prefix=STAGING_PREFIX, dir=target_dir)
            self._install_staging.append(staging)
            combined = dict(jobs[0])
            combined["kind"] = "combined"
            combined["dest"] = staging
            combined["components"] = jobs
            combined["entry_ids"] = [
                item.get("entry_id") for item in gb_meta["batch_payloads"]]
            combined["trimmed"] = any(job.get("trimmed") for job in jobs)
            combined["generate_manifest"] = any(
                job.get("generate_manifest") for job in jobs)
            jobs = [combined]

        if not jobs:
            if handled:
                # cheats landed directly; read them once the overlay is gone
                self._cancel_install("")
                self.run_scan()
            else:
                self._cancel_install("Nothing to install.")
            return
        self.progress_header.setText("Installing Mods...")
        self.progress_detail.setText("Preparing...")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        worker = InstallWorker(jobs)
        run_worker(self, worker,
                   on_done=self._on_install_finished,
                   on_error=self._on_install_error,
                   on_progress=self._on_install_progress)

    def _on_install_progress(self, message):
        total = max(message.get("total", 1), 1)
        index = message.get("index", 1)
        fraction = message.get("fraction")
        if fraction is None:
            fraction = index / total
        self.progress_bar.setValue(int(min(max(fraction, 0.0), 1.0) * 100))
        self.progress_detail.setText("Installing %s (%d/%d)"
                                     % (message.get("text", ""), index, total))

    def _on_install_finished(self, payload):
        installed = len(payload.get("done", []))
        mismatched = []
        for job in payload.get("done", []):
            if is_mode_mismatch(self.mode, job.get("layout_kind")):
                mismatched.append(job.get("label", ""))
        self._install_staging = []
        self._set_state("idle")
        errors = payload.get("errors") or []
        service = getattr(self.window(), "gb_service", None)
        for job in payload.get("done", []):
            entry_ids = job.get("entry_ids") or [job.get("entry_id")]
            if service is not None:
                for entry_id in entry_ids:
                    if entry_id is not None:
                        service.mark_installed(entry_id)
        # remember trimmed arcs so emulator rules keep asking for the plugin
        for job in payload.get("done", []):
            dest = job.get("final_dest") or ""
            if not job.get("trimmed") or not dest or not os.path.isdir(dest):
                continue
            record = read_record(dest) or {}
            if not record.get("trimmed"):
                record["trimmed"] = True
                write_record(dest, record)
        if errors:
            dialogs.error(self, i18n.t("error.title.install_failed"), "\n\n".join(errors))
            self.run_scan()
        if mismatched:
            dialogs.warn(self, i18n.t("error.title.mode_mismatch"),
                         i18n.t("error.msg.mode_mismatch", mods=", ".join(m for m in mismatched if m)))
        if installed:
            marker = getattr(self, "_mark_auto_sort_pending", None)
            if callable(marker):
                marker(True)
            after_check = getattr(self, "_auto_sort_after_install_enabled", None)
            if callable(after_check) and after_check():
                key_getter = getattr(self, "_auto_sort_key", None)
                self._pending_auto_sort_run = (
                    key_getter() if callable(key_getter) else None)
            self._status("Installed %d mod%s. Refreshing..."
                         % (installed, "" if installed == 1 else "s"))
            self.run_scan()
        elif not errors:
            self._status("Nothing was installed.")

    def _on_install_error(self, error_text):
        # the next scan sweeps whatever is left in staging
        self._install_staging = []
        self._set_state("idle")
        dialogs.error(self, i18n.t("error.title.install_failed"), error_text)
        self.run_scan()

    def _install_downloaded(self, archive, meta):
        # archive handed over by the gb service
        if self._emulator_running():
            title, message = game_running_warning(self.mode, "install")
            dialogs.warn(self, title, message)
            return
        if not archive or not os.path.exists(archive):
            dialogs.error(self, i18n.t("error.title.install"), i18n.t("error.msg.downloaded_archive_missing"))
            return
        batch = meta.get("batch_payloads")
        self._install_mod_items(
            [item["archive"] for item in batch] if batch else [archive],
            gb_meta=meta)

    # gamebanana hooks
    def _mod_record(self, mod_id):
        module_id = str(mod_id)
        if module_id.startswith(ENGINE_MODULE_UPDATE_PREFIX):
            module_id = module_id[len(ENGINE_MODULE_UPDATE_PREFIX):]
            path = self._module_folder(module_id)
        else:
            path = (self._module_folder(module_id)
                    if self.mode == "recomp"
                    and module_id in (getattr(self.recomp, "modules", None)
                                      or {})
                    else self._mod_folder(module_id))
        if not path or not os.path.isdir(path):
            return None
        return update_record(path)
