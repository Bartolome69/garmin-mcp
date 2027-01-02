"""What Goal confidence remembers (confidence_history.py): the weekly estimate, past builds, and that both go with the account.

    python tests/confidence_history_test.py
"""

from __future__ import annotations

import asyncio
import os
import secrets
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-confidence-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()

from confidence_personas import MAR, Runner, personas, ramp  # noqa: E402
from garmin_mcp import confidence_history as history  # noqa: E402
from garmin_mcp import goal_confidence, store  # noqa: E402
from garmin_mcp import server as server_mod  # noqa: E402

FAILED: list[str] = []
TODAY = date(2026, 10, 7)


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {str(detail)[:300]}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


def old_marathon(weeks_ago: int = 50, weeks: int = 16) -> list[dict]:
    """A build and the marathon at the end of it, a year back."""
    race_day = TODAY - timedelta(weeks=weeks_ago)
    r = Runner(race_day, easy=310).weeks(ramp(80, weeks, .9), ramp(32, weeks, .95, .6), days=5)
    r.run(0, 42.4, 9910 / 42.4, "City Marathon", race=True)
    return r.rows


def test_weeks() -> None:
    p = personas(TODAY)["marathon-sub3"]
    got = goal_confidence.assess(**p.inputs())
    kept = history.with_week([], got, TODAY)
    check("a scored week is kept as a few figures", kept and set(kept[0]) == {
        "week", "date", "km", "seconds", "low", "high", "score", "band", "target", "v"}, kept)
    check("the same week again writes nothing", history.with_week(kept, got, TODAY) is None)
    moved = {**got, "score": got["score"] - 2}
    check("a changed one replaces it", len(history.with_week(kept, moved, TODAY)) == 1)
    check("one week draws no trend", history.trend(kept, got) is None)
    for back in range(1, history.KEEP_WEEKS + 10):
        if back == 2:
            check("nor do two", len(kept) == 2 and history.trend(kept, got) is None)
        if back == 3:
            check("three do", len(history.trend(kept, got)["weeks"]) == 3)
        kept = history.with_week(kept, {**got, "estimate": {**got["estimate"], "seconds": got["estimate"]["seconds"] + 60 * back}},
                                 TODAY - timedelta(weeks=back)) or kept
    check("weeks are capped", len(kept) == history.KEEP_WEEKS and kept == sorted(kept, key=lambda w: w["week"]))
    trend = history.trend(kept, got)
    check("the trend says where it went", len(trend["weeks"]) == history.TREND_WEEKS and "quicker" in trend["line"], trend["line"])
    check("last week's band is passed on", history.previous(kept, got["race"], TODAY)["band"] == got["band"])
    check("another race's weeks aren't this one's", history.previous(kept, {"date": "2027-01-01"}, TODAY) is None)
    other = [{**w, "v": 1} for w in kept[:-1]] + kept[-1:]
    check("another version's figures aren't drawn beside these", history.trend(other, got) is None)
    check("a race with no score keeps nothing", history.with_week([], goal_confidence.assess(**personas(TODAY)["ultra"].inputs()), TODAY) is None)


def _inputs(p) -> dict:
    """A persona as the engine is asked, with its sessions in the engine's own shape, as payload() has them."""
    sessions = [s for s in (goal_confidence._session(x) for x in p.sessions) if s]
    return {**p.inputs(), "sessions": sessions}


