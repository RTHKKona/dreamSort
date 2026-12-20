# integer-count plural categories for the locales we ship

from __future__ import annotations


def plural_category(locale: str, count) -> str:
    code = (locale or "en").replace("_", "-").lower()
    if code.startswith(("zh", "ko", "ja")):
        return "other"
    try:
        number = abs(int(count))
    except (TypeError, ValueError):
        return "other"
    if code.startswith("fr"):
        return "one" if number in (0, 1) else "other"
    return "one" if number == 1 else "other"


def required_categories(locale: str) -> tuple[str, ...]:
    code = (locale or "en").replace("_", "-").lower()
    if code.startswith(("zh", "ko", "ja")):
        return ("other",)
    return ("one", "other")