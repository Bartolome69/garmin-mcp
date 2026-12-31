"""A runner's niggles and how much risk they accept with each one (Dec 31, BAR-150).

One record a niggle: where it is, when it started, how bad it is now, and the tolerance they chose for it. In-app Coach,
the connector and the app read the same records. Everything about their health is encrypted at rest (store.niggles),
deleted with the account, and never sent to PostHog: no event may carry an area, a score, a tolerance or a stop.

- The tolerance is the runner's own choice, kept as they made it. A next-morning step-down and a safety stop are kept
  beside it and never written over it.
- The area is for the record only. No rule reads it: Daash doesn't say what an injury is.
- Nothing is kept without the runner agreeing to CONSENT_VERSION of the wording first.
- Two PostHog flags, both off for everyone until they are turned on there, and off when PostHog doesn't answer:
  FLAG for all of it, KEEP_RUNNING_FLAG for the least careful level, which waits for a physio's review.

Every call takes the person (the store's key) and only ever reaches that person's records.
"""

from __future__ import annotations

import math
import re
import time
from datetime import date
from typing import Any

from . import analytics, clock, coach_memory, injury_rules, store

FLAG = "injury-tolerance"
KEEP_RUNNING_FLAG = "injury-tolerance-keep-running"

# Most careful first.
TOLERANCES = injury_rules.ORDER
# Why a runner was told to stop (the safety floor). A word for the record, never a diagnosis.
FLOOR_REASONS = injury_rules.FLOOR_REASONS
SOURCES = ("coach", "assistant", "app")
# The wording the runner agrees to before anything is kept. A new wording is a new version.
CONSENT_VERSION = "2026-12-31.2"
AREA_MAX = 40
MAX_OPEN = 6


class NiggleError(ValueError):
    """Why a niggle can't be kept as asked, in words for the model or the person. `code`: off, area, date, pain, tolerance,
    keep_running_off, consent, floor, duplicate, full, missing, change."""

    def __init__(self, message: str, code: str = "change"):
        super().__init__(message)
        self.code = code


# -- the flags -----------------------------------------------------------------------------------------------

def enabled(person: str | None) -> bool:
    """Whether injury tolerance is on for this person. May ask PostHog, so call it off the event loop."""
    return analytics.flag_on(FLAG, person)


def keep_running_on(person: str | None) -> bool:
    """Whether they may choose Keep running: both flags."""
    return enabled(person) and analytics.flag_on(KEEP_RUNNING_FLAG, person)


def offered(person: str | None) -> tuple[str, ...]:
    """The levels this person may choose now."""
    return TOLERANCES if keep_running_on(person) else TOLERANCES[:2]


def _on(person: str) -> None:
    if not enabled(person):
        raise NiggleError("Saving niggles isn't available yet.", "off")


# -- what is allowed in a record --------------------------------------------------------------------------------

def clean_area(area: Any) -> str:
    said = re.sub(r"\s+", " ", str(area or "")).strip()
    if not said or len(said) > AREA_MAX:
        raise NiggleError(f"Say where it is in a few words, like “left knee” (at most {AREA_MAX} characters).", "area")
    return said


def clean_pain(pain: Any) -> float | int:
    """A score from 0 to 10, a half allowed."""
    try:
        value = float(pain) if not isinstance(pain, bool) else math.nan
    except (TypeError, ValueError):
        value = math.nan
    if not (0 <= value <= 10):   # NaN fails this too
        raise NiggleError("Give the pain as a number from 0 to 10.", "pain")
    return int(value) if value.is_integer() else round(value, 1)


def clean_day(day: Any, today: date | None = None) -> str:
    """The day it started, never in the future."""
    try:
        found = date.fromisoformat(str(day or "")[:10])
    except ValueError:
        raise NiggleError("Give the day it started as YYYY-MM-DD.", "date") from None
    if found > (today or clock.today()):
        raise NiggleError("The day it started can't be in the future.", "date")
    return found.isoformat()


