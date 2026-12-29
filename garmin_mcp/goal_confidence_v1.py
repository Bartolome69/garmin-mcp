"""Goal confidence as it was before the rebuild, unchanged, for accounts the new one isn't on for yet
(confidence_switch.py). Goes when it is on for everyone.

Race goal confidence: how well recent training supports the goal race.

A deterministic readiness score from the runner's own training. No model is
called. Garmin's race prediction may nudge the estimate when it is already
known; it is never required and never dominates.

The score is not a calibrated probability. Screens say so. Missing data is
left out of the average rather than treated as poor training. Future sessions,
rest days, moved sessions and taper weeks do not count as misses.

Works from Garmin activity rows and from Intervals.icu rows (ids such as
"i1001"). Distances stay in kilometres; the app's JSON layer turns written
km figures into miles when the person uses miles.
"""

from __future__ import annotations

import math
import re
from datetime import date, timedelta
from typing import Any, Iterable, Mapping, Sequence

from .domain.model import finish_time
from .domain.paces import riegel
from .race_result import looks_like_race

# Standard distances a race-like effort is recognised against.
STANDARDS = (5.0, 10.0, 21.0975, 42.195)

# What each race asks of weekly volume and of the longest recent run, in km.
# A 5K does not need marathon long runs; a marathon does.
NEED = {
    "5k": {"week_km": 22.0, "long_km": 10.0, "weeks": 6},
    "10k": {"week_km": 32.0, "long_km": 14.0, "weeks": 8},
    "half": {"week_km": 42.0, "long_km": 20.0, "weeks": 10},
    "marathon": {"week_km": 55.0, "long_km": 30.0, "weeks": 12},
}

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
# Recency fades smoothly (about half weight at six weeks). A single day never
# steps the weight, so the score stays steady overnight.
LOOKBACK_DAYS = 16 * 7
TAPER_DAYS = 21
RIEGEL = 1.06
RUN_TYPES = ("run", "trail", "treadmill", "track", "virtual", "indoor_running")
HARD_NAME = re.compile(
    r"\b(tempo|threshold|interval|intervals|repeats?|vo2|fartlek|race|parkrun|"
    r"time[- ]trial|tt|10k|5k|half|marathon)\b", re.I)
QUALITY_TYPES = {"threshold", "sub", "tempo", "intervals", "race"}
DONE = ("done", "done, moved")
PAST = ("done", "done, moved", "missed")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

HONEST = ("This is a readiness score from your recent training, not a chance "
          "of hitting the time.")
HOW = ("Daash reads your recent races and hard efforts, weekly volume, longest "
       "runs, whether planned sessions got done, pace at a given heart rate, "
       "and how those have moved. Evidence nearer the race distance counts for "
       "more, and newer runs count for more than old ones. Rest days, sessions "
       "still ahead, sessions you moved, and a planned taper do not count as "
       "misses. Missing heart rate or a missing watch prediction is left out, "
       "not treated as a bad run. Garmin's prediction, when there is one, can "
       "nudge the estimated finish a little; it never decides the score on its own.")


def family(km: float | None) -> str:
    """5k, 10k, half or marathon: the race the needs and weights are for."""
    if not km or km <= 0:
        return "half"
    if km < 7.5:
        return "5k"
    if km < 15:
        return "10k"
    if km < 30:
        return "half"
    return "marathon"


def distance_words(km: float | None) -> str:
    return {"5k": "5K", "10k": "10K", "half": "Half marathon", "marathon": "Marathon"}[family(km)]


def _day(value: Any) -> date | None:
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _short(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]}"


