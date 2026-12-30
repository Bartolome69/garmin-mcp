"""One set of trusted certificates for every connection to Garmin (Dec 30).

requests and urllib3 give each new HTTPS connection a TLS context of its own, and
each context loads the whole certificate bundle again: about 0.6 MB of OpenSSL's
memory and 4 ms of CPU a time. Every person's Garmin client holds a few
connections, and a connection Garmin has closed gets a new context when it is
opened again. Memory then rose with the people using Daash, 100 MB to 1,000 MB in
a day, and stayed there after they left: those thousands of small blocks leave the
allocator's memory too broken up to hand back. tracemalloc can't see any of it,
since it is OpenSSL's memory and not Python's.

The context holds the certificates to trust and nothing about anyone: sign-in
tokens travel in each request's headers, and each client keeps its own
connections. Certificates and host names are checked exactly as before.
"""

from __future__ import annotations

import contextlib
import ssl
import threading
from typing import Any

from requests import adapters
from urllib3.util import ssl_

_LOCK = threading.Lock()
_CONTEXT: list[ssl.SSLContext] = []


def shared_context() -> ssl.SSLContext:
    """The one context, made the first time it is asked for."""
    with _LOCK:
        if not _CONTEXT:
            context = ssl_.create_urllib3_context()
            context.load_verify_locations(adapters.DEFAULT_CA_BUNDLE_PATH)
            # urllib3 sets this again on every connection. OpenSSL frees the old value as it does,
            # which isn't safe while another thread is starting a connection from the same context,
            # so it is set once here and later calls do nothing.
            context.set_alpn_protocols(ssl_.ALPN_PROTOCOLS)
            context.set_alpn_protocols = lambda _protocols: None  # type: ignore[method-assign]
            _CONTEXT.append(context)
        return _CONTEXT[0]


class SharedCertificates(adapters.HTTPAdapter):
    """requests' own adapter, with the shared context for ordinary verified requests. One with its
    own bundle (REQUESTS_CA_BUNDLE), a client certificate or no checking is left to requests."""

    @staticmethod
    def _ordinary(verify: Any, cert: Any) -> bool:
        return verify is True and not cert

    def build_connection_pool_key_attributes(self, request: Any, verify: Any, cert: Any = None) -> Any:
        host, pool = super().build_connection_pool_key_attributes(request, verify, cert)
        if self._ordinary(verify, cert) and host.get("scheme") == "https":
            pool["ssl_context"] = shared_context()
        return host, pool

    def cert_verify(self, conn: Any, url: str, verify: Any, cert: Any) -> None:
        if self._ordinary(verify, cert) and url.lower().startswith("https"):
            # The context has the bundle already; naming the file here would load it again each time.
            conn.cert_reqs = "CERT_REQUIRED"
            return
        super().cert_verify(conn, url, verify, cert)


def share_certificates(client: Any) -> None:
    """Have this Garmin client's API connections use the shared context. A client without that
    session (an older garminconnect, a test double) is left as it is."""
    session = getattr(getattr(client, "client", None), "_api_session", None)
    if not callable(getattr(session, "mount", None)):
        return
    with contextlib.suppress(Exception):
        was = session.get_adapter("https://")
        session.mount("https://", SharedCertificates(
            pool_connections=was._pool_connections, pool_maxsize=was._pool_maxsize, max_retries=was.max_retries))
