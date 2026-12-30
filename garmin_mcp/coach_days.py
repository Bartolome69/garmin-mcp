"""Which weekdays the hard sessions fall on, changed for the weeks ahead (Dec 23).

"Hard days on Monday and Wednesday from now on: intervals Monday, threshold Wednesday, rest on Sunday" is one wish and
a dozen moves. The model could only list moves itself, over the two weeks in its context. Here it gives the days, and
Daash works out the moves from the plan, week by week. Pure: no Garmin call, nothing kept.

- The hard sessions go to the days asked for, the kind asked for first. What was there makes way.
- The other runs move as little as they can, off the rest days, and away from hard days where a week allows it.
- Whole weeks only, from the first Monday that is today or later, as many as fit on one card. Asked again once those are
  made, the same days give the next weeks.
- A race week, and a week with more runs than days left, stay as they are, and the answer says which.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import permutations
from typing import Any, Mapping, Sequence

from . import coach_offers, coach_several, feeling

TOOL = "change_hard_days"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
KINDS = {"intervals": {"intervals"}, "threshold": {"threshold", "sub"}, "any": set(feeling.QUALITY)}

SPEC = {
    "description": ("Change which weekdays the hard sessions fall on for the weeks ahead, not only one week: \"intervals on "
                    "Monday and threshold on Wednesday from now on\", \"hard days Tuesday and Friday\", \"keep Sundays for "
                    "rest\". Give the days; Daash works out every move from the plan and puts them on one card. It moves "
                    "sessions and never changes what they are. Use it instead of a list of moves whenever a weekday is meant "
                    "as a rule, in any language. For one week only, use change_several."),
    "parameters": {"type": "object", "properties": {
        "hard": {"type": "array", "maxItems": 3, "items": {"type": "object", "properties": {
            "day": {"type": "string", "enum": list(DAYS)},
            "kind": {"type": "string", "enum": list(KINDS), "description": "What they want on that day, any if they didn't say."},
        }, "required": ["day"]}, "description": "The weekdays for the hard sessions. Leave out when only rest days change."},
        "rest": {"type": "array", "maxItems": 4, "items": {"type": "string", "enum": list(DAYS)},
                 "description": "Weekdays they want free of running, only if they said so."},
    }, "required": []},
}


@dataclass
class Found:
    """moves: change_several's changes. weeks: the Mondays they cover. later: Mondays with moves that didn't fit on the
    card. left: (Monday, why) for the weeks left as they are."""
    moves: list[dict[str, Any]] = field(default_factory=list)
    weeks: list[date] = field(default_factory=list)
    later: list[date] = field(default_factory=list)
    left: list[tuple[date, str]] = field(default_factory=list)
    # Days asked for that get no hard session, as the plan has fewer than they named: (Monday, weekday).
    bare: list[tuple[date, int]] = field(default_factory=list)


def read(args: Mapping[str, Any]) -> tuple[list[tuple[int, str]], set[int]]:
    """([(weekday, kind)], rest weekdays), or Refused in words for the model."""
    hard: list[tuple[int, str]] = []
    for h in args.get("hard") or []:
        day, kind = (h.get("day"), h.get("kind") or "any") if isinstance(h, Mapping) else (h, "any")
        if day not in DAYS or kind not in KINDS:
            raise coach_several.Refused(f"Each hard day needs a day ({', '.join(DAYS)}) and a kind ({', '.join(KINDS)}).")
        hard.append((DAYS.index(day), kind))
    rest = args.get("rest") or []
    if any(d not in DAYS for d in rest):
        raise coach_several.Refused(f"Rest days are weekdays: {', '.join(DAYS)}.")
    off = {DAYS.index(d) for d in rest}
    if not hard and not off:
        raise coach_several.Refused("Say which weekdays: hard, rest or both.")
    if len({d for d, _ in hard}) != len(hard) or off & {d for d, _ in hard}:
        raise coach_several.Refused("Each weekday can be given once: a hard day or a rest day.")
    return hard, off


def _hard_to(week: Sequence[Mapping[str, Any]], hard: Sequence[tuple[int, str]]) -> dict[int, int]:
    """Which of the week's hard sessions goes to which weekday: the kind asked for, one already there first."""
    out: dict[int, int] = {}
    for exact in (True, False):
        for day, kind in sorted(hard, key=lambda h: h[1] == "any"):
            if day in out.values():
                continue
            fits = [i for i, s in enumerate(week) if i not in out and s.get("type") in (KINDS[kind] if exact else feeling.QUALITY)]
            if fits:
                out[min(fits, key=lambda i: date.fromisoformat(str(week[i]["date"])[:10]).weekday() != day)] = day
    return out


