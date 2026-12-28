# recomp exit code table
#
# mirrors docs/EXIT-CODES.md. A code says whose code was running, not who
# caused the crash, so descriptions stay neutral.

from .. import i18n
from ..constants import Colors

# code -> (translation id, colour attribute on Colors)
_TABLE = {
    0: ("0", "TEXT_MUTED"),
    20: ("20", "CONFLICT"),
    21: ("21", "CONFLICT"),
    22: ("22", "CONFLICT"),
    23: ("23", "CONFLICT"),
    24: ("24", "CONFLICT"),
    30: ("30", "CONFLICT"),
    31: ("31", "TEXT_MUTED"),
    1: ("1", "DRAG_HIGHLIGHT"),
    3: ("3", "CONFLICT"),
}

_UNKNOWN = ("unknown", "CONFLICT")


def label(code):
    # 0xC0000005-style Windows codes and Linux signal codes read as hex
    if code is not None and code > 128:
        return "0x%X" % code
    return str(code)


def describe(code):
    # localized title, colour, meaning for any code
    key, colour_name = _TABLE.get(code, _UNKNOWN)
    return (
        i18n.t("exit.%s.title" % key),
        getattr(Colors, colour_name),
        i18n.t("exit.%s.meaning" % key),
    )


def is_quiet(code):
    # normal exit and restart need no dialog
    return code in (0, 31)