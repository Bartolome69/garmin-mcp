"""Past planned sessions outlive their workouts (Dec 30, plan_history.py).

A past workout deleted from Garmin used to take its session with it: the run turned into
"Not on the plan" and the week's planned total fell. Past days are now reported as they were
planned; today and everything ahead is always the live calendar's.

    .venv/bin/python tests/plan_history_test.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["GARMIN_MCP_DB"] = tempfile.mktemp(suffix=".sqlite3")
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
from cryptography.fernet import Fernet  # noqa: E402

os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

# A Wednesday, so this week has days gone by and days to come.
import time_machine  # noqa: E402

TODAY = date(2027, 1, 20)
time_machine.travel(f"{TODAY}T09:00:00Z", tick=True).start()

from garmin_mcp import analytics, app, garmin_cache, official, plan_history, progress_screen, server, session as session_mod, store  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

SENT: list = []
analytics._post = SENT.append
analytics._fetch_flags = lambda who: {}
FAILURES: list[str] = []
MONDAY = TODAY - timedelta(days=TODAY.weekday())


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if not ok and detail else ""))
    if not ok:
        FAILURES.append(name)


class Garmin(DemoGarmin):
    """Garmin's own habit: deleting a workout takes every date it was on with it."""

    runs: list = []
    reads = 0

    def get_scheduled_workouts(self, year, month):
        self.reads += 1
        return super().get_scheduled_workouts(year, month)

    def delete_workout(self, workout_id):
        self.scheduled = [s for s in self.scheduled if s["workoutId"] != int(workout_id)]
        return super().delete_workout(workout_id)

    def get_activities_by_date(self, start, end=None, *a, **k):
        return [r for r in self.runs if start <= r["startTimeLocal"][:10] <= (end or "9999")]


def workout(name: str, km: float) -> dict:
    return {"workoutName": name, "sportType": {"sportTypeId": 1, "sportTypeKey": "running"},
            "estimatedDurationInSecs": km * 330, "workoutSegments": [{"segmentOrder": 1, "workoutSteps": [
                {"type": "ExecutableStepDTO", "stepOrder": 1, "stepType": {"stepTypeId": 3, "stepTypeKey": "interval"},
                 "endCondition": {"conditionTypeId": 3, "conditionTypeKey": "distance"}, "endConditionValue": km * 1000}]}]}


def run(day: date, km: float, aid: int) -> dict:
    return {"activityId": aid, "startTimeLocal": f"{day} 07:30:00", "activityName": "Morning run",
            "activityType": {"typeKey": "running"}, "distance": km * 1000, "duration": km * 330}


USERS = iter(range(1, 100))


class World:
    """One person with a calendar: (day offset from this Monday, name, km)."""

    def __init__(self, *sessions, runs=()):
        self.g = Garmin()
        self.g.scheduled = []
        self.g.runs = [run(MONDAY + timedelta(days=d), km, 9000 + n) for n, (d, km) in enumerate(runs)]
        session_mod.build_client = lambda **_: self.g
        email = f"history{next(USERS)}@example.test"
        self.hash = store.email_fingerprint(email)
        self.token = store.save_user(session_mod.mask_email(email), '{"di_token": "x"}', email_hash=self.hash, email=email)
        self.ids = {}
        for d, name, km in sessions:
            self.add(d, name, km)

    def add(self, d: int, name: str, km: float) -> int:
        wid = self.g.upload_workout(workout(name, km))["workoutId"]
        self.g.schedule_workout(wid, (MONDAY + timedelta(days=d)).isoformat())
        self.ids[name] = wid
        return wid

    def ask(self, make):
        # A new Garmin session of their own each time, as hosted._as_person makes one.
        mine = session_mod.use_session(session_mod.GarminSession(
            tokenstore=lambda: store.load_blob(self.token), on_refresh=lambda blob: None, owner=self.token))
        held = official.use(self.token)
        garmin_cache.forget(self.token)    # as after the cache's few minutes: Garmin is asked again
        try:
            return asyncio.run(make())
        finally:
            official.reset(held)
            session_mod.reset_session(mine)

    def plan(self, label=None):
        return self.ask(lambda: server.get_plan(label))

    def sid(self, name: str) -> int:
        return next(s["id"] for s in self.g.scheduled if s["workoutId"] == self.ids[name])


def week(plan: dict, monday: date) -> dict:
    return next((w for w in plan.get("weeks") or [] if w["starts"] == monday.isoformat()), {})


