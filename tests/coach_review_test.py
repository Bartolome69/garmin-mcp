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
from datetime import date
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
for name in ("CHAT_PROVIDER", "CHAT_MODEL", "CHAT_DAILY_MESSAGE_CAP", "CHAT_MAX_TOOL_CALLS"):
    os.environ.pop(name, None)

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
        coach_review.MAX_CHARS = 1300
        tight = coach_review.build(raw, ev.today_of(fx))
    finally:
        coach_review.MAX_CHARS = old
    check("over its budget a block gives up the earlier sessions' rep lists and keeps the run, the goal and what it found",
          tight.chars < full.chars and "; rep paces" in full.text and "; rep paces" not in tight.text
          and "Run:" in tight.text and "Goal:" in tight.text and "Against those" in tight.text, f"{full.chars} {tight.chars}\n{tight.text}")
    bare = coach_review.build({**raw, "details": {"error": "Timeout"}}, ev.today_of(fx))
    check("a run that could not be read is no review (the usual flow, where the model can read it itself)",
          not bare.applies and bare.details is None)
    ride = dict(fx["tools"]["get_activity_details"])
    ride["summary"] = {**ride["summary"], "type": "cycling"}
    notrun = coach_review.build({**raw, "details": ride}, ev.today_of(fx))
    check("a ride is not reviewed as a run", not notrun.applies and notrun.parts.get("not_a_run") is True)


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
    r = coach_review.resolve_latest
    check("the latest run within three days, ignoring a ride and a gym session", r(acts, today, "how was my run?") == 1)
    check("a ride is not a run, even when it is the newest", r({"activities": acts["activities"][1:]}, today) == 3)
    check("yesterday picks yesterday's run", r(acts, today, "how was my run yesterday?") == 3)
    check("a weekday picks that day's run", r(acts, today, "how was Tuesday's run?") == 5)
    check("a date picks that day's run", r(acts, today, "how was my run on 1 Dec?") == 5)
    check("a day with no run picks none, not another day's", r(acts, today, "how was my run on Monday?") is None)
    check("nothing within three days: none", r({"activities": acts["activities"][5:]}, today) is None)
    check("nothing readable: none", r({"error": "Timeout"}, today) is None and r(None, today) is None)


# -- 3. the validator, on strings written here (examples of the rules, not snapshots) ---------------------------

