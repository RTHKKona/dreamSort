# view recomp details mixin: mod/cheat/plugin panels

import os
import re
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QApplication, QInputDialog, QLabel, QPushButton, QSizePolicy
)
from ...gamebanana.links import read_record
from ...helpers.files import open_in_file_explorer
from ..details_panel import (
    ACTION, LocationRow, SheetRow, middle_ellipsis, page_links
)
from ...constants import Colors
from ..ini_editor import IniEditorDialog, plugin_ini_names, save_dir as plugin_save_dir
from ...storage import atomic_write_text
from ...github import records as github_records
from ...redact import redact_path
from ...rules import store as rules_store
from ... import i18n
from .. import dialogs, scale as ui_scale


class ViewRecompDetailsMixin:
    # details (recomp)
    def _show_recomp_details(self, mod_id):
        self.current_details_mod = mod_id
        if mod_id in self.recomp.mods:
            self._show_recomp_mod_details(mod_id)
        elif mod_id in self.recomp.cheats:
            self._show_recomp_cheat_details(mod_id)
        elif mod_id in self.recomp.modules:
            self._show_recomp_module_details(mod_id)
        else:
            self._show_recomp_file_details(mod_id)

    def _show_recomp_module_details(self, name):
        self.details.clear()
        data = self.recomp.modules.get(name, {})
        binary = data.get("binary")
        folder = data.get("path") or ""
        full_path = redact_path(folder)

        self.details.sheet()
        self.details.sheet_header(
            name, enabled=self.module_enabled.get(name, data.get("enabled")),
            on_toggle=lambda: self._toggle_module(name),
            menu=[("Copy path", lambda: self._copy_mod_path(folder))])
        self.details.sheet_text("Native code that extends the recomp itself, "
                                "not the game.", colour=Colors.TEXT_MUTED,
                                wrap=True)
        self.details.sheet_group("Installed")
        self.details.sheet_fields([
            ("Folder", LocationRow(
                middle_ellipsis(full_path, 44), tooltip=full_path,
                on_copy=lambda: self._copy_mod_path(folder),
                on_open=(lambda: open_in_file_explorer(folder))
                if folder else None), {}),
            ("Binary", os.path.basename(binary) if binary
             else "missing (%s.dll)" % name,
             {"mono": bool(binary), "color": None if binary else Colors.CONFLICT}),
        ])
        if not binary:
            self.details.sheet_banner(
                "No binary in that folder, so the port logs it as missing "
                "and loads nothing.")

    def _toggle_module(self, name):
        # the row's tick carries the state; its signal marks Apply
        row = self.module_rows.get(name)
        if row is None or row.checkbox is None:
            return
        row.checkbox.setChecked(not row.checkbox.isChecked())
        self.show_details(name)

    def _show_recomp_mod_details(self, clean_name):
        self.details.clear()
        data = self.recomp.mods.get(clean_name, {})
        path = self.recomp.get_current_mod_path(clean_name) or ""
        display = self._display_name(clean_name, clean_name)
        raw = self._load_manifest_raw(clean_name)
        rule = self._load_mod_rules(clean_name)
        record = read_record(path) if path else None
        version = str((raw or {}).get("version")
                      or (rule.version if rule is not None else "")
                      or (record or {}).get("version") or "").strip()
        page = str((raw or {}).get("page_url")
                   or (rule.page_url if rule is not None else "")
                   or (record or {}).get("page_url") or "").strip()
        github = str((raw or {}).get("github_url")
                     or (getattr(rule, "github_url", "")
                         if rule is not None else "")
                     or "").strip()
        description = str((raw or {}).get("description")
                          or (rule.description if rule is not None else "")
                          or "").strip()
        enabled = self.mod_enabled.get(clean_name, True)

        # the page a mod came from, gamebanana or a github release
        byline = []
        authors = ", ".join(str(a) for a in ((raw or {}).get("authors") or ()))
        if rule is not None:
            authors = authors or ", ".join(rule.authors)
        if authors:
            byline.append("by " + authors)
        byline.extend(page_links((page, github)))
        source = github_records.source(record)
        if source:
            repo = "%s/%s" % (source["owner"], source["repo"])
            repo_link = "https://github.com/" + repo
            known = {item[1].rstrip("/").casefold()
                     for item in byline if isinstance(item, tuple)}
            if repo_link.casefold() not in known:
                byline.append(("GitHub: " + repo, repo_link))
            if source.get("tag"):
                byline.append("Release: " + source["tag"])

        self.details.sheet()
        self.details.sheet_header(
            display, version=self._version_pill(version), enabled=enabled,
            on_toggle=lambda: self._toggle_recomp_mod(clean_name),
            menu=[("Check update", lambda: self._check_update(clean_name)),
                  ("Copy path", lambda: self._copy_mod_path(path)),
                  None,
                  ("Uninstall", lambda: self._delete_mod(clean_name))])
        self.details.sheet_byline(byline)
        if description:
            self.details.sheet_text(description, top=8, wrap=True)

        requires_rows, conflict_rows, _counts = self._rule_status_rows(rule, raw)
        index_of = self._recomp_order_index()
        order = []
        if clean_name in index_of:
            order.append(("Order", "#%d of %d" % (
                index_of[clean_name] + 1, len(index_of)),
                {"tooltip": "Later mods win a shared .arc entry they "
                            "change differently."}))
        self.details.sheet_group("Dependencies")
        self.details.sheet_fields(
            self._manifest_option_fields(raw, rule)
            + self._dep_fields("Requires", requires_rows, "None")
            + self._conflict_fields(conflict_rows, clean_name)
            + order + [("Load order", self._load_order_text(rule), {})])
        if not data.get("orderable", True):
            self.details.sheet_text(
                "Plugin-only mod. Drag it in the Mods list to set its slot in the load "
                "order; manifest load rules can also move it.",
                top=4, colour=Colors.TEXT_MUTED, wrap=True)

        contents = []
        if data.get("has_romfs"):
            contents.append("romFS")
        if data.get("has_exefs"):
            contents.append("exefs")
        if data.get("has_plugins"):
            contents.append("forge plugin")
        if data.get("has_arc"):
            contents.append(".arc archive")
        self.details.sheet_group("Installed")
        self.details.sheet_fields([
            ("Location", LocationRow(
                middle_ellipsis(redact_path(path), 44), tooltip=redact_path(path),
                on_copy=lambda: self._copy_mod_path(path),
                on_open=lambda: open_in_file_explorer(path)), {}),
            ("Contents", ", ".join(contents) or "unknown", {}),
        ])

        view = self._recomp_conflict_view()
        conflicts = view.get(clean_name, {})
        if conflicts:
            self.details.sheet_group("%d conflicting file%s" % (
                len(conflicts), "" if len(conflicts) == 1 else "s"))
            self.details.sheet_text(
                "Recomp merges a shared .arc entry by entry; a later mod "
                "wins an entry it changes differently. Per-entry clashes "
                "are in grey.", colour=Colors.TEXT_MUTED, wrap=True)
            for rel_path in sorted(conflicts)[:40]:
                cell = conflicts[rel_path]
                rivals = cell["rivals"]
                winner = self._recomp_latest([clean_name] + rivals, index_of)
                state = ("yours is used" if winner == clean_name
                         else "%s is used" % winner)
                win_btn = QPushButton("Make mine win")
                ui_scale.set_fixed(win_btn, h=ACTION)
                win_btn.clicked.connect(
                    lambda _checked=False, m=clean_name, r=list(rivals):
                    self._recomp_make_win(m, r))
                self.details.sheet_block(SheetRow(
                    rel_path, mono=True, controls=[
                        self.details.sheet_tag("vs " + ", ".join(rivals)[:60]),
                        self.details.sheet_tag(
                            state, Colors.RESOLVED_CONFLICT
                            if winner == clean_name else Colors.CONFLICT),
                        win_btn]))
                for key, key_rivals in list(cell["entries"].items())[:8]:
                    if key is None or not key_rivals:
                        continue
                    key_winner = self._recomp_latest(
                        [clean_name] + key_rivals, index_of)
                    self.details.sheet_text(
                        "%s  vs %s  \u2192 %s"
                        % (self._entry_label(key), ", ".join(key_rivals),
                           "yours" if key_winner == clean_name
                           else key_winner + "'s"),
                        mono=True, colour=Colors.TEXT_MUTED)
            if len(conflicts) > 40:
                self.details.sheet_text("(%d more not shown)" % (
                    len(conflicts) - 40), colour=Colors.TEXT_MUTED)
        else:
            self.details.sheet_group("Conflicting Files")
            self.details.sheet_text("No conflicts detected for this mod.",
                                    colour=Colors.TEXT_MUTED)

        mergeable = self.recomp.mergeable_arcs.get(clean_name, {})
        mergeable = {rel: [r for r in rivals if self._recomp_enabled(r)]
                     for rel, rivals in mergeable.items()}
        mergeable = {rel: rivals for rel, rivals in mergeable.items() if rivals}
        if mergeable:
            self.details.sheet_group(
                "%d mergeable .arc file%s (no manual merge needed)"
                % (len(mergeable), "" if len(mergeable) == 1 else "s"))
            for rel_path in sorted(mergeable)[:12]:
                self.details.sheet_block(SheetRow(
                    rel_path, mono=True, controls=[self.details.sheet_tag(
                        "merges with " + ", ".join(mergeable[rel_path]))]))

    def _toggle_recomp_mod(self, mod_id):
        self._recomp_mod_toggled(mod_id, not self.mod_enabled.get(mod_id, True))
        self.show_details(mod_id)

    @staticmethod
    def _entry_label(key):
        if not key:
            return "(whole file)"
        return "%s [type %d]" % (key[0], key[1])

    def _show_recomp_cheat_details(self, clean_name):
        self.details.clear()
        data = self.recomp.cheats.get(clean_name, {})
        raw_name = data.get("raw_name") or clean_name + ".txt"
        path = data.get("path") or os.path.join(
            self.recomp.cheats_path, raw_name)
        enabled = bool(data.get("enabled", True))
        self.details.heading("Cheat: %s" % clean_name)
        rows = [
            ("Folder", redact_path(self.recomp.cheats_path)),
            ("File", raw_name),
            ("State", "Enabled" if enabled
             else "Disabled (file name starts with '_')"),
        ]
        self.details.card(rows, open_path=self.recomp.cheats_path,
                          open_label="Open cheats folder")

        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except Exception as exc:
            self.details.hint("Could not read this cheat: %s"
                              % redact_path(str(exc)))
            return

        entries = [(title, text[start:end])
                   for title, start, end in self._cheat_block_spans(text)]
        if not entries:
            self.details.hint("No [Title] header in this file, so there is no "
                              "entry to list or edit. The recomp reads the hex "
                              "code lines as they are.")
        else:
            self.details.label("Cheat entries (%d)" % len(entries), bold=True)
            for title, block in entries:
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
                    lambda _checked=False, n=clean_name, t=title:
                    self._edit_recomp_cheat_block(n, t))
                box.addWidget(edit_btn, 0)
            self.details.hint("The recomp has no per-entry switch: the whole "
                              "file is on or off, and off means a '_' in front "
                              "of the file name. Tick it in the Cheats section, "
                              "then Apply.")

        self.details.label("Cheat code", bold=True)
        self.details.code_area(text, height=220)
        if enabled:
            self.details.hint("A {Master} block in this file runs before the "
                              "other cheats and stays on in the recomp's own "
                              "settings menu.")

    def _cheat_block_spans(self, text):
        # [Title] starts a block; spans keep the file layout intact
        spans = []
        title = None
        start = 0
        offset = 0
        for line in str(text).splitlines(keepends=True):
            match = re.match(r"^\s*\[([^\]]+)\]", line)
            if match:
                if title is not None:
                    spans.append((title, start, offset))
                title = match.group(1).strip()
                start = offset
            offset += len(line)
        if title is not None:
            spans.append((title, start, len(text)))
        return spans

    def _edit_recomp_cheat_block(self, clean_name, title):
        data = self.recomp.cheats.get(clean_name, {})
        path = data.get("path") or ""
        if not path or not os.path.isfile(path):
            dialogs.warn(self, i18n.t("error.title.not_found"),
                         i18n.t("error.msg.cheat_file_gone"))
            return
        try:
            with open(path, "r", encoding="utf-8",
                      errors="replace") as handle:
                text = handle.read()
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.read_failed"), redact_path(str(exc)))
            return
        target = None
        for span in self._cheat_block_spans(text):
            if span[0] == title:
                target = span
                break
        if target is None:
            dialogs.warn(self, i18n.t("error.title.not_found"),
                         i18n.t("error.msg.cheat_entry_gone"))
            return
        block = text[target[1]:target[2]]
        edited = dialogs.CheatCodeDialog.edit(self, title, block.rstrip("\r\n"))
        if edited is None or edited.strip() == block.strip():
            return
        if not re.match(r"^\s*\[", edited):
            edited = "[%s]\n%s" % (title, edited)
        problems = self._recomp_cheat_problems(edited)
        if problems:
            dialogs.error(self, i18n.t("error.title.cheats"),
                          i18n.t("error.msg.cheat_edit_invalid", problems="\n".join(problems)))
            return
        merged = text[:target[1]] + edited.rstrip("\r\n") + "\n"
        rest = text[target[2]:]
        merged += ("\n" + rest.lstrip("\r\n")) if rest.strip() else ""
        try:
            atomic_write_text(path, merged)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.write_failed"), redact_path(str(exc)))
            return
        self._status("Saved cheat entry '%s'." % title)
        self._show_recomp_cheat_details(clean_name)

    def _show_recomp_file_details(self, key):
        plugin = next((item for item in self.recomp.plugins
                       if (item["mod"], item["rel_path"]) == key), None)
        if plugin is not None:
            self._show_recomp_plugin_details(plugin)
            return
        self.details.clear()
        entry = next((item for item in self.recomp.patches
                      if (item["mod"], item["rel_path"]) == key), None)
        if entry is None:
            self.details.heading("Details unavailable")
            self.details.hint("Re-scan the folder to refresh this entry.")
            return
        self.details.heading("File: %s" % entry["filename"])
        row = self.patch_rows.get(key)
        enabled = (row.checkbox.isChecked()
                   if row is not None and row.checkbox is not None
                   else bool(entry["enabled"]))
        rows = [
            ("Mod", entry["mod"]),
            ("Relative path", entry["rel_path"]),
            ("Location", redact_path(entry["path"])),
            ("State", "Enabled" if enabled else "Disabled"),
        ]
        if entry.get("ignored_by_recomp"):
            rows.append(("Note", "Not loaded by the recomp"))
        self.details.card(rows, open_path=os.path.dirname(entry["path"]))

    def _show_recomp_plugin_details(self, entry):
        # a plugin presents the manifest of the release it came from
        self.details.clear()
        raw = entry.get("manifest") or {}
        name = self._plugin_name(entry)
        enabled = self._plugin_enabled((entry["mod"], entry["rel_path"]), entry)
        location = os.path.dirname(entry["path"])
        full_path = redact_path(location)
        rule = rules_store.rules_from_manifest(raw, self.mode)
        requires_rows, conflict_rows, _counts = self._rule_status_rows(rule, raw)

        mod_folder = self.recomp.get_current_mod_path(entry["mod"]) or ""
        record = read_record(mod_folder) if mod_folder else None
        page = str(raw.get("page_url") or "").strip()
        github = str(raw.get("github_url") or "").strip()
        record_page = str((record or {}).get("page_url") or "")
        byline = []
        authors = ", ".join(str(a) for a in (raw.get("authors") or []))
        if authors:
            byline.append("by " + authors)
        # the install record's page only matters when it differs
        byline.extend(page_links(
            (page, github, record_page if record_page != page else "")))

        self.details.sheet()
        self.details.sheet_header(
            name, version=self._version_pill(str(raw.get("version") or "")),
            enabled=enabled, on_toggle=lambda: self._toggle_plugin(entry),
            menu=[("Check update", lambda: self._check_update(entry["mod"])),
                  ("Copy path", lambda: self._copy_mod_path(location)),
                  ("Edit Plugin INI", lambda: self._open_plugin_ini(entry)),
                  None,
                  ("Uninstall", lambda: self._delete_mod(entry["mod"]))])
        self.details.sheet_byline(byline)
        ident = str(raw.get("id") or "").strip()
        if ident:
            self.details.sheet_text(ident, mono=True, colour=Colors.TEXT_MUTED)
        description = str(raw.get("description") or "").strip()
        if description:
            self.details.sheet_text(description, top=8, wrap=True)

        self.details.sheet_group("Dependencies")
        self.details.sheet_fields(
            self._manifest_option_fields(raw, rule)
            + self._dep_fields("Requires", requires_rows, "None")
            + self._conflict_fields(conflict_rows, str(entry.get("mod") or name))
            + [("Load order", self._load_order_text(rule), {})])

        self.details.sheet_group("Installed")
        self.details.sheet_fields([
            ("Type", "Forge plugin (.nro)", {}),
            ("File", entry["filename"], {"mono": True}),
            ("Location", LocationRow(
                middle_ellipsis(full_path, 44), tooltip=full_path,
                on_copy=lambda: self._copy_mod_path(location),
                on_open=lambda: open_in_file_explorer(location)), {}),
        ])
        if entry.get("ignored_by_recomp"):
            self.details.sheet_banner(
                "Not loaded: the recomp reads .nro files only from "
                "romfs/nativeNX/plugins/")

        # plugin inis live beside the save, not next to the .nro
        ini_folder = plugin_save_dir(self.recomp.root_path)
        matched, _all_names = plugin_ini_names(
            ini_folder, entry["filename"])
        self.details.sheet_group("Plugin config")
        self.details.sheet_fields([
            ("INI file", matched[0] if matched else "(no INI yet)",
             {"mono": bool(matched), "placeholder": not matched}),
            ("Folder", LocationRow(
                middle_ellipsis(redact_path(ini_folder), 44),
                tooltip=redact_path(ini_folder),
                on_copy=lambda: QApplication.clipboard().setText(ini_folder),
                on_open=lambda: open_in_file_explorer(ini_folder)), {}),
        ])

    def _open_plugin_ini(self, entry):
        folder = plugin_save_dir(self.recomp.root_path)
        matched, all_names = plugin_ini_names(folder, entry["filename"])
        names = matched or all_names
        if not names:
            dialogs.warn(
                self, i18n.t("error.title.no_ini"),
                i18n.t("error.msg.no_ini_files", path=redact_path(folder)))
            return
        name = names[0]
        if len(names) > 1:
            chosen, ok = QInputDialog.getItem(
                self, "Choose plugin INI",
                "Which INI do you want to edit?", names, 0, False)
            if not ok:
                return
            name = chosen
        IniEditorDialog(os.path.join(folder, name), self).exec()

    def _plugin_enabled(self, key, entry):
        # the tick is the live state; the scan value is the fallback
        row = self.plugin_rows.get(key)
        if row is not None and row.checkbox is not None:
            return row.checkbox.isChecked()
        return bool(entry.get("enabled"))

    def _toggle_plugin(self, entry):
        # the tick carries the state; its signal marks Apply and redraws
        row = self.plugin_rows.get((entry["mod"], entry["rel_path"]))
        if row is not None and row.checkbox is not None:
            row.checkbox.setChecked(not row.checkbox.isChecked())

    def _toggle_conflict_group(self, mod_id, key, expanded):
        opened = self._conflict_expanded.setdefault(str(mod_id), set())
        if expanded:
            opened.add(key)
        else:
            opened.discard(key)
        QTimer.singleShot(0, self.details.refit)
