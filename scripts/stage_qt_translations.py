#!/usr/bin/env python3
# stage Qt base translation files for the locales dreamSort ships
import pathlib
import shutil
import sys

CODES = ("zh_CN", "zh_TW", "es", "fr", "de", "ko", "pt_BR", "ja")


def main():
    target = pathlib.Path(sys.argv[1] if len(sys.argv) > 1
                          else "build/qt_translations")
    target.mkdir(parents=True, exist_ok=True)
    try:
        from PySide6.QtCore import QLibraryInfo
        source = pathlib.Path(
            QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
    except Exception as exc:
        print("Qt translations unavailable: %s" % exc)
        return 0
    copied = 0
    for code in CODES:
        name = "qtbase_%s.qm" % code
        candidate = source / name
        if candidate.is_file():
            shutil.copy2(candidate, target / name)
            copied += 1
    print("staged %d Qt translation file(s) from %s" % (copied, source))
    return 0


if __name__ == "__main__":
    sys.exit(main())