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

from . import analytics, clock, coach_memory, store

FLAG = "injury-tolerance"
KEEP_RUNNING_FLAG = "injury-tolerance-keep-running"

# Most careful first.
TOLERANCES = ("careful", "balanced", "keep_running")
# Why a runner was told to stop (the safety floor). A word for the record, never a diagnosis.
FLOOR_REASONS = ("emergency", "sharp", "worse", "swelling", "bruising", "pop", "giving_way", "gait", "night_or_rest", "numbness",
                 "bone", "high_pain")
SOURCES = ("coach", "assistant", "app")
# The wording the runner agrees to before anything is kept. A new wording is a new version.
CONSENT_VERSION = "2026-12-31"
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
            "tolerance": clean_tolerance(person, tolerance), "step_down": None, "floor": None, "floor_at": None,
            "under_18": bool(under_18)}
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
    """Change an open niggle: area, pain, started_on, tolerance, step_down (the day it was set, or None), floor (a word of
    FLOOR_REASONS, or None), under_18. A new pain score counts as a check-in."""
    kept = _open_one(person, niggle_id)
    clean = {"area": clean_area, "pain": clean_pain, "started_on": clean_day, "step_down": lambda x: None if x is None else clean_day(x),
             "tolerance": lambda x: clean_tolerance(person, x), "under_18": bool, "floor": _clean_floor}
    if not changes or set(changes) - set(clean):
        raise NiggleError(f"Nothing to change there: {', '.join(sorted(set(changes) - set(clean))) or 'say what to change'}.")
    data = {k: clean[k](v) for k, v in changes.items()}
    now = int(time.time())
    if "floor" in data:
        data["floor_at"] = None if data["floor"] is None else kept["floor_at"] if kept["floor"] else now
    if not store.change_niggle(person, kept["id"], data, **({"checked_at": now} if "pain" in data else {})):
        raise NiggleError("That niggle isn't there.", "missing")
    return get(person, kept["id"])


def resolve(person: str, niggle_id: Any) -> dict[str, Any]:
    """The runner says it has gone: closed, and any stop or step-down with it."""
    kept = _open_one(person, niggle_id)
    if not store.change_niggle(person, kept["id"], {"step_down": None, "floor": None, "floor_at": None}, resolved_at=int(time.time())):
        raise NiggleError("That niggle isn't there.", "missing")
    return get(person, kept["id"])


def _open_one(person: str, niggle_id: Any) -> dict[str, Any]:
    kept = get(person, niggle_id)
    if kept["resolved_at"]:
        raise NiggleError("That niggle has gone already. Save a new one if it's back.", "missing")
    return kept


def _clean_floor(reason: Any) -> str | None:
    if reason is not None and reason not in FLOOR_REASONS:
        raise NiggleError("That isn't a reason to stop that Daash keeps.", "floor")
    return reason
