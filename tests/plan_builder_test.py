"""The plan builder's rules, on the plans that decide whether it's safe to hand out.

The same answers always give the same plan; weeks run Monday to Sunday and
the plan ends on race day; the build is in small steps with easier weeks;
hard days never touch; a niggle starts easy; and every session is one
create_plan accepts, so nothing the preview shows can fail on the way to
the watch.

    .venv/bin/python tests/plan_builder_test.py
"""

from __future__ import annotations

import asyncio
import itertools
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import plan_builder as pb  # noqa: E402
from garmin_mcp import training_plan  # noqa: E402
from garmin_mcp.domain import plan_frame  # noqa: E402

FAILED: list[str] = []
TODAY = date(2026, 11, 6)  # a Friday: the plan starts on Monday 9 November
FIT = pb.Fitness(predictions={"5k": 1450, "10k": 3020, "half": 6720, "marathon": 14280},
                 threshold_pace=290, threshold_hr=168)


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        FAILED.append(name)


def answers(**over) -> pb.Answers:
    raw = {"avg_km": 26, "longest_km": 12, "level": "regular", "days": 4, "out": [4], "long_day": 6,
           "amount": "build", "injury": "none", "style": "balanced", "goal_time": "1:48",
           "races": [{"name": "Riverside 10K", "date": "2027-02-14", "km": 10, "tier": "B"},
                     {"name": "Cambridge Half", "date": "2027-03-21", "km": 21.1, "tier": "A"}]}
    raw.update(over)
    return pb.Answers.from_json(raw)


def hard_days(built: pb.Built) -> list[date]:
    return sorted(r["date"] for w in built.weeks for r in w["rows"] if r["kind"] in ("hard", "long", "race"))


def shape_checks() -> None:
    a = answers()
    s = pb.shape(a, TODAY)
    check("a plan starts on the Monday after today", s.start == date(2026, 11, 9), str(s.start))
    check("and runs 19 weeks to a Sunday race", s.weeks == 19, str(s.weeks))
    check("its phases run base, build, peak, taper, in that order",
          s.phases == sorted(s.phases, key=["Base", "Build", "Peak", "Taper"].index) and s.phases[-1] == "Taper", str(s.phases))
    check("a half tapers for two weeks", s.phases.count("Taper") == 2, str(s.phases))
    far = pb.shape(answers(races=[{"name": "Autumn Marathon", "date": "2027-09-26", "km": 42.2, "tier": "A"}]), TODAY)
    check("a race more than 26 weeks off starts the plan 26 weeks out",
          far.weeks == 26 and far.start == date(2027, 3, 29) and far.capped, f"{far.weeks} {far.start}")
    check("the longest plan is 26 weeks and the shortest 3", (pb.MAX_WEEKS, pb.MIN_WEEKS) == (26, 3))
    check("a plan under the cap is not capped", not s.capped and not pb.shape(answers(races=[]), TODAY).capped)
    try:
        pb.shape(answers(races=[{"name": "Soon 10K", "date": "2026-11-22", "km": 10, "tier": "A"}]), TODAY)
        check("a race under three weeks off has no plan", False, "built one")
    except pb.BuildError:
        check("a race under three weeks off has no plan", True)
    short = pb.phases("race", "half", 5)
    check("a short plan loses its base first and keeps its taper",
          "Base" not in short and short[-2:] == ["Taper", "Taper"], str(short))
    open_goal = pb.shape(answers(races=[]), TODAY)
    check("no race is a 12-week plan", open_goal.weeks == 12 and open_goal.race is None, str(open_goal.weeks))


def _long_plan(dist: str, weeks: int, **over) -> pb.Answers:
    """A plan to a Sunday race `weeks` weeks after the first Monday (9 Nov 2026) of TODAY."""
    race = date(2026, 11, 9) + timedelta(weeks=weeks - 1, days=6)
    km = {"marathon": 42.2, "half": 21.1, "10k": 10, "5k": 5}[dist]
    return answers(avg_km=40 if dist == "marathon" else 26, goal_time=None, out=[],
                   races=[{"name": "Target race", "date": race.isoformat(), "km": km, "tier": "A"}], **over)


def _baseline_20(a: pb.Answers) -> list[float]:
    """What the progression gives for the same runner in a 20-week plan (what the longer ones are held to)."""
    s = pb.shape(answers(avg_km=a.avg_km, goal_time=None, out=[],
                         races=[{"name": "x", "date": "2027-03-28", "km": a.races[0].km, "tier": "A"}]), TODAY)
    return pb.volumes(pb.start_km(a), pb.peak_for(a, s), s.phases, pb.cycle(a), a.gentle, s.dist, False)[0]


