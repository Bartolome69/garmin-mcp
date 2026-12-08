"""The Daash app for marketing screenshots: the real server, a made-up athlete, a fixed day.

    .venv/bin/python scripts/marketing-shots/server.py     # http://localhost:8790, prints a signed-in link

It is scripts/app_dev.py with three differences: the Garmin stand-in is the marketing athlete
(athlete.py), the clock is held at the Wednesday of week 5 so the pictures never change, and a short
Coach chat is already in the thread. No model is called, nothing is sent anywhere, and nothing here
reaches Garmin. shoot.js starts this itself; run it alone to look around in a browser.
"""

from __future__ import annotations

import os
import secrets
import sys
import time
from datetime import timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import time_machine  # noqa: E402

import athlete  # noqa: E402

# Before anything reads the time: the whole server lives on the athlete's Wednesday morning.
time_machine.travel(athlete.NOW.replace(tzinfo=timezone.utc), tick=True).start()

PORT = int(os.environ.get("PORT", "8790"))
SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "daash-marketing-shots"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"shots-{os.getpid()}.sqlite3")
os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = f"http://localhost:{PORT}"
os.environ["PORT"] = str(PORT)
os.environ.setdefault("GARMIN_MCP_HOST", "127.0.0.1")
# Nothing is counted and nobody is messaged from here.
for name in ("GARMIN_MCP_POSTHOG_KEY", "CHAT_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
    os.environ.pop(name, None)

from garmin_mcp import session as session_mod  # noqa: E402
from tests import fake_garmin  # noqa: E402

DEMO = athlete.MarketingGarmin()
fake_garmin._FakeHttp.dumps = lambda self: '{"di_token": "demo"}'
session_mod.build_client = lambda **_: DEMO

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import store, support_mail  # noqa: E402

support_mail.can_send = lambda: False


def main() -> None:
    email = "sam@example.com"
    user_token = store.save_user(session_mod.mask_email(email), '{"di_token": "demo"}',
                                 email_hash=store.email_fingerprint(email), email=email)
    person = store.email_fingerprint(email)
    thread = store.chat_thread(person)
    for role, text in athlete.CHAT:
        store.chat_add(thread, person, role, "sent" if role == "user" else "done", text)
    token = secrets.token_urlsafe(32)
    store.save_oauth_token(token, kind="access", client_id="daash-marketing-shots", subject=user_token,
                           scopes="", resource=None, expires_at=int(time.time()) + 30 * 86400)
    print(f"READY http://localhost:{PORT}/app/#dev-token={token}", flush=True)
    hosted.main()


if __name__ == "__main__":
    main()
