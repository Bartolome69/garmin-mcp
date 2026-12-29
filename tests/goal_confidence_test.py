"""Race goal confidence: training in, a readiness score out. No Garmin, no model.

    python tests/goal_confidence_test.py
"""

from __future__ import annotations

import asyncio
import json
import re
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["DAASH_CONFIDENCE"] = "on"   # who gets it is confidence_switch_test.py's

sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))

from confidence_eval import FIXTURES, backtest, fixtures  # noqa: E402
from confidence_personas import Persona, personas, plan_answer  # noqa: E402
from garmin_mcp import confidence_benchmarks as bench  # noqa: E402
from garmin_mcp import goal_confidence, plan_builder, share  # noqa: E402
from garmin_mcp.goal_confidence import (  # noqa: E402
    ALGORITHM, assess, clean_runs, goal_from_plan, planned_weeks, read_target, runs_from_raw, sessions_from_plan)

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


# -- the goal ------------------------------------------------------------------------------------------

def test_targets() -> None:
    def read(text: Any, km: float = 42.195) -> tuple:
        got = read_target(text, km)
        return got["status"], got["seconds"]

    check("a plain time", read("2:40") == ("ok", 9600) and read("2:40:30") == ("ok", 9630))
    check("sub 2:40 means 2:40", all(read(t) == ("ok", 9600) for t in ("sub 2:40", "Sub-2:40", "under 2:40")), str(read("sub 2:40")))
    check("a range is judged by its slower end, and says so",
          all(read(t) == ("ok", 9900) for t in ("2:40 to 2:45", "2:40-2:45", "2:40–2:45"))
          and "slower end, 2:45" in read_target("2:40 to 2:45", 42.195)["note"])
    check("a 5K time", read("22:30", 5) == ("ok", 1350) and read("sub 20:00", 5) == ("ok", 1200))
    check("an hour and minutes over 15 km", read("1:10", 15) == ("ok", 4200))
    check("implausible times are unreadable, not missing",
          all(read(t)[0] == "unreadable" for t in ("1:15", "0:40", "20:00:00", "fast", "2:40 to fast")), str(read("1:15")))
    check("no target is missing", all(read(t) == ("missing", None) for t in (None, "", "  ")))
    check("just finishing is its own answer", all(read(t) == ("finish_only", None) for t in ("finish", "just finish", "to finish")))
    got = assess(today=TODAY, race={**MARATHON, "target": "quick", "target_seconds": None},
                 activities=weeks_of_running(weekly=62, long_km=32), sessions=[])
    check("an unreadable target says so, not that none is set",
          "doesn't read as a finish time" in got["set_target"] and "No target" not in got["set_target"], str(got["set_target"]))


def test_goal_race() -> None:
    today = date(2026, 6, 1)
    later = {"races": [], "upcoming_plan": {"milestones": [{"label": "Autumn Marathon", "date": "2026-10-18", "tier": "goal", "target": "3:10"}]}}
    got = goal_from_plan(later, today)
    check("a race only a later block lists is found", bool(got) and got["date"] == "2026-10-18" and 42 < got["km"] < 42.3 and got["target"] == "3:10", str(got))
    both = {"races": [{"name": "Spring Half", "date": "2026-05-24", "distance_km": 21.1, "tier": "goal"},
                      {"name": "Autumn Marathon", "date": "2026-10-18", "distance_km": 42.2, "tier": "goal"}]}
    got = goal_from_plan(both, today)
    check("a race that's been run gives way to the next goal", bool(got) and got["name"] == "Autumn Marathon", str(got))


# -- what it says about the personas ------------------------------------------------------------------

EVERY = personas()
SAID: dict[str, dict] = {name: assess(**p.inputs()) for name, p in EVERY.items()}


