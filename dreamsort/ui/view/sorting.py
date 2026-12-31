# view sorting mixin: snapshot, Auto-Sort dialog bridge, plan apply

import copy

from PySide6.QtCore import QTimer

from ... import app_logging, i18n, mod_folders
from ...rules import store as rules_store
from ...sorter import build_plan, SortSnapshot
from ...sorter import masterlist as masterlist_mod
from .. import dialogs


class ViewSortMixin:
    def _sort_screen_ids(self):
        if self.mode == "recomp":
            return list(self._recomp_order_ids())
        return list(self._order_ids())

    def _collect_sort_snapshot(self):
        installed, _enabled_ids, rules, aliases, _folders = \
            self._rules_snapshot()
        screen_ids = self._sort_screen_ids()
        enabled = {mod_id: bool(self._is_mod_enabled(mod_id))
                   for mod_id in screen_ids}
        identities = {mod_id: self._preset_identity(mod_id)
                      for mod_id in screen_ids}
        conflicts = {}
        if self.mode == "recomp" and getattr(self, "recomp", None) is not None:
            try:
                conflicts = self.recomp.conflict_view(
                    lambda name: bool(enabled.get(name, True)))
            except Exception:
                conflicts = {}
        else:
            raw = getattr(getattr(self, "emulator", None), "conflicts", {}) or {}
            conflicts = copy.deepcopy(raw)
        key = self._folder_key()
        pins = set(self._auto_sort_pins(key)) if key else set()
        user_rules = self._auto_sort_user_rules(key) if key else []
        return SortSnapshot(
            folder_key=key or "",
            mode=self.mode,
            later_wins=bool(self._conflict_later_wins()),
            screen_ids=screen_ids,
            enabled=enabled,
            installed=set(installed),
            rules=dict(rules),
            aliases=dict(aliases),
            identities=identities,
            conflicts=conflicts,
            folders=copy.deepcopy(self._folder_state()),
            pins=pins,
            user_rules=user_rules,
            blocked={},
            target=rules_store.target_for_mode(self.mode),
            masterlist=masterlist_mod.load(),
        )

    def _update_auto_sort_enabled(self):
        button = getattr(self, "auto_sort_btn", None)
        if button is None:
            return
        container = getattr(self, "_reorder_container", lambda: None)()
        has_mods = bool(container is not None and container.order_ids())
        busy = bool(getattr(self, "_scanning", False)
                    or getattr(self, "current_state", "idle") == "working")
        button.setEnabled(has_mods and not busy)
        accent = getattr(self, "_update_auto_sort_accent", None)
        if callable(accent):
            accent()

    def open_auto_sort(self):
        if self._scanning or self.current_state == "working":
            return
        container = self._reorder_container()
        if container is None or not container.order_ids():
            self._status(i18n.t("sorter.status.no_mods"))
            return
        try:
            snapshot = self._collect_sort_snapshot()
            plan = build_plan(snapshot)
        except Exception as exc:
            app_logging.exception("Auto-Sort failed: %s", exc)
            dialogs.error(self, i18n.t("sorter.title"), str(exc))
            return
        if plan.is_empty():
            remember = getattr(self, "_remember_current_auto_sort_order", None)
            if callable(remember):
                remember()
            self._status(i18n.t("sorter.status.already_ordered"))
            return
        from ..sort_dialog import AutoSortDialog
        dialog = AutoSortDialog(self, snapshot, plan)
        if dialog.exec() != AutoSortDialog.Accepted:
            return
        if (self.mode != snapshot.mode
                or self._folder_key() != snapshot.folder_key):
            self._status(i18n.t("sorter.status.discarded"))
            return
        final_plan = dialog.plan
        status = i18n.t(
            "sorter.status.applied",
            moves=len(final_plan.moves),
            folders=len(final_plan.folders))
        if not self._apply_sort_plan(
                final_plan, status_text=status,
                record_undo=(dialog.result_mode != "apply")):
            return
        if dialog.result_mode == "apply":
            self.apply_changes()

    # pins and undo

    def _auto_sort_key(self):
        try:
            return self._folder_key() or ""
        except Exception:
            return ""

    def _auto_sort_state(self):
        state = getattr(self, "auto_sort_state", None)
        if not isinstance(state, dict):
            state = {}
            self.auto_sort_state = state
        state.setdefault("pins", {})
        state.setdefault("rules", [])
        state.setdefault("show_unchanged", False)
        state.setdefault("last", {})
        state.setdefault("pending", {})
        state.setdefault("after_install", False)
        return state

    # stable names and P order for learned rules, accent state and snapshots

    def _sort_special_id(self):
        if self.mode == "recomp":
            return None
        return getattr(self.emulator, "special_cheats_folder_name", None)

    def _sort_clean_id(self, mod_id):
        if self.mode == "recomp":
            return mod_id
        strip = getattr(self.emulator, "strip_prefix", None)
        return strip(mod_id) if callable(strip) else mod_id

    def _sort_mod_ids(self):
        special = self._sort_special_id()
        return [mod_id for mod_id in self._sort_screen_ids()
                if not special or mod_id != special]

    def _sort_p_order(self, ids=None):
        if ids is None:
            ids = self._sort_mod_ids()
        result = list(ids)
        if not self._conflict_later_wins():
            result.reverse()
        return result

    def _auto_sort_user_rules(self, key=None):
        key = self._auto_sort_key() if key is None else key
        state = self._auto_sort_state()
        stored = state.get("rules")
        rows = []
        if isinstance(stored, dict):
            for source in (stored.get("*"), stored.get(key)):
                if isinstance(source, list):
                    rows.extend(row for row in source
                                if isinstance(row, dict))
        elif isinstance(stored, list):
            rows.extend(row for row in stored if isinstance(row, dict))
        return rows

    def _auto_sort_last_map(self):
        state = self._auto_sort_state()
        last = state.get("last")
        if not isinstance(last, dict):
            last = {}
            state["last"] = last
        return last

    def _auto_sort_pending_map(self):
        state = self._auto_sort_state()
        pending = state.get("pending")
        if not isinstance(pending, dict):
            pending = {}
            state["pending"] = pending
        return pending

    def _auto_sort_last(self, key=None):
        key = self._auto_sort_key() if key is None else key
        if not key:
            return None
        row = self._auto_sort_last_map().get(key)
        return row if isinstance(row, dict) else None

    def _auto_sort_pending(self, key=None):
        key = self._auto_sort_key() if key is None else key
        if not key:
            return False
        return bool(self._auto_sort_pending_map().get(key))

    def _mark_auto_sort_pending(self, pending=True, *, save=False):
        key = self._auto_sort_key()
        if not key:
            return
        state = self._auto_sort_pending_map()
        if pending:
            state[key] = True
        else:
            state.pop(key, None)
        if save:
            saver = getattr(self, "save_config", None)
            if callable(saver):
                saver()
        self._update_auto_sort_accent()

    def _auto_sort_after_install_enabled(self):
        return bool(self._auto_sort_state().get("after_install", False))

    def _toggle_auto_sort_after_install(self, checked=None):
        state = self._auto_sort_state()
        current = bool(state.get("after_install", False))
        target = (not current) if checked is None else bool(checked)
        state["after_install"] = target
        saver = getattr(self, "save_config", None)
        if callable(saver):
            saver()
        status = getattr(self, "_status", None)
        if callable(status):
            status(i18n.t("sorter.status.after_install_on" if target
                          else "sorter.status.after_install_off"))

    def _update_auto_sort_accent(self):
        button = getattr(self, "auto_sort_btn", None)
        if button is None:
            return
        pending = self._auto_sort_pending()
        setter = getattr(button, "set_accent", None)
        if callable(setter):
            setter(pending)
        tip_key = ("shell.auto_sort.tooltip_pending" if pending
                   else "shell.auto_sort.tooltip")
        try:
            button.setToolTip(i18n.t(tip_key))
        except Exception:
            pass

    def _store_auto_sort_baseline(self, order, enabled):
        key = self._auto_sort_key()
        if not key:
            return
        state = self._auto_sort_last_map()
        state[key] = {"order": list(order), "enabled": dict(enabled)}
        self._auto_sort_pending_map().pop(key, None)

    def _remember_auto_sort_plan(self, plan):
        raw_ids = [mod_id for mod_id in plan.screen_order
                   if not self._sort_special_id()
                   or mod_id != self._sort_special_id()]
        p_order = raw_ids if getattr(plan, "later_wins", True) \
            else list(reversed(raw_ids))
        order = [self._sort_clean_id(mod_id) for mod_id in p_order]
        enabled = {self._sort_clean_id(mod_id):
                   bool(plan.enabled.get(mod_id, True))
                   for mod_id in raw_ids}
        self._store_auto_sort_baseline(order, enabled)

    def _remember_current_auto_sort_order(self):
        raw_ids = self._sort_mod_ids()
        p_order = self._sort_p_order(raw_ids)
        order = [self._sort_clean_id(mod_id) for mod_id in p_order]
        enabled = {self._sort_clean_id(mod_id):
                   bool(self._is_mod_enabled(mod_id))
                   for mod_id in raw_ids}
        self._store_auto_sort_baseline(order, enabled)
        saver = getattr(self, "save_config", None)
        if callable(saver):
            saver()
        self._update_auto_sort_accent()

    def _after_scan_auto_sort_update(self):
        key = self._auto_sort_key()
        if key:
            last = self._auto_sort_last(key)
            if last and isinstance(last.get("order"), list):
                known = set(last.get("order") or ())
                current = [self._sort_clean_id(mod_id)
                           for mod_id in self._sort_mod_ids()]
                if any(name not in known for name in current):
                    self._mark_auto_sort_pending(True, save=False)
        self._update_auto_sort_accent()
        if getattr(self, "_pending_auto_sort_run", None) == key:
            self._pending_auto_sort_run = None
            if (self._auto_sort_after_install_enabled()
                    and not getattr(self, "_closing", False)):
                QTimer.singleShot(0, self.open_auto_sort)

    def _has_user_rule(self, mod_name, field, target):
        for row in self._auto_sort_user_rules():
            if (str(row.get("mod")) == str(mod_name)
                    and str(row.get(field)) == str(target)):
                return True
        return False

    def _learned_rule_candidates(self, mod_id):
        key = self._auto_sort_key()
        last = self._auto_sort_last(key)
        if not last or not isinstance(last.get("order"), list):
            return []
        base = [str(name) for name in last.get("order") or ()]
        current = [self._sort_clean_id(raw)
                   for raw in self._sort_p_order()]
        mod_name = self._sort_clean_id(mod_id)
        if mod_name not in current or mod_name not in base:
            return []
        base_pos = {name: index for index, name in enumerate(base)}
        index = current.index(mod_name)
        candidates = []
        if index > 0:
            prev_name = current[index - 1]
            if (prev_name in base_pos
                    and base_pos[mod_name] < base_pos[prev_name]):
                candidates.append(("after", prev_name))
        if index + 1 < len(current):
            next_name = current[index + 1]
            if (next_name in base_pos
                    and base_pos[mod_name] > base_pos[next_name]):
                candidates.append(("before", next_name))
        return [(field, target) for field, target in candidates
                if not self._has_user_rule(mod_name, field, target)]

    def _add_learned_rule(self, mod_id, field, target):
        if field not in ("after", "before"):
            return False
        key = self._auto_sort_key()
        if not key:
            return False
        mod_name = self._sort_clean_id(mod_id)
        target_name = str(target)
        state = self._auto_sort_state()
        stored = state.get("rules")
        if isinstance(stored, list):
            converted = {}
            if stored:
                converted["*"] = [dict(row) for row in stored
                                  if isinstance(row, dict)]
            state["rules"] = converted
            stored = converted
        elif not isinstance(stored, dict):
            stored = {}
            state["rules"] = stored
        rows = stored.get(key)
        if not isinstance(rows, list):
            rows = []
            stored[key] = rows
        if not self._has_user_rule(mod_name, field, target_name):
            rows.append({"mod": mod_name, field: target_name})
        self._invalidate_auto_sort_undo()
        saver = getattr(self, "save_config", None)
        if callable(saver):
            saver()
        status = getattr(self, "_status", None)
        if callable(status):
            status(i18n.t("sorter.status.learned"))
        return True

    def _auto_sort_pins(self, key=None):
        key = self._auto_sort_key() if key is None else key
        if not key:
            return []
        state = self._auto_sort_state()
        pins = state.get("pins")
        if not isinstance(pins, dict):
            pins = {}
            state["pins"] = pins
        values = pins.get(key)
        return list(values) if isinstance(values, list) else []

    def _is_mod_pinned(self, mod_id):
        return mod_id in self._auto_sort_pins()

    def _set_mod_pinned(self, mod_id, pinned):
        key = self._auto_sort_key()
        if not key:
            return
        state = self._auto_sort_state()
        pins = state.get("pins")
        if not isinstance(pins, dict):
            pins = {}
            state["pins"] = pins
        raw = pins.get(key)
        current = [item for item in raw if item != mod_id] \
            if isinstance(raw, list) else []
        if pinned:
            current.append(mod_id)
        if current:
            pins[key] = current
        else:
            pins.pop(key, None)
        self._invalidate_auto_sort_undo()
        save = getattr(self, "save_config", None)
        if callable(save):
            save()
        status = getattr(self, "_status", None)
        if callable(status):
            status(i18n.t("sorter.status.pinned" if pinned
                          else "sorter.status.unpinned", mod=mod_id))

    def _toggle_pin(self, mod_id):
        self._set_mod_pinned(mod_id, not self._is_mod_pinned(mod_id))

    def _invalidate_auto_sort_undo(self):
        if getattr(self, "_auto_sort_undo", None) is None:
            return
        self._auto_sort_undo = None

    def _can_undo_auto_sort(self):
        return getattr(self, "_auto_sort_undo", None) is not None

    def _capture_undo(self, key, screen_ids, folder_state, enabled):
        return {
            "folder_key": key,
            "screen_ids": list(screen_ids),
            "folder_state": copy.deepcopy(folder_state),
            "enabled": dict(enabled),
        }

    def _undo_auto_sort(self):
        undo = getattr(self, "_auto_sort_undo", None)
        container = self._reorder_container()
        key = self._folder_key()
        status = getattr(self, "_status", None)
        if undo is None or container is None or undo.get("folder_key") != key:
            self._auto_sort_undo = None
            if callable(status):
                status(i18n.t("sorter.status.no_undo"))
            return False
        old_ids = list(undo.get("screen_ids") or [])
        current_ids = container.order_ids()
        if set(old_ids) != set(current_ids):
            self._auto_sort_undo = None
            if callable(status):
                status(i18n.t("sorter.status.no_undo"))
            return False
        old_state = copy.deepcopy(undo.get("folder_state") or
                                  mod_folders.new_state())
        old_enabled = dict(undo.get("enabled") or {})
        self._auto_sort_undo = None
        self._sort_plan_active = True
        try:
            for mod_id, on in old_enabled.items():
                if mod_id in old_ids and self._is_mod_enabled(mod_id) != bool(on):
                    self._set_mod_enabled(mod_id, bool(on), emit=False)
            if key:
                self.mod_folders[key] = old_state
                self.save_config()
            if old_state.get("folders"):
                self._render_folder_tree(container, old_ids)
            else:
                container.reorder_to(old_ids)
            if container.order_ids() != old_ids:
                raise RuntimeError("undo order did not settle")
            self._after_order_change(i18n.t("sorter.status.undone"))
        except Exception:
            if callable(getattr(dialogs, "error", None)):
                dialogs.error(self, i18n.t("sorter.title"),
                              i18n.t("sorter.error.apply"))
            return False
        finally:
            self._sort_plan_active = False
        if callable(getattr(self, "_remember_current_auto_sort_order", None)):
            self._remember_current_auto_sort_order()
        updater = getattr(self, "_update_auto_sort_enabled", None)
        if callable(updater):
            updater()
        return True

    def _apply_sort_plan(self, plan, status_text=None, record_undo=False):
        container = self._reorder_container()
        if container is None:
            return False
        key = self._folder_key()
        old_state = copy.deepcopy(self._folder_state())
        old_sort_state = copy.deepcopy(getattr(self, "auto_sort_state", None))
        old_ids = container.order_ids()
        old_enabled = {mod_id: self._is_mod_enabled(mod_id)
                       for mod_id in old_ids}
        undo = (self._capture_undo(key, old_ids, old_state, old_enabled)
                if record_undo else None)
        self._invalidate_auto_sort_undo()
        wanted = [mod_id for mod_id in plan.screen_order if mod_id in old_ids]
        wanted += [mod_id for mod_id in old_ids if mod_id not in set(wanted)]
        new_state = copy.deepcopy(plan.folder_state)
        if new_state.get("folders"):
            projected = mod_folders.project_flat_order(new_state, wanted)
            if projected is None:
                dialogs.error(self, i18n.t("sorter.title"),
                              i18n.t("sorter.error.projection"))
                return False
        self._sort_plan_active = True
        try:
            for mod_id, on in plan.enabled.items():
                if mod_id in old_enabled and old_enabled[mod_id] != bool(on):
                    self._set_mod_enabled(mod_id, bool(on), emit=False)
            if key:
                self._remember_auto_sort_plan(plan)
                self.mod_folders[key] = new_state
                self.save_config()
            if new_state.get("folders"):
                self._render_folder_tree(container, wanted)
            else:
                container.reorder_to(wanted)
            if container.order_ids() != wanted:
                raise RuntimeError("order did not settle")
        except Exception:
            if old_sort_state is not None:
                self.auto_sort_state = old_sort_state
            if key:
                self.mod_folders[key] = old_state
                self.save_config()
            for mod_id, on in old_enabled.items():
                if self._is_mod_enabled(mod_id) != on:
                    self._set_mod_enabled(mod_id, on, emit=False)
            try:
                self._render_folder_tree(container, old_ids)
            except Exception:
                pass
            dialogs.error(self, i18n.t("sorter.title"),
                          i18n.t("sorter.error.apply"))
            return False
        finally:
            self._sort_plan_active = False
        self._auto_sort_undo = undo
        self._sort_plan_active = True
        try:
            self._after_order_change(
                status_text or i18n.t("sorter.status.applied",
                                      moves=len(plan.moves),
                                      folders=len(plan.folders)))
        finally:
            self._sort_plan_active = False
        self._update_auto_sort_enabled()
        return True
