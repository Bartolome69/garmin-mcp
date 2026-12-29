"""Dec 18: follow-up chips, how a run felt, one checked change offered by a review, and the weekly review.

What has to hold:
- chips are chosen by rule from what kind of reply it was (no model call), at most three, fixed words in the
  runner's language, "Review my week" on Sundays and Mondays, only under the latest reply; a tapped chip is a
  starter that counts toward the daily limit like any message;
- how a run felt is kept per person and run, its line encrypted, replaced on a second save, refused past 140
  characters, and deleted with the account; it reaches the run review block and the weekly block;
- a change a review offers passes the plan's rules: never done or a race, never into the past or out of its
  week, no two hard days together, the long run never beside a hard day, nothing hard two days after a race,
  and no new note from plan_checks' day rules; one change at most in such a turn;
- the weekly block says the week without a model, readiness in words, in the runner's units;
- every new PostHog event carries small categorical values only: no message, chip, note or reply text.

No model is called: chat_pilot.make_provider is replaced by a script.

    .venv/bin/python tests/coach_followups_test.py
"""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
import sys
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-followups-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
os.environ["CHAT_API_KEY"] = "test-key"
for name in ("CHAT_PILOT_USER_IDS", "CHAT_PROVIDER", "CHAT_MODEL", "CHAT_MAX_TOOL_CALLS", "CHAT_PILOT_OPEN",
             "CHAT_MAX_CONCURRENT_TURNS"):
    os.environ.pop(name, None)
os.environ["CHAT_DAILY_MESSAGE_CAP"] = "1000"

from garmin_mcp import session as session_mod  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

DEMO = DemoGarmin()
session_mod.build_client = lambda **_: DEMO

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import (analytics, chat_pilot, coach_followups, coach_offers, coach_review, coach_week,  # noqa: E402
                        plan_checks, run_feel, share, store)
from starlette.testclient import TestClient  # noqa: E402

SENT: list[dict] = []
analytics._post = SENT.append
analytics._fetch_flags = lambda who: {}

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


def posted(event: str) -> list[dict]:
    """The events sent with this name, each with the properties the event itself set (PostHog's own $ keys and
    the masked account every server event carries are left out)."""
    time.sleep(0.3)
    return [{**e, "properties": {k: v for k, v in e["properties"].items() if not k.startswith("$") and k != "account"}}
            for e in SENT if e["event"] == event]


class Scripted:
    def __init__(self, steps: list[dict]) -> None:
        self.steps = list(steps)
        self.results: list = []
        self.system = ""

    async def call(self, client, on_text):
        step = self.steps.pop(0) if self.steps else {"text": "That's all."}
        out = chat_pilot.Call()
        out.text = step.get("text", "")
        await on_text(out.text)
        out.tools = [{"id": f"t{i}", "name": n, "args": a, "invalid": False} for i, (n, a) in enumerate(step.get("tools", []))]
        out.input_tokens, out.output_tokens, out.stop = 1000, 50, "tool_use" if out.tools else "end_turn"
        return out

    def add_results(self, call, results):
        self.results.append(results)

    def add_note(self, call, text):
        pass


def use_script(steps: list[dict]) -> Scripted:
    scripted = Scripted(steps)

    def make(cfg, system, tools, history):
        scripted.system = system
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


def person(email: str) -> tuple[str, dict]:
    user_token = store.save_user(session_mod.mask_email(email), '{"di_token": "x"}',
                                 email_hash=store.email_fingerprint(email), email=email)
    token = secrets.token_urlsafe(24)
    store.save_oauth_token(token, kind="access", client_id="daash-app", subject=user_token, scopes="",
                           resource=None, expires_at=int(time.time()) + 3600)
    return user_token, {"Authorization": f"Bearer {token}"}


# -- 1. chips, by rule ------------------------------------------------------------------------------------

class _Review:
    def __init__(self, lean: str = "inside", low: bool = False) -> None:
        self.applies, self.lean, self.low_readiness = True, lean, low


