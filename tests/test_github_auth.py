import io
import json
import threading
import unittest
import urllib.error
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog

from dreamsort import i18n
from dreamsort.errors import DreamSortError, ErrorCode
from dreamsort.github import oauth
from dreamsort.ui import github_dialog
from dreamsort.ui import main_window
from dreamsort.ui.github_dialog import GitHubAccountDialog, RateLimitDialog


class _Response:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit=0):
        return self.body


class OAuthFlowTests(unittest.TestCase):
    def test_start_device_flow_normalizes_response(self):
        seen = {}

        def fake_post(url, params, timeout=15):
            seen.update(url=url, params=params, timeout=timeout)
            return {
                "device_code": "dev-code",
                "user_code": "ABCD-1234",
                "verification_uri": "https://evil.invalid/device",
                "expires_in": "900",
                "interval": "5",
            }

        with patch.object(oauth, "_post", fake_post):
            flow = oauth.start_device_flow(timeout=7)
        self.assertEqual(seen["url"], oauth.DEVICE_CODE_URL)
        self.assertEqual(seen["params"], {"client_id": oauth.CLIENT_ID, "scope": ""})
        self.assertEqual(seen["timeout"], 7)
        self.assertEqual(flow["device_code"], "dev-code")
        self.assertEqual(flow["user_code"], "ABCD-1234")
        self.assertEqual(flow["verification_uri"], oauth.VERIFY_URL)
        self.assertEqual(flow["expires_in"], 900)
        self.assertEqual(flow["interval"], 5)

    def test_start_device_flow_rejects_error_and_missing_code(self):
        with patch.object(oauth, "_post",
                          return_value={"error": "device_flow_disabled",
                                        "error_description": "Device flow is off"}):
            with self.assertRaises(oauth.GitHubAuthError) as ctx:
                oauth.start_device_flow()
        self.assertEqual(ctx.exception.kind, "failed")
        self.assertEqual(ctx.exception.message, "Device flow is off")
        with patch.object(oauth, "_post", return_value={"user_code": "ABCD"}):
            with self.assertRaises(oauth.GitHubAuthError):
                oauth.start_device_flow()

    def test_post_sends_form_request(self):
        captured = {}

        def fake_urlopen(request, timeout=15, context=None):
            captured["url"] = request.full_url
            captured["data"] = request.data
            captured["accept"] = request.get_header("Accept")
            captured["type"] = request.get_header("Content-type")
            captured["method"] = request.get_method()
            return _Response(json.dumps({"ok": True}).encode("utf-8"))

        with patch("urllib.request.urlopen", fake_urlopen):
            payload = oauth._post(oauth.DEVICE_CODE_URL,
                                  {"client_id": "cid", "scope": ""}, timeout=9)
        self.assertEqual(payload, {"ok": True})
        self.assertEqual(captured["url"], oauth.DEVICE_CODE_URL)
        self.assertEqual(captured["accept"], "application/json")
        self.assertEqual(captured["type"], "application/x-www-form-urlencoded")
        self.assertEqual(captured["method"], "POST")
        self.assertIn(b"client_id=cid", captured["data"])

    def test_post_maps_http_and_network_errors(self):
        http = urllib.error.HTTPError(
            oauth.DEVICE_CODE_URL, 400, "Bad Request", {},
            io.BytesIO(b'{"error":"access_denied"}'))
        with patch("urllib.request.urlopen", side_effect=http):
            with self.assertRaises(oauth.GitHubAuthError) as ctx:
                oauth.request_access_token("dev")
        self.assertEqual(ctx.exception.kind, "denied")
        net = urllib.error.URLError("no route")
        with patch("urllib.request.urlopen", side_effect=net):
            with self.assertRaises(oauth.GitHubAuthError) as ctx:
                oauth.start_device_flow()
        self.assertEqual(ctx.exception.kind, "network")

    def test_request_access_token_states(self):
        cases = {
            "authorization_pending": oauth.DevicePending,
            "slow_down": oauth.DeviceSlowDown,
            "expired_token": "expired",
            "access_denied": "denied",
        }
        for error, expected in cases.items():
            with patch.object(oauth, "_post", return_value={"error": error}):
                with self.assertRaises(Exception) as ctx:
                    oauth.request_access_token("dev", client_id="cid")
            if isinstance(expected, str):
                self.assertIsInstance(ctx.exception, oauth.GitHubAuthError)
                self.assertEqual(ctx.exception.kind, expected)
            else:
                self.assertIsInstance(ctx.exception, expected)
        with patch.object(oauth, "_post", return_value={"error": "bad_thing",
                                                       "error_description": "nope"}):
            with self.assertRaises(oauth.GitHubAuthError) as ctx:
                oauth.request_access_token("dev")
        self.assertEqual(ctx.exception.kind, "failed")
        self.assertEqual(ctx.exception.message, "nope")
        with patch.object(oauth, "_post", return_value={}):
            with self.assertRaises(oauth.GitHubAuthError) as ctx:
                oauth.request_access_token("dev")
        self.assertEqual(ctx.exception.kind, "failed")

    def test_wait_for_token_polls_with_slow_down_backoff(self):
        results = [oauth.DeviceSlowDown(), oauth.DevicePending(), "token-1"]
        sleeps = []
        seen_codes = []

        def request(code):
            seen_codes.append(code)
            item = results.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        token = oauth.wait_for_token("dev", interval=5, expires_in=900,
                                     request=request, sleeper=sleeps.append)
        self.assertEqual(token, "token-1")
        self.assertEqual(seen_codes, ["dev", "dev", "dev"])
        self.assertEqual(sleeps, [5, 10, 10])

    def test_wait_for_token_cancel_and_errors(self):
        event = threading.Event()
        event.set()
        with self.assertRaises(oauth.GitHubAuthError) as ctx:
            oauth.wait_for_token("dev", cancel_event=event,
                                 sleeper=lambda seconds: None)
        self.assertEqual(ctx.exception.kind, "cancelled")

        def denied(code):
            raise oauth.GitHubAuthError("denied", "nope")

        with self.assertRaises(oauth.GitHubAuthError) as ctx:
            oauth.wait_for_token("dev", request=denied,
                                 sleeper=lambda seconds: None)
        self.assertEqual(ctx.exception.kind, "denied")


class GitHubDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.previous_locale = i18n.current_locale()
        i18n.set_locale("en")

    def tearDown(self):
        i18n.set_locale(self.previous_locale)

    def test_disconnected_and_connected_states(self):
        dialog = GitHubAccountDialog("")
        self.assertEqual(dialog.heading.text(),
                         i18n.t("dialog.github.heading_signed_out"))
        self.assertEqual(dialog.body.text(), i18n.t("dialog.github.intro"))
        self.assertFalse(dialog.sign_btn.isHidden())
        self.assertFalse(dialog.token_btn.isHidden())
        self.assertTrue(dialog.sign_out_btn.isHidden())
        self.assertTrue(dialog.device_panel.isHidden())

        connected = GitHubAccountDialog("saved-token")
        self.assertEqual(connected.heading.text(),
                         i18n.t("dialog.github.connected_heading"))
        self.assertTrue(connected.token_btn.isHidden())
        self.assertTrue(connected.sign_btn.isHidden())
        self.assertFalse(connected.sign_out_btn.isHidden())
        connected.sign_out_btn.click()
        self.assertEqual(connected.token, "")
        self.assertEqual(connected.action, "sign_out")
        self.assertEqual(connected.result(), QDialog.Accepted)

    def test_manual_token_and_cancel_paths(self):
        dialog = GitHubAccountDialog("")
        with patch.object(github_dialog.QInputDialog, "getText",
                          return_value=("  manual-token  ", True)):
            dialog.token_btn.click()
        self.assertEqual(dialog.token, "manual-token")
        self.assertEqual(dialog.action, "token")
        self.assertEqual(dialog.result(), QDialog.Accepted)

        dialog = GitHubAccountDialog("")
        with patch.object(github_dialog.QInputDialog, "getText",
                          return_value=("", False)):
            dialog.token_btn.click()
        self.assertEqual(dialog.result(), QDialog.Rejected)
        self.assertEqual(dialog.token, "")

    def test_device_flow_shows_code_then_accepts_token(self):
        calls = []
        flow = {
            "device_code": "dev-code",
            "user_code": "ABCD-1234",
            "verification_uri": oauth.VERIFY_URL,
            "expires_in": 900,
            "interval": 5,
        }

        def fake_run(parent, fn, *args, **kwargs):
            calls.append((fn, args, kwargs))
            return None, None

        dialog = GitHubAccountDialog("")
        with patch.object(github_dialog, "run_in_thread", fake_run), \
                patch.object(oauth, "start_device_flow", return_value=flow), \
                patch.object(oauth, "wait_for_token", return_value="oauth-token"):
            dialog.sign_btn.click()
            self.assertEqual(len(calls), 1)
            fn, args, kwargs = calls[0]
            kwargs["on_done"](fn(*args))
            self.assertFalse(dialog.device_panel.isHidden())
            self.assertEqual(dialog.code_field.text(), "ABCD-1234")
            dialog.show()
            QApplication.processEvents()
            self.assertGreaterEqual(
                dialog.code_field.width(),
                dialog.code_field.fontMetrics().horizontalAdvance(
                    "ABCD-1234") + 24)
            self.assertEqual(dialog.body.text(), i18n.t("dialog.github.device_hint"))
            self.assertEqual(dialog.close_btn.text(), i18n.t("dialog.common.cancel"))
            self.assertEqual(len(calls), 2)
            fn, args, kwargs = calls[1]
            kwargs["on_done"](fn(*args))

        self.assertEqual(dialog.token, "oauth-token")
        self.assertEqual(dialog.action, "signed_in")
        self.assertEqual(dialog.result(), QDialog.Accepted)

    def test_device_flow_copy_open_and_errors(self):
        calls = []
        flow = {
            "device_code": "dev-code",
            "user_code": "WXYZ-9876",
            "verification_uri": oauth.VERIFY_URL,
            "expires_in": 900,
            "interval": 5,
        }

        def fake_run(parent, fn, *args, **kwargs):
            calls.append((fn, args, kwargs))
            return None, None

        with patch.object(github_dialog, "run_in_thread", fake_run), \
                patch.object(oauth, "start_device_flow", return_value=flow), \
                patch.object(github_dialog, "open_external_url") as open_browser:
            dialog = GitHubAccountDialog("")
            dialog.sign_btn.click()
            fn, args, kwargs = calls[0]
            kwargs["on_done"](fn(*args))
            dialog.copy_btn.click()
            self.assertEqual(QApplication.clipboard().text(), "WXYZ-9876")
            self.assertFalse(dialog.copied_label.isHidden())
            dialog.open_btn.click()
            open_browser.assert_called_once_with(oauth.VERIFY_URL)

        with patch.object(github_dialog, "run_in_thread",
                          lambda parent, fn, *args, on_done=None, **kw:
                          (calls.append((fn, args, on_done, kw)), (None, None))[1]), \
                patch.object(oauth, "start_device_flow", return_value=flow), \
                patch.object(oauth, "wait_for_token",
                             side_effect=oauth.GitHubAuthError("denied", "no")):
            calls.clear()
            dialog = GitHubAccountDialog("")
            dialog.sign_btn.click()
            fn, args, on_done, kw = calls[0]
            on_done(fn(*args))
            fn, args, on_done, kw = calls[1]
            on_done(fn(*args))
            self.assertFalse(dialog.error_label.isHidden())
            self.assertEqual(dialog.error_label.text(),
                             i18n.t("dialog.github.error_denied"))
            self.assertTrue(dialog.device_panel.isHidden())
            self.assertFalse(dialog.sign_btn.isHidden())

        def fail_network():
            raise oauth.GitHubAuthError("network", "offline")

        calls.clear()
        with patch.object(github_dialog, "run_in_thread",
                          lambda parent, fn, *args, on_done=None, **kw:
                          (calls.append((fn, args, on_done, kw)), (None, None))[1]), \
                patch.object(oauth, "start_device_flow", side_effect=fail_network):
            dialog = GitHubAccountDialog("")
            dialog.sign_btn.click()
            fn, args, on_done, kw = calls[0]
            on_done(fn(*args))
            self.assertEqual(dialog.error_label.text(),
                             i18n.t("dialog.github.error_network"))
            self.assertFalse(dialog.sign_btn.isHidden())

    def test_rate_limit_dialog_states(self):
        dialog = RateLimitDialog(False)
        self.assertEqual(dialog.body.text(),
                         i18n.t("dialog.github.rate_limit.body_anonymous"))
        self.assertIsNotNone(dialog.sign_in_btn)
        self.assertFalse(dialog.sign_in_requested)
        dialog.sign_in_btn.click()
        self.assertTrue(dialog.sign_in_requested)
        self.assertEqual(dialog.result(), QDialog.Accepted)

        dialog = RateLimitDialog(True)
        self.assertEqual(dialog.body.text(),
                         i18n.t("dialog.github.rate_limit.body_signed_in"))
        self.assertIsNone(dialog.sign_in_btn)
        dialog.close_btn.click()
        self.assertEqual(dialog.result(), QDialog.Rejected)
        self.assertFalse(dialog.sign_in_requested)


class MainWindowAuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.previous_locale = i18n.current_locale()
        i18n.set_locale("en")

    def tearDown(self):
        i18n.set_locale(self.previous_locale)

    def _window(self, token=""):
        view = SimpleNamespace(statuses=[],
                               _status=lambda message: view.statuses.append(message))
        win = SimpleNamespace(github=SimpleNamespace(token=token),
                              view=view, saved=0, checks=[])
        win._save_update_prefs = lambda: setattr(
            win, "saved", win.saved + 1)
        win._open_github_account = lambda retry_check=False: \
            main_window.MainWindow._open_github_account(win, retry_check)
        win._show_github_rate_limit = lambda: \
            main_window.MainWindow._show_github_rate_limit(win)
        win._on_app_update_error_info = lambda error, manual: \
            main_window.MainWindow._on_app_update_error_info(win, error, manual)
        win._check_app_updates = lambda manual=False: win.checks.append(manual)
        return win

    def test_open_github_account_applies_and_reports_token(self):
        class FakeDialog:
            def __init__(self, token, parent):
                self.token = "new-token"
                self.action = "signed_in"

            def exec(self):
                return QDialog.Accepted

        win = self._window()
        with patch.object(main_window, "GitHubAccountDialog", FakeDialog):
            changed = main_window.MainWindow._open_github_account(win)
        self.assertFalse(changed)
        self.assertEqual(win.github.token, "new-token")
        self.assertEqual(win.saved, 1)
        self.assertEqual(win.view.statuses[-1],
                         i18n.t("status.github.signed_in"))

        class SignOutDialog(FakeDialog):
            def __init__(self, token, parent):
                self.token = ""
                self.action = "sign_out"

        with patch.object(main_window, "GitHubAccountDialog", SignOutDialog):
            main_window.MainWindow._open_github_account(win)
        self.assertEqual(win.github.token, "")
        self.assertEqual(win.view.statuses[-1],
                         i18n.t("status.github.signed_out"))

    def test_rate_limit_prompt_offers_sign_in_and_retries(self):
        win = self._window()
        seen = []

        class FakeRateLimit:
            @classmethod
            def ask(cls, parent, signed_in=False):
                seen.append(signed_in)
                return signed_in is False

        class FakeDialog:
            def __init__(self, token, parent):
                self.token = "fresh-token"
                self.action = "signed_in"

            def exec(self):
                return QDialog.Accepted

        error = DreamSortError(ErrorCode.RATE_LIMITED)
        with patch.object(main_window, "RateLimitDialog", FakeRateLimit), \
                patch.object(main_window, "GitHubAccountDialog", FakeDialog):
            main_window.MainWindow._on_app_update_error_info(win, error, True)
        self.assertEqual(seen, [False])
        self.assertEqual(win.github.token, "fresh-token")
        self.assertEqual(win.checks, [True])
        self.assertEqual(win.view.statuses[-1],
                         i18n.t("status.github.signed_in"))

        win = self._window("already-signed-in")
        seen.clear()
        with patch.object(main_window, "RateLimitDialog",
                          SimpleNamespace(ask=lambda parent, signed_in=False:
                                          seen.append(signed_in) or False)):
            main_window.MainWindow._on_app_update_error_info(win, error, True)
        self.assertEqual(seen, [True])
        self.assertEqual(win.github.token, "already-signed-in")

    def test_auto_check_reports_rate_limit_in_status_and_other_errors(self):
        win = self._window()
        error = DreamSortError(ErrorCode.RATE_LIMITED)
        main_window.MainWindow._on_app_update_error_info(win, error, False)
        self.assertEqual(win.view.statuses[-1],
                         i18n.t("status.github.rate_limited"))
        self.assertEqual(win.checks, [])

        signed_in = self._window("tok")
        main_window.MainWindow._on_app_update_error_info(
            signed_in, error, False)
        self.assertEqual(signed_in.view.statuses[-1],
                         i18n.t("status.github.rate_limited_signed_in"))

        other = DreamSortError(ErrorCode.PATH_NOT_FOUND, context="x")
        with patch.object(main_window.dialogs, "error") as error_box:
            main_window.MainWindow._on_app_update_error_info(win, other, True)
        error_box.assert_called_once_with(
            win, i18n.t("error.title.update_check_failed"), str(other))


if __name__ == "__main__":
    unittest.main()