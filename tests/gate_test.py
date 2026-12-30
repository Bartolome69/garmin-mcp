"""The limits every Garmin call runs under (garmin_mcp/gate.py).

    python tests/gate_test.py
"""

from __future__ import annotations

import contextvars
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from garmin_mcp import gate as gate_mod, telemetry  # noqa: E402
from garmin_mcp.gate import (  # noqa: E402
    BUSY, SLOW, YOURS_BUSY, Gate, GarminBusy, GarminRateLimited, GarminSlow, is_rate_limited,
)

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail else ''}")
    if not ok:
        failures.append(name)


class TooMany(Exception):
    pass


TooMany.__name__ = "GarminConnectTooManyRequestsError"


def raised(fn) -> BaseException | None:
    try:
        fn()
    except BaseException as exc:  # noqa: BLE001
        return exc
    return None


print("a call that answers")
g = Gate(workers=4, timeout=2)
check("returns what Garmin gave", g.call("a", lambda: 42) == 42)
check("frees the person's slot afterwards", g._in_flight == {})

print("\na call that hangs")
telemetry.take()
g = Gate(workers=2, timeout=0.3)
started = time.monotonic()
release = threading.Event()
exc = raised(lambda: g.call("a", lambda: release.wait(5)))
took = time.monotonic() - started
check("gives up at the time limit, not when Garmin does", isinstance(exc, GarminSlow) and took < 1.5, f"{took:.2f}s")
check("with a clear message", str(exc) == SLOW, str(exc))
check("and counts it", telemetry.peek("garmin_timeouts") == 1)
check("the person's slot stays held while the hung call still runs", g.requests_in_flight("a") == 1, str(g._in_flight))
release.set()
time.sleep(0.2)
check("and is freed when it ends", g._in_flight == {}, str(g._in_flight))

print("\none person, many calls")
g = Gate(workers=8, timeout=3, per_user=2)
gate_open = threading.Event()
results: list = []


def slow_call() -> None:
    try:
        results.append(g.call("a", lambda: gate_open.wait(2) and "done"))
    except BaseException as exc:  # noqa: BLE001
        results.append(exc)


threads = [threading.Thread(target=slow_call) for _ in range(2)]
for t in threads:
    t.start()
time.sleep(0.1)
check("two calls in flight for one person", g.requests_in_flight("a") == 2, str(g._in_flight))
third = raised(lambda: g.call("a", lambda: "third", timeout=0.3))
check("a third waits for a slot, then is turned away kindly",
      isinstance(third, GarminBusy) and str(third) == YOURS_BUSY, repr(third))
check("someone else isn't held up by them", g.call("b", lambda: "other") == "other")
gate_open.set()
for t in threads:
    t.join()
check("both of the first two finished", results.count("done") == 2, str(results))
check("then the person can call again", g.call("a", lambda: "again") == "again")

print("\none tool's reads side by side")
from garmin_mcp.gate import REQUEST  # noqa: E402

g = Gate(workers=8, timeout=3, per_user=2)
token = REQUEST.set("tool-1")
began = time.monotonic()
outs: list = []
readers = [threading.Thread(target=lambda ctx=contextvars.copy_context(): outs.append(
    ctx.run(g.call, "a", lambda: time.sleep(0.3) or "read"))) for _ in range(5)]
for t in readers:
    t.start()
time.sleep(0.1)
check("five reads of one tool share one of the person's slots", g.requests_in_flight("a") == 1,
      str(g._in_flight))
for t in readers:
    t.join()
REQUEST.reset(token)
check("so they all run at once (about 0.3 s, not 0.9)", outs.count("read") == 5 and time.monotonic() - began < 0.6,
      f"{time.monotonic() - began:.2f}s")

print("\nGarmin says slow down")
telemetry.take()
naps: list[float] = []
g = Gate(workers=2, timeout=2, sleep=naps.append)
tries = {"n": 0}


