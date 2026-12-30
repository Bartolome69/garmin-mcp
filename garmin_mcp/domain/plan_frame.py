"""The plan frame: one table of weeks that every surface reads.

Week numbers, phases, the peak week, the race week and the race day are worked out here and
nowhere else, so the Week tab, Block, Today, Trends and the Coach cannot disagree.

    build_frame   the core: one phase label and one distance per week, from a Monday
    from_built    a plan made in the app (plan_builder's weeks)
    from_garmin   a plan read from the Garmin calendar (get_plan's answer)
    season_of     the whole plan to race day from get_plan's answer (blocks counted as one)
    race_day      the race's calendar date from text, with no time zone ever applied
    range_words   "5 to 25 Apr", "28 Dec to 3 Jan"

Race week is a flag on the last Taper week, not a fifth phase: every screen reads Taper through
the race, so a fifth phase would move phases[].to for the apps already out there. A plan with no
dated race has no race week and needs no Taper.

Pure: standard library and .model only (plan_builder imports this, so it imports nothing of it).
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any, Mapping, Sequence

from .model import DAYS, MONTHS, monday as monday_of, short_date

# A date that isn't a race: a wedding, a holiday, a trip (Dec 17: a plan to get
# fit for a wedding was drawn as a build-up to race day, with a red race flag,
# "weeks to race day" and a taper week). The plan still counts down to it, but
# nothing calls it a race: no flag, no target time, no taper.
EVENT_TIER = "event"
# A milestone named like one of these, given no tier, is an event. The words in
# the languages Daash speaks; a race is never named like this.
_EVENT_RE = re.compile(
    r"wedding|honeymoon|holiday|vacation|\btrip\b|birthday|hen (?:do|party)|stag (?:do|party)|bachelor|"
    r"graduation|photo ?shoot|reunion|anniversary|"
    r"matrimonio|nozze|vacanz|viaggio|compleanno|"
    r"\bboda\b|vacaciones|cumplea|viaje|"
    r"mariage|vacances|anniversaire|voyage|"
    r"결혼|웨딩|여행|휴가|생일|신혼",
    re.IGNORECASE)


def is_event(milestone: Mapping[str, Any] | None) -> bool:
    """A goal date that isn't a race: marked tier "event", or with no tier and named like one."""
    if not milestone:
        return False
    tier = str(milestone.get("tier") or "").strip().lower()
    if tier:
        return tier == EVENT_TIER
    return bool(_EVENT_RE.search(str(milestone.get("label") or milestone.get("name") or "")))

# The one place the one-line purpose of a phase lives. The app keeps an identical fallback table
# for a server that does not send it (held equal by a parity test).
PURPOSE = {
    "Base": "Easy volume, one quality session a week",
    "Build": "Threshold and longer long runs",
    "Peak": "The two longest runs, race-pace work",
    "Taper": "Volume down, sharpness kept",
}
RACE_WEEK = "Race week"
MAX_EARLIER = 52          # weeks the plan's own start may lie before the first week read
BEFORE = "Before your plan"
AFTER = "After your plan"
BETWEEN = "Before your next block"


@dataclass(frozen=True)
class FrameWeek:
    n: int                      # 1..M, consecutive
    monday: date
    phase: str | None           # None only when no phase is known at all
    km: float | None            # planned distance of the week; None when not known (never guessed)
    race: bool                  # the week holding the race day
    peak: bool                  # the one peak week


@dataclass(frozen=True)
class FramePhase:
    name: str
    from_week: int
    to_week: int
    starts: date                # Monday of from_week
    ends: date                  # Sunday of to_week; the race day itself when the race week is inside
    km_low: int | None          # min and max planned km over the phase's weeks that are not the race week;
    km_high: int | None         # None unless every one of them is known
    purpose: str | None         # PURPOSE.get(name); None for a label with no wording (never the name echoed)


