# view presets mixin: preset folder sorting and gamebanana categories

import os

from ... import mod_folders, mod_presets
from ...gamebanana.client import GameBananaClient
from ...gamebanana.links import read_record, write_record
from ...rules.forge import is_forge
from ...workers import run_in_thread


class ViewPresetsMixin:
    def _has_existing_raw_order(self):
        if self.mode != "recomp":
            return False
        path = getattr(getattr(self, "recomp", None), "load_order_path", "")
        if not path or not os.path.isfile(path):
            return False
        return bool(self._read_raw_load_order_entries())

    def _rekey_folder_assignments(self, state, ids):
        # emulator applies rename folders with count/enabled prefixes
        if self.mode == "recomp":
            return
        strip = getattr(self.emulator, "strip_prefix", None)
        if not callable(strip):
            return
        assign = state.setdefault("assign", {})
        active = set(ids)
        current = {}
        for mod_id in ids:
            current.setdefault(strip(mod_id), []).append(mod_id)
        stale = {}
        for key in list(assign):
            if key in active:
                continue
            stale.setdefault(strip(key), []).append(key)
        for ident, mod_ids in current.items():
            if len(mod_ids) != 1 or mod_ids[0] in assign:
                continue
            mod_id = mod_ids[0]
            old_keys = stale.get(ident) or []
            targets = {assign.get(key) for key in old_keys}
            if old_keys and len(targets) == 1:
                assign[mod_id] = targets.pop()
                for key in old_keys:
                    assign.pop(key, None)

    def _classify_unassigned_presets(self, state, ids, preset_ids):
        # keep existing folder choices; slot only unassigned mods
        known_folders = {folder["id"] for folder in state["folders"]}
        identities = {}

        def identity_for(mod_id):
            if mod_id not in identities:
                identities[mod_id] = self._preset_identity(mod_id)
            return identities[mod_id]

        for mod_id in ids:
            if state["assign"].get(mod_id) in known_folders:
                continue
            identity = identity_for(mod_id)
            if mod_presets.category_blocked(identity):
                continue
            key = mod_presets.classify(identity)
            if key in preset_ids:
                state["assign"][mod_id] = preset_ids[key]
        disabled = {mod_id for mod_id in ids
                    if not self._is_mod_enabled(mod_id)}
        mod_folders.trim_to_flat_order(state, ids, keep=disabled)
        return mod_folders.order_ids(state, ids)

    def _ensure_preset_folders(self, flat_ids=None):
        # create missing preset categories and adopt saved ones on load
        if not self._folder_key():
            return None
        state = self._folder_state()
        before = mod_folders.clean_state(state)
        had_presets = any(folder.get("preset")
                          for folder in state["folders"])
        saved_parents = {folder["id"]: folder.get("parent")
                         for folder in state["folders"]
                         if folder.get("preset")}
        keep_order = had_presets or self._has_existing_raw_order()
        preset_ids = mod_presets.ensure_preset(state)
        if saved_parents:
            # keep manual preset nesting on load; explicit sorts reset it
            by_id = {folder["id"]: folder for folder in state["folders"]}
            for folder_id, parent_id in saved_parents.items():
                if folder_id in by_id:
                    by_id[folder_id]["parent"] = parent_id
            parents = {folder["id"]: folder["parent"]
                       for folder in mod_folders.clean_state(state)["folders"]}
            for folder_id, parent_id in parents.items():
                if folder_id in by_id:
                    by_id[folder_id]["parent"] = parent_id
        ids = list(flat_ids or ())
        if ids:
            self._rekey_folder_assignments(state, ids)
            if keep_order:
                # saved folders / load_order.txt win; only slot new mods
                ordered = self._classify_unassigned_presets(
                    state, ids, preset_ids)
            else:
                identities = {}

                def identity_for(mod_id):
                    if mod_id not in identities:
                        identities[mod_id] = self._preset_identity(mod_id)
                    return identities[mod_id]

                # first run: auto-fill and prioritize the new preset folders
                ordered, _summary = mod_presets.apply_preset(
                    state, ids,
                    lambda mod_id: mod_presets.classify(identity_for(mod_id)),
                    lambda mod_id, key: mod_presets.member_rank(
                        key, identity_for(mod_id)),
                    prune_custom=False)
        else:
            ordered = ids
        if state != before:
            self._save_folder_state(state)
        return ordered

    def _preset_names(self, mod_id):
        names = [mod_id]
        if self.mode != "recomp":
            strip = getattr(self.emulator, "strip_prefix", None)
            if callable(strip):
                clean = strip(mod_id)
                if clean and clean != mod_id:
                    names.append(clean)
        raw = self._load_manifest_raw(mod_id)
        if isinstance(raw, dict):
            names.append(raw.get("id"))
            names.append(raw.get("name"))
        if self.mode == "recomp":
            for entry in getattr(self.recomp, "plugins", None) or ():
                if entry.get("mod") != mod_id:
                    continue
                filename = str(entry.get("filename") or "")
                if filename:
                    names.append(os.path.splitext(filename)[0])
                manifest = entry.get("manifest")
                if isinstance(manifest, dict):
                    names.append(manifest.get("id"))
                    names.append(manifest.get("name"))
        return [str(name) for name in names if name]

    def _preset_manifest_category(self, mod_id):
        raw = self._load_manifest_raw(mod_id)
        if isinstance(raw, dict) and raw.get("category"):
            return str(raw.get("category"))
        if self.mode == "recomp":
            for entry in getattr(self.recomp, "plugins", None) or ():
                if entry.get("mod") != mod_id:
                    continue
                manifest = entry.get("manifest")
                if isinstance(manifest, dict) and manifest.get("category"):
                    return str(manifest.get("category"))
        return ""

    def _preset_identity(self, mod_id):
        record = self._mod_record(mod_id) or {}
        names = self._preset_names(mod_id)
        filename = str(record.get("filename") or "")
        if filename:
            names.append(os.path.splitext(filename)[0])
        path = self._mod_folder(mod_id)
        if path and is_forge(path):
            # release folders are named forge-vX.Y.Z; the loader files are the proof
            names.append("forge")
        return {
            "category": self._preset_manifest_category(mod_id),
            "gb_mod_id": str(record.get("gb_mod_id") or ""),
            "gb_category": str(record.get("gb_category") or ""),
            "gb_super_category": str(record.get("gb_super_category") or ""),
            "gb_tags": list(record.get("gb_tags") or []),
            "names": names,
        }

    def _apply_preset_folders(self, note=""):
        container = self._reorder_container()
        if container is None:
            return False
        state = self._folder_state()
        flat_ids = container.order_ids()
        if not flat_ids:
            self._status("No mods to sort into folders.")
            return False
        identities = {mod_id: self._preset_identity(mod_id)
                      for mod_id in flat_ids}
        new_ids, summary = mod_presets.apply_preset(
            state, flat_ids,
            lambda mod_id: mod_presets.classify(identities[mod_id]),
            lambda mod_id, key: mod_presets.member_rank(key,
                                                        identities[mod_id]))
        after = mod_folders.order_ids(state, new_ids)
        changed = after != flat_ids
        self._save_folder_state(state)
        self._render_folder_tree(container, after)
        if summary["placed"]:
            message = "Sorted %d mod%s into preset folders" % (
                summary["placed"], "" if summary["placed"] == 1 else "s")
        else:
            message = "No mods matched the preset folders"
        extra = []
        if summary["unclassified"]:
            extra.append("%d unclassified kept at end"
                         % summary["unclassified"])
        if summary["removed_folders"]:
            extra.append("%d emptied folder%s removed" % (
                summary["removed_folders"],
                "" if summary["removed_folders"] == 1 else "s"))
        if extra:
            message += " (" + ", ".join(extra) + ")"
        message += "."
        if note:
            message += " " + note + "."
        if changed:
            self._after_order_change(
                message + " Click 'Apply Changes' to save.")
        else:
            self._status(message)
        return True

    def _restore_preset_folder_order(self):
        container = self._reorder_container()
        if container is None:
            return False
        state = self._folder_state()
        before_state = mod_folders.clean_state(state)
        flat_ids = container.order_ids()
        new_ids = mod_presets.standard_flat_order(
            state, flat_ids, later_wins=self._conflict_later_wins())
        after = mod_folders.order_ids(state, new_ids)
        state_after = mod_folders.clean_state(state)
        if after == flat_ids and state_after == before_state:
            self._status("Folder order already matches the standard.")
            return False
        self._save_folder_state(state)
        self._render_folder_tree(container, after)
        self._after_order_change(
            "Folder order restored. Click 'Apply Changes' to save.")
        return True

    def _preset_update_categories(self):
        container = self._reorder_container()
        if container is None:
            return
        targets = []
        for mod_id in container.order_ids():
            path = self._mod_folder(mod_id)
            if not path or not os.path.isdir(path):
                continue
            record = self._mod_record(mod_id) or {}
            gb_id = str(record.get("gb_mod_id") or "")
            if gb_id:
                targets.append((mod_id, path, gb_id))
        if not targets:
            self._status("No GameBanana-linked mods to read categories from.")
            return
        client = GameBananaClient()

        def fetch():
            found = {}
            for gb_id in sorted({gb_id for _mod_id, _path, gb_id in targets}):
                try:
                    profile = client.fetch_profile(gb_id)
                except Exception as exc:
                    found[gb_id] = {"error": str(exc)}
                    continue
                found[gb_id] = {
                    "category": str(profile.get("category") or ""),
                    "super_category": str(profile.get("super_category") or ""),
                    "tags": list(profile.get("tags") or []),
                }
            return found

        def done(found):
            updated = failed = 0
            for mod_id, path, gb_id in targets:
                data = found.get(gb_id) or {}
                if data.get("error"):
                    failed += 1
                    continue
                record = (read_record(path) or self._mod_record(mod_id)
                          or {"gb_mod_id": gb_id})
                category = data.get("category", "")
                super_category = data.get("super_category", "")
                tags = list(data.get("tags") or [])
                if (record.get("gb_mod_id") == gb_id
                        and record.get("gb_category", "") == category
                        and record.get("gb_super_category", "")
                        == super_category
                        and list(record.get("gb_tags") or []) == tags):
                    continue
                record["gb_mod_id"] = gb_id
                record["gb_category"] = category
                record["gb_super_category"] = super_category
                if tags:
                    record["gb_tags"] = tags
                else:
                    record.pop("gb_tags", None)
                write_record(path, record)
                updated += 1
            note = "GameBanana categories refreshed for %d mod%s" % (
                updated, "" if updated == 1 else "s")
            if failed:
                note += " (%d lookup%s failed)" % (
                    failed, "" if failed == 1 else "s")
            self._finish_category_refresh(note)

        self._status("Reading GameBanana categories...")
        run_in_thread(self, fetch, on_done=done,
                      on_error=lambda exc: self._status(
                          "GameBanana category refresh failed: %s" % exc))

    def _finish_category_refresh(self, note):
        # metadata refresh may slot new mods, never reorder the list
        container = self._reorder_container()
        if container is None:
            self._status(note + ".")
            return
        flat_ids = container.order_ids()
        if not flat_ids:
            self._status(note + ".")
            return
        before = mod_folders.clean_state(self._folder_state())
        ordered = self._ensure_preset_folders(flat_ids)
        after = mod_folders.clean_state(self._folder_state())
        if after != before:
            self._render_folder_tree(container, ordered or flat_ids)
            if ordered and ordered != flat_ids:
                self._after_order_change(
                    note + ". Click 'Apply Changes' to save.")
                return
        self._status(note + ".")