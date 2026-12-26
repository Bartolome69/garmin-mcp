"""Where a slow screen's time went (Dec 23).

app_viewed said how long a screen took, not why: an open of 11 s could be the
sign-in to Garmin, one stuck request, the wait for a free thread or Daash's own
work. start() begins collecting for the screen being answered; the parts of the
server that wait note themselves with part(); figures() turns them into the
event's properties, for a screen that took SLOW seconds or more.

Seconds, counts and a request's path shape only (tracing.path_name): never an
address, an id, a name or anything Garmin answered.
"""

from __future__ import annotations

import contextlib
import threading
import time
from contextvars import ContextVar
from typing import Any, Iterator

SLOW = 2.0


class Screen:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.started = time.monotonic()
        self.parts: list[tuple[str, float, float, str | None]] = []
        self.retries = 0

    def add(self, kind: str, start: float, end: float, name: str | None = None) -> None:
        with self._lock:
            self.parts.append((kind, start, end, name))

    def retried(self) -> None:
        with self._lock:
            self.retries += 1


_screen: ContextVar["Screen | None"] = ContextVar("garmin_screen_timing", default=None)


def start() -> Screen:
    """Collect for the request in progress. Threads it starts share it (their context is copied)."""
    screen = Screen()
    _screen.set(screen)
    return screen


def leave() -> None:
    """What this context does from here isn't part of the screen: a refresh behind the answer."""
    _screen.set(None)


def current() -> Screen | None:
    return _screen.get()


@contextlib.contextmanager
def part(kind: str, name: str | None = None) -> Iterator[None]:
    screen = _screen.get()
    if screen is None:
        yield
        return
    began = time.monotonic()
    try:
        yield
    finally:
        screen.add(kind, began, time.monotonic(), name)


def covered(spans: list[tuple[float, float]]) -> float:
    """Seconds at least one of these was going on: reads side by side count once."""
    total, until = 0.0, float("-inf")
    for begin, end in sorted(spans):
        if end > until:
            total += end - max(begin, until)
            until = end
    return total


def figures(screen: Screen | None, seconds: float) -> dict[str, Any]:
    """app_viewed's extra properties, or nothing for a screen that was quick enough."""
    if screen is None or seconds < SLOW:
        return {}
    with screen._lock:
        parts, retries = list(screen.parts), screen.retries
    # A read still going when the answer went out counts up to then.
    limit = screen.started + seconds
    parts = [(k, b, min(e, limit), n) for k, b, e, n in parts if b < limit]

    def spent(*kinds: str) -> float:
        return round(covered([(b, e) for k, b, e, _ in parts if k in kinds]), 2)

    reads = [(e - b, n) for k, b, e, n in parts if k == "garmin"]
    slowest = max(reads, key=lambda r: r[0], default=None)
    every = covered([(b, e) for _, b, e, _ in parts])
    return {
        "signin_s": spent("signin"), "garmin_s": spent("garmin"), "saved_s": spent("saved"), "queue_s": spent("slot", "queue"),
        # Dec 24: which wait queue_s was: the person's own other requests, or a free thread.
        "slot_s": spent("slot"), "thread_s": spent("queue"), "renew_s": spent("renew"),
        # Dec 26: the wait for the person's sign-in to be made, and for a renewed one to be saved.
        "lock_s": spent("lock"), "save_s": spent("save"),
        # Neither waiting on Garmin nor on any of the above: Daash's own work.
        "own_s": round(max(0.0, seconds - every), 2),
        "garmin_reads": len(reads), "garmin_retries": retries,
        **({"garmin_slowest_s": round(slowest[0], 2), "garmin_slowest": slowest[1]} if slowest else {}),
    }
