# preset category folders and their load-priority order

import json
import os
import sys

from . import mod_folders

# first to last in the load order; on Recomp/Eden a file in a later mod wins
PRESET_FOLDERS = (
    ("frameworks", "Frameworks/Libraries"),
    ("ui", "UI"),
    ("qol", "QoL"),
    ("gameplay", "Gameplay"),
    ("quests", "Quests"),
    ("weapons", "Weapons"),
    ("monsters", "Monsters"),
    ("follower", "Follower"),
    ("textures", "Textures"),
    ("skins", "Skins"),
    ("joke", "Joke/Funny"),
    ("music", "Music"),
    ("bugfixes", "Bugfixes"),
)

# GameBanana leaf categories that belong to a different game and never classify
BLOCKED_CATEGORIES = {"mhxx-recomp": "MHXX", "mhxxrecomp": "MHXX"}
PRESET_NAMES = dict(PRESET_FOLDERS)

# nested presets: key -> parent preset key
PRESET_PARENTS = {
    "quests": "gameplay",
    "weapons": "gameplay",
    "monsters": "gameplay",
}


def _flat_keys():
    # top-level presets first to last, each followed by its nested presets
    keys = []
    for key, _name in PRESET_FOLDERS:
        if key in PRESET_PARENTS:
            continue
        keys.append(key)
        keys.extend(child for child, _child_name in PRESET_FOLDERS
                    if PRESET_PARENTS.get(child) == key)
    return tuple(keys)


FLAT_PRESET_KEYS = _flat_keys()

# masterlist data drives known mods and fixed in-folder order at import
def _masterlist_file():
    base = getattr(sys, "_MEIPASS", "")
    if base:
        candidate = os.path.join(base, "dreamsort", "sorter", "masterlist.json")
        if os.path.isfile(candidate):
            return candidate
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "sorter", "masterlist.json")


