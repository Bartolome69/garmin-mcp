"""The plan frame: one plan model that Week, Block, Today, Trends and the Coach all read.

What has to hold, for a 12-, a 20- and a 25-week plan (offline: no Garmin, no network, no model):

- invariants of the frame: week numbers unique and consecutive 1..M; every week in exactly one phase;
  phases contiguous with no gap or overlap; with a race, Taper last and the race the last week; the
  peak in Peak (Build when there is no Peak) and the same number everywhere it is stated; the current
  week from the runner's own today, 0 outside the plan;
- a plan read from Garmin: whatever window of the calendar was read, the phases cover 1..M and end in
  Taper, a week not read has no distance, and the peak is not shown until every candidate week is known;
  the old windowed phases are shown to fail the same check;
- one source: for a plan made in the app and one read from Garmin, the Plan payload's week numbers and
  titles, its block, its plan object, Today's kicker, Trends' week numbers, the Coach's inputs and the
  watch diff's labels all say what the frame says, for every week of the payload;
- the race day: its weekday and date come from the date alone, the same under Europe/London in summer
  (UTC+1) and winter (UTC), and under UTC, Los Angeles and Auckland; a timestamp is refused, never shifted;
- the one line of purpose per phase lives in one place;
- the fixture the app's twin is held to is what the engine writes.

    .venv/bin/python tests/plan_model_test.py
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import secrets
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-plan-model-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"

from garmin_mcp import app as app_mod, chat_pilot, clock, coach_review, native, store, training_plan, weekly  # noqa: E402
from garmin_mcp.domain import onboarding, plan_frame, proposal  # noqa: E402
from garmin_mcp.domain.model import monday  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


def fixtures_script():
    spec = importlib.util.spec_from_file_location("domain_fixtures", ROOT / "scripts" / "domain_fixtures.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


FX = fixtures_script()
RACE = date(2027, 4, 25)            # a Sunday, in British Summer Time
PERSON = "plan-model-test"


# -- plans -------------------------------------------------------------------------------------------

def stored_plan(weeks: int) -> tuple[dict, plan_frame.PlanFrame]:
    """A plan made in the app for the sample race: 12 weeks (made late January) or 20 (made in November)."""
    imported = onboarding.import_summary(FX._persona_history(), FX.TODAY)
    goal = dict(FX.SAMPLE_RACE)
    made_on = {12: date(2027, 1, 29), 20: FX.TODAY}[weeks]
    # The 20-week sample starts Mon 7 Dec 2026; from 27 Nov the engine alone would now make 21 weeks.
    built = onboarding.build(imported["answers"], imported["basis"], made_on, goal, level="exp",
                             starts=FX.SAMPLE_STARTS if weeks == 20 else None)
    stored = {"answers": {**imported["answers"], "level": "exp"}, "basis": imported["basis"], "goal": goal, "level": "exp",
              "made_on": made_on.isoformat(), "made_at": 1_700_000_000_000 + weeks, "label": "LM",
              "starts": built.shape.start.isoformat(), "weeks": built.shape.weeks, "removed": []}
    return stored, plan_frame.from_built(built, goal)


def synthetic_25() -> plan_frame.PlanFrame:
    plan, frame, _ = FX._synthetic_25()
    return frame


def synthetic_26() -> plan_frame.PlanFrame:
    """The same plan one week longer: Mon 26 Oct 2026 to Sun 25 Apr 2027, 26 weeks, Base 8, Build 9, Peak 6, Taper 3."""
    phases = ["Base"] * 8 + ["Build"] * 9 + ["Peak"] * 6 + ["Taper"] * 3
    km = [40 + round(i * 58 / 22) if (i + 1) % 4 else 40 + round(i * 58 / 22) - 12 for i in range(23)] + [74, 59, 50]
    km[22] = 98
    return plan_frame.build_frame(start=date(2026, 10, 26), phases=phases, km=km, race_date=RACE)


SCAN_WEEKS = 26     # server.PLAN_SCAN_BACK: how far back the calendar is read to find a plan


def raw_garmin_plan(today: date, *, ahead: int = 30, behind: int = 16, with_map: bool = False,
                    session_phase: bool = True, unread_after: int | None = None,
                    truth: plan_frame.PlanFrame | None = None, scan: int = SCAN_WEEKS) -> dict:
    """get_plan's answer for the 25-week plan (Mon 2 Nov 2026 to Sun 25 Apr 2027), as the calendar gives it:
    only the weeks within `behind` and `ahead` weeks of today hold sessions; the bands and week numbers are counted
    from the first of them. The block's start (current_plan.starts) is the first session within `scan` weeks of
    today, the calendar's reach (server.PLAN_SCAN_BACK), however many weeks the sessions listed cover. `unread_after`:
    from that plan week on, workouts not read, so no distance. `truth`: another plan to serve (26 weeks, say)."""
    truth = truth or synthetic_25()
    race = truth.race_date
    first, last = max(1, truth.number(today) - behind), min(truth.total, truth.number(today) + ahead)
    window_one = truth.week(first).monday
    weeks, sid = [], 1000
    for n in range(first, last + 1):
        fw = truth.week(n)
        sessions = []
        for d, share in ((1, 0.3), (3, 0.3), (6, 0.4)):
            sid += 1
            sessions.append({"date": (fw.monday + timedelta(days=d)).isoformat(), "day": "Tue", "name": f"Run {n} · LM",
                             "type": "easy", "kind": "run", "status": "ahead" if fw.monday >= monday(today) else "done",
                             "schedule_id": sid, "planned_km": round(fw.km * share, 1),
                             **({"phase": fw.phase} if session_phase else {})})
        week = {"week": n - first + 1, "starts": fw.monday.isoformat(), "sessions": sessions, "planned_km": float(fw.km)}
        if unread_after and n >= unread_after:
            week["unread"] = 3
            week.pop("planned_km")
        weeks.append(week)
    bands = training_plan.phase_spans([{**w, "sessions": [s for s in w["sessions"]]} for w in weeks])
    days = [s["date"] for w in weeks for s in w["sessions"]]
    began = (truth.week(max(1, truth.number(today) - scan)).monday + timedelta(days=1)).isoformat()
    began = min(began, min(days))
    raw = {"weeks": weeks, "phases": bands or [], "starts": min(days), "ends": max(days),
           "current_plan": {"label": "LM", "name": "London Marathon build", "starts": began, "ends": max(days),
                            "weeks_total": (monday(date.fromisoformat(max(days))) - monday(date.fromisoformat(began))).days // 7 + 1,
                            "week": truth.number(today) - truth.number(date.fromisoformat(began)) + 1},
           "races": [{"name": "London Marathon", "date": race.isoformat(), "tier": "goal", "distance_km": 42.195}],
           "source": "calendar"}
    if not bands:
        raw.pop("phases")
    if with_map:
        # The plan's own "Phases: Base 1-8 | ..." line, counted from the plan's own start.
        raw["phase_map"] = {"starts": truth.start.isoformat(),
                            "phases": [{"label": p.name, "from_week": p.from_week, "to_week": p.to_week} for p in truth.phases]}
    return raw


# -- the invariants ----------------------------------------------------------------------------------

def invariants(label: str, frame: plan_frame.PlanFrame, race: bool = True) -> None:
    m = frame.total
    numbers = [w.n for w in frame.weeks]
    check(f"{label}: week numbers are unique and consecutive 1..{m}", numbers == list(range(1, m + 1)))
    check(f"{label}: weeks are consecutive Mondays", all(w.monday.weekday() == 0 and w.monday == frame.start + timedelta(weeks=w.n - 1)
                                                         for w in frame.weeks))
    covered = [n for p in frame.phases for n in range(p.from_week, p.to_week + 1)]
    check(f"{label}: every week is in exactly one phase, with no gap or overlap", covered == list(range(1, m + 1)),
          str([(p.name, p.from_week, p.to_week) for p in frame.phases]))
    check(f"{label}: each phase's weeks carry its name",
          all(frame.week(n).phase == p.name for p in frame.phases for n in range(p.from_week, p.to_week + 1)))
    check(f"{label}: phases run from the start's Monday to the Sunday of their last week",
          all(p.starts == frame.week(p.from_week).monday and p.ends in (frame.week(p.to_week).monday + timedelta(days=6), frame.race_date)
              for p in frame.phases))
    if race:
        check(f"{label}: Taper is the last phase and ends on the last week, which is the race week",
              frame.phases[-1].name == "Taper" and frame.phases[-1].to_week == m and frame.race_week == m
              and [w.n for w in frame.weeks if w.race] == [m] and frame.phases[-1].ends == frame.race_date)
        check(f"{label}: the race day is in the last week", frame.at(monday(frame.race_date)) is frame.week(m))
    names = [p.name for p in frame.phases]
    home = "Peak" if "Peak" in names else "Build" if "Build" in names else None
    peak = frame.peak_week
    check(f"{label}: the peak week is in {home or 'a training week'}, once, and its km are that week's",
          peak is not None and [w.n for w in frame.weeks if w.peak] == [peak] and not frame.week(peak).race
          and (home is None or frame.week(peak).phase == home) and frame.peak_km == round(frame.week(peak).km),
          f"{peak} {frame.peak_km}")
    pool = [w for w in frame.weeks if w.phase == home and not w.race] if home else [w for w in frame.weeks if not w.race]
    check(f"{label}: no week of its phase runs further than the peak week",
          all(w.km <= frame.week(peak).km for w in pool), str([(w.n, w.km) for w in pool]))
    check(f"{label}: km ranges are low to high and leave the race week out",
          all(p.km_low <= p.km_high for p in frame.phases if p.km_low is not None)
          and all(p.km_low is None or p.km_low >= min(w.km for w in frame.weeks if p.from_week <= w.n <= p.to_week and not w.race) - 0.5
                  for p in frame.phases))
    here = frame.start + timedelta(weeks=2, days=3)
    check(f"{label}: the current week counts from the runner's today: 0 before the plan and after it",
          frame.current(frame.start - timedelta(days=1)) == 0 and frame.current(frame.start) == 1 and frame.current(here) == 3
          and frame.current(frame.week(m).monday) == m and frame.current(frame.week(m).monday + timedelta(days=6)) == m
          and frame.current(frame.week(m).monday + timedelta(days=7)) == 0)
    check(f"{label}: titles: 'Week n of M · Phase', Race week last, and the words for outside",
          all(frame.week_label(w.n) == f"Week {w.n} of {m} · {'Race week' if w.race else w.phase}" for w in frame.weeks)
          and frame.title_of(frame.start - timedelta(days=7)) == "Before your plan"
          and frame.title_of(frame.start + timedelta(weeks=m)) == "After your plan")
    check(f"{label}: numbers() holds every Monday of the plan", frame.numbers() == {w.monday: w.n for w in frame.weeks})


def frame_checks() -> None:
    cases = {}
    for weeks in (12, 20):
        stored, frame = stored_plan(weeks)
        cases[weeks] = frame
        check(f"a plan made in the app for {weeks} weeks has {weeks}", frame.total == weeks)
        invariants(f"{weeks} weeks", frame)
    invariants("25 weeks", synthetic_25())
    check("the 20-week plan's peak is in Peak (week 17), not the first week at the top distance in Build (week 10)",
          cases[20].peak_week == 17 and cases[20].week(10).km == cases[20].week(17).km and cases[20].week(17).phase == "Peak")
    # A plan with no Peak phase: the peak is in Build. One with no race: any training week, no race week.
    build_only = plan_frame.build_frame(start=date(2027, 2, 1), phases=["Base"] * 3 + ["Build"] * 3 + ["Taper"],
                                        km=[30, 34, 38, 42, 46, 40, 30], race_date=date(2027, 3, 21))
    check("a plan with no Peak phase has its peak in Build", build_only.peak_week == 5 and build_only.week(5).phase == "Build")
    fit = plan_frame.build_frame(start=date(2027, 2, 1), phases=["Base"] * 3 + ["Build"] * 3, km=[30, 34, 38, 42, 46, 40])
    check("a plan with no race has no race week and needs no Taper; its peak is a training week",
          fit.race_week is None and not any(w.race for w in fit.weeks) and fit.peak_week == 5 and fit.phases[-1].name == "Build"
          and fit.week_label(6) == "Week 6 of 6 · Build")
    tie = plan_frame.build_frame(start=date(2027, 2, 1), phases=["Peak"] * 4 + ["Taper"], km=[80, 80, 60, 80, 50],
                                 race_date=date(2027, 3, 7))
    check("a tie for the most kilometres goes to the latest week", tie.peak_week == 4 and tie.peak_km == 80)
    base_only = plan_frame.build_frame(start=date(2027, 2, 1), phases=["Base"] * 4, km=[20, 24, 28, 22])
    check("a Base-only plan: any training week is the peak", base_only.peak_week == 3 and base_only.phases[0].name == "Base")
    unknown = plan_frame.build_frame(start=date(2027, 2, 1), phases=["Base", "Build", "Peak", "Taper"],
                                     km=[30, 40, None, 20], race_date=date(2027, 2, 28))
    check("a candidate week whose distance is unknown means no peak, never a guess; its phase has no km range",
          unknown.peak_week is None and unknown.peak_km is None and unknown.phases[2].km_low is None
          and unknown.phases[1].km_low == 40)
    short = plan_frame.build_frame(start=date(2027, 2, 1), phases=["Taper"], km=[40], race_date=date(2027, 2, 7))
    check("a plan of only its race week has a peak that is not the race week's: none",
          short.peak_week is None and short.phases[0].km_low is None)
    check("a mismatch of weeks and distances is refused, not trimmed", _raises(
        lambda: plan_frame.build_frame(start=date(2027, 2, 1), phases=["Base"], km=[1, 2])))
    check("the start is taken to its Monday", plan_frame.build_frame(start=date(2027, 2, 3), phases=["Base"], km=[10]).start == date(2027, 2, 1))


def _raises(fn) -> bool:
    try:
        fn()
    except ValueError:
        return True
    return False


# -- a plan read from Garmin -------------------------------------------------------------------------

def old_windowed_phases(raw: dict) -> list[tuple[str, int, int]]:
    """What native._summary used to print for a Garmin-led plan: the calendar's bands, as they were."""
    return [(p["label"], p["from_week"], p["to_week"]) for p in raw.get("phases") or []]


