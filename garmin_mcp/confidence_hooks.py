"""The line under each locked row of Goal confidence on Free: one figure of the runner's own, and what it stands against.

Worked out here because nothing else a locked row stands for leaves the server (pro.confidence_teaser). Each says where
they are, never what to do about it, which is what Pro has. A row with nothing of theirs to say is left out, and then says
in a plain line what it covers.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any, Mapping

from . import confidence_benchmarks as benchmarks
from . import goal_confidence as gc

WEEKS = 4                       # "lately", for a longest run and for tempos
TEMPO = re.compile(r"\b(tempo|threshold|sub[- ]?t)\b|템포|역치", re.I)
TEMPO_FAR = 60                  # s/km: a whole run this much off goal pace was mostly something else


def made(answer: Mapping[str, Any], facts: Mapping[str, Any]) -> dict[str, str]:
    """{pace, endurance, actions}: each there only when it has something of theirs in it. facts: what assess() filled in."""
    if answer.get("state") != "ok" or not facts:
        return {}
    found = {"pace": _pace(answer, facts), "endurance": _endurance(answer, facts), "actions": _actions(answer, facts)}
    return {k: v for k, v in found.items() if v}


def _lately(facts: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [r for r in facts["runs"] if 0 <= (facts["today"] - r["date"]).days < 7 * WEEKS]


def _against(pace: float, goal: float) -> str:
    off = int(round(pace)) - int(round(goal))
    return "right around goal pace" if abs(off) <= 2 else f"{abs(off)} s/km {'slower' if off > 0 else 'quicker'} than goal pace"


def _pace(answer: Mapping[str, Any], facts: Mapping[str, Any]) -> str | None:
    km, target = float(answer["race"]["km"]), answer["race"].get("target_seconds")
    if not target:
        return None
    goal = target / km
    # Goal pace is near tempo pace for the longer races only: before a 5K every tempo is slower than it, and that's as it should be.
    tempos = [gc._pace(r) for r in _lately(facts) if r["km"] >= 3 and r["pace_ok"] and r["trust"] == 1.0 and not r["race"]
              and r["hard"] and TEMPO.search(r["name"])] if km > 15 else []
    usual = gc._median(tempos)
    if usual and len(tempos) >= 2 and abs(usual - goal) <= TEMPO_FAR:
        return f"Your recent tempos are {_against(usual, goal)}, warm-ups included."
    estimate = answer.get("estimate")
    if not estimate:
        return None
    now = estimate["seconds"] / km
    if abs(now - goal) > TEMPO_FAR:     # a minute or more apart reads better as the two paces
        return f"Your recent runs point to {gc._pace_words(now)}. {gc.finish_time(target)} takes {gc._pace_words(goal)}."
    return f"Your recent runs point to {gc._pace_words(now)}, {_against(now, goal)}."


def _endurance(answer: Mapping[str, Any], facts: Mapping[str, Any]) -> str | None:
    longs = gc._long_days(_lately(facts))
    if not longs:
        return None
    km, target = float(answer["race"]["km"]), answer["race"].get("target_seconds")
    # What's typical for the time, without their own past builds mixed in: the line says it of other runners.
    usual = gc._span(*benchmarks.typical(km, target, facts["easy"])["long"])
    whom = f"{gc.finish_time(target)} runners" if target else "Runners building to finish"
    return f"Your longest run in {WEEKS} weeks is {gc._k(longs[0])} km. {whom} typically peak at {usual}."


def _actions(answer: Mapping[str, Any], facts: Mapping[str, Any]) -> str | None:
    """What the next thing on the list is about, in a figure of theirs. What to do about it stays Pro's."""
    rest = [a["key"] for a in answer.get("actions") or []][1:]
    factors, today = facts["factors"], facts["today"]
    for key in rest:
        f = factors.get(key) or {}
        if key == "volume" and f:
            against = f"{gc._k(f['asked'])} km in your plan" if f.get("asked") else \
                f"{gc._span(*facts['typical']['week'])} typical {gc._aiming({'seconds': answer['race'].get('target_seconds')}, answer['race']['km'])}"
            return f"You run about {gc._k(f['ran'] if f.get('asked') else f['avg'])} km a week, against {against}."
        if key == "consistency" and "planned" in f:
            return f"You've done {f['done']} of {f['planned']} planned sessions in {WEEKS} weeks."
        if key == "consistency" and "regular" in f:
            return f"{f['regular']} of your last {f['weeks']} weeks had three or more running days."
        if key == "quality":
            quick = sum(1 for r in _lately(facts) if r["hard"] or r["race"])
            return f"You've done {gc._count(quick, 'faster run') if quick else 'no faster runs'} in {WEEKS} weeks."
        if key == "evidence":
            races = [r["date"] for r in facts["runs"] if r["race"]]
            if not races:
                return "There's no recent race in your runs to go by."
            return f"Your last race was {gc._count(max(1, (today - max(races)) // timedelta(days=7)), 'week')} ago."
    return None
