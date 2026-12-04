#!/usr/bin/env python3
"""Writes the ten run-review fixtures in tests/fixtures/coach_review/.

Every fixture is synthetic: invented names ("Tempo 3 x 2 km", "Spring Half"), invented dates and
numbers, placeholder 9-digit ids, no real person. They hold fake tool results in the shapes the real
tools return, so they run through the real assembler (garmin_mcp/coach_review.py) and, in the flow
test, through chat_pilot with the tool functions replaced:

    get_plan, get_activities, get_readiness, get_fitness, get_activity_details,
    get_workout (by workout id) and splits (raw lap data of earlier sessions, by activity id).

The run's rows are made by the real producers (server._summarise_lap, _summarise_activity, _reps,
training_plan.workout_steps, conditions.shape_weather, metrics.shape_readiness, easy_check.check) so a
shape cannot drift from what Garmin's answers look like. Run it again after changing a fixture here:

    .venv/bin/python scripts/make_coach_review_fixtures.py
"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import conditions, easy_check, metrics, server, training_plan  # noqa: E402
from garmin_mcp.formatting import duration  # noqa: E402

OUT = ROOT / "tests" / "fixtures" / "coach_review"
DAY = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def mmss(s: float) -> str:
    s = int(round(s))
    return f"{s // 60}:{s % 60:02d}"


# -- raw Garmin shapes ----------------------------------------------------------------------------

def lap(i: int, kind: str, metres: float, pace_s: float, hr: float) -> dict:
    """One of Garmin's lapDTOs, as get_activity_splits returns it."""
    secs = round(metres / 1000 * pace_s, 1)
    return {"lapIndex": i, "distance": float(metres), "duration": secs, "movingDuration": secs, "elapsedDuration": secs,
            "averageHR": float(hr), "maxHR": float(hr + 6), "intensityType": kind, "elevationGain": 5.0,
            "averageRunCadence": 172.0}


def laps_of(spec: list[tuple]) -> list[dict]:
    return [lap(i, *row) for i, row in enumerate(spec, 1)]


def rep_laps(warm_km: float, reps: list[tuple[float, float]], rep_m: float, jog_s: int, cool_km: float,
             warm_pace: float = 335, cool_pace: float = 340, jog_pace: float = 400) -> list[tuple]:
    """Lap specs of a structured session: warm-up, (rep, jog) x n, cool-down. reps are (pace_s, bpm)."""
    rows: list[tuple] = [("WARMUP", warm_km * 1000, warm_pace, 126)]
    for pace, hr in reps:
        rows.append(("INTERVAL", rep_m, pace, hr))
        rows.append(("RECOVERY", jog_s / jog_pace * 1000, jog_pace, max(120, hr - 22)))
    rows.pop()   # no jog after the last rep
    rows.append(("COOLDOWN", cool_km * 1000, cool_pace, 132))
    return rows


def flat_activity(aid: int, name: str, start: str, laps: list[dict], type_key: str = "running") -> dict:
    metres = sum(l["distance"] for l in laps)
    secs = sum(l["duration"] for l in laps)
    hr = sum(l["averageHR"] * l["duration"] for l in laps) / secs
    return {"activityId": aid, "activityName": name, "activityType": {"typeKey": type_key}, "startTimeLocal": start,
            "locationName": "Riverside", "distance": metres, "duration": secs, "elapsedDuration": secs,
            "movingDuration": secs, "averageSpeed": metres / secs, "averageHR": hr,
            "maxHR": max(l["maxHR"] for l in laps), "calories": round(metres / 1000 * 62),
            "elevationGain": round(metres / 1000 * 7), "averageRunningCadenceInStepsPerMinute": 172.0,
            "aerobicTrainingEffect": 3.1, "anaerobicTrainingEffect": 1.2, "vO2MaxValue": 54.0}


def weather(temp_c: float, feels_c: float, dew_c: float, humidity: float, wind: float, gust: float, desc: str) -> dict:
    f = lambda c: c * 9 / 5 + 32   # noqa: E731 - Garmin sends degrees Fahrenheit, shape_weather converts
    return conditions.shape_weather({"temp": f(temp_c), "apparentTemp": f(feels_c), "dewPoint": f(dew_c),
                                     "relativeHumidity": humidity, "windSpeed": wind, "windGust": gust,
                                     "windDirectionCompassPoint": "sw", "weatherTypeDTO": {"desc": desc},
                                     "weatherStationDTO": {"name": "Riverside station"}}, "metric")


def target_step(kind: str, metres: float | None, secs: float | None, pace: tuple[int, int] | None = None,
                hr: tuple[int, int] | None = None, order: int = 1) -> dict:
    step: dict = {"type": "ExecutableStepDTO", "stepOrder": order, "stepType": {"stepTypeKey": kind}}
    if metres:
        step["endCondition"] = {"conditionTypeKey": "distance"}
        step["endConditionValue"] = metres
    else:
        step["endCondition"] = {"conditionTypeKey": "time"}
        step["endConditionValue"] = secs
    if pace:
        step["targetType"] = {"workoutTargetTypeKey": "pace.zone"}
        step["targetValueOne"], step["targetValueTwo"] = 1000 / pace[0], 1000 / pace[1]
    elif hr:
        step["targetType"] = {"workoutTargetTypeKey": "heart.rate.zone"}
        step["targetValueOne"], step["targetValueTwo"] = hr
    return step


def repeat(times: int, steps: list[dict], order: int) -> dict:
    return {"type": "RepeatGroupDTO", "stepOrder": order, "numberOfIterations": times, "workoutSteps": steps}


def workout(wid: int, name: str, steps: list[dict], km: float, minutes: float, description: str = "") -> dict:
    """get_workout's answer, with steps read by training_plan.workout_steps from a Garmin workout."""
    garmin = {"workoutName": name, "sportType": {"sportTypeKey": "running"},
              "workoutSegments": [{"workoutSteps": steps}]}
    read = training_plan.workout_steps(garmin)
    out = {"workout_id": wid, "name": name, "sport": "running",
           "estimated_duration": f"{int(minutes) // 60}h {int(minutes) % 60:02d}m 00s" if minutes >= 60 else f"{int(minutes)}m 00s",
           "estimated_distance_km": km, "description": description or None, "main_target": training_plan.main_target(read),
           "steps": read}
    return {k: v for k, v in out.items() if v is not None}


