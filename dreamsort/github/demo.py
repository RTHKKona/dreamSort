# offline demo for the github tab of the mod downloader
#
# Uses the same debug switch as the GameBanana bootleg catalog: fake releases
# shaped like real api payloads (markdown notes, prereleases, asset digests)
# with covers drawn in code and archives served from a loopback HTTP server.

import gzip
import hashlib
import io
import json
import random
import tarfile
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPen,
)

from ..rules.manifest import CURRENT_MANIFEST_VERSION
from .client import GitHubClient, GitHubError, parse_release

ZIP_DATE = (2026, 1, 1, 0, 0, 0)
COVER_WIDTH, COVER_HEIGHT = 720, 420
_RENDER_LOCK = threading.Lock()
_CLIENT = None
_CLIENT_LOCK = threading.Lock()

_REPOS = {
    "fexty12573/forge": {
        "owner": "Fexty12573",
        "repo": "forge",
        "releases": [
            {
                "tag": "v2.2.0-rc1-bootleg",
                "name": "Forge 2.2.0 RC1 (Bootleg Demo)",
                "published_at": "2026-12-19T09:00:00Z",
                "prerelease": True,
                "body": (
                    "## Forge 2.2.0 RC1 (Bootleg Preview)\n\n"
                    "- Experimental **auto-tax-removal** for Great Jaggi\n"
                    "- Only shows up when \"Include prereleases\" is ticked\n"
                    "- Might turn your Palicoes into accountants\n"
                ),
                "assets": [
                    {"name": "Forge-2.2.0-rc1-mods.zip", "kind": "mod",
                     "plugin": True},
                    {"name": "Forge-2.2.0-rc1-checksums.txt", "kind": "sums"},
                ],
            },
            {
                "tag": "v2.1.0-bootleg",
                "name": "Forge 2.1.0 (Bootleg Demo)",
                "published_at": "2026-12-12T10:00:00Z",
                "prerelease": False,
                "body": (
                    "## Forge 2.1.0 (Offline Bootleg Demo)\n\n"
                    "Bootleg release used to QA the downloader without GitHub.\n\n"
                    "- New **bootleg plugin loader** with hot reload\n"
                    "- `forge_demo.nro` counts every Jaggi you failed to carve\n"
                    "- Fixed the crash when three Palicoes sneeze at once\n\n"
                    "## Install\n\n"
                    "Grab `Forge-2.1.0-mods.zip` and let dreamSort install it.\n"
                ),
                "assets": [
                    {"name": "Forge-2.1.0-mods.zip", "kind": "mod",
                     "plugin": True, "filler": 180000},
                    {"name": "Forge-2.1.0-icons.zip", "kind": "extras"},
                    {"name": "Forge-2.1.0-installer.exe", "kind": "raw"},
                    {"name": "Forge-2.1.0-update-installer-only.zip",
                     "kind": "bundle"},
                    {"name": "Forge-2.1.0-checksums.txt", "kind": "sums"},
                ],
            },
            {
                "tag": "v2.0.4-bootleg",
                "name": "Forge 2.0.4 (Bootleg Demo)",
                "published_at": "2026-09-03T08:30:00Z",
                "prerelease": False,
                "body": (
                    "## Forge 2.0.4 (Offline Bootleg Demo)\n\n"
                    "Older bootleg release so the list and sorting have "
                    "history.\n\n"
                    "- Legacy loader, no hot reload\n"
                    "- Still crashes when three Palicoes sneeze\n"
                ),
                "assets": [
                    {"name": "Forge-2.0.4-mods.zip", "kind": "mod",
                     "plugin": True},
                    {"name": "Forge-2.0.4-installer.exe", "kind": "raw"},
                ],
            },
        ],
    },
    "rthkkona/dreamsort": {
        "owner": "RTHKKona",
        "repo": "dreamSort",
        "releases": [
            {
                "tag": "v7.6.0-bootleg",
                "name": "dreamSort v7.6.0 (Bootleg Demo)",
                "published_at": "2026-12-15T12:00:00Z",
                "prerelease": False,
                "body": (
                    "## dreamSort v7.6.0 (Offline Bootleg Demo)\n\n"
                    "Not a real dreamSort build: a bootleg QA release.\n\n"
                    "- **Portable folder** options for Windows, Linux and "
                    "macOS\n"
                    "- Installers are saved, never run\n"
                    "- `SHA256SUMS.txt` lists the same digests the downloader "
                    "checks\n"
                ),
                "assets": [
                    {"name": "dreamSort-v7.6.0-windows-x64.exe", "kind": "raw",
                     "filler": 900000},
                    {"name": "dreamSort-v7.6.0-linux-x64.tar.gz",
                     "kind": "tar.gz", "filler": 150000},
                    {"name": "dreamSort-v7.6.0-macos-x64.zip",
                     "kind": "appzip", "filler": 150000},
                    {"name": "SHA256SUMS.txt", "kind": "sums"},
                ],
            },
            {
                "tag": "v7.5.0-bootleg",
                "name": "dreamSort v7.5.0 (Bootleg Demo)",
                "published_at": "2026-10-24T12:00:00Z",
                "prerelease": False,
                "body": (
                    "## dreamSort v7.5.0 (Offline Bootleg Demo)\n\n"
                    "Older bootleg build for the release history.\n\n"
                    "- Same layout as 7.6.0, one version behind\n"
                ),
                "assets": [
                    {"name": "dreamSort-v7.5.0-windows-x64.exe", "kind": "raw"},
                    {"name": "dreamSort-v7.5.0-linux-x64.tar.gz",
                     "kind": "tar.gz", "filler": 150000},
                    {"name": "SHA256SUMS.txt", "kind": "sums"},
                ],
            },
        ],
    },
    "scrimas/mhgu-definitive-edition": {
        "owner": "Scrimas",
        "repo": "MHGU-Definitive-Edition",
        "releases": [
            {
                "tag": "v6.0.1-bootleg",
                "name": "MHGU Definitive Edition 6.0.1 (Bootleg Demo)",
                "published_at": "2026-11-20T16:45:00Z",
                "prerelease": False,
                "body": (
                    "# MHGU Definitive Edition 6.0.1 (Offline Bootleg Demo)\n\n"
                    "The bootleg balance patch: **every monster is now "
                    "slightly rounder**.\n\n"
                    "- Added 40 quests that are just Great Maccao in a hat\n"
                    "- Palicoes now critique your dodges\n"
                    "- Fixed the Hyper Silver Rathalos rent ledger\n\n"
                    "Install `Zip-MHGU-Definitive-Edition-6.0.1-all-in-one.zip` "
                    "to try it.\n"
                ),
                "assets": [
                    {"name": "Zip-MHGU-Definitive-Edition-6.0.1-all-in-one.zip",
                     "kind": "mod", "filler": 420000},
                    {"name": "Zip-MHGU-Definitive-Edition-6.0.1-icons.zip",
                     "kind": "extras"},
                    {"name": "Zip-update-6.0.0-to-6.0.1-installer-only.zip",
                     "kind": "bundle"},
                    {"name": "MHGU-Definitive-Edition-Installer-6.0.1-x86_64.exe",
                     "kind": "raw"},
                    {"name": "mod.json", "kind": "json"},
                    {"name": "SHA256SUMS-6.0.1.txt", "kind": "sums"},
                ],
            },
            {
                "tag": "v6.0.0-bootleg",
                "name": "MHGU Definitive Edition 6.0.0 (Bootleg Demo)",
                "published_at": "2026-10-02T11:00:00Z",
                "prerelease": False,
                "body": (
                    "# MHGU Definitive Edition 6.0.0 (Offline Bootleg Demo)\n\n"
                    "Older bootleg release kept around for the history.\n\n"
                    "- The rounder monsters patch before the hotfix\n"
                ),
                "assets": [
                    {"name": "Zip-MHGU-Definitive-Edition-6.0.0-all-in-one.zip",
                     "kind": "mod"},
                    {"name": "MHGU-Definitive-Edition-Installer-6.0.0-x86_64.exe",
                     "kind": "raw"},
                    {"name": "SHA256SUMS-6.0.0.txt", "kind": "sums"},
                ],
            },
        ],
    },
}


