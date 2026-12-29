"""How a run felt (Dec 18): the runner's own word for one recorded run, and an optional line.

Stride waits a few minutes after a session so the athlete can add how it felt before its insight is
written, and reads what they said. Daash's Coach had no way to hear it: a run review read pace and
heart rate only. This is the smallest version of that input:

- four levels, Easy, OK, Hard and Very hard, and one optional line of at most 140 characters;
- kept per person and recorded run (store.run_feel), the line encrypted like a coach note, deleted
  with the account (store.forget_chat);
- given from the native run screen and from the Coach under a run review
  (POST /app/api/chat/feel), and read into the run review block and the weekly review block as
  "Runner's feel: hard. Note: ..." so the review and later answers take it into account.

It is an observation from the runner, never a diagnosis. The Coach's pain rule still holds: a line
that mentions pain gets a physio named as the person to look at it and a question (how bad, since when), and
the coach can offer to keep a lasting detail (a niggle) as a coach note through its usual Save card.
Nothing here runs a model, nothing is kept in memory between requests, and nothing of what was said
goes to analytics: only the level and whether there was a line.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from . import store

LEVELS = ("easy", "ok", "hard", "very_hard")
WORDS = {"easy": "easy", "ok": "OK", "hard": "hard", "very_hard": "very hard"}
NOTE_MAX = 140


class FeelError(ValueError):
    """Why a feel can't be kept, with a code the app reads: level, too_long, activity."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


def clean_note(note: Any) -> str | None:
    """The line as kept: on one line, trimmed; empty is none. Longer than 140 characters is refused, never cut."""
    said = re.sub(r"\s+", " ", str(note or "")).strip()
    if not said:
        return None
    if len(said) > NOTE_MAX:
        raise FeelError(f"Keep it to {NOTE_MAX} characters.", "too_long")
    return said


def activity_of(value: Any) -> int:
    if isinstance(value, bool):
        raise FeelError("Which run?", "activity")
    text = str(value or "").strip()
    if not (text.isascii() and text.isdigit() and 0 < len(text) <= 15):
        raise FeelError("Which run?", "activity")
    return int(text)


def save(person: str, activity_id: Any, level: Any, note: Any = None) -> dict[str, Any]:
    """Keep how a run felt; returns what was kept. Raises FeelError for a level or line it can't keep."""
    aid = activity_of(activity_id)
    lvl = str(level or "").strip().lower()
    if lvl not in LEVELS:
        raise FeelError("Pick Easy, OK, Hard or Very hard.", "level")
    line = clean_note(note)
    store.set_run_feel(person, aid, lvl, line)
    return {"activity_id": aid, "level": lvl, "note": line}


def get(person: str | None, activity_id: Any) -> dict[str, Any] | None:
    if not person:
        return None
    try:
        aid = activity_of(activity_id)
    except FeelError:
        return None
    found = store.run_feels(person, [aid]).get(aid)
    return {"activity_id": aid, "level": found["level"], "note": found["note"]} if found else None


def for_runs(person: str | None, activity_ids: Iterable[Any]) -> dict[int, dict[str, Any]]:
    """How these runs felt, by activity id; {} when nothing was said or it can't be read."""
    if not person:
        return {}
    try:
        return store.run_feels(person, list(activity_ids))
    except Exception:  # noqa: BLE001 - a review goes on without it
        return {}


def line(feel: Mapping[str, Any] | None) -> str:
    """The line for a review block: "Runner's feel: hard. Note: left calf tight from 5 km." Nothing when none."""
    if not feel or feel.get("level") not in LEVELS:
        return ""
    out = f"Runner's feel: {WORDS[feel['level']]}."
    if feel.get("note"):
        out += f" Note, in their words: {feel['note']}"
    return out


def event(feel: Mapping[str, Any], where: str) -> dict[str, Any]:
    """coach_feel_saved's properties: the level, whether there was a line and where it was given. Never the line."""
    return {"level": feel.get("level"), "has_note": bool(feel.get("note")), "where": where}


# Told to the model with a review that has the runner's feel in it.
PROMPT = ("The block may hold the runner's own feel for the run (\"Runner's feel\") and a line in their words. Take it "
          "into account as what they said, next to the numbers: say plainly when it agrees or doesn't with what the numbers "
          "show, as an observation, never why. If their line mentions pain or a niggle, keep the pain rule: one short "
          "line saying a physio is the person to look at it (never a GP), and one question, how bad it is out of ten and when "
          "it started, unless they said; no treatment advice, and never diagnose or say what caused it. If it is a lasting detail worth remembering (a niggle, a shoe that "
          "rubs), offer to keep it as a note with update_coach_notes; they Save it on a card.")
