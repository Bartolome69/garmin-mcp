"""The next block is its own block when its workouts have their own plan code (Dec 30).

A marathon block that followed a six-week bridge block was joined onto it: its first week read
"Week 7 · Bridge", and its weeks went on counting from the old block. Now it is week 1 of its own
block, in its own phase, in the web app, the native app, the Coach and the chat card's phases.

    python tests/plan_blocks_test.py
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tests.plan_replace_test as swap  # noqa: E402  (the demo account: a half, then a marathon block after it)
from garmin_mcp import app as app_mod, chat_pilot, coach_review, native, training_plan  # noqa: E402
from garmin_mcp.domain import plan_frame  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

base, check, failures = swap.base, swap.check, swap.failures

START, TODAY = date(2027, 1, 4), date(2027, 2, 2)       # a Monday, and the Tuesday of the bridge block's week 5
NEXT, RACE = date(2027, 2, 15), date(2027, 5, 9)        # week 1 of the marathon block, and its race, 12 weeks in


def calendar(*, code: str = "MAR", phases: bool = True, starts: date = NEXT) -> list[dict]:
    """Six weeks of a bridge block, then the workouts after it under `code`."""
    items, n = [], 0
    for first, weeks, tag in ((START, 6, "BR"), (starts, 12, code)):
        for w in range(weeks):
            for d in (1, 3, 6):
                n += 1
                phase = "Bridge" if tag == "BR" and w < 6 and first == START else ("Base" if w < 5 else "Build") if phases else None
                items.append({"id": n, "workoutId": n, "date": (first + timedelta(weeks=w, days=d)).isoformat(),
                              "title": f"Easy 10k · {tag}", "sportTypeKey": "running", "_phase": phase})
    return items


def answer(items: list[dict], *, maps: bool = False, milestones: bool = True) -> dict:
    """get_plan's calendar answer for them, as the server puts it together."""
    out = training_plan.summarise_calendar(
        items, [], TODAY, weekly_km=True, planned_metres={i["workoutId"]: 10000.0 for i in items},
        phases={i["workoutId"]: i["_phase"] for i in items if i["_phase"]})
    context = training_plan.plan_context(training_plan.plans_in(items), items, TODAY)
    following = context.pop("upcoming", None)
    context.pop("running")
    out["current_plan"] = {**context, "name": "Bridge block"}
    if following:
        out["upcoming_plan"] = {**following, "name": "Marathon block"}
        if milestones:
            out["upcoming_plan"]["milestones"] = [{"label": "Spring Marathon", "date": RACE.isoformat(), "tier": "goal", "target": "3:10"}]
    if maps:
        out["phase_map"] = {"starts": START.isoformat(), "phases": [{"label": "Bridge", "from_week": 1, "to_week": 6}]}
        if following:
            out["upcoming_plan"]["phase_map"] = {"starts": NEXT.isoformat(), "phases": [
                {"label": "Base", "from_week": 1, "to_week": 5}, {"label": "Build", "from_week": 6, "to_week": 11},
                {"label": "Taper", "from_week": 12, "to_week": 12}]}
    return out


