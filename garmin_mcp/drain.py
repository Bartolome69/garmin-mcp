"""Stopping without dropping calls (Dec 13).

A deploy or a restart sends the web process SIGTERM (or SIGINT, Fly's
default). Until now uvicorn closed its socket at once, so a call that arrived
during the stop was refused outright, and Fly's default 5 s kill timeout could
cut a Garmin read off halfway.

Now the stop goes in this order:

1. stop taking new work: every new request gets 503 with Retry-After, /health
   included, so Fly's health check sees the machine is going;
2. the calls already running carry on, for up to DRAIN_S (20 s);
3. writes still held in memory are flushed (flush hooks: the token first-use
   writes, once store.flush_token_uses exists);
4. uvicorn is told to exit, and closes what's left (an idle event stream, say)
   within its own short graceful timeout.

fly.toml's kill_timeout (30 s) is longer than all of that together, so Fly's
SIGKILL never lands first. A second signal skips the wait.

Long-lived event streams (GET with Accept: text/event-stream) aren't counted
as calls in flight: they never finish on their own, so waiting for them would
always take the full 20 s.
"""

from __future__ import annotations

import contextlib
import logging
import os
import threading
import time
from typing import Any, Callable

log = logging.getLogger(__name__)

DRAIN_S = float(os.environ.get("GARMIN_MCP_DRAIN_S", "20"))
# After the drain, how long uvicorn gives connections that are still open.
CLOSE_S = 5
RETRY_AFTER_S = 5


class Drain:
    """Counts the requests in flight, and turns new ones away once draining."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._in_flight = 0
        self.draining = False
        self.started_at: float | None = None
        self.flush_hooks: list[Callable[[], Any]] = []

    def in_flight(self) -> int:
        with self._cond:
            return self._in_flight

    def enter(self) -> bool:
        """Count one request in; False when draining (answer 503 instead)."""
        with self._cond:
            if self.draining:
                return False
            self._in_flight += 1
            return True

    def leave(self) -> None:
        with self._cond:
            self._in_flight -= 1
            self._cond.notify_all()

    def begin(self) -> bool:
        """Start draining. False if it had already started."""
        with self._cond:
            if self.draining:
                return False
            self.draining = True
            self.started_at = time.monotonic()
            return True

    def wait_idle(self, timeout: float) -> bool:
        """Wait for the calls in flight to finish; True if they all did in time."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._in_flight > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cond.wait(timeout=remaining)
            return True

    def flush(self) -> None:
        """Writes still held in memory, before the process goes."""
        for hook in list(self.flush_hooks):
            try:
                hook()
            except Exception:  # noqa: BLE001 - one failed flush mustn't stop the others or the exit
                log.exception("flush before exit failed")


state = Drain()


def _flush_token_uses() -> None:
    # The token first-use writes are batched in memory by the event-loop change
    # (store.flush_token_uses, PR #126). Until that is on main there is nothing
    # to flush; once it is, this picks it up without another change here.
    from . import store
    flush = getattr(store, "flush_token_uses", None)
    if callable(flush):
        flush()


state.flush_hooks.append(_flush_token_uses)


def _is_stream(scope: dict[str, Any]) -> bool:
    if scope.get("method") != "GET":
        return False
    for name, value in scope.get("headers") or ():
        if name == b"accept" and b"text/event-stream" in value:
            return True
    return False


class DrainMiddleware:
    """Outermost ASGI layer: counts calls in flight, answers 503 while draining."""

    def __init__(self, app: Any, drain: Drain | None = None) -> None:
        self.app = app
        self.drain = drain or state

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        counted = not _is_stream(scope)
        if self.drain.draining or (counted and not self.drain.enter()):
            await send({"type": "http.response.start", "status": 503, "headers": [
                (b"content-type", b"text/plain; charset=utf-8"),
                (b"retry-after", str(RETRY_AFTER_S).encode()),
                (b"cache-control", b"no-store"),
                (b"connection", b"close"),
            ]})
            await send({"type": "http.response.body", "body": b"Daash is restarting; try again in a few seconds.\n"})
            return
        try:
            await self.app(scope, receive, send)
        finally:
            if counted:
                self.drain.leave()


def serve(app: Any, host: str, port: int, drain: Drain | None = None, drain_s: float | None = None,
          **config: Any) -> None:
    """uvicorn.run, with the drain above in front of the stop."""
    import uvicorn

    drain = drain or state
    wait_s = DRAIN_S if drain_s is None else drain_s

    class DrainingServer(uvicorn.Server):
        def handle_exit(self, sig: int, frame: Any) -> None:
            if not drain.begin():
                # A second signal: stop waiting (uvicorn's own handling; a second SIGINT forces it).
                super().handle_exit(sig, frame)
                return
            # Kept so uvicorn raises it again once it has shut down (hosted._after_stop).
            self._captured_signals.append(sig)
            log.info("Stopping: no new requests; waiting up to %.0f s for %d in flight", wait_s, drain.in_flight())
            threading.Thread(target=self._finish, name="drain", daemon=True).start()

        def _finish(self) -> None:
            done = drain.wait_idle(wait_s)
            if not done:
                log.warning("Stopping: %d request(s) still running after %.0f s; going anyway",
                            drain.in_flight(), wait_s)
            with contextlib.suppress(Exception):
                drain.flush()
            self.should_exit = True

    config.setdefault("timeout_graceful_shutdown", CLOSE_S)
    server = DrainingServer(uvicorn.Config(DrainMiddleware(app, drain), host=host, port=port, **config))
    server.run()
