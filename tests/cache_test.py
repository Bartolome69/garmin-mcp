"""Garmin's answers kept in SQLite (garmin_mcp/garmin_cache.py).

    python tests/cache_test.py
"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

tmp = tempfile.mkdtemp()
os.environ["GARMIN_MCP_DB"] = str(Path(tmp) / "cache-test.sqlite3")
from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()

from garmin_mcp import garmin_cache as cache  # noqa: E402
from garmin_mcp import running_economy, store, telemetry  # noqa: E402

store.DB_PATH = Path(os.environ["GARMIN_MCP_DB"])

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail else ''}")
    if not ok:
        failures.append(name)


class Garmin:
    """Counts what reaches 'Garmin'."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.display_name = "someone"
        self.fail = False

    def _note(self, *call):
        self.calls.append(call)
        if self.fail:
            raise RuntimeError("Garmin fell over")

    def get_sleep_data(self, day):
        self._note("sleep", day)
        return {"dailySleepDTO": {"calendarDate": day, "sleepTimeSeconds": 25200}}

    def get_activity_splits(self, activity_id):
        self._note("splits", activity_id)
        return {"lapDTOs": [{"distance": 1000}]}

    def get_activity_hr_in_timezones(self, activity_id):
        self._note("zones", activity_id)
        return []

    def get_activity(self, activity_id):
        self._note("activity", activity_id)
        return {"activityId": activity_id, "summaryDTO": {"startTimeLocal": self.started}}

    def get_activities_by_date(self, start, end, *rest):
        self._note("list", start, end)
        return [{"activityId": 1}]

    def get_activities(self, start, limit):
        self._note("recent", start, limit)
        return [{"activityId": 1}]

    def get_user_profile(self):
        self._note("profile")
        return {"ok": True}


def ts(utc: str) -> float:
    return datetime.fromisoformat(utc).replace(tzinfo=timezone.utc).timestamp()


print("how long a date stays fresh")
noon = ts("2026-11-25T12:00:00")
check("today: 15 minutes", cache.ttl_for(date(2026, 11, 25), noon) == 15 * 60)
check("yesterday: 6 hours", cache.ttl_for(date(2026, 11, 24), noon) == 6 * 3600)
check("two days ago and older: 7 days", cache.ttl_for(date(2026, 11, 23), noon) == 7 * 86400
      and cache.ttl_for(date(2026, 1, 1), noon) == 7 * 86400)
check("a date ahead (someone already in tomorrow): 15 minutes", cache.ttl_for(date(2026, 11, 26), noon) == 15 * 60)
late = ts("2026-11-26T04:00:00")  # 20:00 on the 25th in California
check("California's evening still counts the 25th as today, though UTC is on the 26th",
      cache.ttl_for(date(2026, 11, 25), late) == 15 * 60)
check("from 12:00 UTC on the 26th the 25th is yesterday everywhere",
      cache.ttl_for(date(2026, 11, 25), ts("2026-11-26T12:30:00")) == 6 * 3600)

print("\nrunning economy (Jan 1)")


class Economy:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def connectapi(self, path, **kwargs):
        self.asked.append(kwargs["params"])
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


scored = [{"calendarDate": "2026-12-20", "score": 202, "classification": "WELL_TRAINED"},
          {"calendarDate": "2026-12-27", "score": None, "classification": None}]
e = Economy(scored)
ec = cache.view(e, "economy-a")
got = [running_economy.read(ec, "2026-10-01", "2026-12-31") for _ in range(2)]
check("scored days only, and the second read comes from the cache",
      got[0] == got[1] == scored[:1] and len(e.asked) == 1, str((got, e.asked)))
check("shown with Garmin's rating and date", running_economy.latest(got[0]).items() >= {
    "ml_per_kg_per_km": 202, "class": "Well trained", "as_of": "2026-12-20"}.items())
for name, nothing in (("no strap", []), ("no content", None), ("blank days", scored[1:]),
                      ("not found", RuntimeError("API Error 404"))):
    e = Economy(nothing)
    ec = cache.view(e, f"economy-{name}")
    got = [running_economy.read(ec, "2026-10-01", "2026-12-31") for _ in range(2)]
    check(f"{name}: nothing shown, and not asked again straight away",
          got == [[], []] and len(e.asked) == 1 and running_economy.latest(got[0]) is None, str(got))
