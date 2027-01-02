"""The native app's API (/app/api/v1/*, native.py), against the demo Garmin account.

What is worth proving: a fresh install signs in through Daash's own OAuth and
gets tokens back on its own scheme; every route answers the shape the app
reads (mobile/src/features/*/model.ts on the native branch), built from the
same Garmin calls and engines; nothing reaches the watch except an operation
sent to /watch/ops, and the same operation sent twice writes once; Garmin
needing a new sign-in is 409 reconnect_needed; and the web app's routes still
answer as before.

    .venv/bin/python tests/native_api_test.py
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import sys
import time
import urllib.parse
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-native-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

# The demo's plan falls on fixed weekdays around today: the clock stands on
# this week's Monday morning, as app_test.py's does, so every check holds on
# any day it runs.
try:
    import time_machine
    from datetime import datetime as _datetime, timezone as _tz

    _monday = date.today() - timedelta(days=date.today().weekday())
    time_machine.travel(_datetime(_monday.year, _monday.month, _monday.day, 9, 0, tzinfo=_tz.utc), tick=True).start()
except ImportError:
    print("time-machine isn't installed, so this runs on today's date:\n"
          "    uv pip install --python .venv/bin/python time-machine")

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
os.environ["DAASH_CONFIDENCE"] = "on"
os.environ.pop("DEMO_RAN", None)
os.environ.pop("DEMO_READINESS", None)
# The coach is on for everyone signed in by default; these checks turn it on themselves (patching
# enabled_for or coach_on), so it starts off: the kill switch, with no allowlist.
os.environ["CHAT_PILOT_OPEN"] = "0"
os.environ.pop("CHAT_PILOT_USER_IDS", None)

from garmin_mcp import session as session_mod  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

DEMO = DemoGarmin()
# The password sign-in keeps the library's session; the demo's stands in for it.
from tests import fake_garmin  # noqa: E402

fake_garmin._FakeHttp.dumps = lambda self: '{"di_token": "x"}'
session_mod.build_client = lambda **_: DEMO

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import analytics, native, oauth, store  # noqa: E402
from garmin_mcp.domain import workout as workout_rules  # noqa: E402
from garmin_mcp import server as server_mod  # noqa: E402
from garmin_mcp.bounded import BoundedDict  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

SENT: list[dict] = []
analytics._post = SENT.append
analytics._fetch_flags = lambda who: {}

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


def posted(event: str) -> list[dict]:
    time.sleep(0.3)
    return [e for e in SENT if e["event"] == event]


TODAY = date.today()
MONDAY = TODAY - timedelta(days=TODAY.weekday())
EMAIL = "phone@example.test"
NATIVE = oauth.NATIVE_CALLBACK
ROUTES_GET = ("today", "plan", "plan/week?start=2027-01-04", "plan/remove", "progress", "runs", "runs/880001",
              "connections", "entitlements")
ROUTES_POST = ("plan/propose", "plan/remove", "watch/ops", "watch/synced", "onboarding/import", "onboarding/plan",
               "connections/priority", "connections/keep-apart", "connections/request")


def sign_in(client: TestClient) -> dict:
    """The app's sign-in: PKCE, /authorize to its own scheme, the Garmin password, the code, /token."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    r = client.get("/authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": oauth.APP_CLIENT_ID, "redirect_uri": NATIVE, "code_challenge": challenge,
        "code_challenge_method": "S256", "state": "s-native", "resource": "http://localhost/mcp"}), follow_redirects=False)
    flow = urllib.parse.parse_qs(urllib.parse.urlparse(r.headers.get("location", "")).query).get("flow", [""])[0]
    check("the app's sign-in starts at Daash's own page", bool(flow), f"{r.status_code} {r.text[:120]}")
    r = client.post("/connect", data={"email": EMAIL, "password": "pw", "flow": flow}, follow_redirects=False)
    back = r.headers.get("location", "")
    check("and comes straight back to the app's scheme with a code and its state, no consent page",
          r.status_code == 303 and back.startswith(NATIVE + "?code=") and "state=s-native" in back,
          f"{r.status_code} {back[:80]} {r.text[:120]}")
    code = urllib.parse.parse_qs(urllib.parse.urlparse(back).query).get("code", [""])[0]
    r = client.post("/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": NATIVE,
                                    "client_id": oauth.APP_CLIENT_ID, "code_verifier": verifier})
    tokens = r.json() if r.status_code == 200 else {}
    check("the code exchanges for an hour's access token and a refresh token",
          tokens.get("token_type") == "Bearer" and tokens.get("expires_in") == 3600 and tokens.get("refresh_token"),
          r.text[:160])
    r = client.post("/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": NATIVE,
                                    "client_id": oauth.APP_CLIENT_ID, "code_verifier": verifier})
    check("a code works once", r.status_code == 400 and r.json().get("error") == "invalid_grant", r.text[:120])
    return tokens


def shape_checks(client: TestClient, auth: dict) -> None:
    r = client.get("/app/api/v1/today", headers=auth)
    today = r.json()
    check("Today answers", r.status_code == 200, r.text[:200])
    check("Today's kicker is the date and the plan's week",
          isinstance(today.get("kicker"), list) and today["kicker"][0].endswith(f"{TODAY.day} {native.MONTHS[TODAY.month - 1]}")
          and any(k.startswith("Week ") for k in today["kicker"]), str(today.get("kicker")))
    ready = today.get("readiness") or {}
    check("readiness comes from the engine: a decision, a word, three signals",
          ready.get("decision") in ("push", "hold", "back_off") and ready.get("word")
          and [s["key"] for s in ready.get("signals") or []] == ["sleep", "hrv", "load"], json.dumps(ready)[:300])
    check("each signal carries its sheet with 14 points",
          all(len(s["sheet"]["series"]) == 14 and s["status"] in ("low", "usual", "missing") for s in ready.get("signals") or []))
    check("Garmin's own score rides along", isinstance(ready.get("garminScore"), int), str(ready.get("garminScore")))
    check("the recommendation follows the decision",
          (ready.get("recommended") or {}).get("kind") == ("easier" if ready.get("decision") == "back_off" else "as_planned"))
    session = today.get("session") or {}
    check("today's session has the id /plan and /watch/ops use, and is on the watch",
          str(session.get("id", "")).startswith("g") and (session.get("watch") or {}).get("state") == "on_watch",
          json.dumps(session)[:200])
    check("with its words, structure and legend",
          session.get("meta", "").startswith("Today · ") and session.get("structure") and session.get("legend"),
          json.dumps(session)[:300])
    # Not feeling 100% (the web app's, ported Dec 4): offered on a Garmin session today or later, with the schedule id its
    # routes take; it stands out on a back-off day only. The phone reaches the routes with its own token.
    check("today's session offers Not feeling 100%, with its schedule id",
          session.get("scheduleId") and f"g{session['scheduleId']}" == session.get("id")
          and session.get("not100") == {"prominent": ready.get("decision") == "back_off" and session.get("date") == TODAY.isoformat()},
          json.dumps({k: session.get(k) for k in ("id", "scheduleId", "not100")}))
    n = client.get(f"/app/api/not100/{session.get('date')}?from=today&schedule_id={session.get('scheduleId')}", headers=auth)
    sheet = n.json() if n.status_code == 200 else {}
    check("and the phone's token opens its choices, worded for the session's own day",
          sheet.get("title") == "Not feeling 100%?" and sheet.get("schedule_id") == session.get("scheduleId")
          and any(o.get("choice") == "skip" for o in sheet.get("options") or [])
          and any(o.get("choice") == "days_off" and len(o.get("spans") or []) == 3 for o in sheet.get("options") or []),
          n.text[:300])
    opened = posted("app_not_100_opened")
    check("counted as the web app counts it, from Today, on the native layout",
          bool(opened) and opened[-1]["properties"].get("from") == "today" and opened[-1]["properties"].get("layout") == "native",
          json.dumps(opened[-1:])[:300])
    # The same offer on the Plan session's screen (the web app's has it between Move and Ask): the plan's Garmin sessions that
    # are today's or later and not run carry it with their schedule id; never a past or recorded one, a rest day or a race.
    plan_all = client.get("/app/api/v1/plan", headers=auth).json()
    every = [s for w in plan_all.get("weeks") or [] for d in w.get("days") or [] for s in d.get("sessions") or []]
    offered = [s for s in every if s.get("not100")]
    check("the plan's upcoming Garmin sessions offer Not feeling 100%, with the schedule id its routes take",
          offered and all(s["id"] == f"g{s['scheduleId']}" and s["date"] >= TODAY.isoformat() and not s["done"]
                          and s["type"] not in ("rest", "race") and s["not100"] == {"prominent": False} for s in offered),
          json.dumps(offered[:2])[:300])
    check("and a session that is past, run, a rest day or a race never does",
          not [s for s in every if s.get("not100") and (s["date"] < TODAY.isoformat() or s["done"] or s["type"] in ("rest", "race"))]
          and any(s["done"] or s["date"] < TODAY.isoformat() for s in every), str([(s["id"], s.get("not100")) for s in every if s["done"]][:3]))
    check("Today's own session is one of them: the same schedule id on both screens",
          session.get("scheduleId") in {s.get("scheduleId") for s in offered}, str(session.get("scheduleId")))
    week = today.get("week") or {}
    check("the week is Monday to Sunday", [d["date"] for d in week.get("days") or []] ==
          [(MONDAY + timedelta(days=i)).isoformat() for i in range(7)])
    check("today is marked once", sum(1 for d in week.get("days") or [] if d["today"]) == 1)
    check("options are the three fixed rows", [o["kind"] for o in today.get("options") or []] == ["as_planned", "swap", "rest"])
    check("no Coach line without the Coach", "coachLine" not in ready)
    coach = client.get("/app/api/v1/today?coach=1", headers=auth).json()
    # Read again, so both have the whole of Garmin's plan (its later weeks are read a few workouts a call).
    today = client.get("/app/api/v1/today", headers=auth).json()
    check("every number is the same with the Coach on", coach == today,
          str({k: ({x: (v.get(x), today[k].get(x)) for x in v if v.get(x) != today[k].get(x)} if isinstance(v, dict) else v)
               for k, v in coach.items() if v != today.get(k)})[:400])

    r = client.get("/app/api/v1/plan", headers=auth)
    plan = r.json()
    check("Plan answers", r.status_code == 200, r.text[:200])
    conf = client.get("/app/api/v1/confidence", headers=auth)
    body = conf.json()
    check("goal confidence answers without a model, and says it is not a chance",
          conf.status_code == 200 and body.get("state") in ("ok", "insufficient", "no_goal")
          and "not a chance" in str(body.get("honest") or ""), conf.text[:240])
    check("the web app reads the same confidence answer",
          client.get("/app/api/confidence", headers=auth).json().get("state") == body.get("state"))
    before = body.get("race") or {}
    seen = posted("confidence_assessed")
    from garmin_mcp import goal_confidence
    allowed = {k: v for k, v in goal_confidence.EVENT_WORDS.items()}
    said = {k: v for k, v in (seen[-1]["properties"] if seen else {}).items() if k in allowed}
    extra = {k for k in (seen[-1]["properties"] if seen else {}) if k not in allowed and not k.startswith("$")}
    check("one coarse event a view, each word from its list", len(seen) == 2 and set(said) == set(allowed)
          and all(v in allowed[k] for k, v in said.items()) and "account" not in extra, f"{len(seen)} {said} {extra}")
    client.get("/app/api/confidence", headers={**auth, "x-daash-ahead": "1"})
    check("a screen fetched ahead isn't a view", len(posted("confidence_assessed")) == 2)
    if before:
        put = lambda t, base="/app/api/v1/": client.post(base + "confidence/target", headers=auth, json={"target": t})  # noqa: E731
        r = put("sub 3:05")
        check("a target set on the screen comes back in the answer", r.status_code == 200 and r.json()["race"]["target_seconds"] == 11100, r.text[:300])
        check("and the web app reads it", client.get("/app/api/confidence", headers=auth).json()["race"]["target_seconds"] == 11100)
        r = put("finish", "/app/api/")
        check("just finishing is kept as that", r.status_code == 200 and r.json()["goal"]["status"] == "finish_only", r.text[:300])
        for bad in ("soon", "0:20"):
            r = put(bad)
            check(f"{bad!r} is refused with what to write", r.status_code == 400 and len(r.json().get("error", "")) > 20, r.text[:200])
        check("a target that isn't text is refused", put(5).status_code == 400)
        now = client.get("/app/api/v1/confidence", headers=auth).json()
        if now.get("feel"):
            events = len(posted("confidence_assessed"))
            say = lambda body, base="/app/api/v1/": client.post(base + "confidence/feel", headers=auth, json=body)  # noqa: E731
            r = say({"answer": "too_slow", "why": "Windy long run"})
            check("whether it feels right is kept", r.status_code == 200 and r.json()["feel"]["said"] == "too_slow", r.text[:300])
            check("and the web app shows it", client.get("/app/api/confidence", headers={**auth, "x-daash-ahead": "1"}).json()["feel"]["why"] == "Windy long run")
            check("an answer it doesn't know is refused, on both", say({"answer": "meh"}).status_code == 400 and say({"answer": 3}, "/app/api/").status_code == 400)
            check("without signing in there's no answer to keep", client.post("/app/api/v1/confidence/feel", json={"answer": "too_slow"}).status_code == 401)
            check("and analytics hears nothing of it", len(posted("confidence_assessed")) == events)
        else:
            check("the test runner has an estimate to ask about", False, str(now)[:300])
        check("clearing it leaves the plan's own", put("").json()["race"]["target_seconds"] == before.get("target_seconds"))
    check("five weeks around this one, Monday first", [w["start"] for w in plan.get("weeks") or []] ==
          [(MONDAY + timedelta(weeks=i)).isoformat() for i in range(-1, 4)] and plan.get("currentWeek") == MONDAY.isoformat())
    check("every week has its seven days", all(len(w["days"]) == 7 for w in plan.get("weeks") or []))
    sessions = [s for w in plan.get("weeks") or [] for d in w["days"] for s in d["sessions"]]
    ids = [s["id"] for s in sessions]
    check("every session has its own id", len(ids) == len(set(ids)))
    check("Today's session is the same one on Plan", session.get("id") in ids)
    detailed = [s for s in sessions if s.get("detail")]
    check("upcoming sessions open with their steps", bool(detailed) and all(
        st["kind"] in ("warmup", "work", "recovery", "cooldown", "rest", "repeat") for s in detailed for st in s["detail"]["steps"]),
        json.dumps(detailed[:1])[:300])
    aims = [(s["type"], s["title"], (s["detail"].get("purpose") or {}).get("kind")) for s in detailed]
    # "3 x 3 km" doesn't say threshold, sub-threshold or race pace, so it gets none rather than a guess.
    check("every run still to come whose title says what it is has a purpose; strength and '3 x 3 km' don't",
          any(k for _, _, k in aims) and all(bool(k) == (ty not in ("strength", "other", "rest") and not title[:1].isdigit())
                                             for ty, title, k in aims), str(aims))
    check("each says the word it's counted as, none where it shows nothing; strength has neither", all(
        s["detail"].get("purposeLabel") == (None if s["type"] in ("strength", "other", "rest") else (s["detail"].get("purpose") or {}).get("kind", "none"))
        for s in detailed), str([(s["title"], s["detail"].get("purposeLabel")) for s in detailed]))
    paced = [st for s in detailed for item in s["detail"]["steps"]
             for st in (item["steps"] if item["kind"] == "repeat" else [item]) if st["target"]["kind"] == "pace"]
    check("without a plan basis, Easier/Harder isn't offered on any session",
          plan.get("basis") is None and all(s["detail"]["adjustable"] is False for s in detailed))
    check("pace targets are seconds per km, fast first", bool(paced) and all(
        st["target"]["range"][0] <= st["target"]["range"][1] for st in paced))
    check("done sessions don't claim a watch state", all(s["watch"] is None for s in sessions if s["done"]))
    # 4 Dec: a done row opens Run detail by the recorded activity's id (runId), never by the plan's session id.
    done = [s for s in sessions if s["done"] and s["type"] != "rest"]
    run_ids = {x["id"] for x in client.get("/app/api/v1/runs", headers=auth).json()}
    check("done sessions name the run recorded for them, an id the run screen opens",
          bool(done) and all(str(s.get("runId") or "").isdigit() for s in done) and any(s["runId"] in run_ids for s in done),
          json.dumps([(s["id"], s.get("runId")) for s in done])[:300])
    check("sessions still to run name no run", all("runId" not in s for s in sessions if s["date"] >= TODAY.isoformat() and not s["done"]))
    check("rest days are sessions of type rest", any(s["type"] == "rest" for s in sessions))
    loads = (plan.get("trends") or {}).get("load") or {}
    long_run = plan.get("longRun")
    check("the plan names its longest long run, its week and day (Progress's longest-run tile)",
          isinstance(long_run, dict) and long_run["km"] > 0 and 1 <= long_run["week"] <= plan["plan"]["weeks"]
          and long_run["date"] >= plan["plan"]["start"], json.dumps(long_run))
    check("the load chart comes from the engine", len(loads.get("weeks") or []) == 10
          and {w["state"] for w in loads["weeks"]} == {"done", "current", "planned"}, json.dumps(loads)[:200])
    check("the prediction trend isn't built yet, for anyone", (plan.get("trends") or {}).get("trend") is None)
    check("the block runs to the goal race", (plan.get("block") or {}).get("totalWeeks") and plan["block"].get("phases"),
          json.dumps(plan.get("block"))[:200])
    check("the prediction is Garmin's", ((plan.get("trends") or {}).get("prediction") or {}).get("basis") == "Garmin's race prediction",
          json.dumps((plan.get("trends") or {}).get("prediction")))


