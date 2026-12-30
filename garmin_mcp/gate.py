"""Every Garmin call goes through here (Nov 25).

From 15 to 25 Nov the server froze about 20 times. Nothing capped how many
Garmin calls could be waiting at once, how long one could take, or how hard
Daash kept asking after Garmin said slow down. This is that cap:

- one fixed pool of GARMIN_POOL_WORKERS threads (16) runs every call;
- a call gets GARMIN_CALL_TIMEOUT_S (30) seconds, then the person is told
  Garmin is slow instead of waiting on a hang;
- one person has at most GARMIN_PER_USER (2) requests in flight. A request
  is one tool call: the reads a tool makes side by side (get_readiness makes
  five) share its slot, so the cap stops a person piling up work without
  making each answer slower. A call outside any tool counts as its own;
- Garmin's rate limit (429) is retried with backoff and jitter, three
  attempts in all, then that person rests for five minutes;
- past GARMIN_POOL_MAX_QUEUE (50) calls waiting, a new one is turned away at
  once rather than queued behind them;
- at most GARMIN_SIGNIN_CONCURRENCY (4) fresh Garmin sign-ins run at once
  (Dec 13, see SignInCap below). The rest wait their turn, for at most
  GARMIN_SIGNIN_WAIT_S (10) seconds, then go ahead anyway: a wait, never an
  error.

A call that times out keeps running on its thread until garminconnect's own
request timeout ends it (Python can't stop a thread); the person's slot is
held until then, so a hang can't pile up behind them.
"""

from __future__ import annotations

import re
import asyncio
import contextlib
import functools
import contextvars
import logging
import os
import random
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any, Callable, Iterator

from . import telemetry, timing

log = logging.getLogger(__name__)


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return max(0.1, float(os.environ.get(name, default)))
    except ValueError:
        return default


WORKERS = _env_int("GARMIN_POOL_WORKERS", 16)
CALL_TIMEOUT_S = _env_float("GARMIN_CALL_TIMEOUT_S", 30.0)
PER_USER = _env_int("GARMIN_PER_USER", 2)
MAX_QUEUE = _env_int("GARMIN_POOL_MAX_QUEUE", 50)
RATE_ATTEMPTS = 3
BACKOFF_BASE_S = 1.0
BACKOFF_MAX_S = 8.0
COOLDOWN_S = _env_float("GARMIN_RATE_COOLDOWN_S", 300.0)


def _env_cap(name: str, default: int) -> int:
    """Like _env_int, but 0 is allowed: it turns the cap off."""
    try:
        return max(0, int(os.environ.get(name, default)))
    except ValueError:
        return default


SIGNIN_CONCURRENCY = _env_cap("GARMIN_SIGNIN_CONCURRENCY", 4)
SIGNIN_WAIT_S = _env_float("GARMIN_SIGNIN_WAIT_S", 10.0)

SLOW = "Garmin is slow right now, try again in a minute."
BUSY = "Daash is very busy right now, try again in a minute."
YOURS_BUSY = "Daash is still waiting on Garmin for your last request, try again in a minute."


