"""One proposed change a review can offer (Dec 18): worked out by rule, checked, then confirmed by the runner.

A run review, a readiness answer or the weekly review that says it would ease or swap something used
to stop there: "I would ease Thursday, want me to propose it?", and the runner had to ask. Runna
compares planned with actual; RestOrTrain works out its numbers without AI before its AI uses them and
changes the plan only with approval. This module is the "without AI" half for Daash's Coach:

- candidates(plan, today): the changes Daash itself would accept for the next hard session or long
  run in the coming days, in the order a coach would reach for them: move it to a later free day in
  its own week, or, for a quality session, take it off the day (the Not feeling 100% sheet's own
  choices, feeling.py, held to its rules). Each one passes check() below. The model is given this list, and may attach
  ONE of them to its reply through the ordinary write path: a Confirm card, nothing changed until the
  runner confirms (chat_pilot._propose). An empty list means it offers none.
- check(name, args, plan, today): the gate on any move or removal the model proposes in such a turn,
  the plan's own rules: never a session that's done, never a race, never into the past or out of its
  week, never two hard days in a row, nothing hard in the two days after a race, the long run never
  next to a hard day (feeling._breaks_rules), and no new note from plan_checks' day rules
  (hard_days_in_a_row, hard_after_race) that the plan didn't already have.

Pure: the plan already read for the turn, no Garmin call, nothing kept between requests.
"""

from __future__ import annotations

import copy
from datetime import date, timedelta
from typing import Any, Mapping

from . import feeling, plan_checks

# The tools a review may offer, and what the gate checks.
MOVES = ("move_session", "unschedule_workout")
# Any proposal a review turn may make: a move or removal from the list, making a session easier, or a note.
OFFERED = MOVES + ("update_workout", "update_coach_notes", "set_race_target")
# How far ahead a review looks for the session to ease: the next few days, not next month.
LOOKAHEAD_DAYS = 3
LIMIT = 2
DAY_RULES = ("hard_days_in_a_row", "hard_after_race")


