"""PostHog feature flags, decided in this process (Dec 30).

PostHog's Python SDK downloads the project's flag definitions on a timer (POLL_SECONDS, one background
thread) and works out each person's answer here, from what we tell it about them. Nothing in a request or
a tool call ever waits on PostHog: with no definitions held yet, an answer is simply "undecided".

Needs GARMIN_MCP_POSTHOG_FLAGS_KEY, PostHog's feature flags secure API key, beside GARMIN_MCP_POSTHOG_KEY.
Without it this logs once and every flag is its fallback. The SDK is imported, and the timer started, by the
first question asked, so a server with no switch set to `flag` makes no flag requests at all.

Undecided, and so the caller's fallback, never a request to PostHog and never an error:
- no key, PostHog down, slow or refusing the key, or the flags allowance used up;
- the first moments after a start, until the first download lands (wait() is for background jobs);
- a flag that doesn't exist;
- a release condition that can't be decided here: a static cohort, a cohort of what people did (events), a
  person property we don't pass, "persist across authentication steps" (experience continuity), a group, or an
  operator this SDK doesn't know. If another condition of the same flag matches, that one still answers.
When PostHog goes down later, the definitions already held keep answering until a restart.

What release conditions can use (properties()): route, provider, friend, and in the app's own requests
platform and country. The friends cohort works, being friend = true. A property we don't know is left out rather
than guessed. platform and country belong to a request, not to a person, so somebody can move in and out of
a condition on them.

Exposures go through analytics.capture as $feature_flag_called, under the id every other event uses. The
SDK itself is never allowed to send an event.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from contextvars import ContextVar
from typing import Any, Callable, Mapping

from . import analytics
from .bounded import BoundedDict

log = logging.getLogger(__name__)

POLL_SECONDS = 60
# How long one person's answer is remembered. With the poll, a change in PostHog reaches everyone in about 90 s.
MEMORY = 30
EXPOSED_EVERY = 86400

Value = bool | str

_lock = threading.Lock()
_started = False
_client: Any = None
_tried = threading.Event()  # the first download came back, one way or the other
_answers: dict[Any, tuple[float, Value]] = BoundedDict(20000)
_exposed: dict[Any, float] = BoundedDict(20000)
_said: set[tuple[str, str]] = set()
_request: ContextVar[Mapping[str, Any]] = ContextVar("daash_flag_request", default={})


def _key() -> str:
    return os.environ.get("GARMIN_MCP_POSTHOG_FLAGS_KEY", "").strip()


def _make_client() -> Any:
    """The SDK, able to download definitions and nothing else (the tests put their own here)."""
    from posthog import Posthog

    return Posthog(analytics.KEY, host=analytics.HOST, secret_key=_key(), poll_interval=POLL_SECONDS, send=False)


def _load() -> None:
    global _client
    try:
        client = _make_client()
        _client = client
        client.load_feature_flags()  # one download, then the SDK's own timer
    except Exception as exc:  # noqa: BLE001 - every flag is its fallback
        log.warning("feature flags not loaded (%s): every flag is its fallback", type(exc).__name__)
    finally:
        _tried.set()


def _start() -> None:
    global _started
    if _started:
        return
    with _lock:
        if _started:
            return
        _started = True
        if not _key() or not analytics.KEY:
            log.warning("GARMIN_MCP_POSTHOG_FLAGS_KEY or GARMIN_MCP_POSTHOG_KEY isn't set: every feature flag is its fallback")
            _tried.set()
            return
        threading.Thread(target=_load, name="flags-load", daemon=True).start()


def warm() -> None:
    """At start-up, when a switch is set to `flag`: have the definitions before the first person asks."""
    _start()


def wait(seconds: float = 5) -> None:
    """For a background job: give the first download a moment. Never from a request."""
    _start()
    _tried.wait(seconds)


def _say_once(flag: str, why: str) -> None:
    if (flag, why) not in _said:
        _said.add((flag, why))
        log.warning("feature flag %s can't be decided here (%s): using the fallback", flag, why)


def decide(flag: str, distinct_id: str, person_properties: Mapping[str, Any] | None = None) -> Value | None:
    """What PostHog's definitions say for this person: True, False or a variant's name. None is undecided.

    `distinct_id` is the id their events carry, analytics.distinct_id(person)."""
    try:
        _start()
        client = _client
        # None until the first download lands. Asked before then, the SDK would download on this thread.
        if client is None or client.feature_flags is None:
            return None
        told = dict(person_properties or {})
        key = (flag, distinct_id, tuple(sorted((k, repr(v)) for k, v in told.items())))
        now = time.monotonic()
        held = _answers.get(key)
        if held and held[0] > now:
            return held[1]
        found = client.evaluate_flags(distinct_id, person_properties=told, only_evaluate_locally=True, flag_keys=[flag])
        if flag not in found.keys:
            why = found.unresolved_flags.get(flag)
            _say_once(flag, str(getattr(why, "value", why)) if why else "no such flag")
            return None
        value = found.get_flag(flag)
        if not isinstance(value, (bool, str)):
            return None
        _answers[key] = (now + MEMORY, value)
        return value
    except Exception:  # noqa: BLE001 - a flag never fails what asked
        log.debug("flag %s not decided", flag, exc_info=True)
        return None


def is_on(value: Value | None) -> bool:
    """On for true and for a variant, but not for an experiment's control or a person PostHog holds out."""
    return value is True or (isinstance(value, str) and bool(value) and value != "control" and not value.startswith("holdout-"))


def is_enabled(flag: str, distinct_id: str, person_properties: Mapping[str, Any] | None = None,
               default: bool = False) -> bool:
    value = decide(flag, distinct_id, person_properties)
    return default if value is None else is_on(value)


def get_variant(flag: str, distinct_id: str, person_properties: Mapping[str, Any] | None = None,
                default: str | None = None) -> str | None:
    value = decide(flag, distinct_id, person_properties)
    return value if isinstance(value, str) else default


def about_request(platform: str | None, country: Callable[[], str | None]) -> None:
    """What only the request being answered can say. The country is looked up only if a flag is asked about."""
    _request.set({"platform": platform, "country": country})


def properties(person: str, route: str, provider: str) -> dict[str, Any]:
    """What release conditions may be written against, for this person now. Nothing here is sent anywhere."""
    out: dict[str, Any] = {"route": route, "provider": provider, "friend": analytics.is_friend(person)}
    asked = _request.get()
    if asked.get("platform"):
        out["platform"] = asked["platform"]
    if asked.get("country") and (code := asked["country"]()):
        out["country"] = code
    return out


def stamp(flag: str, value: Value) -> dict[str, Value]:
    """The property that ties an ordinary event to a flag's answer, as PostHog's own SDKs name it."""
    return {f"$feature/{flag}": value}


def exposed(flag: str, person: str, value: Value) -> None:
    """The flag's answer decided what this person gets: $feature_flag_called, which experiments count people by.
    Once a day per person and answer (per process). Never for a fallback: that isn't PostHog's answer."""
    now = time.monotonic()
    key = (flag, person, value)
    if _exposed.get(key, 0) > now:
        return
    _exposed[key] = now + EXPOSED_EVERY
    analytics.capture("$feature_flag_called", person, {
        "$feature_flag": flag, "$feature_flag_response": value, **stamp(flag, value), "locally_evaluated": True})
