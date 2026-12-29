"""Garmin's answers, kept in SQLite (Nov 25).

The answers a session remembered lived in memory and went at every restart
and every idle sweep, so the same reads went back to Garmin again and again.
Now a read of one of the kinds below is answered from the `garmin_cache`
table when it's fresh enough, and only goes to Garmin on a miss:

- an activity by id (its splits, zones, recording, weather, sets): kept for
  good. Its summary (get_activity: name, notes, how it felt) can still be
  edited in the Garmin app for a while, so that one is kept by its date like
  the rest until it's two days old, then for good;
- activity lists, sleep, HRV, readiness, body battery and the day's stats, by
  date: today's for 15 minutes, yesterday's for 6 hours, anything older for 7
  days. The latest few activities by count (get_activities) aren't kept: that
  is how a newly synced run is noticed.

- a plan's workouts and the calendar's months, for a week (Dec 22, see
  "saved" below): what the plan is drawn from, so the first look of a day
  doesn't read them all from Garmin again.

A night that isn't there yet (sleep or HRV for today or yesterday, or a range
ending then whose last night is missing) isn't kept at all (Dec 8, BAR-121).
Garmin answers "no sleep" until the watch syncs, so a read made before the
morning sync used to serve "No sleep recorded" for the next 15 minutes, and
the recovery trends missed that night's sleep and HRV, after the night had
arrived.

"Today" is anyone's today: a date counts as today until it has ended
everywhere (12:00 UTC the next day), so someone in California late in their
evening isn't served a six-hour-old copy of their own today.

It sits in front of the Garmin client a session hands to each call
(CachedClient), so every caller gets it, background jobs included. Writes
are never cached; after one, the person's affected entries are dropped. Each
payload is compressed and encrypted with the server's key, like everything
else stored about someone. Nothing is cached for a session with no owner
(the single-user local install) or for answers that came from the official
API, which are already in the database.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Sequence

from . import telemetry

log = logging.getLogger(__name__)

ENABLED = os.environ.get("GARMIN_CACHE", "on") != "off"
TODAY_S = int(os.environ.get("GARMIN_CACHE_TODAY_S", 15 * 60))
YESTERDAY_S = int(os.environ.get("GARMIN_CACHE_YESTERDAY_S", 6 * 3600))
OLDER_S = int(os.environ.get("GARMIN_CACHE_OLDER_S", 7 * 86400))
FOREVER = None
# A recording can be large; past this (compressed) it isn't worth the disk
# and the off-site copy of every write.
MAX_PAYLOAD = 256 * 1024
# Kept-for-good entries nobody has read for this long go, so the table only
# holds what people come back to.
UNREAD_DAYS = 30
# Dec 4: recordings are the biggest entries (about 95 KB each, 264 MB of the
# 558 MB the cache had reached when the disk filled), so they go sooner.
UNREAD_DAYS_BY_KIND = {"activity_recording": 7}
# The whole cache stays under this (payload bytes). Past it, the entries read
# longest ago go first, down to 90% of it. A cache can always be refetched.
MAX_BYTES = int(float(os.environ.get("GARMIN_CACHE_MAX_MB", "400")) * 1024 * 1024)
PRUNE_EVERY_S = 3600
# Entries dropped in one go, and the gap in which other writes get their turn. The first tidy waits
# until the start-up rush for the database is over.
PRUNE_BATCH = 20
PRUNE_PAUSE_S = 0.05
PRUNE_FIRST_S = 600

SCHEMA = """
CREATE TABLE IF NOT EXISTS garmin_cache (
    user_id     TEXT NOT NULL,
    kind        TEXT NOT NULL,
    key         TEXT NOT NULL,
    payload     BLOB NOT NULL,
    fetched_at  INTEGER NOT NULL,
    expires_at  INTEGER,
    read_at     INTEGER NOT NULL,
    PRIMARY KEY (user_id, kind, key)
);
CREATE INDEX IF NOT EXISTS garmin_cache_expires ON garmin_cache(expires_at);
"""

# Client method -> (kind, how its arguments give the key, how they give the date).
# by_id kinds are kept for good; dated kinds expire by the date they're for.
_BY_ID = {
    "get_activity_splits": "activity_splits",
    "get_activity_hr_in_timezones": "activity_hr_zones",
    "get_activity_power_in_timezones": "activity_power_zones",
    "get_activity_details": "activity_recording",
    "get_activity_weather": "activity_weather",
    "get_activity_exercise_sets": "activity_sets",
}
_ONE_DAY = {
    "get_sleep_data": "sleep",
    "get_hrv_data": "hrv",
    "get_training_readiness": "readiness",
    "get_morning_training_readiness": "readiness_morning",
    "get_body_battery_events": "body_battery_events",
    "get_stats": "stats",
    "get_user_summary": "stats",
    # Nov 30: the grouped tools for the password route (extended_tools.py). Not the ones other
    # tools already read uncached for something that must be current (get_training_status names
    # the primary watch, get_max_metrics and the scores are read over ranges ending today).
    "get_stress_data": "stress",
    "get_spo2_data": "spo2",
    "get_respiration_data": "respiration",
    "get_heart_rates": "heart_rates",
    "get_hydration_data": "hydration",
}
_RANGE = {
    "get_activities_by_date": "activities",
    "get_body_battery": "body_battery",
    "get_hrv_data_range": "hrv_range",
    "get_sleep_daily": "sleep_range",
    "get_weigh_ins": "weigh_ins",
    "get_body_composition": "body_composition",
}
# Kinds a write can change: dropped for the person after any write, and the
# activity ones after update_activity.
AFTER_WRITE = {"calendar", "plan"}
AFTER_ACTIVITY_EDIT = {"activity", "activities"}
# Dec 17: what a newly synced run changes. Today's activity list was kept for
# 15 minutes, so a run that synced just after a read stayed off Today (and its
# session stayed "next") until the copy expired, pull to refresh or not.
AFTER_NEW_RUN = {"activities"}
# How far back a list can end and still be one a late sync or an edit changes (Dec 22:
# the plan reads its older weeks as a list of their own, which is kept a week).
RECENT_DAYS = 35

_local = threading.local()
_schema_done: dict[str, bool] = {}
_pruned = [time.time() - PRUNE_EVERY_S + PRUNE_FIRST_S]
_prune_lock = threading.Lock()
_cipher_cache: list[Any] = []


def _db_path() -> str:
    from . import store
    return str(store.DB_PATH)


def _conn():
    import sqlite3

    path = _db_path()
    held = getattr(_local, "conns", None)
    if held is None:
        held = _local.conns = {}
    conn = held.get(path)
    if conn is None:
        conn = sqlite3.connect(path, timeout=30, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        if not _schema_done.get(path):
            conn.executescript(SCHEMA)
            _schema_done[path] = True
        held[path] = conn
    return conn


def _cipher():
    if not _cipher_cache:
        from . import store
        _cipher_cache.append(store._cipher())
    return _cipher_cache[0]


def _seal(value: Any) -> bytes | None:
    try:
        raw = json.dumps(value, separators=(",", ":"), default=str).encode()
    except (TypeError, ValueError):
        return None
    sealed = _cipher().encrypt(zlib.compress(raw, 6))
    return sealed if len(sealed) <= MAX_PAYLOAD else None


def _open(blob: bytes) -> Any:
    return json.loads(zlib.decompress(_cipher().decrypt(blob)))


def _day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and len(value) >= 10:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def ttl_for(day: date | None, now: float | None = None) -> int | None:
    """How long an answer for this date stays fresh, in seconds."""
    now = time.time() if now is None else now
    # Still today somewhere until 12:00 UTC the next day (UTC-12 is last).
    today = (datetime.fromtimestamp(now, timezone.utc) - timedelta(hours=12)).date()
    if day is None or day >= today:
        return TODAY_S
    if day == today - timedelta(days=1):
        return YESTERDAY_S
    return OLDER_S


def _describe(method: str, args: tuple, kwargs: dict) -> tuple[str, str, date | None, bool] | None:
    """(kind, key, date, kept for good) for a cacheable read, or None."""
    flat = list(args) + [kwargs[k] for k in sorted(kwargs)]
    key = "|".join(str(a) for a in flat)
    if method in _BY_ID and flat:
        return _BY_ID[method], key, None, True
    if method == "get_activity" and flat:
        return "activity", key, None, False  # dated by what comes back
    if method in _ONE_DAY and flat:
        return _ONE_DAY[method], key, _day(flat[0]), False
    if method in _RANGE and len(flat) >= 2:
        return _RANGE[method], key, _day(flat[1]), False
    # get_activities (the latest few, by count) isn't cached: run notifications
    # look for a newly synced run with it every 3 minutes, and "how was my
    # run" right after a sync must see it.
    return None


# Kinds whose answer is a night: an empty one may only mean the watch hasn't synced.
_NIGHTS = {"sleep", "hrv", "sleep_range", "hrv_range"}


def _has_seconds(row: Any) -> bool:
    if not isinstance(row, dict):
        return False
    values = row.get("values") if isinstance(row.get("values"), dict) else row
    return any(isinstance(values.get(k), (int, float)) and values[k] > 0
               for k in ("totalSleepTimeInSeconds", "sleepTimeSeconds", "totalSleepSeconds"))


def _range_rows(value: Any) -> list[Any]:
    if isinstance(value, dict):
        value = value.get("hrvSummaries")
    return value if isinstance(value, list) else []


def night_missing(kind: str, value: Any, day: date | None) -> bool:
    """Whether this answer lacks the night it is for (`day`, the date woken on), so it may still come."""
    if kind == "sleep":
        dto = value.get("dailySleepDTO") if isinstance(value, dict) else None
        return not _has_seconds(dto)
    if kind == "hrv":
        summary = value.get("hrvSummary") if isinstance(value, dict) else None
        return not (isinstance(summary, dict) and isinstance(summary.get("lastNightAvg"), (int, float)))
    if day is None:
        return False
    wanted = day.isoformat()
    rows = [r for r in _range_rows(value) if isinstance(r, dict) and str(r.get("calendarDate") or "")[:10] == wanted]
    if kind == "sleep_range":
        return not any(_has_seconds(r) for r in rows)
    if kind == "hrv_range":
        return not any(isinstance(r.get("lastNightAvg"), (int, float)) for r in rows)
    return False


def _activity_day(value: Any) -> date | None:
    if isinstance(value, dict):
        summary = value.get("summaryDTO") if isinstance(value.get("summaryDTO"), dict) else {}
        for field in ("startTimeLocal", "startTimeGMT"):
            found = _day(value.get(field) or summary.get(field))
            if found:
                return found
    return None


def get(user_id: str, kind: str, key: str, now: float | None = None) -> tuple[bool, Any]:
    """(found, value) for a fresh entry."""
    now = int(time.time() if now is None else now)
    try:
        row = _conn().execute(
            "SELECT payload, expires_at, read_at FROM garmin_cache WHERE user_id = ? AND kind = ? AND key = ?",
            (user_id, kind, key)).fetchone()
        if row is None or (row[1] is not None and row[1] <= now):
            return False, None
        value = _open(row[0])
        if now - row[2] > 86400:  # noted at most once a day, for pruning
            with _conn() as conn:
                conn.execute("UPDATE garmin_cache SET read_at = ? WHERE user_id = ? AND kind = ? AND key = ?",
                             (now, user_id, kind, key))
        return True, value
    except Exception:  # noqa: BLE001 - the cache never stops a read; Garmin answers instead
        log.warning("cache read failed", exc_info=True)
        return False, None


def holds(user_id: str, kind: str, keys: Sequence[str], now: float | None = None) -> set[str]:
    """Which of these keys have a fresh entry, without opening any."""
    if not keys:
        return set()
    now = int(time.time() if now is None else now)
    try:
        return {row[0] for row in _conn().execute(
            f"SELECT key FROM garmin_cache WHERE user_id = ? AND kind = ? AND key IN ({','.join('?' * len(keys))}) "
            "AND (expires_at IS NULL OR expires_at > ?)", (user_id, kind, *keys, now))}
    except Exception:  # noqa: BLE001 - as get(): the cache never stops a read
        log.warning("cache read failed", exc_info=True)
        return set()


def put(user_id: str, kind: str, key: str, value: Any, ttl: int | None, now: float | None = None) -> bool:
    now = int(time.time() if now is None else now)
    blob = _seal(value)
    if blob is None:
        return False
    try:
        with _conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO garmin_cache (user_id, kind, key, payload, fetched_at, expires_at, read_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (user_id, kind, key, blob, now, None if ttl is None else now + ttl, now))
        _maybe_prune(now)
        return True
    except Exception:  # noqa: BLE001
        log.warning("cache write failed", exc_info=True)
        return False


def forget(user_id: str, kinds: set[str] | None = None) -> int:
    """Drop a person's entries (of these kinds, or all of them)."""
    if kinds is None and user_id:
        # An account going: a save still waiting its turn mustn't put anything back.
        _writer.submit(forget, user_id, set(_SAVED_KINDS.values()))
    try:
        with _conn() as conn:
            if kinds is None:
                return conn.execute("DELETE FROM garmin_cache WHERE user_id = ?", (user_id,)).rowcount
            marks = ",".join("?" * len(kinds))
            return conn.execute(f"DELETE FROM garmin_cache WHERE user_id = ? AND kind IN ({marks})",
                                (user_id, *sorted(kinds))).rowcount
    except Exception:  # noqa: BLE001
        log.warning("cache forget failed", exc_info=True)
        return 0


