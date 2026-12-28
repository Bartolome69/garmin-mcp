"""After a restart nobody has to connect again (Nov 25).

Each person's Garmin session lives in SQLite, encrypted with the server key;
the session in memory is only a cache of it. This starts a "server", makes
calls, throws every in-memory session away as a restart (or the 30-minute
idle sweep) does, and checks the next calls carry on from the stored token,
including a token Garmin renewed before the restart.

    python tests/restart_test.py
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

tmp = tempfile.mkdtemp()
os.environ["GARMIN_MCP_DB"] = str(Path(tmp) / "restart-test.sqlite3")
from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ.pop("GARMIN_EMAIL", None)
os.environ.pop("GARMIN_PASSWORD", None)

from garmin_mcp import store  # noqa: E402

store.DB_PATH = Path(os.environ["GARMIN_MCP_DB"])
from garmin_mcp import hosted  # noqa: E402
from garmin_mcp import session as session_mod  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail else ''}")
    if not ok:
        failures.append(name)


# Tokens Garmin accepts. Long enough that encrypted text never holds one by chance ("v1" did, Dec 26).
GOOD = {"garmin-session-1", "garmin-session-2"}
logins: list[str] = []


class Inner:
    def __init__(self, outer):
        self.outer = outer

    def dumps(self):
        return self.outer.token


class FakeGarmin:
    """Resumes only from a token Garmin would accept; never has a password."""

    def __init__(self, **_):
        self.token = None
        self.client = Inner(self)

    def login(self, tokenstore=None):
        logins.append(tokenstore)
        if tokenstore not in GOOD:
            from garminconnect import GarminConnectAuthenticationError
            raise GarminConnectAuthenticationError("401 Unauthorized")
        self.token = tokenstore

    def get_user_profile(self):
        return {"ok": True}

    def renew(self):
        self.token = "garmin-session-2"  # Garmin hands back a new token mid-session
        return {"renewed": True}


session_mod.build_client = lambda **kw: FakeGarmin(**kw)

token = store.save_user("r***@example.com", "garmin-session-1", email_hash="fp-restart")

print("stored at rest")
raw = sqlite3.connect(os.environ["GARMIN_MCP_DB"]).execute(
    "SELECT token_blob FROM users WHERE user_token = ?", (token,)).fetchone()[0]
check("the Garmin session is encrypted in the database", b"garmin-session-1" not in bytes(raw) and store.load_blob(token) == "garmin-session-1")

print("\nbefore the restart")
check("a call works", hosted.session_for(token).run(lambda c: c.get_user_profile()) == {"ok": True})
hosted.session_for(token).run(lambda c: c.renew())
check("a token Garmin renews mid-session is saved at once", store.load_blob(token) == "garmin-session-2", store.load_blob(token))

print("\nthe restart")
hosted._SESSIONS.clear()
hosted._SESSION_USED.clear()
logins.clear()
answer = hosted.session_for(token).run(lambda c: c.get_user_profile())
check("the next call carries on, with no sign-in asked of the person", answer == {"ok": True}, str(answer))
check("resumed from the renewed token in the database", logins == ["garmin-session-2"], str(logins))

print("\nthe 30-minute idle sweep")
hosted.session_for(token)
hosted._SESSION_USED[token] = time.monotonic() - hosted.SESSION_IDLE_S - 5
check("drops the session from memory", hosted.sweep_sessions() >= 1 and token not in hosted._SESSIONS)
logins.clear()
check("and the next call rebuilds it the same way", hosted.session_for(token).run(lambda c: c.get_user_profile())
      == {"ok": True} and logins == ["garmin-session-2"], str(logins))

print("\nofficial API links")
store.save_official_link(token, "garmin-user-1", {"access_token": "acc-secret", "refresh_token": "ref-secret",
                                                  "access_expires_at": time.time() + 3600,
                                                  "refresh_expires_at": time.time() + 86400 * 90}, ["ACTIVITY_EXPORT"])
raw = sqlite3.connect(os.environ["GARMIN_MCP_DB"]).execute(
    "SELECT tokens_enc FROM official_links WHERE user_token = ?", (token,)).fetchone()[0]
check("its tokens are encrypted in the database too", b"acc-secret" not in bytes(raw) and b"ref-secret" not in bytes(raw))
link = store.official_link(token)
check("and read back whole after a restart (nothing about them is held only in memory)",
      link is not None and link.tokens["access_token"] == "acc-secret", json.dumps(link.tokens if link else None)[:80])

print("\na deploy's stop: calls in flight finish, new ones get 503 (Dec 13)")
import signal  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402
import threading  # noqa: E402
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402

from garmin_mcp import drain  # noqa: E402

# A small app served exactly as hosted.main serves the real one (drain.serve), in its own
# process so a real signal can be sent to it. /slow is a tool call that takes 2 s.
SERVER = r"""
import asyncio, os, signal, sys
sys.path.insert(0, sys.argv[1])
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from garmin_mcp import drain

async def slow(request):
    await asyncio.sleep(float(request.query_params.get("s", "2")))
    return PlainTextResponse("done")

