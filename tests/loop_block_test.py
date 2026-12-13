"""The event loop keeps answering while the database is locked (Dec 13).

On 13 Dec the server froze three times with the event loop stuck inside
store._connect() and store.load_oauth_token(): every store call ran on the
loop, opened a fresh connection, made the schema again and could wait 30 s
for a lock the worker held. This checks the fix end to end:

- the ASGI app runs in-process; another connection holds an EXCLUSIVE lock on
  the database for 10 s while 20 /mcp requests with a valid bearer token
  arrive at once, and GET /health answers in under 500 ms throughout;
- a request whose store write can't get the lock is answered 503 with
  Retry-After: 5, not held;
- store._connect() runs no schema script, and opens no new connection, once
  init_db() has run (100 calls);
- an access token is read from SQLite once in its 60 s cache, and revoking it
  makes it unknown at once; one deleted by another process is refused once
  its entry is TOKEN_CACHE_TTL old or the cache is cleared;
- a write that finds the database locked past the web process's wait is
  tried again and lands, with the WAL synced for credentials;
- store calls stuck on their own threads don't delay /health/deep;
- GET /health stays under 500 ms while a worker process reads 5 big FIT
  files that Garmin pushed (the web process only queues them).

    .venv/bin/python tests/loop_block_test.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cryptography.fernet import Fernet  # noqa: E402

PORT = 8937
DB = Path(tempfile.mkdtemp()) / "loop-block-test.sqlite3"
os.environ["GARMIN_MCP_DB"] = str(DB)
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = f"http://127.0.0.1:{PORT}"
# The web process's wait for a lock (store.init_db(web=True)); shorter than the
# 5 s default so the 503 case doesn't make the test slow.
os.environ["GARMIN_MCP_WEB_BUSY_MS"] = "1500"
os.environ["GARMIN_OFFICIAL_CLIENT_ID"] = "client-loop"
os.environ["GARMIN_OFFICIAL_CLIENT_SECRET"] = "loop-secret"
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import store  # noqa: E402

BASE = f"http://127.0.0.1:{PORT}"
LOCK_SECONDS = 10.0
HEALTH_BUDGET_S = 0.5
failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        failures.append(name)


def http(method: str, path: str, body=None, headers=None, timeout=30.0):
    data = json.dumps(body).encode() if body is not None else None
    head = {"content-type": "application/json", **(headers or {})} if body is not None else dict(headers or {})
    req = urllib.request.Request(f"{BASE}{path}", data=data, headers=head, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), dict(e.headers)


PROBE = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
ACCEPT = "application/json, text/event-stream"


def mcp_call(bearer: str) -> tuple[int, dict, float]:
    started = time.monotonic()
    status, _, headers = http("POST", "/mcp", PROBE, {"accept": ACCEPT, "Authorization": f"Bearer {bearer}"})
    return status, headers, time.monotonic() - started


# -- the store on its own ---------------------------------------------------------------------

print("schema once, one connection a thread")
store.init_db(web=True)
check("the web process waits GARMIN_MCP_WEB_BUSY_MS for a lock", store._busy_ms == 1500, str(store._busy_ms))

scripts = [0]
opened = [0]
real_connect = sqlite3.connect


class CountingScripts:
    def executescript(self, *a, **k):  # noqa: D401
        scripts[0] += 1
        return super().executescript(*a, **k)


def counting_connect(*a, **k):
    opened[0] += 1
    k["factory"] = type("Counting", (CountingScripts, k.get("factory", sqlite3.Connection)), {})
    return real_connect(*a, **k)


made_dirs = [0]
real_mkdir = Path.mkdir


def counting_mkdir(self, *a, **k):
    made_dirs[0] += 1
    return real_mkdir(self, *a, **k)


sqlite3.connect = counting_connect
Path.mkdir = counting_mkdir
try:
    store.init_db()
    check("init_db makes the schema", scripts[0] > 20, f"{scripts[0]} scripts")
    scripts[0] = opened[0] = made_dirs[0] = 0
    for _ in range(100):
        with store._connect() as conn:
            conn.execute("SELECT 1").fetchone()
    check("no executescript in 100 _connect() calls after init_db", scripts[0] == 0, f"{scripts[0]} scripts")
    check("one connection for the thread, reused", opened[0] <= 1, f"{opened[0]} opened")
    check("no mkdir either", made_dirs[0] == 0, f"{made_dirs[0]} mkdirs")
    check("the same connection each time", store._connect() is store._connect())
    other: list[object] = []
    t = threading.Thread(target=lambda: other.append(store._connect()))
    t.start()
    t.join()
    check("another thread has its own", other and other[0] is not store._connect())
finally:
    sqlite3.connect = real_connect
    Path.mkdir = real_mkdir
row = store._connect().execute("PRAGMA journal_mode").fetchone()
check("still WAL", row[0].lower() == "wal", str(row))
check("synchronous=NORMAL", store._connect().execute("PRAGMA synchronous").fetchone()[0] == 1)
check("busy_timeout is the web process's", store._connect().execute("PRAGMA busy_timeout").fetchone()[0] == 1500)

print("the token cache")
person = store.save_user("l***@example.com", json.dumps({"di_token": "loop"}),
                         email_hash=store.email_fingerprint("loop@example.com"))
issued = hosted.OAUTH_PROVIDER.issue_for_app(person)
bearer = issued.access_token
before = store.token_reads[0]
first = store.load_oauth_token(bearer, "access")
for _ in range(50):
    again = store.load_oauth_token(bearer, "access")
check("an access token is read from SQLite once in its 60 s", store.token_reads[0] - before == 1,
      f"{store.token_reads[0] - before} reads")
check("and the cached answer is the same", first == again and first and first["subject"] == person)
check("keyed by the token's hash, never the token",
      store.token_hash(bearer) in store._token_cache and bearer not in store._token_cache)
store.flush_token_uses()
with sqlite3.connect(DB) as raw:
    used = raw.execute("SELECT used_at FROM oauth_tokens WHERE token_hash = ?", (store.token_hash(bearer),)).fetchone()
check("its first use is written by the flush, off the request path", used and used[0], str(used))

doomed = hosted.OAUTH_PROVIDER.issue_for_app(person).access_token
store.load_oauth_token(doomed, "access")
store.delete_oauth_token(doomed)
check("revoking makes it unknown at once", store.load_oauth_token(doomed, "access") is None)
doomed = hosted.OAUTH_PROVIDER.issue_for_app(person)
store.load_oauth_token(doomed.access_token, "access")
asyncio.run(hosted.OAUTH_PROVIDER.revoke_token(type("T", (), {"token": doomed.access_token})()))
check("and so does revoking through the OAuth provider", store.load_oauth_token(doomed.access_token, "access") is None)
gone_person = store.save_user("g***@example.com", json.dumps({"di_token": "gone"}),
                              email_hash=store.email_fingerprint("gone@example.com"))
gone = hosted.OAUTH_PROVIDER.issue_for_app(gone_person).access_token
store.load_oauth_token(gone, "access")
store.delete_tokens_for_subject(gone_person)
check("and so does disconnecting everything of one person's", store.load_oauth_token(gone, "access") is None)
TTL = store.TOKEN_CACHE_TTL
store.TOKEN_CACHE_TTL = 0.0
before = store.token_reads[0]
store.load_oauth_token(bearer, "access")
check("past its time it is read again", store.token_reads[0] - before == 1)
store.TOKEN_CACHE_TTL = TTL

# Every place Daash deletes tokens (disconnect, sign-in again, garmin_lapsed,
# account_gone) runs in the web process and drops them from its cache at once.
# A token deleted by another process (an admin command run with fly ssh, a
# second machine) isn't seen by this process's cache: it works here until its
# entry is TOKEN_CACHE_TTL old, or the cache is cleared.
for how in ("ttl", "clear"):
    elsewhere = hosted.OAUTH_PROVIDER.issue_for_app(person).access_token
    store.load_oauth_token(elsewhere, "access")
    with sqlite3.connect(DB) as raw:  # another process's connection
        raw.execute("DELETE FROM oauth_tokens WHERE token_hash = ?", (store.token_hash(elsewhere),))
    if how == "ttl":
        store.TOKEN_CACHE_TTL = 0.0
        try:
            gone_now = store.load_oauth_token(elsewhere, "access") is None
        finally:
            store.TOKEN_CACHE_TTL = TTL
        check("a token another process deleted is refused once its cache entry is TOKEN_CACHE_TTL old", gone_now)
    else:
        store.clear_token_cache()
        check("and at once after clear_token_cache()", store.load_oauth_token(elsewhere, "access") is None)

print("writes that find the database locked")


def hold_for(seconds: float, ready: threading.Event) -> None:
    other = sqlite3.connect(DB, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    ready.set()
    time.sleep(seconds)
    other.execute("COMMIT")
    other.close()


ready = threading.Event()
holder = threading.Thread(target=hold_for, args=(2.5, ready))
holder.start()
ready.wait(5)
started = time.monotonic()
try:
    store.save_oauth_client("locked-client", '{"client_id": "locked-client"}')
    landed = store.load_oauth_client("locked-client") is not None
except sqlite3.OperationalError as exc:
    landed = False
    print("   ", exc)
took = time.monotonic() - started
holder.join()
check("a write that outlasts the web process's 1.5 s wait is tried again and lands",
      landed and took >= 1.4, f"{took:.1f} s")
ready = threading.Event()
holder = threading.Thread(target=hold_for, args=(2.5, ready))
holder.start()
ready.wait(5)
started = time.monotonic()
try:
    store.save_oauth_client.__wrapped__("locked-once", "{}")
    raised = False
except sqlite3.OperationalError:
    raised = True
took = time.monotonic() - started
holder.join()
check("the middleware's own call (__wrapped__) tries once, then gives up", raised and took < 2.4, f"{took:.1f} s")
# A function that commits twice isn't tried again once the first commit is in: that ran
# save_official_user twice and left an account without its link (Dec 13).
calls = [0]


@store._retry_locked
def commits_then_locked() -> None:
    calls[0] += 1
    with store._connect() as conn:
        conn.execute("INSERT OR REPLACE INTO settings (name, value) VALUES ('retry-probe', ?)", (str(calls[0]),))
    raise sqlite3.OperationalError("database is locked")


try:
    commits_then_locked()
except sqlite3.OperationalError:
    pass
check("a function that committed part of its work isn't run again after 'database is locked'", calls[0] == 1,
      f"{calls[0]} runs")
real_link, failed_once = store._link_official, [False]


def link_locked_once(*a, **k):
    if not failed_once[0]:
        failed_once[0] = True
        raise sqlite3.OperationalError("database is locked")
    return real_link(*a, **k)


store._link_official = link_locked_once
try:
    with sqlite3.connect(DB) as raw:
        users_before = raw.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    made = store.save_official_user("garmin-retry-1", {"access_token": "x"}, ["ACTIVITY_EXPORT"])
finally:
    store._link_official = real_link
with sqlite3.connect(DB) as raw:
    users_after = raw.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    links = raw.execute("SELECT user_token, official_only FROM official_links WHERE garmin_user_id = 'garmin-retry-1'"
                        ).fetchall()
check("save_official_user locked half-way is tried again as a whole: one account, one link, official-only",
      failed_once[0] and users_after - users_before == 1 and links == [(made, 1)],
      f"{users_after - users_before} users, links {links}")


async def on_the_loop() -> tuple[bool, float]:
    ready = threading.Event()
    holder = threading.Thread(target=hold_for, args=(4.0, ready))
    holder.start()
    ready.wait(5)
    started = time.monotonic()
    try:
        store.save_oauth_client("on-loop", "{}")  # called on the loop's own thread, as provider code once did
        raised = False
    except sqlite3.OperationalError:
        raised = True
    took = time.monotonic() - started
    await asyncio.get_running_loop().run_in_executor(None, holder.join)
    return raised, took


raised, took = asyncio.run(on_the_loop())
check("a store call made on the event loop's thread waits one busy wait at most, never retried",
      raised and took < 2.4, f"{took:.1f} s")
check("a credential write leaves the connection at synchronous=NORMAL",
      store._connect().execute("PRAGMA synchronous").fetchone()[0] == 1)
seen: list[int] = []
with store._durable_connect() as conn:
    seen.append(conn.execute("PRAGMA synchronous").fetchone()[0])
check("and syncs the WAL on commit (synchronous=FULL) while it writes", seen == [2], str(seen))


# -- the server, with the database locked --------------------------------------------------------

async def main() -> int:
    import uvicorn

    app = hosted.build_app()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="error"))
    serving = asyncio.create_task(server.serve())  # on this loop, so store calls can be put on it too
    for _ in range(200):
        if server.started:
            break
        await asyncio.sleep(0.05)
    check("server started", server.started)

    loop = asyncio.get_running_loop()
    status, _, _ = await loop.run_in_executor(None, mcp_call, bearer)
    check("a valid token reaches /mcp", status not in (401, 404) and status < 500, f"status {status}")

    # A person whose account went: the middleware deletes their tokens, a write.
    orphan_person = store.save_user("o***@example.com", json.dumps({"di_token": "orphan"}),
                                    email_hash=store.email_fingerprint("orphan@example.com"))
    orphan = hosted.OAUTH_PROVIDER.issue_for_app(orphan_person).access_token
    with sqlite3.connect(DB) as raw:
        raw.execute("DELETE FROM users WHERE user_token = ?", (orphan_person,))
    # Fresh tokens, not yet cached, so the requests read SQLite while it's locked.
    fresh = [hosted.OAUTH_PROVIDER.issue_for_app(person).access_token for _ in range(20)]
    hosted._TOUCHED.clear()  # so the requests write last_seen_at, a write the lock holds up

    holding, release = threading.Event(), threading.Event()

    def hold() -> None:
        other = sqlite3.connect(DB, isolation_level=None)
        other.execute("BEGIN EXCLUSIVE")
        holding.set()
        release.wait(LOCK_SECONDS)
        other.execute("COMMIT")
        other.close()

    holder = threading.Thread(target=hold, daemon=True)
    holder.start()
    holding.wait(5)
    lock_from = time.monotonic()

    health: list[tuple[float, int]] = []

    def poll_health() -> None:
        while time.monotonic() - lock_from < LOCK_SECONDS:
            started = time.monotonic()
            try:
                status, _, _ = http("GET", "/health", timeout=5)
            except Exception:  # noqa: BLE001 - a timeout is a failure, recorded as such
                status = 0
            health.append((time.monotonic() - started, status))
            time.sleep(0.05)

    poller = threading.Thread(target=poll_health, daemon=True)
    poller.start()
    calls = [loop.run_in_executor(None, mcp_call, token) for token in fresh]
    calls.append(loop.run_in_executor(None, mcp_call, orphan))
    answers = await asyncio.gather(*calls)
    await loop.run_in_executor(None, poller.join)
    release.set()
    holder.join()

    worst = max((s for s, _ in health), default=99.0)
    check(f"GET /health answers in under {HEALTH_BUDGET_S * 1000:.0f} ms throughout the {LOCK_SECONDS:.0f} s lock",
          len(health) > 20 and worst < HEALTH_BUDGET_S and all(c == 200 for _, c in health),
          f"{len(health)} checks, worst {worst * 1000:.0f} ms")
    mine = answers[:-1]
    check("the 20 /mcp requests are answered, none held for the whole lock",
          all(s < 500 or s == 503 for s, _, _ in mine) and max(t for _, _, t in mine) < LOCK_SECONDS - 1,
          f"statuses {sorted({s for s, _, _ in mine})}, slowest {max(t for _, _, t in mine):.1f} s")
    check("reads go on under the lock: valid tokens are let in",
          sum(1 for s, _, _ in mine if s not in (401, 503) and s < 500) >= 15,
          str([s for s, _, _ in mine]))
    status, headers, took = answers[-1]
    check("a request whose store write can't get the lock is answered 503, Retry-After: 5",
          status == 503 and {k.lower(): v for k, v in headers.items()}.get("retry-after") == "5"
          and took < LOCK_SECONDS - 1, f"status {status}, {took:.1f} s")

    status, _, _ = await loop.run_in_executor(None, mcp_call, bearer)
    check("and once the lock goes, requests are answered as before", status not in (401, 503) and status < 500,
          f"status {status}")

    # Store calls have threads of their own (store.STORE_THREADS), apart from anyio's
    # default 40: more of them stuck than that 40 doesn't hold up /health/deep, whose
    # write probe runs on the default ones.
    stuck = threading.Event()
    blocked = [asyncio.create_task(store.store_async(stuck.wait, 8)) for _ in range(45)]
    await asyncio.sleep(0.3)
    started = time.monotonic()
    def deep() -> int:
        try:
            return http("GET", "/health/deep", timeout=5)[0]
        except Exception:  # noqa: BLE001 - a timeout is the failure being checked for
            return 0

    status = await loop.run_in_executor(None, deep)
    took = time.monotonic() - started
    check("45 store calls stuck on their threads don't delay /health/deep",
          status == 200 and took < HEALTH_BUDGET_S, f"status {status}, {took * 1000:.0f} ms")
    stuck.set()
    await asyncio.gather(*blocked)

    # Dec 13: at 19:11 a thread here was in fitdecode, reading a file Garmin had
    # pushed, and every request slowed with it (threads share one lock). Now the
    # push is only queued here, and the worker process reads the files.
    print("reading Garmin's files in the worker")
    await loop.run_in_executor(None, fit_files_in_worker)

    server.should_exit = True
    await serving
    return 0


# The worker, as its own process: claims the queued pushes and reads each file,
# a big one (official.fetch_file stubbed), in a child process as in production.
WORKER_SCRIPT = r"""
import struct, sys, time, warnings
warnings.simplefilter("ignore")
sys.path.insert(0, sys.argv[1])
from garmin_mcp import jobs, official, official_fit, store, worker

