"""Changing a plan part way through a week, in the app's plan builder (Dec 16).

The builder replaces a plan from next Monday and keeps the rest of this week.
The new plan went on Garmin, but Plan went on showing the old one: its name,
its race months away, its phases and its week numbers, all read from the
workouts the old plan had left this week. A runner who changed their plan on
a Tuesday night read that as the change not having saved.

Also: create_plan stopping to ask (another plan on those weeks) wrote nothing
but was counted as built, and the app said done.

    python tests/plan_replace_test.py
"""

from __future__ import annotations

import copy
import json
import os
import secrets
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("GARMIN_MCP_TOOLS_V2", "all")

import tests.app_test as base  # noqa: E402  (the demo account, its store and the clock set to a Monday)
import time_machine  # noqa: E402

from garmin_mcp import app as app_routes, native, server, session as session_mod, store, training_plan  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

check, failures = base.check, base.failures
PERSON = store.email_fingerprint("replace@example.test")


def _client_auth(email: str) -> dict[str, str]:
    user_token = store.save_user(session_mod.mask_email(email), '{"di_token": "x"}',
                                 email_hash=store.email_fingerprint(email), email=email)
    token = secrets.token_urlsafe(32)
    store.save_oauth_token(token, kind="access", client_id="test", subject=user_token, scopes="",
                           resource=None, expires_at=int(time.time()) + 3600)
    return {"Authorization": f"Bearer {token}"}


def later_start_checks(client, auth, answers, monday) -> None:
    """Dec 25: a picked start. The plan running now carries on until the new one begins."""
    soonest, picked = monday + timedelta(days=7), monday + timedelta(days=21)
    later = {**answers, "start": picked.isoformat()}

    def ask(a, **more):
        return client.post("/app/api/build/plan", headers=auth, content=json.dumps({"answers": a, "replace": True, **more})).json()

    plain, moved = ask(answers), ask(later, preview=True)
    start = plain.get("start") or {}
    check("the builder says when the plan starts: the soonest Monday, until another is picked",
          start.get("date") == soonest.isoformat() and start.get("picked") is False and len(start.get("options") or []) > 5, str(start)[:300])
    check("in words, the weekday once", str(start.get("said")).split()[:2] == ["Mon", str(soonest.day)], str(start.get("said")))
    check("a picked start is said back, with the weeks it leaves",
          (moved.get("start") or {}).get("date") == picked.isoformat() and "12 weeks" in moved["start"].get("note", ""), str(moved.get("start"))[:300])
    check("the preview starts there", (moved["preview"]["weeks"][0]).get("starts") == picked.isoformat())
    check("and fewer of the old plan's sessions go", 0 < (moved.get("replacing") or {}).get("count", 0) < plain["replacing"]["count"],
          f"{moved.get('replacing')} {plain.get('replacing')}")
    dates = lambda: sorted((x["date"], str(x.get("title"))) for x in base.DEMO.scheduled  # noqa: E731
                           if monday.isoformat() <= x["date"] < picked.isoformat() and x.get("itemType") != "event")
    kept = dates()
    status = _send(client, auth, later)
    check("it goes on", status.get("state") == "done" and status.get("replaced_later") and status.get("weeks") == 12, str(status))
    check("its first session is in the picked week", picked.isoformat() <= str(status.get("first_date")) < (picked + timedelta(days=7)).isoformat(),
          str(status.get("first_date")))
    check("everything before the picked start stays", kept and dates() == kept, f"{len(kept)} {len(dates())}")
    built = base.posted("app_plan_built")[-1:]
    check("and how much later it starts is counted", built and built[0]["properties"].get("start_later") == 2, str(built))


def _send(client, auth, answers) -> dict:
    client.post("/app/api/build/send", headers=auth,
                content=json.dumps({"answers": answers, "replace": True, "from": "direct"}))
    status: dict = {}
    for _ in range(200):
        status = client.get("/app/api/build/send", headers=auth).json()
        if status.get("state") != "sending":
            break
        time.sleep(0.1)
    return status


def native_plan_checks(client, auth, answers, monday) -> None:
    """Dec 26: the native app's first-run plan is kept on the server and sent a week at a time. A plan from
    the full builder has to take over from it, not sit beside its unsent weeks."""
    v1 = "/app/api/v1/"
    found = client.post(v1 + "onboarding/import", headers=auth, json={}).json()
    race = (monday + timedelta(weeks=14, days=6)).isoformat()
    made = client.post(v1 + "onboarding/plan", headers=auth, json={
        "answers": found.get("answers"), "basis": found.get("basis"),
        "goal": {"kind": "race", "name": "Spring half", "date": race, "km": 21.0975, "target": None}})
    check("the first-run plan is made and kept", made.status_code == 200, made.text[:200])
    label = store.native_plan(PERSON)["label"]
    starts = monday + timedelta(days=21)

    def kept_weeks() -> list[str]:
        plan = client.get(v1 + "plan", headers=auth).json()
        return [d["date"] for w in plan["weeks"] for d in w["days"] for s in d["sessions"]
                if s["id"].startswith((f"p{label}-", "ob-"))]

    before = kept_weeks()
    check("its unsent weeks are on native Plan", any(d >= starts.isoformat() for d in before), str(before))
    app_routes._SENDS.clear()
    app_routes._BUILD_INPUTS.clear()
    status = _send(client, auth, {**answers, "start": starts.isoformat()})
    check("a plan from the builder starts later", status.get("state") == "done", str(status))
    after = kept_weeks()
    check("the first-run plan keeps the weeks before it, and none from its start",
          after and all(d < starts.isoformat() for d in after), str(after))
    plan = client.get(v1 + "plan", headers=auth).json()
    check("and it no longer leads", (plan.get("summary") or {}).get("name") != made.json()["plan"]["name"], str(plan.get("summary"))[:200])
    held = store.native_plan(PERSON)
    check("once the new plan has begun, the first-run plan is over",
          native._still_running(held, starts - timedelta(days=1)) is held and native._still_running(held, starts) is None)


