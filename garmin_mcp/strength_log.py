"""The strength log (Dec 28): the workouts a runner ticks set by set, kept with their account.

The native app and the web app each keep their own copy and work without a connection. This is
where the two meet: one call sends what changed on this device and answers with what changed
anywhere else since the device last asked.

    POST /app/api/strength/sync
    {"since": 12, "owner": "3f…", "changes": [{"id", "at", "workout": {…} | null}]}
    -> {"owner", "rev", "more", "workouts": [{"id", "at", "workout"}], "deleted": ["id"], "refused": ["id"]}

- Only finished workouts come here. The one in progress stays on the device it was started on.
- Every kept change takes the person's next number (`rev`); a device asks for what came after the
  last it saw, so a page is never missed and a retried send changes nothing.
- Two devices changing the same workout: the later change stays (`at`, the device's clock, never
  taken as later than the server's own). A deleted workout stays deleted.
- `owner` is an opaque word for the account. A device holding another account's workouts (signed
  out by an expired session, then signed in as someone else) is told so and nothing is written.
- The workout is encrypted like a coach note, and deleted with the account (store.forget_native).
  Nothing of it goes to analytics or the log, no exercise names included.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from datetime import date
from typing import Any, Mapping

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from . import app as app_mod
from . import store
from .server import mcp

CHANGES_MAX = 50           # in one call; the apps send the rest in the next
PAGE = 100                 # workouts in one answer
BODY_MAX = 2_000_000       # bytes
KEPT_MAX = 5000            # workouts a person: twelve years at one a day
EXERCISES_MAX, SETS_MAX = 60, 60
LOADS, MEASURES, FEELS = ("weight", "each", "body"), ("reps", "time"), ("easy", "right", "hard")
_ID = re.compile(r"[A-Za-z0-9_-]{1,40}")
MS_MIN, MS_MAX = 1_400_000_000_000, 4_100_000_000_000


class LogError(ValueError):
    """Why a call can't be read, in words."""


def owner_of(person: str) -> str:
    return hashlib.sha256(f"strength-log:{person}".encode()).hexdigest()[:16]


# -- reading a workout: every field named here, nothing else kept --------------------------

def _bad(what: str) -> LogError:
    return LogError(f"That workout isn't readable ({what}).")


