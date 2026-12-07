"""Onboarding (build prompt, section 5.13): paces from the watch or four answers, then the plan.

    import_summary   12 weeks of runs read from the watch: best recent race, easy pace,
                     threshold, usual week, as rows to confirm (Looks right / Adjust),
                     and what the plan builder needs from them
    questions        the same from four answers: experience, days a week, recent
                     distance and a recent race (optional)
    reveal           the plan itself, from the server's plan builder (plan_builder.py,
                     the PWA's): the phase bar, predicted against target, week 1 and its
                     workouts as daash.workout.v1, ready for the watch confirm
    summary          the one plan object (read from domain/plan_frame): weeks, phases, start, race day, peak and predicted
                     time, the same on the reveal, Block, Trends and Today
    lead_in          what to run between today and a plan that starts in a later week
    row_view, parts  a plan row as the Plan screen shows it: words, minutes, structure

Every number here is worked out by rule; the Coach's "why this shape" is the
server's and is never one of them. TODO(server): POST /app/api/v1/onboarding/import,
/questions and /plan return these.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Sequence

from .. import plan_builder
from . import load as load_engine
from . import paces as pace_engine
from . import plan_frame
from . import workout as workout_rules
from .model import DAYS, Session, finish_time, mmss, monday, round_half_up, short_date

WEEKS_READ = 12
USUAL_WEEKS = 8
# Before a race is known: a 10K of 45:00 (section 5.13). For the four questions with no
# race, a 10K by experience. TODO(sports-science): placeholders, as config.py's are.
DEFAULT_10K = 45 * 60
EXPERIENCE_10K = {"new": 60 * 60, "regular": 52 * 60, "exp": 45 * 60}
WEEKLY_KM = {"under30": 20, "30to50": 40, "50to70": 60, "70plus": 75}
MONTHS_LONG = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
               "October", "November", "December")
RACE_NAMES = {5.0: "5K", 10.0: "10K", 21.0975: "Half marathon", 42.195: "Marathon"}


@dataclass(frozen=True)
class RecentRun:
    day: date
    km: float
    secs: float
    race: bool = False
    name: str = ""


def _race_name(km: float, mid: bool = False) -> str:
    """"10K", "Half marathon"; `mid` for inside a sentence ("from your half marathon")."""
    near = min(RACE_NAMES, key=lambda k: abs(k - km))
    name = RACE_NAMES[near] if abs(near - km) / near < 0.03 else f"{km:g} km"
    return name.lower() if mid and not name[0].isdigit() else name


def _range(values: list[float], step: int = 5) -> tuple[int, int]:
    """The middle half, rounded to `step` seconds."""
    q = statistics.quantiles(sorted(values), n=4) if len(values) >= 2 else [values[0]] * 3
    return int(round(q[0] / step) * step), int(round(q[2] / step) * step)


def _rows(race: tuple[float, float, date | None, str] | None, basis: tuple[float, float], easy: tuple[int, int] | None,
          easy_note: str, week: tuple[float, float] | None, week_note: str, source: str) -> list[dict]:
    zones = pace_engine.paces(basis[0], basis[1]).zones
    rows = [{"key": "race", "label": "Best recent race",
             "value": f"{_race_name(race[0])} · {mmss(race[1])}" if race else ("None in 12 weeks" if source == "import" else "None given"),
             "note": short_date(race[2]) if race and race[2] else ("from your answer" if race else f"using a 10K of {mmss(basis[1])}")}]
    e = easy or zones["easy"]
    rows.append({"key": "easy", "label": "Easy pace", "value": f"{mmss(e[0])}–{mmss(e[1])} /km", "note": easy_note})
    t = zones["threshold"]
    rows.append({"key": "threshold", "label": "Threshold", "value": f"{mmss(t[0])}–{mmss(t[1])} /km",
                 "note": f"from your {_race_name(basis[0], mid=True)}" if race else "from the 10K above"})
    if week:
        rows.append({"key": "week", "label": "Usual week", "value": f"{week[0]:.0f} km · {week[1]:.0f} runs", "note": week_note})
    return rows


def import_summary(runs: Sequence[RecentRun], today: date) -> dict[str, Any]:
    """What 12 weeks of runs say, to confirm before the plan is made from it."""
    recent = sorted((r for r in runs if today - timedelta(weeks=WEEKS_READ) <= r.day <= today), key=lambda r: r.day)
    races = [r for r in recent if r.race and r.km >= 3]
    best = min(races, key=lambda r: plan_builder.riegel(r.secs, r.km, 10)) if races else None
    basis = (best.km, best.secs) if best else (10.0, float(DEFAULT_10K))
    zones = pace_engine.paces(*basis).zones
    # Easy runs: slower than the fast end of steady, so tempo and race-pace runs stay out.
    easy_runs = [r.secs / r.km for r in recent if not r.race and r.km > 0 and r.secs / r.km >= zones["steady"][0]]
    monday = today - timedelta(days=today.weekday())
    weeks = [[r for r in recent if monday - timedelta(weeks=i + 1) <= r.day < monday - timedelta(weeks=i)] for i in range(USUAL_WEEKS)]
    km = sum(sum(r.km for r in w) for w in weeks) / USUAL_WEEKS
    n = sum(len(w) for w in weeks) / USUAL_WEEKS
    longest = max((r.km for w in weeks for r in w), default=0)
    first = recent[0].day if recent else today
    enough = len(easy_runs) >= 3
    # Too few easy runs to read a range: the race's easy zone, or the default 10K's, said as such.
    easy_note = f"from {len(easy_runs)} runs" if enough else (f"from your {_race_name(best.km, mid=True)}" if best else "from the 10K above")
    return {
        "source": "import",
        "title": f"Found {len(recent)} runs since {MONTHS_LONG[first.month - 1]}" if recent else "No runs in the last 12 weeks",
        "runs": len(recent),
        "rows": _rows((best.km, best.secs, best.day, best.name) if best else None, basis,
                      _range(easy_runs) if enough else None, easy_note,
                      # No runs in the last 8 weeks: no usual week to show, rather than "0 km · 0 runs".
                      (km, n) if n else None, f"last {USUAL_WEEKS} weeks", "import"),
        # `easy`: the range read from the runs, which the plan's easy runs use (the runner
        # confirmed it); `assumed`: no race to go on, so no prediction is made from it.
        "basis": {"raceKm": basis[0], "raceSeconds": basis[1], "raceDate": best.day.isoformat() if best else None,
                  "easy": list(_range(easy_runs)) if enough else None, "assumed": best is None},
        "answers": {"avg_km": round(km, 1), "longest_km": round(longest, 1), "days": max(3, min(7, round(n)))},
    }


def questions(experience: str, days: int, weekly: str, race_km: float | None = None, race_secs: float | None = None) -> dict[str, Any]:
    """The four questions: experience, days a week, recent weekly distance, a recent race (optional)."""
    level = experience if experience in EXPERIENCE_10K else "regular"
    race = (race_km, race_secs, None, "") if race_km and race_secs else None
    basis = (race_km, float(race_secs)) if race else (10.0, float(EXPERIENCE_10K[level]))
    km = WEEKLY_KM.get(weekly, 40)
    return {
        "source": "questions",
        "title": "From your answers",
        "runs": None,
        "rows": _rows(race, basis, None, "from the race" if race else "from the 10K above", (km, days), "from your answers", "questions"),
        "basis": {"raceKm": basis[0], "raceSeconds": basis[1], "raceDate": None, "easy": None, "assumed": race is None},
        "answers": {"avg_km": km, "longest_km": round(km * 0.3, 1), "days": max(3, min(7, days)), "level": level},
    }


_TYPE = {"easy": "easy", "long": "long", "race": "race"}


def _session_type(kind: str, name: str) -> str:
    if kind == "hard":
        return "tempo" if any(w in name.lower() for w in ("tempo", "threshold", "mp", "marathon")) else "intervals"
    return _TYPE.get(kind, "easy")


TYPE_LABELS = {"easy": "Easy", "long": "Long", "tempo": "Tempo", "intervals": "Intervals", "race": "Race"}


def raw_answers(answers: dict[str, Any], goal: dict[str, Any] | None, level: str = "regular") -> dict[str, Any]:
    """What the plan builder is asked: the app's answers, a Sunday long run, a steady build."""
    raw = {**answers, "level": answers.get("level", level), "long_day": 6, "amount": "build", "style": "balanced"}
    if goal:
        raw["races"] = [{"name": goal["name"], "date": goal["date"], "km": goal["km"], "tier": "A"}]
        raw["goal_time"] = goal.get("target")
    else:
        raw["open_goal"] = "fit"
    return raw


