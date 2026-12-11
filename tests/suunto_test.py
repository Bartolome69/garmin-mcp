"""Suunto, read-only, against a stand-in of its Cloud API (providers/suunto.py).

The stand-in is a small HTTP server that answers the way Suunto's API Zone
pages say it does (as summarised 10 Nov 2026; see the module docstring): the
OAuth token swap with Basic auth, refresh, deauthorize, /v3/workouts,
/247samples/sleep and /recovery, the gateway's plain-text 401s, and the
webhook signature. The workouts, nights and Resources are made up in the
documented shapes. It is not Suunto; nothing here reaches the internet.

What has to hold:
- sign-in: Connect hands out Suunto's page with the client id, the redirect
  and a state; the callback swaps the code with Basic auth, stores the tokens
  and the Suunto username encrypted, lands on You saying so, and fills the last
  four weeks in three calls carrying the bearer token and the subscription key;
- webhooks: a signed one is kept for the account linked to its username; a
  missing or wrong signature, or an unknown username, keeps nothing;
- reads cost Suunto nothing: Suunto's runs join get_activities beside Garmin's,
  the same run once (Garmin's copy); a night Garmin doesn't have comes from
  Suunto in get_sleep_data; readiness gets Suunto's nights, HRV and load;
- tokens: refreshed before they run out (form body, Basic auth, newest refresh
  token kept); a refused refresh is retried, and only three in a row ask the
  person to reconnect; Suunto refusing Daash's subscription key never does;
- limits: a few calls a minute and the week's count, kept in the database;
- Disconnect deauthorizes at Suunto and deletes what was kept; so does deleting the account;
- someone without Suunto, or without the flag, sees nothing new.

    .venv/bin/python tests/suunto_test.py
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-suunto-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

TODAY = date.today()
RUN_DAY = TODAY - timedelta(days=2)
NIGHT_GARMIN_LACKS = TODAY - timedelta(days=3)
USERNAME = "suunto-runner-1"
WEBHOOK_SECRET = "notify-s3cret"


def jwt(claims: dict) -> str:
    """A token shaped like Suunto's (header.claims.signature); only the claims are read."""
    part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{part({'alg': 'none'})}.{part(claims)}.sig"


def ms(d: datetime) -> int:
    return int(d.timestamp() * 1000)


def utc(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, datetime.min.time(), timezone.utc).replace(hour=hour, minute=minute)


# A UK winter morning: local time = UTC, offset 0. The run Garmin also has: 07:05:20, 9.23 km.
SHARED_RUN = {"workoutKey": "5b190f5c52ce7b316acbd520", "activityId": 1, "workoutName": "Morning run",
              "startTime": ms(utc(RUN_DAY, 7, 5) + timedelta(seconds=20)), "timeOffsetInMinutes": 0,
              "totalTime": 2950.0, "totalDistance": 9230.0, "avgSpeed": 3.13, "energyConsumption": 610,
              "hrdata": {"workoutAvgHR": 146, "workoutMaxHR": 169, "userMaxHR": 190},
              "extensions": [{"type": "SummaryExtension"}]}
# A trail run only the Suunto watch recorded, the evening before (18:10 local in UTC+1: 17:10 UTC).
TRAIL_RUN = {"workoutKey": "6c2a1f0d63df8c427bdce631", "activityId": 22, "workoutName": "Hill loop",
             "startTime": ms(utc(RUN_DAY - timedelta(days=1), 17, 10)), "timeOffsetInMinutes": 60,
             "totalTime": 4500.0, "totalDistance": 12000.0, "totalAscent": 420.0, "recoveryTime": 64800,
             "hrdata": {"workoutAvgHR": 152, "workoutMaxHR": 178}}


