"""The native Plan week's runs not on the plan and each session's outcome (native._week_view).

The web app's week lists a run that isn't on the plan as "Extra" on its day, counts it in the week's
done km, and tags each session On target, Over, Short or Missed (app._extra_row, app._outcome). The
native week reads the same Garmin plan answer, so it says the same: `extras` on the day, `doneKm`
with them in it, and `outcome` and `plannedKm` on each session. All of it is additive.

    .venv/bin/python tests/native_week_extras_test.py
"""

from __future__ import annotations

import asyncio
import os
import secrets
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-native-extras-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"

from garmin_mcp import native  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


MONDAY = date(2026, 11, 30)
TODAY = MONDAY + timedelta(days=6)  # Sunday: the whole week is behind it


def day(n: int) -> str:
    return (MONDAY + timedelta(days=n)).isoformat()


def session(sid: int, n: int, name: str, kind: str, planned: float | None, status: str, actual: float | None = None,
            aid: int | None = None) -> dict:
    return {"schedule_id": sid, "date": day(n), "name": name, "type": kind, "sport": "run", "planned_km": planned,
            "actual_km": actual, "status": status, "activity_id": aid}


GARMIN = {
    "weeks": [{
        "starts": MONDAY.isoformat(),
        "planned_km": 30.0, "run_km": 30.6,
        "sessions": [
            session(1, 0, "Easy run", "easy", 8.0, "done", 8.1, 901),       # on target
            session(2, 2, "Tempo", "tempo", 10.0, "done", 12.4, 902),       # over
            session(3, 4, "Easy run", "easy", 6.0, "missed"),               # missed
            session(4, 5, "Strength", "strength", None, "done", None, 903), # done, no distance: on
            session(5, 6, "Long run", "long", 6.0, "done", 4.8, 904),       # short
        ],
        "extra": [
            {"date": day(3), "name": "Lunch run", "sport": "run", "actual_km": 5.3, "actual": "28:40",
             "actual_min": 29, "activity_id": 905, "matched": "no_session"},
            {"date": day(5), "name": "Commute", "sport": "ride", "actual_km": 14.0, "actual": "41:00",
             "actual_min": 41, "activity_id": 906},
        ],
    }],
}


def next_after_sunday() -> None:
    """Dec 20: the week's last session, a Sunday long run, is run. Today's next session is next week's first,
    as on the web app's Today, not nothing (the app then drew "Rest day" under the Done today card)."""
    plan = native.Plan({"weeks": [
        {"starts": MONDAY.isoformat(), "sessions": [session(1, 2, "Tempo", "tempo", 10.0, "done", 10.1, 901),
                                                     session(2, 6, "Long run", "long", 22.0, "done", 20.1, 902)]},
        {"starts": (MONDAY + timedelta(weeks=1)).isoformat(),
         "sessions": [session(3, 8, "Easy run", "easy", 8.0, "ahead"), session(4, 10, "Intervals", "intervals", 9.0, "ahead")]},
    ]}, None, "extras-test", TODAY)
    waiting = native._waiting(plan, TODAY)
    check("after Sunday's long run, Today's next session is next week's first, not nothing",
          bool(waiting) and waiting[0]["title"] == "Easy run" and waiting[0]["date"] == MONDAY + timedelta(days=8),
          str([(s["title"], s["date"]) for s in waiting]))
    before = native.Plan({"weeks": [{"starts": MONDAY.isoformat(), "sessions": [session(2, 6, "Long run", "long", 22.0, "ahead")]},
                                    {"starts": (MONDAY + timedelta(weeks=1)).isoformat(), "sessions": [session(3, 8, "Easy run", "easy", 8.0, "ahead")]}]},
                         None, "extras-test", TODAY)
    check("before it is run, Sunday's long run is still today's session",
          [s["title"] for s in native._waiting(before, TODAY)][:1] == ["Long run"])
    check("a plan whose week 1 is still to come keeps to this week (Today says when it starts instead)",
          native._waiting(plan, TODAY, this_week=True) == [])
    over = native.Plan({"weeks": [{"starts": MONDAY.isoformat(), "sessions": [session(2, 6, "Long run", "long", 22.0, "done", 20.1, 902)]}]},
                       None, "extras-test", TODAY)
    check("with no session left in the plan, nothing is next", native._waiting(over, TODAY) == [])