def fitness_of(basis: dict[str, Any]) -> plan_builder.Fitness:
    return plan_builder.Fitness(recent_race={"name": "", "date": basis.get("raceDate"), "km": basis["raceKm"],
                                             "secs": basis["raceSeconds"]})


def build(answers: dict[str, Any], basis: dict[str, Any], today: date, goal: dict[str, Any] | None = None,
          level: str = "regular", starts: date | None = None) -> plan_builder.Built:
    """The plan itself: the same answers on the same day always give the same plan.

    `starts` is a plan's own first Monday, when it was made (a stored plan has it). Without it the
    plan starts on the first Monday after `today`, and a race more than MAX_WEEKS out starts
    MAX_WEEKS before it, so a plan stored under an earlier cap must say where it began.
    """
    return plan_builder.build(plan_builder.Answers.from_json(raw_answers(answers, goal, level)), fitness_of(basis), today,
                              starts)


def easy_range(basis: dict[str, Any]) -> tuple[int, int]:
    """The easy range the runner confirmed on the result, when it was read from their runs; else the race's."""
    return tuple(basis["easy"]) if basis.get("easy") else pace_engine.paces(basis["raceKm"], basis["raceSeconds"]).zones["easy"]


# -- a plan row as the screens show it -------------------------------------------------------------

