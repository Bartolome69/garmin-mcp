"""Progress's one answer (progress_screen.py), with made-up runners and no Garmin.

What is worth proving: every section is the runner's own numbers or isn't there; the odd runner (three runs, no
heart rate, Intervals.icu, Korean workout names, a watch that sent nonsense, no plan) gets what their runs support;
reps and drift are read only from laps already held and none is asked for; one part failing never takes the rest;
and the paces and distances go out in km whatever the runner's unit.

    .venv/bin/python tests/progress_screen_test.py
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-progress-screen-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"

from garmin_mcp import garmin_cache, native, official_data, progress_screen, units  # noqa: E402
from garmin_mcp import server as server_mod  # noqa: E402
from garmin_mcp.providers.intervals_calendar import garmin_activity  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: Any = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


TODAY = date(2026, 12, 17)      # a Thursday
MONDAY = date(2026, 12, 14)
OWNER = "runner"
_ids = iter(range(5_000, 99_999))


def run(day: date, km: float, pace: float, hr: float | None = 140, name: str = "Morning Run", zones: list[float] | None = None,
        kind: str = "running", **more: Any) -> dict[str, Any]:
    """One row of Garmin's activity list: km, seconds a km, heart rate, and the share of the time in each zone."""
    seconds = km * pace
    row = {"activityId": next(_ids), "activityName": name, "activityType": {"typeKey": kind},
           "startTimeLocal": f"{day.isoformat()} 07:00:00", "distance": km * 1000, "duration": seconds, "movingDuration": seconds}
    if hr:
        row["averageHR"] = hr
    for i, share in enumerate(zones or [], start=1):
        row[f"hrTimeInZone_{i}"] = share * seconds
    return {**row, **more}


def history(weeks: int = 14, hr: bool = True, names: tuple[str, str, str] = ("Tempo", "Intervals 6 x 800 m", "Long run")) -> list[dict]:
    """Four runs a week for so many weeks, the easy pace 2 s/km quicker each week at the same heart rate."""
    out = []
    for i in range(weeks):
        monday = MONDAY - timedelta(weeks=i)
        rows = [(0, 8, 340 + 2 * i, 140, "Morning Run", [.5, .4, .1, 0, 0]), (2, 10, 300, 158, names[0] if i % 2 else names[1], [.2, .3, .2, .2, .1]),
                (3, 8, 340 + 2 * i, 140, "Morning Run", [.5, .4, .1, 0, 0]), (6, 24 - i, 350, 145, names[2], [.3, .6, .1, 0, 0])]
        out += [run(monday + timedelta(days=d), km, pace, bpm if hr else None, name, z if hr else None)
                for d, km, pace, bpm, name, z in rows if monday + timedelta(days=d) <= TODAY]
    return out


def lap(km: float, pace: float, hr: float, mark: str | None = None) -> dict[str, Any]:
    return {"distance": km * 1000, "duration": km * pace, "averageHR": hr, **({"intensityType": mark} if mark else {})}


def reps(n: int, km: float, pace: float, hr: float) -> dict[str, Any]:
    laps = [lap(2, 360, 130, "WARMUP")]
    for _ in range(n):
        laps += [lap(km, pace, hr, "INTERVAL"), lap(.2, 500, 140, "RECOVERY")]
    return {"lapDTOs": [*laps, lap(1, 370, 135, "COOLDOWN")]}


def steady(km: int, pace: float, start: float, end: float) -> dict[str, Any]:
    return {"lapDTOs": [lap(1, pace, start + (end - start) * i / (km - 1)) for i in range(km)]}


def held(rows: dict[int, dict]) -> None:
    garmin_cache.clear()
    for aid, laps in rows.items():
        garmin_cache.put(OWNER, "activity_splits", str(aid), laps, None)


def named(rows: list[dict], word: str) -> list[dict]:
    return [a for a in rows if word in a["activityName"]]