async def row_labels() -> None:
    """Dec 26: what the web row says beside a done session's distance, and its two labels."""
    done = session(1, 0, "Easy run", "easy", 10.0, "done", 10.1, 901) | {"actual_pace": "5:15 /km", "actual": "53m 02s"}
    gym = session(2, 1, "Strength", "strength", None, "done", None, 902) | {"actual": "44m 42s", "planned_min": 27}
    late = MONDAY + timedelta(days=1)
    plan = native.Plan({"weeks": [{"starts": MONDAY.isoformat(), "sessions": [
        done, gym, session(3, 2, "Threshold", "threshold", 9.0, "ahead") | {"workout_id": 77}, session(4, 3, "Threshold", "threshold", 9.0, "ahead") | {"workout_id": 77},
        session(5, 4, "Shakeout", "easy", 4.0, "ahead") | {"optional": True}]}]}, None, "extras-test", late)
    week = await native._week_view(plan, MONDAY, late, None, None, {})
    s = [d["sessions"][0] for d in week["days"]]
    check("a done run says its pace beside its km", s[0].get("donePace") == "5:15/km" and s[0]["plannedKm"] == 10.0, str(s[0]))
    check("a done strength session says its time against the minutes planned",
          s[1].get("doneTime") == "44m 42s" and s[1].get("plannedMinutes") == 27 and "donePace" not in s[1], str(s[1]))
    check("a hard session on two days names the other day on each",
          (s[2].get("alsoOn"), s[3].get("alsoOn")) == ("Thu 3", "Wed 2"), str((s[2].get("alsoOn"), s[3].get("alsoOn"))))
    check("an optional session says so, and nothing else carries either label",
          s[4].get("optional") is True and "alsoOn" not in s[4] and not any(k in x for x in s[:2] for k in ("optional", "alsoOn")), str(s[4]))


async def done_other() -> None:
    """Dec 28: Today says what was done today when it wasn't a run, as the web app's Today does."""
    ride = {"date": day(6), "name": "Morning ride", "sport": "ride", "kind": "ride", "actual_km": 30.2, "actual": "1h 12m 05s", "activity_id": 910}
    swim = session(7, 6, "Swim 1500", "swim", None, "done", None, 911) | {"sport": "swim", "kind": "swim", "actual_km": 1.5}
    gym = session(8, 6, "Strength", "strength", None, "done", None, 912) | {"sport": "strength", "kind": "strength"}
    listed = [{"activityId": 910, "startTimeLocal": "2026-12-06 07:40:00", "duration": 4325.4}]

    async def said(sessions, extra=None, ran=False, fail=False):
        async def read(start, end):
            if fail:
                raise RuntimeError("Garmin is away")
            return listed
        kept, native._activities = native._activities, read
        try:
            plan = native.Plan({"weeks": [{"starts": MONDAY.isoformat(), "sessions": sessions, "extra": extra}]}, None, "extras-test", TODAY)
            return await native._done_today_other(plan, TODAY, ran)
        finally:
            native._activities = kept

    got = await said([], [ride])
    check("a ride that wasn't planned: its time, distance and how long", got == {"activityId": "910", "sport": "ride",
          "title": "Morning ride", "time": "07:40", "summary": "30.2 km · 1:12:05"}, str(got))
    got = await said([], [ride], fail=True)
    check("with Garmin's list away, the plan's own figures", got and got["summary"] == "30.2 km · 1h 12m 05s" and "time" not in got, str(got))
    got = await said([swim])
    check("a planned swim, with no distance in km", got and got["sport"] == "swim" and "km" not in got.get("summary", ""), str(got))
    got = await said([], [{**gym, "actual": "44m 33s"}])
    check("a strength session that wasn't planned", got and got["sport"] == "strength" and got["summary"] == "44m 33s", str(got))
    check("a planned strength session is the app's own to read", await said([gym]) is None)
    check("a run today comes first", await said([], [ride], ran=True) is None
          and await said([session(9, 6, "Easy run", "easy", 8.0, "done", 8.0, 913)], [ride]) is None)
    check("an unplanned run is the week strip's", await said([], [{**ride, "sport": "run", "kind": "run"}]) is None)
    check("nothing done today, or only yesterday: nothing", await said([]) is None and await said([], [{**ride, "date": day(5)}]) is None)


