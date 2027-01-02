"""One made-up runner in each Daash Pro state, asked for by the web app and by the native app: the server must say the same to both.

Each state is asked for through the real routes. What has to hold:
- goal confidence (whole, and as the card), Progress, the Coach allowance and the trial are the same to the letter;
- the pro object is the same but for links, portal and plan, which only the web app gets: the native apps sell nothing;
- tests/fixtures/pro_parity.json is what the server sends. Both apps' tests draw it (tests/app_pro_parity_test.js, which also
  writes down the words it drew, and mobile/src/features/pro/parity.test.tsx, which has to draw the same words).

    .venv/bin/python tests/pro_parity_test.py           # check
    .venv/bin/python tests/pro_parity_test.py --write   # bring the fixture up to date (then: WRITE=1 node tests/app_pro_parity_test.js)
    .venv/bin/python tests/pro_parity_test.py --screens out.json   # every screen's answer, on today's date, for screenshots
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
from tests.confidence_personas import install  # noqa: E402

check, WEB, NATIVE, DAY = base.check, base.WEB, base.NATIVE, 86400
FIXTURE = Path(base.ROOT) / "tests" / "fixtures" / "pro_parity.json"
SCREENS = sys.argv[sys.argv.index("--screens") + 1] if "--screens" in sys.argv else None
# What only the web app is told.
WEB_ONLY = {"links", "portal", "plan"}
NOW = int(datetime(2026, 12, 28, 9, tzinfo=timezone.utc).timestamp())
LONG = "marathon-330"
# state: (the runner's history, days into the trial or None, what else)
STATES: dict[str, tuple[str, int | None, str | None]] = {
    "free": (LONG, None, None), "trial-1": (LONG, 0, None), "trial-9": (LONG, 9, None), "trial-12": (LONG, 12, None),
    "pro": (LONG, None, "pays"), "after-trial": (LONG, 14, None), "connection-stopped": (LONG, None, "broken"),
    "no-goal": ("no-goal", None, None), "no-history": ("sparse", None, None), "short-history": ("official-two-weeks", None, "pays"),
    "long-history": ("marathon-sub3", None, "pays")}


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


def main() -> int:
    if not SCREENS:
        pin()
    today = clock.today()
    client = TestClient(hosted.build_app(), base_url="http://localhost")
    os.environ.update(DAASH_PRO="on", CHAT_DAILY_MESSAGE_CAP="30", DAASH_PRO_LINK_MONTHLY="https://buy.stripe.com/test_monthly")
    confidence_switch.on_for = lambda _p: True
    made: dict[str, dict] = {}
    for state, (history, days, more) in STATES.items():
        os.environ["DAASH_PRO_TRIAL_DAYS"] = "0" if days is None else "14"
        token, pid, who = base.person(f"{state}@parity.example", "official")
        install(history, pid, today)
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
        get("progress", WEB)  # the first ask only starts reading the runs' detail
        time.sleep(0.5)
        if SCREENS:
            made[state] = {"web": {**web, **{p: get(p, WEB) for p in ("today", "plan", "you", "progress", "chat", "features")}},
                           "native": {p: get(p, NATIVE) for p in ("pro", "v1/confidence", "v1/confidence?summary=1", "v1/today", "v1/plan", "v1/progress",
                                                                  "v1/connections", "features", "chat", "v1/runs", "v1/runs?sport=all")}}
        else:
            a, b = get("progress", WEB), get("v1/progress", NATIVE)
            a.pop("pro", None)      # the web's state beside each screen, checked above: native asks for its own
            check(f"{state}: Progress is the same", a == b, list(differs(a, b)))
    want = {"free": "free", "trial-1": "trial", "trial-9": "trial", "trial-12": "trial", "pro": "pro", "after-trial": "free", "connection-stopped": "pro",
            "no-goal": "free", "no-history": "free", "short-history": "pro", "long-history": "pro"}
    if SCREENS:
        Path(SCREENS).write_text(json.dumps(made, ensure_ascii=False))
        return 1 if base.failures else 0
    check("each state is the one it is named for", {k: v["pro"]["status"] for k, v in made.items()} == want)
    kinds = {k: ((v["pro"].get("trial") or {}).get("card") or {}).get("kind") for k, v in made.items()}
    check("and has its own card", {k: v for k, v in kinds.items() if v} == {"trial-1": "started", "trial-12": "ending", "after-trial": "ended"}, kinds)
    check("its own history", [made[k]["confidence"]["state"] for k in ("no-goal", "no-history", "short-history", "long-history")]
          == ["no_goal", "insufficient", "ok", "ok"], [made[k]["confidence"]["state"] for k in made])
    text = json.dumps(made, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if "--write" in sys.argv:
        FIXTURE.write_text(text)
    check("tests/fixtures/pro_parity.json is what the server sends (else run this with --write)", FIXTURE.exists() and FIXTURE.read_text() == text)
    print(f"\n{len(base.failures)} check(s) failed" if base.failures else "\nall checks passed")
    return 1 if base.failures else 0


if __name__ == "__main__":
    sys.exit(main())
