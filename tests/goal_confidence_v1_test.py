"""The old race goal confidence (confidence_switch.py): training in, a readiness score out. No Garmin, no model.

    python tests/goal_confidence_v1_test.py
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp.goal_confidence_v1 import assess, runs_from_raw  # noqa: E402

FAILED: list[str] = []
TODAY = date(2026, 12, 27)


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


def run(days_ago: int, km: float, seconds: float, *, hr: float | None = 145,
        name: str = "Easy run", race: bool = False, aid: str | int | None = None) -> dict:
    return {"id": aid, "date": TODAY - timedelta(days=days_ago), "km": km,
            "seconds": seconds, "hr": hr, "name": name, "race": race, "type": "run"}


def session(days_ago: int, kind: str, status: str, km: float | None = None) -> dict:
    return {"date": TODAY - timedelta(days=days_ago), "type": kind, "status": status,
            "km": km, "optional": False, "name": kind}


def weeks_of_running(*, weekly: float, long_km: float, weeks: int = 10,
                     easy_pace: float = 330, hr: float = 142) -> list[dict]:
    """Four runs a week: three easy, one long. Pace in seconds per km."""
    out = []
    easy = max(6.0, (weekly - long_km) / 3)
    for w in range(weeks):
        base = 7 * w + 2
        for i, km in enumerate((easy, easy, easy, long_km)):
            out.append(run(base + i, km, km * easy_pace, hr=hr, name="Long run" if i == 3 else "Easy run"))
    return out


def marathon_plan(*, miss_keys: bool = False, taper: bool = False) -> list[dict]:
    rows = []
    for w in range(8):
        # quality Tue, easy Thu, long Sun, of each of the last 8 weeks
        q_status = "missed" if miss_keys and w < 3 else "done"
        l_status = "missed" if miss_keys and w < 2 else "done, moved" if w == 1 else "done"
        rows.append(session(7 * w + 5, "threshold", q_status, 12))
        rows.append(session(7 * w + 3, "easy", "done", 10))
        rows.append(session(7 * w + 1, "long", l_status, 28))
        rows.append(session(7 * w + 0, "rest", "done"))
    # today and a future session: never misses
    rows.append({"date": TODAY, "type": "easy", "status": "today", "km": 8, "optional": False, "name": "easy"})
    rows.append({"date": TODAY + timedelta(days=2), "type": "intervals", "status": "ahead",
                 "km": 10, "optional": False, "name": "intervals"})
    if taper:
        rows.append(session(3, "easy", "done", 6))
        rows.append(session(1, "recovery", "done", 4))
    return rows


MARATHON = {"name": "City Marathon", "date": (TODAY + timedelta(weeks=8)).isoformat(),
            "km": 42.195, "target": "3:10", "target_seconds": 3 * 3600 + 10 * 60}
MARATHON_TAPER = {**MARATHON, "date": (TODAY + timedelta(days=10)).isoformat()}
FIVE_K = {"name": "Parkrun", "date": (TODAY + timedelta(weeks=6)).isoformat(),
          "km": 5.0, "target": "22:00", "target_seconds": 22 * 60}


def well_prepared_marathon() -> dict:
    runs = weeks_of_running(weekly=62, long_km=32, weeks=12, easy_pace=320, hr=140)
    # A recent half and a 10K that support ~3:05-3:10.
    runs.append(run(18, 21.1, 88 * 60, hr=168, name="City Half", race=True))
    runs.append(run(40, 10.0, 40 * 60 + 30, hr=170, name="Tune-up 10K", race=True))
    return assess(today=TODAY, race=MARATHON, activities=runs, sessions=marathon_plan(),
                  garmin_seconds=3 * 3600 + 8 * 60)


def test_well_prepared() -> None:
    got = well_prepared_marathon()
    check("well-prepared runner gets a score", got["state"] == "ok" and isinstance(got["score"], int), str(got.get("state")))
    check("well-prepared runner is on track or building high", (got["score"] or 0) >= 70, str(got.get("score")))
    check("estimate range is shown", bool(got.get("estimate") and got["estimate"]["range_said"]))
    check("honest wording, not a probability", "not a chance" in got["honest"])
    check("factors include endurance and volume", {f["key"] for f in got["factors"]} >= {"endurance", "volume", "pace"})
    check("next step is present", bool(got.get("next_step")))
    check("garmin is optional colour, not the headline", got["garmin"] and "Garmin" in got["garmin"]["line"])


def test_fast_but_short_long_runs() -> None:
    # Fast 5K/10K, marathon goal, longest run 14 km, modest volume.
    runs = weeks_of_running(weekly=36, long_km=14, weeks=10, easy_pace=300, hr=138)
    runs.append(run(12, 5.0, 18 * 60, hr=175, name="Parkrun", race=True))
    runs.append(run(28, 10.0, 37 * 60 + 30, hr=176, name="10K race", race=True))
    got = assess(today=TODAY, race=MARATHON, activities=runs, sessions=marathon_plan(), garmin_seconds=None)
    ready = well_prepared_marathon()
    check("fast runner still gets a score", got["state"] == "ok", str(got.get("state")))
    endurance = next(f for f in got["factors"] if f["key"] == "endurance")
    check("short long runs score poorly for a marathon", endurance["score"] < 60, str(endurance))
    check("confidence is lower than a well-prepared marathoner",
          (got["score"] or 0) < (ready["score"] or 0), f"{got.get('score')} vs {ready.get('score')}")
    check("next step talks about the long run", "long run" in got["next_step"].lower(), got["next_step"])
    # Same speed, 5K goal: endurance need is small, so the short long run is fine.
    five = assess(today=TODAY, race=FIVE_K, activities=runs, sessions=marathon_plan())
    five_end = next((f for f in five["factors"] if f["key"] == "endurance"), None)
    check("the same long run is enough for a 5K", five_end and five_end["score"] >= 90, str(five_end))


def test_missed_sessions() -> None:
    runs = weeks_of_running(weekly=62, long_km=32, weeks=12, easy_pace=320, hr=140)
    runs.append(run(18, 21.1, 88 * 60, hr=168, name="City Half", race=True))
    good = assess(today=TODAY, race=MARATHON, activities=runs, sessions=marathon_plan())
    missed = assess(today=TODAY, race=MARATHON, activities=runs, sessions=marathon_plan(miss_keys=True))
    check("missed key sessions lower confidence",
          (missed["score"] or 0) < (good["score"] or 0), f"{missed.get('score')} vs {good.get('score')}")
    cons = next(f for f in missed["factors"] if f["key"] == "consistency")
    check("moved sessions still count as done", "moved" in cons["line"] or cons["score"] > 0)
    # Future and today are in the plan and must not appear as misses.
    check("future sessions do not tank consistency", cons["score"] >= 40, str(cons))


def test_taper() -> None:
    runs = weeks_of_running(weekly=62, long_km=32, weeks=12, easy_pace=320, hr=140)
    runs.append(run(18, 21.1, 88 * 60, hr=168, name="City Half", race=True))
    # Taper: last 10 days are short and easy.
    runs = [r for r in runs if (TODAY - r["date"]).days > 10]
    runs += [run(8, 8, 8 * 330, name="Easy run"), run(5, 6, 6 * 335, name="Easy run"),
             run(2, 4, 4 * 340, name="Shakeout")]
    before = assess(today=TODAY - timedelta(days=14), race=MARATHON, activities=runs, sessions=marathon_plan())
    during = assess(today=TODAY, race=MARATHON_TAPER, activities=runs, sessions=marathon_plan(taper=True))
    check("taper still scores", during["state"] == "ok" and during["taper"] is True, str(during.get("state")))
    check("taper does not collapse the score",
          during["score"] is not None and before["score"] is not None and during["score"] >= before["score"] - 8,
          f"taper {during.get('score')} vs earlier {before.get('score')}")
    check("taper next step says keep it easy", "taper" in during["next_step"].lower(), during["next_step"])


def test_sparse() -> None:
    runs = [run(2, 6, 6 * 360, name="Easy run"), run(5, 5, 5 * 360, name="Easy run")]
    got = assess(today=TODAY, race=MARATHON, activities=runs, sessions=[])
    check("sparse data is insufficient, not a low score", got["state"] == "insufficient" and got["score"] is None, str(got))
    check("insufficient says missing days are not poor training", "not treated as poor" in got["next_step"].lower()
          or "Missing days" in got["next_step"])


def test_intervals_no_garmin() -> None:
    runs = weeks_of_running(weekly=62, long_km=32, weeks=12, easy_pace=320, hr=140)
    for i, r in enumerate(runs):
        r["id"] = f"i{1000 + i}"
    runs.append(run(18, 21.1, 88 * 60, hr=168, name="City Half", race=True, aid="i1001"))
    raw = [{"activityId": "i1001", "activityName": "City Half", "activityType": {"typeKey": "running"},
            "startTimeLocal": (TODAY - timedelta(days=18)).isoformat() + " 08:00:00",
            "distance": 21100, "duration": 88 * 60, "averageHR": 168,
            "eventType": {"typeKey": "race"}}]
    parsed = runs_from_raw(raw)
    check("Intervals.icu string ids are kept", parsed and parsed[0]["id"] == "i1001", str(parsed[:1]))
    got = assess(today=TODAY, race=MARATHON, activities=runs, sessions=marathon_plan(), garmin_seconds=None)
    check("Intervals.icu runner with no Garmin prediction still scores",
          got["state"] == "ok" and got["garmin"] is None and isinstance(got["score"], int), str(got.get("state")))
    check("no Garmin line when there is no prediction", got["garmin"] is None)


def test_missing_hr_and_finish_only() -> None:
    runs = weeks_of_running(weekly=62, long_km=32, weeks=12, easy_pace=320, hr=140)
    runs.append(run(18, 21.1, 88 * 60, hr=168, name="City Half", race=True))
    with_hr = assess(today=TODAY, race=MARATHON, activities=runs, sessions=marathon_plan())
    no_hr_runs = [{**r, "hr": None} for r in runs]
    no_hr = assess(today=TODAY, race=MARATHON, activities=no_hr_runs, sessions=marathon_plan())
    check("missing heart rate does not tank the score",
          no_hr["state"] == "ok" and abs((no_hr["score"] or 0) - (with_hr["score"] or 0)) <= 8,
          f"{no_hr.get('score')} vs {with_hr.get('score')}")
    check("efficiency is left out without HR, not scored as poor",
          all(f["key"] != "efficiency" for f in no_hr["factors"]))
    finish = assess(today=TODAY, race={**MARATHON, "target": None, "target_seconds": None},
                    activities=runs, sessions=marathon_plan())
    check("finish-only goal still scores", finish["state"] == "ok" and finish["finish_only"] is True)
    check("finish-only offers a way to set a target", bool(finish.get("set_target")))


def test_stable_next_day() -> None:
    runs = weeks_of_running(weekly=62, long_km=32, weeks=12, easy_pace=320, hr=140)
    runs.append(run(18, 21.1, 88 * 60, hr=168, name="City Half", race=True))
    a = assess(today=TODAY, race=MARATHON, activities=runs, sessions=marathon_plan())
    b = assess(today=TODAY + timedelta(days=1), race=MARATHON, activities=runs, sessions=marathon_plan())
    check("score stays put from one day to the next with no new runs",
          a["score"] is not None and b["score"] is not None and abs(a["score"] - b["score"]) <= 2,
          f"{a.get('score')} vs {b.get('score')}")


def test_no_goal() -> None:
    got = assess(today=TODAY, race=None, activities=[], sessions=[])
    check("no goal race is its own state", got["state"] == "no_goal" and got["score"] is None)


if __name__ == "__main__":
    test_well_prepared()
    test_fast_but_short_long_runs()
    test_missed_sessions()
    test_taper()
    test_sparse()
    test_intervals_no_garmin()
    test_missing_hr_and_finish_only()
    test_stable_next_day()
    test_no_goal()
    print(f"\n{len(FAILED)} failed" if FAILED else "\nall passed")
    sys.exit(1 if FAILED else 0)
