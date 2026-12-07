"""daash.workout.v1: what a workout is, whether it can be sent, and exactly what Garmin gets.

One workout shape travels between the app's editor, the Coach, the server and
Garmin. This module is the only place that decides:

    validate      whether a workout can be sent, as a list of problems a runner can
                  fix ("Set a pace for rep 3."). Nothing is written with a problem open.
    received      THE function: the workout exactly as Garmin receives it, in one
                  canonical form. The server writes these steps; the app's confirm
                  sheet lists these steps (its TypeScript twin, mobile/src/domain/workout.ts,
                  is held to the same answers by fixtures/workouts.json).
    garmin_steps  those steps as Garmin's own step JSON (what workouts.build_workout
                  uploads, field for field: tests/workout_roundtrip_test.py)
    from_garmin   Garmin's workout JSON read back as daash.workout.v1
    step_lines    the words the confirm sheet lists, one line a step

The canonical form ("received"):

    {"schema": "daash.workout.v1", "name": str (<= 80), "sport": "running",
     "description"?: str, "steps": [Step | Repeat]}
    Step   = {"type": "warmup" | "interval" | "recovery" | "rest" | "cooldown",
              one of "duration_seconds": int > 0 | "distance_meters": int > 0 | "until_lap": true,
              at most one of "pace": ["m:ss", "m:ss"] (fast first, whole seconds, never under 10 s wide)
                           | "hr": [low, high] | "hr": {"max": n} | "hr": "z1".."z5"
                           | "power": [low, high] | "open": true (run by feel: no alert on the watch),
              "note"?: str (<= 100)}
    Repeat = {"type": "repeat", "times": int >= 2, "steps": [Step, ...]}   (no repeat inside)

Pure: no Garmin client, no network, no server state.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from .. import language
from .model import mmss, round_half_up

SCHEMA = "daash.workout.v1"
STEP_TYPES = ("warmup", "interval", "recovery", "rest", "cooldown")
# The steps that are run on purpose: under strict validation each needs a target, or "open": true.
WORK_TYPES = ("warmup", "interval", "cooldown")
# The watch beeps whenever the pace leaves its range, and GPS pace wobbles by a few
# seconds anyway: a range narrower than 10 s/km goes on as its centre, 5 s either side.
PACE_WINDOW = 5
PACE_LIMITS = (90, 1800)        # 1:30 to 30:00 per km
HR_LIMITS = (60, 230)
HR_CAP_FLOOR = 60               # Garmin holds a cap of 140 as 60-140; read back, a low of 60 or under is a cap
HR_CAP_MIN = 80
POWER_LIMITS = (30, 2000)
MAX_TIMES = 99
NAME_MAX = 80
NOTE_MAX = 100

NOT_A_WORKOUT = "That workout isn't one Daash can send."
ONLY_RUNNING = "Only running workouts go to the watch from the app for now."

_CLOCK = re.compile(r"^\s*(\d{1,2}):(\d{2})(?:\.\d+)?\s*(?:/\s*km)?\s*$")
_ZONE = re.compile(r"^\s*z([1-5])\s*$", re.IGNORECASE)


# -- reading values --------------------------------------------------------------------------

def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _pace_seconds(value: Any) -> float | None:
    """'4:05', '4:05 /km' or 245 as seconds per km; None when it isn't one of those."""
    n = _number(value)
    if n is not None:
        return n
    m = _CLOCK.match(value) if isinstance(value, str) else None
    return int(m.group(1)) * 60 + int(m.group(2)) if m and int(m.group(2)) < 60 else None


def _pace_pair(pace: Any) -> tuple[float, float] | None:
    """A pace target as (fast, slow) seconds per km, as written; None when it isn't readable."""
    if isinstance(pace, (list, tuple)):
        if len(pace) != 2:
            return None
        values = [_pace_seconds(p) for p in pace]
        if any(v is None for v in values):
            return None
        return min(values), max(values)
    v = _pace_seconds(pace)
    return None if v is None else (v, v)