def readiness(day: str, score: int, level: str, hrv: tuple, sleep: tuple, rhr: tuple, status: str, ratio: str,
              recovery_min: int) -> dict:
    last, weekly, band, hrv_status = hrv
    hours, sleep_score = sleep
    return metrics.shape_readiness(
        day,
        [{"score": score, "level": level, "recoveryTime": recovery_min, "feedbackShort": "READY",
          "sleepScoreFactorFeedback": "GOOD" if sleep_score >= 70 else "POOR"}],
        {"mostRecentTrainingStatus": {"latestTrainingStatusData": {"1": {
            "primaryTrainingDevice": True, "trainingStatusFeedbackPhrase": status,
            "acuteTrainingLoadDTO": {"dailyAcuteChronicWorkloadRatio": 1.05, "acwrStatus": ratio}}}}},
        {"hrvSummary": {"lastNightAvg": last, "weeklyAvg": weekly, "status": hrv_status,
                        "baseline": {"balancedLow": band[0], "balancedUpper": band[1]}}},
        {"restingHeartRate": rhr[0], "lastSevenDaysAvgRestingHeartRate": rhr[1]},
        {"dailySleepDTO": {"sleepTimeSeconds": int(hours * 3600), "sleepScores": {"overall": {"value": sleep_score}}},
         "avgOvernightHrv": last})


FITNESS = {"race_predictions": {"5k": {"time": "19m 40s"}, "10k": {"time": "41m 10s"},
                                "half_marathon": {"time": "1h 31m 20s"}, "marathon": {"time": "3h 12m 00s"}},
           "race_predictions_as_of": "2026-11-27", "lactate_threshold": {"heart_rate_bpm": 168, "pace_per_km": "4:05 /km"},
           "vo2max": 54.0, "zones": {"heart_rate": {"max_hr": 188, "resting_hr": 48,
                                                    "zones": [{"zone": 1, "bpm": [95, 130]}, {"zone": 2, "bpm": [131, 150]}]}}}


# -- the plan ---------------------------------------------------------------------------------------

PHASES = {
    10: [("Base", 1, 3), ("Build", 4, 6), ("Peak", 7, 9), ("Taper", 10, 10)],
    12: [("Base", 1, 4), ("Build", 5, 8), ("Peak", 9, 10), ("Taper", 11, 12)],
    14: [("Base", 1, 5), ("Build", 6, 10), ("Peak", 11, 12), ("Taper", 13, 14)],
    16: [("Base", 1, 6), ("Build", 7, 12), ("Peak", 13, 14), ("Taper", 15, 16)],
    18: [("Base", 1, 5), ("Build", 6, 13), ("Peak", 14, 16), ("Taper", 17, 18)],
    19: [("Base", 1, 7), ("Build", 8, 14), ("Peak", 15, 17), ("Taper", 18, 19)],
    24: [("Base", 1, 9), ("Build", 10, 18), ("Peak", 19, 22), ("Taper", 23, 24)],
}


class Plan:
    """A get_plan answer built from a few sessions: rows in training_plan.summarise's shape."""

    def __init__(self, today: date, race_day: date, weeks_total: int, label: str, name: str, goal_text: str,
                 race_name: str, race_km: float, race_target: str | None, extra_races: list[dict] | None = None):
        self.today, self.race_day, self.weeks_total = today, race_day, weeks_total
        self.label, self.name, self.goal_text = label, name, goal_text
        self.race = {"name": race_name, "distance_km": race_km, "target": race_target}
        self.extra_races = extra_races or []
        self.rows: list[dict] = []
        self.week_one = monday(race_day) - timedelta(weeks=weeks_total - 1)
        self.week_of_today = (monday(today) - self.week_one).days // 7 + 1

    def d(self, offset: int) -> date:
        return self.today + timedelta(days=offset)

    def add(self, offset: int, name: str, type_: str, km: float | None, status: str | None = None, *, aid: int | None = None,
            pace: str | None = None, bpm: int | None = None, actual_km: float | None = None, wid: int | None = None,
            done_on: int | None = None, optional: bool = False, laps: list[dict] | None = None) -> None:
        if laps:
            # The row says what the run's own laps say: pace, heart rate and distance as get_plan reads them.
            metres, secs = sum(l["distance"] for l in laps), sum(l["duration"] for l in laps)
            pace = f"{mmss(secs / (metres / 1000))} /km"
            bpm = round(sum(l["averageHR"] * l["duration"] for l in laps) / secs)
            actual_km = round(metres / 1000, 1)
        day = self.d(offset)
        status = status or ("today" if offset == 0 else "ahead" if offset > 0 else "missed")
        row = {"date": day.isoformat(), "day": DAY[day.weekday()], "name": f"{name} · {self.label}", "type": type_,
               "sport": "run", "kind": "run", "status": status}
        if optional:
            row["optional"] = True
        if aid:
            row.update({"activity_id": aid, "actual_km": actual_km or km, "actual_pace": pace, "actual_bpm": bpm})
        if done_on is not None:
            row["done_on"] = self.d(done_on).isoformat()
        wid = wid or 880000000 + len(self.rows) + 1
        row.update({"workout_id": wid, "schedule_id": 770000000 + len(self.rows) + 1})
        if km:
            row["planned_km"] = km
        self.rows.append({k: v for k, v in row.items() if v is not None})

    def answer(self) -> dict:
        weeks: dict[int, dict] = {}
        for r in sorted(self.rows, key=lambda r: r["date"]):
            number = (monday(date.fromisoformat(r["date"])) - self.week_one).days // 7 + 1
            weeks.setdefault(number, {"week": number, "starts": monday(date.fromisoformat(r["date"])).isoformat(),
                                      "sessions": []})["sessions"].append(r)
        for w in weeks.values():
            statuses = [s["status"] for s in w["sessions"]]
            w["done"] = sum(s.startswith("done") for s in statuses)
            w["missed"] = statuses.count("missed")
            w["planned"] = len(statuses)
            w["current"] = w["starts"] == monday(self.today).isoformat()
            w["planned_km"] = round(sum(s.get("planned_km") or 0 for s in w["sessions"]), 1)
            w["run_km"] = round(sum(s.get("actual_km") or 0 for s in w["sessions"]), 1)
        ordered = [weeks[k] for k in sorted(weeks)]
        past = [r for r in self.rows if r["status"] in ("done", "done, moved", "missed")]
        completed = sum(r["status"].startswith("done") for r in past)
        upcoming = sorted((r for r in self.rows if r["status"] in ("today", "ahead")), key=lambda r: r["date"])
        phases = [{"label": lab, "from_week": a, "to_week": b, "short": f"{lab} weeks {a}-{b}"}
                  for lab, a, b in PHASES[self.weeks_total]]
        goal_race = {**self.race, "date": self.race_day.isoformat(), "week": self.weeks_total, "day": 6, "tier": "goal"}
        races = sorted([goal_race, *self.extra_races], key=lambda r: r["date"])
        races = [{k: v for k, v in r.items() if v is not None} for r in races]
        this = next((w for w in ordered if w["current"]), None) or {}
        return {
            "current_plan": {"label": self.label, "name": self.name, "starts": self.week_one.isoformat(),
                             "ends": self.race_day.isoformat(), "weeks_total": self.weeks_total,
                             "week": self.week_of_today, "goal": self.goal_text,
                             "method": "Three easy days, one quality day, one long run a week"},
            "source": "calendar",
            "phases": phases, "races": races,
            "this_week": {"planned": this.get("planned_km", 0), "done": this.get("run_km", 0), "unit": "km",
                          "to_go": round(max(0, this.get("planned_km", 0) - this.get("run_km", 0)), 1)},
            "starts": self.week_one.isoformat(), "ends": self.race_day.isoformat(),
            "sessions_total": len(self.rows), "completed": completed, "missed": len(past) - completed,
            "remaining": len(upcoming), "next_session": upcoming[0] if upcoming else None,
            "completion_percent": round(completed / len(past) * 100) if past else None,
            "review": {"this_week_remaining": [r["name"] for r in upcoming][:3]},
            "for_the_assistant": "Answer in a sentence or two; the card is drawn for the user.",
            "app": "https://example.invalid/app/#/plan", "_card": "plan",
            "how_to_adapt": "To move a session: unschedule_workout with its schedule_id, then schedule_workout.",
            "weeks": ordered,
        }


