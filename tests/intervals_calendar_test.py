"""Workouts on an Intervals.icu-only account's calendar (garmin_mcp/providers/intervals_calendar.py).

Runs against the stand-in Intervals.icu of tests/intervals_test.py, with a
calendar added (events: bulk upsert on external_id, list by day, delete).
Made-up data, nothing reaches the internet.

What has to hold:
- Garmin's workout shape becomes Intervals.icu workout text: times as 15m/1m30s,
  distances as km or mtr (never "m", which is minutes), paces fast-slow /km Pace,
  bpm and watts ranges, "Nx" repeats, Press lap for lap-button steps, warm-up
  and cool-down intensities, notes with numbers kept off the step lines;
- create_workout with a date: kept in Daash with a numeric id, one WORKOUT event
  on Intervals.icu with that text, type Run, the day, an external_id; the answer
  says it's on the Intervals.icu calendar (not "Garmin Connect");
- scheduling it again on the same day is the same event (upsert); list_workouts,
  get_workout read it back; unschedule by date deletes the event and says which
  workout to put back; update_workout re-sends the days it is on; delete_workout
  removes the workout and its events;
- a grant without CALENDAR:WRITE gets the sentence to sign in again, and nothing
  is written; zones and %FTP get a sentence asking for bpm and watts;
- the sign-up asks for CALENDAR:WRITE, Connect (from a Garmin account) still
  asks to read only; the workout tools are listed for the account; Garmin
  accounts are untouched;
- the app's Today, Plan, session and run screens for the account read its
  Intervals.icu calendar and runs: a done run marks its day and opens (its
  "i" id), a run off the plan shows as extra, nothing says "on your watch";
  Easier, its Undo and Not 100% (easy, lighter, swap) change the session on the
  Intervals.icu calendar and say so; the calendar's months are read once a
  couple of minutes and again after any write.

    .venv/bin/python tests/intervals_calendar_test.py
"""

from __future__ import annotations

import json
import sys
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests import intervals_test as base  # noqa: E402  (the stand-in Intervals.icu, settings and helpers)

import anyio  # noqa: E402

from garmin_mcp import hosted, official, providers, server, store, workouts  # noqa: E402
from garmin_mcp import session as session_mod  # noqa: E402
from garmin_mcp.providers import intervals, intervals_calendar  # noqa: E402

STAND_IN, check, failures = base.STAND_IN, base.check, base.failures
EVENTS: dict[int, dict] = {}
POSTED: list[list[dict]] = []
NEXT = [5000]

handler_get, handler_post, handler_delete = base.Handler.do_GET, base.Handler.do_POST, base.Handler.do_DELETE


def _body(self) -> object:
    return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")


ATHLETE = {"id": "i42", "coros_user_id": "c-1", "coros_upload_workouts": True,
           "sportSettings": [{"types": ["Ride"], "ftp": 250},
                             {"types": ["Run", "TrailRun"], "threshold_pace": 3.7037, "lthr": 172, "max_hr": 190,
                              "hr_zones": [138, 153, 162, 171, 181]}]}
PUSH_ERRORS: list[str] = []


def do_get(self):
    u = urlparse(self.path)
    if u.path == "/api/v1/athlete/0":
        STAND_IN.calls.append(("GET", u.path))
        return self._send(200, ATHLETE, {"X-RateLimit-Remaining": STAND_IN.remaining})
    if u.path != "/api/v1/athlete/0/events":
        return handler_get(self)
    STAND_IN.calls.append(("GET", u.path))
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    rows = [e for e in EVENTS.values() if q["oldest"] <= e["start_date_local"][:10] <= q["newest"]]
    return self._send(200, rows, {"X-RateLimit-Remaining": STAND_IN.remaining})


