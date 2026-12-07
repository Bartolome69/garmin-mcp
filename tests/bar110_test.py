"""A gym hour saved as a run, and the miles the Coach then counted (BAR-110).

A 60-minute strength session was created as a run, so the week counted it at an
easy running pace. Hill repeats that end on the lap button added nothing, and
the Coach compared that short total with the next week as if both were complete.

    python tests/bar110_test.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["GARMIN_MCP_DB"] = tempfile.mktemp(suffix=".sqlite3")
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")
os.environ["GARMIN_MCP_TOOLS_V2"] = "all"
os.environ["GARMIN_MCP_BASE_URL"] = "https://daash.test"
from cryptography.fernet import Fernet  # noqa: E402

os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

from garmin_mcp import chat_pilot, official, plan, plan_checks, server, session as session_mod, training_plan  # noqa: E402
from garmin_mcp.workouts import build_timed_steps  # noqa: E402
from tests.fake_garmin import FakeGarmin  # noqa: E402

FAILURES: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  ({str(detail)[:400]})" if not ok and detail else ""))
    if not ok:
        FAILURES.append(name)


def fresh() -> FakeGarmin:
    client = FakeGarmin()
    session_mod.build_client = lambda **_: client
    session_mod.session.reset()
    for name in ("_MEMORY", "_memory"):
        cache = getattr(server, name, None)
        if hasattr(cache, "clear"):
            cache.clear()
    return client


def step(kind: str, cond: str, value: float | None = None) -> dict:
    made = {
        "type": "ExecutableStepDTO",
        "stepType": {"stepTypeKey": kind},
        "endCondition": {"conditionTypeKey": cond},
    }
    if value is not None:
        made["endConditionValue"] = value
    return made


def repeat(times: int, steps: list[dict]) -> dict:
    return {"type": "RepeatGroupDTO", "numberOfIterations": times, "workoutSteps": steps}


def workout(sport: str, steps: list[dict], **extra) -> dict:
    return {"sportType": {"sportTypeKey": sport}, "workoutSegments": [{"workoutSteps": steps}], **extra}


HOUR = [{"type": "interval", "duration_seconds": 3600}]
STRUCTURED = [
    {"type": "warmup", "duration_seconds": 300},
    {"type": "interval", "duration_seconds": 3000},
    {"type": "cooldown", "duration_seconds": 300},
]


def test_create_workout() -> None:
    doc = server.create_workout.__doc__ or ""
    official_text = server.OFFICIAL_DESCRIPTIONS["create_workout"]
    check("the create_workout description names strength, Pilates and yoga, and that it is not a run",
          all(w in doc for w in ("strength", "pilates", "yoga", "not a run", "duration_seconds"))
          and "only the work reps carry a target" in doc, doc[200:500])
    check("the official description does the same without naming another tool",
          all(w in official_text for w in ("strength", "pilates", "yoga", "not a run", "duration_seconds"))
          and "create_strength_workout" not in official_text and "create_plan" not in official_text)
    check("the in-app Coach is told a gym session is not a run, and not to compare an incomplete week",
          "not a run" in chat_pilot.WORKOUT_NOTE and "strength" in chat_pilot.WORKOUT_NOTE
          and '"open": true' in chat_pilot.WORKOUT_NOTE
          and "not a run" in chat_pilot.PROMPT and "lap button" in chat_pilot.PROMPT
          and "miles" in chat_pilot.PROMPT)
    check("both instruction sets say a single gym session is create_workout, saved as that sport",
          all("create_workout with that sport" in text and "rather than a run" in text
              for text in (server._INSTRUCTIONS, server._OFFICIAL_INSTRUCTIONS)))

    for sport, key, steps in (
        ("strength", "strength_training", STRUCTURED),
        ("gym", "strength_training", HOUR),
        ("weights", "strength_training", HOUR),
        ("pilates", "pilates", HOUR),
        ("yoga", "yoga", HOUR),
        ("hiit", "hiit", HOUR),
        ("cardio", "cardio_training", HOUR),
        ("mobility", "mobility", HOUR),
        ("stretching", "mobility", HOUR),
    ):
        client = fresh()
        made = asyncio.run(server.create_workout(f"Total-Body {sport} (60 min)", steps, sport))
        uploaded = next(iter(client.uploaded.values()))
        got = (uploaded.get("sportType") or {}).get("sportTypeKey")
        check(f"create_workout sport {sport!r} is saved as {key}, not a run",
              "error" not in made and got == key and made.get("sport") == key and got != "running"
              and plan.planned_distance_m(uploaded) == 0,
              made.get("error") or (got, made.get("sport"), plan.planned_distance_m(uploaded)))

    client = fresh()
    paced = asyncio.run(server.create_workout(
        "Gym", [{"type": "interval", "duration_seconds": 3600, "pace": "5:00", "power": 200}], "strength"))
    uploaded = next(iter(client.uploaded.values()))
    target = ((uploaded["workoutSegments"][0]["workoutSteps"][0].get("targetType") or {})
              .get("workoutTargetTypeKey"))
    check("a pace or a power copied from a run is not stored on a strength session",
          "error" not in paced and target == "no.target", paced.get("error") or target)

    client = fresh()
    heart = asyncio.run(server.create_workout(
        "Gym", [{"type": "interval", "duration_seconds": 3600, "hr": [120, 145]}], "gym"))
    uploaded = next(iter(client.uploaded.values()))
    target = ((uploaded["workoutSegments"][0]["workoutSteps"][0].get("targetType") or {})
              .get("workoutTargetTypeKey"))
    check("a heart-rate target on a gym session is kept",
          "error" not in heart and target == "heart.rate.zone", heart.get("error") or target)

    for steps in (
        [{"type": "interval", "distance_meters": 5000}],
        [{"type": "interval", "distance_km": 5}],
        [{"type": "repeat", "times": 4, "steps": [{"type": "interval", "meters": 200}]}],
    ):
        fresh()
        refused = asyncio.run(server.create_workout("Gym", steps, "strength"))
        text = str(refused.get("error"))
        check("a distance on a strength session is refused as timed, not a run",
              "timed" in text and "not a run" in text and "duration_seconds" in text, text)

    client = fresh()
    named = asyncio.run(server.create_workout(
        "Strength-building long run", [{"type": "interval", "distance_meters": 10000}]))
    uploaded = next(iter(client.uploaded.values()))
    got = (uploaded.get("sportType") or {}).get("sportTypeKey")
    check("a run whose name says strength stays a run when no sport is set",
          "error" not in named and got == "running", named.get("error") or got)

    client = fresh()
    running = asyncio.run(server.create_workout(
        "Easy 5k", [{"type": "interval", "distance_meters": 5000}], "running"))
    uploaded = next(iter(client.uploaded.values()))
    check("a running workout is still a run",
          "error" not in running and (uploaded.get("sportType") or {}).get("sportTypeKey") == "running",
          running.get("error"))

    client = fresh()
    made = asyncio.run(server.create_workout("Gym", HOUR, "strength"))
    wid = made["workout_id"]
    changed = asyncio.run(server.update_workout(wid, steps=[
        {"type": "warmup", "duration_seconds": 600},
        {"type": "interval", "duration_seconds": 2400},
        {"type": "cooldown", "duration_seconds": 600},
    ]))
    uploaded = client.uploaded[wid]
    check("updating a strength session keeps it strength",
          "error" not in changed and (uploaded.get("sportType") or {}).get("sportTypeKey") == "strength_training",
          changed.get("error") or uploaded.get("sportType"))

    client = fresh()
    made = asyncio.run(server.create_workout("Easy hour", HOUR, "running"))
    wid = made["workout_id"]
    changed = asyncio.run(server.update_workout(wid, steps=HOUR, sport="gym"))
    uploaded = client.uploaded[wid]
    check("updating a run to gym saves it as strength",
          "error" not in changed and (uploaded.get("sportType") or {}).get("sportTypeKey") == "strength_training"
          and changed.get("sport") == "strength_training",
          changed.get("error") or (changed.get("sport"), uploaded.get("sportType")))

    built, _, _ = build_timed_steps("Total-Body Strength", "gym", HOUR)
    body = official.training_workout(built)
    check("the official Training API receives a strength session as STRENGTH_TRAINING",
          body.get("sport") == "STRENGTH_TRAINING", body.get("sport"))
    for sport, api in (("pilates", "PILATES"), ("yoga", "YOGA"), ("hiit", "HIIT"), ("cardio", "CARDIO_TRAINING")):
        model, _, _ = build_timed_steps(sport, sport, HOUR)
        got = official.training_workout(model).get("sport")
        check(f"the official API receives {sport} as {api}", got == api, got)
    try:
        model, _, _ = build_timed_steps("Mobility", "mobility", HOUR)
        official.training_workout(model)
        check("mobility is not sent to the official API as a run", False, "no error")
    except official.OfficialError as exc:
        check("mobility on the official API says it is not saved as a run",
              "not saved as a run" in str(exc), str(exc))


def test_planned_distance() -> None:
    gym = workout("strength_training", [step("interval", "time", 3600)])
    check("an hour of strength is 0 m, not an hour at 3.2 m/s",
          plan.planned_distance_m(gym) == 0 and training_plan.planned_metres(gym) == 0
          and training_plan.planned_metres({**gym, "estimatedDistanceInMeters": 11520}) == 0,
          (plan.planned_distance_m(gym), training_plan.planned_metres(gym)))
    for sport in ("pilates", "yoga", "cardio_training", "hiit", "mobility", "lap_swimming"):
        made = workout(sport, [step("interval", "time", 3600)])
        check(f"a timed {sport} session adds no planned distance",
              plan.planned_distance_m(made) == 0 and training_plan.planned_metres(made) == 0)
    swim = workout("lap_swimming", [step("interval", "distance", 2000)])
    check("a swim's own distance stays for matching, and the unfiltered running total leaves it out",
          plan.planned_distance_m(swim) == 0 and training_plan.planned_metres(swim) == 2000)
    timed_walk = workout("walking", [step("interval", "time", 3600)])
    check("a timed walk is not given a running pace",
          plan.planned_distance_m(timed_walk) == 0 and training_plan.planned_metres(timed_walk) == 0)
    easy = workout("running", [step("interval", "time", 3600)])
    blank = {"workoutSegments": [{"workoutSteps": [step("interval", "time", 3600)]}]}
    check("a running hour, and a workout with no sport, is still an hour at 3.2 m/s",
          plan.planned_distance_m(easy) == 3600 * plan.DEFAULT_MPS
          and plan.planned_distance_m(blank) == 3600 * plan.DEFAULT_MPS)
    ride = workout("cycling", [step("interval", "time", 3600)])
    check("a ride's timed steps stay at riding speed, and add nothing when no speed is given",
          training_plan.planned_metres(ride) == 3600 * training_plan.RIDE_MPS
          and plan.planned_distance_m(ride) == 0)

    hills = workout("running", [
        step("warmup", "distance", 2000),
        repeat(6, [step("interval", "lap.button"), step("recovery", "lap.button")]),
        step("cooldown", "distance", 1000),
    ])
    reps = workout("running", [
        step("warmup", "distance", 1000),
        repeat(6, [step("interval", "distance", 200), step("recovery", "lap.button")]),
        step("cooldown", "distance", 1000),
    ])
    check("lap-button hills keep the measured warm-up and cool-down, and the week is incomplete",
          plan.planned_distance_m(hills) == 3000 and plan.distance_incomplete(hills) is True)
    check("lap-button recoveries between measured reps do not make the distance incomplete",
          plan.planned_distance_m(reps) == 3200 and plan.distance_incomplete(reps) is False)
    check("a strength session that ends on the lap button is not an incomplete run",
          plan.distance_incomplete(workout("strength_training", [step("interval", "lap.button")])) is False)


def test_week_comparison() -> None:
    today = date(2026, 12, 7)  # a Monday
    hills = workout("running", [
        step("warmup", "distance", 2000),
        repeat(6, [step("interval", "lap.button"), step("recovery", "lap.button")]),
        step("cooldown", "distance", 1000),
    ])
    details = {
        1: workout("running", [step("interval", "distance", 10000)]),
        2: hills,
        3: workout("running", [step("interval", "distance", 16000)]),
        4: workout("running", [step("interval", "distance", 14000)]),
        5: workout("strength_training", [step("interval", "time", 3600)], estimatedDistanceInMeters=11520),
    }
    items = [
        {"date": "2026-12-07", "id": 1, "workoutId": 1, "title": "Easy 10k", "sportTypeKey": "running"},
        {"date": "2026-12-09", "id": 2, "workoutId": 2, "title": "Hill repeats", "sportTypeKey": "running"},
        {"date": "2026-12-14", "id": 3, "workoutId": 3, "title": "Easy 16k", "sportTypeKey": "running"},
        {"date": "2026-12-16", "id": 4, "workoutId": 4, "title": "Long 14k", "sportTypeKey": "running"},
        {"date": "2026-12-18", "id": 5, "workoutId": 5, "title": "Total-Body Strength", "sportTypeKey": "strength_training"},
    ]
    metres = {wid: training_plan.planned_metres(detail) for wid, detail in details.items()}
    open_ids = {wid for wid, detail in details.items() if plan.distance_incomplete(detail)}
    result = training_plan.summarise(
        "LDN", items, [], today, planned_metres=metres, weekly_km=True, open_workouts=open_ids)
    this = next(w for w in result["weeks"] if w["starts"] == "2026-12-07")
    nxt = next(w for w in result["weeks"] if w["starts"] == "2026-12-14")
    check("this week keeps the known 13 km and says the hills are missing",
          this.get("planned_km") == 13.0 and this.get("distance_incomplete") is True
          and any(s.get("distance_incomplete") for s in this["sessions"] if "Hill" in s.get("name", "")),
          this)
    check("next week is 30 km, with the gym hour adding nothing",
          nxt.get("planned_km") == 30.0 and not nxt.get("distance_incomplete")
          and metres[5] == 0, (nxt.get("planned_km"), metres[5]))
    check("the plan checks do not treat the incomplete week as a firm mileage",
          plan_checks._week_km(this) is None and plan_checks._week_km(nxt) == 30.0)
    lines = "\n".join(chat_pilot._plan_lines(result, today))
    check("the Coach's context marks this week incomplete and does not offer it as a mileage jump",
          "at least 13 km planned, incomplete" in lines and "must not be compared" in lines
          and "30 km planned" in lines and "13 km planned," not in lines.replace(
              "at least 13 km planned, incomplete", ""), lines)

    weeks = [
        {"week": 1, "starts": "2026-12-07", "planned_km": 40, "sessions": [{"kind": "run", "planned_km": 40}]},
        {"week": 2, "starts": "2026-12-14", "planned_km": 20, "distance_incomplete": True,
         "sessions": [{"kind": "run", "planned_km": 20, "distance_incomplete": True}]},
        {"week": 3, "starts": "2026-12-21", "planned_km": 40, "sessions": [{"kind": "run", "planned_km": 40}]},
    ]
    training_plan.card_extras({"weeks": weeks})
    check("a short week that is only short because a run is open is not called a cutback",
          not weeks[1].get("cutback"), weeks[1])
    real = [
        {"week": 1, "starts": "2026-12-07", "planned_km": 40, "sessions": []},
        {"week": 2, "starts": "2026-12-14", "planned_km": 30, "sessions": []},
        {"week": 3, "starts": "2026-12-21", "planned_km": 40, "sessions": []},
    ]
    training_plan.card_extras({"weeks": real})
    check("a real cutback is still marked", real[1].get("cutback") is True, real[1])


if __name__ == "__main__":
    saved = session_mod.build_client
    try:
        for test in (test_create_workout, test_planned_distance, test_week_comparison):
            try:
                test()
            except Exception as exc:  # noqa: BLE001
                import traceback

                traceback.print_exc()
                check(f"{test.__name__} ran", False, exc)
    finally:
        session_mod.build_client = saved
    print("all checks passed" if not FAILURES else f"FAILED {len(FAILURES)}")
    sys.exit(1 if FAILURES else 0)
