"""Progress's deeper view ready to draw (Jan 2): progress_deeper.py's figures as bars, lines, axes and sentences.

An app that shows Progress has nothing to work out. Every range, scale, label, total and spoken line is here, in the unit
the runner reads, so a client only places what it is sent. Nothing is a pixel: a height or a place along a chart is a share
of it, 0 to 1.

    trends    ranges [{key, label}] (one means no picker) and measures [{key, label}]; views[range][measure] is a chart:
              {headline, note, spoken, grid [{at, label}], bars [{start, h, label, text, now}], ticks [{bar, label}]}
              pace: {title, note, views[range]} where each is a line with its own sentence
    estimate  a line with goalAt (where the goal's dashed line is), or {wait, have, need, count}
    a line    {spoken, axis [top, bottom], ends [first, last], points [{key, x, y, text}]}: y 0 is the top, the quicker
    records   rows with `when`; recaps months with `figures`; balance rows of shares, the target last
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any, Callable, Mapping, Sequence

from . import share, units
from .analysis import clock
from .domain.model import MONTHS, finish_time

WEEK_TITLE = "This week against last week"
RANGES = (("6m", "6 months", 26), ("12m", "12 months", 52), ("all", "All time", None))
MEASURES = (("km", "Volume"), ("long", "Long run"), ("load", "Load"))
MEASURE_SAID = {"km": "Weekly volume", "long": "Longest run", "load": "Training load"}
MOST_BARS = 53                  # more than this don't fit a phone: then each is a few weeks
RECAPS_SHOWN = 3
STEADY_TITLE = "Pace at a steady effort"
BALANCE_NOTE = "Share of your distance. Quality is tempo, intervals and races. The target is a simple guide, and your plan comes first."
SHARES = (("easy", "Easy"), ("long", "Long"), ("quality", "Quality"))
# What a sentence's unit isn't looked for in.
NOT_WORDS = frozenset({"key", "start", "href", "runId", "date", "month"})


# -- figures and dates in words -----------------------------------------------------------------------------------------

def _half(n: float) -> int:
    """Rounded half up, as a person does."""
    return math.floor(n + 0.5)


def _one(n: float) -> str:
    return f"{_half(n * 10) / 10:g}"


def _in_unit(km: float) -> float:
    return km / units.KM_PER_MI if units.miles() else km


def _pace(seconds_per_km: float) -> str:
    return clock(_half(seconds_per_km * units.per()))


def _day(iso: str) -> date:
    return date.fromisoformat(iso)


def _short(iso: str) -> str:
    return f"{_day(iso).day} {MONTHS[_day(iso).month - 1]}"


def _long(iso: str) -> str:
    return f"{_short(iso)} {iso[:4]}"


def _month(iso: str) -> str:
    return f"{MONTHS[_day(iso).month - 1]} {iso[:4]}"


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def time_said(seconds: float) -> str:
    """"3 h 12 min", "48 min"."""
    h, m = divmod(_half(seconds / 60), 60)
    return " ".join(x for x in (f"{h} h" if h else "", f"{m} min" if m or not h else "") if x)


def in_their_unit(found: Any) -> Any:
    """Every sentence here is written in km; someone who reads miles is sent miles."""
    return share.miles_json(found, own=NOT_WORDS) if units.miles() else found


# -- scales -------------------------------------------------------------------------------------------------------------

def _steps(most: float) -> list[int]:
    """Two or three gridlines on round numbers."""
    step = next((s for s in (5, 10, 20, 30, 50, 100) if most / s <= 3.2), None) or math.ceil(most / 3 / 100) * 100
    return list(range(step, int(most + 1e-9) + 1, step))


def _line(points: Sequence[tuple[str, float, str]], axis: tuple[float, float], say: Callable[[float], str], ends: Callable[[str], str],
          spoken: str) -> dict[str, Any]:
    """points: (day, value, its sentence), oldest first. axis: the quicker value and the slower one."""
    low, high = axis
    first, span = _day(points[0][0]), (_day(points[-1][0]) - _day(points[0][0])).days
    return {"spoken": spoken, "axis": [say(low), say(high)], "ends": [ends(points[0][0]), ends(points[-1][0])],
            "points": [{"key": d, "x": round((_day(d) - first).days / span, 4) if span else 0, "y": round((v - low) / (high - low), 4), "text": t}
                       for d, v, t in points]}


# -- this week against last week (everyone) --------------------------------------------------------------------------------

def week(runs: Sequence[Mapping[str, Any]], today: date) -> dict[str, Any] | None:
    """Distance, runs and time so far this week beside the whole of last week's, from the screen's own list of runs.
    None with no run in either."""
    monday = _monday(today)

    def total(a: date, b: date) -> tuple[float, int, float]:
        ran = [r for r in runs if "sport" not in r and r.get("totalKm") is not None and a.isoformat() <= str(r.get("date") or "") <= b.isoformat()]
        return sum(r["totalKm"] for r in ran), len(ran), sum(r.get("seconds") or 0 for r in ran)
    now, last = total(monday, today), total(monday - timedelta(days=7), monday - timedelta(days=1))
    if not now[1] and not last[1]:
        return None
    rows = [{"key": "distance", "label": "Distance", "value": f"{_one(now[0])} km", "last": f"{_one(last[0])} km last week"},
            {"key": "runs", "label": "Runs", "value": str(now[1]), "last": f"{last[1]} last week"}]
    if now[2] or last[2]:
        rows.append({"key": "time", "label": "Time", "value": time_said(now[2]), "last": f"{time_said(last[2])} last week"})
    said = ". ".join(f"{r['label']} {r['value']}, {r['last']}" for r in rows)
    return in_their_unit({"title": WEEK_TITLE, "rows": rows, "spoken": f"{WEEK_TITLE}. {said}."})


# -- long-range trends ------------------------------------------------------------------------------------------------------

def _bars(weeks: Sequence[Mapping[str, Any]], many: int | None, what: str, today: date) -> list[dict[str, Any]]:
    """A bar a week, or one for every few weeks: their average, and for the long run their longest."""
    this = _monday(today).isoformat()
    shown = list(weeks[-many:] if many else weeks)
    per = math.ceil(len(shown) / MOST_BARS)
    if per > 1:     # this week isn't finished: it would pull down the average it was part of
        shown = [w for w in shown if w["start"] < this]
    out = []
    for end in range(len(shown), 0, -per):
        part = shown[max(0, end - per):end]
        values = [w[what] for w in part]
        out.append({"start": part[0]["start"], "end": (_day(part[-1]["start"]) + timedelta(days=6)).isoformat(), "weeks": len(part),
                    "value": _half((max(values) if what == "long" else sum(values) / len(part)) * 10) / 10, "now": per == 1 and part[0]["start"] == this})
    return out[::-1]


def _bar_said(b: Mapping[str, Any], what: str) -> str:
    when = f"{_long(b['start'])} to {_long(b['end'])}" if b["weeks"] > 1 else "This week" if b["now"] else f"Week of {_short(b['start'])}"
    amount = str(_half(b["value"])) if what == "load" else f"{_one(b['value'])} km"
    return f"{when}: {amount}{' a week' if b['weeks'] > 1 and what != 'long' else ''}"


def _headline(bars: Sequence[Mapping[str, Any]], what: str) -> str:
    """What the bars come to, over the finished weeks."""
    done = [b for b in bars if not b["now"]]
    if not done:
        return ""
    if what == "long":
        return f"Your longest run was {_one(max(b['value'] for b in done))} km."
    weeks = sum(b["weeks"] for b in done)
    mean, over = _half(sum(b["value"] * b["weeks"] for b in done) / weeks), f"over {weeks} week{'' if weeks == 1 else 's'}"
    return f"You averaged {mean} km a week {over}." if what == "km" else f"Your load averaged {mean} a week {over}."


def _chart(bars: Sequence[Mapping[str, Any]], what: str) -> dict[str, Any]:
    drawn = [b["value"] if what == "load" else _in_unit(b["value"]) for b in bars]
    most = max(*drawn, 1)
    grid = _steps(most)
    top = max(most * 1.08, grid[-1] if grid else 0)
    per, last, head = max(b["weeks"] for b in bars), len(bars) - 1, _headline(bars, what)
    ticks = [0] if last < 2 else [0, last] if last < 8 else [0, last // 2, last]
    return {"headline": head, "note": None if per == 1 else f"Each bar is the {'longest run' if what == 'long' else 'average'} of {per} weeks.",
            "spoken": f"{MEASURE_SAID[what]}, {_long(bars[0]['start'])} to {_long(bars[-1]['end'])}. {head} {_bar_said(bars[-1], what)}.",
            "grid": [{"at": round(g / top, 4), "label": str(g)} for g in grid],
            "bars": [{"start": b["start"], "h": round(v / top, 4), "label": str(_half(v)) if what == "load" else _one(v), "text": _bar_said(b, what),
                      **({"now": True} if b["now"] else {})} for b, v in zip(bars, drawn)],
            "ticks": [{"bar": i, "label": _month(bars[i]["start"])} for i in ticks]}


def _steady(pace: Mapping[str, Any], many: int | None, today: date) -> dict[str, Any]:
    """The months inside the range; all of them when that leaves too few to be a line."""
    points = pace["points"]
    if many:
        since = (today - timedelta(weeks=many)).replace(day=1).isoformat()
        near = [p for p in points if p["date"] >= since]
        points = near if len(near) >= 3 else points
    values = [p["paceSeconds"] for p in points]
    low, high = math.floor(min(values) / 10) * 10, math.ceil(max(values) / 10) * 10
    said = [(p["date"], p["paceSeconds"], f"{_month(p['date'])}: {_pace(p['paceSeconds'])} {'/mi' if units.miles() else '/km'}") for p in points]
    return _line(said, (low, high if high > low else low + 10), _pace, _month, f"{STEADY_TITLE}. {said[0][2]}, {said[-1][2]}. {pace['line'] or ''}".strip())


def trends(s: Mapping[str, Any], today: date) -> dict[str, Any]:
    weeks, pace = s["weeks"], s.get("pace")
    # With less than six months there is only all of it, and no picker.
    ranges = [(k, label, many) for k, label, many in RANGES if many is None or len(weeks) > many]
    return {"ranges": [{"key": k, "label": label} for k, label, _ in ranges], "measures": [{"key": k, "label": label} for k, label in MEASURES],
            "views": {k: {what: _chart(_bars(weeks, many, what, today), what) for what, _ in MEASURES} for k, _, many in ranges},
            **({"pace": {"title": STEADY_TITLE, "line": pace["line"], "views": {k: _steady(pace, many, today) for k, _, many in ranges},
                         "note": f"Your easy runs each month, at {pace['hr']} bpm. Quicker at the same heart rate is fitter."}} if pace else {})}


# -- the goal estimate, records, recaps and balance ---------------------------------------------------------------------------

def estimate(s: Mapping[str, Any], today: date) -> dict[str, Any]:
    if "wait" in s:
        return {**s, **({"count": f"{s['have']} of {s['need']} weeks"} if s.get("need") else {})}
    goal, points = s["goal"], s["points"]
    every = [p["seconds"] for p in points] + ([goal["seconds"]] if goal else [])
    step = 300 if max(every) > 7200 else 60 if max(every) > 2400 else 30
    low = min(every) // step * step
    high = max(low + step, math.ceil(max(every) / step) * step)
    line = _line([(p["week"], p["seconds"], f"Week of {_short(p['week'])}: {p['said']}" + (f", score {_half(p['score'])}" if p.get("score") is not None else ""))
                  for p in points], (low, high), finish_time, _short, f"Goal estimate trend. {s['line']}" + (f" Your goal is {goal['said']}." if goal else ""))
    return {"line": s["line"], "goal": goal, "goalAt": round((goal["seconds"] - low) / (high - low), 4) if goal else None, **line}


def records(s: Mapping[str, Any], today: date) -> dict[str, Any]:
    def when(r: Mapping[str, Any]) -> str:
        return " · ".join(x for x in (_long(r["date"]), "race" if r["race"] else "", f"{clock(r['beat'])} quicker" if r["isNew"] and r["beat"] else "") if x)
    return {"rows": [{**{k: r[k] for k in ("key", "label", "seconds", "value", "date", "runId", "isNew")}, "when": when(r)} for r in s["rows"]],
            "note": f"From your runs since {_long(s['since'])}."}


def recaps(s: Mapping[str, Any], today: date) -> dict[str, Any]:
    return {"shown": RECAPS_SHOWN, "months": [
        {"month": m["month"], "title": m["title"], "text": m["text"], "figures": [
            {"label": "Distance", "value": f"{_half(m['km'])} km"}, {"label": "Runs", "value": str(m["runs"])},
            *([{"label": "Time", "value": time_said(m["seconds"])}] if m["seconds"] else [])]} for m in s["months"]]}


def balance(s: Mapping[str, Any], today: date) -> dict[str, Any]:
    def row(title: str, part: Mapping[str, Any], line: str | None) -> dict[str, Any]:
        return {"title": title, "shares": [{"key": k, "label": label, "share": part[k]} for k, label in SHARES],
                "words": " · ".join(f"{label} {part[k]}%" for k, label in SHARES), "line": line}
    return {"rows": [row(f"Last {x['weeks']} weeks", x, x["line"]) for x in s["spans"]], "target": row(f"Target for {s['targetFor']}", s["target"], None),
            "note": BALANCE_NOTE}


DRAWN: dict[str, Callable[[Mapping[str, Any], date], dict[str, Any]]] = {
    "trends": trends, "estimate": estimate, "records": records, "recaps": recaps, "balance": balance}