def _slug(text):
    cleaned = "".join(ch if ch.isalnum() else "-" for ch in str(text).lower())
    while "--" in cleaned:
        cleaned = cleaned.replace("--", "-")
    return cleaned.strip("-") or "mod"


def _filler(size, *seed_parts):
    rng = random.Random(":".join(str(part) for part in seed_parts))
    return rng.randbytes(int(size))


def _page_url(repo, tag):
    return "https://github.com/%s/%s/releases/tag/%s" % (
        repo["owner"], repo["repo"], tag)


def _readme(repo, release, name):
    lines = [
        "DREAMSORT OFFLINE DEMO RELEASE",
        "Repository: %s/%s" % (repo["owner"], repo["repo"]),
        "Release: %s" % release["name"],
        "File: %s" % name,
        "",
        "This archive was generated locally for QA testing.",
        "",
    ]
    return "\n".join(lines).encode("utf-8")


def _zip_bytes(entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, data in entries:
            info = zipfile.ZipInfo(path, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    return buffer.getvalue()


def _mod_zip(repo, release, name, filler, plugin=False):
    slug = _slug(name.rsplit(".", 1)[0])
    manifest = {
        "manifest_version": CURRENT_MANIFEST_VERSION,
        "id": "bootleg/%s" % slug,
        "name": "%s — %s" % (repo["repo"], release["name"]),
        "authors": [repo["owner"]],
        "version": release["tag"],
        "description": "Offline bootleg demo release for %s/%s." % (
            repo["owner"], repo["repo"]),
        "page_url": _page_url(repo, release["tag"]),
    }
    entries = [("manifest.json",
                (json.dumps(manifest, ensure_ascii=False, indent=2)
                 + "\n").encode("utf-8"))]
    if plugin:
        entries.append(("romfs/nativeNX/plugins/%s.nro" % slug,
                        b"NRO0" + _filler(2048, slug, "nro")))
    base = "romfs/data/bootleg/%s/" % slug
    entries.append((base + "readme.txt", _readme(repo, release, name)))
    entries.append((base + "payload.bin", _filler(384, slug, "payload")))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, data in entries:
            info = zipfile.ZipInfo(path, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
        if filler:
            info = zipfile.ZipInfo(base + "textures_4k.bin",
                                   date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, _filler(filler, repo["repo"], name))
    return buffer.getvalue()


def _icon_png(repo):
    size = 64
    image = QImage(size, size, QImage.Format_RGB32)
    hue = int(hashlib.md5(repo["repo"].encode("utf-8")).hexdigest()[:4],
              16) % 360
    image.fill(QColor.fromHsv(hue, 160, 120))
    painter = QPainter(image)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(255, 235, 205, 210))
    painter.drawRoundedRect(QRectF(14, 14, 36, 36), 8.0, 8.0)
    painter.end()
    return _png(image)


def _tar_gz(name, payload, filler):
    # gzip mtime 0 and tar mtime 0 keep the archive bytes deterministic
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as archive:
            license_text = b"Offline bootleg demo build. Not a real release.\n"
            for path, data, mode in (
                    ("LICENSE", license_text, 0o644),
                    (name, payload, 0o755)):
                info = tarfile.TarInfo(name=path)
                info.size = len(data)
                info.mode = mode
                info.mtime = 0
                archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def _asset_bytes(repo, release, spec):
    name = spec["name"]
    kind = spec.get("kind") or "raw"
    low = name.lower()
    filler = int(spec.get("filler") or 0)
    if kind == "mod":
        return _mod_zip(repo, release, name, filler,
                        plugin=bool(spec.get("plugin")))
    if kind == "extras":
        return _zip_bytes([
            ("icons/bootleg-icon.png", _icon_png(repo)),
            ("icons/readme.txt",
             b"Extras (not installable): icons and stickers for the demo.\n"),
        ])
    if kind == "bundle":
        return _zip_bytes([
            ("readme.txt",
             b"Installer update bundle. Only the installer can use this.\n"),
        ])
    if kind == "json":
        return (json.dumps({
            "name": release["name"],
            "tag": release["tag"],
            "bootleg": True,
            "note": "Offline demo metadata file.",
        }, indent=2) + "\n").encode("utf-8")
    if kind == "tar.gz":
        payload = b"\x7fELF" + _filler(filler or 120000, repo["repo"], name)
        return _tar_gz("dreamSort", payload, filler)
    if kind == "appzip":
        binary = b"\xcf\xfa\xed\xfe" + _filler(
            filler or 120000, repo["repo"], name)
        return _zip_bytes([
            ("dreamSort.app/Contents/Info.plist",
             b"<plist><dict><key>CFBundleName</key><string>dreamSort"
             b" Bootleg Demo</string></dict></plist>\n"),
            ("dreamSort.app/Contents/MacOS/dreamSort", binary),
        ])
    # raw installers, disc images and other single files
    if low.endswith(".exe"):
        head = b"MZ\x90\x00dreamSort offline demo stub\n"
    elif low.endswith(".dmg"):
        head = b"BOOTLEG-DMG\n"
    else:
        head = b"DREAMSORT-OFFLINE-BOOTLEG\n"
    return head + _filler(filler or 2048, repo["repo"], name)


def _asset_id(repo, release, spec):
    text = "%s/%s@%s|%s" % (repo["owner"], repo["repo"], release["tag"],
                            spec["name"])
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:12]


def _generic_repo(owner, repo):
    # custom repositories get one predictable bootleg release
    return {
        "owner": owner,
        "repo": repo,
        "releases": [
            {
                "tag": "v1.0.0-bootleg",
                "name": "%s 1.0.0 (Offline Bootleg Demo)" % repo,
                "published_at": "2026-10-01T12:00:00Z",
                "prerelease": False,
                "body": (
                    "## %s (Offline Bootleg Demo)\n\n"
                    "No real repository data for `%s/%s`, so this bootleg "
                    "release stands in.\n\n"
                    "- One installable mod archive\n"
                    "- Checksums file is metadata and stays hidden\n"
                    % (repo, owner, repo)
                ),
                "assets": [
                    {"name": "%s-1.0.0-bootleg.zip" % repo, "kind": "mod"},
                    {"name": "SHA256SUMS.txt", "kind": "sums"},
                ],
            },
        ],
    }


def _wrap(text, metrics, max_width, max_lines):
    words = str(text or "").split()
    lines, line = [], ""
    truncated = False
    for word in words:
        trial = (line + " " + word).strip()
        if not line or metrics.horizontalAdvance(trial) <= max_width:
            line = trial
            continue
        lines.append(line)
        line = word
        if len(lines) == max_lines:
            truncated = True
            line = ""
            break
    if line and len(lines) < max_lines:
        lines.append(line)
    elif line:
        truncated = True
    if not lines:
        lines = [""]
    if truncated:
        lines[-1] = lines[-1] + "\u2026"
    return lines


def _png(image):
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def _elide(text, font, max_width):
    metrics = QFontMetrics(font)
    return metrics.elidedText(str(text or ""), Qt.ElideRight, int(max_width))


def _render_cover(repo, releases):
    # release cover drawn in code: "OFFLINE DEMO RELEASE" card per repo
    width, height = COVER_WIDTH, COVER_HEIGHT
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(QColor(30, 30, 30))
    key = "%s/%s" % (repo["owner"], repo["repo"])
    hue = int(hashlib.md5(key.encode("utf-8")).hexdigest()[:4], 16) % 360
    stable = [release for release in releases
              if not release.get("prerelease")]
    latest = (stable or releases or [{}])[0].get("tag") or ""
    asset_count = sum(len(release.get("assets") or [])
                      for release in releases)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    gradient = QLinearGradient(0, 0, width, height)
    gradient.setColorAt(0.0, QColor.fromHsv(hue, 140, 92))
    gradient.setColorAt(1.0, QColor.fromHsv((hue + 46) % 360, 190, 38))
    painter.fillRect(0, 0, width, height, gradient)

    painter.save()
    painter.translate(width / 2.0, height / 2.0)
    painter.rotate(-14)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(255, 255, 255, 22))
    for offset in range(-520, 540, 104):
        painter.drawRect(offset, -340, 38, 680)
    painter.restore()

    card = QRectF(36, 36, width - 72, height - 72)
    painter.setBrush(QColor(0, 0, 0, 80))
    painter.setPen(QPen(QColor(255, 235, 205, 180), 2.0))
    painter.drawRoundedRect(card, 18.0, 18.0)

    badge_font = QFont()
    badge_font.setPixelSize(14)
    badge_font.setBold(True)
    badge_font.setLetterSpacing(QFont.AbsoluteSpacing, 1.8)
    painter.setFont(badge_font)
    painter.setPen(QColor(255, 235, 205, 225))
    painter.drawText(QRectF(58, 52, width - 116, 24),
                     Qt.AlignLeft | Qt.AlignVCenter,
                     "OFFLINE DEMO RELEASE")
    painter.setPen(QColor(255, 183, 77))
    painter.drawText(QRectF(58, 52, width - 116, 24),
                     Qt.AlignRight | Qt.AlignVCenter,
                     "GITHUB FALLBACK")

    title_font = QFont()
    title_font.setPixelSize(36)
    title_font.setBold(True)
    painter.setFont(title_font)
    title_metrics = QFontMetrics(title_font)
    title_lines = _wrap(key, title_metrics, width - 130, 2)
    line_height = title_metrics.height()
    block = line_height * len(title_lines)
    y = (height - block) / 2.0 - 22
    painter.setPen(QColor(255, 235, 205))
    for text_line in title_lines:
        painter.drawText(QRectF(60, y, width - 120, line_height),
                         Qt.AlignHCenter | Qt.AlignVCenter, text_line)
        y += line_height

    latest_font = QFont()
    latest_font.setPixelSize(19)
    latest_font.setItalic(True)
    painter.setFont(latest_font)
    painter.setPen(QColor(255, 213, 74))
    subtitle = "Latest: %s" % latest if latest else "No stable release yet"
    painter.drawText(QRectF(60, y + 12, width - 120, 30),
                     Qt.AlignHCenter | Qt.AlignVCenter,
                     _elide(subtitle, latest_font, width - 150))

    footer_font = QFont()
    footer_font.setPixelSize(13)
    painter.setFont(footer_font)
    painter.setPen(QColor(255, 235, 205, 190))
    footer = "%d releases  \u00b7  %d assets  \u00b7  bootleg QA data" % (
        len(releases), asset_count)
    painter.drawText(QRectF(58, height - 84, width - 116, 22),
                     Qt.AlignHCenter | Qt.AlignVCenter, footer)
    painter.end()
    return _png(image)


