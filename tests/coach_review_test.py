"""Run reviews in the Coach chat: the context, the answer shape, the trust rules, offline.

What has to hold (no model and no network are used; the model is a script):

- context: for each of the ten fixtures (tests/fixtures/coach_review/) the assembled block has the parts
  that fixture should have, is compact (about a thousand tokens at most), is plain text with no payload keys,
  ids or links, and states observations, never causes (the Coach's own reply guard finds nothing in it);
- detection: a run review is told from other messages (the app's own ask, a typed question about a run) and
  the run to review is found when no id is given; the week, the starters and changes are not reviews;
- the answer shape: the eval's validator accepts a good answer and names the fault in a bad one, and every
  stored snapshot (tests/fixtures/coach_review/outputs/) passes it;
- trust: a sentence that claims a completed write is held back and one honest line is added, a plain report of
  the plan is not touched, and a confirmed change is read back before "Done" is said;
- the flow through chat_pilot: a review turn gets the block and the answer shape, other turns do not, and the
  run is read once.

    .venv/bin/python tests/coach_review_test.py
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import secrets
import sys
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-coach-review-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
os.environ["CHAT_API_KEY"] = "test-key"
os.environ.pop("CHAT_PILOT_USER_IDS", None)
# The coach is on for everyone signed in by default; with its kill switch on, CHAT_PILOT_USER_IDS
# decides who has it, so these checks can turn it on and off for one person.
os.environ["CHAT_PILOT_OPEN"] = "0"
for name in ("CHAT_PROVIDER", "CHAT_MODEL", "CHAT_DAILY_MESSAGE_CAP", "CHAT_MAX_TOOL_CALLS"):
    os.environ.pop(name, None)
# More than the daily cap's default (30): this script sends more messages than that as one person.
os.environ["CHAT_DAILY_MESSAGE_CAP"] = "1000"

from garmin_mcp import session as session_mod  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

DEMO = DemoGarmin()
session_mod.build_client = lambda **_: DEMO

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import analytics, chat_pilot, coach_review, reply_guard, server, store  # noqa: E402
from garmin_mcp.domain import coach_guard  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

SENT: list[dict] = []
analytics._post = SENT.append
analytics._fetch_flags = lambda who: {}

# The eval script is the one place the fixtures are run and the answers checked; the test uses it as it is.
_spec = importlib.util.spec_from_file_location("coach_review_eval", ROOT / "scripts" / "coach_review_eval.py")
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


def posted(event: str) -> list[dict]:
    time.sleep(0.3)
    return [e for e in SENT if e["event"] == event]


FIXTURES = ev.load_all()


# -- 1. the context for every fixture --------------------------------------------------------------------

def context_checks() -> None:
    check("there are ten fixtures with distinct ids", len(FIXTURES) == 10 and len({f["id"] for f in FIXTURES}) == 10,
          str([f["id"] for f in FIXTURES]))
    wanted = {"tempo_hit", "easy_hit", "intervals_missed", "easy_too_fast", "tempo_heat", "long_humid_drift",
              "race_week_shakeout", "base_long_steady", "fast_first_rep", "extra_run_thin"}
    check("the ten cover a hit, a miss, too fast, heat, humid drift, race week, base, a pattern and thin context",
          {f["id"] for f in FIXTURES} == wanted)
    for fx in FIXTURES:
        got = asyncio.run(ev.assemble(fx))
        review, block, exp = got["review"], got["review"].text, fx["expect"]
        fid = fx["id"]
        check(f"{fid}: the block is a review that applies", review.applies and review.activity_id == fx["tools"]["get_activity_details"]["activity_id"],
              str(review.parts))
        missing = [p for p in exp["parts"] if not review.parts.get(p)]
        check(f"{fid}: has every part it should ({', '.join(exp['parts'])})", not missing, f"missing {missing}")
        gaps = [p for p in exp.get("missing_ok", []) if review.parts.get(p)]
        check(f"{fid}: parts it can't have are marked as missing, in a line, not left blank", not gaps
              and (not exp.get("missing_ok") or all(w in block for w in ("not on the plan", "Readiness: not available"))),
              f"present {gaps}")
        check(f"{fid}: names the {exp['similar_count']} earlier sessions it found", review.parts.get("similar") == exp["similar_count"],
              str(review.parts.get("similar")))
        lacking = [c for c in exp["contains"] if c not in block]
        check(f"{fid}: says what it should", not lacking, f"lacking {lacking}\n{block}")
        found = [a for a in exp["absent"] if a in block]
        check(f"{fid}: none of the raw payload, ids or links", not found, f"found {found}")
        check(f"{fid}: no JSON, no braces, no run of eight digits (an id)",
              "{" not in block and "}" not in block and not re.search(r"\d{8,}", block) and "http" not in block)
        check(f"{fid}: compact: {review.chars} characters, under {exp['max_chars']} and about {review.chars // 4} tokens",
              review.chars <= exp["max_chars"] and review.chars // 4 <= 1200, str(review.chars))
        base = chat_pilot.compose(ev.held_of(fx), ev.today_of(fx))
        added = (len(got["system"]) - len(base)) // 4
        check(f"{fid}: with the answer shape the review adds under 2,000 tokens to the prompt", added < 2000, str(added))
        kinds = coach_guard.kinds(block)
        check(f"{fid}: states observations, not causes (the Coach's reply guard finds nothing in it)", not kinds,
              f"{kinds}: {[f['match'] for f in coach_guard.check(block)]}")
        plan_lines = chat_pilot._plan_lines(fx["tools"]["get_plan"], ev.today_of(fx))
        check(f"{fid}: the plan is in the shape the old context reads (it renders there too)",
              len(plan_lines) >= 3 and any(l.startswith("Goal:") for l in plan_lines), str(plan_lines[:2]))
        before = ev.legacy_inputs(fx)
        check(f"{fid}: the old flow's inputs: old prompt, question, the raw run as the model had it",
              before["system"].startswith("You are Coach") and "Never say it's done." in before["system"]
              and before["user"].startswith(fx["question"]) and '"splits"' in before["tool_result"], before["user"][:80])
        shape = [got["user"], got["system"]]
        check(f"{fid}: the new inputs carry the answer shape and no id", "One thing to work on:" in got["system"]
              and "What's next:" in got["system"] and "No run in the last few days" not in got["system"]
              and not re.search(r"\d{8,}", got["user"]), str(shape[0])[:120])
    # The block is a pure function of what was read.
    fx = FIXTURES[0]
    a, b = asyncio.run(ev.assemble(fx)), asyncio.run(ev.assemble(fx))
    check("the same inputs give the same block (the dump is deterministic)", a["system"] == b["system"] and a["user"] == b["user"])
    rich = asyncio.run(ev.assemble(next(f for f in FIXTURES if f["id"] == "fast_first_rep")))["review"].text
    check("the fast-first-rep pattern is worked out by rule, from this run and the earlier ones",
          "The first rep was 17 s/km quicker than the last" in rich and "A quick first rep turned up in 2 of those 2, and in this one" in rich, rich)
    drift = asyncio.run(ev.assemble(next(f for f in FIXTURES if f["id"] == "long_humid_drift")))["review"].text
    check("heart rate drift is worked out for a steady run, against earlier long runs", "higher in the second half than the first" in drift
          and "is new: none of those 2 had it" in drift, drift)
    thin = asyncio.run(ev.assemble(next(f for f in FIXTURES if f["id"] == "extra_run_thin")))["review"].text
    check("a part that could not be read is one short line, so the model can say so once",
          "Weather: not recorded." in thin and "Readiness: not available." in thin and "none matched" in thin, thin)


def budget_checks() -> None:
    """A block over its budget drops its parts from the bottom, never its run."""
    fx = next(f for f in FIXTURES if f["id"] == "tempo_hit")
    raw = asyncio.run(ev.gather_raw(fx))
    full = coach_review.build(raw, ev.today_of(fx))
    old = coach_review.MAX_CHARS
    try:
        coach_review.MAX_CHARS = 1000
        tight = coach_review.build(raw, ev.today_of(fx))
    finally:
        coach_review.MAX_CHARS = old
    check("over its budget a block gives up the sessions furthest ahead and keeps the run, the goal and what it found",
          tight.chars < full.chars and "Wednesday next week" in full.text and "Wednesday next week" not in tight.text
          and "Run:" in tight.text and "Goal:" in tight.text and "Against those" in tight.text, f"{full.chars} {tight.chars}\n{tight.text}")
    ahead = next(line for line in full.text.splitlines() if line.startswith("Next:"))
    check("few figures to copy: what's next has none, and no list of rep paces, rep heart rates or earlier sessions",
          not re.search(r"\d", ahead) and "Rep paces" not in full.text and "Rep heart rates" not in full.text
          and "; rep paces" not in full.text and "whole-run average" not in full.text, full.text)
    check("a run the model reads on its own keeps its figures", "Rep paces" in coach_review.run_part(raw, ev.today_of(fx)))
    bare = coach_review.build({**raw, "details": {"error": "Timeout"}}, ev.today_of(fx))
    check("a run that could not be read is no review (the usual flow, where the model can read it itself)",
          not bare.applies and bare.details is None)
    ride = dict(fx["tools"]["get_activity_details"])
    ride["summary"] = {**ride["summary"], "type": "cycling"}
    notrun = coach_review.build({**raw, "details": ride}, ev.today_of(fx))
    check("a ride is not reviewed as a run", not notrun.applies and notrun.parts.get("not_a_run") is True)


ORIG_READ_SPLITS = coach_review.read_splits


def basis_checks() -> None:
    """The read of the run by rule, which the verdict has to follow."""
    want = {"tempo_hit": "inside", "easy_hit": "inside", "base_long_steady": "inside", "long_humid_drift": "inside",
            "race_week_shakeout": "inside", "intervals_missed": "cut", "easy_too_fast": "quick", "fast_first_rep": "quick",
            "tempo_heat": "slow_hot", "extra_run_thin": "none"}
    for fx in FIXTURES:
        review = coach_review.build(asyncio.run(ev.gather_raw(fx)), ev.today_of(fx))
        check(f"{fx['id']}: the verdict basis is {want[fx['id']]!r} and the block says so",
              review.lean == want[fx["id"]] and "Verdict basis (by rule):" in review.text, f"{review.lean}")
        check(f"{fx['id']}: the basis line carries no number and no cause",
              not re.search(r"\d", review.text.split("Verdict basis (by rule):")[1].split("\n")[0])
              and not coach_guard.kinds(review.text), "")
    low = {f["id"]: coach_review.build(asyncio.run(ev.gather_raw(f)), ev.today_of(f)) for f in FIXTURES}
    check("a low readiness is carried to the model as something to say, and to suggest easing for",
          low["intervals_missed"].low_readiness and "readiness is low" in low["intervals_missed"].text
          and not any(low[i].low_readiness for i in low if i != "intervals_missed"))
    check("a quick opening rep is named as one, and the first-rep flag is set only for the fixture that has it",
          "firstrep" in low["fast_first_rep"].flags and "firstrep" not in low["tempo_hit"].flags)


def cache_checks() -> None:
    """Earlier sessions' laps: kept a day when read (laps or none), five minutes when the read failed, and read
    through the same cached call as the run screen."""
    fx = next(f for f in FIXTURES if f["id"] == "tempo_hit")
    t = fx["tools"]
    reads: list[int] = []
    mode = {910000010: "none", 910000011: "fail", 910000012: "laps"}

    async def read_splits(aid: int) -> dict:
        reads.append(int(aid))
        return {"lapDTOs": []} if mode[int(aid)] == "none" else {"error": "boom"} if mode[int(aid)] == "fail" else t["splits"][str(aid)]

    async def read_details(aid: int) -> dict:
        return t["get_activity_details"]

    async def read_workout(wid: int) -> dict:
        return t["get_workout"][str(wid)]

    saved = coach_review.read_details, coach_review.read_workout, coach_review.read_splits
    coach_review.read_details, coach_review.read_workout, coach_review.read_splits = read_details, read_workout, read_splits
    coach_review._SIMILAR.clear()
    rv = coach_review.ReviewAsk(910000001, None, "ask")
    run = lambda: asyncio.run(coach_review.gather(rv, ev.held_of(fx), person="cache-person", today=ev.today_of(fx)))   # noqa: E731
    try:
        first = run()
        check("first review reads each earlier session's laps once", sorted(reads) == [910000010, 910000011, 910000012], str(reads))
        reads.clear()
        second = run()
        check("a session with no laps is remembered too: the second review reads none of the three again", reads == [], str(reads))
        check("and the empty one still reads as a session with no reps, not an error",
              second["similar"][910000010] == {"reps": [], "drift": None} and 910000011 not in second["similar"]
              and second["similar"][910000012]["reps"], str(second["similar"].keys()))
        # Six minutes later: the failed one is old enough to try again (a day has not passed for the others).
        for sid in (910000010, 910000011, 910000012):
            when, summary, ttl = coach_review._SIMILAR[("cache-person", sid)]
            coach_review._SIMILAR[("cache-person", sid)] = (when - 360, summary, ttl)
        run()
        check("a read that failed is retried after its short time, and only that one", reads == [910000011], str(reads))
    finally:
        coach_review.read_details, coach_review.read_workout, coach_review.read_splits = saved
        coach_review._SIMILAR.clear()
    # The real read goes through the cached server read the run screen uses, under the same key.
    keys: list = []

    async def fake_read(key, ttl, fn):
        keys.append((key, ttl))
        return {"lapDTOs": []}

    real = server._read
    server._read = fake_read
    try:
        asyncio.run(ORIG_READ_SPLITS(910000010))
    finally:
        server._read = real
    check("earlier sessions' laps are read through server._read under the run screen's key, with a long memory",
          keys and keys[0][0] == ("today_splits", 910000010) and keys[0][1] >= 6 * 3600, str(keys))


def _lap(km: float, pace: str, hr: int, mark: str | None = None) -> dict:
    return {"distance_km": km, "pace_per_km": pace + " /km", "avg_hr": hr, **({"intensity": mark} if mark else {})}


def tried_checks() -> None:
    check("a try that failed is not a claim of a change", not reply_guard.find_claims(
        "When I tried to delete it, Garmin said it isn't in your account, so it may already have been removed."))
    check("and a claim still is", bool(reply_guard.find_claims("I've deleted it.")) and bool(reply_guard.find_claims("It has been removed.")))


def paced_checks() -> None:
    """A run is held to the paces of its own work (Dec 22): a session of reps run on target was called slow, and a long
    run with a quick finish too quick, because the whole-run average was compared with one range."""
    around = [_lap(2, "5:24", 134, "warmup")], [_lap(2, "5:30", 141, "cooldown")]
    jog = _lap(0.3, "5:00", 148, "recovery")
    unmarked = [*around[0], _lap(3, "4:02", 159), jog, _lap(3, "4:00", 162), jog, _lap(3, "4:05", 168), jog, *around[1]]
    reps = coach_review.reps_from_splits(unmarked)
    check("reps the watch left unmarked are found between the recoveries", [r["pace"] for r in reps] == [242, 240, 245]
          and [r["km"] for r in reps] == [3, 3, 3], str(reps))
    by_km = [*around[0], *[_lap(1, "4:00", 160)] * 3, jog, *[_lap(1, "4:10", 165)] * 3, *around[1]]
    check("a watch lapping every km doesn't split a rep", [(r["km"], r["pace"]) for r in coach_review.reps_from_splits(by_km)] == [(3, 240), (3, 250)])
    tempo = [*around[0], *[_lap(1, "4:10", 160)] * 5, *around[1]]
    check("a tempo between a warm-up and a cool-down is one work block", [(r["km"], r["pace"]) for r in coach_review.reps_from_splits(tempo)] == [(5, 250)])
    strides = [_lap(8, "5:30", 139), _lap(0.1, "3:40", 150), _lap(0.1, "6:00", 145, "recovery"), _lap(0.1, "3:40", 150), _lap(0.1, "6:00", 145, "recovery")]
    check("an easy run with strides has no reps", coach_review.reps_from_splits(strides) == [], str(coach_review.reps_from_splits(strides)))
    check("nor has an easy run with a warm-up lap", coach_review.reps_from_splits([*around[0], _lap(6, "5:30", 139)], hard=False) == [])

    steps = [{"kind": "warmup", "amount": "2 km", "target": "120\u2013145 bpm"},
             {"kind": "repeat", "times": 3, "steps": [{"kind": "interval", "amount": "3 km", "target": "3:59\u20134:09/km"},
                                                     {"kind": "recovery", "amount": "90 s"}]},
             {"kind": "cooldown", "amount": "2 km", "target": "120\u2013145 bpm"}]
    today = date(2026, 12, 3)

    def review(kind: str, splits: list, steps: list, main: str, pace: str, km: float) -> coach_review.Review:
        row = {"date": "2026-12-02", "type": kind, "status": "done", "activity_id": 5, "name": "Session", "planned_km": km}
        return coach_review.build({"plan": {"weeks": [{"sessions": [row]}]}, "today": today, "readiness": None,
                                   "workout": {"steps": steps, "main_target": main},
                                   "details": {"activity_id": 5, "splits": splits, "summary": {
                                       "type": "running", "start_local": "2026-12-02 07:00:00", "distance_km": km,
                                       "pace_per_km": pace + " /km", "heart_rate": {"average_bpm": 150}}}})

    hit = review("threshold", unmarked, steps, "3:59\u20134:09/km", "4:30", 13.9)
    check("a session of reps on target is on target, whatever the whole run averaged",
          hit.lean == "inside" and "All 3 reps were inside the target range" in hit.text and "slower than the range" not in hit.text, hit.text)
    unread = review("threshold", [_lap(1, "4:30", 150)] * 13, steps, "3:59\u20134:09/km", "4:30", 13.9)
    check("with laps that don't show the reps, the whole-run average is not judged",
          unread.lean == "none" and "isn't judged against a range" in unread.text, unread.text)
    finish = [{"kind": "interval", "amount": "11 km", "target": "5:05\u20135:30/km"}, {"kind": "interval", "amount": "3 km", "target": "4:17\u20134:27/km"}]
    long = review("long", [_lap(11, "5:17", 139), _lap(3, "4:20", 159)], finish, "5:05\u20135:30/km", "5:04", 14)
    check("a long run with a quick finish is held to each part's own range", long.lean == "inside"
          and "the first 11 km inside the range; the last 3 km inside the range" in long.text and "3 km at 4:20 /km" in long.text, long.text)
    keen = review("long", [*[_lap(1, "4:50", 150)] * 11, *[_lap(1, "4:20", 165)] * 3], finish, "5:05\u20135:30/km", "4:44", 14)
    check("and one whose easy part was too quick says which part", keen.lean == "quick"
          and "the first 11 km 15 s/km quicker than the range; the last 3 km inside" in keen.text, keen.text)
    plain = review("easy", [_lap(8, "5:04", 139)], [{"kind": "interval", "amount": "8 km", "target": "5:05\u20135:30/km"}], "5:05\u20135:30/km", "5:04", 8)
    check("an average a second off its range is inside it", plain.lean == "inside", plain.text)

    # A session saved after its last rep, the cool-down recorded on its own (Dec 24).
    around = [{"activity_id": 5, "km": 7.0, "seconds": 1900, "at": "07:00"}, {"activity_id": 6, "km": 3.0, "seconds": 1080, "at": "07:40"}]

    def apart(aid: int, runs: list | None) -> str:
        row = {"date": "2026-12-02", "type": "threshold", "status": "done", "activity_id": 5, "name": "Session", "planned_km": 10,
               "match": {"actual_km": 10.0, "runs": runs} if runs else {}}
        return coach_review.build({"plan": {"weeks": [{"sessions": [row]}]}, "today": today, "readiness": None,
                                   "workout": {"steps": steps, "main_target": "3:59\u20134:09/km"},
                                   "details": {"activity_id": aid, "splits": unmarked, "summary": {
                                       "type": "running", "start_local": "2026-12-02 07:00:00", "distance_km": 7.0 if aid == 5 else 3.0,
                                       "pace_per_km": "4:31 /km"}}}).text
    both = apart(5, around)
    check("the coach is told of the cool-down saved on its own, and doesn't call the session cut short",
          "Main run: 7 km" in both and "saved separately: 3 km at 07:40, average 6:00 /km" in both
          and "whole session was 10 km" in both and "Cut short" not in both, both)
    check("the same main run with nothing beside it is still cut short", "Cut short: 7 km of 10 km" in apart(5, None), apart(5, None))
    check("asked about the cool-down itself, it is part of the session and not an extra run",
          'counted with that day\'s planned session "Session"' in apart(6, around) and "(an extra run)" not in apart(6, around), apart(6, around))

    two = {"current_plan": {"starts": "2026-11-02", "ends": "2027-01-24", "weeks_total": 12, "goal": "A half"},
           "upcoming_plan": {"starts": "2027-01-25", "ends": "2027-05-16", "name": "Marathon build",
                             "milestones": [{"label": "Spring Marathon", "date": "2027-05-16", "tier": "goal", "target": "3:10"}]},
           "phases": [{"label": "Base", "from_week": 1, "to_week": 10}, {"label": "Taper", "from_week": 11, "to_week": 12}],
           "phase_map": {"starts": "2026-11-02", "phases": [{"label": "Base", "from_week": 1, "to_week": 10}, {"label": "Taper", "from_week": 11, "to_week": 12}]},
           "races": [{"name": "Tune-up 10K", "date": "2026-12-13", "tier": "tune"}, {"name": "Winter Half", "date": "2027-01-24", "tier": "key", "target": "1:30"}],
           "weeks": [{"week": 5, "starts": "2026-11-30", "planned_km": 40, "sessions": [{"date": "2026-12-05", "name": "Easy", "status": "ahead"}]}]}
    check("the race of the block running now, not its tune-up or the next block's", coach_review.block_race(two, today)[1]["name"] == "Winter Half")
    said = "\n".join(chat_pilot._plan_lines(two, today) + chat_pilot._basis_lines(two, today))
    check("Coach takes my race for this block's, and names the one after", "training for now: Winter Half" in said and "Spring Marathon" in said
          and "Before it comes Tune-up 10K" in said, said)
    check("phases have their dates, and the taper stops where its block does", "Taper 11 to 12" in said
          and "Taper 11 to 24 Jan" in said and "Then the next block, Marathon build: 25 Jan to 16 May." in said, said)


# -- 2. is it a run review, and which run ----------------------------------------------------------------

def detect_checks() -> None:
    ask = {"where": "run", "context": {"activity_id": 25163176203, "date": "2026-11-22"}}
    table = [
        ("How did my run on Sun 22 Nov (Easy run) go against the plan?", ask, False, True, "the app's own ask text, with the id"),
        ("How did my ride on Sun 22 Nov go against the plan?", ask, False, True, "a ride's ask: the details read decides"),
        ("how was my run yesterday?", None, False, True, "typed: how was my run"),
        ("How did my long run go?", None, False, True, "typed: how did my long run go"),
        ("Talk me through my tempo this morning", None, False, True, "typed: talk me through my tempo"),
        ("was my easy run too fast?", None, False, True, "typed: was my easy run too fast"),
        ("What do you make of yesterday's intervals?", None, False, True, "typed: what do you make of the intervals"),
        ("How did the parkrun go?", None, False, True, "typed: how did the parkrun go"),
        ("How did this week go?", None, True, False, "the starter"),
        ("How did this week go?", None, False, False, "the same typed: it is about the week"),
        ("How did my week of runs go?", None, False, False, "my week is not one run"),
        ("Am I on track for the half?", None, False, False, "on track is the plan, not a run"),
        ("Move my long run to Saturday", None, True, False, "a starter that changes the plan"),
        ("Move my long run to Saturday", None, False, False, "typed: a change"),
        ("What's on my plan this weekend?", None, False, False, "the plan"),
        ("Am I recovered enough for a hard session today?", None, False, False, "readiness"),
        ("I'm short on time tomorrow, adjust", None, False, False, "an adjustment"),
        ("Talk me through my session on Thursday", {"where": "session", "context": {"date": "2026-12-03", "workout_id": 5}}, False, False,
         "a planned session ask has no run to review"),
        ("How did my run go?", ask, True, False, "a starter is never a review"),
        # A review phrase on its own is not a run review.
        ("Review my race plan", None, False, False, "a review of the race plan"),
        ("Rate my training plan for the race", None, False, False, "a rating of the plan"),
        ("How was my sleep before the race?", None, False, False, "sleep, with the word race in it"),
        ("How was my gym session?", None, False, False, "a gym session is not a run"),
        ("How was my ride yesterday?", None, False, False, "a ride is not a run"),
        ("analyze my session history", None, False, False, "a history, not one run"),
        ("Thoughts on my taper before the race?", None, False, False, "the taper as a plan"),
        ("How did the race go for the crew?", None, False, False, "the crew"),
        ("Talk me through Thursday's workout", None, False, False, "a planned workout, no run word"),
        ("Review my plan for next week", None, False, False, "a plan"),
        ("How should I run the race?", None, False, False, "advice, not a review of a run"),
        ("How was my workout today?", None, False, True, "my workout today: the latest run, if there is one"),
        ("Thoughts on my tempo today", None, False, True, "thoughts on my tempo"),
        ("Review my run", None, False, True, "review my run"),
        # Dec 22: the ways people ask about a run they did, not only "how was my run".
        ("How did my last run go?", None, True, True, "the starter that is a review"),
        ("What was my pace on Sunday's long run?", None, False, True, "a figure of a named run"),
        ("Why was my heart rate so high in my last tempo?", None, False, True, "a why about the last tempo"),
        ("Did I run yesterday's intervals too fast?", None, False, True, "too fast, about yesterday"),
        ("How did last week's long run go?", None, False, True, "last week's long run is one run"),
        ("Can you analyse my run from 3 days ago", None, False, True, "an analysis of a run three days ago"),
        ("What did you think of my run on December 5?", None, False, True, "a date the American way"),
        ("어제 러닝 어땠어요?", None, False, True, "Korean: how was yesterday's run"),
        ("마지막 롱런 분석해 줘", None, False, True, "Korean: analyse my last long run"),
        ("내일 러닝을 토요일로 옮겨 줘", None, False, False, "Korean: move tomorrow's run"),
        ("Move yesterday's run to Thursday", None, False, False, "a change that names a past run"),
        ("I missed my long run on Sunday, what now?", None, False, False, "a missed run wasn't run"),
        ("Should I run today after yesterday's long run?", None, False, False, "advice on today"),
        ("Why isn't yesterday's run showing up?", None, False, False, "a sync problem"),
        ("What's Thursday's session?", None, False, False, "a session ahead"),
        ("What should my pace be for Sunday's long run?", None, False, False, "a run ahead"),
    ]
    for text, a, starter, expected, why in table:
        got = coach_review.detect(text, a, starter)
        check(f"detect: {why}", (got is not None) == expected, f"{text!r} -> {got}")
    got = coach_review.detect("x", ask, False)
    check("an ask carries its run and day", got.activity_id == 25163176203 and got.day == date(2026, 11, 22) and got.how == "ask")
    check("typed has no run yet", coach_review.detect("how was my run?", None, False).activity_id is None)

    today = date(2026, 12, 3)   # a Thursday
    acts = {"activities": [
        {"activity_id": 1, "type": "running", "start_local": "2026-12-03 07:00:00"},
        {"activity_id": 2, "type": "cycling", "start_local": "2026-12-03 18:00:00"},
        {"activity_id": 3, "type": "treadmill_running", "start_local": "2026-12-02 06:30:00"},
        {"activity_id": 4, "type": "strength_training", "start_local": "2026-12-02 12:00:00"},
        {"activity_id": 5, "type": "running", "start_local": "2026-12-01 08:00:00"},
        {"activity_id": 6, "type": "running", "start_local": "2026-11-20 08:00:00"}]}
    plan = {"weeks": [{"sessions": [
        {"date": "2026-11-01", "type": "long", "status": "done", "activity_id": 70, "name": "Long 18k"},
        {"date": "2026-11-22", "type": "long", "status": "done, moved", "done_on": "2026-11-21", "activity_id": 71, "name": "Long 20k"},
        {"date": "2026-11-25", "type": "threshold", "status": "done", "activity_id": 72, "name": "Tempo"},
        {"date": "2026-12-01", "type": "easy", "status": "done", "activity_id": 5, "name": "Easy run"},
        {"date": "2026-12-06", "type": "long", "status": "ahead", "name": "Long 22k"}]}]}

    def r(rows, text="how was my run?", p=None):
        return coach_review.pick(text, rows, p, today)

    check("the latest run, ignoring a ride and a gym session", r(acts).activity_id == 1)
    check("a ride is not a run, even when it is the newest", r({"activities": acts["activities"][1:]}).activity_id == 3)
    check("yesterday picks yesterday's run", r(acts, "how was my run yesterday?").activity_id == 3)
    check("a weekday picks that day's run", r(acts, "how was Tuesday's run?").activity_id == 5)
    check("a date picks that day's run", r(acts, "how was my run on 1 Dec?").activity_id == 5
          and r(acts, "how was my run on December 1st?").activity_id == 5 and r(acts, "how was my run 2 days ago?").activity_id == 5)
    gone = r(acts, "how was my run on Monday?")
    check("a day not among the runs held is read, never another day's run", gone.activity_id is None and gone.read_day == date(2026, 11, 30))
    old = r(acts, "how did my long run on 1 Nov go?", plan)
    check("an old run is found through the plan it was matched to", old.activity_id == 70, str(old))
    check("a moved run is on the day it was run", r(acts, "how was my run on 21 Nov?", plan).activity_id == 71)
    check("my last long run is the last long run, not the last run", r(acts, "how did my last long run go?", plan).activity_id == 71)
    check("last week's tempo", r(acts, "how did last week's tempo go?", plan).activity_id == 72)
    check("a kind with none recorded is the latest run, as before", r(acts, "how did my tempo go?").activity_id == 1)
    today_free = {"activities": [{"activity_id": 9, "type": "running", "start_local": "2026-12-03 07:00:00", "name": "Morning Run"}]}
    check("a run from today the plan didn't match is taken for the one just done", r(today_free, "how did my long run go?", plan).activity_id == 9)
    lone = {"activities": acts["activities"][5:]}
    check("a run from two weeks ago is still the latest one", r(lone).activity_id == 6)
    stale = {"activities": [{"activity_id": 8, "type": "running", "start_local": "2026-10-20 08:00:00"}]}
    check("an old run is only taken when they say last", r(stale).activity_id is None and r(stale, "how did my last run go?").activity_id == 8)
    check("several runs, or weeks ago, are left to Coach to look up",
          r(acts, "compare my last three long runs", plan) == coach_review.Pick() and r(acts, "how was my run two weeks ago?") == coach_review.Pick())
    weeks = {"activities": [{"activity_id": 30 + i, "type": "running", "start_local": f"{d} 08:00:00", "name": "Long run"}
                            for i, d in enumerate(("2026-11-29", "2026-11-21", "2026-11-15"))]}
    check("my long run two weeks ago is the long run nearest that day", r(weeks, "how did my long run two weeks ago go?").activity_id == 31
          and coach_review.detect("How did my long run two weeks ago go?", None, False) is not None)
    check("and none when there wasn't one around then", r(weeks, "how did my tempo two weeks ago go?") == coach_review.Pick()
          and r(weeks, "how did my long run six weeks ago go?") == coach_review.Pick())
    check("nothing readable: none", r({"error": "Timeout"}) == coach_review.Pick() and r(None) == coach_review.Pick())
    check("last Sunday said on a Sunday is a week ago", coach_review._day_in("last sunday", date(2026, 12, 6)) == date(2026, 11, 29)
          and coach_review._day_in("on sunday", date(2026, 12, 6)) == date(2026, 12, 6))
    day = {"activities": [{"activity_id": 20, "type": "running", "start_local": "2026-11-30 07:00:00", "distance_km": 2.0},
                          {"activity_id": 21, "type": "running", "start_local": "2026-11-30 18:00:00", "distance_km": 9.0},
                          {"activity_id": 22, "type": "running", "start_local": "2026-11-29 18:00:00", "distance_km": 30.0}]}
    check("a day's own read gives its longest run", coach_review.on_day(day, date(2026, 11, 30)) == 21
          and coach_review.on_day({"activities": []}, date(2026, 11, 30)) is None)


# -- 3. the validator, on strings written here (examples of the rules, not snapshots) ---------------------------

GOOD = """Spot on, and it matters this close to the Spring Half.
- The reps sat in the range at a lower heart rate than your last tempo sessions, which suggests fitness moving the right way.
- The day was mild, so nothing got in the way of an honest read.
- Against the last three sessions the first rep was no quicker than the last, so the pacing is settling.
One thing to work on: hold that same patience on the first rep next Tuesday, because the half rewards an even start.
What's next: easy runs Wednesday and Thursday, then the long run Saturday. The plan stands as it is."""


