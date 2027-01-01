# view selection mixin: selection, keyboard nav, context menus

import os
import shutil
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMenu
from ...helpers.files import open_external_url, open_in_file_explorer
from ..mod_list import ModListWidget
from ...github import records as github_records
from ...redact import redact_path
from ..mod_row import FileRow, ModRow
from ... import i18n, mod_folders
from .. import dialogs


class ViewSelectionMixin:
    # selection
    def _active_scroll(self):
        if getattr(self, "view_mode", "list") == "raw":
            return getattr(self, "raw_scroll", self.list_scroll)
        return self.list_scroll

    def _on_row_activated(self, mod_id):
        if self.current_state == "working":
            return
        self._active_scroll().setFocus(Qt.MouseFocusReason)
        self._clear_file_selection()
        was_selected = len(self.selected_mods) == 1 and mod_id in self.selected_mods
        self.clear_selection()
        if was_selected:
            return
        self.selected_mods.add(mod_id)
        for row in self._rows_for(mod_id):
            row.set_selected(True)
        self._update_selection_bar()
        self.show_details(mod_id)

    def _on_row_ctrl_clicked(self, mod_id):
        self._active_scroll().setFocus(Qt.MouseFocusReason)
        self._clear_file_selection()
        if mod_id in self.selected_mods:
            self.selected_mods.discard(mod_id)
            for row in self._rows_for(mod_id):
                row.set_selected(False)
            if self.current_details_mod == mod_id:
                target = self._first_selected_mod()
                if target is None:
                    self._show_details_placeholder()
                else:
                    self.show_details(target)
        else:
            self.selected_mods.add(mod_id)
            for row in self._rows_for(mod_id):
                row.set_selected(True)
        self._update_selection_bar()
        try:
            self._after_order_change(edit=False)
        except TypeError:
            self._after_order_change()

    def _on_file_activated(self, key):
        # child row details
        if self.current_state == "working":
            return
        self.list_scroll.setFocus(Qt.MouseFocusReason)
        repeat = len(self.selected_files) == 1 and key in self.selected_files
        self._clear_file_selection()
        if repeat:
            # clicking the open child row again closes its details
            target = self._first_selected_mod()
            if target is None:
                self._show_details_placeholder()
            else:
                self.show_details(target)
            return
        self.selected_files.add(key)
        if key in self.file_rows:
            self.file_rows[key].set_selected(True)
        self._drop_mod_selection()
        self.show_details(key)

    # keyboard navigation
    def _nav_rows(self):
        # selectable rows in visual order, collapsed branches skipped
        rows = []
        root = (self.raw_widget if getattr(self, "view_mode", "list") == "raw"
                else self.list_widget)

        def walk(container):
            for widget in container.items():
                if isinstance(widget, (ModRow, FileRow)):
                    if widget.isVisibleTo(root):
                        rows.append(widget)
                elif not getattr(widget, "collapsed", False):
                    body = getattr(widget, "body", None)
                    if isinstance(body, ModListWidget):
                        walk(body)

        walk(root)
        return rows

    def _selected_nav_row(self, rows):
        # first visible row that belongs to the current selection
        wanted = set()
        for mod_id in self.selected_mods:
            row = self.mod_rows.get(mod_id)
            if row is not None:
                wanted.add(id(row))
            for extra in self._rows_for(mod_id):
                wanted.add(id(extra))
        for key in self.selected_files:
            row = self.file_rows.get(key)
            if row is None:
                row = self.eden_cheat_rows.get(key)
            if row is not None:
                wanted.add(id(row))
        for row in rows:
            if id(row) in wanted:
                return row
        return None

    def _step_selection(self, step):
        # arrow keys: move the single selection one visible row
        if (self.current_state == "working"
                or self.view_mode not in ("list", "raw")):
            return
        rows = self._nav_rows()
        if not rows:
            return
        current = self._selected_nav_row(rows)
        if current is None:
            target = rows[0] if step > 0 else rows[-1]
        else:
            index = next(i for i, row in enumerate(rows) if row is current)
            index = max(0, min(len(rows) - 1, index + step))
            target = rows[index]
            if target is current:
                return
        self._select_nav_row(target)
        self._active_scroll().ensureWidgetVisible(target, 0, 24)

    def _select_nav_row(self, row):
        # highlight the row and follow it in the details panel
        if isinstance(row, FileRow):
            for name, cheat_row in self.eden_cheat_rows.items():
                if cheat_row is row:
                    self._show_eden_cheat_details(name)
                    return
            self._clear_file_selection()
            self.selected_files.add(row.key)
            row.set_selected(True)
            self._drop_mod_selection()
            self.show_details(row.key)
            return
        self._clear_file_selection()
        if self.selected_mods != {row.mod_id}:
            for mod_id in list(self.selected_mods):
                for extra in self._rows_for(mod_id):
                    extra.set_selected(False)
            self.selected_mods.clear()
            self.selected_mods.add(row.mod_id)
            for extra in self._rows_for(row.mod_id):
                extra.set_selected(True)
            self._update_selection_bar()
        self.show_details(row.mod_id)

    def _file_toggled(self, key, checked):
        # a tick on a plugin or patch row is a pending change for Apply
        self._mark_unapplied("'%s' %s. Click 'Apply Changes' to save."
                             % (os.path.basename(str(key[1])),
                                "enabled" if checked else "disabled"))
        if self.current_details_mod == key:
            self.show_details(key)

    def _drop_mod_selection(self):
        # do not rebuild the clicked row
        if not self.selected_mods:
            return
        selected = list(self.selected_mods)
        self.selected_mods.clear()
        for mod_id in selected:
            for row in self._rows_for(mod_id):
                row.set_selected(False)
        self._update_selection_bar()

    def _clear_file_selection(self):
        if not self.selected_files:
            return
        self.selected_files.clear()
        for row in list(self.file_rows.values()):
            row.set_selected(False)
        for row in list(self.eden_cheat_rows.values()):
            row.set_selected(False)

    def _first_selected_mod(self):
        # visible order, so details move to the next highlighted row
        for row in self._nav_rows():
            if isinstance(row, ModRow) and row.mod_id in self.selected_mods:
                return row.mod_id
        return next(iter(self.selected_mods), None)

    def _show_details_placeholder(self):
        key = {"recomp": "shell.placeholder.recomp",
               "eden": "shell.placeholder.eden"}.get(
                   self.mode, "shell.placeholder.ryujinx")
        self.current_details_mod = None
        self.details.placeholder(i18n.t(key))

    def clear_selection(self):
        selected = list(self.selected_mods)
        self.selected_mods.clear()
        for mod_id in selected:
            for row in self._rows_for(mod_id):
                row.set_selected(False)
        self._update_selection_bar()
        if not self.selected_mods and not self.selected_files:
            self._show_details_placeholder()
        try:
            self._after_order_change(edit=False)
        except TypeError:
            self._after_order_change()

    def _update_selection_bar(self):
        count = len(self.selected_mods)
        if count:
            self.selection_label.setText("%d mod%s selected" %
                                         (count, "" if count == 1 else "s"))
            self.selection_bar.show()
        else:
            self.selection_bar.hide()

    def _bulk_enable(self, want):
        if not self.selected_mods:
            return
        count = 0
        for mod_id in list(self.selected_mods):
            if self.mode == "recomp":
                if mod_id not in self.mod_rows:
                    continue
                row = self.mod_rows[mod_id]
                if row.checkbox is None:
                    continue
                row.checkbox.setChecked(want)
            else:
                if mod_id in self.emulator.cheat_only_mods:
                    continue
                if self.emulator.special_cheats_folder_name == mod_id:
                    continue
                self._set_mod_enabled(mod_id, want)
            count += 1
        self._after_order_change("%s %d mod%s." %
                                 ("Enabled" if want else "Disabled", count,
                                  "" if count == 1 else "s"))

    def _bulk_delete(self):
        names = sorted(self.selected_mods)
        if not names:
            return
        if not dialogs.confirm(
                self, "Delete Selected",
                "Permanently delete %d selected mod%s?" %
                (len(names), "" if len(names) == 1 else "s")):
            return
        deleted = 0
        for mod_id in names:
            if self._delete_mod_path(mod_id, ask=False):
                deleted += 1
        self._after_order_change("Deleted %d mod%s." %
                                 (deleted, "" if deleted == 1 else "s"))

    def _delete_mod_path(self, mod_id, *, ask=True):
        path = self._module_folder(mod_id) if self.mode == "recomp" else None
        if path is None:
            path = self._mod_folder(mod_id)
        if not path or not os.path.isdir(path):
            dialogs.error(self, i18n.t("error.title.delete_failed"), i18n.t("error.msg.mod_folder_missing_for", mod=mod_id))
            return False
        if ask and not dialogs.confirm(self, "Delete Mod",
                                       "Delete '%s'?\n\n%s" % (mod_id, path)):
            return False
        try:
            shutil.rmtree(path)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.delete_failed"),
                          i18n.t("error.msg.delete_failed", mod=mod_id, error=exc))
            return False
        self._remove_rows(mod_id)
        return True

    def _mod_folder(self, mod_id):
        if self.mode == "recomp":
            getter = getattr(self.recomp, "get_current_mod_path", None)
            return getter(mod_id) if getter else ""
        if self.mode == "eden":
            checker = getattr(self.emulator, "is_mod_enabled", None)
            # parked one level down
            if checker is not None and not checker(mod_id):
                return os.path.join(self.emulator.disabled_mods_path, mod_id)
        if not self.emulator.mods_path:
            return ""
        return os.path.join(self.emulator.mods_path, mod_id)

    def _module_folder(self, mod_id):
        # engine modules live outside mods/, never a load-order entry
        data = self.recomp.modules.get(mod_id)
        return data.get("path") if data else None

    def _remove_rows(self, mod_id):
        rows = self._rows_for(mod_id)
        for row in rows:
            container = row.parentWidget()
            while container is not None and not isinstance(container,
                                                          ModListWidget):
                container = container.parentWidget()
            if isinstance(container, ModListWidget):
                container.remove_row(row)
        self._rows_by_id.pop(mod_id, None)
        self.mod_rows.pop(mod_id, None)
        self.mod_enabled.pop(mod_id, None)
        self.module_rows.pop(mod_id, None)
        self.module_enabled.pop(mod_id, None)
        self.selected_mods.discard(mod_id)
        self.cheat_rows.pop(mod_id, None)
        self._update_selection_bar()
        if self.mod_section is not None or getattr(self, "recomp_mods_section", None) is not None:
            if self._folder_state()["folders"]:
                self._render_folder_tree(self._reorder_container())

    def _add_folder_menu(self, menu, targets):
        state = self._folder_state()
        choices = self._folder_choices(state)
        if choices:
            submenu = menu.addMenu(i18n.t("menu.move_to_folder"))
            current = {state["assign"].get(mod_id) for mod_id in targets}
            for folder_id, label in choices:
                action = submenu.addAction(label)
                action.triggered.connect(
                    lambda _checked=False, fid=folder_id:
                    self._move_mods_to_folder(targets, fid))
            top = submenu.addAction(i18n.t("menu.top_level"))
            top.setEnabled(bool(current - {None}))
            top.triggered.connect(
                lambda _checked=False: self._move_mods_to_folder(targets, None))
            submenu.addSeparator()
        menu.addAction(i18n.t("menu.new_folder"),
                       lambda: self._new_folder(None, targets))
        menu.addSeparator()
        menu.addAction(i18n.t("menu.preset_folders"),
                       lambda: self._apply_preset_folders())
        menu.addAction(i18n.t("menu.restore_preset_order"),
                       lambda: self._restore_preset_folder_order())
        menu.addAction(i18n.t("menu.preset_folders_update"),
                       lambda: self._preset_update_categories())

    # context menus
    def _build_row_context_menu(self, menu, mod_id, reorder_body=None):
        multi = len(self.selected_mods) > 1 and mod_id in self.selected_mods
        if multi:
            menu.addAction(
                i18n.t("menu.enable_selected", count=len(self.selected_mods)),
                lambda: self._bulk_enable(True))
            menu.addAction(
                i18n.t("menu.disable_selected", count=len(self.selected_mods)),
                lambda: self._bulk_enable(False))
            menu.addSeparator()

        menu.addAction(i18n.t("menu.open_mod_folder"),
                       lambda: self._open_mod_folder(mod_id))
        if not multi:
            menu.addAction(i18n.t("menu.trim"),
                           lambda: self._trim_mod(mod_id))

        record = self._mod_record(mod_id)
        if record and record.get("gb_mod_id"):
            menu.addAction(i18n.t("menu.update"),
                           lambda: self._update_mod(mod_id))
        if record and record.get("page_url"):
            menu.addAction(i18n.t("menu.open_mod_page"),
                           lambda: self._open_gb_page(mod_id))
        menu.addAction(i18n.t("menu.link_gb"), lambda: self._link_gb(mod_id))
        menu.addAction(i18n.t("menu.check_update"),
                       lambda: self._check_update(mod_id))

        sidecar_gh = github_records.source(record)
        loader = getattr(self, "_load_manifest_raw", None)
        manifest = loader(mod_id) if callable(loader) else None
        gh_source = github_records.source(github_records.with_manifest(
            record, manifest))
        if gh_source:
            service = getattr(self.window(), "github", None)
            state = service.item(mod_id) if service is not None else None
            if state and state.get("status") == "update_available":
                menu.addAction(i18n.t("menu.update_from_github"),
                               lambda: self._update_from_github(mod_id))
                if state.get("page_url"):
                    menu.addAction(i18n.t("menu.open_github_release"),
                                   lambda: open_external_url(state["page_url"]))
            menu.addAction(i18n.t("menu.check_github_update"),
                           lambda: self._check_github_update(mod_id))
            if sidecar_gh:
                menu.addAction(i18n.t("menu.remove_github_link"),
                               lambda: self._unlink_github(mod_id))
        else:
            menu.addAction(i18n.t("menu.link_github"),
                           lambda: self._link_github(mod_id))

        if (getattr(self, "view_mode", "list") == "raw"
                and mod_id in self._orderable_ids()):
            ids = self.raw_widget.order_ids()
            if mod_id in ids:
                menu.addAction(i18n.t("menu.move_up"),
                               lambda: self._move_raw_row(mod_id, "up"))
                menu.addAction(i18n.t("menu.move_down"),
                               lambda: self._move_raw_row(mod_id, "down"))
                menu.addAction(i18n.t("menu.move_to_top"),
                               lambda: self._move_raw_row(mod_id, "top"))
                menu.addAction(i18n.t("menu.move_to_bottom"),
                               lambda: self._move_raw_row(mod_id, "bottom"))
                menu.addSeparator()
        elif self.mode == "recomp" and mod_id in self._orderable_ids():
            body = reorder_body or self._reorder_container()
            ids = body.order_ids() if body is not None else []
            if mod_id in ids:
                menu.addAction(i18n.t("menu.move_up"),
                               lambda: self._move_recomp_visible(
                                   mod_id, "up", body))
                menu.addAction(i18n.t("menu.move_down"),
                               lambda: self._move_recomp_visible(
                                   mod_id, "down", body))
                menu.addAction(i18n.t("menu.move_to_top"),
                               lambda: self._move_recomp_visible(
                                   mod_id, "top", body))
                menu.addAction(i18n.t("menu.move_to_bottom"),
                               lambda: self._move_recomp_visible(
                                   mod_id, "bottom", body))
                menu.addSeparator()

        if (self.mode == "ryujinx" and self.view_mode != "raw"
                and mod_id in self._orderable_ids()):
            menu.addAction(i18n.t("menu.move_to_top"),
                           lambda: self._move_mod_to_edge(mod_id, "top"))
            menu.addAction(i18n.t("menu.move_to_bottom"),
                           lambda: self._move_mod_to_edge(mod_id, "bottom"))
            menu.addSeparator()

        learner = getattr(self, "_learned_rule_candidates", None)
        cleaner = getattr(self, "_sort_clean_id", None)
        if (callable(learner) and not multi
                and mod_id in self._orderable_ids()):
            pairs = learner(mod_id)
            display_mod = cleaner(mod_id) if callable(cleaner) else mod_id
            for field, target in pairs[:2]:
                key = ("menu.always_after" if field == "after"
                       else "menu.always_before")
                menu.addAction(
                    i18n.t(key, mod=display_mod, target=target),
                    lambda _checked=False, f=field, t=target:
                    self._add_learned_rule(mod_id, f, t))
            if pairs:
                menu.addSeparator()

        pin_toggle = getattr(self, "_toggle_pin", None)
        is_pinned = getattr(self, "_is_mod_pinned", None)
        if (callable(pin_toggle) and callable(is_pinned)
                and mod_id in self._orderable_ids()):
            pinned = bool(is_pinned(mod_id))
            menu.addAction(
                i18n.t("menu.unpin") if pinned else i18n.t("menu.pin"),
                lambda: pin_toggle(mod_id))
            menu.addSeparator()

        can_folder = (self.view_mode != "raw"
                      and mod_id in self._orderable_ids())
        if can_folder:
            targets = ([m for m in self._reorder_container().order_ids()
                        if m in self.selected_mods] if multi else [mod_id])
            self._add_folder_menu(menu, targets)

        if multi:
            menu.addAction(
                i18n.t("menu.delete_selected", count=len(self.selected_mods)),
                self._bulk_delete)
        else:
            menu.addAction(i18n.t("menu.delete_mod"),
                           lambda: self._delete_mod(mod_id))

    def _on_row_context_menu(self, mod_id, global_pos, reorder_body=None):
        menu = QMenu(self)
        self._build_row_context_menu(menu, mod_id, reorder_body)
        menu.exec(global_pos)

    def _trim_mod(self, mod_id):
        folder = self._module_folder(mod_id) if self.mode == "recomp" else None
        if not folder:
            folder = self._mod_folder(mod_id)
        if not folder or not os.path.isdir(folder):
            dialogs.warn(self, i18n.t("error.title.not_found"),
                         i18n.t("error.msg.no_folder_loaded"))
            return
        self.open_arcbarber(mode="trim", sources=[folder])

    def _delete_mod(self, mod_id):
        if self._delete_mod_path(mod_id):
            shown = getattr(self, "current_details_mod", None)
            # a plugin or patch shows as (mod, rel_path)
            if shown == mod_id or (isinstance(shown, tuple)
                                   and shown[:1] == (mod_id,)):
                self.current_details_mod = None
                self.details.clear()
                self.details.hint(i18n.t("shell.placeholder.select"))
            self._after_order_change("Deleted '%s'." % mod_id)

    def _open_mod_folder(self, mod_id):
        path = self._mod_folder(mod_id)
        if path and os.path.isdir(path):
            open_in_file_explorer(path)
        else:
            dialogs.warn(self, i18n.t("error.title.not_found"), i18n.t("error.msg.folder_not_found", path=redact_path(path)))

    def _move_mod_to_edge(self, mod_id, side):
        container = self._reorder_container()
        if container is None:
            return
        state = self._folder_state()
        if not state["folders"]:
            ids = [i for i in container.order_ids() if i != mod_id]
            index = 0 if side == "top" else len(ids)
            if container.move_row(mod_id, index):
                self._after_order_change(
                    "Order changed. Click 'Apply Changes' to save.")
            return
        flat_ids = container.order_ids()
        if mod_id not in flat_ids:
            return
        ids = [i for i in flat_ids if i != mod_id]
        ids.insert(0 if side == "top" else len(ids), mod_id)
        old = state["assign"].get(mod_id)
        state["assign"].pop(mod_id, None)
        after = mod_folders.order_ids(state, ids)
        if after == flat_ids and old is None:
            return
        self._save_folder_state(state)
        self._render_folder_tree(container, after)
        self._after_order_change(
            "Order changed. Click 'Apply Changes' to save.")

    def _move_mod_relative(self, mod_id, target_id, below):
        # put mod right before/after target; joins target's folder when nested
        container = self._reorder_container()
        if container is None:
            return False
        flat_ids = container.order_ids()
        if target_id not in flat_ids:
            self._status("Cannot reorder: '%s' is not in the load order."
                         % target_id)
            return False
        state = self._folder_state()
        if not state["folders"]:
            ids = [i for i in flat_ids if i != mod_id]
            index = ids.index(target_id) + (1 if below else 0)
            return container.move_row(mod_id, index)
        target_folder = state["assign"].get(target_id)
        old = state["assign"].get(mod_id)
        moved_ids = mod_folders.move_mod(
            state, flat_ids, mod_id, target_folder,
            anchor_id=target_id, anchor_after=below)
        new_ids = mod_folders.order_ids(state, moved_ids)
        if new_ids == flat_ids and state["assign"].get(mod_id) == old:
            return False
        self._save_folder_state(state)
        self._render_folder_tree(container, new_ids)
        return True

    def _move_mod_above(self, mod_id, target_id):
        if self._move_mod_relative(mod_id, target_id, False):
            self._status("'%s' set to win over '%s'. Click 'Apply Changes'."
                         % (mod_id, target_id))
            self._after_order_change()

    def _move_mod_below(self, mod_id, target_id):
        # later mod wins
        if self._move_mod_relative(mod_id, target_id, True):
            self._status("'%s' now loads after '%s' (later wins). "
                         "Click 'Apply Changes'." % (mod_id, target_id))
            self._after_order_change()

    def _recomp_make_win(self, mod_id, rivals):
        container = self._reorder_container()
        if container is None:
            return
        index_of = {name: i for i, name in enumerate(container.order_ids())}
        live = [r for r in rivals if r != mod_id and r in index_of]
        if live:
            self._move_mod_below(mod_id, self._recomp_latest(live, index_of))

    def _reorder_container(self):
        if self.mode == "recomp":
            if self.recomp_mods_section is None:
                return None
            return self.recomp_mods_section.body
        if self.mod_section is None:
            return None
        return self.mod_section.body
