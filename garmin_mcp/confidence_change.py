"""What changed in Goal confidence this week, and what in the training moved it. Pure: no reads, no clock, no model.

Last week isn't remembered, it's worked out again: the same race, goal, plan and engine, with only the runs there were
seven days ago. So a goal changed on Tuesday, or a new version of the engine, never shows up as a change in training,
and someone who opens the screen for the first time has a last week too. Garmin's own prediction is held still.

A race or hard run is only named as the reason when leaving it out takes most of the change away. Small moves are called no change,
and a change nothing stands out behind says so.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Mapping

from . import goal_confidence as gc

STILL = 0.006           # an estimate that moved less than this hasn't (a minute over 2:45, well inside any range shown)
SCORE_STILL = 3         # nor readiness by less than this: it's shown in twos, so two points can be rounding
FACTOR_MOVED = 2.0      # points a factor moves before it's worth a line
REASONS = 3
RUNS_TRIED = 3          # hard runs left out in turn to see which one moved the estimate
CLOSER = "Week closer"
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def since_last_week(answer: Mapping[str, Any], facts: Mapping[str, Any], inputs: Mapping[str, Any]) -> dict[str, Any] | None:
    """{line, score_line, week, reasons: [{key, title, way: up|down|same, label, text}]}, or None when there's no score to compare.

    inputs: what gave this answer (goal_confidence.assess). facts: what it filled in.
    """
    if answer.get("state") != "ok" or not facts:
        return None
    today: date = inputs["today"]
    then = today - timedelta(days=7)
    rows = list(inputs.get("activities") or [])
    old_rows = [r for r in rows if (_day(r) or today) <= then]
    was_facts: dict[str, Any] = {}
    was = gc.assess(**{**inputs, "today": then, "activities": old_rows, "previous": None}, facts=was_facts)
    fresh = [r for r in facts["runs"] if 0 <= (today - r["date"]).days < 7]
    week = _week_line(fresh)
    if was["state"] != "ok":
        return {"line": "This is the first week with enough running to judge.", "score_line": None, "week": week, "reasons": []}

    now_e, was_e = answer["estimate"], was["estimate"]
    moved = (was_e["seconds"] - now_e["seconds"]) / was_e["seconds"] if now_e and was_e else 0.0     # positive = quicker
    if abs(moved) < STILL:
        moved = 0.0
    score = answer["score"] - was["score"]
    if abs(score) < SCORE_STILL:
        score = 0
    reasons = []
    if moved and now_e["basis"] != was_e["basis"]:
        reasons.append(_reason("reading", "How it's read", "same", _BASIS[now_e["basis"]]))
    elif moved:
        reasons += _effort(answer, facts, inputs, fresh, then, was_e["seconds"], moved)
    reasons += _factors(facts, was_facts, fresh, today)
    if moved < 0 and not any(r["way"] == "down" for r in reasons) and now_e["basis"] == was_e["basis"] \
            and not any(r["race"] or r["hard"] for r in fresh) and now_e["basis"] in ("races", "hard"):
        reasons.append(_reason("pace", "Race pace", "down", "No race or hard run in the last seven days, and older ones count for less as they age."))
    if score < 0 and not moved and facts["gap"] and was_facts["gap"] and not any(r["way"] == "down" for r in reasons) \
            and gc._gap_score(facts["gap"]["asked"]) <= gc._gap_score(was_facts["gap"]["asked"]) - FACTOR_MOVED:
        reasons.append(_reason("time", "Time left", "down", "There's a week less to close the same gap to your goal.", CLOSER))
    if (moved or score) and not any(r["way"] == ("up" if (moved or score) > 0 else "down") or r["key"] == "reading" for r in reasons):
        what = "single run" if moved else "one part of your training"
        reasons.insert(0, _reason("drift", "Overall", "same", f"No {what} stands out. It's the last few weeks taken together."))
    if facts["taper"] and not any(r["way"] == "down" for r in reasons):
        reasons.append(_reason("taper", "Taper", "same", "Running less is the point of these last weeks. It isn't counted against you."))
    return {"line": _line(answer, was, moved, score), "score_line": _score_line(answer, was, score), "week": week,
            "reasons": reasons[:REASONS]}


_BASIS = {
    "races": "There's now a race or race-pace effort to go by. This is mostly a better reading, not a week's gain or loss in fitness.",
    "heart": "Your pace and heart rate in training now give a better reading. That isn't a week's gain or loss in fitness.",
    "hard": "It's read from your hard sessions now. That isn't a week's gain or loss in fitness.",
    "easy": "With no recent race or hard run to go by, it's read from your easy pace alone, so it's a rougher guide.",
}


def _day(row: Mapping[str, Any]) -> date | None:
    return gc._day(row.get("startTimeLocal") or row.get("start_local") or row.get("date"))


def _is(row: Mapping[str, Any], run: Mapping[str, Any]) -> bool:
    """Whether a raw activity is this cleaned run."""
    aid = row.get("activityId", row.get("activity_id", row.get("id")))
    return run["id"] is not None and aid is not None and str(aid) == run["id"]


def _when(day: date, today: date) -> str:
    return "Today" if day == today else WEEKDAYS[day.weekday()]


def _reason(key: str, title: str, way: str, text: str, label: str | None = None) -> dict[str, str]:
    """way: which way it moved readiness. label: the word beside it, when Up or Down would say they did something."""
    return {"key": key, "title": title, "way": way, "label": {"up": "Up", "down": "Down", "same": ""}[way] if label is None else label, "text": text}


def _line(answer: Mapping[str, Any], was: Mapping[str, Any], moved: float, score: int) -> str:
    now_e, was_e = answer["estimate"], was["estimate"]
    if not now_e or not was_e:
        return (f"Readiness is {answer['score']}, about the same as a week ago." if not score else
                f"Readiness is {'up' if score > 0 else 'down'} from {was['score']} to {answer['score']} on a week ago.")
    words, size = gc._gap_words(was_e, now_e["seconds"])
    if not moved or not size:
        return f"Your estimate is about the same as a week ago, at {now_e['said']}."
    return f"Your estimate is {words} {'quicker' if size > 0 else 'slower'} than a week ago: {was_e['said']} then, {now_e['said']} now."


def _score_line(answer: Mapping[str, Any], was: Mapping[str, Any], score: int) -> str | None:
    if not answer["estimate"] or not was["estimate"]:
        return None         # the line already says it
    return (f"Readiness is {'up' if score > 0 else 'down'} from {was['score']} to {answer['score']}." if score
            else f"Readiness has held at about {answer['score']}.")


def _week_line(fresh: list[Mapping[str, Any]]) -> str:
    if not fresh:
        return "No runs in the last seven days."
    total, longest = gc._k(sum(r["km"] for r in fresh)), gc._k(max(r["km"] for r in fresh))
    if len(fresh) == 1:
        return f"One run in the last seven days, {total} km."
    return f"{len(fresh)} runs in the last seven days, {total} km in all. The longest was {longest} km."


def _effort(answer: Mapping[str, Any], facts: Mapping[str, Any], inputs: Mapping[str, Any], fresh: list[Mapping[str, Any]], then: date,
            before: float, moved: float) -> list[dict[str, str]]:
    """The race or hard run this week that moved the estimate, found by leaving each one out."""
    today = inputs["today"]
    tried = sorted((r for r in fresh if r["race"] or r["hard"]), key=lambda r: (not r["race"], -r["km"]))[:RUNS_TRIED]
    best, share = None, 0.0
    for run in tried:
        rest = [r for r in inputs["activities"] if not _is(r, run)]
        without = gc.assess(**{**inputs, "activities": rest, "previous": None})
        if without["state"] != "ok" or not without["estimate"]:
            continue
        # How much of the week's move goes away without this run.
        given = (without["estimate"]["seconds"] - answer["estimate"]["seconds"]) / before / moved
        if given > share:
            best, share = run, given
    if best is None or share < 0.5:
        return []
    when, km = _when(best["date"], today), gc._k(best["km"])
    kind = f"{km} km race" if best["race"] else f"{km} km hard run"
    return [_reason("pace", "Race pace", "up" if moved > 0 else "down",
                    f"{when}'s {kind} was {'quicker' if moved > 0 else 'slower'} than your earlier runs pointed to.")]


def _factors(now: Mapping[str, Any], was: Mapping[str, Any], fresh: list[Mapping[str, Any]], today: date) -> list[dict[str, str]]:
    """The other factors that moved, the ones that count most first. Only where there's a plain fact behind it."""
    found = []
    for key, f in now["factors"].items():
        old = was["factors"].get(key)
        if not old:
            continue
        size = abs(f["score"] - old["score"])
        # A new longest run is news even when long runs were already as good as they score.
        further = key == "endurance" and f["score"] >= old["score"] and f["longest"] >= old["longest"] + 0.5
        if size < FACTOR_MOVED and not further:
            continue
        way = "up" if further or f["score"] > old["score"] else "down"
        text = _WORDS[key](f, old, way == "up", fresh, today) if key in _WORDS else None
        if text:
            label = CLOSER if text.startswith("With the race a week closer") else None
            found.append((max(size, FACTOR_MOVED) * now["weights"][key], _reason(key, gc.TITLES[key], way, text, label)))
    return [r for _, r in sorted(found, key=lambda x: -x[0])]


