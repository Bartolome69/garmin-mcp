"""Which events go out one by one and which as an hourly count (event_budget.py, Jan 1).

    python tests/event_budget_test.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

tmp = tempfile.mkdtemp()
os.environ["GARMIN_MCP_DB"] = str(Path(tmp) / "event-budget-test.sqlite3")
os.environ.pop("GARMIN_MCP_EVENTS", None)
from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()

from garmin_mcp import store  # noqa: E402

store.DB_PATH = Path(os.environ["GARMIN_MCP_DB"])
from garmin_mcp import analytics, drain, event_budget, hosted, hooks, worker  # noqa: E402

failures: list[str] = []
sent: list[tuple[str, str | None, dict]] = []
analytics.KEY = "phc_test"
analytics.capture = lambda event, subject=None, properties=None, **_: sent.append((event, subject, properties or {}))
analytics.capture_now = lambda event, subject=None, properties=None: sent.append((event, subject, properties or {}))
analytics.capture_many = lambda subject, events: sent.extend((e, subject, p) for e, p, _ in events)


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail else ''}")
    if not ok:
        failures.append(name)


def named(event: str) -> list[dict]:
    return [p for e, _, p in sent if e == event]


def counted(of: str) -> int:
    return sum(p["n"] for p in named("hourly_count") if p["of"] == of)


print("tool calls")
user_token = store.save_user("b***@example.com", "{}", email_hash="fp-budget", email="budget@example.com")
store.claim_news(user_token, hosted.NEWS_VERSION)
store.claim_tip(user_token)
token = hooks.use(hosted._after_tool_for(user_token, store.get_user(user_token), False, "Claude"))
try:
    for _ in range(5):
        hooks.after_tool("get_activities", {"activities": []}, 0.4)
    used, called = named("tool_used"), named("tool_called")
    check("five quick reads of one tool are one tool_used and no tool_called", len(used) == 1 and not called, str(sent)[:300])
    check("tool_used says what tool_called would have: client, route, surface and how long",
          used[0].get("client") == "Claude" and used[0].get("login_route") == "password" and used[0].get("surface")
          and used[0].get("ok") is True and used[0].get("seconds") == 0.4, str(used))
    check("all five are still in the hour's timings", len(hosted._TIMINGS.get("get_activities", [])) == 5)
    hooks.after_tool("get_activities", {"error": "No runs."}, 0.4)
    hooks.after_tool("get_activities", {"activities": []}, 12.0)
    hooks.after_tool("update_workout", {"ok": 1}, 0.4)
    hooks.after_tool("update_workout", {"ok": 1}, 0.4)
    check("a failed read, a slow read and every change are each a tool_called",
          [(p["tool"], p["ok"]) for p in named("tool_called")]
          == [("get_activities", False), ("get_activities", True), ("update_workout", True), ("update_workout", True)],
          str(named("tool_called")))
finally:
    hooks.reset(token)
check("every tool that changes something is one of the changes",
      {"create_plan", "create_workout", "move_workouts", "set_race_target", "join_crew"} <= hosted.CHANGES
      and "get_plan" not in hosted.CHANGES)

print("\nconnecting")
sent.clear()
headers = {b"user-agent": b"python-httpx/0.27"}


def step(path: str, status: int, method: str = "GET") -> None:
    hosted.ConnectSteps._note({"type": "http", "path": path, "method": method, "query_string": b"", "headers": []},
                              headers, False, status)


for _ in range(3):
    step("/token", 200, "POST")
step("/mcp", 401, "POST")
check("token refreshes that worked aren't events of their own", not named("connect_step"), str(sent))
step("/token", 400, "POST")
step("/register", 201, "POST")
step("/authorize", 302)
check("a refused token, a registration and /authorize still are",
      [p["step"] for p in named("connect_step")] == ["token", "register", "authorize"], str(named("connect_step")))

print("\nthe hour's counts")
event_budget.count("connect_step", now=time.time() + 3600, step="token", status=200, client="grok")
check("they go once the hour is over, with how many there were",
      counted("connect_step") == 4 and any(p.get("step") == "token" and p["n"] == 3 and p["client"] == "python-httpx"
                                           for p in named("hourly_count")), str(named("hourly_count")))
check("naming no one", all(s is None for e, s, _ in sent if e == "hourly_count"))
check("a made-up program is counted as other", hosted._known_client("evil-bot-123") == "other")
sent.clear()
check("a stop sends what's left", event_budget.flush in drain.state.flush_hooks)
drain.state.flush()
check("once", counted("connect_step") == 1 and not event_budget._counts, str(sent))

print("\na looping chat")
check("the first held call of an hour is told, the rest aren't",
      [event_budget.first_this_hour("tool_loop_blocked", "p", "get_plan", now=t) for t in (0, 60, 3000, 3700)]
      == [True, False, False, True])
check("another tool is its own", event_budget.first_this_hour("tool_loop_blocked", "p", "get_sleep_data", now=60))

print("\nthe worker's heartbeat")
beats, guarded, waits = [], [], iter([False] * 10 + [True])
real = worker.heartbeat_once, worker.guard_check, worker._stop, worker._rss
worker.heartbeat_once = lambda: beats.append(1) or {"rss_mb": 1}
worker.guard_check = lambda rss: guarded.append(rss)
worker._rss = lambda: 1
worker._stop = type("Stop", (), {"wait": staticmethod(lambda _s: next(waits))})()
worker._heartbeat_forever()
worker.heartbeat_once, worker.guard_check, worker._stop, worker._rss = real
check("ten minutes: two events, and memory checked every minute", (len(beats), len(guarded)) == (2, 10), f"{beats} {guarded}")

print("\nGARMIN_MCP_EVENTS=full")
os.environ["GARMIN_MCP_EVENTS"] = "full"
sent.clear()
step("/token", 200, "POST")
check("puts every one back", len(named("connect_step")) == 1 and event_budget.one_by_one("get_plan", True, 0.1, hosted.CHANGES)
      and event_budget.first_this_hour("tool_loop_blocked", "p", "get_plan", now=60))

print(f"\n{len(failures)} failed" if failures else "\nall passed")
sys.exit(1 if failures else 0)
