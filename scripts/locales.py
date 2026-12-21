#!/usr/bin/env python3
# validate and maintain the JSON locale catalogs
import argparse
import html
from html.parser import HTMLParser
import json
import pathlib
import re
import string
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dreamsort.errors import ERROR_FALLBACK_KEY, ErrorCode
from dreamsort.i18n.catalog import CATALOG_VERSION
from dreamsort.i18n.locales import BY_CODE, SUPPORTED_LOCALES
from dreamsort.i18n.plurals import required_categories

LOCALES_DIR = ROOT / "dreamsort" / "locales"
ALLOWED_TAGS = {"b", "strong", "i", "em", "br", "a"}

_FIELD = re.compile(r"\{([^{}]*)\}")
_PERCENT = re.compile(r"%(?:\([^)]+\))?[-+#0-9.*]*[sdifr]")


def error_keys():
    # catalog v2 keys: every coded message plus the fallback line
    return [code.name for code in ErrorCode] + [ERROR_FALLBACK_KEY]


def load_raw(path):
    # keep duplicate keys visible instead of silently overwriting
    duplicates = []

    def hook(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                duplicates.append(key)
            result[key] = value
        return result

    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle, object_pairs_hook=hook)
    return data, duplicates


class _Markup(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag.lower(), tuple(sorted(attrs))))

    def handle_startendtag(self, tag, attrs):
        self.tags.append((tag.lower(), tuple(sorted(attrs))))

    def handle_endtag(self, tag):
        self.tags.append(("/" + tag.lower(), ()))


def markup_tags(text):
    parser = _Markup()
    parser.feed(text)
    parser.close()
    return parser.tags


def placeholders(text):
    names = set()
    for match in _FIELD.finditer(text):
        spec = match.group(1).strip()
        if not spec:
            continue
        name = re.split(r"[!:.\[]", spec, 1)[0].strip()
        if name:
            names.add(name)
    return names


def plain_body(text):
    # allow balanced tags; compare the tag skeleton without attribute values
    return [(tag, tuple(name for name, _value in attrs))
            for tag, attrs in markup_tags(text)]


def validate_value(key, value, locale, errors):
    if isinstance(value, str):
        if not value.strip():
            errors.append("%s: %s: empty translation" % (locale, key))
            return
        if _PERCENT.search(value):
            errors.append("%s: %s: use named {placeholders}, not printf" % (locale, key))
        if "<" in value or ">" in value:
            errors.append("%s: %s: literal angle brackets are not allowed" % (locale, key))
        return
    if isinstance(value, dict):
        if not value:
            errors.append("%s: %s: empty plural object" % (locale, key))
            return
        for category, entry in value.items():
            if category not in ("zero", "one", "two", "few", "many", "other"):
                errors.append("%s: %s: unknown plural category %r"
                              % (locale, key, category))
            if not isinstance(entry, str) or not entry.strip():
                errors.append("%s: %s: plural %s must be non-empty text"
                              % (locale, key, category))
            elif _PERCENT.search(entry):
                errors.append("%s: %s: use named {placeholders}, not printf"
                              % (locale, key))
        missing = [c for c in required_categories(locale) if c not in value]
        if missing:
            errors.append("%s: %s: missing plural form(s): %s"
                          % (locale, key, ", ".join(missing)))
        return
    errors.append("%s: %s: value must be text or a plural object" % (locale, key))


def html_allowed(text, errors, locale, key):
    if "<" not in text:
        return
    for tag, attrs in markup_tags(text):
        bare = tag.lstrip("/")
        if bare not in ALLOWED_TAGS:
            errors.append("%s: %s: HTML tag <%s> is not allowed" % (locale, key, bare))
        for name, value in attrs:
            if name not in ("href",) or bare != "a":
                errors.append("%s: %s: HTML attribute %s is not allowed"
                              % (locale, key, name))
            elif value and value.startswith(("http://", "https://", "javascript:")):
                errors.append("%s: %s: translator-chosen links are not allowed"
                              % (locale, key))
    # translations must preserve the source's tags in order
    return


def text_units(value):
    if isinstance(value, dict):
        return [part for part in value.values() if isinstance(part, str)]
    return [value] if isinstance(value, str) else []