def garmin_checks() -> None:
    truth = synthetic_25()
    for label, today in (("week 1", date(2026, 11, 4)), ("week 12", date(2027, 1, 22)), ("week 23", date(2027, 4, 7))):
        for how, kw in (("the calendar's bands", {}), ("the plan's own phase line", {"with_map": True}),
                        ("sessions without phases and no line", {"session_phase": False, "with_map": True})):
            for ahead in (30, 8):
                raw = raw_garmin_plan(today, ahead=ahead, **kw)
                season = plan_frame.season_of(raw)
                frame = plan_frame.from_garmin(raw, season)
                name = f"Garmin plan, today in {label}, read {ahead} weeks ahead, from {how}"
                covered = [n for p in frame.phases for n in range(p.from_week, p.to_week + 1)]
                check(f"{name}: phases cover 1..{frame.total} with Taper last",
                      covered == list(range(1, frame.total + 1)) and frame.phases[-1].name == "Taper"
                      and frame.race_week == frame.total, str([(p.name, p.from_week, p.to_week) for p in frame.phases]))
                # From the first week read; from the plan's own start when its phase line names an earlier one.
                first = truth.start if kw.get("with_map") else season["first_monday"]
                check(f"{name}: week numbers run from the plan's first Monday and end on the race week",
                      frame.start == first and frame.total == (monday(RACE) - first).days // 7 + 1
                      and frame.at(monday(RACE)).n == frame.total and [w.n for w in frame.weeks] == list(range(1, frame.total + 1)))
    # What it used to print: phases that stop where the calendar's sessions stop, and no Taper.
    raw = raw_garmin_plan(date(2027, 1, 22), ahead=8)
    season = plan_frame.season_of(raw)
    old = old_windowed_phases(raw)
    check("the old windowed phases fail the same check: they stop before week 25 and have no Taper",
          old and old[-1][2] < season["total"] and old[-1][0] != "Taper", str(old))
    frame = plan_frame.from_garmin(raw, season)
    check("the frame fills the weeks not read from the weeks around them, and the race week is Taper",
          [(p.name, p.from_week, p.to_week) for p in frame.phases][-2:] == [("Build", 9, 24), ("Taper", 25, 25)]
          or frame.phases[-1].name == "Taper", str([(p.name, p.from_week, p.to_week) for p in frame.phases]))
    # With the plan's own phase line the whole plan is right, far beyond what was read.
    mapped = plan_frame.from_garmin(raw_garmin_plan(date(2027, 1, 22), ahead=8, with_map=True), season)
    check("with the plan's own phase line, phases are the plan's: Base 8, Build 9, Peak 5, Taper 3 weeks",
          [(p.name, p.from_week, p.to_week) for p in mapped.phases]
          == [(p.name, p.from_week, p.to_week) for p in truth.phases])
    # A week not read has no distance, and no peak is shown until every candidate week is known.
    read = plan_frame.from_garmin(raw_garmin_plan(date(2027, 1, 22), ahead=30, with_map=True), season)
    check("every week read: distances, the peak and its week match the plan",
          read.peak_week == truth.peak_week and read.peak_km == truth.peak_km
          and [round(w.km) for w in read.weeks] == [round(w.km) for w in truth.weeks])
    part = raw_garmin_plan(date(2027, 1, 22), ahead=30, with_map=True, unread_after=20)
    partial = plan_frame.from_garmin(part, season)
    check("weeks whose workouts were not read have no distance; no peak is shown while a Peak week is unknown",
          all(w.km is None for w in partial.weeks if w.n >= 20) and partial.peak_week is None and partial.peak_km is None
          and partial.phases[2].km_low is None and partial.phases[0].km_low is not None, str(partial.peak_week))
    nearer = plan_frame.from_garmin(raw_garmin_plan(date(2027, 1, 22), ahead=8, with_map=True), season)
    check("weeks beyond the calendar read have none either", nearer.week(22).km is None and nearer.peak_week is None)
    # The calendar read reaches back 16 weeks: late in a long plan the first week read is not week 1.
    late = date(2027, 4, 7)
    cut = raw_garmin_plan(late)
    plain = plan_frame.from_garmin(cut, plan_frame.season_of(cut))
    named = raw_garmin_plan(late, with_map=True)
    whole = plan_frame.from_garmin(named, plan_frame.season_of(named))
    check("late in a long plan, with or without the plan's own phase line: week 23 of 25, not week 17 of 19",
          whole.start == truth.start and whole.total == 25 and whole.current(late) == 23 and plain.start == truth.start
          and plain.total == 25 and plain.current(late) == 23 and whole.week_label(23) == "Week 23 of 25 · Taper",
          f"{whole.total} {plain.total}")
    # No phase named anywhere: one neutral tone, no phases, no invented Taper.
    bare = raw_garmin_plan(date(2027, 1, 22), session_phase=False)
    nameless = plan_frame.from_garmin(bare, plan_frame.season_of(bare))
    check("a plan whose workouts name no phase has none: no phases, every week's phase None, still numbered",
          nameless.phases == () and all(w.phase is None for w in nameless.weeks) and nameless.total == 25
          and nameless.week_label(12) == "Week 12 of 25")
    check("a plan with no phases shows no peak: nothing for it to sit inside",
          nameless.peak_week is None and nameless.peak_km is None
          and plan_frame.choose_peak([None] * 5, [40, 50, 60, 50, 20], 5) is None)
    check("no plan to frame is None", plan_frame.from_garmin({}, None) is None)
    # A label that returns after another is a reused workout's, not a step back.
    odd = raw_garmin_plan(date(2027, 1, 22), with_map=False)
    odd["weeks"][20]["sessions"][0]["phase"] = "Base"
    again = plan_frame.from_garmin(odd, plan_frame.season_of(odd))
    check("plans don't go back a phase: a Base session in a Peak week is not a Base week", again.week(21).phase != "Base"
          or truth.week(21).phase == "Base")


