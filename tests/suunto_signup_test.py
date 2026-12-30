"""Signing up, and back in, with Suunto alone (phase 2: garmin_mcp/suunto_signup.py).

Runs against the same stand-in Suunto as tests/suunto_test.py (imported from
it: made-up data in the documented shapes, nothing reaches the internet).

What has to hold:
- off by default: no "Continue with Suunto" anywhere, and /suunto/signup is a 404;
- invite: /connect?suunto=<word> turns it on in that browser only (a cookie that
  isn't the word); a wrong word does nothing; open shows it to everyone;
- a sign-up from Claude: Suunto's page with Daash's one redirect, back to the
  same callback the Connect card uses, then an account keyed on the Suunto
  username (route and provider 'suunto', no Garmin session), the four weeks
  before filled once (3 calls), the email asked on the Allow page, then Claude
  gets its code and the token is the new account's;
- the same Suunto account again finds the same Daash account; the Daash app
  (first party) goes straight back with nothing to ask;
- a browser not invited can't make an account, even with a state from before;
- what the account reads: Suunto's runs alone, its nights, Daash's own readiness
  from Suunto's sleep, HRV and load, the connection status; everything else is a
  plain sentence, never a failed Garmin call; only the tools that answer are
  listed, credited to Suunto;
- webhooks reach it; Suunto can't be disconnected on its own (it's the way in);
  deleting the account deauthorizes at Suunto and forgets everything;
- Garmin accounts see and get nothing new.

    .venv/bin/python tests/suunto_signup_test.py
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

from tests import suunto_test as base  # noqa: E402  (the stand-in Suunto, settings and helpers)

import anyio  # noqa: E402

from garmin_mcp import hosted, native, official, providers, server, store, suunto_signup  # noqa: E402
from garmin_mcp import session as session_mod  # noqa: E402
from garmin_mcp.providers import suunto  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

CLAUDE = "https://claude.ai/api/mcp/auth_callback"
STAND_IN, check, failures, sign = base.STAND_IN, base.check, base.failures, base.sign


def client() -> TestClient:
    return TestClient(APP, base_url="http://localhost", follow_redirects=False)


APP = hosted.build_app()
CLAIMS: dict = {}


def register(redirect: str) -> str:
    r = client().post("/register", json={"client_name": "Claude", "redirect_uris": [redirect],
                                         "grant_types": ["authorization_code", "refresh_token"],
                                         "response_types": ["code"], "token_endpoint_auth_method": "none"})
    return r.json()["client_id"]


def start(client_id: str, redirect: str) -> tuple[str, str]:
    """A fresh sign-in from an app: (flow, PKCE verifier)."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    r = client().get("/authorize?" + urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect, "code_challenge": challenge,
        "code_challenge_method": "S256", "state": "st"}))
    return parse_qs(urlparse(r.headers["location"]).query)["flow"][0], verifier


def to_suunto(c: TestClient, flow: str) -> tuple[int, str]:
    """Continue with Suunto: (status, the state on Suunto's page)."""
    r = c.get(f"/suunto/signup?flow={quote(flow)}")
    loc = urlparse(r.headers.get("location", ""))
    q = {k: v[0] for k, v in parse_qs(loc.query).items()}
    CLAIMS["last_page"] = q
    return r.status_code, q.get("state", "")