def _rate_message(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    return (f"Garmin is limiting how often Daash can ask for this account (rate limit). "
            f"Try again in {minutes} minute{'s' if minutes != 1 else ''}.")


# The tool call in progress, set by server.tool_errors, so the reads one tool
# makes side by side count as one of the person's requests.
REQUEST: contextvars.ContextVar[str | None] = contextvars.ContextVar("garmin_request", default=None)
# The app screen being opened, set by server.one_screen (Dec 22): Today asks several tools at once, and
# as requests of their own they queued behind each other for the person's two slots. One screen, one request.
SCREEN: contextvars.ContextVar[str | None] = contextvars.ContextVar("garmin_screen", default=None)
# Reads nobody is looking at yet (Dec 24): Today's race card, a tab fetched ahead of a tap. They held both of
# the person's slots while the screen on view waited 3 to 6 s for one, so they leave a slot free for it.
BEHIND: contextvars.ContextVar[bool] = contextvars.ContextVar("garmin_behind", default=False)


class GateError(RuntimeError):
    """A call turned away or given up on here; the message is for the person."""


class GarminSlow(GateError):
    pass


class GarminBusy(GateError):
    pass


class GarminRateLimited(GateError):
    pass


_STATUS = re.compile(r"\b(?:API Error|HTTP|status(?: code)?)[ :]*([1-5]\d\d)\b", re.I)


def http_status(exc: BaseException | str) -> int | None:
    """The HTTP status an error carries, if it says one: a status attribute, or "API Error 429" /
    "HTTP 500" in its text. garminconnect raises the same connection error for every HTTP error
    but 404, with the status only in the message (Dec 2)."""
    if not isinstance(exc, str):
        for name in ("status", "status_code", "code"):
            value = getattr(exc, name, None)
            if isinstance(value, int) and 100 <= value <= 599:
                return value
        response = getattr(exc, "response", None)
        value = getattr(response, "status_code", None)
        if isinstance(value, int) and 100 <= value <= 599:
            return value
    found = _STATUS.search(exc if isinstance(exc, str) else str(exc))
    return int(found.group(1)) if found else None


def is_rate_limited(exc: BaseException) -> bool:
    """Garmin's "slow down", from either route."""
    if type(exc).__name__ == "GarminConnectTooManyRequestsError":
        return True
    if http_status(exc) == 429:
        return True
    text = str(exc)
    return "429" in text and ("rate" in text.lower() or "too many" in text.lower())


class Gate:
    def __init__(self, workers: int = WORKERS, timeout: float = CALL_TIMEOUT_S, per_user: int = PER_USER,
                 max_queue: int = MAX_QUEUE, cooldown: float = COOLDOWN_S,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> None:
        self.workers, self.timeout, self.per_user = workers, timeout, per_user
        self.max_queue, self.cooldown_s = max_queue, cooldown
        self._sleep, self._clock = sleep, clock
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="garmin")
        self._cond = threading.Condition()
        # owner -> {request -> calls in flight}
        self._in_flight: dict[str, dict[str, int]] = {}
        # owner -> which of those requests are behind the screen on view (BEHIND)
        self._behind: dict[str, set[str]] = {}
        # owner -> the requests waiting for a slot, first come first: (ticket, behind the screen on view)
        self._line: dict[str, dict[int, bool]] = {}
        self._tickets = 0
        self._own = 0
        self._cooldown: dict[str, float] = {}
        self._waiting = 0
        self._busy = 0
        self._inside = threading.local()

    # -- what the heartbeat reads ------------------------------------------
    def queue_depth(self) -> int:
        with self._cond:
            return self._waiting

    def busy_workers(self) -> int:
        with self._cond:
            return self._busy

    def cooling(self, owner: str) -> float:
        """Seconds left of this person's rest after a rate limit, or 0."""
        with self._cond:
            until = self._cooldown.get(owner)
            left = (until - self._clock()) if until else 0.0
            if until and left <= 0:
                self._cooldown.pop(owner, None)
            return max(0.0, left)

    # -- the call ----------------------------------------------------------
    def call(self, owner: str | None, fn: Callable[[], Any], *, timeout: float | None = None) -> Any:
        """fn() on the pool, within the limits above. Raises GateError subclasses."""
        if getattr(self._inside, "on", False):
            # Already on one of the pool's threads (a call made by a call):
            # running it here keeps the pool from waiting on itself.
            return fn()
        owner = owner or "local"
        left = self.cooling(owner)
        if left > 0:
            telemetry.count("garmin_rate_limited_rejects")
            raise GarminRateLimited(_rate_message(left))
        limit = self.timeout if timeout is None else timeout
        request = REQUEST.get() or self._one_off()
        with timing.part("slot"):
            self._take_slot(owner, request, limit)
        released = [False]

        def release() -> None:
            if not released[0]:
                released[0] = True
                self._give_slot(owner, request)

        try:
            for attempt in range(RATE_ATTEMPTS):
                future = self._submit(fn)
                try:
                    result = future.result(timeout=limit)
                except FutureTimeout:
                    telemetry.count("garmin_timeouts")
                    if future.cancel():
                        release()
                    else:
                        # Still running: the slot is freed when it ends, not now.
                        released[0] = True
                        future.add_done_callback(lambda _f: self._give_slot(owner, request))
                    log.warning("Garmin call took over %.0f s; told the person Garmin is slow", limit)
                    raise GarminSlow(SLOW) from None
                except BaseException as exc:
                    if not is_rate_limited(exc):
                        raise
                    telemetry.count("garmin_429s")
                    if attempt + 1 >= RATE_ATTEMPTS:
                        with self._cond:
                            now = self._clock()
                            # Rests that have ended go as a new one starts, so
                            # the map holds only people resting now.
                            for who in [w for w, until in self._cooldown.items() if until <= now]:
                                self._cooldown.pop(who, None)
                            self._cooldown[owner] = now + self.cooldown_s
                        log.warning("Garmin rate-limited one account %d times; resting it %.0f s",
                                    RATE_ATTEMPTS, self.cooldown_s)
                        raise GarminRateLimited(_rate_message(self.cooldown_s)) from None
                    base = min(BACKOFF_MAX_S, BACKOFF_BASE_S * (2 ** attempt))
                    self._sleep(base * (0.5 + random.random() * 0.5))
                    continue
                return result
            raise GarminRateLimited(_rate_message(self.cooldown_s))  # pragma: no cover - loop always returns or raises
        finally:
            release()

    async def cpu(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Any:
        """fn(*args, **kwargs) on the pool's threads, awaited: CPU work such as parsing a
        recording, kept off the event loop (Dec 13: stream.parse_stream/analyse held it
        at 10:30). Not a Garmin call: no per-person slot, no timeout, not counted."""
        call = functools.partial(contextvars.copy_context().run, functools.partial(fn, *args, **kwargs))
        return await asyncio.get_running_loop().run_in_executor(self._pool, call)

    def _one_off(self) -> str:
        with self._cond:
            self._own += 1
            return f"call-{self._own}"

    def requests_in_flight(self, owner: str) -> int:
        with self._cond:
            return len(self._in_flight.get(owner, {}))

    def _take_slot(self, owner: str, request: str, limit: float) -> None:
        deadline = self._clock() + limit
        behind = BEHIND.get()
        with self._cond:
            self._tickets += 1
            ticket = self._tickets
            line = self._line.setdefault(owner, {})
            line[ticket] = behind
            try:
                while not self._may_go(owner, request, ticket, behind):
                    remaining = deadline - self._clock()
                    if remaining <= 0:
                        telemetry.count("garmin_user_capped")
                        raise GarminBusy(YOURS_BUSY)
                    self._cond.wait(timeout=remaining)
                mine = self._in_flight.setdefault(owner, {})
                mine[request] = mine.get(request, 0) + 1
                if behind:
                    self._behind.setdefault(owner, set()).add(request)
            finally:
                line.pop(ticket, None)
                if not line:
                    self._line.pop(owner, None)
                else:
                    self._cond.notify_all()  # whoever was next after this one may be able to go too

    def _may_go(self, owner: str, request: str, ticket: int, behind: bool) -> bool:
        """Whether this call may start: its request already has a slot, or one is free and it is next.

        The screen on view goes before anything behind it, and what is behind it leaves a slot free for it.
        Within each, first come first served: reads made one after another behind an answer (session.refresh_later)
        took the slot back each time before a waiting one woke (Dec 24)."""
        mine = self._in_flight.get(owner, {})
        if request in mine:
            return True
        if len(mine) >= self.per_user:
            return False
        if behind and len(self._behind.get(owner, ())) >= max(1, self.per_user - 1):
            return False
        return not any((other < ticket and theirs == behind) or (behind and not theirs)
                       for other, theirs in self._line.get(owner, {}).items())

    def _give_slot(self, owner: str, request: str) -> None:
        with self._cond:
            mine = self._in_flight.get(owner, {})
            n = mine.get(request, 0) - 1
            if n > 0:
                mine[request] = n
            else:
                mine.pop(request, None)
                behind = self._behind.get(owner)
                if behind:
                    behind.discard(request)
                    if not behind:
                        self._behind.pop(owner, None)
            if not mine:
                self._in_flight.pop(owner, None)
            self._cond.notify_all()

    def _submit(self, fn: Callable[[], Any]) -> Future:
        with self._cond:
            if self._waiting >= self.max_queue:
                telemetry.count("garmin_queue_full")
                raise GarminBusy(BUSY)
            self._waiting += 1
        telemetry.count("garmin_calls")
        context = contextvars.copy_context()
        started = [False]
        screen, asked = timing.current(), self._clock()

        def run() -> Any:
            waited = self._clock() - asked
            if screen is not None and waited > 0.01:
                now = time.monotonic()
                screen.add("queue", now - waited, now)
            with self._cond:
                self._waiting -= 1
                self._busy += 1
            started[0] = True
            self._inside.on = True
            try:
                return context.run(fn)
            finally:
                self._inside.on = False
                with self._cond:
                    self._busy -= 1

        future = self._pool.submit(run)

        def cancelled(f: Future) -> None:
            if f.cancelled() and not started[0]:
                with self._cond:
                    self._waiting -= 1

        future.add_done_callback(cancelled)
        return future


class SignInCap:
    """How many fresh Garmin sign-ins run at once (Dec 13).

    After a restart nobody has a Garmin client in memory, so everyone's first
    call signs in to Garmin again from their stored token. Many people did
    that together on 13 Dec, and calls ran 20-48 s for five minutes. A few at
    a time get through faster than all of them at once.

    slot() waits for one of `limit` places. The wait is bounded: after
    `wait` seconds the sign-in goes ahead without a place, so the cap can make
    a sign-in later but never fails one, and can't hold a pool worker for
    longer than `wait`. Every wait counts as signin_waits (server_heartbeat's
    signin_waits_1m). A limit of 0 turns the cap off.

    Dec 13: Garmin token refreshes during a call (garminconnect renews the
    access token when it nears expiry, or after a 401) take a place too
    (session.cap_refreshes), so a restart's reconnect burst can't send more
    than `limit` token requests to Garmin at once either way. A thread that
    already holds a place (the refresh inside a sign-in) doesn't take a second.
    """

    def __init__(self, limit: int = SIGNIN_CONCURRENCY, wait: float = SIGNIN_WAIT_S,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.limit, self.wait_s = limit, wait
        self._clock = clock
        self._cond = threading.Condition()
        self._active = 0
        self._mine = threading.local()

    def active(self) -> int:
        with self._cond:
            return self._active

    @contextlib.contextmanager
    def slot(self) -> Iterator[bool]:
        """Yields whether a place was had (False: waited the most, went ahead anyway)."""
        if self.limit <= 0 or getattr(self._mine, "depth", 0):
            # Off, or this thread already holds a place (a refresh inside a sign-in).
            yield True
            return
        held = False
        with self._cond:
            if self._active < self.limit:
                held = True
            else:
                telemetry.count("signin_waits")
                deadline = self._clock() + self.wait_s
                while self._active >= self.limit:
                    remaining = deadline - self._clock()
                    if remaining <= 0:
                        break
                    self._cond.wait(timeout=remaining)
                held = self._active < self.limit
            if held:
                self._active += 1
        if not held:
            log.info("Waited %.0f s for a Garmin sign-in place; going ahead anyway", self.wait_s)
        self._mine.depth = 1
        try:
            yield held
        finally:
            self._mine.depth = 0
            if held:
                with self._cond:
                    self._active -= 1
                    self._cond.notify_all()


gate = Gate()
signins = SignInCap()