def length_checks() -> None:
    """Plans of 12, 20, 21, 24, 25, 26 and 27 weeks (27 is the cap, started a week later)."""
    for dist in ("marathon", "half", "10k"):
        for asked in (12, 20, 21, 24, 25, 26, 27):
            a = _long_plan(dist, asked)
            built = pb.build(a, FIT, TODAY)
            s, m = built.shape, min(asked, 26)
            tag = f"{dist} in {asked} weeks"
            race_monday = date(2026, 11, 9) + timedelta(weeks=asked - 1)
            check(f"{tag}: {m} weeks, the first Monday {m - 1} weeks before the race week",
                  s.weeks == m == len(built.weeks) and s.start == race_monday - timedelta(weeks=m - 1)
                  and s.capped == (asked > 26), f"{s.weeks} {s.start}")
            check(f"{tag}: week numbers run 1 to {m}, one Monday after another",
                  [w["n"] for w in built.weeks] == list(range(1, m + 1))
                  and all(w["starts"] == s.start + timedelta(weeks=i) for i, w in enumerate(built.weeks)))
            runs = [(k, len(list(g))) for k, g in itertools.groupby(s.phases)]
            order = [k for k, _ in runs]
            check(f"{tag}: the phases tile weeks 1 to {m} in order, Taper last",
                  order == sorted(order, key=["Base", "Build", "Peak", "Taper"].index) and order[-1] == "Taper"
                  and sum(n for _, n in runs) == m and len(set(order)) == len(order) and "Base" in order, str(runs))
            check(f"{tag}: the last week is the race week, in Taper, and the race is the last session",
                  built.weeks[-1]["a_race"] is not None and s.phases[-1] == "Taper"
                  and built.sessions[-1]["name"] == "Race: Target race" and not any(w["a_race"] for w in built.weeks[:-1]))
            frame = plan_frame.from_built(built, {"date": s.race.day.isoformat()})
            peak = frame.peak_week
            check(f"{tag}: the peak week is in Peak, never the race week, and is the Block header's own number",
                  frame.week(peak).phase == "Peak" and peak != m and frame.race_week == m
                  and peak == plan_frame.choose_peak(list(s.phases), [round(w["km"]) for w in built.weeks], m), str(peak))
            check(f"{tag}: the frame says the same weeks and phases",
                  frame.total == m and [p.name for p in frame.phases] == order
                  and [(p.to_week - p.from_week + 1) for p in frame.phases] == [n for _, n in runs])
            vols, _ = pb.volumes(pb.start_km(a), pb.peak_for(a, s), s.phases, pb.cycle(a), a.gentle, s.dist, False)
            top, first = max(vols), next(i for i, x in enumerate(vols) if x == max(vols))
            check(f"{tag}: the top distance is not in the race week", first != m - 1)
            if asked > 20:
                start = pb.start_km(a)
                check(f"{tag}: the top distance is first reached in Build or Peak, never in Base",
                      s.phases[first] in ("Build", "Peak"), f"{first + 1} {s.phases[first]} {vols[:12]}")
                if asked >= 24:
                    check(f"{tag}: Base stays near the starting distance (within a quarter)",
                          all(v <= start * 1.25 for v, p in zip(vols, s.phases) if p == "Base"), str(vols[:12]))
                check(f"{tag}: the first {pb.hold_weeks(m)} weeks hold the starting distance",
                      all(v <= start for v in vols[:pb.hold_weeks(m)]), str(vols[:8]))
                base = _baseline_20(a)
                check(f"{tag}: the plateau at the top is no longer than a 20-week plan's",
                      vols.count(top) <= base.count(max(base)) + 1, f"{vols} vs {base}")
    # A plan of 20 weeks or fewer is exactly what it was.
    a20 = _long_plan("half", 20)
    s20 = pb.shape(a20, TODAY)
    v20, _ = pb.volumes(pb.start_km(a20), pb.peak_for(a20, s20), s20.phases, pb.cycle(a20), a20.gentle, "half", False)
    check("a 20-week plan's weekly distances are unchanged",
          v20 == [26, 29, 32, 24, 32, 35, 39, 29, 39, 42, 42, 32, 42, 42, 42, 32, 42, 42, 29, 21], str(v20))
    s26 = pb.shape(_long_plan("half", 26), TODAY)
    v26, _ = pb.volumes(26, 42, s26.phases, 4, False, "half", False)
    check("a 26-week half holds 26 km for the first six weeks (easier weeks every fourth), then builds",
          v26 == [26, 26, 26, 20, 26, 26, 26, 20, 26, 29, 32, 24, 32, 35, 39, 29, 39, 42, 42, 32, 42, 42, 42, 32, 29, 21], str(v26))
    b27, b26 = pb.build(_long_plan("marathon", 27), FIT, TODAY), pb.build(_long_plan("marathon", 26), FIT, TODAY)
    check("27 weeks is 26 a week later: the same weeks and distances",
          [(w["phase"], w["km"]) for w in b27.weeks] == [(w["phase"], w["km"]) for w in b26.weeks]
          and b27.shape.start == b26.shape.start + timedelta(weeks=1))
    for days in (4, 6):
        made = pb.create_args(_long_plan("marathon", 26, days=days, style="steady"), FIT, TODAY)
        try:
            training_plan.prepare(made["goal"], made["sessions"], None, TODAY, name=made["name"], method=made["method"],
                                  milestones=made["milestones"])
            check(f"create_plan takes a 26-week plan at {days} days a week ({len(made['sessions'])} sessions)", True)
        except Exception as exc:  # noqa: BLE001
            check(f"create_plan takes a 26-week plan at {days} days a week", False, f"{type(exc).__name__}: {exc}")
    six = pb.create_args(_long_plan("marathon", 26, days=6), FIT, TODAY)["sessions"]
    check("26 weeks at six days is more than the old 150 sessions and inside the limit",
          150 < len(six) <= training_plan.MAX_SESSIONS, str(len(six)))
    server_text = (ROOT / "garmin_mcp" / "server.py").read_text()
    check("the MCP create_plan text states the same session limit as the validator, in both places",
          server_text.count(f"at most {training_plan.MAX_SESSIONS}") == 1 and server_text.count(f"At most {training_plan.MAX_SESSIONS}.") == 1
          and "at most 150" not in server_text and "At most 150." not in server_text)
    over = [{"date": "2026-11-20", "name": "x", "steps": []}] * (training_plan.MAX_SESSIONS + 1)
    try:
        training_plan.prepare("Goal, 3:30, 1 May", over, None, TODAY)
        check("one session over the limit is refused", False)
    except training_plan.PlanError as exc:
        check("one session over the limit is refused in the same words",
              f"{training_plan.MAX_SESSIONS + 1} sessions is more than one plan should hold ({training_plan.MAX_SESSIONS})" in str(exc),
              str(exc))


