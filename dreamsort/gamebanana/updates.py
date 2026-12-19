# update comparison

import os
import re

from ..rules.versions import compare_versions, parse_version
from .policy import archive_usable, tool_file_usable

# statuses a page can give for one installed record
UNLINKED = "unlinked"
UNKNOWN = "unknown"
GONE = "installed_gone"
CURRENT = "up_to_date"
UPDATE = "update_available"
CHOICE = "needs_choice"

# statuses that would download something
ACTIONABLE = (UPDATE,)

_CLEAN_VERSION = re.compile(r"^v?(\d+)(?:\.(\d+))?(?:\.\d+)*$")
_VERSION_TOKEN = re.compile(r"(?:[a-z]{1,3}\d+[a-z]?|\d{2,}[a-z]?)")


def _file_id(file):
    try:
        return int(file.get("id") or 0)
    except (TypeError, ValueError):
        return 0


def current_files(page, check=None):
    # files from the current GameBanana release that we can install
    check = check or archive_usable
    files = page.get("files") if isinstance(page, dict) else None
    usable = [file for file in (files or [])
              if check(file.get("name"))]
    if len(usable) < 2:
        return usable

    def key(file):
        try:
            file_id = int(file.get("id") or 0)
        except (TypeError, ValueError):
            file_id = 0
        try:
            date = int(file.get("date") or 0)
        except (TypeError, ValueError):
            date = 0
        return date, file_id

    # the versioned archive is the main release; a versionless companion
    # uploaded later must not become the grouping anchor
    versioned = [file for file in usable if _norm(file.get("version"))]
    if not versioned:
        # Without versions, active files cannot be grouped by upload time.
        return _newest_first(usable)
    newest = max(versioned, key=key)
    newest_version = _norm(newest.get("version"))
    line = _version_line(newest_version)
    if line is None:
        # a tag we cannot order (alpha, r-tags) hides nothing
        current = versioned
    else:
        # a newer upload only supersedes older release lines; parts on the
        # same major.minor line (hotfix bumps) stay installable together
        current = [file for file in versioned
                   if _same_release_line(file, newest_version, line)]
    return _page_version_first(current, page)


def _version_line(value):
    # (major, minor) of a plain numeric tag, None for anything fancier
    match = _CLEAN_VERSION.match(_norm(value))
    if not match:
        return None
    return int(match.group(1)), int(match.group(2) or 0)


def _same_release_line(file, newest_version, line):
    file_version = _norm(file.get("version"))
    if file_version == newest_version:
        return True
    file_line = _version_line(file_version)
    # unknown schemes are never provably older, and neither are newer lines
    return file_line is None or file_line >= line


def _page_version_first(files, page):
    # uploads carrying the page's own version label lead the list
    page_version = (_norm(page.get("version"))
                    if isinstance(page, dict) else "")
    if not page_version:
        return _newest_first(files)
    return sorted(files, key=lambda file: (
        _norm(file.get("version")) != page_version, -_file_id(file)))


def current_tool_files(page):
    return current_files(page, tool_file_usable)


def pick_tool_file(page, want_id=None):
    # newest usable tool file, pinned to the requested one when given
    files = _newest_first(current_tool_files(page))
    if not files:
        return None
    if want_id:
        match = next((file for file in files
                      if _norm(file.get("id")) == _norm(want_id)), None)
        if match:
            return match
    return files[0]


def _newest_first(files):
    return sorted(files, key=_file_id, reverse=True)


def _norm(value):
    return str(value or "").strip().lower()


def _as_id(value):
    # ids are ints in the api, strings in the sidecar
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _md5_changed(installed, offered):
    # only counts when both sides actually have a hash
    a, b = _norm(installed), _norm(offered)
    return bool(a and b and a != b)


def _known_ids(record):
    # written on install, older sidecars may carry the short key
    raw = (record.get("gb_known_file_ids")
           or record.get("known_file_ids") or [])
    return {_norm(value) for value in raw if _norm(value)}


def _lineage_key(name):
    # the part's stable name: extension, punctuation and version numbers gone
    stem = os.path.splitext(
        os.path.basename(str(name or "").replace("\\", "/")))[0]
    tokens = [token for token in re.split(r"[^a-z0-9]+", stem.lower()) if token]
    return tuple(token for token in tokens
                 if not _VERSION_TOKEN.fullmatch(token))


def _related_parts(one, other):
    # one part is the same as, or an older name of, the other
    if not one or not other:
        return False
    if one == other:
        return True
    short, long = (one, other) if len(one) <= len(other) else (other, one)
    return long[:len(short)] == short


def _part_files(record, usable, installed):
    # the uploads of the installed part, without its page siblings
    if installed:
        for file in usable:
            if _norm(file.get("id")) == _norm(installed):
                key = _lineage_key(file.get("name"))
                if not key:
                    return [file]
                return [item for item in usable
                        if _lineage_key(item.get("name")) == key]
    key = _lineage_key(record.get("filename"))
    if not key:
        return []
    return [item for item in usable
            if _related_parts(key, _lineage_key(item.get("name")))]


def _evaluate_part(part, installed, known, md5):
    # compare inside the part: a sibling's upload is not this part's update
    ids = {_norm(file.get("id")) for file in part}
    inside = bool(installed) and _norm(installed) in ids
    fresh = [file for file in part
             if _norm(file.get("id")) not in known
             and _norm(file.get("id")) != _norm(installed)]
    if len(fresh) > 1:
        return CHOICE, None, _newest_first(fresh)
    if len(fresh) == 1:
        return UPDATE, fresh[0], []
    if inside:
        match = next(file for file in part
                     if _norm(file.get("id")) == _norm(installed))
        if _md5_changed(md5, match.get("md5")):
            if len(part) > 1:
                return CHOICE, None, _newest_first(part)
            return UPDATE, match, []
    return CURRENT, None, []


