"""Workouts on an Intervals.icu-only account's training calendar (Dec 17).

Someone who signed up with Intervals.icu alone (intervals_signup.py) has no
Garmin calendar, but Intervals.icu has one, and it sends planned workouts on
to COROS, Garmin and Wahoo watches (and others where the person has turned
that on in Intervals.icu). So the workout tools keep working unchanged: the
tools build Garmin's workout shape as always, and IntervalsCalendar answers
the handful of Garmin calls they make, against Intervals.icu:

    upload_workout(payload)          kept in Daash (provider_items), a numeric id back
    get_workout_by_id / get_workouts read back from Daash, in Garmin's shape
    update_workout(id, payload)      Daash's copy, and every day it is on again
    delete_workout(id)               Daash's copy and the days it is on
    schedule_workout(id, day)        a WORKOUT event on Intervals.icu (upserted on external_id)
    unschedule_workout(event_id)     the event deleted
    get_scheduled_workouts(y, m)     the month's WORKOUT events, as Garmin's calendar items

The event carries the steps as Intervals.icu workout text (to_icu_text), which
Intervals.icu parses into the structured workout it sends to the watch. The
library stays in Daash, so Intervals.icu's own library is left alone and a
send costs one call. Anything else a tool asks of Garmin answers with the
plain sentence NotOnIntervals carries.

Writing to the calendar needs the CALENDAR:WRITE scope, asked for at sign-up
(SIGNUP_SCOPES). An account that signed up before it was asked gets a
sentence saying to sign in with Intervals.icu again (CalendarNotGranted).
"""

from __future__ import annotations

import calendar as month_days
import re
import secrets
import time
from typing import Any, Callable, Mapping

from .base import NotSupported

KIND = "workout"
NAME = "intervals"

# Garmin's sport keys (workouts.py) to Intervals.icu's activity types.
ICU_TYPES = {
    "running": "Run", "trail_running": "TrailRun", "treadmill_running": "Run",
    "cycling": "Ride", "indoor_cycling": "VirtualRide", "road_biking": "Ride",
    "mountain_biking": "MountainBikeRide", "swimming": "Swim", "lap_swimming": "Swim",
    "open_water_swimming": "OpenWaterSwim", "walking": "Walk", "hiking": "Hike",
    "strength_training": "WeightTraining", "yoga": "Yoga", "pilates": "Pilates",
    "mobility": "Workout", "cardio_training": "Workout", "hiit": "Workout",
}
GARMIN_SPORTS = {"Run": "running", "TrailRun": "running", "VirtualRun": "running", "Ride": "cycling",
                 "VirtualRide": "cycling", "GravelRide": "cycling", "MountainBikeRide": "cycling",
                 "Swim": "swimming", "OpenWaterSwim": "swimming", "Walk": "walking", "Hike": "hiking",
                 "WeightTraining": "strength_training", "Yoga": "yoga", "Pilates": "pilates"}

# What a lap-button step is planned as: Intervals.icu needs a time on every step
# (for the session's length and load), and "Press lap" makes the watch wait anyway.
LAP_ESTIMATE = {"warmup": 600, "cooldown": 600, "recovery": 120, "rest": 60, "interval": 300}
LABELS = {"warmup": "Warm up", "cooldown": "Cool down", "recovery": "Recovery", "rest": "Rest"}
INTENSITY = {"warmup": "warmup", "cooldown": "cooldown", "recovery": "rest", "rest": "rest"}
STROKES = {"free": "Freestyle", "backstroke": "Backstroke", "breaststroke": "Breaststroke",
           "fly": "Butterfly", "butterfly": "Butterfly", "im": "IM", "drill": "Drill"}
# A step label is free text on the step's line, but Intervals.icu reads numbers
# with units in it as the step's own ("100m" is 100 minutes). A label with a
# digit goes to the notes under the steps instead.
SAFE_LABEL = re.compile(r"[^\d\n]{1,60}")
EXTERNAL_ID = re.compile(r"daash-(\d+)-\d{4}-\d{2}-\d{2}")
MAX_WORKOUTS = 500

CALENDAR_NOT_GRANTED = ("Daash needs your permission to add workouts to your Intervals.icu calendar. Sign in "
                        "with Intervals.icu again from the Daash app and leave the calendar ticked, then ask "
                        "again.")
ZONES_NOT_ON_INTERVALS = ("Daash can't read heart-rate or power zones, or an FTP, from Intervals.icu yet. Give "
                          "heart rate in bpm (e.g. [140, 150] or {\"max\": 145}) and power in watts "
                          "(e.g. [240, 260]) instead.")