def do_post(self):
    u = urlparse(self.path)
    if u.path != "/api/v1/athlete/0/events/bulk":
        return handler_post(self)
    STAND_IN.calls.append(("POST", u.path))
    if self.headers.get("Authorization") != "Bearer tok-1":
        return self._send(401, {})
    if STAND_IN.mode == "no-calendar":
        return self._send(403, {"error": "Missing scope CALENDAR:WRITE"})
    events = _body(self)
    POSTED.append(events)
    upsert = parse_qs(u.query).get("upsert") == ["true"]
    out = []
    for e in events:
        found = next((x for x in EVENTS.values() if upsert and x.get("external_id") == e.get("external_id")), None)
        if found is None:
            NEXT[0] += 1
            found = {"id": NEXT[0]}
            EVENTS[NEXT[0]] = found
        found.update(e)
        out.append({**found, "push_errors": list(PUSH_ERRORS)})
    return self._send(200, out, {"X-RateLimit-Remaining": STAND_IN.remaining})


def do_delete(self):
    u = urlparse(self.path)
    if not u.path.startswith("/api/v1/athlete/0/events/"):
        return handler_delete(self)
    STAND_IN.calls.append(("DELETE", u.path))
    gone = EVENTS.pop(int(u.path.rsplit("/", 1)[1]), None)
    return self._send(200 if gone else 404, {} if gone else {"error": "Event not found"})


base.Handler.do_GET, base.Handler.do_POST, base.Handler.do_DELETE = do_get, do_post, do_delete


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


INTERVALS_RUN = [
    {"type": "warmup", "duration_seconds": 900},
    {"type": "repeat", "times": 5, "steps": [
        {"type": "interval", "distance_meters": 1000, "pace": "4:05"},
        {"type": "recovery", "until_lap": True}]},
    {"type": "interval", "duration_seconds": 600, "hr": [140, 150]},
    {"type": "cooldown", "distance_meters": 1500, "note": "easy jog"},
]


def text_checks() -> None:
    print("Garmin's shape to Intervals.icu workout text")
    model, _, _ = workouts.build_workout("5 x 1 km", "running", INTERVALS_RUN, "Easy pace 5:30-6:00 between.")
    text = intervals_calendar.to_icu_text(model.to_dict())
    lines = text.splitlines()
    check("warm-up: a time and its intensity", lines[0] == "- Warm up 15m intensity=warmup", text)
    check("a repeat: an Nx line, then its steps",
          "5x" in lines and lines[lines.index("5x") + 1] == "- 1km 4:00-4:10/km Pace", text)
    check("a lap-button recovery: Press lap, with a planned time",
          "- Press lap Recovery 2m intensity=rest" in lines, text)
    check("heart rate as a bpm range", "- 10m 140-150bpm" in lines, text)
    check("a note without numbers stays on the step; distances under 1 km never say m",
          "- Cool down easy jog 1.5km intensity=cooldown" in lines, text)
    check("the description follows the steps as plain text", text.endswith("Easy pace 5:30-6:00 between."), text)
    ride, _, _ = workouts.build_workout("Sweet spot", "cycling",
                                        [{"type": "interval", "duration_seconds": 5400, "power": [240, 260]}])
    check("a ride: watts and hours", intervals_calendar.to_icu_text(ride.to_dict()) == "- 1h30m 240-260w",
          intervals_calendar.to_icu_text(ride.to_dict()))
    swim, _, _ = workouts.build_workout("Swim", "swimming", [
        {"type": "interval", "distance_meters": 400, "stroke": "freestyle", "pace": "1:45"}])
    swum = intervals_calendar.to_icu_text(swim.to_dict())
    check("a swim: metres as mtr, the stroke named, its pace (numbers) under the steps, never on the line",
          swum.splitlines()[0] == "- Freestyle 400mtr" and "Step 1: 1:45 /100m" in swum, swum)
    check("Intervals.icu types", intervals_calendar.icu_type(ride.to_dict()) == "Ride"
          and intervals_calendar.icu_type(model.to_dict()) == "Run")


