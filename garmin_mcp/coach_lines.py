"""The native app's Coach lines: a sentence or two that explain a screen the engines already built.

Five surfaces, each one text field on a payload native.py has finished:
Today's readiness.coachLine, a Plan session's detail.coachNote, a proposal's
coachNote, the onboarding reveal's coachNote and a run's coach.debrief.

What holds, whatever the model says:

- Every number on the screen comes from the engines first and is the same
  with the Coach on or off. A line only adds its own field, made from a small
  copy of fields the screen already shows (never Garmin, never raw health
  values beyond the screen's own words).
- Each line passes coach_guard (no cause, medical advice, diagnosis or
  certainty; no number the line wasn't given) and the local style rules here,
  or it is regenerated once and then dropped: null, and the app shows its
  "Ask about this" button instead.
- A screen never waits long and never fails for a line: each surface has a
  budget, the model call carries on in the background past it, and the line
  is cached for the next load. Any error is null.
- Per person, a daily cap on model calls; cache hits are free. Off unless the
  app asks for Coach text and the person has the Coach (native._coach_on).

Memory: at most 3,000 cached lines (a few hundred bytes each), 5,000 daily
counts and 64 calls in flight, whoever uses the app (at most 6 of them one
person's).

Counted in PostHog as coach_line_made: the surface, the outcome, tokens,
latency and estimated cost. Never the text, never an id.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from .bounded import BoundedDict
from .domain import coach_guard

log = logging.getLogger(__name__)

PROMPT_VERSION = "coach-lines-2"   # 2: the reason first, never a "Your call" opener
LONDON = ZoneInfo("Europe/London")

# Per surface: how long a line may be, how long it is kept, how long a screen waits for it,
# and what the model is asked for.
SURFACES: dict[str, dict[str, Any]] = {
    "today": {"sentences": 2, "chars": 160, "ttl": 3 * 3600, "budget": 1.5,
              "ask": "Say what today's readiness signals show and what today holds in the plan."},
    "plan_session": {"sentences": 2, "chars": 200, "ttl": 24 * 3600, "budget": 0.0,
                     "ask": "Say what this session is for at this point in the block."},
    "proposal": {"sentences": 2, "chars": 220, "ttl": 3600, "budget": 2.5,
                 "ask": "Say what this change keeps and what it changes. The rule is shown beside you: don't repeat it."},
    "reveal": {"sentences": 2, "chars": 220, "ttl": 3600, "budget": 3.0,
               "ask": "Say why the plan has this shape: its phases and how its weekly distance starts and peaks."},
    "run": {"sentences": 3, "chars": 300, "ttl": 30 * 86400, "budget": 2.0,
            "ask": "Say what the run showed, from its own numbers."},
}
NULL_TTL = 600          # a failed or guarded line is null for ten minutes, not retried on every pull
MAX_INFLIGHT = 64       # past this, a line isn't started: null
PERSON_INFLIGHT = 6     # one person's calls in flight, so one client can't fill everyone's slots
CUT_OFF = ("max_tokens", "length")   # the providers' words for a reply stopped at the token limit
PLAN_FILLS = 4          # new Plan notes started per request, earliest sessions first
REGENERATE_ROOM = 1.5   # seconds the background call needs left to try a second time

SYSTEM = """You write one short line for a running app, about one runner's own training.
Rules:
- Sentence case, plain text. No exclamation marks, no emoji, no markdown, no lists, no line breaks.
- Use only the numbers in DATA, written exactly as they appear there. Never work out a new number.
- Lead with what the data shows: the reason comes first. Never open with "Your call" or any verdict before it.
- Say what the data shows. Never say what caused something: no "because of", "due to", "that's why", "so your legs".
- No medical advice and no diagnosis. Never name an injury or an illness.
- No certainty: no "must", "definitely", "will be fine".
- Don't tell the runner what to do. The app shows the choices.
- Never mention AI, a model, an assistant or yourself.
- Keep to the length you're given. Answer with the line only."""

AVOID_WORDS = {
    "cause": "saying what caused something",
    "medical": "medical advice",
    "diagnosis": "naming a condition",
    "certainty": "certainty words",
    "numbers": "any number not written in DATA, in digits or in words",
    "style": "exclamation marks, markdown, emoji, line breaks, or opening with \"Your call\" before the reason",
    "length": "going over the length or stopping mid-sentence",
    "self": "mentioning AI, a model or an assistant",
    "empty": "an empty answer",
}

