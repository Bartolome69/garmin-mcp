"""The coach's take on a run: the line or two under its verdict, on Today and on the run's page.

Until Dec 28 each app wrote its own, from the same few facts: one figure and one sentence that was the same for
every run of a kind ("Runs like this build your aerobic base..."). Now the server writes it once and both apps draw it.

A take is one thing the run showed that its verdict and figures don't say, with the numbers behind it, then what to
do about it, tied to the next run on the plan when that is close. It is by rule, with no model call. With nothing
worth saying there is no take: an empty line beats a filler one.

It never gives a cause for what a body did, nothing medical, and only numbers the run's analysis holds. Whole runs
of an easy or steady kind are read early against late, their first kilometre left out, as heart rate is still
rising then. Runs only: a ride, a swim or a strength session has no take.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from . import run_view, units
from .analysis import pace

HARD = ("threshold", "sub", "intervals")
# Splits needed to read early against late: the first is left out when there are more than this.
MIN_SPLITS = 5
# Seconds per km (scaled for miles) within which early and late running is one pace, and past which it moved.
SAME_PACE_S, MOVED_PACE_S = 5, 8
# Splits further apart than this, quickest to slowest, are not one steady run.
UNEVEN_S = 60
# Heart rate early against late, bpm: steady up to the first, climbing from the second.
STEADY_BPM, CLIMB_BPM = 3, 7
# More than this share of the run over the easy range is a run that wasn't easy (run_view.EFFORT_OVER_SHARE).
OVER_SHARE = run_view.EFFORT_OVER_SHARE
# "Your longest run in N weeks" is said from this many weeks.
LONGEST_WEEKS = 3
# A next session this many days off or fewer is part of the advice.
SOON_DAYS = 2


def _secs(text: Any) -> int | None:
    try:
        m, s = str(text).split(":")
        return int(m) * 60 + int(s)
    except ValueError:
        return None


def _is_run(row: Mapping[str, Any]) -> bool:
    return (row.get("kind") or row.get("sport") or "run") == "run"


# -- what surrounds the run, from the plan --------------------------------------------------

def next_run(sessions: Sequence[Mapping[str, Any]], run_day: date, today: date) -> dict[str, Any] | None:
    """The next planned run when it is within SOON_DAYS and this run is today's: {name, type, days}.
    An older run's "tomorrow" has been and gone, so it gets none."""
    if run_day != today:
        return None
    ahead = []
    for s in sessions:
        if s.get("status") != "ahead" or s.get("optional") or not _is_run(s) or not s.get("date"):
            continue
        days = (date.fromisoformat(str(s["date"])[:10]) - today).days
        if 0 < days <= SOON_DAYS:
            ahead.append((days, s.get("type") not in (*HARD, "race", "long"), s))
    if not ahead:
        return None
    days, _, found = min(ahead, key=lambda x: x[:2])
    return {"name": found.get("name"), "type": found.get("type"), "days": days}


def longest_in(plan: Mapping[str, Any], run_day: date, km: float, activity_id: Any) -> dict[str, Any] | None:
    """{weeks, more}: how long since a run this far, from the plan's weeks (runs that weren't planned are in them
    too). more: no run in them was as far, so it is at least that long. None under LONGEST_WEEKS."""
    seen: list[tuple[date, float]] = []
    for week in plan.get("weeks") or []:
        for r in [*(week.get("sessions") or []), *(week.get("extra") or [])]:
            when, far = str(r.get("done_on") or r.get("date") or "")[:10], r.get("actual_km")
            if when and far and _is_run(r) and str(r.get("activity_id")) != str(activity_id):
                seen.append((date.fromisoformat(when), float(far)))
    earlier = [(d, far) for d, far in seen if d < run_day]
    if not earlier:
        return None
    as_far = [d for d, far in earlier if far >= km - 0.1]
    since = max(as_far) if as_far else min(d for d, _ in earlier)
    weeks = (run_day - since) // timedelta(weeks=1)
    return {"weeks": weeks, "more": not as_far} if weeks >= LONGEST_WEEKS else None


# -- the run, early against late -----------------------------------------------------------