def _read_masterlist_mods():
    try:
        with open(_masterlist_file(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict) and isinstance(data.get("mods"), list):
            return [row for row in data["mods"] if isinstance(row, dict)]
    except (OSError, ValueError):
        pass
    return []


_MASTERLIST_MODS = _read_masterlist_mods()
_MEMBER_ORDER = {}
for _entry in _MASTERLIST_MODS:
    if "priority" not in _entry or not _entry.get("category"):
        continue
    _groups = _MEMBER_ORDER.setdefault(_entry["category"], {})
    _groups.setdefault(_entry.get("priority", 0), []).append(tuple(
        name for name in _entry.get("names") or () if name))
MEMBER_ORDER = {}
for _key, _groups in _MEMBER_ORDER.items():
    _rows = []
    for _priority in sorted(_groups):
        _tokens = []
        _seen = set()
        for _raw_names in _groups[_priority]:
            _norm_names = []
            for _raw in _raw_names:
                _token = "".join(
                    ch for ch in str(_raw or "").casefold() if ch.isalnum())
                if _token and _token not in _norm_names:
                    _norm_names.append(_token)
            if not _norm_names:
                continue
            # keep short aliases; numbered sdk names keep their page spelling
            if len(_norm_names) > 1 and not _norm_names[0][:1].isdigit():
                _selected = _norm_names[1:]
            else:
                _selected = _norm_names
            for _token in _selected:
                if _token not in _seen:
                    _seen.add(_token)
                    _tokens.append(_token)
        if _tokens:
            _rows.append(tuple(_tokens))
    MEMBER_ORDER[_key] = tuple(_rows)

# default names from older versions, upgraded in place
LEGACY_NAMES = {
    "frameworks": ("Frameworks",),
}

# unclaimed user folders that already represent a preset category
ADOPT_ALIASES = {
    "frameworks": ("Libraries",),
}

# GameBanana MHGU category -> preset key; parents act as fallbacks
CATEGORY_FOLDERS = {
    # Content
    "content": "gameplay",
    "custom map": "quests",
    "custom maps": "quests",
    "follower": "follower",
    "followers": "follower",
    "palico": "follower",
    "palicoes": "follower",
    "monster": "monsters",
    "monsters": "monsters",
    "quest": "quests",
    "quests": "quests",
    # Equipment
    "armour": "skins",
    "armours": "skins",
    "equipment": "weapons",
    "item": "qol",
    "items": "qol",
    "weapon": "weapons",
    "weapons": "weapons",
    # Gameplay
    "bugfix": "bugfixes",
    "bugfixes": "bugfixes",
    "fps": "qol",
    "mechanic": "gameplay",
    "mechanics": "gameplay",
    "quality of life": "qol",
    "gameplay": "gameplay",
    # Interface
    "localization": "ui",
    "ui": "ui",
    "interface": "ui",
    # Technical
    "compatibility patch": "bugfixes",
    "compatibility patches": "bugfixes",
    "libraries": "frameworks",
    "library": "frameworks",
    "technical": "frameworks",
    # Visuals
    "efx": "textures",
    "model": "textures",
    "models": "textures",
    "overhauls": "textures",
    "skin": "skins",
    "skins": "skins",
    "texture": "textures",
    "textures": "textures",
    "visuals": "textures",
    "joke": "joke",
    "jokes": "joke",
    "funny": "joke",
    "joke/funny": "joke",
    # roots and retired names
    "music": "music",
    "other/misc": "qol",
    "overhaul": "textures",
    "plugins": "qol",
    "recomp-plugins": "qol",
    "recomp-module": "gameplay",
    "gameplay tweaks": "gameplay",
    "models & textures": "textures",
    "music & audio": "music",
    "weapon models": "weapons",
    "misc": "qol",
    "save editors": "qol",
    "utilities": "qol",
    "recomp plugins": "qol",
}

# aliases too generic to match inside other names
EXACT_ALIASES = {"forge"}

# generated from masterlist.json: (gb id, preset key, page name, extra aliases)
_PRESET_KEYS = {key for key, _name in PRESET_FOLDERS}
KNOWN_MODS = tuple(
    (str(entry.get("gb_id") or ""), entry.get("category"),
     (entry.get("names") or [""])[0],
     tuple((entry.get("names") or [""])[1:]))
    for entry in _MASTERLIST_MODS
    if entry.get("category") in _PRESET_KEYS
    and entry.get("names")
)


def normalize(text):
    # lowercase letters and digits only, so folder and file punctuation stops mattering
    return "".join(ch for ch in str(text or "").casefold() if ch.isalnum())


def normalize_category(value):
    # manifest category: preset key or display name -> preset key
    token = normalize(value)
    if not token:
        return None
    for key, name in PRESET_FOLDERS:
        if token in (normalize(key), normalize(name)):
            return key
    return None


def _category_tokens(token):
    # tolerate singular/plural category names
    yield token
    if token.endswith("ies") and len(token) > 3:
        yield token[:-3] + "y"
    elif token.endswith(("ches", "shes", "xes", "zes", "sses")):
        yield token[:-2]
    elif token.endswith("s") and not token.endswith("ss"):
        yield token[:-1]
    else:
        yield token + "s"


def category_from_gamebanana(category, super_category=""):
    for raw in (category, super_category):
        token = normalize(raw)
        if not token:
            continue
        for candidate in _category_tokens(token):
            for name, key in CATEGORY_FOLDERS.items():
                if normalize(name) == candidate:
                    return key
    return None


def _index_known():
    by_gb = {}
    aliases = []
    seen = set()
    for mod_id, key, name, extra in KNOWN_MODS:
        if mod_id:
            by_gb[mod_id] = key
        for alias in (name,) + tuple(extra or ()):
            token = normalize(alias)
            if not token or token in seen:
                continue
            seen.add(token)
            aliases.append((token, key))
    return by_gb, tuple(aliases)


_BY_GB_ID, _ALIASES = _index_known()


def _member_tokens():
    table = {}
    for key, groups in MEMBER_ORDER.items():
        tokens = []
        for rank, group in enumerate(groups):
            tokens.extend((normalize(alias), rank) for alias in group)
        table[key] = tuple(tokens)
    return table


_MEMBER_TOKENS = _member_tokens()


def category_blocked(identity):
    # blocked GameBanana categories never classify or auto-slot
    for raw in ((identity or {}).get("gb_category"),
                (identity or {}).get("gb_super_category")):
        token = normalize(raw)
        if token in BLOCKED_CATEGORIES:
            return BLOCKED_CATEGORIES[token]
    return None


def classify_fallback(identity):
    # manifest/GameBanana classification without the known-mod table
    if category_blocked(identity):
        return None
    category = normalize_category((identity or {}).get("category"))
    if category:
        return category
    return category_from_gamebanana(
        (identity or {}).get("gb_category"),
        (identity or {}).get("gb_super_category"))


def classify(identity):
    # identity: category, gb_mod_id, gb_category, gb_super_category and names
    if category_blocked(identity):
        return None
    gb_id = str((identity or {}).get("gb_mod_id") or "")
    if gb_id in _BY_GB_ID:
        return _BY_GB_ID[gb_id]
    names = [normalize(name) for name in (identity or {}).get("names") or ()
             if name]
    names = [name for name in names if name]
    for token, key in _ALIASES:
        if any(name == token for name in names):
            return key
    for token, key in sorted(_ALIASES, key=lambda item: -len(item[0])):
        if len(token) < 5 or token in EXACT_ALIASES:
            continue
        if any(token in name for name in names):
            return key
    category = normalize_category((identity or {}).get("category"))
    if category:
        return category
    return category_from_gamebanana(
        (identity or {}).get("gb_category"),
        (identity or {}).get("gb_super_category"))


def member_rank(key, identity):
    # fixed place for a known mod inside its block; None keeps the list order
    tokens = _MEMBER_TOKENS.get(key)
    if not tokens:
        return None
    names = [normalize(name) for name in (identity or {}).get("names") or ()
             if name]
    names = [name for name in names if name]
    for token, rank in tokens:
        if any(name == token for name in names):
            return rank
    for token, rank in tokens:
        if len(token) < 5 or token in EXACT_ALIASES:
            continue
        if any(token in name for name in names):
            return rank
    return None


def ensure_preset(state):
    # adopt matching folders, create the rest; nested presets sit under parent
    claimed = {}
    for folder in state["folders"]:
        key = folder.get("preset")
        if key in PRESET_NAMES and key not in claimed:
            claimed[key] = folder
        elif key:
            folder.pop("preset", None)
            folder.pop("slot", None)
    for slot, (key, name) in enumerate(PRESET_FOLDERS):
        legacy = {old.casefold() for old in LEGACY_NAMES.get(key, ())}
        aliases = {old.casefold() for old in ADOPT_ALIASES.get(key, ())}
        folder = claimed.get(key)
        if folder is not None and folder["name"].strip().casefold() in legacy:
            folder["name"] = name
        if folder is None:
            wanted = aliases | legacy | {name.casefold()}
            claimed_ids = {item["id"] for item in claimed.values()}
            folder = next(
                (item for item in state["folders"]
                 if item["id"] not in claimed_ids and not item.get("preset")
                 and item["name"].strip().casefold() in wanted),
                None)
            if folder is not None and folder["name"].strip().casefold() in (
                    legacy | aliases):
                folder["name"] = name
        if folder is None:
            folder_id = mod_folders.create_folder(state, name, None)
            folder = mod_folders.find_folder(state, folder_id)
        folder["preset"] = key
        folder["slot"] = slot
        claimed[key] = folder
    for key, folder in claimed.items():
        parent_key = PRESET_PARENTS.get(key)
        folder["parent"] = (claimed[parent_key]["id"]
                            if parent_key in claimed else None)
    return {key: folder["id"] for key, folder in claimed.items()}


def order_preset_blocks(state, flat_ids, rank_fn=None):
    # sort existing preset folder blocks by priority; loose mods load last
    folder_ids = ensure_preset(state)
    by_id = {folder["id"]: folder for folder in state["folders"]}

    def mod_key(mod_id):
        folder_id = state["assign"].get(mod_id)
        seen = set()
        while folder_id and folder_id not in seen:
            seen.add(folder_id)
            folder = by_id.get(folder_id)
            if folder is None:
                return None
            key = folder.get("preset")
            if key in PRESET_NAMES:
                return key
            folder_id = folder.get("parent")
        return None

    blocks = {key: [] for key, _name in PRESET_FOLDERS}
    outside = []
    for mod_id in flat_ids:
        key = mod_key(mod_id)
        if key is None:
            outside.append(mod_id)
        else:
            blocks[key].append(mod_id)
    if rank_fn is not None:
        for key, _name in PRESET_FOLDERS:
            if key not in MEMBER_ORDER:
                continue
            order = [(rank_fn(mod_id, key), index, mod_id)
                     for index, mod_id in enumerate(blocks[key])]
            order.sort(key=lambda item: (item[0] is None,
                                         item[0] or 0, item[1]))
            blocks[key] = [mod_id for _rank, _index, mod_id in order]
    new_ids = []
    for key in FLAT_PRESET_KEYS:
        new_ids.extend(blocks[key])
    new_ids.extend(outside)
    return new_ids


def standard_flat_order(state, flat_ids, later_wins=True):
    # canonical preset blocks preserving current order inside each block
    ensure_preset(state)
    for folder in state["folders"]:
        folder.pop("anchor", None)
    by_id = {folder["id"]: folder for folder in state["folders"]}

    def mod_key(mod_id):
        folder_id = state["assign"].get(mod_id)
        seen = set()
        while folder_id and folder_id not in seen and folder_id in by_id:
            seen.add(folder_id)
            folder = by_id[folder_id]
            key = folder.get("preset")
            if key in PRESET_NAMES:
                return key
            folder_id = folder.get("parent")
        return None

    blocks = {key: [] for key, _name in PRESET_FOLDERS}
    outside = []
    for mod_id in flat_ids:
        key = mod_key(mod_id)
        if key is None:
            outside.append(mod_id)
        else:
            blocks[key].append(mod_id)
    if later_wins:
        result = []
        for key in FLAT_PRESET_KEYS:
            result.extend(blocks[key])
        result.extend(outside)
        return result
    # Ryujinx screen is reverse(P) at every container level
    top = [key for key, _name in PRESET_FOLDERS
           if not PRESET_PARENTS.get(key)]
    result = list(outside)
    for key in reversed(top):
        children = [child for child in FLAT_PRESET_KEYS
                    if PRESET_PARENTS.get(child) == key]
        for child in reversed(children):
            result.extend(blocks[child])
        result.extend(blocks[key])
    return result


def apply_preset(state, flat_ids, classify_fn, rank_fn=None, prune_custom=True):
    # fold classified mods into preset blocks; unknown mods stay in back
    folder_ids = ensure_preset(state)
    for folder in state["folders"]:
        folder.pop("anchor", None)
    assign = state["assign"]
    subtrees = {key: mod_folders.subtree_folder_ids(state, folder_id)
                for key, folder_id in folder_ids.items()}
    kept = {}
    for folder in state["folders"]:
        if folder.get("preset"):
            continue
        kept[folder["id"]] = len(
            mod_folders.subtree_mod_ids(state, flat_ids, folder["id"]))
    blocks = {key: [] for key, _name in PRESET_FOLDERS}
    outside = []
    for mod_id in flat_ids:
        key = classify_fn(mod_id)
        if key is not None:
            assign[mod_id] = folder_ids[key]
            blocks[key].append(mod_id)
            continue
        current = assign.get(mod_id)
        inside = next((preset_key for preset_key, ids in subtrees.items()
                       if current in ids), None)
        if inside is not None:
            blocks[inside].append(mod_id)
        else:
            outside.append(mod_id)
    if rank_fn is not None:
        for key, _name in PRESET_FOLDERS:
            order = [(rank_fn(mod_id, key), index, mod_id)
                     for index, mod_id in enumerate(blocks[key])]
            order.sort(key=lambda item: (item[0] is None,
                                         item[0] or 0, item[1]))
            blocks[key] = [mod_id for _rank, _index, mod_id in order]
    removed = 0
    if prune_custom:
        for folder_id, before in kept.items():
            if before and not mod_folders.subtree_mod_ids(state, flat_ids,
                                                         folder_id):
                mod_folders.delete_folder(state, folder_id)
                removed += 1
    new_ids = []
    for key in FLAT_PRESET_KEYS:
        new_ids.extend(blocks[key])
    new_ids.extend(outside)
    summary = {
        "placed": sum(len(block) for block in blocks.values()),
        "unclassified": len(outside),
        "counts": {key: len(blocks[key]) for key, _name in PRESET_FOLDERS},
        "removed_folders": removed,
    }
    return new_ids, summary