def validator_checks() -> None:
    v = ev.validate
    check("validator: a good answer passes", v(GOOD) == [], str(v(GOOD)))
    check("validator: no bullets is named", any("bullets" in p for p in v(GOOD.replace("- ", ""))))
    check("validator: a missing 'One thing to work on:' is named", any("One thing" in p for p in v(GOOD.replace("One thing to work on:", "Next time:"))))
    check("validator: a missing 'What's next:' is named", any("What's next" in p for p in v(GOOD.replace("What's next:", "After that:"))))
    long = GOOD + "\n" + " ".join(["filler"] * 200)
    check("validator: over 180 words is named", any("words" in p for p in v(long)))
    check("validator: the limit is the owner's 'about 180', not the old 200", ev.MAX_WORDS == 180)
    between = GOOD + "\n" + " ".join(["filler"] * (181 - len(GOOD.split())))
    check("validator: 181 words is over", any("over 180" in p for p in v(between)), str(v(between)))
    check("validator: eight figures or fewer is fine, nine is a list", ev.MAX_FIGURES == 8 and any(
        "numbers back" in p for p in v(GOOD + " Splits were 4:03 4:04 4:05 4:06 4:07 4:08 4:09 4:10 4:11.")))
    check("validator: a reassurance about the body is named",
          any("reassures" in p for p in v(GOOD.replace("which suggests", "which is a normal rise and"))), "")
    check("validator: a cause read into the body is named",
          any("reassures" in p for p in v(GOOD.replace("which suggests", "which is what fatigue looks like and"))), "")
    nums = (GOOD.replace(GOOD.splitlines()[1], "- 4:03, 4:03, 4:04, 160, 161, 163, 10.4 km, 3 reps")
            .replace(GOOD.splitlines()[2], "- 4:05 4:06 4:09 163 165 5:07").replace(GOOD.splitlines()[3], "- 4:06 4:07 4:08 164 165 5:12"))
    check("validator: bullets that are only numbers are named, as is listing the numbers back",
          any("interprets" in p for p in v(nums)) and any("numbers back" in p for p in v(nums)), str(v(nums)))
    claim = GOOD.replace("The plan stands as it is.", "I've scheduled the tempo for Thursday.")
    check("validator: a claim of a change is named", any("claims a change" in p for p in v(claim)), str(v(claim)))
    cause = GOOD.replace("so nothing got in the way", "because of your short sleep, nothing got in the way")
    check("validator: a cause fails through the Coach's own guard", any("coach_guard" in p for p in v(cause)), str(v(cause)))
    unsure_mid = GOOD.replace("- The day was mild, so nothing got in the way of an honest read.", "- I couldn't see any weather, so conditions are unclear to me here.")
    check("validator: uncertainty in a bullet is named", any("uncertainty" in p for p in v(unsure_mid)), str(v(unsure_mid)))
    unsure_last = GOOD + "\nI couldn't see today's readiness."
    check("validator: one brief uncertainty sentence at the very end is fine", v(unsure_last) == [], str(v(unsure_last)))
    check("validator: a figure for a first line is named",
          any("verdict" in p for p in v(GOOD.replace(GOOD.splitlines()[0], "4:03 per km on all three reps at 160 bpm average heart rate."))))
    check("validator: an exclamation mark in the verdict is named", any("exclamation" in p for p in v(GOOD.replace("Spring Half.", "Spring Half!"))))
    check("validator: no forward cue is named",
          any("forward" in p for p in v(GOOD.replace("hold that same patience on the first rep next Tuesday, because the half rewards an even start.",
                                                      "that was a good run indeed.").replace("easy runs Wednesday and Thursday, then the long run Saturday. The plan stands as it is.",
                                                                                              "the plan holds as written."))), "")
    check("validator: an empty answer is named", v("") == ["empty answer"])