def clean_tolerance(person: str, tolerance: Any) -> str | None:
    """A level this person may choose, or None for none chosen."""
    if tolerance is None:
        return None
    if tolerance not in TOLERANCES:
        raise NiggleError("Choose Careful, Balanced or Keep running.", "tolerance")
    if tolerance not in offered(person):
        raise NiggleError("Keep running isn't available yet. Choose Careful or Balanced.", "keep_running_off")
    return tolerance


# -- the records ------------------------------------------------------------------------------------------------

def open_ones(person: str | None) -> list[dict[str, Any]]:
    """Their open niggles, oldest first; none with the flag off, whatever is stored."""
    return store.niggles(person) if person and enabled(person) else []


def get(person: str, niggle_id: Any) -> dict[str, Any]:
    """One of this person's niggles. Raises NiggleError when it isn't theirs or isn't there: the same answer for both."""
    _on(person)
    try:
        found = store.niggle(person, int(niggle_id))
    except (TypeError, ValueError):
        found = None
    if found is None:
        raise NiggleError("That niggle isn't there.", "missing")
    return found


def create(person: str, area: Any, pain: Any = None, started_on: Any = None, tolerance: Any = None, *, consent: Any = None,
           source: str = "coach", note_id: int | None = None, under_18: bool = False) -> dict[str, Any]:
    """Keep a new niggle. `consent`: the version of the wording they agreed to, without which nothing is kept. An injury line
    in their notes about the same place is linked, not copied."""
    _on(person)
    if consent != CONSENT_VERSION:
        raise NiggleError("Ask them to agree to this being saved first.", "consent")
    if source not in SOURCES:
        raise NiggleError("That isn't somewhere a niggle is saved from.")
    data = {"area": clean_area(area), "pain": None if pain is None else clean_pain(pain),
            "started_on": None if started_on is None else clean_day(started_on),
            "tolerance": clean_tolerance(person, tolerance), "step_down": None, "steps": 0, "floor": None, "floor_at": None,
            "under_18": bool(under_18)}
    data.update(_high(data["pain"], None))
    kept = store.niggles(person)
    if any(x["area"].lower() == data["area"].lower() for x in kept):
        raise NiggleError("That niggle is kept already. Change it instead.", "duplicate")
    taken = [x["note_id"] for x in kept if x["note_id"]]
    if note_id is None:
        note_id = (coach_memory.injury_line(person, data["area"], taken) or {}).get("id")
    elif note_id in taken or not any(x["id"] == note_id and coach_memory.about_injury(x) for x in coach_memory.lines(person)):
        raise NiggleError("That note isn't an injury note that can be linked.", "missing")
    made = store.add_niggle(person, data, note_id=note_id, source=source, consent_version=CONSENT_VERSION, cap=MAX_OPEN)
    if made is None:
        raise NiggleError(f"There are {MAX_OPEN} open niggles already. Mark one as gone first.", "full")
    return get(person, made)


def update(person: str, niggle_id: Any, **changes: Any) -> dict[str, Any]:
    """Change an open niggle: area, pain, started_on, tolerance, floor (a word of FLOOR_REASONS), under_18. A new pain score
    counts as a check-in, and one above the floor's is a stop. Nothing here lifts a stop or a step-down: report() does,
    when the runner says it has settled."""
    kept = _open_one(person, niggle_id)
    clean = {"area": clean_area, "pain": clean_pain, "started_on": clean_day, "tolerance": lambda x: clean_tolerance(person, x),
             "under_18": bool, "floor": _clean_floor}
    if not changes or set(changes) - set(clean):
        raise NiggleError(f"Nothing to change there: {', '.join(sorted(set(changes) - set(clean))) or 'say what to change'}.")
    data = {k: clean[k](v) for k, v in changes.items()}
    if "floor" in data:
        data.update(_stop(data["floor"], kept))
    elif "pain" in data:
        data.update(_high(data["pain"], kept))
    return _keep(person, kept["id"], data, "pain" in data)


