# shared view helpers: dependency keys and shared constants

import re
from ...rules.model import clean_folder
from ...constants import Colors
from ... import i18n, update_overview


# dependency names arrive as manifest ids, folder names, or plugin file names
_DEP_SUFFIXES = (".nro", ".arc", ".nsp", ".xci", ".kip", ".elf", ".nso", ".pchtxt")


_DEP_VERSION = re.compile(r"[-_\s]?[\[(]\s*v?\d[\w.\- ]*[\])]\s*$|v\d+(?:\.\d+)?$"
                          r"|[-_\s]\d+(?:\.\d+)+$", re.I)


def dep_key(text):
    # author/name, folder or file name -> one comparison key
    value = str(text or "").strip().lower().replace("\\", "/").rsplit("/", 1)[-1]
    for suffix in _DEP_SUFFIXES:
        if value.endswith(suffix):
            value = value[:-len(suffix)]
            break
    value = clean_folder(value)
    value = _DEP_VERSION.sub("", value)
    return re.sub(r"[^a-z0-9]", "", value)


def dep_note(text):
    # "0.33.0 \u2713" -> "0.33.0 installed"; plain states stay as they are
    body = re.sub(r"\s*[\u2713\u2715\u26a0]", "", text).strip()
    head, _sep, rest = body.partition(" ")
    if not head[:1].isdigit():
        return body
    note = head + " installed"
    if rest and not rest.startswith("needs"):
        rest = "satisfies " + rest
    return note + (" \u00b7 " + rest if rest else "")


FILE_TAG_PRIORITY = {"conflict": 0, "enable_conflict": 1, "override": 2, "safe": 3}


# a dependency chip's mark follows its status colour
def dep_mark(colour):
    if colour == Colors.CONFLICT:
        return "\u2715"
    if colour == Colors.DRAG_HIGHLIGHT:
        return "\u26a0"
    return "\u2713"


ENGINE_MODULE_UPDATE_PREFIX = update_overview.ENGINE_MODULE_PREFIX


def game_running_warning(mode, action):
    # recomp gets its own name; ryujinx and eden stay "emulator"
    if mode == "recomp":
        return (i18n.t("error.title.recomp_running"),
                i18n.t("error.msg.close_recomp_" + action))
    return (i18n.t("error.title.emulator_running"),
            i18n.t("error.msg.close_emulator_" + action))
