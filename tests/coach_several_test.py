"""Several changes on one card (garmin_mcp/coach_several.py): the rules, the finished week, the card's words and how it ended.

Pure: no server, no Garmin. The flow (propose, Confirm, a failure half way) is in chat_pilot_test.py (several_checks).
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from garmin_mcp import coach_several as several  # noqa: E402

FAILED: list[str] = []
TODAY = date(2026, 12, 7)   # a Monday


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        FAILED.append(name)


def s(day: str, kind: str, name: str, sid: int, **more) -> dict:
    return {"date": f"2026-12-{day}", "type": kind, "name": name, "schedule_id": sid, "workout_id": 500 + sid, "status": "ahead", **more}


PLAN = {"weeks": [
    {"sessions": [s("01", "easy", "Easy 5k", 1, status="done"), s("03", "threshold", "Old tempo", 2, status="missed")]},
    {"sessions": [s("08", "threshold", "Tempo", 3), s("10", "easy", "Easy 8k", 4), s("11", "intervals", "Intervals", 5),
                  s("13", "long", "Long 18k", 6)]},
    {"sessions": [s("20", "race", "Winter 10K", 7), s("16", "easy", "Easy 6k", 8), s("16", "strength", "Gym", 9)]}]}


def settle(*changes: dict) -> list[dict]:
    return several.settle({"changes": list(changes)}, PLAN, TODAY, str)


def refused(*changes: dict) -> str:
    try:
        settle(*changes)
    except several.Refused as exc:
        return str(exc)
    return ""


def day(value: object) -> str:
    return f"day {str(value)[8:10]}"


def main() -> None:
    swap = settle({"action": "move", "date": "2026-12-08", "to": "2026-12-10"}, {"action": "move", "schedule_id": 4, "to": "2026-12-08"})
    check("a swap is two moves, each tied to its session on the plan",
          [(x["name"], x["date"], x["to"], x["schedule_id"]) for x in swap]
          == [("Tempo", "2026-12-08", "2026-12-10", 3), ("Easy 8k", "2026-12-10", "2026-12-08", 4)], str(swap))
    check("each day shows what was there and what will be", several.diff(swap, PLAN, str)
          == [("2026-12-08", ["Tempo"], ["Easy 8k"]), ("2026-12-10", ["Easy 8k"], ["Tempo"])], str(several.diff(swap, PLAN, str)))
    check("the finished week is what is judged: Tempo next to Intervals is said",
          "too close together" in (several.concern(swap, PLAN, TODAY) or ""), str(several.concern(swap, PLAN, TODAY)))
    fine = settle({"action": "move", "schedule_id": 3, "to": "2026-12-09"}, {"action": "remove", "schedule_id": 5})
    check("hard days that end up apart are fine, though one step alone wouldn't be", several.concern(fine, PLAN, TODAY) is None,
          str(several.concern(fine, PLAN, TODAY)))
    check("a race is stopped at", "is a race" in (several.concern(settle({"action": "move", "schedule_id": 7, "to": "2026-12-21"},
                                                                       {"action": "remove", "schedule_id": 8}), PLAN, TODAY) or ""))

    for name, words, changes in (
            ("one change has its own tool", "its own tool", [{"action": "remove", "schedule_id": 3}]),
            ("more than eight are too many", "At most 8", [{"action": "remove", "schedule_id": 3}] * 9),
            ("a done session stays", "already done", [{"action": "remove", "schedule_id": 1}, {"action": "remove", "schedule_id": 3}]),
            ("a session not on the plan isn't guessed", "isn't on the calendar", [{"action": "remove", "schedule_id": 99}, {"action": "remove", "schedule_id": 3}]),
            ("a day with two needs the id", "2 sessions", [{"action": "remove", "date": "2026-12-16"}, {"action": "remove", "schedule_id": 3}]),
            ("nothing moves into the past", "has passed", [{"action": "move", "schedule_id": 3, "to": "2026-12-05"}, {"action": "remove", "schedule_id": 5}]),
            ("the same session twice", "twice", [{"action": "remove", "schedule_id": 3}, {"action": "move", "schedule_id": 3, "to": "2026-12-09"}]),
            ("a workout still planned isn't deleted from under its day", "still planned", [{"action": "delete", "workout_id": 503}, {"action": "remove", "schedule_id": 5}]),
            ("an unknown action", "needs an action", [{"action": "ease"}, {"action": "remove", "schedule_id": 5}]),
            ("a move with no day to go to", "the new day", [{"action": "move", "schedule_id": 3}, {"action": "remove", "schedule_id": 5}])):
        check(f"refused: {name}", words in refused(*changes), refused(*changes))
    clear = settle({"action": "delete", "workout_id": 502}, {"action": "remove", "schedule_id": 2}, {"action": "add", "workout_id": 508, "date": "2026-12-09"},
                   {"action": "move", "schedule_id": 3, "to": "2026-12-09"})
    check("clearing an old session and its workout is allowed, and what can't be undone runs last",
          [x["action"] for x in clear] == ["move", "add", "remove", "delete"], str(clear))
    check("each step is the write that makes it", [n for n, _ in several.calls([{**x, "name": x.get("name", "W")} for x in clear])]
          == ["move_session", "schedule_workout", "unschedule_workout", "delete_workout"])

    O = several.Outcome
    status, card, line = several.outcome(swap, [O("done"), O("done")], day)
    check("all made and read back is Done", status == "done" and line.startswith("Done, and I checked all 2") and card.startswith("2 changes made:"), line)
    status, card, line = several.outcome(swap, [O("done"), O("failed", "Garmin said no.")], day)
    check("half made says which was made and which wasn't, and is never Done",
          status == "done_unverified" and line.startswith("1 of 2 changes were made") and "Made: Move “Tempo”" in line
          and "Didn't go through: Move “Easy 8k” from day 10 to day 08. Garmin said no." in line and "Done" not in line
          and card.split("\n")[2].endswith(": didn't go through"), f"{line}\n{card}")
    status, _, line = several.outcome(swap, [O("failed", "No."), O("skipped")], day)
    check("none made is a failure, with the rest not tried", status == "failed" and line.startswith("None of the changes") and "Not tried: " in line, line)
    status, _, line = several.outcome(swap, [O("done"), O("sent")], day)
    check("one that couldn't be read back is said so", status == "done_unverified" and "couldn't confirm every one" in line and "Easy 8k" in line, line)

    print("\nall checks passed" if not FAILED else f"\n{len(FAILED)} failed: {', '.join(FAILED)}")
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
