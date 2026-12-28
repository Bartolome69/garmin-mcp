"""The web app's page for a swim, a yoga class or any other activity that is not a run, a ride or strength (Dec 28).

It says what was recorded and nothing in running terms: no pace per km, no reps, no "Planned and run". Rides have
their own page (app._ride_payload) and strength its own (strength_watch). The phone app opens neither a swim nor the
rest, so it never asks for this.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping

from . import app as app_mod
from . import server as server_mod
from . import share as share_mod
from . import strength_watch, swimming, training_plan, units
from .formatting import drop_empty

LABELS = {"swim": "Swim", "yoga": "Yoga", "pilates": "Pilates", "hiit": "HIIT", "cardio": "Cardio"}
# Garmin can put a distance on these, from steps on the spot: it says nothing.
STILL = {"yoga", "pilates", "hiit", "cardio"}


def _distance(flat: Mapping[str, Any], kind: str, key: str) -> dict[str, str] | None:
    """How far: a swim in its pool's unit, as swimmers count it; anything else in the person's own."""
    metres = float(flat.get("distance") or 0)
    if metres <= 0 or kind in STILL:
        return None
    if kind == "swim":
        unit = _pool_unit(flat, key)
        return {"v": f"{round(metres / swimming.YARD_IN_METRES if unit == 'yd' else metres):,}", "l": unit}
    miles = units.unit() == "mi"
    return {"v": f"{round(metres / 1000 / (units.KM_PER_MI if miles else 1), 1):g}", "l": "mi" if miles else "km"}


def _pool_unit(flat: Mapping[str, Any], key: str) -> str:
    found = swimming.pool(flat) if swimming.is_pool(key) else None
    return found[1] if found else "m"


def stats(flat: Mapping[str, Any], kind: str, key: str) -> list[dict[str, str]]:
    """The figures Garmin recorded, none estimated."""
    seen = strength_watch.figures(flat)
    out = [_distance(flat, kind, key), {"v": app_mod._clock(seen["seconds"]), "l": "time"} if seen["seconds"] else None]
    if kind == "swim":
        unit = _pool_unit(flat, key)
        # On swimming time: rests at the wall left out.
        pace = swimming.pace_per_100(flat.get("distance"), flat.get("movingDuration") or flat.get("duration"), unit)
        out.append({"v": pace.split(" ")[0], "l": f"/100 {unit} avg"} if pace else None)
    out += [{"v": str(seen[k]), "l": label} for k, label in (("hr", "bpm avg"), ("max_hr", "bpm max"), ("calories", "calories")) if seen[k]]
    return [x for x in out if x]


async def payload(activity_id: int | str, flat: Mapping[str, Any], row: Mapping[str, Any] | None) -> dict[str, Any]:
    key = str((flat.get("activityType") or {}).get("typeKey") or "").lower()
    kind = training_plan.activity_kind(key)
    label = LABELS.get(kind) or key.replace("_", " ").strip().capitalize() or "Activity"
    try:
        device = await server_mod._device_name(flat)
    except Exception:  # noqa: BLE001 - "Garmin" alone is still a credit
        device = None
    try:
        started = datetime.fromisoformat(str(flat.get("startTimeLocal") or "").replace(" ", "T").split(".")[0])
    except ValueError:
        started = None
    day = started.date().isoformat() if started else None
    name = app_mod._display((row or {}).get("name") or flat.get("activityName") or label)
    figures = stats(flat, kind, key)
    far = next((f"{x['v']} {x['l']}" for x in figures if x["l"] in ("m", "yd", "km", "mi")), None)
    took = next((x["v"] for x in figures if x["l"] == "time"), None)
    verdict = f"{far} in {took}." if far and took else f"{took or far}." if took or far else None
    colour = {**app_mod._type("swim" if kind == "swim" else "other"), "type_label": label}
    return drop_empty({
        "activity_id": activity_id, "date": (row or {}).get("date") or day,
        "kicker": (f"{app_mod._short_date(started.date()).upper()} · {started:%H:%M} · " if started else "") + label.upper(),
        "name": name, **colour, "sport": kind, "verdict": verdict, "stats": figures,
        "effect": {"head": "Counts as done", "sub": "It's on the plan."} if row and row.get("status") != "logged" else
                  {"head": "Not on the plan", "sub": "Nothing on the plan changes."},
        "credit": share_mod.attribution(device), "assistant": app_mod.assistant(),
        "ask": app_mod._ask_links(f"Use Daash to look at my activity {activity_id} ({name}). How did it go?"),
        "coach": app_mod._coach(f"How did my {label.lower() if label != 'HIIT' else label} session{app_mod._on_day(day)} ({name}) go?",
                                activity_id=activity_id, date=day),
    })