def forwarding_checks() -> None:
    print("does Intervals.icu send planned workouts on to the watch?")
    f = intervals.forwarding
    check("COROS connected and sending", f({"coros_user_id": "c", "coros_upload_workouts": True})
          == {"sends": ["COROS"], "off": []})
    off = f({"coros_user_id": "c", "coros_upload_workouts": False, "icu_garmin_training": False})
    check("COROS connected, the tick off: named", off == {"sends": [], "off": ["COROS"]}, str(off))
    step = intervals.forwarding_step(off)
    check("the step names Settings, Connections, the COROS box and the switch",
          "Settings" in step and "Connections" in step and "COROS box" in step and "Upload planned workouts" in step,
          step)
    check("nothing connected: says to connect the watch's app", "Connect your watch's app" in
          intervals.forwarding_step(f({})))
    check("sending, or unknown: no step", intervals.forwarding_step({"sends": ["Wahoo"], "off": []}) is None
          and intervals.forwarding_step(None) is None)


def app_checks(who: str) -> None:
    """Dec 19: the app's screens for an Intervals.icu-only account, from its calendar and runs."""
    from garmin_mcp import app

    print("the app's Today, Plan, session and run")
    EVENTS.clear()
    intervals_calendar._MONTHS.clear()
    was = base.RUN_DAY
    base.RUN_DAY = base.TODAY          # the stand-in's 9.2 km run, today
    today = base.TODAY
    for off, name, metres in ((0, "Easy 9 km", 9000), (-3, "Tempo 6 km", 6000), (2, "Easy 8 km", 8000)):
        as_account(who, lambda: server.create_workout(name, [{"type": "interval", "distance_meters": metres}],
                                                      date=(today + timedelta(days=off)).isoformat()))
    try:
        STAND_IN.calls.clear()
        t = as_account(who, app.today_payload)
        months_read = len([c for c in STAND_IN.calls if c[1].endswith("/events")])
        week = {d["date"]: d["state"] for d in (t.get("week") or {}).get("days") or []}
        nxt = t.get("next") or {}
        check("Today: today's run is done, from its Intervals.icu id, and marks today on the week",
              (t.get("done_today") or {}).get("activity_id") == "i1001" and week.get(today.isoformat()) == "done",
              json.dumps(t)[:600])
        check("Today: the next session, not 'on your watch', Not 100% offered, Daash's readiness",
              nxt.get("date") == (today + timedelta(days=2)).isoformat() and nxt.get("on_watch") is False
              and "not_100" in nxt
              and (t.get("readiness") or {}).get("source") == "From Intervals.icu", json.dumps(nxt)[:400])
        STAND_IN.calls.clear()
        p = as_account(who, app.plan_payload)
        check("the calendar's months are read once a couple of minutes (Plan after Today asks for none)",
              months_read > 0 and not [c for c in STAND_IN.calls if c[1].endswith("/events")], str(STAND_IN.calls))
        rows = {r.get("activity_id") or r.get("name"): r for d in (p.get("week") or {}).get("days") or []
                for r in d.get("sessions") or []}
        check("Plan: the done run, the run off the plan as extra, the missed session; none on the watch",
              (rows.get("i1001") or {}).get("state") == "done" and (rows.get("i1002") or {}).get("state") == "extra"
              and (rows.get("Tempo 6 km") or {}).get("state") == "missed"
              and not any(r.get("watch") for r in rows.values()), json.dumps(p.get("week"))[:600])
        s = as_account(who, lambda: app.session_payload((today + timedelta(days=2)).isoformat()))
        check("a session ahead: on the Intervals.icu calendar, Not 100% offered",
              s.get("watch") == app.ICU_WATCH and "not_100" in s, json.dumps(s)[:400])
        easier_checks(who, (today + timedelta(days=2)).isoformat())
        r = as_account(who, lambda: app.run_payload(app.activity_key("i1001")))
        check("the run opens by its Intervals.icu id, with its distance and time (no laps: the whole run)",
              r.get("activity_id") == "i1001" and r.get("km") == 9.2 and not r.get("error"), json.dumps(r)[:400])
        laps = as_account(who, lambda: server._call(lambda c: c.get_activity_splits("i1002")))
        check("a run with intervals: one lap each, Garmin-shaped",
              len(laps.get("lapDTOs") or []) == 3 and all("distance" in l for l in laps["lapDTOs"]), json.dumps(laps)[:300])
        native_checks(who, today)
        check("activity ids: Garmin's numbers stay numbers, Intervals.icu's stay text",
              app.activity_key("123") == 123 and app.activity_key("i1001") == "i1001")
        check("an edit's answer in Intervals.icu's words",
              as_account(who, lambda: _async(app._icu_words({"watch_said": app.WATCH_REMOVED})))["watch_said"]
              == "Removed from your Intervals.icu calendar.")
        STAND_IN.calls.clear()
        as_account(who, lambda: server.create_workout("Strides", [{"type": "interval", "distance_meters": 3000}],
                                                      date=(today + timedelta(days=4)).isoformat()))
        STAND_IN.calls.clear()
        as_account(who, app.plan_payload)
        check("a write through Daash: the months are read afresh",
              [c for c in STAND_IN.calls if c[1].endswith("/events")], str(STAND_IN.calls))
        # Dec 20: no plan on the calendar still shows the runs done lately (newest first, each opens), and
        # says plainly that the ones from Strava can't be shown.
        EVENTS.clear()
        intervals_calendar._MONTHS.clear()
        t = as_account(who, app.today_payload)
        recent = t.get("recent") or {}
        runs = recent.get("runs") or []
        check("Today with no plan: empty, with the recent runs, newest first, each opening by its Intervals.icu id",
              t.get("empty") is True and [r.get("activity_id") for r in runs][:2] == ["i1001", "i1002"]
              and "9.2 km" in (runs[0].get("line") or "") and runs[0].get("when")
              and recent.get("source") == "Intervals.icu", json.dumps(t)[:700])
        check("Today with no plan: the line about runs from Strava, not a run",
              "Strava" in (recent.get("note") or "") and not any("16639341172" in str(r) for r in runs),
              json.dumps(recent)[:500])
        pl = as_account(who, app.plan_payload)
        check("Plan with no plan: empty, with the same recent runs",
              pl.get("empty") is True and [r.get("activity_id") for r in (pl.get("recent") or {}).get("runs") or []][:2]
              == ["i1001", "i1002"], json.dumps(pl)[:500])
    finally:
        base.RUN_DAY = was