def plan_checks() -> None:
    a = answers()
    one, two = pb.build(a, FIT, TODAY), pb.build(a, FIT, TODAY)
    check("the same answers give the same plan", one.sessions == two.sessions)
    last = max(x["date"] for x in one.sessions)
    check("the plan ends on race day", last == "2027-03-21", last)
    race = [x for x in one.sessions if x["name"] == "Race: Cambridge Half"]
    check("with the race as its last session", len(race) == 1 and race[0]["date"] == "2027-03-21", str(race))
    in_week = all(w["starts"] <= r["date"] <= w["starts"] + timedelta(days=6) for w in one.weeks for r in w["rows"])
    check("every session is in its Monday-to-Sunday week", in_week)
    check("and every week starts on a Monday", all(w["starts"].weekday() == 0 for w in one.weeks))
    check("the first week is no bigger than now", one.weeks[0]["km"] <= a.avg_km + 1, str(one.weeks[0]["km"]))
    full = [w for w in one.weeks if not w["recovery"] and not w["b_race"] and w["phase"] != "Taper" and not w["a_race"]]
    steps = [(p["n"], w["n"], w["km"] - p["km"]) for p, w in zip(full, full[1:]) if w["n"] == p["n"] + 1]
    too_big = [s for s in steps if s[2] > max(3, round(0.1 * full[0]["km"])) + 2]
    check("full weeks grow in small steps", not too_big, str(too_big))
    easy = [w["n"] for w in one.weeks if w["recovery"]]
    check("with an easier week every fourth", easy[:2] == [4, 8], str(easy))
    days = hard_days(one)
    touching = [(x, y) for x, y in zip(days, days[1:]) if (y - x).days < 2]
    check("hard days never touch", not touching, str(touching[:3]))
    longs = [r["km"] for w in one.weeks for r in w["rows"] if r["kind"] == "long"]
    check("the long run stays inside the half's 20 km", max(longs) <= 20, str(max(longs)))
    jumps = [(x, y) for x, y in zip(longs, longs[1:]) if y - x > 3]
    check("and grows by small steps", not jumps or all(x < y for x, y in jumps), str(jumps))
    b = next(w for w in one.weeks if w["b_race"])
    check("the B race is that week's harder session", not any(r["kind"] == "hard" for r in b["rows"])
          and any(r["kind"] == "race" for r in b["rows"]), str([r["name"] for r in b["rows"]]))
    taper = [w["km"] for w in one.weeks if w["phase"] == "Taper"]
    check("the taper comes down", taper == sorted(taper, reverse=True) and taper[-1] < max(w["km"] for w in one.weeks), str(taper))


