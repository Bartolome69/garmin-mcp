"""Race goal confidence: how well recent training supports the goal race.

A deterministic readiness score from the runner's own training. No model is
called. Garmin's race prediction may nudge the estimate when it is already
known; it is never required and never dominates.

How it goes, in order:

1. The goal: the race the plan builds to and the runner's target (read_target).
2. The estimate: what recent races and hard efforts convert to at the race
   distance, a little slower and wider when the weekly distance or the long
   runs behind it are thin. It never looks at the goal.
3. The factors: each scored against where this runner would be by now, from
   their own plan where it has the week, otherwise from what usually goes with
   the goal time (confidence_benchmarks), eased for the weeks still to build.
4. The gap between the estimate and the goal caps the score, by how much time
   is left to close it, so "On track" can't sit over a goal out of reach.
5. Up to three things to do, worth most first, never more than a safe step.

The score is not a calibrated probability. Screens say so. Missing data is
left out of the average rather than treated as poor training. Future sessions,
rest days, moved sessions and taper weeks do not count as misses.

Works from Garmin activity rows and from Intervals.icu rows (ids such as
"i1001"). Distances stay in kilometres; the app's JSON layer turns written
km figures into miles (share.miles_text), so every sentence here writes a
distance as a plain "12 km", "28 to 32 km" or "4:30 /km".
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Mapping, Sequence

from . import confidence_benchmarks as benchmarks
from . import plan_builder, race_result
from .domain import plan_frame
from .domain.model import finish_time
from .domain.paces import riegel
from .race_result import looks_like_race

log = logging.getLogger(__name__)

# Raised with any change that moves a score or an estimate, so stored weeks and events can be told apart.
ALGORITHM = 3

# Standard distances a race-like effort is recognised against.
STANDARDS = (5.0, 10.0, 21.0975, 42.195)

# Factor weights by race. Pace matters more for a 5K; long runs and volume
# matter more for a marathon. They sum to 1 before missing factors drop out.
WEIGHTS = {
    "5k": {"pace": 0.38, "endurance": 0.08, "volume": 0.16, "consistency": 0.16,
           "efficiency": 0.08, "trend": 0.08, "quality": 0.06},
    "10k": {"pace": 0.32, "endurance": 0.12, "volume": 0.16, "consistency": 0.16,
            "efficiency": 0.08, "trend": 0.08, "quality": 0.08},
    "half": {"pace": 0.24, "endurance": 0.22, "volume": 0.18, "consistency": 0.16,
             "efficiency": 0.08, "trend": 0.06, "quality": 0.06},
    "marathon": {"pace": 0.18, "endurance": 0.28, "volume": 0.20, "consistency": 0.14,
                 "efficiency": 0.08, "trend": 0.06, "quality": 0.06},
}

# Garmin may move the estimated finish by at most this share, and only when
# Daash already has its own estimate from training.
GARMIN_BLEND = 0.10
# Recency fades smoothly (about half weight at a month). A single day never
# steps the weight, so the score stays steady overnight.
LOOKBACK_DAYS = 16 * 7
WINDOW_WEEKS = 6                # weekly distance is averaged over this many
LONG_WEEKS = 8                  # long runs are looked for over this many
RIEGEL = 1.06
# How much today's reading, last week's and the one before count: one run or one quiet week moves
# the answer, and can't turn it over on its own.
SMOOTHING = ((0, 0.60), (7, 0.25), (14, 0.15))
ON_TRACK, BUILDING = 75, 55
HOLD_BAND = 3                   # points a score must pass a band's edge by to leave last week's band
# The most the starting level is let off for the weeks still to build: plan_builder grows a week to
# about 1.6 times where it starts.
GROWTH_MOST = 1.6
# The weekly distance and long runs a race pace needs behind it (Vickers and Vertosick 2016: the usual
# formula is ten minutes or more too fast for about half of marathon runners). At most this much slower.
THIN_MOST = {"half": 0.03, "marathon": 0.08}
# The share of their highest heart rate a runner holds for a race this many minutes long. About 87 to 89% over a
# marathon (PMC3356747, 14 runners, and PMC9566186, 10); the shorter races and the slowest finishes are coaching judgement.
RACE_HEART = ((15, 0.95), (40, 0.93), (90, 0.90), (165, 0.88), (210, 0.87), (300, 0.82))
HEART_DAYS = 56                 # pace against heart rate is read over this many days
HEART_MORE = 8                  # how far past the highest beat in these runs a watch's own maximum is believed
HEART_SHARE = 0.6               # the most it counts for next to a race; a recent race of the distance leaves it nothing
SPREAD_LEAST, SPREAD_MOST = 0.02, 0.14

RUN_TYPES = ("run", "trail", "treadmill", "track", "virtual", "indoor_running")
# What a quality run is called. The Korean words are the ones language.py writes on a watch.
HARD_NAME = re.compile(
    r"\b(tempo|threshold|intervals?|repeats?|reps|vo2|fartlek|race|parkrun|"
    r"time[- ]trial|tt|sub[- ]?t|\d+ ?x ?\d+ ?(?:k|km|m|min|mins|sec|s|mi))\b|템포|역치|인터벌|파크런|대회", re.I)
RACE_NAME = re.compile(r"\b(race|parkrun|time[- ]trial|tt)\b|파크런|대회", re.I)
# "City Half", "Harbour Marathon": a race when it is also the distance and was run hard. "Marathon pace" is a session.
EVENT_NAME = re.compile(r"\b(?:half|marathon)\b(?![- ]?(?:marathon )?(?:pace|effort|block|prep|training|build))|마라톤", re.I)
EASY_NAME = re.compile(r"\b(easy|recovery|long|shakeout|warm[- ]?up|cool[- ]?down)\b|이지|회복|롱런|장거리|조깅", re.I)
QUALITY_TYPES = {"threshold", "sub", "tempo", "intervals", "race"}
CALM_TYPES = {"easy", "recovery", "long"}
KEY_TYPES = QUALITY_TYPES | {"long"}
DONE = ("done", "done, moved")
PAST = ("done", "done, moved", "missed")
AHEAD = ("today", "ahead")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# A recording nobody ran: slower than this is a walk or a watch left on, and a run quicker than the
# marathon world record's pace carried to its distance is a GPS fault. FASTER_THAN_OWN is the same for a
# runner's own usual pace: a 5K race is up to about a third quicker than easy running.
SLOWEST_PACE = 13 * 60
RECORD_MARATHON = 2 * 3600 + 35
FASTER_THAN_OWN = 0.58
LONGEST_RUN_KM = 170

FINISH_WORDS = re.compile(r"^(?:just |to |only )*(?:finish|finishing|complete)(?: it)?$", re.I)

HONEST = ("This is a readiness score from your recent training, not a chance "
          "of hitting the time.")
HOW = ("Daash turns your recent races and hard efforts into a time for your race distance, "
       "newer ones and ones nearer the distance counting for more, and reads how your pace rises with "
       "your heart rate in training. If the weekly distance or "
       "long runs behind it are light, the time gets a little slower and the range wider. "
       "Your training is then compared with where you'd be by now: your own plan's distance "
       "when it has one, and what usually goes with your goal time. The gap to your goal and "
       "the weeks left limit how high the score can go. Three weeks of readings are "
       "averaged, so one run doesn't flip it. Rest days, sessions still ahead, sessions you moved and a "
       "planned taper aren't misses, and missing heart rate is left out, not marked down.")
TARGETS_FROM = ("The training ranges are what runners at your goal time typically do, not requirements. "
                "They come from published studies where there are any, and from coaching judgement "
                "between and beyond them, mostly for 5K, 10K and slower finishes.")


# -- the race and the goal ----------------------------------------------------------------------------

def family(km: float | None) -> str:
    """5k, 10k, half or marathon: the race the weights are for."""
    if not km or km <= 0:
        return "half"
    if km < 7.5:
        return "5k"
    if km < 15:
        return "10k"
    if km < 30:
        return "half"
    return "marathon"


def _standard(km: float) -> str | None:
    return next((d for d, std in plan_builder.DISTANCES.items() if abs(km - std) <= 0.03 * std), None)


def _km_words(km: float) -> str:
    return f"{km:.1f}".removesuffix(".0") + " km"


def distance_words(km: float | None) -> str:
    found = _standard(km) if km else None
    if found:
        return {"5k": "5K", "10k": "10K", "half": "Half marathon", "marathon": "Marathon"}[found]
    return _km_words(km) if km else ""


def race_words(name: Any, km: float | None) -> str:
    """What a sentence calls the race: its name, or "the marathon" when it has none of its own. A name with a
    distance in km in it isn't put in a sentence: the sentence may be turned into miles, and the name must not be."""
    said = str(name or "").strip()
    if said and said.lower() not in ("goal race", "race", "race day") and not re.search(r"\d\s*(?:km|mi)\b", said, re.I):
        return said
    found = _standard(km) if km else None
    if found:
        return {"5k": "the 5K", "10k": "the 10K", "half": "the half marathon", "marathon": "the marathon"}[found]
    return f"the {_km_words(km)} race" if km else "your race"


def read_target(target: Any, km: float | None) -> dict[str, Any]:
    """The runner's target as one time to judge against.

    status: ok, missing, finish_only, or unreadable (something is typed, and it isn't a time anyone
    runs that far in). Reads every form coach_memory.clean_target keeps: "2:40", "2:40:30",
    "sub 2:40" (judged as 2:40) and "2:40 to 2:45", judged against the slower end: reaching the range
    at all is the goal, and a runner inside it shouldn't be told they're behind.
    """
    text = re.sub(r"\s+", " ", str(target or "")).strip()
    if not text or text.lower() in ("none", "no target"):
        return {"status": "missing", "seconds": None, "kind": None, "note": None}
    if FINISH_WORDS.match(text):
        return {"status": "finish_only", "seconds": None, "kind": None, "note": None}
    bare = re.sub(r"^(?:sub|under|below)[\s-]*", "", text, flags=re.I)
    ends = [p.strip() for p in re.split(r"\s*(?:\bto\b|\band\b|–|—|-)\s*", bare) if p.strip()]
    seconds = [_one_time(p, km) for p in ends]
    if not ends or len(ends) > 2 or None in seconds:
        return {"status": "unreadable", "seconds": None, "kind": None, "text": text,
                "note": f"Your target is saved as \"{text}\", which doesn't read as a finish time for "
                        f"{race_words(None, km)}. Change it to judge against a time."}
    if len(ends) == 2:
        slower = max(seconds)  # type: ignore[type-var]
        return {"status": "ok", "seconds": slower, "kind": "range", "text": text,
                "note": f"Your goal is a range, so this is judged against the slower end, {finish_time(slower)}."}
    return {"status": "ok", "seconds": seconds[0], "kind": "sub" if bare != text else "time", "text": text, "note": None}


def _one_time(text: str, km: float | None) -> int | None:
    """One finish time in seconds, inside race_result.goal_seconds' pace bounds. "1:10" for 15 km reads there as
    seventy seconds; read as hours and minutes it is a pace someone runs, so that is what was meant."""
    found = race_result.goal_seconds(text, km)
    if found or not km:
        return found
    hours = re.fullmatch(r"(\d):([0-5]\d)", text)
    return race_result.goal_seconds(f"{text}:00", km) if hours else None


