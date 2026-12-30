# release feed: latest stable dreamSort release and its platform asset

import platform
import sys
from dataclasses import dataclass

from ..github.catalog import current_arch
from ..github.client import GitHubClient
from . import version

OWNER = "RTHKKona"
REPO = "dreamSort"
CHECKSUMS_NAME = "SHA256SUMS"
ARCH_NAMES = {"x64": "x86_64", "arm64": "arm64"}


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
    # how the name of this platform's release file ends
    arch = ARCH_NAMES.get(current_arch())
    if arch and sys.platform == "win32":
        return "-%s.exe" % arch
    if arch and sys.platform.startswith("linux"):
        return "-%s.AppImage" % arch
    raise version.VersionError("No builds for this platform: %s %s"
                               % (sys.platform, platform.machine()))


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
    for asset in assets or []:
        if str(asset.get("name") or "").endswith(key):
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
