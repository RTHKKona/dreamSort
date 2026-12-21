# supported languages and locale negotiation

from __future__ import annotations

import locale as _locale
from dataclasses import dataclass


@dataclass(frozen=True)
class LocaleInfo:
    code: str
    name: str
    qt_locale: str
    enabled: bool = True


# alphabetical by code with English pinned first
SUPPORTED_LOCALES = (
    LocaleInfo("en", "English", "en"),
    LocaleInfo("de", "Deutsch", "de"),
    LocaleInfo("es", "Español", "es"),
    LocaleInfo("fr", "Français", "fr"),
    LocaleInfo("ja", "日本語", "ja_JP"),
    LocaleInfo("ko", "한국어", "ko"),
    LocaleInfo("pt-BR", "Português (Brasil)", "pt_BR"),
    LocaleInfo("zh-Hans", "简体中文", "zh_CN"),
    LocaleInfo("zh-Hant", "繁體中文", "zh_TW"),
)

BY_CODE = {info.code: info for info in SUPPORTED_LOCALES}
DEFAULT_LOCALE = "en"


def normalize_locale(tag) -> str:
    raw = str(tag or "").strip().replace("_", "-")
    if not raw:
        return ""
    parts = [part for part in raw.split("-") if part]
    if not parts:
        return ""
    language = parts[0].lower()
    if language == "zh":
        rest = parts[1:]
        lowered = [part.lower() for part in rest]
        if (any(part in ("hant", "tw", "hk", "mo") for part in lowered)
                or any("hant" in part for part in lowered)):
            return "zh-Hant"
        return "zh-Hans"
    exact = "-".join([language] + [part.lower() for part in parts[1:]])
    for info in SUPPORTED_LOCALES:
        if info.code.lower() == exact:
            return info.code
    for info in SUPPORTED_LOCALES:
        if info.code.lower() == language:
            return info.code
    # regionless or foreign-region tags fall back to the shipped variant
    for info in SUPPORTED_LOCALES:
        if info.code.lower().split("-", 1)[0] == language:
            return info.code
    return ""


def system_ui_languages() -> list[str]:
    try:
        from PySide6.QtCore import QLocale
        return list(QLocale.system().uiLanguages())
    except Exception:
        pass
    try:
        value = _locale.getlocale()[0] or ""
    except Exception:
        value = ""
    return [value] if value else []


def resolve_system_locale(languages=None) -> str:
    candidates = list(languages) if languages is not None else system_ui_languages()
    for tag in candidates:
        code = normalize_locale(tag)
        if code and BY_CODE[code].enabled:
            return code
    return DEFAULT_LOCALE


def resolve_preference(preference, languages=None) -> str:
    raw = str(preference or "auto").strip()
    if raw and raw.lower() != "auto":
        normalized = normalize_locale(raw)
        if normalized and BY_CODE[normalized].enabled:
            return normalized
    return resolve_system_locale(languages)


def language_name(code) -> str:
    normalized = normalize_locale(code)
    if normalized:
        return BY_CODE[normalized].name
    return DEFAULT_LOCALE


def enabled_locales() -> list[LocaleInfo]:
    return [info for info in SUPPORTED_LOCALES if info.enabled]


def qt_locale_name(code) -> str:
    normalized = normalize_locale(code)
    return BY_CODE[normalized or DEFAULT_LOCALE].qt_locale