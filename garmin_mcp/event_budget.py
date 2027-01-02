"""Which of the busiest product events go out one by one, and which as an hourly count (Jan 1).

PostHog's free plan is 1,000,000 events a month. Past a plan's limit every event is dropped,
heartbeats and sign-ins included. Much of the volume answered no question anyone asked: token refreshes that worked, and the same person reading the same tool again the same day.

So:

- tool_used is a person's first use of a tool in a day, with everything tool_called says about the call.
- tool_called is every change to a plan, workout or setting, and every call that failed or took
  SLOW seconds or more. How many calls there were in all, and how long they took, is tool_timing
  (by tool and hour) and server_heartbeat (by minute).
- what nobody is named in, or a person's answer says already, is counted here and sent once an hour
  as `hourly_count`, with `of` the event it stands for and `n` how many there were.

GARMIN_MCP_EVENTS=full sends every one again, as before.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any

from . import analytics
from .bounded import BoundedDict

SLOW = 10.0
FLUSH_S = 4.0
# Steps on the way to connecting that are routine when they answer like this.
_ROUTINE_STEPS = {"token": {200}, "resource_metadata": {200}, "server_metadata": {200, 404}, "mcp_without_token": {401}}

_lock = threading.Lock()
_counts: dict[tuple[str, tuple[tuple[str, Any], ...]], int] = {}
_hour = [""]
_said: dict[tuple[str, str, str], str] = BoundedDict(20000)


def full() -> bool:
    return os.environ.get("GARMIN_MCP_EVENTS", "").strip().lower() == "full"


def _this_hour(now: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H", time.gmtime(now))


def count(event: str, now: float | None = None, **labels: Any) -> None:
    """One more of this event this hour, sending the last hour's counts first. Labels are fixed words only."""
    if not analytics.enabled():
        return
    hour = _this_hour(now)
    done: list[tuple[str, dict[str, Any], float | None]] = []
    key = (event, tuple(sorted((k, v) for k, v in labels.items() if v is not None)))
    with _lock:
        if _hour[0] != hour:
            done = _take()
            _hour[0] = hour
        _counts[key] = _counts.get(key, 0) + 1
    analytics.capture_many(None, done)


def _take() -> list[tuple[str, dict[str, Any], float | None]]:
    """The counts so far as events, starting again from nothing. Call it holding the lock."""
    rows = [("hourly_count", {**dict(labels), "of": event, "n": n, "hour": _hour[0]}, None)
            for (event, labels), n in _counts.items()]
    _counts.clear()
    return rows


def flush() -> None:
    """Send what this hour has so far: the server is stopping (drain.py). Waits FLUSH_S at most, so PostHog
    being slow never holds up a stop."""
    with _lock:
        rows = _take()
    if not rows:
        return
    sending = threading.Thread(target=lambda: [analytics.capture_now(e, None, p) for e, p, _ in rows], daemon=True)
    sending.start()
    sending.join(FLUSH_S)


def routine_step(step: str, status: int) -> bool:
    """Whether a connect_step is a routine one, which says nothing went wrong."""
    return not full() and status in _ROUTINE_STEPS.get(step, ())


def one_by_one(name: str, ok: bool, seconds: float | None, writes: Any) -> bool:
    """Whether this call is a tool_called of its own."""
    return full() or not ok or name in writes or (seconds is not None and seconds >= SLOW)


def first_this_hour(event: str, person: str, tool: str, now: float | None = None) -> bool:
    """The first of these for this person and tool this hour: a looping chat is held hundreds of times."""
    if full():
        return True
    hour = _this_hour(now)
    key = (event, person, tool)
    with _lock:
        if _said.get(key) == hour:
            return False
        _said[key] = hour
    return True


def first_today(event: str, person: str, what: str, now: float | None = None) -> bool:
    """The first of these for this person today (UTC): a screen that is opened all day is counted once."""
    if full():
        return True
    day, key = time.strftime("%Y-%m-%d", time.gmtime(now)), (event, person, what)
    with _lock:
        if _said.get(key) == day:
            return False
        _said[key] = day
    return True
