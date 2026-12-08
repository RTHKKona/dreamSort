# version parsing and comparison

import re

from ..constants import VERSION

_STABLE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_TAG = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


class VersionError(ValueError):
    pass


def parse_version(text):
    # X.Y.Z tuple, leading v optional
    match = _STABLE.match(str(text or "").strip())
    if not match:
        raise VersionError("Bad version: %r" % text)
    return tuple(int(part) for part in match.groups())


def is_stable_tag(tag):
    # v7.4.0 yes; v7.4.0-build.12 no
    return bool(_STABLE.match(str(tag or "").strip()))


def current_tuple():
    return parse_version(VERSION)


def compare(a, b):
    # -1 older, 0 equal, 1 newer
    ta = a if isinstance(a, tuple) else parse_version(a)
    tb = b if isinstance(b, tuple) else parse_version(b)
    if ta < tb:
        return -1
    if ta > tb:
        return 1
    return 0


def is_newer(tag):
    # any tag carrying a version above the running one
    match = _TAG.match(str(tag or "").strip())
    if not match:
        return False
    return compare(tuple(int(part) for part in match.groups()),
                   current_tuple()) > 0
