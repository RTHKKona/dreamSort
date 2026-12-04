import os
import ssl
import sys

from dreamsort import network
from dreamsort.gamebanana.client import GameBananaClient


if not getattr(sys, "frozen", False):
    raise RuntimeError("TLS check must run in a frozen executable")

os.environ.pop("SSL_CERT_FILE", None)
os.environ.pop("SSL_CERT_DIR", None)
network.ssl.create_default_context = lambda: ssl.SSLContext(
    ssl.PROTOCOL_TLS_CLIENT)
context = network.https_context()
if (context.cert_store_stats()["x509_ca"] == 0
        or context.verify_mode != ssl.CERT_REQUIRED
        or not context.check_hostname):
    raise RuntimeError("Frozen executable has no verified CA trust store")
print("Frozen executable has bundled CA certificates and verifies TLS")
if "--gamebanana" in sys.argv:
    results = GameBananaClient(timeout=10).search_mods(limit=1)
    if not results:
        raise RuntimeError("GameBanana returned no search results")
    print("Frozen executable successfully searched GameBanana")