def names(w: dict) -> list:
    return [(s["name"], s["status"]) for s in w.get("sessions") or []]


LAST = MONDAY - timedelta(weeks=1)
BLOCK = [(-7, "Easy 8 km · A1", 8), (-5, "Threshold 3 x 2 km · A1", 10), (-1, "Long 18 km · A1", 18),
         (0, "Easy 6 km · A1", 6), (2, "Today 7 km · A1", 7), (4, "Tempo 9 km · A1", 9)]
RAN = [(-7, 8.1), (-5, 10.2), (-1, 18.0), (0, 6.0)]


def test_deleted_after_a_read() -> None:
    w = World(*BLOCK, runs=RAN)
    before = w.plan()
    for name in ("Easy 8 km · A1", "Threshold 3 x 2 km · A1", "Long 18 km · A1", "Easy 6 km · A1"):
        w.g.delete_workout(w.ids[name])
    after = w.plan()
    a, b = week(before, LAST), week(after, LAST)
    check("last week's planned total is the same after its workouts are deleted", a["planned_km"] == b["planned_km"] == 36, (a, b))
    check("its sessions are still done", names(a) == names(b) and all(s == "done" for _, s in names(b)), names(b))
    check("its runs are not extras", not b.get("extra"), b.get("extra"))
    check("this week's past day too", names(week(after, MONDAY))[0] == ("Easy 6 km", "done"), names(week(after, MONDAY)))
    kinds = lambda x: [s["type"] for s in x["sessions"]]  # noqa: E731
    check("each keeps its kind", kinds(a) == kinds(b), (kinds(a), kinds(b)))
    check("the plan still starts where it did", after["current_plan"]["starts"] == before["current_plan"]["starts"]
          and after["current_plan"]["week"] == 2, after.get("current_plan"))
    check("a deleted one says so and offers no workout", all(s.get("off_calendar") and "workout_id" not in s for s in b["sessions"]))
    check("a live one says nothing", not any(s.get("off_calendar") for s in a["sessions"]))
    by_code = w.plan("A1")
    check("read by its code it is whole as well", by_code["completed"] == 4 and by_code["sessions_total"] == 6, by_code.get("sessions_total"))
    progress = w.ask(lambda: server.get_progress(3))
    check("get_progress agrees", progress["completed"] == 4 and not progress["unplanned"], progress)


def test_live_wins_today_and_ahead() -> None:
    w = World(*BLOCK, runs=RAN)
    w.plan()
    for name in ("Today 7 km · A1", "Tempo 9 km · A1"):
        w.g.delete_workout(w.ids[name])
    left = names(week(w.plan(), MONDAY))
    check("deleting today's and a coming session takes them off", left == [("Easy 6 km", "done")], left)


def test_workout_changed_later() -> None:
    w = World(*BLOCK, runs=RAN)
    w.plan()
    wid = w.ids["Long 18 km · A1"]
    w.g.update_workout(wid, workout("Long 24 km · B1", 24))
    s = week(w.plan(), LAST)["sessions"][-1]
    check("a past session keeps the name and size it was planned with", (s["name"], s["planned_km"]) == ("Long 18 km", 18), s)
    check("and stays live: it can still be opened", s.get("workout_id") == wid and not s.get("off_calendar"))


def test_uploaded_again() -> None:
    w = World(*BLOCK, runs=RAN)
    w.plan()
    w.g.delete_workout(w.ids["Long 18 km · A1"])
    w.add(-1, "Long 18 km · B1", 18)
    w.g.delete_workout(w.ids["Easy 8 km · A1"])
    w.add(-7, "Recovery jog · B1", 5)
    got = week(w.plan(), LAST)
    check("deleted and uploaded again: one session each, as planned", names(got) == [
        ("Easy 8 km", "done"), ("Threshold 3 x 2 km", "done"), ("Long 18 km", "done")] and got["planned_km"] == 36, names(got))
    got = week(w.plan(), LAST)
    check("and the same on the next read", len(got["sessions"]) == 3 and got["planned_km"] == 36, names(got))