def step_pace(st: dict[str, Any]) -> tuple[int, int] | None:
    """A step's pace as the plan wrote it: (fast, slow) seconds per km, a single pace as 5 s either
    side. None when it has none. (What the watch gets is workout.pace_bounds.)"""
    raw = st.get("pace")
    pair = workout_rules._pace_pair(raw) if raw is not None else None
    if pair is None:
        return None
    fast, slow = round_half_up(pair[0]), round_half_up(pair[1])
    if isinstance(raw, (list, tuple)):
        return fast, slow
    return fast - workout_rules.PACE_WINDOW, slow + workout_rules.PACE_WINDOW


def amount(st: dict[str, Any]) -> str:
    if st.get("distance_meters"):
        from ..formatting import step_distance
        return step_distance(float(st["distance_meters"]), metres_fmt="g")
    if st.get("duration_seconds"):
        secs = int(st["duration_seconds"])
        return f"{secs // 60} min" if secs >= 60 and secs % 60 == 0 else f"{secs} s" if secs < 60 else mmss(secs)
    return "Lap button"


def parts(s: dict[str, Any]) -> dict[str, Any]:
    """A plan session's steps, its structure bar and its totals. `s`: type, km, pace (its easy range
    or None) and workout. Time for a step with no pace of its own is at the session's pace."""
    steps = s["workout"]["steps"]
    pace = s.get("pace")
    shape: list[dict[str, Any]] = []
    secs_total = 0.0

    def walk(items: Sequence[dict[str, Any]], times: int = 1) -> None:
        nonlocal secs_total
        for _ in range(times):
            for st in items:
                if st.get("type") == "repeat":
                    walk(st.get("steps") or [], int(st.get("times") or 1))
                    continue
                target = step_pace(st) or pace or (330, 360)
                secs = st.get("duration_seconds") or (st.get("distance_meters") or 0) / 1000 * (sum(target) / 2)
                secs_total += secs or 0
                part = {"warmup": "wu", "cooldown": "cd", "recovery": "rec", "rest": "rec"}.get(st.get("type"))
                shape.append({"part": part or ("work" if st.get("pace") and s["type"] not in ("easy", "long") else "easy"),
                              "secs": secs})

    walk(steps)
    minutes = round(secs_total / 60) if secs_total else None
    return {"steps": steps, "shape": shape, "totals": {"km": s["km"], "minutes": minutes}, "format": "plan"}