_SELF = re.compile(r"\b(?:AI|A\.I\.|artificial intelligence|language model|LLM|assistant)(?![\w])", re.IGNORECASE)
_MARKDOWN = re.compile(r"[*_`#>\[\]]|^\s*[-•]\s")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍]")
_ENDS = re.compile(r"[.?](?=\s|$)")
_FINISHED = re.compile(r"[.?]$")
# A line leads with the reason. "Your call." before any of it is a verdict with nothing under it.
_VERDICT_FIRST = re.compile(r"^\s*(?:it'?s\s+|it’s\s+)?(?:your|you)\s+(?:call|choice|decide)\b", re.IGNORECASE)
# Numbers written as words count as numbers: a line may use one only where its DATA has the same word.
_NUMBER_WORDS = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen"
    r"|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred"
    r"|dozen|half|halves|twice|double|triple|third|thirds|quarter|quarters)\b", re.IGNORECASE)

_CACHE: BoundedDict = BoundedDict(3000)       # key -> (expires_at, text or None)
_CALLS: BoundedDict = BoundedDict(5000)       # (person, London date) -> model calls made
_INFLIGHT: dict[str, asyncio.Task] = {}       # key -> its call, at most MAX_INFLIGHT
_OWNER: dict[str, str] = {}                   # key -> the person its call is for, as long as it's in flight
_TASKS: set[asyncio.Task] = set()             # held so a call isn't collected before it ends
_LIMITER: dict[str, Any] = {}                 # the running loop's semaphore


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def settings() -> dict[str, Any]:
    """Read when used, so a restart with new values takes effect."""
    # 400, not 160 (Dec 18): at effort low the model's thinking counts toward the cap, and in PostHog about
    # half of the 30 days' guarded lines had used ~160 tokens per attempt, i.e. were cut off. Lines that
    # came back ok averaged ~75 tokens, so the higher cap costs nothing on them.
    return {"max_tokens": _int("COACH_LINE_MAX_TOKENS", 400), "timeout_s": _float("COACH_LINE_TIMEOUT_S", 8.0),
            "daily_cap": _int("COACH_LINE_DAILY_CAP", 40), "concurrency": max(1, _int("COACH_LINE_CONCURRENCY", 4))}


# -- the guard ---------------------------------------------------------------------------------

def clean(text: Any) -> str:
    """The model's answer as one line: trimmed, and unwrapped if it came in quotes."""
    out = str(text or "").strip()
    if len(out) >= 2 and out[0] == out[-1] and out[0] in "\"'":
        out = out[1:-1].strip()
    return out


def sentences(text: str) -> int:
    return max(1, len(_ENDS.findall(text))) if text else 0


def number_words(text: str, inputs: Any) -> list[str]:
    """Numbers written as words ('two hours', 'twice your usual') that DATA doesn't have, each once."""
    given = {w.lower() for w in _NUMBER_WORDS.findall(json.dumps(inputs, ensure_ascii=False, default=str))}
    out: list[str] = []
    for w in _NUMBER_WORDS.findall(text):
        if w.lower() not in given and w.lower() not in out:
            out.append(w.lower())
    return out


def findings(surface: str, text: str, inputs: Any) -> list[str]:
    """Why a line can't be shown, as kinds (AVOID_WORDS' keys). Empty: it passes."""
    spec = SURFACES[surface]
    if not text:
        return ["empty"]
    out = list(coach_guard.kinds(text))
    if coach_guard.unmatched_numbers(text, inputs) or number_words(text, inputs):
        out.append("numbers")
    if "!" in text or "\n" in text or "\r" in text or _MARKDOWN.search(text) or _EMOJI.search(text) \
            or not text[0].isalpha() or not text[0].isupper() or _VERDICT_FIRST.search(text):
        out.append("style")
    if _SELF.search(text):
        out.append("self")
    if len(text) > spec["chars"] or sentences(text) > spec["sentences"] or not _FINISHED.search(text):
        out.append("length")   # over the length, or cut off mid-sentence
    return out