def early_late(splits: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """The run's first and second half by split: pace (s) and heart rate of each, in the person's unit."""
    rows = [(s["seconds"], _secs(s.get("pace")), s.get("hr")) for s in splits or []
            if s.get("seconds") and not (s.get("rest") or s.get("strides") or s.get("partial")) and _secs(s.get("pace"))]
    paces = sorted(p for _, p, _ in rows)[1:-1]  # one quick or slow split doesn't make a run uneven
    if paces and paces[-1] - paces[0] > UNEVEN_S * units.per():
        return None  # reps, stops or big hills: not one steady run
    if len(rows) > MIN_SPLITS:
        rows = rows[1:]
    if len(rows) < MIN_SPLITS:
        return None
    half = len(rows) // 2

    def side(part: Sequence[tuple[Any, ...]]) -> tuple[int, int | None]:
        beats = [(h, s) for s, _, h in part if h]
        hr = round(sum(h * s for h, s in beats) / sum(s for _, s in beats)) if len(beats) == len(part) else None
        return round(sum(p for _, p, _ in part) / len(part)), hr

    (p1, h1), (p2, h2) = side(rows[:half]), side(rows[-half:])
    if not (h1 and h2):
        h1 = h2 = None
    return {"p1": p1, "p2": p2, "h1": h1, "h2": h2, "dp": p2 - p1, "dh": h2 - h1 if h1 and h2 else None}


def _over_share(splits: Sequence[Mapping[str, Any]], hi: float) -> float:
    beats = [(s["hr"], s["seconds"]) for s in splits or [] if s.get("hr") and s.get("seconds") and not s.get("rest")]
    total = sum(s for _, s in beats)
    return sum(s for h, s in beats if h > hi + 1) / total if total else 0.0


# -- the sentences ---------------------------------------------------------------------------

def _when(days: int, today: date) -> str:
    return "tomorrow" if days == 1 else "on " + (today + timedelta(days=days)).strftime("%A")


def _then(nxt: Mapping[str, Any] | None, today: date, *, hard: bool) -> str | None:
    """What the next run asks of the days before it. hard: this run was a hard, long or too-quick one."""
    if not nxt:
        return None
    soon_hard = nxt["type"] in (*HARD, "long", "race")
    when = _when(nxt["days"], today)
    if hard and nxt["days"] == 1:
        if soon_hard:
            return f"{nxt['name']} is tomorrow, so move it back a day if your legs are still heavy."
        return "Tomorrow’s run is easy: keep it that way."
    if soon_hard and nxt["type"] != "race":
        return f"Take it gently until {nxt['name']} {when}." if hard else f"You should be fresh for {nxt['name']} {when}."
    return None


def _trend(steady: Mapping[str, Any] | None, then: Mapping[str, Any] | None, trend: Mapping[str, Any] | None) -> str | None:
    """Today's easy running against a month ago: how far apart, and what it means. The pace itself is on the card."""
    if not (steady and then and trend and steady.get("hr") and then.get("hr")):
        return None
    way, per, unit = trend.get("direction"), units.per(), units.unit()
    if way == "level":
        return "Level with your easy runs a month ago, on pace and on heart rate."
    if way not in ("better", "worse"):
        return None
    dp = round(steady["p"] * per) - round(then["p"] * per)
    dh = steady["hr"] - then["hr"]
    speed = f"{abs(dp)} s/{unit} {'quicker than' if dp < 0 else 'slower than'}" if abs(dp) >= 3 * per else "The same pace as"
    beats = f"with heart rate {abs(dh)} bpm {'lower' if dh < 0 else 'higher'}" if abs(dh) >= run_view.COMPARE_HR_BPM else "at the same heart rate"
    lead = f"{speed} your easy runs a month ago, {beats}."
    return f"{lead} The easy running is paying off." if way == "better" else \
        f"{lead} One run proves little, but ease back if the next few look the same."


def _easy(d: Mapping[str, Any], facts: Mapping[str, Any]) -> tuple[list[str], bool]:
    """(the sentences, whether to go easy after it) for an easy, recovery, long or other steady run."""
    long_run, per, unit = facts["kind"] == "long", units.per(), units.unit()
    easy = d.get("view") == "easy" and not long_run
    figures = facts.get("figures") or {}
    if figures.get("part"):
        # A long run with a quicker stretch is meant to change pace and heart rate: only the stretch is read.
        return _finish(d, figures), True
    halves = early_late(d.get("splits") or [])
    band = (d.get("chart") or {}).get("band") or {}
    hi = band.get("hi") if band.get("kind") == "hr" else None
    same, moved = SAME_PACE_S * per, MOVED_PACE_S * per
    dp, dh = (halves["dp"], halves["dh"]) if halves else (0, None)
    clocks = (pace(halves["p1"]), pace(halves["p2"])) if halves else ("", "")

    if d.get("easy_check") or (hi and _over_share(d.get("splits") or [], hi) > OVER_SHARE):
        out = []
        if halves and dh is not None and dp <= -moved and dh > STEADY_BPM:
            out.append(f"You sped up from {clocks[0]} to {clocks[1]} /{unit}, and heart rate went from {halves['h1']} to {halves['h2']}.")
        elif halves and dh is not None and abs(dp) <= same and dh >= CLIMB_BPM:
            out.append(f"The pace stayed the same, but heart rate climbed from {halves['h1']} to {halves['h2']}.")
        lead = "Long runs work best kept easy" if long_run else "Easy days work when they stay easy"
        out.append(f"{lead}: next time, slow down as soon as heart rate passes {hi}, whatever the pace says."
                   if hi else f"{lead}: next time, slow down until you could hold a conversation.")
        return out, True

    # A run well short of its session (the status line has the figures: "14.5 of 23 km").
    if ((d.get("effect") or {}).get("short") or {}).get("text"):
        return ["Distance is the point of a long run, so protect the next one. Don’t add what’s missing to another day." if long_run else
                "Cutting an easy run short costs you little. Don’t add what’s missing to another day."], long_run

    # A run that got harder as it went is said before anything good.
    if halves and dh is not None and abs(dp) <= same and dh >= CLIMB_BPM:
        return [f"Heart rate climbed from {halves['h1']} early on to {halves['h2']} late at the same pace, so it got harder as it went.",
                f"Start the next {'long run' if long_run else 'easy run' if easy else 'one like it'} a touch slower."], True
    if halves and dp >= moved:
        rose = f" while heart rate rose from {halves['h1']} to {halves['h2']}" if dh is not None and dh > STEADY_BPM else ""
        return [f"You slowed from {clocks[0]} to {clocks[1]} /{unit}{rose}. If that wasn’t the hills, set off slower next time."], True

    good = []
    if halves and dh is not None and abs(dp) <= same and abs(dh) <= STEADY_BPM:
        beats = f"at {halves['h1']}" if dh == 0 else f"steady, {halves['h1']} early on and {halves['h2']} late"
        good.append(f"Heart rate held {beats}, at the same pace. "
                    + ("That’s endurance you can use on race day." if long_run else
                       "That’s an easy run done right." if easy else "An even, controlled run."))
    elif halves and dh is not None and dp <= -moved:
        good.append(f"You went from {clocks[0]} to {clocks[1]} /{unit} for only {dh} bpm more. That’s good control." if 0 < dh <= STEADY_BPM else
                    f"You went from {clocks[0]} to {clocks[1]} /{unit} with no rise in heart rate. That’s good control." if dh <= 0 else
                    f"You built into it, from {clocks[0]} at {halves['h1']} bpm to {clocks[1]} at {halves['h2']}. That’s the right way round.")
    trend = _trend(figures.get("steady"), facts.get("then"), d.get("easy_trend"))
    if trend:
        way = d["easy_trend"]["direction"]
        if way == "worse":
            return [trend], True
        good = good if way == "level" and good else [*good, trend]
    # Two good things to say: which one leads changes from run to run, so the same words don't come every day.
    said = [good[facts["turn"] % len(good)]] if good else []
    longest = facts.get("longest")
    if longest:
        said.insert(0, f"Your longest run in {'at least ' if longest['more'] else ''}{longest['weeks']} weeks.")
    return said, long_run


def _finish(d: Mapping[str, Any], figures: Mapping[str, Any]) -> list[str]:
    """A long run's quicker stretch: against the last one like it, else what it was run on the back of."""
    against = _against(d.get("compare"))
    if against:
        return [against]
    steady = figures.get("steady") or {}
    if not steady.get("km") or any(r.get("soft") for r in d.get("planned_and_run") or []):
        return []
    per, unit = units.per(), units.unit()
    return [f"{round(figures['km'] / per, 1):g} {unit} at {pace(figures['p'] * per)} /{unit} after {round(steady['km'] / per, 1):g} {unit} "
            "of easy running. Holding pace on tired legs is what counts late in a race."]


def _against(compare: Mapping[str, Any] | None) -> str | None:
    """This session against the last of its kind, when the two are like for like and it says something."""
    c = compare or {}
    now, was, day = c.get("this") or {}, c.get("before") or {}, c.get("day_text")
    if c.get("note") or not day or not now.get("pace") or not was.get("pace"):
        return None
    way, beats = c.get("pace"), c.get("hr")
    a = now["pace"] + (f" at {now['hr']} bpm" if now.get("hr") else "")
    b = was["pace"] + (f" at {was['hr']}" if was.get("hr") else "")
    if (way == "quicker" and beats in ("lower", "same")) or (way == "same" and beats == "lower"):
        what = "More speed for the same effort or less" if way == "quicker" else "The same speed for less effort"
        return f"{what} than on {day}: {a}, against {b}. That’s real progress."
    if way == "slower" and beats in ("higher", "same"):
        return f"Harder work than on {day}: {a}, against {b}. One session proves little, so judge it on the next."
    return None


def _reps(d: Mapping[str, Any], facts: Mapping[str, Any]) -> list[str]:
    """A session of reps: how they were run against each other and the range, and what to change."""
    rows = [r for r in d.get("planned_and_run") or [] if r.get("rep") and r.get("kind") == "interval"]
    ran = [r for r in rows if r.get("pace")]
    if len(ran) < 2:
        return []
    told = {i["kind"]: i for i in d.get("insights") or []}
    quick, slow = [r for r in ran if r.get("miss") == "quick"], [r for r in ran if r.get("miss") == "slow"]
    first, last, target = ran[0], ran[-1], str(ran[0].get("target") or "")
    paced = "–" in target and ":" in target
    ends = target.split("–") if paced else ["", ""]
    slow_end = f" ({ends[1]})" if paced else ""

    if (d.get("completion") or {}).get("status") == "partial":
        lead = f"The reps had slipped from {first['pace']} to {last['pace']} by the time you stopped." if "fade" in told else None
        return [x for x in (lead, "Don’t make up the missing work another day: pick the plan up at the next run.") if x]
    if len(quick) * 2 >= len(ran):
        return [f"{len(quick)} of {len(ran)} reps were quicker than the range"
                + (f" of {target}" if paced else "") + ". Running under it makes the session harder, not better, so hold back next time."]
    if len(slow) * 2 >= len(ran):
        return [f"{len(slow)} of {len(ran)} reps were slower than the range" + (f" of {target}" if paced else "")
                + ". One session is no pattern. If the next goes the same way, the target needs easing."]
    if "opening" in told:
        others = [p for p in (_secs(r["pace"]) for r in ran[1:]) if p]
        return [f"You went out too fast: rep {first['rep']} at {first['pace']}, the rest around {pace(sum(others) / len(others))}.",
                f"Next time open at the slow end of the range{slow_end} and make the last rep the quickest."]
    if "fade" in told:
        return [f"The reps slipped from {first['pace']} to {last['pace']}.",
                f"Next time open at the slow end of the range{slow_end} and try to finish quickest."]
    against = _against(d.get("compare"))
    if against:
        return [against]
    if "drift" in told and last.get("hr"):
        return [f"The pace held but cost more by the end: heart rate was {last['hr']} on rep {last['rep']}, up from {first['hr']} on rep {first['rep']}."
                if first.get("hr") else f"The pace held but cost more by the end: heart rate was {last['hr']} on rep {last['rep']}.",
                "That’s enough work at this pace, so don’t go quicker next time."]
    if "evenness" in told:
        spread = f"{first['pace']} on the first rep and {last['pace']} on the last"
        return [f"Well judged: {spread}" + (", with heart rate steady too." if first.get("hr") and last.get("hr") else ".")
                + " Keep this pace next time."]
    return []


def _first(text: Any) -> str | None:
    """The first sentence of the server's own words ("4.5 km" is not the end of one)."""
    words = str(text or "").strip()
    for i, ch in enumerate(words):
        if ch in ".?" and (i + 1 == len(words) or words[i + 1].isspace()):
            return words[:i + 1]
    return None


def take(d: Mapping[str, Any], *, kind: str | None, figures: Mapping[str, Any] | None = None,
         then: Mapping[str, Any] | None = None, nxt: Mapping[str, Any] | None = None,
         longest: Mapping[str, Any] | None = None, today: date | None = None, turn: int = 0) -> str | None:
    """The coach's take on one run, or None with nothing worth saying.

    d is the run screen's answer (run_detail.payload); figures and then are what its comparisons were made from,
    nxt is next_run's answer and longest longest_in's. turn picks between two equally good things to say."""
    today = today or date.today()
    if d.get("race"):
        # How it unfolded and the recovery note: the race card's own words (race_result.py).
        race = d["race"]
        said = [_first((race.get("story") or {}).get("text")), _first((race.get("recovery") or {}).get("text"))]
        return " ".join(s for s in said if s) or None
    facts = {"kind": kind, "figures": figures, "then": then, "longest": longest, "turn": turn}
    if d.get("view") == "easy":
        said, hard = _easy(d, facts)
    elif d.get("view") == "steps":
        said, hard = _reps(d, facts), True
    else:
        # Not on the plan, or its laps didn't line up with it: only what came of a steady run.
        said, hard = ([], True) if kind in HARD else _easy(d, facts)
        nxt = nxt if hard else None  # how hard it was isn't known, so nothing is said of being fresh
    after = _then(nxt, today, hard=hard)
    # Two parts at most say what the run showed and what to do; the next run is the third only when they are short.
    if after and (len(said) < 2 or hard and len(" ".join(said)) < 130):
        said = [*said, after]
    return " ".join(said) or None