def chip_checks() -> None:
    kind = coach_followups.reply_kind
    check("a run review is a run_review", kind(status="done", review=_Review()) == "run_review")
    check("a cut-short run, or low readiness, is a review that would ease something",
          kind(status="done", review=_Review("cut")) == "run_review_eased"
          and kind(status="done", review=_Review("inside", True)) == "run_review_eased")
    check("the weekly review wins over everything", kind(status="done", weekly=True, review=_Review()) == "weekly_review")
    check("a proposed move is a proposed_change", kind(status="done", proposed={"move_session"}) == "proposed_change")
    check("a saved note isn't a change to the plan", kind(status="done", proposed={"update_coach_notes"}) == "other")
    check("readiness read, or asked about, is a readiness answer",
          kind(status="done", tools=["get_readiness"]) == "readiness" and kind(status="done", topic="recovery_sleep") == "readiness")
    check("the plan read, or a plan question, is a plan answer",
          kind(status="done", tools=["get_plan"]) == "plan" and kind(status="done", topic="plan_change") == "plan")
    check("a failed or cut-off reply, and a plan handed on, get no chips",
          kind(status="partial") is None and kind(status="failed") is None and kind(status="done", handoff=True) is None)
    for k in coach_followups.REPLY_KINDS:
        got = coach_followups.choose(k)
        check(f"{k}: at most three known chips, none twice", 0 < len(got) <= 3 and len(set(got)) == len(got)
              and all(g in coach_followups.TEXTS for g in got), str(got))
    check("the eased review offers Adjust this week", "adjust_week" in coach_followups.choose("run_review_eased"))
    check("the chip just tapped isn't offered again",
          "tomorrow" not in coach_followups.choose("plan", sent="tomorrow"))
    check("no chips for an unknown kind or none", coach_followups.choose(None) == [] and coach_followups.choose("x") == [])
    fri, sun, mon = date(2026, 12, 18), date(2026, 12, 20), date(2026, 12, 21)
    base = coach_followups.choose("plan")
    check("Friday: no Review my week", "review_week" not in coach_followups.for_day(base, fri))
    on_sun = coach_followups.for_day(base, sun)
    check("Sunday and Monday: Review my week, last of three", on_sun[-1] == "review_week" and len(on_sun) == 3
          and coach_followups.for_day(base, mon)[-1] == "review_week", str(on_sun))
    check("under any reply, even one with no chips of its own", coach_followups.for_day([], sun) == ["review_week"])
    check("not straight after the weekly review itself", "review_week" not in coach_followups.for_day(base, sun, last_was_week=True))
    check("Review my week first among the empty conversation's chips on a Monday, not on a Friday",
          coach_followups.starters(chat_pilot.STARTERS, mon)[0] == "Review my week"
          and coach_followups.starters(chat_pilot.STARTERS, fri) == list(chat_pilot.STARTERS))
    chips = coach_followups.chips(["tomorrow", "review_week"], "ko")
    check("chips in Korean for a Korean runner", chips == [{"kind": "tomorrow", "text": "내일은 뭘 하면 좋을까요?"},
                                                         {"kind": "review_week", "text": "이번 주를 돌아봐 주세요"}], str(chips))
    check("an unknown language falls back on English", coach_followups.chips(["tomorrow"], "xx")[0]["text"] == "What should I do tomorrow?")
    check("every chip has English and Korean", all(set(v) == {"en", "ko"} for v in coach_followups.TEXTS.values()))
    check("a chip's words are known in either language, and the claimed kind must agree",
          coach_followups.kind_of("Adjust this week") == "adjust_week"
          and coach_followups.kind_of("이번 주를 조정해 주세요", "adjust_week") == "adjust_week"
          and coach_followups.kind_of("Adjust this week", "tomorrow") is None
          and coach_followups.kind_of("adjust this week please") is None)
    check("the event carries the kind only", coach_followups.event("tomorrow") == {"kind": "tomorrow"})


# -- 2. how a run felt ------------------------------------------------------------------------------------