GOOD = """Spot on, and it matters this close to the Spring Half.
- The reps sat in the range at a lower heart rate than your last tempo sessions, which points to fitness moving the right way.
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
    check("validator: over 200 words is named", any("words" in p for p in v(long)))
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


# -- 4. the stored snapshots --------------------------------------------------------------------------------

def snapshot_checks() -> None:
    ids = ev.fixture_ids()
    after = [i for i in ids if (ev.OUTPUTS / f"{i}.after.txt").exists()]
    if not after:
        print("no snapshots yet: the lead writes them with scripts/coach_review_eval.py --live")
        check("with no snapshot yet there is nothing to check", True)
        return
    check("if any snapshot exists all ten do", len(after) == len(ids), f"have {after}")
    for i in after:
        text = (ev.OUTPUTS / f"{i}.after.txt").read_text()
        problems = ev.validate(text, ev.load(i))
        check(f"snapshot {i}: has a verdict, an interpretation, a forward cue and no unverified write claim", not problems, "; ".join(problems))
        check(f"snapshot {i}: the old flow's answer is kept beside it", (ev.OUTPUTS / f"{i}.before.txt").exists())


# -- 5. the reply guard --------------------------------------------------------------------------------------

def guard_checks() -> None:
    claims = lambda t, **kw: reply_guard.find_claims(t, **kw)   # noqa: E731
    for text in ("I've scheduled the tempo for Thursday.", "I moved your long run to Saturday.", "I have updated the workout.",
                 "Your session has been moved to Friday.", "It's now on your watch.", "The workout was just moved to Friday.",
                 "I added the tempo to your plan.", "We've deleted it.", "I just sent it to your watch."):
        check(f"guard: a claim: {text}", bool(claims(text)), "")
    for text in ("A tempo is scheduled for Thursday.", "Your long run is on Saturday.", "Thursday's long run is on your calendar.",
                 "I can move it to Friday if you like.", "I've proposed moving it to Friday; it's waiting for your Confirm.",
                 "Nothing has been moved yet.", "Done and dusted, a good session.", "Last week's long run was moved to Sunday.",
                 "Your plan has 3 runs this week.", "Should I move it to Friday?", "I made it clear what the cue is.",
                 "Once you confirm, it will be on your watch.", "I haven't changed anything.", "You moved it to Friday on Monday."):
        check(f"guard: not a claim: {text}", not claims(text), str(claims(text)))
    check("guard: a bare Done is a claim only when a change was proposed this turn",
          claims("Done.", proposed=frozenset({"move_session"})) and not claims("Done."))
    check("guard: a claim for a change the thread confirmed is a report of it, not a new claim",
          not claims("I've moved your long run to Saturday.", confirmed=frozenset({"move_session"}))
          and claims("I've moved your long run to Saturday.", confirmed=frozenset({"update_workout"})))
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
          and "Europe/London" in s and "This week" in s, s[-600:])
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

    # Free text, no id: the latest run is found from what the system prompt read.
    thin = next(f for f in FIXTURES if f["id"] == "extra_run_thin")
    install_fixture(thin)
    CALLS["details"].clear()
    scripted = use_script([{"text": "Fine."}])
    send({"text": thin["question"]})
    check("typed, with no id, the run is found server-side and reviewed", "The run to review" in scripted.system
          and "not on the plan" in scripted.system and "Readiness: not available." in scripted.system and CALLS["details"] == [910000110],
          str(CALLS["details"]))
    scripted = use_script([{"text": "Fine."}])
    send({"text": "how was my run on Friday?"})
    check("typed about a day with no run: the review prompt, and a line that no run could be matched",
          "No run in the last few days could be matched" in scripted.system and "One thing to work on:" in scripted.system, scripted.system[-200:])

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

    # A change the thread has confirmed may be reported by the model; another may not.
    use_script([{"text": "Your tempo is on Thursday as you confirmed. I've deleted your long run."}])
    r = send({"text": "Anything else changed?"})
    check("a claim for a kind of change the thread has not confirmed is still held back",
          "deleted your long run" not in deltas(r) and "as you confirmed" in deltas(r), deltas(r))
    use_script([{"text": "I've scheduled your tempo, as confirmed above."}])
    r = send({"text": "Is it done?"})
    check("a claim for a change the thread did confirm is a report of it, and passes",
          "I've scheduled your tempo, as confirmed above." in deltas(r), deltas(r))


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
    check("update_workout: a different step count differs", rb("update_workout", {"workout_id": 7, "steps": [1, 2, 3]}, {}).status == "differs")
    state["workout"] = None
    check("delete_workout: a workout that is gone is confirmed", rb("delete_workout", {"workout_id": 7}, {"deleted": 7}).status == "confirmed")
    state["workout"] = {"workout_id": 7, "name": "x"}
    check("delete_workout: one still there differs", rb("delete_workout", {"workout_id": 7}, {"deleted": 7}).status == "differs")
    state["plan"] = {"sessions_total": 12, "weeks": []}
    check("create_plan: the sessions read back match", rb("create_plan", {"label": "SH"}, {"created": {"sessions_created": 12}, "current_plan": {"label": "SH"}}).status == "confirmed")
    check("create_plan: a different count differs", rb("create_plan", {"label": "SH"}, {"created": {"sessions_created": 14}, "current_plan": {"label": "SH"}}).status == "differs")
    state["plan"] = {"error": "No sessions found for plan SH."}
    check("remove_plan: a plan that can't be found is gone", rb("remove_plan", {"label": "SH"}, {"label": "SH", "removed": 12}).status == "confirmed")
    check("count_run has no read tool: unchecked, and its line has no bare Done",
          rb("count_run", {"activity_id": 1, "action": "extra"}, {"message": "Counted."}).status == "unchecked"
          and not chat_pilot._result_line("count_run", {"message": "Counted."}, chat_pilot.Check("unchecked")).startswith("Done"))
    c = chat_pilot.Check("unchecked")
    check("an unchecked change that said Done is not said as Done", chat_pilot._result_line("schedule_workout", {"scheduled_for": "2026-12-08"}, c).startswith("Garmin accepted it."))


def main() -> int:
    context_checks()
    budget_checks()
    detect_checks()
    validator_checks()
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
