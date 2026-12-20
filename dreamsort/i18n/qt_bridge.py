# Qt's own translations for standard buttons and dialog chrome

from __future__ import annotations

import sys
from pathlib import Path

from .locales import BY_CODE, DEFAULT_LOCALE, normalize_locale

_translator = None


def translation_dirs() -> list[Path]:
    dirs: list[Path] = []
    try:
        from PySide6.QtCore import QLibraryInfo
        path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if path:
            dirs.append(Path(path))
    except Exception:
        pass
    if getattr(sys, "frozen", False):
        root = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        dirs.extend((root / "qt_translations", root / "PySide6" / "translations"))
    return dirs


def install_qt_translations(app, code=None, parent=None):
    global _translator
    if app is None:
        return False
    if _translator is not None:
        try:
            app.removeTranslator(_translator)
        except Exception:
            pass
        _translator = None
    normalized = normalize_locale(code) or DEFAULT_LOCALE
    info = BY_CODE.get(normalized, BY_CODE[DEFAULT_LOCALE])
    if info.code == DEFAULT_LOCALE:
        return False
    from PySide6.QtCore import QTranslator
    qm = "qtbase_%s.qm" % info.qt_locale
    translator = QTranslator(parent if parent is not None else app)
    for folder in translation_dirs():
        if translator.load(qm, str(folder)):
            app.installTranslator(translator)
            _translator = translator
            return True
    return False