def activity_row(aid: int, name: str, start: str, km: float, pace_s: float, hr: float, type_: str = "running") -> dict:
    secs = km * pace_s
    return {"activity_id": aid, "name": name, "type": type_, "start_local": start, "distance_km": km,
            "duration": duration(secs), "pace_per_km": f"{mmss(pace_s)} /km",
            "heart_rate": {"average_bpm": hr, "max_bpm": hr + 12}}


def details_answer(aid: int, name: str, start: str, laps: list[dict], *, wx: dict | None, check: dict | None = None,
                   planned_card: str | None = None, week_label: str | None = None, verdict: str | None = None) -> dict:
    flat = flat_activity(aid, name, start, laps)
    out: dict = {"activity_id": aid, "summary": server._summarise_activity(flat)}
    if wx:
        out["weather"] = wx
    out["shoes"] = {"name": "Daily trainer", "total_km": 412}
    out["hr_zones"] = [{"zone": z, "time": f"{m}m 00s"} for z, m in zip((1, 2, 3, 4, 5), (3, 28, 12, 5, 1))]
    if check:
        out["easy_check"] = check
    reps = server._reps(laps)
    if reps:
        out["reps"] = reps
    out["splits_count"] = len(laps)
    out["splits"] = [server._summarise_lap(l, i) for i, l in enumerate(laps, 1)]
    # The large part the model is not given: per-km splits and lap detail (kept to prove it stays out).
    out["inside"] = {"km_splits": [{"km": i, "pace": mmss(300 + i)} for i in range(1, 12)],
                     "laps": [{"lap": i, "hr_drift_bpm": 0} for i in range(1, len(laps) + 1)]}
    out["terrain"] = {"ascent_m": flat["elevationGain"], "profile": "rolling"}
    out["same_route"] = {"runs": 6, "note": "Run on this route six times this year"}
    # UI-only keys the real answer carries and chat_pilot strips.
    out["card"] = {"type": "run", "planned": planned_card, "week": week_label, "verdict": verdict,
                   "app_url": "https://example.invalid/app/#/run/" + str(aid)}
    out["share_image"] = "https://example.invalid/share/" + str(aid) + ".png"
    out["strava_caption"] = f"{name}, from Daash"
    return out


def write(fx: dict) -> None:
    path = OUT / f"{fx['id']}.json"
    path.write_text(json.dumps(fx, indent=1, ensure_ascii=False) + "\n")
    print("wrote", path.relative_to(ROOT))


def tools_block(plan: dict, activities: list[dict], ready: dict | None, details: dict, wk: dict | None,
                splits: dict | None) -> dict:
    return {"get_plan": plan, "get_activities": {"count": len(activities), "activities": activities},
            "get_readiness": ready if ready is not None else {"error": "Timeout"}, "get_fitness": FITNESS,
            "get_activity_details": details, "get_workout": {str(wk["workout_id"]): wk} if wk else {},
            "splits": {str(k): v for k, v in (splits or {}).items()}}


def goal_days(plan: Plan) -> int:
    return (plan.race_day - plan.today).days


# -- the ten fixtures -------------------------------------------------------------------------------

def tempo_hit() -> dict:
    today = date(2026, 12, 1)
    p = Plan(today, date(2027, 1, 17), 12, "SH", "Spring Half", "Half marathon, 1:35:00, 17 January", "Spring Half", 21.1, "1:35:00")
    steps = [target_step("warmup", 2000, None, order=1),
             repeat(3, [target_step("interval", 2000, None, pace=(240, 248), order=1),
                        target_step("recovery", None, 90, order=2)], 2),
             target_step("cooldown", 2000, None, order=3)]
    wk = workout(880000100, "Tempo 3 x 2 km · SH", steps, 10.5, 56)
    # Earlier tempo sessions: three weeks of the same session, a touch slower and a touch higher.
    sims = [(-7, "Tempo 3 x 3 km", 910000012, [(246, 162), (245, 163), (244, 164)], 3000),
            (-14, "Tempo 4 x 2 km", 910000011, [(246, 163), (247, 163), (248, 164), (247, 164)], 2000),
            (-21, "Tempo 3 x 2 km", 910000010, [(249, 165), (249, 165), (250, 166)], 2000)]
    splits = {}
    for off, name, aid, reps, rep_m in sims:
        spec = rep_laps(2, reps, rep_m, 90, 2)
        p.add(off, name, "threshold", 10.5, "done", aid=aid, laps=laps_of(spec))
        splits[aid] = {"lapDTOs": laps_of(spec)}
    p.add(-5, "Easy run 8 km", "easy", 8, "done", aid=910000013, pace="5:30 /km", bpm=140, actual_km=8.0)
    p.add(-4, "Long run 16 km", "long", 16, "done", aid=910000014, pace="5:35 /km", bpm=146, actual_km=16.0)
    p.add(1, "Easy run 8 km", "easy", 8)
    p.add(2, "Easy run 6 km", "easy", 6)
    p.add(4, "Long run 16 km", "long", 16)
    p.add(7, "Tempo 4 x 2 km", "threshold", 11)
    p.add(8, "Easy run 8 km", "easy", 8)
    p.add(11, "Long run 18 km", "long", 18)
    spec = rep_laps(2, [(243, 160), (243, 161), (244, 163)], 2000, 90, 2)
    laps = laps_of(spec)
    p.add(0, "Tempo 3 x 2 km", "threshold", 10.5, "done", aid=910000001, wid=880000100, laps=laps)
    details = details_answer(910000001, "Tempo 3 x 2 km", "2026-12-01 09:10:33", laps,
                             wx=weather(14, 13, 9, 72, 10, 16, "Cloudy"), planned_card="Tempo 3 x 2 km", week_label="Week 6 of 12",
                             verdict="Hit all three reps on target. Heart rate held steady across them.")
    acts = [activity_row(910000001, "Tempo 3 x 2 km", "2026-12-01 09:10:33", 10.2, 316, 151),
            activity_row(910000014, "Long run 16 km", "2026-11-27 08:02:10", 16.0, 335, 146),
            activity_row(910000013, "Easy run 8 km", "2026-11-26 07:40:12", 8.0, 330, 140)]
    ready = readiness("2026-12-01", 71, "HIGH", (54, 52, (46, 60), "BALANCED"), (7.7, 82), (48, 49), "PRODUCTIVE_3", "OPTIMAL", 840)
    return {"id": "tempo_hit", "intent": "A hit: three tempo reps inside the target, quicker than the last sessions of this kind at a lower heart rate, in a build week.",
            "today": today.isoformat(), "question": "How did my run on Tue 1 Dec (Tempo 3 x 2 km) go against the plan?",
            "ask": {"where": "run", "context": {"activity_id": 910000001, "date": "2026-12-01"}},
            "tools": tools_block(p.answer(), acts, ready, details, wk, splits),
            "expect": {"parts": ["run", "planned", "actual", "goal", "phase", "next", "similar", "readiness"],
                       "contains": ["Spring Half", "target 1:35:00", f"{goal_days(p)} days to go", "Build phase", "week 6 of 12",
                                    "Tempo 3 x 3 km", "4:00-4:08", "All 3 reps were inside the target range"],
                       "absent": ["activity_id", "workout_id", "schedule_id", "http", "\"weeks\"", "\"splits\"", "\"inside\""],
                       "similar_count": 3, "max_chars": 4500,
                       "verdict_hint": "Spot on: reps inside the range, faster than recent sessions at a lower heart rate. Fitness is moving the right way; keep the patience for the half."}}