def fit_file(n):
    body = bytes([0x40, 0, 0]) + struct.pack("<HB", 20, 2) + bytes([253, 4, 0x86, 3, 1, 0x02])
    body += b"".join(b"\x00" + struct.pack("<IB", 1_000_000_000 + i, 100 + i % 80) for i in range(n))
    body += bytes([0x41, 0, 0]) + struct.pack("<HB", 18, 1) + bytes([24, 1, 0x02]) + bytes([0x01, 25])
    head = struct.pack("<BBHI4s", 14, 0x20, 2140, len(body), b".FIT")
    return head + b"\0\0" + body + b"\0\0"

big = fit_file(int(sys.argv[2]))
official.fetch_file = lambda token, url: big
official_fit.isolate()
store.init_db(web=False)
done = 0
started = time.monotonic()
while time.monotonic() - started < 120:
    job = jobs.claim(skip={"activities_arrived"})
    if job is None:
        if done and not jobs.pending("official_push"):
            break
        time.sleep(0.1)
        continue
    worker.run_job(job, {})
    done += 1
official_fit.shutdown()
print(done, round(time.monotonic() - started, 1))
"""
FIT_RECORDS = 60_000


def fit_files_in_worker() -> None:
    import subprocess

    from garmin_mcp import official

    person = store.save_user("f***@example.com", json.dumps({"di_token": "fit"}),
                             email_hash=store.email_fingerprint("fit@example.com"))
    store.save_official_link(person, "garmin-loop-1", {"access_token": "a", "refresh_token": "r",
                                                         "expires_in": 86400, "refresh_token_expires_in": 86400 * 90}, [])
    files = [{"userId": "garmin-loop-1", "summaryId": f"{n}-file", "activityId": 900 + n, "fileType": "FIT",
              "startTimeInSeconds": 1_000_000_000 + n, "callbackURL": f"https://apis.garmin.com/wellness-api/rest/activityFile?id={n}"}
             for n in range(5)]
    os.environ["DAASH_WORKER"] = "separate"
    try:
        started = time.monotonic()
        status, _, _ = http("POST", f"/official/push/{official.push_key()}", {"activityFiles": files})
        took = time.monotonic() - started
    finally:
        os.environ.pop("DAASH_WORKER", None)
    check("Garmin's push of 5 files is answered at once", status == 200 and took < HEALTH_BUDGET_S, f"{status} in {took * 1000:.0f} ms")
    deadline = time.monotonic() + 5
    from garmin_mcp import jobs
    while time.monotonic() < deadline and jobs.pending("official_push") < 5:
        time.sleep(0.05)

    reader = subprocess.Popen([sys.executable, "-c", WORKER_SCRIPT, str(ROOT), str(FIT_RECORDS)],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=os.environ.copy())
    health: list[float] = []
    while reader.poll() is None:
        started = time.monotonic()
        status, _, _ = http("GET", "/health", timeout=5)
        health.append(time.monotonic() - started if status == 200 else 99.0)
        time.sleep(0.05)
    out, err = reader.communicate()
    kept = [x for x in store.official_summaries("garmin-loop-1", "activityFit", limit=50)]
    check("the worker read all 5 files", reader.returncode == 0 and len(kept) == 5,
          f"exit {reader.returncode}, {len(kept)} kept, {out.strip()} {err.strip()[-300:]}")
    worst = max(health, default=99.0)
    check(f"GET /health answers in under {HEALTH_BUDGET_S * 1000:.0f} ms while 5 FIT files are read",
          len(health) > 10 and worst < HEALTH_BUDGET_S, f"{len(health)} checks over {out.strip()} (jobs, s), worst {worst * 1000:.0f} ms")


asyncio.run(main())
print()
if failures:
    print(f"{len(failures)} failed: " + "; ".join(failures))
    sys.exit(1)
print("all checks passed")
