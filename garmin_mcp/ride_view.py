"""What a ride's screen draws under its numbers (Jan 1), for the web app and the phone app alike.

A lap means little on a ride: most are wherever the watch or the trainer app happened to press the button, and
indoors even the speed is the trainer's own guess. So each kind of ride gets what says something about it:

  a structured workout with a power meter   its laps as bars, in watts ("laps")
  an indoor ride with a power meter         power over the ride with heart rate, and time in each power zone ("time")
  an indoor ride without one                heart rate over the ride, and time in each heart-rate zone ("time")
  an outdoor ride                           speed every 5 km ("km", the run screen's own bars)

Everything is worked out here, heights and places as shares from 0 to 1; the apps only draw it. Nothing is
estimated: a figure the recording doesn't have is left out, and a chart with nothing behind it isn't sent.
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

from . import stream, units
from .formatting import drop_empty

INDOOR_WORDS = ("indoor", "virtual")
# The most points a chart over time has: about one every three pixels on a phone.
MOST_POINTS = 120
SHORTEST_S = 300
# Time without pedalling is said under the zones from here on: Garmin counts it all as zone 1.
IDLE_SAID_S = 120
# Garmin's own names for its seven cycling power zones. Anyone with another number of zones has them by number.
POWER_NAMES = ("Recovery", "Endurance", "Tempo", "Threshold", "VO2 max", "Anaerobic", "Neuromuscular")
LAP_NAMES = {"warmup": "Warm-up", "interval": "Interval", "recovery": "Recovery", "rest": "Rest", "cooldown": "Cool-down"}


def is_indoor(type_key: Any) -> bool:
    key = str(type_key or "").lower()
    return any(word in key for word in INDOOR_WORDS)


def clock(seconds: float) -> str:
    """"1:21:24", or "48:05" under the hour."""
    h, rest = divmod(int(round(seconds)), 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


# -- the recording ---------------------------------------------------------------------

def _clock_of(columns: Mapping[str, Sequence[float | None]]) -> Sequence[float | None]:
    return columns.get("sumDuration") or columns.get("sumElapsedDuration") or []


def _steps(seconds: Sequence[float | None], values: Sequence[float | None]) -> list[tuple[float, float, float | None]]:
    """(from, to, value) between each two samples the clock moved on by; a value of None is time with no reading."""
    out, before = [], None
    for t, v in zip(seconds, values):
        if t is None or (before is not None and t <= before):
            continue
        if before is not None:
            out.append((before, t, v))
        before = t
    return out


def _averaged(steps: Sequence[tuple[float, float, float | None]], start: float, width: float, count: int) -> list[float | None]:
    """The average over each of count equal stretches of time; None where there was no reading."""
    total, spent = [0.0] * count, [0.0] * count
    for a, b, v in steps:
        if v is None:
            continue
        first, last = int((a - start) / width), int((b - start) / width)
        for i in range(max(0, first), min(count - 1, last) + 1):
            lo, hi = max(a, start + i * width), min(b, start + (i + 1) * width)
            if hi > lo:
                total[i] += v * (hi - lo)
                spent[i] += hi - lo
    return [t / s if s else None for t, s in zip(total, spent)]


def _grid(top: float) -> list[int]:
    """Two or three round values to rule the chart at, under its top."""
    step = next((s for s in (10, 20, 25, 50, 100, 200, 250, 500) if top / s <= 3.5), 1000)
    return [step * i for i in range(1, int(top / step) + 1)]


def _ticks(seconds: float) -> list[dict[str, Any]]:
    """Round minutes along the bottom, the last one clear of the ride's own time at the right edge."""
    minutes = seconds / 60
    step = next((s for s in (1, 2, 5, 10, 15, 20, 30, 60) if minutes / s <= 5), 120)
    return [{"x": round(m / minutes, 4), "label": f"{m} min"} for m in range(step, int(minutes) + 1, step) if m / minutes <= 0.8]


