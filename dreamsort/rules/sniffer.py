# Forge requirement triage
#
# The Switch loader is a real prerequisite on CFW and the emulators, but
# Recomp links its own copy, so a manifest asking for it there is stale
# metadata rather than a missing mod. One place decides which is which:
# store drops the entry, the details sheet explains why.

from .forge import FORGE_ID

PROVIDED = "provided"     # the port ships its own loader
REQUIRED = "required"     # game trees load Forge as a mod
UNKNOWN = "unknown"       # no content family, so nothing is assumed

# a ref may arrive as an id, a bare name, or the plugin file name
_FORGE_NAMES = ("forge",)


def _tail(ref):
    # last path segment, without an option suffix or a file extension
    text = str(ref or "").strip().split("#", 1)[0].replace("\\", "/")
    tail = text.rsplit("/", 1)[-1].casefold().strip()
    if tail.endswith(".nro"):
        tail = tail[:-4]
    return tail


def is_forge(ref):
    return _tail(ref) in _FORGE_NAMES


def canonical(ref):
    # every Forge spelling resolves to the upstream id
    return FORGE_ID if is_forge(ref) else str(ref)


def expectation(target):
    # target is a content family from store.target_for_mode
    if target == "recomp":
        return PROVIDED
    if target == "game":
        return REQUIRED
    return UNKNOWN


def hides(ref, target):
    # no Forge entry carries meaning where the port provides it
    return expectation(target) == PROVIDED and is_forge(ref)


def _constraint(entry):
    if isinstance(entry, dict):
        entry = entry.get("version", entry.get("constraint", "*"))
    return str(entry or "*").strip() or "*"


def audit(entries, target):
    # one finding per Forge entry: what was asked, what it means here
    findings = []
    for ref, entry in (entries or {}).items():
        if not is_forge(ref):
            continue
        constraint = _constraint(entry)
        asked = "" if constraint in ("", "*") else " " + constraint
        state = expectation(target)
        if state == PROVIDED:
            message = ("Forge%s is built into the Recomp, so the requirement "
                       "is ignored." % asked)
        elif state == REQUIRED:
            message = ("Forge%s is a real prerequisite on CFW Switch, "
                       "Ryujinx and Eden." % asked)
        else:
            message = ("Forge%s is a prerequisite, but this mode does not "
                       "name a content family." % asked)
        findings.append({"ref": FORGE_ID, "declared": ref,
                         "constraint": constraint, "kind": state,
                         "message": message})
    return findings