class CalendarNotGranted(NotSupported):
    """The person's grant doesn't cover writing to their calendar (signed up before Daash asked)."""

    def __init__(self) -> None:
        Exception.__init__(self, CALENDAR_NOT_GRANTED)
        self.provider = NAME
        self.capability = None


class ZonesNotOnIntervals(NotSupported):
    def __init__(self) -> None:
        Exception.__init__(self, ZONES_NOT_ON_INTERVALS)
        self.provider = NAME
        self.capability = None


# -- Garmin's workout shape to Intervals.icu workout text ----------------------------------------

def _clock(seconds: float) -> str:
    """90 -> 1:30, for a pace."""
    seconds = int(round(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def _duration(seconds: float) -> str:
    """900 -> 15m, 90 -> 1m30s, 5400 -> 1h30m."""
    seconds = max(1, int(round(seconds)))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return "".join(f"{v}{u}" for v, u in ((h, "h"), (m, "m"), (s, "s")) if v)


def _distance(meters: float, swim: bool) -> str:
    """1000 -> 1km, 1500 -> 1.5km, 400 -> 400mtr ("m" is minutes to Intervals.icu)."""
    meters = float(meters)
    if not swim and meters >= 1000:
        km = round(meters / 1000, 2)
        return f"{km:g}km"
    return f"{int(round(meters))}mtr"


def _key(value: Any, field: str) -> str:
    return str(value.get(field) or "") if isinstance(value, Mapping) else ""


def _target(step: Mapping[str, Any]) -> str:
    """The step's target as Intervals.icu writes it, or "" for none."""
    kind = _key(step.get("targetType"), "workoutTargetTypeKey")
    one, two = step.get("targetValueOne"), step.get("targetValueTwo")
    if not isinstance(one, (int, float)) or not isinstance(two, (int, float)) or one <= 0 or two <= 0:
        return ""
    low, high = sorted((float(one), float(two)))
    if kind == "pace.zone":  # metres per second; the faster pace first, as Intervals.icu writes a range
        return f"{_clock(1000 / high)}-{_clock(1000 / low)}/km Pace"
    if kind == "heart.rate.zone":
        return f"{int(round(low))}-{int(round(high))}bpm"
    if kind == "power.zone":
        return f"{int(round(low))}-{int(round(high))}w"
    return ""


def _step_line(step: Mapping[str, Any], swim: bool, notes: list[str], number: int) -> str:
    kind = _key(step.get("stepType"), "stepTypeKey") or "interval"
    end = _key(step.get("endCondition"), "conditionTypeKey")
    value = step.get("endConditionValue")
    words: list[str] = []
    if end == "distance" and isinstance(value, (int, float)) and value > 0:
        measure = _distance(value, swim)
    elif end == "time" and isinstance(value, (int, float)) and value > 0:
        measure = _duration(value)
    else:  # the lap button, or anything without a measure
        words.append("Press lap")
        measure = _duration(LAP_ESTIMATE.get(kind, 300))
    label = [LABELS.get(kind, "")]
    stroke = STROKES.get(_key(step.get("strokeType"), "strokeTypeKey"))
    if stroke:
        label.append(stroke)
    note = str(step.get("description") or "").strip()
    if note and SAFE_LABEL.fullmatch(note):
        label.append(note)
    elif note:
        notes.append(f"Step {number}: {note}")
    text = " ".join(w for w in label if w)
    if text:
        words.append(text)
    words.append(measure)
    target = _target(step)
    if target:
        words.append(target)
    if kind in INTENSITY:
        words.append(f"intensity={INTENSITY[kind]}")
    return "- " + " ".join(words)


def to_icu_text(payload: Mapping[str, Any]) -> str:
    """A Garmin workout payload (workouts.build_workout's to_dict()) as Intervals.icu workout text.

    Steps are "- " lines, a repeat is an "Nx" line with its steps under it,
    and the workout's description and any notes follow as plain text, which
    Intervals.icu keeps as it is.
    """
    swim = "swim" in _key(payload.get("sportType"), "sportTypeKey")
    lines: list[str] = []
    notes: list[str] = []
    number = 0
    for segment in payload.get("workoutSegments") or []:
        for step in (segment or {}).get("workoutSteps") or []:
            if not isinstance(step, Mapping):
                continue
            if step.get("type") == "RepeatGroupDTO" or _key(step.get("stepType"), "stepTypeKey") == "repeat":
                times = int(step.get("numberOfIterations") or step.get("endConditionValue") or 1)
                if lines:
                    lines.append("")
                lines.append(f"{times}x")
                for child in step.get("workoutSteps") or []:
                    if isinstance(child, Mapping):
                        number += 1
                        lines.append(_step_line(child, swim, notes, number))
                lines.append("")
            else:
                number += 1
                lines.append(_step_line(step, swim, notes, number))
    text = "\n".join(lines).strip()
    tail = [str(payload.get("description") or "").strip(), *notes]
    tail = [t for t in tail if t]
    if tail:
        text += "\n\n" + "\n".join(tail)
    return text


def icu_type(payload: Mapping[str, Any]) -> str:
    return ICU_TYPES.get(_key(payload.get("sportType"), "sportTypeKey"), "Workout")


def external_id(workout_id: int, day: str) -> str:
    """The event's id for this app: the same workout on the same day is the same event (upsert)."""
    return f"daash-{int(workout_id)}-{day}"


def workout_of(event: Mapping[str, Any]) -> int | None:
    match = EXTERNAL_ID.fullmatch(str(event.get("external_id") or ""))
    return int(match.group(1)) if match else None


# -- the Garmin-shaped client --------------------------------------------------------------------

class IntervalsCalendar:
    """The calls the workout tools make, for one Intervals.icu-only account.

    client is an IntervalsClient for the person (its _send writes); scope the
    grant's scopes; store the module with save/read/delete of provider items.
    """

    def __init__(self, client: Any, user_token: str, scope: str, store: Any,
                 now: Callable[[], float] = time.time) -> None:
        self._client = client
        self._who = user_token
        self._scope = scope or ""
        self._store = store
        self._now = now

    # Anything else a tool asks of Garmin.
    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        from .intervals import NotOnIntervals

        raise NotOnIntervals()

    unit_system = "metric"

    def get_heart_rate_zones(self) -> Any:
        raise ZonesNotOnIntervals()

    get_power_zones = get_cycling_ftp = get_heart_rate_zones

    # -- the library, kept in Daash --

    def _kept(self, workout_id: Any) -> dict[str, Any] | None:
        rows = self._store.provider_items(self._who, NAME, KIND, since=str(workout_id), until=str(workout_id))
        return rows[0] if rows else None

    def _keep(self, item: dict[str, Any]) -> None:
        self._store.save_provider_items(self._who, NAME, KIND, [(str(item["workoutId"]), item["created"], item)])

    def _shaped(self, item: Mapping[str, Any]) -> dict[str, Any]:
        return {**(item.get("payload") or {}), "workoutId": item["workoutId"],
                "createdDate": item.get("created_at"), "updateDate": item.get("updated_at")}

    def upload_workout(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        if len(self._store.provider_items(self._who, NAME, KIND, limit=MAX_WORKOUTS + 1)) > MAX_WORKOUTS:
            raise NotSupported(f"Daash keeps up to {MAX_WORKOUTS} workouts for an Intervals.icu account. "
                               "Delete some old ones first.")
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(self._now()))
        item = {"workoutId": 10 ** 11 + secrets.randbelow(9 * 10 ** 11),
                "payload": {k: v for k, v in payload.items() if k not in ("workoutId", "createdDate", "updateDate")},
                "created": int(self._now()), "created_at": stamp, "updated_at": stamp, "scheduled": {}}
        self._keep(item)
        return self._shaped(item)

    def get_workout_by_id(self, workout_id: Any) -> dict[str, Any] | None:
        item = self._kept(workout_id)
        return self._shaped(item) if item else None

    def get_workouts(self, start: int = 0, limit: int = 20) -> list[dict[str, Any]]:
        items = self._store.provider_items(self._who, NAME, KIND, limit=MAX_WORKOUTS + 1)
        items.sort(key=lambda i: i.get("updated_at") or "", reverse=True)
        return [self._shaped(i) for i in items[start:start + limit]]

    def update_workout(self, workout_id: Any, payload: Mapping[str, Any]) -> dict[str, Any]:
        item = self._kept(workout_id)
        if item is None:
            from ..session import GarminNotFound

            raise GarminNotFound(f"No workout {workout_id}.")
        item["payload"] = {k: v for k, v in payload.items() if k not in ("workoutId", "createdDate", "updateDate")}
        item["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(self._now()))
        # The days it is already on get the new version (the same external_id updates the event).
        today = time.strftime("%Y-%m-%d", time.gmtime(self._now() - 86400))
        ahead = sorted(d for d in item.get("scheduled") or {} if d >= today)
        if ahead:
            sent = self._send_events([self._event(item, d) for d in ahead])
            item["scheduled"].update({d: e for d, e in sent.items() if e is not None})
        self._keep(item)
        return self._shaped(item)

    def delete_workout(self, workout_id: Any) -> None:
        item = self._kept(workout_id)
        if item is None:
            return
        for event_id in (item.get("scheduled") or {}).values():
            self._delete_event(event_id)
        self._store.delete_provider_item(self._who, NAME, KIND, str(item["workoutId"]))

    def forwarding(self) -> dict[str, Any] | None:
        """Whether Intervals.icu sends planned workouts on to their watch (intervals.forwarding), or None."""
        from .intervals import forwarding_for

        return forwarding_for(self._client, self._scope, self._who, self._now)

    # -- the calendar, on Intervals.icu --

    def _writes(self) -> None:
        if not any(s.strip().startswith("CALENDAR:WRITE") for s in self._scope.split(",")):
            raise CalendarNotGranted()

    def _event(self, item: Mapping[str, Any], day: str) -> dict[str, Any]:
        payload = item.get("payload") or {}
        event = {"category": "WORKOUT", "start_date_local": f"{day}T00:00:00", "type": icu_type(payload),
                 "name": str(payload.get("workoutName") or "Workout")[:120],
                 "description": to_icu_text(payload), "external_id": external_id(item["workoutId"], day)}
        if isinstance(payload.get("estimatedDurationInSecs"), (int, float)):
            event["moving_time"] = int(payload["estimatedDurationInSecs"])
        return event

    def _send_events(self, events: list[dict[str, Any]]) -> dict[str, Any]:
        """Upsert events on their external_id; {day: event id}."""
        self._writes()
        rows = self._client.write("POST", "/api/v1/athlete/0/events/bulk", {"upsert": "true"}, events)
        out: dict[str, Any] = {e["start_date_local"][:10]: None for e in events}
        self.push_errors = []
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, Mapping) and row.get("id") is not None:
                out[str(row.get("start_date_local") or "")[:10]] = row["id"]
                # Intervals.icu's own attempt to send it on to the watch, when it has made one.
                self.push_errors += [str(e)[:200] for e in row.get("push_errors") or [] if e]
        return out

    def _delete_event(self, event_id: Any) -> bool:
        """Whether it was there to delete."""
        self._writes()
        return self._client.write("DELETE", f"/api/v1/athlete/0/events/{int(event_id)}", missing_ok=True) is not None

    def schedule_workout(self, workout_id: Any, day: str) -> dict[str, Any]:
        item = self._kept(workout_id)
        if item is None:
            from ..session import GarminNotFound

            raise GarminNotFound(f"No workout {workout_id}.")
        sent = self._send_events([self._event(item, day)])
        event_id = sent.get(day)
        if event_id is not None:
            item.setdefault("scheduled", {})[day] = event_id
            self._keep(item)
        return {"workoutScheduleId": event_id, "calendarDate": day, "workout": self._shaped(item),
                "pushErrors": list(getattr(self, "push_errors", []) or [])}

    def unschedule_workout(self, event_id: Any) -> None:
        if not self._delete_event(event_id):
            from ..session import GarminNotFound

            raise GarminNotFound(f"No calendar entry {event_id}.")
        for item in self._store.provider_items(self._who, NAME, KIND, limit=MAX_WORKOUTS + 1):
            days = {d: e for d, e in (item.get("scheduled") or {}).items() if str(e) != str(event_id)}
            if len(days) != len(item.get("scheduled") or {}):
                item["scheduled"] = days
                self._keep(item)

    def get_scheduled_workouts(self, year: int, month: int) -> dict[str, Any]:
        last = month_days.monthrange(int(year), int(month))[1]
        rows = self._client.events(f"{int(year):04d}-{int(month):02d}-01", f"{int(year):04d}-{int(month):02d}-{last:02d}")
        items = []
        for e in rows:
            if str(e.get("category") or "") != "WORKOUT":
                continue
            items.append({k: v for k, v in {
                "id": e.get("id"), "itemType": "workout", "date": str(e.get("start_date_local") or "")[:10],
                "title": e.get("name"), "workoutName": e.get("name"), "workoutId": workout_of(e),
                "sportTypeKey": GARMIN_SPORTS.get(str(e.get("type") or "")),
                "duration": e.get("moving_time"),
            }.items() if v is not None})
        return {"calendarItems": items}
