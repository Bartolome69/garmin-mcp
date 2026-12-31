"""What may go to the watch while a niggle is open (Dec 31, BAR-156): the check behind the workout and plan tools.

Only with niggles.FLAG on and a niggle open; the rules are injury_rules.py's. It is advice, not a lock: server.py asks before it
writes anything, the first call answers with the advice and changes nothing, and the same call goes when the runner still wants it
(server._niggle_gate). After chest pain and the like nothing goes until they say they have been seen. What gets the advice first:

- A stop (the safety floor): any run, at any level, on any day. Rest, strength, cross-training and walking just go.
- Hadn't settled from Careful: any run in the next seven days.
- Over the limit of Careful: a run today or tomorrow, and a hard or long one that week over 30 easy minutes.
- Within the limit: a hard session in the next seven days, but on Keep running with pain at or under injury_rules.HARD_PAIN. The
  long run's and the week's share of the distance are in the answer only: one workout alone can't say what the week holds.
- Daash knows only what has been saved. Pain told to an assistant and not saved is the instructions' job (GUIDE).

The words of a refusal are for the runner, as the app and the assistants show an error as it is. Pure: no store, no flag.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from . import injury_rules, niggle_tools, training_plan
from .injury_rules import FLOOR_PAIN, HARD_PAIN, LEVELS, SETTLE_HOURS, Effective

# How far ahead a level is held to: what it hurts today says nothing about a session weeks away.
WINDOW_DAYS = 7
EASY_MINUTES = 30
_ROOM = 5 * 60   # a 30-minute run with a rounded distance still counts as one

_RUN_NAME = re.compile(r"\b(?:run|runs|running|jog|jogging|strides|parkrun)\b|러닝|달리기|조깅", re.I)
_NOT_RUN = re.compile(r"\b(?:for runners|runner's|no run(?:ning)?|not a run|instead of (?:a |the )?run(?:ning)?|pool run(?:ning)?|aqua jog(?:ging)?)\b", re.I)


@dataclass(frozen=True)
class Session:
    """One workout about to be written. `day`: None when it's only being saved, or the day isn't known.
    `moved`: already on the calendar, and going to `day` from another."""

    name: str
    sport: str | None = "running"
    payload: Mapping[str, Any] | None = None
    seconds: float | None = None
    day: date | None = None
    moved: bool = False

    @property
    def run(self) -> bool:
        kind = training_plan.activity_kind(self.sport or "running")
        # A run saved as a walk, cardio or "other" is still a run.
        return kind == "run" or (kind in ("walk", "hike", "cardio", "hiit", "other") and bool(_RUN_NAME.search(self.name)) and not _NOT_RUN.search(self.name))

    @property
    def short(self) -> bool:
        return self.seconds is not None and 0 < self.seconds <= EASY_MINUTES * 60 + _ROOM

    @property
    def hard(self) -> bool:
        """By its steps, or by its name unless it has been cut to 30 minutes with nothing hard in it."""
        effort = training_plan.workout_effort(self.payload)
        return bool(effort) or (not self.short and training_plan.session_type(self.name, "running") in training_plan.HARD_TYPES)

    @property
    def long(self) -> bool:
        return not self.short and training_plan.session_type(self.name, "running") == "long"


def saved(workout: Mapping[str, Any] | None, day: date | None = None, moved: bool = False, name: str = "", sport: str | None = None) -> Session:
    """A Session from a workout as Garmin gives it. One that can't be read counts as a run."""
    got = workout if isinstance(workout, Mapping) else {}
    key = (got.get("sportType") or {}).get("sportTypeKey") or sport or "running"
    seconds = got.get("estimatedDurationInSecs")
    return Session(str(got.get("workoutName") or name), key, got or None, float(seconds) if isinstance(seconds, (int, float)) else None, day, moved)


def why_not(now: Effective, s: Session, today: date) -> str | None:
    """Why this workout doesn't go, for the runner, with what can go instead. None when it may."""
    if not s.run:
        return None
    soon = s.day is None or s.day <= today + timedelta(days=WINDOW_DAYS)
    if now.kind in ("emergency", "stop"):
        if s.moved and not soon:
            return None   # put off past the week that comes off
        return (("Please get medical help now. " if now.kind == "emergency" else "") + injury_rules.STOP["en"]
                + (" So this run wasn't sent." if now.kind == "emergency" else " So this run hasn't been sent.") + " Rest, or cross-training that doesn't hurt, is fine to add.")
    if not soon:
        return None
    if now.kind == "rest":
        return ("Your niggle hadn't settled by the next morning, so the next session is best as rest or cross-training, and this run hasn't been sent. "
                "Say how it feels the morning after.")
    level = now.rule
    if now.kind == "ease":
        over = f"Your pain is over the limit of {level.name}, which is {level.pain_max} out of 10 during a run"
        if s.day is not None and s.day <= today + timedelta(days=1):
            return f"{over}. So today and tomorrow are best as rest or cross-training, and this run hasn't been sent."
        if s.hard or s.long:
            return f"{over}. So this session hasn't been sent as it is. {EASY_MINUTES} easy minutes, or cross-training, would suit it better."
        return None
    if s.hard and not now.hard_ok:
        if level.hard == "mild_only":
            return f"On {level.name}, a hard session goes ahead only with pain at {HARD_PAIN} out of 10 or under, so this one hasn't been sent. A steady or easy run would suit it better."
        easy = "easy runs, with strides if the pain stays low," if level.hard == "strides" else "easy runs only"
        return f"{level.name} means {easy} while your niggle is open, so this hard session hasn't been sent. An easy run, or cross-training, would suit it better."
    return None