async def health(request):
    return PlainTextResponse("ok")

drain.state.flush_hooks.append(lambda: print("FLUSHED", flush=True))

def after_stop(sig, frame):
    print("STOPPED", sig, flush=True)
    raise SystemExit(0)

for sig in (signal.SIGTERM, signal.SIGINT):
    signal.signal(sig, after_stop)
app = Starlette(routes=[Route("/slow", slow, methods=["GET", "POST"]), Route("/health", health)])
drain.serve(app, host="127.0.0.1", port=int(sys.argv[2]), drain_s=float(sys.argv[3]),
            timeout_graceful_shutdown=float(sys.argv[4]), log_level="warning")
"""


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def get(url: str, method: str = "GET", timeout: float = 10) -> tuple[int, str, dict]:
    req = urllib.request.Request(url, method=method, data=b"{}" if method == "POST" else None)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, response.read().decode(), {k.lower(): v for k, v in response.headers.items()}
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode(), {k.lower(): v for k, v in err.headers.items()}
    except Exception as err:  # noqa: BLE001
        return 0, repr(err), {}


def start_server(drain_s: float, close_s: float) -> tuple[subprocess.Popen, str]:
    port = free_port()
    proc = subprocess.Popen([sys.executable, "-c", SERVER, str(Path(__file__).resolve().parent.parent), str(port),
                             str(drain_s), str(close_s)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        if get(base + "/health", timeout=1)[0] == 200:
            break
        time.sleep(0.1)
    return proc, base


proc, base = start_server(drain_s=20, close_s=5)
results: list[tuple[int, str, dict]] = []
calls = [threading.Thread(target=lambda: results.append(get(base + "/slow?s=2", "POST"))) for _ in range(3)]
for t in calls:
    t.start()
time.sleep(0.5)  # all three are in flight
stopped_at = time.monotonic()
proc.send_signal(signal.SIGTERM)
time.sleep(0.3)
during = get(base + "/slow?s=0", "POST", timeout=3)
health_during = get(base + "/health", timeout=3)
for t in calls:
    t.join(15)
try:
    proc.wait(15)
except subprocess.TimeoutExpired:
    proc.kill()
took = time.monotonic() - stopped_at
out = proc.stdout.read() if proc.stdout else ""
check("SIGTERM with 3 calls in flight: all 3 finish with their answer",
      len(results) == 3 and all(r[0] == 200 and r[1] == "done" for r in results), str([r[:2] for r in results]))
check("a new call during the drain gets 503, with Retry-After", during[0] == 503 and during[2].get("retry-after") == "5",
      str(during[:2]))
check("/health answers 503 too, so Fly's check sees it going", health_during[0] == 503, str(health_during[:2]))
check("then held writes are flushed and it stops cleanly", "FLUSHED" in out and "STOPPED" in out and proc.returncode == 0,
      f"rc={proc.returncode} {out[-300:]!r}")
check("as soon as the calls are done, not after the full 20 s", took < 8, f"{took:.1f}s")

# A call that would outlast the drain: the stop goes ahead at the limit rather than waiting.
proc, base = start_server(drain_s=1, close_s=0.5)
long_call: list = []
t = threading.Thread(target=lambda: long_call.append(get(base + "/slow?s=10", "POST", timeout=20)))
t.start()
time.sleep(0.5)
stopped_at = time.monotonic()
proc.send_signal(signal.SIGTERM)
try:
    proc.wait(15)
except subprocess.TimeoutExpired:
    proc.kill()
took = time.monotonic() - stopped_at
t.join(20)
out = proc.stdout.read() if proc.stdout else ""
check("a call longer than the drain doesn't hold the stop past its limit", took < 5 and "FLUSHED" in out,
      f"{took:.1f}s {out[-200:]!r}")
check("the limits fit inside fly.toml's kill_timeout (30 s)", drain.DRAIN_S + drain.CLOSE_S + 2 < 30
      and "kill_timeout = 30" in (Path(__file__).resolve().parent.parent / "fly.toml").read_text())

print("\nthe pieces in the real server")
check("hosted.main serves through the drain", "drain.serve(" in Path(hosted.__file__).read_text())
drain.state.draining = True
try:
    stops: list = []
    hosted._watchdog_forever(probe=lambda: False, sleep=lambda s: None,
                             restart=lambda misses, started: stops.append(misses))
    check("the watchdog stands down while draining (503 isn't a freeze)", stops == [], str(stops))
finally:
    drain.state.draining = False
real_store_flush = getattr(store, "flush_token_uses", None)
flushed: list = []
store.flush_token_uses = lambda: flushed.append(1)
drain.state.flush()
check("the drain flushes pending token first-use writes when the store has them", flushed == [1])
if real_store_flush is None:
    del store.flush_token_uses
else:
    store.flush_token_uses = real_store_flush

print()
if failures:
    print(f"{len(failures)} check(s) failed: {', '.join(failures)}")
    raise SystemExit(1)
print("all checks passed")