def validate_errors(locale, source_raw, data, errors, warnings):
    # v2 error section: same keys in every catalog, plain text values
    target = data.get("errors")
    if not isinstance(target, dict):
        errors.append("%s: catalog v%d needs an errors object"
                      % (locale, CATALOG_VERSION))
        target = {}
    source = source_raw.get("errors") if isinstance(source_raw, dict) else None
    known = list(source) if isinstance(source, dict) and source else error_keys()
    if locale == "en":
        for name in error_keys():
            value = target.get(name)
            if not isinstance(value, str) or not value.strip():
                errors.append("en: errors.%s is required" % name)
        unexpected = sorted(set(target) - set(error_keys()))
        for name in unexpected:
            errors.append("en: unknown error key %s" % name)
    for name, value in target.items():
        if name not in known:
            if locale != "en":
                warnings.append("%s: unknown error key %s" % (locale, name))
            continue
        if not isinstance(value, str):
            errors.append("%s: errors.%s: value must be text" % (locale, name))
            continue
        if not value.strip():
            warnings.append("%s: untranslated error key %s" % (locale, name))
            continue
        if any(mark in value for mark in "%{}<>"):
            errors.append("%s: errors.%s: plain text only, no placeholders or markup"
                          % (locale, name))
    for name in known:
        if name not in target:
            warnings.append("%s: missing error key %s" % (locale, name))


def validate_catalog(locale, source, data, duplicates, errors, warnings):
    if duplicates:
        errors.append("%s: duplicate key(s): %s"
                      % (locale, ", ".join(sorted(set(duplicates)))))
    if not isinstance(data, dict):
        errors.append("%s: catalog must be an object" % locale)
        return {}
    meta = data.get("meta")
    strings = data.get("strings")
    if not isinstance(meta, dict) or not isinstance(strings, dict):
        errors.append("%s: catalog needs meta and strings objects" % locale)
        return {}
    if meta.get("locale") != locale:
        errors.append("%s: meta.locale must equal %r" % (locale, locale))
    if not isinstance(meta.get("name"), str) or not meta.get("name").strip():
        errors.append("%s: meta.name is required" % locale)
    elif locale in BY_CODE and meta.get("name") != BY_CODE[locale].name:
        warnings.append("%s: meta.name %r differs from registry %r"
                        % (locale, meta.get("name"), BY_CODE[locale].name))
    if meta.get("version") != CATALOG_VERSION:
        errors.append("%s: meta.version must be %d (got %r)"
                      % (locale, CATALOG_VERSION, meta.get("version")))
    validate_errors(locale, source, data, errors, warnings)
    source_strings = source.get("strings", {})
    for key, value in strings.items():
        for part in text_units(value):
            if part.strip():
                html_allowed(part, errors, locale, key)
        validate_value(key, value, locale, errors)
    for key, source_value in source_strings.items():
        target = strings.get(key)
        if target in (None, ""):
            if target == "":
                warnings.append("%s: untranslated key %s" % (locale, key))
            else:
                warnings.append("%s: missing key %s" % (locale, key))
            continue
        for locale_text in text_units(target):
            for source_text in text_units(source_value):
                if placeholders(locale_text) != placeholders(source_text):
                    errors.append("%s: %s: placeholders differ from English (%s vs %s)"
                                  % (locale, key, sorted(placeholders(locale_text)),
                                     sorted(placeholders(source_text))))
                source_tags = markup_tags(source_text)
                target_tags = markup_tags(locale_text)
                if source_tags or target_tags:
                    if plain_body(locale_text) != plain_body(source_text):
                        errors.append("%s: %s: HTML tags/links must match English"
                                      % (locale, key))
            if _PERCENT.search(locale_text):
                errors.append("%s: %s: use named {placeholders}, not printf"
                              % (locale, key))
            if ("<" in locale_text and not markup_tags(locale_text)) or \
                    (">" in locale_text and not markup_tags(locale_text)):
                errors.append("%s: %s: literal angle brackets are not allowed"
                              % (locale, key))
            if not markup_tags(source_text):
                if markup_tags(locale_text):
                    errors.append("%s: %s: plain English string cannot contain HTML"
                                  % (locale, key))
    stale = sorted(set(strings) - set(source_strings))
    for key in stale:
        warnings.append("%s: stale key %s" % (locale, key))
    return strings