def feel_checks() -> None:
    who = "fingerprint-feel"
    kept = run_feel.save(who, "910000009", "hard", "  left calf   tight from 5 km ")
    check("a feel is kept with its line tidied onto one line",
          kept == {"activity_id": 910000009, "level": "hard", "note": "left calf tight from 5 km"}, str(kept))
    check("and read back", run_feel.get(who, 910000009) == kept)
    with sqlite3.connect(os.environ["GARMIN_MCP_DB"]) as conn:
        raw = conn.execute("SELECT note_enc FROM run_feel WHERE person = ?", (who,)).fetchone()[0]
    check("the line is encrypted at rest", b"calf" not in bytes(raw))
    again = run_feel.save(who, 910000009, "ok")
    check("a second save replaces the first, line and all", again["note"] is None and run_feel.get(who, 910000009)["level"] == "ok")
    for bad, code in ((("910000009", "meh"), "level"), (("910000009", "hard", "x" * 141), "too_long"),
                      (("abc", "easy"), "activity"), ((True, "easy"), "activity")):
        try:
            run_feel.save(who, *bad)
            check(f"refused: {code}", False, "kept")
        except run_feel.FeelError as exc:
            check(f"refused: {code}", exc.code == code, exc.code)
    check("140 characters is fine", run_feel.save(who, 910000010, "very_hard", "y" * 140)["note"] == "y" * 140)
    check("the review line says the level and the runner's words",
          run_feel.line({"level": "very_hard", "note": "legs heavy"}) == "Runner's feel: very hard. Note, in their words: legs heavy"
          and run_feel.line(None) == "")
    check("the event is the level, whether there was a line and where, never the line",
          run_feel.event({"level": "hard", "note": "calf"}, "run") == {"level": "hard", "has_note": True, "where": "run"})
    store.forget_chat(who)
    check("deleted with the account (forget_chat)", run_feel.get(who, 910000009) is None and store.run_feels(who, [910000010]) == {})


# -- 3. one change a review may offer ----------------------------------------------------------------------

def _s(day: str, name: str, type_: str, status: str = "ahead", km: float = 8, sid: int = 0) -> dict:
    return {"date": day, "name": name, "type": type_, "kind": "run", "status": status, "planned_km": km,
            "schedule_id": sid or int(day.replace("-", ""))}


def _plan(sessions: list[dict], starts: str = "2026-11-23") -> dict:
    return {"source": "plan", "weeks": [{"starts": starts, "week": 3, "sessions": sessions, "planned_km": 40, "run_km": 0}]}


def _new_day_notes(before: dict, after: dict, today: date) -> set:
    def notes(p: dict) -> set:
        return {(n["rule"], n.get("date")) for n in plan_checks.check_answer(p, today) if n["rule"] in coach_offers.DAY_RULES}
    return notes(after) - notes(before)