def widen(fast: float, slow: float) -> tuple[int, int]:
    """A pace range in whole seconds per km as the watch gets it: (fast, slow).

    Each bound is rounded half up. A range under 10 s wide becomes its centre,
    rounded half up, 5 s either side: exactly 10 s wide, so it reads back from
    Garmin as it was written.
    """
    fast, slow = min(fast, slow), max(fast, slow)
    lo, hi = round_half_up(fast), round_half_up(slow)
    if hi - lo < 2 * PACE_WINDOW:
        centre = round_half_up((fast + slow) / 2)
        return centre - PACE_WINDOW, centre + PACE_WINDOW
    return lo, hi


def pace_bounds(pace: Any) -> tuple[int, int]:
    """A step's pace ("4:05", ["4:32", "4:37"] or seconds) as (fast, slow) whole seconds per km on the watch."""
    pair = _pace_pair(pace)
    if pair is None:
        raise ValueError(f"Could not read {pace!r} as a pace.")
    return widen(*pair)


def _hr(hr: Any) -> tuple[str, Any] | None:
    """("range", (low, high)), ("cap", n) or ("zone", n); None when it isn't readable or is out of range."""
    if isinstance(hr, Mapping):
        n = _number(hr.get("max")) if set(hr) == {"max"} else None
        return ("cap", round_half_up(n)) if n is not None and HR_CAP_MIN <= n <= HR_LIMITS[1] else None
    if isinstance(hr, str):
        m = _ZONE.match(hr)
        return ("zone", int(m.group(1))) if m else None
    if isinstance(hr, (list, tuple)) and len(hr) == 2:
        values = [_number(v) for v in hr]
        if any(v is None for v in values):
            return None
        low, high = round_half_up(min(values)), round_half_up(max(values))
        if low <= HR_CAP_FLOOR and HR_CAP_MIN <= high <= HR_LIMITS[1]:
            return "cap", high          # what Garmin holds for a cap, and how it reads back
        if HR_CAP_FLOOR < low and high <= HR_LIMITS[1]:
            return "range", (low, high)
    return None


def _power(power: Any) -> tuple[int, int] | None:
    if isinstance(power, (list, tuple)) and len(power) == 2:
        values = [_number(v) for v in power]
        if all(v is not None and POWER_LIMITS[0] <= v <= POWER_LIMITS[1] for v in values):
            return round_half_up(min(values)), round_half_up(max(values))
    return None


# -- naming steps, for messages ----------------------------------------------------------------

def _names(steps: Sequence[Any]) -> dict[tuple[int, ...], str]:
    """Each step's name by its path: "the warm-up", "rep 3", "the reps", "the run", "the recovery after rep 2".

    Runs outside a repeat and reps inside one are counted apart when a workout has
    both ("the run", then "the reps"); a workout of plain steps counts them all as reps.
    """
    top = [(i,) for i, st in enumerate(steps) if isinstance(st, Mapping) and _kind(st) == "interval"]
    inner = [(i, j) for i, st in enumerate(steps) if isinstance(st, Mapping) and _kind(st) == "repeat"
             for j, x in enumerate(st.get("steps") if isinstance(st.get("steps"), list) else [])
             if isinstance(x, Mapping) and _kind(x) == "interval"]
    out: dict[tuple[int, ...], str] = {}
    if not inner:
        for k, path in enumerate(top):
            out[path] = "the run" if len(top) == 1 else f"rep {k + 1}"
    else:
        for k, path in enumerate(top):
            out[path] = "the run" if len(top) == 1 else f"run {k + 1}"
        for k, path in enumerate(inner):
            out[path] = "the reps" if len(inner) == 1 else f"rep {k + 1}"

    def rest_of(items: Sequence[Any], prefix: tuple[int, ...]) -> None:
        before = None
        for i, st in enumerate(items):
            if not isinstance(st, Mapping):
                continue
            path, kind = (*prefix, i), _kind(st)
            if kind == "warmup":
                out[path] = "the warm-up"
            elif kind == "cooldown":
                out[path] = "the cool-down"
            elif kind == "interval":
                before = out.get(path)
            elif kind in ("recovery", "rest"):
                out[path] = f"the recovery after {before}" if before else "the recovery"
            elif kind == "repeat":
                out[path] = "the repeat"
                if not prefix and isinstance(st.get("steps"), list):
                    rest_of(st["steps"], path)
            else:
                out[path] = f"step {i + 1}"

    rest_of(steps, ())
    return out


