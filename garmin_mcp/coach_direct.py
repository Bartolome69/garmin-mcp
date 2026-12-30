"""A quick reschedule, made straight away with an Undo (Dec 22): the one plan change that needs no Confirm.

Every plan change waited on a Confirm card. For "move Tuesday's run to Thursday" that is a second yes to something
the runner just asked for. Bart: a small reschedule inside a week goes through at once and can be undone; anything
bigger or riskier keeps its card.

This module is the rules, pure (no Garmin call, nothing kept). chat_pilot makes the change and keeps the way back.

- why_card(steps, plan, today, text): why a list of steps still needs its Confirm card, or None when it can go
  straight through. All of these have to hold:
    - moves only (a swap is two), at most MOST, every one from and to a day of one Monday to Sunday week;
    - from today on, both ways: Undo has to be able to put a session back, and nothing goes on a day that has passed;
    - no session is done or a race, and no day ends with two runs it didn't have;
    - the finished week breaks none of the plan's rules (coach_several.concern) and gives no new day warning
      (coach_offers.DAY_RULES);
    - the runner's words aren't a question about whether to ("should I move it?").
  The model also has to say the runner asked for this exact change (the `asked` argument), and a day their notes
  rule out keeps the card: chat_pilot checks those two.
- moved(plan, steps, ids): the plan as it reads afterwards, for a second change in the same reply.
- way_back(...) and can_undo(...): what Undo runs, and for how long the card offers it.
"""

from __future__ import annotations

import copy
import re
from datetime import date, timedelta
from typing import Any, Callable, Mapping, Sequence

from . import coach_offers, coach_several

# The tools that can go straight through, and the argument the model says the runner asked with.
TOOLS = ("move_session", coach_several.TOOL)
ASKED = "asked"
MOST = 4
UNDO_SECONDS = 24 * 3600

# A question about whether to change something, or how: answered, with a card at most. A request put as a question
# ("can you swap Tuesday and Thursday?") isn't one.
_ASKING = re.compile(
    r"\b(should (?:i|we)|shall (?:i|we)|(?:can|could|may) i|would it|would you|is it (?:ok|okay|better|best|worth|fine|safe|a good|a bad)|"
    r"what if|what happens|what would|what do you|do you (?:think|reckon|recommend|suggest)|which (?:day|is)|when should|"
    r"any (?:reason|harm|downside)|thoughts|recommend\w*|better (?:to|if|off))\b|할까|될까|괜찮을까|나을까|어떨까", re.I)


def _d(value: Any) -> date:
    return date.fromisoformat(str(value)[:10])


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def asks_whether(text: str | None) -> bool:
    return bool(_ASKING.search((text or "")[:600]))


def _runs(sessions: Sequence[Mapping[str, Any]], day: str) -> int:
    # The plan leaves "run" out of a session's sport, so none is a run.
    return sum(1 for s in sessions if str(s.get("date"))[:10] == day and str(s.get("sport") or "run") in ("run", "running"))