def offer_checks() -> None:
    today = date(2026, 11, 23)   # a Monday
    crowded = _plan([_s("2026-11-24", "Intervals 5 x 1 km", "intervals"), _s("2026-11-25", "Easy 8 km", "easy"),
                     _s("2026-11-27", "Tempo 3 x 2 km", "threshold"), _s("2026-11-29", "Long run 16 km", "long", km=16)])
    found = coach_offers.candidates(crowded, today)
    check("no free day keeps the rules (Thu sits before Friday's tempo, Sat before Sunday's long run): only taking it off",
          [c["tool"] for c in found] == ["unschedule_workout"] and found[0]["args"]["date"] == "2026-11-24", str(found))
    check("moving Tuesday's intervals beside Friday's tempo is refused",
          coach_offers.check("move_session", {"date": "2026-11-24", "to": "2026-11-26"}, crowded, today) is not None)
    check("next to the long run is refused",
          coach_offers.check("move_session", {"date": "2026-11-24", "to": "2026-11-28"}, crowded, today) is not None)
    roomy = _plan([_s("2026-11-24", "Intervals 5 x 1 km", "intervals"), _s("2026-11-25", "Easy 8 km", "easy"),
                   _s("2026-11-29", "Long run 16 km", "long", km=16)])
    found = coach_offers.candidates(roomy, today)
    check("with room, the first offer is a move to the first free day that keeps the rules",
          found and found[0]["tool"] == "move_session" and found[0]["args"] == {"date": "2026-11-24", "to": "2026-11-26",
                                                                                 "schedule_id": 20261124}, str(found))
    for c in found:
        if c["tool"] == "move_session":
            after = coach_offers._moved(roomy, coach_offers._find(roomy, c["args"]["date"]), date.fromisoformat(c["args"]["to"]))
            check(f"{c['text']}: no new note from plan_checks' day rules", not _new_day_notes(roomy, after, today))
    check("at most two offers", len(found) <= coach_offers.LIMIT)
    check("into the past is refused", coach_offers.check("move_session", {"date": "2026-11-24", "to": "2026-11-22"}, roomy, today))
    check("out of its week is refused", coach_offers.check("move_session", {"date": "2026-11-24", "to": "2026-12-01"}, roomy, today))
    done = _plan([_s("2026-11-24", "Intervals 5 x 1 km", "intervals", status="done"), _s("2026-11-25", "Easy 8 km", "easy")])
    check("a done session is never moved or taken off",
          "already done" in (coach_offers.check("move_session", {"date": "2026-11-24", "to": "2026-11-26"}, done, today) or "")
          and "already done" in (coach_offers.check("unschedule_workout", {"date": "2026-11-24"}, done, today) or ""))
    check("and never offered", coach_offers.candidates(done, today) == [])
    raced = _plan([_s("2026-11-24", "Easy 6 km", "easy"), _s("2026-11-26", "City 10K", "race", km=10),
                   _s("2026-11-27", "Easy 5 km", "easy")])
    check("a race is never moved or taken off",
          "Races are never" in (coach_offers.check("move_session", {"date": "2026-11-26", "to": "2026-11-28"}, raced, today) or "")
          and "Races are never" in (coach_offers.check("unschedule_workout", {"date": "2026-11-26"}, raced, today) or ""))
    after_race = _plan([_s("2026-11-24", "City 10K", "race", km=10), _s("2026-11-25", "Easy 6 km", "easy"),
                        _s("2026-11-28", "Tempo 3 x 2 km", "threshold")])
    check("nothing hard in the two days after a race",
          coach_offers.check("move_session", {"date": "2026-11-28", "to": "2026-11-26"}, after_race, today) is not None
          and coach_offers.check("move_session", {"date": "2026-11-28", "to": "2026-11-27"}, after_race, today) is None)
    check("a session not on the plan is refused", coach_offers.check("move_session", {"date": "2026-11-30", "to": "2026-12-01"}, roomy, today))
    check("no plan, no change", coach_offers.check("move_session", {"date": "x", "to": "y"}, {"error": "x"}, today) is not None)
    check("an empty list tells the model to propose none", "propose no change" in coach_offers.prompt([]))
    check("a list tells it to propose ONE, only from the list", "ONE of these" in coach_offers.prompt(found)
          and "call the move_session tool with date = 2026-11-24; to = 2026-11-26" in coach_offers.prompt(found)
          and "never write a tool name" in coach_offers.prompt(found))


def leak_checks() -> None:
    """Dec 18 live eval: a reply wrote the tool call out as text. The reply guard cuts it."""
    from garmin_mcp import reply_guard
    leaked = '"<br>", "unschedule_workout", {"date":"2026-11-21","schedule_id":"770000005"}\n'
    check("a line that is only a tool call is dropped", reply_guard.scrub_leak(leaked) == ("\n", True))
    check("a tool name inside a sentence is cut, the sentence kept",
          reply_guard.scrub_leak("Ease Saturday to an easy run (unschedule_workout).\n") == ("Ease Saturday to an easy run.\n", True))
    for plain in ("Your easy run averaged 5:40/km, which is right. ", "A 10-20 km week with 3 runs.", "토요일은 쉬운 달리기로 바꿔요."):
        check(f"plain text is left alone: {plain[:24]}", reply_guard.scrub_leak(plain) == (plain, False))
    g = reply_guard.StreamGuard()
    out = g.feed("Good run. " + leaked + "Rest tomorrow. ") + g.flush()
    check("the stream guard cuts it and flags it", out == "Good run. \nRest tomorrow. " and g.leaked, out)


