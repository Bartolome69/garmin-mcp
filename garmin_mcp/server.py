"""MCP server for the user's own Garmin Connect account.

It reads freely; it writes to the workout library and, when asked, a recorded
activity's name, notes, type and shoes, never what it measured. Nothing returns
the password or the cached token.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import functools
from collections import defaultdict
import inspect
import json
import hashlib
import logging
import os
import re
import time
import uuid
import weakref
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from datetime import date as date_cls, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import quote

import anyio
from mcp import types
from mcp.types import TextContent, ToolAnnotations

try:  # mcp >= 2.0
    from mcp.server.mcpserver import MCPServer
except ImportError:  # mcp 1.x called the same thing FastMCP
    from mcp.server.fastmcp import FastMCP as MCPServer

from .formatting import (
    DateError,
    drop_empty,
    duration,
    first_present,
    hr_zones,
    km,
    local_timestamp,
    minutes,
    pace_per_km,
    pace_per_mile,
    parse_date,
    rounded,
)
from . import analytics, calibrated, conditions, crews, easy_check, strength, cycling, official, official_data, official_fit, fitness_trends, gear, heart, hooks, metrics, wellness, zones, plan, plan_checks, preview, progress, recovery, share, store, stream, swimming, terrain, tracing, training_plan
from . import garmin_cache, running_economy
from . import plan_builder
from . import matching, plan_history, purpose_count
from . import clock, coach_memory, day_ranges, injury_workouts, niggle_tools, niggles, support, tools_v2, units
from . import gate as gate_mod
from . import session as session_mod
from .session import GarminError, GarminNotFound, mask_email, session
from .official_client import OfficialClient
from . import providers
from .providers.garmin import NOT_ON_OFFICIAL, GarminProvider
from .providers import catalog as provider_catalog, intervals as intervals_mod, intervals_calendar, merge as provider_merge, polar as polar_mod, suunto as suunto_mod
from .workouts import (
    SPORTS,
    WorkoutError,
    build_strength_workout,
    build_timed_steps,
    build_workout,
    canonical_sport,
    drop_run_targets,
    find_exercises as search_exercises,
    renamed_exercises,
    is_session_sport,
    uses_ftp,
)

log = logging.getLogger(__name__)

SITE = "https://garmin.daash.run"
# Where people read about it. The icons and the privacy pages stay on SITE.
WEBSITE = "https://daash.run"

_INSTRUCTIONS = (
    "The user's own Garmin Connect account. Reads activities and splits, daily "
    "health, sleep, today's readiness and training load (get_readiness), and "
    "fitness markers such as race predictions and lactate threshold "
    "(get_fitness). Writes to the workout library: create, update, "
    "schedule, unschedule and delete structured workouts; scheduling is what "
    "sends one to the watch. And, when asked, a recorded run's name, notes, "
    "type or shoes (update_activity), never what it measured. A whole training block is create_plan, read back "
    "with get_plan. For any general question about how training is going "
    "(\"how's my training going\", \"how am I doing\", \"how's this week\", "
    "\"show my plan\", \"what's next\", \"am I on track\"), call get_plan "
    "first: it draws the user's plan, or with nothing scheduled their recent "
    "running and riding, as a card. Call it alone, not alongside readiness, "
    "fitness, trends or activities: its answer says where the user is (in a "
    "block, about to start one, a race ahead with nothing scheduled, or just "
    "running) and the one next step to offer them at the end, as a question. "
    "Fetch more only when the question calls for it or they take up the "
    "offer. Someone asking where their fitness is at goes to get_fitness, "
    "answered in writing. A specific question "
    "goes to its own tool without the card: a run (\"how was my run\") to "
    "get_activity_details alone, never with get_plan, "
    "what a planned session involves (paces, recoveries, cool-down) to "
    "get_workout, "
    "whether to go hard today to get_readiness, recovery to "
    "get_recovery_trends, heart rate through a day or night (gaps, when it "
    "settled, how low it went) to get_heart_rate, today's fitness markers or race predictions to "
    "get_fitness, whether fitness is improving or how it moved with weight to "
    "get_fitness_trends, shoes "
    "to get_shoes. Answer those in "
    "writing. A Daash crew (friends who see each other's easy and long runs) "
    "has its own card, get_crew (friends without Garmin join from the crew's "
    "page link, adding their easy runs by hand): call it only when the user asks about the "
    "crew as a whole (\"who's running this week\", \"show the crew\", "
    "\"post the crew's week\"), never alongside get_plan for a question "
    "about the user's own training, and answer a question about one day or "
    "one person (\"is anyone running Sunday\") from the crew card already in "
    "the chat, in a line, calling get_crew again only if it isn't there or a "
    "day has passed. To change or replace one day's session (shorter, easier, another "
    "run), call update_workout with its date, without looking it up first, then get_session "
    "for that date, so the one card shows the session as it now is. "
    "To move, swap or ease several sessions, make the changes first "
    "(two or more: move_workouts, all in one call; one: unschedule_workout and "
    "schedule_workout take a date, and unschedule_workout "
    "answers with the workout_id to put back; ids are also in a plan card already in "
    "the chat), then call get_plan once, last, so the card shows the week as it now "
    "stands. Don't call get_session to look up ids, or before a change: it draws a card "
    "of its own, of the session as it was. "
    "One card per answer, at most: never get_session and get_plan in the same answer. "
    "Dates are YYYY-MM-DD and "
    "also accept 'today', "
    "'yesterday', or a signed day offset such as '-7'. If a tool returns an "
    "'error' key, show it to the user rather than retrying blindly. Answers "
    "carry credit, Garmin's required attribution: name it once when you show their "
    "figures or advice drawn from them (\"from your Garmin Forerunner 265\"). "
    "Reply in the language the user writes in, and write the workout names and "
    "step notes you create in that language too, in its own script."
)


# Dec 6, from a live test in ChatGPT: the chat knew of no app, a plan with gym days and Pilates
# came back as text with no card, and a plan for someone with sciatica who was breastfeeding
# opened with no word of caution. Said to every account, on either route.
APP_ADDRESS = "https://daash.run/app"
APP_INSTALL = (
    "on an iPhone open it in Safari, tap Share, then Add to Home Screen; on Android open it in Chrome, "
    "tap the menu, then Add to Home screen (or Install app)"
)
_APP_GUIDE = (
    " Daash has its own app: a web app at " + APP_ADDRESS + " with Today, Plan, Coach and each run in "
    "detail, which installs to the home screen (" + APP_INSTALL + "). Native iPhone and Android apps are "
    "coming. Asked whether Daash has an app, say yes, give that address and how to add it to the home "
    "screen; get_connection_status answers with a link that opens it signed in. When an answer carries a "
    "link into the app (app.url, app_url), give that one, not daash.run."
    " Daash is free in chat. Asked how to support, pay for or back it, call get_connection_status and give the "
    "two links in support_daash. When an answer carries support.say, do what support.note says."
)
_PLAN_GUIDE = (
    " A plan need not be running. Strength, Pilates, yoga, mobility, cardio and HIIT sessions go in "
    "create_plan too (exercises for strength; a sport and minutes for the rest), and it answers with the "
    "same plan card. Asked for a plan of any kind, agree it with the user, then call create_plan so they "
    "get the card: never leave a plan as text alone. If create_plan answers with an error, fix what it "
    "names and call it again."
    " A single gym, Pilates, yoga, mobility, cardio or HIIT session is create_workout with that sport "
    "(strength for a gym session) and duration_seconds, saved as that sport rather than a run."
)
_HEALTH_GUIDE = (
    " If the user mentions an injury, pain, sciatica, a back problem, pregnancy, being postpartum or "
    "breastfeeding, a medical condition or medication: still help, gently. Open with one short line "
    "suggesting they check with a GP or physio before starting, keep the plan conservative (low "
    "intensity and load, slow progression, nothing that provokes symptoms), and say to stop and get it "
    "checked if pain gets worse. Never diagnose."
)
_INSTRUCTIONS += _APP_GUIDE + _PLAN_GUIDE + _HEALTH_GUIDE


# For someone who signed up through Garmin's own page, the account Daash reads
# is Garmin's official API alone. These tools need Garmin Connect, so they
# aren't listed for them; called anyway, they say so.
OFFICIAL_MISSING = {
    "get_fitness", "get_fitness_trends", "get_recovery_trends",
    "get_heart_rate", "get_profile", "get_shoes", "update_activity", "update_shoes",
}
# The grouped tools in extended_tools.py (Nov 30): offered only to an account with a
# Garmin Connect session, the password route. Never to Garmin's official API alone,
# and not on the address the app directories review. GARMIN_MCP_EXTENDED_TOOLS=off
# takes them away from everyone.
PASSWORD_ONLY = {
    "get_health_metrics", "get_training_status", "get_performance", "get_body", "get_lifestyle",
    "get_devices_gear", "garmin_query",
}


def extended_on() -> bool:
    """Whether the grouped tools are offered to the account making this request."""
    mode = os.environ.get("GARMIN_MCP_EXTENDED_TOOLS", "").strip().lower()
    if mode == "off":
        return False
    if mode == "on":
        return True
    allowed = {i.strip() for i in os.environ.get("GARMIN_MCP_EXTENDED_USER_IDS", "").split(",") if i.strip()}
    if not allowed:
        return False
    from . import analytics, official, store

    token = official.current()
    user = store.get_user(token) if token and token != "local" else None
    if user is None:
        return False
    ids = {analytics.distinct_id(user.email_hash or token)}
    if user.email_hash:
        ids.add(user.email_hash)
    return bool(ids & allowed)


_OFFICIAL_INSTRUCTIONS = (
    "The user's own Garmin account, through Garmin's official API. Garmin sends "
    "training as the watch syncs, from the day the account connected Daash, so "
    "nothing from before then is here. In the first weeks, say so once, in a "
    "sentence, so a thin card isn't a surprise; not in every answer. Before "
    "designing a plan from little history, ask in one message for what Daash "
    "can't see: their usual weekly distance, longest recent run, and a recent "
    "race or time trial (or how long they've been running), then set paces "
    "from that. Reads activities with their laps and "
    "splits, the day (steps, stress, Body Battery), and sleep. A run's running_dynamics, "
    "and each lap's, can include step speed loss: how much the runner slows as each foot "
    "lands, in cm/s and as a percent of running speed. It needs a compatible Garmin watch "
    "with an HRM 600 strap; when it's absent, say it wasn't recorded or sent rather than "
    "estimate it. Writes to the "
    "workout library: create, update, schedule, unschedule and delete structured "
    "workouts; scheduling is what sends one to the watch. A whole training block "
    "is create_plan, read back with get_plan. For any general question about how "
    "training is going (\"how's my training going\", \"how am I doing\", \"how's "
    "this week\", \"show my plan\", \"what's next\", \"am I on track\"), call "
    "get_plan first and alone: it draws the plan, or with nothing scheduled the "
    "recent running and riding, as a card, and says the one next step to offer "
    "at the end, as a question. A specific question goes to its own tool without "
    "the card: a run to get_activity_details, what a planned session involves to "
    "get_workout, a night to get_sleep_data, a day to get_daily_summary, whether "
    "planned sessions got done to get_progress, whether to go hard today to "
    "get_readiness, which is Daash's own recovery check rather than Garmin's "
    "readiness score. Answer those in writing. Race predictions, fitness trends, "
    "running economy, shoes and all-day heart rate aren't shared through Garmin's official API: if "
    "asked, say so in a sentence and answer from the activities and sleep. For workout targets use paces, "
    "heart rate in bpm or watts, not zones or a share of FTP. A Daash crew "
    "(friends who see each other's easy and long runs) has its own card, "
    "get_crew: call it only when the user asks about the crew as a whole. To change one "
    "day's session, update_workout takes its date. To move, "
    "swap or ease several sessions, make the changes first (unschedule_workout and "
    "schedule_workout take a date), then call get_plan once, last, so the card shows "
    "the week as it now stands. One card per answer, at most. Dates are YYYY-MM-DD and also accept 'today', "
    "'yesterday', or a signed day offset such as '-7'. If a tool returns an "
    "'error' key, show it to the user rather than retrying blindly. Answers "
    "carry credit, Garmin's required attribution: name it once when you show their "
    "figures or advice drawn from them (\"from your Garmin Forerunner 265\")."
)
_OFFICIAL_INSTRUCTIONS += _APP_GUIDE + _PLAN_GUIDE + _HEALTH_GUIDE
# Dec 15 (phase 2): a Suunto-only account (signed up with Suunto, no Garmin). Only the
# tools Suunto can answer are listed for it (SUUNTO_TOOLS); the rest would only say they can't.
_SUUNTO_INSTRUCTIONS = (
    "The user's own Suunto account. Suunto sends Daash each workout, night and its Resources figure "
    "after the watch syncs with the Suunto app; the four weeks before they signed up were filled once. "
    "Reads: workouts as summaries (get_activities; get_activity_details gives one workout's summary, "
    "Suunto shares no laps or splits), sleep with stages and overnight HRV (get_sleep_data), and "
    "whether to go hard today (get_readiness: Daash's own Push, Hold or Back off from their sleep, "
    "HRV and training load against their own range). Daash can't put workouts or plans on a Suunto "
    "watch or read a training calendar yet: for a plan, write it out in the chat. Credit Suunto for "
    "the figures, never Garmin. Reply in the language the user writes in."
)
SUUNTO_TOOLS = {"get_activities", "get_activity_details", "get_sleep_data", "get_readiness", "get_connection_status"}
# Dec 17: an Intervals.icu-only account (signed up with Intervals.icu, no Garmin), the same way.
_INTERVALS_INSTRUCTIONS = (
    "The user's own Intervals.icu account: their watch (COROS, Polar, Wahoo, Suunto or another) syncs to "
    "Intervals.icu, and Daash reads it from there. Reads: activities (get_activities) and one activity with "
    "its laps or intervals (get_activity_details), sleep, HRV and resting heart rate as Intervals.icu "
    "records them (get_sleep_data), and whether to go hard today (get_readiness: Daash's own Push, Hold or "
    "Back off from their sleep, HRV and training load against their own range). Writes: structured "
    "workouts (create_workout, update_workout, delete_workout, list_workouts, get_workout) go on their "
    "Intervals.icu training calendar (schedule_workout, unschedule_workout, or move_workouts for several at once), and Intervals.icu sends them on "
    "to their watch where they have turned that on in Intervals.icu (COROS, Garmin and Wahoo can take them). "
    "Give heart rate in bpm and power in watts: Daash can't read their zones or FTP from Intervals.icu. A "
    "whole training block (create_plan) and the plan card aren't available yet: for a block, write it out in "
    "the chat and offer to put this week's sessions on their calendar one by one. Credit "
    "the watch and Intervals.icu for the figures (an answer's credit says how), and Garmin only where the "
    "credit names a Garmin device. Activities Intervals.icu got from Strava can't be shared: if an answer "
    "says so, tell them to sync their watch to Intervals.icu directly. Reply in the language the user writes in."
)
# Dec 17: and the workout tools, which write to their Intervals.icu calendar (providers/intervals_calendar.py).
INTERVALS_WORKOUT_TOOLS = {"create_workout", "update_workout", "delete_workout", "list_workouts", "get_workout",
                           "schedule_workout", "unschedule_workout", "move_workouts"}
INTERVALS_TOOLS = SUUNTO_TOOLS | INTERVALS_WORKOUT_TOOLS
# Dec 17: a Polar-only account (signed up with Polar, no Garmin), read live through Polar AccessLink.
_POLAR_INSTRUCTIONS = (
    "The user's own Polar account, read directly from Polar after the watch syncs with Polar Flow. Reads: "
    "exercises as summaries (get_activities; get_activity_details gives one exercise's summary, Polar shares "
    "no laps or splits with Daash), sleep with stages, Nightly Recharge and overnight HRV (get_sleep_data), "
    "and whether to go hard today (get_readiness: Daash's own Push, Hold or Back off from their sleep, HRV "
    "and training load against their own range). Daash can't put workouts or plans on a Polar watch: Polar "
    "doesn't let other apps do that, so for a session or a plan, write it out in the chat. Polar shares the "
    "last 30 days of exercises and 28 nights. Credit Polar for the figures, never Garmin. Reply in the "
    "language the user writes in."
)
POLAR_TOOLS = set(SUUNTO_TOOLS)
# The instructions and tools for an account signed up with a provider alone, by provider.
_PROVIDER_ONLY = {"suunto": (lambda: _SUUNTO_INSTRUCTIONS, SUUNTO_TOOLS),
                  "intervals": (lambda: _INTERVALS_INSTRUCTIONS, INTERVALS_TOOLS),
                  "polar": (lambda: _POLAR_INSTRUCTIONS, POLAR_TOOLS)}
# Set per request by the hosted server: whether the person asking has only
# Garmin's official API behind them.
_ALONE: ContextVar[bool] = ContextVar("daash_official_alone", default=False)


def use_alone(value: bool):
    return _ALONE.set(bool(value))


def reset_alone(token) -> None:
    _ALONE.reset(token)


# Set per request by the hosted server (Nov 13): whether the app asking draws
# Daash's cards. Claude and ChatGPT do; Gemini, the Gemini CLI and Grok show
# only what the model writes, so their answers carry a note asking for a short
# written answer or table instead of pointing at a card nobody can see.
_CARDS: ContextVar[bool] = ContextVar("daash_cards", default=True)


def use_cards(value: bool):
    return _CARDS.set(bool(value))


def reset_cards(token) -> None:
    _CARDS.reset(token)


# Set per request by the hosted server: whether it came in through the address
# Daash is listed under in the app directories. Tools not yet through their
# review stay off that address, so the directories see what they reviewed.
_LISTED: ContextVar[bool] = ContextVar("daash_listed_address", default=False)
# Dec 28: which chat app is asking, as one of analytics.AI_CLIENTS. The app's own screens are "unknown".
_AI_CLIENT: ContextVar[str] = ContextVar("daash_ai_client", default="unknown")


def use_ai_client(name: str | None):
    return _AI_CLIENT.set(analytics.ai_client(name))


def reset_ai_client(token) -> None:
    _AI_CLIENT.reset(token)


def ai_client() -> str:
    return _AI_CLIENT.get()


# The _meta the caller sent with the tool call being answered (Nov 19): the
# plan card marks the refresh it makes on its own, so it isn't counted or
# timed as the model asking for the plan.
_CALL_META: ContextVar[dict[str, Any]] = ContextVar("daash_call_meta", default={})
AUTO_REFRESH = "daash/refresh"


def call_meta(key: str) -> Any:
    """A value from the _meta of the tool call being answered, or None."""
    return (_CALL_META.get() or {}).get(key)


def _meta_of(context: Any) -> dict[str, Any]:
    try:
        meta = context.request_context.meta if context is not None else None
    except Exception:  # noqa: BLE001 - no context is no meta
        return {}
    if meta is None:
        return {}
    if isinstance(meta, dict):
        return dict(meta)
    return {**(getattr(meta, "model_extra", None) or {}), **{
        k: v for k, v in (getattr(meta, "__dict__", None) or {}).items() if not k.startswith("_")}}
# What the coach knows and race targets (Dec 5) are new since the directories' review.
# Dec 18: the cards' tap-time link tool too, until the directories have seen it. Dec 22: and move_workouts.
_NOT_ON_LISTED = {"get_session", "get_coach_notes", "update_coach_notes", "set_race_target", "card_app_link",
                  "move_workouts"} | PASSWORD_ONLY


def use_listed(value: bool):
    return _LISTED.set(bool(value))


def reset_listed(token) -> None:
    _LISTED.reset(token)


# Set per request by the hosted server (Dec 31): the injury tolerances this person may choose, () with that flag off. The
# instructions are read in one go, with no chance to ask PostHog, so it is asked before.
_NIGGLE_LEVELS: ContextVar[tuple[str, ...]] = ContextVar("daash_niggle_levels", default=())


async def use_niggle_guide(person: str | None):
    levels: tuple[str, ...] = ()
    if person and crews.available():
        levels = await anyio.to_thread.run_sync(lambda: niggles.offered(person) if niggles.enabled(person) else ())
    return _NIGGLE_LEVELS.set(levels)


def reset_niggle_guide(token) -> None:
    _NIGGLE_LEVELS.reset(token)


class _Instructions:
    """The instructions a client is given, chosen for whoever is asking."""

    def __get__(self, obj: Any, objtype: Any = None) -> Any:
        if obj is None:
            return self
        only = _PROVIDER_ONLY.get(providers.current_name())
        text = only[0]() if only else _OFFICIAL_INSTRUCTIONS if _ALONE.get() else obj.__dict__.get("_daash_instructions")
        levels = _NIGGLE_LEVELS.get()
        if not levels or not text:
            return text
        guide = injury_workouts.guide(levels, notes=not only and not _LISTED.get())
        return text.replace(_HEALTH_GUIDE, guide) if _HEALTH_GUIDE in text else text + guide

    def __set__(self, obj: Any, value: Any) -> None:
        obj.__dict__["_daash_instructions"] = value


class _Server(MCPServer):
    """The SDK's server, with the preview-only tools hidden from whoever isn't trying them.

    Only the listings change. A host that has not been told a tool has a view
    never asks for it, so nothing else needs gating.
    """

    async def list_tools(self):
        tools = await super().list_tools()
        on = preview.enabled()
        crew_on = crews.available()
        alone = _ALONE.get()
        cards = _CARDS.get()
        only = _PROVIDER_ONLY.get(providers.current_name())
        if only:
            return [tool for tool in tools if tool.name in only[1]]
        levels = await _niggle_levels()
        return [
            _with_niggles(_with_description(tool, preview_on=on, alone=alone, cards=cards), levels)
            for tool in tools
            if tool.name not in _REPLACED_BY_VIEWS and (on or tool.name not in _PREVIEW_ONLY)
            and (crew_on or tool.name not in CREW_TOOLS)
            and (crew_on or tool.name not in NOTE_TOOLS)
            and not (alone and tool.name in OFFICIAL_MISSING)
            and not ((alone or not extended_on()) and tool.name in PASSWORD_ONLY)
            and not (_LISTED.get() and tool.name in _NOT_ON_LISTED)
            # Only a chat that draws cards has a card to ask for a link.
            and (cards or tool.name != "card_app_link")
        ]

    async def list_resources(self):
        return await super().list_resources()

    async def call_tool(self, name, arguments, context=None):
        if context is None:  # mcp 1.x hands over no context; it keeps the request's itself
            get_context = getattr(self, "get_context", None)
            try:
                context = get_context() if get_context else None
            except Exception:  # noqa: BLE001 - outside a request there is none
                context = None
            call = lambda: super(_Server, self).call_tool(name, arguments)
        else:
            call = lambda: super(_Server, self).call_tool(name, arguments, context)
        meta_token = _CALL_META.set(_meta_of(context))
        zone_token = clock.use(await _user_zone())
        try:
            result = await call()
        finally:
            clock.reset(zone_token)
            _CALL_META.reset(meta_token)
        result = _stamped(result)
        result = await _with_units(result)
        try:
            await _refresh_tool_list(context, _listing() + (f" niggles={len(levels)}" if (levels := await _niggle_levels()) else ""))
        except Exception:  # noqa: BLE001 - the hint is extra; the answer must still arrive
            log.debug("could not work out the tool listing", exc_info=True)
        return _for_model(result)


# What the model reads of a tool's answer counts against the person's usage
# limit, and every later message in the chat carries it again: a free plan
# can run out after one good session. The SDK writes the text copy indented,
# about twice the size of the data, so it is rewritten here without the
# spacing. And a plan's per-session detail that only the card draws (each
# session's shape and icon) is left out of the model's copy: the card reads
# the structured copy, which keeps everything. Measured on a 12-week block,
# the text went from about 12,000 tokens to about 3,000.
_CARD_ONLY = {"shape", "kind", "state"}


def _slim_rows(rows: Any) -> Any:
    if not isinstance(rows, list):
        return rows
    return [
        {k: v for k, v in row.items() if k not in _CARD_ONLY and not (k == "sport" and v == "run")}
        if isinstance(row, dict) else row
        for row in rows
    ]


def model_copy(result: Any) -> Any:
    """A plan-shaped answer without what only the card draws; anything else as it is."""
    if isinstance(result, dict) and result.get("card") == "session":
        return {k: v for k, v in result.items() if k != "as_of"}
    if not isinstance(result, dict) or not isinstance(result.get("weeks"), list):
        return result
    slim = {k: v for k, v in result.items() if k != "as_of"}
    slim["weeks"] = [
        {**week, **{key: _slim_rows(week[key]) for key in ("sessions", "extra") if key in week}}
        if isinstance(week, dict) else week
        for week in result["weeks"]
    ]
    if isinstance(result.get("next_session"), dict):
        slim["next_session"] = {k: v for k, v in result["next_session"].items() if k not in _CARD_ONLY}
    return slim


def _stamped(result: Any) -> Any:
    """A plan or session card's answer with the time it was read, for the card alone (Nov 19, Dec 30):
    a card drawn from a fresh answer looks again a few seconds later, so a
    change made right after it was drawn shows; one from an old chat doesn't."""
    structured = getattr(result, "structured_content", None)
    if not isinstance(structured, dict) or not (
            isinstance(structured.get("weeks"), list) or structured.get("card") == "session"):
        return result
    try:
        return result.model_copy(update={"structured_content": {**structured, "as_of": int(time.time())}})
    except Exception:  # noqa: BLE001 - the stamp is extra
        return result


async def _with_units(result: Any) -> Any:
    """Any answer, for a Garmin set to miles, saying so (Nov 29).

    Only the card tools said it, so an answer from get_activities or
    get_daily_summary went to the model in km with nothing to say the person
    reads miles: asked to convert, it mostly did, and km still leaked through
    (Chris, on Claude and Gemini). Every answer with data says it now.
    """
    structured = getattr(result, "structured_content", None)
    if not isinstance(structured, dict) or getattr(result, "is_error", False) or "error" in structured \
            or structured.get("units"):
        return result
    try:
        if not await _in_miles():
            return result
        return result.model_copy(update={"structured_content": {**structured, "units": "mi",
                                                                 "units_note": MILES_NOTE}})
    except Exception:  # noqa: BLE001 - the answer stands in km without it
        log.debug("could not say the units", exc_info=True)
        return result


def _for_model(result: Any) -> Any:
    """The SDK's result with its text copy compact, and slimmed for a plan."""
    structured = getattr(result, "structured_content", None)
    content = getattr(result, "content", None)
    if (
        not isinstance(structured, dict) or getattr(result, "is_error", False)
        or not content or len(content) != 1 or getattr(content[0], "type", None) != "text"
    ):
        return result
    text = json.dumps(model_copy(structured), ensure_ascii=False, separators=(",", ":"), default=str)
    return result.model_copy(update={"content": [TextContent(type="text", text=text)]})

    async def list_resource_templates(self):
        return await super().list_resource_templates()


# Tools a preview account doesn't see, because a view does the job better and
# offering both lets the model pick the weaker one.
_REPLACED_BY_VIEWS = {"get_plan_chart"}

# Daash Crews live on the hosted server only, where all four are offered to
# everyone, in a crew or not. Claude keeps a tool list across chats, so a list
# that changed on joining would leave the crew card missing from a new chat
# until Claude re-listed; one that never changes can't go stale.
CREW_TOOLS = {"join_crew", "get_crew", "update_crew", "leave_crew"}
# They change what the crew sees, so they are not reads, though Garmin is untouched.
CREW_WRITES = {"join_crew", "update_crew", "leave_crew"}

# What the coach knows about the runner, and their race targets (Dec 5, coach_memory.py): the
# hosted server's alone, like the crew tools (a person's lines live in its database), and the
# same lines the in-app coach reads. They change what Daash keeps, not Garmin.
NOTE_TOOLS = {"get_coach_notes", "update_coach_notes", "set_race_target"}
NOTE_WRITES = {"update_coach_notes", "set_race_target"}

# Tools only preview accounts are offered yet. None at the moment: everything
# built so far is everyone's. The mechanism stays for the next new thing.
# update_shoes until its retire is confirmed on real accounts (Nov 1).
# check_plan while the plan checker is tried out (Nov 5).
_PREVIEW_ONLY: set[str] = {"garmin_official", "get_session", "update_shoes", "check_plan"}


# What a tool is for, as the model should read it. The model chooses a tool by
# its description, and get_plan's docstring reads as if it were only for plans
# made with create_plan. Once a preview feature, now everyone's.
_DESCRIPTIONS = {
    "get_plan": (
        "How the user's training is going, drawn as an interactive plan card: their plan week by "
        "week, each session done, missed or ahead, and the next one; with "
        "nothing scheduled, their recent weeks of running and riding.\n\n"
        "Call it first for any general question about training or a plan "
        "(\"how's my training going\", \"how am I doing\", \"this week\", "
        "\"show my plan\", \"what's next\", \"today's session\", \"am I on "
        "track\"), any plan, a coach's too. Call it alone: its situation says where the user is (a "
        "block under way, about to start or just done; a race ahead with nothing "
        "scheduled; regular running; or getting going) and offers one next step; "
        "recovery, readiness or fitness only if asked or taken up. Not for "
        "\"how was my run\": that's get_activity_details alone. "
        "Without a create_plan plan it reads the calendar around this week. "
        "Sessions carry workout_id and schedule_id for moving or retuning; the "
        "next one carries its steps and target paces. For any other session's "
        "steps, paces, recoveries or cool-down, call get_workout with its "
        "workout_id: never guess them.\n\n"
        "Done means run within a day either side of its date, or any day that "
        "week if started from its workout on the watch. A strength session "
        "counts if any strength activity is recorded in its own week, early "
        "included, never another week's. Off its own day it shows as moved.\n\n"
        "When the user says they have just done a session, call this before "
        "saying whether Garmin has it: don't guess. A strength activity is the "
        "session done even if it was logged in a gym app; the sets and weights "
        "aren't needed to count it. If a session "
        "isn't in Garmin but the user says they did it, trust them and suggest "
        "recording it on the watch next time. If what they did matters for "
        "what comes next and they haven't said, ask for a line. After a hard "
        "or long session in the last two days, ask once, in one short line, how "
        "it felt, and use the answer; not after an easy run.\n\n"
        "The card draws the plan, so don't list it: add what it can't say, such "
        "as how the week is going. Each call draws it again, so answer "
        "follow-ups from that result; call again only when something may have "
        "changed (a session done, a workout moved or added, a new day) or the "
        "user asks to see it again: runs sync through the day, so after any of "
        "those the earlier answer goes stale. Don't call it for a "
        "specific question about a run, sleep, readiness, recovery, fitness or "
        "shoes.\n\n"
        "A week with distance_incomplete leaves a lap-button run out of planned_km, "
        "so that figure is not comparable with another week.\n\n"
        "Args:\n"
        "  label: The code of a plan made with create_plan, e.g. \"HM\". Omit "
        "it for the plan running now, or the calendar."
    ),
}

# Added to a tool's own description, for everyone.
_NOTES = {
    "get_fitness": (
        "\n\nAlso returns the cycling FTP set in Garmin, with watts per kilo "
        "when the user's weight is set. For a general \"how's my training "
        "going\", get_plan is the first call; this adds the fitness markers. "
        "For whether they are improving over months, get_fitness_trends."
    ),
    "get_recovery_trends": (
        "\n\nFor a general \"how's my training going\", get_plan is the first "
        "call; this adds how recovery is keeping up with it."
    ),
    "get_activity_details": (
        "\n\nFor \"how was my run\" call this alone, not with get_plan: the card shows the plan. "
        "For a run, also returns share_image (an image to post), the weather (temperature, dew "
        "point, wind, effect on pace), the shoes worn, the terrain "
        "(climbs, pace by gradient, flat-equivalent pace, "
        "heart-rate decoupling and where it faded) and "
        "earlier runs of the same route. Use "
        "these to explain a run rather than guessing. "
        "For a ride: normalised, average and max power, intensity factor and "
        "training stress against FTP, best efforts from 5 s to an hour, "
        "time in power zones, climbs with VAM and power, "
        "weather and earlier rides of the route. For a "
        "swim: pace per 100 m, pool length, SWOLF, stroke rate and strokes, and "
        "each interval's pace, stroke and rest. "
        "Talk about a swim in those terms, never pace per km."
    ),
    "get_progress": (
        "\n\nIts result is drawn for the user as an interactive plan card, so "
        "there is no need to draw the weeks yourself, and calling it again "
        "draws the card again: fetch it fresh only when a session may have "
        "been done since. For \"how is my plan going\", get_plan is the better "
        "first call, and once it has been shown this is rarely needed too."
    ),
}


# How the plan checker's notes are passed on: the same for every tool that
# answers with them, and in the answer itself, which an account on Garmin's
# official API alone reads without these notes.
CHECKS_NOTE = (
    " Pass any checks on in your own words, briefly, as worth a look rather than "
    "as errors (\"a big jump\", never \"injury risk\"), and change the plan only if "
    "the user wants to."
)


# Added after those, for preview accounts only: where get_session, the
# workout card, takes over from get_plan.
_PREVIEW_NOTES: dict[str, str] = {
    "get_plan": (
        "\n\nA question about one session (\"what's tomorrow\", \"talk me through "
        "Sunday\", today's session in a morning check-in) is get_session's, not this, "
        "even if this plan is already in the chat: one card per reply. Its answer has the "
        "link to the Daash app, for when they ask for the app." + CHECKS_NOTE
    ),
    "create_plan": (
        "\n\nThe answer has checks: plain notes on the plan's shape, such as a big jump "
        "in a week or two hard days in a row. The plan is written whatever they say. "
        "check_plan gives the same notes on a draft before anything is written." + CHECKS_NOTE
    ),
    "update_workout": (
        "\n\nTo change or replace one day's session, give its date: nothing to look up "
        "first. Then call get_session for that date, on its own, to show it as it now is."
    ),
    "get_workout": (
        "\n\nA question about a day's scheduled session (\"what's tomorrow's run\", "
        "\"what's the plan for Sunday\") is get_session's, for that date, even if "
        "the plan is already in the chat: it shows the session as a card. This is "
        "for a saved workout that isn't on the calendar, or, with date, for reading a "
        "session's steps before changing part of it, which draws no card."
    ),
}


# What each tool does, for an account on Garmin's official API alone, which is
# how the directories list Daash. Only what the tool does and takes: no other
# tool named, nothing on how to answer. The routing lives in the server's
# instructions instead.
OFFICIAL_DESCRIPTIONS = {
    "get_readiness": (
        "A recovery check for a day: last night's sleep, overnight HRV, resting heart rate, Body "
        "Battery gained overnight and the last week's training, each against the user's own recent "
        "normal, with a call of ready_for_hard, fine_with_care, go_easy or not_enough_data (no call "
        "until a week of nights gives an HRV baseline; an early one until about three weeks). It is "
        "Daash's read of those figures; Garmin's own readiness score isn't shared through its "
        "official API.\n\n"
        "Args:\n"
        "  date: The day. YYYY-MM-DD, 'today', 'yesterday' or an offset like '-1'. Defaults to today."
    ),
    "get_daily_summary": (
        "One day's health summary: steps, calories, resting heart rate, Body Battery and stress, "
        "with what charged or drained Body Battery and the longest stressful spells.\n\n"
        "Args:\n"
        "  date: The day. YYYY-MM-DD, 'today', 'yesterday' or an offset like '-3'. Defaults to today."
    ),
    "get_sleep_data": (
        "One night's sleep: stages, sleep score, and overnight breathing rate and SpO2 against "
        "the user's usual.\n\n"
        "Args:\n"
        "  date: The date the user woke up on. YYYY-MM-DD, 'today', 'yesterday' or an offset "
        "like '-3'. Defaults to today."
    ),
    "get_activities": (
        "Recent runs, rides, swims and other activities, with distance, duration, pace or speed "
        "and heart-rate zones. Swims carry pace per 100 m, pool length, SWOLF and stroke rate.\n\n"
        "Args:\n"
        "  limit: Most activities to return, 1-50. Defaults to 10.\n"
        "  start_date: Optional first day of a range, YYYY-MM-DD.\n"
        "  end_date: Optional last day of the range. Defaults to today when start_date is given."
    ),
    "get_activity_details": (
        "One activity in detail: laps and splits with pace and heart rate. A run also carries "
        "the weather during it, the terrain (climbs, pace uphill, flat and downhill, heart-rate "
        "drift), earlier runs of the same route and a link to an image of the run to post. A ride carries power figures, best efforts, "
        "time in power zones and climbs. A swim carries pace per 100 m, SWOLF, strokes and each "
        "interval with its rest.\n\n"
        "Args:\n"
        "  activity_id: The activity's id."
    ),
    "list_workouts": (
        "The structured workouts saved in the user's Garmin workout library.\n\n"
        "Args:\n"
        "  limit: Most workouts to return, 1-100. Defaults to 20."
    ),
    "get_workout": (
        "The steps of one saved or scheduled workout: each step with its distance or time and "
        "target. Repeats keep their structure, e.g. 8 x [1 km at a target, 60 s recovery].\n\n"
        "Args:\n"
        "  workout_id: The workout's id.\n"
        "  date: Or the day it is scheduled on."
    ),
    "create_workout": (
        "Create a new structured workout in the user's Garmin workout library. It never edits an "
        "existing one. A workout reaches the watch once it is scheduled on a date. "
        "A gym, strength, Pilates, yoga, mobility, cardio or HIIT session uses this with that sport "
        "and duration_seconds on each step (3600 is one hour). It is saved as that Garmin sport, "
        "not a run, and it adds no distance to the weekly running total. A gym or weights session's "
        "sport is strength.\n\n"
        "Args:\n"
        "  name: Shown in Garmin Connect and on the watch.\n"
        "  steps: Ordered steps, each with \"type\" (warmup, interval, recovery, rest, cooldown "
        "or repeat) and exactly one of \"duration_seconds\", \"distance_meters\" or "
        "\"until_lap\": true (ends on the lap button). A repeat is "
        "{\"type\": \"repeat\", \"times\": 5, \"steps\": [...]} and can't contain another repeat. "
        "Optional target on a step: \"pace\" (min/km, \"4:05\" or [\"4:00\", \"4:10\"]), \"hr\" "
        "(bpm [150, 165]; a cap {\"max\": 140}, best for easy runs; or a zone, \"z2\" or \"z3-z4\") or \"power\" (watts, 250 "
        "or [240, 260]; a share of the FTP set in Garmin, \"95%\" or [\"88%\", \"94%\"]; or a "
        "power zone, \"z3\"). A pace target narrower than 5 s/km either side is widened to that, "
        "and a single power value becomes a range 5% either side. Example, 15 min warm-up, "
        "5 x 1 km at 4:05 with 90 s recoveries, 10 min cool-down: "
        "[{\"type\": \"warmup\", \"duration_seconds\": 900}, {\"type\": \"repeat\", \"times\": 5, "
        "\"steps\": [{\"type\": \"interval\", \"distance_meters\": 1000, \"pace\": \"4:05\"}, "
        "{\"type\": \"recovery\", \"duration_seconds\": 90}]}, "
        "{\"type\": \"cooldown\", \"duration_seconds\": 600}]\n"
        "  sport: running (default), cycling, swimming, walking, hiking, strength, pilates, yoga, "
        "mobility, cardio or hiit. strength, pilates, yoga, mobility, cardio and hiit are timed: "
        "each step has duration_seconds or until_lap, and no distance_meters.\n"
        "  description: Optional note stored with the workout.\n"
        "  pool_length_meters: For a swim, 25 (default) or 50.\n\n"
        "A swim's steps are whole pool lengths (100, 200...), each with an optional \"stroke\": "
        "freestyle, backstroke, breaststroke, butterfly, im, drill or any. Its \"pace\" is per "
        "100 m (\"1:45\") and shows on the step as a note rather than an alert. A \"rest\" with no "
        "duration waits for the lap button; \"duration_seconds\" fixes its length. A \"note\" "
        "(e.g. \"kick with board\") shows on the step."
    ),
    "update_workout": (
        "Change an existing workout in place: its name, steps, description or pool length. It "
        "keeps its id, so dates it is already scheduled on stay scheduled and the watch gets the "
        "new version at its next sync. Use it to change or rename future sessions, rather than "
        "deleting and re-uploading them, which loses history and can leave duplicates. A name "
        "ending in another plan code, \"Long run 18k · MAR\", moves the session to that block. New "
        "steps replace the whole old list, and the result carries the steps that were replaced.\n\n"
        "Args:\n"
        "  workout_id: The workout's id.\n"
        "  name: New name. Omit to keep the current one.\n"
        "  steps: New step list, in the same shape as when creating a workout, replacing the old "
        "one entirely. Omit to keep it.\n"
        "  sport: Only with steps, and only to change the sport. strength, pilates, yoga, mobility, "
        "cardio or hiit saves it as that timed session.\n"
        "  description: New note. Omit to keep the current one.\n"
        "  pool_length_meters: For a swim, a new pool length. Omit to keep it.\n"
        "  date: Instead of workout_id, the day it is scheduled on: 'today', 'tomorrow' or "
        "YYYY-MM-DD. Only that day changes."
    ),
    "find_exercises": (
        "Search Garmin's strength exercise catalogue by name. Plurals, word order, abbreviations "
        "(RDL, DB) and everyday names work, as they do when creating a strength workout, and the "
        "best match comes first.\n\n"
        "Args:\n"
        "  query: Part of an exercise name, e.g. \"bench press\" or \"row\".\n"
        "  limit: How many matches to return. Defaults to 25."
    ),
    "create_strength_workout": (
        "Create a new strength workout in the user's Garmin workout library. It never edits an "
        "existing one. Common exercise names work as typed (\"RDLs\", \"glute bridge\", \"DB step-ups\"), so "
        "there's no need to search first. Say the equipment for split squats, Bulgarian split squats, "
        "reverse lunges, hip thrusts and single-leg deadlifts or RDLs (\"Dumbbell Reverse Lunge\"): "
        "Garmin only has them with it. If any name is unclear, nothing is created and one error "
        "lists every name to change, with suggestions.\n\n"
        "Args:\n"
        "  name: Shown in Garmin Connect and on the watch.\n"
        "  exercises: Ordered list of blocks, each with \"exercise\" (catalogue name, e.g. "
        "\"Barbell Bench Press\"), \"sets\" (default 3), \"reps\" (default 10), \"rest_seconds\" "
        "(rest after each set, default 90) and optional \"weight_kg\". Example: "
        "[{\"exercise\": \"Barbell Bench Press\", \"sets\": 4, \"reps\": 8, \"rest_seconds\": 120, "
        "\"weight_kg\": 70}, {\"exercise\": \"Triceps Press-down\", \"sets\": 3, \"reps\": 12, "
        "\"rest_seconds\": 60}]\n"
        "  description: Optional note stored with the workout."
    ),
    "schedule_workout": (
        "Put a saved workout on a date in the user's Garmin calendar, which is what sends it to "
        "the watch.\n\n"
        "Args:\n"
        "  workout_id: The workout's id.\n"
        "  date: The day. YYYY-MM-DD, 'today', 'tomorrow' or an offset like '+3'."
    ),
    "unschedule_workout": (
        "Take a workout off a day in the user's Garmin calendar. The workout itself stays in the "
        "library and can be scheduled again. When more than one workout sits on the day, they "
        "are listed back and nothing is removed.\n\n"
        "Args:\n"
        "  date: The day to clear. YYYY-MM-DD, 'today', 'tomorrow' or an offset like '+3'.\n"
        "  schedule_id: One specific calendar entry to remove. Takes precedence over date."
    ),
    "delete_workout": (
        "Delete a workout from the user's Garmin workout library, permanently. Changing or renaming "
        "one in place keeps its dates and history; deleting it loses them. Recorded "
        "activities can't be deleted here. The first call deletes nothing: it returns the "
        "workout's name, and only a second call passing that exact name as confirm deletes it.\n\n"
        "Args:\n"
        "  workout_id: The workout's id.\n"
        "  confirm: The workout's exact name, as the first call returns it."
    ),
    "get_progress": (
        "Which planned sessions got done, week by week, drawn as an interactive plan card. A "
        "session counts as done when an activity happened within a day either side of its date "
        "and ran at least roughly as long as planned. Each completed session carries a "
        "plain-English reason for the match. Effort is not judged.\n\n"
        "Args:\n"
        "  weeks: How many weeks back to report, including this one, 1-12."
    ),
    "create_plan": (
        "Create a whole training block at once: each session built as a structured workout and "
        "scheduled on its date in the user's Garmin calendar. Every session is checked before "
        "anything is created, so a mistake leaves no half plan. Each workout's name ends with "
        "the plan code after a middle dot, \"Threshold 5x1k · HM\"; nothing is stored outside "
        "Garmin. A new block needs its own code; later weeks of the same block reuse its code. "
        "Change sessions in place rather than deleting and re-creating them. The "
        "result is the new block drawn as an interactive plan card.\n\n"
        "Args:\n"
        "  goal: What the block is for, e.g. \"Half marathon, 1:40, 15 November\".\n"
        "  sessions: One per session, any order, at most 170: \"date\" (YYYY-MM-DD, today to 30 "
        "weeks out), \"name\" (short, as on the watch: \"Long run 18k\"), \"steps\" (as for a "
        "single workout), and optional \"sport\" (running by default; \"cycling\", \"swimming\" "
        "or \"strength\" too, for a triathlon block or a runner's gym days), \"description\", "
        "\"pool_length_meters\" (25 by default) and \"phase\" (one short word such as \"Base\", "
        "\"Build\", \"Peak\" or \"Taper\", the taper included; the card bands the weeks by it). "
        "A strength session has \"exercises\" (as for a strength workout) instead of \"steps\"; name the "
        "equipment for split squats, reverse lunges, hip thrusts and single-leg deadlifts or RDLs, as "
        "Garmin only has them with it. "
        "Days without a session are rest days.\n"
        "  label: 2 or 3 letters or digits for the plan code, e.g. \"HM\", \"10K\", \"MAR\". "
        "From the goal when omitted.\n"
        "  name: A short name for the block, shown as the card's title, e.g. \"Marathon build\".\n"
        "  method: The methodology in a few words, shown under the name, e.g. \"80/20\".\n"
        "  milestones: Up to 4 points on the way to the goal, drawn as a timeline: "
        "{\"label\": \"Half check\", \"date\": \"2026-11-29\", \"target\": \"1:22\"}, date and "
        "target optional.\n"
        "  existing: If told runs are already on those days, ask the user: \"replace\" "
        "unschedules them, \"keep\" leaves both."
    ),
    "get_plan": (
        "The user's training plan week by week, drawn as an interactive plan card: each session "
        "done, missed, moved or ahead, and the next session with its steps and target paces. "
        "With nothing scheduled, it shows the user's recent weeks of running and riding instead. "
        "Sessions carry workout_id and schedule_id. A session counts as done when run within a "
        "day either side of its date, or any day that week when started from its workout on the "
        "watch; a strength session counts when any strength activity is recorded in its week. "
        "The result also says where the user is: a block under way, about to start or just "
        "done, a race ahead with nothing scheduled, regular running, or getting going. "
        "A week with distance_incomplete leaves a lap-button run out of planned_km. That figure "
        "is a lower bound, not the week's full mileage, and not a figure for a week-to-week "
        "mileage comparison.\n\n"
        "Args:\n"
        "  label: The code of a plan Daash created, e.g. \"HM\". Omit it for the plan running "
        "now, or the calendar around this week."
    ),
    "remove_plan": (
        "Take the rest of a plan off the user's Garmin calendar and out of the workout library. "
        "For abandoning a block, not for changing sessions or adding the next one. "
        "Only sessions from today onward are removed; past ones stay. The first call removes "
        "nothing and reports what would go; a second call with confirm set to the plan code "
        "removes it.\n\n"
        "Args:\n"
        "  label: The plan code, e.g. \"HM\".\n"
        "  confirm: The plan code again, to go ahead."
    ),
    "get_crew": (
        "The user's Daash crew this week, drawn as a card: a few friends' easy and long runs "
        "(day and distance), the crew's standing club run, and the days members are already "
        "running the same kind of run at a usual time they share. Hard sessions show only as "
        "\"hard\". Each member's runs are as of the last time they looked at their own plan "
        "(\"updated_on\"). The result includes group_message, the week as text for a group "
        "chat, and, when the crew's page is on, page_url. Says so when the user isn't in a "
        "crew.\n\n"
        "Args:\n"
        "  week_of: Any date in the week to show. Defaults to this week, or on a Sunday to the "
        "week ahead."
    ),
    "join_crew": (
        "Join a friend's Daash crew with an invite code, or start a new crew. Members see each "
        "other's chosen name, usual running times, and the day and distance of their easy and "
        "long runs for the next two weeks; hard sessions show only as \"hard\", and nothing "
        "else from Garmin is shared.\n\n"
        "Args:\n"
        "  your_name: What the crew calls the user.\n"
        "  code: The invite code, like \"DC-7Q4M\", to join a friend's crew.\n"
        "  start_new_crew: True to start a crew instead of joining one.\n"
        "  crew_name: Optional, when starting. Defaults to the user's name, \"Bart's crew\".\n"
        "  usual_times: When the user usually runs, as any of weekday_morning, "
        "weekday_afternoon, weekday_evening, weekend_morning, weekend_afternoon, weekend_evening. "
        "Runs on the same day are matched by these.\n"
        "  goes_to_club_run: Whether the user usually goes to the crew's club run.\n"
        "  club_run_day: Optional, when starting: the day of a run the crew already does "
        "together every week, e.g. \"fri\". It shows on everyone's week and is never offered "
        "as a match.\n"
        "  club_run_time: Its start time, \"HH:MM\".\n"
        "  club_run_km: Its distance in km.\n"
        "  club_run_place: Where it starts, a few words."
    ),
    "update_crew": (
        "Change the user's details in their Daash crew, or the crew's settings. Anyone can "
        "change their own name, usual times and club-run attendance; whoever started the crew "
        "can also rename it, change its club run, remove a member, and turn its page link on or "
        "off. Only what is passed changes. Turning the page link on or replacing it takes "
        "confirm=true; anyone with the link sees members' first names, the days they run, the "
        "time of day, and whether each run is easy, long or hard.\n\n"
        "Args:\n"
        "  your_name: A new name for the user in the crew.\n"
        "  usual_times: When the user usually runs, in the same values as when joining.\n"
        "  goes_to_club_run: Whether the user usually goes to the club run.\n"
        "  crew_name: A new name for the crew.\n"
        "  club_run_day: The club run's day, e.g. \"fri\", or \"none\" to drop it.\n"
        "  club_run_time: Its start time, \"HH:MM\".\n"
        "  club_run_km: Its distance in km.\n"
        "  club_run_place: Where it starts.\n"
        "  remove_member: The name of a member to take out of the crew.\n"
        "  group_link: \"on\" for a page link the group can open to see this week and next, "
        "\"new\" to replace it (the old one stops working), \"off\" to stop it.\n"
        "  confirm: True to turn the page link on or replace it."
    ),
    "leave_crew": (
        "Leave the user's Daash crew and delete what it kept of their runs. The crew stops "
        "seeing their runs at once; the last member to leave deletes the crew. Nothing happens "
        "unless confirm is true.\n\n"
        "Args:\n"
        "  confirm: True to leave."
    ),
    "get_connection_status": (
        "Whether Daash is connected to the user's Garmin account through Garmin's official API, "
        "and whether Garmin allows it to write workouts. Never returns a token."
    ),
    "get_coach_notes": (
        "What the Daash coach knows about the user: up to 12 short lines they agreed to keep, such "
        "as goal times, paces they trust or days they can't run, each with its line number."
    ),
    "update_coach_notes": (
        "Save, change or forget one line of what the Daash coach knows about the user, in their "
        "words, one fact a line. Up to 12 lines of 140 characters.\n\n"
        "Args:\n"
        "  note: The line to save, or the new words for line.\n"
        "  line: A line's number, to change or forget.\n"
        "  forget: True to forget line."
    ),
    "set_race_target": (
        "Set the user's own target time for a race in their training plan, a finish time or a range "
        "(\"1:21 to 1:22\", \"sub 3:00\"); \"none\" clears it. Shown with the race wherever the plan "
        "is read, in place of the plan's own target.\n\n"
        "Args:\n"
        "  race: The race's name as the plan lists it.\n"
        "  target: The finish time or range.\n"
        "  date: The race's date, YYYY-MM-DD, when two races share a name."
    ),
}


def _untitled(schema: Any, in_properties: bool = False) -> Any:
    """A JSON schema without the titles the SDK writes on every field.

    "title": "Date" beside a field named date tells the model nothing and is
    sent with every message. A parameter that is itself called title stays.
    """
    if isinstance(schema, list):
        return [_untitled(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    return {
        key: _untitled(value, in_properties=key == "properties" and not in_properties)
        for key, value in schema.items()
        if in_properties or not (key == "title" and isinstance(value, str))
    }


def _compact_doc(text: str) -> str:
    """A description without the indentation it has as a docstring.

    The tool list goes to the model with every message, so its spacing counts
    against the person's usage limit. Nesting keeps half its indent.
    """
    lines = inspect.cleandoc(text).splitlines()
    return "\n".join(" " * ((len(line) - len(line.lstrip(" "))) // 2) + line.strip() for line in lines)


# The run card in chat (Nov 11): for everyone since the evening of 11 Nov, after
# preview accounts tried it that morning. GARMIN_MCP_RUN_CARD=0 takes it back
# to preview accounts alone. Never on Garmin's official API alone: a new way of
# showing its data waits for the 30 days' notice Garmin asks for (6.6).
def run_card_on(alone: bool | None = None) -> bool:
    alone = _ALONE.get() if alone is None else alone
    return not alone and _CARDS.get() and (os.environ.get("GARMIN_MCP_RUN_CARD", "1") != "0" or preview.enabled())


def _plain_schema(schema: Any) -> Any:
    """A schema without anyOf, for apps whose function calling handles it badly (Nov 13: Gemini, Grok).

    Every union here is an optional value or null, or an id given as a number
    or text. The first becomes its value's type (leaving it out is how to say
    none); the second a number, which the tool turns text into anyway. The
    tools still accept what they did: only what the model is shown changes.
    """
    if isinstance(schema, list):
        return [_plain_schema(v) for v in schema]
    if not isinstance(schema, dict):
        return schema
    out = {k: _plain_schema(v) for k, v in schema.items() if k != "anyOf"}
    union = schema.get("anyOf")
    if isinstance(union, list):
        kinds = [u for u in union if isinstance(u, dict) and u.get("type") != "null"]
        if len(kinds) > 1 and {u.get("type") for u in kinds} == {"integer", "string"}:
            kinds = [{"type": "integer"}]
        if len(kinds) == 1:
            out = {**_plain_schema(kinds[0]), **out}
            if out.get("default", 0) is None:
                del out["default"]
        else:
            out["anyOf"] = _plain_schema(union)
    return out


# Whether a call gets the check on workouts (injury_workouts.py). "all": from an assistant. "none": what the runner does by hand in
# the app, the plan builder, and Coach's cards, which come after Coach's own advice and are confirmed.
NIGGLE_CHECK: ContextVar[str] = ContextVar("daash_niggle_check", default="all")
# Who has had the advice about what holds now, and when (_niggle_gate): in memory only, so a restart gives it once more.
_NIGGLE_TOLD: dict[tuple, float] = {}
NIGGLE_TOLD_AFTER, NIGGLE_TOLD_FOR = 10, 3600   # seconds: sooner is the assistant's own retry; later it is said again


async def niggle_now():
    """What holds for this person's open niggles (injury_rules.Effective), or None: none open, or the flag off."""
    if not crews.available() or not (person := _note_person()):
        return None
    return await anyio.to_thread.run_sync(lambda: niggles.effective_now(person) if niggles.enabled(person) else None)


async def _niggle_gate(sessions: Callable[[], Any]) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """(the advice in place of the write, or None when these workouts may go; what to add to the answer). `sessions` gives
    injury_workouts.Session rows, and is only called with a niggle open, so nobody else pays for a read.

    The advice comes once: the call goes when it is made again after the runner has had time to answer, for an hour, while what
    holds is the same. At once is an assistant answering for them, so it gets the advice again. After an emergency it never goes."""
    now = await niggle_now() if NIGGLE_CHECK.get() != "none" else None
    if now is None:
        return None, {}
    rows = sessions()
    rows = await rows if inspect.isawaitable(rows) else rows
    today, brief = clock.today(), {"niggle_now": injury_workouts.brief(now)}
    problems = injury_workouts.problems(now, rows, today)
    if not problems:
        return None, brief
    key, at = (_note_person(), now.kind, now.reason, now.level), time.monotonic()
    for old in [k for k, since in list(_NIGGLE_TOLD.items()) if at - since > NIGGLE_TOLD_FOR]:
        _NIGGLE_TOLD.pop(old, None)
    if now.kind != "emergency" and at - _NIGGLE_TOLD.setdefault(key, at) >= NIGGLE_TOLD_AFTER:
        return None, {**brief, "went_after_advice": injury_workouts.WENT}
    return injury_workouts.refused(now, problems), brief


def _niggle_session(workout: Any, seconds: Any = None, day: Any = None, **more: Any):
    """A workout about to be written, or as Garmin has it, for _niggle_gate."""
    payload = workout if isinstance(workout, dict) else workout.to_dict()
    if seconds is not None:
        payload = {**payload, "estimatedDurationInSecs": seconds}
    return injury_workouts.saved(payload, day if day is None or isinstance(day, date_cls) else date_cls.fromisoformat(day), **more)


async def _niggle_levels() -> tuple[str, ...]:
    """The injury tolerances this person may choose (niggles.py), () with it off. Asked off the event loop: it may ask PostHog."""
    if not crews.available() or not (person := _note_person()):
        return ()
    return await anyio.to_thread.run_sync(lambda: niggles.offered(person) if niggles.enabled(person) else ())


def _with_niggles(tool, levels: tuple[str, ...]):
    """The two notes tools with a runner's niggles in them (niggle_tools.py), or, with that off, as they were before it."""
    if tool.name == "get_coach_notes" and levels:
        return tool.model_copy(update={"description": (tool.description or "") + niggle_tools.READ_DOC})
    if tool.name != "update_coach_notes":
        return tool
    update: dict[str, Any] = {"description": (tool.description or "") + niggle_tools.WRITE_DOC} if levels else {}
    for field in ("input_schema", "inputSchema"):
        if isinstance(got := getattr(tool, field, None), dict) and "niggle" in (got.get("properties") or {}):
            rest = {k: v for k, v in got["properties"].items() if k != "niggle"}
            update[field] = {**got, "properties": {**rest, **({"niggle": niggle_tools.schema(levels)} if levels else {})}}
    return tool.model_copy(update=update)


def _with_description(tool, *, preview_on: bool, alone: bool = False, cards: bool = True):
    text = OFFICIAL_DESCRIPTIONS.get(tool.name) if alone else _DESCRIPTIONS.get(tool.name)
    if alone and text is not None:
        preview_on = False
    elif text is None and tool.name in _NOTES:
        text = (tool.description or "").rstrip() + _NOTES[tool.name]
    if preview_on and tool.name in _PREVIEW_NOTES:
        text = (text or tool.description or "").rstrip() + _PREVIEW_NOTES[tool.name]
    text = _compact_doc(text or tool.description or "")
    update = {"annotations": _annotations(tool.name)}
    for field in ("input_schema", "output_schema", "inputSchema", "outputSchema"):
        if isinstance(getattr(tool, field, None), dict):
            update[field] = _untitled(getattr(tool, field)) if cards else _plain_schema(_untitled(getattr(tool, field)))
    if tool.name in _TITLES:
        update["title"] = _TITLES[tool.name]
    # Preview accounts see the redesigned plan card while it's being tried, only
    # with GARMIN_MCP_PLAN2_CARD=1. Off since Nov 24: it had stopped drawing in
    # Claude (last on Android 21 Nov), leaving a card that never loads.
    view = ((getattr(tool, "meta", None) or {}).get("ui") or {}).get("resourceUri")
    if preview_on and not alone and view == PLAN_VIEW and os.environ.get("GARMIN_MCP_PLAN2_CARD") == "1":
        update["meta"] = {**tool.meta, "ui": {**tool.meta["ui"], "resourceUri": PLAN2_VIEW}, "ui/resourceUri": PLAN2_VIEW}
    # The run card, where it's on; elsewhere runs answer in writing.
    if view == RUN_VIEW and (alone or not (preview_on or os.environ.get("GARMIN_MCP_RUN_CARD", "1") != "0")):
        update["meta"] = {k: v for k, v in (tool.meta or {}).items() if k not in ("ui", "ui/resourceUri")} or None
    # An app that draws no cards isn't told about them: no view to fetch.
    if not cards and (tool.meta or {}).get("ui"):
        update["meta"] = {k: v for k, v in (update.get("meta") or tool.meta or {}).items()
                          if k not in ("ui", "ui/resourceUri")} or None
    if text:
        update["description"] = text
    return tool.model_copy(update=update)


# What a person sees for a tool in Claude's list of steps, where the bare name
# "Get plan" undersells it.
_TITLES = {"get_plan": "Training plan and progress"}


# Tools that take something away: a workout, a plan, a date on the calendar,
# a workout's old steps, or everything a crew kept for the person.
DESTRUCTIVE = {
    "delete_workout", "remove_plan", "unschedule_workout", "move_workouts", "update_workout", "leave_crew", "update_crew",
    "garmin_official", "update_coach_notes", "set_race_target",
}
# Tools that reach past the person's own account: update_crew can put the
# crew's week on a page anyone with its link can open.
OPEN_WORLD = {"update_crew"}

# Each tool's name as a directory listing shows it. Claude's Connectors
# Directory flags any tool without one in its annotations.
_ANNOTATION_TITLES = {
    "find_exercises": "Find exercises",
    "get_activities": "Get activities",
    "get_activity_details": "Get activity details",
    "get_connection_status": "Check Garmin connection",
    "get_crew": "Get crew week",
    "get_daily_summary": "Get daily summary",
    "get_fitness": "Get fitness markers",
    "get_fitness_trends": "Get fitness trends",
    "get_heart_rate": "Get heart rate",
    "get_plan": "Get training plan",
    "get_profile": "Get profile and records",
    "get_progress": "Get plan progress",
    "get_readiness": "Get training readiness",
    "get_recovery_trends": "Get recovery trends",
    "get_shoes": "Get shoes",
    "get_sleep_data": "Get sleep",
    "get_workout": "Get workout",
    "list_workouts": "List workouts",
    "create_plan": "Create training plan",
    "create_strength_workout": "Create strength workout",
    "create_workout": "Create workout",
    "schedule_workout": "Schedule workout",
    "update_activity": "Update activity details",
    "update_shoes": "Add or retire shoes",
    "join_crew": "Join or start crew",
    "update_crew": "Update crew",
    "delete_workout": "Delete workout",
    "remove_plan": "Remove training plan",
    "unschedule_workout": "Unschedule workout",
    "move_workouts": "Move workouts",
    "update_workout": "Update workout",
    "get_health_metrics": "Get health metrics",
    "get_training_status": "Get training status",
    "get_performance": "Get performance",
    "get_body": "Get weight and body composition",
    "get_lifestyle": "Get steps, floors and intensity",
    "get_devices_gear": "Get devices and gear",
    "create_course": "Create course",
    "garmin_query": "Read other Garmin data",
    "leave_crew": "Leave crew",
    "garmin_official": "Garmin official API (preview)",
    "check_plan": "Check training plan",
    "get_coach_notes": "Get what the coach knows",
    "update_coach_notes": "Update what the coach knows",
    "set_race_target": "Set race target",
    "card_app_link": "Open in Daash app (card button)",
}


def _annotations(name: str) -> ToolAnnotations:
    """Say which tools only read. Claude groups those apart from the ones that
    write, so a person can allow every read at once and still be asked before
    anything changes in their Garmin account."""
    return ToolAnnotations(
        title=_ANNOTATION_TITLES.get(name),
        readOnlyHint=name not in WRITES and name not in CREW_WRITES and name not in NOTE_WRITES,
        destructiveHint=name in DESTRUCTIVE,
        # Every other tool works on the person's own Garmin account, a closed
        # world, not the open web; saying otherwise invites more caution than it needs.
        openWorldHint=name in OPEN_WORLD,
    )


def _server() -> MCPServer:
    """The server, introduced to clients with a name, a site and an icon.

    Without these a connector list shows a grey initial where the icon should
    be. Older SDKs don't take the extra fields, so they are dropped rather than
    letting a cosmetic detail stop the server starting.
    """
    try:
        from mcp.types import Icon

        return _Server(
            # The name a client is told it's talking to: Daash, not a
            # trademark (ChatGPT's directory review, Nov 5).
            "daash",
            title="Daash",
            instructions=_INSTRUCTIONS,
            website_url=WEBSITE,
            icons=[
                Icon(src=f"{SITE}/icon-512.png", mime_type="image/png", sizes=["512x512"]),
                Icon(src=f"{SITE}/favicon.svg", mime_type="image/svg+xml", sizes=["any"]),
            ],
        )
    except (ImportError, TypeError):
        return _Server("daash", instructions=_INSTRUCTIONS)


mcp = _server()
# The instructions go out with every initialize: make them follow the person
# asking, the way the tool list does.
_low = getattr(mcp, "_lowlevel_server", None)
if _low is not None and not isinstance(type(_low).__dict__.get("instructions"), _Instructions):
    _kept = _low.instructions
    _low.__class__ = type(type(_low).__name__, (type(_low),), {"instructions": _Instructions()})
    _low.instructions = _kept


# Anything that fetches an icon by convention, rather than by asking the
# server, asks the host it was given. Only the hosted server answers over
# HTTP; over stdio these are inert.
def _icon_redirects() -> None:
    from starlette.responses import RedirectResponse

    for name in ("favicon.ico", "favicon.svg", "apple-touch-icon.png"):
        async def redirect(request, _name=name):
            return RedirectResponse(f"{SITE}/{_name}", status_code=301)

        mcp.custom_route(f"/{name}", methods=["GET"])(redirect)


try:
    _icon_redirects()
except Exception:  # noqa: BLE001 - an SDK without custom routes still serves tools
    log.debug("icon routes not registered", exc_info=True)

# --------------------------------------------------------------------------
# Apps: views a host can draw inline, beside a tool's result
# --------------------------------------------------------------------------
#
# Hosts that support MCP Apps (Claude, ChatGPT, VS Code) read the resource a
# tool points at and render it in a sandboxed frame, handing it the tool's
# result. Every other host ignores the pointer and shows the JSON, so the text
# answer stays complete on its own.

APP_MIME = "text/html;profile=mcp-app"
_UI = Path(__file__).parent / "ui"


def _versioned(name: str, filename: str) -> str:
    """The view's URI, with a digest of its contents at the end.

    Hosts may keep a view they have already fetched. A changed view gets a new
    address, so the next chat fetches it fresh and nobody has to reconnect.
    """
    try:
        digest = hashlib.sha256((_UI / filename).read_bytes()).hexdigest()[:10]
    except OSError:
        digest = "missing"
    return f"ui://garmin/{name}/{digest}"


PLAN_VIEW = _versioned("plan", "plan.html")
# The redesigned plan card (Nov 2026), for preview accounts until it's the card.
PLAN2_VIEW = _versioned("plan2", "plan2.html")
SESSION_VIEW = _versioned("session", "session.html")
CREW_VIEW = _versioned("crew", "crew.html")
# One run, as a card (Nov 11): the handoff's Run Card, for preview accounts first.
RUN_VIEW = _versioned("run", "run.html")


# Said to the model ahead of the data whenever a view is drawing it. Read at
# the moment the model decides how to answer, which a tool description, read
# once at the start of a chat, isn't: without it the model sometimes drew its
# own version of the plan from an older answer in the chat.
VIEW_NOTE = (
    "The user is looking at this as an interactive plan card, drawn from the "
    "data below and fetched just now, so it is current. Don't draw the plan "
    "again or list it day by day: answer in a few sentences about what matters, "
    "such as how the week is going and what's next. If the user asks for the plan "
    "in another form (an artifact, a document, a table, a PDF), make it from the "
    "data below; the card's share icon also saves a scheduled plan whole, as a PDF "
    "or an image. To share one run (for Strava, Instagram or a story), tap it on "
    "the card, then Share this run: it makes the image, post or story size, so "
    "point the user there rather than drawing one. Use the ids below for any change. "
    "If there is a situation below, close with its offer as one short question in "
    "your own words, unless the user already asked for that or it was offered "
    "earlier in this chat; fetch nothing more until they ask or say yes."
)


SESSION_NOTE = (
    "The user is looking at this session as a card, drawn from the data below "
    "and fetched just now: its distance, time, pace, steps and week. Don't list "
    "the steps again: say in a few sentences what matters about it, such as how "
    "to run it and how it fits the week. If it shows a change, say what changed "
    "in a line. Use the ids below for any change. The card's See the week button "
    "asks to see the week: when the user taps it or asks for the week, answer that "
    "next message with get_plan, which draws the week as the plan card. This card is "
    "this answer's one card, so don't call get_plan or any other card tool now."
)


RUN_NOTE = (
    "The user is looking at this run as a card, drawn from the data below: its numbers, "
    "the laps as a chart (reps in colour, easy and recovery laps in grey), each rep's pace "
    "and heart rate, and a one-line verdict. Don't list the laps or reps again: say in a few "
    "sentences what matters about the run and what it means for the plan. The card's Share "
    "button makes the image to post, so point there rather than pasting the share link, "
    "unless they ask for the link or the caption."
)


# The same notes for an app that draws no cards (Nov 13: Gemini, Grok): the
# person sees only what the model writes, so the answer carries what matters,
# and a short table when the plan, a week, a session or a run is asked for.
TEXT_NOTES = {
    VIEW_NOTE: (
        "This app doesn't show Daash's cards: the user sees only what you write. The data below was "
        "fetched just now, so it is current. Answer in a few sentences about what matters, such as how the "
        "week is going and what's next. When they ask to see the plan or a week, show it as a short table "
        "(day, session, distance, target pace), this week first, not the whole block unless asked. Use the "
        "ids below for any change. If there is a situation below, close with its offer as one short question "
        "in your own words, unless the user already asked for that or it was offered earlier in this chat."
    ),
    SESSION_NOTE: (
        "This app doesn't show Daash's cards: the user sees only what you write. Give the session as a "
        "short table of its steps (step, duration or distance, target), then a sentence or two on how to "
        "run it and how it fits the week. If it shows a change, say what changed in a line. Use the ids "
        "below for any change."
    ),
}


def _for_view(result: Any, note: str = VIEW_NOTE) -> Any:
    """A tool's result with the note to the model as its first field.

    In the data itself rather than a separate text block, because some hosts
    hand the model the structured content and others the text: this way the
    note reaches it either way. The view ignores the field.
    """
    if not isinstance(result, dict) or "error" in result:
        return result
    if not _CARDS.get():
        note = TEXT_NOTES.get(note, note)
    return {"for_the_assistant": note, **result}


# Who has been told which tool list: a host keeps the tool list it fetched,
# across chats, and with it each view's address, so a new tool or a changed
# card stays out of sight until it re-lists. tools/list_changed asks it to,
# after whichever tool a person calls first, once per person per listing.
# The listing changes when they try the preview, and the memory empties on
# deploy, which is when tools and view addresses change.
_TOLD: dict[Any, str] = {}


def _listing() -> str:
    """What decides which tools this person is shown, beyond the deploy."""
    return f"preview={preview.enabled()} crews={crews.available()}"


async def _refresh_tool_list(ctx: Any, listing: str) -> None:
    if ctx is None:
        return
    # By person on the hosted server: a session object is dropped when idle,
    # and a new one can reuse its id, which would pass one person's turn on.
    member = crews.current()
    key = member.key if member is not None else id(session_mod.current_session())
    if _TOLD.get(key) == listing:
        return
    _TOLD[key] = listing
    if len(_TOLD) > 20000:
        _TOLD.clear()
    try:
        # Sent as part of the request being answered: the hosted server keeps
        # no stream open between requests, so a notice tied to none is dropped.
        request = ctx.request_context
        for notice in (types.ToolListChangedNotification(), types.ResourceListChangedNotification()):
            await request.session.send_notification(notice, related_request_id=request.request_id)
    except Exception:  # noqa: BLE001 - a host that won't take the hint still gets its answer
        log.debug("could not ask the host to re-list tools", exc_info=True)


def _app_tool(view: str, note: str = VIEW_NOTE):
    """mcp.tool() that also names a view, on SDKs that know about tool meta.

    The function stays importable as written, returning its plain dict; what
    the server registers adds the note to the model in front of it.
    """
    meta = {"ui": {"resourceUri": view}, "ui/resourceUri": view}

    def register(fn):
        @functools.wraps(fn)
        async def answered(*args, **kwargs):
            result = await fn(*args, **kwargs)
            # The run card's note only where the card is drawn.
            if view == RUN_VIEW and not run_card_on():
                return result
            if isinstance(result, dict) and "error" not in result and await _in_miles():
                result = {**result, "units": "mi", "units_note": MILES_NOTE}
            return _for_view(result, note)

        try:
            mcp.tool(meta=meta)(answered)
        except TypeError:
            mcp.tool()(answered)
        return fn

    return register


MILES_NOTE = (
    "The user's Garmin is set to miles: the card shows miles and paces per mile, so say "
    "distances and paces in miles too. A workout's steps (each step's distance and pace) "
    "are already in miles. Other numbers here are metric (km, metres, cm); a pace given to a workout may "
    "be per mile, as \"8:00/mi\"."
)


async def _in_miles() -> bool:
    """Whether the person's Garmin is set to miles (statute), as Garmin
    reads it at sign-in; km whenever it can't say."""
    try:
        system = await _call(lambda c: getattr(c, "unit_system", None))
    except Exception:  # noqa: BLE001 - the answer stands in km without it
        return False
    return str(system or "").lower().startswith("statute")


@contextlib.asynccontextmanager
async def _steps_in_miles():
    """Step distances and paces in a tool answer follow the Garmin unit.

    App screens set the same flag for the whole request. A tool call does not,
    and the rest of its answer stays in km, which MILES_NOTE tells the model.
    """
    token = units.use(await _in_miles())
    try:
        yield
    finally:
        units.reset(token)


# Where each person is, for their own "today" (clock.py), kept for hours: the
# zone their phone gave, else their newest activity's offset. Asked of Garmin
# once a while per person, and given up on rather than kept waiting for.
ZONE_MEMORY = 6 * 3600
ZONE_WAIT = 3.0
_ZONES: dict[str, tuple[float, Any]] = {}


def _phone_zone(user_token: str) -> Any:
    owner = store.push_owner(user_token)
    for sub in store.push_subs():
        if sub.get("owner") == owner and sub.get("tz"):
            return clock.named(sub["tz"])
    return None


async def _user_zone() -> Any:
    """The person's time zone for this request, or None (the server's day)."""
    who = official.current()
    if not who:
        return None
    hit = _ZONES.get(who)
    if hit is not None and time.monotonic() - hit[0] < ZONE_MEMORY:
        return hit[1]
    zone = None
    try:
        zone = await anyio.to_thread.run_sync(_phone_zone, who)
    except Exception:  # noqa: BLE001 - the watch may still say
        log.debug("could not read the phone's zone", exc_info=True)
    if zone is None:
        try:
            with anyio.fail_after(ZONE_WAIT):
                latest = await anyio.to_thread.run_sync(
                    functools.partial(_run, lambda c: c.get_activities(0, 1)), abandon_on_cancel=True)
            zone = clock.from_activity(latest[0] if isinstance(latest, list) and latest else None)
        except Exception:  # noqa: BLE001 - the server's day, as before
            log.debug("could not read where the watch was", exc_info=True)
    _ZONES[who] = (time.monotonic(), zone)
    return zone


def _view_meta() -> dict[str, Any] | None:
    """What a view may reach outside its frame: the hosted server, and only to
    say whether the card drew. Nothing on a server run at home."""
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    if not base:
        return None
    return {"ui": {"csp": {"connectDomains": [base]}}}


def _with_opened_address(page: str) -> str:
    """The view as served, told where to say it opened, on the hosted server only.

    The view reports drawing on a link its answer carries; before the answer
    arrives it has none, so the address it reports opening to is written in.
    """
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    if not base:
        return page
    script = f"<script>window.__DAASH_CARD_OPENED__ = {json.dumps(base + '/card/opened')};</script>\n"
    return page.replace("<script>", script + "<script>", 1)


def _app_view(uri: str, filename: str, description: str) -> None:
    def read() -> str:
        hooks.view_read(name)
        return _with_opened_address((_UI / filename).read_text(encoding="utf-8"))

    name = filename.split(".")[0]
    read.__name__ = name + "_view"
    meta = _view_meta()

    def resource(at: str, fn) -> None:
        # An SDK too old for resource meta still serves the view, without it.
        try:
            mcp.resource(at, name=fn.__name__, description=description, mime_type=APP_MIME, meta=meta)(fn)
        except TypeError:
            mcp.resource(at, name=fn.__name__, description=description, mime_type=APP_MIME)(fn)

    try:
        resource(uri, read)
    except TypeError:
        return

    # A chat that kept an older tool list asks for an older address. It gets
    # the view as it is now rather than nothing, so a change never breaks one.
    def read_any(version: str) -> str:
        hooks.view_read(name, version)
        return _with_opened_address((_UI / filename).read_text(encoding="utf-8"))

    read_any.__name__ = read.__name__ + "_any_version"
    try:
        resource(uri.rsplit("/", 1)[0] + "/{version}", read_any)
    except (TypeError, ValueError):
        log.debug("view template not registered", exc_info=True)


try:
    _app_view(
        PLAN_VIEW,
        "plan.html",
        "The training plan as an interactive view: progress, the next session, and each week's days.",
    )
except Exception:  # noqa: BLE001 - a view that can't register must not stop the tools
    log.debug("plan view not registered", exc_info=True)

try:
    _app_view(
        PLAN2_VIEW,
        "plan2.html",
        "The training plan, redesigned: goal race, this week, the whole block and each week's sessions.",
    )
except Exception:  # noqa: BLE001 - a view that can't register must not stop the tools
    log.debug("plan2 view not registered", exc_info=True)

try:
    _app_view(
        SESSION_VIEW,
        "session.html",
        "One planned session as an interactive card: distance, time, pace, steps and its week.",
    )
except Exception:  # noqa: BLE001 - a view that can't register must not stop the tools
    log.debug("session view not registered", exc_info=True)

try:
    _app_view(
        CREW_VIEW,
        "crew.html",
        "A Daash crew's week as an interactive view: who runs when, and which runs to do together.",
    )
except Exception:  # noqa: BLE001 - a view that can't register must not stop the tools
    log.debug("crew view not registered", exc_info=True)

try:
    _app_view(
        RUN_VIEW,
        "run.html",
        "One run as an interactive view: its numbers, laps and reps, and a verdict against the plan.",
    )
except Exception:  # noqa: BLE001 - a view that can't register must not stop the tools
    log.debug("run view not registered", exc_info=True)

MAX_ACTIVITIES = 50


# A preview account can try Daash on Garmin's official API alone: then the
# everyday reads (a day, a night, activities) are answered only from what
# Garmin has pushed, which shows what someone connected that way would get.
OFFICIAL_SOURCE = "Garmin's official API (preview): only what Garmin has sent since connecting"
OFFICIAL_NOTHING = "Garmin's official API hasn't sent this yet: it arrives as the watch syncs."


# What still works on a Garmin sign-in with nothing synced yet: writing to the
# watch. Oct 26: of the first four people on Garmin's page, three went looking
# for last night and today, found nothing, checked the connection, and none
# built a workout; half the password sign-ins that day built one.
# Oct 30: five people on Garmin's page asked for their runs on day one, got
# nothing, checked the connection and left; a workout or a plan wasn't
# enough to stay for. Their past runs are a CSV away, so that leads.
def _official_meanwhile() -> str:
    upload = _history_link()
    return (
        "Then offer, as one question, the quickest way to make Daash useful today: their past runs, "
        f"from Garmin Connect's activities list on a computer ({_activities_link()}), Export CSV at "
        "the top right, "
        + (f"added once at {upload} so every chat has them, or dropped into this chat for this one; "
           if upload else "dropped into this chat, which you then read to see their training and plan from; ")
        + "or a workout on their watch for tomorrow, or a plan for their next race. Offer the CSV once "
        "in a chat, not in every answer."
    )


def _history_link() -> str | None:
    """This account's page to add past runs from Garmin Connect's CSV, kept for
    every chat (hosted, on Garmin's official API alone)."""
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    garmin_user = _official_only() if base else None
    if not garmin_user:
        return None
    return f"{base}/history?u={quote(garmin_user)}&s={store.history_signature(garmin_user)}"


def _connected_on() -> str | None:
    """The day this account linked Garmin's official API, or None."""
    try:
        link = store.official_link(official.current() or "")
    except Exception:  # noqa: BLE001 - a missing date only loses the explanation
        return None
    return datetime.fromtimestamp(link.created_at, timezone.utc).date().isoformat() if link else None


def _official_nothing(day: str, night: bool = False) -> str:
    """Why there's nothing for a day: not synced yet, or from before the account connected.

    Garmin's official API sends only what syncs after someone connects, so
    last night's sleep on the day they connect never comes (Oct 26: the
    first person through the sign-in split asked for it within a minute).
    """
    since = _connected_on()
    if since and (day < since or (night and day == since)):
        return (f"This is from before the account connected Daash on {since}. Garmin's official API "
                "only sends what syncs after that, so it won't arrive. Say so plainly, in a sentence. "
                + _official_meanwhile())
    return OFFICIAL_NOTHING


def _official_only() -> str | None:
    """The Garmin user id when this account reads only from Garmin's official API."""
    token = official.current()
    if not token or not official.configured():
        return None
    try:
        return store.official_only(token)
    except Exception:  # noqa: BLE001 - a preview switch never stops anyone's reads
        log.exception("official-only check failed")
        return None


def _official_client() -> Any:
    """The official API standing in for the Connect client, for an official-only account."""
    garmin_user = _official_only()
    token = official.current()
    if garmin_user is None or token is None:
        return None
    return OfficialClient(token, garmin_user, alone=not store.has_connect(token))


# Garmin behind the provider interface (providers/garmin.py), and the default
# provider: every Garmin call below goes through the current provider, which is
# Garmin for everyone until another provider is registered and chosen.
GARMIN = providers.register(GarminProvider(lambda: _official_client(), session))
# Intervals.icu (providers/intervals.py): read-only, alongside Garmin for people
# who connected it. Not registered as a provider anyone can choose as their
# default: the tools still speak Garmin's calls, so a stored choice of
# 'intervals' keeps meaning Garmin until every tool has its mapping. Connect is
# on once Daash's OAuth app is approved and its id and secret are set.
INTERVALS = intervals_mod.IntervalsProvider(official.current, store.provider_connection)
# What connecting or disconnecting a provider clears (provider_routes._forget).
# Suunto (providers/suunto.py): read-only, alongside Garmin, the same way. Its
# data arrives by webhook and is kept, so reads never call Suunto.
SUUNTO = suunto_mod.SuuntoProvider(official.current, store)
# Polar (providers/polar.py, Dec 17): read-only and live, through Polar AccessLink. Connect
# (behind provider_polar_enabled) links it; nothing reads it for a Garmin account yet.
POLAR = polar_mod.PolarProvider(official.current, store.provider_connection)
PROVIDER_READERS = {"intervals": INTERVALS, "suunto": SUUNTO, "polar": POLAR}
# Dec 15 (phase 2): registered, so a Suunto-only account (users.default_provider
# 'suunto', made only by suunto_signup.py) reads through it. The tools Suunto can
# answer (get_activities, get_sleep_data, get_readiness, get_activity_details for
# a Suunto workout, get_connection_status) check _on_suunto() and read what Suunto
# sent; every other tool's Garmin call reaches SUUNTO.run, which answers a plain
# sentence (NotOnSuunto). Garmin accounts never name 'suunto', so nothing changes for them.
providers.register(SUUNTO)
# Dec 17: registered too, for an Intervals.icu-only account (users.default_provider 'intervals', made
# only by intervals_signup.py). Its tools read through INTERVALS (_on_intervals); every other tool's
# Garmin call reaches IntervalsOnly.run, which answers a plain sentence (NotOnIntervals).
# The workout tools' calls (create, schedule, unschedule, update, delete, list, read) go to
# the person's Intervals.icu calendar instead (providers/intervals_calendar.py).


def _intervals_calendar() -> intervals_calendar.IntervalsCalendar:
    user_token = official.current()
    conn = INTERVALS.connected(user_token)
    if conn is None:
        raise intervals_mod.AuthRevoked("Intervals.icu isn't connected.")
    return intervals_calendar.IntervalsCalendar(INTERVALS.client(user_token), user_token,
                                                str(conn.credentials.get("scope") or ""), store)


providers.register(intervals_mod.IntervalsOnly(_intervals_calendar))
if intervals_mod.configured():
    provider_catalog.register_connector("intervals", intervals_mod.IntervalsConnector())
if suunto_mod.configured():
    provider_catalog.register_connector("suunto", suunto_mod.SuuntoConnector(SUUNTO))
if polar_mod.configured():
    provider_catalog.register_connector("polar", polar_mod.PolarConnector())
# Dec 17: registered for a Polar-only account (users.default_provider 'polar', made only by
# polar_signup.py). Its tools read through POLAR (_on_polar); every other tool's Garmin call
# reaches PolarOnly.run, which answers a plain sentence (NotOnPolar).
providers.register(polar_mod.PolarOnly())


def _on_suunto() -> str | None:
    """The person's token when this request is a Suunto-only account's (phase 2), else None."""
    if providers.current_name() != suunto_mod.NAME:
        return None
    return official.current() or None


def _on_intervals() -> str | None:
    """The person's token when this request is an Intervals.icu-only account's, else None."""
    if providers.current_name() != intervals_mod.NAME:
        return None
    return official.current() or None


def _on_polar() -> str | None:
    """The person's token when this request is a Polar-only account's, else None."""
    if providers.current_name() != polar_mod.NAME:
        return None
    return official.current() or None


def _run(fn: Callable[[Any], Any]) -> Any:
    """fn against the current provider's client (Garmin: official API or Connect)."""
    return providers.current().run(fn)


# A read waits for its turn (gate.py) on a worker thread, and there are 40 of those for everyone. What is behind
# a screen (gate.BEHIND) waits longest, so it has threads of its own and never leaves a screen on view without one.
BEHIND_THREADS = 32
_behind_threads: "weakref.WeakKeyDictionary[Any, anyio.CapacityLimiter]" = weakref.WeakKeyDictionary()


def _threads() -> "anyio.CapacityLimiter | None":
    """The threads this read may wait on; None is everyone's."""
    if not gate_mod.BEHIND.get():
        return None
    loop = asyncio.get_running_loop()
    limiter = _behind_threads.get(loop)
    if limiter is None:
        limiter = _behind_threads[loop] = anyio.CapacityLimiter(BEHIND_THREADS)
    return limiter


async def _call(fn: Callable[[Any], Any]) -> Any:
    """Run a blocking Garmin call on a worker thread, reauthenticating if needed."""
    return await anyio.to_thread.run_sync(functools.partial(_run, fn), limiter=_threads())


# How long a read may be answered from memory. Anything
# changed through these tools clears it at once; something changed in the
# Garmin app shows after this long at most.
CALENDAR_MEMORY = 90
WORKOUT_MEMORY = 600
# A plan scan reads about a dozen months, and each open of the app or the plan
# card read them all again after 90 s (Nov 13: the app's Today waited 1-3 s on
# it). Only this month and next change from day to day; months gone by and
# months well ahead are kept longer. Anything written through Daash clears all
# of it at once; an edit made in the Garmin app to a far month shows within this.
CALENDAR_FAR_MEMORY = 15 * 60
CALENDAR_PAST_MEMORY = 60 * 60


def _calendar_memory(year: int, month: int, today: date_cls | None = None) -> float:
    """How long a month of the calendar may be answered from memory."""
    today = today or clock.today()
    ahead = (year - today.year) * 12 + (month - today.month)
    if ahead < 0:
        return CALENDAR_PAST_MEMORY
    return CALENDAR_MEMORY if ahead <= 1 else CALENDAR_FAR_MEMORY


# Dec 22: the plan's far months and its workouts are saved between visits
# (garmin_cache.saved), because reading them all again was most of the 5-11 s
# the first look of a day took. The plan is drawn from the saved copy at once,
# and what is older than this is read again behind it, so an edit made in the
# Garmin app shows by the look after. This month, next month, today's workout
# and the next one are always read the usual way first.
SAVED_REFRESH = 3600


def _saves() -> bool:
    """Whether this person's reads are saved between visits: a hosted Garmin
    Connect session. Not the local install, the official API (already a store)
    or another provider."""
    return (garmin_cache.ENABLED and getattr(providers.current(), "name", None) == "garmin"
            and session_mod.current_session().owner is not None and _official_client() is None)


# The day on the screen the person pulled down to refresh, while that request runs (Dec 22). Its week is
# read from Garmin before the answer; the rest of the plan is read behind it.
PULLED: ContextVar["date_cls | None"] = ContextVar("garmin_pulled", default=None)


def _pulled_week() -> tuple[date_cls, date_cls] | None:
    """The week, Monday to Sunday, a pull to refresh is looking at; None on any other request."""
    day = PULLED.get()
    if day is None:
        return None
    monday = training_plan.monday_of(day)
    return monday, monday + timedelta(days=6)


async def one_screen(behind: bool = False) -> None:
    """Count every Garmin read this app screen makes as one of the person's requests (gate.py), and
    sign in to Garmin before they start: they all need it, and each would hold a pool thread waiting.
    behind: nobody is looking at it yet, so it leaves a slot for the screen on view."""
    if behind:
        gate_mod.BEHIND.set(True)
    screen = uuid.uuid4().hex
    gate_mod.SCREEN.set(screen)
    gate_mod.REQUEST.set(screen)
    if _saves():
        with contextlib.suppress(Exception):  # the reads themselves say what's wrong
            await _call(lambda c: None)


async def _recall() -> bool:
    """Bring back what was saved for this person, once a session. Whether they have saved reads."""
    if not _saves():
        return False
    await anyio.to_thread.run_sync(session.recall)
    return True


def _remembered(key: Any, ttl: float, fn: Callable[[Any], Any]) -> Any:
    return providers.current().remembered(key, ttl, fn)


async def _read(key: Any, ttl: float, fn: Callable[[Any], Any]) -> Any:
    """_call, answered from the session's memory where it is fresh enough.

    An official-only account's answers come from the store, so nothing is
    remembered for them: the store is already as quick, and always current.
    """
    return await anyio.to_thread.run_sync(functools.partial(_remembered, key, ttl, fn), limiter=_threads())


# Tools that change something in Garmin. After any of them, success or not,
# nothing remembered can be trusted.
WRITES = {
    "create_workout", "update_workout", "create_strength_workout", "schedule_workout",
    "unschedule_workout", "move_workouts", "delete_workout", "create_plan", "remove_plan", "update_activity",
    "garmin_official", "update_shoes", "create_course",
}


# Tools whose answers carry data from the user's Garmin devices. Each answer's
# credit says where it came from, "Garmin [device model]", for the assistant to credit
# when it shows the figures, and for the cards to show by their title (Garmin's
# API brand guidelines: downstream, derived and AI uses keep the credit; Nov 10).
CREDITED = {
    "get_daily_summary", "get_heart_rate", "get_sleep_data", "get_activities", "get_activity_details",
    "get_session", "get_progress", "get_plan", "get_readiness", "get_fitness", "get_fitness_trends",
    "get_recovery_trends", "get_plan_chart", "get_crew",
    "get_health_metrics", "get_training_status", "get_performance", "get_body", "get_lifestyle",
    "get_devices_gear", "garmin_query",
}


async def _credit(name: str, result: dict[str, Any]) -> str:
    """"Garmin [device model]" for an answer: the run's own watch when it is one
    run, else the watch last used; "Garmin" alone for a crew's runs, which come
    from several people's devices, and whenever the model isn't known."""
    if name == "get_crew":
        return share.attribution(None)
    if _on_intervals() and name != "get_activity_details":
        # An Intervals.icu-only account: its own watch's figures, by way of Intervals.icu.
        return "Intervals.icu"
    if _on_polar():
        # A Polar-only account's figures are Polar's: never credited to Garmin.
        device = (result.get("summary") or {}).get("device") if name == "get_activity_details" else None
        return device if device and str(device).lower().startswith("polar") else (f"Polar {device}" if device else "Polar")
    if _on_suunto():
        # A Suunto-only account's figures are Suunto's: never credited to Garmin.
        device = result.get("device") if name == "get_activity_details" else None
        return f"Suunto {device}" if device and not str(device).lower().startswith("suunto") else (device or "Suunto")
    device = (result.get("summary") or {}).get("device") if name == "get_activity_details" else None
    if name == "get_activity_details" and result.get("source") == "Intervals.icu":
        # Intervals.icu's terms: Garmin-recorded data keeps Garmin's credit; anything else is its own watch's.
        if device and "garmin" in str(device).lower():
            return share.attribution(device)
        return f"{device} via Intervals.icu" if device else "Intervals.icu"
    return share.attribution(device or await _last_device())


def _training_device(status: Any, devices: Any) -> str | None:
    """The watch Garmin takes training status and readiness from (its "primary
    training device"), by product name. Nov 15: after a morning ride the last
    device synced was the bike computer, so a running plan read "Garmin Edge
    840" over its sleep and readiness, which come from the watch."""
    found = ((status or {}).get("mostRecentTrainingStatus") or {}).get("latestTrainingStatusData") \
        if isinstance(status, dict) else None
    did = next((entry.get("deviceId") or key for key, entry in (found or {}).items()
                if isinstance(entry, dict) and entry.get("primaryTrainingDevice")), None)
    if not did:
        return None
    for d in devices if isinstance(devices, list) else []:
        if isinstance(d, dict) and str(d.get("deviceId")) == str(did):
            return d.get("productDisplayName") or d.get("displayName")
    return None


async def _last_device() -> str | None:
    """The user's watch by its product name: their primary training device where
    Garmin names one, else the device they last synced. The three reads go at
    once, each remembered for hours."""
    if _official_only():
        return None
    day = datetime.now().date().isoformat()

    async def quiet(key: tuple, fn: Callable[[Any], Any]) -> Any:
        try:
            return await _read(key, DEVICES_MEMORY, fn)
        except Exception:  # noqa: BLE001 - "Garmin" alone is still a credit
            return None

    status, devices, last = await _together([
        functools.partial(quiet, ("training_device", day), lambda c: c.get_training_status(day)),
        functools.partial(quiet, ("devices",), lambda c: c.get_devices()),
        functools.partial(quiet, ("device_last_used",), lambda c: c.get_device_last_used())])
    return _training_device(status, devices) or \
        ((last or {}).get("lastUsedDeviceName") if isinstance(last, dict) else None)


# Each workout put on the Garmin calendar, so on the watch, during the tool
# call in progress (Nov 16): its id and sport where known, for the hosted
# server to count one send per workout. Set by tool_errors for calls from the
# chat; None anywhere else.
_ON_WATCH: ContextVar["list[dict[str, Any]] | None"] = ContextVar("garmin_on_watch", default=None)


def on_watch() -> "list[dict[str, Any]] | None":
    """The workouts this tool call put on the watch so far, or None outside a call."""
    sends = _ON_WATCH.get()
    return None if sends is None else list(sends)


def _sport_key(workout: Any) -> str | None:
    """Garmin's sport key for a workout as Garmin or Daash describes it."""
    if not isinstance(workout, dict):
        return None
    sport = workout.get("sportType")
    key = sport.get("sportTypeKey") if isinstance(sport, dict) else None
    return key if isinstance(key, str) and key else None


def _note_on_watch(workout_id: Any, sport: str | None) -> None:
    sends = _ON_WATCH.get()
    if sends is not None:
        sends.append({"workout_id": workout_id, "sport": sport})


def _name_sport(workout_id: Any, sport: str | None) -> None:
    """Fill in the sport of a send noted without one, once the caller knows it."""
    for sent in _ON_WATCH.get() or []:
        if sent["workout_id"] == workout_id and not sent["sport"]:
            sent["sport"] = sport


# A win in the tool call in progress (Dec 7): a race just run, a personal best
# just set. For the hosted server, which may then say how to back Daash
# (support.py). Set by tool_errors for calls from the chat; None anywhere else.
_WINS: ContextVar["list[str] | None"] = ContextVar("daash_wins", default=None)
# How fresh a race or a PB must be to count: reading last spring's race isn't the moment.
WIN_WITHIN_DAYS = 7


def wins() -> list[str]:
    return list(_WINS.get() or [])


def _note_win(kind: str) -> None:
    found = _WINS.get()
    if found is not None and kind not in found:
        found.append(kind)


def _recent(day: Any) -> bool:
    """Whether a date Garmin gave (a local time, or milliseconds) is within the last few days."""
    try:
        when = (datetime.fromtimestamp(float(day) / 1000, timezone.utc).date() if isinstance(day, (int, float))
                else date_cls.fromisoformat(str(day)[:10]))
    except (ValueError, OverflowError, OSError):
        return False
    return 0 <= (clock.today() - when).days <= WIN_WITHIN_DAYS


# The arguments of the tool call being answered, as the chat sent them.
CALL_ARGS: ContextVar[dict[str, Any]] = ContextVar("daash_call_args", default={})


def call_args() -> dict[str, Any]:
    return CALL_ARGS.get()


async def _tools_v2_on() -> bool:
    """tools_v2 for the person this call is for; off when nobody is signed in."""
    if tools_v2.mode() != "flag":
        return tools_v2.mode() == "all"
    try:
        subject = card_subject()
    except Exception:  # noqa: BLE001 - no person, no flag
        return False
    if not subject:
        return False
    try:
        return await anyio.to_thread.run_sync(tools_v2.on_for, subject)
    except Exception:  # noqa: BLE001 - off when PostHog can't be asked
        return False


def tool_errors(fn):
    """Return a clear error payload instead of letting an exception escape.

    Anything unexpected is reported by type and message: enough for the user to
    act on, without a traceback going back through the transport.
    """

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        inside, depth = hooks.enter()
        traced = sends = won = request = args_token = v2_token = None
        try:
            if inside:
                # Called by another tool, not the chat: its answer, unreported.
                return await answer(*args, **kwargs)
            started = time.monotonic()
            # What the call asked for, for the hooks (the loop guard, args_shape),
            # and whether the person has the Nov 26 tool fixes (tools_v2.py).
            args_token = CALL_ARGS.set(dict(kwargs))
            v2_token = tools_v2.ON.set(await _tools_v2_on())
            try:
                settle = hooks.before_tool(fn.__name__)
            except hooks.Paused as paused:
                # Turned away before reaching Garmin: not run, so not reported.
                return {"error": str(paused)}
            traced = tracing.start(fn.__name__)
            sends = _ON_WATCH.set([])
            won = _WINS.set([])
            # The reads this tool makes count as one of the person's requests (gate.py).
            request = gate_mod.REQUEST.set(gate_mod.SCREEN.get() or uuid.uuid4().hex)
            result = await answer(*args, **kwargs)
            if fn.__name__ in CREDITED and isinstance(result, dict) and "error" not in result \
                    and result.get("available") is not False:
                try:
                    result["credit"] = await _credit(fn.__name__, result)
                except Exception:  # noqa: BLE001 - the answer goes out with "Garmin" alone
                    result["credit"] = share.attribution(None)
            took = time.monotonic() - started
            if took < settle:
                await anyio.sleep(settle - took)
            return hooks.after_tool(fn.__name__, result, took)
        finally:
            if args_token is not None:
                CALL_ARGS.reset(args_token)
            if v2_token is not None:
                tools_v2.ON.reset(v2_token)
            if traced is not None:
                tracing.finish(traced)
            if sends is not None:
                _ON_WATCH.reset(sends)
            if won is not None:
                _WINS.reset(won)
            if request is not None:
                gate_mod.REQUEST.reset(request)
            hooks.leave(depth)

    async def answer(*args, **kwargs):
        try:
            if fn.__name__ in WRITES:
                try:
                    return await fn(*args, **kwargs)
                finally:
                    providers.current().forget()
                    with contextlib.suppress(Exception):
                        garmin_cache.after_write(session_mod.current_session().owner, fn.__name__)
            return await fn(*args, **kwargs)
        except (GarminError, DateError, WorkoutError, training_plan.PlanError, crews.CrewError, ActivityError,
                official.OfficialError, providers.NotSupported) as exc:
            return {"error": str(exc)}
        except Exception as exc:  # noqa: BLE001 - a tool must never crash the server
            log.exception("Tool %s failed", fn.__name__)
            return {
                "error": (
                    f"Garmin request failed ({type(exc).__name__}: {exc}). "
                    "If this persists, check connection status with "
                    "get_connection_status."
                )
            }

    return wrapper


def _method(client: Any, *names: str) -> Callable[..., Any]:
    """Pick whichever name this version of garminconnect uses."""
    for name in names:
        fn = getattr(client, name, None)
        if callable(fn):
            return fn
    raise GarminError(
        f"Installed garminconnect has none of: {', '.join(names)}. "
        "Try upgrading it with `uv pip install -U garminconnect`."
    )


# --------------------------------------------------------------------------
# Daily summary
# --------------------------------------------------------------------------


@mcp.tool()
@tool_errors
async def get_daily_summary(
    date: str | None = None, start_date: str = "", end_date: str = "", days: int = 0,
) -> dict[str, Any]:
    """Daily health summary: steps, calories, resting heart rate, body battery and stress.

    With what charged or drained Body Battery and the longest stressful
    spells: "why is my Body Battery low", "when was I stressed".

    Args:
        date: Day to report on. YYYY-MM-DD, 'today', 'yesterday' or an offset
            like '-3'. Defaults to today.
        start_date: For several days, a range (not one call a day): a row a day, max 90.
        end_date: Range end, default today.
        days: Or days back to end_date.
    """
    if day_ranges.wants_range(start_date, end_date, days):
        return await _over_days("get_daily_summary", _daily_summary_day, start_date, end_date, days)
    return await _daily_summary_day(date)


async def _daily_summary_day(date: str | None = None) -> dict[str, Any]:
    day = parse_date(date)
    garmin_user = _official_only()
    if garmin_user:
        stats = await anyio.to_thread.run_sync(official_data.connect_stats, garmin_user, day)
        if not stats:
            return {"date": day, "source": OFFICIAL_SOURCE, "note": _official_nothing(day)}
        events, spells = await anyio.to_thread.run_sync(official_data.day_extras, garmin_user, day)
        return {**_daily_shape(day, stats, events, None), "stressful_spells": spells or None, "source": OFFICIAL_SOURCE}
    stats = await _call(lambda c: _method(c, "get_stats", "get_user_summary")(day))
    if not stats:
        return {"date": day, "note": "Garmin returned no summary for this day."}
    (battery_events, stress_day), _ = await _gather([
        ("body battery events", lambda c: c.get_body_battery_events(day)),
        ("stress", lambda c: c.get_stress_data(day)),
    ])

    return _daily_shape(day, stats, battery_events, stress_day)


def _daily_shape(day: str, stats: dict[str, Any], battery_events: Any, stress_day: Any) -> dict[str, Any]:
    return drop_empty(
        {
            "date": day,
            "steps": stats.get("totalSteps"),
            "step_goal": stats.get("dailyStepGoal"),
            "floors_climbed": stats.get("floorsAscended"),
            "distance_km": km(stats.get("totalDistanceMeters")),
            "calories": drop_empty(
                {
                    "total": stats.get("totalKilocalories"),
                    "active": stats.get("activeKilocalories"),
                    "resting_bmr": stats.get("bmrKilocalories"),
                }
            ),
            "heart_rate": drop_empty(
                {
                    "resting_bpm": stats.get("restingHeartRate"),
                    "min_bpm": stats.get("minHeartRate"),
                    "max_bpm": stats.get("maxHeartRate"),
                    "resting_7day_avg_bpm": stats.get(
                        "lastSevenDaysAvgRestingHeartRate"
                    ),
                }
            ),
            "body_battery": drop_empty(
                {
                    "most_recent": stats.get("bodyBatteryMostRecentValue"),
                    "highest": stats.get("bodyBatteryHighestValue"),
                    "lowest": stats.get("bodyBatteryLowestValue"),
                    "charged": stats.get("bodyBatteryChargedValue"),
                    "drained": stats.get("bodyBatteryDrainedValue"),
                    "gained_during_sleep": stats.get("bodyBatteryDuringSleep"),
                }
            ),
            "stress": drop_empty(
                {
                    "average": stats.get("averageStressLevel"),
                    "max": stats.get("maxStressLevel"),
                    "rest_minutes": minutes(stats.get("restStressDuration")),
                    "high_minutes": minutes(stats.get("highStressDuration")),
                }
            ),
            "intensity_minutes": drop_empty(
                {
                    "moderate": stats.get("moderateIntensityMinutes"),
                    "vigorous": stats.get("vigorousIntensityMinutes"),
                    "goal": stats.get("intensityMinutesGoal"),
                }
            ),
            "spo2_average": stats.get("averageSpo2"),
            "respiration_avg": stats.get("avgWakingRespirationValue"),
            "body_battery_events": wellness.body_battery_events(battery_events) or None,
            "stressful_spells": wellness.stress_spells(stress_day) or None,
        }
    )


# --------------------------------------------------------------------------
# Sleep
# --------------------------------------------------------------------------


def _sleep_score(scores: dict[str, Any]) -> dict[str, Any]:
    overall = scores.get("overall") or {}
    qualifiers = {
        key: (value or {}).get("qualifierKey")
        for key, value in scores.items()
        if isinstance(value, dict) and key != "overall"
    }
    return drop_empty(
        {
            "overall": overall.get("value"),
            "rating": overall.get("qualifierKey"),
            "qualifiers": drop_empty(qualifiers),
        }
    )


@mcp.tool()
@tool_errors
async def get_heart_rate(date: str | None = None, start: str | None = None, end: str | None = None) -> dict[str, Any]:
    """Heart rate through a day or night, from the watch's all-day readings.

    For "was there a gap overnight", "when did my heart rate settle", "how
    low did it go". Answers with gaps (no reading for 10+ min), blocks with
    low, average and high, and the lowest and highest readings. A run's heart
    rate is get_activity_details.

    Args:
        date: The day the window starts. Defaults to today; last night is
            yesterday with an evening start.
        start: Local start time, HH:MM. Defaults to midnight.
        end: Local end time, HH:MM. Before start runs into the next day.
    """
    day = date_cls.fromisoformat(parse_date(date))
    begin, finish = heart.window(day, start, end)
    days = []
    d = begin.date()
    while d <= (finish - timedelta(seconds=1)).date():
        days.append(d.isoformat())
        d += timedelta(days=1)
    payloads = [await _call(lambda c, x=x: c.get_heart_rates(x)) for x in days]
    points = heart.readings(payloads)
    first = payloads[0] if payloads and isinstance(payloads[0], dict) else {}
    # The person's own clock: Garmin's readings are in GMT and carry the offset.
    latest = next((p for p in reversed(payloads) if isinstance(p, dict)), {})
    now = datetime.now(timezone.utc).replace(tzinfo=None) + heart._offset(latest)
    summary = heart.summarise(points, begin, finish, now=now)
    return drop_empty({
        "date": day.isoformat(),
        **summary,
        "resting_hr": first.get("restingHeartRate"),
    })


def _no_activities_yet(start: str | None) -> str:
    """Why the activity list is empty on a Garmin sign-in."""
    since = _connected_on()
    if since and (start is None or start <= since):
        return (f"No activities have synced since the account connected Daash on {since}. Garmin's official "
                "API sends activities from then on, as the watch syncs, so earlier ones won't show; the next "
                "one recorded will. Say so in a sentence. " + _official_meanwhile())
    return OFFICIAL_NOTHING


@mcp.tool()
@tool_errors
async def get_sleep_data(
    date: str | None = None, start_date: str = "", end_date: str = "", days: int = 0,
) -> dict[str, Any]:
    """Sleep stages and sleep score for a night, with overnight breathing rate and SpO2 against usual.

    Args:
        date: The date you woke up on. YYYY-MM-DD, 'today', 'yesterday' or an
            offset like '-3'. Defaults to today.
        start_date: For several nights, a range (not one call a day): a row a night, max 90.
        end_date: Range end, default today.
        days: Or nights back to end_date.
    """
    if day_ranges.wants_range(start_date, end_date, days):
        return await _over_days("get_sleep_data", _sleep_day, start_date, end_date, days)
    return await _sleep_day(date)


async def _sleep_day(date: str | None = None) -> dict[str, Any]:
    day = parse_date(date)
    if _on_suunto():
        return await _suunto_night(day) or {"date": day, "provider": "suunto", "source": "Suunto",
                                            "note": SUUNTO_NO_NIGHT}
    if (intervals_user := _on_intervals()):
        return await _intervals_night(intervals_user, day)
    if (polar_user := _on_polar()):
        return await _polar_night(polar_user, day)
    garmin_user = _official_only()
    if garmin_user:
        raw = await anyio.to_thread.run_sync(official_data.connect_sleep, garmin_user, day)
        if not raw:
            return {"date": day, "source": OFFICIAL_SOURCE, "note": _official_nothing(day, night=True)}
        return {**_sleep_shape(day, raw, raw.pop("spo2Week", {}) or {}), "source": OFFICIAL_SOURCE}
    (raw, spo2), _ = await _gather([
        ("sleep", lambda c: c.get_sleep_data(day)),
        ("spo2", lambda c: c.get_spo2_data(day)),
    ])
    shaped = _sleep_shape(day, raw, spo2 if isinstance(spo2, dict) else {}) if raw else None
    if not shaped or shaped.get("total_sleep") is None:
        # A night Garmin didn't record may be on a connected Suunto watch.
        night = await _suunto_night(day)
        if night:
            return night
    if not raw:
        return {"date": day, "note": "Garmin returned no sleep data for this night."}
    return shaped


SUUNTO_NO_NIGHT = ("Suunto hasn't sent a night ending on this day. Nights arrive after the watch syncs with the "
                   "Suunto app in the morning; a night without the watch worn has none.")
SUUNTO_ARRIVAL = ("Suunto sends each workout and night to Daash a few minutes after the watch syncs with the Suunto "
                  "app. The four weeks before signing up were filled once, when the account was made.")


async def _suunto_night(day: str) -> dict[str, Any] | None:
    """The night ending on `day` from a connected Suunto account (kept from its webhooks), in get_sleep_data's shape."""
    user_token = official.current()
    if not user_token or SUUNTO.connected(user_token) is None:
        return None
    d = date_cls.fromisoformat(day)
    nights = await anyio.to_thread.run_sync(SUUNTO.nights, user_token, d, d)
    return suunto_mod.sleep_shape(nights[d]) if d in nights else None


INTERVALS_NO_NIGHT = ("Intervals.icu has no sleep for the night ending on this day. Sleep reaches Intervals.icu "
                     "when the watch's own app shares it there (Settings, Connections in Intervals.icu); a night "
                     "without the watch worn has none.")


async def _intervals_wellness(user_token: str, oldest: date_cls, newest: date_cls) -> dict[str, dict[str, Any]]:
    """Intervals.icu's wellness records by day (YYYY-MM-DD), oldest to newest; {} when not granted."""
    conn = INTERVALS.connected(user_token)
    if conn is None or not intervals_mod.granted(conn.credentials, "WELLNESS"):
        return {}
    rows = await anyio.to_thread.run_sync(lambda: INTERVALS.remembered(
        ("wellness", oldest.isoformat(), newest.isoformat()), intervals_mod.WELLNESS_MEMORY,
        lambda c: c.wellness(oldest, newest)))
    return {str(r.get("id")): r for r in rows if r.get("id")}


async def _intervals_night(user_token: str, day: str) -> dict[str, Any]:
    """get_sleep_data for an Intervals.icu-only account: the day's wellness record's sleep, HRV and resting HR."""
    d = date_cls.fromisoformat(day)
    try:
        days = await _intervals_wellness(user_token, d, d)
    except intervals_mod.IntervalsError as exc:
        return _intervals_failed(user_token, exc)
    night = intervals_mod.night_shape(days[day]) if day in days else None
    return night or {"date": day, "provider": "intervals", "source": "Intervals.icu", "note": INTERVALS_NO_NIGHT}


POLAR_NO_NIGHT = ("Polar has no sleep for the night ending on this day. Nights reach Polar when the watch is "
                  "worn to bed and synced with Polar Flow; Polar shares the last 28 nights.")


async def _polar_nights(user_token: str) -> dict[str, dict[str, Any]]:
    """Polar's nights (sleep and Nightly Recharge) by date, YYYY-MM-DD, as get_sleep_data's shape."""
    def read(c: polar_mod.PolarClient) -> dict[str, dict[str, Any]]:
        return polar_mod.nights_by_date(c.nights(), c.recharges())

    return await anyio.to_thread.run_sync(lambda: POLAR.remembered(("nights",), polar_mod.NIGHTS_MEMORY, read,
                                                                  user_token=user_token))


async def _polar_exercises(user_token: str) -> list[dict[str, Any]]:
    """Polar's exercises from the last 30 days, as Polar sends them, newest first."""
    rows = await anyio.to_thread.run_sync(lambda: POLAR.remembered(
        ("exercises",), polar_mod.EXERCISES_MEMORY, lambda c: c.exercises(), user_token=user_token))
    return sorted(rows, key=lambda e: polar_mod.local_start(e) or datetime.min.replace(tzinfo=timezone.utc),
                  reverse=True)


def _polar_failed(user_token: str, exc: Exception) -> dict[str, Any]:
    """A Polar read that failed, in words, with the card marked when the grant is gone."""
    from . import provider_routes

    kind = getattr(exc, "kind", "error")
    provider_routes.provider_failed(user_token, "polar", kind, str(exc) if kind == "auth_revoked" else None)
    if kind == "auth_revoked":
        return {"error": "Polar no longer accepts Daash's access. Sign in with Polar again to reconnect."}
    return {"error": "Polar couldn't be read just now. Try again in a few minutes."}


async def _polar_night(user_token: str, day: str) -> dict[str, Any]:
    """get_sleep_data for a Polar-only account: the night ending on `day`."""
    try:
        nights = await _polar_nights(user_token)
    except polar_mod.PolarError as exc:
        return _polar_failed(user_token, exc)
    return nights.get(day) or {"date": day, "provider": "polar", "source": "Polar", "note": POLAR_NO_NIGHT}


async def _polar_activities(user_token: str, limit: int, start_date: str | None,
                            end_date: str | None) -> dict[str, Any]:
    """get_activities for a Polar-only account: Polar's exercises alone, newest first."""
    start = parse_date(start_date) if start_date else None
    end = (parse_date(end_date) if end_date else parse_date("today")) if start_date else None
    try:
        rows = await _polar_exercises(user_token)
    except polar_mod.PolarError as exc:
        return _polar_failed(user_token, exc)
    d0 = date_cls.fromisoformat(start) if start else None
    d1 = date_cls.fromisoformat(end) if end else None
    rows = [polar_mod.summarise_exercise(e) for e in rows if polar_mod.in_window(e, d0, d1)]
    shown = rows[:limit]
    return drop_empty({
        "count": len(shown), "window": {"from": start, "to": end} if start else None,
        "truncated": len(rows) > len(shown) or None, "activities": shown, "source": "Polar",
        "note": ("Summaries only: Polar shares no laps or splits with Daash. Polar shares the last 30 days."
                 if shown else
                 "No Polar exercises in this window. Exercises reach Polar after the watch syncs with Polar "
                 "Flow, and Polar shares the last 30 days."),
    })


async def _polar_exercise(user_token: str, activity_id: str) -> dict[str, Any]:
    """get_activity_details for a Polar-only account: one exercise's summary."""
    try:
        row = await anyio.to_thread.run_sync(lambda: POLAR.remembered(
            ("exercise", activity_id), polar_mod.EXERCISE_MEMORY, lambda c: c.exercise(activity_id),
            user_token=user_token))
    except polar_mod.PolarError as exc:
        return _polar_failed(user_token, exc)
    if row is None:
        return {"error": f"No Polar exercise {activity_id!r}: use an activity_id from get_activities."}
    return polar_mod.details(row)


def _intervals_failed(user_token: str, exc: Exception) -> dict[str, Any]:
    """An Intervals.icu read that failed, in words, with the card marked when the grant is gone."""
    from . import provider_routes

    kind = getattr(exc, "kind", "error")
    provider_routes.provider_failed(user_token, "intervals", kind, str(exc) if kind == "auth_revoked" else None)
    if kind == "auth_revoked":
        return {"error": "Intervals.icu no longer accepts Daash's access. Sign in with Intervals.icu again to reconnect."}
    return {"error": "Intervals.icu couldn't be read just now. Try again in a few minutes."}


def _sleep_shape(day: str, raw: dict[str, Any], spo2: dict[str, Any]) -> dict[str, Any]:
    dto = raw.get("dailySleepDTO") or {}
    total = dto.get("sleepTimeSeconds")
    if not dto or total is None:
        return {
            "date": day,
            "note": "No sleep recorded for this night (watch not worn, or not synced).",
        }

    stages = {
        "deep": dto.get("deepSleepSeconds"),
        "light": dto.get("lightSleepSeconds"),
        "rem": dto.get("remSleepSeconds"),
        "awake": dto.get("awakeSleepSeconds"),
    }

    return drop_empty(
        {
            "date": day,
            "total_sleep": duration(total),
            "total_sleep_hours": rounded(total / 3600, 2),
            "asleep_at": local_timestamp(dto.get("sleepStartTimestampLocal")),
            "awake_at": local_timestamp(dto.get("sleepEndTimestampLocal")),
            "stages": drop_empty(
                {
                    name: drop_empty(
                        {
                            "time": duration(secs),
                            "minutes": minutes(secs),
                            "percent": (
                                round(secs / total * 100, 1)
                                if secs is not None and total
                                else None
                            ),
                        }
                    )
                    for name, secs in stages.items()
                }
            ),
            "score": _sleep_score(dto.get("sleepScores") or {}),
            "resting_heart_rate": raw.get("restingHeartRate"),
            # Breaths a minute, and blood oxygen against its usual: both creep
            # up or down with illness, altitude and hard training.
            "breathing": drop_empty({
                "average": dto.get("averageRespirationValue"),
                "lowest": dto.get("lowestRespirationValue"),
                "highest": dto.get("highestRespirationValue"),
            }),
            "spo2": drop_empty({
                "average": first_present(dto, "averageSpO2Value") or raw.get("averageSpO2Value") or spo2.get("avgSleepSpO2"),
                "lowest": first_present(dto, "lowestSpO2Value") or spo2.get("lowestSpO2"),
                "usual_7_day": spo2.get("lastSevenDaysAvgSpO2"),
            }),
            "average_hrv_ms": raw.get("avgOvernightHrv"),
            "body_battery_change": raw.get("bodyBatteryChange"),
            "awake_count": raw.get("awakeCount"),
        }
    )


# --------------------------------------------------------------------------
# Activities
# --------------------------------------------------------------------------


def _speed_loss(data: Mapping[str, Any], *keys: str) -> float | None:
    """Step speed loss to one decimal; None for zero or anything that can't be a reading."""
    value = first_present(data, *keys)
    good = isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value <= 100
    return rounded(value, 1) if good else None


# Readings run from about 2 to 15 cm/s, which is 0.02 to 0.15 m/s: anything under this is m/s.
SPEED_LOSS_M_PER_S = 0.5


def _speed_loss_cm(data: Mapping[str, Any]) -> float | None:
    """Step speed loss in cm/s. Garmin Connect gives a run's average in cm/s and its laps' in m/s
    (Jan 1, the first HRM 600 run: laps of 0.1 under an average of 5.5). The name is no guide, so the
    unit is the one that agrees with the percentage of the speed, or the size alone without those."""
    keys = (official_fit.SPEED_LOSS, "avgStepSpeedLoss", "stepSpeedLoss")
    value, pct = first_present(data, *keys), first_present(
        data, official_fit.SPEED_LOSS_PCT, "avgStepSpeedLossPercent", "stepSpeedLossPercent")
    if _speed_loss(data, *keys) is None:
        return None
    metres, secs = data.get("distance"), first_present(data, "movingDuration", "duration", "elapsedDuration")
    numbers = all(isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0 for x in (pct, metres, secs))
    # The percentage of the speed, in cm/s; a tenth of it is halfway between the two units.
    limit = pct / 100 * (metres / secs) * 100 / 10 if numbers else SPEED_LOSS_M_PER_S
    return rounded(value * 100 if value < limit else value, 1)


def _running_dynamics(data: Mapping[str, Any]) -> dict[str, Any]:
    """Strap and watch dynamics, if the device recorded them.

    Field names differ between the activity list and the detail endpoint, so
    both spellings are tried. Everything here is absent for people without a
    compatible strap or watch, and drop_empty removes it rather than reporting
    a row of nulls.
    """
    return drop_empty(
        {
            "ground_contact_ms": rounded(
                first_present(data, "avgGroundContactTime", "groundContactTime"), 0
            ),
            "ground_contact_balance_left_pct": rounded(
                first_present(
                    data, "avgGroundContactBalance", "groundContactBalanceLeft"
                ),
                1,
            ),
            "vertical_oscillation_cm": rounded(
                first_present(data, "avgVerticalOscillation", "verticalOscillation"), 1
            ),
            "vertical_ratio_pct": rounded(
                first_present(data, "avgVerticalRatio", "verticalRatio"), 1
            ),
            "stride_length_cm": rounded(
                first_present(data, "avgStrideLength", "strideLength"), 1
            ),
            # From the FIT file on Garmin's official API (official_fit.py), else from the answer
            # Garmin Connect already gives a password account (Bart's choice, Dec 31): no extra call.
            "step_speed_loss_cm_per_s": _speed_loss_cm(data),
            "step_speed_loss_pct": _speed_loss(data, official_fit.SPEED_LOSS_PCT, "avgStepSpeedLossPercent", "stepSpeedLossPercent"),
        }
    )


def _power(data: Mapping[str, Any], ride: bool = False) -> dict[str, Any]:
    return cycling.power(data, ride=ride)


def _inline_hr_zones(activity: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Activity list rows often carry hrTimeInZone_1..5 already — use them free."""
    raw = [
        {"zoneNumber": n, "secsInZone": activity.get(f"hrTimeInZone_{n}")}
        for n in range(1, 6)
        if activity.get(f"hrTimeInZone_{n}") is not None
    ]
    return hr_zones(raw)


# Garmin's after-workout self-evaluation: how it felt, on its own five steps,
# and perceived effort, stored as 10-100 for RPE 1-10.
FEEL_LABELS = {0: "very weak", 25: "weak", 50: "normal", 75: "strong", 100: "very strong"}


def _self_report(activity: dict[str, Any]) -> dict[str, Any]:
    """What the person wrote or rated about the session: their notes, how it
    felt and how hard it was (Nov 25: asked for, so Claude can read them)."""
    notes = activity.get("description")
    feel = activity.get("directWorkoutFeel")
    rpe = activity.get("directWorkoutRpe")
    return drop_empty({
        "notes": notes.strip()[:2000] if isinstance(notes, str) and notes.strip() else None,
        "felt": FEEL_LABELS.get(min(FEEL_LABELS, key=lambda k: abs(k - feel)))
        if isinstance(feel, (int, float)) and not isinstance(feel, bool) else None,
        "perceived_effort_1_10": int(round(rpe / 10)) if isinstance(rpe, (int, float))
        and not isinstance(rpe, bool) and 10 <= rpe <= 100 else None,
    })


def _summarise_activity(activity: dict[str, Any]) -> dict[str, Any]:
    """The activity's figures, with what the person noted or rated about it."""
    return {**_summarise_figures(activity), **_self_report(activity)}


def _summarise_figures(activity: dict[str, Any]) -> dict[str, Any]:
    distance = activity.get("distance")
    secs = first_present(activity, "duration", "elapsedDuration", "movingDuration")
    if cycling.is_ride((activity.get("activityType") or {}).get("typeKey")):
        return _summarise_ride(activity, distance, secs)
    if swimming.is_swim((activity.get("activityType") or {}).get("typeKey")):
        return swimming.summarise_swim(activity, distance, secs)
    return drop_empty(
        {
            "activity_id": activity.get("activityId"),
            "name": activity.get("activityName"),
            "type": (activity.get("activityType") or {}).get("typeKey"),
            "start_local": activity.get("startTimeLocal"),
            "location": activity.get("locationName"),
            "distance_km": km(distance),
            "duration": duration(secs),
            "duration_seconds": rounded(secs, 0),
            "moving_time": duration(activity.get("movingDuration")),
            "pace_per_km": pace_per_km(distance, activity.get("movingDuration") or secs),
            "pace_per_mile": pace_per_mile(
                distance, activity.get("movingDuration") or secs
            ),
            "avg_speed_kmh": rounded(
                (activity.get("averageSpeed") or 0) * 3.6 or None, 2
            ),
            "heart_rate": drop_empty(
                {
                    "average_bpm": rounded(activity.get("averageHR"), 0),
                    "max_bpm": rounded(activity.get("maxHR"), 0),
                }
            ),
            "hr_zones": _inline_hr_zones(activity),
            "calories": rounded(activity.get("calories"), 0),
            "elevation_gain_m": rounded(activity.get("elevationGain"), 0),
            "avg_cadence_spm": rounded(
                first_present(
                    activity,
                    "averageRunningCadenceInStepsPerMinute",
                    "averageBikingCadenceInRevPerMinute",
                ),
                0,
            ),
            "running_dynamics": _running_dynamics(activity),
            "power": _power(activity),
            "training_effect": drop_empty(
                {
                    "aerobic": rounded(activity.get("aerobicTrainingEffect"), 1),
                    "anaerobic": rounded(activity.get("anaerobicTrainingEffect"), 1),
                }
            ),
            "vo2max": rounded(activity.get("vO2MaxValue"), 1),
        }
    )


def _summarise_ride(activity: dict[str, Any], distance: Any, secs: Any) -> dict[str, Any]:
    """A ride by speed, cadence in rpm and power, rather than a run's pace and steps."""
    return drop_empty(
        {
            "activity_id": activity.get("activityId"),
            "name": activity.get("activityName"),
            "type": (activity.get("activityType") or {}).get("typeKey"),
            "start_local": activity.get("startTimeLocal"),
            "location": activity.get("locationName"),
            "distance_km": km(distance),
            "duration": duration(secs),
            "duration_seconds": rounded(secs, 0),
            "moving_time": duration(activity.get("movingDuration")),
            "avg_speed_kmh": rounded((activity.get("averageSpeed") or 0) * 3.6 or None, 1),
            "max_speed_kmh": rounded((activity.get("maxSpeed") or 0) * 3.6 or None, 1),
            "heart_rate": drop_empty(
                {
                    "average_bpm": rounded(activity.get("averageHR"), 0),
                    "max_bpm": rounded(activity.get("maxHR"), 0),
                }
            ),
            "hr_zones": _inline_hr_zones(activity),
            "power": cycling.power(activity, ride=True),
            "avg_cadence_rpm": rounded(
                first_present(activity, "averageBikingCadenceInRevPerMinute", "averageBikeCadence"), 0
            ),
            "max_cadence_rpm": rounded(
                first_present(activity, "maxBikingCadenceInRevPerMinute", "maxBikeCadence"), 0
            ),
            "calories": rounded(activity.get("calories"), 0),
            "elevation_gain_m": rounded(activity.get("elevationGain"), 0),
            "elevation_loss_m": rounded(activity.get("elevationLoss"), 0),
            "training_effect": drop_empty(
                {
                    "aerobic": rounded(activity.get("aerobicTrainingEffect"), 1),
                    "anaerobic": rounded(activity.get("anaerobicTrainingEffect"), 1),
                }
            ),
            "training_load": rounded(activity.get("activityTrainingLoad"), 0),
            "vo2max": rounded(activity.get("vO2MaxValue"), 1),
        }
    )


@mcp.tool()
@tool_errors
async def get_activities(
    limit: int = 10,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """List recent runs, rides, swims and workouts with distance, duration, pace and HR zones.

    Swims have pace per 100 m, pool length, SWOLF and stroke rate.

    Args:
        limit: How many (1-50).
        start_date: First day, YYYY-MM-DD: one call for a period, not one a day.
        end_date: Last day of the range. Defaults to today.
    """
    limit = max(1, min(int(limit or 10), MAX_ACTIVITIES))

    if (suunto_user := _on_suunto()):
        return await _suunto_activities(suunto_user, limit, start_date, end_date)
    if (intervals_user := _on_intervals()):
        return await _intervals_activities(intervals_user, limit, start_date, end_date)
    if (polar_user := _on_polar()):
        return await _polar_activities(polar_user, limit, start_date, end_date)

    garmin_user = _official_only()
    if garmin_user:
        start = parse_date(start_date) if start_date else None
        end = (parse_date(end_date) if end_date else parse_date("today")) if start_date else None
        rows = await anyio.to_thread.run_sync(official_data.activity_rows, garmin_user, start, end)
        flat = await anyio.to_thread.run_sync(official_data.connect_activities, garmin_user, rows[:limit])
        shown = [_summarise_activity(a) for a in flat]
        return drop_empty({
            "count": len(shown), "window": {"from": start, "to": end} if start else None,
            "truncated": len(rows) > len(shown) or None, "activities": shown,
            "source": OFFICIAL_SOURCE, "note": None if shown else _no_activities_yet(start),
        })

    if start_date:
        start = parse_date(start_date)
        end = parse_date(end_date) if end_date else parse_date("today")
        activities = await _call(lambda c: c.get_activities_by_date(start, end))
        window: dict[str, Any] = {"from": start, "to": end}
    else:
        activities = await _call(lambda c: c.get_activities(0, limit))
        window = {}

    activities = activities or []
    shown = [_summarise_activity(a) for a in activities[:limit]]
    total = len(activities)
    bridged = await _with_providers(activities[:limit], shown, start_date and start, start_date and end, limit)
    if bridged:
        shown, extra = bridged["shown"], bridged
        total = len(shown) if start_date else total
    else:
        extra = {}
    return drop_empty(
        {
            "count": len(shown),
            "total_matching": total if start_date else None,
            "window": window or None,
            "truncated": (len(activities) > limit) or None,
            "activities": shown,
            "note": (
                "HR zone detail is included when Garmin returns it on the list row; "
                "call get_activity_details for full zones and splits."
            ),
            "intervals": extra.get("words"),
            "suunto": extra.get("suunto_words"),
        }
    )


def _garmin_merge_key(raw: dict[str, Any]) -> dict[str, Any]:
    """What providers/merge.py compares, from a Garmin list row: the watch's local
    start labelled UTC (as the native app's dedupe does), distance and duration."""
    start = intervals_mod._local(raw.get("startTimeLocal"))
    return {"provider": "garmin", "id": str(raw.get("activityId")), "start": start,
            "distance_m": raw.get("distance"), "duration_s": raw.get("duration")}


async def _intervals_rows(user_token: str, start: str | None, end: str | None, limit: int,
                          stub_garmin: bool = False) -> dict[str, Any] | None:
    """Intervals.icu's activities for get_activities: merge keys, summaries and words. None when not connected.

    A stub (an activity Intervals.icu may not share) is never shown as a run:
    from Strava it becomes one plain line saying to sync the watch to
    Intervals.icu directly; from Garmin it's already in Garmin's own list.
    Intervals.icu being slow, busy or out of today's budget never costs the
    person their Garmin list: the line says so instead.
    """
    conn = INTERVALS.connected(user_token)
    if conn is None or not intervals_mod.granted(conn.credentials, "ACTIVITY"):
        return None
    oldest, newest = intervals_mod.window(date_cls.fromisoformat(start) if start else None,
                                          date_cls.fromisoformat(end) if end else None, clock.today(), limit)
    try:
        rows = await anyio.to_thread.run_sync(lambda: INTERVALS.remembered(
            ("activities", oldest.isoformat(), newest.isoformat()), intervals_mod.ACTIVITIES_MEMORY,
            lambda c: c.activities(oldest, newest)))
    except intervals_mod.IntervalsError as exc:
        from . import provider_routes
        provider_routes.provider_failed(user_token, "intervals", exc.kind, str(exc) if exc.kind == "auth_revoked" else None)
        return {"keys": [], "summaries": [], "failed": (
            str(exc) if exc.kind == "auth_revoked" else
            "Intervals.icu couldn't be read just now. Try again in a few minutes." if stub_garmin else
            "Intervals.icu couldn't be read just now, so this list is Garmin's alone.")}
    stubs = [r for r in rows if intervals_mod.is_stub(r)]
    real = [r for r in rows if not intervals_mod.is_stub(r)]
    # Garmin's stubs are in Garmin's own list, unless there is no Garmin (an Intervals.icu-only account).
    hidden_sources = [intervals_mod.stub_source(r) for r in stubs
                      if stub_garmin or str(r.get("source") or "").upper() not in ("GARMIN_CONNECT", "GARMIN")]
    return {"keys": [intervals_mod.merge_key(r) for r in real],
            "summaries": [intervals_mod.summarise_activity(r) for r in real],
            "stub_note": intervals_mod.stub_note(hidden_sources) if hidden_sources else None}


async def _suunto_rows(user_token: str, start: str | None, end: str | None, limit: int) -> dict[str, Any] | None:
    """Suunto's kept workouts for get_activities (no call to Suunto). None when not connected."""
    if SUUNTO.connected(user_token) is None:
        return None
    today = clock.today()
    first = date_cls.fromisoformat(start) if start else today - timedelta(days=max(28, limit * 4))
    last = date_cls.fromisoformat(end) if end else today
    rows = await anyio.to_thread.run_sync(SUUNTO.workouts, user_token, first, last)
    return {"keys": [suunto_mod.merge_key(r) for r in rows], "summaries": [suunto_mod.summarise_workout(r) for r in rows]}


async def _suunto_activities(user_token: str, limit: int, start_date: str | None,
                             end_date: str | None) -> dict[str, Any]:
    """get_activities for a Suunto-only account: Suunto's kept workouts alone, newest first."""
    start = parse_date(start_date) if start_date else None
    end = (parse_date(end_date) if end_date else parse_date("today")) if start_date else None
    got = await _suunto_rows(user_token, start, end, limit)
    if got is None:
        return {"error": "Suunto isn't connected to this account any more. Sign in with Suunto again to reconnect."}
    rows = got["summaries"]
    shown = rows[:limit]
    return drop_empty({
        "count": len(shown), "window": {"from": start, "to": end} if start else None,
        "truncated": len(rows) > len(shown) or None, "activities": shown, "source": "Suunto",
        "note": ("Summaries only: Suunto shares no laps or splits with Daash yet." if shown else
                 "No Suunto workouts in this window yet. " + SUUNTO_ARRIVAL),
    })


async def _intervals_activities(user_token: str, limit: int, start_date: str | None,
                                end_date: str | None) -> dict[str, Any]:
    """get_activities for an Intervals.icu-only account: Intervals.icu's activities alone, newest first."""
    start = parse_date(start_date) if start_date else None
    end = (parse_date(end_date) if end_date else parse_date("today")) if start_date else None
    got = await _intervals_rows(user_token, start, end, limit, stub_garmin=True)
    if got is None:
        return {"error": "Intervals.icu isn't connected to this account any more. Sign in with Intervals.icu "
                         "again to reconnect."}
    if got.get("failed"):
        return {"error": got["failed"]}
    rows = got["summaries"]
    shown = rows[:limit]
    return drop_empty({
        "count": len(shown), "window": {"from": start, "to": end} if start else None,
        "truncated": len(rows) > len(shown) or None, "activities": shown, "source": "Intervals.icu",
        "intervals": got.get("stub_note"),
        "note": (None if shown else
                 "No activities on Intervals.icu in this window. Check the watch's own app shares activities "
                 "with Intervals.icu (Settings, Connections in Intervals.icu)."),
    })


PROVIDER_NAMES = {"intervals": "Intervals.icu", "suunto": "Suunto"}


async def _with_providers(garmin_rows: list[dict[str, Any]], shown: list[dict[str, Any]],
                          start: str | None, end: str | None, limit: int) -> dict[str, Any] | None:
    """Garmin's activities with Intervals.icu's and Suunto's added, each run once (Garmin's copy first).

    Only for someone with a live connection to one of them; None otherwise, and
    get_activities answers exactly as before.
    """
    user_token = official.current()
    if not user_token:
        return None
    extra = {"intervals": await _intervals_rows(user_token, start, end, limit),
             "suunto": await _suunto_rows(user_token, start, end, limit)}
    extra = {k: v for k, v in extra.items() if v is not None}
    if not extra:
        return None
    keys = [_garmin_merge_key(r) for r in garmin_rows]
    summaries = [{**s, "provider": "garmin"} for s in shown]
    for got in extra.values():
        keys += got["keys"]
        summaries += got["summaries"]
    # "These are different runs", as the native app keeps it (native._person: the email hash, else the token).
    user = store.get_user(user_token)
    person = (user.email_hash if user and user.email_hash else None) or user_token
    kept_apart = {tuple(map(str, p)) for p in (store.native_prefs(person).get("kept_apart") or [])
                  if isinstance(p, list) and len(p) == 2}
    kept_apart |= {(b, a) for a, b in kept_apart}
    kept, merged = provider_merge.merge(keys, kept_apart=kept_apart)
    keep = {id(k) for k in kept}
    out = [s for k, s in zip(keys, summaries) if id(k) in keep]
    out.sort(key=lambda s: str(s.get("start_local") or ""), reverse=True)
    out = out[:limit]
    words: dict[str, str | None] = {}
    for name, got in extra.items():
        if got.get("failed"):
            words[name] = got["failed"]
            continue
        label = PROVIDER_NAMES[name]
        lines = []
        pairs = [m for m in merged if m.hidden.get("provider") == name]
        if pairs:
            kept_by = " or ".join(sorted({PROVIDER_NAMES.get(str(m.kept.get("provider")), "Garmin") for m in pairs}))
            lines.append(f"{len(pairs)} run(s) that {kept_by} and {label} both have are shown once, {kept_by}'s copy.")
        if got.get("stub_note"):
            lines.append(got["stub_note"])
        words[name] = " ".join(lines) or None
    return {"shown": out, "words": words.get("intervals"), "suunto_words": words.get("suunto")}


def _lap_intensity(lap: dict[str, Any]) -> str | None:
    """What a lap of a structured workout was for: warmup, interval, recovery,
    rest or cooldown. A plain lap ("active") says nothing, so it is left out."""
    kind = str(lap.get("intensityType") or "").lower()
    return kind if kind in ("warmup", "interval", "recovery", "rest", "cooldown") else None


# Strides by their laps alone (Nov 11): a few short bursts, 30 s or less and
# 200 m or less, in a run with steady running too. Shorter and fewer than a
# session of short reps (8 x 200 m is 35 s or more each; 12 x 200 m is more than ten).
STRIDE_LAP_SECONDS = 30
STRIDE_LAP_METRES = 200
STRIDES_MOST = 10


def _stride_laps(laps: list[dict[str, Any]]) -> list[bool]:
    """Which laps are strides: 2 to 10 short unmarked or interval laps, in a run
    with at least 1 km of other running. Each False when there are none."""
    def secs(lap):
        return first_present(lap, "duration", "movingDuration", "elapsedDuration") or 0

    marks = [_lap_intensity(lap) for lap in laps]
    short = [m in (None, "interval") and 0 < secs(lap) <= STRIDE_LAP_SECONDS and 20 < (lap.get("distance") or 0) <= STRIDE_LAP_METRES
             for lap, m in zip(laps, marks)]
    steady = sum((lap.get("distance") or 0) for lap, m, s in zip(laps, marks, short) if not s and m not in ("recovery", "rest"))
    if not 2 <= sum(short) <= STRIDES_MOST or steady < 1000:
        return [False] * len(laps)
    return short


def _strides_summary(laps: list[dict[str, Any]], stride: list[bool]) -> dict[str, Any] | None:
    """The strides together: how many, how long each, their pace and the fastest."""
    run = [lap for lap, s in zip(laps, stride) if s and lap.get("distance")]
    if len(run) < 2:
        return None
    secs = [first_present(lap, "duration", "movingDuration", "elapsedDuration") or 0 for lap in run]
    dist = sum(lap.get("distance") or 0 for lap in run)
    timed = [(lap.get("averageHR"), t) for lap, t in zip(run, secs) if lap.get("averageHR") and t]
    hr = sum(h * t for h, t in timed) / sum(t for _, t in timed) if timed else None
    each = sum(secs) / len(secs)
    return drop_empty({
        "count": len(run), "each": f"{round(each)} s", "avg_pace_per_km": pace_per_km(dist, sum(secs)),
        "fastest_pace_per_km": pace_per_km(1000, min(t / (lap.get("distance") or 1) * 1000 for lap, t in zip(run, secs))),
        "avg_hr": round(hr) if hr else None,
        "note": "Strides, not reps: call them strides.",
    })


def _reps(laps: list[dict[str, Any]], ride: bool = False) -> dict[str, Any] | None:
    """A structured session's work reps together, from the laps Garmin marked
    as intervals: how many, their average pace (or speed) and heart rate, and
    the fastest and slowest. None for a run without marked reps.

    Strides aren't reps: they and the jogs after them are left out (Nov 11: an
    easy 9 km and six strides read as "6 reps at 4:54 over 9.48 km")."""
    if not ride:
        stride = _stride_laps(laps)
        if any(stride):
            after = [False] + stride[:-1]
            laps = [lap for lap, s, a in zip(laps, stride, after)
                    if not s and not (a and _lap_intensity(lap) in ("recovery", "rest"))]
    marks = [_lap_intensity(lap) for lap in laps]
    is_work = [m == "interval" for m in marks]
    if not any(is_work) and any(m in ("recovery", "rest") for m in marks):
        # Garmin often leaves a structured workout's reps unmarked ("active")
        # and marks only what's around them (Nov 1, a 3x3km): the unmarked
        # laps between the recoveries are the reps.
        is_work = [m is None for m in marks]
    # A watch lapping every km splits a rep in two (Nov 3, a 3 x 8 min read
    # as six reps): work laps with nothing between them are one rep.
    # Only where there are two reps or more: one long run of work keeps its laps.
    groups = sum(1 for w, before in zip(is_work, [False] + is_work[:-1]) if w and not before)
    work: list[dict[str, Any]] = []
    for lap, w, before in zip(laps, is_work, [False] + is_work[:-1]):
        if not w:
            continue
        if before and groups > 1:
            last = work[-1]
            took = (first_present(last, "duration", "movingDuration", "elapsedDuration") or 0) + \
                (first_present(lap, "duration", "movingDuration", "elapsedDuration") or 0)
            hr_a, hr_b = last.get("averageHR"), lap.get("averageHR")
            t_a = first_present(last, "duration", "movingDuration") or 0
            t_b = first_present(lap, "duration", "movingDuration") or 0
            work[-1] = {"distance": (last.get("distance") or 0) + (lap.get("distance") or 0), "duration": took,
                        "averageHR": (hr_a * t_a + hr_b * t_b) / (t_a + t_b) if hr_a and hr_b and t_a + t_b else hr_a or hr_b}
        else:
            work.append(lap)
    if len(work) < 2:
        return None
    dist = sum(lap.get("distance") or 0 for lap in work)
    secs = sum(first_present(lap, "duration", "movingDuration", "elapsedDuration") or 0 for lap in work)
    timed = [(lap.get("averageHR"), first_present(lap, "duration", "movingDuration") or 0) for lap in work]
    hr = sum(h * t for h, t in timed if h) / sum(t for h, t in timed if h) if any(h for h, _ in timed) else None
    speeds = [(lap.get("distance") or 0) / s for lap in work
              if (s := first_present(lap, "duration", "movingDuration", "elapsedDuration"))]
    out: dict[str, Any] = {"count": len(work), "total_km": km(dist), "time": duration(secs),
                           "avg_hr": round(hr) if hr else None}
    if ride:
        out["avg_speed_kmh"] = rounded(dist / secs * 3.6, 1) if dist and secs else None
    else:
        out["avg_pace_per_km"] = pace_per_km(dist, secs)
        if speeds and max(speeds) > 0:
            out["fastest_pace_per_km"] = pace_per_km(1000, 1000 / max(speeds))
            out["slowest_pace_per_km"] = pace_per_km(1000, 1000 / min(speeds)) if min(speeds) > 0 else None
    return drop_empty(out)


def _summarise_lap(lap: dict[str, Any], index: int, ride: bool = False) -> dict[str, Any]:
    distance = lap.get("distance")
    secs = first_present(lap, "duration", "movingDuration", "elapsedDuration")
    if ride:
        return drop_empty({
            "split": lap.get("lapIndex") or index,
            "intensity": _lap_intensity(lap),
            "distance_km": km(distance),
            "duration": duration(secs),
            "avg_speed_kmh": rounded(distance / secs * 3.6, 1) if distance and secs else None,
            "avg_hr": rounded(lap.get("averageHR"), 0),
            "max_hr": rounded(lap.get("maxHR"), 0),
            "elevation_gain_m": rounded(lap.get("elevationGain"), 0),
            "avg_cadence_rpm": rounded(
                first_present(lap, "averageBikeCadence", "averageBikingCadenceInRevPerMinute"), 0
            ),
            "power": _power(lap, ride=True),
        })
    return drop_empty(
        {
            "split": lap.get("lapIndex") or index,
            "intensity": _lap_intensity(lap),
            "distance_km": km(distance),
            "duration": duration(secs),
            "pace_per_km": pace_per_km(distance, secs),
            "avg_hr": rounded(lap.get("averageHR"), 0),
            "max_hr": rounded(lap.get("maxHR"), 0),
            "elevation_gain_m": rounded(lap.get("elevationGain"), 0),
            "avg_cadence_spm": rounded(
                first_present(
                    lap,
                    "averageRunCadence",
                    "averageRunningCadenceInStepsPerMinute",
                    "averageBikingCadenceInRevPerMinute",
                ),
                0,
            ),
            "calories": rounded(lap.get("calories"), 0),
            "running_dynamics": _running_dynamics(lap),
            "power": _power(lap),
        }
    )


async def _suunto_workout(activity_id: str) -> dict[str, Any] | None:
    """A Suunto workout's summary for get_activity_details, from what Suunto sent; None when the id
    isn't one of this person's Suunto workouts (a Garmin id, or no Suunto connected).

    On a Suunto-only account a Garmin-style id can't be read, so it says so rather than asking Garmin."""
    user_token = official.current()
    on_suunto = _on_suunto()
    if not user_token or (not on_suunto and (activity_id.isdigit() or not re.fullmatch(r"[0-9a-f]{16,40}", activity_id))):
        return None
    if SUUNTO.connected(user_token) is None:
        return None
    rows = await anyio.to_thread.run_sync(lambda: store.provider_items(user_token, suunto_mod.NAME, suunto_mod.WORKOUT))
    row = next((r for r in rows if suunto_mod.workout_id(r) == activity_id), None)
    if row is None:
        return {"error": f"No Suunto workout {activity_id!r}: use an activity_id from get_activities."} if on_suunto else None
    return {**suunto_mod.summarise_workout(row), "source": "Suunto",
            "note": "Suunto shares this workout's summary with Daash, not its laps, splits or heart-rate zones yet."}


async def _intervals_activity(activity_id: str) -> dict[str, Any] | None:
    """An Intervals.icu activity ("i" and digits, as get_activities lists one) for get_activity_details,
    with its laps or detected intervals; None when the id isn't Intervals.icu's or it isn't connected."""
    user_token = official.current()
    if not user_token or not intervals_mod.ACTIVITY_ID.fullmatch(activity_id):
        return None
    conn = INTERVALS.connected(user_token)
    if conn is None or not intervals_mod.granted(conn.credentials, "ACTIVITY"):
        return None
    try:
        row = await anyio.to_thread.run_sync(lambda: INTERVALS.remembered(
            ("activity", activity_id), intervals_mod.ACTIVITY_MEMORY, lambda c: c.activity(activity_id)))
    except intervals_mod.IntervalsError as exc:
        from . import provider_routes
        provider_routes.provider_failed(user_token, "intervals", exc.kind, str(exc) if exc.kind == "auth_revoked" else None)
        return {"error": str(exc) if exc.kind == "auth_revoked" else "Intervals.icu couldn't be read just now. Try again later."}
    if row is None or intervals_mod.is_stub(row):
        return {"error": f"No Intervals.icu activity {activity_id!r}: use an activity_id from get_activities."}
    return intervals_mod.details(row)


@_app_tool(RUN_VIEW, RUN_NOTE)
@tool_errors
async def get_activity_details(activity_id: int | str) -> dict[str, Any]:
    """Splits, reps and heart rate for one activity; for a gym session, its sets and weights.

    Step speed loss (slowing at each footfall) needs an HRM 600 strap and a
    compatible watch. If absent, say so.

    Args:
        activity_id: The activityId from get_activities.
    """
    if (polar_user := _on_polar()):
        return await _polar_exercise(polar_user, str(activity_id).strip())
    intervals_run = await _intervals_activity(str(activity_id).strip())
    if intervals_run is not None:
        return intervals_run
    if _on_intervals():
        return {"error": f"No Intervals.icu activity {str(activity_id).strip()!r}: use an activity_id from "
                         "get_activities (they start with i)."}
    suunto_run = await _suunto_workout(str(activity_id).strip())
    if suunto_run is not None:
        return suunto_run
    try:
        activity_id = int(str(activity_id).strip())
    except ValueError:
        return {"error": f"activity_id must be numeric, got {activity_id!r}."}
    if not tools_v2.on():
        return await _activity_details(activity_id)
    # Nov 26 (tools-v2): the finished answer is kept ten minutes, so the same
    # run asked for again (a chat re-reading it, a comparison) is no Garmin
    # reads at all; any write through Daash clears it with everything else.
    key = ("activity_answer", activity_id)
    if session.knows(key, ACTIVITY_ANSWER_MEMORY):
        return copy.deepcopy(session.peek(key))
    answer = _trimmed(await _activity_details(activity_id, together=True))
    if isinstance(answer, dict) and "error" not in answer:
        session.remember(key, copy.deepcopy(answer))
    return answer


ACTIVITY_ANSWER_MEMORY = 600
# A run older than this is being looked back on, not shared: its answer leaves
# out the share image, the Strava caption and the plan card (Nov 26, tools-v2),
# about a third of a run's answer, read 6,400 times in two weeks.
SHARE_WINDOW_DAYS = 7


def _trimmed(answer: Any) -> Any:
    if not isinstance(answer, dict) or "error" in answer:
        return answer
    started = str((answer.get("summary") or {}).get("start_local") or "")[:10]
    try:
        age = (clock.today() - date_cls.fromisoformat(started)).days
    except ValueError:
        return answer
    if age <= SHARE_WINDOW_DAYS:
        return answer
    for key in ("share_image", "strava_caption", "card"):
        answer.pop(key, None)
    return answer


async def _activity_details(activity_id: int, together: bool = False) -> dict[str, Any]:
    garmin_user = _official_only()
    if garmin_user:
        found = await anyio.to_thread.run_sync(official_data.activity, garmin_user, activity_id)
        if found is None:
            return {"activity_id": activity_id, "source": OFFICIAL_SOURCE, "note": OFFICIAL_NOTHING}
        flat, laps = found["flat"], found["laps"]
        ride = cycling.is_ride((flat.get("activityType") or {}).get("typeKey"))
        return _with_share_image(drop_empty({
            "activity_id": activity_id,
            "summary": _with_device(_summarise_activity(flat), flat.get("deviceName")) or None,
            "hr_zones": hr_zones(found["zones"]),
            "splits_count": len(laps) or None,
            "splits": [_summarise_lap(lap, i, ride) for i, lap in enumerate(laps, start=1)] or None,
            "inside": found["inside"],
            "terrain": found["terrain"],
            "same_route": found["same_route"],
            "source": OFFICIAL_SOURCE,
        }), miles=await _in_miles())

    warnings: list[str] = []

    async def _optional(label: str, fn: Callable[[Any], Any]) -> Any:
        """One weak endpoint should degrade the response, not fail the tool."""
        try:
            return await _call(fn)
        except GarminError:
            raise
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"{label} unavailable ({type(exc).__name__})")
            return None

    reads = [
        lambda: _optional("summary", lambda c: _method(c, "get_activity", "get_activity_evaluation")(activity_id)),
        lambda: _optional("splits", lambda c: c.get_activity_splits(activity_id)),
        lambda: _optional("hr zones", lambda c: c.get_activity_hr_in_timezones(activity_id)),
        # The recording itself, for what the lap averages cannot say. Polyline
        # off: a route is thousands of points nobody here needs.
        lambda: _optional("recording", lambda c: c.get_activity_details(activity_id, 2000, 0)),
    ]
    if together:
        # Nov 26 (tools-v2): the four reads side by side, not one after another.
        got = await _together(reads)
        for answer in got:
            if isinstance(answer, BaseException):
                raise answer
        summary, splits, zones, recording = got
    else:
        summary, splits, zones, recording = [await read() for read in reads]

    if summary is None and splits is None and zones is None:
        return {
            "error": (
                f"Garmin returned nothing for activity {activity_id}. Check the id "
                "from get_activities."
            )
        }

    summary = summary or {}
    # A treadmill run corrected in Garmin: its laps and recording still say what the watch first measured (Dec 26).
    corrected = calibrated.indoor_metres(summary)
    if corrected:
        splits = calibrated.laps(splits, corrected)
        recording = await gate_mod.gate.cpu(calibrated.recording, recording, corrected)
    laps = (splits or {}).get("lapDTOs") or []

    flat = _flat_activity(summary)
    # A race just run (Garmin's event type or tag, or its name): a win, for support.py.
    from . import race_result
    if race_result.looks_like_race({**summary, **flat}) and _recent(flat.get("startTimeLocal")):
        _note_win("race_result")

    type_key = (flat.get("activityType") or {}).get("typeKey")
    if swimming.is_swim(type_key):
        # A swim is read as its set: intervals by pace per 100, stroke and SWOLF.
        # Shoes, terrain and same-route runs don't apply in the water.
        found = swimming.pool(flat) if swimming.is_pool(type_key) else None
        sets = swimming.intervals(laps, found[1] if found else "m")
        return drop_empty({
            "activity_id": activity_id,
            "summary": _summarise_activity(flat) or None,
            "hr_zones": hr_zones(zones),
            "intervals_count": len(sets) or None,
            "intervals": sets or None,
            "how_to_read": swimming.HOW_TO_READ,
            "warnings": warnings or None,
        })

    if strength.is_strength(type_key):
        # A gym session: what was lifted. Weather, shoes, terrain and route
        # don't apply indoors, so they aren't asked for.
        lifted = await _optional("sets", lambda c: c.get_activity_exercise_sets(activity_id))
        return drop_empty({
            "activity_id": activity_id,
            "summary": _summarise_activity(flat) or None,
            "hr_zones": hr_zones(zones),
            "strength": strength.sets(lifted),
            "warnings": warnings or None,
        })

    ride = cycling.is_ride(type_key)
    try:
        # Per-km pace and lap drift are a run's questions; a ride's are in terrain.
        inside = None if ride else await gate_mod.gate.cpu(stream.analyse, recording, laps)
    except Exception as exc:  # noqa: BLE001 - an odd recording must not lose the splits
        inside = None
        warnings.append(f"recording could not be analysed ({type(exc).__name__})")

    # Dec 22: these were asked for one after another, which was most of a run review's wait.
    async def _no_plan() -> tuple[None, None]:
        return None, None

    around, session_was, device = await _all_of([
        lambda: _around_the_run(activity_id, flat, recording, _optional, warnings),
        _no_plan if ride else lambda: _planned_and_workout(activity_id),
        lambda: _device_name(dict(flat)),
    ])
    planned, workout = session_was
    if ride:
        around.setdefault("first", {}).update(await _ride_power(activity_id, flat, _optional))

    lap_rows = [_summarise_lap(lap, i, ride) for i, lap in enumerate(laps, start=1)]
    miles = await _in_miles()
    return _with_share_image(drop_empty(
        {
            "activity_id": activity_id,
            "card": None if ride else _run_card(activity_id, planned, workout, laps, recording, miles),
            "summary": _with_device(_with_power(_summarise_activity(flat), around.get("first", {}).pop("power", None)), device) or None,
            **around.get("first", {}),
            "hr_zones": hr_zones(zones),
            "easy_check": easy_check.check(planned, laps, flat),
            "reps": _reps(laps, ride),
            "strides": None if ride else _strides_summary(laps, _stride_laps(laps)),
            "splits_count": len(laps) or None,
            "splits": lap_rows or None,
            "inside": inside,
            **around.get("last", {}),
            "warnings": warnings or None,
        }
    ), planned, await _in_miles())


# How long a run's answer waits to learn which planned session it was, for
# its Strava caption; without it the caption is the run alone.
PLANNED_WAIT_SECONDS = 6


async def _planned_for(activity_id: Any) -> dict[str, Any] | None:
    """The planned session a run was (share.plan_context), or None."""
    return (await _planned_and_workout(activity_id))[0]


async def _planned_and_workout(activity_id: Any) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The planned session a run was (share.plan_context) and its workout, from
    the plan the chat usually read just before; (None, None) when it wasn't on
    the plan or the plan can't be read in time: the run reads without it."""
    try:
        with anyio.fail_after(PLANNED_WAIT_SECONDS):
            plan = await get_plan()
            if not isinstance(plan, dict) or "error" in plan:
                return None, None
            row = next((x for w in plan.get("weeks") or [] for x in w.get("sessions") or []
                        if x.get("activity_id") == activity_id), None)
            wid = (row or {}).get("workout_id")
            workout = await _read(("workout", wid), PLAN_WORKOUT_MEMORY,
                                  lambda c, w=wid: c.get_workout_by_id(w)) if wid else None
            workout = workout if isinstance(workout, dict) else None
            return share.plan_context(plan, activity_id, workout), workout
    except Exception:  # noqa: BLE001 - a caption without its plan is still a caption
        log.debug("no planned session for the caption", exc_info=True)
        return None, None


def _run_card(activity_id: Any, planned: dict[str, Any] | None, workout: dict[str, Any] | None,
              laps: Any, recording: Any, miles: bool = False) -> dict[str, Any] | None:
    """What the run card adds to a run's answer: the planned session's type,
    name and week, the verdict the app's run screen gives, and the app's link.
    Only where the card is drawn (run_card_on); nothing more is read."""
    if not run_card_on():
        return None
    verdict = None
    try:
        from . import analysis
        result = analysis.analyse(workout, laps, (planned or {}).get("ty"), recording)
        verdict = result.get("verdict")
        # Nov 24: the app's header says how far past the plan a run went, and its
        # verdict is about effort; the card has no such header, so it says both.
        extra = result.get("extra")
        if verdict and extra and not verdict.startswith("Ran "):
            verdict = f"Ran {extra['extra_km']:g} km longer than planned. {verdict}"
        if verdict and miles:
            verdict = share.miles_text(verdict)
    except Exception:  # noqa: BLE001 - the card draws without its verdict
        log.debug("run verdict failed", exc_info=True)
    week = (planned or {}).get("w") or [None, None]
    return drop_empty({
        "type": (planned or {}).get("ty"), "planned": (planned or {}).get("n"),
        "week": week[0], "weeks": week[1], "block": (planned or {}).get("b"),
        "verdict": verdict, "app_url": app_link(f"run/{activity_id}", "card", tool="get_activity_details"),
    }) or None


SHARE_IMAGE_NOTE = (
    "A page that draws this run as an image to post on Strava (story size fits its "
    "photo viewer) or Instagram, from these figures. Offer it in one short line at the "
    "end, as a link, the first time a run comes up in a chat, and whenever the user "
    "wants to share or post one. Don't draw an image of the run yourself."
)
# The caption beside it: Strava's API can't carry it (no Strava data in AI
# apps), so the person pastes it, and it brings Daash into their followers' feeds.
SHARE_CAPTION_NOTE = (
    "Text to paste into the run's description on Strava. When they want to post or "
    "share the run, or ask for a caption, give it exactly as it is, in a code block so it "
    "copies cleanly, beside the image link. Don't offer it otherwise."
)


def _flat_activity(summary: dict[str, Any]) -> dict[str, Any]:
    """The detail endpoint nests what the list endpoint keeps flat."""
    flat = dict(summary)
    for key in ("summaryDTO", "activityTypeDTO"):
        nested = summary.get(key)
        if isinstance(nested, dict):
            flat.update(nested)
    if isinstance(summary.get("activityTypeDTO"), dict):
        flat["activityType"] = {"typeKey": summary["activityTypeDTO"].get("typeKey")}
    return flat


def run_brief(activity: dict[str, Any], splits: Any, recording: Any,
              planned: dict[str, Any] | None = None, device: str | None = None,
              miles: bool = False) -> dict[str, Any]:
    """A run's summary, laps and share link from the three reads the app already
    makes, without the zones, shoes, weather and earlier runs get_activity_details
    adds for a chat (Nov 3: those, one after another, were most of the app's wait)."""
    flat = _flat_activity(activity or {})
    laps = (splits.get("lapDTOs") or []) if isinstance(splits, dict) else []
    ride = cycling.is_ride((flat.get("activityType") or {}).get("typeKey"))
    try:
        inside = None if ride or not recording else stream.analyse(recording, laps)
    except Exception:  # noqa: BLE001 - an odd recording must not lose the summary
        inside = None
    return _with_share_image(drop_empty({
        "activity_id": flat.get("activityId"),
        "summary": _with_device(_summarise_activity(flat), device) or None,
        "splits": [_summarise_lap(lap, i, ride) for i, lap in enumerate(laps, start=1)] or None,
        "inside": inside,
        "easy_check": None if ride else easy_check.check(planned, laps, flat),
    }), planned, miles)


def _with_share_image(result: dict[str, Any], planned: dict[str, Any] | None = None,
                      miles: bool = False) -> dict[str, Any]:
    """A run's answer with the link to its share image, as the plan card's
    Share this run makes it, and its caption, which says what was planned
    when the run was a session on the plan. miles: in miles, for a Garmin set
    to miles (Nov 29)."""
    url = share.run_link(result, planned, miles) if isinstance(result, dict) and "error" not in result else None
    if url:
        result["share_image"] = {"url": url, "note": SHARE_IMAGE_NOTE}
        text = share.run_caption(result, planned, miles)
        if text:
            result["strava_caption"] = {"text": text, "note": SHARE_CAPTION_NOTE}
    return result


SAME_ROUTE_LOOKBACK = timedelta(weeks=26)


# How long the account's list of devices is remembered: it changes when a
# watch is bought, not between runs.
DEVICES_MEMORY = 6 * 3600


async def _device_name(flat: dict[str, Any]) -> str | None:
    """The watch a run was recorded on, by its product name ("Forerunner 265"),
    for Garmin's credit where the run is shown to others (Nov 10). None when
    unknown, or when the activity didn't come from a Garmin device."""
    if flat.get("deviceName"):
        return str(flat["deviceName"])
    meta = flat.get("metadataDTO") if isinstance(flat.get("metadataDTO"), dict) else {}
    maker = str(meta.get("manufacturer") or "GARMIN").upper()
    did = (meta.get("deviceMetaDataDTO") or {}).get("deviceId") if isinstance(meta.get("deviceMetaDataDTO"), dict) else None
    if maker != "GARMIN" or not did:
        return None
    try:
        devices = await _read(("devices",), DEVICES_MEMORY, lambda c: c.get_devices())
    except Exception:  # noqa: BLE001 - "Garmin" alone is still a credit
        return None
    for d in devices if isinstance(devices, list) else []:
        if isinstance(d, dict) and str(d.get("deviceId")) == str(did):
            return d.get("productDisplayName") or d.get("displayName")
    return None


def _with_device(summary: dict[str, Any], device: str | None) -> dict[str, Any]:
    if summary and device:
        summary["device"] = device
    return summary


def _with_power(summary: dict[str, Any], richer: dict[str, Any] | None) -> dict[str, Any]:
    if richer:
        summary["power"] = richer
    return summary


async def _ride_power(activity_id: int, flat: dict[str, Any], optional: Callable[..., Any]) -> dict[str, Any]:
    """FTP, weight and power zones beside a ride's power, for preview accounts."""
    ftp_raw = await optional("ftp", lambda c: c.get_cycling_ftp())
    profile = await optional("weight", lambda c: c.get_user_profile())
    kg = cycling.weight_kg(profile)
    ftp = cycling.shape_ftp(ftp_raw, kg)
    zones = await optional("power zones", lambda c: c.get_activity_power_in_timezones(activity_id))
    watts = cycling.power(flat, (ftp or {}).get("watts"), kg, ride=True)
    if not watts:
        return drop_empty({"ftp": ftp})
    return drop_empty({
        "power": watts,
        "ftp": ftp,
        "power_zones": cycling.power_zones(zones),
        "power_how_to_read": cycling.how_to_read(),
    })


async def _route_runs(day: date_cls) -> list[dict[str, Any]]:
    """The activities of the half year up to a day, that day's own included.

    Garmin lists 20 at a time, page after page: for someone active most days that is a dozen reads in
    a row. In pieces at once instead (_activities_from), and up to today for a recent run, so runs
    reviewed together, and the plan, share the pieces garmin_cache keeps."""
    today = clock.today()
    until = today if 0 <= (today - day).days <= SHARED_LIST_DAYS else day
    rows = await _activities_from(day - SAME_ROUTE_LOOKBACK, until)
    return [r for r in rows if isinstance(r, dict) and str(r.get("startTimeLocal") or "")[:10] <= day.isoformat()]


# How old a run can be and still have its half year read up to today: beyond this the weeks
# since would cost more than sharing them saves.
SHARED_LIST_DAYS = 56


async def _all_of(calls: list[Callable[[], Any]]) -> list[Any]:
    """_together, for calls that must all answer: the first error is raised."""
    answers = await _together(calls)
    for answer in answers:
        if isinstance(answer, BaseException):
            raise answer
    return answers


async def _around_the_run(activity_id: int, flat: dict[str, Any], recording: Any,
                          optional: Callable[..., Any], warnings: list[str]) -> dict[str, dict[str, Any]]:
    """Weather, shoes, terrain and earlier outings of the same route, read side by side."""
    # Parsing the recording is CPU work: on the pool's threads, never the event loop (Dec 13).
    columns = await gate_mod.gate.cpu(stream.parse_stream, recording)
    day = str(flat.get("startTimeLocal") or "")[:10]
    this = dict(flat, activityId=activity_id)
    if this.get("startLatitude") is None:
        track = [(la, lo) for la, lo in zip(columns.get("directLatitude") or [], columns.get("directLongitude") or [])
                 if la is not None and lo is not None]
        if track:
            this.update(startLatitude=track[0][0], startLongitude=track[0][1],
                        endLatitude=track[-1][0], endLongitude=track[-1][1])

    async def runs_before() -> list[dict[str, Any]]:
        if not day or this.get("startLatitude") is None:
            return []
        try:
            return await _route_runs(date_cls.fromisoformat(day))
        except (GarminError, ValueError) as exc:
            if isinstance(exc, GarminError):
                raise
            return []
        except Exception as exc:  # noqa: BLE001 - as optional() does for a single read
            warnings.append(f"earlier runs unavailable ({type(exc).__name__})")
            return []

    found, worn, earlier = await _all_of([
        lambda: optional("weather", lambda c: (c.get_activity_weather(activity_id), getattr(c, "unit_system", None))),
        lambda: optional("shoes", lambda c: c.get_activity_gear(activity_id)),
        runs_before,
    ])
    weather = conditions.shape_weather(*found) if found else None
    shoes = [gear.name_of(g) for g in (worn or []) if isinstance(g, Mapping) and gear.is_shoe(g)]

    try:
        ride = cycling.is_ride((flat.get("activityType") or {}).get("typeKey"))
        ground = await gate_mod.gate.cpu(terrain.analyse, columns, ride=ride) if columns else None
    except Exception as exc:  # noqa: BLE001 - an odd recording must not lose the rest
        ground = None
        warnings.append(f"terrain could not be analysed ({type(exc).__name__})")

    # The list row carries what the detail endpoint leaves out, such as
    # a ride's best efforts and 20-minute power.
    own = next((r for r in earlier if r.get("activityId") == activity_id), None)
    for key, value in (own or {}).items():
        flat.setdefault(key, value)
    same = terrain.same_route(this, [r for r in earlier if str(r.get("startTimeLocal") or "")[:10] < day]) \
        if earlier else None

    return {
        "first": drop_empty({"weather": weather, "shoes": ", ".join(s for s in shoes if s) or None}),
        "last": drop_empty({"terrain": ground, "same_route": same}),
    }


# --------------------------------------------------------------------------
# Workouts. These create, schedule, unschedule and delete — but only workouts.
# Nothing here can touch a recorded activity, so training history cannot be
# lost through this server however wrong a tool call goes.
# --------------------------------------------------------------------------


@mcp.tool()
@tool_errors
async def list_workouts(limit: int = 20) -> dict[str, Any]:
    """List structured workouts saved in the Garmin account.

    Args:
        limit: Maximum workouts to return (1-100). Defaults to 20.
    """
    limit = max(1, min(int(limit or 20), 100))
    workouts = await _call(lambda c: c.get_workouts(0, limit)) or []
    return {
        "count": len(workouts),
        "workouts": [
            drop_empty(
                {
                    "workout_id": w.get("workoutId"),
                    "name": w.get("workoutName"),
                    "sport": (w.get("sportType") or {}).get("sportTypeKey"),
                    "estimated_duration": duration(w.get("estimatedDurationInSecs")),
                    "updated": w.get("updateDate"),
                }
            )
            for w in workouts
        ],
    }


@mcp.tool()
@tool_errors
async def get_workout(workout_id: int = 0, date: str = "") -> dict[str, Any]:
    """The steps of one workout, saved or scheduled: each step with its distance or time and target.

    Use it for any question about what a session involves ("what's the pace
    for Wednesday's workout", "how long is the cool-down", "what are the
    recoveries"), by its date or workout_id. Never guess a workout's paces, recoveries or warm-up from
    other sessions: read them here. Repeats keep their structure, e.g. 8 x
    [1 km at a target, 60 s recovery].

    Args:
        workout_id: The workout's id, from get_plan or list_workouts.
        date: Or the day it's on.
    """
    if not workout_id:
        if not date:
            return {"error": "Give a workout_id, or the date it's on."}
        found = await _workout_on(parse_date(date))
        if "workout_id" not in found:
            return found
        workout_id = found["workout_id"]
    wid = int(workout_id)
    detail = await _read(("workout", wid), WORKOUT_MEMORY, lambda c: c.get_workout_by_id(wid)) or {}
    if not detail:
        return {"error": f"No workout {wid} in this Garmin account."}
    async with _steps_in_miles():
        steps = training_plan.workout_steps(detail)
    return drop_empty({
        "workout_id": wid,
        "name": detail.get("workoutName"),
        "sport": (detail.get("sportType") or {}).get("sportTypeKey"),
        "estimated_duration": duration(detail.get("estimatedDurationInSecs")),
        "estimated_distance_km": km(detail.get("estimatedDistanceInMeters")),
        "description": (detail.get("description") or "").strip() or None,
        "main_target": training_plan.main_target(steps) if steps else None,
        "steps": steps or None,
    })


# What a session was before update_workout changed it, so its card can say
# "Was 3 x 3 km" with an Undo. Held by person, in memory, for half an hour.
CHANGE_MEMORY_S = 1800
_CHANGES: dict[tuple[Any, int], dict[str, Any]] = {}


def _who() -> Any:
    member = crews.current()
    return member.key if member is not None else id(session_mod.current_session())


def _remember_change(workout_id: int, old_name: Any, existing: Any) -> None:
    now = time.time()
    for key in [k for k, v in _CHANGES.items() if now - v["at"] > CHANGE_MEMORY_S]:
        _CHANGES.pop(key, None)
    _CHANGES[(_who(), int(workout_id))] = {
        "was": old_name, "steps": training_plan.workout_steps(existing) if isinstance(existing, dict) else None, "at": now}


def _recent_change(workout_id: Any, steps_now: Any) -> dict[str, Any] | None:
    from .weekly import _name as display_name

    try:
        found = _CHANGES.get((_who(), int(workout_id)))
    except (TypeError, ValueError):
        return None
    if not found or time.time() - found["at"] > CHANGE_MEMORY_S:
        return None
    before, now = found.get("steps") or [], steps_now or []
    return drop_empty({
        "was": display_name({"name": found.get("was") or ""}) if found.get("was") else None,
        "same_ends": bool(before and now and before[0] == now[0] and before[-1] == now[-1]) or None,
    }) or {"changed": True}


# The other way a session is changed (Dec 30): another workout put on its day and
# the old one taken off, in either order. Kept by person and day, as long as an
# edit is, so the new session's card says "Was 12 km easy" as well.
_DAY_CHANGES: dict[tuple[Any, str], dict[str, Any]] = {}


def _day_change(day: str) -> dict[str, Any]:
    now = time.time()
    for key in [k for k, v in _DAY_CHANGES.items() if now - v["at"] > CHANGE_MEMORY_S]:
        _DAY_CHANGES.pop(key, None)
    entry = _DAY_CHANGES.setdefault((_who(), day), {})
    entry["at"] = now
    return entry


def _took_off(day: str | None, workout_id: Any, name: Any) -> None:
    """A workout came off a day."""
    if day and workout_id:
        _day_change(day)["off"] = {"workout_id": str(workout_id), "name": name}


def _put_on(day: str, workout_id: Any) -> None:
    """A workout went on a day."""
    _day_change(day)["on"] = str(workout_id)


def _replaced(day: str, workout_id: Any = None) -> str | None:
    """The name of the session another workout has just replaced on this day, or None.

    A workout that came off a day itself was moved or put back, not swapped in:
    the week is what changed then, and the plan card shows it.
    """
    who, now = _who(), time.time()
    entry = _DAY_CHANGES.get((who, day)) or {}
    off, on = entry.get("off"), entry.get("on")
    if not off or not on or now - entry["at"] > CHANGE_MEMORY_S or (workout_id and str(workout_id) != on):
        return None
    moved = {v["off"]["workout_id"] for (person, _), v in _DAY_CHANGES.items() if person == who and v.get("off")}
    return None if on in moved else str(off.get("name") or "") or None


def _known_entries(schedule_id: Any = None, workout_id: Any = None) -> list[dict[str, Any]]:
    """Calendar entries by either id, from what is already in memory: never a read.

    Kept with their day's change too, since any write empties the calendar memory.
    """
    today, who = clock.today(), _who()
    items = [i for year, month in training_plan.months_between(today - timedelta(days=31), today + timedelta(days=200))
             for i in _scheduled_in_month(session.peek(("calendar", year, month)))]
    items += [i for (person, _), v in _DAY_CHANGES.items() if person == who for i in v.get("there") or []]
    found = {}
    for item in items:
        sid, wid = first_present(item, "id", "workoutScheduleId"), item.get("workoutId")
        if wid and item.get("date") and (str(sid) == str(schedule_id) if schedule_id else str(wid) == str(workout_id)):
            found[str(sid)] = {**item, "id": sid, "date": str(item["date"])[:10],
                               "title": first_present(item, "title", "workoutName")}
    return list(found.values())


def _keep_known(day: str, items: list[dict[str, Any]] | None = None) -> None:
    """Remember what is on a day before a write empties the calendar memory."""
    if items is None:
        items = [i for i in _scheduled_in_month(session.peek(("calendar", int(day[:4]), int(day[5:7]))))
                 if str(i.get("date"))[:10] == day]
    if items:
        _day_change(day)["there"] = items


def _session_card_on() -> bool:
    """Whether the app asking has get_session, and draws it as a card."""
    return preview.enabled() and _CARDS.get() and not _LISTED.get() and not _on_intervals()


def _show_session(day: str) -> str | None:
    """What to do once one day's session has changed: draw it as it now is.

    Dec 30: a chat looked a run up with get_session, which drew the old run, then
    changed it and drew nothing more, since an answer has one card at most.
    """
    if not _session_card_on():
        return None
    return (
        f"If this is the only session changing, now call get_session for {day}, on its own, so the user sees the "
        "session as it now is, with what it was. That is this answer's one card, not get_plan; a card drawn "
        "before the change shows the old session, so it doesn't count. If more sessions are changing, skip it "
        "and call get_plan once, after the last."
    )


async def _workout_on(day: str) -> dict[str, Any]:
    """The workout on a day of the calendar: its workout_id, schedule_id and name, or what to say instead."""
    calendar = await _call(lambda c: c.get_scheduled_workouts(int(day[:4]), int(day[5:7])))
    rows = {first_present(i, "id", "workoutScheduleId"): drop_empty({
        "workout_id": i.get("workoutId"), "schedule_id": first_present(i, "id", "workoutScheduleId"),
        "name": first_present(i, "title", "workoutName")})
        for i in _scheduled_in_month(calendar) if str(i.get("date"))[:10] == day and i.get("workoutId")}
    found = list(rows.values())
    if len(found) == 1:
        return found[0]
    if not found:
        return {"date": day, "error": f"No workout is on the calendar on {day}. To add one, create_workout takes a date."}
    return {"date": day, "needs_choice": True, "candidates": found,
            "note": "More than one workout is on that day, so nothing was done. Call again with the workout_id of the "
                    "one the user means; ask them only if that isn't clear."}


async def _other_days(workout_id: int, day: str) -> list[str]:
    """The other days from today on that the same workout is on."""
    today = clock.today()
    months = await _calendar_months(today, today + timedelta(days=200))
    return sorted({str(i.get("date"))[:10] for month in months for i in _scheduled_in_month(month)
                   if str(i.get("workoutId")) == str(workout_id) and str(i.get("date"))[:10] >= today.isoformat()} - {day})


@_app_tool(SESSION_VIEW, note=SESSION_NOTE)
@tool_errors
async def get_session(date: str = "today") -> dict[str, Any]:
    """One planned session as a card: its type, total distance and time, rep pace, steps, whether it's on the watch, and its week in one line.

    Call it for a question about one session ("what's tomorrow", "talk me
    through Sunday", today's session in a morning check-in), and after changing
    or replacing one session, never before, to show what changed. One card per reply:
    never in the same reply as get_plan (moves and swaps end with get_plan
    instead), and if a week or plan card came with the last reply, answer with
    this one instead. Not to look up ids for a change: update_workout,
    get_workout and unschedule_workout take the date. For a saved workout that
    isn't on the calendar, get_workout.

    Args:
        date: The session's day. YYYY-MM-DD, 'today', 'tomorrow' or an offset
            like '+2'. Defaults to today.
    """
    from .weekly import _name as display_name

    day = parse_date(date)
    today = parse_date("today")
    # The plan as get_plan reads it, without its hooks: counted as a get_plan,
    # it would hold back the next read the chat sends (hosted.WITH_PLAN_HELD).
    answer = await get_plan.__wrapped__()
    if not isinstance(answer, dict) or "error" in answer:
        return answer if isinstance(answer, dict) else {"error": "The plan couldn't be read."}
    if answer.get("source") == "log":
        return {"date": day, "error": "Nothing is scheduled on the Garmin calendar: get_plan shows recent training, "
                "and create_plan puts sessions on it."}
    main, _ = training_plan.day_sessions(answer, day)
    wid = (main or {}).get("workout_id")
    detail = None
    if wid:
        detail = await _read(("workout", int(wid)), WORKOUT_MEMORY, lambda c: c.get_workout_by_id(int(wid))) or None
    async with _steps_in_miles():
        change = _recent_change(wid, training_plan.workout_steps(detail)) if wid and detail else None
        if not change and wid and (was := _replaced(day, wid)):
            change = {"was": display_name({"name": was})}
        card = training_plan.session_card(answer, day, today, detail, change)
    # The same session in the companion app, for the card's Open in Daash.
    link = None if card.get("rest") else app_link("plan", "card", week=monday_of(day), focus=day, tool="get_session")
    if link:
        card["app_url"] = link
    return card


def card_subject() -> str | None:
    """Who a card is for, as card_shown and card_tapped name them: the email
    fingerprint, or the account token for the few rows without one."""
    who = official.current()
    user = store.get_user(who) if who else None
    return (user.email_hash or who) if user else None


def app_link_on() -> bool:
    """Whether the app's link goes to everyone, not only preview accounts."""
    return os.environ.get("GARMIN_MCP_APP_LINK", "").strip().lower() not in {"0", "off", "false", "no"}


def app_link_available() -> bool:
    """Whether app_link would give a link for this request."""
    return bool(os.environ.get("GARMIN_MCP_BASE_URL", "").strip()) and (preview.enabled() or app_link_on())


def app_link(route: str, source: str | None = None, week: str | None = None,
             focus: str | None = None, tool: str | None = None) -> str | None:
    """The companion app at a route ("plan", "session/2026-11-04"), for a card.

    For everyone (Nov 6: only preview accounts had it, and nobody else ever
    reached the app from a chat); GARMIN_MCP_APP_LINK=off takes it back to
    preview accounts alone. It carries a single-use code, so it opens the app
    already signed in as this person: no second sign-in for someone who uses
    the connector. ``source`` says where it was given ("chat", "chat_offer",
    "card"), so the app can count which ones get opened, and how long it works.
    """
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    if not base or not (preview.enabled() or app_link_on()):
        return None
    who = official.current()
    query = []
    if who:
        lifetime = store.CHAT_HANDOFF_LIFETIME if source in CHAT_LINK_SOURCES else store.HANDOFF_LIFETIME
        query.append(f"login={store.new_handoff(who, lifetime)}")
        link_issued(source, route, card_subject(), tool, ai_client())
    # Dec 28: which chat app the link was given in, one word from a fixed list.
    if ai_client() != "unknown":
        query.append(f"ai={ai_client()}")
    # Nov 15: the week a session is in, with the session picked out, rather
    # than the app's front screen; and where the link was given as source=.
    if week:
        query.append(f"week={week}")
    if focus:
        query.append(f"focus={focus}")
    if source:
        query.append(f"source={source}")
    # Nov 26: which tool's answer the link was in, so app_opened can say.
    if tool:
        query.append(f"tool={tool}")
    return f"{base}/app/#/{route}" + (f"?{'&'.join(query)}" if query else "")


# Links written into an answer, which work for two hours; a card's own button gets 15 minutes,
# as it asks for a fresh link when it's tapped (card_app_link).
CHAT_LINK_SOURCES = ("chat", "chat_offer", "first_push", "reminder", "app_line")
# The screens and sources app_link_issued may name: anything else is "other".
LINK_ROUTES = ("today", "plan", "progress", "session", "run", "coach", "build")
LINK_SOURCES = (*CHAT_LINK_SOURCES, "card", "weekly_email", "welcome_email", "fresh_email")


def link_issued(source: str | None, route: str, person: str | None, tool: str | None = None,
                client: str = "unknown") -> None:
    """app_link_issued: a link that signs its person in was made. Known words only, never the link or its code."""
    screen = route.split("/")[0].split("?")[0]
    analytics.capture("app_link_issued", person, drop_empty({
        "source": source if source in LINK_SOURCES else "other", "tool": tool if tool in _ANNOTATION_TITLES else None,
        "route": screen if screen in LINK_ROUTES else "other", "ai_client": analytics.ai_client(client)}))


# Dec 18: a card's Open in Daash asks for its link when it's tapped. The link drawn
# with the card works once, for 15 minutes from when the card was drawn, so a card
# tapped later, or tapped again in a browser that isn't signed in, opened the sign-in
# screen (Bart, Kat's Android). The card calls this tool, which only the card sees
# (MCP Apps visibility "app"; ChatGPT's private), and opens what it gives; if the
# chat app won't run it, the card opens the link it was drawn with.
CARD_LINK_TOOL = "card_app_link"
_CARD_LINK_ROUTE = re.compile(r"(?:plan|progress|today|coach|run/\d{1,20}|session/\d{4}-\d{2}-\d{2})")
_CARD_LINK_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_CARD_LINK_SOURCE = re.compile(r"[a-z_]{1,24}")
CARD_LINK_META = {"ui": {"visibility": ["app"]}, "openai/widgetAccessible": True, "openai/visibility": "private"}


async def card_app_link(route: str = "plan", week: str = "", focus: str = "", tool: str = "") -> dict[str, Any]:
    """Only for the Daash card's Open in Daash button, which calls it when tapped. Don't call it."""
    route = str(route or "plan")
    if not _CARD_LINK_ROUTE.fullmatch(route):
        return {"error": "Unknown screen."}
    week = week if week and _CARD_LINK_DAY.fullmatch(str(week)) else None
    focus = focus if focus and _CARD_LINK_DAY.fullmatch(str(focus)) else None
    tool = tool if tool and _CARD_LINK_SOURCE.fullmatch(str(tool)) else None
    if not app_link_available():
        return {"error": "The Daash app isn't open to this account."}
    url = await store.store_async(_card_link_now, route, week, focus, tool)
    if not url:
        return {"error": "The Daash app isn't open to this account."}
    return {"url": url}


def _card_link_now(route: str, week: str | None, focus: str | None, tool: str | None) -> str | None:
    """The link (blocking: store), counted as the card's own, never as a tool the model
    called (no hooks: no tool_called, call caps or news), so the model's figures stay its own."""
    url = app_link(route, "card", week=week, focus=focus, tool=tool)
    if url:
        who = official.current()
        user = store.get_user(who) if who else None
        analytics.capture("card_link_fresh", (user.email_hash or who) if user else None,
                          drop_empty({"route": route.split("/")[0], "tool": tool, "ai_client": ai_client()}))
    return url


try:
    mcp.tool(meta=CARD_LINK_META)(card_app_link)
except TypeError:  # an SDK that knows no tool meta: the card keeps its drawn link
    pass


# Nov 26 (pwa-v2): one short link at the end of an answer about the plan, a
# workout sent to the watch or the week, once a day at most.
CHAT_LINK_NOTE = (
    "After answering, end with one short line of your own linking to this in the Daash app, such as "
    "'See it in the Daash app' with this link. This link only, once, as a plain aside: no sales talk. "
    "It opens the app signed in (once, within 2 hours)."
)
# Dec 22: the same, on a run's answer: that run's own screen in the app.
RUN_LINK_NOTE = (
    "After answering, end with one short line of your own linking to this run in the Daash app, such as "
    "'See this run in the Daash app' with this link. If they asked about several runs, only this one has a "
    "link. Once, as a plain aside: no sales talk. It opens the app signed in (once, within 2 hours)."
)


def app_card_note() -> str:
    """For the assistant, when a workout push brings the app up (Nov 23): show the card."""
    return (
        "After confirming the workout is on their watch, show them app_card: its text as written, then its "
        "link as it is, as a button or link labelled with app_card.button. Give no other address for the app: "
        "this link opens it signed in, once, within 2 hours. Show it this once; don't bring the app up "
        "again unless they ask."
    )


def monday_of(day: str) -> str:
    """The Monday of a YYYY-MM-DD day's week."""
    d = date_cls.fromisoformat(day[:10])
    return (d - timedelta(days=d.weekday())).isoformat()


# With the plan in a chat, so "where's the app?" has an answer (Nov 3: asked
# in ChatGPT, the model knew of no app and offered daash.run).
APP_NOTE = (
    "The Daash app: this plan, today's session, the Coach and their crew, on their phone or computer. "
    "This link opens it signed in (once, within 2 hours). Give it when they ask for Daash's app, "
    "the companion app or a link to their plan, and no other address for it. Don't offer it unasked."
)

# At most once a week, for someone who hasn't used the app lately: the one
# time the model brings the app up itself.
APP_OFFER_NOTE = (
    "The Daash app: this plan, today's session and their crew, on their phone or computer. "
    "This link opens it signed in (once, within 2 hours). After answering, add one short line "
    "of your own that the plan is also in the Daash app, with this link, as a plain aside: no "
    "sales talk, and not again in this chat unless they ask. No other address for it."
)


async def _ftp_for(*step_lists: Any) -> float | None:
    """The cycling FTP set in Garmin, fetched only when a power target is a percentage."""
    if not any(uses_ftp(steps) for steps in step_lists):
        return None
    shaped = cycling.shape_ftp(await _call(lambda c: c.get_cycling_ftp()))
    return float(shaped["watts"]) if shaped else None


async def _in_zones(steps: Any, sport: str | None = None) -> Any:
    """Steps with any "z2"-style target turned into the person's own zone, read from Garmin only when used."""
    wants_hr, wants_power = zones.uses(steps, "hr"), zones.uses(steps, "power")
    if not (wants_hr or wants_power):
        return steps
    kind = "cycling" if str(sport or "").lower() in ("cycling", "bike", "ride") else "running"
    hr = zones.heart_rate(await _call(lambda c: c.get_heart_rate_zones()), kind) if wants_hr else None
    watts = zones.power(await _call(lambda c: c.get_power_zones()), "cycling") if wants_power else None
    return zones.resolve(steps, hr, watts)


async def _built(name: str, sport: str, steps: list[dict[str, Any]], description: str | None,
                 pool: float | None):
    """The workout model for create_workout and update_workout.

    A gym hour, Pilates, yoga, mobility, cardio or HIIT is a timed session under
    that Garmin sport. Heart-rate zones still resolve; pace and power do not,
    and a distance step is refused rather than saved as a run.
    """
    sport_key = canonical_sport(sport)
    if is_session_sport(sport_key):
        if pool is not None:
            raise WorkoutError("'pool_length_meters' only applies to swimming workouts.")
        steps = await _in_zones(drop_run_targets(steps), sport_key)
        return build_timed_steps(name, sport_key, steps, description)
    steps = await _in_zones(steps, sport_key)
    return build_workout(name, sport_key, steps, description, pool, await _ftp_for(steps))


@mcp.tool()
@tool_errors
async def create_workout(
    name: str,
    steps: list[dict[str, Any]],
    sport: str = "running",
    description: str | None = None,
    pool_length_meters: float | None = None,
    date: str | None = None,
) -> dict[str, Any]:
    """Create a structured workout in Garmin Connect: always a new one, never an edit.

    With date ('tomorrow', YYYY-MM-DD) it's also scheduled, so on the watch,
    in one call; without, schedule_workout does that.

    A gym, Pilates, yoga, mobility, cardio or HIIT session uses that sport
    (strength for a gym hour) and duration_seconds. It is saved as that sport,
    not a run. Named exercises go to create_strength_workout.

    Args:
        name: Shown in Garmin Connect and on the watch. For a session in a
            plan, end it with the plan's code: "Long 18k · HM".
        steps: Ordered steps, each with "type" (warmup, interval, recovery,
            rest, cooldown or repeat) and exactly one of "duration_seconds",
            "distance_meters" or "until_lap": true (ends on the lap button: a
            walk recovery, a warm-up by feel, a rep to a landmark). A repeat is {"type": "repeat", "times": 5, "steps": [...]}
            and can't contain another repeat.
            Optional target: "pace" ("4:05" or ["4:00", "4:10"], min/km), "hr"
            ([150, 165] bpm, a cap {"max": 140}, or their Garmin zone: "z2") or "power"
            (watts, 250 or [240, 260]; a share of the FTP set in Garmin, "95%"
            or ["88%", "94%"]; or a power zone, "z3").
            By default only the work reps carry a target (pace for a run);
            warm-ups, cool-downs and recoveries carry none, and the description
            says what easy pace to run them at: marathon pace plus 45-75 s/km,
            from get_fitness. The watch beeps off target, so a pace target is never
            narrower than 5 s/km either side ("4:00" becomes 3:55-4:05;
            tighter is widened around its middle): about 5 either side for
            reps, 10 for tempo and threshold, 15-20 for steady and long runs,
            or a heart-rate cap for easy running.
            A ride uses power on the work steps when the rider has a power
            meter or smart trainer (power shows on rides in get_activities)
            and an FTP (get_fitness): sweet spot 88-94%, threshold 95-105%, VO2
            max 106-120%, endurance 56-75%. One value becomes a range 5% either
            side. Without a power meter, heart rate.
            E.g. 15 min warm-up, 5 x 1 km at 4:05, 90 s recoveries, 10 min
            cool-down: [{"type": "warmup", "duration_seconds": 900},
            {"type": "repeat", "times": 5, "steps": [{"type": "interval",
            "distance_meters": 1000, "pace": "4:05"}, {"type": "recovery",
            "duration_seconds": 90}]}, {"type": "cooldown", "duration_seconds": 600}]
        sport: running (default), cycling, swimming, walking, hiking, or a timed
            session that is not a run: strength (a gym hour), pilates, yoga,
            mobility, cardio or hiit. Timed steps use duration_seconds (3600 is
            one hour), not distance_meters.
        description: Optional note stored with the workout.
        pool_length_meters: For a swim, 25 (default) or 50; the watch counts
            lengths with it.

    A swim's steps are whole pool lengths (100, 200...), each with an optional
    "stroke": freestyle, backstroke, breaststroke, butterfly, im, drill or any.
    "pace" is per 100 m ("1:45") and shows on the step as a note, not a
    beeping target. A "rest" with no duration waits for the lap button, as
    swimmers rest at the wall; "duration_seconds" fixes it. A "note" (e.g.
    "kick with board") shows on the step. Set paces from recent swims
    (get_activities, per 100 m) or their CSS. E.g. 8 x 100 free at 1:45, 15 s
    rest: [{"type": "warmup", "distance_meters": 400, "stroke":
    "any"}, {"type": "repeat", "times": 8, "steps": [{"type": "interval",
    "distance_meters": 100, "stroke": "freestyle", "pace": "1:45"}, {"type":
    "rest", "duration_seconds": 15}]}, {"type": "cooldown", "distance_meters":
    200, "stroke": "any"}]
    """
    async with _steps_in_miles():
        workout, summary, estimated = await _built(name, sport, steps, description, pool_length_meters)
    payload = workout.to_dict()
    held, niggle = await _niggle_gate(lambda: [_niggle_session(payload, estimated, parse_date(date) if date else None)])
    if held:
        return held

    result = await _call(lambda c: c.upload_workout(payload)) or {}
    workout_id = first_present(result, "workoutId", "id")
    if workout_id is None:
        return {
            "error": "Garmin accepted the request but returned no workout id.",
            "raw_response": str(result)[:300],
        }

    made = {
        "workout_id": workout_id,
        "name": name,
        "sport": (payload.get("sportType") or {}).get("sportTypeKey") or canonical_sport(sport),
        "estimated_duration": duration(estimated),
        "summary": summary,
        **niggle,
    }
    if not date:
        return {**made, "next_step": (
            "Call schedule_workout with this workout_id and a date to put it on "
            "the Garmin calendar so it reaches the watch."
        )}
    # Saved and scheduled in one go (Nov 13): a first session on the watch is
    # one confirmation, not two calls the chat has to string together.
    scheduled = await schedule_workout(workout_id, date)
    _name_sport(workout_id, (payload.get("sportType") or {}).get("sportTypeKey") or str(sport).lower())
    if isinstance(scheduled, dict) and "error" in scheduled:
        return {**made, "schedule_error": scheduled["error"],
                "next_step": "The workout is saved but not on the calendar: say so, and offer schedule_workout."}
    return {**made, "scheduled": {k: v for k, v in scheduled.items() if k not in ("note", "niggle_now")}, "note": scheduled.get("note")}


@mcp.tool()
@tool_errors
async def update_workout(
    workout_id: int | str = 0,
    name: str | None = None,
    steps: list[dict[str, Any]] | None = None,
    sport: str | None = None,
    description: str | None = None,
    pool_length_meters: float | None = None,
    date: str = "",
) -> dict[str, Any]:
    """Change an existing workout in place: its name, its steps, or both.

    The workout keeps its id, so any dates it is already scheduled on stay
    scheduled and the watch picks up the new version at the next sync. This is
    how a plan adapts: change future sessions here, never delete and re-upload
    them, which loses history and can leave duplicates. A name ending in
    another plan code, "Long 18k · MAR", moves it to that block.

    New steps replace the old list entirely, so to change part of a workout
    (one pace, the recoveries, the cool-down) read it with get_workout first
    and send back every step, changing only what the user asked for. The
    answer carries the steps it replaced, so say exactly what changed.

    Args:
        workout_id: The workoutId from get_plan, list_workouts or create_workout.
        name: New name. Omit to keep the current one.
        steps: New step list, as for create_workout. Omit to keep the old one.
        sport: Only needed with steps, and only to change the sport, including
            strength, pilates, yoga, mobility, cardio or hiit.
        description: New note. Omit to keep the current one.
        pool_length_meters: For a swim, a new pool length. Omit to keep it.
        date: Instead of workout_id, the day it's on ('today', YYYY-MM-DD).
            Only that day changes.
    """
    day = entry = None
    if date and not workout_id and not (name is None and steps is None and description is None):
        day = parse_date(date)
        entry = await _workout_on(day)
        if "workout_id" not in entry:
            return entry
        workout_id = entry["workout_id"]
    elif not workout_id and not date:
        return {"error": "Give the date the session is on, or its workout_id."}
    try:
        workout_id = int(str(workout_id).strip())
    except ValueError:
        return {"error": f"workout_id must be numeric, got {workout_id!r}."}
    if name is None and steps is None and description is None:
        if sport and tools_v2.on():
            return {"error": "To change a workout's sport, send its steps too (sport only applies with steps): "
                             "read them with get_workout, then call update_workout with steps and sport."}
        return {"error": "Nothing to change: give a new name, new steps, or a description."}

    existing = await _call(lambda c: c.get_workout_by_id(workout_id)) or {}
    current_name = existing.get("workoutName") if isinstance(existing, dict) else None
    if not current_name:
        return {"error": f"No workout with id {workout_id}. Check list_workouts."}
    current_sport = (
        (existing.get("sportType") or {}).get("sportTypeKey") or "running"
    )
    # A session renamed without its plan code would silently leave the plan.
    code = training_plan.label_of(current_name)
    if name and code and not training_plan.label_of(name):
        name = training_plan.tagged(name, code)

    # One workout on several days: asked for by its day, only that day changes.
    others = await _other_days(workout_id, day) if day else []
    summary, niggle = None, {}
    if steps is not None:
        new_name = (name or current_name).strip()
        new_sport = sport or current_sport
        pool = pool_length_meters
        if pool is None and new_sport == "swimming":
            kept = swimming.pool(existing)
            pool = kept[0] if kept and kept[1] == "m" else None
        async with _steps_in_miles():
            workout, summary, estimated = await _built(
                new_name,
                new_sport,
                steps,
                description if description is not None else existing.get("description"),
                pool,
            )
        payload = workout.to_dict()
        held, niggle = await _niggle_gate(lambda: [_niggle_session(payload, estimated, day or (parse_date(date) if date else None))])
        if held:
            return held
        if others:
            return await _replace_on_day(day, entry, payload, others, existing, summary, estimated)
    elif others:
        return await _replace_on_day(day, entry, None, others, existing, None, None)
    else:
        payload = dict(existing)
        if name:
            payload["workoutName"] = name.strip()
        if description is not None:
            payload["description"] = description
        new_name = payload["workoutName"]
        estimated = existing.get("estimatedDurationInSecs")

    # Moved to another block by its name: the old block's own lines in the note would go with it.
    moved = training_plan.label_of(new_name)
    left = (moved and code and moved != code and description is None
            and training_plan.has_plan_lines(existing.get("description")))

    await _call(lambda c: c.update_workout(workout_id, payload))
    async with _steps_in_miles():
        _remember_change(workout_id, current_name, existing)
        replaced = training_plan.workout_steps(existing) if steps is not None else None
    return drop_empty(
        {
            "workout_id": workout_id,
            "name": new_name,
            "sport": (payload.get("sportType") or {}).get("sportTypeKey") or str(sport or current_sport).lower(),
            "estimated_duration": duration(estimated),
            "summary": summary,
            "date": day,
            "show_the_change": _show_session(day or "its date"),
            # What was there before, so the change can be said exactly.
            "replaced_steps": replaced,
            **niggle,
            "changed": [
                k for k, v in (("name", name), ("steps", steps), ("description", description))
                if v is not None
            ],
            "note": (
                "Same workout id, so it stays on every date it was scheduled for; "
                "the watch gets the new version at its next sync."
                + (f" It is now in plan {moved}, but its description still carries plan {code}'s goal or phase: "
                   "send a new description without those lines, or with the new block's \"Phase:\"." if left else "")
            ),
        }
    )


async def _replace_on_day(day: str, entry: dict[str, Any], payload: dict[str, Any] | None, others: list[str],
                          existing: Any, summary: Any, estimated: Any) -> dict[str, Any]:
    """A new workout in place of a shared one on one day, the other days left as they are."""
    if payload is None:
        return {"error": f"That workout is also on {len(others)} other days, next {others[0]}, and they would change with "
                         "it. For this day alone, send its steps too (get_workout with the date has them). To "
                         f"rename it everywhere, call again with workout_id {entry['workout_id']}. Nothing was changed."}
    made = first_present(await _call(lambda c: c.upload_workout(payload)) or {}, "workoutId", "id")
    if made is None:
        return {"error": "Garmin accepted the request but returned no workout id. Nothing was changed."}
    # On before off, so a failure part way never loses the session.
    placed = await _call(lambda c: c.schedule_workout(made, day)) or {}
    _put_on(day, made)
    _note_on_watch(made, (payload.get("sportType") or {}).get("sportTypeKey"))
    answer = {
        "workout_id": made, "name": payload.get("workoutName"),
        "sport": (payload.get("sportType") or {}).get("sportTypeKey"),
        "estimated_duration": duration(estimated), "summary": summary, "date": day,
        "schedule_id": first_present(placed, "workoutScheduleId", "id"),
    }
    try:
        await _call(lambda c: c.unschedule_workout(entry["schedule_id"]))
    except GarminNotFound:
        pass  # already off
    except Exception as exc:  # noqa: BLE001 - the new one is on: say what's left to do
        log.warning("replaced session's old entry stayed on (%s)", type(exc).__name__)
        return drop_empty({**answer, "error": f"The new session is on {day}, but the old one couldn't be taken off, so both "
                                              f"are there. Call unschedule_workout with schedule_id {entry['schedule_id']}."})
    _took_off(day, entry["workout_id"], entry.get("name"))
    async with _steps_in_miles():
        replaced = training_plan.workout_steps(existing)
    return drop_empty({
        **answer, "replaced_steps": replaced, "show_the_change": _show_session(day),
        "note": f"Only {day} changed: the old workout is also on {len(others)} other days, which stay as they were. "
                + ("" if _on_intervals() else ON_WATCH_NOTE),
    })


@mcp.tool()
@tool_errors
async def find_exercises(query: str, limit: int = 25) -> dict[str, Any]:
    """Search Garmin's exercise catalogue by name.

    For when create_strength_workout can't place a name. It matches the same
    way, best match first.

    Args:
        query: Part of an exercise name, e.g. "bench press" or "row".
        limit: How many matches to return. Defaults to 25.
    """
    hits = search_exercises(query, limit=limit)
    if not hits:
        return {
            "query": query,
            "matches": [],
            "note": "Nothing matched. Try a shorter or more common term.",
        }
    return {
        "query": query,
        "matches": [
            {"name": h["name"], "category": h["category"], "exercise": h["exercise"]}
            for h in hits
        ],
        "note": (
            "Pass one of these 'name' values as 'exercise' to "
            "create_strength_workout."
        ),
    }


def _exercises_used(exercises: Any) -> dict[str, Any]:
    """Answer fields saying which Garmin exercise stands for a name it words differently, or nothing."""
    used = renamed_exercises(exercises)
    return {"exercises_used": used,
            "about_exercises_used": "Garmin has these under another name. Tell the user which was used. "
                                    "\"with\" is a weight, or a way of doing it, that Garmin's name leaves out; the step's note has it."} if used else {}


@mcp.tool()
@tool_errors
async def create_strength_workout(
    name: str,
    exercises: list[dict[str, Any]],
    description: str | None = None,
) -> dict[str, Any]:
    """Create a strength training workout in Garmin Connect.

    Adds a new workout; it never edits or replaces an existing one. Use
    schedule_workout afterwards to put it on a date so it syncs to the watch.

    Common exercise names work as typed ("RDLs", "glute bridge"). Name the
    equipment for split squats, reverse lunges, hip thrusts and single-leg
    RDLs: Garmin only has them with it. Unclear names all come back in one
    error with suggestions, and nothing is created.

    Args:
        name: Name shown in Garmin Connect and on the watch.
        exercises: Ordered list of blocks. Each block is an object:
            - "exercise": catalogue name, e.g. "Barbell Bench Press"
            - "sets": number of sets (default 3)
            - "reps": repetitions per set (default 10)
            - "rest_seconds": rest after each set (default 90)
            - "weight_kg": optional target weight
            Example — a push day:
                [{"exercise": "Barbell Bench Press", "sets": 4, "reps": 8,
                  "rest_seconds": 120, "weight_kg": 70},
                 {"exercise": "Barbell Overhead Press", "sets": 3, "reps": 10,
                  "rest_seconds": 90},
                 {"exercise": "Triceps Press-down", "sets": 3, "reps": 12,
                  "rest_seconds": 60}]
        description: Optional note stored with the workout.
    """
    workout, summary, estimated = build_strength_workout(name, exercises, description)
    payload = workout.to_dict()

    result = await _call(lambda c: c.upload_workout(payload)) or {}
    workout_id = first_present(result, "workoutId", "id")
    if workout_id is None:
        return {
            "error": "Garmin accepted the request but returned no workout id.",
            "raw_response": str(result)[:300],
        }

    return {
        "workout_id": workout_id,
        "name": name,
        "sport": "strength_training",
        "estimated_duration": duration(estimated),
        "summary": summary,
        **_exercises_used(exercises),
        "note": (
            "The estimate is rough — a repetition is not a fixed length of time."
        ),
        "next_step": (
            "Call schedule_workout with this workout_id and a date to put it on "
            "the Garmin calendar so it reaches the watch."
        ),
    }


# After a move the user wants to see where things landed, and the card shows
# the whole week at once. Asked for once, at the end: a card per move is
# noise, and a card drawn alongside the last move can read the calendar
# before that move has landed.
# Said to the user, in these words, whenever a workout reaches the Garmin
# calendar (Nov 13): the watch picks it up at its next sync, not at once.
ON_WATCH = "Sent to your watch. It'll be there the next time your watch syncs with Garmin Connect."
ON_WATCH_NOTE = f'Tell the user, in these words: "{ON_WATCH}"'
# An Intervals.icu-only account's workout lands on their Intervals.icu calendar; Intervals.icu
# sends it on to the watch only where they have turned that on (COROS: the next 7 days or so).
ON_INTERVALS = ("It's on your Intervals.icu calendar. If Intervals.icu is set to send planned workouts to "
                "your watch, it'll be there after your watch's app next syncs.")
ON_INTERVALS_NOTE = (f'Tell the user, in these words: "{ON_INTERVALS}" If they ask how: in Intervals.icu, '
                     "Settings, then Connections, tick \"Upload planned workouts\" in their watch's box "
                     "(COROS, Garmin, Wahoo or Suunto).")


def _intervals_sent_note(state: dict[str, Any] | None, push_errors: list[str] | None) -> str:
    """What to tell an Intervals.icu-only account after a send: on the watch, or the one step missing.

    state is intervals.forwarding() from their settings (None when Daash can't read them: the
    general sentence). Intervals.icu's own error sending it on, when it says one, comes first."""
    if push_errors:
        return ("Tell the user it's on their Intervals.icu calendar, but Intervals.icu couldn't send it on to "
                f"their watch: \"{push_errors[0]}\". Suggest checking their watch's box in Intervals.icu, "
                "Settings, then Connections.")
    if state is None:
        return ON_INTERVALS_NOTE
    step = intervals_mod.forwarding_step(state)
    if step:
        return ("Tell the user it's on their Intervals.icu calendar but won't reach their watch yet, and the one "
                f"step to fix that, in these words: \"{step}\" Once they have, it reaches the watch at its next "
                "sync, with nothing to send again.")
    watch = state["sends"][0]
    return (f'Tell the user, in these words: "Sent to your Intervals.icu calendar. Intervals.icu passes it to '
            f'your {watch} watch, so it\'ll be there after the {watch} app next syncs."'
            + (" COROS takes about the next week of workouts, so one further out arrives nearer the day."
               if watch == "COROS" else ""))

AFTER_MOVE = (
    "Once every change the user asked for is made, call get_plan on its own "
    "so they see the week as it now stands: once, after the last change, "
    "not after each one. It is this answer's one card: no get_session card in it too. "
    "Say which sessions you changed; anything else you "
    "suggest isn't on their watch unless you change it too."
)
# No plan card on an Intervals.icu-only account yet, so no get_plan after a move there.
AFTER_MOVE_INTERVALS = ("Say which sessions you changed; anything else you suggest isn't on their calendar "
                        "unless you change it too.")


def _after_move() -> str:
    return AFTER_MOVE_INTERVALS if _on_intervals() else AFTER_MOVE


def _after_day(day: str) -> str:
    """After a workout goes on or comes off a day: that session's card when it replaced another, else the week's."""
    return (_show_session(day) if _replaced(day) else None) or _after_move()


@mcp.tool()
@tool_errors
async def schedule_workout(workout_id: int | str, date: str) -> dict[str, Any]:
    """Put an existing workout on a date in the Garmin calendar.

    Scheduling is what makes a workout sync to the watch.

    Args:
        workout_id: Id from create_workout or list_workouts.
        date: The day to schedule it on. YYYY-MM-DD, 'today', 'tomorrow', or an
            offset like '+3'.
    """
    try:
        workout_id = int(str(workout_id).strip())
    except ValueError:
        return {"error": f"workout_id must be numeric, got {workout_id!r}."}

    day = parse_date(date)

    async def this() -> list[Any]:
        return [_niggle_session(await _call(lambda c: c.get_workout_by_id(workout_id)) or {}, None, day)]

    held, niggle = await _niggle_gate(this)
    if held:
        return held
    result = await _call(lambda c: c.schedule_workout(workout_id, day)) or {}
    # Its sport from Garmin's answer, or a read of it already in hand: never
    # another request just to count it.
    _note_on_watch(workout_id, _sport_key(result.get("workout") if isinstance(result, dict) else None)
                   or _sport_key(session.peek(("workout", workout_id))))
    _keep_known(day)
    _put_on(day, workout_id)
    return {
        "workout_id": workout_id,
        "scheduled_for": day,
        "schedule_id": first_present(result, "workoutScheduleId", "id"),
        **niggle,
        "note": (await _intervals_send_note(result) if _on_intervals() else ON_WATCH_NOTE) + " " + _after_day(day),
    }


async def _intervals_send_note(result: Any) -> str:
    try:
        state = await _call(lambda c: c.forwarding())
    except Exception:  # noqa: BLE001 - the general sentence stands without it
        state = None
    errors = result.get("pushErrors") if isinstance(result, dict) else None
    return _intervals_sent_note(state, errors)


def _scheduled_in_month(calendar: Any) -> list[dict[str, Any]]:
    """The workout entries from a month of Garmin's calendar.

    The calendar carries races and other item types alongside workouts, and the
    payload has been seen both as a bare list and wrapped in calendarItems.
    """
    items = calendar if isinstance(calendar, list) else (calendar or {}).get(
        "calendarItems", []
    )
    return [i for i in items or [] if (i.get("itemType") or "workout") == "workout"]


@mcp.tool()
@tool_errors
async def unschedule_workout(
    date: str = "", schedule_id: int | str = 0, name: str = ""
) -> dict[str, Any]:
    """Take a workout off a day in the Garmin calendar.

    The workout itself is kept and can be scheduled again; delete_workout
    deletes it.

    Args:
        date: The day to clear. YYYY-MM-DD, 'today', 'tomorrow', or an offset
            like '+3'. If more than one workout sits on that day, they are
            listed back rather than guessed between.
        schedule_id: Remove one specific entry, from a previous listing or from
            what schedule_workout returned. Takes precedence over date.
        name: With date, on a day with two workouts: part of the one's name.
    """
    if schedule_id:
        try:
            schedule_id = int(str(schedule_id).strip())
        except ValueError:
            return {"error": f"schedule_id must be numeric, got {schedule_id!r}."}
        known = next(iter(_known_entries(schedule_id=schedule_id)), {})
        day = known.get("date") or ""
        try:
            await _call(lambda c: c.unschedule_workout(schedule_id))
        except GarminNotFound:
            if not tools_v2.on():
                raise
            # Already off: asked twice, or removed in the Garmin app. Done either way.
            return {"unscheduled": schedule_id, "already_off": True,
                    "note": "That entry was already off the calendar. Nothing else changed."}
        _took_off(day, known.get("workoutId"), known.get("title"))
        return {"unscheduled": schedule_id, "note": "The workout itself is kept. " + _after_day(day)}

    if not date:
        return {"error": "Give either a date or a schedule_id."}

    day = parse_date(date)
    year, month = day.split("-")[0], day.split("-")[1]
    calendar = await _call(lambda c: c.get_scheduled_workouts(int(year), int(month)))
    on_day = [i for i in _scheduled_in_month(calendar) if i.get("date") == day]

    if not on_day:
        return {"date": day, "unscheduled": None, "note": "Nothing was scheduled then."}

    if len(on_day) > 1 and name:
        wanted = str(name).strip().lower()
        named = [i for i in on_day if wanted in str(first_present(i, "title", "workoutName") or "").lower()]
        if len(named) == 1:
            on_day = named

    if len(on_day) > 1:
        # Two sessions on one day is normal enough (a double day). Picking one
        # would be a guess, and the wrong guess silently clears the wrong thing.
        candidates = [
            drop_empty({
                "schedule_id": first_present(i, "id", "workoutScheduleId"),
                "name": first_present(i, "title", "workoutName"),
                "workout_id": i.get("workoutId"),
            })
            for i in on_day
        ]
        if tools_v2.on():
            # Nov 26: as an error this was retried as it was, 41 times in ten days.
            return {
                "date": day, "unscheduled": None, "needs_choice": True, "candidates": candidates,
                "note": "More than one workout is on that day, so nothing was removed. Ask the user which "
                        "one, then call again with its schedule_id (or the date and its name).",
            }
        return {
            "date": day,
            "error": "More than one workout is scheduled that day. "
            "Call again with the schedule_id of the one to remove.",
            "candidates": [
                drop_empty(
                    {
                        "schedule_id": first_present(i, "id", "workoutScheduleId"),
                        "name": first_present(i, "title", "workoutName"),
                        "workout_id": i.get("workoutId"),
                    }
                )
                for i in on_day
            ],
        }

    entry = on_day[0]
    found = first_present(entry, "id", "workoutScheduleId")
    await _call(lambda c: c.unschedule_workout(found))
    _took_off(day, entry.get("workoutId"), first_present(entry, "title", "workoutName"))
    return {
        "date": day,
        "unscheduled": found,
        "name": first_present(entry, "title", "workoutName"),
        # What schedule_workout takes to put it back on another day, so a
        # move needs no read (and no card) to find it.
        "workout_id": entry.get("workoutId"),
        "note": "Off the calendar. The workout is kept and can be scheduled again. " + _after_day(day),
    }


# Dec 22: a chat moved a plan's sessions one call at a time, two calls a move: reshuffling a
# whole plan could take well over a hundred calls.
MOVES_AT_MOST = 100


def _move_text(item: dict[str, Any]) -> str:
    return str(first_present(item, "title", "workoutName") or "Workout")


@mcp.tool()
@tool_errors
async def move_workouts(changes: list[dict[str, Any]]) -> dict[str, Any]:
    """Move, swap, add or take off any number of calendar workouts in one call.

    Use this for two or more changes instead of a call for each. Everything is checked first:
    if one can't be found, nothing changes. The workouts themselves are kept.

    Args:
        changes: One object per change, dates as schedule_workout takes them:
            - move: {"date": the day it's on, "to": the new day}
            - take off: {"date": ...} with no "to"
            - put on: {"workout_id": ..., "to": ...} with no "date"
            On a day with two workouts add its "name", "workout_id" or "schedule_id".
            A swap is two moves.
    """
    if not isinstance(changes, list) or not changes:
        return {"error": "Give at least one change, such as {\"date\": \"2026-01-05\", \"to\": \"2026-01-07\"}."}
    if len(changes) > MOVES_AT_MOST:
        return {"error": f"That's {len(changes)} changes; {MOVES_AT_MOST} at most in one call. Nothing was changed."}

    problems: list[dict[str, Any]] = []
    asked: list[dict[str, Any]] = []
    for at, change in enumerate(changes, start=1):
        if not isinstance(change, dict):
            problems.append({"change": at, "problem": "Each change must be an object."})
            continue
        try:
            row = {
                "change": at,
                "day": parse_date(change["date"]) if change.get("date") else None,
                "to": parse_date(change["to"]) if change.get("to") else None,
                "name": str(change.get("name") or "").strip().lower(),
                **{k: int(str(change[k]).strip()) if change.get(k) else None for k in ("workout_id", "schedule_id")},
            }
        except DateError as exc:
            problems.append({"change": at, "problem": str(exc)})
            continue
        except ValueError:
            problems.append({"change": at, "problem": "workout_id and schedule_id must be numeric."})
            continue
        if not row["day"] and not (row["to"] and row["workout_id"] and not row["schedule_id"]):
            problems.append({"change": at, "problem": "Say which day it's on (date), or give workout_id and to "
                                                      "to put a saved workout on a day."})
            continue
        asked.append(row)
    if problems:
        return _nothing_moved(problems)

    months = sorted({(int(d[:4]), int(d[5:7])) for r in asked for d in (r["day"], r["to"]) if d})
    calendars = await _together([functools.partial(_call, lambda c, y=y, m=m: c.get_scheduled_workouts(y, m))
                                 for y, m in months])
    by_day: dict[str, dict[Any, dict[str, Any]]] = {}
    for calendar in calendars:
        if isinstance(calendar, BaseException):
            raise calendar
        for item in _scheduled_in_month(calendar):
            # A month's grid can carry its neighbours' days: each entry once.
            by_day.setdefault(str(item.get("date"))[:10], {})[first_present(item, "id", "workoutScheduleId")] = item

    def wanted(row: dict[str, Any], day: str) -> list[tuple[Any, dict[str, Any]]]:
        return [(sid, i) for sid, i in by_day.get(day, {}).items()
                if (not row["schedule_id"] or str(sid) == str(row["schedule_id"]))
                and (not row["workout_id"] or str(i.get("workoutId")) == str(row["workout_id"]))
                and row["name"] in _move_text(i).lower()]

    leaving: dict[Any, dict[str, Any]] = {}
    arriving: list[dict[str, Any]] = []
    already = 0
    for row in asked:
        if not row["day"]:
            arriving.append({"change": row["change"], "workout_id": row["workout_id"], "to": row["to"]})
            continue
        found = wanted(row, row["day"])
        if len(found) != 1:
            there = by_day.get(row["day"], {})
            if not found and row["to"] and (row["name"] or row["workout_id"]) \
                    and len(wanted({**row, "schedule_id": None}, row["to"])) == 1:
                already += 1  # the same call again: it has moved
                continue
            problems.append(drop_empty({
                "change": row["change"], "date": row["day"],
                "problem": ("More than one workout is on that day: say which." if len(found) > 1 else
                            "No workout there matches that." if there else "Nothing is scheduled then."),
                "candidates": [drop_empty({"name": _move_text(i), "schedule_id": sid, "workout_id": i.get("workoutId")})
                               for sid, i in there.items()] or None,
            }))
            continue
        sid, item = found[0]
        if sid in leaving:
            problems.append({"change": row["change"], "date": row["day"], "problem": "That workout is in here twice."})
            continue
        if row["to"] == row["day"]:
            already += 1
            continue
        if row["to"] and not item.get("workoutId"):
            problems.append({"change": row["change"], "date": row["day"],
                             "problem": "Garmin gives no workout for that entry, so it can't be moved here."})
            continue
        leaving[sid] = {"schedule_id": sid, "workout_id": item.get("workoutId"), "date": row["day"],
                        "name": _move_text(item), "sport": item.get("sportTypeKey") or _sport_key(item)}
        if row["to"]:
            arriving.append({"change": row["change"], "workout_id": item["workoutId"], "to": row["to"],
                             "name": _move_text(item), "sport": leaving[sid]["sport"]})

    # One workout can sit on many dates (a plan's Monday gym session). When one of its dates is
    # taken by another of its own, that date simply stays: written both ways, a calendar that
    # keeps one entry per workout and day (Intervals.icu) would lose it.
    placing: list[dict[str, Any]] = []
    for new in arriving:
        stays = next((sid for sid, old in leaving.items()
                      if str(old["workout_id"]) == str(new["workout_id"]) and old["date"] == new["to"]), None)
        if stays is not None:
            leaving.pop(stays)
            continue
        twice = any(str(p["workout_id"]) == str(new["workout_id"]) and p["to"] == new["to"] for p in placing)
        if twice or any(str(i.get("workoutId")) == str(new["workout_id"]) for i in by_day.get(new["to"], {}).values()):
            problems.append({"change": new["change"], "date": new["to"], "problem": "That workout is already on that day."})
            continue
        placing.append(new)
    if problems:
        return _nothing_moved(problems)

    async def going() -> list[Any]:
        moving = {str(o["workout_id"]) for o in leaving.values()}
        details = await _together([functools.partial(_call, lambda c, w=n["workout_id"]: c.get_workout_by_id(w)) for n in placing])
        return [_niggle_session(d if isinstance(d, dict) else {}, None, n["to"], moved=str(n["workout_id"]) in moving, name=n.get("name") or "", sport=n.get("sport"))
                for n, d in zip(placing, details)]

    # Only taking workouts off is always fine.
    held, niggle = await _niggle_gate(going) if placing else (None, {})
    if held:
        return held

    # Each new date goes on before the old one comes off, so a failure part way never loses a session.
    steps: list[tuple[dict[str, Any] | None, dict[str, Any] | None]] = []
    for new in placing:
        old = next((o for o in leaving.values() if str(o["workout_id"]) == str(new["workout_id"])), None)
        steps.append((new, leaving.pop(old["schedule_id"]) if old else None))
    steps.extend((None, old) for old in leaving.values())

    # Intervals.icu keeps a workout's dates on the workout itself, so its writes go one at a time.
    limiter = anyio.CapacityLimiter(1 if _on_intervals() else PLAN_WRITES_AT_ONCE)
    done: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    errors: list[BaseException] = []
    pushed: list[Any] = []

    async def take_off(sid: Any) -> None:
        try:
            await _call(lambda c: c.unschedule_workout(sid))
        except GarminNotFound:
            pass  # already off

    async def step(new: dict[str, Any] | None, old: dict[str, Any] | None) -> None:
        row = drop_empty({"name": (old or new or {}).get("name"), "workout_id": (new or old or {}).get("workout_id"),
                          "from": (old or {}).get("date"), "to": (new or {}).get("to")})
        placed: dict[str, Any] = {}
        async with limiter:
            try:
                if new:
                    placed = await _call(lambda c: c.schedule_workout(new["workout_id"], new["to"])) or {}
                    pushed.append(placed)
                    row["schedule_id"] = first_present(placed, "workoutScheduleId", "id")
                if old:
                    await take_off(old["schedule_id"])
                    if new:
                        await plan_history.let_go(old["schedule_id"], old["date"], clock.today())
            except Exception as exc:  # noqa: BLE001 - reported once every change has finished
                errors.append(exc)
                row["problem"] = f"{type(exc).__name__}: {exc}"
                if new and placed:
                    # On the new day but still on the old one: put it back as it was.
                    try:
                        await take_off(row.pop("schedule_id"))
                    except Exception:  # noqa: BLE001
                        row["on_both_days"] = True
                failed.append(row)
                return
        if old:
            _took_off(old["date"], old["workout_id"], old["name"])
        if new:
            _put_on(new["to"], new["workout_id"])
            _note_on_watch(new["workout_id"], new.get("sport") or _sport_key(placed.get("workout"))
                           or _sport_key(session.peek(("workout", new["workout_id"]))))
        done.append(row)

    async with anyio.create_task_group() as group:
        for new, old in steps:
            group.start_soon(step, new, old)

    if errors and not done and not any(r.get("on_both_days") for r in failed):
        signed_out = next((e for e in errors if isinstance(e, GarminError) and not isinstance(e, GarminNotFound)), None)
        if signed_out:
            raise signed_out
    when = lambda r: (r.get("to") or r.get("from") or "", r.get("name") or "")  # noqa: E731
    done.sort(key=when)
    failed.sort(key=when)
    landed = [r for r in done if r.get("to")]
    note = ""
    if landed:
        note = (await _intervals_send_note(next((p for p in pushed if isinstance(p, dict) and p.get("pushErrors")), pushed[0]))
                if _on_intervals() else ON_WATCH_NOTE) + " "
    answer = drop_empty({
        **niggle, "changed": len(done), "changes": done, "already_done": already or None,
        "first_day": min((r["to"] for r in landed), default=None),
        "failed": failed or None,
        "note": note + _after_move(),
    })
    if failed:
        both = [r for r in failed if r.get("on_both_days")]
        answer["error"] = (
            f"{len(failed)} of {len(steps)} changes didn't go through, first {failed[0].get('from') or failed[0].get('to')}: "
            f"{failed[0]['problem']}. "
            + (f"{len(both)} of them are now on both days. " if both else "Those are still where they were. ")
            + "The rest are done: call again with only the failed ones.")
    return answer


def _nothing_moved(problems: list[dict[str, Any]]) -> dict[str, Any]:
    problems = sorted(problems, key=lambda p: p["change"])
    first = problems[0]
    return {"error": f"Nothing was changed. Change {first['change']} can't be made: {first['problem']}",
            "problems": problems[:60]}


@mcp.tool()
@tool_errors
async def delete_workout(workout_id: int | str, confirm: str = "") -> dict[str, Any]:
    """Delete a workout from the Garmin account. Permanent.

    Not for changing, renaming or re-uploading a session: update_workout does
    that in place and keeps its history. The first call never deletes. It
    returns the workout's name, and only a second call passing that name as
    `confirm` goes through. Let the person answer before confirming.

    Recorded activities can't be deleted here.

    Args:
        workout_id: Id from list_workouts or create_workout.
        confirm: The workout's exact name, which the first call returns.
    """
    try:
        workout_id = int(str(workout_id).strip())
    except ValueError:
        return {"error": f"workout_id must be numeric, got {workout_id!r}."}

    detail = await _call(lambda c: c.get_workout_by_id(workout_id)) or {}
    name = first_present(detail, "workoutName", "name")
    if not name:
        return {"error": f"No workout {workout_id} in this account."}

    on_days = _known_entries(workout_id=workout_id)
    # Compared loosely so a retyped name is not rejected over spacing or case,
    # but it still has to be *this* workout's name — which means it has been
    # read back and seen before anything is destroyed.
    if " ".join(str(confirm).split()).casefold() != " ".join(name.split()).casefold():
        for item in on_days:
            _keep_known(item["date"], [item])
        return {
            "workout_id": workout_id,
            "name": name,
            "sport": (detail.get("sportType") or {}).get("sportTypeKey"),
            "confirmation_required": True,
            "note": (
                f"Nothing has been deleted. Check with the person first, then "
                f"call delete_workout again with confirm={name!r} to remove it. "
                f"This cannot be undone. To change or rename it, or move it to a "
                f"new block, use update_workout instead: deleting loses its history."
            ),
        }

    await _keep_history(workout_id, detail)
    await _call(lambda c: c.delete_workout(workout_id))
    for item in on_days:
        _took_off(item["date"], workout_id, name)
    return {"deleted": workout_id, "name": name, "note": "Permanently removed."}


async def _keep_history(workout_id: int, detail: Mapping[str, Any]) -> None:
    """Before a workout is deleted, its days gone by are kept as planned, for someone whose plan
    hasn't been read since. One read of the last two weeks, at most once a day; never stops the delete."""
    try:
        today = clock.today()
        if await plan_history.up_to_date(today):
            return
        items = plan_history.merge(await _plan_calendar(today - timedelta(weeks=2), today), await plan_history.rows(), today)
        await plan_history.take(items, today, metres={workout_id: training_plan.planned_metres(detail)},
                                seconds={workout_id: float(detail.get("estimatedDurationInSecs") or 0)})
    except Exception:  # noqa: BLE001 - the person asked for the delete
        log.warning("couldn't keep plan history before a delete", exc_info=True)


@_app_tool(PLAN_VIEW)
@tool_errors
async def get_progress(weeks: int = 6) -> dict[str, Any]:
    """Which planned sessions actually got done, week by week.

    Answers "am I keeping up" rather than "what did I run". A session counts if
    it happened within a day either side of its scheduled day and ran at least
    roughly as long as planned — people move sessions around, and a week where
    everything got done on shifted days is a good week, not a failed one.

    Each completed session carries a plain-English reason. Read those back when
    something looks wrong: a mismatch is visible there rather than hidden.

    Effort is not judged here. This says whether a session happened; whether it
    was run at the right intensity is yours to assess from get_activity_details.

    Args:
        weeks: How many weeks back to report, including this one (1-12).
    """
    weeks = max(1, min(int(weeks or 6), 12))

    data = await anyio.to_thread.run_sync(plan.collect, _run)
    # Days gone by as they were planned, like get_plan's.
    first = data["start"].isoformat()
    kept = [r for r in await plan_history.rows() if r["date"] >= first]
    data["planned"] = plan_history.merge(data["planned"], kept, data["today"])
    planned, actual = progress.from_collected(data)
    result = progress.match(planned, actual, data["today"])

    weekly = progress.by_week(result, data["today"], weeks)
    earliest = weekly[0]["week_of"] if weekly else None
    # collect() reaches further back than the report does, so trim rather than
    # showing sessions from outside the window the caller asked for.
    in_window = lambda rows: [r for r in rows if not earliest or r["date"] >= earliest]

    done, missed = in_window(result.done), in_window(result.missed)
    return {
        "weeks": weekly,
        "completed": len(done),
        "planned": len(done) + len(missed),
        "sessions": done,
        "missed": missed,
        "unplanned": in_window(result.extra),
        "upcoming": result.upcoming,
    }


# --------------------------------------------------------------------------
# Profile and personal records
# --------------------------------------------------------------------------

# Garmin identifies personal records by a numeric type. Only the running ones
# are labelled here; anything else is passed through with its raw id rather
# than guessed at.
RUNNING_RECORDS = {
    1: ("fastest_1k", "time"),
    2: ("fastest_1_mile", "time"),
    3: ("fastest_5k", "time"),
    4: ("fastest_10k", "time"),
    5: ("fastest_half_marathon", "time"),
    6: ("fastest_marathon", "time"),
    7: ("longest_run", "distance"),
}


@mcp.tool()
@tool_errors
async def get_profile() -> dict[str, Any]:
    """Fitness profile: VO2 max and personal records.

    Use this instead of asking the user for their PBs. Note that Garmin only
    knows records it has recorded itself — a race run without the watch, or
    before they owned it, will be missing.
    """
    warnings: list[str] = []

    async def _optional(label: str, fn: Callable[[Any], Any]) -> Any:
        try:
            return await _call(fn)
        except GarminError:
            raise
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"{label} unavailable ({type(exc).__name__})")
            return None

    today = parse_date("today")
    metrics = await _optional("vo2 max", lambda c: c.get_max_metrics(today))
    records = await _optional("personal records", lambda c: c.get_personal_record())

    vo2, fitness_age = None, None
    if isinstance(metrics, list) and metrics:
        generic = (metrics[0] or {}).get("generic") or {}
        vo2 = generic.get("vo2MaxPreciseValue") or generic.get("vo2MaxValue")
        fitness_age = generic.get("fitnessAge")

    running: dict[str, Any] = {}
    other: list[dict[str, Any]] = []
    for record in records or []:
        type_id = record.get("typeId")
        value = record.get("value")
        if value is None:
            continue
        known = RUNNING_RECORDS.get(type_id)
        if known and record.get("activityType") == "running":
            key, kind = known
            # A best over a race distance set in the last few days: a win, for support.py.
            if type_id in (3, 4, 5, 6) and _recent(first_present(record, "prStartTimeGmt", "prStartTimeLocal")):
                _note_win("pb")
            running[key] = (
                duration(value) if kind == "time" else f"{km(value)} km"
            )
        else:
            other.append(
                drop_empty(
                    {
                        "type_id": type_id,
                        "activity_type": record.get("activityType"),
                        "value": rounded(value, 1),
                    }
                )
            )

    return drop_empty(
        {
            "vo2max": rounded(vo2, 1),
            "fitness_age": fitness_age,
            "running_records": running or None,
            "other_records": other or None,
            "note": (
                "Personal records only cover activities recorded on the watch. "
                "Garmin's heart-rate zones depend on a max heart rate the user "
                "sets in their profile, which is often an age-based estimate — "
                "ask them to confirm it before leaning on zone percentages."
            ),
            "warnings": warnings or None,
        }
    )


# --------------------------------------------------------------------------
# Training plans
# --------------------------------------------------------------------------

# How far the calendar is read to find a plan. Plans are capped at 30 weeks
# ahead when created, so this always covers one that is still running.
# Back, it reaches as far as the longest plan Daash makes (plan_builder.MAX_WEEKS, 26), so a plan's
# first session is always inside the read and "week 20 of 25" counts from the plan's real week 1,
# whatever week it is now. A plan longer than that (one made elsewhere) is counted from the first
# week read. The read is the calendar's months only: they are kept, and nothing else grows with it.
PLAN_SCAN_BACK = timedelta(weeks=plan_builder.MAX_WEEKS)
PLAN_SCAN_AHEAD = timedelta(weeks=training_plan.MAX_WEEKS_AHEAD + 1)
# Past sessions whose planned length is looked up for matching; beyond this a
# session counts on existence alone, which is the matcher's fallback anyway.
PLAN_LOOKUPS = 40
# A plan's workouts, once read, are kept this long, so each look at a long
# plan reads PLAN_LOOKUPS more and the whole block fills in over a few: on
# Oct 30 a 132-session block showed only its first six weeks' distances.
# Anything that writes to Garmin drops them all.
PLAN_WORKOUT_MEMORY = 6 * 3600
# Weeks of running shown before this one when no block is running.
HISTORY_WEEKS = 4


async def _plan_calendar(start: date_cls, end: date_cls, saved: bool = False) -> list[dict[str, Any]]:
    return training_plan.calendar_items(await _calendar_months(start, end, **({"saved": True} if saved else {})))


async def _plan_events(today: date_cls, saved: bool = False) -> list[dict[str, Any]]:
    """The races people add as events in Garmin Connect, drawn with the plan's
    own (Nov 1). The months are the ones the plan scan just read, so this asks
    Garmin for nothing new; if they can't be read the card goes without."""
    try:
        months = await _calendar_months(today - PLAN_SCAN_BACK, today + PLAN_SCAN_AHEAD,
                                        **({"saved": True} if saved else {}))
    except Exception:  # noqa: BLE001 - the card stands without them
        log.debug("could not read calendar events", exc_info=True)
        return []
    return training_plan.calendar_events(
        months, today - PLAN_SCAN_BACK, today + timedelta(weeks=training_plan.RACE_WEEKS_AHEAD))


# One read of a piece of someone's activities at a time (Dec 22): a chat comparing five runs asks for
# them together, and each review, and the plan it reads, wanted the same half year. The first asks
# Garmin; the rest wait for it, then find it kept.
_PIECE_LOCKS: "weakref.WeakValueDictionary[Any, anyio.Lock]" = weakref.WeakValueDictionary()


async def _activities_piece(start: date_cls, end: date_cls) -> Any:
    a, b = start.isoformat(), end.isoformat()
    key = (session_mod.current_session().owner, a, b)
    lock = _PIECE_LOCKS.get(key)
    if lock is None:
        lock = _PIECE_LOCKS[key] = anyio.Lock()
    async with lock:
        return await _call(lambda c: c.get_activities_by_date(a, b))


async def _activities_from(since: date_cls, today: date_cls) -> list[dict[str, Any]]:
    """Every activity from a day to today, newest first, read in pieces at once.

    Garmin gives a list 20 at a time, one page after another, so one long list
    is the slowest way to ask. The last week or two is a list of its own, always
    current; the weeks before it are asked for in fixed four-week pieces, which
    garmin_cache keeps for a week. Garmin's official API reads from the store,
    so it is asked once.
    """
    if not _saves():
        return await _call(lambda c: c.get_activities_by_date(since.isoformat(), today.isoformat())) or []
    recent = max(since, training_plan.monday_of(today) - timedelta(weeks=1))
    pieces = [(recent, today)]
    # Four-week blocks counted from a fixed Monday, so a block keeps its dates from one week to the next.
    end = recent - timedelta(days=1)
    while end >= since:
        start = end - timedelta(days=(end - ACTIVITY_BLOCKS_FROM).days % 28)
        pieces.append((start, end))
        end = start - timedelta(days=1)
    answers = await _together([functools.partial(_activities_piece, a, b) for a, b in pieces])
    found: list[dict[str, Any]] = []
    for answer in answers:
        if isinstance(answer, Exception):
            raise answer
        found.extend(answer or [])
    return [a for a in found if str(a.get("startTimeLocal") or "9999")[:10] >= since.isoformat()]


ACTIVITY_BLOCKS_FROM = date_cls(2024, 1, 1)


async def _calendar_months(start: date_cls, end: date_cls, saved: bool = False) -> list[Any]:
    """The calendar's months. saved: months other than this one and the next may
    come from the saved copy, and are read again behind the answer. A pull reads
    the months of the week on screen first too."""
    # Every month at once: a plan scan reads a dozen, which one after another
    # was most of the card's wait.
    months = training_plan.months_between(start, end)
    reads = []
    on_screen = {(d.year, d.month) for d in _pulled_week() or ()}
    for year, month in months:
        key = ("calendar", year, month)
        memory = CALENDAR_MEMORY if (year, month) in on_screen else _calendar_memory(year, month)
        reads.append((key, garmin_cache.SAVED_S if saved and memory != CALENDAR_MEMORY else memory,
                      lambda c, y=year, m=month: c.get_scheduled_workouts(y, m)))
    answers = await _together([functools.partial(_read, *read) for read in reads])
    if saved:
        for key, ttl, fn in reads:
            if ttl == garmin_cache.SAVED_S:
                session.refresh_later(key, SAVED_REFRESH, fn)
    payloads = []
    missed: Exception | None = None
    for (year, month), answer in zip(months, answers):
        if isinstance(answer, (GarminError, providers.NotSupported)):
            raise answer  # NotSupported: a Suunto-only account has no calendar Daash can read
        if isinstance(answer, Exception):
            # One missing month should not hide the plan.
            log.debug("calendar %s-%s unavailable (%s)", year, month, type(answer).__name__)
            missed = answer
            continue
        payloads.append(answer)
    if missed is not None and not payloads:
        # Not one month read (Garmin rate-limiting, say) is Garmin not answering, not an empty
        # calendar: read as empty, a runner mid-plan was shown "No plan yet" (Dec 9).
        raise GarminError(
            "Could not read the Garmin calendar just now "
            f"({type(missed).__name__}). Try again shortly."
        ) from missed
    return payloads


def _is_run_sport(sport: Any) -> bool:
    return str(sport or "running").lower().replace("_", " ").split(" ")[0] in ("running", "run", "trail", "track", "treadmill")


def _plan_question(ask: str, code: str) -> dict[str, Any]:
    """create_plan stopping to ask (Nov 26, tools-v2): nothing was written, and
    that's a question for the user, not a failure to retry."""
    return {"label": code, "created": None, "needs_answer": True, "question": ask,
            "note": "Nothing was written. Ask the user, then call create_plan again with their answer."}


# Sessions written to Garmin at once by create_plan (Nov 26, tools-v2). It
# wrote them one after another: a 40-session plan was 80 calls in a row, 7 s
# at the median and 24 s at p90. Garmin's own limits and the pool (gate.py)
# still apply; four keeps one plan from taking the pool over.
PLAN_WRITES_AT_ONCE = 4


async def _write_sessions(prepared: list[dict[str, Any]], created: list[dict[str, Any]],
                          written: dict[Any, dict[str, Any]], code: str) -> dict[str, Any] | None:
    """Upload each distinct workout once, then schedule every date, four at a time.

    Fills created (in date order) and written; returns create_plan's error
    answer if a write failed, after every other write has finished.
    """
    limiter = anyio.CapacityLimiter(PLAN_WRITES_AT_ONCE)
    report = plan_progress.get()
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in prepared:
        payload = item["workout"].to_dict()
        groups.setdefault(json.dumps(payload, sort_keys=True, default=str), []).append(item)
    ids: dict[str, Any] = {}
    failures: list[tuple[str, str, BaseException]] = []

    async def upload(key: str) -> None:
        payload = groups[key][0]["workout"].to_dict()
        async with limiter:
            try:
                uploaded = await _call(lambda c, p=payload: c.upload_workout(p)) or {}
                workout_id = first_present(uploaded, "workoutId", "id")
                if workout_id is None:
                    raise RuntimeError("Garmin returned no workout id")
            except Exception as exc:  # noqa: BLE001 - reported once every write has finished
                first = groups[key][0]
                failures.append((first["date"].isoformat(), first["name"], exc))
                return
        ids[key] = workout_id
        written[workout_id] = {**payload, **(uploaded if isinstance(uploaded, dict) else {})}

    done: list[dict[str, Any]] = []

    async def schedule(item: dict[str, Any], workout_id: Any) -> None:
        async with limiter:
            try:
                scheduled = await _call(
                    lambda c, w=workout_id, d=item["date"].isoformat(): c.schedule_workout(w, d)) or {}
            except Exception as exc:  # noqa: BLE001
                failures.append((item["date"].isoformat(), item["name"], exc))
                return
        _note_on_watch(workout_id, _sport_key(item["workout"].to_dict()))
        done.append(drop_empty({
            "date": item["date"].isoformat(), "name": item["name"], "workout_id": workout_id,
            "schedule_id": first_present(scheduled, "workoutScheduleId", "id"),
            "estimated": duration(item["estimated"]),
        }))
        if report:
            report(sorted(done, key=lambda r: r["date"]), len(prepared))

    async with anyio.create_task_group() as group:
        for key in groups:
            group.start_soon(upload, key)
    async with anyio.create_task_group() as group:
        for key, items in groups.items():
            if key in ids:
                for item in items:
                    group.start_soon(schedule, item, ids[key])
    created.extend(sorted(done, key=lambda r: r["date"]))
    if not failures:
        return None
    auth = next((exc for _, _, exc in failures if isinstance(exc, GarminError)
                 and not isinstance(exc, GarminNotFound)), None)
    if auth is not None and not created:
        raise auth
    failures.sort(key=lambda f: f[0])
    day, name, exc = failures[0]
    return {
        "error": (
            f"{len(prepared) - len(created)} of {len(prepared)} sessions didn't go on, first {day} ({name}): "
            f"{type(exc).__name__}: {exc}. The rest are created and scheduled; call create_plan again with "
            "the same label and only the missing sessions, or remove_plan to start again."
        ),
        "label": code,
        "created": created,
        "not_created": len(prepared) - len(created),
        "missing": [{"date": d, "name": n} for d, n, _ in failures][:60],
    }


def _stops_short(milestones: Any, last: date_cls) -> str | None:
    """A note for the model when the plan's goal falls 2 or more weeks after its last session, or None."""
    try:
        marks = [m for m in training_plan.check_milestones(milestones) if m.get("date")]
    except training_plan.PlanError:
        return None
    goal = next((m for m in marks if m.get("tier") == "goal"), None) or max(marks, key=lambda m: m["date"], default=None)
    if not goal:
        return None
    gap = (plan.monday_of(date_cls.fromisoformat(goal["date"])) - plan.monday_of(last)).days // 7
    if gap < 2:
        return None
    return (f"The plan's last session is {gap} weeks before {goal['label']} ({goal['date']}), so the app shows the "
            f"plan ending then, with {goal['label']} after it. Tell the user in a line, and offer to add the "
            "missing weeks.")


def _running_clash(existing: dict[str, list[dict[str, Any]]], sessions: Any,
                   first: Any = None, last: Any = None) -> str | None:
    """Why a new plan with runs can't go on days another running plan already has, or None.

    The calendar comes by whole months, so only the other plan's runs between
    the new plan's first and last day count.
    """
    new_runs = any(isinstance(s, dict) and not s.get("exercises") and _is_run_sport(s.get("sport"))
                   for s in sessions or [])
    if not new_runs:
        return None
    lo, hi = (str(first)[:10] if first else ""), (str(last)[:10] if last else "9999")
    for other, items in sorted(existing.items()):
        runs = [i for i in items if _is_run_sport(i.get("sportTypeKey"))
                and lo <= str(i.get("date") or "")[:10] <= hi]
        if runs:
            days = sorted(str(i.get("date") or "")[:10] for i in runs if i.get("date"))
            span = f" (its runs from {days[0]} to {days[-1]})" if days else ""
            return (f"The calendar already has running plan {other} in these weeks{span}. Two running "
                    "plans on the same weeks put two runs on a day. Ask the user whether to replace it "
                    f"(remove_plan {other}, then this), start this plan after it ends, or change "
                    "sessions in it instead (update_workout, schedule_workout). Never put both on "
                    "the calendar under another label.")
    return None


def _doubled_runs(calendar: list[dict[str, Any]], sessions: Any, code: str) -> list[dict[str, Any]]:
    """Runs already on the calendar, on days the new plan has a run, that aren't this plan's own."""
    run_days = {str(s.get("date") or "")[:10] for s in sessions or []
                if isinstance(s, dict) and not s.get("exercises") and _is_run_sport(s.get("sport"))}
    doubled = []
    for item in calendar:
        day = str(item.get("date") or "")[:10]
        title = item.get("title") or item.get("workoutName") or ""
        schedule_id = first_present(item, "id", "workoutScheduleId")
        if (day in run_days and schedule_id and _is_run_sport(item.get("sportTypeKey"))
                and training_plan.label_of(title) != code):
            doubled.append({"date": day, "name": training_plan.strip_tag(title).strip() or "Workout",
                            "schedule_id": schedule_id})
    return sorted(doubled, key=lambda i: i["date"])


# The app's plan builder watches a plan go onto the calendar session by session,
# and after Garmin turns one away part way, sends the rest under the same code.
plan_progress: ContextVar["Callable[[list[dict[str, Any]], int], None] | None"] = ContextVar(
    "daash_plan_progress", default=None)
plan_resume: ContextVar[bool] = ContextVar("daash_plan_resume", default=False)
# Replacing a plan from next Monday: remove_plan keeps the rest of this week.
plan_remove_from: ContextVar["date_cls | None"] = ContextVar("daash_plan_remove_from", default=None)


@_app_tool(PLAN_VIEW)
@tool_errors
async def create_plan(
    goal: str,
    sessions: list[dict[str, Any]],
    label: str | None = None,
    name: str | None = None,
    method: str | None = None,
    milestones: list[dict[str, Any]] | None = None,
    existing: str = "",
) -> dict[str, Any]:
    """Create a whole training block at once: every session built and put on its date.

    You design the plan from the user's goal, fitness (get_fitness),
    readiness, history and a methodology; this builds and schedules every
    session. Get the user's agreement first: it writes to their calendar. It answers with the block
    as a card, as get_plan does, so no other call is needed.

    Each workout name ends in a plan code, "Threshold 5x1k · HM", which is
    how get_plan finds the block. A new block needs its own code; later
    weeks of the same block reuse its code. Don't delete and re-create
    sessions to change them (update_workout). Every session is checked
    first, so a mistake leaves no half plan.

    Args:
        goal: What the block is for, e.g. "Half marathon, 1:40, 15 November".
        sessions: One per session, any order: "date" (YYYY-MM-DD, today to
            30 weeks out), "name" (short, as on the watch: "Long run 18k"),
            "steps" (as for create_workout), and optional "sport" (running by
            default; "cycling", "swimming" or "strength" too, for triathlon
            or gym days), "description", "pool_length_meters" for a swim (25
            by default) and "phase": one short word ("Base", "Build",
            "Peak", "Taper"), the same for every session in it; the card
            bands the weeks by it. A strength session has "exercises" (as
            for create_strength_workout: name the equipment for split squats,
            reverse lunges, hip thrusts), not "steps"; "optional": true if
            skipping it isn't missing it. Rest days are days with no
            session. At most 170.
        label: 2 or 3 letters or digits for the plan code, which ends
            every workout name: "HM", "10K", "B1" for a base block.
            From the goal when omitted.
        name: A short name for the block, as the card's title: "Base block",
            "Marathon build". Two or three words.
        method: The methodology in a few words, shown under the name:
            "Norwegian singles", "80/20".
        milestones: Up to 4 points on the way to the goal, drawn as a
            timeline: {"label": "Half check", "date": "2026-11-29", "target":
            "1:22"}, date and target optional, and "tier": goal, key, tune or
            other. The goal race is usually last. A date that isn't a race (a
            wedding, a holiday, a trip) is tier "event", labelled
            as the user says it ("Wedding"), with no target: the plan counts
            down to it but never calls it a race or race day, and has no taper
            unless the user wants one. Plan sessions up to it, not weeks short.
        existing: If told runs are already on those days, ask the user:
            "replace" unschedules them, "keep" leaves both.
    """
    today = clock.today()
    v2 = tools_v2.on()
    if v2:
        sessions = [training_plan.common_session_keys(s, today) for s in sessions or []]
    sessions = [
        {**s, "steps": await _in_zones(s.get("steps"), s.get("sport"))} if isinstance(s, dict) and s.get("steps") else s
        for s in sessions or []
    ]
    ftp = await _ftp_for(*[s.get("steps") for s in sessions or [] if isinstance(s, dict)])
    code, prepared = training_plan.prepare(
        goal, sessions, label, today, name=name, method=method, milestones=milestones, ftp=ftp,
    )
    first, last = prepared[0]["date"], prepared[-1]["date"]
    held, niggle = await _niggle_gate(lambda: [_niggle_session(p["workout"], p["estimated"], p["date"], name=p["name"]) for p in prepared])
    if held:
        return held
    # Notes on the plan's shape, for whoever is trying them; the plan is
    # written whatever they say.
    checked = await _plan_checks(prepared, goal, method, milestones, today) if preview.enabled() else None

    calendar = await _plan_calendar(first, last)
    choice = existing  # the user's answer about runs from elsewhere; the name is reused below
    existing = training_plan.plans_in(calendar)
    if code in existing and not plan_resume.get():
        ask = (f"Plan code {code} is already on the calendar between "
               f"{first.isoformat()} and {last.isoformat()}. Same block: change its sessions with "
               "update_workout, and add later weeks by sending only the new dates with this code. New "
               "block: give it its own code. Don't delete and re-upload sessions. To swap the whole plan, "
               "ask the user whether to replace it (remove_plan, then this) or start this plan after it ends.")
        return _plan_question(ask, code) if v2 else {"error": ask}
    # Two running plans over the same weeks put two runs on a day, both on the
    # watch, and the cards add them together (Nov 11: with the app's plan
    # builder open to everyone, a plan built there and then another asked for
    # in a chat). A strength or cycling plan alongside a running one is fine.
    clash = _running_clash(existing, sessions, first, last) if existing else None
    if clash:
        return _plan_question(clash, code) if v2 else {"error": clash}
    # Runs from anywhere else on the plan's run days: Garmin Coach, another
    # app, single workouts. Nov 18: a plan went on top of someone's old one
    # and their assistant then cleared 30-odd doubled days one at a time.
    doubled = _doubled_runs(calendar, sessions, code)
    if doubled and choice not in ("replace", "keep"):
        ask = (f"{len(doubled)} of this plan's run days have another run already on the calendar "
               f"(first {doubled[0]['date']}, {doubled[0]['name']}). Both would go to the watch. "
               "Ask the user whether to take those off the calendar first (existing=\"replace\": "
               "they stay in their workout library) or keep both (existing=\"keep\").")
        if v2:
            return {**_plan_question(ask, code), "already_scheduled": doubled[:60]}
        return {"error": ask, "already_scheduled": doubled[:60]}
    cleared: list[dict[str, Any]] = []
    if doubled and choice == "replace":
        for item in doubled:
            try:
                await _call(lambda c, s=item["schedule_id"]: c.unschedule_workout(s))
            except GarminError:
                raise
            except Exception as exc:  # noqa: BLE001
                return {"error": (f"Stopped taking runs off the calendar at {item['date']} "
                                  f"({type(exc).__name__}: {exc}). Nothing of the new plan was written."),
                        "taken_off": cleared}
            cleared.append({"date": item["date"], "name": item["name"]})
        session.forget()

    created: list[dict[str, Any]] = []
    written: dict[Any, dict[str, Any]] = {}
    if v2:
        stopped = await _write_sessions(prepared, created, written, code)
        if stopped:
            return stopped
    # The same session again (the Monday gym session, the Friday club run)
    # is one workout scheduled on each date, not a copy per week: fewer
    # workouts in the library and on the watch.
    uploaded_as: dict[str, Any] = {}
    for item in ([] if v2 else prepared):
        payload = item["workout"].to_dict()
        same = json.dumps(payload, sort_keys=True, default=str)
        try:
            workout_id = uploaded_as.get(same)
            if workout_id is None:
                uploaded = await _call(lambda c, p=payload: c.upload_workout(p)) or {}
                workout_id = first_present(uploaded, "workoutId", "id")
                if workout_id is None:
                    raise RuntimeError("Garmin returned no workout id")
                uploaded_as[same] = workout_id
                written[workout_id] = {**payload, **(uploaded if isinstance(uploaded, dict) else {})}
            scheduled = await _call(
                lambda c, w=workout_id, d=item["date"].isoformat(): c.schedule_workout(w, d)
            ) or {}
        except GarminError:
            raise
        except Exception as exc:  # noqa: BLE001
            return {
                "error": (
                    f"Stopped at {item['date'].isoformat()} ({item['name']}): "
                    f"{type(exc).__name__}: {exc}. The sessions before it were "
                    "created and scheduled; retry the remaining ones with the same "
                    "label, or remove_plan to start again."
                ),
                "label": code,
                "created": created,
                "not_created": len(prepared) - len(created),
            }
        _note_on_watch(workout_id, _sport_key(payload))
        created.append(
            drop_empty(
                {
                    "date": item["date"].isoformat(),
                    "name": item["name"],
                    "workout_id": workout_id,
                    "schedule_id": first_present(scheduled, "workoutScheduleId", "id"),
                    "estimated": duration(item["estimated"]),
                }
            )
        )
        report = plan_progress.get()
        if report:
            report(created, len(prepared))

    used = _exercises_used([e for s in sessions if isinstance(s, dict) and isinstance(s.get("exercises"), list)
                            for e in s["exercises"]])
    weeks = (plan.monday_of(last) - plan.monday_of(first)).days // 7 + 1
    # The plan's goal more than a week past its last session (Dec 17: an 8-week plan for a wedding 3 weeks
    # later read as 8 weeks in the chat and 11 in the app). Said to the model, so the chat says so too.
    stops_short = _stops_short(milestones, last)
    summary = {
        **niggle,
        "label": code,
        "goal": goal.strip(),
        **training_plan.block_from_description(prepared[0]["workout"].description),
        "starts": first.isoformat(),
        "ends": last.isoformat(),
        "weeks": weeks,
        "sessions_created": len(created),
        "first_sessions": created[:7],
        **({"taken_off": cleared} if cleared else {}),
        **({"stops_short": stops_short} if stops_short else {}),
        "next_step": (
            f"Every session is on the Garmin calendar. Call get_plan with label {code} to show the user "
            f"the new block as a card, and end with: \"{ON_WATCH}\""
        ),
        **used,
        **(checked or {}),
    }
    # Answer with the block as get_plan draws it, so the card shows the new
    # plan whether or not the model asks for it: told to, it sometimes
    # didn't. The calendar read above, before anything was created, is stale
    # now. If the read fails the plan still exists, so the summary stands,
    # and the card fetches the plan itself.
    session.forget()
    # The card reads each session's workout for its shape and effort. They
    # were written a moment ago, so what was sent stands in for that read:
    # a block of 30 sessions is 30 fewer round trips to Garmin before the
    # card shows. The calendar is read again, for the new schedule entries.
    for workout_id, detail in written.items():
        session.remember(("workout", workout_id), detail)
    try:
        card = await get_plan.__wrapped__(label=code)
    except GarminError:
        card = None
    except Exception:  # noqa: BLE001 - the plan is made; showing it is a bonus
        log.warning("create_plan: reading the new plan back failed", exc_info=True)
        card = None
    if isinstance(card, dict) and "error" not in card and isinstance(card.get("weeks"), list):
        # The plan as written, with the history before it, rather than the
        # calendar read back from today.
        card = {k: v for k, v in card.items() if k not in ("checks", "about_checks")}
        return {
            **card,
            **niggle,
            "created": {
                "sessions_created": len(created),
                "weeks": weeks,
                "first_sessions": created[:7],
                **({"taken_off": cleared} if cleared else {}),
            },
            **({"stops_short": stops_short} if stops_short else {}),
            "next_step": (
                "Every session is on the Garmin calendar. The user sees the new block as a card above: "
                f"sum it up in a sentence or two, and end with: \"{ON_WATCH}\""
            ),
            **used,
            **(checked or {}),
        }
    return summary


async def _plan_checks(prepared: list[dict[str, Any]], goal: str, method: str | None,
                       milestones: Any, today: date_cls, *, weekly_km: float | None = None,
                       longest_km: float | None = None) -> dict[str, Any] | None:
    """The plan checker's notes on a plan about to be written, as answer
    fields, with the last 4 weeks' running to start from. When Garmin hasn't
    enough of it, the shape is still checked and not_checked says what wasn't.
    None if the notes can't be worked out: a plan is never held up by them."""
    try:
        monday = training_plan.monday_of(today)
        activities: list[dict[str, Any]] | None = None
        if not weekly_km:
            try:
                activities = await _call(lambda c: c.get_activities_by_date(
                    (monday - timedelta(weeks=training_plan.LOG_WEEKS)).isoformat(), today.isoformat())) or []
            except Exception:  # noqa: BLE001 - the shape can be checked without the history
                log.debug("plan checks: no running history", exc_info=True)
        history, longest, missing = plan_checks.starting_point(
            activities, monday, weekly_km=weekly_km, longest_km=longest_km)
        checks = plan_checks.check_prepared(
            prepared, goal=goal, method=method, milestones=milestones, history=history,
            longest_recent_km=longest,
        )
        return {**_checked(checks), **({"not_checked": missing} if missing else {})}
    except Exception:  # noqa: BLE001 - notes are a bonus; the plan must still be made
        log.warning("plan checks failed", exc_info=True)
        return None


def _checked(checks: list[dict[str, Any]] | None) -> dict[str, Any]:
    """The checks for an answer, with how to pass them on when there are any."""
    if checks is None:
        return {}
    return {"checks": checks, **({"about_checks": CHECKS_NOTE.strip()} if checks else {})}


@_app_tool(PLAN_VIEW)
@tool_errors
async def get_plan(label: str | None = None) -> dict[str, Any]:
    """The training plan, week by week, with every session marked done, missed or ahead.

    Answers "how is my plan going" and "what's next" in one call: completion so
    far, the next session, what was missed in the last week, and each week's
    sessions with their workout_id and schedule_id so any of them can be moved
    or retuned. Start a coaching conversation with this when the user has a plan.

    A session counts as done if it was run within a day either side of its
    date, because people move sessions, and a week done on shifted days is a
    good week.

    Args:
        label: The plan code, e.g. "HM". Omit to get the plan that is running
            now, or the most recent one.
    """
    result = await _plan_answer(label)
    # The runner's own race targets (set_race_target), laid over the plan's on every read (Dec 5).
    result = coach_memory.with_targets(result, coach_memory.targets(_note_person()))
    if preview.enabled() and isinstance(result, dict) and "error" not in result and result.get("weeks"):
        try:
            result = {**result, **_checked(plan_checks.check_answer(result, clock.today()))}
        except Exception:  # noqa: BLE001 - the plan stands without its notes
            log.warning("plan checks failed", exc_info=True)
    try:
        now = await niggle_now() if isinstance(result, dict) else None
        if now:
            result = {**result, "niggle_now": injury_workouts.brief(now)}
    except Exception:  # noqa: BLE001 - the plan stands; a write asks again, and stops if it can't be read
        log.warning("get_plan: what holds for a niggle wasn't read", exc_info=True)
    return result if label else await _with_situation(result)


@mcp.tool()
@tool_errors
async def check_plan(
    goal: str,
    sessions: list[dict[str, Any]],
    label: str | None = None,
    name: str | None = None,
    method: str | None = None,
    milestones: list[dict[str, Any]] | None = None,
    recent_weekly_km: float | None = None,
    longest_recent_run_km: float | None = None,
) -> dict[str, Any]:
    """Check a draft plan before it's created: plain notes on its shape, nothing written.

    Takes create_plan's arguments and answers only with checks, each
    {"rule", "week", "date", "text"}: the first week well above the last 4
    weeks' running, a big weekly jump, a long run that grows fast, is most
    of its week or runs past what the goal needs, more hard sessions or fast
    running than the plan's style usually holds (Steady, Balanced, or Faster
    when the method names Norwegian or singles), hard days back to back, no
    rest day in 7, no lighter week in 5, a heavy race week, and races placed
    too close to each other or to the goal race. An empty list means nothing
    stood out. Pass any checks on in your own words, briefly, as worth a
    look rather than as errors ("a big jump", never "injury risk"), and
    change the plan only if the user wants to.

    The first week and first long run are checked against Garmin's last 4
    weeks of running. When Garmin has too little of it (a new watch, runs
    recorded elsewhere), not_checked says so: ask the user and pass their
    answer as recent_weekly_km and longest_recent_run_km, which are used
    instead of Garmin's numbers.

    Args:
        goal: As for create_plan.
        sessions: As for create_plan.
        label: As for create_plan.
        name: As for create_plan.
        method: As for create_plan; it decides the style the checks use.
        milestones: As for create_plan; races with their tiers.
        recent_weekly_km: What the user says they've run a week lately, in km.
        longest_recent_run_km: Their longest run in the last month or so, in km.
    """
    today = clock.today()
    v2 = tools_v2.on()
    if v2:
        sessions = [training_plan.common_session_keys(s, today) for s in sessions or []]
    sessions = [
        {**s, "steps": await _in_zones(s.get("steps"), s.get("sport"))} if isinstance(s, dict) and s.get("steps") else s
        for s in sessions or []
    ]
    ftp = await _ftp_for(*[s.get("steps") for s in sessions or [] if isinstance(s, dict)])
    _, prepared = training_plan.prepare(
        goal, sessions, label, today, name=name, method=method, milestones=milestones, ftp=ftp,
    )
    checked = await _plan_checks(prepared, goal, method, milestones, today,
                                 weekly_km=recent_weekly_km, longest_km=longest_recent_run_km)
    if checked is None:
        return {"error": "The plan couldn't be checked just now. It can still be created."}
    return checked


async def _with_situation(result: Any) -> Any:
    """The answer with where the person is and one next step to offer them.

    With nothing scheduled, a race on the calendar is what says they're about
    to start a block, so the months ahead are read for one; they're the ones
    the plan scan just read, so this costs nothing new.
    """
    if not isinstance(result, dict):
        return result
    today = clock.today()
    events: list[dict[str, Any]] = []
    if "error" in result or result.get("source") == "log":
        try:
            months = await _calendar_months(today, today + timedelta(weeks=training_plan.RACE_WEEKS_AHEAD),
                                            **({"saved": True} if _saves() else {}))
            events = training_plan.upcoming_events(months, today)
        except Exception:  # noqa: BLE001 - the card stands without a race
            log.debug("could not look for a race ahead", exc_info=True)
    found = training_plan.situation(result, today, events)
    answer = {**result, "situation": found} if found else result
    tip = _crew_tip()
    return {**answer, "crew_tip": tip} if tip and "error" not in answer else answer


# Crews are how Daash spreads between friends, and two weeks in, 3 people had
# opened one (Nov 2): someone in none hears of it when it fits, not as a pitch.
CREW_TIP = ("Not in a Daash crew. Only if the user mentions running with friends, a partner or a club: "
            "say once, in a line, that a crew shows who's running when and which runs they could share "
            "(join_crew starts one). Not otherwise, and not again in this chat.")


def _crew_tip() -> str | None:
    try:
        return CREW_TIP if crews.available() and crews.current() and not crews.in_crew() else None
    except Exception:  # noqa: BLE001 - no tip rather than no plan
        return None


async def _plan_answer(label: str | None) -> dict[str, Any]:
    today = clock.today()
    saved = await _recall()
    from_saved = {"saved": True} if saved else {}
    # The card without a label is this week's calendar, whose runs reach back HISTORY_WEEKS at
    # most: they're asked for beside the calendar, not after it (Dec 22).
    log_from = training_plan.monday_of(today) - timedelta(weeks=HISTORY_WEEKS)
    reads: list[Callable[[], Any]] = [
        functools.partial(_plan_calendar, today - PLAN_SCAN_BACK, today + PLAN_SCAN_AHEAD, **from_saved)]
    if saved and not label:
        reads.append(functools.partial(_activities_from, log_from, today))
    items, *runs_read = await _together(reads)
    if isinstance(items, Exception):
        raise items
    # Days gone by as they were planned, whatever has been deleted from Garmin since (Dec 30).
    items = plan_history.merge(items, await plan_history.rows(), today)
    # Matching version 2 (Nov 26), for those who have it: their choices, and
    # the sessions a run already counted for, off the watch but still on the plan.
    try:
        matched = matching.context(official.current())
    except Exception:  # noqa: BLE001 - the plan reads the old way rather than not at all
        log.warning("match v2: couldn't load this person's state", exc_info=True)
        matched = None
    if matched:
        items = list(items) + matching.off_watch_items(matched)
    events = await _plan_events(today, **from_saved)
    plans = training_plan.plans_in(items)
    code: str | None = None
    context: dict[str, Any] | None = None
    calendar_first = not label
    window = training_plan.around(items, today) if calendar_first else []
    if window:
        # The calendar is the plan: everything scheduled,
        # from a coach, an app, Garmin Coach or create_plan, so nothing that is
        # on the watch is missing from the card. A plan made here is named on
        # it, as running or coming up, rather than shown in place of it.
        sessions = window
        context = training_plan.plan_context(plans, window, today)
    elif not plans:
        if calendar_first:
            # Nothing scheduled at all: what was run is still worth seeing, and
            # it's where a plan would start from.
            return await _training_log(today)
        return {
            "error": (
                "No plan found on the Garmin calendar. create_plan builds one; "
                "single scheduled workouts are in get_progress."
            )
        }
    else:
        code = (training_plan.normalise_label(label, "") if label else None) or training_plan.pick(plans, today)
        if code not in plans:
            return {"error": f"No plan with code {code}.", "plans_found": sorted(plans)}
        sessions = plans[code]
    first = min(date_cls.fromisoformat(i["date"][:10]) for i in sessions)
    last = max(date_cls.fromisoformat(i["date"][:10]) for i in sessions)
    # Weekly distance, planned against run. It needs every run in each week, and
    # a lookup for the sessions ahead as well as behind.
    weekly_km = True
    since = training_plan.monday_of(first) if weekly_km else first - timedelta(days=1)
    # With no block running, the card shows the last four weeks' running
    # beside this week, so the one activities call reaches back that far.
    week_mode = code is None and not (context or {}).get("running")
    if week_mode:
        since = min(since, training_plan.monday_of(today) - timedelta(weeks=HISTORY_WEEKS))

    # The calendar view runs to this week even when its last session has
    # passed, so its runs are read up to today.
    activities: list[dict[str, Any]] = []
    if first <= today:
        until = today if code is None else min(today, last + timedelta(days=1))
        if runs_read and code is None and since >= log_from:
            if isinstance(runs_read[0], Exception):
                raise runs_read[0]
            activities = [a for a in runs_read[0]
                          if str(a.get("startTimeLocal") or "9999")[:10] >= since.isoformat()]
        elif saved and until == today:
            # A block read by its code, beside the calendar's read of the same weeks: the same pieces.
            activities = await _activities_from(since, today)
        else:
            activities = await _call(
                lambda c: c.get_activities_by_date(since.isoformat(), until.isoformat())
            ) or []

    if weekly_km:
        lookup_ids = _lookup_order(sessions, today)
    else:
        # Planned length for the past sessions, newest first, and the goal from
        # whichever workout is read first.
        lookup_ids = []
        for item in sorted(sessions, key=lambda i: i["date"], reverse=True):
            wid = item.get("workoutId")
            if item["date"][:10] <= today.isoformat() and wid and wid not in lookup_ids:
                lookup_ids.append(wid)
    from .plan import distance_incomplete

    goal, seconds, metres = None, {}, {}
    planned_end: date_cls | None = None
    open_ids: set[Any] = set()
    shapes: dict[Any, list[dict[str, Any]]] = {}
    efforts: dict[Any, str | None] = {}
    phases: dict[Any, str] = {}
    # Each plan's phases by week, as its workouts carry them: the one running
    # and, on the calendar, the one that follows it.
    phase_maps: dict[str, tuple[list[dict[str, Any]], date_cls]] = {}
    meta: dict[str, Any] = {}
    goal_code = code or (context or {}).get("label")
    # The block after a running one: its name and goal come from its own
    # workouts, which the nearest-first lookups reach once it starts soon.
    following = (context or {}).pop("upcoming", None)
    following_meta: dict[str, Any] = {}
    # Every workout is read at once, then taken in the same nearest-first
    # order as before, so the goal and block notes still come from the first.
    memory = garmin_cache.SAVED_S if saved else PLAN_WORKOUT_MEMORY
    wanted = _plan_lookups(lookup_ids, memory)
    # Today's workouts and the next day's that has any are what the screens open on: read as current.
    ahead = sorted({i["date"][:10] for i in sessions if i["date"][:10] > today.isoformat()})
    opens_on = {today.isoformat(), *ahead[:1]}
    # On a pull, so is what's still to run in the week on screen.
    pulled = _pulled_week()
    if pulled:
        first_day = max(today, pulled[0]) if pulled[1] >= today else pulled[0]
        opens_on |= {i["date"][:10] for i in sessions if first_day.isoformat() <= i["date"][:10] <= pulled[1].isoformat()}
    current = {i.get("workoutId") for i in sessions if i["date"][:10] in opens_on} if saved else set()
    details = await _together([
        functools.partial(_read, ("workout", wid), WORKOUT_MEMORY if wid in current else memory,
                          lambda c, w=wid: c.get_workout_by_id(w))
        for wid in wanted
    ])
    if saved:
        close = {i.get("workoutId") for i in sessions
                 if abs((date_cls.fromisoformat(i["date"][:10]) - today).days) <= PLAN_NEAR_DAYS}
        for wid in wanted:
            if wid in close or pulled:
                session.refresh_later(("workout", wid), SAVED_REFRESH, lambda c, w=wid: c.get_workout_by_id(w))
    read: dict[Any, dict[str, Any]] = {}
    for wid, detail in zip(wanted, details):
        # A sign-in or connection failure is the whole answer's failure. A workout Garmin says is gone
        # (a calendar entry left behind when its workout was deleted) is one session without its detail.
        if isinstance(detail, GarminError) and not isinstance(detail, GarminNotFound):
            raise detail
        if isinstance(detail, Exception):
            continue
        detail = detail or {}
        read[wid] = detail
        seconds[wid] = float(detail.get("estimatedDurationInSecs") or 0)
        if weekly_km:
            metres[wid] = training_plan.planned_metres(detail)
        if distance_incomplete(detail):
            open_ids.add(wid)
        shape = training_plan.workout_shape(detail)
        if shape:
            shapes[wid] = shape
        efforts[wid] = training_plan.workout_effort(detail)
        text = detail.get("description")
        for plan_code in (goal_code, (following or {}).get("label")):
            if plan_code and f"Plan {plan_code}:" in (text or ""):
                phase = training_plan.phase_from_description(text)
                if phase:
                    phases[wid] = phase
                found_map = training_plan.phases_from_description(text)
                found_start = training_plan.plan_start_from_description(text, plan_code)
                if found_map and found_start and plan_code not in phase_maps:
                    phase_maps[plan_code] = (found_map, found_start)
        if goal_code and f"Plan {goal_code}:" in (text or ""):
            goal = goal or training_plan.goal_from_description(text, goal_code)
            planned_end = planned_end or training_plan.plan_end_from_description(text, goal_code)
            if not meta:
                meta = drop_empty({
                    **training_plan.block_from_description(text),
                    "milestones": training_plan.milestones_from_description(text) or None,
                })
        elif following and not following_meta and f"Plan {following['label']}:" in (text or ""):
            # Its races too: on the calendar they're the ones coming up
            # when the block running now is a lead-in to it (Oct 30).
            end = training_plan.plan_end_from_description(text, following["label"])
            following_meta = drop_empty({
                "goal": training_plan.goal_from_description(text, following["label"]),
                "planned_end": end.isoformat() if end else None,
                **training_plan.block_from_description(text),
                "milestones": training_plan.milestones_from_description(text) or None,
            })

    # A plan's phases by week ride on every workout, so one read bands the
    # sessions not read yet as well.
    for item in sessions:
        wid = item.get("workoutId")
        plan_code = training_plan.label_of(item.get("title") or item.get("workoutName"))
        if not wid or wid in phases or plan_code not in phase_maps:
            continue
        phase_map, phase_start = phase_maps[plan_code]
        n = (training_plan.monday_of(date_cls.fromisoformat(item["date"][:10]))
             - training_plan.monday_of(phase_start)).days // 7 + 1
        found = next((p["label"] for p in phase_map if p["from_week"] <= n <= p["to_week"]), None)
        if found:
            phases[wid] = found

    await plan_history.take(items, today, metres=metres, seconds=seconds, efforts=efforts, phases=phases)

    # Dec 16: a block cut short by the one after it (the app's "Change plan" replaces a plan from
    # next Monday and leaves this week as it was) still carried its own race, phases and name in
    # the workouts it has left, so Plan went on showing the old plan to its old race, and a runner
    # whose change had gone through read it as not saved. Past the next block's start the old
    # block's milestones and phase line no longer hold: the season is the new block's.
    cut_short = _cut_short(meta.get("milestones"), following, planned_end)
    if cut_short:
        meta = {**meta, "milestones": [m for m in meta.get("milestones") or [] if not _after_start(m, following)] or None,
                "cut_short": following["starts"]}
        meta = drop_empty(meta)

    if code is None:
        result = _mark_unread(await _with_next_steps(training_plan.summarise_calendar(
            sessions, activities, today, planned_seconds=seconds,
            planned_metres=metres, weekly_km=weekly_km, shapes=shapes, phases=phases, efforts=efforts,
            matching=matched, open_workouts=open_ids,
        )), metres, seconds)
        await _after_matching(matched, result, items, today)
        purpose_count.count(official.current(), result, read, today)
        if context:
            key = "current_plan" if context.pop("running") else "upcoming_plan"
            # planned_end: the last day the plan was written to run to, which the app's weeks end at
            # when its goal is weeks later (plan_frame.season_of).
            result[key] = drop_empty({**context, "goal": goal, **meta,
                                      "planned_end": planned_end.isoformat() if planned_end else None})
            if following:
                following_map = _phase_line(phase_maps, following["label"])
                result["upcoming_plan"] = drop_empty({**following, **following_meta, "phase_map": following_map})
        # The plan's own phase line, already read from its workouts above (no new read): its phases
        # by week counted from the plan's own start. The plan frame lays it on the block's weeks. The
        # next block's is with that block above, never lent to this one.
        shown = _phase_line(phase_maps, following["label"] if cut_short else goal_code)
        if shown:
            result["phase_map"] = shown
        if week_mode:
            result["history"] = training_plan.weekly_run_km(
                activities, training_plan.monday_of(today), HISTORY_WEEKS
            )
        return training_plan.card_extras(result, meta.get("milestones") or following_meta.get("milestones"), events)
    others = sorted(p for p in plans if p != code)
    extra = {"planned_metres": metres, "weekly_km": True} if weekly_km else {}
    result = _mark_unread(await _with_next_steps(training_plan.summarise(
        code, sessions, activities, today, goal=goal, planned_seconds=seconds,
        shapes=shapes, phases=phases, efforts=efforts, matching=matched,
        open_workouts=open_ids, **extra
    )), metres, seconds)
    await _after_matching(matched, result, items, today)
    purpose_count.count(official.current(), result, read, today)
    result.update(meta)
    if code in phase_maps:
        found_map, found_start = phase_maps[code]
        result["phase_map"] = {"starts": found_start.isoformat(), "phases": found_map}
    if others:
        result["other_plans"] = others
    return training_plan.card_extras(result, meta.get("milestones"), events)


def _phase_line(phase_maps: Mapping[str, tuple[list[dict[str, Any]], date_cls]], code: str | None) -> dict[str, Any] | None:
    """One block's phases by week, counted from the block's own start."""
    if code not in phase_maps:
        return None
    phases, starts = phase_maps[code]
    return {"starts": starts.isoformat(), "phases": phases}


def _after_start(milestone: Mapping[str, Any], following: Mapping[str, Any] | None) -> bool:
    """Whether a milestone falls after the next block has started."""
    starts = str((following or {}).get("starts") or "")[:10]
    return bool(starts) and str(milestone.get("date") or "")[:10] > starts


def _cut_short(milestones: Any, following: Mapping[str, Any] | None, planned_end: date_cls | None = None) -> bool:
    """The block running now was replaced part way: it was written to run, or has a milestone, past
    the start of the block that follows it. Two running blocks never share weeks (create_plan
    refuses), so that only happens when the rest of it was taken off for the one after."""
    if not following:
        return False
    if planned_end and _after_start({"date": planned_end.isoformat()}, following):
        return True
    return any(isinstance(m, Mapping) and _after_start(m, following) for m in milestones or [])


async def _after_matching(matched: dict[str, Any] | None, result: dict[str, Any],
                          items: list[dict[str, Any]], today: date_cls) -> None:
    """Version 2's follow-through on a read: the watch made to agree, each decision recorded once."""
    if not matched:
        return
    try:
        # The watch only for those with match-v2-watch: matching alone changes nothing on it.
        if matching.watch_enabled(matched.get("user_token")) and await matching.sync_watch(
                matched, result, items, today, _call):
            session.forget()
            garmin_cache.after_write(session_mod.current_session().owner, "match_v2")
        matching.record(matched, result)
    except Exception:  # noqa: BLE001 - the plan answer stands; the next read tries again
        log.warning("match v2: follow-through failed", exc_info=True)


# The sessions this close are read first, whatever their names say: the
# card opens on them.
PLAN_NEAR_DAYS = 14


async def planned_before(today: date_cls, first: date_cls) -> dict[date_cls, dict[str, Any]]:
    """What was planned in each week from `first` to where get_plan's answer begins (Jan 2).

    get_plan's calendar starts three weeks back (training_plan.around), so a plan's earlier weeks were blank
    in Progress with their sessions still on the calendar. By Monday: "km", the week's planned running (None
    while a run's distance isn't known, never a short total), and "sessions", its long runs and races. The
    calendar is the one the plan was just read from. A workout is asked for only when its size isn't kept
    yet, and then it is kept (plan_history), so a past week is read from Garmin once.
    """
    until = training_plan.monday_of(today) - timedelta(weeks=training_plan.CALENDAR_WEEKS_BACK)
    first = training_plan.monday_of(first)
    if first >= until:
        return {}
    saved = await _recall()
    items = plan_history.merge(
        await _plan_calendar(today - PLAN_SCAN_BACK, today + PLAN_SCAN_AHEAD, **({"saved": True} if saved else {})),
        await plan_history.rows(), today)
    try:
        matched = matching.context(official.current())
    except Exception:  # noqa: BLE001 - as in the plan read: without the sessions taken off the watch
        matched = None
    if matched:
        items = items + matching.off_watch_items(matched)
    runs = [i for i in items if first.isoformat() <= str(i.get("date"))[:10] < until.isoformat()
            and training_plan.category(i.get("sportTypeKey") or "running") == "run"
            and not training_plan.is_optional(i.get("title") or i.get("workoutName"))]
    memory = garmin_cache.SAVED_S if saved else PLAN_WORKOUT_MEMORY
    wanted = _plan_lookups(_lookup_order([i for i in runs if i.get("plannedMetres") is None], today), memory)
    details = await _together([
        functools.partial(_read, ("workout", wid), memory, lambda c, w=wid: c.get_workout_by_id(w)) for wid in wanted])
    read = {wid: d for wid, d in zip(wanted, details) if d and not isinstance(d, Exception)}
    metres = {wid: training_plan.planned_metres(d) for wid, d in read.items()}
    efforts = {wid: training_plan.workout_effort(d) for wid, d in read.items()}
    if read:
        await plan_history.take(items, today, metres=metres, efforts=efforts,
                                seconds={wid: float(d.get("estimatedDurationInSecs") or 0) for wid, d in read.items()})
    weeks: dict[date_cls, dict[str, Any]] = {}
    for item in runs:
        wid, title = item.get("workoutId"), item.get("title") or item.get("workoutName") or ""
        size = item["plannedMetres"] if item.get("plannedMetres") is not None else metres.get(wid)
        # Its name's distance until its workout is read, as the plan card draws it (_mark_unread).
        km = size / 1000 if size is not None else training_plan.km_from_name(title)
        day = date_cls.fromisoformat(item["date"][:10])
        week = weeks.setdefault(training_plan.monday_of(day), {"km": 0.0, "sessions": []})
        week["km"] = None if km is None or week["km"] is None else week["km"] + km
        kind = training_plan.session_type(title, item.get("sportTypeKey"), item.get("plannedEffort") or efforts.get(wid))
        if km and kind in ("long", "race"):
            week["sessions"].append({"date": day, "type": kind, "km": km, "title": training_plan.strip_tag(title).strip()})
    return weeks


def _lookup_order(sessions: list[dict[str, Any]], today: date_cls) -> list[Any]:
    """The workouts to read for a plan's weekly distance, in order: the next
    two weeks, then every run whose name doesn't say how far it is, then the
    rest, each nearest to today first.

    A run named "Long 32km" is drawn from its name until it is read; one named
    "Threshold 3x3km" can't be, so a long plan read nearest first left every
    such session out of its later weeks, 15-18 km a week short with the bar
    looking whole (Oct 30).
    """
    nearest = sorted(sessions, key=lambda i: abs((date_cls.fromisoformat(i["date"][:10]) - today).days))

    def near(i: dict[str, Any]) -> bool:
        return abs((date_cls.fromisoformat(i["date"][:10]) - today).days) <= PLAN_NEAR_DAYS

    def unnamed(i: dict[str, Any]) -> bool:
        return (training_plan.category(i.get("sportTypeKey") or "running") == "run"
                and training_plan.km_from_name(i.get("title") or i.get("workoutName")) is None)

    # One workout from every week, early on: each carries its week's phase,
    # so the chart bands every week (Nov 1: weeks 20, 22 and 24 of a 24-week
    # plan had none read and drew blank). A workout used in one week only,
    # since a reused one carries the phase of the week it was made for; one
    # whose name can't give its distance first, as it has to be read anyway.
    weeks_of: dict[Any, set[date_cls]] = defaultdict(set)
    for item in sessions:
        if item.get("workoutId"):
            weeks_of[item["workoutId"]].add(training_plan.monday_of(date_cls.fromisoformat(item["date"][:10])))
    per_week: dict[date_cls, dict[str, Any]] = {}
    for item in sorted(nearest, key=lambda i: not unnamed(i)):
        wid = item.get("workoutId")
        if wid and len(weeks_of[wid]) == 1:
            per_week.setdefault(next(iter(weeks_of[wid])), item)
    week_picks = sorted(per_week.values(), key=lambda i: abs((date_cls.fromisoformat(i["date"][:10]) - today).days))

    order: list[Any] = []
    for group in ([i for i in nearest if near(i)], week_picks, [i for i in nearest if unnamed(i)], nearest):
        for item in group:
            wid = item.get("workoutId")
            if wid and wid not in order:
                order.append(wid)
    return order


def _plan_lookups(ids: list[Any], memory: float = PLAN_WORKOUT_MEMORY) -> list[Any]:
    """The workouts to read for a plan, nearest first: every one already
    remembered, which costs nothing, and PLAN_LOOKUPS more. Garmin's official
    API answers from the store, so there everything is read."""
    if _official_client() is not None:
        return list(ids)
    try:
        known = {wid for wid in ids if session.knows(("workout", wid), memory)}
    except Exception:  # noqa: BLE001 - without a session to ask, read the nearest as before
        known = set()
    fresh = {wid for wid in ids if wid not in known}
    fresh = set([wid for wid in ids if wid in fresh][:PLAN_LOOKUPS])
    return [wid for wid in ids if wid in known or wid in fresh]


def _mark_unread(result: dict[str, Any], metres: dict[Any, float],
                 seconds: dict[Any, float] | None = None) -> dict[str, Any]:
    """Count, per week, the runs whose planned distance wasn't read this time,
    so the card shows those weeks as still to read rather than as empty.

    A run whose name gives its distance ("Long 32km") takes that meanwhile,
    marked as from the name, so a long plan's later weeks aren't drawn as if
    nothing were booked in them (Oct 30, 24 weeks to London). Phases are
    banded again with the unread weeks known, so one isn't carried over
    weeks whose phase is still to read.
    """
    if result.get("measure") == "time":
        # A triathlon's bars are time, from every session's workout: the
        # sessions whose workout wasn't read are the ones still to size.
        for week in result.get("weeks") or []:
            unread = sum(1 for s in week.get("sessions") or []
                         if s.get("workout_id") is not None and s.get("workout_id") not in (seconds or {}))
            week.pop("unread", None)
            if unread and not week.get("planned_min"):
                week["unread"] = unread
        if result.get("phases"):
            result["phases"] = training_plan.phase_spans(result["weeks"])
        return result
    sized = "ride" if result.get("measure") == "ride_km" else "run"
    unsized: dict[int, int] = {}
    for i, week in enumerate(result.get("weeks") or []):
        unread = 0
        for s in week.get("sessions") or []:
            if not (s.get("kind", s.get("sport")) == sized and s.get("planned_km") is None
                    and s.get("workout_id") is not None and s.get("workout_id") not in metres):
                continue
            unread += 1
            km = training_plan.km_from_name(s.get("name"))
            if km:
                s["planned_km"] = km
                s["km_from_name"] = True
                week["planned_km"] = round((week.get("planned_km") or 0) + km, 1)
            else:
                unsized[i] = unsized.get(i, 0) + 1
        if unread:
            week["unread"] = unread
    if result.get("phases"):
        result["phases"] = training_plan.phase_spans(result["weeks"])
    # The card dashes the runs it can't size at all: those whose name
    # doesn't say either.
    for i, week in enumerate(result.get("weeks") or []):
        if unsized.get(i):
            week["unread"] = unsized[i]
        else:
            week.pop("unread", None)
    return result


async def _with_next_steps(result: dict[str, Any]) -> dict[str, Any]:
    """The next session with its steps, so the card can show the workout itself.

    One lookup, kept in memory with the rest of the workouts; a session whose
    workout can't be read is shown without its steps rather than not at all.
    """
    nxt = result.get("next_session")
    wid = (nxt or {}).get("workout_id")
    if not wid:
        return result
    try:
        detail = await _read(("workout", wid), WORKOUT_MEMORY, lambda c: c.get_workout_by_id(wid)) or {}
    except Exception:  # noqa: BLE001 - the plan matters more than its next step list
        return result
    async with _steps_in_miles():
        steps = training_plan.workout_steps(detail)
    if steps:
        nxt["steps"] = steps
        target = training_plan.main_target(steps)
        if target:
            nxt["target"] = target
    return result


# Garmin's own export of everything an account holds, which the official API
# can't send. On the hosted server the link goes by way of /garmin-export, so
# the clicks are counted; that count says whether an import is worth building.
GARMIN_EXPORT = "https://www.garmin.com/account/datamanagement/exportdata/"


def _export_link() -> str:
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    return f"{base}/garmin-export" if base else GARMIN_EXPORT


GARMIN_ACTIVITIES = "https://connect.garmin.com/modern/activities"


def _activities_link() -> str:
    """Garmin Connect's activities list, by way of the hosted server so a
    click on the CSV suggestion is counted."""
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    return f"{base}/garmin-activities" if base else GARMIN_ACTIVITIES


def _export_offer() -> str:
    # The activities list's Export CSV (on a computer, not Connect's phone
    # layout) is instant but holds only the rows loaded on the page: Oct 29,
    # one with the page left as it opened held 20, from three weeks back.
    return (
        "For their earlier runs, two ways, offered once, briefly, with the links. Quickest, on "
        f"a computer: Garmin Connect's activities list ({_activities_link()}), scroll down until "
        "the oldest runs they want have loaded, press Export CSV at the top right, and "
        + (f"add the file at {_history_link()}, which keeps it for every chat, or drop it into this chat. "
           if _history_link() else "drop the file into this chat. ")
        + "For everything, they can ask Garmin for an export of their data "
        f"({_export_link()}): Garmin emails a download link, usually within a day or two, and "
        "its activities file is in the zip's DI_CONNECT/DI-Connect-Fitness folder, the one "
        "ending summarizedActivities.json. Either file lets you read their past runs."
    )


async def _training_log(today: date_cls) -> dict[str, Any]:
    first = training_plan.monday_of(today) - timedelta(weeks=training_plan.LOG_WEEKS - 1)
    activities = await _call(
        lambda c: c.get_activities_by_date(first.isoformat(), today.isoformat())
    ) or []
    # Garmin's official API sends training from the day someone connects (its
    # history is for Enterprise Access only), so for the first weeks the log's
    # earlier weeks are new, not idle, and a plan has too little to go on.
    client = _official_client()
    link = store.official_link(client.user_token) if client is not None and client.alone else None
    since = None
    if link is not None and time.time() - link.created_at < training_plan.LOG_WEEKS * 7 * 86400:
        since = datetime.fromtimestamp(link.created_at, timezone.utc).date().isoformat()
    ask_first = (
        f"If they want a plan, first ask in one message about their running before {since}: usual "
        "weekly distance, longest recent run, and a recent race or time trial, and build from that."
    )
    if not activities:
        if since:
            # Drawn as a card that says what's coming and offers the two
            # things that work today: a workout, and adding past runs.
            return drop_empty({
                "source": "waiting",
                "since": since,
                "upload": _history_link(),
                "note": (
                    f"Connected through Garmin's official API on {since}. Garmin sends training from "
                    "then on, as the watch syncs, so earlier runs aren't here and nothing has arrived "
                    "yet. The card says so and offers tomorrow's workout and adding past runs: add a "
                    "sentence, then offer to build a plan and put it on their watch. "
                    + ask_first + " " + _export_offer()
                ),
            })
        return {
            "error": (
                "Nothing is scheduled on the Garmin calendar, and nothing was recorded "
                f"in the last {training_plan.LOG_WEEKS} weeks."
            ),
            # The app's Plan tells this apart from Garmin not answering.
            "source": "none",
        }
    summary = training_plan.summarise_log(activities, today)
    imported = any(int(a.get("activityId") or 0) >= official_data.IMPORTED_IDS for a in activities
                   if str(a.get("activityId") or "").isdigit())
    if since and imported and isinstance(summary, dict):
        summary["note"] = (
            f"Connected through Garmin's official API on {since}; the runs before that are theirs, added "
            "from Garmin Connect's CSV, so the weeks are whole.")
    elif since and isinstance(summary, dict):
        summary["note"] = (
            f"Connected through Garmin's official API on {since}: Garmin sends training from then on, "
            "so the weeks before that look empty here but weren't. Say so once, in a sentence. " + ask_first
            + " " + _export_offer()
        )
    return summary


async def plan_sessions_ahead(label: str) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """remove_plan's read: the plan code, its sessions on the calendar, and those it would take off
    (today onward, or from plan_remove_from). Reads only; the native app's Remove preview asks the same."""
    code = training_plan.normalise_label(label, "")
    today = clock.today()
    items = await _plan_calendar(today - PLAN_SCAN_BACK, today + PLAN_SCAN_AHEAD)
    sessions = training_plan.plans_in(items).get(code) or [
        i for i in items if training_plan.label_of(i.get("title")) == code
    ]
    since = max(today, plan_remove_from.get() or today)
    return code, sessions, [i for i in sessions if i["date"][:10] >= since.isoformat()]


@mcp.tool()
@tool_errors
async def remove_plan(label: str, confirm: str = "") -> dict[str, Any]:
    """Take the rest of a plan off the calendar and out of the workout library.

    For abandoning a block, not for changing sessions (update_workout) or
    adding the next block (create_plan, new code). Only sessions from today onward
    are removed; past ones stay, so the record of what was planned against
    what was run is kept. The first call only reports what would go. Removing
    it needs a second call with confirm set to the plan code, after the user
    has agreed.

    Args:
        label: The plan code, e.g. "HM".
        confirm: The plan code again, to go ahead.
    """
    code, sessions, ahead = await plan_sessions_ahead(label)
    if not ahead:
        return {"label": code, "removed": 0, "note": "Nothing from today onward carries that plan code."}

    if (confirm or "").strip().upper() != code:
        return {
            "label": code,
            "confirmation_required": True,
            "would_remove": len(ahead),
            "from": min(i["date"][:10] for i in ahead),
            "to": max(i["date"][:10] for i in ahead),
            "kept": len(sessions) - len(ahead),
            "note": (f"Nothing has changed yet. Call again with confirm='{code}' to remove them. To change "
                     "sessions, use update_workout instead; for the next block, create_plan with its own code."),
        }

    # A workout also scheduled on a kept date is only unscheduled, never deleted.
    kept_workouts = {i.get("workoutId") for i in sessions if i not in ahead}
    if tools_v2.on():
        return await _remove_sessions(code, ahead, kept_workouts, len(sessions) - len(ahead))
    removed, failed = 0, []
    for item in ahead:
        try:
            sid = first_present(item, "id", "workoutScheduleId")
            if sid:
                await _call(lambda c, s=sid: c.unschedule_workout(s))
            wid = item.get("workoutId")
            if wid and wid not in kept_workouts:
                await _call(lambda c, w=wid: c.delete_workout(w))
            removed += 1
        except GarminError:
            raise
        except Exception as exc:  # noqa: BLE001
            failed.append({"date": item["date"][:10], "error": type(exc).__name__})
    return drop_empty(
        {"label": code, "removed": removed, "kept": len(sessions) - len(ahead), "failed": failed or None}
    )


async def _remove_sessions(code: str, ahead: list[dict[str, Any]], kept_workouts: set[Any],
                           kept: int) -> dict[str, Any]:
    """remove_plan's removal, safe to run twice (Nov 26, tools-v2).

    A plan schedules one workout on every date it repeats, and deleting that
    workout at its first date took the later dates off Garmin's calendar with
    it, so the next unschedule got a 404 and the whole removal stopped part
    way, every time it was asked again. Now every date is unscheduled first,
    then each workout deleted once, and anything already gone counts as done.
    """
    removed, already, failed = 0, 0, []
    for item in ahead:
        sid = first_present(item, "id", "workoutScheduleId")
        try:
            if sid:
                await _call(lambda c, s=sid: c.unschedule_workout(s))
            removed += 1
        except GarminNotFound:
            removed += 1
            already += 1
        except GarminError:
            raise
        except Exception as exc:  # noqa: BLE001
            failed.append({"date": item["date"][:10], "error": type(exc).__name__})
    for wid in dict.fromkeys(i.get("workoutId") for i in ahead):
        if not wid or wid in kept_workouts:
            continue
        try:
            await _call(lambda c, w=wid: c.delete_workout(w))
        except GarminNotFound:
            pass
        except GarminError:
            raise
        except Exception as exc:  # noqa: BLE001
            failed.append({"workout_id": wid, "error": type(exc).__name__})
    return drop_empty({
        "label": code, "removed": removed, "kept": kept,
        "already_gone": already or None, "failed": failed or None,
        "note": "Off the calendar and out of the workout library from today on. Past sessions stay.",
    })


# --------------------------------------------------------------------------
# Readiness and fitness
# --------------------------------------------------------------------------


# How many of one tool's reads go to Garmin at once. Each waits on Garmin,
# not on this server, so six at once take about as long as the slowest one.
READS_AT_ONCE = 6


async def _together(calls: list[Callable[[], Any]]) -> list[Any]:
    """Await several coroutine factories at once, at most READS_AT_ONCE in
    flight, keeping their order. Each result is its value or its exception."""
    results: list[Any] = [None] * len(calls)
    limiter = anyio.CapacityLimiter(READS_AT_ONCE)

    async def one(i: int, make: Callable[[], Any]) -> None:
        async with limiter:
            try:
                results[i] = await make()
            except Exception as exc:  # noqa: BLE001 - handed back to the caller
                results[i] = exc

    async with anyio.create_task_group() as group:
        for i, make in enumerate(calls):
            group.start_soon(one, i, make)
    return results


async def _gather(labels_and_calls: list[tuple[str, Callable[[Any], Any]]]) -> tuple[list[Any], list[str]]:
    """Run several Garmin reads at once; one weak endpoint degrades the answer, not the tool."""
    answers = await _together([functools.partial(_call, fn) for _, fn in labels_and_calls])
    results: list[Any] = []
    warnings: list[str] = []
    for (label, _), answer in zip(labels_and_calls, answers):
        if isinstance(answer, GarminError):
            raise answer
        if isinstance(answer, Exception):
            warnings.append(f"{label} unavailable ({type(answer).__name__})")
            results.append(None)
        else:
            results.append(answer)
    return results, warnings


# Days of a range read at once. Each day's reads already go side by side
# (get_readiness makes five), and all of one call share the person's one slot
# at the gate (gate.py), so this keeps a 90-day range from filling its queue.
DAYS_AT_ONCE = 3


async def _over_days(tool: str, one: Callable[..., Any], start_date: Any, end_date: Any,
                     days: Any) -> dict[str, Any]:
    """A range answer: each day read as the one-day call reads it (from the
    cache where it is there already), cut down to its row."""
    span = day_ranges.days_between(start_date, end_date, days)
    limiter = anyio.CapacityLimiter(DAYS_AT_ONCE)
    answers: list[Any] = [None] * len(span)

    async def read(i: int, day: str) -> None:
        async with limiter:
            try:
                answers[i] = await (one(day, in_range=True) if one is _readiness_day else one(day))
            except GarminError:
                raise
            except Exception as exc:  # noqa: BLE001 - one bad day is a missing row, not a failed range
                answers[i] = exc

    async with anyio.create_task_group() as group:
        for i, day in enumerate(span):
            group.start_soon(read, i, day)
    sources = {a.get("source") for a in answers if isinstance(a, dict)}
    return day_ranges.answer(tool, span, answers, source=OFFICIAL_SOURCE if OFFICIAL_SOURCE in sources else None)


async def _suunto_readiness(user_token: str, day: str) -> dict[str, Any]:
    """Daash's own Push / Hold / Back off for a Suunto-only account, from Suunto's nights, overnight HRV
    and workouts (the same engine and inputs as the app's readiness: native.suunto_readiness_inputs)."""
    from . import native
    from .domain import readiness as readiness_domain

    today = date_cls.fromisoformat(day)
    sleep, hrv, load = await native.suunto_readiness_inputs(user_token, today)
    r = readiness_domain.decide(today=today, sleep=sleep, hrv=hrv, load=load)
    nights = await anyio.to_thread.run_sync(SUUNTO.nights, user_token, today, today)
    return drop_empty({
        "date": day, "provider": "suunto", "source": "Suunto",
        "daash_readiness": {"call": r.decision, "word": r.word, "summary": r.summary,
                            "signals": [{"signal": sig.key, "status": sig.status, "said": sig.words}
                                        for sig in r.signals]},
        "last_night": suunto_mod.sleep_shape(nights[today]) if today in nights else None,
        "note": ("Daash's own read, each signal against this person's own range: sleep against their usual, "
                 "Suunto's overnight average HRV against their usual, and the last 7 days' training against "
                 "the last 28. Suunto shares no readiness score or training status with Daash; Suunto's "
                 "Resources, where sent, is in last_night." + ("" if r.decision else " " + SUUNTO_ARRIVAL)),
    })


async def _intervals_readiness(user_token: str, day: str) -> dict[str, Any]:
    """Daash's own Push / Hold / Back off for an Intervals.icu-only account, from Intervals.icu's sleep,
    HRV and activities (the same engine as the app's readiness: native.intervals_readiness_inputs)."""
    from . import native
    from .domain import readiness as readiness_domain

    today = date_cls.fromisoformat(day)
    try:
        sleep, hrv, load, nights = await native.intervals_readiness_inputs(user_token, today)
    except intervals_mod.IntervalsError as exc:
        return _intervals_failed(user_token, exc)
    r = readiness_domain.decide(today=today, sleep=sleep, hrv=hrv, load=load)
    return drop_empty({
        "date": day, "provider": "intervals", "source": "Intervals.icu",
        "daash_readiness": {"call": r.decision, "word": r.word, "summary": r.summary,
                            "signals": [{"signal": sig.key, "status": sig.status, "said": sig.words}
                                        for sig in r.signals]},
        "last_night": intervals_mod.night_shape(nights[day]) if day in nights else None,
        "note": ("Daash's own read, each signal against this person's own range: sleep against their usual, "
                 "HRV (as Intervals.icu records it) against their usual, and the last 7 days' training against "
                 "the last 28." + ("" if r.decision else " " + INTERVALS_NO_NIGHT)),
    })


async def _polar_readiness(user_token: str, day: str) -> dict[str, Any]:
    """Daash's own Push / Hold / Back off for a Polar-only account, from Polar's nights, overnight HRV and
    exercises (the same engine as the app's readiness: native.polar_readiness_inputs)."""
    from . import native
    from .domain import readiness as readiness_domain

    today = date_cls.fromisoformat(day)
    try:
        sleep, hrv, load, nights = await native.polar_readiness_inputs(user_token, today)
    except polar_mod.PolarError as exc:
        return _polar_failed(user_token, exc)
    r = readiness_domain.decide(today=today, sleep=sleep, hrv=hrv, load=load)
    return drop_empty({
        "date": day, "provider": "polar", "source": "Polar",
        "daash_readiness": {"call": r.decision, "word": r.word, "summary": r.summary,
                            "signals": [{"signal": sig.key, "status": sig.status, "said": sig.words}
                                        for sig in r.signals]},
        "last_night": nights.get(day),
        "note": ("Daash's own read, each signal against this person's own range: sleep against their usual, "
                 "Polar's overnight HRV against their usual, and the last 7 days' training against the last 28. "
                 "Polar's own Nightly Recharge, where shared, is in last_night." + ("" if r.decision else " " + POLAR_NO_NIGHT)),
    })


@mcp.tool()
@tool_errors
async def get_readiness(
    date: str | None = None, start_date: str = "", end_date: str = "", days: int = 0,
) -> dict[str, Any]:
    """Whether the user should train hard today or hold back.

    For that question, and for checking today before prescribing a hard
    session. Not for reviewing a week, a run or how training is going: get_plan
    and the activity tools answer those. Has Garmin's readiness score and its
    factors, training status (productive, strained, recovery...), acute against
    chronic load and the four-week load focus ("too much intensity?"), with
    last night's sleep, HRV against baseline, body battery, stress and resting
    heart rate, so get_sleep_data and get_daily_summary aren't needed with it.

    Args:
        date: YYYY-MM-DD, 'today', 'yesterday' or an offset like '-1'. Defaults to today.
        start_date: For several days, a range (not one call a day): a row a day, max 90.
        end_date: Range end, default today.
        days: Or days back to end_date.
    """
    if day_ranges.wants_range(start_date, end_date, days):
        return await _over_days("get_readiness", _readiness_day, start_date, end_date, days)
    return await _readiness_day(date)


# Set by the app's Today, which doesn't show the load focus, so it doesn't wait on a read for it.
without_load_focus: ContextVar[bool] = ContextVar("daash_without_load_focus", default=False)


async def _readiness_day(date: str | None = None, *, in_range: bool = False) -> dict[str, Any]:
    day = parse_date(date)
    if (suunto_user := _on_suunto()):
        return await _suunto_readiness(suunto_user, day)
    if (intervals_user := _on_intervals()):
        return await _intervals_readiness(intervals_user, day)
    if (polar_user := _on_polar()):
        return await _polar_readiness(polar_user, day)
    client = _official_client()
    if client is not None and client.alone:
        # Garmin's readiness score isn't shared through the official API; its
        # ingredients are, so this is Daash's own read of them.
        checked = await anyio.to_thread.run_sync(official_data.recovery, client.garmin_user_id, day)
        if not checked:
            return {"date": day, "source": OFFICIAL_SOURCE, "note": _official_nothing(day)}
        return {**checked, "source": OFFICIAL_SOURCE}
    (readiness, status, hrv, stats, sleep), warnings = await _gather(
        [
            ("readiness", lambda c: c.get_training_readiness(day)),
            ("training status", lambda c: c.get_training_status(day)),
            ("hrv", lambda c: c.get_hrv_data(day)),
            ("daily stats", lambda c: c.get_stats(day)),
            ("sleep", lambda c: c.get_sleep_data(day)),
        ]
    )
    if all(x is None for x in (readiness, status, hrv, stats, sleep)):
        return {"error": f"Garmin returned nothing for {day}.", "warnings": warnings}
    shaped = metrics.shape_readiness(day, readiness, status, hrv, stats, sleep, warnings)
    if isinstance(shaped, dict) and not shaped.get("load_focus") and not in_range and not without_load_focus.get():
        # Some accounts' training status leaves the load focus out; Garmin's
        # load-balance endpoint has it in the same shape.
        try:
            focus = metrics.load_focus(await _call(lambda c: c.get_training_four_week_load_balance(day)))
        except GarminError:
            raise
        except Exception:  # noqa: BLE001 - the rest of the answer stands without it
            focus = None
        if focus:
            shaped = {**shaped, "load_focus": focus}
    return shaped


@mcp.tool()
@tool_errors
async def get_fitness() -> dict[str, Any]:
    """Garmin's read on the user's current fitness, as markers rather than history.

    VO2 max and fitness age, predicted race times for 5k to marathon, lactate
    threshold heart rate and pace, endurance score, hill score, running
    economy (HRM 600 only) and running tolerance, each classified where Garmin does. Use it
    to set goals and training paces from evidence: "Garmin thinks you are a
    1:42 half today" beats asking. Also the heart
    rate and power zones set in Garmin, which workouts can target as "z2".
    """
    today = parse_date("today")
    month_ago = parse_date("-28")
    (vo2, race, lactate, endurance, hill, tolerance), warnings = await _gather(
        [
            ("vo2 max", lambda c: c.get_max_metrics(today)),
            ("race predictions", lambda c: c.get_race_predictions()),
            ("lactate threshold", lambda c: c.get_lactate_threshold(latest=True)),
            ("endurance score", lambda c: c.get_endurance_score(today)),
            ("hill score", lambda c: c.get_hill_score(today)),
            ("running tolerance", lambda c: c.get_running_tolerance(month_ago, today)),
        ]
    )
    economy_from = parse_date(f"-{running_economy.CURRENT_DAYS}")
    (ftp_raw, profile, hr_raw, power_raw, economy_raw), more = await _gather(
        [
            ("cycling ftp", lambda c: c.get_cycling_ftp()),
            ("weight", lambda c: c.get_user_profile()),
            ("heart rate zones", lambda c: c.get_heart_rate_zones()),
            ("power zones", lambda c: c.get_power_zones()),
            ("running economy", lambda c: running_economy.read(c, economy_from, today)),
        ]
    )
    ftp = cycling.shape_ftp(ftp_raw, cycling.weight_kg(profile))
    ride = {"cycling_ftp": ftp} if ftp else None
    # The zones the watch uses; a workout step can name one ("z2").
    own = drop_empty({
        "heart_rate": zones.heart_rate(hr_raw, "running"),
        "cycling_heart_rate": (lambda z: z if z and z.get("sport") == "cycling" else None)(zones.heart_rate(hr_raw, "cycling")),
        "power": zones.power(power_raw, "cycling"),
    })
    warnings = warnings + [w for w in more if not w.startswith(("weight", "power zones"))]
    economy = running_economy.latest(economy_raw)
    if all(x is None for x in (vo2, race, lactate, endurance, hill, tolerance)) and not ride and not own and not economy:
        return {"error": "Garmin returned no fitness data.", "warnings": warnings}
    return {
        **metrics.shape_fitness(vo2, race, lactate, endurance, hill, tolerance, warnings),
        **({"running_economy": economy} if economy else {}),
        **(ride or {}),
        **({"zones": own} if own else {}),
    }


FITNESS_TREND_MONTHS = 6
# Nov 24: as far back as Garmin has it. Ten years covers nearly every account.
MAX_FITNESS_TREND_MONTHS = 120
# Beyond this the markers come a value a quarter, so ten years stays readable.
QUARTERLY_AFTER_MONTHS = 24
# Garmin's race predictor refuses a range over a year; the other ranges are read the same way.
YEAR_DAYS = 364
# VO2 max beyond the last year: one 28-day read per sampled month, at most this many.
MAX_VO2_READS = 40


@mcp.tool()
@tool_errors
async def get_fitness_trends(months: int = FITNESS_TREND_MONTHS) -> dict[str, Any]:
    """Whether the user is getting fitter: Garmin's fitness markers month by month.

    VO2 max, predicted 5k, 10k, half and marathon times, lactate threshold
    pace and heart rate, endurance and hill score, running economy and cycling
    FTP, each a value per month with the change from first to now and whether
    it's improving, steady or declining. Alongside them, weight by month
    from the weigh-ins logged in Garmin Connect, with body fat and muscle
    where a scale records them. Use it for "am I getting fitter", "how's my
    fitness trending", "is my VO2 max going up", "has my half prediction come
    down" or "was I faster when I was lighter", and answer in writing: name
    the markers that moved and by how much, in plain terms. For weight, line
    the months up and say how the markers moved as weight changed, as a
    pattern rather than a cause. With no weigh-ins logged, say so and that
    weighing in through Garmin Connect or a Garmin scale is what fills it. For where they stand today, get_fitness
    is enough; for whether recovery is keeping up, get_recovery_trends.

    Args:
        months: Months back, this one included (1-120, 120 = all). Defaults to 6.
    """
    months = max(1, min(int(months), MAX_FITNESS_TREND_MONTHS))
    end = parse_date("today")
    end_day = date_cls.fromisoformat(end)
    start_day = end_day - timedelta(days=months * 30)
    start = start_day.isoformat()
    yearly = functools.partial(_by_year, start=start_day, end=end_day)
    economy_reads = _by_year(running_economy.read, start=max(start_day, running_economy.FIRST_DAY), end=end_day,
                             merge=lambda pieces: [row for piece in pieces for row in piece])
    (vo2, race, lactate, endurance, hill, ftp, weight, economy), warnings = await _gather(
        [
            ("vo2 max", _vo2_reads(start_day, end_day)),
            ("race predictions", yearly(lambda c, lo, hi: c.get_race_predictions(lo, hi, "monthly"))),
            ("lactate threshold", yearly(lambda c, lo, hi: c.get_lactate_threshold(
                latest=False, start_date=lo, end_date=hi, aggregation="monthly"), merge=_merge_lactate)),
            ("endurance score", yearly(lambda c, lo, hi: c.get_endurance_score(lo, hi))),
            ("hill score", yearly(lambda c, lo, hi: c.get_hill_score(lo, hi))),
            ("cycling ftp", yearly(lambda c, lo, hi: c.get_functional_threshold_power_range(
                lo, hi, sport="CYCLING", aggregation="monthly"))),
            ("weight", yearly(lambda c, lo, hi: c.get_body_composition(lo, hi), merge=_merge_weigh_ins)),
            ("running economy", economy_reads),
        ]
    )
    shaped = fitness_trends.shape(
        vo2=vo2, race=race, lactate=lactate, endurance=endurance, hill=hill, ftp=ftp, weight=weight,
        economy=economy,
        start=start, end=end, warnings=warnings, quarterly=months > QUARTERLY_AFTER_MONTHS,
    )
    if not set(shaped) - {"period", "how_to_read", "warnings"}:
        return {"error": "Garmin returned no fitness history for that period.", "warnings": warnings}
    return shaped


def _by_year(fetch: Callable[[Any, str, str], Any], *, start: date_cls, end: date_cls,
             merge: Callable[[list[Any]], Any] = list) -> Callable[[Any], Any]:
    """One read of a long range as year-long pieces, newest first, one after
    another so ten years is ten reads rather than a burst. A year or less is a
    single read, answered as Garmin gave it. An older piece that fails is left
    out; the newest failing fails the read."""
    spans: list[tuple[str, str]] = []
    hi = end
    while hi >= start:
        lo = max(start, hi - timedelta(days=YEAR_DAYS - 1))
        spans.append((lo.isoformat(), hi.isoformat()))
        hi = lo - timedelta(days=1)

    def run(c: Any) -> Any:
        if len(spans) == 1:
            return fetch(c, *spans[0])
        pieces: list[Any] = []
        for i, span in enumerate(spans):
            try:
                pieces.append(fetch(c, *span))
            except GarminError:
                raise
            except Exception:  # noqa: BLE001 - an older year Garmin can't answer
                if i == 0:
                    raise
        return merge(pieces)

    return run


def _merge_lactate(pieces: list[Any]) -> dict[str, Any]:
    """Lactate threshold's yearly pieces as one: its speed and heart-rate lists side by side."""
    maps = [p for p in pieces if isinstance(p, Mapping)]
    return {key: [p.get(key) for p in maps] for key in ("speed", "heart_rate")}


def _merge_weigh_ins(pieces: list[Any]) -> dict[str, Any]:
    """Body composition's yearly pieces as one weight list, each weigh-in once."""
    seen: set[tuple[Any, Any]] = set()
    rows: list[Any] = []
    for p in pieces:
        for row in (p.get("dateWeightList") or []) if isinstance(p, Mapping) else []:
            key = (row.get("calendarDate") or row.get("date"), row.get("weight")) if isinstance(row, Mapping) else (id(row), None)
            if key not in seen:
                seen.add(key)
                rows.append(row)
    return {"dateWeightList": rows}


def _vo2_reads(start: date_cls, end: date_cls) -> Callable[[Any], list[Any]]:
    """VO2 max over the range. Garmin serves it 28 days at a time: the whole of
    a year or less, and beyond that the last 28 days of sampled months (every
    month, or every few for a long look back), since one value a month or a
    quarter is what the answer shows."""
    if (end - start).days <= 366:
        return _chunked(lambda c, lo, hi: c.get_max_metrics_range(lo, hi), start, end)
    month_ends: list[date_cls] = []
    cursor = end
    while cursor >= start:
        month_ends.append(cursor)
        cursor = cursor.replace(day=1) - timedelta(days=1)
    step = max(1, -(-len(month_ends) // MAX_VO2_READS))
    spans = [(max(start, e - timedelta(days=RANGE_CHUNK_DAYS - 1)).isoformat(), e.isoformat()) for e in month_ends[::step]]
    return _spans_read(lambda c, lo, hi: c.get_max_metrics_range(lo, hi), spans)


RECOVERY_WEEKS = 4
MAX_RECOVERY_WEEKS = 12
# Garmin's daily ranges answer a month at a time.
RANGE_CHUNK_DAYS = 28


def _chunked(fetch: Callable[[Any, str, str], Any], start: date_cls, end: date_cls) -> Callable[[Any], list[Any]]:
    """One read of a long range, as the 28-day pieces Garmin allows, fetched
    side by side: six months of VO2 max was seven reads one after another."""
    spans: list[tuple[str, str]] = []
    lo = start
    while lo <= end:
        hi = min(lo + timedelta(days=RANGE_CHUNK_DAYS - 1), end)
        spans.append((lo.isoformat(), hi.isoformat()))
        lo = hi + timedelta(days=1)
    return _spans_read(fetch, spans)


# Dec 13: one pool for every long range's pieces, kept, rather than a new
# pool (and threads) per read. Each new thread opened its own SQLite
# connection for the Garmin cache, used it once, and dropped it.
SPAN_THREADS = 24
_SPAN_POOL = ThreadPoolExecutor(max_workers=SPAN_THREADS, thread_name_prefix="garmin-spans")


def _spans_read(fetch: Callable[[Any, str, str], Any], spans: list[tuple[str, str]]) -> Callable[[Any], list[Any]]:
    """Read each (from, to) span side by side and put the rows together."""
    def run(c: Any) -> list[Any]:
        read = tracing.carried(lambda span: fetch(c, *span))
        pieces: list[Any] = []
        # At most READS_AT_ONCE of one read's pieces at a time, as before.
        for at in range(0, len(spans), READS_AT_ONCE):
            pieces.extend(_SPAN_POOL.map(read, spans[at:at + READS_AT_ONCE]))
        rows: list[Any] = []
        for got in pieces:
            if isinstance(got, dict):
                got = got.get("hrvSummaries") or []
            rows.extend(got or [])
        return rows

    return run


@mcp.tool()
@tool_errors
async def get_recovery_trends(weeks: int = RECOVERY_WEEKS) -> dict[str, Any]:
    """How the user is recovering across weeks, beside the training that caused it.

    Week by week: overnight HRV, resting heart rate, sleep hours and score,
    Body Battery peak and stress, next to training load, run km and sessions,
    plus the last two weeks day by day and any marker that has moved off its
    usual range (resting HR up, HRV down, short sleep, a jump in load). Use it
    for "am I recovering well", "is this block too much" or "why do I feel
    flat". For whether to train hard today, get_readiness is the one.

    Args:
        weeks: Weeks to look back, including this one (1-12). Defaults to 4.
    """
    weeks = max(1, min(int(weeks or RECOVERY_WEEKS), MAX_RECOVERY_WEEKS))
    today = date_cls.fromisoformat(parse_date("today"))
    start = training_plan.monday_of(today) - timedelta(weeks=weeks - 1)
    s, e = start.isoformat(), today.isoformat()
    (hrv, rhr, sleep, battery, stress, activities), warnings = await _gather(
        [
            ("hrv", _chunked(lambda c, a, b: c.get_hrv_data_range(a, b), start, today)),
            ("resting heart rate", lambda c: c.get_rhr_daily(s, e)),
            ("sleep", lambda c: c.get_sleep_daily(s, e)),
            ("body battery", _chunked(lambda c, a, b: c.get_body_battery(a, b), start, today)),
            ("stress", lambda c: c.get_weekly_stress(e, weeks + 1)),
            ("activities", lambda c: c.get_activities_by_date(s, e)),
        ]
    )
    if all(not x for x in (hrv, rhr, sleep, battery, stress)):
        return {"error": f"Garmin returned no recovery data from {s} to {e}.", "warnings": warnings}
    return recovery.shape_trends(start, today, hrv, rhr, sleep, battery, stress, activities, warnings)


MAX_SHOE_LOOKUPS = 10


# Activity types a run or ride can be changed to, by the key Garmin uses.
_ACTIVITY_TYPES = (
    "running", "trail_running", "treadmill_running", "track_running", "indoor_running",
    "cycling", "road_biking", "mountain_biking", "gravel_cycling", "indoor_cycling", "virtual_ride",
    "walking", "hiking", "lap_swimming", "open_water_swimming", "strength_training",
)


class ActivityError(Exception):
    """A change to a recorded activity that can't be made as asked, said plainly."""


def _match_shoe(shoes: list[Mapping[str, Any]], wanted: str) -> Mapping[str, Any]:
    key = wanted.strip().lower()
    named = [(g, (gear.name_of(g) or "").lower(), (gear.model_of(g) or "").lower()) for g in shoes]
    exact = [g for g, n, m in named if key in (n, m)]
    found = exact or [g for g, n, m in named if key in n or key in m]
    if len(found) == 1:
        return found[0]
    names = ", ".join(sorted(gear.name_of(g) or "unnamed" for g in (found or shoes)))
    if found:
        raise ActivityError(f"More than one pair matches {wanted!r}: {names}. Say which.")
    raise ActivityError(f"No active shoes match {wanted!r}. The user's shoes: {names or 'none set up in Garmin'}.")


@mcp.tool()
@tool_errors
async def update_activity(
    activity_id: int,
    name: str | None = None,
    notes: str | None = None,
    shoes: str | None = None,
    activity_type: str | None = None,
) -> dict[str, Any]:
    """Change a recorded run or ride: its name, notes, shoes or type. Pass only what changes; the answer says what each was.

    Args:
        activity_id: From get_activities.
        name: The new title.
        notes: Replaces the notes; read them with get_activity_details to add to them.
        shoes: A pair's name from get_shoes, replacing any on it; "none" takes them off.
        activity_type: e.g. trail_running, treadmill_running, track_running, indoor_cycling, walking.
    """
    if all(v is None for v in (name, notes, shoes, activity_type)):
        return {"error": "Nothing to change: pass a name, notes, shoes or an activity_type."}
    current = await _call(lambda c: c.get_activity(activity_id)) or {}
    if not current:
        return {"error": f"No activity {activity_id} in Garmin. Find its id with get_activities."}
    done: dict[str, Any] = {}

    if name is not None:
        title = name.strip()
        if not title:
            return {"error": "A name can't be empty."}
        await _call(lambda c: c.set_activity_name(activity_id, title[:120]))
        done["name"] = {"was": current.get("activityName"), "now": title[:120]}

    if notes is not None:
        before = first_present(current, "description") or (current.get("summaryDTO") or {}).get("description")
        await _call(lambda c: c.set_activity_description(activity_id, notes[:2000]))
        done["notes"] = {"was": before, "now": notes[:2000]}

    if activity_type is not None:
        key = activity_type.strip().lower().replace(" ", "_").replace("-", "_")
        if key not in _ACTIVITY_TYPES:
            return {"error": f"Activity types: {', '.join(_ACTIVITY_TYPES)}.", **({"done": done} if done else {})}
        types = await _call(lambda c: c.get_activity_types()) or []
        row = next((t for t in types if isinstance(t, Mapping) and t.get("typeKey") == key), None)
        if not row:
            return {"error": f"Garmin doesn't list the type {key}.", **({"done": done} if done else {})}
        await _call(lambda c: c.set_activity_type(activity_id, row["typeId"], key, row.get("parentTypeId")))
        done["activity_type"] = {"was": (current.get("activityTypeDTO") or {}).get("typeKey"), "now": key}

    if shoes is not None:
        on = [g for g in (await _call(lambda c: c.get_activity_gear(activity_id)) or [])
              if isinstance(g, Mapping) and gear.is_shoe(g)]
        target = None
        if shoes.strip().lower() not in ("none", "no shoes", ""):
            number = await _call(
                lambda c: getattr(c, "profile_id", None) or (c.get_device_last_used() or {}).get("userProfileNumber")
            )
            mine = [g for g in (await _call(lambda c: c.get_gear(number)) or [])
                    if isinstance(g, Mapping) and gear.is_shoe(g)
                    and str(g.get("gearStatusName") or "active").lower() != "retired"]
            target = _match_shoe(mine, shoes)
        for g in on:
            if not target or g.get("uuid") != target.get("uuid"):
                await _call(lambda c, u=g.get("uuid"): c.remove_gear_from_activity(u, activity_id))
        if target and not any(g.get("uuid") == target.get("uuid") for g in on):
            await _call(lambda c: c.add_gear_to_activity(target["uuid"], activity_id))
        done["shoes"] = {"was": [gear.name_of(g) for g in on] or None, "now": gear.name_of(target) if target else None}

    return {"activity_id": activity_id, "changed": done}


@mcp.tool()
@tool_errors
async def get_shoes() -> dict[str, Any]:
    """The user's running shoes and how far each pair has gone.

    For each active pair: km so far, runs, the limit set in Garmin (or a
    typical 650 km when none is set) and km left, km in the last four weeks,
    when it was last worn, and whether Garmin adds it to new runs by default.
    Pairs near the end of their life are flagged. Retired pairs are listed
    by name and km. Use it for "do I need new shoes" or "which shoes do I run
    in most".
    """
    number = await _call(
        lambda c: getattr(c, "profile_id", None) or (c.get_device_last_used() or {}).get("userProfileNumber")
    )
    if not number:
        return {"error": "Garmin didn't say which profile the shoes belong to. Try again shortly."}
    (items, defaults), warnings = await _gather(
        [("gear", lambda c: c.get_gear(number)), ("default gear", lambda c: c.get_gear_defaults(number))]
    )
    shoes = [g for g in (items or []) if isinstance(g, Mapping) and gear.is_shoe(g)]
    if not shoes:
        return {"shoes": [], "note": "No shoes are set up in Garmin Connect. They're added under Gear in the app."}
    active = [g for g in shoes if str(g.get("gearStatusName") or "active").lower() != "retired"]
    retired = [g for g in shoes if g not in active]
    by_default = gear.running_default(defaults)
    today = date_cls.fromisoformat(parse_date("today"))

    token = units.use(await _in_miles())
    try:
        shown = []
        for item in active[:MAX_SHOE_LOOKUPS]:
            uuid = str(item.get("uuid") or "")
            (stats, runs), more = await _gather(
                [("shoe stats", lambda c: c.get_gear_stats(uuid)),
                 ("shoe runs", lambda c: c.get_gear_activities(uuid, 50))]
            ) if uuid else ((None, None), [])
            warnings.extend(more)
            shown.append(gear.shape_shoe(item, stats, runs, uuid in by_default, today))

        retired_shown = []
        for item in retired[:MAX_SHOE_LOOKUPS]:
            uuid = str(item.get("uuid") or "")
            (stats,), more = await _gather([("shoe stats", lambda c: c.get_gear_stats(uuid))]) if uuid else ((None,), [])
            warnings.extend(more)
            retired_shown.append(drop_empty({"name": gear.name_of(item), "km": km((stats or {}).get("totalDistance"), 0),
                                             "retired": str(item.get("dateEnd") or "")[:10] or None}))

        # The km fields stay kilometres (the model does its sums in them). The sentences are what a person hears.
        return drop_empty({
            "shoes": sorted(shown, key=lambda x: -(x.get("km_last_4_weeks") or 0)),
            "retired": retired_shown or None,
            "warnings": sorted(set(warnings)) or None,
            "note": gear.life_note(units.miles()),
        })
    finally:
        units.reset(token)


@mcp.tool()
@tool_errors
async def update_shoes(shoes: str, retire: bool = False, limit_km: float | None = None) -> dict[str, Any]:
    """Add a pair of running shoes to Garmin, or retire one; a retired pair keeps its km.

    Args:
        shoes: A pair's name from get_shoes to retire; to add, brand and model, e.g. "Asics Metaspeed Tokyo".
        retire: True retires that pair; otherwise it is added.
        limit_km: For a new pair, the km at which it counts as worn out.
    """
    wanted = (shoes or "").strip()
    if not wanted:
        return {"error": "Say which shoes."}
    number = await _call(
        lambda c: getattr(c, "profile_id", None) or (c.get_device_last_used() or {}).get("userProfileNumber")
    )
    mine = [g for g in (await _call(lambda c: c.get_gear(number)) or []) if isinstance(g, Mapping) and gear.is_shoe(g)]
    active = [g for g in mine if str(g.get("gearStatusName") or "active").lower() != "retired"]

    if retire:
        target = _match_shoe(active, wanted)
        uuid = str(target.get("uuid") or "")
        today = parse_date("today")
        # Garmin Connect retires a pair by saving it back with its status and
        # end date changed; everything else is sent as it came.
        body = {**target, "gearStatusName": "retired", "dateEnd": f"{today}T00:00:00.0"}
        await _call(lambda c: c.client.put("connectapi", f"/gear-service/gear/{uuid}", json=body, api=True))
        again = [g for g in (await _call(lambda c: c.get_gear(number)) or []) if isinstance(g, Mapping)]
        now = next((g for g in again if str(g.get("uuid")) == uuid), {})
        if str(now.get("gearStatusName") or "").lower() != "retired":
            return {"error": (f"Garmin didn't take the change: {gear.name_of(target)} is still active. "
                              "It can be retired in Garmin Connect under Gear.")}
        return {"retired": gear.name_of(target), "on": today,
                "note": "Its km stay with it, listed under retired in get_shoes."}

    same = [g for g in active if wanted.lower() in gear.name_of(g).lower() or gear.name_of(g).lower() in wanted.lower()]
    if same:
        return {"error": f"{gear.name_of(same[0])} is already in Garmin. To add another pair, give it a different name."}
    words = wanted.split()
    brand, model = (words[0], " ".join(words[1:])) if len(words) > 1 else (wanted, wanted)
    made = await _call(lambda c: c.create_gear(
        "SHOES", brand, model, wanted[:60], parse_date("today"),
        max_usage_distance_km=float(limit_km) if limit_km else None, activity_type_keys=["running"],
    ))
    return drop_empty({
        "added": wanted[:60], "limit_km": limit_km,
        "uuid": (made or {}).get("uuid") if isinstance(made, Mapping) else None,
        "note": "Garmin now offers it for new runs. To put it on earlier runs, use update_activity.",
    })


# --------------------------------------------------------------------------
# Plan view
# --------------------------------------------------------------------------


@mcp.tool()
@tool_errors
async def get_plan_chart(weeks_back: int = 1, weeks_forward: int = 1) -> Any:
    """Draw the training plan as an image, to show in the conversation.

    Returns a picture of the weeks around today: each day's completed sessions
    beside what was planned, coloured by activity, sized by time. Use it when
    the user wants to see their plan rather than read a list.

    Args:
        weeks_back: Completed weeks to include before this one. Defaults to 1.
        weeks_forward: Weeks to show ahead. Defaults to 1.
    """
    from mcp.server.mcpserver import Image

    from .chart import build

    miles = await _in_miles()
    back, forward = max(0, min(int(weeks_back), 6)), max(0, min(int(weeks_forward), 4))

    def draw() -> bytes:
        # The picture is drawn on a worker thread, which does not inherit the request's unit.
        token = units.use(miles)
        try:
            return build(back, forward)
        finally:
            units.reset(token)

    png = await anyio.to_thread.run_sync(draw)
    return Image(data=png, format="png")


# --------------------------------------------------------------------------
# Status
# --------------------------------------------------------------------------


# --------------------------------------------------------------------------
# Daash Crews
# --------------------------------------------------------------------------

CREW_NOTE = (
    "The user is looking at their crew's week as an interactive card. Don't redraw it: "
    "say in a sentence or two which runs they could do together and who with. Answer "
    "follow-up questions about the crew from this result, in a line, without calling "
    "get_crew again unless a day has passed or they ask to see it afresh. Matches "
    "are runs already planned on the same day: don't suggest moving anyone's run to "
    "make one unless the user asks. The crew's club run is a fixture, not a match. "
    "Never share a crew member's details outside the crew."
)


async def _read_my_week() -> None:
    """Bring the asking member's own runs up to date from their plan, at most daily.

    The crew normally learns someone's week when they look at their plan. Right
    after joining, or after days away, that hasn't happened, and their own row
    would say "no week yet" on the very card they're looking at.
    """
    if not crews.available() or crews.my_week_read_on() == clock.today().isoformat():
        return
    try:
        plan = await get_plan.__wrapped__()
        member = crews.current()
        if member is not None and isinstance(plan, dict) and "error" not in plan:
            crews.capture(member.key, plan)
    except Exception:  # noqa: BLE001 - the card still draws, with what the crew had
        log.debug("could not read the member's own week for the crew", exc_info=True)


async def _crew_card(week_of: str | None = None) -> dict[str, Any]:
    day = date_cls.fromisoformat(parse_date(week_of)) if week_of else None
    if crews.available() and not crews.in_crew():
        # Said before reading their Garmin week, which nothing would keep.
        raise crews.CrewError("You're not in a crew. Join one with the code a friend sent, or start one.")
    await _read_my_week()
    card = _with_page_url(crews.week(day))
    note = CREW_NOTE
    crew = card.get("crew") or {}
    # Said here as well as in update_crew's description: a chat that kept an
    # older copy of the tool list doesn't know the argument is there.
    if crew.get("page_url"):
        note += (
            f" The crew's page is on, at {crew['page_url']}: give it when the group wants the week as a link. "
            "Friends without Garmin or Daash join from that page: they tap Add your easy runs, pick their usual "
            "slots and a name and PIN, and show as \"by hand\", matched like everyone else. They change "
            "their own runs there, whether they do the club run included: Edit my runs on that page."
        )
    elif crew.get("you_started_it"):
        note += (
            " The user started this crew, so they can turn on a web page of its week for the group: "
            "update_crew with group_link \"on\" (it takes that argument even if an older copy of its "
            "description doesn't show it). It asks first, then call again with confirm=true. That page is "
            "also how friends without Garmin or Daash join the crew's week: they add their easy runs there."
        )
    if not _CARDS.get():
        note = note.replace(
            "The user is looking at their crew's week as an interactive card. Don't redraw it: "
            "say in a sentence or two which runs they could do together and who with.",
            "This app doesn't show Daash's cards: the user sees only what you write. Say in a sentence "
            "or two which runs they could do together and who with, and show the week as a short table "
            "(day, who's running, what) if they ask to see it.",
        )
    return {"for_the_assistant": note, **card}


# Where the hosted server answers, for a crew page's address.
CREW_PAGE_BASE = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/") or "https://mcp.garmin.daash.run"


def crew_page_url(link: str) -> str:
    return f"{CREW_PAGE_BASE}/crew/{link}"


def _with_page_url(card: dict[str, Any]) -> dict[str, Any]:
    crew = dict(card.get("crew") or {})
    link = crew.pop("link", None)
    if link:
        crew["page_url"] = crew_page_url(link)
    return {**card, "crew": crew}


async def _weekly_email_test(user_token: str) -> dict[str, Any]:
    """The Monday email, to this account's own address, now: for trying it before it goes to anyone."""
    from . import support_mail, weekly

    user = await anyio.to_thread.run_sync(store.get_user, user_token)
    email = await anyio.to_thread.run_sync(store.email_for, user_token)
    if not user or not email or not user.email_hash:
        return {"error": "This connection has no email address kept, so there's nowhere to send it."}
    if not support_mail.can_send():
        return {"error": "Email isn't set up on this server."}
    today = date_cls.fromisoformat(parse_date("today"))
    monday = today + timedelta(days=(7 - today.weekday()) % 7)
    from . import native

    answer = await get_plan()
    said = weekly.summary(answer, monday, native.leading_frame(answer, user.email_hash, monday))
    if not said:
        return {"error": f"Nothing to say for the week of {monday}: nothing done last week and nothing planned."}
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    link = f"{base}/email/unsubscribe?u={user.email_hash}&s={store.unsubscribe_signature(user.email_hash)}"
    from . import hosted

    # The same email the weekly send makes (Nov 16): its links into the app,
    # with a fresh sign-in code, and into the chat.
    subject, text, page_html = await anyio.to_thread.run_sync(
        hosted.weekly_message, base, user_token, user.email_hash, said, monday.isoformat())
    try:
        await anyio.to_thread.run_sync(functools.partial(support_mail.send_weekly, kind="test"),
                                       email, subject, text, page_html, link)
    except OSError:
        return {"error": "The email didn't send. Try again in a minute."}
    return {"sent_to": user.email_masked, "as_of_monday": monday.isoformat(), "subject": subject}


def _friends_action(action: str, emails: str) -> dict[str, Any]:
    entries = [e.strip() for e in (emails or "").split(",")]
    named = [e for e in entries if "@" in e]
    crew = action == "add_friends" and "crew" in (e.lower() for e in entries)
    if action != "friends" and not named and not crew:
        return {"error": "Give the addresses in `emails`, separated by commas, or 'crew' for everyone in your crew."}
    if action == "add_friends":
        changed = store.add_friends([(e, mask_email(e) or "hidden") for e in named])
        if crew:
            try:
                changed += store.add_friends_by_fingerprint(crews.crewmates())
            except crews.CrewError as exc:
                return {"error": str(exc)}
    elif action == "remove_friends":
        changed = store.remove_friends(named)
    else:
        changed = 0
    analytics.forget_friends()
    listed = [masked for _, masked in store.friends()]
    return drop_empty({
        "friends": listed, "count": len(listed),
        "added": changed if action == "add_friends" else None,
        "removed": changed if action == "remove_friends" else None,
        "note": "Each one's PostHog profile is marked friend from their next use of Daash, "
                "so the friends cohort fills as they come back.",
    })


@mcp.tool()
@tool_errors
async def garmin_official(action: str = "status", date: str = "tomorrow", emails: str = "") -> dict[str, Any]:
    """Preview: Daash on Garmin's official API, tried with your own account first.

    Args:
        action: "status" says whether this account is connected and what
            Garmin has sent so far; "connect" gives a link to approve Daash on
            Garmin's own sign-in page; "test_workout" sends an easy 20-minute
            run through Garmin's Training API, scheduled on `date`;
            "disconnect" says what ending the official link loses, and
            "disconnect_confirmed" then ends it and deletes what Garmin sent;
            "activities" reads the recent activities Garmin sent, with splits
            and laps; "days" reads each recent day's sleep, HRV, resting heart
            rate, stress, Body Battery, steps and VO2 max; "official_only"
            answers the day, sleep and activity tools from Garmin's official
            API alone, and "both" goes back to Garmin Connect for them;
            "calendar" asks Garmin's Training API what is scheduled from
            `date` for the following six weeks, to see whether it lists only
            what Daash scheduled or everything on the calendar;
            "weekly_email" sends this account's Monday email to its own
            address now, as it would go out next Monday; "friends" lists
            Bart's friends using Daash, and "add_friends" or
            "remove_friends" changes that list from `emails`. A friend's
            PostHog profile is marked friend, for the friends cohort.
        date: For test_workout, the day to schedule it on.
        emails: For add_friends and remove_friends, addresses separated by
            commas; "crew" among them adds everyone in your crew on Daash.
    """
    user_token = official.current()
    action = (action or "status").strip().lower()
    if action == "weekly_email" and user_token:
        return await _weekly_email_test(user_token)
    if action in ("friends", "add_friends", "remove_friends"):
        return _friends_action(action, emails)
    if user_token is None or not official.configured():
        return {"error": "Garmin's official API is only on the hosted server, once it's set up there."}
    if action in ("status", "connect"):
        found = await anyio.to_thread.run_sync(official.status, user_token)
        if action == "connect" and found.get("connected"):
            found["note"] = "Already connected. Say 'disconnect' first to connect a different Garmin account."
        return found
    if action in ("official_only", "both"):
        on = action == "official_only"
        if not await anyio.to_thread.run_sync(store.set_official_only, user_token, on):
            return {"error": "Not connected to Garmin's official API yet. Use action 'connect' first."}
        return {"official_only": on, "note": (
            "get_daily_summary, get_sleep_data, get_activities and get_activity_details now answer only from "
            "Garmin's official API, and workouts, scheduling and plans go through Garmin's Training API. "
            "The calendar and the workout list show what Daash wrote through it; readiness, fitness, "
            "heart rate and gear still use Garmin Connect." if on else
            "Back to Garmin Connect for every tool.")}
    if action == "calendar":
        start = parse_date(date if date != "tomorrow" else "today")
        end = (date_cls.fromisoformat(start) + timedelta(weeks=6)).isoformat()
        try:
            return await anyio.to_thread.run_sync(official.scheduled, user_token, start, end)
        except official.OfficialError as exc:
            return {"error": str(exc)}
    if action in ("activities", "days"):
        found = await anyio.to_thread.run_sync(official.read, user_token, action)
        if found is None:
            return {"error": "Not connected to Garmin's official API yet. Use action 'connect' first."}
        return {action: found, "source": "Garmin's official API: only what Garmin has pushed since connecting.",
                "note": None if found else "Nothing yet: Garmin sends data when the watch syncs."}
    if action == "disconnect":
        # Nov 4: one call freed a place under Garmin's connection limit, and
        # while that limit is full the link can't be made again. So it takes
        # two: this one only says what would go.
        return {"confirm_needed": True, "note": (
            "Ending the official link can't be undone while Garmin's limit on new connections is "
            "full: this account couldn't link again until Garmin raises it, and what Garmin has sent "
            "is deleted. Tell the person that and ask. Only if they say yes, call again with action "
            "'disconnect_confirmed'.")}
    if action == "disconnect_confirmed":
        person = store.get_user(user_token)
        route = "password" if store.has_connect(user_token) else "official"
        gone = await anyio.to_thread.run_sync(official.disconnect, user_token)
        if gone:
            # Was official_disconnected with no person on it (never fired): now
            # the one disconnect event, counted against the person (Nov 13).
            analytics.disconnected(person.email_hash or user_token if person else user_token, "chat", route,
                                   "official_link", person.created_at if person else None)
        return {"disconnected": gone}
    if action == "test_workout":
        model, summary, _ = build_workout(
            "Daash test: easy 20 min", "running",
            [{"type": "warmup", "duration_seconds": 300}, {"type": "interval", "duration_seconds": 900},
             {"type": "cooldown", "duration_seconds": 300}],
            description="Sent through Garmin's official Training API.",
        )
        workout = official.training_workout(model, "running")
        try:
            sent = await anyio.to_thread.run_sync(official.send_workout, user_token, workout, parse_date(date))
        except official.OfficialError as exc:
            return {"error": str(exc)}
        return {**sent, "summary": summary, "note": "Sync the watch to see it."}
    return {"error": f"Unknown action {action!r}. Use status, connect, activities, days, calendar, official_only, both, test_workout or disconnect."}


@_app_tool(CREW_VIEW)
@tool_errors
async def get_crew(week_of: str | None = None) -> dict[str, Any]:
    """The user's Daash crew this week: who is running when, and which runs they could do together.

    A crew is a few friends, mostly using Daash. Each member's easy and long runs
    (day and distance) and the crew's standing club run are pooled;
    hard sessions show only as "hard". Matches are easy or long runs already
    planned on the same day at a usual time they share, whatever their pace; nobody's run is
    moved to make one. An easy and a long run match too ("mixed"): they share
    the shorter run.

    Call it when the user asks about the crew as a whole: "who's running this
    week", "show the crew", "post the crew's week to the group" (the answer's
    group_message is the week as a calendar, ready to paste into WhatsApp or
    Messenger). It draws a card, so for a question about one day or one
    person ("is anyone running Sunday", "is Tom in on Wednesday") answer in a
    line from the card already in the chat; call again only if there isn't
    one or a day has passed. Never call it together with get_plan: a question
    about the user's own training is get_plan's alone. A member's runs are as of the last time
    they looked at their own plan ("updated_on"). If the user isn't in a crew
    it says so: join_crew is how they join or start one. crew.page_url, when
    the crew's starter has turned its page on (update_crew group_link), is a
    link anyone in the group can open any time to see this week and next, and
    where friends without Garmin or Daash add their easy runs ("by hand").

    Args:
        week_of: Any date in the week to show. Defaults to this week, or on a
            Sunday to the week ahead.
    """
    return await _crew_card(week_of)


@_app_tool(CREW_VIEW)
@tool_errors
async def join_crew(
    your_name: str,
    code: str | None = None,
    start_new_crew: bool = False,
    crew_name: str | None = None,
    usual_times: list[str] | None = None,
    goes_to_club_run: bool | None = None,
    club_run_day: str | None = None,
    club_run_time: str | None = None,
    club_run_km: float | None = None,
    club_run_place: str | None = None,
) -> dict[str, Any]:
    """Join a friend's Daash crew with the invite code they sent, or start a new crew.

    A Daash crew is a few friends: it shows them each other's easy and long
    runs for the week and points out the days they're already running the
    same kind of run, so they can run together. This joins with Daash; a
    friend without Garmin or Daash adds their easy runs on the crew's page
    link instead (see get_crew). Before joining,
    tell the user plainly what the crew will see: their chosen name, usual
    running times, and the day and distance of their easy and long
    runs for the next two weeks; hard sessions show only as "hard", and
    nothing else from Garmin is shared. Ask for anything missing below rather
    than guessing.

    Args:
        your_name: What the crew calls the user, e.g. "Bart".
        code: The invite code, like "DC-7Q4M", to join a friend's crew.
        start_new_crew: True to start a crew instead of joining one.
        crew_name: Optional, when starting: what the card calls the crew. Left
            out, it is named after the user ("Bart's crew"); the crew can
            rename it later.
        usual_times: When the user usually runs: mornings, afternoons or
            evenings, on weekdays or at weekends, as any of weekday_morning,
            weekday_afternoon, weekday_evening, weekend_morning,
            weekend_afternoon, weekend_evening ("mornings" alone means weekday
            and weekend; a lunchtime run is an afternoon). Garmin's calendar
            has days but no times, so this is how runs on the same day are
            matched by time.
        goes_to_club_run: Whether the user usually goes to the crew's club run.
        club_run_day: Optional, when starting: if the crew already runs
            together on a set day every week (a club run), its day, e.g.
            "fri". That run shows on everyone's week but is never offered as
            a match: the crew is for syncing the other days.
        club_run_time: Its start time, "HH:MM", e.g. "06:45".
        club_run_km: Its distance in km, e.g. 4.3.
        club_run_place: Where it starts, a few words.
    """
    club = crews._clean_club(club_run_day, club_run_time, club_run_km, club_run_place)
    if code:
        joined = crews.join(code, your_name, usual_times, goes_to_club_run)
        action = "joined"
    elif start_new_crew or crew_name:
        joined = crews.start(crew_name, your_name, usual_times, club, goes_to_club_run)
        action = "started"
    else:
        raise crews.CrewError("Give the invite code a friend sent, or say the user wants to start a new crew.")
    card = await _crew_card()
    card["just"] = {
        "action": action, "crew": joined["crew"], "code": joined["code"],
        "next": (
            "Their own runs are on the card already, and stay current each time they look at "
            "their plan. " + (
                f"Share the code {joined['code']} with friends to invite them." if action == "started" else ""
            )
        ).strip(),
    }
    return card


@mcp.tool()
@tool_errors
async def update_crew(
    your_name: str | None = None,
    usual_times: list[str] | None = None,
    goes_to_club_run: bool | None = None,
    crew_name: str | None = None,
    club_run_day: str | None = None,
    club_run_time: str | None = None,
    club_run_km: float | None = None,
    club_run_place: str | None = None,
    remove_member: str | None = None,
    group_link: str | None = None,
    confirm: bool = False,
) -> dict[str, Any]:
    """Change the user's details in their Daash crew, or the crew's own settings.

    Anyone can change their own name, usual times and whether they go to the
    club run. Whoever started the crew can also rename it, set or change its
    club run, and remove a member by name. Only pass what changes.

    Args:
        your_name: A new name for the user in the crew.
        usual_times: When the user usually runs, as for join_crew.
        goes_to_club_run: Whether the user usually goes to the club run.
        crew_name: A new name for the crew.
        club_run_day: The club run's day, e.g. "fri"; with the time, km and
            place below. Pass "none" to drop the club run.
        club_run_time: Its start time, "HH:MM".
        club_run_km: Its distance in km.
        club_run_place: Where it starts.
        remove_member: The name of a member to take out of the crew.
        group_link: The crew's page: "on" for a link the group can open any
            time to see this week and next, "new" to replace it with a fresh
            one (the old stops working), "off" to stop it. Only whoever
            started the crew can change it. Before "on" or "new", tell the
            user that anyone with the link can see members' first names, the
            days they run, the time of day and easy, long or hard, and get
            their yes; then call again with confirm=true. Give them the
            page_url to pin in the group chat's description.
        confirm: True once the user has agreed to the link, as above.
    """
    if group_link is not None:
        choice = str(group_link).strip().lower()
        if choice not in ("on", "new", "off"):
            return {"error": 'group_link is "on", "new" or "off".'}
        if choice != "off" and not confirm:
            return {
                "needs_confirmation": (
                    "Anyone with the crew's link will be able to see members' first names, the days "
                    "they run this week and next, the time of day and easy, long or hard: never pace "
                    "or anything else. Ask the user, then call again with confirm=true."
                )
            }
        link = crews.set_link(choice != "off", renew=choice == "new")
        if not link:
            return {"group_link": "off", "next": "The old link no longer works."}
        return {
            "group_link": "on", "page_url": crew_page_url(link),
            "next": "Give the user the page_url to pin in the group chat's description. It updates as members look at their plans.",
        }
    club: dict[str, Any] | None = None
    if club_run_day and str(club_run_day).strip().lower() == "none":
        club = {}
    else:
        club = crews._clean_club(club_run_day, club_run_time, club_run_km, club_run_place)
    done = crews.update(your_name, usual_times, goes_to_club_run, crew_name, club, remove_member)
    return {**done, "next": "Show the crew with get_crew if the user wants to see it."}


@mcp.tool()
@tool_errors
async def leave_crew(confirm: bool = False) -> dict[str, Any]:
    """Leave the user's Daash crew, deleting what it kept of their runs.

    The crew stops seeing their runs at once. The last person to leave deletes
    the crew. Ask the user before calling it with confirm=true.

    Args:
        confirm: Must be true, after the user has said to leave.
    """
    if not confirm:
        return {"error": "Ask the user to confirm leaving the crew, then call again with confirm=true."}
    return crews.leave()


# --------------------------------------------------------------------------
# What the coach knows, and race targets (Dec 5, coach_memory.py)
# --------------------------------------------------------------------------

def _note_person() -> str | None:
    """Whose lines these are: the email fingerprint, or the token without one (as the app's coach keys them)."""
    token = official.current()
    if not token or token == "local":
        return None
    try:
        user = store.get_user(token)
    except Exception:  # noqa: BLE001 - no store here: nobody to remember for
        return None
    return (user.email_hash if user and user.email_hash else None) or token


NOTE_NEED = {"error": "What the coach knows is kept on the hosted Daash connector, for a signed-in account."}


@mcp.tool()
@tool_errors
async def get_coach_notes() -> dict[str, Any]:
    """What the Daash coach knows about the user: up to 12 short lines they agreed to keep (goal
    times, paces they trust, niggles, days they can't run). The in-app coach reads them before every
    answer, ahead of Garmin's estimates. Read them before advising on race pacing or targets."""
    person = _note_person()
    if not person:
        return dict(NOTE_NEED)
    kept = coach_memory.lines(person)
    return {"lines": [{"line": x["id"], "text": x["text"]} for x in kept], "max_lines": coach_memory.MAX_LINES,
            "max_chars": coach_memory.MAX_CHARS, **(await store.store_async(niggle_tools.read, person))}


@mcp.tool()
@tool_errors
async def update_coach_notes(note: str | None = None, line: int | None = None, forget: bool = False,
                             niggle: dict[str, Any] | None = None) -> dict[str, Any]:
    """Save, change or forget one line of what the Daash coach knows about the user, so the in-app
    coach uses what was agreed here ("my half pace is 1:21 to 1:22"). Ask the user first and save
    only what they agree to, in their words; one fact a line. Up to 12 lines of 140 characters.

    Args:
        note: The line to save, or the new words for `line`.
        line: A line's number from get_coach_notes, to change or forget.
        forget: True to forget `line`.
    """
    person = _note_person()
    if not person:
        return dict(NOTE_NEED)
    if niggle is not None:
        # Listed only where it is on (_with_niggles); its own fields are in niggle_tools.schema.
        if note is not None or line is not None or forget:
            return {"error": "Send a note or a niggle, one at a time."}
        return await store.store_async(niggle_tools.change, person, niggle)
    try:
        return coach_memory.apply_change(person, note, line, forget, source="assistant")
    except coach_memory.NoteError as exc:
        return {"error": str(exc)}


@mcp.tool()
@tool_errors
async def set_race_target(race: str, target: str, date: str | None = None) -> dict[str, Any]:
    """Set the user's own target time for a race in their plan, a time or a range ("1:21 to 1:22",
    "sub 3:00"); "none" clears it. The app, the in-app coach and get_plan show it in place of the
    plan's. Ask the user first.

    Args:
        race: The race's name as get_plan lists it.
        target: The finish time or range.
        date: The race's date, YYYY-MM-DD, when two races share a name.
    """
    person = _note_person()
    if not person:
        return dict(NOTE_NEED)
    try:
        wanted = coach_memory.clean_target(target)
        found = coach_memory.find_race(await get_plan(), race, date, clock.today())
        return {**coach_memory.save_target(person, found, wanted, clock.today(), source="assistant"),
                "note": "Shown with the race wherever the plan is read, the in-app coach included."}
    except coach_memory.NoteError as exc:
        return {"error": str(exc)}


def app_info(tool: str) -> dict[str, Any]:
    """The Daash app, for a chat that asks whether there is one: where it is, how to add it, and a way in."""
    return drop_empty({
        "address": APP_ADDRESS,
        "what": "Daash's web app: Today, Plan, Coach and each run in detail. Native iPhone and Android apps are coming.",
        "add_to_home_screen": APP_INSTALL[0].upper() + APP_INSTALL[1:] + ".",
        # Single-use, signed in: for this person, now. The address above is the one to keep.
        "open_signed_in": app_link("today", "chat", tool=tool),
        "coach": app_link("coach", "chat", tool=tool),
        "note": ("Asked whether Daash has an app, say yes and give address and add_to_home_screen. "
                 "open_signed_in and coach open it already signed in, once, within 2 hours."),
    })


@mcp.tool()
@tool_errors
async def get_connection_status() -> dict[str, Any]:
    """Check whether the server is logged in to Garmin Connect.

    Reports which credentials are present and whether the cached session is
    usable. Never returns the password or the cached token itself. Also
    where Daash's app is (https://daash.run/app) and how to back Daash.
    """
    if (intervals_user := _on_intervals()):
        conn = INTERVALS.connected(intervals_user)
        status = {"logged_in": conn is not None, "via": "Intervals.icu",
                  "since": time.strftime("%Y-%m-%d", time.gmtime(conn.created_at)) if conn else None,
                  "what_to_expect": ("Connected to Intervals.icu. Daash reads activities with their laps, sleep, "
                                     "HRV and resting heart rate as they reach Intervals.icu from the watch's own "
                                     "app, and puts single workouts on the Intervals.icu calendar, which sends them "
                                     "on to the watch where that is turned on. "
                                     "Activities Intervals.icu got from Strava can't be shared: sync the watch "
                                     "to Intervals.icu directly.") if conn else
                                    "Intervals.icu no longer accepts Daash's access. Sign in with Intervals.icu "
                                    "again to reconnect."}
        if conn is not None:
            state = await anyio.to_thread.run_sync(lambda: intervals_mod.forwarding_for(
                INTERVALS.client(intervals_user), str(conn.credentials.get("scope") or ""), intervals_user))
            if state is not None:
                status["workouts_to_watch"] = (
                    f"Intervals.icu sends planned workouts on to: {', '.join(state['sends'])}." if state["sends"]
                    else intervals_mod.forwarding_step(state))
        return {**drop_empty(status), "daash_app": app_info("get_connection_status"), "support_daash": support.about()}
    if (polar_user := _on_polar()):
        conn = POLAR.connected(polar_user)
        status = {"logged_in": conn is not None, "via": "Polar",
                  "since": time.strftime("%Y-%m-%d", time.gmtime(conn.created_at)) if conn else None,
                  "what_to_expect": ("Connected to Polar. Daash reads exercises, sleep, Nightly Recharge and "
                                     "overnight HRV after the watch syncs with Polar Flow (the last 30 days of "
                                     "exercises and 28 nights). It can't put workouts on a Polar watch.") if conn else
                                    "Polar no longer accepts Daash's access. Sign in with Polar again to reconnect."}
        return {**drop_empty(status), "daash_app": app_info("get_connection_status"), "support_daash": support.about()}
    if (suunto_user := _on_suunto()):
        conn = SUUNTO.connected(suunto_user)
        status = {"logged_in": conn is not None, "via": "Suunto",
                  "since": time.strftime("%Y-%m-%d", time.gmtime(conn.created_at)) if conn else None,
                  "what_to_expect": ("Connected to Suunto. " + SUUNTO_ARRIVAL + " Daash reads workouts, sleep, "
                                     "overnight HRV and Suunto's Resources; it can't put workouts on a Suunto "
                                     "watch or read a training calendar yet.") if conn else
                                    "Suunto no longer accepts Daash's access. Sign in with Suunto again to reconnect."}
        return {**drop_empty(status), "daash_app": app_info("get_connection_status"), "support_daash": support.about()}
    client = _official_client()
    if client is not None and client.alone:
        status = await anyio.to_thread.run_sync(official.status, client.user_token)
        status = {"logged_in": True, "via": "Garmin's official API",
                  **{k: status.get(k) for k in ("since", "permissions")},
                  # Asked for mostly when something looked empty: say it's working, and why.
                  "what_to_expect": ("Connected and working. Garmin's official API sends what the watch syncs "
                                     "from the moment the account connected, nothing from before, so a new "
                                     "account looks empty until the next sync. Writing workouts and plans to "
                                     "the watch works straight away. " + _official_meanwhile())}
        if not official.can_write(client.user_token):
            status["note"] = ("Putting workouts on the watch was left off when this account approved Daash in "
                              "Garmin. It can be turned on in Garmin Connect's connected apps settings.")
        return {**status, "daash_app": app_info("get_connection_status"), "support_daash": support.about()}
    status = await anyio.to_thread.run_sync(session.status)
    if preview.enabled():
        status["preview_features"] = "on"
    return {**status, "daash_app": app_info("get_connection_status"), "support_daash": support.about()}


# The grouped tools for the password route register themselves on the server above.
from . import extended_tools  # noqa: E402,F401


def main() -> None:
    # stdout belongs to the MCP protocol; every log line goes to stderr.
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # The HTTP transport (self-hosting) is opt-in and its settings are read
    # here, at startup, so importing this module never depends on them.
    from . import remote

    if remote.transport() == "http":
        remote.run(mcp)
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
