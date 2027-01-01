"""A training plan as one thing: created together, read back together, kept in Garmin.

Until now a plan was a string of separate create and schedule calls, and
"how is the plan going" had to be reassembled from the calendar every time.
This makes the block itself the unit: create_plan builds and schedules every
session in one go, and get_plan reads it back week by week with each session
marked done, missed or still to come.

A plan lives where the sessions live, on the Garmin calendar, and its
membership is written into each workout's name as a short code after a middle
dot, "Threshold 5x1k · HM". So a plan made on a laptop is the same plan on the
hosted connector. The server keeps only what its past days were planned as
(plan_history.py). The code is also what shows on the watch, so it is short
and readable rather than an id.
"""

from __future__ import annotations

import itertools
import re
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Callable, Iterable, Mapping, Sequence

from . import units
from .cycling import is_ride
from .domain import plan_frame
from .formatting import DateError, drop_empty, duration, hr_text, pace_bounds_clocks, pace_per_km, pace_window, parse_date, step_distance
from .plan import DEFAULT_MPS, category, monday_of, planned_distance_m
from .progress import Actual, Planned, _times, is_fixed_day, looks_easy, match, match_v2
from .workouts import (TIMED_SPORTS, UnresolvedExercises, WorkoutError, build_strength_workout, build_timed_workout, build_workout,
                       format_pace, timed_minutes)

TAG_SEP = " · "
LABEL_RE = re.compile(r"^[A-Z0-9]{2,8}$")
# New plans get a short code, since it sits at the end of every workout name on
# the calendar and the watch. Plans made with longer codes still read back.
NEW_LABEL_RE = re.compile(r"^[A-Z0-9]{2,3}$")
TITLE_RE = re.compile(r" · ([A-Z0-9]{2,8})$")

MAX_SESSIONS = 170
MAX_WEEKS_AHEAD = 30
# A label only counts as a plan once it tags at least this many sessions, so a
# one-off workout someone happened to name "Easy · Z2" is not mistaken for one.
MIN_PLAN_SESSIONS = 2


class PlanError(ValueError):
    """Bad plan input or state; the message is shown to the user."""


# --------------------------------------------------------------------------
# Names and labels
# --------------------------------------------------------------------------


def normalise_label(label: str | None, goal: str, *, new: bool = False) -> str:
    """HM, 10K, B1: capitals and digits, from the goal if not given.

    A new plan's code is two or three characters; looking one up accepts the
    up-to-eight that older plans were made with.
    """
    pattern = NEW_LABEL_RE if new else LABEL_RE
    if label:
        cleaned = re.sub(r"[^A-Za-z0-9]", "", str(label)).upper()
        if not pattern.match(cleaned):
            raise PlanError(
                f"Plan label {label!r} must be 2 or 3 letters or digits, like HM, 10K or B1."
                if new else
                f"Plan label {label!r} must be 2 to 8 letters or digits, like HM or 10K."
            )
        return cleaned
    words = re.findall(r"[A-Za-z0-9]+", goal or "")
    known = {"half": "HM", "marathon": "MAR", "10k": "10K", "5k": "5K", "ultra": "ULT"}
    lowered = [w.lower() for w in words]
    if "half" in lowered:
        return "HM"
    for word in lowered:
        if word in known:
            return known[word]
    initials = "".join(w[0] for w in words[:3]).upper()
    return initials if NEW_LABEL_RE.match(initials) else "PL"


def tagged(name: str, label: str) -> str:
    base = strip_tag(name.strip())
    return f"{base}{TAG_SEP}{label}"


def label_of(title: str | None) -> str | None:
    found = TITLE_RE.search(title or "")
    return found.group(1) if found else None


def strip_tag(title: str) -> str:
    return TITLE_RE.sub("", title or "")


MAX_NAME = 40
MAX_METHOD = 60
MAX_MILESTONES = 4
MAX_PHASE = 12
# A plan with more phases than this is bands too thin to read.
MAX_PHASES = 8
# How much a race matters, for its marker on the card: the goal race, a key
# race on the way, a tune-up, anything else.
RACE_TIERS = ("goal", "key", "tune", "other")
# A date that isn't a race (a wedding, a holiday): plan_frame.is_event.
EVENT_TIER = plan_frame.EVENT_TIER
is_event = plan_frame.is_event
MILESTONE_TIERS = RACE_TIERS + (EVENT_TIER,)
TIER_MARK = "tier:"


def describe(
    goal: str,
    label: str,
    first: date,
    last: date,
    note: str | None,
    *,
    name: str | None = None,
    method: str | None = None,
    phase: str | None = None,
    milestones: Sequence[Mapping[str, Any]] | None = None,
    phases: Sequence[Mapping[str, Any]] | None = None,
) -> str:
    """What each workout carries in its description, readable in Garmin Connect.

    The plan's name, method, this session's phase and the milestones ride
    along in plain lines, so the card can read them back from Garmin and
    nothing about the plan is kept anywhere else. Every workout also carries
    the whole plan's phases by week, so a long plan read a batch at a time
    still bands every week from the first workout read.
    """
    lines = [f"Plan {label}: {goal.strip()}, {first.isoformat()} to {last.isoformat()}."]
    block = " \u00b7 ".join(x.strip() for x in (name, method) if x and x.strip())
    if block:
        lines.append(f"Block: {block}")
    if phase and phase.strip():
        lines.append(f"Phase: {phase.strip()}")
    if milestones:
        parts = []
        for m in milestones:
            bits = [str(m.get("label", "")).strip()]
            bits += [str(m[k]).strip() for k in ("date", "target") if m.get(k)]
            if m.get("tier"):
                bits.append(f"{TIER_MARK}{m['tier']}")
            parts.append(", ".join(b for b in bits if b))
        lines.append("Milestones: " + " | ".join(parts))
    if phases:
        lines.append("Phases: " + " | ".join(
            f"{p['label']} {p['from_week']}-{p['to_week']}" for p in phases
        ))
    text = "\n".join(lines)
    return f"{note.strip()}\n\n{text}" if note and note.strip() else text


def _line(text: str | None, head: str) -> str | None:
    found = re.search(rf"^{head}: (.+)$", text or "", re.MULTILINE)
    return found.group(1).strip() if found else None


def block_from_description(text: str | None) -> dict[str, str]:
    """{name, method} from a workout's notes, whichever of the two it carries."""
    line = _line(text, "Block")
    if not line:
        return {}
    name, _, method = line.partition(" \u00b7 ")
    return drop_empty({"name": name.strip() or None, "method": method.strip() or None})


def has_plan_lines(text: str | None) -> bool:
    """Whether a workout's note carries its block's own lines (its goal, name, method or phase)."""
    return any(re.match(r"(?:Plan \w{2,8}|Block|Phases?|Milestones):", line.strip()) for line in (text or "").splitlines())


def phase_from_description(text: str | None) -> str | None:
    found = _line(text, "Phase")
    return found[:MAX_PHASE] if found else None


def phases_from_description(text: str | None) -> list[dict[str, Any]]:
    """The plan's phases by week, [{label, from_week, to_week}], from a
    workout's notes; empty for a plan made before they were written there."""
    out: list[dict[str, Any]] = []
    for part in (_line(text, "Phases") or "").split(" | "):
        found = re.fullmatch(r"(.+?) (\d+)-(\d+)", part.strip())
        if found:
            out.append({"label": found.group(1)[:MAX_PHASE], "from_week": int(found.group(2)),
                        "to_week": int(found.group(3))})
    return out


def plan_start_from_description(text: str | None, label: str) -> date | None:
    found = re.search(rf"Plan {re.escape(label)}: .+?, (\d{{4}}-\d{{2}}-\d{{2}}) to", text or "")
    try:
        return date.fromisoformat(found.group(1)) if found else None
    except ValueError:
        return None


def plan_end_from_description(text: str | None, label: str) -> date | None:
    """The last date the plan was written to run to ("Plan HM: ..., 2026-10-20 to 2027-02-14."),
    whatever of it is still on the calendar."""
    found = re.search(rf"Plan {re.escape(label)}: .+?, \d{{4}}-\d{{2}}-\d{{2}} to (\d{{4}}-\d{{2}}-\d{{2}})", text or "")
    try:
        return date.fromisoformat(found.group(1)) if found else None
    except ValueError:
        return None


def phase_by_week(prepared: Sequence[Mapping[str, Any]], first: date) -> list[dict[str, Any]]:
    """The phases sessions were given, as runs of weeks from the plan's first.

    A week takes the phase most of its sessions carry, and a week without
    one stays in the phase before, as the card bands them. Too many phases
    to band, or none, and nothing is written.
    """
    weeks = [{"week": (monday_of(p["date"]) - monday_of(first)).days // 7 + 1,
              "sessions": [{"phase": p.get("phase")}]} for p in prepared]
    merged: dict[int, dict[str, Any]] = {}
    for w in weeks:
        merged.setdefault(w["week"], {"week": w["week"], "sessions": []})["sessions"] += w["sessions"]
    spans = phase_spans([merged[k] for k in sorted(merged)]) or []
    return spans if len(spans) <= MAX_PHASES else []


# A distance in a session's name: "Long 26km w 12km MP" is 26, the first
# one, but "5x1km" is the reps, not the run, so a number after an x is not.
_NAME_KM_RE = re.compile(r"(?<![x\u00d7\d.])(\d+(?:\.\d+)?)\s*(km|k|mi|miles?)\b", re.IGNORECASE)


_OPTIONAL_RE = re.compile(r"\boptional\b|\bopzionale\b|\bfacultati(?:f|ve)\b", re.IGNORECASE)


def is_optional(name: str | None) -> bool:
    """A session its name says is optional: "5km easy (optional)"."""
    return bool(_OPTIONAL_RE.search(name or ""))


def km_from_name(name: str | None) -> float | None:
    """A run's distance as its name gives it, for a session whose workout
    hasn't been read yet: "Long 32km", "10k easy", "Tune-up half". A guess,
    and None when the name doesn't say."""
    text = strip_tag(name or "")
    found = _NAME_KM_RE.search(text)
    if found:
        km = float(found.group(1)) * (1.609344 if found.group(2).lower().startswith("mi") else 1)
        return round(km, 1) if 0 < km <= 100 else None
    low = text.lower()
    if re.search(r"\bhalf\b", low):
        return 21.1
    if "marathon" in low:
        return 42.2
    if "parkrun" in low:
        return 5.0
    return None


def milestones_from_description(text: str | None) -> list[dict[str, str]]:
    line = _line(text, "Milestones")
    out: list[dict[str, str]] = []
    for part in (line or "").split(" | "):
        bits = [b.strip() for b in part.split(",") if b.strip()]
        if not bits:
            continue
        m: dict[str, str] = {"label": bits[0]}
        for bit in bits[1:]:
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", bit):
                m["date"] = bit
            elif bit.startswith(TIER_MARK) and bit[len(TIER_MARK):] in MILESTONE_TIERS:
                m["tier"] = bit[len(TIER_MARK):]
            else:
                m["target"] = bit
        out.append(m)
    return out


def check_milestones(milestones: Any) -> list[dict[str, str]]:
    """Milestones as given, checked: a label each, an optional date and target."""
    if not milestones:
        return []
    if not isinstance(milestones, (list, tuple)) or len(milestones) > MAX_MILESTONES:
        raise PlanError(f"Give at most {MAX_MILESTONES} milestones, each with a label and an optional date and target.")
    out = []
    for i, m in enumerate(milestones, start=1):
        if not isinstance(m, Mapping) or not str(m.get("label", "")).strip():
            raise PlanError(f"Milestone {i} needs a label, like 'Half check' or 'Race day'.")
        row = {"label": str(m["label"]).strip()[:30].replace("|", "/").replace(",", " ")}
        if m.get("date"):
            try:
                row["date"] = parse_date(m["date"], default_today=False)
            except DateError as exc:
                raise PlanError(f"Milestone {i}: {exc}") from exc
        if m.get("target"):
            row["target"] = str(m["target"]).strip()[:20].replace("|", "/").replace(",", " ")
        if m.get("tier"):
            tier = str(m["tier"]).strip().lower()
            if tier not in MILESTONE_TIERS:
                raise PlanError(f"Milestone {i}: tier is one of {', '.join(MILESTONE_TIERS)}.")
            row["tier"] = tier
        out.append(row)
    return out


_STEP_LABELS = {
    "warmup": "Warm up", "cooldown": "Cool down", "interval": "Run", "recovery": "Recover",
    "rest": "Rest", "other": "Run",
}


def _amount(step: Mapping[str, Any], *, swim: bool = False) -> str | None:
    """How long a step lasts, as the person reads it (miles when their Garmin is)."""
    kind = ((step.get("endCondition") or {}).get("conditionTypeKey") or "").lower()
    value = float(step.get("endConditionValue") or 0)
    if kind == "time" and value:
        minutes, secs = divmod(int(round(value)), 60)
        if not secs:
            return f"{minutes} min"
        return f"{int(round(value))} s" if value < 120 else f"{minutes}:{secs:02d}"
    if kind == "distance" and value:
        return step_distance(value, swim=swim)
    if kind == "reps" and value:
        return f"{value:.0f} reps"
    if kind in ("lap.button", "lap_button"):
        return "until lap"
    return None