def sleep_entry(night: date, asleep_h: float, hrv: float) -> dict:
    end = utc(night, 6, 30)
    secs = asleep_h * 3600
    return {"timestamp": (end - timedelta(seconds=secs + 1800)).isoformat().replace("+00:00", "Z"),
            "entryData": {"Duration": secs + 1800, "DeepSleepDuration": secs * 0.2, "LightSleepDuration": secs * 0.6,
                          "REMSleepDuration": secs * 0.2, "AvgHRV": hrv, "HRMin": 44, "HRAvg": 51,
                          "SleepQualityScore": 78, "Feeling": 3, "IsNap": False,
                          "BedtimeStart": (end - timedelta(seconds=secs + 1800)).isoformat().replace("+00:00", "Z"),
                          "BedtimeEnd": end.isoformat().replace("+00:00", "Z")}}


class StandIn:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.queries: dict[str, dict] = {}
        self.data_headers: list[dict] = []
        self.token_forms: list[dict] = []
        self.token_auth: list[str] = []
        self.deauthorized: list[tuple[str, str]] = []
        self.mode = "ok"          # "ok", "expired", "badkey", "429", "refuse-refresh"
        self.access = "acc-1"
        self.refresh = "ref-1"
        self.issued = 1

    def tokens(self) -> dict:
        self.issued += 1
        self.access, self.refresh = f"acc-{self.issued}", f"ref-{self.issued}"
        return {"access_token": jwt({"user": USERNAME, "exp": int(time.time()) + 86400, "n": self.access}),
                "token_type": "bearer", "refresh_token": self.refresh, "expires_in": 86400, "scope": "workout",
                "user": USERNAME}


STAND_IN = StandIn()
BASIC = "Basic " + base64.b64encode(b"daash-suunto:client-s3cret").decode()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:  # quiet
        pass

    def _send(self, status: int, body: object = None, headers: dict | None = None, text: str | None = None) -> None:
        data = text.encode() if text is not None else (json.dumps(body).encode() if body is not None else b"")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain" if text is not None else "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _bearer_claims(self) -> dict:
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        try:
            part = token.split(".")[1]
            return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        except (IndexError, ValueError):
            return {}

    def do_GET(self) -> None:
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        STAND_IN.calls.append(("GET", u.path))
        STAND_IN.queries[u.path] = q
        if u.path == "/oauth/deauthorize":
            STAND_IN.deauthorized.append((q.get("client_id", ""), self._bearer_claims().get("n", "")))
            return self._send(200, text="")
        STAND_IN.data_headers.append(dict(self.headers))
        if self.headers.get("Ocp-Apim-Subscription-Key") != "sub-key" or STAND_IN.mode == "badkey":
            return self._send(401, text="Access denied due to invalid subscription key. Make sure to provide a valid "
                                        "key for an active subscription. (SubscriptionKeyInvalid)\nAPIM Url: x")
        if STAND_IN.mode == "429":
            return self._send(429, text="Rate limit is exceeded. (RateLimitExceeded)", headers={"Retry-After": "40"})
        if STAND_IN.mode == "expired" or self._bearer_claims().get("n") != STAND_IN.access:
            return self._send(401, text="Invalid JWT. (TokenInvalid)\nAPIM Url: x")
        if u.path == "/v3/workouts":
            return self._send(200, {"error": None, "payload": [SHARED_RUN, TRAIL_RUN], "metadata": {"workoutcount": "2"}})
        if u.path == "/247samples/sleep":
            return self._send(200, [sleep_entry(TODAY - timedelta(days=d), 7.0 + (d % 3) * 0.25, 58 + d % 5)
                                    for d in range(1, 27)])
        if u.path == "/247samples/recovery":
            return self._send(200, [{"timestamp": utc(TODAY - timedelta(days=1), h).isoformat().replace("+00:00", "Z"),
                                     "entryData": {"Balance": b, "StressState": 1}} for h, b in ((7, 0.81), (9, 0.86))])
        return self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        u = urlparse(self.path)
        STAND_IN.calls.append(("POST", u.path))
        if u.path != "/oauth/token":
            return self._send(404, {})
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()).items()}
        STAND_IN.token_forms.append(form)
        STAND_IN.token_auth.append(self.headers.get("Authorization", ""))
        if self.headers.get("Authorization") != BASIC:
            return self._send(401, {"error": "invalid_client"})
        if form.get("grant_type") == "authorization_code":
            if form.get("code") != "good-code" or form.get("redirect_uri") != "https://daash.run/app/connect/suunto/callback":
                return self._send(400, {"error": "invalid_grant"})
            return self._send(200, STAND_IN.tokens())
        if form.get("grant_type") == "refresh_token":
            if STAND_IN.mode == "refuse-refresh" or form.get("refresh_token") != STAND_IN.refresh:
                return self._send(400, {"error": "invalid_grant"})
            STAND_IN.mode = "ok"
            return self._send(200, STAND_IN.tokens())
        return self._send(400, {"error": "unsupported_grant_type"})


