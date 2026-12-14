"""Watching the server's memory, minute by minute (Nov 25).

The leak of 15-25 Nov (every person's Garmin session kept until a restart)
grew memory 40-60 MB every 15 minutes until the machine ran out and froze.
It's fixed; this is so the next one can't freeze the server, and says where
the memory goes:

- an email once two heartbeats in a row are at MEMORY_WARN_MB (1,000), then
  every 2 hours while it stays high;
- an email when the slowest 5% of the last hour's tool calls took over 25 s and at
  least 5 people had a call that slow (LatencyWatch), then every 2 hours while it stays
  slow; a brief dip doesn't start a new episode, it takes 30 quiet minutes;
- only with GARMIN_MCP_MEMORY_PROFILE=1: above PROFILE_FROM_MB (600), tracemalloc
  on, and every 30 minutes the 20 places that grew most since the last look, logged
  and sent to PostHog as memory_profile (file and line numbers only, nothing about
  anyone). Off by default since Dec 14: on a 627-728 MB server the snapshot and
  compare_to took minutes, starved the server and stopped the heartbeat, and the
  watchdog restarted it (server_frozen, at least 5 times);
- an email once the data volume is DISK_WARN_PCT (70%) full (DiskWatch, Dec 4: the
  1 GB volume filled on 4 Dec and every write failed for over an hour, unseen),
  then every 12 hours while it stays full;
- an email when the database can't take a write for two minutes running (WriteWatch,
  Dec 4: /health said ok all through the disk-full outage);
- at GUARD_MB (1,150) a graceful restart, before the machine runs out
  (server_started then says memory_guard). Dec 13: down from 1,400 (and the
  email from 1,200) to keep the web process under a 1,200 MB ceiling; the
  worker's own guard (700) sits beside it in the machine's 2 GB.
"""

from __future__ import annotations

import os
import time
import tracemalloc
from typing import Callable

WARN_MB = int(os.environ.get("GARMIN_MCP_MEMORY_WARN_MB", "1000"))
WARN_EVERY_S = 2 * 3600
GUARD_MB = int(os.environ.get("GARMIN_MCP_MEMORY_GUARD_MB", "1150"))
PROFILE_FROM_MB = int(os.environ.get("GARMIN_MCP_PROFILE_FROM_MB", "600"))
PROFILE_EVERY_S = 30 * 60
PROFILE_TOP = 20
PROFILE_FRAMES = 15


def profiling_enabled() -> bool:
    """tracemalloc profiling only when GARMIN_MCP_MEMORY_PROFILE=1 (Dec 14: off by default)."""
    return os.environ.get("GARMIN_MCP_MEMORY_PROFILE", "").strip() == "1"


DISK_WARN_PCT = float(os.environ.get("GARMIN_MCP_DISK_WARN_PCT", "70"))
DISK_WARN_EVERY_S = 12 * 3600


def disk_figures(path: str) -> dict[str, float]:
    """How full the volume holding the database is: used percent, free and total MB."""
    import shutil
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return {}
    return {"disk_used_pct": round(usage.used / usage.total * 100, 1) if usage.total else 0.0,
            "disk_free_mb": round(usage.free / 1048576), "disk_total_mb": round(usage.total / 1048576)}


class DiskWatch:
    """True once when the volume passes the line, then every 12 hours while it stays past it."""

    def __init__(self, warn_pct: float = DISK_WARN_PCT, warn_every: float = DISK_WARN_EVERY_S,
                 clock: Callable[[], float] = time.time) -> None:
        self.warn_pct, self.warn_every, self.clock = warn_pct, warn_every, clock
        self.warned_at: float | None = None

    def should_warn(self, used_pct: float | None, now: float | None = None) -> bool:
        now = self.clock() if now is None else now
        if used_pct is None or used_pct < self.warn_pct:
            self.warned_at = None
            return False
        if self.warned_at is None or now - self.warned_at >= self.warn_every:
            self.warned_at = now
            return True
        return False


class WriteWatch:
    """True on the second failed database write in a row (two minutes), then every 2 hours."""

    def __init__(self, warn_every: float = WARN_EVERY_S, clock: Callable[[], float] = time.time) -> None:
        self.warn_every, self.clock = warn_every, clock
        self.failed_in_a_row = 0
        self.warned_at: float | None = None

    def should_warn(self, ok: bool, now: float | None = None) -> bool:
        now = self.clock() if now is None else now
        if ok:
            self.failed_in_a_row, self.warned_at = 0, None
            return False
        self.failed_in_a_row += 1
        if self.failed_in_a_row < 2:
            return False
        if self.warned_at is None or now - self.warned_at >= self.warn_every:
            self.warned_at = now
            return True
        return False


