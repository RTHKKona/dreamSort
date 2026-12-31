# gb api client

import json
import os
import random
import time
from datetime import datetime, timezone
import http.client
import urllib.error
import urllib.parse
import urllib.request

from .urls import page_url, tool_page_url
from .. import app_logging
from ..constants import VERSION
from ..network import https_context

API_BASE = "https://gamebanana.com/apiv11/Mod/%s/ProfilePage"
SEARCH_BASE = "https://gamebanana.com/apiv11/Mod/Index"
TOOL_API_BASE = "https://gamebanana.com/apiv11/Tool/%s/ProfilePage"
TOOL_SEARCH_BASE = "https://gamebanana.com/apiv11/Tool/Index"
FILE_URL = "https://gamebanana.com/dl/%s"
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_PREVIEW_IMAGE_BYTES = 2 * 1024 * 1024
ALLOWED_IMAGE_TYPES = {
    "image/gif", "image/jpeg", "image/png", "image/webp",
}
MHGU_GAME_ID = "17088"
SEARCH_PAGE_SIZE = 50
USER_AGENT = "dreamSort/%s (mod manager; https://gamebanana.com/tools/20124)" % VERSION.lstrip("v")
JITTER = (0.8, 1.5)


class GBError(Exception):
    # network or response problem, with what to do about it
    def __init__(self, message, status=None, retryable=True, gone=False,
                 retry_after=0):
        super().__init__(message)
        self.status = status
        self.retryable = retryable
        self.gone = gone            # 404 / 410, never retried
        self.retry_after = retry_after


class _ImageRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers,
                         new_url):
        GameBananaClient._validate_image_url(new_url)
        return super().redirect_request(
            request, response, code, message, headers, new_url)


def _retry_after(headers):
    # only the plain seconds form is worth reading
    try:
        return max(int(str(headers.get("Retry-After") or "").strip()), 0)
    except (TypeError, ValueError):
        return 0


def _pause(attempt, retry_after=0):
    # jittered backoff, or whatever the server asked for
    if retry_after:
        return retry_after
    return random.uniform(*JITTER) * (attempt + 1)


def _text(value, default=""):
    if value in (None, ""):
        return default
    return str(value)


def _name_of(raw):
    # category blocks carry a single name field
    if not isinstance(raw, dict):
        return ""
    return _text(raw.get("_sName"))


def _tag_text(tag):
    # search tags are strings; profile tags can be title/value dicts
    if isinstance(tag, dict):
        title = _text(tag.get("_sTitle")).strip()
        value = _text(tag.get("_sValue")).strip()
        if title and value:
            return "%s: %s" % (title, value)
        return title or value
    if isinstance(tag, (str, int, float)) and not isinstance(tag, bool):
        return str(tag).strip()
    return ""


def _parse_tags(raw):
    if not isinstance(raw, dict):
        return []
    items = raw.get("_aTags") or []
    if isinstance(items, str):
        items = [items]
    if not isinstance(items, list):
        return []
    tags = []
    seen = set()
    for item in items:
        text = _tag_text(item)
        key = text.casefold()
        if text and key not in seen:
            seen.add(key)
            tags.append(text)
    return tags


def _category_pair(raw):
    # search: parent in _aRootCategory, leaf in _aSubCategory;
    # profile: leaf in _aCategory, parent in _aSuperCategory
    root = _name_of(raw.get("_aRootCategory"))
    leaf = (_name_of(raw.get("_aSubCategory"))
            or _name_of(raw.get("_aCategory")))
    parent = _name_of(raw.get("_aSuperCategory"))
    if not leaf:
        leaf, root = root, ""
    if not parent and root and root.casefold() != leaf.casefold():
        parent = root
    if parent.casefold() == leaf.casefold():
        parent = ""
    return leaf, parent


