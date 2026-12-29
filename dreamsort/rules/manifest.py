# manifest reader, txt and json

import json
import os
import re

from .. import app_logging
from ..manifest_files import READ_ORDER
from .model import valid_id

MANIFEST_NAMES = list(READ_ORDER)
_GENERIC_JSON = {"mod.json", "info.json", "plugin.json"}
MAX_BYTES = 64 * 1024

# v1/v2 are the flat layouts; v3 adds requirement targets; v4 adds
# category and mod-level targets
CURRENT_MANIFEST_VERSION = 4
LEGACY_MANIFEST_VERSIONS = (1, 2)
TARGETS_MANIFEST_VERSION = 3
CATEGORY_MANIFEST_VERSION = 4
KNOWN_TARGETS = ("game", "recomp")
TARGET_ALIASES = {
    "game": "game",
    "switch": "game",
    "cfw": "game",
    "nx": "game",
    "ryujinx": "game",
    "eden": "game",
    "emulator": "game",
    "recomp": "recomp",
    "recompiled": "recomp",
    "recompilation": "recomp",
}

_KEY_ALIASES = {
    "manifestversion": "manifest_version",
    "id": "id",
    "version": "version",
    "name": "name",
    "modname": "name",
    "mod": "name",
    "title": "name",
    "authors": "authors",
    "author": "authors",
    "description": "description",
    "summary": "description",
    "category": "category",
    "targets": "targets",
    "gamebananapage": "page_url",
    "gamebananalink": "page_url",
    "gamebananaurl": "page_url",
    "pageurl": "page_url",
    "url": "page_url",
    "link": "page_url",
    "githublink": "github_url",
    "githuburl": "github_url",
    "githubpage": "github_url",
    "githubrepo": "github_url",
    "requires": "requires",
    "conflicts": "conflicts",
    "load": "load",
    "loadafter": "load_after",
    "loadbefore": "load_before",
    "options": "options",
}

_OPS = (">=", "<=", "==", "!=", ">", "<")
# a hand-written manifest rarely needs more; the cap stops a pathological
# file from turning one parse into hundreds
MAX_MISSING_COMMAS = 16


def find_manifest(mod_dir):
    for name in MANIFEST_NAMES:
        path = os.path.join(mod_dir, name)
        if os.path.isfile(path):
            return path
    return None


def _norm_key(key):
    # drop punctuation like "author(s)" and any BOM artefact
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


def _strip_quotes(value):
    text = str(value).strip()
    if len(text) < 2:
        return text
    if text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1].strip()
    if text[0] in "\"\u201c\u2018\u00ab" and text[-1] in "\"\u201d\u2019\u00bb":
        return text[1:-1].strip()
    return text


def _target_list(value):
    # "game, recomp" / "game+recomp" / ["game"] -> ("game", "recomp")
    if isinstance(value, str):
        raw = [value]
    elif isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        raw = []
    out = []
    for item in raw:
        if isinstance(item, (dict, list, tuple, set)):
            continue
        out.extend(part.strip().lower() for part in re.split(r"[,+]", str(item))
                   if part.strip())
    return tuple(out)


def normalize_targets(values):
    # aliases collapse to game/recomp; unknown names stay visible for warnings
    return tuple(TARGET_ALIASES.get(name, name) for name in values)


def split_targets(text):
    # ">=1.0@game+recomp" -> (">=1.0", ("game", "recomp"))
    raw = str(text or "").strip()
    if "@" not in raw:
        return raw, ()
    constraint, _, targets = raw.rpartition("@")
    return (constraint.strip(),
            tuple(t.strip().lower() for t in targets.split("+") if t.strip()))


def _req_entry(value):
    # (constraint, targets) from a string or {"version", "targets"}
    if isinstance(value, dict):
        version = value.get("version", value.get("constraint", "*"))
        constraint, extra = split_targets(version)
        targets = (_target_list(value.get("targets")
                                or value.get("platforms")) or extra)
        return constraint or "*", targets
    constraint, targets = split_targets(value)
    return constraint or "*", targets


def _req_token(token):
    token = token.strip()
    if not token:
        return None
    for op in _OPS:
        if op in token:
            ref, _, constraint = token.partition(op)
            constraint, targets = split_targets(constraint)
            return ref.strip(), op + (constraint.strip() or "*"), targets
    ref, targets = split_targets(token)
    return ref, "*", targets


