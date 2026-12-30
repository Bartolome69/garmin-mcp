"""Several changes on one card (Dec 22): rework a week, swap two sessions, clear old ones, one Confirm.

Coach could propose one change a card, so "swap Tuesday and Thursday" was two cards that only made sense
together, and a week's rework was a conversation. change_several takes the whole list. This module is its rules,
pure: no Garmin call, nothing kept.

- settle(args, plan, today): the steps as they'll run, each tied to a session on the plan (its schedule_id and
  name) so the card says what Confirm does; or why the list can't be proposed.
- concern(steps, plan, today): what the finished week would break (hard days together, a hard day next to the
  long run, a race moved). Said to the model once; the same list again goes through, as the runner may want it.
- diff / card_text: the days before and after, and the numbered list on the card.
- outcome(...): the card and the thread's line once it ran: what was made, what wasn't, what wasn't tried.

The order is moves, additions, removals, then deletions: what can't be undone comes last, and only when all
before it went through. A step that fails stops the rest, so a half-made swap isn't built on.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Mapping, Sequence

from . import coach_offers, feeling

TOOL = "change_several"
MIN, MAX = 2, 8
# action -> the write that makes it, and its place in the order.
WRITES = {"move": "move_session", "add": "schedule_workout", "remove": "unschedule_workout", "delete": "delete_workout"}
ORDER = tuple(WRITES)
# One day's run in place of another (Dec 23, chat_pilot.CHANGE_DAY): made by Daash as two steps on one card, never by the
# model as a list. The new run goes on first, so a failure leaves the old one where it is.
CREATE = "create"

SPEC = {
    "description": ("Propose two to eight changes on ONE card with one Confirm. Use it whenever the runner's request takes "
                    "more than one change: rework a week, swap two sessions (two moves), move several, clear old or "
                    "leftover sessions. Put the whole list in one call. It changes sessions already on the calendar and "
                    "workouts already in the library; it can't make a new workout."),
    "parameters": {"type": "object", "properties": {
        "changes": {"type": "array", "minItems": MIN, "maxItems": MAX, "items": {"type": "object", "properties": {
            "action": {"type": "string", "enum": list(ORDER),
                       "description": "move: a session to another day. add: put a library workout on a day. remove: take a "
                                      "session off its day (the workout is kept). delete: delete a workout from the "
                                      "library for good, only when the runner asks to delete."},
            "date": {"type": "string", "description": "move, remove: the session's day now. add: the day to put it on. YYYY-MM-DD."},
            "to": {"type": "string", "description": "move: the new day, YYYY-MM-DD, today or later."},
            "schedule_id": {"type": "integer", "description": "move, remove: the session's schedule_id from the plan."},
            "workout_id": {"type": "integer", "description": "add, delete: the workout's id."},
        }, "required": ["action"]}},
    }, "required": ["changes"]},
}


class Refused(Exception):
    """Why the list can't be proposed, in words for the model."""


@dataclass(frozen=True)
class Outcome:
    """How one step ended: "done" (made and read back), "sent" (made, not confirmed), "failed" or "skipped"."""
    state: str
    why: str = ""


def _iso(value: Any, n: int, what: str) -> str:
    try:
        return date.fromisoformat(str(value).strip()[:10]).isoformat()
    except ValueError:
        raise Refused(f"Change {n} needs {what} as YYYY-MM-DD.") from None


def _is(s: Mapping[str, Any], step: Mapping[str, Any]) -> bool:
    return str(s.get("schedule_id")) == str(step.get("schedule_id"))


