"""Progress's deeper view (Jan 2): what Daash Pro adds under the Progress screen, in the one answer both apps read.

`deeper` on GET /app/api/progress and /app/api/v1/progress, for the people Pro reaches (pro.progress_gate); for anyone
else it isn't there and Progress is the screen it was. Nothing that was on Progress before is in here.

    locked     true on Free. Then each section is {key, title, headline} and nothing else of it leaves the server.
    sections   in order, each left out when the runs can't fill it:
      trends     weekly km, longest run and load for every week held, and easy pace at one heart rate by month
      estimate   goal confidence's weekly finish times against the goal time (confidence_history's snapshots)
      records    the quickest 1k, 5k, 10k, half and marathon held, with the day and the run
      recaps     every finished month in figures and a sentence or two
      balance    easy, long and quality running over 4 and 12 weeks, against a simple target for the goal distance
    hint       only while there is little history: trends fill in, and where a Garmin CSV can be added, if this account can
    card       Free's one offer under the locked sections. No price: the web app adds its own, the native app has none

History. Accounts on Garmin's official connection, and Suunto's, have all their runs here already. For the others the
recent weeks come with the screen and the older ones are read behind it, 28 days at a time, newest first, and only the
few figures these sections need are kept (KEPT, in garmin_cache, so encrypted, dropped with the account and after a month
unread). Free looks back half a year, for its headlines; Pro and the trial further on each visit, to OLDEST_YEARS.

The sections are worked out once and kept (MADE) until something they rest on changes: a run synced or edited in the
recent list, older runs read or imported, the goal's distance, or the day.

The figures here are km and seconds per km, in the sentences too. progress_draw.py turns them into what is sent: every chart's
bars, scales, labels and sentences, in the runner's unit, so an app only draws.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import logging
import time
from datetime import date, timedelta
from statistics import median
from typing import Any, Mapping, Sequence

from . import analysis, garmin_cache, native, plan_builder, progress_draw, race_result, store
from . import progress_screen as screen
from . import server as server_mod
from .bounded import BoundedDict
from .domain import load as load_engine
from .domain.model import MONTHS, Session
from .gate import BEHIND, REQUEST, gate

log = logging.getLogger("garmin-mcp.progress")

VERSION = 1                     # of the kept runs and the made sections: a new one starts both again
TITLES = {"trends": "Long-range trends", "fitness": "Fitness", "estimate": "Goal estimate trend", "records": "Personal records",
          "recaps": "Monthly recap", "balance": "Training balance"}
CARD = {"title": "See your full progress with Daash Pro",
        "text": "Long-range trends, fitness, your goal estimate week by week, personal records, monthly recaps and training balance. "
                "Everything above stays free."}

# -- reading older runs
KEPT, MADE = "progress_runs", "progress_deeper"     # garmin_cache's kinds
MADE_S = 8 * 86400
PIECE_DAYS = 28
PIECES = 13                     # the most read behind one visit: a year
AGAIN_S = 1800                  # and this long before the next lot
OLDEST_YEARS = 5
FREE_DAYS = 27 * 7
EMPTY_PIECES = 6                # this many in a row without a run: that was the beginning
_READING: dict[str, asyncio.Task] = {}
_READ_AT: dict[str, float] = BoundedDict(20000)
_FILLING: dict[str, asyncio.Task] = {}
_FILLED_AT: dict[str, float] = BoundedDict(20000)

# -- sections
HALF_YEAR = 26                  # weeks
PACE_RUNS = 3                   # easy runs with a heart rate before a month has a pace
PACE_MONTHS = 3                 # and months before there is a trend
PACE_STEP = 5                   # s/km: less than this is steady
ESTIMATES = 3
NEW_DAYS = 30
NEAR_BEST = 1.1                 # a month's time this close to the record is its best effort
BALANCE_RUNS = 3
RECAPS = 36
DISTANCES = (("1k", 1.0), ("5k", 5.0), ("10k", 10.0), ("half", 21.0975), ("marathon", 42.195))
SAID = {"1k": "1k", "5k": "5k", "10k": "10k", "half": "half marathon", "marathon": "marathon"}
# Garmin's own fastest stretch inside a run, where its activity list carries them. Seconds.
SPLITS = {"1k": "fastestSplit_1000", "5k": "fastestSplit_5000", "10k": "fastestSplit_10000", "half": "fastestSplit_21098",
          "marathon": "fastestSplit_42195"}
# Seconds a km nobody has run faster over the distance: a quicker one is the watch's mistake.
QUICKEST = {"1k": 130, "5k": 150, "10k": 156, "half": 162, "marathon": 168}
# A simple share of the km to aim near: (easy, long, quality). Coaching rules of thumb, not the runner's plan.
TARGETS = {"5k": (55, 25, 20), "10k": (55, 25, 20), "half": (50, 30, 20), "marathon": (50, 35, 15), "ultra": (50, 40, 10), None: (55, 25, 20)}
TARGET_SAID = {"5k": "a 5k", "10k": "a 10k", "half": "a half marathon", "marathon": "a marathon", "ultra": "an ultra", None: "general fitness"}
BALANCE_NEAR = 7                # points off the target that are still close to it


# -- a run in the few figures kept -------------------------------------------------------------------------------------

def _lap_1k(laps: Any) -> float | None:
    """The quickest kilometre lap, for a run with no fastest stretch of its own in the list."""
    found = []
    for lap in native_laps(laps):
        km, seconds = (screen._number(lap.get("distance")) or 0) / 1000, screen._number(lap.get("duration"))
        if seconds and 0.99 <= km <= 1.02:
            found.append(seconds / km)
    return min(found, default=None)


def native_laps(laps: Any) -> list[Mapping[str, Any]]:
    rows = laps.get("lapDTOs") if isinstance(laps, Mapping) else laps
    return [x for x in rows if isinstance(x, Mapping)] if isinstance(rows, list) else []


def efforts(run: Mapping[str, Any], laps: Any = None) -> dict[str, int]:
    """The run's best time at each distance. A race of the distance is its own time. Otherwise Garmin's fastest stretch inside
    the run, or the run itself when it was the distance. A 1k can be one of its laps too, where they are held."""
    out = {}
    for key, km in DISTANCES:
        whole = run["clock"] if run["clock"] and screen._at_distance(run, km) else None
        split = screen._number(run["raw"].get(SPLITS[key])) or (_lap_1k(laps) if key == "1k" else None)
        if split and (run["km"] < 0.98 * km or (run["clock"] and split > 1.02 * run["clock"])):
            split = None
        best = whole if whole and run["type"] == "race" else min((s for s in (whole, split) if s), default=None)
        if best and QUICKEST[key] <= best / km <= screen.SLOWEST:
            out[key] = round(best)
    return out


def condensed(run: Mapping[str, Any], laps: Any = None) -> dict[str, Any]:
    minutes = (run["clock"] or 0) / 60
    load = load_engine.session_load(Session(date=run["day"], type=run["type"], distance_km=run["km"], minutes=minutes or None))
    best = efforts(run, laps)
    steady = run["type"] == "easy" and not run["trail"] and run["hr"] and run["seconds"] and run["km"] >= screen.EASY_KM
    return {"id": run["id"], "d": run["day"].isoformat(), "km": round(run["km"], 2), "s": round(run["seconds"] or 0),
            "t": run["type"], "l": load, **({"b": best} if best else {}), **({"hr": round(run["hr"])} if steady else {})}


def rows_of(activities: Sequence[Mapping[str, Any]], today: date, plan: Any = None, owner: str | None = None) -> list[dict[str, Any]]:
    """The runs among them, condensed. With an owner, the hard ones' laps are looked up where they are held (never asked for)."""
    runs = [r for r in (screen._section("run", functools.partial(screen._run, a, today)) for a in activities) if r]
    if plan is not None:
        runs = screen._section("planned types", lambda: screen._as_planned(runs, plan)) or runs
    hard = sorted((r for r in runs if r["type"] in ("tempo", "intervals", "race") and r["id"] and SPLITS["1k"] not in r["raw"]),
                  key=lambda r: r["day"], reverse=True)[:screen.LAPS_READ] if owner else []
    laps = {r["id"]: screen._section("laps", functools.partial(screen._held_laps, r, owner)) for r in hard}
    return [condensed(r, laps.get(r["id"])) for r in runs]