odd = [{"calendarDate": "2026-12-20", "score": s} for s in (0, 7, 9000, True, "202")] + ["x", {"score": 200}]
check("a score outside what these units can be isn't shown", running_economy.read(Economy(odd), "a", "b") == [])
e = Economy(RuntimeError("429 Too Many Requests"))
ec = cache.view(e, "economy-busy")
failed = 0
for _ in range(2):
    try:
        running_economy.read(ec, "2026-10-01", "2026-12-31")
    except RuntimeError:
        failed += 1
check("a failed read says so and isn't kept as empty", failed == 2 and len(e.asked) == 2)

print("\nreads through a person's client")
g = Garmin()
c = cache.view(g, "person-a")
telemetry.take()
today = date.today().isoformat()
first = c.get_sleep_data(today)
second = c.get_sleep_data(today)
check("the second read of the same night comes from the cache", len(g.calls) == 1 and first == second, str(g.calls))
counts = telemetry.take()
check("one miss, then one hit, counted", counts.get("cache_misses") == 1 and counts.get("cache_hits") == 1, str(counts))
other = cache.view(g, "person-b")
other.get_sleep_data(today)
check("never another person's answer", len(g.calls) == 2)
c.get_activity_splits(99)
c.get_activity_splits(99)
check("an activity's splits by id: fetched once", [x for x in g.calls if x[0] == "splits"] == [("splits", 99)])
row = sqlite3.connect(os.environ["GARMIN_MCP_DB"]).execute(
    "SELECT expires_at, payload FROM garmin_cache WHERE kind = 'activity_splits'").fetchone()
check("and kept for good", row[0] is None)
check("stored encrypted, not readable as it came from Garmin", b"lapDTOs" not in row[1] and b"1000" not in row[1])
check("the profile isn't cached (not one of the kinds)",
      (c.get_user_profile(), c.get_user_profile()) and [x for x in g.calls if x[0] == "profile"] == [("profile",), ("profile",)])
check("attributes pass straight through", c.display_name == "someone")

print("\na night that hasn't synced yet (BAR-121)")


