"""Freeze diagnostics (stackwatch.py, Dec 13): what server_frozen, cpu_hot and
loop_lag_ms_1m carry, and that none of it can carry arguments, values or
anything long.

    python tests/stackwatch_test.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

tmp = tempfile.mkdtemp()
os.environ["GARMIN_MCP_DB"] = str(Path(tmp) / "stackwatch-test.sqlite3")
from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()

from garmin_mcp import store  # noqa: E402

store.DB_PATH = Path(os.environ["GARMIN_MCP_DB"])
from garmin_mcp import analytics, hosted, stackwatch  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail else ''}")
    if not ok:
        failures.append(name)


SECRET = "runner@example.com hunter2 my knee hurts"


# A thread parked inside a function whose arguments and locals hold a secret,
# and whose name is long and full of odd characters.
def deep(n: int, secret: str, ready: threading.Event, stop: threading.Event) -> None:
    if n:
        return deep(n - 1, secret, ready, stop)
    note = secret * 50  # noqa: F841 - a local that must never be read
    ready.set()
    stop.wait()


def a_function_with_a_very_long_name_that_goes_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on(ready, stop):  # noqa: E501
    ready.set()
    stop.wait()


stop = threading.Event()
ready = threading.Event()
threading.Thread(target=deep, args=(10, SECRET, ready, stop), name=f"user {SECRET} <script>" + "x" * 400,
                 daemon=True).start()
ready.wait(5)
ready2 = threading.Event()
threading.Thread(target=a_function_with_a_very_long_name_that_goes_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on_and_on,  # noqa: E501
                 args=(ready2, stop), name="long-frame", daemon=True).start()
ready2.wait(5)
# Ten threads waiting in the same place: one group, not ten.
same = [threading.Thread(target=stop.wait, name=f"gate-{i}", daemon=True) for i in range(10)]
for t in same:
    t.start()
time.sleep(0.1)

print("server_frozen's stacks")
stacks = stackwatch.summary()
text = json.dumps(stacks, ensure_ascii=False)
check("a list of thread groups with names, a count and frames", stacks and all(
    set(g) == {"threads", "n", "frames"} for g in stacks), text[:200])
check("no argument, local or thread-name secret anywhere in it",
      "example.com" not in text and "hunter2" not in text and "knee" not in text and "<script>" not in text, text[:300])
check("every thread name and frame is at most 200 characters",
      all(len(x) <= stackwatch.FIELD_MAX for g in stacks for x in g["threads"] + g["frames"]))
check("at most 3 frames per thread", all(len(g["frames"]) <= 3 for g in stacks))
deep_group = [g for g in stacks if any(f.endswith(" in deep") for f in g["frames"])]
check("the innermost frames come first, as file:line in function",
      bool(deep_group) and deep_group[0]["frames"][0].startswith("python3")
      and "threading.py:" in deep_group[0]["frames"][0]
      and all(f.startswith("tests/stackwatch_test.py:") for f in deep_group[0]["frames"][1:]), str(deep_group[:1]))
check("a run of waiting frames in threading.py counts as one, so the caller shows",
      deep_group and sum("threading.py" in f for f in deep_group[0]["frames"]) == 1)
check("a thread whose name isn't a code-given name goes as '?'", deep_group and deep_group[0]["threads"] == ["?"])
check("a frame names only the last two parts of the path",
      all(f.count("/") <= 1 for g in stacks for f in g["frames"]), str([g["frames"] for g in stacks][:3]))
long_frame = [f for g in stacks for f in g["frames"] if "a_function_with" in f]
check("an over-long frame is cut to 200 with an ellipsis",
      bool(long_frame) and len(long_frame[0]) == 200 and long_frame[0].endswith("…"), str(long_frame[:1]))
waiting = [g for g in stacks if g["n"] >= 10]
check("threads with the same stack are one group, most common first, with at most 5 names",
      bool(waiting) and stacks[0] is waiting[0] and len(waiting[0]["threads"]) == 5, str(stacks[0]))
check("code-given names go as they are", stackwatch.thread_name("AnyIO worker thread") == "AnyIO worker thread"
      and stackwatch.thread_name("ThreadPoolExecutor-0_3") == "ThreadPoolExecutor-0_3")
check("a name with an @, < or quote goes as '?'", all(stackwatch.thread_name(n) == "?" for n in (
    "a@b.com", "x<y", 'say "hi"', "line\nbreak")))
check("an over-long code-like name is cut to 200", len(stackwatch.thread_name("t" * 500)) == 200)
check("the whole summary is under 8,000 characters of JSON", len(text) <= stackwatch.SUMMARY_MAX, str(len(text)))
small = stackwatch.summary(limit=300)
check("and a tighter cap drops whole groups to fit", len(json.dumps(small, ensure_ascii=False)) <= 300
      and len(small) < len(stacks), str(len(small)))
many = {i: sys._getframe() for i in range(500)}
check("hundreds of threads still fit the cap", len(json.dumps(stackwatch.summary(many, {}))) <= stackwatch.SUMMARY_MAX)
check("a thread with no name is '?'", stackwatch.thread_name(None) == "?" and stackwatch.thread_name("<>") == "?")

print("\nthe watchdog sends them in server_frozen")
sent: list[tuple] = []
real = (analytics.capture_now, hosted.os._exit, hosted.support_mail.send_alert)
analytics.capture_now = lambda event, subject=None, props=None: sent.append((event, subject, props))
hosted.support_mail.send_alert = lambda *a, **k: True


class Exited(Exception):
    pass


def fake_exit(code):
    raise Exited(code)


hosted.os._exit = fake_exit
try:
    hosted._restart_frozen(4, time.time() - 600)
except Exited:
    pass
finally:
    analytics.capture_now, hosted.os._exit, hosted.support_mail.send_alert = real
frozen = [s for s in sent if s[0] == "server_frozen"]
props = frozen[0][2] if frozen else {}
check("server_frozen carries stacks and loop_stalled_s beside the memory figures",
      bool(frozen) and isinstance(props.get("stacks"), list) and props["stacks"]
      and "loop_stalled_s" in props and "rss_mb" in props, str(props)[:300])
check("and no secret", SECRET.split()[0] not in json.dumps(props) and "hunter2" not in json.dumps(props))

print("\ncpu_hot: when")
hot = stackwatch.CpuHot()
check("one hot minute isn't enough", hot.should_sample(80, 0) is False)
check("the second hot minute in a row samples", hot.should_sample(70, 60) is True)
check("not again within 10 minutes", hot.should_sample(90, 120) is False and hot.should_sample(90, 599) is False)
check("again 10 minutes after the last one, still hot", hot.should_sample(90, 660) is True)
hot = stackwatch.CpuHot()
check("a cool minute in between starts the count again",
      [hot.should_sample(c, t) for c, t in ((70, 0), (40, 60), (70, 120), (70, 180))] == [False, False, False, True])
check("no reading (first minute) is not hot", stackwatch.CpuHot().should_sample(None, 0) is False)
check("exactly 60 counts", (lambda h: (h.should_sample(60, 0), h.should_sample(60, 60)))(stackwatch.CpuHot()) == (False, True))

print("\ncpu_hot: what")
spin_stop = [False]


def spin(secret: str) -> None:
    x = 0
    while not spin_stop[0]:
        x += len(secret)


threading.Thread(target=spin, args=(SECRET,), name="spinner", daemon=True).start()
polls: list[float] = []
found = stackwatch.sample(polls=20, over=0.4, skip={threading.get_ident()},
                          sleep=lambda s: (polls.append(s), time.sleep(s)))
spin_stop[0] = True
check("20 polls, spaced evenly over the window", found["polls"] == 20 and len(polls) == 19
      and abs(sum(polls) - 0.4 * 19 / 20) < 1e-9, str(polls[:3]))
check("the busy thread is first, seen in most polls",
      found["top"] and found["top"][0]["thread"] == "spinner" and found["top"][0]["count"] >= 15, str(found["top"][:2]))
check("at most 5 entries", len(found["top"]) <= 5)
check("waiting threads are counted as idle, not listed",
      found["idle_samples"] >= 20 * 10 and not any(e["thread"].startswith("gate-") for e in found["top"]),
      str([e["thread"] for e in found["top"]]))
check("the sampler's own thread is left out",
      not any("sample" in f and "stackwatch" in f for e in found["top"] for f in e["frames"]))
blob = json.dumps(found, ensure_ascii=False)
check("no secret and every string capped at 200", "hunter2" not in blob and "example.com" not in blob
      and all(len(x) <= 200 for e in found["top"] for x in [e["thread"], *e["frames"]]))
check("under 8,000 characters of JSON", len(blob) <= stackwatch.SUMMARY_MAX + 200, str(len(blob)))

captured: list[tuple] = []
real_capture = analytics.capture
analytics.capture = lambda event, subject=None, props=None, **_: captured.append((event, subject, props))
try:
    out = hosted.cpu_hot_once(72.5, sample=lambda **k: {"polls": k["polls"], "idle_samples": 0, "busy_samples": 1,
                                                        "top": [{"thread": "t", "count": 1, "frames": ["a.py:1 in f"]}]})
finally:
    analytics.capture = real_capture
check("sent as cpu_hot from daash-server, with the minute's CPU and no person profile",
      captured and captured[0][0] == "cpu_hot" and captured[0][1] == "daash-server"
      and captured[0][2]["cpu_pct_1m"] == 72.5 and captured[0][2]["polls"] == 20
      and captured[0][2]["$process_person_profile"] is False, str(captured))

print("\nevent-loop lag")
now = [100.0]
lag = stackwatch.LoopLag(clock=lambda: now[0])
check("nothing before the ticker starts", lag.take() is None)
lag.tick(0.0)
now[0] += 1.0
lag.tick(0.004)
now[0] += 1.3
lag.tick(0.3)
now[0] += 1.0
lag.tick(0.0)
check("the worst drift in the minute, in ms", lag.take() == 300)
check("and the next minute starts from zero", lag.take() == 0)
now[0] += 6.0
check("a loop stuck right now counts as late already", lag.take() == 5000 and round(lag.stalled_s(), 3) == 5.0)


async def run_ticker() -> int | None:
    real_lag = stackwatch.LoopLag()
    real_lag.INTERVAL = 0.05
    real_lag.start()
    await asyncio.sleep(0.12)
    time.sleep(0.3)  # block the loop
    await asyncio.sleep(0.12)
    real_lag.start()  # a second start does nothing
    return real_lag.take()


late = asyncio.run(run_ticker())
check("a real loop blocked for 300 ms shows about 250 ms late", late is not None and 200 <= late <= 400, str(late))

os.environ["GARMIN_MCP_VERSION"] = "sha-1"
stackwatch.LOOP_LAG.tick(0.05)
beat_sent: list[tuple] = []
analytics.capture = lambda event, subject=None, props=None, **_: beat_sent.append((event, props))
try:
    beat = hosted.heartbeat_once({})
finally:
    analytics.capture = real_capture
check("server_heartbeat carries loop_lag_ms_1m", beat.get("loop_lag_ms_1m") == 50, str(beat.get("loop_lag_ms_1m")))

print("\nthe app starts the ticker")
started: list[bool] = []
real_start = stackwatch.LOOP_LAG.start
stackwatch.LOOP_LAG.start = lambda: started.append(True)
try:
    app = hosted.build_app()

    async def lifespan() -> None:
        msgs = iter([{"type": "lifespan.startup"}])

        async def receive():
            try:
                return next(msgs)
            except StopIteration:
                await asyncio.sleep(3600)

        async def send(_m):
            raise asyncio.CancelledError

        try:
            await asyncio.wait_for(app({"type": "lifespan", "asgi": {"version": "3.0"}}, receive, send), 2)
        except (asyncio.CancelledError, asyncio.TimeoutError, Exception):  # noqa: BLE001
            pass

    asyncio.run(lifespan())
finally:
    stackwatch.LOOP_LAG.start = real_start
check("with the server's first message (the lifespan startup)", bool(started))

stop.set()
print()
if failures:
    print(f"{len(failures)} check(s) failed: {', '.join(failures)}")
    raise SystemExit(1)
print("all checks passed")
