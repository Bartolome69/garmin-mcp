"""The Progress screen's one answer (Dec 29), read by the web app and the native app alike.

GET /app/api/progress and /app/api/v1/progress:

    plan      the native Plan answer (native.plan_payload), with `progress`: the sections below. An empty plan
              when the calendar couldn't be read but the runs could.
    runs      the last 12 weeks of runs (native.run_rows), without rows whose figures can't be a run's.
    missing   "plan" or "runs" when that read failed, so a screen never says "no runs yet" for a failed read.

What is worked out from those (tiles, weekly volume, the phase strip, the headlines) is worked out once, in
mobile/src/features/progress/model.ts: the native app runs it, and the web app runs the same file, bundled
(garmin_mcp/app/progress-core.js). This module only adds what that model types as ProgressExtras:

    fitness   easy: pace at one heart rate, week by week. quality: reps, by type. long: each week's longest run.
    records   the most of the last 12 weeks. Never called a personal best: 12 weeks can't say so.
    recap     last month in a sentence.
    backfill  only when runs were imported.
    reading   how many runs' laps are being read right now, so a screen can ask again shortly. Absent when none are.
    coming    what isn't there yet for want of runs, with how far along it is ("2 of 4 weeks"). Left out when the runs
              couldn't be read, and for a section the runner's own running will never fill.

Not sent: `raceEstimate` (goal confidence is the estimate, from its own endpoint) and `bestSession` (easy, tempo
and interval paces aren't one scale, and Daash has nothing that ranks one session above another).

Everything comes from the activity list and the plan the other screens already read. Reps and heart rate drift need
laps, which Garmin gives one run at a time. An answer only uses the laps Daash already holds; the ones it lacks, for the
last few hard and long runs (LAPS_AHEAD), are read behind it (read_laps), each once and then kept, so those sections
fill without anyone opening their runs. Only for accounts whose laps are kept. No model is called.

Distances are km and paces seconds per km whatever the runner's unit: each app turns them.
(garmin_mcp/progress.py is something else: how planned sessions are matched to runs.)
"""

from __future__ import annotations

import asyncio
import functools
import logging
from datetime import date, timedelta
from statistics import median
from typing import Any, Callable, Mapping, Sequence

from . import analysis, calibrated, coach_review, garmin_cache, native, race_result, share, store, units
from . import server as server_mod
from .domain.model import MONTHS
from .gate import gate

log = logging.getLogger("garmin-mcp.progress")

WEEKS = 12
FREE_WEEKS = 8              # what Free sees of them, where Daash Pro is offered
MONTHS_LONG = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
               "November", "December")

# Figures outside these aren't a run's: 2:00 to 20:00 a km, and a heart rate as native._run_effort reads one.
FASTEST, SLOWEST = 120, 1200
LONGEST_KM = 300
HR_LOW, HR_HIGH = 60, 230

# Easy pace at one heart rate.
EASY_WEEKS = 4              # weeks with an easy run before a trend is drawn
EASY_KM = 3                 # a shorter run is a warm-up saved on its own
EASY_HR_SPREAD = 15         # pace per heartbeat holds near the usual easy effort, not for a race nobody named
ZONE_COVER = 0.8            # zones have to cover this much of the time to speak for it

# Reps.
QUALITY_POINTS = 3          # sessions of one kind before they are compared
SHORT_REP_S = 120           # 200s and 400s are not compared with kilometre reps
LAPS_READ = 40              # the most runs whose laps are looked for in the cache
LAPS_AHEAD = 10             # the most recent hard and long runs whose laps are read from Garmin if they aren't held
LONG_AHEAD = 4              # of those, long runs: what the drift rows show
LAPS_AGAIN_S = 6 * 3600     # a run Garmin had no laps for, or failed on, isn't asked about again for this long
NO_LAPS = "progress_no_laps"    # the cache's note of one

DRIFT_ROWS = 4
PEAK_WITHIN_KM = 3
RACE_RUN = 0.8              # a planned race of a past week was run if a run that day was this much of it
RECAP_RUNS = 3
RECAP_LATE_DAYS = 7         # history starting later than this into a month doesn't speak for the month
SAME_MONTH = 0.03


# -- a run's figures, or None ----------------------------------------------------------------------------------------

def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value else None


