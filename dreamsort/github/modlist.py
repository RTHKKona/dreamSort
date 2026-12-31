# GitHub mod list: mods kept in their authors' own repos, shaped like catalog items

import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html import escape

from .. import app_logging
from ..gamebanana.urls import parse_link
from ..mod_presets import PRESET_NAMES, normalize_category
from ..network import https_context
from .client import USER_AGENT, GitHubError
from .urls import parse_repo, repo_url

LIST_URL = "https://huss3a.github.io/mhgu-mod-registry/mods.json"
SCHEMA = 1
SOURCE = "github"
MODULE_CATEGORY = "Engine Modules"
ID_PREFIX = "github:"        # keeps list ids apart from GameBanana's numbers
MAX_LIST_BYTES = 8 * 1024 * 1024
IMAGE_TYPES = {"image/gif", "image/jpeg", "image/png", "image/webp"}
COVER_URL = "https://opengraph.githubassets.com/1/%s/%s"

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def is_listed(mod_id):
    return str(mod_id or "").startswith(ID_PREFIX)


def _text(value):
    return str(value).strip() if isinstance(value, (str, int, float)) else ""


def _timestamp(value):
    try:
        moment = datetime.fromisoformat(_text(value).replace("Z", "+00:00"))
    except ValueError:
        return 0
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return max(0, int(moment.timestamp()))


def is_list_image(url):
    # the list's own site, or GitHub's drawn repo cover
    try:
        parts = urllib.parse.urlsplit(str(url or ""))
    except ValueError:
        return False
    home = urllib.parse.urlsplit(LIST_URL)
    cover = urllib.parse.urlsplit(COVER_URL)
    if parts.scheme != "https":
        return False
    if parts.netloc == cover.netloc:
        return True
    return (parts.netloc == home.netloc
            and parts.path.startswith(home.path.rsplit("/", 1)[0] + "/"))


def _pictures(raw):
    # older lists carry one thumbnail instead of pictures
    values = raw.get("pictures")
    if not isinstance(values, list):
        values = [raw.get("thumbnail")]
    urls = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            continue
        try:
            url = urllib.parse.urljoin(
                LIST_URL, urllib.parse.quote(value.strip(), safe="/:%"))
            allowed = is_list_image(url)
        except ValueError:
            continue
        if allowed and url not in urls:
            urls.append(url)
    return urls


def parse_entry(raw, module=False):
    # one catalog item, or None when it cannot be downloaded and checked
    if not isinstance(raw, dict):
        return None
    list_id = _text(raw.get("id")).lower()
    name = _text(raw.get("name"))
    asset = _text(raw.get("asset"))
    tag = _text(raw.get("tag"))
    url = _text(raw.get("download"))
    sha256 = _text(raw.get("sha256")).lower()
    source = parse_repo("%s/%s" % (_text(raw.get("owner")),
                                   _text(raw.get("repo"))))
    if not (list_id and name and asset and tag and source
            and _SHA256.match(sha256)):
        return None
    owner, repo = source["owner"], source["repo"]
    # the file has to come from the repo the entry names
    if not url.casefold().startswith(
            (repo_url(owner, repo) + "/releases/download/").casefold()):
        return None
    try:
        size = max(0, int(raw.get("size") or 0))
    except (TypeError, ValueError):
        size = 0
    authors = raw.get("authors")
    authors = [_text(author) for author in authors if _text(author)] \
        if isinstance(authors, list) else []
    category = _text(raw.get("category"))
    category = (MODULE_CATEGORY if module else
                PRESET_NAMES.get(normalize_category(category), category))
    description = _text(raw.get("description"))
    try:
        page = parse_link(_text(raw.get("gamebanana"))) or {}
    except ValueError:
        page = {}
    released = _timestamp(raw.get("releasedAt"))
    pictures = _pictures(raw)
    return {
        "mod_id": ID_PREFIX + list_id,
        "source": SOURCE,
        "name": name,
        "author": ", ".join(authors) or owner,
        "version": _text(raw.get("version")) or tag,
        "description": description,
        "category": category,
        "super_category": "",
        "tags": [],
        "searchable": " ".join(
            [name, list_id, description] + authors).casefold(),
        "created_at": released,
        "modified_at": released,
        "updated_at": (datetime.fromtimestamp(released, timezone.utc)
                       .strftime("%Y-%m-%d") if released else ""),
        "restricted": False,
        "size": size,
        "screenshot_urls": pictures,
        "preview_image_url": (pictures[0] if pictures
                              else COVER_URL % (owner, repo)),
        "page_url": "%s/releases/tag/%s" % (
            repo_url(owner, repo), urllib.parse.quote(tag, safe="")),
        "gb_mod_id": (_text(page.get("mod_id"))
                      if page.get("kind") == "mod" else ""),
        "owner": owner,
        "repo": repo,
        "tag": tag,
        "asset": {"name": asset, "url": url, "size": size,
                  "digest": "sha256:" + sha256},
    }