class Unsynced:
    """Garmin before the morning sync: the night is empty until `synced` is set."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.synced = False

    def get_sleep_data(self, day):
        self.calls.append(("sleep", day))
        return {"dailySleepDTO": {"calendarDate": day, "sleepTimeSeconds": 27000 if self.synced else None}}

    def get_hrv_data(self, day):
        self.calls.append(("hrv", day))
        return {"hrvSummary": {"calendarDate": day, "lastNightAvg": 48}} if self.synced else None

    def get_sleep_daily(self, start, end):
        self.calls.append(("sleep_range", start, end))
        rows = [{"calendarDate": start, "values": {"totalSleepTimeInSeconds": 25000}}]
        rows.append({"calendarDate": end, "values": {"totalSleepTimeInSeconds": 27000 if self.synced else None}})
        return rows

    def get_hrv_data_range(self, start, end):
        self.calls.append(("hrv_range", start, end))
        rows = [{"calendarDate": start, "lastNightAvg": 50}]
        if self.synced:
            rows.append({"calendarDate": end, "lastNightAvg": 48})
        return {"hrvSummaries": rows}


u = Unsynced()
uc = cache.view(u, "person-unsynced")
telemetry.take()
before = uc.get_sleep_data(today)
u.synced = True
after = uc.get_sleep_data(today)
check("an empty night isn't kept: once the watch syncs, the next read has it",
      before["dailySleepDTO"]["sleepTimeSeconds"] is None and after["dailySleepDTO"]["sleepTimeSeconds"] == 27000
      and len(u.calls) == 2, str(u.calls))
uc.get_sleep_data(today)
check("and the full night is then cached as before", len(u.calls) == 2, str(u.calls))
check("each skip is counted", telemetry.take().get("cache_skipped_missing_night") == 1)
u.synced = False
uc.get_hrv_data(today)
u.synced = True
check("the same for overnight HRV", (uc.get_hrv_data(today) or {}).get("hrvSummary", {}).get("lastNightAvg") == 48)
yesterday = (date.today() - timedelta(days=1)).isoformat()
week_ago = (date.today() - timedelta(days=7)).isoformat()
u.synced, u.calls = False, []
uc.get_sleep_daily(week_ago, yesterday)
u.synced = True
rows = uc.get_sleep_daily(week_ago, yesterday)
check("a sleep range whose last night is missing isn't kept (yesterday's too)",
      len(u.calls) == 2 and rows[-1]["values"]["totalSleepTimeInSeconds"] == 27000, str(u.calls))
u.synced, u.calls = False, []
uc.get_hrv_data_range(week_ago, today)
u.synced = True
got = uc.get_hrv_data_range(week_ago, today)
check("nor an HRV range missing its last night", len(u.calls) == 2 and len(got["hrvSummaries"]) == 2, str(u.calls))
long_ago = (date.today() - timedelta(days=10)).isoformat()
u.synced, u.calls = False, []
uc.get_sleep_data(long_ago)
uc.get_sleep_data(long_ago)
check("an empty night from days ago is still cached: it isn't coming", len(u.calls) == 1, str(u.calls))
check("night_missing reads Connect's shapes", cache.night_missing("sleep", {"dailySleepDTO": {"sleepTimeSeconds": 1}}, None) is False
      and cache.night_missing("sleep", {}, None) and cache.night_missing("hrv", None, None)
      and cache.night_missing("sleep_range", [], date(2026, 12, 8))
      and not cache.night_missing("hrv_range", [{"calendarDate": "2026-12-08", "lastNightAvg": 40}], date(2026, 12, 8)))

print("\nan activity's summary, which can be edited in the Garmin app")
g.started = (date.today() - timedelta(days=5)).isoformat() + "T07:00:00"
c.get_activity(1)
old = sqlite3.connect(os.environ["GARMIN_MCP_DB"]).execute(
    "SELECT expires_at FROM garmin_cache WHERE kind = 'activity' AND key = '1'").fetchone()[0]
check("five days old: kept for good", old is None)
g.started = date.today().isoformat() + "T07:00:00"
c.get_activity(2)
new = sqlite3.connect(os.environ["GARMIN_MCP_DB"]).execute(
    "SELECT expires_at - fetched_at FROM garmin_cache WHERE kind = 'activity' AND key = '2'").fetchone()[0]
check("this morning's: 15 minutes, so a note or a rename made in Garmin shows", new == 15 * 60, str(new))

print("\nlists and recent activities")
week_ago = (date.today() - timedelta(days=7)).isoformat()
c.get_activities_by_date(week_ago, today)
c.get_activities_by_date(week_ago, today)
check("a list up to today: cached", len([x for x in g.calls if x[0] == "list"]) == 1)
ttl = sqlite3.connect(os.environ["GARMIN_MCP_DB"]).execute(
    "SELECT expires_at - fetched_at FROM garmin_cache WHERE kind = 'activities'").fetchone()[0]
check("for 15 minutes, as it ends today", ttl == 15 * 60, str(ttl))
c.get_activities(0, 10)
c.get_activities(0, 10)
check("the latest few by count are never cached: a run just synced must show",
      len([x for x in g.calls if x[0] == "recent"]) == 2)

print("\nwhat isn't cached")
g.fail = True
try:
    c.get_sleep_data("2026-01-01")
except RuntimeError:
    pass
g.fail = False
c.get_sleep_data("2026-01-01")
check("a failed read isn't kept: the next one goes to Garmin", [x for x in g.calls if x == ("sleep", "2026-01-01")]
      == [("sleep", "2026-01-01"), ("sleep", "2026-01-01")])
check("no owner (the local install): the client is used as it is", cache.view(g, None) is g)


class Empty(Garmin):
    def get_activity_hr_in_timezones(self, activity_id):
        self._note("zones", activity_id)
        return []


e = Empty()
ec = cache.view(e, "person-a")
ec.get_activity_hr_in_timezones(5)
ec.get_activity_hr_in_timezones(5)
check("an empty answer by id isn't kept for good (it may not be there yet)", len(e.calls) == 2)


class Huge(Garmin):
    def get_activity_splits(self, activity_id):
        self._note("splits", activity_id)
        return {"noise": os.urandom(400_000).hex()}


h = Huge()
hc = cache.view(h, "person-a")
hc.get_activity_splits(7)
hc.get_activity_splits(7)
check("an answer too big to be worth storing is skipped", len(h.calls) == 2)

print("\nafter a write")
c.get_sleep_data(today)
before = len(g.calls)
cache.after_write("person-a", "create_workout")
c.get_sleep_data(today)
check("a workout write leaves sleep alone", len(g.calls) == before)
cache.put("person-a", "calendar", "2026-11", {"x": 1}, 600)
cache.after_write("person-a", "schedule_workout")
check("but drops the person's calendar and plan entries", cache.get("person-a", "calendar", "2026-11") == (False, None))
c.get_activity(2)
calls = len(g.calls)
cache.after_write("person-a", "update_activity")
c.get_activity(2)
c.get_activities_by_date(week_ago, today)
check("editing an activity drops its summary and the lists", len(g.calls) == calls + 2)
check("someone else's entries are untouched", cache.get("person-b", "sleep", today)[0])

print("\nwhen someone leaves")
cache.put("token-x", "sleep", today, {"x": 1}, 600)
store.delete_user("token-x")
check("deleting their account deletes what Garmin said about them", cache.get("token-x", "sleep", today) == (False, None))

print("\npruning")
now = int(datetime.now(timezone.utc).timestamp())
cache.put("p", "sleep", "old", {"x": 1}, 10, now=now - 100)
cache.put("p", "activity_splits", "unread", {"x": 1}, None, now=now - 40 * 86400)
cache.put("p", "activity_splits", "read", {"x": 1}, None, now=now - 2 * 86400)
cache.prune(now)
left = {k for (k,) in sqlite3.connect(os.environ["GARMIN_MCP_DB"]).execute(
    "SELECT key FROM garmin_cache WHERE user_id = 'p'")}
check("expired entries and long-unread kept ones go; recent ones stay", left == {"read"}, str(left))

print("\nrecordings go sooner, and the whole cache has a size cap")
now = int(datetime.now(timezone.utc).timestamp())
cache.put("q", "activity_recording", "stale", {"x": 1}, None, now=now - 10 * 86400)
cache.put("q", "activity_recording", "fresh", {"x": 1}, None, now=now - 3 * 86400)
cache.put("q", "activity_splits", "ten-days", {"x": 1}, None, now=now - 10 * 86400)
cache.prune(now)
left = {k for (k,) in sqlite3.connect(os.environ["GARMIN_MCP_DB"]).execute("SELECT key FROM garmin_cache WHERE user_id = 'q'")}
check("a recording unread for a week goes; other kinds keep their 30 days", left == {"fresh", "ten-days"}, str(left))
cache.clear()
for i in range(10):
    cache.put("cap", "activity_splits", f"k{i}", {"pad": "x" * 6000, "n": i}, None, now=now - (10 - i) * 3600)
with cache._conn() as conn:
    size = conn.execute("SELECT SUM(LENGTH(payload)) FROM garmin_cache").fetchone()[0]
    dropped = cache._trim_to_cap(conn, cap=size // 2)
    after = conn.execute("SELECT SUM(LENGTH(payload)) FROM garmin_cache").fetchone()[0]
    kept = {k for (k,) in conn.execute("SELECT key FROM garmin_cache")}
check("over the cap, the entries read longest ago go first, to 90% of it",
      dropped > 0 and after <= size // 2 * 0.9 + 1 and "k9" in kept and "k0" not in kept, f"{dropped} {after} {kept}")
with cache._conn() as conn:
    check("under the cap nothing goes", cache._trim_to_cap(conn, cap=10**9) == 0)

print("\nthe tidy goes in small steps, and nobody waits for it (Dec 28)")
cache.clear()
now = int(datetime.now(timezone.utc).timestamp())
for i in range(95):
    cache.put("s", "activity_splits", f"old{i}", {"n": i}, 10, now=now - 100)
cache.put("s", "activity_splits", "kept", {"n": 1}, None, now=now)
writes: list[str] = []
conn = cache._conn()
conn.set_trace_callback(lambda q: writes.append(q.split()[0]) if q.split()[0] in ("BEGIN", "DELETE", "COMMIT") else None)
dropped = cache.prune(now)
conn.set_trace_callback(None)
steps = -(-95 // cache.PRUNE_BATCH)
check("each step is its own short transaction", dropped == 95 and writes == ["BEGIN", "DELETE", "COMMIT"] * steps, f"{dropped} {writes}")

cache.put("s", "activity_splits", "again", {"n": 1}, 10, now=now - 100)
found = [r for (r,) in conn.execute("SELECT rowid FROM garmin_cache WHERE key = 'again'")]
with conn:
    conn.execute("UPDATE garmin_cache SET expires_at = ? WHERE key = 'again'", (now + 600,))
check("an entry kept again after it was found stays",
      cache._drop(conn, found, "expires_at <= ?", (now,)) == 0 and cache.get("s", "activity_splits", "again")[0])

real, ran, go = cache.prune, threading.Event(), threading.Event()
cache.prune = lambda at: (go.wait(5), ran.set())
cache._pruned[0] = 0
began = time.monotonic()
cache.put("s", "activity_splits", "new", {"n": 1}, 600)
cache.put("s", "activity_splits", "newer", {"n": 1}, 600)
quick = time.monotonic() - began
started = sum(t.name == "garmin-prune" for t in threading.enumerate())
go.set()
check("the answer being kept doesn't wait for it, and only one runs", quick < 2 and started == 1 and ran.wait(5), f"{quick:.2f}s {started}")
cache.prune = real

print("\na run just synced, or a pull")
cache.clear()
now = time.time()
cache.put("r", "activities", "2026-12-15|2026-12-17", [{"activityId": 1}], cache.TODAY_S, now=now)
cache.put("r", "activities", "2026-12-10|2026-12-16", [{"activityId": 1}], cache.YESTERDAY_S, now=now)
def back(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


# The plan's weeks before last week, a list of their own kept a week: a run can sync that late (Dec 22).
cache.put("r", "activities", f"{back(40)}|{back(13)}", [{"activityId": 2}], cache.OLDER_S, now=now)
OLD = f"{back(80)}|{back(50)}"
cache.put("r", "activities", OLD, [{"activityId": 0}], cache.OLDER_S, now=now)
cache.put("r", "sleep", "2026-12-17", {"x": 1}, cache.TODAY_S, now=now)
cache.put("r", "activity_splits", "1", {"x": 1}, None, now=now)
cache.put("other", "activities", "2026-12-15|2026-12-17", [{"activityId": 9}], cache.TODAY_S, now=now)
gone = cache.forget_recent("r")
with cache._conn() as conn:
    left = {(u, k, key) for u, k, key in conn.execute("SELECT user_id, kind, key FROM garmin_cache")}
check("the last weeks' activity lists go; older lists, other kinds and other people stay",
      gone == 3 and left == {("r", "activities", OLD), ("r", "sleep", "2026-12-17"),
                             ("r", "activity_splits", "1"), ("other", "activities", "2026-12-15|2026-12-17")}, f"{gone} {left}")
check("nobody to forget for is a no-op", cache.forget_recent(None) == 0)

print("\nwhat a session remembers of a plan, saved between visits (Dec 22)")
from garmin_mcp import session as session_mod  # noqa: E402

cache.clear()


class PlanGarmin:
    def __init__(self) -> None:
        self.reads: list = []
        self.name = "Easy 8k"
        self.client = self

    def dumps(self) -> str:
        return "{}"

    def get_workout_by_id(self, wid):
        self.reads.append(wid)
        return {"workoutId": wid, "workoutName": self.name}

    def get_scheduled_workouts(self, year, month):
        self.reads.append((year, month))
        return {"calendarItems": []}


plan_garmin = PlanGarmin()


def visit(owner: str = "s") -> session_mod.GarminSession:
    s = session_mod.GarminSession(tokenstore="{}", owner=owner)
    s._client = plan_garmin
    return s


def workout(s, ttl=cache.SAVED_S, wid=5):
    return s.remembered(("workout", wid), ttl, lambda c: c.get_workout_by_id(wid))


def older(seconds: int) -> None:
    cache.settle()
    with cache._conn() as conn:
        conn.execute("UPDATE garmin_cache SET fetched_at = fetched_at - ?", (seconds,))


first = visit()
workout(first)
this = date.today().replace(day=1)
far = (this - timedelta(days=70))
for day in (this, far):
    first.remembered(("calendar", day.year, day.month), 60, lambda c, d=day: c.get_scheduled_workouts(d.year, d.month))
older(12 * 3600)
kept = {key for key, _, _ in cache.saved("s")}
check("a workout and a past month are saved; this month, always read again, isn't",
      kept == {("workout", 5), ("calendar", far.year, far.month)}, str(kept))
plan_garmin.reads.clear()
second = visit()
check("a new session knows nothing until it recalls", not second.knows(("workout", 5), cache.SAVED_S))
second.recall()
check("then the plan's workouts cost no read", workout(second)["workoutName"] == "Easy 8k" and not plan_garmin.reads)
check("and they are as old as they are: a caller wanting a fresh one still asks Garmin",
      not second.knows(("workout", 5), 3600) and workout(second, 600) and plan_garmin.reads == [5], str(plan_garmin.reads))
check("someone else's session recalls none of it", (lambda s: (s.recall(), s.peek(("workout", 5)))[1])(visit("t")) is None)

older(12 * 3600)
third = visit()
third.recall()
plan_garmin.name = "Easy 10k"  # edited in the Garmin app
plan_garmin.reads.clear()
third.refresh_later(("workout", 5), 86400, lambda c: c.get_workout_by_id(5))
session_mod._refresher.submit(lambda: None).result()
check("one read within the limit isn't refreshed", not plan_garmin.reads)
check("an old one answers as it was", workout(third)["workoutName"] == "Easy 8k")
third.refresh_later(("workout", 5), 3600, lambda c: c.get_workout_by_id(5))
session_mod._refresher.submit(lambda: None).result()
check("and is current by the next look", workout(third)["workoutName"] == "Easy 10k" and plan_garmin.reads == [5])

third.forget()
cache.settle()
check("a write or a pull drops the saved copies too", cache.saved("s") == [] and third.peek(("workout", 5)) is None)
workout(third)
fourth = visit()
fourth.forget()
fourth.recall()
check("a pull on a new session starts from Garmin, not from what was saved", fourth.peek(("workout", 5)) is None)


def meanwhile(c):
    fourth.forget()  # a write lands while this read is on its way
    return c.get_workout_by_id(5)


fourth.remembered(("workout", 5), 600, meanwhile)
cache.settle()
check("a read overtaken by a write isn't kept", fourth.peek(("workout", 5)) is None and cache.saved("s") == [])
workout(fourth)
cache.forget("s")
cache.settle()
check("deleting the account leaves nothing, a save on its way included", cache.saved("s") == [])

print("\nthe disk watch")
from garmin_mcp import memwatch  # noqa: E402
dw = memwatch.DiskWatch(warn_pct=70, warn_every=12 * 3600)
check("quiet below the line, one alert at it, none again for 12 hours, then again",
      [dw.should_warn(p, t) for p, t in [(50, 0), (71, 60), (75, 120), (80, 12 * 3600 + 61), (60, 13 * 3600), (72, 13 * 3600 + 60)]]
      == [False, True, False, True, False, True])
check("it reads the volume the database is on", set(memwatch.disk_figures(os.environ["GARMIN_MCP_DB"].rsplit("/", 1)[0]))
      == {"disk_used_pct", "disk_free_mb", "disk_total_mb"})

print()
if failures:
    print(f"{len(failures)} check(s) failed: {', '.join(failures)}")
    raise SystemExit(1)
print("all checks passed")