def session(sid: int, day: date, kind: str, km: float, status: str) -> dict[str, Any]:
    return {"schedule_id": sid, "date": day.isoformat(), "name": f"{kind.title()} run", "type": kind, "sport": "run",
            "planned_km": km, "actual_km": km if status == "done" else None, "status": status}


class APlan:
    """A 12-week plan that began four weeks ago: a long run every Sunday, 20 km up to 32 km, the race on the last."""

    def __init__(self, written: int = 12) -> None:
        from garmin_mcp.domain import plan_frame

        start = MONDAY - timedelta(weeks=4)
        kms = [20, 22, 24, 18, 26, 28, 30, 32, 31, 20, 14, 42]
        self.frame = plan_frame.build_frame(start=start, phases=["Base"] * 4 + ["Build"] * 4 + ["Taper"] * 4, km=[60.0] * 12,
                                            race_date=start + timedelta(weeks=12, days=-1))
        self.sessions = [{"type": "race" if i == 11 else "long", "date": start + timedelta(weeks=i, days=6), "km": km, "done": i < 4, "title": "City Marathon" if i == 11 else "Long run",
                          "garmin": {"planned_km": km}} for i, km in enumerate(kms[:written])]


ahead: list[tuple] = []
server_mod.session.read_ahead = lambda *a: ahead.append(a)      # what would be read from Garmin, not read


def sections(rows: list[dict], plan: Any = None) -> dict[str, Any]:
    return progress_screen.sections(rows, plan, TODAY, OWNER)


def full_history() -> None:
    rows = history()
    tempo, fast, long = named(rows, "Tempo"), named(rows, "Intervals"), named(rows, "Long run")
    held({**{a["activityId"]: reps(3, 3, 250 + i, 168 + i) for i, a in enumerate(tempo[:4])},
          **{a["activityId"]: reps(6, .8, 225 + i, 172) for i, a in enumerate(fast[:3])},
          **{a["activityId"]: steady(18, 350, 140, 148 + 2 * i) for i, a in enumerate(long[:2])}})
    x = sections(rows, APlan())
    e = x["fitness"]["easy"]
    check("easy pace is at the runner's own median easy heart rate, a point a week, oldest first",
          e["hr"] == 140 and len(e["points"]) == 13 and e["points"][-1] == {"date": MONDAY.isoformat(), "paceSeconds": 340}
          and e["points"][0]["paceSeconds"] == 364, e)
    check("this week's easy time in zones 1 and 2", e["easyShare"] == 90, e["easyShare"])
    q = x["fitness"]["quality"]["kinds"]
    check("reps are grouped by type, oldest first, warm-up and recoveries left out",
          [(k["key"], len(k["points"]), k["points"][-1]["paceSeconds"], k["points"][-1]["hr"]) for k in q]
          == [("threshold", 4, 250, 168), ("intervals", 3, 225, 172)], q)
    l = x["fitness"]["long"]
    by_n = {w["n"]: w for w in l["weeks"]}
    check("long runs are the plan's weeks, run against planned", len(by_n) == 12 and l["byDate"] is False
          and by_n[4] == {"n": 4, "start": (MONDAY - timedelta(weeks=1)).isoformat(), "km": 23.0, "plannedKm": 18.0}, l["weeks"])
    check("this week's long run, still to come, is drawn as planned, not as Monday's easy run",
          by_n[5]["km"] is None and by_n[5]["plannedKm"] == 26.0, by_n[5])
    check("the race isn't a planned long run", by_n[12]["plannedKm"] is None, by_n[12])
    check("its week says the race instead, so the chart has no hole", by_n[12]["race"] == {"title": "City Marathon", "km": 42.0}
          and all("race" not in w for n, w in by_n.items() if n != 12), by_n[12])
    gone, run = APlan(), APlan()
    for plan, done in ((gone, False), (run, True)):
        plan.sessions[2].update(type="race", done=done)
    week3 = lambda plan: next(w for w in sections(rows, plan)["fitness"]["long"]["weeks"] if w["n"] == 3)  # noqa: E731
    check("a race gone by counts only once it has been run", "race" not in week3(gone) and week3(run)["race"]["km"] == 24.0 and week3(run)["km"], week3(run))
    today = APlan()
    today.sessions[4].update(type="race")
    now = next(w for w in sections(rows, today)["fitness"]["long"]["weeks"] if w["n"] == 5)
    check("this week's race, still to come, isn't taken for Monday's easy run", now["km"] is None and now["race"]["km"] == 26.0, now)
    check("the peak is the plan's own longest long runs", l["peak"] == {"low": 30.0, "high": 32.0, "from": 7, "to": 9}, l["peak"])
    check("a plan not written to the end has no peak to promise", sections(rows, APlan(8))["fitness"]["long"]["peak"] is None)
    check("drift is newest first, only for long runs whose laps are held", len(l["drift"]) == 2 and l["drift"][0]["bpm"] < l["drift"][1]["bpm"]
          and l["drift"][0]["date"] > l["drift"][1]["date"], l["drift"])
    r = {row["title"]: row for row in x["records"]}
    check("the records are the longest run and the biggest week", r["Longest run"]["value"] == "23 km"
          and r["Biggest week"]["value"] == "49 km" and r["Biggest week"]["when"] == "Week of 7 Dec", x["records"])
    check("nothing is called a personal best", not any(w in json.dumps(x).lower() for w in ("pb", "personal", "all-time", "all time")))
    check("no race estimate and no best session are sent", "raceEstimate" not in x and "bestSession" not in x)
    nov = [a for a in rows if "2026-11-" in a["startTimeLocal"]]
    check("the recap is last month's own runs against the month before", x["recap"]["month"] == "November"
          and x["recap"]["text"].startswith(f"{round(sum(a['distance'] for a in nov) / 1000)} km in {len(nov)} runs, longest 21 km.")
          and x["recap"]["text"].endswith("more than October."), x["recap"])
    check("nothing was imported, so nothing says so", "backfill" not in x)