@dataclass(frozen=True)
class PlanFrame:
    start: date                 # Monday of week 1
    weeks: tuple[FrameWeek, ...]
    phases: tuple[FramePhase, ...]
    race_date: date | None
    race_week: int | None
    peak_week: int | None
    peak_km: int | None
    # The block after this one, with weeks and phases of its own (its workouts carry another plan code).
    # Everything above is this block alone; a week asked for by its Monday may be the next one's.
    following: "PlanFrame | None" = None

    def holding(self, monday: date) -> "PlanFrame | None":
        """The block a week belongs to: this one, or one that follows it."""
        if self.number(monday):
            return self
        return self.following.holding(monday) if self.following else None

    @property
    def total(self) -> int:
        return len(self.weeks)

    def week(self, n: int) -> FrameWeek | None:
        return self.weeks[n - 1] if 1 <= n <= len(self.weeks) else None

    def number(self, monday: date) -> int | None:
        n = (monday_of(monday) - self.start).days // 7 + 1
        return n if 1 <= n <= self.total else None

    def at(self, monday: date) -> FrameWeek | None:
        n = self.number(monday)
        return self.week(n) if n else None

    def phase_of(self, monday: date) -> str | None:
        found = self.at(monday)
        return found.phase if found else None

    def current(self, today: date) -> int:
        """The week `today` falls in: 0 before week 1 or after week M."""
        return self.number(today) or 0

    def numbers(self) -> dict[date, int]:
        """Every Monday of the plan, not only those holding a session."""
        return {w.monday: w.n for w in self.weeks}

    def week_label(self, n: int) -> str:
        w = self.week(n)
        if not w:
            return ""
        head = f"Week {w.n} of {self.total}"
        if w.race:
            return f"{head} · {RACE_WEEK}"
        return f"{head} · {w.phase}" if w.phase else head

    def outside_label(self, monday: date) -> str:
        return BEFORE if monday_of(monday) < self.start else AFTER

    def title_of(self, monday: date) -> str:
        """A week's title as the Plan tab prints it, inside the plan or not."""
        block = self.holding(monday)
        if block:
            return block.week_label(block.number(monday))
        if self.following and self.start <= monday_of(monday) < self.following.start:
            return BETWEEN
        return self.outside_label(monday)


# -- words ----------------------------------------------------------------------------------------

def race_day(value: Any) -> date | None:
    """A calendar date from "YYYY-MM-DD" or Garmin's "YYYY-MM-DD..." text: its first ten characters.

    No time zone is ever applied: a race's date is the day on the calendar, so the weekday printed
    from it is the same everywhere.
    """
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def race_day_words(d: date) -> str:
    """"Sun 25 Apr"."""
    return f"{DAYS[d.weekday()]} {short_date(d)}"


def range_words(start: date, end: date) -> str:
    """"5 to 25 Apr", across a month "28 Dec to 3 Jan"."""
    if start.month == end.month:
        return f"{start.day} to {end.day} {MONTHS[end.month - 1]}"
    return f"{start.day} {MONTHS[start.month - 1]} to {end.day} {MONTHS[end.month - 1]}"


def week_range_words(monday: date) -> str:
    return range_words(monday, monday + timedelta(days=6))


# -- the frame ------------------------------------------------------------------------------------

def choose_peak(phases: Sequence[str | None], km: Sequence[float | None], race_week: int | None) -> int | None:
    """The peak week: the week with the most kilometres in Peak, in Build when the plan has no Peak,
    in any training week otherwise. The race week is never the peak (its distance is mostly the race).
    No peak when no week has a phase.

    A tie goes to the latest such week, the week the block culminates in. None when there is
    nothing to choose from, or when any candidate's distance is not known (a number that would
    change on the next read is not shown).
    """
    if not any(phases):
        return None     # no week has a phase: there is nothing for a peak to sit inside
    weeks = [i + 1 for i in range(len(phases)) if i + 1 != race_week]
    for label in ("Peak", "Build"):
        pool = [n for n in weeks if phases[n - 1] == label]
        if pool:
            break
    else:
        pool = weeks
    if not pool or any(km[n - 1] is None for n in pool):
        return None
    return max(pool, key=lambda n: (km[n - 1], n))