def coverage(strings, source_strings):
    if not source_strings:
        return 100.0
    done = sum(1 for key in source_strings
               if isinstance(strings.get(key), str) and strings.get(key).strip()
               or isinstance(strings.get(key), dict) and strings.get(key))
    return done * 100.0 / len(source_strings)


def error_coverage(errors_map, source_errors):
    if not source_errors:
        return 0, 0
    done = sum(1 for key in source_errors
               if isinstance(errors_map.get(key), str)
               and errors_map.get(key).strip())
    return done, len(source_errors)


def read_catalogs():
    errors, warnings, catalogs = [], [], {}
    source_path = LOCALES_DIR / "en.json"
    if not source_path.exists():
        return {}, errors + ["missing dreamsort/locales/en.json"], warnings, []
    for locale in ("en",) + tuple(i.code for i in SUPPORTED_LOCALES if i.code != "en"):
        path = LOCALES_DIR / (locale + ".json")
        if not path.exists():
            errors.append("%s: missing catalog %s" % (locale, path.name))
            continue
        try:
            data, duplicates = load_raw(path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            errors.append("%s: cannot read %s: %s" % (locale, path.name, exc))
            continue
        catalogs[locale] = (data, duplicates)
    source = catalogs.get("en", ({}, []))[0]
    source_strings = source.get("strings", {}) if isinstance(source, dict) else {}
    for locale, (data, duplicates) in catalogs.items():
        validate_catalog(locale, source, data, duplicates, errors, warnings)
    return catalogs, errors, warnings, source_strings


def check(strict=False, only=None, stream=sys.stdout):
    catalogs, errors, warnings, source_strings = read_catalogs()
    source = catalogs.get("en", ({}, []))[0]
    source_errors = source.get("errors", {}) if isinstance(source, dict) else {}
    print("Locale catalog coverage:", file=stream)
    for locale in ("en",) + tuple(i.code for i in SUPPORTED_LOCALES if i.code != "en"):
        entry = catalogs.get(locale)
        if not entry:
            continue
        strings = entry[0].get("strings", {}) if isinstance(entry[0], dict) else {}
        errors_map = entry[0].get("errors", {}) if isinstance(entry[0], dict) else {}
        pct = coverage(strings, source_strings)
        done_errors, total_errors = error_coverage(errors_map, source_errors)
        enabled = BY_CODE.get(locale) and BY_CODE[locale].enabled
        print("  %-8s %6.1f%%  %d/%d  errors %d/%d%s" % (
            locale, pct, sum(1 for k in source_strings if strings.get(k)),
            len(source_strings), done_errors, total_errors,
            " (enabled)" if enabled else ""), file=stream)
    if only:
        errors = [e for e in errors if e.startswith(only + ":")]
        warnings = [w for w in warnings if w.startswith(only + ":")]
        if strict:
            for locale in [only]:
                entry = catalogs.get(locale)
                if entry and locale in BY_CODE and BY_CODE[locale].enabled:
                    for warning in warnings:
                        if warning.startswith(locale + ":"):
                            errors.append(warning)
    elif strict:
        for warning in warnings:
            locale = warning.split(":", 1)[0]
            if locale in BY_CODE and BY_CODE[locale].enabled and (
                    ": missing key " in warning or ": untranslated key " in warning
                    or ": stale key " in warning
                    or ": missing error key " in warning
                    or ": untranslated error key " in warning
                    or ": unknown error key " in warning):
                errors.append(warning)
    for warning in warnings:
        print("warning: " + warning, file=stream)
    for error in errors:
        print("error: " + error, file=stream)
    print("checked %d catalog(s): %d error(s), %d warning(s)" % (
        len(catalogs), len(errors), len(warnings)), file=stream)
    return len(errors) == 0


def atomic_write(path, data):
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(text, encoding="utf-8", newline="\n")
    temp.replace(path)


def sync_locale(locale, prune=True):
    source_path = LOCALES_DIR / "en.json"
    target_path = LOCALES_DIR / (locale + ".json")
    source, _ = load_raw(source_path)
    if target_path.exists():
        target, _ = load_raw(target_path)
    else:
        target = {"meta": {"locale": locale, "name": BY_CODE[locale].name,
                           "version": CATALOG_VERSION},
                  "strings": {}, "errors": {}}
    if not isinstance(target, dict):
        target = {}
    target.setdefault("meta", {"locale": locale, "name": BY_CODE[locale].name})
    target["meta"]["locale"] = locale
    target["meta"].setdefault("name", BY_CODE[locale].name)
    target["meta"]["version"] = CATALOG_VERSION
    strings = target.get("strings") if isinstance(target.get("strings"), dict) else {}
    source_strings = source.get("strings", {})
    merged = {}
    for key, value in source_strings.items():
        current = strings.get(key)
        if current is None:
            merged[key] = ""
        else:
            merged[key] = current
    if not prune:
        for key, value in strings.items():
            if key not in merged:
                merged[key] = value
    target["strings"] = merged
    # v2 errors keep the source order; stale keys drop on prune
    current_errors = target.get("errors") if isinstance(target.get("errors"), dict) else {}
    source_errors = source.get("errors") if isinstance(source.get("errors"), dict) else {}
    merged_errors = {}
    for name, value in source_errors.items():
        current = current_errors.get(name)
        merged_errors[name] = current if isinstance(current, str) else ""
    if not prune:
        for name, value in current_errors.items():
            if name not in merged_errors:
                merged_errors[name] = value
    target["errors"] = merged_errors
    # keep meta, strings, errors in that order
    ordered = {"meta": target["meta"], "strings": target["strings"],
               "errors": target["errors"]}
    for key, value in target.items():
        if key not in ordered:
            ordered[key] = value
    atomic_write(target_path, ordered)
    return target_path


def reset_key(key, locales):
    field = "strings"
    name = key
    if key.startswith("errors."):
        field, name = "errors", key[len("errors."):]
    for locale in locales:
        path = LOCALES_DIR / (locale + ".json")
        if not path.exists():
            continue
        data, _ = load_raw(path)
        section = data.get(field) if isinstance(data, dict) else None
        if isinstance(section, dict) and name in section:
            section[name] = ""
            atomic_write(path, data)


def missing(locale, stream=sys.stdout):
    source, _ = load_raw(LOCALES_DIR / "en.json")
    target_path = LOCALES_DIR / (locale + ".json")
    strings = {}
    errors_map = {}
    if target_path.exists():
        target, _ = load_raw(target_path)
        if isinstance(target, dict):
            strings = target.get("strings", {}) if isinstance(target.get("strings"), dict) else {}
            errors_map = target.get("errors", {}) if isinstance(target.get("errors"), dict) else {}
    for key, value in source.get("strings", {}).items():
        if not strings.get(key):
            print("%s = %s" % (key, json.dumps(value, ensure_ascii=False)), file=stream)
    for name, value in (source.get("errors") or {}).items():
        if not errors_map.get(name):
            print("errors.%s = %s" % (name, json.dumps(value, ensure_ascii=False)),
                  file=stream)


def main(argv=None):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")
    p_check = sub.add_parser("check")
    p_check.add_argument("locale", nargs="?")
    p_check.add_argument("--strict", action="store_true")
    p_sync = sub.add_parser("sync")
    p_sync.add_argument("locale", nargs="+")
    p_sync.add_argument("--no-prune", action="store_true")
    p_missing = sub.add_parser("missing")
    p_missing.add_argument("locale")
    p_reset = sub.add_parser("reset")
    p_reset.add_argument("key")
    p_reset.add_argument("--locale", action="append", default=[])
    args = parser.parse_args(argv)
    if args.command == "sync":
        for locale in args.locale:
            if locale not in BY_CODE:
                parser.error("unknown locale %s" % locale)
            print("synced", sync_locale(locale, prune=not args.no_prune))
        return 0
    if args.command == "missing":
        missing(args.locale)
        return 0
    if args.command == "reset":
        targets = args.locale or [i.code for i in SUPPORTED_LOCALES if i.code != "en"]
        reset_key(args.key, targets)
        return 0
    if args.command in (None, "check"):
        return 0 if check(strict=getattr(args, "strict", False),
                          only=getattr(args, "locale", None)) else 1
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())