def easier_checks(who: str, day: str) -> None:
    """Dec 19: Easier and Not 100% edit an Intervals.icu account's session on its Intervals.icu calendar."""
    from garmin_mcp import app

    def on_day() -> list:
        return sorted(e.get("name") for e in EVENTS.values() if e.get("start_date_local", "")[:10] == day)

    def words(r: dict) -> dict:
        return as_account(who, lambda: _async(app._icu_words(r)))

    before = on_day()
    made = as_account(who, lambda: app.make_easier(day))
    check("Easier: the session on the Intervals.icu calendar is the shorter copy, and says so",
          on_day() and on_day() != before and "Intervals.icu calendar" in words(made)["message"],
          f"{on_day()} {made}")
    s = as_account(who, lambda: app.session_payload(day))
    check("the session then says it was updated there, with Undo",
          s.get("watch") == app.ICU_WATCH_CHANGED and (s.get("easier") or {}).get("applied"), json.dumps(s)[:300])
    as_account(who, lambda: app.undo_easier(day))
    check("Undo: the original back on that day", on_day() == before, str(on_day()))
    for choice in ("lighter",):  # an easy session: "easy" is for hard ones
        r = as_account(who, lambda: app.not_100_apply(day, None, choice))
        check(f"Not 100% {choice}: changed on the Intervals.icu calendar, said in its words",
              on_day() != before and words(r).get("watch_said") == "Updated on your Intervals.icu calendar.",
              f"{on_day()} {r}")
        as_account(who, lambda: app.undo_easier(day))
    check("and undone each time", on_day() == before, str(on_day()))


