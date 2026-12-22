"""The store reviewers' demo account (review_demo.py).

What is worth proving: the reviewers' address and password sign the app in
through its usual Garmin form without Garmin being asked; the account then
answers Today and Plan from the demo runner; a wrong password, or the address
with the switch off, is refused without Garmin either; any other address still
goes to Garmin; and with the switch turned off later, the account's stored
session is a closed one, not a Garmin sign-in.

    .venv/bin/python tests/review_demo_test.py
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-review-demo-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"
os.environ.pop("GARMIN_MCP_POSTHOG_KEY", None)
for name in ("DEMO_RAN", "DEMO_READINESS", "DEMO_MIXED"):
    os.environ.pop(name, None)

EMAIL = "review@daash.example"
PASSWORD = "correct-horse-battery"
os.environ["REVIEW_DEMO_EMAIL"] = EMAIL
os.environ["REVIEW_DEMO_PASSWORD"] = PASSWORD

from garmin_mcp import session as session_mod  # noqa: E402

GARMIN_ASKED: list[str] = []


def _no_garmin(**kwargs):  # noqa: ANN003, ANN202
    GARMIN_ASKED.append(str(kwargs.get("email") or ""))
    raise RuntimeError("Garmin was asked")


session_mod.build_client = _no_garmin

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import oauth, review_demo, store  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

failures: list[str] = []
NATIVE = oauth.NATIVE_CALLBACK


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


def start(client: TestClient) -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    r = client.get("/authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": oauth.APP_CLIENT_ID, "redirect_uri": NATIVE, "code_challenge": challenge,
        "code_challenge_method": "S256", "state": "s-review", "resource": "http://localhost/mcp"}), follow_redirects=False)
    flow = urllib.parse.parse_qs(urllib.parse.urlparse(r.headers.get("location", "")).query).get("flow", [""])[0]
    return flow, verifier


def main() -> int:
    client = TestClient(hosted.build_app(), base_url="http://localhost")

    check("a password shorter than 12 characters leaves the switch off", (
        os.environ.__setitem__("REVIEW_DEMO_PASSWORD", "short") or not review_demo.enabled()))
    os.environ["REVIEW_DEMO_PASSWORD"] = PASSWORD
    check("with both set it is on", review_demo.enabled())

    flow, _ = start(client)
    r = client.post("/connect", data={"email": EMAIL, "password": "not-the-password", "flow": flow},
                    follow_redirects=False)
    check("a wrong password for the reviewers' address is refused", r.status_code == 401, f"{r.status_code}")
    check("and Garmin isn't asked", GARMIN_ASKED == [], str(GARMIN_ASKED))

    flow, verifier = start(client)
    r = client.post("/connect", data={"email": "  Review@Daash.Example ", "password": PASSWORD, "flow": flow},
                    follow_redirects=False)
    back = r.headers.get("location", "")
    check("the reviewers' address and password come back to the app with a code",
          r.status_code == 303 and back.startswith(NATIVE + "?code="), f"{r.status_code} {back[:80]} {r.text[:200]}")
    check("without asking Garmin", GARMIN_ASKED == [], str(GARMIN_ASKED))
    code = urllib.parse.parse_qs(urllib.parse.urlparse(back).query).get("code", [""])[0]
    tokens = client.post("/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": NATIVE,
                                         "client_id": oauth.APP_CLIENT_ID, "code_verifier": verifier}).json()
    auth = {"Authorization": f"Bearer {tokens.get('access_token', '')}", "X-Daash-Layout": "native"}
    subject = (store.load_oauth_token(tokens.get("access_token", ""), "access") or {}).get("subject", "")
    check("the account stores the demo marker, not a Garmin session",
          review_demo.is_marker(store.load_blob(subject)), str(store.load_blob(subject))[:60])

    today = client.get("/app/api/v1/today", headers=auth)
    body = today.json() if today.status_code == 200 else {}
    check("Today answers from the demo runner", today.status_code == 200 and any(
        str(k).startswith("Week ") for k in body.get("kicker") or []), today.text[:200])
    plan = client.get("/app/api/v1/plan", headers=auth)
    check("Plan answers with the demo block", plan.status_code == 200 and plan.json().get("plan"), plan.text[:200])
    runs = client.get("/app/api/v1/runs", headers=auth)
    check("Runs answers", runs.status_code == 200, runs.text[:200])
    check("the PWA's Today answers too", client.get("/app/api/today", headers=auth).status_code == 200)
    check("still without asking Garmin", GARMIN_ASKED == [], str(GARMIN_ASKED))

    flow, _ = start(client)
    client.post("/connect", data={"email": "someone@example.test", "password": PASSWORD, "flow": flow},
                follow_redirects=False)
    check("any other address still signs in through Garmin", GARMIN_ASKED == ["someone@example.test"],
          str(GARMIN_ASKED))
    GARMIN_ASKED.clear()

    os.environ.pop("REVIEW_DEMO_PASSWORD")
    hosted._SESSIONS.clear()
    closed = session_mod.GarminSession(tokenstore=lambda: store.load_blob(subject), reconnect_hint="sign in again")
    try:
        closed.client()
        said = "opened"
    except session_mod.GarminAuthError as exc:
        said = str(exc)
    check("switched off, the stored demo session is closed, not tried on Garmin",
          said == "sign in again" and GARMIN_ASKED == [], f"{said} {GARMIN_ASKED}")
    flow, _ = start(client)
    client.post("/connect", data={"email": EMAIL, "password": PASSWORD, "flow": flow}, follow_redirects=False)
    check("and the address is then an ordinary Garmin sign-in", GARMIN_ASKED == [EMAIL], str(GARMIN_ASKED))

    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