def _run(a: Mapping[str, Any], today: date) -> dict[str, Any] | None:
    """One activity as the sections read it; None when it isn't a run, or its figures can't be one's."""
    start = native._start_of(a)
    metres = _number(a.get("distance"))
    if not start or start.date() > today or not native._is_run(a) or not metres or not 0 < metres / 1000 <= LONGEST_KM:
        return None
    km = metres / 1000
    moving, total = _number(a.get("movingDuration")), _number(a.get("duration"))
    seconds = moving or total
    if seconds and not FASTEST <= seconds / km <= SLOWEST:
        return None
    hr = _number(a.get("averageHR"))
    zones = [_number(a.get(f"hrTimeInZone_{n}")) for n in range(1, 6)]
    return {"id": str(a.get("activityId") or ""), "day": start.date(), "week": native._monday(start.date()), "km": km,
            "seconds": seconds or None, "clock": total or seconds or None,
            "hr": hr if hr and HR_LOW <= hr <= HR_HIGH else None,
            "zones": zones if all(z is not None and z >= 0 for z in zones) and sum(zones) > 0 else None,
            "type": native._run_type(a), "trail": "trail" in str((a.get("activityType") or {}).get("typeKey") or "").lower(),
            "raw": a}


# -- easy --------------------------------------------------------------------------------------------------------------

def _easy_weeks(runs: Sequence[Mapping[str, Any]]) -> tuple[int, dict[date, list[Mapping[str, Any]]]]:
    """The runner's median easy heart rate, and the easy runs near it by week. Trail runs are left out: their pace is the hill's."""
    found = [r for r in runs if r["type"] == "easy" and not r["trail"] and r["hr"] and r["seconds"] and r["km"] >= EASY_KM]
    ref = round(median(r["hr"] for r in found)) if found else 0
    weeks: dict[date, list[Mapping[str, Any]]] = {}
    for r in found:
        if abs(r["hr"] - ref) <= EASY_HR_SPREAD:
            weeks.setdefault(r["week"], []).append(r)
    return ref, weeks


def easy(runs: Sequence[Mapping[str, Any]], today: date) -> dict[str, Any] | None:
    """Easy pace week by week, at the runner's own median easy heart rate: what tiles.ts calls pace per heartbeat,
    turned back into a pace."""
    ref, weeks = _easy_weeks(runs)
    if len(weeks) < EASY_WEEKS:
        return None
    points = []
    for monday in sorted(weeks):
        beats = sum(r["seconds"] * r["hr"] for r in weeks[monday])
        points.append({"date": monday.isoformat(), "paceSeconds": round(beats / sum(r["km"] for r in weeks[monday]) / ref)})
    return {"hr": ref, "points": points, "easyShare": easy_share(runs, today)}


def easy_share(runs: Sequence[Mapping[str, Any]], today: date) -> int | None:
    """How much of this week's easy running was in zones 1 and 2; None without zones for most of it."""
    this = [r for r in runs if r["type"] == "easy" and r["week"] == native._monday(today)]
    zoned = [r["zones"] for r in this if r["zones"]]
    time_in = sum(sum(z) for z in zoned)
    if not time_in or time_in < ZONE_COVER * sum(r["seconds"] or 0 for r in this):
        return None
    return round(100 * sum(z[0] + z[1] for z in zoned) / time_in)


# -- reps and drift, from laps Daash already holds ----------------------------------------------------------------------

def _held_laps(run: Mapping[str, Any], owner: str | None) -> Any:
    """This run's laps if they were read before (the run was opened, or was today's); None otherwise. Never asks Garmin."""
    aid = str(run["id"])
    key = ("today_splits", int(aid) if aid.isdigit() else aid)
    laps = server_mod.session.peek(key)
    if laps is None and owner:
        _, laps = garmin_cache.get(owner, "activity_splits", aid)
    # A treadmill distance corrected in Garmin since: the laps follow it, as on the run's own screen.
    return calibrated.laps(laps, calibrated.indoor_metres(run["raw"])) if laps else None


def lap_facts(runs: Sequence[Mapping[str, Any]], owner: str | None) -> dict[str, dict[str, Any]]:
    """Reps and drift by run id, for the tempo, interval and long runs whose laps are held. One run's laps at a time."""
    out = {}
    wanted = [r for r in runs if r["type"] in ("tempo", "intervals", "long") and r["id"]]
    for r in sorted(wanted, key=lambda r: r["day"], reverse=True)[:LAPS_READ]:
        facts = coach_review.lap_summary(_held_laps(r, owner), hard=r["type"] != "long")
        if facts:
            out[r["id"]] = facts
    return out


