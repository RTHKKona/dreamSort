# my Barber!

import os
import threading
import traceback
from pathlib import Path

from . import arctool


MODES = (
    {
        "id": "fade",
        "title": "Fade",
        "blurb": "Puts one replacement file into one game .arc and writes it out as a partial-arc mod.",
        "fields": (
            {"key": "arc", "label": "Original game .arc", "kind": "file",
             "required": True, "filter": "MHGU archive (*.arc);;All files (*)"},
            {"key": "file", "label": "Replacement file", "kind": "file",
             "required": True},
            {"key": "out", "label": "Output folder", "kind": "out",
             "required": True,
             "hint": "The mod folder to create; romfs/<path inside romfs> lands inside it."},
        ),
    },
    {
        "id": "clippers",
        "title": "Clippers",
        "blurb": "Packs loose replacement files, a folder or a .zip/.7z archive into partial arcs.",
        "fields": (
            {"key": "game", "label": "Game romfs root", "kind": "dir",
             "required": True},
            {"key": "files", "label": "Replacement files", "kind": "source",
             "required": True,
             "hint": "A folder of loose files or a .zip/.7z archive holding them."},
            {"key": "out", "label": "Output folder", "kind": "out",
             "required": True, "hint": "The mod folder to create."},
            {"key": "arc", "label": "Restrict to arc", "kind": "text",
             "placeholder": "nativeNX/arc/... (leave blank for all arcs)"},
            {"key": "dry_run", "label": "Dry run", "kind": "check"},
        ),
    },
    {
        "id": "trim",
        "title": "Trim",
        "blurb": "Diffs mod trees of full .arc files against the game and keeps only the entries that differ.",
        "fields": (
            {"key": "game", "label": "Game romfs root", "kind": "dir",
             "required": True},
            {"key": "mods", "label": "Mod sources", "kind": "sources",
             "required": True,
             "hint": "Full-arc mod folders or .zip/.7z archives."},
            {"key": "out", "label": "Output folder", "kind": "out",
             "required": True,
             "hint": "One source lands directly here; several sources get a folder each."},
            {"key": "flat", "label": "Flat layout", "kind": "check",
             "hint": "Write partials at romfs/<path> instead of romfs/nativeNX/partial/<name>/<path>."},
            {"key": "dry_run", "label": "Dry run", "kind": "check"},
        ),
    },
    {
        "id": "regrow",
        "title": "Regrow",
        "blurb": "Merges partial arcs back onto the game's originals and writes full .arc files.",
        "fields": (
            {"key": "game", "label": "Game romfs root", "kind": "dir",
             "required": True},
            {"key": "mod", "label": "Partial mod", "kind": "source",
             "required": True,
             "hint": "A folder or .zip/.7z archive holding the partial arcs."},
            {"key": "out", "label": "Output folder", "kind": "out",
             "required": True, "hint": "The full-arc mod folder to create."},
            {"key": "dry_run", "label": "Dry run", "kind": "check"},
        ),
    },
    {
        "id": "comb",
        "title": "Comb",
        "blurb": "Moves an old trimmed mod's partials into the v2 nativeNX/partial/<name>/ layout.",
        "fields": (
            {"key": "game", "label": "Game romfs root", "kind": "dir",
             "required": True},
            {"key": "mods", "label": "Mod sources", "kind": "sources",
             "required": True,
             "hint": "Old trimmed mod folders (re-parted in place) or .zip/.7z archives."},
            {"key": "out", "label": "Output folder", "kind": "out",
             "hint": "Needed for archive sources only; folders are re-parted in place."},
            {"key": "name", "label": "Partial folder name", "kind": "text",
             "placeholder": "each mod's own name"},
            {"key": "copy", "label": "Copy instead of move", "kind": "check"},
            {"key": "dry_run", "label": "Dry run", "kind": "check"},
        ),
    },
)

ARCHIVE_EXTS = (".zip", ".7z")

# serialize hosted runs: the engine's temp folders and 7z probe are shared
_run_lock = threading.Lock()


def mode_spec(mode):
    for spec in MODES:
        if spec["id"] == mode:
            return spec
    return None


def clean_path(value):
    # drop pasted quotes and expand ~ and %VARS%
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    if not text:
        return ""
    return os.path.expandvars(os.path.expanduser(text))


def _is_archive(path):
    return os.path.isfile(path) and os.path.splitext(path)[1].lower() in ARCHIVE_EXTS


