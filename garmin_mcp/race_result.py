"""A race's result screen (Dec 5): when a run was a race, the run screen says so and celebrates it.

One place decides, for every surface (the web app's run screen and the phone app's Run Detail read
the same answer, run_detail.py):

    is it a race     three signals, any one is enough: Garmin's own event type (or a race tag),
                     a race in the person's plan on the same day over about the same distance,
                     and a name that says race or parkrun (what native._run_type already read)
    goal             the race's target time from the plan, never one made up; none known, none shown
    headline         one sentence made of the strongest TRUE facts, in a fixed order:
                     beat the goal, a personal best, a negative split, even pacing, a strong finish,
                     and with none of those, a congratulation on finishing and the pace
    goal vs actual   time and average pace, and each km (or mile) against the goal pace, with a small
                     ahead or behind; only with a goal, and labelled "Goal pace" because it is an
                     even split of the goal, not a pacing plan the person made
    the story        first half against second half, the fastest km, heart rate from start to end
    recovery         a short, generic note by distance. No medical claims, no promises about the plan

Everything is worked in the person's own unit (units.py): the rows it is given are per km or per
mile already, and the words say which. The facts that were used come back by name (`facts`) so a test,
and nothing else, can read what the headline rests on. No model is called and nothing is stored.

A PB is claimed only when Garmin's own personal record for that distance is this very run
(run_detail.personal_best_for). No goal and no PB are ever assumed.

TODO(coach-memory, PR #71): a target the runner told the coach is kept as native_prefs "race_targets"
and laid over the plan's races wherever get_plan is read, so it reaches `races[].target` here with no
change. A range ("1:21 to 1:22") is not one time and is read as no goal for now.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from . import analysis, plan_builder, units
from .domain.model import finish_time

# An activity and a plan's race are the same race when they are on one day and their distances are
# within this share (a watch reads a half marathon as 21.0 to 21.4 km).
DISTANCE_TOLERANCE = 0.05
# The second half's pace against the first's, per km: at least this much quicker is a negative split,
# up to this much slower is even pacing, more than FADE_SHARE slower is a fade the screen is kind about.
NEGATIVE_SHARE = 0.01
EVEN_SHARE = 0.015
FADE_SHARE = 0.05
# The last tenth of the run (at least one split) this much quicker than the whole is a strong finish.
FINISH_SHARE = 0.02
FINISH_PART = 0.10
# A goal whose pace over the distance isn't a running pace (a target typed as 1:25 for a 10k) is no goal.
SLOWEST_GOAL_PACE, FASTEST_GOAL_PACE = 12 * 60, 2 * 60
# Fewer splits than this and there is no story to tell (a 3 km run has no first and second half).
MIN_SPLITS = 4

RACE_NAME = re.compile(r"\brace\b|parkrun", re.IGNORECASE)
# What the watch calls a run nobody named: "Running", "Morning Run", "Lunch Run".
GENERIC_NAME = re.compile(r"(?:(?:early |morning |afternoon |lunch |evening |night |treadmill |track |trail )?(?:running|run)|race)",
                          re.IGNORECASE)

# The distances Garmin keeps a personal record for, by its record type (server.RUNNING_RECORDS).
RECORD_DISTANCES = {3: (5.0, "5K"), 4: (10.0, "10K"), 5: (21.0975, "half marathon"), 6: (42.195, "marathon")}


# -- is it a race -------------------------------------------------------------------------

def event_says_race(activity: Mapping[str, Any] | None) -> bool:
    """Garmin's event type is race, or the run is tagged race. The activity list says eventType, one
    activity says eventTypeDTO; tags (where Garmin sends them) are names or {name}."""
    a = activity or {}
    for key in ("eventType", "eventTypeDTO"):
        event = a.get(key)
        if isinstance(event, Mapping) and str(event.get("typeKey") or "").lower() == "race":
            return True
    for key in ("tags", "userTags", "activityTags"):
        tags = a.get(key)
        for tag in tags if isinstance(tags, (list, tuple)) else ():
            text = tag.get("name") or tag.get("tagName") if isinstance(tag, Mapping) else tag
            if str(text or "").strip().lower() == "race":
                return True
    return False


def name_says_race(name: Any) -> bool:
    return bool(RACE_NAME.search(str(name or "")))


def looks_like_race(activity: Mapping[str, Any] | None) -> bool:
    """The two signals that need no plan: native._run_type's own test."""
    return event_says_race(activity) or name_says_race((activity or {}).get("activityName"))


