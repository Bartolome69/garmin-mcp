"""The web process's start-up waits out a locked database (Dec 16).

On 16 Dec a deploy booted the new image nine times: eight died about a minute
in with "database is locked" before the port opened, and everyone was cut off
for 8.5 minutes. Here another process holds the database's write lock while
the web process starts.

    python tests/startup_wait_test.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

tmp = tempfile.mkdtemp()
os.environ["GARMIN_MCP_DB"] = str(Path(tmp) / "db.sqlite3")
os.environ.setdefault("GARMIN_MCP_SECRET", "7mz0sX3cO1t8vM3mQq0d4eXo2D0v2bq8m1Y3d0vC7nE=")
os.environ["DAASH_WEB_READY"] = str(Path(tmp) / "web-ready")

from garmin_mcp import analytics, hosted, store  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail else ''}")
    if not ok:
        failures.append(name)


HOLD = """
import sqlite3, sys, time
c = sqlite3.connect(sys.argv[1], isolation_level=None)
c.execute("BEGIN EXCLUSIVE")
print("holding", flush=True)
time.sleep(float(sys.argv[2]))
c.execute("COMMIT")
"""


def hold_lock(seconds: float) -> subprocess.Popen:
    proc = subprocess.Popen([sys.executable, "-c", HOLD, os.environ["GARMIN_MCP_DB"], str(seconds)],
                            stdout=subprocess.PIPE, text=True)
    assert proc.stdout is not None and proc.stdout.readline().strip() == "holding"
    return proc


store.init_db()  # the file exists, as on the volume
store.BUSY_WAIT = 1  # each try waits 1 s for the lock, not 30, to keep this quick
sent: list[tuple[str, dict]] = []
analytics.capture_now = lambda event, subject=None, props=None: sent.append((event, props or {}))

print("a lock held past one try's wait")
holder = hold_lock(4)
began = time.monotonic()
try:
    hosted.startup_step("tables", lambda: store.init_db(web=True), wait_s=30, pause_s=0.2)
    ok, err = True, ""
except Exception as exc:  # noqa: BLE001
    ok, err = False, repr(exc)
spent = time.monotonic() - began
holder.wait()
check("start-up waits it out instead of exiting", ok, err)
check("...for about as long as the lock was held", 2.5 < spent < 12, f"{spent:.1f} s")
check("nothing reported as failed", not sent, str(sent))

print("\na lock held past the start-up limit")
holder = hold_lock(6)
began = time.monotonic()
try:
    hosted.startup_step("tables", lambda: store.init_db(web=True), wait_s=2, pause_s=0.2)
    raised = None
except Exception as exc:  # noqa: BLE001
    raised = exc
spent = time.monotonic() - began
holder.wait()
check("gives up once the limit has passed, with the database's own error",
      raised is not None and "locked" in str(raised), repr(raised))
check("...not long after the limit", spent < 6, f"{spent:.1f} s")
check("says which step in PostHog (server_start_failed)",
      len(sent) == 1 and sent[0][0] == "server_start_failed" and sent[0][1].get("step") == "tables"
      and sent[0][1].get("locked") is True and sent[0][1].get("tries", 0) >= 2, str(sent))

print("\nother failures are not retried")
sent.clear()
calls = []


def boom() -> None:
    calls.append(1)
    raise ValueError("not a lock")


try:
    hosted.startup_step("key check", boom, wait_s=30)
    raised = None
except ValueError as exc:
    raised = exc
check("an error that isn't a lock fails at once", raised is not None and calls == [1], str(calls))
check("...and is reported", sent and sent[0][1].get("step") == "key check" and sent[0][1].get("locked") is False,
      str(sent))

sent.clear()
try:
    hosted.startup_step("key check", lambda: (_ for _ in ()).throw(SystemExit("wrong key")), wait_s=30)
    raised = None
except SystemExit as exc:
    raised = exc
check("the wrong-key refusal still stops the server, and is reported",
      raised is not None and sent and sent[0][1].get("error") == "SystemExit", str(sent))

print()
if failures:
    print(f"{len(failures)} check(s) failed: {', '.join(failures)}")
    raise SystemExit(1)
print("all checks passed")