def validate(mode, values):
    # {field_key: message} for what stops the run; empty means go
    spec = mode_spec(mode)
    if spec is None:
        return {"mode": "Unknown cut: %s" % mode}
    values = values or {}
    errors = {}
    for field in spec["fields"]:
        key, kind, label = field["key"], field["kind"], field["label"]
        if kind == "check":
            continue
        value = values.get(key)
        if kind == "sources":
            items = [clean_path(item) for item in (value or []) if clean_path(item)]
            if field.get("required") and not items:
                errors[key] = "%s: add at least one source." % label
                continue
            missing = next((item for item in items if not os.path.exists(item)), None)
            if missing:
                errors[key] = "%s: not found: %s" % (label, missing)
            continue
        text = clean_path(value)
        if not text:
            if field.get("required"):
                errors[key] = "%s is required." % label
            continue
        if kind == "file" and not os.path.isfile(text):
            errors[key] = "%s: file not found: %s" % (label, text)
        elif kind == "dir" and not os.path.isdir(text):
            errors[key] = "%s: folder not found: %s" % (label, text)
        elif kind == "source":
            if os.path.isdir(text):
                continue
            if not os.path.isfile(text):
                errors[key] = "%s: not found: %s" % (label, text)
            elif not _is_archive(text):
                errors[key] = "%s: needs a folder or a .zip/.7z archive." % label
        elif kind == "out" and os.path.exists(text) and not os.path.isdir(text):
            errors[key] = "%s: not a folder: %s" % (label, text)
    if not errors and mode == "comb":
        mods = [clean_path(item) for item in (values.get("mods") or []) if clean_path(item)]
        if any(_is_archive(item) for item in mods) and not clean_path(values.get("out")):
            errors["out"] = "Output folder: needed for archive sources."
    return errors


class _LogWriter:
    # line-buffered sys.stdout stand-in for one engine run
    encoding = "utf-8"

    def __init__(self, emit):
        self._emit = emit
        self._pending = ""

    def write(self, text):
        if not text:
            return 0
        self._pending += str(text).replace("\r\n", "\n")
        while "\n" in self._pending:
            line, self._pending = self._pending.split("\n", 1)
            self._emit(line.rstrip("\r"))
        return len(text)

    def flush(self):
        if self._pending:
            line, self._pending = self._pending, ""
            self._emit(line.rstrip("\r"))

    def isatty(self):
        return False

    def writable(self):
        return True

    def readable(self):
        return False

    def writelines(self, lines):
        for line in lines:
            self.write(line)


def run(mode, values, on_line=None):
    # run one cut on the calling thread; returns (exit code, output lines)
    values = dict(values or {})
    lines = []
    lock = threading.Lock()

    def emit(line):
        with lock:
            lines.append(line)
        if on_line is not None:
            try:
                on_line(line)
            except Exception:
                pass

    writer = _LogWriter(emit)
    # one cut at a time; the sink is per-context, never the global streams
    with _run_lock:
        token = arctool._sink.set(writer)
        try:
            code = _dispatch(mode, values)
        except arctool.ArcError as exc:
            emit("error: %s" % exc)
            code = 2
        except Exception as exc:
            traceback.print_exc(file=writer)
            writer.flush()
            emit("error: %s: %s" % (type(exc).__name__, exc))
            code = 2
        finally:
            writer.flush()
            arctool._sink.reset(token)
    return code, lines


def _clean_list(items):
    return [clean_path(item) for item in (items or []) if clean_path(item)]


def _dispatch(mode, values):
    if mode == "fade":
        arc = Path(clean_path(values.get("arc")))
        replacement = Path(clean_path(values.get("file")))
        out_root = Path(clean_path(values.get("out")))
        # the engine defaults to mods/<mod>/romfs/<nesting>; the dialog already
        # picked the mod folder, so hand cmd_inject the exact arc path instead
        target = out_root / "romfs" / arctool._nesting_from_romfs(arc)
        return arctool.cmd_inject(arctool._ns(
            arc=str(arc), file=str(replacement), out=str(target)))
    if mode == "clippers":
        return arctool.cmd_bulk(arctool._ns(
            game=clean_path(values.get("game")),
            files=clean_path(values.get("files")),
            arc=clean_path(values.get("arc")) or None,
            out=clean_path(values.get("out")),
            jobs=int(values.get("jobs") or 0),
            dry_run=bool(values.get("dry_run"))))
    if mode == "trim":
        return arctool.cmd_trim(arctool._ns(
            game=clean_path(values.get("game")),
            mod=_clean_list(values.get("mods")),
            out=clean_path(values.get("out")),
            jobs=int(values.get("jobs") or 0),
            flat=bool(values.get("flat")),
            dry_run=bool(values.get("dry_run"))))
    if mode == "regrow":
        return arctool.cmd_merge(arctool._ns(
            game=clean_path(values.get("game")),
            mod=clean_path(values.get("mod")),
            out=clean_path(values.get("out")),
            jobs=int(values.get("jobs") or 0),
            dry_run=bool(values.get("dry_run"))))
    if mode == "comb":
        return arctool.cmd_comb(arctool._ns(
            game=clean_path(values.get("game")),
            mod=_clean_list(values.get("mods")),
            out=clean_path(values.get("out")) or None,
            name=clean_path(values.get("name")) or None,
            copy=bool(values.get("copy")),
            dry_run=bool(values.get("dry_run"))))
    raise arctool.ArcError("unknown cut: %s" % mode)