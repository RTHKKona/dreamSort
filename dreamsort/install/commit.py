# backup-swap-commit

import json
import os
import shutil

from ..helpers.layout import sanitize_name
from ..storage.atomic import atomic_write_json, _remove_quietly

STAGING_PREFIX = "ds_drop_"
BACKUP_SUFFIX = ".ds_bak"
JOURNAL_NAME = ".dreamsort_commit.json"
SIDECAR_NAME = ".dreamsort.json"


def _journal_path(target_dir):
    return os.path.join(target_dir, JOURNAL_NAME)


def _write_journal(target_dir, payload):
    atomic_write_json(_journal_path(target_dir), payload)


def _clear_journal(target_dir):
    _remove_quietly(_journal_path(target_dir))


def _drop_tree(path):
    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)
    elif os.path.exists(path):
        _remove_quietly(path)


def write_sidecar(mod_dir, record):
    # per-mod record that follows the folder around
    if not record:
        return
    atomic_write_json(os.path.join(mod_dir, SIDECAR_NAME), record)


def commit_mod(source, target_dir, dest_name, record=None, preserve_name=False):
    # swap the old mod out only after the new one is staged
    if not os.path.isdir(source):
        raise FileNotFoundError("Staged mod folder not found: %s" % source)
    if preserve_name:
        if (not dest_name or dest_name in (".", "..")
                or os.path.basename(dest_name) != dest_name):
            raise ValueError("Invalid existing mod folder name")
    else:
        dest_name = sanitize_name(dest_name)
    os.makedirs(target_dir, exist_ok=True)
    destination = os.path.join(target_dir, dest_name)
    if preserve_name and not os.path.isdir(destination):
        raise FileNotFoundError("The mod folder to update was not found.")
    backup = destination + BACKUP_SUFFIX
    from .. import app_logging
    app_logging.info("Installing mod: %s -> %s", source, destination)

    # clear or recover a leftover backup before starting a fresh swap
    if os.path.exists(backup):
        if os.path.exists(destination):
            _drop_tree(backup)
        elif os.path.isdir(backup):
            shutil.move(backup, destination)
        else:
            _drop_tree(backup)
    if preserve_name and not os.path.isdir(destination):
        raise FileNotFoundError("The mod folder to update was not found.")

    if record:
        # write the sidecar while the new folder is still staging
        write_sidecar(source, record)

    had_destination = os.path.exists(destination)
    journal = {
        "destination": destination,
        "backup": backup if had_destination else "",
        "source": source,
    }
    journal_written = False
    backup_moved = False
    try:
        # journal first: a crash after the old folder moves is recoverable
        _write_journal(target_dir, journal)
        journal_written = True
        if had_destination:
            shutil.move(destination, backup)
            backup_moved = True
        shutil.move(source, destination)
        _clear_journal(target_dir)
        journal_written = False
        app_logging.info("Mod installed: %s", destination)
    except BaseException as exc:
        # put the old one back if we can
        app_logging.error("Mod install failed (%s); restoring %s",
                          exc, destination)
        restored = True
        if backup_moved and os.path.isdir(backup):
            _drop_tree(destination)
            restored = False
            try:
                shutil.move(backup, destination)
                restored = True
            except OSError as restore_exc:
                app_logging.error("Could not restore %s: %s",
                                  destination, restore_exc)
        elif not had_destination:
            _drop_tree(destination)
        if restored and journal_written:
            _clear_journal(target_dir)
        raise
    if backup_moved:
        _drop_tree(backup)
    return destination


def _journal_paths_ok(target_dir, destination, backup):
    # journals are internal; never follow paths outside the mods folder
    root = os.path.normcase(os.path.abspath(target_dir))

    def inside(path):
        if not isinstance(path, str) or not path:
            return False
        full = os.path.normcase(os.path.abspath(path))
        return full.startswith(root + os.sep)

    if not inside(destination):
        return False
    if backup and (not inside(backup)
                   or backup != destination + BACKUP_SUFFIX):
        return False
    return True


def recover_interrupted(target_dir):
    # undo a swap that did not finish last launch
    if not os.path.isdir(target_dir):
        return
    journal_path = _journal_path(target_dir)
    try:
        with open(journal_path, "r", encoding="utf-8") as handle:
            journal = json.load(handle)
    except (OSError, ValueError):
        return
    if not isinstance(journal, dict):
        return
    destination = journal.get("destination", "")
    backup = journal.get("backup", "")
    from .. import app_logging
    if not _journal_paths_ok(target_dir, destination, backup):
        app_logging.warning("Ignoring invalid install journal: %s",
                            journal_path)
        _clear_journal(target_dir)
        return
    app_logging.warning("Recovering interrupted install: %s", target_dir)
    if backup and os.path.isdir(backup):
        _drop_tree(destination)
        if os.path.exists(destination):
            # keep the backup and journal for the next attempt
            app_logging.error("Could not clear %s while recovering %s",
                              destination, backup)
            return
        try:
            shutil.move(backup, destination)
        except OSError as exc:
            app_logging.error("Could not restore %s: %s", destination, exc)
            return
    # without a backup the destination is either the old intact folder or
    # the completed new one, so keep it and just clear the journal
    _clear_journal(target_dir)


def sweep_dir(target_dir):
    # drop old staging and backup leftovers
    if not os.path.isdir(target_dir):
        return
    recover_interrupted(target_dir)
    journal_active = os.path.exists(_journal_path(target_dir))
    from .. import app_logging
    try:
        names = os.listdir(target_dir)
    except OSError:
        return
    for name in names:
        full = os.path.join(target_dir, name)
        if name.endswith(BACKUP_SUFFIX):
            destination = full[:-len(BACKUP_SUFFIX)]
            if not os.path.exists(destination) and os.path.isdir(full):
                # orphan backup from an interrupted swap: restore, never drop
                try:
                    shutil.move(full, destination)
                    app_logging.warning("Restored orphaned mod backup: %s",
                                        destination)
                except OSError as exc:
                    app_logging.error("Could not restore %s: %s",
                                      destination, exc)
                continue
            if not journal_active:
                _drop_tree(full)
        elif name.startswith(STAGING_PREFIX):
            _drop_tree(full)


def is_scratch_name(name):
    # staging, backup or dotfile the scanners should skip
    return (name.startswith(STAGING_PREFIX) or name.endswith(BACKUP_SUFFIX)
            or name.startswith("."))
