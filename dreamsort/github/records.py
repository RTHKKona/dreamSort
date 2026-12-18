# sidecar extras for a github source

import time

from ..gamebanana.links import read_record, update_record, write_record


def source(record):
    github = (record or {}).get("github") or {}
    if not github.get("owner") or not github.get("repo"):
        return None
    return github


def link(mod_dir, owner, repo, tag="", asset=""):
    # adds the source and keeps whatever gamebanana fields are there
    record = read_record(mod_dir) or {}
    record["github"] = {
        "owner": owner,
        "repo": repo,
        "tag": tag or "",
        "asset": asset or "",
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
    old = update_record(mod_dir) or {}
    for key, value in old.items():
        if key.startswith("gb_") and key not in record:
            record[key] = value
    if old.get("trimmed") and not record.get("trimmed"):
        record["trimmed"] = old["trimmed"]
    return record