def recency(days_ago: int) -> float:
    """Smooth fade: about half weight at six weeks, near zero at 16. A single
    day never steps the weight, so the score stays steady overnight."""
    if days_ago < 0 or days_ago > LOOKBACK_DAYS:
        return 0.0
    return math.exp(-days_ago / 42.0)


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
            day = _day(raw.get("date"))
            km = float(raw.get("km") or 0)
            secs = float(raw.get("seconds") or 0)
            if not day or km <= 0 or secs <= 0:
                continue
            out.append({
                "id": None if raw.get("id") is None else str(raw.get("id")),
                "date": day, "km": km, "seconds": secs,
                "hr": _hr(raw.get("hr")), "name": str(raw.get("name") or ""),
                "race": bool(raw.get("race")), "type": str(raw.get("type") or "run"),
            })
            continue
        kind = str(((raw.get("activityType") or {}) if isinstance(raw.get("activityType"), Mapping)
                    else {}).get("typeKey") or raw.get("type") or "")
        if kind and not _is_run({"type": kind}):
            continue
        day = _day(raw.get("startTimeLocal") or raw.get("start_local") or raw.get("date"))
        metres = raw.get("distance")
        km = float(raw.get("distance_km") or 0) or (float(metres) / 1000 if metres else 0)
        secs = float(raw.get("movingDuration") or raw.get("duration") or raw.get("duration_seconds")
                     or raw.get("seconds") or 0)
        if not day or km < 1.0 or secs <= 0:
            continue
        hr = raw.get("averageHR")
        if hr is None and isinstance(raw.get("heart_rate"), Mapping):
            hr = raw["heart_rate"].get("average_bpm")
        aid = raw.get("activityId", raw.get("activity_id", raw.get("id")))
        out.append({
            "id": None if aid is None else str(aid),
            "date": day, "km": km, "seconds": secs, "hr": _hr(hr),
            "name": str(raw.get("activityName") or raw.get("name") or ""),
            "race": bool(raw.get("race")) or looks_like_race(raw),
            "type": kind or "run",
        })
    return out


def _hr(value: Any) -> float | None:
    try:
        hr = float(value)
    except (TypeError, ValueError):
        return None
    return hr if 80 <= hr <= 220 else None


def sessions_from_plan(plan: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Every planned session get_plan already marked done, moved, missed or ahead."""
    out = []
    for week in (plan or {}).get("weeks") or []:
        for s in week.get("sessions") or []:
            day = _day(s.get("date"))
            if not day:
                continue
            out.append({
                "date": day,
                "type": str(s.get("type") or ""),
                "status": str(s.get("status") or ""),
                "km": float(s.get("planned_km") or s.get("km") or 0) or None,
                "actual_km": float(s["actual_km"]) if s.get("actual_km") else None,
                "optional": bool(s.get("optional")),
                "name": str(s.get("name") or ""),
            })
    return out


def goal_from_plan(plan: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The A race the plan builds to, with the runner's own target when set."""
    if not isinstance(plan, Mapping):
        return None
    races = [r for r in plan.get("races") or [] if isinstance(r, Mapping)]
    goal = next((r for r in races if r.get("tier") == "goal"), None)
    if goal is None:
        current = plan.get("current_plan") or plan.get("goal") or {}
        if isinstance(current, Mapping) and (current.get("goal") or current.get("date")):
            g = current.get("goal") if isinstance(current.get("goal"), Mapping) else current
            if isinstance(g, Mapping) and g.get("date"):
                goal = g
    if not goal or not goal.get("date"):
        return None
    km = goal.get("distance_km") or goal.get("km")
    try:
        km = float(km) if km else None
    except (TypeError, ValueError):
        km = None
    if not km:
        from .training_plan import km_from_name
        km = km_from_name(str(goal.get("name") or goal.get("label") or ""))
    target = goal.get("target")
    target_seconds = _target_seconds(target, km)
    return {
        "name": str(goal.get("name") or goal.get("label") or "Goal race"),
        "date": str(goal.get("date"))[:10],
        "km": float(km) if km else None,
        "target": target,
        "target_seconds": target_seconds,
    }


def _target_seconds(target: Any, km: float | None) -> int | None:
    if target in (None, ""):
        return None
    from .plan_builder import distance_of, goal_secs
    dist = distance_of(km) if km else "half"
    # A range is not one time: confidence then judges finishing, not a clock.
    text = str(target).strip()
    if " to " in text or "–" in text or "-" in text[1:]:
        return None
    return goal_secs(text, dist)


def _pace(run: Mapping[str, Any]) -> float:
    return float(run["seconds"]) / float(run["km"])


def _near_standard(km: float) -> float | None:
    for std in STANDARDS:
        if abs(km - std) / std <= 0.03:
            return std
    return None


def _race_like(run: Mapping[str, Any], best_pace: Mapping[float, float],
               easy_pace: float | None) -> bool:
    """A race, or a near-standard distance run at race pace.

    An easy 10 km is not a 10K race: it only counts when its pace is close to
    the best effort at that distance and clearly quicker than easy running.
    """
    if run.get("race"):
        return True
    std = _near_standard(run["km"])
    if not std:
        return False
    pace = _pace(run)
    if easy_pace and pace > easy_pace * 0.92:
        return False
    best = best_pace.get(std)
    return bool(best and pace <= best * 1.05)


def _convert(seconds: float, from_km: float, to_km: float) -> float:
    """Riegel to the goal distance. A short race stretched to a marathon is
    pulled back: Riegel is optimistic over that gap, and a fast 5K is not a
    marathon."""
    predicted = riegel(seconds, from_km, to_km, RIEGEL)
    ratio = to_km / from_km if from_km else 1
    if ratio >= 4:
        predicted *= 1.04
    elif ratio >= 2:
        predicted *= 1.02
    return predicted


def _relevance(from_km: float, goal_km: float) -> float:
    """How much a race at from_km says about the goal. Same distance: 1."""
    if from_km <= 0 or goal_km <= 0:
        return 0.3
    gap = abs(math.log(from_km / goal_km))
    return max(0.25, math.exp(-1.1 * gap))


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _clamp(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, value))