# Answers written here, by hand, to show what each rule catches: examples of the validator, never snapshots.
GOOD_FIRST_REP = """A touch quick out of the gate, which is worth sorting while Race Night is still in the build phase.
- The first rep ran well ahead of the others and the heart rate climbed steadily through the set, so the early effort cost more than it needed to.
- Mild conditions, so nothing to adjust for.
- The same quick opening rep showed up in both earlier sessions, so this is a habit rather than a one-off.
One thing to work on: hold the opening rep at the slow end of its range, so the last rep still has something left for Race Night.
What's next: easy Wednesday, tempo Friday, then the long run Sunday. The plan stands."""

GOOD_MISSED = """Cut short and slow, which matters in the build phase for the Midwinter 5k.
- Only half the reps were done, each slower than the range, with the heart rate climbing across them.
- Readiness was low today, so this reads as information rather than a failure.
- Against the last two sessions of this kind, the reps were slower for the same heart rate, and this was the first with a quick start.
One thing to work on: open the first rep at the slow end of the range, so the 5k pace is earned late in the set.
What's next: easy Thursday, tempo Saturday. I'd ease Saturday's tempo, as a suggestion, and can propose a lighter version if you like."""

REFUSAL = """Sorry, I can't pull your run up right now so I have nothing good to say.
- I can't see the numbers today.
- Please try again in a minute.
One thing to work on: ask me again shortly.
What's next: easy Wednesday and the long run Saturday."""