def settle(args: Mapping[str, Any], plan: Any, today: date, title: Callable[[Any], str]) -> list[dict[str, Any]]:
    """The steps in the order they run. An add or a delete still needs its workout's name (chat_pilot reads it)."""
    asked = args.get("changes")
    if not isinstance(asked, list) or not all(isinstance(c, Mapping) for c in asked):
        raise Refused("changes must be a list of changes, each with an action.")
    if len(asked) < MIN:
        raise Refused("That's one change: use its own tool (move_session, unschedule_workout, schedule_workout, delete_workout).")
    if len(asked) > MAX:
        raise Refused(f"At most {MAX} changes a card. Propose the first {MAX}, say what's left, and offer it after these are confirmed.")
    sessions = coach_offers.sessions(plan)
    steps: list[dict[str, Any]] = []
    for n, c in enumerate(asked, 1):
        action = c.get("action")
        if action not in WRITES:
            raise Refused(f"Change {n} needs an action: {', '.join(ORDER)}.")
        step: dict[str, Any] = {"action": action}
        if action in ("move", "remove"):
            day = _iso(c.get("date"), n, "the session's date") if c.get("date") else None
            sid = c.get("schedule_id")
            if sid:
                found = [s for s in sessions if str(s.get("schedule_id")) == str(sid)]
            else:
                found = [s for s in sessions if day and str(s.get("date"))[:10] == day]
            if not found:
                raise Refused(f"Change {n}: that session isn't on the calendar Daash read. Call get_plan and use its "
                              "date and schedule_id.")
            if len(found) > 1:
                raise Refused(f"Change {n}: {day} has {len(found)} sessions. Say which with its schedule_id.")
            s = found[0]
            name = title(s.get("name")) or "Session"
            if str(s.get("status") or "").startswith("done"):
                raise Refused(f"Change {n}: {name} on {str(s['date'])[:10]} is already done, so it stays. Leave it out.")
            if not s.get("schedule_id"):
                raise Refused(f"Change {n}: {name} on {str(s['date'])[:10]} can't be changed from here. Leave it out.")
            step.update(date=str(s["date"])[:10], schedule_id=s["schedule_id"], name=name)
            if action == "move":
                step["to"] = _iso(c.get("to"), n, "the new day (to)")
                if step["to"] < today.isoformat():
                    raise Refused(f"Change {n} moves to a day that has passed. Sessions move to today or later.")
                if step["to"] == step["date"]:
                    raise Refused(f"Change {n} moves {name} to the day it's on already. Leave it out.")
        else:
            if not str(c.get("workout_id") or "").strip().isdigit():
                raise Refused(f"Change {n} needs the workout_id from the plan or list_workouts.")
            step["workout_id"] = int(str(c["workout_id"]).strip())
            if action == "add":
                step["date"] = _iso(c.get("date"), n, "the day to put it on (date)")
                if step["date"] < today.isoformat():
                    raise Refused(f"Change {n} adds to a day that has passed.")
        steps.append(step)
    keys = [("s", str(s["schedule_id"])) if "schedule_id" in s else (s["action"], s["workout_id"], s.get("date")) for s in steps]
    if len(set(keys)) != len(keys):
        raise Refused("The same session or workout is in the list twice. Give each one change.")
    _still_used(steps, sessions, today, title)
    return sorted(steps, key=lambda s: ORDER.index(s["action"]))


def _still_used(steps: Sequence[Mapping[str, Any]], sessions: Sequence[Mapping[str, Any]], today: date,
                title: Callable[[Any], str]) -> None:
    """A workout is shared by every day it's scheduled on: deleting one still ahead would take those days with it."""
    gone = {str(s["schedule_id"]) for s in steps if s["action"] == "remove"}
    for step in steps:
        if step["action"] != "delete":
            continue
        if any(a["action"] == "add" and a["workout_id"] == step["workout_id"] for a in steps):
            raise Refused("The same workout is added and deleted in one list.")
        for s in sessions:
            if str(s.get("workout_id")) == str(step["workout_id"]) and str(s.get("date"))[:10] >= today.isoformat() \
                    and str(s.get("schedule_id")) not in gone and not str(s.get("status") or "").startswith("done"):
                raise Refused(f"{title(s.get('name'))} is still planned for {str(s['date'])[:10]}: deleting the workout would take "
                              "that day with it. Take the session off in the same list, or leave the workout.")


def replacement(session: Mapping[str, Any], workout: Mapping[str, Any], detail: str, title: Callable[[Any], str]) -> list[dict[str, Any]]:
    """The two steps that give one day a new run in place of the one there. `workout`: create_workout's arguments."""
    day = str(session["date"])[:10]
    return [{"action": CREATE, "date": day, "name": workout["name"], "workout": {k: v for k, v in workout.items() if k != "date"},
             "detail": detail},
            {"action": "remove", "date": day, "schedule_id": session["schedule_id"], "name": title(session.get("name")) or "Session"}]


def after(steps: Sequence[Mapping[str, Any]], plan: Any) -> list[dict[str, Any]]:
    """The plan's sessions as they'd read once every step is made (an added workout's kind isn't known)."""
    moved = {str(s["schedule_id"]): s["to"] for s in steps if s["action"] == "move"}
    gone = {str(s["schedule_id"]) for s in steps if s["action"] == "remove"}
    out = []
    for s in coach_offers.sessions(plan):
        sid = str(s.get("schedule_id"))
        if s.get("schedule_id") and sid in gone:
            continue
        out.append({**s, "date": moved[sid]} if s.get("schedule_id") and sid in moved else dict(s))
    return out


def concern(steps: Sequence[Mapping[str, Any]], plan: Any, today: date) -> str | None:
    """What a coach would stop at in the finished week, or None. The week is judged once every change is made:
    a swap passes through two hard days together that the runner never has."""
    now = coach_offers.sessions(plan)
    races = [s["name"] for s in steps if s["action"] in ("move", "remove")
             and any(_is(x, s) and x.get("type") == "race" for x in now)]
    if races:
        return f"{races[0]} is a race, and a race's day isn't usually Coach's to change."
    then = after(steps, plan)
    was, will = feeling._types_by_day(now), feeling._types_by_day(then)
    days = {date.fromisoformat(d) for s in steps for d in (s.get("to"), s.get("date")) if d}
    worse = [d for d in sorted(days) if d >= today and feeling._breaks_rules(will, (d,)) and not feeling._breaks_rules(was, (d,))]
    if worse:
        return (f"The week would then have hard running too close together around {worse[0].isoformat()} (two hard days in a "
                "row, a hard day next to the long run, or hard running in the two days after a race).")
    return None


