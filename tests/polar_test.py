"""Polar, read-only, against a stand-in of AccessLink (providers/polar.py).

The stand-in is a small HTTP server that answers the way Polar's AccessLink v3
docs and Polar's own example client say it does (read 17 Dec 2026): the token
swap with HTTP Basic auth answering x_user_id, POST /v3/users registration (409
when already registered), /v3/exercises, /v3/exercises/{id}, /v3/users/sleep,
/v3/users/nightly-recharge, 429 with Retry-After, 401 for a revoked token, and
DELETE /v3/users/{id}. It is not Polar; nothing here reaches the internet.

What has to hold:
- sign-in: Connect hands out Polar Flow's page with the client id, the
  redirect, accesslink.read_all and a state; the callback swaps the code with
  Basic auth, registers the person, stores the token and Polar user id
  encrypted (nothing else), and lands on You saying so; a cancelled, stale or
  refused sign-in stores nothing and says why; already registered is fine;
- reads: exercises in get_activities' shape (sport, local start, km, pace, HR,
  load), one exercise's summary (no laps, said so), nights joined with Nightly
  Recharge by date; a client without sleep (403) is no nights, not Reconnect;
- limits: reads are remembered; a 429 pauses every call and an older copy is
  answered; the budget is the app's;
- a revoked token (401) is AuthRevoked; Disconnect de-registers and deletes;
- without the client id and secret Connect isn't ready; the card needs the flag.

    .venv/bin/python tests/polar_test.py
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import sys
import threading
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-polar-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

# -- the stand-in AccessLink -------------------------------------------------------------------

TODAY = date.today()
RUN_DAY = TODAY - timedelta(days=2)
NIGHT = TODAY - timedelta(days=1)
BASIC = "Basic " + base64.b64encode(b"daash-polar:p0lar").decode()


class StandIn:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.token_forms: list[dict] = []
        self.registered: list[dict] = []
        self.deregistered: list[str] = []
        self.revoked_tokens: set[str] = set()
        self.already_registered = False
        self.sleep_shared = True
        self.throttle = False
        self.user_id = 40777040777

    def reset(self) -> None:
        self.__init__()


STAND_IN = StandIn()

EXERCISES = [
    {"id": "Ab12Cd", "upload_time": f"{RUN_DAY}T08:10:00Z", "polar_user": "https://www.polaraccesslink.com/v3/users/40777040777",
     "device": "Polar Vantage V3", "start_time": f"{RUN_DAY}T07:05:00", "start_time_utc_offset": 0,
     "duration": "PT48M20S", "calories": 610, "distance": 9200.0,
     "heart_rate": {"average": 147, "maximum": 171}, "training_load": 92.4, "sport": "RUNNING",
     "detailed_sport_info": "RUNNING_ROAD", "running_index": 54, "ascent": 41.0,
     "training_load_pro": {"cardio-load": 92.4, "muscle-load": 40.1}},
    {"id": "Zz99Yy", "device": "Polar Vantage V3", "start_time": f"{RUN_DAY - timedelta(days=1)}T18:00:00",
     "duration": "PT1H5M", "distance": 31000.0, "heart_rate": {"average": 131, "maximum": 160},
     "sport": "CYCLING", "detailed_sport_info": "ROAD_BIKING"},
]
NIGHTS = [{"polar_user": "x", "date": str(NIGHT), "sleep_start_time": f"{NIGHT - timedelta(days=1)}T23:10:00+00:00",
           "sleep_end_time": f"{NIGHT}T06:50:00+00:00", "light_sleep": 14400, "deep_sleep": 5400, "rem_sleep": 5700,
           "unrecognized_sleep_stage": 300, "sleep_score": 81, "total_interruption_duration": 1500,
           "continuity": 3.4, "sleep_charge": 4}]
RECHARGES = [{"polar_user": "x", "date": str(NIGHT), "heart_rate_avg": 52, "beat_to_beat_avg": 1150,
              "heart_rate_variability_avg": 61, "breathing_rate_avg": 14.2, "nightly_recharge_status": 5,
              "ans_charge": 4.1, "ans_charge_status": 4}]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a) -> None:  # quiet
        pass

    def _send(self, code: int, body, headers: dict | None = None) -> None:
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _token_ok(self) -> bool:
        auth = self.headers.get("Authorization", "")
        return auth == "Bearer ptok-1" and "ptok-1" not in STAND_IN.revoked_tokens

    def do_GET(self) -> None:
        u = urlparse(self.path)
        STAND_IN.calls.append(("GET", u.path))
        if STAND_IN.throttle:
            return self._send(429, {"error": "slow down"}, {"Retry-After": "30"})
        if not self._token_ok():
            return self._send(401, {"error": "unauthorized"})
        if u.path == "/v3/exercises":
            return self._send(200, EXERCISES)
        if u.path.startswith("/v3/exercises/"):
            ex = next((e for e in EXERCISES if e["id"] == u.path.rsplit("/", 1)[1]), None)
            return self._send(200, ex) if ex else self._send(404, {"error": "not found"})
        if u.path in ("/v3/users/sleep", "/v3/users/sleep/"):
            return self._send(200, {"nights": NIGHTS}) if STAND_IN.sleep_shared else self._send(403, {"error": "forbidden"})
        if u.path in ("/v3/users/nightly-recharge", "/v3/users/nightly-recharge/"):
            return self._send(200, {"recharges": RECHARGES}) if STAND_IN.sleep_shared else self._send(403, {})
        return self._send(404, {})

    def do_POST(self) -> None:
        u = urlparse(self.path)
        STAND_IN.calls.append(("POST", u.path))
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        if u.path == "/oauth2/token":
            form = {k: v[0] for k, v in parse_qs(raw).items()}
            STAND_IN.token_forms.append({**form, "_auth": self.headers.get("Authorization", "")})
            if self.headers.get("Authorization") != BASIC or form.get("grant_type") != "authorization_code":
                return self._send(401, {"error": "invalid_client"})
            if form.get("code") != "good-code":
                return self._send(400, {"error": "invalid_grant"})
            return self._send(200, {"access_token": "ptok-1", "token_type": "bearer", "expires_in": 315360000,
                                    "x_user_id": STAND_IN.user_id})
        if u.path == "/v3/users":
            if not self._token_ok():
                return self._send(401, {})
            STAND_IN.registered.append(json.loads(raw or "{}"))
            if STAND_IN.already_registered:
                return self._send(409, {"error": "already registered"})
            STAND_IN.already_registered = True
            return self._send(200, {"polar-user-id": STAND_IN.user_id, "member-id": json.loads(raw)["member-id"],
                                    "first-name": "Test", "last-name": "Runner"})
        return self._send(404, {})

    def do_DELETE(self) -> None:
        u = urlparse(self.path)
        STAND_IN.calls.append(("DELETE", u.path))
        if u.path.startswith("/v3/users/") and self._token_ok():
            STAND_IN.deregistered.append(u.path.rsplit("/", 1)[1])
            STAND_IN.revoked_tokens.add("ptok-1")
            return self._send(204, None)
        return self._send(401, {})


HTTPD = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=HTTPD.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{HTTPD.server_address[1]}"

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
os.environ["POLAR_API_URL"] = BASE + "/v3"
os.environ["POLAR_AUTH_URL"] = BASE + "/oauth2/authorization"
os.environ["POLAR_TOKEN_URL"] = BASE + "/oauth2/token"
os.environ["POLAR_CLIENT_ID"] = "daash-polar"
os.environ["POLAR_CLIENT_SECRET"] = "p0lar"
os.environ.pop("POLAR_REDIRECT_URI", None)
os.environ.pop("ANALYTICS_INTERNAL_IDS", None)

from garmin_mcp import session as session_mod  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

DEMO = DemoGarmin()
session_mod.build_client = lambda **_: DEMO

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import analytics, server, store  # noqa: E402
from garmin_mcp.providers import catalog, intervals, polar  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

SENT: list[dict] = []
analytics._post = SENT.append
FLAGGED: set[str] = set()
analytics._fetch_flags = lambda who: {"flags": {"provider_polar_enabled": {"enabled": who in FLAGGED}}}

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


def said(r) -> str:
    loc = r.headers.get("location", "")
    return parse_qs(urlparse(loc.replace("#/you?", "?")).query).get("said", [""])[0]


def authorize(client: TestClient, headers: dict) -> tuple[str, dict]:
    r = client.post("/app/api/providers/polar/authorize", headers=headers, json={})
    url = urlparse(r.json().get("url", ""))
    return url.scheme + "://" + url.netloc + url.path, {k: v[0] for k, v in parse_qs(url.query).items()}


def flow_checks() -> None:
    client = TestClient(hosted.build_app(), base_url="http://localhost", follow_redirects=False)
    runner_token, runner = person("polar-runner@example.com")
    other_token, other = person("garmin-only@example.com")
    FLAGGED.add(analytics.distinct_id(store.email_fingerprint("polar-runner@example.com")))
    analytics._FLAGS.clear()

    cards = client.get("/app/api/providers", headers=runner).json()["providers"]
    card = next((c for c in cards if c["name"] == "polar"), {})
    check("the Polar card shows with the flag: OAuth only, Connect on, From Polar",
          card.get("auth") == ["oauth"] and card.get("can_connect") is True and card.get("via") == "From Polar",
          str(cards))
    check("without the flag, authorize is the plain 404",
          client.post("/app/api/providers/polar/authorize", headers=other, json={}).status_code == 404)

    page, q = authorize(client, runner)
    check("Connect sends the person to Polar Flow's page with the client id, Daash's redirect and read_all",
          page == BASE + "/oauth2/authorization" and q.get("client_id") == "daash-polar"
          and q.get("redirect_uri") == polar.DEFAULT_REDIRECT and q.get("scope") == "accesslink.read_all"
          and q.get("response_type") == "code" and len(q.get("state", "")) > 20, str(q))

    r = client.get("/app/connect/polar/callback", params={"state": q["state"], "error": "access_denied"})
    check("a cancelled sign-in stores nothing and says so",
          "cancelled" in said(r) and store.provider_connection(runner_token, "polar") is None, said(r))

    _, q = authorize(client, runner)
    r = client.get("/app/connect/polar/callback", params={"state": q["state"], "code": "bad-code"})
    check("a refused code stores nothing and says why",
          "didn't accept" in said(r) and store.provider_connection(runner_token, "polar") is None, said(r))

    _, q = authorize(client, runner)
    r = client.get("/app/connect/polar/callback", params={"state": q["state"], "code": "good-code"})
    conn = store.provider_connection(runner_token, "polar")
    form = STAND_IN.token_forms[-1]
    check("the code is swapped with HTTP Basic (id and secret), grant type and Daash's redirect",
          form["_auth"] == BASIC and form.get("redirect_uri") == polar.DEFAULT_REDIRECT
          and "client_secret" not in form, str(form))
    check("the person is registered with Daash's client before any read",
          STAND_IN.registered and STAND_IN.registered[-1] == {"member-id": "daash-40777040777"}, str(STAND_IN.registered))
    check("the token and Polar user id are stored, nothing else (no name)",
          conn is not None and conn.credentials == {"access_token": "ptok-1", "user_id": "40777040777"}
          and conn.external_id == "40777040777", str(conn and conn.credentials))
    check("the callback lands on You saying it's connected", said(r) == "Connected to Polar.", said(r))
    check("provider_connected is sent, without the token",
          any(e["properties"].get("provider") == "polar" for e in posted("provider_connected"))
          and "ptok-1" not in json.dumps(SENT))

    r = client.get("/app/connect/polar/callback", params={"state": q["state"], "code": "good-code"})
    check("a replayed state is refused", "too long" in said(r), said(r))

    _, q = authorize(client, runner)
    r = client.get("/app/connect/polar/callback", params={"state": q["state"], "code": "good-code"})
    check("signing in again when already registered (409) still connects",
          said(r) == "Connected to Polar." and STAND_IN.registered[-1] == {"member-id": "daash-40777040777"}, said(r))

    # reads through the provider, as the current person
    P = server.POLAR
    rows = P.remembered(("exercises",), polar.EXERCISES_MEMORY, lambda c: c.exercises(), user_token=runner_token)
    run = polar.summarise_exercise(rows[0])
    check("an exercise in get_activities' shape: running, local start, km, pace, HR, load, From Polar",
          run["type"] == "running" and run["start_local"] == f"{RUN_DAY} 07:05:00" and run["distance_km"] == 9.2
          and run["pace_per_km"] == "5:15" and run["heart_rate"] == {"average_bpm": 147, "max_bpm": 171}
          and run["training_load"] == 92 and run["provider"] == "polar" and run["via"] == "From Polar"
          and run["duration"] == "48:20", json.dumps(run))
    ride = polar.summarise_exercise(rows[1])
    check("a ride has no pace, and is cycling", ride["type"] == "cycling" and "pace_per_km" not in ride, str(ride))
    n = len(STAND_IN.calls)
    P.remembered(("exercises",), polar.EXERCISES_MEMORY, lambda c: c.exercises(), user_token=runner_token)
    check("a second read within the window is answered from memory", len(STAND_IN.calls) == n)

    one = P.remembered(("exercise", "Ab12Cd"), polar.EXERCISE_MEMORY, lambda c: c.exercise("Ab12Cd"),
                       user_token=runner_token)
    d = polar.details(one)
    check("one exercise opens as its summary, saying Polar shares no laps",
          d["summary"]["distance_km"] == 9.2 and "laps" in d["note"] and d["source"] == "Polar", str(d))
    check("an id that isn't theirs (or isn't an id) is None, not Reconnect",
          P.client(runner_token).exercise("nope404") is None and P.client(runner_token).exercise("../users") is None)

    client_ = P.client(runner_token)
    nights = polar.nights_by_date(client_.nights(), client_.recharges())
    night = nights.get(str(NIGHT), {})
    check("a night joins sleep and Nightly Recharge by date: total, stages, score, HRV, recharge in words",
          night.get("total_sleep") == "7:10:00" and night.get("sleep_score") == 81
          and night.get("average_hrv_ms") == 61 and night.get("nightly_recharge") == "good"
          and night.get("stages_minutes", {}).get("deep") == 90 and night.get("source") == "Polar", json.dumps(night))
    STAND_IN.sleep_shared = False
    check("a client without sleep (403) reads as no nights, not a lost grant",
          client_.nights() == [] and client_.recharges() == [])
    STAND_IN.sleep_shared = True

    STAND_IN.throttle = True
    P._memory = {k: (0.0, v[1]) for k, v in P._memory.items()}  # everything stale
    got = P.remembered(("exercises",), polar.EXERCISES_MEMORY, lambda c: c.exercises(), user_token=runner_token)
    check("a 429 answers the older copy rather than nothing", got == rows, json.dumps(got)[:200] + " vs " + json.dumps(rows)[:200])
    n = len(STAND_IN.calls)
    try:
        P.client(runner_token).exercises()
        check("after a 429 every call waits (no call made)", False)
    except polar.RateLimited:
        check("after a 429 every call waits (no call made)", len(STAND_IN.calls) == n)
    STAND_IN.throttle = False
    polar.BUDGET.clear()

    r = client.post("/app/api/providers/polar/disconnect", headers=runner, json={})
    check("Disconnect de-registers at Polar and deletes the link",
          r.status_code == 200 and STAND_IN.deregistered == ["40777040777"]
          and store.provider_connection(runner_token, "polar") is None, f"{r.status_code} {STAND_IN.deregistered}")
    try:
        polar.PolarClient("ptok-1", runner_token).exercises()
        check("a revoked token (401) is AuthRevoked", False)
    except polar.AuthRevoked:
        check("a revoked token (401) is AuthRevoked", True)


def unit_checks() -> None:
    saved = {k: os.environ.pop(k) for k in ("POLAR_CLIENT_ID", "POLAR_CLIENT_SECRET")}
    try:
        polar.PolarConnector().start("someone")
        check("without the client id and secret, Connect isn't ready", False)
    except catalog.ConnectError:
        check("without the client id and secret, Connect isn't ready", True)
    finally:
        os.environ.update(saved)
    c = polar.PolarConnector(now=lambda: 0.0)
    state = parse_qs(urlparse(c.start("someone")).query)["state"][0]
    check("claim() finds who started a sign-in", c.claim(state) == "someone")
    c._now = lambda: polar.PENDING_SECONDS + 1.0
    try:
        c.finish(state, "good-code")
        check("a sign-in left too long is refused", False)
    except catalog.ConnectError as exc:
        check("a sign-in left too long is refused", "too long" in str(exc))
    check("Polar's ISO durations read as seconds",
          polar.seconds("PT1H2M3.5S") == 3723.5 and polar.seconds("PT45M") == 2700 and polar.seconds("") is None
          and polar.seconds("junk") is None)
    check("sports map to Daash's names, detailed first",
          polar.sport({"sport": "RUNNING", "detailed_sport_info": "TREADMILL_RUNNING"}) == "treadmill_running"
          and polar.is_run({"sport": "RUNNING"}) and not polar.is_run({"sport": "CYCLING"}))
    check("a night with neither sleep nor recharge is None", polar.night_shape({"date": "2026-12-01"}, None) is None)
    check("Polar is registered read-only: activities, sleep and HRV, nothing written",
          {c.value for c in server.POLAR.capabilities} == {"activities", "sleep", "hrv"})
    check("Polar's budget is its own, under AccessLink's floor",
          polar.BUDGET is not intervals.BUDGET and polar.BUDGET.app_window < 500 and polar.BUDGET.app_daily < 5000)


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