def goal_from_plan(plan: Mapping[str, Any] | None, today: date | None = None) -> dict[str, Any] | None:
    """The race the whole plan builds to (plan_frame._goal_race: one only a later block lists is found too),
    with the runner's own target when set. With today, a race that has been run gives way to the next one."""
    if not isinstance(plan, Mapping):
        return None
    goal = plan_frame._goal_race(plan)
    if goal and today and (_day(goal.get("date")) or today) < today:
        # The race just run may still be on this block: the block after it, or a later goal, comes first.
        later = [r for r in plan.get("races") or [] if r.get("tier") == "goal" and (_day(r.get("date")) or today) >= today]
        after = plan_frame._goal_race({"upcoming_plan": plan.get("upcoming_plan")}) if plan.get("upcoming_plan") else None
        if after and (_day(after.get("date")) or date.min) >= today:
            later.append(after)
        goal = min(later, key=lambda r: str(r["date"]), default=goal)
    if not goal or not _day(goal.get("date")):
        return None
    name = str(goal.get("name") or goal.get("label") or "")
    km = goal.get("distance_km") or goal.get("km")
    try:
        km = float(km) if km else None
    except (TypeError, ValueError):
        km = None
    if not km:
        from .training_plan import km_from_name
        near = next((r for r in plan.get("races") or [] if r.get("distance_km") and _near(r.get("date"), goal["date"])), {})
        km = km_from_name(name) or near.get("distance_km")
    return {"name": name or "Goal race", "date": str(goal["date"])[:10], "km": float(km) if km else None,
            "target": goal.get("target")}


def _near(a: Any, b: Any) -> bool:
    one, two = _day(a), _day(b)
    return bool(one and two and abs((one - two).days) <= 1)


# -- small things -------------------------------------------------------------------------------------

def _day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def _start(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value or "").replace("T", " ")[:19]) if len(str(value or "")) >= 16 else None
    except ValueError:
        return None


def _num(value: Any) -> float | None:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) and n > 0 else None


def _short(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]}"


def _dated(day: date) -> str:
    return f"{DAYS[day.weekday()]} {_short(day)}"


def _k(km: float) -> int:
    return int(math.floor(km + 0.5))


def _span(low: float, high: float) -> str:
    a, b = _k(low), _k(high)
    return f"{a} to {b} km" if a < b else f"{b} km"


def _pace_words(seconds_per_km: float) -> str:
    s = int(round(seconds_per_km))
    return f"{s // 60}:{s % 60:02d} /km"


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _clamp(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, value))


def _line(x: float, points: Sequence[tuple[float, float]]) -> float:
    """Straight lines between points (x ascending), held past either end."""
    if x <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return points[-1][1]


def _round_score(value: float) -> int:
    """Nearest even number, so a one-point wobble does not show."""
    return int(max(0, min(100, round(value / 2.0) * 2)))


def recency(days_ago: int) -> float:
    """Smooth fade, near zero at 16 weeks. A single day never steps the
    weight, so the score stays steady overnight."""
    if days_ago < 0 or days_ago > LOOKBACK_DAYS:
        return 0.0
    return math.exp(-days_ago / 42.0)


# -- runs ---------------------------------------------------------------------------------------------

def _is_run(row: Mapping[str, Any]) -> bool:
    kind = str(row.get("type") or row.get("sport") or "").lower()
    if not kind:
        return True
    return any(word in kind for word in RUN_TYPES) or kind in ("run", "race")