def _text(value: Any, most: int, what: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > most:
        raise _bad(what)
    return value


def _maybe(value: Any, most: int, what: str) -> str | None:
    return None if value is None else _text(value, most, what)


def _number(value: Any, low: float, high: float, what: str) -> float | int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise _bad(what)
    return value


def _id(value: Any, what: str = "id") -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise _bad(what)
    return value


def _one_of(value: Any, allowed: tuple[str, ...], what: str) -> str:
    if value not in allowed:
        raise _bad(what)
    return value


def _list(value: Any, most: int, what: str) -> list[Mapping[str, Any]]:
    if not isinstance(value, list) or len(value) > most or not all(isinstance(x, dict) for x in value):
        raise _bad(what)
    return value


def _set(raw: Mapping[str, Any]) -> dict[str, Any]:
    kg = raw.get("kg")
    return {"id": _id(raw.get("id"), "set"), "kg": None if kg is None else _number(kg, 0, 1000, "weight"),
            "amount": _number(raw.get("amount"), 1, 9999, "count"),
            "doneAt": _number(raw.get("doneAt"), MS_MIN, MS_MAX, "set time")}


def _exercise(raw: Mapping[str, Any]) -> dict[str, Any]:
    rest = raw.get("rest")
    sets = [_set(s) for s in _list(raw.get("sets"), SETS_MAX, "sets")]
    if not sets:
        raise _bad("sets")
    return {"id": _id(raw.get("id"), "exercise"), "name": _text(raw.get("name"), 120, "exercise name"),
            "equipment": _maybe(raw.get("equipment"), 60, "equipment"), "load": _one_of(raw.get("load"), LOADS, "load"),
            "measure": _one_of(raw.get("measure"), MEASURES, "measure"), "perSide": raw.get("perSide") is True,
            "rest": None if rest is None else _number(rest, 0, 3600, "rest"),
            "note": _maybe(raw.get("note"), 400, "note"), "sets": sets, **({"added": True} if raw.get("added") is True else {}),
            **({"superset": _text(raw["superset"], 20, "superset")} if raw.get("superset") else {})}


def clean(raw: Any, wid: str) -> dict[str, Any]:
    """A finished workout as kept: the app's own shape (mobile/src/features/strength/model.ts), checked field by field."""
    if not isinstance(raw, dict) or raw.get("id") != wid:
        raise _bad("id")
    try:
        day = date.fromisoformat(raw["date"]).isoformat()
    except (KeyError, TypeError, ValueError):
        raise _bad("date") from None
    feel = raw.get("feel")
    return {"id": wid, "title": _text(raw.get("title"), 120, "name"), "date": day,
            "startedAt": _number(raw.get("startedAt"), MS_MIN, MS_MAX, "start"),
            # One still in progress has no end, and isn't for here.
            "endedAt": _number(raw.get("endedAt"), MS_MIN, MS_MAX, "end"),
            "clock": _number(raw.get("clock"), 0, 7 * 86400, "time"), "runningSince": None,
            "sessionId": _maybe(raw.get("sessionId"), 80, "session"),
            "defaultRest": _number(raw.get("defaultRest"), 0, 3600, "rest"), "rest": None,
            "exercises": [_exercise(e) for e in _list(raw.get("exercises"), EXERCISES_MAX, "exercises")],
            "feel": None if feel is None else _one_of(feel, FEELS, "feel")}


def read(body: Any) -> tuple[int, str | None, list[tuple[str, int, str | None]], list[str]]:
    """(since, owner, changes, refused), each change (id, at, the workout as JSON or None for a delete). A workout that
    can't be kept is refused by its id, so one never holds up the rest; a call that can't be read at all is a LogError."""
    if not isinstance(body, dict):
        raise LogError("That request wasn't readable.")
    since, owner, raw = body.get("since", 0), body.get("owner"), body.get("changes", [])
    if isinstance(since, bool) or not isinstance(since, int) or not 0 <= since < 2**53:
        raise LogError("That request wasn't readable (since).")
    if owner is not None and not isinstance(owner, str):
        raise LogError("That request wasn't readable (owner).")
    now = int(time.time() * 1000)
    changes, refused = [], []
    for c in _list(raw, CHANGES_MAX, "changes"):
        wid = _id(c.get("id"))
        try:
            at = min(int(_number(c.get("at"), MS_MIN, MS_MAX, "time of the change")), now)
            gone = "workout" in c and c["workout"] is None
            data = None if gone else json.dumps(clean(c.get("workout"), wid), separators=(",", ":"), ensure_ascii=False)
        except LogError:
            refused.append(wid)
            continue
        changes.append((wid, at, data))
    return since, owner, changes, refused


def sync(person: str, body: Any) -> dict[str, Any]:
    since, owner, changes, refused = read(body)
    mine = owner_of(person)
    if owner is not None and owner != mine:
        return {"owner": mine, "other": True}
    kept = store.sync_strength(person, since, changes, PAGE, KEPT_MAX)
    # `refused`: not kept, and sending the same again won't help (not readable, or the log is full).
    return {"owner": mine, **kept, "refused": refused + kept["refused"]}


@mcp.custom_route(app_mod.API_PREFIX + "strength/sync", methods=["POST"])
@app_mod._safe
async def api_sync(request: Request) -> Response:
    # Not app._json: it turns "5 km" to miles in every string, and a workout's name is the runner's own words.
    def answer(body: dict[str, Any], status: int = 200) -> JSONResponse:
        return JSONResponse(body, status_code=status, headers={"Cache-Control": "no-store"})

    from . import native

    person = await store.store_async(native._person)
    if not person:
        return answer({"error": "Sign in first."}, 401)
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > BODY_MAX:
        return answer({"error": "That's too much at once."}, 413)
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > BODY_MAX:
            return answer({"error": "That's too much at once."}, 413)
    try:
        said = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return answer({"error": "That request wasn't readable."}, 400)
    try:
        return answer(await store.store_async(sync, person, said))
    except LogError as exc:
        return answer({"error": str(exc)}, 400)