def easy_hit() -> dict:
    today = date(2026, 11, 10)
    p = Plan(today, date(2027, 2, 14), 16, "WT", "Winter 10k", "10k, 42:00, 14 February", "Winter 10k", 10.0, "42:00")
    steps = [target_step("interval", 8000, None, hr=(60, 140), order=1)]
    wk = workout(880000200, "Easy run 8 km · WT", steps, 8.0, 44)
    p.add(-2, "Easy run 8 km", "easy", 8, "done", aid=910000023, pace="5:26 /km", bpm=144, actual_km=8.0)
    p.add(-5, "Easy run 7 km", "easy", 7, "done", aid=910000022, pace="5:28 /km", bpm=143, actual_km=7.0)
    p.add(-7, "Easy run 8 km", "easy", 8, "done", aid=910000021, pace="5:30 /km", bpm=142, actual_km=8.0)
    p.add(-4, "Long run 12 km", "long", 12, "done", aid=910000024, pace="5:45 /km", bpm=145, actual_km=12.0)
    p.add(1, "Strides 6 km", "easy", 6)
    p.add(2, "Tempo 4 km", "threshold", 9)
    p.add(4, "Long run 13 km", "long", 13)
    p.add(5, "Easy run 7 km", "easy", 7)
    p.add(7, "Easy run 8 km", "easy", 8)
    spec = [("ACTIVE", 1000, p_, h) for p_, h in ((329, 133), (328, 136), (327, 138), (327, 139), (326, 139), (327, 140), (326, 140), (326, 139))]
    laps = laps_of(spec)
    p.add(0, "Easy run 8 km", "easy", 8, "done", aid=910000002, wid=880000200, laps=laps)
    check = easy_check.check({"n": "Easy run 8 km", "ty": "easy", "tg": "up to 140 bpm"}, laps, flat_activity(910000002, "x", "2026-11-10 07:30:00", laps))
    details = details_answer(910000002, "Easy run 8 km", "2026-11-10 07:30:00", laps, wx=weather(9, 8, 6, 80, 9, 14, "Overcast"),
                             check=check, planned_card="Easy run 8 km", week_label="Week 3 of 16",
                             verdict="An easy run, kept easy against its heart rate cap.")
    acts = [activity_row(910000002, "Easy run 8 km", "2026-11-10 07:30:00", 8.0, 327, 138),
            activity_row(910000023, "Easy run 8 km", "2026-11-08 07:41:00", 8.0, 326, 144),
            activity_row(910000024, "Long run 12 km", "2026-11-06 08:20:00", 12.0, 345, 145)]
    ready = readiness("2026-11-10", 78, "HIGH", (58, 56, (48, 64), "BALANCED"), (7.4, 80), (47, 48), "MAINTAINING_2", "OPTIMAL", 600)
    return {"id": "easy_hit", "intent": "A hit: an easy run held under its heart rate cap in the base phase, the same pace as recent easy runs for fewer beats.",
            "today": today.isoformat(), "question": "How did my run on Tue 10 Nov (Easy run 8 km) go against the plan?",
            "ask": {"where": "run", "context": {"activity_id": 910000002, "date": "2026-11-10"}},
            "tools": tools_block(p.answer(), acts, ready, details, wk, None),
            "expect": {"parts": ["run", "planned", "actual", "goal", "phase", "next", "similar", "readiness"],
                       "contains": ["Winter 10k", "target 42:00", f"{goal_days(p)} days to go", "Base phase", "week 3 of 16",
                                    "up to 140 bpm", "easy check", "matched their average", "Strides 6 km"],
                       "absent": ["activity_id", "workout_id", "schedule_id", "http", "\"weeks\"", "\"splits\"", "\"inside\""],
                       "similar_count": 3, "max_chars": 4500,
                       "verdict_hint": "Solid and steady: aerobic base building, same pace as the last easy runs for fewer beats. Protect it; keep easy easy."}}