def test_moved_not_doubled() -> None:
    w = World((-7, "Easy 8 km · A1", 8), (-6, "Hills 7 km · A1", 7), (0, "Easy 5 km · A1", 5), (4, "Tempo 9 km · A1", 9))
    check("a missed session is missed", ("Easy 8 km", "missed") in names(week(w.plan(), LAST)))
    # Moved in Garmin Connect: off its day, on another, as a new entry.
    wid = w.ids["Hills 7 km · A1"]
    w.g.unschedule_workout(w.sid("Hills 7 km · A1"))
    w.g.schedule_workout(wid, (MONDAY - timedelta(days=3)).isoformat())
    got = names(week(w.plan(), LAST))
    check("moved within the week, it shows once", got.count(("Hills 7 km", "missed")) == 1, got)
    # Moved in Daash, further than a week.
    day = (MONDAY + timedelta(days=0)).isoformat()
    w.ask(lambda: app.move(day, (TODAY + timedelta(days=8)).isoformat()))
    got = w.plan()
    check("moved in the app, it is only on its new day", sum(s["name"] == "Easy 5 km" for x in got["weeks"] for s in x["sessions"]) == 1,
          [names(x) for x in got["weeks"]])
    w.ask(lambda: server.move_workouts([{"date": LAST.isoformat(), "to": (TODAY + timedelta(days=9)).isoformat()}]))
    got = w.plan()
    check("moved by an assistant, the same", sum(s["name"] == "Easy 8 km" for x in got["weeks"] for s in x["sessions"]) == 1,
          [names(x) for x in got["weeks"]])


def test_skipped_in_the_app() -> None:
    w = World((-7, "Easy 8 km · A1", 8), (-6, "Hills 7 km · A1", 7), (4, "Tempo 9 km · A1", 9))
    w.plan()
    w.ask(lambda: app.skip(LAST.isoformat()))
    check("a missed session taken off in the app stays off", names(week(w.plan(), LAST)) == [("Hills 7 km", "missed")],
          names(week(w.plan(), LAST)))
    w.g.delete_workout(w.ids["Hills 7 km · A1"])
    try:
        w.ask(lambda: app.move((LAST + timedelta(days=1)).isoformat(), TODAY.isoformat()))
        check("a deleted one can't be moved", False)
    except app.EditError as exc:
        check("a deleted one can't be moved, and it says why", "no longer on your calendar" in str(exc), exc)


def test_a_copy_removed() -> None:
    w = World((-6, "Easy 8 km · A1", 8), (-6, "Easy 8 km · A1", 8), (-4, "Hills 7 km · A1", 7), (4, "Tempo 9 km · A1", 9))
    check("a session scheduled twice shows twice", len(week(w.plan(), LAST)["sessions"]) == 3)
    w.g.scheduled = w.g.scheduled[1:]
    check("deleting the duplicate removes it", len(week(w.plan(), LAST)["sessions"]) == 2, names(week(w.plan(), LAST)))


def test_weekly_workout() -> None:
    w = World((-7, "Gym run 5 km · A1", 5), (4, "Tempo 9 km · A1", 9))
    wid = w.ids["Gym run 5 km · A1"]
    for d in (0, 7, 14):
        w.g.schedule_workout(wid, (MONDAY + timedelta(days=d)).isoformat())
    w.plan()
    w.g.scheduled = [s for s in w.g.scheduled if s["date"] >= TODAY.isoformat()]
    got = w.plan()
    check("a workout used every week keeps its past days when only those are removed",
          names(week(got, LAST)) == [("Gym run 5 km", "missed")] and names(week(got, MONDAY))[0] == ("Gym run 5 km", "missed"),
          [names(x) for x in got["weeks"]])


def test_delete_tool_keeps_first() -> None:
    w = World(*BLOCK, runs=RAN)
    # Nobody has read the plan: the assistant goes straight to deleting.
    name = "Threshold 3 x 2 km · A1"
    w.ask(lambda: server.delete_workout(w.ids[name], confirm=name))
    reads = w.g.reads
    other = "Easy 8 km · A1"
    w.ask(lambda: server.delete_workout(w.ids[other], confirm=other))
    check("the calendar is read once for a run of deletes", w.g.reads == reads, w.g.reads - reads)
    got = week(w.plan(), LAST)
    check("delete_workout keeps the session it was, with its size", ("Threshold 3 x 2 km", "done") in names(got), names(got))
    check("and the week's total", got["planned_km"] == 36, got["planned_km"])


def test_everything_deleted() -> None:
    w = World(*BLOCK, runs=RAN)
    w.plan()
    w.g.scheduled = []
    got = w.plan()
    check("with every workout deleted the past weeks still read", "error" not in got and week(got, LAST).get("planned_km") == 36,
          str(got)[:200])