def forget_recent(user_id: str | None, kinds: set[str] = AFTER_NEW_RUN) -> int:
    """Drop a person's entries of these kinds that end in the last RECENT_DAYS: a run just
    synced (perhaps days late), or pull to refresh. Older ranges stay."""
    if not user_id:
        return 0
    try:
        with _conn() as conn:
            marks = ",".join("?" * len(kinds))
            since = (date.today() - timedelta(days=RECENT_DAYS)).isoformat()
            # A range's key is "start|end".
            return conn.execute(
                f"DELETE FROM garmin_cache WHERE user_id = ? AND kind IN ({marks}) "
                "AND expires_at IS NOT NULL AND (expires_at - fetched_at <= ? "
                "OR (instr(key, '|') > 0 AND substr(key, instr(key, '|') + 1, 10) >= ?))",
                (user_id, *sorted(kinds), YESTERDAY_S, since)).rowcount
    except Exception:  # noqa: BLE001
        log.warning("cache forget failed", exc_info=True)
        return 0


def clear() -> int:
    """Empty the whole cache (tests, or by hand after a bad read was kept)."""
    with _conn() as conn:
        return conn.execute("DELETE FROM garmin_cache").rowcount


def after_write(user_id: str | None, tool: str) -> None:
    """What a write tool may have changed, dropped for that person."""
    if not user_id:
        return
    kinds = set(AFTER_WRITE)
    if tool == "update_activity":
        kinds |= AFTER_ACTIVITY_EDIT
    forget(user_id, kinds)