def test_past_weeks() -> None:
    """The weeks before someone first opens it: worked out from only what was known then, once, beside the live ones."""
    p = personas(TODAY)["marathon-sub3"]
    inputs = _inputs(p)
    got = goal_confidence.assess(**inputs)
    sundays = history.past_sundays(TODAY)
    check("they are the last Sundays, one a week", len(sundays) == history.TREND_WEEKS - 1 and all(d.weekday() == 6 and d < TODAY for d in sundays)
          and {(b - a).days for a, b in zip(sundays, sundays[1:])} == {7} and (TODAY - sundays[-1]).days <= 7, sundays)
    sunday = sundays[-3]
    row = history.as_of(sunday, inputs, p.runs)
    blind = history.as_of(sunday, inputs, [r for r in p.runs if r["startTimeLocal"][:10] < sunday.isoformat()])
    check("nothing from that Sunday on goes in", row == blind and row["back"] is True and row["week"] == (sunday - timedelta(days=6)).isoformat(), (row, blind))
    loud = [*p.runs, {**p.runs[-1], "activityId": 99, "startTimeLocal": f"{sunday} 09:00:00", "activityName": "Race", "distance": 10000, "duration": 2000, "movingDuration": 2000}]
    check("not a race that very day either", history.as_of(sunday, inputs, loud) == row)
    check("nor Garmin's prediction, which is today's", history.as_of(sunday, {**inputs, "garmin_seconds": int(row["seconds"] * .9)}, p.runs) == row)

    person = "filled-1"
    live = {**history.with_week([], got, TODAY)[0]}
    seen = {**live, "week": history._week_of(sundays[-2]), "seconds": 12345}
    other = {**live, "week": history._week_of(sundays[-1]), "km": 10.0, "date": "2026-11-01"}
    history.keep_week(person, [seen, other, live])
    check("weeks are missing, so they're wanted", history.wants_fill(person, history.weeks(person), got, TODAY))
    history.fill(person, got, inputs, p.runs, TODAY)
    kept = history.weeks(person)
    mine = [w for w in kept if w["km"] == live["km"]]
    check("a whole chart on the first day", len(history.trend(kept, got)["weeks"]) == history.TREND_WEEKS and live in kept, len(mine))
    check("a week they saw stands as they saw it, and another race's are left alone", seen in kept and other in kept)
    check("not worked out again", not history.wants_fill(person, kept, got, TODAY))
    check("until a new week is missing", history.wants_fill(person, kept, got, TODAY + timedelta(days=14)))
    check("or the engine changes", history.wants_fill(person, kept, {**got, "version": got["version"] + 1}, TODAY))
    history.fill(person, got, inputs, p.runs, TODAY)
    check("twice gives the same rows", history.weeks(person) == kept)
    check("a band nobody saw holds nothing in place", history.previous([w for w in kept if w.get("back")], got["race"], TODAY) is None)

    thin, few = personas(TODAY)["official-two-weeks"], "filled-2"
    less = goal_confidence.assess(**_inputs(thin))
    history.fill(few, less, _inputs(thin), thin.runs, TODAY)
    check("two weeks of runs make no past", len(history.weeks(few)) < 2 and not history.trend(history.weeks(few), less))
    check("and that isn't read again on every open", not history.wants_fill(few, history.weeks(few), less, TODAY)
          and history.wants_fill(few, history.weeks(few), less, TODAY, retry_s=-1))


def test_filled_screen() -> None:
    """payload(): the chart is there the first time, read once, and a card never waits for it."""
    p = personas(TODAY)["marathon-sub3"]
    from confidence_personas import plan_answer
    from garmin_mcp import clock, confidence_switch

    reads: list[date] = []
    slow = {"s": 0.0}

    async def runs(since: date, _today: date) -> list:
        reads.append(since)
        if (TODAY - since).days > 150:
            await asyncio.sleep(slow["s"])
        return [r for r in p.runs if r["startTimeLocal"][:10] >= since.isoformat()]

    async def plan() -> dict:
        return plan_answer(p)

    async def nothing(*_a) -> None:
        return None

    who = {"now": "screen-1"}
    from garmin_mcp import native
    held = (goal_confidence._read_runs, goal_confidence._read_plan, server_mod._note_person, confidence_switch.on_for, native._garmin_prediction,
            goal_confidence._max_hr, history.past_builds)

    async def none_yet(*_a) -> tuple:
        return ()
    goal_confidence._read_runs, goal_confidence._read_plan = runs, plan
    server_mod._note_person, confidence_switch.on_for = lambda: who["now"], lambda _p: True
    native._garmin_prediction, goal_confidence._max_hr, history.past_builds = nothing, nothing, none_yet
    try:
        async def first() -> tuple:
            got = await goal_confidence.payload(TODAY)
            before = len(reads)
            await goal_confidence.payload(TODAY)
            return got, before, len(reads), await goal_confidence.weekly_estimates(TODAY)
        got, before, after, rows = asyncio.run(first())
        check("the first open has the whole trend", len(got["trend"]["weeks"]) == history.TREND_WEEKS and got["trend_wait"] is None, got.get("trend_wait"))
        check("with one longer read, that once", before == 2 and after == 3, reads)
        check("the rows are there for Progress too", len(rows) == history.TREND_WEEKS and rows[-1]["seconds"] == got["estimate"]["seconds"])
        check("and the locked rows have something of theirs", set(got["hooks"]) >= {"pace", "endurance"}, got["hooks"])

        who["now"], slow["s"] = "screen-2", .2

        async def card() -> tuple:
            quick = await goal_confidence.payload(TODAY, wait_s=0)
            await history._FILLING["screen-2"]
            return quick, await goal_confidence.payload(TODAY)
        quick, then = asyncio.run(card())
        check("a card doesn't wait for it", quick["trend"] is None and quick["trend_wait"].startswith("Working out your past weeks"), quick["trend_wait"])
        check("and the screen has it by then", then["trend"] and not history._FILLING)
    finally:
        (goal_confidence._read_runs, goal_confidence._read_plan, server_mod._note_person, confidence_switch.on_for, native._garmin_prediction,
         goal_confidence._max_hr, history.past_builds) = held


