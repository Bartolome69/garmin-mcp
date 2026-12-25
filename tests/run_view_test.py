"""The run screen after a run: the chart of the session as planned and as run,
and the lines on what it shows (Nov 11). Checked against two of Bart's real
runs: the Sub-T 3 x 3 km of 28 Oct and the 10 km easy + strides of 11 Nov.

Run: .venv/bin/python tests/run_view_test.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import analysis, run_view  # noqa: E402

FAILED: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


def lap(m, s, hr, mark="active"):
    return {"distance": m, "duration": s, "averageHR": hr, "intensityType": mark.upper()}


def step(order, key, cond, value=None, target=None):
    out = {"type": "ExecutableStepDTO", "stepOrder": order, "stepType": {"stepTypeKey": key},
           "endCondition": {"conditionTypeKey": cond}}
    if value is not None:
        out["endConditionValue"] = value
    return {**out, **(target or {})}


PACE = {"targetType": {"workoutTargetTypeKey": "pace.zone"}, "targetValueOne": 1000 / 238, "targetValueTwo": 1000 / 248}
HR = {"targetType": {"workoutTargetTypeKey": "heart.rate.zone"}, "targetValueOne": 120, "targetValueTwo": 145}

THRESHOLD = {"workoutSegments": [{"workoutSteps": [
    step(1, "warmup", "distance", 3000),
    {"type": "RepeatGroupDTO", "stepOrder": 2, "numberOfIterations": 3, "workoutSteps": [
        step(1, "interval", "distance", 3000, PACE), step(2, "recovery", "time", 90)]},
    step(3, "cooldown", "lap.button")]}]}
THRESHOLD_LAPS = {"lapDTOs": [lap(3000, 928, 122, "warmup"), lap(3000, 728, 157, "interval"), lap(240, 90, 149, "recovery"),
                              lap(3000, 730, 163, "interval"), lap(240, 90, 148, "recovery"), lap(3000, 731, 163, "interval"),
                              lap(300, 90, 133, "recovery"), lap(1350, 410, 145, "cooldown")]}

EASY = {"workoutSegments": [{"workoutSteps": [
    step(1, "interval", "distance", 9500, HR),
    {"type": "RepeatGroupDTO", "stepOrder": 2, "numberOfIterations": 6, "workoutSteps": [
        step(1, "interval", "time", 20), step(2, "recovery", "lap.button")]}]}]}
RUN = [(1000, 320, 111), (1000, 303, 121), (1000, 293, 124), (1000, 296, 129), (1000, 295, 127),
       (1000, 294, 132), (1000, 292, 133), (1000, 293, 132), (930, 277, 130),
       (101.5, 20, 141, 190, 62, 140), (90.9, 20, 133, 130, 44, 136), (90.5, 20, 129, 120, 43, 136),
       (102.0, 20, 134, 150, 53, 141), (75.8, 20, 135, 120, 38, 135), (93.9, 20, 133, 10, 4, 145)]
EASY_LAPS = []
for r in RUN:
    EASY_LAPS.append(lap(r[0], r[1], r[2]))
    if len(r) > 3:
        EASY_LAPS.append(lap(r[3], r[4], r[5], "recovery"))

print("A threshold session: its reps against their target")
t = analysis.analyse(THRESHOLD, THRESHOLD_LAPS, "threshold", story=True)
c = t.get("chart") or {}
check("drawn step by step, with the reps' shared target", c.get("mode") == "steps"
      and {k: c["band"][k] for k in ("kind", "lo", "hi", "text")} == {"kind": "pace", "lo": 238, "hi": 248, "text": "3:58–4:08"}
      and (c["band"]["top"], c["band"]["bottom"], c.get("floor")) == (0.2267, 0.52, 1.0), str(c.get("band")))
check("warm-up, three reps, the jogs and the cool-down, in order",
      [p["k"] for p in c.get("parts", [])] == ["easy", "work", "rec", "work", "rec", "work", "rec", "easy"],
      str([p["k"] for p in c.get("parts", [])]))
check("each rep marked on target", [p.get("on") for p in c["parts"] if p["k"] == "work"] == [True, True, True])
check("the caption says so, with each rep's pace", c.get("caption") == "All three reps inside the target: 4:03, 4:03 and 4:04.",
      c.get("caption"))
check("only rep insights that apply (1 Dec): heart rate 157, 163, 163 is 3 above the earlier reps (no drift), 4:03 to 4:04 is even",
      [i["kind"] for i in t.get("insights") or []] == ["evenness"], str(t.get("insights")))
check("compared on its reps", t.get("figures", {}).get("reps") == 3 and t["figures"]["km"] == 9.0 and t["figures"]["hr"] == 161,
      str(t.get("figures")))

print("A rep off target")
slow = {"lapDTOs": [dict(x) for x in THRESHOLD_LAPS["lapDTOs"]]}
slow["lapDTOs"][5]["duration"] = 765  # rep 3 at 4:15
t2 = analysis.analyse(THRESHOLD, slow, "threshold", story=True)
check("the caption counts it out", (t2["chart"].get("caption") or "").startswith("Two of three reps inside the target"),
      t2["chart"].get("caption"))

print("An easy run with strides: km by km, heart rate against its target")
e = analysis.analyse(EASY, {"lapDTOs": EASY_LAPS}, "easy", story=True)
c = e.get("chart") or {}
kms = [p for p in c.get("parts", []) if p["k"] == "km"]
strides_drawn = [p for p in c.get("parts", []) if p["k"] == "stride"]
check("km by km over the whole run (Nov 24), the six strides drawn over it", c.get("mode") == "km" and len(kms) == 11
      and len(strides_drawn) == 6 and c.get("strides") == "6 \u00d7 strides", str(c.get("mode")))
check("each stride where it happened: after the 8.9 km easy part, in order",
      all(8.9 < p["at"] <= 10.2 for p in strides_drawn) and [p["at"] for p in strides_drawn] == sorted(p["at"] for p in strides_drawn),
      str([p["at"] for p in strides_drawn]))
check("the heart-rate target is the band", c.get("band", {}).get("text") == "120–145")
check("the verdict is the effort across the whole run; under the range is fine on an easy day",
      e["verdict"] == "Stayed easy all the way. HR 111\u2060\u2013\u2060137, never above your 120\u2060\u2013\u2060145 easy range." and not c.get("caption"),
      e["verdict"])
check("no rep insights for strides: they are an add-on, not reps", not e.get("insights"), str(e.get("insights")))
check("compared on the run, strides left out", e.get("figures", {}).get("km") == 8.9 and e["figures"].get("hr") == 126
      and not e["figures"].get("reps") and e["figures"].get("steady", {}).get("km") == 8.9, str(e.get("figures")))

print("A cap alone (Nov 17): written as 60-140, read as up to 140")
CAP = {"targetType": {"workoutTargetTypeKey": "heart.rate.zone"}, "targetValueOne": 60, "targetValueTwo": 140}
EASY_CAP = {"workoutSegments": [{"workoutSteps": [
    step(1, "interval", "distance", 9500, CAP),
    {"type": "RepeatGroupDTO", "stepOrder": 2, "numberOfIterations": 6, "workoutSteps": [
        step(1, "interval", "time", 20), step(2, "recovery", "lap.button")]}]}]}
capped_run = analysis.analyse(EASY_CAP, {"lapDTOs": EASY_LAPS}, "easy", story=True)
capped = capped_run.get("chart") or {}
check("the band reads up to 140, not 60-140", capped.get("band", {}).get("text") == "up to 140", str(capped.get("band")))
check("and the verdict says it stayed under, with no floor to climb into",
      capped_run["verdict"] == "Stayed easy all the way. HR 111\u2060\u2013\u2060137, under your 140 cap.", capped_run["verdict"])

print("Nothing made up")
plain = analysis.analyse(None, THRESHOLD_LAPS, "threshold", story=True)
check("a hard session whose laps aren't matched to a workout gets no lines", not plain.get("insights"), str(plain.get("insights")))
check("but still its km chart", (plain.get("chart") or {}).get("mode") == "km")
check("the screen without story has none of it", "chart" not in analysis.analyse(THRESHOLD, THRESHOLD_LAPS, "threshold"))

print("A long run with a half-marathon-pace finish (Bart's of 14 Nov)")
HM = {"targetType": {"workoutTargetTypeKey": "pace.zone"}, "targetValueOne": 1000 / 226, "targetValueTwo": 1000 / 236}
LONG_HR = {"targetType": {"workoutTargetTypeKey": "heart.rate.zone"}, "targetValueOne": 125, "targetValueTwo": 148}
LONG = {"workoutSegments": [{"workoutSteps": [
    step(1, "interval", "distance", 16000, LONG_HR), step(2, "interval", "distance", 3000, HM),
    step(3, "cooldown", "distance", 1000)]}]}
LONG_LAPS = {"lapDTOs": [lap(16000, 4720, 138, "interval"), lap(3000, 693, 173, "interval"),
                         lap(1000, 295, 146, "cooldown"), lap(800, 242, 151)]}
lr = analysis.analyse(LONG, LONG_LAPS, "long", story=True)
rows = lr.get("planned_and_run") or []
check("the table marks the 3 km as the quicker stretch, not the 16 km",
      [bool(r.get("quick")) for r in rows][:3] == [False, True, False], str([(r.get("kind"), r.get("quick")) for r in rows]))
f = lr.get("figures") or {}
check("compared on its quicker stretch, with its steady 16 km kept apart",
      f.get("part") and f.get("km") == 3.0 and f.get("hr") == 173 and round(f["p"]) == 231
      and f.get("steady", {}).get("km") == 16.0 and f["steady"].get("hr") == 138, str(f))
splits = [{"km": str(i + 1), "seconds": 295, "pace": "4:55", "hr": 138} for i in range(16)] + \
         [{"km": str(17 + i), "seconds": 231, "pace": "3:51", "hr": 172} for i in range(3)] + \
         [{"km": "20", "seconds": 295, "pace": "4:55", "hr": 146}, {"km": "0.8", "partial": True, "seconds": 242, "pace": "5:02", "hr": 151}]
pairs = analysis._paired(analysis.planned_steps(LONG), analysis._laps(LONG_LAPS))[0]
check("its planned half-marathon-pace finish is never called effort above easy",
      not lr["verdict"].startswith(("Effort", "Stayed", "Easy effort")), lr["verdict"])

print("Against the last one")
line = run_view.last_time({"part": True, "km": 3.0, "p": 231, "hr": 173}, {"part": True, "km": 3.0, "p": 235, "hr": 175}, "31 Oct")
check("a long run's quicker stretch against the last one's, in one sentence",
      line and line["text"] == "3:51 at 173 bpm vs 3:55 at 175 on 31 Oct: quicker for a lower heart rate"
      and line["basis"] == "quicker stretch", str(line))
check("a whole run isn't compared: route and weather move it more than fitness",
      run_view.last_time({"km": 8.9, "p": 298, "hr": 126}, {"km": 11.4, "p": 305, "hr": 131}, "7 Nov") is None)
check("nor a quicker stretch with a whole run",
      run_view.last_time({"part": True, "km": 3, "p": 231, "hr": 173}, {"km": 18, "p": 290, "hr": 140}, "1 Nov") is None)

print("Easy running against a month ago")
def act(km, pace_s, hr, label="AEROBIC_BASE", key="running", day="2026-10-10"):
    return {"activityType": {"typeKey": key}, "distance": km * 1000, "movingDuration": km * pace_s, "averageHR": hr,
            "trainingEffectLabel": label, "startTimeLocal": day + " 07:00:00"}
then = run_view.easy_then([act(8, 305, 140), act(10, 300, 139, day="2026-10-04"), act(6, 310, 141),
                           act(8, 240, 165, label="LACTATE_THRESHOLD"), act(3, 300, 135), act(10, 300, 138, key="treadmill_running")])
check("only easy outdoor runs of 4 km or more, as Garmin read them", then and then["runs"] == 3 and then["km"] == 24, str(then))
line = run_view.easy_trend({"km": 16.0, "p": 295, "hr": 138}, then, long_run=True)
check("quicker for a lower heart rate says so, with both sets of numbers",
      line and line["head"] == "Easy running is getting quicker."
      and line["text"] == "Your steady 16 km: 4:55 at 138 bpm. Your 3 easy runs 3 to 7 weeks ago averaged 5:04 at 140 bpm: "
      "9 s/km quicker, for a lower heart rate.", str(line))
level = run_view.easy_trend({"km": 10, "p": then["p"] - 2, "hr": then["hr"]}, then)
mixed = run_view.easy_trend({"km": 10, "p": then["p"] - 10, "hr": then["hr"] + 6}, then)
check("level says so too since 1 Dec, as one line (pace at heart rate against then)",
      level and level["direction"] == "level" and level["head"] == "Much the same as your easy runs a month ago." and level["text"].endswith("at 140 bpm, so this run was much the same."),
      str(level))
check("quicker for a higher heart rate is mixed, and says both",
      mixed and mixed["direction"] == "mixed" and mixed["head"] == "Quicker than your easy runs a month ago, with a higher heart rate."
      and mixed["text"].endswith(", so this run was quicker, with a higher heart rate."), str(mixed))
slower = run_view.easy_trend({"km": 8.5, "p": then["p"] + 16, "hr": then["hr"] - 7}, then)
check("slower for a lower heart rate names what it is measured against",
      slower and slower["head"] == "Slower than your easy runs a month ago, with a lower heart rate.", str(slower))
check("slower at the same heart rate is said too",
      (run_view.easy_trend({"km": 10, "p": then["p"] + 8, "hr": then["hr"]}, then) or {}).get("head")
      == "Slower than your easy runs a month ago, at the same heart rate.")
check("the same pace for a lower heart rate names both, and what it is measured against",
      (run_view.easy_trend({"km": 10, "p": then["p"], "hr": then["hr"] - 5}, then) or {}).get("head")
      == "The same pace as your easy runs a month ago, with a lower heart rate.")
check("fewer than three easy runs then says nothing", run_view.easy_then([act(8, 305, 140), act(8, 300, 139)]) is None)
check("a short easy run today says nothing", run_view.easy_trend({"km": 3, "p": 280, "hr": 130}, then) is None)

line = run_view.last_time({"reps": 3, "km": 9.0, "p": 243.2, "hr": 161}, {"reps": 8, "km": 8.0, "p": 244, "hr": 159}, "22 Oct")
check("reps against reps, both figures said: 4:03 against 4:04 is a second, so much the same pace; heart rate 2 up reads higher",
      line and line["text"] == "4:03 at 161 bpm vs 4:04 at 159 on 22 Oct: the same pace with a higher heart rate"
      and line["this"] == {"pace": "4:03", "hr": 161, "km": 9.0, "reps": 3}
      and line["before"] == {"pace": "4:04", "hr": 159, "km": 8.0, "reps": 8} and line["basis"] == "reps", str(line))
check("reps aren't compared with a whole run", run_view.last_time({"reps": 3, "km": 9, "p": 243, "hr": 161},
                                                                  {"km": 10, "p": 300, "hr": 130}, "1 Nov") is None)

# -- Nov 22: a 12 km easy run taken on to 14.2 km, Bart's of that day, 15 km laps --------------
print("a run longer than its plan")
EASY12 = {"workoutSegments": [{"workoutSteps": [step(1, "interval", "distance", 12000, HR)]}]}
KM_S = [305, 310, 311, 316, 314, 306, 303, 303, 286, 302, 292, 291, 286, 264, 45]
KM_HR = [120, 126, 133, 136, 136, 134, 138, 135, 143, 144, 144, 147, 144, 149, 159]
ON = {"lapDTOs": [lap(1000 if i < 14 else 160, sec, hr, "interval") for i, (sec, hr) in enumerate(zip(KM_S, KM_HR))]}
r = analysis.analyse(EASY12, ON, "easy", None, story=True)
rows = r.get("planned_and_run") or []
check("the 12 km step takes its own 12 km laps, not the 2.2 km run after it",
      [x["label"] for x in rows] == ["Run", "Ran on"] and rows[0]["hr"] == 136 and rows[0]["pace"] == "5:03"
      and rows[1]["note"] == "2.2 km after the workout", str(rows))
check("the extra is said from the rounded figures, so they add up",
      r.get("extra") == {"planned_km": 12.0, "ran_km": 14.2, "extra_km": 2.2}, str(r.get("extra")))
check("the verdict is the effort, not the extra the header says (Nov 24): over 145 for more than a tenth",
      r["verdict"] == "Effort went above easy from km 12: heart rate over 145 for about 14% of the run.", r["verdict"])
check("under the numbers only the easy range, not the planned distance again",
      [x.get("plan") for x in r["stats"]] == [None, None, None, "120\u2013145 easy range"], str(r["stats"]))
c = r.get("chart") or {}
check("the chart marks where the plan ended, after the 12th km bar, and ends at 14.2",
      c.get("plan_ends") == 12 and c.get("total_km") == 14.2, str({k: v for k, v in c.items() if k != "parts"}))
check("and no caption repeating the verdict", not c.get("caption"), str(c.get("caption")))

near = {"lapDTOs": [lap(1000, 305, 130, "interval") for _ in range(12)] + [lap(300, 90, 132, "interval")]}
r = analysis.analyse(EASY12, near, "easy", None, story=True)
check("300 m past the plan isn't extra: no line, no marker, the old verdict",
      not r.get("extra") and "plan_ends" not in (r.get("chart") or {}) and not r["verdict"].startswith("Ran "), r["verdict"])
check("but its axis still ends at the whole distance", (r.get("chart") or {}).get("total_km") == 12.3)
check("the planned distance isn't under the km on any run", r["stats"][0].get("plan") is None)

flat = {"lapDTOs": [lap(1000, 300, 150, "interval") for _ in range(14)]}
r = analysis.analyse(EASY12, flat, "easy", None, story=True)
check("over the range the whole way says so plainly",
      r["verdict"] == "Effort ran above easy the whole way: heart rate over 145 from the start.", r["verdict"])
calm = {"lapDTOs": [lap(1000, 300, 130, "interval") for _ in range(14)]}
r = analysis.analyse(EASY12, calm, "easy", None, story=True)
check("inside the range the whole way says so, one figure when it never moved",
      r["verdict"] == "Easy effort held all the way. HR 130, inside your easy range.", r["verdict"])

untargeted = {"workoutSegments": [{"workoutSteps": [step(1, "interval", "distance", 12000)]}]}
r = analysis.analyse(untargeted, calm, "easy", None, story=True)
check("a plan with no target gives the averages instead",
      r["verdict"] == "Ran 2 km longer than planned. Averaged 5:00 /km at 130 bpm." and r["stats"][3].get("plan") is None, r["verdict"])

r = analysis.analyse(None, ON, "easy", None, story=True)
check("a run with no workout has no plan to compare: no extra, nothing planned under the numbers",
      not r.get("extra") and not any(x.get("plan") for x in r["stats"]), str(r["stats"]))

r = analysis.analyse(THRESHOLD, THRESHOLD_LAPS, "sub", None, story=True)
check("a session with a lap-button step has no planned distance to compare against", not r.get("extra"))
check("its reps' pace target shows under their pace", r["stats"][2].get("plan") == "3:58\u20134:08 planned", str(r["stats"]))

# -- Nov 24: strides found from the laps, the effort verdict, "planned" said once ------------
print("Bart's run of 24 Nov: 8 km easy + strides, run to 10.4 km, the strides lapped by hand")
PLAN_24 = {"workoutSegments": [{"workoutSteps": [
    step(1, "interval", "distance", 7500, HR),
    {"type": "RepeatGroupDTO", "stepOrder": 2, "numberOfIterations": 6, "workoutSteps": [
        step(1, "interval", "time", 20), step(2, "recovery", "lap.button")]}]}]}
LAPS_24 = {"lapDTOs": [lap(m, t, h, "interval") for m, t, h in (
    (1000, 319, 110), (1000, 313, 118), (1000, 309, 120), (1000, 309, 122), (1000, 304, 125), (1000, 304, 122),
    (1000, 299, 127), (1000, 303, 127), (1000, 305, 130), (140, 43, 117), (80, 18, 117), (140, 47, 133),
    (100, 22, 130), (90, 33, 133), (100, 23, 138), (90, 33, 145), (10, 19, 138), (210, 52, 125), (40, 29, 130),
    (110, 24, 132), (50, 38, 142), (100, 20, 124), (40, 33, 132), (120, 27, 122), (1, 1, 136))]}
r = analysis.analyse(PLAN_24, LAPS_24, "easy", None, story=True)
c = r.get("chart") or {}
found = [p for p in c.get("parts", []) if p["k"] == "stride"]
check("six strides found from the hand-pressed laps: short, and clearly quicker than the run",
      len(found) == 6 and c.get("strides") == "6 \u00d7 strides", str([(p["at"], p["p"], p["s"]) for p in found]))
check("each drawn where it happened, between km 9.1 and 10.4", all(9.1 < p["at"] < 10.4 for p in found), str([p["at"] for p in found]))
check("the jogs between them aren't strides, nor a 52 s lap at 4:10", not any(p["s"] in (52, 33, 38, 29) for p in found))
check("the extra is the whole run against the plan, strides and all", r.get("extra", {}).get("extra_km") == 2.5, str(r.get("extra")))
check("the chart still marks the plan's end and runs to 10.4 km", c.get("plan_ends") == 8 and c.get("total_km") == 10.4,
      str({k: v for k, v in c.items() if k != "parts"}))
check("the verdict is about effort the whole way, not the distance",
      r["verdict"] == "Stayed easy all the way. HR 110\u2060\u2013\u2060132, never above your 120\u2060\u2013\u2060145 easy range.", r["verdict"])
check("under the numbers: no planned km, the heart rate as the easy range",
      [x.get("plan") for x in r["stats"]] == [None, None, None, "120\u2013145 easy range"], str(r["stats"]))

print("Over the range only briefly isn't flagged; one quick lap isn't strides")
brief = {"lapDTOs": [lap(1000, 300, 130, "interval") for _ in range(10)] + [lap(1000, 290, 150, "interval")]}
r = analysis.analyse(EASY12, brief, "easy", None, story=True)
check("one km of eleven over 145 reads as easy, only briefly over",
      r["verdict"] == "Easy effort held all the way. HR 130\u2060\u2013\u2060150, only briefly over 145.", r["verdict"])
kick = {"lapDTOs": [lap(1000, 300, 130, "interval") for _ in range(8)] + [lap(150, 33, 150, "interval")]}
r = analysis.analyse(None, kick, "easy", None, story=True)
check("a finishing kick in its own lap, with no strides planned, isn't drawn as strides",
      not any(p["k"] == "stride" for p in (r.get("chart") or {}).get("parts", [])))
none = {"lapDTOs": [lap(1000, 300, 130, "interval") for _ in range(9)]}
r = analysis.analyse(PLAN_24, none, "easy", None, story=True)
check("strides planned but none found: a quiet note, not an error",
      (r.get("chart") or {}).get("caption") == "Strides not detected \u2013 lap the watch for each one next time.",
      str((r.get("chart") or {}).get("caption")))

print("Shorter than planned, and no plan at all")
short = {"lapDTOs": [lap(1000, 305, 132, "interval") for _ in range(9)] + [lap(100, 31, 133, "interval")]}
r = analysis.analyse(EASY12, short, "easy", None, story=True)
check("9.1 km of a planned 12: no extra, no plan line, the effort verdict",
      not r.get("extra") and "plan_ends" not in (r.get("chart") or {})
      and r["verdict"] == "Easy effort held all the way. HR 132, inside your easy range.", r["verdict"])
r = analysis.analyse(None, ON, "easy", None, story=True)
check("a run with no plan keeps its plain verdict: there's no range to judge it by",
      not r["verdict"].startswith(("Effort", "Stayed", "Easy effort")) and not (r.get("chart") or {}).get("band"), r["verdict"])

print("The run screen for a person on miles (Nov 30)")
import json  # noqa: E402
from garmin_mcp import units  # noqa: E402

for label, args in (("a threshold session", (THRESHOLD, THRESHOLD_LAPS, "threshold")),
                    ("an easy run with strides", (EASY, {"lapDTOs": EASY_LAPS}, "easy"))):
    in_km = analysis.analyse(*args, story=True)
    token = units.use(True)
    try:
        in_mi = analysis.analyse(*args, story=True)
    finally:
        units.reset(token)
    again = analysis.analyse(*args, story=True)
    check(f"{label}: the flag is reset, so the next run is in km again", again["km"] == in_km["km"] and again["stats"] == in_km["stats"])
    check(f"{label}: the distance is in miles", abs(in_mi["km"] - in_km["km"] / 1.609344) < 0.06 and in_mi["stats"][0]["l"] == "mi",
          f"{in_km['km']} -> {in_mi['km']}")
    pace_tile = next(t for t in in_mi["stats"] if t["l"].startswith("/mi"))
    km_tile = next(t for t in in_km["stats"] if t["l"].startswith("/km"))
    secs = lambda text: int(text.split(":")[0]) * 60 + int(text.split(":")[1])  # noqa: E731
    check(f"{label}: the pace tile is per mile, to the second", abs(secs(pace_tile["v"]) - secs(km_tile["v"]) * 1.609344) <= 1.5,
          f"{km_tile['v']} -> {pace_tile['v']}")
    check(f"{label}: the splits are by the mile, and their times still add up to the run's",
          len(in_mi["splits"]) < len(in_km["splits"])
          and sum(r["seconds"] for r in in_mi["splits"] if not r.get("rest") and not r.get("strides"))
          == sum(r["seconds"] for r in in_km["splits"] if not r.get("rest") and not r.get("strides")),
          f"{len(in_km['splits'])} km splits, {len(in_mi['splits'])} mile splits")
    first_mi = in_mi["splits"][0]
    check(f"{label}: a whole mile's pace is its time, since it is one mile", abs(secs(first_mi["pace"]) - first_mi["seconds"]) <= 1,
          str(first_mi))
    check(f"{label}: the chart's total is the run's distance in miles",
          in_mi["chart"].get("total_km") is None or abs(in_mi["chart"]["total_km"] - in_mi["km"]) < 0.06,
          str(in_mi["chart"].get("total_km")))
    # Easy or over is decided the same way. The line is then said from the mile splits, so it names a mile
    # and the heart-rate span of those bars, and it never says km.
    def decided(text: str) -> str:
        if text.startswith(("Stayed easy", "Easy effort")):
            return "easy"
        if "above easy" in text or text.startswith("Effort"):
            return "over"
        return text
    check(f"{label}: what was decided is the same in either unit (verdict, matching)",
          decided(in_mi["verdict"]) == decided(in_km["verdict"]) and in_mi.get("matched") == in_km.get("matched")
          and "km" not in in_mi["verdict"],
          f"{in_km['verdict']!r} -> {in_mi['verdict']!r}")
    check(f"{label}: nothing drawn still says per km",
          "/km" not in json.dumps({k: in_mi.get(k) for k in ("stats", "splits", "chart", "planned_and_run")}, ensure_ascii=False),
          json.dumps(in_mi["chart"], ensure_ascii=False)[:200])
rep_run = analysis.analyse(THRESHOLD, THRESHOLD_LAPS, "threshold", story=True)
token = units.use(True)
try:
    rep_mi = analysis.analyse(THRESHOLD, THRESHOLD_LAPS, "threshold", story=True)
finally:
    units.reset(token)
check("the reps' target band and caption are per mile too: 3:58-4:08 is 6:23-6:39",
      rep_mi["chart"]["band"]["text"] == "6:23\u20136:39" and rep_mi["chart"]["caption"] == "All three reps inside the target: 6:31, 6:32 and 6:32.",
      str(rep_mi["chart"]["band"]) + rep_mi["chart"]["caption"])
check("and in km they are as they were", rep_run["chart"]["band"]["text"] == "3:58\u20134:08")

print("The browser test's four runs are what this code answers")
import json  # noqa: E402
import run_screens  # noqa: E402
check("tests/fixtures/run_screens.json is up to date (python tests/run_screens.py rewrites it)",
      json.loads(run_screens.FIXTURE.read_text()) == json.loads(json.dumps(run_screens.screens(), ensure_ascii=False)))

check("tests/fixtures/run_screens_miles.json is up to date too",
      json.loads(run_screens.FIXTURE_MILES.read_text()) == json.loads(json.dumps(run_screens.screens_miles(), ensure_ascii=False)))

print()
if FAILED:
    print(f"{len(FAILED)} failed: " + "; ".join(FAILED))
    sys.exit(1)
print("all checks passed")