def _maybe_prune(now: int) -> None:
    """The hourly tidy, on its own thread: whoever's answer was just kept never waits for it."""
    with _prune_lock:
        if now - _pruned[0] < PRUNE_EVERY_S:
            return
        _pruned[0] = now
    threading.Thread(target=_prune_quietly, args=(now,), name="garmin-prune", daemon=True).start()


def _prune_quietly(now: int) -> None:
    try:
        prune(now)
    except Exception:  # noqa: BLE001 - the next hour's tidy picks up what this one left
        log.warning("cache prune failed", exc_info=True)


def prune(now: int) -> int:
    """Drop expired and long-unread entries, then the ones read longest ago while over the size cap.

    A few at a time (Dec 28). It was one transaction, so the database could be locked for as long
    as the whole tidy took, and everything else that writes to it waited. Finding the entries only
    reads, which locks nothing; each small delete then lets go before the next."""
    began = time.monotonic()
    conn = _conn()
    cases = "".join(f"WHEN '{k}' THEN {d} " for k, d in UNREAD_DAYS_BY_KIND.items())
    old = ("((expires_at IS NOT NULL AND expires_at <= ?) "
           "OR (expires_at IS NULL AND read_at < ? - 86400 * CASE kind " + cases + "ELSE ? END))")
    args = (now, now, UNREAD_DAYS)
    held: list[float] = []
    gone = _drop(conn, [r for (r,) in conn.execute(f"SELECT rowid FROM garmin_cache WHERE {old}", args)], old, args, held)
    capped = _trim_to_cap(conn, held=held)
    if gone or capped:
        took, longest = time.monotonic() - began, max(held, default=0.0)
        log.info("Garmin cache: pruned %d entries, %d more to stay under the size cap, in %.1f s (longest step %.2f s)",
                 gone, capped, took, longest)
        try:
            from . import analytics
            analytics.capture("garmin_cache_pruned", "daash-server", {
                "dropped": gone, "capped": capped, "seconds": round(took, 1), "longest_step_s": round(longest, 2),
                "$process_person_profile": False})
        except Exception:  # noqa: BLE001
            pass
    return gone + capped


