"""Links to /app open the native app (Dec 18): the two files a phone checks on this host.

/.well-known/assetlinks.json (Android App Links) and /.well-known/apple-app-site-association
(iOS Universal Links) name run.daash.app from DAASH_ANDROID_CERT_SHA256 and DAASH_IOS_TEAM_ID.
Unset, they claim nothing, so links keep opening in the browser. The handoff counts a link the
native app opened (opened_in=native).

    .venv/bin/python tests/native_links_test.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["GARMIN_MCP_DB"] = tempfile.mktemp(suffix=".sqlite3")
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "https://daash.test"
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
for k in ("DAASH_ANDROID_CERT_SHA256", "DAASH_IOS_TEAM_ID"):
    os.environ.pop(k, None)
from cryptography.fernet import Fernet  # noqa: E402

os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

from garmin_mcp import session as session_mod  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

session_mod.build_client = lambda **_: DemoGarmin()

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import analytics, store  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

SENT: list[dict] = []
analytics._post = SENT.append
analytics._fetch_flags = lambda who: {}

FAILURES: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  ({str(detail)[:300]})" if not ok and detail else ""))
    if not ok:
        FAILURES.append(name)


PRINT = "ab" * 32
PLAY = "14:6D:E9:83:C5:73:06:50:D8:EE:B9:95:2F:34:FC:64:16:A0:83:42:E6:1D:BE:A8:8A:04:96:B2:3F:CF:44:E5"


def main() -> None:
    with TestClient(hosted.build_app(), base_url="http://localhost") as client:
        print("nothing set: nothing claimed")
        r = client.get("/.well-known/assetlinks.json")
        check("assetlinks answers an empty list", r.status_code == 200 and r.json() == [], r.text)
        r = client.get("/.well-known/apple-app-site-association")
        check("the Apple file answers with no apps", r.status_code == 200 and r.json() == {"applinks": {"details": []}}, r.text)

        print("\nset: the app may open /app")
        os.environ["DAASH_ANDROID_CERT_SHA256"] = f"{PRINT}, {PLAY.lower()} ,nonsense"
        os.environ["DAASH_IOS_TEAM_ID"] = "abcde12345"
        r = client.get("/.well-known/assetlinks.json")
        body = r.json()
        target = body[0]["target"] if body else {}
        check("assetlinks is JSON, served without a redirect",
              r.status_code == 200 and r.headers["content-type"].startswith("application/json"), r.headers)
        check("it names the app's package and the handle_all_urls relation",
              target.get("package_name") == "run.daash.app" and target.get("namespace") == "android_app"
              and body[0]["relation"] == ["delegate_permission/common.handle_all_urls"], body)
        check("each fingerprint in Google's form (upper-case pairs, colons); a bad one dropped",
              target.get("sha256_cert_fingerprints") == [":".join(["AB"] * 32), PLAY], target)
        for path in ("/.well-known/apple-app-site-association", "/apple-app-site-association"):
            r = client.get(path)
            details = r.json()["applinks"]["details"]
            check(f"{path}: JSON for the team's app, /app only",
                  r.status_code == 200 and r.headers["content-type"].startswith("application/json")
                  and details == [{"appIDs": ["ABCDE12345.run.daash.app"], "components": [{"/": "/app"}, {"/": "/app/"}]}],
                  r.text)
        os.environ["DAASH_IOS_TEAM_ID"] = "short"
        check("a team id that isn't 10 characters claims nothing",
              client.get("/.well-known/apple-app-site-association").json() == {"applinks": {"details": []}})

        print("\nthe native app spends a card's code")
        subject = store.save_user("r***@example.com", "{}")
        code = store.new_handoff(subject)
        since = len(SENT)
        r = client.post("/app/api/sign-in/handoff", json={"code": code, "source": "card", "app": "native"})
        check("the native app gets tokens for it", r.status_code == 200 and bool(r.json().get("access_token")), r.text)
        time.sleep(0.2)
        opened = [e for e in SENT[since:] if e.get("event") == "app_magic_link_opened"]
        check("and the open is counted as the native app's",
              bool(opened) and opened[0]["properties"].get("opened_in") == "native", opened)
        r = client.post("/app/api/sign-in/handoff", json={"code": code, "source": "card", "app": "native"})
        check("a second open of the same link is refused as used", r.status_code == 401 and r.json().get("result") == "used", r.text)
        since = len(SENT)
        client.post("/app/api/sign-in/handoff", json={"code": store.new_handoff(subject), "source": "card"})
        time.sleep(0.2)
        opened = [e for e in SENT[since:] if e.get("event") == "app_magic_link_opened"]
        check("the web app's opens carry no opened_in", bool(opened) and "opened_in" not in opened[0]["properties"], opened)

    print("\n" + ("ALL PASS" if not FAILURES else f"{len(FAILURES)} FAILED: {FAILURES}"))
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
