"""A renewed Garmin sign-in is saved without holding up the person's screens (Dec 26).

    python tests/token_save_test.py

The save used to run under the session's lock: with the database locked it was
tried for 15 s, and every screen the person had open waited behind it.
"""

from __future__ import annotations

import contextvars
import os
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

from cryptography.fernet import Fernet

DB = Path(tempfile.mkdtemp()) / "token.sqlite3"
os.environ.update(GARMIN_MCP_DB=str(DB), GARMIN_MCP_SECRET=Fernet.generate_key().decode())
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from garmin_mcp import analytics, session as session_mod, store, timing  # noqa: E402
from garmin_mcp.session import GarminSession  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail else ''}")
    if not ok:
        failures.append(name)


class Inner:
    token = "first"

    def dumps(self) -> str:
        return self.token


class Client:
    def __init__(self, **_):
        self.client = Inner()

    def login(self, tokenstore=None):
        self.client.token = tokenstore

    def get_x(self):
        return "x"


def settled() -> None:
    session_mod._saver.submit(int).result()


session_mod.build_client = lambda **kw: Client(**kw)
sent: list[tuple[str, dict]] = []
analytics.capture = lambda event, who, props=None, **_: sent.append((event, props or {}))
store.init_db()
store._busy_ms = 1000
user = store.save_user("r***@example.com", "first", email_hash="h", email="runner@example.com")
runner = GarminSession(tokenstore=lambda: store.load_blob(user), on_refresh=lambda b: store.update_blob(user, b),
                       owner=user, save_wait=0.3)

print("a renewal, with the database free")
runner.run(lambda c: c.get_x())
runner._client.client.token = "second"
runner.run(lambda c: c.get_x())
check("is saved by the time the call answers", store.load_blob(user) == "second", str(store.load_blob(user)))

print("\na renewal, with the database locked")
took: list[tuple[float, dict]] = []


def screen() -> None:
    timed, began = timing.start(), time.monotonic()
    runner.run(lambda c: c.get_x())
    seconds = time.monotonic() - began
    took.append((seconds, timing.figures(timed, max(seconds, timing.SLOW))))


runner._client.client.token = "third"
busy = sqlite3.connect(DB, check_same_thread=False)
busy.execute("BEGIN IMMEDIATE")
threads = [threading.Thread(target=lambda: contextvars.Context().run(screen)) for _ in range(4)]
for t in threads:
    t.start()
for t in threads:
    t.join()
check("no screen waits for it", max(s for s, _ in took) < 0.9, str([round(s, 2) for s, _ in took]))
check("one waits a moment, the others not at all", sum(1 for _, f in took if f["save_s"] >= 0.2) == 1,
      str([f["save_s"] for _, f in took]))
time.sleep(0.8)
busy.rollback()
settled()
check("it is saved once the database is free", store.load_blob(user) == "third", str(store.load_blob(user)))
slow = [p for e, p in sent if e == "garmin_token_save_slow"]
check("a slow save is counted, seconds and outcome only",
      len(slow) == 1 and slow[0]["saved"] is True and set(slow[0]) == {"seconds", "saved", "$process_person_profile"}, str(slow))

print("\na save that fails")
real, tries = runner._on_refresh, []


def fails(blob: str) -> None:
    tries.append(blob)
    raise sqlite3.OperationalError("database is locked")


runner._on_refresh = fails
runner._client.client.token = "fourth"
check("doesn't fail the call", runner.run(lambda c: c.get_x()) == "x" and tries == ["fourth"], str(tries))
runner._on_refresh = real
runner.run(lambda c: c.get_x())
settled()
check("and the next call saves it", store.load_blob(user) == "fourth", str(store.load_blob(user)))

print("\na session thrown away after its call (keep-alive)")
saved: list[str] = []
once = GarminSession(tokenstore="old", on_refresh=lambda b: (time.sleep(0.6), saved.append(b)), owner="idle")
once.run(lambda c: c.get_x())
check("waits for its save", saved == ["old"], str(saved))

print()
if failures:
    print(f"{len(failures)} check(s) failed: {', '.join(failures)}")
    raise SystemExit(1)
print("all checks passed")