class GameBananaClient:
    # thin client, all fields treated as optional

    def __init__(self, timeout=15, cache_ttl=300):
        self.timeout = timeout
        self.cache_ttl = cache_ttl
        self.attempts = 3
        self._cache = {}
        self._sleep = time.sleep

    def fetch_profile(self, mod_id):
        return self.fetch_profile_meta(mod_id)[0]

    def search_mods(self, query="", limit=None):
        query = str(query or "").strip().casefold()
        matches = []
        seen = set()
        page = 1
        while True:
            params = urllib.parse.urlencode({
                "_aFilters[Generic_Game]": MHGU_GAME_ID,
                "_nPage": page,
                "_nPerpage": SEARCH_PAGE_SIZE,
            })
            data, _meta = self._request_json(
                "%s?%s" % (SEARCH_BASE, params))
            records = data.get("_aRecords") if isinstance(data, dict) else None
            if not isinstance(records, list):
                raise GBError("GameBanana returned an invalid mod list.")

            for record in records:
                if not isinstance(record, dict):
                    continue
                mod_id = _text(record.get("_idRow"))
                name = _text(record.get("_sName"))
                if not mod_id.isdigit() or not name or mod_id in seen:
                    continue
                tags = _parse_tags(record)
                searchable = " ".join([name] + tags).casefold()
                if query and query not in searchable:
                    continue
                seen.add(mod_id)
                preview, _screenshots = _preview_media(
                    record, thumbnail=True)
                category, super_category = _category_pair(record)
                matches.append({
                    "mod_id": mod_id,
                    "name": name,
                    "searchable": searchable,
                    "updated_at": _format_timestamp(
                        record.get("_tsDateModified")),
                    "created_at": _timestamp(record.get("_tsDateAdded")),
                    "modified_at": _timestamp(record.get("_tsDateModified")),
                    "category": category,
                    "super_category": super_category,
                    "tags": tags,
                    "restricted": record.get("_sInitialVisibility") != "show",
                    "page_url": _text(record.get("_sProfileUrl"))
                                or page_url(mod_id),
                    "preview_image_url": preview,
                })
                if limit is not None and len(matches) >= limit:
                    return matches
            metadata = data.get("_aMetadata") or {}
            try:
                page_size = int(metadata.get("_nPerpage") or SEARCH_PAGE_SIZE)
            except (AttributeError, TypeError, ValueError):
                page_size = SEARCH_PAGE_SIZE
            if not records or len(records) < page_size:
                break
            page += 1
        return matches

    def fetch_profile_meta(self, mod_id, force=False):
        # profile plus the response facts worth caching
        mod_id = str(mod_id)
        cached = self._cache.get(mod_id)
        if cached and not force and cached[0] > time.time():
            return cached[1], cached[2]
        raw, meta = self._request_json(API_BASE % mod_id)
        profile = self.parse_profile(raw, mod_id)
        meta["fetched_at"] = int(time.time())
        self._cache[mod_id] = (time.time() + self.cache_ttl, profile, meta)
        return profile, meta

    # tools: the GameBanana Tool section, same MHGU game filter

    def search_tools(self, query="", limit=None):
        query = str(query or "").strip().casefold()
        matches = []
        seen = set()
        page = 1
        while True:
            params = urllib.parse.urlencode({
                "_aFilters[Generic_Game]": MHGU_GAME_ID,
                "_nPage": page,
                "_nPerpage": SEARCH_PAGE_SIZE,
            })
            data, _meta = self._request_json(
                "%s?%s" % (TOOL_SEARCH_BASE, params))
            records = data.get("_aRecords") if isinstance(data, dict) else None
            if not isinstance(records, list):
                raise GBError("GameBanana returned an invalid tool list.")
            for record in records:
                if not isinstance(record, dict):
                    continue
                tool_id = _text(record.get("_idRow"))
                name = _text(record.get("_sName"))
                if not tool_id.isdigit() or not name or tool_id in seen:
                    continue
                tags = _parse_tags(record)
                searchable = " ".join([name] + tags).casefold()
                if query and query not in searchable:
                    continue
                seen.add(tool_id)
                preview, _screenshots = _preview_media(record, thumbnail=True)
                category, super_category = _category_pair(record)
                matches.append({
                    "mod_id": tool_id,
                    "tool_id": tool_id,
                    "kind": "tool",
                    "name": name,
                    "searchable": searchable,
                    "updated_at": _format_timestamp(
                        record.get("_tsDateModified")),
                    "created_at": _timestamp(record.get("_tsDateAdded")),
                    "modified_at": _timestamp(record.get("_tsDateModified")),
                    "category": category,
                    "super_category": super_category,
                    "tags": tags,
                    "restricted": record.get("_sInitialVisibility") != "show",
                    "page_url": _text(record.get("_sProfileUrl"))
                                or tool_page_url(tool_id),
                    "preview_image_url": preview,
                })
                if limit is not None and len(matches) >= limit:
                    return matches
            metadata = data.get("_aMetadata") or {}
            try:
                page_size = int(metadata.get("_nPerpage") or SEARCH_PAGE_SIZE)
            except (AttributeError, TypeError, ValueError):
                page_size = SEARCH_PAGE_SIZE
            if not records or len(records) < page_size:
                break
            page += 1
        return matches

    def fetch_tool_profile(self, tool_id, force=False):
        tool_id = str(tool_id)
        key = ("tool", tool_id)
        cached = self._cache.get(key)
        if cached and not force and cached[0] > time.time():
            return cached[1]
        raw, _meta = self._request_json(TOOL_API_BASE % tool_id)
        profile = self.parse_tool_profile(raw, tool_id)
        self._cache[key] = (time.time() + self.cache_ttl, profile)
        return profile

    @staticmethod
    def parse_tool_profile(raw, tool_id):
        if not isinstance(raw, dict):
            raise GBError("Unexpected response from GameBanana.")
        submitter = raw.get("_aSubmitter")
        author = _text(submitter.get("_sName")) \
            if isinstance(submitter, dict) else ""
        files = []
        for item in raw.get("_aFiles") or []:
            if not isinstance(item, dict):
                continue
            file_id = _text(item.get("_idRow"))
            files.append({
                "id": file_id,
                "name": _text(item.get("_sFile")),
                "size": int(item.get("_nFilesize") or 0),
                "date": _text(item.get("_tsDateAdded")),
                "version": _text(item.get("_sVersion")),
                "archived": bool(item.get("_bIsArchived")),
                "md5": _text(item.get("_sMd5Checksum")),
                "url": _text(item.get("_sDownloadUrl"))
                       or (FILE_URL % file_id if file_id else ""),
                "integrations": [],
            })
        version = _text(raw.get("_sVersion")).strip()
        if not version:
            version = next((file["version"] for file in files
                            if file["version"]), "")
        game = raw.get("_aGame")
        game = game if isinstance(game, dict) else {}
        preview, screenshots = _preview_media(raw)
        category, super_category = _category_pair(raw)
        return {
            "mod_id": str(tool_id),
            "tool_id": str(tool_id),
            "kind": "tool",
            "name": _text(raw.get("_sName"), "Unknown tool"),
            "author": author,
            "version": version,
            "updated_at": _format_timestamp(raw.get("_tsDateModified")),
            "page_url": _text(raw.get("_sProfileUrl"))
                        or tool_page_url(tool_id),
            "game": {
                "id": _text(game.get("_idRow")),
                "name": _text(game.get("_sName")),
                "abbrev": _text(game.get("_sAbbreviation")),
            },
            "category": category,
            "super_category": super_category,
            "tags": _parse_tags(raw),
            "restricted": raw.get("_sInitialVisibility") != "show",
            "description": _text(raw.get("_sDescription")),
            "text": _text(raw.get("_sText")),
            "preview_image_url": preview,
            "screenshot_urls": screenshots,
            "files": files,
            "remote_install": False,
        }

    def fetch_image(self, image_url, max_bytes=MAX_IMAGE_BYTES):
        _validate_image_url(image_url)
        try:
            max_bytes = max(1, min(int(max_bytes), MAX_IMAGE_BYTES))
        except (TypeError, ValueError):
            raise ValueError("Image size limit must be a positive integer.")
        request = urllib.request.Request(
            image_url, headers={
                "User-Agent": USER_AGENT,
                "Accept": "image/*",
            })
        opener = urllib.request.build_opener(
            _ImageRedirectHandler(),
            urllib.request.HTTPSHandler(context=https_context()))
        try:
            with opener.open(request, timeout=self.timeout) as response:
                _validate_image_url(response.geturl())
                content_type = response.headers.get_content_type().casefold()
                if content_type not in ALLOWED_IMAGE_TYPES:
                    raise GBError(
                        "GameBanana returned an unsupported image format.",
                        retryable=False)
                content_length = response.headers.get("Content-Length")
                if content_length:
                    try:
                        if int(content_length) > max_bytes:
                            if max_bytes < MAX_IMAGE_BYTES:
                                raise GBError(
                                    "The GameBanana image exceeds the "
                                    "requested size limit.",
                                    retryable=False)
                            raise GBError(
                                "The GameBanana image exceeds 20 MiB.",
                                retryable=False)
                    except ValueError as exc:
                        raise GBError(
                            "GameBanana returned an invalid image size.",
                            retryable=False) from exc
                chunks = []
                total = 0
                while True:
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        if max_bytes < MAX_IMAGE_BYTES:
                            raise GBError(
                                "The GameBanana image exceeds the requested "
                                "size limit.",
                                retryable=False)
                        raise GBError(
                            "The GameBanana image exceeds 20 MiB.",
                            retryable=False)
                    chunks.append(chunk)
        except GBError:
            raise
        except (urllib.error.URLError, http.client.HTTPException,
                TimeoutError, OSError) as exc:
            raise GBError("Could not load a GameBanana image: %s" % exc) from exc
        if total == 0:
            raise GBError("GameBanana returned an empty image.", retryable=False)
        return b"".join(chunks)

    def _request_json(self, url):
        # one request, retried only when the failure looks temporary
        last = None
        for attempt in range(self.attempts):
            started = time.monotonic()
            app_logging.debug("GameBanana request %d/%d: %s",
                              attempt + 1, self.attempts, url)
            try:
                request = urllib.request.Request(
                    url, headers={
                        "User-Agent": USER_AGENT,
                        "Accept": "application/json",
                    })
                with urllib.request.urlopen(
                        request, timeout=self.timeout,
                        context=https_context()) as resp:
                    body = resp.read().decode("utf-8", errors="replace")
                    status = getattr(resp, "status", 200)
                    headers = dict(resp.headers)
            except urllib.error.HTTPError as exc:
                status = exc.code
                app_logging.warning(
                    "GameBanana HTTP %s: %s", status, url)
                gone = status in (404, 410)
                retryable = (not gone) and (status >= 500 or status == 429
                                            or status in (408, 425))
                error = GBError("GameBanana returned %d for that page."
                                % status, status=status, retryable=retryable,
                                gone=gone,
                                retry_after=_retry_after(exc.headers))
                if not retryable:
                    raise error
                last = error
                self._sleep(_pause(attempt, error.retry_after))
                continue
            except (urllib.error.URLError, http.client.HTTPException,
                    TimeoutError, OSError) as exc:
                app_logging.warning("GameBanana request failed: %s: %s",
                                    url, exc)
                last = GBError("Could not reach GameBanana: %s" % exc)
                self._sleep(_pause(attempt))
                continue
            try:
                data = json.loads(body)
            except ValueError:
                # a broken body will not fix itself, no retry
                app_logging.error("GameBanana sent invalid JSON: %s", url)
                raise GBError("GameBanana sent something unreadable.",
                              status=status, retryable=False)
            app_logging.debug(
                "GameBanana response: %s -> %s (%d bytes, %.0f ms)",
                url, status, len(body),
                (time.monotonic() - started) * 1000)
            return data, {"http": status, "etag": headers.get("ETag", "")}
        raise last or GBError("Could not reach GameBanana.")

    def probe_file(self, file_id):
        # a bare dl link says nothing about the file, the cdn redirect does
        file_id = str(file_id)
        url = FILE_URL % file_id
        request = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(
                    request, timeout=self.timeout,
                    context=https_context()) as resp:
                final = resp.geturl()
        except (urllib.error.URLError, urllib.error.HTTPError,
                TimeoutError, OSError) as exc:
            raise GBError("Could not reach that download link: %s" % exc)
        name = os.path.basename(urllib.parse.urlsplit(final).path)
        name = urllib.parse.unquote(name) or ("file-%s.zip" % file_id)
        return {"id": file_id, "name": name, "size": 0, "date": "",
                "md5": "", "url": url, "integrations": []}

    @staticmethod
    def parse_profile(raw, mod_id):
        if not isinstance(raw, dict):
            raise GBError("Unexpected response from GameBanana.")
        submitter = raw.get("_aSubmitter")
        author = _text(submitter.get("_sName")) \
            if isinstance(submitter, dict) else ""
        files = []
        remote_install = False
        for item in raw.get("_aFiles") or []:
            if not isinstance(item, dict):
                continue
            file_id = _text(item.get("_idRow"))
            integrations = []
            for integration in item.get("_aModManagerIntegrations") or []:
                if not isinstance(integration, dict):
                    continue
                integrations.append({
                    "alias": _text(integration.get("_sModManagerAlias")),
                    "url": _text(integration.get("_sDownloadUrl")),
                    "installer": _text(integration.get("_sInstallerName")),
                    "tool_id": _text(integration.get("_idToolRow")),
                    "supports_remote": bool(
                        integration.get("_bSupportsRemoteInstall")),
                })
                if integration.get("_bSupportsRemoteInstall"):
                    remote_install = True
            files.append({
                "id": file_id,
                "name": _text(item.get("_sFile")),
                "size": int(item.get("_nFilesize") or 0),
                "date": _text(item.get("_tsDateAdded")),
                "version": _text(item.get("_sVersion")),
                "archived": bool(item.get("_bIsArchived")),
                "md5": _text(item.get("_sMd5Checksum")),
                "url": _text(item.get("_sDownloadUrl"))
                       or (FILE_URL % file_id if file_id else ""),
                "integrations": integrations,
            })
        game = raw.get("_aGame")
        game = game if isinstance(game, dict) else {}
        preview, screenshots = _preview_media(raw)
        category, super_category = _category_pair(raw)
        return {
            "mod_id": str(mod_id),
            "name": _text(raw.get("_sName"), "Unknown mod"),
            "author": author,
            "version": _text(raw.get("_sVersion")),
            "updated_at": _format_timestamp(raw.get("_tsDateModified")),
            "page_url": _text(raw.get("_sProfileUrl")) or page_url(mod_id),
            "game": {
                "id": _text(game.get("_idRow")),
                "name": _text(game.get("_sName")),
                "abbrev": _text(game.get("_sAbbreviation")),
            },
            "category": category,
            "super_category": super_category,
            "tags": _parse_tags(raw),
            "restricted": raw.get("_sInitialVisibility") != "show",
            "description": _text(raw.get("_sDescription")),
            "text": _text(raw.get("_sText")),
            "preview_image_url": preview,
            "screenshot_urls": screenshots,
            "files": files,
            "remote_install": remote_install,
        }


