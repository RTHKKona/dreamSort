# view tree mixin: the tree view

import traceback
from .common import FILE_TAG_PRIORITY
from ... import i18n


class ViewTreeMixin:
    # tree
    def switch_view(self, mode):
        if mode not in ("list", "tree", "raw"):
            mode = "list"
        self.view_mode = mode
        self.list_button.setChecked(mode == "list")
        self.tree_button.setChecked(mode == "tree")
        self.raw_button.setChecked(mode == "raw")
        if mode == "list":
            self.view_stack.setCurrentWidget(self.list_scroll)
        elif mode == "raw":
            self.view_stack.setCurrentWidget(self.raw_scroll)
        else:
            self.view_stack.setCurrentWidget(self.tree)
            if self.mode == "recomp":
                self.populate_recomp_tree()
            else:
                self.populate_mod_tree()
        if getattr(self, "mod_rows", None):
            self._refresh_order_visuals()

    def _build_emulator_tree_data(self):
        conflicts = self.emulator.conflicts
        mod_files = self.emulator.mod_files
        current_ids = self._order_ids()
        order_index = {name: i for i, name in enumerate(current_ids)}
        all_mod_ids = set(current_ids)

        file_status = {}
        for mod_id in current_ids:
            enabled = self._is_mod_enabled(mod_id)
            for rel_path in (mod_files.get(mod_id, set()) or set()):
                if rel_path not in file_status:
                    file_status[rel_path] = {
                        "mods": [], "enabled_mods": [], "disabled_mods": [],
                        "conflict": False, "enable_conflict": False,
                    }
                info = file_status[rel_path]
                info["mods"].append(mod_id)
                if enabled:
                    info["enabled_mods"].append(mod_id)
                else:
                    info["disabled_mods"].append(mod_id)
                # rivals for this path
                rivals = (conflicts.get(mod_id) or {}).get(rel_path) or ()
                if enabled and any(name in all_mod_ids and self._is_mod_enabled(name)
                                   for name in rivals):
                    info["conflict"] = True
                    info["enable_conflict"] = True

        enabled_ids = [m for m in current_ids if self._is_mod_enabled(m)]
        entries = []
        for rel_path, info in file_status.items():
            active = info["enabled_mods"]
            if not active:
                tag = "disabled"
                status = i18n.t("tree.status.disabled_mod_off")
                winner = info["disabled_mods"][0] if info["disabled_mods"] else None
            elif info["enable_conflict"]:
                tag = "conflict"
                winner = min(active, key=lambda m: order_index.get(m, 10_000))
                status = i18n.t("tree.status.load_order_conflict")
            else:
                tag = "safe"
                winner = active[0]
                status = i18n.t("tree.status.no_conflict")
            entries.append({
                "file": rel_path,
                "tag": tag,
                "status": status,
                "winner": winner,
                "order": order_index.get(winner, 10_000),
            })
        entries.sort(key=lambda item: (FILE_TAG_PRIORITY.get(item["tag"], 9),
                                       item["file"].lower()))

        grouped = {}
        for entry in entries:
            grouped.setdefault(entry["tag"], []).append(entry)

        # one node per mod
        root_entries = []
        for mod_id in enabled_ids:
            children = [item for tag in ("conflict", "safe")
                        for item in grouped.get(tag, ()) if item["winner"] == mod_id]
            if not children:
                continue
            conflicts_n = sum(1 for item in children if item["tag"] == "conflict")
            files_n = len(children)
            if conflicts_n:
                status = i18n.t("tree.file_count_conflicts",
                                count=files_n, conflicts=conflicts_n)
            else:
                status = i18n.t("tree.file_count", count=files_n)
            root_entries.append({
                "name": self.emulator.strip_prefix(mod_id),
                "mod": mod_id,
                "tag": "loaded",
                "status": status,
                "children": children,
            })
        orphans = [item for tag in ("conflict", "safe")
                   for item in grouped.get(tag, ()) if item["winner"] not in enabled_ids]
        for item in orphans:
            root_entries.append({
                "name": item["file"],
                "tag": item["tag"],
                "status": item["status"],
                "winner": item["winner"],
                "children": [],
            })

        disabled = grouped.get("disabled") or []
        if disabled:
            root_entries.append({
                "name": i18n.t("tree.disabled_mods"),
                "tag": "disabled",
                "status": i18n.t("tree.file_count", count=len(disabled)),
                "children": disabled,
            })

        if self.mode == "eden":
            cheat_entries = [{
                "name": name if on else i18n.t("tree.disabled_suffix",
                                               name=name),
                "tag": "cheat" if on else "disabled",
                "status": i18n.t("tree.status.cheat"),
                "special": True,
                "children": [],
            } for name, on in self.emulator.cheat_states().items()]
        else:
            cheat_entries = [{
                "name": i18n.t(
                    "tree.ryujinx_enabled_cheats",
                    name=self.emulator.strip_prefix(
                        self.emulator.special_cheats_folder_name)),
                "tag": "loaded",
                "status": i18n.t("tree.status.special_cheats"),
                "children": [],
            }] if self.emulator.special_cheats_folder_name else []

            for mod_id in self.emulator.cheat_only_mods:
                if mod_id in current_ids:
                    cheat_entries.append({
                        "name": i18n.t(
                            "tree.cheat_only",
                            name=self.emulator.strip_prefix(mod_id)),
                        "tag": "cheat",
                        "status": self.emulator.strip_prefix(mod_id),
                        "special": True,
                        "children": [],
                    })
        return root_entries + cheat_entries

    def populate_mod_tree(self):
        self.tree.clear_items()
        try:
            data = self._build_emulator_tree_data()
        except Exception:
            traceback.print_exc()
            return
        numbers = self._load_numbers()
        for entry in data:
            special = entry.get("special")
            name = entry["name"]
            number = numbers.get(entry.get("mod"))
            if number is not None:
                name = "%d  %s" % (number, name)
            top = self.tree.add_item(None, name,
                                     "" if special else entry["status"],
                                     entry["tag"])
            for child in entry.get("children", []):
                self.tree.add_item(top, child["file"], child["status"],
                                   child["tag"])
            if entry["tag"] == "loaded" and entry["children"]:
                top.setExpanded(True)
            elif entry["tag"] == "disabled":
                top.setExpanded(False)
        for index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(index)
            if item.childCount() == 0:
                item.setExpanded(False)

    def populate_recomp_tree(self):
        self.tree.clear_items()
        analyzer = self.recomp
        view = self._recomp_conflict_view()
        index_of = self._recomp_order_index()

        numbers = self._load_numbers()
        mods = getattr(analyzer, "mods", {}) or {}
        ordered = [(mod_id, mods[mod_id]) for mod_id in self._recomp_order_ids()
                   if mod_id in mods]
        if not ordered:
            ordered = analyzer.get_ordered_mods()
        for clean_name, data in ordered:
            if not data.get("has_romfs"):
                continue
            enabled = self.mod_enabled.get(clean_name, True)
            conflicts = view.get(clean_name, {})
            overridden = False
            overridden_by = False
            for rel_path, cell in conflicts.items():
                for other in cell["rivals"]:
                    if (index_of.get(other, 10_000)
                            > index_of.get(clean_name, 10_000)):
                        overridden = True
                    else:
                        overridden_by = True
            if not enabled:
                tag, status = "disabled", i18n.t("tree.status.disabled")
            elif overridden:
                tag, status = "loser", i18n.t("tree.status.overridden")
            elif overridden_by:
                tag, status = "winner", i18n.t("tree.status.wins")
            else:
                tag, status = "loaded", i18n.t("tree.status.loaded")
            name = clean_name
            if numbers.get(clean_name):
                name = "%d  %s" % (numbers[clean_name], name)
            top = self.tree.add_item(None, name, status, tag)
            for rel_path in sorted(conflicts)[:50]:
                cell = conflicts[rel_path]
                winner = self._recomp_latest(
                    [clean_name] + cell["rivals"], index_of)
                rel_item = self.tree.add_item(
                    top, rel_path, "vs " + ", ".join(cell["rivals"])[:40],
                    "winner" if winner == clean_name else "loser")
                for key, key_rivals in list(cell["entries"].items())[:6]:
                    if key is None or not key_rivals:
                        continue
                    key_winner = self._recomp_latest(
                        [clean_name] + key_rivals, index_of)
                    rivals_text = ", ".join(key_rivals)[:30]
                    if key_winner == clean_name:
                        key_status = i18n.t("tree.you", rivals=rivals_text)
                    else:
                        key_status = i18n.t("tree.rival", name=key_winner,
                                            rivals=rivals_text)
                    self.tree.add_item(
                        rel_item, "  " + self._entry_label(key), key_status,
                        "winner" if key_winner == clean_name else "loser")
            top.setExpanded(bool(conflicts))

        for entry in sorted(
                analyzer.plugins,
                key=lambda item: (index_of.get(item["mod"], 10_000),
                                  item["filename"].lower())):
            tag = "loaded" if entry["enabled"] else "disabled"
            self.tree.add_item(None,
                               i18n.t("tree.plugin",
                                      name=self._plugin_name(entry)),
                               entry["mod"], tag)
        for entry in analyzer.patches:
            tag = "loaded" if entry["enabled"] else "disabled"
            self.tree.add_item(None,
                               i18n.t("tree.patch", name=entry["filename"]),
                               entry["mod"], tag)
        for clean_name in sorted(analyzer.cheats):
            enabled = analyzer.cheats[clean_name].get("enabled", True)
            self.tree.add_item(
                None, i18n.t("tree.cheat", name=clean_name),
                i18n.t("details.enabled") if enabled
                else i18n.t("details.disabled"),
                "cheat" if enabled else "disabled")
        for name in sorted(analyzer.modules, key=str.lower):
            enabled = self.module_enabled.get(
                name, analyzer.modules[name].get("enabled"))
            self.tree.add_item(
                None, i18n.t("tree.module", name=name),
                i18n.t("details.enabled") if enabled
                else i18n.t("details.disabled"),
                "module" if enabled else "disabled")