# -- 4. the weekly block ----------------------------------------------------------------------------------

def week_checks() -> None:
    fx = json.loads((ROOT / "tests/fixtures/coach_review/fast_first_rep.json").read_text())
    plan, readiness = fx["tools"]["get_plan"], fx["tools"]["get_readiness"]
    sunday = date(2026, 11, 29)
    check("Sunday reviews the week ending today, Monday the week just gone, other days this week so far",
          coach_week.which_week(sunday) == (date(2026, 11, 23), True)
          and coach_week.which_week(date(2026, 11, 30)) == (date(2026, 11, 23), True)
          and coach_week.which_week(date(2026, 11, 26)) == (date(2026, 11, 23), False))
    feels = {910000009: {"level": "hard", "note": "calf tight"}}
    block = coach_week.build(plan, readiness, sunday, feels=feels)
    print("    " + block.replace("\n", "\n    "))
    check("the block names the week and its sessions planned against done",
          block.startswith("The week to review (Mon 23 Nov to Sun 29 Nov") and "Sessions: 1 of 4 planned done" in block, block)
    check("key sessions, with the runner's feel", "Intervals 5 × 1 km (intervals): done" in block
          and "Runner's feel: hard. Note, in their words: calf tight" in block, block)
    check("distance against planned", "Distance: 9.9 km run of 43.5 km planned." in block, block)
    trend = next(line for line in block.splitlines() if line.startswith("Readiness trend"))
    check("readiness trend in words, no numbers", not any(ch.isdigit() for ch in trend) and "HRV in line with its weekly average" in trend, trend)
    check("what's next by day and kind", "Next week: Tue easy run, Thu intervals." in block, block)
    mid = coach_week.build(plan, readiness, date(2026, 11, 25))
    check("mid-week: so far, and what's still to come this week", ", so far;" in mid and "Still to come this week:" in mid, mid)
    miles = share.miles_text(block)
    check("in miles for a miles runner", "mi run of" in miles and " km" not in miles.split("Distance:")[1].split("\n")[0], miles)
    check("no plan, no block", coach_week.build({"error": "x"}, readiness, sunday) == "" and coach_week.build({"weeks": []}, None, sunday) == "")
    check("the chip and the typed ask are a weekly review; next week's plan is not",
          coach_week.detect("x", "review_week") and coach_week.detect("Can you review my week?")
          and coach_week.detect("Recap my training week") and not coach_week.detect("What's my plan for next week?")
          and not coach_week.detect("How did this week go?")
          and not coach_week.detect("How was my run?"))
    check("the runs in that week, for their feel", coach_week.activity_ids(plan, sunday) == [910000009])
    check("the answer shape keeps the run review's number budget", "at most five numbers" in coach_week.PROMPT
          and "90 to 140 words" in coach_week.PROMPT)


# -- 5. through the API ------------------------------------------------------------------------------------

