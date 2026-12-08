"""Shaping for the grouped tools on the password route (Nov 30).

Everything here is a pure function of what Garmin returned, so each can be
tried with canned answers, including the ones where Garmin sends nothing:
a device that doesn't record SpO2 or an account with no weigh-ins is an
answer ("not available on your device or account"), never an error.

The tools themselves (what they read, and from whom) are in extended_tools.py.
"""

from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable, Mapping

from . import clock, day_ranges, heart, metrics, recovery
from .day_ranges import MAX_DAYS
from .formatting import DateError, drop_empty, duration, first_present, km, parse_date, rounded

# Per-day reads (one Garmin request a day) cover at most this many days; the
# ranges Garmin answers in one request cover MAX_DAYS.
PER_DAY_MAX = 31
# The reads that make up a body answer, a day each.
HYDRATION_DAYS = 14
MAX_GEAR_LOOKUPS = 25


def not_available(what: str, why: str = "") -> dict[str, Any]:
    """The answer when Garmin has nothing for this: said plainly, not an error."""
    return {
        "available": False,
        "note": f"{what} isn't available on this device or account"
                + (f" ({why})" if why else "")
                + ". Garmin returned no data for it, so say that rather than guessing.",
    }


def _n(value: Any, places: int = 0) -> Any:
    """A number, rounded; None for anything else (bools, strings, missing)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return rounded(value, places) if places else int(round(value))


def _pos(value: Any, places: int = 0) -> Any:
    """A reading Garmin means: its -1 and -2 mean no reading."""
    n = _n(value, places)
    return n if n is not None and n >= 0 else None


# ------------------------------------------------------------------ date ranges


def span(start_date: Any, end_date: Any, limit: int = MAX_DAYS) -> list[str]:
    """The days asked for, oldest first; nothing given is today, more than limit is refused."""
    days = day_ranges.days_between(start_date, end_date, None)
    if len(days) > limit:
        raise DateError(
            f"That range is {len(days)} days; this reads at most {limit} at a time. "
            f"Ask for the last {limit} days, or split it into ranges of {limit}.")
    return days


# --------------------------------------------------------------- health metrics

HEALTH_METRICS = ("hrv", "body_battery", "stress", "spo2", "respiration", "all_day_hr")
# Metrics Garmin answers for a whole range in one request.
RANGE_METRICS = {"hrv", "body_battery"}


def hrv_rows(raw: Any) -> dict[str, dict[str, Any]]:
    rows = raw.get("hrvSummaries") if isinstance(raw, Mapping) else raw
    out: dict[str, dict[str, Any]] = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, Mapping) or not str(row.get("calendarDate") or "")[:10]:
            continue
        band = row.get("baseline") or {}
        low, high = _n(band.get("balancedLow")), _n(band.get("balancedUpper"))
        out[str(row["calendarDate"])[:10]] = drop_empty({
            "last_night_ms": _n(row.get("lastNightAvg")),
            "weekly_avg_ms": _n(row.get("weeklyAvg")),
            "peak_5min_ms": _n(row.get("lastNight5MinHigh")),
            "balanced_range_ms": [low, high] if low is not None and high is not None else None,
            "status": metrics._phrase(row.get("status")),
        })
    return out


def battery_rows(raw: Any) -> dict[str, dict[str, Any]]:
    return {d: drop_empty({"highest": _n(v.get("peak")), "lowest": _n(v.get("low")),
                           "charged": _n(v.get("charged")), "drained": _n(v.get("drained"))})
            for d, v in recovery.battery_by_day(raw).items()}


def stress_row(raw: Any) -> dict[str, Any]:
    """Average and worst, and the minutes spent resting, low, medium and high (samples are 3 minutes apart)."""
    if not isinstance(raw, Mapping):
        return {}
    levels = [s[1] for s in raw.get("stressValuesArray") or []
              if isinstance(s, (list, tuple)) and len(s) >= 2 and isinstance(s[1], (int, float)) and s[1] >= 0]
    bands = {"rest_min": 0, "low_min": 0, "medium_min": 0, "high_min": 0}
    for level in levels:
        bands["rest_min" if level <= 25 else "low_min" if level <= 50 else "medium_min" if level <= 75 else "high_min"] += 3
    return drop_empty({"avg": _pos(raw.get("avgStressLevel")), "max": _pos(raw.get("maxStressLevel")),
                       **(bands if levels else {})})


def spo2_row(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        return {}
    return drop_empty({
        "avg": _pos(raw.get("averageSpO2"), 1), "lowest": _pos(raw.get("lowestSpO2")),
        "latest": _pos(raw.get("latestSpO2")), "sleep_avg": _pos(raw.get("avgSleepSpO2"), 1),
        "seven_day_avg": _pos(raw.get("lastSevenDaysAvgSpO2"), 1),
    })


def respiration_row(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        return {}
    return drop_empty({
        "waking_avg": _pos(raw.get("avgWakingRespirationValue"), 1),
        "sleep_avg": _pos(raw.get("avgSleepRespirationValue"), 1),
        "lowest": _pos(raw.get("lowestRespirationValue"), 1),
        "highest": _pos(raw.get("highestRespirationValue"), 1),
    })


def heart_row(raw: Any, hourly: bool = False) -> dict[str, Any]:
    """The day's resting, lowest and highest heart rate; for one day, an average for each hour too."""
    if not isinstance(raw, Mapping):
        return {}
    row = {"resting_bpm": _pos(raw.get("restingHeartRate")), "lowest_bpm": _pos(raw.get("minHeartRate")),
           "highest_bpm": _pos(raw.get("maxHeartRate")),
           "seven_day_resting_bpm": _pos(raw.get("lastSevenDaysAvgRestingHeartRate"))}
    if hourly:
        by_hour: dict[int, list[int]] = {}
        for at, bpm in heart.readings([raw]):
            if bpm is not None:
                by_hour.setdefault(at.hour, []).append(bpm)
        row["hourly_avg_bpm"] = {f"{h:02d}": round(sum(v) / len(v)) for h, v in sorted(by_hour.items())} or None
    return drop_empty(row)


