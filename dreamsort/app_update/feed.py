# release feed: latest stable dreamSort release and its platform asset

import sys
from dataclasses import dataclass

from ..github.client import GitHubClient
from . import version

OWNER = "RTHKKona"
REPO = "dreamSort"
CHECKSUMS_NAME = "SHA256SUMS.txt"


@dataclass
class UpdateInfo:
    tag: str
    asset_name: str
    url: str
    size: int
    sha256: str
    html_url: str
    published_at: str
    sums_url: str = ""

    @property
    def version_text(self):
        return self.tag.lstrip("v")


def platform_key():
    # only x64 builds are published; apple silicon runs the macos-x64 build
    if sys.platform == "win32":
        return "windows-x64"
    if sys.platform.startswith("linux"):
        return "linux-x64"
    if sys.platform == "darwin":
        return "macos-x64"
    raise version.VersionError("No builds for this platform: %s" % sys.platform)


def _wanted_extension():
    key = platform_key()
    if key == "windows-x64":
        return ".exe"
    if key == "linux-x64":
        return ""
    return ".zip"


def find_asset(assets, name):
    for asset in assets or []:
        if str(asset.get("name") or "") == name:
            return asset
    return None


def _download_url(asset):
    # browser_download_url is public and needs no Accept header, which is the
    # only thing BITS and curl can both fetch
    return str(asset.get("browser_download_url")
               or asset.get("url") or "").strip()


def pick_asset(assets):
    key = platform_key()
    extension = _wanted_extension()
    for asset in assets or []:
        name = str(asset.get("name") or "")
        low = name.lower()
        if key not in low:
            continue
        if key == "linux-x64":
            # DE-style raw ELF: the only Linux app asset with no suffix
            if low.endswith(key):
                return asset
            continue
        if low.endswith(extension):
            return asset
    return None


def _digest_hex(asset):
    # GitHub asset digest looks like "sha256:..."
    digest = str(asset.get("digest") or "").strip()
    if digest.lower().startswith("sha256:"):
        return digest.split(":", 1)[1].strip().lower()
    return ""


def evaluate(release, current, skipped=""):
    # pure logic, no network
    if not isinstance(release, dict):
        return None
    if release.get("prerelease") or release.get("draft"):
        return None
    tag = str(release.get("tag") or "").strip()
    if not version.is_stable_tag(tag):
        return None
    if version.compare(tag, current) <= 0:
        return None
    if skipped:
        if version.compare(tag, version.parse_version(skipped)) == 0:
            return None
    asset = pick_asset(release.get("assets") or [])
    if not asset or not _download_url(asset):
        return None
    sums = find_asset(release.get("assets") or [], CHECKSUMS_NAME)
    return UpdateInfo(
        tag=tag,
        asset_name=str(asset.get("name") or ""),
        url=_download_url(asset),
        size=int(asset.get("size") or 0),
        sha256=_digest_hex(asset),
        html_url=str(release.get("html_url") or ""),
        published_at=str(release.get("published_at") or ""),
        sums_url=_download_url(sums) if sums else "",
    )


def fetch_update(token="", force=False, skipped=""):
    client = GitHubClient(str(token or ""))
    release, _meta = client.latest_release(OWNER, REPO, force=force)
    return evaluate(release, version.current_tuple(), skipped)
