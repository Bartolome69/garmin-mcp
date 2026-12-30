"""The first look at Today of a day: what it reads from Garmin (Dec 22).

It took 5-11 s: a session forgotten overnight read the calendar's dozen months
and every workout of the plan again. They are saved between visits now, and the
rest is read side by side. Checked here on the real server with the demo
runner, for the web app and the native one: how many reads, that the answer is
the same as with nothing saved, and that Daash still notices changes.

    python tests/today_first_load_test.py
"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DB = str(Path(tempfile.mkdtemp()) / "today.sqlite3")
from cryptography.fernet import Fernet  # noqa: E402

os.environ.update(GARMIN_MCP_DB=DB, GARMIN_MCP_SECRET=Fernet.generate_key().decode(), GARMIN_MCP_OAUTH="1",
                  GARMIN_MCP_BASE_URL="http://localhost")
os.environ.pop("GARMIN_MCP_POSTHOG_KEY", None)

from garmin_mcp import gate as gate_mod, session as session_mod  # noqa: E402
from tests import fake_garmin  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

DEMO = DemoGarmin()
# Garmin's lists come newest first.
DEMO.demo_activities = dict(sorted(DEMO.demo_activities.items(), key=lambda kv: kv[1]["startTimeLocal"], reverse=True))
fake_garmin._FakeHttp.dumps = lambda self: '{"di_token": "demo"}'
READS: list[tuple] = []
OWNERS_REQUESTS: list[int] = []
_lock = threading.Lock()


def _counted(name, method):
    def read(*args, **kwargs):
        with _lock:
            READS.append((name, *args))
        with gate_mod.gate._cond:
            OWNERS_REQUESTS.append(max([len(r) for r in gate_mod.gate._in_flight.values()] or [0]))
        time.sleep(0.01)
        return method(*args, **kwargs)
    return read


for _name in dir(DEMO):
    if _name.startswith("get_") and callable(getattr(DEMO, _name)):
        setattr(DEMO, _name, _counted(_name, getattr(DEMO, _name)))
session_mod.build_client = lambda **_: DEMO

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import clock, garmin_cache, native, server, store, training_plan  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail and not ok else ''}")
    if not ok:
        failures.append(name)


USER = store.save_user("d***@example.com", '{"di_token": "demo"}', email_hash=store.email_fingerprint("d@example.com"),
                       email="d@example.com")
store.save_oauth_token("tok", kind="access", client_id="test", subject=USER, scopes="", resource=None,
                       expires_at=int(time.time()) + 86400)
WEB, NATIVE = "/app/api/today", "/app/api/v1/today"


def settle() -> None:
    session_mod._refresher.submit(lambda: None).result()
    garmin_cache.settle()


def overnight() -> None:
    """The session is gone, and everything stored is 23 hours older."""
    settle()
    hosted._drop_session(USER)
    native._READINESS.clear()
    native._SYNCED.clear()
    with sqlite3.connect(DB) as conn:
        conn.execute("UPDATE garmin_cache SET fetched_at = fetched_at - 82800, expires_at = expires_at - 82800")


def count(name: str) -> int:
    return sum(1 for r in READS if r[0] == name)


def main() -> None:
    with TestClient(hosted.build_app(), base_url="http://localhost") as client:
        def look(path: str, fresh: bool = False) -> dict:
            settle()
            READS.clear()
            OWNERS_REQUESTS.clear()
            headers = {"Authorization": "Bearer tok", **({"X-Daash-Fresh": "1"} if fresh else {})}
            answer = client.get(path, headers=headers)
            check(f"{path} answers", answer.status_code == 200 and "error" not in answer.json(), answer.text[:200])
            return answer.json()

        print("the web app")
        cold = look(WEB)
        cold_months, cold_workouts = count("get_scheduled_workouts"), count("get_workout_by_id")
        check("with nothing saved, the whole calendar and the plan's workouts are read",
              cold_months > 10 and cold_workouts > 20, f"{cold_months} {cold_workouts}")
        look(WEB)  # the rest of a long plan's workouts (PLAN_LOOKUPS a look)
        overnight()
        # Held back, so what is counted is what the screen waited for.
        later: list[tuple] = []
        refresh_later = session_mod.GarminSession.refresh_later
        session_mod.GarminSession.refresh_later = lambda self, *args: later.append((self, args))
        morning = look(WEB)
        session_mod.GarminSession.refresh_later = refresh_later
        check("the next morning Today says the same", morning == cold)
        check("and reads this month and the next only", count("get_scheduled_workouts") == 2, str(READS))
        check("and the workouts it opens on, not the plan's", 1 <= count("get_workout_by_id") <= 4, str(READS))
        check("the far months and the weeks around are left to read behind it",
              len({args[0] for _, args in later if args[0][0] == "calendar"}) == cold_months - 2
              and any(args[0][0] == "workout" for _, args in later), str(len(later)))
        check("the screen counts as one of the person's requests", max(OWNERS_REQUESTS) == 1, str(max(OWNERS_REQUESTS)))
        check("the load focus, which Today doesn't show, isn't read", not count("get_training_four_week_load_balance"))

        print("\nchanges still show")
        now = clock.today()
        entry = next(i for i in DEMO.scheduled
                     if (int(i["date"][:4]) - now.year) * 12 + int(i["date"][5:7]) - now.month not in (0, 1))
        far = entry["date"]
        look(WEB)
        settle()
        later.clear()
        session_mod.GarminSession.refresh_later = lambda self, *args: later.append((self, args))
        look(WEB, fresh=True)
        week = {i["workoutId"] for i in DEMO.scheduled if i.get("workoutId")
                and now.isoformat() <= i["date"][:10] <= date.fromordinal(training_plan.monday_of(now).toordinal() + 6).isoformat()}
        read = {r[1] for r in READS if r[0] == "get_workout_by_id"}
        # The week on screen can start in last month (Jan 1 to 3, 2027): that month is waited for too.
        monday = training_plan.monday_of(now)
        near = {(d.year, d.month) for d in (monday, now, date(now.year + now.month // 12, now.month % 12 + 1, 1))}
        check("a pull waits for the months of this week and the next month, not the whole calendar",
              {r[1:3] for r in READS if r[0] == "get_scheduled_workouts"} == near
              and count("get_scheduled_workouts") == len(near), str(READS))
        check("and for what's left of this week's workouts, not the plan's", week <= read and len(read) <= len(week) + 4,
              f"{week} {read}")
        check("and for the activities", count("get_activities_by_date") >= 1)
        check("every other month and workout is left to read behind it",
              len({args[0] for _, args in later if args[0][0] == "calendar"}) == cold_months - len(near)
              and len({args[0] for _, args in later if args[0][0] == "workout"}) > 20, str(len(later)))
        later.clear()
        look(f"/app/api/plan?week={far[:10]}", fresh=True)
        check("Plan pulled on a far week reads that week's month now",
              ("get_scheduled_workouts", int(far[:4]), int(far[5:7])) in READS and count("get_scheduled_workouts") <= 4, str(READS))
        check("and the screen counts as one of the person's requests", max(OWNERS_REQUESTS) == 1, str(max(OWNERS_REQUESTS)))
        session_mod.GarminSession.refresh_later = refresh_later
        READS.clear()
        look(WEB, fresh=True)
        settle()
        check("and behind the answer they are read", count("get_scheduled_workouts") == cold_months and count("get_workout_by_id") > 20,
              f"{count('get_scheduled_workouts')} {count('get_workout_by_id')}")
        settle()
        overnight()
        seen: dict = {}
        real = server.training_plan.calendar_items

        def items(months):
            found = real(months)
            seen["titles"] = {i.get("title") for i in found}
            return found

        server.training_plan.calendar_items = items
        title = entry["title"]
        entry["title"] = "Renamed in the Garmin app"
        look(WEB)
        behind = "Renamed in the Garmin app" in seen["titles"]
        look(WEB)
        current = "Renamed in the Garmin app" in seen["titles"]
        entry["title"] = title
        server.training_plan.calendar_items = real
        check("an edit made in the Garmin app to a far month shows by the look after", not behind and current,
              f"{far} {behind} {current}")
        entry["title"] = "Renamed again"
        server.training_plan.calendar_items = items
        look(WEB, fresh=True)
        look(WEB)
        check("and a pull, however soon after, brings it to the look after too", "Renamed again" in seen["titles"])
        soon = next((i for i in DEMO.scheduled if i["date"][:10] >= now.isoformat()), None)
        name, soon["title"] = soon["title"], "Renamed this week"
        look(WEB, fresh=True)
        check("an edit to what's next shows on the pull itself", "Renamed this week" in seen["titles"])
        entry["title"], soon["title"] = title, name
        server.training_plan.calendar_items = real
        look(WEB, fresh=True)

        print("\nthe native app")
        look(WEB, fresh=True)
        look(NATIVE, fresh=True)
        whole = look(NATIVE)  # with the rest of the plan's workouts read
        overnight()
        morning = look(NATIVE)
        check("the next morning Today says the same", morning == whole,
              str({k: (whole.get(k), morning.get(k)) for k in {*whole, *morning} if whole.get(k) != morning.get(k)}))
        check("and leaves out get_fitness's ten reads: only the race predictions",
              not count("get_endurance_score") and count("get_race_predictions") <= 1, str(READS))

        print("\nthe activity lists")
        today = clock.today()
        token = session_mod.use_session(hosted.session_for(USER))
        try:
            import anyio

            for since in (training_plan.monday_of(today), date.fromordinal(today.toordinal() - 84)):
                pieces = anyio.run(server._activities_from, since, today)
                whole = [a for a in DEMO.demo_activities.values() if since.isoformat() <= a["startTimeLocal"][:10] <= today.isoformat()]
                ids = [a["activityId"] for a in pieces]
                check(f"in pieces since {since}: every activity once, newest first",
                      sorted(ids) == sorted(a["activityId"] for a in whole)
                      and [a["startTimeLocal"] for a in pieces] == sorted((a["startTimeLocal"] for a in pieces), reverse=True))
        finally:
            session_mod.reset_session(token)


if __name__ == "__main__":
    main()
    settle()
    print(f"\n{len(failures)} failed" if failures else "\nAll passed")
    sys.exit(1 if failures else 0)