def native_checks(who: str, today) -> None:
    """Dec 19: the native app's Today and run screen for an Intervals.icu-only account."""
    from garmin_mcp import native

    t = as_account(who, lambda: native.today_payload(today, False))
    sourced = as_account(who, lambda: _async(native._sourced(dict(t))))
    runs = {d["date"]: d.get("runId") for d in (t.get("week") or {}).get("days") or []}
    check("native Today: today's run by its Intervals.icu id, and sourceName Intervals.icu",
          runs.get(today.isoformat()) == "i1001" and sourced.get("sourceName") == "Intervals.icu", json.dumps(runs))

    async def detail():
        return json.loads((await native.run_detail_response("i1001", today)).body)
    d = as_account(who, detail)
    check("native run screen: the run's analysis by its Intervals.icu id",
          d.get("id") == "i1001" and (d.get("detail") or {}).get("km") == 9.2, json.dumps(d)[:300])
    check("native: no device read for the account (Intervals.icu has none)",
          as_account(who, native._device) == {})
    from garmin_mcp import app
    you = as_account(who, app.you_payload)
    rows = {r.get("l"): r for g in you.get("groups") or [] for r in (g.get("rows") if isinstance(g, dict) else g[1]) or []
            if isinstance(r, dict)}
    check("PWA You: zones and threshold from Intervals.icu, no Garmin",
          (rows.get("Heart rate zones") or {}).get("v") == "From Intervals.icu"
          and (rows.get("Threshold pace") or {}).get("v") == "4:30 /km"
          and "172 bpm" in (rows.get("Threshold pace") or {}).get("sub", "") and "Garmin" not in json.dumps(you),
          json.dumps(rows)[:600])
    c = as_account(who, lambda: native.connections_payload(today))
    prov = (c.get("providers") or [{}])[0]
    check("native You: one connection, Intervals.icu fed by COROS (not Garmin), and its settings there",
          len(c.get("providers") or []) == 1 and prov.get("key") == "intervals" and prov.get("name") == "COROS"
          and c.get("training") == {"source": "Intervals.icu", "zonesText": "Z1 to 138, Z2 to 153, Z3 to 162, Z4 to 171, Z5 to 181 bpm",
                                    "thresholdPace": 270}, json.dumps(c)[:500])


async def _async(value):
    return value