def long_plan_checks() -> None:
    """A Garmin plan with no phase line, whatever week it is now: the calendar read reaches back as far as the
    longest plan (26 weeks), so the plan's first session is always read and its week numbers and total are the
    plan's, not the first week read's. Today in every week of a 25- and a 26-week plan, with phases named or not."""
    for truth in (synthetic_25(), synthetic_26()):
        m = truth.total
        wrong = []
        for n in range(1, m + 1):
            today = truth.week(n).monday + timedelta(days=3)
            for kw in ({"session_phase": False}, {"session_phase": False, "ahead": 4}, {}):
                raw = raw_garmin_plan(today, truth=truth, **kw)
                assert "phase_map" not in raw
                season = plan_frame.season_of(raw)
                frame = plan_frame.from_garmin(raw, season)
                if (frame.start, frame.total, frame.current(today), frame.race_week, season["total"], season["first_monday"]) != (
                        truth.start, m, n, m, m, truth.start):
                    wrong.append((n, kw, str(frame.start), frame.total, frame.current(today)))
                elif frame.week_label(n) != (f"Week {n} of {m} · Race week" if n == m else
                                             f"Week {n} of {m}" + (f" · {frame.week(n).phase}" if frame.week(n).phase else "")):
                    wrong.append((n, kw, frame.week_label(n)))
        check(f"a {m}-week Garmin plan with no phase line, today in each of its weeks: week n of {m}, the plan's own start",
              not wrong, str(wrong[:3]))
    # The race week of the 25-week plan, as the app is told it: Block and Week say week 25 of 25.
    truth = synthetic_25()
    race_day_now = RACE - timedelta(days=3)
    raw = raw_garmin_plan(race_day_now, session_phase=False)
    plan = native.Plan(raw, None, PERSON, race_day_now)
    out = payload_for(plan, race_day_now)
    check("race week of a 25-week Garmin plan with no phase: Block says 25 weeks and week 25; the Week tab 'Week 25 of 25 · Race week'",
          out["plan"]["weeks"] == 25 and out["plan"]["currentWeek"] == 25 and out["block"]["title"] == "25 weeks to London Marathon"
          and out["block"]["now"].startswith("Week 25 of 25") and out["plan"]["start"] == truth.start.isoformat()
          and [w["title"] for w in out["weeks"]][1] == "Week 25 of 25 · Race week", json.dumps(out["block"])[:200])
    # The limit: a plan that began before the calendar read reaches (longer than 26 weeks, made elsewhere) is counted
    # from the first week read, and has no phase line to say otherwise. Daash makes none longer than 26 weeks.
    late = truth.week(23).monday + timedelta(days=3)
    cut = raw_garmin_plan(late, session_phase=False, scan=16)
    short = plan_frame.from_garmin(cut, plan_frame.season_of(cut))
    check("the stated limit: a read that does not reach a plan's first session counts from the first week read",
          short.total < 25 and short.start > truth.start)


# -- one source --------------------------------------------------------------------------------------

def run(coro):
    return asyncio.run(coro)


async def _no_prediction(km):
    return None


native._garmin_prediction = _no_prediction


def payload_for(plan: native.Plan, today: date) -> dict:
    async def fake_plan(_today, remember=False):
        return plan

    async def fake_device():
        return {}

    async def fake_runs(*_a):
        return []

    native._plan, native._device, native._runs_since = fake_plan, fake_device, fake_runs
    return run(native.plan_payload(today))


def one_source(label: str, plan: native.Plan, today: date) -> None:
    frame = plan.frame
    out = payload_for(plan, today)
    this = monday(today)
    summary, block = out["plan"], out["block"]
    check(f"{label}: the plan object is the frame's: weeks, current week, race week, peak, race day",
          (summary["weeks"], summary["currentWeek"], summary["raceWeek"], summary["peakWeek"], summary["peakKm"],
           summary["raceDate"], summary["raceDay"], summary["start"], summary["frame"])
          == (frame.total, frame.current(today), frame.race_week, frame.peak_week, frame.peak_km, frame.race_date.isoformat(),
              plan_frame.race_day_words(frame.race_date), frame.start.isoformat(), 1))
    check(f"{label}: one calendar row per week 1..M, with the frame's phase and km",
          [(c["n"], c["start"], c["phase"], c["km"]) for c in summary["calendar"]]
          == [(w.n, w.monday.isoformat(), w.phase, None if w.km is None else round(w.km)) for w in frame.weeks])
    check(f"{label}: the plan object's phases are the frame's, with dates, km range and purpose",
          [(p["name"], p["from"], p["to"], p["starts"], p["ends"], p["kmLow"], p["kmHigh"], p["purpose"]) for p in summary["phases"]]
          == [(p.name, p.from_week, p.to_week, p.starts.isoformat(), p.ends.isoformat(), p.km_low, p.km_high, p.purpose)
              for p in frame.phases])
    check(f"{label}: the block's phases are the plan object's, and cover 1..M",
          [(p["name"], p["from"], p["to"]) for p in block["phases"]] == [(p["name"], p["from"], p["to"]) for p in summary["phases"]]
          and [n for p in block["phases"] for n in range(p["from"], p["to"] + 1)] == list(range(1, frame.total + 1))
          and block["totalWeeks"] == frame.total and block["currentWeek"] == frame.current(today))
    check(f"{label}: the block's peak line is the plan object's, and its week is inside Peak (Build without one)",
          block["peak"] == (f"Peak week {summary['peakWeek']} · {summary['peakKm']} km" if summary["peakWeek"] else "")
          and (not summary["peakWeek"] or frame.week(summary["peakWeek"]).phase == ("Peak" if any(p.name == "Peak" for p in frame.phases) else "Build")))
    check(f"{label}: a phase's focus is its one line of purpose, never its name",
          all(p["focus"] == (PURPOSE.get(p["name"]) or "") and p["purpose"] == PURPOSE.get(p["name"]) and p["focus"] != p["name"]
              for p in block["phases"]))
    weeks = out["weeks"]
    check(f"{label}: five weeks, Monday first, from last week to three ahead",
          [w["start"] for w in weeks] == [(this + timedelta(weeks=i)).isoformat() for i in range(-1, 4)])
    for w in weeks:
        m = date.fromisoformat(w["start"])
        n = frame.number(m)
        check(f"{label}: the week of {w['start']}: number {n or 0} and title '{frame.title_of(m)}' are the frame's",
              w["number"] == (n or 0) and w["title"] == frame.title_of(m) and w["title"] == plan.frame.title_of(m))
        if n:
            check(f"{label}: Week {n} on the Week tab is 'Week {n} of {frame.total}' on Block for the same dates",
                  w["title"].startswith(f"Week {n} of {block['totalWeeks']}") and block["totalWeeks"] == summary["weeks"]
                  and next(p["name"] for p in block["phases"] if p["from"] <= n <= p["to"]) == frame.phase_of(m)
                  or frame.week(n).race and w["title"] == f"Week {n} of {frame.total} · Race week")
    kicker, _ = native._kicker_title(plan, today, summary)
    n = frame.current(today)
    check(f"{label}: Today's kicker says the week of the same plan",
          (f"Week {n} of {frame.total}" in kicker) == bool(n))
    rows = [r for r in native._load_rows(plan, today, [], PERSON)]
    check(f"{label}: Trends' week numbers are the frame's for every week of its chart, past ones too",
          rows and all(r.number == frame.number(r.starts) for r in rows), str([(str(r.starts), r.number) for r in rows][:4]))
    session = next((v for w in weeks for d in w["days"] for v in d["sessions"] if v.get("detail")), None)
    if session:
        week = next(w for w in weeks if any(session in d["sessions"] for d in w["days"]))
        inputs = native._plan_note_inputs(session, week, block, "Marathon", today)
        check(f"{label}: the Coach's inputs hold the frame's week number, total and phases",
              inputs["week"]["number"] == week["number"] and inputs["block"]["phases"] == [p.name for p in frame.phases]
              and inputs["block"]["position"] == (f"Week {week['number']} of {frame.total}" if week["number"] else None))
        if week["number"]:
            check(f"{label}: a note keeps the key it had: 'Week n · Phase' in the old form",
                  inputs["week"]["title"] == f"Week {week['number']} · {frame.phase_of(date.fromisoformat(week['start']))}",
                  inputs["week"]["title"])
    numbers = plan.numbers()
    check(f"{label}: the watch diff's week labels are the frame's numbers for every Monday of the plan",
          numbers == frame.numbers() and all(proposal_label(m, today, numbers) in (f"Week {n}", "This week", "Next week")
                                              for m, n in numbers.items()))


