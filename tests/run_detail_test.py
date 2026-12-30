"""The run screen's analysis, one run at a time, against synthetic Garmin worlds (1 Dec).

Both the web app's run screen and the phone app's Run Detail read what
garmin_mcp/run_detail.py returns. This proves it, offline: five invented
worlds under tests/fixtures/run_detail/ (calendar, workouts, laps and
recordings in the shapes Garmin returns, no real person's data) go through
the real route and the real assembler, and the answers are compared with the
checked-in tests/fixtures/run_detail/*.expected.json, which the phone app's
snapshot tests and sample data are generated from.

  - the rep insights (fade, heart-rate drift, pacing evenness, an opening rep
    that was too quick), each at its threshold
  - "compared with last time": the same-type rule and its one sentence
  - missing data: no heart rate, no plan, a partial session, a session the plan
    says was missed, a lap pressed by hand, laps that can't line up, no laps
  - miles, the Coach on and off, the phone app's endpoint, the Garmin reads

    .venv/bin/python tests/run_detail_test.py            run the checks
    .venv/bin/python tests/run_detail_test.py --write    regenerate the *.expected.json files
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import os
import re
import secrets
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FIXTURES = ROOT / "tests" / "fixtures" / "run_detail"
SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-run-detail-test"
SCRATCH.mkdir(parents=True, exist_ok=True)
NAMES = ("sharpener_4x1km", "threshold_3x3km", "easy_run", "missed_session", "no_hr_run")
# Dec 5: races (the race card): a half with a goal, the same run with none, and a 10 km that faded.
RACES = ("race_battersea_half", "race_no_goal", "race_blowup")
WRITE = "--write" in sys.argv

try:
    import time_machine
except ImportError:
    sys.exit("time-machine isn't installed: uv pip install --python .venv/bin/python time-machine")

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"
os.environ.pop("GARMIN_MCP_POSTHOG_KEY", None)
os.environ.pop("CHAT_PILOT_USER_IDS", None)
# The coach is on for everyone signed in by default; with its kill switch on, CHAT_PILOT_USER_IDS
# decides who has it, so these checks can turn it on and off for one person.
os.environ["CHAT_PILOT_OPEN"] = "0"

from garmin_mcp import analysis, calibrated, garmin_cache, run_detail, run_view, session as session_mod, store, units  # noqa: E402
from tests.fake_garmin import FakeGarmin, _stream  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: Any = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({str(detail)[:400]})"))
    if not ok:
        failures.append(name)


# -- a Garmin that answers from a fixture ---------------------------------------------------

class World(FakeGarmin):
    """The calls the run screen makes, answered from one fixture, counted."""

    def __init__(self, data: dict[str, Any], miles: bool = False) -> None:
        super().__init__()
        self.data = data
        self.unit_system = "statute_us" if miles else "metric"
        self.reads: list[tuple[str, Any]] = []
        self.acts = {int(a["activityId"]): a for a in data["activities"]}

    def _count(self, name: str, *args: Any) -> None:
        self.reads.append((name, args))

    # What the activity list and calendar say.
    def _row(self, a: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in a.items() if k not in ("laps", "recording")}

    def get_activities_by_date(self, start, end, *_: Any, **__: Any):
        self._count("get_activities_by_date", start, end)
        return [self._row(a) for a in self.acts.values() if start <= a["startTimeLocal"][:10] <= end]

    def get_activities(self, start=0, limit=20, *_: Any, **__: Any):
        self._count("get_activities", start, limit)
        return [self._row(a) for a in self.acts.values()][start:start + limit]

    def get_scheduled_workouts(self, year, month):
        prefix = f"{int(year):04d}-{int(month):02d}"
        return {"calendarItems": [dict(c) for c in self.data["calendar"] if c["date"].startswith(prefix)]}

    def get_workout_by_id(self, workout_id):
        self._count("get_workout_by_id", workout_id)
        found = self.data["workouts"].get(str(int(workout_id)))
        return {**copy.deepcopy(found), "workoutId": int(workout_id)} if found else {}

    # One activity.
    def get_activity(self, activity_id):
        self._count("get_activity", activity_id)
        a = self.acts[int(activity_id)]
        summary = {k: a.get(k) for k in ("distance", "duration", "movingDuration", "averageHR", "maxHR",
                                         "startTimeLocal", "trainingEffectLabel")}
        return {"activityId": a["activityId"], "activityName": a["activityName"],
                "activityTypeDTO": a["activityType"], "summaryDTO": summary,
                **({"eventTypeDTO": a["eventType"]} if a.get("eventType") else {}),
                "metadataDTO": {"manufacturer": "GARMIN", "deviceMetaDataDTO": {"deviceId": 3456789}}}

    def get_activity_splits(self, activity_id):
        self._count("get_activity_splits", activity_id)
        laps = self.acts[int(activity_id)].get("laps")
        if laps is None:
            raise RuntimeError("no laps in this fixture")
        return {"lapDTOs": copy.deepcopy(laps)}

    def get_activity_details(self, activity_id, max_chart=2000, max_poly=4000):
        self._count("get_activity_details", activity_id, max_poly)
        rec = self.acts[int(activity_id)].get("recording")
        if not rec:
            return {}
        segs = rec["segments"]
        with_hr = all(s[2] is not None for s in segs)
        out = _stream([(m, s, h0 if with_hr else 0, h1 if with_hr else 0) for m, s, h0, h1 in segs], step=5.0)
        if not with_hr:
            out["metricDescriptors"] = [d for d in out["metricDescriptors"] if d["key"] != "directHeartRate"]
            out["activityDetailMetrics"] = [{"metrics": r["metrics"][:3]} for r in out["activityDetailMetrics"]]
        return out

    def get_activity_hr_in_timezones(self, activity_id):
        self._count("get_activity_hr_in_timezones", activity_id)
        return []

    def get_activity_weather(self, activity_id):
        return {}

    def get_activity_gear(self, activity_id):
        return []

    def get_personal_record(self):
        return copy.deepcopy(self.data.get("records", []))


def load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text())


from urllib.parse import unquote  # noqa: E402
import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import app as app_routes  # noqa: E402
from garmin_mcp import native as native_routes  # noqa: E402
from garmin_mcp import server as server_mod  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

_clients: dict[str, tuple[Any, dict[str, str]]] = {}
_travel: list[Any] = []


class Open:
    """One world, open: its clock frozen at the fixture's 'now', a signed-in client, its Garmin."""

    def __init__(self, data: dict[str, Any], tag: str, miles: bool = False, coach: bool = False) -> None:
        for t in _travel:
            t.stop()
        _travel.clear()
        t = time_machine.travel(datetime.fromisoformat(data["now"]), tick=True)
        t.start()
        _travel.append(t)
        garmin_cache.clear()
        self.garmin = World(data, miles)
        session_mod.build_client = lambda **_: self.garmin
        email = f"{tag}-{secrets.token_hex(3)}@example.test"
        user = store.save_user(session_mod.mask_email(email), '{"di_token":"x"}',
                               email_hash=store.email_fingerprint(email), email=email)
        token = secrets.token_urlsafe(32)
        store.save_oauth_token(token, kind="access", client_id="t", subject=user, scopes="", resource=None,
                               expires_at=int(datetime.now().timestamp()) + 3600)
        self.auth = {"Authorization": f"Bearer {token}"}
        self.client = TestClient(hosted.build_app(), base_url="http://localhost")
        self.data = data
        # The Coach, with its kill switch on (CHAT_PILOT_OPEN=0 above): on for the people in this list.
        os.environ["CHAT_PILOT_USER_IDS"] = store.email_fingerprint(email) if coach else ""

    def run(self, activity_id: int | None = None, **kw: Any) -> dict[str, Any]:
        r = self.client.get(f"/app/api/run/{activity_id or self.data['run']}", headers=self.auth)
        return r.json()

    def native(self, activity_id: int | None = None, query: str = "?detail=1"):
        return self.client.get(f"/app/api/v1/runs/{activity_id or self.data['run']}{query}", headers=self.auth)

    def close(self) -> None:
        os.environ["CHAT_PILOT_USER_IDS"] = ""


def opened(name: str, tweak=None, **kw: Any) -> Open:
    data = load(name)
    if tweak:
        tweak(data)
    return Open(data, name, **kw)


def payload_of(name: str) -> dict[str, Any]:
    return opened(name).run()


def takes_of() -> dict[str, Any]:
    return {n: opened(n, coach=True).run().get("take") for n in NAMES + RACES}


# -- the checked-in answers -----------------------------------------------------------------

