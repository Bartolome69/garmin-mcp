"""Intervals.icu, read-only, against a stand-in of its API (providers/intervals.py).

The stand-in is a small HTTP server that answers the way Intervals.icu's API
documentation and OAuth guide say it does (checked 9 Dec 2026): the token
swap with PKCE, activities (with Strava and Garmin stubs), wellness, 429 with
Retry-After, 401 for a revoked token, and DELETE /disconnect-app. It is not
Intervals.icu; nothing here reaches the internet.

What has to hold:
- sign-in: Connect hands out Intervals.icu's page with the client id, the
  redirect, read-only scopes and an S256 challenge; the callback swaps the code
  with the secret and the verifier, stores the token encrypted (no athlete name),
  and lands on You saying so; a cancelled, stale, replayed or under-scoped
  sign-in stores nothing and says why;
- reads: activities come into get_activities beside Garmin's, the same run once
  (Garmin's copy), stubs never shown as runs, Strava ones as one "sync your
  watch to Intervals.icu directly" line; wellness reads through the provider;
- details: an Intervals.icu activity ("i" id) opens with its laps or intervals
  as splits, credited to its own watch (Garmin's only for a Garmin device), and
  an id that isn't theirs is a plain line, not Reconnect;
- limits: reads are remembered; the budget is the app's (Intervals.icu counts
  an OAuth app's calls together: at least 5,000 a day, 2,500 a rolling 15 min)
  with a share per person; a 429's Retry-After pauses everyone; an answer
  saying the day is nearly spent stops calls till midnight UTC; none of it
  costs the person their Garmin list;
- a revoked grant reads Reconnect needed; Disconnect revokes and deletes;
- someone without Intervals.icu gets get_activities exactly as before.

    .venv/bin/python tests/intervals_test.py
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-intervals-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

# -- the stand-in Intervals.icu ----------------------------------------------------------------

TODAY = date.today()
RUN_DAY = TODAY - timedelta(days=2)


class StandIn:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.agents: list[str] = []
        self.challenge: str | None = None
        self.mode = "ok"          # "ok", "429", "revoked"
        self.revoked: list[str] = []
        self.token_forms: list[dict] = []
        self.last_query = ""
        self.remaining = "2400,4900"

    def wellness(self) -> list[dict]:
        return [{"id": RUN_DAY.isoformat(), "sleepSecs": 26100, "sleepScore": 81, "sleepQuality": 2,
                 "avgSleepingHR": 49, "hrv": 61.4, "restingHR": 46, "ctl": 51.2, "atl": 58.9}]

    def activities(self) -> list[dict]:
        d = RUN_DAY.isoformat()
        return [
            # The run Garmin also has (07:05 local, 9.2 km): 30 s later, 0.5% longer.
            {"id": "i1001", "start_date_local": f"{d}T07:05:30", "start_date": f"{d}T06:05:30Z", "type": "Run",
             "name": "Morning run", "distance": 9246.0, "moving_time": 2900, "elapsed_time": 2950,
             "average_heartrate": 148, "max_heartrate": 171, "device_name": "Garmin Forerunner 265",
             "icu_training_load": 62, "source": "GARMIN_CONNECT"},
            # A COROS run Garmin doesn't have.
            {"id": "i1002", "start_date_local": f"{(RUN_DAY - timedelta(days=1)).isoformat()}T18:10:00",
             "type": "TrailRun", "name": "Hill loop", "distance": 12000.0, "moving_time": 4500, "elapsed_time": 4700,
             "average_heartrate": 152, "total_elevation_gain": 420, "device_name": "COROS PACE 3",
             "icu_training_load": 95, "icu_rpe": 7, "source": "COROS"},
            # Stubs: what Intervals.icu may not share.
            {"id": "16639341172", "icu_athlete_id": "i42", "start_date_local": f"{d}T12:00:00", "source": "STRAVA",
             "_note": "STRAVA activities are not available via the API"},
            {"id": "i1003", "icu_athlete_id": "i42", "start_date_local": f"{d}T13:00:00", "source": "GARMIN_CONNECT",
             "_note": "GARMIN_CONNECT activities are not available via the API"},
        ]


STAND_IN = StandIn()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:  # quiet
        pass

    def _send(self, status: int, body: object = None, headers: dict | None = None) -> None:
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorised(self) -> bool:
        return self.headers.get("Authorization") == "Bearer tok-1"

    def do_GET(self) -> None:
        u = urlparse(self.path)
        STAND_IN.calls.append(("GET", u.path))
        STAND_IN.last_query = u.query
        STAND_IN.agents.append(self.headers.get("User-Agent", ""))
        if "Python-urllib" in self.headers.get("User-Agent", ""):
            return self._send(403, {"error": "error code: 1010"})
        if STAND_IN.mode == "429":
            return self._send(429, {"error": "Too many requests"}, {"Retry-After": "30"})
        self._rate = {"X-RateLimit-Limit": "2500,5000", "X-RateLimit-Remaining": STAND_IN.remaining}
        if STAND_IN.mode == "revoked" or not self._authorised():
            return self._send(401, {"status": 401, "error": "Unauthorized"})
        q = parse_qs(u.query)
        if u.path == "/api/v1/athlete/0/activities":
            if "oldest" not in q:
                return self._send(422, {"error": "oldest is required"})
            return self._send(200, STAND_IN.activities(), self._rate)
        if u.path.startswith("/api/v1/activity/"):
            found = next((a for a in STAND_IN.activities() if a["id"] == u.path.rsplit("/", 1)[1]), None)
            if found is None:
                return self._send(404, {"error": "Activity not found"})
            if q.get("intervals") == ["true"] and found["id"] == "i1002":
                found = {**found, "icu_intervals": [
                    {"type": "RECOVERY", "label": "Warmup", "distance": 2000.0, "moving_time": 720,
                     "average_heartrate": 131, "max_heartrate": 140, "average_cadence": 84.0},
                    {"type": "WORK", "distance": 1000.0, "moving_time": 250, "average_heartrate": 165,
                     "max_heartrate": 172, "total_elevation_gain": 35, "average_cadence": 90.5},
                    {"type": "RECOVERY", "distance": 400.0, "moving_time": 180, "average_heartrate": 140}]}
            return self._send(200, found, self._rate)
        if u.path == "/api/v1/athlete/0/wellness":
            return self._send(200, STAND_IN.wellness(), self._rate)
        return self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        u = urlparse(self.path)
        STAND_IN.calls.append(("POST", u.path))
        if u.path != "/api/oauth/token":
            return self._send(404, {})
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()}
        STAND_IN.token_forms.append(form)
        verifier = form.get("code_verifier", "")
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        if form.get("client_id") != "daash-test" or form.get("client_secret") != "s3cret" or challenge != STAND_IN.challenge:
            return self._send(400, {"error": "invalid_grant"})
        scope = {"good-code": "ACTIVITY:READ,WELLNESS:READ", "calendar-only": "CALENDAR:READ"}.get(form.get("code", ""))
        if scope is None:
            return self._send(400, {"error": "invalid_grant"})
        return self._send(200, {"token_type": "Bearer", "access_token": "tok-1", "scope": scope,
                                "athlete": {"id": "i42", "name": "Test Athlete"}})

    def do_DELETE(self) -> None:
        u = urlparse(self.path)
        STAND_IN.calls.append(("DELETE", u.path))
        if u.path == "/api/v1/disconnect-app":
            STAND_IN.revoked.append(self.headers.get("Authorization", ""))
            return self._send(200, {})
        return self._send(404, {})


HTTPD = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=HTTPD.serve_forever, daemon=True).start()

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
os.environ["INTERVALS_BASE_URL"] = f"http://127.0.0.1:{HTTPD.server_address[1]}"
os.environ["INTERVALS_CLIENT_ID"] = "daash-test"
os.environ["INTERVALS_CLIENT_SECRET"] = "s3cret"
os.environ.pop("INTERVALS_REDIRECT_URI", None)
os.environ.pop("ANALYTICS_INTERNAL_IDS", None)

import anyio  # noqa: E402

from garmin_mcp import session as session_mod  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

DEMO = DemoGarmin()
session_mod.build_client = lambda **_: DEMO

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import analytics, official, server, store  # noqa: E402
from garmin_mcp.providers import catalog, intervals  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

SENT: list[dict] = []
analytics._post = SENT.append
FLAGGED: set[str] = set()
analytics._fetch_flags = lambda who: {"flags": {"provider_intervals_enabled": {"enabled": who in FLAGGED}}}

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


def posted(event: str) -> list[dict]:
    time.sleep(0.3)
    return [e for e in SENT if e["event"] == event]


def person(email: str) -> tuple[str, dict]:
    user_token = store.save_user(session_mod.mask_email(email), '{"di_token": "x"}',
                                 email_hash=store.email_fingerprint(email), email=email)
    token = secrets.token_urlsafe(24)
    store.save_oauth_token(token, kind="access", client_id="daash-app", subject=user_token, scopes="",
                           resource=None, expires_at=int(time.time()) + 3600)
    return user_token, {"Authorization": f"Bearer {token}"}


def activities(user_token: str, **kw) -> dict:
    """get_activities as this person, the way a tool call runs it."""
    t1 = official.use(user_token)
    t2 = session_mod.use_session(hosted.session_for(user_token))
    try:
        return anyio.run(lambda: server.get_activities(**kw))
    finally:
        session_mod.reset_session(t2)
        official.reset(t1)


def details(user_token: str, activity_id) -> dict:
    """get_activity_details as this person."""
    t1 = official.use(user_token)
    t2 = session_mod.use_session(hosted.session_for(user_token))
    try:
        return anyio.run(lambda: server.get_activity_details(activity_id))
    finally:
        session_mod.reset_session(t2)
        official.reset(t1)


def garmin_run() -> None:
    """The run both providers have, on Garmin's side: 07:05 local, 9.2 km."""
    start = datetime.combine(RUN_DAY, datetime.min.time()).replace(hour=7, minute=5)
    DEMO.demo_activities[9001] = {
        "activityId": 9001, "activityName": "Easy run", "activityType": {"typeKey": "running"},
        "startTimeLocal": start.strftime("%Y-%m-%d %H:%M:%S"), "distance": 9200.0, "duration": 2950.0,
        "movingDuration": 2900.0, "averageSpeed": 9200 / 2900, "averageHR": 147, "maxHR": 170}


