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
RACE_CATEGORIES = ("RACE_A", "RACE_B", "RACE_C")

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


def _exercise(step: Mapping[str, Any]) -> str | None:
    """'Squat 8 reps @ 40 kg', 'Plank 45s': one strength step as words, or None for a rest."""
    if _key(step.get("stepType"), "stepTypeKey") in ("rest", "recovery"):
        return None
    name = str(step.get("exerciseName") or step.get("category") or "Exercise").replace("_", " ").strip().capitalize()
    end, value = _key(step.get("endCondition"), "conditionTypeKey"), step.get("endConditionValue")
    words = [name]
    if end == "reps" and isinstance(value, (int, float)) and value > 0:
        words.append(f"{int(value)} reps")
    elif end == "time" and isinstance(value, (int, float)) and value > 0:
        words.append(_duration(value))
    weight, unit = step.get("weightValue"), step.get("weightUnit") if isinstance(step.get("weightUnit"), Mapping) else {}
    if isinstance(weight, (int, float)) and weight > 0:
        factor = float(unit.get("factor") or 1) or 1
        amount = weight / factor
        words.append(f"@ {amount:g} {'lb' if 'pound' in str(unit.get('unitKey') or '') else 'kg'}")
    note = str(step.get("description") or "").strip()
    return " ".join(words) + (f" ({note})" if note else "")


def _strength_text(payload: Mapping[str, Any]) -> str:
    """A strength workout as plain lines Intervals.icu keeps as they are (Dec 21: as step text it lost
    every exercise and read "3x Press lap 5m"). Intervals.icu has no exercise steps, so the session is
    a list to read: "3 sets: Squat 8 reps @ 40 kg, rest 1m30s"."""
    lines: list[str] = []
    for segment in payload.get("workoutSegments") or []:
        for step in (segment or {}).get("workoutSteps") or []:
            if not isinstance(step, Mapping):
                continue
            if step.get("type") == "RepeatGroupDTO" or _key(step.get("stepType"), "stepTypeKey") == "repeat":
                times = int(step.get("numberOfIterations") or step.get("endConditionValue") or 1)
                children = [c for c in step.get("workoutSteps") or [] if isinstance(c, Mapping)]
                work = [w for w in (_exercise(c) for c in children) if w]
                rests = [c for c in children if _key(c.get("stepType"), "stepTypeKey") in ("rest", "recovery")]
                rest = rests[0].get("endConditionValue") if rests else None
                if work:
                    lines.append(f"{times} sets: {', then '.join(work)}"
                                 + (f", rest {_duration(rest)}" if isinstance(rest, (int, float)) and rest > 0 else ""))
            else:
                one = _exercise(step)
                if one:
                    lines.append(one)
    tail = str(payload.get("description") or "").strip()
    return "\n".join(lines + ([""] + [tail] if tail else []))


def to_icu_text(payload: Mapping[str, Any]) -> str:
    """A Garmin workout payload (workouts.build_workout's to_dict()) as Intervals.icu workout text.

    Steps are "- " lines, a repeat is an "Nx" line with its steps under it,
    and the workout's description and any notes follow as plain text, which
    Intervals.icu keeps as it is.
    """
    if "strength" in _key(payload.get("sportType"), "sportTypeKey"):
        return _strength_text(payload)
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


# Garmin's zones are five, each from a floor; Intervals.icu keeps each zone's top. With no zones set
# there, they come from threshold heart rate (Friel's run zones) or max heart rate, as Garmin's do.
LTHR_FLOORS = (0.75, 0.85, 0.90, 0.95, 1.00)
MAX_HR_FLOORS = (0.50, 0.60, 0.70, 0.80, 0.90)


