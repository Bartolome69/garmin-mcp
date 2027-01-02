"""One run, analysed once, for every screen that shows it (1 Dec).

The web app's run screen and the phone app's Run Detail read the same object
from here: the verdict, the stat tiles, the "Planned and run" chart and table,
the rep insights, "compared with last time", the easy-running trend and what
the run counts for. Everything that decides something lives on the server
(analysis.py, run_view.py and this file); the clients only draw it. No model
is called: every line is by rule, and nothing says why a body did what it did.

What it returns is APP.md's "run screen" contract. A key is absent when it is
empty or unknown, never zero.

The reads are the web app's own (the plan, the laps, the recording, the
activity, the workout, the device, the units, the last session like this one
and the easy runs of the weeks before), through the same caches, so a run
opened here costs Garmin nothing more than it always did.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from typing import Any, Awaitable, Callable, Mapping, Sequence

from . import analysis, calibrated, race_result, run_take, run_view, stream, units
from . import gate as gate_mod
from . import server as server_mod
from . import share as share_mod
from .formatting import drop_empty
from .run_view import COMPARE_HR_BPM, COMPARE_PACE_S, delta_phrase  # noqa: F401 - the rules live with the lines they decide

log = logging.getLogger(__name__)

# Sessions drawn in the hard colour, and the race.
HARD_TYPES = {"threshold", "sub", "intervals", "race"}
# What "the last one like it" is called, by the session's type: only these are compared with
# last time. Easy and recovery runs have their own trend (easy_before); a race, a strength
# session or a run that isn't on the plan is compared with nothing.
LIKE_NAMES = {"long": "long run", "threshold": "threshold session", "sub": "threshold session",
              "intervals": "interval session"}
# Sub-threshold and threshold sessions are one family: the plan's name for a session does not
# decide which one a workout is ("Sharpener 4 x 1 km" with 90 s recoveries is classed threshold
# beside "Threshold 3 x 3 km"). Every other type matches only itself, so the same session with
# 120 s recoveries (classed intervals) is compared with nothing in this family.
FAMILIES = {"sub": "threshold", "threshold": "threshold"}
# The one earlier session of the family compared with: the most recent. As on the web app since
# Nov 14 it costs two Garmin reads (its laps and its workout, both cached) and no more; a most
# recent session that can't be compared on leaves the line out rather than reach further back.
MAX_LIKE_CANDIDATES = 1
# Reps whose length differs by more than this share of the earlier session's are not like for
# like (4 x 1 km against 3 x 3 km): the line says so.
SAME_REPS_SHARE = 0.15
# The seconds the earlier sessions' reads are given before the line is left out.
LIKE_WAIT_S = 3
# A run on the day of a session the plan lists as missed is part of it when it covered
# at least this share of its planned distance.
PARTIAL_MIN_SHARE = 0.4
# What the run screens call a run that was Garmin's own easy.
EASY_KINDS = ("easy", "recovery", "long")
# The seconds Garmin's personal records are given before a race goes without a PB.
RECORDS_WAIT_S = 3


class RunUnavailable(Exception):
    """The run's laps couldn't be read from Garmin; cause is what Garmin's read raised."""

    def __init__(self, message: str, cause: BaseException | None = None) -> None:
        super().__init__(message)
        self.cause = cause


class NotARun(Exception):
    """The activity is not a run (a ride, strength): there is no run screen for it here."""


# -- the title -----------------------------------------------------------------------

# A run longer than planned is titled by what was run, in the session's own word (Nov 22).
# Sessions built on reps keep their name: "3 x 3 km" says more than its distance.
RAN_ON_TITLE = {"easy": "easy", "recovery": "recovery run", "long": "long run"}


def run_header(name: str, kind: str | None, extra: Mapping[str, Any] | None,
               rows: Sequence[Mapping[str, Any]] | None) -> tuple[str, str | None]:
    """The run screen's title and the muted line under it.

    Nov 22: a run that went on past its plan leads with what was run, the plan
    under it; that line is the one place the planned distance is said (Nov 24).
    """
    if not extra:
        return name, None
    word = RAN_ON_TITLE.get(kind or "")
    if word and not any(r.get("rep") for r in rows or []):
        # Nov 24: "8km easy + strides" run to 10.4 reads "10.4 km easy + strides".
        name = f"{extra['ran_km']:g} km {word}" + (" + strides" if "stride" in name.lower() else "")
    return name, (f"Planned {'about ' if extra.get('about') else ''}{extra['planned_km']:g} km"
                  f" · ran {extra['extra_km']:g} km extra")