DAY_SHAPERS = {"stress": stress_row, "spo2": spo2_row, "respiration": respiration_row, "all_day_hr": heart_row}
HEALTH_NOTES = {
    "hrv": "Overnight heart rate variability against Garmin's balanced range.",
    "body_battery": "Highest and lowest level of the day, with what charged and drained it.",
    "stress": "Stress 0-100 from heart rate variability; minutes are time at rest (0-25), low (26-50), medium (51-75), high (76-100).",
    "spo2": "Blood oxygen saturation, %. Only watches that measure it have any.",
    "respiration": "Breaths a minute, awake and asleep.",
    "all_day_hr": "Beats a minute through the day. For gaps or when it settled overnight, get_heart_rate.",
}


def health_answer(metric: str, days: list[str], rows: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """One compact row a day, with the averages; nothing recorded at all is 'not available'."""
    out_rows = [{"date": d, **(rows.get(d) or {"missing": "nothing recorded"})} for d in days]
    recorded = [r for r in out_rows if "missing" not in r]
    if not recorded:
        return not_available(metric.replace("_", " "), f"none for {days[0]}" + (f" to {days[-1]}" if len(days) > 1 else ""))
    return drop_empty({
        "metric": metric, "start": days[0], "end": days[-1], "days_with_data": len(recorded),
        "averages": day_ranges.averages(recorded) if len(recorded) > 1 else None,
        "rows": out_rows, "note": HEALTH_NOTES[metric],
    })


# ---------------------------------------------------------------- training status


def training_status_answer(status: Any, endurance: Any, hill: Any, lactate: Any) -> dict[str, Any]:
    block, focus, vo2 = metrics._status_block(status)
    fit = metrics.shape_fitness(None, None, lactate, endurance, hill, None)
    answer = drop_empty({
        "training_status": block, "load_focus": focus, "vo2max": rounded(vo2, 1),
        "endurance_score": fit.get("endurance_score"), "hill_score": fit.get("hill_score"),
        "lactate_threshold": fit.get("lactate_threshold"),
    })
    if not answer:
        return not_available("training status", "Garmin only calculates it for watches that support it, after a few weeks of data")
    answer["note"] = ("Acute load is the last 7 days, chronic the last 28; a ratio inside Garmin's band is productive. "
                      "Lactate threshold is the effort you could hold for about an hour.")
    return answer


# ------------------------------------------------------------------- performance


def performance_answer(vo2: Any, race: Any, records: Any, running_records: Mapping[int, tuple[str, str]]) -> dict[str, Any]:
    fit = metrics.shape_fitness(vo2, race, None, None, None, None)
    running: dict[str, Any] = {}
    other: list[dict[str, Any]] = []
    for record in records if isinstance(records, list) else []:
        if not isinstance(record, Mapping) or record.get("value") is None:
            continue
        known = running_records.get(record.get("typeId"))
        if known and record.get("activityType") == "running":
            key, kind = known
            running[key] = duration(record["value"]) if kind == "time" else f"{km(record['value'])} km"
        else:
            other.append(drop_empty({"type_id": record.get("typeId"), "activity_type": record.get("activityType"),
                                     "value": rounded(record.get("value"), 1)}))
    answer = drop_empty({
        "vo2max": fit.get("vo2max"), "fitness_age": fit.get("fitness_age"),
        "race_predictions": fit.get("race_predictions"), "race_predictions_as_of": fit.get("race_predictions_as_of"),
        "running_records": running or None, "other_records": other[:12] or None,
    })
    if not answer:
        return not_available("performance data", "no VO2 max, race predictions or records yet")
    answer["note"] = ("Predictions are Garmin's estimate for a flat course in good conditions. Records cover only "
                      "what the watch recorded.")
    return answer


# -------------------------------------------------------------------------- body


def weight_rows(raw: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in (raw or {}).get("dailyWeightSummaries") or [] if isinstance(raw, Mapping) else []:
        if not isinstance(row, Mapping):
            continue
        latest = row.get("latestWeight") or (row.get("allWeightMetrics") or [{}])[0] or {}
        grams = _n(latest.get("weight"))
        if row.get("summaryDate") and grams:
            out[str(row["summaryDate"])[:10]] = drop_empty({"weight_kg": round(grams / 1000, 1),
                                                            "bmi": _n(latest.get("bmi"), 1)})
    return out


def composition_rows(raw: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in (raw or {}).get("dateWeightList") or [] if isinstance(raw, Mapping) else []:
        if not isinstance(row, Mapping) or not row.get("calendarDate"):
            continue
        grams = _n(row.get("weight"))
        out[str(row["calendarDate"])[:10]] = drop_empty({
            "weight_kg": round(grams / 1000, 1) if grams else None, "bmi": _n(row.get("bmi"), 1),
            "body_fat_pct": _n(row.get("bodyFat"), 1), "body_water_pct": _n(row.get("bodyWater"), 1),
            "muscle_kg": round(_n(row.get("muscleMass")) / 1000, 1) if _n(row.get("muscleMass")) else None,
            "bone_kg": round(_n(row.get("boneMass")) / 1000, 1) if _n(row.get("boneMass")) else None,
            "visceral_fat": _n(row.get("visceralFat")), "metabolic_age": _n(row.get("metabolicAge")),
        })
    return out


def hydration_row(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        return {}
    intake = _n(raw.get("valueInML"))
    return drop_empty({"intake_ml": intake, "goal_ml": _n(raw.get("goalInML")),
                       "sweat_loss_ml": _n(raw.get("sweatLossInML"))}) if intake or raw.get("goalInML") else {}


def body_answer(days: list[str], weights: Mapping, composition: Mapping, hydration: Mapping) -> dict[str, Any]:
    merged: dict[str, dict[str, Any]] = {}
    for source in (weights, composition, hydration):
        for d, row in source.items():
            if row:
                merged.setdefault(d, {}).update(row)
    rows = [{"date": d, **merged[d]} for d in sorted(merged) if d in days]
    if not rows:
        return not_available("weight, body composition or hydration", "no weigh-ins or entries in that range")
    return drop_empty({
        "start": days[0], "end": days[-1], "days_with_data": len(rows),
        "latest": rows[-1], "averages": day_ranges.averages(rows) if len(rows) > 1 else None, "rows": rows,
        "note": "Weights are in kg. Body composition comes from a smart scale; hydration from what was logged.",
    })


# --------------------------------------------------------------------- lifestyle


def lifestyle_row(stats: Any) -> dict[str, Any]:
    if not isinstance(stats, Mapping):
        return {}
    metres = _n(stats.get("floorsAscendedInMeters"))
    return drop_empty({
        "steps": _n(stats.get("totalSteps")), "step_goal": _n(stats.get("dailyStepGoal")),
        "distance_km": km(stats.get("totalDistanceMeters"), 1),
        "floors_up": _n(stats.get("floorsAscended")), "floors_down": _n(stats.get("floorsDescended")),
        "floors_goal": _n(stats.get("userFloorsAscendedGoal")), "climbed_m": metres,
        "moderate_min": _n(stats.get("moderateIntensityMinutes")), "vigorous_min": _n(stats.get("vigorousIntensityMinutes")),
        "intensity_goal_min": _n(stats.get("intensityMinutesGoal")),
    })


def lifestyle_answer(days: list[str], rows: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    out_rows = [{"date": d, **(rows.get(d) or {"missing": "nothing recorded"})} for d in days]
    recorded = [r for r in out_rows if "missing" not in r]
    if not recorded:
        return not_available("steps, floors or intensity minutes", f"none for {days[0]}"
                             + (f" to {days[-1]}" if len(days) > 1 else ""))
    totals = {k: sum(r[k] for r in recorded if isinstance(r.get(k), (int, float)))
              for k in ("steps", "floors_up", "moderate_min", "vigorous_min")}
    return drop_empty({
        "start": days[0], "end": days[-1], "days_with_data": len(recorded),
        "totals": {k: v for k, v in totals.items() if v} or None,
        "averages": day_ranges.averages(recorded) if len(recorded) > 1 else None, "rows": out_rows,
        "note": "Intensity minutes count vigorous minutes twice towards Garmin's weekly goal.",
    })


# ------------------------------------------------------------------ devices, gear


def _format_sync_time(sync: Any) -> str | None:
    """Format a Garmin sync timestamp in the user's timezone.

    Garmin returns UTC timestamps like "2026-12-08T03:34:00.0".
    The app expects local time without offset: "2026-12-08T19:34" (in America/Los_Angeles).

    Uses clock.zone() (the user's phone/Garmin timezone), falling back to UTC.
    Fixed: BAR-109 follow-up. The About page showed UK time for a US user because
    this code took str(sync)[:19] without converting to the user's timezone.
    """
    if not sync:
        return None
    try:
        # Parse the UTC timestamp from Garmin (may have fractional seconds)
        utc_str = str(sync).replace("T", " ")[:19]
        utc_dt = datetime.fromisoformat(utc_str).replace(tzinfo=timezone.utc)
        # Convert to the user's timezone (or UTC if unknown)
        user_tz = clock.zone() or timezone.utc
        local_dt = utc_dt.astimezone(user_tz)
        # Format as "YYYY-MM-DDTHH:MM" (no offset, app parses this as local time)
        return local_dt.strftime("%Y-%m-%dT%H:%M")
    except (ValueError, TypeError, AttributeError):
        return None


def _gear_kind(item: Mapping[str, Any]) -> str:
    text = str(item.get("gearTypeName") or item.get("gearTypePk") or "").lower()
    return "shoes" if "shoe" in text else "bike" if "bike" in text else text or "other"


def device_rows(devices: Any, last_used: Any) -> list[dict[str, Any]]:
    """Each watch or sensor with what Garmin says of its software, battery and last sync."""
    last_id = str((last_used or {}).get("userDeviceId") or "") if isinstance(last_used, Mapping) else ""
    rows = []
    for d in devices if isinstance(devices, list) else []:
        if not isinstance(d, Mapping):
            continue
        sync = first_present(d, "lastSyncTime", "lastSyncDate", "lastUploadTime", "lastUsedTime")
        rows.append(drop_empty({
            "name": first_present(d, "productDisplayName", "displayName", "deviceName"),
            "software": first_present(d, "currentFirmwareVersion", "softwareVersion", "firmwareVersion"),
            "battery_pct": _n(first_present(d, "batteryLevel", "batteryPercentage", "batteryPct")),
            "battery_status": first_present(d, "batteryStatus", "batteryState"),
            "last_sync": _format_sync_time(sync),
            "last_used": True if last_id and str(d.get("deviceId")) == last_id else None,
        }))
    return [r for r in rows if r]


def gear_row(item: Mapping[str, Any], stats: Mapping[str, Any] | None) -> dict[str, Any]:
    stats = stats or {}
    limit = item.get("maximumMeters")
    used = km(stats.get("totalDistance"), 0)
    return drop_empty({
        "name": item.get("displayName") or item.get("customMakeModel") or item.get("gearMakeName"),
        "type": _gear_kind(item), "status": str(item.get("gearStatusName") or "").lower() or None,
        "km": used, "activities": _n(stats.get("totalActivities")),
        "limit_km": km(limit, 0) if isinstance(limit, (int, float)) and limit > 0 else None,
        "since": str(item.get("dateBegin") or "")[:10] or None,
    })


def devices_gear_answer(devices: Any, last_used: Any, gear_rows: list[dict[str, Any]]) -> dict[str, Any]:
    watches = device_rows(devices, last_used)
    if not watches and not gear_rows:
        return not_available("devices or gear", "none are registered to the account")
    return drop_empty({"devices": watches or None, "gear": gear_rows or None,
                       "note": "Battery and sync time appear only where Garmin reports them for the device."})


# -------------------------------------------------------------------- the course

COURSE_TYPES = {"running": 1, "cycling": 2, "hiking": 3, "walking": 9, "trail_running": 6, "gravel_cycling": 143,
                "mountain_biking": 5}
MAX_COURSE_POINTS = 2000
MAX_COURSE_KM = 500.0
MAX_STEP_KM = 25.0


class CourseError(ValueError):
    """The course asked for can't be made; the message says what to change."""


def _haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371000.0 * math.asin(min(1.0, math.sqrt(h)))


def course_points(points: Any) -> list[tuple[float, float, float | None]]:
    """Each point as (lat, lon, elevation m or None), checked."""
    if not isinstance(points, list) or len(points) < 2:
        raise CourseError("A course needs at least two points, each as [latitude, longitude].")
    if len(points) > MAX_COURSE_POINTS:
        raise CourseError(f"A course takes at most {MAX_COURSE_POINTS} points; this has {len(points)}. "
                          "Send fewer, evenly spaced.")
    out: list[tuple[float, float, float | None]] = []
    for i, p in enumerate(points, 1):
        if isinstance(p, Mapping):
            lat, lon, ele = p.get("lat", p.get("latitude")), p.get("lon", p.get("lng", p.get("longitude"))), p.get("ele", p.get("elevation"))
        elif isinstance(p, (list, tuple)) and len(p) in (2, 3):
            lat, lon, ele = p[0], p[1], (p[2] if len(p) == 3 else None)
        else:
            raise CourseError(f"Point {i} should be [latitude, longitude] or [latitude, longitude, elevation in metres].")
        numbers = [lat, lon] + ([ele] if ele is not None else [])
        if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in numbers):
            raise CourseError(f"Point {i} has a value that isn't a number.")
        if not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise CourseError(f"Point {i} is off the map: latitude must be -90 to 90 and longitude -180 to 180.")
        if ele is not None and not -500 <= ele <= 9000:
            raise CourseError(f"Point {i} has an elevation of {ele} m, which isn't on Earth.")
        out.append((float(lat), float(lon), None if ele is None else float(ele)))
    return out


def build_course(name: Any, points: Any, activity_type: Any = "running") -> tuple[dict[str, Any], dict[str, Any]]:
    """(the payload for Garmin's course service, the summary to confirm to the person)."""
    text = re.sub(r"\s+", " ", str(name or "")).strip()
    if not text:
        raise CourseError("A course needs a name.")
    if len(text) > 80:
        raise CourseError("A course name takes at most 80 characters.")
    kind = str(activity_type or "running").strip().lower().replace(" ", "_")
    if kind not in COURSE_TYPES:
        raise CourseError(f"activity_type must be one of: {', '.join(sorted(COURSE_TYPES))}.")
    pts = course_points(points)
    geo, total = [], 0.0
    for i, (lat, lon, ele) in enumerate(pts):
        if i:
            step = _haversine_m(pts[i - 1][:2], (lat, lon))
            if step > MAX_STEP_KM * 1000:
                raise CourseError(f"Points {i} and {i + 1} are {step / 1000:.0f} km apart; a course's points should "
                                  f"follow the route, at most {MAX_STEP_KM:.0f} km between them.")
            total += step
        geo.append(drop_empty({"latitude": lat, "longitude": lon, "elevation": ele, "distance": round(total, 1)}))
    if total <= 0:
        raise CourseError("Every point is in the same place: a course needs a route with some length.")
    if total > MAX_COURSE_KM * 1000:
        raise CourseError(f"That route is {total / 1000:.0f} km; courses here are at most {MAX_COURSE_KM:.0f} km.")
    lats, lons = [p[0] for p in pts], [p[1] for p in pts]
    payload = {
        "courseName": text, "activityTypePk": COURSE_TYPES[kind], "coordinateSystem": "WGS84",
        "geoPoints": geo, "distanceMeter": round(total, 1), "includeLaps": False, "hasTurnDetailedInfo": False,
        "startPoint": {"latitude": lats[0], "longitude": lons[0]},
        "boundingBox": {"lowerLeft": {"latitude": min(lats), "longitude": min(lons)},
                        "upperRight": {"latitude": max(lats), "longitude": max(lons)}},
        "privacy": {"typeId": 2, "typeKey": "private"},
    }
    return payload, {"name": text, "activity_type": kind, "distance_km": round(total / 1000, 2), "points": len(pts)}


def course_confirmation(summary: Mapping[str, Any], response: Any) -> dict[str, Any]:
    """Confirmed only when Garmin says it made one; otherwise said plainly, with nothing claimed."""
    cid = first_present(response, "courseId", "id") if isinstance(response, Mapping) else None
    if cid is None:
        return {"created": False,
                "note": "Garmin didn't confirm the course. It may or may not have been saved, so ask the user to "
                        "check Courses in Garmin Connect before trying again."}
    return {"created": True, **summary, "course_id": cid, "private": True,
            "note": "Saved to the user's Garmin account as a private course. It appears under Courses in Garmin "
                    "Connect, and can be sent to the watch from there."}


# -------------------------------------------------------------------- the allow-list
#
# garmin_query reads one library method by name. Only the methods below, each
# a plain read, and only the parameters listed, each checked, can be asked for.
# Nothing is looked up on the library by a name that isn't here first.

# kind: date | date? (optional) | int:lo:hi | id | enum:a|b|c | bool | holes
_NONE: tuple = ()
_PAGE = (("start", "int:0:1000", True), ("limit", "int:1:50", True))
_CDATE = (("cdate", "date", True),)
_RANGE_SE = (("start", "date", True), ("end", "date", True))
_RANGE_SD = (("startdate", "date", True), ("enddate", "date", False))

QUERY_ALLOW: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "get_adhoc_challenges": _PAGE, "get_available_badge_challenges": _PAGE, "get_badge_challenges": _PAGE,
    "get_inprogress_virtual_challenges": _PAGE, "get_non_completed_badge_challenges": _PAGE,
    "get_available_badges": _NONE, "get_earned_badges": _NONE, "get_in_progress_badges": _NONE,
    "get_blood_pressure": _RANGE_SD,
    "get_calories_daily": _RANGE_SE,
    "get_device_alarms": _NONE,
    "get_device_settings": (("device_id", "id", True),),
    "get_device_solar_data": (("device_id", "id", True), ("startdate", "date", True), ("enddate", "date", False)),
    "get_fitnessage_data": _CDATE,
    "get_goals": (("status", "enum:active|future|past", False), ("start", "int:0:1000", False), ("limit", "int:1:50", False)),
    "get_golf_club_stats": (("limit", "int:1:100", False),),
    "get_golf_scorecard": (("scorecard_id", "id", True),),
    "get_golf_shot_data": (("scorecard_id", "id", True), ("hole_numbers", "holes", False)),
    "get_golf_summary": (("start", "int:0:1000", False), ("limit", "int:1:100", False)),
    "get_golf_user_stats": _NONE,
    "get_power_zones_for_sport": (("sport", "enum:RUNNING|CYCLING|SWIMMING|HIKING|WALKING", True),),
    "get_progress_summary_between_dates": (
        ("startdate", "date", True), ("enddate", "date", True),
        ("metric", "enum:distance|duration|elevationGain|movingDuration", False), ("groupbyactivities", "bool", False)),
    "get_rhr_day": _CDATE,
    "get_training_plans": _NONE,
    "get_training_plan_by_id": (("plan_id", "id", True),),
    "get_adaptive_training_plan_by_id": (("plan_id", "id", True),),
    "get_weekly_intensity_minutes": _RANGE_SE,
    "get_weekly_steps": (("end", "date", True), ("weeks", "int:1:52", False)),
    "get_nutrition_daily_food_log": _CDATE, "get_nutrition_daily_meals": _CDATE,
    "get_nutrition_daily_settings": _CDATE,
    "get_lifestyle_logging_data": _CDATE,
    "get_all_day_events": _CDATE,
    "get_all_day_stress": _CDATE,
    "get_activity_typed_splits": (("activity_id", "id", True),),
    "get_activity_split_summaries": (("activity_id", "id", True),),
    "get_primary_training_device": _NONE,
    "get_activities_fordate": (("fordate", "date", True),),
    "count_activities": _NONE,
    "get_daily_steps": _RANGE_SE,
    "get_steps_data": _CDATE, "get_floors": _CDATE, "get_intensity_minutes_data": _CDATE,
}
# Pairs of date parameters that may not be further apart than MAX_DAYS.
_DATE_PAIRS = (("start", "end"), ("startdate", "enddate"))
_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_HOLES = re.compile(r"^[0-9]{1,2}(,[0-9]{1,2}){0,17}$")


class QueryRefused(ValueError):
    """The call isn't one garmin_query makes; the message says why."""


def _value(name: str, kind: str, raw: Any) -> Any:
    if kind == "date":
        try:
            return parse_date(str(raw))
        except DateError as exc:
            raise QueryRefused(f"{name}: {exc}") from None
    if kind.startswith("int:"):
        _, lo, hi = kind.split(":")
        if isinstance(raw, bool) or not isinstance(raw, (int, str)) or not str(raw).strip().lstrip("-").isdigit():
            raise QueryRefused(f"{name} must be a whole number.")
        number = int(str(raw).strip())
        if not int(lo) <= number <= int(hi):
            raise QueryRefused(f"{name} must be {lo} to {hi}.")
        return number
    if kind == "id":
        if isinstance(raw, bool) or not isinstance(raw, (int, str)) or not _ID.match(str(raw)):
            raise QueryRefused(f"{name} must be an id: letters, numbers, dots, dashes, at most 64 characters.")
        return str(raw)
    if kind.startswith("enum:"):
        options = kind[5:].split("|")
        if str(raw) not in options:
            raise QueryRefused(f"{name} must be one of: {', '.join(options)}.")
        return str(raw)
    if kind == "bool":
        if not isinstance(raw, bool):
            raise QueryRefused(f"{name} must be true or false.")
        return raw
    if kind == "holes":
        if not isinstance(raw, str) or not _HOLES.match(raw):
            raise QueryRefused(f"{name} must be hole numbers like \"1,2,3\".")
        return raw
    raise QueryRefused(f"{name}: unsupported.")


def validate_query(method: Any, params: Any) -> tuple[str, dict[str, Any]]:
    """The allow-listed method and its checked keyword arguments, or QueryRefused."""
    name = method if isinstance(method, str) else ""
    if name not in QUERY_ALLOW:
        raise QueryRefused(
            f"{name or 'That'!r} isn't a method garmin_query reads. It reads only the allow-listed read-only "
            "methods; garmin_query with no method lists them.")
    spec = {p: (kind, required) for p, kind, required in QUERY_ALLOW[name]}
    given = params if isinstance(params, Mapping) else {} if params in (None, "") else None
    if given is None:
        raise QueryRefused("params must be an object of parameter names and values.")
    unknown = sorted(set(given) - set(spec))
    if unknown:
        raise QueryRefused(f"{name} doesn't take {', '.join(unknown)}. It takes: {', '.join(spec) or 'nothing'}.")
    missing = [p for p, (_, required) in spec.items() if required and given.get(p) in (None, "")]
    if missing:
        raise QueryRefused(f"{name} needs {', '.join(missing)}.")
    kwargs = {p: _value(p, spec[p][0], v) for p, v in given.items() if v not in (None, "")}
    for first, last in _DATE_PAIRS:
        if first in kwargs and last in kwargs:
            gap = abs((date.fromisoformat(kwargs[last]) - date.fromisoformat(kwargs[first])).days) + 1
            if gap > MAX_DAYS:
                raise QueryRefused(f"{first} to {last} is {gap} days; at most {MAX_DAYS}.")
    return name, kwargs


def query_menu() -> dict[str, Any]:
    """What garmin_query can read, with each method's parameters."""
    return {"methods": {m: ", ".join(f"{p}{'' if req else '?'}" for p, _, req in spec) or "no parameters"
                        for m, spec in sorted(QUERY_ALLOW.items())},
            "note": "Dates are YYYY-MM-DD, 'today' or an offset like '-7'; ranges are at most 90 days."}


# --------------------------------------------------------------- trimming payloads

_NOISE = re.compile(r"(url|uri|image|icon|signature|token|password|secret|email|fullname|displayname$)", re.I)
MAX_LIST = 40
MAX_TEXT = 240
MAX_JSON = 12000


def _series(rows: list) -> bool:
    return len(rows) > MAX_LIST and all(isinstance(r, (list, tuple)) and len(r) <= 6 for r in rows[:5])


def trim(value: Any, limit: int = MAX_LIST, text: int = MAX_TEXT, depth: int = 0) -> Any:
    """What a model needs of a raw Garmin answer: empties and image links dropped, numbers
    rounded, long strings cut, long lists cut to their first rows and time series thinned."""
    if depth > 8:
        return None
    if isinstance(value, Mapping):
        out = {}
        for k, v in value.items():
            if _NOISE.search(str(k)) and not isinstance(v, (Mapping, list)):
                continue
            t = trim(v, limit, text, depth + 1)
            if t not in (None, "", [], {}):
                out[str(k)] = t
        return out
    if isinstance(value, (list, tuple)):
        rows = list(value)
        if len(rows) > limit and _series(rows):
            step = math.ceil(len(rows) / limit)
            rows = rows[::step]
        trimmed = [t for t in (trim(v, limit, text, depth + 1) for v in rows[:limit]) if t not in (None, "", [], {})]
        if len(rows) > limit:
            trimmed.append(f"(+{len(rows) - limit} more rows left out)")
        return trimmed
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, float):
        return round(value, 2) if math.isfinite(value) else None
    if isinstance(value, str):
        return value if len(value) <= text else value[:text] + "..."
    return value if isinstance(value, int) else str(value)[:text]


def fit(value: Any) -> Any:
    """trim, tightened until it fits MAX_JSON; a payload that still doesn't says what it holds."""
    for limit, text in ((MAX_LIST, MAX_TEXT), (20, 160), (10, 100), (5, 60)):
        trimmed = trim(value, limit, text)
        if len(json.dumps(trimmed, default=str)) <= MAX_JSON:
            return trimmed
    keys = sorted(value) if isinstance(value, Mapping) else None
    return {"truncated": True, "note": "Garmin's answer was too large to show; ask for a shorter range or one item.",
            **({"fields": keys[:40]} if keys else {})}
