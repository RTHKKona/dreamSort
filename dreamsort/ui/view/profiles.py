# view profiles mixin: layout and mod profiles

import json
from PySide6.QtWidgets import QMenu
from ...gamebanana.links import read_record
from ...gamebanana.urls import page_url
from ..profile_dialog import ModProfilesDialog
from ...gamebanana import profiles as gb_profiles
from ...redact import redact_path
from ... import i18n
from .. import dialogs


class ViewProfilesMixin:
    # profiles
    def _refresh_profile_menu(self):
        names = sorted(self.profiles.keys(), key=lambda n: n.lower())
        current = self.profile_combo.currentText()
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItem(i18n.t("shell.profile.none"))
        for name in names:
            self.profile_combo.addItem(name)
        index = self.profile_combo.findText(current)
        self.profile_combo.setCurrentIndex(index if index >= 0 else 0)
        self.profile_combo.blockSignals(False)

    def _show_profile_menu(self):
        menu = QMenu(self)
        menu.addAction(i18n.t("profile.menu.save"), self.save_profile)
        current = self.profile_combo.currentText()
        if current and current != i18n.t("shell.profile.none"):
            menu.addAction(i18n.t("profile.menu.load", name=current),
                           lambda: self.load_profile(current))
            menu.addAction(i18n.t("profile.menu.delete", name=current),
                           lambda: self.delete_profile(current))
        menu.addSeparator()
        menu.addAction(i18n.t("profile.menu.export"), self.export_profiles)
        menu.addAction(i18n.t("profile.menu.import"), self.import_profiles)
        menu.addSeparator()
        menu.addAction(i18n.t("profile.menu.mod_sets"),
                       self._open_mod_profiles)
        menu.addAction(i18n.t("profile.menu.downloads"),
                       self._open_downloads_dialog)
        menu.exec(self.profile_btn.mapToGlobal(
            self.profile_btn.rect().bottomLeft()))

    def _on_profile_selected(self, _index):
        name = self.profile_combo.currentText()
        if name and name != i18n.t("shell.profile.none") and name in self.profiles:
            self.load_profile(name, refresh_combo=False)

    def _layout_snapshot(self):
        container = self._reorder_container()
        if container is None:
            return {}
        snapshot = {mod_id: self._is_mod_enabled(mod_id)
                    for mod_id in container.order_ids()}
        if self.mode == "recomp":
            for mod_id in self._recomp_plugin_mod_ids():
                snapshot.setdefault(mod_id, self._is_mod_enabled(mod_id))
        return snapshot

    def save_profile(self):
        if self._reorder_container() is None:
            self._status(i18n.t("profile.status.scan_before_save"))
            return
        default = (self.profile_combo.currentText()
                   if self.profile_combo.currentText() != i18n.t("shell.profile.none")
                   else i18n.t("shell.profile.default_name"))
        name = dialogs.ask_text(self, i18n.t("profile.save.title"),
                                i18n.t("profile.save.prompt"), default)
        if not name:
            return
        name = name.strip()
        if not name:
            return
        self.profiles[name] = self._layout_snapshot()
        self.save_config()
        self._refresh_profile_menu()
        self.profile_combo.setCurrentText(name)
        self._status(i18n.t("profile.status.saved", name=name))

    def load_profile(self, name, refresh_combo=True):
        profile = self.profiles.get(name)
        if not profile:
            self._status(i18n.t("profile.status.not_found", name=name))
            return
        container = self._reorder_container()
        if container is None:
            self._status(i18n.t("profile.status.scan_before_load"))
            return
        known = set(container.order_ids())
        content_known = set(known)
        if self.mode == "recomp":
            known.update(self._recomp_plugin_mod_ids())
        order = [mod_id for mod_id in profile.keys() if mod_id in content_known]
        applied = True
        if order:
            applied = self._apply_flat_order(container, order)
        for mod_id, enabled in profile.items():
            if mod_id in known:
                self._set_mod_enabled(mod_id, bool(enabled), emit=False)
        order_adjusted = self._apply_manifest_load_order()
        message = i18n.t("profile.status.loaded", name=name)
        if not applied:
            message += "  " + i18n.t("profile.status.grouping")
        if order_adjusted:
            message += "  " + i18n.t("status.load_adjusted")
        self._after_order_change(message)
        if refresh_combo:
            index = self.profile_combo.findText(name)
            if index >= 0:
                self.profile_combo.blockSignals(True)
                self.profile_combo.setCurrentIndex(index)
                self.profile_combo.blockSignals(False)

    def delete_profile(self, name):
        if name not in self.profiles:
            return
        if not dialogs.confirm(self, i18n.t("profile.delete.title"),
                               i18n.t("profile.delete.prompt", name=name)):
            return
        self.profiles.pop(name, None)
        self.save_config()
        self._refresh_profile_menu()
        self._status(i18n.t("profile.status.deleted", name=name))

    def export_profiles(self):
        if not self.profiles:
            self._status(i18n.t("profile.status.none_export"))
            return
        path = dialogs.pick_save_file(self, "Export Profiles",
                                      "dreamsort_profiles.json",
                                      "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"profiles": self.profiles}, handle, indent=2)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.export_failed"), str(exc))
            return
        self._status(i18n.t("profile.status.exported",
                            path=redact_path(path)))

    def import_profiles(self):
        path = dialogs.pick_open_file(self, "Import Profiles", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.import_failed"), str(exc))
            return
        profiles = payload.get("profiles") if isinstance(payload, dict) else None
        if not isinstance(profiles, dict):
            dialogs.error(self, i18n.t("error.title.import_failed"),
                          i18n.t("error.msg.import_no_profiles"))
            return
        self.profiles.update({str(k): dict(v) for k, v in profiles.items()
                              if isinstance(v, dict)})
        self.save_config()
        self._refresh_profile_menu()
        self._status(i18n.t("profile.status.imported",
                            count=len(profiles)))

    # mod profiles, matched by uploaded file identity
    def _current_installed(self):
        container = self._reorder_container()
        ids = container.order_ids() if container is not None else self._order_ids()
        installed = []
        for order, mod_id in enumerate(ids):
            folder = self._mod_folder(mod_id)
            record = read_record(folder) if folder else None
            installed.append({"mod_id": mod_id, "record": record,
                              "enabled": self._is_mod_enabled(mod_id),
                              "order": order})
        return installed

    def mod_profile_names(self):
        return sorted(self.mod_profiles.keys())

    def save_mod_profile(self, name):
        entries = [gb_profiles.entry_from_record(item["record"], item["enabled"],
                                                 item["order"])
                   for item in self._current_installed() if item["record"]]
        self.mod_profiles[name] = gb_profiles.build_profile(entries, self.mode)
        self.save_config()
        self._status(i18n.t("profile.status.modset_saved", name=name))

    def compare_mod_profile(self, name):
        data = gb_profiles.normalize_profile(self.mod_profiles.get(name))
        if data is None:
            return None
        return gb_profiles.compare(data["entries"], self._current_installed())

    def apply_mod_profile(self, name):
        report = self.compare_mod_profile(name)
        if report is None:
            return "Mod set not found."
        container = self._reorder_container()
        order_map = {}
        for item in report["matched"]:
            entry, inst = item["entry"], item["installed"]
            self._set_mod_enabled(inst["mod_id"],
                                  bool(entry.get("enabled", True)), emit=False)
            order_map[inst["mod_id"]] = entry.get("order", 0)
        if container is not None and order_map:
            order = sorted(container.order_ids(),
                           key=lambda mid: order_map.get(mid, 1 << 30))
            container.reorder_to(order)
        self._apply_manifest_load_order()
        service = getattr(self.window(), "gb_service", None)
        queued = 0
        pages = {}
        for entry in report["missing"]:
            if not entry.get("gb_mod_id"):
                continue
            pages.setdefault(str(entry["gb_mod_id"]), []).append(entry)
        for mod_id, entries in pages.items():
            if service is None:
                continue
            url = entries[0].get("page_url") or page_url(mod_id)
            wanted = [{"id": str(entry.get("gb_file_id") or ""),
                       "filename": entry.get("filename") or ""}
                      for entry in entries
                      if entry.get("gb_file_id") or entry.get("filename")]
            context = {"auto_confirm": True, "profile": name}
            if wanted:
                # one page can hold several missing parts: queue them as one
                # batch with each entry's own upload, not the page default
                context["want_files"] = wanted
            service.install_from_url(url, context=context)
            queued += len(entries)
        self._after_order_change(
            "Mod set '%s' applied: %d matched, %d missing queued, "
            "%d mismatched, %d extra." % (
                name, len(report["matched"]), queued,
                len(report["mismatched"]), len(report["extra"])))
        return ("%d matched, %d missing queued for download, %d mismatched, "
                "%d extra." % (len(report["matched"]), queued,
                               len(report["mismatched"]), len(report["extra"])))

    def delete_mod_profile(self, name):
        if name not in self.mod_profiles:
            return
        if not dialogs.confirm(self, i18n.t("profile.modset_delete.title"),
                                i18n.t("profile.modset_delete.prompt",
                                       name=name)):
            return
        self.mod_profiles.pop(name, None)
        self.save_config()

    def rename_mod_profile(self, old, new):
        if old not in self.mod_profiles:
            return
        if new != old and new in self.mod_profiles:
            dialogs.warn(self, i18n.t("error.title.rename"),
                         i18n.t("error.msg.mod_set_exists", name=new))
            return
        self.mod_profiles[new] = self.mod_profiles.pop(old)
        self.save_config()

    def copy_mod_profile(self, source, dest):
        if source not in self.mod_profiles:
            return
        data = gb_profiles.normalize_profile(self.mod_profiles[source])
        if data is None:
            return
        self.mod_profiles[dest] = gb_profiles.build_profile(
            [dict(entry) for entry in data["entries"]], data["mode"])
        self.save_config()

    def export_mod_profiles(self):
        if not self.mod_profiles:
            self._status(i18n.t("profile.status.modset_none_export"))
            return
        path = dialogs.pick_save_file(self, "Export Mod Sets",
                                      "dreamsort_mod_profiles.json",
                                      "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"mod_profiles": self.mod_profiles}, handle, indent=2)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.export_failed"), str(exc))
            return
        self._status(i18n.t("profile.status.modset_exported",
                            path=redact_path(path)))

    def import_mod_profiles(self):
        path = dialogs.pick_open_file(self, "Import Mod Sets",
                                      "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.import_failed"), str(exc))
            return
        incoming = payload.get("mod_profiles") if isinstance(payload, dict) else None
        if not isinstance(incoming, dict):
            dialogs.error(self, i18n.t("error.title.import_failed"),
                          i18n.t("error.msg.import_no_mod_profiles"))
            return
        count = 0
        for key, value in incoming.items():
            data = gb_profiles.normalize_profile(value)
            if data is not None:
                self.mod_profiles[str(key)] = data
                count += 1
        self.save_config()
        self._status(i18n.t("profile.status.modset_imported", count=count))

    def _open_mod_profiles(self):
        self._mod_profiles_dialog = ModProfilesDialog(self, self)
        self._mod_profiles_dialog.open()