HTTPD = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=HTTPD.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{HTTPD.server_address[1]}"

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
os.environ["SUUNTO_OAUTH_URL"] = BASE
os.environ["SUUNTO_API_URL"] = BASE
os.environ["SUUNTO_CLIENT_ID"] = "daash-suunto"
os.environ["SUUNTO_CLIENT_SECRET"] = "client-s3cret"
os.environ["SUUNTO_SUBSCRIPTION_KEY"] = "sub-key"
os.environ["SUUNTO_WEBHOOK_SECRET"] = WEBHOOK_SECRET
for k in ("SUUNTO_REDIRECT_URI", "SUUNTO_WEEKLY_CALLS", "ANALYTICS_INTERNAL_IDS"):
    os.environ.pop(k, None)

import anyio  # noqa: E402

from garmin_mcp import session as session_mod  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

DEMO = DemoGarmin()
session_mod.build_client = lambda **_: DEMO

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import analytics, native, official, server, store  # noqa: E402
from garmin_mcp.providers import catalog, suunto  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

SENT: list[dict] = []
analytics._post = SENT.append
FLAGGED: set[str] = set()
analytics._fetch_flags = lambda who: {"flags": {"provider_suunto_enabled": {"enabled": who in FLAGGED}}}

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


def as_person(user_token: str, fn):
    """fn() as this person, the way a tool call runs it."""
    t1 = official.use(user_token)
    t2 = session_mod.use_session(hosted.session_for(user_token))
    try:
        return anyio.run(fn)
    finally:
        session_mod.reset_session(t2)
        official.reset(t1)


def activities(user_token: str, **kw) -> dict:
    return as_person(user_token, lambda: server.get_activities(**kw))


def garmin_run() -> None:
    """The run both have, on Garmin's side: 07:05 local, 9.2 km."""
    DEMO.demo_activities.clear()
    start = datetime.combine(RUN_DAY, datetime.min.time()).replace(hour=7, minute=5)
    DEMO.demo_activities[9001] = {
        "activityId": 9001, "activityName": "Easy run", "activityType": {"typeKey": "running"},
        "startTimeLocal": start.strftime("%Y-%m-%d %H:%M:%S"), "distance": 9200.0, "duration": 2950.0,
        "movingDuration": 2900.0, "averageSpeed": 9200 / 2900, "averageHR": 147, "maxHR": 170}


