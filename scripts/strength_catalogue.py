"""Garmin's exercise names for the strength logger's search, in both apps.

    .venv/bin/python scripts/strength_catalogue.py           # write mobile/src/features/strength/catalogueNames.ts
    .venv/bin/python scripts/strength_catalogue.py --check   # fail when it isn't what garminconnect ships

The list is the one the server's matcher reads (garminconnect.exercises), so a workout logged from it carries a name Garmin
has. Left out: cardio machines and runs, which aren't sets, and "Weighted X" where X is there too: the logger's Equipment
says what an exercise is done with. After writing it, run npm run strength:web in mobile/.
"""

from __future__ import annotations

import sys
from pathlib import Path

from garminconnect.exercises import EXERCISES

OUT = Path(__file__).resolve().parent.parent / "mobile/src/features/strength/catalogueNames.ts"
NOT_SETS = {"BIKE_OUTDOOR", "ELLIPTICAL", "FLOOR_CLIMB", "INDOOR_BIKE", "LADDER", "RUN", "RUN_INDOOR", "STAIR_STEPPER"}
GROUPS = {
    "Legs": ["SQUAT", "LUNGE"], "Lower leg": ["CALF_RAISE"], "Back of legs": ["DEADLIFT", "LEG_CURL", "HIP_SWING"],
    "Hips": ["HIP_RAISE", "HIP_STABILITY"], "Jumps": ["PLYO"], "Core": ["CORE", "CRUNCH", "PLANK", "SIT_UP", "LEG_RAISE", "CHOP"],
    "Back": ["HYPEREXTENSION", "ROW", "PULL_UP", "SHRUG"], "Chest": ["BENCH_PRESS", "FLYE", "PUSH_UP"],
    "Shoulders": ["LATERAL_RAISE", "SHOULDER_PRESS", "SHOULDER_STABILITY"], "Arms": ["CURL", "TRICEPS_EXTENSION"],
    "Whole body": ["OLYMPIC_LIFT", "TOTAL_BODY", "CARRY", "SANDBAG", "SLED", "SLEDGE_HAMMER", "TIRE", "BATTLE_ROPE", "CARDIO"],
    "Bands": ["BANDED_EXERCISES"], "Suspension": ["SUSPENSION"], "Warm-up and stretches": ["WARM_UP"],
}
# Done with the body alone unless the name says otherwise. Elsewhere a "Weighted" twin in Garmin's list says so.
BODY = {"CALF_RAISE", "CHOP", "CORE", "CRUNCH", "PLANK", "SIT_UP", "LEG_RAISE", "HIP_STABILITY", "HIP_RAISE", "HYPEREXTENSION", "PLYO", "PULL_UP", "PUSH_UP",
        "SHOULDER_STABILITY", "TOTAL_BODY", "CARDIO", "SUSPENSION", "WARM_UP", "BATTLE_ROPE"}
LOADED = {"BENCH_PRESS", "CURL", "DEADLIFT", "FLYE", "LATERAL_RAISE", "OLYMPIC_LIFT", "ROW", "SHOULDER_PRESS", "SHRUG", "LEG_CURL", "CARRY", "HIP_SWING"}
# Things held or pulled that the logger has no word of its own for: a weight, whatever the group.
HELD = ("medicine ball", "sandbag", "plate", "body bar", "ez-bar", "trap bar", "pull-down", "press-down", "leg press", "sled")
PROPER = {"Swiss", "Bosu®", "Romanian", "Bulgarian", "Turkish", "Russian", "Zercher", "Zottman", "Pallof", "McGill", "Pilates", "GHD", "IT", "TRX", "RDL",
          "Smith", "Spiderman", "Superman", "Siff", "Hindu", "I", "L", "T", "U", "V", "W", "X", "Y"}


def said(name: str) -> str:
    """In the app's own case: "Goblet squat", with names of people, places and shapes kept."""
    first, *rest = name.split(" ")
    return " ".join([first, *(w if w in PROPER or w[:2] in ("T-", "V-", "U-", "EZ") else w.lower() for w in rest)])


def rows() -> list[tuple[str, list[str], list[str]]]:
    named = {e["name"].lower() for e in EXERCISES}
    group_of = {c: g for g, cs in GROUPS.items() for c in cs}
    out: dict[str, tuple[set[str], set[str]]] = {g: (set(), set()) for g in GROUPS}
    for e in EXERCISES:
        name, category = e["name"], e["category"]
        # A new category stops here rather than vanish from the search.
        if category in NOT_SETS or (name.lower().startswith("weighted ") and name.lower()[9:] in named):
            continue
        # The category itself ("Core", "Sled") isn't something to do.
        if name.lower().replace("-", " ") == category.lower().replace("_", " ") and category in ("CORE", "CARDIO", "PLYO", "TOTAL_BODY", "SUSPENSION", "WARM_UP", "CARRY"):
            continue
        low = name.lower()
        body = not any(h in low for h in HELD) and category not in LOADED and (category in BODY or f"weighted {low}" in named)
        out[group_of[category]][0 if body else 1].add(said(name))
    return [(g, sorted(b), sorted(w)) for g, (b, w) in out.items()]


def text() -> str:
    lines = ["// Made by scripts/strength_catalogue.py from the exercise list garminconnect ships (MIT). Don't edit it here.",
             "/** Muscle group or kind, the names done with the body alone, the names done with a weight. */",
             "export const CATALOGUE_NAMES: readonly (readonly [group: string, body: string, weight: string])[] = ["]
    for group, body, weight in rows():
        lines += [f"  ['{group}',", f"    {quoted(body)},", f"    {quoted(weight)}],"]
    return "\n".join(lines) + "\n];\n"


def quoted(names: list[str]) -> str:
    return "'" + "|".join(names).replace("'", "\\'") + "'"


if __name__ == "__main__":
    made = text()
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text() != made:
            sys.exit("catalogueNames.ts isn't what garminconnect ships: run scripts/strength_catalogue.py")
        print("catalogueNames.ts is in step with garminconnect")
    else:
        OUT.write_text(made)
        print(f"{sum(len(b) + len(w) for _, b, w in rows())} names")