def _endurance(f: Mapping[str, Any], old: Mapping[str, Any], up: bool, fresh: list[Mapping[str, Any]], today: date) -> str | None:
    top = max(fresh, key=lambda r: r["km"], default=None)
    if up and top and top["km"] >= 0.8 * f["longest"]:
        said = f"{_when(top['date'], today)}'s {gc._k(top['km'])} km"
        return (f"{said} is your longest run in the last {gc.LONG_WEEKS} weeks." if f["longest"] > old["longest"] and top["km"] >= f["longest"] - 0.05
                else f"{said} adds to your long runs.")
    if not up and gc._k(f["longest"]) < gc._k(old["longest"]):
        return (f"Your {gc._k(old['longest'])} km run is more than {gc.LONG_WEEKS} weeks back now, "
                f"so the longest that counts is {gc._k(f['longest'])} km.")
    if not up and f["want"] > old["want"] + 0.3:
        return f"With the race a week closer, a long run of about {gc._k(f['want'])} km is typical by now."
    return None


def _volume(f: Mapping[str, Any], old: Mapping[str, Any], up: bool, *_: Any) -> str | None:
    a, b = gc._k(old["avg"]), gc._k(f["avg"])
    if a != b and (b > a) == up:
        return f"Your average week has gone from {a} km to {b} km."
    if f.get("share") and old.get("share"):
        a, b = round(100 * old["share"]), round(100 * f["share"])
        if a != b and (b > a) == up:
            return f"You've run {b}% of your planned distance lately, against {a}% a week ago."
    if not up and f["low"] > old["low"] + 0.5:
        return f"With the race a week closer, about {gc._k(f['low'])} km a week is typical by now."
    return None


