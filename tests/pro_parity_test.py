"""One made-up runner (tests/one_runner.py) in each Daash Pro state, asked for through the real routes, as the web app and as a
native app: the server must say the same to both, and the same about the runner on every screen.

- goal confidence (whole, and as the card), Progress, the Coach allowance and the trial are the same to the letter;
- the pro object is the same but for links, portal and plan, which only the web app gets: the native apps sell nothing;
- Today, Plan, Goal confidence, Progress and You all name the same race, day and target, and the same numbers;
- tests/fixtures/pro_parity.json (what depends on the state) and one_runner_screens.json (every other screen, once for each
  amount of history) are what the server sends. The web app's tests draw them: app_pro_parity_test.js, app_pro_pilot_test.js.

    .venv/bin/python tests/pro_parity_test.py           # check
    .venv/bin/python tests/pro_parity_test.py --write   # bring the fixtures up to date (then: WRITE=1 node tests/app_pro_parity_test.js)
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests import pro_test as base  # noqa: E402  (its environment, scripted model, demo Garmin and Stripe helpers)
from garmin_mcp import clock, confidence_switch, hosted, store, support  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402
from tests import one_runner  # noqa: E402

check, WEB, NATIVE, DAY = base.check, base.WEB, base.NATIVE, 86400
FIXTURE = Path(base.ROOT) / "tests" / "fixtures" / "pro_parity.json"
SCREENS = FIXTURE.with_name("one_runner_screens.json")
# What only the web app is told.
WEB_ONLY = {"links", "portal", "plan"}
NOW = int(datetime(2027, 1, 2, 9, tzinfo=timezone.utc).timestamp())
# state: (how much of the runner there is to read, days into the trial or None, what else)
STATES: dict[str, tuple[str, int | None, str | None]] = {
    "free": ("steady", None, None), "trial-1": ("steady", 0, None), "trial-9": ("steady", 9, None), "trial-12": ("steady", 12, None),
    "pro": ("steady", None, "pays"), "after-trial": ("steady", 14, None), "connection-stopped": ("stopped", None, "broken"),
    "no-goal": ("no-goal", None, None), "no-history": ("new", None, None), "short-history": ("short", None, "pays"),
    "long-history": ("long", None, "pays")}


def pin() -> None:
    """The fixture's day is always the same one."""
    class Then(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromtimestamp(NOW, tz)

    class Day(date):
        @classmethod
        def today(cls):
            return datetime.fromtimestamp(NOW, timezone.utc).date()

    time.time = lambda: float(NOW)
    clock.datetime, clock.date = Then, Day


def no_links(value: object) -> object:
    """Answers can carry an address made for the person; what matters here is that there is one."""
    if isinstance(value, str) and "client_reference_id=" in value:
        return value.split("=")[0] + "=abc"
    if isinstance(value, dict):
        return {k: "https://example.test/history" if k == "import_history" and v else no_links(v) for k, v in value.items()}
    return [no_links(v) for v in value] if isinstance(value, list) else value


def differs(a: object, b: object, at: str = ""):
    """Where two answers part, and how."""
    if isinstance(a, dict) and isinstance(b, dict):
        for k in {**a, **b}:
            yield from differs(a.get(k), b.get(k), f"{at}.{k}")
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            yield from differs(x, y, f"{at}[{i}]")
    elif a != b:
        yield at, a, b


def rows_of(value: object):
    """Every object in an answer, however deep."""
    if isinstance(value, dict):
        yield value
    for v in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        yield from rows_of(v)


def one_race(state: str, kind: str, screens: dict, confidence: dict, runner: one_runner.OneRunner) -> None:
    """Every screen is about the same race, or about none."""
    text = {k: json.dumps(v, ensure_ascii=False) for k, v in {**screens, "confidence": confidence}.items()}
    raced = {k for k in ("today", "plan", "you", "progress", "confidence") if one_runner.RACE in text[k]}
    if kind == "no-goal":
        check(f"{state}: no screen names a race", not raced, raced)
    else:
        # With nothing to go on yet, Progress has no goal to draw.
        check(f"{state}: every screen names the one race", raced >= {"today", "plan", "you", "confidence"} and ("progress" in raced or kind == "new"), raced)
        row = next(r for s in screens["you"]["sections"] if s["id"] == "goal_race" for r in s["rows"])
        check(f"{state}: with one day and one target", row["l"] == one_runner.RACE and one_runner.TARGET in row["sub"]
              and (confidence.get("race") or {}).get("date") in (None, runner.race_day.isoformat()), (row, confidence.get("race")))
    nxt, row = screens["today"]["next"], next((r for r in rows_of(screens["plan"]) if r.get("schedule_id") == screens["today"]["next"]["schedule_id"] and r.get("plan_km")), {})
    mine = {x["l"]: x["v"] for x in nxt["stats"]}
    check(f"{state}: Today and Plan give the next session the same distance and time", (not row and kind == "new") or (mine.get("Total"), mine.get("Time")) == (row.get("plan_km"), f"~{row.get('plan_min')}"), (mine, row))
    check(f"{state}: a pace has its unit once", "/km /km" not in text["activities"])
    if kind == "stopped":
        check(f"{state}: nothing is from after the watch stopped", not screens["today"].get("readiness") and "today" not in screens["you"]["watch"]["synced"]
              and not any(r["when"].startswith(("Thu 31", "Fri 1 Jan")) for r in screens["activities"]["runs"]), (screens["today"].get("readiness"), screens["you"]["watch"], screens["activities"]["runs"][:2]))
    others = [n for n in ("London", "Half marathon under", "Spring Half") if any(n in t for t in text.values())]
    check(f"{state}: and no other runner's", not others, others)


def main() -> int:
    pin()
    today = clock.today()
    client = TestClient(hosted.build_app(), base_url="http://localhost")
    os.environ.update(DAASH_PRO="on", CHAT_DAILY_MESSAGE_CAP="30", DAASH_PRO_LINK_MONTHLY="https://buy.stripe.com/test_monthly")
    confidence_switch.on_for = lambda _p: True
    made: dict[str, dict] = {}
    screens: dict[str, dict] = {}
    for state, (history, days, more) in STATES.items():
        os.environ["DAASH_PRO_TRIAL_DAYS"] = "0" if days is None else "14"
        token, pid, who = base.person(f"{state}@parity.example", "official")
        runner = one_runner.at(history, today)
        base.session_mod.build_client = lambda _r=runner, **_: _r
        ref = support.ref_for(pid)

        def get(path: str, headers: dict) -> dict:
            r = client.get(f"/app/api/{path}", headers={**who, **headers, "X-Daash-Ahead": "1"})
            return r.json()

        if days is not None:
            get("pro", WEB)
            with store._connect() as conn:
                conn.execute("UPDATE pro_trials SET trial_started_at = trial_started_at - ?, trial_ends_at = trial_ends_at - ?, confidence_opens = ?, "
                             "started_seen_at = ? WHERE ref = ?", (days * DAY, days * DAY, 5 if days else 0, NOW - days * DAY if days else None, ref))
            if days:
                thread = store.chat_thread(pid)
                ids = [store.chat_add(thread, pid, "user", "done", f"m{i}") for i in range(14)]
                with store._connect() as conn:
                    conn.executemany("UPDATE chat_messages SET created_at = created_at - ? WHERE id = ?", [(2 * DAY, i) for i in ids])
        if more:
            store.save_pro_subscription(ref, plan="monthly", status="active", subscription=f"sub_{state}", customer="cus_x", price=None,
                                        current_period_end=int(time.time()) + 20 * DAY, updated_at=int(time.time()), now=int(time.time()))
        if history != "new":  # they joined as they began running with Daash, not today
            with store._connect() as conn:
                conn.execute("UPDATE users SET created_at = ? WHERE user_token = ?", (NOW - (21 if history == "short" else 60) * DAY, token))
        if more == "broken":
            with store._connect() as conn:
                conn.execute("INSERT INTO broken_connections (user_token, person, since, told_at) VALUES (?, ?, ?, ?)",
                             (token, pid, int(time.time()) - 3 * DAY, int(time.time())))
        web = {"pro": get("pro", WEB)["pro"], "confidence": get("confidence", WEB), "summary": get("confidence?summary=1", WEB),
               "allowance": get("chat", WEB).get("allowance")}
        phone = {"pro": get("pro", NATIVE)["pro"], "confidence": get("v1/confidence", NATIVE), "summary": get("v1/confidence?summary=1", NATIVE),
                 "allowance": get("chat", NATIVE).get("allowance")}
        for name in ("confidence", "summary"):
            for answer in (web[name], phone[name]):
                # Every native answer names where the runs come from, for its own error lines. Nothing on these screens draws it.
                answer.pop("pro", None), answer.pop("sourceName", None)
                check(f"{state}: {name} was answered", "error" not in answer and answer.get("state"), answer)
        check(f"{state}: the native apps get the web's Pro, without what it is sold by", phone["pro"] == {k: v for k, v in web["pro"].items() if k not in WEB_ONLY}
              and WEB_ONLY <= set(web["pro"]), (web["pro"], phone["pro"]))
        check(f"{state}: Pro is the same beside every web screen", all(get(p, WEB).get("pro") == web["pro"] for p in ("today", "you")))
        for name in ("confidence", "summary", "allowance"):
            a, b = no_links(web[name]), no_links(phone[name])
            check(f"{state}: {name} is the same", a == b, list(differs(a, b)))
        made[state] = no_links({**web, "pro": web["pro"]})
        # The first asks only start reading the runs' detail and the older runs.
        for _ in range(100):
            if not get("progress", WEB)["plan"]["progress"].get("reading"):
                break
            time.sleep(0.1)
        a, b = get("progress", WEB), get("v1/progress", NATIVE)
        a.pop("pro", None)  # the state beside each web screen, checked above
        # Free's web answer leaves out what is Pro's; the native app draws no locked rows yet, so it is sent what it was.
        if (a.get("deeper") or {}).get("locked"):
            check(f"{state}: the web's Free Progress goes without what is Pro's", "records" not in a["plan"]["progress"] and "recap" not in a["plan"]["progress"] and a["weeks"] == 8)
            check(f"{state}: and the deeper view is the same", a["deeper"] == b["deeper"])
        else:
            check(f"{state}: Progress is the same", a == b, list(differs(a, b)))
        a = b  # one_runner_screens.json keeps the whole of it, whatever they pay
        drawn = {"progress": a, **{p: get(p, WEB) for p in ("today", "plan", "you", "activities")}, "chat": {k: get("chat", WEB).get(k) for k in ("starters", "intro")},
                 "features": get("features", WEB)}
        drawn["session"] = get(f"session/{drawn['today']['next']['date']}", WEB)
        for answer in drawn.values():
            answer.pop("pro", None)
        drawn["progress"].pop("deeper", None)  # what Pro adds depends on the state: tests/fixtures/progress_deeper.json
        one_race(state, history, drawn, web["confidence"], runner)
        drawn = json.loads(json.dumps(no_links(drawn)).replace(f"{state}@parity.example", "sam@example.test"))
        before = screens.setdefault(history, drawn)
        check(f"{state}: the other screens are the runner's, whatever they pay", before == drawn, list(differs(before, drawn)))
    want = {"free": "free", "trial-1": "trial", "trial-9": "trial", "trial-12": "trial", "pro": "pro", "after-trial": "free", "connection-stopped": "pro",
            "no-goal": "free", "no-history": "free", "short-history": "pro", "long-history": "pro"}
    check("each state is the one it is named for", {k: v["pro"]["status"] for k, v in made.items()} == want)
    kinds = {k: ((v["pro"].get("trial") or {}).get("card") or {}).get("kind") for k, v in made.items()}
    check("and has its own card", {k: v for k, v in kinds.items() if v} == {"trial-1": "started", "trial-12": "ending", "after-trial": "ended"}, kinds)
    check("its own history", [made[k]["confidence"]["state"] for k in ("no-goal", "no-history", "short-history", "long-history")]
          == ["no_goal", "insufficient", "ok", "ok"], [made[k]["confidence"]["state"] for k in made])
    text = json.dumps(made, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    drawn = json.dumps(screens, ensure_ascii=False, sort_keys=True) + "\n"
    if "--write" in sys.argv:
        FIXTURE.write_text(text)
        SCREENS.write_text(drawn)
    check("tests/fixtures/pro_parity.json is what the server sends (else run this with --write)", FIXTURE.exists() and FIXTURE.read_text() == text)
    check("and so is one_runner_screens.json", SCREENS.exists() and SCREENS.read_text() == drawn)
    print(f"\n{len(base.failures)} check(s) failed" if base.failures else "\nall checks passed")
    return 1 if base.failures else 0


if __name__ == "__main__":
    sys.exit(main())
