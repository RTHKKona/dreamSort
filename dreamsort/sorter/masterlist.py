# curated mod masterlist: loading, matching and effective rule merge

from dataclasses import dataclass, replace
import datetime
import json
import os
import re
import sys


DEFAULT_PATH = os.path.join(os.path.dirname(__file__), "masterlist.json")
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*$")
_CACHE = {}
_MODE_KEYS = ("recomp", "eden", "ryujinx")
_TWEAK_FIELDS = ("category", "priority", "load_after", "load_before",
                 "requires", "conflicts", "patch_for")


def normalize(text):
    return "".join(ch for ch in str(text or "").casefold() if ch.isalnum())


def default_path():
    base = getattr(sys, "_MEIPASS", "")
    if base:
        candidate = os.path.join(base, "dreamsort", "sorter", "masterlist.json")
        if os.path.isfile(candidate):
            return candidate
    local = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "masterlist.json")
    if os.path.isfile(local):
        return local
    return DEFAULT_PATH


def _as_list(value):
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return ()


def _as_refs(value):
    out = []
    for ref in _as_list(value):
        if isinstance(ref, str) and ref.strip():
            out.append(ref.strip())
    return tuple(out)


def _as_relations(value):
    if value is None:
        return {}
    if isinstance(value, dict):
        out = {}
        for ref, constraint in value.items():
            ref = str(ref).strip()
            if not ref:
                continue
            if isinstance(constraint, dict):
                constraint = constraint.get("version") or "*"
            out[ref] = str(constraint if constraint is not None else "*")
        return out
    out = {}
    for ref in _as_refs(value):
        out[ref] = "*"
    return out


@dataclass(frozen=True)
class MasterEntry:
    id: str
    gb_id: str = ""
    names: tuple = ()
    raw_names: tuple = ()
    substrings: tuple = ()
    category: str = ""
    priority: int = 0
    load_after: tuple = ()
    load_before: tuple = ()
    requires: dict = None
    conflicts: dict = None
    patch_for: tuple = ()
    targets: tuple = ()
    note: str = ""
    tweaks: dict = None

    def __getitem__(self, key):
        return getattr(self, key)

    def get(self, key, default=None):
        return getattr(self, key, default)

    def applies_to(self, target):
        if not self.targets or not target:
            return True
        return target in self.targets


class Masterlist:
    def __init__(self, entries=(), schema=1, updated="", errors=(),
                 path=""):
        self.schema = schema
        self.updated = updated
        self.entries = tuple(entries)
        self.mods = self.entries
        self.errors = list(errors)
        self.validation_errors = list(errors)
        self.path = path
        self.by_id = {}
        self.by_gb = {}
        self.by_name = {}
        self.by_substring = {}
        for entry in self.entries:
            self.by_id.setdefault(entry.id, entry)
            if entry.gb_id:
                self.by_gb.setdefault(str(entry.gb_id), entry)
            for name in entry.names:
                self.by_name.setdefault(name, []).append(entry)
            for token in entry.substrings:
                self.by_substring.setdefault(token, []).append(entry)

    def __len__(self):
        return len(self.entries)

    def __iter__(self):
        return iter(self.entries)

    def __getitem__(self, key):
        if key == "entries":
            return self.entries
        if key == "mods":
            return self.entries
        if key == "errors":
            return self.errors
        return getattr(self, key)

    def get(self, ref):
        ref = str(ref or "").strip()
        if ref in self.by_id:
            return self.by_id[ref]
        if ref.startswith("gb:"):
            return self.by_gb.get(ref[3:])
        return self.by_gb.get(ref)

    entry_by_id = get

    def _stage(self, candidates):
        unique = []
        seen = set()
        for entry in candidates:
            if entry.id not in seen:
                seen.add(entry.id)
                unique.append(entry)
        return unique

    def _raw_match(self, identity, canonical=None, target=None):
        identity = identity or {}
        eligible = [entry for entry in self.entries
                    if entry.applies_to(target)]
        gb_id = str(identity.get("gb_mod_id") or "").strip()
        if gb_id:
            hits = self._stage(entry for entry in eligible
                               if entry.gb_id == gb_id)
            if hits:
                return hits
        ids = set()
        if canonical:
            ids.add(str(canonical).strip())
        for key in ("id", "canonical"):
            if identity.get(key):
                ids.add(str(identity.get(key)).strip())
        if ids:
            hits = self._stage(entry for entry in eligible
                               if entry.id in ids)
            if hits:
                return hits
        names = [normalize(name) for name in identity.get("names") or ()
                 if normalize(name)]
        if names:
            hits = self._stage(entry for entry in eligible
                               if any(name in entry.names for name in names))
            if hits:
                return hits
            scored = []
            for entry in eligible:
                best = 0
                for sub in entry.substrings:
                    if any(sub in name for name in names):
                        best = max(best, len(sub))
                if best:
                    scored.append((best, entry))
            if scored:
                longest = max(length for length, _entry in scored)
                return self._stage(entry for length, entry in scored
                                   if length == longest)
        return []

    def lookup(self, identity, canonical=None, target=None, mode=None):
        # returns entry, ambiguous warning, excluded by targets
        hits = self._raw_match(identity, canonical, target)
        if hits:
            if len(hits) == 1:
                return for_mode(hits[0], mode), None, False
            return None, {
                "kind": "masterlist_ambiguous",
                "mod": canonical or "",
                "candidates": [entry.id for entry in hits],
            }, False
        if target:
            excluded = self._raw_match(identity, canonical, None)
            if excluded:
                return None, None, True
        return None, None, False

    def match(self, identity, canonical=None, target=None, aliases=None,
              mode=None):
        entry, warning, _excluded = self.lookup(
            identity, canonical, target, mode=mode)
        return entry, warning


