"""A strength session as the watch recorded it, for the apps (Dec 28).

A strength session can be known three ways, and each reads as one finished workout:
- Logged set by set in the app, with a watch running beside it: the app's sets, and the watch's heart rate and
  calories. The app asks for its day's recordings (GET /app/api/strength/watch) and joins the one that overlaps.
- Recorded on the watch with its sets: the same page, drawn from Garmin's exercises, reps and weights.
- A free strength activity on the watch, with no sets: its time and heart rate, and the planned session's exercises
  for the app to add the sets from.
What was logged in the app is the runner's own word, so the apps draw it wherever both have sets.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any, Mapping

from starlette.requests import Request
from starlette.responses import Response

from . import app as app_mod
from . import clock, strength, training_plan
from . import server as server_mod
from . import share as share_mod
from .formatting import drop_empty
from .server import mcp

# What a watch calls an exercise it couldn't tell.
UNNAMED = {"unknown", "unnamed exercise"}


def is_strength(flat: Mapping[str, Any]) -> bool:
    return training_plan.activity_kind((flat.get("activityType") or {}).get("typeKey")) == "strength"


def _started_ms(flat: Mapping[str, Any]) -> int | None:
    """When it started, as a moment: Garmin's UTC start, else its local one on the person's clock."""
    for key, zone in (("startTimeGMT", timezone.utc), ("startTimeLocal", clock.zone())):
        try:
            at = datetime.fromisoformat(str(flat.get(key) or "").replace("T", " ")[:19])
        except ValueError:
            continue
        if zone:
            return int(at.replace(tzinfo=zone).timestamp() * 1000)
    return None


def figures(flat: Mapping[str, Any]) -> dict[str, Any]:
    """What the watch measured, whatever was logged: when, how long, heart rate and calories."""
    def whole(key: str) -> int | None:
        value = flat.get(key)
        return round(value) if isinstance(value, (int, float)) and value > 0 else None

    return {"started_at": _started_ms(flat), "seconds": whole("duration") or whole("elapsedDuration"),
            "hr": whole("averageHR"), "max_hr": whole("maxHR"), "calories": whole("calories")}


def lifted(payload: Any) -> list[dict[str, Any]]:
    """The exercises the watch recorded, with their sets. A free activity still has one "set" in Garmin, an unknown
    exercise as long as the whole session: that is no sets at all."""
    found = (strength.sets(payload) or {}).get("exercises") or []
    exercises = [{"exercise": "Unnamed exercise" if e["exercise"].lower() in UNNAMED else e["exercise"],
                  "sets": [s for s in e["sets"] if s.get("reps") or s.get("seconds")]} for e in found]
    exercises = [e for e in exercises if e["sets"]]
    if all(e["exercise"] == "Unnamed exercise" for e in exercises) and sum(len(e["sets"]) for e in exercises) < 2:
        return []
    return exercises


async def payload(activity_id: int | str, activity: Mapping[str, Any], row: Mapping[str, Any] | None) -> dict[str, Any]:
    """The finished page of a strength activity. row: the plan's session it was matched to."""
    flat = server_mod._flat_activity(dict(activity))
    try:
        sets = lifted(await server_mod._call(lambda c: c.get_activity_exercise_sets(activity_id)))
    except Exception:  # noqa: BLE001 - its time and heart rate read without them
        sets = []
    try:
        device = await server_mod._device_name(flat)
    except Exception:  # noqa: BLE001 - "Garmin" alone is still a credit
        device = None
    started = None
    try:
        started = datetime.fromisoformat(str(flat.get("startTimeLocal") or "").replace(" ", "T").split(".")[0])
    except ValueError:
        pass
    planned = row if row and row.get("status") != "logged" and row.get("schedule_id") else None
    plan = None
    if planned:
        try:
            workout = await app_mod._workout(planned.get("workout_id"))
            card = training_plan.session_card(await server_mod.get_plan(), planned["date"], clock.today().isoformat(), workout) if workout else {}
            steps = app_mod._strength_steps(card.get("steps"))
        except Exception:  # noqa: BLE001 - the session is still named without its exercises
            steps = []
        plan = {"session_id": f"g{planned['schedule_id']}", "title": app_mod._display(planned.get("name")), "steps": steps}
    name = (plan or {}).get("title") or app_mod._display(flat.get("activityName") or "Strength workout")
    day = started.date() if started else None
    when = f"{app_mod._short_date(day)} · {started:%H:%M}" if started else None
    # "strength" is always sent, its figures null where the watch had none: the apps tell the page by it.
    return {**drop_empty({"activity_id": activity_id, "date": day.isoformat() if day else None, "when": when,
                          "kicker": f"Strength · {when}" if when else "Strength", "name": name, **app_mod._type("strength"),
                          "credit": share_mod.attribution(device), "assistant": app_mod.assistant()}),
            "strength": {**figures(flat), "exercises": sets, "plan": plan}}


async def day_payload(day: date) -> dict[str, Any]:
    """The strength recordings of a day, for the workouts logged on it."""
    from . import native

    rows = [a for a in await native._activities(day, day)
            if strength.is_strength((a.get("activityType") or {}).get("typeKey"))]
    out = []
    for a in rows:
        try:
            device = await server_mod._device_name({**a, "metadataDTO": {
                "manufacturer": a.get("manufacturer"), "deviceMetaDataDTO": {"deviceId": a.get("deviceId")}}})
        except Exception:  # noqa: BLE001 - "Garmin" alone is still a credit
            device = None
        out.append({"activity_id": a.get("activityId"), **figures(a), "credit": share_mod.attribution(device)})
    return {"activities": out}


@mcp.custom_route(app_mod.API_PREFIX + "strength/watch", methods=["GET"])
@app_mod._safe
async def api_watch(request: Request) -> Response:
    raw = str(request.query_params.get("date") or "")
    try:
        day = date.fromisoformat(raw) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw) else None
    except ValueError:
        day = None
    if not day:
        return app_mod._json({"error": "A date, YYYY-MM-DD."}, 400)
    return app_mod._json(await day_payload(day))
