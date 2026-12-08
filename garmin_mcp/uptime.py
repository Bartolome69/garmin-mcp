"""Heartbeat pings to an outside uptime monitor (Dec 4).

A monitor that asks "does this URL answer?" can't tell a server that answers but
can't write (the 4 Dec disk-full outage) or whose background jobs have stopped.
Here the server tells the monitor it is well: once a minute, and only when it
is. When the pings stop, the monitor raises the alarm.

    BETTERSTACK_HEARTBEAT_WEB_URL     the web process: pinged when its database write check passes
    BETTERSTACK_HEARTBEAT_WORKER_URL  the background worker: pinged while its dispatcher is running

Each URL carries a secret token, so they are Fly secrets, never in the repo, and
never logged. Unset, nothing is sent. A ping that fails is dropped: monitoring
never stops the server.
"""

from __future__ import annotations

import logging
import os
import threading
import urllib.request

log = logging.getLogger(__name__)

TIMEOUT_S = 5
ENV = {"web": "BETTERSTACK_HEARTBEAT_WEB_URL", "worker": "BETTERSTACK_HEARTBEAT_WORKER_URL"}


def url_for(kind: str) -> str:
    return os.environ.get(ENV[kind], "").strip()


def _send(url: str) -> None:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=TIMEOUT_S):
            pass
    except Exception as exc:  # noqa: BLE001 - never the URL: it holds the token
        log.warning("uptime heartbeat not sent: %s", type(exc).__name__)


def ping(kind: str, wait: bool = False) -> bool:
    """Tell the monitor this process is well. False if no URL is set. Not waited for unless asked."""
    url = url_for(kind)
    if not url.startswith("https://"):
        return False
    if wait:
        _send(url)
    else:
        threading.Thread(target=_send, args=(url,), name="uptime-ping", daemon=True).start()
    return True