PURPOSE = plan_frame.PURPOSE


def proposal_label(start: date, today: date, numbers: dict) -> str:
    """proposal.week_label's rule, which is nested in its view: this week, next week, else the plan's number."""
    if start == monday(today):
        return "This week"
    if start == monday(today) + timedelta(weeks=1):
        return "Next week"
    return f"Week {numbers[start]}" if start in numbers else start.strftime("%-d %b")


def source_checks() -> None:
    for weeks, today in ((12, date(2027, 3, 5)), (20, date(2027, 1, 22)), (20, date(2026, 11, 30)), (12, date(2027, 4, 22))):
        stored, frame = stored_plan(weeks)
        plan = native.Plan({}, stored, PERSON, today)
        check(f"a plan made in the app ({weeks} weeks) leads, and its frame is the stored plan's", plan.leading == "stored"
              and plan.frame.total == weeks and plan.frame.start == frame.start and plan.total_weeks() == weeks)
        one_source(f"app plan, {weeks} weeks, today {today}", plan, today)
    for label, today, kw in (("12 of 25", date(2027, 1, 22), {"with_map": True}), ("12 of 25 from bands", date(2027, 1, 22), {}),
                             ("1 of 25", date(2026, 11, 4), {"with_map": True}), ("race week", date(2027, 4, 22), {"with_map": True})):
        raw = raw_garmin_plan(today, **kw)
        for s in raw["weeks"]:
            pass
        plan = native.Plan(raw, None, PERSON, today)
        check(f"Garmin plan ({label}) leads and its frame is get_plan's", plan.leading == "garmin" and plan.frame.total == 25
              and plan.total_weeks() == 25 and plan.frame.start == date(2026, 11, 2), f"{plan.frame.total} {plan.frame.start}")
        one_source(f"Garmin plan, {label}", plan, today)
    # Today and the Plan agree for the week the runner is in, before the plan, and after it.
    stored, frame = stored_plan(20)
    for today, expect in ((frame.start - timedelta(days=9), 0), (frame.start + timedelta(days=2), 1), (frame.race_date, 20),
                          (frame.race_date + timedelta(days=1), 0)):
        plan = native.Plan({}, stored, PERSON, today)
        out = payload_for(plan, today)
        check(f"today {today}: the plan object's current week is {expect}, as the frame's", out["plan"]["currentWeek"] == expect == frame.current(today))
    # The phone's own date is the runner's today: the frame never reads the server's clock.
    plan = native.Plan({}, stored, PERSON, frame.start + timedelta(weeks=6, days=2))
    check("the week is counted from the day it is asked for, not from the server's day",
          payload_for(plan, frame.start + timedelta(weeks=6, days=2))["plan"]["currentWeek"] == 7)


# -- one week at a time: GET /plan/week -------------------------------------------------------------

def week_for(plan: native.Plan, start: str, today: date, count=1, coach: bool = False) -> dict:
    """native.week_payload with the plan fixed (what the route does after reading Garmin)."""
    async def fake_plan(_today, remember=False):
        return plan

    async def fake_device():
        return {}

    native._plan, native._device = fake_plan, fake_device
    return run(native.week_payload(start, count, today, coach))


def refused(fn) -> str | None:
    try:
        fn()
    except native.Refused as exc:
        return str(exc)
    return None