def over_time(columns: Mapping[str, Sequence[float | None]]) -> dict[str, Any] | None:
    """Power over the ride with heart rate on it; heart rate alone without a power meter; None with neither."""
    seconds = _clock_of(columns)
    watts = _steps(seconds, [_number(v) for v in columns.get("directPower") or []])
    beats = _steps(seconds, [v if (v := _number(h)) else None for h in columns.get("directHeartRate") or []])
    has_power, has_hr = any(v for *_, v in watts), any(v for *_, v in beats)
    steps = watts if has_power else beats
    if not (has_power or has_hr):
        return None
    start, whole = steps[0][0], steps[-1][1] - steps[0][0]
    if whole < SHORTEST_S:
        return None
    count = min(MOST_POINTS, int(whole // 10))
    width = whole / count
    hr = _averaged(beats, start, width, count) if has_hr else []
    seen = [h for h in hr if h is not None]
    out: dict[str, Any] = {"mode": "time", "unit": "w" if has_power else "bpm", "seconds": round(whole), "end": clock(whole),
                           "ticks": _ticks(whole)}
    words = []
    if has_power:
        power = _averaged(watts, start, width, count)
        # With heart rate on the same chart the power keeps to the lower two thirds and the line to the upper half, so
        # the two are told apart where they move together.
        top = max(p for p in power if p is not None) * (1.5 if len(seen) >= 2 else 1.08)
        out["power"] = [None if p is None else round(max(0.0, p) / top, 3) for p in power]
        out["grid"] = [{"h": round(g / top, 4), "label": f"{g} W"} for g in _grid(top / 1.5 if len(seen) >= 2 else top)]
        spent = sum(b - a for a, b, v in watts if v is not None)
        words.append(f"Power over {clock(whole)}, {round(sum(v * (b - a) for a, b, v in watts if v is not None) / spent)} W on average.")
    if len(seen) >= 2:
        # Its own scale: from a round ten under the lowest to one over the highest.
        low, high = math.floor(min(seen) / 10) * 10, math.ceil(max(seen) / 10) * 10
        high = max(high, low + 20)
        floor = 0.5 if has_power else 0.0
        out["hr"] = [None if h is None else round(floor + (1 - floor) * (h - low) / (high - low), 3) for h in hr]
        # The highest reading itself, as the ride's own maximum says it, not the average of the seconds around it.
        highest = round(max(v for *_, v in beats if v))
        out["hr_peak"] = {"i": (i := hr.index(max(seen))), "h": out["hr"][i], "label": f"{highest} bpm"}
        if not has_power:
            out["grid"] = [{"h": round((g - low) / (high - low), 4), "label": str(g)}
                           for g in range(low, high + 1, 20 if high - low > 40 else 10)]
        words.append(f"Heart rate from {round(min(seen))} to {highest} bpm.")
    elif not has_power:
        return None
    return {**out, "words": " ".join(words)}


def idle_seconds(columns: Mapping[str, Sequence[float | None]]) -> float:
    """How long the clock ran with no power: stopped, or coasting."""
    return sum(b - a for a, b, v in _steps(_clock_of(columns), columns.get("directPower") or []) if not v)


# -- time in zones ---------------------------------------------------------------------

def _zone_rows(raw: Any) -> list[tuple[int, float, float | None]]:
    rows = [(int(z.get("zoneNumber") or 0), _number(z.get("secsInZone")) or 0.0, _number(z.get("zoneLowBoundary")))
            for z in (raw if isinstance(raw, list) else []) if isinstance(z, Mapping)]
    return sorted(rows)


def zones(raw: Any, unit: str, idle: float = 0.0, whole: float = 0.0) -> dict[str, Any] | None:
    """Garmin's time in each zone, up to the highest one reached. unit is "W" or "bpm"."""
    rows = _zone_rows(raw)
    total = sum(secs for _, secs, _ in rows)
    if not total:
        return None
    longest = max(secs for _, secs, _ in rows)
    named = unit == "W" and len(rows) == len(POWER_NAMES)
    reached = max(i for i, (_, secs, _) in enumerate(rows) if secs)
    out = []
    for i, (n, secs, low) in enumerate(rows[:reached + 1]):
        above = rows[i + 1][2] if i + 1 < len(rows) else None
        if low and above:
            span = f"{round(low)}\u2013{round(above) - 1} {unit}"
        else:
            span = f"under {round(above)} {unit}" if above else f"{round(low)} {unit} and up" if low else None
        out.append(drop_empty({"zone": n, "name": POWER_NAMES[i] if named else None, "range": span, "time": clock(secs),
                               "percent": f"{round(secs / total * 100)}%", "w": round(secs / longest, 4)}))
    # Garmin counts a stop as zone 1 when the clock kept running: its zones then add up to the whole ride.
    said = unit == "W" and IDLE_SAID_S <= idle and whole and total >= 0.95 * whole
    return drop_empty({"title": "Time in power zones" if unit == "W" else "Time in heart rate zones", "rows": out,
                       "note": f"Zone 1 includes {clock(min(idle, rows[0][1]))} without pedalling." if said else None})


# -- a structured workout's laps ---------------------------------------------------------

def workout_laps(splits: Sequence[Mapping[str, Any]], lap_seconds: Sequence[float | None]
                 ) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    """A structured workout's laps in watts, as bars and as a table; None unless it has two intervals with power."""
    laps = [(s, t, (s.get("power") or {}).get("average_w")) for s, t in zip(splits, lap_seconds) if t and t > 0]
    work = [w for s, _, w in laps if s.get("intensity") == "interval" and w]
    if len(work) < 2:
        return None
    top, whole = max(w or 0 for *_, w in laps), sum(t for _, t, _ in laps)
    parts, rows, n = [], [], 0
    for s, t, w in laps:
        kind = s.get("intensity")
        rep = kind == "interval"
        n += rep
        label = f"Interval {n}" if rep else LAP_NAMES.get(kind or "", "Lap")
        parts.append(drop_empty({"k": "work" if rep else "rec", "w": round(t / whole, 4), "h": round((w or 0) / top, 3),
                                 "v": str(round(w)) if w else None}))
        rows.append(drop_empty({"km": f"{label} \u00b7 {clock(t)}", "pace": f"{round(w)} W" if w else "\u2014", "hr": s.get("avg_hr")}))
    words = "Watts for each interval: " + ", ".join(str(round(w)) for w in work) + "."
    return {"mode": "laps", "parts": parts, "words": words}, rows


# -- an outdoor ride's speed ---------------------------------------------------------------

def block_size(distance: float) -> int:
    """How far each bar covers, in the person's unit: 5, or 1 on a short ride and 10 on a long one."""
    return 1 if distance < 12 else 5 if distance <= 60 else 10


def speed_blocks(columns: Mapping[str, Sequence[float | None]], size_km: float) -> list[dict[str, Any]]:
    """The ride in stretches of size_km, as laps: each one's distance, speed and heart rate."""
    seconds, distance = _clock_of(columns), columns.get("sumDistance") or []
    beats = columns.get("directHeartRate") or []
    points = []
    for i, (t, d) in enumerate(zip(seconds, distance)):
        if t is None or d is None or (points and (t < points[-1][0] or d < points[-1][1])):
            continue
        points.append((t, d, beats[i] if i < len(beats) else None))
    if len(points) < 2:
        return []
    size, out = size_km * 1000, []
    begin_t, begin_d = points[0][0], points[0][1]
    hr_sum = hr_time = 0.0

    def close(t: float, d: float) -> None:
        nonlocal begin_t, begin_d, hr_sum, hr_time
        if t > begin_t and d > begin_d:
            out.append(drop_empty({"distance_km": (d - begin_d) / 1000, "avg_speed_kmh": (d - begin_d) / (t - begin_t) * 3.6,
                                   "avg_hr": round(hr_sum / hr_time) if hr_time else None}))
        begin_t, begin_d, hr_sum, hr_time = t, d, 0.0, 0.0

    for (t0, d0, _), (t1, d1, h) in zip(points, points[1:]):
        at = t0
        while d1 - begin_d >= size:
            mark = begin_d + size
            crossed = t0 + (t1 - t0) * (mark - d0) / (d1 - d0) if d1 > d0 else t1
            if h:
                hr_sum, hr_time = hr_sum + h * (crossed - at), hr_time + crossed - at
            close(crossed, mark)
            at = crossed
        if h:
            hr_sum, hr_time = hr_sum + h * (t1 - at), hr_time + t1 - at
    # What is left over is its own bar when it is long enough to have a speed of its own.
    if points[-1][1] - begin_d >= 0.2 * size:
        close(points[-1][0], points[-1][1])
    return out


def blocks_title(size: int) -> str:
    miles = units.miles()
    if size == 1:
        return "Mile by mile" if miles else "Km by km"
    return f"Speed every {size} {'miles' if miles else 'km'}"


# -- the whole of it -------------------------------------------------------------------------

def view(type_key: Any, splits: Sequence[Mapping[str, Any]], laps: Any, recording: Any, power_rows: Any = None,
         hr_rows: Any = None) -> dict[str, Any]:
    """{chart, chart_title, splits, split_cols, splits_title, zones} for everything but an outdoor ride's speed, which
    comes as {blocks, size} for the caller to draw as it draws laps. Empty when there is nothing to go on."""
    indoor = is_indoor(type_key)
    raw = (laps.get("lapDTOs") if isinstance(laps, Mapping) else None) or []
    lap_seconds = [_number(lap.get("duration") or lap.get("movingDuration") or lap.get("elapsedDuration")) for lap in raw
                   if isinstance(lap, Mapping)]
    columns = stream.parse_stream(recording)
    out: dict[str, Any] = {}
    structured = workout_laps(splits, lap_seconds) if len(lap_seconds) == len(splits) else None
    if structured:
        out = {"chart": structured[0], "chart_title": "Intervals", "splits": structured[1], "splits_title": "Laps",
               "split_cols": ["LAP", "POWER", "HR"]}
    if not indoor:
        if not structured:
            metres = [d for d in columns.get("sumDistance") or [] if d is not None]
            size = block_size((max(metres) - min(metres)) / 1000 / units.per()) if metres else 5
            blocks = speed_blocks(columns, size * units.per())
            if len(blocks) >= 2:
                out = {"blocks": blocks, "size": size}
        return out
    if not structured:
        chart = over_time(columns)
        if chart:
            title = ("Power and heart rate" if chart.get("hr") else "Power") if chart["unit"] == "w" else "Heart rate"
            out = {"chart": chart, "chart_title": title}
    clocked = [t for t in _clock_of(columns) if t is not None]
    whole = clocked[-1] - clocked[0] if clocked else 0.0
    idle = idle_seconds(columns) if columns.get("directPower") else 0.0
    out["zones"] = zones(power_rows, "W", idle, whole) or zones(hr_rows, "bpm")
    return drop_empty(out)