def test_builds() -> None:
    found = history.builds_in(old_marathon(), "marathon", TODAY)
    check("a past build is found with its finish and training", len(found) == 1 and found[0]["seconds"] == 9910
          and 50 < found[0]["avg_km"] < 80 and 28 < found[0]["longest_km"] <= 32 and found[0]["peak_km"] >= found[0]["avg_km"], found)
    check("only the known fields are kept", set(found[0]) == set(history.FIELDS))
    check("a race with too few weeks before it teaches nothing", not history.builds_in(old_marathon(weeks=5), "marathon", TODAY))
    check("this build's own race isn't a past build", not history.builds_in(old_marathon(weeks_ago=1), "marathon", TODAY))
    check("another distance finds nothing", not history.builds_in(old_marathon(), "half", TODAY))


async def _seen(person: str, km: float = MAR) -> tuple:
    first = await history.past_builds(person, km, TODAY)
    task = history._LOOKING.get(person)
    again = await history.past_builds(person, km, TODAY)
    alone = history._LOOKING.get(person) is task
    if task:
        await task
    return first, again, await history.past_builds(person, km, TODAY), alone


def test_garmin_connect() -> None:
    rows, asked = old_marathon(), []
    race_day = TODAY - timedelta(weeks=50)

    class Client:
        def get_personal_record(self) -> list:
            asked.append("records")
            stamp = int(datetime(race_day.year, race_day.month, race_day.day, 9, tzinfo=timezone.utc).timestamp() * 1000)
            return [{"typeId": 3, "activityType": "running", "value": 1100},
                    {"typeId": 6, "activityType": "running", "value": 9910, "activityId": rows[-1]["activityId"], "prStartTimeGmt": stamp}]

        def get_activities_by_date(self, a: str, b: str) -> list:
            asked.append((a, b))
            return [r for r in rows if a <= r["startTimeLocal"][:10] <= b]

    async def call(fn):
        return fn(Client())

    old = server_mod._call, server_mod._official_only
    server_mod._call, server_mod._official_only = call, lambda: None
    try:
        first, again, after, alone = asyncio.run(_seen("runner-a"))
        check("the first screen doesn't wait for it", first == () and again == () and alone)
        check("the next one has it", len(after) == 1 and after[0]["seconds"] == 9910, after)
        spans = [x for x in asked if x != "records"]
        check("only the 16 weeks before the record are read, once", asked.count("records") == 1 and len(spans) == 4
              and min(a for a, _ in spans) >= (race_day - timedelta(weeks=17)).isoformat() and max(b for _, b in spans) == race_day.isoformat(), asked)
        check("nothing is left running", not history._LOOKING)

        async def broken(_fn):
            raise RuntimeError("no")
        server_mod._call = broken
        first, _, after, _ = asyncio.run(_seen("runner-b"))
        check("a failed look leaves the typical ranges, and isn't tried again at once", after == () and
              history._read("runner-b", "builds")["marathon"]["ok"] is False and not history._LOOKING)
    finally:
        server_mod._call, server_mod._official_only = old


def test_official_csv() -> None:
    from garmin_mcp import official_data

    head = "Activity Type,Date,Favorite,Title,Distance,Calories,Time,Avg HR\n"
    lines = "".join(f"Running,{r['startTimeLocal']},false,{r['activityName']},{r['distance'] / 1000:.2f},500,"
                    f"{int(r['duration']) // 3600:02d}:{int(r['duration']) % 3600 // 60:02d}:{int(r['duration']) % 60:02d},142\n" for r in old_marathon())
    official_data.import_csv("garmin-user-1", head + lines)
    old = server_mod._official_only
    server_mod._official_only = lambda: "garmin-user-1"
    try:
        _, _, after, _ = asyncio.run(_seen("runner-c"))
        check("an official account's imported CSV is a past build", len(after) == 1 and abs(after[0]["seconds"] - 9910) <= 1, after)
    finally:
        server_mod._official_only = old