def api_checks() -> None:
    client = TestClient(hosted.build_app(), base_url="http://localhost")
    token, bart = person("bart@example.com")
    who = store.email_fingerprint("bart@example.com")
    today = chat_pilot._today()
    week_day = today.weekday() in coach_followups.WEEK_DAYS

    use_script([{"tools": [("get_plan", {})]}, {"text": "Tuesday is intervals, Thursday easy. CHIPREPLYONE"}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "What's on my plan this week?"})
    done = [d for e, d in events(r.text) if e == "done"]
    chips = done[0].get("followups") if done else None
    want = coach_followups.for_day(coach_followups.choose("plan"), today)
    check("a plan answer ends with its chips, worked out by rule", chips and [c["kind"] for c in chips] == want, str(done))
    use_script([{"text": "Easy 8 km tomorrow. CHIPREPLYTWO"}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "What should I do tomorrow?", "starter": True,
                                                               "followup": "tomorrow"})
    done = [d for e, d in events(r.text) if e == "done"][0]
    check("a tapped chip isn't offered straight after", "tomorrow" not in [c["kind"] for c in done.get("followups") or []], str(done))
    tapped = posted("coach_followup_tapped")
    check("coach_followup_tapped says the kind only", tapped and tapped[-1]["properties"] == {"kind": "tomorrow"},
          str(tapped[-1:]))
    sent = posted("coach_message_sent")[-1]["properties"]
    check("and the message is counted as a follow-up, like any message", sent.get("source") == "followup", str(sent))
    start = int(time.time()) - 3600
    check("the daily limit counts it like a typed message", store.chat_sent_since(who, start) == 2)
    opened = client.get("/app/api/chat", headers=bart).json()
    replies = [m for m in opened["messages"] if m["role"] == "assistant"]
    check("on reopen, only the latest reply has chips",
          "followups" in replies[-1] and all("followups" not in m for m in replies[:-1]), json.dumps(replies)[:400])
    check("the empty-conversation chips have Review my week only on a Sunday or Monday",
          ("Review my week" in opened["starters"]) == week_day)

    use_script([{"text": "never"}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "What should I do tomorrow? and more", "starter": True,
                                                               "followup": "tomorrow"})
    check("words that aren't a chip's aren't a follow-up", posted("coach_message_sent")[-1]["properties"].get("source") == "typed")

    # The weekly review: the week's block, and the gate on what it may offer.
    scripted = use_script([{"tools": [("move_session", {"date": "2020-01-06", "to": "2020-01-07"}),
                                      ("update_coach_notes", {"note": "Calf tight after intervals"})]},
                           {"text": "A steady week. WEEKLYREPLYMARK"}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "Review my week", "starter": True, "followup": "review_week"})
    opened_evt = posted("coach_weekly_review_opened")
    check("coach_weekly_review_opened is counted, with no text", opened_evt and set(opened_evt[-1]["properties"]) <= {"source", "applied"}
          and opened_evt[-1]["properties"]["source"] == "chip", str(opened_evt[-1:]))
    applied = opened_evt[-1]["properties"].get("applied")
    if applied:
        check("the weekly block and its answer shape are in the prompt", "The week to review (" in scripted.system
              and coach_week.PROMPT in scripted.system and "Changes Daash checked" in scripted.system)
    results = scripted.results[0] if scripted.results else []
    moved = json.loads(results[0][1]) if results else {}
    check("in a review, a move that isn't on the plan Daash read is refused", "error" in moved and results[0][2], str(results))
    note = json.loads(results[1][1]) if len(results) > 1 else {}
    check("a note is still offered on its Save card", note.get("status") == "proposed", str(note))
    check("no change offered, so no coach_change_offered", not posted("coach_change_offered"))
    done = [d for e, d in events(r.text) if e == "done"][0]
    check("no Review my week straight after the weekly review",
          "review_week" not in [c["kind"] for c in done.get("followups") or []], str(done))

    # How a run felt, from the run screen.
    r = client.post("/app/api/chat/feel", headers=bart, json={"activity_id": 910000009, "level": "hard",
                                                               "note": "left calf tight FEELNOTEMARK", "where": "run"})
    check("the run screen keeps how it felt", r.status_code == 200 and r.json()["feel"]["level"] == "hard", r.text)
    got = client.get("/app/api/chat/feel?activity_id=910000009", headers=bart).json()
    check("and reads it back with the levels the app offers",
          got["feel"] == {"activity_id": 910000009, "level": "hard", "note": "left calf tight FEELNOTEMARK"}
          and got["levels"] == ["easy", "ok", "hard", "very_hard"] and got["note_max"] == 140, str(got))
    bad = client.post("/app/api/chat/feel", headers=bart, json={"activity_id": 910000009, "level": "hard", "note": "z" * 141})
    check("a line over 140 characters is refused with its code", bad.status_code == 400 and bad.json()["code"] == "too_long")
    check("signed out, 401 like every app route", client.post("/app/api/chat/feel", json={}).status_code == 401)
    saved = posted("coach_feel_saved")
    check("coach_feel_saved: level, has_note and where only", saved and saved[-1]["properties"] == {"level": "hard", "has_note": True,
                                                                                                   "where": "run"}, str(saved[-1:]))
    check("the feel is in the next prompt's context", "FEELNOTEMARK" in chat_pilot.run_feel.line(run_feel.get(who, 910000009)))

    # Nothing anyone typed, tapped, noted or was told reaches PostHog.
    dump = json.dumps(SENT)
    for marker in ("FEELNOTEMARK", "calf", "WEEKLYREPLYMARK", "CHIPREPLYONE", "CHIPREPLYTWO", "What should I do tomorrow",
                   "Review my week", "Calf tight", "내일"):
        check(f"PostHog never sees: {marker}", marker not in dump)
    for name in ("coach_followup_tapped", "coach_feel_saved", "coach_weekly_review_opened", "coach_change_offered"):
        for e in posted(name):
            check(f"{name}: small categorical values only",
                  all(isinstance(v, (bool, int)) or (isinstance(v, str) and len(v) <= 24) for v in e["properties"].values()
                      if v is not None and not str(v).startswith("$")), str(e["properties"]))

    # Deleting the account takes the feel with it.
    store.forget_chat(who, token)
    check("deleting the account deletes how runs felt", run_feel.get(who, 910000009) is None)