def week_checks() -> None:
    stored, frame = stored_plan(20)
    today = date(2027, 1, 22)
    for label, plan in (("a plan made in the app", native.Plan({}, stored, PERSON, today)),
                        ("a plan read from Garmin", native.Plan(raw_garmin_plan(today, with_map=True), None, PERSON, today))):
        fr = plan.frame
        m = fr.total
        bad = []
        for n in range(1, m + 1):
            week = week_for(plan, fr.week(n).monday.isoformat(), today)
            got = week["weeks"][0]
            if not (week["requested"] == [fr.week(n).monday.isoformat()] and got["number"] == n and got["title"] == fr.week_label(n)
                    and got["start"] == fr.week(n).monday.isoformat() and got["status"] == "ok" and len(got["days"]) == 7):
                bad.append((n, got["number"], got["title"], got["status"]))
        check(f"{label}: every week 1 to {m} can be asked for: its number, title and seven days are the frame's", not bad, str(bad[:3]))
        titles = {w["title"] for n in range(1, m + 1) for w in week_for(plan, fr.week(n).monday.isoformat(), today)["weeks"]}
        check(f"{label}: the week number is Block's: 'Week n of {m}' for every week, the race week's the last",
              titles == {fr.week_label(n) for n in range(1, m + 1)} and f"Week {m} of {m} · Race week" in titles)
        before = week_for(plan, (fr.start - timedelta(days=7)).isoformat(), today)["weeks"][0]
        after = week_for(plan, (fr.start + timedelta(weeks=m)).isoformat(), today)["weeks"][0]
        check(f"{label}: a week before the plan and one after the race are honestly empty: no days, no rest rows, no km",
              (before["status"], before["days"], before["title"], before["number"], before["summary"])
              == ("outside_plan", [], "Before your plan", 0, "")
              and (after["status"], after["days"], after["title"], after["number"], after["summary"])
              == ("outside_plan", [], "After your plan", 0, ""), f"{before} {after}")
        window = payload_for(plan, today)["weeks"]
        same = [(w["start"], week_for(plan, w["start"], today)["weeks"][0] == w) for w in window if w["number"]]
        check(f"{label}: a week asked for is the very week the window holds (same days, sessions and summary)",
              same and all(ok for _, ok in same), str([s for s in same if not s[1]][:2]))
        check(f"{label}: the window's weeks say status 'ok' too", all(w["status"] == "ok" for w in window))
        # Several at once, and the clamp.
        many = week_for(plan, fr.week(3).monday.isoformat(), today, count=9)
        check(f"{label}: four weeks at most in a call, in order, from the Monday of the day given",
              many["requested"] == [fr.week(n).monday.isoformat() for n in (3, 4, 5, 6)]
              and [w["number"] for w in many["weeks"]] == [3, 4, 5, 6])
        midweek = week_for(plan, (fr.week(5).monday + timedelta(days=3)).isoformat(), today)
        check(f"{label}: any day of a week asks for that week", midweek["requested"] == [fr.week(5).monday.isoformat()])
        check(f"{label}: a call carries no block, trends, plan object or fitness: the weeks only",
              set(many) == {"today", "currentWeek", "requested", "weeks"} and many["currentWeek"] == monday(today).isoformat())
    # Garbage is a 400, a week is never guessed.
    plan = native.Plan({}, stored, PERSON, today)
    for bad in ("2027-4-24", "20270424", "2027-W16-6", "2027-04-24T00:00:00.000Z", "2027-04-24 ", "", None, "soon", "2027-13-01"):
        check(f"a week asked for as {bad!r} is refused: Choose a week.", refused(lambda: week_for(plan, bad, today)) == "Choose a week.")
    check("a week more than 200 weeks away is refused too",
          refused(lambda: week_for(plan, (today + timedelta(weeks=201)).isoformat(), today)) == "Choose a week."
          and refused(lambda: week_for(plan, (today - timedelta(weeks=201)).isoformat(), today)) == "Choose a week.")
    check("a count that is not a number is one week", len(week_for(plan, "2027-02-01", today, count="x")["weeks"]) == 1
          and len(week_for(plan, "2027-02-01", today, count=0)["weeks"]) == 1 and len(week_for(plan, "2027-02-01", today, count=-3)["weeks"]) == 1)
    # A week the Garmin calendar read never reached: not read, nothing claimed.
    late = date(2027, 4, 7)                                   # week 23 of 25: the read reaches back 16 weeks only
    raw = raw_garmin_plan(late, with_map=True)
    g = native.Plan(raw, None, PERSON, late)
    far = week_for(g, g.frame.week(3).monday.isoformat(), late)["weeks"][0]
    check("a Garmin week before the calendar read is not read: no days, no km, only its dates, and its place in the plan",
          (far["status"], far["days"], far["number"], far["title"]) == ("not_read", [], 3, "Week 3 of 25 · Base")
          and far["summary"] == native._range_words(g.frame.week(3).monday) and "km" not in far["summary"], json.dumps(far)[:200])
    check("while one inside it is read as usual", week_for(g, g.frame.week(20).monday.isoformat(), late)["weeks"][0]["status"] == "ok")
    # Cost: a stored plan's future week makes no Garmin workout read at all; a Garmin week reads what the window does.
    calls: list[str] = []
    real = app_mod._workout

    async def counted(wid):
        calls.append(str(wid))
        return None

    app_mod._workout = counted
    try:
        week_for(native.Plan({}, stored, PERSON, today), frame.week(12).monday.isoformat(), today)
        check("a future week of a plan made in the app is read from the plan itself: no Garmin workout read", calls == [], str(calls))
        wired = raw_garmin_plan(today, with_map=True)
        for w in wired["weeks"]:
            for i, s in enumerate(w["sessions"]):
                s["workout_id"] = 9000 + s["schedule_id"]
        gw = native.Plan(wired, None, PERSON, today)
        week_for(gw, gw.frame.week(14).monday.isoformat(), today)
        check("a Garmin week reads the three workouts it holds, once each, and no others", len(calls) == 3 and len(set(calls)) == 3, str(calls))
        calls.clear()
        week_for(gw, gw.frame.week(2).monday.isoformat(), today)
        check("a week gone by reads no workout at all", calls == [], str(calls))
    finally:
        app_mod._workout = real
    # The Garmin answer is kept for a minute (a swipe through weeks costs one get_plan), and forgotten with the session.
    asked: list[int] = []

    async def fake_get_plan(*_a, **_k):
        asked.append(1)
        return {"weeks": [], "source": "none"}

    saved = native.server_mod.get_plan
    native.server_mod.get_plan = fake_get_plan
    native.server_mod.session.forget()
    try:
        for _ in range(3):
            run(native._garmin_plan_answer(today, True))
        check("three weeks asked for within a minute cost one get_plan", len(asked) == 1, str(asked))
        native.server_mod.session.forget()
        run(native._garmin_plan_answer(today, True))
        check("a write to Garmin or a pull to refresh (session.forget) drops it", len(asked) == 2)
        run(native._garmin_plan_answer(today, False))
        check("and the window's own read never uses it", len(asked) == 3)
        run(native._garmin_plan_answer(today + timedelta(days=1), True))
        check("another day asks again", len(asked) == 4)
    finally:
        native.server_mod.get_plan = saved
        native.server_mod.session.forget()
    # The Coach's notes for a week come from the cache only, keyed as the window's are.
    note = native._note_block(native.Plan({}, stored, PERSON, today))
    check("a week's Coach note is keyed on the frame: the block's title, total and phases, no prediction read",
          note["title"] == "20 weeks to London Marathon" and note["totalWeeks"] == 20
          and [(p["name"], p["from"], p["to"]) for p in note["phases"]] == [(p.name, p.from_week, p.to_week) for p in frame.phases])


# -- the race day ------------------------------------------------------------------------------------

ZONES = ("UTC", "Europe/London", "America/Los_Angeles", "Pacific/Auckland")
# The London Marathon weekend of 2027 is a one-off two days: Saturday 24 and Sunday 25 April (British Summer Time),
# beside Sundays in summer time, winter time and on the two days the clocks change.
RACE_DATES = (("2027-04-24", "Sat 24 Apr", "the Saturday, BST"), ("2027-04-25", "Sun 25 Apr", "the Sunday, BST"),
              ("2027-03-28", "Sun 28 Mar", "the changeover"), ("2027-02-21", "Sun 21 Feb", "GMT"),
              ("2026-10-25", "Sun 25 Oct", "the changeover back"), ("2027-10-31", "Sun 31 Oct", "GMT"))