def test_forgotten() -> None:
    history.keep_week("runner-d", [{"week": "2026-10-05"}])
    store.save_confidence_note("runner-d", "builds", "{}")
    with store._connect() as conn:
        blob = conn.execute("SELECT data_enc FROM confidence_notes WHERE person = 'runner-d' AND kind = 'weeks'").fetchone()[0]
    check("it is kept encrypted", b"2026-10-05" not in bytes(blob if isinstance(blob, bytes) else str(blob).encode()))
    store.forget_native("runner-d")
    check("deleting the account forgets both", store.confidence_note("runner-d", "weeks") is None and store.confidence_note("runner-d", "builds") is None)


def test_feel() -> None:
    from garmin_mcp import confidence_feel as feel

    def refused(*args) -> bool:
        try:
            feel.save(*args)
        except feel.FeelError:
            return True
        return False

    got = goal_confidence.assess(**personas(TODAY)["marathon-sub3"].inputs())
    check("nothing to answer about before an estimate is shown", refused("runner-e", "too_slow", None, TODAY))
    history.keep_week("runner-e", history.with_week([], got, TODAY))
    asked = feel.for_screen("runner-e", got, TODAY)
    check("it's asked under an estimate", asked["said"] is None and [o["key"] for o in asked["options"]] == list(feel.ANSWERS))
    check("and not without one", feel.for_screen("runner-e", {"state": "insufficient", "estimate": None}, TODAY) is None)
    check("an answer that isn't one of them, or a long reason, is refused", refused("runner-e", "maybe", None, TODAY)
          and refused("runner-e", "too_slow", "x" * 281, TODAY) and refused("runner-e", None, None, TODAY))
    feel.save("runner-e", "too_slow", None, TODAY)
    said = feel.save("runner-e", "too_slow", "  Windy\nlong run ", TODAY)
    kept = feel._kept("runner-e")
    check("a reason joins its answer instead of making a second", said["why"] == "Windy long run" and len(kept) == 1, kept)
    check("it's kept beside the estimate it was about", kept[0]["seconds"] == got["estimate"]["seconds"] and kept[0]["v"] == got["version"])
    check("it's still there on the next look", feel.for_screen("runner-e", got, TODAY + timedelta(days=10))["said"] == "too_slow")
    check("and asked again a month on", feel.for_screen("runner-e", got, TODAY + timedelta(days=28))["said"] is None)
    check("another race is another question", feel.for_screen("runner-e", {**got, "race": {**got["race"], "date": "2027-04-01"}}, TODAY)["said"] is None)
    check("the estimate doesn't move", goal_confidence.assess(**personas(TODAY)["marathon-sub3"].inputs())["estimate"] == got["estimate"])
    text = feel.report(r for p in store.confidence_people("feel") for r in feel._kept(p))
    check("the report counts answers and gives reasons, with nobody named", "1 answer" in text and "Windy long run" in text and "runner-e" not in text
          and "Too slow" in text, text)
    store.forget_native("runner-e")
    check("deleting the account forgets it", feel._kept("runner-e") == [] and store.confidence_people("feel") == [])


def test_event() -> None:
    for name, p in personas(TODAY).items():
        got = goal_confidence.assess(**p.inputs())
        event = goal_confidence.event_of(got, "intervals" if p.provider == "intervals" else "garmin")
        if set(event) != set(goal_confidence.EVENT_WORDS) or any(v not in goal_confidence.EVENT_WORDS[k] for k, v in event.items()):
            check(f"{name}: every word is on its list", False, event)
            return
    check("the event is known words only, for every persona", True)
    check("an error is counted as one", goal_confidence.event_of({"error": "x", "state": "error"}, "garmin")["state"] == "error")
    check("a word that isn't listed is left out", "provider" not in goal_confidence.event_of({"state": "ok"}, "someone@example.com"))


if __name__ == "__main__":
    store.init_db()
    for test in [f for n, f in list(globals().items()) if n.startswith("test_")]:
        test()
    print(f"\n{len(FAILED)} failed" if FAILED else "\nall passed")
    sys.exit(1 if FAILED else 0)
