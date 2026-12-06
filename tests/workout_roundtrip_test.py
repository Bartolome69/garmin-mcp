"""daash.workout.v1 to Garmin and back, through the real workout builder.

garmin_mcp/domain/workout.py says what Garmin receives for a workout (received,
garmin_workout) and reads Garmin's JSON back (from_garmin). The shared fixture
(garmin_mcp/domain/fixtures/workouts.json) holds real sessions in each form, and
the app's confirm sheet lists its "received" steps. This test holds the server to
it: for every session, the workout the server really builds and uploads
(workouts.build_workout, the Garmin client's own models) is the fixture's Garmin
JSON, field for field, and reads back as the same workout. So the confirm sheet's
step list is exactly what Garmin receives.

    .venv/bin/python tests/workout_roundtrip_test.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import training_plan, workouts  # noqa: E402
from garmin_mcp.domain import paces  # noqa: E402
from garmin_mcp.domain import workout as rules  # noqa: E402

failures: list[str] = []
NAMED = ("strides", "6x800", "3x2k_threshold", "5x1k", "2x6min_tempo", "progression", "long_mp_finish", "hill_reps", "fartlek",
         "pyramid", "400s_on_time", "cruise_intervals", "easy_hr_cap", "recovery_run", "race_pace_blocks")


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


def built(workout: dict) -> dict:
    """What the server uploads for these steps: the Garmin client's own workout model, as JSON."""
    model, _, _ = workouts.build_workout(workout["name"], "running", workout["steps"], workout.get("description"))
    return json.loads(json.dumps(model.to_dict()))


def steps_of(garmin: dict) -> list:
    return [st for seg in garmin["workoutSegments"] for st in seg["workoutSteps"]]


def leaves(steps: list) -> list:
    return [x for st in steps for x in (leaves(st["steps"]) if st.get("type") == "repeat" or st.get("kind") == "repeat" else [st])]


def main() -> int:
    cases = json.loads((ROOT / "garmin_mcp" / "domain" / "fixtures" / "workouts.json").read_text())["cases"]
    sessions = {c["key"]: c for c in cases["sessions"]}
    check(f"{len(sessions)} real sessions, the fifteen named ones among them",
          len(sessions) >= 15 and all(k in sessions for k in NAMED), str(sorted(sessions)))
    for key, c in sessions.items():
        real = built(c["received"])
        check(f"{key}: what the server uploads is the fixture's Garmin JSON, step for step",
              steps_of(real) == steps_of(c["garmin"]) and real["workoutName"] == c["garmin"]["workoutName"]
              and real["sportType"]["sportTypeKey"] == "running",
              json.dumps([a for a, b in zip(steps_of(real), steps_of(c["garmin"])) if a != b][:1])[:400])
        check(f"{key}: and Garmin's JSON reads back as the workout the confirm sheet listed",
              rules.from_garmin(real) == c["received"] == c["back"], json.dumps(rules.from_garmin(real))[:300])
        # The authored form through the same builder gives the same upload (a repeat of 1 aside:
        # the builder refuses it, which is why received() writes its steps out).
        authored = c["workout"]
        if not any(st.get("type") == "repeat" and st.get("times") == 1 for st in authored["steps"]):
            check(f"{key}: the workout as authored builds to the same upload, so nothing depends on who canonicalised it",
                  steps_of(built(authored)) == steps_of(real))
        else:
            refused = False
            try:
                built(authored)
            except workouts.WorkoutError:
                refused = True
            check(f"{key}: a repeat of 1 can't be built as written, and is sent as its steps", refused
                  and all(st["type"] != "repeat" for st in c["received"]["steps"]))
        # What a runner reads on the plan card for the uploaded workout is the same numbers.
        shown = leaves(training_plan.workout_steps(real) or [])
        want = leaves(c["received"]["steps"])
        same = len(shown) == len(want)
        for row, st in zip(shown, want):
            if "pace" in st:
                same = same and row.get("target") == f"{st['pace'][0]}–{st['pace'][1]}/km"
            elif isinstance(st.get("hr"), list):
                same = same and row.get("target") == f"{st['hr'][0]}–{st['hr'][1]} bpm"
            elif isinstance(st.get("hr"), dict):
                same = same and row.get("target") == f"up to {st['hr']['max']} bpm"
            else:
                same = same and row.get("target") is None
            same = same and row.get("note") == st.get("note") and row.get("kind") == st["type"]
        check(f"{key}: the plan card reads the same targets and notes off it", same, json.dumps(shown)[:300])

    # The widening rule is one rule, wherever a pace is written.
    for case in cases["paceBounds"]:
        _, (fast_speed, slow_speed), words = workouts._pace_target(case["pace"])
        fast, slow = case["bounds"]
        check(f"pace {case['pace']!r} goes on the watch as {fast}-{slow} s/km, in whole seconds",
              (fast_speed, slow_speed) == (1000.0 / fast, 1000.0 / slow)
              and words == f" @ {workouts.format_pace(fast)}-{workouts.format_pace(slow)}", f"{fast_speed} {slow_speed} {words}")
    again = [rules.widen(*(1000.0 / v for v in workouts._pace_target(c["pace"])[1])) == tuple(c["bounds"]) for c in cases["paceBounds"]]
    check("and every one of them reads back from Garmin's speeds as it was written", all(again))
    efforts = paces.default_efforts()
    narrow = [e for e, (fast, slow) in efforts.items() if slow - fast < 10]
    check("the editor's narrow efforts (marathon, threshold, interval, rep) are the ones widened",
          narrow == ["marathon", "threshold", "interval", "rep"], str(narrow))

    # Notes and "open" on the real path.
    model, summary, _ = workouts.build_workout("Strides", "running", [
        {"type": "interval", "distance_meters": 6000, "open": True},
        {"type": "repeat", "times": 6, "steps": [{"type": "interval", "duration_seconds": 20, "open": True, "note": "Strides"},
                                                 {"type": "recovery", "duration_seconds": 60, "note": "Walk"}]}])
    made = steps_of(json.loads(json.dumps(model.to_dict())))
    check("\"open\": true writes no target, and a step's note is its description on the watch",
          made[0]["targetType"]["workoutTargetTypeKey"] == "no.target" and "description" not in made[0]
          and [x.get("description") for x in made[1]["workoutSteps"]] == ["Strides", "Walk"], json.dumps(made)[:300])

    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
