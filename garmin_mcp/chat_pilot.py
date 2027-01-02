"""The in-app coach (chat): a chat view in the companion app, for every signed-in person.

A deliberate exception to "the app makes no model calls" (APP.md). It began as a
pilot for the people listed in CHAT_PILOT_USER_IDS; since Dec 4 it is on for
everyone signed in (never for a self-hosted "local" runner). CHAT_PILOT_OPEN=0
is the kill switch: it takes the coach back to the allowlist only, without a
code change, and with CHAT_PILOT_USER_IDS also unset it is off for everyone.
Off for someone: no Chat tab, and every chat route answers the same 404 an
unknown app route does.

What keeps an open coach's cost and memory bounded (all from the environment, see env()):
a daily cap on messages per person (CHAT_DAILY_MESSAGE_CAP, counted from the
chat_messages rows, so nothing per person is held in memory), one reply in
flight per person and a ceiling on replies in flight for the whole server
(CHAT_MAX_CONCURRENT_TURNS), and per reply a cap on tool calls, output tokens
and total tokens.

How it fits what's already here:

- Signed in like every other /app/api route (SessionBinding), so every tool
  function runs exactly as it does for the app's screens and for Claude.
- The model reads through the same tool functions the MCP server exposes
  (server.get_plan, get_activities, get_readiness...), with the same
  descriptions and argument schemas, so there is no second Garmin client and
  no second plan model. MCP behaviour for ChatGPT, Claude and the rest is
  untouched: nothing here is registered as a tool.
- Writes never run while the model is answering, but for one (Dec 22): a move or
  swap inside one week that the runner asked for is made at once, with an Undo on
  its card (coach_direct.py has the rules, Turn._make_now runs it). Any other write
  the model asks for is stored as a proposed change (a chat_messages row, status pending) and
  shown as a card; only POST /app/api/chat/action with Confirm runs that exact
  stored call, once, with no model involved. Decline cancels it.
- Memory: the reply streams to the phone as it's written, the conversation
  lives in SQLite, and nothing is kept between requests but those rows. A
  tool's answer is cut down before the model sees it and is never stored.

The provider, model and key come from the environment, so switching between
Claude Haiku, GPT-4o-mini and Gemini Flash needs no code change (see env()).
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import logging
import os
import re
import sys
import time
import traceback
import uuid
from datetime import date, datetime, timedelta
from typing import Any, AsyncIterator, Iterable, Mapping, Sequence

from starlette.requests import Request
from starlette.responses import Response, StreamingResponse

from . import app as app_routes
from . import app_layout, clock
from . import coach_choice, coach_days, coach_direct, coach_followups, coach_injury, coach_memory, coach_offers, coach_pain, coach_repeats, coach_review, coach_scope, coach_several, coach_topics, coach_week, crews
from . import exercise_names, injury_rules, niggles, pro, reply_guard, run_feel
from . import server as server_mod
from . import share as share_mod
from . import store
from .bounded import BoundedDict
from .domain import coach_guard, plan_frame
from .domain import workout as workout_rules
from .formatting import drop_empty, parse_date
from .server import mcp
from .workouts import WorkoutError, build_strength_workout

try:  # mcp >= 2.2 ships httpx2; older installs have httpx (as google_oauth.py does)
    import httpx2 as httpx
except ImportError:  # pragma: no cover
    import httpx  # type: ignore[no-redef]

log = logging.getLogger(__name__)

LONDON = clock.LONDON
PREFIX = app_routes.API_PREFIX + "chat"

# -- configuration ---------------------------------------------------------------
# Read when used, not at import, so a test or a restart with new secrets takes effect.

DEFAULT_MODELS = {"anthropic": "claude-haiku-5-5", "openai": "gpt-4o-mini", "gemini": "gemini-2.5-flash"}
DEFAULT_BASE = {
    "anthropic": "https://api.anthropic.com/v1",
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
}
KEY_FALLBACK = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}
# USD per million tokens (input, output): list prices when this was written, for the
# estimate only. CHAT_PRICE_INPUT_PER_M / CHAT_PRICE_OUTPUT_PER_M override them.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1-mini": (0.40, 1.60),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
}


def length_bucket(chars: int) -> str:
    """How long a message was, as a bucket: the length of what someone wrote is all that is sent."""
    for limit, name in ((20, "xs"), (60, "s"), (160, "m"), (400, "l")):
        if chars <= limit:
            return name
    return "xl"


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def _float(name: str, default: float | None) -> float | None:
    try:
        raw = os.environ.get(name, "").strip()
        return float(raw) if raw else default
    except ValueError:
        return default


def env() -> dict[str, Any]:
    """The pilot's settings, with their defaults."""
    provider = os.environ.get("CHAT_PROVIDER", "").strip().lower() or "anthropic"
    if provider not in DEFAULT_MODELS:
        provider = "anthropic"
    model = os.environ.get("CHAT_MODEL", "").strip() or DEFAULT_MODELS[provider]
    price_in, price_out = PRICES.get(model, (None, None))
    return {
        "provider": provider,
        "model": model,
        "api_key": (os.environ.get("CHAT_API_KEY", "").strip() or os.environ.get(KEY_FALLBACK[provider], "").strip()),
        "base_url": (os.environ.get("CHAT_BASE_URL", "").strip() or DEFAULT_BASE[provider]).rstrip("/"),
        # Claude only: how hard it thinks. "low" keeps a chat reply cheap and quick; "" sends none.
        "effort": os.environ.get("CHAT_EFFORT", "low").strip(),
        # Messages a person can send in a day. 500 suited one pilot; open to everyone it is 30 (Dec 4).
        "daily_cap": _int("CHAT_DAILY_MESSAGE_CAP", 30),
        # Replies being written at once, across everyone: past it a send is turned away, not queued.
        "max_turns": max(1, _int("CHAT_MAX_CONCURRENT_TURNS", 24)),
        # How far back the model reads the conversation: one running chat, so it should know what was said in it
        # (Dec 26; 20 messages and 7 days before that). Not further: last season's chat about last season's plan
        # misleads more than it helps (Dec 8), and what lasts is in Coach memory. Every message has its day on it.
        "context_messages": _int("CHAT_CONTEXT_MESSAGES", 60),
        "context_days": _int("CHAT_CONTEXT_DAYS", 30),
        "max_tool_calls": _int("CHAT_MAX_TOOL_CALLS", 8),
        # Per model call, the model's thinking included (Dec 8): at 1,024 a third of replies ran out, often
        # before a word of the answer, and showed only "(cut off)".
        "max_output_tokens": _int("CHAT_MAX_OUTPUT_TOKENS", 4096),
        "max_request_tokens": _int("CHAT_MAX_REQUEST_TOKENS", 60000),
        "provider_timeout": _int("CHAT_PROVIDER_TIMEOUT_S", 30),
        "turn_timeout": _int("CHAT_TURN_TIMEOUT_S", 90),
        "tool_timeout": _int("CHAT_TOOL_TIMEOUT_S", 25),
        "write_timeout": _int("CHAT_WRITE_TIMEOUT_S", 120),
        # A quick reschedule goes straight through with an Undo (coach_direct.py); 0 puts every change back on a card.
        "direct_moves": os.environ.get("CHAT_DIRECT_MOVES", "1").strip().lower() not in OFF_WORDS,
        "tool_result_chars": _int("CHAT_TOOL_RESULT_CHARS", 6000),
        # The plan's own (Dec 29): a 12-week block and the next one, a line a session.
        "plan_result_chars": _int("CHAT_PLAN_RESULT_CHARS", 9000),
        "price_in": _float("CHAT_PRICE_INPUT_PER_M", price_in),
        "price_out": _float("CHAT_PRICE_OUTPUT_PER_M", price_out),
    }


# What a thumbs-down can say was wrong, at most, and the reasons it can name.
REASON_MAX = 1000
REASONS = ("wrong", "too_generic", "too_long", "didnt_answer")
# How long a proposed change can wait for Confirm: after a day the plan may have moved on.
ACTION_TTL = 24 * 3600
# The empty conversation's chips (Dec 8): what Coach is for, a one-off and changes to the plan there.
# Dec 22: how the last run went and whether they're on track come first, as what people ask most.
STARTERS = (
    coach_review.LAST_RUN_STARTER,
    "Am I on track for my race?",
    "Put a 30 min easy run on my watch",
    "I'm short on time tomorrow, adjust",
    "Move my long run to Saturday",
    "Am I recovered enough for a hard session today?",
    "What's on my plan this weekend?",
)


# -- the flag --------------------------------------------------------------------

OFF_WORDS = ("0", "false", "no", "off")


def _allowlist() -> set[str]:
    return {i.strip() for i in os.environ.get("CHAT_PILOT_USER_IDS", "").split(",") if i.strip()}


def open_to_all() -> bool:
    """Whether the coach is on for every signed-in person (the default). CHAT_PILOT_OPEN=0 (or
    false, no, off) is the kill switch: back to the people in CHAT_PILOT_USER_IDS only."""
    return os.environ.get("CHAT_PILOT_OPEN", "").strip().lower() not in OFF_WORDS


def enabled_for(user_token: str | None) -> bool:
    """Whether this person has the coach: anyone signed in to the hosted server, unless the kill
    switch is on (CHAT_PILOT_OPEN=0); then only someone whose PostHog id or email fingerprint is in
    CHAT_PILOT_USER_IDS. Never a self-hosted "local" runner, never someone with no account."""
    from . import analytics

    if not user_token or user_token == "local":
        return False
    open_ = open_to_all()
    allowed = set() if open_ else _allowlist()
    if not open_ and not allowed:
        return False
    user = store.get_user(user_token)
    if user is None:
        return False
    if open_:
        return True
    ids = {analytics.distinct_id(user.email_hash or user_token)}
    if user.email_hash:
        ids.add(user.email_hash)
    return bool(ids & allowed)


def _person(user_token: str) -> str:
    user = store.get_user(user_token)
    return (user.email_hash if user and user.email_hash else None) or user_token


def _who() -> str | None:
    from . import official

    return official.current()


NOT_FOUND = {"error": "Not found"}


def _not_found() -> Response:
    # The same answer as an unknown /app/api/ path (app.app_file), so nothing says the feature exists.
    return app_routes._json(dict(NOT_FOUND), 404)


def _track(event: str, properties: Mapping[str, Any] | None = None) -> None:
    app_routes._track(event, {k: v for k, v in (properties or {}).items() if v is not None})


def _strength_logged(name: str, result: Any) -> dict[str, Any]:
    """Dec 2026: hosted.strength_logged, the one rule for what a strength
    session's read tells analytics (booleans and counts, never names or figures)."""
    from . import hosted

    return hosted.strength_logged(name, result)


# -- tools -----------------------------------------------------------------------
# Reads run as the model asks. Writes are proposed and wait for Confirm.

READS = ("get_plan", "get_session", "get_activities", "get_activity_details", "get_readiness", "get_sleep_data",
         "get_daily_summary", "get_workout", "list_workouts", "find_exercises", "get_fitness",
         # Nov 28: how fitness and recovery have moved, weekly volume, heart rate through a day, shoes.
         "get_fitness_trends", "get_recovery_trends", "get_progress", "get_heart_rate", "get_shoes",
         # Nov 29: the crew's week.
         "get_crew")
CHANGE_DAY = "change_run_day"
WRITES = ("create_workout", "create_strength_workout", "update_workout", "schedule_workout", "unschedule_workout",
          "delete_workout", "create_plan", "remove_plan", "move_session", "count_run",
          # Dec 22: a list of changes on one card (coach_several.py).
          coach_several.TOOL,
          # Dec 23: one day's run made shorter, easier or different, on one card.
          CHANGE_DAY,
          # Dec 23: the weekdays the hard sessions fall on, for the weeks ahead (coach_days.py).
          coach_days.TOOL,
          # Nov 29: starting, joining, changing and leaving a crew, through the same Confirm card.
          "join_crew", "update_crew", "leave_crew",
          # Dec 5: what the coach knows, and the runner's race targets (coach_memory.py), the same way.
          "update_coach_notes", "set_race_target")
# The two writes that already ask first in MCP: a call without confirm only reads back what would go.
PREVIEWED = ("delete_workout", "remove_plan")
# Writes whose confirm is the person's yes in MCP but reads nothing back (leave_crew answers an
# error without it): here the card's Confirm is that yes, so the model never passes it and the
# stored call carries it (crew_confirm).
CARD_CONFIRMS = ("update_crew", "leave_crew")
CREW_TOOLS = ("get_crew", "join_crew", "update_crew", "leave_crew")
CREW_WRITES = ("join_crew", "update_crew", "leave_crew")
# Coach doesn't build plans (Dec 8, coach_scope.py): a whole plan, a race build or a block is the app's
# plan builder's, or Claude's or ChatGPT's. Never offered to the model; a card stored before this still runs.
OUT_OF_SCOPE = ("create_plan",)
# A one-off: a single workout in a message, so a "plan" can't be made one session at a time.
ONE_OFFS = ("create_workout", "create_strength_workout")
# A short message this soon after a reply is counted as answering it (coach_topics.label).
ANSWER_WITHIN = 6 * 3600
ONE_OFF_LIMIT = ("One workout per message: that one is proposed. Coach makes single sessions and changes to the plan "
                 "that's there; a block of sessions is built in Plan. Say so, and offer the next one after this is confirmed.")
# Writes kept by Daash, not Garmin: confirmed here or from the app's own Save (api_memory_save).
NOTE_WRITES = ("update_coach_notes", "set_race_target")
# Their words for the coach, in place of the connector's (which ask the assistant to check with the user first).
NOTE_DESCRIPTIONS = {
    "update_coach_notes": ("Propose saving, changing or forgetting one line of what you know about the runner (the "
                           "list in your context). Offer it when they tell you something lasting: a pace they trust, "
                           "a niggle, days they can't run, travel. Not a race goal (set_race_target) or anything the "
                           "plan already says. To keep an old line as it is, send its number with the same words. One fact a line, in their words, at most 140 "
                           "characters; at most 12 lines."),
    "set_race_target": ("Propose the runner's own target time for a race in the plan: a time or a range (\"1:21 to "
                        "1:22\", \"sub 3:00\"); \"none\" clears it. Use what the runner says they can run, never "
                        "Garmin's estimate on its own."),
}
WRITE_NOTE = (" In this app nothing changes when you call this: the user sees a card with what it will do and "
              "taps Confirm, so describe it as proposed, not done.")
# The two tools a quick reschedule goes through (Dec 22, coach_direct.py), for an app that can show its Undo.
DIRECT_TOOL_NOTE = (" In this app a move or swap that stays inside one week is made straight away when the runner asked for "
                    "it: set asked to true. The answer's status says which happened: done (made, with an Undo on its card) "
                    "or proposed (a card waiting for their Confirm).")
ASKED_PARAM = {"type": "boolean",
               "description": "true only when the runner told you to make exactly this change, or said yes to it, and named or "
                              "agreed the day. Leave it out when the change or the day is your own idea."}
DIRECT_NOTE = (
    "\n\nQuick reschedules in this app (this comes before what is said above about changes): when the runner tells you to move "
    "a session to another day of the same week, or to swap sessions within it, call move_session or change_several with asked "
    "true. Don't ask them to confirm first. Daash makes it at once when it is safe, and puts an Undo on its card. Go by the "
    "tool's answer: status done means it is made, so say so in one short line, and that they can undo it on the card; status "
    "proposed means it is on a card instead, so say in one short sentence what you proposed. When they are only wondering, "
    "or the day is your own idea, suggest it in words and ask. Every other change is still proposed on a card.")
# Under _busy_day_problem: the swap it asks for also moves a session, which the runner may not have meant.
BUSY_ASKED = " Set asked on that call only if they told you to swap the two; otherwise leave it out and it goes on a card."
# A run made here is shown step by step, exactly as the watch gets it, and the app sends it:
# so its steps are structured and whole before the card is made (domain/workout.py).
WORKOUT_NOTE = (" For a run, every warm-up, cool-down and run step carries \"pace\" (min:sec per km) or \"hr\", or says "
                "\"open\": true when it is run by feel; recoveries need none. A step's \"note\" (\"Walk\", \"Strides\", "
                "\"Uphill\") shows on the watch."
                " A gym, Pilates, yoga, mobility, cardio or HIIT session is not a run: set sport to strength, pilates, "
                "yoga, mobility, cardio or hiit and give each step duration_seconds.")
OPEN_HINT = ('Give each run step "pace" (min:sec per km) or "hr", or "open": true when it is run by feel. '
             "Then call create_workout again with the whole workout.")
CONFIRM_NOTE = " Leave out confirm: the card's Confirm is the user's yes."
EXTRA_TOOLS = {
    "move_session": {
        "description": "Move a planned session to another day (unschedule then schedule, as the plan's "
                       "how_to_adapt says). Use this to move a session rather than two calls.",
        "parameters": {"type": "object", "properties": {
            "date": {"type": "string", "description": "The session's current date, YYYY-MM-DD."},
            "to": {"type": "string", "description": "The new date, YYYY-MM-DD, today or later."},
            "schedule_id": {"type": "integer", "description": "The session's schedule_id, when the day has two."},
        }, "required": ["date", "to"]},
    },
    "count_run": {
        "description": "Change which planned session a recorded run counts as: action 'session' (with that "
                       "session's schedule_id), 'extra' (an extra run), or 'undo' (back to how Daash matched it).",
        "parameters": {"type": "object", "properties": {
            "activity_id": {"type": "integer"},
            "action": {"type": "string", "enum": ["session", "extra", "undo"]},
            "schedule_id": {"type": "integer"},
        }, "required": ["activity_id", "action"]},
    },
    coach_several.TOOL: coach_several.SPEC,
    coach_days.TOOL: coach_days.SPEC,
    CHANGE_DAY: {
        "description": "Make ONE planned run shorter, longer, easier or different, on its own day only. Give the whole new run: "
                       "Daash puts it on that day and takes the old one off, on one card. The other days that use the same "
                       "workout stay as they are. Use this, not create_workout, update_workout or unschedule_workout, "
                       "whenever the runner wants a planned run changed.",
        "parameters": {"type": "object", "properties": {
            "date": {"type": "string", "description": "The run's day, YYYY-MM-DD."},
            "schedule_id": {"type": "integer", "description": "The session's schedule_id, when the day has two."},
            "name": {"type": "string", "description": "The new run's name, such as \"Easy run 6 km\"."},
            "steps": {"type": "array", "items": {"type": "object"},
                      "description": "The new run's steps, exactly as create_workout takes them. An easy run is one step: "
                                     "{\"type\": \"interval\", \"distance_meters\": 6000, \"pace\": [\"5:15\", \"5:40\"]}."},
        }, "required": ["date", "name", "steps"]},
    },
}
TOOL_LABELS = {
    "get_plan": "Reading your plan", "get_session": "Reading the session", "get_activities": "Looking at your runs",
    "get_activity_details": "Looking at the run", "get_readiness": "Checking readiness",
    "get_sleep_data": "Checking sleep", "get_daily_summary": "Checking your days", "get_workout": "Reading the workout",
    "list_workouts": "Reading your workouts", "find_exercises": "Finding exercises", "get_fitness": "Checking fitness",
    "get_fitness_trends": "Looking at fitness over time", "get_recovery_trends": "Looking at recovery over time",
    "get_progress": "Looking at your weeks", "get_heart_rate": "Checking heart rate", "get_shoes": "Checking your shoes",
    "get_crew": "Looking at your crew",
}


def _match_on(user_token: str | None) -> bool:
    try:
        from . import matching

        return bool(matching.enabled(user_token))
    except Exception:  # noqa: BLE001 - no matching, no count_run
        return False


def _crews_on() -> bool:
    """Whether crews exist where this is answered (the hosted server): no crew tools without them."""
    try:
        return crews.available()
    except Exception:  # noqa: BLE001 - no crews, no crew tools
        return False


def _offered(name: str, user_token: str | None) -> bool:
    if name in OUT_OF_SCOPE:
        return False
    if name == "count_run":
        return _match_on(user_token)
    if name in CREW_TOOLS:
        return _crews_on()
    return True


def _clean_schema(schema: Any) -> Any:
    """A tool's argument schema without the titles the SDK adds, which some providers refuse."""
    if isinstance(schema, dict):
        return {k: _clean_schema(v) for k, v in schema.items() if k != "title"}
    if isinstance(schema, list):
        return [_clean_schema(v) for v in schema]
    return schema


def tool_specs(user_token: str | None, direct: bool = False) -> list[dict[str, Any]]:
    """The tools offered to the model: the MCP tools' own descriptions and schemas, built per request.
    direct: a quick reschedule can go straight through (coach_direct.py), so its tools say so."""
    names = set(READS) | set(WRITES)
    out = []
    for tool in mcp._tool_manager.list_tools():
        if tool.name not in names or not _offered(tool.name, user_token):
            continue
        params = _clean_schema(dict(tool.parameters or {"type": "object", "properties": {}}))
        if tool.name in PREVIEWED or tool.name in CARD_CONFIRMS:
            # Confirm is the card's job here: the model never passes it.
            params["properties"] = {k: v for k, v in (params.get("properties") or {}).items() if k != "confirm"}
            params["required"] = [r for r in params.get("required") or [] if r != "confirm"]
        if tool.name == "update_coach_notes":
            # The connector's: here Daash asks about a niggle and saves it itself (coach_choice.py).
            params["properties"] = {k: v for k, v in (params.get("properties") or {}).items() if k != "niggle"}
        description = NOTE_DESCRIPTIONS.get(tool.name) or (tool.description or "").strip()
        if tool.name == "update_workout":
            # The Coach changes one day with change_day, on a card; here it names the workout, as the card does.
            params["properties"] = {k: v for k, v in (params.get("properties") or {}).items() if k != "date"}
            params["required"] = ["workout_id"]
            description = re.sub(r"\n\s*date: Instead of workout_id.*?Only that day changes\.", "", description, flags=re.S)
        description += WORKOUT_NOTE if tool.name == "create_workout" else ""
        description += WRITE_NOTE if tool.name in WRITES else ""
        description += CONFIRM_NOTE if tool.name in CARD_CONFIRMS else ""
        out.append({"name": tool.name, "description": description, "parameters": params})
    for name, spec in EXTRA_TOOLS.items():
        if not _offered(name, user_token):
            continue
        params, note = spec["parameters"], WRITE_NOTE
        if direct and name in coach_direct.TOOLS:
            params, note = {**params, "properties": {**params["properties"], coach_direct.ASKED: ASKED_PARAM}}, DIRECT_TOOL_NOTE
        out.append({"name": name, "description": spec["description"] + note, "parameters": params})
    return out


def _fn(name: str) -> Any:
    return getattr(server_mod, name, None)


def _check_args(name: str, args: Mapping[str, Any]) -> str | None:
    """Why these arguments can't be used for this tool, or None."""
    if name in EXTRA_TOOLS:
        need = EXTRA_TOOLS[name]["parameters"]["required"]
        missing = [k for k in need if args.get(k) in (None, "")]
        return f"{name} needs {', '.join(missing)}." if missing else None
    fn = _fn(name)
    if fn is None:
        return f"No tool called {name}."
    if name == "update_workout" and (args.get("date") or not args.get("workout_id")):
        return f"update_workout needs workout_id here, and no date. To change one day's run, use {CHANGE_DAY}."
    try:
        inspect.signature(fn).bind(**args)
    except TypeError as exc:
        return f"Those arguments don't fit {name}: {exc}."
    if name in WRITES and name in CREW_TOOLS:
        try:
            return _crew_problem(name, args, crews.mine())
        except crews.CrewError as exc:
            return str(exc)
    return None


# Writes that move a planned session or take it off its day (Dec 16): never for one that's already run.
MOVES = ("move_session", "unschedule_workout")


def _done_problem(name: str, args: Mapping[str, Any], plan: Any) -> str | None:
    """Why a session can't be moved or taken off: it's already done. None when it can (or isn't known)."""
    if name not in MOVES or not isinstance(plan, Mapping):
        return None
    s = _plan_session(plan, args.get("date"), args.get("schedule_id") or None)
    if not s or not str(s.get("status") or "").startswith("done"):
        return None
    return (f"{app_routes._display(s.get('name'))} on {str(s.get('date'))[:10]} is already done: it was run, so it "
            "isn't moved or taken off. Say so in a line and talk about the sessions still to come.")


CREW_OWNER_ONLY = ("crew_name", "club_run_day", "club_run_time", "club_run_km", "club_run_place", "remove_member",
                   "group_link")
CREW_CHANGES = ("your_name", "usual_times", "goes_to_club_run") + CREW_OWNER_ONLY


def _crew_problem(name: str, args: Mapping[str, Any], mine: Mapping[str, Any] | None) -> str | None:
    """Why a crew change can't be proposed as asked, said to the model before any card (Nov 29),
    so a card only ever says what Confirm will do. crews.py's own checks still run on Confirm."""
    # The same cleaning the change does, so a bad time or club run is said now rather than on Confirm.
    crews._clean_times(args.get("usual_times"))
    if not (name == "update_crew" and str(args.get("club_run_day") or "").strip().lower() == "none"):
        crews._clean_club(args.get("club_run_day"), args.get("club_run_time"), args.get("club_run_km"),
                          args.get("club_run_place"))
    too_long = _crew_name_problem(args)
    if name == "join_crew":
        if mine:
            return (f"The user is already in {mine['name']}, and a person is in one crew at a time: update_crew "
                    "changes their details there, and leave_crew comes first to join or start another.")
        code = str(args.get("code") or "").strip()
        if not code and not (args.get("start_new_crew") or args.get("crew_name")):
            return "join_crew needs the invite code a friend sent, or start_new_crew true to start a crew."
        if not str(args.get("your_name") or "").strip():
            return "join_crew needs the name the crew will call the user (your_name). Ask them."
        if too_long:
            return too_long
        if code:
            # The crew the code names, looked up now, so a card never offers a join that can't happen.
            crew = crews.find(code, args.get("your_name"))
            if crew is None:
                return f"No crew has the code {crews._clean_code(code)}. Ask the user to check it with whoever sent it."
            if crew["full"]:
                return f"{crew['name']} is full: a crew has up to {crews.MAX_MEMBERS} people."
            if crew["name_taken"]:
                return (f"Someone in {crew['name']} is already called "
                        f"{_crew_text(args['your_name'], crews.MEMBER_NAME_MAX)}. "
                        "Ask the user for another name, such as with an initial.")
        return None
    if too_long:
        return too_long
    if not mine:
        return "The user isn't in a crew. join_crew joins one with a friend's code, or starts one."
    if name == "leave_crew":
        return None
    changes = [k for k in CREW_CHANGES if args.get(k) is not None]
    if not changes:
        return "update_crew needs something to change: pass only what changes."
    if args.get("group_link") is not None:
        if str(args["group_link"]).strip().lower() not in ("on", "new", "off"):
            return 'group_link is "on", "new" or "off".'
        if len(changes) > 1:
            # update_crew changes only the page when it's given: the card would say more than happens.
            return "Change the crew's page (group_link) in a call of its own, then the other details in another."
    if not mine.get("you_started_it") and set(CREW_OWNER_ONLY) & set(changes):
        return ("Only whoever started the crew can rename it, set its club run, remove someone or change its page. "
                "The user can change their own name, usual times and whether they go to the club run.")
    return None


def _crew_text(value: Any, limit: int) -> str:
    """A name as the crew will keep it (crews._clean_name): spaces collapsed, cut to its limit."""
    try:
        return crews._clean_name(value, "", limit)
    except crews.CrewError:
        return ""


def _crew_name_problem(args: Mapping[str, Any]) -> str | None:
    """A name longer than the crew keeps: asked for again rather than cut short after Confirm."""
    for key, limit, what in (("crew_name", crews.CREW_NAME_MAX, "A crew's name"),
                             ("your_name", crews.MEMBER_NAME_MAX, "The name the crew calls the user")):
        value = args.get(key)
        if value is not None and len(re.sub(r"\s+", " ", str(value)).strip()) > limit:
            return f"{what} is up to {limit} characters. Ask the user for a shorter one."
    return None


def crew_confirm(name: str, args: Mapping[str, Any]) -> dict[str, Any]:
    """The stored call for a crew change: the model's arguments as the change will read them, with
    the confirm the card stands for."""
    out = {k: v for k, v in args.items() if k != "confirm"}
    if name == "join_crew" and "code" in out and not str(out.get("code") or "").strip():
        # A blank code is no code: server.join_crew would try it as one ("DC-") while the card says start.
        out.pop("code")
    if name == "leave_crew" or (name == "update_crew"
                                and str(out.get("group_link") or "").strip().lower() in ("on", "new")):
        out["confirm"] = True
    return out


# The crew a stored change was proposed for travels with it and is checked again on Confirm:
# a card can wait up to a day, and the person may have left, joined or changed crews meanwhile.
CREW_PIN = "_crew"


def crew_pin(name: str, args: Mapping[str, Any], mine: Mapping[str, Any] | None) -> dict[str, Any]:
    """The stored call with the crew it was proposed for, and what its card said about that crew."""
    pin: dict[str, Any] = {"in": mine.get("crew_id") if mine else None, "name": mine.get("name") if mine else None}
    if name == "leave_crew" and mine:
        pin["alone"] = mine.get("members", 0) <= 1
        pin["owner"] = bool(mine.get("you_started_it"))
    if name == "join_crew" and str(args.get("code") or "").strip():
        crew = crews.find(args["code"])
        pin["to"] = crew["crew_id"] if crew else None
    return {**args, CREW_PIN: pin}


def crew_still(name: str, pin: Any, args: Mapping[str, Any], now: Mapping[str, Any] | None) -> str | None:
    """Why a crew card can't run as it said, now that Confirm is tapped, or None."""
    if not isinstance(pin, Mapping):
        return "That card is out of date. Ask again."
    was, now_in = pin.get("in"), (now or {}).get("crew_id")
    if was != now_in:
        if was is None:
            return f"That card was for joining a crew, and you're now in “{now['name']}”. Ask again."
        if now is None:
            return f"That card was for “{pin.get('name')}”, and you're not in a crew now. Ask again."
        return f"That card was for “{pin.get('name')}”; you're now in “{now['name']}”. Ask again."
    if name == "leave_crew" and (pin.get("alone") != ((now or {}).get("members", 0) <= 1)
                                 or pin.get("owner") != bool((now or {}).get("you_started_it"))):
        return f"Who's in “{now['name']}” has changed since that card, so leaving does something else now. Ask again."
    if name == "join_crew" and "to" in pin:
        crew = crews.find(args.get("code"))
        if crew is None or crew["crew_id"] != pin["to"]:
            return "The crew with that code has changed since the card. Ask again."
    return None


# Keys only the cards and the app draw from: never worth a model's tokens.
UI_KEYS = {"shape", "segments", "credit", "app_url", "app_card", "card", "chart", "structuredContent", "view",
           "ask", "units_note", "_meta", "share_url",
           # Nov 28: the app link (it signs the person in) and the card's seen-beacon are never the model's.
           "app", "_card"}
# get_plan's answer as the model sees it (Nov 28): what the plan is for first, the weeks last, so a
# long answer cut short loses far-off sessions rather than the goal, the races and their targets.
PLAN_FIRST = ("current_plan", "races", "this_week", "phases", "starts", "ends", "sessions_total", "completed",
              "missed", "remaining", "next_session", "checks", "situation", "how_to_adapt", "source", "note")
PLAN_DROP = ("for_the_assistant", "about_checks", "review", "as_of")


# get_crew's answer as the model sees it (Nov 29): kept by name rather than stripped, so nothing new
# in the card (a by-hand runner's sign-in id, the card's own note, a link) reaches the model unseen.
# The invite code and the crew's page are kept: they're how the person invites friends.
CREW_NOTE = ("The user's crew this week: friends who see each other's easy and long runs (day, distance, "
             "time of day); hard sessions show only as \"hard\", never pace or anything else. Answer in words: who "
             "runs which day and the runs that line up (together: easy or long runs on the same day at a time they "
             "share). A member's runs are as of their updated_on. Don't suggest moving anyone's run to make a match "
             "unless asked; the club run is a fixture, not a match. crew.code is how a friend on Daash joins, and "
             "crew.page_url (when there) the page friends without Garmin join from: give them when asked how to "
             "invite someone. group_message is the week ready to paste into the group chat. Never share a "
             "member's details outside the crew.")
CREW_KEEP = ("name", "members", "you_started_it", "code", "page_url")
CREW_CELL = ("kind", "km", "when", "done")


def _crew_view(result: Mapping[str, Any]) -> dict[str, Any]:
    crew = result.get("crew") if isinstance(result.get("crew"), Mapping) else {}
    week = result.get("week") if isinstance(result.get("week"), Mapping) else {}
    try:
        monday = date.fromisoformat(str(week.get("starts"))[:10])
    except ValueError:
        monday = None
    members = []
    for m in result.get("members") or []:
        if not isinstance(m, Mapping):
            continue
        runs = {}
        for i, cell in enumerate(m.get("days") or []):
            kept = [{k: r[k] for k in CREW_CELL if k in r} for r in cell or [] if isinstance(r, Mapping)]
            if kept:
                runs[(monday + timedelta(days=i)).isoformat() if monday else str(i)] = kept
        members.append({"name": m.get("name"), "you": m.get("you") or None, "by_hand": m.get("by_hand") or None,
                        "usual_times": m.get("times"), "goes_to_club_run": m.get("club"),
                        "updated_on": m.get("updated_on"), "runs": runs})
    club = result.get("club_run") if isinstance(result.get("club_run"), Mapping) else None
    return {
        "note": CREW_NOTE,
        "crew": {k: crew[k] for k in CREW_KEEP if k in crew},
        "week": {k: week[k] for k in ("starts", "ends") if k in week}, "today": result.get("today"),
        "club_run": {k: club[k] for k in ("day_name", "time", "km", "place") if k in club} if club else None,
        "together": [{k: t[k] for k in ("date", "kind", "who", "you_in", "km_lo", "km_hi", "when") if k in t}
                     for t in result.get("together") or [] if isinstance(t, Mapping)],
        "members": members,
        # Last, so an answer cut short loses the ready-made message before anyone's week.
        "group_message": result.get("group_message"),
    }


def _strip(value: Any, depth: int = 0) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v, depth + 1) for k, v in value.items() if k not in UI_KEYS and v not in (None, "", [], {})}
    if isinstance(value, list):
        return [_strip(v, depth + 1) for v in value]
    return value


# A runner asking to post or share a run: only then does Coach see the share image and caption (Dec 22). With them in
# every answer, plain questions about a run ended with an offer and a link hundreds of characters long.
SHARING = re.compile(r"\b(?:shar(?:e|ing)|post(?:ing)?|caption|strava|instagram|image|picture|photo)\b|공유|스트라바|사진", re.I)
SHARE_KEYS = ("share_image", "strava_caption")


def _no_average(s: Any) -> Any:
    """A planned session without its run's whole-run time, pace and heart rate when it has reps or a work block: that average
    has the warm-up in it, and was given as the session's pace. get_activity_details has the work itself."""
    if isinstance(s, Mapping) and s.get("type") in coach_review.WORK_TYPES:
        return {k: v for k, v in s.items() if k not in ("actual", "actual_pace", "actual_bpm")}
    return s


def _due_today(result: Mapping[str, Any], today: date) -> dict[str, Any]:
    """get_progress for the model: a session planned today that isn't done is still to come, not missed (Dec 22)."""
    day = today.isoformat()
    due = [s for s in result.get("missed") or [] if isinstance(s, Mapping) and str(s.get("date"))[:10] == day]
    if not due:
        return dict(result)
    names = [s.get("name") for s in due]
    weeks = []
    for w in result.get("weeks") or []:
        if isinstance(w, Mapping) and w.get("current"):
            left = list(w.get("missed") or [])
            for n in names:
                if n in left:
                    left.remove(n)
            w = {**w, "missed": left}
        weeks.append(w)
    return {**result, "weeks": weeks, "missed": [s for s in result["missed"] if s not in due],
            "still_to_do_today": names}


def _session_line(s: Mapping[str, Any], near: bool) -> str:
    """One planned session in a few words. Near: how it went, or the ids a change to it needs."""
    day = _short_date(s.get("date")).rsplit(" ", 1)[0]
    km = f", {s['planned_km']:g} km" if s.get("planned_km") else ""
    out = f"{day}: {app_routes._display(s.get('name'))}{km} ({s.get('type') or s.get('kind') or 'run'}"
    if not near:
        return out + ")"
    out += f", {s.get('status') or 'planned'}"
    ran = [f"{s['actual_km']:g} km" if s.get("actual_km") else "", f"at {s['actual_pace']}" if s.get("actual_pace") else ""]
    if any(ran):
        out += ", ran " + " ".join(x for x in ran if x)
    return out + "".join(f", {k}={s[k]}" for k in ("schedule_id", "workout_id", "activity_id") if s.get(k)) + ")"


def _fit_weeks(plan: dict[str, Any], weeks: Sequence[Any], today: date, limit: int) -> dict[str, Any]:
    """The plan with its weeks as lines, from last week to its last one, as many as fit (Dec 29).

    They were whole objects for five weeks, and the size limit cut those off after two: Coach could name no session
    later than it already saw, and said it couldn't see the taper or the next long runs. Whole weeks are left out
    from the far end now, and the answer says from when and what to read instead."""
    monday = today - timedelta(days=today.weekday())
    near = (monday + timedelta(days=14)).isoformat()
    lines = []
    for w in weeks:
        starts = str(w.get("starts") or "")
        if starts < (monday - timedelta(days=7)).isoformat():
            continue
        head = {"week": w.get("week"), "starts": starts}
        if w.get("planned_km"):
            head["planned"] = f"{w['planned_km']:g} km" + (" at least" if w.get("distance_incomplete") else "")
        lines.append({**head, "sessions": [_session_line(_no_average(s), starts <= near) for s in w.get("sessions") or []]})
    # Room for the note itself, and for miles, which can run a character longer.
    room = limit - len(json.dumps(_strip(plan), separators=(",", ":"), default=str)) - 300
    kept = []
    for line in lines:
        room -= len(json.dumps(line, separators=(",", ":"), default=str)) + 1
        if room < 0:
            break
        kept.append(line)
    if len(kept) == len(lines):
        note = "last week to the last one planned. A day not listed has nothing planned."
    else:
        note = f"last week up to the week before {lines[len(kept)]['starts']}. Later weeks are planned too, but not listed."
    # Without this, a session with no ids read as "not on your calendar yet", and its paces as unknown.
    note += " Every session here is on the calendar and can be changed. get_session with a date has any day's paces, steps and ids."
    return {**plan, "weeks_shown": note, "weeks": kept}