def _short(path: str) -> str:
    for marker in ("site-packages/", "garmin_mcp/", "lib/python"):
        if marker in path:
            return path.split(marker, 1)[1] if marker != "garmin_mcp/" else "garmin_mcp/" + path.split(marker, 1)[1]
    return path


class Watch:
    def __init__(self, warn_mb: int = WARN_MB, warn_every: float = WARN_EVERY_S, guard_mb: int = GUARD_MB,
                 profile_mb: int = PROFILE_FROM_MB, profile_every: float = PROFILE_EVERY_S,
                 clock: Callable[[], float] = time.time, profile_on: bool | None = None) -> None:
        self.warn_mb, self.warn_every, self.guard_mb = warn_mb, warn_every, guard_mb
        self.profile_mb, self.profile_every = profile_mb, profile_every
        self.profile_on = profiling_enabled() if profile_on is None else profile_on
        self.clock = clock
        self.warned_at: float | None = None
        self.high_in_a_row = 0
        self._snapshot: tracemalloc.Snapshot | None = None
        self._snapshot_at = 0.0
        self._we_started = False

    def should_warn(self, rss_mb: float, now: float | None = None) -> bool:
        """True once two readings in a row (two minutes) are at or above the line,
        then every 2 hours while it stays there."""
        now = self.clock() if now is None else now
        if rss_mb < self.warn_mb:
            self.warned_at = None  # back down: the next time up is a new episode
            self.high_in_a_row = 0
            return False
        self.high_in_a_row += 1
        if self.high_in_a_row < 2:
            return False
        if self.warned_at is None or now - self.warned_at >= self.warn_every:
            self.warned_at = now
            return True
        return False

    def should_restart(self, rss_mb: float) -> bool:
        return rss_mb >= self.guard_mb

    def profile(self, rss_mb: float, now: float | None = None) -> list[str] | None:
        """Above the line, the 20 places memory grew most in the last 30 minutes (None between looks).
        Off (always None, tracemalloc never touched) unless GARMIN_MCP_MEMORY_PROFILE=1."""
        if not self.profile_on:
            return None
        now = self.clock() if now is None else now
        if rss_mb < self.profile_mb * 0.8:
            if self._we_started and tracemalloc.is_tracing():
                tracemalloc.stop()
            self._we_started, self._snapshot = False, None
            return None
        if rss_mb < self.profile_mb and self._snapshot is None:
            return None
        if not tracemalloc.is_tracing():
            tracemalloc.start(PROFILE_FRAMES)
            self._we_started = True
        if self._snapshot is None:
            self._snapshot, self._snapshot_at = self._take(), now
            return None
        if now - self._snapshot_at < self.profile_every:
            return None
        latest = self._take()
        lines = []
        for stat in latest.compare_to(self._snapshot, "lineno")[:PROFILE_TOP]:
            frame = stat.traceback[0]
            lines.append(f"{_short(frame.filename)}:{frame.lineno} {stat.size_diff / 1024:+.0f} KB "
                         f"(now {stat.size / 1024:.0f} KB, {stat.count} blocks)")
        self._snapshot, self._snapshot_at = latest, now
        return lines

    @staticmethod
    def _take() -> tracemalloc.Snapshot:
        return tracemalloc.take_snapshot().filter_traces(
            (tracemalloc.Filter(False, tracemalloc.__file__), tracemalloc.Filter(False, "<frozen importlib._bootstrap>")))


LATENCY_P95_MS = float(os.environ.get("GARMIN_MCP_LATENCY_ALERT_MS", "25000"))
LATENCY_WINDOW_S = 3600
LATENCY_MIN_CALLS = 30
# Slow for Daash, not for one chat (Nov 27): the alert also needs this many
# people with a call over the line in the hour. On Nov 27 one ChatGPT chat
# read 248 runs in 27 minutes; its own calls queued behind the two Garmin
# requests a person may have in flight, the hour's p95 went to 16 s, and
# the alert fired while everyone else's calls took 2-3 s.
# Dec 13: at night (~240 calls an hour) a ten-minute Garmin blip tripped the alert, and it came
# back every ~40 minutes: the p95 dipped under the line for a minute and the next slow call
# started a new episode. The p95 is also capped by the Garmin call timeout (gate.CALL_TIMEOUT_S,
# 30 s), so over the line it mostly counts timeouts. An episode ends after this long under the
# line, and the email says how many calls hit the timeout.
LATENCY_CLEAR_S = 1800
LATENCY_MIN_PEOPLE = int(os.environ.get("GARMIN_MCP_LATENCY_ALERT_PEOPLE", "5"))