def _user_message(surface: str, inputs: Any, avoid: list[str]) -> str:
    spec = SURFACES[surface]
    lines = [spec["ask"],
             f"Length: at most {spec['sentences']} sentence{'s' if spec['sentences'] != 1 else ''} "
             f"and {spec['chars']} characters."]
    if avoid:
        lines.append("Avoid: " + "; ".join(AVOID_WORDS.get(k, k) for k in avoid) + ".")
    lines.append("DATA: " + json.dumps(inputs, ensure_ascii=False, sort_keys=True, default=str))
    return "\n".join(lines)


# -- the cache and the cap ---------------------------------------------------------------------

def _key(surface: str, person: str, inputs: Any, scope: str) -> str:
    canonical = json.dumps(inputs, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256("\x1f".join((PROMPT_VERSION, surface, person, scope, canonical)).encode()).hexdigest()


def _london_day() -> str:
    return datetime.now(LONDON).date().isoformat()


def _used(person: str) -> int:
    return int(_CALLS.get((person, _london_day())) or 0)


def _count(person: str, n: int = 1) -> None:
    key = (person, _london_day())
    _CALLS[key] = max(0, int(_CALLS.get(key) or 0) + n)


def cached(surface: str, person: str, inputs: Any, scope: str = "") -> tuple[bool, str | None]:
    """(found, text): a fresh line already made for these inputs, null included."""
    held = _CACHE.get(_key(surface, person, inputs, scope))
    if held and held[0] > time.time():
        return True, held[1]
    return False, None


def _limiter() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    if _LIMITER.get("loop") is not loop:
        _LIMITER.update(loop=loop, sem=asyncio.Semaphore(settings()["concurrency"]))
    return _LIMITER["sem"]


# -- making one line ---------------------------------------------------------------------------

def _start(surface: str, person: str, inputs: Any, scope: str, user_token: str | None) -> asyncio.Task | None:
    """The call making this line: one already under way, or a new one. None when busy or capped."""
    key = _key(surface, person, inputs, scope)
    loop = asyncio.get_running_loop()
    task = _INFLIGHT.get(key)
    if task is not None and not task.done() and task.get_loop() is loop:
        return task
    for k in [k for k, t in list(_INFLIGHT.items()) if t.done() or t.get_loop() is not loop]:
        _INFLIGHT.pop(k, None)
        _OWNER.pop(k, None)
    if len(_INFLIGHT) >= MAX_INFLIGHT or sum(1 for k in _INFLIGHT if _OWNER.get(k) == person) >= PERSON_INFLIGHT:
        _record(surface, "busy", user_token=user_token)
        return None
    if _used(person) >= settings()["daily_cap"]:
        _record(surface, "cap", user_token=user_token)
        return None
    # The first call is counted now, as it's started, so a burst of lines can't each pass the cap
    # before any of them is counted. _make gives it back if it never reaches the model.
    _count(person)
    task = loop.create_task(_make(surface, key, person, json.loads(json.dumps(inputs, default=str)), user_token))
    _INFLIGHT[key] = task
    _OWNER[key] = person
    _TASKS.add(task)

    def done(t: asyncio.Task) -> None:
        _TASKS.discard(t)
        if _INFLIGHT.get(key) is t:
            _INFLIGHT.pop(key, None)
            _OWNER.pop(key, None)

    task.add_done_callback(done)
    return task


async def _make(surface: str, key: str, person: str, inputs: Any, user_token: str | None) -> str | None:
    """The model call and the guard, then the cache: run in the background, never cancelled by a screen."""
    from . import chat_pilot

    cfg, opts, spec = chat_pilot.env(), settings(), SURFACES[surface]
    started = time.monotonic()
    deadline = started + opts["timeout_s"]
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_read": 0, "cache_write": 0}
    outcome, text, regenerated = "error", None, False
    asked = False   # the first call (counted by _start) reached the model
    try:
        async with _limiter():
            avoid: list[str] = []
            for attempt in range(2):
                left = deadline - time.monotonic()
                if attempt and (left < REGENERATE_ROOM or _used(person) >= opts["daily_cap"]):
                    break
                if left <= 0:
                    outcome = "timeout"
                    break
                regenerated = attempt > 0
                if attempt:
                    _count(person)
                asked = True
                reply, call = await asyncio.wait_for(
                    chat_pilot.complete(cfg, SYSTEM, _user_message(surface, inputs, avoid), opts["max_tokens"], left), left)
                for k in usage:
                    usage[k] += int(getattr(call, k, 0) or 0)
                line = clean(reply)
                found = findings(surface, line, inputs)
                if str(getattr(call, "stop", "") or "").lower() in CUT_OFF and "length" not in found:
                    found.append("length")   # stopped at the token limit: a half sentence can flip its meaning
                if not found:
                    outcome, text = "ok", line
                    break
                outcome, avoid = "guarded", found
                log.info("coach line guarded (%s): %s", surface, ",".join(found))
    except asyncio.CancelledError:
        if not asked:
            _count(person, -1)
        raise   # the loop is going away: nothing cached, the next load starts again
    except asyncio.TimeoutError:
        outcome = "timeout"
    except Exception as exc:  # noqa: BLE001 - a line that fails is null, never a failed screen
        outcome = "error"
        log.info("coach line failed (%s): %s", surface, type(exc).__name__)
    if not asked:
        _count(person, -1)   # never reached the model: the call _start counted is given back
    _CACHE[key] = (time.time() + (spec["ttl"] if text else NULL_TTL), text)
    _record(surface, outcome, regenerated=regenerated, latency_ms=round((time.monotonic() - started) * 1000),
            usage=usage, cfg=cfg, user_token=user_token)
    return text


def _record(surface: str, outcome: str, *, regenerated: bool = False, latency_ms: int | None = None,
            usage: Mapping[str, int] | None = None, cfg: Mapping[str, Any] | None = None,
            user_token: str | None = None) -> None:
    """One coach_line_made event and one log line: numbers only, never the text, never an id."""
    try:
        from . import app as app_mod
        from . import chat_pilot

        usage = usage or {}
        cfg = cfg or chat_pilot.env()
        cost = chat_pilot.estimate_cost(cfg, usage.get("input_tokens", 0), usage.get("output_tokens", 0),
                                        usage.get("cache_read", 0), usage.get("cache_write", 0)) if usage else None
        props = {"surface": surface, "outcome": outcome, "ok": outcome in ("ok", "cached"),
                 "guard_failed": outcome == "guarded", "regenerated": regenerated, "latency_ms": latency_ms,
                 "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
                 "est_cost_usd": cost, "model": cfg.get("model"), "provider": cfg.get("provider")}
        app_mod._track("coach_line_made", {k: v for k, v in props.items() if v is not None}, user_token)
        if usage:
            log.info("coach line %s: %s in=%s out=%s est_cost=$%s latency=%sms regenerated=%s", surface, outcome,
                     usage.get("input_tokens"), usage.get("output_tokens"), cost, latency_ms, regenerated)
    except Exception:  # noqa: BLE001 - counting never breaks a line
        log.info("coach line event not sent")


# -- what native.py calls ----------------------------------------------------------------------

async def line(surface: str, person: str, inputs: Any, *, budget_s: float | None = None, scope: str = "",
               user_token: str | None = None) -> str | None:
    """The line for these inputs, or None: from the cache at once, else waited for up to the budget.

    Past the budget the call carries on and fills the cache for the next load.
    """
    try:
        found, text = cached(surface, person, inputs, scope)
        if found:
            _record(surface, "cached", user_token=user_token)
            return text
        task = _start(surface, person, inputs, scope, user_token)
        budget = SURFACES[surface]["budget"] if budget_s is None else budget_s
        if task is None or budget <= 0:
            return None
        done, _ = await asyncio.wait({task}, timeout=budget)
        if task in done and not task.cancelled() and task.exception() is None:
            return task.result()
        if not done:
            _record(surface, "timeout", user_token=user_token)   # the screen's budget; the call carries on
        return None
    except Exception:  # noqa: BLE001 - never a failed screen
        log.info("coach line skipped (%s)", surface)
        return None


def fill(surface: str, person: str, inputs: Any, *, scope: str = "", user_token: str | None = None) -> bool:
    """Start making a line in the background, for the next load. True when a call is under way."""
    try:
        return _start(surface, person, inputs, scope, user_token) is not None
    except Exception:  # noqa: BLE001 - never a failed screen
        return False