class _DemoAssetHandler(BaseHTTPRequestHandler):
    # serves the generated release assets on loopback only
    server_version = "dreamSortDemoGitHub/1.0"

    def do_GET(self):
        data = self.server.demo_client.asset_for_path(self.path)
        if data is None:
            self.send_error(404, "Not Found")
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("ETag", '"%s"' % hashlib.md5(data).hexdigest())
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def log_message(self, *_args):
        pass


class DemoGitHubClient(GitHubClient):
    # offline stand-in for the releases api with the same parsed shapes

    is_demo = True

    def __init__(self):
        super().__init__("", timeout=5)
        self._assets = {}
        self._asset_specs = {}
        self._covers = {}
        self._releases_cache = {}
        self._lock = threading.Lock()
        self._server = None
        self._base_url = ""

    # server

    def _ensure_server(self):
        with self._lock:
            if self._base_url:
                return self._base_url
            server = ThreadingHTTPServer(("127.0.0.1", 0),
                                         _DemoAssetHandler)
            server.daemon_threads = True
            server.demo_client = self
            threading.Thread(
                target=server.serve_forever, name="dreamSortDemoGitHub",
                daemon=True).start()
            self._server = server
            self._base_url = "http://127.0.0.1:%d" % server.server_address[1]
            return self._base_url

    def close(self):
        with self._lock:
            server = self._server
            self._server = None
            self._base_url = ""
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except OSError:
                pass

    def asset_for_path(self, path):
        parts = str(path or "").split("?", 1)[0].strip("/").split("/")
        if len(parts) != 2 or parts[0] != "gh":
            return None
        asset_id = parts[1]
        with self._lock:
            data = self._assets.get(asset_id)
        if data is not None:
            return data
        entry = self._asset_specs.get(asset_id)
        if entry is None:
            return None
        repo, release, spec = entry
        data = _asset_bytes(repo, release, spec)
        with self._lock:
            self._assets[asset_id] = data
        return data

    # releases

    def _releases(self, owner, repo):
        owner, repo = str(owner or ""), str(repo or "")
        if not owner or not repo:
            raise GitHubError("No such repository or no releases yet.",
                              status=404, gone=True)
        key = ("%s/%s" % (owner, repo)).lower()
        with self._lock:
            cached = self._releases_cache.get(key)
        if cached is not None:
            return cached
        spec = _REPOS.get(key) or _generic_repo(owner, repo)
        base_url = self._ensure_server()
        parsed = []
        for release_spec in sorted(
                spec["releases"],
                key=lambda item: item.get("published_at") or "",
                reverse=True):
            parsed.append(self._parse_release(spec, release_spec, base_url))
        with self._lock:
            self._releases_cache[key] = parsed
        return parsed

    def _parse_release(self, repo, release_spec, base_url):
        assets = []
        payload = {}
        for asset_spec in release_spec["assets"]:
            if asset_spec.get("kind") == "sums":
                continue
            data = _asset_bytes(repo, release_spec, asset_spec)
            asset_id = _asset_id(repo, release_spec, asset_spec)
            with self._lock:
                self._assets[asset_id] = data
                self._asset_specs[asset_id] = (repo, release_spec, asset_spec)
            payload[id(asset_spec)] = (asset_id, data)
        for asset_spec in release_spec["assets"]:
            if asset_spec.get("kind") == "sums":
                lines = []
                for other in release_spec["assets"]:
                    if other.get("kind") == "sums":
                        continue
                    asset_id, data = payload[id(other)]
                    lines.append("%s  %s" % (
                        hashlib.sha256(data).hexdigest(), other["name"]))
                data = ("\n".join(lines) + "\n").encode("utf-8")
                asset_id = _asset_id(repo, release_spec, asset_spec)
                with self._lock:
                    self._assets[asset_id] = data
                    self._asset_specs[asset_id] = (repo, release_spec,
                                                   asset_spec)
                payload[id(asset_spec)] = (asset_id, data)
            asset_id, data = payload[id(asset_spec)]
            assets.append({
                "name": asset_spec["name"],
                "browser_download_url": "%s/gh/%s" % (base_url, asset_id),
                "size": len(data),
                "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
            })
        raw = {
            "tag_name": release_spec["tag"],
            "name": release_spec["name"],
            "body": release_spec["body"],
            "published_at": release_spec["published_at"],
            "html_url": _page_url(repo, release_spec["tag"]),
            "prerelease": bool(release_spec.get("prerelease")),
            "draft": False,
            "assets": assets,
            "zipball_url": "",
        }
        return parse_release(raw, repo["owner"], repo["repo"])

    def list_releases(self, owner, repo, per_page=30, force=False):
        releases = self._releases(owner, repo)
        return [dict(release) for release in releases[:int(per_page)]]

    def latest_release(self, owner, repo, force=False):
        releases = self._releases(owner, repo)
        stable = [release for release in releases
                  if not release.get("prerelease")]
        if stable:
            return dict(stable[0]), {"http": 200, "remaining": 4999}
        if releases:
            return dict(releases[0]), {"http": 200, "remaining": 4999}
        raise GitHubError("No such repository or no releases yet.",
                          status=404, gone=True)

    # covers

    def cover_image(self, owner, repo):
        key = ("%s/%s" % (owner, repo)).lower()
        with self._lock:
            data = self._covers.get(key)
        if data is not None:
            return data
        spec = _REPOS.get(key) or _generic_repo(str(owner), str(repo))
        with _RENDER_LOCK:
            data = _render_cover(spec, self._releases(owner, repo))
        with self._lock:
            self._covers[key] = data
        return data


def github_demo_client():
    # one shared loopback-backed client for the life of the process, so
    # queued downloads keep working after the dialog closes
    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is None:
            _CLIENT = DemoGitHubClient()
        return _CLIENT