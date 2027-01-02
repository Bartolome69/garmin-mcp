"""Made-up runners for Goal confidence: used by the tests, scripts/confidence_eval.py and scripts/app_dev.py.

Every figure is invented. Each persona is a function of `today`, and gives what goal_confidence.assess takes, plus the
plan answer that would have produced it, so the same runner can be clicked through in the app.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Callable

HM, MAR = 21.0975, 42.195


def hms(text: str) -> int:
    parts = [int(p) for p in text.split(":")]
    return parts[0] * 3600 + parts[1] * 60 + (parts[2] if len(parts) > 2 else 0)


@dataclass
class Persona:
    name: str
    about: str
    today: date
    race: dict[str, Any] | None
    runs: list[dict[str, Any]] = field(default_factory=list)
    sessions: list[dict[str, Any]] = field(default_factory=list)
    plan_weeks: dict[date, float] = field(default_factory=dict)
    garmin: int | None = None
    past: tuple[dict[str, Any], ...] = ()
    condition: str | None = None
    provider: str = "garmin"
    miles: bool = False

    def inputs(self) -> dict[str, Any]:
        return {"today": self.today, "race": self.race, "activities": self.runs, "sessions": self.sessions,
                "garmin_seconds": self.garmin, "plan_weeks": self.plan_weeks, "past": self.past, "condition": self.condition}


class Runner:
    """Builds a history week by week. Weeks are seven-day blocks ending yesterday, newest first."""

    def __init__(self, today: date, *, easy: int, hr: int | None = 142, provider: str = "garmin") -> None:
        self.today, self.easy, self.hr, self.provider = today, easy, hr, provider
        self.rows: list[dict[str, Any]] = []
        self.made = 0

    def run(self, ago: int, km: float, pace: float, name: str = "Easy run", *, hr: int | None = None, race: bool = False,
            kind: str = "running", hour: int = 8, climb: float | None = None) -> str:
        self.made += 1
        n = 1000 + self.made
        aid = f"i{n}" if self.provider == "intervals" else 90_000_000 + n
        start = datetime.combine(self.today - timedelta(days=ago), datetime.min.time()).replace(hour=hour)
        if race:  # raced that day instead of whatever was planned
            self.rows = [r for r in self.rows if r["startTimeLocal"][:10] != start.date().isoformat()]
        row: dict[str, Any] = {
            "activityId": aid, "activityName": name, "activityType": {"typeKey": kind},
            "startTimeLocal": start.isoformat(sep=" "), "distance": round(km * 1000, 1), "duration": round(km * pace, 1),
        }
        if self.hr is not None:
            row["averageHR"] = hr or self.hr
            row["maxHR"] = row["averageHR"] + 14
        if climb is not None:
            row["elevationGain"] = climb
        if race:
            row["eventType"] = {"typeKey": "race"}
        self.rows.append(row)
        return str(aid)

    def weeks(self, volumes: list[float], longs: list[float], *, days: int = 4, tempo: str | None = "Tempo run",
              tempo_pace: float | None = None) -> "Runner":
        """volumes and longs are newest week first. Long run on the week's last day, the faster run three days before."""
        for w, (total, long) in enumerate(zip(volumes, longs)):
            if total <= 0:
                continue
            base = 7 * w + 1
            if long:
                self.run(base, long, self.easy + 5, "Long run", hr=(self.hr or 0) + 4 or None)
            left = total - long
            rest = days - (1 if long else 0)
            if tempo and rest > 1:
                km = max(3.0, left / rest)
                self.run(base + 3, km, tempo_pace or self.easy * 0.86, tempo, hr=(self.hr or 0) + 18 or None)
                left, rest = left - km, rest - 1
            for i in range(rest):
                if left / rest >= 1:
                    self.run(base + (1, 2, 4, 5, 6)[i % 5], left / rest, self.easy + (i % 3) * 3)
        return self