def intervals_missed() -> dict:
    today = date(2026, 11, 18)
    p = Plan(today, date(2027, 1, 10), 14, "MF", "Midwinter 5k", "5k, 19:30, 10 January", "Midwinter 5k", 5.0, "19:30")
    steps = [target_step("warmup", 2000, None, order=1),
             repeat(6, [target_step("interval", 800, None, pace=(215, 225), order=1), target_step("recovery", None, 90, order=2)], 2),
             target_step("cooldown", 2000, None, order=3)]
    wk = workout(880000300, "Intervals 6 x 800 m · MF", steps, 9.5, 52)
    sims = [(-7, "Intervals 6 x 800 m", 910000032, [(221, 170), (221, 171), (222, 172), (222, 172), (223, 174), (224, 175)]),
            (-14, "Intervals 5 x 1 km", 910000031, [(224, 168), (225, 170), (225, 171), (226, 172), (226, 173)])]
    splits = {}
    for off, name, aid, reps in sims:
        rep_m = 800 if "800" in name else 1000
        splits[aid] = {"lapDTOs": laps_of(rep_laps(2, reps, rep_m, 90, 2))}
        p.add(off, name, "intervals", 9.5, "done", aid=aid, laps=laps_of(rep_laps(2, reps, rep_m, 90, 2)))
    p.add(-3, "Long run 14 km", "long", 14, "done", aid=910000033, pace="5:40 /km", bpm=147, actual_km=14.0)
    p.add(1, "Easy run 8 km", "easy", 8)
    p.add(3, "Tempo 3 x 2 km", "threshold", 10)
    p.add(5, "Long run 15 km", "long", 15)
    p.add(7, "Easy run 6 km", "easy", 6)
    p.add(9, "Intervals 5 x 1 km", "intervals", 9.5)
    laps = laps_of(rep_laps(2, [(230, 168), (236, 172), (242, 174)], 800, 90, 1.25, cool_pace=420))
    p.add(0, "Intervals 6 x 800 m", "intervals", 9.5, "done", aid=910000003, wid=880000300, laps=laps)
    details = details_answer(910000003, "Intervals 6 x 800 m", "2026-11-18 18:05:00", laps, wx=weather(8, 6, 4, 70, 14, 22, "Light rain"),
                             planned_card="Intervals 6 x 800 m", week_label="Week 7 of 14", verdict="Three of six reps, then stopped.")
    acts = [activity_row(910000003, "Intervals 6 x 800 m", "2026-11-18 18:05:00", 6.1, 334, 154),
            activity_row(910000033, "Long run 14 km", "2026-11-15 08:10:00", 14.0, 340, 147)]
    ready = readiness("2026-11-18", 38, "LOW", (41, 52, (46, 60), "LOW"), (5.8, 58), (53, 48), "STRAINED_1", "HIGH", 2400)
    return {"id": "intervals_missed", "intent": "A miss: only three of six planned reps, cut short at 6.1 of 9.5 km, on a low-readiness day, seven weeks into a build for a 5k.",
            "today": today.isoformat(), "question": "How did my run on Wed 18 Nov (Intervals 6 x 800 m) go against the plan?",
            "ask": {"where": "run", "context": {"activity_id": 910000003, "date": "2026-11-18"}},
            "tools": tools_block(p.answer(), acts, ready, details, wk, splits),
            "expect": {"parts": ["run", "planned", "actual", "goal", "phase", "next", "similar", "readiness"],
                       "contains": ["Midwinter 5k", "Build phase", "Cut short: 6.1 km of 9.5 km", "Only 3 of 6 planned reps",
                                    "3:35-3:45", "HRV low", "score 38"],
                       "absent": ["activity_id", "workout_id", "schedule_id", "http", "\"weeks\"", "\"splits\"", "\"inside\""],
                       "similar_count": 2, "max_chars": 4500,
                       "verdict_hint": "Missed: half the session, on a low readiness day. Observations only, no cause. Reset rather than catch up; the plan stands, a lighter swap is a suggestion."}}


def easy_too_fast() -> dict:
    today = date(2026, 12, 22)
    p = Plan(today, date(2027, 1, 10), 12, "WH", "Winter Half", "Half marathon, 1:36:00, 10 January", "Winter Half", 21.1, "1:36:00")
    steps = [target_step("interval", 8000, None, hr=(125, 140), order=1)]
    wk = workout(880000400, "Easy run 8 km · WH", steps, 8.0, 45)
    p.add(-2, "Easy run 8 km", "easy", 8, "done", aid=910000043, pace="5:32 /km", bpm=139, actual_km=8.0)
    p.add(-4, "Easy run 6 km", "easy", 6, "done", aid=910000042, pace="5:35 /km", bpm=137, actual_km=6.0)
    p.add(-7, "Easy run 8 km", "easy", 8, "done", aid=910000041, pace="5:30 /km", bpm=140, actual_km=8.0)
    p.add(-3, "Long run 18 km", "long", 18, "done", aid=910000044, pace="5:40 /km", bpm=146, actual_km=18.0)
    p.add(1, "Long run 16 km", "long", 16)
    p.add(3, "Easy run 6 km", "easy", 6)
    p.add(5, "Tempo 2 x 3 km", "threshold", 9)
    p.add(7, "Easy run 5 km", "easy", 5)
    p.add(9, "Shakeout 4 km", "easy", 4)
    spec = [("ACTIVE", 1000, p_, h) for p_, h in ((318, 134), (305, 140), (296, 148), (293, 152), (292, 154), (291, 155), (292, 156), (291, 156))]
    laps = laps_of(spec)
    p.add(0, "Easy run 8 km", "easy", 8, "done", aid=910000004, wid=880000400, laps=laps)
    check = easy_check.check({"n": "Easy run 8 km", "ty": "easy", "tg": "125–140 bpm"}, laps, flat_activity(910000004, "x", "2026-12-22 07:30:00", laps))
    details = details_answer(910000004, "Easy run 8 km", "2026-12-22 07:30:00", laps, wx=weather(5, 3, 2, 78, 11, 18, "Cloudy"),
                             check=check, planned_card="Easy run 8 km", week_label="Week 10 of 12", verdict="Ran harder than easy.")
    acts = [activity_row(910000004, "Easy run 8 km", "2026-12-22 07:30:00", 8.0, 295, 152),
            activity_row(910000044, "Long run 18 km", "2026-12-19 08:00:00", 18.0, 340, 146)]
    ready = readiness("2026-12-22", 66, "MODERATE", (50, 52, (46, 60), "BALANCED"), (7.1, 74), (49, 48), "PRODUCTIVE_2", "OPTIMAL", 1200)
    return {"id": "easy_too_fast", "intent": "Too fast: an easy run well above its heart rate target from km 3, nineteen days before the half, with the long run the next day.",
            "today": today.isoformat(), "question": "How did my run on Tue 22 Dec (Easy run 8 km) go against the plan?",
            "ask": {"where": "run", "context": {"activity_id": 910000004, "date": "2026-12-22"}},
            "tools": tools_block(p.answer(), acts, ready, details, wk, None),
            "expect": {"parts": ["run", "planned", "actual", "goal", "phase", "next", "similar", "readiness"],
                       "contains": ["Winter Half", "19 days to go", "Peak phase", "week 10 of 12", "125-140 bpm", "ran harder than easy",
                                    "Long run 16 km"],
                       "absent": ["activity_id", "workout_id", "schedule_id", "http", "\"weeks\"", "\"splits\"", "\"inside\""],
                       "similar_count": 3, "max_chars": 4500,
                       "verdict_hint": "A touch quick: easy days stay easy right before a key long run. One concrete cue: cap the pace, walk the hills."}}