def kst_checks(client: TestClient) -> None:
    """The person's own day, not the server's (Dec 4): a runner in Seoul at 07:00 Wednesday is on the server's Tuesday
    22:00 UTC. Today, the plan's offer and the Not feeling 100% routes read the phone's date (X-Daash-Today, within a day of
    the server's UTC date), else its zone (X-Daash-Timezone), else the stored zone, else the server's day as before."""
    from datetime import datetime as _dt, timezone as _utc
    from zoneinfo import ZoneInfo

    tue, wed = MONDAY + timedelta(days=1), MONDAY + timedelta(days=2)
    with time_machine.travel(_dt(tue.year, tue.month, tue.day, 22, 0, tzinfo=_utc.utc), tick=True):
        tokens = sign_in(client)
        auth = {"Authorization": f"Bearer {tokens.get('access_token', '')}", "X-Daash-Layout": "native", "X-Daash-Fresh": "1"}
        real_zone = server_mod._phone_zone

        def read(extra: dict | None = None, stored: str | None = None) -> tuple[dict, list[dict]]:
            server_mod._phone_zone = lambda who: ZoneInfo(stored) if stored else None
            server_mod._ZONES.clear()
            try:
                head = {**auth, **(extra or {})}
                today = client.get("/app/api/v1/today", headers=head).json()
                plan = client.get("/app/api/v1/plan", headers=head).json()
                every = [x for w in plan.get("weeks") or [] for d in w.get("days") or [] for x in d.get("sessions") or []]
                return today, every
            finally:
                server_mod._phone_zone = real_zone
                server_mod._ZONES.clear()

        def sheet(day: date, extra: dict | None = None, stored: str | None = None, sid: Any = None):
            server_mod._phone_zone = lambda who: ZoneInfo(stored) if stored else None
            server_mod._ZONES.clear()
            try:
                return client.get(f"/app/api/not100/{day.isoformat()}?from=session&schedule_id={sid}", headers={**auth, **(extra or {})})
            finally:
                server_mod._phone_zone = real_zone
                server_mod._ZONES.clear()

        base, every_base = read()
        tue_id = next((x.get("scheduleId") for x in every_base if x["date"] == tue.isoformat() and x.get("scheduleId")), None)
        wed_id = next((x.get("scheduleId") for x in every_base if x["date"] == wed.isoformat() and x.get("scheduleId")), None)
        check("with nothing known the server's day stands: Tuesday's session is today's, as before",
              (base.get("session") or {}).get("date") == tue.isoformat() and tue_id and wed_id, str((base.get("session") or {}).get("date")))
        phone = {"X-Daash-Today": wed.isoformat()}
        seoul = {"X-Daash-Timezone": "Asia/Seoul"}
        cases = (("with the phone's date", read(phone)), ("with only the phone's zone", read(seoul)),
                 ("with only the stored zone", read(stored="Asia/Seoul")),
                 ("with the date and the zone together", read({**phone, **seoul})))
        for why, (today, every) in cases:
            sess = today.get("session") or {}
            offered_days = {x["date"] for x in every if x.get("not100")}
            check(f"a Seoul runner at 07:00 Wednesday: {why}, Today's session is Wednesday's and worded as today",
                  sess.get("date") == wed.isoformat() and sess.get("meta", "").startswith("Today · ")
                  and today["kicker"][0].endswith(f"{wed.day} {native.MONTHS[wed.month - 1]}"),
                  json.dumps({"date": sess.get("date"), "meta": sess.get("meta"), "kicker": today.get("kicker")}))
            check(f"and the plan offers Not feeling 100% from Wednesday, not on Tuesday, which has passed ({why})",
                  wed.isoformat() in offered_days and tue.isoformat() not in offered_days, str(sorted(offered_days)[:3]))
        check("with no date, the server's Tuesday is today and the wording says so",
              (base.get("session") or {}).get("meta", "").startswith("Today · ")
              and base["kicker"][0].endswith(f"{tue.day} {native.MONTHS[tue.month - 1]}"))
        # The past-session rule and the wording read the phone's date too.
        for why, extra, stored in (("the phone's date", phone, None), ("the phone's zone", seoul, None), ("the stored zone", None, "Asia/Seoul")):
            r = sheet(tue, extra, stored, tue_id)
            check(f"Tuesday has passed for the Seoul runner ({why}): its sheet is refused", r.status_code == 409
                  and "passed" in (r.json().get("error") or ""), r.text[:160])
            r = sheet(wed, extra, stored, wed_id)
            said = " ".join(o.get("said", "") for o in (r.json().get("options") if r.status_code == 200 else None) or [])
            check(f"and Wednesday's is worded as today ({why})", r.status_code == 200 and "Today's" in said,
                  r.text[:200])
        r = sheet(tue, None, None, tue_id)
        check("with no information Tuesday is still open, as before", r.status_code == 200, r.text[:160])
        r = sheet(wed, None, None, wed_id)
        said = " ".join(o.get("said", "") for o in r.json().get("options") or []) if r.status_code == 200 else ""
        check("and Wednesday is not today: it is named by its day", r.status_code == 200 and "Wednesday's" in said
              and "Today" not in said, said[:200])
        server_mod._phone_zone = lambda who: None
        r = client.post(f"/app/api/not100/{tue.isoformat()}", json={"choice": "skip", "schedule_id": tue_id}, headers={**auth, **phone})
        server_mod._phone_zone = real_zone
        check("and applying a choice to a day that has passed is refused on the phone's date, nothing changed",
              r.status_code == 409 and "passed" in (r.json().get("error") or ""), r.text[:160])
        # Not to be trusted: a date more than a day from the server's, and rubbish, are ignored.
        for why, extra in (("a date three days off", {"X-Daash-Today": (tue + timedelta(days=3)).isoformat()}),
                           ("a date two days behind", {"X-Daash-Today": (tue - timedelta(days=2)).isoformat()}),
                           ("not a date", {"X-Daash-Today": "tomorrow"}), ("a date with trailing text", {"X-Daash-Today": "2026-12-03; drop"}),
                           ("a zone that doesn't exist", {"X-Daash-Timezone": "Mars/Olympus"}),
                           ("a long string for a zone", {"X-Daash-Timezone": "A" * 500}),
                           ("rubbish in both", {"X-Daash-Today": "\u0000", "X-Daash-Timezone": "../../etc/passwd"})):
            today, every = read(extra)
            check(f"{why} is ignored: the server's day stands", (today.get("session") or {}).get("date") == tue.isoformat(),
                  str((today.get("session") or {}).get("date")))
        # A far date does not beat a good zone: the next in the order answers.
        today, _ = read({"X-Daash-Today": (tue + timedelta(days=5)).isoformat(), **seoul})
        check("a date too far off falls through to the zone", (today.get("session") or {}).get("date") == wed.isoformat())
        # The date wins over the zone when both are good.
        today, _ = read({"X-Daash-Today": tue.isoformat(), **seoul})
        check("a good date wins over the zone", (today.get("session") or {}).get("date") == tue.isoformat())
    leaked = json.dumps(SENT)
    check("neither header is counted or logged with the events", "Asia/Seoul" not in leaked and "X-Daash" not in leaked)


def propose_checks(client: TestClient, auth: dict) -> dict:
    out = {}
    for kind in ("easier", "rest", "swap"):
        r = client.post("/app/api/v1/plan/propose", headers=auth, json={"kind": kind})
        out[kind] = r.json()
        check(f"{kind} answers a proposal", r.status_code == 200 and out[kind].get("source") == kind
              and isinstance(out[kind].get("ops"), list) and out[kind].get("rule"), r.text[:200])
    rest = out["rest"]
    check("rest takes today's session off, by its plan id",
          [(o["kind"], o["date"]) for o in rest["ops"]][:1] == [("remove", TODAY.isoformat())]
          and rest["ops"][0]["sessionId"].startswith("g"), json.dumps(rest["ops"])[:200])
    r = client.post("/app/api/v1/plan/propose", headers=auth, json={"kind": "life", "reason": "unwell",
                                                                    "since": TODAY.isoformat()})
    check("Life happened answers, with its disclaimer", r.status_code == 200 and r.json().get("disclaimer"), r.text[:200])
    r = client.post("/app/api/v1/plan/propose", headers=auth, json={"kind": "life", "reason": "race_moved",
                                                                    "since": TODAY.isoformat()})
    moved = r.json()
    check("Race moved without a new date (as the app sends it) answers that nothing needs to change",
          r.status_code == 200 and moved.get("title") == "Nothing needs to change" and not moved.get("ops"), r.text[:200])
    r = client.post("/app/api/v1/plan/propose", headers=auth, json={"kind": "life", "reason": "race_moved",
                                                                    "since": TODAY.isoformat(), "new_race": "soon"})
    check("a new race date that isn't a date is refused in words", r.status_code == 400 and r.json().get("error"), r.text[:120])
    for bad, why in (({"kind": "life", "reason": "bored"}, "an unknown reason"),
                     ({"kind": "life", "reason": "busy", "since": "2001-01-01"}, "a start long ago"),
                     ({"kind": "nope"}, "an unknown kind"), ({"kind": "trim", "week": "x"}, "a week that isn't one")):
        r = client.post("/app/api/v1/plan/propose", headers=auth, json=bad)
        check(f"{why} is refused in words", r.status_code == 400 and r.json().get("error"), r.text[:120])
    mine = next(iter(native._PROPOSALS.values()), None)
    check("proposals are kept in a bounded cache, a few for each person", isinstance(native._PROPOSALS, BoundedDict)
          and native._PROPOSALS.limit * native.PROPOSALS_EACH <= 5000 and isinstance(mine, BoundedDict)
          and mine.limit == native.PROPOSALS_EACH and len(mine) >= 3)
    # Someone else proposing over and over pushes out only their own proposals, never this person's.
    person = next(iter(native._PROPOSALS))
    kept = dict(native._PROPOSALS[person])
    stub = type("P", (), {"by_id": lambda self, sid: None})()
    for i in range(native._PROPOSALS.limit * native.PROPOSALS_EACH + 50):
        native._keep("someone-else", f"easier-{i}", {"ops": []}, stub)
    check("one busy account can't push out other people's proposals",
          all(native._issued(person, pid) for pid in kept)
          and len(native._PROPOSALS["someone-else"]) == native.PROPOSALS_EACH
          and native._issued("someone-else", "easier-0") is None, str(len(native._PROPOSALS)))
    native._PROPOSALS.pop("someone-else", None)
    return out


def hosted_session_forget(auth: dict) -> None:
    from garmin_mcp import garmin_cache
    garmin_cache.forget(store.load_oauth_token(auth["Authorization"][7:], "access")["subject"])
    for held in list(hosted._SESSIONS.values()):
        held.forget()


def move_checks(client: TestClient, auth: dict) -> None:
    """A move is a remove on the old day, then an add on the new one. Garmin gives the moved session a new
    schedule id, so the app's old id and a remove that never got through must not leave it on two days (Dec 15)."""
    d1, d2 = ((TODAY + timedelta(days=n)).isoformat() for n in (2, 3))
    first = DEMO.schedule_workout(555001, d1)["workoutScheduleId"]
    sid = f"g{first}"
    hosted_session_forget(auth)

    def on_calendar() -> list[tuple[str, int]]:
        return sorted((s["date"], s["id"]) for s in DEMO.scheduled if s["workoutId"] == 555001 and s["date"] in (d1, d2))

    plan = client.get("/app/api/v1/plan", headers=auth).json()
    ids = [s["id"] for w in plan["weeks"] for d in w["days"] for s in d["sessions"]]
    check("move: the session to move is on the plan under its Garmin id", sid in ids, str(ids)[:200])

    # The move's remove never reached Garmin (it failed, or an older app sent the add anyway): the add moves it whole.
    r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": f"move:{sid}:{d2}@9:1", "kind": "add",
                                                                 "session_id": sid, "date": d2})
    now = on_calendar()
    check("move: an add with the session still on its old day takes the old one off, so it's on one day",
          r.status_code == 200 and [d for d, _ in now] == [d2] and first in DEMO.unscheduled, f"{r.text[:120]} {now}")
    moved_to = now[0][1] if now else None

    # That move's own remove, tried again late: its old day is empty now, and the moved session stays.
    r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": f"move:{sid}:{d2}@9:0", "kind": "remove",
                                                                 "session_id": sid, "date": d1})
    check("move: a late retry of the first move's remove leaves the moved session alone",
          r.status_code == 200 and on_calendar() == now, f"{r.text[:120]} {on_calendar()}")

    # Moved back by the id the app still knows it by (before it read the plan again, or Undo): the new one comes off.
    r1 = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": f"move:{sid}:{d1}@10:0", "kind": "remove",
                                                                  "session_id": sid, "date": d2})
    r2 = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": f"move:{sid}:{d1}@10:1", "kind": "add",
                                                                  "session_id": sid, "date": d1})
    back = on_calendar()
    check("move: moving it back by its old id takes the moved one off and puts it on the old day, once",
          r1.status_code == 200 and r2.status_code == 200 and [d for d, _ in back] == [d1] and moved_to in DEMO.unscheduled,
          f"{r1.text[:80]} {r2.text[:80]} {back}")

    # And again with the remove lost: still only ever on one day.
    r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": f"move:{sid}:{d2}@11:1", "kind": "add",
                                                                 "session_id": sid, "date": d2})
    check("move: a second move whose remove was lost still leaves it on one day",
          r.status_code == 200 and [d for d, _ in on_calendar()] == [d2], f"{r.text[:120]} {on_calendar()}")
    for _, s in on_calendar():
        DEMO.unschedule_workout(s)
    hosted_session_forget(auth)


def watch_checks(client: TestClient, auth: dict, rest: dict) -> None:
    op = rest["ops"][0]
    schedule_id = int(op["sessionId"][1:])
    before = list(DEMO.unscheduled)
    calls = {"n": 0}
    real = DEMO.unschedule_workout

    def counted(sid):
        calls["n"] += 1
        return real(sid)

    DEMO.unschedule_workout = counted
    body = {"id": f"{rest['id']}@1:0", "kind": "remove", "session_id": op["sessionId"], "date": op["date"]}
    r = client.post("/app/api/v1/watch/ops", headers=auth, json=body)
    check("a confirmed remove takes the session off Garmin", r.status_code == 200 and r.json() == {"synced": False}
          and schedule_id in DEMO.unscheduled[len(before):], f"{r.status_code} {r.text[:120]}")
    r = client.post("/app/api/v1/watch/ops", headers=auth, json=body)
    check("the same operation again answers the same and writes nothing", r.status_code == 200 and calls["n"] == 1,
          f"{r.text[:80]} calls={calls['n']}")
    DEMO.unschedule_workout = real
    plan = client.get("/app/api/v1/plan", headers=auth).json()
    check("Plan no longer shows it", op["sessionId"] not in [s["id"] for w in plan["weeks"] for d in w["days"] for s in d["sessions"]])
    # Moved, not dropped: the same session put on tomorrow, from the workout it had.
    tomorrow = (TODAY + timedelta(days=1)).isoformat()
    scheduled_before = len(DEMO.scheduled)
    r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": f"{rest['id']}@1:1", "kind": "add",
                                                                 "session_id": op["sessionId"], "date": tomorrow})
    check("an add without a workout schedules the session's own workout again",
          r.status_code == 200 and len(DEMO.scheduled) == scheduled_before + 1 and DEMO.scheduled[-1]["date"] == tomorrow,
          r.text[:120])

    # A replace has to be one the server proposed in the last hour.
    r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": "made-up@1:0", "kind": "replace",
                                                                 "session_id": "g777777", "date": TODAY.isoformat()})
    check("a replace nobody was shown is refused, said plainly", r.status_code == 200
          and r.json().get("refused") == native.EXPIRED, r.text[:120])
    for bad, why in (({"id": "x", "kind": "explode", "session_id": "g1", "date": TODAY.isoformat()}, "an unknown kind"),
                     ({"id": "x y", "kind": "add", "session_id": "g1", "date": TODAY.isoformat()}, "a malformed id"),
                     ({"id": "x2", "kind": "add", "session_id": "g1", "date": "soon"}, "no date"),
                     ({"id": "x3", "kind": "add", "session_id": "b1", "date": TODAY.isoformat(),
                       "workout": {"schema": "other", "steps": []}}, "a workout that isn't daash.workout.v1")):
        r = client.post("/app/api/v1/watch/ops", headers=auth, json=bad)
        check(f"{why} is refused before anything is written", r.status_code == 400 and r.json().get("error"), r.text[:120])

    # Garmin failing for a moment is worth retrying, and the retry writes once.
    real_upload, tries = DEMO.upload_workout, {"n": 0}

    def flaky(payload):
        tries["n"] += 1
        if tries["n"] == 1:
            raise ConnectionError("Garmin timed out")
        return real_upload(payload)

    DEMO.upload_workout = flaky
    workout = {"schema": "daash.workout.v1", "name": "Easy 5 km", "sport": "running",
               "steps": [{"type": "interval", "distance_meters": 5000, "open": True}]}
    body = {"id": "builder-1@1:0", "kind": "add", "session_id": "b-new", "date": tomorrow, "workout": workout}
    r = client.post("/app/api/v1/watch/ops", headers=auth, json=body)
    check("a Garmin hiccup is a retryable 502 the queue backs off on", r.status_code == 502 and r.json().get("watch_failed"),
          f"{r.status_code} {r.text[:120]}")
    made_before = len(DEMO.uploaded)
    r = client.post("/app/api/v1/watch/ops", headers=auth, json=body)
    r2 = client.post("/app/api/v1/watch/ops", headers=auth, json=body)
    check("the retry goes through, once", r.status_code == 200 and r2.status_code == 200 and len(DEMO.uploaded) == made_before + 1,
          f"{r.text[:80]} {len(DEMO.uploaded) - made_before}")
    DEMO.upload_workout = real_upload

    # Synced: once the watch's last sync is after Garmin took it.
    r = client.post("/app/api/v1/watch/synced", headers=auth, json={"ids": ["builder-1@1:0", "never-sent"]})
    check("not synced while the watch last synced before it", r.status_code == 200 and r.json() == {"synced": []}, r.text[:120])
    for key in list(native._SYNCED):
        native._SYNCED[key] = (time.time(), {**native._SYNCED[key][1],
                                             "lastUsedDeviceUploadTime": int((time.time() + 60) * 1000)})
    r = client.post("/app/api/v1/watch/synced", headers=auth, json={"ids": ["builder-1@1:0", "never-sent"]})
    check("synced once the watch has synced since; unknown ids left out", r.json() == {"synced": ["builder-1@1:0"]}, r.text[:120])

    # A replace the server proposed: the easier version goes on, the old one comes off, in the plan's name.
    shown = client.post("/app/api/v1/plan/propose", headers=auth, json={"kind": "life", "reason": "unwell",
                                                                        "since": TODAY.isoformat()}).json()
    line = next((o for o in shown.get("ops") or [] if o["kind"] == "replace" and (o["after"] or {}).get("distanceKm")), None)
    check("the proposal has a session to make easier", line is not None, json.dumps(shown.get("ops"))[:300])
    if line:
        old = int(line["sessionId"][1:])
        uploads = len(DEMO.uploaded)
        r = client.post("/app/api/v1/watch/ops", headers=auth, json={
            "id": f"{shown['id']}@1:0", "kind": "replace", "session_id": line["sessionId"], "date": line["date"]})
        made = DEMO.uploaded[max(DEMO.uploaded)] if len(DEMO.uploaded) > uploads else {}
        check("a confirmed replace puts the new version on and takes the old one off",
              r.status_code == 200 and len(DEMO.uploaded) == uploads + 1 and old in DEMO.unscheduled
              and DEMO.scheduled[-1]["date"] == line["date"], f"{r.status_code} {r.text[:120]}")
        check("named as proposed, keeping the plan's tag", made.get("workoutName", "").startswith(line["after"]["title"])
              and made.get("workoutName", "").endswith("HM"), str(made.get("workoutName")))
        r = client.post("/app/api/v1/watch/ops", headers=auth, json={
            "id": f"{shown['id']}@1:5", "kind": "replace", "session_id": "g424242", "date": line["date"]})
        check("a session the proposal didn't name is refused", r.json().get("refused") == native.EXPIRED, r.text[:120])
    replace_retry_checks(client, auth)