def _kind(step: Mapping[str, Any]) -> str:
    return str(step.get("type") or "").strip().lower()


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _own(name: str) -> str:
    """'Rep 3's', 'The reps'': a step's name as the owner of what follows, starting a sentence."""
    return _cap(name) + ("'" if name.endswith("s") else "'s")


# -- validation ---------------------------------------------------------------------------------

def _problem(path: Sequence[int], code: str, field: str | None, step: str, message: str) -> dict[str, Any]:
    return {"path": list(path), "code": code, "field": field, "step": step, "message": message}


TARGET_WORDS = {"pace": "a pace", "hr": "a heart rate", "power": "a power target"}


def _step_problems(st: Mapping[str, Any], path: tuple[int, ...], name: str, strict: bool) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    kind = _kind(st)
    ends = []
    for key in ("duration_seconds", "distance_meters"):
        if st.get(key) is not None:
            ends.append(key)
    if st.get("until_lap") is True:
        ends.append("until_lap")
    if not ends:
        out.append(_problem(path, "no_end", "length", name, f"Set a length for {name}."))
    elif len(ends) > 1:
        out.append(_problem(path, "two_ends", "length", name, f"Give {name} a time or a distance, not both."))
    else:
        n = _number(st.get(ends[0])) if ends[0] != "until_lap" else 1.0
        if n is None or round_half_up(n) < 1:
            out.append(_problem(path, "no_end", "length", name, f"Set a length for {name}."))

    given = [k for k in ("pace", "hr", "power") if st.get(k) is not None]
    # A heart rate chosen and not set yet travels as "hr": null.
    unset_hr = "hr" in st and st.get("hr") is None and not given
    if len(given) > 1:
        out.append(_problem(path, "two_targets", "target", name,
                            f"{_cap(name)} has {TARGET_WORDS[given[0]]} and {TARGET_WORDS[given[1]]}. Keep one."))
    elif given == ["pace"]:
        pair = _pace_pair(st["pace"])
        if pair is None:
            out.append(_problem(path, "bad_pace", "target", name,
                                f"{_own(name)} pace isn't readable. Use min:sec per km, like 4:05."))
        elif not (PACE_LIMITS[0] <= widen(*pair)[0] and widen(*pair)[1] <= PACE_LIMITS[1]):
            out.append(_problem(path, "bad_pace", "target", name, f"{_own(name)} pace is outside 1:30 to 30:00 per km."))
    elif given == ["hr"]:
        read = _hr(st["hr"])
        if read is None:
            out.append(_problem(path, "bad_hr", "target", name,
                                f"{_own(name)} heart rate isn't readable. Use two numbers between 60 and 230, like 150 to 165."))
        elif read[0] == "range" and read[1][0] >= read[1][1]:
            # A range as wide as nothing (150 to 150) is an alert the watch can't use.
            out.append(_problem(path, "hr_range", "target", name, f"Make the heart rate range for {name} wider."))
    elif given == ["power"]:
        if _power(st["power"]) is None:
            out.append(_problem(path, "bad_power", "target", name,
                                f"{_own(name)} power isn't readable. Use two numbers in watts, like 240 to 260."))
    elif unset_hr and (strict or kind in WORK_TYPES):
        out.append(_problem(path, "no_target", "target", name, f"Set a heart rate for {name}."))
    elif strict and kind in WORK_TYPES and st.get("open") is not True:
        out.append(_problem(path, "no_target", "target", name, f"Set a pace for {name}."))
    return out