def arrange(args: Mapping[str, Any], plan: Any, today: date, most: int = coach_several.MAX) -> Found:
    hard, rest = read(args)
    found = Found()
    now = [s for s in coach_offers.sessions(plan) if s.get("date")]
    by_week: dict[date, list[dict[str, Any]]] = {}
    fixed: list[dict[str, Any]] = []
    for s in now:
        d = date.fromisoformat(str(s["date"])[:10])
        monday = d - timedelta(days=d.weekday())
        runs = by_week.setdefault(monday, []) if monday >= today else None
        # One run a day is moved; a second one that day, a race, a gym session and what is done stay put.
        if runs is not None and (s.get("kind") or "run") in ("run", "ride") and s.get("type") != "race" and s.get("schedule_id") \
                and not str(s.get("status") or "").startswith("done") and str(s["date"])[:10] not in {str(r["date"])[:10] for r in runs}:
            runs.append(s)
        else:
            fixed.append(s)
    races = {date.fromisoformat(str(s["date"])[:10]) for s in fixed if s.get("type") == "race"}
    # The hard sessions first, in every week, so a week's easy days are chosen knowing the Monday after it.
    placed: dict[date, dict[int, int]] = {}
    for monday, runs in sorted(by_week.items()):
        if any(monday <= r <= monday + timedelta(days=6) for r in races):
            found.left.append((monday, "race week"))
        elif len(runs) > 7 - len(rest):
            found.left.append((monday, f"{len(runs)} runs and {7 - len(rest)} days for them"))
        elif runs:
            placed[monday] = _hard_to(runs, hard)

    def on(s: Mapping[str, Any], monday: date, day: int) -> dict[str, Any]:
        return {**s, "date": (monday + timedelta(days=day)).isoformat()}

    then = {m: [on(s, m, placed[m][i]) if i in placed.get(m, {}) else s for i, s in enumerate(runs)] for m, runs in by_week.items()}
    for monday, to in sorted(placed.items()):
        runs = by_week[monday]
        was = [date.fromisoformat(str(s["date"])[:10]).weekday() for s in runs]
        others = [i for i in range(len(runs)) if i not in to]
        free = [d for d in range(7) if d not in to.values() and d not in rest]
        around = feeling._types_by_day([*fixed, *(s for m, week in then.items() if abs((m - monday).days) == 7 for s in week)])
        best: tuple[tuple[int, int], tuple[int, ...]] | None = None
        for days in permutations(free, len(others)):
            days_to = {**to, **dict(zip(others, days))}
            types = {k: list(v) for k, v in around.items()}
            for i, d in days_to.items():
                types.setdefault(monday + timedelta(days=d), []).append(str(runs[i].get("type")))
            broken = sum(feeling._breaks_rules(types, (monday + timedelta(days=d),)) for d in range(7))
            moved = sum(10 + abs(d - was[i]) + (5 if d not in was else 0) for i, d in zip(others, days) if d != was[i])
            if best is None or (broken, moved) < best[0]:
                best = (broken, moved), days
        if best is None:
            found.left.append((monday, "the runs don't fit on the days left"))
            continue
        days_to = {**to, **dict(zip(others, best[1]))}
        then[monday] = [on(s, monday, days_to[i]) for i, s in enumerate(runs)]
        moves = [{"action": "move", "date": str(s["date"])[:10], "schedule_id": s["schedule_id"],
                  "to": (monday + timedelta(days=days_to[i])).isoformat()} for i, s in enumerate(runs) if days_to[i] != was[i]]
        if not moves:
            continue
        if found.later or len(found.moves) + len(moves) > most:
            found.later.append(monday)
        else:
            found.moves += moves
            found.weeks.append(monday)
            found.bare += [(monday, d) for d, _ in hard if d not in to.values()]
    found.left.sort()
    return found


def told(found: Found, plan: Any, today: date) -> str:
    """What the model is told beside the card: the weeks it covers, what it doesn't, and a clash the days bring."""
    def week(d: date) -> str:
        return f"the week of {d.isoformat()}"

    first = found.weeks[0]
    out = [f"The card covers {len(found.weeks)} week{'s' if len(found.weeks) != 1 else ''}: {', '.join(d.isoformat() for d in found.weeks)} "
           f"(their Mondays), and no other. It starts on Monday "
           f"{first.isoformat()}" + ("." if first <= today else ": this week stays as it is.")]
    for day in sorted({d for _, d in found.bare}):
        weeks = [m for m, d in found.bare if d == day]
        out.append(f"{feeling.DAY_NAMES[day]} gets no hard session in {'any of those weeks' if len(weeks) == len(found.weeks) else ' and '.join(map(week, weeks))}: "
                   "the plan has fewer hard sessions in a week than the days they named. An easier run may be there. Say that plainly, and don't say hard sessions move to that day.")
    if found.later:
        out.append(f"{len(found.later)} later week{'s' if len(found.later) != 1 else ''} of the plan, from {found.later[0].isoformat()}, "
                   f"still need{'s' if len(found.later) == 1 else ''} it. Say so, and that you can do the next ones once this card is "
                   f"confirmed: then call {TOOL} again with the same days.")
    if found.left:
        out.append("Left as they are: " + ", ".join(f"{week(d)} ({why})" for d, why in found.left) + ". Say which.")
    why = coach_several.concern(found.moves, plan, today)
    if why:
        out.append(f"{why} They named the days, so the card stands: say this once, in one short sentence, as a coach would.")
    return " ".join(out)
