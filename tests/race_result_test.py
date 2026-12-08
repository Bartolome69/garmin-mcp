"""The race result card (garmin_mcp/race_result.py), Dec 5.

Pure functions, so these run without Garmin, a server or a database. They cover:

  - which runs are races: Garmin's event type, a race tag, a race in the plan on the same day over about the
    same distance, a planned session of type race, and a name that says so; and which are not
  - the goal: a plan's target time, never one made up (none, a range, a target that is no pace)
  - the headline: each true fact in its fixed order (beat the goal, a PB, a negative split, even pacing, a strong
    finish), a PB only when Garmin's own record is this run, and a congratulation with the pace when no fact is true
  - the story: how the halves are worked out, the edges between negative, even, a small fade and a fade, and the
    kind wording for a fade
  - goal against actual and each km against the goal pace
  - a person on miles, in miles
  - the Battersea Half: 21.3 km, 1:21:33, 3:50 /km on average, the first half 3:54, heart rate 158 to 184, with a
    1:25 goal and with none

    python3 tests/race_result_test.py
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import analysis, race_result, run_detail, units  # noqa: E402
from garmin_mcp import server as server_mod  # noqa: E402

FAILED: list[str] = []


def check(name: str, ok: bool, detail: Any = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({str(detail)[:400]})"))
    if not ok:
        FAILED.append(name)


# -- splits to try things on ----------------------------------------------------------------

def rows(paces: list[int], last_m: float = 0, last_s: int = 0, hr: tuple[int, int] | None = None, unit_m: float = 1000.0) -> list[dict]:
    """Splits as analysis.splits makes them: one per whole unit at the given seconds, and a part-unit at the end."""
    out = []
    n = len(paces)
    for i, secs in enumerate(paces, start=1):
        row: dict[str, Any] = {"km": str(i), "seconds": secs, "pace": analysis.pace(secs)}
        if hr:
            row["hr"] = round(hr[0] + (hr[1] - hr[0]) * (i - 1) / max(n - 1, 1))
        out.append(row)
    if last_m:
        out.append({"km": f"{last_m / unit_m:.1f}", "seconds": last_s, "pace": analysis.pace(last_s / last_m * unit_m), "partial": True})
    return out


def card(paces: list[int], **kw: Any) -> dict:
    last_m, last_s = kw.pop("last", (0, 0))
    r = rows(paces, last_m, last_s, kw.pop("hr", None))
    total = sum(x["seconds"] for x in r)
    return race_result.view(name=kw.pop("name", "Park 10k"), how=["name"], rows=r, total_s=total, **kw)


EVEN = [240] * 10
# A 10 km with the second half 3 s quicker per km than the first: a negative split (1.2%).
NEG = [240] * 5 + [237] * 5
FADE_SMALL = [240] * 5 + [246] * 5          # +2.5%: a small fade
FADE_BIG = [240] * 5 + [255] * 5            # +6.3%: more than the 5% line

print("Is it a race: three signals, any one is enough")
RACES = [{"name": "Battersea Half", "date": "2026-12-06", "distance_km": 21.1, "target": "1:25", "tier": "goal"}]
check("Garmin's event type race (the activity list's eventType)", race_result.event_says_race({"eventType": {"typeKey": "race"}}))
check("Garmin's event type race (one activity's eventTypeDTO)", race_result.event_says_race({"eventTypeDTO": {"typeKey": "race"}}))
check("a race tag", race_result.event_says_race({"tags": ["Race"]}) and race_result.event_says_race({"userTags": [{"name": "race"}]}))
check("another event type, another tag, and no event at all are not races",
      not race_result.event_says_race({"eventType": {"typeKey": "training"}}) and not race_result.event_says_race({"tags": ["easy"]})
      and not race_result.event_says_race({}) and not race_result.event_says_race(None))
check("a name that says race or parkrun", race_result.name_says_race("Hackney race 10k") and race_result.name_says_race("Southwark Parkrun"))
check("a name that doesn't say it is not one (Great North Run is named, not guessed)",
      not race_result.name_says_race("Great North Run") and not race_result.name_says_race("Morning Run") and not race_result.name_says_race("Embrace the pace"))
check("native's _run_type reads the same test: event type, then name",
      race_result.looks_like_race({"eventType": {"typeKey": "race"}, "activityName": "x"}) and race_result.looks_like_race({"activityName": "Parkrun"})
      and not race_result.looks_like_race({"activityName": "Easy run"}))

how, race = race_result.signals({"activityName": "Battersea Half"}, "2026-12-06", 21.3, RACES)
check("the plan: a race on the same day within 5% of the distance (21.3 against 21.1)", how == ["plan"] and race["name"] == "Battersea Half", how)
how, _ = race_result.signals({"activityName": "Sunday run"}, "2026-12-06", 24.0, RACES)
check("the same day but the wrong distance (24 km against a half) is not the race", how == [], how)
how, _ = race_result.signals({"activityName": "Sunday run"}, "2026-12-07", 21.1, RACES)
check("the right distance on another day is not the race", how == [], how)
how, _ = race_result.signals({"activityName": "Sunday run"}, "2026-12-06", 21.1, [{"name": "Some race", "date": "2026-12-06"}])
check("a plan race with no distance matches on the day alone", how == ["plan"], how)
how, _ = race_result.signals({"activityName": "Sunday run"}, "2026-12-06", 9.0, [], session_type="race")
check("a planned session of type race that holds the run is the plan saying so", how == ["plan"], how)
how, _ = race_result.signals({"activityName": "Hackney race", "eventTypeDTO": {"typeKey": "race"}}, "2026-12-06", 21.3, RACES)
check("all three at once are all reported, in order", how == ["event_type", "plan", "name"], how)
how, _ = race_result.signals({"activityName": "Easy run", "eventTypeDTO": {"typeKey": "training"}}, "2026-12-01", 8.0, RACES)
check("an easy run on another day is none of the three", how == [], how)
both = [{"name": "From the calendar", "date": "2026-12-06", "distance_km": 21.1}, {"name": "Battersea Half", "date": "2026-12-06", "distance_km": 21.1, "target": "1:25"}]
check("a race listed twice names the one with a target", race_result.plan_race_for("2026-12-06", 21.2, both)["target"] == "1:25")

print("\nThe goal: the plan's target, never made up")
check("1:25 for a half is an hour and 25 minutes", race_result.goal_seconds("1:25", 21.3) == 5100)
check("a 10 km target of 42:30 is minutes and seconds", race_result.goal_seconds("42:30", 10.0) == 2550)
check("no target, no goal", race_result.goal_seconds(None, 21.3) is None and race_result.goal_seconds("", 21.3) is None)
check("a range the runner told the coach is not one time: no goal for now", race_result.goal_seconds("1:21 to 1:22", 21.3) is None)
check("a target that is no pace over the distance (1:25 typed for a 10 km) is no goal", race_result.goal_seconds("1:25", 10.0) is None
      and race_result.goal_seconds("0:10", 10.0) is None)
check("a personal record is only for a distance Garmin keeps one for",
      race_result.pb_label(21.3) == "half marathon" and race_result.pb_label(10.1) == "10K" and race_result.pb_label(5.0) == "5K"
      and race_result.pb_label(42.4) == "marathon" and race_result.pb_label(16.0) is None and race_result.pb_label(None) is None)

print("\nThe headline: true facts in a fixed order")
beat_neg = card(NEG, goal_s=2420)       # total 2385 s, 35 s under 40:20
check("beat the goal leads, then the next true fact: a negative split",
      beat_neg["facts"] == ["beat_goal", "negative_split"]
      and beat_neg["headline"] == "Park 10k done in 39:45, 35 seconds under your 40:20 goal and a negative split.", beat_neg["headline"])
beat_only = card(FADE_SMALL, goal_s=2500)
check("beat the goal alone when nothing else is true", beat_only["facts"] == ["beat_goal"]
      and beat_only["headline"] == "Park 10k done in 40:30, 1:10 under your 41:40 goal.", beat_only["headline"])
pb_neg = card(NEG, pb_for="10K")
check("a PB comes before a negative split", pb_neg["facts"] == ["pb", "negative_split"]
      and pb_neg["headline"].startswith("Park 10k done in 39:45 at 3:58 /km, with a new 10K PB and a negative split"), pb_neg["headline"])
beat_pb = card(NEG, goal_s=2420, pb_for="10K")
check("beat the goal comes before a PB", beat_pb["facts"] == ["beat_goal", "pb"]
      and beat_pb["headline"] == "Park 10k done in 39:45, 35 seconds under your 40:20 goal and a new 10K PB.", beat_pb["headline"])
neg = card(NEG)
check("a negative split, no goal: the time, the pace, the fact",
      neg["facts"][0] == "negative_split" and neg["headline"].startswith("Park 10k done in 39:45 at 3:58 /km, with a negative split"), neg["headline"])
even = card(EVEN)
check("even pacing when the halves match", even["facts"] == ["even_pacing"]
      and even["headline"] == "Park 10k done in 40:00 at 4:00 /km, with even pacing throughout.", even["headline"])
strong = card([240] * 8 + [232, 230])
check("a strong finish when the last tenth is 2% quicker than the whole (here after a negative split)",
      strong["facts"] == ["negative_split", "strong_finish"], strong["facts"])
strong_fade = card([240] * 5 + [252] * 3 + [236, 236])
check("a strong finish on a small fade (not a negative or even split) leads on its own",
      strong_fade["facts"] == ["strong_finish"] and "a strong finish" in strong_fade["headline"], strong_fade)
plain = card(FADE_SMALL)
check("no fact at all: congratulate on finishing and say the pace",
      plain["facts"] == ["finish"] and plain["headline"] == "Congratulations on finishing Park 10k in 40:30, averaging 4:03 /km.", plain["headline"])
nameless = race_result.view(name=None, how=["event_type"], rows=rows(FADE_SMALL), total_s=2430)
check("a race with no known name still reads", nameless["headline"] == "Congratulations on finishing in 40:30, averaging 4:03 /km.", nameless["headline"])
check("only the first two facts are used", len(card(NEG, goal_s=2420, pb_for="10K")["facts"]) == 2)
check("a missed goal is not in the headline: the goal is said in the goal block alone",
      "goal" not in card(NEG, goal_s=2300)["headline"] and card(NEG, goal_s=2300)["goal"]["time_delta"] == "1:25 over goal"
      and card(NEG, goal_s=2300)["beat_goal"] is False and card(NEG, goal_s=2300)["has_goal"] is True)

print("\nNever a PB or a goal that isn't known")
no_goal_no_pb = [card(c) for c in (EVEN, NEG, FADE_SMALL, FADE_BIG)]
check("with no goal and no record: no PB, no goal anywhere in the card",
      all(not re.search(r"\bPB\b|personal best|goal", json.dumps({k: v for k, v in c.items() if k not in ("has_goal", "beat_goal")}), re.I)
          and not c["has_goal"] and not c["beat_goal"] and "goal" not in c and "rows" not in c for c in no_goal_no_pb))
check("a PB appears only when it is passed in", all("pb" not in c["facts"] for c in no_goal_no_pb) and "pb" in card(NEG, pb_for="10K")["facts"])
check("beat_goal is false with no goal, and has_goal is false", card(NEG)["beat_goal"] is False and card(NEG)["has_goal"] is False)

print("\nThe story: halves, fastest km, heart rate")
for label, paces, kind in (("even", EVEN, "even"), ("negative", NEG, "negative"), ("small fade", FADE_SMALL, "slight_fade"), ("fade", FADE_BIG, "fade")):
    check(f"{label}: the halves read as {kind}", card(paces)["story"]["kind"] == kind, card(paces)["story"])
# The edges, on 4:00 /km (240 s): 1% is 2.4 s, 1.5% is 3.6 s, 5% is 12 s a km.
for first, second, kind in ((240, 237, "negative"), (240, 238, "even"), (240, 239, "even"), (240, 243, "even"), (240, 244, "slight_fade"), (240, 252, "slight_fade"), (240, 253, "fade")):
    check(f"{first} then {second} s/km is {kind}", card([first] * 5 + [second] * 5)["story"]["kind"] == kind, card([first] * 5 + [second] * 5)["story"])
odd = card([240] * 4 + [232] * 3, last=(500, 110))   # 7.5 km, the half at 3.75 km: inside the 4th km
check("the half of an odd distance is found inside a km, by interpolation, and a part-km is counted",
      odd["story"]["first_half"] == "4:00" and odd["story"]["second_half"] == "3:51", odd["story"])
check("the story names the halves, the quicker second and the fastest km",
      neg["story"]["text"].startswith("You ran the first half at 4:00 /km and the second at 3:57, 3 s/km quicker, with km 6 your fastest at 3:57"),
      neg["story"]["text"])
hrcard = card(NEG, hr=(158, 184))
check("heart rate runs from the first km's to the last whole km's", "heart rate rising from 158 to 184 bpm" in hrcard["story"]["text"], hrcard["story"]["text"])
check("heart rate that barely moved is said to hold", "heart rate holding around 150 bpm" in card(NEG, hr=(150, 152))["story"]["text"])
check("no heart rate, none said", "heart rate" not in card(NEG, has_hr=False, hr=(158, 184))["story"]["text"] and "bpm" not in card(NEG)["story"]["text"])
check("under four splits there is no story and the headline still reads",
      "story" not in race_result.view(name="Parkrun", how=["name"], rows=rows([300, 300, 300]), total_s=900))

print("\nA fade is told kindly")
fade = card(FADE_BIG)
check("more than 5% slower is a fade, with no fact to celebrate: the headline is plain and kind",
      fade["facts"] == ["finish"] and fade["headline"] == "Finished Park 10k in 41:15. The second half got hard, and you saw it through.", fade["headline"])
check("the story says the numbers and what usually helps, with no blame or cause for the body",
      fade["story"]["text"].startswith("The second half was 15 s/km slower than the first (4:00 /km, then 4:15). Starting a touch easier is the usual way")
      and not re.search(r"!|—|overtrain|injur|mistake|fail|blew|collapse|should have|because|due to|dehydrat|hit the wall", json.dumps(fade), re.I), fade["story"]["text"])
check("a fade that still beat a goal keeps the good news first", card(FADE_BIG, goal_s=2600)["facts"] == ["beat_goal"])
check("a small fade is honest and mild", "a small fade over the distance" in card(FADE_SMALL)["story"]["text"])

print("\nGoal against actual")
g = card(NEG, goal_s=2420)["goal"]
check("goal time, actual time, how far apart, the pace over the same distance",
      g == {"goal_time": "40:20", "actual_time": "39:45", "time_delta": "35 seconds under goal", "goal_pace": "4:02 /km",
            "actual_pace": "3:58 /km", "pace_delta": "4 s/km quicker", "beat": True}, g)
check("level with a goal is said level", card(NEG, goal_s=2385)["goal"]["time_delta"] == "level with goal" and card(NEG, goal_s=2385)["goal"]["pace_delta"] == "the same pace")
r = card(NEG, goal_s=2420)["rows"]
check("each km against the goal pace: target, pace, a small ahead or behind",
      len(r) == 10 and r[0] == {"label": "1", "target": "4:02", "pace": "4:00", "delta_s": -2, "delta": "2 s ahead", "ahead": True}
      and r[9] == {"label": "10", "target": "4:02", "pace": "3:57", "delta_s": -5, "delta": "5 s ahead", "ahead": True}, r[:1] + r[9:])
slow = card(NEG, goal_s=2300)["rows"]
check("behind is said behind, with ahead False", slow[0]["delta"] == "10 s behind" and slow[0]["ahead"] is False, slow[0])
check("on the goal pace is said so", card(EVEN, goal_s=2400)["rows"][0]["delta"] == "on pace" and card(EVEN, goal_s=2400)["rows"][0]["ahead"] is None)
check("the rows are labelled Goal pace, an even split of the goal, never a plan the runner made", card(NEG, goal_s=2420)["rows_label"] == "Goal pace")
part = card([240] * 5, last=(400, 96), goal_s=1296)["rows"][-1]
check("a part-km is a row of its own distance, against the same pace", part["label"] == "0.4 km" and part["pace"] == "4:00", part)
check("no goal: no block and no rows", "goal" not in card(NEG) and "rows" not in card(NEG))

print("\nRecovery next few days")
rec = lambda km: race_result.view(name="X", how=["name"], rows=rows([300] * int(km)), total_s=300 * int(km))["recovery"]  # noqa: E731
check("one heading, short text by distance, gentler for the longer race",
      rec(5)["head"] == "Recovery next few days" and "tomorrow" in rec(5)["text"] and "couple of weeks" in rec(30)["text"]
      and rec(5)["text"] != rec(12)["text"] != rec(30)["text"])
check("no medical claims, no promises about the plan, no exclamation, no em dash",
      all(not re.search(r"!|—|doctor|physio|injur|medical|your plan|we'll|will be kept|I'll", rec(k)["text"], re.I) for k in (5, 12, 30)))

print("\nThe Battersea Half: 21.3 km, 1:21:33, 3:50 /km, first half 3:54, heart rate 158 to 184")
world = json.loads((ROOT / "tests" / "fixtures" / "run_detail" / "race_battersea_half.json").read_text())
laps = analysis._laps({"lapDTOs": world["activities"][0]["laps"]})
splits = analysis.splits(laps, None)
total_s = sum(l["seconds"] for l in laps)
check("the world is 21.3 km in 4893 s (1:21:33), 3:50 /km on average",
      round(sum(l["metres"] for l in laps)) == 21300 and total_s == 4893 and analysis.clock(total_s) == "1:21:33"
      and analysis.pace(total_s / 21.3) == "3:50", (total_s, analysis.pace(total_s / 21.3)))
check("the goal arithmetic: 1:25:00 less 1:21:33 is 3:27", 85 * 60 - 4893 == 207 and analysis.clock(207) == "3:27")
with_goal = race_result.view(name="Battersea Half", how=["event_type", "plan"], rows=splits, total_s=total_s,
                             goal_s=race_result.goal_seconds("1:25", 21.3), has_hr=True)
check("with a 1:25 goal: the headline is the one Bart asked for",
      with_goal["headline"] == "Battersea Half done in 1:21:33, 3:27 under your 1:25 goal and a negative split.", with_goal["headline"])
check("its facts, goal block and halves: first half 3:54, second 3:45 (9 s/km quicker)",
      with_goal["facts"] == ["beat_goal", "negative_split"] and with_goal["goal"]["time_delta"] == "3:27 under goal"
      and with_goal["goal"]["goal_pace"] == "3:59 /km" and with_goal["goal"]["actual_pace"] == "3:50 /km"
      and (with_goal["story"]["first_half"], with_goal["story"]["second_half"], with_goal["story"]["delta_s"]) == ("3:54", "3:45", -9), with_goal["story"])
check("the first half is worked from the splits: cumulative time at 10.65 km over 10.65 km",
      abs(race_result._at(splits, 1000.0, 10650) / 10.65 - 234.0) < 1.0, race_result._at(splits, 1000.0, 10650) / 10.65)
check("the story's heart rate is the first km's and the last whole km's (158 to 184)",
      "heart rate rising from 158 to 184 bpm" in with_goal["story"]["text"], with_goal["story"]["text"])
no_goal = race_result.view(name="Battersea Half", how=["event_type"], rows=splits, total_s=total_s, has_hr=True)
check("with no goal: congratulates by the pace and the strongest true fact, with no goal and no PB words",
      no_goal["headline"] == "Battersea Half done in 1:21:33 at 3:50 /km, with a negative split and a strong finish."
      and not re.search(r"goal|PB|personal best", no_goal["headline"] + no_goal["story"]["text"], re.I)
      and "goal" not in no_goal and no_goal["has_goal"] is False, no_goal["headline"])
check("no goal and nothing to celebrate: it still congratulates and says the pace",
      race_result.view(name="Battersea Half", how=["event_type"], rows=rows([240] * 5 + [246] * 5), total_s=2430)["headline"]
      == "Congratulations on finishing Battersea Half in 40:30, averaging 4:03 /km.")

print("\nA person on miles reads miles")
MI = units.MILE_M


def mile_card(paces, **kw):
    r = rows(paces, unit_m=MI)
    return race_result.view(name="Park 10k", how=["name"], rows=r, total_s=sum(x["seconds"] for x in r), unit_m=MI, **kw)


# 6 miles at about 6:27, the second half 5 s a mile quicker.
miles_paces = [390] * 3 + [385] * 3
mc = mile_card(miles_paces, goal_s=2360)
check("paces say /mi and distances say mi, never km", "/mi" in json.dumps(mc) and "/km" not in json.dumps(mc) and "km" not in json.dumps(mc), mc["headline"])
check("the goal pace is per mile and the rows say mi", mc["goal"]["goal_pace"].endswith("/mi") and mc["rows_unit"] == "mi" and mc["goal"]["pace_delta"].endswith("s/mi quicker"), mc["goal"])
check("the story is by the mile: halves per mile, the fastest mile", "/mi" in mc["story"]["text"] and "mi 4 your fastest" in mc["story"]["text"], mc["story"]["text"])
tok = units.use(True)
try:
    auto = race_result.view(name="Park 10k", how=["name"], rows=rows(miles_paces, unit_m=MI), total_s=2340)
    check("with the person's flag on and no unit passed, the unit is miles (units.miles())", auto["avg_pace"].endswith("/mi"), auto["avg_pace"])
finally:
    units.reset(tok)
check("with the flag off it is km", card(NEG)["avg_pace"].endswith("/km"))

print("\nPersonal best: only when Garmin's own record is this run")
REAL = server_mod._call


def with_records(records: Any, boom: bool = False):
    async def fake(fn):
        if boom:
            raise RuntimeError("Garmin is down")

        class Client:
            def get_personal_record(self) -> Any:
                return records
        return fn(Client())
    server_mod._call = fake


try:
    half = lambda: asyncio.run(run_detail.personal_best_for(7001, 21.3))  # noqa: E731
    with_records([{"typeId": 5, "activityType": "running", "value": 4779.09, "activityId": 7001}])
    check("the half marathon record is this run: a PB", half() == "half marathon", half())
    with_records([{"typeId": 5, "activityType": "running", "value": 4779.09, "activityId": 6999}])
    check("the record is another run: no PB", half() is None)
    with_records([{"typeId": 5, "activityType": "running", "value": 4779.09}])
    check("a record that doesn't say which run: no PB (never assumed)", half() is None)
    with_records([{"typeId": 4, "activityType": "running", "value": 2000.0, "activityId": 7001}])
    check("this run holds the 10K record but it was a half: no PB", half() is None)
    with_records([{"typeId": 5, "activityType": "cycling", "value": 4779.09, "activityId": 7001}])
    check("another sport's record: no PB", half() is None)
    with_records([], boom=True)
    check("Garmin can't answer: no PB, and no error", half() is None)
    with_records(None)
    check("no records at all: no PB", half() is None)
    with_records([{"typeId": 5, "activityType": "running", "activityId": 7001}])
    check("a run of 16 km has no record distance to claim", asyncio.run(run_detail.personal_best_for(7001, 16.0)) is None)
finally:
    server_mod._call = REAL

print("\nThe race's name")
check("the plan's name for the race", run_detail.race_name({"name": "Battersea Half"}, "Running") == "Battersea Half")
check("the run's own name when it is one", run_detail.race_name(None, "Hackney race 10k") == "Hackney race 10k")
check("a name the watch made up is no name", run_detail.race_name(None, "Running") is None and run_detail.race_name(None, "Morning Run") is None
      and run_detail.race_name(None, "") is None and run_detail.race_name(None, None) is None)
check("the question for the Coach names the race", run_detail.race_question("Battersea Half")
      == "How did my Battersea Half go? What should I take from it, and how should I recover?" and "my race" in run_detail.race_question(None))

print("\nCopy: warm, not cheesy")
allcards = [card(NEG, goal_s=2420, pb_for="10K", hr=(158, 184)), card(EVEN), card(FADE_BIG), card(FADE_SMALL, goal_s=2300), with_goal, no_goal, mc]
allwords = []
for c in allcards:
    allwords += [c["headline"], c.get("story", {}).get("text", ""), c["recovery"]["text"]]
    allwords += [v for v in (c.get("goal") or {}).values() if isinstance(v, str)]
check("no exclamation marks, no em dashes, no emoji, no medical words, one celebratory sentence",
      all(not re.search(r"[!—\U0001F300-\U0001FAFF☀-➿]|medical|diagnos|injur|overtrain", w, re.I) for w in allwords))
check("every headline is one sentence ending in a full stop", all(c["headline"].endswith(".") and c["headline"].count(". ") <= 1 for c in allcards))

# A goal the runner told the coach (Coach memory) reaches the race result, over the plan's own target.
from garmin_mcp import coach_memory, native, run_detail  # noqa: E402

_saved = (native._person, coach_memory.targets)
native._person = lambda: "someone"
coach_memory.targets = lambda person: [{"date": "2026-11-29", "target": "1:21:30"}]
try:
    told = run_detail.plan_races({"races": [{"name": "Battersea Half", "date": "2026-11-29", "distance_km": 21.1, "target": "1:25"}]})
finally:
    native._person, coach_memory.targets = _saved
check("what the runner told the coach wins over the plan's target", told and told[0]["target"] == "1:21:30", told)

print()
if FAILED:
    print(f"{len(FAILED)} failed: " + "; ".join(FAILED))
    sys.exit(1)
print("all checks passed")