def validate(workout: Any, strict: bool = False, names: Mapping[Sequence[int], str] | None = None) -> list[dict[str, Any]]:
    """Why this workout can't be sent, as problems in step order. Empty: it can.

    Always: the schema, a name, running, at least one step; each step a known type
    with exactly one end (a time, a distance or the lap button) and at most one
    readable target; repeats of 1 to 99 with steps and no repeat inside.
    strict (the editor and the Coach): every warm-up, cool-down and run also carries
    a pace, a heart rate or power, or says "open": true for by feel. Recoveries need none.
    names (optional): what a caller calls a step by its path, where it knows better than the
    count does: the editor's second run on a long run is "the faster finish", not "rep 2".

    Each problem: {"path": [2] or [1, 0], "code", "field": "length" | "target" | "reps"
    | "name" | "type" | None, "step": "rep 3", "message": "Set a pace for rep 3."}.
    """
    if not isinstance(workout, Mapping) or workout.get("schema") != SCHEMA:
        return [_problem((), "not_workout", None, "", NOT_A_WORKOUT)]
    out: list[dict[str, Any]] = []
    if not isinstance(workout.get("name"), str) or not workout["name"].strip():
        out.append(_problem((), "no_name", "name", "", "Give the workout a name."))
    if str(workout.get("sport") or "running").strip().lower() != "running":
        out.append(_problem((), "sport", None, "", ONLY_RUNNING))
    steps = workout.get("steps")
    if not isinstance(steps, list) or not steps:
        return out + [_problem((), "empty", None, "", "Add at least one step.")]
    named = {**_names(steps), **{tuple(k): v for k, v in (names or {}).items()}}

    def walk(items: Sequence[Any], prefix: tuple[int, ...]) -> None:
        for i, st in enumerate(items):
            path = (*prefix, i)
            kind = _kind(st) if isinstance(st, Mapping) else ""
            if kind == "repeat":
                if prefix:
                    out.append(_problem(path, "nested", None, "the repeat", "Daash can't send repeats inside repeats yet."))
                    continue
                times = st.get("times")
                if isinstance(times, bool) or not isinstance(times, int) or times < 1:
                    out.append(_problem(path, "bad_times", "reps", "the repeat", "Set the repeats to 1 or more."))
                elif times > MAX_TIMES:
                    out.append(_problem(path, "bad_times", "reps", "the repeat", f"Set the repeats to {MAX_TIMES} or fewer."))
                inner = st.get("steps")
                if not isinstance(inner, list) or not inner:
                    out.append(_problem(path, "empty", None, "the repeat", "Add a step to the repeat."))
                else:
                    walk(inner, path)
            elif kind in STEP_TYPES:
                out.extend(_step_problems(st, path, named.get(path, f"step {i + 1}"), strict))
            else:
                out.append(_problem(path, "bad_type", "type", f"step {i + 1}",
                                    f"Step {i + 1} isn't a kind Daash knows. Use warm-up, run, recovery, rest, "
                                    "cool-down or repeat."))

    walk(steps, ())
    return out


# -- the workout as Garmin receives it ----------------------------------------------------------

def _note(value: Any) -> str | None:
    text = language.clip(value, NOTE_MAX) if isinstance(value, str) else ""
    return text or None


def _received_step(st: Mapping[str, Any]) -> dict[str, Any]:
    kind = _kind(st)
    out: dict[str, Any] = {"type": kind}
    if st.get("duration_seconds") is not None:
        out["duration_seconds"] = round_half_up(float(st["duration_seconds"]))
    elif st.get("distance_meters") is not None:
        out["distance_meters"] = round_half_up(float(st["distance_meters"]))
    else:
        out["until_lap"] = True
    if st.get("pace") is not None:
        fast, slow = pace_bounds(st["pace"])
        out["pace"] = [mmss(fast), mmss(slow)]
    elif st.get("hr") is not None:
        how, value = _hr(st["hr"])
        out["hr"] = list(value) if how == "range" else {"max": value} if how == "cap" else f"z{value}"
    elif st.get("power") is not None:
        out["power"] = list(_power(st["power"]))
    elif kind in WORK_TYPES:
        out["open"] = True
    note = _note(st.get("note"))
    if note:
        out["note"] = note
    return out


