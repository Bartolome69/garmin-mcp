"""The demo athlete for marketing screenshots: nobody real, every number made up here.

A 16-week block, "London Marathon, sub-3", seen on the Wednesday of week 5. Weeks 1 to 4 were run,
with a tune-up half marathon at the end of week 4 (1:21:33, 3:50/km, inside its 1:22:00 target).
This week: Monday's strength was missed, Tuesday's intervals are done, today is an easy run, and
Thursday's tempo, Saturday's strides and Sunday's long run are ahead.

It is garmin_mcp/demo/garmin.py's stand-in for Garmin with a different calendar, so every screen is
drawn by the real server from workouts its own builder made. Nothing here reaches Garmin.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from garmin_mcp import training_plan
from garmin_mcp.workouts import build_strength_workout, build_workout
from tests.demo_garmin import DemoGarmin
from tests.fake_garmin import FakeGarmin

# The day the screenshots are taken on: the Wednesday of week 5. The server and the browser are
# both set to it (server.py, shoot.js), so the pictures are the same whenever they are made.
TODAY = date(2027, 2, 3)
NOW = datetime(2027, 2, 3, 7, 40)

LABEL = "LM"
NAME = "London Marathon"
GOAL = "London Marathon, sub-3"
WEEKS = 16
THIS_WEEK = 5
PHASES = [{"label": "Base", "from_week": 1, "to_week": 4}, {"label": "Build", "from_week": 5, "to_week": 10},
          {"label": "Peak", "from_week": 11, "to_week": 13}, {"label": "Taper", "from_week": 14, "to_week": 16}]

# A sub-3 marathon is 4:15/km.
EASY = ["4:55", "5:20"]
LONG = ["4:45", "5:05"]
TEMPO = ["4:05", "4:12"]
REPS = ["3:40", "3:48"]
MARATHON = ["4:12", "4:17"]
LONG_KM = [20, 22, 24, 0, 26, 28, 30, 24, 30, 32, 34, 28, 35, 26, 18, 0]
TEMPO_KM = [6, 6, 8, 5, 8, 8, 10, 8, 10, 10, 12, 10, 12, 8, 5, 0]
INTERVALS = [5, 5, 6, 4, 6, 6, 5, 6, 6, 5, 6, 5, 6, 4, 3, 0]

HALF_WEEK = 4
HALF_TARGET = "1:22:00"
# 1:21:33 on a watch that read the course as 21.28 km: 3:50/km.
HALF_SECONDS = 81 * 60 + 33
HALF_METRES = 21280

STRENGTH = [
    {"exercise": "Dumbbell Split Squat", "sets": 3, "reps": 8},
    {"exercise": "Romanian Deadlift", "sets": 3, "reps": 8},
    {"exercise": "Calf Raise", "sets": 3, "reps": 15},
    {"exercise": "Plank", "sets": 3, "duration_seconds": 40},
]


def phase(week: int) -> str:
    return next(p["label"] for p in PHASES if p["from_week"] <= week <= p["to_week"])


def sessions(week: int) -> list[tuple[int, str, str, list[dict[str, Any]], str]]:
    """(weekday, name, sport, steps, note) for one week of the block, Monday first."""
    if week == WEEKS:
        return [
            (1, "Easy run 8 km", "running", [{"type": "interval", "distance_meters": 8000, "pace": EASY}],
             "Keep it short. The work is done."),
            (3, "Easy run 5 km with strides", "running", [
                {"type": "interval", "distance_meters": 5000, "pace": EASY},
                {"type": "repeat", "times": 4, "steps": [
                    {"type": "interval", "duration_seconds": 20}, {"type": "recovery", "until_lap": True}]}],
             "A reminder of race rhythm, nothing more."),
            (6, "London Marathon", "running", [{"type": "interval", "distance_meters": 42195, "pace": MARATHON}],
             "Race day. Start at goal pace, not faster."),
        ]
    reps, tempo, long_km = INTERVALS[week - 1], TEMPO_KM[week - 1], LONG_KM[week - 1]
    out: list[tuple[int, str, str, list[dict[str, Any]], str]] = [
        (0, "Strength for runners", "strength", [], "Strength on an easy day keeps the hard days hard."),
        (1, f"{reps} x 1 km", "running", [
            {"type": "warmup", "distance_meters": 3000, "hr": [120, 145]},
            {"type": "repeat", "times": reps, "steps": [
                {"type": "interval", "distance_meters": 1000, "pace": REPS},
                {"type": "recovery", "duration_seconds": 90}]},
            {"type": "cooldown", "distance_meters": 2000, "hr": [120, 145]}],
         "Faster than race pace, so race pace feels easier."),
        (2, "Easy run 8 km", "running", [{"type": "interval", "distance_meters": 8000, "pace": EASY}],
         "Easy means easy. You should be able to talk the whole way."),
        (3, f"Tempo {tempo} km", "running", [
            {"type": "warmup", "distance_meters": 2000, "hr": [120, 145]},
            {"type": "interval", "distance_meters": tempo * 1000, "pace": TEMPO},
            {"type": "cooldown", "distance_meters": 2000, "hr": [120, 145]}],
         "Comfortably hard: the pace you could hold for an hour."),
        (5, "Easy run 6 km with strides", "running", [
            {"type": "interval", "distance_meters": 6000, "pace": EASY},
            {"type": "repeat", "times": 4, "steps": [
                {"type": "interval", "duration_seconds": 20}, {"type": "recovery", "until_lap": True}]}],
         "Loosens the legs for Sunday without tiring them."),
    ]
    if week == HALF_WEEK:
        out.append((6, "Half marathon", "running", [{"type": "interval", "distance_meters": 21100, "pace": ["3:50", "3:56"]}],
                    "A tune-up race: run it honestly and see where you are."))
    else:
        out.append((6, f"Long run {long_km} km", "running", [
            {"type": "interval", "distance_meters": (long_km - 6) * 1000, "pace": LONG},
            {"type": "interval", "distance_meters": 6000, "pace": MARATHON}],
            "The last 6 km at marathon pace, on legs that are already tired."))
    return out


def half_laps() -> list[dict[str, Any]]:
    """The half marathon km by km: settled early, a little quicker after half way, a strong last 3 km."""
    paces = [233, 232, 231, 232, 231, 232, 231, 230, 231, 231, 230, 230, 229, 229, 228, 229, 228, 227, 226, 225, 224]
    laps = [{"metres": 1000, "seconds": p, "hr0": 158 + min(i, 12), "hr1": 160 + min(i, 14), "intensity": "ACTIVE"}
            for i, p in enumerate(paces)]
    rest = HALF_METRES - 1000 * len(paces)
    laps.append({"metres": rest, "seconds": HALF_SECONDS - sum(paces), "hr0": 174, "hr1": 178, "intensity": "ACTIVE"})
    return laps


class MarketingGarmin(DemoGarmin):
    def __init__(self, **kwargs: Any) -> None:
        FakeGarmin.__init__(self, **kwargs)
        self.today = TODAY
        self.ran_today = False
        self.low = False
        self.mixed = False
        monday = self.today - timedelta(days=self.today.weekday())
        first = monday - timedelta(weeks=THIS_WEEK - 1)
        last = first + timedelta(weeks=WEEKS - 1, days=6)
        half_day = first + timedelta(weeks=HALF_WEEK - 1, days=6)
        milestones = [
            {"label": "Tune-up half", "date": half_day.isoformat(), "target": HALF_TARGET, "tier": "tune"},
            {"label": NAME, "date": last.isoformat(), "target": "2:59:00", "tier": "goal"},
        ]
        self.scheduled = []
        self.demo_activities: dict[int, dict[str, Any]] = {}
        self.demo_laps: dict[int, list[dict[str, Any]]] = {}
        built: dict[tuple[str, str], int] = {}
        next_activity = 990001
        for week in range(1, WEEKS + 1):
            for weekday, name, sport, steps, note in sessions(week):
                day = first + timedelta(weeks=week - 1, days=weekday)
                description = training_plan.describe(
                    GOAL, LABEL, first, last, note, name=NAME, phase=phase(week),
                    milestones=milestones, phases=PHASES)
                title = training_plan.tagged(name, LABEL)
                key = (title, phase(week))
                if key not in built:
                    if sport == "strength":
                        model, _, _ = build_strength_workout(title, STRENGTH, description)
                    else:
                        model, _, _ = build_workout(title, sport, steps, description)
                    built[key] = self.upload_workout(model.to_dict())["workoutId"]
                wid = built[key]
                self.schedule_workout(wid, day.isoformat())
                if day >= self.today:
                    continue
                if week == THIS_WEEK and sport == "strength":
                    continue  # this week's strength: missed
                if day == half_day:
                    self._record_half(next_activity, day, wid)
                else:
                    self._record(next_activity, day, wid, sport, name)
                next_activity += 1

    def _record_half(self, activity_id: int, day: date, workout_id: int) -> None:
        laps = half_laps()
        seconds, metres = sum(l["seconds"] for l in laps), sum(l["metres"] for l in laps)
        start = datetime.combine(day, datetime.min.time()).replace(hour=9, minute=30)
        self.demo_activities[activity_id] = {
            "activityId": activity_id, "activityName": "Half marathon",
            "activityType": {"typeKey": "running"}, "eventType": {"typeKey": "race"},
            "startTimeLocal": start.strftime("%Y-%m-%d %H:%M:%S"),
            "distance": float(metres), "duration": float(seconds), "movingDuration": float(seconds),
            "averageSpeed": metres / seconds, "averageHR": 168, "maxHR": 178, "workoutId": workout_id,
        }
        self.demo_laps[activity_id] = laps


# The Coach chat, as two people would have had it. Written here, not by a model, so the picture is
# the same every time. It is stored the way a real chat is and drawn by the real Coach screen.
CHAT = [
    ("user", "Should I move Thursday's tempo? I've got a work dinner that night."),
    ("assistant",
     "Yes, move it to Friday morning. You ran 6 x 1 km yesterday, so Friday gives you two easy days first, "
     "and it still leaves Saturday easy before Sunday's 26 km.\n\n"
     "Keep it as written: 2 km easy, 8 km at 4:05 to 4:12 /km, 2 km easy. Don't make up for the missed "
     "strength session, just pick it up again on Monday.\n\n"
     "Want me to move it on your watch?"),
]