def _replace_line(client: TestClient, auth: dict) -> tuple[dict, dict | None]:
    shown = client.post("/app/api/v1/plan/propose", headers=auth, json={"kind": "life", "reason": "unwell",
                                                                        "since": TODAY.isoformat()}).json()
    line = next((o for o in shown.get("ops") or [] if o["kind"] == "replace" and (o["after"] or {}).get("distanceKm")), None)
    return shown, line


def replace_retry_checks(client: TestClient, auth: dict) -> None:
    """A replace is two writes: each is kept as it lands, so a retry carries on rather than starting again."""
    # The old one won't come off the first time (Garmin times out): the retry takes it off and makes nothing new.
    shown, line = _replace_line(client, auth)
    check("a fresh proposal has a session to replace", line is not None, json.dumps(shown.get("ops"))[:200])
    if not line:
        return
    real, tries = DEMO.unschedule_workout, {"n": 0}

    def flaky(sid):
        tries["n"] += 1
        if tries["n"] == 1:
            raise ConnectionError("Garmin timed out")
        return real(sid)

    DEMO.unschedule_workout = flaky
    old = int(line["sessionId"][1:])
    uploads = len(DEMO.uploaded)
    body = {"id": f"{shown['id']}@1:0", "kind": "replace", "session_id": line["sessionId"], "date": line["date"]}
    try:
        r = client.post("/app/api/v1/watch/ops", headers=auth, json=body)
        check("the old session not coming off is a retryable 502", r.status_code == 502 and r.json().get("watch_failed"),
              f"{r.status_code} {r.text[:120]}")
        r = client.post("/app/api/v1/watch/ops", headers=auth, json=body)
        on_day = [s for s in DEMO.scheduled if s["date"] == line["date"]]
        check("the retry takes the old one off and makes no second workout",
              r.status_code == 200 and len(DEMO.uploaded) == uploads + 1 and old not in [s["id"] for s in on_day]
              and sum(1 for s in on_day if s["title"].startswith(line["after"]["title"])) == 1,
              f"{r.text[:80]} uploads={len(DEMO.uploaded) - uploads} day={[(s['id'], s['title']) for s in on_day]}")
    finally:
        DEMO.unschedule_workout = real

    # Garmin won't take the old one off at all: the new one comes back off, so the day is as it was.
    shown, line = _replace_line(client, auth)
    if not line:
        check("a third proposal has a session to replace", False, json.dumps(shown.get("ops"))[:200])
        return
    old = int(line["sessionId"][1:])
    real_tool, said_no = server_mod.unschedule_workout, {"n": 0}

    async def locked(*a, **k):
        if int(k.get("schedule_id") or 0) == old:
            said_no["n"] += 1
            return {"error": "That calendar entry can't be changed."}
        return await real_tool(*a, **k)

    server_mod.unschedule_workout = locked
    uploads = len(DEMO.uploaded)
    before = sorted((s["id"], s["title"]) for s in DEMO.scheduled if s["date"] == line["date"])
    body = {"id": f"{shown['id']}@1:0", "kind": "replace", "session_id": line["sessionId"], "date": line["date"]}
    try:
        r = client.post("/app/api/v1/watch/ops", headers=auth, json=body)
        after = sorted((s["id"], s["title"]) for s in DEMO.scheduled if s["date"] == line["date"])
        check("a replace Garmin refuses leaves the day as it was, said plainly",
              r.status_code == 200 and "nothing changed" in str(r.json().get("refused")) and after == before,
              f"{r.status_code} {r.text[:160]} before={before} after={after}")
        r2 = client.post("/app/api/v1/watch/ops", headers=auth, json=body)
        check("and sent again it answers the same, writing nothing more",
              r2.json() == r.json() and len(DEMO.uploaded) == uploads + 1 and said_no["n"] == 1,
              f"{r2.text[:80]} uploads={len(DEMO.uploaded) - uploads} tries={said_no['n']}")
    finally:
        server_mod.unschedule_workout = real_tool


def onboarding_checks(client: TestClient, auth: dict) -> None:
    r = client.post("/app/api/v1/onboarding/import", headers=auth, json={})
    found = r.json()
    check("the import reads the last 12 weeks of runs", r.status_code == 200 and found.get("source") == "import"
          and found.get("runs", 0) > 0 and [x["key"] for x in found.get("rows") or []] == ["race", "easy", "threshold", "week"],
          r.text[:200])
    goal = {"kind": "race", "name": "Spring half", "date": (TODAY + timedelta(weeks=20)).isoformat(), "km": 21.1,
            "target": "1:45:00"}
    for bad, why in (({"answers": {**found["answers"], "days": 9}, "basis": found["basis"], "goal": goal}, "nine days a week"),
                     ({"answers": found["answers"], "basis": found["basis"], "goal": {**goal, "date": TODAY.isoformat()}},
                      "a race today"),
                     ({"answers": found["answers"], "basis": found["basis"],
                       "goal": {**goal, "date": (TODAY + timedelta(weeks=60)).isoformat()}}, "a race over a year off"),
                     ({"answers": found["answers"]}, "no basis")):
        r = client.post("/app/api/v1/onboarding/plan", headers=auth, json=bad)
        check(f"{why} is refused in words", r.status_code == 400 and r.json().get("error"), r.text[:120])
    # Plans run to 26 weeks; a race is accepted up to 30 weeks out, and a plan for one past 26 starts 26 weeks before it.
    far = {**goal, "date": (TODAY + timedelta(weeks=25)).isoformat(), "km": 42.195, "target": None}
    r = client.post("/app/api/v1/onboarding/plan", headers=auth, json={"answers": found["answers"], "basis": found["basis"], "goal": far})
    long = r.json()
    check("a race 25 weeks off is a 26-week plan from this week, with nothing to explain",
          r.status_code == 200 and long["plan"]["weeks"] == 26 and long["plan"]["start"] == MONDAY.isoformat()
          and long["plan"]["raceWeek"] == 26 and long["phases"][-1]["label"] == "Taper" and sum(p["weeks"] for p in long["phases"]) == 26
          and "startsNote" not in long, r.text[:200])
    for weeks in (27, 30):
        far = {**goal, "date": (TODAY + timedelta(weeks=weeks)).isoformat(), "km": 42.195, "target": None}
        r = client.post("/app/api/v1/onboarding/plan", headers=auth, json={"answers": found["answers"], "basis": found["basis"], "goal": far})
        long = r.json()
        starts = MONDAY + timedelta(weeks=weeks - 25)
        check(f"a race {weeks} weeks off is accepted: the plan starts 26 weeks before it, and the reveal says so",
              r.status_code == 200 and long["plan"]["weeks"] == 26 and long["plan"]["start"] == starts.isoformat()
              and long["plan"]["raceWeek"] == 26
              and long["startsNote"] == f"Your plan starts Mon {starts.day} {native.MONTHS[starts.month - 1]}, 26 weeks before the race.",
              r.text[:300])
    r = client.post("/app/api/v1/onboarding/plan", headers=auth, json={
        "answers": found["answers"], "basis": found["basis"], "goal": {**far, "date": (TODAY + timedelta(weeks=31)).isoformat()}})
    check("a race 31 weeks off is refused, in the same words as before",
          r.status_code == 400 and r.json()["error"] == "Choose a race in the next 30 weeks.", r.text[:120])
    saturday = (TODAY + timedelta(weeks=12, days=5)).isoformat()
    for text, why in (("20270424", "compact"), ("2027-W16-6", "week-number"), ("2027-04-24T23:00:00.000Z", "UTC timestamp"),
                      ("2027-04-23T23:00:00.000Z", "a BST midnight in UTC"), ("2027-04-23T12:00:00.000Z", "an Auckland midnight in UTC"),
                      ("2027-04-24 ", "padded"), ("24/04/2027", "day first"), (20270424, "a number")):
        r = client.post("/app/api/v1/onboarding/plan", headers=auth, json={
            "answers": found["answers"], "basis": found["basis"], "goal": {**goal, "date": text}})
        check(f"a race date written {why} ({text!r}) is refused, never read as a day",
              r.status_code == 400 and r.json()["error"] == "Choose the race's date.", r.text[:120])
    r = client.post("/app/api/v1/onboarding/plan", headers=auth, json={
        "answers": found["answers"], "basis": {**found["basis"], "raceDate": "20270424"}, "goal": {**goal, "date": saturday}})
    check("the confirmed race's date is read the same strict way", r.status_code == 400
          and r.json()["error"] == "The race date isn't a date.", r.text[:120])
    r = client.post("/app/api/v1/onboarding/plan", headers=auth, json={
        "answers": found["answers"], "basis": {**found["basis"], "raceDate": "2027-04-24"}, "goal": {**goal, "date": saturday}})
    check("and kept as the calendar day it is",
          r.status_code == 200 and (store.native_plan(native_person()) or {}).get("basis", {}).get("raceDate") == "2027-04-24"
          and (store.native_plan(native_person()) or {}).get("goal", {}).get("date") == saturday, r.text[:120])
    r = client.post("/app/api/v1/plan/propose", headers=auth, json={"kind": "life", "reason": "race_moved", "since": TODAY.isoformat(),
                                                                   "new_race": "20270424"})
    check("a race that moved to a date written any other way than YYYY-MM-DD is refused too",
          r.status_code == 400 and r.json()["error"] == "That race date isn't a date.", r.text[:120])
    uploads = len(DEMO.uploaded)
    r = client.post("/app/api/v1/onboarding/plan", headers=auth,
                    json={"answers": found["answers"], "basis": found["basis"], "goal": goal, "coach": False})
    reveal = r.json()
    check("the plan is the reveal: phases, start and week 1 with workouts",
          r.status_code == 200 and reveal.get("phases") and reveal.get("week1")
          and all(w["id"].startswith("ob-") and w["workout"]["schema"] == "daash.workout.v1" for w in reveal["week1"]),
          r.text[:200])
    check("making the plan writes nothing to Garmin", len(DEMO.uploaded) == uploads)
    check("no Coach note without the Coach", "coachNote" not in reveal)
    stored = store.native_plan(native_person())
    check("the plan is kept, one row, with a label for its workouts", stored and stored.get("label") and stored["goal"]["name"] == "Spring half")

    plan = client.get("/app/api/v1/plan", headers=auth).json()
    sessions = [s for w in plan["weeks"] for d in w["days"] for s in d["sessions"]]
    later = [s for s in sessions if s["id"].startswith(f"p{stored['label']}-")]
    first = [s for s in sessions if s["id"].startswith("ob-")]
    check("week 1 and the weeks after show on Plan, not on the watch",
          first and later and all((s["watch"] or {}).get("state") == "not_sent" for s in first + later),
          str([s["id"] for s in sessions][:12]))
    check("the plan's own basis sets the pace zones", plan.get("basis", {}).get("raceKm") == found["basis"]["raceKm"])

    w1 = reveal["week1"][0]
    changed = {**w1["workout"], "steps": [{"type": "interval", "distance_meters": 42195}]}
    r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": "ob-batch@1:9", "kind": "add",
                                                                 "session_id": w1["id"], "date": w1["date"], "workout": changed})
    check("a week-1 workout that isn't the one issued is refused", r.status_code == 400, r.text[:120])
    r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": "ob-batch@1:0", "kind": "add",
                                                                 "session_id": w1["id"], "date": w1["date"], "workout": w1["workout"]})
    made = DEMO.uploaded[max(DEMO.uploaded)]
    check("the confirmed week-1 workout goes to Garmin under the plan's label",
          r.status_code == 200 and made.get("workoutName", "").endswith(stored["label"]), f"{r.text[:80]} {made.get('workoutName')}")
    plan = client.get("/app/api/v1/plan", headers=auth).json()
    on_day = [s for w in plan["weeks"] for d in w["days"] if d["date"] == w1["date"] for s in d["sessions"]]
    check("and Plan shows it from Garmin now, on the watch, not twice",
          not any(s["id"] == w1["id"] for s in on_day) and any(s["id"].startswith("g") and s["title"] == w1["title"]
                                                               for s in on_day), str([(s["id"], s["title"]) for s in on_day]))

    # The editor moves a week-1 session to another day, with its steps edited: a remove, then an add.
    w2 = reveal["week1"][1]
    moved = (date.fromisoformat(w2["date"]) + timedelta(days=1)).isoformat()
    edited = {**w2["workout"], "steps": [{"type": "interval", "distance_meters": 8000, "open": True}]}
    uploads = len(DEMO.uploaded)
    r1 = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": "builder:ob-move@1:0", "kind": "remove",
                                                                  "session_id": w2["id"], "date": w2["date"]})
    r2 = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": "builder:ob-move@1:1", "kind": "add",
                                                                  "session_id": w2["id"], "date": moved, "workout": edited})
    check("moving a week-1 session and editing it is taken whole: the remove, then the edited add",
          r1.status_code == 200 and r2.status_code == 200 and r2.json() == {"synced": False}, f"{r1.text[:80]} {r2.text[:120]}")
    made = DEMO.uploaded[max(DEMO.uploaded)] if len(DEMO.uploaded) == uploads + 1 else {}
    check("and the edited workout is on Garmin on its new day, not lost",
          made and _steps_on_garmin(made) == workout_rules.garmin_steps(edited["steps"])
          and any(x["date"] == moved for x in DEMO.scheduled), str(made)[:200])

    # The last gate is strict: every step has a target, a run by feel said so ("open"). Only the plan's
    # own runs, exactly as issued, may go without one.
    uploads = len(DEMO.uploaded)
    bare = {"schema": "daash.workout.v1", "name": "Easy 6 km", "sport": "running",
            "steps": [{"type": "interval", "distance_meters": 6000}]}
    r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": "strict:new@1:0", "kind": "add", "session_id": "b-bare",
                                                                 "date": moved, "workout": bare})
    check("a run the runner built with no target is refused, with the fix, and nothing is written",
          r.status_code == 200 and r.json() == {"refused": "Set a pace for the run."} and len(DEMO.uploaded) == uploads, r.text[:120])
    r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": "strict:new@1:1", "kind": "add", "session_id": "b-bare",
                                                                 "date": moved, "workout": {**bare, "steps": [{**bare["steps"][0], "open": True}]}})
    check("the same run said to be by feel is taken", r.status_code == 200 and r.json() == {"synced": False}
          and len(DEMO.uploaded) == uploads + 1, r.text[:120])
    w3 = reveal["week1"][2]
    uploads = len(DEMO.uploaded)
    r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": "strict:ob-edit@1:0", "kind": "replace", "session_id": w3["id"],
                                                                 "date": w3["date"], "workout": {**w3["workout"], "steps": bare["steps"]}})
    check("an edited plan session with no target is refused too, not only a new workout",
          r.status_code == 200 and r.json() == {"refused": "Set a pace for the run."} and len(DEMO.uploaded) == uploads, r.text[:120])


def week_route_checks(client: TestClient, auth: dict) -> None:
    """GET /plan/week, against the plan the onboarding checks just made (a 20-week plan from today)."""
    plan = client.get("/app/api/v1/plan", headers=auth).json()
    one = plan["plan"]
    cal = {c["start"]: c for c in one["calendar"]}
    check("the plan object says whose plan it is, and the window's weeks say they are 'ok'",
          one["source"] == "daash" and [w["status"] for w in plan["weeks"]] == ["ok"] * 5 and len(plan["weeks"]) == 5)
    far = (MONDAY + timedelta(weeks=12)).isoformat()
    opened = len(posted("app_viewed"))
    r = client.get(f"/app/api/v1/plan/week?start={far}&count=2", headers=auth)
    got = r.json()
    check("a week swiped to is not a Plan screen opened: no app_viewed for it (the load-time metric stays the screen's own)",
          r.status_code == 200 and len(posted("app_viewed")) == opened)
    check("a week outside the window is asked for by its Monday: two weeks, each as the Plan tab draws a week",
          r.status_code == 200 and got["requested"] == [far, (MONDAY + timedelta(weeks=13)).isoformat()]
          and [w["start"] for w in got["weeks"]] == got["requested"] and got["currentWeek"] == MONDAY.isoformat()
          and all(len(w["days"]) == 7 and w["status"] == "ok" for w in got["weeks"]), r.text[:300])
    check("its number and title are the plan object's, for the same Monday as Block's",
          [w["number"] for w in got["weeks"]] == [13, 14] and got["weeks"][0]["title"].startswith(f"Week 13 of {one['weeks']}")
          and all(cal[w["start"]]["n"] == w["number"] for w in got["weeks"]), str([(w["number"], w["title"]) for w in got["weeks"]]))
    sessions = [x for w in got["weeks"] for d in w["days"] for x in d["sessions"] if x["type"] != "rest"]
    stored_ones = [x for x in sessions if x["id"].startswith("p")]
    check("its sessions are the stored plan's, ready to move and send (ids, workouts, not on the watch yet)",
          stored_ones and all((x["watch"] or {}).get("state") == "not_sent" and x["detail"] for x in stored_ones),
          str([x["id"] for x in sessions][:3]))
    window = [w for w in plan["weeks"] if w["number"]]
    inside = client.get(f"/app/api/v1/plan/week?start={window[1]['start']}", headers=auth).json()["weeks"][0]
    check("a week the window holds is the same week from either", inside == window[1])
    r = client.get(f"/app/api/v1/plan/week?start={(MONDAY - timedelta(weeks=30)).isoformat()}", headers=auth)
    before = r.json()["weeks"][0]
    check("a week before the plan: outside it, no days, nothing invented",
          r.status_code == 200 and before["status"] in ("outside_plan", "not_read") and before["days"] == [], r.text[:200])
    end = date.fromisoformat(one["raceDate"])
    r = client.get(f"/app/api/v1/plan/week?start={(end + timedelta(days=14)).isoformat()}", headers=auth)
    after = r.json()["weeks"][0]
    check("a week after the race: outside the plan, no days", after["status"] == "outside_plan" and after["days"] == []
          and after["title"] == "After your plan" and after["summary"] == "", r.text[:200])
    for bad in ("", "?start=", "?start=2027-4-24", "?start=20270424", "?start=2027-04-24T00:00:00Z", "?start=soon",
                "?start=2099-01-01"):
        r = client.get(f"/app/api/v1/plan/week{bad}", headers=auth)
        check(f"a week asked for as {bad or 'nothing'} is a 400 in words", r.status_code == 400 and r.json()["error"] == "Choose a week.",
              f"{r.status_code} {r.text[:100]}")
    r = client.get(f"/app/api/v1/plan/week?start={far}&count=9", headers=auth)
    check("four weeks at most in one call", r.status_code == 200 and len(r.json()["weeks"]) == 4)
    twice = client.get(f"/app/api/v1/plan/week?start={far}", headers={**auth, native.TODAY_HEADER: (TODAY + timedelta(days=1)).isoformat()})
    check("it counts from the phone's own date, like every route", twice.json()["today"] == (TODAY + timedelta(days=1)).isoformat())
    check("the Plan route is as it was: five weeks, a block, trends and the plan object, no extra weeks",
          set(plan) >= {"today", "currentWeek", "weeks", "block", "trends", "basis", "plan"}
          and [w["start"] for w in plan["weeks"]] == [(MONDAY + timedelta(weeks=i)).isoformat() for i in range(-1, 4)])
    asked = []
    real = server_mod.get_plan

    async def counted(*a, **k):
        asked.append(1)
        return await real(*a, **k)

    server_mod.get_plan = counted

    def forget_all() -> None:
        for held in list(hosted._SESSIONS.values()):
            held.forget()

    try:
        forget_all()
        for i in range(3):
            client.get(f"/app/api/v1/plan/week?start={(MONDAY + timedelta(weeks=8 + i)).isoformat()}", headers=auth)
        check("a swipe through three weeks reads Garmin's plan once", len(asked) == 1, str(asked))
        client.get(f"/app/api/v1/plan/week?start={far}", headers={**auth, "X-Daash-Fresh": "1"})
        check("a pull to refresh reads it again", len(asked) == 2, str(asked))
    finally:
        server_mod.get_plan = real