def structure(found: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The structure bar: each part of the session weighted by its minutes."""
    return [{"part": seg["part"], "weight": max(1, round(seg["secs"] / 60))}
            for seg in (found or {}).get("shape") or [] if seg.get("secs")]


def legend(found: dict[str, Any] | None) -> list[str]:
    out = []
    for st in (found or {}).get("steps") or []:
        kind = st.get("type")
        if kind == "repeat":
            inner = st.get("steps") or []
            work = next((x for x in inner if x.get("type") not in ("recovery", "rest")), None)
            rec = next((x for x in inner if x.get("type") in ("recovery", "rest")), None)
            words = f"{st.get('times')} × " + (amount(work) if work else "")
            if rec:
                words += f" · {amount(rec)} recover"
            out.append(words.strip())
            continue
        name = {"warmup": "Warm-up", "cooldown": "Cool-down", "recovery": "Recover", "rest": "Rest"}.get(kind, "Run")
        out.append(f"{name} {amount(st)}".strip())
    return out[:6]


def row_view(r: dict[str, Any], easy: tuple[int, int]) -> dict[str, Any]:
    """A plan_builder row in the app's words: its type, title, distance, minutes and workout."""
    kind = _session_type(r["kind"], r["name"])
    km = round(r["km"], 1)
    title = plan_builder._plain(r["name"])
    title = f"Long run {km:g} km" if title == "Long run" else re.sub(r"(\d+(?:\.\d+)?)k\b", r"\1 km", title)
    pace = easy if kind in ("easy", "long") else None
    view = {"type": kind, "title": title, "km": km, "pace": pace,
            "workout": {"schema": "daash.workout.v1", "name": title, "sport": "running", "steps": r["steps"]}}
    view["minutes"] = parts(view)["totals"]["minutes"]
    return view


def week_loads(built: plan_builder.Built, easy: tuple[int, int]) -> list[dict[str, Any]]:
    """Each week's load in the plan of record, and the band drawn round it: what Trends holds a week to."""
    out = []
    for w in built.weeks:
        views = [row_view(r, easy) for r in w["rows"]]
        load = round(sum(load_engine.session_load(Session(r["date"], v["type"], v["title"], v["km"], v["minutes"]))
                         for r, v in zip(w["rows"], views)), 1)
        low, high = load_engine.band(load)
        out.append({"starts": w["starts"], "load": load, "low": low, "high": high})
    return out


# -- the one plan object ---------------------------------------------------------------------------

def predicted_seconds(built: plan_builder.Built, basis: dict[str, Any], goal: dict[str, Any] | None) -> int | None:
    """The goal race's predicted time from the basis race. None for a fitness plan, or when the
    race was assumed for want of one (none in 12 weeks, or none answered)."""
    if not goal or basis.get("assumed"):
        return None
    found = fitness_of(basis).predicted(built.shape.dist, built.shape.km)
    return round_half_up(found) if found else None


FRAME_VERSION = 1


def frame_phases(frame: plan_frame.PlanFrame) -> list[dict[str, Any]]:
    """The frame's phases as the plan object carries them. name, from, to, starts are what the apps
    already read; ends, kmLow, kmHigh and purpose are additive."""
    return [{"name": p.name, "from": p.from_week, "to": p.to_week, "starts": p.starts.isoformat(),
             "ends": p.ends.isoformat(), "kmLow": p.km_low, "kmHigh": p.km_high, "purpose": p.purpose}
            for p in frame.phases]


def frame_calendar(frame: plan_frame.PlanFrame) -> list[dict[str, Any]]:
    """One row per week 1..M: its number, Monday, phase and planned km (None where not known)."""
    return [{"n": w.n, "start": w.monday.isoformat(), "phase": w.phase,
             "km": round(w.km) if w.km is not None else None} for w in frame.weeks]


def summary(built: plan_builder.Built, basis: dict[str, Any], goal: dict[str, Any] | None, today: date,
            plan_id: str | None = None) -> dict[str, Any]:
    """The plan in one object: the same values on the onboarding reveal, Block, Trends and Today.

    Weeks, phases, start and peak are the generated plan's. The race day is printed from the
    race's own date, never worked out from a week count. Predicted and target times are written
    one way (model.finish_time), from the basis race the runner confirmed.
    """
    s = built.shape
    frame = plan_frame.from_built(built, goal)
    race_day = frame.race_date
    predicted = predicted_seconds(built, basis, goal)
    target = plan_builder.goal_secs(goal.get("target"), s.dist) if goal and goal.get("target") else None
    return {
        "id": plan_id,
        "name": goal["name"] if goal else None,
        "raceDate": race_day.isoformat() if race_day else None,
        "raceDay": plan_frame.race_day_words(race_day) if race_day else None,
        "start": s.start.isoformat(),
        "startLabel": f"{DAYS[s.start.weekday()]} {short_date(s.start)}",
        "weeks": s.weeks,
        "currentWeek": frame.current(today),
        "phases": frame_phases(frame),
        # Additive: the frame marker, the race week, and one row per week 1..M (its phase and planned km).
        "frame": FRAME_VERSION,
        "raceWeek": frame.race_week,
        "calendar": frame_calendar(frame),
        "startKm": round(built.weeks[0]["km"]),
        "peakKm": frame.peak_km,
        "peakWeek": frame.peak_week,
        "predicted": finish_time(predicted) if predicted else None,
        "predictedSeconds": predicted,
        "target": finish_time(target) if target else None,
        "targetSeconds": target,
        "basis": f"From your {_race_name(basis['raceKm'], mid=True)} of {mmss(basis['raceSeconds'])}" if predicted else None,
    }


def _reveal_session(sid: str, d: date, view: dict[str, Any], easy: tuple[int, int], workout: dict[str, Any]) -> dict[str, Any]:
    kind, km = view["type"], view["km"]
    z = easy if kind in ("easy", "long") else None
    label = TYPE_LABELS[kind]
    return {
        "id": sid, "date": d.isoformat(), "dow": DAYS[d.weekday()].upper(), "day": d.day,
        "type": kind, "typeLabel": label, "title": view["title"], "distanceKm": km,
        "sub": " · ".join([label, f"{km:g} km", *([f"{mmss(z[0])}–{mmss(z[1])}"] if z else [])]),
        "workout": workout,
    }


def lead_in(built: plan_builder.Built, today: date, easy: tuple[int, int]) -> list[dict[str, Any]]:
    """What to run from today to Sunday when the plan starts in a later week: week 1's own days.

    Each day from today on takes week 1's session for that weekday: an easy or long run as it
    is, a harder session as an easy run of the same distance, so the first hard day stays in
    week 1. Ids are fill-<date>; each carries its workout in the form the watch gets
    (workout.received), every run by feel. Nothing is sent until the runner confirms it.
    Empty when the plan starts this week or has started, or nothing falls on the days left.
    """
    start = built.shape.start
    if start <= monday(today) or not built.weeks:
        return []
    by_weekday = {r["date"].weekday(): r for r in built.weeks[0]["rows"]}
    out = []
    for i in range(today.weekday(), 7):
        d = monday(today) + timedelta(days=i)
        r = by_weekday.get(i)
        if r is None or d >= start:
            continue
        view = row_view(r, easy)
        if view["type"] not in ("easy", "long"):
            km = max(plan_builder.MIN_RUN_KM, round(view["km"]))
            view = {"type": "easy", "title": f"Easy {km:g} km", "km": float(km), "pace": easy,
                    "workout": {"schema": workout_rules.SCHEMA, "name": f"Easy {km:g} km", "sport": "running",
                                "steps": [{"type": "interval", "distance_meters": km * 1000}]}}
        out.append(_reveal_session(f"fill-{d.isoformat()}", d, view, easy, workout_rules.received(view["workout"])))
    return out


def reveal(answers: dict[str, Any], basis: dict[str, Any], today: date, goal: dict[str, Any] | None = None,
           level: str = "regular", starts: date | None = None) -> dict[str, Any]:
    """The plan reveal: phases, predicted against target, week 1, and week 1's workouts for the watch."""
    b = build(answers, basis, today, goal, level, starts)
    s = b.shape
    easy = easy_range(basis)
    # A 10K assumed for want of a race (none in 12 weeks, or none answered) makes no prediction.
    assumed = bool(basis.get("assumed"))
    plan = summary(b, basis, goal, today)
    week1 = []
    for r in b.weeks[0]["rows"]:
        view = row_view(r, easy)
        week1.append(_reveal_session(f"ob-{r['date'].isoformat()}", r["date"], view, easy, view["workout"]))
    race_name = _race_name(basis["raceKm"], mid=True)
    avg = answers.get("avg_km") or 0
    because = f"Phases follow from your {s.weeks} weeks" + (f" and recent {avg:.0f} km weeks." if avg >= 1 else ".")
    above = plan_builder.lifted(b.weeks)
    if above:
        # Said, not hidden: the progression asks for less than the runs of these weeks add up to.
        because += (f" Week {above[0]} runs" if len(above) == 1 else f" Some weeks, from week {above[0]}, run") + \
            " longer than a gradual build, because every run has a least length."
    if goal:
        because += (f" No prediction without a recent race; paces use a {race_name} of {mmss(basis['raceSeconds'])} for now."
                    if assumed else f" Prediction uses your {race_name} of {mmss(basis['raceSeconds'])}.")
    out = {
        "kicker": f"Your plan · {s.weeks} weeks",
        # The race's weekday is printed from the race's own date (summary), never worked out.
        "title": f"{goal['name']}, {plan['raceDay']}" if goal and plan["raceDay"] else "Your fitness plan",
        "phases": [{"label": ph["name"], "weeks": ph["to"] - ph["from"] + 1} for ph in plan["phases"]],
        "predicted": plan["predicted"],
        "target": plan["target"],
        "startKm": plan["startKm"],
        "peakKm": plan["peakKm"],
        "starts": s.start.isoformat(),
        "because": because,
        "week1": week1,
        # The one plan object, the same on Block, Trends and Today (native.py adds its id).
        "plan": plan,
    }
    if s.capped:
        # A race further off than the longest plan: said, not left for the runner to wonder about.
        out["startsNote"] = f"Your plan starts {plan['startLabel']}, {s.weeks} weeks before the race."
    return out
