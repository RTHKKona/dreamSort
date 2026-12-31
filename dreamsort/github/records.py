# sidecar extras for a github source

import time

from ..gamebanana.links import read_record, write_record
from ..rules.versions import compare_versions, parse_version
from .urls import parse_repo


def source(record):
    github = (record or {}).get("github") or {}
    if not github.get("owner") or not github.get("repo"):
        return None
    return github


def manifest_source(manifest):
    # repo declared by a mod manifest, version as the installed tag
    manifest = manifest or {}
    parsed = parse_repo(manifest.get("github_url"))
    if not parsed:
        return None
    tag = str(manifest.get("version") or parsed.get("tag") or "").strip()
    return {"owner": parsed["owner"], "repo": parsed["repo"],
            "tag": tag, "asset": ""}


def with_manifest(record, manifest=None):
    # sidecar link wins; otherwise fall back to the manifest GitHub link
    data = dict(record or {})
    github = source(data)
    if github:
        if not github.get("tag"):
            tag = str((manifest or {}).get("version") or "").strip()
            if tag:
                data["github"] = dict(github, tag=tag)
        return data
    manifest_github = manifest_source(manifest)
    if manifest_github:
        data["github"] = manifest_github
    return data


def link(mod_dir, owner, repo, tag="", asset="", asset_id=0, sha256=""):
    # adds the source and keeps whatever gamebanana fields are there
    record = read_record(mod_dir) or {}
    record["github"] = {
        "owner": owner,
        "repo": repo,
        "tag": tag or "",
        "asset": asset or "",
        "asset_id": int(asset_id or 0),
        "sha256": str(sha256 or "").lower(),
        "linked_at": int(time.time()),
    }
    write_record(mod_dir, record)
    return record


def unlink(mod_dir):
    record = read_record(mod_dir)
    if not record or not record.get("github"):
        return False
    record.pop("github")
    write_record(mod_dir, record)
    return True


def keep_gamebanana(mod_dir, record):
    # the install rewrites the sidecar, so carry every gb field over
    old = read_record(mod_dir) or {}
    for key, value in old.items():
        if key.startswith("gb_") and key not in record:
            record[key] = value
    if record.get("gb_mod_id"):
        # these files came from GitHub, so GameBanana is compared by version:
        # its upload of this same release is not another update
        record["gb_manifest_version"] = record.get("version") or ""
    if old.get("trimmed") and not record.get("trimmed"):
        record["trimmed"] = old["trimmed"]
    return record


def after_gamebanana(github, version):
    # an update from GameBanana moves the link along, so GitHub does not
    # offer the same version a second time
    if compare_versions(parse_version(version),
                        parse_version(github.get("tag"))) > 0:
        return dict(github, tag=str(version))
    return github
