"""Signing up, and back in, with Polar alone (garmin_mcp/polar_signup.py, provider_signup.py).

Runs against the same stand-in AccessLink as tests/polar_test.py (imported from
it: made-up data in the documented shapes, nothing reaches the internet).

What has to hold:
- off by default: nothing about Polar on the Connect page, /polar/signup is a 404,
  and the watch list's Polar row goes to the Intervals.icu guide when that's on;
- invite: /connect?polar=<word> turns it on in that browser only, and the watch
  list's Polar row goes straight to Polar's sign-in;
- a sign-up from Claude: Polar Flow's page (client id, Daash's one redirect,
  read_all), back to the callback the Connect card uses, the person registered
  with Daash's client, then an account keyed on Polar's user id (route and
  provider 'polar', no Garmin session, no name kept), the email asked on the
  Allow page, then Claude's token is the new account's;
- the same Polar account again finds the same Daash account; a browser no
  longer invited can't make one (and the person is de-registered at Polar);
- what the account reads: Polar's exercises alone, one exercise's summary, its
  night with Nightly Recharge, Daash's own readiness from its sleep, HRV and
  load, the connection status; everything else is a plain sentence; only those
  tools are listed, with its own instructions; credited to Polar;
- the app's screens answer for it; Polar can't be disconnected on its own;
  deleting the account de-registers at Polar;
- Garmin accounts see nothing new.

    .venv/bin/python tests/polar_signup_test.py
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import sys
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests import polar_test as base  # noqa: E402  (the stand-in AccessLink, settings and helpers)

import anyio  # noqa: E402

from garmin_mcp import hosted, native, oauth, official, polar_signup, providers, server, store  # noqa: E402
from garmin_mcp import session as session_mod  # noqa: E402
from garmin_mcp.providers import polar  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

CLAUDE = "https://claude.ai/api/mcp/auth_callback"
STAND_IN, check, failures = base.STAND_IN, base.check, base.failures
# A long Polar id on purpose: the default, 777, turned up inside Daash's own random ids, so "carries no
# Polar id" failed 3 of 83 runs (Dec 18-28).
STAND_IN.user_id = 48215077
APP = hosted.build_app()
LAST: dict = {}


def client() -> TestClient:
    return TestClient(APP, base_url="http://localhost", follow_redirects=False)


def register(redirect: str) -> str:
    r = client().post("/register", json={"client_name": "Claude", "redirect_uris": [redirect],
                                         "grant_types": ["authorization_code", "refresh_token"],
                                         "response_types": ["code"], "token_endpoint_auth_method": "none"})
    return r.json()["client_id"]


def start(client_id: str, redirect: str) -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    r = client().get("/authorize?" + urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect, "code_challenge": challenge,
        "code_challenge_method": "S256", "state": "st"}))
    return parse_qs(urlparse(r.headers["location"]).query)["flow"][0], verifier


def to_polar(c: TestClient, flow: str) -> tuple[int, str]:
    r = c.get(f"/polar/signup?flow={quote(flow)}")
    loc = r.headers.get("location", "")
    LAST["page"] = loc
    q = {k: v[0] for k, v in parse_qs(urlparse(loc).query).items()}
    LAST["q"] = q
    return r.status_code, q.get("state", "")


def back(c: TestClient, state: str, code: str = "good-code"):
    return c.get(f"/app/connect/polar/callback?code={code}&state={quote(state)}")


def consent_of(body: str) -> str:
    found = re.search(r'name=consent value="([^"]+)"', body)
    return found.group(1) if found else ""


def token_for(location: str, client_id: str, redirect: str, verifier: str) -> str:
    code = parse_qs(urlparse(location).query).get("code", [""])[0]
    r = client().post("/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": redirect,
                                      "client_id": client_id, "code_verifier": verifier})
    return r.json().get("access_token", "")


def subject_of(access: str) -> str:
    row = store.load_oauth_token(access, "access")
    return row["subject"] if row else ""


def as_account(user_token: str, fn):
    user = store.get_user(user_token)
    t1 = official.use(user_token)
    t2 = session_mod.use_session(hosted.session_for(user_token))
    t3 = providers.use(user.default_provider if user else None)
    try:
        return anyio.run(fn)
    finally:
        providers.reset(t3)
        session_mod.reset_session(t2)
        official.reset(t1)


def settings(mode: str | None, word: str | None = None) -> None:
    for k, v in (("POLAR_SIGNUP", mode), ("POLAR_SIGNUP_INVITE", word)):
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def month_of_nights() -> None:
    """28 nights of sleep with Nightly Recharge, up to last night."""
    base.NIGHTS[:] = []
    base.RECHARGES[:] = []
    for i in range(28, 0, -1):
        d = (base.TODAY - timedelta(days=i - 1)).isoformat()
        base.NIGHTS.append({"date": d, "light_sleep": 14400 + (i % 5) * 300, "deep_sleep": 5400, "rem_sleep": 5400,
                            "sleep_score": 78})
        base.RECHARGES.append({"date": d, "heart_rate_variability_avg": 55 + (i % 7), "heart_rate_avg": 50,
                               "nightly_recharge_status": 4})


def main() -> int:
    claude_id = register(CLAUDE)
    garmin_token, _ = base.person("garmin-runner@example.com")

    print("off by default")
    settings(None)
    c = client()
    flow, _ = start(claude_id, CLAUDE)
    page = c.get(f"/connect?flow={quote(flow)}").text
    check("off: the Connect page has no Polar sign-in and no watch list",
          "/polar/signup" not in page and "Which device do you use?" not in page)
    check("off: /polar/signup is a 404", to_polar(c, flow)[0] == 404)

    print("the invite")
    settings("invite", "recharge-9")
    r = c.get("/connect?polar=wrong")
    check("a wrong word: a 404 page and no cookie", r.status_code == 404 and polar_signup.INVITE_COOKIE not in r.cookies)
    r = c.get("/connect?polar=recharge-9")
    cookie = r.cookies.get(polar_signup.INVITE_COOKIE, "")
    check("the right word: sets a cookie that isn't the word",
          r.status_code == 200 and cookie and "recharge-9" not in cookie, r.text[-300:])
    page = c.get(f"/connect?flow={quote(flow)}&pick=1").text
    f = quote(flow, safe="")
    check("in that browser, the watch list sends Polar straight to Polar's sign-in, says it can't send workouts",
          "Which device do you use?" in page and f'href="/connect/pick/polar?flow={f}"' in page
          and c.get(f"/connect/pick/polar?flow={quote(flow)}").headers.get("location") == f"/polar/signup?flow={f}"
          and "/connect/watch/polar" not in page and "Daash reads; can&rsquo;t send workouts" in page, page[-1800:])
    check("COROS still says Coming soon here (Intervals.icu not on)", "Coming soon" in page)
    check("another browser still sees nothing", "Which device do you use?" not in client().get(f"/connect?flow={quote(flow)}").text)

    print("signing up from Claude")
    code, state = to_polar(c, flow)
    q = LAST["q"]
    check("Continue with Polar: Polar Flow's page, Daash's client id and one redirect, read_all",
          code == 302 and LAST["page"].startswith(base.BASE + "/oauth2/authorization") and q.get("client_id") == "daash-polar"
          and q.get("redirect_uri") == "https://daash.run/app/connect/polar/callback"
          and q.get("scope") == "accesslink.read_all" and len(state) > 20, LAST["page"])
    r = c.get(f"/app/connect/polar/callback?error=access_denied&state={quote(state)}")
    check("cancelled at Polar: nothing kept, no account",
          "nothing was kept" in r.text and not store.provider_users("polar", "48215077"), r.text[:300])
    flow, verifier = start(claude_id, CLAUDE)
    _, state = to_polar(c, flow)
    STAND_IN.already_registered = False
    r = back(c, state)
    accounts = store.provider_users("polar", "48215077")
    who = accounts[0] if accounts else ""
    user = store.get_user(who) if who else None
    check("back from Polar: one new account keyed on Polar's user id, provider and route 'polar'",
          len(accounts) == 1 and user is not None and user.default_provider == "polar"
          and store.route_of(who) == "polar" and not store.has_connect(who)
          and user.email_masked == "Polar account", f"{accounts} {user}")
    conn = store.provider_connection(who, "polar") if who else None
    check("registered with Daash's client; token and user id stored, no name",
          STAND_IN.registered and conn is not None and conn.credentials == {"access_token": "ptok-1", "user_id": "48215077"},
          str(conn and conn.credentials))
    check("the Allow page: Polar approved, names Claude, asks for the email",
          "Polar approved" in r.text and "name=email" in r.text, r.text[-600:])
    consent = consent_of(r.text)
    r = c.post("/polar/consent", data={"consent": consent, "decision": "allow", "email": "polar-friend@example.com"})
    loc = r.headers.get("location", "")
    check("Allow with an email: back to Claude with a code", r.status_code == 303 and loc.startswith(CLAUDE), loc)
    access = token_for(loc, claude_id, CLAUDE, verifier)
    check("Claude's token is the new Polar account's", access and subject_of(access) == who)
    connected = [e for e in base.SENT if e["event"] == "connector_connected"
                 and e["properties"].get("login_route") == "polar"]
    named = [e for e in base.SENT if e["event"] == "$identify" and e["properties"].get("$set")]
    check("one $identify sets the email on the profile the event belongs to; the event has no plain email",
          len(named) == 1 and named[0]["properties"]["$set"] == {"email": "polar-friend@example.com"}
          and named[0]["distinct_id"] == connected[-1]["distinct_id"]
          and "polar-friend@example.com" not in json.dumps(connected), str(named))
    check("connector_connected says polar, and carries no Polar id",
          connected and "48215077" not in json.dumps(connected[-1]), str(connected[-1:]))

    print("signing back in")
    flow, verifier = start(claude_id, CLAUDE)
    _, state = to_polar(c, flow)
    r = back(c, state)
    check("the same Polar account again (409 on registration is fine): the same Daash account, no email asked",
          store.provider_users("polar", "48215077") == [who] and "name=email" not in r.text and consent_of(r.text), r.text[-400:])
    r = c.post("/polar/consent", data={"consent": consent_of(r.text), "decision": "allow"})
    check("and Claude gets the same account", subject_of(token_for(r.headers["location"], claude_id, CLAUDE, verifier)) == who)

    print("only for invited browsers")
    flow, _ = start(claude_id, CLAUDE)
    _, state = to_polar(c, flow)
    os.environ["POLAR_SIGNUP_INVITE"] = "new-word"
    STAND_IN.user_id, STAND_IN.already_registered = 999, False
    STAND_IN.deregistered.clear()
    r = back(c, state)
    check("a new Polar account from a browser no longer invited: nothing made, de-registered at Polar",
          "open yet" in r.text and not store.provider_users("polar", "999") and STAND_IN.deregistered == ["999"],
          r.text[-300:])
    STAND_IN.user_id = 48215077
    STAND_IN.revoked_tokens.clear()
    settings("open")
    check("open: everyone's watch list offers Polar's sign-in",
          "/connect/pick/polar" in client().get(f"/connect?flow={quote(flow)}&pick=1").text)
    settings("invite", "recharge-9")

    print("what a Polar account reads")
    polar.BUDGET.clear()
    server.POLAR.forget(who)
    got = as_account(who, lambda: server.get_activities())
    ids = [a.get("activity_id") for a in got.get("activities", [])]
    check("get_activities: Polar's exercises alone, newest first, marked Polar",
          ids == ["Ab12Cd", "Zz99Yy"] and got.get("source") == "Polar"
          and all(a.get("provider") == "polar" for a in got["activities"]), json.dumps(got)[:400])
    window = as_account(who, lambda: server.get_activities(start_date=base.RUN_DAY.isoformat()))
    check("a date range keeps to it", [a["activity_id"] for a in window.get("activities", [])] == ["Ab12Cd"], str(window)[:300])
    one = as_account(who, lambda: server.get_activity_details("Ab12Cd"))
    check("get_activity_details: one exercise's summary, saying there are no laps",
          one.get("summary", {}).get("distance_km") == 9.2 and "laps" in one.get("note", ""), json.dumps(one)[:300])
    check("an id that isn't theirs: a plain sentence",
          "No Polar exercise" in as_account(who, lambda: server.get_activity_details(9001)).get("error", ""))
    night = as_account(who, lambda: server.get_sleep_data(base.NIGHT.isoformat()))
    check("get_sleep_data: Polar's night with Nightly Recharge",
          night.get("provider") == "polar" and night.get("total_sleep") == "7:10:00"
          and night.get("nightly_recharge") == "good", str(night))
    empty = as_account(who, lambda: server.get_sleep_data((base.TODAY - timedelta(days=40)).isoformat()))
    check("a night Polar doesn't have: says so", "has no sleep" in empty.get("note", ""), str(empty))

    month_of_nights()
    server.POLAR.forget(who)
    ready = as_account(who, lambda: server.get_readiness())
    dr = ready.get("daash_readiness") or {}
    check("get_readiness: Daash's own call from Polar's sleep, HRV and load",
          dr.get("call") in ("push", "hold", "back_off") and {s["signal"] for s in dr.get("signals", [])} >= {"sleep", "hrv"}
          and ready.get("source") == "Polar", json.dumps(ready)[:600])
    inputs = as_account(who, lambda: native._readiness_inputs(base.TODAY, True))
    check("the app's readiness for it reads Polar alone: nights, HRV and a load for every day",
          len(inputs["sleep"]) >= 27 and len(inputs["hrv"]) >= 27 and len(inputs["load"]) == 30
          and sum(inputs["load"].values()) > 0, str({k: len(v) for k, v in inputs.items() if k != "at"}))
    status = as_account(who, lambda: server.get_connection_status())
    check("get_connection_status: connected to Polar", status.get("logged_in") is True and status.get("via") == "Polar",
          str(status)[:300])
    daily = as_account(who, lambda: server.get_daily_summary())
    check("a tool Polar can't answer (get_daily_summary): the plain sentence",
          daily.get("error") == polar.NOT_ON_POLAR, str(daily)[:300])
    plan = as_account(who, lambda: server.get_plan())
    check("get_plan: the plain sentence too, not a Garmin call", plan.get("error") == polar.NOT_ON_POLAR, str(plan)[:300])

    async def listed() -> tuple[set, str]:
        tools = await server.mcp._mcp_server.list_tools() if hasattr(server.mcp, "_mcp_server") else await server.mcp.list_tools()
        return {t.name for t in tools}, server.mcp._mcp_server.instructions if hasattr(server.mcp, "_mcp_server") else ""
    names, said = as_account(who, listed)
    check("only the tools that answer are listed, with Polar's instructions",
          names == server.POLAR_TOOLS and (not said or "Polar account" in said), f"{sorted(names)} {said[:80]}")
    check("credited to Polar", as_account(who, lambda: server._credit("get_activities", {})) == "Polar")
    check("one exercise credited to its watch",
          as_account(who, lambda: server._credit("get_activity_details", one)) == "Polar Vantage V3")

    print("the app, disconnect and delete")
    app_token = secrets.token_urlsafe(24)
    store.save_oauth_token(app_token, kind="access", client_id="daash-app", subject=who, scopes="", resource=None,
                           expires_at=int(time.time()) + 3600)
    h = {"Authorization": f"Bearer {app_token}"}
    statuses = {path: client().get(path, headers=h).status_code for path in
                ("/app/api/today", "/app/api/plan", "/app/api/you", "/app/api/providers")}
    check("the app's screens answer for it (no server errors)", all(s < 500 for s in statuses.values()), str(statuses))
    today = client().get("/app/api/today", headers=h).json()
    check("its Today screen reads from Polar, never Garmin",
          "Polar" in json.dumps(today) and "Garmin" not in json.dumps(today), json.dumps(today)[:400])
    you = client().get("/app/api/you", headers=h).json()
    check("its You screen names the Polar watch", "Your Polar watch" in json.dumps(you), json.dumps(you)[:400])
    cards = client().get("/app/api/providers", headers=h).json().get("providers", [])
    check("its You screen shows Polar, live, without the flag",
          [(p["name"], p["state"]) for p in cards] == [("polar", "live")], str(cards))
    r = client().post("/app/api/providers/polar/disconnect", headers=h, json={})
    check("Polar can't be disconnected on its own: it's how the account signs in",
          r.status_code == 409 and store.provider_connection(who, "polar") is not None)
    STAND_IN.deregistered.clear()
    r = client().post("/app/api/you/delete", headers=h, json={"confirm": "delete"})
    check("deleting the account: de-registered at Polar, account and link gone",
          r.status_code == 200 and STAND_IN.deregistered == ["48215077"] and store.get_user(who) is None
          and not store.provider_users("polar", "48215077"), f"{r.status_code} {STAND_IN.deregistered}")

    print("Garmin accounts")
    check("Garmin is still everyone's default", providers.resolve(None) == "garmin" and store.route_of(garmin_token) is None)
    check("keep-alive skips Polar accounts too", "polar" in store.NO_CONNECT_ROUTES)
    base.HTTPD.shutdown()
    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
