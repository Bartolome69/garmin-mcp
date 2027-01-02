"""What Goal confidence remembers: one small estimate a week, and a summary of the runner's own past builds.

Both are one encrypted JSON row a person (store.confidence_note), capped here, and deleted with the account
(store.forget_native). No activity, name of a race run or location is kept.

Past builds are looked for rarely (REFRESH_DAYS) and never while a screen waits: `past_builds` answers with what is
stored and starts the look in the background when it is due. Until there is one, the typical ranges are used.

The weekly estimates don't start the day someone opens the screen (Jan 2): `fill` works out the ones before it, each as of a
past Sunday and from only what had been run before that day, and keeps them as rows of the same shape beside the live ones.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import date, timedelta
from typing import Any, Mapping, Sequence

from . import plan_builder, race_result, store

log = logging.getLogger(__name__)

KEEP_WEEKS = 52                 # weekly estimates kept, over every race
TREND_WEEKS = 12                # and drawn
TREND_FROM = 3                  # once there are this many
FILL_RETRY_S = 24 * 3600        # weeks there was too little running to judge are tried again after this (a history can be added)
BUILD_WEEKS = 16                # the weeks before a race that count as its build
KEEP_BUILDS = 4                 # past builds kept for a distance
REFRESH_DAYS = 45               # how often past builds are looked for again
RETRY_S = 24 * 3600             # after a look that failed
IMPORT_RETRY_S = 3600           # official accounts with none yet: their CSV may just have been added, and it's a local read
LOOK_S = 60                     # the background look's own limit
OLDEST_YEARS = 6
FIELDS = ("date", "km", "seconds", "avg_km", "peak_km", "longest_km", "weeks")

_LOOKING: dict[str, asyncio.Task] = {}      # one look a person at a time; gone when it ends
_FILLING: dict[str, asyncio.Task] = {}      # and one fill


def _read(person: str, kind: str) -> dict[str, Any]:
    try:
        found = json.loads(store.confidence_note(person, kind) or "{}")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


# -- the weekly estimate ----------------------------------------------------------------------------------

def _same(row: Mapping[str, Any], answer: Mapping[str, Any]) -> bool:
    race = answer["race"]
    return row.get("date") == race["date"] and row.get("km") == race["km"]


def weeks(person: str | None) -> list[dict[str, Any]]:
    return [w for w in _read(person, "weeks").get("weeks") or [] if isinstance(w, dict) and w.get("week")] if person else []


def previous(kept: Sequence[Mapping[str, Any]], race: Mapping[str, Any] | None, today: date) -> dict[str, Any] | None:
    """Last week's band for the same race, for assess(previous=)."""
    monday = (today - timedelta(days=today.weekday())).isoformat()
    # Only a week they could have seen: a band worked out afterwards is nothing to hold on to.
    mine = [w for w in kept if race and w.get("date") == race["date"] and w["week"] < monday and not w.get("back")]
    last = max(mine, key=lambda w: w["week"], default=None)
    return {"band": last.get("band"), "target_seconds": last.get("target"), "algorithm": last.get("v")} if last else None


def with_week(kept: Sequence[Mapping[str, Any]], answer: Mapping[str, Any], today: date) -> list[dict[str, Any]] | None:
    """The kept weeks with this one in, or None when there's nothing new to keep."""
    if answer.get("state") != "ok" or not answer.get("estimate"):
        return None
    e = answer["estimate"]
    row = {"week": (today - timedelta(days=today.weekday())).isoformat(), "date": answer["race"]["date"], "km": answer["race"]["km"],
           "seconds": e["seconds"], "low": e["low"], "high": e["high"], "score": answer["score"], "band": answer["band"],
           "target": answer["race"]["target_seconds"], "v": answer["version"]}
    if row in kept:
        return None
    rest = [dict(w) for w in kept if not (w["week"] == row["week"] and _same(w, answer))]
    return sorted([*rest, row], key=lambda w: w["week"])[-KEEP_WEEKS:]