async def main() -> int:
    await done_other()
    joined_session()
    plan = native.Plan(GARMIN, None, "extras-test", TODAY)
    # Garmin lists the extra run under Friday too (a late-night run): it must not become the missed session's run.
    ran = {MONDAY + timedelta(days=4): [{"activityId": 905}]}
    week = await native._week_view(plan, MONDAY, TODAY, None, None, ran)
    days = {d["date"]: d for d in week["days"]}
    by_title = {s["title"]: s for d in week["days"] for s in d["sessions"] if s["type"] != "rest"}
    tempo = by_title["Tempo"]

    check("a session run long is Over, with what was planned and what was run",
          tempo["outcome"] == "over" and tempo["plannedKm"] == 10.0 and tempo["distanceKm"] == 12.4, str(tempo))
    check("a run session sends no doneKm of its own: today's app would read it as \"12.4 of 12.4 km\"",
          all("doneKm" not in s for s in by_title.values()))
    outcomes = sorted((s["date"], s.get("outcome")) for d in week["days"] for s in d["sessions"] if s["type"] != "rest")
    check("each session's outcome is the web app's: on target, over, missed, on (no distance), short",
          [o for _, o in outcomes] == ["on", "over", "missed", "on", "short"], str(outcomes))
    missed = days[day(4)]["sessions"][0]
    check("a missed session keeps its planned km", missed["outcome"] == "missed" and missed["plannedKm"] == 6.0, str(missed))
    check("and an extra run is never the run a planned session opens", "runId" not in missed, str(missed.get("runId")))

    run = days[day(3)].get("extras") or []
    check("a run not on the plan is on its own day, as Extra, opening its run",
          len(run) == 1 and run[0]["typeLabel"] == "Extra" and run[0]["km"] == 5.3 and run[0]["runId"] == "905"
          and run[0]["title"] == "Lunch run" and run[0]["sub"] == "Not on the plan · 28:40", str(run))
    ride = days[day(5)].get("extras") or []
    check("a ride not on the plan is listed as a Ride", len(ride) == 1 and ride[0]["typeLabel"] == "Ride", str(ride))
    check("Thursday stays a rest day: the extra is beside it, not a planned session",
          [s["type"] for s in days[day(3)]["sessions"]] == ["rest"], str(days[day(3)]["sessions"]))
    check("a day with no extra run carries no extras key (older apps see the same day)",
          "extras" not in days[day(0)])

    # Done sessions 8.1 + 12.4 + 4.8 (strength has none) plus the extra run's 5.3; the ride isn't running km.
    check("the week's done km is Garmin's own total, whole, as the web's bar has it", week["doneKm"] == 31, str(week.get("doneKm")))
    check("the hard count is the web's: the tempo, not the long run",
          week["hard"] == {"done": 1, "planned": 1}, str(week.get("hard")))
    check("and the summary says the same total", " · 31 of " in week["summary"], week["summary"])
    # BAR-132: 30.6 km is 19.0 mi. Rounding the summary to 31 km first draws 19.3 mi, which is not
    # the sum of the runs the week already shows (8.1, 12.4, 4.8 and the extra 5.3).
    from garmin_mcp import share, units
    miles = units.use(True)
    try:
        miles_week = await native._week_view(plan, MONDAY, TODAY, None, None, ran)
    finally:
        units.reset(miles)
    shown = share.miles_text(miles_week["summary"])
    check("a miles week's summary keeps the tenth, so it converts to the runs' own miles",
          "30.6 of " in miles_week["summary"] and "31 of " not in miles_week["summary"]
          and "19 of " in shown and "19.3" not in shown,
          f"{miles_week['summary']} → {shown}")

    quiet = await native._week_view(native.Plan({"weeks": [{**GARMIN["weeks"][0], "extra": None, "run_km": None}]}, None, "extras-test", TODAY),
                                    MONDAY, TODAY, None, None)
    check("a week with no extras and no total sends no doneKm: the app adds up its sessions as before", "doneKm" not in quiet)

    ahead = native.Plan({"weeks": [{"starts": (MONDAY + timedelta(weeks=1)).isoformat(),
                                    "sessions": [session(9, 8, "Easy run", "easy", 8.0, "ahead")]}]}, None, "extras-test", TODAY)
    s = ahead.sessions[0]
    check("a session still ahead sends no outcome", native._outcome_fields(s) == {}, str(native._outcome_fields(s)))

    await moved_week()
    await same_progress_as_web()
    next_after_sunday()
    await row_labels()

    print("\nall checks passed" if not failures else f"\n{len(failures)} failed")
    return 1 if failures else 0


