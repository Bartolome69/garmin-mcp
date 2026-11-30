"""Cases the app's TypeScript engines must answer exactly as the server's Python ones do.

Writes garmin_mcp/domain/fixtures/*.json from the Python engines; the app's
tests (mobile/src/domain/*.test.ts) read the same files. --check fails when the
Python engines no longer produce what's committed, so a change on one side
can't land without the other.

    python3 scripts/domain_fixtures.py          # rewrite the fixtures
    python3 scripts/domain_fixtures.py --check  # CI
"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import math  # noqa: E402
from datetime import datetime  # noqa: E402

from datetime import timezone  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

from garmin_mcp.domain import adjust, backtoback, coach_guard, connections, dedupe, onboarding, paces, postrun, proposal  # noqa: E402
from garmin_mcp.domain.model import Activity  # noqa: E402
from garmin_mcp.domain.load import band  # noqa: E402
from garmin_mcp.domain.model import Session  # noqa: E402

OUT = ROOT / "garmin_mcp" / "domain" / "fixtures"


def paces_cases() -> list[dict]:
    races = [(10, 2610, "2026-10-12"), (10, 2700, None), (5, 1230, "2026-09-05"), (21.0975, 5400, "2026-04-26"),
             (42.195, 11700, "2026-04-24"), (15, 3900, None), (10, 3600, None)]
    out = []
    for km, secs, when in races:
        for step in range(-paces.MAX_STEP, paces.MAX_STEP + 1):   # the app's Easier/Harder reach
            p = paces.paces(km, secs, race_date=date.fromisoformat(when) if when else None, step=step)
            out.append({"race_km": km, "race_seconds": secs, "race_date": when, "step": step,
                        "zones": {z: list(v) for z, v in p.zones.items()}, "basis": p.basis})
    return out


def _week(monday: date, spec, prefix):
    return [Session(monday + timedelta(days=d), t, t, km, None, id=f"{prefix}{d}") for d, t, km in spec]


def backtoback_cases() -> list[dict]:
    monday = date(2026, 11, 23)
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
TODAY = date(2026, 11, 27)
NUMBERS = {date(2026, 11, 23): 4, date(2026, 11, 30): 5, date(2026, 12, 7): 6, date(2026, 12, 14): 7}


def _s(day: str, kind: str, title: str, km: float | None = None, minutes: float | None = None) -> Session:
    return Session(date.fromisoformat(day), kind, title, km, minutes, id=f"{day}-{kind}")


PERSONA = [
    _s("2026-11-24", "easy", "8 km easy + strides", 8), _s("2026-11-25", "intervals", "6 × 800 m", 10),
    _s("2026-11-26", "easy", "9 km run club", 8), _s("2026-11-27", "tempo", "3 × 2 km at threshold", 10),
    _s("2026-11-28", "strength", "Full body (runner)", None, 27), _s("2026-11-29", "long", "Long 18 km easy", 18),
    _s("2026-12-01", "easy", "8 km easy", 8), _s("2026-12-02", "intervals", "10 × 400 m", 9.5),
    _s("2026-12-03", "easy", "10 km easy", 10), _s("2026-12-05", "easy", "8 km easy", 8),
    _s("2026-12-06", "long", "Long 20 km easy", 20),
    _s("2026-12-08", "easy", "8 km easy", 8), _s("2026-12-09", "tempo", "4 × 2 km at threshold", 12),
    _s("2026-12-10", "easy", "10 km easy", 10), _s("2026-12-12", "easy", "8 km easy", 8),
    _s("2026-12-13", "long", "Long 22 km easy", 22),
    _s("2026-12-15", "easy", "10 km easy", 10), _s("2026-12-16", "intervals", "6 × 1 km", 12),
    _s("2026-12-17", "easy", "10 km easy", 10), _s("2026-12-19", "easy", "10 km easy", 10),
    _s("2026-12-20", "long", "Long 26 km with 10 at marathon pace", 26),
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
    week7 = date(2026, 12, 14)
    limit = band(WEEK7_INTENDED_KM)[1]
    out["trim:2026-12-14"] = proposal.view(adjust.trim(PERSONA, week7, limit, TODAY, number=7), PERSONA, TODAY,
                                           focus=week7, numbers=NUMBERS, id="trim-2026-12-14")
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
    intervals = postrun.Run(id="2026-11-25-run", start=datetime(2026, 11, 25, 6, 30), type="intervals", title="6 × 800 m",
                            samples=samples, laps=laps, zone_seconds=zones, session_id="2026-11-25-intervals",
                            planned=postrun.Planned(distance_km=11.0, pace=(238, 248), reps=6, rep_words="6 × 800 m"))
    km_paces = [318, 317, 316, 315, 314, 313, 312, 310, 309]
    segs = [("run", 1000 if i < 8 else 1200, p, 136 + i, 137 + i, "line", 172 + (i > 5)) for i, p in enumerate(km_paces)]
    samples, laps, zones = _record(segs, start_lat=51.5310, start_lon=-0.1540, turns=(0.6, 1.5))
    club = postrun.Run(id="2026-11-26-run", start=datetime(2026, 11, 26, 18, 45), type="easy", title="9 km run club",
                       samples=samples, laps=(), zone_seconds=zones, session_id="2026-11-26-easy",
                       planned=postrun.Planned(distance_km=9.0, pace=(327, 370)))
    easy = [("run", 1000 if i < 7 else 300, p, 134 + i // 2, 135 + i // 2, "line", 170) for i, p in enumerate([314, 313, 312, 312, 311, 312, 311, 310])]
    easy += [("strides", 100, 200, 140, 158, "rise", 192) if k % 2 == 0 else ("recovery", 100, 600, 158, 132, "fall", 150) for k in range(7)]
    samples, laps, zones = _record(easy, start_lat=51.5190, start_lon=-0.1880, turns=(2.1, 0.8))
    strides = postrun.Run(id="2026-11-24-run", start=datetime(2026, 11, 24, 7, 10), type="easy", title="8 km easy + strides",
                          samples=samples, laps=[postrun.Lap("run", 0, 7300)] + [lap for lap in laps if lap.kind != "run"],
                          zone_seconds=zones, session_id="2026-11-24-easy", planned=postrun.Planned(distance_km=8.0, pace=(327, 370)))
    return {r.session_id: postrun.view(r) for r in (strides, intervals, club)}


# The persona's sources this month (build prompt, section 16, and the Connections board):
# Garmin live, COROS via Intervals.icu needing a reconnect, the phone's health store
# reading only. Two runs arrived twice: Thu 26 from the phone, Sun 22 from COROS.
LON = ZoneInfo("Europe/London")
NOW = datetime(2026, 11, 27, 7, 30, tzinfo=LON)


def _act(id_: str, provider: str, day: str, hhmm: str, km: float, minutes: float, tz=LON, shift_s: float = 0) -> Activity:
    h, m = map(int, hhmm.split(":"))
    start = datetime.fromisoformat(day).replace(hour=h, minute=m, tzinfo=tz) + timedelta(seconds=shift_s)
    return Activity(id_, provider, start, km * 1000, minutes * 60)


PERSONA_RUNS = [
    _act("g-1104", "garmin", "2026-11-04", "06:40", 10.0, 52), _act("g-1108", "garmin", "2026-11-08", "08:00", 14.0, 77),
    _act("g-1111", "garmin", "2026-11-11", "06:35", 9.0, 46), _act("g-1115", "garmin", "2026-11-15", "08:10", 15.0, 82),
    _act("g-1117", "garmin", "2026-11-17", "06:45", 8.0, 42), _act("g-1118", "garmin", "2026-11-18", "06:30", 10.0, 49),
    _act("g-1119", "garmin", "2026-11-19", "18:40", 8.0, 42), _act("g-1121", "garmin", "2026-11-21", "09:00", 6.0, 33),
    _act("g-1122", "garmin", "2026-11-22", "08:15", 16.0, 88), _act("g-1124", "garmin", "2026-11-24", "07:10", 8.0, 42),
    _act("g-1125", "garmin", "2026-11-25", "06:30", 11.2, 57), _act("g-1126", "garmin", "2026-11-26", "18:45", 9.2, 48),
    # Also from the phone's health store: the run club 12 s later, 0.3% shorter; a walk that is only there.
    _act("h-1126", "health", "2026-11-26", "18:45", 9.17, 48, shift_s=12), _act("h-1120", "health", "2026-11-20", "12:30", 3.1, 38),
    # Also from COROS via Intervals.icu, recorded in UTC: Sunday's long run, 20 s earlier, 0.3% longer.
    _act("i-1122", "intervals", "2026-11-22", "08:14", 16.05, 88, tz=timezone.utc, shift_s=40),
]


def _persona_connections(phone: str) -> list:
    health_name = "Apple Watch" if phone == "ios" else "Pixel Watch"
    return [
        connections.Connection("garmin", "Garmin", "direct", "live", activities=True, sleep=True, hrv=True, send=True,
                               device="Forerunner 965", last_sync=datetime(2026, 11, 27, 7, 2, tzinfo=LON)),
        connections.Connection("intervals", "COROS", "intervals", "reconnect", activities=True,
                               last_sync=datetime(2026, 11, 24, 21, 15, tzinfo=LON), reconnect_url="/app/connect/intervals"),
        connections.Connection("health", health_name, "health", "live", activities=True, sleep=True,
                               last_sync=datetime(2026, 11, 27, 6, 58, tzinfo=LON)),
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
        for apart in ([], [["g-1126", "h-1126"]]):
            shown, records = dedupe.merge(acts, order, not_same=[frozenset(p) for p in apart])
            out.append({"priority": order, "keptApart": apart,
                        "shown": [a.id for a in shown], "merges": [[r.kept, r.hidden] for r in records]})
    return {"activities": [connections.activity_json(a) for a in acts], "cases": out}


# The persona's last 12 weeks, as an import reads them: five runs most weeks near 48 km,
# and a 10K of 43:30 on 12 Oct. Deterministic, so the fixture never drifts.
def _persona_history() -> list:
    runs = []
    week = [(0, 8.0, 312), (1, 10.0, 300), (3, 9.0, 318), (4, 6.0, 325), (6, 16.0, 322)]
    start = date(2026, 9, 7)
    for w in range(12):
        monday = start + timedelta(weeks=w)
        for i, (d, km, pace) in enumerate(week):
            day = monday + timedelta(days=d)
            if day > TODAY or (w % 4 == 3 and i == 3):   # every fourth week one run fewer
                continue
            km2 = km + (w % 3) * 0.5 * (i == 4)
            runs.append(onboarding.RecentRun(day, km2, km2 * (pace + (i % 2) * 6)))
    runs = [r for r in runs if r.day != date(2026, 10, 12)]
    runs.append(onboarding.RecentRun(date(2026, 10, 12), 10.0, 2610, race=True, name="Royal Parks 10K"))
    return runs


def onboarding_cases() -> dict:
    """Onboarding for the persona: the import, the four questions, and the plan reveal, from the real engines."""
    imported = onboarding.import_summary(_persona_history(), TODAY)
    empty = onboarding.import_summary([], TODAY)
    answered = onboarding.questions("exp", 5, "50to70")
    goal = {"name": "London Marathon", "date": "2027-04-24", "km": 42.195, "target": "3:15"}
    return {
        "import": imported,
        # Nothing on the watch in 12 weeks: the default 10K, said as such, and no usual week.
        "import_empty": empty,
        "questions": answered,
        "questions_race": onboarding.questions("regular", 4, "30to50", 21.0975, 6300),
        "reveal": onboarding.reveal(imported["answers"], imported["basis"], TODAY, goal, level="exp"),
        "reveal_fit": onboarding.reveal(imported["answers"], imported["basis"], TODAY, None, level="exp"),
        # No race to go on (nothing imported, or none answered): no prediction, and the line says so.
        "reveal_empty": onboarding.reveal(empty["answers"], empty["basis"], TODAY, goal),
        "reveal_questions": onboarding.reveal(answered["answers"], answered["basis"], TODAY, goal, level="exp"),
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
    "Your call. Sleep was 2h under your usual and HRV is below your range. If you go, the plan's target is 4:23–4:28 /km.",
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


FILES = {"paces.json": paces_cases, "backtoback.json": backtoback_cases, "proposals.json": proposal_cases,
         "postrun.json": postrun_cases, "connections.json": connections_cases, "dedupe.json": dedupe_cases,
         "onboarding.json": onboarding_cases, "coach_replies.json": coach_reply_cases}
# The app's development build reads its own copy: Metro bundles only what's inside mobile/.
# A checkout without the app (the server branch before the native app lands) checks the
# server's fixtures only.
COPIES = {"proposals.json": ROOT / "mobile" / "src" / "features" / "watch" / "proposals.fixture.json",
          "postrun.json": ROOT / "mobile" / "src" / "features" / "run" / "runs.fixture.json",
          "connections.json": ROOT / "mobile" / "src" / "features" / "connections" / "connections.fixture.json",
          "dedupe.json": ROOT / "mobile" / "src" / "domain" / "dedupe.fixture.json",
          "onboarding.json": ROOT / "mobile" / "src" / "features" / "onboarding" / "onboarding.fixture.json",
          "coach_replies.json": ROOT / "mobile" / "src" / "domain" / "replies.fixture.json"}


def main(argv: list[str]) -> int:
    stale = []
    for name, make in FILES.items():
        text = json.dumps({"_generated": "scripts/domain_fixtures.py; do not edit", "cases": make()}, indent=1) + "\n"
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