def _consistency(f: Mapping[str, Any], old: Mapping[str, Any], up: bool, *_: Any) -> str | None:
    if "planned" in f and "planned" in old and (f["done"], f["planned"]) != (old["done"], old["planned"]):
        return f"{f['done']} of {f['planned']} planned sessions done in the last four weeks. A week ago it was {old['done']} of {old['planned']}."
    if "regular" in f and "regular" in old and f["regular"] != old["regular"] and (f["regular"] > old["regular"]) == up:
        return f"{f['regular']} of the last {f['weeks']} weeks had three or more running days. A week ago it was {old['regular']} of {old['weeks']}."
    return None


def _quality(f: Mapping[str, Any], old: Mapping[str, Any], up: bool, *_: Any) -> str | None:
    if (f["covered"], f["total"]) != (old["covered"], old["total"]) and (f["covered"] / f["total"] > old["covered"] / old["total"]) == up:
        return f"{f['covered']} of {f['total']} key sessions covered their distance. A week ago it was {old['covered']} of {old['total']}."
    return None


def _efficiency(f: Mapping[str, Any], old: Mapping[str, Any], up: bool, *_: Any) -> str | None:
    if up and f["change"] >= 0.01:
        return "Your easy runs are getting quicker at the same heart rate."
    if not up and f["change"] <= -0.015:
        return "Your easy runs are a little slower at the same heart rate. Heat or tiredness can do that."
    return None


_WORDS = {"endurance": _endurance, "volume": _volume, "consistency": _consistency, "quality": _quality, "efficiency": _efficiency}