def session_names() -> None:
    """Dec 30: hard sessions whose names don't say tempo, threshold or interval were read as easy runs, so a runner with a
    dozen of them was told "1 of 3"."""
    kinds = {"Leeds - Sub-T 3x3km \u00b7 MAR": "tempo", "Leeds - Threshold 5x1km": "tempo", "Leeds - Tempo 6k": "tempo",
             "Leeds - Marathon pace 10k": "tempo", "Leeds - HM pace 3x3km": "intervals", "Leeds - Benchmark 5x1km": "intervals",
             "Leeds - VO2 max 5x3min": "intervals", "Leeds - Hill reps": "intervals", "Leeds - 10km easy + hill sprints": "easy",
             "Leeds - 6km easy + 6x20s strides": "easy", "Leeds - Long 18km w 3x2km sub-T": "long", "Leeds - 10km easy": "easy",
             "Leeds Running": "easy", "Leeds Track Running": "easy", "Leeds": "easy"}
    got = {n: native._run_type({"activityName": n, "locationName": "Leeds"}) for n in kinds}
    check("a finished run's name is read as the plan reads it", got == kinds, {n: k for n, k in got.items() if k != kinds[n]})
    check("a place isn't a kind of run", all(native._run_type({"activityName": f"{p} Running", "locationName": p}) == "easy"
                                             for p in ("Beverly Hills", "Long Beach")))
    check("other languages are read too", native._run_type({"activityName": "Umbral 3x3km"}) == "tempo"
          and native._run_type({"activityName": "Sortie longue 18 km"}) == "long")
    names = ("Leeds - Sub-T 3x3km", "Leeds - Sub-T 4x2km", "Leeds - Sub-T 8x1km", "Leeds - HM pace 3x3km", "Leeds - Sharpener 4x1km")
    rows = [run(TODAY - timedelta(days=7 * i + 1), 12, 270, 150, n, locationName="Leeds") for i, n in enumerate(names)]
    held({a["activityId"]: reps(3, 3, 246, 162) for a in rows})
    x = sections(rows)
    q = (x["fitness"].get("quality") or {}).get("kinds")
    check("three sub-threshold sessions fill Quality", [(k["key"], len(k["points"])) for k in q or []] == [("threshold", 3)], x)

    # Named for the day, not the work: the plan it was run from knows.
    rows = [run(TODAY - timedelta(days=7 * i + 1), 12, 270, 150, "Thursday club") for i in range(3)]
    held({a["activityId"]: reps(3, 3, 246, 162) for a in rows})
    plan = APlan()
    check("a run nobody named isn't guessed at", "quality" not in sections(rows, plan)["fitness"])
    plan.sessions += [{"type": "tempo", "date": TODAY - timedelta(days=7 * i + 1), "km": 12, "done": True, "garmin": {},
                       "activity_id": a["activityId"]} for i, a in enumerate(rows)]
    q = (sections(rows, plan)["fitness"].get("quality") or {}).get("kinds")
    check("a run that was a planned tempo is one, whatever it is called", [(k["key"], len(k["points"])) for k in q or []] == [("threshold", 3)], q)