def _validate_entry(entry, index, errors):
    if not isinstance(entry, dict):
        errors.append("mods[%d]: entry must be an object" % index)
        return
    mod_id = entry.get("id")
    if not isinstance(mod_id, str) or not _ID_RE.match(mod_id):
        errors.append("mods[%d]: invalid id %r" % (index, mod_id))
    gb_id = entry.get("gb_id", "")
    if gb_id is None:
        gb_id = ""
    if not isinstance(gb_id, (str, int)) or isinstance(gb_id, bool):
        errors.append("mods[%d]: invalid gb_id" % index)
    names = entry.get("names")
    if not isinstance(names, list) or not names:
        errors.append("mods[%d]: names must be a non-empty list" % index)
    elif any(not isinstance(name, str) or not normalize(name)
             for name in names):
        errors.append("mods[%d]: invalid name" % index)
    substrings = entry.get("substrings", [])
    if substrings is None:
        substrings = []
    if not isinstance(substrings, list) or any(
            not isinstance(sub, str) or not normalize(sub)
            for sub in substrings):
        errors.append("mods[%d]: invalid substrings" % index)
    category = entry.get("category")
    if not isinstance(category, str) or not category.strip():
        errors.append("mods[%d]: missing category" % index)
    else:
        try:
            from .. import mod_presets
            allowed = {key for key, _label in mod_presets.PRESET_FOLDERS}
            allowed |= set(mod_presets.BLOCKED_CATEGORIES.values())
            allowed.add("blocked")
            if category not in allowed:
                errors.append("mods[%d]: unknown category %r"
                              % (index, category))
        except Exception:
            pass
    priority = entry.get("priority", 0)
    if isinstance(priority, bool) or not isinstance(priority, int):
        errors.append("mods[%d]: priority must be an integer" % index)
    targets = entry.get("targets", [])
    if targets is None:
        targets = []
    if not isinstance(targets, list) or any(
            target not in ("game", "recomp") for target in targets):
        errors.append("mods[%d]: invalid targets" % index)
    for field in ("load_after", "load_before", "patch_for"):
        value = entry.get(field, [])
        if value is None:
            value = []
        if not isinstance(value, (list, tuple)) or any(
                not isinstance(ref, str) or not ref.strip() for ref in value):
            errors.append("mods[%d]: invalid %s" % (index, field))
    for field in ("requires", "conflicts"):
        value = entry.get(field, [])
        if value is None:
            continue
        if not isinstance(value, (list, tuple, dict)):
            errors.append("mods[%d]: invalid %s" % (index, field))
        elif isinstance(value, (list, tuple)) and any(
                not isinstance(ref, str) or not ref.strip() for ref in value):
            errors.append("mods[%d]: invalid %s" % (index, field))
        elif isinstance(value, dict) and any(
                not isinstance(ref, str) or not ref.strip()
                for ref in value):
            errors.append("mods[%d]: invalid %s" % (index, field))
    note = entry.get("note", "")
    if note is not None and not isinstance(note, str):
        errors.append("mods[%d]: note must be a string" % index)
    tweaks = entry.get("tweaks", {})
    if tweaks is None:
        tweaks = {}
    if not isinstance(tweaks, dict):
        errors.append("mods[%d]: tweaks must be an object" % index)
    else:
        for mode, override in tweaks.items():
            if mode not in _MODE_KEYS:
                errors.append("mods[%d]: unknown tweak mode %r"
                              % (index, mode))
                continue
            if not isinstance(override, dict):
                errors.append("mods[%d]: tweak %s must be an object"
                              % (index, mode))
                continue
            unknown = [key for key in override if key not in _TWEAK_FIELDS]
            if unknown:
                errors.append("mods[%d]: unknown tweak field(s) for %s: %s"
                              % (index, mode, ", ".join(sorted(unknown))))
                continue
            merged = dict(entry)
            merged.pop("tweaks", None)
            merged.update(override)
            sub = []
            _validate_entry(merged, index, sub)
            for message in sub:
                errors.append("mods[%d] tweak %s: %s"
                              % (index, mode, message))