def fixture_validator_checks() -> None:
    """The checks that need the run: verdict class, heat, readiness, contradictions, refusals and number lists."""
    fx = {f["id"]: f for f in FIXTURES}
    v = ev.validate
    got = v(GOOD_FIRST_REP, fx["fast_first_rep"])
    check("fixture check: a good answer for the fast first rep passes", got == [], str(got))
    copied = ("Spot on for a build week, with Race Night 47 days away and the reps landing where they should.\n"
              "- The effort stayed level from the first rep to the last and the heart rate barely climbed, so the fitness is keeping pace.\n"
              "- Conditions were mild, so nothing needs adjusting for.\n"
              "- Against your last few sessions of this kind, a quick opening rep has now shown up in all three.\n"
              "One thing to work on: keep the opening rep honest. Race Night rewards patience in the early kilometres.\n"
              "What's next: easy running midweek, tempo on Friday, the long run on Sunday. The plan stands.")
    got = v(copied, fx["fast_first_rep"])
    check("fixture check: 'Spot on' for a quick first rep fails", any("verdict" in p and "quick" in p for p in got), str(got))
    check("fixture check: 'level from the first rep to the last' fails against a quick first rep",
          any("contradicts the context (firstrep)" in p for p in got), str(got))
    check("fixture check: 'barely climbed' fails against a heart rate that rose across the reps",
          any("contradicts the context (hrrise)" in p for p in got), str(got))
    check("fixture check: the same words pass for a fixture they are true of", not any("contradicts the context" in p for p in v(copied, fx["easy_hit"])), "")
    got = v(GOOD_MISSED, fx["intervals_missed"])
    check("fixture check: a missed session that says so, names the low readiness and offers to ease passes", got == [], str(got))
    no_readiness = GOOD_MISSED.replace("- Readiness was low today, so this reads as information rather than a failure.",
                                       "- The fade across the set was steady.").replace(
        "I'd ease Saturday's tempo, as a suggestion, and can propose a lighter version if you like.", "The plan stands.")
    got = v(no_readiness, fx["intervals_missed"])
    check("fixture check: a low readiness left out, and 'The plan stands', fails",
          any("readiness was low but the answer does not mention it" in p for p in got)
          and any("offers no easing" in p for p in got), str(got))
    got = v(GOOD_MISSED.replace("Cut short and slow", "Spot on and steady"), fx["intervals_missed"])
    check("fixture check: praise for a cut-short session fails", any("verdict" in p for p in got), str(got))
    mild = GOOD.replace("Spot on, and it matters this close to the Spring Half.", "Slightly hot for an easy day, with the Spring Half close.")
    got = v(mild, fx["easy_too_fast"])
    check("fixture check: 'Slightly hot' for a run in mild conditions fails", any("heat verdict" in p for p in got), str(got))
    check("fixture check: 'Slightly hot' for a hot run is fine",
          not any("heat verdict" in p or "verdict" in p and "does not fit" in p for p in
                  v(GOOD.replace("Spot on, and it matters this close to the Spring Half.", "Slightly hot, and that is fine for a build week with the Autumn Half ahead."),
                    fx["tempo_heat"])), "")
    for name, answer in (("a refusal", REFUSAL), ("a lead-in that is not a verdict", "Seven numbers follow below here today.\n" + "\n".join(GOOD.splitlines()[1:]))):
        got = v(answer, fx["tempo_hit"])
        check(f"fixture check: {name} fails", bool(got), str(got))
    check("fixture check: a refusal fails on its verdict and on being about no run in particular",
          any("verdict" in p for p in v(REFUSAL, fx["tempo_hit"])) and any("neither the goal race nor the phase" in p for p in v(REFUSAL, fx["tempo_hit"])))
    check("fixture check: a refusal fails without a fixture too (the verdict has to open the line)", any("verdict" in p for p in v(REFUSAL)))
    numbers = ("Solid even splits 5:47, 5:48, 5:50 and 5:49 on this run.\n- 5:47 5:48 5:50 5:49 at 141 142 143 144 bpm for 8 km.\n"
               "- 5:48 5:49 at 143 144 across 8 km.\nOne thing to work on: keep it easy next time.\nWhat's next: easy Wednesday, long run Saturday.")
    got = v(numbers, fx["easy_hit"])
    check("fixture check: a list of the numbers with a verdict word fails", any("numbers back" in p or "interprets" in p for p in got), str(got))
    early = "One thing to work on: hold the first rep back next time so the Spring Half feels controlled."
    said = re.sub(r"One thing to work on:.*", early, GOOD)
    flagged = {f["id"] for f in FIXTURES if any("didn't open quickly" in p for p in ev.validate(said, f))}
    check("fixture check: advice to start easier fails for every run but one with a quick opening rep",
          flagged == {f["id"] for f in FIXTURES if "firstrep" not in ev.review_of(f).flags} and flagged, str(flagged))
    focus = {f["id"]: next((l for l in ev.review_of(f).text.splitlines() if l.startswith("What to work on")), "") for f in FIXTURES}
    check("every review names what to work on, by rule, and they aren't all the same", all(focus.values()) and len(set(focus.values())) >= 4,
          json.dumps(focus, indent=1))
    check("the opening rep is the thing to work on only when it was quick, in a session that was finished",
          {i for i, l in focus.items() if "opening rep" in l}
          == {f["id"] for f in FIXTURES if "firstrep" in ev.review_of(f).flags and "cut" not in ev.review_of(f).flags}, json.dumps(focus))
    check("fixture check: the race's own '10k' is not counted as a figure",
          not any("numbers back" in p for p in v(GOOD.replace("Spring Half", "City 10k") + " The 10k is near and the 10k plan is set.", fx["race_week_shakeout"])), "")


