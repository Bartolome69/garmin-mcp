"""Signing up, and back in, with Intervals.icu alone (garmin_mcp/intervals_signup.py, provider_signup.py).

Runs against the same stand-in Intervals.icu as tests/intervals_test.py
(imported from it: made-up data in the documented shapes, nothing reaches the
internet).

What has to hold:
- off by default: no "Continue with Intervals.icu" anywhere, /intervals/signup is a 404;
- invite: /connect?intervals=<word> turns it on in that browser only; open shows it to everyone;
- a sign-up from Claude: Intervals.icu's page (client id, Daash's one redirect,
  read scopes plus CALENDAR:WRITE, S256), back to the callback the Connect card uses, then an
  account keyed on the athlete id (route and provider 'intervals', no Garmin
  session, no athlete name kept), the email asked on the Allow page, then
  Claude's token is the new account's;
- the same Intervals.icu account again finds the same Daash account; a browser
  no longer invited can't make one (and the grant is revoked);
- what the account reads: Intervals.icu's activities alone (with a Garmin stub
  named, since there's no Garmin list), one activity with its laps, its night,
  Daash's own readiness from its sleep, HRV and load, the connection status;
  everything else is a plain sentence; only those tools are listed, with its
  own instructions; credited to Intervals.icu;
- the app's screens answer for it; Intervals.icu can't be disconnected on its
  own; deleting the account revokes at Intervals.icu;
- Suunto's sign-up still works beside it (tests/suunto_signup_test.py), and
  Garmin accounts see nothing new.

    .venv/bin/python tests/intervals_signup_test.py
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

from tests import intervals_test as base  # noqa: E402  (the stand-in Intervals.icu, settings and helpers)

import anyio  # noqa: E402

from garmin_mcp import hosted, intervals_signup, native, oauth, official, providers, server, store  # noqa: E402
from garmin_mcp import session as session_mod  # noqa: E402
from garmin_mcp.providers import intervals  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

CLAUDE = "https://claude.ai/api/mcp/auth_callback"
STAND_IN, check, failures = base.STAND_IN, base.check, base.failures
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


def to_intervals(c: TestClient, flow: str) -> tuple[int, str]:
    r = c.get(f"/intervals/signup?flow={quote(flow)}")
    q = {k: v[0] for k, v in parse_qs(urlparse(r.headers.get("location", "")).query).items()}
    LAST["page"] = q
    STAND_IN.challenge = q.get("code_challenge")
    return r.status_code, q.get("state", "")


def back(c: TestClient, state: str, code: str = "good-code"):
    return c.get(f"/app/connect/intervals/callback?code={code}&state={quote(state)}")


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
    for k, v in (("INTERVALS_SIGNUP", mode), ("INTERVALS_SIGNUP_INVITE", word)):
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def nights(days: int) -> list[dict]:
    """A month and more of wellness: sleep, HRV and resting HR every night up to today."""
    out = []
    for i in range(days, -1, -1):
        d = base.TODAY - timedelta(days=i)
        out.append({"id": d.isoformat(), "sleepSecs": 25200 + (i % 5) * 600, "hrv": 58.0 + (i % 7),
                    "restingHR": 47, "sleepScore": 78})
    return out


def main() -> int:
    claude_id = register(CLAUDE)
    garmin_token, garmin_headers = base.person("garmin-runner@example.com")
    base.garmin_run()

    print("off by default")
    settings(None)
    c = client()
    flow, _ = start(claude_id, CLAUDE)
    page = c.get(f"/connect?flow={quote(flow)}").text
    check("off: the Connect page has no Intervals.icu button and no watch list",
          "Continue with Intervals.icu" not in page and "Which device do you use?" not in page)
    check("off: /intervals/signup is a 404", to_intervals(c, flow)[0] == 404)

    print("the invite")
    settings("invite", "cadence-77")
    r = c.get("/connect?intervals=wrong")
    check("a wrong word: a 404 page and no cookie",
          r.status_code == 404 and intervals_signup.INVITE_COOKIE not in r.cookies)
    r = c.get("/connect?intervals=cadence-77")
    cookie = r.cookies.get(intervals_signup.INVITE_COOKIE, "")
    check("the right word: says so, sets a cookie that isn't the word",
          r.status_code == 200 and "Intervals.icu sign-in is on" in r.text and cookie and "cadence-77" not in cookie)
    page = c.get(f"/connect?flow={quote(flow)}").text
    check("in that browser, Garmin's sign-in still comes first, with Use another device under it (pick=1)",
          "Which device do you use?" not in page and "Use another device (COROS, Wahoo, Polar&hellip;)" in page
          and f'/connect?flow={quote(flow, safe="")}&amp;pick=1' in page and "/intervals/signup" not in page, page[-1500:])
    page = c.get(f"/connect?flow={quote(flow)}&pick=1").text
    check("Use another device: the list, COROS and Suunto to a guide, Garmin to Garmin, nothing coming soon",
          "Which device do you use?" in page and f'href="/connect/pick/coros?flow={quote(flow, safe="")}"' in page
          and c.get(f"/connect/pick/coros?flow={quote(flow)}").headers.get("location")
          == f"/connect/watch/coros?flow={quote(flow, safe='')}"
          and c.get(f"/connect/pick/suunto?flow={quote(flow)}").headers.get("location")
          == f"/connect/watch/suunto?flow={quote(flow, safe='')}"
          and c.get(f"/connect/pick/garmin?flow={quote(flow)}").headers.get("location")
          == f"/connect?flow={quote(flow, safe='')}&watch=garmin" and "/intervals/signup" not in page and "Coming soon" not in page, page[-1500:])
    guide = c.get(f"/connect/watch/coros?flow={quote(flow)}").text
    check("the COROS guide: continue, or make an account, connect COROS, tick Upload planned workouts; not Strava",
          f'href="/intervals/signup?flow={quote(flow, safe="")}"' in guide and "Connect your COROS" in guide
          and "Upload planned workouts" in guide and "<strong>COROS</strong>" in guide and "not Strava" in guide,
          guide[-1500:])
    polar = c.get(f"/connect/watch/polar?flow={quote(flow)}").text
    check("the Polar guide says workouts can't reach the watch, and asks for no tick",
          "can&rsquo;t take workouts" in polar and "Upload planned workouts" not in polar)
    suunto = c.get(f"/connect/watch/suunto?flow={quote(flow)}").text
    check("the Suunto guide: connect Suunto in Intervals.icu, tick Upload planned workouts, continue",
          f'href="/intervals/signup?flow={quote(flow, safe="")}"' in suunto and "<strong>Suunto</strong>" in suunto
          and "Upload planned workouts" in suunto, suunto[-1500:])
    check("no guide for Garmin, or for a browser not invited",
          c.get(f"/connect/watch/garmin?flow={quote(flow)}").status_code == 404
          and client().get(f"/connect/watch/suunto?flow={quote(flow)}").status_code == 404
          and client().get(f"/connect/watch/coros?flow={quote(flow)}").status_code == 404)
    check("another browser still sees nothing",
          "Which device do you use?" not in client().get(f"/connect?flow={quote(flow)}").text)

    print("a watch the app already knows (daash_watch cookie from daash.run's ?device=)")
    from garmin_mcp import watch_picker

    q = quote(flow, safe="")
    c.cookies.set(watch_picker.WATCH_COOKIE, "coros")
    before = len(base.SENT)
    r = c.get(f"/connect?flow={quote(flow)}")
    check("COROS remembered: straight to the COROS guide, no list",
          r.status_code == 303 and r.headers.get("location") == f"/connect/watch/coros?flow={q}",
          f"{r.status_code} {r.headers.get('location')}")
    check("... counted as watch_remembered with the watch",
          any(e["event"] == "watch_remembered" and e["properties"].get("watch") == "coros"
              for e in base.SENT[before:]))
    guide = c.get(f"/connect/watch/coros?flow={quote(flow)}").text
    check("the guide's 'Choose another device' asks for the list (pick=1)",
          f'href="/connect?flow={q}&amp;pick=1"' in guide)
    page = c.get(f"/connect?flow={quote(flow)}&pick=1").text
    check("pick=1 shows the list whatever the cookie says", "Which device do you use?" in page)
    c.cookies.set(watch_picker.WATCH_COOKIE, "garmin")
    page = c.get(f"/connect?flow={quote(flow)}").text
    check("Garmin remembered: Garmin's sign-in, no list, a way back to the list",
          "Which device do you use?" not in page and f"/connect?flow={q}&amp;pick=1" in page, page[-800:])
    c.cookies.set(watch_picker.WATCH_COOKIE, "suunto")
    r = c.get(f"/connect?flow={quote(flow)}")
    check("Suunto remembered: straight to its Intervals.icu guide",
          r.status_code == 303 and r.headers.get("location") == f"/connect/watch/suunto?flow={q}",
          f"{r.status_code} {r.headers.get('location')}")
    c.cookies.set(watch_picker.WATCH_COOKIE, "nokia")
    r = c.get(f"/connect?flow={quote(flow)}")
    check("an unknown watch in the cookie is ignored: Garmin first, as with none",
          r.status_code == 200 and "Which device do you use?" not in r.text and "Use another device" in r.text)
    other = client()
    other.cookies.set(watch_picker.WATCH_COOKIE, "coros")
    r = other.get(f"/connect?flow={quote(flow)}")
    check("COROS remembered in a browser not invited: no jump, Garmin's page as before",
          r.status_code == 200 and "Which device do you use?" not in r.text)
    check("no flow: the cookie changes nothing",
          c.get("/connect").status_code == 200)
    c.cookies.delete(watch_picker.WATCH_COOKIE)
    check("the Suunto invite word doesn't turn Intervals.icu on (separate cookies)",
          intervals_signup.INVITE_COOKIE != "daash_suunto")
    check("offer shown is counted per provider",
          any(e["event"] == "intervals_offer_shown" for e in base.SENT))

    print("signing up from Claude")
    code, state = to_intervals(c, flow)
    q = LAST["page"]
    check("Continue with Intervals.icu: its page, Daash's client id and one redirect, read scopes and the calendar, S256",
          code == 302 and q.get("client_id") == "daash-test"
          and q.get("scope") == "ACTIVITY:READ,WELLNESS:READ,CALENDAR:WRITE,SETTINGS:READ"
          and q.get("redirect_uri") == "https://daash.run/app/connect/intervals/callback"
          and q.get("code_challenge_method") == "S256" and len(state) > 20, str(q))
    r = c.get(f"/app/connect/intervals/callback?error=access_denied&state={quote(state)}")
    check("cancelled at Intervals.icu: nothing kept, try again offered, no account",
          "nothing was kept" in r.text and "Try again with Intervals.icu" in r.text
          and not store.provider_users("intervals", "i42"), r.text[:300])
    flow, verifier = start(claude_id, CLAUDE)
    _, state = to_intervals(c, flow)
    r = back(c, state)
    accounts = store.provider_users("intervals", "i42")
    who = accounts[0] if accounts else ""
    user = store.get_user(who) if who else None
    check("back from Intervals.icu: one new account keyed on the athlete id, provider and route 'intervals'",
          len(accounts) == 1 and user is not None and user.default_provider == "intervals"
          and store.route_of(who) == "intervals" and not store.has_connect(who)
          and user.email_masked == "Intervals.icu account", f"{accounts} {user}")
    conn = store.provider_connection(who, "intervals") if who else None
    check("the token is stored, the athlete's name isn't",
          conn is not None and conn.credentials.get("access_token") == "tok-1"
          and "Test Athlete" not in json.dumps(conn.credentials), str(conn and conn.credentials))
    check("the code was swapped with the secret and the PKCE verifier",
          STAND_IN.token_forms[-1].get("client_secret") == "s3cret" and STAND_IN.token_forms[-1].get("code_verifier"))
    check("the Allow page: Intervals.icu approved, names Claude, asks for the email",
          "Intervals.icu approved. Claude can read your activities" in r.text and "name=email" in r.text,
          r.text[-600:])
    consent = consent_of(r.text)
    r = c.post("/intervals/consent", data={"consent": consent, "decision": "allow",
                                           "email": "garmin-runner@example.com"})
    check("an email that already has a Garmin account: said plainly, not joined",
          "already has a Daash account" in r.text and "connect Intervals.icu under You" in r.text
          and store.email_for(who) is None)
    r = c.post("/intervals/consent", data={"consent": consent, "decision": "allow", "email": "coros-friend@example.com"})
    loc = r.headers.get("location", "")
    check("Allow with an email: back to Claude with a code", r.status_code == 303 and loc.startswith(CLAUDE), loc)
    access = token_for(loc, claude_id, CLAUDE, verifier)
    check("Claude's token is the new Intervals.icu account's", access and subject_of(access) == who)
    connected = [e for e in base.SENT if e["event"] == "connector_connected"
                 and e["properties"].get("login_route") == "intervals"]
    check("connector_connected says intervals and Claude, and carries no athlete id",
          connected and connected[-1]["properties"].get("app") == "Claude" and "i42" not in json.dumps(connected[-1]))

    print("signing back in")
    flow, verifier = start(claude_id, CLAUDE)
    _, state = to_intervals(c, flow)
    handler_get, handler_post = base.Handler.do_GET, base.Handler.do_POST

    def athlete_record(self):  # COROS connected, "Upload planned workouts" not ticked
        if urlparse(self.path).path == "/api/v1/athlete/0":
            return self._send(200, {"id": "i42", "coros_user_id": "c-1", "coros_upload_workouts": False})
        return handler_get(self)

    def with_settings(self):  # the grant includes SETTINGS:READ
        if urlparse(self.path).path != "/api/oauth/token":
            return handler_post(self)
        self.rfile.read(int(self.headers["Content-Length"]))
        return self._send(200, {"token_type": "Bearer", "access_token": "tok-1", "athlete": {"id": "i42"},
                                "scope": "ACTIVITY:READ,WELLNESS:READ,CALENDAR:WRITE,SETTINGS:READ"})
    base.Handler.do_GET, base.Handler.do_POST = athlete_record, with_settings
    try:
        r = back(c, state)
    finally:
        base.Handler.do_GET, base.Handler.do_POST = handler_get, handler_post
    check("the Allow page shows the one step for the watch when COROS isn't sending planned workouts",
          "One step for your device" in r.text and "COROS box" in r.text and "Upload planned workouts" in r.text,
          r.text[-900:])
    check("the same Intervals.icu account again: the same Daash account",
          store.provider_users("intervals", "i42") == [who] and "name=email" not in r.text and consent_of(r.text))
    r = c.post("/intervals/consent", data={"consent": consent_of(r.text), "decision": "allow"})
    check("and Claude gets the same account", subject_of(token_for(r.headers["location"], claude_id, CLAUDE, verifier)) == who)
    app_redirect = oauth.app_callback()
    if app_redirect:
        flow, _ = start(oauth.APP_CLIENT_ID, app_redirect)
        _, state = to_intervals(c, flow)
        r = back(c, state)
        check("from the Daash app, signed up before: straight back to the app",
              r.status_code == 303 and r.headers.get("location", "").startswith(app_redirect), str(r.status_code))

    print("Garmin owners are sent to Garmin's sign-in; Suunto owners are let in")
    handler_get, handler_post = base.Handler.do_GET, base.Handler.do_POST
    record = {"id": "i55", "icu_garmin_health": True, "icu_garmin_training": True}

    def athlete_record(self):
        if urlparse(self.path).path == "/api/v1/athlete/0":
            return self._send(200, record)
        return handler_get(self)

    def new_athlete(self):
        if urlparse(self.path).path != "/api/oauth/token":
            return handler_post(self)
        self.rfile.read(int(self.headers["Content-Length"]))
        return self._send(200, {"token_type": "Bearer", "access_token": "tok-1", "athlete": {"id": record["id"]},
                                "scope": "ACTIVITY:READ,WELLNESS:READ,CALENDAR:WRITE,SETTINGS:READ"})
    base.Handler.do_GET, base.Handler.do_POST = athlete_record, new_athlete
    try:
        STAND_IN.revoked.clear()
        flow, _ = start(claude_id, CLAUDE)
        _, state = to_intervals(c, flow)
        r = back(c, state)
        check("an Intervals.icu fed only by Garmin: no account, revoked, a button to Garmin's sign-in for this request",
              "Daash connects to Garmin directly" in r.text and f"/connect?flow={quote(flow, safe='')}&amp;watch=garmin"
              in r.text and not store.provider_users("intervals", "i55") and STAND_IN.revoked, r.text[-700:])
        record.clear()
        record.update({"id": "i56", "suunto_sync_activities": True})
        _, state = to_intervals(c, flow)
        r = back(c, state)
        check("fed only by Suunto: let in", store.provider_users("intervals", "i56") != []
              and "name=email" in r.text, r.text[-500:])
        check("... and the Allow page says to tick Upload planned workouts in the Suunto box",
              "in the Suunto box" in r.text, r.text[-900:])
        record.clear()
        record.update({"id": "i55", "coros_user_id": "c-9", "icu_garmin_health": True})
        _, state = to_intervals(c, flow)
        r = back(c, state)
        check("with a COROS connected too: let in", store.provider_users("intervals", "i55") != []
              and "name=email" in r.text, r.text[-400:])
        record.clear()
        record.update({"id": "i77", "email": "Tester@Example.com", "icu_garmin_health": True})
        os.environ["INTERVALS_SIGNUP_TESTERS"] = "someone@else.example, tester@example.com"
        _, state = to_intervals(c, flow)
        r = back(c, state)
        check("Garmin-only, but the email is on INTERVALS_SIGNUP_TESTERS: let in, the email not kept",
              store.provider_users("intervals", "i77") != [] and "name=email" in r.text
              and "tester@example.com" not in json.dumps(store.provider_connection(
                  store.provider_users("intervals", "i77")[0], "intervals").credentials).lower(), r.text[-400:])
        record.update({"id": "i78", "email": "other@example.com"})
        os.environ["INTERVALS_SIGNUP_TESTERS"] = "i78"
        _, state = to_intervals(c, flow)
        r = back(c, state)
        check("or its athlete id is: let in", store.provider_users("intervals", "i78") != [], r.text[-300:])
        os.environ.pop("INTERVALS_SIGNUP_TESTERS")
    finally:
        base.Handler.do_GET, base.Handler.do_POST = handler_get, handler_post
    check("settings unreadable (no SETTINGS:READ): let in, never shut out",
          intervals.direct_only({"access_token": "tok-1", "scope": "ACTIVITY:READ"}) is None)

    print("only for invited browsers")
    flow, _ = start(claude_id, CLAUDE)
    _, state = to_intervals(c, flow)
    os.environ["INTERVALS_SIGNUP_INVITE"] = "new-word"
    STAND_IN.revoked.clear()
    # Another athlete, from a browser that is no longer invited.
    handler_post = base.Handler.do_POST

    def other_athlete(self):  # the token answer names a different athlete
        u = urlparse(self.path)
        if u.path != "/api/oauth/token":
            return handler_post(self)
        self.rfile.read(int(self.headers["Content-Length"]))
        return self._send(200, {"token_type": "Bearer", "access_token": "tok-1", "scope": "ACTIVITY:READ,WELLNESS:READ",
                                "athlete": {"id": "i99", "name": "Someone"}})
    base.Handler.do_POST = other_athlete
    try:
        r = back(c, state)
    finally:
        base.Handler.do_POST = handler_post
    check("a new athlete from a browser no longer invited: nothing made, revoked at Intervals.icu",
          "open yet" in r.text and not store.provider_users("intervals", "i99") and STAND_IN.revoked, r.text[-300:])
    settings("open")
    check("open: everyone sees it", "/connect/pick/coros" in client().get(f"/connect?flow={quote(flow)}&pick=1").text)
    settings("open", "cadence-77")
    for word in ("cadence-77", "an-older-word"):
        r = client().get(f"/connect?intervals={word}")
        check(f"open: an invite link shared earlier ({word}) still leads to Intervals.icu, not Garmin's sign-in",
              r.status_code == 200 and "Intervals.icu sign-in is on" in r.text and "Garmin password" not in r.text
              and "Use another device" in r.text)
    asked = client().get(f"/connect?flow={quote(flow)}", headers={"Cookie": "daash_watch=list"}).text
    check("the app's Use another device (daash_watch=list): the list at once, not Garmin's sign-in again",
          "Which device do you use?" in asked and "Garmin password" not in asked)
    check("open: /connect with no word is Garmin's sign-in, as before",
          "Intervals.icu sign-in is on" not in client().get("/connect").text)
    settings("invite", "cadence-77")

    print("what an Intervals.icu account reads")
    intervals.BUDGET.clear()
    server.INTERVALS.forget(who)
    got = as_account(who, lambda: server.get_activities())
    ids = [a.get("activity_id") for a in got.get("activities", [])]
    check("get_activities: Intervals.icu's activities alone, no Garmin runs, marked Intervals.icu",
          set(ids) == {"i1001", "i1002"} and got.get("source") == "Intervals.icu" and 9001 not in ids
          and all(a.get("provider") == "intervals" for a in got["activities"]), json.dumps(got)[:400])
    words = got.get("intervals") or ""
    check("with no Garmin list, Garmin and Strava stubs are both named: sync the watch directly",
          "Garmin Connect" in words and "Strava" in words and "directly" in words, words)
    one = as_account(who, lambda: server.get_activity_details("i1002"))
    check("get_activity_details: one activity with its laps", one.get("splits_count") == 3, json.dumps(one)[:300])
    check("an id that isn't Intervals.icu's: a plain sentence",
          "No Intervals.icu activity" in as_account(who, lambda: server.get_activity_details(9001)).get("error", ""))
    night = as_account(who, lambda: server.get_sleep_data(base.RUN_DAY.isoformat()))
    check("get_sleep_data: Intervals.icu's night (sleep, HRV, resting HR)",
          night.get("provider") == "intervals" and night.get("total_sleep") == "7:15:00"
          and night.get("average_hrv_ms") == 61.4 and night.get("resting_heart_rate") == 46, str(night))
    empty = as_account(who, lambda: server.get_sleep_data((base.TODAY - timedelta(days=40)).isoformat()))
    check("a night Intervals.icu doesn't have: says so", "has no sleep" in empty.get("note", ""), str(empty))

    STAND_IN.wellness = lambda: nights(62)
    server.INTERVALS.forget(who)
    ready = as_account(who, lambda: server.get_readiness())
    dr = ready.get("daash_readiness") or {}
    check("get_readiness: Daash's own call from Intervals.icu's sleep, HRV and load, all three read",
          dr.get("call") in ("push", "hold", "back_off") and "missing" not in dr.get("summary", "")
          and {s["signal"] for s in dr.get("signals", [])} == {"sleep", "hrv", "load"}
          and ready.get("last_night", {}).get("provider") == "intervals", json.dumps(ready)[:600])
    inputs = as_account(who, lambda: native._readiness_inputs(base.TODAY, True))
    check("the app's readiness for it reads Intervals.icu alone: nights, HRV and a load for every day",
          len(inputs["sleep"]) >= 28 and len(inputs["hrv"]) >= 60 and len(inputs["load"]) == 30
          and sum(inputs["load"].values()) > 0, str({k: len(v) for k, v in inputs.items() if k != "at"}))
    status = as_account(who, lambda: server.get_connection_status())
    check("get_connection_status: connected to Intervals.icu",
          status.get("logged_in") is True and status.get("via") == "Intervals.icu", str(status)[:300])
    daily = as_account(who, lambda: server.get_daily_summary())
    check("a tool Intervals.icu can't answer (get_daily_summary): the plain sentence, not a failed Garmin call",
          daily.get("error") == intervals.NOT_ON_INTERVALS, str(daily)[:300])

    async def listed() -> tuple[set, str]:
        tools = await server.mcp._mcp_server.list_tools() if hasattr(server.mcp, "_mcp_server") else await server.mcp.list_tools()
        return {t.name for t in tools}, server.mcp._mcp_server.instructions if hasattr(server.mcp, "_mcp_server") else ""
    names, said = as_account(who, listed)
    check("only the tools that answer are listed, and its instructions are Intervals.icu's",
          names == server.INTERVALS_TOOLS and (not said or "Intervals.icu account" in said), f"{sorted(names)} {said[:80]}")
    garmin_names, _ = as_account(garmin_token, listed)
    check("a Garmin account's tool list is untouched", "get_plan" in garmin_names and len(garmin_names) > 10)
    check("credited to Intervals.icu", as_account(who, lambda: server._credit("get_activities", {})) == "Intervals.icu")
    check("one activity credited to its own watch",
          as_account(who, lambda: server._credit("get_activity_details", one)) == "COROS PACE 3 via Intervals.icu")

    print("the app, disconnect and delete")
    app_token = secrets.token_urlsafe(24)
    store.save_oauth_token(app_token, kind="access", client_id="daash-app", subject=who, scopes="", resource=None,
                           expires_at=int(time.time()) + 3600)
    h = {"Authorization": f"Bearer {app_token}"}
    statuses = {path: client().get(path, headers=h).status_code for path in
                ("/app/api/today", "/app/api/plan", "/app/api/you", "/app/api/providers")}
    check("the app's screens answer for it (no server errors)", all(s < 500 for s in statuses.values()), str(statuses))
    today = client().get("/app/api/today", headers=h).json()
    # Dec 20: the one place Garmin may be named is the line saying which runs Intervals.icu can't share
    # (the stand-in has one from Garmin Connect and one from Strava); the runs themselves show.
    shown = json.dumps({**today, "recent": {**(today.get("recent") or {}), "note": None}})
    check("its Today screen reads from Intervals.icu, never Garmin",
          "Intervals.icu" in shown and "Garmin" not in shown, shown[:400])
    check("its empty Today lists its recent runs, and says which it can't show",
          (today.get("recent") or {}).get("runs")
          and "Strava" in ((today.get("recent") or {}).get("note") or ""), json.dumps(today.get("recent"))[:400])
    check("its empty Today names the Intervals.icu calendar and says how sessions reach the device",
          today.get("calendar") == "your Intervals.icu calendar" and "Intervals.icu calendar" in (today.get("lands") or "")
          and "device" in (today.get("lands") or ""), json.dumps(today)[:400])
    check("its readiness says where it's from", (today.get("readiness") or {}).get("source") == "From Intervals.icu",
          json.dumps(today.get("readiness"))[:300])
    plan = client().get("/app/api/plan", headers=h).json()
    check("its empty Plan names the Intervals.icu calendar too",
          plan.get("calendar") == "your Intervals.icu calendar"
          and "Garmin" not in json.dumps({**plan, "recent": {**(plan.get("recent") or {}), "note": None}})
          and (plan.get("recent") or {}).get("runs"), json.dumps(plan)[:300])
    you = client().get("/app/api/you", headers=h).json()
    you_text = json.dumps(you)
    check("its You screen never says Garmin, and says where its runs come from",
          "Garmin" not in you_text and you.get("source_name") == "Intervals.icu" and today.get("source_name") == "Intervals.icu",
          [l for l in you_text.split('"') if "Garmin" in l][:5])
    check("its You screen names the watch via Intervals.icu", "via Intervals.icu" in json.dumps(you), json.dumps(you)[:400])
    cards = client().get("/app/api/providers", headers=h).json().get("providers", [])
    check("its You screen shows Intervals.icu, live, without the flag",
          [(p["name"], p["state"]) for p in cards] == [("intervals", "live")], str(cards))
    print("Coach, for an Intervals.icu account")
    # Dec 20: every Coach message from the first Intervals.icu sign-ups failed in under 0.1 s, before the model
    # was called: the run review took int() of an "i1001" run id. A run review (typed, or Ask the coach from the
    # run screen with its "i" id) is answered as one, and a turn that fails says why in PostHog.
    from garmin_mcp import chat_pilot

    os.environ["CHAT_API_KEY"] = "test-key"
    os.environ["CHAT_PILOT_OPEN"] = "1"
    seen: dict = {}

    class Said:
        def __init__(self, system):
            seen["system"] = system

        async def call(self, client_, on_text):
            out = chat_pilot.Call()
            out.text, out.stop, out.input_tokens = "Steady run.", "end_turn", 10
            await on_text(out.text)
            return out

        def add_results(self, *_):
            pass

        def add_note(self, *_):
            pass

    real_provider = chat_pilot.make_provider
    chat_pilot.make_provider = lambda cfg, system, tools, history: Said(system)

    def coach(body: dict) -> str:
        seen.clear()
        return client().post("/app/api/chat/send", headers=h, json=body).text

    before = len(base.SENT)
    typed = coach({"text": "How was my run?"})
    check("Coach answers a typed run review for an Intervals.icu account",
          "event: done" in typed and '"status":"done"' in typed and "event: error" not in typed, typed[-300:])
    check("... as a run review of its Intervals.icu run",
          "The message above is a run review" in seen.get("system", "") and "The run to review" in seen.get("system", ""),
          seen.get("system", "")[-400:])
    asked = coach({"text": "How did my run go against the plan?", "source": "ask", "where": "run",
                   "context": {"activity_id": "i1001", "date": base.RUN_DAY.isoformat()}})
    check("Ask the coach from an Intervals.icu run's screen is answered, about that run",
          '"status":"done"' in asked and "event: error" not in asked
          and "The run to review" in seen.get("system", ""), asked[-300:])
    check("an ask's context keeps an Intervals.icu run id, and still drops anything else",
          chat_pilot.ask_context({"activity_id": "i1001"}) == {"activity_id": "i1001"}
          and chat_pilot.ask_context({"activity_id": "x1001"}) == {}
          and chat_pilot.ask_context({"activity_id": "1001"}) == {"activity_id": 1001})
    plain = coach({"text": "What should I do today?"})
    check("an everyday question is answered too", '"status":"done"' in plain, plain[-300:])
    replies = [e for e in base.SENT[before:] if e["event"] == "chat_response"]
    check("every Coach turn here finished, none failed",
          len(replies) == 3 and all(e["properties"].get("status") == "done" for e in replies)
          and not [e for e in base.SENT[before:] if e["event"] == "coach_turn_failed"],
          str([e["properties"].get("status") for e in replies]))

    real_review = chat_pilot._review_system

    async def review_breaks(*_):
        raise ValueError("a run review that can't be built")

    chat_pilot._review_system = review_breaks
    before = len(base.SENT)
    fell_back = coach({"text": "How was my run?"})
    chat_pilot._review_system = real_review
    check("a run review that can't be put together falls back to the usual answer, and says so in PostHog",
          '"status":"done"' in fell_back and "event: error" not in fell_back
          and [e["properties"].get("error_type") for e in base.SENT[before:] if e["event"] == "coach_review_failed"]
          == ["ValueError"], fell_back[-300:])

    class Broken(Said):
        async def call(self, client_, on_text):
            raise RuntimeError("something private the runner wrote")

    chat_pilot.make_provider = lambda cfg, system, tools, history: Broken(system)
    before = len(base.SENT)
    broke = coach({"text": "Hello coach"})
    failed = [e["properties"] for e in base.SENT[before:] if e["event"] == "coach_turn_failed"]
    response = [e["properties"] for e in base.SENT[before:] if e["event"] == "chat_response"]
    check("a Coach turn that fails says why in PostHog: code, error class, where, account provider",
          "event: error" in broke and failed and failed[0].get("error_code") == "internal"
          and failed[0].get("error_type") == "RuntimeError" and failed[0].get("error_at") == "chat_pilot._run"
          and failed[0].get("account_provider") == "intervals", str(failed))
    check("... and chat_response carries the same reason",
          response and response[0].get("status") == "failed" and response[0].get("error_code") == "internal"
          and response[0].get("error_type") == "RuntimeError", str(response))
    check("... never the error's message", "something private" not in json.dumps(base.SENT[before:]))
    chat_pilot.make_provider = real_provider

    r = client().post("/app/api/providers/intervals/disconnect", headers=h, json={})
    check("Intervals.icu can't be disconnected on its own: it's how the account signs in",
          r.status_code == 409 and store.provider_connection(who, "intervals") is not None)
    STAND_IN.revoked.clear()
    r = client().post("/app/api/you/delete", headers=h, json={"confirm": "delete"})
    check("deleting the account: revoked at Intervals.icu, account and link gone",
          r.status_code == 200 and STAND_IN.revoked and store.get_user(who) is None
          and not store.provider_users("intervals", "i42"), f"{r.status_code} {STAND_IN.revoked}")

    print("Garmin accounts")
    plain = base.activities(garmin_token)
    check("a Garmin account's get_activities is as before", all("provider" not in a for a in plain["activities"]))
    check("Garmin is still everyone's default", providers.resolve(None) == "garmin" and store.route_of(garmin_token) is None)
    check("keep-alive skips Intervals.icu accounts too", "intervals" in store.NO_CONNECT_ROUTES)
    base.HTTPD.shutdown()
    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