def laps_wanted(runs: Sequence[Mapping[str, Any]], owner: str) -> list[Mapping[str, Any]]:
    """The recent hard and long runs whose laps aren't held yet, newest first. Hard ones come first when there are many
    of both: it takes three sessions of one kind to show any."""
    newest = sorted((r for r in runs if r["id"].isdigit()), key=lambda r: r["day"], reverse=True)
    hard = [r for r in newest if r["type"] in ("tempo", "intervals")]
    long = [r for r in newest if r["type"] == "long"]
    longs = max(LONG_AHEAD, LAPS_AHEAD - len(hard))
    recent = [*hard[:LAPS_AHEAD - min(longs, len(long))], *long[:longs]]
    ids = [r["id"] for r in recent]
    have = garmin_cache.holds(owner, "activity_splits", ids) | garmin_cache.holds(owner, NO_LAPS, ids)
    return [r for r in recent if r["id"] not in have]


def read_laps(ids: Sequence[str], owner: str) -> int:
    """Start reading these runs' laps behind the answer, one at a time. How many are on their way."""
    if gate.cooling(owner) > 0:
        return 0
    for aid in ids:
        def read(client: Any, aid: str = aid) -> Any:
            if not store.get_user(owner):       # they left while this waited its turn
                return True
            return client.get_activity_splits(int(aid))

        server_mod.session.read_ahead(("laps_ahead", aid), read,
                                      functools.partial(garmin_cache.put, owner, NO_LAPS, aid, True, LAPS_AGAIN_S))
    return len(ids)


def _reps_point(run: Mapping[str, Any], facts: Mapping[str, Any]) -> tuple[str, str, dict[str, Any]] | None:
    """(kind, its label, the session's reps as one point), or None without reps that have a heart rate."""
    reps = [x for x in facts.get("reps") or [] if x.get("km") and FASTEST <= x["pace"] <= SLOWEST
            and x.get("hr") and HR_LOW <= x["hr"] <= HR_HIGH]
    if not reps or (run["type"] == "intervals" and len(reps) < 2):
        return None
    km = sum(x["km"] for x in reps)
    seconds = [x["km"] * x["pace"] for x in reps]
    point = {"date": run["day"].isoformat(), "paceSeconds": round(sum(seconds) / km),
             "hr": round(sum(x["hr"] * s for x, s in zip(reps, seconds)) / sum(seconds))}
    if run["type"] == "tempo":
        return "threshold", "Threshold", point
    short = median(seconds) < SHORT_REP_S
    return ("short", "Short", point) if short else ("intervals", "Longer", point)