def _plan_sessions(client: TestClient, auth: dict) -> tuple[dict, list[dict]]:
    plan = client.get("/app/api/v1/plan", headers=auth).json()
    return plan, [s for w in plan.get("weeks") or [] for d in w["days"] for s in d["sessions"]]


def _zoned(s: dict) -> bool:
    return any(r["target"]["kind"] == "pace" and r["target"].get("zone") for r in native._leaf_rows(s["detail"]["steps"]))


def _leaves(steps: list, key: str = "type", inner: str = "steps") -> list:
    return [x for st in steps for x in (_leaves(st.get(inner) or [], key, inner) if st.get(key) == "repeat"
                                         or st.get("type") == "RepeatGroupDTO" else [st])]


def adjust_checks(client: TestClient, auth: dict) -> None:
    """Easier/Harder on a session: offered only where it can be sent, sent as the same numbers the app shows."""
    from garmin_mcp import training_plan, workouts
    from garmin_mcp.domain import paces as pace_engine

    plan, sessions = _plan_sessions(client, auth)
    basis = plan.get("basis") or {}
    detailed = [s for s in sessions if s.get("detail")]
    check("with a plan basis, sessions whose steps have a pace in a zone offer Easier/Harder",
          any(s["detail"]["adjustable"] for s in detailed if s["id"].startswith(("ob-", "p")))
          and any(s["detail"]["adjustable"] for s in detailed if s["id"].startswith("g")),
          str([(s["id"], s["detail"]["adjustable"]) for s in detailed][:8]))
    z0 = pace_engine.paces(basis["raceKm"], basis["raceSeconds"]).zones

    def mid(r) -> float:
        return sum(r) / 2

    def right_way(s: dict) -> bool:
        """Every zoned pace faster at each Harder step and slower at each Easier one, worked out here."""
        for r in native._leaf_rows(s["detail"]["steps"]):
            t = r["target"]
            if t["kind"] == "pace" and t.get("zone"):
                for n in (1, 2, 3):
                    harder = pace_engine.paces(basis["raceKm"], basis["raceSeconds"], step=n).zones[t["zone"]]
                    easier = pace_engine.paces(basis["raceKm"], basis["raceSeconds"], step=-n).zones[t["zone"]]
                    if not mid(harder) < mid(t["range"]) < mid(easier):
                        return False
        return True

    check("and only those: easy-only, strength and paces in no zone don't",
          all(s["detail"]["adjustable"] == (_zoned(s) and right_way(s) and s["type"] not in ("race", "strength", "rest"))
              for s in detailed)
          and any(not s["detail"]["adjustable"] and s["type"] in ("easy", "long") for s in detailed)
          and all(not s["detail"]["adjustable"] for s in detailed if s["type"] == "strength"))
    wrong_way = [s for s in detailed if _zoned(s) and not right_way(s) and s["type"] not in ("race", "strength", "rest")]
    check("paces near the edge of their zone, where Harder would write slower paces, aren't offered Easier/Harder",
          wrong_way and all(not s["detail"]["adjustable"] for s in wrong_way),
          str([(s["id"], s["title"]) for s in wrong_way][:4]))
    if wrong_way:
        w = wrong_way[0]
        uploads = len(DEMO.uploaded)
        r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": f"adjust:{w['id']}:1@9:0", "kind": "replace",
                                                                     "session_id": w["id"], "date": w["date"]})
        check("and a Harder sent for one anyway is refused in words, with nothing written",
              r.status_code == 200 and r.json().get("refused") == native.NO_PACES and len(DEMO.uploaded) == uploads,
              r.text[:120])
    check("done sessions open without steps, so nothing to adjust", all(s["detail"] is None for s in sessions if s["done"]))

    # A stored session (not on Garmin yet), one step easier.
    stored_s = next(s for s in detailed if s["id"].startswith(("ob-", "p")) and s["detail"]["adjustable"])
    person = native_person()
    orig = next(x for x in native._stored_sessions(person, store.native_plan(person)) if x["id"] == stored_s["id"])
    z1 = pace_engine.paces(basis["raceKm"], basis["raceSeconds"], step=-1).zones
    real_create, made_with = server_mod.create_workout, {}

    async def spied(**kw):
        made_with.update(kw)
        return await real_create(**kw)

    server_mod.create_workout = spied
    uploads = len(DEMO.uploaded)
    body = {"id": f"adjust:{stored_s['id']}:-1@1:0", "kind": "replace", "session_id": stored_s["id"], "date": stored_s["date"]}
    try:
        r = client.post("/app/api/v1/watch/ops", headers=auth, json=body)
    finally:
        server_mod.create_workout = real_create
    pairs = list(zip(_leaves(orig["workout"]["steps"]), _leaves(made_with.get("steps") or [])))
    expected = []
    for before, after in pairs:
        z = native._zone_of(native._step_pace(before), z0) if native._step_pace(before) else None
        # What goes to Garmin is the step as the watch gets it (workout.received): the stepped zone's
        # range, a narrow one as its centre ±5 s; every other step as planned, in the same form.
        as_sent = native._final_steps("w", [before])[0]
        expected.append((after.get("pace") == [native.mmss(b) for b in workout_rules.widen(*z1[z])]) if z else after == as_sent)
    # What Garmin holds: the range the app draws, except that one under 10 s wide goes on as its
    # centre ±5 s (workouts.PACE_WINDOW_SECONDS), as in every workout Daash writes. Worked out here.
    written = DEMO.uploaded[max(DEMO.uploaded)] if len(DEMO.uploaded) > uploads else {}
    on_garmin = _leaves([x for seg in written.get("workoutSegments") or [] for x in seg["workoutSteps"]], "x", "workoutSteps")
    widened = []
    for before, step in zip(_leaves(orig["workout"]["steps"]), on_garmin):
        z = native._zone_of(native._step_pace(before), z0) if native._step_pace(before) else None
        if z:
            lo, hi = z1[z]
            if hi - lo < 10:
                centre = int((lo + hi) / 2 + 0.5)      # half up, in whole seconds
                lo, hi = centre - 5, centre + 5
            got = sorted(1000 / v for v in (step.get("targetValueOne"), step.get("targetValueTwo")) if v)
            # Whole seconds exactly: what was written reads back as it was written.
            widened.append(len(got) == 2 and abs(got[0] - lo) < 1e-6 and abs(got[1] - hi) < 1e-6)
    check("a confirmed Easier on a stored session makes one workout on its day",
          r.status_code == 200 and r.json() == {"synced": False} and len(DEMO.uploaded) == uploads + 1
          and made_with.get("date") == stored_s["date"], f"{r.status_code} {r.text[:120]}")
    check("each pace in a zone is that zone one step easier, as the app draws it; every other step as planned",
          pairs and len(pairs) == len(_leaves(orig["workout"]["steps"])) and all(expected)
          and any(b.get("pace") != a.get("pace") for b, a in pairs), str(pairs)[:400])
    check("on Garmin, each zoned pace is that range, a narrow one widened to its centre ±5 s",
          widened and all(widened), str(on_garmin)[:300])
    check("named as the app names it, in the plan's tag",
          made_with.get("name", "").startswith(f"{stored_s['title']}, 2% easier")
          and made_with["name"].endswith(store.native_plan(person)["label"])
          and native.ADJUST_MARK in str(made_with.get("description")), str(made_with.get("name")))
    _, after = _plan_sessions(client, auth)
    copy = next((s for s in after if s["date"] == stored_s["date"] and s["title"].startswith(f"{stored_s['title']}, 2% easier")), None)
    check("the stored session is dropped and the stepped one shows from Garmin",
          stored_s["id"] not in [s["id"] for s in after] and copy is not None and copy["id"].startswith("g"),
          str([(s["id"], s["title"]) for s in after if s["date"] == stored_s["date"]]))
    check("a stepped copy isn't offered Easier/Harder again (Edit instead)",
          copy is not None and copy["detail"] and copy["detail"]["adjustable"] is False)
    r2 = client.post("/app/api/v1/watch/ops", headers=auth, json=body)
    check("the same Easier again answers the same and writes nothing", r2.json() == r.json() and len(DEMO.uploaded) == uploads + 1)
    r3 = client.post("/app/api/v1/watch/ops", headers=auth, json={**body, "id": f"adjust:{stored_s['id']}:1@101:0"})
    _, after = _plan_sessions(client, auth)
    check("a second Easier/Harder on the stored session it replaced has expired: one copy on the day, not two",
          r3.status_code == 200 and r3.json().get("refused") == native.EXPIRED and len(DEMO.uploaded) == uploads + 1
          and len([s for s in after if s["date"] == stored_s["date"] and s["title"].startswith(stored_s["title"])]) == 1,
          f"{r3.text[:120]} {[(s['id'], s['title']) for s in after if s['date'] == stored_s['date']]}")

    # A stored session sent to the watch, then stepped: the day holds the stepped copy only.
    sent = next(s for s in after if s["id"].startswith(("ob-", "p")) and s.get("detail") and s["detail"]["adjustable"]
                and s["date"] != stored_s["date"])
    r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": "send-b@5:0", "kind": "add", "session_id": sent["id"],
                                                                 "date": sent["date"]})
    _, after = _plan_sessions(client, auth)
    on_watch = next((s for s in after if s["date"] == sent["date"] and s["id"].startswith("g") and s["title"] == sent["title"]),
                    None)
    check("a stored session sent shows from Garmin, once", r.status_code == 200 and on_watch is not None
          and not any(s["id"] == sent["id"] for s in after), r.text[:120])
    if on_watch:
        r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": f"adjust:{on_watch['id']}:-1@6:0", "kind": "replace",
                                                                     "session_id": on_watch["id"], "date": on_watch["date"]})
        _, after = _plan_sessions(client, auth)
        day = [(s["id"], s["title"], (s.get("watch") or {}).get("state")) for s in after
               if s["date"] == sent["date"] and s["title"].startswith(sent["title"])]
        check("then Easier on it: the day holds the stepped copy only, the stored one doesn't come back unsent",
              r.status_code == 200 and r.json() == {"synced": False} and len(day) == 1
              and day[0][1].startswith(f"{sent['title']}, 2% easier") and day[0][2] == "on_watch", f"{r.text[:80]} {day}")

    # A Garmin session, one step harder, through a Garmin hiccup.
    _, sessions = _plan_sessions(client, auth)
    targets = [s for s in sessions if s.get("detail") and s["detail"]["adjustable"] and s["id"].startswith("g")
               and s["date"] > TODAY.isoformat()]
    g = next(s for s in targets if s["type"] in ("tempo", "intervals", "long"))
    old = int(g["id"][1:])
    old_wid = next(x["workoutId"] for x in DEMO.scheduled if x["id"] == old)
    original = DEMO.get_workout_by_id(old_wid)
    z2 = pace_engine.paces(basis["raceKm"], basis["raceSeconds"], step=1).zones
    real_upload, tries = DEMO.upload_workout, {"n": 0}

    def flaky(payload):
        tries["n"] += 1
        if tries["n"] == 1:
            raise ConnectionError("Garmin timed out")
        return real_upload(payload)

    DEMO.upload_workout = flaky
    uploads = len(DEMO.uploaded)
    body = {"id": f"adjust:{g['id']}:1@2:0", "kind": "replace", "session_id": g["id"], "date": g["date"]}
    try:
        r = client.post("/app/api/v1/watch/ops", headers=auth, json=body)
        check("a Garmin hiccup on Harder is a retryable 502", r.status_code == 502 and r.json().get("watch_failed"), r.text[:120])
        r = client.post("/app/api/v1/watch/ops", headers=auth, json=body)
        r2 = client.post("/app/api/v1/watch/ops", headers=auth, json=body)
    finally:
        DEMO.upload_workout = real_upload
    made = DEMO.uploaded[max(DEMO.uploaded)] if len(DEMO.uploaded) > uploads else {}
    on_day = [x for x in DEMO.scheduled if x["date"] == g["date"]]
    check("the retry uploads one copy, puts it on the day and takes the old one off",
          r.status_code == 200 and r2.json() == r.json() and len(DEMO.uploaded) == uploads + 1 and old in DEMO.unscheduled
          and any(x["workoutId"] == max(DEMO.uploaded) for x in on_day), f"{r.text[:120]} uploads={len(DEMO.uploaded) - uploads}")
    leaves = list(zip(_leaves([s for seg in original["workoutSegments"] for s in seg["workoutSteps"]], "x", "workoutSteps"),
                      _leaves([s for seg in made.get("workoutSegments") or [] for s in seg["workoutSteps"]], "x", "workoutSteps")))
    good, changed = bool(leaves), 0
    for before, after_step in leaves:
        t = native._target(training_plan._target(before), None, z0)
        if t["kind"] == "pace" and t.get("zone"):
            lo, hi = z2[t["zone"]]
            want = workouts._pace_target([native.mmss(lo), native.mmss(hi)])[1]
            good &= (after_step.get("targetValueOne"), after_step.get("targetValueTwo")) == want
            changed += 1
        else:
            good &= (after_step.get("targetValueOne"), after_step.get("targetValueTwo")) == \
                (before.get("targetValueOne"), before.get("targetValueTwo"))
    check("the copy's pace targets are paces(basis, step=1) for each zoned step, others unchanged",
          good and changed >= 1, str(leaves)[:300])
    check("the copy keeps the plan's tag and its lines, and says it was stepped",
          made.get("workoutName", "").startswith(f"{g['title']}, 2% harder") and made["workoutName"].endswith("HM")
          and native.ADJUST_MARK in made.get("description", "") and "workoutId" not in made, str(made.get("workoutName")))

    # Refused in words: the wrong session, step 0 or 4, another day, a session with no zoned pace.
    _, sessions = _plan_sessions(client, auth)
    targets = [s for s in sessions if s.get("detail") and s["detail"]["adjustable"] and s["id"].startswith("g")
               and s["date"] > TODAY.isoformat()]
    t = targets[-1]
    other_day = (date.fromisoformat(t["date"]) + timedelta(days=1)).isoformat()
    for pid, sid, day, why in ((f"adjust:g1:-1", t["id"], t["date"], "a step for another session"),
                               (f"adjust:{t['id']}:0", t["id"], t["date"], "step 0"),
                               (f"adjust:{t['id']}:4", t["id"], t["date"], "step 4"),
                               (f"adjust:{t['id']}:-1", t["id"], other_day, "another day")):
        r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": f"{pid}@3:0", "kind": "replace", "session_id": sid,
                                                                     "date": day})
        check(f"Easier/Harder with {why} is refused in words", r.status_code == 400 and r.json().get("error") == native.NOT_SENDABLE,
              f"{r.status_code} {r.text[:120]}")
    plain = next(s for s in sessions if s.get("detail") and not s["detail"]["adjustable"] and s["id"].startswith("g")
                 and s["date"] > TODAY.isoformat() and s["type"] != "strength")
    r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": f"adjust:{plain['id']}:-2@3:1", "kind": "replace",
                                                                 "session_id": plain["id"], "date": plain["date"]})
    check("a session with no pace in a zone is not sent, said plainly", r.status_code == 200
          and r.json().get("refused") == native.NO_PACES, r.text[:120])

    # Garmin won't take the old one off: the stepped copy comes back off, so the day is as it was.
    real_tool, said_no = server_mod.unschedule_workout, {"n": 0}
    old = int(t["id"][1:])

    async def locked(*a, **k):
        if int(k.get("schedule_id") or 0) == old:
            said_no["n"] += 1
            return {"error": "That calendar entry can't be changed."}
        return await real_tool(*a, **k)

    server_mod.unschedule_workout = locked
    before = sorted((x["id"], x["title"]) for x in DEMO.scheduled if x["date"] == t["date"])
    try:
        r = client.post("/app/api/v1/watch/ops", headers=auth, json={"id": f"adjust:{t['id']}:-1@4:0", "kind": "replace",
                                                                     "session_id": t["id"], "date": t["date"]})
    finally:
        server_mod.unschedule_workout = real_tool
    after_day = sorted((x["id"], x["title"]) for x in DEMO.scheduled if x["date"] == t["date"])
    check("an Easier Garmin refuses leaves the day as it was, said plainly",
          r.status_code == 200 and "nothing changed" in str(r.json().get("refused")) and after_day == before and said_no["n"] == 1,
          f"{r.text[:160]} before={before} after={after_day}")


GENERIC_LINE = "The week keeps its shape."


def _data(user: str) -> dict:
    return json.loads(user.split("DATA: ", 1)[1])


def _signal_line(user: str) -> str:
    """A line made only from the numbers it was given: the first readiness signal with a value."""
    data = _data(user)
    found = [s for s in (data.get("readiness") or {}).get("signals") or [] if s.get("value")]
    return f"{found[0]['label']} reads {found[0]['value']} today." if found else GENERIC_LINE


def _without(payload: dict, *path: str) -> dict:
    """The payload with one Coach field taken out, the rest as it came."""
    out = json.loads(json.dumps(payload))
    here = out
    for key in path[:-1]:
        here = here[key]
    here.pop(path[-1], None)
    return out


def _plan_without_notes(plan: dict) -> dict:
    out = json.loads(json.dumps(plan))
    for w in out["weeks"]:
        for d in w["days"]:
            for s in d["sessions"]:
                if s.get("detail"):
                    s["detail"].pop("coachNote", None)
    return out


def _notes(plan: dict) -> list:
    return [s["detail"].get("coachNote", "absent") for w in plan["weeks"] for d in w["days"] for s in d["sessions"]
            if s.get("detail")]


