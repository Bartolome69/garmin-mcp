"""The App Store and Google Play reviewers' demo account (Dec 20).

Both stores need an account that a reviewer can sign in with and use the whole
app, and Daash's sign-in is a Garmin login. Giving reviewers a real Garmin
account would put someone's runs and watch in front of them, and Garmin's
sign-in can ask a reviewer abroad for a code that nobody is there to read.

So one address and password, set on the server, sign in to a demo runner
instead of Garmin: a half-marathon block around today (demo/garmin.py), with
runs, sleep and readiness. Everything the app does works on it, and what a
reviewer sends "to the watch" stays in this process. Nothing reaches Garmin.

    REVIEW_DEMO_EMAIL     the address given to the stores, e.g. review@daash.run
    REVIEW_DEMO_PASSWORD  its password, 12 characters or more

With either unset, or a password shorter than that, there is no demo account
and the address signs in through Garmin like any other.
"""

from __future__ import annotations

import hmac
import json
import os
import threading
from datetime import date
from typing import Any

# What the account stores in place of a Garmin session. Never something Garmin
# hands out, so a real session can't be mistaken for it.
MARKER = '{"daash_review_demo": 1}'
MIN_PASSWORD = 12

_lock = threading.Lock()
_demo: tuple[date, Any] | None = None


def _settings() -> tuple[str, str]:
    email = os.environ.get("REVIEW_DEMO_EMAIL", "").strip().lower()
    password = os.environ.get("REVIEW_DEMO_PASSWORD", "")
    if not email or "@" not in email or len(password) < MIN_PASSWORD:
        return "", ""
    return email, password


def enabled() -> bool:
    return bool(_settings()[0])


def is_review_email(email: str) -> bool:
    wanted, _ = _settings()
    return bool(wanted) and hmac.compare_digest(email.strip().lower().encode(), wanted.encode())


def matches(email: str, password: str) -> bool:
    """The reviewers' address and password, both right. Compared in constant time."""
    wanted_email, wanted_password = _settings()
    if not wanted_email:
        return False
    email_ok = hmac.compare_digest(email.strip().lower().encode(), wanted_email.encode())
    password_ok = hmac.compare_digest(password.encode(), wanted_password.encode())
    return email_ok and password_ok


def is_marker(blob: Any) -> bool:
    if not isinstance(blob, str) or "daash_review_demo" not in blob:
        return False
    try:
        return json.loads(blob) == json.loads(MARKER)
    except ValueError:
        return False


def client() -> Any:
    """The demo runner, built afresh each day so its block stays around today.

    One for the whole process: a reviewer's changes last until the next day
    or restart, which is as long as a review needs."""
    global _demo
    today = date.today()
    with _lock:
        if _demo is None or _demo[0] != today:
            _demo = (today, _build())
        return _demo[1]


def _build() -> Any:
    from .demo.fake import _FakeHttp
    from .demo.garmin import DemoGarmin

    class _Http(_FakeHttp):
        def dumps(self) -> str:
            return MARKER

    class ReviewGarmin(DemoGarmin):
        """The demo runner, with a stored session that says what it is."""

        @property
        def client(self) -> _Http:  # type: ignore[override]
            return _Http(self)

        def login(self, *_: Any, **__: Any) -> None:
            return None

    made = ReviewGarmin()
    made.display_name = "demo-runner"
    made.full_name = "Demo Runner"
    return made