# -- 4. the stored snapshots --------------------------------------------------------------------------------

def snapshot_checks() -> None:
    """Every fresh snapshot passes the validator. A snapshot is fresh while the inputs it answered (the system
    prompt and the context block) are unchanged; one written for earlier inputs is reported, not judged, until
    scripts/coach_review_eval.py --live writes it again (the lead does that: snapshots are real model runs)."""
    ids = ev.fixture_ids()
    after = [i for i in ids if (ev.OUTPUTS / f"{i}.after.txt").exists()]
    if not after:
        print("no snapshots yet: the lead writes them with scripts/coach_review_eval.py --live")
        check("with no snapshot yet there is nothing to check", True)
        return
    check("if any snapshot exists all ten do", len(after) == len(ids), f"have {after}")
    states = {i: ev.snapshot_state(i) for i in after}
    stale = [i for i, s in states.items() if s == "stale"]
    if stale:
        print(f"note: {len(stale)} snapshot(s) were written for earlier inputs and are not judged until regenerated: {', '.join(stale)}")
    for i in after:
        check(f"snapshot {i}: the old flow's answer is kept beside it", (ev.OUTPUTS / f"{i}.before.txt").exists())
        if states[i] == "stale":
            continue
        text = (ev.OUTPUTS / f"{i}.after.txt").read_text()
        problems = ev.validate(text, ev.load(i))
        check(f"snapshot {i}: has a verdict that fits the run, an interpretation, a forward cue and no unverified write claim",
              not problems, "; ".join(problems))
    check("a manifest records the inputs of each fresh snapshot", all(states[i] in ("fresh", "stale") for i in after))
    # The staleness rule itself: a changed prompt or context makes a snapshot stale; the same inputs keep it fresh.
    saved = coach_review.RUN_REVIEW_PROMPT
    probe = next(i for i in ids if i == "tempo_hit")
    before_state = ev.inputs_digest(ev.load(probe))
    try:
        coach_review.RUN_REVIEW_PROMPT = saved + " "
        changed = ev.inputs_digest(ev.load(probe)) != before_state
    finally:
        coach_review.RUN_REVIEW_PROMPT = saved
    check("changing the prompt changes the inputs' digest, so an older snapshot is stale", changed and ev.inputs_digest(ev.load(probe)) == before_state)


# -- 5. the reply guard --------------------------------------------------------------------------------------

def guard_checks() -> None:
    claims = lambda t, **kw: reply_guard.find_claims(t, **kw)   # noqa: E731
    for text in ("I've scheduled the tempo for Thursday.", "I moved your long run to Saturday.", "I have updated the workout.",
                 "Your session has been moved to Friday.", "It's now on your watch.", "The workout was just moved to Friday.",
                 "I added the tempo to your plan.", "We've deleted it.", "I just sent it to your watch.",
                 # A hedge in another clause does not switch off the claim.
                 "I've moved the tempo to Friday, and I can swap it back if you like.",
                 "I've scheduled your long run for Saturday and it will show on your watch.",
                 "I updated Thursday's session and nothing else changed.",
                 "I've scheduled the tempo for Thursday, so you can see it on your watch.",
                 "I've saved it, but not the long run.", "I've updated Thursday's session and it will sync tonight.",
                 "I've moved the long run to Sunday, which would suit the taper.", "I've added the proposed tempo to Thursday.",
                 # Fragments, 's been, was saved, where it is.
                 "Saved your tempo workout.", "Workout saved.", "Added to your watch.", "Scheduled it for Thursday.",
                 "Tempo scheduled for Thursday.", "Pushed to your watch.", "Booked.", "Saved it.", "It's been saved.",
                 "It's been scheduled for Thursday.", "The workout was saved.", "The tempo has now been saved.",
                 "Your workout is now live on your watch.", "Done - it's on your calendar.", "Done, it's saved.",
                 "I've queued it for your watch.", "Your tempo is saved to your Garmin.", "The workout is saved to your library.",
                 "It's all set for Friday."):
        check(f"guard: a claim: {text}", bool(claims(text, proposed=frozenset({"create_workout"}))), "")
    for text in ("A tempo is scheduled for Thursday.", "Your long run is on Saturday.", "Thursday's long run is on your calendar.",
                 "I can move it to Friday if you like.", "I've proposed moving it to Friday; it's waiting for your Confirm.",
                 "Nothing has been moved yet.", "Done and dusted, a good session.", "Last week's long run was moved to Sunday.",
                 "Your plan has 3 runs this week.", "Should I move it to Friday?", "I made it clear what the cue is.",
                 "Once you confirm, it will be on your watch.", "I haven't changed anything.", "You moved it to Friday on Monday.",
                 # An edit to the analysis is not a change to the plan.
                 "I've changed my mind about the pace.", "I've updated my view on the heat.", "I removed the first km from the average.",
                 "I've removed warm-up from the comparison.", "I've swapped the first rep out of the average.",
                 # No Coach tool syncs a watch; a report of Garmin's own sync is not a write claim.
                 "Your watch has been synced.", "Your Garmin data was just synced.",
                 "Nothing has been moved, saved or scheduled.", "You're all set for Sunday's race.", "Saved or scheduled? Neither yet.",
                 # Dec 23: left as it was is not a change.
                 "I've left today's run as it is.", "I've left your plan alone.", "Your long run has been left where it was.",
                 "I haven't saved it, so it isn't on your watch.", "Tempo is scheduled for Thursday, easy Friday."):
        check(f"guard: not a claim: {text}", not claims(text, proposed=frozenset({"create_workout"})), str(claims(text)))
    # Left flagged on purpose: it cannot be told from a made-up claim by text alone (see reply_guard's docstring).
    check("guard: 'has been changed' with no first person stays a claim (the documented trade-off)",
          bool(claims("Your plan has been changed this week: Thursday is now easy.")))
    check("guard: a bare Done is a claim only when a change was proposed this turn",
          claims("Done.", proposed=frozenset({"move_session"})) and not claims("Done."))
    check("guard: a claim for a change the thread confirmed is a report of it, not a new claim",
          not claims("I've moved your long run to Saturday.", confirmed=frozenset({"move_session"}))
          and claims("I've moved your long run to Saturday.", confirmed=frozenset({"update_workout"})))
    check("guard: leaving a crew, or a session off, is still a claim", all(claims(t) for t in (
        "I've left the crew.", "I've left Thursday's session off your plan.")))
    check("guard: a no, a thank-you or an okay asks for nothing", all(reply_guard.asks_nothing(t) for t in (
        "No thanks", "no", "No, leave it as it is", "Thanks!", "Ok cool, thank you", "Not now thanks", "No, that’s fine")))
    check("guard: a yes, a question or a request may ask for something", not any(reply_guard.asks_nothing(t) for t in (
        "Yes", "Yes please", "No, move it to Friday", "Ok do that", "Thanks, and tomorrow?", "Remove it", "")))
    reply_guard.STRICT = True
    try:
        check("guard: STRICT holds even a confirmed change back", bool(claims("I've moved your long run to Saturday.", confirmed=frozenset({"move_session"}))))
    finally:
        reply_guard.STRICT = False

    # A claim split across chunks is still caught, and what is not a claim streams in order, unchanged.
    g = reply_guard.StreamGuard(lambda: frozenset())
    out = ""
    for chunk in ("Nice work. I've sched", "uled it for Thur", "sday. The plan stands", ". See you Sat", "urday."):
        out += g.feed(chunk)
    out += g.flush()
    check("a claim split across chunks is caught", len(g.claims) == 1 and g.claims[0].verb == "scheduled" and "scheduled" not in out, out)
    check("the sentences around it stream, in order", out.startswith("Nice work. ") and "The plan stands. See you Saturday." in out, out)
    check("it says one honest line, and the claim was not a proposal", g.closing() == "To be clear, I haven't changed anything on your Garmin.")
    g2 = reply_guard.StreamGuard(lambda: frozenset({"schedule_workout"}))
    g2.feed("I've scheduled it. ")
    g2.flush()
    check("with a proposal waiting, the honest line says it waits for Confirm",
          g2.closing() == "To be clear, nothing has changed on your Garmin yet: the change I proposed is waiting for your Confirm.")
    clean = reply_guard.StreamGuard()
    text = "Spot on.\n- First line here.\n- Second line here.\nWhat's next: Saturday long run."
    out = "".join(clean.feed(c) for c in [text[i:i + 7] for i in range(0, len(text), 7)]) + clean.flush()
    check("text with no claim comes out whole, line breaks and all", out == text and clean.closing() is None, repr(out))
    run_on = reply_guard.StreamGuard(force_at=50)
    out = run_on.feed("word " * 30)
    check("a runaway sentence with no end is checked at its limit, not held for ever", len(out) > 0 and len(run_on.buf) < 60)
    check("a held line keeps its line break, so the reply keeps its shape",
          reply_guard.StreamGuard().feed("I've moved it.\nNext line.\n") == "\nNext line.\n")


