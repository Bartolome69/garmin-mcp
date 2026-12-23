"""A quick reschedule made straight away (garmin_mcp/coach_direct.py): what goes through, what keeps its card, and Undo's rules.

Pure: no server, no Garmin. The flow (made in the reply, read back, undone) is in chat_pilot_test.py (direct_checks).
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from garmin_mcp import coach_direct as direct, reply_guard  # noqa: E402
from garmin_mcp.coach_several import Outcome  # noqa: E402

FAILED: list[str] = []
TODAY = date(2026, 12, 8)   # a Tuesday


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        FAILED.append(name)


def s(day: int, kind: str, name: str, sid: int, **more) -> dict:
    return {"date": f"2026-12-{day:02d}", "type": kind, "name": name, "schedule_id": sid, "workout_id": 500 + sid, "status": "ahead", **more}


PLAN = {"weeks": [
    {"sessions": [s(7, "easy", "Missed 5k", 1, status="missed"), s(8, "threshold", "Tempo", 2), s(9, "easy", "Easy 8k", 3),
                  s(10, "strength", "Gym", 4, sport="strength"), s(11, "easy", "Easy 6k", 5), s(13, "long", "Long 18k", 6)]},
    {"sessions": [s(14, "easy", "Easy 5k", 7), s(16, "intervals", "Intervals", 8), s(20, "race", "Winter 10K", 9)]}]}
ROWS = {x["schedule_id"]: x for w in PLAN["weeks"] for x in w["sessions"]}


def mv(sid: int, to: int) -> dict:
    return {"action": "move", "date": ROWS[sid]["date"], "to": f"2026-12-{to:02d}", "schedule_id": sid, "name": ROWS[sid]["name"]}


def why(*steps: dict, text: str = "move it", today: date = TODAY) -> str | None:
    return direct.why_card(list(steps), PLAN, today, text)


def day(value: object) -> str:
    return f"day {str(value)[8:10]}"


def main() -> None:
    check("an easy run to a free day of its week goes straight through", why(mv(5, 12)) is None, str(why(mv(5, 12))))
    check("so does a swap that keeps the rules", why(mv(2, 9), mv(3, 8)) is None, str(why(mv(2, 9), mv(3, 8))))
    check("a run onto a gym day is fine: they are not two runs", why(mv(5, 10)) is None, str(why(mv(5, 10))))
    check("a run onto a day with a run keeps its card", why(mv(5, 9)) == "two_runs", str(why(mv(5, 9))))
    check("into another week keeps its card", why(mv(5, 15)) == "across_weeks")
    check("two moves in two different weeks keep theirs", why(mv(5, 12), mv(7, 15)) == "across_weeks")
    check("a session from a day that has passed keeps its card: Undo couldn't put it back", why(mv(1, 12)) == "past_day")
    check("the tempo next to the long run keeps its card", why(mv(2, 12)) == "plan_rules", str(why(mv(2, 12))))
    check("a race keeps its card", why(mv(9, 19)) == "plan_rules")
    check("a list that builds a new run keeps its card (a run shortened on one day)", why(
        {"action": "create", "date": "2026-12-11", "to": "2026-12-11", "schedule_id": 5, "name": "Easy 5k"},
        {"action": "remove", "date": "2026-12-11", "schedule_id": 5, "name": "Easy 6k"}) == "not_a_move")
    check("taking a session off keeps its card", why({"action": "remove", "date": "2026-12-11", "schedule_id": 5, "name": "Easy 6k"}) == "not_a_move")
    check("a session not on the plan keeps its card", why({**mv(5, 12), "schedule_id": 99}) == "unknown")
    check("no plan, no shortcut", direct.why_card([mv(5, 12)], None, TODAY, "move it") == "unknown" and why() == "unknown")
    done = {"weeks": [{"sessions": [dict(ROWS[5], status="done")]}]}
    check("a done session keeps its card", direct.why_card([mv(5, 12)], done, TODAY, "") == "done")

    for said in ("Should I move it to Saturday?", "would it be better on Saturday", "What if I ran it Saturday", "can I do it on Saturday?",
                 "do you think Saturday is better", "토요일로 옮길까요? 괜찮을까"):
        check(f"a question about whether keeps its card: {said}", why(mv(5, 12), text=said) == "question")
    for said in ("Can you move Friday's run to Saturday?", "swap Tuesday and Wednesday", "yes, go ahead", "Move my easy run to Saturday please",
                 "I'm busy Friday, could you put it on Saturday", "금요일 러닝을 토요일로 옮겨줘"):
        check(f"asked for: {said}", why(mv(5, 12), text=said) is None, str(why(mv(5, 12), text=said)))

    after = direct.moved(PLAN, [mv(5, 12)], {"5": 77})
    found = [x for w in after["weeks"] for x in w["sessions"] if x["name"] == "Easy 6k"]
    check("the plan afterwards has it once, on its new day under its new id",
          [(x["date"], x["schedule_id"]) for x in found] == [("2026-12-12", 77)] and ROWS[5]["date"] == "2026-12-11", str(found))

    swap = [mv(2, 9), mv(3, 8)]
    back = direct.way_back(swap, [71, 72])
    check("the way back is each move turned round under its new id, last first",
          [(x["schedule_id"], x["date"], x["to"]) for x in back] == [(72, "2026-12-08", "2026-12-09"), (71, "2026-12-09", "2026-12-08")], str(back))
    check("no id, no Undo", direct.way_back(swap, [71, None]) == [])
    args = {"undo": back}
    check("Undo is offered for a day", direct.can_undo(args, "done", 1000, 1000 + 3600, TODAY))
    check("not after it", not direct.can_undo(args, "done", 1000, 1000 + 25 * 3600, TODAY))
    check("not once an old day has passed", not direct.can_undo(args, "done", 1000, 1010, date(2026, 12, 9)))
    check("nor for a change that isn't standing", not any(direct.can_undo(args, st, 1000, 1010, TODAY) for st in ("undone", "failed", "running", "pending"))
          and not direct.can_undo({}, "done", 1000, 1010, TODAY))
    now = direct.moved(PLAN, swap, {"2": 71, "3": 72})
    check("Undo runs while they are where the change put them", direct.not_there(back, now) is None)
    check("and not once one has moved since", "isn't where I put it" in str(direct.not_there(back, PLAN)))

    ok2, ok1 = [Outcome("done"), Outcome("done")], [Outcome("done")]
    check("the card says what moved", direct.outcome(swap, ok2, day)[:2]
          == ("done", "Moved “Tempo” from day 08 to day 09\nMoved “Easy 8k” from day 09 to day 08"), str(direct.outcome(swap, ok2, day)))
    st, card, line = direct.outcome([mv(5, 12)], [Outcome("failed", "Garmin said no.")], day)
    check("a refused one says so", st == "failed" and card.endswith("didn't go through") and "Garmin said no." in line, str((st, card, line)))
    check("a half made swap says which", direct.outcome(swap, [Outcome("done"), Outcome("failed", "No.")], day)[1].startswith("1 of 2 changes made:"))
    check("undone, in words", direct.undone_line(back[:1], ok1, day) == "Undone. “Easy 8k” is back on day 09. Your watch follows at its next sync.")
    check("undone in part, in words", direct.undone_line(back, [Outcome("done"), Outcome("failed", "No.")], day).startswith("I could only undo part"))

    # What the reply may say about it.
    def shown(text: str, **made) -> tuple[str, str | None]:
        g = reply_guard.StreamGuard()
        if made:
            g.made("move_session", made.get("status", "done"), partial=made.get("partial", False))
        return g.feed(text) + g.flush(), g.closing()

    for said in ("Done.", "I've moved your easy run to Saturday.", "I've updated your week.", "Done, it's on your calendar for Saturday.", "It's all set for Saturday."):
        check(f"once made, true: {said}", shown(said, status="done") == (said, None), str(shown(said, status="done")))
        check(f"never made, held: {said}", said == "Done." or shown(said)[0] == "", str(shown(said)))
    check("a claim beyond what was made is held, with an honest line", shown("I've deleted your tempo.", status="done") == ("", reply_guard.MADE_LINE))
    check("saying it waits for Confirm is held too", shown("It's waiting for your Confirm.", status="done") == ("", reply_guard.MADE_LINE))
    check("half made: claiming all of it is held", shown("I've swapped them.", status="done_unverified", partial=True) == ("", reply_guard.PART_MADE_LINE))
    check("not read back: says to check", "couldn't confirm" in str(shown("I've moved it.", status="done_unverified")[1]))

    # An earlier card still waits (a new distance), and this reply made a move.
    def beside(text: str, status: str, asked: str = "Move it to Friday") -> tuple[str, str | None, bool]:
        g = reply_guard.StreamGuard()
        g.pending, g.card, g.asked = True, "Put Easy 6 km in place of Easy 8 km on Thursday 10 Sep", asked
        g.made("move_session", status)
        g.card += "\nMoved Tempo from Wednesday 9 Sep to Friday 11 Sep"
        return g.feed(text) + g.flush(), g.closing(), g.made_up
    said = "I've put your tempo on Friday."
    check("beside a waiting card, the move that was made can be said", beside(said, "done") == (said, None, False), str(beside(said, "done")))
    got = beside("I've moved it to Friday.", "done_unverified")
    check("and one not read back is never called missing, or asked for again", "couldn't confirm" in str(got[1]) and not got[2], str(got))
    got = beside("I've proposed 5 km for that day.", "done", "Move it to Friday and make Thursday 5 km")
    check("but a new distance claimed with it is held", got == ("", reply_guard.MADE_LINE, False), str(got))

    print("\nall checks passed" if not FAILED else f"\n{len(FAILED)} failed: {FAILED}")
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