def build_frame(*, start: date, phases: Sequence[str | None], km: Sequence[float | None],
                race_date: date | None = None) -> PlanFrame:
    """THE core. `phases` and `km` have one entry per week (M of them); everything else is derived,
    so no builder can break an invariant: weeks 1..M consecutive from `start`, phases the runs of
    equal labels (so they tile 1..M with no gap or overlap), the race week the one holding the
    race day, the peak by choose_peak."""
    if len(phases) != len(km):
        raise ValueError("one phase and one distance per week")
    first = monday_of(start)
    m = len(phases)
    race_week = None
    if race_date:
        k = (monday_of(race_date) - first).days // 7 + 1
        race_week = k if 1 <= k <= m else None
    peak_week = choose_peak(phases, km, race_week)
    weeks = tuple(FrameWeek(n=i + 1, monday=first + timedelta(weeks=i), phase=phases[i], km=km[i],
                            race=(i + 1) == race_week, peak=(i + 1) == peak_week) for i in range(m))
    out: list[FramePhase] = []
    n = 1
    for label, group in itertools.groupby(phases):
        size = len(list(group))
        if label:
            span = weeks[n - 1:n - 1 + size]
            body = [w.km for w in span if not w.race]
            known = body and all(v is not None for v in body)
            holds_race = any(w.race for w in span)
            out.append(FramePhase(
                name=label, from_week=n, to_week=n + size - 1, starts=span[0].monday,
                ends=race_date if holds_race and race_date else span[-1].monday + timedelta(days=6),
                km_low=round(min(body)) if known else None, km_high=round(max(body)) if known else None,
                purpose=PURPOSE.get(label)))
        n += size
    peak_km = round(km[peak_week - 1]) if peak_week and km[peak_week - 1] is not None else None
    return PlanFrame(start=first, weeks=weeks, phases=tuple(out), race_date=race_date, race_week=race_week,
                     peak_week=peak_week, peak_km=peak_km)


def from_built(built: Any, goal: Mapping[str, Any] | None) -> PlanFrame:
    """A plan made in the app: plan_builder's weeks and phases, and the race the runner confirmed."""
    s = built.shape
    return build_frame(start=s.start, phases=list(s.phases), km=[round(w["km"]) for w in built.weeks],
                       race_date=race_day((goal or {}).get("date")))


# -- a plan read from Garmin --------------------------------------------------------------------

def _goal_race(plan: Mapping[str, Any]) -> dict[str, Any] | None:
    """The race the whole plan builds to: the goal among its races, or the next block's.

    The plan answer lists the races of the block running now; a marathon at
    the end of the block after it is only in that block's milestones.
    """
    goal = next((r for r in plan.get("races") or [] if r.get("tier") == "goal"), None)
    if goal:
        return goal
    for block in (plan.get("upcoming_plan"), plan.get("current_plan")):
        # A wedding or a holiday is never the goal race (is_event).
        marked = [m for m in (block or {}).get("milestones") or [] if m.get("date") and not is_event(m)]
        found = next((m for m in marked if m.get("tier") == "goal"), None) or (
            max(marked, key=lambda m: m["date"]) if marked else None)
        if found:
            return {"name": found.get("label"), "date": found["date"], "tier": "goal", "target": found.get("target")}
    return None


def _goal_event(plan: Mapping[str, Any]) -> dict[str, Any] | None:
    """The date the plan is for when it isn't a race (a wedding, a holiday): the last one marked."""
    found = [r for r in plan.get("races") or [] if r.get("tier") == EVENT_TIER and r.get("date")]
    for block in (plan.get("upcoming_plan"), plan.get("current_plan")):
        found += [{"name": m.get("label"), "date": m["date"], "tier": EVENT_TIER}
                  for m in (block or {}).get("milestones") or [] if m.get("date") and is_event(m)]
    return max(found, key=lambda r: str(r["date"]), default=None)


