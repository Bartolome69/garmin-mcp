"""Decide which planned sessions actually got done.

plan.py pairs planned against actual per day, in aggregate: "45 minutes done
against 40 planned". That draws a chart, but it cannot answer "is Tuesday's
threshold ticked off", because it never matches one workout to one activity.
This does.

The whole thing turns on being forgiving in the right direction. People move
sessions around — a friend wants to train on Thursday, so the runs shuffle —
and a matcher that insists on the scheduled day reports a week of failures in
a week where nothing was missed. That is the failure that makes somebody stop
opening the page, so a session counts if it happened within a day either side,
a strength session if it happened any day that week, and any session started
from its workout on the watch wherever in the week it landed.

It is deliberately generous about intensity and strict about existence. Whether
a session was run at the right effort is a coaching judgement, made in the
conversation with the data in front of it. Whether it happened at all is a
fact, and that is all this decides.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Mapping

from .cycling import is_ride
from .plan import category, monday_of

# How far a session may drift from its scheduled day and still count.
SHIFT_DAYS = 1

# How much of the planned duration has to be there. Below this it reads as a
# different, shorter session rather than the planned one — but the bar is low,
# because plenty of sessions come in under their estimate without being a
# failure, and Garmin's own estimates are not exact.
MIN_FRACTION = 0.7

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
             "Saturday", "Sunday"]


@dataclass(frozen=True)
class Planned:
    day: date
    name: str
    sport: str
    seconds: float = 0.0
    metres: float = 0.0
    workout_id: Any = None
    # The workout's name as scheduled, when name differs from it (get_plan
    # keys sessions by schedule id). Used only as a hint for matching.
    title: str = ""
    # A threshold or interval session, which a plainly easy run isn't; None
    # when the workout wasn't read, so its effort isn't known.
    hard: bool | None = None
    # The workout was read and Garmin gives it neither a time nor a distance,
    # as with an easier copy (Nov 7). False when it simply wasn't read.
    no_size: bool = False
    # Held on its own day: a run club, a group run, a race (Nov 26). The
    # matcher never moves one to another day by itself; the person can.
    fixed_day: bool = False
    # A race: its warm-up and cool-down are never added to it (Dec 24).
    race: bool = False


@dataclass(frozen=True)
class Actual:
    day: date
    name: str
    sport: str
    seconds: float = 0.0
    metres: float = 0.0
    activity_id: Any = None
    # Rides sit in "other" for matching; the training log still needs to tell
    # them apart, to total a cyclist's kilometres.
    ride: bool = False
    # The sport as the plan card's icon shows it: yoga, a hike, a swim.
    kind: str = ""
    # What the run was, by Garmin's own measures (looks_easy): True easy,
    # False hard, None when Garmin didn't say.
    easy: bool | None = None
    # When it began and stopped, on the runner's own clock: what says two
    # recordings were one outing (Dec 24). None when Garmin gave no time.
    start: datetime | None = None
    end: datetime | None = None
    # The recordings added up in this one, in the order they were run; the
    # rest of it (its id, its name) is the longest one's. Empty for one recording.
    parts: tuple["Actual", ...] = ()


@dataclass
class Result:
    done: list[dict[str, Any]] = field(default_factory=list)
    missed: list[dict[str, Any]] = field(default_factory=list)
    upcoming: list[dict[str, Any]] = field(default_factory=list)
    extra: list[dict[str, Any]] = field(default_factory=list)
    # match_v2 only: activities it won't guess about, and every decision made.
    questions: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)


# Garmin's training-effect labels for a run that trained nothing but the base.
EASY_LABELS = ("RECOVERY", "AEROBIC_BASE", "BASE")
# Below this share of the time in heart-rate zones 3 to 5, a run was easy.
EASY_HARD_ZONE_SHARE = 0.05


def looks_easy(activity: Mapping[str, Any]) -> bool | None:
    """Whether a run was plainly easy, by Garmin's measures of it: its
    training-effect label, its time in heart-rate zones, its training effect.

    True only when what Garmin gives all says easy, False when any of it says
    harder, None when it gives nothing. Nov 4: a 7.7 km run, all in zone 1,
    anaerobic effect 0, was ticked as the 7.8 km of intervals planned that day.
    """
    says: list[bool] = []
    label = str(activity.get("trainingEffectLabel") or "").upper()
    if label:
        says.append(label in EASY_LABELS)
    zones = [activity.get(f"hrTimeInZone_{n}") for n in range(1, 6)]
    if all(isinstance(z, (int, float)) for z in zones) and sum(zones) > 0:
        says.append(sum(zones[2:]) / sum(zones) < EASY_HARD_ZONE_SHARE)
    aerobic, anaerobic = activity.get("aerobicTrainingEffect"), activity.get("anaerobicTrainingEffect")
    if isinstance(aerobic, (int, float)) and isinstance(anaerobic, (int, float)):
        says.append(aerobic < 3.0 and anaerobic < 1.0)
    return all(says) if says else None


def _why(planned: Planned, actual: Actual) -> str:
    """Say how the match was made, so a wrong one is obviously wrong.

    A tick nobody can account for is worse than no tick: when the matcher gets
    it wrong the person needs to see why at a glance, not wonder whether the
    data is broken.
    """
    delta = (actual.day - planned.day).days
    if delta == 0:
        return f"{actual.name} on the day."
    when = DAY_NAMES[actual.day.weekday()]
    days = "day" if abs(delta) == 1 else "days"
    return f"{actual.name} on {when}, {abs(delta)} {days} {'late' if delta > 0 else 'early'}."


def _same_name(planned: Planned, actual: Actual) -> bool:
    """Whether the activity was started from this workout on the watch.

    Garmin names an activity after the workout it was started from, often with
    the place in front ("Alcudia - 14km long run easy"). A name is only ever a
    hint: a session started some other way still counts by sport and day.
    """
    title = (planned.title or "").split(" · ")[0].strip().lower()
    name = (actual.name or "").strip().lower()
    if len(title) < 4 or not name:
        return False
    return name == title or name.endswith(" - " + title) or name.endswith(title)


def match(
    planned: Iterable[Planned],
    actual: Iterable[Actual],
    today: date,
    *,
    shift_days: int = SHIFT_DAYS,
    min_fraction: float = MIN_FRACTION,
) -> Result:
    """Pair each planned session with the activity that satisfied it.

    In three passes, strongest evidence first:

    1. An activity named after the workout, any day of the same week: it was
       that session, wherever it landed.
    2. The same sport within a day either side (a strength session only
       within its own week, so Monday's gym never covers last Sunday's). A
       hard session isn't covered by a run Garmin says was plainly easy.
    3. A run left over counts as this week's session a day ahead, done early,
       when it plainly matches its kind: an easy run for an easy session, a
       hard one for a hard session (an easy run brought forward, Nov 4).
    4. Strength by sport alone, any day of the same week, including a session
       still ahead this week: done early is done.
    """
    result = Result()
    unused = sorted(actual, key=lambda a: (a.day, str(a.activity_id)))
    taken: set[int] = set()
    sessions = sorted(planned, key=lambda p: (p.day, p.name))
    this_week = monday_of(today)

    def long_enough(session: Planned, candidate: Actual) -> bool:
        # Strength is existence alone: a gym session runs as long as the gym
        # allows, and Garmin's estimate for one counts every rest to the
        # second. Otherwise Garmin's time estimate, else the planned distance
        # (an easier copy carries no estimate, Nov 7); with neither there is
        # nothing to be short of, and unsized keeps it to its own day.
        if session.sport == "strength":
            return True
        if session.seconds:
            return candidate.seconds >= session.seconds * min_fraction
        if session.metres and candidate.metres:
            return candidate.metres >= session.metres * min_fraction
        return True

    def unsized(session: Planned) -> bool:
        # A session read and found to have no size can't tell a short top-up
        # from the real thing, so it takes only a run on its own day, never
        # one from the day before (Nov 7: an easier parkrun tune-up claimed
        # Friday's 1.2 km). One not read yet keeps the day's grace.
        return (session.no_size and session.sport != "strength"
                and not session.seconds and not session.metres)

    def pick(session: Planned, allowed) -> int | None:
        best, best_rank = None, None
        for index, candidate in enumerate(unused):
            if index in taken or candidate.sport != session.sport or candidate.day > today:
                continue
            if not allowed(candidate) or not long_enough(session, candidate):
                continue
            # Nearest day wins; then the closest length, so two runs a day apart
            # land on the sessions they most resemble.
            rank = (abs((candidate.day - session.day).days), abs(candidate.seconds - session.seconds))
            if best_rank is None or rank < best_rank:
                best, best_rank = index, rank
        return best

    def same_week(session: Planned):
        return lambda c: monday_of(c.day) == monday_of(session.day)

    def near(session: Planned):
        def allowed(c: Actual) -> bool:
            if abs((c.day - session.day).days) > (0 if unsized(session) else shift_days):
                return False
            if session.hard and c.easy:
                return False
            return session.sport != "strength" or monday_of(c.day) == monday_of(session.day)
        return allowed

    def ahead(session: Planned):
        def allowed(c: Actual) -> bool:
            early = (session.day - c.day).days
            return (not unsized(session) and 0 < early <= shift_days and monday_of(c.day) == monday_of(session.day)
                    and session.hard is not None and c.easy is (not session.hard))
        return allowed

    # Which sessions can still be matched: everything up to today, and anything
    # later this week, which only an activity already done can tick off early.
    def open_to_early(session: Planned) -> bool:
        return session.day <= today or monday_of(session.day) == this_week

    hits: dict[int, int] = {}

    def run_pass(eligible, allowed_for) -> None:
        for i, session in enumerate(sessions):
            if i in hits or not eligible(session):
                continue
            best = pick(session, allowed_for(session))
            if best is not None:
                taken.add(best)
                hits[i] = best

    run_pass(open_to_early,
             lambda s: (lambda c: same_week(s)(c) and _same_name(s, c)))
    run_pass(lambda s: s.day <= today, near)
    run_pass(lambda s: s.day > today and s.sport != "strength" and monday_of(s.day) == this_week, ahead)
    run_pass(lambda s: s.sport == "strength" and open_to_early(s), same_week)

    for i, session in enumerate(sessions):
        if i in hits:
            hit = unused[hits[i]]
            result.done.append({
                "date": session.day.isoformat(),
                "name": session.name,
                "sport": session.sport,
                "planned_seconds": session.seconds or None,
                "actual_seconds": hit.seconds or None,
                "actual_km": round(hit.metres / 1000, 2) if hit.metres else None,
                "done_on": hit.day.isoformat(),
                "activity_id": hit.activity_id,
                "why": _why(session, hit),
            })
            continue
        row = {
            "date": session.day.isoformat(),
            "name": session.name,
            "sport": session.sport,
            "planned_seconds": session.seconds or None,
        }
        (result.upcoming if session.day > today else result.missed).append(row)

    for index, leftover in enumerate(unused):
        if index in taken or leftover.day > today:
            continue
        result.extra.append({
            "date": leftover.day.isoformat(),
            "name": leftover.name,
            "sport": leftover.sport,
            "actual_seconds": leftover.seconds or None,
            "actual_km": round(leftover.metres / 1000, 2) if leftover.metres else None,
            **({"activity_id": leftover.activity_id} if leftover.activity_id else {}),
            **({"ride": True} if leftover.ride else {}),
            **({"kind": leftover.kind} if leftover.kind else {}),
        })

    return result


def by_week(result: Result, today: date, weeks: int) -> list[dict[str, Any]]:
    """Roll the verdict up per week, which is the unit progress is felt in."""
    this_monday = monday_of(today)
    out = []
    for back in range(weeks - 1, -1, -1):
        start = this_monday - timedelta(weeks=back)
        end = start + timedelta(days=6)

        def within(rows):
            return [r for r in rows if start.isoformat() <= r["date"] <= end.isoformat()]

        done, missed = within(result.done), within(result.missed)
        planned_count = len(done) + len(missed)
        out.append({
            "week_of": start.isoformat(),
            "current": start == this_monday,
            "planned": planned_count,
            "completed": len(done),
            # Nothing planned is not 100% — it is no plan, and calling it
            # complete would show a full bar for a week nobody trained.
            "complete": bool(planned_count) and not missed,
            "missed": [m["name"] for m in missed],
            "extra": len(within(result.extra)),
        })
    return out


# --------------------------------------------------------------------------
# Adapting what Garmin actually returns
# --------------------------------------------------------------------------


def _day(value: str | None) -> date | None:
    try:
        return date.fromisoformat((value or "")[:10])
    except ValueError:
        return None


def from_collected(data: dict[str, Any]) -> tuple[list[Planned], list[Actual]]:
    """Turn plan.collect()'s payload into the matcher's inputs."""
    planned: list[Planned] = []
    for item in data.get("planned") or []:
        day = _day(item.get("date"))
        if not day:
            continue
        workout_id = item.get("workoutId")
        # A day gone by keeps the size it was planned at (plan_history).
        kept_s, kept_m = item.get("plannedSeconds"), item.get("plannedMetres")
        planned.append(
            Planned(
                day=day,
                name=item.get("title") or item.get("workoutName") or "Workout",
                # The calendar labels a planned session with its own sport key,
                # which is the same vocabulary the activity carries.
                sport=category(item.get("sportTypeKey") or ""),
                seconds=float(kept_s if kept_s is not None else (data.get("planned_duration") or {}).get(workout_id, 0.0)),
                metres=float(kept_m if kept_m is not None else (data.get("planned_distance") or {}).get(workout_id, 0.0)),
                workout_id=workout_id,
                title=item.get("title") or item.get("workoutName") or "",
            )
        )

    actual: list[Actual] = []
    for item in data.get("activities") or []:
        day = _day(item.get("startTimeLocal"))
        if not day:
            continue
        actual.append(
            Actual(
                day=day,
                name=item.get("activityName") or "Activity",
                sport=category((item.get("activityType") or {}).get("typeKey")),
                seconds=float(item.get("duration") or 0),
                metres=float(item.get("distance") or 0),
                activity_id=item.get("activityId"),
                ride=is_ride((item.get("activityType") or {}).get("typeKey")),
                easy=looks_easy(item),
            )
        )
    return planned, actual


# --------------------------------------------------------------------------
# Matching, version 2 (Nov 26)
# --------------------------------------------------------------------------
# Thursday had an easy 12 km, Friday a 9 km run club. 7.8 km at lunch on
# Thursday was short of the 70% the first matcher wanted, so it went looking
# ahead, ticked Friday's run club off as done early and left Thursday to do.
# Version 2 starts from the activity and its own day:
#
# 1. A day with a planned session of the same sport takes that day's activity,
#    whatever its length: done at 85% or more, partial from 40% ("7.8 of
#    12 km"), and under 40% the activity is an extra run and the session stays.
# 2. Only a day with nothing of its sport looks elsewhere, and only within the
#    activity's own Monday-to-Sunday week (Dec 14): the nearest-fitting missed
#    session earlier in the week first, then one later in the week (done
#    early), within 20% of its length (strength by existence). Never another
#    week. A fixed-day session (run club, group run, race) never moves.
#    A session still ahead needs more than that (Dec 29): see early() in match_v2.
# 3. Where two of the day's own sessions fit about as well, it doesn't guess:
#    the activity is left unmatched with a question, and the plan stays as it
#    was. A session moved from another day is picked by a fixed tie-break.
# 4. What the person chose for an activity comes before all of it.
# 5. A session saved as several recordings is added up first (join_splits, Dec 24).

DONE_FROM = 0.85
PARTIAL_FROM = 0.40
MOVE_WITHIN = 0.20
# The longest break between two recordings of one session, from the end of one
# to the start of the next (Dec 24). Long enough to stretch, talk or drive
# home from the track; a second run of the day comes hours later.
SPLIT_GAP = timedelta(hours=2)
# How far ahead a run may tick a session off by its length alone (Dec 29).
# An unplanned run early in the week was taken as the weekend's long run of
# the same length, which then came off the watch. Started from the session's own
# workout, or said by the person, a run still counts for any day that week.
RUN_EARLY_DAYS = 1
# Two candidates whose fit differs by less than this are a toss-up: ask.
ASK_MARGIN = 0.10

FIXED_DAY_RE = re.compile(r"\b(club|group|race|parkrun|crew run)\b", re.I)


def is_fixed_day(title: str | None) -> bool:
    """A session held on its day by its name: a run club, a group run, a race."""
    return bool(FIXED_DAY_RE.search(str(title or "")))


def ratio_of(session: Planned, activity: Actual) -> float | None:
    """How much of the session the activity was: by distance when both have one, else time.

    None when there is nothing to measure against (strength, a session with
    no size): existence is all that counts then.
    """
    if session.sport == "strength":
        return None
    if session.metres and activity.metres:
        return activity.metres / session.metres
    if session.seconds and activity.seconds:
        return activity.seconds / session.seconds
    return None


def completion_of(ratio: float | None) -> str:
    if ratio is None or ratio >= DONE_FROM:
        return "done"
    return "partial" if ratio >= PARTIAL_FROM else "extra"


def _fit(ratio: float | None) -> float:
    return 0.0 if ratio is None else abs(1 - ratio)


def _times(item: Mapping[str, Any]) -> tuple[datetime | None, datetime | None]:
    """When a recording began and stopped, pauses included, or (None, None)."""
    try:
        start = datetime.fromisoformat(str(item.get("startTimeLocal") or "").replace(" ", "T")).replace(tzinfo=None)
        seconds = float(item.get("duration") or 0)
        whole = float(item.get("elapsedDuration") or 0)
    except (ValueError, TypeError):
        return None, None
    # An elapsed time of days is one given in milliseconds: the timed part stands in for it.
    return start, start + timedelta(seconds=whole if seconds < whole < 2 * 86400 else seconds)


def _size(a: Actual) -> tuple[float, float]:
    return (a.metres, a.seconds)


def _joined(parts: list[Actual], lead: Actual) -> Actual:
    return replace(
        lead,
        seconds=sum(p.seconds for p in parts),
        metres=sum(p.metres for p in parts),
        easy=False if any(p.easy is False for p in parts) else lead.easy,
        start=parts[0].start, end=parts[-1].end, parts=tuple(parts),
    )


def join_splits(acts: list[Actual], sessions: list[Planned], choices: Mapping[str, str]) -> list[Actual]:
    """Runs saved as several recordings, added up into the one session they were (Dec 24).

    A threshold session saved after the last rep, with the cool-down recorded
    on its own, read as "Short, 12.5 of 15.4 km" and an extra run. Runs of
    one day with no more than SPLIT_GAP between them are one session, unless:

    - the day has two runs planned, or a race: each run is its own there;
    - two recordings overlap: they are one run from two devices, not two;
    - they were started from different workouts, or the person said a run was
      something else, or an extra;
    - the longest already is the whole session and another is long enough to
      be a run in its own right (PARTIAL_FROM of the session), not a cool-down.
    """
    by_name = {p.name: p for p in sessions}
    out = [a for a in acts if a.sport != "run"]
    days: dict[date, list[Actual]] = {}
    for a in acts:
        if a.sport == "run":
            days.setdefault(a.day, []).append(a)
    for day, runs in days.items():
        planned = [p for p in sessions if p.day == day and p.sport == "run"]
        loose = sorted((a for a in runs if a.start and a.end and choices.get(str(a.activity_id)) not in ("extra", "none")),
                       key=lambda a: a.start)
        breaks = [b.start - a.end for a, b in zip(loose, loose[1:])]
        if len(loose) < 2 or len(planned) > 1 or any(p.race for p in planned) or min(breaks) < timedelta(minutes=-1):
            out += runs
            continue
        out += [a for a in runs if a not in loose]
        outing = [loose[0]]
        for gap, a in zip(breaks, loose[1:]):
            if gap > SPLIT_GAP:
                out += _one_outing(outing, planned, sessions, by_name, choices)
                outing = []
            outing.append(a)
        out += _one_outing(outing, planned, sessions, by_name, choices)
    return out


def _one_outing(runs: list[Actual], planned: list[Planned], sessions: list[Planned], by_name: Mapping[str, Planned],
                choices: Mapping[str, str]) -> list[Actual]:
    """One outing's recordings as one run, with any that are a run of their own left beside it."""
    if len(runs) < 2:
        return runs
    said = {str(a.activity_id): choices[str(a.activity_id)] for a in runs if choices.get(str(a.activity_id)) in by_name}
    if len(set(said.values())) > 1:
        return runs
    own = by_name[next(iter(said.values()))] if said else planned[0] if planned else None
    if own is not None and own.race:
        return runs
    # Started from another workout than the session's, or from two different ones: not one session.
    started_from: set[str] = set()
    for a in runs:
        if str(a.activity_id) in said:
            continue
        named = [p.name for p in sessions
                 if p.sport == "run" and monday_of(p.day) == monday_of(a.day) and _same_name(p, a)]
        if named:
            started_from.add(own.name if own is not None and own.name in named else named[0])
    if len(started_from) > 1 or own is not None and started_from - {own.name}:
        return runs
    chosen = [a for a in runs if str(a.activity_id) in said]
    lead = max(chosen or runs, key=_size)
    parts = runs
    if own is not None:
        of_lead = ratio_of(own, lead)
        if completion_of(of_lead) == "done":
            def share(a: Actual) -> float:
                # A session with no size is measured by its longest run instead.
                found = ratio_of(own, a) if of_lead is not None else None
                return found if found is not None else a.metres / lead.metres if lead.metres else 0.0
            parts = [a for a in runs if a is lead or str(a.activity_id) in said or share(a) < PARTIAL_FROM]
    apart = [a for a in runs if a not in parts]
    if len(parts) < 2:
        return runs
    joined = _joined(parts, lead)
    if started_from:
        # Named after its workout, whichever part was started from it.
        target = by_name[next(iter(started_from))]
        joined = replace(joined, name=next((a.name for a in parts if _same_name(target, a)), lead.name))
    return [joined, *apart]