def _d(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def sessions(plan: Any) -> list[dict[str, Any]]:
    if not isinstance(plan, Mapping):
        return []
    return [s for w in plan.get("weeks") or [] if isinstance(w, Mapping)
            for s in w.get("sessions") or [] if isinstance(s, Mapping)]


def _find(plan: Any, day: Any, schedule_id: Any = None) -> dict[str, Any] | None:
    for s in sessions(plan):
        if schedule_id and str(s.get("schedule_id")) == str(schedule_id):
            return s
        if not schedule_id and day and str(s.get("date"))[:10] == str(day)[:10]:
            return s
    return None


def _done(s: Mapping[str, Any]) -> bool:
    return str(s.get("status") or "").startswith("done")


def _day_notes(plan: Mapping[str, Any], today: date) -> set[tuple[str, str]]:
    try:
        notes = plan_checks.check_answer(plan, today)
    except Exception:  # noqa: BLE001 - a plan the checker can't read adds no notes of its own
        return set()
    return {(n["rule"], str(n.get("date") or "")) for n in notes if n.get("rule") in DAY_RULES}


def _moved(plan: Mapping[str, Any], chosen: Mapping[str, Any], to: date) -> dict[str, Any]:
    """The plan as it would read with one session on another day (in the same week)."""
    out = copy.deepcopy(dict(plan))
    for w in out.get("weeks") or []:
        for s in w.get("sessions") or []:
            if s.get("schedule_id") == chosen.get("schedule_id") and str(s.get("date")) == str(chosen.get("date")) \
                    and s.get("name") == chosen.get("name"):
                s["date"] = to.isoformat()
    return out


def check(name: str, args: Mapping[str, Any], plan: Any, today: date) -> str | None:
    """Why this move or removal can't be offered (words for the model), or None when it passes the plan's rules."""
    if name not in MOVES:
        return None
    if not isinstance(plan, Mapping) or not plan.get("weeks"):
        return "The plan couldn't be read just now, so no change can be checked. Propose none."
    s = _find(plan, args.get("date"), args.get("schedule_id") or None)
    if s is None:
        return "That session isn't on the plan Daash read. Offer only a change from the list Daash checked."
    day = _d(s.get("date"))
    if _done(s):
        return "That session is already done: it stays where it is. Offer nothing for it."
    if s.get("type") == "race":
        return "Races are never moved or taken off. Offer nothing for it."
    if name == "unschedule_workout":
        return None
    to = _d(args.get("to"))
    if day is None or to is None:
        return "That move needs the session's day and the new day."
    if to < today:
        return "That day has passed. Offer a later day from the list, or nothing."
    if to == day:
        return "That's the day it's on already."
    if to > feeling.week_end(day) or to < day - timedelta(days=day.weekday()):
        return "Nothing moves out of its own week. Offer a day in the same week from the list, or nothing."
    all_ = sessions(plan)
    moved = [dict(x, date=to.isoformat()) if x is s else x for x in all_]
    if feeling._breaks_rules(feeling._types_by_day(moved), (day, to)):
        return ("That move breaks the plan's rules (two hard days in a row, a hard day next to the long run, or hard "
                "running in the two days after a race). Offer a change from the list, or none.")
    if _day_notes(_moved(plan, s, to), today) - _day_notes(plan, today):
        return "That move gives the plan a new warning from its checks. Offer a change from the list, or none."
    return None


def _when(d: date) -> str:
    return f"{feeling.DAY_NAMES[d.weekday()][:3]} {d.day} {('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')[d.month - 1]}"


def _name(s: Mapping[str, Any]) -> str:
    from .weekly import _name as plain

    return plain(dict(s))


def candidates(plan: Any, today: date, *, limit: int = LIMIT) -> list[dict[str, Any]]:
    """The changes Daash would accept, for the next hard session or long run in the coming days, best first:
    [{tool, args, text}], each passing check(). [] when none does (then the review offers none)."""
    all_ = sessions(plan)
    ahead = sorted((s for s in all_ if not _done(s) and s.get("type") in (feeling.QUALITY | {"long"})
                    and (d := _d(s.get("date"))) and today <= d <= today + timedelta(days=LOOKAHEAD_DAYS)),
                   key=lambda s: str(s.get("date")))
    out: list[dict[str, Any]] = []
    for s in ahead:
        day = _d(s["date"])
        ids = {"schedule_id": s["schedule_id"]} if s.get("schedule_id") else {}
        taken = {str(x.get("date"))[:10] for x in all_ if x is not s}
        to = day + timedelta(days=1)
        while to <= feeling.week_end(day):
            # A later free day in its own week that keeps the rules: the first one is the offer.
            args = {"date": day.isoformat(), "to": to.isoformat(), **ids}
            if to.isoformat() not in taken and check("move_session", args, plan, today) is None:
                out.append({"tool": "move_session", "args": args,
                            "text": f"Move {_name(s)} from {_when(day)} to {_when(to)}"})
                break
            to += timedelta(days=1)
        if s.get("type") in feeling.QUALITY:
            args = {"date": day.isoformat(), **ids}
            if check("unschedule_workout", args, plan, today) is None:
                out.append({"tool": "unschedule_workout", "args": args, "text": f"Take {_name(s)} off {_when(day)}"})
        if out:
            break
    return out[:limit]


def prompt(found: list[dict[str, Any]]) -> str:
    """What the model is told about offering a change, with the list Daash checked."""
    if not found:
        return ("Changes Daash checked against the plan's rules: none. No coming session can be eased or moved without "
                "breaking a rule (two hard days in a row, a hard day next to the long run, hard running in the two days "
                "after a race, a race or a done session moved). If you would ease something, say it as a suggestion only, "
                "and propose no change.")
    rows = []
    for n, c in enumerate(found, 1):
        said = "; ".join(f"{k} = {v}" for k, v in c["args"].items())
        rows.append(f"{n}. {c['text']} (to propose it, call the {c['tool']} tool with {said})")
    return ("Changes Daash checked against the plan's rules (no two hard days in a row, no hard day next to the long run, "
            "nothing hard in the two days after a race, races and done sessions never moved). Only if you would ease or swap "
            "something, propose ONE of these by calling its tool in this turn, and say in words that it waits for their "
            "Confirm on the card. Never propose one that isn't listed, and propose none when the plan stands. The part in "
            "brackets is for the tool call only: never write a tool name, an id, a date code, brackets or JSON in your reply, "
            "and never say you proposed a change unless you called the tool.\n" + "\n".join(rows))