def limited_twice():
    tries["n"] += 1
    if tries["n"] <= 2:
        raise TooMany("Rate limit exceeded: 429")
    return "ok"


check("retried after backoff, and the third try answers", g.call("a", limited_twice) == "ok")
check("two pauses, growing, with jitter (0.5-1 s, then 1-2 s)",
      len(naps) == 2 and 0.5 <= naps[0] <= 1.0 and 1.0 <= naps[1] <= 2.0, str(naps))
check("each 429 counted", telemetry.peek("garmin_429s") == 2)

naps.clear()
clock = {"t": 1000.0}
g = Gate(workers=2, timeout=2, sleep=naps.append, clock=lambda: clock["t"], cooldown=300)
exc = raised(lambda: g.call("a", lambda: (_ for _ in ()).throw(TooMany("429 too many"))))
check("three 429s in a row: given up, saying so", isinstance(exc, GarminRateLimited) and "rate limit" in str(exc),
      repr(exc))
check("and the person rests five minutes", abs(g.cooling("a") - 300) < 1)
calls = {"n": 0}
exc = raised(lambda: g.call("a", lambda: calls.__setitem__("n", 1)))
check("during the rest, nothing is sent to Garmin", isinstance(exc, GarminRateLimited) and calls["n"] == 0,
      repr(exc))
check("the message says how long", "5 minutes" in str(exc), str(exc))
check("someone else isn't rested", g.call("b", lambda: "fine") == "fine")
clock["t"] += 301
check("after five minutes they can ask again", g.call("a", lambda: "back") == "back")
check("other errors aren't retried", isinstance(raised(lambda: g.call("a", lambda: 1 / 0)), ZeroDivisionError))

print("\nthe pool is swamped")
g = Gate(workers=1, timeout=1, max_queue=2, per_user=10)
hold = threading.Event()
blockers = [threading.Thread(target=lambda: raised(lambda: g.call(f"u{i}", lambda: hold.wait(3)))) for i in range(3)]
for t in blockers:
    t.start()
time.sleep(0.15)
check("one running, two waiting", g.busy_workers() == 1 and g.queue_depth() == 2,
      f"busy {g.busy_workers()} waiting {g.queue_depth()}")
started = time.monotonic()
exc = raised(lambda: g.call("late", lambda: "never"))
check("a fourth is turned away at once, not queued", isinstance(exc, GarminBusy) and str(exc) == BUSY
      and time.monotonic() - started < 0.2, repr(exc))
hold.set()
for t in blockers:
    t.join()
time.sleep(0.1)
check("the queue drains back to nothing", g.queue_depth() == 0 and g.busy_workers() == 0)

print("\ncalls inside calls, and context")
g = Gate(workers=1, timeout=2)
check("a call made from inside a call runs in place (no waiting on itself)",
      g.call("a", lambda: g.call("a", lambda: "inner")) == "inner")
who: contextvars.ContextVar[str] = contextvars.ContextVar("who", default="nobody")
who.set("this request")
check("the caller's context goes with the call", g.call("a", lambda: who.get()) == "this request")

print("\nrecognising a rate limit")
check("garminconnect's TooManyRequests", is_rate_limited(TooMany("x")))
err = RuntimeError("Garmin is limiting how often Daash can ask.")
err.status = 429
check("the official API's refusal", is_rate_limited(err))
check("not a 404", not is_rate_limited(RuntimeError("API Error 404")))

print("\nthe library's bare HTTP errors (Dec 2)")
from garmin_mcp.gate import http_status  # noqa: E402


class Conn(Exception):
    pass


Conn.__name__ = "GarminConnectConnectionError"
check("a bare 'API Error 429' is Garmin's slow down, though it says no 'rate' or 'too many'",
      is_rate_limited(Conn("API Error 429")))