def trend(kept: Sequence[Mapping[str, Any]], answer: Mapping[str, Any]) -> dict[str, Any] | None:
    """The estimate week by week for this race, once there are three, and a sentence that says it."""
    from .goal_confidence import _gap_words, _short, finish_time

    if answer.get("state") != "ok":
        return None
    # Only what this version of the engine made: another one's figures would draw a change nobody ran.
    mine = [w for w in kept if _same(w, answer) and w.get("v") == answer["version"]][-TREND_WEEKS:]
    if len(mine) < TREND_FROM:
        return None
    first, last = mine[0], mine[-1]
    words, size = _gap_words(first, last["seconds"])
    since = _short(date.fromisoformat(first["week"]))
    line = (f"Your estimate has held at {finish_time(last['seconds'])} since {since}." if size == 0 else
            f"Your estimate has gone from {finish_time(first['seconds'])} to {finish_time(last['seconds'])} since {since}, "
            f"{words} {'quicker' if size > 0 else 'slower'}.")
    return {"line": line, "weeks": [{"week": w["week"], "seconds": w["seconds"], "low": w["low"], "high": w["high"],
                                     "said": finish_time(w["seconds"])} for w in mine]}


def keep_week(person: str, kept: Sequence[Mapping[str, Any]]) -> None:
    store.save_confidence_note(person, "weeks", json.dumps({"weeks": list(kept)}, separators=(",", ":")))


# -- the weeks before it was first opened -------------------------------------------------------------------

def past_sundays(today: date) -> list[date]:
    """The Sundays that end the TREND_WEEKS - 1 weeks before this one, oldest first: with the live week that is a whole chart."""
    monday = today - timedelta(days=today.weekday())
    return [monday - timedelta(days=7 * n + 1) for n in range(TREND_WEEKS - 2, -1, -1)]


def _week_of(sunday: date) -> str:
    return (sunday - timedelta(days=6)).isoformat()


def missing(kept: Sequence[Mapping[str, Any]], answer: Mapping[str, Any], today: date) -> list[date]:
    """The past Sundays with no estimate from this version of the engine for this race."""
    have = {w["week"] for w in kept if _same(w, answer) and w.get("v") == answer["version"]}
    return [s for s in past_sundays(today) if _week_of(s) not in have]


def wants_fill(person: str, kept: Sequence[Mapping[str, Any]], answer: Mapping[str, Any], today: date,
               retry_s: float = FILL_RETRY_S) -> bool:
    """Whether there are weeks to work out that haven't just been tried. Weeks with too little running stay missing, so
    without this every open would read a winter off again."""
    if answer.get("state") != "ok" or not answer.get("estimate"):
        return False
    gaps = [_week_of(s) for s in missing(kept, answer, today)]
    tried = _read(person, "filled")
    if not _same(tried, answer) or tried.get("v") != answer["version"]:
        return bool(gaps)
    return bool(set(gaps) - set(tried.get("weeks") or [])) or bool(gaps) and time.time() - (tried.get("at") or 0) > retry_s


def as_of(sunday: date, inputs: Mapping[str, Any], rows: Sequence[Mapping[str, Any]],
          before: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """One past Sunday's row, from only the runs and sessions dated before it. The race, its target and the plan's weekly
    distances are today's, as in confidence_change; Garmin's prediction is today's too, and so left out. None: too little
    running by then to judge."""
    from . import confidence_change
    from . import goal_confidence as gc

    answer = gc.assess(**{
        **inputs, "today": sunday, "garmin_seconds": None, "condition": None, "previous": before,
        "activities": [r for r in rows if (confidence_change._day(r) or sunday) < sunday],
        "sessions": [s for s in inputs.get("sessions") or [] if (gc._day(s.get("date")) or sunday) < sunday],
        "past": tuple(b for b in inputs.get("past") or () if str(b.get("date") or "") < sunday.isoformat())})
    made = with_week([], answer, sunday)
    return {**made[0], "back": True} if made else None


def fill(person: str, answer: Mapping[str, Any], inputs: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], today: date) -> None:
    """Work out every past week that wasn't seen live, and keep them beside the ones that were. Local: `rows` is read already."""
    made, before = [], None
    for sunday in past_sundays(today):
        row = as_of(sunday, inputs, rows, before)
        if row:
            made.append(row)
            before = {"band": row["band"], "target_seconds": row["target"], "algorithm": row["v"]}
    # Read again here: this week's own row may have been kept since.
    kept = weeks(person)
    live = {w["week"] for w in kept if _same(w, answer) and w.get("v") == answer["version"] and not w.get("back")}
    made = [w for w in made if w["week"] not in live]
    new = {w["week"] for w in made}
    rest = [w for w in kept if not (_same(w, answer) and w["week"] in new)]
    keep_week(person, sorted([*rest, *made], key=lambda w: w["week"])[-KEEP_WEEKS:])
    store.save_confidence_note(person, "filled", json.dumps({
        "date": answer["race"]["date"], "km": answer["race"]["km"], "v": answer["version"], "at": int(time.time()),
        "weeks": [_week_of(s) for s in past_sundays(today)]}, separators=(",", ":")))


