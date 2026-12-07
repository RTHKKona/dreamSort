# rule sources: built-in seeds, manifests, user overrides

from dataclasses import replace

from .manifest import split_targets
from .model import ModRules, clean_folder


def _groups_from_options(manifest):
    options = manifest.get("options") or {}
    groups = {}
    for option, data in options.items():
        if isinstance(data, dict) and data.get("group"):
            node = "%s#%s" % (manifest["id"], option)
            groups.setdefault(str(data["group"]), []).append(node)
    return tuple(tuple(members) for members in groups.values())


# what each content family ships with, so mods that require it are not blocked
# CFW Switch and the emulators run the game's own trees, so they share "game"
TARGETS = {"ryujinx": "game", "eden": "game", "recomp": "recomp"}
PARTIAL_ARC_SUPPORT = "arcbarber/partial-arc-support"
BUILTIN_PROVIDES = {"recomp": ("forge", "partial-arc-support")}


def target_for_mode(mode):
    return TARGETS.get(str(mode or "").strip().lower())


def is_builtin(ref, mode):
    # "fexty12573/forge" and a bare "forge" both name the same thing
    tail = str(ref).strip().casefold().rsplit("/", 1)[-1]
    return tail in BUILTIN_PROVIDES.get(target_for_mode(mode), ())


def requirement(entry):
    # (constraint, targets); empty targets means every content family
    if isinstance(entry, dict):
        constraint = str(entry.get("version")
                         or entry.get("constraint") or "*").strip() or "*"
        targets = entry.get("targets") or entry.get("platforms") or ()
        if isinstance(targets, str):
            targets = targets.split(",")
        return constraint, tuple(str(t).strip().lower() for t in targets
                                 if str(t).strip())
    constraint, targets = split_targets(entry)
    return constraint or "*", targets


def applies(targets, mode):
    # an unknown mode keeps the requirement: a visible warning beats hiding one
    target = target_for_mode(mode)
    return not targets or target is None or target in targets


def _requirements(entries, mode):
    out = {}
    for ref, entry in (entries or {}).items():
        constraint, targets = requirement(entry)
        if applies(targets, mode) and not is_builtin(ref, mode):
            out[ref] = constraint
    return out


def rules_from_manifest(manifest, mode=None):
    if not manifest or not manifest.get("id"):
        return None
    return ModRules(
        mod_id=manifest["id"],
        version=manifest.get("version"),
        requires=_requirements(manifest.get("requires"), mode),
        conflicts=_requirements(manifest.get("conflicts"), mode),
        load_after=tuple(manifest.get("load_after") or ()),
        load_before=tuple(manifest.get("load_before") or ()),
        groups=_groups_from_options(manifest),
        name=manifest.get("name") or "",
        authors=tuple(manifest.get("authors") or ()),
        description=manifest.get("description") or "",
        page_url=manifest.get("page_url") or "",
        options=manifest.get("options") or {},
    )


def with_partial_arc(rules):
    # a trimmed mod needs the plugin wherever the game's own loader runs
    requires = dict(rules.requires)
    requires.setdefault(PARTIAL_ARC_SUPPORT, "*")
    return replace(rules, requires=requires)


# built-in library seed, replaces the old hardcoded list
SEED_RULES = {
    "katlib": ModRules(mod_id="katlib", name="KatLib"),
}


def merge_overrides(rules, overrides):
    # user config wins over manifests and seeds, malformed entries skipped
    merged = dict(rules)
    for mod_id, patch in (overrides or {}).items():
        if not isinstance(patch, dict):
            continue
        base = merged.get(mod_id) or ModRules(mod_id=str(mod_id))
        requires = dict(base.requires)
        extra = patch.get("requires")
        if isinstance(extra, dict):
            # local overrides are target-agnostic, so only the version survives
            for ref, entry in extra.items():
                requires[str(ref).strip()] = requirement(entry)[0]
        conflicts = dict(base.conflicts)
        extra = patch.get("conflicts")
        if isinstance(extra, dict):
            for ref, entry in extra.items():
                conflicts[str(ref).strip()] = requirement(entry)[0]
        merged[str(mod_id)] = replace(base, requires=requires,
                                      conflicts=conflicts)
    return merged


def aliases_from_items(items):
    # folder name and gb record id -> canonical node
    aliases = {}
    for item in items:
        mod_id = item.get("mod_id")
        record = item.get("record") or {}
        folder = clean_folder(item.get("folder_name") or mod_id or "")
        if folder:
            aliases[folder] = mod_id
        gb_id = record.get("gb_mod_id")
        if gb_id:
            aliases[str(gb_id)] = mod_id
    return aliases


def load_overrides(config):
    rules = config.get("rules") if isinstance(config, dict) else None
    return rules if isinstance(rules, dict) else {}