check("with its detail too", is_rate_limited(Conn("API Error 429 - Too Many Requests")))
check("other statuses aren't", not any(is_rate_limited(Conn(f"API Error {n}")) for n in (400, 403, 409, 500, 502, 503)))
check("a number that only looks like one isn't", not is_rate_limited(Conn("API Error 4290")) and not is_rate_limited(Conn("took 429 ms")))
check("http_status reads the number from the text, an attribute or a response",
      http_status(Conn("API Error 503 - Service Unavailable")) == 503 and http_status("Could not reach (X, HTTP 500)") == 500
      and http_status(Conn("no status here")) is None and http_status(Conn("API Error 99")) is None)
resp_exc = Conn("x")
resp_exc.response = type("R", (), {"status_code": 409})()
check("and from a response's status_code", http_status(resp_exc) == 409)

naps2: list[float] = []
telemetry.take()
g2 = Gate(workers=2, timeout=2, sleep=naps2.append)
bare = {"n": 0}


def bare_429_once():
    bare["n"] += 1
    if bare["n"] == 1:
        raise Conn("API Error 429")
    return "ok"


check("a bare 429 is retried after a pause, and the second try answers", g2.call("a", bare_429_once) == "ok" and len(naps2) == 1)
check("and counted", telemetry.peek("garmin_429s") == 1)

print("\nthrough a Garmin session")
from garmin_mcp.session import GarminError, GarminSession  # noqa: E402
import garmin_mcp.session as session_mod  # noqa: E402

slow = Gate(workers=1, timeout=0.2)
session_mod.gate = slow
s = GarminSession(tokenstore="blob", owner="someone")
s._client = object()
exc = raised(lambda: s.run(lambda c: time.sleep(1)))
check("a slow Garmin reaches the tool as a GarminError with the friendly words",
      isinstance(exc, GarminError) and str(exc) == SLOW, repr(exc))

print("\nfresh sign-ins, a few at a time (Dec 13)")
from garmin_mcp.gate import SIGNIN_CONCURRENCY, SIGNIN_WAIT_S, CALL_TIMEOUT_S, WORKERS, SignInCap  # noqa: E402

check("by default 4 at once, waiting at most 10 s", SIGNIN_CONCURRENCY == 4 and SIGNIN_WAIT_S == 10.0,
      f"{SIGNIN_CONCURRENCY}, {SIGNIN_WAIT_S}")
check("the wait fits well inside the call's time limit", SIGNIN_WAIT_S < CALL_TIMEOUT_S / 2)
check("the 30 s call limit and the 16 workers are unchanged", CALL_TIMEOUT_S == 30.0 and WORKERS == 16)

telemetry.take()
cap = SignInCap(limit=2, wait=5)
lock = threading.Lock()
now_in = [0]
most_in = [0]
done: list = []


def sign_in() -> None:
    with cap.slot() as held:
        with lock:
            now_in[0] += 1
            most_in[0] = max(most_in[0], now_in[0])
        time.sleep(0.1)
        with lock:
            now_in[0] -= 1
    done.append(held)


started = time.monotonic()
crowd = [threading.Thread(target=sign_in) for _ in range(6)]
for t in crowd:
    t.start()
for t in crowd:
    t.join()
took = time.monotonic() - started
check("six at once: never more than two signing in together", most_in[0] == 2, str(most_in[0]))
check("and every one gets through, with a place, none turned away", done == [True] * 6, str(done))
check("in turns, not one after another in full", 0.25 < took < 1.5, f"{took:.2f}s")
check("the four that had to wait are counted", telemetry.peek("signin_waits") == 4, str(telemetry.peek("signin_waits")))
check("every place is given back", cap.active() == 0)

telemetry.take()
cap = SignInCap(limit=1, wait=0.2)
hold = threading.Event()


def hold_a_place() -> None:
    with cap.slot():
        hold.wait(3)


holder = threading.Thread(target=hold_a_place)
holder.start()
time.sleep(0.05)
started = time.monotonic()
with cap.slot() as held:
    waited = time.monotonic() - started