def garmin_only(got: dict) -> list:
    """The ids shown, or [] if any of them came from Intervals.icu."""
    ids = [a.get("activity_id") for a in got["activities"]]
    return [] if any(str(i).startswith("i") for i in ids) else ids


def sign_in(client: TestClient, headers: dict) -> tuple[str, dict]:
    r = client.post("/app/api/providers/intervals/authorize", headers=headers, json={})
    url = urlparse(r.json().get("url", ""))
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    STAND_IN.challenge = q.get("code_challenge")
    return q.get("state", ""), q


def said(r) -> str:
    loc = r.headers.get("location", "")
    return parse_qs(urlparse(loc.replace("#/you?", "?")).query).get("said", [""])[0]


def flow_checks() -> None:
    client = TestClient(hosted.build_app(), base_url="http://localhost", follow_redirects=False)
    bart_token, bart = person("runner@example.com")
    other_token, other = person("garmin-only@example.com")
    FLAGGED.add(analytics.distinct_id(store.email_fingerprint("runner@example.com")))
    analytics._FLAGS.clear()
    garmin_run()

    before_other = activities(other_token)
    check("someone without Intervals.icu: get_activities as before (no Intervals words, no provider marks)",
          "intervals" not in before_other and all("provider" not in a for a in before_other["activities"])
          and not STAND_IN.calls, json.dumps(before_other)[:300])

    card = client.get("/app/api/providers", headers=bart).json()["providers"][0]
    check("the card offers OAuth only, and Connect is on now the app is configured",
          card["auth"] == ["oauth"] and card["can_connect"] is True, str(card))
    check("without the flag, authorize is the plain 404",
          client.post("/app/api/providers/intervals/authorize", headers=other, json={}).status_code == 404)

    state, q = sign_in(client, bart)
    check("Connect sends the person to Intervals.icu's page: client id, redirect, read-only scopes, S256",
          q.get("client_id") == "daash-test"
          and q.get("redirect_uri") == "https://daash.run/app/connect/intervals/callback"
          and q.get("scope") == "ACTIVITY:READ,WELLNESS:READ"
          and q.get("code_challenge_method") == "S256" and len(q.get("code_challenge", "")) == 43 and state, str(q))

    r = client.get(f"/app/connect/intervals/callback?error=access_denied&state={state}")
    check("cancelled at Intervals.icu: back on You, nothing stored, 'declined' reported",
          r.status_code == 302 and r.headers["location"].startswith("/app/#/you?said=")
          and "cancelled" in said(r) and store.provider_connection(bart_token, "intervals") is None
          and posted("provider_error")[-1]["properties"]["error_type"] == "declined", r.headers.get("location", ""))
    r = client.get(f"/app/connect/intervals/callback?code=good-code&state={state}")
    check("the cancelled sign-in's state can't be used again", "didn't start here" in said(r)
          and store.provider_connection(bart_token, "intervals") is None, said(r))
    r = client.get("/app/connect/intervals/callback?code=good-code&state=made-up")
    check("an unknown state stores nothing", "didn't start here" in said(r)
          and store.provider_connection(bart_token, "intervals") is None)

    state, _ = sign_in(client, bart)
    r = client.get(f"/app/connect/intervals/callback?code=calendar-only&state={state}")
    check("a grant without activities or wellness is refused, nothing stored",
          "leave them ticked" in said(r) and store.provider_connection(bart_token, "intervals") is None, said(r))

    state, _ = sign_in(client, bart)
    before = len(SENT)
    r = client.get(f"/app/connect/intervals/callback?code=good-code&state={state}")
    conn = store.provider_connection(bart_token, "intervals")
    form = STAND_IN.token_forms[-1]
    check("a good sign-in: the code swapped with the secret and the verifier, back on You saying so",
          said(r) == "Connected to Intervals.icu." and form.get("client_secret") == "s3cret" and form.get("code_verifier"),
          said(r))
    check("stored: the token, the scopes granted and the athlete id; not the athlete's name",
          conn is not None and conn.auth == "oauth" and conn.external_id == "i42"
          and conn.credentials == {"access_token": "tok-1", "scope": "ACTIVITY:READ,WELLNESS:READ", "athlete_id": "i42"},
          str(conn and conn.credentials))
    raw = sqlite3.connect(os.environ["GARMIN_MCP_DB"]).execute(
        "SELECT credentials_enc FROM provider_connections WHERE user_token = ?", (bart_token,)).fetchone()[0]
    check("stored encrypted", b"tok-1" not in bytes(raw))
    connected = [e for e in posted("provider_connected") if SENT.index(e) >= before]
    check("provider_connected says oauth, carries no token",
          connected and connected[-1]["properties"].get("auth") == "oauth" and "tok-1" not in str(connected[-1]))
    named = [e for e in SENT[before:] if e["event"] == "$identify"]
    check("connecting from You sets the account's email on the profile, and not on the event",
          [(e["distinct_id"], e["properties"].get("$set")) for e in named]
          == [(connected[-1]["distinct_id"], {"email": store.email_for(bart_token)})]
          and store.email_for(bart_token) not in str(connected), str(named))
    r = client.get(f"/app/connect/intervals/callback?code=good-code&state={state}")
    check("the same callback replayed is refused", "didn't start here" in said(r))
    check("the card reads Live", client.get("/app/api/providers", headers=bart).json()["providers"][0]["state"] == "live")

    # -- reads -----------------------------------------------------------------------------------
    STAND_IN.calls.clear()
    got = activities(bart_token)
    runs = got["activities"]
    ids = [a.get("activity_id") for a in runs]
    check("the run both have shows once, Garmin's copy", 9001 in ids and "i1001" not in ids, str(ids))
    coros = next((a for a in runs if a.get("activity_id") == "i1002"), {})
    check("Intervals.icu's own run is added, marked and in Daash's shape",
          coros.get("provider") == "intervals" and coros.get("via") == "Via Intervals.icu"
          and coros.get("type") == "trail_running" and coros.get("distance_km") == 12.0
          and coros.get("pace_per_km") == "6:15" and coros.get("heart_rate") == {"average_bpm": 152}, str(coros))
    check("Garmin's runs are marked too", next(a for a in runs if a.get("activity_id") == 9001).get("provider") == "garmin")
    starts = [a.get("start_local") for a in runs]
    check("one list, newest first, both providers' runs in place",
          starts == sorted(starts, reverse=True) and ids.index(9001) < ids.index("i1002"), str(ids))
    check("stubs are never shown as runs", not {"16639341172", "i1003"} & set(map(str, ids)))
    words = got.get("intervals") or ""
    check("a Strava stub reads as 'sync your watch to Intervals.icu directly', not an error",
          "from Strava" in words and "Sync your watch to Intervals.icu directly" in words and "error" not in words.lower(), words)
    check("a Garmin stub isn't mentioned: Garmin's own list has it", "Garmin Connect" not in words, words)
    check("one call to Intervals.icu, naming Daash (a Python-urllib agent is refused there)",
          STAND_IN.calls == [("GET", "/api/v1/athlete/0/activities")] and STAND_IN.agents[-1].startswith("Daash/"),
          str(STAND_IN.calls))
    activities(bart_token)
    check("asked again: answered from memory, no second call", len(STAND_IN.calls) == 1, str(STAND_IN.calls))
    dated = activities(bart_token, start_date=(RUN_DAY - timedelta(days=3)).isoformat(), end_date=TODAY.isoformat())
    dated_ids = [a.get("activity_id") for a in dated["activities"]]
    check("a date range is asked for as that range, merged the same way",
          len(STAND_IN.calls) == 2
          and STAND_IN.last_query == f"oldest={(RUN_DAY - timedelta(days=3)).isoformat()}&newest={TODAY.isoformat()}"
          and 9001 in dated_ids and "i1002" in dated_ids and "i1001" not in dated_ids
          and dated["total_matching"] == dated["count"], str(dated_ids))

    t = official.use(bart_token)
    try:
        days = server.INTERVALS.run(lambda c: c.wellness(RUN_DAY, RUN_DAY))
    finally:
        official.reset(t)
    w = intervals.summarise_wellness(days[0])
    check("wellness reads through the provider: sleep, HRV, resting HR",
          w["sleep"]["duration"] == "7:15:00" and w["sleep"]["score"] == 81 and w["hrv_rmssd_ms"] == 61.4
          and w["resting_hr"] == 46 and w["provider"] == "intervals", str(w))

    # -- one activity's details ------------------------------------------------------------------
    STAND_IN.calls.clear()
    run = details(bart_token, "i1002")
    splits = run.get("splits") or []
    check("an Intervals.icu activity opens with its intervals as splits",
          run.get("source") == "Intervals.icu" and run["summary"]["device"] == "COROS PACE 3"
          and run.get("splits_count") == 3 and splits[0].get("label") == "Warmup"
          and splits[1] == {"split": 2, "intensity": "interval", "distance_km": 1.0, "duration": "4:10",
                            "avg_hr": 165, "max_hr": 172, "elevation_gain_m": 35, "pace_per_km": "4:10",
                            "avg_cadence_spm": 181}
          and splits[2]["intensity"] == "recovery"
          and STAND_IN.calls == [("GET", "/api/v1/activity/i1002")] and "intervals=true" in STAND_IN.last_query,
          json.dumps(run)[:500])
    check("asked again: from memory", (details(bart_token, "i1002"), len(STAND_IN.calls))[1] == 1, str(STAND_IN.calls))
    t1 = official.use(bart_token)
    try:
        credit = anyio.run(lambda: server._credit("get_activity_details", run))
        garmin_credit = anyio.run(lambda: server._credit("get_activity_details", intervals.details(STAND_IN.activities()[0])))
    finally:
        official.reset(t1)
    check("credited to its own watch via Intervals.icu, never to Garmin",
          credit == "COROS PACE 3 via Intervals.icu", credit)
    check("a Garmin-recorded activity keeps Garmin's credit (Intervals.icu's terms)",
          garmin_credit == "Garmin Forerunner 265", garmin_credit)
    gone = details(bart_token, "i999")
    check("an id that isn't theirs is a plain line, and the card stays Live",
          "No Intervals.icu activity" in (gone.get("error") or "")
          and client.get("/app/api/providers", headers=bart).json()["providers"][0]["state"] == "live", str(gone))
    stub = details(bart_token, "i1003")
    check("a stub's id isn't opened as a run", "error" in stub, str(stub))
    check("a Garmin id still goes to Garmin", details(bart_token, 9001).get("source") != "Intervals.icu")
    before = len(STAND_IN.calls)
    details(other_token, "i1002")
    check("someone without Intervals.icu: an 'i' id isn't sent to Intervals.icu",
          len(STAND_IN.calls) == before, str(STAND_IN.calls[before:]))

    # -- limits ----------------------------------------------------------------------------------
    server.INTERVALS.forget(bart_token)
    STAND_IN.mode = "429"
    STAND_IN.calls.clear()
    got = activities(bart_token)
    check("a 429: the Garmin list still comes back, with a plain line",
          9001 in garmin_only(got) and "couldn't be read just now" in got.get("intervals", ""),
          json.dumps(got)[:300])
    check("and Retry-After is honoured: no call until it passes", (activities(bart_token), len(STAND_IN.calls))[1] == 1,
          str(STAND_IN.calls))
    check("a 429 doesn't mark the card Reconnect",
          client.get("/app/api/providers", headers=bart).json()["providers"][0]["state"] == "live")
    check("provider_error says rate_limited", posted("provider_error")[-1]["properties"]["error_type"] == "rate_limited")
    intervals.BUDGET.clear()
    STAND_IN.mode = "ok"

    clock = [1_000_000.0]
    b = intervals.Budget(app_daily=5, app_window=3, person_daily=2, now=lambda: clock[0])
    b.take("x"), b.take("x")
    try:
        b.take("x")
        check("one person's share of the day stops their calls", False)
    except intervals.RateLimited:
        check("one person's share of the day stops their calls", True)
    b.take("y")
    check("one person's share isn't another's, and the app counts both", b.used("y") == 1 and b.used() == 3)
    try:
        b.take("z")
        check("the app's rolling 15 minutes stops everyone", False)
    except intervals.RateLimited as exc:
        check("the app's rolling 15 minutes stops everyone", 0 < (exc.retry_after or 0) <= intervals.WINDOW_SECONDS)
    clock[0] += intervals.WINDOW_SECONDS + 1
    b.take("z"), b.take("w")
    try:
        b.take("v")
        check("the app's day stops everyone, till midnight UTC", False)
    except intervals.RateLimited as exc:
        check("the app's day stops everyone, till midnight UTC", 0 < (exc.retry_after or 0) <= 86400)
    check("the defaults stay under Intervals.icu's floor (5,000 a day, 2,500 in 15 min)",
          intervals.PERSON_DAILY < intervals.APP_DAILY < 5000 and intervals.APP_WINDOW < 2500)
    b2 = intervals.Budget(now=lambda: clock[0])
    b2.observe("2000,80")
    try:
        b2.take("x")
        check("Intervals.icu saying the day is nearly spent stops calls", False)
    except intervals.RateLimited:
        check("Intervals.icu saying the day is nearly spent stops calls", True)
    b3 = intervals.Budget(now=lambda: clock[0])
    b3.observe("garbage"), b3.observe(None), b3.observe("2400,4900")
    check("a missing or odd X-RateLimit-Remaining changes nothing", (b3.take("x"), b3.used("x"))[1] == 1)
    STAND_IN.remaining = "30,4000"
    server.INTERVALS.forget(bart_token)
    STAND_IN.calls.clear()
    activities(bart_token)
    server.INTERVALS.forget(bart_token)
    activities(bart_token)
    check("a nearly spent 15 minutes, read off a real answer, pauses the next call",
          len([c for c in STAND_IN.calls if c[1].endswith("/activities")]) == 1, str(STAND_IN.calls))
    STAND_IN.remaining = "2400,4900"
    intervals.BUDGET.clear()

    activities(bart_token)                 # fills the memory
    while intervals.BUDGET.used(bart_token) < intervals.PERSON_DAILY:
        intervals.BUDGET.take(bart_token)
    server.INTERVALS._memory = {k: (0.0, v) for k, (_, v) in server.INTERVALS._memory.items()}  # all stale
    got = activities(bart_token)
    check("budget spent: an older copy is better than nothing",
          "i1002" in [a.get("activity_id") for a in got["activities"]] and not got.get("intervals", "").startswith("Intervals.icu couldn't"),
          json.dumps(got)[:300])
    intervals.BUDGET.clear()

    # -- a revoked grant -------------------------------------------------------------------------
    server.INTERVALS.forget(bart_token)
    STAND_IN.mode = "revoked"
    got = activities(bart_token)
    card = client.get("/app/api/providers", headers=bart).json()["providers"][0]
    check("revoked at Intervals.icu: Garmin's list, the card Reconnect needed with the reason",
          9001 in garmin_only(got) and card["state"] == "reconnect"
          and "Reconnect" in (card["error"] or ""), str(card))
    STAND_IN.calls.clear()
    activities(bart_token)
    check("while Reconnect is needed nothing is asked of Intervals.icu", not STAND_IN.calls, str(STAND_IN.calls))
    STAND_IN.mode = "ok"

    state, _ = sign_in(client, bart)
    client.get(f"/app/connect/intervals/callback?code=good-code&state={state}")
    check("reconnecting makes it Live again, reported as a reconnect",
          client.get("/app/api/providers", headers=bart).json()["providers"][0]["state"] == "live"
          and posted("provider_connected")[-1]["properties"].get("reconnect") is True)

    # -- disconnect ------------------------------------------------------------------------------
    r = client.post("/app/api/providers/intervals/disconnect", headers=bart, json={})
    check("Disconnect: revoked at Intervals.icu with the token, then deleted",
          r.status_code == 200 and STAND_IN.revoked == ["Bearer tok-1"]
          and store.provider_connection(bart_token, "intervals") is None, r.text)
    STAND_IN.calls.clear()
    got = activities(bart_token)
    check("after Disconnect, get_activities is Garmin's alone and asks Intervals.icu nothing",
          "intervals" not in got and not STAND_IN.calls and all("provider" not in a for a in got["activities"]))

    r = client.post("/app/api/providers/intervals/connect", headers=bart,
                    json={"auth": "oauth", "credentials": {"access_token": "pasted"}})
    check("a token can't be pasted in through the generic connect", r.status_code == 400
          and store.provider_connection(bart_token, "intervals") is None, r.text)


