# view presets mixin: preset folder sorting and gamebanana categories

import os

from ... import mod_folders, mod_presets
from ...gamebanana.client import GameBananaClient
from ...gamebanana.links import read_record, write_record
from ...rules.forge import is_forge
from ...workers import run_in_thread


class ViewPresetsMixin:
    def _preset_names(self, mod_id):
        names = [mod_id]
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
            "gb_mod_id": str(record.get("gb_mod_id") or ""),
            "gb_category": str(record.get("gb_category") or ""),
            "gb_super_category": str(record.get("gb_super_category") or ""),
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
            extra.append("%d unclassified kept at top"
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
            self._apply_preset_folders()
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
                if (record.get("gb_mod_id") == gb_id
                        and record.get("gb_category", "") == category
                        and record.get("gb_super_category", "")
                        == super_category):
                    continue
                record["gb_mod_id"] = gb_id
                record["gb_category"] = category
                record["gb_super_category"] = super_category
                write_record(path, record)
                updated += 1
            note = "GameBanana categories refreshed for %d mod%s" % (
                updated, "" if updated == 1 else "s")
            if failed:
                note += " (%d lookup%s failed)" % (
                    failed, "" if failed == 1 else "s")
            self._apply_preset_folders(note)

        self._status("Reading GameBanana categories...")
        run_in_thread(self, fetch, on_done=done,
                      on_error=lambda exc: self._status(
                          "GameBanana category refresh failed: %s" % exc))