check("when no place frees up, the wait ends at its limit", 0.15 < waited < 0.6, f"{waited:.2f}s")
check("and the sign-in goes ahead anyway, without a place (a wait, never an error)", held is False)
check("going ahead takes no place, so none is given back twice", cap.active() == 1, str(cap.active()))
check("that wait is counted too", telemetry.peek("signin_waits") == 1)
hold.set()
holder.join()

cap = SignInCap(limit=1, wait=5)
exc = None
try:
    with cap.slot():
        raise RuntimeError("Garmin said no")
except RuntimeError as e:
    exc = e
check("a sign-in that fails gives its place back", exc is not None and cap.active() == 0)
started = time.monotonic()
with cap.slot() as held:
    pass
check("so the next one doesn't wait", held and time.monotonic() - started < 0.1)

telemetry.take()
off = SignInCap(limit=0, wait=5)
inside = threading.Barrier(3, timeout=2)
ok: list = []


def off_sign_in() -> None:
    with off.slot():
        try:
            inside.wait()
            ok.append(True)
        except threading.BrokenBarrierError:
            ok.append(False)


trio = [threading.Thread(target=off_sign_in) for _ in range(3)]
for t in trio:
    t.start()
for t in trio:
    t.join()
check("GARMIN_SIGNIN_CONCURRENCY=0 turns the cap off", ok == [True] * 3 and telemetry.peek("signin_waits") == 0)

print("\nfresh sign-ins through Garmin sessions")
session_mod.gate = Gate(workers=8, timeout=5)
session_mod.signins = SignInCap(limit=2, wait=5)
telemetry.take()
signing = [0]
most_signing = [0]


class SlowLogin:
    def __init__(self, **_):
        self.client = None

    def login(self, tokenstore=None):
        with lock:
            signing[0] += 1
            most_signing[0] = max(most_signing[0], signing[0])
        time.sleep(0.1)
        with lock:
            signing[0] -= 1

    def profile(self):
        return "hello"


real_build = session_mod.build_client
session_mod.build_client = lambda **kw: SlowLogin(**kw)
answers: list = []
people = [GarminSession(tokenstore=f"blob-{i}", owner=f"person-{i}") for i in range(6)]


def first_call(s) -> None:
    try:
        answers.append(s.run(lambda c: c.profile()))
    except BaseException as e:  # noqa: BLE001
        answers.append(e)


crowd = [threading.Thread(target=first_call, args=(p,)) for p in people]
for t in crowd:
    t.start()
for t in crowd:
    t.join()
check("six people's first calls after a restart all answer", answers == ["hello"] * 6, str(answers))
check("with at most two signing in to Garmin at once", most_signing[0] == 2, str(most_signing[0]))
check("the waits are counted for the heartbeat", telemetry.peek("signin_waits") == 4, str(telemetry.peek("signin_waits")))
most_signing[0] = 0
telemetry.take()
for p in people:
    p.run(lambda c: c.profile())
check("calls after the sign-in don't touch the cap", most_signing[0] == 0 and telemetry.peek("signin_waits") == 0)
session_mod.build_client = real_build

print("\nthe screen on view goes before what is behind it (Dec 24)")


def asks(g: Gate, name: str, behind: bool, hold: threading.Event | None, started: list, request: str | None = None) -> threading.Thread:
    """A call by one person, in a context of its own, noting when it starts."""
    def go() -> None:
        gate_mod.BEHIND.set(behind)
        gate_mod.REQUEST.set(request)

        def work() -> None:
            started.append(name)
            if hold is not None:
                hold.wait(5)
        g.call("runner", work)

    t = threading.Thread(target=lambda: contextvars.Context().run(go))
    t.start()
    time.sleep(0.05)
    return t


g = Gate(workers=8, per_user=2)
hold, order = threading.Event(), []
crowd = [asks(g, "race card", True, hold, order), asks(g, "fetched ahead", True, hold, order)]
check("reads behind the screen take one of the two slots", order == ["race card"], str(order))
crowd.append(asks(g, "today", False, hold, order))
check("so the screen on view starts at once", order == ["race card", "today"], str(order))
crowd.append(asks(g, "today's next read", False, None, order, request=None))
check("two requests is still the most one person has", g.requests_in_flight("runner") == 2, str(g.requests_in_flight("runner")))
hold.set()
for t in crowd:
    t.join(5)
