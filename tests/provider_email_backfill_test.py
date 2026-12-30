"""The one-off that puts provider sign-ups' emails on their PostHog profiles (scripts/backfill_provider_emails.py).

Runs as its own process, as on the server, against a scratch database and a
stand-in PostHog that keeps what it is sent and applies it. Nothing reaches the
internet.

What has to hold:
- a dry run sends nothing and prints counts by provider and masked emails only;
- --send sends one $identify per provider account with a stored email, on the
  distinct id that account's events use, and skips profiles that have an email;
- it never touches Garmin accounts, and never sends a plain $set;
- a second run sends nothing;
- without a personal API key, or when PostHog can't say who has an email, --send
  sends nothing.

    .venv/bin/python tests/provider_email_backfill_test.py
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRATCH = tempfile.TemporaryDirectory()
os.environ["GARMIN_MCP_DB"] = str(Path(SCRATCH.name) / "test.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()

from garmin_mcp import analytics, store  # noqa: E402
from garmin_mcp.session import mask_email  # noqa: E402

PROFILES: dict[str, dict] = {}  # distinct id -> person properties
QUERIES: list[dict] = []
BATCHES: list[dict] = []
STATE = {"query_status": 200}
failures: list[str] = []


class PostHog(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        status, answer = 200, {}
        if self.path == "/api/projects/127720/query/":
            QUERIES.append(body)
            status = STATE["query_status"] if self.headers.get("Authorization") == "Bearer phx_test" else 401
            asked = re.findall(r"'([0-9a-f]{32})'", body["query"]["query"])
            answer = {"results": [[i, bool(PROFILES[i].get("email"))] for i in asked if i in PROFILES]} if status == 200 else {}
        elif self.path == "/batch/":
            BATCHES.append(body)
            for e in body["batch"]:
                person = PROFILES.setdefault(e["distinct_id"], {})
                person.update(e["properties"].get("$set", {}))
                for k, v in e["properties"].get("$set_once", {}).items():
                    person.setdefault(k, v)
        else:
            status = 404
        data = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


HTTPD = ThreadingHTTPServer(("127.0.0.1", 0), PostHog)
threading.Thread(target=HTTPD.serve_forever, daemon=True).start()


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


def run(*args: str, key: str = "phx_test") -> tuple[int, str]:
    env = {**os.environ, "GARMIN_MCP_POSTHOG_KEY": "phc_test", "POSTHOG_PERSONAL_API_KEY": key,
           "GARMIN_MCP_POSTHOG_HOST": f"http://127.0.0.1:{HTTPD.server_address[1]}"}
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "backfill_provider_emails.py"), *args],
                          env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    return done.returncode, done.stdout + done.stderr


def account(provider: str, external_id: str, email: str | None) -> str:
    """A provider sign-up, as the Allow page leaves it. Returns the PostHog id its events use."""
    token = store.save_provider_user(provider, external_id, {"access_token": "t"})
    if email:
        store.set_user_email(token, email, mask_email(email))
    return analytics.distinct_id(store.get_user(token).email_hash or token)


def main() -> int:
    store.init_db()
    coros = account("intervals", "i1", "coros-friend@example.com")
    suunto = account("suunto", "s1", "suunto-friend@example.com")
    polar = account("polar", "p1", "polar-friend@example.com")
    account("intervals", "i2", None)
    garmin_email = "garmin-runner@example.com"
    store.save_user(mask_email(garmin_email), "{}", email_hash=store.email_fingerprint(garmin_email), email=garmin_email)
    garmin = analytics.distinct_id(store.email_fingerprint(garmin_email))
    # coros has a profile with no email, suunto one with an email changed by hand, polar no profile yet.
    PROFILES.update({coros: {"friend": True}, suunto: {"email": "changed-by-hand@example.com"}, garmin: {}})

    print("dry run")
    code, said = run()
    check("sends nothing", code == 0 and not BATCHES and "Dry run: nothing sent" in said, said)
    check("counts by provider, and who already has an email",
          "Intervals.icu: 2 accounts, 1 with no email kept, 0 unreadable, 0 already have one on their profile, 1 to set" in said
          and "Suunto: 1 accounts, 0 with no email kept, 0 unreadable, 1 already have one on their profile, 0 to set" in said
          and "Polar: 1 accounts" in said, said)
    check("masked emails only, no ids or keys", "c***********@example.com" in said and "friend@" not in said
          and "runner@" not in said and coros not in said and "phx_" not in said and "phc_" not in said, said)
    asked = len(QUERIES)
    code, said = run(key="")
    check("without a personal API key it still counts, asks PostHog nothing and says it couldn't check",
          code == 0 and not BATCHES and len(QUERIES) == asked and "Profiles not checked" in said, said)

    print("--send")
    code, said = run("--send", key="")
    check("without a personal API key: refused, nothing sent", code == 1 and not BATCHES and "nothing sent" in said, said)
    STATE["query_status"] = 500
    code, said = run("--send")
    check("PostHog can't say who has an email: nothing sent", code == 1 and not BATCHES and "HTTP 500" in said, said)
    STATE["query_status"] = 200
    code, said = run("--send")
    events = [e for b in BATCHES for e in b["batch"]]
    check("one $identify each for the two without an email; the one with an email and the Garmin account are skipped",
          code == 0 and [(e["event"], e["distinct_id"]) for e in events] == [("$identify", coros), ("$identify", polar)], said)
    check("only $set_once, so an email set in between stays",
          all(set(e["properties"]) == {"$set_once", "$process_person_profile", "$lib"} for e in events), str(events))
    check("the profiles end up right", PROFILES[coros] == {"friend": True, "email": "coros-friend@example.com"}
          and PROFILES[polar] == {"email": "polar-friend@example.com"}
          and PROFILES[suunto] == {"email": "changed-by-hand@example.com"} and PROFILES[garmin] == {}, str(PROFILES))
    check("still masked in what it prints", "friend@" not in said, said)

    before = len(BATCHES)
    code, said = run("--send")
    check("a second run sends nothing", code == 0 and len(BATCHES) == before and "Sent 0" in said, said)

    print("many people")
    for i in range(60):
        account("intervals", f"many{i}", f"many-{i}@example.com")
    code, said = run("--send")
    check("in batches of 50", code == 0 and [len(b["batch"]) for b in BATCHES[before:]] == [50, 10], said[-300:])

    HTTPD.shutdown()
    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
