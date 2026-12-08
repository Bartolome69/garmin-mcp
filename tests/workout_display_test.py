"""Pace and step distance as a miles runner reads them (BAR-108).

Garmin stores a pace target as a speed in m/s. Showing that speed as a whole
second per km, then converting the clock to minutes per mile, drops a second:
10:30 /mi comes back as 10:29, and 11:15 as 11:14. The plan list rounds once,
in the unit on screen.

A cool-down of half a mile is 805 m. The old step wording left anything under
a kilometre in metres, so a miles runner read "805 m". It is 0.5 mi.

    python3 tests/workout_display_test.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import app as app_routes  # noqa: E402
from garmin_mcp import chat_pilot, formatting, native, training_plan, units, workouts  # noqa: E402
from garmin_mcp.share import miles_json  # noqa: E402
from garmin_mcp.domain import workout as rules  # noqa: E402
from garmin_mcp.domain.model import round_half_up  # noqa: E402

failures: list[str] = []
MILE = 1609.344


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


def speed(minutes: int, seconds: int, per: str = "mi") -> float:
    return (MILE if per == "mi" else 1000.0) / (minutes * 60 + seconds)


def distance_step(metres: float, kind: str = "interval", order: int = 1,
                  one: float | None = None, two: float | None = None) -> dict:
    step = {
        "type": "ExecutableStepDTO",
        "stepOrder": order,
        "stepType": {"stepTypeKey": kind},
        "endCondition": {"conditionTypeKey": "distance"},
        "endConditionValue": metres,
        "targetType": {"workoutTargetTypeKey": "pace.zone" if one else "no.target"},
    }
    if one is not None and two is not None:
        step["targetValueOne"] = one
        step["targetValueTwo"] = two
    return step


def main() -> int:
    fast, slow = speed(10, 30), speed(11, 15)  # 10:30 /mi and 11:15 /mi, as m/s
    token = units.use(True)
    try:
        window = training_plan._target({
            "targetType": {"workoutTargetTypeKey": "pace.zone"},
            "targetValueOne": slow, "targetValueTwo": fast,
        })
        check("10:30 and 11:15 /mi survive the trip through m/s", window == "10:30\u201311:15 /mi", str(window))
        swapped = training_plan._target({
            "targetType": {"workoutTargetTypeKey": "pace.zone"},
            "targetValueOne": fast, "targetValueTwo": slow,
        })
        check("the same window either way the two speeds are stored", swapped == window, str(swapped))
        check("a half-mile cool-down is 0.5 mi, from the exact metres",
              training_plan._amount(distance_step(MILE / 2)) == "0.5 mi")
        check("and from the 805 m Garmin's rounding of that half mile shows as metres",
              training_plan._amount(distance_step(805)) == "0.5 mi",
              training_plan._amount(distance_step(805)))
        check("a mile and 4.5 miles stay whole where they are",
              training_plan._amount(distance_step(MILE)) == "1 mi"
              and training_plan._amount(distance_step(4.5 * MILE)) == "4.5 mi")
        check("a quarter mile keeps two decimals, and 12 km stays the one-decimal 7.5 mi",
              training_plan._amount(distance_step(400)) == "0.25 mi"
              and training_plan._amount(distance_step(12000)) == "7.5 mi",
              f"{training_plan._amount(distance_step(400))} {training_plan._amount(distance_step(12000))}")
        check("the confirm sheet and the coach's sentence say 0.5 mi too",
              rules.amount_words({"distance_meters": MILE / 2}) == "0.5 mi"
              and chat_pilot._step_text({"type": "cooldown", "distance_meters": MILE / 2}) == "cool-down 0.5 mi")
        check("a swim length stays in metres",
              chat_pilot._step_text({"type": "interval", "distance_meters": 100}, swim=True) == "run 100 m"
              and training_plan._amount(distance_step(100), swim=True) == "100 m")
        back = (round_half_up((630 / units.KM_PER_MI) * units.KM_PER_MI),
                round_half_up((675 / units.KM_PER_MI) * units.KM_PER_MI))
        check("the app's second conversion of those seconds lands on the same clocks", back == (630, 675), str(back))
    finally:
        units.reset(token)

    check("per km, 4:00-4:10 is still 4:00-4:10, rounded once",
          training_plan._target({
              "targetType": {"workoutTargetTypeKey": "pace.zone"},
              "targetValueOne": 1000 / 250, "targetValueTwo": 1000 / 240,
          }) == "4:00\u20134:10/km")
    check("a fraction of a second rounds to the nearest second, not down",
          formatting.pace_clock(245.4) == "4:05" and formatting.pace_clock(245.6) == "4:06",
          f"{formatting.pace_clock(245.4)} {formatting.pace_clock(245.6)}")
    check("under a kilometre a km runner still reads metres",
          training_plan._amount(distance_step(804.672)) == "805 m"
          and training_plan._amount(distance_step(800)) == "800 m"
          and rules.amount_words({"distance_meters": 800}) == "800 m")

    workout = {
        "sportType": {"sportTypeKey": "running"},
        "workoutSegments": [{"workoutSteps": [
            distance_step(MILE, "warmup", 1),
            distance_step(4.5 * MILE, "interval", 2, slow, fast),
            distance_step(MILE / 2, "cooldown", 3),
        ]}],
    }
    token = units.use(True)
    try:
        steps = training_plan.workout_steps(workout) or []
        shown = [(s.get("label"), s.get("amount"), s.get("target")) for s in steps]
        check("the plan list: 1 mi, 4.5 mi at 10:30-11:15 /mi, cool-down 0.5 mi",
              shown == [("Warm up", "1 mi", None), ("Run", "4.5 mi", "10:30\u201311:15 /mi"), ("Cool down", "0.5 mi", None)],
              str(shown))
        rows = miles_json({"steps": app_routes._step_rows(steps, "easy")})["steps"]
        page = [(r.get("label"), r.get("right"), r.get("target")) for r in rows]
        check("the workout page shows the same words, cool-down included",
              page == [("Warm up", "1 mi", None), ("Run", "4.5 mi", "10:30\u201311:15 /mi"), ("Cool down", "0.5 mi", None)],
              str(page))
    finally:
        units.reset(token)

    _, (one, two), _ = workouts._pace_target(["4:00", "4:10"])
    check("Garmin still receives the slower speed first",
          one < two and abs(one - 1000 / 250) < 1e-9 and abs(two - 1000 / 240) < 1e-9,
          f"{one} {two}")

    mile = native._pace_range("10:30\u201311:15 /mi")
    km = native._pace_range("4:00\u20134:10/km")
    check("a mile window reads back as seconds per km that round to the same clocks",
          mile is not None and formatting.pace_clock(mile[0] * units.KM_PER_MI) == "10:30"
          and formatting.pace_clock(mile[1] * units.KM_PER_MI) == "11:15", str(mile))
    check("a km window still reads as its seconds", km == (240, 250), str(km))

    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