def laps_not_held() -> None:
    garmin_cache.clear()
    asked = []
    real, server_mod._call = server_mod._call, lambda *a, **k: asked.append(a)
    try:
        x = sections(history())
    finally:
        server_mod._call = real
    check("without held laps there are no reps and no drift, and none is asked for",
          "quality" not in x["fitness"] and x["fitness"]["long"]["drift"] is None and not asked, x["fitness"])
    rows = history()
    whole = {a["activityId"]: {"lapDTOs": [lap(1, 300, 158) for _ in range(10)]} for a in named(rows, "Tempo")}
    held(whole)
    check("a tempo run with nothing but kilometre laps isn't plotted as reps", "quality" not in sections(rows)["fitness"])


def laps_ahead() -> None:
    ids = lambda: [key[1] for key, *_ in ahead]  # noqa: E731
    rows = history()
    hard = sorted(named(rows, "Tempo") + named(rows, "Intervals"), key=lambda a: a["startTimeLocal"], reverse=True)
    long = sorted(named(rows, "Long run"), key=lambda a: a["startTimeLocal"], reverse=True)
    held({})
    ahead.clear()
    x = sections(rows)
    wanted = [str(a["activityId"]) for a in [*hard[:6], *long[:4]]]
    check("the last 6 hard and 4 long runs are read behind the answer, which says so", sorted(ids()) == sorted(wanted) and x["reading"] == 10
          and x["coming"] == [{"key": "quality", "have": 0, "need": 3, "why": "reading"}], (ids(), x.get("coming")))
    held({int(aid): reps(3, 3, 250, 168) for aid in wanted})
    ahead.clear()
    x = sections(rows)
    check("once held, none is read again", not ahead and "reading" not in x and "quality" in x["fitness"], ids())
    held({int(aid): reps(3, 3, 250, 168) for aid in wanted[1:]})
    ahead.clear()
    sections(rows)
    check("a new session is one read", ids() == wanted[:1], ids())
    ahead[0][2]()       # Garmin had nothing
    ahead.clear()
    check("a run Garmin has no laps for isn't asked about on every look", "reading" not in sections(rows) and not ahead, ids())
    held({})
    few = [a for a in rows if a in hard[:2] or a in long]
    ahead.clear()
    sections(few)
    check("few hard runs leave the room to long ones", len(ids()) == 10, ids())
    ahead.clear()
    progress_screen.sections(rows, None, TODAY, None)
    check("an account whose laps aren't kept has none read", not ahead)
    real, progress_screen.gate.cooling = progress_screen.gate.cooling, lambda _o: 60
    x = sections(rows)
    progress_screen.gate.cooling = real
    check("while Garmin is limiting this account, nothing is asked or promised", not ahead and "reading" not in x and "why" not in x["coming"][0], x.get("coming"))


