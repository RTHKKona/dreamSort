# view recomp list mixin: recomp rows and helpers

import os
from PySide6.QtWidgets import QLabel
from ...constants import Colors
from ..mod_list import ModListWidget
from ..sections import CollapsibleSection
from ..mod_row import FileRow, ModRow
from ... import i18n
from .. import dialogs, scale as ui_scale


class ViewRecompListMixin:
    # populate (recomp)
    def populate_recomp_list(self, keep_state=None):
        view_state = (self._capture_list_view_state()
                      if keep_state is None else keep_state)
        section_states = view_state.get("sections", {})
        self.list_widget.clear_items()
        self.recomp_mods_section = None
        self.recomp_romfs_section = None
        self.recomp_plugin_mods_section = None
        self.mod_rows = {}
        self._rows_by_id = {}
        self.mod_enabled = {}
        self.cheat_rows = {}
        self.patch_rows = {}
        self.plugin_rows = {}
        self.module_rows = {}
        self.module_enabled = {}
        self.file_rows = {}
        self.selected_files.clear()
        self.selected_mods.clear()
        self._update_selection_bar()

        analyzer = self.recomp
        all_mods = analyzer.get_ordered_mods()
        ordered = [(n, d) for n, d in all_mods if d.get("orderable", True)]
        plugin_mods = [(n, d) for n, d in all_mods
                       if not d.get("orderable", True)]

        # orderable content mods carry the load order; bundled plugins ride along
        order_title = i18n.t("shell.section.mods", count=len(ordered))
        order_section = CollapsibleSection(
            order_title, collapsed=section_states.get(order_title, False),
            body=ModListWidget())
        order_section.body.dropPaths.connect(self._on_paths_dropped)
        order_section.body.reorderRequested.connect(
            lambda mod_id, index: self._on_reorder_requested(
                mod_id, index, order_section.body))
        order_section.body.folderMoved.connect(
            lambda folder_id, into, index, body=order_section.body:
            self._on_folder_moved(folder_id, into, index, body))
        order_section.body.modIntoFolder.connect(
            lambda mod_id, folder_id, body=order_section.body:
            self._on_mod_dropped_into_folder(mod_id, folder_id, body))
        self._build_recomp_mod_rows(order_section.body, ordered, analyzer,
                                    draggable=True, primary=True)
        if not ordered:
            order_section.body.add_item(
                self._empty_label(i18n.t("shell.empty.mods")))
        else:
            self._render_folder_tree(order_section.body)
        self.list_widget.add_item(order_section)
        self.recomp_mods_section = order_section

        # romfs mods, a read-only view of the list above
        romfs_mods = [(n, d) for n, d in ordered if d.get("has_romfs")]
        romfs_title = i18n.t("shell.section.romfs_mods", count=len(romfs_mods))
        romfs_section = CollapsibleSection(
            romfs_title, collapsed=section_states.get(romfs_title, True),
            body=ModListWidget())
        romfs_section.body.dropPaths.connect(self._on_paths_dropped)
        romfs_section.body.reorderRequested.connect(
            lambda mod_id, index, body=romfs_section.body:
            self._apply_recomp_visible_move(mod_id, index, body))
        self._build_recomp_mod_rows(romfs_section.body, romfs_mods, analyzer,
                                    draggable=True, primary=False)
        if not romfs_mods:
            romfs_section.body.add_item(
                self._empty_label(i18n.t("shell.empty.romfs_mods")))
        self.list_widget.add_item(romfs_section)
        self.recomp_romfs_section = romfs_section

        # plugin-only mods: toggleable and drag-reorderable, manifest rules still win
        plugin_title = i18n.t("shell.section.plugin_mods",
                              count=len(plugin_mods))
        plugin_section = CollapsibleSection(
            plugin_title, collapsed=section_states.get(plugin_title, False),
            body=ModListWidget())
        plugin_section.body.dropPaths.connect(self._on_paths_dropped)
        plugin_section.body.reorderRequested.connect(
            lambda mod_id, index, body=plugin_section.body:
            self._on_reorder_requested(mod_id, index, body))
        self._build_recomp_mod_rows(
            plugin_section.body, plugin_mods, analyzer,
            draggable=True, primary=True, variant="plugin")
        if not plugin_mods:
            plugin_section.body.add_item(self._empty_label(
                i18n.t("shell.empty.plugin_mods")))
        self.list_widget.add_item(plugin_section)
        self.recomp_plugin_mods_section = plugin_section

        # forge plugins
        plugins_title = i18n.t("shell.section.forge_plugins",
                               count=len(analyzer.plugins))
        plugins_section = CollapsibleSection(
            plugins_title, collapsed=section_states.get(plugins_title, False),
            body=ModListWidget())
        plugins_section.body.dropPaths.connect(self._on_paths_dropped)
        for entry in analyzer.plugins:
            key = (entry["mod"], entry["rel_path"])
            row = FileRow(key, "  \u2514 " + entry["filename"],
                          checked=entry["enabled"],
                          muted=entry.get("ignored_by_recomp"))
            row.setToolTip("Click the tick to enable or disable this file "
                           "(Apply moves it in or out of disabled/); click "
                           "the row for its details.")
            row.set_note(self._plugin_note(entry))
            row.toggled.connect(self._file_toggled)
            row.activated.connect(
                lambda _k, own=key: self._on_file_activated(own))
            plugins_section.body.add_item(row)
            self.plugin_rows[key] = row
            self.file_rows[key] = row
        if not analyzer.plugins:
            plugins_section.body.add_item(
                self._empty_label(i18n.t("shell.empty.forge_plugins")))
        self.list_widget.add_item(plugins_section)

        # exefs patches
        patches_title = i18n.t("shell.section.exefs_patches",
                               count=len(analyzer.patches))
        patches_section = CollapsibleSection(
            patches_title, collapsed=section_states.get(patches_title, False),
            body=ModListWidget())
        patches_section.body.dropPaths.connect(self._on_paths_dropped)
        for entry in analyzer.patches:
            key = (entry["mod"], entry["rel_path"])
            row = FileRow(key, "  \u2514 " + entry["filename"],
                          checked=entry["enabled"],
                          muted=entry.get("ignored_by_recomp"))
            row.setToolTip("Click the tick to enable or disable this file "
                           "(Apply moves it in or out of disabled/); click "
                           "the row for its details.")
            if entry.get("ignored_by_recomp"):
                row.set_note("(not loaded by the recomp)")
            row.toggled.connect(self._file_toggled)
            row.activated.connect(
                lambda _k, own=key: self._on_file_activated(own))
            patches_section.body.add_item(row)
            self.patch_rows[key] = row
            self.file_rows[key] = row
        if not analyzer.patches:
            patches_section.body.add_item(
                self._empty_label(i18n.t("shell.empty.exefs_patches")))
        self.list_widget.add_item(patches_section)

        # cheats
        cheats_title = i18n.t("shell.section.cheats", count=len(analyzer.cheats))
        cheats_section = CollapsibleSection(
            cheats_title, collapsed=section_states.get(cheats_title, False),
            body=ModListWidget())
        cheats_section.body.dropPaths.connect(self._on_paths_dropped)
        for clean_name in sorted(analyzer.cheats, key=lambda n: n.lower()):
            data = analyzer.cheats[clean_name]
            row = FileRow(clean_name, "  \u2514 " + clean_name,
                          checked=data.get("enabled", True))
            row.activated.connect(
                lambda _k, own=clean_name: self._on_file_activated(own))
            cheats_section.body.add_item(row)
            self.cheat_rows[clean_name] = row
            self.file_rows[clean_name] = row
        if not analyzer.cheats:
            cheats_section.body.add_item(
                self._empty_label(i18n.t("shell.empty.cheat_files")))
        self.list_widget.add_item(cheats_section)

        # engine modules: native code for the port, never a Forge plugin
        modules_title = i18n.t("shell.section.engine_modules",
                               count=len(analyzer.modules))
        modules_section = CollapsibleSection(
            modules_title, collapsed=section_states.get(modules_title, False),
            body=ModListWidget())
        modules_section.body.dropPaths.connect(self._module_drop_hint)
        for name in sorted(analyzer.modules, key=str.lower):
            data = analyzer.modules[name]
            chips = [("module", "module", True)]
            if not data.get("binary"):
                chips.append(("no binary", "muted", False))
            row = ModRow(name, name, checkbox=True, chips=chips,
                         variant="module", draggable=False)
            row.set_mod_enabled(bool(data.get("enabled")))
            row.toggled.connect(self._module_toggled)
            row.activated.connect(self._on_row_activated)
            row.setToolTip("Native code the recomp loads into its own process. "
                           "Not a Forge plugin; never installed on Eden or "
                           "Ryujinx. Apply writes engine_modules/enabled.txt.")
            modules_section.body.add_row(row)
            self._register_row(row, primary=False)
            self.module_rows[name] = row
            self.module_enabled[name] = bool(data.get("enabled"))
        if not analyzer.modules:
            modules_section.body.add_item(self._empty_label(
                i18n.t("shell.empty.engine_modules")
                if os.path.isdir(analyzer.engine_modules_path)
                else i18n.t("shell.empty.engine_modules_folder")))
        self.list_widget.add_item(modules_section)

        self._recomp_recolor_all()
        self._renumber_mod_rows()
        self._restore_list_view_state(view_state)

    def _empty_label(self, text):
        label = QLabel(text, self.list_widget)
        ui_scale.track_style(
            label, "color: %s; background: transparent; padding: 2px 6px;"
            % Colors.DISABLED)
        return label

    def _build_recomp_mod_rows(self, container, entries, analyzer, *,
                               draggable, primary, variant="romfs"):
        for clean_name, data in entries:
            chips = []
            if data.get("has_romfs"):
                chips.append(("romFS", "romfs", False))
            if data.get("has_exefs"):
                chips.append(("exefs", "exefs", False))
            if data.get("has_plugins"):
                chips.append(("forge", "forge", False))
            if data.get("has_arc"):
                chips.append(("arc", "arc", True))
            row = ModRow(clean_name, clean_name, checkbox=True, chips=chips,
                         variant=variant, draggable=draggable)
            if variant == "plugin":
                row.setToolTip(
                    "Plugin-only mod. Drag to reorder it; manifest load rules "
                    "still move dependencies ahead of what needs them. Its "
                    ".nro files stay listed under Forge Plugins and can be "
                    "toggled there.")
            row.set_mod_enabled(bool(data.get("enabled", True)))
            if primary:
                row.toggled.connect(self._recomp_mod_toggled)
                row.activated.connect(self._on_row_activated)
                row.ctrlClicked.connect(self._on_row_ctrl_clicked)
                row.contextRequested.connect(
                    lambda mid, pos, body=container:
                    self._on_row_context_menu(mid, pos, reorder_body=body))
            else:
                row.toggled.connect(self._recomp_mod_toggled)
                row.activated.connect(self._on_row_activated)
                row.ctrlClicked.connect(self._on_row_ctrl_clicked)
                row.contextRequested.connect(
                    lambda mid, pos, body=container:
                    self._on_row_context_menu(mid, pos, reorder_body=body))
            container.add_row(row)
            self._register_row(row, primary=primary)
            if primary:
                self.mod_enabled[clean_name] = bool(data.get("enabled", True))

    @staticmethod
    def _version_pill(version):
        # the header pill form of a manifest version
        text = str(version or "").strip()
        if not text:
            return ""
        return text if text.lower().startswith("v") else "v" + text

    @staticmethod
    def _plugin_name(entry):
        # manifest name when the release ships one, else the file stem
        raw = entry.get("manifest") or {}
        return ((raw.get("name") or "").strip()
                or os.path.splitext(str(entry.get("filename") or ""))[0])

    def _plugin_note(self, entry):
        # manifest version and author, shown beside the file name
        raw = entry.get("manifest") or {}
        authors = ", ".join(str(a) for a in (raw.get("authors") or []))
        parts = [self._version_pill(raw.get("version")), authors]
        if entry.get("ignored_by_recomp"):
            parts.append("(not loaded by the recomp)")
        return " \u00b7 ".join(part for part in parts if part)

    def _recomp_mod_toggled(self, mod_id, checked):
        self.mod_enabled[mod_id] = checked
        for row in self._rows_for(mod_id):
            if row.checkbox is not None and row.checkbox.isChecked() != checked:
                row.checkbox.blockSignals(True)
                row.checkbox.setChecked(checked)
                row.checkbox.blockSignals(False)
        order_adjusted = self._apply_manifest_load_order()
        self._recomp_recolor_all()
        self._renumber_mod_rows()
        if self.view_mode == "tree":
            self.populate_recomp_tree()
        message = ("'%s' %s. Click 'Apply Changes' to save."
                   % (mod_id, "enabled" if checked else "disabled"))
        if order_adjusted:
            message += "  Load order adjusted for manifest rules."
        self._mark_unapplied(message)

    def _module_drop_hint(self, _paths):
        # a module is a native library, not something mods/ can hold
        dialogs.info(self, "Engine modules",
                     "A module is not a mod: put its folder in engine_modules/ "
                     "beside mods/, so each <name>/ holds <name>.dll, then Scan "
                     "again.\n\nThe recomp loads it only while "
                     "engine_modules/enabled.txt lists that folder.")

    def _module_toggled(self, name, checked):
        # modules are not load-order items, they only go in or out of enabled.txt
        self.module_enabled[name] = checked
        self._mark_unapplied("Module '%s' %s. Click 'Apply Changes' to save."
                             % (name, "enabled" if checked else "disabled"))
        if self.view_mode == "tree":
            self.populate_recomp_tree()

    def _recomp_recolor_all(self):
        view = self._recomp_conflict_view()
        index_of = self._recomp_order_index()
        for mod_id, rows in list(self._rows_by_id.items()):
            if mod_id in self.module_rows:
                continue  # module rows carry their own accent
            enabled = self.mod_enabled.get(mod_id, True)
            if mod_id in self.selected_mods:
                state = "selected"
            elif not enabled:
                state = "disabled"
            elif mod_id not in view:
                state = "none"
            else:
                state = self._recomp_win_state(mod_id, view, index_of)
            for row in rows:
                row.set_conflict_state(state)

    def _recomp_order_ids(self):
        if self.recomp_mods_section is None:
            return []
        return self.recomp_mods_section.body.order_ids()

    def _is_recomp_orderable(self, mod_id):
        mods = getattr(getattr(self, "recomp", None), "mods", {}) or {}
        data = mods.get(mod_id)
        return True if data is None else bool(data.get("orderable", True))

    def _recomp_plugin_mod_ids(self):
        section = getattr(self, "recomp_plugin_mods_section", None)
        if section is not None:
            return section.body.order_ids()
        mods = getattr(getattr(self, "recomp", None), "mods", {}) or {}
        return sorted(
            (mid for mid, data in mods.items()
             if not data.get("orderable", True)),
            key=lambda name: (name.lower(), name))

    def _recomp_load_order_ids(self):
        content_ids = self._recomp_order_ids()
        plugin_ids = self._recomp_plugin_mod_ids()
        if not content_ids or not plugin_ids:
            return content_ids + plugin_ids
        _installed, _enabled, rules, aliases, _folders = self._rules_snapshot()
        return self._merged_load_order(content_ids, plugin_ids, rules, aliases)

    def _recomp_enabled(self, mod_id):
        return bool(self.mod_enabled.get(mod_id, True))

    def _recomp_conflict_view(self):
        # parked rivals do not count
        return self.recomp.conflict_view(self._recomp_enabled)

    def _recomp_order_index(self):
        return {name: i for i, name in enumerate(self._recomp_order_ids())}

    def _recomp_latest(self, mods, index_of):
        # later mod wins
        return self.recomp.latest_mod(mods, index_of)

    def _recomp_win_state(self, mod_id, view, index_of):
        return self.recomp.win_state(mod_id, view, index_of)

    def _recomp_conflict_warning(self):
        # confirm what gets overridden
        view = self._recomp_conflict_view()
        if not view:
            return ""
        index_of = self._recomp_order_index()
        lines = []
        for mod in sorted(view):
            rel, cell = sorted(view[mod].items())[0]
            winner = self._recomp_latest([mod] + cell["rivals"], index_of)
            lines.append("  \u2022 %s: %s vs %s \u2014 %s"
                         % (mod, rel, ", ".join(cell["rivals"]),
                            "yours" if winner == mod else winner + "'s"))
        text = ("\n\n%d mod(s) share changed content with another enabled "
                "mod; the later one wins:\n%s"
                % (len(view), "\n".join(lines[:8])))
        if len(lines) > 8:
            text += "\n  ... and %d more mod(s)" % (len(lines) - 8)
        return text

    # colours and toggling
    def _conflict_later_wins(self):
        # who wins differs per runtime
        return self.mode != "ryujinx"
