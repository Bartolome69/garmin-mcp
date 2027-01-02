"""One made-up runner, behind every screen: the same watch, goal race, plan and runs, read through the real server.

Sam is training for the Riverside Marathon in 3:30. The account answers as Garmin does (tests/demo_garmin.py), so Today,
Plan, Goal confidence, Progress, You and Coach all work their figures out from the same calendar and the same runs. What
changes between states is only how much there is to read:

    steady      a 16-week plan in its seventh week, with the months of running before it. Everyone else is a part of this.
    long        the same, with a year of running before it
    short       joined two weeks ago: the plan's last 12 weeks, and the runs since it began
    new         nothing run yet; the plan starts on Monday
    no-goal     the same weeks and runs as steady, with no race at the end
    stopped     steady, until the watch's connection stopped three days ago: nothing since then, last night's sleep included

Every figure is invented.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from garmin_mcp import training_plan
from garmin_mcp.workouts import build_strength_workout, build_workout
from tests.demo_garmin import DemoGarmin, _laps_for
from tests.fake_garmin import FakeGarmin

NAME, RACE, TARGET, LABEL = "Sam Taylor", "Riverside Marathon", "3:30", "MAR"
WEEKS_TO_RACE = 9
RUNNERS = {"steady": (16, 14), "long": (16, 50), "short": (12, 0), "new": (9, 0), "no-goal": (16, 14), "stopped": (16, 14)}  # weeks of plan, weeks run before it
EASY, STEADY, MARATHON, THRESHOLD = ["5:35", "6:00"], ["5:30", "5:55"], ["4:55", "5:03"], ["4:38", "4:46"]
# The 16 weeks, the last one the race's. A shorter plan is the end of it.
LONG_KM = [16, 18, 14, 20, 21, 15, 22, 24, 18, 27, 29, 20, 30, 22, 14, 0]
PHASE = ["Base"] * 6 + ["Build"] * 5 + ["Peak"] * 2 + ["Taper"] * 3
# Weeks before the race and the weekday: planned, and not run.
MISSED = {(12, 3), (11, 2), (10, 3), (9, 1)}
SLOWER = 8  # seconds a km the faster running comes out behind its target


def _quality(n: int) -> tuple[str, list[dict[str, Any]], str]:
    warm, cool = {"type": "warmup", "distance_meters": 2000, "hr": [120, 145]}, {"type": "cooldown", "distance_meters": 2000, "hr": [120, 145]}
    if n % 2:
        return "Tempo 6 km at marathon pace", [warm, {"type": "interval", "distance_meters": 6000, "pace": MARATHON}, cool], "Goal pace until it feels ordinary."
    return "4 x 1.5 km threshold", [warm, {"type": "repeat", "times": 4, "steps": [
        {"type": "interval", "distance_meters": 1500, "pace": THRESHOLD}, {"type": "recovery", "duration_seconds": 90}]}, cool], "Lifts the pace you can hold for an hour."


def _week(n: int) -> list[tuple[int, str, str, list[dict[str, Any]], str]]:
    """(weekday, name, sport, steps, note) for week n of the 16, from 0."""
    easy = lambda km: [{"type": "interval", "distance_meters": km * 1000, "pace": EASY}]  # noqa: E731
    name, steps, why = _quality(n)
    out = [(1, "Easy run 8 km", "running", easy(8), "Aerobic volume. If it feels like work, slow down."),
           (2, name, "running", steps, why),
           (3, "Easy run 6 km", "running", easy(6), "Short and easy, the day after a hard one."),
           (3, "Full body (runner)", "strength", [], "Strength on an easy day keeps hard days hard."),
           (5, "Easy run 5 km", "running", easy(5), "Loosens the legs for Sunday.")]
    km = LONG_KM[n]
    out.append((6, f"Long run {km} km", "running", [{"type": "interval", "distance_meters": km * 1000, "pace": STEADY}], "Time on your feet, at a pace you could talk at.")
               if km else (6, RACE, "running", [{"type": "interval", "distance_meters": 42195, "pace": MARATHON}], "Race day."))
    return out


class OneRunner(DemoGarmin):
    def __init__(self, kind: str = "steady", today: date | None = None) -> None:
        FakeGarmin.__init__(self)
        self.kind, self.today, self.full_name = kind, today or date.today(), NAME
        self.ran_today = self.low = self.mixed = False
        self.scheduled, self.demo_activities, self.demo_laps, self._next = [], {}, {}, 880001
        weeks, before = RUNNERS[kind]
        monday = self.today - timedelta(days=self.today.weekday())
        race_week = monday + timedelta(weeks=WEEKS_TO_RACE)
        first, last = race_week - timedelta(weeks=weeks - 1), race_week + timedelta(days=6)
        self.race_day = last
        phases: list[dict[str, Any]] = []
        for w, label in enumerate(PHASE[16 - weeks:], 1):
            if phases and phases[-1]["label"] == label:
                phases[-1]["to_week"] = w
            else:
                phases.append({"label": label, "from_week": w, "to_week": w})
        goal = kind != "no-goal"
        milestones = [{"label": RACE, "date": last.isoformat(), "target": TARGET, "tier": "goal"}] if goal else []
        built: dict[tuple[str, str], int] = {}
        for w in range(weeks):
            n = 16 - weeks + w
            for weekday, name, sport, steps, note in _week(n):
                if not goal and name == RACE:
                    name, steps = "Long run 16 km", [{"type": "interval", "distance_meters": 16000, "pace": STEADY}]
                day = first + timedelta(weeks=w, days=weekday)
                title = training_plan.tagged(name, LABEL if goal else "RUN")
                key = (title, PHASE[n])
                if key not in built:
                    description = training_plan.describe(f"{RACE} {TARGET}" if goal else "Keep running well", LABEL if goal else "RUN", first, last, note,
                                                         name=f"{weeks}-week plan", phase=PHASE[n], milestones=milestones, phases=phases)
                    model = (build_strength_workout(title, [{"exercise": "Dumbbell Split Squat", "sets": 3, "reps": 8}, {"exercise": "Calf Raise", "sets": 3, "reps": 15},
                                                            {"exercise": "Plank", "sets": 3, "duration_seconds": 40}], description)
                             if sport == "strength" else build_workout(title, sport, steps, description))[0]
                    built[key] = self.upload_workout(model.to_dict())["workoutId"]
                self.schedule_workout(built[key], day.isoformat())
                if day < self.today - timedelta(days=2 if kind == "stopped" else 0) and ((last - day).days // 7, weekday) not in MISSED:
                    self._run(day, name, sport, built[key])
        # The running before the plan: four days a week, a little more each month, and a race.
        for back in range(1, before + 1):
            at = first - timedelta(weeks=back)
            easier = 0.8 if back % 4 == 0 else 1
            share = max(0.7, 1 - back / 50) * easier
            for weekday, km, pace, hr, name in ((1, 7, 350, 141, "Easy run"), (3, 7, 311, 157, "Tempo run"), (5, 5, 352, 139, "Easy run"), (6, 15, 354, 145, "Long run")):
                if back == 4 and weekday == 6:
                    self._free(at + timedelta(days=6), "Town 10K", 10, 278, 171, race=True)
                elif back == 30 and weekday == 6:
                    self._free(at + timedelta(days=6), "Park Half", 21.1, 295, 166, race=True)
                elif not (back == 4 and weekday == 5):
                    self._free(at + timedelta(days=weekday), name, round(km * share, 1), pace + back // 3, hr)
        if kind == "long":  # the quickest kilometre Garmin found inside a run: one last spring, and a quicker one this month
            hard = [a for a in self.demo_activities.values() if "Tempo" in a["activityName"] or "threshold" in a["activityName"]]
            hard.sort(key=lambda a: a["startTimeLocal"])
            hard[len(hard) // 3]["fastestSplit_1000"], hard[-1]["fastestSplit_1000"] = 263.0, 254.4

    def login(self, tokenstore: str | None = None) -> tuple[None, None]:
        done = super().login(tokenstore)
        self.full_name = NAME
        return done

    def _keep(self, day: date, name: str, laps: list[dict[str, Any]], *, workout: int | None = None, sport: str = "running", race: bool = False) -> None:
        metres, seconds = sum(l["metres"] for l in laps), sum(l["seconds"] for l in laps)
        aid, self._next = self._next, self._next + 1
        self.demo_activities[aid] = {
            "activityId": aid, "activityName": name, "activityType": {"typeKey": "strength_training" if sport == "strength" else "running"},
            "startTimeLocal": f"{day.isoformat()} {'18:30:00' if sport == 'strength' else '07:05:00'}", "distance": float(metres), "duration": float(seconds),
            "movingDuration": float(seconds), "averageSpeed": metres / seconds if metres else None,
            "averageHR": round(sum((l["hr0"] + l["hr1"]) / 2 * l["seconds"] for l in laps) / seconds), "maxHR": max(l["hr1"] for l in laps),
            **({"workoutId": workout} if workout else {}), **({"eventType": {"typeKey": "race"}} if race else {})}
        self.demo_laps[aid] = laps

    def _run(self, day: date, name: str, sport: str, workout: int) -> None:
        if sport == "strength":
            return self._keep(day, name, [{"metres": 0, "seconds": 2100, "hr0": 92, "hr1": 104, "intensity": "ACTIVE"}], workout=workout, sport=sport)
        laps = _laps_for(self.uploaded[workout], day.toordinal(), False)
        for lap in laps:
            pace = lap["seconds"] / lap["metres"] * 1000
            if lap["intensity"] != "ACTIVE":
                lap["seconds"] = round(lap["seconds"] * 1.07)
            elif lap["metres"] > 1000 and pace < 320:
                lap["seconds"] = round((pace + SLOWER) * lap["metres"] / 1000)
        self._keep(day, name, laps, workout=workout)

    def _free(self, day: date, name: str, km: float, pace: int, hr: int, race: bool = False) -> None:
        laps, left = [], round(km * 1000)
        while left > 0:
            metres = min(1000, left)
            laps.append({"metres": metres, "seconds": round(metres / 1000 * pace), "hr0": hr - 3, "hr1": hr + 4, "intensity": "ACTIVE"})
            left -= metres
        self._keep(day, name, laps, race=race)

    def _unread(self, day: str) -> bool:
        return self.kind == "stopped" and day > (self.today - timedelta(days=3)).isoformat()

    def get_device_last_used(self) -> dict[str, Any]:
        found = super().get_device_last_used()
        if self.kind == "stopped":
            at = datetime.combine(self.today - timedelta(days=3), time(8, 19), timezone.utc)
            return {**found, "lastUsedDeviceUploadTime": int(at.timestamp() * 1000)}
        return found

    def get_sleep_data(self, day: str) -> dict[str, Any]:
        return {} if self._unread(day) else super().get_sleep_data(day)

    def get_training_readiness(self, day: str) -> list[dict[str, Any]]:
        return [] if self._unread(day) else super().get_training_readiness(day)

    def get_hrv_data(self, day: str) -> dict[str, Any]:
        return {} if self._unread(day) else super().get_hrv_data(day)

    def get_race_predictions(self, *args: Any, **kwargs: Any) -> Any:
        found = super().get_race_predictions(*args, **kwargs)
        fix = lambda r: {**r, "time5K": 1335, "time10K": 2775, "timeHalfMarathon": 6180, "timeMarathon": 13260} if isinstance(r, dict) else r  # noqa: E731
        return [fix(r) for r in found] if isinstance(found, list) else fix(found)

    def get_stats(self, day: str) -> dict[str, Any]:
        if self._unread(day):
            return {}
        return {**super().get_stats(day), "restingHeartRate": 49, "lastSevenDaysAvgRestingHeartRate": 50}


def at(kind: str, today: date) -> OneRunner:
    return OneRunner(kind, today)


if __name__ == "__main__":
    r = OneRunner("steady", date(2027, 1, 2))
    for a in sorted(r.demo_activities.values(), key=lambda a: a["startTimeLocal"])[-30:]:
        print(a["startTimeLocal"][:10], a["activityName"], round(a["distance"] / 1000, 1), a["averageHR"])
