"""Does this estimate feel right? The runner's own answer under Goal confidence, and an optional reason.

Three answers: too fast, about right, too slow. Each is kept with the estimate it was about, in one encrypted row a
person (store.confidence_note, kind "feel"), capped here and deleted with the account. It's an opinion, not a result:
it never moves an estimate, never reaches the Coach, and nothing about it goes to analytics.

To read them, where the database and its key are (people's own words: keep the output off anything public):

    fly ssh console -a garmin-mcp-1b4387 -C "python -m garmin_mcp.confidence_feel"
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date, timedelta
from typing import Any, Iterable, Mapping

from . import store

ANSWERS = {"too_fast": "Too fast", "about_right": "About right", "too_slow": "Too slow"}
QUESTION = "Does this estimate feel right?"
WHY = "What makes you say that? (optional)"
NOTE = "Saved with this estimate, so I can improve how it's worked out. I may read it. It won't change your estimate."
WHY_MAX = 280
ASK_AGAIN_DAYS = 28     # an answer stands this long for a race, then it's asked again
KEEP = 12
KIND = "feel"


class FeelError(ValueError):
    """Why an answer can't be kept, in words for the screen."""


def _kept(person: str) -> list[dict[str, Any]]:
    try:
        found = json.loads(store.confidence_note(person, KIND) or "{}")
    except ValueError:
        return []
    return [r for r in found.get("said") or [] if isinstance(r, dict) and r.get("answer") in ANSWERS] if isinstance(found, dict) else []


def _stands(row: Mapping[str, Any], race: Mapping[str, Any], today: date) -> bool:
    return (row.get("date") == race.get("date") and row.get("km") == race.get("km")
            and str(row.get("at") or "") > (today - timedelta(days=ASK_AGAIN_DAYS)).isoformat())


def view(kept: Iterable[Mapping[str, Any]], answer: Mapping[str, Any], today: date) -> dict[str, Any] | None:
    """The question for this screen and what they've said, or None where there's no estimate to ask about."""
    if answer.get("state") != "ok" or not answer.get("estimate"):
        return None
    said = next((r for r in reversed(list(kept)) if _stands(r, answer["race"], today)), None)
    return _view(said)


def _view(said: Mapping[str, Any] | None) -> dict[str, Any]:
    return {"question": QUESTION, "options": [{"key": k, "label": v} for k, v in ANSWERS.items()], "said": said["answer"] if said else None,
            "why": said.get("why") if said else None, "why_label": WHY, "why_max": WHY_MAX, "note": NOTE}


def for_screen(person: str, answer: Mapping[str, Any], today: date) -> dict[str, Any] | None:
    return view(_kept(person), answer, today)


def save(person: str, answer: Any, why: Any, today: date) -> dict[str, Any]:
    """Keep an answer beside the estimate they were last shown, and return the question as it now stands."""
    from . import confidence_history

    if answer not in ANSWERS:
        raise FeelError("Pick too fast, about right or too slow.")
    line = re.sub(r"\s+", " ", why if isinstance(why, str) else "").strip()
    if len(line) > WHY_MAX:
        raise FeelError(f"Keep it to {WHY_MAX} characters.")
    # The screen keeps this week's estimate each time it's drawn, so the last one is what they were looking at.
    shown = next(iter(confidence_history.weeks(person)[-1:]), None)
    if not shown or shown.get("date", "") < today.isoformat() or shown["week"] < (today - timedelta(days=14)).isoformat():
        raise FeelError("There's no estimate to answer about just now. Open Goal confidence again.")
    row = {"at": today.isoformat(), "answer": answer, "why": line or None,
           **{k: shown.get(k) for k in ("date", "km", "seconds", "low", "high", "score", "band", "target", "v")}}
    rows = [r for r in _kept(person) if not _stands(r, row, today)]
    store.save_confidence_note(person, KIND, json.dumps({"said": [*rows, row][-KEEP:]}, separators=(",", ":")))
    return _view(row)


def report(rows: Iterable[Mapping[str, Any]]) -> str:
    """Every answer kept: counts by distance and by engine version, then the reasons, with no one's name."""
    from .goal_confidence import distance_words, finish_time

    rows = sorted(rows, key=lambda r: r["at"])
    out = [f"Does this estimate feel right? {len(rows)} answer{'' if len(rows) == 1 else 's'}", ""]
    for title, key in (("By distance", lambda r: distance_words(r.get("km")) or "?"), ("By engine version", lambda r: f"version {r.get('v')}")):
        out.append(f"{title:<20}" + "".join(f"{v:>13}" for v in ANSWERS.values()))
        for group in sorted({key(r) for r in rows}):
            out.append(f"  {group:<18}" + "".join(f"{sum(1 for r in rows if key(r) == group and r['answer'] == a):>13}" for a in ANSWERS))
        out.append("")
    out.append("Reasons")
    for r in rows:
        if r.get("why"):
            out.append(f"  {r['at']}  {ANSWERS[r['answer']]}, {distance_words(r.get('km')) or '?'}, estimate {finish_time(r['seconds'])}: {r['why']}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdout.write(report(r for person in store.confidence_people(KIND) for r in _kept(person)))