def reading_ahead() -> None:
    """session.read_ahead itself: behind the screen, once at a time, and what it does with a failure."""
    from garmin_mcp import gate as gate_mod
    from garmin_mcp import session as session_mod

    class Client:
        def get_activity_splits(self, aid):
            asked.append((aid, gate_mod.BEHIND.get()))
            if aid == 2:
                return None
            if aid == 3:
                raise RuntimeError("API Error 500")
            return {"lapDTOs": [1]}

    asked, missed = [], []
    s = session_mod.GarminSession()
    s._owner, s.client = OWNER, lambda: Client()
    settle = lambda: session_mod._ahead.submit(lambda: None).result(timeout=20)  # noqa: E731
    garmin_cache.clear()
    for aid in (1, 1, 2, 3):
        s.read_ahead(("laps_ahead", aid), lambda c, aid=aid: c.get_activity_splits(aid), lambda aid=aid: missed.append(aid))
    settle()
    check("laps read ahead are kept, behind the screen on view", garmin_cache.get(OWNER, "activity_splits", "1") == (True, {"lapDTOs": [1]})
          and all(behind for _, behind in asked) and [a for a, _ in asked].count(1) == 1, asked)
    check("an empty answer and a failure are both noted", missed == [2, 3], missed)

    def turned_away(_fn):
        try:
            raise gate_mod.GarminBusy("busy")
        except gate_mod.GateError as exc:
            raise session_mod.GarminError(str(exc)) from None

    s.run = turned_away
    s.read_ahead("later", lambda c: c, lambda: missed.append("later"))
    settle()
    check("a read the gate turned away says nothing about the run", missed == [2, 3] and not s._reading_ahead, missed)

    store_user, progress_screen.store.get_user = progress_screen.store.get_user, lambda _o: None
    ahead.clear()
    asked.clear()
    progress_screen.read_laps(["9"], OWNER)
    check("someone who has left since has nothing read", ahead[0][1](Client()) is True and not asked, asked)
    progress_screen.store.get_user = store_user


def new_runner() -> None:
    rows = [run(TODAY - timedelta(days=d), km, 380, 150) for d, km in ((1, 5), (4, 4), (8, 6))]
    x = sections(rows)
    check("three runs: no fitness trend, no recap", "easy" not in x.get("fitness", {}) and "recap" not in x, x)
    check("and their longest run is still theirs", x["records"][0] == {"title": "Longest run", "date": rows[2]["startTimeLocal"][:10], "value": "6 km"}, x)
    check("one run: nothing but what is still to come", set(sections(rows[:1])) == {"coming"}, sections(rows[:1]))
    soon = {c["key"]: c for c in x["coming"]}
    check("and what is still to come says how far along it is", soon["easy"] == {"key": "easy", "have": 2, "need": 4}
          and soon["quality"] == {"key": "quality", "have": 0, "need": 3}
          and soon["recap"] == {"key": "recap", "have": 0, "need": 3, "month": "January", "from": "2027-02-01"} and "long" not in soon, soon)
    early = {c["key"]: c for c in sections([run(date(2026, 12, d), 6, 380, 150) for d in (5, 9)])["coming"]}
    check("running since the first week of this month: this month is the one that will be told",
          early["recap"] == {"key": "recap", "have": 2, "need": 3, "month": "December", "from": "2027-01-01"}, early)
    weekly = [run(MONDAY - timedelta(weeks=i), 8, 380, 150) for i in range(12)]
    check("someone who runs every week and never hard isn't told to wait for reps", "coming" not in sections(weekly), sections(weekly).get("coming"))
    tempo = [*weekly, run(TODAY, 8, 300, 165, "Tempo")]
    held({tempo[-1]["activityId"]: reps(3, 2, 250, 168)})
    check("one tempo session opened is one of three", sections(tempo)["coming"] == [{"key": "quality", "have": 1, "need": 3}], sections(tempo).get("coming"))
    check("an account whose laps aren't kept isn't promised reps", "coming" not in progress_screen.sections(tempo, None, TODAY, None))
    held({})
    none = sections([])
    check("no runs: every section still to come, none of it done", set(none) == {"coming"} and all(c["have"] == 0 for c in none["coming"]), none)
    late = [run(date(2026, 11, d), 8, 360) for d in range(18, 30, 2)]
    check("a history that begins half way into last month doesn't speak for the month", "recap" not in sections(late))
    joined = [run(date(2026, 11, d), 8, 360) for d in range(2, 30, 3)]
    check("last month with nothing known before it is said without a comparison",
          sections(joined)["recap"]["text"] == "80 km in 10 runs, longest 8 km.", sections(joined).get("recap"))