def _round_score(value: float) -> int:
    """Nearest even number, so a one-point wobble does not show."""
    return int(max(0, min(100, round(value / 2.0) * 2)))


def assess(*, today: date, race: Mapping[str, Any] | None,
           activities: Sequence[Mapping[str, Any]] | None = None,
           sessions: Sequence[Mapping[str, Any]] | None = None,
           garmin_seconds: int | None = None) -> dict[str, Any]:
    """The screen's answer, from inputs already in memory. Same inputs, same answer."""
    runs = runs_from_raw(activities)
    planned = [_session(s) for s in sessions or [] if _session(s)]
    if not race or not race.get("date") or not race.get("km"):
        return _empty("no_goal", today, race)

    race_day = _day(race["date"])
    goal_km = float(race["km"])
    if not race_day or goal_km <= 0:
        return _empty("no_goal", today, race)

    kind = family(goal_km)
    need = NEED[kind]
    weights = dict(WEIGHTS[kind])
    days_left = (race_day - today).days
    taper = 0 <= days_left <= TAPER_DAYS
    target = race.get("target_seconds")
    try:
        target = int(target) if target else None
    except (TypeError, ValueError):
        target = None

    recent = [r for r in runs if 0 <= (today - r["date"]).days <= LOOKBACK_DAYS]
    weeks_with_runs = {_monday(r["date"]) for r in recent}
    factors: dict[str, dict[str, Any]] = {}

    pace = _pace_factor(recent, today, goal_km, target, garmin_seconds)
    if pace:
        factors["pace"] = pace
    endurance = _endurance_factor(recent, today, need, taper, race_day)
    if endurance:
        factors["endurance"] = endurance
    volume = _volume_factor(recent, today, need, taper, race_day)
    if volume:
        factors["volume"] = volume
    consistency = _consistency_factor(planned, today, taper)
    if consistency:
        factors["consistency"] = consistency
    quality = _quality_factor(planned, today, taper)
    if quality:
        factors["quality"] = quality
    efficiency = _efficiency_factor(recent, today)
    if efficiency:
        factors["efficiency"] = efficiency
    trend = _trend_factor(recent, today, goal_km)
    if trend:
        factors["trend"] = trend

    evidence_weeks = len(weeks_with_runs)
    enough = evidence_weeks >= 3 or (pace is not None and evidence_weeks >= 2)
    if not enough or len(factors) < 2:
        return _insufficient(today, race, race_day, goal_km, target, days_left, factors, garmin_seconds)

    used = {k: weights[k] for k in factors if k in weights}
    total_w = sum(used.values()) or 1.0
    raw = sum(factors[k]["score"] * used[k] for k in used) / total_w
    raw = _time_adjust(raw, days_left, factors, taper)
    score = _round_score(raw)

    estimate = _estimate(pace, factors, goal_km, garmin_seconds, kind)
    band, band_said = _band(score, target, estimate, taper)
    headline = _headline(band, score, race, target, estimate, taper)
    next_step = _next_step(kind, need, factors, taper, target, planned, today)
    shown = _factor_rows(factors, kind)

    return {
        "state": "ok",
        "race": _race_view(race, race_day, goal_km, target),
        "score": score,
        "score_said": str(score),
        "band": band,
        "band_said": band_said,
        "headline": headline,
        "honest": HONEST,
        "estimate": estimate,
        "garmin": _garmin_view(garmin_seconds),
        "factors": shown,
        "next_step": next_step,
        "how": HOW,
        "weeks_left": max(0, (days_left + 6) // 7) if days_left >= 0 else 0,
        "days_left": days_left,
        "finish_only": target is None,
        "set_target": None if target else "No target time is set. You can add one with Coach or your assistant; until then this judges readiness to finish.",
        "taper": taper,
        "evidence_weeks": evidence_weeks,
    }


def _session(raw: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping):
        return None
    day = raw.get("date") if isinstance(raw.get("date"), date) else _day(raw.get("date"))
    if not day:
        return None
    return {
        "date": day,
        "type": str(raw.get("type") or ""),
        "status": str(raw.get("status") or ""),
        "km": raw.get("km"),
        "actual_km": raw.get("actual_km"),
        "optional": bool(raw.get("optional")),
        "name": str(raw.get("name") or ""),
    }


def _hit_target(session: Mapping[str, Any]) -> bool:
    """A done key session hit its target when it covered most of the planned
    distance. A missing actual distance is not treated as a miss."""
    if session.get("status") not in DONE:
        return False
    try:
        planned = float(session["km"]) if session.get("km") else None
        actual = float(session["actual_km"]) if session.get("actual_km") else None
    except (TypeError, ValueError):
        return True
    if planned and actual and planned >= 3:
        return actual + 0.05 >= planned * 0.85
    return True


def _pace_factor(runs: list[dict[str, Any]], today: date, goal_km: float,
                 target: int | None, garmin_seconds: int | None) -> dict[str, Any] | None:
    paces = sorted(_pace(r) for r in runs if r["km"] >= 3)
    easy_pace = paces[len(paces) // 2] if paces else None
    best_pace: dict[float, float] = {}
    for run in runs:
        std = _near_standard(run["km"])
        if not std:
            continue
        pace = _pace(run)
        # Easy running at a standard distance must not become the "best" pace.
        if not run.get("race") and easy_pace and pace > easy_pace * 0.92:
            continue
        if std not in best_pace or pace < best_pace[std]:
            best_pace[std] = pace

    samples: list[tuple[float, float, str]] = []  # predicted seconds, weight, label
    for run in runs:
        days = (today - run["date"]).days
        w = recency(days)
        if w <= 0:
            continue
        if _race_like(run, best_pace, easy_pace):
            pred = _convert(run["seconds"], run["km"], goal_km)
            rel = _relevance(run["km"], goal_km)
            samples.append((pred, w * rel * 1.0, f"race {run['km']:.1f} km"))
        elif HARD_NAME.search(run["name"]) and run["km"] >= 3:
            # A quality session is slower than a race. Count it, lightly, and
            # only as a ceiling: it cannot claim a faster finish than it ran.
            pred = _convert(run["seconds"] * 0.97, run["km"], goal_km) * 1.03
            rel = _relevance(min(run["km"], goal_km), goal_km)
            samples.append((pred, w * rel * 0.35, "hard effort"))

    if not samples:
        return None
    weight = sum(w for _, w, _ in samples)
    predicted = sum(p * w for p, w, _ in samples) / weight
    # Optional Garmin nudge, never more than GARMIN_BLEND, and only beside
    # Daash's own reading of training.
    if garmin_seconds and garmin_seconds > 0:
        predicted = predicted * (1 - GARMIN_BLEND) + garmin_seconds * GARMIN_BLEND

    if target:
        ratio = predicted / target
        if ratio <= 0.99:
            score = 96
        elif ratio <= 1.02:
            score = 86
        elif ratio <= 1.05:
            score = 72
        elif ratio <= 1.08:
            score = 56
        elif ratio <= 1.12:
            score = 40
        else:
            score = 26
        gap = predicted - target
        if gap <= 0:
            line = f"Recent efforts convert to about {finish_time(predicted)}, inside your {finish_time(target)} target."
        else:
            line = f"Recent efforts convert to about {finish_time(predicted)}, {finish_time(gap)} outside your {finish_time(target)} target."
    else:
        score = 78
        line = f"Recent efforts convert to about {finish_time(predicted)} for this distance."
    return {"score": score, "line": line, "predicted": predicted, "samples": len(samples),
            "title": "Race pace"}


def _endurance_factor(runs: list[dict[str, Any]], today: date, need: Mapping[str, Any],
                      taper: bool, race_day: date) -> dict[str, Any] | None:
    window_end = today
    if taper:
        # The long runs that matter are the ones before the taper, not the
        # shorter race-week runs.
        window_end = min(today, race_day - timedelta(days=14))
    start = window_end - timedelta(weeks=6)
    pool = [r for r in runs if start <= r["date"] <= window_end]
    if not pool:
        return None
    longest = max(r["km"] for r in pool)
    target = float(need["long_km"])
    score = _clamp(100 * longest / target)
    if longest + 0.05 >= target:
        line = f"Longest recent run {longest:.0f} km, enough for this race's long-run need of about {target:.0f} km."
    else:
        line = f"Longest recent run {longest:.0f} km. This race usually wants a long run around {target:.0f} km."
    return {"score": score, "line": line, "longest": longest, "need": target, "title": "Endurance"}


def _volume_factor(runs: list[dict[str, Any]], today: date, need: Mapping[str, Any],
                   taper: bool, race_day: date) -> dict[str, Any] | None:
    # Rolling 42 days, not calendar weeks: Monday morning must not rewrite
    # last week's total and jump the score. In a taper the window ends before
    # the cut in volume, so race-week easy running is not a drop in fitness.
    end = today
    if taper:
        end = min(today, race_day - timedelta(days=14))
    start = end - timedelta(days=41)
    pool = [r for r in runs if start <= r["date"] <= end]
    days_with = {r["date"] for r in pool}
    if len(days_with) < 6:
        return None
    avg = sum(r["km"] for r in pool) / 6.0
    target = float(need["week_km"])
    score = _clamp(100 * avg / target)
    line = f"About {avg:.0f} km a week lately. This race usually wants around {target:.0f} km a week."
    return {"score": score, "line": line, "avg": avg, "need": target, "title": "Volume"}


def _consistency_factor(sessions: list[dict[str, Any]], today: date, taper: bool) -> dict[str, Any] | None:
    start = today - timedelta(weeks=4)
    past = []
    for s in sessions:
        if s["type"] == "rest" or s.get("optional"):
            continue
        if s["date"] >= today:
            continue  # today and future: not a miss
        if s["date"] < start:
            continue
        if s["status"] not in PAST:
            continue
        past.append(s)
    if len(past) < 3:
        return None
    hits = 0.0
    total = 0.0
    missed_key = 0
    for s in past:
        weight = 1.0
        if taper and s["type"] in ("easy", "recovery"):
            weight = 0.5
        total += weight
        if s["status"] in DONE:
            hits += weight
        elif s["type"] in QUALITY_TYPES or s["type"] == "long":
            missed_key += 1
    rate = hits / total if total else 0
    score = _clamp(rate * 100)
    done_n = sum(1 for s in past if s["status"] in DONE)
    line = f"{done_n} of {len(past)} planned sessions done in the last four weeks"
    if any(s["status"] == "done, moved" for s in past):
        line += ", counting sessions you moved"
    line += "."
    return {"score": score, "line": line, "rate": rate, "missed_key": missed_key,
            "done": done_n, "planned": len(past), "title": "Consistency"}


def _quality_factor(sessions: list[dict[str, Any]], today: date, taper: bool) -> dict[str, Any] | None:
    start = today - timedelta(weeks=6)
    keys = [s for s in sessions
            if start <= s["date"] < today and not s.get("optional")
            and s["type"] in QUALITY_TYPES | {"long"} and s["status"] in PAST]
    if len(keys) < 2:
        return None
    done = sum(1 for s in keys if s["status"] in DONE)
    hit = sum(1 for s in keys if _hit_target(s))
    score = _clamp(100 * hit / len(keys))
    line = f"{hit} of {len(keys)} key sessions (quality and long runs) hit their planned distance in the last six weeks."
    if done != hit:
        line = f"{hit} of {len(keys)} key sessions hit their planned distance; {done} were done."
    if taper:
        line = f"{hit} of {len(keys)} key sessions hit their distance before race day, taper included."
    return {"score": score, "line": line, "title": "Key sessions"}


def _efficiency_factor(runs: list[dict[str, Any]], today: date) -> dict[str, Any] | None:
    easy = [r for r in runs if r.get("hr") and r["km"] >= 4 and not r.get("race")
            and not HARD_NAME.search(r["name"])]
    if len(easy) < 4:
        return None
    recent = [r for r in easy if (today - r["date"]).days <= 21]
    older = [r for r in easy if 21 < (today - r["date"]).days <= 56]
    if len(recent) < 2 or len(older) < 2:
        return None

    def per_beat(group: list[dict[str, Any]]) -> float:
        # Metres per minute per heartbeat: higher is more efficient.
        vals = [(r["km"] * 1000 / (r["seconds"] / 60)) / r["hr"] for r in group]
        return sum(vals) / len(vals)

    now, then = per_beat(recent), per_beat(older)
    if then <= 0:
        return None
    change = (now - then) / then
    if change >= 0.02:
        score, line = 88, "Easy running is covering more ground at the same heart rate than a month ago."
    elif change >= -0.015:
        score, line = 74, "Easy-run pace at the same heart rate is holding steady."
    else:
        score, line = 52, "Easy running is a little slower at the same heart rate than a month ago."
    return {"score": score, "line": line, "title": "Aerobic efficiency"}


def _trend_factor(runs: list[dict[str, Any]], today: date, goal_km: float) -> dict[str, Any] | None:
    paces = sorted(_pace(r) for r in runs if r["km"] >= 3)
    easy_pace = paces[len(paces) // 2] if paces else None

    def best(since: date, until: date) -> float | None:
        pool = []
        for r in runs:
            if not (since <= r["date"] <= until):
                continue
            if r.get("race") or (_near_standard(r["km"]) and (not easy_pace or _pace(r) <= easy_pace * 0.92)):
                pool.append(r)
        if not pool:
            return None
        return min(_convert(r["seconds"], r["km"], goal_km) for r in pool)

    recent = best(today - timedelta(weeks=6), today)
    older = best(today - timedelta(weeks=14), today - timedelta(weeks=6))
    if recent is None or older is None:
        return None
    change = (older - recent) / older  # positive = faster now
    if change >= 0.015:
        score, line = 88, "Race efforts have got quicker over the last few months."
    elif change >= -0.01:
        score, line = 74, "Race efforts are holding at a similar level."
    else:
        score, line = 50, "Recent race efforts are slower than earlier in the block."
    return {"score": score, "line": line, "title": "Fitness trend"}


def _time_adjust(score: float, days_left: int, factors: Mapping[str, Any], taper: bool) -> float:
    """Weeks still to train can close a modest gap; race week cannot."""
    pace = factors.get("pace")
    behind = bool(pace and pace["score"] < 70)
    if taper:
        return score  # fitness is already in; don't swing on taper volume
    if behind and days_left >= 56:
        return min(100, score + 4)
    if behind and 0 <= days_left <= 21:
        return max(0, score - 6)
    return score


def _estimate(pace: Mapping[str, Any] | None, factors: Mapping[str, Any],
              goal_km: float, garmin_seconds: int | None, kind: str) -> dict[str, Any] | None:
    if not pace or not pace.get("predicted"):
        return None
    mid = float(pace["predicted"])
    samples = int(pace.get("samples") or 0)
    spread = 0.025 if samples >= 3 else 0.04 if samples >= 1 else 0.06
    endurance = factors.get("endurance")
    volume = factors.get("volume")
    # A marathon without the long runs or the volume is less certain, and the
    # likely finish sits slower than short-race pace alone would say.
    if kind == "marathon" and endurance and endurance["score"] < 80:
        mid *= 1.0 + 0.04 * (1 - endurance["score"] / 100)
        spread = max(spread, 0.05)
    if volume and volume["score"] < 70:
        spread = max(spread, 0.045)
    if garmin_seconds:
        spread = max(0.02, spread - 0.005)
    low, high = mid * (1 - spread), mid * (1 + spread)
    return {
        "seconds": int(round(mid)),
        "low": int(round(low)),
        "high": int(round(high)),
        "said": finish_time(mid),
        "range_said": f"{finish_time(low)}–{finish_time(high)}",
    }


def _band(score: int, target: int | None, estimate: Mapping[str, Any] | None, taper: bool) -> tuple[str, str]:
    if score >= 76:
        return "on_track", "On track" if target else "Ready to finish"
    if score >= 56:
        return "building", "Building"
    return "behind", "Behind the goal" if target else "Not ready yet"


def _headline(band: str, score: int, race: Mapping[str, Any], target: int | None,
              estimate: Mapping[str, Any] | None, taper: bool) -> str:
    name = race.get("name") or "your race"
    if band == "on_track":
        if target and estimate:
            return f"Training supports your {finish_time(target)} goal for {name}."
        return f"Training supports finishing {name}."
    if band == "building":
        return f"You are building toward {name}. A few parts of the training still need to come up."
    if target:
        return f"Current training does not yet support your {finish_time(target)} goal for {name}."
    return f"Current training does not yet look ready for {name}."


def _next_step(kind: str, need: Mapping[str, Any], factors: Mapping[str, Any],
               taper: bool, target: int | None, sessions: list[dict[str, Any]], today: date) -> str:
    if taper:
        return "Keep the taper easy. The fitness for race day is already in; extra volume now will not raise this score."
    endurance = factors.get("endurance")
    if endurance and endurance["score"] < 80:
        return (f"Build the long run toward {need['long_km']:.0f} km. "
                f"Your longest recent run is {endurance['longest']:.0f} km.")
    consistency = factors.get("consistency")
    if consistency and consistency.get("missed_key"):
        upcoming = next((s for s in sorted(sessions, key=lambda x: x["date"])
                         if s["date"] >= today and s["type"] in QUALITY_TYPES | {"long"}
                         and s["status"] in ("today", "ahead")), None)
        if upcoming:
            return f"Get the next key session done as planned ({_short(upcoming['date'])})."
        return "Get the next quality session and long run done as planned."
    volume = factors.get("volume")
    if volume and volume["score"] < 80:
        return f"Bring weekly volume toward {need['week_km']:.0f} km, without jumping more than about a tenth from this week."
    pace = factors.get("pace")
    if pace and target and pace["score"] < 70:
        return "Keep the quality sessions at the planned effort. The estimate moves when those sessions and a recent race say so."
    if not target:
        return "Keep the plan as written. Add a target time if you want this judged against a finish clock."
    return "Keep the next long run and quality session as planned."


def _factor_rows(factors: Mapping[str, Mapping[str, Any]], kind: str) -> list[dict[str, Any]]:
    order = ("pace", "endurance", "volume", "consistency", "quality", "efficiency", "trend")
    rows = []
    for key in order:
        found = factors.get(key)
        if not found:
            continue
        score = found["score"]
        tone = "good" if score >= 75 else "warn" if score < 55 else "muted"
        rows.append({"key": key, "title": found["title"], "tone": tone,
                     "line": found["line"], "score": int(round(score))})
    return rows


def _race_view(race: Mapping[str, Any], race_day: date, km: float, target: int | None) -> dict[str, Any]:
    return {
        "name": race.get("name") or "Goal race",
        "date": race_day.isoformat(),
        "date_said": _short(race_day),
        "km": round(km, 3),
        "distance": distance_words(km),
        "target": finish_time(target) if target else None,
        "target_seconds": target,
    }


def _garmin_view(seconds: int | None) -> dict[str, Any] | None:
    if not seconds:
        return None
    return {"seconds": int(seconds), "said": finish_time(seconds),
            "line": f"Garmin's own prediction is {finish_time(seconds)}. Daash uses it only as a light check."}


def _empty(state: str, today: date, race: Mapping[str, Any] | None) -> dict[str, Any]:
    return {
        "state": state,
        "race": None,
        "score": None,
        "score_said": None,
        "band": state,
        "band_said": "No goal race",
        "headline": "Add a goal race to your plan to see how training supports it.",
        "honest": HONEST,
        "estimate": None,
        "garmin": None,
        "factors": [],
        "next_step": "Set a goal race on your plan. A target time is optional.",
        "how": HOW,
        "weeks_left": None,
        "days_left": None,
        "finish_only": True,
        "set_target": None,
        "taper": False,
        "evidence_weeks": 0,
    }


def _insufficient(today: date, race: Mapping[str, Any], race_day: date, km: float,
                  target: int | None, days_left: int, factors: Mapping[str, Any],
                  garmin_seconds: int | None) -> dict[str, Any]:
    return {
        "state": "insufficient",
        "race": _race_view(race, race_day, km, target),
        "score": None,
        "score_said": None,
        "band": "insufficient",
        "band_said": "Not enough data yet",
        "headline": "There isn't enough recent training yet to judge this goal.",
        "honest": HONEST,
        "estimate": None,
        "garmin": _garmin_view(garmin_seconds),
        "factors": _factor_rows(factors, family(km)),
        "next_step": "Log a few more weeks of runs. Missing days are not treated as poor training.",
        "how": HOW,
        "weeks_left": max(0, (days_left + 6) // 7) if days_left >= 0 else 0,
        "days_left": days_left,
        "finish_only": target is None,
        "set_target": None if target else "No target time is set. You can add one with Coach or your assistant.",
        "taper": 0 <= days_left <= TAPER_DAYS,
        "evidence_weeks": 0,
    }


async def payload(today: date) -> dict[str, Any]:
    """Gather cached plan and activities, then assess. One activity-range read,
    reused from the same cache Today and Plan already fill. Garmin's prediction
    is asked only for a Garmin account, and a miss is ignored."""
    from . import clock, server as server_mod
    from . import units

    today = today or clock.today()
    try:
        plan = await server_mod.get_plan()
    except Exception:  # noqa: BLE001 - no plan is a no-goal screen, not a crash
        plan = {}
    if not isinstance(plan, dict) or plan.get("error"):
        plan = {}
    race = goal_from_plan(plan)
    since = today - timedelta(days=LOOKBACK_DAYS)
    try:
        raw = await server_mod._activities_from(since, today)
    except Exception:  # noqa: BLE001
        raw = []
    garmin = None
    if race and race.get("km") and not server_mod._on_intervals() and not server_mod._on_suunto() and not server_mod._on_polar():
        try:
            from . import native
            garmin = await native._garmin_prediction(float(race["km"]))
        except Exception:  # noqa: BLE001 - optional input
            garmin = None
    answer = assess(today=today, race=race, activities=raw or [],
                    sessions=sessions_from_plan(plan), garmin_seconds=garmin)
    answer["today"] = today.isoformat()
    answer["units"] = units.unit()
    return answer