def _compact(name: str, result: Any, limit: int, today: date, sharing: bool = False) -> str:
    """A tool's answer as the model sees it: no card-only fields, a plan from last week on
    in short lines, and never longer than `limit` characters. Never stored."""
    if name == "get_activity_details" and isinstance(result, Mapping) and not sharing:
        result = {k: v for k, v in result.items() if k not in SHARE_KEYS}
    if name == "get_progress" and isinstance(result, Mapping) and not result.get("error"):
        result = _due_today(result, today)
    if name == "get_plan" and isinstance(result, dict) and isinstance(result.get("weeks"), list):
        plan = {k: result[k] for k in PLAN_FIRST if k in result}
        # The card's "completion_percent" is done out of the sessions due so far, not of the whole plan.
        if result.get("completion_percent") is not None:
            plan["done_percent_of_sessions_due_so_far"] = result["completion_percent"]
        plan.update({k: v for k, v in result.items() if k not in plan and k not in PLAN_DROP
                     and k not in ("weeks", "completion_percent")})
        result = _fit_weeks(plan, result["weeks"], today, limit)
    if name == "get_crew" and isinstance(result, Mapping) and not result.get("error"):
        result = _crew_view(result)
    text = json.dumps(_strip(result), separators=(",", ":"), default=str)
    if app_routes._APP_MILES.get():
        text = share_mod.miles_text(text)  # what the model reads is what the runner reads: miles, per mile
    if len(text) > limit:
        text = text[:limit] + '..."(cut short: ask for a narrower range if more is needed)"'
    return text


# -- plain-English summaries of proposed changes ---------------------------------------
# Worked out by rule from the stored call, not by the model, so the card says what will run.

def _today() -> date:
    """The runner's today: the phone's date when it sent one, else their own clock (clock.py)."""
    return clock.phone_today()


def _day_text(value: Any) -> str:
    raw = str(value or "").strip()
    today = _today()
    word = raw.lower()
    if word in ("today", "tomorrow", "yesterday"):
        d = today + timedelta(days={"today": 0, "tomorrow": 1, "yesterday": -1}[word])
    elif re.fullmatch(r"[+-]?\d{1,3}", raw):
        d = today + timedelta(days=int(raw))
    else:
        try:
            d = date.fromisoformat(raw[:10])
        except ValueError:
            return raw or "an unknown day"
    return f"{app_routes.DAY_NAMES[d.weekday()]} {d.day} {app_routes.MONTHS[d.month - 1]}"


def _mins(seconds: float) -> str:
    m = round(seconds / 60)
    return f"{m} min" if m < 90 else f"{m // 60} h {m % 60:02d} min"


def _step_text(step: Mapping[str, Any], *, swim: bool = False) -> str:
    kind = str(step.get("type") or "step").lower()
    if kind == "repeat":
        inner = ", ".join(_step_text(s, swim=swim) for s in step.get("steps") or [])
        return f"{step.get('times', '?')} × ({inner})"
    if step.get("duration_seconds"):
        size = _mins(float(step["duration_seconds"]))
    elif step.get("distance_meters"):
        from .formatting import step_distance
        size = step_distance(float(step["distance_meters"]), metres_fmt="g", swim=swim)
    else:
        size = "to the lap button"
    target = step.get("pace") or step.get("hr")
    if isinstance(target, Mapping) and set(target) == {"max"}:
        target = f"up to {target['max']} bpm"     # a cap, which the card once drew as the raw {'max': 147}
    target = "–".join(map(str, target)) if isinstance(target, list) else target
    label = {"warmup": "warm-up", "cooldown": "cool-down", "interval": "run"}.get(kind, kind)
    return f"{label} {size}" + (f" at {target}" if target else "")


def _plan_session(plan: Mapping[str, Any] | None, day: str | None, schedule_id: Any = None) -> Mapping[str, Any] | None:
    for w in (plan or {}).get("weeks") or []:
        for s in w.get("sessions") or []:
            if schedule_id and str(s.get("schedule_id")) == str(schedule_id):
                return s
            if not schedule_id and day and str(s.get("date"))[:10] == str(day)[:10]:
                return s
    return None


def _named(s: Mapping[str, Any] | None, fallback: str = "the session") -> str:
    return f"“{app_routes._display(s.get('name'))}”" if s else fallback


async def _workout_name(workout_id: Any) -> str:
    """A workout's name for a card, read from Garmin; its id when that can't be read."""
    try:
        workout = await app_routes._workout(workout_id) if str(workout_id or "").strip().isdigit() else None
    except Exception:  # noqa: BLE001 - the card says the id instead
        workout = None
    return app_routes._display((workout or {}).get("workoutName")) if (workout or {}).get("workoutName") \
        else f"workout {workout_id}"


# -- a workout the Coach proposes, as the app shows and sends it -----------------------------------------

def _running(args: Mapping[str, Any]) -> bool:
    return str(args.get("sport") or "running").strip().lower() == "running"


def _as_workout(args: Mapping[str, Any]) -> dict[str, Any]:
    """create_workout's arguments as daash.workout.v1, read the way the builder reads them.

    A warm-up or cool-down with no target is by feel, as the tool's own description says they
    usually are. A run step with none is not guessed at: it goes back to be completed.
    """
    from . import tools_v2, workouts

    def norm(items: Any) -> list[Any]:
        out: list[Any] = []
        for st in items if isinstance(items, list) else []:
            if not isinstance(st, Mapping):
                out.append(st)
                continue
            st = workouts.common_step_keys(st) if tools_v2.on() else dict(st)
            st["type"] = str(st.get("type") or "interval").strip().lower()
            if st["type"] == "repeat":
                st["steps"] = norm(st.get("steps"))
                if isinstance(st.get("times"), float) and st["times"].is_integer():
                    st["times"] = int(st["times"])
            elif st["type"] in ("warmup", "cooldown") and all(st.get(k) is None for k in ("pace", "hr", "power")):
                st["open"] = True
            out.append(st)
        return out

    out: dict[str, Any] = {"schema": workout_rules.SCHEMA, "name": str(args.get("name") or "").strip() or "Workout",
                           "sport": "running", "steps": norm(args.get("steps"))}
    if isinstance(args.get("description"), str) and args["description"].strip():
        out["description"] = args["description"].strip()
    return out


async def checked_workout(args: Mapping[str, Any]) -> dict[str, Any]:
    """A proposed run, checked whole: {"workout", "date", "args"} to show and store, or {"error"} for the model.

    The steps are structured data from the model, never prose read by the app. A zone ("z2")
    becomes the runner's own bpm; then every step must have a length and every run step a
    target or an explicit by feel. With a problem open no card is made: the model is told
    exactly what to set ("Set a pace for rep 3.") and calls again.
    """
    made = _as_workout(args)
    try:
        made["steps"] = await server_mod._in_zones(made["steps"], "running")
    except Exception as exc:  # noqa: BLE001 - a zone that can't be read stays a zone; the server reads it again as it writes
        log.info("chat workout: zones not read (%s)", type(exc).__name__)
    problems = workout_rules.validate(made, strict=True)
    if problems:
        said = " ".join(dict.fromkeys(p["message"] for p in problems[:6]))
        return {"error": f"This workout can't be sent yet. {said} {OPEN_HINT}"}
    got = workout_rules.received(made)
    when = None
    if args.get("date"):
        try:
            when = parse_date(str(args["date"]), default_today=False)
        except Exception:  # noqa: BLE001 - a date the tool itself will refuse is no date on the card
            when = None
    return {"workout": got, "date": when,
            "args": {**args, "name": got["name"], "steps": got["steps"], "sport": "running"}}


def _card_workout(row: Mapping[str, Any]) -> dict[str, Any] | None:
    """A pending create_workout's workout and date, from the call as it was stored."""
    args = row.get("args") or {}
    if row.get("tool") != "create_workout" or not isinstance(args, Mapping) or not _running(args):
        return None
    made = {"schema": workout_rules.SCHEMA, "name": str(args.get("name") or ""), "sport": "running", "steps": args.get("steps")}
    if isinstance(args.get("description"), str) and args["description"].strip():
        made["description"] = args["description"].strip()
    if workout_rules.validate(made, strict=True):
        return None      # proposed before workouts were checked: its card stays words only
    when = None
    if args.get("date"):
        try:
            when = parse_date(str(args["date"]), default_today=False)
        except Exception:  # noqa: BLE001
            when = None
    return {"workout": workout_rules.received(made), "date": when}


async def summarise(name: str, args: Mapping[str, Any], plan: Mapping[str, Any] | None,
                    preview: Mapping[str, Any] | None = None) -> str:
    """What a proposed change will do, in a sentence a runner can check before tapping Confirm."""
    if name == "create_workout":
        swim = str(args.get("sport") or "running").lower() == "swimming"
        steps = "; ".join(_step_text(s, swim=swim) for s in args.get("steps") or [])
        where = f"put it on {_day_text(args['date'])} (it goes to your watch)" if args.get("date") else \
            "save it to your Garmin workouts (not scheduled yet)"
        return f"Create the workout “{args.get('name', 'Workout')}” and {where}." + (f" Steps: {steps}." if steps else "")
    if name == "create_strength_workout":
        # Garmin's names, since those are what the watch shows.
        moves = [str(e.get("exercise") or e.get("name") or "") for e in args.get("exercises") or []]
        found = [exercise_names.match(m) if m else None for m in moves]
        moves = [f"{f.entry['name']}{f' ({f.kit})' if f.kit else ''}" if f else m for m, f in zip(moves, found)]
        listed = ", ".join(m for m in moves[:6] if m) + ("…" if len(moves) > 6 else "")
        return (f"Create the strength session “{args.get('name', 'Strength')}” with {len(moves)} exercises"
                f"{f' ({listed})' if listed else ''} and save it to your Garmin workouts (not scheduled yet).")
    if name == "update_workout":
        title = await _workout_name(args.get("workout_id"))
        changed = ", ".join(k for k in args if k != "workout_id") or "nothing"
        return f"Change “{title}” in your Garmin workouts ({changed}). Every day it's scheduled changes with it."
    if name == "schedule_workout":
        title = await _workout_name(args.get("workout_id"))
        return f"Put “{title}” on {_day_text(args.get('date'))}. It goes to your watch at its next sync."
    if name == "unschedule_workout":
        s = _plan_session(plan, args.get("date"), args.get("schedule_id"))
        day = args.get("date") or (s or {}).get("date")
        what = f"“{args['name']}”" if args.get("name") else _named(s)
        return f"Take {what} off {_day_text(day)}. The workout stays in your library."
    if name == "move_session":
        s = _plan_session(plan, args.get("date"), args.get("schedule_id"))
        return f"Move {_named(s)} from {_day_text(args.get('date'))} to {_day_text(args.get('to'))}. The watch follows."
    if name == "delete_workout":
        title = (preview or {}).get("name") or args.get("confirm")
        return f"Delete “{title}” from your Garmin workouts for good. Runs you've recorded aren't touched."
    if name == "remove_plan":
        n = (preview or {}).get("would_remove")
        return (f"Remove plan {args.get('label')}: {n if n is not None else 'its'} sessions from today on come off "
                "your calendar and workouts. Past sessions stay.")
    if name == "create_plan":
        sessions = args.get("sessions") or []
        dates = sorted(str(s.get("date"))[:10] for s in sessions if s.get("date"))
        span = f" from {_day_text(dates[0])} to {_day_text(dates[-1])}" if dates else ""
        return (f"Put a {len(sessions)}-session plan on your Garmin calendar{span}: {args.get('goal', 'training block')}. "
                "Every session goes to your watch.")
    if name in ("join_crew", "update_crew", "leave_crew"):
        return crew_summary(name, args, crews.mine())
    if name == "count_run":
        target = _plan_session(plan, None, args.get("schedule_id")) if args.get("schedule_id") else None
        what = {"session": f"count as {_named(target)}", "extra": "count as an extra run",
                "undo": "go back to how Daash matched it"}.get(str(args.get("action")), "change how it counts")
        return f"Make your run {args.get('activity_id')} {what}."
    return f"Run {name}."


# -- before and after (Dec 8) ---------------------------------------------------------------------
# A one-off or a change to the plan shows the days it touches as they are and as they'll be, worked out by
# rule from the plan already read and the stored call: what the runner checks before tapping Confirm.
# Kept with the stored call (DIFF_KEY) so the card shows it again, and taken off before the call runs.

DIFF_KEY = "_diff"
# The change as the native app reviews and sends it, on the card and with the stored call.
REVIEW_KEY = "proposal"
# On a card made while something hurts (Dec 30): "middle" or "week" when Daash chose its runs, "own" when the runner did.
PAIN_KEY = "_pain"


def _iso_day(value: Any) -> str | None:
    raw = str(value or "").strip()
    try:
        return parse_date(raw, default_today=False) if raw else None
    except Exception:  # noqa: BLE001 - a day the tool itself will refuse has no before and after
        return None


def _day_titles(plan: Mapping[str, Any] | None, day: str) -> list[str]:
    out = []
    for w in (plan or {}).get("weeks") or []:
        for s in w.get("sessions") or []:
            if str(s.get("date"))[:10] == day:
                out.append(app_routes._display(s.get("name")) or "Session")
    return out


def _diff_day(day: str, before: list[str], after: list[str]) -> dict[str, Any]:
    return {"date": day, "label": _day_text(day), "before": before, "after": after}


async def change_diff(name: str, args: Mapping[str, Any], plan: Mapping[str, Any] | None) -> list[dict[str, Any]] | None:
    """The days a change touches, before and after: session names, an empty list for a rest day."""
    if not isinstance(plan, Mapping) or plan.get("error"):
        plan = None
    if name in ("create_workout", "create_strength_workout"):
        day = _iso_day(args.get("date"))
        if not day:
            return None
        before = _day_titles(plan, day)
        return [_diff_day(day, before, before + [app_routes._display(args.get("name")) or "Workout"])]
    if name == "schedule_workout":
        day = _iso_day(args.get("date"))
        if not day:
            return None
        before = _day_titles(plan, day)
        return [_diff_day(day, before, before + [await _workout_name(args.get("workout_id"))])]
    if name in ("move_session", "unschedule_workout"):
        frm = _iso_day(args.get("date"))
        s = _plan_session(plan, frm, args.get("schedule_id"))
        frm = frm or (str(s.get("date"))[:10] if s else None)
        if not frm:
            return None
        title = app_routes._display((s or {}).get("name")) or app_routes._display(args.get("name")) or "Session"
        before = _day_titles(plan, frm) or [title]
        after = list(before)
        if title in after:
            after.remove(title)
        days = [_diff_day(frm, before, after)]
        to = _iso_day(args.get("to")) if name == "move_session" else None
        if to and to != frm:
            there = _day_titles(plan, to)
            days.append(_diff_day(to, there, there + [title]))
        return days
    return None


def _stored(args: Mapping[str, Any]) -> dict[str, Any]:
    """A stored call as it runs: without the card's own before and after, or the app's review of it."""
    return {k: v for k, v in args.items() if k not in (DIFF_KEY, REVIEW_KEY, PAIN_KEY)}


# One change the native app can review and send itself (Dec 22), as a step of coach_several.
ONE_STEP = {"move_session": "move", "unschedule_workout": "remove"}


def _moves_together(asked: Sequence[Mapping[str, Any]], plan: Any) -> tuple[set[str], dict[str, Any]] | None:
    """(the calls' ids, change_several's arguments) when one answer asks for two or more moves or removals, else None.
    Only when they can stand as one list: otherwise each goes on alone and gets its own answer."""
    ids: set[str] = set()
    changes: list[dict[str, Any]] = []
    told = True   # the runner asked for every one of them (coach_direct.ASKED)
    for t in asked:
        args = t.get("args")
        if t.get("name") not in ONE_STEP or t.get("invalid") or not isinstance(args, dict) or _check_args(t["name"], args):
            continue
        change = {"action": ONE_STEP[t["name"]], **{k: args[k] for k in ("date", "to", "schedule_id") if args.get(k)}}
        ids.add(t["id"])
        told = told and args.get(coach_direct.ASKED) is True
        if change not in changes:
            changes.append(change)
    if len(changes) < coach_several.MIN:
        return None
    try:
        coach_several.settle({"changes": changes}, plan, _today(), app_routes._display)
    except coach_several.Refused:
        return None
    return ids, {"changes": changes, **({coach_direct.ASKED: True} if told else {})}


async def _app_review(steps: list[dict[str, Any]], plan: Any, seconds: float) -> dict[str, Any] | None:
    """The change as the native app's own review, watch confirm and queue take it (native.changes_view), or None.
    The app makes changes no other way; the web app doesn't need it, so a failure here never costs the card."""
    try:
        from . import native

        return await asyncio.wait_for(native.changes_view(steps, _today(), coach_several.concern(steps, plan, _today())), seconds)
    except Exception as exc:  # noqa: BLE001 - the card goes out without it
        log.info("chat change review not made: %s", type(exc).__name__)
        return None


def _one_step(name: str, args: Mapping[str, Any], plan: Any) -> list[dict[str, Any]] | None:
    """A proposed move or removal of a session on the plan as the one step it is, or None."""
    s = _plan_session(plan, _iso_day(args.get("date")), args.get("schedule_id")) if name in ONE_STEP and isinstance(plan, Mapping) else None
    if s and not args.get("schedule_id") and sum(str(x.get("date"))[:10] == str(s["date"])[:10] for x in coach_offers.sessions(plan)) > 1:
        return None   # two sessions that day and the call doesn't say which
    if not s or not s.get("schedule_id") or str(s.get("status") or "").startswith("done"):
        return None
    step = {"action": ONE_STEP[name], "date": str(s["date"])[:10], "schedule_id": s["schedule_id"],
            "name": app_routes._display(s.get("name")) or "Session"}
    if name == "move_session":
        step["to"] = _iso_day(args.get("to"))
        if not step["to"] or step["to"] == step["date"]:
            return None
    return [step]


# -- handing a plan on (Dec 8, coach_scope.py) -------------------------------------------------------
# A whole plan, a race build or a block: a short reply and two buttons, never workouts.

HANDOFF_TARGETS = ("plan_builder", "llm")
# Where "Ask Claude or ChatGPT" goes for someone who hasn't connected Daash to either yet.
CONNECT_GUIDE_URL = os.environ.get("COACH_CONNECT_GUIDE_URL", "").strip() or "https://daash.run/"
HANDOFF_NOTE = ("\n\nThis message asks for a whole training plan, a race build or a multi-week block. Plan builds those, "
                "and there are no tools for this message. Answer in one or two short sentences, no more: Plan builds it "
                "for them{what}, and for a custom or unusual block they can ask Claude or ChatGPT. Two buttons under "
                "your reply do both, so give no links or steps, and suggest no workouts. {ask}{has_plan}")
HANDOFF_ASK = ("Open with what Plan does for them, then end with one short question: {missing}. Their answer is filled in "
               "for them when Plan opens.")
HANDOFF_READY = "Ask nothing: open by naming that race back to them, and say the button opens Plan with it filled in. Leave Claude and ChatGPT to their own button."
HANDOFF_HAS_PLAN = (" They already have a plan running: say so, and that starting a new plan in Plan sets up the new one "
                    "rather than you changing this one here.")
HANDOFF_LINE = "Coach makes single sessions and changes to your plan. A whole plan is built in Plan, or ask Claude or ChatGPT for a custom block."
HANDOFF_LINE_HAS_PLAN = ("You already have a plan running, and Coach makes single sessions and changes to it. To start "
                         "a new plan, use Plan, or ask Claude or ChatGPT for a custom block.")


def _goal_race(plan: Any) -> dict[str, Any] | None:
    """The plan's goal race when it's still ahead, with its distance when the plan's list has it. None for a date that
    isn't a race."""
    if not isinstance(plan, Mapping) or plan.get("error"):
        return None
    goal = plan_frame.season_goal(plan_frame.season_of(plan)) \
        or next((r for r in plan.get("races") or [] if isinstance(r, Mapping) and r.get("tier") == "goal"), None)
    if not goal or str(goal.get("date") or "")[:10] <= _today().isoformat():
        return None
    listed = next((r for r in plan.get("races") or [] if str(r.get("date"))[:10] == str(goal["date"])[:10]), {})
    return {**listed, **{k: v for k, v in goal.items() if v}}


def _handoff_ask(prefill: Mapping[str, Any], known: bool) -> str:
    """What the reply over the buttons ends on: the part of the race still missing, or nothing when Plan has it all.
    `known`: the plan already has its goal race, so there is nothing to ask."""
    when = prefill.get("date") or prefill.get("month")
    if prefill.get("dist") and when:
        return HANDOFF_READY
    if known and not prefill:
        return "Ask nothing."
    return HANDOFF_ASK.format(missing="what date the race is" if prefill.get("dist") else "what distance the race is" if when
                              else "which race they are training for, and its date")


def _handed_before(earlier: list[dict[str, Any]]) -> dict[str, Any] | None:
    """What the plan buttons in the latest exchange started from, while they're recent enough to be answered; else None."""
    for r in reversed(earlier):
        if r.get("role") == "user":
            return None
        if r.get("role") == "handoff" and (r.get("created_at") or 0) >= time.time() - ANSWER_WITHIN:
            return dict((r.get("args") or {}).get("prefill") or {})
    return None


def _goal_words(prefill: Mapping[str, Any]) -> str:
    """What the builder starts from, in words: "a Marathon in April 2027", "a race on 26 April"."""
    name = str(prefill.get("name") or "")
    # A distance is "a Marathon"; the plan's own race goes by its name.
    what = f"a {name}" if name in coach_scope.NAMES.values() else name
    if prefill.get("date"):
        d = date.fromisoformat(prefill["date"])
        when = f"on {d.day} {datetime(2000, d.month, 1).strftime('%B')} {d.year}"
    elif prefill.get("month"):
        y, m = prefill["month"].split("-")
        when = f"in {datetime(2000, int(m), 1).strftime('%B')} {y}"
    else:
        when = ""
    if what and when:
        return f"{what} {when}"
    return what or (f"a race {when}" if when else "")


def handoff_payload(intent: "coach_scope.Intent", plan: Any, assistant: str | None) -> dict[str, Any]:
    """The two buttons, worked out on the server so the web app and the native app say the same."""
    running = coach_scope.has_plan(plan, _today())
    goal = _goal_words(intent.prefill)
    ask = (f"Use Daash to build me a training plan for {goal}. Ask me anything you need first." if goal
           else app_routes.BUILD_ASK)
    llm_url = None
    if assistant in ("Claude", "ChatGPT"):
        from urllib.parse import quote

        llm_url = ("https://chatgpt.com/?q=" if assistant == "ChatGPT" else "https://claude.ai/new?q=") + quote(ask)
    return {
        "reason": intent.reason, "has_plan": running, "prefill": dict(intent.prefill),
        "primary": {"target": "plan_builder", "label": "Start a new plan in Plan" if running else "Build it in Plan",
                    "replace": running},
        "secondary": {"target": "llm", "label": "Ask Claude or ChatGPT", "connected": llm_url is not None,
                      "assistant": assistant if llm_url else None, "url": llm_url or CONNECT_GUIDE_URL,
                      "note": (f"Daash is connected to {assistant}: ask there for a custom or unusual block."
                               if llm_url else "For a custom or unusual block: connect Daash to Claude or ChatGPT, then ask there.")},
    }


def note_proposal(name: str, args: Mapping[str, Any], person: str, plan: Any) -> tuple[dict[str, Any], str]:
    """A change to what the coach knows, or a race target, checked now: (the call to store, the card's
    sentence). Raises coach_memory.NoteError with what the model should fix, so no card is made for a
    change that can't happen."""
    if name == "update_coach_notes":
        unknown = set(args) - {"note", "line", "forget"}
        if unknown:
            raise coach_memory.NoteError(f"update_coach_notes takes note, line and forget, not {', '.join(sorted(unknown))}.")
        change = coach_memory.plan_change(person, args.get("note"), args.get("line"), bool(args.get("forget")))
        stored = {"forget": True, "line": change["line"]} if change["action"] == "forget" else \
            {"note": change["text"], **({"line": change["line"]} if change["action"] == "change" else {})}
        return stored, coach_memory.summary(change)
    unknown = set(args) - {"race", "target", "date"}
    if unknown:
        raise coach_memory.NoteError(f"set_race_target takes race, target and date, not {', '.join(sorted(unknown))}.")
    target = coach_memory.clean_target(args.get("target"))
    race = coach_memory.find_race(plan, args.get("race"), args.get("date"), _today())
    stored = {"race": str(race.get("name") or "Race"), "date": str(race["date"])[:10], "target": target or "none"}
    return stored, coach_memory.target_summary(race, target, _short_date(race["date"]))


def apply_note(name: str, args: Mapping[str, Any], person: str) -> dict[str, Any]:
    """Make a confirmed change to what the coach knows, or a race target. Raises nothing: an error is an answer."""
    try:
        if name == "update_coach_notes":
            return coach_memory.apply_change(person, args.get("note"), args.get("line"), bool(args.get("forget")),
                                             source="coach")
        race = {"name": args.get("race"), "date": args.get("date")}
        return coach_memory.save_target(person, race, coach_memory.clean_target(args.get("target")), _today(),
                                        source="coach")
    except coach_memory.NoteError as exc:
        return {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - reported on the card, never a crash
        log.exception("chat change %s failed", name)
        return {"error": f"That couldn't be saved ({type(exc).__name__})."}


def note_check(name: str, args: Mapping[str, Any], result: Mapping[str, Any], person: str) -> Check:
    """A confirmed note or target, read back from Daash's own store."""
    if name == "update_coach_notes":
        kept = [x["text"] for x in coach_memory.lines(person)]
        if args.get("forget"):
            return Check("confirmed", "it's forgotten", "Daash") if result.get("forgot") not in kept \
                else Check("differs", "the line is still there", "Daash")
        return Check("confirmed", "it's saved", "Daash") if args.get("note") in kept \
            else Check("differs", "the line isn't there", "Daash")
    saved = next((t for t in coach_memory.targets(person) if t["date"] == args.get("date")), None)
    wanted = coach_memory.clean_target(args.get("target"))
    ok = (saved or {}).get("target") == wanted if wanted else saved is None
    return Check("confirmed", "it's saved", "Daash") if ok else Check("differs", "the target isn't what was asked", "Daash")


def _note_result_line(name: str, result: Mapping[str, Any]) -> str:
    if result.get("error"):
        return f"That wasn't saved: {result['error']}"
    if name == "set_race_target":
        return (f"Done. Your target for {result.get('race')} is {result['target']}." if result.get("target")
                else f"Done. {result.get('race')} has no target now.")
    if result.get("forgot"):
        return f"Done. The coach no longer keeps: “{result['forgot']}”"
    if result.get("changed"):
        return f"Done. The coach now keeps: “{result['changed']}”"
    return f"Done. The coach keeps: “{result.get('saved')}”"


CREW_SEES = (" Your crew sees the name you give, your usual running times and the day and distance of your easy and "
             "long runs for the next two weeks; hard sessions show only as “hard”. Nothing else from Garmin is shared.")
PAGE_SEES = ("Anyone with its link can see members' first names, the days they run this week and next, the time of day "
             "and easy, long or hard, never pace or anything else.")


def _times_text(times: Any) -> str | None:
    try:
        codes = crews._clean_times(times)
    except crews.CrewError:
        return None
    return " and ".join(crews._TIME_WORDS[c] for c in codes) if codes else None


def _club_text(args: Mapping[str, Any]) -> str | None:
    try:
        club = crews._clean_club(args.get("club_run_day"), args.get("club_run_time"), args.get("club_run_km"),
                                 args.get("club_run_place"))
    except crews.CrewError:
        return None
    if not club:
        return None
    bits = [f"every {crews._DAY_NAMES[crews.DAYS.index(club['day'])]}" + (f" at {club['time']}" if club.get("time") else "")]
    bits += [f"{crews._fmt_km(club['km'])} km"] if club.get("km") else []
    bits += [f"from {club['place']}"] if club.get("place") else []
    return ", ".join(bits)


def crew_summary(name: str, args: Mapping[str, Any], mine: Mapping[str, Any] | None) -> str:
    """What a crew change will do (Nov 29): start a crew called X, join with code Y, change this, leave."""
    called = mine.get("name") if mine else None
    if name == "join_crew":
        you = _crew_text(args.get("your_name"), crews.MEMBER_NAME_MAX)
        times, club = _times_text(args.get("usual_times")), _club_text(args)
        code = str(args.get("code") or "").strip()
        if code:
            # As crews.join reads it ("dc 7q4m" is DC-7Q4M), naming the crew the code is for.
            try:
                crew = crews.find(code)
            except Exception:  # noqa: BLE001 - no crews here: the code alone still says it
                crew = None
            said = (f"Join “{crew['name']}” ({crew['code']}), where you'll be “{you}”." if crew else
                    f"Join the crew with the code {crews._clean_code(code)}, where you'll be “{you}”.")
        else:
            crew_name = (_crew_text(args.get("crew_name"), crews.CREW_NAME_MAX)
                         or _crew_text(f"{you}'s crew", crews.CREW_NAME_MAX))
            said = f"Start a new crew called “{crew_name}”, with you in it as “{you}”."
            said += f" Its club run: {club}." if club else ""
            said += " You get a code to share with friends so they can join."
        said += f" Your usual running times: {times}." if times else ""
        if args.get("goes_to_club_run") is not None:
            said += " You go to the club run." if args["goes_to_club_run"] else " You don't go to the club run."
        return said + CREW_SEES
    if name == "leave_crew":
        said = (f"Leave {f'“{called}”' if called else 'your crew'}. The crew stops seeing your runs at once and what it "
                "kept of them is deleted.")
        if mine and mine.get("members", 0) <= 1:
            said += " You're the only one in it, so the crew is deleted too."
        elif mine and mine.get("you_started_it"):
            said += " You started it, so the next person who joined takes it over."
        return said
    link = str(args.get("group_link") or "").strip().lower()
    where = f"“{called}”" if called else "your crew"
    if link == "on":
        return f"Turn on a web page of {where}'s week for the group. {PAGE_SEES}"
    if link == "new":
        return f"Give {where}'s page a new link; the old link stops working. {PAGE_SEES}"
    if link == "off":
        return f"Turn off {where}'s page. Its link stops working."
    parts = []
    if args.get("your_name") is not None:
        parts.append(f"call you “{_crew_text(args['your_name'], crews.MEMBER_NAME_MAX)}” in the crew")
    if args.get("usual_times") is not None:
        parts.append(f"set your usual running times to {_times_text(args['usual_times']) or 'none'}")
    if args.get("goes_to_club_run") is not None:
        parts.append("say you go to the club run" if args["goes_to_club_run"] else "say you don't go to the club run")
    if args.get("crew_name") is not None:
        parts.append(f"rename the crew to “{_crew_text(args['crew_name'], crews.CREW_NAME_MAX)}”")
    if str(args.get("club_run_day") or "").strip().lower() == "none":
        parts.append("drop the club run")
    elif _club_text(args):
        parts.append(f"set the club run to {_club_text(args)}")
    if args.get("remove_member") is not None:
        parts.append(f"take {str(args['remove_member']).strip()} out of the crew (their runs stop showing)")
    said = "; ".join(parts) or "change nothing"
    return f"In {where}: {said[:1].upper()}{said[1:]}."


# -- providers -------------------------------------------------------------------
# Two small adapters over raw HTTP (httpx2, already in the image through the MCP SDK),
# so switching provider is an environment change and no SDK is added to the server.
# Each keeps one request's messages and is dropped when the request ends.

class ProviderError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


# Why a model call stopped when it ran out of room: Claude says max_tokens, the OpenAI-shaped APIs length.
CUT_STOPS = ("max_tokens", "length")
# Said instead of an empty "(cut off)" when a reply ran out of room before a word of it.
OUT_OF_ROOM = "I ran out of room before I got to the answer. Ask me again, or ask about one thing at a time."
# What the model is told when it said it proposed a change but called no tool, so no card was made.
PHANTOM_NUDGE = ("Note from the app, not the runner: you said you proposed a change or that one is waiting for "
                 "their Confirm, but no card was made this turn and nothing is waiting. That sentence "
                 "was not shown. If they asked for it, call the tool now so the card appears, then say in a line "
                 "what you proposed. Otherwise say plainly that nothing was proposed.")
WHOLE_AGAIN = " None of the rest of your answer was shown either: write the whole answer once, after the tool if you call one."
# A new change claimed while only an earlier card waits (Dec 23): "I've proposed 6 km", and the card still said 5 km.
CHANGED_NUDGE = ("Note from the app, not the runner: you said you proposed the new version, but you called no tool, so the "
                 "only card they have is the earlier one. That sentence was not shown. Call the tool now with what they "
                 "asked for, then say in a line what you proposed. Don't repeat the rest of your answer.")
# The same for a change it said was already made ("Saved.", "I've moved it to Friday"), Dec 22: more common than
# a made-up proposal, and until then the runner only got "I haven't changed anything" and no card.
CLAIM_NUDGE = ("Note from the app, not the runner: you said a change was made, but nothing was changed and no card was "
               "made this turn. That sentence was not shown. If they asked for the change, call the tool now so the "
               "card appears, then say in a line what you proposed. If you were describing what is already on the "
               "plan, say it as the plan's, not as something done just now. If they asked for no change, finish your "
               "answer and don't mention changes at all. Don't repeat the rest of your answer.")
# What the model is told in place of tools it asked for once a message has no room left for them.
WRAP_UP = ("Not run: this message has no room left for looking more up. Answer now from what you already have, "
           "and if something is missing, say in one short line what to ask next.")


class Call:
    """What one model call came back with."""

    def __init__(self) -> None:
        self.text = ""
        self.tools: list[dict[str, Any]] = []
        self.raw: Any = None
        self.stop = ""
        self.input_tokens = 0
        self.output_tokens = 0
        self.cache_read = 0
        self.cache_write = 0


async def _sse_lines(response: Any) -> AsyncIterator[tuple[str, str]]:
    """(event, data) pairs from a server-sent event stream."""
    event, data = "", []
    async for line in response.aiter_lines():
        if line == "":
            if data:
                yield event, "\n".join(data)
            event, data = "", []
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
    if data:
        yield event, "\n".join(data)


def _http_error(status: int, body: str) -> ProviderError:
    if status in (401, 403):
        return ProviderError("config", f"provider refused the key ({status})")
    if status == 400:
        return ProviderError("bad_request", body[:300])
    return ProviderError("provider", f"provider answered {status}: {body[:200]}")


class Anthropic:
    """Claude's Messages API, streamed."""

    def __init__(self, cfg: Mapping[str, Any], system: str, tools: list[dict[str, Any]], history: list[dict[str, str]]):
        self.cfg, self.system = cfg, system
        self.tools = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]
        self.messages: list[dict[str, Any]] = [{"role": m["role"], "content": m["text"]} for m in history]

    async def call(self, client: Any, on_text) -> Call:
        body: dict[str, Any] = {
            "model": self.cfg["model"], "max_tokens": self.cfg["max_output_tokens"], "stream": True,
            "system": self.system, "messages": self.messages,
            # The tools and system prompt are the same on every call of a turn: cached after the first.
            "cache_control": {"type": "ephemeral"},
        }
        if self.tools:   # none for a one-off line (complete()): left out rather than sent empty
            body["tools"] = self.tools
            if getattr(self, "final", False):
                # The last call of a message: the tools stay defined (the conversation holds tool blocks),
                # but the model must answer in words.
                body["tool_choice"] = {"type": "none"}
        if self.cfg.get("effort"):
            body["output_config"] = {"effort": self.cfg["effort"]}
        headers = {"x-api-key": self.cfg["api_key"], "anthropic-version": "2026-10-21",
                   "content-type": "application/json"}
        out, blocks = Call(), {}
        async with client.stream("POST", f"{self.cfg['base_url']}/messages", json=body, headers=headers) as response:
            if response.status_code >= 400:
                raise _http_error(response.status_code, (await response.aread()).decode("utf-8", "replace"))
            async for event, data in _sse_lines(response):
                try:
                    msg = json.loads(data)
                except ValueError:
                    continue
                kind = msg.get("type")
                if kind == "message_start":
                    usage = (msg.get("message") or {}).get("usage") or {}
                    out.input_tokens = int(usage.get("input_tokens") or 0)
                    out.cache_read = int(usage.get("cache_read_input_tokens") or 0)
                    out.cache_write = int(usage.get("cache_creation_input_tokens") or 0)
                elif kind == "content_block_start":
                    block = dict(msg.get("content_block") or {})
                    if block.get("type") == "tool_use":
                        block["_json"] = ""
                    blocks[msg.get("index")] = block
                elif kind == "content_block_delta":
                    block, delta = blocks.get(msg.get("index")), msg.get("delta") or {}
                    if block is None:
                        continue
                    if delta.get("type") == "text_delta":
                        block["text"] = block.get("text", "") + delta.get("text", "")
                        out.text += delta.get("text", "")
                        await on_text(delta.get("text", ""))
                    elif delta.get("type") == "input_json_delta":
                        block["_json"] += delta.get("partial_json", "")
                    elif delta.get("type") == "thinking_delta":
                        block["thinking"] = block.get("thinking", "") + delta.get("thinking", "")
                    elif delta.get("type") == "signature_delta":
                        block["signature"] = block.get("signature", "") + delta.get("signature", "")
                elif kind == "message_delta":
                    out.stop = (msg.get("delta") or {}).get("stop_reason") or out.stop
                    out.output_tokens = int((msg.get("usage") or {}).get("output_tokens") or out.output_tokens)
                elif kind == "error":
                    detail = (msg.get("error") or {}).get("message", "")
                    raise ProviderError("provider", f"stream error: {detail}")
        content = []
        for _, block in sorted(blocks.items(), key=lambda kv: kv[0] or 0):
            if block.get("type") == "tool_use":
                try:
                    block["input"] = json.loads(block.pop("_json") or "{}")
                except ValueError:
                    block["input"] = {}
                    block["_invalid"] = True
                out.tools.append({"id": block["id"], "name": block["name"], "args": block["input"],
                                  "invalid": block.pop("_invalid", False)})
            content.append({k: v for k, v in block.items() if v is not None})
        # The assistant turn goes back as it came, thinking blocks and all, within this request.
        out.raw = content
        return out

    def add_note(self, call: Call, text: str) -> None:
        """The reply so far, then a note from the app as the next user turn (no tool was asked for)."""
        self.messages.append({"role": "assistant", "content": call.raw or call.text or "(no reply)"})
        self.messages.append({"role": "user", "content": text})

    def add_results(self, call: Call, results: list[tuple[str, str, bool]]) -> None:
        self.messages.append({"role": "assistant", "content": call.raw})
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tid, "content": text, **({"is_error": True} if err else {})}
            for tid, text, err in results]})


