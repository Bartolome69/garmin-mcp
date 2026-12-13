"""What the server's threads are doing, small enough to send to PostHog (Dec 13).

The watchdog restarted the server on 25 Nov, 10 Dec and 13 Dec. Before the
last two, CPU ran at 66-99% for 5 to 25 minutes with few tool calls and no
Garmin timeouts, and the only record of what the threads were doing was the
stack dump in the Fly log, which is gone after about ten minutes. Three things
here put that into PostHog instead:

- `summary()`: every thread's name and its innermost three frames, for
  server_frozen just before the watchdog exits.
- `LoopLag`: a 1 s asyncio ticker on the server's event loop that keeps the
  worst drift, for server_heartbeat as loop_lag_ms_1m. A loop stuck on one
  long piece of work shows here before /health stops answering.
- `CpuHot` and `sample()`: when cpu_pct_1m stays at or above 60 for two
  minutes, at most once every ten minutes, poll the threads 20 times over 2 s
  and send the five busiest stacks as cpu_hot.

A frame is only "path/file.py:line in function": never arguments, locals or
anything a person typed. A thread name goes out only if it is letters, digits,
spaces and a few punctuation marks (the names code gives threads); any other
name is sent as "?". Every string is capped at FIELD_MAX characters and the
whole summary at SUMMARY_MAX characters of JSON, so an event stays small.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import linecache
import re
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from pathlib import PurePath
from types import FrameType
from typing import Any

FIELD_MAX = 200
FRAMES_PER_THREAD = 3
# A few dozen threads at most in practice (16 gate workers, uvicorn, the
# background loops); this only stops a runaway.
MAX_GROUPS = 40
SUMMARY_MAX = 8000

_NAME_OK = re.compile(r"[^A-Za-z0-9_.:\-]")
# Threads are named by code ("ThreadPoolExecutor-0_3", "AnyIO worker thread",
# "vitals"). A name with anything else in it (an @, a <, a quote) is not one
# of those, so it is not sent at all.
_THREAD_NAME = re.compile(r"[A-Za-z0-9 _.:()\-]+")


def _cap(text: str, limit: int = FIELD_MAX) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def thread_name(name: str | None) -> str:
    """A thread's name, at most FIELD_MAX characters; "?" for none, and for a
    name with anything in it beyond letters, digits, spaces and _ . : ( ) -."""
    if not name or not _THREAD_NAME.fullmatch(name):
        return "?"
    return _cap(name)


def frame_line(frame: FrameType) -> str:
    """One frame as "parent/file.py:line in function". Reads only the code
    object and line number: never f_locals, so no argument or value goes out."""
    code = frame.f_code
    parts = PurePath(code.co_filename).parts[-2:]
    where = "/".join(parts) if parts else "?"
    func = _NAME_OK.sub("", getattr(code, "co_qualname", code.co_name)) or "?"
    return _cap(f"{where}:{frame.f_lineno} in {func}")


def _waiting_file(frame: FrameType) -> bool:
    return PurePath(frame.f_code.co_filename).name in _IDLE_FILES


def top_frames(frame: FrameType | None, n: int = FRAMES_PER_THREAD) -> list[str]:
    """The innermost n frames of a stack, innermost first. A run of frames in
    the standard library's waiting code (Condition.wait inside Event.wait,
    say) counts as one, so the frames sent say what the thread waits for."""
    out: list[str] = []
    in_wait = False
    while frame is not None and len(out) < n:
        waiting = _waiting_file(frame)
        if not (waiting and in_wait):
            out.append(frame_line(frame))
        in_wait = waiting
        frame = frame.f_back
    return out


def _names() -> dict[int, str]:
    return {t.ident: t.name for t in threading.enumerate() if t.ident is not None}


def _fit(groups: list[dict[str, Any]], limit: int = SUMMARY_MAX) -> list[dict[str, Any]]:
    """Drop groups from the end until the whole list is under `limit` chars of JSON."""
    groups = groups[:MAX_GROUPS]
    while groups and len(json.dumps(groups, ensure_ascii=False)) > limit:
        groups = groups[:-1]
    return groups


def summary(frames: Mapping[int, FrameType] | None = None, names: Mapping[int, str] | None = None,
            limit: int = SUMMARY_MAX) -> list[dict[str, Any]]:
    """Every thread's name and top frames, threads with the same stack together
    (the 16 gate workers usually wait in the same place): a list of
    {"threads": [names], "n": how many, "frames": [innermost first]}, most
    common first, under `limit` characters of JSON."""
    frames = sys._current_frames() if frames is None else frames
    names = _names() if names is None else names
    groups: dict[tuple[str, ...], list[str]] = {}
    for ident, frame in frames.items():
        groups.setdefault(tuple(top_frames(frame)), []).append(thread_name(names.get(ident)))
    out = [{"threads": sorted(who)[:5], "n": len(who), "frames": list(stack)}
           for stack, who in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))]
    return _fit(out, limit)


# -- a thread waiting, not working -------------------------------------------
# For cpu_hot only: a thread parked in a wait shows up in every poll and says
# nothing about where the CPU went. Its innermost frame is in the standard
# library's waiting code, or on a line that sleeps or waits.
_IDLE_FILES = {"threading.py", "queue.py", "selectors.py", "socket.py", "ssl.py", "subprocess.py"}
_IDLE_LINE = re.compile(r"\b(sleep|select|poll|wait|wait_for|join|acquire|accept|recv|recv_into|readline)\(")


def is_idle(frame: FrameType | None) -> bool:
    if frame is None:
        return True
    code = frame.f_code
    if _waiting_file(frame):
        return True
    line = linecache.getline(code.co_filename, frame.f_lineno)
    return bool(_IDLE_LINE.search(line))


def sample(polls: int = 20, over: float = 2.0, skip: Iterable[int] = (),
           current: Callable[[], Mapping[int, FrameType]] = sys._current_frames,
           names: Callable[[], Mapping[int, str]] = _names,
           sleep: Callable[[float], None] = time.sleep, top: int = 5) -> dict[str, Any]:
    """Poll every thread's stack `polls` times over `over` seconds and count
    how often each (thread, top frames) was seen working. The `top` most
    seen, with their counts; waiting threads and `skip` (the caller) left out."""
    skip = set(skip)
    seen: Counter[tuple[str, tuple[str, ...]]] = Counter()
    idle = 0
    gap = over / max(polls, 1)
    for i in range(polls):
        who = names()
        for ident, frame in current().items():
            if ident in skip:
                continue
            if is_idle(frame):
                idle += 1
                continue
            seen[(thread_name(who.get(ident)), tuple(top_frames(frame)))] += 1
        if i < polls - 1:
            sleep(gap)
    busiest = [{"thread": name, "count": n, "frames": list(stack)}
               for (name, stack), n in sorted(seen.items(), key=lambda kv: (-kv[1], kv[0]))[:top]]
    return {"polls": polls, "idle_samples": idle, "busy_samples": sum(seen.values()), "top": _fit(busiest)}


class CpuHot:
    """When to take a cpu_hot sample: cpu_pct_1m at or above HOT_PCT for
    HOT_MINUTES heartbeats in a row, and not within EVERY_S of the last one."""

    HOT_PCT = 60.0
    HOT_MINUTES = 2
    EVERY_S = 600.0

    def __init__(self) -> None:
        self.streak = 0
        self.last: float | None = None

    def should_sample(self, cpu_pct: float | None, now: float) -> bool:
        if cpu_pct is None or cpu_pct < self.HOT_PCT:
            self.streak = 0
            return False
        self.streak += 1
        if self.streak < self.HOT_MINUTES:
            return False
        if self.last is not None and now - self.last < self.EVERY_S:
            return False
        self.last = now
        return True


class LoopLag:
    """The event loop's worst lateness: a ticker asks to wake every INTERVAL
    seconds and keeps the largest overshoot. `take()` returns the worst since
    the last take, in ms, and starts again. A loop that is stuck right now
    counts too: the time since the last tick, past INTERVAL, is lateness
    already, even though the ticker can't run to say so."""

    INTERVAL = 1.0

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._worst = 0.0
        self._last_tick: float | None = None
        self._task: asyncio.Task[None] | None = None

    def tick(self, late_s: float) -> None:
        with self._lock:
            self._last_tick = self._clock()
            self._worst = max(self._worst, late_s)

    def stalled_s(self) -> float:
        """How long past its time the next tick is, now (0 when on time or not started)."""
        with self._lock:
            if self._last_tick is None:
                return 0.0
            return max(0.0, self._clock() - self._last_tick - self.INTERVAL)

    def take(self) -> int | None:
        """The worst lateness since the last take, in ms; None before the ticker starts."""
        stalled = self.stalled_s()
        with self._lock:
            if self._last_tick is None:
                return None
            worst, self._worst = max(self._worst, stalled), 0.0
        return round(worst * 1000)

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        self.tick(0.0)
        while True:
            asked = loop.time()
            await asyncio.sleep(self.INTERVAL)
            self.tick(max(0.0, loop.time() - asked - self.INTERVAL))

    def start(self) -> None:
        """Start the ticker on the running loop, once."""
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self.run(), name="loop-lag")


LOOP_LAG = LoopLag()


class LoopLagStart:
    """ASGI middleware that starts LOOP_LAG on the server's loop with the first
    thing the server sends it (the lifespan startup, or the first request)."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        with contextlib.suppress(Exception):  # a measurement never stops a request
            LOOP_LAG.start()
        await self.app(scope, receive, send)
