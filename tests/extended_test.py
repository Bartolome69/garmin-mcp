"""The grouped tools for the password route (Nov 30): shaping with Garmin's answers canned,
including the ones where it sends nothing; the garmin_query allow-list; who is offered the
tools; the cache; and the coverage table against the installed library.

Run: .venv/bin/python tests/extended_test.py
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ["GARMIN_MCP_DB"] = tempfile.mktemp(suffix=".sqlite3")
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
os.environ["GARMIN_MCP_EXTENDED_TOOLS"] = "on"  # off unless listed, since Dec 1; the tests below run it on
from cryptography.fernet import Fernet  # noqa: E402
os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

from garminconnect import Garmin  # noqa: E402
from garminconnect.exceptions import GarminConnectNotFoundError  # noqa: E402

from garmin_mcp import session as session_mod  # noqa: E402


class _Http:
    def __init__(self, owner: "Mock") -> None:
        self.owner = owner

    def post(self, kind, path, json=None, api=False):  # noqa: A002 - the library's own signature
        self.owner.posts.append((kind, path, json))
        return self.owner.data.get("post")


class Mock:
    """A Garmin client whose answers are set per test; it records everything asked of it."""

    unit_system = "metric"

    def __init__(self) -> None:
        self.data: dict = {}
        self.calls: list[tuple] = []
        self.posts: list[tuple] = []
        self.client = _Http(self)

    def __getattr__(self, name: str):
        if not name.startswith(("get_", "count_")):
            raise AttributeError(name)

        def read(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            answer = self.data.get(name)
            if isinstance(answer, Exception):
                raise answer
            return answer(*args, **kwargs) if callable(answer) else answer

        return read

    def login(self, *args, **kwargs):
        return None, None

    def named(self) -> list[str]:
        return [c[0] for c in self.calls]


MOCK = Mock()
session_mod.build_client = lambda **_: MOCK

from garmin_mcp import analytics, extended as ext, extended_tools as tools, garmin_cache, library_coverage, server  # noqa: E402
from garmin_mcp.session import GarminError  # noqa: E402

SENT: list[dict] = []
analytics._post = SENT.append
analytics._fetch_flags = lambda who: {}

FAILURES: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  ({str(detail)[:300]})" if not ok and detail else ""))
    if not ok:
        FAILURES.append(name)


def run(coro):
    return asyncio.run(coro)


def fresh(**data) -> Mock:
    MOCK.data = data
    MOCK.calls.clear()
    MOCK.posts.clear()
    return MOCK


def j(value) -> str:
    return json.dumps(value, default=str)


NOT_FOUND = GarminConnectNotFoundError("404 Client Error: Not Found")
D1, D2, D3 = "2026-11-20", "2026-11-21", "2026-11-22"

# ------------------------------------------------------------------ canned answers

HRV = {"hrvSummaries": [
    {"calendarDate": D1, "weeklyAvg": 52, "lastNightAvg": 49, "lastNight5MinHigh": 88, "status": "BALANCED",
     "baseline": {"balancedLow": 44, "balancedUpper": 60}},
    {"calendarDate": D2, "weeklyAvg": 51, "lastNightAvg": 38, "status": "UNBALANCED",
     "baseline": {"balancedLow": 44, "balancedUpper": 60}},
]}
BATTERY = [
    {"date": D1, "charged": 62, "drained": 55, "bodyBatteryValuesArray": [[1, 90], [2, 35]],
     "bodyBatteryValueDescriptorDTOList": [{"bodyBatteryValueDescriptorKey": "timestamp", "bodyBatteryValueDescriptorIndex": 0},
                                           {"bodyBatteryValueDescriptorKey": "bodyBatteryLevel", "bodyBatteryValueDescriptorIndex": 1}]},
]
STRESS = {"avgStressLevel": 31, "maxStressLevel": 92,
          "stressValuesArray": [[1, 10], [2, 30], [3, 60], [4, 80], [5, -1], [6, -2], [7, 20]]}
SPO2 = {"averageSpO2": 95.4, "lowestSpO2": 88, "latestSpO2": 96, "avgSleepSpO2": 94.2, "lastSevenDaysAvgSpO2": 95}
RESP = {"avgWakingRespirationValue": 14.2, "avgSleepRespirationValue": 12.1, "lowestRespirationValue": 9, "highestRespirationValue": 24}
HEART = {"restingHeartRate": 48, "minHeartRate": 42, "maxHeartRate": 171, "lastSevenDaysAvgRestingHeartRate": 49,
         "startTimestampGMT": "2026-11-20T00:00:00.0", "startTimestampLocal": "2026-11-20T00:00:00.0",
         "heartRateValues": [[1763596800000, 50], [1763597100000, 54], [1763600400000, 60], [1763600700000, None]]}
STATUS = {"mostRecentTrainingStatus": {"latestTrainingStatusData": {"1": {
    "primaryTrainingDevice": True, "trainingStatusFeedbackPhrase": "PRODUCTIVE_1", "sinceDate": D1,
    "weeklyTrainingLoad": 480, "loadTunnelMin": 300, "loadTunnelMax": 600,
    "acuteTrainingLoadDTO": {"dailyTrainingLoadAcute": 410, "dailyTrainingLoadChronic": 380,
                             "minTrainingLoadChronic": 300, "maxTrainingLoadChronic": 520,
                             "dailyAcuteChronicWorkloadRatio": 1.1, "acwrStatus": "OPTIMAL"}}}},
    "mostRecentTrainingLoadBalance": {"metricsTrainingLoadBalanceDTOMap": {"1": {
        "monthlyLoadAerobicLow": 700, "monthlyLoadAerobicLowTargetMin": 500, "monthlyLoadAerobicLowTargetMax": 900,
        "trainingBalanceFeedbackPhrase": "ON_TARGET"}}},
    "mostRecentVO2Max": {"generic": {"vo2MaxPreciseValue": 54.6}}}
ENDURANCE = {"calendarDate": D3, "overallScore": 7600}
HILL = {"calendarDate": D3, "overallScore": 61, "strengthScore": 55, "enduranceScore": 70}
LACTATE = {"speed_and_heart_rate": {"speed": 3.3, "heartRate": 168, "calendarDate": D2}}
VO2 = [{"generic": {"vo2MaxPreciseValue": 54.6, "fitnessAge": 31}}]
RACE = {"calendarDate": D3, "time5K": 1200, "time10K": 2500, "timeHalfMarathon": 5600, "timeMarathon": 11800}
RECORDS = [{"typeId": 3, "activityType": "running", "value": 1185.0}, {"typeId": 7, "activityType": "running", "value": 32000.0},
           {"typeId": 21, "activityType": "cycling", "value": 99.5}, {"typeId": 4, "activityType": "running", "value": None}]
WEIGH = {"dailyWeightSummaries": [{"summaryDate": D1, "latestWeight": {"weight": 72400.0, "bmi": 22.4}},
                                  {"summaryDate": D3, "allWeightMetrics": [{"weight": 71900.0}]}]}
COMP = {"dateWeightList": [{"calendarDate": D1, "weight": 72400, "bodyFat": 14.2, "bodyWater": 58.0, "muscleMass": 33000,
                            "boneMass": 3100, "visceralFat": 6}]}
STATS = {"totalSteps": 12034, "dailyStepGoal": 10000, "floorsAscended": 14.2, "floorsDescended": 12.0,
         "totalDistanceMeters": 9800, "moderateIntensityMinutes": 35, "vigorousIntensityMinutes": 20,
         "intensityMinutesGoal": 150}
DEVICES = [{"deviceId": 1, "productDisplayName": "Forerunner 965", "currentFirmwareVersion": "19.05",
            "batteryStatus": "GOOD", "lastSyncTime": "2026-11-30T07:41:12.0"}, {"deviceId": 2, "displayName": "HRM-Pro"}]
GEAR = [{"uuid": "u1", "displayName": "Pegasus 41", "gearTypeName": "Shoes", "gearStatusName": "active",
         "maximumMeters": 800000, "dateBegin": "2026-03-01T00:00:00.0"},
        {"uuid": "u2", "displayName": "Road bike", "gearTypeName": "Bike", "gearStatusName": "active"}]

# =================================================================== the table

print("\n== coverage")
public = {n for n, f in inspect.getmembers(Garmin, predicate=inspect.isfunction) if not n.startswith("_")}
check("every public method of the installed library is in the coverage table",
      not (public - set(library_coverage.COVERAGE)), sorted(public - set(library_coverage.COVERAGE)))
check("and the table names no method the library doesn't have",
      not (set(library_coverage.COVERAGE) - public), sorted(set(library_coverage.COVERAGE) - public))
doc = (ROOT / "docs" / "garmin-library-coverage.md").read_text()
check("docs/garmin-library-coverage.md is the table as it stands (run scripts/build-library-coverage.py)",
      doc == library_coverage.render(version("garminconnect")))
by_status = {s: {m for m, v in library_coverage.COVERAGE.items() if v[0] == s} for s in
             (library_coverage.QUERY, library_coverage.SKIP, library_coverage.GROUPED, library_coverage.EXISTING)}
check("the allow-list is exactly the methods the table sends to garmin_query",
      set(ext.QUERY_ALLOW) == by_status[library_coverage.QUERY],
      sorted(set(ext.QUERY_ALLOW) ^ by_status[library_coverage.QUERY]))
FORBIDDEN = ("add_", "create_", "delete_", "set_", "upload_", "update_", "import_", "push_", "schedule_",
             "unschedule_", "download", "login", "logout", "resume_", "request_", "connect", "query_garmin",
             "confirm_", "init_", "remove_")
check("nothing that writes, deletes, signs in or sends a raw request is on the allow-list",
      not [m for m in ext.QUERY_ALLOW if m.startswith(FORBIDDEN)], [m for m in ext.QUERY_ALLOW if m.startswith(FORBIDDEN)])
check("every method on the allow-list reads: it starts get_ or is count_activities",
      all(m.startswith("get_") or m == "count_activities" for m in ext.QUERY_ALLOW))
check("every skipped method has its reason", all(library_coverage.COVERAGE[m][2] for m in by_status[library_coverage.SKIP]))
check("every method the allow-list names exists in the library", set(ext.QUERY_ALLOW) <= public)
bad_params = []
for method, spec in ext.QUERY_ALLOW.items():
    params = inspect.signature(getattr(Garmin, method)).parameters
    named = {p for p, _, _ in spec}
    needed = {n for n, p in params.items() if n != "self" and p.default is inspect.Parameter.empty
              and p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)}
    if not named <= set(params) or not needed <= {p for p, _, req in spec if req}:
        bad_params.append((method, sorted(named - set(params)), sorted(needed - named)))
check("each allow-listed method's parameters are the library's own names, and every one it requires is required here",
      not bad_params, bad_params)

# ================================================================ garmin_query

print("\n== garmin_query")
refused = {}
for name in ("delete_activity", "upload_activity", "set_activity_name", "login", "connectapi", "query_garmin_graphql",
             "add_hydration_data", "schedule_workout", "download_activity", "get_menstrual_reports",
             "get_pregnancy_summary", "create_manual_activity", "__init__", "client", "get_activities", "GET_GOALS", "get_goals ", 5):
    mock = fresh(**{str(name): {"x": 1}})
    out = run(tools.garmin_query(name, {}))
    refused[str(name)] = ("error" in out) and not mock.calls
check("every method that isn't on the allow-list is refused, and never reaches Garmin",
      all(refused.values()), [n for n, ok in refused.items() if not ok])
mock = fresh(get_goals=[{"goalName": "Run 1000 km", "progress": 40, "profileImageUrl": "http://x"}])
out = run(tools.garmin_query("get_goals", {"status": "active", "limit": 5}))
check("an allow-listed read goes through with its checked arguments",
      out.get("method") == "get_goals" and mock.calls[0] == ("get_goals", (), {"status": "active", "limit": 5})
      and mock.named().count("get_goals") == 1, (out, mock.calls))
check("and what comes back is trimmed of links", "profileImageUrl" not in j(out) and "Run 1000 km" in j(out), out)
for label, method, params in (
    ("an unknown parameter", "get_goals", {"force": True}),
    ("a parameter of the wrong kind", "get_goals", {"limit": "many"}),
    ("a number out of range", "get_goals", {"limit": 5000}),
    ("a value outside the choices", "get_goals", {"status": "everything"}),
    ("a missing required parameter", "get_blood_pressure", {}),
    ("a date that isn't one", "get_rhr_day", {"cdate": "last tuesday-ish"}),
    ("a range of more than 90 days", "get_calories_daily", {"start": "2026-01-01", "end": "2026-11-01"}),
    ("an id with characters that don't belong", "get_golf_scorecard", {"scorecard_id": "1; drop"}),
    ("params that aren't an object", "get_goals", ["active"]),
):
    mock = fresh(**{method: [1]})
    out = run(tools.garmin_query(method, params))
    check(f"refused: {label}", "error" in out and not mock.calls, out)
out = run(tools.garmin_query("", None))
check("with no method, it lists what can be read", "get_goals" in out.get("methods", {}) and "delete_activity" not in j(out), out)
mock = fresh(get_goals=None)
out = run(tools.garmin_query("get_goals", {}))
check("nothing from Garmin is 'not available', not an error", out.get("available") is False and "error" not in out, out)
mock = fresh(get_earned_badges=NOT_FOUND)
out = run(tools.garmin_query("get_earned_badges", {}))
check("a 404 is 'not available' too", out.get("available") is False and "error" not in out, out)
big = {"rows": [{"n": i, "text": "x" * 500} for i in range(400)]}
mock = fresh(get_training_plans=big)
out = run(tools.garmin_query("get_training_plans", {}))
check("a huge answer is cut to a size a chat can hold", len(j(out)) < 14000, len(j(out)))
series = {"values": [[i, i * 2] for i in range(1000)]}
trimmed = ext.trim(series)
check("a long time series is thinned, not cut to its first rows", len(trimmed["values"]) <= 41 and trimmed["values"][-2][0] > 500,
      trimmed["values"][-3:])

# ============================================================== health metrics

print("\n== get_health_metrics")
mock = fresh(get_hrv_data_range=HRV)
out = run(tools.get_health_metrics("hrv", D1, D2))
check("hrv: a row a day with the balanced range and status",
      out["rows"][0]["last_night_ms"] == 49 and out["rows"][0]["balanced_range_ms"] == [44, 60]
      and out["rows"][1]["status"] == "Unbalanced" and mock.named() == ["get_hrv_data_range"], out)
mock = fresh(get_body_battery=BATTERY)
out = run(tools.get_health_metrics("body_battery", D1, D2))
check("body battery: highest, lowest, charged and drained; a day with none says so",
      out["rows"][0]["highest"] == 90 and out["rows"][0]["lowest"] == 35 and out["rows"][0]["charged"] == 62
      and out["rows"][1].get("missing") and out["days_with_data"] == 1, out)
mock = fresh(get_stress_data=lambda d: STRESS if d == D1 else None)
out = run(tools.get_health_metrics("stress", D1, D2))
row = out["rows"][0]
check("stress: average, worst, and minutes at each level (no reading doesn't count)",
      row["avg"] == 31 and row["max"] == 92 and row["rest_min"] == 6 and row["low_min"] == 3
      and row["medium_min"] == 3 and row["high_min"] == 3 and out["rows"][1].get("missing"), out)
mock = fresh(get_spo2_data=SPO2)
out = run(tools.get_health_metrics("spo2", D1, D1))
check("spo2: average, lowest, latest, in sleep", out["rows"][0]["avg"] == 95.4 and out["rows"][0]["lowest"] == 88
      and out["rows"][0]["sleep_avg"] == 94.2, out)
mock = fresh(get_respiration_data=RESP)
out = run(tools.get_health_metrics("respiration", D1, D1))
check("respiration: waking, asleep, lowest, highest", out["rows"][0]["waking_avg"] == 14.2 and out["rows"][0]["highest"] == 24, out)
mock = fresh(get_heart_rates=HEART)
out = run(tools.get_health_metrics("all_day_hr", D1, D1))
check("all-day heart rate: resting, lowest, highest, and an average for each hour of one day",
      out["rows"][0]["resting_bpm"] == 48 and out["rows"][0]["highest_bpm"] == 171
      and out["rows"][0]["hourly_avg_bpm"] == {"00": 52, "01": 60}, out)
out = run(tools.get_health_metrics("all_day_hr", D1, D2))
check("and over several days only the day's figures, no hourly series", "hourly_avg_bpm" not in j(out), out)
for metric, method in (("hrv", "get_hrv_data_range"), ("body_battery", "get_body_battery"), ("stress", "get_stress_data"),
                       ("spo2", "get_spo2_data"), ("respiration", "get_respiration_data"), ("all_day_hr", "get_heart_rates")):
    for label, answer in (("returns nothing", None), ("returns an empty answer", {}), ("returns a list", []),
                          ("isn't on the device (404)", NOT_FOUND), ("sends junk", "garbage")):
        fresh(**{method: answer})
        out = run(tools.get_health_metrics(metric, D1, D1))
        check(f"{metric}: Garmin {label} -> 'not available', not an error",
              out.get("available") is False and "error" not in out, out)
fresh(get_spo2_data=RuntimeError("boom"))
out = run(tools.get_health_metrics("spo2", D1, D1))
check("an endpoint that fails for this device is a gap, not a failed tool", out.get("available") is False, out)
fresh(get_hrv_data_range=HRV)
check("hrv covers 90 days", "error" not in run(tools.get_health_metrics("hrv", "2026-09-01", "2026-11-29")))
out = run(tools.get_health_metrics("hrv", "2026-08-01", "2026-11-29"))
check("but not 91 or more", "error" in out and "90" in out["error"], out)
mock = fresh(get_stress_data=STRESS)
out = run(tools.get_health_metrics("stress", "2026-10-01", "2026-11-29"))
check("a per-day metric covers 31 days at most, and asks Garmin for nothing beyond", "error" in out and not mock.calls, out)
mock = fresh(get_stress_data=STRESS)
run(tools.get_health_metrics("stress", "2026-10-30", "2026-11-29"))
check("31 days is 31 reads, no more", len(mock.calls) == 31, len(mock.calls))
check("a bad date is a clear error", "error" in run(tools.get_health_metrics("hrv", "someday", "")))

# ======================================================== training status, performance

print("\n== get_training_status, get_performance")
mock = fresh(get_training_status=STATUS, get_endurance_score=ENDURANCE, get_hill_score=HILL, get_lactate_threshold=LACTATE)
out = run(tools.get_training_status(D3))
check("training status: status, loads, load focus, VO2 max, endurance, hill and lactate threshold",
      out["training_status"]["status"] == "Productive" and out["training_status"]["acute_load"] == 410
      and out["training_status"]["chronic_load"] == 380 and out["load_focus"]["low_aerobic"]["load"] == 700
      and out["vo2max"] == 54.6 and out["endurance_score"]["score"] == 7600 and out["hill_score"]["score"] == 61
      and out["lactate_threshold"]["heart_rate_bpm"] == 168, out)
mock = fresh(get_training_status=STATUS, get_endurance_score=NOT_FOUND, get_hill_score=None, get_lactate_threshold=RuntimeError("x"))
out = run(tools.get_training_status(D3))
check("the parts Garmin lacks are left out, the rest stays", out["training_status"]["status"] == "Productive"
      and "endurance_score" not in out and "hill_score" not in out and "error" not in out, out)
fresh(get_training_status=None, get_endurance_score=None, get_hill_score=None, get_lactate_threshold=None)
out = run(tools.get_training_status(D3))
check("training status: nothing at all is 'not available'", out.get("available") is False and "error" not in out, out)
fresh(get_training_status=[], get_endurance_score="x", get_hill_score=7, get_lactate_threshold=[1])
check("and odd shapes don't raise", run(tools.get_training_status(D3)).get("available") is False)
mock = fresh(get_max_metrics=VO2, get_race_predictions=RACE, get_personal_record=RECORDS)
out = run(tools.get_performance())
check("performance: VO2 max, race predictions, running records, other records",
      out["vo2max"] == 54.6 and out["fitness_age"] == 31 and out["race_predictions"]["5k"]["time"] == "20m 00s"
      and out["running_records"]["fastest_5k"] == "19m 45s" and out["running_records"]["longest_run"] == "32.0 km"
      and out["other_records"] == [{"type_id": 21, "activity_type": "cycling", "value": 99.5}], out)
fresh(get_max_metrics=None, get_race_predictions=NOT_FOUND, get_personal_record=[])
out = run(tools.get_performance())
check("performance: nothing is 'not available'", out.get("available") is False and "error" not in out, out)
fresh(get_max_metrics=[], get_race_predictions={}, get_personal_record={"x": 1})
check("and odd shapes don't raise", run(tools.get_performance()).get("available") is False)

# ======================================================================= body

print("\n== get_body, get_lifestyle")
mock = fresh(get_weigh_ins=WEIGH, get_body_composition=COMP, get_hydration_data=lambda d: {"valueInML": 1800, "goalInML": 2800} if d == D3 else None)
out = run(tools.get_body("2026-11-15", D3))
rows = {r["date"]: r for r in out["rows"]}
check("body: weight in kg, composition, and hydration where logged",
      rows[D1]["weight_kg"] == 72.4 and rows[D1]["body_fat_pct"] == 14.2 and rows[D1]["muscle_kg"] == 33.0
      and rows[D3]["weight_kg"] == 71.9 and rows[D3]["intake_ml"] == 1800 and out["latest"]["date"] == D3, out)
check("and hydration reads only the last 14 days of the range",
      sum(1 for c in mock.calls if c[0] == "get_hydration_data") == 8, mock.named())
fresh(get_weigh_ins=None, get_body_composition=NOT_FOUND, get_hydration_data=None)
out = run(tools.get_body(D1, D3))
check("body: no weigh-ins, scale or hydration is 'not available'", out.get("available") is False and "error" not in out, out)
fresh(get_weigh_ins={"dailyWeightSummaries": [{"summaryDate": D1, "allWeightMetrics": []}]},
      get_body_composition={"dateWeightList": [None, {"calendarDate": D1}]}, get_hydration_data={"valueInML": None})
check("and weigh-ins with no weight, or rows with nothing in them, don't raise", run(tools.get_body(D1, D3)).get("available") is False)
mock = fresh(get_weigh_ins=WEIGH, get_body_composition=COMP, get_hydration_data=None)
check("body asks for no more than 90 days", "error" in run(tools.get_body("2026-01-01", D3)) and not mock.calls)
mock = fresh(get_user_summary=lambda d: STATS if d != D2 else None)
out = run(tools.get_lifestyle(D1, D3))
check("lifestyle: steps against goal, floors, intensity minutes, totals and averages; a missing day says so",
      out["rows"][0]["steps"] == 12034 and out["rows"][0]["step_goal"] == 10000 and out["rows"][0]["floors_up"] == 14
      and out["rows"][0]["moderate_min"] == 35 and out["rows"][1].get("missing") and out["totals"]["steps"] == 24068
      and out["days_with_data"] == 2, out)
fresh(get_user_summary=None)
out = run(tools.get_lifestyle(D1, D3))
check("lifestyle: nothing is 'not available'", out.get("available") is False and "error" not in out, out)
fresh(get_user_summary={"totalSteps": "lots", "floorsAscended": None})
check("and junk values don't raise", "error" not in run(tools.get_lifestyle(D1, D1)))
mock = fresh(get_user_summary=STATS)
check("lifestyle asks for no more than 90 days", "error" in run(tools.get_lifestyle("2026-01-01", D3)) and not mock.calls)
mock = fresh(get_user_summary=STATS)
run(tools.get_lifestyle("", ""))
check("with no dates it reads the last 7 days", len(mock.calls) == 7, len(mock.calls))

# ======================================================== devices, gear, course

print("\n== get_devices_gear, create_course")
mock = fresh(get_devices=DEVICES, get_device_last_used={"userDeviceId": 1, "userProfileNumber": 77}, get_gear=GEAR,
             get_gear_stats=lambda u: {"totalDistance": 412000.0, "totalActivities": 55} if u == "u1" else {"totalDistance": 90000.0})
out = run(tools.get_devices_gear())
check("devices: name, software, battery and last sync where Garmin says, and which was last used",
      out["devices"][0]["name"] == "Forerunner 965" and out["devices"][0]["software"] == "19.05"
      and out["devices"][0]["battery_status"] == "GOOD" and out["devices"][0]["last_sync"].startswith("2026-11-30T07:41")
      and out["devices"][0]["last_used"] is True and out["devices"][1]["name"] == "HRM-Pro", out)
check("gear: every kind, with distance, not only shoes",
      {g["type"] for g in out["gear"]} == {"shoes", "bike"} and out["gear"][0]["km"] == 412 and out["gear"][0]["limit_km"] == 800
      and out["gear"][1]["km"] == 90, out)
check("and it read the gear of the profile Garmin named", ("get_gear", (77,), {}) in mock.calls, mock.calls)
fresh(get_devices=None, get_device_last_used=None, get_gear=None)
out = run(tools.get_devices_gear())
check("devices: none registered is 'not available'", out.get("available") is False and "error" not in out, out)
fresh(get_devices=[{"deviceId": 3}], get_device_last_used=NOT_FOUND, get_gear={"x": 1})
check("and odd shapes don't raise", "error" not in run(tools.get_devices_gear()))
check("get_shoes is still registered, and still works",
      "get_shoes" in {t.name for t in run(server.mcp.list_tools())} and callable(server.get_shoes))

route = [[51.5007, -0.1246], [51.5014, -0.1419, 12.0], {"lat": 51.5033, "lon": -0.1195}]
mock = fresh(post={"courseId": 4455})
out = run(tools.create_course("Westminster loop", route, "running"))
payload = mock.posts[0][2] if mock.posts else {}
check("create_course: a good route is sent once, to the course service, as private",
      len(mock.posts) == 1 and mock.posts[0][1] == "/course-service/course" and payload["courseName"] == "Westminster loop"
      and len(payload["geoPoints"]) == 3 and payload["privacy"]["typeKey"] == "private"
      and payload["geoPoints"][0]["distance"] == 0 and payload["geoPoints"][-1]["distance"] > 1000, (out, payload))
check("and confirmed with Garmin's course id, the distance and the point count",
      out.get("created") is True and out["course_id"] == 4455 and 1.0 < out["distance_km"] < 5.0 and out["points"] == 3, out)
mock = fresh(post={"unexpected": "shape"})
out = run(tools.create_course("Loop", route))
check("Garmin not saying it made one is not reported as made", out.get("created") is False and "may or may not" in out["note"], out)
mock = fresh(post=None)
check("and no answer at all is the same", run(tools.create_course("Loop", route)).get("created") is False)


class _NotJson:
    def json(self):
        raise ValueError("no body")


mock = fresh(post=_NotJson())
out = run(tools.create_course("Loop", route))
check("and a reply that isn't JSON is 'may or may not be saved', not an error and not a success",
      out.get("created") is False and "error" not in out and "Courses in Garmin Connect" in out["note"], out)
for label, args in (
    ("no name", ("  ", route)), ("a name over 80 characters", ("x" * 81, route)), ("one point", ("A", [[51.5, -0.1]])),
    ("no points", ("A", [])), ("a latitude of 91", ("A", [[91, 0], [51, 0]])), ("a longitude of 200", ("A", [[51, 200], [51, 0]])),
    ("a point that isn't a number", ("A", [["x", 0], [51, 0]])), ("a point of four values", ("A", [[1, 2, 3, 4], [5, 6]])),
    ("every point the same", ("A", [[51.5, -0.1], [51.5, -0.1]])), ("an elevation off the Earth", ("A", [[51, 0, 99999], [51, 0.01]])),
    ("two points a continent apart", ("A", [[51.5, -0.1], [40.7, -74.0]])),
    ("too many points", ("A", [[51 + i * 1e-5, 0] for i in range(2001)])),
    ("an activity type that isn't one", ("A", route, "flying")), ("a NaN", ("A", [[float("nan"), 0], [51, 0]])),
):
    mock = fresh(post={"courseId": 1})
    out = run(tools.create_course(*args))
    check(f"create_course refuses {label}, and sends nothing", out.get("created") is False and "error" in out and not mock.posts, out)
mock = fresh(post={"courseId": 1})
out = run(tools.create_course("A", [[51.5, -0.1], [51.5, -0.1001]], "trail_running"))
check("trail_running is accepted, with its own activity type", out.get("created") is True and mock.posts[0][2]["activityTypePk"] == 6, out)

# ===================================================== who is offered the tools

print("\n== who is offered them")


async def listed(*, alone=False, listed_address=False):
    tokens = [server.use_alone(alone), server.use_listed(listed_address)]
    try:
        return {t.name for t in await server.mcp.list_tools()}
    finally:
        server.reset_listed(tokens[1])
        server.reset_alone(tokens[0])


NEW = set(server.PASSWORD_ONLY)
check("the seven tools are the ones named (create_course is written, not registered)", NEW == tools.TOOL_NAMES and len(NEW) == 7 and "create_course" not in NEW, NEW)
names = run(listed())
check("an account with a Garmin Connect session is offered all seven", NEW <= names, NEW - names)
names_alone = run(listed(alone=True))
check("an account read through Garmin's official API (OAuth) isn't offered one of them", not (NEW & names_alone), NEW & names_alone)
check("and keeps every other tool it had", (names - NEW - server.OFFICIAL_MISSING) <= names_alone, (names - NEW - server.OFFICIAL_MISSING) - names_alone)
names_listed = run(listed(listed_address=True))
check("the address the app directories review doesn't list them either", not (NEW & names_listed), NEW & names_listed)
os.environ["GARMIN_MCP_EXTENDED_TOOLS"] = "off"
try:
    off = run(listed())
    check("GARMIN_MCP_EXTENDED_TOOLS=off takes them away from everyone", not (NEW & off) and "get_sleep_data" in off, NEW & off)
    out = run(tools.get_health_metrics("hrv", D1, D1))
    check("and a call that names one anyway is refused in a sentence", out.get("available") is False and "Not available" in out["note"], out)
    os.environ.pop("GARMIN_MCP_EXTENDED_TOOLS", None)
    default = run(listed())
    check("with the variable unset and no allow-list, nobody is offered them", not (NEW & default) and "get_sleep_data" in default, NEW & default)
    from garmin_mcp import analytics, official, store

    class _Who:
        email_hash = "emailhash-bart"

    _real = (official.current, store.get_user)
    official.current, store.get_user = (lambda: "tok-1"), (lambda t: _Who() if t == "tok-1" else None)
    try:
        os.environ["GARMIN_MCP_EXTENDED_USER_IDS"] = "someone-else"
        check("an allow-list without this account still offers nothing", not (NEW & run(listed())))
        os.environ["GARMIN_MCP_EXTENDED_USER_IDS"] = "x," + analytics.distinct_id("emailhash-bart")
        check("an account whose id is on the allow-list is offered all seven", NEW <= run(listed()), NEW - run(listed()))
        os.environ["GARMIN_MCP_EXTENDED_USER_IDS"] = "emailhash-bart"
        check("and so is one matched by its email fingerprint", NEW <= run(listed()))
        os.environ["GARMIN_MCP_EXTENDED_TOOLS"] = "off"
        check("off still beats the allow-list", not (NEW & run(listed())))
        os.environ.pop("GARMIN_MCP_EXTENDED_TOOLS")
        check("and an allow-listed account on the official API alone is still not offered them", not (NEW & run(listed(alone=True))))
    finally:
        official.current, store.get_user = _real
        os.environ.pop("GARMIN_MCP_EXTENDED_USER_IDS", None)
finally:
    os.environ["GARMIN_MCP_EXTENDED_TOOLS"] = "on"
token = server.use_alone(True)
try:
    mock = fresh(get_hrv_data_range=HRV, get_goals=[1], post={"courseId": 1})
    outs = [run(tools.get_health_metrics("hrv", D1, D1)), run(tools.get_training_status(D1)), run(tools.get_performance()),
            run(tools.get_body(D1, D1)), run(tools.get_lifestyle(D1, D1)), run(tools.get_devices_gear()),
            run(tools.garmin_query("get_goals", {}))]
    check("on the official API alone, calling any of them by name answers 'not available' and reads or writes nothing",
          all(o.get("available") is False for o in outs) and not mock.calls and not mock.posts, outs)
finally:
    server.reset_alone(token)
by_name = {t.name: t for t in run(server.mcp.list_tools())}
ann = {n: by_name[n].annotations.model_dump(by_alias=True) for n in NEW}
check("each says outright that it only reads",
      all(ann[n]["readOnlyHint"] is True for n in NEW) and all(ann[n]["title"] for n in NEW), ann)
check("the enum parameters list their choices",
      set(by_name["get_health_metrics"].input_schema["properties"]["metric"].get("enum", [])) == set(ext.HEALTH_METRICS)
      ,
      by_name["get_health_metrics"].input_schema)
size = sum(len(json.dumps(by_name[n].model_dump(exclude_none=True, by_alias=True))) for n in NEW)
check("the seven add under 6,500 bytes to the tool list, only for the accounts offered them", size < 6500, size)

# ================================================== cache, telemetry, no payloads

print("\n== cache and telemetry")
for method in ("get_stress_data", "get_spo2_data", "get_respiration_data", "get_heart_rates", "get_hydration_data"):
    d = garmin_cache._describe(method, (D1,), {})
    check(f"{method} is kept per person and day", d is not None and d[2].isoformat() == D1 and d[3] is False, d)
for method in ("get_weigh_ins", "get_body_composition"):
    d = garmin_cache._describe(method, (D1, D3), {})
    check(f"{method} over a range is kept by the range's last day", d is not None and d[2].isoformat() == D3, d)
check("a range ending today expires like today, not like its first day",
      garmin_cache.ttl_for(garmin_cache._describe("get_weigh_ins", ("2020-01-01", server.parse_date("today")), {})[2])
      == garmin_cache.TODAY_S)
for method in ("get_training_status", "get_max_metrics", "get_endurance_score", "get_hill_score"):
    check(f"{method} stays uncached: other tools read it where it must be current (the primary watch, ranges ending today)",
          garmin_cache._describe(method, (D1,), {}) is None and garmin_cache._describe(method, (D1, D3), {}) is None)
check("kept answers are the encrypted, size-capped SQLite table, nothing in memory",
      garmin_cache.MAX_PAYLOAD <= 256 * 1024 and "_remembered" not in inspect.getsource(tools))
source = (ROOT / "garmin_mcp" / "extended_tools.py").read_text() + (ROOT / "garmin_mcp" / "extended.py").read_text()
check("no new event, no $ai_generation, no payload capture", "analytics" not in source and "ai_generation" not in source
      and "capture(" not in source and "telemetry" not in source)
SENT.clear()
fresh(get_goals=[{"goalName": "secret goal name"}])
run(tools.garmin_query("get_goals", {}))
check("a call sends nothing of its own to PostHog", not SENT, SENT)

print()
if FAILURES:
    print(f"{len(FAILURES)} check(s) failed:")
    for f in FAILURES:
        print("  -", f)
    sys.exit(1)
print("all checks passed")