def no_heart_rate() -> None:
    held({})
    x = sections(history(hr=False))
    check("no heart rate: no easy trend, and the long runs, records and recap stay",
          set(x["fitness"]) == {"long"} and x["records"] and x["recap"], x)
    check("and the easy trend says it is waiting for heart rate, not for more runs", x["coming"][0] == {"key": "easy", "have": 0, "need": 4, "why": "heart_rate"}, x["coming"])


def intervals_icu() -> None:
    rows = [garmin_activity({"id": f"i{n}", "name": "Long run" if d == 6 else "Easy", "type": "Run", "distance": km * 1000, "moving_time": km * 345,
                             "elapsed_time": km * 360, "start_date_local": f"{(MONDAY - timedelta(weeks=w) + timedelta(days=d)).isoformat()}T07:00:00",
                             "average_heartrate": 142})
            for n, (w, d, km) in enumerate((w, d, km) for w in range(1, 13) for d, km in ((1, 9), (3, 9), (6, 18)))]
    x = sections(rows)
    check("Intervals.icu: easy pace on moving time, long runs, records and recap",
          x["fitness"]["easy"]["points"][-1]["paceSeconds"] == 345 and x["fitness"]["long"]["byDate"] and x["records"] and x["recap"], x)
    check("its list has no zones, so no share of easy time", x["fitness"]["easy"]["easyShare"] is None)
    check("its ids go through as they are", native.run_rows(rows)[0]["id"].startswith("i"))


def official_garmin() -> None:
    at = lambda d: int(datetime.fromisoformat(f"{d.isoformat()}T07:00:00+00:00").timestamp())  # noqa: E731
    sent = [official_data.connect_activity({"activityId": n, "activityType": "RUNNING", "activityName": "Run", "startTimeInSeconds": at(TODAY - timedelta(days=n)),
                                            "startTimeOffsetInSeconds": 0, "durationInSeconds": 2400, "distanceInMeters": 7000,
                                            "averageHeartRateInBeatsPerMinute": 146}) for n in range(1, 6)]
    x = sections(sent)
    check("Garmin's official route, days after joining: records only, no trend and no recap", set(x) - {"fitness"} == {"records", "coming"}, x)
    past = [official_data.connect_activity({"activityId": official_data.IMPORTED_IDS + at(TODAY - timedelta(days=d)), "activityType": "running",
                                            "activityName": "Run", "startTimeInSeconds": at(TODAY - timedelta(days=d)), "durationInSeconds": 2400,
                                            "distanceInMeters": 7000}) for d in range(10, 40, 3)]
    check("runs imported from Garmin's file say so, in weeks", sections([*sent, *past])["backfill"] == {"weeks": 5, "source": "Garmin Connect"},
          sections([*sent, *past]).get("backfill"))


def korean_names() -> None:
    rows = history(names=("템포런 8km", "인터벌 6회", "장거리 러닝"))
    held({a["activityId"]: reps(3, 3, 255, 168) for a in named(rows, "템포")[:3]})
    x = sections(rows)
    check("Korean names: tempo, intervals and long runs are read as they are, and stay out of the easy pace",
          x["fitness"]["easy"]["hr"] == 140 and x["fitness"]["quality"]["kinds"][0]["key"] == "threshold"
          and [r["type"] for r in native.run_rows(rows)[:3]] == ["intervals", "easy", "long"] or x, [r["type"] for r in native.run_rows(rows)[:3]])


