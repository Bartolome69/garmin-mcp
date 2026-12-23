"""What each planned run is for: the right kind from the name, the note and the reps.

Run: .venv/bin/python tests/purpose_test.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import training_plan  # noqa: E402
from garmin_mcp.purpose import LABELS, WORDS, kind_of, label, purpose, why_none  # noqa: E402

FAILED: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


def step(kind: str, *, metres: float | None = None, secs: float | None = None, pace: float | None = None) -> dict:
    """One Garmin step; neither metres nor secs ends on the lap button. pace is s/km."""
    cond, value = ("distance", metres) if metres else ("time", secs) if secs else ("lap.button", None)
    out = {"stepType": {"stepTypeKey": kind}, "endCondition": {"conditionTypeKey": cond}, "endConditionValue": value}
    if pace:
        out |= {"targetType": {"workoutTargetTypeKey": "pace.zone"}, "targetValueOne": 1000 / pace, "targetValueTwo": 1000 / pace}
    return out


def workout(*steps: dict) -> dict:
    return {"sportType": {"sportTypeKey": "running"},
            "workoutSegments": [{"workoutSteps": [{**s, "stepOrder": i + 1} for i, s in enumerate(steps)]}]}


def reps(times: int, *steps: dict) -> dict:
    return {"type": "RepeatGroupDTO", "numberOfIterations": times,
            "workoutSteps": [{**s, "stepOrder": i + 1} for i, s in enumerate(steps)]}


def shape(*steps: dict):
    return training_plan.workout_shape(workout(*steps), timed=True)


print("by name")
for name, expected in {
    "12km easy": "easy", "7km club run easy": "easy", "10km recovery": "recovery", "4km shakeout + strides": "shakeout",
    "10km easy + strides": "strides", "10km easy + hill sprints": "hill_sprints", "MLR 16km": "medium_long",
    "Easy run/walk 30 min": "run_walk", "Easy 8 km hilly": "easy",
    "Long 23km easy": "long", "Long 26km w 12km MP": "long_fast", "Long run, last 9 km at marathon pace": "long_fast",
    "Long 19km w 4x2km Sub-T": "long_fast",
    "Sub-T 3x3km": "sub_threshold", "Sub threshold 5x6min": "sub_threshold", "Norwegian singles 10x1km": "sub_threshold",
    "Threshold 3x4km": "threshold", "Tempo 2 × 15 min": "threshold", "Lactate threshold 20 min": "threshold",
    "Marathon pace 3 × 5 km": "marathon_pace", "MP 16km w 10km MP": "marathon_pace",
    "Sharpener 4x1km HM": "race_pace", "Half marathon pace 3x3km": "race_pace",
    "Steady 10km": "steady", "Progression 12km": "progression",
    "VO2 5x1km": "vo2_max", "Hills 8x60s": "hills", "Fartlek 40 min": "fartlek", "Speed 10x200m": "speed",
    "8 x 200m": "speed", "10 × 400 m": "speed", "300s on the track": "speed", "5k pace 8x400m": "vo2_max", "VO2 10x400m": "vo2_max",
    "5k pace 5x1km": "vo2_max", "Cruise intervals": "threshold", "Medium long 16km": "medium_long", "Base run": "easy", "Aerobic 10km": "easy",
    "Parkrun": "race", "City Half": "race",
}.items():
    # Its steps say threshold: 1 km reps on short jogs.
    kind = training_plan.session_type(name, "running", "threshold" if name.startswith("Sharpener") else None)
    got = kind_of(name, kind)
    check(f"{name}: {expected}", got == expected, f"{kind} -> {got}")

print("by the note and the reps")
check("a threshold session whose note says sub-threshold", kind_of("3 x 3 km", "threshold", "Keep it sub-threshold.") == "sub_threshold")
check("and one whose note doesn't stays threshold", kind_of("Threshold 3 x 3 km", "threshold", "Keep the last rep as smooth as the first.") == "threshold")
strided = shape(step("interval", metres=9500), reps(6, step("interval", secs=20), step("recovery")))
check("strides ended by the lap button, not named", kind_of("Easy 10km", "easy", None, strided) == "strides", str(strided))
check("400s with full recoveries train speed",
      kind_of("Intervals 10 x 400 m", "intervals", None, shape(reps(10, step("interval", metres=400, pace=215), step("recovery", secs=180)))) == "speed")
check("and 2 minute reps with 3 minutes",
      kind_of("Intervals 6 x 2 min", "intervals", None, shape(reps(6, step("interval", secs=120), step("recovery", secs=180)))) == "speed")
check("400s with about equal rest are VO2 max work",
      kind_of("Intervals 10 x 400 m", "intervals", None, shape(reps(10, step("interval", metres=400, pace=215), step("recovery", secs=90)))) == "vo2_max")
check("200s in the name but short rests in the steps are VO2 max work",
      kind_of("12 x 200m", "intervals", None, shape(reps(12, step("interval", metres=200, pace=215), step("recovery", secs=30)))) == "vo2_max")
check("1 km reps are VO2 max work",
      kind_of("Intervals 5 x 1 km", "intervals", None, shape(reps(5, step("interval", metres=1000, pace=230), step("recovery", secs=180)))) == "vo2_max")
check("a long run with 2 x 3 km faster, not named",
      kind_of("Long 24km", "long", None, shape(step("interval", metres=15000), reps(2, step("interval", metres=3000, pace=250), step("recovery", secs=120)))) == "long_fast")
check("a long run with strides is still a long run",
      kind_of("Long 24km", "long", None, shape(step("interval", metres=22000), reps(6, step("interval", secs=20), step("recovery", secs=60)))) == "long")

print("what has none")
for name in ("Tuesday session", "Morning run", "10km", "Track Tuesday", "Intervals", "5 x 5 min", "10 x 800m", "10k pace 5x2km", "", None):
    check(f"a run nothing is known about: {name!r}", purpose(name, training_plan.session_type(name, "running")) is None)


def from_steps(name: str, *steps: dict) -> str | None:
    """The kind as the server gets it: the type from the name and the steps, then the purpose."""
    w = workout(*steps)
    kind = training_plan.session_type(name, "running", training_plan.workout_effort(w))
    return kind_of(name, kind, None, training_plan.workout_shape(w, timed=True))


warm, cool = step("warmup", metres=2000, pace=360), step("cooldown", metres=2000, pace=360)
block = step("interval", metres=8000, pace=250)
check("one fast block, no warm-up, vague title", from_steps("Tuesday session", block) is None)
check("the same block with a warm-up: threshold or marathon pace, nobody says", from_steps("Tuesday session", warm, block, cool) is None)
check("and it is threshold once the title says so", from_steps("Tempo 8km", warm, block, cool) == "threshold")
check("a plain run with no word for it", from_steps("Morning run", step("interval", metres=10000)) is None)
check("a vague title with strides in the steps", from_steps("10km", step("interval", metres=9500), reps(6, step("interval", secs=20), step("recovery", secs=60))) is None)
check("a vague title with long reps", from_steps("Tuesday session", reps(3, step("interval", metres=3000, pace=250), step("recovery", secs=120))) is None)
check("named easy, but with real faster running in it", from_steps("Easy 12km", step("interval", metres=6000, pace=360), step("interval", metres=6000, pace=250)) is None)
check("a vague title with 3 minute reps is VO2 max work", from_steps("Tuesday session", warm, reps(5, step("interval", secs=180, pace=230), step("recovery", secs=150)), cool) == "vo2_max")
lap = reps(8, step("interval", secs=60), step("recovery"))
check("short reps with unknown rests", from_steps("Tuesday intervals", lap) is None)
check("a track session of 10 minute reps isn't VO2 max", from_steps("Track", reps(3, step("interval", secs=600), step("recovery", secs=120))) is None)
check("a threshold ride", purpose("Sweet spot 3x10min", "threshold", sport="ride") is None)
check("strength, a swim, anything else", all(purpose("x", k) is None for k in ("strength", "swim", "ride", "other", "rest", None)))

print("what it is counted as")
check("a run shown a purpose is its kind", label("Sub-T 3x3km", "threshold") == "sub_threshold")
check("a run shown none is none", label("3 x 3 km", "threshold") == "none")
check("anything else isn't counted", label("Legs", "strength", sport="strength") is None and label("Sweet spot", "threshold", sport="ride") is None
      and label("Yoga", "other", sport="other") is None)
for name, kind, steps, want in (
    ("Morning run", "easy", None, "unclear_title_no_steps"), ("Morning run", "easy", (step("interval", metres=10000),), "unclear_title_plain_run"),
    ("3 x 3 km", "threshold", (warm, block, cool), "unclear_title_hard_steps"), ("Easy 12km", "easy", (warm, block, cool), "easy_title_fast_steps")):
    got = why_none(name, kind, shape(*steps) if steps else None)
    check(f"why {name!r} shows nothing: {want}", got == want, got)
sink = (ROOT / "mobile/src/analytics/serverSink.ts").read_text()
listed = re.findall(r"'(\w+)'", sink.split("RUN_PURPOSES = [")[1].split("]")[0])
check("the native app may send exactly these words", tuple(listed) == LABELS, str(listed))

print("the words")
for kind, (head, text) in WORDS.items():
    check(f"{kind}: short, plain, and no figure but VO2",
          len(head) <= 38 and len(text) <= 170 and not re.search(r"\d", (head + text).replace("VO2", ""))
          and not re.search("[—'\"]", head + text), f"{len(head)} {len(text)}")

print(f"\n{len(FAILED)} check(s) failed" if FAILED else "\nall checks passed")
sys.exit(1 if FAILED else 0)
