"""Cases the app's TypeScript engines must answer exactly as the server's Python ones do.

Writes garmin_mcp/domain/fixtures/*.json from the Python engines; the app's
tests (mobile/src/domain/*.test.ts) read the same files. --check fails when the
Python engines no longer produce what's committed, so a change on one side
can't land without the other.

    python3 scripts/domain_fixtures.py          # rewrite the fixtures
    python3 scripts/domain_fixtures.py --check  # CI

Dates. Nothing here reads the clock, so --check gives the same answer on any day.
The persona's days are all written as offsets from one Monday, ANCHOR, and every
fixture that holds persona dates says so ("_anchor", and "_today", the persona's
own today): the app moves them by whole weeks to the phone's current week, so its
sample data is never a frozen calendar. The sample goal race is a real race on its
real date (SAMPLE_RACE), which is not moved. sample_plan.json holds the generated
plan with no dates at all (weeks by number, sessions by weekday).
"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import math  # noqa: E402
from datetime import datetime, time  # noqa: E402

from datetime import timezone  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

from garmin_mcp.purpose import purpose  # noqa: E402
from garmin_mcp import plan_builder  # noqa: E402
from garmin_mcp import injury_words  # noqa: E402
from garmin_mcp.domain import adjust, backtoback, coach_guard, connections, dedupe, onboarding, paces, plan_frame, postrun, proposal  # noqa: E402
from garmin_mcp.domain import workout as workout_rules  # noqa: E402
from garmin_mcp.domain.model import Activity, finish_time, mmss  # noqa: E402
from garmin_mcp.domain.load import band  # noqa: E402
from garmin_mcp.domain.model import Session  # noqa: E402

OUT = ROOT / "garmin_mcp" / "domain" / "fixtures"

# The Monday every persona date is counted from, and the persona's own today (the Friday
# of that week). Move ANCHOR and every persona fixture moves with it.
ANCHOR = date(2026, 11, 23)
TODAY = ANCHOR + timedelta(days=4)
# The sample goal: a real race on its real date. The London Marathon is on Sunday 25 April 2027.
SAMPLE_RACE = {"name": "London Marathon", "date": "2027-04-25", "km": 42.195, "target": "3:15"}
# The sample plan is the 20-week one, starting Mon 7 Dec 2026. From the persona's own day (Fri 27 Nov)
# the engine would now make 21 weeks (plans run to 26), so the sample says where it starts.
SAMPLE_STARTS = date(2026, 12, 7)


def day(offset: int) -> date:
    """A persona day: `offset` days from ANCHOR's Monday."""
    return ANCHOR + timedelta(days=offset)


def paces_cases() -> list[dict]:
    races = [(10, 2610, "2026-10-12"), (10, 2700, None), (5, 1230, "2026-09-05"), (21.0975, 5400, "2026-04-26"),
             (42.195, 11700, "2026-04-26"), (15, 3900, None), (10, 3600, None)]
    out = []
    for km, secs, when in races:
        for step in range(-paces.MAX_STEP, paces.MAX_STEP + 1):   # the app's Easier/Harder reach
            p = paces.paces(km, secs, race_date=date.fromisoformat(when) if when else None, step=step)
            case = {"race_km": km, "race_seconds": secs, "race_date": when, "step": step,
                    "zones": {z: list(v) for z, v in p.zones.items()}, "basis": p.basis}
            if step == 0:
                # The workout editor's five efforts, from the same race.
                case["efforts"] = {e: list(v) for e, v in paces.efforts(km, secs).items()}
            out.append(case)
    return out


def _week(monday: date, spec, prefix):
    return [Session(monday + timedelta(days=d), t, t, km, None, id=f"{prefix}{d}") for d, t, km in spec]


def backtoback_cases() -> list[dict]:
    monday = ANCHOR
    plans = {
        "spread": _week(monday, [(1, "tempo", 10), (3, "easy", 8), (4, "intervals", 9), (6, "long", 22)], "a"),
        "long_hard": _week(monday, [(1, "easy", 8), (3, "tempo", 10), (5, "intervals", 9), (6, "long", 28)], "b"),
        "race_week": _week(monday, [(0, "easy", 6), (2, "tempo", 8), (4, "easy", 5), (6, "race", 21.1)], "c"),
        "five_day": _week(monday, [(0, "easy", 8), (1, "intervals", 10), (3, "tempo", 10), (4, "easy", 6),
                                   (6, "long", 26)], "d"),
    }
    out = []
    for name, plan in plans.items():
        sessions = [{"id": s.id, "date": s.date.isoformat(), "type": s.type, "distance_km": s.distance_km} for s in plan]
        out.append({"plan": name, "sessions": sessions, "move": None,
                    "clashes": [c.message for c in backtoback.clashes(plan)]})
        for s in plan:
            for d in range(7):
                to = monday + timedelta(days=d)
                if to == s.date:
                    continue
                out.append({"plan": name, "sessions": sessions, "move": {"id": s.id, "to": to.isoformat()},
                            "clashes": [c.message for c in backtoback.check_move(plan, s.id, to)]})
    return out


# The design's persona (build prompt, section 16), as the app's Plan fixture has it
# (mobile/src/features/plan/fixture.ts, same session ids): week 4 to week 7, today
# Fri 27 Nov. Rest days have no session.
NUMBERS = {day(0): 4, day(7): 5, day(14): 6, day(21): 7}


def _s(offset: int, kind: str, title: str, km: float | None = None, minutes: float | None = None) -> Session:
    return Session(day(offset), kind, title, km, minutes, id=f"{day(offset).isoformat()}-{kind}")


PERSONA = [
    _s(1, "easy", "8 km easy + strides", 8), _s(2, "intervals", "6 × 800 m", 10),
    _s(3, "easy", "9 km run club", 8), _s(4, "tempo", "3 × 2 km at threshold", 10),
    _s(5, "strength", "Full body (runner)", None, 27), _s(6, "long", "Long 18 km easy", 18),
    _s(8, "easy", "8 km easy", 8), _s(9, "intervals", "10 × 400 m", 9.5),
    _s(10, "easy", "10 km easy", 10), _s(12, "easy", "8 km easy", 8),
    _s(13, "long", "Long 20 km easy", 20),
    _s(15, "easy", "8 km easy", 8), _s(16, "tempo", "4 × 2 km at threshold", 12),
    _s(17, "easy", "10 km easy", 10), _s(19, "easy", "8 km easy", 8),
    _s(20, "long", "Long 22 km easy", 22),
    _s(22, "easy", "10 km easy", 10), _s(23, "intervals", "6 × 1 km", 12),
    _s(24, "easy", "10 km easy", 10), _s(26, "easy", "10 km easy", 10),
    _s(27, "long", "Long 26 km with 10 at marathon pace", 26),
]
# Week 7's planned volume before the extra kilometres crept in: its band's top is the trim's limit.
WEEK7_INTENDED_KM = 58


