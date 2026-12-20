# recomp exit code table
#
# mirrors docs/EXIT-CODES.md. A code says whose code was running, not who
# caused the crash, so descriptions stay neutral.

from .. import i18n
from ..constants import Colors

# code -> (translation id, colour)
_TABLE = {
    0: ("0", Colors.TEXT_MUTED),
    20: ("20", Colors.CONFLICT),
    21: ("21", Colors.CONFLICT),
    22: ("22", Colors.CONFLICT),
    23: ("23", Colors.CONFLICT),
    24: ("24", Colors.CONFLICT),
    30: ("30", Colors.CONFLICT),
    31: ("31", Colors.TEXT_MUTED),
    1: ("1", Colors.DRAG_HIGHLIGHT),
    3: ("3", Colors.CONFLICT),
}

_UNKNOWN = ("unknown", Colors.CONFLICT)


def label(code):
    # 0xC0000005-style Windows codes and Linux signal codes read as hex
    if code is not None and code > 128:
        return "0x%X" % code
    return str(code)


def describe(code):
    # localized title, colour, meaning for any code
    key, colour = _TABLE.get(code, _UNKNOWN)
    return (
        i18n.t("exit.%s.title" % key),
        colour,
        i18n.t("exit.%s.meaning" % key),
    )


def is_quiet(code):
    # normal exit and restart need no dialog
    return code in (0, 31)