def validate_data(data):
    errors = []
    if not isinstance(data, dict):
        return ["masterlist must be a JSON object"]
    schema = data.get("schema")
    if isinstance(schema, bool) or not isinstance(schema, int) or schema != 1:
        errors.append("unsupported schema version %r" % (schema,))
    updated = data.get("updated")
    if not isinstance(updated, str):
        errors.append("updated must be an ISO date string")
    else:
        try:
            datetime.date.fromisoformat(updated)
        except ValueError:
            errors.append("updated must be an ISO date string")
    mods = data.get("mods")
    if not isinstance(mods, list):
        errors.append("mods must be a list")
        return errors
    ids = {}
    gb_ids = {}
    tokens = {}
    entry_tokens = {}
    for index, entry in enumerate(mods):
        _validate_entry(entry, index, errors)
        if not isinstance(entry, dict):
            continue
        mod_id = entry.get("id")
        if isinstance(mod_id, str):
            if mod_id in ids:
                errors.append("duplicate id %s" % mod_id)
            else:
                ids[mod_id] = entry
        gb_id = entry.get("gb_id", "")
        gb_id = str(gb_id) if gb_id is not None else ""
        if gb_id:
            if gb_id in gb_ids:
                errors.append("duplicate gb_id %s" % gb_id)
            else:
                gb_ids[gb_id] = entry
        own = []
        for raw in _as_list(entry.get("names")) + _as_list(
                entry.get("substrings")):
            if not isinstance(raw, str):
                continue
            token = normalize(raw)
            if not token:
                continue
            if token not in own:
                own.append(token)
            previous = tokens.get(token)
            if previous is not None and previous != mod_id:
                errors.append("ambiguous match token %r shared by %s and %s"
                              % (token, previous, mod_id))
            else:
                tokens[token] = mod_id
        entry_tokens[mod_id] = (own, [normalize(sub) for sub in
                                     _as_list(entry.get("substrings"))
                                     if normalize(sub)])
    valid_refs = set(ids) | set(gb_ids)
    for entry in mods:
        if not isinstance(entry, dict):
            continue
        sources = [entry]
        tweaks = entry.get("tweaks")
        if isinstance(tweaks, dict):
            sources.extend(override for override in tweaks.values()
                           if isinstance(override, dict))
        for source in sources:
            for field in ("load_after", "load_before", "patch_for",
                          "requires", "conflicts"):
                refs = (_as_refs(source.get(field))
                        if not isinstance(source.get(field), dict)
                        else tuple(source.get(field) or ()))
                for raw in refs:
                    ref = str(raw)
                    if ref.startswith("gb:"):
                        ref = ref[3:]
                    if ref not in valid_refs:
                        errors.append("%s: unknown ref %r"
                                      % (entry.get("id", "?"), raw))
    return errors


