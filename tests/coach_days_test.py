"""The weekdays of the hard sessions, changed for the weeks ahead (garmin_mcp/coach_days.py). Invented plans only.

Pure: no server, no Garmin. The flow (the tool, its card) is in chat_pilot_test.py (hard_days_checks).
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from garmin_mcp import coach_days as days, coach_several, feeling  # noqa: E402

FAILED: list[str] = []
WED = date(2026, 12, 9)
MONDAY = date(2026, 12, 7)


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        FAILED.append(name)


# Tue threshold, Wed easy, Thu intervals, Sat easy, Sun long.
WEEK = ((1, "threshold"), (2, "easy"), (3, "intervals"), (5, "easy"), (6, "long"))


def plan(weeks: int, week=WEEK, **swap) -> dict:
    out = []
    for w in range(weeks):
        start = MONDAY + timedelta(weeks=w)
        out.append({"starts": start.isoformat(), "sessions": [
            {"date": (start + timedelta(days=d)).isoformat(), "type": t, "kind": "strength" if t == "strength" else "run", "name": t,
             "schedule_id": w * 10 + n, "status": "ahead"} for n, (d, t) in enumerate(swap.get(f"w{w}", week))]})
    return {"weeks": out}


def after(p: dict, found: days.Found, w: int) -> dict[str, str]:
    to = {m["schedule_id"]: m["to"] for m in found.moves}
    return {date.fromisoformat(to.get(s["schedule_id"], s["date"])).strftime("%a"): s["type"] for s in p["weeks"][w]["sessions"]}


ASK = {"hard": [{"day": "mon", "kind": "intervals"}, {"day": "wed", "kind": "threshold"}], "rest": ["sun"]}

p = plan(3)
f = days.arrange(ASK, p, WED)
w1 = after(p, f, 1)
check("intervals go to Monday, threshold to Wednesday, and Sunday is free",
      w1.get("Mon") == "intervals" and w1.get("Wed") == "threshold" and "Sun" not in w1 and len(w1) == 5, w1)
check("the long run isn't next to a hard day", w1.get("Fri") == "long" or w1.get("Sat") == "long", w1)
check("the week already under way is left alone", f.weeks[0] == date(2026, 12, 14) and all(m["date"] >= "2026-12-14" for m in f.moves), f)
check("every move stays inside its own week", all(date.fromisoformat(m["date"]).isocalendar()[1] == date.fromisoformat(m["to"]).isocalendar()[1] for m in f.moves))
steps = coach_several.settle({"changes": f.moves}, p, WED, str)
check("the moves are a list one card can hold", 2 <= len(steps) <= coach_several.MAX)
check("this Sunday's long run before the first hard Monday is said, not hidden", "2026-12-14" in days.told(f, p, WED) and "hard day next to the long run" in days.told(f, p, WED))
f = days.arrange(ASK, plan(3, w0=((1, "threshold"),)), WED)
check("with no run the day before, nothing clashes, that week or the next", "close together" not in days.told(f, plan(3, w0=((1, "threshold"),)), WED), f)

long_plan = plan(9)
f = days.arrange(ASK, long_plan, WED)
check("only whole weeks go on a card, and the rest are counted", f.moves and len(f.moves) <= 8 and len(f.weeks) + len(f.later) == 8 and f.weeks[-1] < f.later[0], f)
check("what the model is told names the weeks and the ones to come", "2026-12-14" in days.told(f, long_plan, WED)
      and str(len(f.later)) in days.told(f, long_plan, WED) and days.TOOL in days.told(f, long_plan, WED), days.told(f, long_plan, WED))
# Once those are made, the same words carry on where the card stopped.
done = {m["schedule_id"]: m["to"] for m in f.moves}
for w in long_plan["weeks"]:
    for s in w["sessions"]:
        s["date"] = done.get(s["schedule_id"], s["date"])
again = days.arrange(ASK, long_plan, WED)
check("asked again, it goes on from the next week", again.weeks and again.weeks[0] == f.later[0], [f.later[:1], again.weeks])

f = days.arrange(ASK, plan(3, w1=((1, "easy"), (3, "easy"), (6, "race"))), WED)
check("a race week stays, and says why", f.left == [(date(2026, 12, 14), "race week")] and f.weeks == [date(2026, 12, 21)], f)
f = days.arrange({"rest": ["sun", "sat", "fri"]}, plan(2), WED)
check("more runs than days: the week stays, and says why", not f.moves and "5 runs and 4 days" in f.left[0][1], f.left)
f = days.arrange({"rest": ["sun"]}, plan(2), WED)
w1 = after(plan(2), f, 1)
check("only a rest day: Sunday's run moves, and the hard days stay", "Sun" not in w1 and w1.get("Tue") == "threshold" and w1.get("Thu") == "intervals", w1)
one = ((0, "threshold"), (1, "easy"), (6, "long"))
f = days.arrange({"hard": [{"day": "tue"}, {"day": "fri"}], "rest": ["mon"]}, plan(3, w1=one, w2=one), WED)
said = days.told(f, plan(3, w1=one, w2=one), WED)
check("a named day with no hard session to put on it is said", f.bare and "Friday gets no hard session in any of those weeks" in said and "Tuesday gets" not in said, said)
check("and when it starts", "It starts on Monday 2026-12-14: this week stays as it is." in said, said)
f = days.arrange(ASK, plan(3), WED)
check("with enough hard sessions nothing is said", not f.bare and "no hard session" not in days.told(f, plan(3), WED))
f = days.arrange({"hard": [{"day": "tue"}, {"day": "thu"}]}, plan(3), WED)
check("days the plan has already need no move", not f.moves and not f.later, f)
p = plan(2, w1=((0, "strength"), (1, "threshold"), (3, "easy")))
f = days.arrange({"hard": [{"day": "mon"}]}, p, WED)
check("a gym session stays where it is", [m["schedule_id"] for m in f.moves] == [11], f)
p = plan(2)
p["weeks"][1]["sessions"][0]["status"] = "done"
check("a done session never moves", all(m["schedule_id"] != 10 for m in days.arrange(ASK, p, WED).moves))
check("today being a Monday, this week counts", days.arrange(ASK, plan(1), MONDAY).weeks == [MONDAY])
for bad in ({}, {"hard": [{"day": "monday"}]}, {"hard": [{"day": "mon"}], "rest": ["mon"]}, {"rest": ["x"]}):
    try:
        days.arrange(bad, plan(2), WED)
        check(f"refused: {bad}", False)
    except coach_several.Refused:
        check(f"refused: {bad}", True)
check("no plan, nothing to move", not days.arrange(ASK, {"weeks": []}, WED).moves and not days.arrange(ASK, None, WED).moves)

print(f"\n{len(FAILED)} failed" if FAILED else "\nall ok")
sys.exit(1 if FAILED else 0)