def plan_for(today: date, race_day: date, volumes: Callable[[date], float], longs: Callable[[date], float], rows: list[dict[str, Any]],
             *, weeks_back: int = 6, days: int = 4, missed: tuple[int, ...] = (), quality: str = "threshold") -> tuple[list[dict[str, Any]], dict[date, float]]:
    """A plan of `days` sessions a week, with the past marked against the runs. `missed`: days ago of sessions to miss."""
    monday = today - timedelta(days=today.weekday())
    # The same weekdays Runner.weeks runs on, whatever day today is.
    kinds = {(today - timedelta(days=ago)).weekday(): kind for ago, kind in ((1, "long"), (4, quality), (2, "easy"), (3, "easy"), (5, "easy"), (6, "easy"))[:days]}
    sessions, weeks = [], {}
    at = monday - timedelta(weeks=weeks_back)
    while at <= race_day:
        long, total = longs(at), volumes(at)
        each = max(3.0, (total - long) / (days - 1))
        weeks[at] = round(each * (days - 1) + long, 1)
        for day, kind in sorted(kinds.items()):
            on, km = at + timedelta(days=day), long if kind == "long" else each
            if on >= race_day:
                continue
            row: dict[str, Any] = {"date": on.isoformat(), "type": kind, "name": kind.capitalize(), "kind": "run",
                                   "planned_km": round(km, 1), "optional": False}
            if on < today:
                near = [r for r in rows if r["startTimeLocal"][:10] == on.isoformat()]
                row["status"] = "missed" if (today - on).days in missed or not near else "done"
                if row["status"] == "done":
                    row["actual_km"] = round(near[0]["distance"] / 1000, 1)
                    row["activity_id"] = near[0]["activityId"]
            else:
                row["status"] = "today" if on == today else "ahead"
            sessions.append(row)
        at += timedelta(weeks=1)
    return sessions, weeks


def goal(today: date, weeks: float, km: float, target: str | None, name: str = "Riverside Marathon") -> dict[str, Any]:
    day = today + timedelta(days=round(weeks * 7))
    if weeks >= 2:  # a Sunday
        day += timedelta(days=6 - day.weekday())
    return {"name": name, "date": day.isoformat(), "km": km, "target": target}


def ramp(top: float, weeks: int, now_share: float, floor: float = 0.6) -> list[float]:
    """A build, newest week first: from floor*top up to now_share*top, with an easier week every fourth."""
    out = []
    for w in range(weeks):
        full = top * (now_share - (now_share - floor) * w / max(1, weeks - 1))
        out.append(round(full * (0.75 if w % 4 == 2 else 1), 1))
    return out