def _day(value: Any) -> str:
    return str(value or "")[:10]


def plan_race_for(day: str, km: float | None, races: Sequence[Mapping[str, Any]] | None) -> Mapping[str, Any] | None:
    """The plan's race on this day whose distance (when the plan knows it) is within DISTANCE_TOLERANCE of the run's."""
    found = []
    for race in races or []:
        if not isinstance(race, Mapping) or not day or _day(race.get("date")) != day[:10]:
            continue
        planned = race.get("distance_km")
        if planned and km and abs(km - float(planned)) > DISTANCE_TOLERANCE * float(planned):
            continue
        found.append(race)
    # The same race can be listed twice (Garmin's calendar and the app's own plan): the one with a target wins.
    return next((r for r in found if r.get("target")), found[0] if found else None)


def signals(activity: Mapping[str, Any] | None, day: str, km: float | None, races: Sequence[Mapping[str, Any]] | None,
            session_type: str | None = None) -> tuple[list[str], Mapping[str, Any] | None]:
    """(which of "event_type", "plan", "name" say this run was a race, the plan's race it matched).
    A planned session of type race that holds this run counts as the plan saying so."""
    found: list[str] = []
    race = plan_race_for(day, km, races)
    if event_says_race(activity):
        found.append("event_type")
    if race is not None or session_type == "race":
        found.append("plan")
    if name_says_race((activity or {}).get("activityName")):
        found.append("name")
    return found, race


# -- the goal -----------------------------------------------------------------------------

def goal_seconds(target: Any, km: float | None) -> int | None:
    """The race's target time in seconds, or None: nothing typed, not one time (a range), or not a pace anyone runs."""
    if not target or not km:
        return None
    secs = plan_builder.goal_secs(target, plan_builder.distance_of(km))
    if not secs:
        return None
    pace = secs / km
    return secs if FASTEST_GOAL_PACE <= pace <= SLOWEST_GOAL_PACE else None


def pb_label(km: float | None) -> str | None:
    """The distance Garmin keeps a record for that this run is (within tolerance), as a word."""
    for dist, label in RECORD_DISTANCES.values():
        if km and abs(km - dist) <= DISTANCE_TOLERANCE * dist:
            return label
    return None


def record_type_for(km: float | None) -> int | None:
    for type_id, (dist, _label) in RECORD_DISTANCES.items():
        if km and abs(km - dist) <= DISTANCE_TOLERANCE * dist:
            return type_id
    return None


# -- the words ----------------------------------------------------------------------------

def _pace(seconds_per_unit: float) -> str:
    return analysis.pace(seconds_per_unit) or "0:00"


def _span(seconds: float) -> str:
    """How far apart two times are: 3:27, or 45 seconds under a minute."""
    s = int(round(abs(seconds)))
    if s < 60:
        return f"{s} second" + ("" if s == 1 else "s")
    return analysis.clock(s)


def _unit_m(unit_m: float | None) -> float:
    return unit_m or (units.MILE_M if units.miles() else 1000.0)


def _word(unit_m: float) -> str:
    return "mi" if unit_m != 1000.0 else "km"


def _metres(row: Mapping[str, Any], unit_m: float) -> float:
    return float(row["km"]) * unit_m if row.get("partial") else unit_m


def _at(rows: Sequence[Mapping[str, Any]], unit_m: float, target_m: float) -> float:
    """Seconds elapsed at a distance, interpolated through the splits (each row's own seconds)."""
    walked = clock = 0.0
    for row in rows:
        metres = _metres(row, unit_m)
        if walked + metres >= target_m:
            return clock + float(row["seconds"]) * (target_m - walked) / metres
        walked += metres
        clock += float(row["seconds"])
    return clock


def _recovery(total_m: float) -> str:
    km = total_m / 1000
    if km < 8:
        return ("An easy day or a day off tomorrow, then short easy runs. Sleep and a proper meal help. "
                "Go back to harder sessions when your legs feel ready.")
    if km < 25:
        return ("Keep the next few days easy: a day off, then short relaxed runs. Extra sleep, and carbs and protein "
                "in your meals, help. Go back to harder sessions when your legs feel ready, with no rush.")
    return ("Take the next few days very easy: walking or a day off, then short easy runs. Sleep, fluids and plenty "
            "to eat help. Go back to harder sessions when your legs feel ready, which can take a couple of weeks.")


