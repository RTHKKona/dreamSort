# view toggling mixin: row colours, toggles, reorder state

from ..reorder import project_subset_move, target_for_move
from ... import mod_folders


class ViewTogglingMixin:
    def update_all_border_colors(self):
        order = self._order_ids()
        order_index = {name: i for i, name in enumerate(order)}
        later_wins = self._conflict_later_wins()
        conflicts = getattr(self.emulator, "conflicts", {}) or {}
        for mod_id in list(self.mod_rows):
            rows = self._rows_for(mod_id)
            if mod_id in self.selected_mods:
                for row in rows:
                    row.set_selected(True)
                continue
            primary = self.mod_rows[mod_id]
            if primary.checkbox is None:
                primary.set_conflict_state("none")
                continue
            if not self.mod_enabled.get(mod_id, True):
                state = "disabled"
            else:
                # one vote per contested path
                wins = 0
                losses = 0
                for rivals in conflicts.get(mod_id, {}).values():
                    contenders = [
                        name for name in [mod_id] + list(rivals)
                        if name == mod_id or self.mod_enabled.get(name, True)
                    ]
                    contenders = [name for name in contenders
                                  if name in order_index]
                    if len(contenders) < 2:
                        continue
                    pick = max if later_wins else min
                    holder = pick(contenders, key=lambda name: order_index[name])
                    if holder == mod_id:
                        wins += 1
                    else:
                        losses += 1

                if losses and wins <= losses:
                    state = "loser"
                elif wins:
                    state = "winner"
                else:
                    state = "none"
            for row in rows:
                if row is not primary:
                    row.set_conflict_state(state)

    def _on_row_toggled(self, mod_id, checked):
        self.mod_enabled[mod_id] = checked
        for row in self._rows_for(mod_id):
            if row.checkbox is not None and row.checkbox.isChecked() != checked:
                row.checkbox.blockSignals(True)
                row.checkbox.setChecked(checked)
                row.checkbox.blockSignals(False)
        order_adjusted = (False if getattr(self, "view_mode", "list") == "raw"
                          else self._apply_manifest_load_order())
        message = ("'%s' %s. Click 'Apply Changes' to save."
                   % (mod_id, "enabled" if checked else "disabled"))
        if order_adjusted:
            message += "  Load order adjusted for manifest rules."
        self._after_order_change(message)

    def _set_mod_enabled(self, mod_id, enabled, *, emit=True):
        if not getattr(self, "_sort_plan_active", False):
            invalidator = getattr(self, "_invalidate_auto_sort_undo", None)
            if callable(invalidator):
                invalidator()
        self.mod_enabled[mod_id] = bool(enabled)
        for row in self._rows_for(mod_id):
            if row.checkbox is None:
                continue
            if row.checkbox.isChecked() == bool(enabled):
                continue
            if emit:
                row.checkbox.setChecked(bool(enabled))
            else:
                row.checkbox.blockSignals(True)
                row.checkbox.setChecked(bool(enabled))
                row.checkbox.blockSignals(False)

    def _is_mod_enabled(self, mod_id):
        if mod_id in self.mod_enabled:
            return bool(self.mod_enabled[mod_id])
        row = self.mod_rows.get(mod_id)
        if row is not None:
            if row.checkbox is None:
                return True
            return row.checkbox.isChecked()
        # mod missing from the current rows falls back to scan data
        data = self.recomp.mods.get(mod_id) if self.mode == "recomp" else None
        return bool((data or {}).get("enabled", False))

    def _live_conflicts(self, mod_id):
        # only enabled rivals
        conflicts = getattr(self.emulator, "conflicts", {}) or {}
        live = {}
        for rel_path, rivals in (conflicts.get(mod_id, {}) or {}).items():
            active = [name for name in rivals if self._is_mod_enabled(name)]
            if active:
                live[rel_path] = active
        return live

    def _live_conflict_mod_ids(self):
        return [mod_id for mod_id in self._order_ids()
                if self._is_mod_enabled(mod_id) and self._live_conflicts(mod_id)]

    def _on_raw_entry_dropped(self, source_kind, source_id, target):
        if source_kind != "mod":
            return
        widget = getattr(self, "raw_widget", None)
        if widget is None:
            return
        ids = widget.order_ids()
        if source_id not in ids:
            return
        others = [item for item in ids if item != source_id]
        if target.target_type == "end":
            index = len(others)
        elif target.target_id in others:
            index = others.index(target.target_id)
            if target.kind == "after":
                index += 1
        else:
            return
        if widget.move_row(source_id, index):
            self._after_order_change(
                "Order changed. Click 'Apply Changes' to save.")

    def _on_reorder_requested(self, mod_id, index, container):
        if container is None:
            return
        if index is not None and index < 0:
            # dropped beside a stack: end of the row's own stack
            container = self._row_stack(mod_id) or container
            index = len(container.order_ids())
        root = self._reorder_container()
        state = self._folder_state()
        if not state["folders"] or root is None:
            if container.move_row(mod_id, index):
                self._after_order_change(
                    "Order changed. Click 'Apply Changes' to save.")
            return
        flat_ids = root.order_ids()
        if mod_id not in flat_ids:
            return
        cid = [item for item in container.order_ids() if item != mod_id]
        index = max(0, min(int(index or 0), len(cid)))
        target = getattr(container, "folder_id", None)
        anchor_id = anchor_after = prev_id = None
        if index < len(cid):
            anchor_id = cid[index]
        elif cid:
            anchor_id, anchor_after = cid[-1], True
        elif target:
            prev_id = mod_folders.prev_mod_before_folder(state, flat_ids,
                                                          target)
        old_assigned = state["assign"].get(mod_id)
        moved_ids = mod_folders.move_mod(
            state, flat_ids, mod_id, target, anchor_id=anchor_id,
            anchor_after=anchor_after, prev_id=prev_id)
        new_ids = mod_folders.order_ids(state, moved_ids)
        if new_ids == flat_ids and state["assign"].get(mod_id) == old_assigned:
            return
        self._save_folder_state(state)
        self._render_folder_tree(root, new_ids)
        self._after_order_change(
            "Moved '%s'. Click 'Apply Changes' to save." % mod_id)

    def _apply_recomp_visible_move(self, mod_id, index, container):
        root = self._reorder_container()
        if root is None or container is None:
            return
        full_ids = root.order_ids()
        visible_ids = container.order_ids()
        target = target_for_move(visible_ids, mod_id, index)
        if target is None:
            return
        new_full = project_subset_move(full_ids, visible_ids, mod_id, index)
        if new_full == full_ids:
            return
        state = self._folder_state()
        if state["folders"]:
            anchor_id, anchor_after = target
            folder_id = state["assign"].get(anchor_id)
            moved_ids = mod_folders.move_mod(
                state, full_ids, mod_id, folder_id,
                anchor_id=anchor_id, anchor_after=anchor_after)
            new_ids = mod_folders.order_ids(state, moved_ids)
            if new_ids == full_ids:
                return
            self._save_folder_state(state)
            self._render_folder_tree(root, new_ids)
        else:
            root.reorder_to(new_full)
        self._after_order_change(
            "Moved '%s'. Click 'Apply Changes' to save." % mod_id)

    def _move_recomp_visible(self, mod_id, action, container):
        visible = container.order_ids() if container is not None else []
        if mod_id not in visible:
            return
        at = visible.index(mod_id)
        if action == "up":
            index = at - 1
        elif action == "down":
            index = at + 2
        elif action == "top":
            index = 0
        else:
            index = len(visible)
        self._apply_recomp_visible_move(mod_id, index, container)

    def _sync_recomp_romfs_order(self):
        section = self.recomp_romfs_section
        if section is None:
            return
        body = section.body
        current = body.order_ids()
        if not current:
            return
        visible = set(current)
        wanted = [item for item in self._recomp_order_ids() if item in visible]
        if wanted != current:
            body.reorder_to(wanted)

    def _after_order_change(self, status_text=None, *, edit=True):
        if edit and not getattr(self, "_sort_plan_active", False):
            invalidator = getattr(self, "_invalidate_auto_sort_undo", None)
            if callable(invalidator):
                invalidator()
        if getattr(self, "view_mode", "list") != "raw":
            container = self._reorder_container()
            if container is not None:
                self._sync_raw_widget_order(container.order_ids())
        if self.mode == "recomp":
            self._sync_recomp_romfs_order()
            self._recomp_recolor_all()
            self._renumber_mod_rows()
            if self.current_details_mod is not None:
                self.refresh_details()
            if self.view_mode == "tree":
                self.populate_recomp_tree()
        else:
            self.update_all_border_colors()
            self._renumber_mod_rows()
            if self.view_mode == "tree":
                self.populate_mod_tree()
        self._sync_folder_toggles()
        updater = getattr(self, "_update_auto_sort_enabled", None)
        if callable(updater):
            updater()
        self._mark_unapplied(status_text)

    def _mark_unapplied(self, status_text=None):
        # nothing is on disk yet, so flag the commit button
        self._unapplied = True
        self.apply_btn.setProperty("unapplied", True)
        self.apply_btn.style().unpolish(self.apply_btn)
        self.apply_btn.style().polish(self.apply_btn)
        self._status(status_text
                     or "Unapplied changes. Click 'Apply Changes' to save.")

    def _clear_unapplied(self):
        self._unapplied = False
        self.apply_btn.setProperty("unapplied", False)
        self.apply_btn.style().unpolish(self.apply_btn)
        self.apply_btn.style().polish(self.apply_btn)