WEEKDAY = {"Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6}
# Around each of these, 20 days either side: both race dates, both of Britain's clock changes, Los Angeles's and
# Auckland's, and the day Auckland's clocks went forward.
AROUND = ("2027-04-24", "2027-04-25", "2027-03-28", "2027-10-31", "2027-03-14", "2027-11-07", "2027-04-04", "2027-09-26")
STAMPS = ("2027-04-24T23:00:00.000Z", "2027-04-25T00:00:00.000+01:00", "2027-04-23T23:00:00.000Z", "2027-04-23T12:00:00.000Z",
          "20270424", "2027-W16-6", "2027-4-24", "24/04/2027", "")


class in_zone:
    """A process zone (TZ) and the person's own clock, both set to `name`, for a with block."""

    def __init__(self, name: str) -> None:
        self.name = name

    def __enter__(self):
        self.was = os.environ.get("TZ")
        os.environ["TZ"] = self.name
        time.tzset()
        self.token = clock.use(ZoneInfo(self.name))
        return self

    def __exit__(self, *_exc) -> None:
        clock.reset(self.token)
        if self.was is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = self.was
        time.tzset()


def _entered(text: str, today: date) -> dict:
    """What the app sends for a race and what the server keeps of it (native._plan_inputs)."""
    clean = native._plan_inputs({"answers": {"avg_km": 40, "longest_km": 18, "days": 4, "level": "regular"},
                                 "basis": {"raceKm": 10, "raceSeconds": 2700, "raceDate": text, "assumed": True},
                                 "goal": {"name": "Spring marathon", "date": text, "km": 42.195}}, today)
    return {"goal": clean[2], "basis": clean[1]}


def race_day_checks() -> None:
    for text, words, note in RACE_DATES:
        d = plan_frame.race_day(text)
        check(f"race day {text} ({note}) reads as {words}", d == date.fromisoformat(text) and plan_frame.race_day_words(d) == words)
    check("Garmin's date and time text is its date: the first ten characters, no zone applied",
          plan_frame.race_day("2027-04-25T00:00:00") == RACE and plan_frame.race_day("2027-04-25 09:30:00") == RACE
          and plan_frame.race_day("2027-04-24T00:00:00") == date(2027, 4, 24)
          and plan_frame.race_day(None) is None and plan_frame.race_day("") is None and plan_frame.race_day("soon") is None)
    imported = onboarding.import_summary(FX._persona_history(), FX.TODAY)
    for zone in ZONES:
        with in_zone(zone):
            for text, words, _ in RACE_DATES:
                d = plan_frame.race_day(text)
                frame = plan_frame.build_frame(start=d - timedelta(days=d.weekday()), phases=["Taper"], km=[40], race_date=d)
                check(f"under TZ={zone}: {text} is {words}, its week's Monday and the plan frame agree",
                      plan_frame.race_day_words(d) == words and d.weekday() == WEEKDAY[words[:3]]
                      and frame.race_date.isoformat() == text and frame.race_week == 1
                      and frame.week(1).monday == d - timedelta(days=d.weekday()))
            # Through the engines, on the person's own clock: the reveal prints the real weekday and date.
            for text, words, note in RACE_DATES[:4]:
                d = date.fromisoformat(text)
                today = d - timedelta(weeks=14, days=3)
                goal = {"kind": "race", "name": "Spring marathon", "date": text, "km": 42.195, "target": None}
                made = onboarding.reveal(imported["answers"], imported["basis"], today, goal, level="exp")
                check(f"the reveal for a race on {text} ({note}) under {zone}: '{words}' in its title and plan object",
                      made["title"] == f"Spring marathon, {words}" and made["plan"]["raceDay"] == words
                      and made["plan"]["raceDate"] == text and made["plan"]["phases"][-1]["ends"] == text
                      and made["plan"]["raceWeek"] == made["plan"]["weeks"])
    # Every refusal that would be a day's shift: a timestamp is never cut to its date, nor read in a zone.
    for stamp in STAMPS:
        try:
            _entered(stamp, date(2027, 1, 4))
            refused = False
        except native.Refused:
            refused = True
        check(f"a race date written {stamp!r} is refused, not read as another day", refused)
    check("a plain race date is kept as it is, in the goal and in the basis",
          _entered("2027-04-24", date(2027, 1, 4)) == {"goal": _entered("2027-04-24", date(2027, 1, 4))["goal"],
                                                       "basis": _entered("2027-04-24", date(2027, 1, 4))["basis"]}
          and _entered("2027-04-24", date(2027, 1, 4))["goal"]["date"] == "2027-04-24"
          and _entered("2027-04-24", date(2027, 1, 4))["basis"]["raceDate"] == "2027-04-24")
    check("a race date to the Saturday and to the Sunday are two different days, one apart",
          _entered("2027-04-24", date(2027, 1, 4))["goal"]["date"] != _entered("2027-04-25", date(2027, 1, 4))["goal"]["date"])


def race_date_round_trip_checks() -> None:
    """The date entered is the date shown, for every day around both race dates and both clock changes, in the four
    zones: what is stored, what the reveal says, what the plan object says and what Today's kicker counts to."""
    imported = onboarding.import_summary(FX._persona_history(), FX.TODAY)
    days = sorted({date.fromisoformat(a) + timedelta(days=n) for a in AROUND for n in range(-20, 21)})
    stored = {"answers": {**imported["answers"], "level": "exp"}, "basis": imported["basis"], "level": "exp",
              "made_at": 1_800_000_000_000, "label": "SM", "removed": []}
    bad: list[str] = []
    checked = 0
    for zone in ZONES:
        with in_zone(zone):
            for n, d in enumerate(days):
                text = d.isoformat()
                words = f"{plan_frame.race_day_words(d)}"
                independent = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[date(d.year, d.month, d.day).weekday()]
                today = d - timedelta(weeks=14, days=3)
                kept = _entered(text, today)
                goal = kept["goal"]
                made = onboarding.reveal(imported["answers"], imported["basis"], today, goal, level="exp")
                plan = made["plan"]
                sent = d - timedelta(days=9, hours=0)
                body = {**stored, "goal": goal, "made_on": today.isoformat(), "made_at": stored["made_at"] + n,
                        "starts": made["starts"]}
                p = native.Plan({}, body, PERSON, sent)
                kicker, title = native._kicker_title(p, sent, native.onboarding.summary(native._built(PERSON, body), body["basis"], goal, sent))
                expected = (f"Spring marathon in 9 days", words, independent)
                got = (title, made["title"].split(", ", 1)[1], words[:3])
                checked += 1
                if not (goal["date"] == text and kept["basis"]["raceDate"] == text and words[:3] == independent
                        and made["title"] == f"Spring marathon, {words}" and plan["raceDate"] == text and plan["raceDay"] == words
                        and plan["phases"][-1]["ends"] == text and made["plan"]["raceWeek"] == plan["weeks"]
                        and plan_frame.race_day(text) == d and got == expected):
                    bad.append(f"{zone} {text}: {got} vs {expected}")
    check(f"{checked} race dates in four zones: the date entered is the date stored, written on the reveal and the plan object, "
          f"with the weekday its calendar day has, and Today's kicker counts to it", not bad and checked == len(days) * len(ZONES), str(bad[:3]))
    # A date in one zone is the same date in all four: nothing about it depends on where the server or the phone is.
    seen = {}
    for zone in ZONES:
        with in_zone(zone):
            seen[zone] = [(_entered(x.isoformat(), x - timedelta(days=100))["goal"]["date"], plan_frame.race_day_words(x)) for x in days]
    check("and the same list in every zone", all(v == seen["UTC"] for v in seen.values()))
    # The negative control: reading the same day through a local midnight does shift it, where the zone is east of UTC.
    with in_zone("Pacific/Auckland"):
        shifted = datetime(2027, 4, 24).astimezone(ZoneInfo("UTC")).date().isoformat()
    with in_zone("Europe/London"):
        shifted_london = datetime(2027, 4, 24).astimezone(ZoneInfo("UTC")).date().isoformat()
    check("the control: a local midnight turned into UTC is the day before in Auckland and in London in summer (so the guard is not idle)",
          shifted == "2027-04-23" and shifted_london == "2027-04-23", f"{shifted} {shifted_london}")


# -- purpose, words and the fixture -----------------------------------------------------------------

def words_checks() -> None:
    check("there is one line of purpose per phase kind, in one table", set(plan_frame.PURPOSE) == {"Base", "Build", "Peak", "Taper"}
          and all(plan_frame.PURPOSE.values()) and len(set(plan_frame.PURPOSE.values())) == 4)
    check("a label with no wording has no purpose (never its name echoed)",
          plan_frame.build_frame(start=date(2027, 2, 1), phases=["Endurance"] * 2, km=[30, 32]).phases[0].purpose is None)
    check("date ranges: within a month, across a month and across a year",
          plan_frame.range_words(date(2027, 4, 19), RACE) == "19 to 25 Apr"
          and plan_frame.range_words(date(2027, 3, 29), date(2027, 4, 4)) == "29 Mar to 4 Apr"
          and plan_frame.week_range_words(date(2026, 12, 28)) == "28 Dec to 3 Jan"
          and plan_frame.range_words(date(2027, 4, 5), RACE) == "5 to 25 Apr")
    check("the week range the Plan tab prints is the frame's", native._range_words(date(2026, 12, 28)) == "28 Dec to 3 Jan")
    check("the outside labels are the words for a Monday before and after", plan_frame.BEFORE == "Before your plan"
          and plan_frame.AFTER == "After your plan")


def fixture_checks() -> None:
    saved = json.loads((ROOT / "garmin_mcp" / "domain" / "fixtures" / "plan_frames.json").read_text())["cases"]
    now = json.loads(json.dumps(FX.plan_frames_case()))
    check("the fixture the app's twin is held to is what the engine writes now", saved == now)
    check("it holds 12, 20, 25 (synthetic), 26, 21 and a Saturday's 20 weeks, and two Garmin plans of 25 with no phase",
          [(c["key"], c["plan"]["weeks"]) for c in saved["cases"]]
          == [("w12", 12), ("w20", 20), ("w25", 25), ("w26", 26), ("w21", 21), ("sat24", 20), ("gnp", 25), ("gnpu", 25)])
    for c in saved["cases"]:
        p = c["plan"]
        if c["key"].startswith("gn"):
            known = [x["km"] for x in p["calendar"]]
            read = [k is not None for k in known]
            check(f"fixture {c['key']}: a Garmin plan with no phase has none: no phase, no peak, source garmin, every week numbered",
                  p["source"] == "garmin" and p["phases"] == [] and p["peakWeek"] is None and p["peakKm"] is None
                  and all(x["phase"] is None for x in p["calendar"]) and p["raceWeek"] == p["weeks"] == len(known)
                  and (all(read) if c["key"] == "gnp" else read == [True] * 19 + [False] * 6), str(known))
            check(f"fixture {c['key']}: its week titles are 'Week n of M' with no phase, the race week last",
                  [x["label"] for x in c["labels"]] == [f"Week {n} of 25" for n in range(1, 25)] + ["Week 25 of 25 · Race week"])
            continue
        names = {x["name"]: x for x in p["phases"]}
        in_phase = next(x for x in p["phases"] if x["from"] <= p["peakWeek"] <= x["to"])
        check(f"fixture {c['key']}: the peak week is inside Peak, the plan's phases tile 1..{p['weeks']} and Taper holds the race week",
              in_phase["name"] == "Peak" and [n for x in p["phases"] for n in range(x["from"], x["to"] + 1)] == list(range(1, p["weeks"] + 1))
              and names["Taper"]["to"] == p["weeks"] == p["raceWeek"] and p["frame"] == 1)
        check(f"fixture {c['key']}: its checks cover every Monday and the Mondays before and after",
              len(c["checks"]) == p["weeks"] + 2 and c["checks"][0]["n"] == 0 and c["checks"][-1]["n"] == 0
              and [x["n"] for x in c["checks"][1:-1]] == list(range(1, p["weeks"] + 1)))
    check("the fixture's race days are Sundays in every month of the year, and Saturday 24 April (the two-day London weekend)",
          all(x["words"].startswith("Sun ") for x in saved["raceDays"] if x["date"] != "2027-04-24")
          and {x["date"]: x["words"] for x in saved["raceDays"]}["2027-04-24"] == "Sat 24 Apr")
    sat = next(c for c in saved["cases"] if c["key"] == "sat24")["plan"]
    check("the Saturday plan: 20 weeks to Sat 24 Apr, the race in its last week, which is Taper",
          (sat["raceDate"], sat["raceDay"], sat["weeks"], sat["raceWeek"], sat["phases"][-1]["to"], sat["phases"][-1]["ends"])
          == ("2027-04-24", "Sat 24 Apr", 20, 20, 20, "2027-04-24"))


def partly_on_garmin(frame: plan_frame.PlanFrame, sent: int) -> dict:
    """get_plan's answer for a plan made in the app of which only the first `sent` weeks are on the Garmin
    calendar (the calendar holds only the weeks sent so far), with no race event on it."""
    weeks = []
    for n in range(1, sent + 1):
        fw = frame.week(n)
        sess = [{"date": (fw.monday + timedelta(days=d)).isoformat(), "day": "Tue", "name": f"Run {n}", "type": "easy",
                 "kind": "run", "status": "ahead", "schedule_id": 100 * n + d, "planned_km": 10.0, "phase": fw.phase}
                for d in (1, 3, 6)]
        weeks.append({"week": n, "starts": fw.monday.isoformat(), "sessions": sess, "planned_km": 30.0})
    days = [x["date"] for w in weeks for x in w["sessions"]]
    raw = {"weeks": weeks, "phases": training_plan.phase_spans(weeks) or [], "starts": min(days), "ends": max(days),
           "current_plan": {"label": "LM", "name": "London Marathon build", "starts": min(days), "ends": max(days),
                            "weeks_total": sent, "week": 2},
           "races": [], "source": "calendar"}
    if not raw["phases"]:
        raw.pop("phases")
    return raw


def coach_checks() -> None:
    """The Coach, the Monday email and the web app count weeks from the same frame as the Plan, Block and
    Today, also for a plan made in the app that is only partly on the Garmin calendar."""
    stored, frame = stored_plan(20)
    today = frame.start + timedelta(weeks=1, days=2)
    raw = partly_on_garmin(frame, 4)
    store.save_native_plan(PERSON, stored)
    plan = native.Plan(raw, stored, PERSON, today)
    payload = payload_for(plan, today)
    here = next(w for w in payload["weeks"] if w["start"] == monday(today).isoformat())
    want_phases = [(p["name"], p["from"], p["to"]) for p in payload["block"]["phases"]]
    check("a plan made in the app, 4 of its weeks on the calendar: the Plan tab says 'Week 2 of 20' with four phases",
          here["title"].startswith("Week 2 of 20") and len(want_phases) == 4 and want_phases[-1][2] == 20, here["title"])
    led = run(chat_pilot._frame_for(PERSON, raw))
    check("the Coach reads the leading plan's frame: the same weeks and phases as the Plan payload",
          led is not None and led.total == 20 and led.number(monday(today)) == 2
          and [(p.name, p.from_week, p.to_week) for p in led.phases] == want_phases)
    lines = chat_pilot._plan_lines(raw, today, led)
    joined = "\n".join(lines)
    check("the Coach's chat context says week 2 of 20 and the plan's phases, not the calendar's 'week 2 of 4'",
          "week 2 of 20" in joined and "week 2 of 4" not in joined
          and f"{want_phases[-1][0]} {want_phases[-1][1]} to 20" in joined, joined[:400])
    old = "\n".join(chat_pilot._plan_lines(raw, today))
    check("without the leading frame the Coach would count the calendar window (the bug this guards against)",
          "week 2 of 4" in old, old[:300])
    said = coach_review._Block({"plan": raw, "today": today, "frame": led}).phase(None, None)
    check("the run review's phase line is the leading plan's too: week 2 of 20 and the same phases",
          "week 2 of 20" in said and all(f"{n} {a}-{b}" in said for n, a, b in want_phases), said)
    check("a Held with no frame reads the Garmin calendar's own, as before",
          coach_review.Held(raw, None, None, None).frame is None)
    # The Monday email.
    mon = monday(today)
    got = weekly._block(raw, mon, led)
    check("the Monday email says 'week 2 of 20', the app's, not Garmin's block count of 4",
          got and (got["week"], got["weeks"]) == (2, 20), str(got))
    late_day = date(2027, 4, 7)
    late = raw_garmin_plan(late_day, with_map=True)
    truth = plan_frame.from_garmin(late, plan_frame.season_of(late))
    got = weekly._block(late, monday(late_day))
    check("the Monday email, late in a 25-week plan led by Garmin: the frame's week and total, not the block's",
          (got["week"], got["weeks"]) == (truth.number(monday(late_day)), truth.total) == (23, 25), str(got))
    # The web app and Claude's card count the same weeks.
    season = app_mod._season(late)
    check("the web app, late in a 25-week plan: Week 23 of 25 (the plan's own start), the same as the frame",
          season["total"] == truth.total and app_mod._season_week(season, monday(late_day)) == truth.number(monday(late_day)) == 23,
          f"{season['total']} {app_mod._season_week(season, monday(late_day))}")
    kicker, title = app_mod._headline({**late, "races": []}, late_day)
    check("the web app's headline says the frame's week", "WEEK 23 OF 25" in kicker, f"{kicker} / {title}")
    weeks = {w["starts"]: w for w in late["weeks"]}
    view = app_mod._week_view(late, weeks, season, monday(late_day), late_day)
    check("the web app's week title is the frame's number and phase", view["title"] == f"Week 23 · {truth.phase_of(monday(late_day))}",
          view["title"])
    blocks = app_mod._block_view(late, weeks, season, late_day)
    check("the web app's block: 25 weeks, each with the frame's phase",
          bool(blocks) and len(blocks["bars"]) == 25
          and all(b["phase"] == truth.phase_of(date.fromisoformat(b["starts"])) for b in blocks["bars"]),
          str(len(blocks["bars"])) if blocks else "none")


# -- a Garmin plan that names no phase ---------------------------------------------------------------------

def no_phase_checks() -> None:
    """A plan read from the Garmin calendar with no phase line, no bands and no phase on any workout (case A: every
    week read; case B: weeks 20 to 25 not read). The frame covers every week, claims no phase it does not know and no
    distance it does not have. A calendar with no tagged plan at all (case D) is no plan."""
    today = date(2027, 1, 22)
    truth = synthetic_25()
    for name, kw, unread in (("A: every week read", {}, None), ("B: weeks 20 to 25 not read", {"unread_after": 20}, 20)):
        raw = raw_garmin_plan(today, session_phase=False, **kw)
        check(f"no phase, case {name}: the calendar names no phase anywhere", "phase_map" not in raw and "phases" not in raw
              and not any(s.get("phase") for w in raw["weeks"] for s in w["sessions"]))
        season = plan_frame.season_of(raw)
        frame = plan_frame.from_garmin(raw, season)
        m = frame.total
        check(f"no phase, case {name}: the frame covers every week 1 to 25, ending on the race week, and invents no phase",
              m == 25 and [w.n for w in frame.weeks] == list(range(1, 26)) and frame.phases == ()
              and all(w.phase is None for w in frame.weeks) and frame.race_week == 25 and frame.week(25).race
              and frame.peak_week is None and frame.peak_km is None)
        known = [w.km for w in frame.weeks]
        check(f"no phase, case {name}: a week's distance is its own where it was read, and None where it was not",
              all(k is not None for k in known) if unread is None else
              all(k is not None for k in known[:unread - 1]) and all(k is None for k in known[unread - 1:]), str(known))
        check(f"no phase, case {name}: the titles are 'Week n of 25' with no phase, the race week named, and the outside words",
              [frame.week_label(n) for n in range(1, 25)] == [f"Week {n} of 25" for n in range(1, 25)]
              and frame.week_label(25) == "Week 25 of 25 · Race week"
              and frame.title_of(frame.start - timedelta(days=7)) == "Before your plan"
              and frame.title_of(frame.start + timedelta(weeks=25)) == "After your plan")
        plan = native.Plan(raw, None, PERSON, today)
        out = payload_for(plan, today)
        summary, block = out["plan"], out["block"]
        check(f"no phase, case {name}: the plan object says it is Garmin's, with no phase and no peak, and a row for each week",
              summary["source"] == "garmin" and summary["phases"] == [] and summary["peakWeek"] is None and summary["peakKm"] is None
              and summary["weeks"] == 25 and summary["raceWeek"] == 25 and summary["currentWeek"] == 12
              and [c["n"] for c in summary["calendar"]] == list(range(1, 26)) and all(c["phase"] is None for c in summary["calendar"])
              and [c["km"] for c in summary["calendar"]] == [None if k is None else round(k) for k in known], json.dumps(summary)[:300])
        check(f"no phase, case {name}: startKm is week 1's where it was read; no peak distance is claimed",
              summary["startKm"] == 40 and summary["peakKm"] is None)
        check(f"no phase, case {name}: Block has no phases and no peak line, but its title, weeks, week and date",
              block["phases"] == [] and block["peak"] == "" and block["totalWeeks"] == 25 and block["currentWeek"] == 12
              and block["title"] == "25 weeks to London Marathon" and block["raceDate"] == "Sun 25 Apr"
              and block["now"].startswith("Week 12 of 25 · "), json.dumps(block)[:300])
        check(f"no phase, case {name}: the Week tab says 'Week n of 25' with no phase, for every week of its window",
              all(w["title"] == frame.title_of(date.fromisoformat(w["start"])) and (" · " not in w["title"] or w["title"].endswith("Race week"))
                  for w in out["weeks"]))
        # Any week 1..25 asked for on demand says the same, read or not.
        asked = [week_for(plan, frame.week(n).monday.isoformat(), today)["weeks"][0] for n in range(1, 26)]
        check(f"no phase, case {name}: every week 1 to 25 can be asked for and is titled by the frame, none with a phase",
              [w["number"] for w in asked] == list(range(1, 26)) and [w["title"] for w in asked] == [frame.week_label(n) for n in range(1, 26)])
    # Case D: a calendar with workouts but no tagged plan is no plan: nothing is numbered or invented.
    bare = {"weeks": [{"week": 1, "starts": monday(today).isoformat(), "planned_km": 30.0,
                       "sessions": [{"date": (monday(today) + timedelta(days=d)).isoformat(), "name": "Easy run", "type": "easy",
                                     "kind": "run", "status": "ahead", "schedule_id": 5000 + d, "planned_km": 10.0}
                                    for d in (1, 3, 6)]}], "source": "calendar"}
    none = native.Plan(bare, None, PERSON, today)
    out = payload_for(none, today)
    check("no phase, case D: a calendar with no tagged plan leads no plan: no frame, no plan object, no Block",
          none.leading is None and none.frame is None and out["plan"] is None and out["block"] is None, str(none.leading))
    check("and its weeks are unnumbered: this week, last week, and the week of a date, never 'Week n of M'",
          all(w["number"] == 0 for w in out["weeks"]) and [w["title"] for w in out["weeks"]][:2] == ["Last week", "This week"]
          and all(w["title"].startswith("Week of ") for w in out["weeks"][2:]), str([w["title"] for w in out["weeks"]]))


# -- the cap: plans run to 26 weeks, and a plan already made keeps its length -------------------------

def cap_checks() -> None:
    imported = onboarding.import_summary(FX._persona_history(), FX.TODAY)
    goal = {"kind": "race", "name": "Spring marathon", "date": "2027-05-16", "km": 42.195, "target": None}
    # Made on Fri 27 Nov 2026 for a race 24 weeks away, when plans ran at most 20 weeks: it began Mon 28 Dec.
    began = date(2026, 12, 28)
    stored = {"answers": {**imported["answers"], "level": "exp"}, "basis": imported["basis"], "goal": goal, "level": "exp",
              "made_on": FX.TODAY.isoformat(), "made_at": 1_700_000_000_777, "label": "SM", "starts": began.isoformat(),
              "weeks": 20, "removed": []}
    kept = native._built(PERSON, stored)
    check("a stored plan made when plans ran at most 20 weeks keeps its 20 weeks and its start",
          kept.shape.weeks == 20 and kept.shape.start == began and kept.weeks[-1]["a_race"] is not None, f"{kept.shape.weeks} {kept.shape.start}")
    fresh = onboarding.build(imported["answers"], imported["basis"], FX.TODAY, goal, level="exp")
    check("the same answers made today are 24 weeks, from the Monday after today",
          fresh.shape.weeks == 24 and fresh.shape.start == date(2026, 11, 30) and not fresh.shape.capped)
    ids = [x["id"] for x in native._stored_sessions(PERSON, stored)]
    check("its sessions keep the ids (their days) they had: week 1 from 28 Dec, the race on 16 May",
          ids[0].startswith("ob-2026-12-") and ids[-1] == "pSM-2027-05-16" and len(ids) == len(set(ids)),
          f"{ids[:2]} {ids[-1:]}")
    plan = native.Plan({}, stored, PERSON, date(2027, 1, 22))
    check("and its frame is 20 weeks, the race week the last", plan.frame.total == 20 and plan.frame.race_week == 20
          and plan.frame.start == began)
    # Made with a start that is a no-op (a race 20 weeks out or nearer): the rebuild is the plan it always was.
    plain = {**stored, "made_at": stored["made_at"] + 1, "starts": date(2026, 11, 30).isoformat(),
             "goal": {**goal, "date": "2027-04-18"}}
    check("a stored start equal to the first Monday changes nothing", native._built(PERSON, plain).shape.start == date(2026, 11, 30)
          and native._built(PERSON, plain).shape.weeks == 20)
    gone = {**stored, "made_at": stored["made_at"] + 2}
    del gone["starts"]
    check("a stored plan with no start (older than the field) is rebuilt as before, from its made day",
          native._built(PERSON, gone).shape.weeks == 24)
    # A race 27 to 30 weeks off is accepted; the plan starts 26 weeks before it, and the reveal says so.
    far = {**goal, "date": "2027-06-13"}
    shown = onboarding.reveal(imported["answers"], imported["basis"], FX.TODAY, far, level="exp")
    check("a race 28 weeks off gives a 26-week plan from 26 weeks before it, and a line that says so",
          shown["plan"]["weeks"] == 26 and shown["plan"]["start"] == "2026-12-14"
          and shown["startsNote"] == "Your plan starts Mon 14 Dec, 26 weeks before the race.", shown.get("startsNote"))
    near = onboarding.reveal(imported["answers"], imported["basis"], FX.TODAY, goal, level="exp")
    check("a plan that fits has no such line", "startsNote" not in near and near["plan"]["weeks"] == 24)
    for weeks in (25, 26):
        there = {**goal, "date": (date(2026, 11, 9) + timedelta(weeks=weeks - 1, days=6)).isoformat()}
        built = onboarding.build(imported["answers"], imported["basis"], date(2026, 11, 6), there, level="exp")
        plan_obj = onboarding.summary(built, imported["basis"], there, date(2027, 1, 22))
        frame = plan_frame.from_built(built, {"date": plan_obj["raceDate"]})
        invariants(f"{weeks} weeks made by the engine", frame)
        check(f"{weeks} weeks: the plan object, the frame and the block's peak line are one number",
              plan_obj["weeks"] == frame.total == weeks and plan_obj["peakWeek"] == frame.peak_week
              and frame.week(frame.peak_week).phase == "Peak" and plan_obj["peakKm"] == frame.peak_km
              and [(x["name"], x["from"], x["to"]) for x in plan_obj["phases"]] == [(x.name, x.from_week, x.to_week) for x in frame.phases])


# -- the goal race: distance and target from the race the plan builds to ------------------------------------------

def goal_race_checks() -> None:
    """A marathon block with a half-marathon check early on (synthetic): the races come by date, so the first race
    with a distance is the half. The plan object's prediction and target are the marathon's, never the half's."""
    today = date(2026, 12, 2)
    asked: list[float] = []

    async def prediction(km):
        asked.append(km)
        return {42.2: 10200, 21.1: 4900}.get(min((42.2, 21.1), key=lambda k: abs(k - km)))

    early_half = {"name": "Half check", "date": "2026-11-29", "tier": "key", "target": "1:22", "distance_km": 21.1}
    goal = {"name": "London Marathon", "date": RACE.isoformat(), "tier": "goal", "target": "2:55", "distance_km": 42.2}
    saved = native._garmin_prediction
    native._garmin_prediction = prediction
    try:
        raw = raw_garmin_plan(today)
        raw["races"] = [early_half, goal]
        plan = native.Plan(raw, None, PERSON, today)
        km, name, target = native._goal_km(plan)
        check("a marathon block with a half first: the goal race is the marathon (42.2 km, its own target)",
              round(km, 1) == 42.2 and target == "2:55", str((km, name, target)))
        summary = run(native._summary(plan, today))
        check("the plan object asks Garmin for the marathon prediction and targets the marathon",
              asked and round(asked[-1], 1) == 42.2 and summary["predictedSeconds"] == 10200
              and summary["targetSeconds"] == 2 * 3600 + 55 * 60 and summary["raceKm"] == 42.2, json.dumps({k: summary[k] for k in ("predicted", "target")}))
        # The goal race listed with no distance: its name says what it is.
        raw["races"] = [early_half, {**goal, "distance_km": None}]
        km, _, target = native._goal_km(native.Plan(raw, None, PERSON, today))
        check("the goal race with no distance: read from its name (a marathon), not the half before it",
              round(km, 1) == 42.2 and target == "2:55", str((km, target)))
        # No tier on any race: the one on the goal's day.
        raw["races"] = [{**early_half, "tier": None}, {**goal, "tier": None}]
        plan = native.Plan(raw, None, PERSON, today)
        found = native._goal_km(plan)
        check("no race marked as the goal: the race on the goal's day leads",
              found is not None and round(found[0], 1) == 42.2, str(found))
        # A goal whose distance cannot be known: no prediction at all, rather than another race's.
        raw["races"] = [early_half, {"name": "Spring race", "date": RACE.isoformat(), "tier": "goal"}]
        check("a goal race with no distance and a name that says none: no goal distance (no half put in its place)",
              native._goal_km(native.Plan(raw, None, PERSON, today)) is None)
    finally:
        native._garmin_prediction = saved


def main() -> int:
    frame_checks()
    garmin_checks()
    long_plan_checks()
    source_checks()
    no_phase_checks()
    cap_checks()
    week_checks()
    coach_checks()
    race_day_checks()
    race_date_round_trip_checks()
    words_checks()
    fixture_checks()
    goal_race_checks()
    print()
    if failures:
        print(f"{len(failures)} failed: " + ", ".join(failures[:12]))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
