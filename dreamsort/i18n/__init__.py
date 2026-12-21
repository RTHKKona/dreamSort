# runtime translator backed by plain JSON catalogs

# i18n backlog: still hardcoded English, left alone for now
# - main_window.py: install/update status and toast messages, cheats detail text,
#   _pack_warning banner and _pack_gate prompts
# - dialogs.py: UpdatesDialog._head_text/_gb_detail/_gh_detail/_parts_summary,
#   _risk_line and _trimmed_line details
# - arcbarber_dialog.py, gamebanana_catalog.py, ini_editor.py, profile_dialog.py,
#   progress_dialog.py, update_dialog.py
# - gamebanana/policy.py reasons and github/catalog.py release_options titles

from __future__ import annotations

import logging

from .catalog import CATALOG_VERSION, Catalog, load_catalog, locales_dir
from .locales import (
    BY_CODE, DEFAULT_LOCALE, SUPPORTED_LOCALES, enabled_locales,
    language_name, normalize_locale, qt_locale_name, resolve_preference,
    resolve_system_locale, system_ui_languages,
)
from .plurals import plural_category, required_categories

_log = logging.getLogger(__name__)
_locale = DEFAULT_LOCALE
_catalogs: dict[str, Catalog] = {}
_fallback: Catalog | None = None
_warned: set[str] = set()


def _warn_once(key, message):
    marker = key + ":" + message
    if marker in _warned:
        return
    _warned.add(marker)
    _log.warning(message, key)


def clear_cache():
    global _catalogs, _fallback, _locale, _warned
    _catalogs = {}
    _fallback = None
    _locale = DEFAULT_LOCALE
    _warned = set()


def _catalog(code: str) -> Catalog:
    code = normalize_locale(code) or DEFAULT_LOCALE
    catalog = _catalogs.get(code)
    if catalog is None:
        catalog = load_catalog(code)
        _catalogs[code] = catalog
    return catalog


def _english() -> Catalog:
    global _fallback
    if _fallback is None:
        _fallback = _catalog(DEFAULT_LOCALE)
    return _fallback


def set_locale(code) -> str:
    global _locale
    normalized = normalize_locale(code)
    if not normalized or normalized not in BY_CODE:
        normalized = DEFAULT_LOCALE
    try:
        _catalog(normalized)
        _english()
    except Exception as exc:
        _log.warning("Could not load locale %s (%s); staying on %s",
                     normalized, exc, DEFAULT_LOCALE)
        normalized = DEFAULT_LOCALE
        try:
            _english()
        except Exception:
            pass
    _locale = normalized
    return _locale


def initialize(preference="auto", override=None) -> str:
    if override:
        normalized = normalize_locale(override)
        return set_locale(normalized or DEFAULT_LOCALE)
    return set_locale(resolve_preference(preference))


def current_locale() -> str:
    return _locale


def _value_for(key, catalog: Catalog | None, count):
    if catalog is None:
        return None
    value = catalog.get(key)
    if value in (None, ""):
        return None
    if isinstance(value, dict):
        category = plural_category(catalog.code, count)
        chosen = value.get(category) or value.get("other")
        if chosen in (None, ""):
            return None
        return chosen
    if isinstance(value, str):
        return value
    return None


class _SafeParams(dict):
    def __missing__(self, name):
        return "{" + name + "}"


def _format(template: str, params: dict) -> str:
    if not params and "{" not in template:
        return template
    try:
        return template.format_map(_SafeParams(params))
    except (ValueError, IndexError, TypeError):
        return template


def t(key: str, **params) -> str:
    active = _catalogs.get(_locale)
    count = params.get("count", 0)
    value = _value_for(key, active, count)
    if value is None:
        value = _value_for(key, _english_safe(), count)
    if value is None:
        _warn_once(key, "Missing translation key %s")
        return key
    return _format(value, params)


def _english_safe():
    try:
        return _english()
    except Exception:
        return None


def error_text(name: str):
    # localized error catalog line; English fills gaps, None when absent
    if not name:
        return None
    active = _catalogs.get(_locale)
    if active is not None and _locale != DEFAULT_LOCALE:
        value = active.errors.get(name)
        if isinstance(value, str) and value.strip():
            return value
    english = _english_safe()
    value = english.errors.get(name) if english is not None else None
    if isinstance(value, str) and value.strip():
        return value
    return None


def language(code=None) -> str:
    return language_name(code or _locale)


def languages():
    return enabled_locales()


def catalog_strings(code: str) -> dict:
    return dict(_catalog(code).strings)


__all__ = [
    "CATALOG_VERSION", "Catalog", "BY_CODE", "DEFAULT_LOCALE",
    "SUPPORTED_LOCALES", "catalog_strings", "clear_cache", "current_locale",
    "enabled_locales", "error_text", "initialize", "language", "languages",
    "load_catalog", "locales_dir", "normalize_locale", "qt_locale_name",
    "required_categories", "resolve_preference", "resolve_system_locale",
    "set_locale", "system_ui_languages", "t",
]