def _received_steps(steps: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for st in steps:
        if _kind(st) == "repeat":
            inner = _received_steps(st["steps"])
            if int(st["times"]) == 1:
                out.extend(inner)       # Garmin takes no repeat of 1: the steps go on as they are
            else:
                out.append({"type": "repeat", "times": int(st["times"]), "steps": inner})
        else:
            out.append(_received_step(st))
    return out


def received(workout: Mapping[str, Any]) -> dict[str, Any]:
    """The workout exactly as Garmin receives it, in the canonical form (the module's docstring).

    The one place the final steps are decided: names and notes cut to length, ends as
    whole seconds or metres, every pace as the range the watch gets (pace_bounds), a
    heart-rate cap as {"max": n}, a run with no target marked "open", a repeat of 1 as
    its steps. Doing it twice changes nothing. A workout with a problem (validate) is
    refused: ValueError with the first problem's message, never a partial workout.
    """
    problems = validate(workout)
    if problems:
        raise ValueError(problems[0]["message"])
    out: dict[str, Any] = {"schema": SCHEMA, "name": workout["name"].strip()[:NAME_MAX].strip(), "sport": "running"}
    description = workout.get("description")
    if isinstance(description, str) and description.strip():
        out["description"] = description.strip()
    out["steps"] = _received_steps(workout["steps"])
    return out


# -- Garmin's own step JSON ---------------------------------------------------------------------
# The fields the Garmin client's workout models write (workouts.build_workout), so the fixture's
# Garmin JSON is the upload itself.

_STEP_TYPE = {"warmup": (1, 1), "cooldown": (2, 2), "interval": (3, 3), "recovery": (4, 4), "rest": (5, 5)}
_CONDITION = {"lap.button": (1, 1), "time": (2, 2), "distance": (3, 3)}
_TARGET = {"no.target": (1, 1), "power.zone": (2, 2), "heart.rate.zone": (4, 4), "pace.zone": (6, 6)}
_RUNNING = {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1}


def _target_type(key: str) -> dict[str, Any]:
    type_id, order = _TARGET[key]
    return {"workoutTargetTypeId": type_id, "workoutTargetTypeKey": key, "displayOrder": order}


def garmin_steps(steps: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Canonical (received) steps as Garmin's workoutSteps: the step JSON the server uploads."""
    order = 0

    def one(st: Mapping[str, Any]) -> dict[str, Any]:
        nonlocal order
        order += 1
        if st["type"] == "repeat":
            mine = order
            return {"type": "RepeatGroupDTO", "stepOrder": mine,
                    "stepType": {"stepTypeId": 6, "stepTypeKey": "repeat", "displayOrder": 6},
                    "numberOfIterations": st["times"], "workoutSteps": [one(x) for x in st["steps"]],
                    "endCondition": {"conditionTypeId": 7, "conditionTypeKey": "iterations", "displayOrder": 7,
                                     "displayable": False},
                    "endConditionValue": float(st["times"]), "smartRepeat": False}
        type_id, type_order = _STEP_TYPE[st["type"]]
        condition, value = (("time", float(st["duration_seconds"])) if "duration_seconds" in st else
                            ("distance", float(st["distance_meters"])) if "distance_meters" in st else ("lap.button", None))
        cond_id, cond_order = _CONDITION[condition]
        out: dict[str, Any] = {
            "type": "ExecutableStepDTO", "stepOrder": order,
            "stepType": {"stepTypeId": type_id, "stepTypeKey": st["type"], "displayOrder": type_order},
            "endCondition": {"conditionTypeId": cond_id, "conditionTypeKey": condition, "displayOrder": cond_order,
                             "displayable": True}}
        if value is not None:
            out["endConditionValue"] = value
        if "pace" in st:
            fast, slow = (_pace_seconds(p) for p in st["pace"])
            # Garmin keeps a pace as speeds in metres a second, the slower first.
            out.update(targetType=_target_type("pace.zone"), targetValueOne=1000.0 / slow, targetValueTwo=1000.0 / fast)
        elif "hr" in st:
            how, found = _hr(st["hr"])
            out["targetType"] = _target_type("heart.rate.zone")
            if how == "zone":
                # A zone is the person's own: the server reads their bpm for it as it writes.
                out["zoneNumber"] = found
            else:
                low, high = (HR_CAP_FLOOR, found) if how == "cap" else found
                out.update(targetValueOne=float(low), targetValueTwo=float(high))
        elif "power" in st:
            out.update(targetType=_target_type("power.zone"), targetValueOne=float(st["power"][0]),
                       targetValueTwo=float(st["power"][1]))
        else:
            out["targetType"] = _target_type("no.target")
        if st.get("note"):
            out["description"] = st["note"]
        return out

    return [one(st) for st in steps]


def garmin_workout(workout: Mapping[str, Any]) -> dict[str, Any]:
    """A received workout as the Garmin workout JSON that is uploaded (its name, description and steps)."""
    out: dict[str, Any] = {"workoutName": workout["name"], "sportType": dict(_RUNNING)}
    if workout.get("description"):
        out["description"] = workout["description"]
    out["workoutSegments"] = [{"segmentOrder": 1, "sportType": dict(_RUNNING), "workoutSteps": garmin_steps(workout["steps"])}]
    return out


# -- Garmin's JSON read back --------------------------------------------------------------------

def _read_step(step: Mapping[str, Any]) -> dict[str, Any] | None:
    kind = str((step.get("stepType") or {}).get("stepTypeKey") or "").lower()
    kind = "interval" if kind == "other" else kind
    if kind not in STEP_TYPES:
        return None
    out: dict[str, Any] = {"type": kind}
    condition = str((step.get("endCondition") or {}).get("conditionTypeKey") or "").lower()
    value = _number(step.get("endConditionValue"))
    if condition == "time" and value and value > 0:
        out["duration_seconds"] = max(1, round_half_up(value))
    elif condition == "distance" and value and value > 0:
        out["distance_meters"] = max(1, round_half_up(value))
    elif condition in ("lap.button", "lap_button"):
        out["until_lap"] = True
    else:
        return None
    key = str((step.get("targetType") or {}).get("workoutTargetTypeKey") or "no.target").lower()
    one, two = _number(step.get("targetValueOne")), _number(step.get("targetValueTwo"))
    zone = step.get("zoneNumber")
    if key == "pace.zone" and one and two and one > 0 and two > 0:
        fast, slow = sorted((1000.0 / one, 1000.0 / two))
        out["pace"] = [mmss(round_half_up(fast)), mmss(round_half_up(slow))]
    elif key == "heart.rate.zone" and one and two:
        low, high = round_half_up(min(one, two)), round_half_up(max(one, two))
        out["hr"] = {"max": high} if low <= HR_CAP_FLOOR else [low, high]
    elif key == "heart.rate.zone" and isinstance(zone, int) and 1 <= zone <= 5:
        out["hr"] = f"z{zone}"
    elif key == "power.zone" and one and two:
        out["power"] = [round_half_up(min(one, two)), round_half_up(max(one, two))]
    elif key == "no.target":
        if kind in WORK_TYPES:
            out["open"] = True
    else:
        return None
    note = _note(step.get("description"))
    if note:
        out["note"] = note
    return out


def from_garmin(workout: Any) -> dict[str, Any] | None:
    """A Garmin running workout's JSON as daash.workout.v1, in the canonical form.

    The reverse of garmin_workout: from_garmin(garmin_workout(r)) == r for any received r.
    Paces are read as Garmin holds them (a workout made elsewhere may be narrower than
    10 s). None when it isn't a running workout or holds a step this shape can't say
    (reps, calories, a cadence target, a repeat inside a repeat), so nothing is reshaped silently.
    """
    if not isinstance(workout, Mapping):
        return None
    sport = str((workout.get("sportType") or {}).get("sportTypeKey") or "running").lower()
    if sport != "running":
        return None

    def read(items: Any, depth: int) -> list[dict[str, Any]] | None:
        out: list[dict[str, Any]] = []
        for step in sorted((s for s in items or [] if isinstance(s, Mapping)), key=lambda s: s.get("stepOrder") or 0):
            if step.get("type") == "RepeatGroupDTO" or step.get("numberOfIterations"):
                times = _number(step.get("numberOfIterations")) or _number(step.get("endConditionValue")) or 0
                inner = read(step.get("workoutSteps"), depth + 1) if depth == 0 else None
                if not inner or not 1 <= times <= MAX_TIMES:
                    return None
                if int(times) == 1:
                    out.extend(inner)
                else:
                    out.append({"type": "repeat", "times": int(times), "steps": inner})
                continue
            made = _read_step(step)
            if made is None:
                return None
            out.append(made)
        return out

    steps: list[dict[str, Any]] = []
    for segment in workout.get("workoutSegments") or []:
        found = read((segment or {}).get("workoutSteps"), 0) if isinstance(segment, Mapping) else None
        if found is None:
            return None
        steps.extend(found)
    name = str(workout.get("workoutName") or "").strip()[:NAME_MAX].strip()
    if not steps or not name:
        return None
    out: dict[str, Any] = {"schema": SCHEMA, "name": name, "sport": "running"}
    if isinstance(workout.get("description"), str) and workout["description"].strip():
        out["description"] = workout["description"].strip()
    out["steps"] = steps
    return out


# -- the confirm sheet's words ------------------------------------------------------------------

STEP_LABELS = {"warmup": "Warm-up", "cooldown": "Cool-down", "interval": "Run", "recovery": "Recover", "rest": "Stand"}


def amount_words(st: Mapping[str, Any]) -> str:
    """'1 km', '800 m', '0.5 mi', '10 min', '90 s', '2 min 30 s', 'until lap'."""
    if "distance_meters" in st:
        from ..formatting import step_distance
        return step_distance(st["distance_meters"], metres_fmt="g")
    if "duration_seconds" in st:
        s = int(st["duration_seconds"])
        if s % 60 == 0:
            return f"{s // 60} min"
        return f"{s} s" if s < 120 else f"{s // 60} min {s % 60} s"
    return "until lap"


def target_words(st: Mapping[str, Any]) -> str:
    """'4:30–4:40 /km', '165–175 bpm', 'up to 140 bpm', 'Heart rate zone 4', '240–260 W', 'by feel', 'jog', 'walk'."""
    if "pace" in st:
        return f"{st['pace'][0]}–{st['pace'][1]} /km"
    if "hr" in st:
        how, value = _hr(st["hr"])
        return f"{value[0]}–{value[1]} bpm" if how == "range" else f"up to {value} bpm" if how == "cap" else f"Heart rate zone {value}"
    if "power" in st:
        return f"{st['power'][0]}–{st['power'][1]} W"
    if st.get("open"):
        return "by feel"
    if st["type"] == "recovery":
        return "walk" if str(st.get("note") or "").strip().lower() == "walk" else "jog"
    return ""


def step_lines(workout: Mapping[str, Any]) -> list[dict[str, Any]]:
    """A canonical workout as the lines the confirm sheet lists, in the order the watch runs them.

    A repeat is a line of its own ({"depth": 0, "repeat": 5, "text": "5 ×"}) with its steps
    at depth 1 under it. Each step: {"depth", "label", "amount", "target", "note", "text"},
    e.g. "Run · 1 km · 4:30–4:40 /km", "Recover · 2 min · jog", "Stand · 1 min",
    "Run · 20 s · by feel · Strides".
    """
    out: list[dict[str, Any]] = []

    def add(st: Mapping[str, Any], depth: int) -> None:
        if st["type"] == "repeat":
            out.append({"depth": depth, "repeat": st["times"], "text": f"{st['times']} ×"})
            for x in st["steps"]:
                add(x, depth + 1)
            return
        target = target_words(st)
        note = st.get("note") or ""
        if st["type"] == "recovery" and note.strip().lower() in ("walk", "jog") and "pace" not in st and "hr" not in st:
            note = ""           # already said as the target word
        label, amount = STEP_LABELS[st["type"]], amount_words(st)
        out.append({"depth": depth, "label": label, "amount": amount, "target": target, "note": note,
                    "text": " · ".join(x for x in (label, amount, target, note) if x)})

    for st in workout["steps"]:
        add(st, 0)
    return out