def joined_session() -> None:
    """A session saved as two recordings (Dec 24): the web's line, and what Change can take out of it."""
    g = {**session(14, 3, "12km easy", "easy", 12, "done", 11.8), "activity_id": 9002, "completion": "done",
         "match": {"activity_id": 9002, "reason": "same_day", "actual_km": 11.8, "planned_km": 12, "over_km": 10.1,
                   "runs": [{"activity_id": 9002, "km": 10.1, "at": "06:33"}, {"activity_id": 9003, "km": 1.7, "at": "07:31"}]}}
    out = native._match_fields({"garmin": g, "schedule_id": 14}, TODAY)
    check("a session saved as two recordings says so, and Change can take the shorter one out",
          out.get("matchLine") == "2 runs counted together" and out.get("matchAid") == "9002"
          and out.get("matchParts") == [{"aid": "9003", "label": "Take out the 1.7 km run at 07:31"}], str(out))


async def same_progress_as_web() -> None:
    """Dec 26: the same week read "53 of 79 km · on course for 76" and "1 of 1 hard" on the web, "53.4 of 79 km" and
    "1 of 2 hard" on native. The progress line is the web's own: done, planned, on course and hard."""
    from garmin_mcp import app as app_routes, units

    def easy(sid: int, n: int, planned: float, status: str, actual: float | None = None) -> dict:
        return session(sid, n, "Easy run", "easy", planned, status, actual, 900 + sid)

    today = MONDAY + timedelta(days=5)
    week = {"starts": MONDAY.isoformat(), "current": True, "planned_km": 79.4, "run_km": 53.4, "sessions": [
        easy(1, 1, 10, "done", 10.08), easy(2, 2, 12, "done", 12.65),
        session(3, 3, "Threshold 3 x 3km", "threshold", 15.4, "done", 14.24, 903),
        easy(4, 4, 7, "done", 8.4), easy(5, 5, 12, "done", 8.0),
        session(6, 6, "Long run", "long", 23.0, "ahead"),
        {**session(7, 6, "Strides", "intervals", 5.0, "ahead"), "optional": True}], "extra": []}

    async def both(w: dict, on: date) -> tuple[dict, dict]:
        web = app_routes._week_view({"weeks": [w]}, {w["starts"]: w}, None, MONDAY, on)
        ours = await native._week_view(native.Plan({"weeks": [w], "this_week": {"planned": w["planned_km"]}}, None, "same-test", on),
                                       MONDAY, on, None, None)
        return web, ours

    web, ours = await both(week, today)
    check("this week says the web's done, on course and hard: 53, 76 and 1 of 1",
          (ours["doneKm"], ours.get("headingKm"), ours["hard"]) == (web["done"], web.get("heading"), web["hard"])
          == (53, 76, {"done": 1, "planned": 1}), str((ours["doneKm"], ours.get("headingKm"), ours["hard"], web.get("heading"))))
    miles = units.use(True)
    try:
        web, ours = await both(week, today)
    finally:
        units.reset(miles)
    check("and in miles, the same tenths", (ours["doneKm"], ours.get("headingKm")) == (web["done"], web["heading"]) == (53.4, 76.4),
          str((ours["doneKm"], ours.get("headingKm"))))
    web, ours = await both(week, today + timedelta(weeks=1))
    check("a week gone by has no on course", "headingKm" not in ours and "heading" not in web, str(ours.get("headingKm")))
    web, ours = await both({**week, "run_km": 56.4}, today)
    check("nor does a week heading where the plan is", "headingKm" not in ours and "heading" not in web, str(ours.get("headingKm")))
    part = native.Plan({"weeks": [week]}, None, "same-test", today)
    part.sessions.append({**part.sessions[-1], "id": "s1", "source": "stored", "garmin": None, "done": False, "workout": {}})
    check("while part of the week isn't on Garmin yet, no on course: it would leave that part out",
          not any(native._on_course(part, w, MONDAY, today) for w in [week]))
    calm = {**week, "sessions": [s for s in week["sessions"] if s["type"] != "threshold"]}
    web, ours = await both(calm, today)
    check("no hard session: null, so the app doesn't count its own", ours["hard"] is None and "hard" not in web, str(ours["hard"]))


