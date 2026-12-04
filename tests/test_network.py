import os
import ssl
import unittest
from unittest.mock import MagicMock, patch

import certifi

from dreamsort import network
from dreamsort.gamebanana.client import GameBananaClient, GBError
from dreamsort.github.client import GitHubClient
from dreamsort.workers.download import DownloadWorker


class NetworkTests(unittest.TestCase):
    def tearDown(self):
        network.https_context.cache_clear()

    def test_frozen_context_adds_bundled_roots_to_system_roots(self):
        context = MagicMock()
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(network.sys, "frozen", True, create=True), \
                patch.object(network.ssl, "create_default_context",
                             return_value=context):
            self.assertIs(network.https_context(), context)
            self.assertIs(network.https_context(), context)

        context.load_verify_locations.assert_called_once_with(
            cafile=certifi.where())

    def test_source_and_explicit_certificate_overrides_are_preserved(self):
        for frozen, environment in (
                (False, {}),
                (True, {"SSL_CERT_FILE": "/custom/ca.pem"}),
                (True, {"SSL_CERT_DIR": "/custom/certs"})):
            with self.subTest(frozen=frozen, environment=environment):
                network.https_context.cache_clear()
                context = MagicMock()
                with patch.dict(os.environ, environment, clear=True), \
                        patch.object(network.sys, "frozen", frozen, create=True), \
                        patch.object(network.ssl, "create_default_context",
                                     return_value=context):
                    self.assertIs(network.https_context(), context)
                context.load_verify_locations.assert_not_called()

    def test_bundled_roots_work_without_system_roots(self):
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(network.sys, "frozen", True, create=True), \
                patch.object(network.ssl, "create_default_context",
                             side_effect=lambda: ssl.SSLContext(
                                 ssl.PROTOCOL_TLS_CLIENT)):
            context = network.https_context()
        self.assertGreater(context.cert_store_stats()["x509_ca"], 0)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_all_http_clients_use_shared_context(self):
        context = ssl.create_default_context()
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b"{}"
        response.headers = {}
        response.status = 200
        response.geturl.return_value = "https://gamebanana.com/example.zip"
        with patch("urllib.request.urlopen", return_value=response) as urlopen, \
                patch("dreamsort.gamebanana.client.https_context",
                      return_value=context), \
                patch("dreamsort.github.client.https_context",
                      return_value=context), \
                patch("dreamsort.workers.download.https_context",
                      return_value=context):
            GameBananaClient()._request_json("https://gamebanana.com")
            GameBananaClient().probe_file("123")
            GitHubClient()._get("https://api.github.com")
            DownloadWorker({
                "url": "https://gamebanana.com/example.zip",
                "dest": "/tmp/example.zip",
            })._fetch_once({})

        self.assertEqual(urlopen.call_count, 4)
        for call in urlopen.call_args_list:
            self.assertIs(call.kwargs["context"], context)

    def test_image_opener_uses_shared_context(self):
        context = ssl.create_default_context()
        opener = MagicMock()
        opener.open.side_effect = OSError("test")
        with patch("dreamsort.gamebanana.client.https_context",
                   return_value=context), \
                patch("urllib.request.build_opener",
                      return_value=opener) as build_opener:
            with self.assertRaisesRegex(GBError, "test"):
                GameBananaClient().fetch_image(
                    "https://images.gamebanana.com/image.png")
        handler = build_opener.call_args.args[1]
        self.assertIs(handler._context, context)


if __name__ == "__main__":
    unittest.main()