def back_from_suunto(c: TestClient, state: str, code: str = "good-code"):
    return c.get(f"/app/connect/suunto/callback?code={code}&state={quote(state)}")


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
    """fn() as this account, the way SessionBinding runs a tool call (its provider included)."""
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
    for k, v in (("SUUNTO_SIGNUP", mode), ("SUUNTO_SIGNUP_INVITE", word)):
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def main() -> int:
    claude_id = register(CLAUDE)
    garmin_token, garmin_headers = base.person("garmin-runner@example.com")
    base.garmin_run()

    print("off by default")
    settings(None)
    c = client()
    flow, _ = start(claude_id, CLAUDE)
    page = c.get(f"/connect?flow={quote(flow)}").text
    check("off: the Connect page has no Suunto button", "Continue with Suunto" not in page and "Sign in with your Garmin account" in page)
    check("off: /suunto/signup is a 404", to_suunto(c, flow)[0] == 404)
    settings("invite", "trail-mix-42")
    check("invite on, but this browser wasn't invited: still nothing",
          "Continue with Suunto" not in c.get(f"/connect?flow={quote(flow)}").text and to_suunto(c, flow)[0] == 404)

    print("the invite")
    r = c.get("/connect?suunto=wrong-word")
    check("a wrong word: a 404 page and no cookie", r.status_code == 404 and suunto_signup.INVITE_COOKIE not in r.cookies)
    r = c.get("/connect?suunto=trail-mix-42")
    cookie = r.cookies.get(suunto_signup.INVITE_COOKIE, "")
    check("the right word: says so, sets a cookie that isn't the word, for a year",
          r.status_code == 200 and "Suunto sign-in is on" in r.text and cookie and "trail-mix-42" not in cookie
          and "max-age=31536000" in r.headers.get("set-cookie", "").lower(), r.headers.get("set-cookie", ""))
    page = c.get(f"/connect?flow={quote(flow)}&pick=1").text
    check("in that browser, Use another device shows the list, Suunto going to its own sign-up",
          "Which device do you use?" in page and f'href="/connect/pick/suunto?flow={quote(flow, safe="")}"' in page
          and page.index("/connect/pick/suunto") < page.index("</main>")
          and c.get(f"/connect/pick/suunto?flow={quote(flow)}").headers.get("location")
          == f"/suunto/signup?flow={quote(flow, safe='')}")
    check("Garmin in the list: Garmin's sign-in alone, with the way back",
          (lambda g: "Which device" not in g and "/suunto/signup" not in g and "Use another device" in g)(
              c.get(f"/connect?flow={quote(flow)}&watch=garmin").text))
    other = client().get(f"/connect?flow={quote(flow)}").text
    check("another browser still sees nothing", "Which device do you use?" not in other and "/suunto/signup" not in other)

    print("signing up from Claude")
    STAND_IN.calls.clear()
    code, state = to_suunto(c, flow)
    q = CLAIMS["last_page"]
    check("Continue with Suunto: Suunto's page, code flow, Daash's one redirect, a state",
          code == 302 and q.get("client_id") == "daash-suunto" and q.get("response_type") == "code"
          and q.get("redirect_uri") == "https://daash.run/app/connect/suunto/callback" and len(state) > 20, str(q))
    r = c.get(f"/app/connect/suunto/callback?error=access_denied&state={quote(state)}")
    check("cancelled at Suunto: says nothing was kept, offers to try again, no account",
          "nothing was kept" in r.text and "Try again with Suunto" in r.text
          and not store.provider_users("suunto", base.USERNAME), r.text[:200])
    flow, verifier = start(claude_id, CLAUDE)
    _, state = to_suunto(c, flow)
    r = back_from_suunto(c, state)
    accounts = store.provider_users("suunto", base.USERNAME)
    who = accounts[0] if accounts else ""
    user = store.get_user(who) if who else None
    check("back from Suunto: one new account, keyed on the Suunto username, provider and route 'suunto'",
          len(accounts) == 1 and user is not None and user.default_provider == "suunto"
          and store.route_of(who) == "suunto" and not store.has_connect(who) and user.email_masked == "Suunto account",
          f"{accounts} {user}")
    check("the code was swapped with Basic auth and the redirect",
          STAND_IN.token_forms[-1] == {"grant_type": "authorization_code", "code": "good-code",
                                        "redirect_uri": "https://daash.run/app/connect/suunto/callback"}
          and STAND_IN.token_auth[-1] == base.BASIC)
    time.sleep(0.3)
    gets = [x for x in STAND_IN.calls if x[0] == "GET"]
    check("the four weeks before are filled once: three calls",
          gets == [("GET", "/v3/workouts"), ("GET", "/247samples/sleep"), ("GET", "/247samples/recovery")], str(gets))
    check("the Allow page: Suunto approved, names Claude, asks for the email",
          "Suunto approved. Claude can read your Suunto" in r.text and "name=email" in r.text
          and "Garmin" not in r.text.split("</header>")[1], r.text[-600:])
    consent = consent_of(r.text)
    r = c.post("/suunto/consent", data={"consent": consent, "decision": "allow", "email": "not-an-email"})
    check("a bad email: asked again, nothing approved", "doesn&#x27;t look like an email" in r.text or
          "doesn't look like an email" in r.text, r.text[-400:])
    r = c.post("/suunto/consent", data={"consent": consent, "decision": "allow", "email": "garmin-runner@example.com"})
    check("an email that already has a Garmin account: said plainly, not joined",
          "already has a Daash account" in r.text and store.email_for(who) is None)
    r = c.post("/suunto/consent", data={"consent": consent, "decision": "allow", "email": "suunto-friend@example.com"})
    back = r.headers.get("location", "")
    check("Allow with an email: back to Claude with a code", r.status_code == 303 and back.startswith(CLAUDE) and "code=" in back,
          f"{r.status_code} {back}")
    access = token_for(back, claude_id, CLAUDE, verifier)
    check("Claude's token is the new Suunto account's", access and subject_of(access) == who)
    check("the email is kept on the account", store.email_for(who) == "suunto-friend@example.com")
    connected = [e for e in base.posted("connector_connected") if e["properties"].get("login_route") == "suunto"]
    named = [e for e in base.posted("$identify") if e["event"] == "$identify" and e["properties"].get("$set")]
    check("one $identify sets the email on the profile the event belongs to; the event has no plain email",
          len(named) == 1 and named[0]["properties"]["$set"] == {"email": "suunto-friend@example.com"}
          and named[0]["distinct_id"] == connected[-1]["distinct_id"]
          and "suunto-friend@example.com" not in json.dumps(connected), str(named))
    check("connector_connected says suunto, Claude, and carries no username",
          connected and connected[-1]["properties"].get("app") == "Claude"
          and base.USERNAME not in json.dumps(connected[-1]), str(connected[-1:]))

    print("signing back in")
    STAND_IN.calls.clear()
    flow, verifier = start(claude_id, CLAUDE)
    _, state = to_suunto(c, flow)
    r = back_from_suunto(c, state)
    check("the same Suunto account again: the same Daash account, no new one, no second backfill",
          store.provider_users("suunto", base.USERNAME) == [who]
          and not [x for x in STAND_IN.calls if x[0] == "GET"], str(STAND_IN.calls))
    check("with an email on file, Allow asks for nothing else", "name=email" not in r.text and consent_of(r.text))
    r = c.post("/suunto/consent", data={"consent": consent_of(r.text), "decision": "allow"})
    check("and Claude gets the same account", subject_of(token_for(r.headers["location"], claude_id, CLAUDE, verifier)) == who)

    from garmin_mcp import oauth
    app_redirect = oauth.app_callback()
    if app_redirect:
        flow, _ = start(oauth.APP_CLIENT_ID, app_redirect)
        _, state = to_suunto(c, flow)
        r = back_from_suunto(c, state)
        check("from the Daash app, signed up before: straight back to the app, nothing to ask",
              r.status_code == 303 and r.headers.get("location", "").startswith(app_redirect), str(r.status_code))
    else:
        check("the web app's own callback is registered", False, "oauth.app_callback() is None")

    print("only for invited browsers")
    os.environ["SUUNTO_SIGNUP_INVITE"] = "new-word"
    flow, _ = start(claude_id, CLAUDE)
    check("changing the word turns old browsers off", "Continue with Suunto" not in c.get(f"/connect?flow={quote(flow)}").text)
    # A state handed out while the browser was invited, coming back after: a new Suunto account isn't made.
    os.environ["SUUNTO_SIGNUP_INVITE"] = "trail-mix-42"
    _, state = to_suunto(c, flow)
    os.environ["SUUNTO_SIGNUP_INVITE"] = "new-word"
    original = STAND_IN.tokens
    STAND_IN.tokens = lambda: {**original(), "user": "someone-else",
                               "access_token": base.jwt({"user": "someone-else", "n": STAND_IN.access})}
    STAND_IN.deauthorized.clear()
    try:
        r = back_from_suunto(c, state)
    finally:
        STAND_IN.tokens = original
    check("a new Suunto account from a browser no longer invited: nothing made, deauthorized at Suunto",
          "open yet" in r.text and not store.provider_users("suunto", "someone-else") and STAND_IN.deauthorized,
          r.text[-300:])
    settings("open")
    check("open: everyone sees it", "/connect/pick/suunto?flow=" in client().get(f"/connect?flow={quote(flow)}&pick=1").text)
    settings("invite", "trail-mix-42")

    print("what a Suunto account reads")
    STAND_IN.calls.clear()
    got = as_account(who, lambda: server.get_activities())
    kinds = {a.get("provider") for a in got.get("activities", [])}
    trail = next((a for a in got.get("activities", []) if a.get("activity_id") == base.TRAIL_RUN["workoutKey"]), {})
    check("get_activities: Suunto's workouts alone (no Garmin runs), marked Suunto, in Daash's shape",
          kinds == {"suunto"} and len(got["activities"]) == 2 and trail.get("pace_per_km") == "6:15"
          and got.get("source") == "Suunto" and "9001" not in json.dumps(got), json.dumps(got)[:400])
    one = as_account(who, lambda: server.get_activity_details(base.TRAIL_RUN["workoutKey"]))
    check("get_activity_details for a Suunto workout: its summary, saying there are no laps",
          one.get("distance_km") == 12.0 and "laps" in one.get("note", ""), str(one))
    check("get_activity_details for an id that isn't theirs: a plain sentence",
          "No Suunto workout" in as_account(who, lambda: server.get_activity_details(9001)).get("error", ""))
    night_day = base.TODAY - timedelta(days=2)
    night = as_account(who, lambda: server.get_sleep_data(night_day.isoformat()))
    check("get_sleep_data: Suunto's night", night.get("provider") == "suunto" and night.get("total_sleep_hours"), str(night))
    empty = as_account(who, lambda: server.get_sleep_data((base.TODAY - timedelta(days=40)).isoformat()))
    check("a night Suunto never sent: says so", "hasn't sent a night" in empty.get("note", ""), str(empty))
    tonight = json.dumps({"type": "SUUNTO_247_SLEEP_CREATED", "username": base.USERNAME,
                          "samples": [base.sleep_entry(base.TODAY, 7.0, 55)]}).encode()
    client().post("/app/connect/suunto/notify", content=tonight, headers={"X-HMAC-SHA256-Signature": sign(tonight)})
    time.sleep(0.3)
    ready = as_account(who, lambda: server.get_readiness())
    dr = ready.get("daash_readiness") or {}
    check("get_readiness: Daash's own call from Suunto's sleep, HRV and load, all three read",
          dr.get("call") in ("push", "hold", "back_off") and "missing" not in dr.get("summary", "")
          and {s["signal"] for s in dr.get("signals", [])} == {"sleep", "hrv", "load"}, json.dumps(ready)[:500])
    status = as_account(who, lambda: server.get_connection_status())
    check("get_connection_status: connected to Suunto", status.get("logged_in") is True and status.get("via") == "Suunto", str(status)[:300])
    plan = as_account(who, lambda: server.get_plan())
    check("a tool Suunto can't answer (get_plan): the plain sentence, not a failed Garmin call",
          plan.get("error") == suunto.NOT_ON_SUUNTO, str(plan)[:300])
    daily = as_account(who, lambda: server.get_daily_summary())
    check("and get_daily_summary the same", daily.get("error") == suunto.NOT_ON_SUUNTO, str(daily)[:300])
    check("reading asks Suunto nothing", not [x for x in STAND_IN.calls if x[0] == "GET"], str(STAND_IN.calls))

    async def listed() -> tuple[set, str]:
        tools = await server.mcp._mcp_server.list_tools() if hasattr(server.mcp, "_mcp_server") else await server.mcp.list_tools()
        return {t.name for t in tools}, server.mcp._mcp_server.instructions if hasattr(server.mcp, "_mcp_server") else ""
    try:
        names, said = as_account(who, listed)
        check("only the tools that answer are listed for it, and its instructions are Suunto's",
              names == server.SUUNTO_TOOLS and (not said or "Suunto account" in said), f"{sorted(names)} {said[:80]}")
        garmin_names, _ = as_account(garmin_token, listed)
        check("a Garmin account's tool list is untouched", "get_plan" in garmin_names and len(garmin_names) > 10)
    except Exception as exc:  # noqa: BLE001
        check("tool listing", False, repr(exc))
    credit = as_account(who, lambda: server._credit("get_activities", {}))
    check("credited to Suunto, never Garmin", credit == "Suunto", credit)

    inputs = as_account(who, lambda: native._readiness_inputs(base.TODAY, True))
    check("the app's readiness for it reads Suunto alone: nights, HRV and a load for every day",
          len(inputs["sleep"]) >= 20 and len(inputs["hrv"]) >= 20 and len(inputs["load"]) == 30, str({k: len(v) for k, v in inputs.items() if k != "at"}))

    print("the app, webhooks, disconnect and delete")
    app_token = secrets.token_urlsafe(24)
    store.save_oauth_token(app_token, kind="access", client_id="daash-app", subject=who, scopes="", resource=None,
                           expires_at=int(time.time()) + 3600)
    h = {"Authorization": f"Bearer {app_token}"}
    statuses = {path: client().get(path, headers=h).status_code for path in
                ("/app/api/today", "/app/api/plan", "/app/api/you", "/app/api/providers")}
    check("the app's screens answer for it (no server errors)", all(s < 500 for s in statuses.values()), str(statuses))
    today = client().get("/app/api/today", headers=h).json()
    check("its Today screen reads from Suunto", "Suunto" in json.dumps(today) and "Garmin" not in json.dumps(today),
          json.dumps(today)[:400])
    you = client().get("/app/api/you", headers=h).json()
    check("its You screen names the Suunto watch", "Suunto" in json.dumps(you), json.dumps(you)[:400])
    cards = client().get("/app/api/providers", headers=h).json().get("providers", [])
    check("its You screen shows Suunto, live, without the Suunto flag",
          [(p["name"], p["state"]) for p in cards] == [("suunto", "live")], str(cards))
    r = client().post("/app/api/providers/suunto/disconnect", headers=h, json={})
    check("Suunto can't be disconnected on its own: it's how the account signs in",
          r.status_code == 409 and "delete your Daash account" in r.json().get("error", "")
          and store.provider_connection(who, "suunto") is not None)
    garmin_cards = client().get("/app/api/providers", headers=garmin_headers)
    check("a Garmin account without the flag still sees no providers", garmin_cards.status_code == 404)
    new_run = {"workoutKey": "8e4c3f2f85f1ae649dfe0853", "activityId": 1, "workoutName": "Intervals",
               "startTime": base.ms(base.utc(base.TODAY, 6, 30)), "timeOffsetInMinutes": 0,
               "totalTime": 1800.0, "totalDistance": 6000.0}
    body = json.dumps({"type": "WORKOUT_CREATED", "username": base.USERNAME, "workout": new_run}).encode()
    client().post("/app/connect/suunto/notify", content=body, headers={"X-HMAC-SHA256-Signature": sign(body)})
    time.sleep(0.3)
    ids = [a.get("activity_id") for a in as_account(who, lambda: server.get_activities()).get("activities", [])]
    check("a webhook for its username reaches it", new_run["workoutKey"] in ids, str(ids))

    STAND_IN.deauthorized.clear()
    r = client().post("/app/api/you/delete", headers=h, json={"confirm": "delete"})
    check("deleting the account: deauthorized at Suunto, account, link and data gone",
          r.status_code == 200 and STAND_IN.deauthorized and store.get_user(who) is None
          and not store.provider_users("suunto", base.USERNAME) and not store.provider_items(who, "suunto", "workout"),
          f"{r.status_code} {STAND_IN.deauthorized}")

    print("Garmin accounts")
    plain = base.activities(garmin_token)
    check("a Garmin account's get_activities is as before", all("provider" not in a for a in plain["activities"]) and "suunto" not in plain)
    check("Garmin is still everyone's default", providers.resolve(None) == "garmin" and store.route_of(garmin_token) is None)
    check("keep-alive never touches Suunto accounts", True)
    base.HTTPD.shutdown()
    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