def _manifest_version(value):
    text = str(value or "").strip()
    if not re.fullmatch(r"[vV]?\d+(?:\.\d+)*(?:-[0-9A-Za-z.-]+)?"
                        r"(?:\+[0-9A-Za-z.-]+)?", text):
        return None
    return parse_version(text)


def _evaluate_manifest(record, page, usable):
    downloadable = [file for file in usable
                    if str(file.get("id") or "").isdigit()]
    installed = _manifest_version(record.get("gb_manifest_version"))
    if installed is None:
        return UNKNOWN, None, _newest_first(downloadable)
    candidates = []
    unknown = False
    for file in usable:
        version = _manifest_version(file.get("version") or page.get("version"))
        if version is None:
            unknown = True
        elif compare_versions(version, installed) > 0:
            candidates.append(file)
    if unknown:
        return UNKNOWN, None, _newest_first(downloadable)
    if len(candidates) > 1:
        return CHOICE, None, _newest_first(candidates)
    if candidates and len(usable) > 1:
        return CHOICE, None, _newest_first(downloadable)
    if candidates:
        return UPDATE, candidates[0], []
    return CURRENT, None, []


def evaluate(record, page):
    # status, the file that would replace the installed one, other options
    if not record:
        return UNLINKED, None, []
    usable = current_files(page)
    if not usable:
        return UNKNOWN, None, []

    if "gb_manifest_version" in record:
        return _evaluate_manifest(record, page, usable)

    installed = _as_id(record.get("gb_file_id"))
    known = _known_ids(record)
    part = _part_files(record, usable, installed)
    if part:
        result = _evaluate_part(part, installed, known, record.get("md5"))
        # a folder merged from several files needs the page-wide choices;
        # only a part that is plainly current settles it on its own
        if result[0] == CURRENT or len(record.get("gb_file_ids") or []) < 2:
            return result
    return _evaluate_page(record, usable, installed, known)


def _evaluate_page(record, usable, installed, known):
    # no part identity recorded: compare against the page as a whole
    ids = {_norm(file.get("id")) for file in usable}
    if installed and _norm(installed) not in ids:
        if len(usable) > 1:
            return CHOICE, None, _newest_first(usable)
        # the old upload was replaced by a new file id: that is an update
        return UPDATE, usable[0], []

    if known:
        # newer only within the lineage of what was installed
        candidates = [f for f in usable if _norm(f.get("id")) not in known]
    elif len(usable) == 1:
        only = usable[0]
        if installed and _norm(only.get("id")) == _norm(installed):
            if _md5_changed(record.get("md5"), only.get("md5")):
                return UPDATE, only, []
            return CURRENT, None, []
        candidates = usable
    else:
        # no lineage recorded on a page with options: the user picks,
        # and the copy already installed is not one of the options
        others = [f for f in usable
                  if not (installed and _norm(f.get("id")) == _norm(installed))]
        return CHOICE, None, _newest_first(others or usable)

    if len(candidates) > 1:
        return CHOICE, None, _newest_first(candidates)
    if len(candidates) == 1 and len(usable) > 1:
        return CHOICE, None, _newest_first(usable)
    if len(candidates) == 1:
        return UPDATE, candidates[0], []

    # nothing new: a file replaced under the same id still counts
    if installed:
        match = next((f for f in usable
                      if _norm(f.get("id")) == _norm(installed)), None)
        if match and _md5_changed(record.get("md5"), match.get("md5")):
            if len(usable) > 1:
                return CHOICE, None, _newest_first(usable)
            return UPDATE, match, []
    return CURRENT, None, []


def known_ids_for(page, record=None):
    # ids visible now, so a later check can tell new from old
    ids = {_norm(file.get("id")) for file in current_files(page)}
    ids |= _known_ids(record or {})
    return sorted(ids, key=_as_id)


def pick_installable_file(page, record, want_id=None):
    # preferred release file, pinned to the one already installed when possible
    files = current_files(page)
    if not files:
        return None
    if want_id:
        match = next((f for f in files if _norm(f["id"]) == _norm(want_id)), None)
        if match:
            return match
    if record:
        file_id = _norm(record.get("gb_file_id"))
        if file_id:
            match = next((f for f in files if _norm(f["id"]) == file_id), None)
            if match:
                return match
        filename = record.get("filename") or ""
        if filename:
            same = _lineage_files(files, filename)
            if len(same) == 1:
                return same[0]
    return files[0]


def _lineage_files(files, filename):
    key = _lineage_key(filename)
    return [file for file in files
            if _related_parts(key, _lineage_key(file.get("name")))]


def resolve_files(page, wanted):
    # recorded uploads -> current files: same id, else the part's new upload
    files = current_files(page)
    offered = {_norm(file.get("id")): file for file in files}
    out = []
    for item in wanted or ():
        if isinstance(item, dict):
            file_id = _norm(item.get("id"))
            filename = item.get("filename") or ""
        else:
            file_id, filename = _norm(item), ""
        match = offered.get(file_id) if file_id else None
        if match is None and filename:
            related = _lineage_files(files, filename)
            if len(related) == 1:
                match = related[0]
        if match is None:
            return None
        out.append(match)
    return out