def style_checks() -> None:
    gentle = pb.build(answers(injury="niggle"), FIT, TODAY)
    first = [r for w in gentle.weeks[:3] for r in w["rows"] if r["kind"] == "hard"]
    check("a niggle means easy running only for 3 weeks", not first, str([r["name"] for r in first]))
    check("and an easier week every third", [w["n"] for w in gentle.weeks if w["recovery"]][:2] == [3, 6])
    steady = pb.build(answers(style="steady"), FIT, TODAY)
    check("steady has at most one harder session a week",
          all(sum(r["kind"] == "hard" for r in w["rows"]) <= 1 for w in steady.weeks))
    faster = pb.build(answers(style="faster", days=5, out=[]), FIT, TODAY)
    subs = [s for s in faster.sessions if s["name"].startswith("Threshold")]
    hr = [st for s in subs for x in s["steps"] if x.get("type") == "repeat" for st in x["steps"] if st.get("hr")]
    check("faster's threshold sessions are kept under threshold heart rate",
          subs and all(st["hr"][1] < FIT.threshold_hr for st in hr), str(hr[:1]))
    no_hr = pb.build(answers(style="faster"), pb.Fitness(predictions=FIT.predictions), TODAY)
    check("without a threshold heart rate, faster falls back to balanced", no_hr.style == "balanced", no_hr.style)
    try:
        pb.build(answers(injury="hurts"), FIT, TODAY)
        check("something that hurts now has no plan", False)
    except pb.BuildError:
        check("something that hurts now has no plan", True)
    new = answers(level="new")
    build = next(o for o in pb.amounts(new, pb.shape(new, TODAY)) if o["id"] == "build")
    check("a first plan suggests a gentler build", build["peak"] <= round(26 * 1.3) + 1, str(build))
    ambitious = answers(goal_time="1:40")
    words = next(o for o in pb.amounts(ambitious, pb.shape(ambitious, TODAY), FIT) if o["id"] == "build")["d"]
    check("a very ambitious goal isn't called the best fit", "Best fit" not in words, words)
    picked, why = pb.pick_style(answers(level="new"), FIT)
    check("pick for me gives a new runner steady, and says why", picked == "steady" and why, f"{picked} {why}")


def goal_checks() -> None:
    check('"1:48" for a half is an hour and 48 minutes', pb.goal_secs("1:48", "half") == 6480)
    check('"48:30" for a 10K is minutes', pb.goal_secs("48:30", "10k") == 2910)
    check("Garmin's own durations read", pb.parse_time("1h 52m 00s") == 6720 and pb.parse_time("4:50 /km") == 290)
    chips = pb.goal_chips("half", 21.1, FIT)
    check("three goal times, quickest last", len(chips) == 3 and chips[0]["secs"] > chips[1]["secs"] > chips[2]["secs"], str(chips))
    check("1:52 is realistic", pb.goal_verdict(6720, "half", 21.1, FIT)["kind"] == "realistic")
    check("1:48 is a stretch", pb.goal_verdict(6480, "half", 21.1, FIT)["kind"] == "stretch")
    check("1:40 is very ambitious", pb.goal_verdict(6000, "half", 21.1, FIT)["kind"] == "ambitious")
    quick = pb.Paces.of(FIT, "half", 21.1, 26, 6000)
    check("a very ambitious goal doesn't set the race pace", round(quick.race) == round(6720 / 21.1), str(quick.race))