def _req_map(value):
    out = {}
    if isinstance(value, dict):
        for ref, entry in value.items():
            constraint, targets = _req_entry(entry)
            out[str(ref).strip()] = (
                {"version": constraint, "targets": list(targets)}
                if targets else constraint)
    elif isinstance(value, str):
        for token in value.split(","):
            parsed = _req_token(token)
            if parsed:
                ref, constraint, targets = parsed
                out[ref] = ({"version": constraint, "targets": list(targets)}
                            if targets else constraint)
    return out


def _str_list(value):
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return []


def _parse_txt(text):
    data = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        data[_norm_key(key)] = _strip_quotes(value)
    return data


def _version_number(value):
    # (number, warning); a missing number means the original v1 layout
    if value is None or value == "":
        return 1, None
    if isinstance(value, bool) or (isinstance(value, float)
                                   and not value.is_integer()):
        return None, "manifest_version must be a whole number"
    try:
        number = int(value)
    except (TypeError, ValueError):
        try:
            number = int(str(value).strip())
        except ValueError:
            return None, "manifest_version must be a whole number"
    if number < 1:
        return None, "manifest_version must be 1 or higher"
    if number > CURRENT_MANIFEST_VERSION:
        return number, ("manifest_version %d is newer than supported (%d)"
                        % (number, CURRENT_MANIFEST_VERSION))
    return number, None


def _has_structured(entries):
    # object-form requirements are a v3 feature, legacy files use strings
    return any(isinstance(entry, dict) for entry in (entries or {}).values())


def _normalize(data, filename):
    warnings = []
    if not isinstance(data, dict):
        return None, ["manifest is not an object"]

    mapped = {}
    for key, value in data.items():
        mapped[_KEY_ALIASES.get(_norm_key(key), _norm_key(key))] = value

    mod_id = str(mapped.get("id") or "").strip()
    # authors write their display name; the canonical id is lowercase
    if mod_id and valid_id(mod_id.lower()):
        mod_id = mod_id.lower()
    else:
        # still keep the display metadata; rules layer drops the entry
        mod_id = None
        warnings.append("invalid or missing manifest id")

    manifest_version, version_warning = _version_number(
        mapped.get("manifest_version"))
    if version_warning:
        warnings.append(version_warning)
    if manifest_version is None:
        manifest_version = 1

    requires = _req_map(mapped.get("requires"))
    conflicts = _req_map(mapped.get("conflicts"))
    if (manifest_version in LEGACY_MANIFEST_VERSIONS
            and (_has_structured(requires) or _has_structured(conflicts))):
        warnings.append(
            "object requirements need manifest_version %d; parsed anyway"
            % TARGETS_MANIFEST_VERSION)

    raw_category = str(mapped.get("category") or "").strip()
    category = ""
    if raw_category:
        from ..mod_presets import normalize_category
        category = normalize_category(raw_category) or ""
        if not category:
            warnings.append("unknown category %r; ignored" % raw_category)

    targets = normalize_targets(_target_list(mapped.get("targets")))
    unknown_targets = [name for name in targets if name not in KNOWN_TARGETS]
    if unknown_targets:
        warnings.append("unknown target%s: %s" % (
            "" if len(unknown_targets) == 1 else "s",
            ", ".join(unknown_targets)))
    if (manifest_version < CATEGORY_MANIFEST_VERSION
            and (raw_category or targets)):
        warnings.append(
            "category and targets need manifest_version %d; parsed anyway"
            % CATEGORY_MANIFEST_VERSION)

    load = mapped.get("load") if isinstance(mapped.get("load"), dict) else {}
    after = _str_list(load.get("after", mapped.get("load_after")))
    before = _str_list(load.get("before", mapped.get("load_before")))

    authors = mapped.get("authors")
    if isinstance(authors, str):
        authors = _str_list(authors)

    return {
        "manifest_version": manifest_version,
        "id": mod_id,
        "version": str(mapped.get("version") or "").strip() or None,
        "name": str(mapped.get("name") or "").strip(),
        "authors": tuple(authors or []),
        "description": str(mapped.get("description") or "").strip(),
        "page_url": str(mapped.get("page_url") or "").strip(),
        "github_url": str(mapped.get("github_url") or "").strip(),
        "category": category,
        "targets": targets,
        "requires": requires,
        "conflicts": conflicts,
        "load_after": tuple(after),
        "load_before": tuple(before),
        "options": mapped.get("options") if isinstance(mapped.get("options"),
                                                        dict) else {},
    }, warnings