def frame_checks() -> None:
    last_bridge = NEXT - timedelta(weeks=1)
    for how, kw in (("phases on the workouts", {}), ("each block's own phase line", {"maps": True})):
        plan = answer(calendar(), **kw)
        season = plan_frame.season_of(plan)
        frame = plan_frame.from_garmin(plan, season)
        check(f"{how}: the block running now is its own six weeks",
              (season["total"], season["last"], frame.total, frame.current(TODAY)) == (6, NEXT - timedelta(days=1), 6, 5),
              f"{season['total']} {season['last']}")
        check(f"{how}: the next block's first week is week 1 in its own phase, not 'Week 7 · Bridge'",
              frame.title_of(last_bridge) == "Week 6 of 6 · Bridge" and frame.title_of(NEXT) == "Week 1 of 12 · Base",
              f"{frame.title_of(last_bridge)} / {frame.title_of(NEXT)}")
        check(f"{how}: its race week is its last, and its phases are its own",
              frame.title_of(RACE) == "Week 12 of 12 · Race week" and frame.following.race_date == RACE
              and [p.name for p in frame.following.phases] == ["Base", "Build", "Taper"], str(frame.following.phases))
        check(f"{how}: the race is the next block's; this one says how long after it the race is",
              season["goal"] is None and frame.race_week is None and season["after"]["weeks"] == 12
              and plan_frame.season_goal(season)["name"] == "Spring Marathon", str(season["after"]))

    # A next block whose workouts name no phase has none. The old block's isn't lent to it.
    bare = answer(calendar(phases=False), maps=False)
    frame = plan_frame.from_garmin(bare)
    check("a next block with no phases has none, rather than the old one's",
          frame.title_of(NEXT) == "Week 1 of 12" and frame.following.phases == (), frame.title_of(NEXT))
    lent = {**bare, "phase_map": {"starts": START.isoformat(), "phases": [{"label": "Bridge", "from_week": 1, "to_week": 18}]}}
    check("nor does the old block's phase line reach into it",
          plan_frame.from_garmin(lent).title_of(NEXT) == "Week 1 of 12", plan_frame.from_garmin(lent).title_of(NEXT))
    check("the chat card's phases stop with the block too",
          bare["phases"] == [{"label": "Bridge", "from_week": 1, "to_week": 6}], str(bare["phases"]))
    both = calendar()
    for i in both[:6]:
        i["_phase"] = "Base"        # the bridge opens in Base, and so does the marathon block after it
    check("a next block may start again from Base", [p["label"] for p in answer(both)["phases"]] == ["Base", "Bridge", "Base", "Build"],
          str(answer(both)["phases"]))

    # The same code all the way is one block, as before.
    one = answer(calendar(code="BR"))
    frame = plan_frame.from_garmin(one)
    check("later weeks under the same code stay in the same block",
          frame.total == 18 and frame.following is None and frame.title_of(NEXT).startswith("Week 7 of 18")
          and not any("block" in w for w in one["weeks"]), frame.title_of(NEXT))

    bars = app_mod._block_view(one, {w["starts"]: w for w in one["weeks"]}, plan_frame.season_of(one), TODAY)["bars"]
    shown = [b["n"] for b in bars if b.get("show_n")]
    check("on a long block's chart no two-figure week numbers sit side by side",
          not any(b - a == 1 and b >= 10 for a, b in zip(shown, shown[1:])) and len(bars) in shown and len(shown) < 18, str(shown))

    # Two weeks off between them.
    gap = NEXT + timedelta(weeks=2)
    items = calendar(starts=gap)
    frame = plan_frame.from_garmin(answer(items, milestones=False))
    check("weeks between two blocks are neither's", frame.title_of(NEXT) == "Before your next block"
          and frame.title_of(gap).startswith("Week 1 of 12") and frame.title_of(gap + timedelta(weeks=12)) == "After your plan",
          f"{frame.title_of(NEXT)} {frame.title_of(gap)}")

    # A goal in each: each block counts down to its own.
    two = answer(calendar())
    two["races"] = [{"name": "Winter 10K", "date": (NEXT - timedelta(days=1)).isoformat(), "tier": "goal"}]
    season = plan_frame.season_of(two)
    check("each block keeps its own race", season["goal"]["name"] == "Winter 10K" and season["next"]["goal"]["name"] == "Spring Marathon"
          and season["after"] is None and plan_frame.season_goal(season)["name"] == "Winter 10K")


def tune_up_checks() -> None:
    plan = answer(calendar())
    plan["current_plan"]["milestones"] = [{"label": "Tune-up 10K", "date": (START + timedelta(days=20)).isoformat(), "tier": "tune"}]
    season = plan_frame.season_of(plan)
    check("a tune-up part way through isn't what the block builds to", season["goal"] is None and season["after"]["name"] == "Spring Marathon",
          str(season["goal"]))
    bars = app_mod._block_view(plan, {w["starts"]: w for w in plan["weeks"]}, season, TODAY)["bars"]
    check("but it is still on the block's chart", (bars[2].get("race") or {}).get("name") == "Tune-up 10K", str(bars[2]))
    plan["current_plan"]["milestones"] = [{"label": "Winter 10K", "date": (NEXT - timedelta(days=1)).isoformat(), "tier": "key"}]
    season = plan_frame.season_of(plan)
    check("the race a block ends on is", season["goal"]["name"] == "Winter 10K", str(season["goal"]))


