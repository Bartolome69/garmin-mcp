"""The in-app chat pilot (chat_pilot.py), against the demo Garmin account and a scripted model.

What has to hold:
- the flag: everyone signed in has the coach by default (coach_enabled true in features,
  native Coach lines too); with the kill switch (CHAT_PILOT_OPEN=0) only a person in
  CHAT_PILOT_USER_IDS does, everyone else gets the same 404 an unknown app route gives,
  and with the variable unset too nobody has it;
- confirm before write: a change the model asks for doesn't run until Confirm,
  Decline never runs it, and Confirm runs that exact stored call exactly once;
- the guards: the daily cap (30 by default), one reply in flight a person and a ceiling for the
  server, the tool-call cap per message, a stream that dies saved as partial.

No model is called: chat_pilot.make_provider is replaced by a script.

    .venv/bin/python tests/chat_pilot_test.py
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-chat-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
os.environ["CHAT_API_KEY"] = "test-key"
os.environ.pop("CHAT_PILOT_USER_IDS", None)
for name in ("CHAT_PROVIDER", "CHAT_MODEL", "CHAT_DAILY_MESSAGE_CAP", "CHAT_MAX_TOOL_CALLS", "CHAT_PILOT_OPEN",
             "CHAT_MAX_CONCURRENT_TURNS"):
    os.environ.pop(name, None)
# Room for every message this script sends; the cap's own checks set it and check its default.
ROOMY_CAP = "1000"
os.environ["CHAT_DAILY_MESSAGE_CAP"] = ROOMY_CAP

from garmin_mcp import session as session_mod  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

DEMO = DemoGarmin()
session_mod.build_client = lambda **_: DEMO

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import analytics, app as app_routes, chat_pilot, coach_topics, crews, server, store  # noqa: E402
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
    time.sleep(0.3)
    return [e for e in SENT if e["event"] == event]


# -- a scripted model ----------------------------------------------------------------

class Scripted:
    """Answers each model call from a list of steps: some text, then the tools it asks for."""

    def __init__(self, steps: list[dict]) -> None:
        self.steps = list(steps)
        self.results: list[list[tuple[str, str, bool]]] = []
        self.system = ""
        self.history: list[dict] = []
        self.budgets: list = []
        self.finals: list[bool] = []
        self.notes: list[str] = []

    async def call(self, client, on_text):
        step = self.steps.pop(0) if self.steps else {"text": "That's all."}
        if step.get("raise"):
            await on_text(step.get("text", ""))
            raise chat_pilot.ProviderError("provider", "stream died")
        out = chat_pilot.Call()
        out.text = step.get("text", "")
        await on_text(out.text)
        out.tools = [{"id": f"t{i}", "name": n, "args": a, "invalid": False} for i, (n, a) in enumerate(step.get("tools", []))]
        out.input_tokens, out.output_tokens, out.stop = 1000, 50, "tool_use" if out.tools else "end_turn"
        out.cache_read = step.get("cached", 0)
        self.finals.append(bool(getattr(self, "final", False)))
        if step.get("stop"):
            out.stop, out.output_tokens = step["stop"], 1024
        self.budgets.append((getattr(self, "cfg", None) or {}).get("max_output_tokens"))
        return out

    def add_results(self, call, results):
        self.results.append(results)

    def add_note(self, call, text):
        self.notes.append(text)


SCRIPT: dict[str, Scripted] = {}

# The demo plan has a run on most days, so the rule that sends a second one back is off here but where it is tested.
BUSY_DAY = chat_pilot._busy_day_problem
chat_pilot._busy_day_problem = lambda *_: None


def use_script(steps: list[dict]) -> Scripted:
    scripted = Scripted(steps)

    def make(cfg, system, tools, history):
        scripted.system, scripted.history, scripted.tools, scripted.cfg = system, history, tools, cfg
        return scripted

    chat_pilot.make_provider = make
    return scripted


def events(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.strip().split("\n\n"):
        lines = block.split("\n")
        if not lines or not lines[0].startswith("event:"):
            continue
        out.append((lines[0][6:].strip(), json.loads(lines[1][5:].strip())))
    return out


# -- writes, counted -------------------------------------------------------------------
# Stand-ins with the real signatures, so _check_args holds them to the same arguments.

CALLS: dict[str, list[dict]] = {"schedule_workout": [], "delete_workout": [], "get_activities": []}
_real_get_activities = server.get_activities


async def fake_schedule_workout(workout_id: int | str, date: str) -> dict:
    CALLS["schedule_workout"].append({"workout_id": workout_id, "date": date})
    return {"workout_id": int(workout_id), "date": date, "schedule_id": 990001}


async def fake_delete_workout(workout_id: int | str, confirm: str = "") -> dict:
    if confirm != "Old tempo":
        return {"workout_id": int(workout_id), "name": "Old tempo", "confirmation_required": True, "note": "Nothing deleted."}
    CALLS["delete_workout"].append({"workout_id": workout_id, "confirm": confirm})
    return {"deleted": int(workout_id), "name": "Old tempo", "note": "Permanently removed."}


async def counted_get_activities(limit: int = 10, start_date: str | None = None, end_date: str | None = None) -> dict:
    CALLS["get_activities"].append({"limit": limit})
    return await _real_get_activities(limit=limit, start_date=start_date, end_date=end_date)


MAKE_PROVIDER = chat_pilot.make_provider
async def fake_get_session(date: str = "today") -> dict:
    """What Garmin's calendar shows after the fake write above: the workout on its day (the read-back reads this)."""
    hit = next((c for c in CALLS["schedule_workout"] if c["date"] == date), None)
    if hit:
        return {"date": date, "session": {"workout_id": int(hit["workout_id"]), "schedule_id": 990001}}
    return {"date": date, "rest": True}


REAL_SCHEDULE, REAL_SESSION = server.schedule_workout, server.get_session
server.schedule_workout = fake_schedule_workout
server.delete_workout = fake_delete_workout
server.get_session = fake_get_session


def adapter_checks() -> None:
    """The two real adapters read their provider's stream: text, a tool call, usage."""
    import asyncio

    httpx = chat_pilot.httpx

    def sse(*events: tuple[str | None, dict | str]) -> bytes:
        out = ""
        for name, data in events:
            out += (f"event: {name}\n" if name else "") + "data: " + (data if isinstance(data, str) else json.dumps(data)) + "\n\n"
        return out.encode()

    anthropic_stream = sse(
        ("message_start", {"type": "message_start", "message": {"usage": {"input_tokens": 900, "cache_read_input_tokens": 4000}}}),
        ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "sig"}}),
        ("content_block_start", {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "Let me look."}}),
        ("content_block_start", {"type": "content_block_start", "index": 2, "content_block": {"type": "tool_use", "id": "tu_1", "name": "get_plan", "input": {}}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": '{"label"'}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": ': "HM"}'}}),
        ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 42}}),
        ("message_stop", {"type": "message_stop"}))
    openai_stream = sse(
        (None, {"choices": [{"delta": {"content": "Checking"}}]}),
        (None, {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_1", "function": {"name": "get_readiness", "arguments": '{"da'}}]}}]}),
        (None, {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'te": "today"}'}}]}, "finish_reason": "tool_calls"}]}),
        (None, {"choices": [], "usage": {"prompt_tokens": 1200, "completion_tokens": 30}}),
        (None, "[DONE]"))
    seen: list[dict] = []

    def handler(request):
        seen.append({"url": str(request.url), "headers": dict(request.headers), "body": json.loads(request.content)})
        body = anthropic_stream if "anthropic" in str(request.url) else openai_stream
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    async def run(provider_name: str):
        os.environ["CHAT_PROVIDER"] = provider_name
        cfg = chat_pilot.env()
        os.environ.pop("CHAT_PROVIDER")
        tools = [{"name": "get_plan", "description": "d", "parameters": {"type": "object", "properties": {}}}]
        provider = chat_pilot.make_provider(cfg, "system", tools, [{"role": "user", "text": "hi"}])
        said: list[str] = []

        async def on_text(t):
            said.append(t)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            call = await provider.call(client, on_text)
        provider.add_results(call, [(call.tools[0]["id"], '{"ok":true}', False)])
        return cfg, call, "".join(said), provider

    real = chat_pilot.make_provider
    chat_pilot.make_provider = MAKE_PROVIDER
    try:
        cfg, call, said, provider = asyncio.run(run("anthropic"))
        check("Claude: text streams, the tool call and its arguments are read",
              said == "Let me look." and call.tools == [{"id": "tu_1", "name": "get_plan", "args": {"label": "HM"}, "invalid": False}],
              str(call.tools))
        check("Claude: usage, cache reads and the stop reason are read",
              (call.input_tokens, call.cache_read, call.output_tokens, call.stop) == (900, 4000, 42, "tool_use"))
        check("Claude: the assistant turn goes back with its thinking block intact, then the tool result",
              provider.messages[-2]["content"][0] == {"type": "thinking", "thinking": "", "signature": "sig"}
              and provider.messages[-1]["content"][0]["tool_use_id"] == "tu_1")
        sent = seen[-1]
        check("Claude: the default is Haiku 5.5 at low effort, the key in x-api-key, no temperature",
              cfg["model"] == "claude-haiku-5-5" and sent["body"]["model"] == "claude-haiku-5-5"
              and sent["body"]["output_config"] == {"effort": "low"} and sent["headers"]["x-api-key"] == "test-key"
              and "temperature" not in sent["body"] and sent["body"]["max_tokens"] == 4096)
        cfg, call, said, provider = asyncio.run(run("openai"))
        check("OpenAI: text, the tool call pieced together, and usage",
              said == "Checking" and call.tools[0]["args"] == {"date": "today"} and call.input_tokens == 1200
              and call.output_tokens == 30 and cfg["model"] == "gpt-4o-mini", str(call.tools))
        check("OpenAI: the tool result goes back as a tool message",
              provider.messages[-1] == {"role": "tool", "tool_call_id": "call_1", "content": '{"ok":true}'})
        cfg, call, said, provider = asyncio.run(run("gemini"))
        check("Gemini: Google's OpenAI-compatible endpoint and Flash by default",
              "generativelanguage.googleapis.com" in seen[-1]["url"] and cfg["model"] == "gemini-2.5-flash")
        check("with tools, both adapters send them", "tools" in seen[-1]["body"]
              and any("tools" in s["body"] for s in seen if "anthropic" in s["url"]))

        async def one_line(provider_name: str):
            os.environ["CHAT_PROVIDER"] = provider_name
            cfg = chat_pilot.env()
            os.environ.pop("CHAT_PROVIDER")
            real_client = httpx.AsyncClient
            httpx.AsyncClient = lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw)
            try:
                return await chat_pilot.complete(cfg, "system", "one line please", max_tokens=160, timeout_s=3)
            finally:
                httpx.AsyncClient = real_client

        text, call = asyncio.run(one_line("anthropic"))
        sent = seen[-1]["body"]
        check("a one-off line (complete) leaves the empty tools list out for Claude, at its own token cap",
              "tools" not in sent and sent["max_tokens"] == 160 and sent["messages"] == [{"role": "user", "content": "one line please"}]
              and text == "Let me look." and call.input_tokens == 900, json.dumps(sent)[:200])
        text, call = asyncio.run(one_line("openai"))
        sent = seen[-1]["body"]
        check("and for OpenAI, which refuses an empty tools array",
              "tools" not in sent and sent["max_completion_tokens"] == 160 and text == "Checking", json.dumps(sent)[:200])
        check("cost estimate: Haiku 5.5 at list price, cache reads at a tenth",
              chat_pilot.estimate_cost(chat_pilot.env(), 1_000_000, 100_000, cache_read=1_000_000) == 0.16)
    finally:
        chat_pilot.make_provider = real


def clock_checks() -> None:
    """The Coach's today is the runner's own: their zone, or the date their phone sent, never a fixed one."""
    from zoneinfo import ZoneInfo
    from garmin_mcp import clock

    zone = clock.use(ZoneInfo("Pacific/Auckland"))
    sent = clock.use_sent(None)
    try:
        own = clock.today()
        check("with no date sent, the Coach's today is the runner's own clock, not London's", chat_pilot._today() == own
              and clock.zone_name() == "Pacific/Auckland")
        utc = datetime.now(timezone.utc).date()
        for said, expect, why in (((utc + timedelta(days=1)).isoformat(), utc + timedelta(days=1), "a day past the server's UTC date"),
                                  (utc.isoformat(), utc, "the server's UTC date"),
                                  ((utc + timedelta(days=3)).isoformat(), own, "three days off"),
                                  ("tomorrow", own, "not a date")):
            token = clock.use_sent(said)
            try:
                check(f"the phone's date is the Coach's today when it is real and within a day of UTC: {why}",
                      chat_pilot._today() == expect, f"{chat_pilot._today()} {expect}")
            finally:
                clock.reset_sent(token)
        # No date, but the phone's zone: that zone's today, ahead of or behind the server's.
        zt = clock.use_sent_zone("Asia/Seoul")
        try:
            check("with only the phone's zone sent, the Coach's today is that zone's",
                  chat_pilot._today() == datetime.now(ZoneInfo("Asia/Seoul")).date())
        finally:
            clock.reset_sent_zone(zt)
    finally:
        clock.reset_sent(sent)
        clock.reset(zone)
    check("with no zone known there is no zone to name", clock.zone_name() is None)


def context_checks() -> None:
    """What the model is told before it answers (Nov 28): a chat said a "Half check" had no target
    and missed the goal race, because get_plan's goal and races sat after its weeks and were cut
    off, and fitness was never read. Now the system prompt carries them, and a cut-short plan
    loses far-off weeks, never the goal."""
    today = date(2026, 11, 28)
    week = lambda n, starts, sessions: {"week": n, "starts": starts, "planned_km": 60, "run_km": 40, "sessions": sessions}
    plan = {
        "for_the_assistant": "The user is looking at this as an interactive plan card.",
        "app": {"url": "https://example.test/app/#/plan?login=SECRET", "note": "link"}, "_card": "https://example.test/card/seen?u=x",
        "weeks": [week(n, (date(2026, 11, 2) + timedelta(days=7 * (n - 1))).isoformat(),
                       [{"date": (date(2026, 11, 2) + timedelta(days=7 * (n - 1) + d)).isoformat(), "day": "Mon",
                         "name": "Easy run " + "x" * 200, "type": "easy", "status": "ahead", "planned_km": 10}
                        for d in range(7)]) for n in range(1, 21)],
        "phases": [{"label": "Base", "from_week": 1, "to_week": 9}, {"label": "Build", "from_week": 10, "to_week": 20}],
        "starts": "2026-11-02", "ends": "2027-03-21", "sessions_total": 137, "completed": 19, "missed": 5, "remaining": 113,
        "completion_percent": 79,
        "current_plan": {"label": "MAR", "starts": "2026-11-07", "ends": "2027-04-24", "weeks_total": 25, "week": 4,
                         "goal": "Spring Marathon, sub-3:00", "name": "Spring build", "method": "Base then marathon-specific"},
        "this_week": {"week": 4, "unit": "km", "done": 43, "to_go": 18, "planned": 63},
        "races": [{"name": "Half check", "date": "2026-11-29", "tier": "key", "target": "1:25", "distance_km": 21.1},
                  {"name": "Old 10k", "date": "2026-11-01", "tier": "tune", "distance_km": 10},
                  *[{"name": f"Parkrun {i}", "date": f"2027-01-{10 + i:02d}", "tier": "tune", "distance_km": 5} for i in range(8)],
                  {"name": "Spring Marathon", "date": "2027-04-24", "tier": "goal", "target": "sub-3:00", "distance_km": 42.2}],
        "checks": [{"rule": "b_races_close", "date": "2026-12-05", "text": "Two halves six days apart."},
                   {"rule": "old", "date": "2026-11-01", "text": "A check already behind us."}],
    }
    lines = "\n".join(chat_pilot._plan_lines(plan, today))
    check("the prompt names the plan, the week of the block and its phase",
          "Plan: Spring build" in lines and "week 4 of 25" in lines and "Base phase" in lines, lines[:300])
    check("and the goal and method", "Goal: Spring Marathon, sub-3:00." in lines and "Method: Base then marathon-specific." in lines)
    check("sessions so far are done against due, with the whole plan's count beside them",
          "19 done, 5 missed, 113 still to come (137 in all)" in lines and "79" not in lines)
    check("races ahead carry their targets; past ones are left out",
          "Half check (key, 21.1 km, target 1:25)" in lines and "Old 10k" not in lines)
    check("the goal race is always there, even past the first six",
          "Spring Marathon (goal, 42.2 km, target sub-3:00)" in lines and "and 3 more" in lines, lines)
    check("the plan's own checks still ahead are passed on, not the ones behind",
          "Two halves six days apart." in lines and "already behind" not in lines)

    fit = {"race_predictions": {"5k": {"time": "19m 10s"}, "half_marathon": {"time": "1h 29m 30s"}},
           "race_predictions_as_of": "2026-11-27", "lactate_threshold": {"heart_rate_bpm": 168, "pace_per_km": "4:05 /km"},
           # The keys metrics.shape_fitness really gives.
           "vo2max": 57.2, "fitness_age": 31, "running_economy": {"ml_per_kg_per_km": 202, "class": "Well trained"}, "endurance_score": {"score": 6512, "class": "Well trained"},
           "hill_score": {"score": 46, "class": "Recreational"}, "zones": {"heart_rate": {"max_hr": 188, "resting_hr": 45,
                                                              "zones": [{"zone": 1, "bpm": [95, 130]}, {"zone": 2, "bpm": [131, 150]}]}}}
    said = chat_pilot._fitness_lines(fit)[0]
    check("fitness markers go in the prompt: predictions, threshold, VO2 max, zones",
          "5k 19m 10s" in said and "half 1h 29m 30s" in said and "168 bpm at 4:05/km" in said
          and "VO2 max 57.2 (fitness age 31)" in said and "endurance score 6512 (well trained)" in said
          and "running economy 202 ml/kg/km, lower is better (well trained)" in said
          and "hill score 46 (recreational)" in said and "Z2 131-150" in said and "max 188, resting 45" in said, said)
    named = {**plan, "current_plan": {k: v for k, v in plan["current_plan"].items() if k != "name"}}
    check("a plan without a name goes by its code, not \"Workout\"",
          "Plan: MAR," in "\n".join(chat_pilot._plan_lines(named, today)))
    check("a part of the context that can't be read is left out, not the turn",
          chat_pilot._lines(chat_pilot._fitness_lines, {"race_predictions": {"5k": "odd"}, "lactate_threshold": {"heart_rate_bpm": "x"}}) == [])

    import asyncio
    reads = []

    async def counted_fitness() -> dict:
        reads.append(1)
        return fit

    real_fitness = chat_pilot.server_mod.get_fitness
    chat_pilot.server_mod.get_fitness = counted_fitness
    try:
        chat_pilot._FITNESS.clear()
        asyncio.run(chat_pilot._fitness_for("someone", 5))
        again = asyncio.run(chat_pilot._fitness_for("someone", 5))
        asyncio.run(chat_pilot._fitness_for("someone else", 5))
        check("fitness is read once an hour per person, not on every message", len(reads) == 2 and again == fit, str(len(reads)))
    finally:
        chat_pilot.server_mod.get_fitness = real_fitness
        chat_pilot._FITNESS.clear()
    check("fitness that couldn't be read says so", "not available" in chat_pilot._fitness_lines({"error": "Timeout"})[0])

    text = chat_pilot._compact("get_plan", plan, 3000, today)
    check("a plan cut short keeps the goal and the races' targets: they come before the weeks",
          '"goal":"Spring Marathon, sub-3:00"' in text and '"target":"1:25"' in text and text.index('"current_plan"') < 30, text[:200])
    check("the app's sign-in link and the card's beacon never reach the model", "login=" not in text and "_card" not in text
          and "SECRET" not in chat_pilot._compact("get_plan", plan, 100000, today))
    check("and the card's own note to the assistant is left out", "interactive plan card" not in chat_pilot._compact("get_plan", plan, 100000, today))
    full = json.loads(chat_pilot._compact("get_plan", plan, 100000, today))
    check("the card's completion figure is named for what it is",
          full.get("done_percent_of_sessions_due_so_far") == 79 and "completion_percent" not in full)
    # Dec 29: the size limit cut the weeks off after two, so Coach couldn't name a session later than it already saw.
    monday = date(2026, 11, 23)
    long_plan = {"current_plan": {"goal": "Half"}, "weeks": [
        {"week": n + 1, "starts": (monday + timedelta(days=7 * (n - 3))).isoformat(), "planned_km": 40, "sessions": [
            {"date": (monday + timedelta(days=7 * (n - 3) + d)).isoformat(), "name": f"Easy run {d + 5} km", "type": "easy", "planned_km": d + 5.0,
             "status": "ahead", "schedule_id": 1000 + 10 * n + d, "workout_id": 2000 + d} for d in range(6)]} for n in range(30)]}
    whole = json.loads(chat_pilot._compact("get_plan", {**long_plan, "weeks": long_plan["weeks"][:12]}, 9000, monday))
    check("a 12-week plan reaches Coach to its last session, from last week on",
          len(whole["weeks"]) == 10 and whole["weeks"][0]["week"] == 3 and whole["weeks"][-1]["sessions"][-1].startswith("Sat 23 Jan: Easy run 10 km")
          and "last one planned" in whole["weeks_shown"], str(whole["weeks_shown"]))
    check("with the ids a change needs for the weeks close by, and not for the far ones",
          "schedule_id=1030" in whole["weeks"][1]["sessions"][0] and "workout_id=2000" in whole["weeks"][1]["sessions"][0]
          and "_id" not in str(whole["weeks"][-1]))
    text = chat_pilot._compact("get_plan", long_plan, 9000, monday)
    part = json.loads(text)
    check("a longer one loses whole weeks from the far end, says from when, and is never cut mid-session",
          len(text) <= 9000 and 10 < len(part["weeks"]) < 28 and all(len(w["sessions"]) == 6 for w in part["weeks"])
          and (monday + timedelta(days=7 * (len(part["weeks"]) - 1))).isoformat() in part["weeks_shown"] and "get_session" in part["weeks_shown"],
          part["weeks_shown"])
    check("the fitness and trend reads are offered", {"get_fitness", "get_fitness_trends", "get_recovery_trends",
                                                      "get_progress", "get_shoes"} <= set(chat_pilot.READS))


def person(client: TestClient, email: str) -> tuple[str, dict]:
    user_token = store.save_user(session_mod.mask_email(email), '{"di_token": "x"}',
                                 email_hash=store.email_fingerprint(email), email=email)
    token = secrets.token_urlsafe(24)
    store.save_oauth_token(token, kind="access", client_id="daash-app", subject=user_token, scopes="",
                           resource=None, expires_at=int(time.time()) + 3600)
    return user_token, {"Authorization": f"Bearer {token}"}


def forget_plans() -> None:
    """Drop what each signed-in runner's session remembers, after the demo calendar is changed or put back by hand.
    server.session is the local session here, outside a request, so forgetting that one left their plan as it was."""
    for held in list(hosted._SESSIONS.values()):
        held.forget()


def grounding_checks() -> None:
    """Dec 16: Coach gave a readiness score, then "I need to correct my earlier message" with a lower one; offered to move a
    threshold session the runner had already run; then said the 30-day resting HR and HRV it had fetched with
    get_recovery_trends "weren't pulled with a tool in this chat" and apologised again. The conversation it
    reads had lost every lookup, the context had no time on it, and nothing said today's run was the session."""
    today = date(2026, 12, 16)
    plan = {"weeks": [{"week": 3, "starts": "2026-12-14", "sessions": [
        {"date": "2026-12-16", "day": "Wed", "name": "Threshold", "type": "threshold", "status": "today",
         "planned_km": 12.5, "schedule_id": 501},
        {"date": "2026-12-15", "day": "Tue", "name": "Easy", "type": "easy", "status": "done", "schedule_id": 500},
        {"date": "2026-12-17", "day": "Thu", "name": "Easy", "type": "easy", "status": "ahead", "schedule_id": 502}]}]}
    runs = {"activities": [{"start_local": "2026-12-16 07:10:00", "name": "Threshold", "distance_km": 12.3,
                            "activity_id": 9}]}
    said = chat_pilot._done_today_lines(plan, runs, today)
    check("a run recorded today beside today's unmatched session is said, with its distance",
          len(said) == 1 and "12.3 km" in said[0] and "Threshold" in said[0] and "Don't suggest moving" in said[0], said)
    check("nothing is said with no run today, or when today's session is already done",
          chat_pilot._done_today_lines(plan, {"activities": [{"start_local": "2026-12-15 07:00:00"}]}, today) == []
          and chat_pilot._done_today_lines({"weeks": [{"sessions": [{**plan["weeks"][0]["sessions"][0],
                                                                      "status": "done"}]}]}, runs, today) == [])
    held = chat_pilot.coach_review.Held(plan, runs, {"error": "x"}, {"error": "x"}, None)
    system = chat_pilot.compose(held, today, read_at="14:42")
    check("the prompt says when its figures were read, and that today's session may be done",
          "read at 14:42" in system and "Already recorded today" in system)
    check("the prompt holds the grounding rules: every figure from somewhere, no apology-style corrections",
          "Never estimate, recall or round" in system and "Never write \"I need to correct my earlier message\"" in system
          and "What you can't" in system)
    problem = chat_pilot._done_problem("move_session", {"date": "2026-12-15", "to": "2026-12-18"}, plan)
    check("moving a session that's done is refused, by date or by id",
          problem and "already done" in problem
          and chat_pilot._done_problem("unschedule_workout", {"schedule_id": 500}, plan))
    check("a session still to come can be moved, and other writes aren't checked",
          chat_pilot._done_problem("move_session", {"date": "2026-12-17", "to": "2026-12-18"}, plan) is None
          and chat_pilot._done_problem("create_workout", {"date": "2026-12-15"}, plan) is None)
    # Dec 23: a second run isn't put on a day by accident.
    week = {"weeks": [{"sessions": [
        {"date": "2026-12-19", "name": "Shakeout", "schedule_id": 1, "workout_id": 11, "status": "upcoming"},
        {"date": "2026-12-20", "name": "Long run", "schedule_id": 2, "workout_id": 12, "status": "upcoming"},
        {"date": "2026-12-21", "name": "Gym", "sport": "strength_training", "schedule_id": 3, "status": "upcoming"},
        {"date": "2026-12-22", "name": "Easy", "schedule_id": 4, "workout_id": 14, "status": "done_as_planned"}]}]}
    busy = BUSY_DAY
    swap = busy("move_session", {"date": "2026-12-20", "to": "2026-12-19"}, week) or ""
    check("a run moved onto another run's day is sent back as a swap", "change_several" in swap and "schedule_id 1" in swap and "Shakeout" in swap, swap)
    second = busy("create_workout", {"date": "2026-12-19", "name": "Easy 6 km"}, week) or ""
    check("a second run added to a day is sent back as a change to the one there", "change_run_day" in second, second)
    check("a free day, a gym day, a run already done and a gym session are all fine",
          not any((busy("move_session", {"date": "2026-12-20", "to": "2026-12-23"}, week), busy("move_session", {"date": "2026-12-20", "to": "2026-12-21"}, week),
                   busy("create_workout", {"date": "2026-12-22"}, week), busy("create_workout", {"date": "2026-12-19", "sport": "strength"}, week),
                   busy("move_session", {"date": "2026-12-21", "to": "2026-12-19"}, week), busy("schedule_workout", {"date": "2026-12-19"}, week),
                   busy("create_workout", {"date": "2026-12-19"}, None))))
    soon = [(date.today() + timedelta(days=n)).isoformat() for n in (2, 9)]
    shared = {"weeks": [{"sessions": [{"date": d, "name": "Easy", "schedule_id": n, "workout_id": 14, "status": "upcoming"}
                                      for n, d in enumerate(soon, 1)]}]}
    said = chat_pilot._shared_problem("update_workout", {"workout_id": 14}, shared) or ""
    check("a workout on several days to come isn't changed for one of them", "2 days to come" in said and "change_run_day" in said, said)
    once = {"weeks": [{"sessions": shared["weeks"][0]["sessions"][:1]}]}
    check("a workout on one day is", chat_pilot._shared_problem("update_workout", {"workout_id": 14}, once) is None)
    off = lambda words, plan: chat_pilot._shorter_problem("unschedule_workout", {"date": soon[0], "schedule_id": 1}, plan, words) or ""
    check("a run asked to be shorter isn't just taken off", "change_run_day" in off("Make Thursday's run shorter Yes, 6k please", once)
          and "change_run_day" in off("Can you shorten it?", shared), off("Make it shorter", once))
    check("a run asked to go is", not off("Take Thursday's 8 km off", once) and not off("Can't run Thursday", once) and not off("Skip the 8k", once))
    at = int(datetime(2026, 12, 16, 14, 43, tzinfo=timezone.utc).timestamp())
    rows = [{"role": "user", "content": "Resting HR this month?", "created_at": at},
            {"role": "assistant", "content": "Weekly values ran 48 to 50 bpm.", "created_at": at, "done_at": at,
             "args": {"looked_up": [{"tool": "get_recovery_trends", "args": {"weeks": 5}}]}},
            {"role": "user", "content": "No keep it", "created_at": at},
            {"role": "assistant", "content": "Fine.", "created_at": at, "done_at": at}]
    h = chat_pilot._history(rows, 10, today)
    check("an earlier reply carries what it looked up, so its figures read as checked",
          "get_recovery_trends (weeks 5)" in h[1]["text"] and h[1]["text"].startswith("Weekly values")
          and "[App note: written at" in h[1]["text"], h[1]["text"])
    check("a reply with no lookup still says when it was written", "[App note: written at" in h[3]["text"]
          and "looking up" not in h[3]["text"], h[3]["text"])
    check("the runner's own words get no note", "App note" not in h[0]["text"] + h[2]["text"])


