# GitHub OAuth device flow, used to raise the anonymous API quota

import json
import time
import urllib.error
import urllib.parse
import urllib.request

from ..constants import VERSION
from ..network import https_context

# public client id for the dreamSort OAuth App; device flow ships no secret
CLIENT_ID = "Ov23liCr2SPSp9qIppXw"
DEVICE_CODE_URL = "https://github.com/login/device/code"
ACCESS_TOKEN_URL = "https://github.com/login/oauth/access_token"
VERIFY_URL = "https://github.com/login/device"
GRANT_TYPE = "urn:ietf:params:oauth:grant-type:device_code"


class GitHubAuthError(Exception):
    def __init__(self, kind, message=""):
        super().__init__(message)
        self.kind = kind
        self.message = message


class DevicePending(GitHubAuthError):
    def __init__(self):
        super().__init__("pending", "authorization_pending")


class DeviceSlowDown(GitHubAuthError):
    def __init__(self):
        super().__init__("slow_down", "slow_down")


def _headers():
    return {
        "User-Agent": "dreamSort/%s" % VERSION.lstrip("v"),
        "Accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
    }


def _post(url, params, timeout=15):
    data = urllib.parse.urlencode(params).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=_headers(), method="POST")
    try:
        with urllib.request.urlopen(
                request, timeout=timeout,
                context=https_context()) as response:
            raw = response.read(65536).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(65536).decode("utf-8", "replace")
        except Exception:
            raw = ""
        if not raw.strip():
            raise GitHubAuthError("failed", "GitHub returned HTTP %s." % exc.code)
    except urllib.error.URLError as exc:
        raise GitHubAuthError("network", str(getattr(exc, "reason", exc)))
    except (TimeoutError, OSError) as exc:
        raise GitHubAuthError("network", str(exc))
    try:
        payload = json.loads(raw)
    except ValueError:
        raise GitHubAuthError("failed", "GitHub returned an unexpected response.")
    if not isinstance(payload, dict):
        raise GitHubAuthError("failed", "GitHub returned an unexpected response.")
    return payload


def _error_text(payload):
    detail = str(payload.get("error_description") or "").strip()
    return detail or str(payload.get("error") or "").strip()


def _positive_int(value, fallback):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return number if number > 0 else fallback


def start_device_flow(timeout=15, client_id=CLIENT_ID):
    payload = _post(DEVICE_CODE_URL, {"client_id": client_id, "scope": ""},
                    timeout=timeout)
    error = str(payload.get("error") or "").strip()
    if error:
        raise GitHubAuthError("failed", _error_text(payload) or error)
    device_code = str(payload.get("device_code") or "").strip()
    user_code = str(payload.get("user_code") or "").strip()
    if not device_code or not user_code:
        raise GitHubAuthError("failed", "GitHub did not return a device code.")
    return {
        "device_code": device_code,
        "user_code": user_code,
        "verification_uri": VERIFY_URL,
        "expires_in": _positive_int(payload.get("expires_in"), 900),
        "interval": _positive_int(payload.get("interval"), 5),
    }


def request_access_token(device_code, timeout=15, client_id=CLIENT_ID):
    payload = _post(ACCESS_TOKEN_URL, {
        "client_id": client_id,
        "device_code": device_code,
        "grant_type": GRANT_TYPE,
    }, timeout=timeout)
    error = str(payload.get("error") or "").strip()
    if error == "authorization_pending":
        raise DevicePending()
    if error == "slow_down":
        raise DeviceSlowDown()
    if error == "expired_token":
        raise GitHubAuthError("expired", "The sign-in code expired.")
    if error == "access_denied":
        raise GitHubAuthError("denied", "GitHub sign-in was canceled.")
    if error:
        raise GitHubAuthError("failed", _error_text(payload) or error)
    token = str(payload.get("access_token") or "").strip()
    if not token:
        raise GitHubAuthError("failed", "GitHub did not return a token.")
    return token


def _sleep(seconds, cancel_event, sleeper):
    if cancel_event is None:
        sleeper(seconds)
        return True
    remaining = float(seconds)
    while remaining > 0:
        if cancel_event.is_set():
            return False
        chunk = min(0.25, remaining)
        sleeper(chunk)
        remaining -= chunk
    return not cancel_event.is_set()


def wait_for_token(device_code, interval=5, expires_in=900, cancel_event=None,
                   timeout=15, client_id=CLIENT_ID, request=None, sleeper=None):
    sleeper = sleeper or time.sleep
    if request is None:
        request = _token_requester(timeout, client_id)
    wait = _positive_int(interval, 5)
    deadline = time.monotonic() + _positive_int(expires_in, 900)
    while time.monotonic() < deadline:
        if not _sleep(wait, cancel_event, sleeper):
            raise GitHubAuthError("cancelled", "GitHub sign-in was canceled.")
        if cancel_event is not None and cancel_event.is_set():
            raise GitHubAuthError("cancelled", "GitHub sign-in was canceled.")
        try:
            return request(device_code)
        except DevicePending:
            continue
        except DeviceSlowDown:
            wait += 5
            continue
    raise GitHubAuthError("expired", "The sign-in code expired.")


def _token_requester(timeout, client_id):
    def request(code):
        return request_access_token(code, timeout=timeout, client_id=client_id)
    return request