if WRITE:
    for n in NAMES + RACES:
        (FIXTURES / f"{n}.expected.json").write_text(json.dumps(payload_of(n), indent=1, ensure_ascii=False) + "\n")
    # The Coach's take on each, sent only with the Coach on (Dec 28): the web and phone apps' tests read these.
    (FIXTURES / "takes.json").write_text(json.dumps(takes_of(), indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {len(NAMES + RACES)} expected files and takes.json")
    sys.exit(0)

expected = {n: json.loads((FIXTURES / f"{n}.expected.json").read_text()) for n in NAMES}
answers = {n: payload_of(n) for n in NAMES}


def words(value: Any) -> list[str]:
    """Every string in an answer."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [w for v in value.values() for w in words(v)]
    if isinstance(value, list):
        return [w for v in value for w in words(v)]
    return []


def readable(answer: dict[str, Any]) -> dict[str, Any]:
    """The parts of an answer a person reads (the share link and ask links are addresses)."""
    return {k: v for k, v in answer.items() if k not in ("share_url", "ask")}


def sensible(answer: dict[str, Any]) -> bool:
    """No NaN, undefined, None or an empty 0:00 anywhere a person could read it, and no empty cell text."""
    text = json.dumps(readable(answer), ensure_ascii=False)
    return not re.search(r"NaN|undefined|\bNone\b|Infinity", text) and not any(
        w in ("0:00", "") for w in words(readable(answer)))


# -- the five worlds -------------------------------------------------------------------------

print("The five fixtures, through the real route")
for n in NAMES:
    check(f"{n}: the answer is the checked-in one (python tests/run_detail_test.py --write rewrites them)",
          answers[n] == expected[n], [k for k in set(answers[n]) | set(expected[n]) if answers[n].get(k) != expected[n].get(k)])
    check(f"{n}: nothing reads as NaN, undefined, None or 0:00", sensible(answers[n]))
    check(f"{n}: no exclamation marks, no 'AI', no causes for the body",
          not any("!" in w or re.search(r"\bAI\b|because of|due to", w) for w in words(readable(answers[n]))))

s1, s2, s3, s4, s5 = (answers[n] for n in NAMES)
check("1 Dec sharpener: the verdict is the owner's sentence",
      s1["verdict"] == "Hit all four reps on target. The last one drifted 7 bpm higher.", s1["verdict"])
check("its header: kicker, when, name, type, which sections", (s1["kicker"], s1["when"], s1["name"], s1["type"], s1["type_label"], s1["view"])
      == ("TUE 1 DEC · 07:10 · QUALITY", "Tue 1 Dec · 07:10", "Sharpener 4 × 1 km", "threshold", "Quality", "steps"),
      str((s1["kicker"], s1["when"], s1["name"], s1["type"], s1["view"])))
check("the stat row: distance, time, rep pace with the planned range under it, rep heart rate",
      [(t["v"], t["l"], t.get("plan")) for t in s1["stats"]]
      == [("8.8", "km", None), ("42:49", "time", None), ("3:50", "/km reps", "3:45–3:55 planned"), ("160", "bpm reps", None)],
      str(s1["stats"]))
check("the chart: one part per step, a target band, a caption listing the rep paces",
      s1["chart"]["mode"] == "steps" and len(s1["chart"]["parts"]) == 10 and s1["chart"]["band"]["text"] == "3:45–3:55"
      and s1["chart"]["caption"] == "All four reps inside the target: 3:52, 3:50, 3:49 and 3:48.", str(s1["chart"].get("caption")))
check("the step table: warm-up, each rep with a compact recovery after it, cool-down",
      [(r["label"], bool(r.get("compact"))) for r in s1["planned_and_run"]]
      == [("Warm up", False), ("Rep 1", False), ("Recovery", True), ("Rep 2", False), ("Recovery", True), ("Rep 3", False),
          ("Recovery", True), ("Rep 4", False), ("Recovery", True), ("Cool down", False)], str([r["label"] for r in s1["planned_and_run"]]))
check("a recovery row is its duration, pace and heart rate", s1["planned_and_run"][2]
      == {"label": "Recovery", "kind": "recovery", "compact": True, "amount": "90 s", "duration": "1:30", "pace": "7:54",
          "hr": 148, "colour": "easy"}, str(s1["planned_and_run"][2]))
check("the insights: heart rate 7 above the earlier reps (the verdict's 7), and even pacing; no fade, no opening rep",
      [(i["kind"], i["value"]) for i in s1["insights"]] == [("drift", 7), ("evenness", 4)]
      and s1["insights"][0]["text"] == "Heart rate on rep 4 was 165, 7 bpm above the average of the reps before it."
      and s1["insights"][1]["text"] == "Rep paces within 4 s/km of each other (3:48 to 3:52).", str(s1["insights"]))
check("compared with last time: the owner's sentence, from the 25 Nov threshold session",
      s1["compare"]["text"] == "3:50 at 160 bpm vs 3:52 at 166 on 25 Nov: quicker for a lower heart rate"
      and (s1["compare"]["day"], s1["compare"]["day_text"], s1["compare"]["activity_id"], s1["compare"]["basis"])
      == ("2026-11-25", "25 Nov", 5001, "reps")
      and (s1["compare"]["pace"], s1["compare"]["hr"], s1["compare"]["pace_delta_s"], s1["compare"]["hr_delta"]) == ("quicker", "lower", -2, -6)
      and s1["compare"]["note"] == "Threshold 3 × 3 km had longer reps, so the two are not like for like.",
      str(s1["compare"]))
check("what it counts for, and the next session", s1["effect"] == {
    "head": "Counts as done", "sub": "The rest of the week stays as planned. Next: Thursday, Easy run 8 km.",
    "next": {"date": "2026-12-03", "name": "Easy run 8 km", "when": "Thursday"}}, str(s1["effect"]))
check("one share line, the credit, and no Coach without the Coach",
      s1["share_text"] == "Sharpener 4 × 1 km, Tue 1 Dec: Hit all four reps on target. The last one drifted 7 bpm higher."
      and s1["credit"] == "Garmin Forerunner 265" and "coach" not in s1 and s1["has_hr"] is True
      and (s1["unit"], s1["pace_unit"]) == ("km", "/km") and s1["alignment"] == {"status": "matched", "extra_laps": 0, "joined": 0},
      str({k: s1.get(k) for k in ("share_text", "credit", "coach", "has_hr", "alignment")}))
check("25 Nov threshold: three reps on target and heart rate held; 164 to 168 is under the drift line",
      s2["verdict"] == "Hit all three reps on target. Heart rate held steady across them."
      and [i["kind"] for i in s2["insights"]] == ["evenness"] and "compare" not in s2
      and [(t["v"], t["l"]) for t in s2["stats"]] == [("13.6", "km"), ("1:00:41", "time"), ("3:52", "/km reps"), ("166", "bpm reps")],
      str(s2["insights"]))
check("easy run: verdict, stat row with the easy range, pace at heart rate against the easy runs 3 to 7 weeks before, no compare",
      s3["view"] == "easy" and s3["verdict"] == "Easy effort held all the way. HR 130⁠–⁠142, inside your easy range."
      and [t["l"] for t in s3["stats"]] == ["km", "time", "/km avg", "bpm avg"] and s3["stats"][3].get("plan") == "120–145 easy range"
      and s3["easy_trend"] == {"direction": "better", "tone": "easy", "head": "Easy running is getting quicker.",
                               "text": "Today's 8 km: 5:20 at 137 bpm. Your 4 easy runs 3 to 7 weeks ago averaged 5:25 at 142 bpm: 5 s/km quicker, for a lower heart rate."}
      and "compare" not in s3 and "insights" not in s3 and s3["splits"], str(s3.get("easy_trend")))
check("missed session's run: part of it, said by what was done of what was planned",
      s4["verdict"] == "Ran three of four reps, all on target. The last one drifted 5 bpm higher."
      and s4["completion"] == {"status": "partial", "reps_done": 3, "reps_planned": 4, "not_run": ["Rep 4", "Cool down"]}
      and s4["partial_of"] == {"date": "2026-11-26", "name": "Sharpener 4 x 1 km", "planned_km": 9.2, "ran_km": 5.4}
      and s4["effect"] == {"head": "Part of the session", "sub": "Covered 5.4 of 9.2 km of Sharpener 4 × 1 km. The plan still shows it as not done."}
      and [r["label"] for r in s4["planned_and_run"] if r.get("note") == "Not run"] == ["Rep 4", "Cool down"]
      and "compare" not in s4 and "easy_trend" not in s4, str({k: s4.get(k) for k in ("verdict", "completion", "partial_of", "effect")}))
check("no-heart-rate run: three tiles, no heart rate anywhere, a verdict with no heart rate",
      s5["has_hr"] is False and [t["l"] for t in s5["stats"]] == ["km", "time", "/km reps"]
      and s5["verdict"] == "Hit all four reps on target." and all("hr" not in r for r in s5["planned_and_run"])
      and all(not p.get("hr") and "hr_text" not in p for p in s5["chart"]["parts"]) and all("hr" not in x for x in s5["splits"])
      and [i["kind"] for i in s5["insights"]] == ["evenness"]
      and s5["compare"]["text"] == "3:50 vs 3:52 on 25 Nov: quicker" and "hr" not in s5["compare"]
      and "hr" not in s5["compare"]["this"] and "hr" not in s5["compare"]["before"], str(s5.get("compare")))

# -- a session saved as several recordings (Dec 24) --------------------------------------------

print("A session saved as several recordings")
os.environ["GARMIN_MCP_MATCH_V2"] = "all"
COOL = 5003


def cool_down_apart(data: dict[str, Any], cut: int = 1, cool_laps: Any = None, recording: bool = True) -> None:
    """The sharpener saved after its last recovery (cut 1) or its last rep (cut 2), its cool-down a run of its own."""
    main = next(a for a in data["activities"] if a["activityId"] == 5002)
    cool = copy.deepcopy(main)
    laps = cool_laps or [{**main["laps"][-1], "lapIndex": 1, "intensityType": "INTERVAL"}]
    cool.update(activityId=COOL, activityName="Running", startTimeLocal="2026-12-01 07:46:00", averageHR=138, laps=laps,
                distance=sum(l["distance"] for l in laps), duration=sum(l["duration"] for l in laps),
                recording={"segments": main["recording"]["segments"][-1:]} if recording else None)
    cool.pop("workoutId", None)
    gone = main["laps"][-cut:]
    main["laps"] = main["laps"][:-cut]
    main["recording"]["segments"] = main["recording"]["segments"][:-cut]
    main["distance"] -= sum(l["distance"] for l in gone)
    main["duration"] -= sum(l["duration"] for l in gone)
    data["activities"].append(cool)


world = opened("sharpener_4x1km", cool_down_apart)
j, part = world.run(), world.run(COOL)
native_j = world.native().json()["detail"]
cool_row = j["planned_and_run"][-1]
check("the page is the whole session: the same numbers, chart and splits as when it was one recording",
      all(j.get(k) == s1.get(k) for k in ("stats", "verdict", "insights", "compare", "km", "seconds", "splits", "chart", "effect"))
      and "completion" not in j, [k for k in s1 if j.get(k) != s1[k]])
check("the cool-down row is what was run, and opens that run; no other row opens anything",
      {k: v for k, v in cool_row.items() if k != "activity_id"} == s1["planned_and_run"][-1] and cool_row["activity_id"] == str(COOL)
      and not any("activity_id" in r for r in j["planned_and_run"][:-1]), str(cool_row))
check("it says so under the title, with the other run", j["outing"] == {
    "text": "2 runs counted together", "runs": [{"activity_id": str(COOL), "text": "07:46 · 2.0 km"}]}, str(j.get("outing")))
check("the phone app is sent the same", all(native_j.get(k) == j.get(k) for k in ("stats", "planned_and_run", "outing", "splits")))
card = json.loads(base64.urlsafe_b64decode(j["share_url"].split("#")[-1] + "=="))
check("the shared card is of the whole session", card["f"][:2] == [["8.8", "km"], ["42:49", "time"]] and len(card["l"]) == 10, str(card["f"]))
check("the cool-down's own page says what it was part of, and links back",
      part["effect"]["head"] == "Part of the session" and part["stats"][0]["v"] == "2.0"
      and part["outing"] == {"text": "Counted together with", "runs": [{"activity_id": "5002", "text": "Sharpener 4 × 1 km"}]},
      str(part.get("outing")))
check("nothing reads as NaN or 0:00", sensible(j) and sensible(part))

mi = opened("sharpener_4x1km", cool_down_apart, miles=True).run()
check("in miles, the other run is too", mi["outing"]["runs"][0]["text"] == "07:46 · 1.2 mi" and mi["stats"][0]["v"] == "5.4", str(mi["outing"]))

short_mi = opened("sharpener_4x1km", lambda d: cool_down_apart(
    d, cool_laps=[{"distance": 1610.0, "duration": 540.0, "intensityType": "ACTIVE", "averageHR": 130}]), miles=True).run()
check("a cool-down shorter than planned says so, in the person's own unit", short_mi["planned_and_run"][-1]["note"] == "1 of 1.2 mi",
      str(short_mi["planned_and_run"][-1]))

early = opened("sharpener_4x1km", lambda d: cool_down_apart(d, cut=2)).run()
check("saved on the last rep, before its recovery: the cool-down is still the cool-down, not the recovery",
      early["planned_and_run"][-1]["label"] == "Cool down" and early["planned_and_run"][-1]["pace"] == "5:25"
      and early["stats"][0]["v"] == "8.6" and "completion" not in early, str(early["planned_and_run"][-2:]))

km_laps = [{"lapIndex": 1, "intensityType": "ACTIVE", "distance": 1000.0, "duration": 330.0, "averageHR": 138},
           {"lapIndex": 2, "intensityType": "ACTIVE", "distance": 700.0, "duration": 231.0, "averageHR": 134}]
lapped = opened("sharpener_4x1km", lambda d: cool_down_apart(d, cool_laps=km_laps, recording=False)).run()
check("a cool-down the watch lapped by the km is one row, and a run with no recording still counts",
      [r["label"] for r in lapped["planned_and_run"]][-2:] == ["Recovery", "Cool down"] and lapped["planned_and_run"][-1]["hr"] == 136
      and lapped["planned_and_run"][-1]["note"] == "1.7 of 2 km"
      and lapped["stats"][0]["v"] == "8.5" and lapped["splits"], str(lapped["planned_and_run"][-1]))


def unreadable(data: dict[str, Any]) -> None:
    cool_down_apart(data)
    data["activities"][-1]["laps"] = None


lost = opened("sharpener_4x1km", unreadable).run()
check("a cool-down whose laps can't be read still counts, from the match's own figures",
      lost["stats"][0]["v"] == "8.8" and lost["planned_and_run"][-1]["pace"] == "5:25" and "hr" not in lost["planned_and_run"][-1],
      str(lost["planned_and_run"][-1]))


def lap(metres: float, seconds: float, mark: str = "", hr: int = 140) -> dict[str, Any]:
    return {"distance": metres, "duration": seconds, "intensityType": mark, "averageHR": hr}


def step(kind: str, metres: float) -> dict[str, Any]:
    return {"type": "ExecutableStepDTO", "stepType": {"stepTypeKey": kind}, "endCondition": {"conditionTypeKey": "distance"},
            "endConditionValue": metres}


def session(*steps: Any) -> dict[str, Any]:
    return {"workoutSegments": [{"workoutSteps": [{**s, "stepOrder": i} for i, s in enumerate(steps, 1)]}]}


REPS = session(step("warmup", 2000), {"type": "RepeatGroupDTO", "numberOfIterations": 4,
                                      "workoutSteps": [{**step("interval", 1000), "stepOrder": 1}, {**step("recovery", 200), "stepOrder": 2}]},
               step("cooldown", 2000))
WARM, REP, JOG = lap(2000, 660, "WARMUP"), lap(1000, 230, "INTERVAL"), lap(200, 90, "RECOVERY")


def rows_of(workout: Any, main: list[Any], kind: str = "threshold", before: Any = (), after: Any = ()) -> tuple[dict[str, Any], list[Any]]:
    got = analysis.analyse(workout, main, kind, before=[analysis.other_laps(x, 1) for x in before],
                           after=[analysis.other_laps(x, 2) for x in after])
    return got, [(r["label"], r.get("pace") or r.get("note"), r.get("activity_id")) for r in got.get("planned_and_run") or [] if r["kind"] != "recovery"]


got, rows = rows_of(REPS, [REP, JOG] * 4, before=[[lap(1800, 600, "INTERVAL")]], after=[[lap(1700, 600, "INTERVAL")]])
check("a warm-up and a cool-down both saved apart are both their own rows, and the reps are untouched",
      [r[0] for r in rows] == ["Warm up", "Rep 1", "Rep 2", "Rep 3", "Rep 4", "Cool down"] and (rows[0][2], rows[-1][2]) == ("1", "2")
      and got["stats"][0]["v"] == "8.3" and got["stats"][2]["v"] == "3:50" and "completion" not in got, str(rows))
got, rows = rows_of(REPS, [WARM, REP, JOG, REP, JOG], after=[[REP, JOG, REP, JOG, lap(2000, 700, "COOLDOWN")]])
check("a workout stopped and started again half way: the last reps are the last reps",
      [(r[0], r[1]) for r in rows[1:5]] == [(f"Rep {n}", "3:50") for n in (1, 2, 3, 4)] and rows[-1] == ("Cool down", "5:50", "2"), str(rows))
got, rows = rows_of(REPS, [WARM, REP, JOG, REP, JOG], after=[[lap(1000, 360, "ACTIVE"), lap(700, 250, "ACTIVE")]])
check("two reps, then a jog home: the jog is the cool-down and never a slow rep 3",
      [r[1] for r in rows if r[0] in ("Rep 3", "Rep 4")] == ["Not run", "Not run"] and rows[-1][0] == "Cool down" and rows[-1][2] == "2"
      and got["completion"]["reps_done"] == 2, str(rows))
got, rows = rows_of(REPS, [WARM, *[REP, JOG] * 4, lap(2000, 700, "COOLDOWN")], after=[[lap(1500, 520, "INTERVAL")]])
check("a jog after a session that had its cool-down is run on after it, not against a target",
      rows[-2][0] == "Cool down" and rows[-1][0] == "Ran on" and rows[-1][2] == "2" and got["stats"][0]["v"] == "10.3", str(rows))
got, rows = rows_of(REPS, [WARM, *[REP, JOG] * 4, lap(2000, 700, "COOLDOWN")], before=[[lap(1500, 520, "INTERVAL")]])
check("a jog before a session that had its warm-up is a line of its own", rows[0] == ("Also run", "5:47", "1") and rows[1][0] == "Warm up", str(rows))
EASY = session(step("interval", 10000))
for name, where in (("after", "after"), ("before", "before")):
    got, rows = rows_of(EASY, [lap(5000, 1650, "INTERVAL")], "easy", **{where: [[lap(5000, 1700, "INTERVAL")]]})
    check(f"an easy 10 km run as 5 and 5 ({name}): one row of all of it",
          len(rows) == 1 and got["stats"][0]["v"] == "10.0" and got["stats"][2]["v"] == "5:35" and "extra" not in got, str(rows))
got, rows = rows_of(None, [lap(5000, 1650)], "easy", after=[[lap(1000, 400)]])
check("with no steps to read, the totals and splits are still the whole session's",
      got["stats"][0]["v"] == "6.0" and len(got["splits"]) == 6 and not rows, str(got["stats"]))
same = analysis.analyse(REPS, [WARM, *[REP, JOG] * 4], "threshold")
check("a session saved once reads exactly as before", same["completion"]["not_run"] == ["Cool down"]
      and not any("activity_id" in r for r in same["planned_and_run"]))
os.environ.pop("GARMIN_MCP_MATCH_V2")

missed_world = opened("missed_session")
day = missed_world.client.get("/app/api/session/2026-11-30", headers=missed_world.auth).json()
check("a session with no run at all has no run screen: its day says missed (native keeps its Session screen for it)",
      day.get("missed") is True, str({k: day.get(k) for k in ("missed", "error")}))


# -- the rep insights, at their edges ---------------------------------------------------------

def R(paces: list[int], hrs: list[int | None] | None = None) -> list[dict[str, Any]]:
    """Reps as run: [{n, p (s/km), hr}]."""
    hrs = hrs or [None] * len(paces)
    return [{"n": i + 1, "p": p, "hr": h} for i, (p, h) in enumerate(zip(paces, hrs))]


def kinds(reps: list[dict[str, Any]]) -> list[str]:
    return [i["kind"] for i in run_view.rep_insights(reps)]


print("Fade: the last rep against the first (5 s/km)")
check("the constants are the ones the screens are tested against", (
    run_view.FADE_S, run_view.OPENING_FAST_S, run_view.EVEN_REPS_S, analysis.HR_DRIFT_BPM, run_view.MAX_REP_INSIGHTS) == (5, 6, 5, 4, 3)
      and run_view.HR_DRIFT_BPM is analysis.HR_DRIFT_BPM)
check("4 s/km slower is not a fade", "fade" not in kinds(R([230, 232, 233, 234])), kinds(R([230, 232, 233, 234])))
check("5 s/km slower is", kinds(R([230, 232, 234, 235])) == ["fade"], kinds(R([230, 232, 234, 235])))
fade = run_view.rep_insights(R([230, 232, 234, 236]))[0]
check("and says the number and both paces", fade["text"] == "The last rep was 6 s/km slower than the first (3:56 against 3:50)."
      and fade["head"] == "Fade" and fade["tone"] == "note" and fade["value"] == 6, str(fade))
check("two reps are enough for a fade", kinds(R([230, 236])) == ["fade"])
check("quicker reps are no fade", kinds(R([236, 230])) == [])
print("An opening rep that is too quick (rep 1 the quickest, 6 s/km under the mean of the rest, three reps or more)")
check("5 s/km under the others is a fade at most, not an opening rep", kinds(R([225, 230, 230])) == ["fade"], kinds(R([225, 230, 230])))
op = run_view.rep_insights(R([224, 230, 230]))
check("6 s/km under them is an opening rep", [i["kind"] for i in op] == ["opening"], str(op))
check("and says so with both paces: 3:44 against 3:50", op[0]["text"] == "Rep 1 was the quickest: 6 s/km faster than the rest on average (3:44 against 3:50)."
      and op[0]["head"] == "Opening rep" and op[0]["value"] == -6, str(op[0]))
check("it replaces the fade rather than repeating it", kinds(R([224, 230, 232])) == ["opening"], kinds(R([224, 230, 232])))
check("two reps are too few for an opening rep: it reads as a fade", kinds(R([224, 232])) == ["fade"])
check("rep 1 must be the quickest", kinds(R([224, 220, 232])) == ["fade"] or "opening" not in kinds(R([224, 220, 232])))
check("6 s/km under a mean of 230.5 is 5.5: not enough", "opening" not in kinds(R([225, 230, 231])), kinds(R([225, 230, 231])))
print("Pacing evenness (slowest minus quickest within 5 s/km, three reps or more, no fade or opening rep)")
check("5 s/km apart is even", kinds(R([230, 235, 231, 232])) == ["evenness"], kinds(R([230, 235, 231, 232])))
check("6 s/km apart is not", kinds(R([230, 236, 231, 232])) == [], kinds(R([230, 236, 231, 232])))
check("two reps are too few", kinds(R([230, 231])) == [])
ev = run_view.rep_insights(R([230, 232, 231]))[0]
check("it says the spread and the range, and is a good note", ev["text"] == "Rep paces within 2 s/km of each other (3:50 to 3:52)."
      and ev["tone"] == "good" and ev["head"] == "Even pacing" and ev["value"] == 2, str(ev))
check("identical reps read as one pace", run_view.rep_insights(R([230, 230, 230]))[0]["text"] == "Every rep ran at 3:50.")
check("a fade is never also called even: 5 s/km apart and the last 5 slower is the fade", kinds(R([230, 232, 233, 235])) == ["fade"])
print("Heart-rate drift across the reps (the last rep 4 bpm above the mean of the reps before it: one rule, the verdict's too)")
check("3 bpm above the earlier reps is not drift", kinds(R([230, 230, 230], [150, 150, 153])) == ["evenness"])
dr = run_view.rep_insights(R([230, 231, 230], [150, 150, 154]))
check("4 bpm above is, and says the rep, its heart rate, the number and what it is measured against",
      [i["kind"] for i in dr] == ["drift", "evenness"]
      and dr[0]["text"] == "Heart rate on rep 3 was 154, 4 bpm above the average of the reps before it." and dr[0]["value"] == 4, str(dr))
check("it is judged on the figure as shown, rounded half up: 3.5 above reads 4 and is drift, 3.4 reads 3 and is not",
      analysis.hr_drift([150, 151, 154]) == 4 and analysis.hr_drift([150, 150, 153.4]) is None and analysis.hr_drift([150, 151, 153]) is None)
check("the rise can come late: 155, 160, 160, 160 is 1.7 above the mean of the first three, so no drift anywhere",
      analysis.hr_drift([155, 160, 160, 160]) is None and "drift" not in kinds(R([230] * 4, [155, 160, 160, 160])))
check("160, 160, 160, 164 is drift in the insight as it is in the verdict", analysis.hr_drift([160, 160, 160, 164]) == 4
      and "drift" in kinds(R([230] * 4, [160, 160, 160, 164])))
check("a lower last rep is no drift", analysis.hr_drift([160, 160, 150]) is None)
check("a first rep with no heart rate: the reps that have one are compared", "drift" in kinds(R([230, 231, 230], [None, 152, 160])))
check("nor a last rep with none: it is the last with a heart rate that counts", "drift" not in kinds(R([230, 231, 230], [150, 152, None])))
check("a middle rep with none doesn't matter", "drift" in kinds(R([230, 231, 230], [150, None, 156])))
check("one heart rate, or none, is nothing to compare", analysis.hr_drift([160]) is None and analysis.hr_drift([]) is None
      and "drift" not in kinds(R([230, 231, 230], [None, None, 160])))
check("rep numbers are the reps as run: a session stopped after rep 3 says rep 3",
      "on rep 3" in run_view.rep_insights(R([230, 231, 230], [150, 152, 160]))[0]["text"])
print("At most three, in order; none without reps")
real_max = run_view.MAX_REP_INSIGHTS
run_view.MAX_REP_INSIGHTS = 1
try:
    capped = run_view.rep_insights(R([230, 231, 230], [150, 152, 160]))
finally:
    run_view.MAX_REP_INSIGHTS = real_max
check("the cap is applied after the order: drift comes before evenness", [i["kind"] for i in capped] == ["drift"],
      str(capped))
check("one rep, or none, says nothing", run_view.rep_insights(R([230])) == [] and run_view.rep_insights([]) == [])
check("every insight is in the order opening, fade, drift, evenness and has the keys the screens read",
      all(set(i) == {"kind", "head", "text", "tone", "value"} for i in run_view.rep_insights(R([224, 230, 232, 240], [150, 152, 154, 160]))))
check("rep insights from a real session: a stride session has none (strides are not reps)",
      not analysis.analyse(None, {"lapDTOs": []}, "easy", story=True).get("insights"))
print("In miles: judged per km, said per mile")
token = units.use(True)
try:
    in_mi = run_view.rep_insights(R([230, 232, 234, 235]))
    none_mi = run_view.rep_insights(R([230, 232, 233, 234]))
finally:
    units.reset(token)
check("a 5 s/km fade is said as 8 s/mi between rounded paces, and 4 s/km is still no fade, whatever it is in miles",
      [i["kind"] for i in in_mi] == ["fade"] and "8 s/mi slower" in in_mi[0]["text"] and "s/km" not in in_mi[0]["text"]
      and "fade" not in [i["kind"] for i in none_mi] and in_mi[0]["value"] == 5, str((in_mi, none_mi)))

# -- compared with last time: the rule, and the sentence --------------------------------------

print("Compared with last time: the sentence")
def fig(p, hr=160, reps=4, km=4.0):
    return {"reps": reps, "km": km, "p": p, "hr": hr}

def said(this, before):
    return (run_view.last_time(this, before, "25 Nov") or {}).get("text")

check("exactly 2 s/km quicker is quicker (it was 'the same pace' before 1 Dec)", said(fig(230), fig(232)).endswith("quicker for a lower heart rate") or
      "quicker" in said(fig(230, 166), fig(232, 166)), said(fig(230), fig(232)))
check("1 s/km quicker is the same pace", said(fig(231, 166), fig(232, 166)) == "3:51 at 166 bpm vs 3:52 at 166 on 25 Nov: much the same")
check("2 s/km slower is slower", said(fig(234, 166), fig(232, 166)) == "3:54 at 166 bpm vs 3:52 at 166 on 25 Nov: slower at the same heart rate")
check("heart rate: exactly 2 bpm lower reads lower, 1 reads the same",
      said(fig(232, 164), fig(232, 166)).endswith("the same pace for a lower heart rate")
      and said(fig(232, 165), fig(232, 166)).endswith("much the same"))
check("exactly 2 bpm higher reads higher", said(fig(232, 168), fig(232, 166)).endswith("the same pace with a higher heart rate"))
check("when either run has no heart rate it is left out of the sentence and the verdict",
      said(fig(230, None), fig(232, 166)) == "3:50 vs 3:52 on 25 Nov: quicker"
      and said(fig(230, 160), fig(232, None)) == "3:50 vs 3:52 on 25 Nov: quicker")
table = {("quicker", "lower"): "quicker for a lower heart rate", ("quicker", "same"): "quicker at the same heart rate",
         ("quicker", "higher"): "quicker, with a higher heart rate", ("quicker", None): "quicker",
         ("same", "lower"): "the same pace for a lower heart rate", ("same", "same"): "much the same",
         ("same", "higher"): "the same pace with a higher heart rate", ("same", None): "the same pace",
         ("slower", "lower"): "slower, with a lower heart rate", ("slower", "same"): "slower at the same heart rate",
         ("slower", "higher"): "slower for a higher heart rate", ("slower", None): "slower"}
check("all twelve phrases", all(run_detail.delta_phrase(p, h) == t for (p, h), t in table.items()))
check("a long run's quicker stretch compares with another's, and reps with a quicker stretch do not",
      (run_view.last_time({"part": True, "km": 3, "p": 231, "hr": 173}, {"part": True, "km": 3, "p": 236, "hr": 170}, "1 Nov") or {}).get("basis") == "quicker stretch"
      and run_view.last_time(fig(230), {"part": True, "km": 3, "p": 236, "hr": 170}, "1 Nov") is None)
token = units.use(True)
try:
    mi = run_view.last_time(fig(230, 160), fig(232, 166), "25 Nov")
finally:
    units.reset(token)
check("in miles the paces are per mile, judged on the km paces: 3:50 and 3:52 are 6:10 and 6:13",
      mi["text"] == "6:10 at 160 bpm vs 6:13 at 166 on 25 Nov: quicker for a lower heart rate" and mi["pace_delta_s"] == -3
      and mi["this"]["km"] == 2.5, str(mi))

print("Compared with last time: which earlier session (the same-type rule)")
S = lambda t, a, d, **kw: {"type": t, "activity_id": a, "date": d, **kw}
plan_rows = [S("threshold", 1, "2026-11-10"), S("sub", 2, "2026-11-17"), S("threshold", 3, "2026-11-24", done_on="2026-11-25"),
             S("intervals", 4, "2026-11-20"), S("easy", 5, "2026-11-23"), S("threshold", None, "2026-11-26"),
             S("long", 6, "2026-11-22"), S("threshold", 7, "2026-12-01"), S("threshold", 8, "2026-12-08")]
this_row = S("threshold", 7, "2026-12-01")
pick = lambda row, aid=7: [s["activity_id"] for s in run_detail.pick_like(plan_rows, row, aid)]
check("sub-threshold and threshold are one family", run_detail.same_family("sub", "threshold") and run_detail.same_family("threshold", "sub")
      and not run_detail.same_family("threshold", "intervals") and not run_detail.same_family("easy", "long")
      and not run_detail.same_family(None, None))
check("the most recent earlier session of the family, by the day it was run (done_on over date): one, so one Garmin read pair",
      pick(this_row) == [3] and run_detail.MAX_LIKE_CANDIDATES == 1, pick(this_row))
check("a later session, this one, and one with no run are never picked", all(a not in pick(this_row) for a in (7, 8, None)))
check("two on the same day are not 'last time'", pick(S("threshold", 9, "2026-11-25"), 9) == [2], pick(S("threshold", 9, "2026-11-25"), 9))
check("intervals match only intervals", pick(S("intervals", 9, "2026-12-01"), 9) == [4])
check("a long run matches long runs", pick(S("long", 9, "2026-12-01"), 9) == [6])
check("easy, recovery, race and strength get no comparison; nor a run that is not on the plan",
      all(pick(S(t, 9, "2026-12-01"), 9) == [] for t in ("easy", "recovery", "race", "strength", "other")) and pick(None) == [])
check("the lookback is capped", len(run_detail.pick_like([S("threshold", i, f"2026-10-{i:02d}") for i in range(1, 9)], this_row, 99)) == run_detail.MAX_LIKE_CANDIDATES)

worlds_ok = opened("sharpener_4x1km")
print("Compared with last time: through the real route")
def variant(name, tweak, **kw):
    return opened(name, tweak, **kw)


def rest_of(seconds):
    def tweak(d):
        for w in d["workouts"].values():
            for seg in w["workoutSegments"]:
                for st in seg["workoutSteps"]:
                    for inner in st.get("workoutSteps") or []:
                        if (inner.get("stepType") or {}).get("stepTypeKey") == "recovery":
                            inner["endConditionValue"] = float(seconds)
        # The laps follow the plan: recoveries of this length.
        for a in d["activities"]:
            for lap, seg in zip(a.get("laps") or [], (a.get("recording") or {}).get("segments") or []):
                if lap["intensityType"] == "RECOVERY":
                    lap["duration"] = lap["movingDuration"] = float(seconds)
                    seg[1] = float(seconds)
    return tweak


w120 = variant("sharpener_4x1km", rest_of(120)).run()
check("the same session with 120 s recoveries is classed intervals, and its threshold family has nothing it can be compared with",
      w120["type"] == "intervals" and "compare" not in w120, str((w120["type"], w120.get("compare"))))


def no_reps_before(d):
    # 25 Nov has no laps to read, and a 22 Nov threshold session before it does: the walk skips to it.
    d["activities"][0]["laps"] = None
    earlier = copy.deepcopy(d["activities"][0])
    earlier.update(activityId=5000, startTimeLocal="2026-11-22 07:05:00")
    sess = [a for a in load("threshold_3x3km")["activities"] if a["activityId"] == 5001][0]
    earlier["laps"], earlier["recording"] = sess["laps"], sess["recording"]
    d["activities"].insert(0, earlier)
    d["calendar"].insert(0, {"id": 9000, "itemType": "workout", "date": "2026-11-22", "workoutId": 101,
                             "title": "Threshold 3 x 3 km", "sportTypeKey": "running"})


skipped = variant("sharpener_4x1km", no_reps_before).run()
check("the most recent session can't be read: no line, rather than reach back for an older one (no extra Garmin reads)",
      "compare" not in skipped, str(skipped.get("compare")))


def only_one_before(d):
    d["activities"] = [a for a in d["activities"] if a["activityId"] != 5001]
    d["calendar"] = [c for c in d["calendar"] if c["id"] != 9001]


check("no earlier session of the type: no line at all", "compare" not in variant("sharpener_4x1km", only_one_before).run())


def unreadable_before(d):
    d["activities"][0]["laps"] = None


check("an earlier session that can't be read, and no other: no line, no crash", "compare" not in variant("sharpener_4x1km", unreadable_before).run())

# -- the chart's geometry is the web app's own arithmetic, moved --------------------------------

print("The chart's bars: the web app's drawing arithmetic (150 units high), as fractions")
def js_y(part, parts, band):
    """The arithmetic app.js did before it moved here, in 150ths: yWork, yOther and the stride's height."""
    bt, bb, floor = 34, 78, 150
    others = [p["p"] for p in parts if p["k"] not in ("work", "stride") and p.get("p")]
    slowest = max(others + [(band["hi"] if band else 0) + 60])
    work = [p["p"] for p in parts if p["k"] == "work" and p.get("p")]
    quickest = min(work + [band["lo"] if band else 9999])
    if part["k"] == "work":
        if not part.get("p"):
            return floor - 10
        if band:
            return max(14, min(floor - 12, bt + (part["p"] - band["lo"]) / max(band["hi"] - band["lo"], 1) * (bb - bt)))
        return 24 + (part["p"] - quickest) / max(slowest - quickest, 1) * (floor - 40)
    if part["k"] == "stride":
        return 20 + max(0, part["p"] - 170) / 120 * 80
    if not part.get("p"):
        return floor - 8
    top = bb + 8 if band else 40
    lo = band["hi"] if band else quickest
    return min(floor - 8, top + max(0, part["p"] - lo) / max(slowest - lo, 1) * (floor - 8 - top))


for n in ("sharpener_4x1km", "threshold_3x3km", "missed_session"):
    c = answers[n]["chart"]
    total = sum(p["s"] for p in c["parts"])
    check(f"{n}: every bar's height and width is the old arithmetic /150",
          all(abs(p["y"] - js_y(p, c["parts"], c["band"]) / 150) < 1e-3 and abs(p["w"] - p["s"] / total) < 1e-3 for p in c["parts"])
          and (c["band"]["top"], c["band"]["bottom"], c["floor"]) == (round(34 / 150, 4), round(78 / 150, 4), 1.0)
          and all(p.get("pace") == run_view.pace(p["p"]) for p in c["parts"] if p.get("p")), n)
sharp = answers["sharpener_4x1km"]["chart"]["parts"]
check("golden: the four reps sit at 0.432, 0.3733, 0.344 and 0.3147 down the chart, recoveries at 0.9467",
      [p["y"] for p in sharp if p["k"] == "work"] == [0.432, 0.3733, 0.344, 0.3147]
      and {p["y"] for p in sharp if p["k"] == "rec"} == {0.9467}, str([p["y"] for p in sharp]))
check("a rep faster than the band's edge is held inside the chart", all(0 < p["y"] <= 1 for p in sharp))
parts = [{"k": "work", "s": 200, "p": 200, "hr": None}, {"k": "stride", "s": 20, "p": 190, "hr": None}, {"k": "stride", "s": 20, "p": None, "hr": None},
         {"k": "easy", "s": 100, "p": None, "hr": None}, {"k": "work", "s": 200, "p": None, "hr": None}]
run_view.chart_geometry(parts, None)
check("parts with no pace sit on the floor, and nothing is NaN", all(isinstance(p["y"], float) and p["y"] == p["y"] for p in parts)
      and [p["y"] for p in parts][2:] == [round(1 - 10 / 150, 4), round(1 - 8 / 150, 4), round(1 - 10 / 150, 4)], str([p["y"] for p in parts]))

# -- missing data: each with an honest fallback ---------------------------------------------------

print("A run that isn't on the plan")
def unplanned(d):
    d["calendar"] = []


u = variant("sharpener_4x1km", unplanned).run()
check("it is header, verdict, stats and splits, with 'Not on the plan'",
      u["view"] == "plain" and u["effect"]["head"] == "Not on the plan" and u["verdict"] and u["stats"] and u["splits"]
      and "planned_and_run" not in u and "compare" not in u and "easy_trend" not in u and "insights" not in u and "date" not in u
      and u["type"] in ("run", "running") or u["type_label"] == "Run", str({k: u.get(k) for k in ("view", "effect", "type")}))
check("and nothing reads as NaN", sensible(u))


def unplanned_easy(d):
    d["calendar"] = []
    d["activities"] = [a for a in d["activities"] if a["activityId"] == 5003 or a["activityId"] >= 5100]


ue = variant("easy_run", unplanned_easy).run()
check("an unplanned run Garmin itself read as easy has the easy trend", ue["view"] == "easy" and ue.get("easy_trend") and ue["effect"]["head"] == "Not on the plan",
      str({k: ue.get(k) for k in ("view", "easy_trend")}))


def unplanned_unlabelled(d):
    unplanned_easy(d)
    for a in d["activities"]:
        a.pop("trainingEffectLabel", None)


uu = variant("easy_run", unplanned_unlabelled).run()
check("an unplanned run Garmin read as nothing is not taken for easy (the old default said it was)",
      uu["view"] == "plain" and "easy_trend" not in uu, str({k: uu.get(k) for k in ("view", "easy_trend")}))

print("A run with no heart rate, a partial session, and a session that wasn't run")
check("no heart rate: the answer has no heart-rate tile, cell, chart label, insight or sentence",
      "bpm" not in json.dumps([s5["stats"], s5["insights"], s5["verdict"], s5["compare"], s5["chart"]]), "")


def stopped_early(d):
    for a in d["activities"]:
        if a["activityId"] == 5002:
            a["laps"] = a["laps"][:-1]
            a["recording"]["segments"] = a["recording"]["segments"][:-1]


se = variant("sharpener_4x1km", stopped_early).run()
check("only the cool-down missing: the verdict is as it was, the table says 'Not run', the completion says what",
      se["verdict"] == "Hit all four reps on target. The last one drifted 7 bpm higher."
      and se["completion"] == {"status": "partial", "reps_done": 4, "reps_planned": 4, "not_run": ["Cool down"]}
      and se["planned_and_run"][-1]["note"] == "Not run", str((se["verdict"], se.get("completion"))))
check("and it is amber at most: nothing in the answer asks for red", not any("red" in w.lower().split() for w in words(readable(se))))


def off_target_rep(d):
    for a in d["activities"]:
        if a["activityId"] == 5002:
            lap = a["laps"][5]
            lap["duration"] = lap["movingDuration"] = 252.0
            a["recording"]["segments"][5][1] = 252.0


ot = variant("sharpener_4x1km", off_target_rep).run()
rep3 = next(r for r in ot["planned_and_run"] if r.get("rep") == 3)
check("an off-target rep is soft (amber), says which way in words, and keeps its planned amount apart from the miss",
      rep3.get("soft") is True and rep3["miss"] == "slow" and rep3["miss_text"] == "17 s/km slower than range"
      and rep3["note"] == rep3["miss_text"] and rep3["amount"] == "1 km" and "reps on target" in ot["verdict"], str(rep3))
check("and the chart marks it off", [p["on"] for p in ot["chart"]["parts"] if p["k"] == "work"] == [True, True, False, True])

print("A lap pressed by hand, an extra lap, laps that don't line up, no laps")
def hand_lap(d):
    for a in d["activities"]:
        if a["activityId"] == 5002:
            laps, segs = a["laps"], a["recording"]["segments"]
            rep = laps[3]  # rep 2
            first = dict(rep, lapIndex=rep["lapIndex"], distance=450.0, duration=104.0, movingDuration=104.0)
            second = dict(rep, distance=550.0, duration=126.0, movingDuration=126.0)
            a["laps"] = laps[:3] + [first, second] + laps[4:]
            h = segs[3]
            a["recording"]["segments"] = segs[:3] + [[450.0, 104.0, h[2], h[3]], [550.0, 126.0, h[2], h[3]]] + segs[4:]


hl = variant("sharpener_4x1km", hand_lap).run()
check("a lap pressed mid-rep is joined back into its rep, and says so",
      hl["alignment"] == {"status": "loose", "extra_laps": 0, "joined": 1, "note": "Two laps were joined to make rep 2."}
      and [r["label"] for r in hl["planned_and_run"] if r.get("rep")] == ["Rep 1", "Rep 2", "Rep 3", "Rep 4"]
      and hl["verdict"].startswith("Hit all four reps on target") and hl["view"] == "steps", str(hl.get("alignment")))
check("its joined rep is the whole rep: a km at 3:50 and 230 s", next(r for r in hl["planned_and_run"] if r.get("rep") == 2)["duration"] == "3:50"
      and next(r for r in hl["planned_and_run"] if r.get("rep") == 2)["pace"] == "3:50")
check("no step was invented: ten rows for ten steps, in order", [r["label"] for r in hl["planned_and_run"]]
      == [r["label"] for r in s1["planned_and_run"]])


def stray_lap(d):
    for a in d["activities"]:
        if a["activityId"] == 5002:
            laps, segs = a["laps"], a["recording"]["segments"]
            extra = dict(laps[4], intensityType="WARMUP", distance=120.0, duration=40.0, movingDuration=40.0)
            a["laps"] = laps[:4] + [extra] + laps[4:]
            a["recording"]["segments"] = segs[:4] + [[120.0, 40.0, 140, 144]] + segs[4:]


sl = variant("sharpener_4x1km", stray_lap).run()
extra_row = next((r for r in sl["planned_and_run"] if r["kind"] == "extra"), {})
check("a stray lap the plan never asked for is an extra lap, at the place it was run, and not part of the plan",
      sl["alignment"]["status"] == "loose" and sl["alignment"]["extra_laps"] == 1
      and sl["alignment"]["note"] == "1 extra lap isn't part of the plan."
      and extra_row.get("compact") is True and extra_row.get("note") == "Not part of the plan" and extra_row["duration"] == "0:40"
      and [r["label"] for r in sl["planned_and_run"]].index("Extra lap") == [r["label"] for r in sl["planned_and_run"]].index("Rep 2") + 1
      and sum(1 for r in sl["planned_and_run"] if r.get("rep")) == 4, str(sl.get("alignment")))


def unmarked_lap(d):
    for a in d["activities"]:
        if a["activityId"] == 5002:
            laps, segs = a["laps"], a["recording"]["segments"]
            extra = dict(laps[6], intensityType="ACTIVE", distance=60.0, duration=25.0, movingDuration=25.0)
            a["laps"] = laps[:6] + [extra] + laps[6:]
            a["recording"]["segments"] = segs[:6] + [[60.0, 25.0, 140, 144]] + segs[6:]


ul = variant("sharpener_4x1km", unmarked_lap).run()
check("an unmarked lap between a rep and its recovery fits any step: it is joined into the recovery, never lost or invented",
      ul["alignment"]["status"] == "loose" and ul["alignment"]["joined"] == 1 and sum(1 for r in ul["planned_and_run"] if r.get("rep")) == 4
      and sum(1 for r in ul["planned_and_run"] if r["kind"] == "recovery") == 4 and sensible(ul), str(ul.get("alignment")))


def every_500(d):
    for a in d["activities"]:
        if a["activityId"] == 5002:
            laps = []
            for i in range(17):
                laps.append(dict(a["laps"][1], lapIndex=i + 1, distance=500.0, duration=150.0, movingDuration=150.0))
            a["laps"] = laps
            a["recording"]["segments"] = [[500.0, 150.0, 150, 154]] * 17


ne = variant("sharpener_4x1km", every_500).run()
check("laps that can't be made to line up with the steps: the run reads as recorded, with a note, and nothing against a target",
      ne["alignment"]["status"] == "none" and "didn't line up" in ne["alignment"]["note"] and ne["view"] == "plain"
      and "planned_and_run" not in ne and "insights" not in ne and "compare" not in ne and ne["stats"] and ne["splits"]
      and "reps on target" not in ne["verdict"] and sensible(ne), str({k: ne.get(k) for k in ("alignment", "view", "verdict")}))


def no_laps(d):
    for a in d["activities"]:
        if a["activityId"] == 5002:
            a["laps"] = None


nl = opened("sharpener_4x1km", no_laps)
r = nl.client.get(f"/app/api/run/{nl.data['run']}", headers=nl.auth)
check("laps that can't be read: an error that says so, not a crash", r.status_code == 502 and "laps couldn't be read" in r.json().get("error", ""),
      r.text[:200])

print("A short run on a missed session's day, and the guards on it")
def too_short(d):
    for a in d["activities"]:
        if a["activityId"] == 5004:
            a["laps"] = a["laps"][:1]
            a["recording"]["segments"] = a["recording"]["segments"][:1]
            a["distance"], a["duration"] = 2000.0, 640.0


ts = variant("missed_session", too_short).run()
check("under 40% of the session's distance it is not part of it: a run that isn't on the plan",
      ts["effect"]["head"] == "Not on the plan" and "partial_of" not in ts and ts["view"] == "plain" and "completion" not in ts, str(ts.get("effect")))


def other_day(d):
    d["calendar"] = [dict(c, date="2026-11-24") if c["id"] == 9004 else c for c in d["calendar"]]


od = variant("missed_session", other_day).run()
check("a run on another day is not part of a session on this one", "partial_of" not in od and od["effect"]["head"] == "Not on the plan")
check("a run the plan already has is never 'part of' anything", "partial_of" not in answers["sharpener_4x1km"])


print("The verdict and the insights are one rule: they cannot disagree")
def rep_hrs(*values):
    def tweak(d):
        for a in d["activities"]:
            if a["activityId"] == 5002:
                for lap, h in zip([l for l in a["laps"] if l["intensityType"] == "INTERVAL"], values):
                    lap["averageHR"] = h
    return tweak


late = variant("sharpener_4x1km", rep_hrs(155, 160, 160, 160)).run()
check("155, 160, 160, 160: the verdict says heart rate held, and no insight says it rose",
      late["verdict"] == "Hit all four reps on target. Heart rate held steady across them."
      and "drift" not in [i["kind"] for i in late["insights"]], str((late["verdict"], late["insights"])))
edge = variant("sharpener_4x1km", rep_hrs(160, 160, 160, 164)).run()
check("160, 160, 160, 164: the verdict and the insight both say 4 bpm, against the earlier reps",
      edge["verdict"] == "Hit all four reps on target. The last one drifted 4 bpm higher."
      and [(i["kind"], i["value"], i["text"]) for i in edge["insights"] if i["kind"] == "drift"]
      == [("drift", 4, "Heart rate on rep 4 was 164, 4 bpm above the average of the reps before it.")], str(edge["insights"]))
for hs in [(150, 160, 170, 180), (170, 160, 150, 140), (156, 158, 161, 165), (160, 160, 160, 163), (140, 150, 140, 150)]:
    got = variant("sharpener_4x1km", rep_hrs(*hs)).run()
    said_drift = "drifted" in got["verdict"]
    check(f"heart rates {hs}: the verdict drifts if and only if there is a drift insight, and by the same number",
          said_drift == any(i["kind"] == "drift" for i in got["insights"])
          and (not said_drift or f"drifted {next(i for i in got['insights'] if i['kind'] == 'drift')['value']} bpm" in got["verdict"]),
          str((hs, got["verdict"], got["insights"])))

print("The caption and the verdict say 'on target' by the watch's own 2 s/km, and the caption says so when it matters")
cap = answers["missed_session"]["chart"]
check("a rep a second outside the shown range is still on target: the caption says give or take 2 s/km",
      cap["band"]["text"] == "3:45–3:55" and cap["caption"] == "All three reps inside the target, give or take 2 s/km: 3:51, 3:53 and 3:56.", cap["caption"])
check("when every rep is inside the shown range it says nothing about a tolerance", "give or take" not in answers["sharpener_4x1km"]["chart"]["caption"]
      and "give or take" not in answers["threshold_3x3km"]["chart"]["caption"])

print("In miles the sentences are worked out from the paces as the table shows them")
token = units.use(True)
try:
    fractional = run_view.rep_insights(R([232.4, 233.0, 238.0, 240.0]))
    shown_first, shown_last = run_view.pace(232.4 * units.per()), run_view.pace(240.0 * units.per())
    mile_gap = round(240.0 * units.per()) - round(232.4 * units.per())
finally:
    units.reset(token)
check("a fade between 6:14 and 6:26 is 12 s/mi, as the table's own paces read, not 13 from rounding the km paces first",
      fractional[0]["kind"] == "fade" and (shown_first, shown_last, mile_gap) == ("6:14", "6:26", 12)
      and fractional[0]["text"] == "The last rep was 12 s/mi slower than the first (6:26 against 6:14).", str(fractional))

print("A run Garmin gave no laps for, and a lap with no time")
def laps_gone(d):
    for a in d["activities"]:
        if a["activityId"] == 5002:
            a["laps"] = []


for label, ask in (("web", lambda w: w.run()), ("phone", lambda w: w.native().json()["detail"])):
    zero = ask(variant("sharpener_4x1km", laps_gone))
    check(f"zero laps ({label}): no distance or time tile, no '0.0 km' or '0:00', and no 'Counts as done' for nothing",
          zero["stats"] == [] and zero["view"] == "plain" and "effect" not in zero and sensible(zero)
          and not re.search(r"0\.0 km|0:00", json.dumps(readable(zero))), str({k: zero.get(k) for k in ("stats", "verdict", "effect", "view")}))


bad = []
for name in NAMES:
    base = load(name)
    for i in range(len(next(a for a in base["activities"] if a["activityId"] == base["run"])["laps"])):
        def tweak(d, i=i, run=base["run"]):
            for a in d["activities"]:
                if a["activityId"] == run:
                    a["laps"][i].update(duration=0.0, movingDuration=0.0)
                    a["laps"][i].pop("elapsedDuration", None)
        w = opened(name, tweak)
        got = w.client.get(f"/app/api/run/{base['run']}", headers=w.auth)
        if got.status_code != 200 or not sensible(got.json()):
            bad.append((name, i, got.status_code))
check("every lap of every fixture with its time taken away, one at a time: an answer each time, never 0:00, NaN or undefined", not bad, str(bad[:5]))

print("Compared with last time: when the earlier session was built differently")
def before(reps, km, name="Threshold 3 × 3 km"):
    return {"figures": fig(232, 166, reps, km), "name": name, "day": "2026-11-25", "day_text": "25 Nov", "activity_id": 5001}


def note_of(reps, km, now=fig(230, 160, 4, 4.0)):
    return (run_detail.compare(now, before(reps, km)) or {}).get("note")


check("the same reps, the same length: no note", note_of(4, 4.0) is None and note_of(4, 4.2) is None)
check("longer reps (3 x 3 km against 4 x 1 km) say so, with the session's name",
      note_of(3, 9.0) == "Threshold 3 × 3 km had longer reps, so the two are not like for like.", note_of(3, 9.0))
check("shorter reps do too", note_of(4, 2.0) == "Threshold 3 × 3 km had shorter reps, so the two are not like for like.", note_of(4, 2.0))
check("the same length with another count says the counts", note_of(3, 3.0) == "Threshold 3 × 3 km had 3 reps against 4 today.", note_of(3, 3.0))
check("an edge: reps 15% longer are not a different session, 16% are", note_of(4, 4.6) is None and note_of(4, 4.7) is not None)
quick_part = run_detail.compare({"part": True, "km": 3.0, "p": 231, "hr": 173}, {"figures": {"part": True, "km": 6.0, "p": 236, "hr": 170},
                                "name": "Long run", "day": "2026-11-22", "day_text": "22 Nov", "activity_id": 7})
check("a long run's quicker stretch of a different length says so", quick_part["note"] == "Long run had a longer quicker stretch, so the two are not like for like.", str(quick_part))

print("The easy runs then are read in the same seconds as today's laps")
elapsed_vs_moving = run_view.easy_then([{"activityType": {"typeKey": "running"}, "distance": 8000.0, "duration": 2560.0, "movingDuration": 2400.0,
                                          "averageHR": 140, "trainingEffectLabel": "BASE", "startTimeLocal": "2026-10-20 07:00:00"}] * 3)
check("elapsed time (the laps' own) when there is one, moving time only without it",
      round(elapsed_vs_moving["p"]) == 320 and round(run_view.easy_then([{"activityType": {"typeKey": "running"}, "distance": 8000.0, "movingDuration": 2400.0,
                                                                         "averageHR": 140, "trainingEffectLabel": "BASE", "startTimeLocal": "2026-10-20 07:00:00"}] * 3)["p"]) == 300,
      str(elapsed_vs_moving))

# -- units, the Coach, the numbers and the reads ------------------------------------------------------

print("A person on miles")
mi = opened("sharpener_4x1km", miles=True).run()
sentences = {k: mi.get(k) for k in ("verdict", "insights", "compare", "stats", "planned_and_run", "share_text")}
sentences["effect"] = {"sub": mi["effect"]["sub"]}  # next.name is the workout's own name, as written
check("it says miles everywhere: no km in any sentence or tile, paces per mile",
      mi["unit"] == "mi" and mi["pace_unit"] == "/mi" and not re.search(r"\bkm\b|/km", " | ".join(words(sentences))), json.dumps(sentences)[:300])
check("the stat tiles: miles, a per-mile pace with its planned range", [t["l"] for t in mi["stats"]] == ["mi", "time", "/mi reps", "bpm reps"]
      and mi["stats"][0]["v"] == "5.4" and mi["stats"][2]["v"] == "6:10" and mi["stats"][2]["plan"] == "6:02–6:18 planned", str(mi["stats"]))
check("what was decided is the same in either unit: verdict, which insights, the comparison's direction, the alignment",
      mi["verdict"] == s1["verdict"] and [i["kind"] for i in mi["insights"]] == [i["kind"] for i in s1["insights"]]
      and (mi["compare"]["pace"], mi["compare"]["hr"]) == ("quicker", "lower") and mi["alignment"] == s1["alignment"]
      and [p["on"] for p in mi["chart"]["parts"]] == [p["on"] for p in s1["chart"]["parts"]], "")
check("the chart's caption and band are per mile too", mi["chart"]["band"]["text"] == "6:02–6:18" and "6:13" in mi["chart"]["caption"], str(mi["chart"]["band"]))

print("The Coach")
on = opened("sharpener_4x1km", coach=True).run()
check("with the Coach on there is a question to start it with, and nothing more of it",
      on.get("coach") == {"text": "How did my run on Tue 1 Dec (Sharpener 4 × 1 km) go against the plan?",
                          "context": {"activity_id": 5002, "date": "2026-12-01"}}, str(on.get("coach")))
check("and the coach's take on the run (run_take.py), never sent with the Coach off",
      on["take"].startswith("The pace held but cost more by the end: heart rate was 165 on rep 4, up from 156 on rep 1.") and "take" not in s1, str(on.get("take")))
check("the checked-in takes are this code's (tests/run_detail_test.py --write)", takes_of() == json.loads((FIXTURES / "takes.json").read_text()))
check("every number is the same with the Coach on or off", {k: v for k, v in on.items() if k not in ("coach", "take")} == s1)
os.environ["CHAT_API_KEY"] = "test-key"
try:
    coached = opened("sharpener_4x1km", coach=True)
    asked_for = coached.native(query="?detail=1&coach=1").json()["detail"]
    not_asked = coached.native().json()["detail"]
    wrong_one = opened("sharpener_4x1km").native(query="?detail=1&coach=1").json()["detail"]
finally:
    os.environ.pop("CHAT_API_KEY", None)
check("the phone gets the run's question only when it asks (?coach=1) and the person has the Coach; otherwise nothing of the Coach's",
      asked_for.get("coach") == on["coach"] and "coach" not in not_asked and "coach" not in wrong_one, str((asked_for.get("coach"), not_asked.get("coach"), wrong_one.get("coach"))))
check("and the numbers are the same either way", {k: v for k, v in asked_for.items() if k not in ("coach", "take")} == not_asked and asked_for["take"] == on["take"])

print("The phone app's endpoint")
nat = opened("sharpener_4x1km")
r = nat.native()
check("signed in with the same bearer, ?detail=1 answers {id, detail}", r.status_code == 200 and set(r.json()) == {"id", "detail"}
      and r.json()["id"] == "5002", r.text[:200])
check("and detail is the web app's answer to the letter", r.json()["detail"] == s1)
check("with the person's unit in a header", r.headers.get("x-daash-units") == "km" and r.headers.get("cache-control") == "no-store")
rm = opened("sharpener_4x1km", miles=True)
r2 = rm.native()
check("in miles it is sent miles", r2.headers.get("x-daash-units") == "mi" and r2.json()["detail"]["unit"] == "mi"
      and r2.json()["detail"]["stats"][2]["v"] == "6:10", r2.text[:200])
legacy = nat.native(query="")
check("without it the answer is the one the deployed app reads: the post-run view, not the detail",
      legacy.status_code == 200 and "detail" not in legacy.json() and legacy.json().get("id") == "5002" and legacy.json().get("series"),
      legacy.text[:200])
check("and a coach debrief is still only asked for with ?coach=1 (the new app never does)", "coach" not in legacy.json())
r = nat.native(9999)
check("an activity Garmin doesn't have is a 404", r.status_code in (404, 502), r.text[:200])
check("a made-up id is a 404", nat.native("nope").status_code == 404)

print("Race results: three worlds through the real route")
race_expected = {n: json.loads((FIXTURES / f"{n}.expected.json").read_text()) for n in RACES}
race_answers = {n: payload_of(n) for n in RACES}
for n in RACES:
    check(f"{n}: the answer is the checked-in one", race_answers[n] == race_expected[n],
          [k for k in set(race_answers[n]) | set(race_expected[n]) if race_answers[n].get(k) != race_expected[n].get(k)])
    check(f"{n}: nothing reads as NaN, undefined, None or 0:00", sensible(race_answers[n]))
    check(f"{n}: no exclamation marks, no 'AI', no causes for the body",
          not any("!" in w or re.search(r"\bAI\b|because of|due to", w) for w in words(readable(race_answers[n]))))
b, g0, bl = (race_answers[n] for n in RACES)
check("Battersea with a 1:25 goal: the headline is the verdict and the share line",
      b["verdict"] == b["race"]["headline"] == b["share_text"]
      == "Battersea Half done in 1:21:33, 3:27 under your 1:25 goal and a negative split.", b["verdict"])
check("its race block: signals, a goal of 1:25 beaten by 3:27, 22 goal-pace rows", b["race"]["signals"] == ["event_type", "plan"]
      and b["race"]["goal"]["goal_time"] == "1:25" and b["race"]["goal"]["actual_time"] == "1:21:33"
      and b["race"]["goal"]["time_delta"] == "3:27 under goal" and len(b["race"]["rows"]) == 22
      and b["race"]["beat_goal"] is True and b["race"]["has_goal"] is True, b["race"].get("goal"))
check("the halves: 3:54 then 3:45 and heart rate 158 to 184 in the story",
      (b["race"]["story"]["first_half"], b["race"]["story"]["second_half"]) == ("3:54", "3:45")
      and "158 to 184 bpm" in b["race"]["story"]["text"], b["race"]["story"])
check("the race is a race on the screen: a kind of race, and the Coach question names it",
      b["type"] == "race" and "Battersea Half" in unquote(b["ask"]["claude"]) and "recover" in unquote(b["ask"]["claude"]), (b.get("type"), b["ask"]["claude"]))
check("no goal: a congratulation with the pace, no goal block, no rows, no goal words",
      g0["race"]["has_goal"] is False and g0["race"]["beat_goal"] is False and "goal" not in g0["race"] and "rows" not in g0["race"]
      and not re.search(r"goal|\bPB\b", g0["race"]["headline"] + g0["race"]["story"]["text"]), g0["race"])
check("a blow-up is told kindly: no blame, no exclamation, the numbers and what usually helps",
      bl["race"]["story"]["kind"] == "fade" and not re.search(r"!|blew|collapse|mistake|fail", json.dumps(bl["race"]), re.I)
      and "Starting a touch easier" in bl["race"]["story"]["text"], bl["race"]["story"])
check("the plan alone is enough: no event type, still a race with the goal",
      (lambda a: a["race"]["signals"] == ["plan"] and a["race"]["has_goal"] and a["type"] == "race")(
          opened("race_battersea_half", tweak=lambda d: d["activities"][0].pop("eventType")).run()))
check("a race tag on a run with no plan: a race, no goal",
      (lambda a: a["race"]["signals"] == ["event_type"] and not a["race"]["has_goal"])(
          opened("race_no_goal", tweak=lambda d: d["activities"][0].update(activityName="Sunday long")).run()))
check("a PB only when Garmin's record names this run",
      "new half marathon PB" in opened("race_battersea_half", tweak=lambda d: d.update(records=[
          {"typeId": 5, "activityType": "running", "value": 4893.0, "activityId": 7001}])).run()["race"]["headline"]
      and "PB" not in opened("race_battersea_half", tweak=lambda d: d.update(records=[
          {"typeId": 5, "activityType": "running", "value": 4000.0, "activityId": 5555}])).run()["race"]["headline"])
mb = opened("race_battersea_half", miles=True).run()["race"]
check("in miles: paces per mile, no km anywhere in the race card, the same 3:27 under goal",
      "/mi" in json.dumps(mb) and "km" not in json.dumps(mb) and mb["goal"]["time_delta"] == "3:27 under goal"
      and mb["rows_unit"] == "mi", mb["headline"])
nr = opened("easy_run").run()
check("a run that is not a race has no race block and keeps the checked-in verdict", "race" not in nr and nr["type"] != "race", nr.get("type"))
rn = opened("race_battersea_half").native()
check("the phone app's detail carries the same race block", rn.status_code == 200 and rn.json()["detail"]["race"] == b["race"], rn.text[:200])

print("a treadmill run corrected in Garmin (Dec 26)")


def treadmill(metres=None, kind="treadmill_running"):
    """The easy run on a treadmill: Garmin's total corrected to metres, its laps and recording as the watch measured."""
    def tweak(d):
        a = next(a for a in d["activities"] if a["activityId"] == d["run"])
        a["activityType"] = {**a["activityType"], "typeKey": kind}
        if metres:
            a["distance"] = metres
    return tweak


def tile(answer, label):
    return next((s["v"] for s in answer["stats"] if s["l"] == label), None)


as_measured = opened("easy_run", tweak=treadmill()).run()
w = opened("easy_run", tweak=treadmill(8800.0))
fixed = w.run()
secs = as_measured["seconds"]
check("not corrected: the laps' own distance", tile(as_measured, "km") == "8.0", as_measured["stats"])
check("corrected: the distance and pace are Garmin's total, over the same time and heart rate",
      tile(fixed, "km") == "8.8" and tile(fixed, "/km avg") == analysis.pace(secs / 8.8)
      and fixed["seconds"] == secs and tile(fixed, "bpm avg") == tile(as_measured, "bpm avg"), fixed["stats"])
check("corrected: the kilometres add up to it, each its own pace, in the same total time",
      len(fixed["splits"]) == 9 and fixed["splits"][-1]["km"] == "0.8"
      and sum(s["seconds"] for s in fixed["splits"]) == secs, fixed["splits"])
check("corrected: the comparison with a month ago is made at the corrected pace",
      analysis.pace(secs / 8.8) in fixed["easy_trend"]["text"] and fixed["easy_trend"] != as_measured["easy_trend"], fixed["easy_trend"])
kept = w.garmin.acts[w.data["run"]]["laps"]
check("Garmin's own answers are left as they were, and a second look says the same",
      sum(l["distance"] for l in kept) == 8000.0 and w.run()["stats"] == fixed["stats"])
nd = w.native()
check("the phone app's run says the same", nd.json()["detail"]["stats"] == fixed["stats"], nd.text[:200])
mi = opened("easy_run", tweak=treadmill(8800.0), miles=True).run()
check("in miles: the corrected distance and pace too, and the miles add up to it",
      tile(mi, "mi") == "5.5" and tile(mi, "/mi avg") == analysis.pace(secs / 8.8 * units.KM_PER_MI)
      and len(mi["splits"]) == 6 and mi["splits"][-1]["km"] == "0.5"
      and sum(s["seconds"] for s in mi["splits"]) == secs, (mi["stats"], mi["splits"]))
check("an outdoor run is never rescaled",
      tile(opened("easy_run", tweak=treadmill(8800.0, "running")).run(), "km") == "8.0")
check("a total too far from the laps to be a correction is left alone",
      tile(opened("easy_run", tweak=treadmill(20000.0)).run(), "km") == "8.0")
w = opened("easy_run", tweak=treadmill(8800.0))
today_line = w.client.get("/app/api/today", headers=w.auth).json().get("done_today") or {}
check("Today's line has the corrected distance", "8.8 km" in str(today_line.get("line")), today_line)
connected = session_mod.GarminSession()
connected._client = w.garmin
bound = session_mod.use_session(connected)
told = asyncio.run(server_mod._activity_details(w.data["run"]))
session_mod._current_session.reset(bound)
check("what Claude and the Coach read agrees with itself: the total, the laps and the reps",
      told["summary"]["distance_km"] == 8.8 and abs(sum(l["distance_km"] for l in told["splits"]) - 8.8) < 0.05
      and told.get("reps", {}).get("total_km", 8.8) == 8.8, {k: told.get(k) for k in ("summary", "reps", "splits")})
raw = {"lapDTOs": [{"distance": 1000.0, "duration": 300.0, "averageSpeed": 3.33}]}
check("a run known by its list distance: scaled without a position, left alone with one",
      calibrated.listed_laps(raw, 1.1)["lapDTOs"][0]["distance"] == 1100.0
      and calibrated.listed_laps({"lapDTOs": [{**raw["lapDTOs"][0], "startLatitude": 51.5}]}, 1.1)["lapDTOs"][0]["distance"] == 1000.0
      and raw["lapDTOs"][0]["distance"] == 1000.0)
check("a session saved as several recordings: its main run's own distance, not the total",
      calibrated.row_km({"activity_id": 1, "actual_km": 10.0, "match": {"runs": [
          {"activity_id": 1, "km": 8.0}, {"activity_id": 2, "km": 2.0}]}}) == 8.0)

print("a run well short of its session (Dec 26)")


def planned_longer(km, name=None):
    """The easy run's session made km long: the run is still 8 km."""
    def tweak(d):
        w = d["workouts"]["103"]
        steps = [s for seg in w["workoutSegments"] for s in seg["workoutSteps"]]
        assert len(steps) == 1
        steps[0]["endConditionValue"] = km * 1000.0
        w["workoutName"] = name or f"Easy run {km:g} km"
        w.pop("estimatedDistanceInMeters", None)
        w["estimatedDurationInSecs"] = round(km * 330)
        for c in d["calendar"]:
            c["title"] = w["workoutName"]
    return tweak


os.environ["GARMIN_MCP_MATCH_V2"] = "all"
w = opened("easy_run", tweak=planned_longer(12))
sh = w.run()
check("8 of 12 km: the answer says so, and that it was heart rate that was on target; it still counts as done",
      sh["effect"].get("short") == {"text": "8 of 12 km", "on": "Heart rate on target"} and sh["effect"]["head"] == "Counts as done",
      sh["effect"])
check("the phone app's answer says the same", w.native().json()["detail"]["effect"].get("short") == sh["effect"]["short"])
mi = opened("easy_run", tweak=planned_longer(12), miles=True)
check("in miles, on the web and the phone", mi.run()["effect"]["short"]["text"] == "5 of 7.5 mi"
      and mi.native().json()["detail"]["effect"]["short"]["text"] == "5 of 7.5 mi", mi.run()["effect"])
check("a run of the whole session, or near it, says nothing about its length",
      "short" not in opened("easy_run").run()["effect"] and "short" not in opened("easy_run", tweak=planned_longer(9)).run()["effect"])
os.environ.pop("GARMIN_MCP_MATCH_V2")

print("Garmin reads: no more than the web app's own")
w = opened("sharpener_4x1km")
w.garmin.reads.clear()
w.run()
asked = sorted(n for n, _ in w.garmin.reads)
check("a cold run opens with the web app's four reads, one workout read each for this run, the next session and the one earlier session, and its laps: as main did",
      asked.count("get_activity") == 1 and asked.count("get_activity_splits") == 2 and asked.count("get_activity_details") == 1
      and not any(n == "get_activity_hr_in_timezones" for n in asked) and asked.count("get_workout_by_id") <= 3, str(asked))
w.garmin.reads.clear()
w.run()
check("opening it again asks Garmin for nothing", [n for n, _ in w.garmin.reads if n != "get_activity_gear"] == [], str(w.garmin.reads))
w.garmin.reads.clear()
w.native()
check("the phone app's detail costs nothing more than the web app's", [n for n, _ in w.garmin.reads if n != "get_activity_gear"] == [], str(w.garmin.reads))

print()
for t in _travel:
    t.stop()
if failures:
    print(f"{len(failures)} failed: " + "; ".join(failures))
    sys.exit(1)
print("all checks passed")