def main() -> int:
    text_checks()
    forwarding_checks()
    garmin_token, _ = base.person("garmin-runner@example.com")
    who = store.save_intervals_user("i42", {"access_token": "tok-1", "athlete_id": "i42",
                                            "scope": "ACTIVITY:READ,WELLNESS:READ,CALENDAR:WRITE,SETTINGS:READ"})
    day = (base.TODAY + timedelta(days=3)).isoformat()

    print("create and schedule")
    intervals.BUDGET.clear()
    STAND_IN.calls.clear()
    made = as_account(who, lambda: server.create_workout("5 x 1 km", INTERVALS_RUN, date=day,
                                                         description="Easy pace 5:30-6:00 between."))
    wid = made.get("workout_id")
    check("create_workout with a date: a numeric id, scheduled, no error",
          isinstance(wid, int) and made.get("scheduled", {}).get("scheduled_for") == day and "error" not in made,
          json.dumps(made)[:400])
    event = next(iter(EVENTS.values()), {})
    check("one WORKOUT event on Intervals.icu: the day, type Run, the name, the steps as text, an external_id",
          len(EVENTS) == 1 and event.get("category") == "WORKOUT" and event.get("start_date_local") == f"{day}T00:00:00"
          and event.get("type") == "Run" and event.get("name") == "5 x 1 km"
          and event.get("description", "").startswith("- Warm up 15m") and event.get("external_id") == f"daash-{wid}-{day}"
          and event.get("moving_time"), json.dumps(event)[:400])
    check("one write to Intervals.icu for it (the library stays in Daash)",
          [c for c in STAND_IN.calls if c[0] != "GET"] == [("POST", "/api/v1/athlete/0/events/bulk")], str(STAND_IN.calls))
    note = made.get("note") or ""
    check("it says Intervals.icu calendar and their COROS watch, not Garmin Connect, and no plan card",
          "Intervals.icu calendar" in note and "COROS watch" in note and "Garmin Connect" not in note
          and "get_plan" not in note, note)
    check("their settings were read once for it", STAND_IN.calls.count(("GET", "/api/v1/athlete/0")) == 1,
          str(STAND_IN.calls))
    again = as_account(who, lambda: server.schedule_workout(wid, day))
    check("scheduled again on the same day: the same event (upsert), not a second",
          len(EVENTS) == 1 and again.get("schedule_id") == event["id"], json.dumps(again)[:300])
    listed = as_account(who, lambda: server.list_workouts())
    check("list_workouts: it, from Daash", [w.get("workout_id") for w in listed.get("workouts", [])] == [wid]
          and listed["workouts"][0].get("sport") == "running", json.dumps(listed)[:300])
    read = as_account(who, lambda: server.get_workout(wid))
    check("get_workout: its steps", read.get("name") == "5 x 1 km" and len(read.get("steps") or []) >= 3,
          json.dumps(read)[:300])

    ATHLETE["coros_upload_workouts"] = False
    intervals._FORWARDING.clear()
    blocked = as_account(who, lambda: server.schedule_workout(wid, day)).get("note") or ""
    check("the COROS tick off: it won't reach the watch yet, and the one step",
          "won't reach their watch yet" in blocked and "COROS box" in blocked, blocked)
    status = as_account(who, lambda: server.get_connection_status())
    check("get_connection_status names the same step", "COROS box" in (status.get("workouts_to_watch") or ""),
          json.dumps(status)[:400])
    ATHLETE["coros_upload_workouts"] = True
    intervals._FORWARDING.clear()
    PUSH_ERRORS.append("COROS upload failed: The date is out of range")
    pushed = as_account(who, lambda: server.schedule_workout(wid, day)).get("note") or ""
    PUSH_ERRORS.clear()
    check("Intervals.icu's own error sending it on: said", "The date is out of range" in pushed, pushed)
    status = as_account(who, lambda: server.get_connection_status())
    check("get_connection_status: sending to COROS", "COROS" in (status.get("workouts_to_watch") or ""),
          json.dumps(status)[:400])
    check("at sign-up, the Allow page's step: none when COROS sends, the step when it doesn't",
          intervals.watch_step_at_signup({"access_token": "tok-1", "scope": "SETTINGS:READ"}, who) is None
          and (ATHLETE.update(coros_upload_workouts=False) or True)
          and "COROS box" in (intervals.watch_step_at_signup({"access_token": "tok-1", "scope": "SETTINGS:READ"}, who)
                              or "")
          and intervals.watch_step_at_signup({"access_token": "tok-1", "scope": "ACTIVITY:READ"}, who) is None)
    ATHLETE["coros_upload_workouts"] = True
    intervals._FORWARDING.clear()

    print("change, move and delete")
    POSTED.clear()
    changed = as_account(who, lambda: server.update_workout(wid, name="5 x 1 km (hills)"))
    check("update_workout: the day it's on gets the new version (same event)",
          "error" not in changed and len(EVENTS) == 1 and next(iter(EVENTS.values()))["name"] == "5 x 1 km (hills)"
          and len(POSTED) == 1, json.dumps(changed)[:300])
    off = as_account(who, lambda: server.unschedule_workout(date=day))
    check("unschedule by date: the event deleted, and the workout to put back named",
          not EVENTS and off.get("workout_id") == wid and off.get("unscheduled") == event["id"], json.dumps(off)[:300])
    other = (base.TODAY + timedelta(days=5)).isoformat()
    as_account(who, lambda: server.schedule_workout(wid, other))
    gone = as_account(who, lambda: server.delete_workout(wid, confirm="5 x 1 km (hills)"))
    check("delete_workout: gone from Daash and its day gone from Intervals.icu",
          gone.get("deleted") == wid and not EVENTS
          and not store.provider_items(who, "intervals", intervals_calendar.KIND), json.dumps(gone)[:300])
    nothing = as_account(who, lambda: server.unschedule_workout(date=other))
    check("unscheduling an empty day: nothing to do", nothing.get("unscheduled") is None, json.dumps(nothing)[:200])

    print("what it can't do")
    zoned = as_account(who, lambda: server.create_workout("Easy", [{"type": "interval", "duration_seconds": 1800,
                                                                     "hr": "z2"}]))
    check("a zone target: asks for bpm instead", "bpm" in (zoned.get("error") or ""), json.dumps(zoned)[:300])
    old = store.save_intervals_user("i77", {"access_token": "tok-1", "athlete_id": "i77",
                                            "scope": "ACTIVITY:READ,WELLNESS:READ"})
    STAND_IN.calls.clear()
    refused = as_account(old, lambda: server.create_workout("Easy", [{"type": "interval", "duration_seconds": 1800}],
                                                            date=day))
    said = json.dumps(refused)
    check("signed up before the calendar was asked: sign in again, and nothing written to Intervals.icu",
          "Sign in with Intervals.icu again" in said and not [c for c in STAND_IN.calls if c[0] != "GET"], said[:400])
    STAND_IN.mode = "no-calendar"
    as_account(who, lambda: server.create_workout("Easy", [{"type": "interval", "duration_seconds": 1800}]))
    later = as_account(who, lambda: server.list_workouts())["workouts"][0]["workout_id"]
    refused = as_account(who, lambda: server.schedule_workout(later, day))
    STAND_IN.mode = "ok"
    check("Intervals.icu refusing the write (403): the same sentence, not 'reconnect'",
          "Sign in with Intervals.icu again" in json.dumps(refused), json.dumps(refused)[:300])
    plan = as_account(who, lambda: server.get_daily_summary())
    check("a tool still without an Intervals.icu answer: the plain sentence",
          plan.get("error") == intervals.NOT_ON_INTERVALS, json.dumps(plan)[:300])

    print("scopes and tools")
    check("sign-up asks to write the calendar; Connect from a Garmin account asks to read only",
          "CALENDAR:WRITE" in intervals.SIGNUP_SCOPES and "SETTINGS:READ" in intervals.SIGNUP_SCOPES
          and "CALENDAR:WRITE" not in intervals.SCOPES and "SETTINGS:READ" not in intervals.SCOPES)

    async def listed_tools() -> set:
        tools = await server.mcp._mcp_server.list_tools() if hasattr(server.mcp, "_mcp_server") else await server.mcp.list_tools()
        return {t.name for t in tools}
    names = as_account(who, listed_tools)
    check("the workout tools are listed for the account, the plan tools aren't",
          server.INTERVALS_WORKOUT_TOOLS <= names and "create_plan" not in names and "get_plan" not in names,
          str(sorted(names)))
    garmin_names = as_account(garmin_token, listed_tools)
    check("a Garmin account still has everything", {"create_plan", "get_plan", "create_workout"} <= garmin_names)
    garmin_made = as_account(garmin_token, lambda: server.create_workout(
        "Garmin run", [{"type": "interval", "duration_seconds": 1800}], date=day))
    check("a Garmin account's workout goes to Garmin as before, nothing to Intervals.icu",
          "Garmin Connect" in (garmin_made.get("note") or "") and not EVENTS, json.dumps(garmin_made)[:300])

    app_checks(who)

    base.HTTPD.shutdown()
    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
