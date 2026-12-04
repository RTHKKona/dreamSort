import os
import ssl
import sys
from functools import lru_cache

import certifi


@lru_cache(maxsize=1)
def https_context():
    context = ssl.create_default_context()
    if (getattr(sys, "frozen", False)
            and "SSL_CERT_FILE" not in os.environ
            and "SSL_CERT_DIR" not in os.environ):
        context.load_verify_locations(cafile=certifi.where())
    return context
