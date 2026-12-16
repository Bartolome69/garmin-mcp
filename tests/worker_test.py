"""Background jobs in their own process: jobs.py, worker.py, supervise.py.

    python tests/worker_test.py
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

tmp = tempfile.mkdtemp()
os.environ["GARMIN_MCP_DB"] = str(Path(tmp) / "worker-test.sqlite3")
from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()

from garmin_mcp import store  # noqa: E402

store.DB_PATH = Path(os.environ["GARMIN_MCP_DB"])
from garmin_mcp import jobs, worker  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail else ''}")
    if not ok:
        failures.append(name)


def rows(sql: str, *args):
    return jobs._conn().execute(sql, args).fetchall()


def wipe() -> None:
    jobs._conn().execute("DELETE FROM jobs")


print("the jobs table")
wipe()
now = time.time()
check("a job goes in", jobs.enqueue("email", {"to": "x"}, run_at=now))
check("one pending per dedupe key: a second is refused",
      jobs.enqueue("notify", dedupe="notify") and not jobs.enqueue("notify", dedupe="notify"))
later = jobs.enqueue("later", run_at=now + 3600)
first = jobs.claim(now + 1)
check("the earliest due job is claimed, payload and all", first is not None and first.type == "email"
      and first.payload == {"to": "x"} and first.attempts == 1, str(first))
check("and marked running", rows("SELECT status FROM jobs WHERE id = ?", first.id) == [("running",)])
check("a job not yet due waits", all(j.type != "later" for j in filter(None, [jobs.claim(now + 1), jobs.claim(now + 1)])))
wipe()
jobs.enqueue("a", run_at=now)
jobs.enqueue("b", run_at=now)
got = jobs.claim(now, skip={"a"})
check("a type already running is skipped, the next one is taken", got is not None and got.type == "b", str(got))

print("\nfailures and retries")
wipe()
jobs.enqueue("flaky", run_at=now)
job = jobs.claim(now)
status = jobs.finish(job, False, "Garmin fell over", now=now)
run_at, err = rows("SELECT run_at, last_error FROM jobs WHERE id = ?", job.id)[0]
check("a failure goes back in the queue, later", status == "queued" and run_at == int(now) + jobs.RETRY_BASE_S
      and err == "Garmin fell over", f"{status} {run_at - int(now)} {err}")
for n in range(2, jobs.MAX_ATTEMPTS + 1):
    job = jobs.claim(run_at + 1)
    status = jobs.finish(job, False, "again", now=run_at)
    run_at = rows("SELECT run_at FROM jobs WHERE id = ?", job.id)[0][0]
check(f"after {jobs.MAX_ATTEMPTS} attempts it's failed for good", status == "failed" and job.attempts == jobs.MAX_ATTEMPTS,
      f"{status} {job.attempts}")

print("\na worker that stopped mid-job")
wipe()
jobs.enqueue("weekly_email", run_at=now, dedupe="weekly_email")
jobs.claim(now)
check("its job is running", rows("SELECT status FROM jobs")[0][0] == "running")
check("the next worker puts it back in the queue (every job is safe to run twice)",
      jobs.requeue_stale() == 1 and rows("SELECT status FROM jobs")[0][0] == "queued")

print("\nrecurring jobs")
wipe()
calls: list[str] = []
every = {
    "notify": (180, lambda p: calls.append("notify"), 0),
    "signin_check": (3600, lambda p: calls.append("signin") or {"next_in": 900, "payload": {"rechecking": True}}, 600),
    "boom": (60, lambda p: (_ for _ in ()).throw(RuntimeError("down")), 0),
}
check("each is queued once at start", worker.schedule(every, now) == 3)
check("and a restart doesn't double them", worker.schedule(every, now) == 0
      and rows("SELECT COUNT(*) FROM jobs")[0][0] == 3)
check("a first run can wait (the test sign-in, 10 minutes after a deploy)",
      rows("SELECT run_at FROM jobs WHERE type = 'signin_check'")[0][0] == int(now) + 600)
job = jobs.claim(now + 1, skip={"boom"})
worker.run_job(job, every)
nxt = rows("SELECT run_at, status FROM jobs WHERE type = 'notify' ORDER BY id DESC LIMIT 1")[0]
check("a finished job queues its next run at its interval", calls == ["notify"] and nxt[1] == "queued"
      and 170 <= nxt[0] - time.time() <= 181, str(nxt))
job = jobs.claim(now + 601, skip={"boom", "notify"})
worker.run_job(job, every)
nxt = rows("SELECT run_at, payload FROM jobs WHERE type = 'signin_check' AND status = 'queued'")[0]
check("or when it says, carrying what it needs to remember", 890 <= nxt[0] - time.time() <= 901
      and json.loads(nxt[1]) == {"rechecking": True}, str(nxt))
job = jobs.claim(now + 1, skip={"notify", "signin_check"})
status = worker.run_job(job, every)
pending = rows("SELECT COUNT(*) FROM jobs WHERE type = 'boom' AND status = 'queued'")[0][0]
check("a failing job is retried, not doubled by its schedule", status == "queued" and pending == 1, f"{status} {pending}")

print("\nGarmin's push, handed to the worker")
from garmin_mcp import hosted  # noqa: E402

wipe()
hosted._enqueue_activities_arrived("garmin-1", [{"summaryId": "a1"}])
job = jobs.claim()
seen: list = []
real = hosted.activities_arrived_job
hosted.activities_arrived_job = lambda g, a: seen.append((g, a))
try:
    worker.run_job(job, {})
    worker.run_job(job, {})  # a second run, as after a restart mid-job
finally:
    hosted.activities_arrived_job = real
check("the web process only queues it; the worker runs it", seen and seen[0] == ("garmin-1", [{"summaryId": "a1"}]),
      str(seen))
check("running it twice is harmless here: the email and the phone check record what they sent",
      len(seen) == 2)

print("\nthe backfill gives way to people")
note = Path(tmp) / "load.json"
note.write_text(json.dumps({"queue": 3, "busy": 16, "workers": 16, "at": time.time()}))
check("people waiting on Garmin: busy", worker.web_busy(note))
note.write_text(json.dumps({"queue": 0, "busy": 2, "workers": 16, "at": time.time()}))
check("a quiet pool: not busy", not worker.web_busy(note))
note.write_text(json.dumps({"queue": 9, "busy": 16, "workers": 16, "at": time.time() - 120}))
check("an old note says nothing", not worker.web_busy(note))
check("no note at all: not busy", not worker.web_busy(Path(tmp) / "missing.json"))
real_busy = worker.web_busy
worker.web_busy = lambda *_a, **_k: True
try:
    asked = worker._backfill(None)
finally:
    worker.web_busy = real_busy
check("while busy, the backfill doesn't ask Garmin and tries again in 30 s", asked == {"next_in": 30}, str(asked))

print("\na slow tidy-up at start")
from garmin_mcp import analytics, backfill, hosted, official, official_data  # noqa: E402

wipe()
release, seen_while_tidying, sent = threading.Event(), {}, []
old = (official.configured, official_data.tidy, backfill.ENABLED, worker.recurring, analytics.capture, hosted.WEEKLY_EMAIL)
official.configured = lambda: True
backfill.ENABLED = False
hosted.WEEKLY_EMAIL = False
worker.recurring = lambda: {}
analytics.capture = lambda event, who, props=None, **_k: sent.append((event, props))


def slow_tidy() -> int:
    seen_while_tidying["started"] = True
    release.wait(10)
    return 0


def watch() -> None:
    deadline = time.time() + 8
    while time.time() < deadline and not (seen_while_tidying.get("started") and worker._last_dispatch_ok[0]):
        time.sleep(0.05)
    seen_while_tidying["dispatching"] = bool(worker._last_dispatch_ok[0]) and not release.is_set()
    release.set()
    time.sleep(0.3)
    worker._stop.set()


official_data.tidy = slow_tidy
worker._last_dispatch_ok[0] = 0.0
worker._stop.clear()
threading.Thread(target=watch, daemon=True).start()
worker.main()
official.configured, official_data.tidy, backfill.ENABLED, worker.recurring, analytics.capture, hosted.WEEKLY_EMAIL = old
worker._stop.clear()
check("the worker takes jobs while the tidy-up is still going", seen_while_tidying.get("started") is True
      and seen_while_tidying.get("dispatching") is True, str(seen_while_tidying))
tidied = [p for e, p in sent if e == "official_tidy"]
check("and says how long the tidy-up took, with no one's data", len(tidied) == 1 and tidied[0]["ok"] is True
      and set(tidied[0]) <= {"ok", "dropped", "seen", "rewritten", "batches", "seconds", "$process_person_profile"}, str(tidied))

print("\nthe web process with a worker beside it")
started: list[str] = []
saved = (hosted._start_background_threads, hosted.refuse_wrong_key)
hosted._start_background_threads = lambda: started.append("threads")
hosted.refuse_wrong_key = lambda: None
fake_uvicorn = type(sys)("uvicorn")
fake_uvicorn.run = lambda *a, **k: started.append("serving")


class FakeServer:  # hosted.main serves through drain.serve, a uvicorn.Server underneath (Dec 13)
    def __init__(self, config):
        self.config, self._captured_signals = config, []

    def run(self):
        started.append("serving")


fake_uvicorn.Config = lambda app, **k: (app, k)
fake_uvicorn.Server = FakeServer
sys.modules["uvicorn"] = fake_uvicorn
os.environ["GARMIN_MCP_WATCHDOG"] = "off"
try:
    os.environ["DAASH_WORKER"] = "separate"
    hosted.main()
    check("runs no background jobs of its own, only answers requests", started == ["serving"], str(started))
    started.clear()
    os.environ.pop("DAASH_WORKER")
    hosted.main()
    check("without one (GARMIN_MCP_WORKER=inline), the jobs run on its threads as before",
          started == ["threads", "serving"], str(started))
finally:
    hosted._start_background_threads, hosted.refuse_wrong_key = saved

print("\nthe supervisor")
fake = Path(tmp) / "fakes"
(fake / "fakepkg").mkdir(parents=True)
(fake / "fakepkg" / "__init__.py").write_text("")
log = Path(tmp) / "events"
(fake / "fakepkg" / "web.py").write_text(textwrap.dedent(f"""
    import os, signal, sys, time
    open({str(log)!r}, "a").write(f"web {{os.environ.get('DAASH_WORKER')}}\\n")
    signal.signal(signal.SIGTERM, lambda *a: (open({str(log)!r}, "a").write("web got TERM\\n"), sys.exit(0)))
    end = float(os.environ.get("WEB_ENDS_AFTER", "60"))
    ready = os.environ.get("WEB_READY_AFTER")  # like hosted.main: WEB_READY once start-up is done
    if ready is not None:
        time.sleep(float(ready))
        open({str(log)!r}, "a").write("web ready\\n")
        open(os.environ["DAASH_WEB_READY"], "w").write("1")
        end -= float(ready)
    time.sleep(end)
    sys.exit(70)
