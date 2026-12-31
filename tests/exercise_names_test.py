"""Strength exercise names, as people write them, to Garmin's catalogue (Dec 27).

    python tests/exercise_names_test.py

Everyday names resolve, a named piece of equipment is never lost or
changed, and what's still a question comes back all at once.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

os.environ["GARMIN_MCP_DB"] = str(Path(tempfile.mkdtemp()) / "exercise-names-test.sqlite3")
from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()

from garminconnect import exercises as catalogue  # noqa: E402

from garmin_mcp import chat_pilot, clock, exercise_names, hosted, official, server, training_plan, workouts  # noqa: E402

failures: list[str] = []


def check(label: str, ok: bool, detail: object = "") -> None:
    print(f"  {'ok  ' if ok else 'FAIL'} {label}" + (f"  [{str(detail)[:300]}]" if not ok else ""))
    if not ok:
        failures.append(label)


def used(name: str) -> str | None:
    found = exercise_names.match(name)
    return found.entry["name"] if found else None


def refused(*names: str) -> str:
    try:
        workouts.build_strength_workout("Gym", [{"exercise": n} for n in names])
    except workouts.WorkoutError as exc:
        return str(exc)
    return ""


print("Garmin's own names")
wrong = [e["name"] for e in catalogue.EXERCISES if exercise_names.match(e["name"]) != (e, False, None)]
check("every catalogue name is itself", not wrong, wrong[:5])


def same(name: str, typed: str) -> bool:
    got = used(typed)
    # A few pairs are one exercise listed twice ("Banded Squat", "Squats with Band").
    return got is not None and exercise_names._key(got) == exercise_names._key(name)


wrong = [e["name"] for e in catalogue.EXERCISES if not same(e["name"], e["name"].lower().replace("-", " "))]
check("and still is in lower case without its hyphens", not wrong, wrong[:5])

print("\nnames that resolve")
NAMES = {
    # plurals, punctuation, accents, word order, sets left in the name
    "Goblet Squats": "Goblet Squat", "squat - goblet": "Goblet Squat", "Lunges, walking": "Walking Lunge",
    "dumbbell walking lunges": "Walking Dumbbell Lunge", "plie squat": "Plié Squat", "deadbugs": "Dead Bug",
    "Calf raises (each leg)": "Calf Raise", "3x10 squats": "Squat", "side plank leg lifts": "Side Plank with Leg Lift",
    "turkish getup": "Turkish Get-up", "squat jumps": "Jump Squat",
    # British and American, and the usual misspellings
    "press-ups": "Push-up", "skipping rope": "Jump Rope", "curtsey lunges": "Curtsy Lunge", "dumbell lunge": "Dumbbell Lunge",
    # abbreviations
    "RDL": "Romanian Deadlift", "RDLs": "Romanian Deadlift", "SL dumbbell RDL": "Single-leg Romanian Deadlift with Dumbbell",
    "DB step ups": "Dumbbell Step-up", "KB swings": "Kettlebell Swing", "BB back squat": "Barbell Back Squat",
    "hex bar deadlift": "Trap-bar Deadlift", "BW squats": "Air Squat", "EZ bar preacher curl": "EZ-Bar Preacher Curl",
    # the same movement, by another name
    "glute bridges": "Hip Raise", "single leg glute bridge": "Single-leg Hip Raise", "glute bridge march": "Marching Hip Raise",
    "weighted glute bridge": "Weighted Hip Raise", "wall sit": "Body-weight Wall Squat", "wall sits": "Body-weight Wall Squat",
    "single leg squat": "One-legged Squat", "lateral lunge": "Side Lunge", "dumbbell lateral lunges": "Dumbbell Side Lunge",
    "forward lunge": "Lunge", "jumping lunges": "Alternating Jump Lunge", "box step ups": "Step-up",
    "single leg heel raises": "Single-leg Standing Calf Raise", "heel raises": "Calf Raise",
    "dumbbell calf raises": "Standing Dumbbell Calf Raise", "weighted calf raise": "Weighted Standing Calf Raise",
    "stiff-legged deadlift": "Straight-leg Deadlift", "forearm plank": "Plank", "high plank": "Straight-arm Plank",
    "plank shoulder taps": "Straight-arm Plank with Shoulder Touch", "bird dogs": "Opposite Arm and Leg Balance",
    "fire hydrants": "Fire Hydrant Kicks", "hamstring curls": "Leg Curl", "clamshells": "Banded Clam Shells",
    "Cable Triceps Pushdown": "Triceps Press-down",
    # body weight is Garmin's plain name; several versions with one usual meaning
    "bodyweight walking lunge": "Walking Lunge", "bodyweight glute bridge": "Hip Raise",
    "barbell squat": "Barbell Back Squat", "barbell hip thrust": "Barbell Hip Thrust with Bench",
    # Dec 31, from trying what runners' gym sessions usually hold
    "superman hold": "Superman from Floor", "child's pose": "Child's Pose Stretch", "pigeon pose": "Pigeon Pose Stretch",
    "incline dumbbell press": "Incline Dumbbell Bench Press", "leg press machine": "Leg Press",
    "standing calf raise (straight knee)": "Standing Calf Raise", "dumbbell skull crushers": "Dumbbell Lying Triceps Extension",
}
for typed, garmin in NAMES.items():
    check(f"{typed!r} is {garmin}", used(typed) == garmin, used(typed))

print("\nhow it's done (Dec 31)")
for typed, garmin, note in (("eccentric calf raises", "Calf Raise", "eccentric"), ("paused back squat", "Back Squats", "paused"),
                            ("single leg eccentric calf raise", "Single-leg Standing Calf Raise", "eccentric"),
                            ("seated leg curl", "Leg Curl", "seated"), ("lying hamstring curls", "Leg Curl", "lying"),
                            ("tempo DB RDL", "Romanian Deadlift", "dumbbell, tempo")):
    found = exercise_names.match(typed)
    check(f"{typed!r} is {garmin}, {note} kept beside it",
          found is not None and (found.entry["name"], found.kit, found.renamed) == (garmin, note, True), found)
for typed in ("eccentric split squat", "isometric calf raise", "calf raise hold", "plank 45s", "slow", "single leg lying leg curl",
              "copenhagen plank", "pogo hops", "step up with knee drive", "tibialis raise", "single leg press", "heel drops"):
    check(f"{typed!r} is asked, not picked", used(typed) is None, used(typed))
check("a tempo doesn't hide the versions there are",
      "matches several exercises: Dumbbell Split Squat, Barbell" in refused("eccentric split squat"), refused("eccentric split squat"))
check("what Garmin lacks is offered the nearest thing first", "Closest names: Step-up" in refused("step up with knee drive")
      and "Closest names: Side Plank with Leg Lift" in refused("copenhagen plank"), refused("copenhagen plank"))
check("a plan says which exercises need their equipment, as a strength workout does",
      all("split squats" in " ".join(d.split()) and "hip thrusts" in " ".join(d.split())
          for d in (server.OFFICIAL_DESCRIPTIONS["create_plan"], server.create_plan.__doc__ or "")))

print("\nequipment")
KIT = exercise_names.EQUIPMENT
for typed, garmin in exercise_names.ALIASES.items():
    said, got = exercise_names._key(typed, asked=True), exercise_names._key(garmin)
    if not catalogue.resolve(garmin) or said & KIT != got & KIT:
        check(f"alias {typed!r} keeps its equipment", False, garmin)
check("no everyday name changes the equipment, but for the ones that carry their own", True)
check("those, and every suggestion, are names Garmin has",
      all(catalogue.resolve(n) for n in exercise_names.IMPLIED_EQUIPMENT.values())
      and all(catalogue.resolve(n) for names in exercise_names.NEAR.values() for n in names))
carried = {exercise_names._key(n, asked=True) for n in exercise_names.IMPLIED_EQUIPMENT}
changed = []
for kit in ("dumbbell", "barbell", "kettlebell", "band", "cable", "trx", "swiss ball", "weighted"):
    for move in ("squat", "goblet squat", "split squat", "lunge", "reverse lunge", "step up", "calf raise", "deadlift", "RDL",
                 "single leg RDL", "glute bridge", "hip thrust", "plank", "side plank", "row", "clamshell", "wall sit"):
        found, key = exercise_names.match(f"{kit} {move}"), exercise_names._key(f"{kit} {move}", asked=True)
        if not found or key in carried:
            continue
        got = exercise_names._key(found.entry["name"]) & KIT
        # Garmin's name may leave out a held weight, and only when the match says so.
        if key & KIT != got and not (found.kit == kit and kit in exercise_names.HELD and key & KIT - {kit} == got - {"weighted"}):
            changed.append((kit, move, found))
check("equipment that's asked for is in the answer, or it's a question", not changed, changed)
for typed in ("single leg RDL", "single leg deadlift", "split squat", "reverse lunge", "kettlebell split squat", "dumbbell hip thrust",
              "banded goblet squat", "TRX RDL", "dumbbell clamshell", "dumbbell push up"):
    check(f"{typed!r} is asked, not picked", used(typed) is None, used(typed))

print("\na weight Garmin's name leaves out")
for typed, garmin, kit in (("DB RDL", "Romanian Deadlift", "dumbbell"), ("dumbbell romanian deadlifts", "Romanian Deadlift", "dumbbell"),
                           ("DB goblet squat", "Goblet Squat", "dumbbell"), ("KB goblet squats", "Goblet Squat", "kettlebell"),
                           ("barbell RDL", "Romanian Deadlift", "barbell"),
                           ("dumbbell glute bridge", "Weighted Hip Raise", "dumbbell"),
                           ("kettlebell turkish getup", "Turkish Get-up", "kettlebell")):
    found = exercise_names.match(typed)
    check(f"{typed!r} is {garmin} with {kit}", found is not None and (found.entry["name"], found.kit) == (garmin, kit), found)
check("Garmin's own dumbbell version comes first", exercise_names.match("DB step-ups") == (catalogue.resolve("Dumbbell Step-up"), False, None))
model, summary, _ = workouts.build_strength_workout("Gym", [{"exercise": "DB RDL", "weight_kg": 20}, {"exercise": "RDL"}])
sets = [block["workoutSteps"][0] for block in model.to_dict()["workoutSegments"][0]["workoutSteps"]]
check("the step's note says it, for that exercise only", [s.get("description") for s in sets] == ["Dumbbell", None], sets)
check("so does the summary", "Romanian Deadlift (dumbbell) @ 20kg" in summary and summary.count("(dumbbell)") == 1, summary)
check("and the list of what was used", workouts.renamed_exercises([{"exercise": "DB RDL"}])
      == [{"asked": "DB RDL", "used": "Romanian Deadlift", "with": "dumbbell"}])
official_sets = official.training_workout(model)["segments"][0]["steps"]
check("the note goes through Garmin's official route too", "'description': 'Dumbbell'" in str(official_sets), official_sets)

print("\nnames that are a question")
said = refused("split squats")
check("ambiguous: the versions, dumbbell first", said.startswith("'split squats' matches several exercises: Dumbbell Split Squat, Barbell"),
      said)
said = refused("copenhagen plank")
check("unknown: the closest names", "has nothing called 'copenhagen plank'. Closest names: Side Plank with Leg Lift" in said, said)
check("unknown and nothing close: says to search", "Call find_exercises to search" in refused("zzqx"), refused("zzqx"))
said = refused("Squats", "reverse lunges", "copenhagen plank", "split squat", "RDL", "Split Squat")
check("several in one workout come back in one answer, once each",
      said.startswith("3 exercise names need changing") and said.count("\n- ") == 3
      and all(n in said for n in ("'reverse lunges'", "'copenhagen plank'", "'split squat'", "Dumbbell Reverse Lunge", "Dumbbell Split Squat"))
      and "'RDL'" not in said and "'Squats'" not in said, said)
check("each name offered works as it is", all(
    used(n) == n for name in ("split squat", "reverse lunge", "copenhagen plank", "hip thrust", "single leg RDL", "pallof press")
    for n in exercise_names.suggest(name).suggestions))
check("a misspelling still finds something close", "Romanian Deadlift" in refused("romanain deadlift"), refused("romanain deadlift"))

print("\nfailure analytics")
check("several versions is several_versions", hosted.strength_check(refused("split squat")) == "several_versions")
check("no match is no_match", hosted.strength_check(refused("copenhagen plank")) == "no_match")
both = refused("copenhagen plank", "split squat")
check("both at once is no_match, a mistake in the input", hosted.strength_check(both) == "no_match"
      and hosted.error_category(both) == "invalid_input", hosted.error_category(both))
two = refused("split squat", "reverse lunge")
check("two with versions is several_versions, a mistake in the input", hosted.strength_check(two) == "several_versions"
      and hosted.error_category(two) == "invalid_input", hosted.error_category(two))
check("a plan's are the exercise check", hosted.write_check("create_plan", both) == "exercise"
      and hosted.write_check("create_plan", two) == "exercise", hosted.write_check("create_plan", both))

print("\nwhat the answer says")
_, summary, _ = workouts.build_strength_workout("Gym", [{"exercise": "glute bridges"}, {"exercise": "squats"}])
check("a renamed exercise is said, one with the same words isn't",
      "Hip Raise, 90s rest (asked for as 'glute bridges')" in summary and summary.count("asked for") == 1, summary)
check("and listed, once", workouts.renamed_exercises([{"exercise": "Glute bridges"}, {"name": "glute bridges"}, {"exercise": "squats"}])
      == [{"asked": "Glute bridges", "used": "Hip Raise"}])

print("\nfind_exercises")
for typed in [*NAMES, "bench press", "pull up"]:
    hits = workouts.find_exercises(typed)
    if not hits or hits[0]["name"] != used(typed):
        check(f"search puts what would be used first for {typed!r}", False, hits[:2])
check("search puts the exercise create_strength_workout would use first", True)
hits = [e["name"] for e in workouts.find_exercises("split squat")]
check("a question lists the same versions, best first", hits[:2] == ["Dumbbell Split Squat", "Barbell Split Squat"], hits[:4])
check("the limit holds and nothing is listed twice",
      len(workouts.find_exercises("squat", 5)) == 5 and len(hits) == len(set(hits)))
check("part of a word still finds something", bool(workouts.find_exercises("hyperext")))
check("nothing for nothing", workouts.find_exercises("") == [] and workouts.find_exercises("zzqx") == [])

print("\na plan's gym sessions")
day = clock.today() + timedelta(days=7)
gym = [{"date": (day + timedelta(days=7 * i)).isoformat(), "name": f"Gym {i}", "sport": "strength",
        "exercises": [{"exercise": "split squat"}, {"exercise": "RDL"}, *([{"exercise": "hip thrust"}] if i else [])]}
       for i in range(3)]
try:
    training_plan.prepare("10K, 1 May", gym, "TST", clock.today())
    said = ""
except training_plan.PlanError as exc:
    said = str(exc)
check("every session's names come back together, once each", said.startswith("2 exercise names") and said.count("'split squat'") == 1
      and said.count("'hip thrust'") == 1, said)

print("\nin-app Coach")
line = asyncio.run(chat_pilot.summarise("create_strength_workout", {"name": "Gym", "exercises": [
    {"exercise": "glute bridges"}, {"exercise": "DB step-ups"}, {"exercise": "DB RDL"}]}, None))
check("the card names what the watch will show",
      "(Hip Raise, Dumbbell Step-up, Romanian Deadlift (dumbbell))" in line, line)


async def propose(names: list[str]) -> tuple[str, bool, list[str]]:
    shown: list[str] = []

    async def emit(kind: str, _data: object) -> None:
        shown.append(kind)

    turn = chat_pilot.Turn.__new__(chat_pilot.Turn)
    turn.person, turn.user_token, turn.proposed_tools, turn.emit = "someone", "someone", set(), emit
    turn.cfg, turn.left = {"tool_timeout": 5}, lambda: 5
    _, text, failed = await turn._propose(1, "t1", "create_strength_workout",
                                          {"name": "Gym", "exercises": [{"exercise": n} for n in names]}, None)
    return text, failed, shown


text, failed, shown = asyncio.run(propose(["split squat", "copenhagen plank"]))
check("a name it can't place goes back to the model, before any card", failed and shown == []
      and "split squat" in text and "copenhagen plank" in text, (text, shown))

print("\nthe tools")
sent: list[dict] = []


async def upload(_fn: object, *_a: object, **_k: object) -> dict:
    sent.append({})
    return {"workoutId": 7}


server._call = upload
made = asyncio.run(server.create_strength_workout("Gym", [{"exercise": "glute bridges"}, {"exercise": "Plank"}]))
check("the result says which exercise was used", made.get("workout_id") == 7
      and made.get("exercises_used") == [{"asked": "glute bridges", "used": "Hip Raise"}], made)
plain = asyncio.run(server.create_strength_workout("Gym", [{"exercise": "Plank"}]))
check("and says nothing when there's nothing to say", "exercises_used" not in plain, plain)
sent.clear()
bad = asyncio.run(server.create_strength_workout("Gym", [{"exercise": "Plank"}, {"exercise": "split squat"}, {"exercise": "zzqx"}]))
check("an unclear name creates nothing", "2 exercise names" in bad.get("error", "") and not sent, bad)

print()
if failures:
    print(f"{len(failures)} check(s) failed: {', '.join(failures)}")
    raise SystemExit(1)
print("all checks passed")