def parse_list(data):
    if not isinstance(data, dict) or not isinstance(data.get("mods"), list):
        raise GitHubError("The GitHub mod list is unreadable.")
    if data.get("schema") != SCHEMA:
        raise GitHubError("The GitHub mod list needs a newer dreamSort.")
    # engine modules have a list of their own, which older lists lack
    modules = data.get("modules")
    entries = [(raw, False) for raw in data["mods"]]
    entries += [(raw, True) for raw in modules
                ] if isinstance(modules, list) else []
    items = {}
    for raw, module in entries:
        item = parse_entry(raw, module)
        if item is None:
            app_logging.warning(
                "GitHub mod list entry skipped: %r",
                raw.get("id") if isinstance(raw, dict) else raw)
            continue
        items.setdefault(item["mod_id"], item)
    return list(items.values())


class _ImageRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers,
                         new_url):
        if not is_list_image(new_url):
            raise GitHubError("The mod list named an untrusted image URL.")
        return super().redirect_request(
            request, response, code, message, headers, new_url)


class ModListClient:
    # the whole list is one small file, so one request answers everything.
    # it lives outside api.github.com: no quota, and the token is never sent

    def __init__(self, timeout=15, cache_ttl=300, modules=True):
        self.timeout = timeout
        self.modules = modules   # only the recomp can load them
        self.cache_ttl = cache_ttl
        self._items = []
        self._expires = 0.0
        self._lock = threading.Lock()

    def list_mods(self):
        with self._lock:
            if self._expires <= time.monotonic():
                self._items = parse_list(self._fetch_list())
                self._expires = time.monotonic() + self.cache_ttl
            return [dict(item) for item in self._items
                    if self.modules or item["category"] != MODULE_CATEGORY]

    def _fetch_list(self):
        app_logging.debug("GitHub mod list request: %s", LIST_URL)
        request = urllib.request.Request(LIST_URL, headers={
            "User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout,
                                        context=https_context()) as response:
                if not response.geturl().startswith("https://"):
                    raise GitHubError("The GitHub mod list moved to an "
                                      "unsafe address.")
                body = response.read(MAX_LIST_BYTES + 1)
        except urllib.error.HTTPError as exc:
            raise GitHubError("The GitHub mod list returned %d." % exc.code,
                              status=exc.code)
        except (OSError, http.client.HTTPException) as exc:
            raise GitHubError("Could not reach the GitHub mod list: %s" % exc,
                              retryable=True)
        if len(body) > MAX_LIST_BYTES:
            raise GitHubError("The GitHub mod list is too large.")
        try:
            return json.loads(body.decode("utf-8"))
        except ValueError:
            raise GitHubError("The GitHub mod list is unreadable.")

    def fetch_profile(self, mod_id):
        # everything a mod page needs is already in the list
        item = next((item for item in self._items
                     if item["mod_id"] == str(mod_id)), None)
        if item is None:
            raise GitHubError("That mod is no longer on the GitHub mod list.",
                              gone=True)
        asset = item["asset"]
        return dict(
            item, kind="mod", text="",
            description=escape(item["description"]),
            screenshot_urls=(item["screenshot_urls"]
                             or [item["preview_image_url"]]),
            files=[{"id": item["mod_id"], "name": asset["name"],
                    "size": asset["size"], "version": item["version"],
                    "url": asset["url"]}])

    def fetch_image(self, image_url, max_bytes):
        if not is_list_image(image_url):
            raise GitHubError("The mod list named an untrusted image URL.")
        opener = urllib.request.build_opener(
            _ImageRedirectHandler(),
            urllib.request.HTTPSHandler(context=https_context()))
        request = urllib.request.Request(image_url, headers={
            "User-Agent": USER_AGENT, "Accept": "image/*"})
        try:
            with opener.open(request, timeout=self.timeout) as response:
                kind = response.headers.get_content_type().casefold()
                if kind not in IMAGE_TYPES:
                    raise GitHubError("Unsupported image format.")
                data = response.read(int(max_bytes) + 1)
        except (OSError, http.client.HTTPException) as exc:
            raise GitHubError("Could not load an image: %s" % exc)
        if not data or len(data) > max_bytes:
            raise GitHubError("The image is empty or too large.")
        return data
