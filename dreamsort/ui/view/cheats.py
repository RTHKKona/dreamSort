# view cheats mixin: cheat import and previews

import os
import re
from ...storage import atomic_write_text
from ...workers import PY7ZR_SUPPORT
from ...redact import redact_path
from ... import i18n
from .. import dialogs


class ViewCheatsMixin:
    # cheats
    def _parse_cheat_blocks(self, text):
        blocks = {}
        current = None
        buffer = []
        for line in str(text).splitlines():
            match = re.match(r"^\[([^\]]+)\]", line.strip())
            if match:
                if current is not None:
                    blocks[current] = "\n".join(buffer).strip()
                current = match.group(1).strip()
                buffer = [line]
            elif current is not None:
                buffer.append(line)
        if current is not None:
            blocks[current] = "\n".join(buffer).strip()
        return blocks

    def _merge_cheat_blocks(self, text, source_label, raw_mod_name, build_id=None):
        if not self.emulator.mods_path:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.select_mods_folder"))
            return
        blocks = self._parse_cheat_blocks(text)
        if not blocks:
            dialogs.error(self, i18n.t("error.title.cheats"),
                          i18n.t("error.msg.no_cheat_blocks", source=source_label))
            return
        if self.mode == "eden":
            self._write_eden_cheat_folders(blocks, source_label)
            return
        # ryujinx wants one build-id file
        target_dir = os.path.join(self.emulator.mods_path, "cheats")
        try:
            os.makedirs(target_dir, exist_ok=True)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.cheats"),
                          i18n.t("error.msg.cheats_create_failed", error=exc))
            return

        build_id = build_id or self.emulator.preferred_cheat_build_id()
        path = os.path.join(target_dir, build_id + ".txt")
        text = ""
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as handle:
                    text = handle.read()
            except Exception as exc:
                dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.cheats_read_failed", path=redact_path(path), error=redact_path(str(exc))))
                return

        written = 0
        for name, code in blocks.items():
            body = (code if code.lstrip().startswith("[")
                    else "[%s]\n%s" % (name, code)).strip("\r\n") + "\n"
            sections = self.emulator.cheat_sections(text)
            match = next((section for section in sections
                          if section[0] == name), None)
            if match:
                tail = text[match[2]:]
                text = (text[:match[1]] + body
                        + ("\n" if tail and not tail.startswith("\n") else "")
                        + tail)
            else:
                if text and not text.endswith("\n\n"):
                    text += "\n" if text.endswith("\n") else "\n\n"
                text += body
            written += 1
        try:
            atomic_write_text(path, text)
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.cheats_write_failed", path=redact_path(path), error=redact_path(str(exc))))
            return
        self._status("Merged %d cheat entr%s into %s."
                     % (written, "y" if written == 1 else "ies",
                        os.path.join("cheats", build_id + ".txt")))
        self.run_scan()

    def import_cheat_popup(self):
        if self.mode == "recomp":
            if not self.recomp.root_path:
                dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.select_recomp_folder"))
                return
            name, body = dialogs.ImportCheatDialog.ask(self)
            if body is None:
                return
            self._save_recomp_cheat_pack(
                name or "Imported Cheat", body, "the paste box")
            return
        if not self.emulator.mods_path:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.select_mods_folder"))
            return
        name, body = dialogs.ImportCheatDialog.ask(self)
        if body is None:
            return
        if name and not re.match(r"^\[", body):
            body = "[%s]\n%s" % (name, body)
        folder = self.emulator.special_cheats_folder_name or "cheats"
        self._merge_cheat_blocks(body, "the paste box", folder)

    def import_cheat_file(self, path):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                body = handle.read()
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.cheats_read_failed", path=redact_path(path), error=redact_path(str(exc))))
            return
        folder = self.emulator.special_cheats_folder_name or "cheats"
        stem = os.path.splitext(os.path.basename(path))[0].upper()
        known = stem if self.emulator.CHEAT_ID_RE.match(stem) else None
        self._merge_cheat_blocks(body, os.path.basename(path), folder, known)

    def _install_eden_cheat_txt(self, path):
        # eden wants one folder per cheat
        if not self.emulator.mods_path:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.select_eden_folder"))
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                body = handle.read()
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.cheats_read_failed", path=redact_path(path), error=redact_path(str(exc))))
            return
        blocks = self._parse_cheat_blocks(body)
        if not blocks:
            dialogs.error(self, i18n.t("error.title.cheats"),
                          i18n.t("error.msg.no_cheat_blocks", source=os.path.basename(path)))
            return
        self._write_eden_cheat_folders(blocks, os.path.basename(path),
                                      self._eden_build_id_from_name(
                                          os.path.basename(path)))

    @staticmethod
    def _eden_build_id_from_name(filename):
        # keep a build-id pack name
        stem = os.path.splitext(filename)[0]
        if re.fullmatch(r"[0-9A-Fa-f]{16}", stem):
            return stem.upper()
        if re.fullmatch(r"[0-9A-Fa-f]{32}", stem):
            return stem[:16].upper()
        return ""

    def _write_eden_cheat_folders(self, blocks, source_label, build_id=""):
        build_id = build_id or self.emulator.CHEAT_BUILD_ID
        written = 0
        for name, code in blocks.items():
            safe = re.sub(r'[<>:"/\\|?*]', "_", name).strip() or "Cheat"
            folder = os.path.join(self.emulator.mods_path, safe,
                                  self.emulator.CHEATS_FOLDER)
            path = os.path.join(folder, build_id + ".txt")
            if os.path.exists(path):
                if not dialogs.confirm(
                        self, "Cheat Exists",
                        "Cheat '%s' already exists.\n\nOverwrite it?" % safe):
                    continue
            try:
                os.makedirs(folder, exist_ok=True)
                atomic_write_text(path, code + "\n")
                written += 1
            except Exception as exc:
                dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.cheat_write_failed", name=safe, error=redact_path(str(exc))))
                return
        self._status("Imported %d cheat%s from %s into Eden cheat folders."
                     % (written, "" if written == 1 else "s", source_label))
        self.run_scan()

    def _install_recomp_cheat_txt(self, path):
        if not self.recomp.root_path:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.select_recomp_folder"))
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                content = handle.read()
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.cheats_read_failed", path=redact_path(path), error=redact_path(str(exc))))
            return
        name = os.path.basename(path)
        if name.lower() == "_off.txt":
            dialogs.info(self, "Cheats",
                         "'_off.txt' is the recomp's own per-cheat off list, "
                         "not a cheat pack.\n\nTick the cheats here and Apply "
                         "to add or drop a file's '_' prefix.")
            return
        if name.startswith("_"):
            name = name[1:]
        self._save_recomp_cheat_pack(name, content, name)

    def _recomp_cheat_problems(self, text):
        # what the recomp loader actually accepts
        problems = []
        blocks = self._parse_cheat_blocks(text)
        if not blocks:
            return ["No '[Cheat Name]' block found."]
        for title, body in blocks.items():
            codes = [line.strip() for line in body.splitlines()[1:]
                     if line.strip() and not line.strip().startswith(("#", "//"))]
            if not any(re.match(r"^[0-9A-Fa-f]{8}\s+[0-9A-Fa-f]{8}", line)
                       for line in codes):
                problems.append("'%s' has no 8-hex code words." % title)
        return problems[:3]

    def _save_recomp_cheat_pack(self, name, text, source, refresh=True):
        # one .txt per pack, enabled (no '_' prefix)
        if not self.recomp.root_path:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.select_recomp_folder"))
            return
        problems = self._recomp_cheat_problems(text)
        if problems:
            dialogs.error(self, i18n.t("error.title.cheats"),
                          i18n.t("error.msg.cheat_not_readable", source=source, problems="\n".join(problems)))
            return
        stem = os.path.splitext(str(name or "").strip())[0].lstrip("_")
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", stem).strip(" .")
        filename = (stem or "Imported Cheat") + ".txt"
        target = os.path.join(self.recomp.cheats_path, filename)
        if os.path.exists(target) and not dialogs.confirm(
                self, "Cheat Exists",
                "'%s' already exists.\n\nOverwrite it?" % filename):
            return
        try:
            os.makedirs(self.recomp.cheats_path, exist_ok=True)
            atomic_write_text(target, text.rstrip("\r\n") + "\n")
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.cheats"), i18n.t("error.msg.cheat_write_failed", name=filename, error=redact_path(str(exc))))
            return
        self._status("Cheat '%s' installed. Refreshing..." % filename)
        if refresh:
            self.run_scan()

    def _recomp_cheat_archive_pack(self, path):
        # a zip/7z that holds only .txt cheats at its top level
        ext = os.path.splitext(path)[1].lower()
        if ext not in (".zip", ".7z"):
            return None
        try:
            if ext == ".zip":
                import zipfile
                with zipfile.ZipFile(path) as archive:
                    names = [n for n in archive.namelist() if not n.endswith("/")]
                if not self._looks_like_cheat_names(names):
                    return None
                with zipfile.ZipFile(path) as archive:
                    texts = {n: archive.read(n).decode("utf-8", "replace")
                             for n in names}
            else:
                if not PY7ZR_SUPPORT:
                    return None
                import py7zr
                import shutil
                import tempfile
                with py7zr.SevenZipFile(path) as archive:
                    names = [n for n in archive.getnames() if not n.endswith("/")]
                if not self._looks_like_cheat_names(names):
                    return None
                # py7zr 1.x has no in-memory read, so unpack somewhere safe
                work = tempfile.mkdtemp(prefix="dreamsort-cheats-")
                try:
                    with py7zr.SevenZipFile(path) as archive:
                        archive.extractall(path=work)
                    texts = {}
                    for name in names:
                        target = os.path.join(work, name)
                        if not os.path.isfile(target):
                            continue
                        with open(target, "r", encoding="utf-8",
                                  errors="replace") as handle:
                            texts[name] = handle.read()
                finally:
                    shutil.rmtree(work, ignore_errors=True)
        except Exception:
            return None
        if not texts:
            return None
        if not any(self._parse_cheat_blocks(text) for text in texts.values()):
            return None
        return texts

    def _looks_like_cheat_names(self, names):
        # flat .txt only, and no name that could escape the temp folder
        if not names:
            return False
        for name in names:
            if not name or name in (".", ".."):
                return False
            if any(char in name for char in '\\/:*?"<>|'):
                return False
            if not name.lower().endswith(".txt"):
                return False
        return True

    def clear_all_cheats(self):
        if self.mode == "eden":
            if not self.eden_cheat_rows:
                self._status("No cheats loaded.")
                return
            if not dialogs.confirm(self, "Disable All",
                                   "Disable every cheat?\n\n"
                                   "Click 'Apply Changes' to save."):
                return
            for row in self.eden_cheat_rows.values():
                row.checkbox.setChecked(False)
            self._status("All cheats disabled. Click 'Apply Changes' to save.")
            return
        if self.mode == "recomp":
            if not self.recomp.cheats:
                self._status("No cheats loaded.")
                return
            if not dialogs.confirm(self, "Disable All",
                                   "Disable every cheat?\n\n"
                                   "Click 'Apply Changes' to save."):
                return
            for row in self.cheat_rows.values():
                row.checkbox.setChecked(False)
            self._status("All cheats disabled. Click 'Apply Changes' to save.")
            return
        if not self.cheat_files_model:
            self._status("No cheat files loaded.")
            return
        if not dialogs.confirm(self, "Disable All",
                               "Disable all cheat entries?\n\nClears pending "
                               "selections. You must click 'Apply Changes' "
                               "to save."):
            return
        self._load_cheat_model()
        for states in self.pending_cheat_selections.values():
            for key in states:
                states[key] = False
        if self.current_details_mod in self.emulator.cheat_only_mods:
            self.show_details(self.current_details_mod)
        self._status("All cheats cleared. Click 'Apply Changes' to save.")

    def _load_cheat_model(self, keep_states=False):
        # re-read the model, ticks beside it
        self.cheat_files_model = self.emulator.discover_cheat_files()
        enabled = self.emulator.cheat_enabled_keys()
        self._enabled_cheat_names = enabled
        old = self.pending_cheat_selections if keep_states else {}
        pending = {}
        for entry in self.cheat_files_model:
            previous = old.get(entry["path"], {})
            states = {}
            for item in entry["entries"]:
                states[item["key"]] = previous.get(item["key"],
                                                   item["key"] in enabled)
            if states:
                pending[entry["path"]] = states
        self.pending_cheat_selections = pending

    def _initialize_pending_cheats(self):
        if self.mode == "eden":
            # eden: the scan is the truth
            self.pending_cheat_selections = {}
            self._enabled_cheat_names = set()
            self.eden_cheat_states = self.emulator.cheat_states()
            return
        self._load_cheat_model()

    def preview_enabled_cheats_popup(self):
        if self.mode == "eden":
            states = self.eden_cheat_states or self.emulator.cheat_states()
            if not states:
                dialogs.info(self, "No Cheats", "No cheats installed.")
                return
            lines = ["%s  %s" % ("on " if on else "off", name)
                     for name, on in sorted(states.items())]
            dialogs.CheatCodeDialog.view(
                self, "Eden cheats",
                "\n".join(lines) + "\n\nBits are moved into disabled_cheats/"
                " as you untick them, then applied.")
            return
        if not self.emulator.mods_path:
            dialogs.info(self, "No Cheats", "No mods folder selected.")
            return
        path = self.emulator.cheat_enabled_path()
        if not os.path.isfile(path):
            dialogs.info(self, "No enabled.txt",
                         "enabled.txt has not been written yet.\n\n"
                         "Tick cheats, then click Apply Changes.")
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                content = handle.read()
        except Exception as exc:
            dialogs.error(self, i18n.t("error.title.read_failed"), str(exc))
            return
        dialogs.CheatCodeDialog.view(self, "enabled.txt", content or "(empty)")