def unit_checks() -> None:
    saved = {k: os.environ.pop(k) for k in ("INTERVALS_CLIENT_ID", "INTERVALS_CLIENT_SECRET")}
    try:
        intervals.IntervalsConnector().start("someone")
        check("without the app's id and secret, Connect isn't ready", False)
    except catalog.ConnectError:
        check("without the app's id and secret, Connect isn't ready", True)
    finally:
        os.environ.update(saved)
    c = intervals.IntervalsConnector(now=lambda: 0.0)
    url = c.start("someone")
    state = parse_qs(urlparse(url).query)["state"][0]
    c._now = lambda: intervals.PENDING_SECONDS + 1.0
    try:
        c.finish(state, "good-code")
        check("a sign-in left too long is refused", False)
    except catalog.ConnectError as exc:
        check("a sign-in left too long is refused", "too long" in str(exc))
    check("a stub is told apart from a run",
          intervals.is_stub({"id": "1", "source": "STRAVA", "_note": "x"})
          and not intervals.is_stub({"id": "2", "distance": 5000, "moving_time": 1500}))
    check("granted() reads the stored scopes",
          intervals.granted({"scope": "ACTIVITY:READ,WELLNESS:READ"}, "ACTIVITY")
          and not intervals.granted({"scope": "WELLNESS:READ"}, "ACTIVITY"))
    check("Intervals.icu is registered read-only: activities, sleep and HRV, nothing written",
          {c.value for c in server.INTERVALS.capabilities} == {"activities", "sleep", "hrv"})


def main() -> int:
    unit_checks()
    flow_checks()
    HTTPD.shutdown()
    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