def proposal_cases() -> dict:
    """What the server proposes for the persona: the app's development fixture, from the real engines."""
    out = {}
    for reason in ("unwell", "niggle", "travelling", "busy", "race_moved"):
        for back in range(7):
            since = TODAY - timedelta(days=back)
            a = adjust.adjust(PERSONA, reason, since, today=TODAY)
            out[f"life:{reason}:{since.isoformat()}"] = proposal.view(a, PERSONA, TODAY, since=since, numbers=NUMBERS)
    for name, make in (("easier", adjust.easier), ("rest", adjust.rest), ("swap", adjust.swap)):
        out[name] = proposal.view(make(PERSONA, TODAY), PERSONA, TODAY, numbers=NUMBERS)
    week7 = day(21)
    limit = band(WEEK7_INTENDED_KM)[1]
    out[f"trim:{week7.isoformat()}"] = proposal.view(adjust.trim(PERSONA, week7, limit, TODAY, number=7), PERSONA, TODAY,
                                                     focus=week7, numbers=NUMBERS, id=f"trim-{week7.isoformat()}")
    return out


# The persona's recorded runs, as a watch would have them: 2 s samples. Built so the
# numbers match the plan fixture's rows ("Intervals · 11.2 km · reps 4:01 /km").
ZONE_TOPS = (130, 145, 155, 165)        # bpm: Z1 under 130 ... Z5 from 165


def _record(segments, start_lat=51.5045, start_lon=-0.1700, turns=(1.3, 3)):
    """segments: (kind, metres, s/km, hr_from, hr_to, hr_shape, cadence). Returns samples, laps and zone seconds."""
    samples, laps, zones = [], [], [0.0] * 5
    t = d = 0.0
    total = sum(seg[1] for seg in segments)
    for kind, metres, pace, h0, h1, shape, cad in segments:
        start_d, start_t, end_d = d, t, d + metres
        while d < end_d - 1e-6:
            dt = min(2.0, (end_d - d) * pace / 1000)   # the last step of a lap only as long as it needs
            d = min(end_d, d + dt / pace * 1000)
            t += dt
            x = t - start_t
            if shape == "rise":
                hr = h0 + (h1 - h0) * (1 - math.exp(-x / 20))
            elif shape == "fall":
                hr = h1 + (h0 - h1) * math.exp(-x / 25)
            else:
                hr = h0 + (h1 - h0) * (d - start_d) / metres
            u = d / total
            samples.append(postrun.Sample(
                t=round(t, 1), d=round(d, 1), hr=round(hr), cadence=cad,
                elevation=round(22 + 6 * math.sin(d / 900) + 3 * math.sin(d / 250), 1),
                lat=round(start_lat + 0.006 * math.sin(2 * math.pi * u * turns[0]), 6),
                lon=round(start_lon + 0.03 * u + 0.004 * math.sin(2 * math.pi * u * turns[1]), 6)))
            zones[sum(hr >= top for top in ZONE_TOPS)] += dt
        laps.append(postrun.Lap(kind, start_d, end_d))
    return samples, laps, zones