def _drop(conn: Any, ids: list[int], still: str, args: tuple, held: list[float] | None = None) -> int:
    """Delete these rows, PRUNE_BATCH to a transaction, where `still` holds: one read or kept again
    since it was found stays. How long each step took is added to `held`."""
    gone = 0
    for i in range(0, len(ids), PRUNE_BATCH):
        batch = ids[i:i + PRUNE_BATCH]
        marks = ",".join("?" * len(batch))
        # A delete reads every page of what it drops. Read here first, so that is done before the lock is taken.
        for _ in conn.execute(f"SELECT payload FROM garmin_cache WHERE rowid IN ({marks})", batch):
            pass
        began = time.monotonic()
        with conn:
            gone += conn.execute(f"DELETE FROM garmin_cache WHERE rowid IN ({marks}) AND {still}", (*batch, *args)).rowcount
        if held is not None:
            held.append(time.monotonic() - began)
        time.sleep(PRUNE_PAUSE_S)
    return gone


def _trim_to_cap(conn: Any, cap: int | None = None, held: list[float] | None = None) -> int:
    """Drop the entries read longest ago until the payloads fit in 90% of the cap."""
    cap = MAX_BYTES if cap is None else cap
    total = conn.execute("SELECT COALESCE(SUM(LENGTH(payload)), 0) FROM garmin_cache").fetchone()[0]
    if total <= cap:
        return 0
    excess, freed, ids, newest = total - int(cap * 0.9), 0, [], 0
    for rowid, size, read_at in conn.execute(
            "SELECT rowid, LENGTH(payload), read_at FROM garmin_cache ORDER BY read_at ASC, fetched_at ASC"):
        ids.append(rowid)
        freed, newest = freed + size, read_at
        if freed >= excess:
            break
    return _drop(conn, ids, "read_at <= ?", (newest,), held)