def personas(today: date = date(2026, 10, 7)) -> dict[str, Persona]:
    found: dict[str, Persona] = {}

    def keep(p: Persona) -> None:
        found[p.name] = p

    # -- marathon ------------------------------------------------------------------------------------
    r = Runner(today, easy=285, hr=140).weeks(ramp(92, 16, .95), ramp(30, 16, .95, .6), days=6, tempo_pace=228)
    r.run(20, HM, hms("1:16:30") / HM, "City Half", hr=170, race=True)
    r.run(55, 10, 34.6 * 6, "Autumn 10K", hr=174, race=True)
    peak = lambda top: (lambda d: top)  # noqa: E731
    s, w = plan_for(today, today + timedelta(weeks=8), peak(88), peak(29), r.rows, days=6)
    keep(Persona("marathon-240", "2:40 marathoner, 8 weeks out, plan followed, half in 1:16", today,
                 goal(today, 8, MAR, "2:40"), r.rows, s, w, hms("2:41:00")))

    r = Runner(today, easy=315, hr=143).weeks(ramp(66, 14, .85), ramp(28, 14, .85, .55), days=5, tempo_pace=258)
    r.run(27, HM, hms("1:25:40") / HM, "Harbour Half", hr=168, race=True)
    keep(Persona("marathon-sub3", "\"sub 3\" marathoner, no plan in the calendar, 10 weeks out", today,
                 goal(today, 10, MAR, "sub 3:00"), r.rows))

    r = Runner(today, easy=355, hr=146).weeks(ramp(48, 12, .8), ramp(24, 12, .85, .5), days=4, tempo_pace=300)
    r.run(34, 10, 45.5 * 6, "Town 10K", hr=171, race=True)
    s, w = plan_for(today, today + timedelta(weeks=9), peak(40), peak(21), r.rows, missed=(1, 4, 8, 13))
    keep(Persona("marathon-330", "3:30 marathoner, 9 weeks out, some sessions missed", today, goal(today, 9, MAR, "3:30"), r.rows, s, w))

    r = Runner(today, easy=430, hr=149).weeks(ramp(36, 12, .9), ramp(24, 12, .9, .5), days=4, tempo=None)
    keep(Persona("marathon-430-range", "4:30 marathoner with a range as target, easy running only", today,
                 goal(today, 6, MAR, "4:25 to 4:35"), r.rows))

    r = Runner(today, easy=455, hr=152).weeks(ramp(22, 9, .9), ramp(12, 9, .95, .5), days=3, tempo=None)
    keep(Persona("beginner-finish", "First marathon, wants to finish, 16 weeks out", today, goal(today, 16, MAR, "finish"), r.rows))

    r = Runner(today, easy=390, hr=147).weeks([30, 29, 24, 28, 27, 22, 26, 25], [14, 13, 10, 13, 12, 10, 12, 11], days=4)
    r.run(15, 5, 25.2 * 12, "parkrun", hr=172, race=True)
    keep(Persona("very-ambitious-short", "Wants 3:00 five weeks out, training points well over 4:00", today,
                 goal(today, 5, MAR, "3:00"), r.rows))
    keep(Persona("very-ambitious-early", "The same runner with 24 weeks to go", today, goal(today, 24, MAR, "3:00"), r.rows))

    r = Runner(today, easy=300, hr=139).weeks(ramp(74, 14, .95), ramp(30, 14, 1, .6), days=5, tempo_pace=245)
    r.run(22, HM, hms("1:20:30") / HM, "Coast Half", hr=168, race=True)
    keep(Persona("conservative-goal", "Fit for about 2:52, aiming for 3:15", today, goal(today, 7, MAR, "3:15"), r.rows))
    keep(Persona("no-target", "The same runner with no target set", today, goal(today, 7, MAR, None), r.rows))
    keep(Persona("unreadable-target", "The same runner with a target that isn't a time", today, goal(today, 7, MAR, "fast"), r.rows))
    keep(Persona("implausible-target", "The same runner with 1:15 typed for a marathon", today, goal(today, 7, MAR, "1:15"), r.rows))
    keep(Persona("intervals-miles", "The same training from Intervals.icu, read in miles", today, goal(today, 7, MAR, "2:55"),
                 [{**x, "activityId": f"i{n}"} for n, x in enumerate(r.rows)], provider="intervals", miles=True))
    keep(Persona("injured", "The same runner with an injury noted", today, goal(today, 7, MAR, "2:50"), r.rows, condition="injury"))
    keep(Persona("not-100", "The same runner after making sessions easier this week", today, goal(today, 7, MAR, "2:50"), r.rows,
                 condition="easing"))
    keep(Persona("past-build", "The same runner, who ran 2:45 off a known build", today, goal(today, 7, MAR, "2:50"), r.rows, past=(
        {"date": "2025-10-19", "km": 42.2, "seconds": hms("2:45:10"), "avg_km": 78, "peak_km": 96, "longest_km": 34, "weeks": 14},
        {"date": "2024-10-20", "km": 42.2, "seconds": hms("2:58:30"), "avg_km": 64, "peak_km": 80, "longest_km": 31, "weeks": 13})))

    # The same build at three points: early, the peak week, taper and race week, then after.
    def at(weeks_out: float, longs: list[float], volumes: list[float], done: bool = False) -> Persona:
        r = Runner(today, easy=335, hr=144).weeks(volumes, longs, days=5, tempo_pace=278)
        r.run(24 if weeks_out > 1 else 38, HM, hms("1:33:30") / HM, "Park Half", hr=169, race=True)
        if done:
            r.run(4, 42.4, hms("3:17:20") / 42.4, "Riverside Marathon", hr=163, race=True)
        return Persona("", "", today, goal(today, weeks_out, MAR, "3:15"), r.rows)

    build, long = ramp(64, 14, 1), ramp(31, 14, 1, .5)
    for name, about, p in (
        ("early-build", "3:15 marathoner, 15 weeks out, just starting", at(15, [16, 15, 12, 15, 14, 13, 12, 12], [40, 39, 30, 38, 37, 30, 35, 34])),
        ("peak-week", "The same runner in the biggest week, 4 weeks out", at(4, long, build)),
        ("taper", "The same runner in the taper, 12 days out", at(12 / 7, [18, *long], [44, *build])),
        ("race-week", "The same runner, 3 days out", at(3 / 7, [12, 19, *long], [28, 42, *build])),
        ("after-race", "The same runner, 4 days after", at(-4 / 7, [0, 19, *long], [10, 42, *build], done=True)),
    ):
        p.name, p.about = name, about
        keep(p)

    r = Runner(today, easy=340, hr=145).weeks([18, 14, 0, 0, 0, 52, 54, 40, 50, 48, 46, 45], [8, 7, 0, 0, 0, 24, 22, 16, 21, 20, 18, 18], days=4)
    r.run(50, 10, 42 * 6, "Night 10K", hr=172, race=True)
    keep(Persona("back-from-break", "Three weeks off, running again for two", today, goal(today, 12, MAR, "3:20"), r.rows))

    # -- the shorter races ----------------------------------------------------------------------------
    r = Runner(today, easy=320, hr=141).weeks(ramp(46, 12, .95), ramp(17, 12, .95, .7), days=5, tempo_pace=262)
    r.run(16, 10, 41.2 * 6, "Canal 10K", hr=172, race=True)
    r.run(44, 5, 20.2 * 12, "parkrun", hr=175, race=True)
    keep(Persona("half-130", "Half marathoner aiming for 1:30", today, goal(today, 6, HM, "1:30", "Autumn Half"), r.rows))

    r = Runner(today, easy=375, hr=148).weeks([26, 25, 20, 25, 24, 23, 18, 22], [9, 9, 7, 9, 8, 8, 6, 8], days=4)
    r.run(9, 5, 24.1 * 12, "parkrun", hr=174, race=True)
    r.run(65, 5, 25 * 12, "parkrun", hr=175, race=True)
    keep(Persona("10k-50", "10K in 49:00 with no name of its own", today, goal(today, 5, 10, "49:00", "10 km"), r.rows))
    keep(Persona("5k-2330", "Parkrun runner after 23:30", today, goal(today, 4, 5, "23:30", "Parkrun PB"), r.rows))

    r = Runner(today, easy=420, hr=150).weeks([14, 13, 12, 10, 9, 8], [6, 5.5, 5, 4.5, 4, 4], days=3, tempo=None)
    keep(Persona("first-10k", "First race ever, six weeks of running, no target", today, goal(today, 6, 10, None, "Charity 10K"), r.rows))

    r = Runner(today, easy=335, hr=142).weeks(ramp(48, 12, .95), ramp(18, 12, .95, .7), days=5, tempo_pace=272)
    r.run(38, 10, 43.6 * 6, "Bridge 10K", hr=171, race=True)
    r.run(3, 10, 41.4 * 6, "River 10K", hr=173, race=True)
    keep(Persona("fresh-race", "A 10K best three days ago, half in 6 weeks", today, goal(today, 6, HM, "1:32", "Meadow Half"), r.rows))

    # -- the awkward ones --------------------------------------------------------------------------------
    r = Runner(today, easy=345, hr=None).weeks(ramp(45, 12, .9), ramp(20, 12, .9, .6), days=4, tempo_pace=290)
    r.run(30, 10, 43.5 * 6, "Lake 10K", race=True)
    keep(Persona("no-heart-rate", "No heart rate on any run", today, goal(today, 6, HM, "1:36", "Lake Half"), r.rows))

    r = Runner(today, easy=330, hr=144).weeks(ramp(50, 12, .9), ramp(20, 12, .9, .6), days=5, tempo="역치 런", tempo_pace=268)
    keep(Persona("korean-names", "Korean workout names, no race", today, goal(today, 6, HM, "1:32", "서울 하프"), r.rows))

    r = Runner(today, easy=350, hr=145).weeks([44, 42], [18, 16], days=4)
    keep(Persona("official-two-weeks", "Official Garmin with two weeks of data", today, goal(today, 10, MAR, "3:30"), r.rows, provider="official"))

    keep(Persona("sparse", "Two runs on record", today, goal(today, 8, HM, "1:55", "Spring Half"),
                 Runner(today, easy=380).weeks([11], [6], days=2, tempo=None).rows))

    r = Runner(today, easy=335, hr=144).weeks(ramp(52, 12, .9), ramp(20, 12, .9, .6), days=5, tempo_pace=275)
    r.run(18, 10, 42 * 6, "Hill 10K", hr=171, race=True)
    clean = [dict(x) for x in r.rows]
    keep(Persona("clean-twin", "The runner below without the bad recordings", today, goal(today, 7, HM, "1:33", "Valley Half"), clean))
    r.run(6, 21.1, 95, "Morning Run", hr=140)          # 1:35 a km: a GPS jump
    r.run(9, 5.0, 185, "Morning Run", hr=139)          # quicker than this runner could be
    twin = dict(next(x for x in r.rows if x["activityName"] == "Long run"))
    r.rows.append({**twin, "activityId": 777, "distance": twin["distance"] * 1.004})
    r.run(12, 9, 1100, "Walk home, watch left on", hr=95)
    keep(Persona("glitch-duplicate", "A GPS jump, a duplicate and a watch left on", today, goal(today, 7, HM, "1:33", "Valley Half"), r.rows))

    r = Runner(today, easy=360, hr=146).weeks(ramp(55, 12, .95), ramp(26, 12, .95, .6), days=5)
    keep(Persona("ultra", "50 km race", today, goal(today, 8, 50, "5:00", "Forest Ultra"), r.rows))
    keep(Persona("odd-15k", "15 km race", today, goal(today, 5, 15, "1:10", "Island 15"), r.rows))
    keep(Persona("odd-30k", "30 km race", today, goal(today, 7, 30, "2:35", "Lakes Classic"), r.rows))
    keep(Persona("no-goal", "No race on the plan", today, None, r.rows))
    return found


