"""Grouped tools for the password route (Nov 30).

python-garminconnect reads far more than Daash's tools show. Rather than one
tool per method (every tool's description is sent in every chat), these eight
group what belongs together, and are offered only to an account that has a
Garmin Connect session: someone who signed up through Garmin's official page
has neither the data nor the tools (server.PASSWORD_ONLY, listed and refused).

Each reads through the person's own session, so it passes the same gate, loop
guard and per-person cache as every other tool: the daily reads below are
kept in garmin_cache (SQLite, by person and day), nothing here keeps an
answer in memory. What Garmin has nothing for, a device that doesn't record
it or an account that never used it, is answered as "not available", not as
an error. Telemetry is the existing tool_called event (tool name, ok): no
new event and no payload goes to PostHog.
"""

from __future__ import annotations

import functools
import logging
from typing import Any, Callable, Literal

import anyio

from . import extended as ext
from .formatting import parse_date
from .server import (
    DAYS_AT_ONCE, PASSWORD_ONLY, RUNNING_RECORDS, _ALONE, GarminError, _call, _together, extended_on, mcp, tool_errors,
)
from .session import GarminNotFound

log = logging.getLogger(__name__)

HealthMetric = Literal["hrv", "body_battery", "stress", "spo2", "respiration", "all_day_hr"]
CourseType = Literal["running", "cycling", "hiking", "walking", "trail_running", "gravel_cycling", "mountain_biking"]

NOT_HERE = ("Not available on this connection: this account is read through Garmin's official API, which "
            "doesn't share it. Answer from what get_activities, get_sleep_data and get_daily_summary give.")


def password_route_only(fn):
    """Refuses, in a sentence, anyone these tools aren't listed for.

    The listing already leaves them out; this is for a client that remembers
    a longer list, or a name guessed.
    """

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        if _ALONE.get() or not extended_on():
            return {"available": False, "note": NOT_HERE}
        return await fn(*args, **kwargs)

    return wrapper


async def _try(label: str, fn: Callable[[Any], Any]) -> Any:
    """One Garmin read: its answer, or None where Garmin has none (a 404, or an endpoint
    that fails for this device). A problem with the connection itself still raises."""
    try:
        return await _call(fn)
    except GarminNotFound:
        return None
    except GarminError:
        raise
    except Exception as exc:  # noqa: BLE001 - one weak endpoint is a gap, not a failed tool
        log.info("%s unavailable (%s)", label, type(exc).__name__)
        return None


async def _per_day(days: list[str], read: Callable[[Any, str], Any], label: str) -> list[Any]:
    """One read a day, a few at a time; each from the cache where it is there already."""
    limiter = anyio.CapacityLimiter(DAYS_AT_ONCE)
    answers: list[Any] = [None] * len(days)
    fatal: list[GarminError] = []

    async def one(i: int, day: str) -> None:
        async with limiter:
            try:
                answers[i] = await _try(label, lambda c, d=day: read(c, d))
            except GarminError as exc:
                fatal.append(exc)

    async with anyio.create_task_group() as group:
        for i, day in enumerate(days):
            group.start_soon(one, i, day)
    if fatal:
        raise fatal[0]
    return answers


def _gap(days: list[str]) -> str:
    return days[0] + (f" to {days[-1]}" if len(days) > 1 else "")


# ----------------------------------------------------------------------- health


@mcp.tool()
@tool_errors
@password_route_only
async def get_health_metrics(metric: HealthMetric, start_date: str = "", end_date: str = "") -> dict[str, Any]:
    """Detailed body signals, one row a day: hrv, body_battery, stress, spo2, respiration, all_day_hr.

    For "how has my HRV been this month" or "when did my SpO2 dip". A day's overview is
    get_daily_summary, sleep is get_sleep_data, heart rate gaps overnight are get_heart_rate.

    Args:
        metric: hrv (overnight, against Garmin's balanced range), body_battery (high, low, charged,
            drained), stress (average, minutes at each level), spo2, respiration, all_day_hr
            (resting, low, high bpm; hourly for one day).
        start_date: YYYY-MM-DD, 'today' or an offset like '-7'. Nothing given is today.
        end_date: Range end, default today. At most 90 days (31 for stress, spo2, respiration, all_day_hr).
    """
    days = ext.span(start_date, end_date, 90 if metric in ext.RANGE_METRICS else ext.PER_DAY_MAX)
    first, last = days[0], days[-1]
    if metric == "hrv":
        rows = ext.hrv_rows(await _try("hrv", lambda c: c.get_hrv_data_range(first, last)))
    elif metric == "body_battery":
        rows = ext.battery_rows(await _try("body battery", lambda c: c.get_body_battery(first, last)))
    else:
        reads = {
            "stress": lambda c, d: c.get_stress_data(d),
            "spo2": lambda c, d: c.get_spo2_data(d),
            "respiration": lambda c, d: c.get_respiration_data(d),
            "all_day_hr": lambda c, d: c.get_heart_rates(d),
        }
        shaper = ext.DAY_SHAPERS[metric]
        if metric == "all_day_hr":
            shaper = functools.partial(ext.heart_row, hourly=len(days) == 1)
        answers = await _per_day(days, reads[metric], metric)
        rows = {d: shaper(a) for d, a in zip(days, answers) if a}
    return ext.health_answer(metric, days, {d: r for d, r in rows.items() if r})