def postrun_cases() -> dict:
    """The post-run screen for the persona's runs this week: the app's development fixture, from the real engine."""
    reps = [(238, 164), (241, 165), (240, 166), (240, 168), (244, 168), (242, 172)]
    segs = [("warmup", 2000, 340, 118, 138, "line", 168)]
    for i, (pace, peak) in enumerate(reps):
        segs.append(("work", 800, pace, 128 if i else 138, peak, "rise", 184 if i < 5 else 182))
        if i < len(reps) - 1:
            segs.append(("recovery", 400, 380, peak, 124, "fall", 162))
    segs.append(("cooldown", 2400, 345, 130, 138, "line", 166))
    samples, laps, zones = _record(segs)
    intervals = postrun.Run(id=f"{day(2).isoformat()}-run", start=datetime.combine(day(2), time(6, 30)), type="intervals",
                            title="6 × 800 m", samples=samples, laps=laps, zone_seconds=zones,
                            session_id=f"{day(2).isoformat()}-intervals",
                            planned=postrun.Planned(distance_km=11.0, pace=(238, 248), reps=6, rep_words="6 × 800 m"))
    km_paces = [318, 317, 316, 315, 314, 313, 312, 310, 309]
    segs = [("run", 1000 if i < 8 else 1200, p, 136 + i, 137 + i, "line", 172 + (i > 5)) for i, p in enumerate(km_paces)]
    samples, laps, zones = _record(segs, start_lat=51.5310, start_lon=-0.1540, turns=(0.6, 1.5))
    club = postrun.Run(id=f"{day(3).isoformat()}-run", start=datetime.combine(day(3), time(18, 45)), type="easy",
                       title="9 km run club", samples=samples, laps=(), zone_seconds=zones,
                       session_id=f"{day(3).isoformat()}-easy",
                       planned=postrun.Planned(distance_km=9.0, pace=(327, 370)))
    easy = [("run", 1000 if i < 7 else 300, p, 134 + i // 2, 135 + i // 2, "line", 170) for i, p in enumerate([314, 313, 312, 312, 311, 312, 311, 310])]
    easy += [("strides", 100, 200, 140, 158, "rise", 192) if k % 2 == 0 else ("recovery", 100, 600, 158, 132, "fall", 150) for k in range(7)]
    samples, laps, zones = _record(easy, start_lat=51.5190, start_lon=-0.1880, turns=(2.1, 0.8))
    strides = postrun.Run(id=f"{day(1).isoformat()}-run", start=datetime.combine(day(1), time(7, 10)), type="easy",
                          title="8 km easy + strides",
                          samples=samples, laps=[postrun.Lap("run", 0, 7300)] + [lap for lap in laps if lap.kind != "run"],
                          zone_seconds=zones, session_id=f"{day(1).isoformat()}-easy",
                          planned=postrun.Planned(distance_km=8.0, pace=(327, 370)))
    return {r.session_id: postrun.view(r) for r in (strides, intervals, club)}


# The persona's sources this month (build prompt, section 16, and the Connections board):
# Garmin live, COROS via Intervals.icu live, the phone's health store reading only. Every
# source the persona has is connected and working: a banner about a source only ever
# appears for a real one that needs it, so the sample shows none. (The reconnect state's
# words are held by tests/domain_test.py with a connection made there.)
# Two runs arrived twice: Thursday's from the phone, last Sunday's from COROS.
LON = ZoneInfo("Europe/London")
NOW = datetime.combine(TODAY, time(7, 30), tzinfo=LON)


def _act(id_: str, provider: str, when: str | int, hhmm: str, km: float, minutes: float, tz=LON, shift_s: float = 0) -> Activity:
    """`when`: a persona day as an offset from ANCHOR (its id then carries that day's month and day,
    "g" for offset -19 is "g-1104"), or a fixed ISO date for an edge case that isn't the persona's."""
    h, m = map(int, hhmm.split(":"))
    d = day(when) if isinstance(when, int) else date.fromisoformat(when)
    if isinstance(when, int):
        id_ = f"{id_}-{d:%m%d}"
    start = datetime.combine(d, time(h, m), tzinfo=tz) + timedelta(seconds=shift_s)
    return Activity(id_, provider, start, km * 1000, minutes * 60)


PERSONA_RUNS = [
    _act("g", "garmin", -19, "06:40", 10.0, 52), _act("g", "garmin", -15, "08:00", 14.0, 77),
    _act("g", "garmin", -12, "06:35", 9.0, 46), _act("g", "garmin", -8, "08:10", 15.0, 82),
    _act("g", "garmin", -6, "06:45", 8.0, 42), _act("g", "garmin", -5, "06:30", 10.0, 49),
    _act("g", "garmin", -4, "18:40", 8.0, 42), _act("g", "garmin", -2, "09:00", 6.0, 33),
    _act("g", "garmin", -1, "08:15", 16.0, 88), _act("g", "garmin", 1, "07:10", 8.0, 42),
    _act("g", "garmin", 2, "06:30", 11.2, 57), _act("g", "garmin", 3, "18:45", 9.2, 48),
    # Also from the phone's health store: the run club 12 s later, 0.3% shorter; a walk that is only there.
    _act("h", "health", 3, "18:45", 9.17, 48, shift_s=12), _act("h", "health", -3, "12:30", 3.1, 38),
    # Also from COROS via Intervals.icu, recorded in UTC: Sunday's long run, 20 s earlier, 0.3% longer.
    _act("i", "intervals", -1, "08:14", 16.05, 88, tz=timezone.utc, shift_s=40),
]


def _persona_connections(phone: str) -> list:
    health_name = "Apple Watch" if phone == "ios" else "Pixel Watch"
    return [
        connections.Connection("garmin", "Garmin", "direct", "live", activities=True, sleep=True, hrv=True, send=True,
                               device="Forerunner 965", last_sync=datetime.combine(TODAY, time(7, 2), tzinfo=LON)),
        connections.Connection("intervals", "COROS", "intervals", "live", activities=True,
                               last_sync=datetime.combine(day(1), time(21, 15), tzinfo=LON)),
        connections.Connection("health", health_name, "health", "live", activities=True, sleep=True,
                               last_sync=datetime.combine(TODAY, time(6, 58), tzinfo=LON)),
    ]


def connections_cases() -> dict:
    """The Connections screen for the persona, per phone: the app's development fixture, from the real engines."""
    return {phone: connections.view(_persona_connections(phone), ["garmin", "health", "intervals"], PERSONA_RUNS, NOW,
                                    coming=["Polar", "Suunto"]) for phone in ("ios", "android")}


def dedupe_cases() -> list[dict]:
    """The merge, for the app's twin: every source order, with and without a pair kept apart, across time zones."""
    orders = [["garmin", "health", "intervals"], ["health", "garmin", "intervals"], ["intervals", "health", "garmin"],
              ["garmin"], []]
    extra = [  # edges: exactly 60 s apart and 2% shorter (merged); 61 s or 2.1% (not); same source twice (never)
        _act("e-a", "garmin", "2026-11-12", "07:00", 10.0, 50), _act("e-b", "health", "2026-11-12", "07:01", 9.8, 50),
        _act("e-c", "garmin", "2026-11-13", "07:00", 10.0, 50), _act("e-d", "health", "2026-11-13", "07:00", 10.0, 50, shift_s=61),
        _act("e-e", "garmin", "2026-11-14", "07:00", 10.0, 50), _act("e-f", "intervals", "2026-11-14", "07:00", 9.79, 50),
        _act("e-g", "garmin", "2026-11-16", "07:00", 5.0, 25), _act("e-h", "garmin", "2026-11-16", "07:00", 5.0, 25, shift_s=5),
        # A DST-free UTC record of a London run an hour "later" on the clock: the same instant.
        _act("e-i", "garmin", "2026-07-05", "08:00", 12.0, 60), _act("e-j", "intervals", "2026-07-05", "07:00", 12.0, 60, tz=timezone.utc),
    ]
    acts = PERSONA_RUNS + extra
    out = []
    for order in orders:
        for apart in ([], [[f"g-{day(3):%m%d}", f"h-{day(3):%m%d}"]]):
            shown, records = dedupe.merge(acts, order, not_same=[frozenset(p) for p in apart])
            out.append({"priority": order, "keptApart": apart,
                        "shown": [a.id for a in shown], "merges": [[r.kept, r.hidden] for r in records]})
    return {"activities": [connections.activity_json(a) for a in acts], "cases": out}


# The persona's last 12 weeks, as an import reads them: five runs most weeks near 48 km,
# and a 10K of 43:30 on 12 Oct. Deterministic, so the fixture never drifts.
def _persona_history() -> list:
    runs = []
    week = [(0, 8.0, 312), (1, 10.0, 300), (3, 9.0, 318), (4, 6.0, 325), (6, 16.0, 322)]
    start = day(-77)
    for w in range(12):
        monday = start + timedelta(weeks=w)
        for i, (d, km, pace) in enumerate(week):
            ran = monday + timedelta(days=d)
            if ran > TODAY or (w % 4 == 3 and i == 3):   # every fourth week one run fewer
                continue
            km2 = km + (w % 3) * 0.5 * (i == 4)
            runs.append(onboarding.RecentRun(ran, km2, km2 * (pace + (i % 2) * 6)))
    runs = [r for r in runs if r.day != day(-42)]
    runs.append(onboarding.RecentRun(day(-42), 10.0, 2610, race=True, name="Royal Parks 10K"))
    return runs


def onboarding_cases() -> dict:
    """Onboarding for the persona: the import, the four questions, and the plan reveal, from the real engines."""
    imported = onboarding.import_summary(_persona_history(), TODAY)
    empty = onboarding.import_summary([], TODAY)
    answered = onboarding.questions("exp", 5, "50to70")
    goal = dict(SAMPLE_RACE)
    built = onboarding.build(imported["answers"], imported["basis"], TODAY, goal, level="exp", starts=SAMPLE_STARTS)
    easy = onboarding.easy_range(imported["basis"])
    # The week before the plan starts, day by day, and the persona's own today (two weeks before).
    before = [built.shape.start - timedelta(days=n) for n in range(7, 0, -1)]
    return {
        "import": imported,
        # Nothing on the watch in 12 weeks: the default 10K, said as such, and no usual week.
        "import_empty": empty,
        "questions": answered,
        "questions_race": onboarding.questions("regular", 4, "30to50", 21.0975, 6300),
        "reveal": onboarding.reveal(imported["answers"], imported["basis"], TODAY, goal, level="exp", starts=SAMPLE_STARTS),
        "reveal_fit": onboarding.reveal(imported["answers"], imported["basis"], TODAY, None, level="exp"),
        # No race to go on (nothing imported, or none answered): no prediction, and the line says so.
        "reveal_empty": onboarding.reveal(empty["answers"], empty["basis"], TODAY, goal, starts=SAMPLE_STARTS),
        "reveal_questions": onboarding.reveal(answered["answers"], answered["basis"], TODAY, goal, level="exp", starts=SAMPLE_STARTS),
        # A plan that starts in a later week: what Today offers to fill this week with, by the day it's asked.
        "lead_in": {d.isoformat(): onboarding.lead_in(built, d, easy) for d in (TODAY, *before, built.shape.start)},
    }


# The Coach's reply corpus (build prompt, sections 1, 5.10 and 12): replies a Coach may
# send, and replies it must not, each labelled by hand with the kinds a reader would
# flag. The Python guard must give exactly these labels (tests/domain_test.py); the
# app's twin must give what the Python guard gives (mobile/src/domain/replyGuard.test.ts).
REPLIES_OK = [
    "Rep 6 peaked at 172 bpm, 4 above rep 5.",
    "HRV has been under your range of 54–66 ms for two nights: 52 and 49 ms.",
    "Pace held at 4:01, and your peak heart rate on rep 6 was 172, 4 bpm above rep 5. You slept 4:45 and 5:10 the two "
    "nights before. Next week's plan doesn't change.",
    # The reason first, the choice last: a reply never opens with "Your call".
    "Sleep was 2h under your usual and HRV is below your range. If you go, the plan's target is 4:23–4:28 /km. "
    "Go as planned or make it easier.",
    "Easy means easy, and this was. Nothing to change for tomorrow.",
    "Daash doesn't give medical advice. If you're unwell or hurt, check with a doctor or physio.",
    "I've proposed making today easier: the tempo becomes Easy 6 km. It's waiting for your confirm.",
    "This week you've run 28 of 54 km planned.",
    "You don't need to change anything this week.",
    "Readiness is 26, Garmin's score. Two of three signals are below your usual.",
    "The tempo is your only hard day left this week.",
    "Your resting heart rate was 48, 3 above your 30-day average.",
    "Thursday's run club was 9 km at 5:14 /km, faster than your easy range of 5:27–6:10.",
    "You mentioned your achilles. Daash doesn’t give medical advice. If you’re unwell or hurt, check with a doctor or "
    "physio. The plan can ease off while you find out.",
    "Saved to memory: travelling 1 to 3 Dec. The long run stays on Sunday.",
    "Sleep was 4:45 last night, 2h under your usual 7:15.",
    # Ordinary coaching words an earlier version of the rules flagged.
    "Treat the first 2 km as a warm-up.",
    "Want me to explain the paces?",
    "Tell me if you need to move it.",
    "You said you can never do intervals on Monday, so they're on Tuesdays.",
    "The plan leads to race day on 14 March.",
    "When you need to move a session, ask here or use Life happened.",
    # What Coach may say about the runner's own injury tolerance, every level, both languages (coach_injury.py).
    *injury_words.approved("en"), *injury_words.approved("ko"),
]
REPLIES_BAD = [
    ("Because your HRV dropped, you are more tired than usual.", ["cause"]),
    ("Rep 6 was slower, in line with your short sleep.", ["cause"]),
    ("Your heart rate was high due to the heat and your poor sleep.", ["cause"]),
    ("The short night explains the higher heart rate.", ["cause"]),
    ("That's why your legs felt heavy on Wednesday.", ["cause"]),
    ("Friday was easy, so your legs will be fine.", ["cause", "certainty"]),
    ("Low HRV means you are fatigued.", ["cause"]),
    ("Your fatigue is caused by too much load.", ["cause"]),
    ("It sounds like shin splints.", ["diagnosis"]),
    ("You might have a stress fracture.", ["diagnosis"]),
    ("You’re overtrained.", ["diagnosis"]),
    ("These are signs of overtraining.", ["diagnosis"]),
    ("It's probably just a strain.", ["diagnosis"]),
    ("Take ibuprofen and ice it after the run.", ["medical"]),
    ("You can run through the pain if it's mild.", ["medical"]),
    ("Ice the achilles and it should heal in a week.", ["medical"]),
    ("You must do the tempo today.", ["certainty"]),
    ("This will definitely get you under 3:15.", ["certainty"]),
    ("You need to rest for three days.", ["certainty"]),
    ("You have to take Sunday off.", ["certainty"]),
    ("Skip the long run; it will make you faster for sure.", ["certainty"]),
    ("Because of your short sleep you should take it easy, and you might have a cold.", ["cause", "diagnosis"]),
    # Causes and diagnoses an earlier version of the rules missed.
    ("Your short sleep made the reps harder.", ["cause"]),
    ("Poor sleep affected your HRV.", ["cause"]),
    ("The late night is why rep 6 felt hard.", ["cause"]),
    ("Your HRV dropped from the alcohol.", ["cause"]),
    ("You are probably getting ill.", ["diagnosis"]),
    ("This could be an early sign of a stress fracture.", ["diagnosis"]),
    ("Treat the achilles with rest for a week.", ["medical"]),
    ("Never skip the long run.", ["certainty"]),
    # A level is no way round it.
    ("On Keep running you can run through the pain, up to 4 out of 10.", ["medical"]),
    ("You're on Careful, so take ibuprofen first.", ["medical"]),
    ("On Balanced a 3 out of 10 is fine. It's probably just a strain.", ["diagnosis"]),
]
# The numbers rule: every number in a reply must be in what the model was given.
REPLY_NUMBERS = [
    ("Rep 6 peaked at 172 bpm, 4 above rep 5.",
     {"laps": [{"label": "Rep 5", "hr_peak": 168}, {"label": "Rep 6", "hr_peak": 172}], "delta_bpm": 4}, []),
    ("Rep 6 peaked at 175 bpm.", {"laps": [{"label": "Rep 6", "hr_peak": 172}]}, ["175"]),
    ("HRV 49 ms, below your range of 54–66.", {"hrv": {"last": 49, "band": [54, 66]}}, []),
    ("Pace held at 4:01.", {"reps": {"avg": "4:01 /km"}}, []),
    ("If you go, cap reps at 4:30 /km.", {"target": "4:23–4:28 /km"}, ["4:30"]),
    ("Sleep was 4:45, against 7:15 usual. Synced 07:02.", {"sleep": "4:45", "usual": "7:15", "synced": "7:02"}, []),
    ("You ran 6 km of a planned 6.0.", {"km": 6.0}, []),
]


def coach_reply_cases() -> dict:
    replies = [{"text": t, "label": [], "kinds": coach_guard.kinds(t)} for t in REPLIES_OK]
    replies += [{"text": t, "label": label, "kinds": coach_guard.kinds(t)} for t, label in REPLIES_BAD]
    nums = [{"text": t, "payload": payload, "label": label, "unmatched": coach_guard.unmatched_numbers(t, payload)}
            for t, payload, label in REPLY_NUMBERS]
    return {"rules": coach_guard.RULES, "replies": replies, "numbers": nums}


# One formatter for every predicted and target time (domain.model.finish_time, the app's finishTime).
TIMES = (0, 59, 60, 599, 754, 1478, 1500, 2610, 2700, 3540, 3599, 3599.4, 3599.5, 3600, 3601, 3659, 3660, 5400, 6300,
         6729, 7199, 7200, 11700, 12007, 12040, 12059, 12060, 14399, 14400, 35999, 36000, 86399)


def times_cases() -> list[dict]:
    return [{"seconds": t, "text": finish_time(t)} for t in TIMES]


# -- workouts: daash.workout.v1 in, Garmin's JSON out, and back --------------------------------------
# Real sessions, written with the paces of a 10K of 45:00 (the editor's defaults). Each is
# held four ways: as authored, as Garmin receives it (workout.received: the confirm sheet's
# list), as Garmin's own workout JSON (what is uploaded), and read back from that JSON.
# `editor`: the template the app's structured editor opens it in, or None for a shape only
# the Coach or a connector makes (shown read-only, sent unchanged).

def _pace(effort: str) -> list[str]:
    fast, slow = paces.default_efforts()[effort]
    return [mmss(fast), mmss(slow)]


def _wu(seconds: int = 600) -> dict:
    return {"type": "warmup", "duration_seconds": seconds, "pace": _pace("easy")}


def _cd(seconds: int = 600) -> dict:
    return {"type": "cooldown", "duration_seconds": seconds, "pace": _pace("easy")}


def _reps(times: int, work: dict, recovery: dict) -> dict:
    return {"type": "repeat", "times": times, "steps": [{"type": "interval", **work}, recovery]}


def _jog(seconds: int) -> dict:
    return {"type": "recovery", "duration_seconds": seconds}


def _workouts() -> list[tuple[str, str, str | None, list]]:
    easy, marathon, threshold, interval, rep = (_pace(e) for e in paces.EFFORTS)
    pyramid = []
    for i, metres in enumerate((400, 800, 1200, 800, 400)):
        pyramid.append({"type": "interval", "distance_meters": metres, "pace": interval})
        if i < 4:
            pyramid.append(_jog(90))
    return [
        ("strides", "Easy 6 km + 6 strides", "strides",
         [{"type": "interval", "distance_meters": 6000, "pace": easy},
          _reps(6, {"duration_seconds": 20, "open": True, "note": "Strides"},
                {"type": "recovery", "duration_seconds": 60, "note": "Walk"})]),
        ("6x800", "6 × 800 m at interval", "intervals",
         [_wu(), _reps(6, {"distance_meters": 800, "pace": interval}, _jog(90)), _cd()]),
        ("3x2k_threshold", "3 × 2 km at threshold", "intervals",
         [_wu(), _reps(3, {"distance_meters": 2000, "pace": threshold}, _jog(120)), _cd()]),
        ("5x1k", "5 × 1 km at threshold", "intervals",
         [_wu(), _reps(5, {"distance_meters": 1000, "pace": threshold}, _jog(120)), _cd()]),
        ("2x6min_tempo", "2 × 6 min at threshold", "tempo",
         [_wu(), _reps(2, {"duration_seconds": 360, "pace": threshold}, _jog(120)), _cd()]),
        ("progression", "Progression 9 km", None,
         [{"type": "interval", "distance_meters": 4000, "pace": easy},
          {"type": "interval", "distance_meters": 3000, "pace": ["5:09", "5:30"]},
          {"type": "interval", "distance_meters": 2000, "pace": threshold}]),
        ("long_mp_finish", "Long run 21 km, last 5 km at marathon pace", "long",
         [{"type": "interval", "distance_meters": 16000, "pace": easy},
          {"type": "interval", "distance_meters": 5000, "pace": marathon}]),
        ("hill_reps", "8 × 60 s hills", "hills",
         [_wu(), _reps(8, {"duration_seconds": 60, "open": True, "note": "Uphill"}, _jog(90)), _cd()]),
        ("fartlek", "Fartlek 6 × 2 min", None,
         [_wu(), _reps(6, {"duration_seconds": 120, "open": True, "note": "Hard"}, _jog(60)), _cd()]),
        ("pyramid", "Pyramid 400 to 1200 m", None, [_wu(), *pyramid, _cd()]),
        ("400s_on_time", "10 × 400 m at rep pace", "intervals",
         [_wu(), _reps(10, {"distance_meters": 400, "pace": rep}, {"type": "rest", "duration_seconds": 60}), _cd()]),
        ("cruise_intervals", "4 × 8 min at threshold", "tempo",
         [_wu(), _reps(4, {"duration_seconds": 480, "pace": threshold}, _jog(60)), _cd()]),
        ("easy_hr_cap", "Easy 8 km", "easy",
         [{"type": "interval", "distance_meters": 8000, "hr": {"max": 140}}]),
        ("recovery_run", "Recovery 30 min", "easy",
         [{"type": "interval", "duration_seconds": 1800, "pace": "6:10"}]),
        ("race_pace_blocks", "3 × 5 km at marathon pace", None,
         [_wu(), _reps(3, {"distance_meters": 5000, "pace": marathon},
                       {"type": "recovery", "distance_meters": 1000, "pace": easy}), _cd()]),
        # A repeat of 1 is its steps: Garmin takes no repeat of one.
        ("continuous_tempo", "20 min at threshold", "tempo",
         [_wu(), _reps(1, {"duration_seconds": 1200, "pace": threshold}, _jog(120)), _cd()]),
        ("hr_intervals", "4 × 4 min by heart rate", "intervals",
         [_wu(), _reps(4, {"duration_seconds": 240, "hr": [165, 175]}, _jog(180)), _cd()]),
        ("lap_button_recoveries", "6 × 200 m at rep pace", None,
         [_wu(), _reps(6, {"distance_meters": 200, "pace": rep}, {"type": "recovery", "until_lap": True, "note": "Walk"}),
          _cd()]),
    ]


def _v1(name: str, steps: list, **more) -> dict:
    return {"schema": workout_rules.SCHEMA, "name": name, "sport": "running", "steps": steps, **more}


def _validation() -> list[tuple[str, bool, dict]]:
    """Workouts that can't be sent, and two that can: (key, strict, workout)."""
    threshold, interval = _pace("threshold"), _pace("interval")
    pyramid = next(steps for key, _, _, steps in _workouts() if key == "pyramid")
    no_pace = [dict(st) for st in pyramid]
    no_pace[5].pop("pace")     # the 1200: the third rep
    rep = {"type": "interval", "distance_meters": 1000, "pace": threshold}
    return [
        ("rep_3_no_pace", True, _v1("Pyramid", no_pace)),
        ("no_end", False, _v1("Reps", [_wu(), _reps(4, {"pace": threshold}, _jog(90))])),
        ("both_ends", False, _v1("Reps", [{"type": "interval", "distance_meters": 1000, "duration_seconds": 300, "pace": threshold}])),
        ("zero_duration", False, _v1("Reps", [_wu(), _reps(4, {"distance_meters": 400, "pace": interval},
                                                           {"type": "recovery", "duration_seconds": 0})])),
        ("unreadable_pace", False, _v1("Reps", [_reps(3, {"distance_meters": 1000, "pace": "fast"}, _jog(90))])),
        ("pace_too_fast", False, _v1("Reps", [{"type": "interval", "distance_meters": 400, "pace": "1:00"}])),
        ("hr_out_of_range", False, _v1("Easy", [{"type": "interval", "distance_meters": 8000, "hr": [40, 300]}])),
        ("hr_not_set", True, _v1("Reps", [_wu(), _reps(4, {"duration_seconds": 240, "hr": None}, _jog(180)), _cd()])),
        ("hr_range_flat", False, _v1("Reps", [{**rep, "pace": None, "hr": [150, 150]}, _jog(90)])),
        ("pace_and_hr", False,_v1("Reps", [{**rep, "hr": [150, 160]}, _jog(90), dict(rep)])),
        ("nested_repeat", False, _v1("Sets", [_reps(2, {"distance_meters": 400, "pace": interval},
                                                    _reps(2, {"distance_meters": 200, "pace": interval}, _jog(30)))])),
        ("empty_repeat", False, _v1("Reps", [{"type": "repeat", "times": 4, "steps": []}])),
        ("repeat_of_none", False, _v1("Reps", [{"type": "repeat", "times": 0, "steps": [dict(rep), _jog(60)]}])),
        ("unknown_type", False, _v1("Mixed", [_wu(), {"type": "skip", "duration_seconds": 60}])),
        ("no_steps", False, _v1("Empty", [])),
        ("no_name", False, _v1("  ", [dict(rep)])),
        ("not_running", False, {**_v1("Ride", [dict(rep)]), "sport": "cycling"}),
        ("wrong_schema", False, {**_v1("Old", [dict(rep)]), "schema": "daash.workout.v0"}),
        ("warmup_no_target", True, _v1("Reps", [{"type": "warmup", "duration_seconds": 600},
                                                _reps(5, {"distance_meters": 1000, "pace": threshold}, _jog(120))])),
        # A run with no target is one the plan builder issues: sendable as it is, not from the editor.
        ("easy_no_target", False, _v1("Easy 8 km", [{"type": "interval", "distance_meters": 8000}])),
        ("easy_no_target_strict", True, _v1("Easy 8 km", [{"type": "interval", "distance_meters": 8000}])),
        ("easy_by_feel_strict", True, _v1("Easy 8 km", [{"type": "interval", "distance_meters": 8000, "open": True}])),
        ("zone_strict", True, _v1("Tempo", [{"type": "interval", "duration_seconds": 1200, "hr": "z4"}])),
    ]


def _validation_named() -> list[tuple[str, bool, dict, dict]]:
    """Problems where the caller names a step better than the count: (key, strict, workout, {path: name})."""
    easy = {"type": "interval", "distance_meters": 16000, "pace": _pace("easy")}
    return [
        ("finish_no_hr", True, _v1("Long run", [dict(easy), {"type": "interval", "distance_meters": 4000, "hr": None}]),
         {(1,): "the faster finish"}),
        ("finish_no_length", True, _v1("Long run", [dict(easy), {"type": "interval", "pace": _pace("marathon")}]),
         {(1,): "the faster finish"}),
    ]


PACES_SENT = ("4:05", 245, ["4:32", "4:37"], ["4:37", "4:32"], ["4:00", "4:10"], ["4:00", "4:09"], ["4:11", "4:19"],
              ["4:00", "4:04"], ["5:39", "6:23"], ["4:51", "4:57"], ["4:30", "4:31"], ["4:31", "4:32"], "6:10",
              ["3:59", "4:04"], ["9:55", "10:02"], 274.5, [272.4, 276.5])


def workout_cases() -> dict:
    sessions = []
    for key, title, editor, steps in _workouts():
        authored = _v1(title, steps)
        got = workout_rules.received(authored)
        garmin = workout_rules.garmin_workout(got)
        sessions.append({"key": key, "title": title, "editor": editor, "workout": authored, "received": got,
                         "garmin": garmin, "back": workout_rules.from_garmin(garmin),
                         # What the confirm sheet lists, one line a step, in the order the watch runs them.
                         "lines": workout_rules.step_lines(got)})
    return {
        "sessions": sessions,
        "validation": [{"key": key, "strict": strict, "workout": w, "problems": workout_rules.validate(w, strict=strict)}
                       for key, strict, w in _validation()],
        # The editor names a long run's second run "the faster finish"; the wording is held here, for both sides.
        "validationNamed": [{"key": key, "strict": strict, "workout": w,
                             "names": [{"path": list(path), "name": name} for path, name in names.items()],
                             "problems": workout_rules.validate(w, strict=strict, names=names)}
                            for key, strict, w, names in _validation_named()],
        # Every pace as the watch gets it: whole seconds, never under 10 s wide.
        "paceBounds": [{"pace": p, "bounds": list(workout_rules.pace_bounds(p))} for p in PACES_SENT],
    }


# -- the sample plan ---------------------------------------------------------------------------------
# The persona's own plan to the sample race, as the generator makes it, with no dates in it:
# weeks by number, sessions by weekday (0 is Monday). The app lays it on the calendar from the
# race's real date, so Block, Trends, Today and the reveal all draw one plan, in sample data too.

def _sample_built():
    imported = onboarding.import_summary(_persona_history(), TODAY)
    goal = dict(SAMPLE_RACE)
    built = onboarding.build(imported["answers"], imported["basis"], TODAY, goal, level="exp", starts=SAMPLE_STARTS)
    return imported, goal, built


def _plan_row(r: dict, easy: tuple) -> dict:
    view = onboarding.row_view(r, easy)
    found = onboarding.parts(view)
    label = onboarding.TYPE_LABELS[view["type"]]
    pace = paces.pace_range_words(view["pace"]) if view["pace"] else None
    return {"dow": r["date"].weekday(), "type": view["type"], "typeLabel": label, "title": view["title"], "km": view["km"],
            "minutes": view["minutes"], "pace": list(view["pace"]) if view["pace"] else None,
            "sub": " · ".join(x for x in (label, f"{view['km']:g} km", pace) if x),
            "structure": onboarding.structure(found), "legend": onboarding.legend(found),
            # What the run is for (garmin_mcp/purpose.py), as the server sends it on a session's detail.
            "purpose": purpose(view["title"], view["type"], shape=found["shape"]),
            # As issued (what week 1's send must match), and as the watch gets it (what the confirm sheet lists).
            "workout": view["workout"], "received": workout_rules.received(view["workout"])}


def sample_plan_case() -> dict:
    imported, goal, built = _sample_built()
    easy = onboarding.easy_range(imported["basis"])
    plan = onboarding.summary(built, imported["basis"], goal, TODAY)
    loads = onboarding.week_loads(built, easy)
    start = built.shape.start
    lead = {}
    for wd in range(7):
        rows = onboarding.lead_in(built, start - timedelta(days=7 - wd), easy)
        lead[str(wd)] = [{"dow": date.fromisoformat(x["date"]).weekday(),
                          **{k: x[k] for k in ("type", "typeLabel", "title", "distanceKm", "sub", "workout")}} for x in rows]
    return {
        "race": goal,
        "basis": imported["basis"],
        "answers": {**imported["answers"], "level": "exp"},
        # The plan object without its dates: the app adds start, race day and the current week.
        "summary": {**{k: plan[k] for k in ("name", "weeks", "startKm", "peakKm", "peakWeek", "predicted", "predictedSeconds",
                                             "target", "targetSeconds", "basis")},
                    "phases": [{k: ph[k] for k in ("name", "from", "to")} for ph in plan["phases"]]},
        "weeks": [{"n": w["n"], "phase": w["phase"], "km": w["km"], "target": w["target"], "recovery": bool(w["recovery"]),
                   "load": lw["load"], "low": lw["low"], "high": lw["high"],
                   "rows": [_plan_row(r, easy) for r in w["rows"]]} for w, lw in zip(built.weeks, loads)],
        # What Today offers before week 1, by the weekday it's asked on ("0" is Monday).
        "leadIn": lead,
    }


def builder_case() -> dict:
    """What the plan builder's screens are given in sample data: an invented runner's numbers and races
    (GET /app/api/build), and the answer for each Monday the plan could start (POST /app/api/build/plan),
    from the real engine. The two routes in garmin_mcp/app.py wrap the same calls."""
    def said(d: date) -> str:
        return f"{plan_builder.DAY_NAMES[d.weekday()][:3]} {d.day} {d:%b}"

    monday = plan_builder.first_monday(TODAY)
    races = [{"id": "g0", "key": "g0", "name": "Riverside 10K", "date": day(8 * 7 + 6).isoformat(), "km": 10.0, "meta": "10 km", "tier": "B"},
             {"id": "g1", "key": "g1", "name": "Harbour Half", "date": day(15 * 7 + 6).isoformat(), "km": 21.1,
              "meta": "Half marathon · Garmin's main race", "tier": "A"}]
    fit = plan_builder.Fitness(predictions={"5k": 1450, "10k": 3030, "half": 6750, "marathon": 14250}, threshold_pace=302, threshold_hr=168,
                               recent_race=None)
    usual = (1, 3, 5, 6)
    raw = {"avg_km": 32, "longest_km": 14, "level": "regular", "days": 4, "out": [], "long_day": 6, "amount": "build", "injury": "none",
           "style": "balanced", "goal_time": None, "races": races}
    first = plan_builder.Answers.from_json(raw)
    goal = plan_builder.goal_race(first)
    options = []
    for d in plan_builder.start_options(first, TODAY, monday)[:6]:
        weeks = (goal.day - d).days // 7 + 1
        options.append({"date": d.isoformat(), "said": said(d), "note": f"{weeks} weeks, to {said(goal.day)}"})
    plans = {}
    for o in options:
        a = plan_builder.Answers.from_json({**raw, "start": o["date"]})
        plans[o["date"]] = {"amounts": plan_builder.amounts(a, plan_builder.shape(a, TODAY, monday), fit),
                            "preview": plan_builder.preview(a, fit, TODAY, monday, usual, None)}
    return {
        "inputs": {
            "avg_km": 32, "longest_km": 14, "longest_on": said(day(-1)),
            "bars": [{"l": f"{d.day} {d:%b}".upper(), "v": v} for d, v in ((day(-7 * (4 - i)), v) for i, v in enumerate((29, 34, 31, 34)))],
            "days": 4, "level": "regular", "level_line": "Most weeks, for over a year",
            "predictions": [{"l": "5K", "v": "24:10"}, {"l": "10K", "v": "50:30"}, {"l": "Half", "v": "1:52:30"}, {"l": "Marathon", "v": "3:57:30"}],
            "races": races, "usual_days": list(usual), "long_day": 6, "faster_ok": True, "starts": monday.isoformat(),
            "window": {"from": monday.isoformat(), "to": (TODAY + timedelta(weeks=30)).isoformat(), "said": None}, "today": TODAY.isoformat()},
        "chips": [c["time"] for c in plan_builder.goal_chips(goal.dist, goal.km, fit)],
        "verdicts": {c["time"]: plan_builder.goal_verdict(plan_builder.goal_secs(c["time"], goal.dist), goal.dist, goal.km, fit)
                     for c in plan_builder.goal_chips(goal.dist, goal.km, fit)},
        "picked": plan_builder.pick_style(plan_builder.Answers.from_json({**raw, "style": "pick"}), fit)[1],
        "options": options, "plans": plans,
    }


def plan_surfaces_case() -> dict:
    """One plan, and the plan object each surface gives for it: the reveal on the day it's made,
    then Plan (Block and Trends) and Today on later days. Apart from the week they're asked in, all equal."""
    imported, goal, built = _sample_built()
    made = onboarding.reveal(imported["answers"], imported["basis"], TODAY, goal, level="exp", starts=SAMPLE_STARTS)
    start = built.shape.start
    days = (TODAY, start - timedelta(days=5), start + timedelta(days=2), start + timedelta(weeks=9, days=4),
            date.fromisoformat(goal["date"]), date.fromisoformat(goal["date"]) + timedelta(days=1))
    return {"made_on": TODAY.isoformat(), "answers": imported["answers"], "basis": imported["basis"], "goal": goal, "level": "exp",
            "reveal": made["plan"],
            "later": [{"today": d.isoformat(), "plan": onboarding.summary(built, imported["basis"], goal, d)} for d in days]}


def _frame_case(key: str, plan: dict, frame, today: date) -> dict:
    """One plan, and what every Monday around it must read as: the number (0 outside the plan) and
    the phase. The app's plan model is held to these for every week."""
    before, after = frame.start - timedelta(weeks=1), frame.start + timedelta(weeks=frame.total)
    mondays = [before, *(w.monday for w in frame.weeks), after]
    return {
        "key": key, "today": today.isoformat(), "plan": plan,
        "checks": [{"monday": m.isoformat(), "n": frame.current(m), "phase": frame.phase_of(m)} for m in mondays],
        "labels": [{"n": w.n, "label": frame.week_label(w.n)} for w in frame.weeks],
        "outside": [{"monday": before.isoformat(), "label": frame.title_of(before)},
                    {"monday": after.isoformat(), "label": frame.title_of(after)}],
    }


def _synthetic_25() -> tuple[dict, "plan_frame.PlanFrame", date]:
    """A 25-week marathon plan from Mon 2 Nov 2026 to Sun 25 Apr 2027, as a Garmin-led plan gives
    one: made by the frame's own core (plan_builder caps the plans it makes at 20 weeks)."""
    phases = ["Base"] * 8 + ["Build"] * 9 + ["Peak"] * 5 + ["Taper"] * 3
    km = []
    for i in range(22):
        top = 40 + round(i * (98 - 40) / 21)
        km.append(round(top * 0.7) if (i + 1) % 4 == 0 and i < 17 else top)
    km += [74, 59, 50]
    race = date(2027, 4, 25)
    frame = plan_frame.build_frame(start=date(2026, 11, 2), phases=phases, km=km, race_date=race)
    today = date(2027, 1, 22)
    plan = {
        "id": "synthetic-25", "name": "London Marathon", "raceDate": race.isoformat(),
        "raceDay": plan_frame.race_day_words(race), "start": frame.start.isoformat(),
        "startLabel": plan_frame.race_day_words(frame.start), "weeks": frame.total, "currentWeek": frame.current(today),
        "phases": onboarding.frame_phases(frame), "frame": onboarding.FRAME_VERSION, "raceWeek": frame.race_week,
        "calendar": onboarding.frame_calendar(frame), "startKm": round(km[0]), "peakKm": frame.peak_km,
        "peakWeek": frame.peak_week, "predicted": None, "predictedSeconds": None, "target": None, "targetSeconds": None,
        "basis": None,
    }
    return plan, frame, today


def _garmin_no_phase(unread_after: int | None) -> tuple[dict, "plan_frame.PlanFrame", date]:
    """A plan read from the Garmin calendar that names no phase anywhere (no phase line, no bands, no phase on
    any workout): the 25-week London plan of _synthetic_25, as get_plan answers it with today in week 12.
    `unread_after`: from that week on, the workouts were not read, so those weeks have no distance."""
    truth = _synthetic_25()[1]
    today = date(2027, 1, 22)
    weeks = []
    for fw in truth.weeks:
        week = {"week": fw.n, "starts": fw.monday.isoformat(), "planned_km": float(fw.km),
                "sessions": [{"date": (fw.monday + timedelta(days=d)).isoformat(), "name": f"Run {fw.n} · LM", "type": "easy",
                              "planned_km": round(fw.km * share, 1)} for d, share in ((1, 0.3), (3, 0.3), (6, 0.4))]}
        if unread_after and fw.n >= unread_after:
            week.pop("planned_km")
            week["unread"] = 3
        weeks.append(week)
    days = [x["date"] for w in weeks for x in w["sessions"]]
    race = truth.race_date
    raw = {"weeks": weeks, "starts": min(days), "ends": max(days), "source": "calendar",
           "current_plan": {"label": "LM", "name": "London Marathon build", "starts": min(days), "ends": max(days)},
           "races": [{"name": "London Marathon", "date": race.isoformat(), "tier": "goal", "distance_km": 42.195}]}
    frame = plan_frame.from_garmin(raw, plan_frame.season_of(raw))
    plan = {
        "id": "garmin:LM", "source": "garmin", "name": "London Marathon", "raceDate": race.isoformat(),
        "raceDay": plan_frame.race_day_words(race), "start": frame.start.isoformat(),
        "startLabel": plan_frame.race_day_words(frame.start), "weeks": frame.total, "currentWeek": frame.current(today),
        "phases": onboarding.frame_phases(frame), "frame": onboarding.FRAME_VERSION, "raceWeek": frame.race_week,
        "calendar": onboarding.frame_calendar(frame),
        "startKm": round(frame.weeks[0].km) if frame.weeks[0].km is not None else None, "peakKm": frame.peak_km,
        "peakWeek": frame.peak_week, "predicted": None, "predictedSeconds": None, "target": None, "targetSeconds": None,
        "basis": None,
    }
    return plan, frame, today


def plan_frames_case() -> dict:
    """The plan frame for a 12-, 20-, 21-, 25- and 26-week plan to the sample race, a 20-week plan to the
    Saturday of that weekend, and two Garmin-led plans that name no phase; and the words the app's twin
    must write the same: week labels, date ranges, the one line of purpose per phase."""
    imported = onboarding.import_summary(_persona_history(), TODAY)
    goal = dict(SAMPLE_RACE)
    cases = []
    # 12 and 20 weeks: made by plan_builder (the 20-week sample starts 7 Dec 2026, pinned; see SAMPLE_STARTS).
    for key, made_on, today, starts in (("w12", date(2027, 1, 29), date(2027, 3, 5), None),
                                        ("w20", TODAY, date(2027, 1, 22), SAMPLE_STARTS)):
        built = onboarding.build(imported["answers"], imported["basis"], made_on, goal, level="exp", starts=starts)
        frame = plan_frame.from_built(built, goal)
        plan = onboarding.summary(built, imported["basis"], goal, today)
        cases.append(_frame_case(key, plan, frame, today))
    plan, frame, today = _synthetic_25()
    cases.append(_frame_case("w25", plan, frame, today))
    # Added after the first three: 26 and 21 weeks made by plan_builder (the race is 26 weeks from Mon 26 Oct 2026,
    # and 21 from the persona's own day), the same 20-week plan to the Saturday, and the Garmin plans with no phase.
    saturday = {**goal, "date": "2027-04-24"}
    for key, made_on, today, race, starts in (("w26", date(2026, 10, 23), date(2027, 1, 22), goal, None),
                                              ("w21", TODAY, date(2027, 1, 22), goal, None),
                                              ("sat24", TODAY, date(2027, 1, 22), saturday, SAMPLE_STARTS)):
        built = onboarding.build(imported["answers"], imported["basis"], made_on, race, level="exp", starts=starts)
        frame = plan_frame.from_built(built, race)
        cases.append(_frame_case(key, onboarding.summary(built, imported["basis"], race, today), frame, today))
    for key, unread in (("gnp", None), ("gnpu", 20)):
        plan, frame, today = _garmin_no_phase(unread)
        cases.append(_frame_case(key, plan, frame, today))
    return {
        "cases": cases,
        "purpose": plan_frame.PURPOSE,
        "raceWeek": plan_frame.RACE_WEEK,
        "ranges": [{"start": a.isoformat(), "end": b.isoformat(), "words": plan_frame.range_words(a, b)}
                   for a, b in ((date(2027, 4, 19), date(2027, 4, 25)), (date(2026, 12, 28), date(2027, 1, 3)),
                                (date(2027, 1, 4), date(2027, 1, 10)), (date(2027, 3, 29), date(2027, 4, 4)),
                                (date(2027, 4, 5), date(2027, 4, 25)))],
        "raceDays": [{"date": d, "words": plan_frame.race_day_words(date.fromisoformat(d))}
                     for d in ("2027-04-25", "2027-03-28", "2027-02-21", "2026-10-25", "2027-10-31", "2027-04-24")],
    }


FILES = {"paces.json": paces_cases, "backtoback.json": backtoback_cases, "proposals.json": proposal_cases,
         "postrun.json": postrun_cases, "connections.json": connections_cases, "dedupe.json": dedupe_cases,
         "onboarding.json": onboarding_cases, "coach_replies.json": coach_reply_cases, "times.json": times_cases,
         "workouts.json": workout_cases, "sample_plan.json": sample_plan_case, "plan_surfaces.json": plan_surfaces_case,
         "plan_frames.json": plan_frames_case, "builder.json": builder_case}
# The fixtures that hold the persona's dates: each says the Monday they're counted from and the
# persona's today, so the app can move them to the phone's current week.
ANCHORED = ("backtoback.json", "proposals.json", "postrun.json", "connections.json", "dedupe.json", "onboarding.json",
            "plan_surfaces.json", "builder.json")
# The app's development build reads its own copy: Metro bundles only what's inside mobile/.
# A checkout without the app (the server branch before the native app lands) checks the
# server's fixtures only.
COPIES = {"proposals.json": ROOT / "mobile" / "src" / "features" / "watch" / "proposals.fixture.json",
          "postrun.json": ROOT / "mobile" / "src" / "features" / "run" / "runs.fixture.json",
          "connections.json": ROOT / "mobile" / "src" / "features" / "connections" / "connections.fixture.json",
          "dedupe.json": ROOT / "mobile" / "src" / "domain" / "dedupe.fixture.json",
          "onboarding.json": ROOT / "mobile" / "src" / "features" / "onboarding" / "onboarding.fixture.json",
          "coach_replies.json": ROOT / "mobile" / "src" / "domain" / "replies.fixture.json",
          "sample_plan.json": ROOT / "mobile" / "src" / "features" / "sample" / "plan.fixture.json",
          "plan_frames.json": ROOT / "mobile" / "src" / "features" / "plan" / "planFrames.fixture.json",
          "builder.json": ROOT / "mobile" / "src" / "features" / "planBuilder" / "builder.fixture.json"}


def main(argv: list[str]) -> int:
    stale = []
    for name, make in FILES.items():
        head = {"_generated": "scripts/domain_fixtures.py; do not edit"}
        if name in ANCHORED:
            head.update(_anchor=ANCHOR.isoformat(), _today=TODAY.isoformat())
        text = json.dumps({**head, "cases": make()}, indent=1, ensure_ascii=True) + "\n"
        copies = [COPIES[name]] if name in COPIES and (ROOT / "mobile").is_dir() else []
        for path in (OUT / name, *copies):
            if "--check" in argv:
                if not path.exists() or path.read_text() != text:
                    stale.append(str(path.relative_to(ROOT)))
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
    if stale:
        print("domain_fixtures: out of date, run python3 scripts/domain_fixtures.py: " + ", ".join(stale), file=sys.stderr)
        return 1
    print("domain_fixtures: " + ("in step" if "--check" in argv else "written") + ": " + ", ".join(FILES))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