async def moved_week() -> None:
    """Dec 10: a run on Thursday counted for Wednesday's 6 km easy (matching version 2). The PWA shows it on
    Thursday under Thursday's own run, "Moved from Wed 2 · Change", and Wednesday as a rest day; native kept it on
    Wednesday with no line. Tuesday's partial was left as is: "Rest left as is · Change"."""
    tue = {**session(11, 1, "10km easy", "easy", 10.0, "done", 7.3, 911), "completion": "partial", "followup": "leave",
           "match": {"activity_id": 911, "actual_km": 7.3, "planned_km": 10.0, "reason": "same_day", "candidates": 1}}
    wed = {**session(12, 2, "6km easy", "easy", 6.0, "done", 5.4, 913), "done_on": day(3),
           "match": {"activity_id": 913, "actual_km": 5.4, "planned_km": 6.0, "reason": "missed_catchup", "candidates": 1}}
    thu = {**session(13, 3, "8km easy", "easy", 8.0, "done", 7.2, 912),
           "match": {"activity_id": 912, "actual_km": 7.2, "planned_km": 8.0, "reason": "same_day", "candidates": 1}}
    fri = session(14, 4, "9km run club easy", "easy", 9.0, "ahead")
    garmin = {"weeks": [{"starts": MONDAY.isoformat(), "planned_km": 33.0, "run_km": 19.9,
                         "sessions": [tue, wed, thu, fri], "extra": []}]}
    today = MONDAY + timedelta(days=3)
    week = await native._week_view(native.Plan(garmin, None, "moved-test", today), MONDAY, today, None, None)
    days = {d["date"]: d for d in week["days"]}
    check("the moved session's own day reads as a rest day", [s["type"] for s in days[day(2)]["sessions"]] == ["rest"],
          str(days[day(2)]["sessions"]))
    titles = [s["title"] for s in days[day(3)]["sessions"]]
    check("and it shows on the day it was run, after that day's own session", titles == ["8km easy", "6km easy"], str(titles))
    moved = days[day(3)]["sessions"][1]
    check("saying where it moved from, with what Change acts on",
          moved.get("matchLine") == "Moved from Wed 2" and moved.get("matchAid") == "913" and moved.get("scheduleId") == 12,
          str(moved))
    check("its date stays the plan's, so a move or its screen reads the session as before", moved["date"] == day(2))
    check("a session counted on its own day has no line", "matchLine" not in days[day(3)]["sessions"][0])
    tue_v = days[day(1)]["sessions"][0]
    check("a partial left as is says so, and that it was decided",
          tue_v.get("matchLine") == "Rest left as is" and tue_v.get("decided") == "leave", str(tue_v))
    check("the week lists the sessions a run can be counted as instead",
          [p["scheduleId"] for p in week.get("pick") or []] == [11, 12, 13, 14] and week["pick"][1]["label"] == "Wed · 6km easy",
          str(week.get("pick")))
    check("the done count is the week's, wherever a session shows", week["summary"].endswith("3 of 4 done"), week["summary"])
    check("and a week with nothing matched sends no pick", "pick" not in await native._week_view(
        native.Plan({"weeks": [{**GARMIN["weeks"][0], "extra": None, "run_km": None}]}, None, "extras-test", TODAY), MONDAY, TODAY, None, None))


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
