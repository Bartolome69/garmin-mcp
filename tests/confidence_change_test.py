"""What changed this week (confidence_change.py): last week worked out again from the same runs, the reasons, and what it won't claim.

    python tests/confidence_change_test.py
"""

from __future__ import annotations

import re
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from confidence_personas import HM, MAR, Persona, Runner, goal, personas, ramp, screen_answer  # noqa: E402
from garmin_mcp import confidence_change, goal_confidence  # noqa: E402

FAILED: list[str] = []
TODAY = date(2026, 10, 7)
FOUND = personas(TODAY)


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {str(detail)[:400]}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


def changed(p: Persona, **over) -> tuple[dict, dict | None]:
    inputs, facts = {**p.inputs(), **over}, {}
    answer = goal_confidence.assess(**inputs, facts=facts)
    return answer, confidence_change.since_last_week(answer, facts, inputs)


def keys(change: dict | None) -> list[str]:
    return [r["key"] for r in (change or {}).get("reasons", [])]


def test_everyone() -> None:
    for name, p in FOUND.items():
        answer, got = changed(p)
        check(f"{name}: there exactly when there's a score", (got is None) == (answer["state"] != "ok"))
        if not got:
            continue
        said = " ".join([got["line"], got["score_line"] or "", got["week"], *(r["text"] for r in got["reasons"])])
        check(f"{name}: plain and whole", not re.search(r"None|nan|—|%% |chance", said) and len(got["reasons"]) <= 3
              and all(r["title"] and r["text"].endswith(".") and r["way"] in ("up", "down", "same") for r in got["reasons"]), said)
        check(f"{name}: no race or run is named", not any(r["activityName"] in said for r in p.runs if r["activityName"] not in ("Long run", "Easy run", "Tempo run")), said)
        check(f"{name}: a change always has a reason", bool(got["reasons"]) or "about" in got["line"] and "about" in (got["score_line"] or "about")
              or "first week" in got["line"], said)
        check(f"{name}: same inputs, same words", changed(p)[1] == got)


def test_race() -> None:
    answer, got = changed(FOUND["fresh-race"])
    check("a race this week that moved the estimate is the reason", keys(got)[0] == "pace" and "10 km race was quicker" in got["reasons"][0]["text"]
          and "Sunday's" in got["reasons"][0]["text"], got)
    check("and the line gives both times", answer["estimate"]["said"] in got["line"] and "quicker than a week ago" in got["line"], got["line"])
    p = FOUND["fresh-race"]
    slow = [dict(r) for r in p.runs]
    for r in slow:
        if r["activityName"] == "River 10K":
            r["duration"] = 10 * 45.5 * 60 / 10
    _, worse = changed(p, activities=slow)
    check("a slower one is never called quicker", "quicker" not in worse["line"] and not any("race was quicker" in r["text"] for r in worse["reasons"]), worse)


def test_first_race() -> None:
    r = Runner(TODAY, easy=360, hr=None).weeks(ramp(40, 10, .95), ramp(16, 10, .95, .7), days=4, tempo=None)
    r.run(2, 10, 42 * 6, "Town 10K", race=True)
    _, got = changed(Persona("x", "", TODAY, goal(TODAY, 8, HM, "1:35"), r.rows))
    check("a first race is a better reading, not a week's fitness", keys(got)[0] == "reading" and "better reading" in got["reasons"][0]["text"], got)


def test_goal_and_engine() -> None:
    p = FOUND["conservative-goal"]
    one, two = changed(p)[1], changed(p, race={**p.race, "target": "2:40", "target_seconds": None})[1]
    check("changing the goal isn't a change in the estimate", one["line"] == two["line"], (one["line"], two["line"]))
    three = changed(p, garmin_seconds=answer_seconds(p) - 400)[1]
    check("nor is Garmin's own prediction turning up", "about the same" in three["line"], three["line"])
    check("last week's band isn't needed", changed(p, previous={"band": "behind", "target_seconds": 1, "algorithm": 1})[1] == one)


def answer_seconds(p: Persona) -> int:
    return goal_confidence.assess(**p.inputs())["estimate"]["seconds"]


def test_quiet() -> None:
    p = FOUND["marathon-sub3"]
    gone = [r for r in p.runs if r["startTimeLocal"][:10] <= (TODAY - timedelta(days=7)).isoformat()]
    answer, got = changed(p, activities=gone)
    check("a week off is said plainly", got["week"] == "No runs in the last seven days.", got)
    check("and nothing is called an improvement", "quicker" not in got["line"] and "up from" not in (got["score_line"] or ""), got)
    _, taper = changed(FOUND["taper"])
    check("a taper isn't a fall", keys(taper) == ["taper"] and "same as a week ago" in taper["line"], taper)
    _, back = changed(FOUND["back-from-break"])
    check("less running is the reason after a break", "volume" in keys(back) and "slower" in back["line"], back)
    _, first = changed(FOUND["official-two-weeks"])
    check("the first week has nothing to compare", "first week" in first["line"] and not first["reasons"], first)


def test_long_run() -> None:
    r = Runner(TODAY, easy=340, hr=142).weeks(ramp(50, 12, .9), [28, 20, 20, 19, 19, 18, 18, 18, 17, 17, 16, 16], days=5, tempo_pace=290)
    _, got = changed(Persona("x", "", TODAY, goal(TODAY, 10, MAR, "3:20"), r.rows))
    check("the longest run is named by its day and distance", any("28 km is your longest run in the last 8 weeks" in r["text"] for r in got["reasons"]), got)
    miles = screen_answer(FOUND["intervals-miles"])["change"]
    check("miles for someone who uses them", " mi " in miles["week"] and " km" not in miles["week"], miles)


if __name__ == "__main__":
    for test in [f for n, f in list(globals().items()) if n.startswith("test_")]:
        test()
    print(f"\n{len(FAILED)} failed" if FAILED else "\nall passed")
    sys.exit(1 if FAILED else 0)