def coach_checks(auth: dict) -> None:
    """The Coach's lines: only for the people who have the Coach, when the app asks; every number the
    same with or without them; guarded, capped, never waited on past a short budget."""
    from garmin_mcp import chat_pilot, coach_lines

    model = {"calls": 0, "users": [], "tools": [], "delay": 0.0, "reply": lambda user: GENERIC_LINE}

    def make(cfg, system, tools, history):
        class Scripted:
            async def call(self, client, on_text):
                model["calls"] += 1
                model["users"].append(history[-1]["text"])
                model["tools"].append(list(tools))
                if model["delay"]:
                    await asyncio.sleep(model["delay"])
                out = chat_pilot.Call()
                out.text = model["reply"](history[-1]["text"])
                out.stop = model.get("stop", "")
                out.input_tokens, out.output_tokens = 400, 30
                return out

        return Scripted()

    real_enabled, real_make = chat_pilot.enabled_for, chat_pilot.make_provider
    chat_pilot.make_provider = make
    os.environ["CHAT_API_KEY"] = "test-key"
    coach_lines._CACHE.clear()
    try:
        # One event loop for the whole conversation, as the server has: a line still being made when
        # a screen answers carries on and is there for the next load.
        with TestClient(hosted.build_app(), base_url="http://localhost") as cc:
            def get(path: str):
                return cc.get(path, headers=auth).json()

            today_off, plan_off = get("/app/api/v1/today"), get("/app/api/v1/plan")
            run_id = get("/app/api/v1/runs")[0]["id"]
            run_off = get(f"/app/api/v1/runs/{run_id}")
            asked = (get("/app/api/v1/today?coach=1"), get("/app/api/v1/plan?coach=1"), get(f"/app/api/v1/runs/{run_id}?coach=1"),
                     cc.post("/app/api/v1/plan/propose?coach=1", headers=auth, json={"kind": "easier"}).json())
            check("asked for, without the Coach: no Coach field anywhere and no model call",
                  asked[0] == today_off and asked[1] == plan_off and asked[2] == run_off and "coachNote" not in asked[3]
                  and model["calls"] == 0, str(model["calls"]))

            chat_pilot.enabled_for = lambda token: bool(token)
            check("with the Coach, not asked: nothing added", get("/app/api/v1/today") == today_off and model["calls"] == 0)

            # Today: the line inline, within its budget, only from the numbers it was given.
            model["reply"] = _signal_line
            started = time.monotonic()
            today_on = get("/app/api/v1/today?coach=1")
            line = today_on["readiness"].get("coachLine")
            check("Today with the Coach: one line, made inline", isinstance(line, str) and line and model["calls"] == 1
                  and time.monotonic() - started < 5, f"{line!r} calls={model['calls']}")
            check("the line uses a number from what the screen shows", line != GENERIC_LINE and any(ch.isdigit() for ch in line),
                  str(line))
            check("and everything else on Today is byte for byte the same", _without(today_on, "readiness", "coachLine") == today_off)
            check("it's made from the screen's own words: no series, no Garmin raw values",
                  "series" not in model["users"][-1] and "sheet" not in _data(model["users"][-1])["readiness"]["signals"][0])
            check("the model is given no tools", all(t == [] for t in model["tools"]))
            again = get("/app/api/v1/today?coach=1")
            check("the next load is the cached line, with no second model call",
                  again["readiness"].get("coachLine") == line and model["calls"] == 1)

            # The guard: a cause, then a number it wasn't given, each dropped after one retry.
            for bad, stop, why in (("Today is easy because your HRV is low.", "", "a cause"),
                                   ("Sleep reads 9:58 today.", "", "a number it wasn't given"),
                                   ("Sleep was two hours under your usual.", "", "a number written as a word"),
                                   ("Sleep sits under your usual and the tempo is your only hard", "", "a half sentence"),
                                   ("Sleep sits under your usual.", "max_tokens", "a reply cut off at the token limit"),
                                   ("Sleep sits under your usual.", "length", "a reply cut off (the other providers' word)")):
                coach_lines._CACHE.clear()
                model["reply"], model["stop"], calls = (lambda user, bad=bad: bad), stop, model["calls"]
                got = get("/app/api/v1/today?coach=1")["readiness"]
                model["stop"] = ""
                check(f"a line with {why} is dropped after one retry: null, and the screen as it was",
                      "coachLine" in got and got["coachLine"] is None and model["calls"] == calls + 2
                      and "Avoid:" in model["users"][-1] and "Avoid:" not in model["users"][-2], f"{got.get('coachLine')!r}")
                get("/app/api/v1/today?coach=1")
                check(f"and stays null for a while without asking again ({why})", model["calls"] == calls + 2)

            # A slow model: the screen answers within its budget, the line is there next time, one call.
            coach_lines._CACHE.clear()
            model["reply"], model["delay"], calls = _signal_line, 2.5, model["calls"]
            started = time.monotonic()
            got = get("/app/api/v1/today?coach=1")["readiness"]
            took = time.monotonic() - started
            check("a slow model: Today answers within its budget, without the line",
                  got.get("coachLine") is None and "coachLine" in got and took < coach_lines.SURFACES["today"]["budget"] + 0.8,
                  f"{took:.2f}s")
            time.sleep(1.6)
            got = get("/app/api/v1/today?coach=1")["readiness"]
            check("and the next load has it, from the one call that carried on",
                  isinstance(got.get("coachLine"), str) and model["calls"] == calls + 1, f"{got.get('coachLine')!r} {model['calls'] - calls}")
            model["delay"] = 0.0

            # The daily cap: no model call past it.
            coach_lines._CACHE.clear()
            os.environ["COACH_LINE_DAILY_CAP"] = "0"
            calls = model["calls"]
            got = get("/app/api/v1/today?coach=1")["readiness"]
            check("at the daily cap: null, and no model call", got.get("coachLine") is None and model["calls"] == calls)
            os.environ.pop("COACH_LINE_DAILY_CAP")

            # Plan: never waits; notes for the next sessions are made for the next load.
            model["reply"], calls = (lambda user: GENERIC_LINE), model["calls"]
            plan_on = get("/app/api/v1/plan?coach=1")
            notes = _notes(plan_on)
            check("Plan with the Coach: every session with steps has a coachNote, null until made",
                  notes and all(n is None for n in notes), str(notes[:6]))
            check("and every number on Plan is the same", _plan_without_notes(plan_on) == plan_off)
            time.sleep(0.6)
            started_fills = model["calls"] - calls
            notes = _notes(get("/app/api/v1/plan?coach=1"))
            made = [n for n in notes if n]
            check("a few notes, soonest first, are made in the background and show on the next load",
                  1 <= started_fills <= coach_lines.PLAN_FILLS and len(made) == started_fills and notes[:len(made)] == made
                  and all(n == GENERIC_LINE for n in made), f"fills={started_fills} {notes[:6]}")
            plan_input = _data(model["users"][-1])
            check("a Plan note is made from that session, its week and its block only",
                  set(plan_input) == {"session", "week", "block", "goal"} and "steps" in plan_input["session"]
                  and "weeks" not in plan_input, str(list(plan_input)))

            # A week asked for on demand: its notes come from the cache, and none is started for a week far ahead.
            calls = model["calls"]
            far_week = get(f"/app/api/v1/plan/week?start={(MONDAY + timedelta(weeks=3)).isoformat()}&coach=1")
            far_notes = [s["detail"].get("coachNote", "absent") for w in far_week["weeks"] for d in w["days"] for s in d["sessions"]
                         if s.get("detail")]
            time.sleep(0.4)
            check("a week asked for on demand carries each session's coachNote (null when not made) and starts no model call far ahead",
                  "absent" not in far_notes and all(n is None for n in far_notes) and model["calls"] == calls,
                  f"{far_notes[:4]} {model['calls'] - calls}")

            # A proposal: the rule and disclaimer stay, one observation beside them.
            off = cc.post("/app/api/v1/plan/propose", headers=auth, json={"kind": "easier"}).json()
            on = cc.post("/app/api/v1/plan/propose?coach=1", headers=auth, json={"kind": "easier"}).json()
            check("a proposal with the Coach: a coachNote beside the rule, every number the same",
                  isinstance(on.get("coachNote"), str) and on["rule"] == off["rule"] and on.get("disclaimer") == off.get("disclaimer")
                  and _without({**on, "id": ""}, "coachNote") == {**off, "id": ""}, json.dumps(on)[:200])
            pid = on["id"]
            check("and the proposal kept for a confirmed replace has no Coach text",
                  "coachNote" not in json.dumps(native._issued(native_person(), pid) or {"x": "coachNote"}))

            # The reveal: inline or nothing, and never stored.
            found = cc.post("/app/api/v1/onboarding/import", headers=auth, json={}).json()
            goal = {"kind": "race", "name": "Autumn 10K", "date": (TODAY + timedelta(weeks=12)).isoformat(), "km": 10.0,
                    "target": "45:00"}
            body = {"answers": found["answers"], "basis": found["basis"], "goal": goal}
            reveal_off = cc.post("/app/api/v1/onboarding/plan", headers=auth, json=body).json()
            reveal_on = cc.post("/app/api/v1/onboarding/plan", headers=auth, json={**body, "coach": True}).json()
            check("the reveal with the Coach: a coachNote, every number the same",
                  # Two plans made, so two plan ids: everything else is the same.
                  isinstance(reveal_on.get("coachNote"), str) and reveal_on["plan"]["id"] != reveal_off["plan"]["id"]
                  and {**_without(reveal_on, "coachNote"), "plan": {**reveal_on["plan"], "id": ""}}
                  == {**reveal_off, "plan": {**reveal_off["plan"], "id": ""}}, json.dumps(reveal_on)[:200])
            check("and the stored plan's reveal keeps no Coach text",
                  "coachNote" not in (store.native_plan(native_person()) or {}).get("reveal", {"coachNote": 1}))
            reveal_q = cc.post("/app/api/v1/onboarding/plan?coach=1", headers=auth, json=body).json()
            check("?coach=1 asks for it too", "coachNote" in reveal_q)

            # A run: its debrief, and the same numbers.
            run_on = get(f"/app/api/v1/runs/{run_id}?coach=1")
            check("a run with the Coach: a debrief, every number the same",
                  run_on.get("coach") == {"debrief": GENERIC_LINE} and _without(run_on, "coach") == run_off, str(run_on.get("coach")))
            run_input = _data(model["users"][-1])
            check("a debrief is made without the series or the route", "series" not in run_input and "route" not in run_input
                  and run_input.get("charts"))
            model["reply"] = lambda user: "Easy does it, no doubt."
            coach_lines._CACHE.clear()
            run_bad = get(f"/app/api/v1/runs/{run_id}?coach=1")
            check("a debrief the guard drops is coach: null", "coach" in run_bad and run_bad["coach"] is None)

        # Numbers as words: allowed only where DATA has the same word.
        check("a number written as a word that DATA doesn't have is a numbers finding",
              coach_lines.findings("today", "Sleep was two hours under your usual.", {"x": 1}) == ["numbers"]
              and coach_lines.findings("today", "Twice your usual this week.", {"x": 1}) == ["numbers"]
              and coach_lines.findings("today", "Half the week is done.", {"x": 1}) == ["numbers"])
        check("and one DATA has is fine",
              coach_lines.findings("reveal", "Base runs to the half marathon in two phases.",
                                   {"goal": "Half marathon", "phases": "two phases"}) == [])

        # A burst of lines from one person: the cap holds, and one person can't fill everyone's slots.
        async def burst(cap: int, n: int) -> tuple[int, list, int]:
            os.environ["COACH_LINE_DAILY_CAP"] = str(cap)
            coach_lines._CACHE.clear()
            coach_lines._CALLS.clear()
            model["reply"], model["delay"], calls = (lambda user: GENERIC_LINE), 0.2, model["calls"]
            got = await asyncio.gather(*(coach_lines.line("proposal", "burst-person", {"case": f"c{i}"}, budget_s=1.5)
                                         for i in range(n)))
            mine = model["calls"] - calls
            other = await coach_lines.line("proposal", "someone-else", {"case": "c0"}, budget_s=1.5)
            model["delay"] = 0.0
            return mine, got, (model["calls"] - calls - mine) if other else 0

        made, got, _ = asyncio.run(burst(3, 20))
        check("20 lines started at once with a cap of 3 make at most 3 model calls",
              made <= 3 and sum(1 for g in got if g) <= 3 and coach_lines._used("burst-person") <= 3,
              f"calls={made} lines={sum(1 for g in got if g)}")
        made, got, other = asyncio.run(burst(100, 20))
        check("one person's lines in flight are limited, and someone else's line is still made",
              made == coach_lines.PERSON_INFLIGHT and other == 1, f"calls={made} other={other}")
        os.environ.pop("COACH_LINE_DAILY_CAP", None)

        events = posted("coach_line_made")
        said = json.dumps([e["properties"] for e in events])
        check("each line is counted: surface, outcome, tokens and cost",
              events and {e["properties"].get("outcome") for e in events} >= {"ok", "guarded", "cached", "timeout", "cap"}
              and any(e["properties"].get("est_cost_usd") for e in events), said[:300])
        allowed = {"surface", "outcome", "ok", "guard_failed", "regenerated", "latency_ms", "input_tokens", "output_tokens",
                   "est_cost_usd", "model", "provider", "account"}
        check("and never the text or an id",
              all(not {k for k in e["properties"] if not k.startswith("$")} - allowed for e in events)
              and GENERIC_LINE not in said and "because your HRV" not in said and "reads" not in said, said[:300])
        check("Coach memory is bounded", isinstance(coach_lines._CACHE, BoundedDict) and coach_lines._CACHE.limit <= 3000
              and isinstance(coach_lines._CALLS, BoundedDict) and coach_lines._CALLS.limit <= 5000)
    finally:
        chat_pilot.enabled_for, chat_pilot.make_provider = real_enabled, real_make
        os.environ.pop("CHAT_API_KEY", None)
        os.environ.pop("COACH_LINE_DAILY_CAP", None)


def native_person() -> str:
    """Rows are kept under the email fingerprint, as watch_sends are."""
    return store.email_fingerprint(EMAIL)


def progress_checks(client: TestClient, auth: dict) -> None:
    """Dec 29: Progress's one answer, the same for the web app and this one (tests/progress_screen_test.py has the sections)."""
    client.get("/app/api/v1/progress", headers=auth)
    session_mod._ahead.submit(lambda: None).result(timeout=30)     # the laps the first look sent it to read
    r = client.get("/app/api/v1/progress", headers=auth)
    found = r.json()
    plan, runs = client.get("/app/api/v1/plan", headers=auth).json(), client.get("/app/api/v1/runs", headers=auth).json()
    check("Progress answers with the Plan screen's plan and the runs list, and its own sections beside them",
          r.status_code == 200 and {k: v for k, v in found["plan"].items() if k not in ("progress", "sourceName")} == {k: v for k, v in plan.items() if k != "sourceName"}
          and found["runs"] == runs and found["sourceName"] == "Garmin", r.text[:300])
    extras = found["plan"]["progress"]
    # By date: the checks above put a new three-week plan in place of the demo's, and it has only begun. It is
    # counted from its own week 1, not from the start of the plan it replaced (Dec 30).
    check("the demo runner has long runs and records", extras.get("records") and extras["fitness"]["long"]["byDate"] is True
          and plan["plan"]["currentWeek"] <= 1,
          json.dumps({"records": extras.get("records"), "long": extras["fitness"]["long"]})[:900])
    web = client.get("/app/api/progress", headers=auth)
    check("the web app's address gives the same answer", web.status_code == 200 and web.json() == found, web.text[:200])
    SENT.clear()
    client.get("/app/api/progress", headers=auth)
    client.get("/app/api/progress", headers={**auth, "X-Daash-Ahead": "1"})
    seen = [e["properties"].get("screen") for e in posted("app_viewed")]
    check("opening it counts one view of progress, and a fetch ahead counts none", seen == ["progress"], str(seen))
    ok = client.post("/app/api/event", headers=auth, json={"name": "progress_seen", "properties": {
        "action": "fitness_tab", "tab": "easy", "has_fitness": True, "has_training": False, "pace": 281, "race": "Any Marathon", "has_plan": "yes"}})
    sent = [e["properties"] for e in posted("progress_seen")]
    check("progress_seen keeps its known words and nothing else", ok.status_code == 200 and len(sent) == 1
          and (sent[0].get("action"), sent[0].get("tab"), sent[0].get("has_fitness"), sent[0].get("has_training")) == ("fitness_tab", "easy", True, False)
          and not any(k in sent[0] for k in ("pace", "race", "has_plan")), str(sent))