# A goal this many weeks after the plan's last week still belongs to it (a race the week after a
# rest week). Further out, the plan stops short of it: its weeks are the plan's own, and the goal is
# named as coming after it rather than drawn as empty weeks (Dec 17: an 8-week plan for a wedding 3
# weeks later read as 11 weeks in the app and 8 in the chat).
GOAL_WEEKS_AFTER = 1


def season_of(plan: Mapping[str, Any]) -> dict[str, Any] | None:
    """The block running now (or the next one, when none is), from its first week to its last or its race.

    A block is the workouts that carry one plan code. The block after it is a block of its own
    (Dec 30: joined onto the one before, a marathon block read "Week 7 · Bridge"): it is under
    "next", a season like this one, counted from its own week 1 with its own phases, races and goal.
    """
    current = plan.get("current_plan") or plan.get("upcoming_plan")
    following = plan.get("upcoming_plan") if plan.get("current_plan") else None
    if following and (current or {}).get("cut_short"):
        # Replaced part way (Dec 16): what is left of it is this week only. The plan is the
        # new block, counted from its own first week, not week 5 of the one it replaced.
        current, following = following, None
    starts = race_day((following or {}).get("starts"))
    if not starts:
        return _season(plan, current)

    def dated(rows: Any, later: bool) -> list[Any]:
        """The races on one side of the day the next block starts."""
        return [r for r in rows or [] if isinstance(r, Mapping) and (d := race_day(r.get("date"))) and (d >= starts) == later]

    # What a block builds to is its marked goal or the race it ends on, not a tune-up on the way to the next
    # block's race (that one is still a race of its own on the chart).
    ends = race_day(current.get("ends"))
    built_to = [m for m in dated(current.get("milestones"), False)
                if m.get("tier") == "goal" or is_event(m) or not ends or race_day(m["date"]) > ends - timedelta(days=7)]
    season = _season({**plan, "races": dated(plan.get("races"), False)}, {**current, "milestones": built_to})
    if not season:
        return None
    after = _season({"races": dated(plan.get("races"), True), "phase_map": following.get("phase_map") or {}}, following)
    season["next"] = after
    # What the next block is for, said as weeks past the end of this one, when this one has no goal of its own.
    target = (after["goal"] or after["event"]) if after else None
    day = race_day((target or {}).get("date"))
    if day and not (season["goal"] or season["event"] or season["after"]):
        season["after"] = {"name": target.get("name"), "date": day.isoformat(),
                           "weeks": (monday_of(day) - monday_of(season["last"])).days // 7,
                           "kind": "event" if target is after["event"] else "race"}
    return {**season, "blocks": [current, following]}


