"""What each planned run is for: the right kind from the name, the note and the reps.

Run: .venv/bin/python tests/purpose_test.py
"""

from __future__ import annotations

import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import training_plan  # noqa: E402
from garmin_mcp.purpose import LABELS, WORDS, kind_of, label, purpose, why_none  # noqa: E402
from garmin_mcp.title_words import in_english  # noqa: E402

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

print("in other languages")
for name, expected in {
    # Korean, the names Daash writes itself (language.py) first
    "이지 8km": "easy", "이지 8km + 스트라이드": "strides", "롱런 24km w 8km MP": "long_fast", "템포 3x10분": "threshold",
    "이지런 8km": "easy", "이지 러닝 10k": "easy", "조깅 6km": "easy", "존2 60분": "easy", "가벼운 러닝 5km": "easy", "회복주 5km": "recovery",
    "회복 조깅 5km": "recovery", "롱런 18km": "long", "LSD 25km": "long", "롱런 24km (마라톤 페이스 8km)": "long_fast", "템포런 8km": "threshold",
    "역치 3x10분": "threshold", "서브 역치 5x6분": "sub_threshold", "빌드업주 12km": "progression", "마라톤 페이스 12km": "marathon_pace",
    "하프 페이스 3x3km": "race_pace", "대회 페이스 5km": "race_pace", "언덕 훈련 8x60초": "hills", "파틀렉 40분": "fartlek", "이지런 + 스트라이드": "strides",
    "인터벌 5x1km (조깅 400m)": None, "인터벌 10 x 400 m": "speed", "이지런 8km + 템포 2km": "threshold", "5x1km 조깅 400m": None,
    # Spanish and Portuguese
    "Rodaje suave 8 km": "easy", "Rodaje 10 km": "easy", "Trote 5k": "easy", "Corrida leve 6 km": "easy", "Rodaje regenerativo": "recovery",
    "Trote de recuperación": "recovery", "Tirada larga 18 km": "long", "Longão 20 km": "long", "Umbral 3x10 min": "threshold", "Limiar 20 min": "threshold",
    "Rodaje progresivo 10 km": "progression", "Ritmo maratón 12 km": "marathon_pace", "Ritmo media maratón 8 km": "race_pace", "Cuestas 10x1 min": "hills",
    # French
    "Footing 45 min": "easy", "EF 1h": "easy", "Endurance fondamentale 50 min": "easy", "Footing de récupération": "recovery", "Sortie longue 18 km": "long",
    "Seuil 3x10 min": "threshold", "Sous-seuil 5x6 min": "sub_threshold", "VMA 10x400 m": "vo2_max", "Côtes 10x45 s": "hills", "Footing + lignes droites": "strides",
    "Allure marathon 12 km": "marathon_pace", "Allure semi 3x3 km": "race_pace",
    # German
    "Lockerer Dauerlauf 8 km": "easy", "Ruhiger Lauf 45 min": "easy", "GA1 60 min": "easy", "8 km in lockerem Tempo": "easy", "Regenerationslauf 5 km": "recovery",
    "Langer Lauf 24 km": "long", "Langer Lauf mit Endbeschleunigung": "long_fast", "Schwellenlauf 20 min": "threshold", "Tempodauerlauf 8 km": "threshold",
    "Marathontempo 12 km": "marathon_pace", "Halbmarathontempo 3x3 km": "race_pace", "Lockerer Lauf + Steigerungen": "strides", "Steigerungslauf 10 km": "progression",
    # Dutch and Italian
    "Rustige duurloop 8 km": "easy", "8 km rustig tempo": "easy", "Herstelloop 5 km": "recovery", "Lange duurloop 20 km": "long", "Lange rustige duurloop 20 km": "long",
    "Drempeltraining 3x10 min": "threshold", "Heuveltraining 10x1 min": "hills", "Corsa lenta 8 km": "easy", "Corsa rigenerante 5 km": "recovery",
    "Lungo 20 km": "long", "Soglia 3x10 min": "threshold", "Corsa facile + allunghi": "strides", "Ripetute in salita 8x1 min": "hills", "Ritmo gara 5 km": "race_pace",
}.items():
    kind = training_plan.session_type(name, "running")
    got = kind_of(name, kind)
    check(f"{name}: {expected}", got == expected, f"{in_english(name)!r}, {kind} -> {got}")
for name in ("아침 러닝 8km", "화요일 훈련", "빌드업 주간 러닝", "회복 주간 10km", "회복 2분", "유산소 역치 40분", "페이지 1", "Carrera continua 8 km", "Umbral aeróbico 40 min", "Series 5x1000 m",
             "Course à pied 8 km", "Sortie 10 km", "Fractionné 5x1000 récup 2 min", "Footing + côtes", "VMA + seuil", "Seuil aérobie 40 min", "Dauerlauf 8 km", "Lauf am Morgen",
             "Tempoläufe 5x1000 m", "Aerobe Schwelle 40 min", "Hardlopen 8 km", "Duurloop 10 km", "Aerobe drempel 40 min", "Corsa 8 km", "Ripetute 5x1000 recupero lungo", "8 km allure 10 km/h"):
    got = kind_of(name, training_plan.session_type(name, "running"))
    check(f"not sure, so nothing: {name}", got is None, f"{in_english(name)!r} -> {got}")
check("easy in the title but fast in the steps shows nothing, in Korean too", from_steps("이지런 12km", warm, block, cool) is None)
check("and says why", why_none("이지런 12km", "threshold", shape(warm, block, cool)) == "easy_title_fast_steps")
check("Korean intervals are read by their reps",
      from_steps("인터벌 5x3분", warm, reps(5, step("interval", secs=180, pace=230), step("recovery", secs=150)), cool) == "vo2_max")
check("accents typed as two characters read the same", in_english(unicodedata.normalize("NFD", "이지런 · Longão")) == in_english("이지런 · Longão"))
check("a ride is still not a run", purpose("이지 라이딩", "easy", sport="ride") is None)
for name in ("Easy 8 km", "Long 26km w 12km MP", "Tempo 2 × 15 min", "Find your footwork", "Locker room 5k", "Track Tuesday", "Series finale 10k", "Course recon", "Intervals 5x1km",
             "Progression 12km", "Run club", "Marathon pace 3 × 5 km", "Sub-T 3x3km", "", None):
    check(f"an English title is left alone: {name!r}", in_english(name) is None, str(in_english(name)))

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