def _rep_kinds(runs: Sequence[Mapping[str, Any]], facts: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Every session with reps, by kind, oldest first. A session with no reps in its laps gives no point: its whole-run
    average, warm-up and all, is not a rep."""
    kinds: dict[str, dict[str, Any]] = {}
    for r in sorted(runs, key=lambda r: r["day"]):
        found = _reps_point(r, facts[r["id"]]) if r["type"] in ("tempo", "intervals") and r["id"] in facts else None
        if found:
            key, label, point = found
            kinds.setdefault(key, {"key": key, "label": label, "points": []})["points"].append(point)
    return kinds


def quality(runs: Sequence[Mapping[str, Any]], facts: Mapping[str, Mapping[str, Any]]) -> dict[str, Any] | None:
    """Rep pace and heart rate, one point a session, by kind."""
    kinds = _rep_kinds(runs, facts)
    kept = [kinds[k] for k in ("threshold", "intervals", "short") if k in kinds and len(kinds[k]["points"]) >= QUALITY_POINTS]
    return {"kinds": kept} if kept else None


# -- long runs ---------------------------------------------------------------------------------------------------------

def _planned_long(plan: Any) -> dict[date, float]:
    """The planned long run of each week that has one, in km."""
    out: dict[date, float] = {}
    for s in getattr(plan, "sessions", None) or []:
        km = _number((s.get("garmin") or {}).get("planned_km")) or (_number(s.get("km")) if not s.get("done") else None)
        if s["type"] == "long" and km:
            monday = native._monday(s["date"])
            out[monday] = max(out.get(monday, 0), km)
    return out


def _races(plan: Any, today: date) -> dict[date, dict[str, Any]]:
    """Each week's race: its name and planned km. One that has gone by counts only once it has been run."""
    out: dict[date, dict[str, Any]] = {}
    for s in getattr(plan, "sessions", None) or []:
        if s["type"] != "race" or (s["date"] < today and not s.get("done")):
            continue
        km = _number((s.get("garmin") or {}).get("planned_km")) or _number(s.get("km"))
        race = {"title": s.get("title") or None, "km": round(km, 1) if km else None, "ahead": not s.get("done")}
        monday = native._monday(s["date"])
        if monday not in out or (race["km"] or 0) > (out[monday]["km"] or 0):
            out[monday] = race
    return out


def _add_before(planned: dict[date, float], races: dict[date, dict[str, Any]], before: Mapping[date, Mapping[str, Any]],
                runs: Sequence[Mapping[str, Any]]) -> None:
    """The long runs and races of the plan's weeks before the ones get_plan answers with. A race counts once it was
    run: a run about its length, within a day of it."""
    for monday, week in before.items():
        for s in week["sessions"]:
            if s["type"] == "long":
                planned[monday] = max(planned.get(monday, 0), s["km"])
            elif (any(abs((r["day"] - s["date"]).days) <= 1 and r["km"] >= RACE_RUN * s["km"] for r in runs)
                  and s["km"] > (races.get(monday, {}).get("km") or 0)):
                races[monday] = {"title": s["title"] or None, "km": round(s["km"], 1), "ahead": False}


def _peak(weeks: Sequence[Mapping[str, Any]], frame: Any, current: int, planned_weeks: set[date]) -> dict[str, Any] | None:
    """The plan's longest long runs and the weeks they fall in; None unless every week still to come is written."""
    last = (frame.race_week or frame.total + 1) - 1
    if any(w.monday not in planned_weeks for w in frame.weeks if current < w.n <= last):
        return None
    known = [w for w in weeks if w["plannedKm"]]
    if not known:
        return None
    top = max(known, key=lambda w: w["plannedKm"])
    near = {w["n"]: w["plannedKm"] for w in known if w["plannedKm"] >= top["plannedKm"] - PEAK_WITHIN_KM}
    first = end = top["n"]
    while first - 1 in near:
        first -= 1
    while end + 1 in near:
        end += 1
    if end < current:
        return None     # behind them: nothing is being built to
    kms = [near[n] for n in range(first, end + 1)]
    return {"low": min(kms), "high": max(kms), "from": first, "to": end}


def long_runs(runs: Sequence[Mapping[str, Any]], facts: Mapping[str, Mapping[str, Any]], plan: Any, today: date,
              before: Mapping[date, Mapping[str, Any]] | None = None) -> dict[str, Any] | None:
    """Each week's longest run, against the plan's long run in the weeks that have one."""
    longest: dict[date, float] = {}
    for r in runs:
        longest[r["week"]] = max(longest.get(r["week"], 0), r["km"])
    this = native._monday(today)
    planned, races = _planned_long(plan), _races(plan, today)
    _add_before(planned, races, before or {}, runs)
    frame = getattr(plan, "frame", None)
    current = frame.current(today) if frame else 0
    weeks: list[dict[str, Any]] = []
    peak = None
    if current:
        for w in frame.weeks:
            km, target, race = longest.get(w.monday), planned.get(w.monday), races.get(w.monday)
            # This week's long run may still be to come: until it is run, its bar is the planned one.
            if w.monday == this and km and target and km < 0.9 * target:
                km = None
            # A race week has no long run to plan, so its bar is the race: left out, it read as a hole in the chart.
            if race and race["ahead"] and race["km"] and not target:
                km = None
            weeks.append({"n": w.n, "start": w.monday.isoformat(), "km": round(km, 1) if km else None,
                          "plannedKm": round(target, 1) if target else None,
                          **({"race": {"title": race["title"], "km": race["km"]}} if race else {})})
        peak = _peak(weeks, frame, current, {native._monday(s["date"]) for s in plan.sessions})
    by_date = sum(1 for w in weeks if w["km"]) < 2
    if by_date:
        # No plan running, or one that has only begun: the last 12 weeks by date.
        mondays = [this - timedelta(weeks=i) for i in range(WEEKS - 1, -1, -1)]
        ran = [m for m in mondays if m in longest]
        if len(ran) < 2:
            return None
        weeks = [{"n": i, "start": m.isoformat(), "km": round(longest[m], 1) if m in longest else None,
                  "plannedKm": round(planned[m], 1) if m in planned else None}
                 for i, m in enumerate((m for m in mondays if m >= ran[0]), start=1)]
        peak = None
    drift = [{"date": r["day"].isoformat(), "km": round(r["km"], 1), "bpm": facts[r["id"]]["drift"]}
             for r in sorted(runs, key=lambda r: r["day"], reverse=True)
             if r["type"] == "long" and (facts.get(r["id"]) or {}).get("drift") is not None][:DRIFT_ROWS]
    return {"weeks": weeks, "byDate": by_date, "peak": peak, "drift": drift or None}


# -- records, recap, imported runs -----------------------------------------------------------------------------------

def _at_distance(run: Mapping[str, Any], km: float) -> bool:
    """A race is its course's length however the watch measured it; any other run has to be the distance itself."""
    if run["type"] == "race":
        return abs(run["km"] - km) <= race_result.DISTANCE_TOLERANCE * km
    return 0.995 * km <= run["km"] <= 1.02 * km


def records(runs: Sequence[Mapping[str, Any]], today: date) -> list[dict[str, Any]]:
    """The most of these 12 weeks: the longest run, the biggest week, the quickest at a standard distance."""
    if len(runs) < 3:
        return []
    out = []
    top = max(runs, key=lambda r: r["km"])
    out.append({"title": "Longest run", "date": top["day"].isoformat(), "value": f"{round(top['km'], 1):g} km"})
    weeks: dict[date, float] = {}
    for r in runs:
        weeks[r["week"]] = weeks.get(r["week"], 0) + r["km"]
    if len(weeks) > 1:
        monday = max(weeks, key=lambda m: weeks[m])
        out.append({"title": "Biggest week", "date": monday.isoformat(), "value": f"{round(weeks[monday], 1):g} km",
                    "when": f"Week of {monday.day} {MONTHS[monday.month - 1]}"})
    quickest = []
    for km, name in race_result.RECORD_DISTANCES.values():
        at = [r for r in runs if r["clock"] and _at_distance(r, km)]
        if at:
            quickest.append((km, name, min(at, key=lambda r: r["clock"])))
    for km, name, best in quickest:
        # An easy 5 km, slower a km than their own 10K, is no fastest 5K: they ran one inside the other.
        if not any(longer > km and other["clock"] / longer < best["clock"] / km for longer, _, other in quickest):
            day = f"{best['day'].day} {MONTHS[best['day'].month - 1]}"
            out.append({"title": f"Fastest {name}", "date": best["day"].isoformat(), "value": analysis.clock(best["clock"]),
                        "when": f"{day}, a race" if best["type"] == "race" else day})
    return out


def _month_before(first: date) -> date:
    return (first - timedelta(days=1)).replace(day=1)


def _month_after(first: date) -> date:
    return (first + timedelta(days=31)).replace(day=1)


def recap(runs: Sequence[Mapping[str, Any]], today: date) -> dict[str, str] | None:
    """The last finished month in a sentence, against the month before when that one is all there too."""
    end = today.replace(day=1)
    start = _month_before(end)
    before = _month_before(start)
    if not runs:
        return None
    since = min(r["day"] for r in runs)

    def known(first: date) -> bool:
        return since <= first + timedelta(days=RECAP_LATE_DAYS - 1)

    ran = [r for r in runs if start <= r["day"] < end]
    if len(ran) < RECAP_RUNS or not known(start):
        return None
    km = sum(r["km"] for r in ran)
    text = f"{round(km)} km in {len(ran)} runs, longest {round(max(r['km'] for r in ran), 1):g} km."
    earlier = sum(r["km"] for r in runs if before <= r["day"] < start)
    if earlier and known(before):
        change, name = km / earlier - 1, MONTHS_LONG[before.month - 1]
        text += (f" About the same as {name}." if abs(change) < SAME_MONTH
                 else f" {round(abs(km - earlier))} km {'more' if change > 0 else 'less'} than {name}.")
    return {"month": MONTHS_LONG[start.month - 1], "text": text}


def coming(runs: Sequence[Mapping[str, Any]], every: Sequence[Mapping[str, Any]], facts: Mapping[str, Mapping[str, Any]],
           shown: Mapping[str, Any], plan: Any, today: date, keeps_laps: bool, reading: bool = False) -> list[dict[str, Any]]:
    """The sections still to fill, and how far along each is, for the app to word: {key, have, need}. `shown` is what
    did fill. A section waiting on something other than running more says what (`why`), or isn't promised."""
    fitness, out = shown.get("fitness") or {}, []
    weeks_run = {r["week"] for r in runs}
    if not fitness.get("easy"):
        slow = [r for r in runs if r["type"] == "easy" and r["km"] >= EASY_KM]
        no_hr = len(slow) >= 3 and not any(r["hr"] for r in slow)
        out.append({"key": "easy", "have": len(_easy_weeks(runs)[1]), "need": EASY_WEEKS, **({"why": "heart_rate"} if no_hr else {})})
    if not fitness.get("long"):
        out.append({"key": "long", "have": len(weeks_run), "need": 2})
    # An account whose laps aren't kept can't count up to three, and
    # someone who runs every week, never hard and with nothing hard planned, isn't waiting for this one.
    hard = ("tempo", "intervals")
    does = any(r["type"] in hard for r in runs) or any(s.get("type") in hard for s in getattr(plan, "sessions", None) or [])
    if not fitness.get("quality") and keeps_laps and (does or len(weeks_run) < EASY_WEEKS):
        most = max((len(k["points"]) for k in _rep_kinds(runs, facts).values()), default=0)
        out.append({"key": "quality", "have": most, "need": QUALITY_POINTS, **({"why": "reading"} if reading else {})})
    if not shown.get("recap"):
        first = today.replace(day=1)
        begun = min((r["day"] for r in every), default=today)
        if begun > first + timedelta(days=RECAP_LATE_DAYS - 1):     # too late into this month to speak for it
            first = _month_after(first)
        out.append({"key": "recap", "have": min(RECAP_RUNS, sum(1 for r in every if r["day"] >= first)), "need": RECAP_RUNS,
                    "month": MONTHS_LONG[first.month - 1], "from": _month_after(first).isoformat()})
    return out


def backfill(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """Runs brought in from Garmin Connect's file (official_data.import_csv), known by their ids."""
    from . import official_data

    weeks = {r["week"] for r in runs if r["id"].isdigit() and int(r["id"]) >= official_data.IMPORTED_IDS}
    return {"weeks": len(weeks), "source": "Garmin Connect"} if weeks else None


# -- the answer --------------------------------------------------------------------------------------------------------

def _as_planned(runs: Sequence[Mapping[str, Any]], plan: Any) -> list[Mapping[str, Any]]:
    """The runs, each one that was a planned tempo or interval session typed as the plan has it, as on the run's own
    screen: a session can say what it is in its steps and not in its name. A race or a long run stays one."""
    planned = {str(s["activity_id"]): s["type"] for s in getattr(plan, "sessions", None) or []
               if s.get("activity_id") and s.get("type") in ("tempo", "intervals")}
    return [{**r, "type": planned[r["id"]]} if r["id"] in planned and r["type"] not in ("race", "long") else r for r in runs]


def _section(name: str, make: Callable[[], Any]) -> Any:
    try:
        return make()
    except Exception as exc:  # noqa: BLE001 - one section short, never the screen
        log.warning("progress section %s left out (%s)", name, type(exc).__name__, exc_info=True)
        return None


def sections(activities: Sequence[Mapping[str, Any]], plan: Any, today: date, owner: str | None = None,
             before: Mapping[date, Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """The ProgressExtras: each section from the runs, or left out. Reads the lap cache, so call it on a thread. For an
    owner, whose laps are kept, it also starts reading the laps that are missing."""
    every = [r for r in (_section("run", functools.partial(_run, a, today)) for a in activities) if r]
    every = _section("planned types", lambda: _as_planned(every, plan)) or every
    recent = [r for r in every if r["day"] >= today - timedelta(weeks=WEEKS)]
    # Asked before the laps are looked at: one that arrives in between is shown now and again on the next look.
    wanted = _section("laps wanted", lambda: laps_wanted(recent, owner)) or [] if owner else []
    reading = _section("laps ahead", lambda: read_laps([r["id"] for r in wanted], owner)) or 0 if wanted else 0
    facts = _section("laps", lambda: lap_facts(recent, owner)) or {}
    fitness = {k: v for k, v in {
        "easy": _section("easy", lambda: easy(recent, today)),
        "quality": _section("quality", lambda: quality(recent, facts)),
        "long": _section("long", lambda: long_runs(recent, facts, plan, today, before)),
    }.items() if v}
    out = {k: v for k, v in {
        "fitness": fitness,
        "records": _section("records", lambda: records(recent, today)),
        "recap": _section("recap", lambda: recap(every, today)),
        "backfill": _section("backfill", lambda: backfill(recent)),
    }.items() if v}
    waiting = _section("coming", lambda: coming(recent, every, facts, out, plan, today, owner is not None,
                                                reading > 0 and any(r["type"] != "long" for r in wanted)))
    return {**out, **({"coming": waiting} if waiting else {}), **({"reading": reading} if reading else {})}


def _as_listed(a: Mapping[str, Any]) -> dict[str, Any]:
    """One of get_activities' summaries (Suunto's, Polar's) as a row of Garmin's list."""
    km = _number(a.get("distance_km"))
    return {"activityId": a.get("activity_id"), "activityName": a.get("name"), "activityType": {"typeKey": a.get("type")},
            "startTimeLocal": a.get("start_local"), "distance": km * 1000 if km else None, "duration": a.get("duration_seconds"),
            "averageHR": (a.get("heart_rate") or {}).get("average_bpm")}


async def _activities(since: date, today: date) -> list[dict[str, Any]]:
    """Every activity since a day, from wherever this account's runs come from. Suunto's are the ones it sent, already
    kept; Polar gives its last 30 days, remembered."""
    if user := server_mod._on_suunto():
        rows = await asyncio.to_thread(server_mod.SUUNTO.workouts, user, since, today)
        return [_as_listed(server_mod.suunto_mod.summarise_workout(w)) for w in rows]
    if user := server_mod._on_polar():
        return [_as_listed(server_mod.polar_mod.summarise_exercise(e)) for e in await server_mod._polar_exercises(user)]
    return await native._activities(since, today)


async def _before(plan: Any, today: date) -> dict[date, dict[str, Any]]:
    """What was planned in the plan's weeks before the ones get_plan answers with. Blank weeks, never a failed screen."""
    # A ride plan's weeks are its rides and a triathlon's are time: no planned running to fill in.
    if not plan.frame or (getattr(plan, "garmin", None) or {}).get("measure") in ("time", "ride_km"):
        return {}
    try:
        return await server_mod.planned_before(today, plan.frame.start)
    except Exception as exc:  # noqa: BLE001 - the weeks stay as they were drawn before
        log.warning("progress: the plan's earlier weeks weren't read (%s)", type(exc).__name__)
        return {}


def _fill_weeks(view: dict[str, Any], before: Mapping[date, Mapping[str, Any]]) -> dict[str, Any]:
    """The plan answer with its earlier weeks' planned km, where it has none. Its peak and phases are as they were."""
    summary = view.get("plan")
    if not before or not summary or not summary.get("calendar"):
        return view
    def km(week: Mapping[str, Any]) -> Any:
        found = (before.get(date.fromisoformat(week["start"])) or {}).get("km")
        return week["km"] if week.get("km") is not None or found is None else round(found)
    return {**view, "plan": {**summary, "calendar": [{**w, "km": km(w)} for w in summary["calendar"]]}}


async def _plan_part(today: date, coach: bool) -> tuple[Any, dict[str, Any], dict[date, dict[str, Any]]]:
    plan = await native._plan(today)
    view, before = await asyncio.gather(native.plan_payload(today, coach, plan), _before(plan, today))
    return plan, _fill_weeks(view, before), before


def _longest(rows: Sequence[Mapping[str, Any]], plan: Mapping[str, Any] | None, first: str) -> dict[str, Any] | None:
    """The run the Longest run tile is about, when Free's weeks start after it: in the plan's block, else in the 12 weeks."""
    runs = [r for r in rows if r.get("type") != "race" and r.get("totalKm")]
    block = [r for r in runs if r["date"] >= plan["start"]] if plan and plan.get("currentWeek") and plan.get("start") else []
    top = max(block or runs, key=lambda r: r["totalKm"], default=None)
    return top if top and top["date"] < first else None


def free(body: dict[str, Any], today: date) -> dict[str, Any]:
    """What Free is sent of it (Jan 2): the plan, the tiles, weekly volume and training load, over the last 8 weeks. Fitness, the
    month recap and the best of the last 12 weeks are Pro's: each is a title and a line in `deeper`, and not in the answer.

    weeks    how many a chart shows, this one included. `runs` go one week further: the tiles set four finished weeks against
             the four before.
    longest  the Longest run tile's run, when it is older than that."""
    first = (native._monday(today) - timedelta(weeks=FREE_WEEKS)).isoformat()
    extras = {k: v for k, v in body["plan"]["progress"].items() if k not in ("fitness", "records", "recap")}
    long = (body["plan"]["progress"].get("fitness") or {}).get("long")
    if long and not long["byDate"]:     # the plan strip names each week's planned long run: the plan's own, with nothing run in it
        kept = [{**{k: w.get(k) for k in ("n", "start", "plannedKm")}, "km": None, **({"race": w["race"]} if w.get("race") else {})} for w in long["weeks"]]
        extras["fitness"] = {"long": {"weeks": kept, "byDate": False, "peak": None, "drift": None}}
    extras["coming"] = []       # what is still to fill is Pro's; the averages' own line is the app's
    longest = _longest(body["runs"], body["plan"].get("plan"), first)
    return {**body, "plan": {**body["plan"], "progress": extras}, "runs": [r for r in body["runs"] if r["date"] >= first], "weeks": FREE_WEEKS,
            **({"longest": longest} if longest else {})}


async def payload(today: date, coach: bool = False, pro: str | None = None, split: bool = True) -> dict[str, Any]:
    """Everything Progress draws. pro: "open" or "locked" for someone Daash Pro reaches, who gets `deeper` too
    (progress_deeper.py); None for anyone else, whose answer is as it was. split: whether the app asking draws the locked rows:
    one that doesn't is sent what it was, as its sections would go without a word."""
    from . import progress_deeper, progress_draw

    # Far enough back for the month before last month's; the weeks are the same saved pieces every screen reads.
    since = min(today - timedelta(weeks=WEEKS), _month_before(_month_before(today.replace(day=1))))
    planned, activities = await asyncio.gather(_plan_part(today, coach), _activities(since, today), return_exceptions=True)
    failed = [x for x in (planned, activities) if isinstance(x, BaseException)]
    for exc in failed:
        if not isinstance(exc, Exception):
            raise exc
        try:
            native._raise_for(exc)
        except native.GarminFailed:
            if len(failed) == 2:
                raise       # nothing to show: the app's own error, with its retry
            log.info("progress: one read failed (%s)", type(exc).__name__)
    plan, plan_view, before = (None, None, {}) if isinstance(planned, BaseException) else planned
    listed = [] if isinstance(activities, BaseException) else activities
    runs = [a for a in listed if _section("run", functools.partial(_run, a, today))]
    owner = server_mod.session_mod.current_session().owner if server_mod._saves() else None
    extras = await asyncio.to_thread(sections, runs, plan, today, owner, before)
    if isinstance(activities, BaseException):
        extras.pop("coming", None)      # runs that couldn't be read aren't runs still to be run
    first = (today - timedelta(weeks=WEEKS)).isoformat()
    # The sections ride on the plan answer, where the app's model types them; with no plan answer, on an empty one.
    empty = {"today": today.isoformat(), "currentWeek": native._monday(today).isoformat(), "weeks": [], "block": None,
             "trends": {"load": {"weeks": [], "caption": "", "warning": None}, "prediction": None, "trend": None},
             "basis": None, "plan": None}
    body: dict[str, Any] = {
        "today": today.isoformat(),
        "plan": {**(plan_view or empty), "progress": extras},
        "runs": native.run_rows([a for a in runs if str(a.get("startTimeLocal") or "")[:10] >= first]),
    }
    body["week"] = _section("week", lambda: progress_draw.week(body["runs"], today))
    # Suunto and Polar have no calendar Daash can read: no plan there is how it is, not a failed read.
    no_calendar = server_mod._on_suunto() or server_mod._on_polar()
    if pro:
        try:
            body["deeper"], reading = await progress_deeper.payload(None if isinstance(activities, BaseException) else runs, plan, since, today, pro, extras.get("fitness"))
            if reading:
                extras["reading"] = (extras.get("reading") or 0) + 1    # older runs are coming: the apps ask again
        except Exception as exc:  # noqa: BLE001 - what Pro adds never takes the screen with it
            log.warning("progress: the deeper view was left out (%s)", type(exc).__name__, exc_info=True)
    missing = [name for name, part in (("plan", None if no_calendar else planned), ("runs", activities)) if isinstance(part, BaseException)]
    if missing:
        body["missing"] = missing
    return free(body, today) if pro == "locked" and split else body


def answer(body: dict[str, Any]) -> Any:
    """The response, for both routes: the plan's sentences in the runner's unit, as the Plan screen sends them; the
    runs and the sections stay km and seconds per km, which the shared model turns itself."""
    if units.miles():
        plan = dict(body["plan"])
        extras = plan.pop("progress")
        body = {**body, "plan": {**share.miles_json(plan, own=native.OWN_WORDS), "progress": extras}}
    return native._json(native._sourced(body), as_is=True)
