# manifest filenames, one place

PRIMARY_MANIFEST_NAME = "manifest_dreamsort.json"
ROOT_MANIFEST_NAMES = (
    PRIMARY_MANIFEST_NAME, "manifest.json", "manifest.txt")
# read priority: the preferred root names first, then the looser author names
READ_ORDER = ROOT_MANIFEST_NAMES + (
    "mod.txt", "info.txt", "mod.json", "info.json", "plugin.json")


def is_manifest_name(name):
    # the file name only, so a nested manifest still matches
    base = str(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    return base.casefold() in ROOT_MANIFEST_NAMES


def is_root_manifest(relative):
    # a manifest at the mod root, not a nested file
    normalized = str(relative or "").replace("\\", "/")
    return (bool(normalized) and "/" not in normalized
            and is_manifest_name(normalized))