# -- the sections, from those rows ---------------------------------------------------------------------------------------

def _d(row: Mapping[str, Any]) -> date:
    return date.fromisoformat(row["d"])


def _short(day: date, today: date | None = None) -> str:
    return f"{day.day} {MONTHS[day.month - 1]}" + (f" {day.year}" if today and (today - day).days > 300 else "")


def _month_said(first: date, today: date) -> str:
    """"October", with its year once that could be another October."""
    return screen.MONTHS_LONG[first.month - 1] + (f" {first.year}" if (today - first).days > 330 else "")


def _steady(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """Easy pace month by month at the runner's own median easy heart rate (progress_screen.easy, over every month)."""
    found = [r for r in rows if r.get("hr") and r["s"]]
    if len(found) < PACE_RUNS * PACE_MONTHS:
        return None
    ref = round(median(r["hr"] for r in found))
    months: dict[date, list[Mapping[str, Any]]] = {}
    for r in found:
        if abs(r["hr"] - ref) <= screen.EASY_HR_SPREAD:
            months.setdefault(_d(r).replace(day=1), []).append(r)
    points = [{"date": m.isoformat(), "paceSeconds": round(sum(r["s"] * r["hr"] for r in rs) / sum(r["km"] for r in rs) / ref)}
              for m, rs in sorted(months.items()) if len(rs) >= PACE_RUNS]
    return {"hr": ref, "points": points} if len(points) >= PACE_MONTHS else None


def _pace_change(pace: Mapping[str, Any] | None) -> tuple[int, date] | None:
    """Seconds per km quicker (below 0: slower) than the first month of the last half year, and which month that was."""
    if not pace:
        return None
    last = date.fromisoformat(pace["points"][-1]["date"])
    near = [p for p in pace["points"] if (last - date.fromisoformat(p["date"])).days <= 190]
    first = date.fromisoformat(near[0]["date"])
    return (near[0]["paceSeconds"] - near[-1]["paceSeconds"], first) if len(near) > 1 else None


def trends(rows: Sequence[Mapping[str, Any]], today: date) -> dict[str, Any] | None:
    weeks: dict[date, dict[str, float]] = {}
    for r in rows:
        w = weeks.setdefault(native._monday(_d(r)), {"km": 0.0, "long": 0.0, "load": 0.0})
        w["km"] += r["km"]
        w["long"] = max(w["long"], r["km"])
        w["load"] += r["l"]
    if len(weeks) < 2:
        return None
    first, this = min(weeks), native._monday(today)
    none = {"km": 0.0, "long": 0.0, "load": 0.0}
    every = [{"start": m.isoformat(), **{k: round(v, 1) for k, v in weeks.get(m, none).items()}}
             for m in (first + timedelta(weeks=i) for i in range((this - first).days // 7 + 1))]
    pace = _steady(rows)
    change = _pace_change(pace)
    line = None
    if pace and change:
        size, month = abs(change[0]), _month_said(change[1], today)
        line = (f"Your easy runs are about as quick as in {month}, at {pace['hr']} bpm." if size < PACE_STEP else
                f"Your easy runs are {size} s/km {'faster' if change[0] > 0 else 'slower'} than in {month}, at {pace['hr']} bpm.")
    return {"weeks": every, **({"pace": {**pace, "line": line}} if pace else {})}


def _trends_headline(found: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], today: date) -> str:
    change = _pace_change(found.get("pace"))
    if change and change[0] >= PACE_STEP:
        return f"Your easy runs are {change[0]} s/km faster than in {_month_said(change[1], today)}"
    since = today - timedelta(weeks=HALF_YEAR)
    first = min(_d(r) for r in rows)
    km = round(sum(r["km"] for r in rows if _d(r) > since))
    return f"You've run {km:,} km " + ("in the last 6 months" if first <= since + timedelta(days=14) else f"since {_short(first)}")


def records(rows: Sequence[Mapping[str, Any]], today: date) -> dict[str, Any] | None:
    best: dict[str, dict[str, Any]] = {}
    for key, km in DISTANCES:
        at = sorted((r for r in rows if key in (r.get("b") or {})), key=lambda r: (r["b"][key], r["d"]))
        if not at:
            continue
        top, earlier = at[0], [r for r in at if r["d"] < at[0]["d"]]
        # New only when it beat one: someone's first 10k is their quickest, and no record broken.
        new = (today - _d(top)).days <= NEW_DAYS and bool(earlier)
        best[key] = {"key": key, "label": SAID[key][0].upper() + SAID[key][1:], "seconds": top["b"][key], "value": analysis.clock(top["b"][key]),
                     "date": top["d"], "runId": top["id"] or None, "race": top["t"] == "race", "isNew": new,
                     "beat": min(r["b"][key] for r in earlier) - top["b"][key] if new else None}
    kms = dict(DISTANCES)
    # An easy 5 km, slower a km than their own 10k, is no record: they ran a quicker one inside the 10k (progress_screen.records).
    out = [r for k, r in best.items()
           if not any(kms[j] > kms[k] and other["seconds"] / kms[j] < r["seconds"] / kms[k] for j, other in best.items())]
    return {"rows": out, "since": min(r["d"] for r in rows)} if out else None


def _records_headline(found: Mapping[str, Any], today: date) -> str:
    new = [r for r in found["rows"] if r["isNew"]]
    top = max(new or found["rows"], key=lambda r: (r["date"], r["seconds"]))
    said, time_, day, first = SAID[top["key"]], top["value"], _short(date.fromisoformat(top["date"]), today), date.fromisoformat(found["since"])
    # Free reads back half a year: a quicker one may lie before that, so it says from when.
    if -60 <= (first - (today - timedelta(days=FREE_DAYS))).days <= 14:
        return f"{'New best' if new else 'Best'} {said} since {_month_said(first, today)}: {time_} on {day}"
    return f"{'New' if new else 'Your'} {said} best of {time_} on {day}"


def fitness_line(fitness: Mapping[str, Any] | None, today: date) -> str | None:
    """Free's line in place of the Fitness card: their last reps, else easy pace now, else the longest of their long runs."""
    f = fitness or {}
    if kinds := (f.get("quality") or {}).get("kinds"):
        kind = max(kinds, key=lambda k: k["points"][-1]["date"])
        last = kind["points"][-1]
        name = {"threshold": "threshold", "intervals": "longer", "short": "short"}[kind["key"]]
        return f"Your last {name} reps averaged {analysis.clock(last['paceSeconds'])} /km, on {_short(date.fromisoformat(last['date']), today)}"
    if easy := f.get("easy"):
        return f"Your easy pace at {easy['hr']} bpm is now {analysis.clock(easy['points'][-1]['paceSeconds'])} /km"
    ran = [w for w in (f.get("long") or {}).get("weeks") or [] if w.get("km")]
    if not ran:
        return None
    top = max(ran, key=lambda w: w["km"])
    return f"Your longest run was {top['km']:g} km, in the week of {_short(date.fromisoformat(top['start']), today)}"


def _time_said(seconds: float) -> str:
    minutes = round(seconds / 60)
    h, m = divmod(minutes, 60)
    return " ".join(x for x in (f"{h} h" if h else "", f"{m} min" if m or not h else "") if x)


def _km(km: float) -> str:
    return f"{round(km):,} km"


def recaps(rows: Sequence[Mapping[str, Any]], today: date) -> dict[str, Any] | None:
    """Every finished month with a run in it, newest first."""
    months: dict[date, list[Mapping[str, Any]]] = {}
    for r in rows:
        months.setdefault(_d(r).replace(day=1), []).append(r)
    begun = min((_d(r) for r in rows), default=today)
    whole = lambda m: begun <= m + timedelta(days=screen.RECAP_LATE_DAYS - 1)  # noqa: E731
    # A long run that happens to be a half isn't an effort at one: only near the record for the distance is a time worth saying.
    best = {r["key"]: r["seconds"] for r in (records(rows, today) or {"rows": []})["rows"]}
    out = []
    for first in sorted((m for m in months if m < today.replace(day=1)), reverse=True)[:RECAPS]:
        ran, name = months[first], screen.MONTHS_LONG[first.month - 1]
        km, seconds, long = sum(r["km"] for r in ran), sum(r["s"] for r in ran), max(ran, key=lambda r: r["km"])
        times = {k: min((r["b"][k] for r in ran if k in (r.get("b") or {})), default=None) for k in best}
        times = {k: s for k, s in times.items() if s and s <= NEAR_BEST * best[k]}
        # The one closest to their best at its distance; the longer distance when two are as close.
        top = min(times, key=lambda k: (times[k] / best[k], -dict(DISTANCES)[k]), default=None)
        before = months.get(screen._month_before(first))
        change = round(km) - round(sum(r["km"] for r in before)) if before and whole(screen._month_before(first)) and whole(first) else None
        text = f"{'You ran' if whole(first) else f'From {_short(min(_d(r) for r in ran))} you ran'} {_km(km)} in {len(ran)} run{'' if len(ran) == 1 else 's'}"
        text += f", {_time_said(seconds)} in all" if seconds else ""
        if change is not None:
            was = screen.MONTHS_LONG[screen._month_before(first).month - 1]
            text += f", about the same as {was}" if abs(change) < screen.SAME_MONTH * max(km, 1) else f", {abs(change):,} km {'more' if change > 0 else 'less'} than {was}"
        text += f". Your longest was {round(long['km'], 1):g} km"
        text += f", and your best {SAID[top]} was {analysis.clock(times[top])}." if top else "."
        out.append({"month": first.isoformat(), "title": f"{name} {first.year}", "km": round(km, 1), "runs": len(ran), "seconds": round(seconds) or None,
                    "longest": round(long["km"], 1), "best": {"label": SAID[top], "value": analysis.clock(times[top])} if top else None,
                    "change": change, "text": text})
    return {"months": out} if out else None


def _recaps_headline(found: Mapping[str, Any], today: date) -> str:
    months = found["months"]
    if len(months) < 3:
        return f"Your {_month_said(date.fromisoformat(months[0]['month']), today)} recap is ready"
    top = max(months, key=lambda m: m["km"])
    return f"{_month_said(date.fromisoformat(top['month']), today)} was your biggest of {len(months)} months"


def _goal_key(km: float | None) -> str | None:
    if not km:
        return None
    near = next((d for d, std in plan_builder.DISTANCES.items() if abs(km - std) <= 0.05 * std), None)
    return near if near in TARGETS else "ultra" if km > 45 else min(("5k", "10k", "half", "marathon"), key=lambda k: abs(dict(DISTANCES)[k] - km))


def balance(rows: Sequence[Mapping[str, Any]], today: date, goal_km: float | None) -> dict[str, Any] | None:
    goal = _goal_key(goal_km)
    target = dict(zip(("easy", "long", "quality"), TARGETS[goal]))
    spans = []
    begun = min((_d(r) for r in rows), default=today)
    for weeks in (4, 12):
        ran = [r for r in rows if _d(r) > today - timedelta(weeks=weeks)]
        km = sum(r["km"] for r in ran)
        if len(ran) < BALANCE_RUNS or not km or (weeks == 12 and (today - begun).days <= 35):
            continue
        part = lambda *kinds: round(100 * sum(r["km"] for r in ran if r["t"] in kinds) / km)  # noqa: E731, B023
        long, quality = part("long"), part("tempo", "intervals", "race")
        shares = {"easy": max(0, 100 - long - quality), "long": long, "quality": quality}
        key = max(shares, key=lambda k: abs(shares[k] - target[k]))
        off = shares[key] - target[key]
        whom = TARGET_SAID[goal]
        line = (f"Close to a simple target for {whom}." if abs(off) <= BALANCE_NEAR else
                f"{'More' if off > 0 else 'Less'} {key} running than a simple target for {whom}: {shares[key]}% against about {target[key]}%.")
        spans.append({"weeks": weeks, "km": round(km), "runs": len(ran), "qualityRuns": sum(1 for r in ran if r["t"] in ("tempo", "intervals", "race")),
                      **shares, "line": line})
    return {"spans": spans, "target": target, "targetFor": TARGET_SAID[goal]} if spans else None


def _balance_headline(found: Mapping[str, Any]) -> str:
    s = found["spans"][0]
    n = s["qualityRuns"]
    return f"{n} of your {s['runs']} runs in the last {s['weeks']} weeks {'was' if n == 1 else 'were'} quality" if n else \
        f"All {s['runs']} of your runs in the last {s['weeks']} weeks were easy or long"


def goal_weeks(kept: Sequence[Mapping[str, Any]], today: date) -> list[Mapping[str, Any]]:
    """The weeks goal confidence kept for the race being trained for now, oldest first."""
    from .goal_confidence import ALGORITHM

    # Only this version's: another one's figures would draw a change nobody ran.
    ahead = [w for w in kept if str(w.get("date") or "") >= today.isoformat() and w.get("v") == ALGORITHM and w.get("seconds")]
    last = max(ahead, key=lambda w: w["week"], default=None)
    return sorted((w for w in ahead if (w["date"], w.get("km")) == (last["date"], last.get("km"))), key=lambda w: w["week"]) if last else []


def estimate(kept: Sequence[Mapping[str, Any]], today: date, has_goal: bool, filling: bool = False) -> dict[str, Any] | None:
    """The weekly finish times for the race being trained for, as goal confidence kept them (confidence_history)."""
    from .goal_confidence import _gap_words, finish_time

    mine = goal_weeks(kept, today)
    if len(mine) < ESTIMATES:
        if not mine and not has_goal:
            return None
        return {"wait": "Working out your past weeks."} if filling else {
            "wait": f"Your trend appears after {ESTIMATES} weeks of running.", "have": len(mine), "need": ESTIMATES}
    words, size = _gap_words(mine[0], mine[-1]["seconds"])
    since, now = _short(date.fromisoformat(mine[0]["week"])), finish_time(mine[-1]["seconds"])
    line = (f"Your estimate has held at {now} since {since}." if size == 0 else
            f"Your estimate has gone from {finish_time(mine[0]['seconds'])} to {now} since {since}, {words} {'quicker' if size > 0 else 'slower'}.")
    goal = mine[-1].get("target")
    return {"line": line, "goal": {"seconds": goal, "said": finish_time(goal)} if goal else None,
            "points": [{"week": w["week"], "seconds": w["seconds"], "said": finish_time(w["seconds"]), "score": w.get("score")} for w in mine],
            "_headline": f"Your estimated finish is {words} quicker than on {since}" if size > 0 else f"{len(mine)} weeks of estimates for your race"}


def made(rows: Sequence[Mapping[str, Any]], today: date, goal_km: float | None) -> dict[str, dict[str, Any]]:
    """Every section the runs can fill, with the headline Free is given in its place."""
    out = {}
    for key, make, say in (("trends", lambda: trends(rows, today), lambda x: _trends_headline(x, rows, today)),
                           ("records", lambda: records(rows, today), lambda x: _records_headline(x, today)),
                           ("recaps", lambda: recaps(rows, today), lambda x: _recaps_headline(x, today)),
                           ("balance", lambda: balance(rows, today, goal_km), _balance_headline)):
        found = screen._section(key, make) if rows else None
        headline = screen._section(key, functools.partial(say, found)) if found else None
        if headline:
            out[key] = {"headline": headline, "data": found}
    return out


# -- history --------------------------------------------------------------------------------------------------------------

def _token() -> str | None:
    from . import official

    token = official.current()
    return token if token and token != "local" else None


def _kept(token: str) -> dict[str, Any]:
    _, found = garmin_cache.get(token, KEPT, "")
    return found if isinstance(found, dict) and found.get("v") == VERSION else {}


def _merged(kept: Mapping[str, Any], recent: Sequence[Mapping[str, Any]], since: date, today: date) -> dict[str, Any]:
    """The kept runs with the recent list in place of what was kept of those days. `from` to `to` is what has been read: with
    a gap before `since` (a long time away), `to` stays at its end until the gap is read."""
    first = since.isoformat()
    older = [r for r in kept.get("rows") or [] if r["d"] < first]
    gap = bool(kept) and kept["to"] < (since - timedelta(days=1)).isoformat()
    return {"v": VERSION, "from": kept.get("from", first), "to": kept["to"] if gap else today.isoformat(), "empty": kept.get("empty", 0),
            "done": kept.get("done", False), "rows": [*older, *recent]}


def _next_piece(have: Mapping[str, Any], since: date, oldest: date) -> tuple[date, date] | None:
    """The next 28 days to read: a gap first, then backwards. None when there is no more to read."""
    to, start = date.fromisoformat(have["to"]), date.fromisoformat(have["from"])
    if to < since - timedelta(days=1):
        return to + timedelta(days=1), min(to + timedelta(days=PIECE_DAYS), since - timedelta(days=1))
    if have["done"] or start <= oldest:
        return None
    return start - timedelta(days=PIECE_DAYS), start - timedelta(days=1)


async def _read_older(token: str, since: date, oldest: date, today: date) -> None:
    """Read pieces one after the other behind every screen, and keep what the sections need of them."""
    REQUEST.set(None)
    BEHIND.set(True)
    # The whole answers aren't wanted again, so they don't go through the cache: years of them would fill it.
    bare = lambda c: c._client if isinstance(c, garmin_cache.CachedClient) else c  # noqa: E731
    try:
        have = await asyncio.to_thread(_kept, token)
        for _ in range(PIECES):
            piece = _next_piece(have, since, oldest) if have else None
            if not piece or gate.cooling(token) > 0:
                break
            a, b = piece[0].isoformat(), piece[1].isoformat()
            found = await server_mod._call(lambda c, a=a, b=b: bare(c).get_activities_by_date(a, b))
            rows = [r for r in await asyncio.to_thread(rows_of, [x for x in found or [] if isinstance(x, Mapping)], today) if a <= r["d"] <= b]
            have = {**have, "rows": [*(r for r in have["rows"] if not a <= r["d"] <= b), *rows]}
            if a > have["to"]:
                have["to"] = b if piece[1] < since - timedelta(days=1) else today.isoformat()
            else:
                have["from"], have["empty"] = a, 0 if rows else have["empty"] + 1
                have["done"] = have["empty"] >= EMPTY_PIECES
            if await asyncio.to_thread(store.get_user, token) is None:
                return      # the account was deleted meanwhile: nothing is written back
            await asyncio.to_thread(garmin_cache.put, token, KEPT, "", have, garmin_cache.FOREVER)
    except Exception as exc:  # noqa: BLE001 - what was read is kept, and the rest is for another visit
        log.info("progress: older runs couldn't be read (%s)", type(exc).__name__)


async def history(activities: Sequence[Mapping[str, Any]], plan: Any, since: date, today: date, deep: bool) -> tuple[list[dict[str, Any]], bool]:
    """Every run held, condensed, and whether older ones are being read right now."""
    token = _token()
    recent = await asyncio.to_thread(rows_of, activities, today, plan, token)
    if not token:
        return recent, False
    have = _merged(await asyncio.to_thread(_kept, token), recent, since, today)
    await asyncio.to_thread(garmin_cache.put, token, KEPT, "", have, garmin_cache.FOREVER)
    if server_mod._on_polar():
        return have["rows"], False      # Polar gives its last 30 days and no more: what was kept is the history
    oldest = today - timedelta(days=366 * OLDEST_YEARS if deep else FREE_DAYS)
    if token not in _READING and time.time() - _READ_AT.get(token, 0) > AGAIN_S and _next_piece(have, since, oldest):
        _READ_AT[token] = time.time()
        task = asyncio.create_task(_read_older(token, since, oldest, today))
        _READING[token] = task
        task.add_done_callback(lambda _t: _READING.pop(token, None))
    return have["rows"], token in _READING


def _stored(today: date, plan: Any) -> list[dict[str, Any]] | None:
    """All the runs of an account whose runs Daash already has; None for one whose runs are read."""
    from . import official_data

    if account := server_mod._official_only():
        return rows_of(official_data.connect_activities(account, official_data.activity_rows(account)), today, plan)
    if user := server_mod._on_suunto():
        return rows_of([screen._as_listed(server_mod.suunto_mod.summarise_workout(w))
                        for w in server_mod.SUUNTO.workouts(user, today - timedelta(days=366 * 20), today)], today, plan)
    return None


def _stamp() -> Any:
    """What says an account's stored runs changed, without opening them: its rows, and the last one written."""
    if account := server_mod._official_only():
        from . import official_data

        counts = store.official_summary_counts(account)
        return [[k, *counts[k].values()] for k in (*official_data.ACTIVITY_KINDS, "activityDetails") if k in counts]
    return "suunto" if server_mod._on_suunto() else None


def _signature(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, separators=(",", ":"), default=str).encode()).hexdigest()[:24]


async def _sections(activities: Sequence[Mapping[str, Any]] | None, plan: Any, since: date, today: date, deep: bool,
                    goal_km: float | None) -> tuple[dict[str, Any], bool]:
    """{sections: made(), first: the first run's day}, kept until what it rests on changes; and whether more is being read."""
    token, stamp = _token(), await asyncio.to_thread(_stamp)
    if activities is None:          # the runs couldn't be read: what was made last time
        found, was = await asyncio.to_thread(garmin_cache.get, token, MADE, "") if token else (False, None)
        return was["out"] if found and was.get("v") == VERSION else {"sections": {}, "first": None}, False
    if stamp is None:
        rows, reading = await history(activities, plan, since, today, deep)
    else:
        rows, reading = await asyncio.to_thread(rows_of, activities, today, plan), False
    sign = _signature(VERSION, today, goal_km, stamp, sorted((r["d"], r["id"], r["km"], r["s"], r["t"], r.get("b"), r.get("hr")) for r in rows))
    if token:
        _, was = await asyncio.to_thread(garmin_cache.get, token, MADE, "")
        if isinstance(was, dict) and was.get("sign") == sign:
            return was["out"], reading

    def work() -> dict[str, Any]:
        every = (_stored(today, plan) if stamp is not None else rows) or []
        out = {"sections": made(every, today, goal_km), "first": min((r["d"] for r in every), default=None)}
        if token:
            garmin_cache.put(token, MADE, "", {"v": VERSION, "sign": sign, "out": out}, MADE_S)
        return out
    return await asyncio.to_thread(work), reading


# -- the answer -----------------------------------------------------------------------------------------------------------

async def _fill_estimates(today: date) -> None:
    """Have goal confidence work out the weeks before it was first opened, behind the screen."""
    from . import confidence_history, goal_confidence

    REQUEST.set(None)
    BEHIND.set(True)
    try:
        await goal_confidence.weekly_estimates(today)
        # It answers before a slow read is done: wait for that too, so the next ask finds the weeks.
        still = confidence_history._FILLING.get(await asyncio.to_thread(server_mod._note_person))
        if still:
            await asyncio.wait({still}, timeout=confidence_history.LOOK_S)
    except Exception as exc:  # noqa: BLE001 - the line then says when the trend appears
        log.info("progress: past estimates couldn't be worked out (%s)", type(exc).__name__)


def _filling(token: str | None, today: date) -> bool:
    """Whether the past weekly estimates are being worked out, which this starts when it hasn't just been tried."""
    if not token:
        return False
    if token not in _FILLING and time.time() - _FILLED_AT.get(token, 0) > AGAIN_S:
        _FILLED_AT[token] = time.time()
        task = asyncio.create_task(_fill_estimates(today))
        _FILLING[token] = task
        task.add_done_callback(lambda _t: _FILLING.pop(token, None))
    return token in _FILLING


def view(found: Mapping[str, Any], goal: Mapping[str, Any] | None, state: str, hint: Mapping[str, Any] | None, today: date) -> dict[str, Any]:
    """`state`: "open" or "locked" (pro.progress_gate). Locked, a section is its title and its headline, written out here
    field by field: whatever is added to a section later stays on the server."""
    every = dict(found)
    if goal:
        data = {k: v for k, v in goal.items() if k != "_headline"}
        every["estimate"] = {"headline": goal.get("_headline") or goal["wait"], "data": data}
    keys = [k for k in TITLES if k in every]
    if state == "open":
        drawn = {k: screen._section(k, lambda k=k: progress_draw.DRAWN[k](every[k]["data"], today)) for k in keys}
        return progress_draw.in_their_unit({"locked": False, "sections": [{"key": k, "title": TITLES[k], **drawn[k]} for k in keys if drawn[k]],
                                            **({"hint": hint} if hint else {})})
    return progress_draw.in_their_unit({"locked": True, "sections": [{"key": k, "title": TITLES[k], "headline": every[k]["headline"]} for k in keys],
                                        **({"card": CARD} if keys else {}), **({"hint": hint} if hint else {})})


async def payload(activities: Sequence[Mapping[str, Any]] | None, plan: Any, since: date, today: date, state: str,
                  fitness: Mapping[str, Any] | None = None) -> tuple[dict[str, Any], bool]:
    """`deeper`, and whether older runs are being read, which makes the apps ask again shortly."""
    from . import confidence_history

    goal = screen._section("goal", lambda: native._goal_km(plan)) if plan is not None else None
    weeks = functools.partial(screen._section, "weeks", lambda: confidence_history.weeks(server_mod._note_person()))
    kept = await asyncio.to_thread(weeks) or []
    # Goal confidence's race, so the two cards speak of one; the plan's until it has scored one.
    km = next((w.get("km") for w in reversed(goal_weeks(kept, today))), None) or (goal[0] if goal else None)
    found, reading = await _sections(activities, plan, since, today, state == "open", km)
    filling = bool(goal) and len(goal_weeks(kept, today)) < ESTIMATES and _filling(_token(), today)
    if goal and not filling and len(goal_weeks(kept, today)) < ESTIMATES:
        kept = await asyncio.to_thread(weeks) or []     # they may have been worked out since the first look
    about = screen._section("estimate", lambda: estimate(kept, today, bool(goal), filling))
    first, hint = found["first"], None
    waits = bool(about and about.get("need"))
    if activities is not None and not reading and not filling and (waits or not first or first > (today - timedelta(weeks=HALF_YEAR)).isoformat()):
        href = await asyncio.to_thread(server_mod._history_link)
        if first or href:
            hint = {"text": "Your trends fill in as you run.", "link": {"label": "Import older runs with a Garmin CSV", "href": href} if href else None}
    sections = dict(found["sections"])
    line = screen._section("fitness line", lambda: fitness_line(fitness, today)) if state != "open" else None
    if line:        # open, the Fitness card is where it always was
        sections["fitness"] = {"headline": line}
    return view(sections, about, state, hint, today), reading or filling