def row_colours(rows: list[dict[str, Any]], colour: str) -> None:
    """Warm-up and cool-down easy, reps in the session's colour; of a long run's
    parts, the steady ones long and the quicker ones (a goal-pace finish) hard.
    Recoveries and extra laps are easy running too."""
    for r in rows:
        if r.get("kind") in ("warmup", "cooldown", "extra", "recovery"):
            # A long run is blue end to end, as its bar and card draw it (Nov 14).
            r["colour"] = "long" if colour == "long" and r["kind"] != "recovery" else "easy"
        elif r.get("kind") == "strides":
            # Quick, short and few: the hard colour, whatever the run around them.
            r["colour"] = "hard"
        elif r.get("rep") or colour != "long":
            r["colour"] = colour
        else:
            # The quicker stretch, as analysis marked it (Nov 14: the slowest
            # target was picked by its text, so "125–148 bpm" against "3:46–3:56"
            # coloured the half-marathon-pace 3 km as the steady part).
            r["colour"] = "hard" if r.get("quick") else "long"
        r.pop("quick", None)


# -- the last session like this one --------------------------------------------------

def family(kind: str | None) -> str | None:
    return FAMILIES.get(kind or "", kind)


def same_family(a: str | None, b: str | None) -> bool:
    """Whether two session types are one kind of session for "compared with last time"."""
    return bool(a) and family(a) == family(b)


def _day_of(session: Mapping[str, Any]) -> str:
    return str(session.get("done_on") or session.get("date") or "")[:10]


def pick_like(sessions: Sequence[Mapping[str, Any]], row: Mapping[str, Any] | None,
              activity_id: int) -> list[dict[str, Any]]:
    """The earlier sessions this one is compared with, most recent first, at most MAX_LIKE_CANDIDATES.

    This must be a plan row of a compared type (LIKE_NAMES). The candidates are plan
    sessions of the same family (same_family) that have a run, are not this one, and were
    run on an earlier day (strictly: two on one day are not "last time")."""
    if not row or row.get("type") not in LIKE_NAMES:
        return []
    day = _day_of(row)
    earlier = [dict(s) for s in sessions
               if same_family(s.get("type"), row["type"]) and s.get("activity_id")
               and s.get("activity_id") != activity_id and _day_of(s) and _day_of(s) < day]
    earlier.sort(key=_day_of, reverse=True)
    return earlier[:MAX_LIKE_CANDIDATES]


def _usable(figures: Mapping[str, Any] | None, kind: str | None) -> bool:
    """A hard session is compared on its reps (at least two), a long run on its quicker stretch."""
    if not figures:
        return False
    return bool(figures.get("reps")) if kind != "long" else bool(figures.get("part"))


async def last_like(plan: Mapping[str, Any], row: Mapping[str, Any] | None, activity_id: int) -> dict[str, Any] | None:
    """The most recent earlier session of the same family whose figures can be compared, with those figures."""
    from . import app as app_mod

    for last in pick_like(app_mod._sessions(plan), row, activity_id):
        aid = app_mod.activity_key(last["activity_id"])
        laps, workout = await asyncio.gather(server_mod._call(lambda c, aid=aid: c.get_activity_splits(aid)),
                                             app_mod._workout(last.get("workout_id")), return_exceptions=True)
        if isinstance(laps, Exception):
            continue
        laps = calibrated.listed_laps(laps, calibrated.row_km(last))
        workout = None if isinstance(workout, Exception) else workout
        figures = analysis.analyse(workout, laps, last.get("type"), story=True).get("figures")
        if not _usable(figures, row.get("type") if row else None):
            continue
        when = date.fromisoformat(_day_of(last))
        return {"figures": figures, "name": app_mod._display(last.get("name")), "activity_id": aid,
                "day": when.isoformat(), "day_text": f"{when.day} {app_mod.MONTHS[when.month - 1]}"}
    return None