def _hr_words(rows: Sequence[Mapping[str, Any]], has_hr: bool) -> str | None:
    hrs = [r.get("hr") for r in rows if not r.get("partial") and r.get("hr")]
    if not has_hr or len(hrs) < MIN_SPLITS:
        return None
    first, last = int(hrs[0]), int(hrs[-1])
    if abs(last - first) < 3:
        return f"heart rate holding around {first} bpm"
    return f"heart rate {'rising' if last > first else 'easing'} from {first} to {last} bpm"


# -- the view -----------------------------------------------------------------------------

def view(*, name: str | None, how: Sequence[str], rows: Sequence[Mapping[str, Any]], total_s: float,
         unit_m: float | None = None, goal_s: int | None = None, pb_for: str | None = None,
         has_hr: bool = True) -> dict[str, Any] | None:
    """The race card for one run, or None when the splits hold no distance.

    rows: the run's splits in the person's unit (analysis.splits: "km" the label, "seconds", "pace", "hr",
    "partial"), strides and recoveries left out. goal_s: the target in seconds, when the plan has one.
    pb_for: the distance word ("half marathon") when Garmin's record for it is this run, else None.
    how: which signals said race (signals())."""
    unit_m = _unit_m(unit_m)
    word, per = _word(unit_m), f"/{_word(unit_m)}"
    rows = [r for r in rows if r.get("seconds") and not r.get("strides") and not r.get("rest")]
    total_m = sum(_metres(r, unit_m) for r in rows)
    if total_m <= 0 or not total_s:
        return None
    avg = total_s / total_m * unit_m
    finish = analysis.clock(total_s)

    # The story's numbers.
    full = [r for r in rows if not r.get("partial")]
    story: dict[str, Any] = {}
    kind = None
    if len(rows) >= MIN_SPLITS:
        half_s = _at(rows, unit_m, total_m / 2)
        first, second = half_s / (total_m / 2) * unit_m, (total_s - half_s) / (total_m / 2) * unit_m
        share = (second - first) / first
        kind = ("negative" if share <= -NEGATIVE_SHARE else "even" if share <= EVEN_SHARE
                else "slight_fade" if share <= FADE_SHARE else "fade")
        story = {"first_half": _pace(first), "second_half": _pace(second), "delta_s": round(second - first),
                 "kind": kind}
    fastest = min(full, key=lambda r: r["seconds"]) if len(full) >= MIN_SPLITS else None
    strong = False
    if full and kind in ("negative", "even", "slight_fade"):
        tail = full[-max(1, round(len(full) * FINISH_PART)):]
        strong = sum(r["seconds"] for r in tail) / len(tail) <= (1 - FINISH_SHARE) * (sum(r["seconds"] for r in full) / len(full))

    # The facts, each only when the data shows it.
    beat = bool(goal_s) and total_s < goal_s
    true = {"beat_goal": beat, "pb": bool(pb_for), "negative_split": kind == "negative", "even_pacing": kind == "even",
            "strong_finish": strong}
    facts = [k for k in ("beat_goal", "pb", "negative_split", "even_pacing", "strong_finish") if true[k]][:2]

    goal = _goal(goal_s, total_s, total_m, avg, unit_m) if goal_s else None
    clauses = {
        "beat_goal": lambda: f"{_span(goal_s - total_s)} under your {finish_time(goal_s)} goal",
        "pb": lambda: f"a new {pb_for} PB",
        "negative_split": lambda: "a negative split",
        "even_pacing": lambda: "even pacing throughout",
        "strong_finish": lambda: "a strong finish",
    }
    lead = f"{name} done in {finish}" if name else f"Done in {finish}"
    if facts:
        if facts[0] == "beat_goal":
            headline = f"{lead}, {clauses[facts[0]]()}" + (f" and {clauses[facts[1]]()}" if len(facts) > 1 else "")
        else:
            headline = f"{lead} at {_pace(avg)} {per}, with {clauses[facts[0]]()}" + (
                f" and {clauses[facts[1]]()}" if len(facts) > 1 else "")
    elif kind == "fade":
        facts = ["finish"]
        headline = f"{'Finished ' + name if name else 'Finished'} in {finish}. The second half got hard, and you saw it through"
    else:
        facts = ["finish"]
        headline = f"Congratulations on finishing {name + ' ' if name else ''}in {finish}, averaging {_pace(avg)} {per}"
    headline += "."

    out: dict[str, Any] = {
        "headline": headline, "facts": facts, "signals": list(how), "name": name,
        "has_goal": bool(goal_s), "beat_goal": beat,
        "finish": finish, "avg_pace": f"{_pace(avg)} {per}",
        "recovery": {"head": "Recovery next few days", "text": _recovery(total_m)},
        "ask": {"label": "Ask the coach about the race"},
    }
    if goal:
        out["goal"] = goal
        out["rows"] = _rows(rows, unit_m, goal_s / (total_m / unit_m))
        out["rows_label"] = "Goal pace"
        out["rows_unit"] = word
    text = _story(story, fastest, rows, has_hr, per)
    if text:
        out["story"] = {"text": text, **story}
    return out


