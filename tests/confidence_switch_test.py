"""Who gets the new Goal confidence, over the real routes (garmin_mcp/confidence_switch.py). No Garmin, no model.

    python tests/confidence_switch_test.py
"""

from __future__ import annotations

import os
import secrets
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(Path(tempfile.mkdtemp()) / "switch.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
os.environ["DAASH_PRO_TRIAL_DAYS"] = "0"
for name in ("DAASH_CONFIDENCE", "DAASH_PRO", "DAASH_PRO_TESTERS", "DAASH_PRO_LINK_MONTHLY"):
    os.environ.pop(name, None)

from garmin_mcp import session as session_mod  # noqa: E402
from tests.confidence_personas import personas, plan_answer  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

DEMO = DemoGarmin()
session_mod.build_client = lambda **_: DEMO

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import analytics, clock, confidence_switch, pro, server, store, support  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

SENT: list[dict] = []
analytics._post = SENT.append
analytics._fetch_flags = lambda who: {}
FAILED: list[str] = []
GETS = ("/app/api/confidence", "/app/api/v1/confidence")


RUNNER = personas(clock.today())["marathon-330"]


async def _plan(*_a, **_k):
    return plan_answer(RUNNER)


async def _runs(since, _today):
    return [r for r in RUNNER.runs if r["startTimeLocal"][:10] >= since.isoformat()]


server.get_plan, server._activities_from = _plan, _runs   # both scorers read these


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {str(detail)[:300]}" if not ok else ""))
    if not ok:
        FAILED.append(name)


def person(email: str) -> tuple[str, dict[str, str]]:
    who = store.email_fingerprint(email)
    user = store.save_user(session_mod.mask_email(email), '{"di_token": "x"}', email_hash=who, email=email)
    token = secrets.token_urlsafe(24)
    store.save_oauth_token(token, kind="access", client_id="daash-app", subject=user, scopes="", resource=None,
                           expires_at=int(time.time()) + 3600)
    return who, {"Authorization": f"Bearer {token}"}


def setting(**env: str | None) -> None:
    for name, value in env.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def seen() -> int:
    time.sleep(0.3)
    return len([e for e in SENT if e["event"] == "confidence_assessed"])


def kept(who: str) -> list[str]:
    return [k for k in ("weeks", "builds", "feel") if store.confidence_note(who, k)]


def is_old(client: TestClient, auth: dict[str, str]) -> bool:
    """Both apps get the old answer whole, with nothing of the new one."""
    for path in GETS:
        r = client.get(path, headers=auth)
        got = r.json()
        if r.status_code != 200 or got.get("state") != "ok" or not (got.get("how") and got.get("next_step") and got.get("factors")):
            print("       ", r.status_code, r.text[:400])
            return False
        if {"version", "feel", "change", "trend", "actions", "gap", "can_target", "import_history"} & set(got):
            print("        new in it:", sorted(got))
            return False
    return True


def is_new(client: TestClient, auth: dict[str, str]) -> bool:
    return all(client.get(path, headers=auth).json().get("version") for path in GETS)


def locked(client: TestClient, auth: dict[str, str]) -> bool:
    return bool(client.get(GETS[0], headers=auth).json().get("locked"))


def is_locked(client: TestClient, auth: dict[str, str]) -> bool:
    got = client.get(GETS[0], headers=auth).json()
    return bool(got.get("version") and got.get("locked")) and got.get("teaser") and not got.get("factors") and not {"gap", "actions", "trend"} & set(got)


def token_of(who: str) -> str:
    with store._connect() as conn:
        return conn.execute("SELECT user_token FROM users WHERE email_hash = ?", (who,)).fetchone()[0]


def broken(*_a, **_k):
    raise RuntimeError("no store")


def main() -> None:
    with TestClient(hosted.build_app(), base_url="http://localhost") as client:
        tester, mine = person("tester@example.com")
        other, theirs = person("someone@example.com")

        print("nothing set")
        check("the switch is on test", confidence_switch.mode() == "test")
        check("with no tester list, nobody gets the new one", is_old(client, mine) and is_old(client, theirs))
        check("someone who isn't signed in counts as nobody", not confidence_switch.on_for(None))

        print("one tester")
        setting(DAASH_PRO_TESTERS=analytics.distinct_id(tester))
        for word in (None, "off", "test", "on"):
            setting(DAASH_PRO=word)
            check(f"with Pro {word or 'unset'}: new for the tester, the old one for everyone else", is_new(client, mine) and is_old(client, theirs))
        setting(DAASH_PRO=None)
        setting(DAASH_PRO_TESTERS=f"nobody, {tester}")
        check("an email fingerprint names a tester too", is_new(client, mine) and is_old(client, theirs))

        print("what's kept, counted and accepted")
        check("the tester's week is kept", "weeks" in kept(tester), kept(tester))
        check("nothing is kept for anyone else", not kept(other), kept(other))
        before = seen()
        client.get(GETS[0], headers=theirs), client.get(GETS[1], headers=theirs)
        check("their screens send no event", seen() == before)
        client.get(GETS[0], headers=mine)
        check("the tester's does", seen() == before + 1)
        for base in ("/app/api/", "/app/api/v1/"):
            a = client.post(base + "confidence/target", headers=theirs, json={"target": "finish"})
            b = client.post(base + "confidence/feel", headers=theirs, json={"answer": "too_slow"})
            check(f"{base}: a goal or an answer from anyone else is refused", (a.status_code, b.status_code) == (400, 400)
                  and a.json()["error"] == b.json()["error"] == confidence_switch.NOT_YET, (a.text, b.text))
        check("and still nothing is kept", not kept(other) and not store.native_prefs(other), store.native_prefs(other))
        r = client.post("/app/api/v1/confidence/target", headers=mine, json={"target": "finish"})
        check("the tester can set theirs", r.status_code == 200 and r.json()["goal"]["status"] == "finish_only", r.text)

        print("the Pro pilot")
        member, joined = person("member@example.com")
        full, waiting = person("not-joined@example.com")
        payer, paying = person("payer@example.com")
        store.join_pro_pilot(support.ref_for(member), "official", 200)
        with store._connect() as conn:
            conn.execute("UPDATE users SET route = 'official'")
        store.save_pro_subscription(support.ref_for(payer), plan="monthly", status="active", subscription="sub_1", customer="cus_1",
                                    price=None, current_period_end=int(time.time()) + 30 * 86400, updated_at=int(time.time()))
        setting(DAASH_PRO="test", DAASH_PRO_LINK_MONTHLY="https://buy.stripe.com/test_monthly")
        check("before it opens, a place in it changes nothing", is_old(client, joined))
        setting(DAASH_PRO="pilot")
        check("a member gets the new one, locked until they pay", is_locked(client, joined))
        check("nobody else does, joined or not asked", is_old(client, waiting) and is_old(client, theirs))
        check("a subscriber gets it whole", is_new(client, paying) and not locked(client, paying))
        check("the tester still does", is_new(client, mine))
        r = client.post("/app/api/v1/confidence/target", headers=joined, json={"target": "finish"})
        check("a member can set a goal, and the reply is locked too", r.status_code == 200 and r.json().get("version")
              and not r.json().get("factors") and "gap" not in r.json(), r.text)
        setting(DAASH_PRO_LINK_MONTHLY=None)
        check("with no way to pay, a member is back on the old one, unlocked", is_old(client, joined))
        setting(DAASH_PRO_LINK_MONTHLY="https://buy.stripe.com/test_monthly")
        was, store.pro_pilot = store.pro_pilot, broken
        check("a check that fails gives the old one, not an error", is_old(client, joined))
        store.pro_pilot = was
        with store._connect() as conn:
            conn.execute("UPDATE users SET route = 'suunto' WHERE email_hash = ?", (member,))
        check("nor one whose Pro is Coach alone", not pro.sells_confidence(token_of(member), member))
        with store._connect() as conn:
            conn.execute("UPDATE users SET route = 'official' WHERE email_hash = ?", (member,))
        setting(DAASH_PRO="off")
        check("rolled back: members on the old one, the subscriber keeps the new one",
              is_old(client, joined) and is_new(client, paying))
        setting(DAASH_PRO=None, DAASH_PRO_LINK_MONTHLY=None)

        print("off, on, and a typo")
        setting(DAASH_CONFIDENCE="off")
        check("off is the old one for everyone, a finish-only goal included", is_old(client, mine) and is_old(client, theirs))
        setting(DAASH_CONFIDENCE="On")
        check("on is the new one for everyone", is_new(client, mine) and is_new(client, theirs))
        setting(DAASH_PRO_TESTERS=None)
        check("and needs no tester list", is_new(client, theirs))
        setting(DAASH_CONFIDENCE="onn")
        check("a word it doesn't know never opens it", is_old(client, theirs))

    print(f"\n{len(FAILED)} failed: {FAILED}" if FAILED else "\nall passed")
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