def runs_checks(client: TestClient, auth: dict) -> None:
    r = client.get("/app/api/v1/runs", headers=auth)
    runs = r.json()
    check("the activities list is a bare array, newest first", r.status_code == 200 and isinstance(runs, list) and runs
          and runs == sorted(runs, key=lambda x: x["id"], reverse=True), r.text[:200])
    check("runs only", all(x["type"] != "strength" for x in runs))
    check("each run carries its own ISO day, the same day its 'when' prints (Progress puts runs in weeks by it)",
          all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(x.get("date"))) and x["when"].split(" · ")[0].split(" ", 1)[1]
              == f"{int(x['date'][8:])} {native.MONTHS[int(x['date'][5:7]) - 1]}" for x in runs), str(runs[:2]))
    # Dec 26: Activities asks for every sport; without the ask the list is the runs above, as older apps and Progress read it.
    every = client.get("/app/api/v1/runs?sport=all", headers=auth).json()
    gym = [x for x in every if x["type"] == "strength"]
    check("?sport=all adds the other sports to the same runs", [x for x in every if x.get("opens") is not False] == runs
          and bool(gym) and all(x["typeLabel"] == "Strength" and x["totalKm"] is None and x["duration"] for x in gym), str(gym[:1]))
    at = _datetime(2026, 12, 20, 9, 5)

    def other(key: str, **more: Any) -> dict:
        return native._other_row({"activityId": 7, "activityType": {"typeKey": key}, "duration": 3600.0, **more}, at)

    ride, swim = other("road_biking", distance=42160.0), other("open_water_swimming", distance=1500.0)
    pool = other("lap_swimming", distance=914.4, poolLength=22.86, unitOfPoolLength={"unitKey": "yard"})
    check("a ride has its km, a swim its metres, a yard pool its yards, and none of them opens",
          (ride["typeLabel"], ride["totalKm"]) == ("Ride", 42.2) and (swim["typeLabel"], swim["distance"], swim["totalKm"]) == ("Swim", "1,500 m", None)
          and not any(x["opens"] for x in (ride, swim, pool)), str((ride, swim, pool)))
    check("the yard pool", pool["distance"] == "1,000 yd", str(pool))
    check("a sport with no name of its own here is said as Garmin has it", other("multi_sport")["typeLabel"] == "Multi sport"
          and other("indoor_rowing")["title"] == "Indoor rowing")
    # Dec 22: Progress's tiles read each run's moving seconds, average heart rate and zone times, when the source has them.
    check("each run carries its moving seconds, and its heart rate and five zone times where the watch recorded them",
          all(isinstance(x.get("seconds"), int) and x["seconds"] > 0 for x in runs)
          and any(isinstance(x.get("avgHr"), int) for x in runs)
          and all(len(x["zones"]) == 5 and sum(x["zones"]) > 0 for x in runs if "zones" in x), str(runs[:2])[:300])
    check("a run without heart rate or zones leaves them out, never zeros",
          native._run_effort({"duration": 1800.0, "distance": 5000.0}) == {"seconds": 1800}
          and native._run_effort({"movingDuration": 1700.4, "averageHR": 140.6,
                                  **{f"hrTimeInZone_{n}": 60.0 * n for n in range(1, 6)}})
          == {"seconds": 1700, "avgHr": 141, "zones": [60, 120, 180, 240, 300]}
          and native._run_effort({"averageHR": 0, "hrTimeInZone_1": 10.0}) == {})
    first = runs[0]["id"]
    r = client.get(f"/app/api/v1/runs/{first}", headers=auth)
    run = r.json()
    check("a run opens as the post-run engine's view", r.status_code == 200 and run.get("id") == first
          and run.get("series", {}).get("km") and set(run.get("charts") or {}) == {"pace", "hr", "cadence", "elevation"},
          r.text[:200])
    check("matched to its planned session by the plan's id", str(run.get("sessionId") or "").startswith("g"), str(run.get("sessionId")))
    check("no Coach debrief without the Coach", "coach" not in run)
    strength = next(a for a in DEMO.demo_activities.values()
                    if "strength" in str((a.get("activityType") or a.get("activityTypeDTO") or {}).get("typeKey")))
    r = client.get(f"/app/api/v1/runs/{strength['activityId']}", headers=auth)
    check("anything but a run says so", r.status_code == 404 and r.json().get("error") == native.NOT_RUN, r.text[:120])
    # 1 Dec: ?detail=1 is the run screen's analysis, the same object the web app reads (run_detail.py).
    # Without it the answer above is exactly what the deployed app gets, with the keys it reads.
    legacy_keys = {"id", "series", "charts", "sessionId"}
    check("without ?detail=1 the keys the deployed app reads are all still there", legacy_keys <= set(run), str(sorted(run))[:200])
    r = client.get(f"/app/api/v1/runs/{first}?detail=1", headers=auth)
    shown = r.json()
    check("?detail=1 answers {id, detail}: the analysis, with no series, route or zones",
          r.status_code == 200 and set(shown) == {"id", "detail"} and shown["id"] == first
          and shown["detail"].get("verdict") and shown["detail"].get("stats") and shown["detail"].get("view") in ("steps", "easy", "plain")
          and not {"series", "route", "zones", "charts", "laps"} & set(shown["detail"]), r.text[:200])
    check("the units come with it, and no Coach debrief is made for it", r.headers.get("x-daash-units") == "km"
          and shown["detail"].get("unit") == "km" and "debrief" not in r.text)
    check("asking twice answers the same",
          client.get(f"/app/api/v1/runs/{first}?detail=1", headers=auth).json() == shown)
    r = client.get(f"/app/api/v1/runs/{strength['activityId']}?detail=1", headers=auth)
    check("a strength session still isn't a run with ?detail=1", r.status_code == 404 and r.json().get("error") == native.NOT_RUN, r.text[:120])
    # Dec 28: an app that can draw a strength session asks for it; the web app always gets it.
    r = client.get(f"/app/api/v1/runs/{strength['activityId']}?detail=1&strength=1", headers=auth)
    lifted = (r.json().get("detail") or {})
    check("a strength session opens for an app that can draw one", r.status_code == 200 and lifted.get("type") == "strength"
          and lifted["strength"]["seconds"] == round(strength["duration"]) and lifted["strength"]["hr"] == strength["averageHR"], r.text[:300])
    # Jan 1: so does a ride, and an app from before is told what it always was.
    rode = 2222
    r = client.get(f"/app/api/v1/runs/{rode}?detail=1&strength=1", headers=auth)
    check("a ride still isn't a run for an app that can't draw one", r.status_code == 404 and r.json().get("error") == native.NOT_RUN, r.text[:120])
    r = client.get(f"/app/api/v1/runs/{rode}?detail=1&strength=1&ride=1", headers=auth)
    ridden = r.json().get("detail") or {}
    check("a ride opens for an app that can draw one, with no Coach question unasked", r.status_code == 200 and ridden.get("ride") is True
          and ridden.get("when") and ridden.get("stats") and "coach" not in ridden, r.text[:300])
    web = client.get(f"/app/api/run/{strength['activityId']}", headers=auth).json()
    check("and in the web app", web.get("strength") == lifted.get("strength"), str(web)[:300])
    day = strength["startTimeLocal"][:10]
    r = client.get(f"/app/api/strength/watch?date={day}", headers=auth)
    check("a day's strength recordings, with none of its runs", r.status_code == 200 and [a["activity_id"] for a in r.json()["activities"]] == [strength["activityId"]]
          and r.json()["activities"][0]["hr"] == strength["averageHR"], r.text[:300])
    check("that needs a day", client.get("/app/api/strength/watch?date=yesterday", headers=auth).status_code == 400)
    check("and a sign-in", client.get(f"/app/api/strength/watch?date={day}").status_code == 401)
    r = client.get("/app/api/v1/runs/not-a-number", headers=auth)
    check("a made-up id is a 404", r.status_code == 404)