def _goal(goal_s: int, total_s: float, total_m: float, avg: float, unit_m: float) -> dict[str, Any]:
    """Goal against actual: the time and the average pace, and how far apart. The goal pace is the goal over the
    distance the watch recorded, so the pace and the time say the same thing."""
    per = f"/{_word(unit_m)}"
    goal_pace = goal_s / (total_m / unit_m)
    gap, pace_gap = goal_s - total_s, goal_pace - avg
    return {
        "goal_time": finish_time(goal_s), "actual_time": analysis.clock(total_s),
        "time_delta": ("level with goal" if round(gap) == 0
                       else f"{_span(gap)} {'under' if gap > 0 else 'over'} goal"),
        "goal_pace": f"{_pace(goal_pace)} {per}", "actual_pace": f"{_pace(avg)} {per}",
        "pace_delta": ("the same pace" if round(pace_gap) == 0
                       else f"{abs(round(pace_gap))} s{per} {'quicker' if pace_gap > 0 else 'slower'}"),
        "beat": total_s < goal_s,
    }


def _rows(rows: Sequence[Mapping[str, Any]], unit_m: float, target: float) -> list[dict[str, Any]]:
    """Each split against the goal pace: its pace, the target, and how far ahead (negative) or behind it was."""
    word = _word(unit_m)
    out = []
    for r in rows:
        metres = _metres(r, unit_m)
        actual = r["seconds"] / metres * unit_m
        delta = round(actual - target)
        out.append({
            "label": f"{r['km']} {word}" if r.get("partial") else str(r["km"]),
            "target": _pace(target), "pace": _pace(actual), "delta_s": delta,
            "delta": "on pace" if delta == 0 else f"{abs(delta)} s {'ahead' if delta < 0 else 'behind'}",
            "ahead": None if delta == 0 else delta < 0,
            **({"hr": r["hr"]} if r.get("hr") else {}),
        })
    return out


def _story(story: Mapping[str, Any], fastest: Mapping[str, Any] | None, rows: Sequence[Mapping[str, Any]],
           has_hr: bool, per: str) -> str | None:
    """One line on how the race went: the halves, the fastest split, the heart rate. Kind when it faded."""
    if not story:
        return None
    first, second, gap = story["first_half"], story["second_half"], abs(story["delta_s"])
    unit = per[1:]
    kind = story["kind"]
    if kind == "negative":
        head = f"You ran the first half at {first} {per} and the second at {second}, {gap} s{per} quicker"
    elif kind == "even":
        head = f"Even pacing: {first} {per} for the first half and {second} for the second"
    elif kind == "slight_fade":
        head = f"You ran the first half at {first} {per} and the second at {second}, {gap} s{per} slower, a small fade over the distance"
    else:
        head = (f"The second half was {gap} s{per} slower than the first ({first} {per}, then {second}). "
                f"Starting a touch easier is the usual way to hold the pace for the whole race")
    hr = _hr_words(rows, has_hr)
    if kind == "fade":
        # Two plain sentences, the second about the rest of the race.
        bits = ([f"your fastest {unit} was {unit} {fastest['km']} at {_pace(fastest['seconds'])}"] if fastest else []) + (
            [hr.replace("rising", "rose").replace("easing", "eased").replace("holding", "held")] if hr else [])
        return head + "." + (f" {bits[0][:1].upper()}{bits[0][1:]}{', and ' + bits[1] if len(bits) > 1 else ''}." if bits else "")
    bits = ([f"{unit} {fastest['km']} your fastest at {_pace(fastest['seconds'])}"] if fastest else []) + ([hr] if hr else [])
    return head + (f", with {' and '.join(bits)}." if bits else ".")