def runs_from_raw(rows: Iterable[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """Activity rows (Garmin or Intervals.icu) as the engine reads them.

    Ids stay as they arrived: a Garmin number or an Intervals.icu "i1001".
    """
    out: list[dict[str, Any]] = []
    for raw in rows or []:
        if not isinstance(raw, Mapping):
            continue
        # Already in the engine's shape (tests, and a second pass).
        if "km" in raw and "date" in raw and "activityId" not in raw and "startTimeLocal" not in raw:
            day, km, secs = _day(raw.get("date")), _num(raw.get("km")), _num(raw.get("seconds"))
            if not day or not km or not secs or not _is_run(raw):
                continue
            out.append({
                "id": None if raw.get("id") is None else str(raw.get("id")),
                "date": day, "start": raw["start"] if isinstance(raw.get("start"), datetime) else _start(raw.get("start")),
                "km": km, "seconds": secs, "hr": _hr(raw.get("hr")), "max_hr": _hr(raw.get("max_hr")),
                "climb": _num(raw.get("climb")), "name": str(raw.get("name") or ""),
                "race": bool(raw.get("race")), "type": str(raw.get("type") or "run"),
            })
            continue
        kind = str(((raw.get("activityType") or {}) if isinstance(raw.get("activityType"), Mapping)
                    else {}).get("typeKey") or raw.get("type") or "")
        if kind and not _is_run({"type": kind}):
            continue
        when = raw.get("startTimeLocal") or raw.get("start_local") or raw.get("date")
        day = _day(when)
        km = _num(raw.get("distance_km")) or (_num(raw.get("distance")) or 0) / 1000
        secs = next((s for s in (_num(raw.get(k)) for k in ("movingDuration", "duration", "duration_seconds", "seconds")) if s), None)
        if not day or km < 1.0 or not secs:
            continue
        hr = raw.get("averageHR")
        if hr is None and isinstance(raw.get("heart_rate"), Mapping):
            hr = raw["heart_rate"].get("average_bpm")
        aid = raw.get("activityId", raw.get("activity_id", raw.get("id")))
        out.append({
            "id": None if aid is None else str(aid),
            "date": day, "start": _start(when), "km": km, "seconds": secs,
            "hr": _hr(hr), "max_hr": _hr(raw.get("maxHR")),
            "climb": _num(raw.get("elevationGain") or raw.get("elevation_gain_m")),
            "name": str(raw.get("activityName") or raw.get("name") or ""),
            "race": bool(raw.get("race")) or looks_like_race(raw),
            "type": kind or "run",
        })
    return out


def _hr(value: Any) -> float | None:
    hr = _num(value)
    return hr if hr and 80 <= hr <= 230 else None


def _pace(run: Mapping[str, Any]) -> float:
    return float(run["seconds"]) / float(run["km"])


def _median(values: Sequence[float]) -> float | None:
    found = sorted(values)
    return found[len(found) // 2] if found else None


def _same_recording(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Two rows of one run: the watch's and another app's copy. Two real runs of the same length on one day
    start at different times, so with both times known only an overlap counts."""
    if a["date"] != b["date"]:
        return False
    close = abs(a["km"] - b["km"]) <= 0.04 * max(a["km"], b["km"])
    if a.get("start") and b.get("start"):
        first, second = sorted((a, b), key=lambda r: r["start"])
        return close and (second["start"] - first["start"]).total_seconds() < max(300, 0.5 * first["seconds"])
    return (abs(a["km"] - b["km"]) <= 0.01 * max(a["km"], b["km"])
            and abs(a["seconds"] - b["seconds"]) <= 0.01 * max(a["seconds"], b["seconds"]))


def clean_runs(runs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One row a run, with recordings nobody ran taken out, and each marked with how far its pace can be trusted.

    pace_ok: whether it can speak for race pace at all. trust: 1 on the road, less on a trail, hills or a treadmill,
    whose paces don't carry over.
    """
    kept: list[dict[str, Any]] = []
    for run in sorted(runs, key=lambda r: (r["date"], str(r.get("start") or ""), -r["km"], str(r.get("id") or ""))):
        if run["km"] > LONGEST_RUN_KM:
            continue
        # Faster than the world has run that far: distance and pace are both wrong.
        if run["seconds"] < 0.97 * riegel(RECORD_MARATHON, 42.195, max(run["km"], 1.0)):
            continue
        twin = next((k for k in kept[-4:] if _same_recording(k, run)), None)
        if twin:
            # Keep the one that knows more: heart rate, and that it was a race.
            twin["hr"] = twin.get("hr") or run.get("hr")
            twin["race"] = twin["race"] or bool(run.get("race"))
            continue
        kept.append(dict(run))
    usual = _median([_pace(r) for r in kept if r["km"] >= 3 and _pace(r) <= SLOWEST_PACE])
    out = []
    for r in kept:
        pace = _pace(r)
        if usual and len(kept) >= 6 and pace < usual * FASTER_THAN_OWN:
            continue  # nobody runs that much quicker than they usually do: the distance is wrong
        kind = str(r.get("type") or "").lower()
        trust = 1.0
        if "trail" in kind:
            trust = 0.35
        elif "treadmill" in kind or "indoor" in kind or "virtual" in kind:
            trust = 0.5
        if r.get("climb") and r["climb"] / r["km"] >= 15:
            trust = min(trust, 0.5)
        out.append({**r, "pace_ok": pace <= SLOWEST_PACE, "trust": trust})
    return out


def _long_days(runs: Sequence[Mapping[str, Any]]) -> list[float]:
    """The longest continuous running of each day, longest first: a run saved in two parts is one run."""
    by_day: dict[date, list[Mapping[str, Any]]] = {}
    for r in runs:
        by_day.setdefault(r["date"], []).append(r)
    out = []
    for rows in by_day.values():
        best = max(r["km"] for r in rows)
        timed = sorted((r for r in rows if r.get("start")), key=lambda r: r["start"])
        total, end = 0.0, None
        for r in timed:
            gap = (r["start"] - end).total_seconds() if end else 0
            # Two recordings that overlap are two copies, or a mistake: only one after the other is one long run.
            total = total + r["km"] if end and -120 <= gap <= 30 * 60 else r["km"]
            end = r["start"] + timedelta(seconds=r["seconds"])
            best = max(best, total)
        out.append(best)
    return sorted(out, reverse=True)


# -- the plan -----------------------------------------------------------------------------------------

def sessions_from_plan(plan: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Every planned session get_plan already marked done, moved, missed or ahead."""
    out = []
    for week in (plan or {}).get("weeks") or []:
        for s in week.get("sessions") or []:
            found = _session(s)
            if found:
                out.append(found)
    return out


def _session(raw: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping):
        return None
    day = _day(raw.get("date"))
    if not day:
        return None
    return {
        "date": day,
        "type": str(raw.get("type") or ""),
        "status": str(raw.get("status") or ""),
        "km": _num(raw.get("planned_km")) or _num(raw.get("km")),
        "actual_km": _num(raw.get("actual_km")),
        "optional": bool(raw.get("optional")),
        "name": str(raw.get("name") or ""),
        "run": str(raw.get("kind") or raw.get("sport") or "run") in ("run", "running"),
        "activity_id": None if raw.get("activity_id") is None else str(raw["activity_id"]),
    }


def planned_weeks(plan: Mapping[str, Any] | None) -> dict[date, float]:
    """The running distance the plan has in each week, by its Monday. Weeks it can't say are left out: a week with
    a session of unknown length would read as an easy one."""
    out: dict[date, float] = {}
    if not isinstance(plan, Mapping) or plan.get("source") == "log" or plan.get("primary") == "ride":
        return out
    for week in plan.get("weeks") or []:
        monday, km = _day(week.get("starts")), _num(week.get("planned_km"))
        runs = [s for s in week.get("sessions") or [] if str(s.get("kind") or s.get("sport") or "run") == "run"]
        if monday and km and not any(s.get("distance_incomplete") or not s.get("planned_km") for s in runs):
            out[monday] = km
    return out


# -- the estimate: what training says today, before anyone looks at the goal ------------------------------

def _near_standard(km: float) -> float | None:
    return next((std for std in STANDARDS if abs(km - std) / std <= 0.03), None)


def _mark_efforts(runs: list[dict[str, Any]], sessions: Sequence[Mapping[str, Any]]) -> None:
    """Whether each run was a race or a hard session, said once: by the planned session it was matched to, then by
    its effort, then by its name."""
    planned = {s["activity_id"]: s["type"] for s in sessions if s.get("activity_id")}
    top = max((r["max_hr"] or r["hr"] or 0 for r in runs), default=0) if sum(1 for r in runs if r.get("hr")) >= 6 else 0
    usual = _median([_pace(r) for r in runs if r["km"] >= 3 and r["pace_ok"]])
    for r in runs:
        kind = planned.get(r["id"]) if r.get("id") else None
        r["race"] = r["race"] or kind == "race"
        if kind in QUALITY_TYPES or kind in CALM_TYPES:
            r["hard"] = kind in QUALITY_TYPES
        elif top and r.get("hr") and r["hr"] >= 0.87 * top and usual and _pace(r) <= usual * 0.97:
            r["hard"] = True
        else:
            r["hard"] = bool(HARD_NAME.search(r["name"])) and not EASY_NAME.search(r["name"])
        # Whether it was run hard enough to be a race: by heart rate when there is one, by pace when there isn't.
        r["raced"] = r["hr"] >= 0.87 * top if top and r.get("hr") else None
        if (r["raced"] and kind not in QUALITY_TYPES and kind not in CALM_TYPES and EVENT_NAME.search(r["name"])
                and (_near_standard(r["km"]) or 0) > 15 and usual and _pace(r) <= usual * 0.92):
            r["race"] = True
        # A tempo run that happens to be 10 km isn't a 10K race, however quick.
        r["session"] = not r["race"] and (kind in QUALITY_TYPES or bool(
            HARD_NAME.search(r["name"]) and not RACE_NAME.search(r["name"])))


def _convert(seconds: float, from_km: float, to_km: float) -> float:
    """Riegel to the goal distance. A short race stretched to a marathon is
    pulled back: Riegel is optimistic over that gap, and a fast 5K is not a
    marathon."""
    predicted = riegel(seconds, from_km, to_km, RIEGEL)
    ratio = to_km / from_km if from_km else 1
    # 2% at twice the distance and 4% from four times, as straight lines: no step at 2 or 4.
    return predicted * _line(ratio, ((1.0, 1.0), (2.0, 1.02), (4.0, 1.04)))


def _relevance(from_km: float, goal_km: float) -> float:
    """How much a race at from_km says about the goal. Same distance: 1."""
    return max(0.25, math.exp(-1.1 * abs(math.log(from_km / goal_km))))


def _steady_mean(samples: Sequence[tuple[float, float]]) -> float:
    """A weighted mean one odd sample can't pull far. With others to go by, an effort well slower than the middle
    one wasn't raced (a parkrun jogged with a friend), and one well quicker counts only as a bit quicker."""
    ordered = sorted(samples)
    half, run_up, middle = sum(w for _, w in ordered) / 2, 0.0, ordered[0][0]
    for value, w in ordered:
        run_up += w
        middle = value
        if run_up >= half:
            break
    if len(ordered) >= 3:
        ordered = [(max(v, middle * 0.95), w) for v, w in ordered if v <= middle * 1.08]
    return sum(v * w for v, w in ordered) / sum(w for _, w in ordered)


def _thin_weight(km: float) -> float:
    """How much of THIN_MOST applies: none up to 15 km, the half's at the half, the marathon's at the marathon."""
    return _line(math.log(max(km, 1.0)), ((math.log(15), 0.0), (math.log(21.0975), THIN_MOST["half"]),
                                          (math.log(42.195), THIN_MOST["marathon"])))


def _from_heart(pool: Sequence[Mapping[str, Any]], as_of: date, goal_km: float, max_hr: float | None = None) -> float | None:
    """A finish from how pace rises with heart rate in training, read on to race effort. A run's warm-up and rests
    pull its pace and its heart rate down together, so interval days and easy days sit on one line, where a
    session's average pace alone makes it look slow. None unless there are easy and hard days to draw the line.

    max_hr: the maximum the watch is set to. Training rarely reaches it, so without it this errs slow."""
    peaks = sorted((r["max_hr"] for r in pool if r.get("max_hr")), reverse=True)
    seen = [r for r in pool if r.get("hr") and r["trust"] == 1.0 and r["km"] >= 4 and (as_of - r["date"]).days <= HEART_DAYS]
    if len(peaks) < 8 or len(seen) < 8:
        return None
    top = peaks[1]                      # the second highest: one spike on the wrist isn't a maximum
    if max_hr and max_hr > top:
        top = min(max_hr, top + HEART_MORE)
    beats = sorted(r["hr"] for r in seen)
    if beats[-3] - beats[len(beats) // 4] < 12:
        return None
    points = [(r["hr"], 1000 / _pace(r), math.exp(-(as_of - r["date"]).days / 28)) for r in seen]
    total = sum(w for _, _, w in points)
    hr_mean, v_mean = sum(h * w for h, _, w in points) / total, sum(v * w for _, v, w in points) / total
    across = sum(w * (h - hr_mean) ** 2 for h, _, w in points)
    both = sum(w * (h - hr_mean) * (v - v_mean) for h, v, w in points)
    up = sum(w * (v - v_mean) ** 2 for _, v, w in points)
    if both <= 0 or not up or both * both / (across * up) < 0.5:
        return None                     # pace doesn't follow heart rate here: hills, heat, or a loose strap
    seconds = goal_km * 1000 / v_mean
    for _ in range(12):                 # a longer race is run at a lower heart rate, and a lower heart rate takes longer
        held = min(top * _line(seconds / 60, RACE_HEART), beats[-1] + 20)
        seconds = goal_km * 1000 / (v_mean + both / across * (held - hr_mean))
    return seconds


def _predict(runs: Sequence[Mapping[str, Any]], as_of: date, goal_km: float, week_avg: float | None,
             longest: float | None, garmin_seconds: int | None, max_hr: float | None = None) -> dict[str, Any] | None:
    """Today's shape at the race distance. Nothing about the goal goes in, so a different goal can't move it."""
    pool = [r for r in runs if r["pace_ok"] and 0 <= (as_of - r["date"]).days <= LOOKBACK_DAYS]
    calm = [_pace(r) for r in pool if r["km"] >= 3 and not r["race"] and not r["hard"]]
    easy = _median(calm) or _median([_pace(r) for r in pool if r["km"] >= 3])
    best: dict[float, float] = {}
    for r in pool:
        std = _near_standard(r["km"])
        if std and not r["session"] and (r["race"] or (easy and r["raced"] is not False and _pace(r) <= easy * 0.92)):
            best[std] = min(best.get(std, math.inf), _pace(r))

    races: list[tuple[float, float]] = []
    named: list[tuple[float, float]] = []       # the ones known to be races, on the road
    hard: list[tuple[float, float]] = []
    newest, near_goal = None, 0.0
    for r in pool:
        std = _near_standard(r["km"])
        # An easy 10 km is not a 10K race: only near the best at that distance, and clearly quicker than easy running.
        raced = r["race"] and r["km"] >= 2.8 or bool(
            std and easy and not r["session"] and r["raced"] is not False and _pace(r) <= easy * 0.92 and _pace(r) <= best[std] * 1.05)
        weight = recency((as_of - r["date"]).days) * r["trust"]
        if raced:
            weight *= _relevance(r["km"], goal_km) * (1.0 if r["race"] else 0.8)
            sample = (_convert(r["seconds"], r["km"], goal_km), weight)
            races.append(sample)
            if r["race"] and r["trust"] == 1.0:
                named.append(sample)
            newest = max(newest or r["date"], r["date"])
            near_goal += weight if r["km"] >= 0.9 * goal_km else 0
        elif r["hard"] and r["km"] >= 3:
            hard.append((_convert(r["seconds"], r["km"], goal_km),
                         weight * _relevance(min(r["km"], goal_km), goal_km)))

    # Easy pace alone says roughly what someone can race: marathon pace is about a minute a km quicker
    # (plan_builder.Paces), and never by more than 18% for the quickest runners.
    recent = [_pace(r) for r in pool if r["km"] >= 3 and not r["race"] and not r["hard"] and r["trust"] == 1.0
              and (as_of - r["date"]).days <= 56]
    from_easy = None
    if len(recent) >= 4:
        pace = _median(recent) or 0
        from_easy = _convert(max(pace - benchmarks.EASY_OVER_MARATHON, pace * 0.82) * 42.195, 42.195, goal_km)

    if named and len(named) < len(races):
        # With a real road race to go by, a hard run or a hilly race slower than it says little: it fades out by 6% slower.
        sure = _steady_mean(named)
        races = named + [(v, w * _clamp(1 - (v / sure - 1) / 0.06, 0, 1)) for v, w in races if (v, w) not in named]
    if races:
        basis = "races"
        mid = _steady_mean(races)
        quicker = [v for v, _ in hard if v < mid]
        if quicker:  # a whole session, warm-up and all, that already beats the races
            mid += (max(min(quicker), mid * 0.95) - mid) * 0.15
        spread = 0.025 if len(races) >= 3 else 0.035
        if newest and (as_of - newest).days > 56:
            spread += 0.01
    elif hard:
        # A session's average has its warm-up and rests in it, so it says "at least this".
        basis = "hard"
        fastest = sorted(hard)[:3]
        mid = sum(v * w for v, w in fastest) / sum(w for _, w in fastest)
        if from_easy and from_easy < mid:
            mid = (mid + from_easy) / 2
        spread = 0.06
    elif from_easy:
        basis, mid, spread = "easy", from_easy, 0.10
    else:
        return None
    # Read from training this errs slow, so a time they've raced is never made slower by it.
    heart = _from_heart(pool, as_of, goal_km, max_hr)
    if heart and 0.75 <= heart / mid <= (1.0 if races else 1.15):
        if races:
            # A race of the distance last week says it all; one from months ago, or a 5K before a marathon, much less.
            share = HEART_SHARE * (1 - min(1.0, sum(w for _, w in races)))
            spread += 0.02 * share / HEART_SHARE
        else:
            # A session's average is only "at least this", so a quicker reading here replaces it.
            basis, share, spread = "heart", 1.0 if heart < mid else 0.5, 0.05
        mid += (heart - mid) * share
    if garmin_seconds and garmin_seconds > 0 and 0.7 <= garmin_seconds / mid <= 1.4:
        mid = mid * (1 - GARMIN_BLEND) + garmin_seconds * GARMIN_BLEND

    # Light training behind a long race: slower and wider, within THIN_MOST. A recent race of the distance
    # itself already has it in, so it counts for less then.
    most = _thin_weight(goal_km)
    if most:
        usual = benchmarks.typical(goal_km, mid)
        missing_km = _clamp(1 - (week_avg or 0) / usual["week"][0], 0, 1)
        missing_long = _clamp(1 - (longest or 0) / usual["long"][0], 0, 1)
        known = near_goal / sum(w for _, w in races) if races else 0.0
        thin = min(1.0, missing_km + 0.7 * missing_long)
        mid *= 1 + most * thin * (1 - 0.7 * known)
        spread += 0.4 * most * thin
    return {"seconds": mid, "spread": spread, "basis": basis, "efforts": len(races) or len(hard),
            "newest": newest, "easy": easy}


# -- the factors: how the training behind the goal looks, on one day -----------------------------------------

def _window(as_of: date, race_day: date, taper_days: int) -> date:
    """The last day whose training counts as building. In a taper that is the day before it began: running less
    now is the plan, not a loss."""
    return min(as_of, race_day - timedelta(days=taper_days)) if as_of <= race_day else as_of


def _taper_days(km: float) -> int:
    return 7 * len(plan_builder.TAPERS[family(km)])


def _growth(build_weeks: float) -> float:
    """How much more someone can be running by the peak, building as plan_builder builds: what the start is let off."""
    whole = int(build_weeks)
    at = [plan_builder.reach(40, w + 1, 4, False) / 40 for w in (whole, whole + 1)]
    return min(GROWTH_MOST, at[0] + (at[1] - at[0]) * (build_weeks - whole))


def _week_average(runs: Sequence[Mapping[str, Any]], end: date) -> tuple[float, int]:
    """(km a week over the window, weeks of it there is anything to go by). Someone whose first run on record was
    three weeks ago is averaged over three weeks, not marked down for weeks nobody saw."""
    first = min((r["date"] for r in runs), default=end)
    weeks = max(1, min(WINDOW_WEEKS, math.ceil(((end - first).days + 1) / 7)))
    start = end - timedelta(days=7 * weeks - 1)
    return sum(r["km"] for r in runs if start <= r["date"] <= end) / weeks, weeks


def _measure(runs: Sequence[dict[str, Any]], sessions: Sequence[Mapping[str, Any]], as_of: date, race_day: date,
             goal_km: float, target: int | None, garmin_seconds: int | None, plan_weeks: Mapping[date, float],
             past: Sequence[Mapping[str, Any]], max_hr: float | None = None) -> dict[str, Any]:
    """Every factor as it stood on one day. Runs and sessions after it are not looked at."""
    seen = [r for r in runs if 0 <= (as_of - r["date"]).days <= LOOKBACK_DAYS]
    done = [s for s in sessions if s["date"] < as_of or (s["date"] == as_of and s["status"] in DONE)]
    taper_days = _taper_days(goal_km)
    end = _window(as_of, race_day, taper_days)
    build_weeks = max(0.0, ((race_day - as_of).days - taper_days) / 7)
    taper = 0 <= (race_day - as_of).days <= taper_days
    before = [r for r in seen if r["date"] <= end]
    avg, avg_weeks = _week_average(before, end)
    longs = _long_days([r for r in before if r["date"] > end - timedelta(weeks=LONG_WEEKS)])
    estimate = _predict(seen, as_of, goal_km, avg, longs[0] if longs else None, garmin_seconds, max_hr)
    easy = (estimate or {}).get("easy") or _median([_pace(r) for r in seen if r["pace_ok"]])
    usual = benchmarks.typical(goal_km, target, easy, past)
    growth = _growth(build_weeks)

    factors: dict[str, dict[str, Any]] = {}
    if longs:
        want = usual["long"][0] / growth
        top = longs[:3] if goal_km > 15 else longs[:2]
        several = sum(top) / (3 if goal_km > 15 else 2)
        # The longest one, and the average of the three longest: once isn't a habit.
        x = 0.55 * min(1.0, longs[0] / want) + 0.45 * min(1.25, several / (0.85 * want))
        factors["endurance"] = {"score": _line(x, ((0, 0), (0.5, 32), (1.0, 85), (1.12, 100))), "longest": longs[0],
                                "repeats": sum(1 for v in longs if v >= 0.85 * want), "want": want}
    if len({r["date"] for r in before if r["date"] > end - timedelta(weeks=WINDOW_WEEKS)}) >= min(6, 2 * avg_weeks):
        low, high = (v / growth for v in usual["week"])
        middle = (low + high) / 2
        score = _line(avg / low, ((0, 0), (1.0, 80), (max(1.01, middle / low), 100)))
        found = {"score": score, "avg": avg, "weeks": avg_weeks, "low": low}
        planned = _against_plan(before, plan_weeks, as_of, end, avg)
        if planned:
            found.update(planned)
            found["score"] = 0.7 * _line(planned["share"], ((0, 0), (0.95, 100))) + 0.3 * score
        factors["volume"] = found
    for key, made in (("consistency", _consistency(done, before, as_of, end, taper)), ("quality", _quality(done, seen, as_of, easy)),
                      ("efficiency", _efficiency(seen, as_of)), ("trend", _trend(seen, as_of, goal_km))):
        if made:
            factors[key] = made
    return {"factors": factors, "estimate": estimate, "typical": usual, "avg": avg, "longs": longs, "taper": taper,
            "build_weeks": build_weeks, "growth": growth, "end": end, "easy": easy,
            "weeks": len({(as_of - r["date"]).days // 7 for r in seen})}


def _against_plan(runs: Sequence[Mapping[str, Any]], plan_weeks: Mapping[date, float], as_of: date, end: date,
                  avg: float) -> dict[str, Any] | None:
    """Distance run against the runner's own plan: its last four finished weeks, or, for a plan that has only just
    begun, what they've been running against this week."""
    this = _monday(min(as_of, end))
    finished = [m for m in plan_weeks if m < this and m >= this - timedelta(weeks=4)]
    now = plan_weeks.get(_monday(as_of))
    if len(finished) >= 2:
        asked = sum(plan_weeks[m] for m in finished)
        ran = sum(r["km"] for r in runs if _monday(r["date"]) in finished)
        return {"share": ran / asked, "asked": asked / len(finished), "ran": ran / len(finished), "now": now}
    if now and as_of <= end:
        return {"share": avg / now, "asked": now, "ran": avg, "now": now}
    return None


def _consistency(done: Sequence[Mapping[str, Any]], runs: Sequence[Mapping[str, Any]], as_of: date, end: date,
                 taper: bool) -> dict[str, Any] | None:
    past = [s for s in done if s["type"] != "rest" and not s["optional"] and s["status"] in PAST
            and s["date"] >= as_of - timedelta(weeks=4)]
    if len(past) >= 3:
        weight = lambda s: 0.5 if taper and s["type"] in ("easy", "recovery") else 1.0  # noqa: E731
        total = sum(weight(s) for s in past)
        hits = sum(weight(s) for s in past if s["status"] in DONE)
        return {"score": 100 * hits / total, "done": sum(1 for s in past if s["status"] in DONE), "planned": len(past),
                "moved": any(s["status"] == "done, moved" for s in past),
                "missed_key": sum(1 for s in past if s["status"] == "missed" and s["type"] in KEY_TYPES)}
    # No plan to go by: how many of the last weeks had regular running in them.
    first = min((r["date"] for r in runs), default=None)
    if not first:
        return None
    weeks = min(WINDOW_WEEKS, ((end - first).days + 1) // 7)
    if weeks < 3:
        return None
    days = [len({r["date"] for r in runs if end - timedelta(days=7 * w + 6) <= r["date"] <= end - timedelta(days=7 * w)})
            for w in range(weeks)]
    return {"score": 100 * sum(min(3, d) for d in days) / (3 * weeks), "regular": sum(1 for d in days if d >= 3),
            "weeks": weeks, "missed_key": 0}


def _quality(done: Sequence[Mapping[str, Any]], runs: Sequence[Mapping[str, Any]], as_of: date,
             easy: float | None) -> dict[str, Any] | None:
    """Key sessions: did they cover their distance, and, where the run is to hand, was a quality one run harder than
    easy running. The plan answer doesn't carry each session's target pace, so that is all this claims."""
    keys = [s for s in done if s["run"] and not s["optional"] and s["type"] in KEY_TYPES and s["status"] in PAST
            and s["date"] >= as_of - timedelta(weeks=6)]
    if len(keys) < 2:
        return None
    by_id = {r["id"]: r for r in runs if r.get("id")}
    calm_hr = _median([r["hr"] for r in runs if r.get("hr") and not r["hard"] and not r["race"]])
    hit = checked = hard = 0
    for s in keys:
        if s["status"] not in DONE:
            continue
        covered = not (s["km"] and s["actual_km"] and s["km"] >= 3) or s["actual_km"] + 0.05 >= 0.85 * s["km"]
        run = by_id.get(s.get("activity_id"))
        effort = None
        if s["type"] in QUALITY_TYPES and run and run["pace_ok"] and easy:
            effort = _pace(run) <= easy * 0.97 or bool(run.get("hr") and calm_hr and run["hr"] >= calm_hr + 6)
            checked += 1
            hard += effort
        hit += 0 if not covered else 0.6 if effort is False else 1
    return {"score": _clamp(100 * hit / len(keys)), "total": len(keys), "checked": checked, "hard": hard,
            "covered": sum(1 for s in keys if s["status"] in DONE and (
                not (s["km"] and s["actual_km"] and s["km"] >= 3) or s["actual_km"] + 0.05 >= 0.85 * s["km"]))}


def _efficiency(runs: Sequence[Mapping[str, Any]], as_of: date) -> dict[str, Any] | None:
    easy = [r for r in runs if r.get("hr") and r["km"] >= 4 and r["pace_ok"] and r["trust"] == 1.0
            and not r["race"] and not r["hard"]]
    recent = [r for r in easy if (as_of - r["date"]).days <= 21]
    older = [r for r in easy if 21 < (as_of - r["date"]).days <= 56]
    if len(recent) < 3 or len(older) < 3:
        return None
    # Metres per minute per heartbeat, the middle run of each group: one hot day doesn't make a trend.
    beat = lambda group: _median([(1000 / _pace(r)) * 60 / r["hr"] for r in group]) or 0  # noqa: E731
    change = beat(recent) / beat(older) - 1
    return {"score": _line(change, ((-0.05, 45), (-0.015, 74), (0.01, 78), (0.03, 92))), "change": change}


def _trend(runs: Sequence[Mapping[str, Any]], as_of: date, goal_km: float) -> dict[str, Any] | None:
    def best(since: int, until: int) -> float | None:
        return min((_convert(r["seconds"], r["km"], goal_km) for r in runs if r["race"] and r["pace_ok"] and r["trust"] == 1.0
                    and r["km"] >= 2.8 and until <= (as_of - r["date"]).days <= since), default=None)

    recent, older = best(42, 0), best(98, 43)
    if recent is None or older is None:
        return None
    change = (older - recent) / older  # positive = faster now
    return {"score": _line(change, ((-0.05, 45), (-0.01, 72), (0.0, 76), (0.02, 90))), "change": change}


# -- the gap to the goal ------------------------------------------------------------------------------

def _closing(build_weeks: float) -> float:
    """How much of a full build is left to close a gap in, 0.5 to 1. Half stays to the end because an estimate is
    only good to a few percent: a goal inside that isn't out of reach on the day."""
    return _line(build_weeks, ((0, 0.5), (12, 1.0)))


def _gap(estimate: Mapping[str, Any] | None, target: int | None, goal_km: float, build_weeks: float) -> dict[str, Any] | None:
    """How far the goal is from today's estimate, and whether the weeks left are enough.

    plan_builder.goal_verdict says what a goal is worth at the start of a build: within 3% realistic, within 8% a
    stretch, past that very ambitious. With fewer weeks the same gap is harder, so it is asked about the gap
    as it would look over a whole build.
    """
    if not estimate or not target:
        return None
    mid = estimate["seconds"]
    under = (mid - target) / mid           # positive: the goal is quicker than today's shape
    share = _closing(build_weeks)
    # A rough estimate can't say a goal inside its range is far off: what it doesn't know comes off the gap first.
    # Only for how it was made: thin training widens the range too, and mustn't make a goal look nearer.
    unsure = {"races": 0.0, "heart": 0.015, "hard": 0.015, "easy": 0.03}[estimate["basis"]]
    asked = max(0.0, under - unsure) / share if under > 0 else under
    verdict = plan_builder.goal_verdict(max(1, round(mid * (1 - asked))), family(goal_km), min(goal_km, plan_builder.ULTRA_KM),
                                        plan_builder.Fitness(recent_race={"km": min(goal_km, plan_builder.ULTRA_KM), "secs": mid}))
    kind = {"realistic": "close", "stretch": "stretch", "ambitious": "far"}[(verdict or {}).get("kind", "realistic")]
    if under <= -0.02:
        kind = "ahead"
    return {"seconds": int(round(mid - target)), "under": under, "asked": asked, "kind": kind,
            "outside": target < estimate["low"], "rough": estimate["basis"] != "races", "now": mid, "supports": mid * (1 - 0.03 * share)}


def _gap_score(asked: float) -> float:
    return _line(asked, ((-0.03, 100), (0.0, 90), (0.03, 78), (0.08, 55), (0.15, 30), (0.25, 10), (0.4, 0)))


def _gap_cap(gap: Mapping[str, Any] | None, target: int | None) -> float:
    """The most the score can be over this gap. "On track" ends where a goal stops being realistic."""
    if not target:
        return 100
    if not gap:
        return ON_TRACK - 1     # nothing has tested the pace yet, so it can't be said to be on track
    if gap["rough"] and gap["under"] > 0.005:
        return min(ON_TRACK - 1, _line(gap["asked"], GAP_CAPS))
    return _line(gap["asked"], GAP_CAPS)


GAP_CAPS = ((0.0, 100), (0.03, 84), (0.045, ON_TRACK - 1), (0.08, BUILDING), (0.12, 42), (0.25, 15), (0.4, 5))


# -- the answer ---------------------------------------------------------------------------------------

def assess(*, today: date, race: Mapping[str, Any] | None,
           activities: Sequence[Mapping[str, Any]] | None = None,
           sessions: Sequence[Mapping[str, Any]] | None = None,
           garmin_seconds: int | None = None,
           plan_weeks: Mapping[date, float] | None = None,
           past: Sequence[Mapping[str, Any]] = (),
           condition: str | None = None,
           max_hr: float | None = None,
           previous: Mapping[str, Any] | None = None,
           facts: dict[str, Any] | None = None) -> dict[str, Any]:
    """The screen's answer, from inputs already in memory. Same inputs, same answer.

    plan_weeks: planned km by Monday (planned_weeks). past: summaries of the runner's own earlier builds.
    condition: "injury" or "easing" when they've said something hurts or made sessions easier lately.
    max_hr: the maximum heart rate the watch is set to. previous: last week's {band, target_seconds, algorithm}, so a score sitting on an edge doesn't flicker.
    facts: filled, when given, with what the factors were measured from, for what changed this week (confidence_change).
    """
    race_day = _day((race or {}).get("date"))
    if not race or not race_day:
        return _shell("no_goal", None, None)
    km = _num(race.get("km"))
    goal = read_target(race.get("target"), km)
    if race.get("target_seconds") and goal["status"] != "ok":
        goal = {"status": "ok", "seconds": int(race["target_seconds"]), "kind": "time", "note": None}
    view = _race_view(race, race_day, km, goal, today)
    runs = clean_runs(runs_from_raw(activities))
    if race_day < today:
        return _finished(race, race_day, km, goal, view, runs, today)
    if not km:
        return _shell("no_distance", view, goal)
    if km > plan_builder.ULTRA_KM:
        return _shell("ultra", view, goal)

    planned = [s for s in (x if isinstance(x, dict) and "run" in x and "activity_id" in x else _session(x)
                           for x in sessions or []) if s]
    _mark_efforts(runs, planned)
    target = goal["seconds"]
    readings = []
    for back, weight in SMOOTHING:
        found = _measure(runs, planned, today - timedelta(days=back), race_day, km, target, garmin_seconds,
                         plan_weeks or {}, past, max_hr)
        if back == 0 or found["weeks"] >= 3 and len(found["factors"]) >= 2:
            readings.append((weight, found))
    now = readings[0][1]
    estimate = _blend_estimate(readings)
    enough = now["weeks"] >= 3 or (now["weeks"] >= 2 and estimate and estimate["basis"] != "easy")
    if not enough or len(now["factors"]) + (estimate is not None) < 2:
        return {**_shell("insufficient", view, goal), "evidence_weeks": now["weeks"], "garmin": _garmin_view(garmin_seconds),
                "taper": now["taper"], "data_note": _weeks_known(now["weeks"]) + "."}

    gap = _gap(estimate, target, km, now["build_weeks"])
    weights = WEIGHTS[family(km)]
    if facts is not None:
        facts.update({**now, "runs": runs, "weights": weights, "blended": estimate, "gap": gap, "today": today})
    score = 0.0
    for weight, found in readings:
        own = _gap(_ranged(found["estimate"]), target, km, found["build_weeks"])
        parts = {k: f["score"] for k, f in found["factors"].items()}
        if own:
            parts["pace"] = _gap_score(own["asked"])
        total = sum(weights[k] for k in parts)
        score += weight * sum(v * weights[k] for k, v in parts.items()) / total
    score = min(score / sum(w for w, _ in readings), _gap_cap(gap, target), 100 if now["weeks"] >= 3 else ON_TRACK - 1)
    shown = _round_score(score)
    band = _band(shown, gap, target, previous)

    factors = _factor_rows(now, estimate, gap, goal, km)
    actions = _actions(now, estimate, gap, goal, km, planned, plan_weeks or {}, runs, today, race_day, condition, band)
    # "Ready" only once the building is done; before that it's going the right way.
    ready = "Ready to finish" if now["taper"] or now["build_weeks"] < 2 else "On track to finish"
    band_said = {"on_track": "On track" if target else ready, "building": "Building", "behind": "Behind" if target else "Not there yet"}[band]
    answer = _shell("ok", view, goal)
    answer.update({
        "score": shown, "score_said": str(shown), "band": band, "band_said": band_said,
        "headline": _headline(band, gap, goal, view, now, estimate, factors),
        "estimate": {k: estimate[k] for k in ("seconds", "low", "high", "said", "range_said", "basis", "from")} if estimate else None,
        "gap": _gap_view(gap, estimate, target, view) if gap else None,
        "garmin": _garmin_view(garmin_seconds),
        "factors": factors, "actions": actions, "next_step": actions[0]["text"],
        "typical": _typical_view(now["typical"], goal, km), "past_line": _past_line(past, km, target),
        "taper": now["taper"], "evidence_weeks": now["weeks"],
        "data_note": _weeks_known(now["weeks"]) + ", so the range is wider." if now["weeks"] < WINDOW_WEEKS else None,
        "past_used": now["typical"]["personal"],
        "sources": [benchmarks.SOURCES[s] for s in sorted({*now["typical"]["sources"], *(["vickers"] if km > 15 else [])})],
    })
    return answer


def _weeks_known(weeks: int) -> str:
    return f"Based on {weeks} {'week' if weeks == 1 else 'weeks'} of runs" if weeks else "No runs in the last 16 weeks"


def _ranged(estimate: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not estimate:
        return None
    spread = _clamp(estimate["spread"], SPREAD_LEAST, SPREAD_MOST)
    return {**estimate, "low": estimate["seconds"] * (1 - spread), "high": estimate["seconds"] * (1 + spread)}


def _blend_estimate(readings: Sequence[tuple[float, Mapping[str, Any]]]) -> dict[str, Any] | None:
    """Today's estimate, steadied by the last two weeks'. A runner whose first race effort is this week is read by
    it alone: easy running before it said less."""
    now = readings[0][1]["estimate"]
    if not now:
        return None
    alike = [(w, r["estimate"]) for w, r in readings if r["estimate"] and r["estimate"]["basis"] == now["basis"]]
    mid = sum(w * e["seconds"] for w, e in alike) / sum(w for w, _ in alike)
    spread = now["spread"] + (0.015 if readings[0][1]["weeks"] < WINDOW_WEEKS else 0)
    found = _ranged({**now, "seconds": mid, "spread": spread}) or {}
    said = {"races": "From your recent races and race-pace efforts",
            "heart": "From your pace and heart rate in training. A race would narrow it",
            "hard": "From your hard sessions. A race would narrow it",
            "easy": "From your easy pace alone, so it's a rough guide until you race or run hard"}[now["basis"]]
    return {**found, "seconds": int(round(mid)), "low": int(round(found["low"])), "high": int(round(found["high"])),
            "said": finish_time(mid), "range_said": f"{finish_time(found['low'])}–{finish_time(found['high'])}", "from": said}


def _band(score: int, gap: Mapping[str, Any] | None, target: int | None, previous: Mapping[str, Any] | None) -> str:
    fresh = _level(score)
    was = (previous or {}).get("band")
    if (not was or was == fresh or (previous or {}).get("algorithm") != ALGORITHM
            or (previous or {}).get("target_seconds") != target):
        return fresh
    edge = ON_TRACK if "on_track" in (was, fresh) else BUILDING
    if {was, fresh} != {"on_track", "behind"} and abs(score - edge) < HOLD_BAND:
        # Last week's band stands on the edge, but never "on track" over a goal the gap rules out.
        if was != "on_track" or _gap_cap(gap, target) >= ON_TRACK:
            return was
    return fresh


# -- what the screen says -------------------------------------------------------------------------------

TITLES = {"pace": "Race pace", "endurance": "Long runs", "volume": "Weekly distance", "consistency": "Consistency",
          "quality": "Key sessions", "efficiency": "Aerobic efficiency", "trend": "Race trend"}
LEVELS = {"on_track": ("On track", "good"), "building": ("Building", "muted"), "behind": ("Behind", "warn")}
KINDS = {"threshold": "threshold session", "sub": "sub-threshold session", "tempo": "tempo run", "intervals": "intervals",
         "race": "race", "long": "long run"}


def _count(n: int, one: str) -> str:
    return f"{n} {one}" if n == 1 else f"{n} {one}s"


def _aiming(goal: Mapping[str, Any], km: float) -> str:
    """Whose typical training a range is: a finish time's, or finishing."""
    return f"for {finish_time(goal['seconds'])}" if goal.get("seconds") else "to finish well"


def _level(score: float) -> str:
    return "on_track" if score >= ON_TRACK else "building" if score >= BUILDING else "behind"


def _gap_words(estimate: Mapping[str, Any], target: int) -> tuple[str, int]:
    """The gap between the two times as they are shown, so the three figures on the screen add up."""
    unit = 60 if min(estimate["seconds"], target) >= 3600 else 1
    gap = int(estimate["seconds"] // unit - target // unit) * unit if unit == 60 else int(round(estimate["seconds"])) - target
    size = abs(gap)
    if unit == 60 or size >= 60 and size % 60 == 0:
        return _count(size // 60, "minute"), gap
    return (_count(size, "second") if size < 60 else f"{size // 60}:{size % 60:02d}"), gap


def _factor_rows(now: Mapping[str, Any], estimate: Mapping[str, Any] | None, gap: Mapping[str, Any] | None,
                 goal: Mapping[str, Any], km: float) -> list[dict[str, Any]]:
    found, rows = dict(now["factors"]), []
    usual, whom = now["typical"], _aiming(goal, km)
    if gap and estimate:
        words, size = _gap_words(estimate, goal["seconds"])
        points = f"Your training points to about {estimate['said']} today"
        found["pace"] = {"score": _gap_score(gap["asked"]), "line": (
            f"{points}, right at your goal." if size == 0 else
            f"{points}, {words} {'slower than' if size > 0 else 'inside'} your {finish_time(goal['seconds'])} goal.")}
    long_span, week_span = _span(*usual["long"]), _span(*usual["week"])
    eased = now["growth"] > 1.05 and not now["taper"]
    for key in ("pace", "endurance", "volume", "consistency", "quality", "efficiency", "trend"):
        f = found.get(key)
        if not f:
            continue
        if key == "endurance":
            line = f"Longest run {_k(f['longest'])} km in the last {LONG_WEEKS} weeks"
            if f["repeats"] >= 2:
                line += f", with {f['repeats']} runs of at least {_k(0.85 * f['want'])} km"
            line += f". The longest is typically {long_span} {whom}"
            line += f", and about {_k(f['want'])} km by now." if eased and f["longest"] < usual["long"][0] else "."
        elif key == "volume":
            if f.get("asked"):
                line = (f"About {_k(f['ran'])} km a week lately, against {_k(f['asked'])} km in your plan. "
                        f"Typical {whom} is {week_span} a week.")
            else:
                line = f"About {_k(f['avg'])} km a week lately. Typical {whom} is {week_span} in the main weeks"
                line += f", and about {_k(f['low'])} km by now." if eased and f["avg"] < usual["week"][0] else "."
        elif key == "consistency":
            if "planned" in f:
                line = f"{f['done']} of {f['planned']} planned sessions done in the last four weeks"
                line += ", counting sessions you moved." if f["moved"] else "."
            else:
                line = f"{f['regular']} of the last {f['weeks']} weeks had three or more running days."
        elif key == "quality":
            line = f"{f['covered']} of {f['total']} key sessions covered their planned distance in the last six weeks."
            if f["checked"]:
                line += (f" {f['hard']} of the {f['checked']} faster ones checked "
                         f"{'was' if f['hard'] == 1 else 'were'} clearly harder than your easy runs.")
            else:
                line += " This checks distance only, not pace."
        elif key == "efficiency":
            line = ("Easy runs are quicker at the same heart rate than a month ago." if f["change"] >= 0.02 else
                    "Easy-run pace at the same heart rate is holding steady." if f["change"] >= -0.015 else
                    "Easy runs are a little slower at the same heart rate than a month ago. Heat or tiredness can do that.")
        elif key == "trend":
            line = ("Your races have got quicker over the last few months." if f["change"] >= 0.01 else
                    "Your races are holding a similar level." if f["change"] >= -0.01 else
                    "Your latest races were slower than the ones before.")
        else:
            line = f["line"]
        level = _level(round(f["score"]))
        rows.append({"key": key, "title": TITLES[key], "level": level, "label": LEVELS[level][0], "tone": LEVELS[level][1],
                     "line": line, "score": int(round(_clamp(f["score"])))})
    return rows


def _headline(band: str, gap: Mapping[str, Any] | None, goal: Mapping[str, Any], view: Mapping[str, Any],
              now: Mapping[str, Any], estimate: Mapping[str, Any] | None, factors: Sequence[Mapping[str, Any]]) -> str:
    """One sentence that says what the band says, and why."""
    race = view["phrase"]
    weakest = min((f for f in factors if f["key"] != "pace"), key=lambda f: f["score"], default=None)
    behind = {"endurance": "your long runs are", "volume": "your weekly distance is", "consistency": "your consistency is",
              "quality": "your key sessions are"}.get((weakest or {}).get("key", ""), "the training behind it is")
    if not goal.get("seconds"):
        return {"on_track": f"Your training supports finishing {race}.",
                "building": f"You're building toward finishing {race}, and {behind} still coming up.",
                "behind": f"There's more to build before {race}, and {behind} the place to start."}[band]
    said = finish_time(goal["seconds"])
    if gap and gap["kind"] == "ahead":
        return {"on_track": f"You're ahead of your {said} goal for {race}.",
                "building": f"Your pace is ahead of your {said} goal for {race}, and {behind} still coming up.",
                "behind": f"Your pace is ahead of your {said} goal for {race}, but {behind} well short of what usually goes with it."}[band]
    if band == "on_track":
        return f"Your training supports your {said} goal for {race}."
    if not gap:
        return {"building": f"You're building toward {said} for {race}. A race or a hard run would show how close you are.",
                "behind": f"The training behind {said} for {race} isn't there yet, and {behind} the place to start."}[band]
    if gap["kind"] == "close":
        return {"building": f"Your pace is close to your {said} goal for {race}, and {behind} still coming up.",
                "behind": f"Your pace is close to your {said} goal for {race}, but {behind} well short of what usually goes with it."}[band]
    if gap["kind"] == "stretch" and band != "on_track":
        return {"building": f"Your {said} goal for {race} is a stretch from today's {estimate['said'] if estimate else 'shape'}.",
                "behind": f"Your {said} goal for {race} is a stretch, and {behind} not there yet."}[band]
    return f"Your {said} goal for {race} is beyond what your training points to today."


def _gap_view(gap: Mapping[str, Any], estimate: Mapping[str, Any], target: int, view: Mapping[str, Any]) -> dict[str, Any]:
    words, size = _gap_words(estimate, target)
    left = view["weeks_said"]
    if size == 0:
        line = f"Right at your goal, {left}."
    elif size < 0:
        line = f"{words[0].upper()}{words[1:]} inside your goal, {left}."
    else:
        line = f"{words[0].upper()}{words[1:]} to find, {left}."
    return {"seconds": size, "said": words, "kind": gap["kind"], "outside": gap["outside"], "line": line}


def _typical_view(usual: Mapping[str, Any], goal: Mapping[str, Any], km: float) -> dict[str, Any]:
    week, long = _span(*usual["week"]), _span(*usual["long"])
    line = f"Typical {_aiming(goal, km)}: {week} a week in the main weeks, and a longest run of {long}."
    if usual["personal"]:
        line += " This is part typical, part your own past builds."
    return {"week": week, "long": long, "line": line, "assumed": usual["assumed"], "personal": usual["personal"]}


def _past_line(past: Sequence[Mapping[str, Any]], km: float, target: int | None) -> str | None:
    """One line about the past build most like this goal: the nearest finish time, or the latest without a target."""
    builds = benchmarks.good_builds(past, km)
    if not builds:
        return None
    best = (min(builds, key=lambda b: (abs(float(b["seconds"]) - target), str(b.get("date")))) if target
            else max(builds, key=lambda b: str(b.get("date") or "")))
    if target and abs(float(best["seconds"]) - target) > 0.15 * target:
        return None
    return (f"Before your {finish_time(best['seconds'])} you averaged {_k(float(best['avg_km']))} km a week "
            f"with a {_k(float(best['longest_km']))} km longest run.")


def _garmin_view(seconds: int | None) -> dict[str, Any] | None:
    if not seconds:
        return None
    return {"seconds": int(seconds), "said": finish_time(seconds),
            "line": f"Garmin's own prediction is {finish_time(seconds)}. Daash uses it only as a light check."}


# -- what to do about it ----------------------------------------------------------------------------------

def _recent_load(runs: Sequence[Mapping[str, Any]], today: date) -> dict[str, Any]:
    """The last four weeks: km a week, the longest run, and the longest break. What a safe next step starts from."""
    known = min(4, max(1, math.ceil(((today - min((r["date"] for r in runs), default=today)).days + 1) / 7)))
    last = [r for r in runs if 0 <= (today - r["date"]).days < 7 * known]
    days = sorted({r["date"] for r in runs if 0 <= (today - r["date"]).days <= 42} | {today})
    return {"week": sum(r["km"] for r in last) / known, "long": max(_long_days(last), default=0.0),
            "break": max((((b - a).days for a, b in zip(days, days[1:]))), default=0)}


def _week_step(base: float) -> int:
    """The next week up: plan_builder's step, and never more than a fifth on top."""
    return max(1, _k(base + min(plan_builder._step(base, False), 0.2 * base)))


def _long_step(base: float) -> int:
    return max(3, int(min(base + 2, base * 1.25)))


def _actions(now: Mapping[str, Any], estimate: Mapping[str, Any] | None, gap: Mapping[str, Any] | None,
             goal: Mapping[str, Any], km: float, sessions: Sequence[Mapping[str, Any]], plan_weeks: Mapping[date, float],
             runs: Sequence[Mapping[str, Any]], today: date, race_day: date, condition: str | None,
             band: str) -> list[dict[str, str]]:
    """Up to three things to do, worth most first: a factor's weight times how far it is from full.

    Every step starts from the last four weeks and grows no faster than a Daash plan does. A runner's own plan is
    named before anything is suggested beside it, and nothing asks for more while something hurts.
    """
    factors, weights = now["factors"], WEIGHTS[family(km)]
    load, target = _recent_load(runs, today), goal.get("seconds")
    # Steps toward a time out of reach would be steps too big: past that, they lead to the time this build supports.
    toward = goal
    days_left, building = (race_day - today).days, now["build_weeks"]
    ahead = sorted((s for s in sessions if s["date"] >= today and s["status"] in AHEAD and not s["optional"]
                    and s["type"] != "rest" and s["run"] and s["date"] < race_day), key=lambda s: s["date"])
    has_plan = bool(ahead)
    found: list[tuple[float, dict[str, str]]] = []

    def add(worth: float, key: str, text: str, why: str) -> None:
        found.append((worth, {"key": key, "text": text, "why": why}))

    def lost(key: str) -> float:
        return weights[key] * (100 - factors[key]["score"]) if key in factors else 0.0

    supports = int(math.ceil(gap["supports"] / 60) * 60) if gap and gap["supports"] >= 3600 else \
        int(math.ceil(gap["supports"] / 5) * 5) if gap else 0

    if gap and gap["kind"] == "far":
        toward = {"seconds": supports}
    usual = benchmarks.typical(km, supports, now["easy"]) if toward is not goal else now["typical"]
    whom = _aiming(toward, km)
    speedy = sum(1 for r in runs if (r["hard"] or r["race"]) and 0 <= (today - r["date"]).days < 28)

    if condition == "injury":
        add(1000, "hold", "Hold your distance where it is and keep running easy until this settles.",
            "You've told Daash something hurts. If it doesn't ease, see a physio before you build again.")
    if days_left <= 0:
        add(900, "race", "It's race day. Start easier than feels right and let the first few kilometres settle.",
            "Nothing left to train. Enjoy it.")
        return [a for _, a in sorted(found, key=lambda x: -x[0])]
    if now["taper"]:
        add(900, "taper", "Keep the taper easy: run less, keep a little quick running in, and rest.",
            "The fitness for race day is already in. More distance now won't raise this score.")
    if now["taper"] and target:
        said = finish_time(target)
        if not gap or gap["kind"] in ("ahead", "close"):
            add(700, "pacing", f"Set off at {_pace_words(target / km)}, your goal pace, and no quicker.", "An even start is worth more than a fast one.")
        elif not gap["outside"]:
            add(700, "pacing", f"Run the first half at about {_pace_words(gap['now'] / km)}, then push on if you feel good.",
                f"That's the pace your training points to. {said} is close enough to go for late on.")
        else:
            add(700, "pacing", f"Set off at about {_pace_words(max(supports, target) / km)}, {finish_time(max(supports, target))} pace.",
                f"That fits the training you have now. {said} can wait for your next build.")
    elif gap and gap["kind"] == "far":
        # The build this goal asks for doesn't fit in the weeks left: said kindly, with a time that does.
        rough = " It's a rough guide until you race." if estimate and estimate["basis"] == "easy" else ""
        why = (f"With {view_weeks(days_left)} left, about {finish_time(supports)} is what this build supports." if building < 10 else
               f"About {finish_time(supports)} is what your training supports now. Race along the way, and raise it if you're quicker.")
        add(60 if building < 8 or gap["asked"] > 0.12 else 6, "target",
            f"Think about {finish_time(supports)} for this one, and keep {finish_time(target)} for a later build.", why + rough)
    if now["taper"] or condition == "injury":
        return _top(found)

    returning = load["break"] >= 14
    calm = returning or condition == "easing"
    if returning:
        add(500, "return", "Run easy for the next two weeks before you add distance or speed.",
            f"You've had a break of {load['break']} days in the last six weeks. Building straight away is when things go wrong.")
    elif condition == "easing":
        add(500, "easing", "Keep the next week easy, and build again once you feel right.",
            "You've made sessions easier lately. One lighter week costs very little.")
    comfortable = bool(gap and gap["kind"] == "ahead")
    if comfortable and band == "on_track":
        add(400, "steady", "Hold steady: keep the training you're doing.",
            f"You're already inside {finish_time(target)}. Staying healthy matters more now than adding anything.")

    # Long runs.
    if not calm and building >= 1 and "endurance" in factors and factors["endurance"]["score"] < (60 if comfortable else 85):
        longs = [s for s in ahead if s["type"] == "long" and s["km"]]
        top = _k(usual["long"][1])
        step = min(_long_step(load["long"]), top) if load["long"] else 0
        if longs and longs[0]["km"] > max(load["long"] + 4, load["long"] * 1.25) and step:
            add(lost("endurance"), "endurance",
                f"Shorten the long run on {_dated(longs[0]['date'])} to about {step} km.",
                f"Your plan has {_k(longs[0]['km'])} km, a big step from your recent longest of {_k(load['long'])} km. Build up to it.")
        elif longs:
            most = max(s["km"] for s in longs)
            why = (f"The longest your plan has ahead is {_k(most)} km. {_span(*usual['long'])} is typical {whom}."
                   if most < usual["long"][0] - 1 else "Long runs are what move this score most right now.")
            add(lost("endurance"), "endurance",
                f"Do your plan's long run on {_dated(longs[0]['date'])}, {_k(longs[0]['km'])} km.", why)
        elif step > load["long"]:
            add(lost("endurance"), "endurance",
                f"Make your next long run about {step} km, then add about 2 km most weeks"
                + (f", until you reach {_span(*usual['long'])}." if step + 1.5 * building >= usual["long"][0] else ".") if step < _k(usual["long"][0])
                else f"Make your next long run about {step} km, and repeat it every week or two.",
                f"Your longest in the last four weeks is {_k(load['long'])} km.")
        elif load["long"]:
            add(lost("endurance"), "endurance", f"Repeat a long run of about {min(_k(load['long']), top)} km every week or two.",
                "One long run is a start. Several are what carry you through the end of the race.")

    # Weekly distance.
    if not calm and not comfortable and building >= 1.5 and "volume" in factors and factors["volume"]["score"] < 85 and load["week"] >= 5:
        monday = _monday(today) + timedelta(days=7)
        planned = plan_weeks.get(monday)
        step = _week_step(load["week"])
        if planned and planned > load["week"] * 1.35 and planned > load["week"] + 5:
            add(lost("volume"), "volume", f"Aim for about {step} km next week rather than your plan's {_k(planned)} km.",
                f"You've averaged {_k(load['week'])} km a week lately, so the plan's week is a big jump. Drop easy distance first.")
        elif planned:
            add(lost("volume"), "volume", f"Run your plan's {_k(planned)} km next week, easy days included.",
                "The easy runs are what build the weekly distance.")
        elif step < usual["week"][1]:
            also = " Your plan has no distance for next week, so add it to the easy runs." if has_plan else ""
            add(lost("volume"), "volume", f"Run about {step} km a week, up from {_k(load['week'])} km, on easy runs.",
                f"Add about a tenth at a time, with an easier week every fourth.{also}")

    # Doing what was planned.
    steady = factors.get("consistency")
    if steady and steady["score"] < 85:
        nxt = next((s for s in ahead if s["type"] in KEY_TYPES), None)
        if steady.get("missed_key") and nxt and not calm:
            add(lost("consistency") + 2, "consistency", f"Make the next key session count: {KINDS[nxt['type']]} on {_dated(nxt['date'])}.",
                f"{_count(steady['missed_key'], 'key session')} went missing in the last four weeks. Skip an easy run before one of these.")
        elif "planned" in steady:
            add(lost("consistency"), "consistency", "Protect the sessions already in your plan for the next two weeks.",
                f"{steady['done']} of {steady['planned']} got done lately. Getting them done beats adding more.")
        else:
            add(lost("consistency"), "consistency", "Run on at least three days every week, even if one is short.",
                "Regular weeks count for more than one big one.")

    # Something to judge the pace by.
    short = "5K" if km > 7.5 else "3 km"
    if not calm and days_left > (21 if km > 30 else 14) and not comfortable and (
            not estimate or estimate["basis"] != "races" or (today - estimate["newest"]).days > 56):
        instead = " in place of one of your plan's faster sessions" if any(s["type"] in QUALITY_TYPES for s in ahead) else " in place of one of your usual runs"
        add(9 if not estimate or estimate["basis"] == "easy" else 5, "evidence",
            f"Race a parkrun, or run a hard {short}, in the next few weeks{instead}.",
            "There's no recent race to go by, so the range is wide." if not estimate or estimate["basis"] != "races"
            else "Your last race effort is a while back. A new one would sharpen this.")

    # Speed.
    quality = factors.get("quality")
    want_speed = bool(gap and gap["kind"] in ("close", "stretch", "far") and gap["under"] > 0.01)
    if not calm and building >= 1 and (want_speed or quality and quality["score"] < 75):
        nxt = next((s for s in ahead if s["type"] in QUALITY_TYPES), None)
        worth = max(lost("quality"), weights["pace"] * (100 - _gap_score(gap["asked"])) * 0.6 if gap and want_speed else 0)
        if nxt:
            if not any(a["key"] == "consistency" and _dated(nxt["date"]) in a["text"] for _, a in found):
                add(worth, "quality", f"Run your plan's {KINDS[nxt['type']]} on {_dated(nxt['date'])} at its set effort.",
                    "Faster sessions are what bring the time down once the easy running is there.")
        elif not has_plan and load["week"] >= 15:
            if speedy >= min(3, max(1, now["weeks"])):     # one a week, over the weeks there are
                add(worth, "quality", "Keep one faster run every week, and make its hard part a few minutes longer each time.",
                    "Faster running is what brings the time down now. Keep the rest easy.")
            else:
                add(worth, "quality", "Make one run a week faster, such as 20 minutes at a comfortably hard effort.",
                    "Keep the total the same and everything else easy.")
    if not found:
        nxt = ahead[0] if ahead else None
        add(1, "steady", f"Keep going as you are. Next in your plan is {_dated(nxt['date'])}." if nxt else "Keep going as you are.",
            "Nothing in your recent training needs changing.")
    return _top(found)


def _top(found: Sequence[tuple[float, dict[str, str]]]) -> list[dict[str, str]]:
    return [a for _, a in sorted(found, key=lambda x: -x[0])][:3]


def view_weeks(days_left: int) -> str:
    return _count(days_left, "day") if days_left < 14 else _count((days_left + 3) // 7, "week")


# -- the shape of an answer ---------------------------------------------------------------------------------

def _race_view(race: Mapping[str, Any], race_day: date, km: float | None, goal: Mapping[str, Any], today: date) -> dict[str, Any]:
    left, seconds = (race_day - today).days, goal.get("seconds")
    return {
        "name": str(race.get("name") or "").strip() or "Goal race",
        "phrase": race_words(race.get("name"), km),
        "date": race_day.isoformat(),
        "date_said": _short(race_day),
        "km": round(km, 3) if km else None,
        "distance": distance_words(km),
        "target": finish_time(seconds) if seconds else None,
        "target_seconds": seconds,
        "target_text": goal.get("text"),
        "days_left": left,
        "weeks_said": "done" if left < 0 else "today" if left == 0 else f"with {view_weeks(left)} to go",
    }


def _shell(state: str, view: Mapping[str, Any] | None, goal: Mapping[str, Any] | None) -> dict[str, Any]:
    """Every field a screen reads, for any state. States: ok, insufficient, no_goal, no_distance, finished, ultra."""
    phrase = (view or {}).get("phrase") or "your race"
    said, headline, step = {
        "ok": ("", "", ""),
        "no_goal": ("No goal race", "Add a goal race to your plan to see how training supports it.",
                    "Set a goal race on your plan. A target time is optional."),
        "no_distance": ("Distance missing", f"Daash can't tell how far {phrase} is, so it can't judge your training for it yet.",
                        "Put the distance in the race's name in your plan, such as Half Marathon."),
        "ultra": ("Beyond a marathon", "Goal confidence doesn't cover races beyond a marathon yet.",
                  "Time on your feet, the terrain and eating well decide an ultra more than a pace does. Ask Coach how your build is going."),
        "insufficient": ("Not enough data yet", f"There isn't enough recent running yet to judge {phrase}.",
                         "Log a few more weeks of runs. Missing days are not treated as poor training."),
        "finished": ("Finished", f"{phrase[0].upper()}{phrase[1:]} is done.", "Add your next goal race when you're ready for one."),
    }[state]
    days = (view or {}).get("days_left")
    status = (goal or {}).get("status")
    set_target = {
        "missing": "No target time is set, so this judges readiness to finish. Add one to judge against a time.",
        "unreadable": (goal or {}).get("note"),
        "finish_only": "You're running this one to finish, so there's no time to judge against.",
    }.get(str(status)) if state in ("ok", "insufficient") else None
    return {
        "state": state, "version": ALGORITHM, "race": dict(view) if view else None,
        "goal": {"status": status, "kind": goal.get("kind"), "said": (view or {}).get("target"), "note": goal.get("note")} if goal else None,
        "score": None, "score_said": None, "band": state, "band_said": said, "headline": headline, "honest": HONEST,
        "estimate": None, "gap": None, "garmin": None, "factors": [],
        "actions": [{"key": state, "text": step, "why": ""}] if step else [], "next_step": step,
        "typical": None, "past_line": None, "past_used": False, "data_note": None,
        "how": HOW, "targets_from": TARGETS_FROM, "sources": [],
        "weeks_left": None if days is None else max(0, (days + 6) // 7), "days_left": days,
        "finish_only": not (goal or {}).get("seconds"), "set_target": set_target, "taper": False, "evidence_weeks": 0,
        "result": None,
    }


def _finished(race: Mapping[str, Any], race_day: date, km: float | None, goal: Mapping[str, Any], view: Mapping[str, Any],
              runs: Sequence[Mapping[str, Any]], today: date) -> dict[str, Any]:
    """A race that has been run isn't scored. The run on the day is named when it's plainly the race."""
    answer = _shell("finished", view, goal)
    ran = [r for r in runs if km and r["date"] == race_day and abs(r["km"] - km) <= 0.05 * km]
    if ran:
        best = min(ran, key=lambda r: abs(r["km"] - km))  # type: ignore[operator]
        said, target = finish_time(best["seconds"]), goal.get("seconds")
        line = f"You ran {said}."
        if target:
            words, size = _gap_words({"seconds": best["seconds"]}, target)
            line = f"You ran {said}, " + ("right on your goal." if size == 0 else f"{words} {'inside' if size < 0 else 'outside'} your {finish_time(target)} goal.")
        answer["result"] = {"seconds": int(round(best["seconds"])), "said": said, "line": line + " By your watch, so your official time may differ a little."}
    if (today - race_day).days <= 14:
        answer["next_step"] = "Take a couple of easy weeks, then add your next goal race when you're ready for one."
        answer["actions"] = [{"key": "finished", "text": answer["next_step"], "why": ""}]
    return answer


# -- reading it all -----------------------------------------------------------------------------------------

PREDICTION_WAIT_S = 2.5
FILL_WAIT_S = 6.0               # the longest an answer waits for its past weeks, once (confidence_history.filled)
INJURY_DAYS = 56
CANT_READ = "Couldn't load your training just now. Try again in a moment."


def _condition(person: str | None, sessions: Sequence[Mapping[str, Any]], today: date, now: float) -> str | None:
    """"injury" when they've said something hurts lately, "easing" when a session this week was made easier. Only
    what is already in memory or in the store: no reads."""
    from . import app, coach_memory
    from .session import session

    if any(coach_memory.about_injury(line) and now - (line.get("updated_at") or 0) <= INJURY_DAYS * 86400
           for line in coach_memory.lines(person)):
        return "injury"
    for s in sessions:
        day, wid = _day(s.get("date")), s.get("workout_id")
        if day and wid and abs((today - day).days) <= 7:
            detail = session.peek(("workout", wid))
            if isinstance(detail, Mapping) and app.EASIER_RE.search(str(detail.get("description") or "")):
                return "easing"
    return None


async def _in_time(reading: Any) -> Any:
    """An extra from Garmin, or None when it is slow or fails: nothing waits on it."""
    try:
        return await asyncio.wait_for(reading, PREDICTION_WAIT_S)
    except Exception as exc:  # noqa: BLE001 - optional input
        log.debug("goal confidence: an extra from Garmin didn't come (%s)", type(exc).__name__)
        return None


async def _max_hr() -> float | None:
    """The maximum heart rate this runner's watch is set to."""
    from . import native, zones
    from . import server as server_mod
    if not server_mod._saves():
        return None
    raw = await server_mod._read(("you_hr_zones",), native.TRAINING_MEMORY, lambda c: c.get_heart_rate_zones())
    return _hr((zones.heart_rate(raw) or {}).get("max_hr"))


async def _read_plan() -> Any:
    from . import server as server_mod
    return await server_mod.get_plan()


async def _read_runs(since: date, today: date) -> Any:
    from . import server as server_mod
    return await server_mod._activities_from(since, today)


async def _goal(today: date, person: str | None) -> tuple[dict[str, Any], dict[str, Any] | None, str | None]:
    """(the plan, the goal race with the runner's own target on it, what went wrong reading them)."""
    from . import coach_memory, store
    from . import server as server_mod

    try:
        plan = await _read_plan()
    except Exception as exc:  # noqa: BLE001
        log.warning("goal confidence: the plan couldn't be read (%s)", type(exc).__name__)
        plan = {"error": CANT_READ}
    if not isinstance(plan, dict) or plan.get("error"):
        # "Nothing scheduled" also comes with an error for the chat, and a source that says it was read fine.
        if not (server_mod._on_suunto() or server_mod._on_polar()) and not (
                isinstance(plan, dict) and plan.get("source") in ("log", "none", "waiting")):
            return {}, None, str((plan if isinstance(plan, dict) else {}).get("error") or CANT_READ)
        plan = {}  # nothing on a calendar, or none to read: the plan made in the app is asked below
    race = goal_from_plan(plan, today)
    if person and (not race or (_day(race["date"]) or today) < today):
        try:
            made = (await store.store_async(store.native_plan, person) or {}).get("goal")
        except Exception as exc:  # noqa: BLE001 - no store here (a local runner)
            log.debug("goal confidence: no plan store (%s)", type(exc).__name__)
            made = None
        if isinstance(made, Mapping) and _day(made.get("date")) and (not race or _day(made["date"]) >= today):
            race = {"name": made.get("name") or "Goal race", "date": str(made["date"])[:10], "km": _num(made.get("km")),
                    "target": made.get("target")}
    if race:
        # with_targets reads a plan's own races only: a goal just a later block lists needs the target laid on it here.
        saved = await store.store_async(coach_memory.targets, person)
        laid = coach_memory.with_targets({"races": [race]}, saved) or {}
        race = dict((laid.get("races") or [race])[0])
    return plan, race, None


async def payload(today: date, wait_s: float = FILL_WAIT_S) -> dict[str, Any]:
    """Gather cached plan and activities, then assess. One activity-range read,
    reused from the same cache Today and Plan already fill. Garmin's prediction
    is asked only for a Garmin account, for a moment, and a miss is ignored.

    A plan or runs that couldn't be read is an error to try again, never "no goal" or "not enough data".

    wait_s: how long to wait for the weeks before this one to be worked out, the one time they are missing. They are
    kept either way, for the next answer.
    """
    import time

    from . import clock, confidence_change, confidence_feel, confidence_history, confidence_hooks, confidence_switch, store, units
    from . import server as server_mod

    today = today or clock.today()
    person = await store.store_async(server_mod._note_person)
    if not await store.store_async(confidence_switch.on_for, person):
        from . import goal_confidence_v1
        return await goal_confidence_v1.payload(today)
    plan, race, wrong = await _goal(today, person)
    if wrong:
        return {"error": wrong, "state": "error"}
    try:
        raw = await _read_runs(today - timedelta(days=LOOKBACK_DAYS + SMOOTHING[-1][0]), today) if race else []
    except Exception as exc:  # noqa: BLE001
        log.warning("goal confidence: runs couldn't be read (%s)", type(exc).__name__)
        return {"error": CANT_READ, "state": "error"}
    ahead = bool(race and race.get("km") and (_day(race["date"]) or today) >= today)
    past: tuple[dict[str, Any], ...] = ()
    kept: list[dict[str, Any]] = []
    try:
        if ahead and person:
            past = await confidence_history.past_builds(person, race["km"], today)
            kept = await store.store_async(confidence_history.weeks, person)
    except Exception as exc:  # noqa: BLE001 - what's remembered only adds to the answer
        log.info("goal confidence: nothing remembered could be read (%s)", type(exc).__name__)
    garmin = max_hr = None
    if ahead and not (server_mod._on_suunto() or server_mod._on_polar() or server_mod._on_intervals()):
        try:
            from . import native
            garmin, max_hr = await asyncio.gather(
                _in_time(native._garmin_prediction(float(race["km"]))), _in_time(_max_hr()))
        except Exception as exc:  # noqa: BLE001 - optional input
            log.debug("goal confidence: nothing extra from Garmin (%s)", type(exc).__name__)
    listed = [s for w in plan.get("weeks") or [] for s in w.get("sessions") or [] if isinstance(s, Mapping)]
    condition = await store.store_async(_condition, person, listed, today, time.time())
    inputs = {"today": today, "race": race, "activities": raw or [], "sessions": sessions_from_plan(plan), "garmin_seconds": garmin,
              "max_hr": max_hr, "plan_weeks": planned_weeks(plan), "past": past, "condition": condition,
              "previous": confidence_history.previous(kept, race, today)}
    facts: dict[str, Any] = {}
    answer = assess(**inputs, facts=facts)
    try:
        answer["change"] = confidence_change.since_last_week(answer, facts, inputs)
    except Exception as exc:  # noqa: BLE001 - it only adds to the answer
        log.warning("goal confidence: this week's change couldn't be worked out (%s)", type(exc).__name__)
        answer["change"] = None
    if person:
        now = confidence_history.with_week(kept, answer, today)
        if now is not None:
            kept = now
            try:
                await store.store_async(confidence_history.keep_week, person, kept)
            except Exception as exc:  # noqa: BLE001
                log.info("goal confidence: this week couldn't be kept (%s)", type(exc).__name__)
    filling = False
    try:
        if person and ahead:
            kept, filling = await confidence_history.filled(person, kept, answer, inputs, today, wait_s)
    except Exception as exc:  # noqa: BLE001
        log.info("goal confidence: past weeks couldn't be added (%s)", type(exc).__name__)
    try:
        answer["hooks"] = confidence_hooks.made(answer, facts)
    except Exception as exc:  # noqa: BLE001 - Free's locked rows then say what each part covers
        log.warning("goal confidence: nothing personal for the locked rows (%s)", type(exc).__name__)
        answer["hooks"] = {}
    answer["trend"] = confidence_history.trend(kept, answer)
    answer["trend_wait"] = (None if answer["trend"] or not answer["estimate"] else
                            "Working out your past weeks. Open this again in a moment to see them." if filling else
                            f"Your trend appears after {confidence_history.TREND_FROM} weeks of running.")
    answer["feel"] = None
    try:
        if person:
            answer["feel"] = await store.store_async(confidence_feel.for_screen, person, answer, today)
    except Exception as exc:  # noqa: BLE001 - only a question
        log.info("goal confidence: what they said of it couldn't be read (%s)", type(exc).__name__)
    # Official Garmin starts with no history: its CSV page fills it, for the range now and for past builds.
    thin = (answer["state"] == "insufficient" or answer["evidence_weeks"] < WINDOW_WEEKS or not past
            or bool(answer["trend_wait"]) and not filling)
    answer["import_history"] = await store.store_async(server_mod._history_link) if ahead and thin else None
    answer["can_target"] = bool(person and ahead and answer["state"] in ("ok", "insufficient"))
    answer["today"] = today.isoformat()
    answer["units"] = units.unit()
    return answer


async def weekly_estimates(today: date) -> list[dict[str, Any]]:
    """The goal race's estimate week by week, for another screen's chart: confidence_history's rows from this version of the
    engine, oldest first, with the past weeks worked out if nobody has opened Goal confidence yet. [] when there is none."""
    from . import confidence_history, store
    from . import server as server_mod

    answer = await payload(today)
    person = await store.store_async(server_mod._note_person)
    if not person or answer.get("state") != "ok" or not answer.get("version"):
        return []
    kept = await store.store_async(confidence_history.weeks, person)
    return [w for w in kept if confidence_history._same(w, answer) and w.get("v") == answer["version"]][-confidence_history.TREND_WEEKS:]


async def set_target(target: Any, today: date) -> dict[str, Any]:
    """Keep the runner's target for the goal race ("finish" for no time, None to clear it), and the answer it makes.
    Raises coach_memory.NoteError with what to say when it can't be kept."""
    from . import coach_memory, confidence_switch, store
    from . import server as server_mod

    person = await store.store_async(server_mod._note_person)
    if not person:
        raise coach_memory.NoteError("Sign in to keep a target.")
    if not await store.store_async(confidence_switch.on_for, person):
        raise coach_memory.NoteError(confidence_switch.NOT_YET)
    wanted = "finish" if FINISH_WORDS.match(str(target or "").strip()) else coach_memory.clean_target(target)
    _plan, race, wrong = await _goal(today, person)
    if wrong:
        return {"error": wrong, "state": "error"}
    if not race or (_day(race["date"]) or today) < today:
        raise coach_memory.NoteError("There's no race ahead in your plan to set a target for.")
    if wanted and read_target(wanted, race.get("km"))["status"] == "unreadable":
        raise coach_memory.NoteError(f"{wanted} doesn't read as a finish time for {race_words(None, race.get('km'))}. "
                                     f"Write it like {_example(race.get('km'))}.")
    await store.store_async(coach_memory.save_target, person, race, wanted, today, "app")
    return await payload(today)


async def save_feel(answer: Any, why: Any, today: date) -> dict[str, Any]:
    """Keep whether the estimate feels right to them. Raises confidence_feel.FeelError with what to say when it can't be."""
    from . import confidence_feel, confidence_switch, store
    from . import server as server_mod

    person = await store.store_async(server_mod._note_person)
    if not person:
        raise confidence_feel.FeelError("Sign in to answer.")
    if not await store.store_async(confidence_switch.on_for, person):
        raise confidence_feel.FeelError(confidence_switch.NOT_YET)
    return {"feel": await store.store_async(confidence_feel.save, person, answer, why, today)}


def _example(km: float | None) -> str:
    return {"5k": "24:30", "10k": "49:30", "half": "1:52", "marathon": "3:45"}[family(km)]


# -- one event a view ---------------------------------------------------------------------------------------

EVENT = "confidence_assessed"
EVENT_WORDS: dict[str, tuple[Any, ...]] = {
    "algorithm": (ALGORITHM,),
    "state": ("ok", "insufficient", "no_goal", "no_distance", "finished", "ultra", "error"),
    "distance": ("5k", "10k", "half", "marathon", "ultra", "unknown"),
    "band": ("on_track", "building", "behind", "none"),
    "target": ("ok", "missing", "unreadable", "finish_only", "none"),
    "weeks": ("0", "1-2", "3-5", "6-11", "12+"),
    "past_builds": (True, False),
    "provider": ("garmin", "garmin_official", "intervals", "suunto", "polar"),
}


def event_of(answer: Mapping[str, Any], provider: str) -> dict[str, Any]:
    """The view as a handful of known words: no time, pace, distance, heart rate, date or name. Anything not on
    the lists is left out."""
    race, seen = answer.get("race") or {}, int(answer.get("evidence_weeks") or 0)
    km = race.get("km")
    said = {
        "algorithm": ALGORITHM, "state": answer.get("state"),
        "distance": "unknown" if not km else "ultra" if km > plan_builder.ULTRA_KM else family(km),
        "band": answer.get("band") if answer.get("state") == "ok" else "none",
        "target": (answer.get("goal") or {}).get("status") or "none",
        "weeks": "0" if seen < 1 else "1-2" if seen < 3 else "3-5" if seen < 6 else "6-11" if seen < 12 else "12+",
        "past_builds": bool(answer.get("past_used")), "provider": provider,
    }
    return {k: v for k, v in said.items() if v in EVENT_WORDS[k]}


def note_view(answer: Mapping[str, Any]) -> None:
    """One coarse event for a screen opened, under the person's opaque id alone. Never fails the screen."""
    from . import analytics, official, store
    from . import server as server_mod

    if not (answer.get("version") or answer.get("state") == "error"):
        return   # the old answer (confidence_switch.py)
    try:
        token = official.current()
        user = store.get_user(token) if token else None
        provider = ("suunto" if server_mod._on_suunto() else "polar" if server_mod._on_polar() else
                    "intervals" if server_mod._on_intervals() else "garmin_official" if server_mod._official_only() else "garmin")
        if user is not None:
            analytics.capture(EVENT, user.email_hash or token, event_of(answer, provider))
    except Exception as exc:  # noqa: BLE001
        log.info("goal confidence: the view wasn't counted (%s)", type(exc).__name__)