def moved(plan: Mapping[str, Any], steps: Sequence[Mapping[str, Any]], ids: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The plan with these moves made. `ids`: old schedule_id -> the new one, as Garmin gives a moved session another."""
    to = {str(s["schedule_id"]): s["to"] for s in steps}
    out = copy.deepcopy(dict(plan))
    for s in coach_offers.sessions(out):
        sid = str(s.get("schedule_id"))
        if s.get("schedule_id") and sid in to:
            s["date"] = to[sid]
            if ids and ids.get(sid):
                s["schedule_id"] = ids[sid]
    return out


def why_card(steps: Sequence[Mapping[str, Any]] | None, plan: Any, today: date, text: str | None = None) -> str | None:
    """Why this change waits for a Confirm (a short word, for analytics), or None when it can be made now."""
    if not steps or not isinstance(plan, Mapping):
        return "unknown"
    if any(s["action"] != "move" for s in steps):
        return "not_a_move"
    if len(steps) > MOST:
        return "too_many"
    days = [_d(s[k]) for s in steps for k in ("date", "to")]
    if len({_monday(d) for d in days}) > 1:
        return "across_weeks"
    if min(days) < today:
        return "past_day"
    now = coach_offers.sessions(plan)
    for step in steps:
        found = [s for s in now if str(s.get("schedule_id")) == str(step["schedule_id"])]
        if len(found) != 1:
            return "unknown"
        if str(found[0].get("status") or "").startswith("done"):
            return "done"
    if coach_several.concern(steps, plan, today):
        return "plan_rules"
    after = moved(plan, steps)
    if coach_offers._day_notes(after, today) - coach_offers._day_notes(plan, today):
        return "plan_rules"
    then = coach_offers.sessions(after)
    if any(_runs(then, d) > max(1, _runs(now, d)) for d in {s["to"] for s in steps}):
        return "two_runs"
    if asks_whether(text):
        return "question"
    return None


def way_back(steps: Sequence[Mapping[str, Any]], ids: Sequence[Any]) -> list[dict[str, Any]]:
    """What Undo runs for the steps that were made (`ids`: each one's new schedule_id, in order), last first.
    [] when one has no id: a session that can't be named isn't moved on a guess."""
    made = list(zip(steps, ids))
    if not made or any(not i for _, i in made):
        return []
    return [{"action": "move", "date": s["to"], "to": s["date"], "schedule_id": i, "name": s["name"]} for s, i in reversed(made)]


def can_undo(args: Any, status: str, created_at: Any, now: float, today: date) -> bool:
    """Whether the card still offers Undo: made, within a day, and every session's old day still to come."""
    back = args.get("undo") if isinstance(args, Mapping) else None
    return bool(back) and status in ("done", "done_unverified") and int(created_at or 0) >= now - UNDO_SECONDS \
        and all(s["to"] >= today.isoformat() for s in back)


def found_again(back: Sequence[Mapping[str, Any]], plan: Any, display: Callable[[Any], str]) -> list[dict[str, Any]]:
    """The steps of an Undo Garmin refused, as the plan has them now: a session put back after a refusal has a new
    schedule_id. Found by its name on its day, when only one there has it; otherwise the step is left as it was."""
    now = coach_offers.sessions(plan)
    ids = {str(s.get("schedule_id")) for s in now}
    out = []
    for step in back:
        same = [s for s in now if str(s.get("date"))[:10] == step["date"] and display(s.get("name")) == step["name"] and s.get("schedule_id")]
        lost = str(step["schedule_id"]) not in ids and len(same) == 1
        out.append({**step, "schedule_id": same[0]["schedule_id"]} if lost else dict(step))
    return out


def not_there(back: Sequence[Mapping[str, Any]], plan: Any) -> str | None:
    """Why Undo can't run now that the plan has been read again: a session was moved, removed or run since."""
    by_id = {str(s.get("schedule_id")): s for s in coach_offers.sessions(plan)}
    for step in back:
        s = by_id.get(str(step["schedule_id"]))
        if s is None or str(s.get("date"))[:10] != step["date"]:
            return f"“{step['name']}” isn't where I put it any more, so I left your plan as it is."
        if str(s.get("status") or "").startswith("done"):
            return f"“{step['name']}” is already done, so I left your plan as it is."
    return None


def card_text(steps: Sequence[Mapping[str, Any]], day: Callable[[Any], str], *, made: bool = True) -> str:
    """The card's words: what moved, a line each."""
    return "\n".join(f"{'Moved' if made else 'Move'} “{s['name']}” from {day(s['date'])} to {day(s['to'])}" for s in steps)


def outcome(steps: Sequence[Mapping[str, Any]], results: Sequence["coach_several.Outcome"], day: Callable[[Any], str]) -> tuple[str, str, str]:
    """(stored status, card text, line for the model), as coach_several.outcome, in a direct change's words."""
    status, card, line = coach_several.outcome(steps, results, day)
    if all(r.state in ("done", "sent") for r in results):
        card = card_text(steps, day)
    elif len(steps) == 1:
        card = f"{card_text(steps, day, made=False)}: didn't go through"
        line = f"The change wasn't made. {results[0].why}".strip()
    return status, card, line


def undone_line(back: Sequence[Mapping[str, Any]], results: Sequence["coach_several.Outcome"], day: Callable[[Any], str]) -> str:
    """The thread's line once Undo ran."""
    where = [f"“{s['name']}” is back on {day(s['to'])}" for s, r in zip(back, results) if r.state in ("done", "sent")]
    if not where:
        why = next((r.why for r in results if r.why), "")
        return f"I couldn't undo that. {why}".strip()
    said = ". ".join(where) + "."
    if len(where) < len(back):
        why = next((r.why for r in results if r.state == "failed" and r.why), "")
        return f"I could only undo part of that. {said} {why} Check your calendar.".replace("  ", " ")
    if any(r.state == "sent" for r in results):
        return f"Undone, but I couldn't confirm it by reading it back. {said} Check your calendar."
    return f"Undone. {said} Your watch follows at its next sync."