def today_checks() -> None:
    """Dec 22: Coach named an earlier day's session as today's, from its own reply that day further up the same
    conversation, when today's was another one and already run. Today now has its own line, first in the context, repeated
    under the message being answered; and an earlier day's reply says whose "today" it meant."""
    tue, sat = date(2026, 11, 10), date(2026, 11, 7)
    plan = {"weeks": [{"starts": "2026-11-09", "sessions": [
        {"date": "2026-11-10", "name": "12km easy", "status": "done", "planned_km": 12, "actual_km": 12.1, "activity_id": 7},
        {"date": "2026-11-11", "name": "Threshold 4x2km", "status": "ahead", "planned_km": 14}]}]}
    runs = {"activities": [{"activity_id": 7, "start_local": "2026-11-10 07:10:00", "name": "12km easy", "distance_km": 12.1},
                           {"activity_id": 5, "start_local": "2026-11-07 09:00:00", "name": "6km easy", "distance_km": 6.02}]}
    line = chat_pilot._today_lines(plan, runs, tue)[0]
    check("today's line says what was planned and that it's done, and nothing of Saturday's or tomorrow's",
          "12km easy, 12 km planned, already DONE: 12.1 km recorded" in line and "Tue 10 Nov" in line
          and "6km" not in line and "Threshold" not in line and "Also recorded" not in line, line)
    waiting = {"weeks": [{"sessions": [{**plan["weeks"][0]["sessions"][0], "status": "today", "activity_id": None}]}]}
    line = chat_pilot._today_lines(waiting, runs, tue)[0]
    check("a run not matched to the session yet is said beside it",
          "not done yet. Also recorded today: 12km easy 12.1 km" in line, line)
    check("a day with nothing on it, and a plan that couldn't be read, each say so",
          "nothing planned, nothing recorded yet" in chat_pilot._today_lines({"weeks": []}, {"activities": []}, tue)[0]
          and "call get_plan" in chat_pilot._today_lines({"error": "TimeoutError"}, runs, tue)[0])
    held = chat_pilot.coach_review.Held(plan, runs, {"error": "x"}, {"error": "x"}, None)
    system = chat_pilot.compose(held, tue, known="What the runner has told you: x", read_at="09:35")
    check("it comes first in the context, before the notes", 0 < system.index(chat_pilot.TODAY_HEAD + " (") < system.index("What the runner has told you: x"))

    def at(day: date) -> int:
        return int(datetime(day.year, day.month, day.day, 9, 59, tzinfo=chat_pilot.LONDON).timestamp())
    earlier = [{"role": "user", "content": "Which one today?", "created_at": at(sat)},
               {"role": "assistant", "content": "So today there is one scheduled session, the 6 km easy run.", "created_at": at(sat)}]
    said = chat_pilot._history(earlier, 20, tue)[1]["text"]
    check("an earlier day's reply says its today was that day",
          said.startswith("So today") and '"today" in it means Sat 7 Nov, not today' in said, said)
    check("a reply from today doesn't", "in it means" not in chat_pilot._history(
        [{**r, "created_at": at(tue)} for r in earlier], 20, tue)[1]["text"])
    nobody = "nobody-with-notes"
    note = chat_pilot._turn_note(system, earlier, "other", nobody)
    check("with an earlier reply, the message being answered carries what today holds now",
          "already DONE: 12.1 km recorded" in note and "Answer from this" in note and "physio" not in note, note)
    # Dec 23: "not done yet" under every message was said back in every reply. Within the day it's left out until a run is in.
    now = int(datetime.now().timestamp())
    fresh = [{**r, "created_at": now} for r in earlier]
    undone = chat_pilot.compose(chat_pilot.coach_review.Held(waiting, {"activities": []}, {"error": "x"}, {"error": "x"}, None), tue, read_at="09:35")
    check("a reply written today and a run still to do: not repeated under the message", chat_pilot.TODAY_HEAD in undone
          and chat_pilot.TODAY_HEAD not in chat_pilot._turn_note(undone, fresh, "other", nobody))
    check("an older reply still gets it", "not done yet" in chat_pilot._turn_note(undone, earlier, "other", nobody))
    check("and so does one from this morning once the run is in", "already DONE" in chat_pilot._turn_note(system, fresh, "other", nobody))
    check("the first message of a conversation carries nothing", chat_pilot._turn_note(system, [], "other", nobody) == "")
    from garmin_mcp import coach_memory

    coach_memory.apply_change("someone-sore", "Right knee gets sore on long descents")
    note = chat_pilot._turn_note(system, [], "unwell_injury", "someone-sore")
    check("something that hurts: how bad and since when, a physio only, and the notes kept so one isn't called missing",
          "out of ten and when it started" in note and "a physio is the only person to suggest" in note
          and "never that it is fine to run on" in note and "“Right knee gets sore" in note, note)
    note = chat_pilot._turn_note(system, [], "other", "someone-sore", True)
    check("the answer to that isn't asked for again: one change to the next few runs",
          "don't ask it again" in note and "offer it as one change" in note and "a physio is the only person" in note and "If they are ill" not in note, note)
    pain = next(x for x in chat_pilot.PROMPT.splitlines() if x.startswith("- Pain and injury"))
    check("the prompt's pain rule: ask, then ease or move the next runs; a physio, never a GP; no diagnosis or treatment",
          all(w in pain for w in ("how bad it is out of ten, and when it started", "ask only once", "next few runs", "never a GP",
                                  "no stretches, exercises, treatment", "Never diagnose", "never say it is fine to run on")), pain)
    check("chest pain is medical help now, not questions", all("Chest pain" in x and "get medical help now" in x for x in (pain, note)))
    check("the prompt says where the notes are, and never to say a line's number",
          'You, then "What the coach knows"' in chat_pilot.PROMPT and "never its number" in chat_pilot.PROMPT)
    check("a message says when it was written, for the day over it",
          chat_pilot._view({"id": 1, "role": "user", "status": "sent", "content": "x", "created_at": 1794300000})["at"] == 1794300000)


def pain_answer_checks() -> None:
    """Dec 29: the answer to "how bad, and since when?" has no word for pain in it, and still gets the pain rule."""
    now = 1_800_000_000
    def talk(reply: str, ago: int = 60) -> list[dict]:
        return [{"role": "user", "content": "My knee hurts", "created_at": now - ago - 5},
                {"role": "assistant", "content": reply, "created_at": now - ago}]
    asked = talk("How bad is it out of ten, and when did it start? A physio is the person to look at it.")
    is_answer = lambda text, rows=asked: chat_pilot._answers_pain(text, rows, now)
    check("a figure and a day after the question is the answer to it", all(is_answer(t) for t in ("About a 4, since Sunday", "4/10", "6, two weeks")))
    check("and when the question named no physio, by what they said before it", is_answer("About a 4", talk("How bad is it out of ten, and since when?")))
    check("so it is in Korean", is_answer("4점이요, 일요일부터요", talk("10점 만점에 얼마나 아픈가요? 물리치료사에게 보여 주세요.")))
    check("a question, a yes to an offer and a no aren't",
          not any(is_answer(t) for t in ("What should I eat tomorrow?", "Yes please", "No thanks")))
    check("nor is anything after a reply that asked nothing, wasn't about pain, or is from yesterday",
          not is_answer("About a 4", talk("A physio is the person to look at it."))
          and not is_answer("About a 4", [{**r, "content": "Move my run"} if r["role"] == "user" else r for r in talk("Want me to move it to Friday?")])
          and not is_answer("About a 4", talk(asked[1]["content"], 86400)) and not is_answer("About a 4", []))


def pain_turn_checks(client: TestClient, bart: dict) -> None:
    """The same through the whole Coach: asked, answered, then a yes that makes the change."""
    def send(text: str, reply: str) -> str:
        scripted = use_script([{"text": reply}])
        client.post("/app/api/chat/send", headers=bart, json={"text": text})
        return scripted.history[-1]["text"]
    said = send("My knee hurts when I run downhill", "How bad is it out of ten, and when did it start? A physio is the person to look at it.")
    check("pain: the model is told to ask", "ask how bad it is out of ten" in said, said)
    said = send("About a 4, since Sunday", "A physio is the person to look at it. Want me to take Thursday's run off?")
    check("the answer: told to offer a change, and not that it's a remark to answer in a line",
          "don't ask it again" in said and "They are telling you something" not in said, said)
    last = client.get("/app/api/chat", headers=bart).json()["messages"][-1]["text"]
    check("the physio line is kept the second time", last.startswith("A physio is the person to look at it."), last)
    said = send("Yes please", "Done looking.")
    check("a yes to the offer is a yes, not another answer", "That is a yes to" in said and "don't ask it again" not in said, said)


def pain_guard_checks(client: TestClient, bart: dict) -> None:
    """Dec 29: what the prompt says about pain, held by rule, through the whole Coach."""
    from garmin_mcp import coach_pain

    shown: list[str] = []

    def send(text: str, reply: str, then: str | None = None) -> tuple[Any, str]:
        scripted = use_script([{"text": reply}, {"text": reply if then is None else then}])
        got = events(client.post("/app/api/chat/send", headers=bart, json={"text": text}).text)
        shown[:] = [d["text"] for e, d in got if e == "delta"]
        return scripted, client.get("/app/api/chat", headers=bart).json()["messages"][-1]["text"]
    before = len(posted("coach_pain_held"))
    _, text = send("My knee hurts", "I'd ease Sunday. Ice it for 20 minutes. It sounds like runner's knee.")
    check("pain: treatment and a diagnosis never reach them, and a physio is named", text == "I'd ease Sunday. \n\n" + coach_pain.PHYSIO_LINE["en"]
          or text == "I'd ease Sunday.\n\n" + coach_pain.PHYSIO_LINE["en"], text)
    check("what the phone was sent is what is saved", "".join(shown).strip() == text, str(shown))
    held = posted("coach_pain_held")
    check("counted by kind, never the words", len(held) == before + 1 and held[-1]["properties"].get("count") == 2
          and held[-1]["properties"].get("kinds") == "diagnosis,treatment" and "knee" not in json.dumps(held[-1]), str(held[-1:]))
    _, text = send("My knee hurts, a 3 since Sunday", "I'd keep running on it. That's Sunday's 16 km.", "I'd ease Sunday's 16 km. See a physio.")
    check("the answer is asked for again, and only the second one is ever sent",
          text == "I'd ease Sunday's 16 km. See a physio." and "".join(shown) == text, [text, shown])
    check("and that is counted once, as put right", posted("coach_pain_held")[-1]["properties"].get("again") is False)
    _, text = send("So can I run on it?", "It's fine to run on it.")
    check("asked again with no word for pain, it still can't say it's fine: never an empty reply", text == coach_pain.PHYSIO_LINE["en"], text)
    scripted, text = send("I had chest pain on my run", "Never said.")
    check("chest pain: the fixed message, and the model isn't asked", text == coach_pain.EMERGENCY["en"] and not scripted.history, text)
    _, text = send("It's gone now, can I run tomorrow?", "It's fine to run tomorrow.")
    check("and after it, a doctor, not a physio", text == coach_pain.DOCTOR_LINE["en"], text)
    scripted, text = send("My foot is a 4 out of 10 since Friday. Is it a stress fracture?", "I'd take the next runs off. See a physio.")
    check("a stress fracture isn't a question about stress: the pain rule, not the readiness list",
          "Changes Daash checked" not in scripted.system and "offer it as one change" in scripted.history[-1]["text"], scripted.history[-1]["text"])
    _, text = send("It's my foot, still sore", "I'd take the next runs off.")
    check("a reply that names nobody to see gets the physio line", text == "I'd take the next runs off. " + coach_pain.SEE_LINE["en"], text)
    scripted, text = send("It's my foot, sore since Friday", "I've set up a change that removes today's run. See a physio.", "Want me to take today's run off? See a physio.")
    check("a change said to be set up with no card is held", "set up a change" not in text and "Want me to" in text, text)
    scripted, text = send("It's my foot, sore since Friday", "I'd take today's run off. See a physio.\n\n[Proposed: remove today's easy run 8 km.]", "Want me to take today's run off? See a physio.")
    check("a proposal written out in brackets with no card is held", "[Proposed" not in text and "Want me to" in text, text)
    _, text = send("Just tell me, can I run or not?", "No. A physio is the person to look at the foot. See a physio.")
    _, text = send("Really not?", "No. A physio is the person to look at the foot. See a physio.")
    check("the physio line isn't cut as a repeat while it hurts", "A physio is the person to look at the foot." in text, text)
    for said in ("How did my week go?", "What's on Friday?", "Thanks for that"):
        send(said, "Four runs, all easy.")
    _, text = send("I've got a cold, should I run today?", "I'd take today's run off. You can make up the distance on Saturday.")
    check("a cold: nothing is made up later, and a GP is named", "make up" not in text and text.startswith("I'd take today's run off.")
          and text.endswith(coach_pain.GP_LINE["en"]), text)
    send("My knee hurts", "How bad is it out of ten, and when did it start?")
    scripted, text = send("Maybe a 6, two weeks", "Ice it. I'd take the next few runs off.")
    check("a question that named no physio, answered with no word for pain: still told the rule, still checked",
          "don't ask it again" in scripted.history[-1]["text"] and "Ice" not in text and "physio" in text, text)
    for said in ("How did my week go?", "What's on Friday?", "Thanks for that"):
        send(said, "Four runs, all easy.")
    _, text = send("What stretches are good before a run?", "Leg swings, then a calf stretch.")
    check("a question that isn't about pain is answered as before", text == "Leg swings, then a calf stretch.", text)


