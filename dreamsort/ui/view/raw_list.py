# view raw list mixin: flat mods/load_order.txt view

import os
from PySide6.QtWidgets import QLabel
from ... import i18n, mod_folders
from ..mod_row import ModRow


class ViewRawListMixin:
    # raw list

    def _raw_layout_active(self):
        return getattr(self, "view_mode", "list") == "raw"

    def _raw_order_ids(self):
        widget = getattr(self, "raw_widget", None)
        if widget is None:
            return []
        return [row.mod_id for row in widget.row_widgets()
                if getattr(row, "checkbox", None) is not None]

    def _sync_raw_widget_order(self, ordered_ids, keep_disabled_slots=False):
        widget = getattr(self, "raw_widget", None)
        if widget is None or not ordered_ids:
            return
        current = self._raw_order_ids()
        if not current:
            return
        known = set(current)
        head = [mod_id for mod_id in ordered_ids if mod_id in known]
        head_set = set(head)
        tail = [mod_id for mod_id in current if mod_id not in head_set]
        # rows keep their own enabled state, so sync their order directly
        wanted = head + tail
        if keep_disabled_slots and self.mode == "recomp":
            # keep '# off:' rows in their existing raw positions on load
            disabled = {mod_id for mod_id in current
                        if not self._is_mod_enabled(mod_id)}
            if disabled:
                enabled_order = [mod_id for mod_id in head
                                 if mod_id not in disabled]
                placed = set(enabled_order)
                enabled_order += [mod_id for mod_id in current
                                  if mod_id not in disabled
                                  and mod_id not in placed]
                filled = []
                index = 0
                for mod_id in current:
                    if mod_id in disabled:
                        filled.append(mod_id)
                    elif index < len(enabled_order):
                        filled.append(enabled_order[index])
                        index += 1
                    else:
                        filled.append(mod_id)
                wanted = filled + [mod_id for mod_id in enabled_order[index:]]
        if wanted != current:
            widget.reorder_to(wanted)

    def _read_raw_load_order_entries(self):
        # file lines only: enabled names and '# off:' names
        path = getattr(self.recomp, "load_order_path", "")
        if not path or not os.path.isfile(path):
            return None
        entries = []
        try:
            with open(path, "r", encoding="utf-8-sig", errors="ignore") as handle:
                for line in handle:
                    text = line.strip()
                    if not text:
                        continue
                    if text.startswith("# off: "):
                        name = text[7:].strip()
                        if name:
                            entries.append((name, False))
                        continue
                    if text.startswith("#"):
                        continue
                    entries.append((text, True))
        except OSError:
            return None
        return entries

    def _populate_raw_list(self):
        widget = getattr(self, "raw_widget", None)
        if widget is None:
            return
        widget.clear_items()
        self.raw_rows = {}
        rows = []
        if self.mode == "recomp":
            rows = self._raw_recomp_specs()
        else:
            rows = self._raw_emulator_specs()
        for mod_id, label, data, chips, variant in rows:
            row = ModRow(mod_id, label, checkbox=True, chips=chips,
                         variant=variant, draggable=True)
            row.set_mod_enabled(self.mod_enabled.get(
                mod_id, bool(data.get("enabled", True))))
            if self.mode == "recomp":
                row.toggled.connect(self._recomp_mod_toggled)
            else:
                row.toggled.connect(self._on_row_toggled)
            row.activated.connect(self._on_row_activated)
            row.ctrlClicked.connect(self._on_row_ctrl_clicked)
            row.contextRequested.connect(
                lambda mid, pos, body=widget:
                self._on_row_context_menu(mid, pos, reorder_body=body))
            widget.add_row(row)
            self._register_row(row, primary=False)
            self.raw_rows[mod_id] = row
            if mod_id in self.selected_mods:
                row.set_selected(True)
        if not rows:
            label = QLabel(i18n.t("shell.empty.mods"), widget)
            label.setProperty("role", "muted")
            widget.add_item(label)

    def _raw_recomp_specs(self):
        mods = getattr(self.recomp, "mods", {}) or {}
        by_raw = {}
        for clean, data in mods.items():
            raw = data.get("raw_name") or clean
            by_raw[raw] = clean
            by_raw.setdefault(clean, clean)
        specs = []
        seen = set()
        entries = self._read_raw_load_order_entries()
        if entries is not None:
            for name, _enabled in entries:
                clean = by_raw.get(name)
                if clean is None or clean in seen:
                    continue
                seen.add(clean)
                data = mods.get(clean, {})
                specs.append(self._raw_recomp_spec(
                    clean, name, data))
        for clean in self._recomp_order_ids():
            if clean in seen or clean not in mods:
                continue
            data = mods[clean]
            seen.add(clean)
            label = data.get("raw_name") or clean
            specs.append(self._raw_recomp_spec(clean, label, data))
        return specs

    @staticmethod
    def _raw_recomp_spec(clean, label, data):
        chips = []
        if data.get("has_romfs"):
            chips.append(("romFS", "romfs", False))
        if data.get("has_exefs"):
            chips.append(("exefs", "exefs", False))
        if data.get("has_plugins"):
            chips.append(("forge", "forge", False))
        if data.get("has_arc"):
            chips.append(("arc", "arc", True))
        variant = "romfs" if data.get("orderable", True) else "plugin"
        return clean, label, data, chips, variant

    def _raw_emulator_specs(self):
        analyzer = self.emulator
        labels = getattr(analyzer, "mod_labels", {}) or {}
        primary = {mod_id for mod_id, row in self.mod_rows.items()
                   if getattr(row, "checkbox", None) is not None}
        specs = []
        seen = set()
        for mod_name in getattr(analyzer, "load_order", []) or []:
            if mod_name not in primary or mod_name in seen:
                continue
            seen.add(mod_name)
            specs.append(self._raw_emulator_spec(
                analyzer, labels, mod_name))
        for mod_name in self._list_rows():
            mod_id = mod_name.mod_id if hasattr(mod_name, "mod_id") else mod_name
            if mod_id not in primary or mod_id in seen:
                continue
            seen.add(mod_id)
            specs.append(self._raw_emulator_spec(
                analyzer, labels, mod_id))
        return specs

    @staticmethod
    def _raw_emulator_spec(analyzer, labels, mod_name):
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
        return (mod_name, analyzer.strip_prefix(mod_name),
                {"enabled": not str(mod_name).startswith("~")},
                chips, "romfs")

    def _on_raw_reorder_requested(self, mod_id, index):
        before = self.raw_widget.order_ids()
        if not self.raw_widget.move_row(mod_id, index):
            return
        raw_ids = self.raw_widget.order_ids()
        if raw_ids == before:
            return
        self._sync_raw_order_to_main(mod_id, raw_ids)
        self._after_order_change(
            "Order changed. Click 'Apply Changes' to save.")

    def _sync_raw_order_to_main(self, moved_id, raw_ids):
        root = self._reorder_container()
        if root is None or not raw_ids:
            return False
        state = self._folder_state()
        if not state["folders"]:
            return root.reorder_to(raw_ids)
        mod_folders.fit_moved_mod_to_order(state, raw_ids, moved_id)
        self._save_folder_state(state)
        self._render_folder_tree(root, raw_ids)
        return root.order_ids() == raw_ids

    def _move_raw_row(self, mod_id, action):
        ids = self.raw_widget.order_ids()
        if mod_id not in ids:
            return
        at = ids.index(mod_id)
        if action == "up":
            index = at - 1
        elif action == "down":
            index = at + 1
        elif action == "top":
            index = 0
        else:
            index = len(ids)
        self._on_raw_reorder_requested(mod_id, index)

    def _refresh_order_visuals(self):
        self._sync_folder_toggles()
        if self.mode == "recomp":
            self._recomp_recolor_all()
        else:
            self.update_all_border_colors()
        self._renumber_mod_rows()