def _preview_media(raw, thumbnail=False):
    media = raw.get("_aPreviewMedia")
    images = media.get("_aImages") if isinstance(media, dict) else None
    if not isinstance(images, list):
        return "", []
    urls = []
    for image in images:
        if not isinstance(image, dict):
            continue
        base = _text(image.get("_sBaseUrl")).rstrip("/")
        if thumbnail:
            filename = (_text(image.get("_sFile220"))
                        or _text(image.get("_sFile100"))
                        or _text(image.get("_sFile530"))
                        or _text(image.get("_sFile")))
        else:
            filename = (_text(image.get("_sFile"))
                        or _text(image.get("_sFile530"))
                        or _text(image.get("_sFile220"))
                        or _text(image.get("_sFile100")))
        if base and filename:
            url = urllib.parse.urljoin(
                base.rstrip("/") + "/",
                urllib.parse.quote(filename.lstrip("/"), safe="-_."))
            try:
                _validate_image_url(url)
            except GBError:
                continue
            if url not in urls:
                urls.append(url)
    return (urls[0] if urls else ""), urls


def _validate_image_url(url):
    parsed = urllib.parse.urlsplit(str(url or ""))
    try:
        trusted = (parsed.scheme == "https"
                   and parsed.hostname == "images.gamebanana.com"
                   and not parsed.username and not parsed.password
                   and parsed.port in (None, 443))
    except ValueError:
        trusted = False
    if not trusted:
        raise GBError("GameBanana provided an untrusted image URL.",
                      retryable=False)


def _timestamp(value):
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _format_timestamp(value):
    try:
        timestamp = int(value)
    except (TypeError, ValueError):
        return _text(value)
    if timestamp <= 0:
        return ""
    try:
        return datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return ""
