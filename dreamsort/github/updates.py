# release comparison

from ..rules.versions import compare_versions, parse_version
from .catalog import (
    asset_family, current_platform, pick_install_asset, platform_of,
    sha256_of, usable_install_assets,
)

NONE = "unlinked"
UNKNOWN = "unknown"
NO_ASSET = "no_asset"
CURRENT = "up_to_date"
UPDATE = "update_available"
CHOICE = "needs_choice"


def pick_asset(release, want=""):
    # the asset we installed last, then the same family, then the shortest build
    return pick_install_asset(release, want)


def asset_options(candidates):
    return [{"id": str(asset.get("id") or asset.get("name") or ""),
             "name": asset.get("name") or "",
             "size": int(asset.get("size") or 0)}
            for asset in candidates]


def _candidates(github, release):
    pool = usable_install_assets(release)
    local = [asset for asset in pool
             if platform_of(asset["name"]) in ("", current_platform())]
    pool = local or pool
    want = str(github.get("asset") or "").strip()
    if not want:
        return pool
    exact = next((asset for asset in pool
                  if asset["name"].lower() == want.lower()), None)
    if exact:
        return [exact]
    family = asset_family(want)
    related = [asset for asset in pool
               if asset_family(asset["name"]) == family]
    return related or pool


def evaluate_full(record, release):
    # status, default asset and variant options when ambiguous
    github = (record or {}).get("github") or {}
    if not github.get("repo"):
        return NONE, None, []
    tag = (release or {}).get("tag") or ""
    if not tag:
        return UNKNOWN, None, []
    installed = github.get("tag") or ""
    if not installed:
        # linked after the install, so there is nothing to compare against
        return NONE, None, []
    candidates = _candidates(github, release)
    if not candidates:
        return NO_ASSET, None, []
    tag_newer = compare_versions(
        parse_version(tag), parse_version(installed)) > 0
    asset = candidates[0] if len(candidates) == 1 else pick_asset(
        release, github.get("asset", ""))
    asset = asset or candidates[0]
    record_sha = str(github.get("sha256") or "").strip().lower()
    asset_sha = sha256_of(asset)
    sha_changed = bool(record_sha and asset_sha and record_sha != asset_sha)
    record_id = int(github.get("asset_id") or 0)
    asset_id = int(asset.get("id") or 0)
    id_changed = bool(record_id and asset_id and record_id != asset_id)
    if tag_newer or sha_changed or id_changed:
        if len(candidates) > 1:
            return CHOICE, asset, asset_options(candidates)
        return UPDATE, asset, []
    return CURRENT, None, []


def evaluate(record, release):
    # status and the asset that would replace the installed copy
    status, asset, _options = evaluate_full(record, release)
    return status, asset