def sentences(x: Any, key: str = "") -> list[str]:
    if isinstance(x, dict):
        return [t for k, v in x.items() if k not in ("url", "title", "what") for t in sentences(v, k)]
    if isinstance(x, (list, tuple)):
        return [t for v in x for t in sentences(v, key)]
    return [x] if isinstance(x, str) else []


FIELDS = {"state", "version", "race", "goal", "score", "score_said", "band", "band_said", "headline", "honest", "estimate", "gap",
          "garmin", "factors", "actions", "next_step", "typical", "past_line", "past_used", "data_note", "how", "targets_from",
          "sources", "weeks_left", "days_left", "finish_only", "set_target", "taper", "evidence_weeks", "result"}


def test_well_formed() -> None:
    for name, got in SAID.items():
        text = " ".join(sentences(got))
        bad = []
        if set(got) != FIELDS:
            bad.append(f"fields {set(got) ^ FIELDS}")
        if got["version"] != ALGORITHM:
            bad.append("version")
        if "this race" in text.lower() or re.search(r"\b(None|nan|inf)\b", text) or re.search(r"(?<![\d–\w])-\d", text.replace(str((got["race"] or {}).get("date")), "")):
            bad.append("words: " + text[:200])
        if "on course for" in text:
            bad.append("share.miles_text would take the time after it for a distance")
        if got["state"] == "ok":
            if not (isinstance(got["score"], int) and 0 <= got["score"] <= 100 and 1 <= len(got["actions"]) <= 3):
                bad.append("score or actions")
            if got["next_step"] != got["actions"][0]["text"] or len({a["key"] for a in got["actions"]}) != len(got["actions"]):
                bad.append("next step")
            if any(not 0 <= f["score"] <= 100 or f["label"] not in ("On track", "Building", "Behind") or not f["line"] for f in got["factors"]):
                bad.append("factors")
        else:
            if got["score"] is not None or got["factors"] or got["estimate"]:
                bad.append("a score where there shouldn't be one")
        e = got["estimate"]
        if e and not e["low"] <= e["seconds"] <= e["high"]:
            bad.append("range")
        if json.loads(json.dumps(got)) != got:
            bad.append("not plain JSON")
        check(f"{name}: well formed", not bad, "; ".join(bad))


def contradicts(got: dict) -> str | None:
    head, band, gap = got["headline"].lower(), got["band"], got["gap"]
    if band == "on_track" and any(w in head for w in ("isn't there", "beyond", "well short", "still coming", "stretch")):
        return "on track over a discouraging headline"
    if band != "on_track" and "training supports" in head or band == "behind" and "you're ahead" in head:
        return "a good headline under a poor band"
    if band == "on_track" and gap and gap["kind"] == "far":
        return "on track over a goal out of reach"
    if band == "on_track" and gap and gap["outside"] and got["weeks_left"] <= 6:
        return "on track over a goal outside the range with little time"
    if (band == "on_track") != (got["score"] >= goal_confidence.ON_TRACK):
        return "band and score"
    return None


def test_band_and_headline_agree() -> None:
    for name, p in EVERY.items():
        if SAID[name]["state"] != "ok":
            continue
        found = []
        for minutes in range(-60, 61, 6):   # and across a range of goals, and days to the race
            for days in (2, 18, 45, 120):
                target = SAID[name]["estimate"]["seconds"] * (1 + minutes / 200)
                got = assess(**{**p.inputs(), "race": {**p.race, "target": None, "target_seconds": int(target),
                                                       "date": (p.today + timedelta(days=days)).isoformat()}})
                if got["state"] == "ok" and contradicts(got):
                    found.append(f"{contradicts(got)}: {got['score']} {got['band_said']} / {got['headline']}")
        check(f"{name}: band and headline agree", not found and not contradicts(SAID[name]), str(found[:2]))