def test_kept_small_and_private() -> None:
    w = World((4, "Tempo 9 km · A1", 9))
    for d in range(1, 183):
        if d % 7:
            w.add(2 - d, f"Session number {d} with a long name · A1", 8)
    w.plan()
    with store._connect() as conn:
        blob = conn.execute("SELECT data_enc FROM plan_history WHERE person = ?", (w.hash,)).fetchone()[0]
    check("half a year of six a week is under 10 KB", len(blob) < 10_000, len(blob))
    check("and unreadable as it lies", b"Session" not in blob and b"2027" not in blob)
    rows = plan_history._load(w.hash)["rows"]
    check("nothing older than 26 weeks is kept", min(r["date"] for r in rows) >= (TODAY - timedelta(weeks=26)).isoformat())
    saves = []
    was, store.save_plan_history = store.save_plan_history, lambda *a: saves.append(a)
    try:
        w.plan()
    finally:
        store.save_plan_history = was
    check("a read that finds nothing new writes nothing", not saves, len(saves))
    check("no session name or plan history goes to analytics", "Session number" not in str(SENT) and "plan_history" not in str(SENT))
    store.forget_native(w.hash, w.token)
    check("deleting the account deletes it", store.plan_history(w.hash) is None)


def test_never_stops_the_plan() -> None:
    w = World(*BLOCK, runs=RAN)
    store.save_plan_history(w.hash, "not a history")
    check("an unreadable row is started again", "error" not in w.plan() and plan_history._load(w.hash)["rows"])

    def broken(*_):
        raise RuntimeError("database is locked")

    was, store.plan_history = store.plan_history, broken
    try:
        check("a store that can't answer leaves the plan as the calendar has it", len(week(w.plan(), LAST)["sessions"]) == 3)
    finally:
        store.plan_history = was
    session_mod.session.reset()
    held = official.use(None)
    try:
        check("a local install keeps nothing and still reads", "error" not in asyncio.run(server.get_plan()))
    finally:
        official.reset(held)


def test_progress_draws_the_weeks_get_plan_leaves_out() -> None:
    # Week 7 of a block. get_plan's calendar starts three weeks back, and the first three weeks were drawn empty (Jan 2).
    day = lambda w, d: -7 * (6 - w) + d  # noqa: E731
    block = [(day(w, d), f"{name} · C1", km) for w in range(8) for d, name, km in
             [(1, f"Threshold reps {w}", 12), (3, f"Easy {6 + w} km", 6 + w), (6, f"Long {16 + w} km", 16 + w)]]
    block += [(day(1, 5), "Parkrun race 5 km · C1", 5), (day(2, 5), "Shakeout 4 km (optional) · C1", 4)]
    w = World(*block, runs=[(d, km) for d, name, km in block if d < 0 and "optional" not in name])
    asked: list = []
    read = w.g.get_workout_by_id
    w.g.get_workout_by_id = lambda wid: (asked.append(wid), read(wid))[1]
    first = lambda a: {c["n"]: c["km"] for c in a["plan"]["plan"]["calendar"]}  # noqa: E731
    look = lambda: w.ask(lambda: progress_screen.payload(TODAY))  # noqa: E731
    a = look()
    check("every week of the plan has its planned km, the first ones too",
          first(a) == {n + 1: 34 + 2 * n + (5 if n == 1 else 0) for n in range(8)}, first(a))
    long = {x["n"]: x for x in a["plan"]["progress"]["fitness"]["long"]["weeks"]}
    check("its long runs have what was planned", [long[n]["plannedKm"] for n in (1, 2, 3, 4)] == [16, 17, 18, 19], long)
    check("and a past race that was run", long[2].get("race") == {"title": "Parkrun race 5 km", "km": 5}, long[2])
    early = {w.ids[name] for d, name, _ in block if d < day(3, 0) and "optional" not in name}
    check("their workouts were read", early <= set(asked), early - set(asked))
    asked.clear()
    check("once: the next look has them kept", first(look()) == first(a) and not early & set(asked), early & set(asked))
    for wid in early:
        w.g.delete_workout(wid)
    check("deleted since, they are still there", first(look()) == first(a), first(look()))

    was, server.planned_before = server.planned_before, None
    try:
        short = first(look())
        check("not read, those weeks are left out and the screen still opens", short[1] is None and short[7] == first(a)[7], short)
    finally:
        server.planned_before = was


if __name__ == "__main__":
    for fn in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        print(f"\n{fn.__name__[5:].replace('_', ' ')}")
        fn()
    print("\nall checks passed" if not FAILURES else f"\n{len(FAILURES)} check(s) failed: {FAILURES}")
    sys.exit(1 if FAILURES else 0)