def stats() -> dict[str, int]:
    try:
        rows, size = _conn().execute("SELECT COUNT(*), COALESCE(SUM(LENGTH(payload)), 0) FROM garmin_cache").fetchone()
        return {"rows": rows, "bytes": size}
    except Exception:  # noqa: BLE001
        return {"rows": 0, "bytes": 0}


# -- saved: what a session remembers, kept past the session (Dec 22) -----------
#
# A session's memory (session.remembered) goes with the session: after 30 idle
# minutes, and at every restart. So everyone's first look of the day read the
# calendar's dozen months and up to 40 workouts from Garmin again, 5-11 s for a
# long plan. Those two are now saved here as they are read, and a new session
# starts from them (session.recall). They carry the time they were read, so a
# caller that needs a fresh answer still asks Garmin (server._saved_for).
# Anything written through Daash drops them; a pull to refresh reads them again
# behind its answer (session.pulled).

SAVED_S = 7 * 86400
_SAVED_KINDS = {"workout": "plan", "calendar": "calendar"}
# One thread, so a drop and the saves around it land in the order they were
# made, and no answer waits on the disk.
_writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="garmin-saved")


def saved_kind(key: Any) -> str | None:
    return _SAVED_KINDS.get(key[0]) if isinstance(key, tuple) and key else None