def _over_metres(p: Planned, a: Actual) -> float:
    """The metres that can make a session Over: a short warm-up or cool-down beside it can't."""
    lead = max(a.parts, key=_size)
    return sum(x.metres for x in a.parts if x is lead or x.metres >= PARTIAL_FROM * p.metres)


def _overlap(a: Actual, b: Actual) -> bool:
    """Two recordings of the same time: one outing from two devices."""
    if not (a.start and a.end and b.start and b.end):
        return False
    return min(a.end, b.end) - max(a.start, b.start) > timedelta(minutes=1)


def _held_pins(pinned: Mapping[str, str], choices: Mapping[str, str], sessions: list[Planned],
               acts: list[Actual], today: date) -> dict[str, str]:
    """The sessions off the watch that stay their run's (matching.context).

    One still to come is let go when the run wouldn't be allowed to tick it
    off now (Dec 29), so a session taken off by an older rule goes back on the
    watch. Only by days and names, never by length: a read that is missing
    a workout's distance must not put a session back. One whose day has
    passed stays as it is.
    """
    by_name = {p.name: p for p in sessions}
    by_id = {str(a.activity_id): a for a in acts}
    said = {**pinned, **choices}
    kept = {}
    for aid, name in pinned.items():
        if aid in choices:
            continue
        p, a = by_name.get(name), by_id.get(aid)
        if p is not None and a is not None and p.day >= today and p.day > a.day:
            # The day's own sessions, but for one another day's run was counted for.
            own = [q for q in sessions if q.day == a.day and q.sport == a.sport
                   and not any(n == q.name and i in by_id and by_id[i].day != a.day for i, n in said.items())]
            named = _same_name(p, a) and not any(_same_name(q, a) for q in own)
            if not named and (own or p.race or p.sport == "run" and (p.day - a.day).days > RUN_EARLY_DAYS):
                continue
        kept[aid] = name
    return kept


