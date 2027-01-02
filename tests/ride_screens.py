"""Made-up rides, in the shapes Garmin sends, and the screens the server's own code makes of them.

Run: python tests/ride_screens.py   (writes tests/fixtures/ride_screens.json, which tests/app_ride_test.js and the phone
app's ride tests draw; ride_view_test.py fails when it is out of date)
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("GARMIN_MCP_DATA", tempfile.mkdtemp())
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))

from garmin_mcp import app as app_mod  # noqa: E402
from garmin_mcp import server as server_mod  # noqa: E402
from garmin_mcp import units  # noqa: E402

FIXTURE = ROOT / "fixtures" / "ride_screens.json"
ZONE_LOWS = [0, 138, 188, 225, 263, 300, 375]
HR_LOWS = [95, 114, 133, 152, 171]


def recording(rows: list[tuple], keys: tuple[str, ...] = ("sumDuration", "sumDistance", "directPower", "directHeartRate")) -> dict:
    units_of = {"sumDuration": "second", "sumDistance": "meter", "directPower": "watt", "directHeartRate": "bpm"}
    return {"metricDescriptors": [{"key": k, "metricsIndex": i, "unit": {"key": units_of[k]}} for i, k in enumerate(keys)],
            "activityDetailMetrics": [{"metrics": list(r)} for r in rows]}


def ridden(blocks: list[tuple[float, float | None, float]], kmh: float = 28.0, every: int = 5) -> list[tuple]:
    """(seconds, metres, watts, bpm) every few seconds of blocks of (minutes, watts, km/h)."""
    rows, t, d, hr = [(0.0, 0.0, blocks[0][1], 88.0)], 0.0, 0.0, 88.0
    for minutes, watts, speed in blocks:
        for _ in range(int(minutes * 60 / every)):
            t, d = t + every, d + speed / 3.6 * every
            hr += ((92 + 0.3 * (watts if watts is not None else 150)) - hr) * every / 90
            shake = 6 * math.sin(t / 17) if watts else 0
            rows.append((t, round(d, 1), None if watts is None else round(watts + shake), round(hr + 1.5 * math.sin(t / 41))))
    return rows


def laps_of(blocks: list[tuple[float, float | None, float]], kinds: list[str] | None = None) -> dict:
    out = []
    for i, (minutes, watts, speed) in enumerate(blocks):
        out.append({"lapIndex": i + 1, "duration": minutes * 60.0, "distance": speed / 3.6 * minutes * 60, "averageHR": 110 + (watts or 0) // 8,
                    "avgPower": watts, **({"intensityType": kinds[i]} if kinds else {})})
    return {"lapDTOs": out}


def in_zones(rows: list[tuple], at: int, lows: list[int]) -> list[dict]:
    secs = [0.0] * len(lows)
    for a, b in zip(rows, rows[1:]):
        v = b[at] or 0
        z = max((i for i, low in enumerate(lows) if v >= low), default=None)
        if z is not None:
            secs[z] += b[0] - a[0]
    return [{"zoneNumber": i + 1, "secsInZone": s, "zoneLowBoundary": low} for i, (s, low) in enumerate(zip(secs, lows))]


STEADY = [(5, 110, 24), (10, 165, 29), (8, 190, 31), (4, 235, 34), (6, 0, 0), (9, 160, 29), (6, 120, 25)]
INTERVALS = [(10, 130, 27), *[x for _ in range(5) for x in ((4, 245, 33), (3, 120, 25))], (8, 110, 24)]
KINDS = ["WARMUP", *["INTERVAL", "RECOVERY"] * 5, "COOLDOWN"]
OUTSIDE = [(25, None, 27.5), (20, None, 31), (12, None, 22), (18, None, 33), (11, None, 29)]


def ride(name: str, key: str, blocks: list, kinds: list[str] | None = None, power: bool = True, **more) -> dict:
    """{activity, laps, recording, power_zones, hr_zones} for one ride."""
    rows = ridden(blocks)
    whole, metres = rows[-1][0], rows[-1][1]
    watts = [r[2] for r in rows if r[2] is not None] if power else []
    beats = [r[3] for r in rows]
    summary = {"startTimeLocal": "2026-11-24T18:30:00.0", "distance": metres, "duration": whole, "movingDuration": whole,
               "averageSpeed": metres / whole, "averageHR": round(sum(beats) / len(beats)), "maxHR": max(beats), **more}
    if watts:
        summary |= {"avgPower": round(sum(watts) / len(watts)), "normPower": round((sum(w ** 4 for w in watts) / len(watts)) ** 0.25),
                    "maxPower": max(watts)}
    return {"activity": {"activityId": 9001, "activityName": name, "activityTypeDTO": {"typeKey": key}, "summaryDTO": summary},
            "laps": laps_of(blocks, kinds),
            "recording": recording(rows) if power else recording([(r[0], r[1], r[3]) for r in rows], ("sumDuration", "sumDistance", "directHeartRate")),
            "power_zones": in_zones(rows, 2, ZONE_LOWS) if power else [], "hr_zones": in_zones(rows, 3, HR_LOWS)}


RIDES = {
    "indoor_power": ride("Evening trainer ride", "indoor_cycling", STEADY),
    "indoor_hr": ride("Spin class", "indoor_cycling", STEADY, power=False),
    "intervals": ride("5 x 4 min", "indoor_cycling", INTERVALS, KINDS),
    "outdoor": ride("Sunday ride", "road_biking", OUTSIDE, power=False, elevationGain=310.0),
}


class Client:
    def __init__(self, r: dict) -> None:
        self.r = r

    def get_activity_power_in_timezones(self, _id):
        return self.r["power_zones"]

    def get_activity_hr_in_timezones(self, _id):
        return self.r["hr_zones"]


def screen(r: dict, miles: bool = False, activity_id: int = 9001) -> dict:
    """What the server answers for this ride, without a Garmin account behind it."""
    async def call(fn):
        return fn(Client(r))

    async def device(_flat):
        return "Forerunner 265"

    kept = server_mod._call, server_mod._device_name
    server_mod._call, server_mod._device_name = call, device
    flag = units.MILES.set(miles)
    try:
        return asyncio.run(app_mod._ride_payload(activity_id, r["activity"], r["laps"], r["recording"], None))
    finally:
        units.MILES.reset(flag)
        server_mod._call, server_mod._device_name = kept


def screens() -> dict:
    out = {}
    for i, (name, r) in enumerate(RIDES.items()):
        d = screen(r, activity_id=9001 + i)
        # A signed link with today's key in it: not the same twice.
        d.pop("share_url", None)
        out[name] = d
    return json.loads(json.dumps(out))


if __name__ == "__main__":
    FIXTURE.write_text(json.dumps(screens(), ensure_ascii=False, indent=1) + "\n", encoding="utf8")
    print(f"wrote {FIXTURE}")