def _this_or_next_month(key: Any) -> bool:
    today = date.today()
    return (key[1] - today.year) * 12 + (key[2] - today.month) in (0, 1)


def save(user_id: str | None, key: Any, value: Any, fetched_at: float) -> None:
    """Keep one of a session's answers. Returns at once; the write follows."""
    kind = saved_kind(key)
    if not ENABLED or not user_id or kind is None or not value:
        return
    if kind == "calendar" and _this_or_next_month(key):
        return  # always asked for again within minutes, so a copy would never be used
    name = json.dumps(key)
    # Up to two days short of the week, by key, so a plan's workouts don't all run out on one morning.
    ttl = SAVED_S - zlib.crc32(name.encode()) % (2 * 86400)
    _writer.submit(put, user_id, kind, name, value, ttl, fetched_at)


def drop_saved(user_id: str | None) -> None:
    """Drop a person's saved answers. Returns at once; the write follows, before any later save."""
    if ENABLED and user_id:
        _writer.submit(forget, user_id, set(_SAVED_KINDS.values()))


def saved(user_id: str | None, now: float | None = None) -> list[tuple[Any, Any, int]]:
    """(key, value, when it was read) for everything saved for this person and still in date."""
    if not ENABLED or not user_id:
        return []
    now = int(time.time() if now is None else now)
    kinds = sorted(set(_SAVED_KINDS.values()))
    try:
        rows = _conn().execute(
            f"SELECT key, payload, fetched_at FROM garmin_cache WHERE user_id = ? "
            f"AND kind IN ({','.join('?' * len(kinds))}) AND expires_at > ?", (user_id, *kinds, now)).fetchall()
        return [(tuple(json.loads(key)), _open(blob), at) for key, blob, at in rows]
    except Exception:  # noqa: BLE001 - Garmin answers instead
        log.warning("saved answers could not be read", exc_info=True)
        return []


def settle() -> None:
    """Wait for the writes asked for so far (tests)."""
    _writer.submit(lambda: None).result()


class CachedClient:
    """A Garmin client whose cacheable reads go through the table first."""

    def __init__(self, client: Any, user_id: str) -> None:
        object.__setattr__(self, "_client", client)
        object.__setattr__(self, "_user_id", user_id)

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._client, name)
        if not callable(attr) or not name.startswith("get_"):
            return attr
        return self._wrap(name, attr)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self._client, name, value)

    def _wrap(self, name: str, method: Callable[..., Any]) -> Callable[..., Any]:
        def read(*args: Any, **kwargs: Any) -> Any:
            described = _describe(name, args, kwargs)
            if described is None:
                return method(*args, **kwargs)
            kind, key, day, forever = described
            found, value = get(self._user_id, kind, key)
            if found:
                telemetry.count("cache_hits")
                return value
            telemetry.count("cache_misses")
            value = method(*args, **kwargs)
            if forever:
                if value:  # an empty answer may just not be there yet
                    put(self._user_id, kind, key, value, FOREVER)
            elif kind == "activity":
                started = _activity_day(value)
                old = started is not None and started <= date.today() - timedelta(days=2)
                if value:
                    put(self._user_id, kind, key, value, FOREVER if old else ttl_for(started))
            else:
                ttl = ttl_for(day)
                if kind in _NIGHTS and ttl != OLDER_S and night_missing(kind, value, day):
                    # Not synced yet, most likely: the next read asks Garmin again.
                    telemetry.count("cache_skipped_missing_night")
                    return value
                put(self._user_id, kind, key, value, ttl)
            return value

        return read


def view(client: Any, user_id: str | None) -> Any:
    """The client a call should use: cached for a person's session, as-is otherwise."""
    if not ENABLED or not user_id or client is None or isinstance(client, CachedClient):
        return client
    return CachedClient(client, user_id)