def garmin_hr_zones(settings: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """intervals.run_settings() as Garmin's heart-rate zones payload for running, or None."""
    if not settings:
        return None
    tops, lthr, top = settings.get("hr_zones") or [], settings.get("lthr"), settings.get("max_hr")
    if len(tops) >= 2:
        # Zone 1 starts well below its top: as far under it as zone 2 is wide, at least 15 bpm.
        floors = [max(60, tops[0] - max(15, tops[1] - tops[0]))] + [t + 1 for t in tops[:-1]]
        top = top or tops[-1]
    elif lthr:
        floors = [round(lthr * f) for f in LTHR_FLOORS]
    elif top:
        floors = [round(top * f) for f in MAX_HR_FLOORS]
    else:
        return None
    row: dict[str, Any] = {"sport": "RUNNING", "trainingMethod": "LACTATE_THRESHOLD" if lthr and len(tops) < 2 else "",
                           "maxHeartRateUsed": top, "lactateThresholdHeartRateUsed": lthr}
    row.update({f"zone{i}Floor": f for i, f in enumerate(floors, start=1)})
    return {"zones": [row]}


def external_id(workout_id: int, day: str) -> str:
    """The event's id for this app: the same workout on the same day is the same event (upsert)."""
    return f"daash-{int(workout_id)}-{day}"


def workout_of(event: Mapping[str, Any]) -> int | None:
    match = EXTERNAL_ID.fullmatch(str(event.get("external_id") or ""))
    return int(match.group(1)) if match else None


# -- the Garmin-shaped client --------------------------------------------------------------------


def garmin_activity(a: Mapping[str, Any]) -> dict[str, Any]:
    """One Intervals.icu activity in Garmin Connect's activity-list shape (what the plan code reads)."""
    distance = a.get("distance") or a.get("icu_distance")
    moving = a.get("moving_time")
    elapsed = a.get("elapsed_time") or moving
    out = {
        "activityId": a.get("id"),
        "activityName": a.get("name"),
        "activityType": {"typeKey": GARMIN_SPORTS.get(str(a.get("type") or ""), str(a.get("type") or "other").lower())},
        "startTimeLocal": str(a.get("start_date_local") or "").replace("T", " ")[:19] or None,
        "distance": distance,
        "duration": elapsed,
        "movingDuration": moving,
        "averageSpeed": (distance / moving) if isinstance(distance, (int, float)) and moving else a.get("average_speed"),
        "averageHR": a.get("average_heartrate"),
        "maxHR": a.get("max_heartrate"),
        "calories": a.get("calories"),
        "elevationGain": a.get("total_elevation_gain"),
        "deviceName": a.get("device_name"),
        "provider": "intervals",
    }
    return {k: v for k, v in out.items() if v is not None}


# A month of calendar entries, kept two minutes per person: one plan read asks for about fourteen
# months, twice (sessions, then races), and the app's Today and Plan read it together (Dec 19).
# Any write through Daash drops the person's months.
MONTH_MEMORY = 120
_MONTHS: dict[tuple[str, int, int], tuple[float, list[dict[str, Any]]]] = {}


# One activity with its intervals, kept a minute: the run screen reads its summary and laps apart.
ACTIVITY_MEMORY = 60
_ACTIVITIES: dict[tuple[str, str], tuple[float, Any]] = {}


def forget_months(who: str) -> None:
    for key in [k for k in _MONTHS if k[0] == who]:
        _MONTHS.pop(key, None)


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
        """Their running heart-rate zones from Intervals.icu, in Garmin's shape (zones.heart_rate reads
        it), so a "z4" step becomes their own bpm (Dec 21: the app's plan builder writes zones for
        anyone without race predictions, and every such plan was turned away)."""
        shaped = garmin_hr_zones(self.run_settings())
        if not shaped:
            raise ZonesNotOnIntervals()
        return shaped

    def get_power_zones(self) -> Any:
        raise ZonesNotOnIntervals()

    get_cycling_ftp = get_power_zones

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

    def run_settings(self) -> dict[str, Any] | None:
        """Their running settings on Intervals.icu (intervals.run_settings): threshold pace, threshold
        heart rate, zones. None without SETTINGS:READ or when there are none."""
        from .intervals import settings_for

        return settings_for(self._client, self._scope, self._who, self._now)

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
        forget_months(self._who)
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
        forget_months(self._who)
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

    # -- runs, Garmin-shaped, so the plan card and the app's Today and Plan read them (Dec 19) --

    def get_activities_by_date(self, start: str, end: str | None = None, *_: Any) -> list[dict[str, Any]]:
        """Intervals.icu's activities between two days, as Garmin Connect's list has them, newest first.

        Strava stubs (no figures) are left out. The id stays Intervals.icu's ("i" and digits), which
        get_activity_details reads."""
        from datetime import date as date_cls

        from . import intervals as intervals_mod

        first = date_cls.fromisoformat(str(start)[:10])
        last = date_cls.fromisoformat(str(end)[:10]) if end else date_cls.today()
        rows = self._client.activities(first, last)
        return [garmin_activity(a) for a in rows if not intervals_mod.is_stub(a)]

    def _one(self, activity_id: Any) -> dict[str, Any]:
        """One activity with its intervals, kept a minute so the run screen's two reads ask once."""
        from . import intervals as intervals_mod

        key = (self._who, str(activity_id))
        kept = _ACTIVITIES.get(key)
        if kept and self._now() - kept[0] < ACTIVITY_MEMORY:
            row = kept[1]
        else:
            row = self._client.activity(str(activity_id))
            if len(_ACTIVITIES) > 500:
                _ACTIVITIES.clear()
            _ACTIVITIES[key] = (self._now(), row)
        if not isinstance(row, dict) or intervals_mod.is_stub(row):
            raise LookupError(f"No Intervals.icu activity {activity_id!r}.")
        return row

    def get_activity(self, activity_id: Any) -> dict[str, Any]:
        """The run screen's summary read, in Garmin's detail shape (summaryDTO, activityTypeDTO)."""
        flat = garmin_activity(self._one(activity_id))
        summary = {k: flat[k] for k in ("startTimeLocal", "distance", "duration", "movingDuration", "averageSpeed",
                                         "averageHR", "maxHR", "calories", "elevationGain") if k in flat}
        return {"activityId": flat.get("activityId"), "activityName": flat.get("activityName"),
                "summaryDTO": summary, "activityTypeDTO": flat.get("activityType") or {},
                "deviceName": flat.get("deviceName"), "provider": "intervals"}

    def get_activity_splits(self, activity_id: Any) -> dict[str, Any]:
        """Its laps (or Intervals.icu's detected intervals) as Garmin's lapDTOs; the run screen's main read."""
        from .intervals import RIDES, steps_per_minute, summarise_activity

        row = self._one(activity_id)
        ride = summarise_activity(row).get("type") in RIDES
        laps = []
        # No laps or detected intervals: the whole run as one lap, so the screen still has its figures.
        for lap in row.get("icu_intervals") or [row]:
            if not isinstance(lap, dict):
                continue
            distance = lap.get("distance")
            moving = lap.get("moving_time") or lap.get("elapsed_time")
            laps.append({k: v for k, v in {
                "distance": distance, "duration": lap.get("elapsed_time") or moving, "movingDuration": moving,
                "averageSpeed": (distance / moving) if isinstance(distance, (int, float)) and moving else None,
                "averageHR": lap.get("average_heartrate"), "maxHR": lap.get("max_heartrate"),
                "averageRunCadence": None if ride else steps_per_minute(lap.get("average_cadence")),
                "averageBikingCadenceInRevPerMinute": lap.get("average_cadence") if ride else None,
                "intensityType": {"WORK": "ACTIVE", "RECOVERY": "RECOVERY"}.get(str(lap.get("type") or "").upper(), "ACTIVE"),
            }.items() if v is not None})
        return {"lapDTOs": laps}

    def get_scheduled_workouts(self, year: int, month: int) -> dict[str, Any]:
        last = month_days.monthrange(int(year), int(month))[1]
        key = (self._who, int(year), int(month))
        kept = _MONTHS.get(key)
        if kept and self._now() - kept[0] < MONTH_MEMORY:
            rows = kept[1]
        else:
            rows = self._client.events(f"{int(year):04d}-{int(month):02d}-01",
                                       f"{int(year):04d}-{int(month):02d}-{last:02d}")
            if len(_MONTHS) > 5000:
                _MONTHS.clear()
            _MONTHS[key] = (self._now(), rows)
        items = []
        for e in rows:
            category = str(e.get("category") or "")
            if category in RACE_CATEGORIES:
                # Dec 21: races on the Intervals.icu calendar, as Garmin's calendar has its events: the
                # plan builder's races, the plan card's goal and Coach's "a race ahead" read them. An A race
                # is the main one (Garmin's primary event). No sport here: a race is never a session.
                metres = e.get("distance") or e.get("distance_target")
                items.append({k: v for k, v in {
                    "id": e.get("id"), "itemType": "race", "isRace": True,
                    "date": str(e.get("start_date_local") or "")[:10], "title": e.get("name") or "Race",
                    "distance": metres if isinstance(metres, (int, float)) and metres > 0 else None,
                    "primaryEvent": category == "RACE_A" or None,
                }.items() if v is not None})
                continue
            if category != "WORKOUT":
                continue
            items.append({k: v for k, v in {
                "id": e.get("id"), "itemType": "workout", "date": str(e.get("start_date_local") or "")[:10],
                "title": e.get("name"), "workoutName": e.get("name"), "workoutId": workout_of(e),
                "sportTypeKey": GARMIN_SPORTS.get(str(e.get("type") or "")),
                "duration": e.get("moving_time"),
            }.items() if v is not None})
        return {"calendarItems": items}