def report(person: str, niggle_id: Any, said: injury_rules.Report, today: date | None = None) -> dict[str, Any]:
    """What the runner reported (injury_rules.read), laid on the record: the score, a stop or its end, and the next morning.
    The tolerance they chose is never touched.

    A bad morning takes one level off, and another on a later day one more; the same day told twice counts once. It holds
    until a morning after the day it was set is a good one, so the session in between is the one it applies to."""
    kept, day = _open_one(person, niggle_id), (today or clock.today()).isoformat()
    data: dict[str, Any] = {}
    if said.pain is not None:
        data["pain"] = clean_pain(said.pain)
    if said.under_18:
        data["under_18"] = True
    if said.floor:
        data.update(_stop(said.floor, kept))
    elif kept["floor"] and said.settled:
        data.update(floor=None, floor_at=None)
    elif said.pain is not None:
        data.update(_high(data["pain"], kept))
    if said.morning == "bad" and kept["step_down"] != day:
        data.update(step_down=day, steps=min(len(TOLERANCES), kept.get("steps", 0) + 1))
    elif said.morning == "good" and kept["step_down"] and day > kept["step_down"]:
        data.update(step_down=None, steps=0)
    return _keep(person, kept["id"], data, True)


def effective(record: dict[str, Any], keep_running: bool) -> injury_rules.Effective:
    """What one record comes to now. `keep_running`: whether that level is available to this person (keep_running_on)."""
    return injury_rules.effective(record.get("tolerance"), record.get("pain"), floor=record.get("floor"), steps=record.get("steps", 0),
                                  under_18=bool(record.get("under_18")), keep_running=keep_running)


def effective_now(person: str | None) -> injury_rules.Effective | None:
    """What holds for this person: the most careful of their open niggles. None with none open, or the flag off."""
    found = open_ones(person)
    allowed = keep_running_on(person) if found else False
    return injury_rules.most_careful(effective(x, allowed) for x in found)


def _stop(reason: str, kept: dict[str, Any] | None) -> dict[str, Any]:
    """A stop, from when it first held. An emergency isn't made less of by a later one."""
    held = (kept or {}).get("floor")
    return {"floor": "emergency" if held == "emergency" else reason, "floor_at": kept["floor_at"] if held else int(time.time())}


def _high(pain: Any, kept: dict[str, Any] | None) -> dict[str, Any]:
    high = pain is not None and pain > injury_rules.FLOOR_PAIN and not (kept or {}).get("floor")
    return _stop("high_pain", kept) if high else {}


def _keep(person: str, niggle_id: int, data: dict[str, Any], checked: bool) -> dict[str, Any]:
    if not store.change_niggle(person, niggle_id, data, **({"checked_at": int(time.time())} if checked else {})):
        raise NiggleError("That niggle isn't there.", "missing")
    return get(person, niggle_id)


def resolve(person: str, niggle_id: Any) -> dict[str, Any]:
    """The runner says it has gone: closed, and any stop or step-down with it."""
    kept = _open_one(person, niggle_id)
    if not store.change_niggle(person, kept["id"], {"step_down": None, "steps": 0, "floor": None, "floor_at": None}, resolved_at=int(time.time())):
        raise NiggleError("That niggle isn't there.", "missing")
    return get(person, kept["id"])


def _open_one(person: str, niggle_id: Any) -> dict[str, Any]:
    kept = get(person, niggle_id)
    if kept["resolved_at"]:
        raise NiggleError("That niggle has gone already. Save a new one if it's back.", "missing")
    return kept


def _clean_floor(reason: Any) -> str:
    if reason not in FLOOR_REASONS:
        raise NiggleError("That isn't a reason to stop that Daash keeps.", "floor")
    return reason