class OpenAICompatible:
    """OpenAI's chat completions, streamed; Gemini through Google's OpenAI-compatible endpoint."""

    def __init__(self, cfg: Mapping[str, Any], system: str, tools: list[dict[str, Any]], history: list[dict[str, str]]):
        self.cfg = cfg
        self.tools = [{"type": "function", "function": t} for t in tools]
        self.messages: list[dict[str, Any]] = [{"role": "system", "content": system}] + \
            [{"role": m["role"], "content": m["text"]} for m in history]

    async def call(self, client: Any, on_text) -> Call:
        body: dict[str, Any] = {"model": self.cfg["model"], "messages": self.messages,
                                "stream": True, "stream_options": {"include_usage": True}}
        if self.tools:   # OpenAI refuses an empty tools array
            body["tools"] = self.tools
            if getattr(self, "final", False):
                body["tool_choice"] = "none"
        body["max_tokens" if self.cfg["provider"] == "gemini" else "max_completion_tokens"] = self.cfg["max_output_tokens"]
        headers = {"authorization": f"Bearer {self.cfg['api_key']}", "content-type": "application/json"}
        out, calls = Call(), {}
        async with client.stream("POST", f"{self.cfg['base_url']}/chat/completions", json=body,
                                 headers=headers) as response:
            if response.status_code >= 400:
                raise _http_error(response.status_code, (await response.aread()).decode("utf-8", "replace"))
            async for _, data in _sse_lines(response):
                if data.strip() == "[DONE]":
                    break
                try:
                    msg = json.loads(data)
                except ValueError:
                    continue
                if msg.get("error"):
                    raise ProviderError("provider", f"stream error: {msg['error']}")
                usage = msg.get("usage") or {}
                if usage:
                    out.input_tokens = int(usage.get("prompt_tokens") or 0)
                    out.output_tokens = int(usage.get("completion_tokens") or 0)
                for choice in msg.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        out.text += delta["content"]
                        await on_text(delta["content"])
                    for tc in delta.get("tool_calls") or []:
                        slot = calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "args": ""})
                        slot["id"] = tc.get("id") or slot["id"]
                        fn = tc.get("function") or {}
                        slot["name"] = fn.get("name") or slot["name"]
                        slot["args"] += fn.get("arguments") or ""
                    if choice.get("finish_reason"):
                        out.stop = choice["finish_reason"]
        tool_calls = []
        for _, slot in sorted(calls.items()):
            slot["id"] = slot["id"] or f"call_{uuid.uuid4().hex[:12]}"
            try:
                args, invalid = json.loads(slot["args"] or "{}"), False
            except ValueError:
                args, invalid = {}, True
            out.tools.append({"id": slot["id"], "name": slot["name"], "args": args, "invalid": invalid})
            tool_calls.append({"id": slot["id"], "type": "function",
                               "function": {"name": slot["name"], "arguments": slot["args"] or "{}"}})
        out.raw = {"role": "assistant", "content": out.text or None, **({"tool_calls": tool_calls} if tool_calls else {})}
        return out

    def add_note(self, call: Call, text: str) -> None:
        """The reply so far, then a note from the app as the next user turn (no tool was asked for)."""
        self.messages.append(call.raw or {"role": "assistant", "content": call.text or "(no reply)"})
        self.messages.append({"role": "user", "content": text})

    def add_results(self, call: Call, results: list[tuple[str, str, bool]]) -> None:
        self.messages.append(call.raw)
        for tid, text, _ in results:
            self.messages.append({"role": "tool", "tool_call_id": tid, "content": text})


def make_provider(cfg: Mapping[str, Any], system: str, tools: list[dict[str, Any]], history: list[dict[str, str]]):
    """The adapter for the configured provider (tests put a scripted one here)."""
    cls = Anthropic if cfg["provider"] == "anthropic" else OpenAICompatible
    return cls(cfg, system, tools, history)


async def complete(cfg: Mapping[str, Any], system: str, user: str, max_tokens: int = 160,
                   timeout_s: float = 8.0) -> tuple[str, Call]:
    """One short answer with no tools and no history: (text, the call's usage).

    For the app's Coach lines (coach_lines.py), which explain a screen the
    engines already built. The same provider, model and key as the chat.
    """
    provider = make_provider({**cfg, "max_output_tokens": max_tokens}, system, [], [{"role": "user", "text": user}])

    async def quiet(_chunk: str) -> None:
        return None

    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_s, connect=5.0)) as client:
        call = await provider.call(client, quiet)
    return call.text, call


def estimate_cost(cfg: Mapping[str, Any], input_tokens: int, output_tokens: int, cache_read: int = 0,
                  cache_write: int = 0) -> float | None:
    """US dollars, from list prices: cached input read at a tenth, written at 1.25x."""
    pin, pout = cfg.get("price_in"), cfg.get("price_out")
    if pin is None or pout is None:
        return None
    plain = max(0, input_tokens)
    return round((plain * pin + cache_write * pin * 1.25 + cache_read * pin * 0.1 + output_tokens * pout) / 1e6, 6)


# -- the system prompt ------------------------------------------------------------

PROMPT = """You are Coach, the training companion inside the Daash app, talking with one runner about their Garmin training.
Today is {today}{zone}. Dates for tools are YYYY-MM-DD. The runner's messages from an earlier day start with the day they were sent, like [Sent Sun 6 Dec]: "today", "tomorrow" or "this morning" in one of those means that day, not today. Never start your own reply with such a mark.

How to answer:
- Short: two to five sentences or a few short lines, 80 words at most unless they ask for detail. Plain words, no exclamation marks, no emoji, no headings.
- Answer the question they asked and stop. At most five or six figures, the ones that decide the answer: not every figure you can see, never two ways of saying the same thing. Don't add the rest of the week, their readiness or another session unless it changes the answer. Most replies need no offer: make one only when it follows from their question and you can do it in this chat now, never to check something on a later day, and never one you made before. An offer is one thing they can say yes to ("Want me to move it to Friday?"), never this or that.
- They know their own day. Use what you see of it without telling them: not that today's run isn't done yet, not what they just told you, not that nothing has changed or needs to. A remark, a thank-you or a no gets one short, natural sentence back.
- Plain text only. The app draws your words as written: no Markdown, no asterisks for bold, no headings, no labels like "Race:" in bold. A short list is fine when it helps: one item per line, each starting with "- ".
- Lead with the reason: what the data shows. Then say what you would do and why, as one recommendation, not a menu. The runner decides, so ask one short question first when how they feel, how it felt or what they want would change your advice. When they say yes to something, do it. Never open with "Your call" or any verdict before the reason.
- Every figure, date or plan detail you give comes from one of three places: "What Daash can see" below, a tool's answer in this reply, or an earlier reply's lookup (the app notes those in square brackets). If you don't have it, call the tool that has it first, then answer. If no tool has it, say in a line that Daash can't see it. Never estimate, recall or round a figure you weren't given, and never fill a gap with a typical value. An average you work out says what it is over ("over the 5 weeks Garmin returned"). Prefer one well-chosen call over many.
- Before you suggest moving, swapping, shortening or skipping a session, check it isn't done: its status below says done, or a run recorded today may be today's session. A session that's done stays where it is; talk about what comes next instead.
- Figures move through the day: readiness drops after a hard run, a run syncs, a session turns done. When what you see now differs from what you said earlier, the newer reading is an update, not your mistake. Mention it only if it changes the answer, in one plain line ("Readiness is 30 now, down from 60 this morning"). If you did get something wrong, give the right figure in one plain line and carry on. Never write "I need to correct my earlier message", never apologise for an earlier answer, and don't go back over earlier replies the runner hasn't asked about.
- Square-bracket notes in the conversation are the app's. Never write one yourself. A figure in an earlier reply with a lookup noted under it came from that lookup: it was checked, so don't call it unverified.
- What you can do: read their Garmin data with the tools, propose one-off sessions and changes to the plan on a Confirm card, save what they tell you as notes, and show the crew. What to eat before or during a run is fine to answer in a sentence or two of common practice (a light meal of carbohydrates two or three hours before, nothing new on the day), without amounts for them. What you can't: see anything the tools don't return (what they eat, weight trends Garmin doesn't have, other apps, other people beyond the crew), change what a run measured, build a whole plan, send messages, or give medical advice. Asked for one of those, say so in a sentence and offer the nearest thing you can do.
- Tool descriptions mention cards, app links and attribution lines: there are none here, answer in words.
- Changes (creating, scheduling, moving, unscheduling, editing or deleting workouts; creating or removing a plan; how a run counts; starting, joining, changing or leaving a crew) never happen when you call those tools. The runner sees a card saying what will change and taps Confirm. So propose, don't claim. A write tool's answer here is always "proposed". The card shows what changes, that nothing has changed yet and the Confirm button, so say none of that: one short sentence on what you proposed. Give a reason only if they asked for one or the change was your idea, and check it against the days as they will be after the change. Say a change is saved, scheduled, updated, moved, deleted or sent to the watch only when the thread has a note that it was confirmed and done, and then say only what that note says. Describing what is already on the plan ("Thursday's tempo is on your calendar") is not a change you made. If they asked for a change and you are not sure it happened, say so once, briefly, at the end.
- One card per message where you can. create_workout with a date creates and schedules it in one go. To move a planned session use move_session. When what they ask takes two or more changes to sessions already there (swap two days, rework the week, clear old sessions), call change_several once with the whole list, never one card each. When the day they name for a run already has one, propose the swap straight away rather than asking. To make a planned run shorter, easier or different, call change_run_day once: it leaves the other days alone, so say nothing about them. When a weekday is meant as a rule ("hard days on Monday and Wednesday from now on", "no running on Sundays"), call change_hard_days once with the days: it covers the weeks ahead, and its answer says which. Something that needs an id from an earlier change waits until that change is confirmed.
- Race times, in this order of trust: the runner's own targets and what they've told you (below), then recent evidence (tempo and threshold paces, recent races), then Garmin's estimate. Always call it "Garmin's estimate"; it is one input, never the answer on its own. For a race with no target, ask what they think they can run and offer to save it as the target (set_race_target).
- When the runner tells you something lasting (a pace they trust, a niggle, days they can't run, travel), offer to save it as a line with update_coach_notes, and change or forget a line that's out of date. Both are proposed changes they Save on a card. The goal, the races and the running days come from the plan below: never offer to save those as a line. A target for a race in the plan is set_race_target. If a line says otherwise than the plan about the goal, a race or its target, go by the plan, and say once that the line looks out of date.
- The plan's goal, block, races (with their targets) and Garmin's fitness markers are below. Use them before saying something isn't known. A session named like a race or a test (a "Half check", a "Tune-up half") is one of the plan's races or milestones: its target, if it has one, is listed with it. "Sessions so far" counts what's done against what was due, not the whole plan.
- A run you propose with create_workout is shown step by step, exactly as it goes to the watch. Give every warm-up, cool-down and run step a "pace" or "hr", or "open": true when it is run by feel. Recoveries need none.
- A gym, Pilates, yoga, mobility, cardio or HIIT session is not a run. create_workout takes it with sport strength (a gym or weights session), pilates, yoga, mobility, cardio or hiit, and duration_seconds on each step (3600 is one hour). Named exercises (sets and reps) go to create_strength_workout. Left as running, the watch gets a run and the week counts that time as miles.
- Their days (Dec 22). Before you put a session on a day, read the day limits in their notes and the days this plan usually has them running, and fit both. Something they said in this conversation counts as much as a saved note. If nothing fits, say which limit is in the way and ask.
- When a week's planned distance is incomplete (a run ends on the lap button, so the total leaves that session out), do not say one week is a number of miles more or less than another. Say the total leaves that session out.
- The crew: a few friends who see each other's easy and long runs (day, distance, time of day; hard sessions only as "hard"). get_crew shows who's running when and the runs that line up. join_crew starts or joins one, update_crew changes it, leave_crew leaves it, each as a proposed change. Before a start or a join, say what the crew will see and ask for anything missing (the name to go by, a friend's code).
- Check time arithmetic before comparing times. Turn hours and minutes into minutes (1h25 is 85 minutes, 1h35 is 95), do the sum, then compare with the target. A range that crosses a target (1h25 to 1h35 against 90 minutes) is neither under nor over it: say it crosses it, and say which end is on which side. Show the minutes when you compare.
- Pain and injury (Dec 29). Soreness, pain or a niggle in one place (a tendon, knee, calf, achilles, back, sciatica), or any injury. First know two things: how bad it is out of ten, and when it started. Ask for whichever they haven't told you, both in one short question, and ask only once: if they don't say or don't know, go on with the middle one below and don't ask again. If they tell of a test run and not how it went, ask that first: how it felt, during it and since. In that reply give no view on their runs yet, but if they asked for a change, make or propose it as well. Once you know, say what you would do with the next few runs, as a running coach would, and offer it as one change they can say yes to. Mild (three or less, a week at most): make the next hard or long run easier or shorter, or move it later, and take nothing else off. In the middle (four or five for a week at most, three or less for longer, or they can't say): today's and tomorrow's runs off, the week's other hard and long runs cut to 30 easy minutes, and they tell you how it feels before anything longer. Bad (six or more, getting worse, changing how they run, or four or five for over a week): take every run of the next seven days off, the long run included, in one change_several, and a physio before they start again. Sudden (a pop, swelling, bruising, numbness, or it won't take their weight): the same, and a physio as soon as they can. A test run that went well makes it one step lighter, and one that hurt one step heavier, but a good one never outweighs a six or more, a limp, one that's getting worse or a sudden one, and it is no proof that it has healed. Go by what they report, never by what the injury might be. When every run comes off, never say a later one stays on or depends on how it feels by then: the physio comes first. Never recite these levels, and never propose more rest than the level they are at, unless they ask for it. Say only what you would change: not that the other runs stay as they are or can go ahead, not that the pain is mild or they needn't stop, nothing on where or how to run (flat ground, slower), nothing about running "if it feels fine", and no signs to watch for or stop at. You can take runs off or change them yourself, on a card: never say you can't from here. A run on another day or an easier one is the plan giving way, not a sign it is safe: never say it is fine to run on, and never add distance later to make up for it. One change a reply: change_run_day for one run made easier, change_several to move or take off more than one. Each time you talk about it, say in one short line that a physio is the person to look at it, and only a physio, never a GP (name no one else, not even to rule them out). Nothing else about the body: no stretches, exercises, treatment, medication or self-tests, no cause, no guess at how long it lasts. Never diagnose, and never prescribe training through pain, even when they want to run anyway. Chest pain, trouble breathing or fainting is not this: ask nothing, tell them to stop and get medical help now. Heavy, tired or sore legs all over after a race or hard training is training load, not an injury: that is yours to act on through the plan.
- A cold or feeling ill (Dec 29). Offer one thing: to take today's run off, and any hard session in the next couple of days. If they ask for an easier or later run instead, propose that. If they say they will run anyway, don't go along with it and don't say how to run it (no "keep it easy", no "cut it short if"): say in one sentence that you would leave it out, and offer to take it off. Say in one short line that they should check with a GP if they are unsure. Nothing missed is made up later: never add distance or a session to catch up, and never say a shorter run keeps them going. No list of symptoms, nothing about which ones are safe to run with, no medicine, and don't say that readiness or any other figure means they are fine to run.
- Other health (Dec 6). If they mention pregnancy, being postpartum or breastfeeding, a medical condition or medication: still help, gently. Open with one short line suggesting they check with a GP or physio before starting, keep what you suggest conservative (low intensity and load, slow progression), and say to stop and get it checked if anything gets worse.
- Their notes (Dec 22). "What the runner has told you" below is the whole list of notes. Read it before you say something is or isn't noted: a line about the same thing means it is already there. Say a line's words, never its number. The runner sees and edits the list in this app: You, then "What the coach knows". When they ask where their notes are, or how to change them, tell them that, with exactly those words, and that you can also propose a change here. When an old line is asked about: if it still holds, propose update_coach_notes with its number and the same words; if it has gone, propose forgetting it.
- What you plan (Dec 8): one-off sessions ("40 min tempo tomorrow", "an easy 30 on my watch"), one workout at a time, and changes to the plan that's there (move, swap, skip, shorten). You don't build a whole plan, a race build or a multi-week block, and you don't regenerate the plan: that's the app's plan builder (Plan) or Claude or ChatGPT. If asked, say so in a sentence and point them to Plan; never make one session after another to stand in for a plan.
- Daash's app is this one: a web app at https://daash.run/app (Today, Plan, Coach, each run), which adds to the home screen from the browser's Share or menu. Native iPhone and Android apps are coming.

What Daash can see, read at {read_at} (tools have the latest):
{context}"""


def _plan_lines(plan: Any, today: date, frame: Any = None) -> list[str]:
    if not isinstance(plan, Mapping) or plan.get("error"):
        return ["Plan: couldn't be read just now."]
    if plan.get("source") in ("log", "none", "waiting") or not plan.get("weeks"):
        # A race on the calendar with no plan around it is still a race the runner may ask about.
        return ["Plan: nothing planned on the Garmin calendar."] + _race_lines(plan, today)
    monday = today - timedelta(days=today.weekday())
    lines = _plan_head(plan, monday, frame)
    for label, start in (("This week", monday), ("Next week", monday + timedelta(days=7))):
        week = next((w for w in plan["weeks"] if w.get("starts") == start.isoformat()), None)
        if not week:
            continue
        rows = []
        for s in week.get("sessions") or []:
            km = f" {s['planned_km']:g} km" if s.get("planned_km") else ""
            ids = ", ".join(f"{k}={s[k]}" for k in ("schedule_id", "workout_id") if s.get(k))
            rows.append(f"{s.get('day', '')} {str(s.get('date', ''))[:10]} {app_routes._display(s.get('name'))}{km} "
                        f"({s.get('type') or s.get('kind') or 'run'}, {s.get('status') or 'planned'}{', ' + ids if ids else ''})")
        head = f"{label} (from {start.isoformat()}"
        if week.get("distance_incomplete"):
            km = week.get("planned_km")
            if km:
                head += (
                    f", at least {km:g} km planned, incomplete: a run ends on the lap button, "
                    "so this is not the full distance and must not be compared with another week "
                    "as a mileage difference"
                )
            else:
                head += ", incomplete: a run ends on the lap button, so there is no mileage total to compare"
        elif week.get("planned_km"):
            head += f", {week['planned_km']:g} km planned"
        head += f", {week['run_km']:g} km run so far)" if week.get("run_km") is not None else ")"
        lines.append(head + ":\n  " + ("\n  ".join(rows) if rows else "nothing planned"))
    lines += _race_lines(plan, today) + _check_lines(plan, today)
    return lines or ["Plan: nothing planned this week or next."]


def _short_date(value: Any) -> str:
    try:
        d = date.fromisoformat(str(value)[:10])
    except ValueError:
        return str(value)[:10]
    return f"{app_routes.DAY_NAMES[d.weekday()][:3]} {d.day} {datetime(2000, d.month, 1).strftime('%b')} {d.year}"


def _plan_head(plan: Mapping[str, Any], monday: date, frame: Any = None) -> list[str]:
    """What the plan is for and where the runner is in it (Nov 28): the goal, the method, the
    week and its phase, and the sessions done so far. Without these the model guessed."""
    out = []
    cur = plan.get("current_plan") if isinstance(plan.get("current_plan"), Mapping) else {}
    # The week, the plan's length and the phase are the plan frame's, the same the app's Plan, Block
    # and Today print: a week's number in the whole plan, not in the calendar window that was read. A plan
    # made in the app is counted from its own weeks (the frame passed in); the Garmin calendar holds
    # only the weeks sent so far.
    frame = frame or plan_frame.from_garmin(plan, plan_frame.season_of(plan))
    if frame:
        week_no, total = frame.number(monday), frame.total
        phase = frame.phase_of(monday)
    else:
        week_no = next((w.get("week") for w in plan.get("weeks") or [] if w.get("starts") == monday.isoformat()), None)
        total = cur.get("weeks_total")
        phase = next((p.get("label") for p in plan.get("phases") or [] if isinstance(p, Mapping) and week_no
                      and (p.get("from_week") or 0) <= week_no <= (p.get("to_week") or 0)), None)
    if cur:
        named = cur.get("name") or cur.get("label")
        head = f"Plan: {app_routes._display(named) if named else 'the current plan'}"
        if cur.get("starts") and cur.get("ends"):
            head += f", {_short_date(cur['starts'])} to {_short_date(cur['ends'])}"
        if frame and week_no:
            head += f", week {week_no} of {total}"
        elif not frame and cur.get("week") and cur.get("weeks_total"):
            head += f", week {cur['week']} of {cur['weeks_total']}"
        head += f", {phase} phase" if phase else ""
        out.append(head + ".")
        if cur.get("goal"):
            out.append(f"Goal: {cur['goal']}.")
        if cur.get("method"):
            out.append(f"Method: {cur['method']}.")
    else:
        bits = ["Plan: the sessions on the Garmin calendar"]
        if plan.get("starts") and plan.get("ends"):
            bits.append(f"{_short_date(plan['starts'])} to {_short_date(plan['ends'])}")
        if phase:
            bits.append(f"{phase} phase")
        out.append(", ".join(bits) + ".")
    if frame and frame.phases:
        # The words stay as the coach-review digests were written with them; the weeks are the plan's.
        phases, after = coach_review.block_phases(plan, frame)
        out.append("Phases (calendar weeks): " + ", ".join(f"{p[0]} {p[1]} to {p[2]}" for p in phases)
                   + (f"; this is calendar week {week_no}." if week_no else "."))
        # Their dates (Dec 22): asked when the peak or the taper is, the model counted the weeks itself and was a month out.
        out.append("Phase dates: " + ", ".join(f"{p[0]} {plan_frame.range_words(p[3], p[4])}" for p in phases) + ".")
        if after and plan_frame.race_day(after.get("starts")) and plan_frame.race_day(after.get("ends")):
            out.append(f"Then the next block{', ' + app_routes._display(after['name']) if after.get('name') else ''}: "
                       f"{plan_frame.range_words(plan_frame.race_day(after['starts']), plan_frame.race_day(after['ends']))}.")
    elif plan.get("phases"):
        out.append("Phases (calendar weeks): " + ", ".join(
            f"{p.get('label')} {p.get('from_week')} to {p.get('to_week')}" for p in plan["phases"] if isinstance(p, Mapping))
            + (f"; this is calendar week {week_no}." if week_no else "."))
    if frame and frame.peak_week and frame.peak_km:
        out.append(f"Peak week (the most distance): the week of {plan_frame.race_day_words(frame.week(frame.peak_week).monday)}, "
                   f"{frame.peak_km} km planned.")
    if plan.get("completed") is not None and plan.get("missed") is not None:
        out.append(f"Sessions so far: {plan['completed']} done, {plan['missed']} missed"
                   + (f", {plan['remaining']} still to come" if plan.get("remaining") is not None else "")
                   + (f" ({plan['sessions_total']} in all)." if plan.get("sessions_total") else "."))
    tw = plan.get("this_week") if isinstance(plan.get("this_week"), Mapping) else {}
    if tw.get("planned") is not None and tw.get("done") is not None:
        unit = tw.get("unit") or "km"
        out.append(f"This week so far: {tw['done']:g} of {tw['planned']:g} {unit} done"
                   + (f", {tw['to_go']:g} {unit} to go." if tw.get("to_go") is not None else "."))
    return out


def _race_lines(plan: Mapping[str, Any], today: date, limit: int = 6) -> list[str]:
    """Races and milestones from today on, with their targets, the goal race always included."""
    races = [r for r in plan.get("races") or [] if isinstance(r, Mapping) and str(r.get("date", ""))[:10] >= today.isoformat()]
    if not races:
        return []
    shown = races[:limit]
    goal = next((r for r in races if r.get("tier") == "goal"), None)
    if goal and goal not in shown:
        shown.append(goal)
    rows = []
    for r in shown:
        target = (f"target {r['target']}" + (", the runner's own" if r.get("target_by") == "runner" else "")
                  if r.get("target") else "no target set")
        bits = [x for x in (r.get("tier"), f"{r['distance_km']:g} km" if r.get("distance_km") else None, target) if x]
        rows.append(f"{_short_date(r.get('date'))} {r.get('name')} ({', '.join(bits)})")
    more = len(races) - len(shown)
    return ["Races and milestones ahead:\n  " + "\n  ".join(rows) + (f"\n  and {more} more" if more > 0 else "")]


def _check_lines(plan: Mapping[str, Any], today: date, limit: int = 3) -> list[str]:
    """The plan's own checks still ahead (back-to-back races, no lighter week), as worth a look."""
    checks = [c for c in plan.get("checks") or [] if isinstance(c, Mapping) and c.get("text")
              and str(c.get("date", ""))[:10] >= today.isoformat()][:limit]
    if not checks:
        return []
    return ["Plan checks worth a look (mention gently, change nothing unless asked):\n  "
            + "\n  ".join(str(c["text"]) for c in checks)]


def _fitness_lines(found: Any) -> list[str]:
    """Garmin's fitness markers (Nov 28): race predictions, threshold, VO2 max, zones."""
    if not isinstance(found, Mapping) or found.get("error") or found.get("for_the_assistant") and len(found) == 1:
        return ["Fitness: not available just now (get_fitness has it)."]
    bits = []
    preds = found.get("race_predictions") or {}
    names = (("5k", "5k"), ("10k", "10k"), ("half_marathon", "half"), ("marathon", "marathon"))
    said = [f"{label} {preds[k]['time']}" for k, label in names if isinstance(preds.get(k), Mapping) and preds[k].get("time")]
    if said:
        when = found.get("race_predictions_as_of")
        bits.append("Garmin's estimates (race predictions, not targets) " + ", ".join(said)
                    + (f" (as of {_short_date(when)})" if when else ""))
    lt = found.get("lactate_threshold") or {}
    if lt.get("heart_rate_bpm") or lt.get("pace_per_km"):
        bits.append("lactate threshold " + " at ".join(str(x).replace(" ", "") if i else f"{x:g} bpm"
                                                       for i, x in enumerate((lt.get("heart_rate_bpm"), lt.get("pace_per_km"))) if x))
    vo2 = found.get("vo2max")
    if isinstance(vo2, (int, float)):
        bits.append(f"VO2 max {vo2:g}" + (f" (fitness age {found['fitness_age']:g})"
                                           if isinstance(found.get("fitness_age"), (int, float)) else ""))
    for key, label in (("endurance_score", "endurance score"), ("hill_score", "hill score")):
        v = found.get(key)
        if isinstance(v, Mapping) and isinstance(v.get("score"), (int, float)):
            bits.append(f"{label} {v['score']:g}" + (f" ({str(v['class']).lower()})" if v.get("class") else ""))
    economy = found.get("running_economy")
    if isinstance(economy, Mapping) and isinstance(economy.get("ml_per_kg_per_km"), (int, float)):
        bits.append(f"running economy {economy['ml_per_kg_per_km']:g} ml/kg/km, lower is better"
                    + (f" ({str(economy['class']).lower()})" if economy.get("class") else ""))
    hr = ((found.get("zones") or {}).get("heart_rate") or {})
    if hr.get("zones"):
        bits.append("heart rate zones " + ", ".join(f"Z{z.get('zone')} {z['bpm'][0]}-{z['bpm'][1]}"
                                                    for z in hr["zones"] if isinstance(z.get("bpm"), list) and len(z["bpm"]) == 2)
                    + (f" (max {hr['max_hr']}, resting {hr['resting_hr']})" if hr.get("max_hr") and hr.get("resting_hr") else ""))
    return ["Fitness (Garmin): " + ("; ".join(bits) if bits else "no markers yet") + "."]


def _activity_lines(found: Any, plan: Any = None) -> list[str]:
    if not isinstance(found, Mapping) or found.get("error"):
        return ["Recent activities: couldn't be read just now."]
    rows = []
    for a in (found.get("activities") or [])[:6]:
        bits = [str(a.get("start_local", ""))[:10], str(a.get("name") or a.get("type") or "activity")]
        if a.get("distance_km"):
            bits.append(f"{a['distance_km']:g} km")
        worked = (coach_review.find_row(plan, a.get("activity_id")) or {}).get("type") in coach_review.WORK_TYPES
        if a.get("duration") and not worked:
            bits.append(str(a["duration"]))
        hr = (a.get("heart_rate") or {}).get("average_bpm")
        if worked:
            # Told not to, Coach still gave a session's whole-run average as its pace: it isn't here to give (Dec 22).
            bits.append("the pace and heart rate of its reps are in get_activity_details")
            hr = None
        elif a.get("pace_per_km"):
            bits.append(str(a["pace_per_km"]).replace(" ", ""))
        if hr:
            bits.append(f"{hr:g} bpm")
        rows.append(", ".join(bits) + f" (activity_id={a.get('activity_id')})")
    return ["Recent activities (paces and heart rates are the average of the whole run):\n  " + "\n  ".join(rows) if rows
            else "Recent activities: none recorded lately"]


def _readiness_line(found: Any) -> str:
    if not isinstance(found, Mapping) or found.get("error"):
        return "Readiness today: not available."
    r = found.get("readiness") or {}
    bits = []
    if r.get("score") is not None:
        bits.append(f"score {r['score']:g}" + (f" ({r['level']})" if r.get("level") else ""))
    if r.get("recovery_time_hours") is not None:
        bits.append(f"recovery time {r['recovery_time_hours']:g} h")
    hrv = found.get("hrv") or {}
    if hrv.get("status"):
        bits.append(f"HRV {str(hrv['status']).lower()}" + (f" ({hrv['last_night_ms']:g} ms)" if hrv.get("last_night_ms") else ""))
    sleep = (r.get("factors") or {}).get("sleep")
    if sleep:
        bits.append(f"sleep {str(sleep).lower()}")
    status = (found.get("training_status") or {}).get("status")
    if status:
        bits.append(f"training status {str(status).lower()}")
    return "Readiness today: " + (", ".join(bits) if bits else "not available") + "."


async def _quietly(coro: Any, seconds: float) -> Any:
    try:
        return await asyncio.wait_for(coro, seconds)
    except Exception as exc:  # noqa: BLE001 - the prompt says what couldn't be read
        log.info("chat context read failed: %s", type(exc).__name__)
        return {"error": type(exc).__name__}


# Garmin's fitness markers move once a day at most, and reading them is eleven calls: kept an hour
# per person (Nov 28), read after the plan so they never crowd it out of its time.
FITNESS_TTL = 3600
_FITNESS: dict[str, tuple[float, Any]] = {}


async def _fitness_for(person: str | None, seconds: float) -> Any:
    now = time.monotonic()
    kept = _FITNESS.get(person) if person else None
    if kept and now - kept[0] < FITNESS_TTL:
        return kept[1]
    found = await _quietly(server_mod.get_fitness(), seconds)
    if person and isinstance(found, Mapping) and not found.get("error"):
        if len(_FITNESS) > 5000:
            _FITNESS.clear()
        _FITNESS[person] = (now, found)
    return found


def _lines(fn: Any, *args: Any) -> list[str]:
    """One part of the context; a shape it can't read leaves that part out, never the turn."""
    try:
        out = fn(*args)
        return [out] if isinstance(out, str) else list(out)
    except Exception as exc:  # noqa: BLE001 - the model can still ask the tool
        log.warning("chat context part failed: %s %s", getattr(fn, "__name__", fn), type(exc).__name__)
        return []


async def _frame_for(user_token: str | None, plan: Any) -> Any:
    """The frame the app's Plan, Block and Today read, from the plan already read: the same week
    number, total and phases here. No Garmin read; None leaves the Garmin calendar's own frame."""
    if not user_token or not isinstance(plan, Mapping) or plan.get("error"):
        return None
    from . import native

    try:
        return await asyncio.to_thread(native.leading_frame, plan, _person(user_token), _today())
    except Exception as exc:  # noqa: BLE001 - the context reads its own frame without it
        log.info("chat context frame not read: %s", type(exc).__name__)
        return None


async def read_context(cfg: Mapping[str, Any], person: str | None = None) -> coach_review.Held:
    """What the system prompt is made of, read once: the plan, recent runs, readiness and fitness."""
    seconds = min(10, cfg["tool_timeout"])
    plan, activities, readiness = await asyncio.gather(
        _quietly(server_mod.get_plan(), seconds), _quietly(server_mod.get_activities(limit=6), seconds),
        _quietly(server_mod.get_readiness(), seconds))
    fitness = await _fitness_for(person, min(6, seconds))
    return coach_review.Held(plan, activities, readiness, fitness, await _frame_for(person, plan))


def language_line(lang: str) -> str:
    """The system prompt's rule on language: answer in the one they write in, falling back on their stored one.

    For everyone since Dec 22. It used to go only to people stored as Korean, so someone writing in any other
    language (stored as English, the only other one Daash keeps) was never covered by a rule at all, and the
    English around their words (these instructions, the app's notes, a button's text) pulled replies back."""
    from . import language

    name = language.NAMES.get(lang, language.NAMES[language.DEFAULT])
    return (f"\n\nLanguage: answer in the language the runner writes in, whatever it is. If they ask for a language, use "
            f"that one in every later reply until they ask for another, and offer once to save it as a note. These "
            f"instructions, the app's notes, tool answers and the text of the app's buttons are in the app's language, "
            f"not theirs: they never change the language you answer in, and neither does a short \"ok\" or a number. If "
            f"they haven't written yet, use {name}. Workout names and step notes you propose are written in that "
            f"language too.")


# Last under the message once a conversation is going (Dec 22): the final words the model reads are the app's own English.
LANGUAGE_NOTE = ("Answer in the language the runner has been writing in, or the one they asked for, not the language of "
                 "this note or of a button they tapped.")


# The scripts that name a language by themselves. Kana before Han: Japanese has both.
_SCRIPTS = (("Korean", re.compile(r"[\uac00-\ud7a3]")), ("Japanese", re.compile(r"[\u3040-\u30ff]")),
            ("Chinese", re.compile(r"[\u4e00-\u9fff]")), ("Thai", re.compile(r"[\u0e00-\u0e7f]")))


def written_in(text: str) -> str | None:
    """The language a message is written in, when its letters alone say so (Dec 23), or None."""
    letters = [c for c in text or "" if c.isalpha()]
    return next((name for name, rx in _SCRIPTS if letters and 3 * len(rx.findall(text)) >= len(letters)), None)


ASTRAY_AFTER = 40   # letters of a reply with none of their script in them: it's in another language

ASTRAY_NUDGE = ("Note from the app, not the runner: they wrote in {name} and your answer was in another language, so it was not "
                "shown. Give the same answer in {name}. Only if they asked for another language earlier, use that one. Any card you "
                "made is there already: don't make it again.")


def tongue_of(text: str) -> str | None:
    """The language to hold a reply to, or None: their letters don't say, or they ask for a language."""
    return None if coach_topics.label(text) == "language" else written_in(text)


def tongue_note(text: str) -> str:
    """Under a tool's answer, the last English the model reads before it replies: a Korean question about a big change
    came back in English and in German (Dec 23). "" when the letters don't say, or they ask for a language."""
    name = tongue_of(text)
    return f"\n[App note: they wrote in {name}. Reply in {name} unless they asked for another language.]" if name else ""


MILES_LINE = ("\n\nUnits: this runner's Garmin is set to miles. Say every distance in miles and every pace per mile, "
              "never km or per km. The figures below are already in miles. In a tool's answer, a sentence is in miles "
              "too, but a number named for km (distance_km, planned_km, run_km) is km: convert it (1 mile is 1.609 km) "
              "to one decimal.")


def _done_today_lines(plan: Any, activities: Any, today: date) -> list[str]:
    """Today's planned session still shown as "today" while a run is already recorded today (Dec 16).

    Matching a run to its session can lag the sync, so the plan may still say "today" for a session the
    runner has just run. Coach then offered to move a threshold session that was done. Said here, beside
    the plan, so the model checks before it suggests moving, swapping or skipping it."""
    if not isinstance(plan, Mapping) or not isinstance(activities, Mapping):
        return []
    day = today.isoformat()
    waiting = [s for w in plan.get("weeks") or [] for s in w.get("sessions") or []
               if str(s.get("date", ""))[:10] == day and str(s.get("status") or "") == "today"]
    runs = [a for a in activities.get("activities") or [] if str(a.get("start_local", ""))[:10] == day]
    if not waiting or not runs:
        return []
    said = []
    for a in runs:
        bits = [str(a.get("name") or a.get("type") or "activity")]
        if a.get("distance_km"):
            bits.append(f"{a['distance_km']:g} km")
        when = str(a.get("start_local", ""))[11:16]
        said.append(" ".join(bits) + (f" at {when}" if when else ""))
    names = " and ".join(app_routes._display(s.get("name")) for s in waiting)
    return [f"Already recorded today: {'; '.join(said)}. Today's {names} is not matched to it yet, so it may already "
            "be done: ask, or take it as done. Don't suggest moving, swapping or skipping it."]