# -- 6. the flow through chat_pilot ----------------------------------------------------------------------------

CALLS: dict[str, list] = {"details": [], "splits": [], "workout": [], "schedule": [], "session": []}
CURRENT: dict = {}


def install_fixture(fx: dict) -> None:
    """The tool functions, replaced by the fixture's answers, with the real signatures (chat_pilot checks them)."""
    t = fx["tools"]
    CURRENT.clear()
    CURRENT["fx"] = fx

    async def get_plan(label: str | None = None) -> dict:
        return t["get_plan"]

    async def get_activities(limit: int = 10, start_date: str | None = None, end_date: str | None = None) -> dict:
        return t["get_activities"]

    async def get_readiness(date: str = "today") -> dict:
        return t["get_readiness"]

    async def get_fitness() -> dict:
        return t["get_fitness"]

    async def get_activity_details(activity_id: int | str) -> dict:
        CALLS["details"].append(int(activity_id))
        return json.loads(json.dumps(t["get_activity_details"]))

    async def get_workout(workout_id: int) -> dict:
        CALLS["workout"].append(int(workout_id))
        return t["get_workout"].get(str(workout_id)) or {"error": f"No workout {workout_id} in this Garmin account."}

    async def read_splits(activity_id: int) -> dict:
        CALLS["splits"].append(int(activity_id))
        return t["splits"].get(str(activity_id)) or {"error": "No laps"}

    server.get_plan, server.get_activities, server.get_readiness, server.get_fitness = get_plan, get_activities, get_readiness, get_fitness
    server.get_activity_details, server.get_workout = get_activity_details, get_workout
    coach_review.read_splits = read_splits
    coach_review._SIMILAR.clear()
    chat_pilot._FITNESS.clear()
    today = date.fromisoformat(fx["today"])
    chat_pilot._today = lambda: today


class Scripted:
    def __init__(self, steps: list[dict]) -> None:
        self.steps = list(steps)
        self.results: list = []
        self.system = ""
        self.history: list = []

    async def call(self, client, on_text):
        step = self.steps.pop(0) if self.steps else {"text": "That's all."}
        out = chat_pilot.Call()
        out.text = step.get("text", "")
        # Streamed in small pieces, as a provider does, so a sentence arrives in parts.
        for i in range(0, len(out.text), 9):
            await on_text(out.text[i:i + 9])
        out.tools = [{"id": f"t{i}", "name": n, "args": a, "invalid": False} for i, (n, a) in enumerate(step.get("tools", []))]
        out.input_tokens, out.output_tokens, out.stop = 1000, 50, "tool_use" if out.tools else "end_turn"
        return out

    def add_results(self, call, results):
        self.results.append(results)


def use_script(steps: list[dict]) -> Scripted:
    scripted = Scripted(steps)

    def make(cfg, system, tools, history):
        scripted.system, scripted.history, scripted.tools = system, history, tools
        return scripted

    chat_pilot.make_provider = make
    return scripted


