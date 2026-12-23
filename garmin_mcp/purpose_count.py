"""How often a planned run says what it is for, and as what (Dec 23).

purpose.py shows nothing for a run it can't be sure about, so this counts how many that is. Once a
week for each person, the first time their plan is read, in a chat or the app: their runs in the next
two weeks, one `run_purposes` event for each kind with how many runs had it, and for each reason there
was none. PostHog gets those fixed words and a number. Never a run's name, date, distance or note.
"""

from __future__ import annotations

import logging
import threading
from collections import Counter
from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

from . import analytics, purpose, store, training_plan
from .bounded import BoundedDict

log = logging.getLogger(__name__)

DAYS = 14
NOTICE = "run_purposes"
# Who has been counted this week, so a read asks the database once a week and not every time.
_COUNTED: dict[str, str] = BoundedDict(20000)


def tally(result: Mapping[str, Any], workouts: Mapping[Any, Mapping[str, Any]], today: date) -> Counter[tuple[str, str | None]]:
    """(kind, why none) -> runs, for the runs still to come in the next two weeks of a get_plan answer.
    `workouts` are the ones read for it, by id; a run whose workout wasn't read is counted by its name."""
    from .app import _note

    first, last = today.isoformat(), (today + timedelta(days=DAYS - 1)).isoformat()
    found: Counter[tuple[str, str | None]] = Counter()
    for week in result.get("weeks") or []:
        for s in week.get("sessions") or []:
            if not first <= str(s.get("date") or "") <= last or str(s.get("status") or "").startswith("done"):
                continue
            workout = workouts.get(s.get("workout_id"))
            shape = training_plan.workout_shape(workout, timed=True)
            kind = purpose.label(s.get("name"), s.get("type"), sport=s.get("sport") or s.get("kind"),
                                 note=_note(workout), shape=shape)
            if kind:
                found[(kind, purpose.why_none(s.get("name"), s.get("type"), shape) if kind == "none" else None)] += 1
    return found


def _send(user_token: str, found: Counter[tuple[str, str | None]], week: str) -> None:
    try:
        user = store.get_user(user_token)
        if user is None:
            return
        subject = user.email_hash or user_token
        if not store.claim_notice(NOTICE, f"{analytics.distinct_id(subject)}:{week}"):
            return
        total = sum(found.values())
        analytics.capture_many(subject, [
            ("run_purposes", training_plan.drop_empty({"kind": kind, "why_none": why, "runs": n, "runs_total": total}), None)
            for (kind, why), n in sorted(found.items(), key=lambda x: (x[0][0], x[0][1] or ""))])
    except Exception:  # noqa: BLE001 - counting never touches the plan's answer
        log.warning("run purposes: not counted", exc_info=True)


def count(user_token: str | None, result: Mapping[str, Any], workouts: Mapping[Any, Mapping[str, Any]], today: date) -> None:
    """Count a plan just read. The database and PostHog wait their turn on a thread, not the answer."""
    if not analytics.KEY or not user_token or user_token == "local":
        return
    week = training_plan.monday_of(today).isoformat()
    if _COUNTED.get(user_token) == week:
        return
    try:
        found = tally(result, workouts, today)
    except Exception:  # noqa: BLE001 - as above
        log.warning("run purposes: not counted", exc_info=True)
        return
    if not found:
        return  # nothing planned yet: a plan made later this week still counts
    _COUNTED[user_token] = week
    threading.Thread(target=_send, args=(user_token, found, week), daemon=True).start()