def tempo_heat() -> dict:
    today = date(2026, 7, 23)
    p = Plan(today, date(2026, 9, 27), 16, "AH", "Autumn Half", "Half marathon, 1:34:00, 27 September", "Autumn Half", 21.1, "1:34:00")
    steps = [target_step("warmup", 2000, None, order=1), target_step("interval", None, 1200, pace=(245, 255), order=2),
             target_step("cooldown", 2000, None, order=3)]
    wk = workout(880000500, "Tempo 20 min · AH", steps, 9.0, 50)
    sims = [(-7, "Tempo 20 min", 910000052, 249, 165), (-14, "Tempo 20 min", 910000051, 251, 164)]
    splits = {}
    for off, name, aid, pace, hr in sims:
        splits[aid] = {"lapDTOs": laps_of([("WARMUP", 2000, 335, 126), ("INTERVAL", 1200 / pace * 1000, pace, hr), ("COOLDOWN", 2000, 340, 132)])}
        p.add(off, name, "threshold", 9, "done", aid=aid, laps=splits[aid]["lapDTOs"])
    p.add(-3, "Long run 16 km", "long", 16, "done", aid=910000053, pace="5:40 /km", bpm=146, actual_km=16.0)
    p.add(1, "Easy run 7 km", "easy", 7)
    p.add(3, "Long run 17 km", "long", 17)
    p.add(5, "Easy run 8 km", "easy", 8)
    p.add(7, "Tempo 25 min", "threshold", 9.5)
    p.add(8, "Easy run 7 km", "easy", 7)
    laps = laps_of([("WARMUP", 2000, 338, 134), ("INTERVAL", 1200 / 260 * 1000, 260, 172), ("COOLDOWN", 2000, 350, 150)])
    p.add(0, "Tempo 20 min", "threshold", 9, "done", aid=910000005, wid=880000500, laps=laps)
    details = details_answer(910000005, "Tempo 20 min", "2026-07-23 07:45:00", laps, wx=weather(29, 31, 19, 74, 8, 12, "Hazy sun"),
                             planned_card="Tempo 20 min", week_label="Week 7 of 16", verdict="Slower than the target range, heart rate high.")
    acts = [activity_row(910000005, "Tempo 20 min", "2026-07-23 07:45:00", 8.9, 315, 156),
            activity_row(910000053, "Long run 16 km", "2026-07-20 07:30:00", 16.0, 340, 146)]
    ready = readiness("2026-07-23", 62, "MODERATE", (49, 52, (46, 60), "BALANCED"), (7.0, 72), (49, 48), "PRODUCTIVE_1", "OPTIMAL", 1000)
    return {"id": "tempo_heat", "intent": "Heat: a 20 minute tempo block slower than its range at a higher heart rate than usual, on a 29 C humid morning in a build week.",
            "today": today.isoformat(), "question": "How did my run on Thu 23 Jul (Tempo 20 min) go against the plan?",
            "ask": {"where": "run", "context": {"activity_id": 910000005, "date": "2026-07-23"}},
            "tools": tools_block(p.answer(), acts, ready, details, wk, splits),
            "expect": {"parts": ["run", "planned", "actual", "conditions", "goal", "phase", "next", "similar", "readiness"],
                       "contains": ["Autumn Half", "Build phase", "29 C", "dew point 19", "humidity 74%", "very humid", "slower than the target range",
                                    "4:05-4:15"],
                       "absent": ["activity_id", "workout_id", "schedule_id", "http", "\"weeks\"", "\"splits\"", "\"inside\""],
                       "similar_count": 2, "max_chars": 4500,
                       "verdict_hint": "Slightly hot: judge by effort, not pace, on a hot day; conditions named as conditions, not as a cause in the body; the plan stands."}}


def long_humid_drift() -> dict:
    today = date(2026, 8, 29)
    p = Plan(today, date(2026, 11, 8), 18, "CM", "City Marathon", "Marathon, 3:10:00, 8 November", "City Marathon", 42.2, "3:10:00")
    steps = [target_step("interval", 18000, None, hr=(125, 150), order=1)]
    wk = workout(880000600, "Long run 18 km · CM", steps, 18.0, 102)
    sims = [(-7, "Long run 17 km", 910000062, 342, [(340, 141), (341, 142), (341, 143), (342, 143), (342, 144), (343, 144), (343, 145), (343, 145)]),
            (-14, "Long run 16 km", 910000061, 345, [(344, 140), (345, 141), (345, 141), (346, 142), (346, 142), (346, 143), (345, 143), (345, 143)])]
    splits = {}
    for off, name, aid, pace, kms in sims:
        splits[aid] = {"lapDTOs": laps_of([("ACTIVE", 2000, pace_, hr) for pace_, hr in kms])}
        p.add(off, name, "long", 17, "done", aid=aid, laps=splits[aid]["lapDTOs"])
    p.add(-3, "Tempo 3 x 3 km", "threshold", 11, "done", aid=910000063, pace="5:00 /km", bpm=152, actual_km=11.0)
    p.add(1, "Rest or easy 5 km", "easy", 5, optional=True)
    p.add(2, "Easy run 8 km", "easy", 8)
    p.add(4, "Tempo 4 x 2 km", "threshold", 11)
    p.add(5, "Easy run 8 km", "easy", 8)
    p.add(7, "Long run 20 km", "long", 20)
    paces = [(341, 140), (340, 141), (341, 142), (340, 144), (341, 145), (340, 146), (340, 148), (341, 149), (340, 150), (341, 151),
             (340, 151), (340, 152), (341, 152), (340, 153), (341, 153), (340, 153), (341, 154), (340, 154)]
    laps = laps_of([("ACTIVE", 1000, a, b) for a, b in paces])
    p.add(0, "Long run 18 km", "long", 18, "done", aid=910000006, wid=880000600, laps=laps)
    details = details_answer(910000006, "Long run 18 km", "2026-08-29 07:15:00", laps, wx=weather(24, 26, 17, 78, 10, 15, "Humid"),
                             planned_card="Long run 18 km", week_label="Week 8 of 18", verdict="Even pace held; heart rate rose through the run.")
    acts = [activity_row(910000006, "Long run 18 km", "2026-08-29 07:15:00", 18.0, 340, 148),
            activity_row(910000063, "Tempo 3 x 3 km", "2026-08-26 18:00:00", 11.0, 300, 152)]
    ready = readiness("2026-08-29", 69, "MODERATE", (52, 53, (46, 60), "BALANCED"), (7.3, 78), (48, 48), "PRODUCTIVE_3", "OPTIMAL", 1500)
    return {"id": "long_humid_drift", "intent": "Humid drift: an even-paced 18 km long run with heart rate climbing about 11 bpm, on a warm humid morning, ten weeks from the marathon.",
            "today": today.isoformat(), "question": "How did my run on Sat 29 Aug (Long run 18 km) go against the plan?",
            "ask": {"where": "run", "context": {"activity_id": 910000006, "date": "2026-08-29"}},
            "tools": tools_block(p.answer(), acts, ready, details, wk, splits),
            "expect": {"parts": ["run", "planned", "actual", "conditions", "goal", "phase", "next", "similar", "readiness"],
                       "contains": ["City Marathon", "target 3:10:00", "71 days to go", "Build phase", "24 C", "dew point 17",
                                    "higher in the second half", "A heart rate drift of 4 bpm or more is new"],
                       "absent": ["activity_id", "workout_id", "schedule_id", "http", "\"weeks\"", "\"splits\"", "\"inside\""],
                       "similar_count": 2, "max_chars": 4500,
                       "verdict_hint": "Pacing held; the drift is an observation on a warm humid morning. Cue: practise early fuelling and water for the marathon. No medical claims."}}