def bad_data() -> None:
    held({})
    good = history()
    day = TODAY - timedelta(days=3)
    bad = [run(day, 0, 300) | {"distance": 0}, run(day, 900, 300), run(day, 30, 20), run(day, 2, 4000), run(TODAY + timedelta(days=1), 40, 300),
           run(day, 60, 300, kind="cycling"), {"activityId": 1}, run(day, 40, 300) | {"distance": "far"}, run(day, 9, 340) | {"startTimeLocal": "never"}]
    check("nonsense changes nothing: no distance, 900 km, 20 s/km, tomorrow, a ride, no date", sections([*good, *bad]) == sections(good))
    odd = [run(MONDAY - timedelta(weeks=i), 8, 340, hr) for i, hr in enumerate((20, 255, 140, 140, 140, 140))]
    e = sections(odd)["fitness"]["easy"]
    check("a heart rate no runner has isn't read", e["hr"] == 140 and len(e["points"]) == 4, e)
    quick = [*good, run(day, 10, 200, 185)]
    check("an all-out run nobody named doesn't pull the easy line", sections(quick)["fitness"]["easy"]["points"] == sections(good)["fitness"]["easy"]["points"])


def distances() -> None:
    rows = history()
    rows += [run(TODAY - timedelta(days=10), 10.2, 246, name="City 10K race"), run(TODAY - timedelta(days=20), 10.4, 230), run(TODAY - timedelta(days=30), 21.3, 270, name="Half marathon race")]
    r = {row["title"]: row for row in sections(rows)["records"]}
    check("a race counts at its distance, and a run 400 m over it doesn't", (r["Fastest 10K"]["value"], r["Fastest 10K"]["when"]) == ("41:49", "7 Dec, a race"), r)
    check("an easy 5 km, slower than their own 10K, isn't their fastest 5K", "Fastest 5K" not in {
        row["title"] for row in sections([*rows, run(TODAY - timedelta(days=8), 5, 330)])["records"]})
    check("past an hour the seconds are kept", r["Fastest half marathon"]["value"] == "1:35:51", r)


async def answers() -> None:
    rows = history()
    plan, view = APlan(), {"today": TODAY.isoformat(), "weeks": [], "plan": None, "block": None, "trends": {"caption": "20 km easy"}}

    async def good_plan(_today):
        return plan

    async def good_view(_today, _coach, _plan):
        return view

    async def good_runs(since, _today):
        asked.append(since)
        return rows

    def fails(exc):
        async def failing(*_a, **_k):
            raise exc
        return failing

    asked: list[date] = []
    native._plan, native.plan_payload, native._activities = good_plan, good_view, good_runs
    held({})
    x = await progress_screen.payload(TODAY)
    check("the answer is the plan with its sections, and 12 weeks of runs", x["plan"]["progress"]["records"] and x["plan"]["trends"] == view["trends"]
          and x["runs"][-1]["date"] >= (TODAY - timedelta(weeks=12)).isoformat() and "missing" not in x, x.keys())
    check("one list is read, back to the month before last month's", asked == [min(TODAY - timedelta(weeks=12), date(2026, 10, 1))], asked)
    check("the sections aren't left on the plan everybody shares", "progress" not in view)

    real = progress_screen.easy
    progress_screen.easy = lambda *_: 1 / 0
    y = await progress_screen.payload(TODAY)
    progress_screen.easy = real
    check("one section failing leaves the others", "easy" not in y["plan"]["progress"]["fitness"] and y["plan"]["progress"]["records"] == x["plan"]["progress"]["records"])

    native._plan = fails(native.GarminFailed("busy"))
    y = await progress_screen.payload(TODAY)
    check("the plan failing leaves the runs, and says so", y["missing"] == ["plan"] and y["plan"]["plan"] is None and y["runs"] == x["runs"]
          and y["plan"]["progress"]["fitness"]["long"]["byDate"], y.get("missing"))
    native._plan, native._activities = good_plan, fails(RuntimeError("timeout"))
    y = await progress_screen.payload(TODAY)
    check("the runs failing leaves the plan, and says so", y["missing"] == ["runs"] and "coming" not in y["plan"]["progress"] and y["runs"] == [] and y["plan"]["trends"] == view["trends"], y)
    native._plan = fails(RuntimeError("timeout"))
    for name, exc in (("both failing is Garmin not answering", native.GarminFailed), ("a sign-in that ended is said, not hidden", native.Reconnect)):
        if exc is native.Reconnect:
            native._plan, native._activities = good_plan, fails(native.Reconnect())
        try:
            await progress_screen.payload(TODAY)
            check(name, False, "answered")
        except exc:
            check(name, True)

    native._plan, native._activities = good_plan, good_runs
    body = await progress_screen.payload(TODAY)
    token = units.use(True)
    try:
        sent = progress_screen.answer(body)
    finally:
        units.reset(token)
    said = json.loads(sent.body)
    check("a runner on miles gets the plan's words in miles, and the runs and sections in km for the app to turn",
          sent.headers["X-Daash-Units"] == "mi" and said["plan"]["trends"]["caption"] == "12.4 mi easy"
          and said["plan"]["progress"] == json.loads(json.dumps(body["plan"]["progress"])) and said["runs"] == body["runs"], said["plan"]["trends"])


