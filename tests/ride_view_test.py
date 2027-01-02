"""What a ride's screen draws for each kind of ride (Jan 1), on made-up rides in the shapes Garmin sends.

Run: python tests/ride_view_test.py
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests import ride_screens as made  # noqa: E402
from garmin_mcp import ride_view  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({str(detail)[:400]})"))
    if not ok:
        failures.append(name)


shown = made.screens()
check("the apps' copy of these screens is up to date (python tests/ride_screens.py)",
      json.loads(made.FIXTURE.read_text(encoding="utf8")) == shown)

power, beats, sets, road = (shown[k] for k in ("indoor_power", "indoor_hr", "intervals", "outdoor"))
c = power["chart"]
check("indoors with power: power and heart rate over the whole ride, and no laps",
      c["mode"] == "time" and len(c["power"]) == len(c["hr"]) == 120 and c["end"] == "48:00" and "splits" not in power, c)
check("everything on it stands between the floor and the top",
      all(0 <= h <= 1 for k in ("power", "hr") for h in c[k] if h is not None) and max(c["power"]) <= 0.67 and min(c["hr"]) >= 0.5)
check("the highest heart rate is the recording's own", c["hr_peak"]["label"] == f"{made.RIDES['indoor_power']['activity']['summaryDTO']['maxHR']} bpm")
check("the watts in its words are the ride's average", " 142 W on average" in c["words"] and {"v": "142", "l": "W avg"} in power["stats"], c["words"])
z = power["zones"]
check("its power zones, named, up to the highest one reached", [r["name"] for r in z["rows"]] == list(ride_view.POWER_NAMES[:len(z["rows"])])
      and z["rows"][-1]["time"] != "0:00" and z["rows"][1]["range"] == "138\u2013187 W", z)
check("and the time without pedalling that Garmin counts as zone 1", z["note"] == "Zone 1 includes 6:00 without pedalling.", z.get("note"))

check("indoors without power: heart rate alone, and heart rate zones", beats["chart"]["unit"] == "bpm" and "power" not in beats["chart"]
      and beats["zones"]["title"] == "Time in heart rate zones" and "note" not in beats["zones"] and "splits" not in beats)
check("intervals: a bar for each lap, as wide as it was long, in watts", sets["chart"]["mode"] == "laps"
      and [p["k"] for p in sets["chart"]["parts"]].count("work") == 5 and abs(sum(p["w"] for p in sets["chart"]["parts"]) - 1) < 0.001)
check("and its laps in watts, never speed", sets["split_cols"] == ["LAP", "POWER", "HR"] and sets["splits"][1]["km"] == "Interval 1 \u00b7 4:00"
      and all(r["pace"].endswith(" W") for r in sets["splits"]), sets["splits"][:2])
check("outdoors: speed every 5 km, and no zones", road["chart"]["mode"] == "km" and road["chart_title"] == "Speed every 5 km"
      and [r["km"] for r in road["splits"]][:2] == ["5", "10"] and len(road["splits"]) == 9 and "zones" not in road, road["splits"])
blocks = ride_view.view("road_biking", [], None, made.RIDES["outdoor"]["recording"])["blocks"]
check("the blocks add up to the ride", abs(sum(b["distance_km"] for b in blocks) - 41.4) < 0.1, blocks)

miles = made.screen(made.RIDES["outdoor"], miles=True)
check("in miles: every 5 miles, in mph", miles["chart_title"] == "Speed every 5 miles" and miles["split_cols"][0] == "MI"
      and all(r["pace"].endswith("mph") for r in miles["splits"]) and miles["splits"][0]["km"] == "5", miles["splits"][:2])
check("a short ride is km by km, a long one every 10", [ride_view.block_size(x) for x in (8, 12, 60, 61)] == [1, 5, 5, 10])


def changed(name: str, **parts) -> dict:
    return made.screen({**copy.deepcopy(made.RIDES[name]), **parts})


check("no recording indoors: its zones, and no chart", "chart" not in changed("indoor_power", recording=None) or not changed("indoor_power", recording=None)["chart"])
none = changed("indoor_power", power_zones=None, hr_zones=None)
check("no zones from Garmin: the chart alone", none["chart"]["mode"] == "time" and not none.get("zones"))
gone = changed("indoor_power", power_zones=[], )
check("no power zones set: the heart rate ones", gone["zones"]["title"] == "Time in heart rate zones")
check("a structured ride without a power meter is drawn by its heart rate", changed(
    "indoor_hr", laps=made.laps_of([(m, None, s) for m, _, s in made.INTERVALS], made.KINDS))["chart"]["mode"] == "time")
lapped = changed("outdoor", recording=None)
check("outdoors with no recording: its laps' speed, as before", lapped["chart"]["unit"] == "kmh" and len(lapped["chart"]["parts"]) == 5, lapped.get("chart"))

COLS = {"sumDuration": [float(t) for t in range(0, 1210, 10)]}
COLS["directPower"] = [None if 400 <= t < 800 else 200.0 for t in COLS["sumDuration"]]
gap = ride_view.over_time(COLS)
check("a stretch with no reading is a gap, not zero", gap["power"][60] is None and gap["power"][10] and "hr" not in gap
      and gap["words"] == "Power over 20:00, 200 W on average.", gap["power"][55:65])
check("a power meter that read nothing but zero is no power meter", ride_view.over_time({**COLS, "directPower": [0.0] * 121}) is None)
check("five minutes is the shortest ride drawn", ride_view.over_time({k: v[:25] for k, v in COLS.items()}) is None)
check("nothing at all is an empty view", ride_view.view("indoor_cycling", [], None, None) == {} and ride_view.view("cycling", [], None, None) == {})


def broken(_client, _id):
    raise RuntimeError("Garmin is down")


kept = made.Client.get_activity_power_in_timezones
made.Client.get_activity_power_in_timezones = broken
try:
    still = made.screen(made.RIDES["indoor_power"])
finally:
    made.Client.get_activity_power_in_timezones = kept
check("zones that can't be read leave the rest of the ride", still["chart"]["mode"] == "time" and still["zones"]["title"] == "Time in heart rate zones")

print(f"\n{len(failures)} failed" if failures else "\nall checks passed")
sys.exit(1 if failures else 0)