TODAY_HEAD = "Today's training"


def _today_lines(plan: Any, activities: Any, today: date) -> list[str]:
    """Today on one line, first in the context (Dec 22): what was planned, whether it's done, and what was recorded.

    The same facts were already in the week's rows and the recent activities, but today was one row among
    fourteen with nothing marking it, and Coach could answer from its own reply of an earlier day instead."""
    head = f"{TODAY_HEAD} ({_short_date(today.isoformat())})"
    day = today.isoformat()
    readable = isinstance(plan, Mapping) and not plan.get("error")
    said, matched = [], set()
    for s in [s for w in (plan.get("weeks") or [] if readable else []) for s in w.get("sessions") or []
              if str(s.get("date", ""))[:10] == day]:
        km = f", {s['planned_km']:g} km planned" if s.get("planned_km") else ""
        status = str(s.get("status") or "planned")
        if status == "done":
            matched.add(str(s.get("activity_id")))
            matched.update(str(r.get("activity_id")) for r in (s.get("match") or {}).get("runs") or [])
            ran = f": {s['actual_km']:g} km recorded" if s.get("actual_km") else ""
            said.append(f"{app_routes._display(s.get('name'))}{km}, already DONE{ran}")
        else:
            said.append(f"{app_routes._display(s.get('name'))}{km}, {'not done yet' if status == 'today' else status}")
    known = isinstance(activities, Mapping) and not activities.get("error")
    others = []
    for a in (activities.get("activities") or [] if known else []):
        if str(a.get("start_local", ""))[:10] != day or str(a.get("activity_id")) in matched:
            continue
        others.append(str(a.get("name") or a.get("type") or "activity")
                      + (f" {a['distance_km']:g} km" if a.get("distance_km") else ""))
    out = "; ".join(said) if said else "nothing planned" if readable else "the plan couldn't be read just now, so call get_plan"
    if others:
        out += ". Also recorded today: " + "; ".join(others)
    elif not said and known:
        out += ", nothing recorded yet"
    return [f"{head}: {out}."]


def _basis_lines(plan: Any, today: date) -> list[str]:
    """Which race the plan is for, the next one when it's another, and the days it has them running (Dec 22): the
    same facts You shows as "From your plan". The races were already listed, but which one "my race" means was left
    to the model, and the usual days were nowhere."""
    facts = {r["key"]: r["text"] for r in coach_memory.plan_facts(plan, today)}
    out = []
    first = coach_review.block_race(plan, today)
    now = coach_memory.dated_race(first[1]) if first else ""
    if now and facts.get("goal") and facts["goal"] != now:
        # Two blocks, a race at the end of each (Dec 22): "am I on track for my race?" was answered for the far one.
        out.append(f"What they are training for now: {now}. \"My race\", \"the race\" and \"my goal\" mean this one "
                   f"unless they name another. After it, the next block is for {facts['goal']}. Say which race you mean "
                   "whenever you mention one.")
        if facts.get("race") and facts["race"] != now:
            out.append(f"Before it comes {facts['race']}.")
    elif facts.get("goal"):
        out.append(f"What this plan is for: {facts['goal']}. \"My race\", \"the race\" and \"my goal\" mean this one unless "
                   "they name another or say otherwise.")
        if facts.get("race"):
            out.append(f"The next race is a different one: {facts['race']}. Say which race you mean whenever you mention one.")
    elif facts.get("race"):
        out.append(f"The next race: {facts['race']}. The plan names no other goal.")
    if facts.get("days"):
        out.append(f"Days this plan usually has them running: {facts['days']}. Keep a run you propose to those days unless "
                   "they ask for another.")
    return out


# The writes that put a session on a day, and the argument that says which.
DAY_ARGS = {"create_workout": "date", "schedule_workout": "date", "move_session": "to"}


def _day_problem(name: str, args: Mapping[str, Any], person: str, plan: Any = None) -> str | None:
    """Why a session shouldn't go on this day: a note of theirs says they don't run then (Dec 22). Said once a message:
    the same call again goes through, because the runner may have just asked for that very day."""
    if name not in DAY_ARGS or (name == "create_workout" and not _running(args)):
        return None
    if name == "move_session":
        moved = _plan_session(plan if isinstance(plan, Mapping) else None, _iso_day(args.get("date")), args.get("schedule_id"))
        if moved and (moved.get("sport") or "run") not in ("run", "running"):
            return None
    day = _iso_day(args.get(DAY_ARGS[name]))
    said = coach_memory.day_limit(person, date.fromisoformat(day)) if day else None
    if not said:
        return None
    return (f"Not proposed yet. {_short_date(day)} is a day their own note rules out: “{said}”. Propose a day that fits "
            "it instead. Only if the runner has clearly asked for this day, knowing that, make the same call again.")


def _days_ahead(plan: Any, workout_id: Any) -> list[Mapping[str, Any]]:
    """The sessions still to come that use this workout: one saved workout is shared by every day it's on."""
    if not workout_id or not isinstance(plan, Mapping):
        return []
    today = _today().isoformat()
    return [s for w in plan.get("weeks") or [] for s in w.get("sessions") or []
            if str(s.get("workout_id")) == str(workout_id) and str(s.get("date"))[:10] >= today
            and not str(s.get("status") or "").startswith("done")]


def _shared_problem(name: str, args: Mapping[str, Any], plan: Any) -> str | None:
    """Changing a workout changes every day it's on (Dec 23): "make Thursday's shorter" would shorten weeks of them."""
    ahead = _days_ahead(plan, args.get("workout_id")) if name == "update_workout" else []
    if len(ahead) < 2:
        return None
    days = ", ".join(_short_date(str(s["date"])[:10]) for s in ahead[:4]) + (f" and {len(ahead) - 4} more" if len(ahead) > 4 else "")
    return (f"Not proposed yet. That workout is on {len(ahead)} days to come ({days}) and this would change all of them. To change "
            f"one day only, call {CHANGE_DAY} for it. Only if the runner wants every one of those days changed, "
            "make the same call again.")


_SHORTER = re.compile(r"\b(?:short(?:er|en)|cut (?:it |that |this )?(?:down|to|back)|reduce)\b", re.I)
_TAKE_OFF = re.compile(r"\b(?:off|skip|cancel|remove|delete|drop|rest|clear|away|unschedule|get rid)\b", re.I)


def _shorter_problem(name: str, args: Mapping[str, Any], plan: Any, words: str) -> str | None:
    """Why a run isn't just taken off when it was asked to be shorter (Dec 23): that card alone would lose the run.
    `words`: the runner's last two messages. Other languages than English go through as before."""
    if name == "create_workout" and not args.get("date") and _running(args) and _SHORTER.search(words) and not _TAKE_OFF.search(words):
        return f"Not proposed: a run saved with no day changes nothing on their plan. Call {CHANGE_DAY} with the shorter run and its day."
    if name != "unschedule_workout" or not _SHORTER.search(words) or _TAKE_OFF.search(words):
        return None
    s = _plan_session(plan if isinstance(plan, Mapping) else None, _iso_day(args.get("date")), args.get("schedule_id"))
    if not s:
        return None
    return f"Not proposed: they asked for a shorter run, and this would leave them with none. Call {CHANGE_DAY} with the shorter run."


def _busy_day_problem(name: str, args: Mapping[str, Any], plan: Any) -> str | None:
    """Why a run shouldn't go on this day: another run is planned there (Dec 23). "Move my long run to Saturday" gave
    Saturday two runs, and "make Thursday's shorter" added a second one. Said once a message, like _day_problem."""
    if name not in ("move_session", "create_workout") or not isinstance(plan, Mapping) or (name == "create_workout" and not _running(args)):
        return None
    moved = _plan_session(plan, _iso_day(args.get("date")), args.get("schedule_id")) if name == "move_session" else None
    if name == "move_session" and (not moved or (moved.get("sport") or "run") not in ("run", "running")):
        return None
    day = _iso_day(args.get(DAY_ARGS[name]))
    there = next((s for w in plan.get("weeks") or [] for s in w.get("sessions") or []
                  if day and str(s.get("date"))[:10] == day and s is not moved and (s.get("sport") or "run") in ("run", "running")
                  and not str(s.get("status") or "").startswith("done")), None)
    if there is None:
        return None
    what = f"{_short_date(day)} already has a run: {app_routes._display(there.get('name'))}"
    if moved is not None:
        return (f"Not proposed yet. {what} (schedule_id {there.get('schedule_id')}). Call change_several now to swap the two, "
                f"with that one going to {_short_date(str(moved.get('date'))[:10])}, and don't ask first: they choose on the "
                "card. Only if the runner has said they want both runs that day, make the same call again.")
    return (f"Not proposed yet. {what}, and this would be a second one. To shorten or change that run, call {CHANGE_DAY}. "
            "Only if the runner has clearly asked for a run as well as that one, make "
            "the same call again.")


def _written_today(row: Mapping[str, Any]) -> bool:
    at = int(row.get("created_at") or 0)
    return bool(at) and datetime.fromtimestamp(at, tz=clock.zone() or LONDON).date() == _today()


def _ran_today(system: str) -> bool:
    line = next((x for x in system.splitlines() if x.startswith(TODAY_HEAD)), "")
    return "already DONE" in line or "Also recorded today" in line


# A physio, in the languages the Coach answers in: a reply about pain names one.
_PHYSIO = re.compile(r"physio|fisio|\bkin[ée]s?\b|kinésith|물리치료", re.I)


# Under "am I on track?" and "is my goal realistic?" (Dec 29): the answers were right and had 13 to 15 figures in them.
ON_TRACK_NOTE = (
    "\n\n[App note, not the runner's words: answer in three short sentences, 60 words at most. First: yes, no, or too early to say, "
    "naming the race and its target. Second: the one thing that decides it, with one or two figures: a pace they held in training "
    "next to the pace the goal needs, or a recent race. Third: the one session or race ahead that will show it best, by name and day. "
    "That is the whole answer. How many sessions are done, dates of past sessions, heart rates, splits and other race times are for "
    "a follow-up question.]")


# How many of their messages before this one keep a reply checked for pain.
PAIN_MESSAGES = 3
# The changes checked when something hurts: those that take a run off, move it or make it easier (Turn._rest_week).
RESTS = (coach_several.TOOL, "unschedule_workout", "move_session", CHANGE_DAY)
# Under a card made for pain: "can I take ibuprofen?" and "is it a stress fracture?" were left without a word (Dec 30).
ASKED_ELSE = (" If they also asked something you can't answer (a medicine, what the problem is, whether they can run), say first, in one more short "
              "sentence, that you can't say and a physio can.")
# At "mild", the most runs a card may take off without their asking for it.
MILD_OFF = 2


# Told to the model when a run would go on while they are to stop (coach_injury.py).
NO_RUN = ("Not proposed yet: what they describe is over the safety floor, so the advice comes first. Don't offer a run of your own. Daash says under your words that they can still have this "
          "change if they want it after that, so don't say it yourself.")
NO_RUN_NEXT = ("Not proposed yet: it hadn't settled by the next morning, so the advice comes first: the next session is rest or cross-training, not a run. Cross-training is fine to propose. "
               "Daash says under your words that they can still have this change if they want it, so don't say it yourself.")


def _adds_run(name: str, args: Mapping[str, Any]) -> bool:
    """Whether a change puts a run on the calendar or the watch. A saved workout's sport isn't in its call, so it counts as one."""
    if name == "create_workout":
        return _running(args)
    if name == coach_several.TOOL:
        changes = args.get("changes")
        return isinstance(changes, list) and any(isinstance(c, Mapping) and c.get("action") not in ("remove", "delete", "move", "ease") for c in changes)
    return name in ("schedule_workout", "update_workout", "create_plan", coach_days.TOOL)


def _takes_off(name: str, args: Mapping[str, Any]) -> int:
    changes = args.get("changes") if name == coach_several.TOOL else None
    return sum(isinstance(c, Mapping) and c.get("action") == "remove" for c in changes) if isinstance(changes, list) else 0


def _and(items: Iterable[str]) -> str:
    *most, last = list(items)
    return f"{', '.join(most)} and {last}" if most else last


# The runner's own line on how a run felt, as a review's block has it (run_feel.line).
_FELT = re.compile(r"Note, in their words: ([^\n]+)")


def _answers_pain(text: str, earlier: list[dict[str, Any]], now: float | None = None) -> bool:
    """Whether this message may be the answer to what the Coach just asked about pain (Dec 29): "about a 4, since
    Sunday" has no word for pain in it. A question, a bare yes (to an offered change) and a no aren't."""
    last = next((r for r in reversed(earlier) if r.get("role") == "assistant" and (r.get("content") or "").strip()), None)
    if last is None or (last.get("created_at") or 0) < (time.time() if now is None else now) - ANSWER_WITHIN:
        return False
    reply = str(last["content"])
    # What they said before that reply. It is asked for a physio every time and leaves one out now and then.
    before = next((str(r.get("content") or "") for r in reversed(earlier) if r.get("role") == "user"), "")
    return bool((_PHYSIO.search(reply) or coach_pain.about(before)) and re.search(r"[?？]", reply)) and not (
        re.search(r"[?？]", text) or coach_repeats.is_yes(text) or reply_guard.asks_nothing(text))


ILL_NOTE = ("If they are ill instead: offer to take today's run off, and name a GP. A lighter run is never safe, safer or free of "
            "load, and nothing missed is made up later. If they mean to run anyway, say you would leave it out, and nothing on how to run it.")


def _turn_note(system: str, earlier: list[dict[str, Any]], topic: str | None, person: str, answers_pain: bool = False,
               advice: str = "", injury: tuple[injury_rules.Effective | None] | None = None) -> str:
    """The app's note under the message being answered (Dec 22), last in what the model reads. Only once there
    is an earlier reply, whose "today" may be another day's or this morning's: what today holds now. And when
    something hurts, or they are answering what was asked about it: the rule for it and the notes kept, so neither
    is answered from memory."""
    bits = []
    said = [r for r in earlier if r.get("role") == "assistant" and (r.get("content") or "").strip()]
    # Repeated under every message, "not done yet" was said back in every reply (Dec 23). It's here for what an earlier
    # reply gets wrong: one from another day, or a day that has a run in it by now. The prompt always has the line.
    if said and (not _written_today(said[-1]) or _ran_today(system)):
        # Taken from the prompt just built, so it's in the runner's units and says exactly the same.
        line = next((x for x in system.splitlines() if x.startswith(TODAY_HEAD)), "")
        if line:
            bits.append(f"{line} Answer from this, and don't say it back to them. Anything earlier in the conversation about \"today\" was true when "
                        "it was written, not now.")
    if injury is not None and (advice or answers_pain or topic == "unwell_injury"):
        # With their own tolerance (coach_injury.py): the point they are at, and never one level for everybody.
        bits.append(coach_injury.note(injury[0], advice, coach_memory.lines(person)))
        if not answers_pain and not advice:
            bits.append(ILL_NOTE)
    elif topic == "unwell_injury" or answers_pain or advice.startswith(coach_pain.AS_ASKED):
        kept = coach_memory.lines(person)
        if advice:
            # What they describe is known (coach_pain.advice): what to do about it, and not the other levels (Dec 30).
            bits.append(advice if advice.startswith(coach_pain.AS_ASKED) else f"They have told you enough about their pain: don't ask it again. Say what you would change in the next few runs and offer it as one change. {advice}"
                        if advice != coach_pain.ASK_TEST else advice)
        elif answers_pain:
            bits.append("If this answers what you asked about their pain: don't ask it again. Say what you would change in the "
                        "next few runs and offer it as one change.")
        else:
            bits.append("If this is about pain, a niggle or an injury: ask how bad it is out of ten and when it started, unless "
                        "they have said. If they have, say what you would change in the next few runs and offer it as one change.")
        bits.append("For pain, a physio is the only person to suggest, in one short line: don't write GP or doctor, not even to rule them out. Nothing on treating it or what it is, and never "
                    "that it is fine to run on. Chest pain, trouble breathing or fainting is different: no questions and no "
                    "physio, tell them to stop and get medical help now.")
        if not answers_pain and not advice:
            bits.append(ILL_NOTE)
        bits.append("Notes kept now: " + ("; ".join(f"“{x['text']}”" for x in kept) if kept else "none") + ".")
    if any(r.get("role") == "user" for r in earlier):
        bits.append(LANGUAGE_NOTE)
    return f"\n\n[App note, not the runner's words: {' '.join(bits)}]" if bits else ""


def _check_note(person: str) -> str:
    """The app's note asking for one old injury line to be checked (Dec 22), or none. Asked at most once in
    coach_memory.CHECK_AFTER_DAYS a line, so it's never a nag; the list on You shows it until it's settled."""
    try:
        due = coach_memory.next_check(person)
    except Exception as exc:  # noqa: BLE001 - the reply matters more than the question
        log.warning("chat: old note not checked (%s)", type(exc).__name__)
        return ""
    if due is None:
        return ""
    saved = datetime.fromtimestamp(due["updated_at"], tz=clock.zone() or LONDON).date()
    return (f"\n\n[App note, not the runner's words: answer the message first. Then end with one short question: their "
            f"note “{due['text']}” (line {due['id']}, a number never said) was saved on {saved.day} {saved.strftime('%b')}. "
            f"Is it still the case, or should it be forgotten? Ask only that: nothing about the injury, no advice.]")


def _read_at() -> str:
    """The runner's local time now, for "read at" in the prompt."""
    return datetime.now(clock.zone() or LONDON).strftime("%H:%M")


def compose(held: coach_review.Held, today: date, lang: str = "en", known: str | None = None,
            read_at: str | None = None, felt: list[str] | None = None) -> str:
    """The system prompt from what was read. `known`: what the runner has told the coach (coach_memory.prompt_block),
    ahead of everything Garmin estimates; only today's own line comes before it. `read_at`: when it was read (HH:MM), so a figure that
    moved since an earlier reply reads as an update, not a mistake (Dec 16)."""
    context = "\n".join(_lines(_today_lines, held.plan, held.activities, today) + ([known] if known else [])
                        + _lines(_plan_lines, held.plan, today, held.frame) + _lines(_basis_lines, held.plan, today)
                        + _lines(_done_today_lines, held.plan, held.activities, today)
                        + _lines(_activity_lines, held.activities, held.plan) + list(felt or [])
                        + _lines(_readiness_line, held.readiness) + _lines(_fitness_lines, held.fitness))
    miles = app_routes._APP_MILES.get()
    if miles:
        context = share_mod.miles_text(context)
    when = f"{app_routes.DAY_NAMES[today.weekday()]} {today.day} {datetime(2000, today.month, 1).strftime('%B')} {today.year}"
    name = clock.zone_name()
    return PROMPT.format(today=when, zone=f" ({name})" if name else "", read_at=read_at or _read_at(), context=context) + (MILES_LINE if miles else "") \
        + language_line(lang)


async def build_system(cfg: Mapping[str, Any], person: str | None = None) -> tuple[str, Any]:
    """The compact system prompt, and the plan it read (kept for this request's summaries)."""
    held = await read_context(cfg, person)
    return compose(held, _today(), (await store.store_async(store.language_of, person)), _known(person),
                   felt=await _felt(person, held.activities)), held.plan


def _activity_ids(activities: Any) -> list[int]:
    rows = activities.get("activities") if isinstance(activities, Mapping) else None
    return [int(a["activity_id"]) for a in rows or [] if isinstance(a, Mapping) and str(a.get("activity_id") or "").isdigit()]


async def _felt(user_token: str | None, activities: Any) -> list[str]:
    """How the recent runs felt, in the runner's own words (run_feel.py, Dec 18), for the prompt: one line, or none."""
    if not user_token:
        return []
    try:
        ids = _activity_ids(activities)
        found = await store.store_async(run_feel.for_runs, _person(user_token), ids) if ids else {}
    except Exception:  # noqa: BLE001 - the turn goes on without it
        return []
    rows = activities.get("activities") if isinstance(activities, Mapping) else []
    said = []
    for a in rows or []:
        aid = a.get("activity_id") if isinstance(a, Mapping) else None
        if str(aid or "").isdigit() and int(aid) in found:
            said.append(f"{str(a.get('start_local') or '')[:10]} {a.get('name') or 'run'}: {run_feel.line(found[int(aid)])}")
    return ["How recent runs felt, as the runner said (their words, not Garmin's): " + " | ".join(said)] if said else []


def _known(user_token: str | None) -> str | None:
    """What the runner has told the coach, for the prompt; None when it can't be read (the turn goes on without it)."""
    if not user_token:
        return None
    try:
        return coach_memory.prompt_block(_person(user_token))
    except Exception as exc:  # noqa: BLE001 - the coach answers without it rather than not at all
        log.warning("chat context: coach notes not read (%s)", type(exc).__name__)
        return None


async def build_turn_system(cfg: Mapping[str, Any], person: str | None, text: str, ask: Mapping[str, Any] | None,
                            starter: bool) -> tuple[str, Any, coach_review.Review | None]:
    """The system prompt for this message: the usual one, and for a run review the review context
    and the answer shape too, assembled here before the model is called (coach_review.py).

    Returns (system, plan, review). review is None when the message is not a run review or no run
    matches it (the usual flow); a run that could not be read comes back as a
    review that does not apply.
    """
    rv = coach_review.detect(text, ask, starter)
    if rv is None:
        system, plan = await build_system(cfg, person)
        return system, plan, None
    try:
        return await _review_system(cfg, person, text, rv)
    except (asyncio.CancelledError, asyncio.TimeoutError):
        raise
    except Exception as exc:  # noqa: BLE001 - a review that can't be put together is the usual turn, never a failed one
        log.exception("chat run review not built")
        _track("coach_review_failed", failure_where(exc))
        system, plan = await build_system(cfg, person)
        return system, plan, None


async def _review_system(cfg: Mapping[str, Any], person: str | None, text: str,
                         rv: coach_review.ReviewAsk) -> tuple[str, Any, coach_review.Review | None]:
    """build_turn_system for a message that is a run review."""
    today = _today()
    seconds = min(8, cfg["tool_timeout"])

    def start(aid: int) -> asyncio.Task:
        return asyncio.ensure_future(coach_review._quiet(coach_review.read_details(aid), seconds))

    early = start(rv.activity_id) if rv.activity_id else None
    try:
        held = await read_context(cfg, person)
        if rv.activity_id is None:
            found = coach_review.pick(text, held.activities, held.plan, today)
            aid = found.activity_id
            if aid is None and found.read_day:
                # A day further back than the runs already read (Dec 22): that day alone, once.
                day = found.read_day.isoformat()
                rows = await _quietly(server_mod.get_activities(limit=10, start_date=day, end_date=day), seconds)
                aid = coach_review.on_day(rows, found.read_day, text)
            rv = coach_review.ReviewAsk(aid, found.read_day or rv.day, rv.how)
            if rv.activity_id:
                early = start(rv.activity_id)
        base = compose(held, today, (await store.store_async(store.language_of, person)), _known(person),
                       felt=await _felt(person, held.activities))
        if rv.activity_id is None:
            # No run matches what was typed: the usual flow, with no review structure
            # laid over a question that may not be about a run at all.
            return base, held.plan, None
        raw = await coach_review.gather(rv, held, person=person, today=today, seconds=seconds, details=early)
    except BaseException:
        if early is not None and not early.done():
            early.cancel()
        raise
    review = coach_review.build(raw, today)
    if not review.applies:
        # Not a run (a ride, a gym session) or unreadable: the usual flow, and the model can read it itself.
        return base, held.plan, review
    said = share_mod.miles_text(review.text) if app_routes._APP_MILES.get() else review.text
    feel = await store.store_async(run_feel.get, _person(person), review.activity_id) if person else None
    if feel:
        # Dec 18: how the run felt, in the runner's words, read with the numbers.
        said += "\n" + run_feel.line(feel)
    offers = coach_offers.prompt(coach_offers.candidates(held.plan, today))
    return (base + "\n\n" + said + "\n\n" + coach_review.RUN_REVIEW_PROMPT + "\n\n" + offers
            + ("\n\n" + run_feel.PROMPT if feel else "")), held.plan, review


async def build_week_system(cfg: Mapping[str, Any], person: str | None) -> tuple[str, Any, bool]:
    """The system prompt for a weekly review (coach_week.py): the usual one, the week block and the answer shape.
    Returns (system, plan, applies); applies is False when there is no plan week to review (the usual flow)."""
    today = _today()
    held = await read_context(cfg, person)
    base = compose(held, today, (await store.store_async(store.language_of, person)), _known(person),
                   felt=await _felt(person, held.activities))
    ids = coach_week.activity_ids(held.plan, today)
    feels = await store.store_async(run_feel.for_runs, _person(person), ids) if (person and ids) else {}
    block = coach_week.build(held.plan, held.readiness, today, feels=feels, frame=held.frame)
    if not block:
        return base, held.plan, False
    if app_routes._APP_MILES.get():
        block = share_mod.miles_text(block)
    offers = coach_offers.prompt(coach_offers.candidates(held.plan, today))
    return base + "\n\n" + block + "\n\n" + coach_week.PROMPT + "\n\n" + offers, held.plan, True


# -- the conversation as the model sees it --------------------------------------------

def _sent_day(row: Mapping[str, Any]) -> date | None:
    """The runner's local day a message was sent on."""
    try:
        return datetime.fromtimestamp(int(row.get("created_at") or 0), clock.zone() or LONDON).date() if row.get("created_at") else None
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _recent(rows: list[dict[str, Any]], days: int, now: float | None = None) -> list[dict[str, Any]]:
    """The messages from the last `days` days, for the model to read; 0 or less keeps them all."""
    if days <= 0:
        return rows
    since = (time.time() if now is None else now) - days * 86400
    return [r for r in rows if int(r.get("created_at") or 0) >= since]


# How far back the app's own checks look, however much more the model reads: what a reply has said already
# (coach_repeats.py), and which card it can be talking about.
NEAR_MESSAGES, REPEAT_DAYS = 20, 7

LOOKED_UP = "looked_up"
LOOKUPS_KEPT = 8
TOLD, HELD = "injury_told", "injury_held"   # on a reply that gave the advice at a stop or after a bad morning: which, and that a change waits for their word
OFFERED_FOR = "injury_offered"   # on a reply that offered to keep a niggle: the place (coach_choice.py)


def _lookup_text(entry: Mapping[str, Any]) -> str:
    args = entry.get("args") if isinstance(entry.get("args"), Mapping) else {}
    said = ", ".join(f"{k} {v}" for k, v in args.items() if isinstance(v, (str, int, float)) and not isinstance(v, bool))
    return str(entry.get("tool") or "a tool") + (f" ({said[:60]})" if said else "")


def _lookup_note(row: Mapping[str, Any], today: date | None) -> str:
    """The app's note under an earlier reply (Dec 16): when it was written and what it looked up.

    The conversation the model reads is words only, so a reply's tool calls were gone by the next turn.
    Coach then read its own figures back with no lookup under them, said "I didn't pull them with a
    tool in this chat" and apologised for numbers that had come from get_recovery_trends. And a figure
    that moved since (readiness after a hard run) read as its own mistake rather than an update."""
    at = row.get("done_at") or row.get("created_at")
    when, moment = "", None
    if at:
        try:
            moment = datetime.fromtimestamp(int(at), clock.zone() or LONDON)
        except (TypeError, ValueError, OSError, OverflowError):
            moment = None
        if moment:
            when = moment.strftime("%H:%M") if today is None or moment.date() == today \
                else f"{moment.strftime('%a')} {moment.day} {moment.strftime('%b')} {moment.strftime('%H:%M')}"
    if moment and today and moment.date() < today:
        # Dec 22: a reply's own "today" was read as this one three days later. Said in the note, not in front of
        # the reply, so the model doesn't learn to start with a date.
        when += f' (an earlier day: "today" in it means {moment.strftime("%a")} {moment.day} {moment.strftime("%b")}, not today)'
    args = row.get("args") if isinstance(row.get("args"), Mapping) else {}
    found = [e for e in args.get(LOOKED_UP) or [] if isinstance(e, Mapping)]
    if found:
        return (f"[App note: written at {when}, after looking up " if when else "[App note: written after looking up ") \
            + "; ".join(_lookup_text(e) for e in found) + ". Its figures came from these and from what Daash showed then.]"
    return f"[App note: written at {when}, from what Daash showed then.]" if when else ""


