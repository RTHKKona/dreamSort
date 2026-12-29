# update payload: backend dispatch, resume, sha256 verification

import hashlib
import os
import urllib.error
import urllib.request

from ..network import https_context
from . import jobs, settings, transfer

CHUNK = 64 * 1024
MAX_ATTEMPTS = 2
USER_AGENT = "dreamSort-updater"


class UpdateVerificationError(Exception):
    pass


def hash_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def verify_file(path, expected_sha256, expected_size=0):
    # fail closed: a bad hash or size means the payload never gets applied
    if expected_size and os.path.getsize(path) != expected_size:
        raise UpdateVerificationError(
            "Downloaded file size does not match the release.")
    actual = hash_sha256(path)
    if actual.lower() != expected_sha256.lower():
        raise UpdateVerificationError(
            "SHA-256 mismatch; the downloaded file was not applied.")
    return actual


def _checksum_from_sums(sums_url, asset_name):
    request = urllib.request.Request(
        sums_url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30,
                                context=https_context()) as response:
        text = response.read().decode("utf-8", errors="replace")
    for line in text.splitlines():
        # "<hex>  <name>"
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[1].strip().lstrip("*") == asset_name:
            return parts[0].strip().lower()
    return ""


def _resolve_checksum(update):
    if update.sha256:
        return update.sha256
    if update.sums_url:
        return _checksum_from_sums(update.sums_url, update.asset_name)
    # no checksum anywhere: refuse rather than install an unverified payload
    raise UpdateVerificationError(
        "No SHA-256 is published for this release; refusing to install.")


def _resumable(update, part, expected_sha256):
    # only continue a part file this same release already wrote
    try:
        if os.path.getsize(part) <= 0:
            return False
    except OSError:
        return False
    return jobs.matches(update.tag, update.url, expected_sha256)


def _discard_part(path):
    try:
        os.remove(path)
    except OSError:
        pass


def download_asset(update, progress=None, cancel_event=None,
                   dest_dir=None, backend=None):
    expected_sha256 = _resolve_checksum(update)
    directory = dest_dir or settings.cache_dir()
    os.makedirs(directory, exist_ok=True)
    dest = os.path.join(directory, update.asset_name)
    part = dest + ".part"
    resume = _resumable(update, part, expected_sha256)
    jobs.remember(update.tag, update.url, expected_sha256, dest)
    last_error = None
    for attempt in range(MAX_ATTEMPTS):
        # a resume is only worth one shot; then start clean
        use_resume = resume and attempt == 0
        try:
            transfer.fetch(update.url, part, update.size, progress,
                           cancel_event, backend=backend, resume=use_resume)
            try:
                verify_file(part, expected_sha256, update.size)
            except UpdateVerificationError:
                # a bad resumed part is retried once from scratch
                _discard_part(part)
                if use_resume:
                    jobs.clear(update.tag)
                    resume = False
                    continue
                jobs.clear(update.tag)
                raise
            os.replace(part, dest)
            jobs.clear(update.tag)
            return dest
        except transfer.TransferCancelled:
            raise UpdateVerificationError("Download canceled.")
        except UpdateVerificationError:
            raise
        except transfer.TransferError as exc:
            last_error = exc
            resume = False
        except (urllib.error.URLError, OSError) as exc:
            last_error = exc
            resume = False
    raise UpdateVerificationError("Download failed: %s" % last_error)