def sign(body: bytes, secret: str = WEBHOOK_SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def said(r) -> str:
    loc = r.headers.get("location", "")
    return parse_qs(urlparse(loc.replace("#/you?", "?")).query).get("said", [""])[0]


def card_of(client: TestClient, headers: dict) -> dict:
    return next(p for p in client.get("/app/api/providers", headers=headers).json()["providers"] if p["name"] == "suunto")


def flow_checks() -> None:
    client = TestClient(hosted.build_app(), base_url="http://localhost", follow_redirects=False)
    bart_token, bart = person("runner@example.com")
    other_token, other = person("garmin-only@example.com")
    FLAGGED.add(analytics.distinct_id(store.email_fingerprint("runner@example.com")))
    analytics._FLAGS.clear()
    garmin_run()

    before_other = activities(other_token)
    check("someone without Suunto: get_activities as before (no Suunto words, no provider marks)",
          "suunto" not in before_other and all("provider" not in a for a in before_other["activities"])
          and not STAND_IN.calls, json.dumps(before_other)[:300])
    check("without the flag, authorize is the plain 404",
          client.post("/app/api/providers/suunto/authorize", headers=other, json={}).status_code == 404)

    card = card_of(client, bart)
    check("the card: Suunto, OAuth only, Connect on now the app is configured",
          card["label"] == "Suunto" and card["auth"] == ["oauth"] and card["can_connect"] is True
          and card["state"] == "connect", str(card))

    r = client.post("/app/api/providers/suunto/authorize", headers=bart, json={})
    url = urlparse(r.json().get("url", ""))
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    check("Connect sends the person to Suunto's page: code flow, client id, Daash's redirect, a state",
          url.path == "/oauth/authorize" and q.get("response_type") == "code" and q.get("client_id") == "daash-suunto"
          and q.get("redirect_uri") == "https://daash.run/app/connect/suunto/callback" and len(q.get("state", "")) > 20,
          str(q))

    r = client.get(f"/app/connect/suunto/callback?error=access_denied&state={q['state']}")
    check("cancelled at Suunto: back on You, nothing stored",
          "cancelled" in said(r) and store.provider_connection(bart_token, "suunto") is None, said(r))

    r = client.post("/app/api/providers/suunto/authorize", headers=bart, json={})
    state = parse_qs(urlparse(r.json()["url"]).query)["state"][0]
    STAND_IN.calls.clear()
    r = client.get(f"/app/connect/suunto/callback?code=good-code&state={state}")
    conn = store.provider_connection(bart_token, "suunto")
    form = STAND_IN.token_forms[-1]
    check("a good sign-in: the code swapped with Basic auth and the redirect, back on You saying so",
          said(r) == "Connected to Suunto." and STAND_IN.token_auth[-1] == BASIC
          and form == {"grant_type": "authorization_code", "code": "good-code",
                       "redirect_uri": "https://daash.run/app/connect/suunto/callback"}, f"{said(r)} {form}")
    check("stored: the tokens, when the access token runs out, and the Suunto username (the webhook key)",
          conn is not None and conn.external_id == USERNAME and conn.credentials["refresh_token"] == STAND_IN.refresh
          and conn.credentials["username"] == USERNAME and conn.credentials["expires_at"] > time.time() + 80000,
          str(conn and {k: v for k, v in conn.credentials.items() if k != "access_token"}))
    raw = sqlite3.connect(os.environ["GARMIN_MCP_DB"]).execute(
        "SELECT credentials_enc FROM provider_connections WHERE user_token = ? AND provider = 'suunto'",
        (bart_token,)).fetchone()[0]
    check("stored encrypted", STAND_IN.refresh.encode() not in bytes(raw) and USERNAME.encode() not in bytes(raw))
    check("provider_connected says suunto and oauth", posted("provider_connected")[-1]["properties"].get("provider") == "suunto")

    data_calls = [c for c in STAND_IN.calls if c[0] == "GET"]
    wq = STAND_IN.queries.get("/v3/workouts", {})
    check("connecting fills the last four weeks in three calls: workouts by start time, nights, Resources",
          data_calls == [("GET", "/v3/workouts"), ("GET", "/247samples/sleep"), ("GET", "/247samples/recovery")]
          and wq.get("filter-by-modification-time") == "false"
          and (int(wq["until"]) - int(wq["since"])) / 86400000 == suunto.BACKFILL_DAYS, str(STAND_IN.calls))
    h = STAND_IN.data_headers[-1]
    check("data calls carry the bearer token and the subscription key, and name Daash",
          h.get("Ocp-Apim-Subscription-Key") == "sub-key" and h.get("Authorization", "").startswith("Bearer ")
          and h.get("User-Agent", "").startswith("Daash/"), str({k: v for k, v in h.items() if k != "Authorization"}))
    check("the week's calls are counted in the database",
          store.count_provider_call("suunto", "probe") == 1 and sqlite3.connect(os.environ["GARMIN_MCP_DB"]).execute(
              "SELECT COUNT(*) FROM provider_calls WHERE provider = 'suunto'").fetchone()[0] >= 1)
    check("the card reads Live", card_of(client, bart)["state"] == "live")

    # -- reads: from what's kept, no call to Suunto -----------------------------------------------
    STAND_IN.calls.clear()
    got = activities(bart_token)
    runs = got["activities"]
    ids = [str(a.get("activity_id")) for a in runs]
    check("the run both have shows once, Garmin's copy", "9001" in ids and SHARED_RUN["workoutKey"] not in ids, str(ids))
    trail = next((a for a in runs if a.get("activity_id") == TRAIL_RUN["workoutKey"]), {})
    check("Suunto's own run is added, marked and in Daash's shape (local start from UTC + offset)",
          trail.get("provider") == "suunto" and trail.get("via") == "From Suunto" and trail.get("type") == "trail_running"
          and trail.get("distance_km") == 12.0 and trail.get("pace_per_km") == "6:15"
          and trail.get("start_local", "").endswith("18:10:00") and trail.get("heart_rate") == {"average_bpm": 152, "max_bpm": 178}
          and trail.get("recovery_time_hours") == 18.0, str(trail))
    check("one line says the shared run is shown once",
          "Garmin and Suunto both have are shown once, Garmin's copy" in (got.get("suunto") or ""), str(got.get("suunto")))
    check("reading runs asks Suunto nothing", not STAND_IN.calls, str(STAND_IN.calls))

    # -- webhooks --------------------------------------------------------------------------------
    new_run = {"workoutKey": "7d3b2e1e74e09d538cedf742", "activityId": 1, "workoutName": "Tempo",
               "startTime": ms(utc(TODAY - timedelta(days=1), 12, 0)), "timeOffsetInMinutes": 0,
               "totalTime": 2400.0, "totalDistance": 8000.0}
    body = json.dumps({"type": "WORKOUT_CREATED", "username": USERNAME, "workout": new_run,
                       "gear": {"manufacturer": "Suunto", "name": "Suunto Race", "productType": "SPORT_WATCH"}}).encode()
    r = client.post("/app/connect/suunto/notify", content=body, headers={"X-HMAC-SHA256-Signature": "0" * 64})
    r2 = client.post("/app/connect/suunto/notify", content=body)
    check("a webhook with a wrong or missing signature is refused and nothing is kept",
          r.status_code == 401 and r2.status_code == 401
          and not any(w.get("workoutKey") == new_run["workoutKey"]
                      for w in store.provider_items(bart_token, "suunto", "workout")))
    r = client.post("/app/connect/suunto/notify", content=body, headers={"X-HMAC-SHA256-Signature": sign(body)})
    time.sleep(0.2)
    tempo = next((a for a in activities(bart_token)["activities"] if a.get("activity_id") == new_run["workoutKey"]), {})
    check("a signed WORKOUT_CREATED: answered 200 at once, the run shows, with the watch",
          r.status_code == 200 and tempo.get("pace_per_km") == "5:00" and tempo.get("device") == "Suunto Race",
          f"{r.status_code} {tempo}")
    stranger = json.dumps({"type": "WORKOUT_CREATED", "username": "nobody-here", "workout": {**new_run, "workoutKey": "f" * 24}}).encode()
    r = client.post("/app/connect/suunto/notify", content=stranger, headers={"X-HMAC-SHA256-Signature": sign(stranger)})
    check("a webhook for a username nobody linked is answered and kept for no one",
          r.status_code == 200 and not sqlite3.connect(os.environ["GARMIN_MCP_DB"]).execute(
              "SELECT COUNT(*) FROM provider_items WHERE item_id = ?", ("f" * 24,)).fetchone()[0])
    nap = sleep_entry(TODAY, 0.5, 70)
    nap["entryData"]["IsNap"] = True
    sleep_body = json.dumps({"type": "SUUNTO_247_SLEEP_CREATED", "username": USERNAME,
                             "samples": [sleep_entry(TODAY, 6.0, 49), nap]}).encode()
    client.post("/app/connect/suunto/notify", content=sleep_body, headers={"X-HMAC-SHA256-Signature": sign(sleep_body)})
    rec_body = json.dumps({"type": "SUUNTO_247_RECOVERY_CREATED", "username": USERNAME, "samples": [
        {"timestamp": utc(TODAY, 7).isoformat(), "entryData": {"Balance": 0.64, "StressState": 2}}]}).encode()
    client.post("/app/connect/suunto/notify", content=rec_body, headers={"X-HMAC-SHA256-Signature": sign(rec_body)})
    time.sleep(0.2)
    nights = server.SUUNTO.nights(bart_token, TODAY, TODAY)
    check("a signed sleep webhook keeps last night (asleep time, not time in bed), not the nap; Resources joins it",
          TODAY in nights and nights[TODAY]["asleep_seconds"] == 6 * 3600 and nights[TODAY]["hrv_ms"] == 49
          and nights[TODAY]["resources_pct"] == 64, str(nights))
    check("webhooks ask Suunto nothing", not STAND_IN.calls, str(STAND_IN.calls))

    # -- sleep and readiness ---------------------------------------------------------------------
    real_sleep = DEMO.get_sleep_data
    DEMO.get_sleep_data = lambda day: {} if day == NIGHT_GARMIN_LACKS.isoformat() else real_sleep(day)
    try:
        night = as_person(bart_token, lambda: server.get_sleep_data(NIGHT_GARMIN_LACKS.isoformat()))
        garmin_night = as_person(bart_token, lambda: server.get_sleep_data(RUN_DAY.isoformat()))
        other_night = as_person(other_token, lambda: server.get_sleep_data(NIGHT_GARMIN_LACKS.isoformat()))
    finally:
        DEMO.get_sleep_data = real_sleep
    check("a night Garmin didn't record comes from Suunto, marked as Suunto's",
          night.get("provider") == "suunto" and night.get("source") == "Suunto" and night.get("total_sleep_hours")
          and set(night.get("stages") or {}) == {"deep", "light", "rem"} and night.get("average_hrv_ms"), str(night))
    check("a night Garmin has stays Garmin's", garmin_night.get("provider") is None and garmin_night.get("total_sleep"),
          str(garmin_night)[:200])
    check("someone without Suunto still hears Garmin had nothing", "no sleep data" in str(other_night.get("note")),
          str(other_night))

    sleep_in: dict = {RUN_DAY: 450.0}
    hrv_in: dict = {}
    load_in: dict = {}
    garmin_acts = list(DEMO.demo_activities.values())
    as_person(bart_token, lambda: native._with_suunto(sleep_in, hrv_in, load_in, garmin_acts, TODAY,
                                                      TODAY - timedelta(days=61), TODAY - timedelta(days=29)))
    check("readiness: Suunto fills the nights Garmin lacks, never replaces Garmin's",
          sleep_in[RUN_DAY] == 450.0 and sleep_in.get(NIGHT_GARMIN_LACKS) and len(sleep_in) >= 20, str(len(sleep_in)))
    check("readiness: Suunto's overnight HRV is there for the HRV signal", len(hrv_in) >= 20 and hrv_in.get(TODAY) == 49.0,
          str(sorted(hrv_in.items())[-3:]))
    trail_day = (RUN_DAY - timedelta(days=1))
    check("readiness: Suunto's own runs add load; the run Garmin also has doesn't count twice",
          load_in.get(trail_day, 0) > 0 and RUN_DAY not in load_in, str(load_in))
    nothing: dict = {}
    as_person(other_token, lambda: native._with_suunto(nothing, {}, {}, [], TODAY, TODAY - timedelta(days=61),
                                                       TODAY - timedelta(days=29)))
    check("readiness for someone without Suunto is untouched", nothing == {})

    # -- tokens ----------------------------------------------------------------------------------
    old_refresh = STAND_IN.refresh
    creds = store.provider_connection(bart_token, "suunto").credentials
    store.update_provider_credentials(bart_token, "suunto", {**creds, "expires_at": int(time.time()) + 60})
    STAND_IN.calls.clear()
    server.SUUNTO.backfill(bart_token)
    new = store.provider_connection(bart_token, "suunto").credentials
    check("a token about to run out is refreshed first: form body, Basic auth, the newest refresh token kept",
          STAND_IN.calls[0] == ("POST", "/oauth/token") and STAND_IN.token_forms[-1] == {"grant_type": "refresh_token", "refresh_token": old_refresh}
          and STAND_IN.token_auth[-1] == BASIC and new["refresh_token"] == STAND_IN.refresh != old_refresh,
          str(STAND_IN.calls[:2]))

    server.SUUNTO.budget.clear()  # a test makes more calls in a minute than the app may
    STAND_IN.mode = "expired"     # Suunto refuses the token early: one refresh, one retry
    STAND_IN.calls.clear()
    server.SUUNTO.client(bart_token).workouts(utc(TODAY, 0) - timedelta(days=2), utc(TODAY, 0))
    check("a token refused early: refreshed once, the call made once more",
          STAND_IN.calls == [("GET", "/v3/workouts"), ("POST", "/oauth/token"), ("GET", "/v3/workouts")], str(STAND_IN.calls))

    server.SUUNTO.budget.clear()
    STAND_IN.mode = "badkey"
    try:
        server.SUUNTO.client(bart_token).workouts(utc(TODAY, 0) - timedelta(days=2), utc(TODAY, 0))
        check("Suunto refusing Daash's subscription key is Daash's problem, not the person's", False)
    except suunto.Misconfigured:
        check("Suunto refusing Daash's subscription key is Daash's problem, not the person's",
              card_of(client, bart)["state"] == "live")
    STAND_IN.mode = "429"
    try:
        server.SUUNTO.client(bart_token).workouts(utc(TODAY, 0) - timedelta(days=2), utc(TODAY, 0))
        check("a 429 waits, as Retry-After says", False)
    except suunto.RateLimited as exc:
        check("a 429 waits, as Retry-After says", exc.retry_after == 40.0)
    STAND_IN.calls.clear()
    try:
        server.SUUNTO.client(bart_token).workouts(utc(TODAY, 0) - timedelta(days=2), utc(TODAY, 0))
    except suunto.RateLimited:
        pass
    check("and nothing is asked of Suunto until it passes", not STAND_IN.calls, str(STAND_IN.calls))
    server.SUUNTO.budget.clear()

    STAND_IN.mode = "refuse-refresh"
    creds = store.provider_connection(bart_token, "suunto").credentials
    store.update_provider_credentials(bart_token, "suunto", {**creds, "expires_at": 0})
    kinds = []
    for _ in range(3):
        try:
            server.SUUNTO.tokens.access(bart_token)
        except suunto.SuuntoError as exc:
            kinds.append(exc.kind)
    check("a refused refresh is tried again later; only the third in a row asks to reconnect",
          kinds == ["error", "error", "auth_revoked"]
          and store.provider_connection(bart_token, "suunto").credentials["refresh_token"] == STAND_IN.refresh, str(kinds))
    STAND_IN.mode = "ok"
    store.update_provider_credentials(bart_token, "suunto", {**creds, "expires_at": int(time.time()) + 86400})

    # -- disconnect ------------------------------------------------------------------------------
    access_now = STAND_IN.access
    r = client.post("/app/api/providers/suunto/disconnect", headers=bart, json={})
    left = sqlite3.connect(os.environ["GARMIN_MCP_DB"]).execute(
        "SELECT COUNT(*) FROM provider_items WHERE user_token = ?", (bart_token,)).fetchone()[0]
    check("Disconnect: deauthorized at Suunto with the client id and the person's token, then deleted with what was kept",
          r.status_code == 200 and STAND_IN.deauthorized == [("daash-suunto", access_now)]
          and store.provider_connection(bart_token, "suunto") is None and left == 0, f"{STAND_IN.deauthorized} {left}")
    STAND_IN.calls.clear()
    got = activities(bart_token)
    check("after Disconnect, get_activities is Garmin's alone and asks Suunto nothing",
          "suunto" not in got and not STAND_IN.calls and all("provider" not in a for a in got["activities"]))
    r = client.post("/app/connect/suunto/notify", content=body, headers={"X-HMAC-SHA256-Signature": sign(body)})
    check("a webhook after Disconnect keeps nothing", r.status_code == 200 and not store.provider_items(bart_token, "suunto", "workout"))

    store.save_provider_connection(bart_token, "suunto", "oauth", {"access_token": "x"}, USERNAME)
    store.save_provider_items(bart_token, "suunto", "workout", [("k1", 1, {"a": 1})])
    store.delete_user(bart_token)
    check("deleting the account deletes what Suunto sent", not store.provider_items(bart_token, "suunto", "workout"))


def unit_checks() -> None:
    saved = os.environ.pop("SUUNTO_SUBSCRIPTION_KEY")
    try:
        check("without the subscription key, Connect isn't ready", not suunto.configured())
    finally:
        os.environ["SUUNTO_SUBSCRIPTION_KEY"] = saved
    c = suunto.SuuntoConnector(server.SUUNTO, now=lambda: 0.0)
    state = parse_qs(urlparse(c.start("someone")).query)["state"][0]
    c._now = lambda: suunto.PENDING_SECONDS + 1.0
    try:
        c.finish(state, "good-code")
        check("a sign-in left too long is refused", False)
    except catalog.ConnectError as exc:
        check("a sign-in left too long is refused", "too long" in str(exc))
    check("the signature is HMAC-SHA256 of the raw body, in hex",
          c.signed(b'{"a":1}', {"X-HMAC-SHA256-Signature": sign(b'{"a":1}')})
          and not c.signed(b'{"a":2}', {"X-HMAC-SHA256-Signature": sign(b'{"a":1}')}))
    t = [0.0]
    b = suunto.AppBudget(now=lambda: t[0])
    for _ in range(suunto.MINUTE_CALLS):
        b.take()
    try:
        b.take()
        check("no more than a few calls a minute for the whole app", False)
    except suunto.RateLimited:
        check("no more than a few calls a minute for the whole app", True)
    t[0] = 61.0
    b.take()
    check("the minute frees up", True)
    counts = iter([suunto.weekly_calls() + 1])
    try:
        suunto.AppBudget(count=lambda week: next(counts)).take()
        check("the week's calls stop under Suunto's limit", False)
    except suunto.RateLimited as exc:
        check("the week's calls stop under Suunto's limit", "this week" in str(exc) and suunto.weekly_calls() < 200)
    unknown = suunto.summarise_workout({"workoutKey": "a" * 24, "activityId": 250, "startTime": 0, "totalTime": 60})
    check("an activity id Daash doesn't know is named, not guessed", unknown.get("type") == "activity_250", str(unknown))
    check("Suunto is registered read-only: activities, sleep and HRV, nothing written",
          {c.value for c in server.SUUNTO.capabilities} == {"activities", "sleep", "hrv"})
    east = {"timestamp": "2026-12-01T21:00:00+09:00",
            "entryData": {"BedtimeEnd": "2026-12-02T06:40:00+09:00", "DeepSleepDuration": 3600, "LightSleepDuration": 18000}}
    check("a night is dated by the local morning it ended on", suunto.night_of(east) == date(2026, 12, 2))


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