def plan_answer(p: Persona) -> dict[str, Any]:
    """The get_plan answer this persona would have, for the app's own screens."""
    if not p.race:
        return {"weeks": [], "races": []}
    by_week: dict[date, list[dict[str, Any]]] = {}
    for s in p.sessions:
        day = date.fromisoformat(s["date"])
        by_week.setdefault(day - timedelta(days=day.weekday()), []).append(s)
    race = {"name": p.race["name"], "date": p.race["date"], "distance_km": p.race["km"], "target": p.race["target"], "tier": "goal"}
    return {"races": [race], "weeks": [{"starts": m.isoformat(), "planned_km": p.plan_weeks.get(m), "sessions": rows}
                                       for m, rows in sorted(by_week.items())]}


def earlier_weeks(p: Persona) -> list[dict[str, Any]]:
    """The past weeks as the server works them out for someone opening it today (confidence_history.fill)."""
    from garmin_mcp import confidence_history

    made, before = [], None
    for sunday in confidence_history.past_sundays(p.today) if p.race else ():
        row = confidence_history.as_of(sunday, p.inputs(), p.runs, before)
        if row:
            made.append(row)
            before = {"band": row["band"], "target_seconds": row["target"], "algorithm": row["v"]}
    return made


def screen_answer(p: Persona, hooks: bool = False) -> dict[str, Any]:
    """The whole answer a screen gets for this persona, trend and all (goal_confidence.payload without the reads). hooks: with
    the lines for Free's locked rows, which pro.confidence_teaser turns into what Free is sent."""
    from garmin_mcp import confidence_change, confidence_feel, confidence_history, confidence_hooks, goal_confidence, share

    kept = earlier_weeks(p)
    facts: dict[str, Any] = {}
    got = goal_confidence.assess(**p.inputs(), facts=facts)
    got["change"] = confidence_change.since_last_week(got, facts, p.inputs())
    kept = confidence_history.with_week(kept, got, p.today) or kept
    got.update({"trend": confidence_history.trend(kept, got), "feel": confidence_feel.view((), got, p.today),
                "import_history": "https://example.test/history?u=demo&s=demo" if p.provider == "official" else None,
                "can_target": got["state"] in ("ok", "insufficient"), "today": p.today.isoformat(), "units": "mi" if p.miles else "km"})
    got["trend_wait"] = (f"Your trend appears after {confidence_history.TREND_FROM} weeks of running."
                         if got["estimate"] and not got["trend"] else None)
    if hooks:
        got["hooks"] = confidence_hooks.made(got, facts)
    return share.miles_json(got) if p.miles else got