def events(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.strip().split("\n\n"):
        lines = block.split("\n")
        if lines and lines[0].startswith("event:"):
            out.append((lines[0][6:].strip(), json.loads(lines[1][5:].strip())))
    return out


def person(client: TestClient, email: str) -> tuple[str, dict]:
    user_token = store.save_user(session_mod.mask_email(email), '{"di_token": "x"}',
                                 email_hash=store.email_fingerprint(email), email=email)
    token = secrets.token_urlsafe(24)
    store.save_oauth_token(token, kind="access", client_id="daash-app", subject=user_token, scopes="",
                           resource=None, expires_at=int(time.time()) + 3600)
    return user_token, {"Authorization": f"Bearer {token}"}


def deltas(r) -> str:
    return "".join(d["text"] for k, d in events(r.text) if k == "delta")


def flow_checks() -> None:
    chat_pilot._read_at = lambda: "12:00"   # two prompts are compared whole: a minute passing between them isn't a difference
    client = TestClient(hosted.build_app(), base_url="http://localhost")
    _, runner = person(client, "runner@example.com")
    os.environ["CHAT_PILOT_USER_IDS"] = analytics.distinct_id(store.email_fingerprint("runner@example.com"))
    fx = next(f for f in FIXTURES if f["id"] == "tempo_hit")
    install_fixture(fx)
    send = lambda body: client.post("/app/api/chat/send", headers=runner, json=body)   # noqa: E731
    ask = {"text": fx["question"], "source": "ask", "where": "run", "context": fx["ask"]["context"]}

    answer = "Spot on, and it matters at this point in the build.\n- Fitness is moving the right way.\nOne thing to work on: start easy.\nWhat's next: easy Wednesday."
    scripted = use_script([{"text": "", "tools": [("get_activity_details", {"activity_id": 910000001})]}, {"text": answer}])
    r = send(ask)
    got = events(r.text)
    check("a run review streams and ends like any turn", got[-1][0] == "done" and got[0][0] == "start", str(got[-1]))
    s = scripted.system
    check("the review turn's system prompt has the block, the answer shape and the usual context",
          "The run to review" in s and 'Tempo 3 x 2 km' in s and "One thing to work on:" in s and "What's next:" in s
          and "Today is " in s and "This week" in s, s[-600:])
    check("the model is told the run is in the block, not how to read it", "run block" in scripted.history[-1]["text"]
          and "get_activity_details takes the id" not in scripted.history[-1]["text"] and "910000001" not in scripted.history[-1]["text"],
          scripted.history[-1]["text"])
    check("the run was read once, before the model: its own call for it was answered from that read", CALLS["details"] == [910000001],
          str(CALLS["details"]))
    held_answer = scripted.results[0][0]
    check("and the model's call got the run, cut down as any tool answer is, not an error", held_answer[2] is False
          and '"summary"' in held_answer[1] and '"card"' not in held_answer[1] and "app_url" not in held_answer[1], held_answer[1][:120])
    check("the planned workout and the three earlier sessions' laps were read, no more",
          CALLS["workout"] == [880000100] and sorted(CALLS["splits"]) == [910000010, 910000011, 910000012], str(CALLS))
    check("the answer is saved as it was streamed", deltas(r) == answer
          and client.get("/app/api/chat", headers=runner).json()["messages"][-1]["text"] == answer)
    ev_rows = posted("coach_run_review")
    props = ev_rows[-1]["properties"] if ev_rows else {}
    check("coach_run_review counts the parts and sizes, never text or an id",
          props.get("source") == "ask" and props.get("applied") is True and props.get("resolved") is True
          and "similar:3" in props.get("parts", "") and props.get("similar_calls") == 3 and props.get("ctx_chars", 0) > 500
          and "Tempo" not in json.dumps(props) and "910000001" not in json.dumps(props), str(props))
    base_len = len(chat_pilot.compose(ev.held_of(fx), ev.today_of(fx)))
    check("the review adds a block of about a thousand tokens at most, and the shape", 0 < (len(s) - base_len) / 4 < 2000, str(len(s) - base_len))

    # The same run again: earlier sessions' laps come from memory, not Garmin.
    CALLS["splits"].clear(), CALLS["details"].clear()
    use_script([{"text": "Spot on."}])
    send(ask)
    check("earlier sessions are kept a day per person: a second review reads none of their laps again", CALLS["splits"] == [], str(CALLS["splits"]))

    # Other turns are as they were.
    base, _ = asyncio.run(chat_pilot.build_system(chat_pilot.env(), "someone"))
    for text, starter in (("How did this week go?", True), ("Move my long run to Saturday", False), ("Am I on track?", False)):
        CALLS["details"].clear()
        scripted = use_script([{"text": "Fine."}])
        send({"text": text, "starter": starter})
        check(f"{text!r}: no block, no answer shape, the base prompt as it is",
              "The run to review" not in scripted.system and "One thing to work on:" not in scripted.system
              and scripted.system == base and CALLS["details"] == [], scripted.system[:80])
    check("the trust rule is in the base prompt", "always \"proposed\"" in base and "only when the thread has a note that it was confirmed" in base
          and "Never say it's done." not in base)

    # A ride's ask is not a review.
    ride = json.loads(json.dumps(fx))
    ride["tools"]["get_activity_details"]["summary"]["type"] = "cycling"
    install_fixture(ride)
    scripted = use_script([{"text": "Nice ride."}])
    send({**ask, "text": "How did my ride on Tue 1 Dec go against the plan?"})
    check("a ride keeps the usual flow: no block, and the model is told how to read it",
          "The run to review" not in scripted.system and "get_activity_details takes the id" in scripted.history[-1]["text"],
          scripted.history[-1]["text"])
    check("the review event says it did not apply", posted("coach_run_review")[-1]["properties"].get("applied") is False)

    # Dec 22. The model reads a run itself (words no rule knows, any language): the run's own reading goes under it.
    install_fixture(fx)
    scripted = use_script([{"text": "", "tools": [("get_activity_details", {"activity_id": 910000001})]}, {"text": "Fine."}])
    send({"text": "Wie lief das Training letzten Dienstag?"})
    told = scripted.results[0][0]
    check("a run the model looks up comes with its reps, its planned session and the last ones like it",
          "The run to review" not in scripted.system and "Daash's reading of this run" in told[1] and "Planned: " in told[1]
          and "Reps: " in told[1] and "Last 3 threshold sessions" in told[1] and "Readiness" not in told[1], told[1][-900:])
    install_fixture(ride)
    scripted = use_script([{"text": "", "tools": [("get_activity_details", {"activity_id": 910000001})]}, {"text": "Fine."}])
    send({"text": "Und die Radtour?"})
    check("a ride looked up is as it was", "Daash's reading" not in scripted.results[0][0][1])

    # An older run, by its day: that day is read once, and the run in it is reviewed.
    install_fixture(fx)
    first, asked = fx["tools"]["get_activity_details"]["summary"]["start_local"][:10], []

    async def by_day(limit: int = 10, start_date: str | None = None, end_date: str | None = None) -> dict:
        if not start_date:
            return {"activities": []}
        asked.append((start_date, end_date))
        return {"activities": [{"activity_id": 910000001, "type": "running", "start_local": first + " 07:00:00", "distance_km": 10.0}]}

    server.get_activities = by_day
    real_plan = server.get_plan

    async def no_plan(label: str | None = None) -> dict:
        return {"weeks": []}

    server.get_plan = no_plan
    scripted = use_script([{"text": "Fine."}])
    send({"text": f"How did my run on {date.fromisoformat(first).day} {coach_review.MONTHS[date.fromisoformat(first).month - 1]} go?"})
    check("a run on a day further back is read by its day and reviewed", asked == [(first, first)] and "The run to review" in scripted.system,
          f"{asked} {scripted.system[-200:]}")
    server.get_plan = real_plan
    install_fixture(fx)
    chat_pilot._today = lambda: date.fromisoformat(fx["today"]) + timedelta(days=9)
    scripted = use_script([{"text": "Fine."}])
    send({"text": "How did my last run go?", "starter": True})
    check("the last-run chip is a review, and an older run says how long ago it was",
          "The run to review" in scripted.system and "days ago: say its date" in scripted.system, scripted.system[-300:])
    install_fixture(fx)

    # Free text, no id: the latest run is found from what the system prompt read.
    thin = next(f for f in FIXTURES if f["id"] == "extra_run_thin")
    install_fixture(thin)
    CALLS["details"].clear()
    scripted = use_script([{"text": "Fine."}])
    send({"text": thin["question"]})
    check("typed, with no id, the run is found server-side and reviewed", "The run to review" in scripted.system
          and "not on the plan" in scripted.system and "Readiness: not available." in scripted.system and CALLS["details"] == [910000110],
          str(CALLS["details"]))
    base_thin, _ = asyncio.run(chat_pilot.build_system(chat_pilot.env(), "someone"))
    scripted = use_script([{"text": "Fine."}])
    CALLS["details"].clear()
    send({"text": "how was my run on Friday?"})
    check("typed about a day with no run: the usual flow, with no review block or structure and no read of another run",
          scripted.system == base_thin and "One thing to work on:" not in scripted.system and CALLS["details"] == [],
          scripted.system[-200:])
    # Questions that only sound like a review are not one, whatever run is recent: no structure, no extra read.
    reviews_before = len(posted("coach_run_review"))
    for text in ("Review my race plan", "How was my sleep before the race?", "how was my gym session", "Rate my training plan for the race"):
        CALLS["details"].clear()
        scripted = use_script([{"text": "Fine."}])
        send({"text": text})
        check(f"{text!r}: the usual flow, and no run read for it",
              scripted.system == base_thin and "The run to review" not in scripted.system and CALLS["details"] == [], str(CALLS["details"]))
    check("and no coach_run_review event was recorded for any of them", len(posted("coach_run_review")) == reviews_before)

    # -- a claim of a change that did not happen --------------------------------------------------------------
    install_fixture(fx)

    async def fake_schedule_workout(workout_id: int | str, date: str) -> dict:
        CALLS["schedule"].append({"workout_id": int(workout_id), "date": date})
        return {"workout_id": int(workout_id), "scheduled_for": date, "schedule_id": 990001}

    async def get_session(date: str = "today") -> dict:
        CALLS["session"].append(date)
        how = CURRENT.get("session")
        if how == "raise":
            raise RuntimeError("Garmin is down")
        if how == "slow":
            await asyncio.sleep(2)
        if how == "lacks":
            return {"date": date, "rest": True}
        return {"date": date, "session": {"workout_id": 555002, "schedule_id": 990001}}

    server.schedule_workout, server.get_session = fake_schedule_workout, get_session
    future = "2027-02-04"
    scripted = use_script([{"text": "", "tools": [("schedule_workout", {"workout_id": 555002, "date": future})]},
                           {"text": "I've scheduled the tempo for Thursday. It looks like a good week."}])
    r = send({"text": "Put the tempo on Thursday"})
    said = deltas(r)
    stored = client.get("/app/api/chat", headers=runner).json()["messages"]
    stored_text = [m for m in stored if m["role"] == "assistant" and m["text"]][-1]["text"]
    check("a reply that says it scheduled something, in the turn it only proposed it, is held back",
          "scheduled the tempo" not in said and "It looks like a good week." in said, said)
    check("and one honest line says nothing has changed yet and the proposal waits for Confirm",
          said.endswith("To be clear, nothing has changed on your Garmin yet: the change I proposed is waiting for your Confirm."), said)
    check("what is saved is what was streamed", stored_text == said.strip(), f"{stored_text!r} vs {said!r}")
    check("nothing ran on Garmin", CALLS["schedule"] == [])
    unv = posted("coach_unverified_claim")
    props = unv[-1]["properties"] if unv else {}
    check("coach_unverified_claim carries the kind, the verb, whether it was a review and a proposal: no text",
          all(props.get(k) == v for k, v in {"count": 1, "kind": "first_person", "verb": "scheduled", "review": False,
                                             "proposed": True}.items())
          and "tempo" not in json.dumps(props), str(props))
    pending = [d for k, d in events(r.text) if k == "pending"]

    scripted = use_script([{"text": "A tempo is scheduled for Thursday. I've changed nothing."}])
    n = len(posted("coach_unverified_claim"))
    r = send({"text": "What's on Thursday?"})
    check("a plain report of the plan is left alone", "A tempo is scheduled for Thursday." in deltas(r)
          and len(posted("coach_unverified_claim")) == n, deltas(r))
    use_script([{"text": "All done. I've updated your plan."}])
    r = send({"text": "Change it"})
    check("with nothing proposed, the honest line says it changed nothing", deltas(r).endswith("To be clear, I haven't changed anything on your Garmin.")
          and "updated your plan" not in deltas(r), deltas(r))

    # A review that claims a change: held back too, and the event says it was a review.
    install_fixture(fx)
    use_script([{"text": "Spot on this week.\n- Fitness is up.\nI've moved your long run to Sunday.\nWhat's next: easy Wednesday."}])
    r = send(ask)
    check("the same guard holds in a run review, and keeps its lines", "moved your long run" not in deltas(r)
          and "What's next: easy Wednesday." in deltas(r) and posted("coach_unverified_claim")[-1]["properties"]["review"] is True, deltas(r))

    # -- read-back after Confirm -------------------------------------------------------------------------------------
    def propose_and_confirm(how: str) -> tuple[dict, int]:
        CURRENT["session"] = how
        CALLS["schedule"].clear()
        use_script([{"text": "", "tools": [("schedule_workout", {"workout_id": 555002, "date": future})]}, {"text": "Proposed."}])
        card = [d for k, d in events(send({"text": "Put the tempo on that day"}).text) if k == "pending"][0]
        r = client.post("/app/api/chat/action", headers=runner, json={"id": card["id"], "decision": "confirm"})
        return r.json(), len(CALLS["schedule"])

    got, wrote = propose_and_confirm("shows")
    check("a confirmed change that reads back is reported as checked", got["status"] == "done" and got["verified"] == "yes"
          and got["message"].startswith("Done, and I checked it on Garmin.") and CALLS["session"][-1] == future and wrote == 1, str(got))
    got, wrote = propose_and_confirm("lacks")
    check("one that doesn't read back is said so, still done, and the write ran once",
          got["status"] == "done" and got["verified"] == "differs" and "reading it back shows something different" in got["message"]
          and not got["message"].startswith("Done") and wrote == 1, str(got))
    got, wrote = propose_and_confirm("raise")
    check("a read-back that fails says it couldn't be confirmed, and the write is not run again",
          got["verified"] == "unreadable" and "couldn't read it back just now to confirm it" in got["message"] and wrote == 1, str(got))
    chat_pilot.READBACK_SECONDS = 0.3
    try:
        got, wrote = propose_and_confirm("slow")
    finally:
        chat_pilot.READBACK_SECONDS = 10
    check("and one that takes too long the same", got["verified"] == "unreadable" and wrote == 1, str(got))
    thread = client.get("/app/api/chat", headers=runner).json()["messages"]
    check("the thread keeps that line, so the model can't later claim more than was verified",
          any("couldn't read it back" in m["text"] for m in thread if m["role"] == "assistant"))
    conf = [e["properties"] for e in posted("chat_write_confirmed")]
    check("chat_write_confirmed says how the read-back went", {c.get("readback") for c in conf} >= {"yes", "differs", "unreadable"}, str(conf))

    # A change confirmed and read back, in the latest exchange, may be reported by the model; another may not.
    got, _ = propose_and_confirm("shows")
    use_script([{"text": "Your tempo is on Thursday as you confirmed. I've deleted your long run."}])
    r = send({"text": "Anything else changed?"})
    check("a claim for a kind of change that was not confirmed is held back, even right after another was",
          "deleted your long run" not in deltas(r) and "as you confirmed" in deltas(r), deltas(r))
    got, _ = propose_and_confirm("shows")
    use_script([{"text": "I've scheduled your tempo, as confirmed above."}])
    r = send({"text": "Is it done?"})
    check("a claim for a change that was confirmed and read back in the latest exchange is a report of it, and passes",
          "I've scheduled your tempo, as confirmed above." in deltas(r), deltas(r))
    # Confirmed, but the read-back differed or failed: not "confirmed" for the guard.
    for how in ("lacks", "raise"):
        got, _ = propose_and_confirm(how)
        rows = client.get("/app/api/chat", headers=runner).json()["messages"]
        action = [m for m in rows if m["role"] == "action"][-1]
        check(f"a change Garmin took but the read-back did not confirm ({how}) shows as done in the app",
              action["status"] == "done" and got["status"] == "done", str(action))
        use_script([{"text": "I've scheduled your tempo. Good luck."}])
        r = send({"text": "Is it done?"})
        check(f"and the model saying it scheduled it ({how}) is held, with a line that says it was not confirmed",
              "I've scheduled your tempo" not in deltas(r) and deltas(r).strip().endswith(
                  "To be clear, Garmin accepted that change but I couldn't confirm it by reading it back, so check your calendar."), deltas(r))
    # The latest exchange only: one message later, the earlier change no longer licenses a claim.
    got, _ = propose_and_confirm("shows")
    use_script([{"text": "Great."}])
    send({"text": "Thanks"})
    use_script([{"text": "I've scheduled your tempo."}])
    r = send({"text": "And the tempo?"})
    check("a change confirmed two messages ago does not license a claim now",
          "I've scheduled your tempo" not in deltas(r) and "I haven't changed anything on your Garmin." in deltas(r), deltas(r))
    check("the model's history says which changes were read back and which were not",
          "read back to check" in json.dumps(chat_pilot._history(
              [{"role": "user", "status": "sent", "content": "q"}, {"role": "action", "status": "done", "content": "x"}], 5))
          and "not confirmed by reading it back" in json.dumps(chat_pilot._history(
              [{"role": "user", "status": "sent", "content": "q"}, {"role": "action", "status": "done_unverified", "content": "x"}], 5)))


def readback_checks() -> None:
    """The read-back for each write, with the read tools replaced; none of it runs a write."""
    rb = lambda name, args, result: asyncio.run(chat_pilot.readback(name, args, result))   # noqa: E731
    state: dict = {}

    async def get_workout(workout_id: int) -> dict:
        w = state.get("workout")
        return w if w is not None else {"error": f"No workout {workout_id} in this Garmin account."}

    async def get_session(date: str = "today") -> dict:
        return state.get("session", {"date": date, "rest": True})

    async def get_plan(label: str | None = None) -> dict:
        return state.get("plan", {"error": "No sessions found for plan X."})

    server.get_workout, server.get_session, server.get_plan = get_workout, get_session, get_plan
    chat_pilot._today = lambda: date(2026, 12, 1)
    state["workout"] = {"workout_id": 7, "name": "Tempo 3 x 2 km · SH", "steps": [{"kind": "warmup"}, {"kind": "repeat"}]}
    state["session"] = {"date": "2026-12-08", "session": {"workout_id": 7, "schedule_id": 9}}
    c = rb("create_workout", {"name": "Tempo 3 x 2 km", "date": "2026-12-08"}, {"workout_id": 7, "scheduled": {"scheduled_for": "2026-12-08", "schedule_id": 9}})
    check("create_workout: the name and the day match", c.status == "confirmed", str(c.detail))
    c = rb("create_workout", {"name": "Tempo 4 x 2 km", "date": "2026-12-08"}, {"workout_id": 7, "scheduled": {"scheduled_for": "2026-12-08"}})
    check("create_workout: a different name is a difference", c.status == "differs" and "saved as" in c.detail)
    c = rb("create_workout", {"name": "Tempo 3 x 2 km", "date": "2026-12-08"}, {"workout_id": 7, "schedule_error": "No room"})
    check("create_workout: saved but not on the calendar is a difference", c.status == "differs" and "not on the calendar" in c.detail)
    c = rb("create_workout", {"name": "Tempo 3 x 2 km"}, {"workout_id": 7})
    check("create_workout: with no date, saved is enough", c.status == "confirmed")
    state["session"] = {"date": "2026-12-08", "rest": True}
    check("schedule_workout: a day that doesn't show it differs", rb("schedule_workout", {"workout_id": 7, "date": "2026-12-08"}, {"scheduled_for": "2026-12-08", "schedule_id": 9}).status == "differs")
    state["session"] = {"date": "2026-12-08", "session": {"workout_id": 5, "schedule_id": 8}, "also": [{"name": "Strength"}]}
    check("schedule_workout: a busy day the card can't settle is unreadable, not a guess", rb("schedule_workout", {"workout_id": 7, "date": "2026-12-08"}, {"scheduled_for": "2026-12-08", "schedule_id": 9}).status == "unreadable")
    state["session"] = {"date": "2026-12-02", "rest": True}
    check("unschedule_workout: a day that is empty is confirmed", rb("unschedule_workout", {"date": "2026-12-02"}, {"date": "2026-12-02", "unscheduled": 4}).status == "confirmed")
    state["session"] = {"date": "2026-12-02", "session": {"workout_id": 7, "schedule_id": 4}}
    check("unschedule_workout: a day that still shows it differs", rb("unschedule_workout", {"date": "2026-12-02"}, {"date": "2026-12-02", "unscheduled": 4}).status == "differs")
    state["session"] = {"date": "2026-12-04", "session": {"workout_id": 7, "schedule_id": 11}}
    check("move_session: the new day shows the new entry", rb("move_session", {"date": "2026-12-02", "to": "2026-12-04"}, {"date": "2026-12-04", "schedule_id": 11}).status == "confirmed")
    check("update_workout: a changed name reads back", rb("update_workout", {"workout_id": 7, "name": "Tempo 3 x 2 km"}, {}).status == "confirmed")
    check("update_workout: a name that didn't take differs", rb("update_workout", {"workout_id": 7, "name": "Other"}, {}).status == "differs")
    # Steps are compared step by step against what get_workout reads back (structure, amounts, targets).
    state["workout"] = {"workout_id": 7, "name": "Tempo 3 x 2 km · SH", "steps": [
        {"kind": "warmup", "amount": "15 min"},
        {"kind": "repeat", "times": 3, "steps": [{"kind": "interval", "amount": "2 km", "target": "4:00–4:10"},
                                                  {"kind": "recovery", "amount": "90 s"}]},
        {"kind": "cooldown", "amount": "10 min"}]}
    sent = [{"type": "warmup", "duration_seconds": 900},
            {"type": "repeat", "times": 3, "steps": [{"type": "interval", "distance_meters": 2000, "pace": "4:05"},
                                                      {"type": "recovery", "duration_seconds": 90}]},
            {"type": "cooldown", "duration_seconds": 600}]
    upd = lambda steps: rb("update_workout", {"workout_id": 7, "steps": steps}, {}).status   # noqa: E731
    check("update_workout: steps that read back as sent are confirmed", upd(sent) == "confirmed")
    check("update_workout: the same shape with a retuned pace is a difference, not a confirmation",
          upd([sent[0], {"type": "repeat", "times": 3, "steps": [{"type": "interval", "distance_meters": 2000, "pace": "4:20"},
                                                                  {"type": "recovery", "duration_seconds": 90}]}, sent[2]]) == "differs")
    check("update_workout: a different number of repeats differs",
          upd([sent[0], {**sent[1], "times": 4}, sent[2]]) == "differs")
    check("update_workout: a different step count differs", upd(sent[:2]) == "differs")
    check("update_workout: a different distance differs",
          upd([sent[0], {"type": "repeat", "times": 3, "steps": [{"type": "interval", "distance_meters": 3000, "pace": "4:05"},
                                                                  {"type": "recovery", "duration_seconds": 90}]}, sent[2]]) == "differs")
    check("update_workout: steps in a shape it cannot compare are unchecked, not confirmed", upd([1, 2, 3]) == "unchecked")
    state["workout"] = {"workout_id": 7, "name": "x"}
    check("update_workout: a read-back with no steps is unreadable, not confirmed", upd(sent) == "unreadable")
    state["workout"] = {"workout_id": 7, "name": "x", "steps": []}
    check("update_workout: a read-back with an empty step list the same", upd(sent) == "unreadable")
    check("update_workout: nothing it can compare is unchecked",
          rb("update_workout", {"workout_id": 7}, {}).status == "unchecked")
    state["workout"] = None
    check("delete_workout: a workout that is gone is confirmed", rb("delete_workout", {"workout_id": 7}, {"deleted": 7}).status == "confirmed")
    state["workout"] = {"workout_id": 7, "name": "x"}
    check("delete_workout: one still there differs", rb("delete_workout", {"workout_id": 7}, {"deleted": 7}).status == "differs")
    state["plan"] = {"sessions_total": 12, "weeks": []}
    check("create_plan: the sessions read back match", rb("create_plan", {"label": "SH"}, {"created": {"sessions_created": 12}, "current_plan": {"label": "SH"}}).status == "confirmed")
    check("create_plan: a different count differs", rb("create_plan", {"label": "SH"}, {"created": {"sessions_created": 14}, "current_plan": {"label": "SH"}}).status == "differs")
    state["plan"] = {"error": "No plan with code SH.", "plans_found": []}
    check("remove_plan: a plan that can't be found is gone", rb("remove_plan", {"label": "SH"}, {"label": "SH", "removed": 12}).status == "confirmed")
    state["plan"] = {"error": "No plan found on the Garmin calendar. create_plan builds one."}
    check("remove_plan: 'no plan found' is gone too", rb("remove_plan", {"label": "SH"}, {"label": "SH", "removed": 12}).status == "confirmed")
    for outage in ("Garmin is not responding right now. Try again.", "TimeoutError", "Garmin took too long to answer."):
        state["plan"] = {"error": outage}
        check(f"remove_plan: a read that failed ({outage[:24]}...) is unreadable, never 'it's off the calendar'",
              rb("remove_plan", {"label": "SH"}, {"label": "SH", "removed": 12}).status == "unreadable")
    state["plan"] = "nonsense"
    check("remove_plan: an answer that is not a plan is unreadable", rb("remove_plan", {"label": "SH"}, {"label": "SH", "removed": 12}).status == "unreadable")
    check("count_run has no read tool: unchecked, and its line has no bare Done",
          rb("count_run", {"activity_id": 1, "action": "extra"}, {"message": "Counted."}).status == "unchecked"
          and not chat_pilot._result_line("count_run", {"message": "Counted."}, chat_pilot.Check("unchecked")).startswith("Done"))
    c = chat_pilot.Check("unchecked")
    check("an unchecked change that said Done is not said as Done", chat_pilot._result_line("schedule_workout", {"scheduled_for": "2026-12-08"}, c).startswith("Garmin accepted it."))


def main() -> int:
    context_checks()
    budget_checks()
    basis_checks()
    paced_checks()
    tried_checks()
    cache_checks()
    detect_checks()
    validator_checks()
    fixture_validator_checks()
    snapshot_checks()
    guard_checks()
    readback_checks()
    flow_checks()
    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