# ----------------------------------------------------------------------- status


@mcp.tool()
@tool_errors
@password_route_only
async def get_training_status(date: str = "") -> dict[str, Any]:
    """Garmin's training status with acute and chronic load, load focus, endurance and hill score, lactate threshold.

    For "am I overreaching" or "is my training productive". Fitness markers like VO2 max and
    race times are get_fitness; whether to train hard today is get_readiness.

    Args:
        date: YYYY-MM-DD, 'today' or an offset. Default today.
    """
    day = parse_date(date or "today")
    status, endurance, hill, lactate = await _together([
        functools.partial(_try, "training status", lambda c: c.get_training_status(day)),
        functools.partial(_try, "endurance score", lambda c: c.get_endurance_score(day)),
        functools.partial(_try, "hill score", lambda c: c.get_hill_score(day)),
        functools.partial(_try, "lactate threshold", lambda c: c.get_lactate_threshold(latest=True)),
    ])
    for answer in (status, endurance, hill, lactate):
        if isinstance(answer, GarminError):
            raise answer
    ok = lambda a: None if isinstance(a, Exception) else a  # noqa: E731 - a failed read is a gap
    return {"date": day, **ext.training_status_answer(ok(status), ok(endurance), ok(hill), ok(lactate))}


@mcp.tool()
@tool_errors
@password_route_only
async def get_performance() -> dict[str, Any]:
    """Race predictions, personal records and VO2 max in one answer.

    For "what could I run a 10k in" or "what are my PBs". Garmin's other fitness markers
    (lactate threshold, zones, endurance) are get_fitness; fitness over months is get_fitness_trends.
    """
    day = parse_date("today")
    vo2, race, records = await _together([
        functools.partial(_try, "vo2 max", lambda c: c.get_max_metrics(day)),
        functools.partial(_try, "race predictions", lambda c: c.get_race_predictions()),
        functools.partial(_try, "personal records", lambda c: c.get_personal_record()),
    ])
    for answer in (vo2, race, records):
        if isinstance(answer, GarminError):
            raise answer
    ok = lambda a: None if isinstance(a, Exception) else a  # noqa: E731
    return ext.performance_answer(ok(vo2), ok(race), ok(records), RUNNING_RECORDS)


# ------------------------------------------------------------------------- body


@mcp.tool()
@tool_errors
@password_route_only
async def get_body(start_date: str = "", end_date: str = "") -> dict[str, Any]:
    """Weight, body composition and hydration over a range, one row a day that has any.

    For "how has my weight changed" or "what's my body fat". Weight in kg. Composition needs a
    smart scale and hydration is only what was logged, so either may be empty.

    Args:
        start_date: YYYY-MM-DD, 'today' or an offset. Default 30 days back.
        end_date: Range end, default today. At most 90 days; hydration covers the last 14 of them.
    """
    days = ext.span(start_date or ("" if end_date else "-29"), end_date, 90)
    first, last = days[0], days[-1]
    recent = days[-ext.HYDRATION_DAYS:]
    weights, composition = await _together([
        functools.partial(_try, "weigh-ins", lambda c: c.get_weigh_ins(first, last)),
        functools.partial(_try, "body composition", lambda c: c.get_body_composition(first, last)),
    ])
    for answer in (weights, composition):
        if isinstance(answer, GarminError):
            raise answer
    ok = lambda a: None if isinstance(a, Exception) else a  # noqa: E731
    water = await _per_day(recent, lambda c, d: c.get_hydration_data(d), "hydration")
    return ext.body_answer(days, ext.weight_rows(ok(weights)), ext.composition_rows(ok(composition)),
                           {d: ext.hydration_row(a) for d, a in zip(recent, water)})


# -------------------------------------------------------------------- lifestyle