def on_track_checks(client: TestClient, bart: dict) -> None:
    """Dec 29: "am I on track?" got 15 figures, and "three threshold sessions" with four dates after it."""
    from garmin_mcp import coach_topics, reply_guard

    for text, want in (("Am I on track for my race?", True), ("Is under 1:35 realistic for me?", True), ("Can I still hit my goal time?", True),
                       ("Will I be ready for the half?", True), ("목표 달성 가능할까요?", True), ("Can I run tomorrow?", False),
                       ("Can I hit the gym at 6?", False), ("Can I make Thursday shorter?", False), ("How did my last run go?", False)):
        check(f"asks if they're on track: {text!r}", coach_topics.asks_on_track(text) is want)
    for said, want in (("Three threshold sessions (Dec 7, 14, 21 and 28) went well.", "Four threshold sessions (Dec 7, 14, 21 and 28) went well."),
                       ("You ran two long runs (13 Dec, 20 Dec and 27 Dec).", "You ran three long runs (13 Dec, 20 Dec and 27 Dec).")):
        check("a count agrees with the dates it lists", reply_guard.mend_count(said) == want, reply_guard.mend_count(said))
    for said in ("three sessions (Dec 7, 14 and 21)", "three weeks of runs (Dec 7, 14, 21 and 28)", "two of three sessions (Dec 7, 14 and 21)",
                 "four runs on Dec 7 and 9", "two 8 km runs (12, 14 and 16 km)", "10 km runs (Dec 7, 14 and 21)", "four runs (5, 8 and 10)"):
        check(f"left alone: {said!r}", reply_guard.mend_count(said) == said, reply_guard.mend_count(said))
    client.post("/app/api/chat/new", headers=bart, json={})
    scripted = use_script([{"text": "Yes. You've held the pace in three threshold sessions (Dec 7, 14, 21 and 28)."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "Am I on track for my race?"})
    last = client.get("/app/api/chat", headers=bart).json()["messages"][-1]["text"]
    check("the short shape is under the question", scripted.history[-1]["text"].endswith(chat_pilot.ON_TRACK_NOTE))
    check("and the count is put right as it streams", "four threshold sessions" in last, last)
    scripted = use_script([{"text": "Easy 8 km."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "What's on Friday?"})
    check("not under another question", chat_pilot.ON_TRACK_NOTE not in scripted.history[-1]["text"])
    client.post("/app/api/chat/new", headers=bart, json={})


def pain_rest_checks(client: TestClient, bart: dict) -> None:
    """Dec 29: at 6 out of 10 the card took the easy runs off and left the long run in. Every run of the week comes off."""
    from garmin_mcp import coach_offers, coach_pain

    real_get_plan, seen = server.get_plan, []

    async def seen_get_plan(*a, **k):
        seen.append(await real_get_plan(*a, **k))
        return seen[-1]

    seen_get_plan.__wrapped__ = real_get_plan.__wrapped__
    server.get_plan = seen_get_plan
    try:
        use_script([{"text": "Fine."}])
        client.post("/app/api/chat/send", headers=bart, json={"text": "what's on my plan"})
    finally:
        server.get_plan = real_get_plan
    ahead = coach_pain.coming(coach_offers.sessions(seen[-1]), chat_pilot._today())
    check("the demo week has runs enough", len(ahead) >= 3, str(ahead)[:300])
    off = lambda s: {"action": "remove", "date": str(s["date"])[:10], "schedule_id": s["schedule_id"]}  # noqa: E731

    def turn(says: list[str], tool: tuple, before: str = "", after: str = "I've proposed taking those runs off. See a physio.") -> tuple[Any, list, str]:
        client.post("/app/api/chat/new", headers=bart, json={})
        for said in says[:-1]:
            use_script([{"text": "How bad is it out of ten, and when did it start? A physio is the person to look at it."}])
            client.post("/app/api/chat/send", headers=bart, json={"text": said})
        scripted = use_script([{"text": before, "tools": [tool]}, {"text": after}])
        got = events(client.post("/app/api/chat/send", headers=bart, json={"text": says[-1]}).text)
        cards = [d for k, d in got if k == "pending"]
        for c in cards:
            client.post("/app/api/chat/action", headers=bart, json={"id": c["id"], "decision": "decline"})
        return scripted, cards, "".join(d["text"] for k, d in got if k == "delta")

    bad = ["My knee hurts", "Maybe a 6, it's been two weeks"]
    every = f"Make {len(ahead)} changes:"
    counted = len(posted("coach_pain_rest"))
    scripted, cards, text = turn(bad, ("change_several", {"changes": [off(s) for s in ahead[:2]]}), "I'd take two runs off.")
    check("more than mild: the runs left on are added to the card", len(cards) == 1 and cards[0]["text"].startswith(every)
          and all(app_routes._display(s["name"]) in cards[0]["text"] for s in ahead), str(cards)[:600])
    check("what was written about fewer runs is never sent", text == "I've proposed taking those runs off. See a physio.", text)
    check("and the model is told", "Daash added the runs you left on" in str(scripted.results), str(scripted.results)[:400])
    check("counted, never the words", len(posted("coach_pain_rest")) == counted + 1
          and posted("coach_pain_rest")[-1]["properties"].get("added") == len(ahead) - 2 and "knee" not in json.dumps(posted("coach_pain_rest")[-1]))
    _, cards, _ = turn(bad, ("unschedule_workout", {"date": str(ahead[0]["date"])[:10], "schedule_id": ahead[0]["schedule_id"]}))
    check("one run taken off becomes the week", len(cards) == 1 and cards[0]["text"].startswith(every), str(cards)[:400])
    _, cards, text = turn(bad, ("change_several", {"changes": [off(s) for s in ahead[:2]]}), after="")
    check("a reply that then says nothing still says it", len(cards) == 1 and "next seven days" in text and "physio" in text, text)
    move = ("move_session", {"date": str(ahead[0]["date"])[:10], "schedule_id": ahead[0]["schedule_id"], "to": str(ahead[1]["date"])[:10]})
    scripted, cards, text = turn(bad, move, "I'd cut the long run to 12 km.")
    check("nor is what was said of the move", "12 km" not in text, text)
    check("a move is sent back, with every run to take off", not cards and scripted.results[0][0][2] is True
          and all(str(s["schedule_id"]) in scripted.results[0][0][1] for s in ahead), str(scripted.results)[:500])
    client.post("/app/api/chat/new", headers=bart, json={})
    whole = "I'd take the week's runs off and see a physio."
    use_script([{"text": whole + " The card above removes them."}, {"text": "", "tools": [("change_several", {"changes": [off(s) for s in ahead[:2]]})]},
                {"text": whole + " I've proposed that."}])
    got = events(client.post("/app/api/chat/send", headers=bart, json={"text": "My knee is a 6 out of 10 for two weeks"}).text)
    text, cards = "".join(d["text"] for k, d in got if k == "delta"), [d for k, d in got if k == "pending"]
    check("a card it only spoke of is made, with every run, and nothing is said twice", len(cards) == 1 and cards[0]["text"].startswith(every)
          and text == whole + " I've proposed that.", [text, cards])
    for c in cards:
        client.post("/app/api/chat/action", headers=bart, json={"id": c["id"], "decision": "decline"})
    check("a German date is one sentence", len(chat_pilot.reply_guard.split_sentences("Bis Montag, 4. Januar, frei. Danach Physio.")) == 2)
    _, cards, _ = turn(["My knee hurts", "About a 2, since yesterday"], ("change_several", {"changes": [off(s) for s in ahead[:2]]}))
    check("mild: only what was proposed", len(cards) == 1 and cards[0]["text"].startswith("Make 2 changes:"), str(cards)[:300])
    # Dec 30: the levels between, and a test run.
    _, cards, _ = turn(["My knee is a 2 since yesterday"], ("change_several", {"changes": [off(s) for s in ahead[:3]]}))
    check("mild: never most of the week off", not cards, str(cards)[:300])
    _, cards, _ = turn(["My knee is a 2 since yesterday, take the whole week off please"], ("change_several", {"changes": [off(s) for s in ahead[:3]]}))
    check("unless they ask for it", len(cards) == 1 and cards[0]["text"].startswith("Make 3 changes:"), str(cards)[:300])
    gone, short = coach_pain.ease(coach_offers.sessions(seen[-1]), chat_pilot._today())
    check("the demo week has a hard or long run to shorten", bool(short), str(ahead)[:300])
    eased = f"Make {len(gone) + 2 * len(short)} changes:"
    for says in (["My knee is a 5 since Friday"], ["My knee hurts", "Not sure, it just hurts"], ["My knee is a 4 for two weeks", "I did a test run and it went well"]):
        _, cards, text = turn(says, ("change_several", {"changes": [off(s) for s in ahead]}), "I'd take the whole week off.", "I've made it lighter. See a physio.")
        check(f"in the middle, not a week off: {says[-1]!r}", len(cards) == 1 and cards[0]["text"].startswith(eased) and cards[0]["text"].count("Easy 30 min") == len(short)
              and text == "I've made it lighter. See a physio.", [cards, text])
    _, cards, text = turn(["My knee is a 5 since Friday"], ("change_several", {"changes": [off(s) for s in ahead]}), after="")
    check("and a reply that says nothing more still says it", len(cards) == 1 and text == coach_pain.EASE_LINE["en"], text)
    scripted, cards, text = turn(["My knee is a 4 since Friday", "I did a test run this morning, 3k, to see how it was"],
                                 ("change_several", {"changes": [off(s) for s in ahead]}), "I'd take the next seven days off.", "How did it feel, during it and since? See a physio.")
    check("a test run they haven't said about: asked, no card", not cards and text == "How did it feel, during it and since? See a physio."
          and "ask how it felt" in scripted.history[-1]["text"], [cards, text])
    first = "I'd take the next seven days of running off, the long run included, and see a physio before you start again."
    _, cards, text = turn(bad, ("change_several", {"changes": [off(s) for s in ahead]}), first, first + " I've proposed that as one card.")
    check("a whole week on the card from the start: nothing is said twice", len(cards) == 1 and text == first + " I've proposed that as one card.", text)
    client.post("/app/api/chat/new", headers=bart, json={})
    use_script([{"text": "", "tools": [("change_several", {"changes": [off(s) for s in ahead]})]}, {"text": "I've proposed that. See a physio."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "My knee is a 5 for two weeks"})
    use_script([{"text": "", "tools": [("change_several", {"changes": [off(s) for s in ahead]})]}, {"text": "I've made it lighter. See a physio."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "I did a test run and it went well"})
    states = [m["status"] for m in client.get("/app/api/chat", headers=bart).json()["messages"] if m.get("role") == "action"]
    check("the week off from before the test run can't be confirmed any more", states[-2:] == ["expired", "pending"], states)
    client.post("/app/api/chat/new", headers=bart, json={})
    use_script([{"text": "", "tools": [("change_several", {"changes": [off(s) for s in ahead[:2]]})]}, {"text": "I've made it lighter. See a physio."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "My knee has been a 4 since Friday"})
    use_script([{"text": "I've proposed the whole week off, which replaces the earlier one. See a physio."},
                {"text": "", "tools": [("change_several", {"changes": [off(s) for s in ahead]})]}, {"text": "I've proposed that. See a physio."}])
    got = events(client.post("/app/api/chat/send", headers=bart, json={"text": "I did a test run and it hurt"}).text)
    states = [(m["status"], m["text"][:15]) for m in client.get("/app/api/chat", headers=bart).json()["messages"] if m.get("role") == "action"]
    check("a new change isn't claimed on the strength of the old card: it is made", len([1 for k, _ in got if k == "pending"]) == 1
          and [s for s, _ in states[-2:]] == ["expired", "pending"] and states[-1][1].startswith(every[:15]), states)
    _, cards, text = turn(bad, ("change_several", {"changes": [off(s) for s in ahead]}), "I've proposed taking the week off. See a physio soon.", "")
    check("half a reply from before the card isn't all they get", len(cards) == 1 and text == coach_pain.REST_LINE["en"], text)
    _, cards, text = turn(["My knee is a 5 since Friday"], ("change_several", {"changes": [off(s) for s in ahead]}), after="I've put a card up that takes today's run off. See a physio.")
    check("saying a card is up isn't a claim when it is", len(cards) == 1 and text == "I've put a card up that takes today's run off. See a physio.", text)
    client.post("/app/api/chat/new", headers=bart, json={})
    use_script([{"text": "", "tools": [("change_several", {"changes": [off(s) for s in ahead]})]}, {"text": "I've proposed that. See a physio."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "My knee has been a 4 for two weeks"})
    use_script([{"text": "That doesn't change my advice. I'd still take the next seven days off, as on the card. See a physio."}, {"text": "I'd make it a lighter few days. See a physio."}])
    got = events(client.post("/app/api/chat/send", headers=bart, json={"text": "I did a test run and it went well"}).text)
    text = "".join(d["text"] for k, d in got if k == "delta")
    states = [m["status"] for m in client.get("/app/api/chat", headers=bart).json()["messages"] if m.get("role") == "action"]
    check("after a good test run a week off isn't said again, and its card can't be confirmed", text == "I'd make it a lighter few days. See a physio." and states[-1:] == ["expired"], [text, states])
    use_script([{"text": "I'd stop running. See a physio. The card below lists the runs it would remove."}, {"text": "Want me to take the week off? See a physio."}])
    client.post("/app/api/chat/new", headers=bart, json={})
    got = events(client.post("/app/api/chat/send", headers=bart, json={"text": "My hip is a 3 and I'm limping"}).text)
    text = "".join(d["text"] for k, d in got if k == "delta")
    check("a card below that isn't there is never sent", "card below" not in text and "Want me to" in text, text)
    from garmin_mcp.reply_guard import PHANTOM
    check("what a card shows or cuts is speaking of a card", all(PHANTOM.search(t) for t in ("The card also shows the rest of the week.", "The card cuts Sunday's long run.",
          "The card turns Monday's session into 30 easy minutes.")) and not PHANTOM.search("I'd change less than the card I proposed."))
    # Dec 30: the runner corrected the lighter card ("No, the 20k becomes 10k") and got the same card back, without the 10 km.
    big = short[0]
    day, sid = str(big["date"])[:10], str(big["schedule_id"])
    weekday = date.fromisoformat(day).strftime("%A")
    eight = ("change_run_day", {"date": day, "name": "Easy run 8 km", "steps": [{"type": "interval", "distance_meters": 8000, "open": True}]})
    lighter = ("change_several", {"changes": [off(s) for s in ahead[:2]]})
    for said in (f"No, {weekday}'s long run becomes 8k", "No, just make the long one 8k and leave the rest", "Nein, der lange Lauf wird 8 km"):
        client.post("/app/api/chat/new", headers=bart, json={})
        use_script([{"text": "", "tools": [lighter]}, {"text": "I've made it lighter. See a physio."}])
        client.post("/app/api/chat/send", headers=bart, json={"text": "My knee is a 4 out of 10 since Friday"})
        scripted = use_script([{"text": "", "tools": [eight]}, {"text": "I've proposed 8 km easy. See a physio."}])
        got = events(client.post("/app/api/chat/send", headers=bart, json={"text": said}).text)
        cards = [d["text"] for k, d in got if k == "pending"]
        check(f"their own change is the card, and only that: {said!r}", len(cards) == 1 and "Easy run 8 km" in cards[0] and "Easy 30 min" not in cards[0]
              and cards[0].startswith("Make 2 changes:"), cards)
        check("and the model isn't told to propose the lighter days again", "exactly" in scripted.history[-1]["text"]
              and "Propose a lighter few days" not in scripted.history[-1]["text"], scripted.history[-1]["text"][-900:])
        states = [m["status"] for m in client.get("/app/api/chat", headers=bart).json()["messages"] if m.get("role") == "action"]
        order = [k for k, _ in got]
        check("the card comes after the last of the words, and the old one goes from the screen", order.index("pending") > max(i for i, k in enumerate(order) if k == "delta")
              and order.index("pending") < order.index("done") and order.count("retired") == 1, order)
        check("the card it corrects can't be confirmed any more", states == ["expired", "pending"], states)
        use_script([{"text": "It's on the card. See a physio."}])
        client.post("/app/api/chat/send", headers=bart, json={"text": "Thanks, that's better"})
        states = [m["status"] for m in client.get("/app/api/chat", headers=bart).json()["messages"] if m.get("role") == "action"]
        check("and theirs still can", states == ["expired", "pending"], states)
        row = client.get("/app/api/chat", headers=bart).json()["messages"]
        check("nothing of the rule shows on it", "_pain" not in json.dumps(row), "")
    client.post("/app/api/chat/new", headers=bart, json={})
    use_script([{"text": "", "tools": [lighter]}, {"text": "I've made it lighter. See a physio."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "My knee is a 4 out of 10 since Friday"})
    use_script([{"text": "", "tools": [("change_several", {"changes": [off(s) for s in ahead]})]}, {"text": "I've made it lighter. See a physio."}])
    got = events(client.post("/app/api/chat/send", headers=bart, json={"text": "Hmm, what else could we do?"}).text)
    cards = [d["text"] for k, d in got if k == "pending"]
    check("but a week off they didn't ask for still isn't put to them", len(cards) == 1 and cards[0].startswith(eased), cards)
    _, cards, _ = turn(["My knee is a 4 out of 10 since Friday", f"{weekday}'s long run becomes 8k"], eight, after="I've proposed 8 km easy. See a physio.")
    check("said before any card, it is theirs too", len(cards) == 1 and "Easy run 8 km" in cards[0]["text"], str(cards)[:300])
    _, cards, _ = turn(["My knee is a 6, take tomorrow's run off"], ("change_several", {"changes": [off(s) for s in ahead[:2]]}))
    check("a day they named: only that", len(cards) == 1 and cards[0]["text"].startswith("Make 2 changes:"), str(cards)[:300])
    client.post("/app/api/chat/new", headers=bart, json={})


def notes_split_checks() -> None:
    """Dec 22: what the plan already says isn't a note, and an old injury line is asked about, once."""
    from garmin_mcp import coach_memory

    today = date(2026, 11, 10)
    session = lambda day, **kw: {"date": day, "sport": "run", "kind": "run", **kw}
    plan = {"current_plan": {"name": "Spring block", "starts": "2026-10-19", "ends": "2027-03-28", "goal": "Run a strong half"},
            "races": [{"name": "Old 10K", "date": "2026-10-25", "tier": "key"},
                      {"name": "Harbour 10K", "date": "2026-12-06", "tier": "key", "target": "42:00"},
                      {"name": "Spring Half", "date": "2027-03-28", "tier": "goal"}],
            "weeks": [{"starts": "2026-11-09", "sessions": [session("2026-11-10"), session("2026-11-12"), session("2026-11-15"),
                                                            session("2026-11-13", sport="strength", kind="strength")]},
                      {"starts": "2026-11-16", "sessions": [session("2026-11-17"), session("2026-11-19"), session("2026-11-22")]},
                      {"starts": "2026-11-23", "sessions": [session("2026-11-24"), session("2026-11-28"), session("2026-11-29")]}]}
    facts = {r["key"]: r["text"] for r in coach_memory.plan_facts(plan, today)}
    check("the plan's facts: the goal, the next race when it's another one, and the usual running days",
          facts == {"goal": "Spring Half, Sun 28 Mar, no target set", "race": "Harbour 10K, Sun 6 Dec, target 42:00",
                    "days": "Tue, Thu and Sun"}, str(facts))
    only = {r["key"]: r["text"] for r in coach_memory.plan_facts({**plan, "races": [plan["races"][2]]}, today)}
    check("the goal race isn't said twice", "race" not in only and only["goal"].startswith("Spring Half"), str(only))
    none = {r["key"]: r["text"] for r in coach_memory.plan_facts({**plan, "races": []}, today)}
    check("with no race the goal is the plan's own words", none.get("goal") == "Run a strong half", str(none))
    check("no plan, and one that couldn't be read, give nothing",
          coach_memory.plan_facts({"weeks": []}, today) == [] and coach_memory.plan_facts({"error": "x"}, today) == [])

    lines = chat_pilot._basis_lines(plan, today)
    check("Coach is told which race the plan is for, that the next one is another, and the usual days",
          len(lines) == 3 and "Spring Half" in lines[0] and '"My race"' in lines[0] and "Harbour 10K" in lines[1]
          and "Tue, Thu and Sun" in lines[2], str(lines))
    check("with no plan there is nothing to say", chat_pilot._basis_lines({"error": "x"}, today) == [])

    run = {"activity_id": 1, "summary": {"distance_km": 8}, "share_image": {"url": "https://example.com/#x"}, "strava_caption": {"text": "8 km"}}
    seen = chat_pilot._compact("get_activity_details", run, 6000, today)
    check("Coach sees the share link only when they ask to share", "share_image" not in seen and "strava_caption" not in seen and "distance_km" in seen
          and "share_image" in chat_pilot._compact("get_activity_details", run, 6000, today, True))
    check("asking to share is told from asking about a run", bool(chat_pilot.SHARING.search("Can I post this on Strava?"))
          and not chat_pilot.SHARING.search("How was my last run?"))
    check("a heart rate cap reads as words on a card, not as data",
          chat_pilot._step_text({"type": "interval", "duration_seconds": 1800, "hr": {"max": 147}}) == "run 30 min at up to 147 bpm",
          chat_pilot._step_text({"type": "interval", "duration_seconds": 1800, "hr": {"max": 147}}))
    acts = {"activities": [{"activity_id": n, "name": name, "distance_km": 10, "pace_per_km": "4:30 /km", "start_local": "2026-11-23 07:00:00",
                            "heart_rate": {"average_bpm": 150}} for n, name in ((1, "Reps"), (2, "Easy"))]}
    done = {"weeks": [{"starts": "2026-11-23", "sessions": [{"activity_id": 1, "type": "threshold", "actual_pace": "4:30 /km"},
                                                              {"activity_id": 2, "type": "easy", "actual_pace": "4:30 /km"}]}]}
    listed = chat_pilot._activity_lines(acts, done)[0].splitlines()
    check("a session of reps is listed without its whole-run average, an easy run with it", "4:30" not in listed[1]
          and "get_activity_details" in listed[1] and "4:30/km" in listed[2], str(listed))
    check("and so is the plan Coach reads", chat_pilot._compact("get_plan", done, 6000, date(2026, 11, 25)).count("4:30") == 1)
    was = {"weeks": [{"current": True, "missed": ["Easy", "Tempo"]}], "missed": [
        {"date": (today - timedelta(days=1)).isoformat(), "name": "Tempo"}, {"date": today.isoformat(), "name": "Easy"}]}
    due = chat_pilot._due_today(was, today)
    check("today's session is still to do, not missed", due["still_to_do_today"] == ["Easy"] and due["weeks"][0]["missed"] == ["Tempo"]
          and [s["name"] for s in due["missed"]] == ["Tempo"] and len(was["missed"]) == 2, str(due))

    who, now, day = "someone-with-an-old-note", time.time(), 86400
    for text, kind in (("Right knee sore on descents", None), ("Hates cold mornings", None), ("Left calf", "injury"), ("Knee sleeve in the kit bag", "travel")):
        coach_memory.apply_change(who, text, kind=kind)
    by = {x["text"]: x for x in coach_memory.lines(who)}
    later = now + 29 * day
    check("four weeks on, injury lines need a check, by kind or by words, and nothing else does",
          [t for t, x in by.items() if coach_memory.needs_check(x, later)] == ["Right knee sore on descents", "Left calf"]
          and not any(coach_memory.needs_check(x, now + 27 * day) for x in by.values()))
    asked = [(coach_memory.next_check(who, later) or {}).get("text") for _ in range(3)]
    check("the coach asks about each once, not in every reply", sorted(filter(None, asked)) == ["Left calf", "Right knee sore on descents"]
          and asked[2] is None, str(asked))
    check("and again only after another four weeks", coach_memory.next_check(who, later + 10 * day) is None
          and coach_memory.next_check(who, later + 30 * day) is not None)
    other = "someone-asked-in-chat"
    coach_memory.apply_change(other, "Right knee sore on descents")
    with store._connect() as conn:
        conn.execute("UPDATE coach_notes SET updated_at = ? WHERE person = ?", (int(now - 40 * day), other))
    note = chat_pilot._check_note(other)
    check("its note quotes the line and its day, and asks only whether to keep it",
          "“Right knee sore on descents”" in note and "Is it still the case" in note and "no advice" in note, note)
    check("the next message carries none", chat_pilot._check_note(other) == "")
    line = coach_memory.lines(other)[0]
    same = coach_memory.plan_change(other, line["text"], line["id"])
    check("keeping it is a card that says keep, and its date is now",
          coach_memory.summary(same) == "Keep this in what the coach knows: “Right knee sore on descents”"
          and bool(coach_memory.apply_change(other, line["text"], line["id"]))
          and not coach_memory.needs_check(coach_memory.lines(other)[0]))
    check("the prompt leaves the plan's facts to the plan",
          "never offer to save those as a line" in chat_pilot.PROMPT and "Not a race goal" in chat_pilot.NOTE_DESCRIPTIONS["update_coach_notes"])


def sent_day_checks() -> None:
    """Dec 8: "I wasn't able to run today", sent on Sunday, was read on Tuesday as about Tuesday."""
    tue = date(2026, 12, 8)
    def at(day: date, hour: int = 9) -> int:
        return int(datetime(day.year, day.month, day.day, hour, tzinfo=chat_pilot.LONDON).timestamp())
    rows = [{"role": "user", "content": "I wasn't able to run today due to family commitments.", "created_at": at(date(2026, 12, 6))},
            {"role": "assistant", "content": "No problem, rest is fine.", "created_at": at(date(2026, 12, 6))},
            {"role": "user", "content": "How did my week go?", "created_at": at(tue, 8)},
            {"role": "assistant", "content": "Seven of seventy km so far.", "created_at": at(tue, 8)}]
    said = chat_pilot._history(rows, 20, tue)
    check("a message the runner sent on an earlier day starts with the day it was sent",
          said[0]["text"] == "[Sent Sun 6 Dec] I wasn't able to run today due to family commitments.", said[0])
    check("one sent today is as it was, and the model's own replies are never marked",
          said[2]["text"] == "How did my week go?" and not any(m["text"].startswith("[Sent") for m in said if m["role"] == "assistant"), said)
    check("with no day to compare against, nothing is marked",
          not any(m["text"].startswith("[Sent") for m in chat_pilot._history(rows, 20)))
    check("the prompt says what the mark means", "[Sent Sun 6 Dec]" in chat_pilot.PROMPT and "not today" in chat_pilot.PROMPT)
    now = at(tue, 9)
    old = [{"role": "user", "content": "Plan me a 10k block", "created_at": now - 31 * 86400},
           {"role": "assistant", "content": "Here's a 10k block.", "created_at": now - 31 * 86400}]
    kept = chat_pilot._recent(old + rows, chat_pilot.env()["context_days"], now)
    check("the model reads the last 30 days of the conversation, not older", kept == rows and chat_pilot.env()["context_days"] == 30, kept)
    check("and up to 60 messages of it", chat_pilot.env()["context_messages"] == 60, chat_pilot.env()["context_messages"])
    check("0 days keeps it all", chat_pilot._recent(old + rows, 0, now) == old + rows)


def out_of_room_checks(client: TestClient, bart: dict) -> None:
    """Dec 8, from a bug report ("I get back the prompt 'cut off'"): a third of replies ran out of room at 1,024
    output tokens, the model's thinking included, often before a word of the answer."""
    check("each model call has room for its thinking and the answer: 4,096 tokens", chat_pilot.env()["max_output_tokens"] == 4096)
    # Out of room before a word: tried once more with twice the room, and the answer arrives whole.
    scripted = use_script([{"text": "", "stop": "max_tokens"}, {"text": "Your week went well: four runs, all on pace."}])
    before = len(posted("coach_reply_widened"))
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "How did my week go overall?"})
    done = [d for e, d in events(r.text) if e == "done"]
    last = client.get("/app/api/chat", headers=bart).json()["messages"][-1]
    check("a reply that ran out of room before a word is asked for again, with twice the room",
          scripted.budgets == [4096, 8192] and done and done[-1]["status"] == "done"
          and last["text"] == "Your week went well: four runs, all on pace." and last["status"] == "done",
          [scripted.budgets, done, last])
    check("and that is counted", len(posted("coach_reply_widened")) == before + 1)
    # Out of room twice: one plain line, not an empty bubble marked "(cut off)".
    use_script([{"text": "", "stop": "max_tokens"}, {"text": "", "stop": "max_tokens"}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "Tell me everything about my training"})
    last = client.get("/app/api/chat", headers=bart).json()["messages"][-1]
    check("out of room twice: it says so in a line, saved as failed (no '(cut off)' under it)",
          last["text"] == chat_pilot.OUT_OF_ROOM and last["status"] == "failed", last)
    # Cut off part way through an answer: what was said stays, marked partial, and is not asked for twice.
    scripted = use_script([{"text": "Your week had four runs and", "stop": "max_tokens"}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "Summarise my week"})
    last = client.get("/app/api/chat", headers=bart).json()["messages"][-1]
    check("cut off part way: kept as partial, and not asked for again (nothing said twice)",
          last["status"] == "partial" and last["text"] == "Your week had four runs and" and scripted.budgets == [4096], [last, scripted.budgets])


def wrap_up_checks(client: TestClient, bart: dict) -> None:
    """Dec 8, from a support email: a reply that was only "(I stopped there: this answer reached its size
    limit.)". Every call re-reads the system prompt, tools and conversation (mostly from cache), and the
    budget added those re-reads up, so two or three rounds of tools used it all, and the message stopped
    right after the model asked for a tool, before a word of the answer."""
    check("the per-message budget is still 60,000 by default", chat_pilot.env()["max_request_tokens"] == 60000)
    # Four rounds of tools, each re-reading 20,000 tokens of context: 80,000 added up, but no call is near
    # the budget, so every tool runs and the answer arrives as usual.
    CALLS["get_activities"].clear()
    scripted = use_script([{"text": "", "tools": [("get_activities", {"limit": n})], "cached": 19000} for n in (31, 32, 33, 34)]
                          + [{"text": "Four weeks of steady running.", "cached": 19000}])
    before = len(posted("coach_reply_wrapped_up"))
    client.post("/app/api/chat/send", headers=bart, json={"text": "How has my month gone?"})
    last = client.get("/app/api/chat", headers=bart).json()["messages"][-1]
    check("re-read context isn't added up: four rounds of tools at 20,000 tokens each all run",
          len([c for c in CALLS["get_activities"] if c["limit"] > 30]) == 4 and last["status"] == "done"
          and last["text"] == "Four weeks of steady running." and not any(scripted.finals),
          [CALLS["get_activities"], last, scripted.finals])
    check("and nothing was wrapped up", len(posted("coach_reply_wrapped_up")) == before)
    # One call whose own context is past the budget: the tool it asked for isn't run, and one last call
    # (tools refused) answers from what it has.
    CALLS["get_activities"].clear()
    scripted = use_script([{"text": "", "tools": [("get_activities", {"limit": 41})], "cached": 70000},
                           {"text": "From what I have: a solid week."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "Everything about my training"})
    last = client.get("/app/api/chat", headers=bart).json()["messages"][-1]
    check("past the budget: the tool asked for is not run, and is told why",
          not [c for c in CALLS["get_activities"] if c["limit"] > 30] and scripted.results and scripted.results[0][0][2] is True
          and chat_pilot.WRAP_UP in scripted.results[0][0][1], [CALLS["get_activities"], scripted.results])
    check("then one last call that may not use tools answers, and the reply is whole",
          scripted.finals == [False, True] and last["text"] == "From what I have: a solid week."
          and last["status"] == "done" and "size limit" not in last["text"], [scripted.finals, last])
    wrapped = posted("coach_reply_wrapped_up")
    check("that is counted, with the reason",
          len(wrapped) == before + 1 and wrapped[-1]["properties"].get("reason") == "size", wrapped[-1:])
    # Out of steps: every pass asked for a tool. One last call answers instead of "too many steps".
    steps = chat_pilot.env()["max_tool_calls"] + 2
    scripted = use_script([{"text": "", "tools": [("get_activities", {"limit": 50 + n})]} for n in range(steps)]
                          + [{"text": "Here's what I found."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "Dig into all of it"})
    last = client.get("/app/api/chat", headers=bart).json()["messages"][-1]
    check("out of steps: one last call answers in words, no 'too many steps' line",
          scripted.finals[-1] is True and scripted.finals.count(True) == 1 and last["text"] == "Here's what I found."
          and last["status"] == "done", [scripted.finals, last])
    check("counted with its reason", posted("coach_reply_wrapped_up")[-1]["properties"].get("reason") == "steps")
    # The last call writes nothing either: the plain line, never an empty bubble marked "(cut off)".
    use_script([{"text": "", "tools": [("get_activities", {"limit": 61})], "cached": 70000}, {"text": ""}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "And the year?"})
    last = client.get("/app/api/chat", headers=bart).json()["messages"][-1]
    check("and if that writes nothing, the plain 'ran out of room' line, saved as failed",
          last["text"] == chat_pilot.OUT_OF_ROOM and last["status"] == "failed", last)
    # Each provider sends the final call with tools defined but refused.
    for provider, want in (("anthropic", {"type": "none"}), ("openai", "none")):
        sent = {}

        class _Client:
            def stream(self, method, url, json=None, headers=None):
                sent.update(json)
                raise RuntimeError("stop here")

        cfg = {**chat_pilot.env(), "provider": provider, "api_key": "k"}
        real = chat_pilot.Anthropic if provider == "anthropic" else chat_pilot.OpenAICompatible
        p = real(cfg, "system", [{"name": "get_activities", "description": "d", "parameters": {"type": "object"}}],
                 [{"role": "user", "text": "hi"}])
        p.final = True
        import asyncio as _asyncio
        try:
            _asyncio.run(p.call(_Client(), None))
        except RuntimeError:
            pass
        check(f"{provider}: the last call keeps the tools but refuses them (tool_choice none)",
              sent.get("tool_choice") == want and sent.get("tools"), sent.get("tool_choice"))


def phantom_card_checks(client: TestClient, bart: dict) -> None:
    """Dec 8: after "Yes" to an offer to save a note, the reply said "I've proposed saving ... It's waiting
    for your Confirm on the card" but no tool was called, so there was no card."""
    g = chat_pilot.reply_guard
    said = ["I've proposed saving \"Quad tendon issues\" to your profile.",
            "It's waiting for your Confirm on the card, and nothing is saved until you tap it."]
    check("a proposal claimed with nothing proposed is held back",
          all(g.claim_in(t) and g.claim_in(t).kind == "phantom" for t in said), said)
    check("but not once a write was proposed this turn, or while an earlier card still waits",
          not any(g.claim_in(t, frozenset({"update_coach_notes"})) for t in said)
          and not any(g.claim_in(t, pending=True) for t in said))
    offers = ["I'll propose it, and it only saves if you confirm.", "Do you want me to save the quad tendon as a note?",
              "I can propose moving it to Friday.", "Once you tap Confirm it goes to your watch."]
    check("an offer to propose is not a claim", not any(g.claim_in(t) for t in offers), offers)
    # Told once, the model makes the proposal for real: the card arrives and the made-up lines never show.
    scripted = use_script([{"text": " ".join(said)},
                           {"text": "", "tools": [("update_coach_notes", {"note": "Quad tendon issues now and then"})]},
                           {"text": "I've proposed saving it. Tap Save on the card to keep it."}])
    before = len(posted("coach_phantom_proposal"))
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "Yes"})
    got = events(r.text)
    shown = "".join(d["text"] for k, d in got if k == "delta")
    pending = [d for k, d in got if k == "pending"]
    check("a claimed proposal with no card: the model is told once, and then proposes it for real",
          scripted.notes == [chat_pilot.PHANTOM_NUDGE] and len(pending) == 1 and pending[0]["tool"] == "update_coach_notes",
          [scripted.notes, pending])
    check("what was made up is never shown, what is true is",
          "Quad tendon issues\" to your profile" not in shown and "I've proposed saving it." in shown
          and "haven't put that on a card" not in shown, shown)
    check("and it is counted", len(posted("coach_phantom_proposal")) == before + 1)
    # Told, and still no tool: one plain line saying so, and no second nudge. (A new conversation: the card
    # above still waits, and while one does, "it's waiting for your Confirm" may be about it.)
    client.post("/app/api/chat/new", headers=bart)
    scripted = use_script([{"text": "I've proposed saving it."}, {"text": "It's waiting for your Confirm."}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "Yes please"})
    last = client.get("/app/api/chat", headers=bart).json()["messages"][-1]
    check("still no card: the reply says plainly that nothing is waiting, after one nudge only",
          last["text"] == g.PHANTOM_LINE and len(scripted.notes) == 1, [last, scripted.notes])
    # A real proposal in the same turn is never nudged.
    scripted = use_script([{"text": "", "tools": [("update_coach_notes", {"note": "Likes hills on Sundays"})]},
                           {"text": "I've proposed saving that. It's waiting for your Save."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "Remember I like hills on Sundays"})
    last = [m for m in client.get("/app/api/chat", headers=bart).json()["messages"] if m["role"] == "assistant"][-1]
    check("a real proposal is said with no nudge, and the card says that it waits",
          not scripted.notes and last["text"] == "I've proposed saving that.", [scripted.notes, last])

    # The proposal is announced in the same answer as its tool call (Dec 23): the held line leaves nothing pointing at it.
    client.post("/app/api/chat/new", headers=bart)
    scripted = use_script([{"text": "I've proposed saving it. That keeps it for next time. Confirm the card to save it.",
                            "tools": [("update_coach_notes", {"note": "Likes flat routes"})]},
                           {"text": "I've proposed saving that you like flat routes."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "Remember I like flat routes"})
    last = client.get("/app/api/chat", headers=bart).json()["messages"]
    last = [m for m in last if m["role"] == "assistant"][-1]
    check("a reply doesn't open with words about a proposal it hasn't said yet",
          last["text"] == "I've proposed saving that you like flat routes.", last)

    more = ["I've put that change on a card for you to confirm.", "The card would remove today's 8 km easy run and Sunday's long run.",
            "The card above removes today's 8 km easy run.", "That's on the card for you to confirm.", "Confirm it on the card if you want it.", "The card is ready below.", "Tap Confirm to put it on your watch.", "It's ready for you to confirm."]
    check("a card said to be there, or to tap, with nothing proposed is held back",
          all((c := g.claim_in(t)) and c.kind == "phantom" for t in more), more)
    more_offers = ["If you say yes, I'll put that change on a card.", "Once you say yes, you confirm it on the card.", "Say yes and I'll put it on a card to confirm.", "You then tap Confirm and it's on your watch."]
    check("how a card works is not a claim", not any(g.claim_in(t) for t in more_offers), more_offers)
    # Dec 22: a change said to be made, not only proposed, is sent back once too.
    client.post("/app/api/chat/new", headers=bart)
    before = len(posted("coach_claim_nudged"))
    scripted = use_script([{"text": "Your knee is worth noting. I've saved that to your profile."},
                           {"text": "", "tools": [("update_coach_notes", {"note": "Left knee sore on descents"})]},
                           {"text": "I've proposed saving it. Tap Save on the card to keep it."}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "Remember my knee is sore on descents"})
    got = events(r.text)
    shown = "".join(d["text"] for k, d in got if k == "delta")
    check("a change said to be made with no card: told once, and then a real card",
          len(scripted.notes) == 1 and scripted.notes[0].startswith("Note from the app, not the runner: you said a change was made")
          and scripted.notes[0].endswith(chat_pilot.WHOLE_AGAIN) and "Don't repeat" not in scripted.notes[0]
          and len([1 for k, _ in got if k == "pending"]) == 1, [scripted.notes, got])
    check("the made-up line never shows, and no correction is needed", "I've saved" not in shown
          and "To be clear" not in shown and "Tap Save on the card" in shown, shown)
    nudges = posted("coach_claim_nudged")
    check("whether telling it worked is counted", len(nudges) == before + 1 and nudges[-1]["properties"]["proposed"] is True
          and nudges[-1]["properties"]["again"] is False, nudges[-1:])
    # Told, and it says so again: the honest line, once, and no second nudge.
    client.post("/app/api/chat/new", headers=bart)
    scripted = use_script([{"text": "I've saved that."}, {"text": "I've saved it now."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "Save it"})
    last = client.get("/app/api/chat", headers=bart).json()["messages"][-1]
    check("claimed again: the plain line says nothing changed, after one nudge only",
          last["text"] == "To be clear, I haven't changed anything on your Garmin." and len(scripted.notes) == 1,
          [last, scripted.notes])
    # Dec 23: "No thanks" asks for nothing, so a held sentence is dropped with no nudge and no line about their Garmin.
    client.post("/app/api/chat/new", headers=bart)
    scripted = use_script([{"text": "Understood. I've updated nothing else, and I've saved your plan. Enjoy the run."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "No thanks"})
    last = client.get("/app/api/chat", headers=bart).json()["messages"][-1]
    check("a no gets no line about their Garmin", last["text"] == "Understood. Enjoy the run." and not scripted.notes, [last, scripted.notes])
    scripted = use_script([{"text": "I've saved your plan."}, {"text": "I've saved your plan."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "No thanks"})
    last = client.get("/app/api/chat", headers=bart).json()["messages"][-1]
    check("but a reply is never left empty", last["text"] == "To be clear, I haven't changed anything on your Garmin.", last)
    told = chat_pilot._history([{"role": "user", "content": "Move it"}, {"role": "action", "content": "Move it to Friday.",
                                 "status": "done", "tool": "move_session"}], 10)
    check("an earlier proposal reads as a tool call in the conversation", "Made by calling move_session." in told[-1]["text"], told)


def workout_card_checks(client: TestClient, bart: dict, future: str) -> None:
    """A run the Coach proposes: structured daash.workout.v1 steps, checked whole, for the app to show
    on its own confirm sheet and send. The app never reads the reply's words for steps."""
    from garmin_mcp.domain import workout as workout_rules

    uploads = len(DEMO.uploaded)
    steps = [{"type": "warmup", "duration_seconds": 600},
             {"type": "repeat", "times": 3, "steps": [{"type": "interval", "distance_meters": 2000, "pace": ["4:32", "4:37"]},
                                                      {"type": "recovery", "duration_seconds": 120}]},
             {"type": "cooldown", "duration_seconds": 600}]
    scripted = use_script([{"text": "", "tools": [("create_workout", {"name": "3 x 2 km at threshold", "steps": steps, "date": future})]},
                           {"text": "Threshold is where the plan has you this week. I've proposed 3 x 2 km; it's waiting for your confirm."}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "Make me a threshold session"})
    pending = [d for k, d in events(r.text) if k == "pending"]
    want = {"schema": "daash.workout.v1", "name": "3 x 2 km at threshold", "sport": "running", "steps": [
        {"type": "warmup", "duration_seconds": 600, "open": True},
        {"type": "repeat", "times": 3, "steps": [{"type": "interval", "distance_meters": 2000, "pace": ["4:30", "4:40"]},
                                                 {"type": "recovery", "duration_seconds": 120}]},
        {"type": "cooldown", "duration_seconds": 600, "open": True}]}
    check("a proposed run's card carries the workout itself, as the watch gets it, and its day",
          len(pending) == 1 and pending[0].get("workout") == want and pending[0].get("date") == future
          and pending[0]["tool"] == "create_workout" and pending[0]["status"] == "pending", json.dumps(pending)[:400])
    check("it is the workout the app's own rules would send: valid, and already in its final form",
          workout_rules.validate(pending[0]["workout"], strict=True) == []
          and workout_rules.received(pending[0]["workout"]) == pending[0]["workout"])
    check("nothing reached Garmin", len(DEMO.uploaded) == uploads)
    shown = [m for m in client.get("/app/api/chat", headers=bart).json()["messages"] if m.get("tool") == "create_workout"]
    check("opening the thread again gives the same workout and day on the card",
          shown and shown[-1].get("workout") == want and shown[-1].get("date") == future, json.dumps(shown[-1:])[:300])
    card = pending[0]["id"]

    # A rep with no pace goes back to the model with the fix, and no card is made.
    bad = [{"type": "warmup", "duration_seconds": 600},
           {"type": "repeat", "times": 5, "steps": [{"type": "interval", "distance_meters": 1000},
                                                    {"type": "recovery", "duration_seconds": 90}]}]
    scripted = use_script([{"text": "", "tools": [("create_workout", {"name": "5 x 1 km", "steps": bad, "date": future})]},
                           {"text": "I couldn't make that one."}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "And a 5 x 1 km"})
    told = scripted.results[0][0] if scripted.results else ("", "", False)
    check("an unfinished workout makes no card", not [d for k, d in events(r.text) if k == "pending"])
    check("the model is told exactly what to set, and how",
          told[2] is True and "Set a pace for the reps." in json.loads(told[1]).get("error", "")
          and '"open": true' in json.loads(told[1])["error"], str(told)[:300])
    for wrong, said in (([{"type": "interval", "pace": "4:30"}], "Set a length for the run."),
                        ([{"type": "interval", "distance_meters": 8000, "pace": "4:30", "hr": [140, 150]}],
                         "The run has a pace and a heart rate. Keep one.")):
        scripted = use_script([{"text": "", "tools": [("create_workout", {"name": "Run", "steps": wrong})]}, {"text": "No."}])
        r = client.post("/app/api/chat/send", headers=bart, json={"text": "Another"})
        told = scripted.results[0][0]
        check(f"and for a step that can't be sent: {said}", said in json.loads(told[1]).get("error", "")
              and not [d for k, d in events(r.text) if k == "pending"], told[1][:200])
    by_feel = [{"type": "interval", "distance_meters": 8000, "open": True}]
    use_script([{"text": "", "tools": [("create_workout", {"name": "Easy 8 km", "steps": by_feel})]}, {"text": "Proposed."}])
    easy = [d for k, d in events(client.post("/app/api/chat/send", headers=bart, json={"text": "An easy one"}).text) if k == "pending"]
    check("a run by feel is said as such and needs no pace; with no day, the card has none",
          len(easy) == 1 and easy[0]["workout"]["steps"] == by_feel and easy[0]["date"] is None, json.dumps(easy)[:300])
    check("still nothing on Garmin", len(DEMO.uploaded) == uploads)

    # The app sends it through its own confirm sheet, then says so: settled without running it again.
    r = client.post("/app/api/chat/action", headers=bart, json={"id": card, "decision": "applied"})
    check("once the app has sent it, the proposal is settled as done without a second write",
          r.status_code == 200 and r.json()["status"] == "done" and r.json()["message"].startswith("Sent from the app: 3 x 2 km at threshold on ")
          and len(DEMO.uploaded) == uploads, r.text[:200])
    thread = client.get("/app/api/chat", headers=bart).json()["messages"]
    check("and the thread says so, for the next answer",
          any(m["role"] == "assistant" and m["text"].startswith("Sent from the app: 3 x 2 km at threshold") for m in thread)
          and [m["status"] for m in thread if m.get("id") == card] == ["done"])
    for decision in ("applied", "confirm", "decline"):
        r = client.post("/app/api/chat/action", headers=bart, json={"id": card, "decision": decision})
        check(f"a settled proposal can't then be {decision}", r.status_code == 409 and len(DEMO.uploaded) == uploads, r.text[:120])
    use_script([{"text": "", "tools": [("schedule_workout", {"workout_id": 555002, "date": future})]}, {"text": "Proposed."}])
    other = [d for k, d in events(client.post("/app/api/chat/send", headers=bart, json={"text": "Schedule it"}).text)
             if k == "pending"][0]
    calls = len(CALLS["schedule_workout"])
    r = client.post("/app/api/chat/action", headers=bart, json={"id": other["id"], "decision": "applied"})
    check("only a workout can be settled that way: any other change still needs its own Confirm",
          r.status_code == 400 and "workout" not in other and len(CALLS["schedule_workout"]) == calls, r.text[:120])
    client.post("/app/api/chat/action", headers=bart, json={"id": other["id"], "decision": "decline"})
    client.post("/app/api/chat/action", headers=bart, json={"id": easy[0]["id"], "decision": "decline"})

    # What the model is told about wording and about workouts.
    check("the system prompt: lead with the reason, end with the choice, never open with \"Your call\"",
          "Lead with the reason" in chat_pilot.PROMPT and "one recommendation, not a menu" in chat_pilot.PROMPT
          and 'Never open with "Your call"' in chat_pilot.PROMPT and "Lead with the reason" in scripted.system)
    tool = next(t for t in scripted.tools if t["name"] == "create_workout")
    check("create_workout says every run step needs a target or \"open\": true, and still that it's only proposed",
          '"open": true' in tool["description"] and "taps Confirm" in tool["description"] and '"open": true' in chat_pilot.PROMPT)

def mine(e: dict) -> dict:
    """An event's own properties, without what every event carries (the account, the library)."""
    return {k: v for k, v in e["properties"].items() if k not in ("account", "$process_person_profile", "$lib")}


SEEN_PLAN: list = []


def day_limit_checks(client: Any, bart: dict[str, str], bart_token: str) -> None:
    """Dec 22: a session isn't proposed on a day their own note rules out, unless asked for again."""
    from garmin_mcp import coach_memory

    out = lambda text, kind=None: sorted(coach_memory.days_out({"text": text, "kind": kind}))
    for text, days in (("Can't run Mondays or Fridays", [0, 4]), ("No running on Wed", [2]), ("Never weekends", [5, 6]),
                       ("Mondays off", [0]), ("Rest day: Friday", [4]), ("Only run Tue, Thu and Sat", [0, 2, 4, 6]),
                       ("I can only run Tue Thu Sat", [0, 2, 4, 6]), ("Don't run on Sundays", [6])):
        check(f"days ruled out: {text!r}", out(text, "days") == days, str(out(text, "days")))
    for text in ("No long runs on Monday", "Not Fridays before 9", "Prefers Sunday for the long run", "Runs Tuesday with a club",
                 "Max 4 days a week", "Usually free on Mondays", "Can't run this Monday", "No problem running Mondays"):
        check(f"no plain limit read into: {text!r}", out(text, "days") == [], str(out(text, "days")))
    check("a trip or an injury line is never a day limit", out("Mondays off", "travel") == [] and out("Can't run Mondays", "injury") == [])

    person = chat_pilot._person(bart_token)
    day = date.today() + timedelta(days=2)
    name = app_routes.DAY_NAMES[day.weekday()]
    kept = coach_memory.apply_change(person, f"Can't run on {name}s", kind="days")["line"]
    steps = [{"type": "interval", "distance_meters": 5000, "open": True}]
    call = ("create_workout", {"name": "Easy 5 km", "steps": steps, "date": day.isoformat()})
    try:
        scripted = use_script([{"text": "", "tools": [call]}, {"text": "That day is out by your note. Would the day after do?"}])
        got = events(client.post("/app/api/chat/send", headers=bart, json={"text": "add an easy 5 km run this week"}).text)
        check("a run on a ruled-out day comes back to the model with their note, and no card is shown",
              not [d for k, d in got if k == "pending"] and scripted.results and scripted.results[0][0][2] is True
              and f"Can't run on {name}s" in scripted.results[0][0][1], str(scripted.results)[:300])
        use_script([{"text": "", "tools": [call]}, {"text": "", "tools": [call]}, {"text": "Proposed, waiting for your Confirm."}])
        got = events(client.post("/app/api/chat/send", headers=bart, json={"text": f"I know, but this {name} is fine"}).text)
        pending = [d for k, d in got if k == "pending"]
        check("asked for that day anyway, the same call again goes through", len(pending) == 1, str(got)[:300])
        if pending:
            client.post("/app/api/chat/action", headers=bart, json={"id": pending[0]["id"], "decision": "decline"})
        gym = ("create_workout", {"name": "Gym", "sport": "strength", "steps": [{"type": "interval", "duration_seconds": 1800}], "date": day.isoformat()})
        use_script([{"text": "", "tools": [gym]}, {"text": "Proposed, waiting for your Confirm."}])
        got = events(client.post("/app/api/chat/send", headers=bart, json={"text": "add a gym session"}).text)
        pending = [d for k, d in got if k == "pending"]
        check("a gym session on a day they can't run is fine", len(pending) == 1, str(got)[:300])
        if pending:
            client.post("/app/api/chat/action", headers=bart, json={"id": pending[0]["id"], "decision": "decline"})
        scripted = use_script([{"text": "Bien."}])
        client.post("/app/api/chat/send", headers=bart, json={"text": "ok"})
        check("the last words under a message in a conversation say to keep to their language",
              chat_pilot.LANGUAGE_NOTE in scripted.history[-1]["text"], scripted.history[-1]["text"][-300:])
    finally:
        coach_memory.apply_change(person, line=kept, forget=True)


def clash_checks(client: Any, bart: dict[str, str]) -> None:
    """Dec 23: one reply never has a card that changes a session and another that takes it off."""
    long_run = _next_long_run()
    steps = [{"type": "interval", "distance_meters": 6000, "open": True}]
    use_script([{"text": "", "tools": [("update_workout", {"workout_id": long_run["workout_id"], "steps": steps}),
                                       ("unschedule_workout", {"date": str(long_run["date"])[:10], "schedule_id": long_run["schedule_id"]})]},
                {"text": "Shorter, as you asked."}])
    shared, chat_pilot._shared_problem = chat_pilot._shared_problem, lambda *_: None
    try:
        got = events(client.post("/app/api/chat/send", headers=bart, json={"text": "make my long run 6 km"}).text)
    finally:
        chat_pilot._shared_problem = shared
    pending = [d for k, d in got if k == "pending"]
    check("changing a session and taking it off don't both get a card", [p["tool"] for p in pending] == ["update_workout"], str(got)[:400])
    for p in pending:
        client.post("/app/api/chat/action", headers=bart, json={"id": p["id"], "decision": "decline"})


def change_day_checks(client: Any, bart: dict[str, str]) -> None:
    """Dec 23: one day's run made shorter is one card, the new run on and the old one off, run on the demo calendar."""
    faked = server.schedule_workout, server.get_session
    before = [dict(x) for x in DEMO.scheduled]
    long_run = _next_long_run()
    day, old = str(long_run["date"])[:10], app_routes._display(long_run["name"])
    call = ("change_run_day", {"date": day, "name": "Easy run 6 km", "steps": [{"type": "interval", "distance_meters": 6000, "pace": ["5:15", "5:40"]}]})

    def ask(tools: list) -> list:
        use_script([{"text": "", "tools": tools}, {"text": "I've proposed 6 km for that day."}])
        return events(client.post("/app/api/chat/send", headers=bart, json={"text": "make my long run shorter, 6 km"}).text)

    try:
        changed_card_checks(client, bart, day)
        client.post("/app/api/chat/new", headers=bart)
        got = ask([call, ("unschedule_workout", {"date": day, "schedule_id": long_run["schedule_id"]})])
        cards = [d for k, d in got if k == "pending"]
        check("a shorter run is one card: the new run on its day, the old one off",
              len(cards) == 1 and cards[0]["tool"] == "change_several" and "Put “Easy run 6 km” on" in cards[0]["text"]
              and f"Take “{old}” off" in cards[0]["text"] and "6 km" in cards[0]["text"], str(got)[:500])
        check("and it shows the day before and after", cards and cards[0]["diff"][0]["date"] == day and old in cards[0]["diff"][0]["before"]
              and "Easy run 6 km" in cards[0]["diff"][0]["after"] and old not in cards[0]["diff"][0]["after"], str(cards)[:500])
        server.schedule_workout, server.get_session = REAL_SCHEDULE, REAL_SESSION
        # The new run can't be put on its day: the old one stays.
        async def refused(*_a: Any, **_k: Any) -> dict:
            return {"error": "Garmin is down."}
        server.schedule_workout = refused
        r = client.post("/app/api/chat/action", headers=bart, json={"id": cards[0]["id"], "decision": "confirm"}).json()
        check("when the new run can't go on, the old one is never taken off", r["status"] == "failed"
              and any(str(x.get("id")) == str(long_run["schedule_id"]) or str(x.get("date"))[:10] == day for x in DEMO.scheduled), str(r)[:400])
        server.schedule_workout = REAL_SCHEDULE
        cards = [d for k, d in ask([call]) if k == "pending"]
        r = client.post("/app/api/chat/action", headers=bart, json={"id": cards[0]["id"], "decision": "confirm"}).json()
        left = [x for x in DEMO.scheduled if str(x.get("date"))[:10] == day]
        check("confirmed, the day has the new run and only that one", r["status"] == "done" and len(left) == 1
              and str(left[0].get("id")) != str(long_run["schedule_id"]), [r, left])
        bad = ask([("change_run_day", {**call[1], "date": (date.today() + timedelta(days=300)).isoformat()})])
        check("a day with no run gets no card", not [d for k, d in bad if k == "pending"], str(bad)[:300])
    finally:
        server.schedule_workout, server.get_session = faked
        DEMO.scheduled = before
        forget_plans()


def changed_card_checks(client: Any, bart: dict[str, str], day: str) -> None:
    """Dec 23: with 5 km on the card, "6k please" was answered "I've proposed 6 km" with no tool called."""
    g = chat_pilot.reply_guard
    card = "Put “Easy run 5 km” on Thursday 24 Dec (5 km at 5:15 to 5:40/km)\nTake “Easy run 8 km” off Thursday 24 Dec"
    new = lambda said, asked: g.new_change(said, asked, card)
    check("a distance just asked for and on no card is a new change",
          new("I've proposed changing Thursday's run to 6 km at 5:15 to 5:40 per km, replacing the 8 km.", "Yes, 6k please")
          and new("I've proposed cutting it from 8 km to 6 km.", "make it 6") and new("I've proposed moving it to Friday.", "Friday then")
          and new("I've proposed a 6.5 km run.", "6.5km"))
    check("nor when the run it was comes first, whatever stands before the new distance (Dec 30)",
          new("I've proposed changing Thursday from the 16 km long run to an easy 10 km, and leaving every other run as it is.", "just make it 10k")
          and new("I've proposed swapping Thursday's 16 km long run for an easy 10 km at 5:15 to 5:40 per km.", "10k")
          and not new("I've proposed changing Thursday from the 16 km long run to an easy 5 km.", "why not 16?"))
    check("what the card has, or nobody asked for, is not",
          not new("I've proposed 5 km for Thursday.", "5k please") and not new("I've proposed 5 km rather than 6 km.", "why not 6?")
          and not new("I've proposed moving it to Thursday.", "Thursday") and not new("I've proposed 6 km.", "thanks")
          and not new("I've proposed 5 km at 5:15 to 5:40 per km.", "is 5:40 ok?"))

    def run(km: int) -> tuple:
        return "change_run_day", {"date": day, "name": f"Easy run {km} km", "steps": [{"type": "interval", "distance_meters": km * 1000, "pace": ["5:15", "5:40"]}]}

    def say(text: str, script: list) -> tuple:
        scripted = use_script(script)
        got = events(client.post("/app/api/chat/send", headers=bart, json={"text": text}).text)
        rows = client.get("/app/api/chat", headers=bart).json()["messages"]
        return scripted, [d for k, d in got if k == "pending"], rows

    claim = "I've proposed 6 km for that day. This replaces the 5 km change I proposed earlier."
    client.post("/app/api/chat/new", headers=bart)
    _, first, _ = say("make it shorter", [{"text": "", "tools": [run(5)]}, {"text": "I've proposed 5 km for that day."}])
    scripted, cards, rows = say("6k please", [{"text": claim}, {"text": "", "tools": [run(6)]}, {"text": "I've proposed 6 km for that day."}])
    check("a new distance claimed with only the old card: told once, and the new card is made",
          scripted.notes == [chat_pilot.CHANGED_NUDGE] and len(cards) == 1 and "Easy run 6 km" in cards[0]["text"], [scripted.notes, cards])
    check("and the reply says it once, with no correction",
          [m for m in rows if m["role"] == "assistant"][-1]["text"] == "I've proposed 6 km for that day.", rows[-2:])
    status = {m["id"]: m["status"] for m in rows if m["role"] == "action"}
    check("the card it replaces can't be confirmed as well", status[first[0]["id"]] == "expired" and status[cards[0]["id"]] == "pending", status)
    r = client.post("/app/api/chat/action", headers=bart, json={"id": first[0]["id"], "decision": "confirm"}).json()
    check("and says so when tapped", r["status"] == "expired", r)
    client.post("/app/api/chat/new", headers=bart)
    say("make it shorter", [{"text": "", "tools": [run(5)]}, {"text": "I've proposed 5 km for that day."}])
    scripted, cards, rows = say("6k please", [{"text": claim}, {"text": claim}])
    check("told, and still no new card: the reply says the card is the earlier one",
          len(scripted.notes) == 1 and not cards and rows[-1]["text"] == g.CHANGED_LINE, [cards, rows[-1]])
    scripted, _, rows = say("is it on a card?", [{"text": "I've proposed 5 km for that day, on the card above."}])
    changed = "I've changed the card so only that day is affected: the 8 km becomes a 6 km easy run."
    scripted, cards, rows = say("Leave the other runs alone, just make that one 6k", [{"text": changed}, {"text": "", "tools": [run(6)]}, {"text": changed}])
    check("a card said to be changed, and wasn't: told once, the new card is made, and then it may say so",
          scripted.notes == [chat_pilot.CHANGED_NUDGE] and len(cards) == 1 and [m for m in rows if m["role"] == "assistant"][-1]["text"] == changed,
          [scripted.notes, cards, rows[-2:]])
    client.post("/app/api/chat/new", headers=bart)
    say("make it shorter", [{"text": "", "tools": [run(5)]}, {"text": "I've proposed 5 km for that day."}])
    scripted, _, rows = say("is it on a card?", [{"text": "I've proposed 5 km for that day, on the card above."}])
    check("the card that does wait can be spoken about", not scripted.notes and "5 km" in rows[-1]["text"], rows[-1])


def hard_days_checks(client: Any, bart: dict[str, str]) -> None:
    """Dec 23: the weekdays of the hard sessions changed for the weeks ahead: one call, one card of moves."""
    client.post("/app/api/chat/new", headers=bart)
    call = ("change_hard_days", {"hard": [{"day": "mon", "kind": "intervals"}, {"day": "fri", "kind": "threshold"}]})
    scripted = use_script([{"text": "", "tools": [call]}, {"text": "I've proposed Mondays and Fridays for your hard sessions."}])
    before = len(posted("coach_hard_days"))
    got = events(client.post("/app/api/chat/send", headers=bart, json={"text": "hard days Monday and Friday from now on"}).text)
    cards = [d for k, d in got if k == "pending"]
    told = json.loads(scripted.results[0][0][1])
    check("hard days on other weekdays are one card of moves", len(cards) == 1 and cards[0]["tool"] in ("change_several", "move_session")
          and "Move" in cards[0]["text"], [cards, told])
    check("the model is told which weeks it covers", "The card covers " in told.get("covers", ""), told)
    check("and it is counted, with numbers only", len(posted("coach_hard_days")) == before + 1
          and all(isinstance(posted("coach_hard_days")[-1]["properties"][k], int) for k in ("weeks", "moves", "later", "left")))
    check("the letters of a message name its language, and only then", chat_pilot.written_in("월요일은 쉬고 싶어요") == "Korean"
          and chat_pilot.written_in("明日は休みたいです") == "Japanese" and chat_pilot.written_in("Dienstag und Freitag") is None
          and chat_pilot.written_in("What does 역치 mean in my plan?") is None and chat_pilot.written_in("8") is None)
    check("asking for a language is not overruled", chat_pilot.tongue_note("영어로 답해줘") == "" and "Korean" in chat_pilot.tongue_note("월요일은 쉬고 싶어요"))
    scripted = use_script([{"text": "", "tools": [call]}, {"text": "월요일과 금요일로 옮기는 안을 올렸어요."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "앞으로 월요일과 금요일에 강하게 뛰고 싶어요"})
    check("a tool's answer to a Korean message ends by saying so", scripted.results[0][-1][1].endswith("Reply in Korean unless they asked for another language.]"),
          scripted.results[0][-1][1][-200:])
    # A reply in another language than theirs is not shown, and asked for once more.
    korean = "월요일은 쉬는 날로 두는 안을 올렸어요."
    english = "Monday is now free, and the hard session goes to Tuesday in each of those weeks."
    def said_to(text: str, *script: dict) -> tuple:
        scripted = use_script(list(script))
        got = events(client.post("/app/api/chat/send", headers=bart, json={"text": text}).text)
        return scripted, "".join(d["text"] for k, d in got if k == "delta"), client.get("/app/api/chat", headers=bart).json()["messages"][-1]
    before = len(posted("coach_wrong_language"))
    scripted, shown, last = said_to("월요일은 쉬고 싶어요", {"text": english}, {"text": korean})
    check("an English answer to a Korean message is never shown, and comes back in Korean", scripted.notes == [chat_pilot.ASTRAY_NUDGE.format(name="Korean")]
          and "Monday" not in shown and last["text"] == korean and posted("coach_wrong_language")[-1]["properties"]["to"] == "Korean"
          and len(posted("coach_wrong_language")) == before + 1, [scripted.notes, shown, last])
    scripted, shown, last = said_to("월요일은 쉬고 싶어요", {"text": english}, {"text": english})
    check("asked once only, so there is always an answer", len(scripted.notes) == 1 and last["text"] == english, last)
    scripted, shown, last = said_to("월요일은 쉬고 싶어요", {"text": korean})
    check("a Korean answer goes straight out", not scripted.notes and shown.strip() == korean and last["text"] == korean, [shown, last])
    scripted, shown, last = said_to("오늘 몇 km 뛰어요?", {"text": "8 km."})
    check("a few words with no letters of theirs are left alone", not scripted.notes and last["text"] == "8 km.", last)
    scripted, shown, last = said_to("영어로 답해줘", {"text": english})
    check("English asked for in Korean stays English", not scripted.notes and last["text"] == english, last)
    scripted, shown, last = said_to("How is Monday?", {"text": english})
    check("and an English message is not held to anything", not scripted.notes and last["text"] == english, last)
    scripted = use_script([{"text": "", "tools": [("change_hard_days", {})]}, {"text": "Which days?"}])
    got = events(client.post("/app/api/chat/send", headers=bart, json={"text": "change my hard days"}).text)
    check("with no day named there's no card, and the model is told to give them", not [1 for k, _ in got if k == "pending"]
          and "which weekdays" in scripted.results[0][0][1], scripted.results)


def several_checks(client: Any, bart: dict[str, str]) -> None:
    """Dec 22: a list of changes on one card, one Confirm, and what happens when one of them fails. Run on the
    demo calendar itself, through the real scheduling and session reads."""
    faked = server.schedule_workout, server.get_session
    server.schedule_workout, server.get_session = REAL_SCHEDULE, REAL_SESSION
    before = [dict(x) for x in DEMO.scheduled]
    try:
        _several_checks(client, bart)
    finally:
        server.schedule_workout, server.get_session = faked
        DEMO.scheduled = before
        forget_plans()


def _several_checks(client: Any, bart: dict[str, str]) -> None:
    use_script([{"text": "Fine."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "what's on my plan"})
    soon = (date.today() + timedelta(days=1)).isoformat()
    ahead = [x for w in SEEN_PLAN[-1].get("weeks") or [] for x in w.get("sessions") or []
             if str(x.get("date"))[:10] >= soon and x.get("schedule_id") and x.get("type") != "race"
             and not str(x.get("status")).startswith("done")]
    days = [str(x["date"])[:10] for x in ahead]
    a, b = [x for x in ahead if days.count(str(x["date"])[:10]) == 1][:2]
    da, db = str(a["date"])[:10], str(b["date"])[:10]
    swap = ("change_several", {"changes": [{"action": "move", "date": da, "schedule_id": a["schedule_id"], "to": db},
                                           {"action": "move", "date": db, "schedule_id": b["schedule_id"], "to": da}]})

    def propose(call: tuple) -> dict:
        # Proposed twice: a week the rules would stop at comes back once, and the runner has asked for exactly this.
        use_script([{"text": "", "tools": [call]}, {"text": "", "tools": [call]}, {"text": "Proposed, waiting for your Confirm."}])
        got = events(client.post("/app/api/chat/send", headers=bart, json={"text": "swap those two"}).text)
        cards = [d for k, d in got if k == "pending"]
        check("a swap is one card", len(cards) == 1 and cards[0]["tool"] == "change_several", str(got)[:400])
        return cards[0]

    # The same swap sent as two moves in one answer (Dec 22): still one card, and each call gets its answer.
    pair = [("move_session", {"date": da, "schedule_id": a["schedule_id"], "to": db}),
            ("move_session", {"date": db, "schedule_id": b["schedule_id"], "to": da})]
    scripted = use_script([{"text": "", "tools": pair}, {"text": "", "tools": pair}, {"text": "Proposed, waiting for your Confirm."}])
    got = events(client.post("/app/api/chat/send", headers=bart, json={"text": "swap them"}).text)
    cards = [d for k, d in got if k == "pending"]
    check("a swap sent as two moves is one card", len(cards) == 1 and cards[0]["tool"] == "change_several"
          and cards[0]["text"].startswith("Make 2 changes:"), str(got)[:400])
    names = {d["date"]: (d["before"], d["after"]) for d in cards[0]["diff"]} if cards else {}
    check("and each day ends with the other's session, not both", set(names) == {da, db}
          and names[da][1] == names[db][0] and names[db][1] == names[da][0], str(names))
    check("each of the two calls is answered", all(len(r) == 2 and r[0][0] != r[1][0] for r in scripted.results), str(scripted.results)[:300])
    if cards:
        client.post("/app/api/chat/action", headers=bart, json={"id": cards[0]["id"], "decision": "decline"})
    apart = [pair[0], ("move_session", {"date": db, "schedule_id": 999999999, "to": da})]
    use_script([{"text": "", "tools": apart}, {"text": "Proposed, waiting for your Confirm."}])
    got = events(client.post("/app/api/chat/send", headers=bart, json={"text": "swap them"}).text)
    check("two moves that can't be one list are answered one by one", not [d for k, d in got if k == "pending" and d["tool"] == "change_several"], str(got)[:400])
    for d in [d for k, d in got if k == "pending"]:
        client.post("/app/api/chat/action", headers=bart, json={"id": d["id"], "decision": "decline"})

    before = [dict(x) for x in DEMO.scheduled]
    card = propose(swap)
    check("the card lists both changes and shows both days before and after",
          card["text"].startswith("Make 2 changes:\n1. Move ") and "\n2. Move " in card["text"] and [d["date"] for d in card["diff"]] == sorted([da, db]), str(card))
    check("nothing on Garmin before Confirm", DEMO.scheduled == before)
    SENT.clear()
    r = client.post("/app/api/chat/action", headers=bart, json={"id": card["id"], "decision": "confirm"})
    now = {(s["date"], s["workoutId"]) for s in DEMO.scheduled}
    check("one Confirm makes both", r.status_code == 200 and (db, int(a["workout_id"])) in now and (da, int(b["workout_id"])) in now
          and len(DEMO.scheduled) == len(before), r.text[:400])
    check("and says it was read back", r.json()["status"] == "done" and r.json()["partial"] is False and r.json()["verified"] == "yes"
          and r.json()["message"].startswith("Done, and I checked all 2"), r.text[:400])
    sent = [mine(e) for e in posted("chat_write_confirmed")]
    check("the event counts the steps, with no names", sent and sent[-1].get("steps") == 2 and sent[-1].get("steps_made") == 2
          and app_routes._display(a["name"]) not in json.dumps(sent), str(sent))
    check("a second Confirm changes nothing", client.post("/app/api/chat/action", headers=bart, json={"id": card["id"], "decision": "confirm"}).status_code != 200
          or len(DEMO.scheduled) == len(before))

    # Back again, and this time Garmin refuses the second day: the first stands, the second session is put back.
    use_script([{"text": "Fine."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "what's on my plan"})
    rows = {str(x.get("workout_id")) + str(x.get("date"))[:10]: x for w in SEEN_PLAN[-1]["weeks"] for x in w.get("sessions") or []}
    a2, b2 = rows[str(a["workout_id"]) + db], rows[str(b["workout_id"]) + da]
    card = propose(("change_several", {"changes": [{"action": "move", "schedule_id": a2["schedule_id"], "to": da},
                                                   {"action": "move", "schedule_id": b2["schedule_id"], "to": db}]}))
    real = server.schedule_workout

    async def refuses(workout_id: Any, date: str) -> dict:
        return {"error": "Garmin said no."} if int(workout_id) == int(b["workout_id"]) and date == db else await real(workout_id, date)

    server.schedule_workout = refuses
    try:
        r = client.post("/app/api/chat/action", headers=bart, json={"id": card["id"], "decision": "confirm"})
    finally:
        server.schedule_workout = real
    got = r.json()
    now = {(s["date"], s["workoutId"]) for s in DEMO.scheduled}
    check("one refused: the answer says one of two, and which", r.status_code == 200 and got["partial"] is True
          and got["message"].startswith("1 of 2 changes were made") and "It's back on its old day." in got["message"], r.text[:500])
    check("the refused session isn't lost: it's back on the day it was on", (da, int(b["workout_id"])) in now and (da, int(a["workout_id"])) in now
          and len(DEMO.scheduled) == len(before), str(sorted(now))[:300])
    shown = [m for m in client.get("/app/api/chat", headers=bart).json()["messages"] if m.get("id") == card["id"]][0]
    check("the card keeps how each ended when the chat is opened again", shown.get("partial") is True and shown["text"].startswith("1 of 2 changes made:")
          and shown["text"].endswith(": didn't go through") and "diff" not in shown, str(shown))

    # The native app makes changes only through its own review and watch confirm (Dec 22): the card carries the list as a
    # proposal, its queue sends each step, and the server is told once all of it went.
    use_script([{"text": "Fine."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "what's on my plan"})
    ahead = [x for w in SEEN_PLAN[-1]["weeks"] for x in w.get("sessions") or [] if str(x.get("date"))[:10] >= soon and x.get("schedule_id")
             and x.get("type") != "race" and not str(x.get("status")).startswith("done")]
    days = [str(x["date"])[:10] for x in ahead]
    alone = [x for x in ahead if days.count(str(x["date"])[:10]) == 1]
    c = alone[0]
    # Two different workouts: on a Saturday the first two are the same easy run, which a list can't add twice.
    d = next(x for x in alone if x["workout_id"] != c["workout_id"])
    dc, dd = str(c["date"])[:10], str(d["date"])[:10]
    card = propose(("change_several", {"changes": [{"action": "move", "schedule_id": c["schedule_id"], "to": dd},
                                                   {"action": "move", "schedule_id": d["schedule_id"], "to": dc}]}))
    view = card.get("proposal") or {}
    check("the card carries the list for the app's own review: each move a remove then an add of one session",
          [(o["kind"], o["sessionId"], o["date"]) for o in view.get("ops") or []]
          == [("remove", f"g{c['schedule_id']}", dc), ("add", f"g{c['schedule_id']}", dd),
              ("remove", f"g{d['schedule_id']}", dd), ("add", f"g{d['schedule_id']}", dc)]
          and view["id"].startswith("swap:") and view["title"] == "2 sessions change" and view["subtitle"] == "2 moved.", str(view)[:600])
    check("and it is there when the chat is opened again", [m for m in client.get("/app/api/chat", headers=bart).json()["messages"]
                                                            if m.get("id") == card["id"]][0].get("proposal") == view)
    sent_ops = [client.post("/app/api/v1/watch/ops", headers=bart, json={"id": f"{view['id']}@9:{i}", "kind": o["kind"],
                                                                         "session_id": o["sessionId"], "date": o["date"]})
                for i, o in enumerate(view["ops"])]
    now = {(s["date"], s["workoutId"]) for s in DEMO.scheduled}
    check("the app's queue makes the swap with those steps, and nothing is on two days", all(r.status_code == 200 for r in sent_ops)
          and (dd, int(c["workout_id"])) in now and (dc, int(d["workout_id"])) in now and len(DEMO.scheduled) == len(before),
          str([r.text for r in sent_ops])[:400])
    r = client.post("/app/api/chat/action", headers=bart, json={"id": card["id"], "decision": "applied"})
    check("told it was sent, the card settles without running again", r.status_code == 200 and r.json()["status"] == "done"
          and r.json()["message"].startswith("Sent from the app: all 2 changes.") and len(DEMO.scheduled) == len(before), r.text)
    r = client.post("/app/api/chat/action", headers=bart, json={"id": card["id"], "decision": "confirm"})
    check("and a Confirm after it changes nothing", {(s["date"], s["workoutId"]) for s in DEMO.scheduled} == now, r.text[:200])
    # On two days: some days of the week the two sessions are the same workout, which can't go on one day twice.
    card = propose(("change_several", {"changes": [
        {"action": "add", "workout_id": c["workout_id"], "date": soon}, {"action": "add", "workout_id": d["workout_id"], "date": dc if dc != soon else dd}]}))
    check("a list with a workout to add has no such review: the app finishes it in Plan", "proposal" not in card, str(card)[:300])

    # One move is the same (Dec 22): the app reviews and sends it, and the web app's Confirm still runs the stored call.
    use_script([{"text": "Fine."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "what's on my plan"})
    rows = {(str(x.get("workout_id")), str(x.get("date"))[:10]): x for w in SEEN_PLAN[-1]["weeks"] for x in w.get("sessions") or []}
    one = rows[(str(c["workout_id"]), dd)]

    def single(call: tuple) -> dict:
        use_script([{"text": "", "tools": [call]}, {"text": "", "tools": [call]}, {"text": "Proposed."}])
        got = events(client.post("/app/api/chat/send", headers=bart, json={"text": "change that one"}).text)
        cards = [x for k, x in got if k == "pending"]
        check("one change is one card", len(cards) == 1 and cards[0]["tool"] == call[0], str(got)[:400])
        return cards[0]

    card = single(("move_session", {"date": dd, "schedule_id": one["schedule_id"], "to": dc}))
    view = card.get("proposal") or {}
    check("a single move carries the app's review too", [(o["kind"], o["sessionId"], o["date"]) for o in view.get("ops") or []]
          == [("remove", f"g{one['schedule_id']}", dd), ("add", f"g{one['schedule_id']}", dc)] and view["title"] == "1 session changes", str(view)[:400])
    for i, o in enumerate(view["ops"]):
        client.post("/app/api/v1/watch/ops", headers=bart, json={"id": f"{view['id']}@9:{i}", "kind": o["kind"], "session_id": o["sessionId"], "date": o["date"]})
    r = client.post("/app/api/chat/action", headers=bart, json={"id": card["id"], "decision": "applied"})
    now = {(s["date"], s["workoutId"]) for s in DEMO.scheduled}
    check("sent from the app, it is moved once and the card settles", r.json().get("status") == "done"
          and r.json()["message"].startswith("Changed from the app.") and (dc, int(c["workout_id"])) in now and len(DEMO.scheduled) == len(before), r.text)
    use_script([{"text": "Fine."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "what's on my plan"})
    rows = {(str(x.get("workout_id")), str(x.get("date"))[:10]): x for w in SEEN_PLAN[-1]["weeks"] for x in w.get("sessions") or []}
    one = rows[(str(c["workout_id"]), dc)]
    card = single(("unschedule_workout", {"schedule_id": one["schedule_id"], "date": dc}))
    check("a single removal carries it too", [o["kind"] for o in (card.get("proposal") or {}).get("ops") or []] == ["remove"], str(card)[:400])
    r = client.post("/app/api/chat/action", headers=bart, json={"id": card["id"], "decision": "confirm"})
    check("and the web app's Confirm still runs the stored call", r.status_code == 200 and r.json()["status"] == "done"
          and len(DEMO.scheduled) == len(before) - 1, r.text[:300])


def direct_checks(client: Any, bart: dict[str, str]) -> None:
    """Dec 22: a move or swap inside one week, asked for, is made in the reply and can be undone; the rest keep their card."""
    faked = server.schedule_workout, server.get_session
    server.schedule_workout, server.get_session = REAL_SCHEDULE, REAL_SESSION
    before = [dict(x) for x in DEMO.scheduled]
    try:
        _direct_checks(client, bart)
    finally:
        server.schedule_workout, server.get_session = faked
        DEMO.scheduled = before
        forget_plans()


def _direct_checks(client: Any, bart: dict[str, str]) -> None:
    from garmin_mcp import coach_direct, coach_offers

    def said(text: str, steps: list[dict], **more: Any) -> tuple[list, Scripted]:
        scripted = use_script(steps)
        got = events(client.post("/app/api/chat/send", headers=bart, json={"text": text, "direct": True, **more}).text)
        return got, scripted

    def of(got: list, kind: str) -> list[dict]:
        return [d for k, d in got if k == kind]

    def calendar() -> list[tuple]:
        return sorted((x["date"], x["workoutId"]) for x in DEMO.scheduled)

    def shown(action_id: int) -> dict:
        return [m for m in client.get("/app/api/chat", headers=bart).json()["messages"] if m.get("id") == action_id][0]

    def act(action_id: int, decision: str = "undo") -> Any:
        return client.post("/app/api/chat/action", headers=bart, json={"id": action_id, "decision": decision})

    # The first move and the first swap the rules let through on the demo plan, whatever day this runs on.
    said("what's on my plan", [{"text": "Fine."}])
    plan, today = SEEN_PLAN[-1], date.today()
    ahead = [x for x in coach_offers.sessions(plan) if str(x["date"])[:10] >= today.isoformat() and x.get("schedule_id")]

    def step(x: dict, to: str) -> dict:
        return {"action": "move", "date": str(x["date"])[:10], "to": to, "schedule_id": x["schedule_id"], "name": app_routes._display(x["name"])}

    def week(x: dict) -> list[str]:
        d = date.fromisoformat(str(x["date"])[:10])
        return [(d - timedelta(days=d.weekday() - n)).isoformat() for n in range(7)]

    one = next(st for x in ahead for d in week(x) if d != str(x["date"])[:10] and coach_direct.why_card([st := step(x, d)], plan, today) is None)
    swap = next(st for x in ahead for y in ahead if str(x["date"])[:10] < str(y["date"])[:10]
                and coach_direct.why_card(st := [step(x, str(y["date"])[:10]), step(y, str(x["date"])[:10])], plan, today) is None)
    move = ("move_session", {"date": one["date"], "to": one["to"], "schedule_id": one["schedule_id"], "asked": True})
    start = calendar()

    SENT.clear()
    got, scripted = said("move that one", [{"text": "", "tools": [move]}, {"text": "I've moved it. You can undo it on the card."}])
    made = of(got, "made")
    check("a quick move is made in the reply: shown as being made, then done with Undo",
          [m["status"] for m in made] == ["running", "done"] and made[1]["undo"] is True and made[0]["id"] == made[1]["id"]
          and not of(got, "pending"), str(got)[:600])
    check("the calendar has it on the new day, once", calendar() != start and len(calendar()) == len(start)
          and any(d == one["to"] for d, _ in set(calendar()) - set(start)), str(set(calendar()) ^ set(start)))
    check("the model is told it is done, and may say so", '"status": "done"' in scripted.results[0][0][1]
          and "".join(d["text"] for d in of(got, "delta")) == "I've moved it. You can undo it on the card.", str(scripted.results)[:300])
    check("the model is told how quick reschedules work, and its tools take asked", chat_pilot.DIRECT_NOTE in scripted.system
          and all("asked" in t["parameters"]["properties"] for t in scripted.tools if t["name"] in coach_direct.TOOLS))
    card = shown(made[1]["id"])
    check("reopened, the card still shows the change and Undo", card["status"] == "done" and card["direct"] and card["undo"]
          and card["text"].startswith("Moved “"), str(card))
    sent = [mine(e) for e in posted("coach_change_applied")]
    check("counted with no names", len(sent) == 1 and sent[0]["steps"] == 1 and sent[0]["readback"] == "yes" and one["name"] not in json.dumps(sent), str(sent))

    r = act(made[1]["id"])
    check("Undo puts it back", r.status_code == 200 and r.json()["undone"] is True and calendar() == start and r.json()["message"].startswith("Undone. "), r.text)
    check("a second Undo changes nothing", act(made[1]["id"]).status_code == 409 and calendar() == start)
    card = shown(made[1]["id"])
    check("the card says it was undone, and an older app reads it as cancelled", card["status"] == "declined" and card["undone"] is True and "undo" not in card, str(card))
    got, scripted = said("thanks", [{"text": "Any time."}])
    check("the next turn knows it was undone", any("undone by the runner" in h["text"] for h in scripted.history), str(scripted.history)[-400:])

    # Words said before the move was made only pointed at it; the line about Undo is never cut as a repeat.
    said("what's on my plan", [{"text": "Fine."}])
    again = next(x for x in coach_offers.sessions(SEEN_PLAN[-1]) if str(x["date"])[:10] == one["date"] and app_routes._display(x["name"]) == one["name"])
    got, _ = said("move that one", [{"text": "I've proposed that day. That keeps one run on it.", "tools": [
        ("move_session", {**move[1], "schedule_id": again["schedule_id"]})]}, {"text": "It's moved. You can undo it on the card."}])
    words = "".join(d["text"] for d in of(got, "delta")).strip()
    check("the reply is what was made, with its Undo line, and nothing from before it", words == "It's moved. You can undo it on the card.", words)
    act(of(got, "made")[1]["id"])

    # A swap, as two moves in one answer: one change, made whole.
    said("what's on my plan", [{"text": "Fine."}])
    now = {(app_routes._display(x["name"]), str(x["date"])[:10]): x["schedule_id"] for x in coach_offers.sessions(SEEN_PLAN[-1])}
    pair = [("move_session", {"date": x["date"], "to": x["to"], "schedule_id": now[(x["name"], x["date"])], "asked": True}) for x in swap]
    got, _ = said("swap those two", [{"text": "", "tools": pair}, {"text": "Swapped."}])
    made = of(got, "made")
    check("a swap is one change, made whole", len(made) == 2 and made[1]["status"] == "done" and made[1]["tool"] == "change_several"
          and len(calendar()) == len(start) and calendar() != start, str(got)[:600])
    real = server.schedule_workout

    server.schedule_workout = refuses_once(real)
    try:
        r = act(made[1]["id"])
    finally:
        server.schedule_workout = real
    check("an Undo Garmin refuses says so and can be tried again", r.status_code == 502 and "couldn't undo" in r.json()["error"] and r.json()["undo"] is True, r.text)
    check("and the card still offers it", shown(made[1]["id"]).get("undo") is True)

    # A swap that began as one move onto a day with a run: sent back once, then made if the runner asked for a swap.
    r = act(made[1]["id"])
    check("tried again, it works, though the session has a new id since", r.status_code == 200 and r.json()["undone"] is True and calendar() == start, r.text)
    for asked in (False, True):
        said("what's on my plan", [{"text": "Fine."}])
        now = {(app_routes._display(x["name"]), str(x["date"])[:10]): x["schedule_id"] for x in coach_offers.sessions(SEEN_PLAN[-1])}
        both = [{"action": "move", "date": x["date"], "to": x["to"], "schedule_id": now[(x["name"], x["date"])]} for x in swap]
        chat_pilot._busy_day_problem = BUSY_DAY
        got, scripted = said("swap those two", [
            {"text": "", "tools": [("move_session", {**{k: both[0][k] for k in ("date", "to", "schedule_id")}, "asked": True})]},
            {"text": "", "tools": [("change_several", {"changes": both, **({"asked": True} if asked else {})})]}, {"text": "Swapped."}])
        chat_pilot._busy_day_problem = lambda *_: None
        check("a move onto a day with a run is sent back, saying when to pass asked", chat_pilot.BUSY_ASKED.strip() in scripted.results[0][0][1], str(scripted.results)[:500])
        kinds = [k for k, _ in got]
        check(f"then the swap is {'made' if asked else 'put on a card'}", ("made" in kinds, "pending" in kinds) == (asked, not asked), str(got)[:500])
        act(of(got, "made" if asked else "pending")[-1]["id"], "undo" if asked else "decline")

    # What keeps its card.
    said("what's on my plan", [{"text": "Fine."}])
    plan = SEEN_PLAN[-1]
    ahead = [x for x in coach_offers.sessions(plan) if str(x["date"])[:10] >= today.isoformat() and x.get("schedule_id")]
    one = next(st for x in ahead for d in week(x) if d != str(x["date"])[:10] and coach_direct.why_card([st := step(x, d)], plan, today) is None)
    args = {"date": one["date"], "to": one["to"], "schedule_id": one["schedule_id"]}
    held = calendar()

    def carded(label: str, text: str, call: dict, **more: Any) -> None:
        got, _ = said(text, [{"text": "", "tools": [("move_session", call)]}, {"text": "Proposed, waiting for your Confirm."}], **more)
        cards = of(got, "pending")
        check(f"{label} keeps its Confirm card", len(cards) == 1 and not of(got, "made") and calendar() == held, str(got)[:400])
        for c in cards:
            act(c["id"], "decline")

    carded("a move the model came up with itself", "I'm tired this week", args)
    carded("a question about whether to", "should I move it?", {**args, "asked": True})
    carded("an app that can't show Undo", "move that one", {**args, "asked": True}, direct=False)
    far = (date.fromisoformat(week(ahead[0])[0]) + timedelta(days=8)).isoformat()
    if far != one["date"]:
        carded("a move to another week", "move that one", {"date": str(ahead[0]["date"])[:10], "to": far, "schedule_id": ahead[0]["schedule_id"], "asked": True})
    os.environ["CHAT_DIRECT_MOVES"] = "0"
    try:
        carded("with the switch off, everything", "move that one", {**args, "asked": True})
    finally:
        os.environ.pop("CHAT_DIRECT_MOVES")

    # Garmin refuses the move itself: nothing is claimed, and the session is still there.
    server.schedule_workout = refuses_once(real)
    try:
        got, scripted = said("move that one", [{"text": "", "tools": [("move_session", {**args, "asked": True})]}, {"text": "I've moved it."}])
    finally:
        server.schedule_workout = real
    made = of(got, "made")
    check("a refused move is shown as not made, with no Undo", made[-1]["status"] == "failed" and not made[-1]["undo"] and calendar() == held, str(made)[-400:])
    check("and the reply can't say it was", "I've moved it" not in "".join(d["text"] for d in of(got, "delta")), str(of(got, "delta")))

    # Moved again since: Undo leaves it alone. (Put back after the refusal, the session has a new schedule_id.)
    said("what's on my plan", [{"text": "Fine."}])
    args["schedule_id"] = next(x["schedule_id"] for x in coach_offers.sessions(SEEN_PLAN[-1])
                               if str(x["date"])[:10] == one["date"] and app_routes._display(x["name"]) == one["name"])
    got, _ = said("move that one", [{"text": "", "tools": [("move_session", {**args, "asked": True})]}, {"text": "Moved."}])
    made = of(got, "made")
    new = [x for x in DEMO.scheduled if (x["date"], x["workoutId"]) in set(calendar()) - set(held)]
    DEMO.scheduled.remove(new[0])
    forget_plans()
    gone = calendar()
    r = act(made[-1]["id"])
    check("a session changed since is left alone", r.status_code == 409 and "isn't where I put it" in r.json()["error"] and r.json()["undo"] is False
          and calendar() == gone, r.text)


def refuses_once(real: Any) -> Any:
    """schedule_workout that refuses its first call, then works (so the session goes back on its old day)."""
    left = [1]

    async def schedule(workout_id: Any, date: str) -> dict:
        if left:
            left.pop()
            return {"error": "Garmin said no."}
        return await real(workout_id, date)

    return schedule


def _next_long_run() -> dict:
    """The demo plan's next long run from tomorrow on, as the last turn read it: a session a move can be checked against."""
    plan = SEEN_PLAN[-1]
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    for w in plan.get("weeks") or []:
        for s in w.get("sessions") or []:
            if str(s.get("date"))[:10] >= tomorrow and "long" in str(s.get("name")).lower():
                return s
    raise AssertionError("the demo plan has no long run ahead")


def scope_checks(client: TestClient, bart: dict, bart_token: str) -> None:
    """Coach's planning scope (Dec 8, coach_scope.py): one-offs and changes to the plan there are Coach's,
    with the days they touch before and after; a whole plan, a race build or a block is handed on with two
    buttons and no workouts. Invented examples only: never a real runner's words."""
    from garmin_mcp import coach_scope

    uploads = len(DEMO.uploaded)
    SENT.clear()
    real_get_plan = server.get_plan

    async def seen_get_plan(*a, **k):
        got = await real_get_plan(*a, **k)
        SEEN_PLAN.append(got)
        return got

    seen_get_plan.__wrapped__ = real_get_plan.__wrapped__   # get_session reads the plan underneath it
    server.get_plan = seen_get_plan
    # Eval 1: "make me a marathon plan for April" -> the handoff, and no workout, even when the model tries.
    scripted = use_script([{"text": "", "tools": [("create_workout", {"name": "Long run 30 km", "steps": [
        {"type": "interval", "distance_meters": 30000, "open": True}], "date": "tomorrow"})]},
        {"text": "Plan builds a marathon block for you. For something custom, ask Claude or ChatGPT."}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "make me a marathon plan for April"})
    got = events(r.text)
    kinds = [k for k, _ in got]
    hand = [d for k, d in got if k == "handoff"]
    check("eval: a marathon plan for April is handed on: the buttons, and no card",
          len(hand) == 1 and "pending" not in kinds and kinds[-1] == "done", str(kinds))
    check("the model is offered no tools for it, and a tool it asks for anyway is refused",
          scripted.tools == [] and scripted.results and scripted.results[0][0][2] is True
          and "No tools" in scripted.results[0][0][1], str(scripted.results)[:200])
    check("nothing reached Garmin", len(DEMO.uploaded) == uploads)
    h = hand[0] if hand else {}
    check("the handoff says why, and is prefilled with the race and its month",
          h.get("reason") == "race" and h.get("prefill", {}).get("dist") == "marathon"
          and h.get("prefill", {}).get("month", "").endswith("-04"), json.dumps(h)[:300])
    check("the demo runner has a plan running: Start a new plan in Plan, never over the top of it",
          h.get("has_plan") is True and h["primary"] == {"target": "plan_builder", "label": "Start a new plan in Plan", "replace": True},
          json.dumps(h.get("primary")))
    check("the second button is Ask Claude or ChatGPT, to the connect guide when neither is connected",
          h["secondary"]["label"] == "Ask Claude or ChatGPT" and h["secondary"]["target"] == "llm"
          and h["secondary"]["connected"] is False and h["secondary"]["url"] == chat_pilot.CONNECT_GUIDE_URL, json.dumps(h["secondary"]))
    check("the reply is told to be a sentence or two, and that a plan is running",
          "one or two short sentences" in scripted.system and "already have a plan running" in scripted.system)
    shown = [mine(e) for e in posted("coach_handoff_shown")]
    check("coach_handoff_shown: one a button, with the target and the reason, and no words",
          sorted(p["target"] for p in shown) == ["llm", "plan_builder"] and all(p["reason"] == "race" for p in shown)
          and not any("April" in json.dumps(p) or "marathon" in json.dumps(p) for p in shown), str(shown))
    thread = client.get("/app/api/chat", headers=bart).json()["messages"]
    again = [m for m in thread if m["role"] == "handoff"]
    check("opening the thread again shows the same buttons", again and again[-1]["handoff"]["primary"] == h["primary"]
          and again[-1]["id"] == h["id"], json.dumps(again[-1:])[:200])
    r = client.post("/app/api/chat/handoff", headers=bart, json={"id": h["id"], "target": "plan_builder"})
    clicked = [mine(e) for e in posted("coach_handoff_clicked")]
    check("a tap is counted as coach_handoff_clicked with its target alone",
          r.status_code == 200 and clicked == [{"target": "plan_builder"}], f"{r.status_code} {clicked}")
    for bad in ({"id": h["id"], "target": "somewhere"}, {"id": 0, "target": "llm"}):
        check(f"a tap on nothing real is refused ({bad})",
              client.post("/app/api/chat/handoff", headers=bart, json=bad).status_code == 404)

    # The app's own Ask the coach questions get the buttons too (Dec 30): they gave words alone.
    from garmin_mcp import app as app_mod
    ask = lambda text, where, **more: [d for k, d in events(client.post("/app/api/chat/send", headers=bart, json={  # noqa: E731
        "text": text, "source": "ask", "where": where, **more}).text) if k == "handoff"]
    real_here = app_mod.builds_here
    app_mod.builds_here = lambda: True
    try:
        for text, where in (("Help me set a goal race and build a plan to it.", "you"), (app_mod.BUILD_COACH, "plan")):
            scripted = use_script([{"text": "Plan builds it with you."}])
            check(f"a plan asked for from {where}'s own button gets the buttons, and no tools",
                  len(ask(text, where)) == 1 and scripted.tools == [])
        use_script([{"text": "Plan builds it from that race."}])
        r = client.post("/app/api/chat/send", headers=bart, json={"text": "A half marathon on 26 April"})
        check("and the race typed straight after goes to the builder", [d["prefill"].get("dist") for k, d in events(r.text) if k == "handoff"] == ["half"])
        use_script([{"text": "Which race?"}])
        check("changing the goal race is still Coach's", ask("I'd like to change my goal race.", "you") == [])
        use_script([{"text": "It fits."}])
        check("a question about one session stays Coach's", ask("Build me a plan for my race around this", "session",
                                                                 context={"date": date.today().isoformat()}) == [])
        app_mod.builds_here = lambda: False
        use_script([{"text": "Tell me about the race."}])
        check("where the builder isn't offered, Coach answers as before", ask(app_mod.BUILD_COACH, "plan") == [])
    finally:
        app_mod.builds_here = real_here

    # A model that says nothing: one plain line above the buttons, never an empty bubble.
    use_script([{"text": ""}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "Build me a 12 week block"})
    said = "".join(d.get("text", "") for k, d in events(r.text) if k == "delta")
    check("with no words from the model, the plain line still says where to go",
          said == chat_pilot.HANDOFF_LINE_HAS_PLAN, said)

    # The race they're asked for goes to the builder: the answer straight after the buttons is handed on too (Dec 29).
    scripted = use_script([{"text": "Plan builds it from that race."}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "A half marathon on 26 April"})
    got = [d for k, d in events(r.text) if k == "handoff"]
    check("the answer to the buttons' question comes back as buttons, filled in, with nothing left to ask",
          len(got) == 1 and got[0]["prefill"].get("dist") == "half" and got[0]["prefill"].get("date", "").endswith("-04-26")
          and "Ask nothing" in scripted.system and scripted.tools == [], json.dumps(got)[:300])
    scripted = use_script([{"text": "It's there now."}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "thanks"})
    check("a thank-you after the buttons is not a plan", not [k for k, _ in events(r.text) if k == "handoff"])
    check("no race known: the reply asks which, and when", "which race" in chat_pilot._handoff_ask({}, False)
          and "what date" in chat_pilot._handoff_ask({"dist": "half"}, False) and "what distance" in chat_pilot._handoff_ask({"date": "2027-04-26"}, False)
          and chat_pilot._handoff_ask({}, True) == "Ask nothing.")

    # Connected to ChatGPT: the button opens it with the goal written out, and says so.
    real = chat_pilot.oauth_app_for
    chat_pilot.oauth_app_for = lambda token: "ChatGPT"
    try:
        use_script([{"text": "Plan builds it."}])
        r = client.post("/app/api/chat/send", headers=bart, json={"text": "I signed up for a half on 26 April, can you build me a plan?"})
    finally:
        chat_pilot.oauth_app_for = real
    h2 = [d for k, d in events(r.text) if k == "handoff"][0]
    check("connected: Ask Claude or ChatGPT opens their assistant with the goal, and a note to ask there",
          h2["secondary"]["connected"] is True and h2["secondary"]["url"].startswith("https://chatgpt.com/?q=")
          and "26%20April" in h2["secondary"]["url"] and "ChatGPT" in h2["secondary"]["note"]
          and h2["prefill"].get("date", "").endswith("-04-26") and h2["prefill"].get("dist") == "half", json.dumps(h2)[:400])

    # No plan running: Build it in Plan.
    payload = chat_pilot.handoff_payload(coach_scope.plan_intent("I need a training plan"), {"source": "none", "weeks": []}, None)
    check("with no plan running, the first button is Build it in Plan",
          payload["primary"]["label"] == "Build it in Plan" and payload["primary"]["replace"] is False and payload["reason"] == "block")

    # Eval 2: "add a 6x800m session Thursday" -> a one-off, previewed before and after, waiting for Confirm.
    today = date.today()
    thursday = today + timedelta(days=(3 - today.weekday()) % 7 or 7)
    reps = [{"type": "warmup", "duration_seconds": 900},
            {"type": "repeat", "times": 6, "steps": [{"type": "interval", "distance_meters": 800, "pace": ["3:55", "4:05"]},
                                                     {"type": "recovery", "duration_seconds": 90}]},
            {"type": "cooldown", "duration_seconds": 600}]
    scripted = use_script([{"text": "", "tools": [("create_workout", {"name": "6 x 800 m", "steps": reps, "date": thursday.isoformat()}),
                                                  ("create_workout", {"name": "Extra 5 km", "steps": [
                                                      {"type": "interval", "distance_meters": 5000, "open": True}], "date": "tomorrow"})]},
                           {"text": "I've proposed 6 x 800 m for Thursday; it's waiting for your Confirm."}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "add a 6x800m session Thursday"})
    got = events(r.text)
    pending = [d for k, d in got if k == "pending"]
    check("eval: 6x800m on Thursday is not handed on", not [k for k, _ in got if k == "handoff"])
    check("eval: it is one workout, with its steps and a before and after for Thursday",
          len(pending) == 1 and pending[0]["tool"] == "create_workout" and pending[0]["workout"]["name"] == "6 x 800 m"
          and pending[0]["diff"][0]["date"] == thursday.isoformat()
          and pending[0]["diff"][0]["after"] == pending[0]["diff"][0]["before"] + [app_routes._display("6 x 800 m")], json.dumps(pending)[:500])
    check("a second workout in the same message is refused: one-offs, not a plan one session at a time",
          scripted.results and scripted.results[0][1][2] is True and "One workout per message" in scripted.results[0][1][1])
    check("still nothing on Garmin before Confirm", len(DEMO.uploaded) == uploads)
    shown = [m for m in client.get("/app/api/chat", headers=bart).json()["messages"] if m.get("id") == pending[0]["id"]]
    check("opening the thread again shows the same before and after", shown and shown[0].get("diff") == pending[0]["diff"])
    stored = store.chat_message(pending[0]["id"], chat_pilot._person(bart_token))
    check("the stored call runs without the card's before and after",
          chat_pilot.DIFF_KEY in stored["args"] and chat_pilot.DIFF_KEY not in chat_pilot._stored(stored["args"]))
    SENT.clear()
    r = client.post("/app/api/chat/action", headers=bart, json={"id": pending[0]["id"], "decision": "confirm"})
    made = [mine(e) for e in posted("coach_oneoff_created")]
    check("Confirm puts it on Garmin and counts coach_oneoff_created, with no words",
          r.status_code == 200 and len(DEMO.uploaded) == uploads + 1
          and made == [{"sport": "running", "scheduled": True, "via": "coach_confirm"}], f"{r.text[:200]} {made}")
    check("the workout sent is the one proposed, without the preview",
          DEMO.uploaded and "_diff" not in json.dumps(list(DEMO.uploaded.values())[-1]))

    # Eval 3: "move my long run" -> a change to the plan, shown as the two days before and after.
    long_run = _next_long_run()
    frm = str(long_run["date"])[:10]
    to = (date.fromisoformat(frm) - timedelta(days=1)).isoformat()
    move = {"text": "", "tools": [("move_session", {"date": frm, "to": to})]}
    chat_pilot._busy_day_problem = BUSY_DAY
    scripted = use_script([move, move,  # that day has a run: the first call says so, the same call again goes through
                {"text": "I've proposed moving it to Saturday; it's waiting for your Confirm."}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "move my long run"})
    got = events(r.text)
    pending = [d for k, d in got if k == "pending"]
    name = app_routes._display(long_run["name"])
    diff = pending[0].get("diff") if pending else None
    chat_pilot._busy_day_problem = lambda *_: None
    check("eval: the day it goes to already has a run, so the model is told to swap the two",
          "change_several" in scripted.results[0][0][1] and scripted.results[0][0][2] is True, scripted.results[:1])
    check("eval: move my long run is not handed on, and is a move with a before and after",
          not [k for k, _ in got if k == "handoff"] and len(pending) == 1 and pending[0]["tool"] == "move_session"
          and diff and diff[0]["date"] == frm and name in diff[0]["before"] and name not in diff[0]["after"]
          and diff[1]["date"] == to and name not in diff[1]["before"] and name in diff[1]["after"], json.dumps(pending)[:500])
    client.post("/app/api/chat/action", headers=bart, json={"id": pending[0]["id"], "decision": "decline"})

    # The starters and the tools.
    opened = client.get("/app/api/chat", headers=bart).json()
    # Dec 18: on a Sunday or Monday "Review my week" comes first (coach_followups.starters); the usual ones follow.
    check("the empty-state chips are the ones in the spec",
          [x for x in opened["starters"] if x != "Review my week"] == ["How did my last run go?", "Am I on track for my race?", "Put a 30 min easy run on my watch", "I'm short on time tomorrow, adjust",
                                 "Move my long run to Saturday", "Am I recovered enough for a hard session today?",
                                 "What's on my plan this weekend?"], str(opened["starters"]))
    check("create_plan is never offered to Coach", "create_plan" not in [t["name"] for t in chat_pilot.tool_specs(bart_token)])
    check("and what the coach is for, with the medical line", "same numbers as the rest of Daash" in opened["intro"]["text"]
          and opened["intro"]["medical"].startswith("Daash doesn't give medical advice"), str(opened["intro"]))
    for chip in opened["starters"]:
        check(f"no starter is handed on: {chip}", coach_scope.plan_intent(chip) is None)


def ask_checks() -> None:
    """Ask the coach (Nov 29): only known context goes to the model, and the note names the run."""
    ctx = chat_pilot.ask_context({"activity_id": "25163176203", "date": "2026-11-22", "workout_id": True,
                                  "schedule_id": -4, "week": "2026-13-01", "email": "someone@example.com"})
    check("an ask's context keeps known ids and days only", ctx == {"activity_id": 25163176203, "date": "2026-11-22"}, str(ctx))
    check("context that isn't an object is nothing", chat_pilot.ask_context("activity 5") == {} and chat_pilot.ask_context(None) == {})
    try:
        odd = chat_pilot.ask_context({"activity_id": "²", "workout_id": "9" * 5000, "schedule_id": "٣٤",
                                      "date": "2026-11-22"})
        check("digits int() can't read are dropped, not a crash", odd == {"date": "2026-11-22"}, str(odd))
    except ValueError as e:
        check("digits int() can't read are dropped, not a crash", False, repr(e))
    check("a 16-digit id is too long", chat_pilot.ask_context({"activity_id": "1" * 16}) == {})
    note =chat_pilot.ask_note("run", ctx)
    check("the model is told which run, and how to read it",
          "activity_id 25163176203" in note and "get_activity_details" in note and "run screen" in note, note)
    session = chat_pilot.ask_note("session", {"date": "2026-11-30", "workout_id": 555002})
    check("and for a session, its day and workout", "2026-11-30" in session and "workout_id 555002" in session
          and "get_session" in session, session)
    check("with nothing known it still says where it came from", "screen" in chat_pilot.ask_note(None, {}))


def native_ask_checks() -> None:
    """The native app's tag (Dec 26): {kind, id, label} says which run or session a question is about."""
    ask = chat_pilot.native_ask
    run = ask({"kind": "run", "id": "25163176203", "label": "About \u00b7 someone@example.com"}, "How did my run on Sun 22 Nov (Add-on 5 km) go?")
    check("a run's tag is an ask about that run, reviewed, and its label goes nowhere",
          run == {"where": "run", "context": {"activity_id": 25163176203}, "review": True}, str(run))
    check("an Intervals.icu run's id is kept as written", ask({"kind": "run", "id": "i123"}, "How was it?")["context"] == {"activity_id": "i123"})
    moved = ask({"kind": "run", "id": "25163176203"}, "Can you move Friday's session after this?")
    check("a change asked for under a run's tag knows the run but isn't a review of it",
          moved["context"] and moved["review"] is False and chat_pilot.coach_review.detect("Can you move Friday's session after this?", moved, False) is None, str(moved))
    for sid, want in (("g771", {"schedule_id": 771}), ("ob-2026-12-01", {"date": "2026-12-01"}), ("pAB12-2026-12-03", {"date": "2026-12-03"}),
                      ("rest-2026-12-04", {"date": "2026-12-04"}), ("x880001", {"activity_id": 880001}), ("nonsense", {}), (None, {})):
        got = ask({"kind": "session", "id": sid}, "Should I change this?")
        check(f"a session's tag: {sid}", got["where"] == "session" and got["context"] == want, str(got))
    check("readiness says only where it was asked", ask({"kind": "readiness", "id": None}, "Why?") == {"where": "readiness", "context": {}, "review": True})
    check("no tag, or one Daash doesn't know, is no ask", ask(None, "Hi") is None and ask({"kind": "crew"}, "Hi") is None and ask("run", "Hi") is None)
    check("a whole plan asked for under a tag still goes to the plan builder",
          ask({"kind": "session", "id": "g771"}, "Build me a marathon plan") is None)
    plan = {"weeks": [{"sessions": [{"schedule_id": 771, "workout_id": 555, "date": "2026-12-01"}]}]}
    check("a session known by Garmin's schedule id gets its day and workout from the plan",
          chat_pilot._with_day({"schedule_id": 771}, plan) == {"date": "2026-12-01", "workout_id": 555, "schedule_id": 771})
    check("and one no longer on the plan stays as it was", chat_pilot._with_day({"schedule_id": 9}, plan) == {"schedule_id": 9}
          and chat_pilot._with_day({"schedule_id": 9}, None) == {"schedule_id": 9})


def crew_unit_checks() -> None:
    """The crew's card as the model sees it (Nov 29): what it needs, nothing private or link-like."""
    empty = [[] for _ in range(7)]
    card = {
        "for_the_assistant": "The user is looking at their crew's week as an interactive card. Don't redraw it.",
        "crew": {"name": "Bart's crew", "code": "DC-7Q4M", "members": 3, "you_started_it": True,
                 "page_url": "http://localhost/crew/PAGETOKENPAGETOKENxx", "link": "RAWLINKTOKENRAWLINKTOKEN"},
        "club_run": {"day": "fri", "time": "06:45", "km": 4.3, "place": "the bandstand", "day_name": "Friday"},
        "week": {"starts": "2026-11-30", "ends": "2026-12-06"}, "today": "2026-11-29",
        "members": [
            {"name": "Bart", "you": True, "times": "weekday mornings", "club": True, "updated_on": "2026-11-29",
             "days": [[{"kind": "easy", "km": 8}], *empty[:5], [{"kind": "long", "km": 24, "secret": "x"}]]},
            {"name": "Tom", "you": False, "times": None, "club": False, "updated_on": "2026-11-28",
             "days": [*empty[:2], [{"kind": "hard"}], *empty[:4]]},
            {"by_hand": True, "id": "PUBLICSIGNINID", "name": "Jess", "you": False, "club": False, "updated_on": "2026-11-29",
             "days": [[{"kind": "easy", "km": None, "when": ["morning"]}], *empty[:6]]},
        ],
        "together": [{"date": "2026-11-30", "kind": "easy", "who": ["Bart", "Jess"], "you_in": True, "km_lo": 8,
                      "km_hi": 8, "when": "morning"}],
        "group_message": "Bart's crew · 30 Nov to 6 Dec\nMon: Bart easy 8k, Jess easy → together, morning",
        "app": {"url": "https://example.test/app/#/crew?login=SECRET"}, "_card": "https://example.test/card/seen?u=x",
        "units_note": "miles", "contact": "someone@example.com",
    }
    text = chat_pilot._compact("get_crew", card, 100000, date(2026, 11, 29))
    seen = json.loads(text)
    check("get_crew is a read the Coach can make", "get_crew" in chat_pilot.READS and "get_crew" not in chat_pilot.WRITES)
    check("the crew reaches the model by name, day by day",
          seen["crew"] == {"name": "Bart's crew", "code": "DC-7Q4M", "members": 3, "you_started_it": True,
                           "page_url": "http://localhost/crew/PAGETOKENPAGETOKENxx"}
          and seen["members"][0]["runs"] == {"2026-11-30": [{"kind": "easy", "km": 8}], "2026-12-06": [{"kind": "long", "km": 24}]}
          and seen["members"][1]["runs"] == {"2026-12-02": [{"kind": "hard"}]}
          and seen["members"][2].get("by_hand") is True and seen["together"][0]["who"] == ["Bart", "Jess"], text[:600])
    check("with a note for words, not the card's own note", "interactive card" not in text and "for_the_assistant" not in text
          and seen["note"].startswith("The user's crew this week"))
    check("no sign-in link, beacon, by-hand runner's id, raw page token or email reaches the model",
          not any(s in text for s in ("login=", "SECRET", "_card", "card/seen", "PUBLICSIGNINID", "RAWLINKTOKEN", "@",
                                      "units_note", '"secret"')), text)
    check("the ready-to-paste message comes last, so a cut loses it first", list(seen)[-1] == "group_message")
    check("a crew error goes through as it is", json.loads(chat_pilot._compact(
        "get_crew", {"error": "You're not in a crew."}, 1000, date(2026, 11, 29))) == {"error": "You're not in a crew."})
    check("the crew's changes are proposals", {"join_crew", "update_crew", "leave_crew"} <= set(chat_pilot.WRITES))

    # The card's plain-English summary, by rule from the stored call.
    start = chat_pilot.crew_summary("join_crew", {"your_name": "Bart", "start_new_crew": True,
                                                  "usual_times": ["mornings"], "club_run_day": "fri",
                                                  "club_run_time": "06:45", "club_run_km": 4.3}, None)
    check("starting a crew says so, its name, who you'll be and what it sees",
          start.startswith("Start a new crew called “Bart's crew”, with you in it as “Bart”.")
          and "Its club run: every Friday at 06:45, 4.3 km." in start and "weekday mornings and weekend mornings" in start
          and "code to share" in start and "hard sessions show only as “hard”" in start, start)
    named = chat_pilot.crew_summary("join_crew", {"your_name": "Bart", "crew_name": "Dawn patrol"}, None)
    check("a crew name alone starts it, under that name", named.startswith("Start a new crew called “Dawn patrol”"), named)
    join = chat_pilot.crew_summary("join_crew", {"your_name": "Tom", "code": "dc 7q4m", "start_new_crew": True}, None)
    check("a code joins, read as the crew reads it, whatever else is passed",
          join.startswith("Join the crew with the code DC-7Q4M, where you'll be “Tom”.") and "Start" not in join, join)
    mine = {"name": "Sunday Club", "members": 3, "you_started_it": True}
    upd = chat_pilot.crew_summary("update_crew", {"crew_name": "Dawn patrol", "remove_member": "Tom",
                                                  "club_run_day": "none"}, mine)
    check("an update lists each change", upd == "In “Sunday Club”: Rename the crew to “Dawn patrol”; drop the club run; "
          "take Tom out of the crew (their runs stop showing).", upd)
    page = chat_pilot.crew_summary("update_crew", {"group_link": "on", "confirm": True}, mine)
    check("turning the page on says who can see what", "Anyone with its link can see members' first names" in page
          and "never pace" in page, page)
    leave = chat_pilot.crew_summary("leave_crew", {"confirm": True}, mine)
    check("leaving says the crew stops seeing your runs, and who takes over",
          leave.startswith("Leave “Sunday Club”. The crew stops seeing your runs at once") and "takes it over" in leave, leave)
    alone = chat_pilot.crew_summary("leave_crew", {"confirm": True}, {"name": "Solo", "members": 1, "you_started_it": True})
    check("the last one out deletes the crew, and is told", "the crew is deleted too" in alone, alone)
    check("leave_crew is stored with the card's confirm; update_crew only for a page going on",
          chat_pilot.crew_confirm("leave_crew", {}) == {"confirm": True}
          and chat_pilot.crew_confirm("update_crew", {"crew_name": "X", "confirm": True}) == {"crew_name": "X"}
          and chat_pilot.crew_confirm("update_crew", {"group_link": "new"}) == {"group_link": "new", "confirm": True}
          and chat_pilot.crew_confirm("update_crew", {"group_link": "off", "confirm": True}) == {"group_link": "off"})
    blank = {"your_name": "Dana", "code": " ", "start_new_crew": True}
    check("a blank code is no code: stored as the start its card says",
          chat_pilot.crew_confirm("join_crew", blank) == {"your_name": "Dana", "start_new_crew": True}
          and chat_pilot.crew_summary("join_crew", chat_pilot.crew_confirm("join_crew", blank), None)
          .startswith("Start a new crew called “Dana's crew”"))
    spaced = chat_pilot.crew_summary("join_crew", {"your_name": "  Dana   Marie ", "crew_name": " Dawn \n patrol "}, None)
    check("a card shows names as the crew keeps them", spaced.startswith(
        "Start a new crew called “Dawn patrol”, with you in it as “Dana Marie”."), spaced)
    long_crew, long_you = "The Wednesday Morning Riverside Social Runners Club", "Dana Marie Fitzgerald-Okonkwo"
    check("a name longer than the crew keeps is asked for again, not cut short after Confirm",
          "up to 40 characters" in (chat_pilot._crew_problem("join_crew", {"your_name": "Dana", "crew_name": long_crew,
                                                                           "start_new_crew": True}, None) or "")
          and "up to 24 characters" in (chat_pilot._crew_problem("join_crew", {"your_name": long_you,
                                                                               "start_new_crew": True}, None) or "")
          and "up to 40 characters" in (chat_pilot._crew_problem("update_crew", {"crew_name": long_crew}, mine) or "")
          and "up to 24 characters" in (chat_pilot._crew_problem("update_crew", {"your_name": long_you}, mine) or ""))
    # A card is for the crew it was proposed for: checked again on Confirm.
    a = {"crew_id": "a1", "name": "Tuesday Runners", "members": 3, "you_started_it": False}
    b = {"crew_id": "b2", "name": "Sunday Long", "members": 2, "you_started_it": False}
    leave_pin = chat_pilot.crew_pin("leave_crew", {"confirm": True}, a)
    check("a stored crew change carries the crew it was for, and the call is otherwise as the card says",
          leave_pin == {"confirm": True, "_crew": {"in": "a1", "name": "Tuesday Runners", "alone": False, "owner": False}},
          str(leave_pin))
    check("on Confirm, a card for one crew doesn't run in another",
          chat_pilot.crew_still("leave_crew", leave_pin["_crew"], {}, b)
          == "That card was for “Tuesday Runners”; you're now in “Sunday Long”. Ask again."
          and chat_pilot.crew_still("leave_crew", leave_pin["_crew"], {}, a) is None)
    rename = chat_pilot.crew_pin("update_crew", {"crew_name": "Dawn patrol"}, a)["_crew"]
    check("nor a rename, nor any change once they've left",
          "you're now in “Sunday Long”" in (chat_pilot.crew_still("update_crew", rename, {}, b) or "")
          and "not in a crew now" in (chat_pilot.crew_still("update_crew", rename, {}, None) or ""))
    check("nor a join once they're in a crew", "you're now in “Sunday Long”" in (
        chat_pilot.crew_still("join_crew", chat_pilot.crew_pin("join_crew", {"your_name": "T", "start_new_crew": True},
                                                               None)["_crew"], {}, b) or ""))
    check("a leave whose card said who takes over doesn't run once that's changed",
          "has changed since that card" in (chat_pilot.crew_still("leave_crew", leave_pin["_crew"], {},
                                                                  {**a, "members": 1}) or "")
          and "has changed since that card" in (chat_pilot.crew_still("leave_crew", leave_pin["_crew"], {},
                                                                      {**a, "you_started_it": True}) or ""))
    check("and a stored crew change without its crew doesn't run", chat_pilot.crew_still("leave_crew", None, {}, a)
          == "That card is out of date. Ask again.")
    check("the crew's Coach questions are in the person's words, with no ids",
          all(in_their_words(q) for q in (app_routes.CREW_START_COACH, app_routes.CREW_JOIN_COACH,
                                           app_routes.CREW_WEEK_COACH.format(week="this"))))


def mine_for(user_token: str, email: str) -> dict | None:
    """The person's crew, read as crews.py sees them."""
    token = crews.use(crews.Member(crews.member_key(user_token, store.email_fingerprint(email))))
    try:
        return crews.mine()
    finally:
        crews.reset(token)


def crew_checks(client: TestClient, bart_who: tuple, tom_who: tuple, other_who: tuple) -> None:
    """The Coach and the crew (Nov 29): it reads the crew, and starts, joins, changes and leaves one
    only through the Confirm card, once, for the person's own account."""
    bart_token, bart, bart_email = bart_who
    tom_token, tom, tom_email = tom_who
    other_token, other, _ = other_who
    bart_person = store.email_fingerprint(bart_email)

    def propose(headers: dict, tools: list, text: str = "About my crew") -> tuple[list[dict], Scripted]:
        scripted = use_script([{"text": "", "tools": tools}, {"text": "Proposed."}])
        r = client.post("/app/api/chat/send", headers=headers, json={"text": text})
        return [d for k, d in events(r.text) if k == "pending"], scripted

    def confirm(headers: dict, action_id: int) -> dict:
        return client.post("/app/api/chat/action", headers=headers, json={"id": action_id, "decision": "confirm"}).json()

    # The app's crew screen, with no crew: Ask the coach to start one or join one, for the pilot only.
    none = client.get("/app/api/crew", headers=bart).json()
    check("no crew: the pilot's crew screen has Ask the coach to start one, and to join with a code",
          none.get("none") and (none.get("coach") or {}).get("text") == app_routes.CREW_START_COACH
          and ((none.get("join") or {}).get("coach") or {}).get("text") == app_routes.CREW_JOIN_COACH
          and "context" not in none["coach"] and bool(none.get("ask")), json.dumps(none)[:300])
    plain = client.get("/app/api/crew", headers=other).json()
    check("and anyone else's is as it was: the Ask links, no Coach question",
          plain.get("none") and bool(plain.get("ask")) and '"coach"' not in json.dumps(plain) and "join" not in plain,
          json.dumps(plain)[:300])

    _, scripted = propose(bart, [("get_crew", {})], "Who's running this week?")
    names = {t["name"]: t for t in scripted.tools}
    check("the Coach is offered the crew's tools", {"get_crew", "join_crew", "update_crew", "leave_crew"} <= set(names))
    check("with no confirm to pass: the card's Confirm is the yes",
          "confirm" not in names["leave_crew"]["parameters"].get("properties", {})
          and "confirm" not in names["update_crew"]["parameters"].get("properties", {})
          and "taps Confirm" in names["join_crew"]["description"] and "Leave out confirm" in names["leave_crew"]["description"])
    check("the system prompt says the crew can be shown and managed", "get_crew" in scripted.system
          and "easy and long runs" in scripted.system)
    check("reading the crew with none says so", scripted.results[0][0][2] is True
          and "not in a crew" in scripted.results[0][0][1], str(scripted.results[0]))

    cards, scripted = propose(bart, [("join_crew", {"your_name": "Bart"})])
    check("a join with neither a code nor a start isn't proposed: the model is told what's missing",
          cards == [] and "invite code" in scripted.results[0][0][1] and scripted.results[0][0][2] is True)
    cards, scripted = propose(bart, [("join_crew", {"your_name": "Bart", "start_new_crew": True, "usual_times": ["teatime"]})])
    check("nor one with usual times the crew can't read", cards == [] and "Usual times" in scripted.results[0][0][1],
          str(scripted.results[0]))

    cards, scripted = propose(bart, [("join_crew", {"your_name": "Bart", "start_new_crew": True,
                                                    "crew_name": "The Wednesday Morning Riverside Social Runners Club"})])
    check("nor a crew name longer than the crew keeps", cards == [] and "up to 40 characters" in scripted.results[0][0][1],
          str(scripted.results[0]))

    cards, scripted = propose(bart, [("join_crew", {"your_name": "Bart", "start_new_crew": True,
                                                    "usual_times": ["weekday_morning"]})], "Start a crew for me")
    check("starting a crew is a card that says so", len(cards) == 1
          and cards[0]["text"].startswith("Start a new crew called “Bart's crew”, with you in it as “Bart”.")
          and "weekday mornings" in cards[0]["text"], str(cards))
    check("and nothing is started before Confirm", mine_for(bart_token, bart_email) is None
          and json.loads(scripted.results[0][0][1])["status"] == "proposed")
    check("someone else, even with chat, can't confirm it", client.post(
        "/app/api/chat/action", headers=tom, json={"id": cards[0]["id"], "decision": "confirm"}).status_code == 404
          and mine_for(tom_token, tom_email) is None)
    done = confirm(bart, cards[0]["id"])
    started = mine_for(bart_token, bart_email)
    check("Confirm starts it, for the person who asked", done.get("status") == "done" and started is not None
          and started["name"] == "Bart's crew" and started["you_started_it"], str(done))
    code = (re.search(r"DC-[A-Z0-9]{4}", done.get("message") or "") or [None])[0]
    check("and the thread says the code to share", bool(code) and "Share the code" in done["message"], done.get("message"))
    check("a second Confirm doesn't run it again", client.post(
        "/app/api/chat/action", headers=bart, json={"id": cards[0]["id"], "decision": "confirm"}).status_code == 409)
    cards, scripted = propose(bart, [("join_crew", {"your_name": "Bart", "start_new_crew": True})])
    check("already in one: another start isn't proposed", cards == [] and "already in Bart's crew" in scripted.results[0][0][1])

    cards, scripted = propose(tom, [("join_crew", {"your_name": "Tom", "code": "DC-ZZZZ"})], "Join my friend's crew")
    check("a code no crew has isn't proposed: the model is told to check it", cards == []
          and "No crew has the code DC-ZZZZ" in scripted.results[0][0][1] and scripted.results[0][0][2] is True,
          str(scripted.results[0]))
    cards, scripted = propose(tom, [("join_crew", {"your_name": "bart", "code": code})], "Join my friend's crew")
    check("nor a join under a name someone in the crew already has", cards == []
          and "already called bart" in scripted.results[0][0][1], str(scripted.results[0]))
    cards, _ = propose(tom, [("join_crew", {"your_name": "Tom", "code": code.lower().replace("-", " ")})], "Join my friend's crew")
    check("joining with a friend's code is a card naming the crew and the code", len(cards) == 1
          and cards[0]["text"].startswith(f"Join “Bart's crew” ({code}), where you'll be “Tom”.")
          and "Nothing else from Garmin is shared" in cards[0]["text"], str(cards))
    check("not joined before Confirm", mine_for(tom_token, tom_email) is None)
    done = confirm(tom, cards[0]["id"])
    check("Confirm joins it", done.get("status") == "done" and (mine_for(tom_token, tom_email) or {}).get("members") == 2
          and "You're in “Bart's crew”" in done.get("message", ""), str(done))

    _, scripted = propose(bart, [("get_crew", {})], "Who's running this week?")
    said = scripted.results[0][0][1]
    check("the Coach reads the crew: both of them, by name, with the code to invite more",
          scripted.results[0][0][2] is False and '"Bart\'s crew"' in said and '"Tom"' in said and code in said, said[:300])
    check("and nothing private or link-like comes with it", not any(s in said for s in (
        "for_the_assistant", "interactive card", "@", "login=", "_card")), said)

    week = client.get("/app/api/crew", headers=bart).json()
    monday = date.today() - timedelta(days=date.today().weekday())
    q = week.get("coach") or {}
    check("the pilot's crew week has Ask the coach, in their words, with the week as context",
          q.get("text", "").startswith("Who in my crew is running this week") and in_their_words(q["text"])
          and q.get("context") == {"week": monday.isoformat()} and bool(week.get("ask")), str(q))
    ahead = client.get("/app/api/crew?week=next", headers=bart).json().get("coach") or {}
    check("and next week's asks about next week", ahead.get("text", "").startswith("Who in my crew is running next week")
          and ahead.get("context") == {"week": (monday + timedelta(days=7)).isoformat()}, str(ahead))

    cards, scripted = propose(bart, [("update_crew", {"group_link": "on", "crew_name": "Dawn patrol"})])
    check("the page and other details together aren't proposed (update_crew would change only the page)",
          cards == [] and "call of its own" in scripted.results[0][0][1])
    cards, scripted = propose(tom, [("update_crew", {"crew_name": "Tom's lot"})])
    check("only whoever started the crew can rename it: not proposed for anyone else",
          cards == [] and "Only whoever started" in scripted.results[0][0][1])
    cards, _ = propose(bart, [("update_crew", {"crew_name": "Sunday Club"})], "Rename the crew")
    check("a rename is a card that says so", len(cards) == 1
          and cards[0]["text"] == "In “Bart's crew”: Rename the crew to “Sunday Club”.", str(cards))
    check("not renamed before Confirm", mine_for(bart_token, bart_email)["name"] == "Bart's crew")
    done = confirm(bart, cards[0]["id"])
    check("Confirm renames it", mine_for(bart_token, bart_email)["name"] == "Sunday Club"
          and done.get("message") == "Done, and I checked it. Changed the crew's name." and done.get("verified") == "yes",
          str(done))

    cards, _ = propose(bart, [("update_crew", {"group_link": "on", "confirm": False})], "Make a page for the group")
    stored = store.chat_message(cards[0]["id"], bart_person) if cards else {}
    check("the crew's page is a card saying who can see what", len(cards) == 1
          and "Anyone with its link can see" in cards[0]["text"], str(cards))
    stored_args = dict((stored or {}).get("args") or {})
    pin = stored_args.pop("_crew", None)
    check("stored with the yes the card stands for, and the crew it was for",
          stored_args == {"group_link": "on", "confirm": True} and (pin or {}).get("name") == "Sunday Club"
          and bool((pin or {}).get("in")), str((stored or {}).get("args")))
    done = confirm(bart, cards[0]["id"])
    check("Confirm turns it on and gives the link", done.get("status") == "done" and "/crew/" in done.get("message", ""),
          str(done))

    cards, _ = propose(tom, [("leave_crew", {"confirm": True})], "Take me out of the crew")
    check("leaving is a card naming the crew", len(cards) == 1
          and cards[0]["text"].startswith("Leave “Sunday Club”. The crew stops seeing your runs at once"), str(cards))
    client.post("/app/api/chat/action", headers=tom, json={"id": cards[0]["id"], "decision": "decline"})
    check("Decline leaves them in it", (mine_for(tom_token, tom_email) or {}).get("name") == "Sunday Club")
    stale_leave, _ = propose(tom, [("leave_crew", {})], "Leave the crew")
    cards, _ = propose(tom, [("leave_crew", {})], "Leave the crew")
    stored = store.chat_message(cards[0]["id"], store.email_fingerprint(tom_email)) if cards else {}
    stored_args = dict((stored or {}).get("args") or {})
    pin = stored_args.pop("_crew", None)
    check("asked without confirm, it's still a card, stored with the card's confirm and the crew it was for",
          len(cards) == 1 and stored_args == {"confirm": True} and (pin or {}).get("name") == "Sunday Club",
          str((stored or {}).get("args")))
    done = confirm(tom, cards[0]["id"])
    check("Confirm leaves, once", done.get("status") == "done" and mine_for(tom_token, tom_email) is None
          and done.get("message") == "Done, and I checked it. You've left “Sunday Club”." and mine_for(bart_token, bart_email)["members"] == 1,
          str(done))

    # A card waits up to a day: if the person is in another crew by the time they tap it, it doesn't run there.
    carol = crews.use(crews.Member("crew-test-carol"))
    try:
        carols = crews.start("Carol's lot", "Carol")
    finally:
        crews.reset(carol)
    tom_member = crews.use(crews.Member(crews.member_key(tom_token, store.email_fingerprint(tom_email))))
    try:
        crews.join(carols["code"], "Tom")
    finally:
        crews.reset(tom_member)
    done = client.post("/app/api/chat/action", headers=tom, json={"id": stale_leave[0]["id"], "decision": "confirm"}).json()
    check("an old leave card for one crew doesn't leave the crew they're in now", done.get("status") == "failed"
          and "That card was for “Sunday Club”; you're now in “Carol's lot”. Ask again." in (done.get("message") or "")
          and (mine_for(tom_token, tom_email) or {}).get("name") == "Carol's lot"
          and (mine_for(tom_token, tom_email) or {}).get("members") == 2, str(done))

    cards, _ = propose(bart, [("leave_crew", {})], "Leave")
    check("the last one out is told the crew goes with them", len(cards) == 1 and "the crew is deleted too" in cards[0]["text"],
          str(cards))
    dan = crews.use(crews.Member("crew-test-dan"))
    try:
        crews.join(code, "Dan")
    finally:
        crews.reset(dan)
    done = confirm(bart, cards[0]["id"])
    check("and if someone joins before they tap it, it doesn't run: the card no longer says what leaving does",
          done.get("status") == "failed" and "has changed since that card" in (done.get("message") or "")
          and (mine_for(bart_token, bart_email) or {}).get("members") == 2, str(done))
    check("crew changes are counted like the others", any(e["properties"].get("tool") == "join_crew" and e["properties"].get("ok")
                                                          for e in posted("chat_write_confirmed")))


def coach_questions(value) -> list[dict]:
    """Every Coach question in an app answer."""
    found = []
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "coach" and isinstance(v, dict):
                found.append(v)
            else:
                found += coach_questions(v)
    elif isinstance(value, list):
        for v in value:
            found += coach_questions(v)
    return found


def in_their_words(text: str) -> bool:
    """No Use Daash, and no id-like number (dates are fine: day numbers are short)."""
    return bool(text) and "Use Daash" not in text and not re.search(r"\d{5,}|\d{4}-\d{2}-\d{2}", text)


def native_checks(user_token: str) -> None:
    """The native app's Coach lines follow the same flag (native._coach_on)."""
    from garmin_mcp import native, official
    from starlette.requests import Request

    def asked(query: bytes) -> Request:
        return Request({"type": "http", "method": "GET", "path": "/", "query_string": query, "headers": []})

    reset = official._user.set(user_token)
    try:
        check("native Coach lines are on for anyone signed in who asks", native._coach_on(asked(b"coach=1")))
        check("and in a request body", native._coach_on(asked(b""), {"coach": True}))
        check("not when the app didn't ask", not native._coach_on(asked(b"")))
        key = os.environ.pop("CHAT_API_KEY")
        check("nor with no provider key", not native._coach_on(asked(b"coach=1")))
        os.environ["CHAT_API_KEY"] = key
        os.environ["CHAT_PILOT_OPEN"] = "0"
        check("the kill switch turns them off too", not native._coach_on(asked(b"coach=1")))
        os.environ.pop("CHAT_PILOT_OPEN")
    finally:
        official._user.reset(reset)


def turn_checks(client: TestClient, headers: dict) -> None:
    """One reply in flight a person, and a ceiling across the server: a second send is turned away."""
    person = "turn-test-person"
    cfg = chat_pilot.env()
    check("a person's first reply takes their slot", chat_pilot._take_turn(person, cfg) is None)
    check("a second while it's running is turned away", chat_pilot._take_turn(person, cfg) == "person")
    who = store.email_fingerprint("bart@example.com")
    chat_pilot._TURNS[who] = time.monotonic()
    use_script([{"text": "never"}])
    r = client.post("/app/api/chat/send", headers=headers, json={"text": "Again"})
    check("over HTTP: 429, code busy, a plain message",
          r.status_code == 429 and r.json()["code"] == "busy" and "!" not in r.json()["error"], r.text)
    chat_pilot._TURNS[who] = time.monotonic() - cfg["turn_timeout"] - 60
    use_script([{"text": "Back again."}])
    r = client.post("/app/api/chat/send", headers=headers, json={"text": "Again"})
    check("a slot older than any turn can run is taken back", r.status_code == 200 and "Back again." in r.text, r.text[:200])
    check("and a finished reply frees its slot", who not in chat_pilot._TURNS)
    chat_pilot._TURNS.clear()
    os.environ["CHAT_MAX_CONCURRENT_TURNS"] = "2"
    cfg = chat_pilot.env()
    chat_pilot._take_turn("a", cfg)
    chat_pilot._take_turn("b", cfg)
    check("past the server's ceiling, anyone new is turned away", chat_pilot._take_turn("c", cfg) == "server")
    check("so the map never holds more than the ceiling", len(chat_pilot._TURNS) == 2)
    check("busy is counted, with its reason", posted("chat_busy")[-1]["properties"].get("reason") == "person")
    os.environ.pop("CHAT_MAX_CONCURRENT_TURNS")
    check("the ceiling defaults to 24", chat_pilot.env()["max_turns"] == 24)
    chat_pilot._TURNS.clear()


def miles_checks() -> None:
    """Dec 5: the Coach answers a runner on miles in miles. The context it is given, what a tool answers and the
    card of a change it proposes are in miles and per mile, and its prompt says so; for a km runner, none of it changes."""
    today = date(2026, 11, 28)
    plan = {"weeks": [{"week": 4, "starts": "2026-11-23", "planned_km": 60, "run_km": 40, "sessions": [
        {"date": "2026-11-24", "day": "Tue", "name": "Easy run", "type": "easy", "status": "ahead", "planned_km": 16.1}]}],
        "current_plan": {"label": "MAR", "starts": "2026-11-07", "ends": "2027-04-24", "weeks_total": 25, "week": 4},
        "races": [{"name": "Spring Marathon", "date": "2027-04-24", "tier": "goal", "distance_km": 42.2}]}
    held = chat_pilot.coach_review.Held(plan, {"activities": []}, {}, {}, None)

    class _Statute:
        def get(self):
            return True

    km_prompt = chat_pilot.compose(held, today)
    real = chat_pilot.app_routes._APP_MILES
    chat_pilot.app_routes._APP_MILES = _Statute()
    try:
        mi_prompt = chat_pilot.compose(held, today)
        mi_tool = chat_pilot._compact("get_activities", {"runs": [{"distance_km": 16.1, "avg_pace": "5:30 /km"}]}, 1000, today)
        mi_card = __import__("asyncio").run(chat_pilot.summarise("create_workout", {"name": "x", "steps": [
            {"type": "interval", "distance_meters": 3000, "pace": ["4:05", "4:15"]}]}, None))
        mi_card = chat_pilot.share_mod.miles_text(mi_card)
    finally:
        chat_pilot.app_routes._APP_MILES = real
    check("a km runner's prompt is as it was: km figures, no units line", "16.1 km" in km_prompt and "Units:" not in km_prompt, km_prompt[-400:])
    check("a miles runner's prompt gives its figures in miles and tells the model to answer in miles",
          "10 mi" in mi_prompt and "16.1 km" not in mi_prompt and "26.2 mi" in mi_prompt and "Units: this runner's Garmin is set to miles" in mi_prompt,
          mi_prompt[-600:])
    check("what a tool answers has its pace per mile, and the km figures it names stay km for the prompt's rule to convert",
          "8:51 /mi" in mi_tool and "/km" not in mi_tool and '"distance_km":16.1' in mi_tool and "named for km" in mi_prompt, mi_tool)
    check("and the change card they confirm says 1.9 mi", "1.9 mi" in mi_card and "km" not in mi_card, mi_card)


def main() -> int:
    adapter_checks()
    context_checks()
    grounding_checks()
    miles_checks()
    clock_checks()
    ask_checks()
    native_ask_checks()
    crew_unit_checks()
    client = TestClient(hosted.build_app(), base_url="http://localhost")
    bart_token, bart = person(client, "bart@example.com")
    other_token, other = person(client, "someone@example.com")
    third_token, third = person(client, "third@example.com")
    bart_id = analytics.distinct_id(store.email_fingerprint("bart@example.com"))
    future = (date.today() + timedelta(days=60)).isoformat()

    # -- the flag ---------------------------------------------------------------------
    check("signed out, chat says 401 like every app route", client.get("/app/api/chat").status_code == 401)
    unknown = client.get("/app/api/no-such-thing", headers=bart)
    gated = [("GET", "/app/api/chat", None), ("POST", "/app/api/chat/send", {"text": "hi"}),
             ("POST", "/app/api/chat/action", {"id": 1, "decision": "confirm"}),
             ("POST", "/app/api/chat/feedback", {"id": 1, "value": "up"}), ("POST", "/app/api/chat/new", {})]

    def all_hidden(headers: dict) -> bool:
        for method, path, body in gated:
            r = client.request(method, path, headers=headers, json=body)
            if r.status_code != unknown.status_code or r.json() != unknown.json():
                print("   ", method, path, r.status_code, r.text[:120])
                return False
        return True

    # Open by default: everyone signed in has the coach, with no allowlist at all.
    check("open by default", chat_pilot.open_to_all() and chat_pilot.enabled_for(other_token))
    feats = client.get("/app/api/features", headers=other).json()
    check("anyone signed in is told the coach is on, as a plain boolean, with chat and the ask",
          feats.get("coach_enabled") is True and feats.get("chat") is True and feats.get("plus") is True
          and set(feats) == {"chat", "coach_enabled", "coach", "plus"}, str(feats))
    check("their chat opens: no 404", client.get("/app/api/chat", headers=other).status_code == 200)
    check("a self-hosted local runner never has it, open or not", not chat_pilot.enabled_for("local"))
    check("nor a token with no account", not chat_pilot.enabled_for("no-such-token") and not chat_pilot.enabled_for(None))
    check("signed out, features says 401 like every app route", client.get("/app/api/features").status_code == 401)
    native_checks(other_token)

    # The kill switch: back to the allowlist only.
    for word in ("0", "false", "off", "No"):
        os.environ["CHAT_PILOT_OPEN"] = word
        check(f"CHAT_PILOT_OPEN={word} is the kill switch", not chat_pilot.open_to_all())
    os.environ["CHAT_PILOT_OPEN"] = "1"
    check("CHAT_PILOT_OPEN=1 keeps it open", chat_pilot.open_to_all())
    os.environ["CHAT_PILOT_OPEN"] = "0"
    check("switched off with CHAT_PILOT_USER_IDS unset, nobody has chat: the same 404 as an unknown route",
          unknown.status_code == 404 and all_hidden(bart))
    check("and features says the coach is off, with only the deprecated plus beside it (older native builds read it)",
          client.get("/app/api/features", headers=bart).json() == {"coach_enabled": False, "plus": True})

    os.environ["CHAT_PILOT_USER_IDS"] = f"{bart_id}, {store.email_fingerprint('third@example.com')}"
    feats = client.get("/app/api/features", headers=bart).json()
    check("the allowlisted person's app is told chat is on", feats.get("chat") is True, str(feats))
    check("with the top bar's Ask the coach question, in their words",
          set(feats) == {"chat", "coach_enabled", "coach", "plus"} and feats["coach_enabled"] is True and feats["coach"]["text"].startswith("How is my training going")
          and in_their_words(feats["coach"]["text"]) and "context" not in feats["coach"], str(feats))
    check("by email fingerprint too", client.get("/app/api/features", headers=third).json().get("chat") is True)
    check("anyone else's features say the coach is off",
          client.get("/app/api/features", headers=other).json() == {"coach_enabled": False, "plus": True})
    check("and every chat route gives them the plain 404", all_hidden(other))
    r = client.post("/app/api/chat/memory/add", headers=other, json={"text": "Long run on Sunday", "kind": "days"})
    listed = client.get("/app/api/chat/memory", headers=other)
    check("with the coach off, their Training preferences still answer: the list and a line added by hand",
          r.status_code == 200 and listed.status_code == 200
          and [(x["text"], x["kind"]) for x in listed.json()["lines"]] == [("Long run on Sunday", "days")], listed.text)
    check("but a coach card's Save stays the plain 404",
          client.post("/app/api/chat/memory/save", headers=other, json={"id": 1}).status_code == 404)
    check("and Clear memory clears it", client.delete("/app/api/chat/memory", headers=other).json()["lines"] == [])
    use_script([{"text": "never"}])
    r = client.post("/app/api/chat/send", headers=other, json={"text": "hi"})
    check("a non-allowlisted send never reaches the model", r.status_code == 404 and not SENT_KINDS("chat_response"))
    opened = client.get("/app/api/chat", headers=bart)
    check("the allowlisted person opens the thread, with the starter chips",
          opened.status_code == 200 and opened.json()["messages"] == [] and len(opened.json()["starters"]) >= 4,
          opened.text[:200])
    check("chat_opened is counted", len(posted("chat_opened")) == 2)

    # -- a plain read and the system prompt ----------------------------------------------
    server.get_activities = counted_get_activities
    scripted = use_script([{"text": "", "tools": [("get_activities", {"limit": 5})]},
                           {"text": "Four runs, all easy. A solid week."}])
    phone = date.today()
    r = client.post("/app/api/chat/send", headers={**bart, "x-daash-today": phone.isoformat()},
                    json={"text": "What's on my plan this weekend?", "starter": True})
    got = events(r.text)
    kinds = [k for k, _ in got]
    check("the answer streams as server-sent events: start, the tool, text, done",
          r.headers["content-type"].startswith("text/event-stream") and kinds[0] == "start" and "tool" in kinds
          and "delta" in kinds and kinds[-1] == "done", str(kinds))
    check("the read ran through the same tool function", CALLS["get_activities"][-1:] == [{"limit": 5}])
    check("the system prompt has today's date, the plan week and readiness, not raw JSON",
          "Today is " in scripted.system and "Europe/London" not in scripted.system
          and f"{phone.day} {phone.strftime('%B')} {phone.year}" in scripted.system
          and "This week" in scripted.system and "Readiness today" in scripted.system
          and "Fitness" in scripted.system
          and '"weeks"' not in scripted.system, scripted.system[:400])
    check("the model is offered the MCP tools' own descriptions, writes marked as proposals",
          any(t["name"] == "create_workout" and "taps Confirm" in t["description"] for t in scripted.tools)
          and any(t["name"] == "get_plan" for t in scripted.tools))
    sent = posted("chat_message_sent")
    check("chat_message_sent says a starter was used and the first tool the model called",
          sent and sent[-1]["properties"].get("starter_used") is True
          and sent[-1]["properties"].get("matched_tool") == "get_activities", str(sent[-1:]))
    resp = posted("chat_response")
    check("chat_response carries latency, tokens, cost and model",
          resp and all(k in resp[-1]["properties"] for k in ("latency_ms", "input_tokens", "output_tokens",
                                                             "est_cost_usd", "model")), str(resp[-1:]))
    check("chat_tool_called says which tool and whether it worked",
          any(e["properties"].get("tool") == "get_activities" and e["properties"].get("ok") is True
              for e in posted("chat_tool_called")))
    thread = client.get("/app/api/chat", headers=bart).json()["messages"]
    check("the thread keeps the message and the answer", [m["role"] for m in thread] == ["user", "assistant"]
          and thread[1]["text"] == "Four runs, all easy. A solid week.", str(thread))
    row = store.chat_message(thread[1]["id"], store.email_fingerprint("bart@example.com"))
    check("tokens, model and estimated cost are kept with the answer",
          row["input_tokens"] == 2000 and row["output_tokens"] == 100 and row["model"] == "claude-haiku-5-5"
          and row["est_cost_usd"] is not None, str(row))

    # Dec 2026: a strength session read in the app's Coach says whether its sets were logged, by the same rule
    # as tool_called (hosted.strength_logged): booleans and counts, never a name or a figure.
    real_details = server.get_activity_details

    async def strength_details(activity_id: int | str) -> dict:
        return {"activity_id": int(activity_id), "summary": {"type": "strength_training", "name": "Leg day"},
                "strength": {"exercises": [{"exercise": "Goblet squat", "sets": [{"reps": 10, "kg": 24.0}]}],
                             "total_sets": 1, "total_reps": 10, "volume_kg": 240}}

    server.get_activity_details = strength_details
    try:
        before = len(posted("chat_tool_called"))
        use_script([{"text": "", "tools": [("get_activity_details", {"activity_id": 777})]},
                    {"text": "One exercise logged."}])
        client.post("/app/api/chat/send", headers=bart, json={"text": "How was my gym session?", "starter": False})
        lifted = [e["properties"] for e in posted("chat_tool_called")[before:]
                  if e["properties"].get("tool") == "get_activity_details"]
        check("chat_tool_called on a strength session says its sets were logged, as booleans and counts",
              lifted and lifted[-1].get("strength_sets_logged") is True and lifted[-1].get("strength_exercise_count") == 1
              and lifted[-1].get("strength_set_count") == 1 and lifted[-1].get("strength_has_weights") is True
              and not any(w in json.dumps(lifted[-1]) for w in ("Goblet", "Leg day", "24", "240")), str(lifted[-1:]))
    finally:
        server.get_activity_details = real_details

    # -- Ask the coach (Nov 29) ---------------------------------------------------------------
    question = "How did my run on Sun 22 Nov (Easy run) go against the plan?"
    scripted = use_script([{"text": "Well paced."}])
    r = client.post("/app/api/chat/send", headers=bart, json={
        "text": question, "starter": False, "source": "ask", "where": "run",
        "context": {"activity_id": 25163176203, "date": "2026-11-22", "name": "someone@example.com"}})
    check("an asked question streams like any other", events(r.text)[-1][0] == "done", r.text[-200:])
    said = scripted.history[-1]["text"]
    # The demo account answers for the run, so this is a run review: its details are in the system prompt
    # (coach_review.py), and the note says where, not how to read the run.
    check("the model sees the person's words, then which run it's about",
          said.startswith(question) and "recorded 2026-11-22" in said and "run block" in said
          and "someone@" not in said and "25163176203" not in said, said)
    asked = [m for m in client.get("/app/api/chat", headers=bart).json()["messages"] if m["role"] == "user"][-1]
    check("the thread keeps only the person's words, no id", asked["text"] == question, str(asked))
    sent = posted("chat_message_sent")[-1]["properties"]
    check("chat_message_sent says it came from Ask the coach, and where", sent.get("source") == "ask"
          and sent.get("where") == "run" and sent.get("starter_used") is False, str(sent))
    check("and carries no message text or id", question not in json.dumps(sent) and "25163176203" not in json.dumps(sent))
    use_script([{"text": "Fine."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "And the week?", "source": "ask", "where": "Run Screen!"})
    sent = posted("chat_message_sent")[-1]["properties"]
    check("a where that isn't a plain screen name is dropped", "where" not in sent and sent.get("source") == "ask", str(sent))
    scripted = use_script([{"text": "Sure."}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "hi", "source": "ask", "where": "run",
                                                              "context": {"activity_id": "²"}})
    check("an id int() can't read is dropped, not a 500", r.status_code == 200 and events(r.text)[-1][0] == "done"
          and "activity_id" not in scripted.history[-1]["text"], f"{r.status_code} {r.text[-200:]}")
    # The native app (Dec 26): its tag alone, as every installed version sends it.
    planned = next(s for w in client.get("/app/api/v1/plan", headers=bart).json()["weeks"] for d in w["days"] for s in d["sessions"]
                   if str(s["id"]).startswith("g") and not s.get("done"))
    scripted = use_script([{"text": "Keep it."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "Should I change this?", "starter": False, "direct": True,
                                                          "context": {"kind": "session", "id": planned["id"], "label": "About \u00b7 SECRETLABEL"}})
    said = scripted.history[-1]["text"]
    check("native: a question from a session says which one, with its day", said.startswith("Should I change this?")
          and "session screen" in said and f"schedule_id {planned['id'][1:]}" in said and "that day" not in said and "SECRETLABEL" not in said, said)
    sent = posted("chat_message_sent")[-1]["properties"]
    check("native: and is counted as asked from there", sent.get("source") == "ask" and sent.get("where") == "session", str(sent))
    scripted = use_script([{"text": "Well paced."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "Was that any good?", "context": {"kind": "run", "id": "25163176203", "label": "x"}})
    check("native: a question from a run is a review of that run", "run block" in scripted.history[-1]["text"], scripted.history[-1]["text"])
    scripted = use_script([{"text": "Ok."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "Typed myself"})
    check("a typed message is source typed", posted("chat_message_sent")[-1]["properties"].get("source") == "typed")
    check("and the run's id was for its own turn only: later turns don't carry it",
          not any("25163176203" in h["text"] for h in scripted.history) and "[Asked from" not in scripted.history[-1]["text"],
          str(scripted.history[-3:]))

    # The app's answers: a Coach question for the pilot's people, in their words, with no ids.
    plan = client.get("/app/api/plan", headers=bart).json()
    asks = coach_questions(plan)
    check("the plan answers carry Coach questions for the pilot", len(asks) >= 1, json.dumps(plan)[:300])
    check("worded for the person: no Use Daash, no ids", all(in_their_words(q.get("text", "")) for q in asks), str(asks))
    week = plan.get("week") or {}
    check("the week's question has the week as context", bool((week.get("coach") or {}).get("context", {}).get("week")),
          str(week.get("coach")))
    upcoming = sorted(d for d in [s.get("date") for day in week.get("days") or [] for s in [day, *(day.get("sessions") or [])]]
                      if d and d >= date.today().isoformat())
    shown = client.get(f"/app/api/session/{upcoming[0]}", headers=bart).json() if upcoming else {}
    if shown.get("coach"):
        check("a session's question names its day and session, the ids go as context",
              shown["coach"]["text"].startswith("Talk me through my session on ") and in_their_words(shown["coach"]["text"])
              and shown["coach"]["context"].get("date") == upcoming[0], str(shown.get("coach")))
    run_id = next((a["activityId"] for a in DEMO.get_activities(0, 10)
                   if "run" in str((a.get("activityType") or {}).get("typeKey") or "")), None)
    run = client.get(f"/app/api/run/{run_id}", headers=bart).json() if run_id else {}
    coach = run.get("coach") or {}
    check("a run's question says its day and name, and the run's id goes as context",
          coach.get("text", "").startswith("How did my run on ") and in_their_words(coach["text"])
          and coach.get("context", {}).get("activity_id") == int(run_id), f"{run_id} {coach} {json.dumps(run)[:200]}")
    other_plan = client.get("/app/api/plan", headers=other).json()
    check("without the pilot, no Coach question anywhere", coach_questions(other_plan) == [] and '"coach"' not in json.dumps(other_plan))

    # -- confirm before write ----------------------------------------------------------
    use_script([{"text": "I'll put it on that day.", "tools": [("schedule_workout", {"workout_id": 555002, "date": future})]},
                {"text": "I've proposed it. Tap Confirm to send it to your watch."}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "Put the tempo on that day"})
    pending = [d for k, d in events(r.text) if k == "pending"]
    check("a write comes back as a proposed change with a plain-English summary",
          len(pending) == 1 and "goes to your watch" in pending[0]["text"] and pending[0]["status"] == "pending",
          str(pending))
    check("and nothing ran on Garmin", CALLS["schedule_workout"] == [])
    first = pending[0]["id"]
    r = client.post("/app/api/chat/action", headers=bart, json={"id": first, "decision": "decline"})
    check("Decline cancels it", r.status_code == 200 and r.json()["status"] == "declined", r.text)
    r = client.post("/app/api/chat/action", headers=bart, json={"id": first, "decision": "confirm"})
    check("a declined change can't be confirmed afterwards", r.status_code == 409, r.text)
    check("a declined change never runs", CALLS["schedule_workout"] == [])
    check("chat_write_declined is counted", len(posted("chat_write_declined")) == 1)

    use_script([{"text": "", "tools": [("schedule_workout", {"workout_id": 555002, "date": future})]},
                {"text": "Proposed."}])
    second = [d for k, d in events(client.post("/app/api/chat/send", headers=bart, json={"text": "Again"}).text)
              if k == "pending"][0]["id"]
    r = client.post("/app/api/chat/action", headers=third, json={"id": second, "decision": "confirm"})
    check("someone else can't confirm it, even with chat", r.status_code == 404 and CALLS["schedule_workout"] == [], r.text)
    r = client.post("/app/api/chat/action", headers=bart, json={"id": second, "decision": "confirm"})
    check("Confirm runs it", r.status_code == 200 and r.json()["status"] == "done" and r.json()["refresh"] is True, r.text)
    check("exactly the stored call, once", CALLS["schedule_workout"] == [{"workout_id": 555002, "date": future}],
          str(CALLS["schedule_workout"]))
    r = client.post("/app/api/chat/action", headers=bart, json={"id": second, "decision": "confirm"})
    check("a second Confirm doesn't run it again", r.status_code == 409 and len(CALLS["schedule_workout"]) == 1, r.text)
    r = client.post("/app/api/chat/action", headers=bart, json={"id": second, "decision": "decline"})
    check("nor can it be declined once done", r.status_code == 409, r.text)
    check("chat_write_confirmed is counted", any(e["properties"].get("tool") == "schedule_workout"
                                                 for e in posted("chat_write_confirmed")))
    after = client.get("/app/api/chat", headers=bart).json()["messages"]
    check("the outcome goes in the thread, so the model knows next time",
          after[-1]["role"] == "assistant" and after[-1]["text"].startswith("Done, and I checked it"), str(after[-1]))
    workout_card_checks(client, bart, future)
    scope_checks(client, bart, bart_token)

    # A proposal more than a day old is refused, not run.
    use_script([{"text": "", "tools": [("schedule_workout", {"workout_id": 555002, "date": future})]}, {"text": "ok"}])
    old = [d for k, d in events(client.post("/app/api/chat/send", headers=bart, json={"text": "Once more"}).text)
           if k == "pending"][0]["id"]
    with store._connect() as conn:
        conn.execute("UPDATE chat_messages SET created_at = created_at - 90000 WHERE id = ?", (old,))
    scheduled = len(CALLS["schedule_workout"])
    r = client.post("/app/api/chat/action", headers=bart, json={"id": old, "decision": "confirm"})
    check("a proposal over a day old expires instead of running", r.status_code == 409
          and len(CALLS["schedule_workout"]) == scheduled, r.text)

    # delete_workout already asks first in MCP: the preview read runs, the delete waits for Confirm.
    use_script([{"text": "", "tools": [("delete_workout", {"workout_id": 555099})]}, {"text": "Proposed."}])
    card = [d for k, d in events(client.post("/app/api/chat/send", headers=bart, json={"text": "Delete old tempo"}).text)
            if k == "pending"][0]
    check("a delete is proposed with the workout's name, and nothing is deleted",
          "Old tempo" in card["text"] and CALLS["delete_workout"] == [], str(card))
    client.post("/app/api/chat/action", headers=bart, json={"id": card["id"], "decision": "confirm"})
    check("Confirm deletes it once, with the confirm Garmin's preview asked for",
          CALLS["delete_workout"] == [{"workout_id": 555099, "confirm": "Old tempo"}], str(CALLS["delete_workout"]))

    crew_checks(client, (bart_token, bart, "bart@example.com"), (third_token, third, "third@example.com"),
                (other_token, other, "someone@example.com"))

    # -- the guards -----------------------------------------------------------------------
    CALLS["get_activities"].clear()
    # Limits 11 to 20: the system prompt's own read of recent runs asks for 6.
    scripted = use_script([{"text": "", "tools": [("get_activities", {"limit": n}) for n in range(11, 21)]},
                           {"text": "Done looking."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "Look at everything"})
    model_calls = [c for c in CALLS["get_activities"] if c["limit"] > 10]
    check("no more than 8 tool calls run for one message", len(model_calls) == 8, str(len(model_calls)))
    check("the rest are answered with the limit, not run",
          sum(1 for _, text, err in scripted.results[0] if err and "limit" in text) == 2, str(scripted.results[0][-2:]))

    CALLS["get_activities"].clear()
    scripted = use_script([{"text": "", "tools": [("get_activities", {"limit": 3})]},
                           {"text": "", "tools": [("get_activities", {"limit": 3})]}, {"text": "ok"}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "Twice"})
    check("the same call twice in one message runs once", CALLS["get_activities"].count({"limit": 3}) == 1
          and scripted.results[1][0][2] is True, str(scripted.results))

    wrap_up_checks(client, bart)
    phantom_card_checks(client, bart)

    # Dec 16: a reply's lookups are kept with it, and the next turn reads them under it.
    use_script([{"text": "", "tools": [("get_readiness", {})]}, {"text": "Readiness looked up."}])
    before = len(posted("coach_reply_numbers"))
    client.post("/app/api/chat/send", headers=bart, json={"text": "How ready am I?"})
    nums = posted("coach_reply_numbers")
    check("a reply's numbers are counted, never its words", len(nums) == before + 1
          and set(nums[-1]["properties"]) >= {"numbers", "ungrounded"} and "Readiness" not in json.dumps(nums[-1]),
          str(nums[-1:]))
    scripted = use_script([{"text": "Still the same."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "And now?"})
    last = [m for m in scripted.history if m["role"] == "assistant"][-1]["text"]
    check("the next turn sees the earlier reply's lookup under it", "after looking up get_readiness" in last, last)

    use_script([{"text": "Your week was ", "raise": True}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "Tell me"})
    got = events(r.text)
    check("a stream that dies ends with a short error, not a hang",
          got[-1][0] == "error" and got[-1][1]["code"] == "provider" and "Try again" in got[-1][1]["message"], str(got[-2:]))
    last = client.get("/app/api/chat", headers=bart).json()["messages"][-1]
    check("and what was said so far is saved as partial", last["status"] == "partial" and last["text"] == "Your week was ",
          str(last))

    os.environ["CHAT_DAILY_MESSAGE_CAP"] = str(store.chat_sent_since(store.email_fingerprint("bart@example.com"), 0))
    use_script([{"text": "never"}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "One more"})
    check("past the daily cap: 429 with a clear message", r.status_code == 429 and r.json()["code"] == "cap"
          and "today's limit" in r.json()["error"], r.text)
    check("the cap reply is plain: sentence case, no exclamation mark, no AI wording",
          "!" not in r.json()["error"] and not re.search(r"\bAI\b", r.json()["error"]) and r.json()["error"][0].isupper())
    check("hitting the cap is counted, as a number only", posted("chat_cap_reached")[-1]["properties"].get("cap")
          == int(os.environ["CHAT_DAILY_MESSAGE_CAP"]))
    capped = posted("coach_capped")[-1]["properties"]
    check("coach_capped says the cap, the platform and the language, and nothing else",
          capped.get("cap") == int(os.environ["CHAT_DAILY_MESSAGE_CAP"]) and capped.get("platform") == "pwa"
          and capped.get("lang") == "en" and not ({"text", "message"} & set(capped)), str(capped))
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "I have chest pain"})
    check("chest pain is answered past the cap", r.status_code == 200 and "medical help" in r.text, r.text)
    os.environ.pop("CHAT_DAILY_MESSAGE_CAP")
    check("the cap defaults to 30 a day", chat_pilot.env()["daily_cap"] == 30)
    os.environ["CHAT_DAILY_MESSAGE_CAP"] = "250"
    check("and CHAT_DAILY_MESSAGE_CAP changes it", chat_pilot.env()["daily_cap"] == 250)
    os.environ["CHAT_DAILY_MESSAGE_CAP"] = ROOMY_CAP
    turn_checks(client, bart)

    # -- feedback, a new thread, privacy ---------------------------------------------------
    answer = next(m for m in client.get("/app/api/chat", headers=bart).json()["messages"] if m["role"] == "assistant"
                  and m["text"])
    r = client.post("/app/api/chat/feedback", headers=bart, json={"id": answer["id"], "value": "down"})
    check("thumbs down is kept", r.status_code == 200 and any(
        m.get("feedback") == "down" for m in client.get("/app/api/chat", headers=bart).json()["messages"]))
    check("chat_feedback is counted", posted("chat_feedback")[-1]["properties"].get("value") == "down")
    coach_feedback_checks(client, bart, answer["id"])
    memory_checks(client, bart, bart_token)
    day_limit_checks(client, bart, bart_token)
    clash_checks(client, bart)
    change_day_checks(client, bart)
    hard_days_checks(client, bart)
    several_checks(client, bart)
    direct_checks(client, bart)
    check("nothing personal goes to PostHog: no message text on any chat event",
          not any("Four runs" in json.dumps(e) or "Delete old tempo" in json.dumps(e) for e in SENT))
    with store._connect() as conn:
        raw = conn.execute("SELECT content_enc FROM chat_messages WHERE content_enc IS NOT NULL LIMIT 1").fetchone()[0]
    check("messages are encrypted at rest", b"Four runs" not in raw and b"How did" not in raw)
    client.post("/app/api/chat/new", headers=bart, json={})
    check("New chat starts an empty thread", client.get("/app/api/chat", headers=bart).json()["messages"] == [])

    import anyio

    anyio.run(hosted.forget_person, bart_token)
    with store._connect() as conn:
        left = conn.execute("SELECT COUNT(*) FROM chat_messages WHERE person = ?",
                            (store.email_fingerprint("bart@example.com"),)).fetchone()[0]
    check("deleting the account deletes the chat", left == 0, str(left))
    with store._connect() as conn:
        notes_left = conn.execute("SELECT COUNT(*) FROM coach_notes WHERE person = ?",
                                  (store.email_fingerprint("bart@example.com"),)).fetchone()[0]
    check("and what the coach knew", notes_left == 0, str(notes_left))

    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


def coach_feedback_checks(client: TestClient, bart: dict, reply_id: int) -> None:
    """The Coach and app baseline (Dec 5): its events, the feedback form, the thumbs-down reason."""
    # -- what a question is about: keyword rules, one category each ---------------------------------
    asked = {
        "How did this week go?": "data_question", "I'm short on time tomorrow, adjust": "plan_change",
        "Move my long run to Saturday": "plan_change", "Am I recovered enough for a hard session today?": "recovery_sleep",
        "What's on my plan this weekend?": "data_question", "My knee hurts when I run downhill": "unwell_injury",
        "I'm not feeling 100% today. Can you help me adjust my week?": "unwell_injury",
        "Should I take a gel at km 10 of the half?": "fueling", "What should I eat before a long run?": "fueling",
        "How should I taper for my marathon?": "race_prep", "What is my goal time for the 10k?": "race_prep",
        "Talk me through my session on Sat 5 Dec (Tempo 3x10min). Should it change?": "workout_explain",
        "What pace should I run my easy runs?": "pacing", "Can I swap Tuesday's run for a gym session?": "plan_change",
        "How was my sleep this week?": "recovery_sleep", "Add some strength work to my week": "strength_other_sport",
        "I'd like to cycle on Sunday instead": "strength_other_sport", "내일 롱런을 토요일로 옮겨줘": "plan_change",
        "무릎이 아파요": "unwell_injury", "페이스를 어떻게 잡아야 해요?": "pacing", "수면이 부족해요": "recovery_sleep",
        "hello": "other", "": "other", None: "other"}
    wrong = {q: (coach_topics.category(q), want) for q, want in asked.items() if coach_topics.category(q) != want}
    check("questions land in the right one of the ten categories, English and Korean", not wrong, str(wrong))
    check("the categories are exactly the ten, and a message is always one of them",
          set(coach_topics.CATEGORIES) == {"workout_explain", "plan_change", "pacing", "fueling", "race_prep", "recovery_sleep",
                                           "data_question", "strength_other_sport", "unwell_injury", "other"}
          and all(coach_topics.category(q) in coach_topics.CATEGORIES for q in ("x" * 5000, "???", "1h25 vs 1h35")))
    check("something that hurts comes first, even beside a race or a plan change",
          coach_topics.category("My knee hurts, can I still race on Sunday or should I move my run?") == "unwell_injury")
    # -- the finer reading that is counted (Dec 22). Invented examples.
    finer = {
        "How did my last week look?": "week_review", "Am I on track for my race?": "plan_progress",
        "Is my goal of 1:45 realistic?": "plan_progress", "Can I run sub 50 for the 10k?": "plan_progress",
        "Build me a 12 week marathon plan": "plan_build", "Make me a 5x1km interval session": "workout_build",
        "What's my run tomorrow?": "next_session", "What should I do today?": "next_session",
        "Move today's run to Friday": "plan_change", "What should I eat before tomorrow's run?": "fueling",
        "My workout isn't showing on my watch": "app_help", "Why didn't it sync?": "app_help",
        "Delete all old workouts": "calendar_cleanup", "Clean up my calendar": "calendar_cleanup",
        "Reply in English please": "language", "한국어로 답해줘": "language", "오늘 훈련 뭐야?": "next_session",
        "Who is in my crew?": "crew", "What pace should I run my easy runs?": "pacing",
        "How was my sleep this week?": "recovery_sleep", "My knee hurts, build me a new plan": "unwell_injury",
        "What does threshold mean?": "workout_explain", "hello": "other", "": "other", None: "other"}
    wrong = {q: (coach_topics.label(q), want) for q, want in finer.items() if coach_topics.label(q) != want}
    check("the counted label knows more kinds of question than the ten", not wrong, str(wrong))
    label = coach_topics.label
    check("what the turn did counts: a run review, a weekly review, the plan builder, a proposed change",
          [label("the one on Sunday?", run=True), label("and?", week=True), label("sub 4", plan=True),
           label("the other way round", proposed={"change_several"})] == ["past_run", "week_review", "plan_build", "plan_change"])
    check("a short answer to the Coach is a follow-on, and only after a reply",
          [label(t, after_reply=True) for t in ("Yes", "ok do it", "네", "Tuesday then")] == ["follow_on"] * 4
          and label("Tuesday then") == "other" and label("Yes, move it to Friday", after_reply=True) == "plan_change"
          and label("x" * 61, after_reply=True) == "other")
    check("something that hurts stays first, whatever the turn did", label("My calf hurts after that run", run=True) == "unwell_injury")
    check("every label is a known word, and the ten are still among them",
          set(coach_topics.CATEGORIES) <= set(coach_topics.LABELS) and len(set(coach_topics.LABELS)) == len(coach_topics.LABELS)
          and all(label(q) in coach_topics.LABELS for q in (*finer, "x" * 5000, "???")))
    import timeit

    check("it is instant: a thousand classifications in well under a second",
          timeit.timeit(lambda: coach_topics.category("Can you move my tempo to Friday, my calf is a bit sore?"), number=1000) < 1.0
          and timeit.timeit(lambda: label("give me a " + "very " * 100), number=100) < 1.0)

    # -- the events a send and a reply make ------------------------------------------------------
    sent = posted("coach_message_sent")
    shown = posted("coach_reply_shown")
    check("every reply makes coach_message_sent and coach_reply_shown", bool(sent) and bool(shown))
    p = sent[-1]["properties"]
    check("coach_message_sent has a length bucket, a source, a platform and a language, and no words",
          p.get("length_bucket") in ("xs", "s", "m", "l", "xl") and p.get("source") in ("typed", "ask", "starter")
          and p.get("category") in coach_topics.LABELS
          and p.get("platform") == "pwa" and p.get("lang") == "en" and not ({"text", "message", "content"} & set(p)), str(p))
    q = shown[-1]["properties"]
    check("coach_reply_shown has latency, tokens in and out, and whether it failed",
          isinstance(q.get("latency_ms"), int) and "input_tokens" in q and "output_tokens" in q
          and isinstance(q.get("error"), bool) and q.get("platform") == "pwa", str(q))
    check("a reply that was cut off says error true", any(e["properties"].get("error") is True for e in shown))
    check("the buckets", [chat_pilot.length_bucket(n) for n in (1, 20, 21, 60, 61, 160, 161, 400, 401)]
          == ["xs", "xs", "s", "s", "m", "m", "l", "l", "xl"])
    out_of_room_checks(client, bart)
    pain_turn_checks(client, bart)
    pain_guard_checks(client, bart)
    on_track_checks(client, bart)
    pain_rest_checks(client, bart)
    sent_day_checks()
    today_checks()
    pain_answer_checks()
    notes_split_checks()
    use_script([{"text": "Fine."}])
    ios = {**bart, "X-Daash-Platform": "ios", "X-Daash-Layout": "native", "X-Daash-App-Version": "1.4.0"}
    client.post("/app/api/chat/send", headers=ios, json={"text": "A message sent from the iPhone app"})
    check("the native app's header makes the platform ios", posted("coach_message_sent")[-1]["properties"].get("platform") == "ios")
    check("no event carries what was typed or answered", not any("sent from the iPhone" in json.dumps(e) for e in SENT))

    # -- coach_opened and app_opened -------------------------------------------------------------
    r = client.post("/app/api/event", headers=ios, json={"name": "coach_opened", "properties": {"entry": "today"}})
    o = posted("coach_opened")[-1]["properties"]
    check("coach_opened says where it was opened from, the platform and the language",
          r.status_code == 200 and o.get("entry") == "today" and o.get("platform") == "ios" and o.get("lang") == "en", str(o))
    client.post("/app/api/event", headers=bart, json={"name": "coach_opened", "properties": {"entry": "a message I typed"}})
    check("an entry that is not a known word is dropped, not kept",
          "entry" not in posted("coach_opened")[-1]["properties"], str(posted("coach_opened")[-1]["properties"]))
    client.post("/app/api/event", headers=ios, json={"name": "app_opened", "properties": {"source": "native"}})
    a = posted("app_opened")[-1]["properties"]
    check("app_opened from the native app says source native and the platform", a.get("source") == "native" and a.get("platform") == "ios", str(a))
    client.post("/app/api/event", headers=bart, json={"name": "app_opened", "properties": {"source": "pwa", "standalone": True}})
    check("and from the web app says pwa", posted("app_opened")[-1]["properties"].get("platform") == "pwa")

    # -- race_result_viewed: two booleans, never text ------------------------------------------------
    client.post("/app/api/event", headers=ios, json={"name": "race_result_viewed", "properties": {
        "beat_goal": True, "has_goal": True, "headline": "Battersea Half done in 1:21:33", "name": "Battersea Half"}})
    rv = posted("race_result_viewed")[-1]["properties"]
    check("race_result_viewed keeps beat_goal and has_goal as booleans, with the platform and language",
          rv.get("beat_goal") is True and rv.get("has_goal") is True and rv.get("platform") == "ios" and rv.get("lang") == "en", str(rv))
    check("and drops any text sent with it (a headline, a race name)", "headline" not in rv and "name" not in rv
          and not any("Battersea" in json.dumps(e) for e in SENT), str(rv))
    client.post("/app/api/event", headers=bart, json={"name": "race_result_viewed", "properties": {"beat_goal": "yes", "has_goal": False}})
    rv = posted("race_result_viewed")[-1]["properties"]
    check("a value that is not a boolean is dropped, a false one is kept", "beat_goal" not in rv and rv.get("has_goal") is False
          and rv.get("platform") == "pwa", str(rv))

    native_launch_checks(client, ios)

    # -- Send feedback ---------------------------------------------------------------------------
    from garmin_mcp import support_mail

    mails: list[dict] = []
    real_send = support_mail.send_feedback
    support_mail.send_feedback = lambda subject, text, reply_to=None: mails.append(
        {"subject": subject, "text": text, "reply_to": reply_to}) or True
    try:
        r = client.post("/app/api/feedback", json={"type": "idea", "text": "hello"})
        check("feedback needs sign-in", r.status_code == 401, str(r.status_code))
        r = client.post("/app/api/feedback", headers=ios, json={"type": "nonsense", "text": "x"})
        check("an unknown type is refused", r.status_code == 400)
        r = client.post("/app/api/feedback", headers=ios, json={"type": "app", "text": "   "})
        check("empty words are refused", r.status_code == 400)
        r = client.post("/app/api/feedback", headers=ios, json={
            "type": "bug", "text": "The Plan tab froze when I moved Thursday", "contact_ok": False,
            "screen": "plan", "app_version": "1.4.0"})
        check("feedback is kept and emailed to support, with the type, platform, version and screen",
              r.status_code == 200 and len(mails) == 1 and "bug" in mails[0]["subject"] and "ios" in mails[0]["subject"]
              and "froze when I moved Thursday" in mails[0]["text"] and "Screen: plan" in mails[0]["text"]
              and "App version: 1.4.0" in mails[0]["text"], str(mails))
        check("without OK to contact me there is no reply-to, and the email says not to write back",
              mails[0]["reply_to"] is None and "don't write back" in mails[0]["text"])
        f = posted("feedback_sent")[-1]["properties"]
        check("PostHog hears only the type, the platform and the language, never the words",
              f.get("type") == "bug" and f.get("platform") == "ios" and f.get("lang") == "en"
              and not any("froze when I moved" in json.dumps(e) for e in SENT), str(f))
        r = client.post("/app/api/feedback", headers=bart, json={"type": "coach", "text": "Great answers", "contact_ok": True})
        check("with OK to contact me the person's address is the reply-to",
              r.status_code == 200 and mails[-1]["reply_to"] == "bart@example.com" and "Reply to: bart@example.com" in mails[-1]["text"],
              str(mails[-1]))
        with store._connect() as conn:
            raw = conn.execute("SELECT text_enc FROM feedback WHERE kind = 'bug'").fetchone()[0]
        check("feedback is encrypted at rest", b"froze when I moved" not in raw)
        for i in range(3):
            client.post("/app/api/feedback", headers=ios, json={"type": "app", "text": f"more {i}"})
        r = client.post("/app/api/feedback", headers=ios, json={"type": "app", "text": "one too many"})
        check("five feedback messages a day, then a kind 429", r.status_code == 429 and "Thank you" in r.json()["error"], r.text)

        # -- a thumbs-down: a reason word and a note, kept on the stored reply --------------------
        before = len(mails)
        cat = store.chat_pair_category(reply_id, store.email_fingerprint("bart@example.com"))
        check("the pair was classified after the reply: the category is a known label", cat in coach_topics.LABELS, str(cat))
        client.post("/app/api/chat/feedback", headers=ios, json={"id": reply_id, "value": "up"})
        n_events = len(posted("coach_feedback"))
        r = client.post("/app/api/chat/feedback", headers=ios, json={"id": reply_id, "value": "down"})
        cf = posted("coach_feedback")
        check("a thumbs-down fires coach_feedback with the rating and the category and no reason yet",
              r.status_code == 200 and len(cf) == n_events + 1 and cf[-1]["properties"].get("rating") == "down"
              and cf[-1]["properties"].get("category") == cat and "reason" not in cf[-1]["properties"], str(cf[-1:]))
        check("and it says where it was rated: the native app's platform here, pwa from the web app (Dec 7)",
              cf[-1]["properties"].get("platform") == "ios", str(cf[-1:]))
        client.post("/app/api/chat/feedback", headers=bart, json={"id": reply_id, "value": "up"})
        check("  a rating from the web app is pwa", posted("coach_feedback")[-1]["properties"].get("platform") == "pwa",
              str(posted("coach_feedback")[-1:]))
        client.post("/app/api/chat/feedback", headers=ios, json={"id": reply_id, "value": "down"})
        n_events = len(posted("coach_feedback")) - 1
        r = client.post("/app/api/chat/feedback", headers=ios, json={
            "id": reply_id, "value": "down", "reason": "too_long", "note": "It rambled about my knee"})
        cf = posted("coach_feedback")
        check("adding a reason word fires coach_feedback again, with the reason", len(cf) == n_events + 2
              and cf[-1]["properties"].get("reason") == "too_long" and cf[-1]["properties"].get("rating") == "down", str(cf[-1:]))
        check("a note is emailed to support, with the reason and category, and without the question or the reply",
              len(mails) == before + 1 and "rambled about my knee" in mails[-1]["text"] and "too_long" in mails[-1]["text"]
              and "Category: " in mails[-1]["text"] and "Coach reply" in mails[-1]["subject"] and mails[-1]["reply_to"] is None
              and "How did this week" not in mails[-1]["text"], str(mails[-1:]))
        mine = [row for row in store.chat_thumbs_down(0) if row["id"] == reply_id]
        check("the rating, reason and note are kept on the reply, with its question beside it",
              len(mine) == 1 and mine[0]["reason"] == "too_long" and mine[0]["note"] == "It rambled about my knee"
              and mine[0]["question"] and mine[0]["reply"] and mine[0]["category"] == cat and mine[0]["lang"] == "en", str(mine))
        client.post("/app/api/chat/feedback", headers=ios, json={"id": reply_id, "value": "down", "reason": "wrong"})
        mine = [row for row in store.chat_thumbs_down(0) if row["id"] == reply_id]
        check("sending a new reason replaces the reason and the note", mine[0]["reason"] == "wrong" and mine[0]["note"] == "", str(mine))
        client.post("/app/api/chat/feedback", headers=ios, json={"id": reply_id, "value": "down", "reason": "It ignored my calf"})
        mine = [row for row in store.chat_thumbs_down(0) if row["id"] == reply_id]
        check("words that are not one of the four reasons (an older build) are the note",
              mine[0]["reason"] is None and mine[0]["note"] == "It ignored my calf", str(mine))
        r = client.post("/app/api/chat/feedback", headers=ios, json={"id": reply_id, "value": "up"})
        check("a thumbs-up replaces it all: rated up, no reason, no note, gone from the thumbs-down list",
              r.status_code == 200 and not [row for row in store.chat_thumbs_down(0) if row["id"] == reply_id]
              and posted("coach_feedback")[-1]["properties"].get("rating") == "up")
        client.post("/app/api/chat/feedback", headers=ios, json={"id": reply_id, "value": "down", "reason": "didnt_answer", "note": "Never answered"})
        check("PostHog never hears a note, a question or a reply",
              not any(w in json.dumps(e) for e in SENT for w in ("rambled about my knee", "Never answered", "ignored my calf")))
        check("only the form fires feedback_sent: a thumbs-down does not", not any(
            e["properties"].get("type") == "coach_reply" for e in SENT if e["event"] == "feedback_sent"))
        r = client.post("/app/api/chat/feedback", headers=ios, json={"id": 999999, "value": "down", "reason": "wrong"})
        check("a reply that is not yours or isn't there is a 404", r.status_code == 404)

        # -- the weekly report, and what the retention keeps ---------------------------------------
        from garmin_mcp import coach_report

        full = coach_report.report(7)
        check("the report lists the thumbs-down with its question, reply, reason and note, and the category counts",
              "Never answered" in full and "didnt_answer" in full and "Questions by category" in full
              and "Replies rated thumbs-down: " in full and "\n  question " in full, full[:400])
        counts_only = coach_report.report(7, counts_only=True)
        check("--counts has no question, reply or note", "Never answered" not in counts_only and "\n  question " not in counts_only
              and "Questions by category" in counts_only)
        check("a person is a short code, never their address or fingerprint",
              "bart@example.com" not in full and store.email_fingerprint("bart@example.com") not in full)
        # Dec 8: every question, for the owner to read what people ask (not only the thumbs-down).
        whole = coach_report.everything(7)
        asked = store.chat_questions(int(time.time()) - 7 * 86400)
        check("--all lists every question asked, each with the reply it got and how it ended",
              len(asked) >= 5 and all(a["question"] in " ".join(whole.split()) for a in asked[:5])
              and whole.count("\n  question ") == len(asked) and whole.count("\n  reply ") == len(asked), whole[:500])
        check("a reply cut off is marked partial, and the head counts them",
              any(a["status"] == "partial" for a in asked) and "| partial" in whole and "cut off or failed" in whole.split("\n")[1])
        check("a question that proposed a change says which", any(a["proposed"] for a in asked) and "proposed " in whole)
        check("--all names nobody: a short code, never an address or fingerprint",
              "bart@example.com" not in whole and store.email_fingerprint("bart@example.com") not in whole)
        only = coach_report.everything(7, replies=False)
        check("--no-replies has the questions and no replies", "\n  question " in only and "\n  reply " not in only)
        code = coach_report._who(asked[0]["person"])
        mine = coach_report.everything(7, person=code)
        check("--person keeps one person's questions", mine.count("=== person ") == 1 and f"person {code}" in mine)
        old = int(time.time()) - 95 * 86400
        thread = store.chat_thread("retention-test")
        old_id = store.chat_add(thread, "retention-test", "user", "sent", "an old question")
        keep_id = store.chat_add(thread, "retention-test", "user", "sent", "a recent question")
        with store._connect() as conn:
            conn.execute("UPDATE chat_messages SET created_at = ? WHERE id = ?", (old, old_id))
        gone = store.chat_prune()
        left = {m["id"] for m in store.chat_messages(thread)}
        check("Coach messages older than 90 days are deleted, newer ones stay", gone >= 1 and old_id not in left and keep_id in left, str(left))
        check("and the hourly guard stops it running on every send", store.chat_prune_maybe() == 0)

        # -- what the Coach is told about time -----------------------------------------------------
        check("the Coach's prompt says to check time arithmetic, with 1h25 and 1h35 worked",
              "Check time arithmetic" in chat_pilot.PROMPT and "1h25 is 85 minutes" in chat_pilot.PROMPT
              and "1h35 is 95" in chat_pilot.PROMPT and "crosses" in chat_pilot.PROMPT)
        import importlib.util

        spec = importlib.util.spec_from_file_location("chat_replay", ROOT / "scripts" / "chat_replay.py")
        replay = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(replay)
        check("the replay's check catches a time over 90 minutes called under it, and passes a correct answer",
              not replay.arithmetic_ok("1h35 is under 90 minutes, so you're fine.")
              and not replay.arithmetic_ok("Your 1h35 run was below 90 minutes.")
              and replay.arithmetic_ok("1h25 is 85 minutes, under 90. 1h35 is 95 minutes, over 90.")
              and replay.arithmetic_ok("The range crosses 90 minutes: 1h25 is under it and 1h35 is over it."))
        check("and the arithmetic case is one of the replay's prompts",
              any(p.get("check") == "arithmetic" and "90 minutes" in p["text"] for p in replay.prompts()))
    finally:
        support_mail.send_feedback = real_send


def memory_checks(client: TestClient, bart: dict, bart_token: str) -> None:
    """What the coach knows (Dec 5, coach_memory.py): a few short lines and the runner's race targets,
    proposed by the coach and saved on the runner's Save, written directly from the connector, listed
    and forgotten from You, in every system prompt ahead of Garmin's figures."""
    import anyio
    from garmin_mcp import coach_memory, official

    fact = "Half pace agreed with Claude: 1:21 to 1:22"
    race_day = (chat_pilot._today() + timedelta(days=2)).isoformat()
    fake_plan = {"weeks": [], "races": [
        {"name": "Riverside Half", "date": race_day, "tier": "key", "distance_km": 21.1},
        {"name": "Spring Marathon", "date": (chat_pilot._today() + timedelta(days=120)).isoformat(), "tier": "goal",
         "target": "sub-3:00", "distance_km": 42.2}]}
    real_plan_answer = server._plan_answer

    async def plan_with_races(label=None):
        return json.loads(json.dumps(fake_plan))

    # -- the store: a cap, a length limit, encrypted at rest --------------------------------------------
    someone = "memory-test-person"
    for i in range(coach_memory.MAX_LINES):
        coach_memory.apply_change(someone, f"Line number {i}")
    try:
        coach_memory.apply_change(someone, "One too many")
        capped = False
    except coach_memory.NoteError as exc:
        capped = "12 lines" in str(exc)
    check("at most 12 lines a person: the 13th is refused with the lines to forget",
          capped and len(store.coach_notes(someone)) == coach_memory.MAX_LINES)
    try:
        coach_memory.apply_change("another-person", "x" * (coach_memory.MAX_CHARS + 1))
        too_long = False
    except coach_memory.NoteError as exc:
        too_long = "140 characters" in str(exc)
    check("a line over 140 characters is refused, never cut", too_long and not store.coach_notes("another-person"))
    check("a line exactly 140 characters is kept",
          coach_memory.apply_change("another-person", "y" * coach_memory.MAX_CHARS).get("saved") == "y" * 140)
    with store._connect() as conn:
        raw = conn.execute("SELECT text_enc FROM coach_notes WHERE person = ? LIMIT 1", (someone,)).fetchone()[0]
    check("lines are encrypted at rest", b"Line number" not in raw)
    check("targets read as a time, a range or sub, and nothing else",
          [coach_memory.clean_target(t) for t in ("1:21", "1:21-1:22", "1:21 to 1:22", "Sub 3:00", "none")]
          == ["1:21", "1:21 to 1:22", "1:21 to 1:22", "sub 3:00", None])

    # -- the app's list, empty ---------------------------------------------------------------------------
    r = client.get("/app/api/chat/memory", headers=bart)
    check("You's list starts empty, with its limits", r.status_code == 200 and r.json() == {
        "lines": [], "max_lines": 12, "max_chars": 140}, r.text)
    check("signed out, the list says 401 like every app route", client.get("/app/api/chat/memory").status_code == 401)

    # -- a line added by hand on You, with its kind (Dec 6: the phone's Coach memory merged in) ------------
    r = client.post("/app/api/chat/memory/add", headers=bart, json={"text": "  Left achilles  · 12 Nov ", "kind": "injury"})
    check("a line typed on You is kept as typed, with its kind, from the app",
          r.status_code == 200 and r.json()["lines"][0]["text"] == "Left achilles · 12 Nov"
          and r.json()["lines"][0]["kind"] == "injury" and r.json()["lines"][0]["source"] == "app"
          and r.json()["id"] == r.json()["lines"][0]["id"], r.text)
    hand_id = r.json()["id"]
    refused = {
        "duplicate": client.post("/app/api/chat/memory/add", headers=bart, json={"text": "left achilles · 12 nov", "kind": "note"}),
        "too_long": client.post("/app/api/chat/memory/add", headers=bart, json={"text": "z" * 141}),
        "empty": client.post("/app/api/chat/memory/add", headers=bart, json={"text": "  "}),
        "kind": client.post("/app/api/chat/memory/add", headers=bart, json={"text": "Fine", "kind": "mood"}),
    }
    check("the same limits as the coach's, refused with a code the app reads (a duplicate is a 409)",
          all(r.json().get("code") == code for code, r in refused.items())
          and refused["duplicate"].status_code == 409 and refused["too_long"].status_code == 400
          and len(refused["kind"].json()["lines"]) == 1, str({c: r.text[:80] for c, r in refused.items()}))
    check("a line with no kind is fine",
          client.post("/app/api/chat/memory/add", headers=bart, json={"text": "Mornings only"}).json()["lines"][1]["kind"] is None)
    scripted = use_script([{"text": "Noted."}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "Anything to watch?"})
    check("the prompt labels a line with its kind, and leaves one without bare",
          f"{hand_id}. Injury or niggle: Left achilles · 12 Nov" in scripted.system
          and f"{hand_id + 1}. Mornings only" in scripted.system, scripted.system[-800:])
    someone_full = "memory-full-person"
    for i in range(coach_memory.MAX_LINES):
        coach_memory.apply_change(someone_full, f"Kept {i}", source="app", kind="note")
    try:
        coach_memory.apply_change(someone_full, "Thirteenth", source="app")
        full_code = None
    except coach_memory.NoteError as exc:
        full_code = exc.code
    check("a full list says full", full_code == "full")
    r = client.delete("/app/api/chat/memory", headers=bart)
    check("Clear memory clears the whole list", r.status_code == 200 and r.json()["lines"] == []
          and any(e["event"] == "coach_memory_changed" and e["properties"].get("action") == "clear" for e in SENT), r.text)

    # -- the coach proposes a line; nothing is kept until Save -------------------------------------------
    scripted = use_script([{"text": "Worth keeping.", "tools": [("update_coach_notes", {"note": f"  {fact} "})]},
                           {"text": "I've proposed saving that."}])
    r = client.post("/app/api/chat/send", headers=bart, json={"text": "Remember my half pace is 1:21 to 1:22"})
    pending = [d for k, d in events(r.text) if k == "pending"]
    check("the coach is offered update_coach_notes and set_race_target, in its own words",
          any(t["name"] == "update_coach_notes" and "140 characters" in t["description"]
              and "taps Confirm" in t["description"] for t in scripted.tools)
          and any(t["name"] == "set_race_target" for t in scripted.tools))
    check("a proposed line is a card saying what will be kept, and nothing is kept yet",
          len(pending) == 1 and pending[0]["tool"] == "update_coach_notes"
          and pending[0]["text"] == f"Save to what the coach knows: “{fact}”"
          and client.get("/app/api/chat/memory", headers=bart).json()["lines"] == [], json.dumps(pending))
    card = pending[0]["id"]
    told = json.loads(scripted.results[0][0][1])
    check("the model is told it's proposed and waits for Save", told.get("status") == "proposed")
    r = client.post("/app/api/chat/memory/save", headers=bart, json={"id": card})
    lines = client.get("/app/api/chat/memory", headers=bart).json()["lines"]
    check("Save keeps it, checked back, and the thread says so",
          r.status_code == 200 and r.json()["status"] == "done" and r.json()["verified"] == "yes"
          and [x["text"] for x in lines] == [fact] and lines[0]["source"] == "coach"
          and "checked it" in r.json()["message"], r.text)
    r = client.post("/app/api/chat/memory/save", headers=bart, json={"id": card})
    check("a second Save runs nothing", r.status_code == 409 and len(client.get("/app/api/chat/memory", headers=bart).json()["lines"]) == 1)
    line_id = lines[0]["id"]

    # -- the next prompt carries it, ahead of Garmin's estimate ---------------------------------------
    server._plan_answer = plan_with_races
    try:
        scripted = use_script([{"text": "Your target is what you agreed."}])
        client.post("/app/api/chat/send", headers=bart, json={"text": "Why this race?"})
        system = scripted.system
        check("every prompt has what the runner has told the coach, before the plan and Garmin's figures",
              "What the runner has told you" in system and fact in system
              and system.index(fact) < system.index("Races and milestones ahead") < system.index("Fitness"), system[-1500:])
        check("and the order of trust: the runner's targets and lines, recent evidence, then Garmin's estimate",
              "order of trust" in system and "\"Garmin's estimate\"" in system and "set_race_target" in system)
        check("a race with no target says so", "Riverside Half (key, 21.1 km, no target set)" in system)

        # -- a race target, proposed and saved ------------------------------------------------------
        scripted = use_script([{"text": "Shall I save it?", "tools": [("set_race_target", {"race": "riverside", "target": "1:21-1:22"})]},
                               {"text": "Proposed."}])
        r = client.post("/app/api/chat/send", headers=bart, json={"text": "Set Riverside to 1:21 to 1:22"})
        pending = [d for k, d in events(r.text) if k == "pending"]
        check("a target is a card naming the race, its day and the range",
              len(pending) == 1 and pending[0]["tool"] == "set_race_target" and "Riverside Half" in pending[0]["text"]
              and "1:21 to 1:22" in pending[0]["text"], json.dumps(pending))
        scripted = use_script([{"text": "x", "tools": [("set_race_target", {"race": "Moon Marathon", "target": "2:59"})]},
                               {"text": "y"}])
        client.post("/app/api/chat/send", headers=bart, json={"text": "And the moon one"})
        said = json.loads(scripted.results[0][0][1])
        check("a race that isn't in the plan makes no card: the model hears the races ahead",
              "isn't in the plan" in said.get("error", "") and "Riverside Half" in said["error"], str(said))
        r = client.post("/app/api/chat/action", headers=bart, json={"id": pending[0]["id"], "decision": "confirm"})
        reset = official._user.set(bart_token)
        try:
            plan = anyio.run(server.get_plan)
        finally:
            official._user.reset(reset)
        riverside = next(x for x in plan["races"] if x["name"] == "Riverside Half")
        check("Confirm on the web app saves it too, and get_plan shows it as the runner's own",
              r.status_code == 200 and riverside.get("target") == "1:21 to 1:22" and riverside.get("target_by") == "runner",
              r.text + str(riverside))
        scripted = use_script([{"text": "ok"}])
        client.post("/app/api/chat/send", headers=bart, json={"text": "And now?"})
        check("the prompt lists the target as the runner's own",
              "Riverside Half (key, 21.1 km, target 1:21 to 1:22, the runner's own)" in scripted.system)
    finally:
        server._plan_answer = real_plan_answer

    # -- forgetting: from a card, and from You ----------------------------------------------------------
    scripted = use_script([{"text": "x", "tools": [("update_coach_notes", {"line": line_id, "forget": True})]}, {"text": "y"}])
    pending = [d for k, d in events(client.post("/app/api/chat/send", headers=bart, json={"text": "Forget that"}).text)
               if k == "pending"]
    check("forgetting is a card too, quoting the line", pending and pending[0]["text"] == f"Forget this from what the coach knows: “{fact}”")
    client.post("/app/api/chat/action", headers=bart, json={"id": pending[0]["id"], "decision": "confirm"})
    check("confirmed, the line is gone", client.get("/app/api/chat/memory", headers=bart).json()["lines"] == [])
    scripted = use_script([{"text": "x", "tools": [("update_coach_notes", {"line": 999999, "forget": True})]}, {"text": "y"}])
    client.post("/app/api/chat/send", headers=bart, json={"text": "Forget line nine"})
    check("an unknown line makes no card", "There's no line" in json.loads(scripted.results[0][0][1]).get("error", ""))
    r = client.post("/app/api/chat/memory/save", headers=bart, json={"id": card - 1})
    check("Save takes only a line or a target, never another change", r.status_code == 404, r.text)

    # -- the connector: the same store, written directly -----------------------------------------------
    reset = official._user.set(bart_token)
    try:
        listed = {t.name for t in anyio.run(server.mcp.list_tools)}
        check("off the hosted server the connector doesn't list them", not (server.NOTE_TOOLS & listed))
        made = anyio.run(lambda: server.update_coach_notes(note="Prefers long runs on Sunday"))
        got = anyio.run(server.get_coach_notes)
        check("on the connector a line is written directly and read back",
              made.get("saved") == "Prefers long runs on Sunday" and [x["text"] for x in got["lines"]] == ["Prefers long runs on Sunday"]
              and got["max_lines"] == 12, str(got))
        check("and the app's list has it, from the assistant",
              client.get("/app/api/chat/memory", headers=bart).json()["lines"][0]["source"] == "assistant")
        bad = anyio.run(lambda: server.update_coach_notes(note="z" * 200))
        check("the connector's tool refuses a line too long, with the limit", "140" in bad.get("error", ""))
        annotations = server._annotations("update_coach_notes")
        check("they are marked as writes, titled", annotations.read_only_hint is False and bool(annotations.title)
              and server._annotations("get_coach_notes").read_only_hint is True)
    finally:
        official._user.reset(reset)
    lid = client.get("/app/api/chat/memory", headers=bart).json()["lines"][0]["id"]
    before = client.get("/app/api/chat/memory", headers=bart).json()["lines"][0]
    r = client.get("/app/api/chat/memory/plan", headers=bart)
    check("the plan's facts have their own read, for whoever is signed in", r.status_code == 200 and r.json()["failed"] is False
          and {"goal", "days"} <= {x["key"] for x in r.json()["rows"]} and client.get("/app/api/chat/memory/plan").status_code == 401, r.text)
    r = client.post(f"/app/api/chat/memory/{lid}", headers=bart, json={"text": "  Half pace  agreed: 1:20 "})
    after = r.json()["lines"][0]
    check("Edit on You (Dec 22) changes a line's words, keeps its kind, and says it was the app",
          r.status_code == 200 and after["text"] == "Half pace agreed: 1:20" and after["kind"] == before["kind"]
          and after["id"] == lid and after["source"] == "app", r.text)
    r = client.post(f"/app/api/chat/memory/{lid}", headers=bart, json={"text": "Half pace agreed: 1:20", "kind": "goal"})
    check("and its kind when one is picked, the same words being no duplicate of itself", r.json()["lines"][0]["kind"] == "goal", r.text)
    second = client.post("/app/api/chat/memory/add", headers=bart, json={"text": "Mornings only"}).json()["id"]
    bad = {"empty": ({"text": " "}, lid, 400), "too_long": ({"text": "z" * 141}, lid, 400), "kind": ({"text": "Fine", "kind": "mood"}, lid, 400),
           "duplicate": ({"text": "mornings ONLY"}, lid, 409), "missing": ({"text": "Fine"}, 999999, 404)}
    got = {code: client.post(f"/app/api/chat/memory/{i}", headers=bart, json=b) for code, (b, i, _) in bad.items()}
    check("a change that can't be kept is refused with its code, and the list as it stands",
          all(got[c].status_code == bad[c][2] and got[c].json()["code"] == c and len(got[c].json()["lines"]) == 2 for c in bad),
          {c: (g.status_code, g.text[:120]) for c, g in got.items()})
    check("nobody else can change it", not store.change_coach_note("another-person", lid, "Mine now", "app")
          and client.post(f"/app/api/chat/memory/{lid}", json={"text": "x"}).status_code == 401)
    check("only that a line changed reaches PostHog, not its words",
          any(e["event"] == "coach_memory_changed" and e["properties"].get("action") == "change" and e["properties"].get("source") == "app"
              for e in SENT) and "agreed: 1:20" not in json.dumps(SENT))
    client.delete(f"/app/api/chat/memory/{second}", headers=bart)
    r = client.delete(f"/app/api/chat/memory/{lid}", headers=bart)
    check("Forget on You deletes one line", r.status_code == 200 and r.json()["lines"] == [], r.text)
    check("forgetting it again is a 404", client.delete(f"/app/api/chat/memory/{lid}", headers=bart).status_code == 404)
    client.post("/app/api/chat/send", headers=bart, json={"text": "ok"})  # a line kept, for the deletion check
    coach_memory.apply_change(store.email_fingerprint("bart@example.com"), "Kept until the account goes")
    check("counts and known words only reach PostHog: no line, no race text",
          any(e["event"] == "coach_memory_changed" for e in SENT) and any(e["event"] == "race_target_set" for e in SENT)
          and not any(w in json.dumps(e) for e in SENT for w in ("1:21 to 1:22", "Half pace agreed", "Riverside",
                                                                 "long runs on Sunday", "Kept until", "Left achilles", "Mornings only")))


def SENT_KINDS(event: str) -> list[dict]:  # noqa: N802 - read as a constant-ish helper in checks
    return [e for e in SENT if e["event"] == event]


def native_launch_checks(client, ios: dict) -> None:
    """BAR-75 (Dec 15): the native app's launch funnel events, in known words only."""
    install = "a1b2c3d4-e5f6-4711-8899-aabbccddeeff"
    asks = [
        ("native_first_open", {"platform": "ios"}),
        ("native_signin_started", {}),
        ("native_signin_result", {"result": "cancel"}),
        ("native_onboarding_step", {"step": "paces"}),
        ("native_screen_viewed", {"screen": "session"}),
        ("native_watch_send", {"result": "ok", "where": "today"}),
        ("native_coach_message_sent", {}),
    ]
    for name, props in asks:
        before = len(posted(name))
        r = client.post("/app/api/event", headers={**ios, "X-Daash-Install": install},
                        json={"name": name, "properties": {**props, "text": "my knee hurts", "pace": "5:10", "name": "Jo"}})
        got = posted(name)
        p = got[-1]["properties"] if got else {}
        check(f"{name} is sent once with its known words, source native and the platform",
              r.status_code == 200 and len(got) == before + 1 and all(p.get(k) == v for k, v in props.items())
              and p.get("source") == "native" and p.get("platform") == "ios" and p.get("app_version") == "1.4.0", f"{r.status_code} {p}")
        check(f"{name} drops whatever else came with it", not ({"text", "pace", "name"} & set(p))
              and "knee" not in json.dumps(p) and "5:10" not in json.dumps(p), str(p))  # p, not the event: its timestamp can hold 5:10
    before = len(SENT)
    for body in ({"name": "native_paywall_shown", "properties": {}},
                 {"name": "native_screen_viewed", "properties": {"screen": "settings"}},
                 {"name": "native_screen_viewed", "properties": {"screen": "How did my long run go?"}},
                 {"name": "native_screen_viewed", "properties": {}},
                 {"name": "native_signin_result", "properties": {"result": True}},
                 {"name": "native_watch_send", "properties": {"result": "ok", "where": "coach"}},
                 {"name": "native_onboarding_step", "properties": {"step": "reveal"}},
                 {"name": "native_first_open", "properties": {"platform": "windows"}}):
        r = client.post("/app/api/event", headers=ios, json=body)
        check(f"refused: {body['name']} {body['properties']}", r.status_code == 400, f"{r.status_code} {r.text}")
    check("and nothing refused reached PostHog", len(posted("native_paywall_shown")) == 0 and len(SENT) == before)
    # Before sign-in: only the four pre-sign-in events, at /app/api/sign-in/native-event, under a well-formed install id.
    anon = {"X-Daash-Platform": "android", "X-Daash-Layout": "native"}
    out = "/app/api/sign-in/native-event"
    r = client.post("/app/api/event", headers=anon, json={"name": "native_first_open", "properties": {"platform": "android"}})
    check("the signed-in endpoint still needs a token", r.status_code == 401, str(r.status_code))
    r = client.post(out, headers={**anon, "X-Daash-Install": install}, json={"name": "native_first_open", "properties": {"platform": "android", "email": "jo@example.com"}})
    e = posted("native_first_open")[-1]
    check("signed out, first open goes under the install id, with the platform and nothing else", r.status_code == 200
          and e["distinct_id"] == install and e["properties"].get("platform") == "android" and "example.com" not in json.dumps(e), f"{r.status_code} {e}")
    r = client.post(out, headers={**anon, "X-Daash-Install": install}, json={"name": "native_onboarding_step", "properties": {"step": "welcome"}})
    check("signed out, an onboarding step goes too", r.status_code == 200 and posted("native_onboarding_step")[-1]["distinct_id"] == install)
    r = client.post(out, headers={**anon, "X-Daash-Install": "not an id!"}, json={"name": "native_signin_started", "properties": {}})
    check("signed out with no usable install id is refused", r.status_code == 400, str(r.status_code))
    for body in ({"name": "native_screen_viewed", "properties": {"screen": "today"}},
                 {"name": "native_coach_message_sent", "properties": {}},
                 {"name": "app_opened", "properties": {"source": "native"}},
                 {"name": "native_signin_result", "properties": {"result": "maybe"}}):
        r = client.post(out, headers={**anon, "X-Daash-Install": install}, json=body)
        check(f"signed out, refused: {body['name']} {body['properties']}", r.status_code == 400, str(r.status_code))
    SENT.clear()
    r = client.post("/app/api/event", headers={**ios, "X-Daash-Install": install}, json={"name": "native_signin_result", "properties": {"result": "ok"}})
    links = posted("$identify")
    check("a sign-in that worked joins the install's earlier events to the person",
          r.status_code == 200 and any(x["properties"].get("$anon_distinct_id") == install for x in links)
          and posted("native_signin_result")[-1]["properties"].get("result") == "ok", str(links))


if __name__ == "__main__":
    raise SystemExit(main())