"""))
(fake / "fakepkg" / "crashy.py").write_text(textwrap.dedent(f"""
    open({str(log)!r}, "a").write("worker started\\n")
    raise SystemExit(1)
"""))
(fake / "fakepkg" / "calm.py").write_text(textwrap.dedent(f"""
    import signal, sys, time
    signal.signal(signal.SIGTERM, lambda *a: (open({str(log)!r}, "a").write("worker got TERM\\n"), sys.exit(0)))
    time.sleep(60)
"""))
runner = textwrap.dedent(f"""
    import sys
    sys.path[:0] = [{str(fake)!r}, {str(ROOT)!r}]
    from garmin_mcp import supervise
    supervise.WORKER_BACKOFF = (0.2,)
    sys.exit(supervise.main(sys.argv[1], sys.argv[2], poll=0.05))
""")
ready_file = Path(tmp) / "web-ready"
env = {**os.environ, "WEB_ENDS_AFTER": "1.5", "WEB_READY_AFTER": "0", "PYTHONPATH": f"{fake}:{ROOT}",
       "DAASH_WEB_READY": str(ready_file), "DAASH_WORKER_START_WAIT_S": "30"}
log.write_text("")
done = subprocess.run([sys.executable, "-c", runner, "fakepkg.web", "fakepkg.crashy"], env=env, timeout=30)
events = log.read_text().splitlines()
check("both run with DAASH_WORKER=separate", "web separate" in events, str(events))
check("a worker that dies is started again, the web process untouched",
      events.count("worker started") >= 3 and events.count("web separate") == 1, str(events))
check("when the web process ends, the supervisor ends with its code (the watchdog's 70)", done.returncode == 70,
      str(done.returncode))

log.write_text("")
env["WEB_ENDS_AFTER"] = "60"
proc = subprocess.Popen([sys.executable, "-c", runner, "fakepkg.web", "fakepkg.calm"], env=env)
time.sleep(1.5)
proc.send_signal(signal.SIGTERM)
code = proc.wait(timeout=30)
events = log.read_text().splitlines()
check("a deploy's SIGTERM reaches both, and everything stops", "web got TERM" in events and "worker got TERM" in events
      and code == 0, f"{events} {code}")

# Dec 16: the worker's start-up no longer races the web process's for the database.
ready_file.write_text("stale")  # left by an earlier run: must not count
(fake / "fakepkg" / "calm.py").write_text((fake / "fakepkg" / "calm.py").read_text().replace(
    "import signal, sys, time", f"import signal, sys, time\nopen({str(log)!r}, 'a').write('worker started\\n')"))
log.write_text("")
env.update(WEB_ENDS_AFTER="3", WEB_READY_AFTER="1")
subprocess.run([sys.executable, "-c", runner, "fakepkg.web", "fakepkg.calm"], env=env, timeout=30)
events = log.read_text().splitlines()
check("...and then straight away", events[:3] == ["web separate", "web ready", "worker started"], str(events))

log.write_text("")
env.pop("WEB_READY_AFTER")
env.update(WEB_ENDS_AFTER="3", DAASH_WORKER_START_WAIT_S="1")
subprocess.run([sys.executable, "-c", runner, "fakepkg.web", "fakepkg.calm"], env=env, timeout=30)
events = log.read_text().splitlines()
check("a web process that never says ready still gets its worker, after DAASH_WORKER_START_WAIT_S",
      "worker started" in events and "web ready" not in events, str(events))

log.write_text("")
env.update(WEB_ENDS_AFTER="0.5", DAASH_WORKER_START_WAIT_S="30")
started_at = time.monotonic()
done = subprocess.run([sys.executable, "-c", runner, "fakepkg.web", "fakepkg.calm"], env=env, timeout=30)
events = log.read_text().splitlines()
check("a web process that dies in start-up ends the supervisor at once, no worker to stop",
      done.returncode == 70 and "worker started" not in events and time.monotonic() - started_at < 5,
      f"{done.returncode} {events}")

print()
if failures:
    print(f"{len(failures)} check(s) failed: {', '.join(failures)}")
    raise SystemExit(1)
print("all checks passed")