@mcp.tool()
@tool_errors
@password_route_only
async def get_lifestyle(start_date: str = "", end_date: str = "") -> dict[str, Any]:
    """Steps, floors climbed and intensity minutes, one row a day with goals, totals and averages.

    For "did I hit my step goal this week" or "how many floors". A single day with calories and
    stress is get_daily_summary.

    Args:
        start_date: YYYY-MM-DD, 'today' or an offset. Default 7 days back.
        end_date: Range end, default today. At most 90 days.
    """
    days = ext.span(start_date or ("" if end_date else "-6"), end_date, 90)
    answers = await _per_day(days, lambda c, d: c.get_user_summary(d), "daily summary")
    return ext.lifestyle_answer(days, {d: ext.lifestyle_row(a) for d, a in zip(days, answers) if a})


# ---------------------------------------------------------------- devices, gear


@mcp.tool()
@tool_errors
@password_route_only
async def get_devices_gear() -> dict[str, Any]:
    """The user's Garmin devices (software, battery and last sync where Garmin says) and all their gear with distance.

    For "when did my watch last sync" or "how far on my bike". Running shoes with how worn they
    are: get_shoes.
    """
    devices, last_used = await _together([
        functools.partial(_try, "devices", lambda c: c.get_devices()),
        functools.partial(_try, "last used device", lambda c: c.get_device_last_used()),
    ])
    for answer in (devices, last_used):
        if isinstance(answer, GarminError):
            raise answer
    ok = lambda a: None if isinstance(a, Exception) else a  # noqa: E731
    last_used = ok(last_used)
    number = await _try("profile", lambda c: getattr(c, "profile_id", None) or (last_used or {}).get("userProfileNumber"))
    items = await _try("gear", lambda c: c.get_gear(number)) if number else None
    items = [g for g in (items if isinstance(items, list) else []) if isinstance(g, dict)][:ext.MAX_GEAR_LOOKUPS]
    stats = await _together([
        functools.partial(_try, "gear stats", lambda c, u=str(g.get("uuid") or ""): c.get_gear_stats(u) if u else None)
        for g in items
    ])
    rows = [ext.gear_row(g, s if isinstance(s, dict) else None) for g, s in zip(items, stats)]
    return ext.devices_gear_answer(ok(devices), last_used, rows)


# ----------------------------------------------------------------------- course


# Written and tested, but not registered as a tool (Dec 1): it has never been tried against
# Garmin's live course service. Put @mcp.tool() back above @tool_errors, and the name back in
# PASSWORD_ONLY and TOOL_NAMES, once it has been.
@tool_errors
@password_route_only
async def create_course(name: str, points: list[list[float]], activity_type: CourseType = "running") -> dict[str, Any]:
    """Save a route to the user's Garmin account as a private course, to follow on the watch.

    Only when the user gives or confirms the route. Nothing is sent without at least two points.

    Args:
        name: The course's name, at most 80 characters.
        points: The route in order, each [latitude, longitude] or [latitude, longitude, elevation in
            metres]; 2 to 2000 points, at most 25 km between neighbours, 500 km in all.
        activity_type: running, cycling, hiking, walking, trail_running, gravel_cycling or mountain_biking.
    """
    try:
        payload, summary = ext.build_course(name, points, activity_type)
    except ext.CourseError as exc:
        return {"created": False, "error": str(exc)}
    response = await _call(lambda c: c.client.post("connectapi", "/course-service/course", json=payload))
    if hasattr(response, "json"):
        try:
            response = response.json()
        except Exception:  # noqa: BLE001 - an answer that isn't JSON confirms nothing
            response = None
    return ext.course_confirmation(summary, response)


# ------------------------------------------------------------------------ query


@mcp.tool()
@tool_errors
@password_route_only
async def garmin_query(method: str = "", params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read one more thing from Garmin that no other tool covers: badges, goals, golf, nutrition, blood pressure, training plans.

    Call with no method to list what can be read. Read-only, one call, trimmed.
    Prefer the named tools when one fits.

    Args:
        method: A method from the list, as get_goals.
        params: Its parameters as an object, as {"status": "active"}.
    """
    if not method:
        return ext.query_menu()
    try:
        name, kwargs = ext.validate_query(method, params)
    except ext.QueryRefused as exc:
        return {"error": str(exc)}
    try:
        result = await _call(lambda c: getattr(c, name)(**kwargs))
    except GarminNotFound:
        result = None
    if result in (None, "", [], {}):
        return {"method": name, **ext.not_available(name.replace("get_", "").replace("_", " "))}
    shown = ext.fit(result)
    return {"method": name, "data": shown} if not (isinstance(shown, dict) and shown.get("truncated")) \
        else {"method": name, **shown}


TOOL_NAMES = {
    "get_health_metrics", "get_training_status", "get_performance", "get_body", "get_lifestyle",
    "get_devices_gear", "garmin_query",
}
assert TOOL_NAMES == PASSWORD_ONLY, "extended_tools and server.PASSWORD_ONLY must name the same tools"