def test_faster_goal_never_helps() -> None:
    for name, p in EVERY.items():
        if SAID[name]["state"] != "ok" or not SAID[name]["estimate"]:
            continue
        mid, scores, mids = SAID[name]["estimate"]["seconds"], [], set()
        for part in (1.2, 1.1, 1.05, 1.02, 1.0, 0.99, 0.97, 0.95, 0.92, 0.88, 0.8):
            got = assess(**{**p.inputs(), "race": {**p.race, "target": None, "target_seconds": int(mid * part)}})
            scores.append(got["score"])
            mids.add(got["estimate"]["seconds"])
        check(f"{name}: a faster goal never raises confidence", scores == sorted(scores, reverse=True), str(scores))
        check(f"{name}: the goal never moves the estimate", len(mids) == 1, str(mids))


def test_more_training_never_hurts() -> None:
    for name, p in EVERY.items():
        if SAID[name]["state"] != "ok":
            continue
        days = {r["startTimeLocal"][:10] for r in p.runs}
        easy = sorted(r["duration"] / r["distance"] for r in p.runs if r["activityName"] == "Easy run")
        pace = easy[len(easy) // 2] * 1000
        extra = []
        for ago in range(2, 57, 7):
            free = next((d for d in (p.today - timedelta(days=ago + i) for i in range(6)) if d.isoformat() not in days
                         and d.isoformat() > min(days)), None)   # older runs would show weeks nobody had seen were thin
            if free:
                extra.append({"activityId": f"x{ago}", "activityName": "Easy run", "activityType": {"typeKey": "running"},
                              "startTimeLocal": f"{free} 18:00:00", "distance": 6000, "duration": 6 * pace, "averageHR": None})
        more = assess(**{**p.inputs(), "activities": [*p.runs, *extra]})
        check(f"{name}: an extra easy run a week never lowers the score", more["score"] >= SAID[name]["score"], f"{more['score']} vs {SAID[name]['score']}")
        kept = assess(**{**p.inputs(), "sessions": [{**s, "status": "done"} if s["status"] == "missed" else s for s in p.sessions]})
        check(f"{name}: doing what was missed never lowers the score", kept["score"] >= SAID[name]["score"], f"{kept['score']} vs {SAID[name]['score']}")
        if p.race["km"] > 30 and SAID[name]["estimate"]:
            races = [r for r in p.runs if r.get("eventType")]
            less = [r for i, r in enumerate(x for x in p.runs if not x.get("eventType") and x["activityName"] == "Easy run") if i % 2]
            rest = [r for r in p.runs if not r.get("eventType") and r["activityName"] != "Easy run"]
            light = assess(**{**p.inputs(), "activities": [*races, *less, *rest]})
            check(f"{name}: less running never gives a faster marathon", not light["estimate"]
                  or light["estimate"]["seconds"] >= SAID[name]["estimate"]["seconds"] - 30,
                  f"{(light['estimate'] or {}).get('said')} vs {SAID[name]['estimate']['said']}")


def test_safe_steps() -> None:
    """No action asks for much more than the last four weeks held, whatever the plan says."""
    for name, p in EVERY.items():
        for days in (30, 60, 150):
            got = assess(**{**p.inputs(), "race": {**p.race, "date": (p.today + timedelta(days=days)).isoformat()}} if p.race else p.inputs())
            if got["state"] != "ok":
                continue
            last = [r for r in clean_runs(runs_from_raw(p.runs)) if (p.today - r["date"]).days < 28]
            longest, week = max(r["km"] for r in last), sum(r["km"] for r in last) / min(4, got["evidence_weeks"])
            bad = []
            for a in got["actions"]:
                m = re.search(r"about (\d+) km", a["text"])
                if a["key"] == "endurance" and m and int(m[1]) > longest + 2.5:
                    bad.append(f"{a['text']} from {longest:.0f}")
                m = re.search(r"(\d+) km (?:a week|next week)", a["text"])
                if a["key"] == "volume" and m and int(m[1]) > max(week * 1.36, week + 5.5):
                    bad.append(f"{a['text']} from {week:.0f}")
            check(f"{name}, {days} days out: steps are safe", not bad, str(bad))
    p = EVERY["marathon-330"]
    jump = [{**s, "planned_km": 36} if s["type"] == "long" else s for s in p.sessions]
    got = assess(**{**p.inputs(), "sessions": jump, "race": {**p.race, "target": "3:05"}, "activities": [
        r for r in p.runs if r["distance"] < 15_000]})
    text = " ".join(a["text"] + a["why"] for a in got["actions"])
    check("a big jump in the runner's own plan is named and shortened", "Your plan has 36 km" in text and "Shorten" in text, text)


def test_states() -> None:
    check("a race in the past is finished, not scored", SAID["after-race"]["state"] == "finished" and SAID["after-race"]["score"] is None)
    check("and says what was run", "3:17" in SAID["after-race"]["result"]["line"], str(SAID["after-race"]["result"]))
    check("beyond a marathon says so and predicts nothing", SAID["ultra"]["state"] == "ultra" and SAID["ultra"]["estimate"] is None)
    check("two runs aren't enough", SAID["sparse"]["state"] == "insufficient" and "1 week" in SAID["sparse"]["data_note"])
    two = SAID["official-two-weeks"]
    check("two weeks says so, with a wider range and nothing on track yet", two["evidence_weeks"] == 2 and "2 weeks" in two["data_note"]
          and two["band"] != "on_track" and two["estimate"]["high"] / two["estimate"]["seconds"] > 1.05, str(two["data_note"]))
    check("odd distances interpolate", SAID["odd-30k"]["state"] == SAID["odd-15k"]["state"] == "ok"
          and "30 km" == SAID["odd-30k"]["race"]["distance"])
    check("finishing is judged as finishing", "finish" in SAID["beginner-finish"]["headline"] and SAID["beginner-finish"]["goal"]["status"] == "finish_only")
    check("a race with no name of its own is named by its distance", "the 10K" in SAID["10k-50"]["headline"], SAID["10k-50"]["headline"])
    nokm = assess(today=TODAY, race={"name": "Mystery run", "date": MARATHON["date"], "km": None}, activities=[], sessions=[])
    check("a race with no distance says that", nokm["state"] == "no_distance" and "how far" in nokm["headline"])


def test_gap() -> None:
    short, early = SAID["very-ambitious-short"], SAID["very-ambitious-early"]
    check("a goal far off is behind, and a time that fits is given", short["band"] == "behind" and short["actions"][0]["key"] == "target"
          and "for a later build" in short["next_step"], short["next_step"])
    check("more weeks never lower it", early["score"] >= short["score"], f"{early['score']} vs {short['score']}")
    ahead = SAID["conservative-goal"]
    check("ahead of the goal: hold steady, nothing else made up", ahead["gap"]["kind"] == "ahead" and len(ahead["actions"]) == 1
          and "Hold steady" in ahead["next_step"], str(ahead["actions"]))
    check("the taper stays calm", all(SAID[n]["actions"][0]["key"] == "taper" and not any(
        a["key"] in ("volume", "endurance", "evidence", "quality") for a in SAID[n]["actions"]) for n in ("taper", "race-week")))
    for name in ("injured", "not-100", "back-from-break"):
        check(f"{name}: no push for more", not any(a["key"] in ("volume", "endurance", "evidence", "quality") for a in SAID[name]["actions"]),
              str(SAID[name]["actions"]))
    g = SAID["marathon-240"]
    check("the gap is the two times as shown", g["estimate"]["said"] == "2:41" and g["gap"]["said"] == "1 minute", str(g["gap"]))


def test_signals() -> None:
    clean, dirty = SAID["clean-twin"], SAID["glitch-duplicate"]
    check("a GPS jump, a duplicate and a watch left on change little", abs(clean["estimate"]["seconds"] - dirty["estimate"]["seconds"]) <= 60
          and abs(clean["score"] - dirty["score"]) <= 4, f"{clean['estimate']['said']}/{clean['score']} vs {dirty['estimate']['said']}/{dirty['score']}")
    check("Korean workout names count as hard sessions", SAID["korean-names"]["estimate"]["basis"] in ("hard", "heart")
          and goal_confidence.HARD_NAME.search("역치 3km"))
    test_heart()


def made_up_line(days: int = 84, *, steady_10k: bool = False, half: str | None = None, hr: bool = True) -> list[dict]:
    """A made-up runner whose pace follows heart rate exactly: 3.0 m/s at 130 bpm and 0.02 m/s more for each beat."""
    rows = []
    def put(ago: int, km: float, beats: int, name: str, peak: int) -> None:
        rows.append({"date": (TODAY - timedelta(days=ago)).isoformat(), "km": km, "seconds": km * 1000 / (3.0 + 0.02 * (beats - 130)),
                     "hr": beats if hr else None, "max_hr": peak if hr else None, "name": name, "type": "running"})
    for week in range(days // 7):
        put(7 * week + 1, 16, 134, "Long run", 146)
        put(7 * week + 3, 10.4, 150, "6x1km", 176)
        put(7 * week + 5, 9, 128, "Running", 140)
        put(7 * week + 6, 8, 130, "Running", 142)
    if steady_10k:
        put(9, 10.1, 148, "Running", 158)
    if half:
        put(20, 21.3, 167, half, 180)
    return rows


def test_heart() -> None:
    """What a backtest showed: a steady 10 km isn't a race, and intervals say more than their average pace."""
    race = {"name": "Made-up Half", "date": (TODAY + timedelta(days=30)).isoformat(), "km": 21.0975}
    at = lambda **k: assess(today=TODAY, race=race, activities=made_up_line(**k), max_hr=180)["estimate"]  # noqa: E731
    plain, steady, no_hr = at(), at(steady_10k=True), at(hr=False)
    # 180 bpm at most, about 90% of it over a half: 162 bpm, 3.64 m/s, 1:36:36.
    check("pace is read on to race heart rate", plain["basis"] == "heart" and abs(plain["seconds"] / 5796 - 1) < 0.04, str(plain))
    check("a steady 10 km well under race heart rate isn't a 10K race", steady["basis"] == "heart"
          and abs(steady["seconds"] / plain["seconds"] - 1) < 0.01, str(steady))
    check("no heart rate falls back to the hard sessions", no_hr["basis"] == "hard" and no_hr["seconds"] > plain["seconds"], str(no_hr))
    raced, session = at(half="City Half"), at(half="Half marathon pace blocks")
    check("a hard half marathon named as one is a race", raced["basis"] == "races", str(raced))
    runs = goal_confidence.clean_runs(goal_confidence.runs_from_raw(made_up_line(half="Half marathon pace blocks")))
    goal_confidence._mark_efforts(runs, [])
    check("a race-pace session isn't one", not any(r["race"] for r in runs), str(session))
    pool = goal_confidence.clean_runs(goal_confidence.runs_from_raw(made_up_line()))
    to = lambda top: goal_confidence._from_heart(pool, TODAY, 21.0975, top)  # noqa: E731
    check("a watch set to a wild maximum is believed only so far", to(230) == to(176 + goal_confidence.HEART_MORE) < to(None))
    p = EVERY["marathon-sub3"]
    once = [r for r in p.runs if r["activityName"] != "Long run"] + [r for r in p.runs if r["activityName"] == "Long run"][:1]
    f = lambda got: next(x["score"] for x in got["factors"] if x["key"] == "endurance")  # noqa: E731
    one = assess(**{**p.inputs(), "activities": once})
    check("one long run counts for less than several", f(one) < f(SAID["marathon-sub3"]), f"{f(one)} vs {f(SAID['marathon-sub3'])}")
    before = SAID["conservative-goal"]["estimate"]["seconds"]
    q = EVERY["conservative-goal"]
    trail = [*q.runs, {"activityId": 5, "activityName": "Hill race", "activityType": {"typeKey": "trail_running"}, "elevationGain": 700,
                       "startTimeLocal": f"{q.today - timedelta(days=5)} 09:00:00", "distance": 21100, "duration": 7500, "eventType": {"typeKey": "race"}}]
    after = assess(**{**q.inputs(), "activities": trail})["estimate"]["seconds"]
    check("one slow trail race barely moves the estimate", after / before < 1.02, f"{after / before:.3f}")
    flip = assess(**{**q.inputs(), "race": {**q.race, "target": "2:50"}})
    quiet = assess(**{**q.inputs(), "race": {**q.race, "target": "2:50"}, "activities": [
        r for r in q.runs if r["startTimeLocal"][:10] < (q.today - timedelta(days=7)).isoformat()]})
    check("a quiet week doesn't flip the verdict", quiet["band"] == flip["band"], f"{flip['score']} then {quiet['score']}")
    edge = goal_confidence._band(74, None, 100, {"band": "on_track", "algorithm": ALGORITHM, "target_seconds": 100})
    check("a score on the edge keeps last week's band only when the gap allows it", edge != "on_track")
    held = goal_confidence._band(56, {"asked": 0.01, "rough": False, "under": 0.01}, 100, {"band": "behind", "algorithm": ALGORITHM, "target_seconds": 100})
    check("and doesn't leave a band by a point", held == "behind")


def test_benchmarks() -> None:
    for dist, km in plan_builder.DISTANCES.items():
        fast = bench.TABLE[dist][0].seconds * 0.8
        slow = bench.TABLE[dist][-1].seconds * 1.2
        prev = None
        for i in range(60):
            got = bench.typical(km, fast + (slow - fast) * i / 59)
            assert_ok = (0 < got["week"][0] < got["week"][1] and 0 < got["long"][0] <= got["long"][1] <= plan_builder.LONG_CAP_KM[dist] + 0.01
                         and (prev is None or got["week"][0] <= prev["week"][0] + 1e-6))
            if not assert_ok:
                check(f"{dist}: ranges hold at any goal", False, str(got))
                break
            prev = got
        else:
            check(f"{dist}: ranges fall with the goal time, are clamped and stay under plan_builder's long run", True)
    check("every row has a source or is marked an assumption", all(r["source"] for r in bench.table_rows()))
    past = EVERY["past-build"].past
    plain, own = bench.typical(42.195, 9900), bench.typical(42.195, 9900, past=past)
    check("past builds move the range toward them, not onto them", own["personal"] and own["week"] != plain["week"]
          and abs(own["week"][0] - plain["week"][0]) < 0.25 * plain["week"][0], f"{plain['week']} {own['week']}")
    far = bench.typical(42.195, 8100, past=past)
    check("a goal far past those builds isn't extrapolated from them",
          bench.personal(past, 42.195, 8100)["week"] <= 1.1 * 71.5, str(far["week"]))
    check("the past line", SAID["past-build"]["past_line"] == "Before your 2:45 you averaged 78 km a week with a 34 km longest run.",
          str(SAID["past-build"]["past_line"]))


def test_miles() -> None:
    for name, got in SAID.items():
        said = share.miles_json({**got, "race": None})
        left = [t for t in sentences(said) if re.search(r"\d[\d.]* km\b|/km\b", t)]
        halves = [t for t in sentences(said) if re.search(r"\d+ km|\bto \d+(?:\.\d+)? mi\b", t) and re.search(r"\bkm\b", t)]
        check(f"{name}: every sentence reads in miles", not left and not halves, str((left + halves)[:2]))
    line = next(f["line"] for f in SAID["conservative-goal"]["factors"] if f["key"] == "endurance")
    check("a count of runs isn't taken for a distance", re.search(r"with (\d+) runs", share.miles_text(line))[1] == re.search(r"with (\d+) runs", line)[1], share.miles_text(line))


def test_faster_run_already_there() -> None:
    p = personas()["official-two-weeks"]
    said = [a["text"] for a in assess(**p.inputs())["actions"]]
    check("two weeks with a hard session in each are told to keep it, not to start one",
          any(t.startswith("Keep one faster run") for t in said) and not any(t.startswith("Make one run a week faster") for t in said), said)


def test_fixtures() -> None:
    check("the answers the apps' tests draw are current (python scripts/confidence_eval.py --fixtures)", FIXTURES.read_text() == fixtures())


def test_backtest() -> None:
    check("no file is silence", backtest(None) == [] and backtest("/nowhere/at/all.json") == [])
    p = EVERY["after-race"]
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(p.runs, f)
    try:
        out = backtest(f.name)
    finally:
        Path(f.name).unlink()
    check("a past race is scored from what came before it", any("weeks before" in x and "ran 3:17" in x and "estimated" in x for x in out), str(out[:3]))


# -- reading it all ------------------------------------------------------------------------------------

def test_payload() -> None:
    from garmin_mcp import server

    p: Persona = EVERY["marathon-240"]
    calls = {"runs": 0}

    async def plan() -> dict:
        return plan_answer(p)

    async def runs(since: date, today: date) -> list:
        calls["runs"] += 1
        return p.runs

    async def broken(*_: Any) -> Any:
        raise RuntimeError("Garmin said no to runner@example.com")

    async def refused() -> dict:
        return {"error": "Garmin isn't answering."}

    async def slow(_km: float) -> int:
        await asyncio.sleep(30)
        return 1

    from garmin_mcp import native
    old = server.get_plan, server._activities_from, native._garmin_prediction, goal_confidence.PREDICTION_WAIT_S
    try:
        server.get_plan, server._activities_from, native._garmin_prediction = plan, runs, slow
        goal_confidence.PREDICTION_WAIT_S = 0.05
        got = asyncio.run(goal_confidence.payload(p.today))
        check("the endpoint's answer matches the persona, and a slow prediction is left behind",
              got["state"] == "ok" and got["garmin"] is None and got["band"] == SAID["marathon-240"]["band"], str(got.get("headline")))
        check("and says what changed this week", bool(got["change"]) and "a week ago" in got["change"]["line"], str(got.get("change")))
        check("sessions and plan weeks come from the plan", sessions_from_plan(plan_answer(p)) and planned_weeks(plan_answer(p)))
        server._activities_from = broken
        got = asyncio.run(goal_confidence.payload(p.today))
        check("runs that can't be read are an error, not thin data", bool(got.get("error")) and got.get("state") == "error" and "example" not in got["error"])
        server._activities_from, server.get_plan = runs, broken
        got = asyncio.run(goal_confidence.payload(p.today))
        check("a plan that can't be read is an error, not no goal", bool(got.get("error")) and "example" not in got["error"])
        server.get_plan = refused
        async def empty() -> dict:
            return {"error": "There's no plan yet.", "source": "none"}
        server.get_plan = empty
        check("nothing scheduled is no goal, not an error", asyncio.run(goal_confidence.payload(p.today)).get("state") == "no_goal")
        server.get_plan = refused
        check("the plan's own words are passed on", asyncio.run(goal_confidence.payload(p.today))["error"] == "Garmin isn't answering.")
    finally:
        server.get_plan, server._activities_from, native._garmin_prediction, goal_confidence.PREDICTION_WAIT_S = old


if __name__ == "__main__":
    for test in [f for n, f in list(globals().items()) if n.startswith("test_")]:
        test()
    print(f"\n{len(FAILED)} failed" if FAILED else "\nall passed")
    sys.exit(1 if FAILED else 0)