def cut_short_checks() -> None:
    from datetime import date
    nxt = {"label": "5K", "starts": "2026-12-22"}
    check("a block written to run past the next one's start was cut short, milestones or not",
          server._cut_short(None, nxt, date(2027, 2, 14)))
    check("so was one with a milestone past it", server._cut_short([{"label": "Half", "date": "2027-02-14"}], nxt))
    check("a block that ends before the next begins wasn't",
          not server._cut_short([{"label": "Half", "date": "2026-12-20"}], nxt, date(2026, 12, 20)))
    check("nor one with no block after it", not server._cut_short([{"date": "2027-02-14"}], None, date(2027, 2, 14)))
    check("the planned end is read from the plan line",
          training_plan.plan_end_from_description("Plan HM: Half marathon, 2026-10-20 to 2027-02-14.\nPhase: Base", "HM")
          == date(2027, 2, 14))


def main() -> int:
    cut_short_checks()
    # Tuesday night, the week's Monday already gone: the old plan keeps the rest of this week.
    monday = base._monday
    tuesday = datetime(monday.year, monday.month, monday.day, 23, 6, tzinfo=timezone.utc) + timedelta(days=1)
    traveller = time_machine.travel(tuesday, tick=True)
    traveller.start()
    os.environ["GARMIN_MCP_PREVIEW"] = "on"
    auth = _client_auth("replace@example.test")
    answers = {"avg_km": 20, "longest_km": 10, "level": "regular", "races": [], "open_goal": "faster",
               "open_distance": "5k", "days": 3, "out": [], "long_day": 6, "amount": "build",
               "injury": "none", "style": "balanced"}
    try:
        with TestClient(base.hosted.build_app(), base_url="http://localhost") as client:
            before = client.get("/app/api/plan", headers=auth).json().get("block") or {}
            check("before: Plan shows the old plan, a half, counting down to its race",
                  str(before.get("name")) == "Your 12-week half" and "race" in str(before.get("dates")), str(before))
            kept = copy.deepcopy(base.DEMO.scheduled)
            later_start_checks(client, auth, answers, monday)
            base.DEMO.scheduled[:] = kept
            app_routes._SENDS.clear()
            app_routes._BUILD_INPUTS.clear()
            swap = client.get("/app/api/build?replace=1", headers=auth).json()
            check("on a Tuesday, the change starts next Monday", swap.get("starts") == (monday + timedelta(days=7)).isoformat(),
                  str(swap.get("starts")))
            status = _send(client, auth, answers)
            check("the new plan goes on", status.get("state") == "done" and status.get("replaced"), str(status))
            plan = client.get("/app/api/plan", headers=auth).json()
            block = plan.get("block") or {}
            check("Plan names the new plan, not the one it replaced", block.get("name") == "Your 5K block", str(block.get("name")))
            check("and no longer counts down to the old plan's race",
                  "race" not in str(block.get("dates")) and "race day" not in str(block.get("title")),
                  f"{block.get('title')} {block.get('dates')}")
            check("its weeks start with the new plan's first Monday",
                  (block.get("bars") or [{}])[0].get("starts") == swap.get("starts"), str((block.get("bars") or [{}])[0]))
            check("next week is the new plan's week 1",
                  str((plan.get("next_week") or {}).get("title", "")).startswith("Week 1"), str((plan.get("next_week") or {}).get("title")))
            this_week = [s.get("name") for d in (plan.get("week") or {}).get("days") or [] for s in d.get("sessions") or []]
            check("and this week still has the old plan's sessions", bool(this_week), str(this_week))

            # create_plan asking instead of writing is not a plan built.
            real = server.create_plan

            async def asks(**_kwargs):
                return {"label": "5K", "created": None, "needs_answer": True, "question": "Another plan is on those weeks."}

            server.create_plan = asks
            try:
                status = _send(client, auth, answers)
            finally:
                server.create_plan = real
            check("a plan create_plan only asked about is an error, not done",
                  status.get("state") == "error" and status.get("said") == "ANOTHER PLAN IS ON THOSE WEEKS", str(status))
            built = base.posted("app_plan_built")[-1:]
            check("and is counted as not built",
                  built and built[0]["properties"].get("ok") is False
                  and built[0]["properties"].get("reason") == "needs answer", str(built))
            native_plan_checks(client, auth, answers, monday)
    finally:
        traveller.stop()
        os.environ.pop("GARMIN_MCP_PREVIEW", None)
        app_routes._SENDS.clear()
    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