def compare(this: Mapping[str, Any] | None, before: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """"Compared with last time", from this run's figures and last_like's answer; None when there is nothing to say."""
    if not this or not before:
        return None
    line = run_view.last_time(this, before["figures"], before["day_text"])
    if not line:
        return None
    name = share_mod.miles_text(before["name"]) if units.miles() else before["name"]
    return drop_empty({"text": line["text"], "day": before["day"], "day_text": before["day_text"],
                       "name": name, "activity_id": before["activity_id"], "note": _structure_note(line, name),
                       **{k: v for k, v in line.items() if k != "text"}})


def _structure_note(line: Mapping[str, Any], name: str) -> str | None:
    """What the sentence can't say: that the earlier session was built differently, so pace and
    heart rate are not like for like. None when the reps (or the quicker stretch) are about the same."""
    now, then = line["this"], line["before"]
    if line["basis"] == "quicker stretch":
        ratio = now["km"] / then["km"] if then["km"] else 1.0
        word = ("a longer quicker stretch" if ratio < 1 - SAME_REPS_SHARE
                else "a shorter quicker stretch" if ratio > 1 + SAME_REPS_SHARE else None)
    else:
        a, b = now["km"] / max(now.get("reps") or 1, 1), then["km"] / max(then.get("reps") or 1, 1)
        word = "longer reps" if b > a * (1 + SAME_REPS_SHARE) else "shorter reps" if b < a * (1 - SAME_REPS_SHARE) else None
        if not word and now.get("reps") != then.get("reps"):
            return f"{name} had {then['reps']} reps against {now['reps']} today."
    return f"{name} had {word}, so the two are not like for like." if word else None


async def easy_before(day: str) -> dict[str, Any] | None:
    """The easy runs of 3 to 7 weeks before a run, as one pace and heart rate, from Garmin's activity list."""
    try:
        when = date.fromisoformat(day)
    except ValueError:
        return None
    since = (when - timedelta(days=run_view.TREND_FROM_DAYS)).isoformat()
    until = (when - timedelta(days=run_view.TREND_TO_DAYS)).isoformat()
    try:
        rows = await server_mod._call(lambda c: c.get_activities_by_date(since, until))
    except Exception:  # noqa: BLE001 - no line rather than a wrong one
        return None
    return run_view.easy_then(rows if isinstance(rows, list) else [])


# -- a run on the day of a session the plan lists as missed ---------------------------

def missed_session(plan_sessions: Sequence[Mapping[str, Any]], activity_id: int, day: str) -> dict[str, Any] | None:
    """The session the plan lists as missed on this run's day, when no session on the plan has this run:
    one with a workout and no run of its own."""
    if not day or any(s.get("activity_id") == activity_id for s in plan_sessions):
        return None
    return next((dict(s) for s in plan_sessions
                 if s.get("status") == "missed" and s.get("workout_id") and not s.get("activity_id")
                 and str(s.get("date") or "")[:10] == day and s.get("sport", "run") == "run"), None)


def partial_of(session: Mapping[str, Any] | None, workout: Mapping[str, Any] | None, ran_km: float) -> dict[str, Any] | None:
    """{date, name, planned_km, ran_km} when a run covered at least PARTIAL_MIN_SHARE of the missed
    session's planned distance (the plan's own figure, else estimated from its workout), else None.

    Below that share it is not part of that session: the run reads as one that isn't on the plan.
    (At 70% of its planned time the plan matches a run to a session on its own; between the two it
    is the plan that says missed and the run says what was done.)"""
    if not session or not workout:
        return None
    planned = session.get("planned_km")
    if not planned:
        from .plan import planned_distance_m

        planned = planned_distance_m(dict(workout)) / 1000
    if not planned or ran_km < PARTIAL_MIN_SHARE * planned:
        return None
    return {"date": str(session["date"])[:10], "name": session.get("name"), "planned_km": round(float(planned), 1),
            "ran_km": round(ran_km, 1)}


# -- a session saved as several recordings (Dec 24) -------------------------------------

def other_runs(row: Mapping[str, Any] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The recordings a session was saved as beside its main one, as the match lists them: those before it, those after."""
    runs = [dict(r) for r in ((row or {}).get("match") or {}).get("runs") or [] if r.get("activity_id")]
    main = next((i for i, r in enumerate(runs) if str(r["activity_id"]) == str((row or {}).get("activity_id"))), None)
    return ([], []) if main is None else (runs[:main], runs[main + 1:])


def listed_laps(run: Mapping[str, Any]) -> list[dict[str, Any]]:
    """A recording as one lap, from the match's own figures: when its laps aren't read, or can't be."""
    return analysis.other_laps([{"distance": float(run.get("km") or 0) * 1000, "duration": run.get("seconds")}], run["activity_id"])


def listed_runs(row: Mapping[str, Any] | None) -> dict[str, list[list[dict[str, Any]]]]:
    """analysis.analyse's before and after from the match alone, with nothing read."""
    before, after = other_runs(row)
    return {"before": [listed_laps(r) for r in before], "after": [listed_laps(r) for r in after]}


async def read_runs(runs: Sequence[Mapping[str, Any]]) -> list[tuple[Any, Any]]:
    """(laps, recording) of each, None for one that couldn't be read."""
    from . import app as app_mod

    ids = [app_mod.activity_key(r["activity_id"]) for r in runs]
    found = await asyncio.gather(
        *(server_mod._call(lambda c, aid=aid: c.get_activity_splits(aid)) for aid in ids),
        *(server_mod._call(lambda c, aid=aid: c.get_activity_details(aid, 2000, 0)) for aid in ids), return_exceptions=True)
    found = [None if isinstance(f, BaseException) else f for f in found]
    # A treadmill cool-down's corrected distance is in the match's own figures.
    return [(calibrated.listed_laps(laps, r.get("km")), rec)
            for r, laps, rec in zip(runs, found[:len(ids)], found[len(ids):])]


def _lap_items(raw: Any) -> list[Any]:
    return list((raw.get("lapDTOs") if isinstance(raw, Mapping) else raw) or [])


def whole_activity(activity: Mapping[str, Any] | None, laps: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The main run's activity with the whole session's distance, time and heart rate, for the shared card."""
    metres, seconds, hr = sum(l["metres"] for l in laps), sum(l["seconds"] for l in laps), analysis._weighted_hr(laps)
    totals = drop_empty({"distance": metres, "duration": seconds, "movingDuration": seconds, "averageHR": hr,
                         "averageSpeed": metres / seconds if seconds else None})
    found = dict(activity or {})
    return {**found, "summaryDTO": {**(found.get("summaryDTO") or {}), **totals}}


def _run_words(run: Mapping[str, Any]) -> str:
    """One recording in a few words: "07:46 · 2.0 km"."""
    size = f"{float(run['km']):.1f} km" if run.get("km") else f"{round(float(run.get('seconds') or 0) / 60)} min"
    return " · ".join(x for x in (run.get("at"), size) if x)


def outing(row: Mapping[str, Any] | None, part_of: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """What the screen says of a session saved as several runs, and the runs it opens: on the session's
    own screen, the others; on one of theirs, the session."""
    from . import app as app_mod

    if part_of:
        return {"text": "Counted together with", "runs": [{"activity_id": str(part_of["activity_id"]),
                                                          "text": app_mod._display(part_of.get("name"))}]}
    before, after = other_runs(row)
    others = before + after
    if not others:
        return None
    return {"text": f"{len(others) + 1} runs counted together",
            "runs": [{"activity_id": str(r["activity_id"]), "text": _run_words(r)} for r in others]}


# -- a run shorter than its session (Dec 26) --------------------------------------------

def short_of(row: Mapping[str, Any] | None, steps: Sequence[Mapping[str, Any]] | None) -> dict[str, Any] | None:
    """{text: "8 of 12 km", on: "Heart rate on target"} for a run the plan's match counts as partial (under 85%
    of the session), else None. "On target" beside a run a third short read as if the whole session was done:
    on says what was on target, from what the steps asked for, for the status line to use in its place."""
    from . import app as app_mod

    match = (row or {}).get("match") or {}
    if (row or {}).get("completion") != "partial" or not match.get("actual_km") or not match.get("planned_km"):
        return None
    targets = [str(s["target"]) for s in steps or [] if s.get("target") and not s.get("compact")]
    kinds = {"Heart rate" if "bpm" in t else "Pace" for t in targets}
    return drop_empty({"text": f"{app_mod._km(match['actual_km'])} of {app_mod._km(match['planned_km'])} km",
                       "on": f"{kinds.pop()} on target" if len(kinds) == 1 else None})


# -- what it counts for ---------------------------------------------------------------

def effect(plan: Mapping[str, Any], row: Mapping[str, Any] | None, today: date,
           partial: Mapping[str, Any] | None = None, part_of: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """What the run counts for: done on the plan (and what is next), a part of a session the plan
    still shows as not done, or not on the plan."""
    from . import app as app_mod

    if partial:
        return {"head": "Part of the session",
                "sub": f"Covered {partial['ran_km']:g} of {partial['planned_km']:g} km of {app_mod._display(partial['name'])}. "
                       "The plan still shows it as not done."}
    if not row and part_of:
        return {"head": "Part of the session",
                "sub": f"Counted with your other {'run' if len(part_of['match']['runs']) == 2 else 'runs'} "
                       f"that day as {app_mod._display(part_of.get('name'))}."}
    if not row:
        return {"head": "Not on the plan", "sub": "It counts toward this week's distance. Nothing on the plan changes."}
    status = str(row.get("status") or "")
    moved = status == "done, moved" and row.get("done_on")
    week = next((w for w in plan.get("weeks") or [] if row in (w.get("sessions") or [])), {})
    nxt, upcoming = None, None
    if week.get("current"):
        nxt = app_mod._next(plan, today)
        if nxt:
            upcoming = {"date": str(nxt["date"])[:10], "name": app_mod._display(nxt.get("name")),
                        "when": app_mod._when(date.fromisoformat(nxt["date"]), today)}
        rest = "The rest of the week stays as planned." + (
            f" Next: {upcoming['when']}, {upcoming['name']}." if upcoming else "")
    else:
        rest = f"{week.get('done', 1)} of {week.get('planned', 1)} sessions done that week."
    return drop_empty({
        "head": "Counts as done",
        "sub": (f"Run on {app_mod.DAY_NAMES[date.fromisoformat(row['done_on']).weekday()]} instead of "
                f"{app_mod.DAY_NAMES[date.fromisoformat(row['date']).weekday()]}, and it still counts. " if moved else "") + rest,
        "next": upcoming,
    })


# -- which sections a screen draws -------------------------------------------------------

def view_of(kind: str | None, planned: bool, matched: bool, easy_by_garmin: bool) -> str:
    """"steps" (a planned session of reps, matched to its steps: the chart and the step table),
    "easy" (an easy, recovery or long run, or an unplanned run Garmin itself read as easy: the
    verdict, the numbers and how easy running compares) or "plain" (the rest: what was run,
    with its splits)."""
    if planned and kind in EASY_KINDS:
        return "easy"
    if planned and matched:
        return "steps"
    if not planned and easy_by_garmin:
        return "easy"
    return "plain"


def share_text(name: str, when: str | None, verdict: str | None) -> str:
    """One line for the share sheet: "Sharpener 4 × 1 km, Tue 1 Dec: Hit all four reps on target.", written here so no client composes it."""
    return f"{name}, {when}: {verdict}" if when and verdict else f"{name}: {verdict}" if verdict else name


# -- a race (Dec 5) -------------------------------------------------------------------------

def plan_races(plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The races the person has: the plan's (Garmin's calendar and milestones), with a target the runner told the
    coach laid over them, and the goal they set in the app's own plan."""
    races = [dict(r) for r in (plan or {}).get("races") or [] if isinstance(r, Mapping)]
    try:
        from . import native, store

        goal = (store.native_plan(native._person()) or {}).get("goal")
        if isinstance(goal, Mapping) and goal.get("date"):
            races.append({"name": goal.get("name"), "date": str(goal["date"])[:10], "distance_km": goal.get("km"),
                          "target": goal.get("target")})
    except Exception:  # noqa: BLE001 - the plan's races alone, never a failed run screen
        pass
    try:
        from . import coach_memory, native

        # What the runner told the coach (set_race_target, Coach memory) wins over the target the plan was made with.
        races = (coach_memory.with_targets({"races": races}, coach_memory.targets(native._person())) or {}).get("races") or races
    except Exception:  # noqa: BLE001 - no coach targets laid over, never a failed run screen
        pass
    return races


async def personal_best_for(activity_id: int, km: float) -> str | None:
    """The distance word ("half marathon") when Garmin's personal record for that distance is this very run,
    else None: a PB is only said when Garmin's record names this activity."""
    type_id = race_result.record_type_for(km)
    if type_id is None:
        return None
    try:
        records = await asyncio.wait_for(server_mod._call(lambda c: c.get_personal_record()), RECORDS_WAIT_S)
    except Exception:  # noqa: BLE001 - no PB said rather than a wrong one
        return None
    for record in records if isinstance(records, list) else []:
        if (isinstance(record, Mapping) and record.get("typeId") == type_id
                and str(record.get("activityType") or "running") == "running"
                and str(record.get("activityId") or "") == str(activity_id)):
            return race_result.pb_label(km)
    return None


def race_name(plan_race: Mapping[str, Any] | None, activity_name: Any) -> str | None:
    """What to call the race: the plan's name for it, else the run's own name unless the watch made it up."""
    from . import app as app_mod

    named = str((plan_race or {}).get("name") or "").strip()
    if named:
        return app_mod._display(named)
    own = app_mod._display(activity_name).strip() if activity_name else ""
    return None if not own or race_result.GENERIC_NAME.fullmatch(own) else own


def race_question(name: str | None) -> str:
    return f"How did my {name or 'race'} go? What should I take from it, and how should I recover?"


# -- the run ----------------------------------------------------------------------------

async def payload(activity_id: int, on_ride: Callable[..., Awaitable[dict[str, Any]]] | None = None,
                  today: date | None = None, coach: bool = True, strength: bool = True,
                  others: bool = True) -> dict[str, Any]:
    """The run's analysis. A ride is handed to on_ride (the web app draws one in its own terms);
    without it a ride, or any other activity that is not a run, raises NotARun. Raises
    RunUnavailable when the laps cannot be read. today is the day the screen's "Next:" counts from
    (the phone's own date, when it sends one); the person's clock otherwise. coach: whether the answer
    carries the Coach's question for this run (the web app's own switch, the server's; the phone asks
    with ?coach=1 and gets it only when the person has the Coach, so with it off nothing of the Coach's is sent).
    strength: whether the caller can draw a strength session (strength_watch.payload); the phone app asks with
    ?strength=1, and one from before Dec 28 is told it isn't a run, as it always was.
    others: whether the caller can draw a swim, a walk or the rest (sport_detail.payload); the phone app can't yet."""
    from . import app as app_mod
    from . import clock, sport_detail, strength_watch

    # Four reads at once, each asked for once (Nov 3: the chat's whole
    # get_activity_details, then the same laps and recording again, then the
    # activity, took 2-5 seconds). The plan is usually remembered from the
    # screen before, and its workouts with it.
    plan, laps, recording, activity = await asyncio.gather(
        server_mod.get_plan(),
        server_mod._call(lambda c: c.get_activity_splits(activity_id)),
        # The watch's recording, for kilometre splits that are each their own
        # pace. No route: thousands of points nothing here draws.
        server_mod._call(lambda c: c.get_activity_details(activity_id, 2000, 0)),
        server_mod._call(lambda c: c.get_activity(activity_id)), return_exceptions=True)
    # A strength session needs none of its laps.
    lifted = isinstance(activity, Mapping) and strength_watch.is_strength(server_mod._flat_activity(dict(activity)))
    if isinstance(laps, Exception) and not lifted:
        raise RunUnavailable(f"The run's laps couldn't be read: {laps}", laps)
    plan = {} if isinstance(plan, Exception) or app_mod._error(plan) else plan
    recording = None if isinstance(recording, Exception) else recording
    activity = None if isinstance(activity, Exception) else activity
    if lifted:
        if not strength:
            raise NotARun()
        return await strength_watch.payload(activity_id, activity, next(
            (s for s in app_mod._sessions(plan) if s.get("activity_id") == activity_id), None))
    # A treadmill run corrected in Garmin: its laps and recording still say what the watch first measured (Dec 26).
    corrected = calibrated.indoor_metres(activity)
    laps = calibrated.laps(laps, corrected)
    if corrected:
        recording = await gate_mod.gate.cpu(calibrated.recording, recording, corrected)
    sessions = app_mod._sessions(plan)
    row = next((s for s in sessions if s.get("activity_id") == activity_id), None)
    # A cool-down recorded on its own counts with its session, whose own run is another recording (Dec 24).
    part_of = None if row else next((s for s in sessions if any(
        str(r.get("activity_id")) == str(activity_id) for r in (s.get("match") or {}).get("runs") or [])), None)
    if app_mod._is_ride(activity):
        # Nov 15: a ride opened as a run (pace, "Km by km", an easy-running
        # verdict against runs). A ride reads in its own terms.
        if on_ride is None:
            raise NotARun()
        return await on_ride(activity_id, activity, laps, recording, row)
    # A person with no plan has their runs listed as "logged": that is a record of the run, not a
    # session it was meant to be, so it counts as a run that isn't on the plan.
    if row and row.get("status") == "logged":
        row = None
    flat = server_mod._flat_activity(dict(activity or {}))
    if (on_ride is None or not others) and activity and not _is_run(flat):
        raise NotARun()
    if activity and not _is_run(flat):
        # A swim opened with a pace per km and "Planned and run" (Dec 28). It reads by its own figures.
        return await sport_detail.payload(activity_id, flat, row)
    started = None
    start_text = str(flat.get("startTimeLocal") or "")
    if start_text:
        try:
            started = datetime.fromisoformat(start_text.replace(" ", "T").split(".")[0])
        except ValueError:
            started = None
    run_day = str((row or {}).get("done_on") or (row or {}).get("date") or (started.date().isoformat() if started else ""))[:10]
    # The session's other recordings (Dec 24): read with their laps, so the screen is of the whole session.
    before, after = other_runs(row)
    apart = {"before": [], "after": []}
    whole = recording
    if before or after:
        read = await read_runs(before + after)
        sides = [analysis.other_laps(l, r["activity_id"]) or listed_laps(r) for r, (l, _) in zip(before + after, read)]
        apart = {"before": sides[:len(before)], "after": sides[len(before):]}
        main = analysis._laps(laps)
        order = [*zip(apart["before"], (rec for _, rec in read)), (main, recording),
                 *zip(apart["after"], (rec for _, rec in read[len(before):]))]
        whole = await gate_mod.gate.cpu(stream.join, [
            (rec, sum(l["metres"] for l in side), sum(l["seconds"] for l in side)) for side, rec in order])
    laps_in = [l for l in [l for side in apart["before"] for l in side] + analysis._laps(laps)
               + [l for side in apart["after"] for l in side] if l["metres"] or l["seconds"]]
    ran_km = sum(l["metres"] for l in laps_in) / 1000
    # A race (Dec 5): Garmin's event type or a race tag, a race in the plan on the day, or a name that says so.
    how, plan_race = race_result.signals({**(activity or {}), "activityName": (activity or {}).get("activityName")
                                          or flat.get("activityName")}, run_day, ran_km, plan_races(plan),
                                         (row or {}).get("type"))
    # A run on the day of a session the plan lists as missed may be part of it.
    missed = missed_session(sessions, activity_id, started.date().isoformat() if started else "") if not row else None
    # The last session like this one, read while this one's workout is: its
    # line is left out rather than keep the screen waiting.
    like = asyncio.create_task(last_like(plan, row, activity_id)) if row and row.get("type") in LIKE_NAMES else None
    # And the easy runs of 3 to 7 weeks before, for its easy running against them (Nov 14).
    kind_now = (row or {}).get("type")
    easy_by_garmin = run_view.garmin_reads_easy(flat) and not how
    then = (asyncio.create_task(easy_before(run_day))
            if kind_now in EASY_KINDS or (not row and not missed and easy_by_garmin) else None)
    try:
        workout = await app_mod._workout((row or missed or {}).get("workout_id"))
    except Exception:  # noqa: BLE001 - the run reads without its plan
        workout = None
    try:
        device = await server_mod._device_name(flat)
    except Exception:  # noqa: BLE001 - the run shares with "Garmin" alone
        device = None
    try:
        miles = await server_mod._in_miles()
    except Exception:  # noqa: BLE001 - the share link stays in km
        miles = False
    partial = partial_of(missed, workout, ran_km) if missed else None
    # Parses the recording: on the pool's threads, not the event loop (Dec 13).
    shared = (activity or {}, laps, recording)
    if before or after:
        # The shared card is of the whole session too.
        shared = (whole_activity(activity, laps_in),
                  {"lapDTOs": [x for l, _ in read[:len(before)] for x in _lap_items(l)] + _lap_items(laps)
                              + [x for l, _ in read[len(before):] for x in _lap_items(l)]}, None)
    details = await gate_mod.gate.cpu(server_mod.run_brief, *shared,
                                      share_mod.plan_context(plan, activity_id, workout), device, miles)
    summary = details.get("summary") or {}
    kind = (row or {}).get("type") or (partial and missed.get("type")) or ("race" if how else None) or summary.get("type")
    result = analysis.analyse(workout if (row or partial) else None, laps, kind, whole, story=True, **apart)
    if partial and (result.get("alignment") or {}).get("status") == "none":
        # The laps can't be made to line up with that session: this is a run that isn't on the plan.
        partial, kind = None, summary.get("type")
        result = analysis.analyse(None, laps, kind, recording, story=True)
    figures = result.pop("figures", None)
    # A hard session is compared on its reps alone: whole runs of reps and jogs say little.
    if figures and kind in HARD_TYPES and not figures.get("reps"):
        figures = None
    line = None
    if like is not None:
        try:
            line = compare(figures, await asyncio.wait_for(like, LIKE_WAIT_S))
        except Exception:  # noqa: BLE001 - the line is left out, the run still reads
            line = None
    trend, earlier = None, None
    if then is not None:
        try:
            earlier = await asyncio.wait_for(then, LIKE_WAIT_S)
        except Exception:  # noqa: BLE001 - the line is left out, the run still reads
            earlier = None
        if earlier and figures and kind not in HARD_TYPES:
            trend = run_view.easy_trend(figures.get("steady"), earlier, long_run=kind == "long")
    view = view_of(kind, bool(row or partial), bool(result.get("matched")), easy_by_garmin)
    if view == "steps" and not result.get("planned_and_run"):
        view = "plain"
    if view != "easy":
        trend = None
    t = app_mod._type(kind)
    row_colours(result.get("planned_and_run") or [], t["colour"])
    name, planned_line = run_header(
        app_mod._display((row or {}).get("name") or (partial or {}).get("name") or summary.get("name") or "Run"),
        kind, result.pop("extra", None), result.get("planned_and_run"))
    if miles:
        name, planned_line = share_mod.miles_text(name), share_mod.miles_text(planned_line)
        if result.get("verdict"):
            result["verdict"] = share_mod.miles_text(result["verdict"])
    session_runs = outing(row, part_of)
    if session_runs and miles:
        session_runs = {**session_runs, "runs": [{**r, "text": share_mod.miles_text(r["text"])} for r in session_runs["runs"]]}
    race = None
    if how:
        goal_s = race_result.goal_seconds((plan_race or {}).get("target"), ran_km)
        race = race_result.view(
            name=race_name(plan_race, (activity or {}).get("activityName") or summary.get("name")), how=how,
            rows=result.get("splits") or [], total_s=result.get("seconds") or 0, goal_s=goal_s,
            pb_for=await personal_best_for(activity_id, ran_km), has_hr=bool(result.get("has_hr")))
        if race:
            # The flat summary line gives way to the headline; the rest of the card is `race`.
            result["verdict"] = race["headline"]
    when = None
    if started:
        when = f"{app_mod._short_date(started.date())} · {started.strftime('%H:%M')}"
    kicker = (f"{app_mod._short_date(started.date()).upper()} · {started.strftime('%H:%M')}" if started else "") + f" · {t['type_label'].upper()}"
    # A run Garmin gave no laps for has nothing to count: no "Counts as done" for it.
    done = effect(plan, row, today or clock.today(), partial, part_of) if laps_in else None
    short = short_of(row, result.get("planned_and_run")) if done else None
    if short:
        done = {**done, "short": {**short, "text": share_mod.miles_text(short["text"]) if miles else short["text"]}}
    share = (details.get("share_image") or {}).get("url")
    verdict = result.get("verdict")
    answer = drop_empty({
        "activity_id": activity_id, "date": (row or {}).get("date") or (partial or {}).get("date"),
        "kicker": kicker.strip(" ·"), "when": when,
        "name": name, "planned_line": planned_line, "outing": session_runs, **t, "view": view,
        **{k: v for k, v in result.items() if k != "short"},
        "unit": units.unit(), "pace_unit": "/mi" if miles else "/km",
        "race": race,
        "compare": line, "easy_trend": trend,
        "partial_of": partial,
        "effect": done, "share_url": share,
        # A race's headline already names the race.
        "share_text": (verdict if race and race["name"] else
                       share_text(name, app_mod._short_date(started.date()) if started else None, verdict)),
        # The run's own watch, for Garmin's credit by its title (Nov 10).
        "credit": share_mod.attribution(device),
        # Nov 9: an easy session run harder than its target says so here.
        "easy_check": app_mod.easy_check.card(details.get("easy_check")),
        "assistant": app_mod.assistant(),
        "ask": app_mod._ask_links(
            f"Use Daash to look at my race {activity_id} ({race['name'] or name}). How did it go, and how should I recover?"
            if race else f"Use Daash to look at my run {activity_id} ({name}). How did it go against the plan?"),
        "coach": (app_mod._coach(race_question(race["name"]) if race
                                 else f"How did my run{app_mod._on_day(run_day)} ({name}) go against the plan?",
                                 activity_id=activity_id, date=app_mod._day_of(run_day) and run_day) if coach else None),
    })
    # The Coach's line on the run (Dec 28), written here for both apps: with the Coach off it isn't sent.
    if answer.get("coach") and not part_of:
        said = coach_take(answer, plan, sessions, kind, figures, earlier, run_day, ran_km, today or clock.today())
        if said:
            answer["take"] = share_mod.miles_text(said) if miles else said
    return answer


def coach_take(answer: Mapping[str, Any], plan: Mapping[str, Any], sessions: Sequence[Mapping[str, Any]], kind: str | None,
               figures: Mapping[str, Any] | None, earlier: Mapping[str, Any] | None, run_day: str, ran_km: float,
               today: date) -> str | None:
    """run_take.take with what surrounds the run: the next one on the plan, and how long since one this far."""
    from . import app as app_mod

    try:
        day = date.fromisoformat(run_day)
        nxt = run_take.next_run(sessions, day, today)
        if nxt:
            nxt = {**nxt, "name": app_mod._display(nxt["name"])}
        longest = run_take.longest_in(plan, day, ran_km, answer["activity_id"]) if answer.get("view") != "steps" else None
        return run_take.take(answer, kind=kind, figures=figures, then=earlier, nxt=nxt, longest=longest, today=today,
                             turn=sum(map(int, filter(str.isdigit, str(answer["activity_id"])))))
    except Exception:  # noqa: BLE001 - the run reads without its take
        log.exception("coach take")
        return None


def _type_key(flat: Mapping[str, Any]) -> str:
    return str((flat.get("activityType") or {}).get("typeKey") or flat.get("type") or "").lower()


def _is_run(flat: Mapping[str, Any]) -> bool:
    """Whether Garmin calls the activity a run (a track, treadmill or trail run too). An activity
    with no type is taken for one, as the web app always has."""
    from . import recovery

    key = _type_key(flat)
    return not key or any(word in key for word in recovery.RUNS)
