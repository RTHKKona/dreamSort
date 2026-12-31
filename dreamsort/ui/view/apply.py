# view apply mixin: clearing and applying changes

from PySide6.QtCore import QTimer
from ...workers import QueueBridge, run_in_thread
from ... import i18n
from .. import dialogs


class ViewApplyMixin:
    def clear_all_mods(self):
        if not self.mod_rows:
            self._status("No mods loaded.")
            return
        if not dialogs.confirm(self, "Disable All",
                               "Disable all mods except the cheats folder?\n\n"
                               "You must click 'Apply Changes' to save."):
            return
        count = 0
        for mod_id, row in self.mod_rows.items():
            if row.checkbox is None:
                continue
            if self.mode == "ryujinx" and mod_id in self.emulator.cheat_only_mods:
                continue
            self._set_mod_enabled(mod_id, False)
            count += 1
        self._after_order_change("Disabled %d mod%s. Click 'Apply Changes'."
                                 % (count, "" if count == 1 else "s"))

    # apply
    def apply_changes(self):
        invalidator = getattr(self, "_invalidate_auto_sort_undo", None)
        if callable(invalidator):
            invalidator()
        if self.current_state == "working" or self._scanning:
            return
        if not self._pack_gate("Apply"):
            return
        if self.mode == "recomp":
            self._apply_changes_recomp()
        else:
            self._apply_changes_emulator()

    def _apply_changes_emulator(self):
        if not self.emulator.mods_path:
            dialogs.error(self, i18n.t("error.title.error"), i18n.t("error.msg.no_mods_folder_selected"))
            return
        if not self._scanned_path_matches_entry():
            dialogs.error(self, i18n.t("error.title.folder_changed"),
                          i18n.t("error.msg.folder_changed"))
            return
        ok, message, _suggested = self.emulator.structure_status()
        if not ok:
            dialogs.error(self, i18n.t("error.title.invalid_folder"), message)
            return

        rule_notes = self._rule_gate()
        if rule_notes is None:
            return

        config = {}
        for mod_id in self._order_ids():
            config[mod_id] = self._is_mod_enabled(mod_id)

        cheat_states = self.pending_cheat_selections
        if self.mode == "eden":
            # one reserved key
            cheat_states = {
                self.emulator.CHEAT_STATE_KEY: dict(self.eden_cheat_states)
            }

        live_conflicts = self._live_conflict_mod_ids()
        if live_conflicts or rule_notes:
            sample = "\n".join("  \u2022 " + name for name in
                               sorted(live_conflicts)[:10])
            rule = ("Later mods win." if self._conflict_later_wins()
                    else "Earlier mods win.")
            text = ""
            if live_conflicts:
                text += ("Some mods share files. %s\n\n%s\n\n"
                         % (rule, sample))
            if rule_notes:
                text += rule_notes + "\n\n"
            text += "Apply the new load order now?"
            if not dialogs.confirm(self, "Confirm Apply", text):
                return

        self.progress_header.setText("Applying Load Order...")
        self._set_state("working")
        self.progress_bar.setValue(0)
        self.progress_detail.setText("Initializing...")
        self._apply_reported = False
        bridge = QueueBridge(self)
        bridge.message.connect(self._on_apply_message)
        self._apply_bridge = bridge
        run_in_thread(self, self.emulator.apply_new_order_threaded,
                      config, cheat_states, bridge,
                      on_done=self._on_apply_thread_done,
                      on_error=self._on_apply_thread_error)

    def _apply_changes_recomp(self):
        if not self.recomp.root_path:
            dialogs.error(self, i18n.t("error.title.error"), i18n.t("error.msg.no_recomp_root_selected"))
            return
        if not self._scanned_path_matches_entry():
            dialogs.error(self, i18n.t("error.title.folder_changed"),
                          i18n.t("error.msg.folder_changed"))
            return
        ok, message, _suggested = self.recomp.structure_status()
        if not ok:
            dialogs.error(self, i18n.t("error.title.invalid_folder"), message)
            return

        rule_notes = self._rule_gate()
        if rule_notes is None:
            return

        ordered_mods = list(self._recomp_load_order_ids())
        all_mod_ids = list(getattr(self.recomp, "mods", {}) or {})
        for mod_id in ordered_mods:
            if mod_id not in all_mod_ids:
                all_mod_ids.append(mod_id)
        mod_enabled = {name: self._is_mod_enabled(name) for name in all_mod_ids}
        cheat_states = {name: row.checkbox.isChecked()
                        for name, row in self.cheat_rows.items()
                        if row.checkbox is not None}
        patch_states = {key: row.checkbox.isChecked()
                        for key, row in self.patch_rows.items()
                        if row.checkbox is not None}
        plugin_states = {key: row.checkbox.isChecked()
                         for key, row in self.plugin_rows.items()
                         if row.checkbox is not None}
        module_states = {name: row.checkbox.isChecked()
                         for name, row in self.module_rows.items()
                         if row.checkbox is not None}

        enabled_mods = sum(1 for value in mod_enabled.values() if value)
        disabled_mods = len(mod_enabled) - enabled_mods
        enabled_cheats = sum(1 for value in cheat_states.values() if value)
        enabled_patches = sum(1 for value in patch_states.values() if value)
        enabled_plugins = sum(1 for value in plugin_states.values() if value)
        enabled_modules = sum(1 for value in module_states.values() if value)

        if not dialogs.confirm(
                self, "Confirm Apply",
                ("Apply changes to MHGU Recomp?\n\n"
                 "Enabled mods: %d (disabled: %d)\n"
                 "Enabled cheats: %d\n"
                 "Enabled patches: %d\n"
                 "Enabled plugins: %d\n"
                 "Enabled engine modules: %d\n\n"
                 "This will:\n"
                 "  \u2022 write mods/load_order.txt in the list order (manifest load "
                 "rules pull enabled dependencies ahead of dependents)\n"
                 "  \u2022 write engine_modules/enabled.txt (module load list)\n"
                 "  \u2022 rename cheat .txt files with '_' to match their state\n"
                 "  \u2022 move patches/plugins into/out of a 'disabled/' subfolder\n"
                 "  \u2022 migrate any old mods_disabled/ folder back into mods/\n\n"
                 "No mod folder is renamed. Restart MHGU Recomp to apply."
                 % (enabled_mods, disabled_mods, enabled_cheats,
                    enabled_patches, enabled_plugins, enabled_modules))
                + self._recomp_conflict_warning()
                + ("\n\n" + rule_notes if rule_notes else "")):
            return

        self.progress_header.setText("Applying Recomp Changes...")
        self._set_state("working")
        self.progress_bar.setValue(0)
        self.progress_detail.setText("Initializing...")
        self._apply_reported = False
        bridge = QueueBridge(self)
        bridge.message.connect(self._on_apply_message)
        self._apply_bridge = bridge
        run_in_thread(self, self.recomp.apply_changes_threaded,
                      ordered_mods, mod_enabled, cheat_states, patch_states,
                      plugin_states, bridge, module_states=module_states,
                      on_done=self._on_apply_thread_done,
                      on_error=self._on_apply_thread_error)

    def _on_apply_message(self, message):
        if not isinstance(message, dict):
            return
        kind = message.get("type")
        if kind == "progress":
            value = float(message.get("value", 0) or 0)
            percent = value * 100 if value <= 1.0 else value
            self.progress_bar.setValue(int(max(0, min(100, percent))))
            text = message.get("text")
            if text:
                self.progress_detail.setText(text)
        elif kind == "status":
            text = message.get("text", "")
            if text:
                self.progress_detail.setText(text)
        elif kind == "error":
            self._apply_reported = True
            self._set_state("idle")
            dialogs.error(self, i18n.t("error.title.apply_failed"), message.get("message", ""))
            self._status("Apply failed. Rescanning...")
            QTimer.singleShot(300, self.run_scan)
        elif kind == "done":
            self._apply_reported = True
            self._set_state("idle")
            self._clear_unapplied()
            dialogs.info(self, "Apply Complete",
                         message.get("message") or "Changes applied.")
            self._status("Changes applied. Rescanning...")
            QTimer.singleShot(300, self.run_scan)

    def _on_apply_thread_done(self, _result):
        if self._apply_reported:
            return
        self._apply_reported = True
        self._set_state("idle")
        dialogs.error(self, i18n.t("error.title.apply_failed"),
                      i18n.t("error.msg.apply_stopped"))
        QTimer.singleShot(300, self.run_scan)

    def _on_apply_thread_error(self, error_text):
        self._apply_reported = True
        self._set_state("idle")
        dialogs.error(self, i18n.t("error.title.apply_failed"),
                      i18n.t("error.msg.apply_unexpected", error=error_text))
        QTimer.singleShot(300, self.run_scan)