def validate(data=None):
    if isinstance(data, Masterlist):
        return list(data.errors)
    if data is None:
        path = default_path()
        data = path
    if isinstance(data, (str, os.PathLike)):
        try:
            with open(data, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as exc:
            return ["could not read masterlist: %s" % exc]
    return validate_data(data)


def clear_cache():
    _CACHE.clear()


def _parse_tweaks(raw):
    tweaks = {}
    if not isinstance(raw, dict):
        return tweaks
    for mode, override in raw.items():
        if mode not in _MODE_KEYS or not isinstance(override, dict):
            continue
        item = {}
        if "category" in override:
            item["category"] = str(override.get("category") or "").strip()
        if "priority" in override:
            value = override.get("priority", 0)
            if isinstance(value, bool) or not isinstance(value, int):
                value = 0
            item["priority"] = value
        for field in ("load_after", "load_before", "patch_for"):
            if field in override:
                item[field] = _as_refs(override.get(field))
        for field in ("requires", "conflicts"):
            if field in override:
                item[field] = _as_relations(override.get(field))
        if item:
            tweaks[mode] = item
    return tweaks


def for_mode(entry, mode):
    if entry is None or not mode:
        return entry
    tweaks = getattr(entry, "tweaks", None) or {}
    override = tweaks.get(str(mode).lower())
    if not override:
        return entry
    return replace(entry, **override)


def _build_entry(raw):
    names = []
    raw_names = []
    for name in _as_list(raw.get("names")):
        token = normalize(name)
        if token and token not in names:
            names.append(token)
            raw_names.append(str(name))
    substrings = []
    for sub in _as_list(raw.get("substrings")):
        token = normalize(sub)
        if token and token not in substrings:
            substrings.append(token)
    priority = raw.get("priority", 0)
    if isinstance(priority, bool) or not isinstance(priority, int):
        priority = 0
    gb_id = raw.get("gb_id", "")
    gb_id = str(gb_id) if gb_id is not None else ""
    return MasterEntry(
        id=str(raw.get("id") or "").strip(),
        gb_id=gb_id,
        names=tuple(names),
        raw_names=tuple(raw_names),
        substrings=tuple(substrings),
        category=str(raw.get("category") or "").strip(),
        priority=priority,
        load_after=_as_refs(raw.get("load_after")),
        load_before=_as_refs(raw.get("load_before")),
        requires=_as_relations(raw.get("requires")),
        conflicts=_as_relations(raw.get("conflicts")),
        patch_for=_as_refs(raw.get("patch_for")),
        targets=_as_refs(raw.get("targets")),
        note=str(raw.get("note") or ""),
        tweaks=_parse_tweaks(raw.get("tweaks")),
    )


def from_data(data, path=""):
    errors = validate_data(data)
    if not isinstance(data, dict):
        return Masterlist(errors=errors, path=path)
    entries = tuple(_build_entry(raw) for raw in data.get("mods") or ()
                    if isinstance(raw, dict) and raw.get("id"))
    return Masterlist(entries,
                      schema=data.get("schema") if isinstance(
                          data.get("schema"), int) else 1,
                      updated=str(data.get("updated") or ""),
                      errors=errors, path=path)


def load(path=None):
    if isinstance(path, Masterlist):
        return path
    if isinstance(path, dict):
        return from_data(path)
    if path is None:
        path = default_path()
    real = os.path.abspath(str(path))
    try:
        stamp = os.path.getmtime(real)
    except OSError:
        stamp = None
    cached = _CACHE.get(real)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    try:
        with open(real, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        result = from_data(data, path=real)
    except (OSError, ValueError) as exc:
        result = Masterlist(errors=["could not read masterlist: %s" % exc],
                            path=real)
    _CACHE[real] = (stamp, result)
    return result


load_masterlist = load


def coerce(value):
    if isinstance(value, Masterlist):
        return value
    if value is None:
        return None
    if isinstance(value, (str, os.PathLike)):
        return load(value)
    if isinstance(value, dict):
        return from_data(value)
    if isinstance(value, (list, tuple)):
        return from_data({"schema": 1, "updated": "1970-01-01",
                          "mods": list(value)})
    return None


def apply(rules, aliases, identities, target, ml=None, mode=None):
    # merge curated requires/conflicts into effective rules; never load edges
    from ..rules.model import ModRules
    ml = coerce(ml) if ml is not None else load()
    out_rules = dict(rules or {})
    out_aliases = dict(aliases or {})
    matches = {}
    excluded = {}
    warnings = []
    if ml is None:
        return out_rules, out_aliases, matches, excluded, warnings
    for warning in ml.errors:
        warnings.append({"kind": "masterlist_invalid", "message": warning})
    for key in sorted(identities or {}, key=str):
        identity = identities.get(key) or {}
        canonical = out_aliases.get(key, key)
        entry, warning, is_excluded = ml.lookup(
            identity, canonical, target, mode=mode)
        if warning:
            warning = dict(warning)
            warning["mod"] = warning.get("mod") or key
            warnings.append(warning)
            continue
        if is_excluded:
            excluded[canonical] = True
            continue
        if entry is None:
            continue
        matches[canonical] = entry
        out_aliases.setdefault(entry.id, canonical)
        if entry.gb_id:
            out_aliases.setdefault("gb:" + entry.gb_id, canonical)
            out_aliases.setdefault(entry.gb_id, canonical)
    for canonical, entry in matches.items():
        base = out_rules.get(canonical)
        if base is None:
            if not entry.requires and not entry.conflicts:
                continue
            base = ModRules(mod_id=canonical)
        requires = dict(base.requires or {})
        for ref, constraint in entry.requires.items():
            requires.setdefault(ref, constraint)
        conflicts = dict(base.conflicts or {})
        for ref, constraint in entry.conflicts.items():
            conflicts.setdefault(ref, constraint)
        targets = tuple(getattr(base, "targets", ()) or ())
        if not targets and entry.targets:
            targets = tuple(entry.targets)
        if (requires == dict(base.requires or {})
                and conflicts == dict(base.conflicts or {})
                and targets == tuple(getattr(base, "targets", ()) or ())):
            continue
        out_rules[canonical] = replace(base, requires=requires,
                                       conflicts=conflicts, targets=targets)
    return out_rules, out_aliases, matches, excluded, warnings


def merge_effective_rules(rules, aliases, identities, target=None, ml=None,
                          mode=None):
    merged, merged_aliases, matches, _excluded, warnings = apply(
        rules, aliases, identities, target, ml, mode=mode)
    return merged, merged_aliases, matches, warnings


validate_masterlist = validate
load_index = load
load_default = load