# The ones the apps' own tests and the screenshots draw (tests/fixtures/confidence.json).
DRAWN = ("marathon-330", "conservative-goal", "very-ambitious-short", "taper", "beginner-finish", "past-build", "intervals-miles",
         "official-two-weeks", "injured", "fresh-race", "back-from-break", "unreadable-target", "after-race", "ultra", "sparse", "no-goal")


def install(name: str, person: str, today: date) -> Persona:
    """Make Goal confidence, and only it, read this persona for a local server (scripts/app_dev.py): its plan, its
    runs, a trend from its earlier weeks, and its past builds. The other screens keep the demo runner."""
    import json

    from garmin_mcp import confidence_history, goal_confidence, native, plan_builder, store

    every = personas(today)
    if name not in every:
        raise SystemExit(f"No persona {name!r}. There are: {', '.join(every)}")
    p = every[name]

    async def plan() -> dict[str, Any]:
        return plan_answer(p)

    async def runs(since: date, _today: date) -> list[dict[str, Any]]:
        return [r for r in p.runs if r["startTimeLocal"][:10] >= since.isoformat()]

    async def prediction(_km: float) -> int | None:
        return p.garmin

    goal_confidence._read_plan, goal_confidence._read_runs, native._garmin_prediction = plan, runs, prediction
    goal_confidence._condition = lambda *_: p.condition
    kept = earlier_weeks(p)
    confidence_history.keep_week(person, kept)
    store.save_confidence_note(person, "builds", json.dumps(
        {d: {"at": 4_000_000_000, "ok": True, "builds": list(p.past) if d == "marathon" else []} for d in plan_builder.DISTANCES}))
    return p