def _season(plan: Mapping[str, Any], current: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """One block, with the races and the phase line of `plan`."""
    plan = {"races": plan.get("races"), "phase_map": plan.get("phase_map"), "current_plan": current}
    first = race_day((current or {}).get("starts"))
    if not first:
        return None
    goal = _goal_race(plan)
    event = _goal_event(plan)
    if goal and event and race_day(event.get("date")) and race_day(goal.get("date")) \
            and race_day(event["date"]) < race_day(goal["date"]):
        event = None    # a race after it is what the plan builds to
    elif goal and event:
        goal = None     # a wedding after the plan's last race: the race is on the way, the date is the point
    target = goal or event
    sessions_end = max(d for d in (race_day(current.get("ends")), first) if d)
    last, after = sessions_end, None
    target_day = race_day((target or {}).get("date"))
    # The last day the plan was written to run to (its workouts' "Plan X: ..., start to end" line), when
    # known: only then is a goal weeks after it known to be past the plan, not past what the calendar read.
    written_end = race_day(current.get("planned_end"))
    if target_day:
        gap = (monday_of(target_day) - monday_of(max(sessions_end, written_end or sessions_end))).days // 7
        if gap <= GOAL_WEEKS_AFTER or not written_end:
            last = max(last, target_day)
        else:
            after = {"name": target.get("name"), "date": target_day.isoformat(), "weeks": gap,
                     "kind": "event" if target is event else "race"}
            goal = event = None
    first_monday = first - timedelta(days=first.weekday())
    total = ((last - timedelta(days=last.weekday())) - first_monday).days // 7 + 1
    # The calendar is read back as far as the longest plan Daash makes (server.PLAN_SCAN_BACK, 26 weeks), so for
    # those the first session read is the plan's own first. A plan made elsewhere that began earlier than that
    # can look as if it began at the first week read; its phase line, when it has one, names its real start:
    # when that is earlier, the plan begins there, so "week 20 of 25" is not "week 12 of 17" on any surface (the PWA's headline and week
    # titles count from here too, and from_garmin builds the same frame).
    own = race_day((plan.get("phase_map") or {}).get("starts"))
    if own and monday_of(own) < first_monday and (first_monday - monday_of(own)).days // 7 <= MAX_EARLIER:
        total += (first_monday - monday_of(own)).days // 7
        first_monday = monday_of(own)
    return {"first": first, "first_monday": first_monday, "last": last, "total": total, "goal": goal,
            # The date a plan with no goal race is for (a wedding), and a goal the plan stops short of.
            "event": event, "after": after, "phase_map": plan.get("phase_map"),
            "blocks": [current], "next": None}


def season_goal(season: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The race being trained for: this block's, or the next one's when this one has none."""
    goal = (season or {}).get("goal")
    return goal or (season_goal(season["next"]) if (season or {}).get("next") and not season.get("event") else None)


def season_end(season: Mapping[str, Any]) -> date:
    """The last day of what is planned: the next block's, when there is one."""
    return max(season["last"], season_end(season["next"])) if season.get("next") else season["last"]


def season_week(season: Mapping[str, Any] | None, monday: date) -> int | None:
    """A week's number in its own block, counted from the block's first Monday."""
    if not season:
        return None
    n = (monday - season["first_monday"]).days // 7 + 1
    return n if 1 <= n <= season["total"] else season_week(season.get("next"), monday)


def _labels_from_map(phase_map: Mapping[str, Any] | None, first_monday: date, m: int) -> list[str | None]:
    """The plan's own "Phases: Base 1-8 | Build 9-17" line, counted from the plan's own start and
    shifted onto the season's weeks."""
    out: list[str | None] = [None] * m
    start = race_day((phase_map or {}).get("starts"))
    if not start:
        return out
    shift = (monday_of(start) - first_monday).days // 7
    for p in (phase_map or {}).get("phases") or []:
        try:
            lo, hi, label = int(p["from_week"]), int(p["to_week"]), p.get("label")
        except (KeyError, TypeError, ValueError):
            continue
        for n in range(lo, hi + 1):
            k = n + shift
            if label and 1 <= k <= m:
                out[k - 1] = str(label)
    return out


def _labels_from_bands(raw_plan: Mapping[str, Any], first_monday: date, m: int) -> list[str | None]:
    """The calendar's own phase bands (get_plan's `phases`), which count weeks from the first week of
    the calendar window that was read, not from the plan's start: each band's weeks are laid on their
    real Mondays through the weeks' own numbers and dates, then onto the season's weeks."""
    out: list[str | None] = [None] * m
    anchor = next((w for w in raw_plan.get("weeks") or []
                   if isinstance(w, Mapping) and w.get("week") and race_day(w.get("starts"))), None)
    if not anchor:
        return out
    week_one = monday_of(race_day(anchor["starts"])) - timedelta(weeks=int(anchor["week"]) - 1)
    for p in raw_plan.get("phases") or []:
        if not isinstance(p, Mapping) or not p.get("label"):
            continue
        try:
            lo, hi = int(p["from_week"]), int(p["to_week"])
        except (KeyError, TypeError, ValueError):
            continue
        for n in range(lo, hi + 1):
            k = (week_one + timedelta(weeks=n - 1) - first_monday).days // 7 + 1
            if 1 <= k <= m:
                out[k - 1] = str(p["label"])
    return out


def _labels_from_sessions(weeks: Sequence[Mapping[str, Any]], first_monday: date, m: int) -> list[str | None]:
    out: list[str | None] = [None] * m
    for w in weeks:
        d = race_day(w.get("starts"))
        k = (monday_of(d) - first_monday).days // 7 + 1 if d else 0
        if not 1 <= k <= m:
            continue
        counts: dict[str, int] = {}
        for s in w.get("sessions") or []:
            if s.get("phase"):
                counts[str(s["phase"])] = counts.get(str(s["phase"]), 0) + 1
        if counts:
            out[k - 1] = max(counts, key=lambda x: counts[x])
    return out


def from_garmin(raw_plan: Mapping[str, Any], season: Mapping[str, Any] | None = None) -> PlanFrame | None:
    """A plan read from the Garmin calendar, from what get_plan already returned (no new read).

    A week's label, in order of trust: the plan's own phase line (raw_plan["phase_map"]), the calendar's
    bands (raw_plan["phases"], laid on their real Mondays), the phase its sessions carry, then the
    weeks around it: the label before carries forward, then the one
    after back. A label that would return after a different one is dropped ("plans don't go back a
    phase", the rule the calendar's own bands use). With a dated race, the race week is Taper. A
    plan whose workouts name no phase has none: every week's phase is None.
    Distances come from each week's planned_km, None where the week was not read (never guessed).
    The frame starts at the first week read, or at the plan's own start when its phase line names an
    earlier one (the calendar read reaches back 26 weeks, the longest plan Daash makes).
    """
    season = season or season_of(raw_plan)
    if not season:
        return None
    m, first = int(season["total"]), season["first_monday"]
    # A block's own phase line only: another block's weeks and phases are never laid on this one's.
    phase_map = raw_plan.get("phase_map") if season.get("phase_map") is None else season["phase_map"]
    # The calendar is read back 26 weeks (server.PLAN_SCAN_BACK), so a plan Daash made always has its first week
    # read; one made elsewhere that is longer is counted from the first week read unless its phase line names an
    # earlier start, and then the frame begins there, so "week 20 of 25" is not "week 12 of 17".
    own = race_day((phase_map or {}).get("starts"))
    if own and monday_of(own) < first and (first - monday_of(own)).days // 7 <= MAX_EARLIER:
        m += (first - monday_of(own)).days // 7
        first = monday_of(own)
    raw_weeks = [w for w in raw_plan.get("weeks") or [] if isinstance(w, Mapping)]
    mapped = _labels_from_map(phase_map, first, m)
    banded = _labels_from_bands(raw_plan, first, m)
    seen_on = _labels_from_sessions(raw_weeks, first, m)
    labels: list[str | None] = [a or b or c for a, b, c in zip(mapped, banded, seen_on)]
    # Plans don't go back a phase: a label returning after another is a reused workout's.
    kept: list[str] = []
    for i, label in enumerate(labels):
        if label is None:
            continue
        if label in kept and kept[-1] != label:
            labels[i] = None
        elif not kept or kept[-1] != label:
            kept.append(label)
    for i in range(1, m):
        labels[i] = labels[i] or labels[i - 1]
    for i in range(m - 2, -1, -1):
        labels[i] = labels[i] or labels[i + 1]
    race = race_day((season.get("goal") or {}).get("date"))
    if race and any(labels) and monday_of(race) == first + timedelta(weeks=m - 1) and labels[-1] != "Taper":
        labels[-1] = "Taper"
    km: list[float | None] = [None] * m
    for w in raw_weeks:
        d = race_day(w.get("starts"))
        k = (monday_of(d) - first).days // 7 + 1 if d else 0
        if 1 <= k <= m and not w.get("unread"):
            km[k - 1] = float(w.get("planned_km") or 0)
    following = from_garmin(raw_plan, season["next"]) if season.get("next") else None
    return replace(build_frame(start=first, phases=labels, km=km, race_date=race), following=following)
