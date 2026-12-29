"""Coach's planning scope (coach_scope.py, Dec 8): which messages are handed on to the plan builder, and
what the builder is prefilled with. Invented examples only: never a real runner's words.

    .venv/bin/python tests/coach_scope_test.py
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import coach_scope  # noqa: E402

TODAY = date(2026, 12, 8)
failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


# Handed on: (message, reason, what the builder is prefilled with).
HANDED_ON = [
    ("make me a marathon plan for April", "race", {"dist": "marathon", "km": 42.2, "name": "Marathon", "month": "2027-04"}),
    ("Can you build me a half marathon training plan?", "race", {"dist": "half", "km": 21.1, "name": "Half marathon"}),
    ("I need a 10k plan for the 14th of March", "race", {"dist": "10k", "km": 10, "name": "10K", "date": "2027-03-14"}),
    ("train me for a 5k on 2027-02-20", "race", {"dist": "5k", "km": 5, "name": "5K", "date": "2027-02-20"}),
    ("get me ready for my first marathon in May", "race", {"dist": "marathon", "km": 42.2, "name": "Marathon", "month": "2027-05"}),
    ("I want a plan for a sub 3 marathon", "race", {"dist": "marathon", "km": 42.2, "name": "Marathon"}),
    ("write me a 16 week marathon build", "race", {"dist": "marathon", "km": 42.2, "name": "Marathon"}),
    ("Build me a 12 week block", "block", {}),
    ("I need a training plan", "block", {}),
    ("regenerate my plan", "block", {}),
    ("give me a new plan", "block", {}),
    ("what should I do for the next 8 weeks of training", "block", {}),
    ("plan out my next 6 weeks", "block", {}),
    ("I signed up for a half on 26 April", "new_goal", {"dist": "half", "km": 21.1, "name": "Half marathon", "date": "2027-04-26"}),
    ("new goal date is 2027-03-14", "new_goal", {"date": "2027-03-14"}),
    ("my race moved to June 20", "new_goal", {"date": "2027-06-20"}),
    ("swap my plan for a 16 week marathon build", "race", {"dist": "marathon", "km": 42.2, "name": "Marathon"}),
    # Two distances: the one the plan is for, never the one already run.
    ("I finished my half, now build me a marathon plan", "race", {"dist": "marathon", "km": 42.2, "name": "Marathon"}),
    ("After my marathon I want a 10k plan", "race", {"dist": "10k", "km": 10, "name": "10K"}),
    ("I ran a 5k yesterday, build me a plan for a half marathon", "race", {"dist": "half", "km": 21.1, "name": "Half marathon"}),
    ("마라톤 계획 짜줘", "race", {"dist": "marathon", "km": 42.2, "name": "Marathon"}),
    ("4월 하프 마라톤 훈련 계획 만들어줘", "race", {"dist": "half", "km": 21.1, "name": "Half marathon", "month": "2027-04"}),
]

# Coach's own: one-offs, changes to the plan that's there, and questions about it.
COACHS = [
    "add a 6x800m session Thursday", "move my long run", "Move my long run to Saturday", "40 min tempo tomorrow",
    "easy 30 on my watch", "Put a 30 min easy run on my watch", "I'm short on time tomorrow, adjust",
    "Am I recovered enough for a hard session today?", "What's on my plan this weekend?", "How did this week go?",
    "skip tomorrow's run", "shorten Saturday's long run", "swap Tuesday and Thursday", "add a tempo to next week's plan",
    "is my marathon plan on track", "how's my plan going", "why is my plan so easy this week", "Explain the plan",
    "I've been running for 12 weeks", "help me plan my week", "make me a 10k tempo session for Friday",
    "can you put 5 x 1 km on my watch for tomorrow", "does the plan look ok after my race?", "What pace for my half?",
    "My knee hurts, should I skip the long run?", "Review my race plan", "Rate my training plan for the race",
    "what do you think of my marathon plan?", "can you check my 10k plan", "", "   ",
]


def main() -> int:
    for text, reason, prefill in HANDED_ON:
        got = coach_scope.plan_intent(text, TODAY)
        check(f"handed on ({reason}): {text}", got is not None and got.reason == reason and got.prefill == prefill,
              str(got))
    for text in COACHS:
        got = coach_scope.plan_intent(text, TODAY)
        check(f"Coach's own: {text!r}", got is None, str(got))

    # "My race" is the plan's own goal; a race the message names is never replaced by it.
    race = {"name": "Harbour Half", "date": "2027-03-14", "distance_km": 21.1}
    said = "build me a new plan for my race"
    got = coach_scope.from_plan(said, coach_scope.plan_intent(said, TODAY), race)
    check("my race: the plan's goal race, with its day and distance",
          got.prefill == {"date": "2027-03-14", "name": "Harbour Half", "dist": "half", "km": 21.1}, str(got))
    said = "build me a marathon plan for my race"
    check("a distance the message names stays", coach_scope.from_plan(said, coach_scope.plan_intent(said, TODAY), race).prefill["dist"] == "marathon")
    said = "Build me a 12 week block"
    check("no race mentioned, none filled in", coach_scope.from_plan(said, coach_scope.plan_intent(said, TODAY), race).prefill == {})
    said = "build me a new plan for my race"
    check("no goal race in the plan, none filled in", coach_scope.from_plan(said, coach_scope.plan_intent(said, TODAY), None).prefill == {})

    # The answer to the plan buttons' question goes to the builder; anything else is Coach's.
    half = {"dist": "half", "km": 21.1, "name": "Half marathon"}
    for said, before, want in (
        ("A marathon on 12 September", {}, {"dist": "marathon", "km": 42.2, "name": "Marathon", "date": "2027-09-12"}),
        ("Half marathon", {}, half), ("16 May", half, {**half, "date": "2027-05-16"}),
        ("23 May", {**half, "month": "2027-06"}, {**half, "date": "2027-05-23"}), ("under 1:45", half, half),
        ("Sunday 16 May", half, {**half, "date": "2027-05-16"}), ("10월 10일 하프 마라톤이에요", {}, {**half, "date": "2027-10-10"}),
        ("Halvmaraton 15 maj", {}, {**half, "date": "2027-05-15"}), ("Ein Halbmarathon am 3. Oktober", {}, {**half, "date": "2027-10-03"}),
        ("un semi-marathon le 12 avril", {}, {**half, "date": "2027-04-12"}), ("Maratón, 3 de octubre de 2027", {}, {"dist": "marathon", "km": 42.2, "name": "Marathon", "date": "2027-10-03"}),
        ("I ran a 10k yesterday", {}, None), ("Can I run 5k tomorrow?", {}, None), ("10k on Sunday", {}, None), ("thanks", {}, None),
        ("yes", half, None), ("move my long run to 16 May", {}, None), ("how did my last run go", {}, None), ("", {}, None)):
        got = coach_scope.carry_on(said, before, TODAY)
        check(f"after the plan buttons: {said!r}", (got.prefill if got else None) == want, str(got))
    go = coach_scope.plan_intent("Ok, make the plan", TODAY)
    check("ok, make the plan: the race already given stays", coach_scope.with_before(go, half).prefill == half)
    own = coach_scope.plan_intent("build me a 10k plan", TODAY)
    check("a plan for another race starts from that alone", coach_scope.with_before(own, {**half, "date": "2027-05-16"}).prefill["dist"] == "10k"
          and "date" not in coach_scope.with_before(own, {**half, "date": "2027-05-16"}).prefill)

    # A day already past this year is next year's; a day that isn't one is nothing.
    check("a month already past means next year's", coach_scope.plan_intent("marathon plan for November", TODAY).prefill["month"] == "2027-11")
    check("this month is this year's", coach_scope.plan_intent("marathon plan for December", TODAY).prefill["month"] == "2026-12")
    check("a day that isn't one is left out", "date" not in coach_scope.plan_intent("marathon plan for 31 February", TODAY).prefill)
    check("a past ISO day is left out", "date" not in coach_scope.plan_intent("new goal date is 2025-03-14", TODAY).prefill)
    check("the reasons are the three the events say", set(coach_scope.REASONS) == {"race", "block", "new_goal"})

    # Whether a plan is running: sessions from today on, not a log or an empty calendar.
    week = {"starts": "2026-12-07", "sessions": [{"date": "2026-12-10", "name": "Tempo"}]}
    check("a plan with a session ahead is running", coach_scope.has_plan({"source": "garmin", "weeks": [week]}, TODAY))
    check("a log is not a plan", not coach_scope.has_plan({"source": "log", "weeks": [week]}, TODAY))
    check("nothing planned is not a plan", not coach_scope.has_plan({"source": "none", "weeks": []}, TODAY))
    check("a plan that has ended is not running",
          not coach_scope.has_plan({"source": "garmin", "weeks": [{"starts": "2026-11-23", "sessions": [{"date": "2026-11-29"}]}]}, TODAY))
    check("an unreadable plan is not running", not coach_scope.has_plan({"error": "x"}, TODAY) and not coach_scope.has_plan(None, TODAY))

    print("\nall checks passed" if not failures else f"\n{len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
