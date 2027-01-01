"""Units: km to miles in sentences (server and app alike), and figures whose source sends another unit.

    python tests/units_test.py        (the app's half needs node)
"""

import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import conditions, cycling, official_fit, share, strength, workouts  # noqa: E402
from garmin_mcp.coach_review import _Block  # noqa: E402
from garmin_mcp.providers import intervals  # noqa: E402

FAILED = []


def check(what, ok, got=""):
    print(("ok    " if ok else "FAIL  ") + what + ("" if ok else f"  -> {got}"))
    if not ok:
        FAILED.append(what)


# As written in km, and in miles. The same from the server's miles_text and the app's milesText.
SENTENCES = {
    "6.9 km easy": "4.3 mi easy",
    "10 km": "6.2 mi",
    "about 12 kilometres": "about 7.5 miles",
    "1,450 km on them": "901 mi on them",
    "6\u00a0km": "3.7\u00a0mi",
    "30 km/week": "18.6 mi/week",
    "20 to 32 km/week": "12.4 to 19.9 mi/week",
    "20\u201332 km a week": "12.4\u201319.9 mi a week",
    "49 of 66 km": "30.4 of 41 mi",
    "on course for 69 of 70 km": "on course for 42.9 of 43.5 mi",
    "20 or 22 km": "12.4 or 13.7 mi",
    "between 5 and 10 km": "between 3.1 and 6.2 mi",
    "long runs of 14, 16 and 18 km": "long runs of 8.7, 9.9 and 11.2 mi",
    "In week 3, 10 km is easy": "In week 3, 6.2 mi is easy",
    "week 3 and 5 km": "week 3 and 3.1 mi",
    "7:08 /km at 113 bpm": "11:29 /mi at 113 bpm",
    "4:05/km": "6:34 /mi",
    "4:05\u20134:15 /km": "6:34\u20136:50 /mi",
    "4:05 to 4:15 /km": "6:34 to 6:50 /mi",
    "between 4:05 and 4:15 per km": "between 6:34 and 6:50 per mile",
    "24 s/km slower": "39 s/mi slower",
    "-7s/km": "-11s/mi",
    "5 to 10 s/km": "8 to 16 s/mi",
    "10 seconds per km": "16 seconds per mile",
    "reps 2 and 4 quicker than the range, by 3 and 5 s/km": "reps 2 and 4 quicker than the range, by 5 and 8 s/mi",
    # Left alone: a speed, a code, and running economy, whose km is part of the measure.
    "32 km/h": "32 km/h",
    "3 x 1 kmph": "3 x 1 kmph",
    "running economy 205 ml/kg/km": "running economy 205 ml/kg/km",
    "205 ml per kg per km": "205 ml per kg per km",
}


def sentences():
    print("\nkm in a sentence, in miles")
    for km, miles in SENTENCES.items():
        check(f"server: {km!r}", share.miles_text(km) == miles, repr(share.miles_text(km)))
    script = ("import {milesText} from " + json.dumps((ROOT / "garmin_mcp/app/progress-core.js").as_uri())
              + "; console.log(JSON.stringify(JSON.parse(process.argv[1]).map(milesText)))")
    out = subprocess.run(["node", "--input-type=module", "-e", script, json.dumps(list(SENTENCES))],
                         capture_output=True, text=True, cwd=ROOT)
    if out.returncode:
        return check("the app's milesText runs", False, out.stderr[-400:])
    for (km, miles), said in zip(SENTENCES.items(), json.loads(out.stdout)):
        check(f"app: {km!r}", said == miles, repr(said))


def paces():
    print("\na workout given in miles")
    both = workouts._pace_target(["8:00/mi", "8:15/mi"])
    check("a unit said once goes for both ends of the range",
          workouts._pace_target(["8:00", "8:15/mi"]) == both == workouts._pace_target(["8:00 per mile", "8:15"])
          == workouts._pace_target([480, "8:15/mi"]), workouts._pace_target(["8:00", "8:15/mi"]))
    check("no unit is still per km", workouts._pace_target(["4:00", "4:10"]) == workouts._pace_target(["4:00/km", "4:10/km"]))
    mixed = workouts._pace_target(["4:58/km", "8:15/mi"])
    check("each end keeps the unit it names", abs(1000 / mixed[1][1] - 298) < 1, mixed)
    step = workouts.common_step_keys({"type": "interval", "miles": 2, "pace_per_mile": ["8:00", "8:15"]})
    check("pace_per_mile and miles are read",
          abs(step["distance_meters"] - 3218.688) < 0.01 and workouts._pace_target(step["pace"]) == both
          and "miles" not in step and "pace_per_mile" not in step, step)
    number = workouts.common_step_keys({"type": "interval", "km": 1, "pace_per_mile": 480})
    check("and as seconds", abs(workouts.parse_pace(number["pace"]) - 298.26) < 0.01 and number["distance_meters"] == 1000, number)


def sources():
    print("\nfigures whose source sends another unit")
    raw = {"temp": 75, "apparentTemp": 77, "dewPoint": 63, "windSpeed": 13, "windGust": 20}
    metric, us = conditions.shape_weather(raw, "metric"), conditions.shape_weather(raw, "statute_us")
    check("wind is knots from Garmin whatever the account's units",
          metric["wind_kmh"] == us["wind_kmh"] == 24 and metric["gusts_kmh"] == 37 and us["wind_mph"] == 15
          and "wind_mph" not in metric, (metric, us))

    check("a wind of 7 is the 13 km/h Garmin Connect shows",
          conditions.shape_weather({"temp": 43, "windSpeed": 7}, "metric")["wind_kmh"] == 13)

    def line(weather):
        block = object.__new__(_Block)
        block.details, block.parts, block.brief = {"weather": weather}, {}, False
        return block.conditions_line()

    check("Coach gives the weather in the runner's units",
          "23.9 C, feels 25 C, dew point 17.2 C" in line(metric) and "wind 24 km/h" in line(metric)
          and "75 F, feels 77 F, dew point 63 F" in line(us) and "wind 15 mph" in line(us), (line(metric), line(us)))

    lap = {"distance": 1000, "moving_time": 250, "average_speed": 4.0, "average_cadence": 90.5}
    check("Intervals.icu's one-leg cadence is steps a minute on a run, and rpm on a ride",
          intervals.summarise_lap(lap, 1)["avg_cadence_spm"] == 181
          and intervals.summarise_lap(lap, 1, ride=True)["avg_cadence_rpm"] == 90)

    key, scale = official_fit._FIELDS["total_work"]
    work = cycling.power({key: 1_490_000 * scale}, ride=True)
    check("a ride's work from its file is joules, shown in kJ", work.get("work_kj") == 1490, work)

    check("a weight lifted in pounds keeps its kilos", strength._kg(11340) == 11.34 and strength._kg(21250) == 21.25
          and strength._kg(20000) == 20)


sentences()
paces()
sources()
print(f"\n{len(FAILED)} failed" if FAILED else "\nall passed")
sys.exit(1 if FAILED else 0)
