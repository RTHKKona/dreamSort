# view details mixin: emulator details, shared detail rows

import os
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QLabel, QPushButton, QSizePolicy
from ...gamebanana.links import read_record
from ...rules.versions import satisfies
from ..conflict_groups import ConflictRow, plan_conflicts
from ...helpers.files import format_size, open_in_file_explorer
from ..details_panel import (
    ACTION, ChipCell, ClickLabel, ConflictGroupCell, LocationRow, SheetRow,
    middle_ellipsis, page_links, wrap_path_text
)
from ...constants import Colors
from ...redact import redact_path
from ..mod_row import CheckMark
from ...rules import sniffer as rules_sniffer, store as rules_store
from .common import dep_mark, dep_note
from ... import i18n, mod_presets
from .. import dialogs, scale as ui_scale


class ViewDetailsMixin:
    # details (ryujinx)
    def show_details(self, mod_id):
        if self.current_state == "working":
            return
        if self.mode == "recomp":
            self._show_recomp_details(mod_id)
            return
        self.current_details_mod = mod_id
        if mod_id == self.emulator.special_cheats_folder_name:
            self._show_enabled_cheats_preview()
        elif mod_id in self.emulator.cheat_only_mods:
            self._show_cheat_manager(mod_id)
        else:
            self._show_conflict_details(mod_id)

    def _display_name(self, mod_id, fallback):
        # manifest name wins, folder name is the fallback
        raw = self._load_manifest_raw(mod_id) or {}
        return (raw.get("name") or "").strip() or fallback

    def _show_conflict_details(self, mod_name):
        self.current_details_mod = mod_name
        self.details.clear()
        clean = self.emulator.strip_prefix(mod_name)
        display = self._display_name(mod_name, clean)
        raw = self._load_manifest_raw(mod_name) or {}
        rule = self._load_mod_rules(mod_name)
        version = (raw.get("version") or "") if raw else (
            rule.version if rule is not None else "")
        version = str(version or "").strip()
        badge = self._version_pill(version)
        mod_id = rule.mod_id if rule is not None else ""
        path = self._mod_folder(mod_name)
        if not path:
            path = os.path.join(self.emulator.mods_path, mod_name)
        page = (raw.get("page_url") or "") if raw else ""
        if rule is not None:
            page = page or rule.page_url
        record = read_record(path) if path else None
        page = page or ((record or {}).get("page_url") or "")
        github = (raw.get("github_url") or "") if raw else ""
        if rule is not None:
            github = github or getattr(rule, "github_url", "")
        description = (raw.get("description") or "") if raw else ""
        if rule is not None:
            description = description or rule.description

        self.details.sheet()
        self.details.sheet_header(
            display, version=badge, enabled=self._is_mod_enabled(mod_name),
            on_toggle=lambda: self._details_toggle_mod(mod_name),
            menu=[("Check update", lambda: self._check_update(mod_name)),
                  ("Copy path", lambda: self._copy_mod_path(path)),
                  None,
                  ("Uninstall", lambda: self._delete_mod(mod_name))])
        self.details.sheet_byline(page_links((page, github)))
        if mod_id:
            self.details.sheet_text(mod_id, mono=True, colour=Colors.TEXT_MUTED)
        if description:
            self.details.sheet_text(description, top=8, wrap=True)

        requires_rows, conflict_rows, _counts = self._rule_status_rows(rule, raw)
        self.details.sheet_group("Dependencies")
        self.details.sheet_fields(
            self._manifest_option_fields(raw, rule)
            + self._order_fields(mod_name, rule)
            + self._dep_fields("Requires", requires_rows, "None")
            + self._conflict_fields(conflict_rows, mod_name))

        stats = (getattr(self.emulator, "mod_stats", None) or {}).get(mod_name)
        if stats is None:
            stats = self._dir_stats(path)
        file_count, size = stats
        full_path = redact_path(path)
        self.details.sheet_group("Installed")
        self.details.sheet_fields([
            ("Location", LocationRow(
                middle_ellipsis(full_path, 44), tooltip=full_path,
                on_copy=lambda: self._copy_mod_path(path),
                on_open=lambda: open_in_file_explorer(path)), {}),
            ("Files", SheetRow("%d file%s" % (
                file_count, "" if file_count == 1 else "s"), controls=[
                    ClickLabel("View list",
                              lambda: self._show_mod_files(mod_name, display),
                              None, color=Colors.NO_CONFLICT_TEXT,
                              underline=False)]), {}),
            ("Size", format_size(size, zero="0.0 B"), {}),
        ])

        conflicts = self._live_conflicts(mod_name)
        if conflicts:
            self.details.sheet_group("%d conflicting file%s" % (
                len(conflicts), "" if len(conflicts) == 1 else "s"))
            for rel_path in sorted(conflicts)[:40]:
                rivals = conflicts[rel_path]
                win_btn = QPushButton("Make mine win")
                ui_scale.set_fixed(win_btn, h=ACTION)
                # move above or below the rival
                move = (self._move_mod_below if self._conflict_later_wins()
                        else self._move_mod_above)
                win_btn.clicked.connect(
                    lambda _checked=False, t=rivals[0]: move(mod_name, t))
                self.details.sheet_block(SheetRow(
                    rel_path, mono=True, controls=[
                        self.details.sheet_tag("vs " + ", ".join(rivals)[:60]),
                        win_btn]))
            if len(conflicts) > 40:
                self.details.sheet_text("(%d more not shown)" % (
                    len(conflicts) - 40), colour=Colors.TEXT_MUTED)
        else:
            self.details.sheet_group("Conflicting Files")
            shared = (getattr(self.emulator, "conflicts", {}) or {}).get(
                mod_name) or {}
            self.details.sheet_text(
                ("%d shared file%s overlap%s only with mods that are "
                 "switched off." % (len(shared), "" if len(shared) == 1 else "s",
                                    "s" if len(shared) == 1 else ""))
                if shared else "None detected.",
                colour=Colors.TEXT_MUTED, wrap=True)

        files = [entry for entry in self.cheat_files_model
                 if entry["owner"] == mod_name]
        if files:
            count = sum(len(entry["entries"]) for entry in files)
            self.details.sheet_group("Cheat entries (%d)" % count)
            self._cheat_group_rows(files, show_file_label=len(files) > 1,
                                   sheet=True)
            self.details.sheet_text(
                "Ryujinx loads these from this mod's cheats/ folder even "
                "when the mod itself is disabled.",
                top=2, colour=Colors.TEXT_MUTED, wrap=True)

    def _manifest_option_fields(self, raw, rule):
        # v4 metadata: declared preset bucket and supported content targets
        fields = []
        category = str((raw or {}).get("category")
                       or (rule.category if rule is not None else "") or "")
        if category:
            fields.append(("Category",
                           mod_presets.PRESET_NAMES.get(category, category), {}))
        targets = tuple((raw or {}).get("targets")
                        or (rule.targets if rule is not None else ()) or ())
        if targets:
            text = ", ".join(targets)
            target = rules_store.target_for_mode(self.mode)
            if target and not rules_store.applies(targets, self.mode):
                fields.append(("Targets", text + " (not this mode)",
                               {"color": Colors.DRAG_HIGHLIGHT}))
            else:
                fields.append(("Targets", text, {}))
        return fields

    def _order_fields(self, mod_name, rule):
        # the gutter number, then the rule's own ordering
        rows = []
        position = self._load_numbers().get(mod_name)
        if position:
            rows.append(("Position", "#%d of %d" % (
                position, len(self._load_numbers())), {"tooltip": (
                    "Larger load numbers win conflicts."
                    if self._conflict_later_wins()
                    else "Smaller load numbers win conflicts.")}))
        rows.append(("Load order", self._load_order_text(rule), {}))
        return rows

    def _details_toggle_mod(self, mod_name):
        enabled = self._is_mod_enabled(mod_name)
        if self._rows_for(mod_name):
            self._set_mod_enabled(mod_name, not enabled)
        else:
            self.mod_enabled[mod_name] = not enabled
            self._after_order_change("'%s' %s." % (
                mod_name, "enabled" if not enabled else "disabled"))
        self._show_conflict_details(mod_name)

    def _copy_mod_path(self, path):
        QGuiApplication.clipboard().setText(str(path))
        self._status("Copied the mod path.")

    def _show_mod_files(self, mod_name, display):
        files = sorted(getattr(self.emulator, "mod_files", {}).get(
            mod_name, set()) or set())
        if not files:
            dialogs.info(self, "Files",
                         "No game files were found for this mod.")
            return
        shown = files[:400]
        body = "\n".join(shown)
        if len(files) > len(shown):
            body += "\n... %d more" % (len(files) - len(shown))
        dialogs.CheatCodeDialog.view(
            self, "Files in %s (%d)" % (display, len(files)), body)

    def _friendly_name(self, rule, fallback):
        return (rule.name if rule is not None and rule.name else "") or fallback

    @staticmethod
    def _extra_constraint(constraint, have):
        # a satisfied constraint is only worth showing when it says something
        # the installed version does not already
        body = str(constraint or "").strip()
        for op in (">=", "<=", "==", "!=", ">", "<"):
            if body.startswith(op):
                body = body[len(op):].strip()
                break
        if body in ("", "*") or body == str(have):
            return ""
        return str(constraint).strip()

    def _rule_status_rows(self, rule, raw=None):
        counts = {"requires": 0, "issues": 0, "conflicts": 0, "active": 0}
        if rule is None:
            return [], [], counts
        _installed, enabled, rules, aliases, folders = self._rules_snapshot()
        requires_rows, conflict_rows = [], []
        for ref, constraint in (rule.requires or {}).items():
            canonical = aliases.get(ref, ref)
            dep = rules.get(canonical)
            folder = folders.get(canonical)
            name = self._friendly_name(dep, canonical)
            counts["requires"] += 1
            need = "any version" if constraint in ("", "*") else constraint
            if folder is None:
                counts["issues"] += 1
                requires_rows.append((name, "not installed \u2715",
                                      Colors.CONFLICT, canonical))
            elif canonical not in enabled:
                counts["issues"] += 1
                requires_rows.append((name, "installed, disabled \u26a0",
                                      Colors.DRAG_HIGHLIGHT, canonical))
            else:
                ok, warn = satisfies(dep.version if dep else None,
                                     constraint)
                have = (dep.version if dep else "") or "unknown"
                if ok:
                    shown = self._extra_constraint(constraint, have)
                    requires_rows.append(
                        (name, "%s \u2713%s" % (have, " " + shown if shown else ""),
                         Colors.RESOLVED_CONFLICT, canonical))
                else:
                    counts["issues"] += 1
                    requires_rows.append(
                        (name, "%s %s needs %s"
                         % (have, "\u26a0" if warn else "\u2715", need),
                         Colors.DRAG_HIGHLIGHT if warn else Colors.CONFLICT,
                         canonical))
        conflict_by = {}
        conflict_order = []
        for ref, constraint in (rule.conflicts or {}).items():
            canonical = aliases.get(ref, ref)
            if canonical == rule.mod_id:
                continue
            dep = rules.get(canonical)
            folder = folders.get(canonical)
            name = self._friendly_name(dep, canonical)
            active = False
            if folder is None:
                text, colour = "not installed \u2713", Colors.RESOLVED_CONFLICT
            elif canonical not in enabled:
                text, colour = "disabled \u2713", Colors.RESOLVED_CONFLICT
            else:
                match, _warn = satisfies(dep.version if dep else None, constraint)
                if match:
                    active = True
                    text, colour = "active \u2715", Colors.CONFLICT
                else:
                    have = dep.version if dep else ""
                    text = ("%s \u2713 outside range" % have if have
                            else "outside range \u2713")
                    colour = Colors.RESOLVED_CONFLICT
            row = ConflictRow(
                name=name, text=text, colour=colour,
                ident="" if name == canonical else canonical,
                active=active, ref=canonical)
            if canonical not in conflict_by:
                conflict_by[canonical] = row
                conflict_order.append(canonical)
            elif active and not conflict_by[canonical].active:
                conflict_by[canonical] = row
        conflict_rows = [conflict_by[key] for key in conflict_order]
        counts["conflicts"] = len(conflict_rows)
        counts["active"] = sum(1 for row in conflict_rows if row.active)

        if raw:
            # Forge is filtered out of the rules on Recomp, so say why it is
            # not listed as a missing dependency
            target = rules_store.target_for_mode(self.mode)
            for _finding in rules_sniffer.audit(raw.get("requires"), target):
                if _finding["kind"] != rules_sniffer.PROVIDED:
                    continue
                counts["requires"] += 1
                requires_rows.append(("Forge", "provided by the Recomp \u2713",
                                      Colors.RESOLVED_CONFLICT, ""))

        def _dedupe(rows):
            # only show the id when it differs from the display name
            return [(name, text, color, "" if name == ident else ident)
                    for name, text, color, ident in rows]

        return _dedupe(requires_rows), conflict_rows, counts

    def _rule_names(self, refs, rules, aliases, enabled, folders):
        names = []
        for ref in refs:
            canonical = aliases.get(ref, ref)
            name = self._friendly_name(rules.get(canonical), canonical)
            if canonical in folders and canonical not in enabled:
                name += " (disabled)"
            names.append(name)
        return ", ".join(names) or "any"

    def _show_enabled_cheats_preview(self):
        folder = self.emulator.special_cheats_folder_name
        self.details.clear()
        self.details.heading("Ryujinx Cheats: %s" % self.emulator.strip_prefix(folder))
        path = self.emulator.cheat_enabled_path()
        content = ""
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as handle:
                    content = handle.read()
            except Exception as exc:
                content = "Could not read enabled.txt:\n%s" % redact_path(str(exc))
        else:
            content = "(enabled.txt has not been written yet)"
        self.details.label("Applied cheat list", bold=True)
        self.details.code_area(content or "(empty)", height=260)
        files = [entry for entry in self.cheat_files_model
                 if entry["owner"] == ""]
        if files:
            self.details.label("Cheat entries in this folder (%d file%s)"
                               % (len(files), "" if len(files) == 1 else "s"),
                               bold=True)
            self._cheat_group_rows(files, show_file_label=len(files) > 1)
        self.details.hint("Location: %s" % wrap_path_text(redact_path(path)))

    def _show_cheat_manager(self, mod_name):
        self.current_details_mod = mod_name
        self.details.clear()
        clean = self.emulator.strip_prefix(mod_name)
        self.details.heading("Cheat Mod: %s" % clean)
        files = [entry for entry in self.cheat_files_model
                 if entry["owner"] == mod_name]
        if not files:
            self.details.hint("No cheat file (.txt named after a 16-digit "
                              "build id) inside this mod.")
            return
        self.details.label("Tick the cheat entries you want in enabled.txt:",
                           bold=True)
        self._cheat_group_rows(files)
        self.details.hint("Ryujinx switches cheats on per entry: enabled.txt "
                          "gets one \"<build id>-<name Cheat>\" line per ticked "
                          "entry.")

    def _cheat_group_rows(self, files, *, show_file_label=True, sheet=False):
        # one group per cheat file; the sheet form uses SheetRow lines
        for entry in files:
            if show_file_label:
                if sheet:
                    self.details.sheet_text(entry["rel"], top=4, mono=True,
                                            colour=Colors.TEXT_MUTED)
                else:
                    self.details.label(entry["rel"], bold=True, mono=True)
            for item in entry["entries"]:
                check = CheckMark(None, size=16)
                states = self.pending_cheat_selections.get(entry["path"], {})
                check.setChecked(bool(states.get(item["key"], False)))
                check.toggled.connect(
                    lambda checked, p=entry["path"], k=item["key"]:
                    self._on_cheat_toggled(p, k, checked))
                view_btn = QPushButton("View Code")
                view_btn.clicked.connect(
                    lambda _checked=False, p=entry["path"], i=item["index"]:
                    self._show_cheat_code(p, i))
                edit_btn = QPushButton("Edit")
                edit_btn.clicked.connect(
                    lambda _checked=False, p=entry["path"], i=item["index"]:
                    self._edit_cheat_code(p, i))
                if sheet:
                    ui_scale.set_fixed(view_btn, h=ACTION)
                    ui_scale.set_fixed(edit_btn, h=ACTION)
                    self.details.sheet_block(SheetRow(
                        item["title"], lead=check,
                        controls=[view_btn, edit_btn]), top=4)
                    continue
                holder, box = self.details.row()
                box.addWidget(check, 0)
                label = QLabel(item["title"], holder)
                label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
                label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
                box.addWidget(label, 1)
                ui_scale.set_fixed(view_btn, w=100)
                box.addWidget(view_btn, 0)
                ui_scale.set_fixed(edit_btn, w=70)
                box.addWidget(edit_btn, 0)

    def _on_cheat_toggled(self, path, key, checked):
        # keep both panels in step
        for stored, states in self.pending_cheat_selections.items():
            if key in states:
                states[key] = bool(checked)
        self.pending_cheat_selections.setdefault(path, {})[key] = bool(checked)
        name = key.split("-", 1)[-1]
        self._mark_unapplied("%s %s. Click 'Apply Changes' to save."
                             % (name, "enabled" if checked else "disabled"))

    def _cheat_section(self, path, index):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.read_failed"), str(exc))
            return None
        sections = self.emulator.cheat_sections(text)
        if not 0 <= index < len(sections):
            dialogs.warn(self, i18n.t("error.title.not_found"),
                         i18n.t("error.msg.cheat_entry_rescan"))
            return None
        title, start, end = sections[index][0], sections[index][1], sections[index][2]
        return title, text[start:end].rstrip() + "\n"

    def _show_cheat_code(self, path, index):
        section = self._cheat_section(path, index)
        if section is None:
            return
        dialogs.CheatCodeDialog.view(self, section[0], section[1])

    def _edit_cheat_code(self, path, index):
        section = self._cheat_section(path, index)
        if section is None:
            return
        title, body = section
        edited = dialogs.CheatCodeDialog.edit(self, title, body)
        if edited is None or edited == body:
            return
        try:
            self.emulator.update_cheat_section(path, index, edited)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.write_failed"), str(exc))
            return
        # re-read after a rename
        self._load_cheat_model(keep_states=True)
        self.show_details(self.current_details_mod)
        self._status("Saved cheat entry '%s'. Entries re-read from disk." % title)

    def _conflict_fields(self, status_rows, mod_id):
        if not status_rows:
            return [("Conflicts", "None declared", {"placeholder": True})]
        active, families = plan_conflicts(status_rows)
        fields = []
        for row in active:
            mark = dep_mark(row.colour)
            fields.append((
                "Conflicts" if not fields else "",
                ChipCell([("%s %s" % (mark, row.ident or row.name), row.colour)],
                         dep_note(row.text)), {}))
        opened = self._conflict_expanded.get(str(mod_id), set())
        for family in families:
            chips = []
            for row in family.rows:
                mark = dep_mark(row.colour)
                chips.append((
                    "%s %s" % (mark, row.ident or row.name),
                    "%s \u2014 %s" % (row.ref or row.name, row.text),
                    row.colour))
            cell = ConflictGroupCell(
                family.label, len(family.rows), chips,
                expanded=family.key in opened,
                on_toggle=lambda checked, key=family.key:
                self._toggle_conflict_group(mod_id, key, checked))
            fields.append((
                "Conflicts" if not fields else "", cell, {}))
        return fields

    @staticmethod
    def _dep_fields(title, status_rows, empty):
        # rule rows -> one chip line per reference
        if not status_rows:
            return [(title, empty, {"placeholder": True})]
        fields = []
        for index, row in enumerate(status_rows):
            name, text, colour, ident = row
            mark = dep_mark(colour)
            fields.append((title if index == 0 else "",
                           ChipCell([("%s %s" % (mark, ident or name), colour)],
                                    dep_note(text)), {}))
        return fields

    def _load_order_text(self, rule):
        if rule is None or not (rule.load_after or rule.load_before):
            return "No rules"
        _installed, enabled, rules, aliases, folders = self._rules_snapshot()
        parts = []
        if rule.load_after:
            parts.append("loads after " + self._rule_names(
                rule.load_after, rules, aliases, enabled, folders))
        if rule.load_before:
            parts.append("loads before " + self._rule_names(
                rule.load_before, rules, aliases, enabled, folders))
        return "; ".join(parts)
