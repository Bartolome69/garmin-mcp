"""Progress's deeper view (progress_deeper.py, Jan 2): what Pro adds, and what Free is sent of it.

What has to hold:
- Free's answer has each section's title and one true line, and none of the locked figures; everything that was on Progress
  before is in it, the same as Pro's and as that of someone Pro has nothing to do with;
- records, recaps, trends and balance are right for runs worked out by hand here;
- no runs, a few runs, no heart rate, and nonsense from the watch each leave a section out, never an empty one;
- older runs are read behind the screen, each piece once, and stop where the runs do; a new run is in the next answer;
- the events are sent once a day for a person and section, with known words only.

    .venv/bin/python tests/progress_deeper_test.py
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests import pro_test as base  # noqa: E402  (its environment, demo Garmin and helpers)
from garmin_mcp import confidence_history, event_budget, garmin_cache, goal_confidence, hosted, pro, progress_deeper as deeper, store, support  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

check, person, posted = base.check, base.person, base.posted
WEB, NATIVE = base.WEB, base.NATIVE
TODAY = date(2026, 12, 17)      # a Thursday
_ids = iter(range(900_000, 999_999))


def run(day: date, km: float, pace: float, hr: float | None = 140, name: str = "Morning Run", **more: Any) -> dict[str, Any]:
    seconds = km * pace
    return {"activityId": next(_ids), "activityName": name, "activityType": {"typeKey": "running"}, "startTimeLocal": f"{day.isoformat()} 07:00:00",
            "distance": km * 1000, "duration": seconds, "movingDuration": seconds, **({"averageHR": hr} if hr else {}), **more}


def year(today: date = TODAY, weeks: int = 52, hr: bool = True) -> list[dict[str, Any]]:
    """Three easy runs and a long one a week. Easy pace is 1 s/km quicker every week at the same heart rate."""
    out = []
    for i in range(weeks):
        end = today - timedelta(weeks=i)
        out += [run(end - timedelta(days=d), km, 330 + i, 140 if hr else None, name) for d, km, name in
                ((1, 8, "Morning Run"), (3, 8, "Morning Run"), (4, 6, "Morning Run"), (5, 18, "Long run"))]
    return out


def made(rows: list[dict[str, Any]], today: date = TODAY, goal: float | None = None) -> dict[str, Any]:
    return deeper.made(deeper.rows_of(rows, today), today, goal)


def section_trends() -> None:
    found = made(year())
    t = found["trends"]["data"]
    check("a week for every week held, this one included", len(t["weeks"]) in (52, 53) and t["weeks"][-1]["start"] == "2026-12-14", len(t["weeks"]))
    check("its km, longest run and load", t["weeks"][20]["km"] == 40 and t["weeks"][20]["long"] == 18 and t["weeks"][20]["load"] > 0, t["weeks"][20])
    check("easy pace by month at the usual easy heart rate", t["pace"]["hr"] == 140 and t["pace"]["points"][-1]["paceSeconds"] < t["pace"]["points"][0]["paceSeconds"], t["pace"])
    check("the headline says the change in the last half year", found["trends"]["headline"].startswith("Your easy runs are ")
          and found["trends"]["headline"].endswith("s/km faster than in June"), found["trends"]["headline"])
    flat = made(year(hr=False))
    check("no heart rate: no pace, and the headline is the distance", "pace" not in flat["trends"]["data"]
          and flat["trends"]["headline"] == "You've run 1,040 km in the last 6 months", flat["trends"]["headline"])
    gap = made([run(TODAY - timedelta(days=100), 10, 330), run(TODAY - timedelta(days=2), 10, 330)])["trends"]["data"]["weeks"]
    check("weeks without a run are there, at nothing", len(gap) == 15 and [w["km"] for w in gap].count(0) == 13, gap)
    few = made([run(TODAY - timedelta(days=d), 5.5, 330) for d in (1, 12)])
    check("a short history says since when", few["trends"]["headline"] == "You've run 11 km since 5 Dec", few["trends"]["headline"])


def section_records() -> None:
    rows = [run(date(2026, 3, 8), 21.1, 300, 165, "Spring half marathon race"), run(date(2026, 9, 6), 10.02, 290, 168, "City 10K race"),
            run(date(2026, 12, 6), 10.01, 280, 169, "Winter 10K race"), run(date(2026, 10, 4), 5.0, 360, 138),
            run(date(2026, 5, 2), 12, 320, 150, **{"fastestSplit_1000": 251.0, "fastestSplit_5000": 1390.0}),
            run(date(2026, 6, 2), 12, 320, 150, **{"fastestSplit_1000": 61.0})]
    found = made(rows)["records"]
    by = {r["key"]: r for r in found["data"]["rows"]}
    check("the quickest at each distance, with its day and run", by["10k"]["value"] == "46:43" and by["10k"]["date"] == "2026-12-06"
          and by["10k"]["runId"] == str(rows[2]["activityId"]) and by["half"]["date"] == "2026-03-08", by)
    check("a stretch inside a longer run counts", by["1k"]["value"] == "4:11" and by["5k"]["value"] == "23:10", by)
    check("new only in the last 30 days, and by how much", by["10k"]["isNew"] and by["10k"]["beat"] == 103 and not by["half"]["isNew"], by["10k"])
    check("no marathon run: no marathon row", "marathon" not in by)
    check("the headline is the new one", found["headline"] == "New 10k best of 46:43 on 6 Dec", found["headline"])
    half = made([run(TODAY - timedelta(days=185), 10.0, 300, name="City 10K race"), rows[2]])["records"]["headline"]
    check("with half a year to go by, it says from when", half == "New best 10k since June: 46:43 on 6 Dec", half)
    check("a first 10k breaks no record", not made([run(date(2026, 12, 6), 10.0, 300, name="Winter 10K race")])["records"]["data"]["rows"][0]["isNew"])
    check("an easy 5 km, slower than their own 10k, isn't their 5k", {r["key"] for r in made([rows[3], rows[2]])["records"]["data"]["rows"]} == {"10k"})
    laps = [{"distance": 1000.0, "duration": 300.0}, {"distance": 1000.0, "duration": 238.0}, {"distance": 400.0, "duration": 60.0}]
    from garmin_mcp import progress_screen
    r = progress_screen._run(run(date(2026, 5, 2), 9, 320, 150, "Intervals"), TODAY)
    check("a kilometre lap is a 1k, where no stretch is given", deeper.efforts(r, laps) == {"1k": 238}, deeper.efforts(r, laps))


def section_free(locked: dict[str, Any], whole: dict[str, Any], d: dict[str, Any], now: date) -> None:
    """Jan 2: fitness, the recap and the bests are Pro's, and Free's charts go back 8 weeks."""
    had, left = whole["plan"]["progress"], locked["plan"]["progress"]
    check("the runner has the sections that are Pro's", {"fitness", "records", "recap"} <= set(had) and had["fitness"].get("easy"), had.keys())
    check("Free is sent none of them", not {"records", "recap"} & set(left) and set(left.get("fitness") or {}) <= {"long"} and left["coming"] == [], left.keys())
    weeks = ((left.get("fitness") or {}).get("long") or {}).get("weeks") or []
    check("of the long runs, only what the plan has", all(w["km"] is None for w in weeks), weeks)
    said = json.dumps({k: v for k, v in locked.items() if k != "deeper"})
    check("nor any of their words", had["recap"]["text"] not in said and not any(f'"{r["title"]}"' in said for r in had["records"]))
    first = (now - timedelta(days=now.weekday(), weeks=8)).isoformat()
    check("its runs are the 8 weeks' and the one the tiles measure from", locked["weeks"] == 8 and min(r["date"] for r in locked["runs"]) >= first
          and locked["runs"] == [r for r in whole["runs"] if r["date"] >= first] and len(locked["runs"]) < len(whole["runs"]), len(locked["runs"]))
    check("this week against last, the plan and the load are everyone's", locked["week"] == whole["week"]
          and {k: v for k, v in locked["plan"].items() if k != "progress"} == {k: v for k, v in whole["plan"].items() if k != "progress"})
    row = next(s for s in d["sections"] if s["key"] == "fitness")
    check("fitness is a title and a line", row["title"] == "Fitness" and ("reps averaged" in row["headline"] or "easy pace" in row["headline"]), row)
    from garmin_mcp import progress_screen
    runs = [{"id": "1", "type": "long", "date": "2026-11-01", "totalKm": 30}, {"id": "2", "type": "easy", "date": "2026-12-10", "totalKm": 9},
            {"id": "3", "type": "race", "date": "2026-10-20", "totalKm": 42}]
    far = progress_screen._longest(runs, None, "2026-11-16")
    check("a longest run older than that is sent for its tile, and a race isn't one", far and far["id"] == "1", far)
    check("the block's own, when there is a plan", progress_screen._longest(runs, {"start": "2026-11-16", "currentWeek": 3}, "2026-11-16") is None)


def section_recaps() -> None:
    rows = [run(date(2026, 9, 1), 10, 330), run(date(2026, 9, 20), 30, 360), run(date(2026, 10, 3), 10, 330), run(date(2026, 10, 10), 22.4, 360),
            run(date(2026, 10, 18), 10.0, 290, 168, "City 10K race"), run(date(2026, 12, 3), 9, 330)]
    got = made(rows)["recaps"]["data"]["months"]
    check("finished months with a run, newest first", [m["title"] for m in got] == ["October 2026", "September 2026"], got)
    check("October's figures", (got[0]["km"], got[0]["runs"], got[0]["longest"], got[0]["change"]) == (42.4, 3, 22.4, 2)
          and got[0]["seconds"] == 3300 + 8064 + 2900 and got[0]["best"] == {"label": "10k", "value": "48:20"}, got[0])
    check("in a sentence or two", got[0]["text"] == "You ran 42 km in 3 runs, 3 h 58 min in all, 2 km more than September. "
          "Your longest was 22.4 km, and your best 10k was 48:20.", got[0]["text"])
    late = made([run(date(2026, 10, 20), 10, 330), run(date(2026, 11, 4), 30, 330)])["recaps"]["data"]["months"]
    check("a month history begins in is said from that day, and nothing is measured against it",
          late[1]["text"].startswith("From 20 Oct you ran 10 km in 1 run,") and late[0]["change"] is None, late)
    check("this month isn't finished", made([run(date(2026, 12, 2), 10, 330), run(date(2026, 12, 9), 10, 330)]).get("recaps") is None)


def section_balance() -> None:
    days = [timedelta(days=d) for d in (2, 5, 8, 12)]
    rows = [run(TODAY - days[0], 10, 330), run(TODAY - days[1], 10, 300, 160, "Tempo"), run(TODAY - days[2], 10, 330), run(TODAY - days[3], 20, 350, name="Long run")]
    b = made(rows, goal=42.195)["balance"]
    s = b["data"]["spans"][0]
    check("shares of the distance", (s["easy"], s["long"], s["quality"], s["weeks"]) == (40, 40, 20, 4), s)
    check("against the goal distance's target", b["data"]["target"] == {"easy": 50, "long": 35, "quality": 15} and b["data"]["targetFor"] == "a marathon"
          and s["line"] == "Less easy running than a simple target for a marathon: 40% against about 50%.", b)
    check("twelve weeks only once there are more than five", len(b["data"]["spans"]) == 1 and len(made(year())["balance"]["data"]["spans"]) == 2)
    check("every share adds up to 100", all(x["easy"] + x["long"] + x["quality"] == 100 for x in made(year())["balance"]["data"]["spans"]))
    check("the headline is a count", b["headline"] == "1 of your 4 runs in the last 4 weeks was quality", b["headline"])
    check("each goal has a target of 100", all(sum(t) == 100 for t in deeper.TARGETS.values()) and set(deeper.TARGETS) == set(deeper.TARGET_SAID))


def section_estimate() -> None:
    def week(i: int, seconds: int, **more: Any) -> dict[str, Any]:
        return {"week": (date(2026, 11, 2) + timedelta(weeks=i)).isoformat(), "date": "2027-04-25", "km": 42.195, "seconds": seconds, "score": 60 + i,
                "target": 12600, "v": goal_confidence.ALGORITHM, **more}
    got = deeper.estimate([week(0, 13380), week(1, 13200), week(2, 12960)], TODAY, True)
    check("the weeks, the goal and the change", [p["seconds"] for p in got["points"]] == [13380, 13200, 12960] and got["goal"]["said"] == "3:30"
          and "quicker" in got["line"] and got["_headline"].startswith("Your estimated finish is 7 min"), got)
    wait = deeper.estimate([week(0, 13380), week(1, 13200)], TODAY, True)
    check("fewer than three: it says when", wait == {"wait": "Your trend appears after 3 weeks of running.", "have": 2, "need": 3}, wait)
    check("another race's weeks aren't this one's", "wait" in deeper.estimate([week(0, 13380, date="2027-02-01"), week(1, 13200), week(2, 12960)], TODAY, True))
    check("nor are an older version's", "wait" in deeper.estimate([week(0, 13380, v=1), week(1, 13200), week(2, 12960)], TODAY, True))
    check("no goal race: no section", deeper.estimate([], TODAY, False) is None)


def drawn() -> None:
    """What is sent: nothing left for an app to work out (progress_draw.py)."""
    from garmin_mcp import progress_draw as draw, units
    runs = year(weeks=80)
    found = {k: v["data"] for k, v in made(runs).items()}
    t = draw.trends(found["trends"], TODAY)
    check("a range for each that shows something different", [r["key"] for r in t["ranges"]] == ["6m", "12m", "all"] == list(t["views"]))
    six = t["views"]["6m"]["km"]
    check("six months is a bar a week, this week marked", len(six["bars"]) == 26 and six["bars"][-1]["now"] is True and six["note"] is None
          and six["bars"][-1]["text"].startswith("This week: "), six["bars"][-1])
    every = t["views"]["all"]
    check("more than fit are averaged, without this week, and said", len(every["km"]["bars"]) <= draw.MOST_BARS and every["km"]["note"] == "Each bar is the average of 2 weeks."
          and every["long"]["note"] == "Each bar is the longest run of 2 weeks." and not any(b.get("now") for b in every["km"]["bars"]), every["km"]["note"])
    check("the headline is over the finished weeks", six["headline"] == "You averaged 40 km a week over 25 weeks.", six["headline"])
    check("every bar and gridline is inside its chart", all(0 <= x <= 1 for v in t["views"].values() for c in v.values()
                                                       for x in [*(b["h"] for b in c["bars"]), *(g["at"] for g in c["grid"])]))
    few = draw.trends(made(year(weeks=10))["trends"]["data"], TODAY)
    check("less than six months: one range, so no picker", [r["key"] for r in few["ranges"]] == ["all"])
    zero = draw._chart(draw._bars([{"start": "2026-12-07", "km": 0, "long": 0, "load": 0}, {"start": "2026-12-14", "km": 0, "long": 0, "load": 0}], None, "km", TODAY), "km")
    check("weeks without a kilometre draw as nothing", [b["h"] for b in zero["bars"]] == [0, 0], zero)
    pace = t["pace"]["views"]["12m"]
    check("the steady pace: quicker is higher, along its dates", pace["points"][-1]["y"] < pace["points"][0]["y"] and (pace["points"][0]["x"], pace["points"][-1]["x"]) == (0, 1)
          and pace["axis"][0] < pace["axis"][1], pace["axis"])
    plan = draw.estimate({"line": "L.", "goal": {"seconds": 12600, "said": "3:30"}, "points": [{"week": w, "seconds": n, "said": "x", "score": 60}
                          for w, n in (("2026-11-02", 13380), ("2026-11-09", 13200), ("2026-11-23", 12960))]}, TODAY)
    check("the estimate's scale holds the goal", plan["axis"] == ["3:30", "3:45"] and plan["goalAt"] == 0 and [p["x"] for p in plan["points"]] == [0, 0.3333, 1], plan)
    rows = [{"date": TODAY.isoformat(), "totalKm": 10.0, "seconds": 3600}, {"date": (TODAY - timedelta(days=7)).isoformat(), "totalKm": 8.04, "seconds": 2700},
            {"date": TODAY.isoformat(), "totalKm": 40.0, "seconds": 5400, "sport": "ride"}]
    w = draw.week(rows, TODAY)
    check("this week against last, rides left out", [(r["value"], r["last"]) for r in w["rows"]] == [("10 km", "8 km last week"), ("1", "1 last week"), ("1 h", "45 min last week")], w)
    check("no run in either week: no such line", draw.week(rows[2:], TODAY) is None)
    token = units.use(True)
    try:
        said = json.dumps([draw.in_their_unit({k: draw.DRAWN[k](v, TODAY) for k, v in found.items()}), draw.week(rows, TODAY)], ensure_ascii=False)
    finally:
        units.reset(token)
    check("in miles everywhere for someone who reads miles", " mi" in said and "/mi" in said and not re.search(r"\d ?km\b|/km\b", said), re.findall(r".{20}\d ?km\b.{10}|.{20}/km\b", said)[:3])


def odd_runners() -> None:
    check("no runs: no sections", made([]) == {})
    nonsense = [run(TODAY, 900, 300), run(TODAY, 10, 10), {"activityType": None}, {**run(TODAY, 5, 300), "distance": "x"}, {**run(TODAY, 5, 300), "startTimeLocal": None}]
    check("nonsense: no sections", made(nonsense) == {})
    check("one run: nothing with nothing to say", set(made([run(TODAY, 5, 300)])) <= {"records"}, made([run(TODAY, 5, 300)]).keys())


def kept_here() -> None:
    """Accounts whose runs Daash has already: all of them are used, nothing is read, and a Garmin CSV can add older ones."""
    from garmin_mcp import official_data, server as server_mod
    rows, counts = year(weeks=60), {"activities": {"count": 1, "latest_start": 1, "last_received": 1}}
    was = server_mod._official_only, official_data.activity_rows, official_data.connect_activities, store.official_summary_counts, server_mod._history_link
    server_mod._official_only, official_data.activity_rows = lambda: "gu", lambda *_: rows
    official_data.connect_activities, store.official_summary_counts = lambda _a, r: r, lambda _a: counts
    server_mod._history_link = lambda: "https://example.test/history"
    try:
        ask = lambda: asyncio.run(deeper.payload(rows[:20], None, TODAY - timedelta(weeks=12), TODAY, "open"))  # noqa: E731
        got, reading = ask()
        check("all the runs held are used, with nothing to read", len(got["sections"][0]["ranges"]) == 3 and not reading and "hint" not in got, got.keys())
        rows = year(weeks=5)
        counts = {"activities": {"count": 2, "latest_start": 1, "last_received": 2}}
        got, _ = ask()
        check("little history: what there is, and where a Garmin CSV goes", got["hint"] == {
            "text": "Your trends fill in as you run.", "link": {"label": "Import older runs with a Garmin CSV", "href": "https://example.test/history"}} and got["sections"], got.get("hint"))
        server_mod._history_link = lambda: None
        check("with no way to import, no mention of one", ask()[0]["hint"] == {"text": "Your trends fill in as you run.", "link": None})
    finally:
        server_mod._official_only, official_data.activity_rows, official_data.connect_activities, store.official_summary_counts, server_mod._history_link = was


SECRET_KEYS = ("weeks", "views", "ranges", "bars", "shares", "figures", "when", "note", "pace", "points", "rows", "months", "spans", "target", "goal", "line", "runId", "value", "wait")


def http() -> None:
    # One loop for every request, as in production: what is read behind a screen goes on after its answer.
    with TestClient(hosted.build_app(), base_url="http://localhost") as client:
        asking(client)


def asking(client: TestClient) -> None:
    now = date.today()
    asked: list[tuple[str, str]] = []
    every = year(now, 60)
    # Every distance has a figure of its own, so a leak of one can be looked for.
    every.append(run(now - timedelta(days=40), 10.0, 277, 168, "City 10K race"))

    def activities(a: str, b: str, *_: Any, **__: Any) -> list[dict[str, Any]]:
        asked.append((a, b))
        return [dict(r) for r in every if a <= r["startTimeLocal"][:10] <= b]
    base.DEMO.get_activities_by_date = activities

    def get(who: dict, native: bool = False) -> dict[str, Any]:
        res = client.get("/app/api/v1/progress" if native else "/app/api/progress", headers={**who, **(NATIVE if native else WEB)})
        assert res.status_code == 200, res.text
        return res.json()

    def settled(who: dict, native: bool = False) -> dict[str, Any]:
        for _ in range(40):
            got = get(who, native)
            if not got["plan"]["progress"].get("reading"):
                return got
            time.sleep(0.1)
        return got

    os.environ.pop("DAASH_PRO", None)
    _, _, off = person("off@deeper.example", None)
    plain = settled(off)
    check("Pro off: Progress as it was, and no older runs read", "deeper" not in plain and "pro" not in plain
          and min(a for a, _ in asked) >= (now - timedelta(days=130)).isoformat(), min(asked))

    os.environ["DAASH_PRO"] = "on"
    f_token, f_pid, free = person("free@deeper.example", None)
    asked.clear()
    locked = settled(free)
    d = locked["deeper"]
    check("Free: every section is a title and a line", d["locked"] is True and [s["key"] for s in d["sections"]][0] == "trends"
          and all(set(s) == {"key", "title", "headline"} and s["headline"] for s in d["sections"]), d)
    check("with the one offer under them, and no price in it", d["card"]["title"] == "See your full progress with Daash Pro" and "£" not in json.dumps(d))
    def names(x: Any) -> set[str]:
        return set(x) | set().union(*map(names, x.values())) if isinstance(x, dict) else set().union(*map(names, x)) if isinstance(x, list) else set()
    keys = names(d)
    check("none of what is locked is in it, by name", not keys & set(SECRET_KEYS), keys & set(SECRET_KEYS))
    check("Free looks back half a year", (now - timedelta(days=230)).isoformat() < min(a for a, _ in asked) < (now - timedelta(days=180)).isoformat(), min(asked))

    p_token, p_pid, paying = person("pro@deeper.example", None)
    store.save_pro_subscription(support.ref_for(p_pid), plan="monthly", status="active", subscription="sub_x", customer="cus_x", price="price_pro_m_gbp",
                                current_period_end=int(time.time()) + 86400 * 20, updated_at=1, now=1)
    first = get(paying)
    check("the first look says older runs are being read, and no hint yet", first["plan"]["progress"].get("reading") and "hint" not in first["deeper"], first["deeper"].keys())
    asked.clear()
    whole = settled(paying)
    o = whole["deeper"]
    check("Pro: the same sections, whole", o["locked"] is False and [s["key"] for s in o["sections"]] == [s["key"] for s in d["sections"] if s["key"] != "fitness"] and "card" not in o
          and all("headline" not in s for s in o["sections"]), o.keys())
    weeks = o["sections"][0]["views"]["12m"]["km"]["bars"]
    check("with more than a year of weeks", len(weeks) >= 52, len(weeks))
    text, told = json.dumps(locked), {str(r["value"]) for r in next(s for s in o["sections"] if s["key"] == "records")["rows"]}
    texts = [m["text"] for m in next(s for s in o["sections"] if s["key"] == "recaps")["months"]]
    line = next(s["headline"] for s in d["sections"] if s["key"] == "records")
    check("Free has one record's time, in its line, and no recap's sentence", sum(v in json.dumps(d) for v in told) == 1 and any(v in line for v in told)
          and not any(v in json.dumps(d) for v in texts), (told, line))
    strip = lambda body: {k: v for k, v in body.items() if k not in ("deeper", "pro")}  # noqa: E731
    check("everything that was on Progress is the same for Pro and without Pro", strip(whole) == strip(plain), [k for k in strip(plain) if strip(plain)[k] != strip(whole).get(k)])
    section_free(locked, whole, d, now)
    check("the native app's deeper view is the same", settled(paying, True)["deeper"] == o and settled(free, True)["deeper"] == d)
    check("and the rest of it as it was, as it has no locked rows to draw", strip(settled(free, True)) == strip(settled(paying, True)))
    n = settled(free, True)
    check("with no state or link to buy by", "pro" not in n and not any(w in json.dumps(n) for w in ("£", "stripe.com", "4.99")))
    check("the web app has the state beside it", locked["pro"]["status"] == "free" and "progress" in locked["pro"]["gates"])
    for _ in range(3):
        get(paying)
    asked_once = [a for a in asked if a[1] < (now - timedelta(days=130)).isoformat()]
    check("each older piece is read once", len(asked_once) == len(set(asked_once)), asked_once)
    deeper._READ_AT.clear()
    settled(paying)
    deeper._READ_AT.clear()
    asked.clear()
    settled(paying)
    check("and no more once the runs have stopped", garmin_cache.get(p_token, deeper.KEPT, "")[1]["done"] and not [a for a in asked if a[1] < (now - timedelta(days=130)).isoformat()], asked)

    def stopped(*_: Any, **__: Any) -> Any:
        raise RuntimeError("not connected")
    base.DEMO.get_activities_by_date = stopped
    garmin_cache.forget(p_token, {"activities"})
    hosted_session_clear()
    res = client.get("/app/api/progress", headers={**paying, **WEB})
    check("their watch's connection stopped: an error, so the apps keep the Progress they have", res.status_code == 502, res.status_code)
    base.DEMO.get_activities_by_date = activities
    hosted_session_clear()
    asked.clear()
    check("connected again: the same sections, without reading the years before again", get(paying)["deeper"] == o
          and not [a for a in asked if a[1] < (now - timedelta(days=130)).isoformat()], asked)

    # -- the weekly estimates of somebody who has never opened Goal confidence are worked out behind the screen
    _, e_pid, early = person("early@deeper.example", None)
    real_goal, real_fill, tried = deeper.native._goal_km, goal_confidence.weekly_estimates, []

    async def worked_out(today: date) -> list[dict[str, Any]]:
        tried.append(today)
        await asyncio.sleep(0.3)
        confidence_history.keep_week(e_pid, [{"week": (today - timedelta(days=today.weekday(), weeks=i)).isoformat(), "date": (today + timedelta(days=90)).isoformat(),
                                              "km": 42.195, "seconds": 12600 + 60 * i, "score": 60, "target": 12600, "v": goal_confidence.ALGORITHM, "back": True}
                                             for i in range(11, -1, -1)])
        return []
    deeper.native._goal_km, goal_confidence.weekly_estimates = lambda _p: (42.195, None, None), worked_out
    one = get(early)
    check("first look: the app is told to ask again", bool(one["plan"]["progress"].get("reading")) and "hint" not in one["deeper"])
    part = next((x for x in settled(early)["deeper"]["sections"] if x["key"] == "estimate"), {})
    check("then Free has a line about their own estimate, and it was worked out once", "Your estimated finish" in part.get("headline", "") and len(tried) == 1, [part, tried])

    # Worked out while the same answer was being made: it has them, rather than saying to wait three weeks.
    _, e_pid, quick = person("quick@deeper.example", None)
    sections, slow = deeper._sections, deeper._filling

    async def during(*args: Any) -> Any:
        out = await sections(*args)
        await worked_out(now)
        return out
    deeper._sections, deeper._filling = during, lambda *_: False
    part = next((x for x in get(quick)["deeper"]["sections"] if x["key"] == "estimate"), {})
    check("weeks that arrive while the screen is being answered are in it", "Your estimated finish" in part.get("headline", ""), part)
    deeper._sections, deeper._filling = sections, slow
    tried.pop()

    async def nothing(today: date) -> list[dict[str, Any]]:
        tried.append(today)
        return []
    goal_confidence.weekly_estimates = nothing
    _, _, fresh = person("fresh@deeper.example", None)
    settled(fresh)
    get(fresh)
    part = next((x for x in get(fresh)["deeper"]["sections"] if x["key"] == "estimate"), {})
    check("too little to judge: when it appears, tried once and no more", part.get("headline") == "Your trend appears after 3 weeks of running." and len(tried) == 2, [part, tried])
    deeper.native._goal_km, goal_confidence.weekly_estimates = real_goal, real_fill

    every.append(run(now, 31, 330))
    garmin_cache.forget(p_token, {"activities"})
    hosted_session_clear()
    check("a new run is in the next answer", get(paying)["deeper"]["sections"][0]["views"]["6m"]["long"]["bars"][-1]["label"] == "31")
    was = garmin_cache.get(p_token, deeper.MADE, "")[1]["sign"]
    real, calls = deeper.made, []
    deeper.made = lambda *a: calls.append(1) or real(*a)
    get(paying)
    check("and nothing is worked out again until something changes", not calls and garmin_cache.get(p_token, deeper.MADE, "")[1]["sign"] == was)
    deeper.made = real

    def refuse(*_: Any) -> None:
        raise RuntimeError("no")
    keep, pro.standing = pro.standing, refuse
    check("the check failing leaves the screen as it was before Pro", "deeper" not in get(free) and get(free)["runs"])
    pro.standing = keep
    keep, deeper.view = deeper.view, refuse
    check("so does the deeper view failing", "deeper" not in get(free) and get(free)["runs"])
    deeper.view = keep

    # -- a trial, a friend, a route taken out, and someone new
    os.environ["DAASH_PRO_TRIAL_DAYS"] = "14"
    _, t_pid, tess = person("tess@deeper.example", None)
    check("opening Progress first starts the trial, unlocked", get(tess, True)["deeper"]["locked"] is False)
    with store._connect() as conn:
        conn.execute("UPDATE pro_trials SET trial_started_at = trial_started_at - 1296000, trial_ends_at = trial_ends_at - 1296000 WHERE ref = ?", (support.ref_for(t_pid),))
    over = settled(tess)
    check("after it, Progress is Free's: a title and a line each, and the card", over["deeper"]["locked"] is True and over["pro"]["status"] == "free"
          and all(set(x) == {"key", "title", "headline"} for x in over["deeper"]["sections"]) and "card" in over["deeper"], over["deeper"])
    os.environ["DAASH_PRO_TRIAL_DAYS"] = "0"
    os.environ["DAASH_PRO_ROUTES"] = "official"
    check("a route Pro doesn't reach sees nothing of it", "deeper" not in get(free))
    os.environ.pop("DAASH_PRO_ROUTES")
    friendly, pro.analytics.is_friend = pro.analytics.is_friend, lambda who: who == f_pid
    check("nor does a friend", "deeper" not in get(free))
    pro.analytics.is_friend = friendly
    base.DEMO.get_activities_by_date = lambda *_a, **_k: []
    _, _, new = person("new@deeper.example", None)
    none = settled(new)["deeper"]
    check("no runs: no locked rows with nothing behind them, and no offer on its own", all(s["key"] == "estimate" for s in none["sections"]), none)

    # -- events
    base.SENT.clear()
    event_budget._said.clear()

    def say(name: str, props: dict, extra: dict = WEB) -> int:
        return client.post("/app/api/event", headers={**free, **extra}, json={"name": name, "properties": props}).status_code
    for _ in range(3):
        say("progress_section_viewed", {"section": "records", "locked": True, "km": 412})
    say("progress_section_viewed", {"section": "trends", "locked": True}, NATIVE)
    say("progress_range_changed", {"range": "12m"}), say("progress_range_changed", {"range": "12m"})
    seen = posted("progress_section_viewed")
    check("a section is counted once a day, with the section and whether it was locked", sorted(e["properties"]["section"] for e in seen) == ["records", "trends"]
          and all(e["properties"]["locked"] is True and "km" not in e["properties"] for e in seen), seen)
    check("with where it was seen", {e["properties"]["platform"] for e in seen} == {"pwa", "ios"}, seen)
    check("so is a range", [e["properties"]["range"] for e in posted("progress_range_changed")] == ["12m"])
    check("other words are refused", say("progress_section_viewed", {"section": "salary", "locked": True}) == 400 and say("progress_section_viewed", {"section": "trends"}) == 400
          and say("progress_range_changed", {"range": "2 years"}) == 400)
    say("pro_paywall_viewed", {"feature": "progress_records"})
    paywall = posted("pro_paywall_viewed")
    check("the paywall says which section it was opened from", len(paywall) == 1 and paywall[0]["properties"]["trigger"] == "progress_records", paywall)


def hosted_session_clear() -> None:
    """What the process remembers of Garmin's answers, forgotten, as it is a few minutes later."""
    for session in list(hosted._SESSIONS.values()):
        session.forget()


def main() -> int:
    for part in (section_trends, section_records, section_recaps, section_balance, section_estimate, drawn, odd_runners, kept_here, http):
        part()
    print(f"\n{len(base.failures)} failed" if base.failures else "\nall checks passed")
    return 1 if base.failures else 0


if __name__ == "__main__":
    sys.exit(main())