check("everything waiting goes in the end", sorted(order) == sorted(["race card", "fetched ahead", "today", "today's next read"]), str(order))
check("nothing is left behind", not g._in_flight and not g._behind and not g._line, str((g._in_flight, g._behind, g._line)))

# One reader asking again and again (session.refresh_later) doesn't take the slot back from one already waiting.
g, order = Gate(workers=8, per_user=2), []


def one_after_another() -> None:
    gate_mod.BEHIND.set(True)
    for i in range(6):
        g.call("runner", lambda: (order.append("again"), time.sleep(0.05)))


reader = threading.Thread(target=lambda: contextvars.Context().run(one_after_another))
reader.start()
time.sleep(0.02)
waiter = asks(g, "waiting", True, None, order)
waiter.join(5)
reader.join(5)
check("first come first served", order.index("waiting") <= 2, str(order))

# A wait that runs out leaves no place in the line.
g, hold, order = Gate(workers=8, per_user=1, timeout=0.2), threading.Event(), []
first = threading.Thread(target=lambda: contextvars.Context().run(lambda: g.call("runner", lambda: hold.wait(5), timeout=5)))
first.start()
time.sleep(0.05)
try:
    g.call("runner", lambda: None)
    check("a wait past the limit is turned away", False)
except gate_mod.GarminBusy:
    check("a wait past the limit is turned away", True)
hold.set()
first.join(5)
check("and holds up nobody after it", g.call("runner", lambda: "ok") == "ok" and not g._line)

print("\ntoken refreshes during calls share the cap (Dec 13)")
session_mod.signins = SignInCap(limit=2, wait=5)
telemetry.take()
refreshing = [0]
most_refreshing = [0]


class Inner:
    def _refresh_session(self):
        with lock:
            refreshing[0] += 1
            most_refreshing[0] = max(most_refreshing[0], refreshing[0])
        time.sleep(0.1)
        with lock:
            refreshing[0] -= 1


class RefreshingLogin:
    """Like garminconnect: login() may refresh, and so may any request (_run_request)."""

    def __init__(self, **_):
        self.client = Inner()

    def login(self, tokenstore=None):
        self.client._refresh_session()  # the proactive refresh inside a sign-in

    def profile(self):
        self.client._refresh_session()  # the token neared expiry during a call
        return "hello"


session_mod.build_client = lambda **kw: RefreshingLogin(**kw)
answers.clear()
people = [GarminSession(tokenstore=f"blob-r{i}", owner=f"refresher-{i}") for i in range(6)]
crowd = [threading.Thread(target=first_call, args=(p,)) for p in people]
started = time.monotonic()
for t in crowd:
    t.start()
for t in crowd:
    t.join()
took = time.monotonic() - started
check("six first calls that each refresh twice all answer", answers == ["hello"] * 6, str(answers))
check("never more than two token requests to Garmin at once", most_refreshing[0] == 2, str(most_refreshing[0]))
check("the refresh inside a sign-in doesn't wait for a second place (no 10 s stall)", took < 3, f"{took:.2f}s")
check("every place is given back", session_mod.signins.active() == 0, str(session_mod.signins.active()))
c = RefreshingLogin()
session_mod.cap_refreshes(c)
first = c.client._refresh_session
session_mod.cap_refreshes(c)
check("wrapping twice wraps once", c.client._refresh_session is first)
session_mod.cap_refreshes(object())
check("a client without _refresh_session is left alone (no error)", True)
session_mod.build_client = real_build

print()
if failures:
    print(f"{len(failures)} check(s) failed: {', '.join(failures)}")
    raise SystemExit(1)
print("all checks passed")