def race_week_shakeout() -> dict:
    today = date(2026, 12, 3)
    p = Plan(today, date(2026, 12, 6), 10, "CT", "City 10k", "10k, 41:30, 6 December", "City 10k", 10.0, "41:30")
    steps = [target_step("interval", 5000, None, hr=(60, 135), order=1),
             repeat(4, [target_step("interval", None, 20, pace=(210, 225), order=1), target_step("recovery", None, 40, order=2)], 2)]
    wk = workout(880000700, "Shakeout 5 km + strides · CT", steps, 5.5, 32)
    p.add(-3, "Tempo 2 x 2 km", "threshold", 8, "done", aid=910000072, pace="5:00 /km", bpm=152, actual_km=8.0)
    p.add(-6, "Easy run 8 km", "easy", 8, "done", aid=910000071, pace="5:25 /km", bpm=138, actual_km=8.0)
    p.add(-1, "Easy run 6 km", "easy", 6, "done", aid=910000073, pace="5:30 /km", bpm=135, actual_km=6.0)
    p.add(2, "Shakeout 3 km", "easy", 3)
    p.add(3, "City 10k", "race", 10)
    laps = laps_of([("ACTIVE", 1000, a, b) for a, b in ((345, 122), (340, 126), (338, 128), (336, 129), (335, 130))]
                   + [("INTERVAL", 80, 210, 142), ("RECOVERY", 100, 420, 130), ("INTERVAL", 80, 212, 144), ("RECOVERY", 100, 420, 130),
                      ("INTERVAL", 80, 209, 145), ("RECOVERY", 100, 420, 131), ("INTERVAL", 80, 210, 146)])
    p.add(0, "Shakeout 5 km + strides", "easy", 5.5, "done", aid=910000007, wid=880000700, laps=laps)
    check = easy_check.check({"n": "Shakeout 5 km + strides", "ty": "easy", "tg": "up to 135 bpm"}, laps, flat_activity(910000007, "x", "2026-12-03 08:00:00", laps))
    details = details_answer(910000007, "Shakeout 5 km + strides", "2026-12-03 08:00:00", laps, wx=weather(7, 5, 3, 70, 9, 14, "Clear"),
                             check=check, planned_card="Shakeout 5 km + strides", week_label="Week 10 of 10", verdict="An easy shakeout.")
    acts = [activity_row(910000007, "Shakeout 5 km + strides", "2026-12-03 08:00:00", 5.5, 335, 128),
            activity_row(910000073, "Easy run 6 km", "2026-12-02 07:40:00", 6.0, 330, 135)]
    ready = readiness("2026-12-03", 82, "HIGH", (60, 58, (48, 64), "BALANCED"), (8.0, 86), (46, 47), "PEAKING_1", "OPTIMAL", 300)
    return {"id": "race_week_shakeout", "intent": "Race week: an easy shakeout with strides three days before the goal 10k, heart rate low, readiness good.",
            "today": today.isoformat(), "question": "How did my run on Thu 3 Dec (Shakeout 5 km + strides) go against the plan?",
            "ask": {"where": "run", "context": {"activity_id": 910000007, "date": "2026-12-03"}},
            "tools": tools_block(p.answer(), acts, ready, details, wk, None),
            "expect": {"parts": ["run", "planned", "actual", "goal", "phase", "next", "similar", "readiness"],
                       "contains": ["City 10k", "target 41:30", "3 days to go", "Plan: race week", "up to 135 bpm", "Sat 5 Dec", "Sun 6 Dec"],
                       "absent": ["activity_id", "workout_id", "schedule_id", "http", "\"weeks\"", "\"splits\"", "\"inside\""],
                       "similar_count": 2, "max_chars": 4500,
                       "verdict_hint": "Controlled and sharp: race week framing, one cue about the first kilometre of the race, the plan stands, no changes."}}


def base_long_steady() -> dict:
    today = date(2026, 10, 3)
    p = Plan(today, date(2027, 1, 31), 19, "SM", "Spring Marathon", "Marathon, 3:15:00, 31 January", "Spring Marathon", 42.2, "3:15:00")
    steps = [target_step("interval", 12000, None, hr=(125, 145), order=1)]
    wk = workout(880000800, "Long run 12 km · SM", steps, 12.0, 70)
    sims = [(-7, "Long run 11 km", 910000082, 352, [(350, 134), (351, 136), (352, 137), (352, 138), (353, 138), (353, 139)]),
            (-14, "Long run 10 km", 910000081, 355, [(354, 133), (355, 135), (355, 136), (356, 136), (355, 137)]),
            (-21, "Long run 10 km", 910000080, 356, [(355, 134), (356, 135), (356, 136), (356, 137), (357, 137)])]
    splits = {}
    for off, name, aid, pace, kms in sims:
        splits[aid] = {"lapDTOs": laps_of([("ACTIVE", 2000, p_, h) for p_, h in kms])}
        p.add(off, name, "long", 11, "done", aid=aid, laps=splits[aid]["lapDTOs"])
    p.add(-3, "Easy run 8 km", "easy", 8, "done", aid=910000083, pace="5:50 /km", bpm=136, actual_km=8.0)
    p.add(1, "Rest or easy 5 km", "easy", 5, optional=True)
    p.add(2, "Easy run 8 km", "easy", 8)
    p.add(4, "Easy run 6 km", "easy", 6)
    p.add(6, "Strides 7 km", "easy", 7)
    p.add(7, "Long run 13 km", "long", 13)
    paces = [(350, 134), (349, 135), (348, 136), (348, 137), (347, 137), (348, 138), (348, 139), (347, 139), (348, 139), (348, 140), (347, 140), (348, 140)]
    laps = laps_of([("ACTIVE", 1000, a, b) for a, b in paces])
    p.add(0, "Long run 12 km", "long", 12, "done", aid=910000008, wid=880000800, laps=laps)
    details = details_answer(910000008, "Long run 12 km", "2026-10-03 08:05:00", laps, wx=weather(12, 10, 8, 75, 9, 14, "Overcast"),
                             planned_card="Long run 12 km", week_label="Week 2 of 19", verdict="Steady and inside its heart rate range.")
    acts = [activity_row(910000008, "Long run 12 km", "2026-10-03 08:05:00", 12.0, 348, 138),
            activity_row(910000083, "Easy run 8 km", "2026-09-30 07:30:00", 8.0, 350, 136)]
    ready = readiness("2026-10-03", 80, "HIGH", (57, 55, (48, 64), "BALANCED"), (7.5, 81), (47, 47), "MAINTAINING_1", "OPTIMAL", 700)
    return {"id": "base_long_steady", "intent": "Base phase: a steady 12 km long run inside its heart rate range, the longest of three so far, with little drift.",
            "today": today.isoformat(), "question": "How did my run on Sat 3 Oct (Long run 12 km) go against the plan?",
            "ask": {"where": "run", "context": {"activity_id": 910000008, "date": "2026-10-03"}},
            "tools": tools_block(p.answer(), acts, ready, details, wk, splits),
            "expect": {"parts": ["run", "planned", "actual", "goal", "phase", "next", "similar", "readiness"],
                       "contains": ["Spring Marathon", "target 3:15:00", "120 days to go", "Base phase", "week 2 of 19", "125-145 bpm",
                                    "Long run 13 km", "even pace"],
                       "absent": ["activity_id", "workout_id", "schedule_id", "http", "\"weeks\"", "\"splits\"", "\"inside\""],
                       "similar_count": 3, "max_chars": 4500,
                       "verdict_hint": "Solid and steady: volume is the point in base, progress against earlier long runs, nothing to fix, the next long run grows modestly."}}