def connections_checks(client: TestClient, auth: dict) -> None:
    r = client.get("/app/api/v1/connections", headers=auth)
    view = r.json()
    garmin = (view.get("providers") or [{}])[0]
    check("Connections lists Garmin, live, by the watch", r.status_code == 200 and garmin.get("key") == "garmin"
          and garmin.get("state") == "live" and garmin.get("status", "").startswith("Connected to Garmin · Forerunner 265"),
          r.text[:200])
    check("its activities are this month's", view.get("activities") and view.get("priority") == ["garmin"])
    sync = garmin.get("sync") or {}
    check("You: the watch and its last sync as fields, with no offset", sync.get("device") == "Forerunner 265"
          and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", sync.get("syncedAt") or ""), str(sync))
    profile = view.get("profile") or {}
    check("You: who is signed in, and since when", profile.get("name") and " " not in profile["name"]
          and re.fullmatch(r"\d{4}-\d{2}", profile.get("since") or ""), str(profile))
    training = view.get("training") or {}
    check("You: zones as five lower bounds, threshold pace in seconds and its day",
          len(training.get("zones") or []) == 5 and training["zones"] == sorted(training["zones"])
          and 120 < (training.get("thresholdPace") or 0) < 600 and training.get("thresholdUpdated") == "2026-09-21", str(training))
    check("You: both assistants, each connected or not", [a.get("name") for a in view.get("assistants") or []] == ["Claude", "ChatGPT"]
          and all(isinstance(a.get("connected"), bool) for a in view["assistants"]), str(view.get("assistants")))
    plan = client.get("/app/api/v1/plan", headers=auth).json().get("plan") or {}
    goal = view.get("goalRace")
    check("You: the goal race is the one Plan counts down to", "goalRace" in view
          and ((goal or {}).get("name"), (goal or {}).get("date")) == (plan.get("name") if plan.get("raceDate") else None, plan.get("raceDate")),
          f"{goal} {plan.get('name')} {plan.get('raceDate')}")
    from garmin_mcp import app as app_mod
    was = app_mod.builder_on
    try:
        for on in (True, False):
            app_mod.builder_on = lambda on=on: on
            got = client.get("/app/api/v1/connections", headers=auth).json()
            check(f"You: whether the plan builder is on ({on})", got.get("canBuild", False) is on, str(got.get("canBuild")))
    finally:
        app_mod.builder_on = was
    real = native._you_training, native._you_goal

    async def broken(*_a: Any) -> Any:
        raise RuntimeError("Garmin didn't answer")

    native._you_training = native._you_goal = broken
    try:
        less = client.get("/app/api/v1/connections", headers=auth)
        check("a part of You that can't be read is left out, and the rest still comes", less.status_code == 200
              and "training" not in less.json() and "goalRace" not in less.json() and less.json().get("providers"), less.text[:200])
    finally:
        native._you_training, native._you_goal = real
    check("an order naming an unknown source is refused",
          client.post("/app/api/v1/connections/priority", headers=auth, json={"order": ["strava"]}).status_code == 400)
    check("the order saves", client.post("/app/api/v1/connections/priority", headers=auth, json={"order": ["garmin"]}).json() == {"ok": True})
    r = client.post("/app/api/v1/connections/keep-apart", headers=auth, json={"pairs": [["880001", "880002"]]})
    check("pairs kept apart save", r.status_code == 200)
    check("and come back on the view", client.get("/app/api/v1/connections", headers=auth).json().get("keptApart") == [["880001", "880002"]])
    check("too many pairs are refused", client.post("/app/api/v1/connections/keep-apart", headers=auth,
                                                     json={"pairs": [["a", "b"]] * 201}).status_code == 400)
    client.post("/app/api/v1/connections/request", headers=auth, json={"device": "COROS Pace 3"})
    client.post("/app/api/v1/connections/request", headers=auth, json={"device": "coros pace 3"})
    check("a device asked for is kept once, as typed", client.get("/app/api/v1/connections", headers=auth).json().get("coming") == ["COROS Pace 3"])
    requested = posted("native_device_requested")
    said = (requested[-1]["properties"] if requested else {})
    check("and counted as the maker only, never the words typed", said.get("device") == "coros"
          and not {k for k in said if not k.startswith("$")} - {"device", "account"}, str(said)[:300])
    client.post("/app/api/v1/connections/request", headers=auth, json={"device": "me@example.test knee hurts"})
    requested = posted("native_device_requested")
    said = (requested[-1]["properties"] if requested else {})
    check("free text that names no device counts as other, and none of it goes to analytics",
          said.get("device") == "other" and "me@" not in json.dumps(said) and "knee" not in json.dumps(said),
          str(said)[:300])
    check("device names map to a fixed list", native.device_kind("Apple Watch Ultra") == "apple_health"
          and native.device_kind("Polar  Vantage V3") == "polar" and native.device_kind("Health Connect") == "health_connect"
          and native.device_kind("") == "other")
    r = client.get("/app/api/v1/glance", headers=auth)
    check("a route not built yet is a 404 the app reads as not available", r.status_code == 404 and r.json().get("error"))


def _same(a: Any, b: Any) -> str:
    """Where two payloads differ, top-level keys only, for a failing check's detail."""
    if not (isinstance(a, dict) and isinstance(b, dict)):
        return f"{str(a)[:150]} != {str(b)[:150]}"
    return str({k: (str(a.get(k))[:80], str(b.get(k))[:80]) for k in set(a) | set(b) if a.get(k) != b.get(k)})[:400]


def plus_removed_checks(client: TestClient, auth: dict) -> None:
    """Plus is gone (3 Dec 2026): nothing is locked for anyone, and the clients from before still unlock.

    This runner has never paid (nothing could be bought). (a) `plus=1`, still sent by native builds up to the
    restyle, is accepted and changes nothing. (b) Everything that was ever a Plus feature or behind a Plus
    lock is answered in full. (c) The two fields older native builds read to decide whether to unlock still
    say unlocked (native.LEGACY_ENTITLEMENT, chat_pilot.LEGACY_UNLOCKED)."""
    from garmin_mcp import chat_pilot

    # Read once first, so both reads below see the whole of Garmin's plan (its later weeks come a few a call).
    client.get("/app/api/v1/plan", headers=auth)
    for path in ("today", "plan", f"plan/week?start={MONDAY.isoformat()}", "runs", "connections"):
        sep = "&" if "?" in path else "?"
        plain = client.get(f"/app/api/v1/{path}", headers=auth)
        plus = client.get(f"/app/api/v1/{path}{sep}plus=1", headers=auth)
        check(f"(a) {path}: plus=1 answers exactly as without it", plain.status_code == plus.status_code == 200
              and plain.json() == plus.json(), _same(plain.json(), plus.json()))
    plain = client.get("/app/api/v1/plan?coach=1", headers=auth)
    plus = client.get("/app/api/v1/plan?coach=1&plus=1", headers=auth)
    check("(a) and with the Coach asked for, as the restyle's app used to ask (coach=1&plus=1)",
          plain.status_code == plus.status_code == 200 and plain.json() == plus.json(), _same(plain.json(), plus.json()))
    base = client.get("/app/api/v1/plan", headers=auth).json()
    for value in ("0", "true", "yes", ""):
        r = client.get(f"/app/api/v1/plan?plus={value}", headers=auth)
        check(f"(a) plus={value!r} is accepted the same way", r.status_code == 200 and r.json() == base,
              _same(r.json(), base))

    plan = client.get("/app/api/v1/plan", headers=auth).json()
    trends = plan.get("trends") or {}
    check("(b) the load chart (once drawn under a Plus lock in Trends) is there for a runner who never paid",
          len((trends.get("load") or {}).get("weeks") or []) == 10, json.dumps(trends.get("load"))[:200])
    check("(b) the race prediction is there", bool(trends.get("prediction")), json.dumps(trends.get("prediction"))[:200])
    check("(b) the whole block is there: phases and every week", bool((plan.get("block") or {}).get("phases"))
          and len(plan.get("weeks") or []) == 5, json.dumps(plan.get("block"))[:200])
    check("(b) no answer carries a lock, a paywall, a trial or a Plus flag", not any(
        k in json.dumps(client.get(f"/app/api/v1/{path}", headers=auth).json())
        for path in ("today", "plan", "runs", "connections")
        for k in ('"locked"', '"paywall"', '"trial"', '"plus"', '"entitlement"')))
    later = client.get(f"/app/api/v1/plan/week?start={(MONDAY + timedelta(weeks=6)).isoformat()}&count=2", headers=auth)
    check("(b) weeks further ahead open too", later.status_code == 200 and len(later.json().get("weeks") or []) == 2,
          later.text[:160])
    r = client.post("/app/api/v1/plan/propose", headers=auth, json={"kind": "easier"})
    check("(b) changing the plan is open", r.status_code == 200 and "error" not in r.json(), r.text[:160])

    r = client.get("/app/api/v1/entitlements", headers=auth)
    got = r.json()
    check("(c) entitlements still answers, unlocked for good: tier plus, no end, from the server, nothing to renew",
          r.status_code == 200 and got.get("tier") == "plus" and got.get("expires_at") is None
          and got.get("source") == "server" and got.get("will_renew") is False and got.get("product_id") is None, str(got))
    check("(c) and says it is deprecated", got.get("deprecated") is True and got == native.LEGACY_ENTITLEMENT, str(got))
    check("(c) the same for every runner and every ask", client.get("/app/api/v1/entitlements?plus=1", headers=auth).json() == got)
    feats = client.get("/app/api/features", headers=auth).json()
    check("(c) /app/api/features still says plus: true, for someone without the Coach",
          feats.get("plus") is True and chat_pilot.LEGACY_UNLOCKED == {"plus": True}, str(feats))
    real = chat_pilot.enabled_for
    chat_pilot.enabled_for = lambda token: True
    try:
        feats = client.get("/app/api/features", headers=auth).json()
    finally:
        chat_pilot.enabled_for = real
    check("(c) and for someone with it, beside chat and coach", feats.get("plus") is True and feats.get("chat") is True,
          str(feats))


def reconnect_checks(client: TestClient, auth: dict) -> None:
    real = server_mod.get_plan

    async def gone(*_a, **_k):
        return {"error": hosted.RECONNECT_HINT}

    server_mod.get_plan = gone
    try:
        r = client.get("/app/api/v1/plan", headers=auth)
        check("Garmin's sign-in gone is 409 reconnect_needed, naming Garmin",
              r.status_code == 409 and r.json().get("code") == "reconnect_needed" and r.json().get("provider") == "Garmin",
              f"{r.status_code} {r.text[:120]}")
    finally:
        server_mod.get_plan = real
    real_acts = DEMO.get_activities_by_date

    def refused(*_a):
        raise session_mod.GarminAuthError(hosted.RECONNECT_HINT)

    DEMO.get_activities_by_date = refused
    # What Garmin said is kept in the SQLite cache too (garmin_cache.py): gone, as after a write.
    from garmin_mcp import garmin_cache
    garmin_cache.forget(store.load_oauth_token(auth["Authorization"][7:], "access")["subject"])
    try:
        # Pulled to refresh: nothing remembered answers for it.
        r = client.get("/app/api/v1/connections", headers={**auth, "X-Daash-Fresh": "1"})
        check("Connections shows Garmin as Reconnect", r.status_code == 200
              and r.json()["providers"][0]["state"] == "reconnect", r.text[:200])
        r = client.post("/app/api/v1/onboarding/import", headers=auth, json={})
        check("and an import Garmin turns away is 409 reconnect_needed", r.status_code == 409
              and r.json().get("code") == "reconnect_needed", f"{r.status_code} {r.text[:120]}")
    finally:
        DEMO.get_activities_by_date = real_acts


def new_runner_checks(client: TestClient, auth: dict) -> None:
    """A runner with nothing on Garmin onboards in the app and sends week 1: the plan stays the whole plan."""
    from garmin_mcp import garmin_cache
    kept = list(DEMO.scheduled)
    DEMO.scheduled = []
    garmin_cache.forget(store.load_oauth_token(auth["Authorization"][7:], "access")["subject"])
    try:
        found = client.post("/app/api/v1/onboarding/import", headers=auth, json={}).json()
        race = TODAY + timedelta(weeks=16, days=6 - TODAY.weekday())
        goal = {"kind": "race", "name": "Spring half", "date": race.isoformat(), "km": 21.1, "target": "1:45:00"}
        reveal = client.post("/app/api/v1/onboarding/plan", headers=auth,
                             json={"answers": found["answers"], "basis": found["basis"], "goal": goal}).json()
        weeks = sum(p["weeks"] for p in reveal.get("phases") or [])
        sent = [client.post("/app/api/v1/watch/ops", headers=auth, json={
            "id": f"ob-new@1:{i}", "kind": "add", "session_id": w["id"], "date": w["date"], "workout": w["workout"]}).status_code
            for i, w in enumerate(reveal.get("week1") or [])]
        check("a new runner's week 1 goes to Garmin", sent and all(c == 200 for c in sent), str(sent))
        plan = client.get("/app/api/v1/plan", headers=auth).json()
        block = plan.get("block") or {}
        check("with week 1 on Garmin, the block is still the whole plan to the goal race",
              block.get("totalWeeks") == weeks and block.get("raceDate") == f"{native.DAYS[race.weekday()]} {native.short_date(race)}"
              and block.get("title") == f"{weeks} weeks to Spring half" and len(block.get("phases") or []) == len(reveal["phases"]),
              json.dumps(block)[:300])
        this = next((w for w in plan.get("weeks") or [] if w["start"] == MONDAY.isoformat()), {})
        check("this week keeps its number and phase", this.get("number") == 1 and this.get("title") == f"Week 1 of {weeks} · {reveal['phases'][0]['label']}",
              str(this.get("title")))
        today = client.get("/app/api/v1/today", headers=auth).json()
        check("Today counts the weeks of the plan and heads it with the goal race",
              f"Week 1 of {weeks}" in (today.get("kicker") or []) and str(today.get("title", "")).startswith("Spring half in"),
              f"{today.get('kicker')} {today.get('title')}")
    finally:
        DEMO.scheduled = kept
        garmin_cache.forget(store.load_oauth_token(auth["Authorization"][7:], "access")["subject"])



def no_history_checks(client: TestClient, auth: dict) -> None:
    """A runner with no run in the last weeks and nothing on Garmin's calendar still gets their stored plan."""
    from garmin_mcp import garmin_cache

    subject = store.load_oauth_token(auth["Authorization"][7:], "access")["subject"]

    def forget_garmin() -> None:
        garmin_cache.forget(subject)
        for held in list(hosted._SESSIONS.values()):
            held.forget()

    found = client.post("/app/api/v1/onboarding/import", headers=auth, json={}).json()
    race = MONDAY + timedelta(weeks=18, days=6)
    goal = {"kind": "race", "name": "Spring half", "date": race.isoformat(), "km": 21.1, "target": "1:45:00"}
    tue = {**auth, native.TODAY_HEADER: (TODAY + timedelta(days=1)).isoformat()}
    reveal = client.post("/app/api/v1/onboarding/plan", headers=tue,
                         json={"answers": found["answers"], "basis": found["basis"], "goal": goal})
    kept_runs, kept_scheduled = dict(DEMO.demo_activities), list(DEMO.scheduled)
    DEMO.demo_activities, DEMO.scheduled = {}, []
    forget_garmin()
    try:
        check("the plan is made for a runner with no history", reveal.status_code == 200, reveal.text[:120])
        today = client.get("/app/api/v1/today", headers=tue)
        plan = client.get("/app/api/v1/plan", headers=tue)
        check("with no run in four weeks and nothing scheduled, Today and Plan answer, not 502",
              today.status_code == 200 and plan.status_code == 200, f"{today.status_code} {plan.status_code} {today.text[:120]}")
        start = (MONDAY + timedelta(weeks=1)).isoformat()
        check("and they carry the stored plan and when it starts",
              today.status_code == 200 and plan.status_code == 200
              and plan.json().get("plan", {}).get("start") == start
              and (today.json().get("planStart") or {}).get("date") == start,
              json.dumps(today.json().get("planStart"))[:200])
    finally:
        DEMO.demo_activities, DEMO.scheduled = kept_runs, kept_scheduled
        forget_garmin()


def _steps_on_garmin(upload: dict) -> list:
    return [st for seg in upload.get("workoutSegments") or [] for st in seg["workoutSteps"]]


def _load_weeks(plan: dict) -> dict:
    return {w["starts"]: w for w in plan["trends"]["load"]["weeks"]}


def plan_truth_checks(client: TestClient, auth: dict) -> None:
    """Milestone 14: one plan object on every screen, the phone's own date, a plan that starts in a
    later week, a load band that only ever warns about the runner's own changes, and workouts
    checked whole and written exactly as the confirm sheet lists them."""
    from garmin_mcp import coach_lines, garmin_cache
    from garmin_mcp.domain import onboarding as onboarding_engine

    subject = store.load_oauth_token(auth["Authorization"][7:], "access")["subject"]

    def forget_garmin() -> None:
        # The calendar is changed behind the server's back here: what it remembers of it goes too.
        garmin_cache.forget(subject)
        for held in list(hosted._SESSIONS.values()):
            held.forget()

    kept = list(DEMO.scheduled)
    DEMO.scheduled = []
    forget_garmin()
    fixtures = json.loads((ROOT / "garmin_mcp" / "domain" / "fixtures" / "workouts.json").read_text())["cases"]
    sessions = {c["key"]: c for c in fixtures["sessions"]}
    try:
        # -- the phone's own date ------------------------------------------------------------
        tuesday = TODAY + timedelta(days=1)
        tue = {**auth, native.TODAY_HEADER: tuesday.isoformat()}
        check("today is the phone's own date when it says one", client.get("/app/api/v1/today", headers=tue).json()["date"]
              == tuesday.isoformat() and client.get("/app/api/v1/plan", headers=tue).json()["today"] == tuesday.isoformat())
        for said, why in (((TODAY + timedelta(days=7)).isoformat(), "a week off"), ("tomorrow", "not a date"),
                          ((TODAY - timedelta(days=2)).isoformat(), "two days behind")):
            got = client.get("/app/api/v1/today", headers={**auth, native.TODAY_HEADER: said}).json()["date"]
            check(f"a date {why} is not believed: the person's own clock stands", got == TODAY.isoformat(), got)
        check("with no date sent, the person's own clock", client.get("/app/api/v1/today", headers=auth).json()["date"] == TODAY.isoformat())

        # -- one plan object, made on a Tuesday: the plan starts next Monday ---------------------
        found = client.post("/app/api/v1/onboarding/import", headers=auth, json={}).json()
        basis = {**found["basis"], "raceKm": 10.0, "raceSeconds": 2700.0, "raceDate": None, "assumed": False}
        race = MONDAY + timedelta(weeks=18, days=6)            # a Sunday
        goal = {"kind": "race", "name": "City Marathon", "date": race.isoformat(), "km": 42.195, "target": "3:45"}
        uploads = len(DEMO.uploaded)
        reveal = client.post("/app/api/v1/onboarding/plan", headers=tue,
                             json={"answers": found["answers"], "basis": basis, "goal": goal}).json()
        one = reveal.get("plan") or {}
        start = MONDAY + timedelta(weeks=1)
        check("the reveal carries the plan object: its id, weeks, phases, start, race day, peak and predicted time",
              one.get("id") and one["start"] == start.isoformat() and one["weeks"] == sum(p["weeks"] for p in reveal["phases"])
              and one["raceDate"] == race.isoformat() and one["currentWeek"] == 0 and one["peakKm"] == reveal["peakKm"]
              and one["predicted"] == reveal["predicted"] and one["target"] == reveal["target"] == "3:45", json.dumps(one)[:300])
        check("the race's weekday is its own date's: a Sunday race says Sunday, on the reveal and in the plan object",
              one["raceDay"] == f"Sun {race.day} {native.MONTHS[race.month - 1]}" and reveal["title"] == f"City Marathon, {one['raceDay']}",
              f"{one.get('raceDay')} {reveal.get('title')}")
        plan = client.get("/app/api/v1/plan", headers=tue).json()
        today = client.get("/app/api/v1/today", headers=tue).json()
        def bare(x: dict) -> dict:
            """The plan object without `source`, which Plan and Today add (the reveal is the plan's own words)."""
            return {k: v for k, v in (x or {}).items() if k != "source"}

        check("Plan and Today give the same plan object as the reveal, field for field (and say whose plan it is)",
              bare(plan.get("plan")) == one and bare(today.get("plan")) == one
              and plan["plan"]["source"] == today["plan"]["source"] == "daash",
              str({k: (one.get(k), (plan.get("plan") or {}).get(k), (today.get("plan") or {}).get(k)) for k in one
                   if not (plan.get("plan") or {}).get(k) == (today.get("plan") or {}).get(k) == one[k]}))
        block = plan["block"]
        check("Block is drawn from it: the weeks, the race's own day, each phase, the peak",
              block["totalWeeks"] == one["weeks"] and block["raceDate"] == one["raceDay"] and block["currentWeek"] == 0
              and block["title"] == f"{one['weeks']} weeks to City Marathon"
              and [(p["name"], p["from"], p["to"], p["starts"]) for p in block["phases"]]
              == [(p["name"], p["from"], p["to"], p["starts"]) for p in one["phases"]]
              and block["peak"] == f"Peak week {one['peakWeek']} · {one['peakKm']} km" and block["now"] == f"Starts {one['startLabel']}",
              json.dumps(block)[:300])
        said = plan["trends"]["prediction"]
        check("Trends' prediction is the plan object's, written one way (3:20, not 3:20:07), from the race the runner confirmed",
              said and said["today"] == one["predicted"] and said["target"] == one["target"] and said["todaySeconds"] == one["predictedSeconds"]
              and said["targetSeconds"] == 13500 and all(len(t.split(":")) == 2 for t in (said["today"], said["target"]))
              and said["basis"] == "From your 10K of 45:00" and said["race"] == "City Marathon", json.dumps(said))
        later = client.get("/app/api/v1/plan", headers=auth).json()["plan"]
        check("asked on another day, the same plan: only the day asked on can differ",
              {**bare(later), "currentWeek": 0} == {**one, "currentWeek": 0})

        # -- the plan starts in a later week: Today says so and offers this week -----------------
        starts = today.get("planStart") or {}
        fill = starts.get("fill") or []
        check("Today says when the plan starts", starts.get("date") == start.isoformat() and starts.get("label") == one["startLabel"]
              and today["title"] == f"Week 1 starts {one['startLabel']}" and today["session"] is None,
              json.dumps([starts, today["title"], today["session"]])[:400])
        check("and offers this week from today on: week 1's own days, as sessions the watch can take",
              fill and all(tuesday.isoformat() <= x["date"] < start.isoformat() and x["id"] == f"fill-{x['date']}"
                           and workout_rules.validate(x["workout"], strict=True) == [] and x["type"] in ("easy", "long")
                           for x in fill), json.dumps(fill)[:300])
        monday_fill = (client.get("/app/api/v1/today", headers=auth).json().get("planStart") or {}).get("fill") or []
        check("asked on Monday, Monday is offered too", len(monday_fill) >= len(fill) and monday_fill[-1] == fill[-1]
              and all(x["date"] >= TODAY.isoformat() for x in monday_fill))
        check("offering it wrote nothing to Garmin", len(DEMO.uploaded) == uploads and DEMO.scheduled == [])
        first = fill[0]
        r = client.post("/app/api/v1/watch/ops", headers=tue, json={
            "id": f"fill:{MONDAY.isoformat()}@1:0", "kind": "add", "session_id": first["id"], "date": first["date"],
            "workout": first["workout"]})
        made = DEMO.uploaded[max(DEMO.uploaded)]
        check("a confirmed fill goes to Garmin as the steps it listed",
              r.status_code == 200 and r.json() == {"synced": False} and len(DEMO.uploaded) == uploads + 1
              and _steps_on_garmin(made) == workout_rules.garmin_steps(first["workout"]["steps"]), r.text[:160])
        again = (client.get("/app/api/v1/today", headers=tue).json().get("planStart") or {}).get("fill") or []
        check("and a day that now has its session isn't offered again", first["date"] not in [x["date"] for x in again]
              and len(again) == len(fill) - 1, str([x["date"] for x in again]))

        # -- the band is the plan of record's: a plan nobody changed never warns -------------------
        for headers, when in ((auth, "the day it's made"), (tue, "the next day")):
            got = client.get("/app/api/v1/plan", headers=headers).json()["trends"]["load"]
            check(f"a fresh plan has no load warning and no week to trim, {when}",
                  got["warning"] is None and not any(w["over"] or w["trim"] or w["edited"] for w in got["weeks"])
                  and all("edited" in w for w in got["weeks"]), json.dumps(got)[:300])
        week1 = _load_weeks(plan)[start.isoformat()]
        built = native._built(native_person(), store.native_plan(native_person()))
        record = onboarding_engine.week_loads(built, onboarding_engine.easy_range(basis))[0]
        check("week 1's band is drawn round the plan as the generator made it",
              (week1["low"], week1["high"]) == (record["low"], record["high"]) and week1["low"] <= week1["load"] <= week1["high"]
              and week1["number"] == 1, f"{week1} {record}")
        check("sending the plan's own week, or filling the days before it, isn't a change to it",
              store.native_prefs(native_person()).get("edited") in (None, {}))

        # -- workouts: checked whole, refused with the fix, written as the sheet lists them --------
        w1 = reveal["week1"][0]
        uploads = len(DEMO.uploaded)
        for key, message in (("rep_3_no_pace", "Set a pace for rep 3."), ("no_end","Set a length for the reps."),
                             ("pace_and_hr", "Rep 1 has a pace and a heart rate. Keep one."),
                             ("unreadable_pace", "The reps' pace isn't readable. Use min:sec per km, like 4:05."),
                             ("nested_repeat", "Daash can't send repeats inside repeats yet.")):
            bad = next(c for c in fixtures["validation"] if c["key"] == key)["workout"]
            day = (start + timedelta(weeks=7, days=2)).isoformat()
            r = client.post("/app/api/v1/watch/ops", headers=auth, json={
                "id": f"build:new:{day}@7:{key}", "kind": "add", "session_id": f"new-{key}".replace("_", "-"), "date": day,
                "workout": bad})
            check(f"an unsendable workout ({key}) is refused with the one thing to fix, and nothing is written",
                  r.status_code == 200 and r.json() == {"refused": message} and len(DEMO.uploaded) == uploads, r.text[:160])
        check("a refused workout leaves no half-made session on the calendar",
              not [x for x in DEMO.scheduled if x["date"] == (start + timedelta(weeks=7, days=2)).isoformat()
                   and "Pyramid" not in str(x.get("title"))])
        sent = {}
        for i, (key, c) in enumerate(sessions.items()):
            day = (start + timedelta(weeks=8, days=i)).isoformat()
            before = set(DEMO.uploaded)
            # The app sends what its confirm sheet listed: the received form. The authored form
            # must come out the same, so an older app can't write something else.
            body = c["received"] if i % 2 else c["workout"]
            r = client.post("/app/api/v1/watch/ops", headers=auth, json={
                "id": f"build:new:{day}@8:{i}", "kind": "add", "session_id": f"new-{i}", "date": day, "workout": body})
            new = [DEMO.uploaded[k] for k in DEMO.uploaded if k not in before]
            sent[key] = r.status_code == 200 and len(new) == 1 and _steps_on_garmin(new[0]) == _steps_on_garmin(c["garmin"]) \
                and new[0].get("workoutName") == c["received"]["name"] and workout_rules.from_garmin(new[0]) == c["received"]
        check(f"all {len(sessions)} fixture sessions go to Garmin exactly as the confirm sheet lists them, and read back the same",
              len(sent) >= 15 and all(sent.values()), str([k for k, ok in sent.items() if not ok]))
        check("a single op never writes more than its one workout", len(DEMO.uploaded) == uploads + len(sessions))

        # -- the session as daash.workout.v1 on Plan ---------------------------------------------
        plan = client.get("/app/api/v1/plan", headers=tue).json()
        shown = [x for w in plan["weeks"] for d in w["days"] for x in d["sessions"]]
        stored_one = next(x for x in shown if x["id"] == w1["id"])
        check("a planned session carries its workout in the form the watch gets",
              stored_one["detail"]["workout"] == workout_rules.received(w1["workout"])
              and stored_one["detail"]["workout"]["steps"] != w1["workout"]["steps"], json.dumps(stored_one["detail"].get("workout"))[:200])
        filled = next((x for x in shown if x["date"] == first["date"] and x["id"].startswith("g")), None)
        check("and one already on Garmin reads back as what was sent",
              filled is not None and filled["detail"]["workout"]["steps"] == first["workout"]["steps"]
              and filled["detail"]["workout"]["name"] == filled["title"], json.dumps(filled)[:300])
        check("a week's distance is one number on Today, the Week tab and Block",
              f"of {today['week']['plannedKm']} km" in next(w for w in client.get("/app/api/v1/plan", headers=tue).json()["weeks"]
                                                           if w["start"] == MONDAY.isoformat())["summary"]
              or today["week"]["plannedKm"] == 0)

        # -- "Trim week N" is only for the runner's own change -----------------------------------
        big = sessions["race_pace_blocks"]["received"]
        day = (start + timedelta(days=3)).isoformat()
        r = client.post("/app/api/v1/watch/ops", headers=auth, json={
            "id": f"build:new:{day}@9:0", "kind": "add", "session_id": "new-big", "date": day, "workout": big})
        check("a workout the runner builds into week 1 is sent", r.status_code == 200 and r.json() == {"synced": False}, r.text[:120])
        edited = store.native_prefs(native_person()).get("edited") or {}
        check("and that week is remembered as changed", start.isoformat() in edited, str(edited))
        after = client.get("/app/api/v1/plan", headers=tue).json()
        weeks = _load_weeks(after)
        flagged = [w for w in weeks.values() if w["over"] or w["trim"]]
        check("the changed week, now above the plan's band, is the one week offered a trim",
              [(w["starts"], w["trim"], w["edited"]) for w in flagged] == [(start.isoformat(), "Trim week 1", True)]
              and (weeks[start.isoformat()]["low"], weeks[start.isoformat()]["high"]) == (record["low"], record["high"])
              and after["trends"]["load"]["warning"] == "Week 1 sits above its band since your changes.",
              f"{flagged} {after['trends']['load']['warning']}")
        r = client.post("/app/api/v1/plan/propose", headers=tue, json={"kind": "trim", "week": start.isoformat()})
        check("and the trim is a proposal for that week, nothing written",
              r.status_code == 200 and r.json().get("ops") and all(o["date"] >= start.isoformat() for o in r.json()["ops"]),
              r.text[:200])

        # -- a plan with no race has no race day ---------------------------------------------------
        fit = client.post("/app/api/v1/onboarding/plan", headers=auth, json={"answers": found["answers"], "basis": basis}).json()
        fplan = client.get("/app/api/v1/plan", headers=auth).json()
        check("a fitness plan has no race day anywhere: none is worked out from its last week",
              fit["plan"]["raceDate"] is None and fit["plan"]["raceDay"] is None and fplan["block"]["raceDate"] == ""
              and fplan["block"]["title"] == f"{fit['plan']['weeks']} weeks of training" and fplan["trends"]["prediction"] is None
              and bare(fplan["plan"]) == fit["plan"], json.dumps(fplan["block"])[:200])
        check("a new plan starts with no week marked as changed", not store.native_prefs(native_person()).get("edited"))
        ftoday = client.get("/app/api/v1/today", headers=auth).json()
        check("and a plan that starts this week has no start to announce",
              fit["plan"]["start"] == MONDAY.isoformat() and "planStart" not in ftoday and ftoday["plan"]["currentWeek"] == 1)

        # -- the Coach's lines lead with the reason ---------------------------------------------
        check("a Coach line that opens with \"Your call\" is not shown",
              "style" in coach_lines.findings("today", "Your call. Sleep was short and HRV is low.", {})
              and "style" in coach_lines.findings("today", "It's your call, sleep was short.", {})
              and coach_lines.findings("today", "Sleep was short and HRV is low.", {}) == [])
        check("and the rule is in what the model is told, under a new version so old lines aren't served",
              'Never open with "Your call"' in coach_lines.SYSTEM and coach_lines.PROMPT_VERSION == "coach-lines-2")
    finally:
        DEMO.scheduled = kept
        forget_garmin()


def remove_plan_checks(client: TestClient, auth: dict) -> None:
    """Remove this plan (GET/POST /plan/remove): remove_plan for every plan Daash made, from today on, and the
    plan the app keeps; never a recorded run, a session Daash didn't make, or anyone else's plan. Idempotent,
    honest about a calendar Daash can't change, and about a removal Garmin only half took."""
    from garmin_mcp import garmin_cache, training_plan

    subject = store.load_oauth_token(auth["Authorization"][7:], "access")["subject"]
    person = native_person()

    def forget_garmin() -> None:
        garmin_cache.forget(subject)
        for held in list(hosted._SESSIONS.values()):
            held.forget()

    def coded(items: list) -> list:
        # Every plan Daash made: the demo's HM and MAR, and the weeks the app's own plans sent earlier.
        return [s for s in items if training_plan.label_of(s.get("title"))]

    today_iso = TODAY.isoformat()
    kept_scheduled, kept_uploaded = [dict(s) for s in DEMO.scheduled], dict(DEMO.uploaded)
    kept_activities, kept_stored = dict(DEMO.demo_activities), store.native_plan(person)
    kept_prefs = store.native_prefs(person)
    real_unschedule = DEMO.unschedule_workout
    SENT.clear()
    try:
        # The calendar as it stands: the demo's two plans (HM running now, the marathon after it), a stored
        # plan made in the app, a workout the runner made themselves tomorrow, and someone else's stored plan.
        found = client.post("/app/api/v1/onboarding/import", headers=auth, json={}).json()
        goal = {"kind": "race", "name": "Spring half", "date": (MONDAY + timedelta(weeks=18, days=6)).isoformat(),
                "km": 21.1, "target": "1:45:00"}
        made = client.post("/app/api/v1/onboarding/plan", headers=auth,
                           json={"answers": found["answers"], "basis": found["basis"], "goal": goal})
        stored = store.native_plan(person)
        check("remove: the app keeps a plan of its own to remove", made.status_code == 200 and stored is not None,
              made.text[:120])
        own_id = DEMO.upload_workout({"workoutName": "My hill reps", "sportType": {"sportTypeKey": "running"}})["workoutId"]
        DEMO.schedule_workout(own_id, (TODAY + timedelta(days=1)).isoformat())
        store.save_native_plan("someone-else", {**stored, "label": "ZZ"})
        forget_garmin()

        ahead = [s for s in coded(DEMO.scheduled) if s["date"] >= today_iso]
        past = [s for s in coded(DEMO.scheduled) if s["date"] < today_iso]
        others = len([s for s in DEMO.scheduled if s["date"] >= today_iso and not training_plan.label_of(s.get("title"))])
        before = [dict(s) for s in DEMO.scheduled]
        unscheduled, deleted = len(DEMO.unscheduled), len(DEMO.deleted)
        r = client.get("/app/api/v1/plan/remove", headers=auth)
        preview = r.json()
        check("remove: the preview says exactly what would go, and that the runner's own workout stays",
              r.status_code == 200 and preview.get("removable") is True and preview.get("reason") is None
              and preview.get("calendarSessions") == len(ahead) and preview.get("notFromDaash") == others >= 1
              and preview.get("keptPast") == len(past) and preview.get("plannedSessions", 0) > 0
              and preview.get("from") == min(s["date"][:10] for s in ahead)
              and preview.get("to") == max(s["date"][:10] for s in ahead),
              f"{len(ahead)} {len(past)} {others} {json.dumps(preview)[:300]}")
        check("remove: the preview writes nothing and keeps nothing private in the answer",
              DEMO.scheduled == before and len(DEMO.unscheduled) == unscheduled and len(DEMO.deleted) == deleted
              and not [k for k in preview if k.startswith("_")])
        check("remove: a preview read isn't counted as Plan opened",
              not [e for e in posted("app_viewed") if e["properties"].get("screen") == "plan"])

        r = client.post("/app/api/v1/plan/remove", headers=auth, json={})
        check("remove: without the confirm nothing is removed", r.status_code == 400 and DEMO.scheduled == before
              and store.native_plan(person) is not None, f"{r.status_code} {r.text[:120]}")
        native._REMOVING[person] = time.time()
        r = client.post("/app/api/v1/plan/remove", headers=auth, json={"confirm": "remove"})
        native._REMOVING.pop(person, None)
        check("remove: a second removal while one is with Garmin is refused, not run twice",
              r.status_code == 409 and DEMO.scheduled == before, f"{r.status_code} {r.text[:120]}")

        # -- Garmin takes only part of it: said, and the plan the app keeps stays for the retry --------------
        refuse = {s["id"] for s in ahead[-3:]}

        def flaky(sid: int) -> dict:
            if int(sid) in refuse:
                raise RuntimeError("Garmin hiccup")
            return real_unschedule(sid)

        DEMO.unschedule_workout = flaky
        r = client.post("/app/api/v1/plan/remove", headers=auth,
                        json={"confirm": "remove", "label": "ZZ", "person": "someone-else"})
        half = r.json()
        left = [s for s in coded(DEMO.scheduled) if s["date"] >= today_iso]
        check("remove: a partial Garmin failure is a 200 that says what didn't come off",
              r.status_code == 200 and half.get("removed") is True and half.get("partial") is True
              and half.get("failedSessions") == len(refuse) and half.get("calendarSessions") == len(ahead) - len(refuse)
              and f"Garmin didn't remove {len(refuse)} sessions of {len(ahead)}" in half.get("message", ""),
              f"{len(ahead)} {json.dumps(half)[:400]}")
        check("remove: what Garmin refused is still on the calendar, and the plan the app keeps is kept for the retry",
              {s["id"] for s in left} == refuse and store.native_plan(person) is not None)
        DEMO.unschedule_workout = real_unschedule

        r = client.post("/app/api/v1/plan/remove", headers=auth, json={"confirm": "remove"})
        done = r.json()
        check("remove: trying again takes off the rest and the plan the app keeps",
              r.status_code == 200 and done.get("removed") is True and done.get("partial") is False
              and done.get("calendarSessions") == len(refuse) and done.get("plannedSessions", 0) > 0
              and done.get("message", "").startswith("Plan removed.") and "!" not in done.get("message", "")
              and store.native_plan(person) is None, json.dumps(done)[:300])
        check("remove: every Daash session from today on is off the calendar, and every past one stays",
              not [s for s in coded(DEMO.scheduled) if s["date"] >= today_iso]
              and [s["id"] for s in coded(DEMO.scheduled)] == [s["id"] for s in past])
        check("remove: recorded runs are untouched", DEMO.demo_activities == kept_activities)
        check("remove: the runner's own workout stays, scheduled and in the library",
              any(s["workoutId"] == own_id for s in DEMO.scheduled) and own_id in DEMO.uploaded and own_id not in DEMO.deleted)
        check("remove: only the caller's own plan: someone else's stored plan is untouched, whatever the body says",
              (store.native_plan("someone-else") or {}).get("label") == "ZZ")
        events = posted("native_plan_removed")
        check("remove: each removal is one native_plan_removed event, counts only",
              len(events) == 2 and all({k for k in e["properties"] if not k.startswith("$") and k != "account"}
                                       <= {"sessions", "planned", "partial", "failed"} for e in events) and events[0]["properties"].get("partial") is True,
              str([e["properties"] for e in events]))
        plan = client.get("/app/api/v1/plan", headers=auth).json()
        check("remove: Plan then has no plan", not plan.get("plan") and not (plan.get("block") or {}).get("totalWeeks"),
              json.dumps(plan.get("block"))[:200])
        ask = plan.get("askPlan") or {}
        check("remove: with no plan, Plan offers the assistant last used to build one, with a link that asks it",
              ask.get("assistant") in ("Claude", "ChatGPT")
              and ask.get("url", "").startswith(("https://claude.ai/new?q=", "https://chatgpt.com/?q=")), json.dumps(ask))
        today_ask = client.get("/app/api/v1/today", headers=auth).json().get("askPlan") or {}
        check("remove: and Today offers the same", today_ask == ask, json.dumps(today_ask))
        # Dec 26: with no plan and nothing ahead, what was done lately shows on both, as on the web app; only a run opens.
        check("remove: with a workout of their own still ahead, neither is the empty screen, so no recent list", "recent" not in plan)
        real_waiting = native._waiting
        native._waiting = lambda *a, **k: []
        try:
            lately = client.get("/app/api/v1/plan", headers=auth).json().get("recent") or {}
            today_lately = client.get("/app/api/v1/today", headers=auth).json().get("recent") or {}
        finally:
            native._waiting = real_waiting
        check("remove: with nothing ahead, Plan and Today list what was done lately", bool(lately.get("runs")) and len(lately["runs"]) <= 5
              and all(x.get("title") and x.get("type") for x in lately["runs"])
              and all("runId" not in x for x in lately["runs"] if x["type"] != "easy") and today_lately == lately, json.dumps(lately)[:300])

        # -- idempotent, and honest when what is left isn't Daash's -------------------------------------------
        unscheduled, deleted = len(DEMO.unscheduled), len(DEMO.deleted)
        r = client.post("/app/api/v1/plan/remove", headers=auth, json={"confirm": "remove"})
        again = r.json()
        check("remove: asked again, nothing is removed and it says the sessions left aren't Daash's (a Garmin Coach plan)",
              r.status_code == 200 and again.get("removed") is False and again.get("reason") == "not_daash"
              and again.get("message") == native.NOT_FROM_DAASH and len(DEMO.unscheduled) == unscheduled
              and len(DEMO.deleted) == deleted, json.dumps(again)[:300])
        preview = client.get("/app/api/v1/plan/remove", headers=auth).json()
        check("remove: and the preview says Remove isn't offered", preview.get("removable") is False
              and preview.get("reason") == "not_daash" and preview.get("notFromDaash") == others, json.dumps(preview)[:200])
        DEMO.scheduled = [s for s in DEMO.scheduled if s["date"] < today_iso]
        forget_garmin()
        r = client.post("/app/api/v1/plan/remove", headers=auth, json={"confirm": "remove"})
        check("remove: with nothing left at all, an honest nothing to remove",
              r.status_code == 200 and r.json().get("removed") is False and r.json().get("reason") == "none"
              and r.json().get("message") == native.NOTHING_TO_REMOVE, r.text[:200])

        # -- a Garmin-led calendar Daash didn't make: nothing removed, said ----------------------------------
        DEMO.scheduled = [{**s, "title": training_plan.strip_tag(s["title"]).strip()} for s in kept_scheduled]
        before = [dict(s) for s in DEMO.scheduled]
        forget_garmin()
        r = client.post("/app/api/v1/plan/remove", headers=auth, json={"confirm": "remove"})
        check("remove: a plan Daash didn't make (Garmin Coach) is never removed, and the answer says so",
              r.status_code == 200 and r.json().get("removed") is False and r.json().get("reason") == "not_daash"
              and DEMO.scheduled == before, r.text[:200])

        # -- Garmin failing before anything came off: the usual retryable error; signed out: reconnect -------
        DEMO.scheduled = [dict(s) for s in kept_scheduled]
        before = [dict(s) for s in DEMO.scheduled]
        forget_garmin()

        def down(sid: int) -> dict:
            raise session_mod.GarminError("Garmin 503")

        DEMO.unschedule_workout = down
        r = client.post("/app/api/v1/plan/remove", headers=auth, json={"confirm": "remove"})
        check("remove: Garmin down before anything came off is a 502 worth retrying, nothing changed",
              r.status_code == 502 and DEMO.scheduled == before, f"{r.status_code} {r.text[:120]}")

        def signed_out(sid: int) -> dict:
            raise session_mod.GarminAuthError(hosted.RECONNECT_HINT)

        DEMO.unschedule_workout = signed_out
        forget_garmin()
        r = client.post("/app/api/v1/plan/remove", headers=auth, json={"confirm": "remove"})
        check("remove: Garmin's sign-in gone is 409 reconnect_needed",
              r.status_code == 409 and r.json().get("code") == "reconnect_needed", f"{r.status_code} {r.text[:120]}")
    finally:
        DEMO.unschedule_workout = real_unschedule
        native._REMOVING.pop(person, None)
        DEMO.scheduled, DEMO.uploaded, DEMO.demo_activities = kept_scheduled, kept_uploaded, kept_activities
        if kept_stored:
            store.save_native_plan(person, kept_stored)
        else:
            store.delete_native_plan(person)
        store.save_native_prefs(person, kept_prefs)
        store.delete_native_plan("someone-else")
        forget_garmin()


def units_checks(client: TestClient, auth: dict) -> None:
    """Dec 5: a Garmin set to miles gets the native app's answers in miles. The sentences Daash writes say miles, the
    header says so, and every km figure the app draws from (distanceKm, kmLow...) stays km; a km person's answers
    are as they were, with the header saying km."""
    km_today = client.get("/app/api/v1/today", headers=auth)
    km_plan = client.get("/app/api/v1/plan", headers=auth)
    DEMO.unit_system = "statute_us"
    try:
        mi_today = client.get("/app/api/v1/today", headers=auth)
        mi_plan = client.get("/app/api/v1/plan", headers=auth)
        mi_run = client.get("/app/api/v1/runs/880001?detail=1", headers=auth)
        mi_err = client.get("/app/api/v1/runs/abc", headers=auth)
    finally:
        DEMO.unit_system = "metric"
    check("every native answer says its unit: km for a km person, mi for a miles one, errors too",
          [r.headers.get("X-Daash-Units") for r in (km_today, km_plan)] == ["km", "km"]
          and [r.headers.get("X-Daash-Units") for r in (mi_today, mi_plan, mi_run, mi_err)] == ["mi"] * 4,
          str([r.headers.get("X-Daash-Units") for r in (km_today, mi_today, mi_run, mi_err)]))
    km_s, mi_s = km_today.json()["session"], mi_today.json()["session"]
    check("Today's meta and legend are in miles for a miles person, and in km for a km person",
          " km" in km_s["meta"] and "/km" in km_s["meta"] and " mi" in mi_s["meta"] and "km" not in mi_s["meta"]
          and any(" km" in l for l in km_s["legend"]) and not any("km" in l for l in mi_s["legend"]) and any(" mi" in l for l in mi_s["legend"]),
          f"{km_s['meta']} / {mi_s['meta']} / {mi_s['legend']}")
    check("the session's title is its own name, as written, and its structure and watch are unchanged",
          mi_s["title"] == km_s["title"] and mi_s["structure"] == km_s["structure"] and mi_s["watch"] == km_s["watch"], mi_s["title"])
    flat = lambda r: [x for w in r.json()["weeks"] for d in w["days"] for x in d["sessions"]]
    km_rows, mi_rows = flat(km_plan), flat(mi_plan)
    check("Plan's row subtitles and summaries are in miles, the km figure beside them unchanged",
          [x["distanceKm"] for x in km_rows] == [x["distanceKm"] for x in mi_rows]
          and any(" km" in x["sub"] for x in km_rows) and not any("km" in x["sub"] for x in mi_rows) and any(" mi" in x["sub"] for x in mi_rows)
          and all("km" not in w["summary"] for w in mi_plan.json()["weeks"]) and any(" mi" in w["summary"] for w in mi_plan.json()["weeks"]),
          str([x["sub"] for x in mi_rows][:3]))

    def _same_targets(mi: list, km: list) -> bool:
        """The same targets step for step, repeats included. A pace range is still seconds per km,
        but for a miles person it is the mile clock turned back unrounded (BAR-108), so it sits
        within a second of the km person's whole seconds and lands on a whole second per mile."""
        if len(mi) != len(km):
            return False
        for a, b in zip(mi, km):
            ta, tb = a.get("target") or {}, b.get("target") or {}
            ra, rb = ta.get("range"), tb.get("range")
            if ta.get("kind") == "pace" and tb.get("kind") == "pace" and ra and rb:
                if {k: v for k, v in ta.items() if k != "range"} != {k: v for k, v in tb.items() if k != "range"}:
                    return False
                if any(abs(x - y) >= 1 for x, y in zip(ra, rb)):
                    return False
                if any(abs(x * 1.609344 - round(x * 1.609344)) > 0.01 for x in ra):
                    return False
            elif ta != tb:
                return False
            if not _same_targets(a.get("steps") or [], b.get("steps") or []):
                return False
        return True

    steps = [st for x in mi_rows if x.get("detail") for st in x["detail"]["steps"]]
    km_steps = [st for x in km_rows if x.get("detail") for st in x["detail"]["steps"]]
    check("the steps' lengths are in miles and their pace targets stay seconds per km, for the app to turn",
          any(st.get("name", "").endswith(" km") for st in km_steps) and steps and not any(st.get("name", "").endswith(" km") for st in steps)
          and any(st.get("name", "").endswith(" mi") for st in steps)
          and _same_targets(steps, km_steps), str(steps[:2]))
    now = (mi_plan.json().get("block") or {})
    check("the block's headline and peak are in miles, and its phase km stay km",
          "km" not in now.get("now", "km") and "km" not in now.get("peak", "km")
          and (km_plan.json().get("block") or {}).get("phases") == now.get("phases"), f"{now.get('now')} / {now.get('peak')}")
    detail = mi_run.json().get("detail") or {}
    check("the run screen's analysis is in miles as before: its unit and pace unit", detail.get("unit") == "mi" and detail.get("pace_unit") == "/mi",
          str({k: detail.get(k) for k in ("unit", "pace_unit")}))


def main() -> int:
    client = TestClient(hosted.build_app(), base_url="http://localhost")
    for path in ROUTES_GET:
        check(f"GET /app/api/v1/{path} needs a sign-in", client.get(f"/app/api/v1/{path}").status_code == 401)
    for path in ROUTES_POST:
        check(f"POST /app/api/v1/{path} needs a sign-in", client.post(f"/app/api/v1/{path}", json={}).status_code == 401)

    tokens = sign_in(client)
    auth = {"Authorization": f"Bearer {tokens.get('access_token', '')}", "X-Daash-Layout": "native"}
    check("the same token opens the web app's routes", client.get("/app/api/features", headers=auth).status_code == 200)
    r = client.post("/token", data={"grant_type": "refresh_token", "refresh_token": tokens.get("refresh_token", ""),
                                    "client_id": oauth.APP_CLIENT_ID})
    renewed = r.json()
    check("the refresh token renews the sign-in, rotated", r.status_code == 200 and renewed.get("access_token")
          and renewed.get("refresh_token") != tokens.get("refresh_token"), r.text[:120])
    auth["Authorization"] = f"Bearer {renewed.get('access_token', '')}"

    shape_checks(client, auth)
    units_checks(client, auth)
    viewed = [e for e in posted("app_viewed") if e["properties"].get("layout") == "native"]
    check("screens opened from the app count as app_viewed with layout native, named without v1",
          {e["properties"].get("screen") for e in viewed} >= {"today", "plan"}, str([e["properties"] for e in viewed][:3]))
    check("and carry no health values", all(not {"readiness", "sleep", "hrv", "decision", "km"} & set(e["properties"])
                                            for e in viewed))
    kst_checks(client)
    plus_removed_checks(client, auth)
    proposals = propose_checks(client, auth)
    watch_checks(client, auth, proposals["rest"])
    move_checks(client, auth)
    onboarding_checks(client, auth)
    week_route_checks(client, auth)
    adjust_checks(client, auth)
    coach_checks(auth)
    progress_checks(client, auth)
    runs_checks(client, auth)
    connections_checks(client, auth)
    reconnect_checks(client, auth)
    new_runner_checks(client, auth)
    plan_truth_checks(client, auth)
    remove_plan_checks(client, auth)
    no_history_checks(client, auth)

    web = client.get("/app/api/today", headers=auth)
    check("the web app's Today answers as before", web.status_code == 200 and "headline" in web.json(), web.text[:120])
    check("the web app's own files still serve", client.get("/app").status_code == 200)
    check("an unknown web API path is still the web app's 404",
          client.get("/app/api/nothing-here", headers=auth).status_code == 404)

    person = native_person()
    user_token = store.load_oauth_token(auth["Authorization"][7:], "access")["subject"]
    asyncio.run(hosted.forget_person(user_token, via="test"))
    check("deleting the account forgets the app's plan, sends and preferences",
          store.native_plan(person) is None and store.native_prefs(person) == {}
          and store.native_ops_accepted(person, ["builder-1@1:0"]) == {})

    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