def _strip_json_comments(text):
    # // and /* */ outside strings, so a commented template stays copyable
    out = []
    index, length = 0, len(text)
    in_string = escaped = False
    while index < length:
        char = text[index]
        if in_string:
            out.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            out.append(char)
            index += 1
            continue
        if text.startswith("//", index):
            end = text.find("\n", index)
            index = length if end < 0 else end
            continue
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                index = length
            else:
                # keep the line count for warnings about the text after it
                out.append("\n" * text.count("\n", index, end))
                index = end + 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _loads_with_missing_commas(text):
    # json.loads, inserting a comma only where json stopped for one
    repairs = []
    while True:
        try:
            return json.loads(text), repairs
        except json.JSONDecodeError as error:
            if (not error.msg.startswith("Expecting ',' delimiter")
                    or len(repairs) >= MAX_MISSING_COMMAS
                    or error.pos <= 0 or error.pos >= len(text)):
                raise
            # the parser points at the token after the missing comma, so
            # one character is the whole repair; a bad guess fails the
            # next parse and the file is still rejected as invalid
            repairs.append((error.lineno, error.colno))
            text = text[:error.pos] + "," + text[error.pos:]


def load_manifest_json(text, repairs=None):
    # json with the comment forms a copied template keeps, and one missing
    # comma between members forgiven
    data, found = _loads_with_missing_commas(_strip_json_comments(text))
    if repairs is not None:
        repairs.extend(found)
    return data


def _comma_warning(filename, repairs):
    # one line per repaired line, not per comma
    lines = sorted({line for line, _column in repairs})
    if len(repairs) == 1:
        return ("%s is missing a comma at line %d; parsed anyway"
                % (filename, lines[0]))
    if len(lines) == 1:
        return ("%s is missing commas at line %d; parsed anyway"
                % (filename, lines[0]))
    return ("%s is missing commas at lines %s; parsed anyway"
            % (filename, ", ".join(str(line) for line in lines)))


def parse_manifest_text(text, filename):
    # same normalizer for a file on disk and a member inside an archive
    filename = os.path.basename(str(filename or "")).lower()
    repairs = []
    if filename.endswith(".json"):
        try:
            data = load_manifest_json(text, repairs)
        except ValueError:
            return None, ["%s has invalid json" % filename]
        if filename in _GENERIC_JSON and not (
                isinstance(data, dict) and ("id" in data or "manifest_version" in data)):
            return None, []
    else:
        data = _parse_txt(text)

    normalized, warnings = _normalize(data, filename)
    if repairs:
        note = _comma_warning(filename, repairs)
        warnings.append(note)
        app_logging.warning("%s", note)
    return normalized, warnings


def merge_txt_manifests(base_text, incoming_text):
    # keep the base lines, append only the keys it lacks
    known = set(_parse_txt(base_text))
    extra = []
    for line in str(incoming_text or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key = _norm_key(stripped.partition("=")[0])
        if key and key not in known:
            known.add(key)
            extra.append(line)
    if not extra:
        return base_text
    if base_text and not base_text.endswith("\n"):
        base_text += "\n"
    return base_text + "\n".join(extra) + "\n"


def _read_file(path):
    # (normalized data or None, warnings); (None, []) means "not a manifest"
    try:
        if os.path.getsize(path) > MAX_BYTES:
            return None, ["%s is too large" % os.path.basename(path)]
        with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
            text = handle.read(MAX_BYTES)
    except OSError:
        return None, ["%s is unreadable" % os.path.basename(path)]

    return parse_manifest_text(text, path)


def read_manifest(mod_dir):
    # walks the candidates in priority order, first usable one wins
    warnings = []
    for name in MANIFEST_NAMES:
        path = os.path.join(mod_dir, name)
        if not os.path.isfile(path):
            continue
        data, notes = _read_file(path)
        warnings.extend(notes)
        if data is not None:
            return data, warnings
    return None, warnings
