# view emulator list mixin: ryujinx/eden rows, folders, load order

import os
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMenu, QPushButton, QSizePolicy
from ..mod_folder import ModFolderItem
from ..mod_list import ModListWidget
from ..sections import CollapsibleSection
from ...redact import redact_path
from ..mod_row import ChildRow, FileRow, ModRow
from ...rules import resolver as rules_resolver
from ... import i18n, mod_folders
from .. import dialogs, scale as ui_scale


class ViewEmulatorListMixin:
    # populate (ryujinx)
    def populate_mod_list(self, keep_state=None):
        view_state = (self._capture_list_view_state()
                      if keep_state is None else keep_state)
        section_states = view_state.get("sections", {})
        self.list_widget.clear_items()
        self.mod_section = None
        self.mod_rows = {}
        self._rows_by_id = {}
        self.mod_enabled = {}
        self.eden_cheat_rows = {}
        self.selected_mods.clear()
        self._update_selection_bar()

        analyzer = self.emulator
        all_mods = analyzer.load_order
        special = analyzer.special_cheats_folder_name
        romfs_mods = [m for m in all_mods
                      if m != special and m not in analyzer.cheat_only_mods]

        def mod_is_on(mod_name):
            # disabled prefix
            if self.mode == "eden":
                return analyzer.is_mod_enabled(mod_name)
            return not mod_name.startswith("~")

        # orderable stack, in the order the loader reads
        mods_title = i18n.t("shell.section.mods", count=len(romfs_mods))
        mods_section = CollapsibleSection(
            mods_title, collapsed=section_states.get(mods_title, False),
            body=ModListWidget())
        mods_section.body.entryDropped.connect(
            lambda kind, item_id, target, body=mods_section.body:
            self._apply_drop_target(kind, item_id, target, body))
        mods_section.body.dropPaths.connect(self._on_paths_dropped)
        mods_section.body.reorderRequested.connect(
            lambda mod_id, index: self._on_reorder_requested(
                mod_id, index, mods_section.body))
        mods_section.body.folderMoved.connect(
            lambda folder_id, into, index, body=mods_section.body:
            self._on_folder_moved(folder_id, into, index, body))
        mods_section.body.modIntoFolder.connect(
            lambda mod_id, folder_id, body=mods_section.body:
            self._on_mod_dropped_into_folder(mod_id, folder_id, body))
        self.list_widget.add_item(mods_section)
        self.mod_section = mods_section

        labels = getattr(analyzer, "mod_labels", {})
        for mod_name in romfs_mods:
            marks = labels.get(mod_name) or {}
            chips = []
            if marks.get("romfs"):
                chips.append(("romFS", "romfs", False))
            if marks.get("exefs"):
                chips.append(("exefs", "exefs", False))
            if marks.get("forge"):
                chips.append(("forge", "forge", False))
            if marks.get("arc"):
                chips.append(("arc", "arc", True))
            row = ModRow(mod_name, analyzer.strip_prefix(mod_name),
                         checkbox=True, draggable=True, chips=chips)
            row.set_mod_enabled(mod_is_on(mod_name))
            row.toggled.connect(self._on_row_toggled)
            row.activated.connect(self._on_row_activated)
            row.ctrlClicked.connect(self._on_row_ctrl_clicked)
            row.contextRequested.connect(self._on_row_context_menu)
            mods_section.body.add_row(row)
            self._register_row(row)
            self.mod_enabled[mod_name] = mod_is_on(mod_name)
        original_ids = mods_section.body.order_ids()
        ordered_ids = self._ensure_preset_folders(original_ids)
        if not romfs_mods and ordered_ids is None:
            mods_section.body.add_item(
                self._empty_label(i18n.t("shell.empty.mods_installed")))
        else:
            self._render_folder_tree(mods_section.body, ordered_ids)
        if ordered_ids is not None and ordered_ids != original_ids:
            self._mark_unapplied()

        if special:
            # the header and the folder it points at are one row
            title = ("Ryujinx Enabled Cheats" if self.mode == "ryujinx"
                     else "Enabled Cheats")
            row = ModRow(special, title, checkbox=False,
                         chips=[(analyzer.strip_prefix(special), "muted",
                                 False)],
                         variant="section", bold=True, draggable=False)
            row.activated.connect(self._on_row_activated)
            row.contextRequested.connect(self._on_row_context_menu)
            self.list_widget.add_row(row)
            self._register_row(row)

        # cheats: the recomp's plugin row look, one indent per cheat
        cheat_mods = [m for m in all_mods if m in analyzer.cheat_only_mods]
        if cheat_mods or self.mode == "ryujinx":
            cheats_title = i18n.t("shell.section.cheats", count=len(cheat_mods))
            cheats_section = CollapsibleSection(
                cheats_title, collapsed=section_states.get(cheats_title, False),
                body=ModListWidget())
            cheats_section.body.dropPaths.connect(self._on_paths_dropped)
            for mod_name in cheat_mods:
                row = ChildRow(mod_name, analyzer.strip_prefix(mod_name))
                row.activated.connect(self._on_row_activated)
                row.contextRequested.connect(self._on_row_context_menu)
                cheats_section.body.add_row(row)
                self._register_row(row)
            if not cheat_mods:
                cheats_section.body.add_item(
                    self._empty_label(i18n.t("shell.empty.cheats")))
            self.list_widget.add_item(cheats_section)

        if self.mode == "eden":
            self._populate_eden_cheats(analyzer, section_states)

        self._populate_raw_list()
        if ordered_ids is not None and ordered_ids != original_ids:
            self._sync_raw_widget_order(ordered_ids)
        self._renumber_mod_rows()
        self._restore_list_view_state(view_state)

    def _populate_eden_cheats(self, analyzer, section_states=None):
        # one folder per cheat
        self.eden_cheat_rows = {}
        states = analyzer.cheat_states()
        self.eden_cheat_states = dict(states)
        title = i18n.t("shell.section.cheats", count=len(states))
        section = CollapsibleSection(
            title, collapsed=(section_states or {}).get(title, False),
            body=ModListWidget())
        section.body.dropPaths.connect(self._on_paths_dropped)
        for name, enabled in states.items():
            row = FileRow(name, "  \u2514 " + name, checked=enabled)
            if not enabled:
                row.set_note("(in disabled_cheats)")
            row.toggled.connect(
                lambda key, checked: self._on_eden_cheat_toggled(key, checked))
            row.activated.connect(
                lambda key: self._show_eden_cheat_details(key))
            section.body.add_item(row)
            self.eden_cheat_rows[name] = row
        if not states:
            section.body.add_item(
                self._empty_label(i18n.t("shell.empty.cheats_installed")))
        self.list_widget.add_item(section)

    def _on_eden_cheat_toggled(self, name, checked):
        self.eden_cheat_states[name] = bool(checked)
        self._status("Cheat '%s' %s. Click 'Apply Changes' to save."
                     % (name, "enabled" if checked else "disabled"))

    def _show_eden_cheat_details(self, name):
        self.list_scroll.setFocus(Qt.MouseFocusReason)
        self._drop_mod_selection()
        self._clear_file_selection()
        self.selected_files.add(name)
        row = self.eden_cheat_rows.get(name)
        if row is not None:
            row.set_selected(True)
        self.current_details_mod = None
        self.details.clear()
        enabled = self.eden_cheat_states.get(name, True)
        self.details.heading("Cheat: %s" % name)
        folder = self.emulator.cheat_folder_path(name)
        code_path = self.emulator.cheat_code_path(name)
        rows = [
            ("State", "Enabled" if enabled else "Disabled (in disabled_cheats)"),
            ("Folder", redact_path(folder)),
            ("Cheat file", redact_path(code_path) if code_path else "(none)"),
        ]
        self.details.card(rows, open_path=folder)

        # one row per block
        files = self.emulator.cheat_code_files(name)
        entries = []
        raw_text = None
        for path in files:
            try:
                with open(path, "r", encoding="utf-8",
                          errors="replace") as handle:
                    text = handle.read()
            except Exception as exc:
                self.details.hint("Could not read %s: %s"
                                  % (os.path.basename(path),
                                     redact_path(str(exc))))
                continue
            if raw_text is None:
                raw_text = text
            for index, (title, block) in enumerate(
                    self.emulator.cheat_blocks(text)):
                entries.append((path, index, title, block))

        if not entries:
            if files:
                self.details.hint("No [Title] header in this cheat's .txt, so "
                                  "there is no entry to list or edit.")
            else:
                self.details.hint("No .txt inside this cheat's cheats/ folder.")
            return

        self.details.label("Cheat entries (%d)" % len(entries), bold=True)
        if len(files) > 1:
            self.details.hint("This folder holds %d .txt files; the code box "
                              "below shows %s." % (len(files),
                                                   os.path.basename(files[0])))
        for path, index, title, block in entries:
            holder, box = self.details.row()
            label = QLabel(title, holder)
            label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            box.addWidget(label, 1)
            view_btn = QPushButton("View Code", holder)
            ui_scale.set_fixed(view_btn, w=100)
            view_btn.clicked.connect(
                lambda _checked=False, t=title, b=block:
                dialogs.CheatCodeDialog.view(self, t, b))
            box.addWidget(view_btn, 0)
            edit_btn = QPushButton("Edit", holder)
            ui_scale.set_fixed(edit_btn, w=70)
            edit_btn.clicked.connect(
                lambda _checked=False, n=name, p=path, i=index, t=title:
                self._edit_eden_cheat_block(n, p, i, t))
            box.addWidget(edit_btn, 0)
        self.details.hint("Eden has no per-entry switch: a cheat is enabled or "
                          "disabled as a folder (tick it in the list, then "
                          "Apply). Split a multi-block file to get separate "
                          "ticks.")

        if raw_text is not None:
            self.details.label("Cheat code", bold=True)
            self.details.code_area(raw_text, height=220)
            blocks = self.emulator.cheat_blocks(raw_text)
            if len(blocks) > 1:
                self.details.hint("This one file holds %d cheat blocks; Eden "
                                  "lists them as a single cheat entry."
                                  % len(blocks))
                holder, box = self.details.row()
                box.addStretch(1)
                split_btn = QPushButton(
                    "Split into %d separate cheats" % len(blocks), holder)
                split_btn.setToolTip(
                    "Create one cheat folder per [Title] block, then park the "
                    "original in disabled_cheats/ so the codes are not loaded "
                    "twice.")
                split_btn.clicked.connect(
                    lambda _checked=False, n=name, c=len(blocks):
                    self._split_eden_cheat(n, c))
                box.addWidget(split_btn, 0)

    def _edit_eden_cheat_block(self, cheat_name, path, index, title):
        try:
            with open(path, "r", encoding="utf-8",
                      errors="replace") as handle:
                text = handle.read()
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.read_failed"), str(exc))
            return
        blocks = self.emulator.cheat_blocks(text)
        if not 0 <= index < len(blocks):
            dialogs.warn(self, i18n.t("error.title.not_found"),
                         i18n.t("error.msg.cheat_entry_gone"))
            return
        current = blocks[index][1]
        edited = dialogs.CheatCodeDialog.edit(self, title, current)
        if edited is None or edited == current:
            return
        try:
            self.emulator.update_cheat_block(path, index, edited)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.write_failed"), str(exc))
            return
        self._status("Saved cheat entry '%s'." % title)
        self._show_eden_cheat_details(cheat_name)

    def _split_eden_cheat(self, name, count):
        enabled = self.eden_cheat_states.get(name, True)
        extra = ("" if enabled else
                 "\nThe original is disabled, so the new folders go into "
                 "disabled_cheats/ too; tick them and Apply to turn them on.")
        if not dialogs.confirm(
                self, "Split Cheat",
                "'%s' holds %d cheat blocks in one file.\n\n"
                "Split it into %d separate cheat folders, one per block, so "
                "each can be ticked on its own?\n\n"
                "The new folders are created next to the original, and the "
                "original is moved to disabled_cheats/ (still on disk, just "
                "not loaded) so the same codes are not applied twice.%s"
                % (name, count, count, extra)):
            return
        try:
            created = self.emulator.split_cheat_entry(name)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.split_failed"), str(exc))
            return
        self._status("Split '%s' into %d cheats: %s"
                     % (name, len(created), ", ".join(created)))
        self._pending_details_cheat = created[0] if created else None
        self.run_scan()

    def _register_row(self, row, primary=True):
        self._rows_by_id.setdefault(row.mod_id, []).append(row)
        if primary:
            self.mod_rows[row.mod_id] = row

    def _rows_for(self, mod_id):
        return list(self._rows_by_id.get(mod_id, []))

    def _list_rows(self, container=None):
        # rows in a stack, sections walked in place
        rows = []
        for widget in (container or self.list_widget).items():
            if isinstance(widget, ModRow):
                rows.append(widget)
                continue
            body = getattr(widget, "body", None)
            if isinstance(body, ModListWidget):
                rows.extend(self._list_rows(body))
        return rows

    def _row_stack(self, mod_id):
        # stack that owns a row, nested folder bodies included
        row = self.mod_rows.get(mod_id)
        container = row.parentWidget() if row is not None else None
        while container is not None:
            if isinstance(container, ModListWidget):
                return container
            container = container.parentWidget()
        for widget in self.list_widget.items():
            body = getattr(widget, "body", None)
            if isinstance(body, ModListWidget):
                found = body.find_row(mod_id)
                if found is not None:
                    return found.parentWidget()
        return None

    def _order_ids(self):
        if self._raw_layout_active():
            raw_ids = self._raw_order_ids()
            if raw_ids:
                return raw_ids
        return [row.mod_id for row in self._list_rows()]

    def _orderable_ids(self):
        return [row.mod_id for row in self._list_rows()
                if row.checkbox is not None]

    def _manifest_sorted_ids(self, ids, rules, aliases):
        canon = [aliases.get(mod_id, mod_id) for mod_id in ids]
        enabled = {canon[index] for index, mod_id in enumerate(ids)
                   if self._is_mod_enabled(mod_id)}
        later_wins = self._conflict_later_wins()
        # Ryujinx screen order is reverse(P); scan-time resolver works in P
        p_ids = canon if later_wins else list(reversed(canon))
        ordered = rules_resolver.order_with_load_rules(
            p_ids, enabled, rules, aliases)
        ordered = ordered if later_wins else list(reversed(ordered))
        by_id = {}
        for mod_id, key in zip(ids, canon):
            by_id.setdefault(key, []).append(mod_id)
        return [by_id[key].pop(0) for key in ordered if by_id.get(key)]

    def _apply_manifest_load_order(self):
        # load_after/load_before reorder enabled rows only, other rows stay put
        container = self._reorder_container()
        if container is None or self.current_state == "working":
            return False
        ids = container.order_ids()
        if len(ids) < 2:
            return False
        _installed, _enabled, rules, aliases, _folders = self._rules_snapshot()
        new_ids = self._manifest_sorted_ids(ids, rules, aliases)
        if new_ids == ids:
            return False
        state = self._folder_state()
        if state["folders"]:
            changed = self._apply_flat_order(container, new_ids)
        else:
            changed = container.reorder_to(new_ids)
        if changed and getattr(self, "raw_widget", None) is not None:
            self._sync_raw_widget_order(container.order_ids())
        return changed

    def _load_numbers(self):
        # numbers only for loadable mods
        ids = self._recomp_order_ids() if self.mode == "recomp" else self._order_ids()
        numbers = {}
        for mod_id in ids:
            row = self.mod_rows.get(mod_id)
            if row is None or row.checkbox is None:
                continue
            if getattr(row, "variant", "") not in ("romfs", "plugin"):
                continue
            if not self.mod_enabled.get(mod_id, row.checkbox.isChecked()):
                continue
            numbers[mod_id] = len(numbers) + 1
        return numbers

    def _renumber_mod_rows(self):
        numbers = self._load_numbers()
        for mod_id, rows in list(self._rows_by_id.items()):
            value = numbers.get(mod_id)
            for row in rows:
                if not hasattr(row, "set_index"):
                    continue
                # gutter stays hidden for rows that are not part of load order
                mod_row = getattr(row, "variant", "") in ("romfs", "plugin")
                row.set_index(value, reserve=mod_row and row.checkbox is not None)
        self.refresh_update_badges()

    # folders: view-only grouping over the same flat load order
    def _folder_key(self):
        if self.mode == "recomp":
            base = getattr(self.recomp, "mods_path", "") or self.recomp.root_path
        else:
            base = getattr(self.emulator, "mods_path", "")
        if not base:
            return None
        norm = os.path.normcase(os.path.abspath(base)).replace("\\", "/")
        return "%s|%s" % (self.mode, norm)

    def _folder_state(self):
        key = self._folder_key()
        if not key:
            return mod_folders.new_state()
        raw = self.mod_folders.get(key)
        if raw is None:
            return mod_folders.new_state()
        state = mod_folders.clean_state(raw)
        self.mod_folders[key] = state
        return state

    def _save_folder_state(self, state):
        if not getattr(self, "_sort_plan_active", False):
            invalidator = getattr(self, "_invalidate_auto_sort_undo", None)
            if callable(invalidator):
                invalidator()
        key = self._folder_key()
        if key:
            self.mod_folders[key] = state
        self.save_config()

    def _detach_folder_rows(self, container):
        # empty a stack tree, keeping the ModRow objects and dropping shells
        rows = []
        for widget in list(container._items):
            container._layout.removeWidget(widget)
            if isinstance(widget, ModRow):
                widget.hide()
                widget.setParent(None)
                rows.append(widget)
                continue
            body = getattr(widget, "body", None)
            if isinstance(body, ModListWidget):
                rows.extend(self._detach_folder_rows(body))
            widget.hide()
            widget.deleteLater()
        container._items = []
        container.rows = {}
        return rows

    def _render_folder_tree(self, container, flat_ids=None):
        # rebuild folder widgets around the existing ModRow objects
        if container is None:
            return
        rows = self._detach_folder_rows(container)
        by_id = {}
        for row in rows:
            by_id.setdefault(row.mod_id, row)
        if flat_ids is None:
            flat_ids = [row.mod_id for row in rows]
        keep = set(by_id)
        flat_ids = [mod_id for mod_id in flat_ids if mod_id in keep]
        state = self._folder_state()
        # collapsed folders keep their rows in the body, just hidden
        plan = mod_folders.flatten(state, flat_ids, visible=False,
                                   reverse_slots=(self.mode == "ryujinx"))
        stack = [container]
        for entry in plan:
            depth = entry["depth"]
            stack = stack[:depth + 1]
            if not stack:
                stack = [container]
            target = stack[-1]
            if entry["kind"] == "folder":
                item = ModFolderItem(entry["folder"], depth, entry["count"])
                item.header.clicked.connect(self._on_folder_clicked)
                item.header.toggleRequested.connect(self._on_folder_toggled)
                item.header.renameRequested.connect(self._begin_folder_rename)
                item.header.renameCommitted.connect(self._commit_folder_rename)
                item.header.contextRequested.connect(self._on_folder_context_menu)
                item.body.dropPaths.connect(self._on_paths_dropped)
                item.body.entryDropped.connect(
                    lambda kind, item_id, target, body=item.body:
                    self._apply_drop_target(kind, item_id, target, body))
                item.body.reorderRequested.connect(
                    lambda mod_id, index, body=item.body:
                    self._on_reorder_requested(mod_id, index, body))
                item.body.folderMoved.connect(
                    lambda folder_id, into, index, body=item.body:
                    self._on_folder_moved(folder_id, into, index, body))
                item.body.modIntoFolder.connect(
                    lambda mod_id, folder_id, body=item.body:
                    self._on_mod_dropped_into_folder(mod_id, folder_id, body))
                target.add_item(item)
                stack.append(item.body)
            else:
                row = by_id.get(entry["mod_id"])
                if row is not None:
                    target.add_row(row)
                    row.show()
        self._sync_folder_toggles(container)

    def _sync_folder_toggles(self, container=None):
        # folder ticks mirror their mods' enabled state
        container = container if container is not None else self._reorder_container()
        if container is None:
            return
        for item in container.findChildren(ModFolderItem):
            rows = [row for row in item.body.row_widgets()
                    if getattr(row, "checkbox", None) is not None]
            total = len(rows)
            enabled = sum(1 for row in rows
                          if self._is_mod_enabled(row.mod_id))
            item.header.set_folder_enabled(total > 0 and enabled == total,
                                           0 < enabled < total)

    def _folder_item(self, folder_id):
        container = self._reorder_container()
        if container is None:
            return None
        for item in container.findChildren(ModFolderItem):
            if item.folder_id == folder_id:
                return item
        return None

    def _on_folder_clicked(self, folder_id):
        state = self._folder_state()
        folder = mod_folders.find_folder(state, folder_id)
        if folder is None:
            return
        mod_folders.set_collapsed(state, folder_id, not folder["collapsed"])
        self._save_folder_state(state)
        self._render_folder_tree(self._reorder_container())

    def _on_folder_toggled(self, folder_id, checked):
        container = self._reorder_container()
        state = self._folder_state()
        folder = mod_folders.find_folder(state, folder_id)
        item = self._folder_item(folder_id)
        if container is None or folder is None or item is None:
            self._sync_folder_toggles(container)
            return
        mod_ids = []
        for row in item.body.row_widgets():
            if getattr(row, "checkbox", None) is None:
                continue
            if row.mod_id not in mod_ids:
                mod_ids.append(row.mod_id)
        if not mod_ids:
            self._sync_folder_toggles(container)
            self._status("Folder '%s' has no mods to toggle." % folder["name"])
            return
        for mod_id in mod_ids:
            self._set_mod_enabled(mod_id, checked, emit=False)
        order_adjusted = self._apply_manifest_load_order()
        message = ("Folder '%s' %s (%d mod%s). Click 'Apply Changes' to save."
                   % (folder["name"], "enabled" if checked else "disabled",
                      len(mod_ids), "" if len(mod_ids) == 1 else "s"))
        if order_adjusted:
            message += "  Load order adjusted for manifest rules."
        self._after_order_change(message)

    def _begin_folder_rename(self, folder_id):
        item = self._folder_item(folder_id)
        if item is not None:
            item.begin_rename()

    def _commit_folder_rename(self, folder_id, name):
        state = self._folder_state()
        folder = mod_folders.find_folder(state, folder_id)
        container = self._reorder_container()
        if folder is None or container is None:
            return
        name = str(name or "").strip()
        if not name or mod_folders.sibling_name_taken(
                state, name, folder["parent"], exclude_id=folder_id):
            self._status("A folder named '%s' already exists here." % name)
            self._render_folder_tree(container)
            return
        mod_folders.rename_folder(state, folder_id, name)
        self._save_folder_state(state)
        self._render_folder_tree(container)
        self._status("Folder renamed to '%s'." % name)

    def _new_folder(self, parent_id=None, mod_ids=()):
        container = self._reorder_container()
        if container is None:
            return
        state = self._folder_state()
        parent = mod_folders.find_folder(state, parent_id)
        if parent is not None and (mod_folders.folder_depth(state, parent_id)
                                   >= mod_folders.MAX_DEPTH):
            self._status("Folders can only be nested %d levels deep." % mod_folders.MAX_DEPTH)
            return
        prompt = ("Subfolder name:" if parent is not None else "Folder name:")
        name = dialogs.ask_text(self, "New Folder", prompt, "")
        name = str(name or "").strip()
        if not name:
            return
        parent_key = parent["id"] if parent is not None else None
        if mod_folders.sibling_name_taken(state, name, parent_key):
            self._status("A folder named '%s' already exists here." % name)
            return
        flat_ids = container.order_ids()
        move_ids = [mod_id for mod_id in (mod_ids or ()) if mod_id in flat_ids]
        mod_folders.create_folder(state, name, parent_key, move_ids)
        new_ids = mod_folders.order_ids(state, flat_ids)
        self._save_folder_state(state)
        self._render_folder_tree(container, new_ids)
        if move_ids:
            self._after_order_change(
                "Folder '%s' created. Click 'Apply Changes' to save." % name)
        else:
            self._status("Folder '%s' created." % name)

    def _delete_folder(self, folder_id):
        container = self._reorder_container()
        if container is None:
            return
        state = self._folder_state()
        folder = mod_folders.find_folder(state, folder_id)
        if folder is None:
            return
        members = mod_folders.subtree_mod_ids(state, container.order_ids(),
                                              folder_id)
        if members and not dialogs.confirm(
                self, "Delete Folder",
                "Delete folder '%s'?\n\nIts %d mod%s stay installed and keep "
                "their load order." % (folder["name"], len(members),
                                       "" if len(members) == 1 else "s")):
            return
        mod_folders.delete_folder(state, folder_id)
        self._save_folder_state(state)
        self._render_folder_tree(container)
        self._status("Folder '%s' deleted; its mods stay in place."
                     % folder["name"])

    def _move_folder_to_top(self, folder_id):
        container = self._reorder_container()
        if container is None:
            return
        state = self._folder_state()
        flat_ids = container.order_ids()
        new_ids = mod_folders.move_folder(state, flat_ids, folder_id, None)
        if new_ids is None:
            self._status("That folder cannot be moved there.")
            return
        mod_folders.place_sibling(state, new_ids, folder_id, None)
        after = mod_folders.order_ids(state, new_ids)
        changed = True
        self._save_folder_state(state)
        self._render_folder_tree(container, after)
        message = "Folder moved to top level."
        if changed:
            self._after_order_change(
                message + " Click 'Apply Changes' to save.")
        else:
            self._status(message)

    def _folder_choices(self, state, parent=None, prefix=""):
        choices = []
        for folder in state["folders"]:
            if folder["parent"] != parent:
                continue
            label = ("%s / %s" % (prefix, folder["name"])
                     if prefix else folder["name"])
            choices.append((folder["id"], label))
            choices.extend(self._folder_choices(
                state, folder["id"], label))
        return choices

    def _move_mods_to_folder(self, mod_ids, folder_id):
        container = self._reorder_container()
        if container is None:
            return
        state = self._folder_state()
        flat_ids = container.order_ids()
        targets = [mod_id for mod_id in mod_ids if mod_id in flat_ids]
        if not targets:
            return
        before_assign = {mod_id: state["assign"].get(mod_id) for mod_id in targets}
        mod_folders.assign_mods(state, targets, folder_id)
        new_ids = mod_folders.order_ids(state, flat_ids)
        changed = new_ids != flat_ids or any(
            before_assign[mod_id] != state["assign"].get(mod_id)
            for mod_id in targets)
        self._save_folder_state(state)
        self._render_folder_tree(container, new_ids)
        folder = mod_folders.find_folder(state, folder_id)
        where = folder["name"] if folder is not None else "top level"
        message = ("Moved %d mod%s to '%s'." % (
            len(targets), "" if len(targets) == 1 else "s", where))
        if changed:
            self._after_order_change(
                message + " Click 'Apply Changes' to save.")
        else:
            self._status(message)

    def _on_folder_context_menu(self, folder_id, global_pos):
        state = self._folder_state()
        folder = mod_folders.find_folder(state, folder_id)
        if folder is None:
            return
        menu = QMenu(self)
        depth = mod_folders.folder_depth(state, folder_id)
        if depth < mod_folders.MAX_DEPTH:
            menu.addAction(i18n.t("menu.new_subfolder"),
                           lambda: self._new_folder(folder_id))
        menu.addAction(i18n.t("menu.rename"),
                       lambda: self._begin_folder_rename(folder_id))
        if folder.get("parent"):
            menu.addAction(i18n.t("menu.move_to_top_level"),
                           lambda: self._move_folder_to_top(folder_id))
        menu.addSeparator()
        menu.addAction(i18n.t("menu.preset_folders"),
                       lambda: self._apply_preset_folders())
        menu.addAction(i18n.t("menu.restore_preset_order"),
                       lambda: self._restore_preset_folder_order())
        menu.addAction(i18n.t("menu.preset_folders_update"),
                       lambda: self._preset_update_categories())
        menu.addSeparator()
        menu.addAction(i18n.t("menu.delete_folder"),
                       lambda: self._delete_folder(folder_id))
        menu.exec(global_pos)

    def _apply_drop_target(self, source_kind, source_id, target, container):
        root = self._reorder_container()
        if root is None or target is None:
            return
        if container is not None and container is not root:
            # subset stack (recomp romfs): map the target to its visible slot
            ids = container.order_ids()
            if target.target_type == "end":
                index = len(ids)
            elif target.target_id in ids:
                index = ids.index(target.target_id)
                if target.kind == "after":
                    index += 1
            else:
                return
            if source_kind == "mod":
                self._apply_recomp_visible_move(source_id, index, container)
            return
        state = self._folder_state()
        flat_ids = root.order_ids()
        if not state["folders"]:
            if source_kind != "mod" or source_id not in flat_ids:
                return
            others = [item for item in flat_ids if item != source_id]
            if target.target_type == "end":
                index = len(others)
            elif target.target_id in others:
                index = others.index(target.target_id)
                if target.kind == "after":
                    index += 1
            else:
                return
            if root.move_row(source_id, index):
                self._after_order_change(
                    "Moved '%s'. Click 'Apply Changes' to save." % source_id)
            return
        if source_kind == "mod":
            self._drop_mod_target(source_id, target, container, state, flat_ids)
        elif source_kind == "folder":
            self._drop_folder_target(source_id, target, container, state,
                                     flat_ids)

    def _folder_mod_members(self, state, flat_ids, folder_id, exclude=None):
        return [mod_id for mod_id in mod_folders.subtree_mod_ids(
            state, flat_ids, folder_id) if mod_id != exclude]

    def _parent_anchor(self, state, flat_ids, parent_id, side, exclude=()):
        # first/last mod in a container, used for empty-folder drop edges
        block = set(exclude)
        if parent_id:
            members = [mod_id for mod_id in mod_folders.subtree_mod_ids(
                state, flat_ids, parent_id) if mod_id not in block]
        else:
            members = [mod_id for mod_id in flat_ids if mod_id not in block]
        if not members:
            return None, False, None
        if side == "before":
            return members[0], False, None
        return members[-1], True, None

    def _drop_mod_target(self, mod_id, target, container, state, flat_ids):
        if mod_id not in flat_ids:
            return
        old = state["assign"].get(mod_id)
        anchor_id = anchor_after = prev_id = None
        target_folder = container.folder_id
        if target.target_type == "end":
            target_folder = container.folder_id
            if target_folder:
                members = self._folder_mod_members(
                    state, flat_ids, target_folder, mod_id)
                if members:
                    anchor_id, anchor_after = members[-1], True
                else:
                    prev_id = mod_folders.prev_mod_before_folder(
                        state, flat_ids, target_folder)
        elif target.target_type == "mod":
            if target.target_id not in flat_ids or target.target_id == mod_id:
                return
            target_folder = state["assign"].get(target.target_id)
            anchor_id = target.target_id
            anchor_after = target.kind == "after"
        elif target.target_type == "folder":
            folder = mod_folders.find_folder(state, target.target_id)
            if folder is None:
                return
            if target.kind == "into":
                target_folder = target.target_id
                members = self._folder_mod_members(
                    state, flat_ids, target_folder, mod_id)
                if members:
                    anchor_id, anchor_after = members[-1], True
                else:
                    prev_id = mod_folders.prev_mod_before_folder(
                        state, flat_ids, target_folder)
            else:
                target_folder = folder["parent"]
                members = self._folder_mod_members(
                    state, flat_ids, target.target_id, mod_id)
                if members:
                    if target.kind == "before":
                        anchor_id, anchor_after = members[0], False
                    else:
                        anchor_id, anchor_after = members[-1], True
                else:
                    anchor_id, anchor_after, prev_id = self._parent_anchor(
                        state, flat_ids, target_folder,
                        "before" if target.kind == "before" else "after",
                        exclude={mod_id})
                    if anchor_id is None and prev_id is None:
                        # no sibling mods: place at the container edge
                        ids = [item for item in flat_ids if item != mod_id]
                        index = 0 if target.kind == "before" else len(ids)
                        moved = ids[:index] + [mod_id] + ids[index:]
                        if target_folder:
                            state["assign"][mod_id] = target_folder
                        else:
                            state["assign"].pop(mod_id, None)
                        self._finish_folder_drop(state, flat_ids, moved, mod_id)
                        return
        else:
            return
        moved = mod_folders.move_mod(
            state, flat_ids, mod_id, target_folder,
            anchor_id=anchor_id, anchor_after=anchor_after, prev_id=prev_id)
        self._finish_folder_drop(state, flat_ids, moved, mod_id, old)

    def _finish_folder_drop(self, state, flat_ids, moved, source_id, old=None):
        new_ids = mod_folders.order_ids(state, moved)
        if new_ids == flat_ids and state["assign"].get(source_id) == old:
            return
        root = self._reorder_container()
        self._save_folder_state(state)
        self._render_folder_tree(root, new_ids)
        self._after_order_change(
            "Moved '%s'. Click 'Apply Changes' to save." % source_id)

    def _drop_folder_target(self, folder_id, target, container, state,
                            flat_ids):
        before_state = mod_folders.clean_state(state)
        folder = mod_folders.find_folder(state, folder_id)
        if folder is None:
            return
        if target.target_type == "mod":
            if target.target_id not in flat_ids:
                return
            new_parent = state["assign"].get(target.target_id)
            new_ids = mod_folders.move_folder(
                state, flat_ids, folder_id, new_parent,
                anchor_id=target.target_id,
                anchor_after=target.kind == "after")
        elif target.target_type == "end":
            new_ids = mod_folders.move_folder(
                state, flat_ids, folder_id, container.folder_id)
        elif target.target_type == "folder":
            if target.target_id == folder_id:
                return
            target_folder = mod_folders.find_folder(state, target.target_id)
            if target_folder is None:
                return
            if target.kind == "into":
                new_ids = mod_folders.move_folder(
                    state, flat_ids, folder_id, target_folder["id"])
            else:
                new_parent = target_folder["parent"]
                members = self._folder_mod_members(
                    state, flat_ids, target.target_id, exclude=folder_id)
                if members:
                    anchor_id = (members[0] if target.kind == "before"
                                 else members[-1])
                    new_ids = mod_folders.move_folder(
                        state, flat_ids, folder_id, new_parent,
                        anchor_id=anchor_id,
                        anchor_after=target.kind == "after")
                else:
                    anchor_id, anchor_after, prev_id = self._parent_anchor(
                        state, flat_ids, new_parent,
                        "before" if target.kind == "before" else "after",
                        exclude=set(mod_folders.subtree_mod_ids(
                            state, flat_ids, folder_id)))
                    if anchor_id is None and prev_id is None:
                        # move to the parent's edge manually
                        block = mod_folders.subtree_mod_ids(
                            state, flat_ids, folder_id)
                        block_set = set(block)
                        remaining = [item for item in flat_ids
                                     if item not in block_set]
                        folder["parent"] = new_parent
                        index = (0 if target.kind == "before"
                                 else len(remaining))
                        new_ids = (remaining[:index] + block
                                   + remaining[index:])
                    else:
                        new_ids = mod_folders.move_folder(
                            state, flat_ids, folder_id, new_parent,
                            anchor_id=anchor_id, anchor_after=anchor_after,
                            prev_id=prev_id)
        else:
            return
        if new_ids is None:
            self._status("That folder cannot be moved there.")
            return
        new_parent = folder["parent"]
        if target.target_type == "folder" and target.kind == "before":
            mod_folders.place_sibling(state, new_ids, folder_id, new_parent,
                                      before_id=target.target_id)
        elif target.target_type == "folder" and target.kind == "after":
            mod_folders.place_sibling(state, new_ids, folder_id, new_parent,
                                      after_id=target.target_id)
        else:
            mod_folders.place_sibling(state, new_ids, folder_id, new_parent)
        after = mod_folders.order_ids(state, new_ids)
        if after == flat_ids and mod_folders.clean_state(state) == before_state:
            return
        root = self._reorder_container()
        self._save_folder_state(state)
        self._render_folder_tree(root, after)
        self._after_order_change(
            "Folder moved. Click 'Apply Changes' to save.")

    def _on_folder_moved(self, folder_id, into_folder_id, index, container):
        root = self._reorder_container()
        if root is None:
            return
        state = self._folder_state()
        flat_ids = root.order_ids()
        before_state = mod_folders.clean_state(state)
        if into_folder_id:
            new_ids = mod_folders.move_folder(state, flat_ids, folder_id,
                                              into_folder_id)
        else:
            target_parent = getattr(container, "folder_id", None)
            block = set(mod_folders.subtree_mod_ids(state, flat_ids, folder_id))
            cid = [mod_id for mod_id in container.order_ids()
                   if mod_id not in block]
            index = max(0, min(int(index or 0), len(cid)))
            anchor_id = anchor_after = prev_id = None
            if index < len(cid):
                anchor_id = cid[index]
            elif cid:
                anchor_id, anchor_after = cid[-1], True
            else:
                subs = (mod_folders.subtree_folder_ids(state, target_parent)
                        if target_parent else None)
                siblings = [mod_id for mod_id in flat_ids
                            if mod_id not in block
                            and (subs is None
                                 or state["assign"].get(mod_id) in subs)]
                prev_id = siblings[-1] if siblings else None
            new_ids = mod_folders.move_folder(
                state, flat_ids, folder_id, target_parent,
                anchor_id=anchor_id, anchor_after=anchor_after,
                prev_id=prev_id)
        if new_ids is None:
            self._status("That folder cannot be moved there.")
            return
        mod_folders.place_sibling(state, new_ids, folder_id,
                                  mod_folders.find_folder(
                                      state, folder_id)["parent"])
        after = mod_folders.order_ids(state, new_ids)
        changed = (after != flat_ids
                   or mod_folders.clean_state(state) != before_state)
        self._save_folder_state(state)
        self._render_folder_tree(root, after)
        message = "Folder moved."
        if changed:
            self._after_order_change(
                message + " Click 'Apply Changes' to save.")
        else:
            self._status(message)

    def _on_mod_dropped_into_folder(self, mod_id, folder_id, container):
        root = self._reorder_container()
        if root is None:
            return
        state = self._folder_state()
        folder = mod_folders.find_folder(state, folder_id)
        flat_ids = root.order_ids()
        if folder is None or mod_id not in flat_ids:
            return
        old = state["assign"].get(mod_id)
        others = [item for item in mod_folders.subtree_mod_ids(
            state, flat_ids, folder_id) if item != mod_id]
        if others:
            moved = mod_folders.move_mod(
                state, flat_ids, mod_id, folder_id,
                anchor_id=others[-1], anchor_after=True)
        else:
            prev = mod_folders.prev_mod_before_folder(state, flat_ids,
                                                      folder_id)
            moved = mod_folders.move_mod(state, flat_ids, mod_id, folder_id,
                                         prev_id=prev)
        new_ids = mod_folders.order_ids(state, moved)
        if new_ids == flat_ids and state["assign"].get(mod_id) == old:
            return
        self._save_folder_state(state)
        self._render_folder_tree(root, new_ids)
        self._after_order_change(
            "Moved '%s' into folder '%s'. Click 'Apply Changes' to save."
            % (mod_id, folder["name"]))

    def _apply_flat_order(self, container, new_ids):
        # flat order from rules/profiles/sort wins over folder grouping
        state = self._folder_state()
        current = container.order_ids()
        if not state["folders"]:
            return container.reorder_to(new_ids)
        known = set(current)
        wanted = ([mod_id for mod_id in new_ids if mod_id in known]
                  + [mod_id for mod_id in current if mod_id not in set(new_ids)])
        projected = mod_folders.project_flat_order(state, wanted)
        if projected is None:
            disabled = {mod_id for mod_id in wanted
                        if not self._is_mod_enabled(mod_id)}
            if mod_folders.trim_to_flat_order(state, wanted, keep=disabled):
                self._save_folder_state(state)
            projected = wanted
        self._render_folder_tree(container, projected)
        return container.order_ids() == wanted