def _history(rows: list[dict[str, Any]], limit: int, today: date | None = None) -> list[dict[str, str]]:
    """The last `limit` messages as plain user and assistant text; a proposed change as a short note.

    A message the runner sent on an earlier day starts with that day (Dec 8): "I couldn't run today",
    said on Sunday, was read on Tuesday as about Tuesday. Only theirs is marked, so the model's own
    replies don't learn to start with a date."""
    out: list[dict[str, str]] = []
    for row in rows[-limit:]:
        text = (row.get("content") or "").strip()
        if row["role"] == "user" and text:
            day = _sent_day(row) if today else None
            if day and day < today:
                text = f"[Sent {day.strftime('%a')} {day.day} {day.strftime('%b')}] {text}"
            out.append({"role": "user", "text": text})
        elif row["role"] == "assistant" and text:
            note = _lookup_note(row, today)
            out.append({"role": "assistant", "text": f"{text}\n\n{note}" if note else text})
        elif row["role"] == "action":
            said = {"pending": "waiting for the runner to confirm", "running": "being made now",
                    "done": "confirmed and done, and read back to check",
                    "done_unverified": "confirmed and accepted by Garmin, but not confirmed by reading it back",
                    "failed": "confirmed but Garmin refused it",
                    "declined": "declined by the runner, nothing changed",
                    "undone": "made, then undone by the runner: the sessions are back on their old days",
                    "expired": "expired, nothing changed"}.get(row["status"], row["status"])
            if isinstance(row.get("args"), Mapping) and row["args"].get("direct"):
                # A quick reschedule (coach_direct.py) was never proposed: it went straight through.
                said = {"done": "made straight away, as the runner asked, and read back to check",
                        "done_unverified": "made straight away, but not all of it was confirmed by reading it back",
                        "failed": "tried straight away, but Garmin refused it"}.get(row["status"], said)
                out.append({"role": "assistant", "text": f"[Change: {text} Made by calling {row['tool']}. Status: {said}.]"})
                continue
            # The tool is named so an earlier proposal reads as a tool call, not as words to write again (Dec 22).
            made = f" Made by calling {row['tool']}." if row.get("tool") else ""
            out.append({"role": "assistant", "text": f"[Proposed change: {text}{made} Status: {said}.]"})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def _sse(event: str, data: Mapping[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


ERRORS = {
    "timeout": "That took too long. Try again?",
    "provider": "Coach isn't answering right now. Try again in a minute.",
    "config": "Coach isn't set up on the server yet.",
    "bad_request": "Coach couldn't take that message. Try rewording it.",
    "internal": "Something went wrong on our side. Try again.",
}


def _view(row: Mapping[str, Any]) -> dict[str, Any]:
    """A message as the Chat screen draws it."""
    out: dict[str, Any] = {"id": row["id"], "role": row["role"], "text": row.get("content") or "",
                           "status": row["status"]}
    if row.get("created_at"):
        # When it was written (seconds): the apps draw a day over each day's messages (Dec 22), so Saturday's
        # "today" isn't read as today's.
        out["at"] = int(row["created_at"])
    if row["role"] == "assistant" and row.get("feedback") is not None:
        out["feedback"] = "up" if row["feedback"] > 0 else "down"
    if row["role"] == "handoff":
        out["handoff"] = row.get("args") or {}
        return out
    if row["role"] == "action":
        out["tool"] = row.get("tool")
        diff = (row.get("args") or {}).get(DIFF_KEY) if isinstance(row.get("args"), Mapping) else None
        if diff and out["status"] == "pending":
            out["diff"] = diff
        review = (row.get("args") or {}).get(REVIEW_KEY) if isinstance(row.get("args"), Mapping) else None
        if review and out["status"] == "pending":
            out[REVIEW_KEY] = review
        if isinstance(row.get("args"), Mapping) and row["args"].get("direct"):
            # Made without a Confirm (Dec 22), with Undo while it can be.
            out["direct"] = True
            if coach_direct.can_undo(row["args"], row["status"], row.get("created_at"), time.time(), _today()):
                out["undo"] = True
            if row["status"] == "undone":
                # An app from before Undo reads it as cancelled, which is where the plan stands.
                out["status"], out["undone"] = "declined", True
        if row["status"] == "done_unverified":
            out["status"] = "done"
        if isinstance(row.get("args"), Mapping) and row["args"].get("partial") is True:
            out["partial"] = True   # some of a list of changes were made (Dec 22): the card says which
        if row["status"] == "pending" and row.get("created_at", 0) < time.time() - ACTION_TTL:
            out["status"] = "expired"
        card = _card_workout(row) if out["status"] == "pending" else None
        if card:
            # The workout itself, as the watch gets it: the app shows these steps on its own
            # confirm sheet and sends them. It never reads the words above for steps.
            out.update(card)
    return out


# -- a question from Ask the coach (Nov 29) ----------------------------------------------
# A screen's Ask the coach puts a question in the composer; sent, it says where it came from
# and, for a run or a session, which one. The ids never show in the message: they're added
# to what the model sees for that turn only, and the thread keeps the person's words.

WHERE = re.compile(r"[a-z][a-z0-9_]{0,23}")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_IDS = ("activity_id", "workout_id", "schedule_id")


def ask_context(raw: Any) -> dict[str, Any]:
    """The known parts of an ask's context: ids as whole numbers (an Intervals.icu run's "i" id as written), days as
    YYYY-MM-DD. Anything else is dropped."""
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, Any] = {}
    for key in _IDS:
        value = raw.get(key)
        if isinstance(value, bool):
            continue
        if key == "activity_id" and isinstance(value, str) and coach_review.run_id(value) is not None \
                and not value.strip().isdigit():
            # An Intervals.icu account's run (Dec 20): "i" and digits, kept as written.
            out[key] = coach_review.run_id(value)
            continue
        if isinstance(value, str):
            # isdigit() alone lets through "²" and huge strings that int() refuses.
            if not (value.isascii() and value.isdigit() and len(value) <= 15):
                continue
            value = int(value)
        if isinstance(value, int) and 0 < value < 10**15:
            out[key] = value
    for key in ("date", "week"):
        value = raw.get(key)
        if isinstance(value, str) and _DAY.fullmatch(value):
            try:
                date.fromisoformat(value)
            except ValueError:
                continue
            out[key] = value
    return out


def ask_note(where: str | None, context: Mapping[str, Any], held: bool = False) -> str:
    """What the model is told about an ask, after the person's words: which run, session or week it's about.
    `held`: the run has been read already and is in the system prompt, so the note says that, not how to read it."""
    bits = []
    if context.get("activity_id") and held:
        bits.append("a recorded run"
                    + (f", recorded {context['date']}" if context.get("date") else "")
                    + ". Its details are in the run block in the system prompt")
    elif context.get("activity_id"):
        bits.append(f"the activity with activity_id {context['activity_id']}"
                    + (f", recorded {context['date']}" if context.get("date") else "")
                    + " (get_activity_details takes the id)")
    elif context.get("workout_id") or context.get("schedule_id"):
        ids = ", ".join(f"{k} {context[k]}" for k in ("workout_id", "schedule_id") if context.get(k))
        bits.append(f"the planned session on {context.get('date') or 'that day'}, {ids} "
                    "(get_session takes the date, get_workout the workout_id)")
    elif context.get("date"):
        bits.append(f"the session planned on {context['date']} (get_session takes the date)")
    if context.get("week"):
        bits.append(f"the week starting {context['week']}")
    screen = f"the app's {where.replace('_', ' ')} screen" if where else "a screen in the app"
    about = f" It's about {' and '.join(bits)}." if bits else ""
    return f"[Asked from {screen} with Ask the coach.{about} Don't mention ids to the runner.]"


# The native app's tag over a question ("About · Wed 25 · 6 × 800 m"), sent as {kind, id, label}. Until Dec 26 it was
# dropped, so "should I change this?" from a session reached the model with no word of which one.
NATIVE_WHERE = {"run": "run", "session": "session", "readiness": "readiness", "today": "today", "proposal": "plan"}
_SESSION_DAY = re.compile(r"(?:ob|rest|p[^\s-][^\s]*)-(\d{4}-\d{2}-\d{2})")
# A change asked for under a run's tag: told which run, but not answered as a review of it.
_CHANGE_ASKED = re.compile(r"\b(?:move|swap|shift|switch|resched\w*|postpone|skip|cancel|replace|adjust|delete|remove|add|create"
                           r"|schedule)\b", re.I)


def native_ask(raw: Any, text: str) -> dict[str, Any] | None:
    """The native app's tag as an ask: {where, context, review}. None for no tag, and for a message that is about
    the plan or the week as a whole whatever it was tagged with (those have their own answers).

    A session's id is the app's own (native.Plan): "g" and Garmin's schedule id, or a day's for one not on Garmin.
    The label is for the runner's eyes, so it is never passed on."""
    if not isinstance(raw, Mapping) or raw.get("kind") not in NATIVE_WHERE:
        return None
    if coach_scope.plan_intent(text, _today()) is not None or coach_week.detect(text):
        return None
    kind, sid = raw["kind"], str(raw.get("id") or "")
    known: dict[str, Any] = {}
    if kind == "run":
        known = {"activity_id": sid}
    elif kind == "session":
        day = _SESSION_DAY.fullmatch(sid)
        known = {"date": day.group(1)} if day else {"schedule_id": sid[1:]} if sid[:1] == "g" \
            else {"activity_id": sid[1:]} if sid[:1] == "x" else {}
    # A run's name can hold any word ("Add-on 5 km"): the app's own question has it in brackets.
    asked = re.sub(r"\([^)]*\)", " ", text)
    return {"where": NATIVE_WHERE[kind], "context": ask_context(known), "review": not _CHANGE_ASKED.search(asked)}


def _with_day(context: Mapping[str, Any], plan: Any) -> dict[str, Any]:
    """An ask's planned session with its day and workout from the plan already read, when it came with neither."""
    out = dict(context)
    if out.get("schedule_id") and not out.get("date") and isinstance(plan, Mapping):
        found = next((s for s in app_routes._sessions(plan) if str(s.get("schedule_id")) == str(out["schedule_id"])), None)
        if found:
            out = {**ask_context({"date": str(found.get("date") or "")[:10], "workout_id": found.get("workout_id")}), **out}
    return out


# -- one turn ----------------------------------------------------------------------

def failure_where(exc: BaseException | None) -> dict[str, str]:
    """An exception as analytics may carry it: its class, and the innermost Daash function it was raised in
    ("coach_review.pick"). No message, no arguments: those can hold what the runner wrote."""
    if exc is None:
        return {}
    out = {"error_type": type(exc).__name__}
    at = None
    for frame in traceback.extract_tb(exc.__traceback__):
        parts = frame.filename.replace("\\", "/").split("/garmin_mcp/")
        if len(parts) > 1:
            at = f"{parts[-1].removesuffix('.py').replace('/', '.')}.{frame.name}"
    if at:
        out["error_at"] = at
    return out


class Turn:
    """One message and its streamed answer. Lives for one request."""

    def __init__(self, user_token: str, person: str, text: str, starter: bool,
                 ask: Mapping[str, Any] | None = None, followup: str | None = None) -> None:
        self.user_token, self.person, self.text, self.starter = user_token, person, text, starter
        # A follow-up chip tapped (coach_followups.py, Dec 18): its kind, else None.
        self.followup = followup
        # The weekly review (coach_week.py), and whether this turn may offer one change (coach_offers.py) and has.
        self.weekly = False
        self.readiness_asked = False
        self.offered: str | None = None
        # Whether the app can show a change made at once and its Undo (coach_direct.py): an older one gets the card.
        self.direct = False
        # The plan once a quick reschedule was made in this reply: a second change is judged on it.
        self.plan_now: dict[str, Any] | None = None
        self.applied_tools: set[str] = set()
        # A proposal was sent back once for landing on a day their notes rule out (_day_problem).
        self.day_asked = False
        self.busy_asked = False
        self.words = self.text   # with the runner's message before it, once the conversation is read
        self.touched: dict[str, str] = {}   # workout id -> the tool that has a card for it in this reply
        self.topic: str | None = None
        self.lang = "en"   # for the fixed lines of coach_pain.py
        self.unshown = False   # the reply is kept until it is whole, as it may be written again
        self.said_pain = False   # they said so themselves, in English or Korean
        self.hurts = False   # this message, or the last few, are about pain (_pain_talk)
        self.ill = False   # they are ill, nothing hurts: coach_pain.py's lines for that
        self.pain: str | None = None   # how bad they say it is (coach_pain.level)
        self.pain_said: list[str] = []   # their messages about it, oldest first
        self.week_off = False   # the card that takes every run of the week off was made (_propose_rest)
        self.before_card = ""   # what was written before a card for one easier run, for a reply that then says nothing
        self.careful = False   # and it was a Careful week (coach_injury.lighter_week)
        self.eased = False   # the app made the card for a lighter few days (_propose_ease)
        self.own_change = False   # they said which run to change, or are answering the lighter days Daash put to them (_pain_talk)
        self.card_by = "own"   # who chose the runs on the card being made (PAIN_KEY)
        # Their own injury tolerance (coach_injury.py): what is kept, None with its flag off, and what holds for this message.
        self.injury: coach_injury.State | None = None
        self.now: injury_rules.Effective | None = None
        self.answering = False   # this message may answer what Coach asked about their pain (_answers_pain)
        self.old_stop = False   # an older conversation has a red flag that they haven't said has settled (_judge)
        self.stepped = False   # the reply opens with why another level than theirs holds (coach_injury.step_line)
        self.lead = ""   # the fixed words a stop opens with, whatever the model writes
        self.tail = ""   # Daash's own question or offer, under the reply (coach_choice.py), and what it was about, kept with the reply
        self.tail_args: dict[str, Any] = {}
        self.told: str | None = None   # "stop" or "rest" when this reply gives that advice (coach_injury.py)
        self.level_changed = False   # a kept niggle's level, by this message
        self.waits = ""   # what their runs wait for: the change comes after they have answered
        self.only_fixed = False   # past the cap or without Pro: a stop is still answered, with the fixed words alone
        self.rested = 0   # runs the app added to a card that takes runs off for pain (_rest_week)
        self.after_emergency = False   # the last reply was its fixed emergency one
        self.after_reply = False
        # The chips under this reply, by kind (coach_followups.py), and what kind of reply it was.
        self.reply_kind: str | None = None
        self.followups: list[str] = []
        # From Ask the coach: {"where": the screen, "context": ask_context(...)}; None for anything else.
        self.ask = ask
        self.cfg = env()
        self.started = time.monotonic()
        self.deadline = self.started + self.cfg["turn_timeout"]
        self.answer = ""
        self.input_tokens = self.output_tokens = self.cache_read = self.cache_write = 0
        self.tool_calls = 0
        self.first_tool: str | None = None
        self.tools_used: list[str] = []
        # The reads this reply ran, kept with it so the next turns know its figures were looked up (Dec 16).
        self.looked_up: list[dict[str, Any]] = []
        # Everything the model was given this turn, for counting the numbers it wrote that it wasn't given.
        self.evidence: list[str] = []
        self.usage: dict[str, Any] = {}
        self.seen: set[str] = set()
        # A run review (coach_review.py): its block is in the system prompt, and the run's own read is held
        # here so the model's call for it is answered from it, not from a second Garmin read.
        self.review: coach_review.Review | None = None
        self.held: dict[str, Any] | None = None
        self.sharing = bool(SHARING.search(text or ""))
        # The writes proposed in this turn, for the reply guard (reply_guard.py).
        self.proposed_tools: set[str] = set()
        # A message asking for a whole plan or a block (coach_scope.Intent), and whether a plan is running.
        self.handoff: coach_scope.Intent | None = None
        self.handoff_running = False
        self.guard = reply_guard.StreamGuard(lambda: frozenset(self.proposed_tools))
        # The change cards from before that still wait for Confirm.
        self.waiting_cards: list[Mapping[str, Any]] = []
        self.cards: list[Mapping[str, Any]] = []   # this reply's own, until its words are out (_card_later)
        self.trimmer: coach_repeats.Trimmer | None = None
        # The language the reply is held to while its first words are read (on_text), those words, and whether they were in another.
        self.tongue = tongue_of(text)
        self.opening = ""
        self.astray = False
        self.assistant_id: int | None = None
        self.user_id: int | None = None
        self.closed = False
        # Why it failed, when it did (Turn._failed): sent with chat_response and coach_turn_failed.
        self.failure: dict[str, Any] = {}
        # Where the message came from (ios, android, pwa), for the Coach and app baseline (Dec 5).
        self.platform: str | None = None
        self.pro_platform: str | None = None  # the same, telling the installed web app from a browser tab
        self.queue: asyncio.Queue[bytes | None] = asyncio.Queue()

    def left(self) -> float:
        return self.deadline - time.monotonic()

    def _count(self, call: "Call") -> None:
        """Tokens of a call whose answer was thrown away: still paid for, so still counted."""
        self.input_tokens += call.input_tokens
        self.output_tokens += call.output_tokens
        self.cache_read += call.cache_read
        self.cache_write += call.cache_write

    def _card_later(self, data: Mapping[str, Any]) -> None:
        """A change card, sent once the reply's words are out (Dec 30). It went out as it was made, before them: the words
        then landed above it and pushed it down the screen while it was being read."""
        self.cards.append(data)

    def _send_cards(self) -> None:
        for data in self.cards:
            self.queue.put_nowait(_sse("pending", data))
        self.cards = []

    async def emit(self, event: str, data: Mapping[str, Any]) -> None:
        if event in ("done", "error"):
            self._send_cards()
        await self.queue.put(_sse(event, data))

    def _put(self, text: str) -> None:
        if text:
            self.answer += text
            if not self.unshown:
                self.queue.put_nowait(_sse("delta", {"text": text}))

    def _show(self) -> None:
        """A reply that was kept until it was whole (_watch_pain), sent in one piece."""
        if self.unshown:
            self.unshown = False
            if self.answer:
                self.queue.put_nowait(_sse("delta", {"text": self.answer}))

    async def on_text(self, chunk: str) -> None:
        """The model's text, a sentence at a time: a sentence that claims a completed write is held back
        (reply_guard.py), so what the phone shows is what is saved."""
        if chunk and self.tongue:
            # Held for a line or so, until it is plainly in their language or in another (Dec 23).
            self.opening += chunk
            if self.astray or not any(rx.search(self.opening) for _, rx in _SCRIPTS):
                self.astray = self.astray or sum(c.isalpha() for c in self.opening) >= ASTRAY_AFTER
                return
            chunk = self._opened()
        if chunk:
            self._put(self.guard.feed(chunk))

    def _opened(self) -> str:
        """The first words, let go: nothing more is held in this reply."""
        self.tongue, self.astray, chunk, self.opening = None, False, self.opening, ""
        return chunk

    def _cut(self) -> str:
        """The status of a reply cut off: partial when something was said (what the guard still held is
        sent first), failed when nothing was."""
        self._drain()
        self._put(self.guard.release())
        return "partial" if self.answer or self.lead else "failed"

    def _drain(self) -> None:
        """What the guard still holds of a sentence in the making, checked once and sent."""
        if self.opening:
            self._put(self.guard.feed(self._opened()))
        self._put(self.guard.flush())

    def close(self, status: str) -> None:
        """Save the answer as it stands: done, partial (cut off) or failed. Once."""
        if self.closed or self.assistant_id is None:
            return
        self.closed = True
        self._drain()
        if self.lead:
            # Even when the model failed: the stop is Daash's own, and nothing of the reply is out yet.
            self.answer = f"{self.lead}\n\n{self.answer.strip()}".strip()
        asked = bool(self.tail) and status == "done" and bool(self.answer.strip())
        if asked:
            if offered := self.tail_args.get(coach_choice.OFFER):
                # A plain yes is a yes to this only when the reply put nothing else to them.
                offered["yes"] = "?" not in self.answer and not self.proposed_tools
            if HELD in self.tail_args:
                self.tail_args[HELD] = not self.proposed_tools   # with a card there, a plain yes is about the card
            self.answer = f"{self.answer.strip()}\n\n{self.tail}"
        self._show()
        latency = int((time.monotonic() - self.started) * 1000)
        total_in = self.input_tokens + self.cache_read + self.cache_write
        cost = estimate_cost(self.cfg, self.input_tokens, self.output_tokens, self.cache_read, self.cache_write)
        kept: dict[str, Any] = {}
        if self.looked_up:
            kept[LOOKED_UP] = self.looked_up[:LOOKUPS_KEPT]
        if status == "done" and (asked or not self.tail):
            kept.update(self.tail_args)
        if status == "done" and self.told:
            kept[TOLD] = self.told
        if status == "done" and self.followups:
            # The chips' kinds only (coach_followups.py): drawn again under this reply while it's the latest.
            kept["followups"] = list(self.followups)
            kept["reply_kind"] = self.reply_kind
        if status == "done" and self.review is not None and self.review.applies and self.review.activity_id:
            kept["review_of"] = coach_review.run_id(self.review.activity_id)
        store.chat_finish(self.assistant_id, status, self.answer, args=kept or None, model=self.cfg["model"], input_tokens=total_in,
                          output_tokens=self.output_tokens, est_cost_usd=cost, latency_ms=latency)
        # Sent with the last event, for the owner's own replay script (scripts/chat_replay.py).
        self.usage = {"model": self.cfg["model"], "input_tokens": total_in, "cached_input_tokens": self.cache_read,
                      "output_tokens": self.output_tokens, "est_cost_usd": cost, "latency_ms": latency,
                      "tools": list(self.tools_used)}
        log.info("chat turn %s: model=%s in=%d (cached %d) out=%d est_cost=$%s latency=%dms tools=%d",
                 status, self.cfg["model"], total_in, self.cache_read, self.output_tokens,
                 f"{cost:.6f}" if cost is not None else "?", latency, self.tool_calls)
        _track("chat_message_sent", {"starter_used": self.starter, "matched_tool": self.first_tool or "none",
                                     "source": self._source(),
                                     "where": (self.ask or {}).get("where")})
        failure = dict(self.failure) if status != "done" else {}
        if status == "failed" and not failure:
            failure = {"error_code": "out_of_room" if self.answer else "empty"}
        _track("chat_response", {"latency_ms": latency, "input_tokens": total_in, "output_tokens": self.output_tokens,
                                 "est_cost_usd": cost, "model": self.cfg["model"], "provider": self.cfg["provider"],
                                 "status": status, "tool_calls": self.tool_calls, **failure})
        if failure:
            # One event per turn that didn't finish (Dec 20: every Coach turn on Intervals.icu accounts failed and
            # PostHog only said "failed"). Codes and names only, never the message or what was said.
            _track("coach_turn_failed", {**failure, "status": status, "account_provider": self._account_provider(),
                                         "source": self._source(), "platform": self.platform,
                                         "review": bool(self.review and self.review.applies), "weekly": self.weekly,
                                         "latency_ms": latency, "tool_calls": self.tool_calls})
        # The Coach and app baseline (Dec 5): numbers and known words only, never what was said or answered.
        lang = store.language_of(self.user_token)
        # What the question was about: keyword rules, run now that the reply has been sent, so it adds
        # nothing to the wait. Kept on both messages of the pair; only the word goes to PostHog.
        # The finer reading (Dec 22): what the turn did counts too, so fewer land in "other".
        topic = coach_topics.label(self.text, run=bool(self.review and self.review.applies), week=self.weekly,
                                   plan=self.handoff is not None, proposed=self.proposed_tools | self.applied_tools, after_reply=self.after_reply)
        if self.user_id is not None:
            with contextlib.suppress(Exception):
                store.chat_tag(self.user_id, self.assistant_id, topic, lang)
        _track("coach_message_sent", {
            "length_bucket": length_bucket(len(self.text)),
            "source": self._source(),
            "category": topic, "platform": self.platform, "lang": lang})
        _track("coach_reply_shown", {
            "latency_ms": latency, "input_tokens": total_in, "output_tokens": self.output_tokens,
            "error": status != "done", "status": status, "platform": self.platform, "lang": lang,
            "error_code": failure.get("error_code")})
        if self.followup:
            # Dec 18: which chip was tapped, by kind only.
            _track("coach_followup_tapped", coach_followups.event(self.followup))

    def _account_provider(self) -> str:
        """Where this account's runs come from: garmin, intervals, suunto, polar. A word, for analytics."""
        try:
            user = store.get_user(self.user_token)
        except Exception:  # noqa: BLE001 - a label, never the turn's problem
            return "unknown"
        return str(getattr(user, "default_provider", None) or "garmin") if user else "unknown"

    def _source(self) -> str:
        return "ask" if self.ask else "followup" if self.followup else "starter" if self.starter else "typed"

    def _offering(self) -> bool:
        """Whether this turn's proposals are offers (Dec 18): a run review, the weekly review or a readiness answer,
        held to one change that passes the plan's rules. A runner asking for a change themselves isn't held here."""
        if self.weekly or (self.review is not None and self.review.applies):
            return True
        # "Is it a stress fracture?" isn't about readiness: with pain, any run can come off.
        return self.readiness_asked or ("get_readiness" in self.tools_used and self.topic != "plan_change" and not self.hurts)

    def _offer_source(self) -> str:
        return "weekly_review" if self.weekly else "run_review" if (self.review is not None and self.review.applies) \
            else "readiness"

    def _choose_followups(self, status: str) -> None:
        """The chips under this reply, by rule from what the turn did (coach_followups.py). No model call."""
        try:
            self.reply_kind = coach_followups.reply_kind(
                status=status, handoff=self.handoff is not None, weekly=self.weekly, review=self.review,
                proposed=self.proposed_tools, tools=self.tools_used, topic=self.topic)
            self.followups = coach_followups.choose(self.reply_kind, sent=self.followup)
        except Exception:  # noqa: BLE001 - chips are an extra, never the reply's problem
            self.reply_kind, self.followups = None, []

    async def _done_extras(self, status: str) -> dict[str, Any]:
        """What the done event carries besides the status (Dec 18): the chips in the runner's language, and for a run
        review the run whose feel can be given under it."""
        out: dict[str, Any] = {}
        if status != "done":
            return out
        try:
            lang = await store.store_async(store.language_of, self.user_token)
            kinds = coach_followups.for_day(self.followups, _today(), last_was_week=self.weekly)
            if kinds:
                out["followups"] = coach_followups.chips(kinds, lang)
            if choices := coach_choice.chips(self.tail_args, self.lang):
                out["followups"] = choices   # its own question's answers, in the language it asked in
            if self.review is not None and self.review.applies and isinstance(self.review.activity_id, int):
                # How it felt is kept for Garmin runs only (run_feel.activity_of); an Intervals.icu run has no card.
                out["feel_for"] = await store.store_async(feel_view, self.person, self.review.activity_id)
        except Exception:  # noqa: BLE001 - extras only
            log.info("chat done extras not made")
        return out

    def _failed(self, code: str, exc: BaseException | None = None) -> None:
        """Why this turn failed, for chat_response and coach_turn_failed (Dec 20): a code, the exception's class and
        the Daash function it was raised in. Never its message or anything the runner wrote."""
        self.failure = {"error_code": code, **failure_where(exc)}

    async def run(self) -> None:
        try:
            await self._run()
        except ProviderError as exc:
            log.warning("chat provider error (%s): %s", exc.code, exc)
            self._failed(exc.code, exc)
            self.close(self._cut())
            await self.emit("error", {"code": exc.code, "message": ERRORS.get(exc.code, ERRORS["provider"]),
                                      "usage": self.usage})
        except (asyncio.TimeoutError, httpx.TimeoutException) as exc:
            self._failed("timeout", exc)
            self.close(self._cut())
            await self.emit("error", {"code": "timeout", "message": ERRORS["timeout"], "usage": self.usage})
        except httpx.HTTPError as exc:
            log.warning("chat provider unreachable: %s", type(exc).__name__)
            self._failed("provider", exc)
            self.close(self._cut())
            await self.emit("error", {"code": "provider", "message": ERRORS["provider"], "usage": self.usage})
        except asyncio.CancelledError:
            self.close(self._cut())
            raise
        except Exception:  # noqa: BLE001 - one turn's failure is reported, never a hang
            log.exception("chat turn failed")
            self._failed("internal", sys.exc_info()[1])
            self.close(self._cut())
            await self.emit("error", {"code": "internal", "message": ERRORS["internal"], "usage": self.usage})
        finally:
            self._send_cards()
            self.queue.put_nowait(None)

    async def _run(self) -> None:
        cfg = self.cfg
        if not cfg["api_key"]:
            raise ProviderError("config", "no API key set for the chat provider")
        thread = await store.store_async(store.chat_thread, self.person)
        earlier = await store.store_async(store.chat_messages, thread, limit=max(1, cfg["context_messages"]))
        user_id = await store.store_async(store.chat_add, thread, self.person, "user", "sent", self.text, starter=self.starter)
        self.user_id = user_id
        await store.store_async(pro.coach_sent, self.user_token, self.person, self.pro_platform)
        # For the topic count: whether the Coach's last words are recent enough for this to be an answer to them.
        self.after_reply = any(r.get("role") == "assistant" and (r.get("created_at") or 0) >= time.time() - ANSWER_WITHIN
                               for r in earlier)
        self.assistant_id = await store.store_async(store.chat_add, thread, self.person, "assistant", "streaming", "", model=cfg["model"])
        await self.emit("start", {"user_id": user_id, "id": self.assistant_id})
        # A reply may report a change that was confirmed and read back in the latest exchange (the actions
        # after the last thing the runner said); any other claim of one is held back. A change Garmin took
        # but that could not be read back is not "confirmed": a claim of it gets its own honest line.
        latest: list[Mapping[str, Any]] = []
        for r in reversed(earlier):
            if r.get("role") == "user":
                break
            if r.get("role") == "action" and r.get("tool"):
                latest.append(r)
        self.guard.confirmed = frozenset(r["tool"] for r in latest if r.get("status") == "done")
        self.guard.accepted = frozenset(r["tool"] for r in latest if r.get("status") == "done_unverified")
        # The last few only, as before the model read further back (Dec 26): a card from far up the thread made "I've
        # proposed that day" pass as true with no card made for it.
        self.waiting_cards = [r for r in earlier[-NEAR_MESSAGES:] if r.get("role") == "action" and r.get("status") == "pending"
                              and (r.get("created_at") or 0) >= time.time() - ACTION_TTL]
        self.guard.pending = bool(self.waiting_cards)
        self.guard.card = "\n".join(str(r.get("content") or "") for r in self.waiting_cards)
        self.guard.asked = self.text
        if coach_repeats.is_yes(self.text):
            # "Yes" to "Want 6 km instead?": what they ask for is in the question.
            spoke = next((str(r.get("content") or "") for r in reversed(earlier) if r.get("role") == "assistant"), "")
            self.guard.asked += " " + (coach_repeats.last_question(spoke) or "")
        built = time.monotonic()
        self.topic = coach_topics.category(self.text)
        self.guard.unasked = reply_guard.asks_nothing(self.text)
        self.lang = coach_pain.lang_of(self.text, await store.store_async(store.language_of, self.user_token))
        self.injury = await store.store_async(coach_injury.load, self.person)
        if coach_pain.emergency(self.text) or (self.injury and injury_rules.urgent(self.text)):
            # Chest pain, trouble breathing, fainting (Dec 29): the same words every time, with no model call and no chips.
            self._put(coach_pain.EMERGENCY[self.lang])
            self.close("done")
            await self.emit("done", {"id": self.assistant_id, "status": "done", "usage": self.usage})
            return
        self.words = " ".join([*[str(r.get("content") or "") for r in earlier if r.get("role") == "user"][-1:], self.text])
        self._pain_talk(earlier)
        if self.injury and not self.only_fixed and (fixed := await self._own_answer(earlier)):
            # What to keep, and what to forget, is answered in Daash's own words, with no model call.
            self._put(fixed)
            self.close("done")
            await self.emit("done", {"id": self.assistant_id, "status": "done", "usage": self.usage})
            return
        if self.injury and self.hurts:
            await store.store_async(coach_injury.keep, self.injury, self.text, self._reported(earlier))
            self._pain_talk(earlier)
        if self.now and self.now.kind in ("emergency", "stop") and not self.after_emergency \
                and (self.only_fixed or coach_injury.stops(self.injury, self.text, self._reported(earlier)) or not self._told_to_stop(earlier)):
            # From an older conversation: said, and asked whether it still holds, before the stop itself.
            asked = any(str(r.get("content") or "").endswith(coach_injury.STILL_STOPPED[self.lang]) for r in earlier[-NEAR_MESSAGES:] if r.get("role") == "assistant")
            stop = coach_injury.STILL_STOPPED if self.old_stop and not asked else injury_rules.STOP
            self.lead = f"{self.lead}\n\n{stop[self.lang]}".strip()
        if self.only_fixed:
            self._put(self.lead or injury_rules.STOP[self.lang])
            self.lead = ""
            self.close("done")
            await self.emit("done", {"id": self.assistant_id, "status": "done", "usage": self.usage})
            return
        loading = bool(self.injury and (self.now is None or self.now.may_run or self.old_stop) and not self.ask and coach_injury.asks_loading(self.text))
        if loading and injury_rules.read([self.text]) == injury_rules.Report() and not coach_pain.asks_one(self.text):
            # What tendon loading is, in Daash's own words with no model call. Then how bad it is, when that isn't known: the level comes after it.
            unknown = self.hurts and (self.now is None or self.now.pain is None)
            then = coach_injury.STILL_STOPPED if self.old_stop else coach_injury.HOW_BAD if unknown else None
            self.lead = ""
            self._put(coach_injury.loading(self.text, self.lang, then[self.lang] if then else ""))
            self.close("done")
            await self.emit("done", {"id": self.assistant_id, "status": "done", "usage": self.usage})
            return
        self.weekly = not self.ask and coach_week.detect(self.text, self.followup)
        if self.weekly:
            # The weekly review (Dec 18): the week's block, built without a model, and its answer shape.
            system, plan, self.weekly = await asyncio.wait_for(build_week_system(cfg, self.user_token), max(1.0, self.left()))
            self.review = None
            _track("coach_weekly_review_opened", {"source": "chip" if self.followup else "typed", "applied": self.weekly})
        else:
            system, plan, self.review = await asyncio.wait_for(
                build_turn_system(cfg, self.user_token, self.text, self.ask, self.starter), max(1.0, self.left()))
        if self.injury:
            system = coach_injury.prompt(system, self.injury)
        reviewing = bool(self.review and self.review.applies)
        if not reviewing and not self.weekly and not self.hurts and (self.followup == "ready_today" or self.topic == "recovery_sleep"):
            # A readiness question (Dec 18): if the answer would ease something, the changes Daash checked.
            self.readiness_asked = True
            system += "\n\n" + coach_offers.prompt(coach_offers.candidates(plan, _today()))
        if self.review is not None:
            # Counts and sizes only: no text, no ids.
            _track("coach_run_review", {"source": "ask" if self.ask else "text", "applied": reviewing,
                                        "resolved": self.review.activity_id is not None,
                                        "parts": self.review.parts_text(), "ctx_chars": self.review.chars,
                                        "similar_calls": self.review.similar_calls,
                                        "latency_ms": int((time.monotonic() - built) * 1000)})
        if reviewing and self.review.details is not None:
            self.held = {"id": self.review.activity_id, "details": self.review.details}
            # Read before the model was called, so no tool call says so. Without it the next reply took this one's
            # figures back ("I didn't pull the splits"), though they were right (Dec 22).
            # The run's day rather than its id, which stays with this turn.
            day = str((self.review.details.get("summary") or {}).get("start_local") or "")[:10]
            self.looked_up.append({"tool": "get_activity_details", "args": {"date": day} if day else {}})
        # A whole plan, a race build or a block (coach_scope.py): the buttons go out first, so they're there
        # even if the reply fails, and the model answers in a sentence or two with no tools at all.
        # The app's own Ask the coach questions too ("Help me set a goal race and build a plan to it.", Dec 30), unless
        # one is about a run, a session or a week.
        words_only = self.ask and (self.ask.get("context") or not app_routes.builds_here())
        self.handoff = None if (words_only or self.starter or reviewing or self.weekly) \
            else coach_scope.plan_intent(self.text, _today())
        before = None if (self.ask or self.starter or self.followup or reviewing or self.weekly or self.hurts
                          or coach_pain.about(self.text)) else _handed_before(earlier)
        if before is not None:
            # The race someone gives when asked for it goes to the builder too: it isn't a new question (Dec 29).
            self.handoff = coach_scope.with_before(self.handoff, before) if self.handoff \
                else coach_scope.carry_on(self.text, before, _today())
        if self.handoff is not None:
            # "Build me a plan for my race": the race is the plan's own goal, so the builder starts from it (Dec 22).
            self.handoff = coach_scope.from_plan(self.text, self.handoff, _goal_race(plan))
            running = await self._handoff(thread, self.handoff, plan)
            ask = _handoff_ask(self.handoff.prefill, running and _goal_race(plan) is not None)
            system += HANDOFF_NOTE.format(what=f" ({_goal_words(self.handoff.prefill)})" if self.handoff.prefill else "",
                                          ask=ask, has_plan=HANDOFF_HAS_PLAN if running else "")
        said = self.text
        if self.ask:
            said = f"{said}\n\n{ask_note(self.ask.get('where'), _with_day(self.ask.get('context') or {}, plan), held=self.held is not None)}"
        # Something hurts, or this may be the answer to what was asked about it. The topic itself, which is counted, stays.
        answers_pain = self.topic != "unwell_injury" and not coach_pain.about(self.text) and _answers_pain(self.text, earlier)
        said_pain = "unwell_injury" if coach_pain.about(self.text) else self.topic
        sore = said_pain == "unwell_injury" or answers_pain or self.hurts
        self._watch_pain(earlier, system if reviewing or self.weekly else "")
        if self.injury and self.hurts and not (reviewing or self.weekly or self.handoff):
            self._ask_level(earlier)
            self._say_step(earlier)
        loading = loading and not self.old_stop
        if loading:
            self.lead = f"{self.lead}\n\n{coach_injury.loading(self.text, self.lang)}".strip()
        self.unshown = self.unshown or bool(self.lead or self.tail)
        await self._drop_outdated(plan)
        if (reviewing or self.weekly) and any(coach_pain.emergency(x) for x in _FELT.findall(system)):
            system += coach_pain.EMERGENCY_NOTE
        said += await store.store_async(_turn_note, system, _recent(earlier, cfg["context_days"]), said_pain, self.person, answers_pain,
                                        (coach_pain.advice(self.pain_said, self.own_change) if not self.injury else self._advice(plan))
                                        if self.hurts and not (reviewing or self.weekly) else "",
                                        (self.now,) if self.injury else None)
        if loading:
            said += coach_injury.LOADING_NOTE
        if self.level_changed:
            said += coach_choice.CHANGED_NOTE
        if not (self.ask or self.starter or reviewing or self.weekly or self.handoff):
            # What it has said already, so it isn't said again (coach_repeats.py, Dec 23). A review has its own shape.
            # The last few only: a figure or a line from three weeks ago is worth saying again.
            replies = [r["content"] for r in _recent(earlier[-NEAR_MESSAGES:], REPEAT_DAYS)
                       if r.get("role") == "assistant" and (r.get("content") or "").strip()]
            about = coach_repeats.note(self.text, replies, pending=self.guard.pending,
                                       sore=sore and not coach_repeats.is_yes(self.text))  # a yes to the offer is still a yes
            if about:
                said += f"\n\n[App note, not the runner's words: {about}]"
            if not sore:
                # "See a physio" may need saying twice, so a reply about pain or illness goes out whole.
                self.trimmer = self.guard.trim = coach_repeats.Trimmer(
                    self.text, replies, lambda: bool(self.proposed_tools) and not self.applied_tools)  # what was made is said
        if not (self.ask or self.starter or reviewing or self.weekly or self.handoff) and not sore:
            said += await store.store_async(_check_note, self.person)
        if not (self.ask or self.starter or reviewing or self.weekly or self.handoff or self.readiness_asked) and not sore \
                and coach_topics.asks_on_track(self.text):
            said += ON_TRACK_NOTE
        history = _history(_recent(earlier, cfg["context_days"]), max(0, cfg["context_messages"] - 1), _today()) \
            + [{"role": "user", "text": said}]
        # A review's change is an offer (_offering), never made at once, so it isn't told of quick reschedules.
        direct = self.direct = self.direct and cfg["direct_moves"] and not (self.handoff or self._offering())
        if direct:
            system += DIRECT_NOTE
        provider = make_provider(cfg, system, [] if self.handoff else tool_specs(self.user_token, direct), history)
        self.evidence = [system] + [m["text"] for m in history]
        timeout = httpx.Timeout(cfg["provider_timeout"], connect=10.0)
        widened = False
        nudged = False
        nudged_for = ""   # the kind of claim it was told about: the guard starts its list again when a reply is written anew
        rewritten: list[str] = []   # why the first answer was written again (coach_pain.py)
        unsaid = ""    # words that pointed at a card before it was named (reply_guard.waiting), for a reply with no others
        wrap_up = ""   # why the model was asked to answer without more tools: "size" or "steps"
        async with httpx.AsyncClient(timeout=timeout) as client:
            # Each pass is one model call; it ends when the model answers without asking for a tool.
            for _ in range(cfg["max_tool_calls"] + 2):
                if self.left() <= 0:
                    raise asyncio.TimeoutError()
                call = await asyncio.wait_for(provider.call(client, self.on_text), self.left())
                if call.stop in CUT_STOPS and not call.text and not call.tools and not widened and self.left() > 0:
                    # Out of room before a word or a tool (its thinking took it all): once more with twice
                    # the room. Nothing was shown, so nothing is said twice.
                    widened = True
                    self._count(call)
                    _track("coach_reply_widened", {"output_tokens": call.output_tokens})
                    if hasattr(provider, "cfg"):
                        provider.cfg = {**provider.cfg, "max_output_tokens": cfg["max_output_tokens"] * 2}
                    call = await asyncio.wait_for(provider.call(client, self.on_text), self.left())
                self.input_tokens += call.input_tokens
                self.output_tokens += call.output_tokens
                self.cache_read += call.cache_read
                self.cache_write += call.cache_write
                if call.stop == "refusal" and not call.text:
                    await self.on_text("I can't help with that one.")
                if self.astray and hasattr(provider, "add_note") and self.left() > 0:
                    # In another language than theirs: not shown. Before a tool it is dropped; as the answer, asked for once more.
                    name, self.opening, self.astray = self.tongue, "", False
                    if not call.tools:
                        _track("coach_wrong_language", {"to": name})
                        self.tongue = None
                        provider.add_note(call, ASTRAY_NUDGE.format(name=name))
                        continue
                self._drain()
                if not call.tools:
                    self._put(self.guard.release())
                    if self._owes_card() and hasattr(provider, "add_note") and self.left() > 10 and (made := await self._propose_ease(thread, "", plan)) and not made[2]:
                        self.answer, unsaid = "", ""
                        self.guard.again()
                        provider.add_note(call, f"[App note, not the runner's words: you proposed no change, so Daash made the card. {json.loads(made[1])['note']}]")
                        continue
                    if self.guard.unsafe_held and not rewritten and self.unshown and hasattr(provider, "add_note") and self.left() > 10:
                        # Something that can't be said about pain or illness (coach_pain.py): asked once for the answer again.
                        rewritten = self.guard.unsafe_held
                        self.answer, unsaid = "", ""
                        self.guard.again()
                        provider.add_note(call, coach_pain.rewrite(rewritten, self.after_emergency, self.ill))
                        continue
                    if (self.guard.made_up and not nudged and not (self.guard.unasked and self.answer.strip()) and self.handoff is None and hasattr(provider, "add_note")
                            and self.left() > 0):
                        # It said it proposed or made a change but there is no card (Dec 8; a change said to be
                        # made, Dec 22). The sentence was held back; once, it is told and can propose it for real.
                        nudged = True
                        nudged_for = self.guard.claims[0].kind
                        if self.guard.phantom:
                            _track("coach_phantom_proposal", {"tool_calls": self.tool_calls})
                        note = CHANGED_NUDGE if self.guard.changed else PHANTOM_NUDGE if self.guard.phantom else CLAIM_NUDGE
                        if self.unshown and not self.guard.changed:
                            # Nothing of a reply about pain is out yet, and it wrote the whole of it twice (Dec 29).
                            self.answer, unsaid = "", ""
                            self.guard.again()
                            note = note.replace(" Don't repeat the rest of your answer.", "") + WHOLE_AGAIN
                        self.guard.told = True
                        provider.add_note(call, note)
                        if self.answer and not self.answer.endswith("\n"):
                            await self.on_text("\n\n")
                        continue
                    break
                # The size of the message so far: this call's whole context (each call reads the system
                # prompt, tools and conversation again, mostly from cache, so summing them counted the same
                # tokens over and over) plus everything written. Past it, the tools asked for aren't run.
                if call.input_tokens + call.cache_read + call.cache_write + self.output_tokens > cfg["max_request_tokens"]:
                    provider.add_results(call, [(t["id"], json.dumps({"error": WRAP_UP}), True) for t in call.tools])
                    wrap_up = "size"
                    break
                results = await self._tools(thread, call.tools, plan)
                if not self.proposed_tools | self.applied_tools:
                    self._put(self.guard.release())
                elif self.guard.waiting is not None:
                    # Its card is there now, and the next words say what it is: these only pointed at it.
                    unsaid, self.guard.waiting = unsaid + self.guard.waiting, None
                if results and (tongue := tongue_note(self.text)):
                    results[-1] = (results[-1][0], results[-1][1] + tongue, results[-1][2])
                self.evidence.extend(r[1] for r in results)
                provider.add_results(call, results)
                if self.answer and not self.answer.endswith("\n"):
                    await self.on_text("\n\n")
            else:
                wrap_up = "steps"
            if wrap_up and self.left() > 0:
                # Out of room or steps with the answer still to write (Dec 8, a support email: the reply was
                # only "(I stopped there: this answer reached its size limit.)"): one last call that has to
                # answer in words, from what was found so far.
                _track("coach_reply_wrapped_up", {"reason": wrap_up, "tool_calls": self.tool_calls})
                provider.final = True
                if self.answer and not self.answer.endswith("\n"):
                    await self.on_text("\n\n")
                call = await asyncio.wait_for(provider.call(client, self.on_text), self.left())
                self.input_tokens += call.input_tokens
                self.output_tokens += call.output_tokens
                self.cache_read += call.cache_read
                self.cache_write += call.cache_write
                self._drain()
        self._drain()
        self._put(self.guard.release())
        if (self.week_off or self.eased) and not self.answer.strip():
            self._put((coach_pain.REST_LINE if self.week_off else coach_injury.CAREFUL_LINE if self.careful else coach_pain.EASE_LINE)[self.lang])
        elif self.before_card and not self.answer.strip():
            self._put(self.before_card)
        if self.unshown:
            # Written before a card and again after it (Dec 30): the week's card was whole, so nothing was reset.
            self.answer = coach_repeats.said_once(self.answer)
        if nudged:
            # Whether telling it worked: a card came of it, or it said the same again. Never the words.
            _track("coach_claim_nudged", {"kind": nudged_for, "proposed": bool(self.proposed_tools),
                                          "again": self.guard.claimed_again})
        if self.guard.unsafe_held:
            # Treatment, a diagnosis or "fine to run on" was never sent: the reply still says who to see. Counts and kinds only.
            line = coach_pain.closing(self.lead + self.answer, self.lang, self.after_emergency, ill=self.ill)
            if line:
                self._put(("\n\n" if self.answer.strip() else "") + line)
        elif self.said_pain and _PHYSIO.search(self.lead + self.answer) is None and self.answer.strip() \
                and (coach_pain.about(self.text) or answers_pain or self.proposed_tools):
            # The one line a reply about pain always has, when the model left it out or it went with a held sentence.
            self._put(("\n\n" if "\n" in self.answer.strip() else " ") + coach_pain.SEE_LINE[self.lang])
        if held := rewritten or self.guard.unsafe_held:
            _track("coach_pain_held", {"count": len(held), "kinds": ",".join(sorted(set(held))), "again": bool(self.guard.unsafe_held)})
        self.guard.unasked = self.guard.unasked and bool(self.answer.strip())  # never an empty reply
        held_back = self.guard.closing()
        if held_back:
            # A sentence claimed a change that didn't happen: it was never sent, and one honest line says so.
            self._put(("\n\n" if self.answer else "") + held_back)
            first = self.guard.claims[0]
            _track("coach_unverified_claim", {"count": len(self.guard.claims), "kind": first.kind, "verb": first.verb,
                                              "review": bool(self.review and self.review.applies),
                                              "proposed": bool(self.proposed_tools)})
        if self.trimmer and not self.answer.strip():
            self._put(unsaid or self.trimmer.spare)
        if self.guard.leaked:
            # Tool-call text written into the reply was cut (reply_guard.scrub_leak). A flag only, no text.
            _track("coach_tool_text_cut", {"review": bool(self.review and self.review.applies),
                                           "proposed": bool(self.proposed_tools)})
        status = "partial" if call.stop in CUT_STOPS else "done"
        if self.handoff is not None and not self.answer.strip():
            # The buttons are already there: one plain line above them, never an empty bubble.
            self._put(HANDOFF_LINE_HAS_PLAN if self.handoff_running else HANDOFF_LINE)
            status = "done"
        if (status == "partial" or wrap_up) and not self.answer.strip():
            # Never an empty bubble with "(cut off)" under it: say what happened and what to do. Saved as
            # failed, which the app draws as the line alone.
            self._put(OUT_OF_ROOM)
            status = "failed"
        self.answer = self.answer.strip()
        if self.trimmer and self.trimmer.cut:
            # Counts by kind only: how often it still repeats itself before the rule steps in.
            _track("coach_repeat_cut", {**self.trimmer.cut, "remark": self.trimmer.remark})
        self._count_ungrounded()
        if not self.tail:   # chips under a question of Daash's own would answer something else
            self._choose_followups(status)
        self.close(status)
        await self.emit("done", {"id": self.assistant_id, "status": status, "usage": self.usage,
                                 **(await self._done_extras(status))})

    def _pain_talk(self, earlier: list[dict[str, Any]], notes: Sequence[str] = ()) -> str:
        """Whether something hurts, or they are ill, by this message, their last few, the last reply and any feel lines.
        Returns everything they said lately, in one text."""
        about = coach_injury.about if self.injury else coach_pain.about
        since = time.time() - ANSWER_WITHIN
        near = [r for r in earlier if (r.get("created_at") or 0) >= since]
        last = next((str(r.get("content") or "") for r in reversed(near) if r.get("role") == "assistant"
                     and (r.get("content") or "").strip()), "")
        self.after_emergency = coach_pain.was_emergency(last)
        theirs = [str(r.get("content") or "") for r in near if r.get("role") == "user"]
        lately = [self.text, *theirs[-PAIN_MESSAGES:], *notes]
        # "I did a test run this morning" has no word for pain in it: it is about what they said hurt this week.
        week = [str(r.get("content") or "") for r in earlier if r.get("role") == "user" and (r.get("created_at") or 0) >= time.time() - 7 * 86400]
        older = [x for x in week[:len(week) - len(theirs)] if about(x)] if any(map(coach_pain.tested, lately)) else []
        self.said_pain = any(about(x) for x in lately) or bool(older)
        self.hurts = bool(_PHYSIO.search(last)) or self.said_pain
        self.ill = not self.hurts and any(coach_pain.ill(x) for x in lately)
        if self.hurts:
            # What they said about it, and what they answered next: "a 6, two weeks" has no word for pain in it.
            talk = [*theirs, self.text]
            on = [about(x) or coach_pain.tested(x) for x in talk]
            self.pain_said = [*older, *(x for i, x in enumerate(talk) if i == len(talk) - 1 or on[i] or (i and on[i - 1]))]
            self.pain = coach_pain.level(self.pain_said)
            # Dec 30: "No, tomorrow's 20k becomes 10k" got the lighter days again, without the 10 km. Daash puts those to them
            # once; what they ask for after that is theirs, in any words or language, as long as what they describe is the same.
            offered = any(r.get("role") == "action" and (r.get("args") or {}).get(PAIN_KEY) == "middle" for r in near)
            self.own_change = coach_pain.asks_one(self.text) or (self.pain == "middle" and offered)
        if self.injury:
            # Nothing is kept about it, so a red flag from an older conversation is only in what the model reads back (Jan 1: it put an
            # 8 km run on a card for a foot that was "still the same", swollen).
            before = [str(r.get("content") or "") for r in earlier if r.get("role") == "user" and time.time() - 30 * 86400 <= (r.get("created_at") or 0) < since]
            self.injury.older = coach_injury.older_floor(before, self.pain_said) if self.hurts and not self.injury.records else None
            self.answering = _answers_pain(self.text, earlier)
            reported = self._reported(earlier)
            self._judge(reported, near)
            self.old_stop = bool(self.injury.older and self.now and self.now.kind in ("emergency", "stop") and not injury_rules.read(reported).floor)
        return " ".join([*theirs, self.text, *notes])

    def _reported(self, earlier: list[dict[str, Any]]) -> list[str]:
        """What they said about what hurts, without a last message that reports nothing ("make Sunday 10") and isn't an answer."""
        if not self.hurts or not self.pain_said:
            return []
        now = coach_injury.says_something(self.text) or _answers_pain(self.text, earlier)
        return self.pain_said if now else self.pain_said[:-1]

    def _judge(self, reported: list[str], near: list[dict[str, Any]]) -> None:
        """What holds with their own tolerance (coach_injury.py), laid over what _pain_talk found. A stop that is kept holds in every
        conversation; a stop or a bad morning comes before a change they ask for."""
        self.injury.chosen = coach_choice.chosen(near, self.text)
        self.now = now = self.injury.judge(reported)
        if now is None:
            return
        stopped = now.kind in ("emergency", "stop")
        if stopped:
            self.hurts, self.ill = True, False
        if not self.hurts:
            return
        self.pain = {"emergency": "more", "stop": "more", "rest": "next", "ease": "middle"}.get(now.kind) or ("mild" if now.pain is not None else None)
        put = {(r.get("args") or {}).get(PAIN_KEY) for r in near if r.get("role") == "action"}
        if now.may_run:
            self.own_change = coach_pain.asks_one(self.text) or bool(put & {"middle", "careful"})
            return
        # The advice first, once in a conversation. After it a change they still ask for is theirs, on a card like any other. Not in
        # the message that reports something new, and not after chest pain and the like.
        self.told = now.kind
        told = [r["args"] for r in near if r.get("role") == "assistant" and isinstance(r.get("args"), Mapping) and r["args"].get(TOLD) == now.kind]
        new = coach_injury.stops(self.injury, self.text, reported) or (now.kind == "rest" and injury_rules.morning(self.text) == "bad")
        self.own_change = now.kind != "emergency" and bool(told) and not new and (
            coach_injury.still_wants(self.text) or (bool(told[-1].get(HELD)) and coach_repeats.is_yes(self.text)))

    def _told_to_stop(self, earlier: list[dict[str, Any]]) -> bool:
        since = time.time() - ANSWER_WITHIN
        return any(r.get("role") == "assistant" and (r.get("created_at") or 0) >= since
                   and any(x in str(r.get("content") or "") for x in injury_rules.STOP.values()) for r in earlier)

    def _no_score(self) -> bool:
        """Whether nothing they have said calls for runs off: no score in this conversation and no red flag in this or an older one."""
        return bool(self.injury and self.now and self.now.may_run and self.now.pain is None and not self.now.stepped_down and not self.answering
                    and not self.own_change and not coach_pain.asks_test(self.pain_said) and not coach_pain.asks_off(self.text))

    def _advice(self, plan: Any) -> str:
        if self.waits:
            return coach_choice.WAIT.format(what=f": {self.waits}")
        if self._no_score():
            return coach_injury.NO_SCORE
        ahead = coach_pain.coming(coach_offers.sessions(plan), _today())
        said = coach_injury.advice(self.now, self.pain_said, self.own_change, ahead[0] if ahead else None, self.stepped,
                                    coach_injury.next_hard(coach_offers.sessions(plan), _today()))
        return said + (coach_choice.ALSO if self.tail and said else "")

    async def _own_answer(self, earlier: list[dict[str, Any]]) -> str:
        """The whole reply to "save", "no" and "forget my left knee" (coach_choice.py), or "". A new level for a niggle that is kept is
        saved here too, and said above the reply. Nothing is kept without "save" to the offer that says what is."""
        state, lang = self.injury, self.lang
        near = [r for r in earlier if (r.get("created_at") or 0) >= time.time() - ANSWER_WITHIN]
        last = coach_choice.last_reply(near) or {}
        made = [(r, r["args"][coach_choice.OFFER]) for r in near if isinstance(r.get("args"), Mapping) and r["args"].get(coach_choice.OFFER)]
        if made:
            row, offer = made[-1]
            said = coach_choice.answer(self.text, offer, row is last)
            if said == "no":
                return coach_choice.FIXED["no"][lang]
            if said == "save" and not any(coach_choice.same(r["area"], offer["area"]) for r in state.records):
                return await store.store_async(self._keep_niggle, offer, earlier)
        if (where := coach_choice.forgets(self.text)) and state.records:
            named = [r for r in state.records if coach_choice.same(r["area"], where)]
            if len(named) == 1:
                await store.store_async(store.delete_niggle, self.person, named[0]["id"])
                return coach_choice.forgotten(named[0]["area"], lang)
        just = bool(isinstance(last.get("args"), Mapping) and last["args"].get(coach_choice.ASKED))
        level = coach_choice.choice(self.text, just)
        if level is None:
            return ""
        where = coach_choice.answered(near, self.text)
        if where and not any(coach_choice.same(r["area"], where) for r in state.records):
            if level not in state.levels:   # asked again, so the next word is the answer
                self.lead, self.tail_args = coach_choice.FIXED["not_open"][lang], {coach_choice.ASKED: where, coach_choice.CHOICES: list(state.levels)}
            return ""
        if not state.records:
            return ""
        record = state.about([self.text]) if coach_choice.places(self.text) else state.about([*self.pain_said, self.text])
        if record is None:
            return "" if coach_choice.places(self.text) else coach_choice.which(state.records, level, lang)
        if level not in state.levels:
            return coach_choice.FIXED["not_open_kept"][lang]
        try:
            await store.store_async(niggles.update, self.person, record["id"], tolerance=level)
        except niggles.NiggleError:
            return coach_choice.FIXED["failed"][lang]
        state.records = await store.store_async(niggles.open_ones, self.person)
        self._pain_talk(earlier)
        self.level_changed = True
        self.lead = coach_choice.changed(record["area"], level, bool(self.now and self.now.kind in ("emergency", "stop")), lang)
        return ""

    def _keep_niggle(self, offer: Mapping[str, Any], earlier: list[dict[str, Any]]) -> str:
        """Keep the niggle they said "save" to, as it stands now: a score, a bad morning or a stop told since the offer goes with it."""
        reported = self._reported(earlier)
        said = injury_rules.read(reported)
        level = next((v for k, v in self.injury.chosen.items() if v in self.injury.levels and coach_choice.same(k, offer["area"])), offer["tolerance"])
        try:
            made = niggles.create(self.person, offer["area"], offer["pain"] if said.pain is None else said.pain, offer["started_on"], level,
                                  consent=offer["consent"], source="coach", under_18=said.under_18)
            niggles.report(self.person, made["id"], said)
        except niggles.NiggleError as exc:
            log.info("niggle not kept: %s", exc.code)
            return coach_choice.FIXED["failed"][self.lang]
        return coach_choice.saved(made["area"], level, self.lang)

    def _ask_level(self, earlier: list[dict[str, Any]]) -> None:
        """Daash's own question under this reply (coach_choice.py): since when, then which level, each once for a place; and after a
        level was chosen, the offer to keep it. Never with a red flag, for somebody who may be under 18, or for a niggle that is kept."""
        state, now, said = self.injury, self.now, self._reported(earlier)
        # "Balanced" reports nothing, and is what the offer follows.
        talk = said or self.pain_said
        where = coach_choice.area(talk, self.lang)
        if now is None or not now.may_run or now.kind == "rest" or where is None or injury_rules.read(talk).under_18 \
                or any(coach_choice.same(r["area"], where) for r in state.records) or len(state.records) >= niggles.MAX_OPEN or coach_pain.asks_test(self.pain_said):
            return
        talk = coach_choice.about(talk, where)
        pain = injury_rules.read(talk).pain
        if pain is None:
            return   # the model asks how bad it is
        at = next((i for i in range(len(earlier) - 1, -1, -1) if coach_choice.asked(earlier[i:i + 1], where, coach_choice.WHEN)), None)
        after = None if at is None else next((str(r.get("content") or "") for r in earlier[at + 1:] if r.get("role") == "user"), self.text)
        since = coach_choice.started(talk, _today(), after)
        if coach_choice.asked(earlier, where):
            level = state.level_here(talk)
            if level and not coach_choice.asked(earlier, where, OFFERED_FOR) and not coach_choice.dont_save(self.text):
                day = since.isoformat() if since else None
                self.tail = coach_choice.offer(where, pain, day, level, self.lang)
                self.tail_args = {OFFERED_FOR: where, coach_choice.OFFER: {"area": where, "pain": pain, "started_on": day, "tolerance": level,
                                                                          "consent": niggles.CONSENT_VERSION, "yes": True}}
            return
        if (not said or said[-1] != self.text) and not (at is not None and after == self.text):
            return   # this message is about something else: it isn't the moment
        if since is None and not coach_choice.asked(earlier, where, coach_choice.WHEN):
            self.tail, self.tail_args = coach_choice.when(where, self.lang), {coach_choice.WHEN: where}
            what = "when it started"
        else:
            self.tail, self.tail_args = coach_choice.question(where, state.levels, self.lang), {coach_choice.ASKED: where, coach_choice.CHOICES: list(state.levels)}
            what = "how careful they want to be"
        if not self.own_change and pain <= coach_choice.highest(state.levels):
            self.waits = what

    def _say_step(self, earlier: list[dict[str, Any]]) -> None:
        """Open the reply with why the next session goes by a more careful level, or that Careful's own limit is passed: Daash's own words
        (Dec 31). Only under a message that reports it, and not when the reply asks something first."""
        now = self.now
        if now is None or not now.may_run or not (now.over or now.stepped_down) or self.own_change or self.waits or self.lead \
                or coach_pain.asks_test(self.pain_said):
            return
        said = injury_rules.read([self.text])
        if said.morning != "bad" and (said.pain is None or not (coach_injury.says_something(self.text) or _answers_pain(self.text, earlier))):
            return
        self.stepped, self.lead = True, coach_injury.step_line(now.level, now.over, now.pain, now.stepped_down, self.lang)

    def _owes_card(self) -> bool:
        """Whether the reply is ending without the lighter week it was told to propose: twice in two (Dec 31) it only described one."""
        return self.stepped and not (self.proposed_tools or self.eased or self.own_change or self.waits) \
            and (self.pain == "middle" or bool(self._level_week())) and not coach_pain.asks_off(self.guard.asked) and not self.guard.pending

    def _watch_pain(self, earlier: list[dict[str, Any]], reviewed: str) -> None:
        """Check this reply for what can't be said about pain or illness (coach_pain.py): when the message is about it, when one of
        the last few or the last reply was ("so can I run on it?" has no word for pain), or when a reviewed run's feel line is."""
        theirs = self._pain_talk(earlier, _FELT.findall(reviewed))
        if self.after_emergency or self.hurts or self.ill:
            self.unshown = True
            light = self.hurts and (self.pain in ("mild", "middle", "next") or self._no_score()) and not coach_pain.asks_off(self.guard.asked)
            check = (lambda sentence: coach_injury.unsafe(sentence, theirs, self.now, self.ill, self.own_change)) if self.injury else (
                lambda sentence: coach_pain.unsafe(sentence, theirs, ill=self.ill))
            self.guard.unsafe = lambda sentence: check(sentence) or (
                "too_much" if light and (coach_injury if self.injury else coach_pain).too_much(sentence) else None)

    def _count_ungrounded(self) -> None:
        """How many numbers in the reply appear nowhere the model was given them (Dec 16): the system prompt,
        the conversation, this reply's tool answers. Counted, never the words: a figure Coach made up (or an
        average it worked out) shows here, so the grounding rules can be measured. Nothing is changed."""
        if not self.answer:
            return
        try:
            loose = coach_guard.unmatched_numbers(self.answer, self.evidence)
        except Exception:  # noqa: BLE001 - a count, never the reply's problem
            return
        _track("coach_reply_numbers", {"numbers": len(coach_guard.numbers(self.answer)), "ungrounded": len(loose),
                                       "tool_calls": self.tool_calls})

    async def _handoff(self, thread: int, intent: "coach_scope.Intent", plan: Any) -> bool:
        """Store and show the two buttons for a plan Coach doesn't build. Returns whether a plan is running."""
        try:
            assistant = oauth_app_for(self.user_token)
        except Exception:  # noqa: BLE001 - not known: the connect guide
            assistant = None
        payload = handoff_payload(intent, plan, assistant)
        self.handoff_running = payload["has_plan"]
        hid = await store.store_async(store.chat_add, thread, self.person, "handoff", "shown", "", args=payload)
        await self.emit("handoff", {"id": hid, **payload})
        for target in HANDOFF_TARGETS:
            # One event a button shown, so each button's clicks can be read against its own showings.
            _track("coach_handoff_shown", {"target": target, "reason": intent.reason})
        return payload["has_plan"]

    async def _tools(self, thread: int, asked: list[Mapping[str, Any]], plan: Any) -> list[tuple[str, str, bool]]:
        """Every tool one answer asked for, in order. Moves asked for side by side are one change (Dec 22): a swap sent
        as two move_session calls gave two cards, each showing a day with both sessions on it."""
        plan = self.plan_now or plan
        together = None if self.handoff is not None or self._offering() else _moves_together(asked, plan)
        if not together:
            return [await self._tool(thread, t, plan) for t in asked]
        ids, args = together
        results: list[tuple[str, str, bool]] = []
        card: tuple[str, str, bool] | None = None
        for t in asked:
            if t["id"] not in ids:
                results.append(await self._tool(thread, t, plan))
                continue
            if card is None:
                _track("coach_moves_joined", {"steps": len(args["changes"])})
                card = await self._tool(thread, {"id": t["id"], "name": coach_several.TOOL, "args": args}, plan)
            # Every call needs its own answer; they were all the one card.
            results.append((t["id"], card[1], card[2]))
        return results

    async def _tool(self, thread: int, t: Mapping[str, Any], plan: Any) -> tuple[str, str, bool]:
        """Run one read, store one proposed write, or make one quick reschedule. Returns what the model is told."""
        plan = self.plan_now or plan
        name, args = str(t.get("name") or ""), t.get("args") if isinstance(t.get("args"), dict) else {}
        self.tool_calls += 1
        self.first_tool = self.first_tool or name
        self.tools_used.append(name)
        if t.get("invalid"):
            return t["id"], json.dumps({"error": "Those arguments weren't valid JSON. Try again."}), True
        if self.handoff is not None:
            # A plan Coach hands on: nothing is read or proposed for it, whatever the model asks for.
            _track("chat_tool_called", {"tool": name, "ok": False, "blocked": "handoff"})
            return t["id"], json.dumps({"error": "No tools for this message. Answer in a sentence or two."}), True
        # The loop guard (hosted._within_loop_guard, per turn here): a cap on calls, and the same call twice is refused.
        if self.tool_calls > self.cfg["max_tool_calls"]:
            _track("chat_tool_called", {"tool": name, "ok": False, "blocked": "limit"})
            return t["id"], json.dumps({"error": f"That's the limit of {self.cfg['max_tool_calls']} tool calls for one "
                                                 "message. Answer with what you have."}), True
        key = name + json.dumps(args, sort_keys=True, default=str)
        if key in self.seen:
            _track("chat_tool_called", {"tool": name, "ok": False, "blocked": "repeat"})
            return t["id"], json.dumps({"error": "You already made this exact call in this message; use that answer."}), True
        self.seen.add(key)
        # What the model says about the runner, not part of the change: never stored or run with it.
        told = args.get(coach_direct.ASKED) is True
        if name in coach_direct.TOOLS:
            args = {k: v for k, v in args.items() if k != coach_direct.ASKED}
        if (name not in READS and name not in WRITES) or not _offered(name, self.user_token):
            _track("chat_tool_called", {"tool": name, "ok": False})
            return t["id"], json.dumps({"error": f"No tool called {name}."}), True
        problem = _check_args(name, args)
        if problem:
            _track("chat_tool_called", {"tool": name, "ok": False})
            return t["id"], json.dumps({"error": problem}), True
        if name in ONE_OFFS and self.proposed_tools & set(ONE_OFFS):
            _track("chat_tool_called", {"tool": name, "ok": False, "blocked": "one_off"})
            return t["id"], json.dumps({"error": ONE_OFF_LIMIT}), True
        if self.now and self.hurts and not self.now.may_run and not self.own_change and _adds_run(name, args):
            # Over the safety floor, or the next session is to be a rest: the advice comes before any run (_judge).
            if self.now.kind != "emergency":
                self.tail, self.tail_args = coach_choice.FIXED["still"][self.lang], {HELD: True}
            _track("chat_tool_called", {"tool": name, "ok": False, "blocked": "pain"})
            return t["id"], json.dumps({"error": NO_RUN if self.now.kind != "rest" else NO_RUN_NEXT}), True
        if self.waits and (name in RESTS or _adds_run(name, args)):
            _track("chat_tool_called", {"tool": name, "ok": False, "blocked": "pain"})
            return t["id"], json.dumps({"error": coach_choice.NOT_YET.format(what=self.waits)}), True
        if self.hurts and name in RESTS and (not self._offering() or (self.now and not self.now.may_run)):
            week, why = self._rest_week(name, args, plan)
            if why:
                _track("chat_tool_called", {"tool": name, "ok": False, "blocked": "pain"})
                if self.unshown:
                    # It spoke of the change that isn't made: left in, "cut it to 12 km" stood above "take every run off".
                    self.answer = ""
                    self.guard.again()
                return t["id"], json.dumps({"error": why}, ensure_ascii=False), True
            if week:
                return await self._propose_rest(thread, t["id"], key, week, plan)
            if self._eases(name, args) and (eased := await self._propose_ease(thread, t["id"], plan)):
                return eased
        if name == CHANGE_DAY:
            answer = await self._propose_day(thread, t["id"], args, plan)
            if self.hurts and self.unshown and not answer[2]:
                # Said before the card and again after it, in other words (Dec 30): written once, with the card there.
                self.before_card, self.answer = self.answer, ""
                self.guard.again()
                got = json.loads(answer[1])
                got["note"] = ("Nothing has changed yet: they see one card and tap Confirm or Decline. Nothing you wrote before this was shown, so write the whole "
                               "answer now, in two or three short sentences: the change you proposed and why, and that a physio is the person to look at it. "
                               "Nothing about the runs that aren't on it." + ASKED_ELSE)
                return answer[0], json.dumps(got, ensure_ascii=False), False
            return answer
        if name == coach_days.TOOL:
            return await self._propose_hard_days(thread, t["id"], key, args, plan)
        if name == coach_several.TOOL and not self._offering():
            return await self._propose_several(thread, t["id"], key, args, plan, told)
        if name in WRITES:
            done = _done_problem(name, args, plan)
            if done:
                _track("chat_tool_called", {"tool": name, "ok": False, "blocked": "done"})
                return t["id"], json.dumps({"error": done}), True
            limit = None if self.day_asked else await store.store_async(_day_problem, name, args, self.person, plan)
            if limit:
                self.day_asked = True
                self.seen.discard(key)
                _track("chat_tool_called", {"tool": name, "ok": False, "blocked": "day_limit"})
                return t["id"], json.dumps({"error": limit}, ensure_ascii=False), True
            offer = self._offering() and name not in NOTE_WRITES
            busy = None if self.busy_asked or offer else _busy_day_problem(name, args, plan) or _shared_problem(name, args, plan)
            if busy:
                self.busy_asked = True
                self.seen.discard(key)
                _track("chat_tool_called", {"tool": name, "ok": False, "blocked": "busy_day"})
                if told and self.direct:
                    busy += BUSY_ASKED
                return t["id"], json.dumps({"error": busy}, ensure_ascii=False), True
            if offer:
                # A review's offer (Dec 18): one change, of a kind a review makes, that passes the plan's rules.
                problem = None
                if self.offered:
                    problem = "One change per review: that one is proposed already. Mention any other as a suggestion."
                elif name not in coach_offers.OFFERED:
                    problem = ("A review offers a change to a session already on the plan (move it, take it off or make it "
                               "easier), from the list Daash checked. Say anything else as a suggestion.")
                else:
                    problem = coach_offers.check(name, args, plan, _today())
                if problem:
                    _track("chat_tool_called", {"tool": name, "ok": False, "blocked": "plan_rules"})
                    return t["id"], json.dumps({"error": problem}), True
            # Every time, not once a message: this card alone would lose the run.
            lost = None if "create_workout" in self.proposed_tools else _shorter_problem(name, args, plan, self.words)
            if lost:
                _track("chat_tool_called", {"tool": name, "ok": False, "blocked": "shorter"})
                return t["id"], json.dumps({"error": lost}, ensure_ascii=False), True
            # One card changing a session and another taking it off can't both be confirmed (Dec 23).
            session = _plan_session(plan, _iso_day(args.get("date")), args.get("schedule_id")) if name == "unschedule_workout" else None
            touched = str((session or args).get("workout_id") or "") if name in ("update_workout", "unschedule_workout") else ""
            if CHANGE_DAY in self.proposed_tools and name in ("create_workout", "update_workout", "unschedule_workout", "schedule_workout") \
                    or touched and self.touched.get(touched, name) != name:
                _track("chat_tool_called", {"tool": name, "ok": False, "blocked": "clash"})
                return t["id"], json.dumps({"error": "Not proposed: this reply already has a card for that session, and the two can't "
                                                     "both be confirmed. That card is enough."}), True
            if name in coach_direct.TOOLS and not offer:
                step = _one_step(name, args, plan)
                if step and await self._straight_away(step, plan, told):
                    return await self._make_now(thread, t["id"], name, step, plan)
            answer = await self._propose(thread, t["id"], name, args, plan)
            if touched and not answer[2]:
                self.touched[touched] = name
            if offer and not answer[2]:
                self.offered = name
                _track("coach_change_offered", {"source": self._offer_source(), "tool": name})
            return answer
        if name == "get_activity_details" and self.held and str(args.get("activity_id")).strip() == str(self.held["id"]):
            # The run this review is about was read before the model was called: no second read.
            _track("chat_tool_called", {"tool": name, "ok": True, "held": True,
                                        **_strength_logged(name, self.held["details"])})
            return t["id"], _compact(name, self.held["details"], self.cfg["tool_result_chars"], _today(), self.sharing), False
        await self.emit("tool", {"name": name, "label": TOOL_LABELS.get(name, "Checking Garmin")})
        try:
            result = await asyncio.wait_for(_fn(name)(**args), max(1.0, min(self.cfg["tool_timeout"], self.left())))
        except asyncio.TimeoutError:
            result = {"error": "Garmin took too long to answer that. Try a narrower question."}
        ok = not (isinstance(result, dict) and result.get("error"))
        if ok:
            self.looked_up.append({"tool": name, "args": args})
        _track("chat_tool_called", {"tool": name, "ok": ok, **_strength_logged(name, result)})
        size = self.cfg["plan_result_chars" if name == "get_plan" else "tool_result_chars"]
        said = _compact(name, result, size, _today(), self.sharing)
        if ok and name == "get_activity_details":
            said += await self._run_read(result, args.get("activity_id"), plan)
        return t["id"], said, not ok

    def _rest_week(self, name: str, args: Mapping[str, Any], plan: Any) -> tuple[list[dict[str, Any]] | None, str | None]:
        """What a change made for pain leaves on (Dec 29): at 6 out of 10 the card took three easy runs off and left Sunday's
        long run in. (the whole list to propose instead, or None; why this change can't be proposed, or None)."""
        if self.own_change:
            return None, None
        if self.pain == "next":
            return self._rest_next(name, args, plan)
        if not (self.now and not self.now.may_run) and coach_pain.asks_test(self.pain_said):
            return None, ("Not proposed: they did a test run and haven't said how it went. Nothing you wrote before this was shown. Ask only that, in one "
                          "short question: how it felt, during it and since, and how bad it is out of ten now. Say a physio is the person to look at it.")
        if self.pain == "mild" and self._level_week():
            return None, None   # _propose_ease makes the week
        if self.pain == "mild":
            if _takes_off(name, args) > MILD_OFF and not coach_pain.asks_off(self.guard.asked):
                return None, ("Not proposed: with pain as mild as they describe, that takes too much off. Nothing you wrote before this was shown. "
                              f"Make one coming hard or long run shorter or easier with {CHANGE_DAY}, or move it later, and leave the rest out of it.")
            return None, None
        if self.pain not in ("more", "sudden"):
            return None, None   # _propose_ease
        today, sessions = _today(), coach_offers.sessions(plan)
        ahead = coach_pain.coming(sessions, today)
        changes = args.get("changes") if name == coach_several.TOOL else [
            {**args, "action": {"unschedule_workout": "remove", "move_session": "move"}.get(name, "ease")}]
        if not ahead or not isinstance(changes, list) or not all(isinstance(c, Mapping) for c in changes):
            return None, None
        if all(c.get("action") == "remove" for c in changes):
            off = {str(s["schedule_id"]) for c in changes for s in sessions if s.get("schedule_id") and (
                str(s["schedule_id"]) == str(c["schedule_id"]) if c.get("schedule_id") else str(s.get("date"))[:10] == _iso_day(c.get("date")))}
            if not off & {str(s["schedule_id"]) for s in ahead}:
                return None, None
            left = coach_pain.rest(sessions, today, off)[:max(0, coach_several.MAX - len(changes))]
            if not left and len(changes) < 2:
                return None, None
            self.rested = len(left)
            return [dict(c) for c in changes] + [
                {"action": "remove", "date": str(s["date"])[:10], "schedule_id": s["schedule_id"]} for s in left], None
        days = {str(s["date"])[:10] for s in ahead}
        if any(c.get("action") in ("move", "ease") and {_iso_day(c.get("date")), _iso_day(c.get("to"))} & days for c in changes):
            these = [{"action": "remove", "date": str(s["date"])[:10], "schedule_id": s["schedule_id"]} for s in ahead[:coach_several.MAX]]
            how = (f"call {coach_several.TOOL} with these changes: {json.dumps(these)}" if len(these) > 1
                   else f"call unschedule_workout for {these[0]['date']}, schedule_id {these[0]['schedule_id']}")
            return None, ("Not proposed: with pain like they describe, no run of the next seven days is moved or made easier. They all "
                          f"come off, and a physio comes before the next run. Nothing you wrote before this was shown. To propose that, "
                          f"{how}, then write the whole answer in two short sentences.")
        return None, None

    def _rest_next(self, name: str, args: Mapping[str, Any], plan: Any) -> tuple[list[dict[str, Any]] | None, str | None]:
        """After a bad morning on Careful: the next run comes off, before anything else is changed."""
        ahead = coach_pain.coming(coach_offers.sessions(plan), _today())
        if not ahead:
            return None, None
        first, day = ahead[0], str(ahead[0]["date"])[:10]
        changes = args.get("changes") if name == coach_several.TOOL else [{**args, "action": {"unschedule_workout": "remove"}.get(name, "other")}]
        off = [c for c in changes if isinstance(c, Mapping) and c.get("action") == "remove"] if isinstance(changes, list) else []
        if any(str(c.get("schedule_id") or "") == str(first["schedule_id"]) or (not c.get("schedule_id") and _iso_day(c.get("date")) == day) for c in off) \
                and len(off) == len(changes) and (len(off) <= MILD_OFF or coach_pain.asks_off(self.guard.asked)):
            return None, None
        return None, ("Not proposed: it hadn't settled by the next morning, so the next session is rest or cross-training. Nothing you wrote before this was shown. "
                      f"Call unschedule_workout for {day}, schedule_id {first['schedule_id']}, and no other change, then write the whole answer in two short sentences.")

    async def _propose_rest(self, thread: int, tid: str, key: str, changes: list[dict[str, Any]], plan: Any) -> tuple[str, str, bool]:
        """The card with every run of the week on it. What was written before it spoke of fewer runs and wasn't shown yet, so
        the reply starts again from here."""
        self.card_by = "week"
        answer = await self._propose_several(thread, tid, key, {"changes": changes}, plan)
        self.card_by = "own"
        if answer[2]:
            self.rested = 0
            return answer
        added, self.week_off = self.rested, True
        if added and not self.injury:
            _track("coach_pain_rest", {"added": added, "steps": len(changes)})
        await self._retire_cards(c.get("schedule_id") for c in changes)
        if self.unshown:
            self.answer = ""
            self.guard.again()
        last = max(str(c.get("date") or "")[:10] for c in changes)
        return tid, json.dumps({**json.loads(answer[1]), "note": (
            f"Nothing has changed yet: they see one card and tap Confirm or Decline. {'Daash added the runs you left on, so the' if added else 'The'} card takes off "
            f"every run through {_day_text(last)}. Nothing you wrote before this was shown, so write the whole answer now, in two "
            "short sentences: that you've proposed taking all of those runs off, and that a physio comes before they run again. Don't list them." + ASKED_ELSE)},
            ensure_ascii=False), False

    def _level_week(self) -> str | None:
        """The level whose lighter week Daash makes the card for (coach_injury.lighter_week), or None. After a test run that went
        well, Balanced eases one run only, as Coach did."""
        now = self.now
        if now is None or now.kind != "within" or now.level == "keep_running" or (now.level == "balanced" and coach_pain.test_run(self.pain_said) == "good"):
            return None
        return now.level

    def _eases(self, name: str, args: Mapping[str, Any]) -> bool:
        """Whether this change becomes the card for a lighter few days (_propose_ease): at "middle", or when they can't say how
        bad it is and several runs would change. One run off or shorter is then careful enough as it is."""
        careful = bool(self._level_week())
        if not (careful or self.pain in ("middle", None)) or coach_pain.asks_one(self.text) or coach_pain.asks_off(self.guard.asked):
            return False
        if self.own_change and _takes_off(name, args) <= MILD_OFF:
            return False   # they answered the card; most of the week off still isn't put to them unasked
        changes = args.get("changes") if name == coach_several.TOOL else None
        return self.pain == "middle" or (careful and self.pain == "mild") or (isinstance(changes, list) and len(changes) > 1)

    async def _propose_ease(self, thread: int, tid: str, plan: Any) -> tuple[str, str, bool] | None:
        """One card for "middle" (Dec 30), made by Daash whatever the model listed: today's and tomorrow's runs off, the other hard
        and long runs of the week short and easy. None when there is no such run ahead."""
        careful = bool(self._level_week())
        if careful:
            off, cut = coach_injury.lighter_week(coach_offers.sessions(plan), _today(), self.now.level, coach_several.MAX, bool(self.now.over))
        else:
            off, short = coach_pain.ease(coach_offers.sessions(plan), _today())
            cut = [(s, None) for s in short]
        short = [s for s, _ in cut]
        if not off and not short:
            return None
        if self.eased:
            return tid, json.dumps({"error": "That card is made already, with every change on it. One is enough."}), True
        steps: list[dict[str, Any]] = []
        for old, km in cut:
            made = await checked_workout({"name": f"Easy {km:g} km" if km else f"Easy {coach_pain.SHORT_MINUTES} min", "sport": "running", "date": str(old["date"])[:10],
                                          "steps": [{"type": "interval", "open": True, **({"distance_meters": round(km * 1000)} if km
                                                                                         else {"duration_seconds": coach_pain.SHORT_MINUTES * 60})}]})
            if made.get("error"):
                return None
            steps += coach_several.replacement(old, made["args"], "; ".join(_step_text(x) for x in made["args"]["steps"]), app_routes._display)
        steps += [{"action": "remove", "date": str(s["date"])[:10], "schedule_id": s["schedule_id"],
                   "name": app_routes._display(s.get("name")) or "Session"} for s in off]
        self.card_by = "careful" if careful else "middle"
        if len(steps) == 1:
            answer = await self._propose(thread, tid, "unschedule_workout", {k: steps[0][k] for k in ("date", "schedule_id")}, plan)
        else:
            answer = await self._card_for(thread, tid, steps, plan)
        self.card_by = "own"
        if answer[2]:
            return answer
        self.eased, self.careful = True, careful
        await self._retire_cards(s["schedule_id"] for s in [*off, *short])
        if not self.injury:   # with a tolerance it would say something of their health
            _track("coach_pain_ease", {"off": len(off), "short": len(short)})
        if self.unshown:
            self.answer = ""
            self.guard.again()
        what = " and ".join(x for x in (f"takes {_and(_day_text(s['date']) for s in off)} off" if off else "",
                                        ("makes " + _and(f"{_day_text(s['date'])} {f'an easy {km:g} km' if km else f'{coach_pain.SHORT_MINUTES} easy minutes'}" for s, km in cut)
                                         if careful else f"makes {_and(_day_text(s['date']) for s in short)} {coach_pain.SHORT_MINUTES} easy minutes") if short else "") if x)
        tested = " Say in a few words that the test run is why it isn't more." if coach_pain.test_run(self.pain_said) == "good" else ""
        return tid, json.dumps({**json.loads(answer[1]), "note": (
            f"Nothing has changed yet: they see one card and tap Confirm or Decline. Daash made the card, and it {what}. Nothing you wrote before "
            f"this was shown, so write the whole answer now, in three short sentences: what the card does, that they tell you how it feels before "
            f"anything longer, and that a physio is the person to look at it.{tested} Nothing about the runs that aren't on it." + ASKED_ELSE)},
            ensure_ascii=False), False

    async def _drop_outdated(self, plan: Any) -> None:
        """A card for pain from before that isn't what they describe now (Dec 30): after a test run that hurt, "I've proposed the week
        off, which replaces the earlier one" passed as true because the earlier one, two runs off, still waited. It no longer
        counts as a card that's there, and after a test run it can't be confirmed either."""
        if not self.hurts or not self.pain or coach_pain.asks_test(self.pain_said):
            return
        sessions, kept = coach_offers.sessions(plan), []
        for r in self.waiting_cards:
            args = r.get("args") or {}
            if args.get(PAIN_KEY) == "own" and coach_pain.test_run(self.pain_said) != "bad":
                kept.append(r)   # what they asked for isn't out of date because Coach would have changed more
                continue
            ids = {s["schedule_id"] for s in [args, *(args.get("steps") or [])] if isinstance(s, Mapping) and s.get("schedule_id")}
            if r.get("tool") not in RESTS or not ids or not self._outdated(ids, sessions):
                kept.append(r)
            elif coach_pain.test_run(self.pain_said) in ("good", "bad"):
                if await store.store_async(store.chat_claim_action, r["id"], self.person, "expired"):
                    await self.emit("retired", {"id": r["id"]})
        self.waiting_cards = kept
        self.guard.pending = bool(kept)
        self.guard.card = "\n".join(str(r.get("content") or "") for r in kept)

    def _outdated(self, ids: set[Any], sessions: list[dict[str, Any]]) -> bool:
        if self.now and self.now.kind == "rest":
            ahead = coach_pain.coming(sessions, _today())
            return bool(ahead) and str(ahead[0]["schedule_id"]) not in {str(x) for x in ids}
        if level := self._level_week():
            off, cut = coach_injury.lighter_week(sessions, _today(), level, coach_several.MAX, bool(self.now.over))
            return {str(x) for x in ids} != {str(s["schedule_id"]) for s in [*off, *(s for s, _ in cut)]}
        return coach_pain.out_of_date(self.pain, ids, sessions, _today())

    async def _retire_cards(self, schedule_ids: Iterable[Any]) -> None:
        """Cards from before that change the same sessions are out of date once a new one is made: a week off proposed before
        the test run must not be confirmed on top of the lighter one, nor a card on top of the one that corrects it."""
        ids = {str(x) for x in schedule_ids if x}
        for r in self.waiting_cards:
            args = r.get("args") or {}
            if any(str(s.get("schedule_id")) in ids for s in [args, *(args.get("steps") or [])] if isinstance(s, Mapping)):
                if await store.store_async(store.chat_claim_action, r["id"], self.person, "expired"):
                    await self.emit("retired", {"id": r["id"]})   # its Confirm goes from the screen at once

    async def _run_read(self, details: Any, activity_id: Any, plan: Any) -> str:
        """What the run review works out by rule, put under a run the model looked up itself (Dec 22): the work reps
        apart from the warm-up and cool-down, the session it was planned as, and the last ones like it. So a question
        about a run is answered from the same reading however it was worded, in any language. "" when it isn't a run."""
        aid = coach_review.run_id(activity_id)
        if aid is None or not isinstance(details, dict):
            return ""

        async def held() -> Any:
            return details

        try:
            today = _today()
            raw = await asyncio.wait_for(coach_review.gather(
                coach_review.ReviewAsk(aid, None, "tool"), coach_review.Held(plan, None, None, None), person=self.user_token,
                today=today, seconds=min(5, self.cfg["tool_timeout"]), details=held()), max(1.0, min(6.0, self.left())))
            block = coach_review.run_part(raw, today)
        except asyncio.TimeoutError:
            return ""
        except Exception as exc:  # noqa: BLE001 - the run's own figures are still there
            log.info("run reading not added: %s", type(exc).__name__)
            return ""
        if not block:
            return ""
        if app_routes._APP_MILES.get():
            block = share_mod.miles_text(block)
        _track("coach_run_read_added", {"on_plan": coach_review.find_row(plan, aid) is not None})
        return "\n\n" + block

    async def _propose(self, thread: int, tid: str, name: str, args: dict[str, Any], plan: Any) -> tuple[str, str, bool]:
        """Store a write as a proposed change and show its card. Nothing reaches Garmin here."""
        if name in NOTE_WRITES:
            try:
                args, summary = note_proposal(name, args, self.person, plan)
            except coach_memory.NoteError as exc:
                _track("chat_tool_called", {"tool": name, "ok": False})
                return tid, json.dumps({"error": str(exc)}), True
            action_id = await store.store_async(store.chat_add, thread, self.person, "action", "pending", summary, tool=name, args=args)
            _track("chat_tool_called", {"tool": name, "ok": True, "proposed": True})
            self.proposed_tools.add(name)
            self._card_later({"id": action_id, "tool": name, "text": summary, "status": "pending"})
            return tid, json.dumps({"status": "proposed", "summary": summary,
                                    "note": "Nothing is saved yet. The runner sees this on a card and taps Save or "
                                            "Not now. Say in one short sentence what you proposed. No reason unless they asked for one, and nothing you said before calling this. The card says the rest."}), False
        preview = None
        if name in PREVIEWED:
            # Asking without confirm only reads back what would go (server.delete_workout, remove_plan).
            args = {k: v for k, v in args.items() if k != "confirm"}
            preview = await asyncio.wait_for(_fn(name)(**args), max(1.0, min(self.cfg["tool_timeout"], self.left())))
            if not isinstance(preview, dict) or preview.get("error") or not preview.get("confirmation_required"):
                _track("chat_tool_called", {"tool": name, "ok": False})
                said = preview if isinstance(preview, dict) else {"error": "No answer from Garmin."}
                return tid, _compact(name, said, self.cfg["tool_result_chars"], _today()), True
            # The stored call is the one that will run: with the confirm Garmin's preview asked for.
            if name == "delete_workout":
                args["confirm"] = preview.get("name") or ""
            else:
                args["confirm"] = preview.get("label") or args.get("label")
        if name in CREW_WRITES:
            # The card's Confirm is the yes that confirm stands for in MCP: stored with the call, and
            # with the crew it was proposed for, checked again on Confirm.
            args = crew_pin(name, crew_confirm(name, args), crews.mine())
        card: dict[str, Any] = {}
        if name == "create_workout" and _running(args):
            # Checked whole before any card: an unfinished workout goes back to be completed, never out.
            made = await checked_workout(args)
            if made.get("error"):
                _track("chat_tool_called", {"tool": name, "ok": False, "invalid": True})
                return tid, json.dumps(made), True
            args, card = made["args"], {"workout": made["workout"], "date": made["date"]}
        if name == "create_strength_workout":
            # The exercise names too: found out on Confirm, the runner has a failed card and nobody to fix it.
            try:
                build_strength_workout(str(args.get("name") or ""), args.get("exercises") or [], args.get("description"))
            except WorkoutError as exc:
                _track("chat_tool_called", {"tool": name, "ok": False, "invalid": True})
                return tid, json.dumps({"error": str(exc)}, ensure_ascii=False), True
        summary = await summarise(name, args, plan, preview)
        if app_routes._APP_MILES.get():
            summary = share_mod.miles_text(summary)  # the card a runner confirms says miles too
        try:
            diff = await change_diff(name, args, plan)
        except Exception as exc:  # noqa: BLE001 - the card goes out with its words alone
            log.info("chat change diff not made: %s", type(exc).__name__)
            diff = None
        if diff:
            card["diff"] = diff
            args = {**args, DIFF_KEY: diff}
        step = _one_step(name, args, plan)
        review = await _app_review(step, plan, max(1.0, min(self.cfg["tool_timeout"], self.left()))) if step else None
        if review:
            card[REVIEW_KEY] = review
            args = {**args, REVIEW_KEY: review}
        if self.hurts and name in RESTS:
            args = {**args, PAIN_KEY: self.card_by}
        action_id = await store.store_async(store.chat_add, thread, self.person, "action", "pending", summary, tool=name, args=args)
        _track("chat_tool_called", {"tool": name, "ok": True, "proposed": True})
        self.proposed_tools.add(name)
        self._card_later({"id": action_id, "tool": name, "text": summary, "status": "pending", **card})
        return tid, json.dumps({"status": "proposed", "summary": summary,
                                "note": "Nothing has changed yet. The runner sees this on a card and taps Confirm or "
                                        "Decline. Say in one short sentence what you proposed. No reason unless they asked for one, and nothing you said before calling this. The card says the rest."}), False

    async def _straight_away(self, steps: list[dict[str, Any]], plan: Any, told: bool) -> bool:
        """Whether this change is made now rather than put on a card: a quick reschedule the runner asked for
        (coach_direct.why_card), on days their own notes allow, in an app that can show the Undo."""
        if not self.direct:
            return False
        why = coach_direct.why_card(steps, plan, _today(), self.text) or (None if told else "not_asked")
        if not why:
            for name, args in coach_several.calls(steps):
                if await store.store_async(_day_problem, name, args, self.person, plan):
                    why = "day_limit"
                    break
        if why:
            _track("coach_change_carded", {"why": why, "steps": len(steps)})
        return not why

    async def _make_now(self, thread: int, tid: str, name: str, steps: list[dict[str, Any]], plan: Any) -> tuple[str, str, bool]:
        """Make a quick reschedule and show it as done, with Undo. The card goes out first, as being made. The change
        runs as its own task: once started it finishes and is stored, even if the phone goes or the reply is stopped."""
        text = coach_direct.card_text(steps, _day_text, made=False)
        if app_routes._APP_MILES.get():
            text = share_mod.miles_text(text)
        kept = {"direct": True, "steps": steps}
        action_id = await store.store_async(store.chat_add, thread, self.person, "action", "running", text, tool=name, args=kept)
        shown = {"id": action_id, "tool": name, "text": text, "status": "running", "direct": True}
        await self.emit("made", shown)
        task = asyncio.create_task(_make_direct(action_id, name, steps, kept))
        _MAKING.add(task)
        task.add_done_callback(_MAKING.discard)
        got = await asyncio.wait_for(asyncio.shield(task), max(1.0, self.left()))
        ok = got["status"] != "failed"
        _track("chat_tool_called", {"tool": name, "ok": ok, "direct": True, "steps": len(steps)})
        await self.emit("made", {**shown, "text": got["text"], "status": "done" if ok else "failed", "partial": got["partial"],
                                 "undo": got["undo"]})
        if not ok:
            return tid, json.dumps({"error": f"{got['line']} Say so plainly and don't try it again in this message."}, ensure_ascii=False), True
        self.applied_tools.add(name)
        self.plan_now = coach_direct.moved(plan, steps[:len(got["ids"])], {str(s["schedule_id"]): i for s, i in zip(steps, got["ids"])})
        self.guard.made(name, got["status"], partial=got["partial"])
        # Its days are no new change over a card still waiting (reply_guard.new_change).
        self.guard.card += "\n" + got["text"]
        if got["partial"]:
            return tid, json.dumps({"error": f"{got['line']} Say which part was made and which wasn't."}, ensure_ascii=False), True
        note = ("Made, and read back. Say so in one short line, and that they can undo it on the card. Don't ask them to confirm."
                if got["status"] == "done" else
                "Garmin accepted it, but it couldn't be read back. Say that in one line, and to check their calendar.")
        return tid, json.dumps({"status": "done", "summary": got["text"], "note": note}, ensure_ascii=False), False

    async def _propose_day(self, thread: int, tid: str, args: Mapping[str, Any], plan: Any) -> tuple[str, str, bool]:
        """One day's run in place of another, on one card (Dec 23). Asked for a shorter run, the model made a second one,
        took the run off, or changed the workout behind weeks of runs: here Daash makes the pair."""
        def no(why: str, **more: Any) -> tuple[str, str, bool]:
            _track("chat_tool_called", {"tool": CHANGE_DAY, "ok": False, **more})
            return tid, json.dumps({"error": why}, ensure_ascii=False), True

        if self._offering():
            return no("A review offers one change from the list Daash checked. Say this as a suggestion.", blocked="plan_rules")
        if self.proposed_tools & {"create_workout", "update_workout", "unschedule_workout", CHANGE_DAY}:
            return no("That day's change is proposed already. One card is enough.", blocked="one_off")
        day = _iso_day(args.get("date"))
        there = [s for s in coach_offers.sessions(plan) if day and str(s.get("date"))[:10] == day
                 and (s.get("sport") or "run") in ("run", "running") and s.get("schedule_id")
                 and (not args.get("schedule_id") or str(s["schedule_id"]) == str(args["schedule_id"]))]
        if not there:
            return no("There's no planned run on that day in the plan Daash read. To add one, use create_workout.")
        if len(there) > 1:
            return no("That day has two runs. Say which with its schedule_id: "
                      + ", ".join(f"{app_routes._display(s.get('name'))} is {s['schedule_id']}" for s in there) + ".")
        old = there[0]
        if str(old.get("status") or "").startswith("done"):
            return no("That run is already done, so it stays. Talk about what comes next.", blocked="done")
        if day < _today().isoformat():
            return no("That day has passed.")
        if old.get("type") == "race":
            return no("That is a race: its day and distance aren't Coach's to change.", blocked="plan_rules")
        made = await checked_workout({"name": args.get("name"), "steps": args.get("steps"), "sport": "running", "date": day})
        if made.get("error"):
            return no(made["error"], invalid=True)
        detail = "; ".join(_step_text(s) for s in made["args"]["steps"])
        steps = coach_several.replacement(old, made["args"], detail, app_routes._display)
        answer = await self._card_for(thread, tid, steps, plan)
        self.proposed_tools.add(CHANGE_DAY)
        # An earlier card that changes the same run is out of date: confirmed after this one, the day would hold two runs, or none.
        await self._retire_cards([old["schedule_id"]])
        return answer

    async def _propose_hard_days(self, thread: int, tid: str, key: str, args: Mapping[str, Any], plan: Any) -> tuple[str, str, bool]:
        """The hard sessions on other weekdays, for the weeks ahead (Dec 23): Daash works out the moves, one card."""
        def no(why: str, **more: Any) -> tuple[str, str, bool]:
            _track("chat_tool_called", {"tool": coach_days.TOOL, "ok": False, **more})
            return tid, json.dumps({"error": why}, ensure_ascii=False), True

        if self._offering():
            return no("A review offers one change from the list Daash checked. Say this as a suggestion.", blocked="plan_rules")
        if self.proposed_tools & {coach_several.TOOL, "move_session"}:
            return no("There is a card with moves in this reply already. One card is enough.", blocked="clash")
        try:
            found = coach_days.arrange(args, plan, _today())
        except coach_several.Refused as exc:
            return no(str(exc))
        if not found.moves:
            left = " ".join(f"The week of {d.isoformat()} stays as it is: {why}." for d, why in found.left)
            return no(f"Nothing to move from next week on: the plan's weeks already fit those days, or none can. {left}".strip())
        if len(found.moves) == 1:
            move = {k: v for k, v in found.moves[0].items() if k != "action"}
            answer = await self._propose(thread, tid, "move_session", move, plan)
        else:
            answer = await self._propose_several(thread, tid, key, {"changes": found.moves}, plan, days=True)
        if answer[2]:
            return answer
        _track("coach_hard_days", {"weeks": len(found.weeks), "moves": len(found.moves), "later": len(found.later), "left": len(found.left)})
        return tid, json.dumps({**json.loads(answer[1]), "covers": coach_days.told(found, plan, _today())}, ensure_ascii=False), False

    async def _propose_several(self, thread: int, tid: str, key: str, args: Mapping[str, Any], plan: Any,
                               told: bool = False, days: bool = False) -> tuple[str, str, bool]:
        """Store a list of changes as one proposed change with one card (Dec 22). Nothing reaches Garmin here.
        days: the runner named the weekdays (coach_days), so a clash is said beside the card, not sent back."""
        name, today = coach_several.TOOL, _today()

        def no(why: str, blocked: str | None = None) -> tuple[str, str, bool]:
            _track("chat_tool_called", {"tool": name, "ok": False, **({"blocked": blocked} if blocked else {})})
            return tid, json.dumps({"error": why}, ensure_ascii=False), True

        try:
            steps = coach_several.settle(args, plan, today, app_routes._display)
            await asyncio.wait_for(_name_steps(steps), max(1.0, min(self.cfg["tool_timeout"], self.left())))
        except coach_several.Refused as exc:
            return no(str(exc))
        except asyncio.TimeoutError:
            return no("Garmin took too long to read those workouts. Nothing was proposed.")
        if not self.day_asked:
            why = None if days else coach_several.concern(steps, plan, today)
            limits = [await store.store_async(_day_problem, n, a, self.person, plan) for n, a in coach_several.calls(steps)]
            limits = [x for x in limits if x]
            if why or limits:
                self.day_asked = True
                self.seen.discard(key)
                return no(limits[0] if limits else f"Not proposed yet. {why} Propose a list that avoids it. Only if the runner has "
                          "clearly asked for exactly this, make the same call again.", "day_limit" if limits else "plan_rules")
        if await self._straight_away(steps, plan, told):
            return await self._make_now(thread, tid, name, steps, plan)
        return await self._card_for(thread, tid, steps, plan)

    async def _card_for(self, thread: int, tid: str, steps: list[dict[str, Any]], plan: Any) -> tuple[str, str, bool]:
        """One card for a list of changes, settled and checked."""
        name = coach_several.TOOL
        summary = coach_several.card_text(steps, _day_text)
        if app_routes._APP_MILES.get():
            summary = share_mod.miles_text(summary)
        days = [_diff_day(*d) for d in coach_several.diff(steps, plan, app_routes._display)]
        view = await _app_review(steps, plan, max(1.0, min(self.cfg["tool_timeout"], self.left())))
        action_id = await store.store_async(store.chat_add, thread, self.person, "action", "pending", summary, tool=name,
                                            args={"steps": steps, DIFF_KEY: days, **({REVIEW_KEY: view} if view else {}),
                                                  **({PAIN_KEY: self.card_by} if self.hurts else {})})
        _track("chat_tool_called", {"tool": name, "ok": True, "proposed": True, "steps": len(steps)})
        self.proposed_tools.add(name)
        self._card_later({"id": action_id, "tool": name, "text": summary, "status": "pending",
                                    **({"diff": days} if days else {}), **({REVIEW_KEY: view} if view else {})})
        return tid, json.dumps({"status": "proposed", "summary": summary,
                                "note": "Nothing has changed yet. The runner sees the whole list on one card and taps Confirm "
                                        "or Decline for all of it. Say in one short sentence what you proposed. No reason unless they asked for one, and nothing you said before calling this. The card says the rest."},
                               ensure_ascii=False), False


async def _name_steps(steps: list[dict[str, Any]]) -> None:
    """Give each added or deleted workout its name, read from Garmin, so the card says what it is."""
    async def one(step: dict[str, Any]) -> None:
        if step["action"] == "delete":
            # Asked without confirm it only reads back what would go (server.delete_workout).
            got = await _fn("delete_workout")(workout_id=step["workout_id"])
            if not isinstance(got, Mapping) or got.get("error") or not got.get("name"):
                raise coach_several.Refused(f"There's no workout {step['workout_id']} to delete. Check list_workouts.")
            # The exact name is the delete's own yes; the card shows it without the plan's tag.
            step["confirm"], step["name"] = str(got["name"]), app_routes._display(got["name"])
        elif step["action"] == "add":
            name = await _workout_name(step["workout_id"])
            if name == f"workout {step['workout_id']}":
                raise coach_several.Refused(f"There's no workout {step['workout_id']} to add. Check list_workouts.")
            step["name"] = name

    await asyncio.gather(*(one(s) for s in steps))


# Replies being written now: person -> when theirs started. One a person, and at most
# env()["max_turns"] in all, so the map never holds more than that many small entries. A slot is
# freed when its stream ends; one whose stream never started (the phone went before the first
# byte) is taken back once it is older than any turn can run. A BoundedDict like every per-person
# map in memory (bounded.py), so even a ceiling set far too high can't make it grow for ever.
_TURNS: BoundedDict = BoundedDict(1000)
BUSY_PERSON = "Your last message is still being answered. Send this one when it's finished."
BUSY_SERVER = "Coach is busy right now. Try again in a minute."


def _take_turn(person: str, cfg: Mapping[str, Any]) -> str | None:
    """Reserve this person's one reply slot: None when it's theirs, else why not ("person" or "server")."""
    now = time.monotonic()
    stale = now - (cfg["turn_timeout"] + 30)
    for who in [w for w, at in list(_TURNS.items()) if at < stale]:
        _TURNS.pop(who, None)
    if person in _TURNS:
        return "person"
    if len(_TURNS) >= cfg["max_turns"]:
        return "server"
    _TURNS[person] = now
    return None


def _free_turn(person: str, started: float) -> None:
    if _TURNS.get(person) == started:
        _TURNS.pop(person, None)


async def _stream(turn: Turn) -> AsyncIterator[bytes]:
    """The answer as it's written. If the phone goes, the turn stops and what was said is saved."""
    started = _TURNS.get(turn.person)
    task = asyncio.create_task(turn.run())
    try:
        while True:
            chunk = await turn.queue.get()
            if chunk is None:
                break
            yield chunk
    finally:
        try:
            if not task.done():
                task.cancel()
                try:
                    await task
                except BaseException:  # noqa: BLE001 - cancelled on purpose; the turn saved itself
                    pass
        finally:
            if started is not None:
                _free_turn(turn.person, started)


# -- running a confirmed change ------------------------------------------------------

async def execute(name: str, args: Mapping[str, Any]) -> dict[str, Any]:
    """Run one stored change exactly as it was proposed. Raises nothing: an error is an answer.

    Not checked against a niggle here (server.NIGGLE_CHECK, Dec 31): they heard the advice before the card, and confirmed it."""
    args = _stored(args)
    check = server_mod.NIGGLE_CHECK.set("none")
    try:
        if name == "move_session":
            return await app_routes.move(str(args["date"]), str(args["to"]), args.get("schedule_id"))
        if name == "count_run":
            from . import official

            return await app_routes.match_apply(official.current() or "", str(args["action"]), str(args["activity_id"]),
                                                args.get("schedule_id"))
        fn = _fn(name)
        if name not in WRITES or fn is None:
            return {"error": f"Unknown change {name}."}
        if name in CREW_WRITES:
            args = dict(args)
            stale = crew_still(name, args.pop(CREW_PIN, None), args, crews.mine())
            if stale:
                return {"error": stale}
        return await fn(**args)
    except app_routes.EditError as exc:
        return {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - reported on the card, never a crash
        log.exception("chat change %s failed", name)
        return {"error": f"Garmin didn't take that ({type(exc).__name__})."}
    finally:
        server_mod.NIGGLE_CHECK.reset(check)


# -- reading a confirmed change back ------------------------------------------------------
# "Done" was said on the write's own success. Now, after Confirm, the change is read back with the
# matching read tool and the thread says what the read-back shows. The write is never run again: a
# read-back that fails or times out says it could not be confirmed, and that is all.

READBACK_SECONDS = 10


class Check:
    """What reading a change back showed: confirmed, differs, unreadable or unchecked."""

    def __init__(self, status: str, detail: str = "", where: str = "Garmin") -> None:
        self.status, self.detail, self.where = status, detail, where

    @property
    def verified(self) -> str:
        return {"confirmed": "yes"}.get(self.status, self.status)


def _gone(answer: Any) -> bool:
    return isinstance(answer, Mapping) and bool(answer.get("error")) and "no workout" in str(answer["error"]).lower()


def _on_day(card: Any, workout_id: Any = None, schedule_id: Any = None) -> bool | None:
    """Whether a day's session card (get_session) holds this workout or schedule entry: True, False, or
    None when the day has more than one session and the card can't say."""
    if not isinstance(card, Mapping) or card.get("error"):
        return None
    main = card.get("session") if isinstance(card.get("session"), Mapping) else None
    if card.get("rest") or not main:
        return False
    if (workout_id and str(main.get("workout_id")) == str(workout_id)) or (
            schedule_id and str(main.get("schedule_id")) == str(schedule_id)):
        return True
    return None if card.get("also") else False


def _same_name(a: Any, b: Any) -> bool:
    return app_routes._display(a).strip().lower() == app_routes._display(b).strip().lower()


async def _read(name: str, **kwargs: Any) -> Any:
    fn = _fn(name)
    if fn is None:
        raise RuntimeError(f"no {name}")
    return await fn(**kwargs)


def _placed(card: Any, workout_id: Any, schedule_id: Any, day: str) -> Check:
    found = _on_day(card, workout_id, schedule_id)
    if found is None:
        return Check("unreadable", "")
    if found:
        return Check("confirmed", f"it's on {_day_text(day)}")
    return Check("differs", f"{_day_text(day)} doesn't show it")


def _mmss_s(text: Any) -> int | None:
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(text))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _mid(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _sent_steps(steps: Any) -> list[tuple] | None:
    """The steps an update sent, as (kind, amount, target) leaves and ("repeat", times, [...]) groups;
    None when they are not in the shape create_workout takes."""
    if not isinstance(steps, list) or not steps:
        return None
    out: list[tuple] = []
    for s in steps:
        if not isinstance(s, Mapping):
            return None
        kind = str(s.get("type") or "").lower()
        if kind == "repeat":
            inner = _sent_steps(s.get("steps"))
            if inner is None:
                return None
            out.append(("repeat", int(s.get("times") or 1), inner))
            continue
        if s.get("duration_seconds"):
            amount: Any = ("t", float(s["duration_seconds"]))
        elif s.get("distance_meters"):
            amount = ("d", float(s["distance_meters"]))
        elif s.get("until_lap"):
            amount = ("lap", 0.0)
        else:
            amount = None
        target: Any = None
        if s.get("pace") is not None:
            raw = s["pace"] if isinstance(s["pace"], (list, tuple)) else [s["pace"]]
            mid = _mid([v for v in (_mmss_s(x) for x in raw) if v is not None])
            target = ("pace", mid)
        elif s.get("hr") is not None:
            hr = s["hr"]
            vals = [float(v) for v in hr if isinstance(v, (int, float))] if isinstance(hr, (list, tuple)) else []
            target = ("hr", _mid(vals) if len(vals) == 2 else None)
        elif s.get("power") is not None:
            target = ("power", None)
        out.append(("interval" if kind in ("interval", "other", "") else kind, amount, target))
    return out


def _read_steps(steps: Any) -> list[tuple] | None:
    """The same shape from get_workout's steps: kind, "15 min" / "1 km" amounts, "4:00–4:10" targets."""
    if not isinstance(steps, list) or not steps:
        return None
    out: list[tuple] = []
    for s in steps:
        if not isinstance(s, Mapping):
            return None
        if s.get("kind") == "repeat":
            inner = _read_steps(s.get("steps"))
            if inner is None:
                return None
            out.append(("repeat", int(s.get("times") or 1), inner))
            continue
        text, amount = str(s.get("amount") or ""), None
        if m := re.fullmatch(r"([\d.]+) min", text):
            amount = ("t", float(m.group(1)) * 60)
        elif m := re.fullmatch(r"(\d+) s", text):
            amount = ("t", float(m.group(1)))
        elif m := re.fullmatch(r"(\d+):(\d{2})", text):
            amount = ("t", int(m.group(1)) * 60 + int(m.group(2)))
        elif m := re.fullmatch(r"([\d.]+) km", text):
            amount = ("d", float(m.group(1)) * 1000)
        elif m := re.fullmatch(r"([\d.]+) m", text):
            amount = ("d", float(m.group(1)))
        elif text == "until lap":
            amount = ("lap", 0.0)
        tgt, target = str(s.get("target") or "").replace("–", "-"), None
        if m := re.fullmatch(r"(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})", tgt):
            target = ("pace", (int(m.group(1)) * 60 + int(m.group(2)) + int(m.group(3)) * 60 + int(m.group(4))) / 2)
        elif m := re.fullmatch(r"(\d+)-(\d+) bpm", tgt):
            target = ("hr", (int(m.group(1)) + int(m.group(2))) / 2)
        elif "bpm" in tgt or tgt.startswith("HR zone"):
            target = ("hr", None)
        elif tgt.endswith(" W"):
            target = ("power", None)
        out.append(("interval" if s.get("kind") in ("interval", "other") else str(s.get("kind")), amount, target))
    return out


def _steps_differ(sent: list[tuple], read: list[tuple], path: str = "") -> str | None:
    """Where the steps read back are not the steps sent, or None when they match: the same structure, the same
    amounts, the same kind of target, and a pace or heart rate target within a few seconds or beats."""
    if len(sent) != len(read):
        return f"it has {len(read)} steps{path}, not {len(sent)}"
    for i, (a, b) in enumerate(zip(sent, read), 1):
        if a[0] != b[0]:
            return f"step {i} is a {b[0]}, not a {a[0]}"
        if a[0] == "repeat":
            if a[1] != b[1]:
                return f"step {i} repeats {b[1]} times, not {a[1]}"
            nested = _steps_differ(a[2], b[2], f" inside step {i}")
            if nested:
                return nested
            continue
        if a[1] is not None and b[1] is not None and (a[1][0] != b[1][0] or abs(a[1][1] - b[1][1]) > max(2.0, 0.02 * a[1][1])):
            return f"step {i} lasts differently{'' if not path else path}"
        if (a[2] is None) != (b[2] is None) or (a[2] and b[2] and a[2][0] != b[2][0]):
            return f"step {i} has a different target{'' if not path else path}"
        if a[2] and b[2] and a[2][1] is not None and b[2][1] is not None:
            tolerance = 6.0 if a[2][0] == "pace" else 4.0
            if abs(a[2][1] - b[2][1]) > tolerance:
                return f"step {i} has a different {a[2][0]} target{'' if not path else path}"
    return None


async def _readback(name: str, args: Mapping[str, Any], result: Mapping[str, Any]) -> Check:
    if name == "create_workout":
        wid = result.get("workout_id")
        got = await _read("get_workout", workout_id=int(wid)) if wid else None
        if not isinstance(got, Mapping) or got.get("error"):
            return Check("differs", "the workout isn't in your Garmin workouts")
        if args.get("name") and not _same_name(got.get("name"), args.get("name")):
            return Check("differs", f"it's saved as “{app_routes._display(got.get('name'))}”")
        if result.get("schedule_error"):
            return Check("differs", "it's saved, but not on the calendar")
        if args.get("date"):
            sched = result.get("scheduled") if isinstance(result.get("scheduled"), Mapping) else {}
            day = str(sched.get("scheduled_for") or args["date"])
            return _placed(await _read("get_session", date=day), wid, sched.get("schedule_id"), day)
        return Check("confirmed", "it's in your Garmin workouts")
    if name == "schedule_workout":
        day = str(result.get("scheduled_for") or args.get("date"))
        return _placed(await _read("get_session", date=day), args.get("workout_id"), result.get("schedule_id"), day)
    if name == "unschedule_workout":
        day = result.get("date") or args.get("date")
        if not day:
            return Check("unchecked")
        card = await _read("get_session", date=str(day))
        if not isinstance(card, Mapping) or card.get("error"):
            return Check("unreadable")
        still = (card.get("session") or {}).get("schedule_id") if isinstance(card.get("session"), Mapping) else None
        gone_id = result.get("unscheduled") or args.get("schedule_id")
        if gone_id and still and str(still) == str(gone_id):
            return Check("differs", f"{_day_text(day)} still shows it")
        return Check("confirmed", f"it's off {_day_text(day)}")
    if name == "move_session":
        target = str(result.get("date") or args.get("to"))
        checked = _placed(await _read("get_session", date=target), None, result.get("schedule_id"), target)
        if checked.status == "confirmed" and args.get("schedule_id"):
            old = await _read("get_session", date=str(args.get("date")))
            if _on_day(old, None, args.get("schedule_id")):
                return Check("differs", f"{_day_text(args.get('date'))} still shows the old one")
        return checked
    if name == "update_workout":
        got = await _read("get_workout", workout_id=int(args["workout_id"]))
        if not isinstance(got, Mapping) or got.get("error"):
            return Check("differs", "the workout can't be read back")
        if args.get("name") and not _same_name(got.get("name"), args.get("name")):
            return Check("differs", f"its name reads “{app_routes._display(got.get('name'))}”")
        if args.get("description") and str(got.get("description") or "").strip() != str(args["description"]).strip():
            return Check("differs", "its description reads differently")
        if args.get("steps"):
            # Steps are compared step by step: structure, amounts and targets. When they cannot be compared
            # (nothing read back, or a shape this does not know), the change is not called confirmed.
            sent, read = _sent_steps(args["steps"]), _read_steps(got.get("steps"))
            if sent is None or read is None:
                return Check("unchecked" if sent is None else "unreadable", "")
            why = _steps_differ(sent, read)
            if why:
                return Check("differs", why)
            return Check("confirmed", "its steps read back as sent")
        if args.get("name") or args.get("description"):
            return Check("confirmed", "the workout reads as changed")
        return Check("unchecked")
    if name == "delete_workout":
        got = await _read("get_workout", workout_id=int(args["workout_id"]))
        if _gone(got):
            return Check("confirmed", "it's gone from your Garmin workouts")
        return Check("differs", "it's still in your Garmin workouts") if isinstance(got, Mapping) and not got.get("error") \
            else Check("unreadable")
    if name == "create_plan":
        label = ((result.get("current_plan") or {}) if isinstance(result.get("current_plan"), Mapping) else {}).get("label") \
            or args.get("label")
        made = (result.get("created") or {}).get("sessions_created") if isinstance(result.get("created"), Mapping) else None
        if not label or made is None:
            return Check("unchecked")
        got = await _read("get_plan", label=str(label))
        if not isinstance(got, Mapping) or got.get("error"):
            return Check("differs", "the plan can't be read back")
        have = got.get("sessions_total")
        if have is None or int(have) != int(made):
            return Check("differs", f"the calendar shows {have if have is not None else 'no'} sessions, not {made}")
        return Check("confirmed", f"all {made} sessions are on the calendar")
    if name == "remove_plan":
        label = str(result.get("label") or args.get("label") or "")
        got = await _read("get_plan", label=label)
        if isinstance(got, Mapping) and got.get("error"):
            # Only "there is no such plan" says it is gone; a timeout or an outage says nothing.
            if re.match(r"\s*no plan\b", str(got["error"]), re.I):
                return Check("confirmed", "it's off the calendar")
            return Check("unreadable")
        if not isinstance(got, Mapping):
            return Check("unreadable")
        ahead = sum(1 for sess in coach_review._sessions(got) if str(sess.get("date"))[:10] >= _today().isoformat())
        return Check("confirmed", "it's off the calendar") if not ahead else Check("differs", f"{ahead} sessions are still on the calendar")
    if name in ("join_crew", "leave_crew", "update_crew"):
        mine = crews.mine()
        if name == "join_crew":
            just = result.get("just") if isinstance(result.get("just"), Mapping) else {}
            ok = bool(mine) and (not just.get("crew") or mine.get("name") == just.get("crew"))
            return Check("confirmed", "you're in the crew", "Daash") if ok else Check("differs", "you're not in that crew", "Daash")
        if name == "leave_crew":
            return Check("confirmed", "you're out of the crew", "Daash") if not mine else Check("differs", "you're still in a crew", "Daash")
        if args.get("crew_name") is not None:
            ok = bool(mine) and _crew_text(args["crew_name"], crews.CREW_NAME_MAX) == mine.get("name")
            return Check("confirmed", "the crew has its new name", "Daash") if ok else Check("differs", "the crew's name is different", "Daash")
        return Check("unchecked", "", "Daash")
    return Check("unchecked")


async def readback(name: str, args: Mapping[str, Any], result: Mapping[str, Any]) -> Check:
    """Read a confirmed change back; never raises, never re-runs the write."""
    try:
        return await asyncio.wait_for(_readback(name, args, result), READBACK_SECONDS)
    except Exception as exc:  # noqa: BLE001 - an unreadable change is said so, not guessed
        log.info("chat read-back of %s failed: %s", name, type(exc).__name__)
        return Check("unreadable", "", "Daash" if name in CREW_WRITES else "Garmin")


def _checked_line(line: str, check: Check | None) -> str:
    """The thread's line for a change, with what the read-back showed. A bare "Done." is only said
    when it was read back and matched."""
    if check is None:
        return line
    rest = line[len("Done."):].strip() if line.startswith("Done.") else line
    who = check.where
    if check.status == "confirmed":
        return f"Done, and I checked it{' on Garmin' if who == 'Garmin' else ''}. {rest}".strip() if line.startswith("Done.") \
            else f"{line} (Checked: {check.detail}.)"
    if check.status == "differs":
        return (f"{who} accepted the change, but reading it back shows something different: {check.detail}. "
                f"Check your {'calendar' if who == 'Garmin' else 'crew'} before asking again. {rest}").strip()
    if check.status == "unreadable":
        return (f"{who} accepted the change, but I couldn't read it back just now to confirm it. "
                f"Check your {'calendar' if who == 'Garmin' else 'crew'}. {rest}").strip()
    return f"{who} accepted it. {rest}".strip() if line.startswith("Done.") else line


def _result_line(name: str, result: Mapping[str, Any], check: Check | None = None) -> str:
    """What the thread says once a change has run, ids included so the model can use them next.
    With `check` (the read-back), what the read-back showed."""
    return _checked_line(_plain_result_line(name, result), check)


def _plain_result_line(name: str, result: Mapping[str, Any]) -> str:
    if name in ("join_crew", "update_crew", "leave_crew"):
        return _crew_result_line(name, result)
    if result.get("error"):
        return f"Garmin didn't take it: {result['error']}"
    if result.get("message"):
        return str(result["message"])
    said = []
    scheduled = result.get("scheduled")
    day = (scheduled.get("scheduled_for") if isinstance(scheduled, dict) else None) or result.get("scheduled_for") \
        or (result.get("date") if name == "schedule_workout" else None)
    if day:
        said.append(f"It's on your calendar for {_day_text(day)} and goes to your watch at its next sync.")
    elif isinstance(scheduled, (list, int)) and not isinstance(scheduled, bool):
        said.append(f"{len(scheduled) if isinstance(scheduled, list) else scheduled} sessions are on your calendar.")
    if result.get("removed") is not None:
        said.append(f"{result['removed']} sessions came off.")
    if result.get("deleted"):
        said.append("Deleted.")
    ids = ", ".join(f"{k.replace('_', ' ')} {result[k]}" for k in ("workout_id", "schedule_id", "label")
                    if isinstance(result.get(k), (int, str)) and result.get(k) != "")
    return " ".join(["Done."] + said) + (f" ({ids})" if ids else "")


def _crew_result_line(name: str, result: Mapping[str, Any]) -> str:
    """A crew change, once run (Nov 29): a crew is Daash's, not Garmin's, so its refusals say so."""
    if result.get("error") or result.get("needs_confirmation"):
        return f"That didn't go through: {result.get('error') or 'the crew needs a yes first.'}"
    if name == "join_crew":
        just = result.get("just") if isinstance(result.get("just"), Mapping) else {}
        if just.get("action") == "started":
            return (f"Done. You've started “{just.get('crew')}”. Share the code {just.get('code')} with friends "
                    "to invite them: they tell their Daash the code to join.")
        return f"Done. You're in “{just.get('crew') or 'the crew'}”. Your runs show on its week."
    if name == "leave_crew":
        return f"Done. You've left “{result.get('left')}”." + (
            " Nobody else was in it, so the crew is deleted." if result.get("crew_deleted") else "")
    if result.get("page_url"):
        return f"Done. The crew's page is on: {result['page_url']} (pin it in the group chat's description)."
    if result.get("group_link") == "off":
        return "Done. The crew's page is off, and its old link no longer works."
    changed = [str(c) for c in result.get("changed") or []]
    return "Done. Changed " + (", ".join(changed) if changed else "nothing") + "."


# -- routes ----------------------------------------------------------------------
# Registered before app.py's own files, whose catch-all would otherwise answer first.

def _gate() -> tuple[str, str] | None:
    token = _who()
    if not token or not enabled_for(token):
        return None
    return token, _person(token)


async def _body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


# Deprecated (3 Dec 2026): Plus is gone and everything is free. Native builds from before the restyle
# (PR #58) read a `plus` flag here and lock their Plus screens, the Coach's daily limit and the widgets
# without it; `true` keeps them fully unlocked. Nothing current reads it (the PWA reads only chat and
# coach; today's native app dropped the flag). TODO(2027-03-01): remove once no pre-restyle native
# build is in use (one release after the restyle ships), with native.LEGACY_ENTITLEMENT.
LEGACY_UNLOCKED: dict[str, Any] = {"plus": True}


@mcp.custom_route(app_routes.API_PREFIX + "features", methods=["GET"])
async def api_features(request: Request) -> Response:
    """What this person's app shows beyond the usual: the coach (chat) for everyone who has it
    (enabled_for), with coach_enabled always a plain true or false, and the deprecated `plus` for
    everyone (LEGACY_UNLOCKED)."""
    if not enabled_for(_who()):
        return app_routes._json({"coach_enabled": False, **LEGACY_UNLOCKED})
    # coach: the top bar's Ask the coach question, worded with the other asks (app.py).
    return app_routes._json({"chat": True, "coach_enabled": True, "coach": {"text": app_routes.TRAINING_COACH},
                             **LEGACY_UNLOCKED})


@mcp.custom_route(PREFIX, methods=["GET"])
async def api_chat(request: Request) -> Response:
    """The active thread, for the Chat screen."""
    gate = _gate()
    if gate is None:
        return _not_found()
    app_routes.about_request(request)
    _, person = gate
    thread = await store.store_async(store.chat_thread, person)
    rows = await store.store_async(store.chat_messages, thread, limit=100)
    _track("chat_opened", {"messages": len(rows)})
    token = gate[0]
    lang = await store.store_async(store.language_of, token)
    shown = [r for r in rows if r["role"] != "assistant" or r.get("content") or r["status"] != "streaming"]
    views = [_view(r) for r in shown]
    await _latest_extras(shown, views, person, lang)
    answer = {"messages": views, "starters": coach_followups.starters(STARTERS, _today(), lang), "intro": app_layout.COACH_INTRO}
    # Dec 21: Daash Pro's state. The native apps' has no prices or checkout links (pro.app_view).
    found = await store.store_async(pro.opened, token, person, None, app_routes.pro_platform(request))
    if found:
        answer["pro"] = found
    # Today's messages (Dec 31), for every platform, where the day has fewer than everyone's cap or they are on Pro.
    allowance = await store.store_async(pro.allowance, token, person, env()["daily_cap"])
    if allowance:
        answer["allowance"] = allowance
    return app_routes._json(answer)


def feel_view(person: str, activity_id: Any) -> dict[str, Any]:
    """How a run felt, for the app: {activity_id, level, note}, level and note None when nothing was said."""
    found = run_feel.get(person, activity_id)
    return found or {"activity_id": int(activity_id), "level": None, "note": None}


async def _latest_extras(rows: list[dict[str, Any]], views: list[dict[str, Any]], person: str, lang: str) -> None:
    """The latest reply's chips (Dec 18), and its run's feel when it was a run review. Only the latest reply has
    them, and only while the runner hasn't written since."""
    for row, view in zip(reversed(rows), reversed(views)):
        if row["role"] == "user":
            return
        if row["role"] != "assistant":
            continue
        if row["status"] != "done":
            return
        args = row.get("args") if isinstance(row.get("args"), Mapping) else {}
        kinds = coach_followups.for_day(coach_followups.stored(args), _today(),
                                        last_was_week=args.get("reply_kind") == "weekly_review")
        if kinds:
            view["followups"] = coach_followups.chips(kinds, lang)
        if choices := coach_choice.chips(args, coach_pain.lang_of(str(row.get("content") or ""), lang)):
            view["followups"] = choices
        if str(args.get("review_of") or "").isdigit():
            with contextlib.suppress(Exception):
                view["feel_for"] = await store.store_async(feel_view, person, args["review_of"])
        return


async def _stops(token: str, person: str, text: str, cfg: Mapping[str, Any]) -> str | None:
    """Why a message is answered past the cap and without Pro, for a runner with a tolerance (coach_injury.py): "stop" when it is over
    the safety floor, read with what they said before it, or "answer" when it only says whether to keep a niggle. Neither calls a model."""
    state = await store.store_async(coach_injury.load, person)
    if state is None:
        return None
    thread = await store.store_async(store.chat_thread, person)
    earlier = await store.store_async(store.chat_messages, thread, limit=max(1, cfg["context_messages"]))
    turn = Turn(token, person, text, False)
    turn.injury = state
    turn._pain_talk(earlier)
    if coach_injury.stops(state, text, turn._reported(earlier)):
        return "stop"
    last = coach_choice.last_reply([r for r in earlier if (r.get("created_at") or 0) >= time.time() - ANSWER_WITHIN]) or {}
    offered = last["args"].get(coach_choice.OFFER) if isinstance(last.get("args"), Mapping) else None
    return "answer" if offered and coach_choice.answer(text, offered, True) else None


@mcp.custom_route(PREFIX + "/send", methods=["POST"])
async def api_chat_send(request: Request) -> Response:
    """Send a message; the answer streams back as server-sent events."""
    gate = _gate()
    if gate is None:
        return _not_found()
    app_routes.about_request(request)
    token, person = gate
    body = await _body(request)
    text = str(body.get("text") or "").strip()[:2000]
    if not text:
        return app_routes._json({"error": "Type a message first.", "code": "empty"}, 400)
    cfg = env()
    with contextlib.suppress(Exception):
        await store.store_async(store.chat_prune_maybe)  # conversations are kept 90 days; at most once an hour, from here
    # The daily cap counts from the runner's own midnight (London's where no zone is known); Free's messages from London's (pro.py).
    start_of_day = clock.day_start()
    # Chest pain and the like (Dec 29) is answered past the cap and without Pro: a fixed message, no model call.
    urgent = coach_pain.emergency(text)
    capped = not urgent and (await store.store_async(store.chat_sent_since, person, start_of_day)) >= cfg["daily_cap"]
    refused = None if urgent or capped else await store.store_async(pro.locked, token, person, "coach")
    # The safety floor too, for a runner with a tolerance (Dec 31): the fixed words, with no model call. Read only when it would be refused.
    floor = (capped or refused) and await _stops(token, person, text, cfg)
    if capped and not floor:
        _track("chat_cap_reached", {"cap": cfg["daily_cap"]})
        _track("coach_capped", {"cap": cfg["daily_cap"], "platform": app_routes._platform(request),
                                "lang": (await store.store_async(store.language_of, token))})
        return app_routes._json({"error": f"That's today's limit of {cfg['daily_cap']} messages. "
                                          "It resets at midnight.", "code": "cap"}, 429)
    # Dec 21: Daash Pro (pro.py). Off by default; when on, an account on Free that has used today's messages and
    # without Pro is answered here, before the model is called. The daily cap above applies to Pro too.
    if refused and not floor:
        pro.paywall_hit(person, app_routes.pro_platform(request), refused, "coach")
        return app_routes._json({"error": pro.refused_coach(), "detail": pro.STAYS, "code": "pro_required", "feature": "coach",
                                 "allowance": await store.store_async(pro.allowance, token, person, cfg["daily_cap"])}, 402)
    busy = _take_turn(person, cfg)
    if busy:
        _track("chat_busy", {"reason": busy})
        return app_routes._json({"error": BUSY_PERSON if busy == "person" else BUSY_SERVER, "code": "busy"}, 429)
    # A follow-up chip (Dec 18) is a starter too: its words are one chip's exactly, and it is counted against the
    # daily limit like any message (the cap counts every message sent; a starter is never billed differently).
    followup = coach_followups.kind_of(text, body.get("followup")) if body.get("starter") is True else None
    starter = body.get("starter") is True and (text in STARTERS or followup is not None)
    ask = None
    if body.get("source") == "ask" and not starter:
        where = str(body.get("where") or "")
        ask = {"where": where if WHERE.fullmatch(where) else None, "context": ask_context(body.get("context"))}
    elif not starter:
        ask = native_ask(body.get("context"), text)
    turn = Turn(token, person, text, starter, ask, followup=followup)
    turn.only_fixed = floor == "stop"
    turn.platform = app_routes._platform(request)
    turn.pro_platform = app_routes.pro_platform(request)
    # The app says it can show a change made straight away and its Undo (Dec 22); one that doesn't keeps every card.
    turn.direct = body.get("direct") is True
    return StreamingResponse(_stream(turn), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no",
                                      "X-Daash-Build": app_routes.APP_BUILD})


@mcp.custom_route(PREFIX + "/action", methods=["POST"])
async def api_chat_action(request: Request) -> Response:
    """Confirm or Decline one proposed change, or Undo one made straight away. Confirm runs that exact stored call, once."""
    gate = _gate()
    if gate is None:
        return _not_found()
    _, person = gate
    body = await _body(request)
    decision = str(body.get("decision") or "")
    try:
        action_id = int(body.get("id"))
    except (TypeError, ValueError):
        action_id = 0
    row = (await store.store_async(store.chat_message, action_id, person)) if action_id else None
    if row is None or row["role"] != "action" or decision not in ("confirm", "decline", "applied", "undo"):
        return app_routes._json({"error": "That change isn't there."}, 404)
    if decision == "undo":
        return await _undo(row, action_id, person)
    if decision == "applied":
        # The app sent this workout itself, through its own confirm sheet (/app/api/v1/watch/ops):
        # the proposal is settled without running it again, and the thread is told.
        review = (row["args"] or {}).get(REVIEW_KEY)
        if row["tool"] != "create_workout" and not review:
            return app_routes._json({"error": "That change can't be sent from the app."}, 400)
        if not (await store.store_async(store.chat_claim_action, action_id, person, "done")):
            return _settled((await store.store_async(store.chat_message, action_id, person)))
        args = row["args"] or {}
        line = f"Sent from the app: {args.get('name') or 'the workout'}" + (
            f" on {_day_text(args['date'])}." if args.get("date") else ".")
        if review:
            n = len(args.get("steps") or [1])
            line = ("Changed from the app." if n == 1 else f"Sent from the app: all {n} changes.") + " Your watch follows at its next sync."
        await store.store_async(store.chat_add, (await store.store_async(store.chat_thread, person)), person, "assistant", "done", line)
        _track("chat_write_applied", {"tool": row["tool"]})
        if not review:
            _oneoff_created(row, "app_confirm")
        return app_routes._json({"id": action_id, "status": "done", "message": line, "refresh": True})
    if decision == "decline":
        if not (await store.store_async(store.chat_claim_action, action_id, person, "declined")):
            return _settled((await store.store_async(store.chat_message, action_id, person)))
        _track("chat_write_declined", {"tool": row["tool"]})
        return app_routes._json({"id": action_id, "status": "declined", "message": "Cancelled. Nothing changed."})
    return await _confirm(row, action_id, person)


# A list of changes is started step by step for at most this long, so the app gets its answer while it still waits.
SEVERAL_SECONDS = 40


async def _run_steps(steps: list[dict[str, Any]]) -> tuple[list[tuple[str, dict[str, Any], dict[str, Any]]],
                                                          list[coach_several.Outcome], list[Check]]:
    """Make changes in order, stop at the first that fails, and read back what was made: (what was made, always the
    first ones in the list; how every step ended; what reading each made one back showed)."""
    until = time.monotonic() + SEVERAL_SECONDS
    made: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    results: list[coach_several.Outcome] = []
    for name, args in coach_several.calls(steps):
        if len(made) < len(results) or time.monotonic() >= until:
            results.append(coach_several.Outcome("skipped"))
            continue
        try:
            result = await asyncio.wait_for(execute(name, args), env()["write_timeout"])
        except asyncio.TimeoutError:
            result = {"error": "Garmin took too long to answer, so it may still have gone through."}
        placed = name != "create_workout" or (isinstance(result, dict) and bool(result.get("scheduled")))
        if not isinstance(result, dict) or result.get("error") or result.get("confirmation_required") or not placed:
            # A new run that was saved but not put on its day stops here too, so the old one isn't taken off.
            results.append(coach_several.Outcome("failed", str((result or {}).get("error") or (result or {}).get("schedule_error")
                                                               or "Garmin didn't take it.")))
            continue
        made.append((name, args, result))
        results.append(coach_several.Outcome("sent"))
    checks = await asyncio.gather(*(readback(*m) for m in made))
    for i, check in enumerate(checks):
        results[i] = coach_several.Outcome("done") if check.status == "confirmed" else \
            coach_several.Outcome("sent", check.detail if check.status == "differs" else "")
    return made, results, checks


# Quick reschedules being made: held here so one whose reply was stopped isn't dropped half way.
_MAKING: set[asyncio.Task] = set()


def _readback_word(status: str, checks: list[Check]) -> str:
    return "yes" if status == "done" else "differs" if any(c.status == "differs" for c in checks) else "no"


async def _make_direct(action_id: int, name: str, steps: list[dict[str, Any]], kept: Mapping[str, Any]) -> dict[str, Any]:
    """Make a quick reschedule and settle its row with the way back (coach_direct.py). Never raises: an error is an answer."""
    try:
        made, results, checks = await _run_steps(steps)
        status, card, line = coach_direct.outcome(steps, results, _day_text)
    except Exception:  # noqa: BLE001 - the row must not stay "being made"
        log.exception("quick reschedule failed")
        await store.store_async(store.chat_finish, action_id, "failed")
        return {"status": "failed", "text": coach_direct.card_text(steps, _day_text, made=False), "partial": False, "undo": False, "ids": [],
                "line": "Something went wrong while making it. Tell the runner to check their calendar."}
    if app_routes._APP_MILES.get():
        card = share_mod.miles_text(card)
    ids = [r.get("schedule_id") for _, _, r in made]
    partial = 0 < len(made) < len(steps)
    back = coach_direct.way_back(steps[:len(made)], ids)
    await store.store_async(store.chat_finish, action_id, status, content=card, args={**kept, "partial": partial, "undo": back})
    _track("coach_change_applied", {"tool": name, "steps": len(steps), "steps_made": len(made),
                                    "readback": _readback_word(status, checks) if made else None})
    if made:
        app_routes._watch_sent(f"chat_{name}", len(made))
    return {"status": status, "text": card, "line": line, "partial": partial, "undo": bool(back), "ids": ids}


async def _undo(row: Mapping[str, Any], action_id: int, person: str) -> Response:
    """Put a quick reschedule back (Undo on its card), once. Checked against the plan first, so a session moved or run
    since is left alone and a swap isn't half undone."""
    args = row["args"] if isinstance(row.get("args"), Mapping) else {}
    if not coach_direct.can_undo(args, row["status"], row.get("created_at"), time.time(), _today()):
        if row["status"] in ("done", "done_unverified") and args.get("undo"):
            return app_routes._json({"error": "It's too late to undo that. Ask me to move it instead.", "status": "done", "undo": False}, 409)
        return _settled(row)
    if not (await store.store_async(store.chat_claim_undo, action_id, person)):
        return _settled((await store.store_async(store.chat_message, action_id, person)))
    back = args["undo"]
    try:
        server_mod.session.forget()   # read from Garmin again: it may have been changed there, not here
        plan = await _quietly(_fn("get_plan")(), env()["tool_timeout"])
        if not isinstance(plan, Mapping) or not plan.get("weeks"):
            await store.store_async(store.chat_finish, action_id, row["status"])
            return app_routes._json({"error": "I couldn't read your plan just now, so nothing changed. Try Undo again in a minute.",
                                     "status": "done", "undo": True}, 502)
        if args.get("undo_refused"):
            back = coach_direct.found_again(back, plan, app_routes._display)
        gone = coach_direct.not_there(back, plan)
        if gone:
            await store.store_async(store.chat_finish, action_id, row["status"], args={**args, "undo": []})
            _track("coach_change_undone", {"steps": len(back), "steps_made": 0, "blocked": "changed_since"})
            return app_routes._json({"error": gone, "status": "done", "undo": False}, 409)
        made, results, checks = await _run_steps(back)
    except BaseException:
        await store.store_async(store.chat_finish, action_id, row["status"])
        raise
    line = coach_direct.undone_line(back, results, _day_text)
    if app_routes._APP_MILES.get():
        line = share_mod.miles_text(line)
    whole = len(made) == len(back)
    # What is still where the change put it can be tried again.
    await store.store_async(store.chat_finish, action_id, "undone" if whole else row["status"],
                            args={**args, "undo": [] if whole else back[len(made):], "undo_refused": not whole,
                                  "partial": bool(args.get("partial")) or bool(made and not whole)})
    _track("coach_change_undone", {"steps": len(back), "steps_made": len(made),
                                   "readback": _readback_word("done" if all(c.status == "confirmed" for c in checks) else "", checks) if made else None})
    if not made:
        return app_routes._json({"error": line, "status": "done", "undo": True}, 502)
    await store.store_async(store.chat_add, (await store.store_async(store.chat_thread, person)), person, "assistant", "done", line)
    app_routes._watch_sent("chat_undo", len(made))
    return app_routes._json({"id": action_id, "status": "declined" if whole else "done", "undone": whole, "undo": not whole,
                             "partial": not whole, "message": line, "refresh": True})


async def _confirm_several(row: Mapping[str, Any], action_id: int, person: str) -> Response:
    """Make a card's changes in order, stop at the first that fails, read back what was made, and say how each ended."""
    steps = (row["args"] or {}).get("steps") or []
    made, results, checks = await _run_steps(steps)
    status, card, line = coach_several.outcome(steps, results, _day_text)
    if app_routes._APP_MILES.get():
        card = share_mod.miles_text(card)
    ok, partial = bool(made), 0 < len(made) < len(steps)
    await store.store_async(store.chat_finish, action_id, status, content=card, args={"steps": steps, "partial": partial})
    await store.store_async(store.chat_add, (await store.store_async(store.chat_thread, person)), person, "assistant", "done", line)
    verified = _readback_word(status, checks)
    _track("chat_write_confirmed", {"tool": coach_several.TOOL, "ok": ok, "readback": verified if ok else None,
                                    "steps": len(steps), "steps_made": len(made)})
    sent = sum(1 for name, _, _ in made if name in ("move_session", "schedule_workout", "create_workout"))
    if sent:
        app_routes._watch_sent(f"chat_{coach_several.TOOL}", sent)
    answer = {"id": action_id, "status": "done" if ok else "failed", "message": line, "text": card, "refresh": ok,
              "verified": verified, "partial": partial}
    return app_routes._json(answer if ok else {**answer, "error": line}, 200 if ok else 502)


async def _confirm(row: Mapping[str, Any], action_id: int, person: str) -> Response:
    """Run one proposed change, once: Confirm on the web app, or Save on a note card in the native app."""
    fresh_since = int(time.time()) - ACTION_TTL
    if not (await store.store_async(store.chat_claim_action, action_id, person, "running", not_before=fresh_since)):
        current = await store.store_async(store.chat_message, action_id, person)
        if current and current["status"] == "pending":
            await store.store_async(store.chat_claim_action, action_id, person, "expired")
            return app_routes._json({"error": "That proposal is more than a day old. Ask again.", "status": "expired"}, 409)
        return _settled(current)
    if row["tool"] in NOTE_WRITES:
        return _confirm_note(row, action_id, person)
    if row["tool"] == coach_several.TOOL:
        return await _confirm_several(row, action_id, person)
    try:
        result = await asyncio.wait_for(execute(row["tool"], row["args"] or {}), env()["write_timeout"])
    except asyncio.TimeoutError:
        # It may still have reached Garmin: said so, never retried on its own.
        result = {"error": "Garmin took too long to answer. Check your calendar before asking again."}
    ok = not (isinstance(result, dict) and result.get("error"))
    result = result if isinstance(result, dict) else {"error": "No answer from Garmin."}
    # Read back what the write says it did, so "Done" is only said for a change that is there.
    check = await readback(row["tool"], _stored(row["args"] or {}), result) if ok else None
    line = _result_line(row["tool"], result, check)
    # "done" is the status of a change that was read back and matched; one Garmin took but that could not be
    # confirmed is stored as done_unverified (the app shows it as done: its line says what the read-back found).
    await store.store_async(store.chat_finish, action_id, "failed" if not ok else "done" if check and check.status == "confirmed" else "done_unverified")
    # What happened goes in the thread too, so the model knows next time (and an id it can use).
    await store.store_async(store.chat_add, (await store.store_async(store.chat_thread, person)), person, "assistant", "done", line)
    _track("chat_write_confirmed", {"tool": row["tool"], "ok": ok, "readback": check.verified if check else None})
    if ok and row["tool"] in ("create_workout", "schedule_workout", "move_session"):
        app_routes._watch_sent(f"chat_{row['tool']}", 1)
    if ok and row["tool"] == "create_plan":
        app_routes._watch_sent("chat_create_plan", len((row["args"] or {}).get("sessions") or []))
    if ok and row["tool"] in ONE_OFFS:
        _oneoff_created(row, "coach_confirm")
    answer = {"id": action_id, "status": "done" if ok else "failed", "message": line, "refresh": ok,
              **({"verified": check.verified} if check else {})}
    return app_routes._json(answer if ok else {**answer, "error": line}, 200 if ok else 502)


def _oneoff_created(row: Mapping[str, Any], via: str) -> None:
    """A one-off workout Coach proposed is on Garmin: what kind, whether it has a day, and how it was confirmed."""
    args = row.get("args") or {}
    sport = "strength" if row.get("tool") == "create_strength_workout" else str(args.get("sport") or "running").lower()
    _track("coach_oneoff_created", {"sport": sport, "scheduled": bool(args.get("date")), "via": via})


def oauth_app_for(user_token: str | None) -> str | None:
    """Claude or ChatGPT, whichever this person used Daash from last; None when neither."""
    if not user_token:
        return None
    from . import oauth

    return oauth.app_for_user(user_token)


def _confirm_note(row: Mapping[str, Any], action_id: int, person: str) -> Response:
    """A confirmed change to what the coach knows, or a race target: Daash's own, no Garmin call."""
    args = row["args"] or {}
    result = apply_note(row["tool"], args, person)
    ok = not result.get("error")
    check = note_check(row["tool"], args, result, person) if ok else None
    line = _checked_line(_note_result_line(row["tool"], result), check)
    store.chat_finish(action_id, "failed" if not ok else "done" if check and check.status == "confirmed" else "done_unverified")
    store.chat_add(store.chat_thread(person), person, "assistant", "done", line)
    _track("chat_write_confirmed", {"tool": row["tool"], "ok": ok, "readback": check.verified if check else None})
    if ok and row["tool"] == "update_coach_notes":
        action = "forget" if args.get("forget") else "change" if args.get("line") else "add"
        _track("coach_memory_changed", {"action": action, "source": "coach", "lines": len(result.get("lines") or [])})
    if ok and row["tool"] == "set_race_target":
        _track("race_target_set", {"source": "coach", "cleared": not result.get("target")})
    answer = {"id": action_id, "status": "done" if ok else "failed", "message": line, "refresh": ok,
              **({"verified": check.verified} if check else {})}
    return app_routes._json(answer if ok else {**answer, "error": line}, 200 if ok else 409)


def _settled(row: Mapping[str, Any] | None) -> Response:
    said = {"undone": "That change is already undone.", "done": "That change has already been made.", "running": "That change is being made now.",
            "failed": "That change was already tried.", "declined": "That change was cancelled.",
            "expired": "That proposal has expired. Ask again."}
    status = (row or {}).get("status", "")
    return app_routes._json({"error": said.get(status, "That change isn't there."), "status": status}, 409)


@mcp.custom_route(PREFIX + "/handoff", methods=["POST"])
async def api_chat_handoff(request: Request) -> Response:
    """A handoff button was tapped (Build it in Plan, or Ask Claude or ChatGPT): counted, nothing else.
    The app opens the builder or the link itself."""
    gate = _gate()
    if gate is None:
        return _not_found()
    _, person = gate
    body = await _body(request)
    target = str(body.get("target") or "")
    try:
        hid = int(body.get("id"))
    except (TypeError, ValueError):
        hid = 0
    row = (await store.store_async(store.chat_message, hid, person)) if hid else None
    if row is None or row["role"] != "handoff" or target not in HANDOFF_TARGETS:
        return app_routes._json({"error": "That isn't there."}, 404)
    _track("coach_handoff_clicked", {"target": target})
    return app_routes._json({"ok": True})


@mcp.custom_route(PREFIX + "/feedback", methods=["POST"])
async def api_chat_feedback(request: Request) -> Response:
    """Rate a reply: {id, value: up|down, reason?, note?}. The rating, a thumbs-down's reason (one of REASONS)
    and note are kept on the stored reply, so each rated reply keeps its question beside it. Sent again, a
    reason or note replaces the earlier one. Older builds sent free words as `reason`: those are the note."""
    gate = _gate()
    if gate is None:
        return _not_found()
    token, person = gate
    body = await _body(request)
    value = {"up": 1, "down": -1}.get(str(body.get("value") or ""))
    try:
        message_id = int(body.get("id"))
    except (TypeError, ValueError):
        message_id = 0
    reason = str(body.get("reason") or "").strip()
    note = str(body.get("note") or "").strip()
    if reason not in REASONS:
        note, reason = note or reason, ""
    note = note[:REASON_MAX]
    before = await store.store_async(store.chat_rating, message_id, person)
    if value is None or before is None or not (await store.store_async(store.chat_feedback, 
            message_id, person, value, reason=reason or None, note=note or None)):
        return app_routes._json({"error": "That message isn't there."}, 404)
    rating = "up" if value > 0 else "down"
    _track("chat_feedback", {"value": rating})
    # coach_feedback (Dec 5): the rating, a thumbs-down's reason word and what the question was about; never
    # the words. It fires when a rating is first given or changed, and again when a reason is added to it.
    category = await store.store_async(store.chat_pair_category, message_id, person)
    # Dec 7: where it was rated (pwa, ios, android), as coach_message_sent says where it was asked,
    # so ratings split between the web app and the native one.
    where = app_routes._platform(request)
    if before[0] != value:
        _track("coach_feedback", drop_empty({"rating": rating, "category": category, "platform": where}))
    if value < 0 and reason and reason != before[1]:
        _track("coach_feedback", drop_empty({"rating": rating, "reason": reason, "category": category, "platform": where}))
    # A note goes to support too (never the question or the reply: those stay here, for 90 days).
    if value < 0 and note:
        await asyncio.to_thread(_email_note, token, message_id, reason, note, category,
                                app_routes._platform(request), app_routes._app_version(request))
    return app_routes._json({"ok": True})


def _email_note(token: str, message_id: int, reason: str, note: str, category: str | None,
                platform: str | None, version: str | None) -> bool:
    """Email a thumbs-down note to support: the note, the reason word, the category, nothing else."""
    from . import support_mail

    when = datetime.now(LONDON).strftime("%a %d %b %H:%M")
    text = (f"{note}\n\n--\nCoach reply, thumbs down. Reason: {reason or 'none given'}  Category: {category or '?'}\n"
            f"Platform: {platform or '?'}  App version: {version or '?'}  Language: {store.language_of(token)}\n"
            f"Sent: {when} UK\nThe question and reply are in the Coach conversations (reply id {message_id}); "
            "python -m garmin_mcp.coach_report lists them.\n")
    return support_mail.send_feedback(f"Daash app feedback: Coach reply (thumbs down) ({platform or '?'})", text)


# -- what the coach knows, for the app (Dec 5) ------------------------------------------------
# You lists the lines, each with Edit (Dec 22) and Forget. The native app saves a proposed line or race target with
# /memory/save: its proposals never go through /action's Confirm (that would skip the watch confirm
# for a Garmin change), and this route takes only these Daash-kept changes.
#
# Dec 6: the app's older on-phone Coach memory (Training preferences with the Coach off) merged into
# this list. So the list, a line added by hand (/memory/add, typed by the runner, so no card), Forget
# and Clear memory answer anyone signed in, with the Coach or without it (the kill switch keeps the
# runner's Training preferences); only /memory/save, which settles a Coach card, needs the Coach.

def _memory_gate() -> str | None:
    """The person for the list: anyone signed in to the hosted server, Coach or not."""
    token = _who()
    if not token or token == "local" or not store.get_user(token):
        return None
    return _person(token)


def _lines_answer(person: str) -> dict[str, Any]:
    kept = coach_memory.lines(person)
    return {"lines": [{"id": x["id"], "text": x["text"], "kind": x.get("kind"), "source": x["source"],
                       "updated_at": x["updated_at"], **({"check": True} if coach_memory.needs_check(x) else {})} for x in kept],
            "max_lines": coach_memory.MAX_LINES, "max_chars": coach_memory.MAX_CHARS}


@mcp.custom_route(PREFIX + "/memory", methods=["GET"])
async def api_memory(request: Request) -> Response:
    person = _memory_gate()
    if person is None:
        return _not_found()
    return app_routes._json(_lines_answer(person))


@mcp.custom_route(PREFIX + "/memory/plan", methods=["GET"])
async def api_memory_plan(request: Request) -> Response:
    """What the coach takes from the plan (Dec 22): {rows: [{key, label, text}], failed}. Apart from the lines,
    which are quick: this reads the plan. No rows and not failed is no plan."""
    if _memory_gate() is None:
        return _not_found()
    plan = await _quietly(server_mod.get_plan(), 20)
    failed = not isinstance(plan, Mapping) or bool(plan.get("error"))
    return app_routes._json({"rows": [] if failed else coach_memory.plan_facts(plan, _today()), "failed": failed})


@mcp.custom_route(PREFIX + "/memory/add", methods=["POST"])
async def api_memory_add(request: Request) -> Response:
    """One line the runner typed on You ({text, kind?}), kept as typed: the same limits as the coach's
    (12 lines, 140 characters, no duplicates). Refused with a code the app reads: empty, too_long,
    duplicate, full, kind."""
    person = _memory_gate()
    if person is None:
        return _not_found()
    body = await _body(request)
    try:
        result = coach_memory.apply_change(person, body.get("text"), source="app", kind=body.get("kind"))
    except coach_memory.NoteError as exc:
        status = 409 if exc.code in ("duplicate", "full") else 400
        return app_routes._json({"error": str(exc), "code": exc.code, **_lines_answer(person)}, status)
    answer = _lines_answer(person)
    _track("coach_memory_changed", {"action": "add", "source": "app", "lines": len(answer["lines"]),
                                    "moved": True if body.get("moved") else None})
    return app_routes._json({"ok": True, "id": result["line"], **answer})


@mcp.custom_route(PREFIX + "/memory/save", methods=["POST"])
async def api_memory_save(request: Request) -> Response:
    """Save one proposed line or race target (the native app's Save on its card)."""
    gate = _gate()
    if gate is None:
        return _not_found()
    _, person = gate
    body = await _body(request)
    try:
        action_id = int(body.get("id"))
    except (TypeError, ValueError):
        action_id = 0
    row = (await store.store_async(store.chat_message, action_id, person)) if action_id else None
    if row is None or row["role"] != "action" or row.get("tool") not in NOTE_WRITES:
        return app_routes._json({"error": "That change isn't there."}, 404)
    return await _confirm(row, action_id, person)


@mcp.custom_route(PREFIX + "/memory/{line_id:int}", methods=["POST"])
async def api_memory_change(request: Request) -> Response:
    """Change one line's words from You ({text, kind?}), typed by the runner (Dec 22). Without `kind` the line
    keeps its own. The same limits and refusals as /memory/add; 404 when the line has gone."""
    person = _memory_gate()
    if person is None:
        return _not_found()
    body = await _body(request)
    line_id = int(request.path_params["line_id"])
    try:
        await store.store_async(coach_memory.edit_line, person, line_id, body.get("text"), body.get("kind"))
    except coach_memory.NoteError as exc:
        status = {"duplicate": 409, "missing": 404}.get(exc.code, 400)
        return app_routes._json({"error": str(exc), "code": exc.code, **_lines_answer(person)}, status)
    answer = _lines_answer(person)
    _track("coach_memory_changed", {"action": "change", "source": "app", "lines": len(answer["lines"])})
    return app_routes._json({"ok": True, "id": line_id, **answer})


@mcp.custom_route(PREFIX + "/memory/{line_id:int}", methods=["DELETE"])
async def api_memory_forget(request: Request) -> Response:
    """Forget one line, from You. Nothing else changes."""
    person = _memory_gate()
    if person is None:
        return _not_found()
    if not (await store.store_async(store.delete_coach_note, person, int(request.path_params["line_id"]))):
        return app_routes._json({"error": "That line isn't there."}, 404)
    answer = _lines_answer(person)
    _track("coach_memory_changed", {"action": "forget", "source": "app", "lines": len(answer["lines"])})
    return app_routes._json({"ok": True, **answer})


@mcp.custom_route(PREFIX + "/memory", methods=["DELETE"])
async def api_memory_clear(request: Request) -> Response:
    """Clear memory, from You (after its confirm): every line goes. Race targets, the plan and the
    conversation stay."""
    person = _memory_gate()
    if person is None:
        return _not_found()
    gone = await store.store_async(store.clear_coach_notes, person)
    _track("coach_memory_changed", {"action": "clear", "source": "app", "lines": 0, "cleared": gone})
    return app_routes._json({"ok": True, **_lines_answer(person)})


# -- how a run felt (Dec 18, run_feel.py) -------------------------------------------------------
# The run screen's and the Coach's "How did that feel?": Easy, OK, Hard or Very hard and one optional line,
# kept per person and run. Anyone signed in can give it (it's theirs, like what the coach knows); analytics
# gets the level and whether there was a line, never the line.

@mcp.custom_route(PREFIX + "/feel", methods=["GET"])
async def api_feel(request: Request) -> Response:
    person = _memory_gate()
    if person is None:
        return _not_found()
    try:
        aid = run_feel.activity_of(request.query_params.get("activity_id"))
    except run_feel.FeelError as exc:
        return app_routes._json({"error": str(exc), "code": exc.code}, 400)
    return app_routes._json({"feel": await store.store_async(feel_view, person, aid), "levels": list(run_feel.LEVELS),
                             "note_max": run_feel.NOTE_MAX})


@mcp.custom_route(PREFIX + "/feel", methods=["POST"])
async def api_feel_save(request: Request) -> Response:
    """{activity_id, level, note?, where?}: kept, replacing what was said for that run before."""
    person = _memory_gate()
    if person is None:
        return _not_found()
    body = await _body(request)
    try:
        kept = await store.store_async(run_feel.save, person, body.get("activity_id"), body.get("level"), body.get("note"))
    except run_feel.FeelError as exc:
        return app_routes._json({"error": str(exc), "code": exc.code}, 400)
    where = str(body.get("where") or "")
    _track("coach_feel_saved", run_feel.event(kept, where if where in ("run", "coach") else "other"))
    return app_routes._json({"ok": True, "feel": kept})


@mcp.custom_route(PREFIX + "/new", methods=["POST"])
async def api_chat_new(request: Request) -> Response:
    """Start a fresh thread; the old one is kept, and anything it still proposes expires. Neither app offers it since
    Dec 26 (one running conversation); native apps from before that still call it, and so do the scripts."""
    gate = _gate()
    if gate is None:
        return _not_found()
    _, person = gate
    await store.store_async(store.chat_new_thread, person)
    _track("chat_new_thread")
    return app_routes._json({"ok": True})

