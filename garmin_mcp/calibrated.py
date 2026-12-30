"""A treadmill run whose distance was corrected in Garmin: its laps and recording, brought to match.

Calibrate & Save on the watch, and an edited distance in Garmin Connect, change the activity's
total and average pace alone. Garmin goes on sending the laps and the second-by-second recording as
the watch first measured them, so whatever is added up from the laps (the run screen's distance,
pace and kilometres, the reps) disagrees with the total Garmin itself shows.

A treadmill distance is steps times an assumed stride, so a correction is a correction of the
stride: every lap is out by the same share, and scaling them all by it is as close as can be known.
Times and heart rates are measured and stay as they are. Nothing here changes what it was given:
the laps and recordings come from a cache.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

# Apart by less than this and it is rounding, not a correction.
MIN_SHARE, MIN_METRES = 0.005, 20.0
# Further apart than this and laps are missing or the total is wrong: scaling would invent a run.
LOWEST, HIGHEST = 0.6, 1.6
LAP_KEYS = ("distance", "averageSpeed", "averageMovingSpeed", "maxSpeed", "avgGradeAdjustedSpeed")
RECORDING_KEYS = ("sumDistance", "directSpeed", "directGradeAdjustedSpeed")


def _number(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def indoor_metres(activity: Any) -> float | None:
    """The distance Garmin gives a treadmill or indoor run, in metres (get_activity's answer or a
    list row); None for anything else, whose distance is measured rather than corrected."""
    if not isinstance(activity, Mapping):
        return None
    kind = activity.get("activityTypeDTO") or activity.get("activityType") or {}
    key = str(kind.get("typeKey") if isinstance(kind, Mapping) else kind or "").lower()
    if "run" not in key or not ("treadmill" in key or "indoor" in key):
        return None
    return _number((activity.get("summaryDTO") or activity).get("distance")) or None


def _factor(measured: float, metres: float | None) -> float | None:
    if not metres or measured <= 0:
        return None
    factor = metres / measured
    if abs(metres - measured) < max(MIN_METRES, MIN_SHARE * measured) or not LOWEST <= factor <= HIGHEST:
        return None
    return factor


def laps(raw: Any, metres: float | None) -> Any:
    """Garmin's laps (get_activity_splits' answer), scaled to add up to metres; as given when they do."""
    rows = raw.get("lapDTOs") if isinstance(raw, Mapping) else None
    if not isinstance(rows, Sequence) or not rows:
        return raw
    factor = _factor(sum(_number(l.get("distance")) for l in rows if isinstance(l, Mapping)), metres)
    if not factor:
        return raw
    return {**raw, "lapDTOs": [
        {**l, **{k: _number(l[k]) * factor for k in LAP_KEYS if _number(l.get(k))}} if isinstance(l, Mapping) else l
        for l in rows]}


def listed_laps(raw: Any, km: Any) -> Any:
    """laps, for a run known only by the distance the activity list gives it (a plan row's km), so with
    no type to go by: only laps with no position, as a treadmill's are, are scaled."""
    rows = raw.get("lapDTOs") if isinstance(raw, Mapping) else None
    if any(isinstance(l, Mapping) and l.get("startLatitude") is not None for l in rows or []):
        return raw
    return laps(raw, _number(km) * 1000)


def row_km(row: Mapping[str, Any]) -> Any:
    """The distance the activity list gives a plan row's own run. A session saved as several recordings has
    their total as its actual_km, so its main run's is taken from the match instead."""
    runs = (row.get("match") or {}).get("runs") or []
    if not runs:
        return row.get("actual_km")
    return next((r.get("km") for r in runs if str(r.get("activity_id")) == str(row.get("activity_id"))), None)


def recording(raw: Any, metres: float | None) -> Any:
    """Garmin's recording (get_activity_details' answer), scaled to end at metres; as given when it does."""
    if not isinstance(raw, Mapping):
        return raw
    index = {d.get("key"): d for d in raw.get("metricDescriptors") or [] if isinstance(d, Mapping)}
    rows = raw.get("activityDetailMetrics") or []
    at = (index.get("sumDistance") or {}).get("metricsIndex")
    if not isinstance(at, int) or not rows:
        return raw
    from .stream import parse_stream

    factor = _factor(max((d for d in parse_stream(raw).get("sumDistance") or [] if d is not None), default=0.0), metres)
    if not factor:
        return raw
    columns = {index[k].get("metricsIndex") for k in RECORDING_KEYS if k in index}

    def scaled(row: Any) -> Any:
        metrics = row.get("metrics") if isinstance(row, Mapping) else None
        if not isinstance(metrics, Sequence):
            return row
        return {**row, "metrics": [v * factor if i in columns and isinstance(v, (int, float)) else v
                                   for i, v in enumerate(metrics)]}

    return {**raw, "activityDetailMetrics": [scaled(r) for r in rows]}