def offer_turn_checks() -> None:
    """A review turn: one offer from the checked list goes out as a normal pending card; a second is refused."""
    client = TestClient(hosted.build_app(), base_url="http://localhost")
    _, tom = person("tom@example.com")
    real_offering = chat_pilot.Turn._offering
    real_check = coach_offers.check
    chat_pilot.Turn._offering = lambda self: True
    coach_offers.check = lambda name, args, plan, today: None
    try:
        scripted = use_script([{"tools": [("unschedule_workout", {"date": "2099-01-06"}),
                                          ("unschedule_workout", {"date": "2099-01-07"})]},
                               {"text": "I'd ease Tuesday. Proposed."}])
        r = client.post("/app/api/chat/send", headers=tom, json={"text": "Am I recovered enough for a hard session today?",
                                                                  "starter": True})
    finally:
        chat_pilot.Turn._offering = real_offering
        coach_offers.check = real_check
    pend = [d for e, d in events(r.text) if e == "pending"]
    results = scripted.results[0] if scripted.results else []
    check("the first offer is a normal pending card (the Confirm path)", len(pend) == 1 and pend[0]["tool"] == "unschedule_workout",
          str(pend))
    check("a second change in the same review is refused", len(results) == 2 and results[1][2]
          and "One change per review" in results[1][1], str(results))
    offered = posted("coach_change_offered")
    check("coach_change_offered says where from and which tool", offered and offered[-1]["properties"] == {"source": "readiness",
                                                                                                         "tool": "unschedule_workout"},
          str(offered[-1:]))
    check("the readiness starter gets the checked list in its prompt", "Changes Daash checked" in scripted.system)


def review_prompt_checks() -> None:
    check("the run review now proposes one checked change, still confirmed on a card",
          "Daash's checked list below" in coach_review.RUN_REVIEW_PROMPT
          and "waits on a card for the runner to confirm" in coach_review.RUN_REVIEW_PROMPT)
    check("the feel prompt keeps the pain rule: a physio only, how bad and since when, no treatment, no diagnosis",
          "a physio is the person" in run_feel.PROMPT and "never a GP" in run_feel.PROMPT and "no treatment advice" in run_feel.PROMPT
          and "out of ten" in run_feel.PROMPT
          and "never diagnose" in run_feel.PROMPT)
    check("and so do the run review and the weekly review: pain is a physio's, never a GP's",
          all("a physio is the person" in p and "out of ten" in p and "GP" not in p for p in (coach_review.RUN_REVIEW_PROMPT, coach_week.PROMPT)))


def main() -> int:
    leak_checks()
    store.init_db()
    chip_checks()
    feel_checks()
    offer_checks()
    week_checks()
    review_prompt_checks()
    api_checks()
    offer_turn_checks()
    print(f"\n{len(failures)} failure(s)" if failures else "\nall passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