class LatencyWatch:
    """The last hour's tool call times; an alert when their p95 passes the line (25 s)
    and at least five people had a call that slow, then every `every` seconds while
    it stays slow. The alert's episode ends only after the p95 has been at or under
    the line for `clear_after` (30 minutes) in a row."""

    def __init__(self, limit_ms: float = LATENCY_P95_MS, window: float = LATENCY_WINDOW_S,
                 min_calls: int = LATENCY_MIN_CALLS, every: float = WARN_EVERY_S,
                 min_people: int = LATENCY_MIN_PEOPLE, clear_after: float = LATENCY_CLEAR_S,
                 timeout_ms: float = 30000.0) -> None:
        from collections import deque
        import threading
        self.limit_ms, self.window, self.min_calls, self.every = limit_ms, window, min_calls, every
        self.min_people, self.clear_after, self.timeout_ms = min_people, clear_after, timeout_ms
        # Since when the hour has been fine (None while it is slow), and the Garmin timeouts seen, by minute.
        self._clear_since: float | None = None
        self._timeouts: "deque[tuple[float, int]]" = deque(maxlen=2_000)
        self._timeouts_total = 0
        self._calls: "deque[tuple[float, float, str | None]]" = deque(maxlen=50_000)
        self._lock = threading.Lock()
        self.warned_at: float | None = None
        # The last check's slow people and the busiest one's share of the calls, for the email.
        self.slow_people = 0
        self.busiest_share = 0.0

    def note(self, ms: float, now: float | None = None, who: str | None = None) -> None:
        with self._lock:
            self._calls.append((time.time() if now is None else now, ms, who))

    def note_timeouts(self, total: int, now: float | None = None) -> None:
        """The running count of Garmin call timeouts (telemetry's garmin_timeouts, which restarts
        from zero each heartbeat): what's new since the last look goes into the hour's count."""
        now = time.time() if now is None else now
        new = total - self._timeouts_total if total >= self._timeouts_total else total
        self._timeouts_total = total
        if new > 0:
            with self._lock:
                self._timeouts.append((now, new))

    def timeout_counts(self, now: float | None = None) -> tuple[int, int]:
        """In the last hour: calls that took the timeout or longer, and Garmin timeouts."""
        now = time.time() if now is None else now
        with self._lock:
            while self._timeouts and now - self._timeouts[0][0] > self.window:
                self._timeouts.popleft()
            garmin = sum(n for _, n in self._timeouts)
            slow = sum(1 for t, ms, _ in self._calls if now - t <= self.window and ms >= self.timeout_ms)
        return slow, garmin

    def p95(self, now: float | None = None) -> tuple[float | None, int]:
        now = time.time() if now is None else now
        with self._lock:
            while self._calls and now - self._calls[0][0] > self.window:
                self._calls.popleft()
            times = sorted(ms for _, ms, _ in self._calls)
        if not times:
            return None, 0
        return times[min(len(times) - 1, int(0.95 * len(times)))], len(times)

    def _people(self) -> tuple[int, float]:
        """How many people had a call over the line, and the busiest person's share of all calls.
        Calls with no person count as one."""
        from collections import Counter
        with self._lock:
            calls = list(self._calls)
        slow = {who for _, ms, who in calls if ms > self.limit_ms}
        busiest = Counter(who for _, _, who in calls).most_common(1)
        return len(slow), (busiest[0][1] / len(calls) if busiest else 0.0)

    def should_warn(self, now: float | None = None) -> tuple[bool, float | None, int]:
        now = time.time() if now is None else now
        p95, n = self.p95(now)
        self.slow_people, self.busiest_share = self._people() if p95 is not None else (0, 0.0)
        if p95 is None or n < self.min_calls or p95 <= self.limit_ms or self.slow_people < self.min_people:
            # Fine now; the episode only ends after a long enough run of fine readings, so one dip
            # under the line doesn't make the next slow call a new episode.
            if self._clear_since is None:
                self._clear_since = now
            if self.warned_at is not None and now - self._clear_since >= self.clear_after:
                self.warned_at = None
            return False, p95, n
        self._clear_since = None
        if self.warned_at is None or now - self.warned_at >= self.every:
            self.warned_at = now
            return True, p95, n
        return False, p95, n