async def _fill_and_keep(person: str, answer: Mapping[str, Any], inputs: Mapping[str, Any], today: date) -> None:
    from . import goal_confidence as gc
    from . import official

    token = official.current()
    try:
        since = past_sundays(today)[0] - timedelta(days=gc.LOOKBACK_DAYS + gc.SMOOTHING[-1][0])
        rows = await asyncio.wait_for(gc._read_runs(since, today), LOOK_S) or []

        def keep() -> None:
            if not token or store.get_user(token) is not None:      # the account was deleted meanwhile: nothing is written back
                fill(person, answer, inputs, rows, today)
        await store.store_async(keep)
    except Exception as exc:  # noqa: BLE001 - asked again the next time it is opened
        log.info("goal confidence: past weeks couldn't be worked out (%s)", type(exc).__name__)


async def filled(person: str, kept: Sequence[Mapping[str, Any]], answer: Mapping[str, Any], inputs: Mapping[str, Any],
                 today: date, wait_s: float) -> tuple[list[dict[str, Any]], bool]:
    """(the kept weeks with the past ones in, whether they are still being worked out). It runs once for a race, and goes
    on behind the answer when it takes longer than wait_s."""
    if person not in _FILLING:
        from . import server as server_mod
        retry = IMPORT_RETRY_S if await store.store_async(server_mod._official_only) else FILL_RETRY_S
        if not await store.store_async(wants_fill, person, kept, answer, today, retry):
            return list(kept), False
        task = asyncio.create_task(_fill_and_keep(person, answer, inputs, today))
        _FILLING[person] = task
        task.add_done_callback(lambda _t: _FILLING.pop(person, None))
    else:
        task = _FILLING[person]
    done, _ = await asyncio.wait({task}, timeout=wait_s)
    return await store.store_async(weeks, person) if done else list(kept), not done


# -- past builds ----------------------------------------------------------------------------------------

def _distance(km: float) -> str | None:
    return next((d for d, std in plan_builder.DISTANCES.items() if abs(km - std) <= 0.05 * std), None)