async def suunto_and_polar() -> None:
    async def no_plan(_today):
        raise native.GarminFailed("Suunto has no calendar Daash can read.")

    at = lambda d: datetime.fromisoformat(f"{d.isoformat()}T07:00:00+00:00")  # noqa: E731
    days = [TODAY - timedelta(days=2 * i) for i in range(45)]
    suunto = [{"workoutKey": f"s{i}", "activityId": 1, "startTime": at(d).timestamp() * 1000, "totalDistance": 9000, "totalTime": 3060,
               "hrdata": {"workoutAvgHR": 143}} for i, d in enumerate(days)]
    polar = [{"id": f"p{i}", "sport": "RUNNING", "start_time": f"{d.isoformat()}T07:00:00", "distance": 9000, "duration": "PT51M",
              "heart_rate": {"average": 143}} for i, d in enumerate(days[:15])]

    async def exercises(_user):
        return polar

    kept = native._plan, server_mod._on_suunto, server_mod._on_polar, server_mod.SUUNTO.workouts, server_mod._polar_exercises
    native._plan, server_mod.SUUNTO.workouts, server_mod._polar_exercises = no_plan, lambda *_: suunto, exercises
    try:
        for name, on in (("Suunto", "_on_suunto"), ("Polar", "_on_polar")):
            setattr(server_mod, on, lambda: "a-token")
            x = await progress_screen.payload(TODAY)
            setattr(server_mod, on, lambda: None)
            e = (x["plan"]["progress"].get("fitness") or {}).get("easy")
            check(f"{name}: easy pace, records and the runs, and no plan isn't a failure",
                  e and e["points"][0]["paceSeconds"] == 340 and x["plan"]["progress"]["records"] and x["runs"][0]["totalKm"] == 9.0
                  and "missing" not in x, x["plan"]["progress"])
    finally:
        native._plan, server_mod._on_suunto, server_mod._on_polar, server_mod.SUUNTO.workouts, server_mod._polar_exercises = kept


def main() -> int:
    for part in (full_history, session_names, laps_not_held, laps_ahead, reading_ahead, new_runner, no_heart_rate, intervals_icu, official_garmin, korean_names, bad_data, distances):
        part()
    asyncio.run(suunto_and_polar())
    asyncio.run(answers())
    print(f"\n{len(failures)} check(s) failed: {failures}" if failures else "\nall checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