def output_checks() -> None:
    a = answers()
    args = pb.create_args(a, FIT, TODAY)
    check("the goal names the race, the time and the day", args["goal"] == "Cambridge Half, 1:48, 21 March", args["goal"])
    check("the method names the style", args["method"] == "Daash plan, Balanced (Daniels style)", args["method"])
    check("the races are milestones, the goal with its target",
          [(m["label"], m["tier"]) for m in args["milestones"]] == [("Riverside 10K", "key"), ("Cambridge Half", "goal")]
          and args["milestones"][-1].get("target") == "1:48", str(args["milestones"]))
    for style in ("steady", "balanced", "faster"):
        for dist in (("5K", 5), ("Half", 21.1), ("Marathon", 42.2)):
            b = answers(style=style, days=5, out=[], races=[{"name": f"Big {dist[0]}", "date": "2027-03-21", "km": dist[1], "tier": "A"}])
            made = pb.create_args(b, FIT, TODAY)
            try:
                code, prepared = training_plan.prepare(made["goal"], made["sessions"], None, TODAY, name=made["name"],
                                                       method=made["method"], milestones=made["milestones"])
                check(f"create_plan takes the {style} {dist[0]} plan", len(prepared) == len(made["sessions"]))
            except Exception as exc:  # noqa: BLE001
                check(f"create_plan takes the {style} {dist[0]} plan", False, f"{type(exc).__name__}: {exc}")
    ultra = answers(races=[{"name": "Lakes 50", "date": "2027-03-21", "km": 50, "tier": "A"}], goal_time=None)
    up = pb.preview(ultra, FIT, TODAY)
    check("an ultra is planned, and says how", up["title"] == "Your ultra plan"
          and any(c.startswith("Ultras are planned as a marathon build") for c in up["checks"]), str(up["checks"]))
    ua = pb.create_args(ultra, FIT, TODAY)
    check("its race is the whole distance", any(x["name"] == "Race: Lakes 50" and x["steps"][0]["distance_meters"] == 50000
                                               for x in ua["sessions"]))
    check("an ultra offers no goal times from a road prediction", pb.goal_chips("marathon", 50, FIT) == [])
    try:
        training_plan.prepare(ua["goal"], ua["sessions"], None, TODAY, name=ua["name"], method=ua["method"], milestones=ua["milestones"])
        check("create_plan takes the ultra plan", ua["name"] == "Ultra build", ua["name"])
    except Exception as exc:  # noqa: BLE001
        check("create_plan takes the ultra plan", False, f"{type(exc).__name__}: {exc}")
    pv = pb.preview(a, FIT, TODAY)
    check("the preview's sub line runs Monday to race Sunday", pv["sub"] == "19 weeks · 9 Nov to 21 Mar · 4 days a week", pv["sub"])
    check("it has a week a bar", len(pv["weeks"]) == 19)
    check("race weeks are marked A and B", [w["race"] for w in pv["weeks"] if w["race"]] == ["B", "A"])
    check("the peak week is the biggest", pv["weeks"][pv["peak_week"] - 1]["km"] == max(w["km"] for w in pv["weeks"]))
    days = [c.get("day") for c in pv["weeks"][0]["sessions"]]
    check("each session in the week card says its day", all(days) and all(d[:3] in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun") for d in days), str(days))
    a_week = pv["weeks"][-1]["sessions"]
    check("the A race week shows the race, then short easy runs",
          a_week[0]["type"] == "Race · A" and a_week[-1]["name"] == "Short easy runs, legs fresh", str(a_week))
    check("each week's dates run Monday to Sunday", pv["weeks"][0]["dates"] == "9 Nov – 15 Nov", pv["weeks"][0]["dates"])
    check("each choice has its reason", [y["k"] for y in pv["whys"]] ==
          ["RACES", "GOAL TIME", "DAYS", "HOW MUCH", "LONG RUN", "INJURIES", "STYLE"], str([y["k"] for y in pv["whys"]]))
    check("no reason says the level", not any(w in y["t"].lower() for y in pv["whys"] for w in ("regular", "experienced", "new runner")))


def replacing_checks() -> None:
    """Dec 30: "Replaces the N sessions" counts what the send takes off: sessions with a plan's code, from its start."""
    from garmin_mcp import app as app_mod

    calendar = [{"date": "2026-12-28", "title": "Easy · HM"}, {"date": "2027-01-05", "title": "Tempo · HM"},
                {"date": "2027-01-07", "title": "Long · HM"}, {"date": "2027-01-06", "title": "Lunch run"}]

    async def stub(*_a, **_k):
        return calendar

    real, app_mod.server_mod._plan_calendar = app_mod.server_mod._plan_calendar, stub
    try:
        running = asyncio.run(app_mod._running_plan({}, None, date(2026, 12, 30)))
        check("what a new plan replaces is the plan's own sessions from its start, not a run from elsewhere",
              app_mod._replacing({"plan": running}, date(2027, 1, 4)) == {"count": 2, "from": "Mon 4 Jan"},
              str(app_mod._replacing({"plan": running}, date(2027, 1, 4))))
        check("nothing left of it by then: nothing is replaced", app_mod._replacing({"plan": running}, date(2027, 1, 11)) is None)
        calendar[:] = [calendar[-1]]
        running = asyncio.run(app_mod._running_plan({}, None, date(2026, 12, 30)))
        check("only runs from elsewhere ahead: nothing is replaced", app_mod._replacing({"plan": running}, date(2027, 1, 4)) is None)
    finally:
        app_mod.server_mod._plan_calendar = real


def start_checks() -> None:
    race = [{"name": "Spring Half", "date": "2027-03-21", "km": 21.1, "tier": "A"}]
    opts = pb.start_options(answers(races=race), TODAY)
    check("a start can be any Monday from the soonest to 3 weeks out",
          opts[0] == date(2026, 11, 9) and opts[-1] == date(2027, 3, 1) and all(d.weekday() == 0 for d in opts), str(opts))
    late = answers(races=race, start="2027-01-04")
    s = pb.shape(late, TODAY)
    check("a picked start is where the plan starts, still ending on race day", (s.start, s.weeks) == (date(2027, 1, 4), 11), f"{s.start} {s.weeks}")
    sent = pb.create_args(late, FIT, TODAY)["sessions"]
    check("and nothing is sent before it", sent[0]["date"] >= "2027-01-04" and sent[-1]["date"] == "2027-03-21", sent[0]["date"])
    check("the preview says so", pb.preview(late, FIT, TODAY)["sub"].startswith("11 weeks · 4 Jan to 21 Mar"))
    for bad in ("2027-03-08", "2026-11-02", "2027-01-05", "soon", None):
        check(f"a start the plan can't have ({bad}) is the soonest", pb.shape(answers(races=race, start=bad), TODAY).start == date(2026, 11, 9))
    far = answers(races=[{"name": "Autumn Marathon", "date": "2027-09-26", "km": 42.2, "tier": "A"}])
    check("a far race's soonest start is 26 weeks before it", pb.start_options(far, TODAY)[0] == pb.shape(far, TODAY).start)
    check("the calendar's reach is the one plans are checked against", pb.AHEAD_WEEKS == training_plan.MAX_WEEKS_AHEAD)
    for back in range(7):
        now = TODAY + timedelta(days=back)
        last = pb.start_options(answers(races=[]), now)[-1]
        end = last + timedelta(weeks=pb.OPEN_WEEKS, days=-1)
        check(f"with no race, the last start fits the calendar and the next wouldn't ({now:%a})",
              end <= now + timedelta(weeks=30) < end + timedelta(weeks=1), f"{last} {end}")
    after = pb.start_options(answers(races=[]), TODAY, date(2027, 9, 6))
    check("after a long plan there's still one start", after == [date(2027, 9, 6)], str(after))


def race_list_checks() -> None:
    """The races step's list: the same race twice on the calendar is one race (Dec 30)."""
    from garmin_mcp.app import _once_each

    events = [{"name": "Spring Half", "date": "2027-03-21"}, {"name": " spring  half", "date": "2027-03-21", "primary": True},
              {"name": "Spring Half", "date": "2027-03-28"}, {"name": "Town 10K", "date": "2027-03-21"}]
    kept = _once_each(events)
    check("the same race twice on the calendar is listed once, as the main race if either copy is",
          len(kept) == 3 and kept[0].get("primary") is True, str(kept))
    check("the same name on another day, or another race that day, is its own", [e["date"] for e in kept[1:]] == ["2027-03-28", "2027-03-21"])


def main() -> int:
    race_list_checks()
    shape_checks()
    start_checks()
    length_checks()
    plan_checks()
    style_checks()
    goal_checks()
    output_checks()
    replacing_checks()
    print()
    if FAILED:
        print(f"{len(FAILED)} failed: {', '.join(FAILED)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