def build_before(race: Mapping[str, Any], runs: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """One build in seven figures: the race's day, distance and time, and the BUILD_WEEKS before it."""
    before = [r for r in runs if 0 < (race["date"] - r["date"]).days <= 7 * BUILD_WEEKS]
    if not before:
        return None
    totals = [0.0] * BUILD_WEEKS
    for r in before:
        totals[((race["date"] - r["date"]).days - 1) // 7] += r["km"]
    seen = max(i for i, t in enumerate(totals) if t) + 1
    ran = sum(1 for t in totals if t)
    # A build with weeks missing is more likely a gap in the record than a rest: too little known to learn from.
    if ran < 8 or ran < 0.7 * seen:
        return None
    return {"date": race["date"].isoformat(), "km": round(race["km"], 1), "seconds": int(round(race["seconds"])),
            "avg_km": round(sum(totals[:seen]) / seen, 1), "peak_km": round(max(totals), 1),
            "longest_km": round(max(r["km"] for r in before), 1), "weeks": ran}


def builds_in(rows: Sequence[Mapping[str, Any]], dist: str, today: date, also: Sequence[str] = ()) -> list[dict[str, Any]]:
    """Every past build for one distance in these activities, newest first. `also`: ids known to be races."""
    from .goal_confidence import clean_runs, runs_from_raw

    std, runs = plan_builder.DISTANCES[dist], clean_runs(runs_from_raw(rows))
    out = []
    for r in runs:
        # Few run a marathon's distance without racing it; the shorter ones have to say they're a race.
        raced = r["race"] or str(r["id"]) in also or dist == "marathon"
        if raced and r["pace_ok"] and abs(r["km"] - std) <= 0.05 * std and 14 < (today - r["date"]).days <= 366 * OLDEST_YEARS:
            found = build_before(r, runs)
            if found:
                out.append(found)
    return sorted(out, key=lambda b: b["date"], reverse=True)[:KEEP_BUILDS]


async def _look(dist: str, today: date) -> list[dict[str, Any]]:
    """Read what's needed and no more. Official Garmin: Daash's own store, an imported CSV included. Garmin Connect:
    the personal record for the distance, then the weeks before it. Others say no records, so there's nothing to read."""
    from . import official_data
    from . import server as server_mod

    account = await store.store_async(server_mod._official_only)
    if account:
        def stored() -> list[dict[str, Any]]:
            return builds_in(official_data.connect_activities(account, official_data.activity_rows(account)), dist, today)
        return await store.store_async(stored)
    if server_mod._on_intervals() or server_mod._on_suunto() or server_mod._on_polar():
        return []
    records = await server_mod._call(lambda c: c.get_personal_record())
    wanted = race_result.record_type_for(plan_builder.DISTANCES[dist])
    record = next((r for r in records if isinstance(r, Mapping) and r.get("typeId") == wanted
                   and str(r.get("activityType") or "running") == "running"), None) if isinstance(records, list) else None
    day = _record_day(record)
    if not record or not day or (today - day).days > 366 * OLDEST_YEARS:
        return []
    rows: list[dict[str, Any]] = []
    end = day
    for _ in range(4):      # four weeks at a time, one after the other: nobody is waiting
        start = end - timedelta(days=28)
        rows += await server_mod._call(lambda c, a=start.isoformat(), b=end.isoformat(): c.get_activities_by_date(a, b)) or []
        end = start - timedelta(days=1)
    return builds_in(rows, dist, today, also=[str(record.get("activityId"))])


def _record_day(record: Mapping[str, Any] | None) -> date | None:
    from .goal_confidence import _day

    for key in ("prStartTimeLocalFormatted", "prStartTimeGmtFormatted", "prStartTimeLocal", "prStartTimeGmt", "actStartDateTimeInGMT"):
        value = (record or {}).get(key)
        if isinstance(value, (int, float)) and value > 0:
            return date.fromtimestamp(value / 1000 if value > 1e11 else value)
        if value and _day(value):
            return _day(value)
    return None


async def _look_and_keep(person: str, dist: str, today: date) -> None:
    from . import gate, official

    token = official.current()
    gate.REQUEST.set(None)      # a request of its own, behind any screen's
    gate.BEHIND.set(True)
    found: list[dict[str, Any]] | None = None
    try:
        found = await asyncio.wait_for(_look(dist, today), LOOK_S)
    except Exception as exc:  # noqa: BLE001 - the typical ranges stand
        log.info("past builds couldn't be read (%s)", type(exc).__name__)
    try:
        if token and await store.store_async(store.get_user, token) is None:
            return      # the account was deleted meanwhile: nothing is written back
        kept = await store.store_async(_read, person, "builds")
        was = (kept.get(dist) or {}).get("builds") or []
        kept[dist] = {"at": int(time.time()), "ok": found is not None, "builds": found if found is not None else was}
        await store.store_async(store.save_confidence_note, person, "builds", json.dumps(kept, separators=(",", ":")))
    except Exception as exc:  # noqa: BLE001
        log.info("past builds couldn't be kept (%s)", type(exc).__name__)


async def past_builds(person: str | None, km: float | None, today: date) -> tuple[dict[str, Any], ...]:
    """The stored builds for this distance. Starts a look in the background when there is none, or it's old."""
    from . import server as server_mod

    dist = _distance(km) if km else None
    if not person or not dist:
        return ()
    kept = (await store.store_async(_read, person, "builds")).get(dist) or {}
    age = time.time() - (kept.get("at") or 0)
    builds = [b for b in kept.get("builds") or [] if isinstance(b, dict) and all(f in b for f in FIELDS)]
    wait = REFRESH_DAYS * 86400 if kept.get("ok") else RETRY_S
    if kept.get("ok") and not builds and await store.store_async(server_mod._official_only):
        wait = IMPORT_RETRY_S
    if age > wait and person not in _LOOKING:
        task = asyncio.create_task(_look_and_keep(person, dist, today))
        _LOOKING[person] = task
        task.add_done_callback(lambda _t: _LOOKING.pop(person, None))
    return tuple(builds)