def match_v2(
    planned: Iterable[Planned],
    actual: Iterable[Actual],
    today: date,
    *,
    choices: Mapping[str, str] | None = None,
    pinned: Mapping[str, str] | None = None,
) -> Result:
    """Pair activities with planned sessions, the activity's own day first.

    choices: what the person said about an activity, by its id: a session's
    name (its schedule id) to count it as, "extra" for an extra run, or
    "none" to leave it uncounted (an automatic match undone).
    pinned: the same, for sessions the app took off the watch by itself: it
    holds unless the match no longer would (_held_pins).
    """
    choices = {str(k): str(v) for k, v in (choices or {}).items()}
    result = Result()
    sessions = sorted(planned, key=lambda p: (p.day, p.name))
    by_name = {p.name: p for p in sessions}
    actual = [a for a in actual if a.day <= today]
    if pinned:
        choices.update(_held_pins({str(k): str(v) for k, v in pinned.items()}, choices, sessions, actual, today))
    acts = sorted(join_splits(actual, sessions, choices),
                  key=lambda a: (a.day, str(a.activity_id)))
    taken: dict[str, tuple[Actual, str]] = {}
    # How many sessions each run was chosen from (Nov 27): two or more is a
    # call the app made, which the plan view says.
    chosen_from: dict[str, int] = {}
    held: set[str] = set()  # sessions an open question is about
    extra: list[tuple[Actual, str]] = []

    def open_(p: Planned) -> bool:
        return p.name not in taken and p.name not in held

    def compatible(p: Planned, a: Actual) -> bool:
        return p.sport == a.sport

    def take(p: Planned, a: Actual, reason: str, among: int = 1) -> None:
        taken[p.name] = (a, reason)
        chosen_from[p.name] = among

    def ask(a: Actual, options: list[Planned]) -> None:
        for p in options:
            held.add(p.name)
        result.questions.append({
            "activity_id": a.activity_id,
            "date": a.day.isoformat(),
            "name": a.name,
            "actual_km": round(a.metres / 1000, 2) if a.metres else None,
            "options": [{"schedule": p.name, "date": p.day.isoformat(), "title": p.title or p.name}
                        for p in options],
        })
        result.decisions.append({"activity_id": a.activity_id, "reason": "question",
                                 "options": [p.name for p in options]})

    def toss_up(ranked: list[tuple[float, Planned]]) -> bool:
        return len(ranked) > 1 and ranked[1][0] - ranked[0][0] < ASK_MARGIN

    rest: list[Actual] = []

    def fits_nothing(a: Actual, reason: str) -> None:
        # Added up it is no session: each recording is looked at by itself, as before.
        if a.parts:
            rest[:0] = sorted(a.parts, key=lambda x: str(x.activity_id))
        else:
            extra.append((a, reason))

    for a in acts:
        said = choices.get(str(a.activity_id))
        if said in ("extra", "none"):
            extra.append((a, "user_extra" if said == "extra" else "undone"))
        elif said and said in by_name and by_name[said].name not in taken:
            take(by_name[said], a, "user_choice")
        else:
            rest.append(a)

    def early(p: Planned, a: Actual, named: bool) -> bool:
        """Whether an activity may tick off a session still ahead of it (Dec 29).

        A tick for a session nobody has done hides it, and takes it off the
        watch, so it wants better grounds than a run of about its length:

        - the day's own session was done that day, or is being asked about:
          the second activity is an extra, not a later session done early;
        - a run counts by length for the next day's session only;
        - a race isn't done early by a run of its length (Dec 30): one whose
          name doesn't say "race" ("City Marathon") isn't a fixed day.

        One started from the later session's own workout counts any day of the
        week, unless it was the day's own session's name too, or was cut off
        before PARTIAL_FROM of it.
        """
        own = [q for q in sessions if q.day == a.day and compatible(q, a)
               and (q.name in held or q.name in taken and taken[q.name][0].day == a.day)]
        if named:
            return completion_of(ratio_of(p, a)) != "extra" and not any(_same_name(q, a) for q in own)
        return not own and not p.race and (p.sport != "run" or (p.day - a.day).days <= RUN_EARLY_DAYS)

    while rest:
        a = rest.pop(0)
        if any(_overlap(a, b) for b, _ in taken.values() if b.sport == a.sport):
            # The same run from a second device: already counted, never another session (Dec 29).
            fits_nothing(a, "no_session")
            continue
        today_ones = [p for p in sessions if p.day == a.day and open_(p) and compatible(p, a)]
        # The workout it was started from, its own day's first (Nov 29): a
        # strength session planned Monday and Saturday under one name, done
        # on Saturday, is Saturday's, not a question about Monday's.
        named = next((p for p in today_ones if _same_name(p, a)), None) or next(
            (p for p in sessions if open_(p) and compatible(p, a) and _same_name(p, a)
             and monday_of(p.day) == monday_of(a.day) and (p.day <= a.day or early(p, a, True))), None)
        if today_ones:
            if named is not None and named.day != a.day:
                # Started from another day's workout on a day with its own:
                # which one it was is the person's to say.
                best = min(today_ones, key=lambda p: _fit(ratio_of(p, a)))
                ask(a, [best, named])
                continue
            if named is not None:
                pick = named
            else:
                ranked = sorted(((_fit(ratio_of(p, a)), p) for p in today_ones), key=lambda t: (t[0], t[1].name))
                if toss_up(ranked):
                    ask(a, [ranked[0][1], ranked[1][1]])
                    continue
                pick = ranked[0][1]
            if completion_of(ratio_of(pick, a)) == "extra" and named is None:
                fits_nothing(a, "too_short")
                continue
            take(pick, a, "same_day", 1 if named is not None else len(today_ones))
            continue
        if named is not None and not named.fixed_day:
            take(named, a, "missed_catchup" if named.day < a.day else "forward_pull")
            continue

        def movable(p: Planned) -> bool:
            # Only this activity's own Monday-to-Sunday week (Dec 14): a
            # Sunday run never ticks off next Monday's, a Monday run never
            # last Sunday's. The week is the only limit on days.
            if monday_of(p.day) != monday_of(a.day) or p.day == a.day:
                return False
            if not open_(p) or not compatible(p, a) or p.fixed_day:
                return False
            if p.hard and a.easy:
                return False
            r = ratio_of(p, a)
            if r is None:
                # Nothing to measure against: strength and other unsized
                # cross-training count by existence. A run with no size can't
                # tell a top-up from the real thing, so it stays on its day.
                return p.sport != "run"
            return abs(1 - r) <= MOVE_WITHIN

        def rank(p: Planned) -> tuple[float, int, str, str]:
            # The tie-break, in order: the session the activity fits best by
            # size (distance when both have one, else time, so a 25 km run
            # is the long run rather than the easy 10), then the nearest day,
            # then the earlier day, then the schedule id. Always one answer.
            return (round(_fit(ratio_of(p, a)), 2), abs((p.day - a.day).days), p.day.isoformat(), p.name)

        tiers = (
            # A missed session earlier in the week first (catching up), then
            # one later in the week (done early).
            ("missed_catchup", [p for p in sessions if p.day < a.day and movable(p)]),
            ("forward_pull", [p for p in sessions if p.day > a.day and movable(p) and early(p, a, False)]),
        )
        for reason, found in tiers:
            if not found:
                continue
            take(min(found, key=rank), a, reason, len(found))
            break
        else:
            fits_nothing(a, "no_session")

    for p in sessions:
        if p.name in taken:
            a, reason = taken[p.name]
            r = ratio_of(p, a)
            completion = completion_of(r)
            if completion == "extra":  # only a person's own choice gets here
                completion = "partial"
            moved = (p.day - a.day).days
            result.done.append({
                "date": p.day.isoformat(),
                "name": p.name,
                "sport": p.sport,
                "planned_seconds": p.seconds or None,
                "planned_km": round(p.metres / 1000, 2) if p.metres else None,
                "actual_seconds": a.seconds or None,
                "actual_km": round(a.metres / 1000, 2) if a.metres else None,
                "done_on": a.day.isoformat(),
                "activity_id": a.activity_id,
                "why": _why(p, a),
                "reason": reason,
                "completion": completion,
                "ratio": round(r, 2) if r is not None else None,
                "moved_days": moved,
                "candidates": chosen_from.get(p.name, 1),
                **({"over_km": round(_over_metres(p, a) / 1000, 2),
                    "runs": [{"activity_id": x.activity_id, "km": round(x.metres / 1000, 2) if x.metres else None,
                              "seconds": x.seconds or None, "at": x.start.strftime("%H:%M") if x.start else None}
                             for x in a.parts]} if a.parts else {}),
            })
            result.decisions.append({"activity_id": a.activity_id, "schedule": p.name, "reason": reason,
                                     "completion": completion, "ratio": round(r, 2) if r is not None else None,
                                     "moved_days": moved})
            continue
        row = {"date": p.day.isoformat(), "name": p.name, "sport": p.sport,
               "planned_seconds": p.seconds or None, **({"asked": True} if p.name in held else {})}
        (result.upcoming if p.day > today else result.missed).append(row)

    for a, reason in extra:
        result.extra.append({
            "date": a.day.isoformat(),
            "name": a.name,
            "sport": a.sport,
            "actual_seconds": a.seconds or None,
            "actual_km": round(a.metres / 1000, 2) if a.metres else None,
            "reason": reason,
            **({"activity_id": a.activity_id} if a.activity_id else {}),
            **({"ride": True} if a.ride else {}),
            **({"kind": a.kind} if a.kind else {}),
        })
        result.decisions.append({"activity_id": a.activity_id, "reason": reason, "completion": "extra"})
    for q in result.questions:
        a = next(x for x in acts if x.activity_id == q["activity_id"])
        result.extra.append({
            "date": a.day.isoformat(), "name": a.name, "sport": a.sport,
            "actual_seconds": a.seconds or None,
            "actual_km": round(a.metres / 1000, 2) if a.metres else None,
            "reason": "question", "question": q["options"],
            **({"activity_id": a.activity_id} if a.activity_id else {}),
            **({"kind": a.kind} if a.kind else {}),
        })
    result.extra.sort(key=lambda r: (r["date"], str(r.get("activity_id"))))
    return result