def refused(now: Effective, problems: Sequence[tuple[Session, str]]) -> dict[str, Any]:
    """The advice, in place of a write. Nothing was written."""
    out: dict[str, Any] = {"error": problems[0][1], "not_sent": True, "niggle_now": brief(now)}
    if len(problems) > 1 or problems[0][0].day:
        out["not_sent_sessions"] = [{"name": s.name, **({"date": s.day.isoformat()} if s.day else {})} for s, _ in problems[:20]]
    out["next"] = ("Say that to the user first, in their language. Don't send this run another way, and don't suggest any run. Only a doctor having seen them lifts this: save that with "
                   "update_coach_notes (settled) where you have it, or they can tell Coach in the Daash app."
                   if now.kind == "emergency" else
                   "Nothing was written yet. Give the user this advice in their language, offer what it names, and stop there: don't call again in this reply. It is their choice: if they answer that they still "
                   "want this session, make the same call again and it goes. Never decide that for them, or suggest it.")
    return out


WENT = ("Sent as the user asked, after the advice. Say once, in one short line, that the advice stands and a physio is the person to look at it. Never that it is safe or fine to run.")


def problems(now: Effective, sessions: Iterable[Session], today: date) -> list[tuple[Session, str]]:
    """The workouts that get the advice first, each with it."""
    return [(s, why) for s in sessions if (why := why_not(now, s, today))]


def brief(now: Effective) -> dict[str, Any]:
    """What holds now, beside a plan or a workout that went: never the body area, which the card has no use for."""
    return {"may_run": now.may_run, "do": niggle_tools._do(now),
            **({"tolerance": now.level, "pain_limit": now.rule.pain_max} if now.may_run else {}),
            "safety_floor": ("At every level, tell them to stop running and see a physio or doctor for chest pain, trouble breathing, fainting or dizziness (medical help now), sharp or worsening pain, "
                             f"swelling, bruising, a pop, a joint giving way, a limp, pain at night or at rest, numbness, bone pain, or more than {FLOOR_PAIN} out of 10.")}


def guide(levels: Sequence[str], notes: bool = True) -> str:
    """The connector's instructions on pain, in place of server._HEALTH_GUIDE. `levels`: the ones this person may choose.
    `notes`: whether get_coach_notes is offered here; where it isn't, get_plan's niggle_now says what holds."""
    first, keep = (("Read their saved niggles first (get_coach_notes, niggles)", ", and save it on an open niggle") if notes
                   else ("Read what holds for a saved niggle first (get_plan, niggle_now)", ""))
    limits = ", ".join(f"{LEVELS[x].name} up to {LEVELS[x].pain_max}/10 during a run and about {round(LEVELS[x].volume * 100)}% of the week's distance" for x in levels)
    return (
        " If the user mentions pain, a niggle or an injury: never diagnose, and never say it is safe to run. "
        f"{first}, then go in this order. 1. The safety floor, at every level and whatever they ask for: chest pain, trouble breathing, fainting or dizziness (medical help now), sharp or worsening pain, "
        "swelling, bruising, a pop, a joint giving way, a limp or any change in how they run, pain at night or at rest, numbness, bone pain or a possible stress fracture, or more than "
        f"{FLOOR_PAIN}/10 during a run. Tell them to stop running and see a physio or doctor, offer to take runs off, suggest no run yourself{keep}. "
        f"2. The next morning: if it hasn't settled within {SETTLE_HOURS} hours, or is worse, go one level more careful for the next session, however low the score; from Careful that is rest or "
        f"cross-training. 3. Their injury tolerance: {limits}. Over the limit: stop the run, and one level more careful for the next session. None saved: ask which they want, once, without suggesting one, "
        "and use Careful until they choose, or if they may be under 18. This is advice and the user decides. Daash answers a workout that goes against it with the advice first: pass it on, and send the workout again only when they say they still want it. "
        "For pregnancy, being postpartum or breastfeeding, a medical condition or medication: still help, gently. Open with one short line suggesting they check with a GP before starting, keep the "
        "plan conservative (low intensity and load, slow progression, nothing that provokes symptoms), and say to stop and get it checked if anything feels wrong."
    )