def screen_checks() -> None:
    """The same plan on the web app's Plan, the native app's and the Coach."""
    plan = answer(calendar(), maps=True)
    season = app_mod._season(plan)
    weeks = {w["starts"]: w for w in plan["weeks"]}
    view = app_mod._week_view(plan, weeks, season, NEXT, TODAY)
    check("web: the next block's first week is Week 1 · Base, with its sessions",
          view["title"] == "Week 1 · Base" and sum(len(d["sessions"]) for d in view["days"]) == 3, view["title"])
    block = app_mod._block_view(plan, weeks, season, TODAY)
    check("web: the chart is the block running now, and names the one after it",
          len(block["bars"]) == 6 and block["name"] == "Your bridge block" and [b["name"] for b in block["blocks"]] == ["Bridge block", "Marathon block"]
          and "Spring Marathon 12 weeks later" in block["dates"], f"{block['name']} {block['dates']} {block.get('blocks')}")
    kicker, title = app_mod._headline(plan, TODAY)
    check("web: Today says week 5 of 6 and still counts down to the race", "WEEK 5 OF 6" in kicker and "Spring Marathon in 96 days" == title,
          f"{kicker} / {title}")

    held = native.Plan(plan, None, "plan-blocks-test", TODAY)
    check("native: the next block's weeks are numbered from 1, and are part of the plan",
          held.week_number(NEXT) == 1 and held.phase_of(NEXT) == "Base" and held.numbers()[NEXT] == 1
          and native._week_status(held, NEXT, TODAY) == "ok" and native._week_title(held, NEXT, TODAY) == "Week 1 of 12 · Base")
    check("native: the week after the last block is outside it", native._week_status(held, RACE + timedelta(days=1), TODAY) == "outside_plan")
    check("native: the goal is still the marathon", (native._goal_km(held) or (0, ""))[1] == "Spring Marathon", str(native._goal_km(held)))

    head = "\n".join(chat_pilot._plan_head(plan, TODAY - timedelta(days=1)))
    check("Coach: week 5 of 6, Bridge, then the next block", "week 5 of 6, Bridge phase" in head and "Bridge 1 to 6" in head
          and "Then the next block, Marathon block" in head, head)
    names = [p[0] for p in coach_review.block_phases(plan, plan_frame.from_garmin(plan))[0]]
    check("Coach's run review names this block's phases only", names == ["Bridge"], str(names))


def demo_checks() -> None:
    """Through the server: workouts with their own descriptions, read from the calendar."""
    auth = swap._client_auth("blocks@example.test")
    with TestClient(base.hosted.build_app(), base_url="http://localhost") as client:
        plan = client.get("/app/api/plan", headers=auth).json()
        blocks = plan["block"].get("blocks") or []
        check("a half with a marathon block after it is drawn as the half", len(blocks) == 2 and len(plan["block"]["bars"]) == 12
              and "to race day" in plan["block"]["title"], str(plan["block"]["title"]))
        items = [i for i in base.DEMO.scheduled if i.get("title")]
        plans = training_plan.plans_in(items)
        code = max(plans, key=lambda c: min(i["date"] for i in plans[c]))
        first = date.fromisoformat(min(i["date"] for i in plans[code])[:10])
        monday = first - timedelta(days=first.weekday())
        week = client.get(f"/app/api/plan?week={monday.isoformat()}", headers=auth).json()["week"]
        check("web: the marathon block opens on week 1", week["title"].startswith("Week 1 ") and "Taper" not in week["title"], week["title"])
        got = client.get(f"/app/api/v1/plan/week?start={monday.isoformat()}&count=1", headers=auth).json()["weeks"][0]
        check("native: so does the native app's, with its sessions", got["number"] == 1 and got["title"].startswith("Week 1 of ")
              and any(d["sessions"] for d in got["days"]), f"{got['title']} {got.get('status')}")


def main() -> int:
    frame_checks()
    tune_up_checks()
    screen_checks()
    demo_checks()
    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