def _target(step: Mapping[str, Any]) -> str | None:
    """The step's target, the way a runner reads it: pace per km or heart rate."""
    key = ((step.get("targetType") or {}).get("workoutTargetTypeKey") or "").lower()
    one, two = step.get("targetValueOne"), step.get("targetValueTwo")
    if key == "pace.zone" and one and two:
        # Stored as speeds in m/s. Round once in the unit being shown: a whole
        # second per km first is what turned 10:30 /mi into 10:29.
        quick, slow = sorted((1000.0 / float(one), 1000.0 / float(two)))
        return pace_window(quick, slow)
    if key == "heart.rate.zone" and one and two:
        return hr_text(one, two)
    if key == "heart.rate.zone" and step.get("zoneNumber"):
        return f"HR zone {step['zoneNumber']}"
    if key == "power.zone" and one and two:
        low, high = sorted((float(one), float(two)))
        return f"{low:.0f}\u2013{high:.0f} W"
    return None


# A swim's work steps are labelled by stroke, as a swimmer reads a set.
_STROKE_LABELS = {
    "free": "Freestyle", "backstroke": "Backstroke", "breaststroke": "Breaststroke",
    "fly": "Butterfly", "individual_medley": "IM", "drill": "Drill",
}


def workout_steps(workout: Mapping[str, Any] | None) -> list[dict[str, Any]] | None:
    """A workout's steps, readable at a glance: what, how long, at what target.

    Repeats keep their structure (6 x [800 m, 90 s recover]), because that is
    how a session is understood and how the watch runs it. Strength steps name
    the exercise. None when the workout has no steps worth showing.
    """
    sport = ((workout or {}).get("sportType") or {}).get("sportTypeKey") or ""
    work = "Ride" if "cycl" in sport or "bik" in sport else "Swim" if "swim" in sport else "Run"

    def read(steps: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for step in sorted(steps or [], key=lambda s: s.get("stepOrder") or 0):
            if step.get("type") == "RepeatGroupDTO" or step.get("numberOfIterations"):
                inner = read(step.get("workoutSteps") or [])
                times = int(step.get("numberOfIterations") or step.get("endConditionValue") or 1)
                if inner:
                    out.append({"kind": "repeat", "times": times, "steps": inner})
                continue
            kind = ((step.get("stepType") or {}).get("stepTypeKey") or "other").lower()
            exercise = step.get("exerciseName") or step.get("category")
            stroke = _STROKE_LABELS.get(((step.get("strokeType") or {}).get("strokeTypeKey") or "").lower())
            label = (str(exercise).replace("_", " ").capitalize() if exercise
                     else stroke if stroke and kind in ("interval", "other")
                     else work if kind in ("interval", "other") else _STEP_LABELS.get(kind, work))
            out.append(drop_empty({
                "kind": kind,
                "label": label,
                "amount": _amount(step, swim=work == "Swim"),
                "target": _target(step),
                "note": (step.get("description") or "").strip() or None,
            }))
        return out

    steps: list[dict[str, Any]] = []
    for segment in (workout or {}).get("workoutSegments") or []:
        steps.extend(read(segment.get("workoutSteps") or []))
    return steps or None


def _with_efforts(steps: list[dict[str, Any]] | None, efforts: Sequence[str]) -> list[dict[str, Any]] | None:
    """Each step with "effort" (easy, work or rec) as the shape bar classed it (Nov 14:
    the chat card coloured a long run's steps one way and its bar another).

    Left as they are when the two lists don't line up step for step.
    """
    def leaves(items: Sequence[Mapping[str, Any]]) -> int:
        return sum(leaves(i.get("steps") or []) if i.get("kind") == "repeat" else 1 for i in items)

    if not steps or len(efforts) != leaves(steps):
        return steps
    queue = iter(efforts)

    def mark(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        return [{**i, "steps": mark(i.get("steps") or [])} if i.get("kind") == "repeat" else {**i, "effort": next(queue)}
                for i in items]

    return mark(steps)


def goal_from_description(text: str | None, label: str) -> str | None:
    found = re.search(rf"Plan {re.escape(label)}: (.+?), \d{{4}}-\d{{2}}-\d{{2}} to", text or "")
    return found.group(1) if found else None


# --------------------------------------------------------------------------
# Creating
# --------------------------------------------------------------------------


# Session spellings chats send (Nov 26, tools-v2): create_plan failed on them
# with "needs a name", "Could not read ... as a date" or an unknown sport.
SPORT_WORDS = {
    "run": "running", "runs": "running", "jog": "running", "trail": "trail_running",
    "bike": "cycling", "ride": "cycling", "cycle": "cycling", "biking": "cycling", "indoor_cycling": "cycling",
    "swim": "swimming", "pool": "swimming",
    "gym": "strength", "weights": "strength", "strength_training": "strength", "lifting": "strength",
    # Dec 6: a class or mat session, kept as its own kind (workouts.TIMED_SPORTS).
    "reformer": "pilates", "reformer_pilates": "pilates", "mat_pilates": "pilates", "barre": "pilates",
    "stretch": "mobility", "stretching": "mobility", "flexibility": "mobility", "foam_rolling": "mobility",
    "cardio_training": "cardio", "cross_training": "cardio", "elliptical": "cardio", "aerobics": "cardio",
    "intervals_class": "hiit", "circuit": "hiit", "circuits": "hiit",
}
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def loose_date(value: Any, today: date) -> str | None:
    """'Mon 1 Dec', '1 December', 'December 1, 2026', '2026/12/01' as YYYY-MM-DD.

    A day and month with no year is the next one on or after today. None when
    it isn't one of these, so the usual date error stands.
    """
    text = str(value or "").strip().lower().replace(",", " ").replace(".", " ")
    match = re.fullmatch(r"(\d{4})[/.](\d{1,2})[/.](\d{1,2})", str(value or "").strip())
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
        except ValueError:
            return None
    words = [w for w in text.split() if w not in ("mon", "tue", "tues", "wed", "thu", "thur", "thurs", "fri",
                                                    "sat", "sun", "monday", "tuesday", "wednesday", "thursday",
                                                    "friday", "saturday", "sunday", "the", "of")]
    day_n = month_n = year_n = None
    for word in words:
        digits = re.sub(r"(st|nd|rd|th)$", "", word)
        if digits.isdigit():
            number = int(digits)
            if number > 31:
                year_n = number
            elif day_n is None:
                day_n = number
        elif word[:3] in _MONTHS and month_n is None:
            month_n = _MONTHS[word[:3]]
    if not (day_n and month_n):
        return None
    try:
        found = date(year_n or today.year, month_n, day_n)
        if year_n is None and found < today:
            found = date(today.year + 1, month_n, day_n)
        return found.isoformat()
    except ValueError:
        return None


def common_session_keys(raw: Any, today: date) -> Any:
    """A create_plan session with the spellings chats use turned into the ones prepare reads."""
    if not isinstance(raw, dict):
        return raw
    out = dict(raw)
    if not str(out.get("name") or "").strip():
        for key in ("title", "workout_name", "workoutName", "session", "label"):
            if isinstance(out.get(key), str) and out[key].strip():
                out["name"] = out[key]
                break
    if not out.get("date"):
        for key in ("day", "when", "scheduled_for", "on", "start_date"):
            if out.get(key):
                out["date"] = out[key]
                break
    if out.get("date"):
        try:
            parse_date(out["date"], default_today=False)
        except DateError:
            out["date"] = loose_date(out["date"], today) or out["date"]
    sport = out.get("sport") or out.get("sport_type") or out.get("activity") or out.get("kind")
    if isinstance(sport, str) and sport.strip():
        word = sport.strip().lower().replace(" ", "_")
        out["sport"] = SPORT_WORDS.get(word, word)
    if out.get("exercises") and not out.get("steps") and not out.get("sport"):
        out["sport"] = "strength"
    if not out.get("steps"):
        for key in ("workout_steps", "workoutSteps", "structure", "intervals"):
            if isinstance(out.get(key), list):
                out["steps"] = out[key]
                break
    return out


def prepare(
    goal: str,
    sessions: Sequence[Mapping[str, Any]],
    label: str | None,
    today: date,
    *,
    name: str | None = None,
    method: str | None = None,
    milestones: Any = None,
    ftp: float | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Validate every session and build its workout before anything is created.

    A plan that fails at session 40 of 60 leaves a half-built block on the
    calendar, so everything that can be checked locally is checked first.
    """
    if not goal or not str(goal).strip():
        raise PlanError("The plan needs a goal, like 'Half marathon, 1:40, 15 November'.")
    if not sessions:
        raise PlanError("The plan has no sessions.")
    if len(sessions) > MAX_SESSIONS:
        raise PlanError(f"{len(sessions)} sessions is more than one plan should hold ({MAX_SESSIONS}).")

    code = normalise_label(label, goal, new=True)
    # Named apart from each session's name below, which used to shadow it.
    plan_name = str(name).strip()[:MAX_NAME].replace("\n", " ") if name and str(name).strip() else None
    plan_method = str(method).strip()[:MAX_METHOD].replace("\n", " ") if method and str(method).strip() else None
    marks = check_milestones(milestones)
    horizon = today + timedelta(weeks=MAX_WEEKS_AHEAD)
    prepared: list[dict[str, Any]] = []
    # Exercise names with no safe match, from every gym session, so they're all put right in one retry.
    unresolved: list[Any] = []
    for index, raw in enumerate(sessions, start=1):
        try:
            day = date.fromisoformat(parse_date(raw.get("date"), default_today=False))
        except DateError as exc:
            raise PlanError(f"Session {index}: {exc}") from exc
        if day < today:
            raise PlanError(f"Session {index} is dated {day.isoformat()}, which has passed.")
        if day > horizon:
            raise PlanError(f"Session {index} is more than 30 weeks out ({day.isoformat()}).")
        name = str(raw.get("name") or "").strip()
        if not name:
            raise PlanError(f"Session {index} needs a name.")
        # Optional rides in the name, the one place Garmin keeps it, so the
        # watch says so too and the card never counts it as missed.
        if raw.get("optional") and not is_optional(name):
            name = f"{name} (optional)"
        sport = str(raw.get("sport") or "running").strip().lower()
        # Dec 6: "Pilates class" sent as a strength day with no exercises, or with no sport and no
        # steps, is the class its name says, not an error about exercises or steps.
        if not raw.get("exercises") and not raw.get("steps") and (sport == "strength" or not raw.get("sport")):
            named = activity_kind(name)
            named = "mobility" if named == "yoga" and re.search(r"mobility|stretch", name, re.IGNORECASE) else named
            if named in TIMED_SPORTS:
                sport = named
        try:
            if sport == "strength":
                # A gym session: its exercises from Garmin's catalogue, as
                # create_strength_workout builds them.
                workout, summary, estimated = build_strength_workout(
                    tagged(name, code), raw.get("exercises") or [], None,
                )
            elif sport in TIMED_SPORTS:
                # Pilates, yoga, mobility, cardio, HIIT: a kind and a length, nothing else (Dec 6).
                workout, summary, estimated = build_timed_workout(tagged(name, code), sport, timed_minutes(raw))
            else:
                workout, summary, estimated = build_workout(
                    tagged(name, code), sport, raw.get("steps") or [], None,
                    raw.get("pool_length_meters"), ftp,
                )
        except UnresolvedExercises as exc:
            unresolved += exc.unresolved
            continue
        except WorkoutError as exc:
            raise PlanError(f"Session {index} ({name}): {exc}") from exc
        phase = str(raw.get("phase") or "").strip()[:MAX_PHASE].replace("\n", " ") or None
        prepared.append(
            {"date": day, "name": name, "workout": workout, "summary": summary,
             "estimated": estimated, "note": raw.get("description"), "phase": phase}
        )

    if unresolved:
        raise PlanError(str(UnresolvedExercises(unresolved)))

    prepared.sort(key=lambda p: p["date"])
    first, last = prepared[0]["date"], prepared[-1]["date"]
    spans = phase_by_week(prepared, first)
    for item in prepared:
        item["workout"].description = describe(
            goal, code, first, last, item["note"],
            name=plan_name, method=plan_method, phase=item["phase"], milestones=marks, phases=spans,
        )
    return code, prepared


# --------------------------------------------------------------------------
# The shape of a session
# --------------------------------------------------------------------------

SHAPE_MAX_SEGMENTS = 60
# A body step this much faster than the slowest body step is work, not easy
# running: about 20 s/km at a 5:00 easy pace.
WORK_SPEED_RATIO = 1.06
RACE_RE = re.compile(r"race|parkrun|marathon|\bhalf\b|\b5k\b|\b10k\b", re.IGNORECASE)
NOT_RACE_RE = re.compile(r"pace|tempo|easy|long run|prep|sim", re.IGNORECASE)

# A hard session is one of two kinds, the same for a run or a ride, so the
# card reads by effort whatever the sport: threshold (tempo, threshold,
# sub-threshold, sweet spot, steady and marathon-pace work) or intervals
# (VO2 max, speed, hills and short reps). The name says it when it can.
VO2_NAME_RE = re.compile(r"vo2|v02|anaerobic|tabata|track|\bspeed\b|\bmax\b", re.IGNORECASE)
SPRINT_NAME_RE = re.compile(r"sprint", re.IGNORECASE)
THRESHOLD_NAME_RE = re.compile(
    r"threshold|tempo|sub-?t\b|cruise|sweet ?spot|\bss\b|\bftp\b|over-?unders?|marathon pace|\bmp\b|\bhmp\b"
    r"|steady|progression|race pace|\blt\b|lactate|norwegian|singles",
    re.IGNORECASE,
)
INTERVALS_NAME_RE = re.compile(
    r"hills?\b|fartlek|\b[2-8]00s\b|\b[2-8]00 ?m\b|\b[35]k pace|mile pace|\b(?:15|20|30|40|45)\s?/\s?(?:15|20|30)\b",
    re.IGNORECASE,
)
REPS_NAME_RE = re.compile(r"intervals?|reps|\d\s?[x\u00d7]\s?\d", re.IGNORECASE)
# Said to be gentle, so no structure makes it hard: run-walks above all,
# and an easy run with strides or a few sprints, "Easy 8k + 6x20s strides".
GENTLE_NAME_RE = re.compile(r"easy|recovery|shake-?out|walk|strides|aerobic|endurance|zone ?[12]\b|\bz[12]\b", re.IGNORECASE)

# Read from the steps when the name doesn't say. Work has to amount to
# something, so strides or a few sprints don't make a run hard.
EFFORT_MIN_WORK_S = 240
EFFORT_MIN_WORK_SHARE = 0.1
# Reps this short with recoveries this long are intervals: 5 x 3 min with
# 2-3 min jogs. Longer reps or short recoveries are threshold, which keeps
# Norwegian singles (10 x 1 km, 60 s jogs) as threshold. A ride's VO2 max
# reps run longer than a run's.
INTERVAL_REP_S = {"run": 300, "ride": 480}
INTERVAL_REST_RATIO = 0.5
SHORT_REP_S = 120
SHORT_REP_REST_RATIO = 0.4
# A body step this much above the gentlest one is work, by target kind.
WORK_LEVEL_RATIO = {"pace": WORK_SPEED_RATIO, "power": 1.12, "hr": 1.06}
WARMUP_LEVEL_RATIO = {"pace": 1.15, "power": 1.25, "hr": 1.12}
# Distance steps without a pace target are timed at these speeds.
RIDE_MPS = 8.0


def _speed(step: Mapping[str, Any]) -> float | None:
    key = ((step.get("targetType") or {}).get("workoutTargetTypeKey") or "").lower()
    one, two = step.get("targetValueOne"), step.get("targetValueTwo")
    if key == "pace.zone" and one and two:
        return (float(one) + float(two)) / 2
    return None


def workout_shape(workout: Mapping[str, Any] | None, easy_mps: float | None = None,
                  timed: bool = False, efforts: list[str] | None = None) -> list[dict[str, Any]] | None:
    """A run or ride as segments the card draws: easy, work and recovery, each by its distance.

    Built from the structured steps, repeats unrolled, time steps converted at
    their pace target (an easy pace when they have none; a ride's at a steady
    speed, so its parts are drawn by time). Work is what sits inside a repeat,
    or a body step clearly harder than the gentlest one, so a long run with
    marathon-pace stretches shows them; or a tempo's one block between its
    warm-up and cool-down, when its pace or target says so. The warm-up and
    cool-down are marked "part" and kept apart from the body, so the card can
    tell them from the work in a hard session whose targets don't say. A
    strength session or a swim has no shape worth drawing this way.

    With easy_mps, untargeted steps are converted at that speed (the runner's
    own easy pace) instead of the default; timed adds each segment's seconds,
    and "by": "time" on segments whose step was set by time. With efforts, a
    list, it gets each step as written (repeats not unrolled) classed the same
    way, "easy", "work" or "rec", so a step list can be coloured like the bar.
    """
    if not workout:
        return None
    sport = ((workout.get("sportType") or {}).get("sportTypeKey") or "running").lower()
    ride = is_ride(sport)
    if category(sport) != "run" and not ride:
        return None
    flat: list[tuple[str, float, tuple[str, float] | None, bool, float, bool]] = []
    written: list[int] = []  # each step as written, by its place in flat

    def walk(steps: Sequence[Mapping[str, Any]], in_repeat: bool) -> None:
        for step in sorted(steps or [], key=lambda x: x.get("stepOrder") or 0):
            if step.get("type") == "RepeatGroupDTO" or step.get("numberOfIterations"):
                times = int(step.get("numberOfIterations") or step.get("endConditionValue") or 1)
                before = len(flat)
                walk(step.get("workoutSteps") or [], True)
                inner = flat[before:]
                for _ in range(max(0, times - 1)):
                    flat.extend(inner)
                continue
            kind = ((step.get("stepType") or {}).get("stepTypeKey") or "other").lower()
            cond = ((step.get("endCondition") or {}).get("conditionTypeKey") or "").lower()
            value = float(step.get("endConditionValue") or 0)
            level = _level(step)
            speed = RIDE_MPS if ride else (_speed(step) or easy_mps or DEFAULT_MPS)
            if cond == "distance":
                metres, seconds = value, value / speed
            elif cond == "time":
                metres, seconds = value * speed, value
            else:
                metres = seconds = 0.0
            written.append(len(flat))
            flat.append((kind, metres, level, in_repeat, seconds, cond == "time"))

    for segment in workout.get("workoutSegments") or []:
        walk(segment.get("workoutSteps") or [], False)
    if not flat:
        return None

    ends = ("warmup", "cooldown")
    body = [f for f in flat if f[0] not in ends + ("recovery", "rest")]
    any_repeat = any(f[3] for f in body)
    flanked = any(f[0] in ends for f in flat)
    lowest: dict[str, float] = {}
    for _, _, level, _, _, _ in body:
        if level and level[0] in WORK_LEVEL_RATIO:
            lowest[level[0]] = min(lowest.get(level[0], level[1]), level[1])
    warm = {level[0]: level[1] for kind, _, level, _, _, _ in flat if kind in ends and level}

    def classify(kind: str, level: tuple[str, float] | None, in_repeat: bool) -> str:
        if kind in ends:
            return "easy"
        if kind in ("recovery", "rest"):
            return "rec"
        if in_repeat:
            return "work"
        if level and level[0] == "zone":
            # A heart rate zone: 3 and up is work, in a session built round it.
            return "work" if level[1] >= 3 and flanked and len(body) == 1 and not any_repeat else "easy"
        if not level or level[0] not in WORK_LEVEL_RATIO:
            return "easy"
        unit, value = level
        ratio = WORK_LEVEL_RATIO[unit]
        if len(body) > 1 or any_repeat:
            if value >= lowest[unit] * ratio:
                return "work"
            # The only step targeted this way, so nothing of its kind to beat:
            # a long run's easy part set by heart rate and its fast finish by
            # pace. The finish is measured against an easy pace instead.
            alone = sum(1 for f in body if f[2] and f[2][0] == unit) == 1
            if alone and unit == "pace" and not ride and value >= (easy_mps or DEFAULT_MPS) * ratio:
                return "work"
            return "easy"
        # One block on its own: work when it's run well above an easy pace, or
        # above its own warm-up, with a warm-up or cool-down around it.
        if not flanked:
            return "easy"
        if unit == "pace" and not ride and value >= DEFAULT_MPS * ratio:
            return "work"
        return "work" if unit in warm and value >= warm[unit] * ratio else "easy"

    if efforts is not None:
        efforts.extend(classify(flat[i][0], flat[i][2], flat[i][3]) for i in written)
    segments: list[dict[str, Any]] = []
    for kind, metres, level, in_repeat, seconds, by_time in flat:
        km = metres / 1000
        if km < 0.05:
            continue
        k = classify(kind, level, in_repeat)
        part = "wu" if kind == "warmup" else "cd" if kind == "cooldown" else None
        last = segments[-1] if segments else None
        if last and last["k"] == k == "easy" and last.get("part") == part:
            last["km"] = round(last["km"] + km, 2)
            if timed:
                last["secs"] = round(last["secs"] + seconds)
                if not by_time:
                    last.pop("by", None)
        else:
            segments.append({"k": k, "km": round(km, 2), **({"part": part} if part else {}),
                             **({"secs": round(seconds)} if timed else {}),
                             **({"by": "time"} if timed and by_time else {})})
    return segments[:SHAPE_MAX_SEGMENTS] or None


# The sport as the card's small icon shows it, from Garmin's type key. Order
# matters: "trail_running" is a run, "cardio_training" isn't strength.
_KINDS = (
    ("swim", "swim"), ("yoga", "yoga"), ("pilates", "pilates"), ("mobility", "yoga"), ("breath", "yoga"),
    ("hiit", "hiit"), ("cardio", "cardio"), ("strength", "strength"), ("hik", "hike"), ("walk", "walk"),
    ("run", "run"),
)


def activity_kind(type_key: Any) -> str:
    """run, ride, strength, swim, yoga, pilates, hiit, cardio, hike, walk or other."""
    key = str(type_key or "").lower()
    if is_ride(key):
        return "ride"
    return next((kind for word, kind in _KINDS if word in key), "other")


def _level(step: Mapping[str, Any]) -> tuple[str, float] | None:
    """How hard a step's target asks for, as (kind, value): higher is harder."""
    key = ((step.get("targetType") or {}).get("workoutTargetTypeKey") or "").lower()
    one, two = step.get("targetValueOne"), step.get("targetValueTwo")
    if key == "pace.zone" and one and two:
        return "pace", (float(one) + float(two)) / 2
    if key == "power.zone" and one and two:
        return "power", (float(one) + float(two)) / 2
    if key == "heart.rate.zone" and one and two:
        return "hr", (float(one) + float(two)) / 2
    if key == "heart.rate.zone" and step.get("zoneNumber"):
        return "zone", float(step["zoneNumber"])
    return None


def workout_effort(workout: Mapping[str, Any] | None) -> str | None:
    """threshold or intervals for a hard run or ride, from its steps; None when it isn't one.

    Work is what sits inside a repeat, or a body step clearly harder than the
    gentlest one. Enough of it makes the session hard; then the reps decide
    the kind: short reps with long recoveries are intervals, the rest threshold.
    """
    if not workout:
        return None
    sport = ((workout.get("sportType") or {}).get("sportTypeKey") or "running").lower()
    kind_of_sport = "run" if category(sport) == "run" else "ride" if is_ride(sport) else None
    if not kind_of_sport:
        return None
    mps = DEFAULT_MPS if kind_of_sport == "run" else RIDE_MPS
    flat: list[tuple[str, float, tuple[str, float] | None, bool]] = []

    def walk(steps: Sequence[Mapping[str, Any]], in_repeat: bool) -> None:
        for step in sorted(steps or [], key=lambda x: x.get("stepOrder") or 0):
            if step.get("type") == "RepeatGroupDTO" or step.get("numberOfIterations"):
                times = int(step.get("numberOfIterations") or step.get("endConditionValue") or 1)
                before = len(flat)
                walk(step.get("workoutSteps") or [], True)
                inner = flat[before:]
                for _ in range(max(0, times - 1)):
                    flat.extend(inner)
                continue
            kind = ((step.get("stepType") or {}).get("stepTypeKey") or "other").lower()
            cond = ((step.get("endCondition") or {}).get("conditionTypeKey") or "").lower()
            value = float(step.get("endConditionValue") or 0)
            level = _level(step)
            if cond == "time":
                seconds = value
            elif cond == "distance":
                speed = level[1] if level and level[0] == "pace" else mps
                seconds = value / speed if speed else 0.0
            else:
                seconds = 0.0
            flat.append((kind, seconds, level, in_repeat))

    for segment in workout.get("workoutSegments") or []:
        walk(segment.get("workoutSteps") or [], False)
    gentle = ("warmup", "cooldown", "recovery", "rest")
    body = [f for f in flat if f[0] not in gentle]
    if not body:
        return None
    # The gentlest target among the body steps, and among the warm-up and
    # cool-down, so one tempo block between them reads as work. A warm-up is
    # often slower than easy running, so beating it takes more.
    lowest: dict[str, float] = {}
    lowest_gentle: dict[str, float] = {}
    for kind, _, level, _ in flat:
        if level and level[0] in WORK_LEVEL_RATIO:
            into = lowest_gentle if kind in ("warmup", "cooldown") else lowest if kind not in gentle else None
            if into is not None:
                into[level[0]] = min(into.get(level[0], level[1]), level[1])

    def is_work(step: tuple[str, float, tuple[str, float] | None, bool]) -> bool:
        kind, _, level, in_repeat = step
        if kind in gentle:
            return False
        if level and level[0] == "zone" and level[1] <= 2:
            return False
        if in_repeat:
            # Reps without any target are a run-walk or drills, not a session.
            return level is not None
        if not level or level[0] not in WORK_LEVEL_RATIO:
            return False
        unit, value = level
        return value >= lowest[unit] * WORK_LEVEL_RATIO[unit] or (
            unit in lowest_gentle and value >= lowest_gentle[unit] * WARMUP_LEVEL_RATIO[unit]
        )

    work = [is_work(f) for f in flat]
    total = sum(f[1] for f in flat)
    work_s = sum(f[1] for f, w in zip(flat, work) if w)
    if work_s < EFFORT_MIN_WORK_S or not total or work_s / total < EFFORT_MIN_WORK_SHARE:
        return None

    # Reps: runs of work steps, each with the recovery that follows it up to
    # the next rep. A warm-up or cool-down isn't a recovery.
    reps: list[tuple[float, float, bool]] = []
    repeated = False
    i = 0
    while i < len(flat):
        if not work[i]:
            i += 1
            continue
        rep, j = 0.0, i
        while j < len(flat) and work[j]:
            rep += flat[j][1]
            repeated = repeated or flat[j][3]
            j += 1
        rest, k, known = 0.0, j, True
        while k < len(flat) and not work[k] and flat[k][0] not in ("warmup", "cooldown"):
            rest += flat[k][1]
            known = known and flat[k][1] > 0
            k += 1
        reps.append((rep, rest, known))
        i = j
    if not repeated or len(reps) < 2:
        return "threshold"
    rep_s = sorted(r for r, _, _ in reps)[len(reps) // 2]
    ratios = sorted(rest / rep for rep, rest, known in reps if rep and known and rest > 0)
    ratio = ratios[len(ratios) // 2] if ratios else None
    if rep_s <= SHORT_REP_S and (ratio is None or ratio >= SHORT_REP_REST_RATIO):
        return "intervals"
    if rep_s <= INTERVAL_REP_S[kind_of_sport] and (ratio is None or ratio >= INTERVAL_REST_RATIO):
        return "intervals"
    return "threshold"


def effort_from_name(name: str | None) -> str | None:
    """What a session's name says about its effort: intervals, threshold, reps, gentle, or nothing."""
    n = name or ""
    if GENTLE_NAME_RE.search(n) and not (VO2_NAME_RE.search(n) or THRESHOLD_NAME_RE.search(n)):
        return "gentle"
    if VO2_NAME_RE.search(n) or SPRINT_NAME_RE.search(n):
        return "intervals"
    if THRESHOLD_NAME_RE.search(n):
        return "threshold"
    if INTERVALS_NAME_RE.search(n):
        return "intervals"
    if REPS_NAME_RE.search(n):
        return "reps"
    return None


def session_type(name: str | None, sport_key: str | None, effort: str | None = None) -> str:
    """What a session is, for its colour: by effort for runs and rides, the sport otherwise.

    easy, long, threshold, intervals or race for a run; the same for a ride,
    with ride for an easy one; strength, swim or other for the rest. The name
    says race and long, and the kind of hard session when it names one; the
    steps (effort, from workout_effort) say it otherwise.
    """
    kind = activity_kind(sport_key or "running")
    if kind in ("strength", "swim"):
        return kind
    ride = kind == "ride"
    # Yoga, cardio, a hike: the card names these by their sport.
    if kind != "run" and not ride:
        return "other"
    base = "ride" if ride else "easy"
    n = name or ""
    if RACE_RE.search(n) and not NOT_RACE_RE.search(n):
        return "race"
    if re.search(r"\blong\b", n, re.IGNORECASE):
        return "long"
    named = effort_from_name(n)
    if named in ("intervals", "threshold"):
        return named
    if named == "gentle":
        return base
    if effort:
        return effort
    return "intervals" if named == "reps" else base


def main_target(steps: Sequence[Mapping[str, Any]] | None) -> str | None:
    """The target a session is about: the work reps', else the first step that has one."""
    def in_repeats(items: Sequence[Mapping[str, Any]]) -> str | None:
        for s in items or []:
            if s.get("kind") == "repeat":
                for inner in s.get("steps") or []:
                    if inner.get("kind") in ("interval", "other") and inner.get("target"):
                        return str(inner["target"])
                hit = in_repeats(s.get("steps") or [])
                if hit:
                    return hit
        return None

    hit = in_repeats(steps or [])
    if hit:
        return hit
    for s in steps or []:
        if s.get("kind") not in ("warmup", "cooldown", "recovery", "rest", "repeat") and s.get("target"):
            return str(s["target"])
    for s in steps or []:
        if s.get("target"):
            return str(s["target"])
    return None


def weekly_run_km(activities: Iterable[Mapping[str, Any]], monday: date, weeks: int) -> list[dict[str, Any]]:
    """Kilometres run in each of the `weeks` weeks before `monday`, oldest first."""
    first = monday - timedelta(weeks=weeks)
    totals = [0.0] * weeks
    counts = [0] * weeks
    for a in activities:
        day = _day(a.get("startTimeLocal"))
        if not day or not first <= day < monday:
            continue
        if category((a.get("activityType") or {}).get("typeKey")) != "run":
            continue
        i = (day - first).days // 7
        totals[i] += float(a.get("distance") or 0) / 1000
        counts[i] += 1
    return [
        {"starts": (first + timedelta(weeks=i)).isoformat(), "run_km": round(totals[i], 1), "runs": counts[i]}
        for i in range(weeks)
    ]


def _block_reader() -> Callable[[Mapping[str, Any]], str | None]:
    """Each week's plan code in turn; a week with none (a rest week) stays in the block before it."""
    last: list[str | None] = [None]

    def read(week: Mapping[str, Any]) -> str | None:
        last[0] = week.get("block") or last[0]
        return last[0]
    return read


def _name_blocks(weeks: Mapping[int, dict[str, Any]], items: Iterable[Mapping[str, Any]]) -> None:
    """Which block each week is in, when the calendar holds more than one: the plan code most of its
    sessions carry, the earlier block's in the week one hands over to the next."""
    blocks = plans_in(items)
    if len(blocks) < 2:
        return
    order = sorted(blocks, key=lambda c: min(str(i.get("date")) for i in blocks[c]))
    held: dict[str, list[str]] = defaultdict(list)
    for code in order:
        for item in blocks[code]:
            held[monday_of(_day(item["date"])).isoformat()].append(code)
    for week in weeks.values():
        codes = held.get(week["starts"])
        if codes:
            week["block"] = max(dict.fromkeys(codes), key=codes.count)


def phase_spans(weeks: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]] | None:
    """Phases as the chart bands them: each phase with the first and last week it covers.

    A week's phase is the one most of its sessions carry; weeks without one
    take the phase of the week before, so a rest week stays in its phase.
    A week whose workouts weren't read this time ("unread") isn't known, so
    it is left out rather than carried on: Build ran to race day over a
    Peak and Taper still to read (Oct 30).
    """
    # Two blocks on one calendar (summarise's "block"): each is banded on its own, so the next one never
    # opens in the phase the last one ended on, and may start again from Base (Dec 30).
    blocks = [list(g) for _, g in itertools.groupby(weeks, key=_block_reader())]
    if len(blocks) > 1:
        return [span for part in blocks for span in phase_spans([{**w, "block": None} for w in part]) or []] or None
    labels: list[str | None] = []
    unknown: list[bool] = []
    for week in weeks:
        counts: dict[str, int] = defaultdict(int)
        for s in week.get("sessions") or []:
            if s.get("phase"):
                counts[str(s["phase"])] += 1
        labels.append(max(counts, key=lambda k: counts[k]) if counts else None)
        unknown.append(not counts and bool(week.get("unread")))
    if not any(labels):
        return None
    # Plans don't go back a phase: a Base week after Peak is a workout reused
    # from the base weeks, still carrying the phase it was made for (Nov 1),
    # so that week is taken as not known.
    seen: list[str] = []
    for i, label in enumerate(labels):
        if label is None:
            continue
        if label in seen and seen[-1] != label:
            labels[i], unknown[i] = None, True
        elif not seen or seen[-1] != label:
            seen.append(label)
    for i in range(1, len(labels)):
        if not unknown[i]:
            labels[i] = labels[i] or labels[i - 1]
    for i in range(len(labels) - 2, -1, -1):
        if not unknown[i]:
            labels[i] = labels[i] or labels[i + 1]
    # A week not read between two of the same phase is in it: the cutback
    # week in a run of Endurance, whose sessions' names gave their distance
    # so none was read (Oct 30, Endurance drawn twice around a gap).
    for i in range(len(labels)):
        if labels[i] is None and unknown[i]:
            before = next((labels[j] for j in range(i - 1, -1, -1) if labels[j]), None)
            after = next((labels[j] for j in range(i + 1, len(labels)) if labels[j]), None)
            if before and before == after:
                labels[i] = before
    spans: list[dict[str, Any]] = []
    for week, label in zip(weeks, labels):
        if spans and spans[-1]["label"] == label:
            spans[-1]["to_week"] = week["week"]
        else:
            spans.append({"label": label, "from_week": week["week"], "to_week": week["week"]})
    return [sp for sp in spans if sp["label"]] or None


# --------------------------------------------------------------------------
# Reading back
# --------------------------------------------------------------------------


def months_between(start: date, end: date) -> list[tuple[int, int]]:
    months, cursor = [], start.replace(day=1)
    while cursor <= end:
        months.append((cursor.year, cursor.month))
        cursor = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
    return months


def calendar_items(payloads: Iterable[Any]) -> list[dict[str, Any]]:
    """Workout entries across several month payloads, each counted once."""
    seen: dict[Any, dict[str, Any]] = {}
    for payload in payloads:
        items = payload if isinstance(payload, list) else (payload or {}).get("calendarItems", [])
        for item in items or []:
            if (item.get("itemType") or "workout") != "workout":
                continue
            key = item.get("id") or (item.get("date"), item.get("workoutId"))
            seen.setdefault(key, item)
    return list(seen.values())


def plans_in(items: Iterable[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        code = label_of(item.get("title") or item.get("workoutName"))
        if code:
            grouped[code].append(dict(item))
    return {k: v for k, v in grouped.items() if len(v) >= MIN_PLAN_SESSIONS}


def pick(plans: Mapping[str, list[dict[str, Any]]], today: date) -> str | None:
    """The plan someone means when they say 'my plan': the one still running."""
    def key(code: str) -> tuple[int, str]:
        dates = sorted(i.get("date") or "" for i in plans[code])
        upcoming = [d for d in dates if d >= today.isoformat()]
        # Running plans first, soonest next session first; finished ones by recency.
        return (0, upcoming[0]) if upcoming else (1, "".join(chr(255 - ord(c)) for c in dates[-1]))
    return min(plans, key=key) if plans else None


CALENDAR_WEEKS_BACK = 3
# Far enough to reach race day in most blocks. Weeks with nothing scheduled
# aren't shown, so a coach who plans a week at a time gets a short card.
CALENDAR_WEEKS_AHEAD = 16


def around(items: Iterable[Mapping[str, Any]], today: date) -> list[dict[str, Any]]:
    """Scheduled workouts from three weeks back to the last one ahead, whole weeks."""
    start = monday_of(today) - timedelta(weeks=CALENDAR_WEEKS_BACK)
    end = monday_of(today) + timedelta(weeks=CALENDAR_WEEKS_AHEAD + 1)
    return [dict(i) for i in items if (d := _day(i.get("date"))) and start <= d < end]


def covers_week(sessions: Iterable[Mapping[str, Any]], today: date) -> bool:
    """Whether a plan is running this week: begun by Sunday, not over before Monday."""
    days = [d for i in sessions if (d := _day(i.get("date")))]
    monday = monday_of(today)
    return bool(days) and min(days) <= monday + timedelta(days=6) and max(days) >= monday


def plan_context(
    plans: Mapping[str, Sequence[Mapping[str, Any]]],
    window: Iterable[Mapping[str, Any]],
    today: date,
) -> dict[str, Any] | None:
    """The plan made here that the calendar around now belongs to, if any.

    One running this week comes first, with its week number; otherwise the
    soonest one starting later. Only plans with sessions on the calendar
    shown count, so a plan that finished, or one months off, names nothing.
    """
    shown = {label_of(i.get("title") or i.get("workoutName")) for i in window} - {None}
    candidates = {code: plans[code] for code in plans if code in shown}
    if not candidates:
        return None
    running = {code: s for code, s in candidates.items() if covers_week(s, today)}
    ahead = {code: s for code, s in candidates.items() if min(i["date"][:10] for i in s) > today.isoformat()}
    if running:
        code = pick(running, today)
    elif ahead:
        code = min(ahead, key=lambda c: min(i["date"][:10] for i in ahead[c]))
    else:
        return None
    def span(label: str) -> dict[str, Any]:
        days = sorted(d for i in plans[label] if (d := _day(i.get("date"))))
        first, last = days[0], days[-1]
        return {
            "label": label,
            "starts": first.isoformat(),
            "ends": last.isoformat(),
            "weeks_total": (monday_of(last) - monday_of(first)).days // 7 + 1,
        }

    context = span(code)
    if code in running:
        context["week"] = (monday_of(today) - monday_of(date.fromisoformat(context["starts"]))).days // 7 + 1
        # A block that starts once this one is over is named too, so a
        # one-week block ending on Sunday doesn't hide the one from Monday.
        following = {c: s for c, s in ahead.items() if c != code}
        if following:
            context["upcoming"] = span(min(following, key=lambda c: min(i["date"][:10] for i in following[c])))
    return drop_empty(context) | {"running": code in running}


LOG_WEEKS = 4
# A run shorter than this doesn't count for "fastest": a 1 km jog to the
# shop would otherwise win.
FASTEST_MIN_METRES = 3000
# A ride under this is a commute or a spin, not a fair "fastest".
FASTEST_MIN_RIDE_METRES = 15000


def summarise_log(activities: Iterable[Mapping[str, Any]], today: date, weeks: int = LOG_WEEKS) -> dict[str, Any]:
    """What was done over the last few weeks, for someone with nothing scheduled.

    Every week is listed, empty ones too, so a gap shows as a gap rather than
    the trend skipping over it. The same shape the plan view already draws
    weeks from, marked as a log.

    Runs and rides are totalled apart, each with its own longest and fastest,
    so a cyclist sees kilometres ridden rather than a row of zeros for running,
    and someone who does both sees both. "primary" is whichever took more of
    the time; the top-level longest and fastest are its.
    """
    monday = monday_of(today)
    first = monday - timedelta(weeks=weeks - 1)
    rows = []
    for a in activities:
        day = _day(a.get("startTimeLocal"))
        if not day or not first <= day <= today:
            continue
        key = (a.get("activityType") or {}).get("typeKey")
        sport = "ride" if is_ride(key) else category(key)
        metres = float(a.get("distance") or 0)
        seconds = float(a.get("duration") or 0)
        # Pace from moving time, as Garmin shows it; a stop at a crossing
        # shouldn't slow an easy run down on paper.
        moving = float(a.get("movingDuration") or 0) or seconds
        rows.append(drop_empty({
            "date": day.isoformat(),
            "day": day.strftime("%a"),
            "name": a.get("activityName") or "Activity",
            "sport": sport,
            "kind": activity_kind(key),
            "type": sport,
            "status": "logged",
            "actual_km": round(metres / 1000, 2) if metres else None,
            "actual": duration(seconds) if seconds else None,
            "pace": pace_per_km(metres, moving) if sport == "run" else None,
            "speed": f"{metres / moving * 3.6:.1f} km/h" if sport == "ride" and metres and moving else None,
            "activity_id": a.get("activityId"),
            "secs": round(moving) or None,
            "_metres": metres,
            "_seconds": moving,
        }))
    rows.sort(key=lambda r: (r["date"], str(r.get("activity_id"))))

    def km(rs: list[dict[str, Any]]) -> float:
        return round(sum(r["_metres"] for r in rs) / 1000, 1)

    out_weeks = []
    for n in range(weeks):
        start = first + timedelta(weeks=n)
        end = start + timedelta(days=7)
        here = [r for r in rows if start.isoformat() <= r["date"] < end.isoformat()]
        runs = [r for r in here if r["sport"] == "run"]
        rides = [r for r in here if r["sport"] == "ride"]
        out_weeks.append({
            "week": n + 1,
            "starts": start.isoformat(),
            "current": start == monday,
            "run_km": km(runs),
            "runs": len(runs),
            "ride_km": km(rides),
            "rides": len(rides),
            "sessions": [{k: v for k, v in r.items() if not k.startswith("_")} for r in here],
        })

    runs = [r for r in rows if r["sport"] == "run" and r["_metres"] > 0]
    rides = [r for r in rows if r["sport"] == "ride" and r["_metres"] > 0]
    run_secs, ride_secs = sum(r["_seconds"] for r in runs), sum(r["_seconds"] for r in rides)
    primary = "ride" if ride_secs > run_secs else "run"
    # Both sports done: the card shows both, side by side, by time.
    mixed = bool(runs) and bool(rides)
    lead = rides if primary == "ride" else runs
    longest = max(lead, key=lambda r: r["_metres"], default=None)
    if primary == "ride":
        timed = [r for r in rides if r["_metres"] >= FASTEST_MIN_RIDE_METRES and r["_seconds"] > 0]
    else:
        timed = [r for r in runs if r["_metres"] >= FASTEST_MIN_METRES and r["_seconds"] > 0]
    fastest = min(timed, key=lambda r: r["_seconds"] / r["_metres"], default=None)
    clean = lambda r: {k: v for k, v in r.items() if not k.startswith("_")} if r else None
    return drop_empty({
        "source": "log",
        "starts": first.isoformat(),
        "ends": today.isoformat(),
        "primary": primary,
        "mixed": mixed or None,
        "hours_a_week": round((run_secs + ride_secs) / 3600 / weeks, 1) if mixed else None,
        "weeks": out_weeks,
        "run_km": km(runs),
        "runs": len(runs),
        "ride_km": km(rides),
        "rides": len(rides),
        "average_week_km": round(km(lead) / weeks, 1),
        "longest": clean(longest),
        "fastest": clean(fastest),
        "note": (
            "Nothing is scheduled on the Garmin calendar, so this is what was done "
            f"over the last {weeks} weeks, "
            f"{'riding and running alike' if mixed else 'led by riding' if primary == 'ride' else 'led by running'}. "
            "create_plan builds a plan from here; ask the user's goal and the date "
            "of their race or event first."
        ),
    })


def _keeps_distance(sport: str) -> bool:
    """A run, ride, swim, walk or hike has a distance of its own. A gym hour does not."""
    if not sport or "run" in sport or is_ride(sport):
        return True
    return any(word in sport for word in ("swim", "walk", "hike"))


def planned_metres(workout: Mapping[str, Any]) -> float:
    """How far a workout is meant to be: Garmin's own figure, else its steps
    added up, a ride's timed steps at riding speed rather than running.

    A strength session or a class adds nothing, even when Garmin has filled in
    a distance. That figure is a running pace times the minutes, and it was
    landing in the weekly running total (Dec 7). A swim, walk or hike keeps
    the distance its steps name, and never a running pace for a timed step.
    """
    sport = ((workout.get("sportType") or {}).get("sportTypeKey") or "").lower()
    if not _keeps_distance(sport):
        return 0.0
    given = float(workout.get("estimatedDistanceInMeters") or 0)
    if given > 0:
        return given
    if is_ride(sport):
        return planned_distance_m(dict(workout), RIDE_MPS)
    if not sport or "run" in sport:
        return planned_distance_m(dict(workout))
    return planned_distance_m(dict(workout), keep_distance=True)


# --------------------------------------------------------------------------
# What the card draws, worked out once
# --------------------------------------------------------------------------

# The card and the model's written answer read the same numbers, so anything
# the card shows is worked out here, not in the card (Oct 31: the card added
# up "49.7 of 64.2" itself, and Claude repeated it, with a week landing at 68).
_TUNE_RE = re.compile(r"tune|parkrun|time trial|\btt\b|test", re.IGNORECASE)
_KEY_RE = re.compile(r"half|marathon|\b10 ?k|\b5 ?k|race|check|ultra", re.IGNORECASE)
# A week this far below both its neighbours is a planned cutback.
CUTBACK_SHARE = 0.85
_STATES = {"done": "done", "missed": "missed", "skipped": "skipped", "today": "today", "ahead": "ahead"}


def _race_tier(name: str) -> str:
    return "tune" if _TUNE_RE.search(name or "") else "key" if _KEY_RE.search(name or "") else "other"


def races(result: Mapping[str, Any], milestones: Sequence[Mapping[str, Any]] | None,
          events: Sequence[Mapping[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The plan's races, by date, each with its week, day and tier.

    From the plan's milestones (the last is the goal unless one says
    otherwise), the events on the Garmin calendar (a primary event is the
    goal when no milestone is), and race sessions on the calendar that
    neither names, which is all a coach's plan has. Within a day of each
    other they're the same race, named by the plan.
    """
    weeks = [w for w in result.get("weeks") or [] if w.get("starts")]

    # Counted from the first week shown, so a race in a week with no
    # sessions (race week after a rest, say) still has its week.
    first = weeks[0] if weeks else None

    def place(day: str) -> tuple[int | None, int | None]:
        if first is None:
            return None, None
        when = date.fromisoformat(day)
        n = (monday_of(when) - date.fromisoformat(first["starts"])).days // 7 + int(first.get("week") or 1)
        return n, when.weekday()

    sessions = [s for w in weeks for s in w.get("sessions") or []]
    out: list[dict[str, Any]] = []
    dated = [m for m in milestones or [] if m.get("date")]
    # A wedding or a holiday is a date the plan is for, never the goal race.
    goal_day = max((m["date"] for m in dated if not is_event(m)), default=None)
    has_goal = any(m.get("tier") == "goal" for m in dated)
    for m in dated:
        week, day = place(m["date"])
        if is_event(m):
            out.append(drop_empty({"name": m.get("label"), "date": m["date"], "week": week, "day": day,
                                   "tier": EVENT_TIER}))
            continue
        near = next((s for s in sessions if s.get("type") == "race"
                     and abs((date.fromisoformat(s["date"]) - date.fromisoformat(m["date"])).days) <= 1), None)
        tier = m.get("tier") or ("goal" if not has_goal and m["date"] == goal_day else _race_tier(m.get("label", "")))
        out.append(drop_empty({
            "name": m.get("label"), "date": m["date"], "week": week, "day": day, "tier": tier,
            "target": m.get("target"),
            "distance_km": km_from_name(m.get("label")) or (near or {}).get("planned_km"),
        }))
    def near_one(day: str) -> dict[str, Any] | None:
        when = date.fromisoformat(day)
        return next((r for r in out if abs((date.fromisoformat(r["date"]) - when).days) <= 1), None)

    goal_taken = any(r.get("tier") == "goal" for r in out)
    for e in events or []:
        same = near_one(e["date"])
        if same is not None:
            if e.get("distance_km") and not same.get("distance_km"):
                same["distance_km"] = e["distance_km"]
            same["on_garmin"] = True
            continue
        week, day = place(e["date"])
        tier = "goal" if e.get("primary") and not goal_taken else _race_tier(e.get("name", ""))
        goal_taken = goal_taken or tier == "goal"
        out.append(drop_empty({"name": e.get("name"), "date": e["date"], "week": week, "day": day, "tier": tier,
                               "distance_km": e.get("distance_km"), "on_garmin": True}))
    named = {r["date"] for r in out}
    for s in sessions:
        if s.get("type") != "race" or any(abs((date.fromisoformat(s["date"]) - date.fromisoformat(d)).days) <= 1
                                           for d in named):
            continue
        week, day = place(s["date"])
        out.append(drop_empty({"name": s.get("name"), "date": s["date"], "week": week, "day": day,
                               "tier": _race_tier(s.get("name", "")),
                               "distance_km": km_from_name(s.get("name")) or s.get("planned_km")}))
    return sorted(out, key=lambda r: r["date"])


def shown_km(km: float) -> int | float:
    """A week's distance as kilometres the app will convert.

    A kilometre week is a whole number. A miles week keeps the tenth: the app
    converts that tenth once, so 11.4 km is 7.1 mi. Rounding to a whole
    kilometre first made the same run 11 km, which is 6.8 mi (BAR-132).
    """
    value = float(km or 0)
    if units.miles():
        tenth = round(value, 1)
        return int(tenth) if tenth == int(tenth) else tenth
    return int(round(value))


def this_week(result: Mapping[str, Any]) -> dict[str, Any] | None:
    """This week's done, extra, to go and projected, in the plan's measure.

    Done is everything done in the plan's sport, unplanned runs included and
    said apart as extra; to go is what's still planned, optional sessions
    aside; projected is the two together. A kilometre week is whole kilometres,
    and projected is the sum of those two, so the card adds up. A miles week
    keeps each tenth (shown_km) and projects their sum, so the app's conversion
    rounds once.
    """
    week = next((w for w in result.get("weeks") or [] if w.get("current")), None)
    if week is None:
        return None
    measure = result.get("measure")
    sport = "ride" if measure == "ride_km" else "run"
    ahead = [s for s in week.get("sessions") or [] if s.get("status") in ("today", "ahead") and not s.get("optional")]
    extras = week.get("extra") or []
    if measure == "time":
        unit = "min"
        extra = sum(x.get("actual_min") or 0 for x in extras)
        done = (week.get("done_min") or 0) + extra
        to_go = sum(s.get("planned_min") or 0 for s in ahead)
        planned = week.get("planned_min") or 0
        done_s, extra_s, to_go_s, planned_s = round(done), round(extra), round(to_go), round(planned)
        projected = done_s + to_go_s
    else:
        unit = "km"
        extra = sum(x.get("actual_km") or 0 for x in extras if x.get("kind", x.get("sport")) == sport)
        done = week.get("ride_km" if sport == "ride" else "run_km") or 0
        to_go = sum(s.get("planned_km") or 0 for s in ahead if s.get("sport") == sport)
        planned = week.get("planned_km") or 0
        done_s, extra_s = shown_km(done), shown_km(extra)
        to_go_s, planned_s = shown_km(to_go), shown_km(planned)
        # Miles: the sum of the tenths, cleaned once. Kilometres: the sum of the
        # whole numbers, which is what the card adds up to.
        projected = shown_km(float(done_s) + float(to_go_s)) if units.miles() else done_s + to_go_s
    return drop_empty({
        "week": week.get("week"), "unit": unit,
        "done": done_s, "extra": extra_s or None, "to_go": to_go_s,
        "projected": projected, "planned": planned_s,
        "still_adding_up": bool(week.get("unread")) or None,
    })


def card_extras(result: dict[str, Any], milestones: Sequence[Mapping[str, Any]] | None = None,
                events: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """Add what the card draws to a plan answer: each session's state, cutback
    weeks, phases' short names, this week's numbers and the races."""
    weeks = result.get("weeks") or []
    for i, week in enumerate(weeks):
        for s in week.get("sessions") or []:
            status = s.get("status") or ""
            if status == "done, moved":
                s["state"] = "early" if (s.get("done_on") or "") < (s.get("date") or "") else "moved"
            else:
                s["state"] = _STATES.get(status, status or None)
        for x in week.get("extra") or []:
            x["state"] = "extra"
        if 0 < i < len(weeks) - 1:
            here, before, after = (w.get("planned_km") or w.get("planned_min") or 0 for w in (week, weeks[i - 1], weeks[i + 1]))
            if here and before and after and here < CUTBACK_SHARE * min(before, after):
                # A lap-button run makes this week's mileage a lower bound, so the
                # dip may be the missing hills rather than a planned cutback.
                if not any(w.get("distance_incomplete") for w in (week, weeks[i - 1], weeks[i + 1])):
                    week["cutback"] = True
    # A phase's short name for a band too narrow for the whole: its initial,
    # or its first two letters when another phase shares it (Base, Build).
    labels = [str(p.get("label") or "") for p in result.get("phases") or []]
    initials = [label[:1].upper() for label in labels]
    for phase, label, initial in zip(result.get("phases") or [], labels, initials):
        clash = len({l for l, i in zip(labels, initials) if i == initial}) > 1
        phase.setdefault("short", label[:2].capitalize() if clash else initial)
    summary = this_week(result)
    if summary:
        result["this_week"] = summary
    found = races(result, milestones, events)
    if found:
        result["races"] = found
    return result


def summarise_calendar(
    items: Sequence[Mapping[str, Any]],
    activities: Sequence[Mapping[str, Any]],
    today: date,
    *,
    planned_seconds: Mapping[Any, float] | None = None,
    planned_metres: Mapping[Any, float] | None = None,
    weekly_km: bool = False,
    shapes: Mapping[Any, Sequence[Mapping[str, Any]]] | None = None,
    phases: Mapping[Any, str] | None = None,
    efforts: Mapping[Any, str | None] | None = None,
    matching: Mapping[str, Any] | None = None,
    open_workouts: Iterable[Any] | None = None,
) -> dict[str, Any]:
    """The calendar read as a plan: what was scheduled around now, against what was run.

    The same shape as summarise, marked as coming from the calendar, so the
    same view draws it. There is no code and no goal; weeks are dated rather
    than numbered, because week 1 would only mean the first week shown.
    """
    result = summarise("", items, activities, today, planned_seconds=planned_seconds,
                       planned_metres=planned_metres, weekly_km=weekly_km, shapes=shapes, phases=phases,
                       efforts=efforts, through=today, matching=matching, open_workouts=open_workouts)
    result.pop("label", None)
    # Phases stay: weeks of a plan made here band by its phases, any other
    # week is left blank.
    for key in ("current_week", "weeks_total", "finished"):
        result.pop(key, None)
    result["source"] = "calendar"
    result["note"] = (
        "These are the workouts scheduled on the Garmin calendar, from "
        f"{CALENDAR_WEEKS_BACK} weeks back to up to {CALENDAR_WEEKS_AHEAD} ahead, whoever "
        "put them there. The same ids move or retune them."
    )
    return result


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


# One sport this much of a plan's runs, rides and swims, and the plan is that
# sport's: a runner's odd spin doesn't turn the bars into hours.
FOCUS_SHARE = 0.8


def plan_focus(items: Iterable[Mapping[str, Any]]) -> str:
    """What a plan's weekly bars measure: "run" or "ride" km for a plan that
    is mostly one of them, "time" for a triathlon (or a swim plan), where
    kilometres of each don't add up to anything."""
    counts: dict[str, int] = defaultdict(int)
    seen = 0
    for i in items:
        seen += 1
        sport = activity_kind(i.get("sportTypeKey") or "running")
        if sport in ("run", "ride", "swim"):
            counts[sport] += 1
    total = sum(counts.values())
    if not total:
        # Dec 6: a plan of gym days and classes has no kilometres at all; its weeks are drawn in
        # time, not as six bars reading 0. Nothing scheduled is still a running card.
        return "time" if seen else "run"
    top = max(counts, key=lambda k: counts[k])
    return top if top != "swim" and counts[top] >= FOCUS_SHARE * total else "time"


def _add_distance(week: dict[str, Any], actual: Sequence[Actual], extra: Sequence[Mapping[str, Any]],
                  focus: str = "run") -> None:
    """Planned km against km done for one week, and the runs nobody planned.

    A ride plan counts its rides; a triathlon its training time, planned
    against done, in minutes.
    """
    start = date.fromisoformat(week["starts"])
    end = start + timedelta(days=7)
    planned = sum(s.get("planned_km") or 0 for s in week["sessions"]
                  if s.get("sport") == ("ride" if focus == "ride" else "run") and not s.get("optional"))
    run = sum(a.metres for a in actual if a.sport == "run" and start <= a.day < end)
    week["planned_km"] = round(planned, 1) if planned else None
    week["run_km"] = round(run / 1000, 1)
    # A lap-button run (hill repeats with no distance) is missing from planned_km.
    # The number stays, as a lower bound; the flag says it is not the full week.
    if any(s.get("distance_incomplete") and not s.get("optional") and s.get("sport") == "run"
           for s in week["sessions"]):
        week["distance_incomplete"] = True
        week["distance_note"] = (
            "planned_km leaves out a run that ends on the lap button, so it is not the full week "
            "and is a poor figure for a week-to-week mileage comparison."
        )
    if focus == "ride":
        week["ride_km"] = round(sum(a.metres for a in actual if a.kind == "ride" and start <= a.day < end) / 1000, 1)
    if focus == "time":
        minutes = sum(s.get("planned_min") or 0 for s in week["sessions"] if not s.get("optional"))
        week["planned_min"] = round(minutes) or None
        week["done_min"] = round(sum(s.get("_done_seconds") or 0 for s in week["sessions"]) / 60)
    week["extra"] = [
        drop_empty({
            "date": row["date"],
            "day": date.fromisoformat(row["date"]).strftime("%a"),
            "name": row["name"],
            "sport": row.get("sport"),
            "kind": row.get("kind"),
            "actual_km": row.get("actual_km"),
            "actual": duration(row.get("actual_seconds")),
            "actual_min": round(row["actual_seconds"] / 60) if row.get("actual_seconds") else None,
            "activity_id": row.get("activity_id"),
            "matched": row.get("reason"),
            "question": row.get("question"),
        })
        for row in extra
        if start <= date.fromisoformat(row["date"]) < end
    ] or None
    for key in ("planned_km", "extra", "planned_min"):
        if key in week and week[key] is None:
            del week[key]


HARD_TYPES = ("threshold", "intervals", "sub", "race")
# The most a partial's rest may add to one session (Nov 26).
FOLLOWUP_MAX_SHARE = 0.10


def _match_fields(hit: Mapping[str, Any] | None, schedule_id: str, fixed: set[str],
                  followups: Mapping[str, Any], item: Mapping[str, Any]) -> dict[str, Any]:
    """match_v2's account of a session: how it was matched, how much was done, and what's been said about it."""
    out: dict[str, Any] = {}
    if schedule_id in fixed:
        out["fixed_day"] = True
    if item.get("offWatch"):
        out["off_watch"] = True
    if hit:
        out["completion"] = hit.get("completion")
        out["match"] = drop_empty({
            "reason": hit.get("reason"),
            "ratio": hit.get("ratio"),
            "moved_days": hit.get("moved_days") or None,
            "candidates": hit.get("candidates") if (hit.get("candidates") or 1) > 1 else None,
            "planned_km": hit.get("planned_km"),
            "actual_km": hit.get("actual_km"),
            "activity_id": hit.get("activity_id"),
            # Saved as several recordings, added up (Dec 24): each one, and the km that can make it Over.
            "runs": hit.get("runs"),
            "over_km": hit.get("over_km"),
        })
    said = followups.get(schedule_id)
    if said:
        out["followup"] = said.get("choice") if isinstance(said, Mapping) else str(said)
        if isinstance(said, Mapping) and said.get("onto"):
            # Where the rest went, and how much (Nov 27): the receiving session says so too.
            out["followup_onto"] = str(said["onto"])
            if said.get("add_km"):
                out["followup_km"] = said["add_km"]
    return out


def offer_followups(sessions: list[dict[str, Any]], today: date) -> None:
    """After a partial, where the rest could go: a later easy or long run that week.

    Never more than a tenth onto any one session, never onto a hard session or
    the day after one; nothing offered when no session fits.
    """
    hard_days = {s["date"] for s in sessions if s.get("type") in HARD_TYPES}
    for s in sessions:
        if s.get("completion") != "partial" or s.get("followup"):
            continue
        done_km, planned = (s.get("match") or {}).get("actual_km"), (s.get("match") or {}).get("planned_km")
        if not done_km or not planned or planned <= done_km:
            continue
        rest = planned - done_km
        later = [t for t in sessions if t["date"] > s["date"] and t["date"] >= today.isoformat()
                 and t.get("status") in ("ahead", "today") and t.get("sport") == s.get("sport")
                 and t.get("type") not in HARD_TYPES and t.get("planned_km")
                 and (date.fromisoformat(t["date"]) - timedelta(days=1)).isoformat() not in hard_days
                 and not t.get("fixed_day")]
        if not later:
            continue
        target = max(later, key=lambda t: (t.get("type") == "long", t["planned_km"]))
        add = min(rest, target["planned_km"] * FOLLOWUP_MAX_SHARE)
        add = int(add * 2) / 2  # to the half km below
        if add >= 0.5:
            s["followup_offer"] = {"schedule_id": target.get("schedule_id"), "workout_id": target.get("workout_id"),
                                   "name": target.get("name"), "date": target["date"], "add_km": add,
                                   "rest_km": round(rest, 1)}


def summarise(
    code: str,
    items: Sequence[Mapping[str, Any]],
    activities: Sequence[Mapping[str, Any]],
    today: date,
    *,
    goal: str | None = None,
    planned_seconds: Mapping[Any, float] | None = None,
    planned_metres: Mapping[Any, float] | None = None,
    weekly_km: bool = False,
    shapes: Mapping[Any, Sequence[Mapping[str, Any]]] | None = None,
    phases: Mapping[Any, str] | None = None,
    efforts: Mapping[Any, str | None] | None = None,
    through: date | None = None,
    matching: Mapping[str, Any] | None = None,
    open_workouts: Iterable[Any] | None = None,
) -> dict[str, Any]:
    """The plan week by week, each session marked done, missed, today or ahead.

    With matching (match_v2's state for this person: their choices, fixed-day
    sessions, partial follow-ups), runs are matched day first and each done
    session says how it was matched and how much of it was done.

    With weekly_km, each week also carries the distance planned against the
    distance run, counting every run that week, and the runs that weren't on
    the plan. With through, every week up to the one holding that day is
    there, run or not, so a calendar whose last session has passed still
    shows this week.
    """
    planned_seconds = planned_seconds or {}
    planned_metres = planned_metres or {}
    open_ids = set(open_workouts or ())
    shapes = shapes or {}
    phases = phases or {}
    efforts = efforts or {}
    by_activity = {a.get("activityId"): a for a in activities if a.get("activityId") is not None}
    sessions = sorted(
        (i for i in items if _day(i.get("date"))), key=lambda i: (i.get("date"), str(i.get("id")))
    )
    if not sessions:
        raise PlanError(f"No sessions found for plan {code}.")
    first, last = _day(sessions[0]["date"]), _day(sessions[-1]["date"])

    def size(item: Mapping[str, Any], kept: str, read: Mapping[Any, float]) -> float | None:
        """A session's planned size: as it was planned for a day gone by (plan_history), else its workout's."""
        return item[kept] if item.get(kept) is not None else read.get(item.get("workoutId"))

    planned = [
        Planned(
            day=_day(i["date"]),
            name=str(i.get("id")),  # the schedule id, so each verdict maps back to its row
            sport=category(i.get("sportTypeKey") or "running"),
            seconds=float(size(i, "plannedSeconds", planned_seconds) or 0.0),
            metres=float(size(i, "plannedMetres", planned_metres) or 0.0),
            no_size=(i.get("workoutId") in planned_seconds
                     and not planned_seconds.get(i.get("workoutId"))
                     and not planned_metres.get(i.get("workoutId"))),
            workout_id=i.get("workoutId"),
            title=strip_tag(i.get("title") or i.get("workoutName") or ""),
            hard=((i.get("plannedEffort") or efforts.get(i.get("workoutId"))) in ("threshold", "intervals")
                  if i.get("plannedEffort") or i.get("workoutId") in efforts else None),
            fixed_day=bool(matching) and (
                is_fixed_day(i.get("title") or i.get("workoutName"))
                or str(i.get("id")) in set(map(str, (matching or {}).get("fixed") or ()))),
            race=session_type(strip_tag(i.get("title") or i.get("workoutName") or ""),
                              i.get("sportTypeKey") or "running",
                              i.get("plannedEffort") or efforts.get(i.get("workoutId"))) == "race",
        )
        for i in sessions
    ]
    actual = [
        Actual(
            day=_day(a.get("startTimeLocal")),
            name=a.get("activityName") or "Activity",
            sport=category((a.get("activityType") or {}).get("typeKey")),
            kind=activity_kind((a.get("activityType") or {}).get("typeKey")),
            seconds=float(a.get("duration") or 0),
            metres=float(a.get("distance") or 0),
            activity_id=a.get("activityId"),
            easy=looks_easy(a),
            start=times[0],
            end=times[1],
        )
        for a in activities
        for times in (_times(a),)
        if _day(a.get("startTimeLocal"))
        and (monday_of(first) if weekly_km else first - timedelta(days=1))
        <= _day(a.get("startTimeLocal")) <= max(last + timedelta(days=1), through or last)
    ]
    verdict = (match_v2(planned, actual, today, choices=matching.get("choices"), pinned=matching.get("pinned"))
               if matching else match(planned, actual, today))
    fixed_ids = {p.name for p in planned if p.fixed_day}
    followups = (matching or {}).get("followups") or {}
    done = {row["name"]: row for row in verdict.done}
    missed = {row["name"] for row in verdict.missed}
    # A session an open question is about isn't missed: a run that day may be it (match_v2).
    asked = {row["name"] for row in verdict.missed + verdict.upcoming if row.get("asked")}

    week_one = monday_of(first)
    weeks: dict[int, dict[str, Any]] = {}
    rows: list[dict[str, Any]] = []
    focus = plan_focus(sessions)
    for item in sessions:
        day = _day(item["date"])
        schedule_id = item.get("id")
        hit = done.get(str(schedule_id))
        if hit:
            status = "done" if hit["done_on"] == item["date"][:10] else "done, moved"
        elif str(schedule_id) in asked and day < today:
            status = "asked"
        elif str(schedule_id) in missed:
            status = "today" if day == today else "missed"
        else:
            status = "today" if day == today else "ahead"
        title = strip_tag(item.get("title") or item.get("workoutName") or "Workout")
        optional = is_optional(title)
        # An optional session not done is skipped, never missed.
        if optional and status == "missed":
            status = "skipped"
        number = (monday_of(day) - week_one).days // 7 + 1
        wid = item.get("workoutId")
        sport_key = item.get("sportTypeKey") or "running"
        shape = shapes.get(wid)
        effort = item.get("plannedEffort") or efforts.get(wid)
        metres, seconds = size(item, "plannedMetres", planned_metres), size(item, "plannedSeconds", planned_seconds)
        name = title
        done_activity = by_activity.get(hit.get("activity_id")) if hit else None
        moving = float((done_activity or {}).get("movingDuration") or (done_activity or {}).get("duration") or 0)
        row = drop_empty(
            {
                "date": day.isoformat(),
                "day": day.strftime("%a"),
                "name": name,
                "type": session_type(name, sport_key, effort),
                "sport": "ride" if is_ride(sport_key) else category(sport_key),
                "kind": activity_kind(sport_key),
                "phase": item.get("plannedPhase") or phases.get(wid),
                "shape": list(shape) if shape else None,
                "status": status,
                "optional": optional or None,
                "actual_pace": (
                    pace_per_km(float(done_activity.get("distance") or 0), moving)
                    if done_activity and category(sport_key) == "run" and moving else None
                ),
                "actual_bpm": (
                    round(float(done_activity["averageHR"]))
                    if done_activity and done_activity.get("averageHR") else None
                ),
                "done_on": hit["done_on"] if hit and hit["done_on"] != item["date"][:10] else None,
                "activity_id": hit.get("activity_id") if hit else None,
                "actual_km": hit.get("actual_km") if hit else None,
                "actual": duration(hit.get("actual_seconds")) if hit else None,
                "workout_id": item.get("workoutId"),
                "schedule_id": schedule_id,
                # Deleted from Garmin since its day: there's nothing left there to move or open.
                "off_calendar": True if item.get("history") else None,
                # Distance only means something for a run, or a ride in a
                # ride plan: a timed strength session converted at running
                # pace would add phantom km.
                "planned_km": (
                    round(metres / 1000, 1)
                    if weekly_km and metres
                    and (category(sport_key) == "run" or focus == "ride" and is_ride(sport_key))
                    else None
                ),
                # Hill repeats that end on the lap button: planned_km above is
                # only the steps that named a distance.
                "distance_incomplete": (
                    True if wid in open_ids and category(sport_key) == "run" else None
                ),
                # Every session's planned time, read from its workout: what
                # a triathlon is measured in, and a gym session's size.
                "planned_min": round(seconds / 60) if seconds else None,
                "_done_seconds": hit.get("actual_seconds") if focus == "time" and hit else None,
                **(_match_fields(hit, str(schedule_id), fixed_ids, followups, item) if matching else {}),
            }
        )
        rows.append(row)
        week = weeks.setdefault(
            number, {"week": number, "starts": monday_of(day).isoformat(), "sessions": []}
        )
        week["sessions"].append(row)
    # Every week from the first to the last, a week with nothing in it too
    # (a full rest week reads as one, not as a gap), and with through, every
    # week up to the one holding that day.
    monday = week_one
    while monday <= monday_of(max(last, through or last)):
        number = (monday - week_one).days // 7 + 1
        weeks.setdefault(number, {"week": number, "starts": monday.isoformat(), "sessions": []})
        monday += timedelta(weeks=1)
    weeks = dict(sorted(weeks.items()))
    _name_blocks(weeks, sessions)

    if matching:
        for week in weeks.values():
            offer_followups(week["sessions"], today)
    for week in weeks.values():
        statuses = [s["status"] for s in week["sessions"]]
        week["done"] = sum(s.startswith("done") for s in statuses)
        week["missed"] = statuses.count("missed")
        week["planned"] = len(statuses)
        week["current"] = week["starts"] == monday_of(today).isoformat()
        if weekly_km:
            _add_distance(week, actual, verdict.extra, focus)
        for s in week["sessions"]:
            s.pop("_done_seconds", None)

    past = [r for r in rows if r["status"] in ("done", "done, moved", "missed")]
    completed = sum(r["status"].startswith("done") for r in past)
    upcoming = [r for r in rows if r["status"] in ("today", "ahead")]
    week_of_today = (monday_of(today) - week_one).days // 7 + 1
    recent_missed = [
        r for r in rows
        if r["status"] == "missed" and _day(r["date"]) >= today - timedelta(days=7)
    ]

    ordered_weeks = [weeks[k] for k in sorted(weeks)]
    return drop_empty(
        {
            "label": code,
            "goal": goal,
            # What the weekly bars count, when it isn't run km.
            "measure": {"ride": "ride_km", "time": "time"}.get(focus) if weekly_km else None,
            "phases": phase_spans(ordered_weeks),
            "starts": first.isoformat(),
            "ends": last.isoformat(),
            "weeks_total": (monday_of(last) - week_one).days // 7 + 1,
            "current_week": week_of_today if first <= today <= last else None,
            "finished": today > last or None,
            "sessions_total": len(rows),
            "completed": completed,
            "missed": len(past) - completed,
            "remaining": len(upcoming),
            "completion_percent": round(completed / len(past) * 100) if past else None,
            "next_session": upcoming[0] if upcoming else None,
            "review": drop_empty(
                {
                    "missed_last_7_days": [
                        {"date": r["date"], "name": r["name"], "workout_id": r.get("workout_id"),
                         "schedule_id": r.get("schedule_id")}
                        for r in recent_missed
                    ] or None,
                    "if_done_elsewhere": (
                        "Garmin only knows what a watch or a synced app recorded. If "
                        "the user says they did a missed session anyway, take their "
                        "word for it and treat it as done; ask what they did only if "
                        "it matters for what comes next, and suggest recording it on "
                        "the watch next time so the plan keeps count."
                    ) if recent_missed else None,
                    "this_week_remaining": [
                        r["name"] for r in upcoming if monday_of(_day(r["date"])) == monday_of(today)
                    ] or None,
                }
            ) or None,
            "weeks": ordered_weeks,
            "how_to_adapt": (
                "To move a session: unschedule_workout with its schedule_id, then "
                "schedule_workout with its workout_id on the new date. For two or "
                "more, move_workouts does them all in one call. To change "
                "paces or structure: update_workout with its workout_id; the plan "
                "code in the name is kept. A session counts as done if it was run "
                "within a day either side of its date, or any day that week if started "
                "from its workout on the watch; strength counts any day of its own "
                "week, whatever its length. Check get_readiness before "
                "moving a hard session, and get_fitness before retuning paces."
            ),
        }
    )


# --------------------------------------------------------------------------
# Where someone is with their training, from what the plan card found, and
# the one next step worth offering them. Claude offers it in a line at the end
# of its answer; nothing more is fetched until the person asks or says yes.

# How far ahead a race on the calendar still counts as one to train for.
RACE_WEEKS_AHEAD = 26
# Runs (or rides) in the log's four weeks that make someone a regular: about
# one a week.
REGULAR_IN_LOG = 4


def _event_km(item: Mapping[str, Any]) -> float | None:
    """An event's distance in km: Garmin's distance (metres), its completion
    target, or the number in its name."""
    target = item.get("completionTarget") if isinstance(item.get("completionTarget"), Mapping) else {}
    metres = item.get("distance")
    if not metres and target.get("unitType") == "distance" and target.get("value"):
        unit = str(target.get("unit") or "meter").lower()
        factor = {"kilometer": 1000, "km": 1000, "mile": 1609.344, "mi": 1609.344}.get(unit, 1)
        metres = float(target["value"]) * factor
    try:
        km = round(float(metres) / 1000, 1) if metres else None
    except (TypeError, ValueError):
        km = None
    return km or km_from_name(item.get("title"))


def calendar_events(payloads: Iterable[Any], start: date, end: date) -> list[dict[str, Any]]:
    """The events on the Garmin calendar between two days, by date: races and
    other events people add in Garmin Connect, with the one they've made their
    primary event marked."""
    found: dict[Any, dict[str, Any]] = {}
    for payload in payloads:
        items = payload if isinstance(payload, list) else (payload or {}).get("calendarItems", [])
        for item in items or []:
            if not isinstance(item, Mapping):
                continue
            if item.get("itemType") not in ("event", "race") and not item.get("isRace"):
                continue
            day = _day(item.get("date"))
            if not day or not start <= day <= end:
                continue
            key = item.get("id") or (item.get("date"), item.get("title"))
            found.setdefault(key, drop_empty({
                "name": str(item.get("title") or "").strip()[:80] or "Your race",
                "date": day.isoformat(),
                "distance_km": _event_km(item),
                "primary": bool(item.get("primaryEvent")) or None,
            }))
    return sorted(found.values(), key=lambda e: e["date"])


def upcoming_events(payloads: Iterable[Any], today: date, weeks: int = RACE_WEEKS_AHEAD) -> list[dict[str, Any]]:
    """Races and other events on the Garmin calendar in the weeks ahead, soonest first."""
    return [
        {"name": e["name"], "date": e["date"], "weeks_away": (date.fromisoformat(e["date"]) - today).days // 7}
        for e in calendar_events(payloads, today, today + timedelta(weeks=weeks))
    ]


def _when(weeks_away: int) -> str:
    if weeks_away <= 0:
        return "this week"
    if weeks_away == 1:
        return "next week"
    return f"in {weeks_away} weeks"


# A first session to put on the watch when nothing is planned (Nov 13: 65% of
# new people read their data and leave; a whole block is a big first ask).
# Easy, at about their usual length, never more than 10% up on it.
SUGGEST_LEAST_MIN = 20
SUGGEST_MOST_MIN = 60


def suggest_tomorrow(answer: Any, today: date) -> dict[str, Any] | None:
    """An easy session for tomorrow from the last four weeks of a no-plan answer, or None.

    Rules, nothing more: run three days running, or a session yesterday half
    as long again as usual, and tomorrow is short; otherwise about the usual
    length. With almost nothing to go on, 20 minutes. Steps are create_workout's.
    """
    if not isinstance(answer, dict) or not isinstance(answer.get("weeks"), list):
        return None
    ride = answer.get("primary") == "ride"
    sport = "ride" if ride else "run"
    done = sorted(
        (str(x.get("date"))[:10], int(x.get("secs") or 0))
        for w in answer["weeks"] if isinstance(w, Mapping)
        for x in (w.get("sessions") or []) if isinstance(x, Mapping)
        and x.get("sport") == sport and x.get("secs") and str(x.get("date") or "")[:10] < today.isoformat()
    )
    lengths = sorted(secs for _, secs in done)
    days = {d for d, _ in done}
    usual = lengths[len(lengths) // 2] / 60 if lengths else 0
    yesterday = (today - timedelta(days=1)).isoformat()
    run_of_three = all((today - timedelta(days=n)).isoformat() in days for n in (1, 2, 3))
    big_yesterday = any(d == yesterday and secs / 60 > usual * 1.5 for d, secs in done)
    if len(done) < 2:
        minutes, why = SUGGEST_LEAST_MIN, "an easy start, with little recent training to go on"
    elif run_of_three or big_yesterday:
        minutes = max(SUGGEST_LEAST_MIN, usual * 0.6)
        why = "short and easy, after " + ("three days in a row" if run_of_three else "a bigger day yesterday")
    elif usual > SUGGEST_MOST_MIN:
        minutes, why = SUGGEST_MOST_MIN, f"easy, an hour, against your usual {round(usual)} minutes lately"
    else:
        minutes = usual
        why = f"easy, about your usual {round(usual)} minutes over the last four weeks"
    # Down to the nearest 5 minutes: never more than they've been doing.
    minutes = max(SUGGEST_LEAST_MIN, int(5 * (min(SUGGEST_MOST_MIN, minutes) // 5)))
    kind = "ride" if ride else "run"
    return {
        "name": f"Easy {kind} {minutes} min",
        "sport": "cycling" if ride else "running",
        "minutes": minutes,
        "why": why,
        "steps": [{"type": "interval", "duration_seconds": minutes * 60}],
    }


def situation(answer: Any, today: date, events: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any] | None:
    """What the person is up to, and one next step to offer, from a get_plan answer.

    A plan on the calendar is under way, about to start, or just finished.
    With nothing scheduled, a race ahead makes them about to start one;
    regular running (or riding) makes the question where their fitness is;
    little of either, getting going. None for an answer it can't read.
    """
    if not isinstance(answer, dict):
        return None
    race = dict(events[0]) if events else None
    ride = answer.get("primary") == "ride"
    sport = "riding" if ride else "running"

    def found(stage: str, offer: str, kind: str, **more: Any) -> dict[str, Any]:
        return drop_empty({"stage": stage, "race": race, "offer": offer, "offer_kind": kind, **more})

    if "error" in answer or answer.get("source") == "log":
        # Nothing planned: tomorrow's session first, a whole block second
        # (Nov 13). One yes puts something on the watch the same day.
        tomorrow = suggest_tomorrow(answer, today) if "error" not in answer else None
        if tomorrow:
            first = (f"Want me to put tomorrow's session on your watch: {tomorrow['name'].lower()} "
                     f"({tomorrow['why']})?")
            send = ("On yes, create_workout with suggested_tomorrow's name, sport and steps and date "
                    "'tomorrow', in one call.")
            if race:
                then = f"Then I can build a block for {race['name']}, {_when(race['weeks_away'])}."
                return found("race_ahead", f"{first} {then}", "tomorrow", suggested_tomorrow=tomorrow, how=send)
            regular = (answer.get("rides") if ride else answer.get("runs")) or 0
            then = ("Or I can build a whole plan for your next race or goal, with every session on your watch."
                    if regular >= REGULAR_IN_LOG else f"Or a gentle plan to build your {sport} up from here.")
            return found("just_training" if regular >= REGULAR_IN_LOG else "getting_going",
                         f"{first} {then}", "tomorrow", suggested_tomorrow=tomorrow, how=send)
        if race:
            return found(
                "race_ahead",
                f"{race['name']} is {_when(race['weeks_away'])}. Want me to build a block "
                f"for it from where your {sport} is now?", "plan",
            )
        regular = (answer.get("rides") if ride else answer.get("runs")) or 0
        if "error" not in answer and regular >= REGULAR_IN_LOG:
            # Someone training regularly with nothing planned is who a plan is
            # for: 9 of the first 61 people built one, and they stay the longest.
            return found(
                "just_training",
                f"Want me to build you a plan for your next race or goal, set from your recent "
                f"{sport} and with every session on your watch?", "plan",
            )
        return found("getting_going", f"Want a gentle plan to build your {sport} up from here?", "plan")

    weeks = answer.get("weeks")
    if not isinstance(weeks, list):
        return None
    dates = sorted(
        str(s.get("date"))[:10]
        for w in weeks if isinstance(w, Mapping)
        for s in (w.get("sessions") or []) if isinstance(s, Mapping) and s.get("date")
    )
    if not dates:
        return None
    now = today.isoformat()
    ahead = [d for d in dates if d >= now]
    if not ahead:
        return found(
            "block_done",
            "That block is done. Want to see where your fitness has landed, or plan what's next?", "plan_next",
        )
    if len(ahead) == len(dates) and ahead[0] > now:
        start = date.fromisoformat(ahead[0])
        return found(
            "starting",
            f"Your block starts {start.strftime('%A')} {start.day} {start.strftime('%b')}. "
            "Want a quick check of where your fitness is at before it begins?", "fitness_check",
        )
    if ahead[0] == now:
        return found("mid_block", "Want me to check today's session against how recovered you are?", "readiness_check")
    return found("mid_block", "Want me to check how you're recovering, or move anything around this week?",
                 "recovery_check")


# --------------------------------------------------------------------------
# One session, as the workout card draws it
# --------------------------------------------------------------------------

# Sessions the plan is built round, marked on the card as key.
KEY_SESSION_TYPES = ("race", "threshold", "intervals", "long", "sub")
# An easy run this short (a jog to the shops) says little about easy pace.
EASY_PACE_MIN_KM = 3.0


def _pace_seconds(text: Any) -> float | None:
    found = re.match(r"\s*(\d+):(\d{2})", str(text or ""))
    return int(found.group(1)) * 60 + int(found.group(2)) if found else None


def easy_speed(answer: Mapping[str, Any] | None) -> float | None:
    """The runner's own easy pace, in m/s, from the easy runs get_plan has as done.

    The middle of the most recent eight, so one hilly or chatty run doesn't
    move it. None with fewer than two to go on.
    """
    runs = []
    for week in (answer or {}).get("weeks") or []:
        for s in (week or {}).get("sessions") or []:
            pace = _pace_seconds(s.get("actual_pace"))
            if (s.get("status") == "done" and s.get("type") == "easy" and s.get("kind", "run") == "run"
                    and pace and float(s.get("actual_km") or 0) >= EASY_PACE_MIN_KM):
                runs.append((s.get("date") or "", pace))
    paces = sorted(p for _, p in sorted(runs)[-8:])
    if len(paces) < 2:
        return None
    middle = paces[len(paces) // 2] if len(paces) % 2 else (paces[len(paces) // 2 - 1] + paces[len(paces) // 2]) / 2
    return 1000.0 / middle


def session_totals(workout: Mapping[str, Any] | None, easy_mps: float | None = None) -> dict[str, Any] | None:
    """Total distance and time of a workout from its steps, recoveries included, and the reps' target.

    Steps set by distance count as written; steps set by time are converted at
    their pace target, else at easy_mps (the runner's easy pace), else the
    default. Time is the same the other way round. Both are estimates once a
    step has no target or ends on the lap button, and say so.
    """
    if not workout:
        return None
    sport = ((workout.get("sportType") or {}).get("sportTypeKey") or "running").lower()
    ride = is_ride(sport)
    if category(sport) != "run" and not ride:
        secs = float(workout.get("estimatedDurationInSecs") or 0)
        return drop_empty({"minutes": round(secs / 60) if secs else None, "estimated": True}) or None
    metres = seconds = 0.0
    estimated = False
    targets: list[Mapping[str, Any]] = []

    def walk(steps: Sequence[Mapping[str, Any]], in_repeat: bool) -> tuple[float, float]:
        nonlocal estimated
        m = t = 0.0
        for step in sorted(steps or [], key=lambda x: x.get("stepOrder") or 0):
            if step.get("type") == "RepeatGroupDTO" or step.get("numberOfIterations"):
                times = int(step.get("numberOfIterations") or step.get("endConditionValue") or 1)
                im, it = walk(step.get("workoutSteps") or [], True)
                m, t = m + im * times, t + it * times
                continue
            kind = ((step.get("stepType") or {}).get("stepTypeKey") or "other").lower()
            cond = ((step.get("endCondition") or {}).get("conditionTypeKey") or "").lower()
            value = float(step.get("endConditionValue") or 0)
            own = _speed(step)
            speed = RIDE_MPS if ride else (own or easy_mps or DEFAULT_MPS)
            if not own:
                estimated = True
            if cond == "distance":
                m, t = m + value, t + value / speed
            elif cond == "time":
                m, t = m + value * speed, t + value
            else:
                estimated = True
            if kind == "interval" and (in_repeat or own) and _target(step):
                targets.append(step)
        return m, t

    for segment in workout.get("workoutSegments") or []:
        sm, st = walk(segment.get("workoutSteps") or [], False)
        metres, seconds = metres + sm, seconds + st
    if not metres and not seconds:
        return None
    rep = None
    paced = [s for s in targets if ((s.get("targetType") or {}).get("workoutTargetTypeKey") or "").lower() == "pace.zone"]
    if paced:
        speeds = [float(v) for s in paced for v in (s.get("targetValueOne"), s.get("targetValueTwo")) if v]
        quick, slow = 1000.0 / max(speeds), 1000.0 / min(speeds)
        fast_c, slow_c = pace_bounds_clocks(quick, slow)
        rep = {"label": "Rep pace /mi" if units.miles() else "Rep pace /km",
               "value": f"{fast_c}–{slow_c}" if fast_c != slow_c else fast_c}
    elif targets:
        rep = {"label": "Rep target", "value": _target(targets[0])}
    return drop_empty({
        "km": round(metres / 1000, 1) if metres else None,
        "minutes": round(seconds / 60) if seconds else None,
        "rep": rep,
        "estimated": estimated,
    })


def _rank(s: Mapping[str, Any]) -> tuple[int, int]:
    """Which of a day's sessions leads: a key one, then a run or ride, then the rest; longer first."""
    t = s.get("type")
    return (0 if t in KEY_SESSION_TYPES else 1 if s.get("kind") in ("run", "ride") else 2,
            -int(float(s.get("planned_km") or 0) * 10))


def day_sessions(answer: Mapping[str, Any] | None, day: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """A day's sessions in a get_plan answer, and the one the card leads with."""
    on_day = [s for w in (answer or {}).get("weeks") or [] if isinstance(w, dict)
              for s in w.get("sessions") or [] if isinstance(s, dict) and s.get("date") == day]
    return (min(on_day, key=_rank) if on_day else None), on_day


def session_card(answer: Mapping[str, Any], day: str, today: str, workout: Mapping[str, Any] | None,
                 change: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """What the workout card draws for one day, from a get_plan answer and the day's main workout."""
    from .weekly import _name as display_name

    weeks = [w for w in (answer or {}).get("weeks") or [] if isinstance(w, dict)]
    main, on_day = day_sessions(answer, day)
    rank = _rank
    week = next((w for w in weeks if w.get("starts") and w["starts"] <= day < (date.fromisoformat(w["starts"]) + timedelta(days=7)).isoformat()), None)
    starts = date.fromisoformat(week["starts"]) if week else monday_of(date.fromisoformat(day))
    days = []
    for offset in range(7):
        d = (starts + timedelta(days=offset)).isoformat()
        here = [s for s in (week or {}).get("sessions") or [] if s.get("date") == d]
        lead = min(here, key=rank) if here else None
        days.append(drop_empty({"date": d, "type": lead.get("type") if lead else None,
                                "status": lead.get("status") if lead else None}))
    plan = (answer or {}).get("current_plan") or {}
    label = None
    if plan.get("week") and plan.get("weeks_total"):
        this_monday = monday_of(date.fromisoformat(today))
        shift = (starts - this_monday).days // 7
        number = int(plan["week"]) + shift
        if 1 <= number <= int(plan["weeks_total"]):
            label = f"Week {number}"
    easy = easy_speed(answer)
    card = {
        "card": "session",
        "date": day,
        "today": today,
        "week": drop_empty({"label": label, "starts": starts.isoformat(), "done": (week or {}).get("done"),
                            "planned": (week or {}).get("planned"), "days": days}),
    }
    if not main:
        following = min((s for w in weeks for s in w.get("sessions") or [] if s.get("date", "") > day),
                        key=lambda s: (s["date"], _rank(s)), default=None)
        card["rest"] = True
        if following:
            card["next"] = drop_empty({"date": following["date"], "name": display_name(following),
                                       "type": following.get("type")})
        return card
    steps = workout_steps(workout) if workout else None
    card["session"] = drop_empty({
        "name": display_name(main),
        "type": main.get("type"),
        "kind": main.get("kind") or main.get("sport"),
        "status": main.get("status"),
        "key": main.get("type") in KEY_SESSION_TYPES or None,
        "workout_id": main.get("workout_id"),
        "schedule_id": main.get("schedule_id"),
        "planned_km": main.get("planned_km"),
        "actual": drop_empty({k: main.get(k) for k in ("actual_km", "actual_pace", "actual_bpm", "actual")}) or None,
    })
    card["totals"] = session_totals(workout, easy) if workout else None
    efforts: list[str] = []
    card["segments"] = workout_shape(workout, easy_mps=easy, timed=True, efforts=efforts) if workout else None
    card["steps"] = _with_efforts(steps, efforts)
    card["also"] = [drop_empty({"name": display_name(s), "type": s.get("type"), "kind": s.get("kind"),
                                "km": s.get("planned_km"), "status": s.get("status")})
                    for s in on_day if s is not main] or None
    if change:
        card["change"] = dict(change)
    return drop_empty(card)