def calls(steps: Sequence[Mapping[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """Each step as the write that makes it."""
    out = []
    for s in steps:
        if s["action"] == "move":
            args = {"date": s["date"], "to": s["to"], "schedule_id": s["schedule_id"]}
        elif s["action"] == "remove":
            args = {"date": s["date"], "schedule_id": s["schedule_id"]}
        elif s["action"] == "add":
            args = {"workout_id": s["workout_id"], "date": s["date"]}
        elif s["action"] == CREATE:
            out.append(("create_workout", {**s["workout"], "date": s["date"]}))
            continue
        else:
            args = {"workout_id": s["workout_id"], "confirm": s.get("confirm") or s["name"]}
        out.append((WRITES[s["action"]], args))
    return out


def diff(steps: Sequence[Mapping[str, Any]], plan: Any, title: Callable[[Any], str]) -> list[tuple[str, list[str], list[str]]]:
    """(day, before, after) for every day touched, in date order: session names, [] for a rest day."""
    now = coach_offers.sessions(plan)
    then = after(steps, plan)
    days = sorted({d for s in steps for d in (s.get("date"), s.get("to")) if d})

    def on(rows: Sequence[Mapping[str, Any]], day: str) -> list[str]:
        return [title(s.get("name")) or "Session" for s in rows if str(s.get("date"))[:10] == day]

    return [(d, on(now, d), on(then, d) + [s["name"] for s in steps if s["action"] in ("add", CREATE) and s["date"] == d]) for d in days]


def line(step: Mapping[str, Any], day: Callable[[Any], str]) -> str:
    name = f"“{step['name']}”"
    if step["action"] == "move":
        return f"Move {name} from {day(step['date'])} to {day(step['to'])}"
    if step["action"] == "remove":
        return f"Take {name} off {day(step['date'])}"
    if step["action"] == "add":
        return f"Put {name} on {day(step['date'])}"
    if step["action"] == CREATE:
        return f"Put {name} on {day(step['date'])}" + (f" ({step['detail']})" if step.get("detail") else "")
    return f"Delete {name} from your workouts for good"


def card_text(steps: Sequence[Mapping[str, Any]], day: Callable[[Any], str]) -> str:
    return "\n".join([f"Make {len(steps)} changes:"] + [f"{n}. {line(s, day)}" for n, s in enumerate(steps, 1)])


_SAID = {"done": "done", "sent": "sent, not confirmed", "failed": "didn't go through", "skipped": "not tried"}


def outcome(steps: Sequence[Mapping[str, Any]], results: Sequence[Outcome], day: Callable[[Any], str]) -> tuple[str, str, str]:
    """(the action's stored status, the settled card's text, the thread's line)."""
    made = sum(1 for r in results if r.state in ("done", "sent"))
    total = len(steps)
    card = "\n".join([f"{total} changes made:" if made == total else f"{made} of {total} changes made:"]
                     + [f"{n}. {line(s, day)}: {_SAID[r.state]}" for n, (s, r) in enumerate(zip(steps, results), 1)])
    lines = []
    if made == total and all(r.state == "done" for r in results):
        said = f"Done, and I checked all {total} on Garmin. Your watch follows at its next sync."
    elif made == total:
        said = f"Garmin accepted all {total} changes, but I couldn't confirm every one. Check these on your calendar:"
        lines = [f"- {line(s, day)}" + (f" ({r.why})" if r.why else "") for s, r in zip(steps, results) if r.state == "sent"]
    else:
        said = (f"{made} of {total} changes were made, and I stopped there." if made else "None of the changes were made.")
        for s, r in zip(steps, results):
            if r.state == "failed":
                lines.append(f"- Didn't go through: {line(s, day)}. {r.why}".rstrip())
            elif r.state == "skipped":
                lines.append(f"- Not tried: {line(s, day)}")
            elif r.state == "sent":
                lines.append(f"- Made, but not confirmed: {line(s, day)}" + (f" ({r.why})" if r.why else ""))
            else:
                lines.append(f"- Made: {line(s, day)}")
        lines.append("Check your calendar, then ask again for what's left." if made else "Your calendar is as it was, unless a line above says otherwise.")
    status = "failed" if not made else "done" if made == total and all(r.state == "done" for r in results) else "done_unverified"
    return status, card, "\n".join([said] + lines)
