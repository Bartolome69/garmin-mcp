"""Garmin's answers kept in SQLite (garmin_mcp/garmin_cache.py).

    python tests/cache_test.py
"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

tmp = tempfile.mkdtemp()
os.environ["GARMIN_MCP_DB"] = str(Path(tmp) / "cache-test.sqlite3")
from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()

from garmin_mcp import garmin_cache as cache  # noqa: E402
from garmin_mcp import store, telemetry  # noqa: E402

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
cache._pruned[0] = 0
cache._maybe_prune(now)
left = {k for (k,) in sqlite3.connect(os.environ["GARMIN_MCP_DB"]).execute(
    "SELECT key FROM garmin_cache WHERE user_id = 'p'")}
check("expired entries and long-unread kept ones go; recent ones stay", left == {"read"}, str(left))

print("\nrecordings go sooner, and the whole cache has a size cap")
now = int(datetime.now(timezone.utc).timestamp())
cache.put("q", "activity_recording", "stale", {"x": 1}, None, now=now - 10 * 86400)
cache.put("q", "activity_recording", "fresh", {"x": 1}, None, now=now - 3 * 86400)
cache.put("q", "activity_splits", "ten-days", {"x": 1}, None, now=now - 10 * 86400)
cache._pruned[0] = 0
cache._maybe_prune(now)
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

print("\na run just synced, or a pull")
cache.clear()
now = time.time()
cache.put("r", "activities", "2026-12-15|2026-12-17", [{"activityId": 1}], cache.TODAY_S, now=now)
cache.put("r", "activities", "2026-12-10|2026-12-16", [{"activityId": 1}], cache.YESTERDAY_S, now=now)
cache.put("r", "activities", "2026-11-01|2026-11-30", [{"activityId": 0}], cache.OLDER_S, now=now)
cache.put("r", "sleep", "2026-12-17", {"x": 1}, cache.TODAY_S, now=now)
cache.put("r", "activity_splits", "1", {"x": 1}, None, now=now)
cache.put("other", "activities", "2026-12-15|2026-12-17", [{"activityId": 9}], cache.TODAY_S, now=now)
gone = cache.forget_recent("r")
with cache._conn() as conn:
    left = {(u, k, key) for u, k, key in conn.execute("SELECT user_id, kind, key FROM garmin_cache")}
check("today's and yesterday's activity lists go; older lists, other kinds and other people stay",
      gone == 2 and left == {("r", "activities", "2026-11-01|2026-11-30"), ("r", "sleep", "2026-12-17"),
                             ("r", "activity_splits", "1"), ("other", "activities", "2026-12-15|2026-12-17")}, f"{gone} {left}")
check("nobody to forget for is a no-op", cache.forget_recent(None) == 0)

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
