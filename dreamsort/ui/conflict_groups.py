# conflict declaration grouping

import re
from dataclasses import dataclass, field

_SEP = re.compile(r"[^0-9a-z\u0080-\uffff]+")


@dataclass
class ConflictRow:
    name: str
    text: str
    colour: str
    ident: str
    active: bool
    ref: str


@dataclass
class ConflictFamily:
    key: str
    label: str
    rows: list = field(default_factory=list)


def _normalized_ref(ref):
    return str(ref or "").strip().replace("\\", "/").casefold()


def family_key(ref):
    # namespace + a stable leading stem of at least six characters
    norm = _normalized_ref(ref)
    if not norm:
        return ""
    parts = [part for part in norm.split("/") if part]
    namespace = "/".join(parts[:-1])
    name = parts[-1] if parts else norm
    tokens = [token for token in _SEP.split(name) if token]
    if not tokens:
        return namespace or norm
    stem = ""
    for token in tokens:
        stem += token
        if len(stem) >= 6:
            break
    if len(stem) < 6:
        return namespace + "/" + name if namespace else name
    return (namespace + "/" if namespace else "") + stem


def family_label(ref, key):
    raw = str(ref or "").strip().replace("\\", "/")
    if not key:
        return raw
    if "/" in key:
        space, stem = key.rsplit("/", 1)
        return "%s/%s*" % (space, stem)
    return "%s*" % key


def group_resolved(rows, other_key="__other__"):
    # resolved rows grouped by family; singletons combined under Other
    families = {}
    order = []
    for row in rows:
        key = family_key(row.ref or row.ident or row.name)
        if key not in families:
            families[key] = ConflictFamily(
                key=key, label=family_label(row.ref or row.ident or row.name, key))
            order.append(key)
        families[key].rows.append(row)
    grouped = []
    others = []
    for key in order:
        family = families[key]
        if len(family.rows) > 1:
            grouped.append(family)
        else:
            others.extend(family.rows)
    if others:
        grouped.append(ConflictFamily(
            key=other_key, label="", rows=others))
    return grouped


def plan_conflicts(rows):
    # active red rows first, then collapsed resolved families
    active = [row for row in rows if row.active]
    resolved = [row for row in rows if not row.active]
    return active, group_resolved(resolved)