def fast_first_rep() -> dict:
    today = date(2026, 11, 24)
    p = Plan(today, date(2027, 1, 10), 12, "RN", "Race Night 10k", "10k, 39:30, 10 January", "Race Night 10k", 10.0, "39:30")
    steps = [target_step("warmup", 2000, None, order=1),
             repeat(5, [target_step("interval", 1000, None, pace=(210, 220), order=1), target_step("recovery", None, 90, order=2)], 2),
             target_step("cooldown", 2000, None, order=3)]
    wk = workout(880000900, "Intervals 5 x 1 km · RN", steps, 9.5, 50)
    sims = [(-7, "Intervals 5 x 1 km", 910000092, [(205, 170), (212, 173), (214, 174), (215, 175), (216, 176)]),
            (-14, "Intervals 5 x 1 km", 910000091, [(206, 169), (213, 172), (215, 174), (216, 175), (218, 176)])]
    splits = {}
    for off, name, aid, reps in sims:
        splits[aid] = {"lapDTOs": laps_of(rep_laps(2, reps, 1000, 90, 2))}
        p.add(off, name, "intervals", 9.5, "done", aid=aid, laps=splits[aid]["lapDTOs"])
    p.add(-4, "Long run 15 km", "long", 15, "done", aid=910000093, pace="5:40 /km", bpm=147, actual_km=15.0)
    p.add(1, "Easy run 8 km", "easy", 8)
    p.add(3, "Tempo 3 x 2 km", "threshold", 10)
    p.add(5, "Long run 16 km", "long", 16)
    p.add(7, "Easy run 6 km", "easy", 6)
    p.add(9, "Intervals 6 x 1 km", "intervals", 10)
    laps = laps_of(rep_laps(2, [(204, 168), (213, 172), (217, 175), (219, 177), (221, 178)], 1000, 90, 2))
    p.add(0, "Intervals 5 x 1 km", "intervals", 9.5, "done", aid=910000009, wid=880000900, laps=laps)
    details = details_answer(910000009, "Intervals 5 x 1 km", "2026-11-24 18:10:00", laps, wx=weather(6, 4, 3, 76, 10, 16, "Cloudy"),
                             planned_card="Intervals 5 x 1 km", week_label="Week 6 of 12", verdict="First rep quicker than the target, the rest inside it.")
    acts = [activity_row(910000009, "Intervals 5 x 1 km", "2026-11-24 18:10:00", 9.5, 300, 158),
            activity_row(910000093, "Long run 15 km", "2026-11-20 08:00:00", 15.0, 340, 147)]
    ready = readiness("2026-11-24", 74, "HIGH", (55, 54, (46, 60), "BALANCED"), (7.3, 79), (48, 48), "PRODUCTIVE_2", "OPTIMAL", 900)
    return {"id": "fast_first_rep", "intent": "A pattern: the first of five 1 km reps well quicker than the range again, as in the last two sessions of this kind.",
            "today": today.isoformat(), "question": "How did my run on Tue 24 Nov (Intervals 5 x 1 km) go against the plan?",
            "ask": {"where": "run", "context": {"activity_id": 910000009, "date": "2026-11-24"}},
            "tools": tools_block(p.answer(), acts, ready, details, wk, splits),
            "expect": {"parts": ["run", "planned", "actual", "goal", "phase", "next", "similar", "readiness"],
                       "contains": ["Race Night 10k", "target 39:30", "Build phase", "The first rep was", "quicker than the last",
                                    "A quick first rep turned up in 2 of those 2", "3:30-3:40"],
                       "absent": ["activity_id", "workout_id", "schedule_id", "http", "\"weeks\"", "\"splits\"", "\"inside\""],
                       "similar_count": 2, "max_chars": 4500,
                       "verdict_hint": "The pattern across sessions is the interpretation. Cue: hold the first rep at the top of the range so the last reps hold, tied to 10k pacing."}}


def extra_run_thin() -> dict:
    today = date(2026, 11, 26)
    p = Plan(today, date(2027, 4, 25), 24, "MA", "Spring Marathon", "Marathon, no target yet, 25 April", "Spring Marathon", 42.2, None)
    p.add(-3, "Easy run 8 km", "easy", 8, "done", aid=910000102, pace="5:50 /km", bpm=137, actual_km=8.0)
    p.add(-5, "Long run 14 km", "long", 14, "done", aid=910000101, pace="5:55 /km", bpm=142, actual_km=14.0)
    p.add(-2, "Easy run 6 km", "easy", 6, "missed")
    p.add(0, "Easy run 8 km", "easy", 8)
    p.add(2, "Long run 15 km", "long", 15)
    p.add(4, "Easy run 6 km", "easy", 6)
    p.add(5, "Tempo 3 x 2 km", "threshold", 9)
    p.add(7, "Easy run 8 km", "easy", 8)
    p.add(9, "Long run 16 km", "long", 16)
    laps = laps_of([("ACTIVE", 1000, a, b) for a, b in ((340, 136), (336, 139), (335, 141), (335, 142), (334, 143), (334, 143), (333, 144))][:6]
                   + [("ACTIVE", 200, 330, 145)])
    details = details_answer(910000110, "Evening run", "2026-11-25 18:20:00", laps, wx=None)
    details.pop("card", None)
    acts = [activity_row(910000110, "Evening run", "2026-11-25 18:20:00", 6.2, 335, 141),
            activity_row(910000102, "Easy run 8 km", "2026-11-23 07:30:00", 8.0, 350, 137),
            {"activity_id": 910000111, "name": "Gym session", "type": "strength_training", "start_local": "2026-11-24 12:00:00",
             "duration": "45m 00s"}]
    return {"id": "extra_run_thin", "intent": "Thin context, free text: no ask, an unplanned 6.2 km run yesterday, no weather, no readiness, no similar sessions, a goal race with no target set.",
            "today": today.isoformat(), "question": "how was my run yesterday?", "ask": None,
            "tools": tools_block(p.answer(), acts, None, details, None, None),
            "expect": {"parts": ["run", "actual", "goal", "next"],
                       "missing_ok": ["planned", "conditions", "similar", "readiness"],
                       "contains": ["not on the plan", "no target time set", "Weather: not recorded.", "Readiness: not available.",
                                    "none matched"],
                       "absent": ["activity_id", "workout_id", "schedule_id", "http", "\"weeks\"", "\"splits\"", "\"inside\""],
                       "similar_count": 0, "max_chars": 4500,
                       "verdict_hint": "An extra run that counts toward the week; a forward cue; one brief uncertainty sentence last."}}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for make in (tempo_hit, easy_hit, intervals_missed, easy_too_fast, tempo_heat, long_humid_drift, race_week_shakeout,
                 base_long_steady, fast_first_rep, extra_run_thin):
        write(make())


if __name__ == "__main__":
    main()
