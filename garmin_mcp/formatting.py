"""Turn Garmin's raw JSON into small, readable payloads.

Garmin endpoints return a lot of fields we do not care about, with wildly
inconsistent names and units. Everything the tools hand back goes through here
so a response stays small enough to reason about.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable, Mapping
from . import clock


class DateError(ValueError):
    """Bad date input from a tool caller; the message is shown to the user."""


RELATIVE_DAYS = {"today": 0, "yesterday": -1, "tomorrow": 1}


def parse_date(value: str | None, *, default_today: bool = True) -> str:
    """Accept 'YYYY-MM-DD', a relative day name, or a signed day offset.

    Future dates are allowed: reads just come back empty, and scheduling a
    workout needs them.
    """
    if value is None or value == "":
        if default_today:
            return clock.today().isoformat()
        raise DateError("A date is required.")

    text = str(value).strip().lower()
    if text in RELATIVE_DAYS:
        return (clock.today() + timedelta(days=RELATIVE_DAYS[text])).isoformat()
    if text[:1] in "+-" and text[1:].isdigit():
        return (clock.today() + timedelta(days=int(text))).isoformat()
    try:
        return datetime.strptime(text, "%Y-%m-%d").date().isoformat()
    except ValueError as exc:
        raise DateError(
            f"Could not read {value!r} as a date. Use YYYY-MM-DD, 'today', "
            "'yesterday', 'tomorrow', or an offset like '-7' or '+3'."
        ) from exc


def duration(seconds: float | None) -> str | None:
    """1h 24m 03s / 24m 03s / 43s."""
    if seconds is None:
        return None
    total = int(round(float(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def pace_per_km(distance_m: float | None, seconds: float | None) -> str | None:
    if not distance_m or not seconds or distance_m <= 0:
        return None
    secs_per_km = float(seconds) / (float(distance_m) / 1000.0)
    minutes, secs = divmod(int(round(secs_per_km)), 60)
    return f"{minutes}:{secs:02d} /km"


def pace_per_mile(distance_m: float | None, seconds: float | None) -> str | None:
    if not distance_m or not seconds or distance_m <= 0:
        return None
    secs_per_mile = float(seconds) / (float(distance_m) / 1609.344)
    minutes, secs = divmod(int(round(secs_per_mile)), 60)
    return f"{minutes}:{secs:02d} /mi"


def km(metres: float | None, places: int = 2) -> float | None:
    return None if metres is None else round(float(metres) / 1000.0, places)


def rounded(value: Any, places: int = 1) -> Any:
    return round(float(value), places) if isinstance(value, (int, float)) else value


def minutes(seconds: float | None) -> float | None:
    return None if seconds is None else round(float(seconds) / 60.0, 1)


# A heart-rate cap alone (Nov 17): Garmin's workout steps only hold a range,
# so a cap of 140 is written as 60-140 (the watch then alerts only above
# 140), and any range starting at or below this floor reads as the cap.
HR_CAP_FLOOR = 60


def hr_text(low: float, high: float) -> str:
    """A heart-rate target as a runner reads it: "120–145 bpm", or "up to 140 bpm" for a cap."""
    low, high = sorted((float(low), float(high)))
    return f"up to {high:.0f} bpm" if low <= HR_CAP_FLOOR else f"{low:.0f}\u2013{high:.0f} bpm"


def pace_clock(seconds: float) -> str:
    """Seconds as M:SS, to the nearest second, with .5 rounding up.

    The same rounding as the app (``round_half_up``), so a pace converts once
    and a second is never dropped on the way.
    """
    from .domain.model import round_half_up

    total = round_half_up(seconds)
    if total < 0:
        total = 0
    return f"{total // 60}:{total % 60:02d}"


def pace_bounds_clocks(fast_s_per_km: float, slow_s_per_km: float) -> tuple[str, str]:
    """Both ends of a pace range, each rounded once in the person's unit.

    Multiply by the mile factor first, then round. Rounding to a whole second
    per km and converting that clock afterwards is what turned 10:30 /mi into
    10:29 (391.463 s/km became 391, and 391 × 1.609344 is 629.25 s/mi).
    """
    from . import units

    factor = units.per()
    fast = min(float(fast_s_per_km), float(slow_s_per_km)) * factor
    slow = max(float(fast_s_per_km), float(slow_s_per_km)) * factor
    return pace_clock(fast), pace_clock(slow)


def pace_window(fast_s_per_km: float, slow_s_per_km: float) -> str:
    """A pace range as the plan list writes it: ``6:31–6:59/km`` or ``10:30–11:15 /mi``.

    The kilometre form keeps the unit on the second clock, with no space, as it
    always has. The mile form has a space, as ``miles_text`` writes one.
    """
    from . import units

    fast, slow = pace_bounds_clocks(fast_s_per_km, slow_s_per_km)
    if units.miles():
        return f"{fast}\u2013{slow} /mi"
    return f"{fast}\u2013{slow}/km"


def step_distance(metres: float, *, metres_fmt: str = ".0f", km_fmt: str = "g", swim: bool = False) -> str:
    """A step's distance as the person reads it.

    A swim stays in metres: those are pool lengths. Everything else, for a
    Garmin set to miles, is miles, including a cool-down under a kilometre
    (0.5 mi, not 805 m). In kilometres the old split stays: kilometres from
    1 km up, metres below.
    """
    from . import units

    metres = float(metres)
    if swim or not units.miles():
        if metres >= 1000:
            return f"{metres / 1000:{km_fmt}} km"
        return f"{metres:{metres_fmt}} m"
    miles = metres / units.MILE_M
    # From a mile up, one decimal, the same as miles_text turns "12 km" into
    # "7.5 mi". Under a mile, two decimals, so 400 m is 0.25 mi and a half
    # mile (805 m) is 0.5 mi rather than 805 m.
    text = f"{miles:.1f}" if miles >= 1 else f"{miles:.2f}"
    return f"{text.rstrip('0').rstrip('.')} mi"


def drop_empty(data: Mapping[str, Any]) -> dict[str, Any]:
    """Strip keys whose value is None so responses stay compact.

    Nested dicts are kept only when something survived inside them.
    """
    out: dict[str, Any] = {}
    for key, value in data.items():
        if value is None:
            continue
        if isinstance(value, Mapping):
            nested = drop_empty(value)
            if nested:
                out[key] = nested
            continue
        out[key] = value
    return out


def first_present(data: Mapping[str, Any], *keys: str) -> Any:
    """Garmin renames fields between endpoints; take whichever one showed up."""
    for key in keys:
        value = data.get(key)
        if value is not None:
            return value
    return None


def local_timestamp(value: Any) -> str | None:
    """Garmin mixes epoch-millis and ISO strings for the same concept.

    Sleep's ``*TimestampLocal`` values are the watch's own clock stored as a
    UTC epoch (the offset is already added). Read that clock back as UTC.
    Applying the person's zone, or the server's zone, would shift it again:
    a London server used to show a California bedtime an hour off.
    """
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value) / 1000.0, tz=timezone.utc).replace(
                tzinfo=None
            ).isoformat(timespec="seconds")
        except (OverflowError, OSError, ValueError):
            return None
    return str(value)


def hr_zones(raw: Iterable[Mapping[str, Any]] | None) -> list[dict[str, Any]] | None:
    """Normalise /activity/{id}/hrTimeInZones into a compact list."""
    if not raw:
        return None
    zones: list[dict[str, Any]] = []
    total = sum(float(z.get("secsInZone") or 0) for z in raw) or 0.0
    for zone in sorted(raw, key=lambda z: z.get("zoneNumber") or 0):
        secs = float(zone.get("secsInZone") or 0)
        zones.append(
            drop_empty(
                {
                    "zone": zone.get("zoneNumber"),
                    "time": duration(secs),
                    "seconds": round(secs),
                    "percent": round(secs / total * 100, 1) if total else None,
                    "low_bpm": rounded(zone.get("zoneLowBoundary"), 0),
                }
            )
        )
    return zones or None
