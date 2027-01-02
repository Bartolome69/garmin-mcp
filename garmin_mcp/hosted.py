"""Hosted, multi-user version of the Garmin MCP server.

One process serves several people. Each gets an unguessable URL which is their
credential — Claude's custom connectors accept a bare URL, so no OAuth server
is needed for a handful of friends.

The same nine tools as the local server; only the transport and the session
lookup differ. A request to /u/<token>/mcp binds that person's Garmin session
for the duration, and the tools resolve it through a context variable.

Their Garmin password is exchanged for tokens during sign-in and discarded. Only
the tokens are stored, encrypted.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import functools
import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.request
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo
from urllib.parse import quote, urlparse

import anyio
from starlette.requests import Request
from starlette.background import BackgroundTask
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse

from . import analytics, clock, backfill, crews, flags, geo, hooks, i18n, oauth, official, official_data, preview, push, signup_guard, store, support_mail, telemetry, tracing, weekly, welcome
from . import backupwatch, garmin_cache, drain, gate as _gate_mod, memwatch, providers, stackwatch, uptime
from . import heard as heard_mod
from . import day_ranges, event_budget, support, tools_v2
from . import app as app_routes
from . import server as server_mod
from .bounded import BoundedDict, BoundedSet
from .formatting import drop_empty
from .i18n import t as T
from .server import mcp
from .session import (
    GarminError,
    GarminSession,
    build_client,
    mask_email,
    reset_session,
    use_session,
)

log = logging.getLogger(__name__)

MCP_PATH = "/u/{user_token}/mcp"
_PATH_RE = re.compile(r"^/u/(?P<token>[A-Za-z0-9_-]{16,})/mcp/?$")
# Same shape, unanchored, for scrubbing tokens out of anything we log.
_PATH_RE_ANY = re.compile(r"/u/[A-Za-z0-9_-]{16,}/mcp")

# Linked from both pages that ask for a Garmin password, because that is where
# the decision is actually made. Overridable so a self-hosted copy can point at
# its own policy rather than vouching for mine.
PRIVACY_URL = (
    os.environ.get("GARMIN_MCP_PRIVACY_URL", "").strip()
    or "https://garmin.daash.run/privacy/"
)

# What to ask, by sport, for people who were only ever sent the connector
# address and have never seen the website. Linked from the sign-in page and
# given once in the first reply. Overridable for the same reason as above.
GUIDE_URL = (
    os.environ.get("GARMIN_MCP_GUIDE_URL", "").strip()
    or "https://daash.run/guide"
)

# Sign-up is closed when this is set: friends get the code along with the link.
# Without it the page is an open door to anyone who finds the host, who can then
# use it to test Garmin credentials and burn the server's IP on Garmin's rate
# limiter — which breaks sign-in for everyone else.
INVITE_CODE = os.environ.get("GARMIN_MCP_INVITE", "").strip()

# OAuth moves the credential out of the URL and into an Authorization header,
# with expiry and per-client revocation. Off by default so the running
# deployment is unchanged until it is turned on deliberately.
OAUTH_ENABLED = os.environ.get("GARMIN_MCP_OAUTH", "").strip() == "1"
OAUTH_PROVIDER = oauth.GarminOAuthProvider() if OAUTH_ENABLED else None

# Which sign-in someone arriving from the connector gets: "password", their
# Garmin email and password on Daash's form as since launch, or "official",
# approving Daash on Garmin's own page. A browser can be put on either with
# ?route=official or ?route=password on /connect, remembered in a cookie,
# which is how the official route is tried before it's everyone's.
SIGNUP_ROUTE = os.environ.get("GARMIN_MCP_SIGNUP", "password").strip().lower()
ROUTE_COOKIE = "daash_route"
ROUTES = ("official", "password")
# "split" puts each new browser on one of the two at random, kept in the same
# cookie, to see which more people finish and keep using (from Oct 26).
SPLIT = SIGNUP_ROUTE == "split"
SPLIT_NAME = "signup-route-oct26"
# Nov 4: Garmin capped new connections to Daash's app while it reviewed it
# (Starter Access, at about 100 linked accounts). Reopened on Nov 11 when
# Garmin said it had approved the app again; two new accounts got through
# (99 linked), then Garmin sent every new one straight back without a code
# and nobody connected overnight, so paused again on Nov 12. "paused" sends new sign-ups to the password
# form and keeps Garmin's page for accounts already linked; set it in
# deploy-hosted.yml, which every deploy applies.
# Any value starting "open" opens it; a new one ("open-2026-11-20") also
# clears a pause the server made itself (signup_guard).
OFFICIAL_SIGNUPS_SWITCH = os.environ.get("GARMIN_OFFICIAL_SIGNUPS", "paused").strip().lower()
OFFICIAL_SIGNUPS_OPEN = OFFICIAL_SIGNUPS_SWITCH.startswith("open")


def _official_open() -> bool:
    """New sign-ups go to Garmin's page: switched open, and not paused by the server
    itself after Garmin stopped letting new people through (Nov 12, signup_guard)."""
    return OFFICIAL_SIGNUPS_OPEN and not signup_guard.paused(OFFICIAL_SIGNUPS_SWITCH)
# Nov 11: phones go to Garmin's page too, as computers do, since the sign-in
# now carries its own mark back from Garmin (FLOW_COOKIE). Phones were on the
# password from Oct 26 (see _signup_route); GARMIN_PHONES_OFFICIAL=0 puts them back.
PHONES_ON_GARMIN_PAGE = os.environ.get("GARMIN_PHONES_OFFICIAL", "1").strip() != "0"
# Set as someone leaves for Garmin's page, and looked for when Garmin sends
# them back: missing means they came back in a different browser than the one
# Claude or ChatGPT opened for signing in (a phone handing Garmin's page to
# the Garmin Connect app, say), where finishing can't reach the app.
FLOW_COOKIE = "daash_flow"


def _flow_mark(flow: str) -> str:
    return hashlib.sha256(flow.encode()).hexdigest()[:16]
# Consents waiting after an approval on Garmin's page, by consent token, with
# when they were staged: those are the ones that ask for an email if the
# account has none, and that count as an official sign-up when allowed.
_GARMIN_CONSENTS: dict[str, float] = BoundedDict(20000)
_EMAIL_RE = re.compile(r"[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}")

# Crude per-address throttle on sign-in attempts. Not a defence against a
# determined attacker; enough to stop this being a comfortable place to test
# stolen Garmin passwords.
_ATTEMPTS: dict[str, list[float]] = BoundedDict(20000)
_ATTEMPT_WINDOW = 900
_ATTEMPT_LIMIT = 8

# A server-wide pause on sign-ins after Garmin says "too many" or blocks the
# address. Everyone signs in through the same address, so Garmin's limit is
# shared, and each retry while it is in force counts against it and pushes it
# towards a block. During the pause nothing is sent to Garmin; people are told
# how long to wait instead. In memory: one machine serves this, and a restart
# that forgets the pause costs at most one more refused attempt. Only a refusal
# of the server's own address pauses anything: through the sign-in proxy each
# attempt has an address of its own, so one refusal says nothing about the next.
GARMIN_PAUSE = 1800
_paused_until = 0.0

# Through the sign-in proxy, a refused sign-in is tried again from another
# address, up to this many in all. A failing Garmin sign-in can take a while
# (the library tries several methods, with pauses between), so no new attempt
# starts once this many seconds have gone: the person is waiting on the page.
# A refused address still costs one of the library's 10 to 20 second waits
# before the refusal shows, so a refusal arrives after about 25 seconds. The
# budget lets two more addresses follow it: on CAPTCHA-heavy evenings the
# server's test sign-ins have needed the third. The page is kept open past
# Fly's 60 second limit by _answer_in_time.
SIGNIN_TRIES = 4
SIGNIN_BUDGET = 60


def _pause_sign_ins(reason: str) -> None:
    global _paused_until
    if reason in ("rate_limited", "blocked_by_garmin"):
        _paused_until = max(_paused_until, time.time() + GARMIN_PAUSE)
        log.warning("sign-ins paused for %ss after %s", GARMIN_PAUSE, reason)


def _pause_left() -> int:
    """Seconds left on the pause, or 0."""
    return max(0, int(_paused_until - time.time()))


# When Garmin last said each person's password was wrong, by email
# fingerprint. Garmin pauses an account after a few wrong passwords, and the
# refusal that follows looks like any other refusal; within this window it is
# read as that pause. Telling that person "it is not your password" (Oct 13)
# sent them straight back to try the same password again.
# Nov 16: how many in a row, too, for the reset link's second-time button and
# its count (password_reset_link_clicked's failure_count).
_WRONG_PASSWORD: dict[str, tuple[float, int]] = BoundedDict(20000)
WRONG_PASSWORD_WINDOW = 30 * 60
# Wrong passwords in that window after which a refusal is read as Garmin's
# lock: Garmin locks an account after several wrong tries, not after one.
LOCK_AFTER_WRONG = 3


def _note_wrong_password(email: str) -> int:
    """Note a wrong password for this email; how many there have been in the window."""
    now = time.time()
    key = store.email_fingerprint(email)
    count = _wrong_password_count(email) + 1
    _WRONG_PASSWORD[key] = (now, count)
    if len(_WRONG_PASSWORD) > 5000:
        for k, (at, _n) in list(_WRONG_PASSWORD.items()):
            if at < now - WRONG_PASSWORD_WINDOW:
                _WRONG_PASSWORD.pop(k, None)
    return count


def _wrong_password_count(email: str) -> int:
    held = _WRONG_PASSWORD.get(store.email_fingerprint(email)) if email else None
    return held[1] if held and held[0] > time.time() - WRONG_PASSWORD_WINDOW else 0


# Where the person came from, as the website remembered it: a cookie set on
# daash.run with the referring site or campaign, readable here because both
# sites live under that domain. A word such as "chatgpt.com" or "search",
# never anything about the person.
SOURCE_COOKIE = "daash_src"
# The one optional question on the consent page, answered by a tap or not.
HEARD_FROM = (("chatgpt", "ChatGPT"), ("claude", "Claude"), ("gemini", "Gemini"), ("grok", "Grok"),
              ("perplexity", "Perplexity"), ("other_ai", "Another AI"), ("reddit", "Reddit"),
              ("friend", "A friend"), ("instagram", "Instagram"), ("other", "Somewhere else"))
# Answers the page no longer offers, still taken from a page opened before it changed.
HEARD_BEFORE = {"search"}
# "Somewhere else" can say where, in a few words: a word or two, never a story.
HEARD_WHERE_LONGEST = 40


def _heard_from(form: Any) -> tuple[str, str]:
    """The answer to "How did you hear about Daash?", and where, for somewhere else."""
    heard = str(form.get("heard", ""))
    if heard not in {v for v, _ in HEARD_FROM} | HEARD_BEFORE:
        return "", ""
    where = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(form.get("heard_where", ""))).split())
    return heard, (where[:HEARD_WHERE_LONGEST] if heard == "other" else "")


def _heard_properties(heard: str, where: str) -> dict[str, Any]:
    return {"answer": heard, **({"where": where} if where else {})}


def _known_minor(subject: str | None) -> bool:
    """Whether this person is known to be under 18. Daash holds no age for anyone today, so this
    is False for everyone; heard.is_minor(birth_date) is where it is decided once one is kept."""
    return False


def _heard_prompt(form: Any, heard: str, subject: str | None = None) -> str:
    """What they said they asked the AI assistant, cleaned: only when the answer is an AI assistant,
    and never for someone known to be under 18. Skipped, it is empty and nothing else changes."""
    if heard not in heard_mod.AI_ASSISTANTS or _known_minor(subject):
        return ""
    return heard_mod.clean_prompt(form.get("ai_prompt"))


def _heard_event(heard: str, where: str, prompt: str = "") -> dict[str, Any]:
    """The heard_from event's properties: the answer, where, and for an AI assistant which one
    (ai_assistant) and what they asked it (ai_prompt, up to 500 characters, no email or phone)."""
    assistant = heard_mod.AI_ASSISTANTS.get(heard)
    return {**_heard_properties(heard, where), **({"ai_assistant": assistant} if assistant else {}),
            **({"ai_prompt": prompt} if prompt and assistant else {})}


def _record_heard(person: str | None, heard: str, where: str, prompt: str = "") -> None:
    """Keep the answer beside the event, one row a person. A failure here never stands between
    someone and their connection."""
    if not person or not heard:
        return
    try:
        store.save_heard_from(person, heard, heard_mod.AI_ASSISTANTS.get(heard), where,
                              prompt if heard in heard_mod.AI_ASSISTANTS else "")
    except Exception:  # noqa: BLE001 - the answer is optional; the connection is not
        log.warning("heard-from answer not kept", exc_info=True)


# The website visitor's PostHog id, set by daash.run on the parent domain
# beside daash_src (Nov 14), so the sign-in can be joined to the visit that
# led to it. Only there when the sign-in opens in the browser that visited
# daash.run; an app's own browser on a phone usually has neither cookie.
VISITOR_COOKIE = "daash_vid"


def _visitor(request: Request | None) -> str | None:
    return analytics.visitor_id(request.cookies.get(VISITOR_COOKIE)) if request is not None else None


def _source(request: Request) -> str | None:
    raw = request.cookies.get(SOURCE_COOKIE, "")
    clean = re.sub(r"[^a-z0-9._-]", "", raw.lower())[:40]
    return clean or None


# Set by the app's sign-in page from the link that opened it (daash.run's
# "Open the app"), and read on the Garmin sign-in that follows, including
# after Garmin's own page sends the browser back. Six hours: long enough to
# finish signing in, not a later visit. A value that is not a short token
# is ignored, so nothing typed can ride along.
UTM_SOURCE_COOKIE = "daash_utm_source"
UTM_MEDIUM_COOKIE = "daash_utm_medium"
_UTM_COOKIES = (("utm_source", UTM_SOURCE_COOKIE), ("utm_medium", UTM_MEDIUM_COOKIE))


def _visit_utm(request: Request | None) -> dict[str, str]:
    if request is None:
        return {}
    found: dict[str, str] = {}
    for key, cookie in _UTM_COOKIES:
        value = analytics.utm_value(request.cookies.get(cookie, ""))
        if value:
            found[key] = value
    return found


def _app_visit(request: Request | None, flow: str) -> dict[str, str]:
    """The website campaign on a sign-in to the Daash app itself (Dec 28), and never on a chat's: the
    cookies belong to whoever opened the app from the site, not to a connector set up in the same browser."""
    if not (OAUTH_ENABLED and flow and oauth.app_once_for(flow) == "Daash app"):
        return {}
    return _visit_utm(request)


def _with_source(request: Request, properties: dict[str, Any]) -> dict[str, Any]:
    source = _source(request)
    return {**properties, **({"source": source} if source else {}), **_where(request), **_split_arm(request),
            **_device(request), **({"lang": i18n.current()} if i18n.active() else {})}


def _device(request: Request) -> dict[str, str]:
    """Phone or computer, and which kind of browser: never the browser string itself.

    Oct 26: one person approved Daash on Garmin's page five times before
    Claude started using it, and nothing said whether they were on a phone,
    where a sign-in runs in the app's own browser.
    """
    agent = request.headers.get("user-agent", "")
    low = agent.lower()
    if not agent:
        return {}
    device = "tablet" if "ipad" in low or ("android" in low and "mobile" not in low) else \
        "phone" if any(k in low for k in ("iphone", "android", "mobile")) else "computer"
    browser = ("in-app" if any(k in low for k in ("claude", "chatgpt", "openai", "; wv)", "fban", "instagram"))
               else "edge" if "edg/" in low else "firefox" if "firefox" in low or "fxios" in low
               else "chrome" if "chrome" in low or "crios" in low else "safari" if "safari" in low else "other")
    # Oct 27: Garmin's page failed on a phone in Chrome and worked on a Pixel
    # in Chrome; which phone it was is the next question.
    system = ("ios" if any(k in low for k in ("iphone", "ipad", "ipod")) else "android" if "android" in low
              else "mac" if "macintosh" in low else "windows" if "windows" in low else "other")
    return {"device": device, "browser": browser, "os": system}


def _split_arm(request: Request) -> dict[str, str]:
    """Which side of the sign-in split this browser is on, while the split runs."""
    arm = request.cookies.get(ROUTE_COOKIE, "")
    return {"split": SPLIT_NAME, "split_arm": arm} if SPLIT and arm in ROUTES else {}


def _where(request: Request) -> dict[str, str]:
    """The visitor's country, looked up here from their address; the address itself is never sent."""
    code = geo.country(_client_address(request))
    return {"country": code} if code else {}


# The reason a sign-in failed, in the words the setup report groups by (Nov
# 14). `reason` stays as it was, so older reports still line up; `category`
# folds the ones that need the same answer from the person together.
FAILURE_CATEGORY = {
    "bad_credentials": "wrong_credentials",
    "not_accepted": "likely_wrong_credentials",
    "account_locked": "account_locked",
    "account_paused": "account_locked",
    "password_change_required": "password_change_required",
    "rate_limited": "garmin_rate_limited",
    "blocked_by_garmin": "garmin_rate_limited",
    "paused": "garmin_rate_limited",
    "garmin_down": "garmin_down",
    "timeout": "timeout",
    "mfa_rejected": "mfa_rejected",
    "mfa_expired": "mfa_rejected",
    "request_expired": "request_expired",
    "throttled": "too_many_tries",
    "proxy_failed": "server_error",
}


def _signin_context(request: Request | None, flow: str) -> dict[str, Any]:
    """Which app, which route and which kind of device, for the sign-in events.

    Nothing about the person: the app's name, the route's name, and phone or
    computer with the browser's family and system, as connector_connected has.
    """
    app = oauth.app_once_for(flow) if OAUTH_ENABLED and flow else None
    return {
        "via": ("oauth" if flow else "direct") if OAUTH_ENABLED else "url",
        "login_route": "password",
        **({"app": app, "ai_client": app} if app else {}),
        **(_device(request) if request is not None else {}),
        **(_where(request) if request is not None else {}),
        # Which language the sign-in page was in (Dec 4), to see whether Korean helps.
        **({"lang": i18n.current()} if i18n.active() else {}),
    }


def _signup_step(request: Request | None, garmin: bool = True) -> dict[str, str]:
    """The sign-up id and watch on a step of Garmin's sign-in, so it lines up with the other watches'
    steps in one funnel (Dec 22, provider_signup.step_props). Whoever signs in to Garmin has a Garmin."""
    from . import provider_signup

    return provider_signup.step_props(request, "garmin" if garmin else None)


# When each person's current run of sign-in attempts began, how many had
# failed, and how many of those Garmin turned away before checking the
# password, by email fingerprint: sign_in_succeeded says how long getting in
# took, wrong passwords and all. In memory; an hour is plenty.
_FIRST_TRY: dict[str, tuple[float, int, int]] = BoundedDict(20000)
# The reasons that are Garmin refusing the attempt, not answering it.
REFUSAL_REASONS = ("blocked_by_garmin", "rate_limited", "account_paused")
FIRST_TRY_WINDOW = 3600


def _sign_in_started(request: Request, email: str, flow: str) -> None:
    """Someone pressed Connect: the first step of the setup funnel."""
    fingerprint = store.email_fingerprint(email) if email else None
    now = time.time()
    if fingerprint:
        began = _FIRST_TRY.get(fingerprint)
        if began is None or began[0] < now - FIRST_TRY_WINDOW:
            _FIRST_TRY[fingerprint] = (now, 0, 0)
        if len(_FIRST_TRY) > 5000:
            for key, (at, *_rest) in list(_FIRST_TRY.items()):
                if at < now - FIRST_TRY_WINDOW:
                    _FIRST_TRY.pop(key, None)
    tries = _FIRST_TRY.get(fingerprint, (now, 0, 0))[1] if fingerprint else 0
    visitor = _visitor(request)
    analytics.capture("sign_in_started", fingerprint, _with_source(request, {
        **_signin_context(None, flow), "earlier_failures": tries,
        # Whether this browser came from daash.run, so how often the visit
        # survives the hop through Claude or ChatGPT can be counted.
        "website_visitor": bool(visitor),
        **_app_visit(request, flow), **_signup_step(request),
    }))  # joined to the visit only once Garmin accepts the address: see _sign_in_succeeded


def _sign_in_succeeded(request: Request, email: str, flow: str, *, mfa: bool = False,
                       route: str = "password", account_email: str | None = None) -> None:
    """Garmin accepted the sign-in; time_to_success_seconds counts from the first try.

    The person's PostHog profile gets their account email here (Nov 14): the
    address Daash keeps for them, which is the Garmin login unless they gave
    Daash another. On the profile only, never on this or any other event.
    """
    fingerprint = store.email_fingerprint(email) if email else None
    began = _FIRST_TRY.pop(fingerprint, None) if fingerprint else None
    analytics.capture("sign_in_succeeded", fingerprint, _with_source(request, {
        **_signin_context(None, flow), "login_route": route, "mfa": mfa,
        **({"time_to_success_seconds": round(time.time() - began[0], 1),
            "earlier_failures": began[1]} if began else {}),
        # Dec 11: how many of those were Garmin turning the attempt away, to
        # see whether retrying after a refusal gets people in.
        "earlier_refusals": began[2] if began else 0,
        **_visit_utm(request), **_signup_step(request),
    }), visitor=_visitor(request), email=account_email or email)


def _failed(reason: str, email: str = "", *, request: Request | None = None, flow: str = "",
            **extra: Any) -> None:
    """Record a failed sign-in: the reason, and who tried.

    The address tried, masked and in full, and the same per-person id a
    successful sign-in gets, so a failure and a later success by the same
    person line up in the report and whoever got stuck can be helped.
    """
    email = email.strip()
    who = {"account": mask_email(email)} if email else {}
    fingerprint = store.email_fingerprint(email) if email else None
    if fingerprint and fingerprint in _FIRST_TRY:
        at, failures, refusals = _FIRST_TRY[fingerprint]
        _FIRST_TRY[fingerprint] = (at, failures + 1, refusals + (reason in REFUSAL_REASONS))
    analytics.capture(
        "sign_in_failed",
        fingerprint,
        {"reason": reason, "category": FAILURE_CATEGORY.get(reason, "other"),
         **_signin_context(request, flow), **_app_visit(request, flow), **_signup_step(request, extra.get("step") != "form"), **who, **extra},
    )


# The Korean portals' own mail (Dec 11): their users mostly sign in to Garmin with a password.
KR_PORTAL_DOMAINS = ("naver.com", "hanmail.net", "daum.net", "nate.com", "kakao.com")


def _email_domain_group(email: str) -> str:
    """"gmail", "kr_portal" or "other": the kind of address, never the address itself."""
    domain = email.strip().rpartition("@")[2].lower().rstrip(".")
    if domain in ("gmail.com", "googlemail.com"):
        return "gmail"
    if domain in KR_PORTAL_DOMAINS:
        return "kr_portal"
    return "other"


def _retried(reason: str, then: str, email: str = "") -> None:
    """Record a sign-in that failed once and is being tried again.

    `then` is how: "new_address" through a fresh proxy address, or "direct"
    when the proxy itself failed, which needs looking at.
    """
    email = email.strip()
    who = {"account": mask_email(email)} if email else {}
    analytics.capture(
        "sign_in_retried",
        store.email_fingerprint(email) if email else None,
        {"reason": reason, "then": then, **who},
    )


# Sign-ins waiting on a multi-factor code. In memory on purpose: a restart
# simply asks the person to start again, and nothing sensitive outlives it.
_PENDING: dict[str, dict[str, Any]] = {}
_PENDING_TTL = 600

# One live session per person, reused across their requests so the token is not
# re-read on every tool call.
_SESSIONS: dict[str, GarminSession] = {}
# Nov 25: a session holds a Garmin client and up to MEMO_LIMIT remembered
# answers (a plan's workouts, calendar months), and none was ever let go: the
# server grew by 1.6 GB in 15 hours and froze when memory ran out. A session
# unused for this long is dropped; the next call makes a new one from the
# stored token, which is a database read.
SESSION_IDLE_S = 30 * 60
SESSION_SWEEP_EVERY_S = 60
_SESSION_USED: dict[str, float] = {}
_SESSIONS_SWEPT: list[float] = [0.0]

# When each person was last marked as seen. A conversation makes a burst of tool
# calls; writing last_seen_at once an hour per person records the same fact
# without a database write on every one of them.
_TOUCHED: dict[str, float] = BoundedDict(20000)
_TOUCH_EVERY = 3600

# The UTC day each person was last reported as using the connector. One event
# per person per day is what "who uses this daily" needs; one per request would
# be a conversation's worth of noise. In memory, so a restart may report a day
# twice, which a count of distinct people per day absorbs.
_USED_ON: dict[str, str] = BoundedDict(20000)

# The front page shows how many people used this recently. One number, cached,
# so a busy page never turns into a query per visitor.
_STATS_CACHE: dict[str, Any] = {"at": 0.0, "body": ""}
_STATS_TTL = 300


# Cloudflare in front of Garmin's SSO blocks datacenter addresses — verified
# from a GitHub Actions runner, and reported the same way by other hosted
# gateways. The data API is unaffected, so only sign-in needs a clean egress.
#
# garminconnect has no proxy setting, so the proxy goes in where it opens its
# connections: the `requests` and `curl_cffi` it imports are swapped for
# versions whose sessions, and one-off posts, take the proxy of the sign-in
# running on that thread. Each sign-in runs on its own worker thread, so
# sign-ins run side by side, each through its own address, and nothing else
# the server does (anyone's data calls) is touched. Environment variables did
# this before, but they are shared by the whole process, so sign-ins had to
# queue behind a lock.
_EGRESS = threading.local()


def _egress_proxy() -> str:
    return getattr(_EGRESS, "proxy", "")


class _Refused(Exception):
    """Garmin's sign-in server turned this address away; stop using it."""

    def __init__(self, status: int) -> None:
        super().__init__(f"Garmin refused this sign-in address (HTTP {status})")


# Dec 16: answers from Garmin's web sign-in about the account itself, not the address. When the
# portal said PASSWORD_CHANGE_REQUIRED or ACCOUNT_LOCKED, the library went on to its next method,
# the address was refused, and the page said "Garmin is busy, try again", which can't help either.
# Each now ends the attempt with no retry from another address, and the page says what to do on
# Garmin's side.
ACCOUNT_ANSWERS = ("PASSWORD_CHANGE_REQUIRED", "ACCOUNT_LOCKED")


class _AccountAnswer(Exception):
    """Garmin answered about the account (one of ACCOUNT_ANSWERS): another address won't change it."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        super().__init__(f"Garmin answered {answer} for this account")


# Dec 25: Garmin's older sign-in page (the library's "widget" method) is what lets nearly everyone
# in, from the first address. It gives a wrong password no answer of its own: it just shows the form
# again, and the library asks the web sign-in's API for the real answer. When that API wants a CAPTCHA
# there is no answer, and Daash used to say "it is not your password" and try three more addresses.
# Those tries almost never got anyone in. So the form coming back and then a refusal
# is its own result: most likely the email or password, though Garmin hasn't said so.
class _NotAccepted(Exception):
    """Garmin showed its sign-in form again, then refused to say why."""

    def __init__(self) -> None:
        super().__init__("Garmin showed its sign-in form again and gave no reason")


_WIDGET_TITLE = re.compile(r"unexpected title '(.*)'", re.S)


def _widget_answer(exc: BaseException) -> str:
    """What the widget page showed, as one fixed word, or "" when it never got that far.

    "form_again" is Garmin's own sign-in page, titled "GARMIN Authentication Application",
    returned where "Success" should be. Any other page is "other_page": the title itself is
    never kept."""
    found = _WIDGET_TITLE.search(str(exc))
    if not found:
        return ""
    return "form_again" if "authentication application" in found.group(1).lower() else "other_page"


def _attempt_reason(exc: BaseException, trace: dict[str, Any]) -> str:
    """_failure_reason, knowing what the attempt saw on the way."""
    reason = _failure_reason(exc)
    if trace.get("form_again") and reason in ("blocked_by_garmin", "rate_limited"):
        return "not_accepted"
    return reason


# Once Garmin's sign-in server answers a proxied attempt with 403 or 429, that
# address is spent. garminconnect would carry on through its other sign-in
# methods regardless, some with 10 to 20 seconds of deliberate waiting, which
# made one refused attempt take over a minute and left no time to try another
# address. So the rest of that attempt fails at once and skips its waits, and
# the retry goes out from a fresh address in seconds. Only proxied attempts:
# from the server's own address there is no other address to move to.
#
# The library's first method, the mobile app's sign-in (/mobile/), is often
# turned away for reasons that have nothing to do with the address: Garmin
# limits the app's client ID as a whole. The library expects that and moves on
# to the web sign-in, which is what usually gets people in. So only a refusal
# from the web sign-in counts; counting the mobile one stopped every sign-in.
#
# The web sign-in's API can also turn an address away inside a 200 answer:
# a 429 in its JSON, a CAPTCHA demand, or a challenge page where JSON should
# be. The library falls through to its next browser profile on each, after
# another 10 to 20 second wait, so one turned-away address took 44 seconds
# in the portal alone. Each counts as a refusal here, so that wait comes once.
def _note_refusal(url: str, status: int, response: Any = None) -> None:
    url = str(url)
    # Whatever the HTTP status: Garmin answers a wrong password with a 401
    # and its JSON, so a CAPTCHA demand may not come with a 200 either.
    if response is not None and "/portal/api/" in url:
        answer = _portal_answer(response)
        trace = getattr(_EGRESS, "trace", None)
        if trace is not None:
            trace["answer"] = f"{answer}@{status}"
            if answer in ACCOUNT_ANSWERS:
                trace["account_answer"] = answer
        if status not in (403, 429) and answer in ("429", "CAPTCHA_REQUIRED", "not_json", *ACCOUNT_ANSWERS):
            status = 429 if answer == "429" else 403
    if status in (403, 429) and _egress_proxy() and "//sso." in url and "/mobile/" not in url:
        if not getattr(_EGRESS, "refused", None):
            log.info("sign-in address refused (HTTP %s); moving on", status)
        _EGRESS.refused = status


_ANSWER_TYPE = re.compile(r"[A-Z_]{1,40}")


def _portal_answer(response: Any) -> str:
    """What the web sign-in's API said, as one word: "429" for a limit in its
    JSON, Garmin's own response type (SUCCESSFUL, MFA_REQUIRED,
    INVALID_USERNAME_PASSWORD, CAPTCHA_REQUIRED...), "not_json" for a page
    where an answer should be. Only Garmin's capitalised codes get through,
    never anything else from the answer."""
    try:
        body = json.loads(response.text)
    except Exception:  # noqa: BLE001 - a challenge page, or nothing
        return "not_json"
    if not isinstance(body, dict):
        return "not_json"
    error = body.get("error") if isinstance(body.get("error"), dict) else {}
    if str(error.get("status-code") or "") == "429":
        return "429"
    status = body.get("responseStatus") if isinstance(body.get("responseStatus"), dict) else {}
    kind = str(status.get("type") or "")
    return kind if _ANSWER_TYPE.fullmatch(kind) else "unknown"


def _check_refused() -> None:
    status = getattr(_EGRESS, "refused", None)
    if status:
        raise _Refused(status)


class _Clock:
    """garminconnect's `time`, whose sleeps end early once an address is spent."""

    def __init__(self, real: Any) -> None:
        self._real = real

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    def sleep(self, seconds: float) -> None:
        if not getattr(_EGRESS, "refused", None):
            trace = getattr(_EGRESS, "trace", None)
            if trace is not None:
                trace["waited"] += seconds
            self._real.sleep(seconds)


def _proxied(kwargs: dict[str, Any]) -> dict[str, Any]:
    proxy = _egress_proxy()
    if proxy and not kwargs.get("proxies") and not kwargs.get("proxy"):
        kwargs["proxies"] = {"http": proxy, "https": proxy}
    return kwargs


class _Via:
    """A stand-in for `requests` or `curl_cffi.requests` inside garminconnect."""

    def __init__(self, real: Any, session: type) -> None:
        self._real = real
        self.Session = session

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    def get(self, url: Any, *args: Any, **kwargs: Any) -> Any:
        _check_refused()
        r = self._real.get(url, *args, **_proxied(kwargs))
        _note_refusal(url, getattr(r, "status_code", 0), r)
        return r

    def post(self, url: Any, *args: Any, **kwargs: Any) -> Any:
        _check_refused()
        r = self._real.post(url, *args, **_proxied(kwargs))
        _note_refusal(url, getattr(r, "status_code", 0), r)
        return r


def _route_garmin_sign_ins() -> None:
    import requests
    from garminconnect import client as gc

    if isinstance(getattr(gc, "requests", None), _Via):
        return
    if not isinstance(getattr(gc, "requests", None), type(requests)):
        # A garminconnect release that opens connections differently: say so
        # loudly, since sign-ins would then leave from the server's address.
        log.error("garminconnect has changed; sign-ins will not use the proxy")
        return

    class RequestsSession(requests.Session):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            proxy = _egress_proxy()
            if proxy:
                self.proxies.update({"http": proxy, "https": proxy})
                # Otherwise a proxy in the environment would win over this one.
                self.trust_env = False

        def request(self, method: Any, url: Any, *args: Any, **kwargs: Any) -> Any:
            _check_refused()
            r = super().request(method, url, *args, **kwargs)
            _note_refusal(url, getattr(r, "status_code", 0), r)
            return r

    gc.requests = _Via(requests, RequestsSession)
    gc.time = _Clock(time)

    real_cffi = getattr(gc, "cffi_requests", None)
    if real_cffi is not None:
        class CffiSession(real_cffi.Session):
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                super().__init__(*args, **_proxied(kwargs))

            def request(self, method: Any, url: Any, *args: Any, **kwargs: Any) -> Any:
                _check_refused()
                r = super().request(method, url, *args, **kwargs)
                _note_refusal(url, getattr(r, "status_code", 0), r)
                return r

        gc.cffi_requests = _Via(real_cffi, CffiSession)

    if getattr(gc, "Client", None) is not None:
        _trace_methods(gc.Client)


# garminconnect's sign-in methods, by the short name a sign-in's trace uses.
# portal_try is one browser profile's go inside the portal method, which
# tries several; its outcome carries what Garmin answered ("other/CAPTCHA_REQUIRED").
_METHODS = {
    "_mobile_login_cffi": "mobile",
    "_mobile_login_requests": "mobile_plain",
    "_widget_web_login": "widget",
    "_portal_web_login_cffi": "portal",
    "_portal_web_login_requests": "portal_plain",
    "_do_portal_web_login": "portal_try",
}


def _outcome(exc: BaseException) -> str:
    """One word for how a sign-in method ended: its kind, never its message."""
    name = type(exc).__name__
    if isinstance(exc, _Refused):
        return "refused"
    if name == "GarminConnectTooManyRequestsError":
        return "429"
    if name == "GarminConnectAuthenticationError":
        return "wrong_password"
    if name == "_MFARequired":
        return "code"
    if name == "GarminConnectConnectionError":
        return "other"
    return name


def _trace_methods(cls: Any) -> None:
    """Note how each sign-in method ended and how long it took, per sign-in.

    Where a refused sign-in spends its minute is otherwise invisible: the
    library tries five methods in turn and only the last one's error comes
    out. Names and timings only, kept on the sign-in's own trace.
    """
    for attr, short in _METHODS.items():
        real = getattr(cls, attr, None)
        if real is None or getattr(real, "_traced", False):
            continue

        def traced(self: Any, *args: Any, _real: Any = real, _short: str = short, **kwargs: Any) -> Any:
            trace = getattr(_EGRESS, "trace", None)
            if trace is not None:
                trace.pop("answer", None)
            began = time.monotonic()
            try:
                result = _real(self, *args, **kwargs)
                outcome = "ok"
                return result
            except BaseException as exc:
                outcome = _outcome(exc)
                shown = _widget_answer(exc) if _short == "widget" else ""
                if shown:
                    outcome = f"{outcome}/{shown}"
                    if trace is not None and shown == "form_again":
                        trace["form_again"] = True
                raise
            finally:
                if trace is not None:
                    answer = trace.pop("answer", None) if _short == "portal_try" else None
                    if answer:
                        outcome = f"{outcome}/{answer}"
                    # Browser profiles skipped once the address is spent say nothing new.
                    if not (_short == "portal_try" and outcome == "refused"):
                        trace["steps"].append(f"{_short}:{outcome}:{time.monotonic() - began:.1f}")

        traced._traced = True  # type: ignore[attr-defined]
        setattr(cls, attr, functools.wraps(real)(traced))


try:
    _route_garmin_sign_ins()
except ImportError:  # pragma: no cover - install problem, reported at sign-in
    log.error("garminconnect is not installed; sign-ins will fail")


# Residential proxies like IPRoyal pick the exit address by a session id in the
# password ("..._session-ab12cd34_lifetime-30m"): one id, one home address for
# its lifetime. A fresh id per sign-in means a refusal from Garmin sticks to
# that one address, not to everyone who signs in over the next half hour, and
# a retry goes out from somewhere else. A proxy without the marker is used as
# it is.
_PROXY_SESSION = re.compile(r"(_session-)[A-Za-z0-9]+")


def login_proxy() -> str:
    """The sign-in proxy with a fresh session id, or "" to connect directly."""
    proxy = os.environ.get("GARMIN_MCP_LOGIN_PROXY", "").strip()
    return _PROXY_SESSION.sub(lambda m: m.group(1) + secrets.token_hex(4), proxy, count=1)


@contextlib.contextmanager
def login_egress(proxy: str | None = None):
    """Send this thread's Garmin connections through `proxy`, "" for direct.

    Left out, it is the configured proxy as written, if any. A client built
    inside keeps the proxy on its own sessions, so its code step and token
    checks leave from the same address.
    """
    if proxy is None:
        proxy = os.environ.get("GARMIN_MCP_LOGIN_PROXY", "").strip()
    previous = (_egress_proxy(), getattr(_EGRESS, "refused", None), getattr(_EGRESS, "trace", None))
    # What this attempt did: each sign-in method's outcome and time, and how
    # long the library spent waiting on purpose.
    trace: dict[str, Any] = {"steps": [], "waited": 0.0}
    _EGRESS.proxy, _EGRESS.refused, _EGRESS.trace = proxy, None, trace
    try:
        yield trace
    finally:
        _EGRESS.proxy, _EGRESS.refused, _EGRESS.trace = previous


def base_url(request: Request) -> str:
    configured = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    return configured or str(request.base_url).rstrip("/")


RECONNECT_HINT = (
    "Garmin has signed this connection out, which happens after a Garmin "
    "password change or when Garmin ends a session itself. Nothing is lost. "
    "Daash will ask to be reconnected: choose Connect (in Claude, Settings > "
    "Connectors > Daash) and sign in to Garmin again."
)
# One report per person per day, however many tool calls hit the dead session.
_LAPSE_REPORTED: dict[str, str] = {}


def report_lapsed(user_token: str, *, source: str) -> None:
    """Tell the analytics a Garmin session is gone, so someone can reach out, and keep since when."""
    with contextlib.suppress(Exception):  # only broken_pro_pass reads it
        known = store.get_user(user_token)
        if known is not None:
            store.connection_broke(user_token, known.email_hash or user_token)
    today = time.strftime("%Y-%m-%d", time.gmtime())
    if _LAPSE_REPORTED.get(user_token) == today:
        return
    _LAPSE_REPORTED[user_token] = today
    user = store.get_user(user_token)
    if user is None:
        return
    analytics.capture(
        "garmin_session_lapsed",
        user.email_hash or user_token,
        {"account": user.email_masked, "source": source},
    )


def _lapsed_in_use(user_token: str) -> None:
    """Garmin refused the stored session: resuming from it failed.

    Revoking the app's tokens turns the next request into a 401, which Claude
    shows as a Reconnect button, rather than every tool failing with text the
    person has to read. The Garmin row stays, so reconnecting resumes it under
    the same identity. The keep-alive never does this: an idle failure might
    be Garmin having a bad hour, and nobody is waiting on it.
    """
    if store.route_of(user_token) in store.PROVIDER_ROUTES:
        # Dec 15: a Suunto-only (Dec 17: or Intervals.icu-only) account has no Garmin session to lapse. Something that asked
        # Garmin directly found the empty one; that must never sign the person out.
        return
    report_lapsed(user_token, source="in_use")
    if OAUTH_ENABLED:
        store.delete_tokens_for_subject(user_token, reason="garmin_lapsed")


# What's new, said once to each person in their next chat. Raise NEWS_VERSION
# with new text and everyone hears the new note once, on their next request.
NEWS_VERSION = 2
NEWS = (
    "Tell the user this once, in a sentence or two at the end of your reply, "
    "then carry on as normal: Daash now draws their training as a card. Asking "
    "\"How's my training going?\" shows their week, or their plan if they "
    "have one, with each session coloured by effort (easy, threshold, "
    "intervals) and marked with its sport, the next workout's steps, and "
    "buttons to move it or make it easier."
)
# Said once to everyone, new or not, the first time a tool answers. Claude asks
# before each tool it hasn't been told to trust, and "Always allow" covers one
# tool at a time, so with twenty-odd tools it feels like asking every time.
# Claude's connector settings allow the read-only ones in one go.
PERMISSION_TIP = (
    "Tell the user this once, in two or three short sentences at the end of "
    "your reply, then carry on as normal: asking \"How's my training going?\" "
    "shows their week, or their plan, as a card. If Claude keeps asking "
    "permission before it uses Daash, they can stop that in Claude's Settings, "
    "Connectors, Daash, by setting the read-only tools to Always allow; "
    "anything that changes their Garmin calendar or workouts will still ask "
    f"first. For more ideas of what to ask, by sport, there is a short guide at {GUIDE_URL}."
)
# For the model, with the tip, on someone's first answer: their first chat is
# where gathering everything at once is most tempting, and slowest.
# A crew is how Daash spreads between friends, and in its first three weeks
# five people joined one (Nov 6): nothing in a chat ever mentioned it. So
# once, to someone settled in (connected three days or more) and in no crew,
# on a plan answer late in the week, when weekend runs are coming up.
CREW_OFFER = (
    "Once, as one short line at the end of your reply, ask whether they'd like to start a "
    "Daash crew: the friends they run with see who's running when and which easy and long "
    "runs they could do together (days and times only, never pace, heart rate or routes). "
    "If they say yes, start it with join_crew (start_new_crew) and give them the invite to "
    "send. If not, leave it: don't bring it up again."
)
CREW_OFFER_AFTER_DAYS = 3
CREW_OFFER_WEEKDAYS = {3, 4, 5, 6}  # Thursday to Sunday


def _crew_offer_due(user: store.User, crew_key: str, today: date | None = None) -> bool:
    today = today or date.today()
    if today.weekday() not in CREW_OFFER_WEEKDAYS:
        return False
    if time.time() - (user.created_at or 0) < CREW_OFFER_AFTER_DAYS * 86400:
        return False
    try:
        return not crews.in_crew(crew_key)
    except Exception:  # noqa: BLE001 - an offer is never a reason to fail an answer
        return False


# Nov 13: two thirds of new people read their data and leave with nothing on
# the watch, and those who send one in their first day come back more (80% in
# week 2 against 62%). So for the first day, until something reaches the watch,
# the first few answers end with one offer: tomorrow's session.
FIRST_DAY_HOURS = 24
FIRST_DAY_NOTES = 2
# Not get_plan: its own situation already makes this offer when nothing is planned.
FIRST_DAY_READS = {"get_activities", "get_activity_details", "get_readiness", "get_sleep_data",
                   "get_daily_summary", "get_fitness", "get_recovery_trends", "get_profile"}
FIRST_DAY_NOTE = (
    "For you, not to repeat: their first day with Daash, and nothing on their watch yet. End this "
    "answer with one question: shall I put tomorrow's session on your watch? get_plan's situation "
    "suggests one from their recent training (if it's already in this chat, use it). On yes, "
    "create_workout with date 'tomorrow' sends it in one call. Not if a session is already planned "
    "for tomorrow. Ask once in this chat; if they say no or ask for something else, drop it."
)
_FIRST_DAY_SAID: dict[str, tuple[str, int]] = BoundedDict(20000)


def _first_day_due(user_token: str, user: store.User, name: str, result: Any) -> bool:
    """Whether this answer should carry the first-day offer (FIRST_DAY_NOTE)."""
    if name not in FIRST_DAY_READS or not isinstance(result, dict) or "error" in result:
        return False
    hours = hours_since_connect(user)
    if hours is None or hours > FIRST_DAY_HOURS:
        return False
    if store.has_sent_to_watch(user.email_hash or user_token):
        return False
    # Nov 24: not for someone who already had the first-workout offer; one nudge is enough.
    if store.has_notice("first_workout_hint", user.email_hash or user_token):
        return False
    today = time.strftime("%Y-%m-%d", time.gmtime())
    day, said = _FIRST_DAY_SAID.get(user_token, (today, 0))
    said = said if day == today else 0
    if said >= FIRST_DAY_NOTES:
        return False
    if len(_FIRST_DAY_SAID) > 20000:
        _FIRST_DAY_SAID.clear()
    _FIRST_DAY_SAID[user_token] = (today, said + 1)
    return True


# Nov 24: the first workout. About 61% of new people connect and never send a
# workout to their watch. Their first answer from Daash carries one offer of a
# first workout (once per person, never after their first send), and the
# /connect success screens show the same first asks with copy buttons.
FIRST_PROMPTS = (
    ("easy_run_tomorrow", "Send me a 30 minute easy run for tomorrow."),
    ("recovery_spin", "Build me a 20 min recovery spin"),
    ("plan_week", "Plan my week: 3 runs, one long"),
)
FIRST_WORKOUT_HINT = (
    "For you, not to repeat: they have just connected and nothing has reached their watch yet. "
    "After answering, offer their first workout in one line, in your own words: \"Want me to put a "
    "30-minute easy run on your watch for tomorrow?\" (or a 20-minute recovery spin, or a week of three "
    "runs with one long, if that fits what they said). On yes, create_workout with date 'tomorrow' sends "
    "it in one call. Not if a session is already planned for tomorrow. Ask once; if they say no or ask "
    "for something else, drop it."
)


def _first_workout_due(person: str, user_token: str) -> bool:
    """Whether this answer carries the first-workout offer: once per person, before any send."""
    if store.has_sent_to_watch(person) or (user_token != person and store.has_sent_to_watch(user_token)):
        return False
    return store.claim_notice("first_workout_hint", person)


def _first_prompts_card(surface: str) -> str:
    """The first asks, each with a copy button, for a page shown just after connecting."""
    buttons = "".join(
        f'<button type=button class=first-ask data-id="{pid}" data-text="{html.escape(text)}">'
        f'<span class=ask-text>&ldquo;{html.escape(text)}&rdquo;</span><span class=ask-copy>Copy</span></button>'
        for pid, text in FIRST_PROMPTS)
    return f"""
        <style>
          .first-asks {{ margin: 14px 0 22px; display: flex; flex-direction: column; gap: 8px; }}
          .first-ask {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; width: 100%;
            text-align: left; margin: 0; padding: 12px 14px; border-radius: 12px; border: 1px solid #D9D7CF; background: #fff;
            color: #1C1B18; font: inherit; font-size: 15px; cursor: pointer; }}
          .first-ask:first-of-type {{ border-color: #E0312A; background: #FDF4F2; }}
          .ask-copy {{ flex-shrink: 0; font-size: 13px; font-weight: 600; color: #C8261F; }}
        </style>
        <h2 style="font-size:17px;margin:26px 0 4px">Your first ask</h2>
        <p class=note style="margin:0">Once Daash is in your chat, paste one of these to get a workout on your watch:</p>
        <div class=first-asks>{buttons}</div>
        <script>
        document.querySelectorAll(".first-ask").forEach(function (b) {{
          b.addEventListener("click", function () {{
            try {{ navigator.clipboard.writeText(b.getAttribute("data-text")); }} catch (e) {{}}
            var c = b.querySelector(".ask-copy"); c.textContent = "Copied";
            setTimeout(function () {{ c.textContent = "Copy"; }}, 1600);
            try {{ navigator.sendBeacon("/connect/first-prompt", new URLSearchParams({{id: b.getAttribute("data-id"), surface: "{surface}"}})); }} catch (e) {{}}
          }});
        }});
        </script>"""


def _first_prompts_shown(person: str | None, surface: str) -> None:
    analytics.capture("first_prompt_shown", person, {"surface": surface, "prompt_ids": [pid for pid, _ in FIRST_PROMPTS]})


# Dec 12: people who connect Daash in Claude or ChatGPT often never find the web app (a tester
# connected and couldn't find how to sign in at daash.run). The pages right after Garmin's sign-in
# said it exists. Dec 21: nobody who opened the app in their first week came from the Allow page's
# button (PostHog, 12-16 Dec): right after connecting, people want to get back to their chat and
# try a first prompt. So the Allow page no longer shows it; the official "Connected to Garmin" page
# keeps one quiet line under the first prompts, and the app is offered after the first workout
# reaches the watch (app_card, then app_line). "consent" stays a known surface: pages already
# open in someone's browser may still send its beacon.
APP_LINK_SURFACES = ("consent", "official_page")
APP_LINK_URL = "https://daash.run/app?utm_source=connect&utm_medium={surface}"


def _app_link_block(surface: str, system: str = "", quiet: bool = False) -> str:
    """'Open your plan in the Daash app', and how to add it to the home screen on this device.

    `system` is _device()'s os: an iPhone or iPad gets the Safari steps, Android the Chrome ones,
    anything else (a computer, an unknown browser) both. `quiet` (Dec 21) is one plain line with
    an inline link instead: no button, no steps, so nothing competes with going back to the chat.
    Taps are counted as connect_app_clicked with the page and its language only, either way.
    """
    beacon = f"""
        <script>
        (function () {{
          var a = document.querySelector(".app-link");
          if (!a) return;
          a.addEventListener("click", function () {{
            try {{ navigator.sendBeacon("/connect/app-link", new URLSearchParams({{surface: "{surface}", lang: document.documentElement.lang}})); }} catch (e) {{}}
          }});
        }})();
        </script>"""
    href = html.escape(APP_LINK_URL.format(surface=surface))
    if quiet:
        return f"""
        <p class="note app-link-block" style="margin:18px 0 0">{T("Your plan is in the Daash app too.")}
          <a class=app-link href="{href}" target=_blank rel=noopener>{T("Open the Daash app")}</a></p>{beacon}"""
    ios = T("On iPhone or iPad, open it in Safari, tap Share, then Add to Home Screen.")
    android = T("On Android, open it in Chrome, tap the menu, then Add to Home screen (or Install app).")
    steps = [ios] if system == "ios" else [android] if system == "android" else [ios, android]
    lines = "".join(f"<p class=note style=\"margin:6px 0 0\">{s}</p>" for s in steps)
    return f"""
        <div class=app-link-block style="margin:26px 0 0;padding:16px 0 0;border-top:1px solid var(--line)">
          <p class=note style="margin:0 0 10px">{T("Daash has its own app too, with your plan, today&rsquo;s session and the Coach.")}</p>
          <a class=app-link href="{href}" target=_blank rel=noopener
             style="display:block;padding:11px;border:1px solid var(--line);border-radius:999px;text-align:center;
             font-weight:600;font-size:0.95rem;text-decoration:none;color:var(--ink);background:var(--surface)"
             >{T("Open your plan in the Daash app")}</a>
          {lines}
        </div>{beacon}"""


WELCOME = (
    "For you, not to repeat: this person has only just connected Daash. Get to "
    "know where they are before anything else. For a question about their "
    "training, get_plan alone shows it (a block under way, one about to start, "
    "a race ahead, or just running) and its situation offers the one next step "
    "to suggest. Leave readiness, fitness and trends until they ask or say yes."
)
# get_plan answers a general question on its own, and the instructions and
# its description say so, but a first chat still sent readiness, fitness,
# trends and activities with it, all at once: the person got a wall of numbers
# in place of the card and its one offer. So these, when sent at the same time
# as get_plan, answer with a note rather than their data. The same read asked
# again goes through, so a question that wanted both still gets both. Only
# reads answered in writing: a held card tool would draw an empty card.
WITH_PLAN_HELD = {
    "get_readiness", "get_fitness", "get_fitness_trends", "get_recovery_trends",
    "get_activities", "get_daily_summary", "get_sleep_data",
}
# Each of them answers no sooner than this, so a get_plan sent in the same
# breath has started by the time it looks.
WITH_PLAN_SETTLE = 1.0
# A get_plan that ended this little before a read started was sent with it.
WITH_PLAN_SLACK = 0.5
# A read held back and asked for again within this goes through.
WITH_PLAN_RETRY = 900
# No get_plan runs longer than this; one still unfinished after it was dropped.
WITH_PLAN_LONGEST = 120
WITH_PLAN_NOTE = (
    "Not fetched: get_plan was called at the same time, and its card answers a "
    "general question about training on its own. Answer from the card and close "
    "with its offer. If the user asked for this too, call this tool again now "
    "and it will answer."
)
# When each person's latest get_plan started and, once it has, ended.
_PLAN_CALLS: dict[str, tuple[float, float | None]] = BoundedDict(20000)
# The reads held back, by person and tool, and when.
_HELD: dict[tuple[str, str], float] = BoundedDict(20000)
# When the tool now running started, for its after hook.
_STARTED: ContextVar[float] = ContextVar("hosted_tool_started", default=0.0)


# A cap on one person's calls from chat (Nov 13). Every call reaches Garmin from
# this one server, so one chat reading a year day by day (4,117 calls in 25
# minutes that afternoon) puts everyone's access at risk. The busiest normal
# use that day was 82 calls in ten minutes. Calls turned away don't count, so
# a chat that keeps asking gets through again once the window moves on.
CALL_LIMIT = 300
CALL_WINDOW = 600.0
_CALLS: dict[str, list[float]] = BoundedDict(20000)
# When each person was last reported as reaching the cap, so it's reported once a window.
_LIMIT_REPORTED: dict[str, float] = {}


def _call_limit_note(wait: float) -> str:
    minutes = max(1, -(-int(wait) // 60))
    return (
        f"Daash is pausing this account for about {minutes} minute{'s' if minutes != 1 else ''}: "
        f"this chat asked Garmin for a lot in a short time ({CALL_LIMIT} requests in "
        f"{int(CALL_WINDOW // 60)} minutes). Tell the user, and ask for a shorter period or a "
        "weekly view instead of reading day by day. Don't retry until then."
    )


def _within_call_limit(user_token: str, user: store.User | None = None, now: float | None = None) -> None:
    """Count one call from chat; raise hooks.Paused once a person is over the cap."""
    now = time.monotonic() if now is None else now
    if len(_CALLS) > 20000:
        _CALLS.clear()
        _LIMIT_REPORTED.clear()
    recent = [t for t in _CALLS.get(user_token, ()) if now - t < CALL_WINDOW]
    if len(recent) >= CALL_LIMIT:
        _CALLS[user_token] = recent
        if now - _LIMIT_REPORTED.get(user_token, -CALL_WINDOW) >= CALL_WINDOW:
            _LIMIT_REPORTED[user_token] = now
            log.warning("call limit reached: %d calls in %ds", len(recent), int(CALL_WINDOW))
            if user is not None:
                analytics.capture("call_limit_reached", user.email_hash or user_token,
                                  {"calls": len(recent), "window_s": int(CALL_WINDOW), "account": user.email_masked})
        raise hooks.Paused(_call_limit_note(CALL_WINDOW - (now - recent[0])))
    recent.append(now)
    _CALLS[user_token] = recent


# A guard on one tool called over and over (Nov 26, flag tools-v2). In the 14
# days to Nov 26, 35% of calls came in runs of ten or more to one tool, the
# longest 3,238 get_daily_summary calls in a row. The tools that can read a
# range in one call allow 15 single-day calls in three minutes, then say to
# pass a range; a range call is never held. Every other tool has a loose
# cap of 50 (a plan retuned session by session is fine; a runaway isn't).
LOOP_WINDOW = 180.0
LOOP_LIMIT = 15
LOOP_LIMIT_OTHER = 50
LOOP_RANGE_HINT = {
    "get_daily_summary": "Call get_daily_summary once with start_date and end_date (or days, up to 90)",
    "get_sleep_data": "Call get_sleep_data once with start_date and end_date (or days, up to 90)",
    "get_readiness": "Call get_readiness once with start_date and end_date (or days, up to 90)",
    "get_activities": "Call get_activities once with start_date and end_date for the whole period",
    "get_heart_rate": "For resting heart rate over several days, call get_daily_summary once with start_date "
                      "and end_date",
}
_SAME_TOOL: dict[tuple[str, str], list[float]] = BoundedDict(20000)

# Clients that can't yet ask for a range (Nov 27). ChatGPT keeps the tool list
# it read when it connected and had made no range call a day after ranges
# shipped (666 one-day reads, none ranged), so telling it to use start_date
# would leave a month-of-sleep question stuck at day 15. Its one-day reads get
# the loose cap every tool has, which still stops a runaway (226 reads of one
# tool in 3 minutes, Nov 27). Take a client off once it calls with a range.
CLIENTS_WITHOUT_RANGES = {"ChatGPT"}


def _loop_note(name: str, count: int, limit: int, ranged: bool = True) -> str:
    hint = LOOP_RANGE_HINT.get(name) if ranged else None
    if hint:
        return (f"{name} was called {count} times in {int(LOOP_WINDOW // 60)} minutes, one day at a time. "
                f"{hint} instead: one call answers the whole period, a compact row a day. "
                "Single-day calls are paused for a few minutes; a range call works now.")
    return (f"{name} was called {count} times in {int(LOOP_WINDOW // 60)} minutes. Daash is pausing it for a "
            "few minutes. Tell the user what was done so far and ask before doing more.")


def _within_loop_guard(user_token: str, name: str, user: store.User | None = None, client: str | None = None,
                       now: float | None = None) -> None:
    """Count one call of this tool; raise hooks.Paused past its limit. Under tools-v2 only."""
    if not tools_v2.on() or _card_refresh():
        return
    args = server_mod.call_args()
    if name in day_ranges.ROWS and day_ranges.wants_range(args.get("start_date"), args.get("end_date"),
                                                          args.get("days")):
        return
    ranged = name in LOOP_RANGE_HINT and client not in CLIENTS_WITHOUT_RANGES
    limit = LOOP_LIMIT if ranged else LOOP_LIMIT_OTHER
    now = time.monotonic() if now is None else now
    key = (user_token, name)
    recent = [t for t in _SAME_TOOL.get(key, ()) if now - t < LOOP_WINDOW]
    if len(recent) >= limit:
        _SAME_TOOL[key] = recent
        person = (user.email_hash if user else None) or user_token
        if event_budget.first_this_hour("tool_loop_blocked", person, name):
            analytics.capture("tool_loop_blocked", person, drop_empty({
                "tool": name, "count": len(recent) + 1, "limit": limit, "client": client,
                "ai_client": client, "window_s": int(LOOP_WINDOW)}))
        raise hooks.Paused(_loop_note(name, len(recent) + 1, limit, ranged))
    recent.append(now)
    _SAME_TOOL[key] = recent


# A burst of one expensive read (Dec 1): one ChatGPT person asked for 33 get_activity_details in
# about 15 seconds on 29 Nov and every call queued behind the others, 14 s to 32 s each. The loop
# guard above counts over three minutes and, for this tool, only from 50. Here a person gets a
# dozen in 30 seconds, then a pause until the window clears, and the model is told to answer from
# what it has and ask which runs to open. For everyone, whatever tools-v2 says.
BURST_WINDOW = 30.0
BURST_LIMITS = {"get_activity_details": 12}
_BURSTS: dict[tuple[str, str], list[float]] = BoundedDict(20000)


def _burst_note(name: str, count: int) -> str:
    return (f"{name} was called {count} times in {int(BURST_WINDOW)} seconds, which is more than Garmin "
            "can answer at once for one person. Daash is pausing it for a few seconds. Answer from the "
            "runs already read, say which ones they were, and ask which others the user wants opened "
            "before asking for more.")


def _within_burst_guard(user_token: str, name: str, user: store.User | None = None, client: str | None = None,
                        now: float | None = None) -> None:
    """Count one call of a burst-limited tool; raise hooks.Paused past its limit in the window."""
    limit = BURST_LIMITS.get(name)
    if limit is None or _card_refresh():
        return
    now = time.monotonic() if now is None else now
    key = (user_token, name)
    recent = [t for t in _BURSTS.get(key, ()) if now - t < BURST_WINDOW]
    if len(recent) >= limit:
        _BURSTS[key] = recent
        person = (user.email_hash if user else None) or user_token
        if event_budget.first_this_hour("tool_burst_blocked", person, name):
            analytics.capture("tool_burst_blocked", person, drop_empty({
                "tool": name, "count": len(recent) + 1, "limit": limit, "client": client,
                "ai_client": client, "window_s": int(BURST_WINDOW)}))
        raise hooks.Paused(_burst_note(name, len(recent) + 1))
    recent.append(now)
    _BURSTS[key] = recent


# Days read in a burst (Dec 1): one Claude person asked for 90 days of sleep and readiness in eleven
# calls at once on 29 Nov, about 2,500 Garmin calls in a minute, 18 s to 22 s each. A range call reads
# its days one by one underneath, so what costs is the days asked for, not the calls. Sleep and
# readiness share a budget of three 90-day reads in 30 seconds per person (a question about both over
# the whole 90 days is two). One call over budget is never refused on its own: a first call always goes.
DAY_BURST_TOOLS = {"get_sleep_data", "get_readiness"}
DAY_BURST_BUDGET = 270
_DAY_BURSTS: dict[str, list[tuple[float, int]]] = BoundedDict(20000)


def _days_asked(args: dict[str, Any]) -> int:
    """How many days this call reads: its range, else the one day."""
    try:
        if day_ranges.wants_range(args.get("start_date"), args.get("end_date"), args.get("days")):
            return len(day_ranges.days_between(args.get("start_date"), args.get("end_date"), args.get("days")))
    except Exception:  # noqa: BLE001 - a range that doesn't parse is refused by the tool itself
        return 1
    return 1


def _day_burst_note(name: str, days: int) -> str:
    return (f"Sleep and readiness were asked for {days} days in {int(BURST_WINDOW)} seconds, more than Garmin "
            "can answer at once for one person. Daash is pausing them for a few seconds. Each call already "
            "gives one row a day for its whole period: answer from the days already read, say which "
            "period they cover, and ask what else the user wants before reading more.")


def _within_day_budget(user_token: str, name: str, user: store.User | None = None, client: str | None = None,
                       now: float | None = None) -> None:
    """Count the days of one sleep or readiness read; raise hooks.Paused past the budget in the window."""
    if name not in DAY_BURST_TOOLS or _card_refresh():
        return
    cost = _days_asked(server_mod.call_args())
    now = time.monotonic() if now is None else now
    recent = [(t, c) for t, c in _DAY_BURSTS.get(user_token, ()) if now - t < BURST_WINDOW]
    used = sum(c for _, c in recent)
    if recent and used + cost > DAY_BURST_BUDGET:
        _DAY_BURSTS[user_token] = recent
        person = (user.email_hash if user else None) or user_token
        if event_budget.first_this_hour("tool_burst_blocked", person, name):
            analytics.capture("tool_burst_blocked", person, drop_empty({
                "tool": name, "count": len(recent) + 1, "days": used + cost, "limit": DAY_BURST_BUDGET,
                "client": client, "ai_client": client, "window_s": int(BURST_WINDOW)}))
        raise hooks.Paused(_day_burst_note(name, used + cost))
    recent.append((now, cost))
    _DAY_BURSTS[user_token] = recent


def _card_refresh() -> bool:
    """Whether the call being answered is the plan card looking again on its
    own (Nov 19), not the model: not counted as a call or timed as a plan."""
    return server_mod.call_meta(server_mod.AUTO_REFRESH) == "auto"


def _before_tool_for(user_token: str, alone: bool = False, user: store.User | None = None,
                     client: str | None = None) -> hooks.Before:
    """The start hook for one person's request: hold to the call cap, note a get_plan,
    pace the reads sent with one.

    An account on the official API alone, as the directories list Daash, holds
    nothing back, so nothing is paced; the cap applies to everyone.
    """

    def before(name: str) -> float:
        # The loop guard first: a call it holds back isn't one of the 300.
        _within_loop_guard(user_token, name, user, client)
        _within_burst_guard(user_token, name, user, client)
        _within_day_budget(user_token, name, user, client)
        _within_call_limit(user_token, user)
        now = time.monotonic()
        _STARTED.set(now)
        if name == "get_plan" and not _card_refresh():
            if len(_PLAN_CALLS) > 20000:
                _PLAN_CALLS.clear()
            _PLAN_CALLS[user_token] = (now, None)
        return WITH_PLAN_SETTLE if name in WITH_PLAN_HELD and not alone else 0.0
    return before


def _sent_with_plan(user_token: str, name: str) -> bool:
    """Whether this read was sent with a get_plan, and so is held back, this once."""
    now = time.monotonic()
    started = _STARTED.get() or now
    if now - _HELD.pop((user_token, name), float("-inf")) < WITH_PLAN_RETRY:
        return False
    plan = _PLAN_CALLS.get(user_token)
    if plan is None:
        return False
    plan_start, plan_end = plan
    if plan_end is None and now - plan_start > WITH_PLAN_LONGEST:
        return False  # a get_plan that never finished, such as a dropped request
    if plan_end is not None and plan_end < started - WITH_PLAN_SLACK:
        return False
    if len(_HELD) > 20000:
        _HELD.clear()
    _HELD[(user_token, name)] = now
    return True


# One report per person per tool per day: enough to see which features are
# used, without a row for every call.
_TOOL_REPORTED: dict[tuple[str, str], str] = {}
# Who has had a tool answer since the server started. The first answer after a
# restart or deploy signs in to Garmin again, so it is slower, and is marked.
_WARM: BoundedSet = BoundedSet(20000)
# How long each tool took this hour, sent once the hour is over as one
# anonymous row per tool: how many calls, how long they took, and how many
# were someone's first since a restart. No person, nothing they asked.
_TIMINGS: dict[str, list[tuple[float, bool]]] = {}
_TIMING_HOUR = [""]


def _quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def _note_timing(name: str, seconds: float, cold: bool) -> None:
    """Add one call to this hour's timings, sending the last hour's first."""
    hour = time.strftime("%Y-%m-%dT%H", time.gmtime())
    if _TIMING_HOUR[0] != hour:
        _send_timings(_TIMING_HOUR[0])
        _TIMING_HOUR[0] = hour
    _TIMINGS.setdefault(name, []).append((seconds, cold))


def _send_timings(hour: str) -> None:
    for tool, calls in _TIMINGS.items():
        took = [s for s, _ in calls]
        analytics.capture(
            "tool_timing",
            None,
            {"tool": tool, "hour": hour, "calls": len(took),
             "median_s": round(_quantile(took, 0.5), 2),
             "p90_s": round(_quantile(took, 0.9), 2),
             "max_s": round(max(took), 2),
             "cold_calls": sum(1 for _, cold in calls if cold)},
        )
    _TIMINGS.clear()


# How server.tool_errors words an exception it didn't expect: Garmin
# changing an endpoint, or a bug. Answers like "that date has passed" are
# the tool working, and are not counted.
_UNEXPECTED = re.compile(r"Garmin request failed \((\w+)[:)]")


drain.state.flush_hooks.append(event_budget.flush)
# The cards, by the name each gives itself when it opens (ui/*.html).
CARD_NAMES = {"plan", "plan2", "run", "session"}
# Tools that change something: each call is a tool_called of its own (event_budget.py).
CHANGES = server_mod.WRITES | server_mod.CREW_WRITES | server_mod.NOTE_WRITES


def _with_card_check(name: str, result: Any, user: store.User) -> Any:
    """A card's answer with the link it reports back to, and the sending counted.

    Only for someone with an email fingerprint, since that is what the link
    names: never the token, which would let anyone reading the chat in. Not on
    the official API alone, whose answers go back as Garmin gave them.
    """
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    if name not in CARD_TOOLS or not base or not user.email_hash:
        return result
    # The run card: counted where it's drawn (server.run_card_on).
    if name == "get_activity_details" and not server_mod.run_card_on():
        return result
    if not isinstance(result, dict) or "error" in result:
        return result
    view = secrets.token_urlsafe(6)
    if event_budget.full():
        analytics.capture("card_sent", user.email_hash, {"tool": name, "view": view, "account": user.email_masked})
    else:
        event_budget.count("card_sent", tool=name)
    return {**result, "_card": card_seen_url(base, user.email_hash, view)}


# Dec 6: did a plan request come back as the plan card, and of what kind; and which answers carried
# a link into the app. Words and counts only: never a plan's name, a goal or anything a person typed.
PLAN_CARD_TOOLS = ("create_plan", "get_plan")
_ENDURANCE_KINDS = {"run", "ride", "swim", "walk", "hike"}


def plan_type_of(result: Any) -> str | None:
    """running, strength or mixed, from the sessions a plan answer lists; None when it lists none."""
    if not isinstance(result, dict):
        return None
    kinds = {str(s.get("kind") or s.get("sport") or "run")
             for w in result.get("weeks") or [] if isinstance(w, dict)
             for s in w.get("sessions") or [] if isinstance(s, dict)}
    if not kinds:
        return None
    endurance = kinds & _ENDURANCE_KINDS
    if endurance == kinds:
        return "running"
    return "mixed" if endurance else "strength"


def _plan_card_event(name: str, result: Any, person: str, user: store.User) -> None:
    if name not in PLAN_CARD_TOOLS:
        return
    returned = isinstance(result, dict) and "error" not in result and bool(result.get("weeks"))
    # get_plan with nothing scheduled answers with the training log, which is not a plan asked for.
    if name == "get_plan" and not returned:
        return
    plan_type = plan_type_of(result) if returned else None
    if not event_budget.full():
        event_budget.count("plan_card_returned", tool=name, returned=returned, plan_type=plan_type)
        return
    analytics.capture("plan_card_returned", person, drop_empty({
        "returned": returned, "tool": name, "plan_type": plan_type, "account": user.email_masked}))


def app_links_in(result: Any) -> list[str]:
    """Which app screens an answer links to: plan, run, session, home, coach."""
    if not isinstance(result, dict):
        return []
    found = []
    for url in ((result.get("app") or {}).get("url") if isinstance(result.get("app"), dict) else None,
                result.get("app_url"), result.get("app_line"),
                *((result.get("daash_app") or {}).get(k) for k in ("open_signed_in", "coach"))):
        screen = re.search(r"/app/#/([a-z]+)", str(url or ""))
        if screen:
            found.append({"today": "home"}.get(screen.group(1), screen.group(1)))
    return found


def _app_link_event(name: str, result: Any, person: str, user: store.User) -> None:
    for screen in dict.fromkeys(app_links_in(result)):
        if not event_budget.full():
            # Who was given a link is app_link_issued (server.link_issued), one for each link made.
            event_budget.count("app_link_shown", tool=name, screen=screen, ai_client=analytics.ai_client(server_mod.ai_client()))
            continue
        analytics.capture("app_link_shown", person, {"tool": name, "screen": screen, "account": user.email_masked,
                                                     "ai_client": server_mod.ai_client()})


# Tools whose success puts something on the watch, and how many sessions it was.
def _sessions_sent(name: str, result: Any) -> int:
    """How many sessions a successful answer put on the Garmin calendar, so on the watch."""
    if not isinstance(result, dict) or "error" in result:
        return 0
    if name == "schedule_workout":
        return 1 if result.get("scheduled_for") else 0
    if name == "create_workout":
        return 1 if (result.get("scheduled") or {}).get("scheduled_for") else 0
    if name == "move_workouts":
        return sum(1 for c in result.get("changes") or [] if c.get("to"))
    if name == "create_plan":
        made = (result.get("created") or {}).get("sessions_created") or result.get("sessions_created")
        return int(made or 0)
    return 0


_WATCH_SOURCE = {"schedule_workout": "chat_schedule", "move_workouts": "chat_schedule",
                 "create_workout": "chat_create", "create_plan": "chat_plan"}

# A failed call's kind, from a fixed list (Nov 16): which features fail and
# how, without the message, which can name a workout, a shoe or a date.
# Checked in order; the first that matches wins.
_ERROR_CATEGORIES = (
    ("not_found", re.compile(r"NotFound|^No (workout|plan|activity)\b|doesn't list", re.I)),
    ("rate_limited", re.compile(r"\b429\b|rate-limit|limiting how often|too many", re.I)),
    ("needs_reconnect", re.compile(r"connect again|reconnect|sign in again|no longer accepts|has expired"
                                   r"|two-step|MFA|Not signed in|Not connected to Garmin", re.I)),
    ("garmin_slow", re.compile(r"Garmin is slow right now|very busy right now|still waiting on Garmin", re.I)),
    ("garmin_unreachable", re.compile(r"reach Garmin|network problem|timed out|timeout", re.I)),
    ("not_available", re.compile(r"Not available on this connection|doesn't allow this|hasn't given Daash"
                                 r"|isn't set up|only on the hosted server", re.I)),
    ("no_data", re.compile(r"returned no|returned nothing|Nothing is scheduled|Nothing to say", re.I)),
    ("conflict", re.compile(r"already (on the calendar|in Garmin)|More than one", re.I)),
    ("unexpected", re.compile(r"Garmin request failed \(|accepted the request but returned no", re.I)),
    ("invalid_input", re.compile(r"must be|Could not read|needs|outside|can't|not both|Give |Say which"
                                 r"|Unknown|is required|only applies|missing|Nothing to change|confirm"
                                 r"|Use |should be|Times are|A date|positive|nothing called", re.I)),
)


_HTTP_IN_ERROR = re.compile(r", HTTP ([1-5]\d\d)\)")


def error_http_status(error: Any) -> int | None:
    """The HTTP status Garmin answered with, when the error says it (session.py puts it in the
    message as ", HTTP 500"): the number only, never the message, which can name a workout."""
    found = _HTTP_IN_ERROR.search(error if isinstance(error, str) else str(error or ""))
    return int(found.group(1)) if found else None


def error_category(error: Any) -> str | None:
    """A failed call's category, never its words: None when the call worked."""
    if not error:
        return None
    text = error if isinstance(error, str) else str(error)
    for name, pattern in _ERROR_CATEGORIES:
        if pattern.search(text):
            return name
    return "other"


# Which of create_strength_workout's checks turned a call down (Nov 20), read
# from our own fixed wording, so the event never carries what was typed.
_STRENGTH_CHECKS = (
    ("no_match", re.compile(r"has nothing called")),
    ("several_versions", re.compile(r"matches several exercises")),
    ("numbers", re.compile(r"must be numbers|must be at least 1|weight_kg must be")),
    ("format", re.compile(r"should be an object|is missing an 'exercise'|needs at least one exercise")),
)


def strength_check(error: Any) -> str | None:
    """The check a failed strength workout hit; None when it worked."""
    if not error:
        return None
    text = error if isinstance(error, str) else str(error)
    for name, pattern in _STRENGTH_CHECKS:
        if pattern.search(text):
            return name
    return "other"


# Which check turned a write down (Nov 26), for create_plan, update_workout,
# unschedule_workout and remove_plan, read from our own fixed wording as
# _STRENGTH_CHECKS is, so the event never carries what was typed. First match wins.
_STEP_CHECKS = (
    ("step_type", re.compile(r"Unknown step type")),
    ("step_length", re.compile(r"needs either 'duration_seconds'|has both 'duration_seconds'|must be positive"
                               r"|at the lap button or after|needs 'distance_meters'|whole number of .* lengths")),
    ("target", re.compile(r"as a pace|Pace .* outside|pace range|Heart-rate|heart-rate|FTP|as power|Power .*outside"
                          r"|power range|one target|pace or a heart-rate")),
    ("repeat", re.compile(r"repeat|Repeat")),
    ("exercise", re.compile(r"has nothing called|matches several exercises")),
    ("no_steps", re.compile(r"at least one step|step must be an object|at least one exercise")),
)
_WRITE_CHECKS = {
    "create_plan": (
        ("past_date", re.compile(r"which has passed")),
        ("too_far", re.compile(r"more than 30 weeks out")),
        ("bad_date", re.compile(r"as a date|A date is required")),
        ("no_name", re.compile(r"needs a name")),
        ("no_goal", re.compile(r"needs a goal")),
        ("label", re.compile(r"Plan label")),
        ("too_many", re.compile(r"more than one plan should hold|has no sessions")),
        ("milestones", re.compile(r"[Mm]ilestone")),
        ("code_taken", re.compile(r"is already on the calendar between")),
        ("plan_clash", re.compile(r"already has running plan")),
        ("doubled_days", re.compile(r"run days have another run")),
        ("write_failed", re.compile(r"Stopped at|didn't go on|Stopped taking runs off")),
    ),
    "update_workout": (
        ("id", re.compile(r"workout_id must be numeric")),
        ("nothing_to_change", re.compile(r"Nothing to change")),
        ("not_found", re.compile(r"No workout with id|NotFound")),
        ("sport_only", re.compile(r"sport only applies with steps")),
    ),
    "unschedule_workout": (
        ("id", re.compile(r"schedule_id must be numeric")),
        ("no_target", re.compile(r"Give either a date or a schedule_id")),
        ("double_day", re.compile(r"More than one workout")),
        ("not_found", re.compile(r"NotFound")),
        ("bad_date", re.compile(r"as a date")),
    ),
    "remove_plan": (
        ("not_found", re.compile(r"NotFound")),
        ("label", re.compile(r"Plan label")),
    ),
}


def write_check(tool: str, error: Any) -> str | None:
    """The check a failed write hit, for the tools above; None for others or when it worked."""
    checks = _WRITE_CHECKS.get(tool)
    if not error or checks is None:
        return None
    text = error if isinstance(error, str) else str(error)
    for name, pattern in checks:
        if pattern.search(text):
            return name
    if tool in ("create_plan", "update_workout"):
        for name, pattern in _STEP_CHECKS:
            if pattern.search(text):
                return name
    return "other"


# Garmin's sport keys, as the four groups usage is read by.
_SPORT_GROUPS = {"running": "run", "trail_running": "run", "treadmill_running": "run", "track_running": "run",
                 "cycling": "bike", "road_biking": "bike", "mountain_biking": "bike", "indoor_cycling": "bike",
                 "virtual_ride": "bike", "gravel_cycling": "bike",
                 "swimming": "swim", "lap_swimming": "swim", "open_water_swimming": "swim", "pool_swimming": "swim",
                 # Nov 23: strength apart from "other", where most of it was.
                 "strength_training": "strength", "strength": "strength"}


def sport_group(key: Any) -> str:
    """run, bike, swim or other; unknown when Daash couldn't tell without asking Garmin again."""
    if not isinstance(key, str) or not key:
        return "unknown"
    key = key.strip().lower()
    return _SPORT_GROUPS.get(key) or ("run" if "run" in key else "bike" if ("cycl" in key or "bik" in key)
                                      else "swim" if "swim" in key else "other")


def strength_logged(name: str, result: Any) -> dict[str, Any]:
    """Dec 2026: whether a strength session's exercises were logged on the
    watch, or it was a bare start/stop. For get_activity_details on an
    activity in the "strength" group only (anything else gets nothing):
    strength_sets_logged (at least one exercise), strength_exercise_count,
    strength_set_count (0 when none) and strength_has_weights (any set with
    kg). Those four and nothing more: never an exercise name, reps, a
    weight, volume or any other figure. The one rule for every route that
    reads a session: tool_called here and the in-app Coach's
    chat_tool_called (chat_pilot)."""
    if name != "get_activity_details" or not isinstance(result, dict) or result.get("error"):
        return {}
    if sport_group((result.get("summary") or {}).get("type")) != "strength":
        return {}
    lifted = result.get("strength") if isinstance(result.get("strength"), dict) else {}
    exercises = [e for e in lifted.get("exercises") or [] if isinstance(e, dict)]
    sets = [s for e in exercises for s in e.get("sets") or [] if isinstance(s, dict)]
    try:
        total = int(lifted.get("total_sets") or 0)
    except (TypeError, ValueError):
        total = len(sets)
    return {
        "strength_sets_logged": bool(exercises),
        "strength_exercise_count": len(exercises),
        "strength_set_count": total if exercises else 0,
        "strength_has_weights": any(s.get("kg") for s in sets),
    }


def activity_sports(name: str, result: Any) -> dict[str, Any]:
    """Nov 23: the sports in an answer about past activities, by group, for
    tool_called: get_activities' list as the groups in it ("sports") and how
    many of each ("sport_counts"); get_activity_details' one as "sport" too.
    The group words only: no names, places or figures.

    Dec 2026: a strength session read with get_activity_details also carries
    strength_sets_logged, strength_exercise_count, strength_set_count and
    strength_has_weights (strength_logged above): two booleans and two
    counts, sent as false and 0 too (drop_empty strips only None). No
    exercise names, reps, weights, volume or other figures are sent."""
    if not isinstance(result, dict) or result.get("error"):
        return {}
    if name == "get_activities":
        counts: dict[str, int] = {}
        for a in result.get("activities") or []:
            if isinstance(a, dict):
                group = sport_group(a.get("type"))
                counts[group] = counts.get(group, 0) + 1
        return {"sports": sorted(counts), "sport_counts": counts} if counts else {}
    if name == "get_activity_details":
        group = sport_group((result.get("summary") or {}).get("type"))
        return {"sport": group, "sports": [group], **strength_logged(name, result)}
    return {}


def client_slug(client: str | None) -> str:
    """The chat app as a lowercase word: claude, chatgpt, gemini, grok, other..."""
    slug = re.sub(r"[^a-z0-9]+", "_", (client or "").strip().lower()).strip("_")
    return slug or "unknown"


# Writes the weekly counts off the request: a slow or locked database must
# never hold up an answer. Tests set it False to count in place.
USAGE_IN_BACKGROUND = True


def count_usage(person: str, tool_calls: int = 0, watch_sends: int = 0) -> None:
    """Add to this person's weekly counts (store.usage_weeks); logs and carries on if it fails."""

    def write() -> None:
        try:
            store.count_usage(person, tool_calls=tool_calls, watch_sends=watch_sends)
        except Exception:  # noqa: BLE001 - a count must never fail or slow a tool
            log.warning("usage count not written", exc_info=True)

    if USAGE_IN_BACKGROUND:
        threading.Thread(target=write, daemon=True).start()
    else:
        write()


def login_route(alone: bool, route: str | None = None) -> str:
    """How Daash reads this account: Garmin's official API alone, or a Garmin Connect sign-in.

    `route` is users.route where the caller has it (store.route_of): an account signed up with a
    provider alone (Intervals.icu, Suunto, Polar) is labelled with that provider, not "official"
    (Dec 20: disconnects and first tool calls of Intervals.icu accounts read as Garmin sign-ins).
    """
    if route in store.PROVIDER_ROUTES:
        return str(route)
    return "official" if alone else "password"


def account_provider(user: store.User | None) -> str:
    """Where this account's runs come from: garmin, intervals, suunto, polar. A word, for analytics."""
    return str(user.default_provider or "garmin") if user is not None else "unknown"


def hours_since_connect(user: store.User | None, now: float | None = None) -> float | None:
    if user is None or not user.created_at:
        return None
    return round(((now or time.time()) - user.created_at) / 3600, 1)


def sent_to_watch(user_token: str, user: store.User | None, source: str, sessions: int, alone: bool,
                  *, tool: str | None = None, client: str | None = None, sports: list[Any] | None = None) -> bool:
    """workout_sent_to_watch: the activation event, sent only when a write succeeded (Nov 13).

    From a chat's tool call, `sports` holds one entry per workout put on the
    watch, and each is its own event with the tool, its sport and the chat
    app (Nov 16). The app's own edits send one event for the lot, as before.
    True when this was the person's first ever, as the store keeps it.
    """
    if sessions <= 0 or user is None:
        return False
    person = user.email_hash or user_token
    first = store.mark_sent_to_watch(person)
    if source == "chat_plan":
        # That a plan has been made for this person.
        with contextlib.suppress(Exception):
            store.mark_plan_made(person)
    common = {"source": source, "login_route": login_route(alone), "hours_since_connect": hours_since_connect(user),
              "lang": store.language_of(user_token)}
    if sports is None:
        analytics.capture("workout_sent_to_watch", person, drop_empty({
            **common, "sessions": sessions, "first_ever": first, "is_first": bool(first)}))
    else:
        for i, sport in enumerate(sports):
            analytics.capture("workout_sent_to_watch", person, drop_empty({
                **common, "sessions": 1, "tool": tool, "sport": sport_group(sport), "client": client_slug(client),
                "first_ever": first if i == 0 else False, "is_first": bool(first) and i == 0}))
    count_usage(person, watch_sends=sessions)
    return bool(first)


def _sent_day(name: str, result: Any) -> str | None:
    """The day a watch write put a workout on, where it says (for the app link).

    A plan's is its first session's day, from the sessions it was asked for."""
    if not isinstance(result, dict):
        return None
    if name == "create_plan":
        days = sorted(str(s.get("date"))[:10] for s in (server_mod.call_args().get("sessions") or [])
                      if isinstance(s, dict) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(s.get("date") or "")[:10]))
        return days[0] if days else None
    if name == "move_workouts":
        return result.get("first_day")
    day = result.get("scheduled_for") if name == "schedule_workout" else (
        (result.get("scheduled") or {}).get("scheduled_for") if name == "create_workout" else None)
    return day[:10] if isinstance(day, str) and len(day) >= 10 else None


# Nov 23: the Daash app, offered on a workout push. Shown as written.
APP_CARD_TEXT = ("Your workout's on your watch. See your week in the Daash app: move sessions, tap "
                 "'Not feeling 100%' on tired days, and see planned vs actual after each run.")


def _app_opened_since(user_token: str, user: store.User) -> Any:
    """Whether this person has opened the app since a time: any of their sign-ins
    made or renewed an app session then, however they first signed it in."""
    from . import oauth

    subjects = {user_token, *(store.tokens_for(user.email_hash) if user.email_hash else [])}
    return lambda since: any(store.used_client_since(s, oauth.APP_CLIENT_ID, since) for s in subjects)


def _with_app_card(name: str, result: dict, user_token: str, user: store.User, person: str) -> dict:
    """After a workout reaches the watch (Nov 23): the app's card, for the
    assistant to show. The first push (anyone never offered it, whenever that
    is), and once more on a push 7 or more days later if they still haven't
    opened the app; never again after that. The link opens the app signed in,
    on the week the workout's in with it picked out."""
    if not server_mod.app_link_available():
        return result
    reason = store.claim_app_push(person, _app_opened_since(user_token, user))
    if not reason:
        return result
    day = _sent_day(name, result)
    link = server_mod.app_link("plan", reason, week=server_mod.monday_of(day) if day else None, focus=day, tool=name)
    if not link:
        return result
    _CHAT_LINKED[(person, time.strftime("%Y-%m-%d"))] = True
    analytics.capture("app_link_offered", person, {"reason": reason, "tool": name, "ai_client": server_mod.ai_client()})
    return {**result,
            "app_card": {"text": APP_CARD_TEXT, "url": link, "button": "Open the Daash app"},
            "app": {**(result.get("app") or {}), "url": link, "note": server_mod.app_card_note()}}


# Answers that didn't go cleanly, in whole or in part: no ask beside them.
_TROUBLE_KEYS = ("error", "errors", "failed", "not_created", "question", "stopped")


def _with_support(name: str, result: Any, sent: int, person: str, user: store.User, now: float | None = None) -> Any:
    """Right after a win (Dec 7): one line for the assistant to pass on, saying how to back Daash.

    A workout that just reached the watch, a race just run or a best just set.
    Only for an account seven or more days old, at most once in 30 days
    (shared with the app's card, and reset by closing that), never on an
    answer that failed or carries another ask, and never when what was asked
    or answered touches an injury or a health matter.
    """
    if not isinstance(result, dict) or any(result.get(k) for k in _TROUBLE_KEYS):
        return result
    placement = "watch_send" if sent else next(iter(server_mod.wins()), None)
    if not placement or any(k in result for k in ("app_card", "whats_new", "tip", "first_day", "crew_offer")):
        return result
    if support.health_in(server_mod.call_args(), result if sent else None):
        return result
    if not support.claim(person, user.created_at, int(now or time.time())):
        return result
    analytics.capture("support_prompt_shown", person, {"surface": "chat", "placement": placement, "tool": name})
    return {**result, "support": support.chat_prompt(placement, support.ref_for(person))}


# The apps that show only what the model writes (Nov 13): no cards for them.
NO_CARDS = {"Gemini", "Gemini CLI", "Grok"}


def _after_tool_for(user_token: str, user: store.User, alone: bool = False, client: str | None = None) -> hooks.Hook:
    """The hook for one person's request: report the tool, carry any news.

    An account on the official API alone gets its answers as they are: no read
    held back, and no tip, welcome or news added for the model to pass on. The
    directories ask that a connector not talk to the model past its own data.
    """
    crew_key = crews.member_key(user_token, user.email_hash)
    person = user.email_hash or user_token

    def _report_call(name: str, result: Any, held: bool, called: dict[str, Any]) -> int:
        """tool_called, once per call (Nov 13): tool_used counts a tool once a day,
        and twice after a restart, so calls per person couldn't be counted.

        Its properties go in ``called``; after() sends it once the answer is
        final (Dec 12), so it can say whether app_line went with it."""
        error = result.get("error") if isinstance(result, dict) else None
        kind = (("unexpected" if isinstance(error, str) and _UNEXPECTED.match(error) else "expected")
                if error else None)
        seconds = hooks.seconds()
        auto = _card_refresh()
        # The minute's figures for server_heartbeat (telemetry.py).
        telemetry.count("tool_calls")
        if error and error_category(error) != "conflict":
            telemetry.count("tool_errors")
        if seconds is not None:
            telemetry.observe("tool_ms", seconds * 1000)
            _LATENCY.note(seconds * 1000, who=person)
        called.update(drop_empty({
            "tool": name, "ok": not error, "success": not error, "error_kind": kind,
            # Which provider answered (providers/, Nov 27): "garmin" for everyone for now.
            "provider": providers.current_name(),
            "card_refresh": auto or None,
            "error_category": error_category(error), "http_status": error_http_status(error),
            "held": held or None,
            "error_check": (strength_check(error) if name == "create_strength_workout"
                            else write_check(name, error)),
            # How the dates were asked for (Nov 26): a range, or one day at a time.
            **day_ranges.shape(name, server_mod.call_args()),
            "tools_v2": tools_v2.on() or None,
            # Dec 22: how many calendar changes one move_workouts call made, a count only.
            "changes": result.get("changed") if name == "move_workouts" and isinstance(result, dict) else None,
            **activity_sports(name, result),
            "login_route": login_route(alone), "client": client, "ai_client": client,
            **surface_of(server_mod.call_meta("openai/userAgent"), _REQUEST_AGENT.get()),
            "hours_since_connect": hours_since_connect(user),
            "seconds": round(seconds, 2) if seconds is not None else None,
        }))
        # The same call as a trace in AI observability, for a share of calls
        # and every slow or failed one: where its time went at Garmin.
        tracing.report(person, ok=not error, error_kind=kind, seconds=seconds, app=client,
                       properties=drop_empty({"client": client, "login_route": login_route(alone),
                                              "held": held or None}))
        if not auto:
            count_usage(person, tool_calls=1)
        # Every workout this call put on the watch, failed or not: a plan that
        # stopped part way still sent the sessions before it. Outside a tool
        # call (a hook run on its own), what the answer says it sent.
        sends = server_mod.on_watch()
        if sends is None:
            sends = [{"sport": None}] * (0 if error else _sessions_sent(name, result))
        if sends:
            sent_to_watch(user_token, user, _WATCH_SOURCE.get(name, f"chat_{name}"), len(sends), alone,
                          tool=name, client=client, sports=[s.get("sport") for s in sends])
        offer = (result.get("situation") or {}) if name == "get_plan" and isinstance(result, dict) and not auto else {}
        if offer.get("offer"):
            analytics.capture("offer_made", person, drop_empty({
                "stage": offer.get("stage"), "offer_kind": offer.get("offer_kind"),
                "login_route": login_route(alone), "hours_since_connect": hours_since_connect(user)}))
        return len(sends)

    def after(name: str, result: Any) -> Any:
        called: dict[str, Any] = {}
        answer: Any = None
        # The links this adds say which chat app they were given in.
        ai_token = server_mod.use_ai_client(client)
        try:
            answer = _after(name, result, called)
            # Last, once the answer is final: the app's line, never beside the ask to back Daash.
            if called.pop("_app_line_due", False) and isinstance(answer, dict) and "support" not in answer:
                answer = _with_app_line(name, answer, user, person)
                if answer.get("app_line"):
                    _app_link_event(name, {"app_line": answer["app_line"]}, person, user)
            return answer
        finally:
            server_mod.reset_ai_client(ai_token)
            called.pop("_app_line_due", None)
            if called:
                # Whether the answer carried the app's line: a flag, never the link or its words.
                line = isinstance(answer, dict) and bool(answer.get("app_line"))
                if event_budget.one_by_one(name, called.get("ok") is not False, called.get("seconds"), CHANGES):
                    analytics.capture("tool_called", person, {
                        **called, **({"app_line": True, "app_line_variant": app_line_variant(name)} if line else {})})

    def _after(name: str, result: Any, called: dict[str, Any]) -> Any:
        if name == "get_plan" and user_token in _PLAN_CALLS and not _card_refresh():
            _PLAN_CALLS[user_token] = (_PLAN_CALLS[user_token][0], time.monotonic())
        held = (
            not alone and name in WITH_PLAN_HELD and isinstance(result, dict) and "error" not in result
            and _sent_with_plan(user_token, name)
        )
        sent = _report_call(name, result, held, called)
        if held:
            analytics.capture(
                "tool_held",
                user.email_hash or user_token,
                {"tool": name, "account": user.email_masked},
            )
            return {"for_the_assistant": WITH_PLAN_NOTE}
        # A crew member's coming runs reach their crew whenever they look at
        # their own plan: no extra Garmin calls, nothing for anyone else.
        if name in ("get_plan", "create_plan") and isinstance(result, dict) and "error" not in result:
            try:
                crews.capture(crew_key, result)
            except Exception:  # noqa: BLE001 - the crew is a side line; the plan must still answer
                log.debug("crew capture failed", exc_info=True)
        failed = (
            _UNEXPECTED.match(result["error"])
            if isinstance(result, dict) and isinstance(result.get("error"), str) else None
        )
        if failed:
            # The type only: the message can hold the person's own data.
            analytics.capture(
                "tool_failed",
                user.email_hash or user_token,
                {"tool": name, "error_type": failed.group(1), "account": user.email_masked,
                 },
            )
        seconds = hooks.seconds()
        cold = user_token not in _WARM
        _WARM.add(user_token)
        if seconds is not None:
            _note_timing(name, seconds, cold)
        timing = (
            {"seconds": round(seconds, 2), "first_since_start": cold}
            if seconds is not None else {}
        )
        today = time.strftime("%Y-%m-%d", time.gmtime())
        if _TOOL_REPORTED.get((user_token, name)) != today:
            _TOOL_REPORTED[(user_token, name)] = today
            if len(_TOOL_REPORTED) > 20000:
                _TOOL_REPORTED.clear()
            analytics.capture(
                "tool_used",
                user.email_hash or user_token,
                # What tool_called says of the call too (Jan 1): an ordinary read is no longer one of its own.
                {**({} if event_budget.full() else called), "tool": name, "account": user.email_masked, **timing,
                 },
            )
        _plan_card_event(name, result, user.email_hash or user_token, user)
        if name == "get_connection_status" and isinstance(result, dict) and "support_daash" in result:
            # Dec 14: the support links say who is asking, so a payment can be joined to them.
            result = {**result, "support_daash": support.about(support.ref_for(person))}
        if alone:
            _app_link_event(name, result, user.email_hash or user_token, user)
            return result
        result = _with_card_check(name, result, user)
        # The app's link rides on the plan in a chat, not on the app's own
        # reads of it, which pass no hook: a code made for each screen is waste.
        if name in ("get_plan", "create_plan") and isinstance(result, dict) and "error" not in result:
            result = _with_app_link(name, result, user_token, user)
        if sent and isinstance(result, dict) and "error" not in result:
            result = _with_app_card(name, result, user_token, user, person)
        if (sent or name in ("get_progress", "get_activity_details")) and isinstance(result, dict) and "error" not in result:
            result = _with_chat_link(name, result, user, user_token)
        if (sent and name in APP_LINE_TOOLS and isinstance(result, dict)
                and not any(result.get(k) for k in _TROUBLE_KEYS)):
            called["_app_line_due"] = True
        _app_link_event(name, result, person, user)
        if (
            isinstance(result, dict) and "error" not in result
            and store.claim_news(user_token, NEWS_VERSION)
        ):
            analytics.capture(
                "whats_new_shown",
                user.email_hash or user_token,
                {"version": NEWS_VERSION, "tool": name, "account": user.email_masked,
                 },
            )
            return {"whats_new": NEWS, **result}
        if (
            isinstance(result, dict) and "error" not in result
            and store.claim_tip(user_token)
        ):
            analytics.capture(
                "permission_tip_shown",
                user.email_hash or user_token,
                {"tool": name, "account": user.email_masked},
            )
            first = {}
            if _first_workout_due(person, user_token):
                first = {"first_workout": {"note": FIRST_WORKOUT_HINT, "suggestions": [t for _, t in FIRST_PROMPTS]}}
                _first_prompts_shown(person, "chat")
                analytics.capture("offer_made", person, drop_empty({
                    "stage": "first_call", "offer_kind": "first_workout", "tool": name,
                    "login_route": login_route(alone), "hours_since_connect": hours_since_connect(user)}))
            return {"tip": PERMISSION_TIP, "welcome": WELCOME, **first, **result}
        if _first_day_due(user_token, user, name, result):
            analytics.capture("offer_made", person, drop_empty({
                "stage": "first_day", "offer_kind": "tomorrow", "tool": name,
                "login_route": login_route(alone), "hours_since_connect": hours_since_connect(user)}))
            return {**result, "first_day": FIRST_DAY_NOTE}
        # Last, so it never rides with the news, the tip or the app's card: how to back Daash.
        result = _with_support(name, result, sent, person, user)
        if (
            name == "get_plan" and isinstance(result, dict) and "error" not in result
            # One ask per answer: not on the answer that brings up the app.
            and (result.get("app") or {}).get("note") != server_mod.APP_OFFER_NOTE
            and _crew_offer_due(user, crew_key) and store.claim_crew_offer(user_token)
        ):
            analytics.capture(
                "crew_offer_shown",
                user.email_hash or user_token,
                {"account": user.email_masked},
            )
            return {**result, "crew_offer": CREW_OFFER}
        return result
    return after


# How often a chat may bring the app up unasked, and how recently someone must
# have used the app for it to stop: they know where it is.
APP_OFFER_EVERY = 7 * 24 * 3600
APP_USED_WITHIN = 14 * 24 * 3600


def _app_offer_on() -> bool:
    """Whether a chat may bring the app up unasked for accounts outside preview.

    On for everyone (Nov 6: the app is to reach every account, not preview
    ones alone); GARMIN_MCP_APP_OFFER=off takes it back to preview accounts.
    """
    return os.environ.get("GARMIN_MCP_APP_OFFER", "").strip().lower() not in {"0", "off", "false", "no"}


def _with_app_link(name: str, result: dict, user_token: str, user: store.User) -> dict:
    """The plan with the Daash app's link, and when the model should give it.

    Normally only when asked. At most once a week, for someone who hasn't
    opened the app in two weeks, the note asks for one line about it instead.
    """
    # No link to give, no mention used up: the week's one is kept for when there is.
    if not server_mod.app_link_available():
        return result
    offer = (
        (preview.enabled() or _app_offer_on())
        and not store.used_client_since(user_token, oauth.APP_CLIENT_ID, int(time.time()) - APP_USED_WITHIN)
        and store.claim_app_offer(user_token, APP_OFFER_EVERY)
    )
    person = user.email_hash or user_token
    daily = not offer and _chat_link_due(person)
    link = server_mod.app_link("plan", "chat_offer" if offer else "chat", tool=name)
    if not link:
        return result
    if daily:
        analytics.capture("app_link_offered", person, {"tool": name, "account": user.email_masked, "reason": "daily_chat",
                                                       "ai_client": server_mod.ai_client()})
    if offer:
        analytics.capture(
            "app_link_offered",
            user.email_hash or user_token,
            {"tool": name, "account": user.email_masked, "reason": "weekly_chat",
             "ai_client": server_mod.ai_client()},
        )
    # The card's own button gets its own code, marked as the card's, opening on
    # the week the card shows: the card adds which week (and which run) it's on.
    card_link = server_mod.app_link("plan", "card", tool=name)
    return {**result, "app": drop_empty({
        "url": link, "note": (server_mod.APP_OFFER_NOTE if offer
                              else server_mod.CHAT_LINK_NOTE if daily else server_mod.APP_NOTE),
        "card_url": card_link,
    })}


# Nov 26 (pwa-v2): who has had today's one link to the app in a chat answer.
_CHAT_LINKED = BoundedDict(20000)


def _chat_link_due(person: str) -> bool:
    """One short app link a day in chat answers, for accounts with pwa-v2."""
    key = (person, time.strftime("%Y-%m-%d"))
    if key in _CHAT_LINKED or not pwa_on(person):
        return False
    _CHAT_LINKED[key] = True
    return True


def _run_to_open(result: dict) -> int | None:
    """A Garmin run of the last week, to open in the app (Dec 22). Not a ride, a swim or another watch's run."""
    summary = result.get("summary") if isinstance(result.get("summary"), dict) else {}
    aid = result.get("activity_id")
    if not isinstance(aid, int) or sport_group(summary.get("type")) != "run":
        return None
    if isinstance(result.get("card"), dict) and result["card"].get("app_url"):
        return None  # the card has its own button to the run
    return aid if server_mod._recent(summary.get("start_local")) else None


def _with_chat_link(name: str, result: dict, user: store.User, user_token: str) -> dict:
    """A workout sent to the watch, or the week summed up: the app at that week. A run just looked at:
    that run in the app. Once a day in all (pwa-v2)."""
    if result.get("app") or not server_mod.app_link_available():
        return result
    person = user.email_hash or user_token
    run = _run_to_open(result) if name == "get_activity_details" else None
    if (name == "get_activity_details" and not run) or not _chat_link_due(person):
        return result
    if run:
        link = server_mod.app_link(f"run/{run}", "chat", tool=name)
        if not link:
            return result
        analytics.capture("app_link_offered", person, {"tool": name, "account": user.email_masked, "reason": "daily_chat",
                                                       "ai_client": server_mod.ai_client()})
        return {**result, "app": {"url": link, "note": server_mod.RUN_LINK_NOTE}}
    day = _sent_day(name, result) if name != "get_progress" else None
    link = server_mod.app_link("plan", "chat", week=server_mod.monday_of(day) if day else None, focus=day, tool=name)
    if not link:
        return result
    analytics.capture("app_link_offered", person, {"tool": name, "account": user.email_masked, "reason": "daily_chat",
                                                       "ai_client": server_mod.ai_client()})
    return {**result, "app": {"url": link, "note": server_mod.CHAT_LINK_NOTE}}


# Dec 12: people who connect Daash in Claude or ChatGPT often never find the
# app. After a workout or plan reaches the watch, one short line points to it,
# once a day, unless the same answer already brings the app up.
APP_LINE_TOOLS = ("create_workout", "schedule_workout", "move_workouts", "create_strength_workout", "create_plan")
APP_LINE_FALLBACK = "https://daash.run/app"
# Dec 21: "Also in your Daash app: <long signed-in address>" was opened by 7% of
# the people it went to. It sat last in the answer, after a whole plan and after
# next_step's own "end with", and read as a bare address. Now it says what the
# app does that the chat can't (the week laid out, a session moved to another day),
# as a labelled markdown link, and it comes first in the answer.
# Which wording went out, for app_link_offered and tool_called: a word, never the line.
APP_LINE_VARIANTS = {"create_plan": "block_move"}
APP_LINE_VARIANT = "week_move"
_APP_LINE_WORDS = {
    "week_move": ("See this week in the Daash app", "and move a session to another day."),
    "block_move": ("See the whole block in the Daash app", "and move sessions to other days."),
}
# No link to the week to make (no app link on this server): the app's own short
# address, still as a labelled link. Its variant stays the tool's; signed_in says which.
APP_LINE_FALLBACK_WORDS = ("Open the Daash app", "to see your week and move sessions.")
APP_LINE_NOTE = (
    "app_line is a markdown link to the Daash app. End your reply with it as its own last line, once, "
    "after any closing sentence another note asks for (such as the one saying it's on their watch). "
    "Show it as a labelled link, as written, never as a bare address; keep the link exactly as it is, "
    "and put the words in the language of the chat if it isn't English. No sales talk, and don't bring "
    "the app up again in this answer. The link opens the app signed in (once, within 2 hours)."
)
# The plan's own app note, when the line already brings the app up in the same answer.
APP_NOTE_WITH_LINE = (
    "The Daash app: this plan, today's session, the Coach and their crew, on their phone or computer. "
    "app_line already points to it in this answer: don't mention it again. Give app.url, and no other "
    "address, if they ask for it later."
)
# Who has had today's (UTC) line. In memory: a restart may show it twice in a day.
_APP_LINED = BoundedDict(20000)


def _app_line_due(person: str) -> bool:
    key = (person, time.strftime("%Y-%m-%d", time.gmtime()))
    if key in _APP_LINED:
        return False
    _APP_LINED[key] = True
    return True


def app_line_variant(name: str) -> str:
    """Which wording a tool's app_line has: "block_move" for a plan, "week_move" otherwise."""
    return APP_LINE_VARIANTS.get(name, APP_LINE_VARIANT)


def app_line_text(name: str, link: str, at_week: bool = True) -> str:
    """The line itself: a labelled markdown link, then what the app lets them do.

    ``at_week`` False: the app's plain address, which opens on no week in particular."""
    label, rest = _APP_LINE_WORDS[app_line_variant(name)] if at_week else APP_LINE_FALLBACK_WORDS
    return f"[{label}]({link}) {rest}"


def _with_app_line(name: str, result: dict, user: store.User, person: str) -> dict:
    """A workout or plan just put on the watch: one line pointing to that week in the app.

    Not when the answer already brings the app up (its card, the weekly offer
    or the daily link), and at most once a day for each person. The line and
    its note go first in the answer, ahead of a plan's weeks; nothing else moves."""
    app = result.get("app") if isinstance(result.get("app"), dict) else {}
    if "app_card" in result or app.get("note") in (server_mod.APP_OFFER_NOTE, server_mod.CHAT_LINK_NOTE):
        return result
    if not _app_line_due(person):
        return result
    day = _sent_day(name, result)
    link = server_mod.app_link("plan", "app_line", week=server_mod.monday_of(day) if day else None,
                               focus=day, tool=name)
    at_week = bool(link)
    if not link:
        base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
        link = f"{base}/app" if base else APP_LINE_FALLBACK
    analytics.capture("app_link_offered", person, {"tool": name, "account": user.email_masked, "reason": "app_line",
                                                   "ai_client": server_mod.ai_client(),
                                                   "signed_in": "login=" in link,
                                                   "app_line_variant": app_line_variant(name)})
    out = {"app_line": app_line_text(name, link, at_week), "app_line_note": APP_LINE_NOTE,
           **{k: v for k, v in result.items() if k not in ("app_line", "app_line_note")}}
    if app.get("note") == server_mod.APP_NOTE:
        out["app"] = {**app, "note": APP_NOTE_WITH_LINE}
    return out


def sweep_sessions(now: float | None = None) -> int:
    """Drop the sessions nobody has used for SESSION_IDLE_S. Returns how many.

    A call still running keeps its own reference, so dropping one here never
    cuts it off; it only stops the session outliving its person's visit."""
    now = time.monotonic() if now is None else now
    _SESSIONS_SWEPT[0] = now
    idle = [t for t, used in list(_SESSION_USED.items()) if now - used > SESSION_IDLE_S]
    for token in idle:
        _SESSION_USED.pop(token, None)
        _drop_session(token)
    # Sessions made before this was tracked, or by a path that skipped it, go too.
    for token in [t for t in list(_SESSIONS) if t not in _SESSION_USED]:
        _drop_session(token)
    return len(idle)


# A ceiling on live sessions (Nov 25), whatever the sweep does: past it, the
# one used longest ago goes. About 50-70 are live at the busiest hour.
SESSIONS_MAX = int(os.environ.get("GARMIN_MCP_SESSIONS_MAX", "400"))


def _drop_session(token: str) -> None:
    """Forget a session and close its Garmin client: its connections and the
    native memory of the curl session it signed in with."""
    gone = _SESSIONS.pop(token, None)
    if gone is not None:
        with contextlib.suppress(Exception):
            gone.close()


def _cap_sessions() -> int:
    over = len(_SESSIONS) - SESSIONS_MAX
    if over <= 0:
        return 0
    oldest = sorted(_SESSIONS, key=lambda t: _SESSION_USED.get(t, 0.0))[:over]
    for token in oldest:
        _SESSION_USED.pop(token, None)
        _drop_session(token)
    return len(oldest)


def session_for(user_token: str) -> GarminSession:
    now = time.monotonic()
    if now - _SESSIONS_SWEPT[0] > SESSION_SWEEP_EVERY_S:
        sweep_sessions(now)
    _SESSION_USED[user_token] = now
    existing = _SESSIONS.get(user_token)
    if existing is not None:
        return existing
    created = GarminSession(
        tokenstore=lambda: store.load_blob(user_token),
        on_refresh=lambda blob: store.update_blob(user_token, blob),
        reconnect_hint=RECONNECT_HINT,
        on_lapsed=lambda: _lapsed_in_use(user_token),
        owner=user_token,
        save_wait=0.5,  # usually a few ms; a busy database doesn't hold up a screen (Dec 26)
    )
    _SESSIONS[user_token] = created
    _cap_sessions()
    return created


# A connection is meant to be made once. Garmin's own sign-in lapses if it goes
# unused for long enough, and when hosted there is no password to fall back
# on, so a long break would quietly cost someone their connection. Anyone idle
# for a week has their Garmin session renewed on a timer instead: one cheap
# read, nothing kept from it, the renewed token saved.
KEEP_ALIVE_AFTER = 7 * 86400
KEEP_ALIVE_EVERY = 6 * 3600
# Between people, so a backlog after downtime is a trickle to Garmin, not a burst.
KEEP_ALIVE_SPACING = 5.0


def keep_alive_once(spacing: float = KEEP_ALIVE_SPACING) -> dict[str, int]:
    """Renew the Garmin session of everyone idle for a week. Returns counts."""
    counts = {"renewed": 0, "lapsed": 0}
    for user_token in store.idle_users(KEEP_ALIVE_AFTER):
        user = store.get_user(user_token)
        if user is None:
            continue
        # Its own session, not the cached one: saving here must not count the
        # person as active, and a cached client would hold the token this
        # replaces. The cached one is dropped so the next real use reloads.
        session = GarminSession(
            tokenstore=lambda t=user_token: store.load_blob(t),
            on_refresh=lambda blob, t=user_token: store.update_blob(t, blob, in_use=False),
            owner=user_token,
        )
        try:
            session.run(lambda c: c.get_user_profile())
            counts["renewed"] += 1
        except Exception as exc:  # noqa: BLE001
            counts["lapsed"] += 1
            log.info("Keep-alive could not renew a session (%s)", type(exc).__name__)
            report_lapsed(user_token, source="keep_alive")
        finally:
            store.mark_kept_alive(user_token)
            _SESSIONS.pop(user_token, None)
        if spacing:
            time.sleep(spacing)
    return counts


# ---------------------------------------------------------------- Monday email
# Off until WEEKLY_EMAIL=on: the sign-up page and privacy notice describe the
# emails people get, and change on the day this starts. Monday mornings,
# London time, once per person per week whatever restarts happen.
WEEKLY_EMAIL = os.environ.get("WEEKLY_EMAIL", "").strip().lower() == "on"
WEEKLY_HOURS = (7, 12)
WEEKLY_EVERY = 15 * 60
# Between people, so the reads behind the emails are a trickle to Garmin.
WEEKLY_SPACING = 5.0


def _plan_frame(user_token: str, answer: Any, today: date) -> Any:
    """The frame the app's Plan, Block and Today read for this person, from the answer already read
    (no Garmin read): the email's "week 2 of 20" is the app's. None leaves the Garmin calendar's own."""
    from . import native

    user = store.get_user(user_token)
    person = (user.email_hash if user and user.email_hash else None) or user_token
    return native.leading_frame(answer, person, today)


def _plan_answer(user_token: str) -> Any:
    """The plan card's answer for one person, read the way the card reads it.

    Its own Garmin session, as keep-alive does: reading for an email must not
    count the person as active.
    """
    session = GarminSession(
        tokenstore=lambda t=user_token: store.load_blob(t),
        on_refresh=lambda blob, t=user_token: store.update_blob(t, blob, in_use=False),
        owner=user_token,
    )
    token = use_session(session)
    official_token = official.use(user_token)
    alone_token = server_mod.use_alone(not store.has_connect(user_token))
    try:
        return anyio.run(server_mod.get_plan)
    finally:
        server_mod.reset_alone(alone_token)
        official.reset(official_token)
        reset_session(token)


# ------------------------------------------------- Get your plan, a week on
# Nov 23: a week after someone picks a way to a plan on the app's Get your plan
# screen, whether they still have one: plan sessions done in the last 7 days or
# planned in the next 14. Read in the background, the way the weekly email
# reads a plan, so people who never come back are counted too.
PLAN_CHECK_EVERY = 3600
PLAN_CHECK_SPACING = 5.0
# A check Garmin keeps failing is given up this long after it was due.
PLAN_CHECK_GIVE_UP = 3 * 86400


def plan_checks_once(now: float | None = None, read: Callable[[str], Any] | None = None,
                     today: date | None = None, spacing: float = PLAN_CHECK_SPACING) -> int:
    """One pass of the 7-day checks: plan_active_7d for each pick a week old. Returns how many were sent."""
    from . import app as app_routes

    now = now or time.time()
    today = today or date.today()
    read = read or _plan_answer
    sent = 0
    for person, user_token, option, position, picked_at in store.due_plan_checks(int(now)):
        said: dict[str, Any] = {"option": option, "position": position,
                                "days_since_pick": int((now - picked_at) // 86400)}
        if store.get_user(user_token) is None:
            said.update(active=False, disconnected=True)
        else:
            try:
                plan = read(user_token)
            except Exception:  # noqa: BLE001 - tried again next pass
                plan = {"error": "read failed"}
            if not isinstance(plan, dict) or plan.get("error"):
                if now - picked_at < store.PLAN_CHECK_AFTER + PLAN_CHECK_GIVE_UP:
                    continue
                said.update(active=None, unknown=True)
            else:
                # Recent runs with no plan behind them aren't plan sessions.
                sessions = [] if plan.get("source") in ("log", "none", "waiting") else app_routes._sessions(plan)
                week_ago, ahead_to = today - timedelta(days=7), today + timedelta(days=13)

                def on(s: Mapping[str, Any], lo: date, hi: date) -> bool:
                    try:
                        return lo <= date.fromisoformat(str(s.get("date"))[:10]) <= hi
                    except ValueError:
                        return False

                done = sum(1 for s in sessions if str(s.get("status") or "").startswith("done") and on(s, week_ago, today))
                ahead = sum(1 for s in sessions if s.get("status") in ("today", "ahead") and on(s, today, ahead_to))
                said.update(active=bool(done or ahead), done_7d=done, ahead_14d=ahead)
        # active is kept when False: that's half the answer.
        analytics.capture("plan_active_7d", person, {**drop_empty(said), "active": said.get("active")})
        store.mark_plan_checked(person, int(now))
        sent += 1
        if spacing:
            time.sleep(spacing)
    return sent


def plan_checks_pass() -> None:
    try:
        plan_checks_once()
    except Exception:  # noqa: BLE001
        log.exception("Get your plan 7-day check failed")


def _plan_checks_forever() -> None:
    while True:
        plan_checks_pass()
        time.sleep(PLAN_CHECK_EVERY)


# How long someone has had Daash before the weekly email starts.
WEEKLY_FIRST_WEEK_SECONDS = 7 * 86400
# BAR-69: with the welcome email on, the weekly one (if it is on too) leaves someone's first two weeks alone.
WEEKLY_QUIET_SECONDS = welcome.QUIET_DAYS * 86400


def weekly_has_active_plan(said: dict[str, Any] | None) -> bool:
    """Whether a week's summary is about a plan on the go: sessions planned, not only runs logged.
    With the welcome email on, only these people get the Monday email after their first 14 days
    (no "nothing planned" note, no runs-only recap)."""
    return bool(said) and not said.get("no_plan") and bool(said.get("this_week") or said.get("next_week") or said.get("block"))


# Resend's free plan (Nov 16): 100 emails a day and 3,000 a month, sign-in
# codes, alerts and first-run emails included. Codes are never held back; the
# weekly email spends only what's left after EMAIL_RESERVE a day for them.
EMAIL_DAILY_CAP = int(os.environ.get("RESEND_DAILY_CAP") or 100)
EMAIL_MONTHLY_CAP = int(os.environ.get("RESEND_MONTHLY_CAP") or 3000)
EMAIL_RESERVE = int(os.environ.get("EMAIL_RESERVE") or 20)
# At most this many weekly emails a day, and on which days (Monday is 0): the
# week's email is spread over the weekdays instead of all going on Monday (Nov
# 16: 80 went that morning and 170 were held for the cap).
WEEKLY_CAP = int(os.environ.get("WEEKLY_EMAIL_CAP") or 80)
WEEKLY_DAYS = tuple(int(d) for d in (os.environ.get("WEEKLY_EMAIL_DAYS") or "0,1,2,3,4").split(",") if d.strip())
# Who it goes to first (Nov 16): people who connected in the last two weeks,
# then by how recently they used Daash.
WEEKLY_NEW_SECONDS = 14 * 86400
# People with nothing to say this week, read once per process, not every pass.
_WEEKLY_NOTHING: dict[str, set[str]] = {}
# Who has been told about today already (weekly_email_skipped once a person a day).
_WEEKLY_SKIPPED: dict[str, set[str]] = {}


def weekly_room(now: float | None = None) -> int:
    """How many weekly emails can go now."""
    return email_room("weekly", WEEKLY_CAP, now)


def email_room(kind: str, cap: int, now: float | None = None) -> int:
    """How many emails of a kind can go now: that kind's own allowance today, what the
    day's cap leaves after the reserve, and what the month's cap leaves after a
    reserve for every day still to come."""
    now = now if now is not None else time.time()
    today = datetime.fromtimestamp(now, timezone.utc).date()
    day = today.isoformat()
    days_left = ((today.replace(day=28) + timedelta(days=4)).replace(day=1) - today).days
    return max(0, min(
        cap - store.emails_sent(day, kind),
        EMAIL_DAILY_CAP - EMAIL_RESERVE - store.emails_sent(day),
        EMAIL_MONTHLY_CAP - store.emails_sent(day[:7]) - EMAIL_RESERVE * days_left,
    ))


# The one-time note to someone connected with no plan and no runs.
WEEKLY_EMPTY_NOTICE = "weekly_empty"


def weekly_priority(standing: tuple[int, str, str, int], now: float) -> tuple[int, int]:
    """Sort key: connected in the last two weeks first, then the most recently active."""
    last_seen, _sent, _clicked, joined = standing
    return (0 if joined and now - joined < WEEKLY_NEW_SECONDS else 1, -(last_seen or 0))


def weekly_email_once(today: date | None = None, send: Callable[..., None] | None = None,
                      spacing: float = WEEKLY_SPACING, now: float | None = None,
                      room: int | None = None) -> dict[str, int]:
    """Send this week's email to whoever it hasn't gone to, within today's room. Returns counts.

    Only to people whose first week with Daash is done: someone who connected
    on Sunday night got "your week" the next morning (Nov 9), with no week
    behind it. They get it the Monday after their first seven days.

    Nov 16: people go in priority order (weekly_priority), each one's week read
    only when there's room to send it, so Garmin isn't asked for weeks that
    won't go out. Whoever doesn't fit today is deferred to the next sending
    day (weekly_email_skipped, reason daily_cap); the week's sends stop when
    Resend's room for the day runs out, leaving EMAIL_RESERVE for sign-in codes.
    """
    today = today or datetime.now(ZoneInfo("Europe/London")).date()
    now = now if now is not None else time.time()
    monday = (today - timedelta(days=today.weekday())).isoformat()
    send = send or support_mail.send_weekly
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    counts = {"sent": 0, "nothing_to_say": 0, "failed": 0, "held": 0}
    # BAR-69: with the welcome email on, it has someone's first 14 days (not just the first 7),
    # and after that the Monday email goes only to people with a plan on the go. Not in a dry run
    # (Dec 21): that sends no welcome email, so new people would otherwise get no email at all.
    series = welcome_enabled() and not welcome_dry_run()
    first_weeks = WEEKLY_QUIET_SECONDS if series else WEEKLY_FIRST_WEEK_SECONDS
    room = weekly_room(now) if room is None else room
    standing = store.weekly_standing()
    nothing = _WEEKLY_NOTHING.setdefault(monday, set())
    told = _WEEKLY_SKIPPED.setdefault(today.isoformat(), set())
    waiting = []
    for user_token, email, fingerprint in store.weekly_recipients(now - first_weeks):
        mine = standing.get(fingerprint, (0, "", "", 0))
        if mine[1] >= monday or fingerprint in nothing:
            continue
        waiting.append((weekly_priority(mine, now), user_token, email, fingerprint))
    waiting.sort(key=lambda w: w[0])
    deferred: list[tuple[tuple[int, int], str]] = []
    failures = 0
    for at, (rank, user_token, email, fingerprint) in enumerate(waiting):
        if counts["sent"] >= room or failures >= 3:
            deferred = [(r, f) for r, _t, _e, f in waiting[at:]]
            break
        try:
            answer = _plan_answer(user_token)
            said = weekly.summary(answer, today, _plan_frame(user_token, answer, today))
        except Exception as exc:  # noqa: BLE001 - one person's Garmin never stops the rest
            log.info("weekly email: no plan for one person (%s)", type(exc).__name__)
            answer, said = None, None
        time.sleep(spacing)
        if series and not weekly_has_active_plan(said):
            nothing.add(fingerprint)
            counts["nothing_to_say"] += 1
            continue
        # Dec 2: connected with no plan and no runs, they get one note, once, not silence.
        empty = not said and weekly.is_empty(answer) and not store.has_notice(WEEKLY_EMPTY_NOTICE, fingerprint)
        if not said and not empty:
            nothing.add(fingerprint)
            counts["nothing_to_say"] += 1
            continue
        if not store.claim_weekly(fingerprint, monday):
            continue
        if empty and not store.claim_notice(WEEKLY_EMPTY_NOTICE, fingerprint):
            continue
        subject, text, page_html = weekly_message(base, user_token, fingerprint, None if empty else said, monday)
        try:
            send(email, subject, text, page_html, unsubscribe_url(base, fingerprint))
            counts["sent"] += 1
            failures = 0
            analytics.capture("weekly_email_sent", fingerprint, {
                "variant": weekly.EMPTY_VARIANT if empty else weekly.VARIANT,
                "key_sessions": len((said or {}).get("key_sessions") or []), "no_plan": bool((said or {}).get("no_plan")),
                "priority": "new" if rank[0] == 0 else "active", "week": monday,
                "day": today.isoformat(), "$process_person_profile": False})
        except OSError:
            counts["failed"] += 1
            failures += 1
        # Resend takes two requests a second.
        time.sleep(min(spacing, 1.0))
    counts["held"] = len(deferred)
    last_day = today.weekday() == max(WEEKLY_DAYS or (0,))
    unseen = [(rank, fingerprint) for rank, fingerprint in deferred if fingerprint not in told]
    try:
        fresh = store.note_weekly_skips(today.isoformat(), [fingerprint for _rank, fingerprint in unseen])
    except Exception:  # noqa: BLE001 - a missed note means a repeated event, never a missed email
        log.warning("weekly email: skips not noted", exc_info=True)
        fresh = {fingerprint for _rank, fingerprint in unseen}
    for rank, fingerprint in unseen:
        told.add(fingerprint)
        if fingerprint not in fresh:
            continue
        if not event_budget.full():
            continue  # weekly_email_held says how many, in one event
        analytics.capture("weekly_email_skipped", fingerprint, {
            "reason": "daily_cap", "week": monday, "day": today.isoformat(),
            "priority": "new" if rank[0] == 0 else "active",
            **({"carried_to_next_week": True} if last_day else {}), "$process_person_profile": False})
    if deferred:
        analytics.capture("weekly_email_held", "daash-server", {
            "week": monday, "day": today.isoformat(), "held": len(deferred), "sent": counts["sent"],
            "room": room, "$process_person_profile": False})
    return counts


# Dec 2: a week. At midnight on the send day, most clicks that came the next day or later
# met a sign-in first.
WEEKLY_LINK_SECONDS = 7 * 86400


def weekly_link_lifetime(now: float | None = None) -> int:
    """Seconds a weekly email's sign-in link works: seven days from when it is sent."""
    return WEEKLY_LINK_SECONDS


def weekly_message(base: str, user_token: str, fingerprint: str, said: dict[str, Any] | None,
                   monday: str) -> tuple[str, str, str]:
    """(subject, text, html) for one person's weekly email, its links into the app and a chat.

    The app links carry one single-use sign-in code, made now, good for seven days
    (Nov 17: at 15 minutes, 2 of the first 3 clicks came too late); after that the
    app offers to email a fresh one, or to sign in and go where the link was going.
    """
    unsubscribe = unsubscribe_url(base, fingerprint)
    if base:
        into_app, ask = weekly.email_links(base, fingerprint, store.unsubscribe_signature(fingerprint),
                                           monday, store.new_handoff(user_token, weekly_link_lifetime()),
                                           weekly.EMPTY_VARIANT if said is None else weekly.VARIANT)
        server_mod.link_issued("weekly_email", "plan", fingerprint)
    else:
        into_app, ask = None, weekly.ask_link
    try:
        crewed = crews.in_crew(crews.member_key(user_token, fingerprint))
    except Exception:  # noqa: BLE001 - no line rather than no email
        crewed = True
    if said is None:
        # Connected, with no plan and no runs: the one note for that (Dec 2).
        return weekly.compose_empty(unsubscribe, into_app)
    return _in_their_miles(user_token, *weekly.compose(said, unsubscribe, oauth.app_for_user(user_token), ask,
                                                       in_crew=crewed, into_app=into_app))  # type: ignore[return-value]


def weekly_email_seed() -> None:
    """Sends from before counting began (Nov 16): Monday's emails, so a deploy
    that day doesn't count the day as empty. Once per process, at start."""
    now = datetime.now(ZoneInfo("Europe/London"))
    monday = (now.date() - timedelta(days=now.weekday())).isoformat()
    with contextlib.suppress(Exception):
        if now.weekday() == 0:
            store.seed_email_count(datetime.now(timezone.utc).date().isoformat(), "weekly",
                                   store.weekly_sent_count(monday))


def weekly_email_pass() -> None:
    """Send what's due of this week's email, on the days and hours it goes."""
    now = datetime.now(ZoneInfo("Europe/London"))
    if now.weekday() in WEEKLY_DAYS and WEEKLY_HOURS[0] <= now.hour < WEEKLY_HOURS[1]:
        try:
            counts = weekly_email_once(now.date())
            if any(counts.values()):
                log.info("Weekly email: %(sent)d sent, %(nothing_to_say)d with nothing to say, "
                         "%(failed)d failed, %(held)d deferred for the day's cap", counts)
        except Exception:  # noqa: BLE001
            log.exception("Weekly email pass failed")


def _weekly_email_forever() -> None:
    weekly_email_seed()
    while True:
        weekly_email_pass()
        time.sleep(WEEKLY_EVERY)


# ------------------------------------------------- the welcome email (Dec 29; BAR-69's series before it)
# One email from Bart, about an hour after someone first connects, that brings them into the Daash app
# (garmin_mcp/welcome.py). Dec 31: a 50/50 test. Everyone new is given a group as they connect, before anything
# that could skip them is looked at, so the two groups stay alike; "test" is sent it, "control" never is. Not
# sent to anyone who has opened the app by then. Off until
# WELCOME_EMAILS_ENABLED=on; WELCOME_EMAILS_DRY_RUN=on logs who would get it, and sends and records
# nothing. Everything read is Daash's own database. Runs in the worker (or its own thread), never on
# the event loop, every 5 minutes; a pass with nothing to do is a few indexed queries.
WELCOME_EVERY = 5 * 60
# At most this many new people decided on per pass, so a pass never holds everyone in memory.
WELCOME_BATCH = 200
# How long after connecting someone can still be given a group. It happens as they connect; the pass picks up
# whoever that missed.
WELCOME_ASSIGN_WITHIN = 3600
# Its own allowance a day, inside what Resend's day and month leave after the reserve (email_room).
WELCOME_CAP = int(os.environ.get("WELCOME_EMAIL_CAP") or 80)
# The sign-in link: random, single use, kept only as a hash, bound to the person (store.new_handoff /
# redeem_handoff). The email's works for 3 days (Dec 29); a fresh one asked for in its place, 24 hours.
WELCOME_LINK_SECONDS = 72 * 3600
FRESH_LINK_SECONDS = 24 * 3600
# After a refusal from Resend, how long before that person is tried again: the first, second... time.
WELCOME_RETRY = (15 * 60, 3600, 4 * 3600, 12 * 3600)
# A claim this old with nothing recorded after it: the process stopped mid-send. Never sent again.
WELCOME_CLAIM_STALE = 3600


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "on", "true", "yes")


def welcome_enabled() -> bool:
    return _flag("WELCOME_EMAILS_ENABLED")


def welcome_dry_run() -> bool:
    return _flag("WELCOME_EMAILS_DRY_RUN")


def welcome_app_url() -> str:
    """Where a welcome email's button opens: WELCOME_APP_URL, so it can point at the native app
    later; by default the web app on this server. "" when neither is set (no button then)."""
    url = os.environ.get("WELCOME_APP_URL", "").strip()
    if not url:
        base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
        url = f"{base}/app/" if base else ""
    return url.rstrip("/")


def _setting(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.environ.get(name) or default))
    except ValueError:
        log.warning("%s isn't a number; using %s", name, default)
        return default


def welcome_live() -> bool:
    """On, for real, and able to send: only then is anyone given a group."""
    return welcome_enabled() and not welcome_dry_run() and support_mail.can_send()


def welcome_group(person: str) -> str:
    """Our own split: "control" for WELCOME_HOLDOUT_PCT in a hundred people (50 unless set), else "test". The
    same person always hashes the same. welcome_split asks PostHog instead when WELCOME_HOLDOUT=flag."""
    point = int(hashlib.sha256(f"welcome-test:{person}".encode()).hexdigest()[:13], 16) / 16 ** 13
    return "control" if point * 100 < _setting("WELCOME_HOLDOUT_PCT", 50) else "test"


WELCOME_FLAG = "welcome-email"
# The two groups, by the names the flag's variants have.
WELCOME_GROUPS = ("control", "test")


def welcome_by_flag() -> bool:
    return os.environ.get("WELCOME_HOLDOUT", "").strip().lower() == "flag"


def welcome_split(person: str, token: str) -> tuple[str, str | None]:
    """(group, PostHog's variant or None) for someone new.

    WELCOME_HOLDOUT=flag: the welcome-email flag chooses (WELCOME_HOLDOUT_PCT doesn't apply). Anything but control
    or test, PostHog out of reach included, is our own split, as is any other value of WELCOME_HOLDOUT. Whoever
    is given a group keeps it: settle_welcome writes it once."""
    if welcome_by_flag():
        told = flags.properties(person, store.route_of(token) or "password", account_provider(store.get_user(token)))
        variant = flags.get_variant(WELCOME_FLAG, analytics.distinct_id(person), told)
        if variant in WELCOME_GROUPS:
            return variant, variant
    return welcome_group(person), None


def _welcome_tag(variant: str | None) -> dict[str, Any]:
    return flags.stamp(WELCOME_FLAG, variant) if variant else {}


def welcome_link(user_token: str, route: str, name: str, source: str = "welcome_email",
                 lifetime: int = WELCOME_LINK_SECONDS) -> str | None:
    """A single-use sign-in link into the app at `route`, for this person, good for `lifetime` seconds.
    The code rides in the address's #fragment, which browsers never send to a server, so it is
    in no access log; the app spends it with a POST. Nothing here logs it."""
    target = welcome_app_url()
    if not target:
        return None
    code = store.new_handoff(user_token, lifetime)
    user = store.get_user(user_token)
    server_mod.link_issued(source, route, (user.email_hash or user_token) if user else None)
    # The campaign, in the address like the weekly email's; the app reads it for app_opened and drops it.
    utm = f"?{welcome.UTM}" if source == "welcome_email" and target.startswith("http") else ""
    return f"{target}/{utm}#/{route}?login={code}&source={source}&link={name}"


def _welcome_event(event: str, person: str, properties: Mapping[str, Any] | None = None) -> None:
    """One of the test's events, with the person's group, under the id app_viewed uses."""
    group, variant = store.welcome_standing(person)
    analytics.capture(event, person, {**(properties or {}), "group": group, **_welcome_tag(variant),
                                      "$process_person_profile": False})


def _welcome_skipped(person: str, why: str) -> None:
    """`reason` is one of three words to chart; `detail` is which one it was."""
    reason = {"opened_app": "opened_app", "cap_expired": "cap"}.get(why, "other")
    _welcome_event("welcome_email_skipped", person, {"reason": reason, "detail": why})


def welcome_link_clicked(user_token: str | None, result: str) -> None:
    """The welcome email's button was opened by someone in the test, whatever then came of the sign-in."""
    user = store.get_user(user_token) if user_token else None
    person = (user.email_hash or user_token) if user else None
    if person and store.welcome_standing(person)[0]:
        _welcome_event("welcome_link_clicked", person, {"result": result})


def _opened_app(token: str) -> bool:
    """Whether they have ever signed in to the Daash app. That covers people who joined through the app
    itself: their only sign-in is the app's."""
    user = store.get_user(token)
    return user is not None and _app_opened_since(token, user)(0)


def welcome_new(now: float, since: float, limit: int = WELCOME_BATCH) -> list[tuple[str, str, int, str | None]]:
    """(person, user_token, connected at, why they wouldn't be sent it or None) for everyone who connected an
    hour or more ago, after `since`, and has no group. For a dry run. Reads only."""
    out = []
    for person, token, connected_at, address, opted_out in store.welcome_candidates(
            max(since, now - welcome.GIVE_UP), now - welcome.AFTER, limit):
        why = ("opted_out" if opted_out else "opened_app" if _opened_app(token)
               else "no_address" if not address else None)
        out.append((person, token, connected_at, why))
    return out


def welcome_assign(now: float, since: float, token: str | None = None) -> int:
    """Give everyone who has just connected their group, once: before their email would go, and whether or not
    it could. Nothing about them is asked first (have they opened the app, is there an address, is there room
    today), so the two groups hold the same kind of people. `token` does it for one person.

    Only within WELCOME_ASSIGN_WITHIN of connecting: someone who came while the test was switched off is left
    out of it, not given a group days later. Returns how many were given one."""
    if welcome_by_flag() and not token:
        flags.wait()  # a pass just after a start gives the definitions a moment to land; a sign-in never waits
    assigned = 0
    for person, theirs, connected_at, _address, _opted_out in store.welcome_candidates(
            max(since, now - WELCOME_ASSIGN_WITHIN), now, WELCOME_BATCH, token):
        group, variant = welcome_split(person, theirs)
        if not store.settle_welcome(person, connected_at, group, now, variant):
            continue
        assigned += 1
        analytics.in_welcome_group(person, group)
        if variant:
            flags.exposed(WELCOME_FLAG, person, variant)
        analytics.capture_person("welcome_assigned", analytics.distinct_id(person), {
            "group": group, "route": store.route_of(theirs) or "password", "lang": store.language_of(theirs),
            # Who chose, while the flag is asked: "code" is our own split, because the flag couldn't say.
            **({"split": "flag" if variant else "code"} if welcome_by_flag() else {}), **_welcome_tag(variant),
            "assistant": analytics.ai_client(oauth.assistant_for_user(theirs))}, {"welcome_group": group})
    return assigned


def _welcome_signed_in(token: str) -> None:
    try:
        if welcome_live() and (since := store.welcome_since()) is not None:
            welcome_assign(time.time(), since, token)
    except Exception:  # noqa: BLE001 - the next pass gives them their group
        log.exception("Welcome email: no group given at sign-in")


def welcome_signed_in(token: str) -> None:
    """An app or a connector has just collected its sign-in: if this person is new, they get their group now.
    On its own thread, so connecting never waits for it."""
    if welcome_enabled() and not welcome_dry_run():
        threading.Thread(target=_welcome_signed_in, args=(token,), name="welcome-group", daemon=True).start()


oauth.on_signed_in = welcome_signed_in


def _welcome_blocked(person: str, token: str | None) -> str | None:
    """Why this person shouldn't get it after all, asked again just before sending; None to send."""
    if token is None:
        return "no_address"  # disconnected since: there is no account to write to
    if _opened_app(token):
        return "opened_app"
    if store.email_recipient(token) is None:
        return "opted_out" if store.opted_out_of_email(person) else "no_address"
    return None


def welcome_message(token: str, fingerprint: str) -> tuple[str, str, str]:
    """(subject, text, html) of one person's welcome email, with a sign-in link made now."""
    from . import chat_pilot

    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    return welcome.compose(
        oauth.assistant_for_user(token), unsubscribe_url(base, fingerprint),
        welcome_link(token, welcome.ROUTE, welcome.LINK_NAME), lang=store.language_of(token),
        coach=chat_pilot.enabled_for(token), garmin=account_provider(store.get_user(token)) == "garmin")


def welcome_email_once(now: float | None = None, send: Callable[..., None] | None = None,
                       dry_run: bool | None = None, spacing: float = 0.6) -> dict[str, int]:
    """One pass: a group for anyone new without one, then send to the test group, an hour after each connected,
    oldest first, within the room.

    Idempotent: each person is given a group once (welcome_people), and the email is claimed in
    welcome_emails before it goes, so a re-run, a restart, a deploy or two passes at once send it once.
    Whoever doesn't fit in today's room waits for a later day's, until 48 hours after they connected.
    Never logs an address or a link: only an 8-character prefix of the fingerprint. Returns counts."""
    now = now if now is not None else time.time()
    counts = {"sent": 0, "would_send": 0, "would_hold_back": 0, "skipped": 0, "failed": 0, "held": 0}
    if welcome_dry_run() if dry_run is None else dry_run:
        # Before launch: whoever a launch two days ago would have reached.
        since = store.welcome_since() or now - welcome.GIVE_UP
        if welcome_by_flag():
            flags.wait()
        for person, token, _connected, why in welcome_new(now, since):
            held = welcome_split(person, token)[0] == "control"  # the group comes first, as it does for real
            log.info("welcome email (dry run): %s %s", person[:8], "would be held back" if held else
                     f"skipped, {why}" if why else "would get it")
            counts["would_hold_back" if held else "skipped" if why else "would_send"] += 1
        return counts
    send = send or functools.partial(support_mail.send_weekly, kind="welcome", sender=support_mail.WELCOME_FROM)
    welcome_assign(now, store.start_welcome(now))
    room = email_room("welcome", WELCOME_CAP, now)
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    failures = 0

    def skip(person: str, reason: str) -> None:
        if store.welcome_done(person, reason, now):
            counts["skipped"] += 1
            _welcome_skipped(person, reason)

    for person, connected_at, tries, next_try in store.welcome_waiting():
        if now - connected_at < welcome.AFTER:
            break  # oldest first: everyone after them is newer still
        claimed_at = store.welcome_claimed_at(person, welcome.KEY)
        if claimed_at is not None:  # another pass has it, or had it when the process stopped
            if now - claimed_at > WELCOME_CLAIM_STALE:
                skip(person, "failed")
            continue
        expired = now - connected_at > welcome.GIVE_UP
        if not expired and next_try > now:
            continue
        if not expired and (counts["sent"] >= room or failures >= 3):
            counts["held"] += 1
            continue
        token = store.token_for_owner(person)
        blocked = _welcome_blocked(person, token)
        if blocked or expired:
            skip(person, blocked or ("failed" if tries else "cap_expired"))
            continue
        email, fingerprint = store.email_recipient(token)  # type: ignore[misc,arg-type]
        if not store.claim_welcome(person, welcome.KEY, int(now)):
            continue
        subject, text, page_html = welcome_message(token, fingerprint)  # type: ignore[arg-type]
        try:
            send(email, subject, text, page_html, unsubscribe_url(base, fingerprint), email_key=welcome.KEY)
        except support_mail.Unanswered:  # it may have reached them: the claim stays, so it's never sent twice
            store.welcome_done(person, "failed", now)
            _welcome_skipped(person, "failed")
            counts["failed"] += 1
            failures += 1
            continue
        except OSError:
            store.release_welcome(person, welcome.KEY)
            store.welcome_retry_at(person, now + WELCOME_RETRY[min(tries, len(WELCOME_RETRY) - 1)])
            counts["failed"] += 1
            failures += 1
            continue
        failures = 0
        counts["sent"] += 1
        store.welcome_done(person, "sent", now)
        _welcome_event("welcome_email_sent", person)
        time.sleep(spacing)
    return counts


def welcome_email_pass() -> None:
    """One pass, every WELCOME_EVERY seconds, when the flag is on."""
    if not welcome_enabled():
        return
    dry = welcome_dry_run()
    if not dry and not support_mail.can_send():
        return
    try:
        counts = welcome_email_once(dry_run=dry)
        if any(counts.values()):
            log.info("Welcome email: %s", ", ".join(f"{n} {what.replace('_', ' ')}" for what, n in counts.items() if n))
    except Exception:  # noqa: BLE001
        log.exception("Welcome email pass failed")


def send_fresh_link(code: str) -> str:
    """Email a fresh sign-in link to whoever a spent or expired link (an email's or a chat's) belonged to.

    Blocking (store and Resend): called with asyncio.to_thread. Returns "sent", "unknown" (no
    such link, or one still unused), "limited" (one fresh link per old link, a few a day per
    person) or "failed". The fresh link goes only to the address the account is under, so a
    stale link in the wrong hands can't sign anyone in; it can only send the owner an email.
    """
    subject, state = store.peek_handoff(code)
    if subject is None or state not in ("used", "expired") or store.get_user(subject) is None:
        return "unknown"
    email = store.email_for(subject)
    if not email or not support_mail.can_send():
        return "unknown"
    if not store.claim_fresh_link(code, subject):
        return "limited"
    # Its own source (Dec 28), so a fresh link asked for from a chat card isn't counted as a welcome email.
    link = welcome_link(subject, "today", "fresh", source="fresh_email", lifetime=FRESH_LINK_SECONDS)
    if not link:
        store.release_fresh_link(code)
        return "unknown"
    title, text, page_html = welcome.fresh_link_email(link, lang=store.language_of(subject))
    try:
        support_mail.send_link(email, title, text, page_html)
    except OSError:
        store.release_fresh_link(code)
        return "failed"
    return "sent"


def _welcome_email_forever() -> None:
    while True:
        welcome_email_pass()
        time.sleep(WELCOME_EVERY)


# ------------------------------------------------------- first-run email
# Someone who signed up through Garmin's own page sees nothing on day one:
# Garmin sends only what syncs after connecting. Oct 30, five people asked for
# their runs, found none and left. When their first activity arrives, one
# email says so, with the question to ask and the link to add their past runs.
FIRST_RUN_DAYS = 14


def history_url(base: str, garmin_user_id: str) -> str:
    """The page to add someone's past runs from Garmin Connect's CSV."""
    return f"{base}/history?u={quote(garmin_user_id)}&s={store.history_signature(garmin_user_id)}"


def first_run_email(garmin_user_id: str, activities: list[dict], send: Callable[..., None] | None = None,
                    now: float | None = None) -> bool:
    """Email someone that their first activity has arrived, once. True if it went."""
    link = store.official_link_for_garmin_user(garmin_user_id)
    now = now or time.time()
    if link is None or now - link.created_at > FIRST_RUN_DAYS * 86400 or not activities:
        return False
    if not store.official_only(link.user_token):
        return False
    # First means first: an account that already had activities from Garmin
    # before this push has seen its runs, and is never told otherwise (Oct 31,
    # the first morning live, it went to accounts days old).
    arrived = {str(a.get("summaryId") or a.get("activityId")) for a in activities}
    earlier = [a for a in store.official_summaries(garmin_user_id, "activities", 0, limit=50)
               if str(a.get("summaryId") or a.get("activityId")) not in arrived]
    if earlier:
        store.claim_notice("first_run", garmin_user_id)
        return False
    recipient = store.email_recipient(link.user_token)
    if recipient is None:
        return False
    email, fingerprint = recipient
    if not store.claim_notice("first_run", garmin_user_id):
        return False
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    today = datetime.now(ZoneInfo("Europe/London")).date().isoformat()
    unsubscribe = unsubscribe_url(base, fingerprint)
    ask = ((lambda app, kind: weekly_ask_url(base, fingerprint, app, kind, today)) if base else weekly.ask_link)
    newest = max(activities, key=lambda a: a.get("startTimeInSeconds") or 0)
    subject, text, page_html = weekly.compose_first_run(
        newest, unsubscribe, oauth.app_for_user(link.user_token), ask,
        history=history_url(base, garmin_user_id) if base else None)
    subject, text, page_html = _in_their_miles(link.user_token, subject, text, page_html)
    try:
        (send or functools.partial(support_mail.send_weekly, kind="lifecycle"))(email, subject, text, page_html, unsubscribe)
    except OSError:
        return False
    analytics.capture("first_run_email_sent", fingerprint, {
        "kind": str(newest.get("activityType") or "").lower() or None,
        "days_since_connecting": round((now - link.created_at) / 86400, 1), "$process_person_profile": False})
    return True


def activities_arrived_job(garmin_user_id: str, activities: list[dict]) -> None:
    """The same as _activities_arrived, run by the worker one after the other."""
    first_run_email(garmin_user_id, activities)
    run_arrived(garmin_user_id)


def _enqueue_activities_arrived(garmin_user_id: str, activities: list[dict]) -> None:
    """With a worker: Garmin's push only adds a job; the email and the phone go from there."""
    from . import jobs
    try:
        jobs.enqueue("activities_arrived", {"garmin_user_id": garmin_user_id, "activities": activities})
    except Exception:  # noqa: BLE001 - never fail Garmin's push over it; the 3-minute pass still finds the run
        log.exception("could not queue the activities-arrived job")


def _activities_arrived(garmin_user_id: str, activities: list[dict]) -> None:
    """Garmin waits on its push: the email and the phone notification go from their own threads."""
    threading.Thread(target=first_run_email, args=(garmin_user_id, activities),
                     name="first-run-email", daemon=True).start()
    threading.Thread(target=run_arrived, args=(garmin_user_id,), name="run-notification", daemon=True).start()


def watch_activities(handler: Callable[[str, list[dict]], None]) -> None:
    """Have `handler` told of each activity Garmin pushes: the first-run email and the phone notice.
    Dec 29: its own switch, not the weekly email's, so turning that off leaves both as they were."""
    if support_mail.can_send():
        official.on_activities = handler


# Garmin's starter access to its official API allows this many users. Past it
# Daash needs Garmin's paid access, so the count is reported with every
# keep-alive pass, for a chart against the limit and an alert well before it.
GARMIN_USER_LIMIT = 1000


def report_official_users() -> dict[str, int] | None:
    if not official.configured():
        return None
    counts = store.official_counts()
    analytics.capture("official_users", "daash-server", {
        **counts, "limit": GARMIN_USER_LIMIT, "share_of_limit": round(counts["linked"] / GARMIN_USER_LIMIT, 3),
        "$process_person_profile": False})
    return counts


_OAUTH_HEALTH_DAY: dict[str, str] = BoundedDict(20000)


def report_oauth_health(now: float | None = None) -> int | None:
    """Who has been cut off, once a day (Nov 18).

    connection_cut_off once for each person who used Daash in the last 30
    days and has no working sign-in in any app left: under their usual
    PostHog id, so their profile (where their email is kept) says who, with
    why where it's known and when they last used it. Never the address on the
    event. oauth_health with the count. Should be close to nothing once
    renewals can't strand anyone.
    """
    now = now or time.time()
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    if _OAUTH_HEALTH_DAY.get("day") == day:
        return None
    try:
        cut = store.cut_off_accounts(now)
        # Noted before anything is sent: if noting fails, nothing goes, rather
        # than the same people going again at every restart.
        store.note_cut_off([p["subject"] for p in cut], now)
    except Exception as exc:
        # Nov 18: twice in a row the report sent nothing and said nothing. Now
        # the kind of failure goes to PostHog (an exception's name and SQLite's
        # message, nothing about anyone), and the day isn't marked done, so
        # the next pass of the loop, six hours on, tries again.
        analytics.capture("oauth_health", "daash-server", {
            "error": type(exc).__name__, "error_detail": str(exc)[:120], "day": day,
            "$process_person_profile": False})
        raise
    _OAUTH_HEALTH_DAY["day"] = day
    for person in cut:
        if person["noted_at"]:
            continue
        analytics.capture("connection_cut_off", person["email_hash"] or person["subject"], drop_empty({
            "reason": person["reason"], "account": person["account"],
            "client": oauth.app_for_client(person["client_id"]) if person["client_id"] else None,
            "days_since_used": round((now - person["last_seen_at"]) / 86400, 1) if person["last_seen_at"] else None,
        }))
    analytics.capture("oauth_health", "daash-server", {"cut_off_30d": len(cut), "newly_cut_off": sum(
        1 for p in cut if not p["noted_at"]), "day": day, "$process_person_profile": False})
    return len(cut)


# A subscriber whose watch sign-in has been refused this long is told in the app, and counted (Jan 2), so their payments
# can be paused or given back.
PRO_BROKEN_AFTER = 48 * 3600


def broken_pro_pass(now: int | None = None) -> int:
    """Check each subscriber's connection that was refused two days ago or more, once more, and say so if it still is.

    Only someone paying is checked. One that answers is taken off the list; a Garmin that isn't answering at all says
    nothing about their sign-in, so that is left for the next round. Returns how many were told of.
    """
    from . import pro
    from .session import GarminAuthError

    now, told = int(time.time()) if now is None else now, 0
    for user_token, person in store.broken_since(now - PRO_BROKEN_AFTER):
        row = store.pro_subscription(ref=support.ref_for(person))
        if not pro.has_pro(row, now) or store.get_user(user_token) is None:
            continue
        session = GarminSession(tokenstore=lambda t=user_token: store.load_blob(t),
                                on_refresh=lambda blob, t=user_token: store.update_blob(t, blob, in_use=False),
                                reconnect_hint=RECONNECT_HINT, owner=user_token)
        try:
            session.run(lambda c: c.get_user_profile())
            store.connection_works(user_token)
            continue
        except GarminAuthError:
            pass
        except Exception as exc:  # noqa: BLE001 - not an answer about their sign-in
            log.info("a subscriber's connection couldn't be checked (%s)", type(exc).__name__)
            continue
        if store.tell_broken(user_token, now):
            told += 1
            analytics.capture("pro_connection_broken", person, {"plan": pro.said_plan(row["plan"]), **pro.tags(pro.cohort_of(support.ref_for(person)))})
    return told


def keep_alive_pass() -> None:
    """One keep-alive round: expired sign-ins swept, reports sent, idle sessions renewed."""
    with contextlib.suppress(Exception):
        store.sweep_expired_oauth()
    try:
        report_oauth_health()
    except Exception:  # noqa: BLE001 - the loop must go on; the log says why
        log.exception("oauth health report failed")
    # Crew runs on days that have passed, gone even if nobody looks.
    with contextlib.suppress(Exception):
        crews.purge_past()
    with contextlib.suppress(Exception):
        report_official_users()
    try:
        counts = keep_alive_once()
        if counts["renewed"] or counts["lapsed"]:
            log.info("Keep-alive: %(renewed)d renewed, %(lapsed)d lapsed", counts)
    except Exception:  # noqa: BLE001
        log.exception("Keep-alive pass failed")
    try:
        broken_pro_pass()
    except Exception:  # noqa: BLE001
        log.exception("checking subscribers' connections failed")


def _keep_alive_forever() -> None:
    while True:
        keep_alive_pass()
        time.sleep(KEEP_ALIVE_EVERY)


# ---------------------------------------------------------- app notifications
# For phones that turned them on in the app (Nov 10): a heads-up about a
# planned session, and a run's verdict once it syncs. A day with nothing
# planned sends nothing: a nudge is only worth it with something in it.
# Every 3 minutes, so a run's verdict follows the watch's sync closely (Nov 11).
# Only people with notifications on are read, and runs read from Garmin's
# official API go the moment Garmin pushes them (run_arrived).
NOTIFY_EVERY = 3 * 60
NOTIFY_SPACING = 2.0
# The heads-up goes at the hour each person chose in You (Nov 11): the evening
# before, or that morning. A pass that misses the hour still sends within the window.
HEADS_UP_HOUR = {"evening": 20, "6": 6, "7": 7, "8": 8}
HEADS_UP_WINDOW = 3
# New runs are looked for in waking hours only: no reads on Garmin through the night.
RUN_HOURS = (5, 23)
# A run older than this when Daash first sees it is old news, not a notification.
RUN_FRESH_SECONDS = 12 * 3600
# Garmin's agreement asks for 30 days' notice of a new way of showing its API's
# data (6.6). Until then a run read from the official API gets no notification;
# runs read through Garmin Connect, and the plan's morning heads-up, go now.
OFFICIAL_RUN_PUSH_FROM = os.environ.get("OFFICIAL_RUN_PUSH_FROM", "2026-12-11")


def _as_person(user_token: str, fn: Callable[..., Any], *args: Any) -> Any:
    """Run one of the app's reads as this person, without counting them active."""
    session = GarminSession(
        tokenstore=lambda t=user_token: store.load_blob(t),
        on_refresh=lambda blob, t=user_token: store.update_blob(t, blob, in_use=False),
        owner=user_token,
    )
    token = use_session(session)
    official_token = official.use(user_token)
    alone_token = server_mod.use_alone(not store.has_connect(user_token))
    try:
        return anyio.run(fn, *args)
    finally:
        server_mod.reset_alone(alone_token)
        official.reset(official_token)
        reset_session(token)


def _local_now(tz: str | None, now: float) -> datetime:
    try:
        zone = ZoneInfo(tz) if tz else ZoneInfo("Europe/London")
    except Exception:  # noqa: BLE001 - an unknown zone falls back to London
        zone = ZoneInfo("Europe/London")
    return datetime.fromtimestamp(now, zone)


def heads_up_message(card: dict[str, Any] | None, day: str, evening: bool = False) -> dict[str, Any] | None:
    """A day's session as a notification, or None when nothing is planned that day."""
    if not isinstance(card, dict) or card.get("date") != day:
        return None
    stats = " · ".join(f"{s.get('v', '')} {s.get('u', '')}".strip() for s in card.get("stats") or [] if s.get("v"))
    name = card.get("name") or "your session"
    if evening:
        return {"title": f"Tomorrow: {name}", "body": stats or "On your watch and ready to go.",
                "url": f"/app/#/session/{day}?from=push_evening", "tag": f"session-{day}"}
    return {"title": f"Today: {name}", "body": stats or "On your watch and ready to go.",
            "url": "/app/#/today?from=push_morning", "tag": f"session-{day}"}


def _heads_up_due(when: str | None, local: datetime) -> tuple[str, bool] | None:
    """The day a heads-up is due for now, and whether it's the evening before; None outside the hours."""
    when = when if when in HEADS_UP_HOUR else store.DEFAULT_HEADS_UP
    start = HEADS_UP_HOUR[when]
    if not start <= local.hour < start + HEADS_UP_WINDOW:
        return None
    evening = when == "evening"
    return (local.date() + timedelta(days=1) if evening else local.date()).isoformat(), evening


def run_message(run: dict[str, Any]) -> dict[str, Any] | None:
    """A synced run's verdict as a notification, with Garmin's credit."""
    if not isinstance(run, dict) or run.get("error"):
        return None
    name = run.get("name") or "Your run"
    hard = run.get("easy_check")
    on_plan = (run.get("effect") or {}).get("head") == "Counts as done"
    title = f"{name}: harder than planned" if hard else (f"{name}: on plan \u2713" if on_plan else name)
    line = (hard or {}).get("sub") or run.get("verdict") or ""
    credit = run.get("credit") or "Garmin"
    return {"title": title, "body": f"{line}\nFrom your {credit}" if line else f"From your {credit}",
            "url": f"/app/#/run/{run.get('activity_id')}?from=push_run", "tag": f"run-{run.get('activity_id')}"}


def _in_their_units(owner: str, message: dict[str, Any]) -> dict[str, Any]:
    """The message's title and body in miles for a Garmin set to miles (Nov 30); as written otherwise,
    and as written whenever their units can't be read."""
    try:
        token = store.token_for_owner(owner)
        if token and _as_person(token, server_mod._in_miles):
            return {**message, **{k: share_mod_text(message[k]) for k in ("title", "body") if k in message}}
    except Exception:  # noqa: BLE001 - the notification goes out in km rather than not at all
        log.debug("could not read units for a notification", exc_info=True)
    return message


def _in_their_miles(user_token: str, *parts: str) -> tuple[str, ...]:
    """An email's parts (subject, text, html) in miles for a Garmin set to miles (Dec 5); as written otherwise,
    and as written whenever their units can't be read."""
    try:
        if _as_person(user_token, server_mod._in_miles):
            return tuple(share_mod_text(part) for part in parts)
    except Exception:  # noqa: BLE001 - the email goes out in km rather than not at all
        log.debug("could not read units for an email", exc_info=True)
    return parts


def share_mod_text(text: Any) -> Any:
    from . import share
    return share.miles_text(text)


def _send_all(owner: str, subs: list[dict[str, Any]], message: dict[str, Any], kind: str,
              type_: str | None = None) -> int:
    """Send to each of someone's phones. push_sent for every try, with its type (today, plan,
    weekly) under pwa-v2; push_failed with the push service's status when one didn't go."""
    sent = 0
    message = _in_their_units(owner, message)
    for sub in subs:
        result, status = push.send_status(sub, message)
        sent += result == "sent"
        analytics.capture("push_sent", owner, drop_empty({"kind": kind, "result": result, "type": type_}))
        if result != "sent":
            analytics.capture("push_failed", owner, drop_empty({"status": status, "result": result,
                                                                "type": type_ or kind}))
    return sent


# -- notifications, version 2 (Nov 26, PostHog flag pwa-v2) -----------------------------
# Three kinds, each switched in You: today's session (7am by default), how a
# run counted against the plan, and the week summed up on Sunday at 6pm. One
# a day at most besides how a run counted, nothing between 9pm and 7am except
# a heads-up at the time the person chose, and each opens on its own day.
PWA_FLAG = "pwa-v2"
QUIET_FROM, QUIET_UNTIL = 21, 7
WEEKLY_HOUR = 18
# Monday morning: a summary that couldn't go on Sunday goes with the heads-up, or alone by 10am.
WEEKLY_LATE_UNTIL = 10


def pwa_on(owner: str | None) -> bool:
    try:
        return bool(owner) and analytics.flag_on(PWA_FLAG, owner)
    except Exception:  # noqa: BLE001 - off when the flag can't be read
        return False


def quiet_now(local: datetime) -> bool:
    return local.hour >= QUIET_FROM or local.hour < QUIET_UNTIL


def _weekday_name(day: str) -> str:
    return datetime.fromisoformat(day).strftime("%A")


def week_line(plan: dict[str, Any] | None, monday: str) -> str | None:
    """'48 of 57 km' for one week of the plan, or None when it has no such week."""
    week = next((w for w in (plan or {}).get("weeks") or [] if w.get("starts") == monday), None)
    if not week:
        return None
    done, planned = week.get("run_km"), week.get("planned_km")
    if done is None and not planned:
        return None
    done_text = f"{round(float(done or 0)):g}"
    return f"{done_text} of {round(float(planned)):g} km" if planned else f"{done_text} km"


def key_session(plan: dict[str, Any] | None, monday: str) -> dict[str, Any] | None:
    """Next week's key session: its hardest, else its long run, else its longest."""
    week = next((w for w in (plan or {}).get("weeks") or [] if w.get("starts") == monday), None)
    sessions = [s for s in (week or {}).get("sessions") or [] if not s.get("optional")]
    if not sessions:
        return None
    rank = {"race": 0, "intervals": 1, "threshold": 1, "sub": 1, "long": 2}
    return min(sessions, key=lambda s: (rank.get(s.get("type"), 3), -(s.get("planned_km") or 0), s.get("date")))


def weekly_push_message(plan: dict[str, Any] | None, monday: str) -> dict[str, Any] | None:
    """The week summed up: done against planned, and next week's key session."""
    line = week_line(plan, monday)
    if not line:
        return None
    nxt = (datetime.fromisoformat(monday) + timedelta(days=7)).date().isoformat()
    key = key_session(plan, nxt)
    body = (f"Next week's key session: {_weekday_name(key['date'])}, "
            f"{app_routes._display(key.get('name'))}." if key else "Nothing planned next week yet.")
    return {"title": f"Your week: {line}", "body": body,
            "url": f"/app/#/plan?week={nxt if key else monday}&from=push_weekly", "tag": f"week-{monday}"}


def heads_up_v2(card: dict[str, Any] | None, day: str, evening: bool, week: str | None,
                week_word: str = "Last week") -> dict[str, Any] | None:
    """Today's (or tomorrow's) session, opening on its own day; the week's total in front when it's owed."""
    message = heads_up_message(card, day, evening)
    if not message:
        return None
    message["url"] = f"/app/#/session/{day}?from=push_today"
    if week:
        message["body"] = f"{week_word}: {week}. " + message["body"]
    return message


def plan_change_message(plan: dict[str, Any] | None, activity_id: Any, today: date) -> dict[str, Any] | None:
    """How a run counted against the plan: "Counted your 7.8 km as today's Easy 12 km"."""
    rows = [s for w in (plan or {}).get("weeks") or [] for s in w.get("sessions") or []]
    def ran(s: dict[str, Any]) -> set[str]:
        # Every recording it was saved as (Dec 24): a cool-down that lands second says what the session now comes to.
        m = s.get("match") or {}
        return {str(s.get("activity_id") or m.get("activity_id")), *(str(r.get("activity_id")) for r in m.get("runs") or [])}
    row = next((s for s in rows if str(activity_id) in ran(s) and str(s.get("status") or "").startswith("done")), None)
    if not row:
        return None
    d = datetime.fromisoformat(row["date"]).date()
    when = ("today's" if d == today else "yesterday's" if d == today - timedelta(days=1)
            else "tomorrow's" if d == today + timedelta(days=1) else d.strftime("%A") + "'s")
    name = app_routes._display(row.get("name"))
    km = row.get("actual_km")
    title = f"Counted your {km:g} km as {when} {name}" if km else f"Counted as {when} {name}"
    match = row.get("match") or {}
    if row.get("completion") == "partial" and match.get("planned_km"):
        line = f"{km:g} of {match['planned_km']:g} km. Open Daash to leave it or add the rest to a later run."
    elif row.get("done_on") and row["done_on"] < row["date"] and row.get("off_watch"):
        line = f"Done early, so it's off your watch for {d.strftime('%A')}."
    elif row.get("done_on") and row["done_on"] < row["date"]:
        # Nov 27: only match-v2-watch takes it off the watch; for everyone else it's still there.
        line = f"Done early. It's still on your watch for {d.strftime('%A')}: skip it or run it as an extra."
    elif row.get("done_on") and row["done_on"] > row["date"]:
        line = f"Planned for {d.strftime('%A')}, done after."
    else:
        line = "Done, as planned."
    credit = (plan or {}).get("credit") or "Garmin"
    return {"title": title, "body": f"{line}\nFrom your {credit}",
            "url": f"/app/#/plan?week={(d - timedelta(days=d.weekday())).isoformat()}&focus={row['date']}&from=push_plan",
            "tag": f"run-{activity_id}"}


def _notify_v2(owner: str, subs: list[dict[str, Any]], user_token: str, local: datetime, now: float,
               counts: dict[str, int]) -> None:
    first = subs[0]
    kinds = store.kinds_from(first.get("kinds"))
    today = local.date()
    monday = today - timedelta(days=today.weekday())
    daily_free = first.get("last_daily") != today.isoformat()
    # Which week's summary is owed: this one from Sunday 6pm, last week's on Monday morning.
    owed = None
    if kinds["weekly"]:
        if today.weekday() == 6 and local.hour >= WEEKLY_HOUR and first.get("last_weekly") != monday.isoformat():
            owed = monday.isoformat()
        elif today.weekday() == 0 and first.get("last_weekly") != (monday - timedelta(days=7)).isoformat():
            owed = (monday - timedelta(days=7)).isoformat()
    plan_cache: list[Any] = []

    def plan() -> dict[str, Any] | None:
        if not plan_cache:
            plan_cache.append(_as_person(user_token, server_mod.get_plan))
        return plan_cache[0] if isinstance(plan_cache[0], dict) else None

    due = _heads_up_due(first.get("heads_up"), local) if kinds["today"] else None
    if due and first.get("last_morning") != due[0] and daily_free:
        day, evening = due
        store.mark_push(owner, morning=day)
        card = _as_person(user_token, app_routes.heads_up_payload, day)
        line = week_line(plan(), owed) if owed and card else None
        message = heads_up_v2(card, day, evening, line, "This week" if today.weekday() == 6 else "Last week")
        if message:
            counts["morning"] += _send_all(owner, subs, message, "evening" if evening else "morning", "today")
            store.mark_push(owner, daily=today.isoformat(), **({"weekly": owed} if line else {}))
            daily_free = False
            owed = None if line else owed
    if owed and daily_free and not quiet_now(local):
        sunday_evening = today.weekday() == 6 and local.hour < QUIET_FROM
        monday_morning = today.weekday() == 0 and local.hour < WEEKLY_LATE_UNTIL
        # On Sunday, someone told about Monday at 8pm gets the summary with that.
        waits = (today.weekday() == 6 and kinds["today"] and first.get("heads_up") in (None, "evening")
                 and local.hour < HEADS_UP_HOUR["evening"])
        if (sunday_evening or monday_morning) and not waits:
            store.mark_push(owner, weekly=owed)
            message = weekly_push_message(plan(), owed)
            if message:
                counts["weekly"] = counts.get("weekly", 0) + _send_all(owner, subs, message, "weekly", "weekly")
                store.mark_push(owner, daily=today.isoformat())
    if kinds["plan"] and not quiet_now(local):
        counts["run"] += _check_run(owner, user_token, local, now, v2=True)


def _latest_run(user_token: str) -> dict[str, Any] | None:
    found = _as_person(user_token, server_mod._call, lambda c: c.get_activities(0, 3))
    for activity in found or []:
        key = str(((activity.get("activityType") or {}).get("typeKey")) or "")
        if "running" in key:
            return activity
    return None


# The polling pass and Garmin's push can look for the same run at once: one at a time.
_RUN_LOCK = threading.Lock()


def _check_run(owner: str, user_token: str, local: datetime, now: float, v2: bool = False) -> int:
    """Tell someone's phones about their newest run, once. Returns the phones it reached."""
    with _RUN_LOCK:
        subs = [s for s in store.push_subs() if s["owner"] == owner]
        latest = _latest_run(user_token) if subs else None
        if not latest or str(latest.get("activityId")) == (subs[0].get("last_run") or ""):
            return 0
        first_look = subs[0].get("last_run") is None
        store.mark_push(owner, run=str(latest.get("activityId")))
    # A run Daash hasn't seen (Dec 17): today's stored activity list was read before it synced,
    # so the plan below, Today and Plan would keep its session as "next" for up to 15 minutes.
    garmin_cache.forget_recent(user_token)
    started = str(latest.get("startTimeGMT") or latest.get("startTimeLocal") or "")
    try:
        age = now - datetime.fromisoformat(started.replace(" ", "T")).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        age = RUN_FRESH_SECONDS + 1
    official_read = store.official_only(user_token) or not store.has_connect(user_token)
    held = official_read and local.date().isoformat() < OFFICIAL_RUN_PUSH_FROM
    if first_look or age > RUN_FRESH_SECONDS or held:
        return 0
    if v2:
        # How the run counted against the plan, from the plan itself; a run it
        # didn't count for gets its verdict as before.
        message = plan_change_message(_as_person(user_token, server_mod.get_plan), latest["activityId"], local.date())
        if message:
            return _send_all(owner, subs, message, "run", "plan")
    message = run_message(_as_person(user_token, app_routes.run_payload, int(latest["activityId"])))
    if message and v2:
        message["url"] = message["url"].replace("from=push_run", "from=push_plan")
    return _send_all(owner, subs, message, "run", "plan" if v2 else None) if message else 0


def run_arrived(garmin_user_id: str, now: float | None = None) -> int:
    """Garmin's official API pushed a new activity: tell their phones now, not at the next pass.

    Only once Garmin's notice period is over (OFFICIAL_RUN_PUSH_FROM): the push
    itself is Garmin's API data, so nothing acts on it before then.
    """
    now = now or time.time()
    link = store.official_link_for_garmin_user(garmin_user_id)
    if link is None:
        return 0
    owner = store.push_owner(link.user_token)
    subs = [s for s in store.push_subs() if s["owner"] == owner]
    if not subs:
        return 0
    local = _local_now(subs[0].get("tz"), now)
    if local.date().isoformat() < OFFICIAL_RUN_PUSH_FROM:
        return 0
    user_token = store.token_for_owner(owner) or link.user_token
    try:
        return _check_run(owner, user_token, local, now)
    except Exception as exc:  # noqa: BLE001 - the next pass tries again
        log.info("Run notification on Garmin's push skipped (%s)", type(exc).__name__)
        return 0


def notify_once(now: float | None = None, spacing: float = NOTIFY_SPACING) -> dict[str, int]:
    """One pass over the phones with notifications on. Returns counts."""
    now = now or time.time()
    counts = {"morning": 0, "run": 0, "weekly": 0}
    by_owner: dict[str, list[dict[str, Any]]] = {}
    for sub in store.push_subs():
        by_owner.setdefault(sub["owner"], []).append(sub)
    for owner, subs in by_owner.items():
        user_token = store.token_for_owner(owner)
        if user_token is None:
            continue
        local = _local_now(subs[0].get("tz"), now)
        if pwa_on(owner):
            try:
                _notify_v2(owner, subs, user_token, local, now, counts)
            except Exception as exc:  # noqa: BLE001 - one person's reads never stop the others
                log.info("Notification pass (v2) skipped someone (%s)", type(exc).__name__)
            if spacing:
                time.sleep(spacing)
            continue
        try:
            due = _heads_up_due(subs[0].get("heads_up"), local)
            # last_morning holds the session day already told about, so changing
            # the time never tells anyone about the same day twice.
            if due and subs[0].get("last_morning") != due[0]:
                day, evening = due
                message = heads_up_message(_as_person(user_token, app_routes.heads_up_payload, day), day, evening)
                # Marked once read: a read that fails is tried again next pass.
                store.mark_push(owner, morning=day)
                if message:
                    counts["morning"] += _send_all(owner, subs, message, "evening" if evening else "morning")
            if RUN_HOURS[0] <= local.hour < RUN_HOURS[1]:
                counts["run"] += _check_run(owner, user_token, local, now)
        except Exception as exc:  # noqa: BLE001 - one person's reads never stop the others
            log.info("Notification pass skipped someone (%s)", type(exc).__name__)
        if spacing:
            time.sleep(spacing)
    return counts


# -- sign-ups on Garmin's page, watched (Nov 12) ----------------------------------
GUARD_EVERY = 60


def _signups_paused(why: str, failures: list[dict[str, Any]]) -> None:
    """Garmin's page stopped letting new people through: say so, at once, where Bart reads it."""
    when = lambda t: datetime.fromtimestamp(t, ZoneInfo("Europe/London")).strftime("%d %b %H:%M")  # noqa: E731
    lines = "\n".join(f"- {when(f['at'])}: {f['why']}" for f in failures[-signup_guard.STREAK:])
    analytics.capture("official_signups_auto_paused", "daash-server", {
        "failures": len(failures), "last_why": why, "switch": OFFICIAL_SIGNUPS_SWITCH})
    support_mail.send_alert(
        "Daash: sign-ups on Garmin's page switched off",
        f"The last {signup_guard.STREAK} new sign-ups sent to Garmin's page didn't connect:\n\n{lines}\n\n"
        "New sign-ups get the password form again from now on, as with "
        "GARMIN_OFFICIAL_SIGNUPS=paused. Accounts already linked to Garmin keep working.\n\n"
        "To try Garmin's page again, set GARMIN_OFFICIAL_SIGNUPS to a new value starting "
        "\"open\" (for example open-YYYY-MM-DD) in deploy-hosted.yml and deploy.\n")


def guard_pass() -> None:
    try:
        if OFFICIAL_SIGNUPS_OPEN:
            signup_guard.sweep(OFFICIAL_SIGNUPS_SWITCH)
    except Exception:  # noqa: BLE001
        log.exception("sign-up guard pass failed")


def _guard_forever() -> None:
    while True:
        guard_pass()
        time.sleep(GUARD_EVERY)


def notify_pass() -> None:
    try:
        counts = notify_once()
        if counts["morning"] or counts["run"]:
            log.info("Notifications: %(morning)d morning, %(run)d after a run", counts)
    except Exception:  # noqa: BLE001
        log.exception("Notification pass failed")


def _notify_forever() -> None:
    while True:
        notify_pass()
        time.sleep(NOTIFY_EVERY)


# The hourly test sign-in, run by the server on its own clock. It ran from
# GitHub's scheduler at first, which on the night of Oct 13 started it three
# times in nine hours, so the alert for checks going quiet woke Bart up while
# sign-in was fine. It signs in as an account that doesn't exist, through the
# proxy like anyone connecting, and passes when Garmin answers that the email
# and password are wrong: the last step of a sign-in, so everything before it
# works. Dec 25: or when Garmin takes the details and shows its form again, the
# page that lets real people in, even if the last step then wants a CAPTCHA:
# that alone had the alert saying sign-in was down while everyone got in.
# Reported as sign_in_check, which the connection alert reads. Only
# where reports go somewhere: a copy run for one person has no one to tell.
SIGNIN_CHECK_EVERY = 3600
# After a restart, long enough for a deploy's own checks to finish first.
SIGNIN_CHECK_FIRST = 600
# A failure is checked again this soon, once. Garmin's throttling of a check
# has cleared within minutes (Oct 13: failed 11:43, passed 11:51), so a second
# failure means sign-in is really down, and the alert emails on two in a row.
SIGNIN_CHECK_RECHECK = 900
_ADDRESS_REASONS = ("rate_limited", "blocked_by_garmin", "proxy_failed", "other")


def signin_check_once(email: str | None = None) -> dict[str, Any]:
    """One test sign-in, from up to three addresses. Reports and returns it."""
    email = email or f"daash-check-{secrets.token_hex(4)}@example.com"
    began = time.monotonic()
    reasons: list[str] = []
    traces: list[dict[str, Any]] = []
    for _ in range(3):
        with login_egress(login_proxy()) as trace:
            traces.append(trace)
            try:
                client = build_client(
                    prompt_mfa=lambda: (_ for _ in ()).throw(RuntimeError("no code")),
                    email=email,
                    password=secrets.token_urlsafe(12),
                )
                client.return_on_mfa = True
                client.login()
                reason = "signed in"
            except Exception as exc:  # noqa: BLE001 - every failure is a result here
                reason = _attempt_reason(exc, trace)
        reasons.append(reason)
        # Only an answer about the address is worth another address.
        if reason not in _ADDRESS_REASONS:
            break
    result = {
        "ok": "bad_credentials" in reasons or "not_accepted" in reasons,
        "kind": "unknown_account",
        "reasons": reasons,
        "tries": len(reasons),
        "seconds": round(time.monotonic() - began, 1),
        "code": "live",
        "source": "server",
        **_traced(traces),
    }
    analytics.capture("sign_in_check", None, result)
    if not result["ok"]:
        log.warning("Test sign-in failed: %s", ", ".join(reasons))
    return result


def _traced(traces: list[dict[str, Any]]) -> dict[str, Any]:
    """A sign-in's attempts as event properties: per address, each method's
    outcome and seconds ("widget:429:4.1 portal:refused:0.0"), and how long
    the library waited on purpose. Method names and timings, nothing typed."""
    if not traces:
        return {}
    return {
        "steps": [" ".join(t["steps"]) for t in traces],
        "waited_s": [round(t["waited"], 1) for t in traces],
    }


def _signin_check_wait(ok: bool, rechecking: bool) -> int:
    """Seconds to the next test sign-in: soon after a failure, but only once,
    so a long outage means two checks an hour against Garmin, not four."""
    return SIGNIN_CHECK_RECHECK if not ok and not rechecking else SIGNIN_CHECK_EVERY


def _signin_check_forever() -> None:
    time.sleep(SIGNIN_CHECK_FIRST)
    rechecking = False
    while True:
        ok = True  # a check that couldn't run has nothing to confirm
        try:
            ok = signin_check_once()["ok"]
        except Exception:  # noqa: BLE001
            log.exception("Test sign-in could not run")
        wait = _signin_check_wait(ok, rechecking)
        rechecking = wait == SIGNIN_CHECK_RECHECK
        time.sleep(wait)


def _sweep_pending() -> None:
    cutoff = time.time() - _PENDING_TTL
    for key, value in list(_PENDING.items()):
        if value["started"] < cutoff:
            _PENDING.pop(key, None)


def _client_address(request: Request) -> str:
    """Best guess at who is asking, for throttling only.

    Behind Fly the real address arrives in Fly-Client-IP; the socket address is
    the edge. Neither is trustworthy enough for a security decision, which is
    why the invite code carries that weight and this only paces attempts.
    """
    forwarded = request.headers.get("fly-client-ip") or request.headers.get(
        "x-forwarded-for", ""
    )
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _too_many_attempts(address: str) -> bool:
    """Record a sign-in attempt; True once an address has had too many."""
    now = time.time()
    recent = [t for t in _ATTEMPTS.get(address, []) if t > now - _ATTEMPT_WINDOW]
    recent.append(now)
    _ATTEMPTS[address] = recent
    if len(_ATTEMPTS) > 5000:  # Bound the dict; oldest addresses go first.
        for key in sorted(_ATTEMPTS, key=lambda k: _ATTEMPTS[k][-1])[:1000]:
            _ATTEMPTS.pop(key, None)
    return len(recent) > _ATTEMPT_LIMIT


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------

# The same look as daash.run: its colours, its type, its wordmark, light only.
# This is the page that asks for a Garmin password, so it has to look like the
# site that sent people here. No web fonts and no outside requests: a sign-in
# page loads nothing it does not need.
# The wordmark's five letters in the site's own Inter Tight at 900, inline:
# the page loads nothing from anywhere else, and without them most computers
# drew "Daash" in their system font, heavier and wider than on daash.run.
# Italic is the browser's slant, as on the site, which loads it upright.
_WORDMARK_FONT = (
    "data:font/woff2;base64,"
    "d09GMgABAAAAAAN0AA8AAAAABewAAAMZAAEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAGhYbgQocKgZgP1NUQVREAEwRCAqDTIMiATYCJAMUCwwABCAFgR4HIBuvBFFUT+ZB/DyMHRwBUuyVQTNdWb3MCQXPU135fnX1LKlA4g3CxDrpmE0D/PcWTOkRiEpVnf+bcW3RiRkEvAHnxElFY2EvwowCiT5wLz/TIz0APOdmQecOaTqjgt5+IwjgCAAoBEEjCGBPpHSqsrpBC5wHdB0xCGc0wP8IIP17DhuELSCAoFHYItiiiKWBdMUMNPC2hGgVBoIr2yQxDiOMFkv4egBAmxgzMMHM0LeBdWmOmrQXqM0AkOA81qx5w+aco5LhNudq3cHWqhYBAqA7mQ+AUI7I9UDAkwIiqdG9+4wQV/hl87j4I2hcCYD4GTMAA0FJAAACgAIMwLPpKZgmF9hji0JRSVf6MDw8+tG9ra1vKQEAAAT5HxdAMAGwByzAUuApAKABAIVCEG8d7eYT5+JoOM23WmXqkyf24/LdM6Y8fTturOP4rvPUQqZa0be2Wu+Kp7ef9yjUUSoc5j/GEe0o9ucePWq9vpAVJ7CPPHHrAFMe99fROGkHZ4d2NKN9NN5xW9oz5XRVy5I/RdzaL3gfbOW09bFzssrUVq220/nf+m7WmjZzBm+oanpo/YZmh7ZWj5zWZs3nhsdONvz29UTD+kd9H8O0AhMz3frvqG6/eHCHoqmDm61IbGV2tAzxiA7VCWXJmfk1acOHWHoO2/+69+7Rp3Nmdq+e0bB2zCbb4E4NRkfk/ktuEpVendHhb8Hc3cM/bzkTlFKaypvhI5ZhmlbPMarf4TETRh3q3+XU+GvLRjRv1qlhWp34mEZUbvs1JL1NfkFmTWSE3/7vH2IG7Vk+Ycz8Q786rSf0XhfNaJtbkVsTFV4w2fvygvfumDFywtbPLbb88r4GAGAMAhhiaeE5sLizS+FfW8MWgEf9XMoBvqgdY/Hvp9nPfABYUAAIPMncPGAgBZ4goDc19OpfUkevwn+KRnoGgQQwyaEAEHBnoREGou0QvEFZhTPePHHFkUjOD3tSOX8cyX83AHuqqcsgRtCTYYRqQV9604cRNKMnvRnJALoyjNb0LEblct+d/tQVoK5QX6oZgxnYDcIAYrWHWQAAAAA="
)

_STYLE = """
@font-face { font-family:"Daash Wordmark"; font-weight:900; font-style:normal;
  src:url(""" + _WORDMARK_FONT + """) format("woff2"); }
:root { color-scheme: light; --ground:#F8F9FA; --surface:#fff; --ink:#1C212B;
  --muted:#6A7180; --line:#E2E4E9; --accent:#E63023; --accent-ink:#B8261C; }
* { box-sizing:border-box }
body { margin:0; background:var(--ground); color:var(--ink); font:16px/1.6
  Inter, ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
  -webkit-font-smoothing:antialiased; }
.top { border-bottom:1px solid var(--line); background:var(--surface) }
.top div { max-width:480px; margin:0 auto; padding:14px 20px; display:flex; align-items:center;
  justify-content:space-between }
.langs { font-size:13px; color:var(--muted) }
.langs a { color:var(--muted) }
.langs strong { font-weight:600; color:var(--ink) }
html[lang=ko] body { font-family: Inter, ui-sans-serif, system-ui, -apple-system, "Apple SD Gothic Neo",
  "Malgun Gothic", "Noto Sans KR", "Segoe UI", sans-serif; word-break:keep-all; overflow-wrap:break-word }
.logo { font:italic 900 22px/1 "Daash Wordmark", "Inter Tight", Inter, ui-sans-serif, system-ui,
  -apple-system, sans-serif; color:var(--accent); text-decoration:none;
  letter-spacing:-0.02em }
.wrap { max-width:480px; margin:0 auto; padding:36px 20px 64px; }
.card { background:var(--surface); border:1px solid var(--line); border-radius:16px;
  padding:28px 24px; box-shadow:0 1px 2px rgba(16,24,40,0.04) }
h1 { font:600 1.75rem/1.15 "Inter Tight", Inter, ui-sans-serif, system-ui,
  -apple-system, sans-serif; letter-spacing:-0.025em; margin:0 0 10px }
h2 { font-size:1.15rem; margin:28px 0 8px }
p { margin:0 0 14px; color:var(--muted) }
p strong { color:var(--ink) }
.secure { display:flex; gap:10px; align-items:flex-start; background:var(--ground);
  border:1px solid var(--line); border-radius:10px; padding:10px 12px;
  font-size:0.92rem; color:var(--ink); margin:14px 0 6px }
.secure svg { flex:none; margin-top:3px; color:#16A34A }
label { display:block; font-weight:600; font-size:0.92rem; color:var(--ink); margin:18px 0 6px }
input { width:100%; padding:12px 14px; font-size:1rem; border:1px solid var(--line);
  border-radius:10px; background:var(--surface); color:var(--ink) }
input:focus { outline:none; border-color:var(--accent); box-shadow:0 0 0 3px rgba(230,48,35,0.15) }
.pw { position:relative } .pw input { padding-right:52px }
.pw button.eye { position:absolute; top:50%; right:6px; transform:translateY(-50%); margin:0; width:42px; height:42px;
  padding:0; display:grid; place-items:center; border-radius:8px; background:none; color:var(--muted) }
.pw button.eye:hover { background:var(--ground); color:var(--ink) }
.pw button.eye:focus-visible { outline:2px solid var(--accent); outline-offset:1px }
.pw button.eye .off, .pw button.eye[aria-pressed=true] .on { display:none }
.pw button.eye[aria-pressed=true] .off { display:inline }
button { margin-top:22px; width:100%; padding:13px; font-size:1rem; font-weight:600;
  border:0; border-radius:999px; background:var(--accent); color:#fff; cursor:pointer }
button:hover { background:var(--accent-ink) }
button.busy, button.busy:hover { background:var(--accent-ink); cursor:progress }
.spin { display:inline-block; width:1em; height:1em; margin-right:9px; vertical-align:-2px;
  border:2px solid rgba(255,255,255,0.45); border-top-color:#fff; border-radius:50%;
  animation:spin 0.8s linear infinite }
@keyframes spin { to { transform:rotate(360deg) } }
@media (prefers-reduced-motion: reduce) { .spin { animation-duration:2.4s } }
.wait { margin:12px 0 0; font-size:0.9rem; text-align:center }
.fine { margin:10px 0 0; font-size:0.8rem; text-align:center }
a.button { display:block; margin-top:22px; padding:13px; font-size:1rem; font-weight:600; text-align:center;
  border-radius:999px; background:var(--accent); color:#fff; text-decoration:none }
a.button:hover { background:var(--accent-ink) }
.steps { margin:14px 0 0; padding-left:22px; line-height:1.55 } .steps li { margin:6px 0 }
.instead { margin-top:18px; padding:16px; border:1px solid var(--line, #E6E8EC); border-radius:14px; font-size:.95rem; line-height:1.5 }
.instead a.button { margin-top:14px }
.code { letter-spacing:0.3em; font:600 1.4rem ui-monospace, SFMono-Regular, Menlo, monospace; text-align:center }
button.secondary { background:var(--surface); color:var(--ink);
  border:1px solid var(--line); margin-top:10px }
button.secondary:hover { background:var(--ground) }
.err { border:1px solid #F5C2BE; border-left:3px solid var(--accent); background:#FEF3F2;
  padding:12px 14px; border-radius:10px; color:var(--ink); margin:16px 0 }
code, .url { font-family:ui-monospace, SFMono-Regular, Menlo, monospace; font-size:0.85rem;
  background:var(--ground); border:1px solid var(--line); border-radius:10px;
  padding:12px; display:block; word-break:break-all; color:var(--ink) }
.note { font-size:0.9rem }
.hint { margin:6px 0 0 }
.forgot { margin:8px 0 0; text-align:right } .social { margin:14px 0 0 }
.reset-cta { display:block; margin:0 } .err .reset-cta a.button { margin-top:12px }
.foot { text-align:center; margin-top:18px; font-size:0.85rem }
a { color:var(--ink); text-decoration:underline; text-decoration-color:var(--line);
  text-underline-offset:3px }
a:hover { text-decoration-color:var(--ink) }
"""

_LOCK = (
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>'
)
_TICK = (
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<polyline points="20 6 9 17 4 12"/></svg>'
)


# A slip in the domain still looks like an email address, so the browser's
# own check passes it: Tom's first try on Oct 13 was "...@gmail.con", and
# Garmin can only say "wrong email or password". Near a common provider, or
# with a mistyped ".com", the form offers the likely address. It never blocks
# sending: a real address can look unusual. A link, not a button: the busy
# script below takes the form's first button to be the one that submits.
# Nov 14: most failed sign-ins are a mistyped password, and a few of those go on
# to Garmin's 30-minute lock. The password can be shown while it's typed, and
# a note says when Caps Lock is on. Nothing else about the sign-in changes.
_EYE = ('<svg class=on width=20 height=20 viewBox="0 0 24 24" fill=none stroke=currentColor stroke-width=2 '
        'stroke-linecap=round stroke-linejoin=round aria-hidden=true><path d="M2.06 12.35a1 1 0 0 1 0-.7 10.75 10.75 0 0 1 '
        '19.88 0 1 1 0 0 1 0 .7 10.75 10.75 0 0 1-19.88 0"/><circle cx=12 cy=12 r=3 /></svg>'
        '<svg class=off width=20 height=20 viewBox="0 0 24 24" fill=none stroke=currentColor stroke-width=2 '
        'stroke-linecap=round stroke-linejoin=round aria-hidden=true><path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 '
        '13.16 0 0 1-1.67 2.68"/><path d="M6.61 6.61A13.53 13.53 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61"/>'
        '<path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/><line x1=2 y1=2 x2=22 y2=22 /></svg>')
_PASSWORD_SCRIPT = """<script>
(function () {
  var input = document.getElementById("password"), eye = document.getElementById("show-password"),
      caps = document.getElementById("caps-hint"), flow = document.querySelector("input[name=flow]");
  // Which of the form's helpers get used (Nov 14): the word only, and the
  // request it belongs to, so it can be told which app the person came from.
  function tap(what, a, extra) {
    try {
      var said = {what: what, flow: flow ? flow.value : ""};
      if (extra) for (var k in extra) said[k] = extra[k];
      if (a && a.getAttribute("data-placement")) {
        said.placement = a.getAttribute("data-placement");
        said.failures = a.getAttribute("data-failures") || "0";
      }
      navigator.sendBeacon("/connect/tap", new URLSearchParams(said));
    } catch (e) {}
  }
  document.querySelectorAll("a[data-tap]").forEach(function (a) {
    a.addEventListener("click", function () { tap(a.getAttribute("data-tap"), a); });
  });
  // Nov 16: an in-app browser can open Garmin's reset in this same view, and
  // coming back can reload the form. The email is kept for this tab (never
  // the password) and put back if the box is empty.
  var email = document.getElementById("email");
  if (email) {
    try {
      if (!email.value && sessionStorage.getItem("daash-garmin-email")) email.value = sessionStorage.getItem("daash-garmin-email");
      email.addEventListener("input", function () { sessionStorage.setItem("daash-garmin-email", email.value); });
    } catch (e) {}
  }
  // Dec 11: in Korea 31% of sign-in attempts were a wrong password, against 16-26% elsewhere,
  // and the keyboard line after a failure didn't move it. A keyboard left on another language
  // types letters Garmin's ASCII password can't match, so it's said while typing. Only whether
  // a field holds a non-ASCII character is looked at, and only "email" or "password" is sent:
  // never what's in either field.
  var ime = document.getElementById("ime-hint"), imeSent = {};
  function imeCheck() {
    if (!ime) return;
    var odd = null;
    function wide(v) {
      for (var i = 0; i < v.length; i++) if (v.charCodeAt(i) > 127) return true;
      return false;
    }
    [["email", email], ["password", input]].forEach(function (f) {
      if (f[1] && wide(f[1].value)) {
        odd = odd || f[0];
        if (!imeSent[f[0]]) { imeSent[f[0]] = true; tap("ime_warning", null, {field: f[0]}); }
      }
    });
    ime.hidden = !odd;
  }
  if (email) email.addEventListener("input", imeCheck);
  if (input) input.addEventListener("input", imeCheck);
  // The Apple/Google note after a wrong password: counted once when it's on the page.
  if (document.getElementById("social-note")) tap("social_note_seen");
  if (!input || !eye) return;
  function shown(on) {
    input.type = on ? "text" : "password";
    eye.setAttribute("aria-pressed", on ? "true" : "false");
    eye.setAttribute("aria-label", (on ? eye.getAttribute("data-hide") : eye.getAttribute("data-show")) || (on ? "Hide password" : "Show password"));
  }
  eye.addEventListener("click", function () {
    shown(input.type === "password");
    tap(input.type === "text" ? "show_password" : "hide_password");
    input.focus();
  });
  // Hidden again before it's sent, so the browser never keeps it as plain text
  // and password managers see a password field as before.
  if (input.form) input.form.addEventListener("submit", function () { shown(false); });
  function capsCheck(e) {
    if (caps && e.getModifierState) caps.hidden = !e.getModifierState("CapsLock");
  }
  input.addEventListener("keydown", capsCheck);
  input.addEventListener("keyup", capsCheck);
  input.addEventListener("blur", function () { if (caps) caps.hidden = true; });
})();
</script>"""
_EMAIL_HINT_SCRIPT = """<script>
(function () {
  var input = document.getElementById("email"), hint = document.getElementById("email-hint");
  if (!input || !hint) return;
  // Suggested when an address is a letter or two away from one of these. Only
  // longer names: short ones (live.com, me.com) sit too close to real domains.
  var known = ["gmail.com", "googlemail.com", "hotmail.com", "hotmail.co.uk", "outlook.com",
    "icloud.com", "yahoo.com", "yahoo.co.uk", "live.co.uk", "btinternet.com",
    "protonmail.com", "naver.com", "daum.net", "hanmail.net", "kakao.com"];
  // Real providers a letter away from those, never "corrected".
  var fine = ["email.com", "mail.com", "ymail.com", "gmx.com", "gmx.co.uk", "mac.com", "me.com",
    "live.com", "aol.com", "msn.com", "sky.com", "proton.me", "hey.com", "fastmail.com",
    "rocketmail.com", "yahoo.co.in", "hotmail.co.za", "outlook.ie"];
  var endings = {con: "com", cmo: "com", cim: "com", vom: "com", xom: "com", comm: "com",
    coom: "com", ocm: "com"};
  function distance(a, b) {
    var prev = [], cur, i, j;
    for (j = 0; j <= b.length; j++) prev.push(j);
    for (i = 1; i <= a.length; i++) {
      cur = [i];
      for (j = 1; j <= b.length; j++) {
        cur.push(Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1)));
      }
      prev = cur;
    }
    return prev[b.length];
  }
  function likely(domain) {
    if (known.indexOf(domain) >= 0 || fine.indexOf(domain) >= 0) return null;
    var best = null, closest = 3;
    known.forEach(function (k) {
      var d = distance(domain, k);
      if (d > 0 && d <= (k.length > 8 ? 2 : 1) && d < closest) { best = k; closest = d; }
    });
    if (best) return best;
    var parts = domain.split("."), last = parts[parts.length - 1];
    if (parts.length > 1 && endings[last]) {
      parts[parts.length - 1] = endings[last];
      return parts.join(".");
    }
    return null;
  }
  function check() {
    var value = input.value.trim(), at = value.lastIndexOf("@");
    var fix = at > 0 ? likely(value.slice(at + 1).toLowerCase()) : null;
    if (!fix) { hint.hidden = true; return; }
    var address = value.slice(0, at + 1) + fix;
    hint.textContent = hint.getAttribute("data-prefix") || "Did you mean ";
    var a = document.createElement("a");
    a.href = "#";
    a.textContent = address;
    a.addEventListener("click", function (e) {
      e.preventDefault();
      input.value = address;
      hint.hidden = true;
      input.focus();
    });
    hint.appendChild(a);
    hint.appendChild(document.createTextNode(hint.getAttribute("data-suffix") || "?"));
    hint.hidden = false;
  }
  input.addEventListener("blur", check);
  input.addEventListener("input", function () { if (!hint.hidden) check(); });
  // Back after a failed try, the email is filled in and the cursor is in the password.
  if (input.value) check();
})();
</script>"""


# A sign-in takes Garmin ten seconds or more, and a button that looks idle for
# that long gets pressed again, each press another login Garmin counts against
# its rate limit. A form marked data-wait says it's working after the first
# press and ignores the rest; coming back with the back button resets it.
_BUSY_SCRIPT = """<script>
document.querySelectorAll("form[data-wait]").forEach(function (f) {
  var b = f.querySelector("button:not([type=button])"), label = b ? b.innerHTML : "";
  f.addEventListener("submit", function (e) {
    if (f.dataset.sent) { e.preventDefault(); return; }
    f.dataset.sent = "1";
    if (b) {
      b.classList.add("busy");
      b.setAttribute("aria-disabled", "true");
      b.innerHTML = '<span class=spin aria-hidden=true></span>' + f.dataset.wait;
    }
    var n = f.querySelector(".wait");
    if (n) {
      n.hidden = false;
      // A long wait reads as a hang; say it isn't one before anyone reloads.
      if (n.dataset.later) setTimeout(function () {
        if (f.dataset.sent) n.textContent = n.dataset.later;
      }, 20000);
    }
  });
  window.addEventListener("pageshow", function (e) {
    if (!e.persisted) return;
    delete f.dataset.sent;
    if (b) { b.classList.remove("busy"); b.removeAttribute("aria-disabled"); b.innerHTML = label; }
    var n = f.querySelector(".wait");
    if (n) n.hidden = true;
  });
});
</script>"""


def page(title: str, body: str, status: int = 200, noindex: bool = False) -> HTMLResponse:
    response = HTMLResponse(
        f"<!doctype html><html lang={i18n.current()}><head><meta charset=utf-8>"
        f'{"<meta name=robots content=\"noindex, nofollow\">" if noindex else ""}'
        f'<meta name=viewport content="width=device-width,initial-scale=1">'
        f'<meta name=theme-color content="#ffffff">'
        f"<title>{title} · Daash</title><style>{_STYLE}</style></head>"
        f'<body><header class=top><div><a class=logo href="https://daash.run/">Daash</a>{i18n.switch()}</div></header>'
        f"<main class=wrap><div class=card>{body}</div></main>{_BUSY_SCRIPT}</body></html>",
        status_code=status,
    )
    if i18n.remembering():
        # They chose a language with ?lang=: the next pages of the sign-in keep it.
        response.set_cookie(i18n.COOKIE, i18n.current(), max_age=i18n.COOKIE_AGE, secure=True, samesite="lax")
    return response


@mcp.custom_route("/", methods=["GET"])
async def index(request: Request) -> Response:
    if OAUTH_ENABLED:
        # There is no link to collect here. The connector is added in Claude,
        # which brings the person back to sign in with the request attached.
        return page(
            "Garmin for Claude",
            f"""
            <h1>Connect Garmin to Claude</h1>
            <p>Add this address in Claude &rarr; Settings &rarr; Connectors &rarr;
            Add custom connector. Claude will bring you back to Daash to sign in,
            once.</p>
            <div class=url>{base_url(request)}/mcp</div>
            <p class=note style="margin-top:16px">The usual page is Daash&rsquo;s.
            You type your Garmin email and password there. They are sent to
            Garmin, and the password is dropped: never written to disk, never
            kept. What is stored is Garmin&rsquo;s access token and refresh
            token, encrypted. When Garmin&rsquo;s own page is offered instead,
            you approve Daash there and Daash never sees the password.</p>
            <p class=note style="margin-top:20px"><a href="{PRIVACY_URL}"
            target=_blank rel=noopener>Privacy</a></p>
            """,
        )
    return page(
        "Garmin for Claude",
        f"""
        <h1>Connect Garmin to Claude</h1>
        <p>Sign in once and you'll get a private link to paste into Claude's
        connector settings. No install, and it works on the web and mobile apps
        as well as the desktop one.</p>
        <p class=note>You type your Garmin email and password on Daash&rsquo;s
        page. They are sent to Garmin, and the password is dropped: never
        written to disk, never kept. What is stored is Garmin&rsquo;s access
        token and refresh token, encrypted.</p>
        <form method=get action=/connect><button>Get started</button></form>
        <p class=note style="margin-top:20px"><a href="{PRIVACY_URL}"
        target=_blank rel=noopener>Privacy</a></p>
        """,
    )


@mcp.custom_route("/friends", methods=["GET"])
async def friends_page(request: Request) -> Response:
    """The address that always signs in with a Garmin password, for people sent here by hand.

    Garmin's own sign-in only shares what syncs from the moment of connecting,
    so a friend who wants their history uses this one. Linked from nowhere,
    kept out of search engines, and not counted in analytics: it is for whoever
    is handed the link.
    """
    if not OAUTH_ENABLED:
        return Response("Not found", status_code=404, media_type="text/plain")
    response = page(
        "Daash for friends",
        f"""
        <h1>Daash for friends</h1>
        <p>This connects Daash to your Garmin with your Garmin email and password, so
        Claude or ChatGPT can read your whole history, not only what syncs from today.</p>
        <p>Add this address as a custom connector:</p>
        <div class=url>{base_url(request)}{oauth.PASSWORD_PATH}</div>
        <ol class=steps>
          <li><strong>Claude:</strong> Settings &rarr; Connectors &rarr; Add custom connector.</li>
          <li><strong>ChatGPT:</strong> Settings &rarr; Apps, and add it as a custom app
          (turn on developer mode in the advanced settings if you don&rsquo;t see that).</li>
          <li>It brings you back to Daash&rsquo;s page to type your Garmin email and
          password, once. Use the same Garmin email you always do. That page is
          Daash&rsquo;s, not Garmin&rsquo;s.</li>
        </ol>
        <p class=note>Already added Daash another way? Add this as a new connector and
        remove the old one. Signing in with the same Garmin email keeps your account.</p>
        <p class=note>Your Garmin password is typed on Daash&rsquo;s page, sent to Garmin, and never stored.
        <a href="{PRIVACY_URL}" target=_blank rel=noopener>What is stored</a></p>
        """,
        noindex=True,
    )
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Cache-Control"] = "no-store"
    return response


def _connect_url(flow: str) -> str:
    """The sign-in form, still attached to Claude's pending request if there was one.

    A "Try again" that dropped the flow sent people back to the form as if
    they had arrived on their own, and a sign-in without a flow ends in the
    wrong place. Every retry link goes through here.
    """
    return f"/connect?flow={quote(flow, safe='')}" if flow else "/connect"


def _try_again(flow: str) -> str:
    # A button, not a small link (Nov 14): after a failure it is the one next
    # step, and it stays on the same request from Claude or ChatGPT, so nobody
    # has to go back to the app and start over.
    return f'<a class=button href="{_connect_url(flow)}">{T("Try again")}</a>'


def _app_words(flow: str) -> str:
    """The app this sign-in came from, by name, for "go back to ..."."""
    app = oauth.app_once_for(flow) if OAUTH_ENABLED and flow else None
    return app if app in ("Claude", "ChatGPT", "Gemini", "Grok", "Gemini CLI") else "Claude or ChatGPT"


# Where "Start sign-in again" goes after the Daash app's own sign-in timed out (Dec 20). The web
# app opens on its sign-in screen; the phone app's sign-in runs in a browser sheet, which closes
# on its own scheme and hands the app an error, so the app is back on its Sign in screen.
APP_SIGNIN_AGAIN = "/app/"
NATIVE_SIGNIN_AGAIN = f"{oauth.NATIVE_CALLBACK}?error=request_expired"


def _app_request_expired(flow: str, status: int) -> Response:
    """The Daash app's own sign-in ran out (Dec 20). Before, it fell back to "go back to Claude or
    ChatGPT", which made no sense to someone who came from daash.run's Open app: say it timed
    out, and give the one button that starts a fresh sign-in in the app they came from."""
    native = OAUTH_ENABLED and oauth.native_once(flow)
    target = NATIVE_SIGNIN_AGAIN if native else APP_SIGNIN_AGAIN
    then = (T("It takes you back to the Daash app, where you can sign in again.") if native
            else T("It opens the Daash app&rsquo;s sign-in. It only takes a minute."))
    return page(
        T("Start sign-in again"),
        f"""<h1>{T("This sign-in timed out")}</h1>
        <div class=err>{T("The sign-in waited too long and has closed. Nothing is wrong with your Garmin account.")}</div>
        <p><a class=button id=signin-again href="{html.escape(target, quote=True)}">{T("Start sign-in again")}</a></p>
        <p class=note>{then}</p>""",
        status,
    )


def _request_expired(flow: str, status: int = 400) -> Response:
    """The request from the app ran out: say which app, and the one thing to do there."""
    if OAUTH_ENABLED and flow and oauth.app_once_for(flow) == "Daash app":
        return _app_request_expired(flow, status)
    app = _app_words(flow)
    shown = html.escape(app)
    return page(
        T("Start again from {app}", app=app),
        f"""<h1>{T("This sign-in timed out")}</h1>
        <div class=err>{T("The request from {app} waited too long and has closed. Nothing is wrong with your Garmin account.", app=shown)}</div>
        <p>{T("Go back to {app} and press <strong>Connect</strong> on Daash again. It opens a fresh sign-in, and it only takes a minute.", app=shown)}</p>""",
        status,
    )


def _fallback_ok(flow: str) -> bool:
    """Whether a refused password sign-in can be offered Garmin's own page instead."""
    return (bool(flow) and OAUTH_ENABLED and official.configured() and _official_open()
            and OAUTH_PROVIDER.pending(flow) is not None)


# Why the Garmin button was offered, as garmin_sign_in_started records it.
GARMIN_INSTEAD_WHY = ("blocked", "password", "paused")


def _garmin_instead(flow: str, why: str = "blocked") -> str:
    """When a password sign-in fails, the official route still works.

    Garmin refuses password sign-ins by the address they come from (mid
    October, 4 of 8 people refused never came back). Approving Daash on
    Garmin's own page isn't refused that way, so it is offered on the spot,
    for the same request. Someone who already has an account is matched to it
    by their email on the way back.

    After a wrong password, or Garmin's lock that follows a few of them (Oct
    29: wrong, then locked, then gone), Garmin's page needs no password from
    someone already signed in to Garmin in that browser, and resets one for
    anyone who isn't. It can't promise to skip the lock, so it doesn't.
    """
    if not _fallback_ok(flow):
        return ""
    lead = {
        "blocked": "<strong>Or connect on Garmin&rsquo;s own page, with no wait.</strong> "
                   "You approve Daash on Garmin&rsquo;s site instead of typing your password here. ",
        "password": "<strong>Or skip the password: connect on Garmin&rsquo;s own page.</strong> "
                    "Already signed in to Garmin in this browser? It&rsquo;s one tap. If not, "
                    "you can reset your password right there. ",
        "paused": "<strong>Or connect on Garmin&rsquo;s own page.</strong> Already signed in to "
                  "Garmin in this browser? You won&rsquo;t need your password, so you may not have "
                  "to wait. ",
    }[why]
    return (
        f"<div class=instead>{lead}"
        "If you already use Daash, enter the same email afterwards and you keep everything."
        f'<a class=button href="/official/signup?flow={quote(flow, safe="")}&amp;via={why}">Continue with Garmin Connect™</a></div>'
    )


# Where "Forgot your Garmin password?" goes: Garmin's own sign-in, in a new
# tab, so this tab and the request from Claude or ChatGPT stay put. Garmin's
# page has its own "Forgot password" link. GARMIN_RESET_URL can point
# straight at Garmin's reset page once that address is confirmed.
GARMIN_RESET_URL = os.environ.get("GARMIN_RESET_URL", "").strip() or "https://connect.garmin.com/signin/"

# One line under the form for people who sign in to Garmin with Apple or
# Google, and so have no Garmin password to type here. Off until what Garmin
# offers those accounts is confirmed (Nov 14); the wording is ready.
SOCIAL_SIGNIN_NOTE = os.environ.get("GARMIN_SOCIAL_NOTE", "") == "1"
SOCIAL_SIGNIN_TEXT = ("Signed in to Garmin with Apple or Google? Set a Garmin password in "
                      "Garmin Connect first, then come back.")
# Dec 11: the same note, but only after a wrong password, in the message above the form: someone
# who signs in to Garmin with Apple or Google has no Garmin password to get right, however often
# they retry. On unless GARMIN_SOCIAL_NOTE_AFTER_WRONG=0; separate from GARMIN_SOCIAL_NOTE, which
# puts the note under the form for everyone and stays off.
SOCIAL_NOTE_AFTER_WRONG = os.environ.get("GARMIN_SOCIAL_NOTE_AFTER_WRONG", "1") != "0"


# Where a reset link sits, as password_reset_link_clicked records it (Nov 16).
RESET_PLACEMENTS = ("under_field", "after_failure", "locked", "turned_away", "password_change", "not_accepted")


def _reset_link(text: str | None = None, placement: str = "under_field",
                failures: int = 0, button: bool = False) -> str:
    """Garmin's reset, in a new tab: the form here, and what's typed in it, stay put."""
    text = text if text is not None else T("Forgot your Garmin password?")
    return (f'<a href="{html.escape(GARMIN_RESET_URL, quote=True)}" target=_blank rel=noopener'
            f'{" class=button" if button else ""} data-tap=reset data-placement={placement} '
            f'data-failures={int(failures)}>{text}</a>')


_INVITE_FIELD = """
          <label for=invite>Invite code</label>
          <input id=invite name=invite required autocomplete=off>
"""


# What a tap on the sign-in form can say. Anything else is ignored.
TAPS = ("reset", "show_password", "hide_password", "check_on_garmin", "ime_warning",
        "social_note_seen")
# Which field the keyboard hint was for (Dec 11). The field's name only, never what's in it.
IME_FIELDS = ("email", "password")
_TAPS_BY_ADDRESS: dict[str, list[float]] = BoundedDict(20000)


@mcp.custom_route("/connect/tap", methods=["POST"])
async def connect_tap(request: Request) -> Response:
    """sign_in_tap: the reset link or the show-password eye was used (Nov 14).

    The word, the app the sign-in is for and the kind of device: nobody's
    address, and nothing typed. A few a minute per address at most, so the
    count can't be run up.
    """
    form = await request.form()
    what = str(form.get("what", ""))
    flow = str(form.get("flow", ""))[:64]
    now = time.time()
    recent = [t for t in _TAPS_BY_ADDRESS.get(_client_address(request), []) if t > now - 600]
    if what in TAPS and len(recent) < 30:
        recent.append(now)
        _TAPS_BY_ADDRESS[_client_address(request)] = recent
        if len(_TAPS_BY_ADDRESS) > 5000:
            _TAPS_BY_ADDRESS.clear()
        field = str(form.get("field", ""))
        analytics.capture("sign_in_tap", None, _with_source(request, {
            "what": what, **_signin_context(None, flow), "website_visitor": bool(_visitor(request)),
            **({"field": field} if what == "ime_warning" and field in IME_FIELDS else {})}))
        if what == "reset":
            # Nov 16: the reset link by where it sat and how many wrong tries
            # came before it. Words and a number only: no address, nothing typed.
            placement = str(form.get("placement", ""))
            try:
                failures = max(0, min(int(str(form.get("failures", "0"))), 20))
            except ValueError:
                failures = 0
            analytics.capture("password_reset_link_clicked", None, _with_source(request, {
                "placement": placement if placement in RESET_PLACEMENTS else "under_field",
                "failure_count": failures, **_signin_context(None, flow)}))
    return Response(status_code=204)


FIRST_PROMPT_SURFACES = ("connect_page", "official_page")


@mcp.custom_route("/connect/first-prompt", methods=["POST"])
async def connect_first_prompt(request: Request) -> Response:
    """first_prompt_copied (Nov 24): which first ask was copied on a page shown
    after connecting. The ask's id and the page only; a few a minute per address."""
    form = await request.form()
    pid, surface = str(form.get("id", "")), str(form.get("surface", ""))
    now = time.time()
    recent = [t for t in _TAPS_BY_ADDRESS.get(_client_address(request), []) if t > now - 600]
    if pid in dict(FIRST_PROMPTS) and surface in FIRST_PROMPT_SURFACES and len(recent) < 30:
        recent.append(now)
        _TAPS_BY_ADDRESS[_client_address(request)] = recent
        analytics.capture("first_prompt_copied", None, _with_source(request, {"prompt_id": pid, "surface": surface}))
    return Response(status_code=204)


@mcp.custom_route("/connect/app-link", methods=["POST"])
async def connect_app_link(request: Request) -> Response:
    """connect_app_clicked (Dec 12): 'Open your plan in the Daash app' tapped on a page shown just
    after Garmin's sign-in. Which page and its language, from fixed lists, and the device from the
    browser (never the browser string); nothing typed, no address. A few a minute per address."""
    form = await request.form()
    surface, lang = str(form.get("surface", "")), str(form.get("lang", ""))
    now = time.time()
    recent = [t for t in _TAPS_BY_ADDRESS.get(_client_address(request), []) if t > now - 600]
    if surface in APP_LINK_SURFACES and lang in i18n.LANGS and len(recent) < 30:
        recent.append(now)
        _TAPS_BY_ADDRESS[_client_address(request)] = recent
        analytics.capture("connect_app_clicked", None, _with_source(request, {"surface": surface, "lang": lang}))
    return Response(status_code=204)


@mcp.custom_route("/connect", methods=["GET"])
async def connect_form(request: Request) -> Response:
    i18n.use(request)  # Korean or English, for this page and the ones it leads to
    # Set when Claude sent them here from /authorize; it ties this sign-in back
    # to the waiting authorization request.
    flow = request.query_params.get("flow", "")
    from . import provider_signup

    invite = provider_signup.invite_asked(request)
    if invite is not None and not flow:
        # Dec 15: /connect?suunto=<word> (Dec 17: or ?intervals=<word>), opened by hand, turns
        # "Continue with Suunto" (or Intervals.icu) on in this browser.
        return invite[0].invite_page(request, invite[1])
    offered = provider_signup.offers(request, flow)
    suunto_offer = "".join(block for _, block in offered)
    if flow and OAUTH_ENABLED and oauth.expired(flow):
        # Said before a password is typed, not after (Nov 14: the sign-in went
        # through and then said "expired", and the person started again anyway).
        _failed("request_expired", request=request, flow=flow, step="form")
        return _request_expired(flow, 200)
    from . import watch_picker

    # Dec 21: the watch may already be known (?watch=, or the app's daash_watch cookie from a
    # daash.run brand page): go straight to its way in when that's on for this browser.
    watch = watch_picker.chosen(request, flow)
    if flow and watch and watch != "garmin":
        jump = watch_picker.shortcut(request, flow, watch)
        if jump is not None:
            return jump
    if watch_picker.wanted(request, flow, watch):
        # Dec 17: with another sign-up on, the watch comes first, so Garmin owners sign in with
        # Garmin and the rest go through Intervals.icu with a guide (or a brand's own sign-up).
        # Asked (again), so nothing is picked until they do; except a watch named on daash.run whose
        # way in isn't on here: the list's events say which it was.
        provider_signup.note_watch(request, watch)
        for name, _ in offered:
            provider_signup.funnel_event(f"{name}_offer_shown", request)
        return provider_signup.keep_funnel_id(request, watch_picker.picker(request, flow))
    if flow and offered:
        # Dec 22: Garmin first (most people), with the way to the list of other watches under it.
        suunto_offer = (f'<p class=foot><a href="/connect?flow={quote(flow, safe="")}&amp;pick=1">Not a Garmin? '
                        'Use another device (COROS, Wahoo, Polar&hellip;)</a></p>')
        offered = []
    if flow:
        # Dec 22: which watch this sign-up is for, on its events. Shown Garmin's sign-in without
        # having named a watch isn't a pick, so it says so until they press Connect.
        if watch == "garmin" and not request.query_params.get("watch"):
            watch_picker.picked(request, watch_picker.BY_KEY["garmin"], {}, "app")
        provider_signup.note_watch(request, "garmin" if watch == "garmin" else "")
        provider_signup.funnel_id(request)
    route, drawn = _signup_route(request)
    if flow and OAUTH_ENABLED and OAUTH_PROVIDER.password_only(flow):
        route, drawn = "password", False  # the password link: whatever the split or cookie says
    from_directory = bool(flow) and OAUTH_ENABLED and OAUTH_PROVIDER.listed(flow) and official.configured()
    if from_directory and not _official_open():
        # The directory address is Garmin's own sign-in only, so while Garmin's
        # cap is on it can't offer a password form: it says when to come back.
        analytics.capture("sign_in_shown", None, _with_source(request, {"via": "oauth", "route": "paused", "listed": True,
                                                                    **_signup_step(request, False)}))
        # Garmin's cap is on new connections: a Garmin account already linked
        # to Daash still gets through, which is how a directory reviewer with
        # an already-connected test account signs in.
        return provider_signup.with_offer(page("Back in a few days", f"""<h1>New connections are paused for a few days</h1>
            <p>Garmin is reviewing Daash, and has paused new connections to it until the review is done.
            Accounts already connected keep working. Try again in a few days.</p>
            <p class=fine>Already connected to Daash through Garmin?</p>
            <a class=button href="/official/signup?flow={quote(flow, safe='')}&amp;again=1">Continue with Garmin Connect™</a>"""),
            suunto_offer)
    listed = from_directory and _official_open()
    official_route = bool(flow) and OAUTH_ENABLED and (listed or route == "official")
    # Counted, not attributed: there is no one to attribute it to until they
    # sign in. Shown against submitted and connected says who leaves here.
    analytics.capture("sign_in_shown", None, _with_source(request, {
        "via": "oauth" if flow else "direct", "route": "official" if official_route else "password",
        "listed": listed, **(_signup_step(request, False) if flow else {}), **({"password_link": True} if flow and OAUTH_ENABLED and OAUTH_PROVIDER.password_only(flow) else
                             {"split": SPLIT_NAME, "split_arm": route} if SPLIT and flow and not listed else {})}))
    if official_route:
        response = _garmin_intro(flow, usual=not listed)
    else:
        response = _password_form(flow)
    asked = request.query_params.get("route", "")
    if asked in ROUTES and not flow:
        # Opened by hand, to put this browser on a route before connecting.
        response = page("Sign-in route set", f"""<h1>Sign-in route set</h1><p>Next time you connect Daash
            from Claude or ChatGPT in this browser, you&rsquo;ll {"approve Daash on Garmin&rsquo;s own page"
            if asked == "official" else "sign in with your Garmin email and password"}.</p>
            <p class=note><a href="/connect?route={"password" if asked == "official" else "official"}">Switch
            back</a></p>""")
    if asked in ROUTES or (drawn and flow and not listed):
        response.set_cookie(ROUTE_COOKIE, asked if asked in ROUTES else route, max_age=30 * 86400,
                            secure=True, httponly=True, samesite="lax")
    for name, _ in offered:
        provider_signup.funnel_event(f"{name}_offer_shown", request)
    return provider_signup.keep_funnel_id(request, provider_signup.with_offer(response, suunto_offer))


def _signup_route(request: Request) -> tuple[str, bool]:
    """"official" or "password": which sign-in this browser gets from the connector,
    and whether it was drawn just now for the split (so the cookie keeps it)."""
    if not official.configured() or not _official_open() or request.query_params.get("usual") == "1":
        return "password", False
    asked = request.query_params.get("route", "")
    if asked in ROUTES:
        return asked, False
    if not PHONES_ON_GARMIN_PAGE and _device(request).get("device") == "phone":
        # Oct 26: on phones, Garmin's page approved Daash but Claude never
        # collected the sign-in (0 of 5 tries, while computers and tablets
        # went through first time), and the same people got in at once with
        # a password. GARMIN_PHONES_OFFICIAL=0 puts phones back on the password.
        return "password", False
    chosen = request.cookies.get(ROUTE_COOKIE, "")
    if chosen in ROUTES:
        return chosen, False
    if SPLIT:
        return secrets.choice(ROUTES), True
    return ("official" if SIGNUP_ROUTE == "official" else "password"), False


def _usual_way(flow: str) -> str:
    return f'<p class=fine>Already use Daash? <a href="{_connect_url(flow)}&amp;usual=1">Sign in the usual way</a></p>'


def _garmin_intro(flow: str, usual: bool = True) -> Response:
    """Before Garmin's page: what's about to happen, and Garmin's note about unreviewed apps, played down."""
    return page(
        "Connect your Garmin",
        f"""
        <h1>Connect your Garmin</h1>
        <p>Daash reads your training from Garmin and puts workouts on your watch.
        Garmin asks you to approve that on its own page.</p>
        <p class=note>Garmin shares what your watch syncs from now on, so last night&rsquo;s
        sleep and earlier runs won&rsquo;t show. Each sync after this adds to it.</p>
        <p class=secure>{_LOCK}<span>You sign in on Garmin Connect™. Daash never sees your password.</span></p>
        <p class=note>Garmin&rsquo;s page shows a grey note saying it hasn&rsquo;t reviewed
        Daash yet. That&rsquo;s normal for new apps.</p>
        <a class=button href="/official/signup?flow={quote(flow, safe='')}">Continue with Garmin Connect™</a>
        {_usual_way(flow) if usual else ""}
        <p class=note style="margin-top:20px;text-align:center"><a href="{PRIVACY_URL}"
        target=_blank rel=noopener>What&rsquo;s stored, and what isn&rsquo;t</a></p>
        """,
    )


# Dec 16: sign-ins from Korean pages fail about twice as often as others, nearly all on a wrong
# password, many with Naver or Daum addresses. Said before the first try, on Korean pages only:
# it's the Garmin Connect app's password, which may not be the email account's.
def _ko_account_hint() -> str:
    return (f'<p class="note ko-account" id=ko-account-hint>'
            f'{T("Use the email and password you sign in to the Garmin Connect app with. The password may not be the same as your Naver or Daum one.")}</p>')


def _password_form(flow: str, *, email: str = "", notice: str = "", status: int = 200,
                   failures: int = 0, reveal: bool = False) -> Response:
    """The sign-in form. After a wrong password it comes back with what went
    wrong above it and the email still filled in, so trying again is retyping
    the password and nothing else (Nov 14). Dec 11: and with the password
    shown as it's retyped (`reveal`), through the same eye, which still hides
    it again before it's sent."""
    value = f' value="{html.escape(email.strip(), quote=True)}"' if email.strip() else ""
    focus = " autofocus" if email.strip() else ""
    eye_label = T('Hide password') if reveal else T('Show password')
    return page(
        T("Sign in with your Garmin account"),
        f"""
        {notice}
        <h1>{T('Sign in with your Garmin account')}</h1>
        <p class=secure>{_LOCK}<span>{T('This page is Daash&rsquo;s, not Garmin&rsquo;s. Your Garmin email and password are sent from here to Garmin, then the password is dropped. It is never stored.')}</span></p>
        <form method=post action=/connect data-wait="{T('Connecting to Garmin&hellip;')}">
          <input type=hidden name=flow value="{flow}">
          {_INVITE_FIELD if INVITE_CODE else ""}
          <label for=email>{T('Garmin email')}</label>
          <input id=email name=email type=email required autocomplete=username{value}>
          <p class="note hint" id=email-hint role=status hidden data-prefix="{T('Did you mean ')}" data-suffix="{T('?')}"></p>
          {_ko_account_hint() if i18n.current() == "ko" else ""}
          <label for=password>{T('Garmin password')}</label>
          <div class=pw>
            <input id=password name=password type={"text" if reveal else "password"} required
                   autocomplete=current-password autocapitalize=off autocorrect=off spellcheck=false{focus}>
            <button type=button class=eye id=show-password aria-controls=password
                    aria-pressed={"true" if reveal else "false"} aria-label="{eye_label}" data-show="{T('Show password')}"
                    data-hide="{T('Hide password')}">{_EYE}</button>
          </div>
          <p class="note hint" id=caps-hint role=status hidden>{T('Caps Lock is on.')}</p>
          <p class="note hint" id=ime-hint role=status hidden>{T('Your keyboard looks like it isn&rsquo;t typing English letters. Switch it and retype.')}</p>
          <p class="note forgot">{_reset_link(failures=failures)}</p>
          <button>{T('Connect')}</button>
          {f'<p class="note social">{SOCIAL_SIGNIN_TEXT}</p>' if SOCIAL_SIGNIN_NOTE else ""}
          <p class=fine>{T('Occasional Daash emails, easy to stop.')}</p>
          <p class="note wait" role=status hidden
             data-later="{T('Still working. Garmin can be slow to answer, and Daash keeps trying for you. Please stay on this page.')}">{T('Signing you in to Garmin. This can take a minute or more, so please don&rsquo;t press again or leave this page.')}</p>
        </form>
        <p class=note style="margin-top:20px"><a href="{PRIVACY_URL}"
        target=_blank rel=noopener>{T('What&rsquo;s stored, and what isn&rsquo;t')}</a>
        &middot; <a href="{GUIDE_URL}" target=_blank rel=noopener>{T('New to Daash? See what you can ask it')}</a></p>
        {_EMAIL_HINT_SCRIPT}
        {_PASSWORD_SCRIPT}
        """,
        status,
    )


def _http_status(exc: BaseException) -> int | None:
    """The HTTP status behind a failure, if the library kept one anywhere."""
    for e in (exc, exc.__cause__, exc.__context__):
        status = getattr(getattr(e, "response", None), "status_code", None)
        if isinstance(status, int):
            return status
    return None


def _error_detail(exc: BaseException) -> dict[str, Any]:
    """What went wrong, for the report: exception types and an HTTP status.

    Enough to tell a real password rejection from something misread, without
    any of the message text, which can carry what Garmin sent back.
    """
    detail: dict[str, Any] = {"error_type": type(exc).__name__}
    status = _http_status(exc)
    if status:
        detail["status"] = status
    # garminconnect sums up its whole chain as "...exhausted: <Type>: ...".
    last = re.search(r"exhausted: (\w+)", str(exc))
    if last:
        detail["last_error_type"] = last.group(1)
    return detail


def _failure_reason(exc: BaseException) -> str:
    """Which of the things that go wrong at sign-in this was.

    Told apart by the library's exception type first, then by status code and
    message. The two network failures need opposite responses: a 429 is a
    rate limit that clears on its own, so the person should simply wait; a 403
    is Cloudflare refusing the server's address outright, and no amount of
    waiting helps. The old single word for both hid which one was happening.

    The analytics event carries this word, so the count of people Garmin
    turned away can be told from the count who mistyped a password.
    """
    if isinstance(exc, _AccountAnswer):
        return "password_change_required" if exc.answer == "PASSWORD_CHANGE_REQUIRED" else "account_locked"
    if isinstance(exc, _NotAccepted):
        return "not_accepted"
    name = type(exc).__name__
    text = str(exc).lower()
    status = _http_status(exc)
    # The proxy itself failing (down, or refusing its own password) is
    # neither Garmin nor the person, and is checked first: its message can
    # carry a 403 or 407 of the proxy's own.
    if "proxy" in text or "connect tunnel failed" in text:
        return "proxy_failed"
    if name == "GarminConnectTooManyRequestsError" or status == 429 or "429" in text:
        return "rate_limited"
    # Nov 14: Garmin's own lock comes back as a sign-in page titled "Account
    # Locked", which the library raises as a wrong password. It isn't one, and
    # telling the person to check their password sent them back into the lock.
    if name == "GarminConnectAuthenticationError" and "locked" in text:
        return "account_locked"
    if name == "GarminConnectAuthenticationError" or status == 401 or "401" in text:
        return "bad_credentials"
    if status == 403 or "403" in text or "cloudflare" in text or "forbidden" in text:
        return "blocked_by_garmin"
    if "timeout" in name.lower() or "timed out" in text or "timeout" in text:
        return "timeout"
    if (status is not None and status >= 500) or any(
            k in text for k in ("server error", "bad gateway", "service unavailable", "502", "503", "504")):
        return "garmin_down"
    if "unauthorized" in text or "invalid" in text or "password" in text:
        return "bad_credentials"
    return "other"


def _log_signin_failure(exc: BaseException, reason: str) -> None:
    """One line per failed sign-in: what kind, and the status if there was one.

    Type and status only. The message can quote the request, and the request
    is the one place a password could appear.
    """
    log.warning(
        "sign-in failed: reason=%s type=%s status=%s",
        reason, type(exc).__name__, _http_status(exc),
    )


def _signin_error(
    exc: BaseException, flow: str = "", *, paused: bool = True, tries: int = 1,
    account_paused: bool = False, email: str = "", inline: bool = False, wrong_before: bool = False,
    failures: int = 0,
) -> str:
    """Explain a failed sign-in in terms that make sense on a web page.

    `paused` says whether this failure paused sign-ins for everyone, which
    only happens when the refused attempt went out from the server's own
    address; the page must not claim a pause that isn't there. `tries` is how
    many addresses were tried, so the page claims no retry that didn't happen.
    """
    reason = _failure_reason(exc)
    _log_signin_failure(exc, reason)
    account_paused = account_paused or reason == "account_locked"
    # The address as typed, where a password was the problem: a slip such as
    # ".con" for ".com" (Oct 13) is then plain to see.
    typed = (
        f"<p class=note>{T('Email used:')} <strong>{html.escape(email.strip())}</strong></p>"
        if email.strip() else ""
    )
    if account_paused:
        # Refused right after wrong passwords from the same person: Garmin
        # pausing their account, not anything about where Daash connects from.
        # Oct 25: someone met this a minute after a wrong password and didn't
        # come back. Whose lock it is, how long, and three steps, in order.
        # Nov 16: the reset link first, as a button: resetting is the way
        # out that doesn't depend on remembering the password.
        return (
            f"<div class=err><strong>{T('Garmin has temporarily locked sign-ins to your account.')}</strong> "
            + T("It&rsquo;s Garmin&rsquo;s own safety lock after wrong passwords, not Daash, and trying again now restarts the wait. Reset your Garmin password, or wait about 30 minutes before trying again.")
            + "</div>"
            + typed
            + f'<p class=reset-cta>{_reset_link(T("Reset your Garmin password"), "locked", failures, button=True)}</p>'
            + "<ol class=steps>"
            + f"<li>{T('Reset your password on Garmin&rsquo;s page, or wait about 30 minutes from your last try.')}</li>"
            + f"<li>{T('Come back and sign in here with your Garmin Connect password.')}</li>"
            + "</ol>"
            + _garmin_instead(flow, "paused")
            + _try_again(flow)
        )
    if reason == "password_change_required":
        # Dec 16: Garmin wants a new password before it lets this account sign in anywhere.
        return (
            f"<div class=err><strong>{T('Garmin is asking you to change your Garmin password.')}</strong> "
            + T("Garmin won&rsquo;t sign this account in until the password is changed. It&rsquo;s Garmin&rsquo;s request, not Daash&rsquo;s. Change it on Garmin&rsquo;s page, then come back and sign in here with the new password.")
            + "</div>"
            + typed
            + f'<p class=reset-cta>{_reset_link(T("Change your Garmin password"), "password_change", failures, button=True)}</p>'
            + _try_again(flow)
        )
    if wrong_before and reason in ("blocked_by_garmin", "rate_limited"):
        # Dec 11: refused after one or two wrong passwords. Not Garmin's lock
        # (that page is kept for the lock itself and three or more wrong
        # tries), so no lock and no half-hour wait: most people in this spot
        # got in within minutes. The reset is there in case it was the password.
        return (
            f"<div class=err><strong>{T('Garmin turned this attempt away before checking your password.')}</strong> "
            + T("Try again in a minute.")
            + "</div>"
            + f'<p class=note>{_reset_link(T("Reset your Garmin password"), "turned_away", failures)}</p>'
            + _garmin_instead(flow)
            + _try_again(flow)
        )
    others = tries - 1
    tried = (
        T(", and Daash tried again from another address") if others == 1 else T(", and Daash tried again from {n} other addresses", n=others)
    ) if others > 0 else ""
    if reason == "rate_limited":
        if not paused:
            return (
                f"<div class=err><strong>{T('Garmin is limiting sign-ins for a few minutes.')}</strong> "
                + T("It is not your password. Garmin limits how many sign-ins it takes{tried}. Please try again shortly.", tried=tried)
                + "</div>"
                + _garmin_instead(flow)
                + _try_again(flow)
            )
        return (
            f"<div class=err><strong>{T('Garmin is asking this server to slow down.')}</strong> "
            + T("It is not your password. Garmin limits how many sign-ins it takes from one address, and several people have signed in through here recently. Sign-ins are paused for {minutes} minutes so the limit can clear; try again after that.", minutes=GARMIN_PAUSE // 60)
            + "</div>"
            + _garmin_instead(flow)
            + _try_again(flow)
        )
    if reason == "blocked_by_garmin":
        if not paused:
            return (
                f"<div class=err><strong>{T('Garmin turned this sign-in away, sorry.')}</strong> "
                + T("It is not your password: Garmin refused the request before checking it{tried}. Please try again in a few minutes, or later today.", tried=tried)
                + "</div>"
                + _garmin_instead(flow)
                + _try_again(flow)
            )
        return (
            f"<div class=err><strong>{T('Garmin turned this sign-in away, sorry.')}</strong> "
            + T("It is not your password: Garmin refused the request before checking it, because of where Daash connects from, not anything you did. Sign-ins are paused for {minutes} minutes; please try again after that, or later today.", minutes=GARMIN_PAUSE // 60)
            + "</div>"
            + _garmin_instead(flow)
            + _try_again(flow)
        )
    if reason == "not_accepted":
        # Dec 25: probably the email or password, but Garmin hasn't said so, and once in a while it
        # is Garmin being difficult. So nothing here claims either: every line is true both ways.
        return (
            f"<div class=err><strong>{T('Garmin didn&rsquo;t accept that sign-in.')}</strong> "
            + T("It didn&rsquo;t say why, but it&rsquo;s most often a typo in the email or a different password. Check both below. It&rsquo;s your Garmin Connect password (the one for the Garmin app), not your email password.")
            + " " + T("If you&rsquo;re sure both are right, wait a few minutes and try again.")
            + f'<span class=reset-cta>{_reset_link(T("Reset your Garmin password"), "not_accepted", failures, button=True)}</span>'
            + (f'<p class="note social" id=social-note>{T("Signed in to Garmin with Apple or Google? Set a Garmin password in Garmin Connect first, then come back.")}</p>' if SOCIAL_NOTE_AFTER_WRONG else "")
            + "</div>"
            + ("" if inline else typed)
            + _garmin_instead(flow, "password")
            + ("" if inline else _try_again(flow))
        )
    if reason == "bad_credentials":
        # Nov 14: 47 people in a week, 36 of whom got in a few minutes later.
        # The form comes back underneath (`inline`), email filled in. Garmin's
        # lock follows a few wrong tries, so the second wrong one says so
        # plainly before the third.
        # Nov 16: most wrong tries are the email's password, not Garmin's.
        # The reset is in the message; from the second wrong try it's a button,
        # with Garmin's lock named before it happens (Nov 15: 23 of 96 people
        # had a wrong password, 4 were then locked).
        again = failures >= 2 or (wrong_before and failures < 1)
        warning = T(
            "It&rsquo;s your Garmin Connect password (the one for the Garmin app), not your email password. {reset}.",
            reset=_reset_link(T('Reset it here'), 'after_failure', failures))
        # Dec 4: in Korea 48 people had a wrong password in three days, about 1.5 tries each. A keyboard
        # left on another language's input is one likely cause, so it's said once, in every language.
        # Dec 20: a saved password is filed under garmin.com, so a password manager offering
        # nothing (or an old one) on daash.run leads to guessing. One short sentence, so the
        # reset button below stays in view on a phone.
        warning += " " + T("Password managers save it under garmin.com, not daash.run, so look there before guessing again.")
        warning += " " + T("Check that your keyboard is typing English letters and that Caps Lock is off.")
        if again:
            warning += T(" Garmin locks accounts after several wrong tries. If you&rsquo;re not sure, reset it rather than guessing.")
        # Dec 11: the reset is a button from the first wrong try. 25 of the 42 people who gave up
        # in a week stopped on a wrong password, most after one or two tries.
        warning += f'<span class=reset-cta>{_reset_link(T("Reset your Garmin password"), "after_failure", failures, button=True)}</span>'
        if SOCIAL_NOTE_AFTER_WRONG:
            warning += f'<p class="note social" id=social-note>{T("Signed in to Garmin with Apple or Google? Set a Garmin password in Garmin Connect first, then come back.")}</p>'
        return (
            f"<div class=err><strong>{T('That password didn&rsquo;t work.')}</strong> "
            f"{warning}</div>"
            + ("" if inline else typed)
            + _garmin_instead(flow, "password")
            + ("" if inline else _try_again(flow))
        )
    if reason == "garmin_down":
        return (
            f"<div class=err><strong>{T('Garmin&rsquo;s sign-in isn&rsquo;t answering right now.')}</strong> "
            + T("It&rsquo;s on Garmin&rsquo;s side, not your password. Try again in a few minutes.") + "</div>"
            + _try_again(flow)
        )
    if reason == "timeout":
        return (
            f"<div class=err><strong>{T('Garmin took too long to answer.')}</strong> "
            + T("It&rsquo;s not your password. Try again in a minute.") + "</div>"
            + _try_again(flow)
        )
    return (
        f"<div class=err><strong>{T('Garmin didn&rsquo;t finish signing you in.')}</strong> "
        + T("Try again in a minute. If it happens again, email support@daash.run and we&rsquo;ll sort it out.")
        + "</div>" + _try_again(flow)
    )


# Garmin's developer agreement (15.10) asks for an AI transparency statement;
# the consent page links to it before anything is shared (Nov 10).
AI_STATEMENT_URL = "https://garmin.daash.run/privacy/#ai"


# Skip on the follow-up question: empties it and puts it away, and nothing else. Without script
# the box is optional anyway, so Allow never waits on it.
_ASK_SKIP_SCRIPT = """<script>
(function(){var b=document.getElementById('ask-skip');if(!b)return;
b.addEventListener('click',function(){var t=document.getElementById('ai_prompt');if(t)t.value='';
var a=document.getElementById('ask');if(a)a.className+=' skipped';});})();
</script>"""


def _heard_fields(chosen: str = "", example: str = "") -> str:
    """"How did you hear about Daash?", optional, for an Allow page's form. Shared by Garmin's page and
    the other devices' (provider_signup.allow_page, Dec 22). _ASK_SKIP_SCRIPT goes after the form."""
    return f"""
          <style>
            .chips {{ display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 18px; }}
            .chips .chip {{ display: inline-block; margin: 0; font-weight: 400; }}
            .chip input {{ position: absolute; opacity: 0; width: 0; height: 0; }}
            .chip span {{ display: inline-block; padding: 6px 12px; border: 1px solid #D9D7CF; border-radius: 999px;
              font-size: 13px; color: #4A4944; cursor: pointer; }}
            .chip input:checked + span {{ border-color: #E0312A; color: #C8261F; background: #FDF4F2; }}
            .chip input:focus-visible + span {{ outline: 2px solid #E0312A; outline-offset: 2px; }}
            .where {{ display: none; margin: -8px 0 18px; }}
            .chips:has(input[value=other]:checked) + .where {{ display: block; }}
            .ask {{ display: none; margin: -8px 0 18px; }}
            .ask label {{ display: block; font-size: 13px; color: #4A4944; margin: 0 0 6px; font-weight: 400; }}
            .ask textarea {{ width: 100%; min-height: 72px; resize: vertical; box-sizing: border-box; font: inherit; font-size: 15px; padding: 10px 12px; border: 1px solid #D9D7CF; border-radius: 10px; background: #fff; color: inherit; }}
            .ask textarea:focus {{ outline: 2px solid #E0312A; outline-offset: 1px; border-color: transparent; }}
            .ask .skip {{ background: none; border: 0; padding: 4px 0; margin: 2px 0 0; width: auto; font-size: 13px;
              color: #6B6A63; text-decoration: underline; cursor: pointer; }}
            {",".join(f".chips:has(input[value={v}]:checked) ~ .ask" for v in heard_mod.AI_ASSISTANTS)} {{ display: block; }}
            .ask.skipped {{ display: none !important; }}
          </style>
          <p class=note style="margin:0 0 8px">{T('How did you hear about Daash?')} <span style="opacity:.7">{T('Optional')}</span></p>
          <div class=chips>{"".join(f'<label class=chip><input type=radio name=heard value="{v}"{" checked" if v == chosen else ""}><span>{T(label)}</span></label>' for v, label in HEARD_FROM)}</div>
          <div class=where><input name=heard_where maxlength={HEARD_WHERE_LONGEST} autocomplete=off placeholder="{T('Where? Optional')}" aria-label="{T('Where did you hear about Daash?')}"></div>
          <div class=ask id=ask>
            <label for=ai_prompt>{T('What did you ask when you found Daash? Roughly is fine.')} <span style="opacity:.7">{T('Optional')}</span></label>
            <textarea id=ai_prompt name=ai_prompt rows=3 maxlength={heard_mod.PROMPT_LONGEST} autocomplete=off placeholder="{html.escape(example or T('e.g. how do I get my Garmin data into ChatGPT'), quote=True)}"></textarea>
            <button type=button class=skip id=ask-skip>{T('Skip')}</button>
          </div>
    """


def _consent_page(
    consent_token: str, parked: dict[str, Any], *, ask_email: bool = False, garmin: bool = False,
    email: str = "", email_error: str = "", phone: bool = False, system: str = "",
) -> Response:
    """Ask, by name, before handing a client access to this Garmin session.

    Everything variable here is escaped: the client name and the redirect come
    from an open registration endpoint, so both are attacker-controlled text.

    After an approval on Garmin's page, an account with no email yet is asked
    for one here, the last step: they have just said yes to Garmin, and the
    address is how they're recognised if they connect again.
    """
    params = parked["params"]
    destination = str(params.redirect_uri)
    name = parked.get("client_name") or parked["client_id"]
    known = oauth.recognised_redirect(destination)
    email_field = f"""
          <label for=email style="margin-top:4px">Your email</label>
          <input id=email name=email type=email required autocomplete=email value="{html.escape(email)}">
          <p class="note hint" id=email-hint role=status hidden></p>
          {f'<div class=err role=alert>{html.escape(email_error)}</div>' if email_error else ''}
          <p class="note hint" style="margin-bottom:16px">To sign back in, a Monday note on your training week, and the odd Daash update. Easy to stop.</p>
    """ if ask_email else ""
    # After Garmin's approval, the one moment someone is on daash.run with a
    # fresh account: their past runs, if they have the CSV to hand. Optional,
    # closed, and never in the way of Allow.
    past_runs = f"""
          <details style="margin:0 0 18px">
            <summary class=note style="cursor:pointer">Add your past runs <span style="opacity:.7">{T('Optional')}</span></summary>
            <div style="margin-top:8px">{_history_fields()}</div>
          </details>
    """ if garmin else ""
    form = f"""
        <form method=post action=/oauth/consent enctype=multipart/form-data style="margin-top:8px">
          <input type=hidden name=consent value="{html.escape(consent_token)}">
          {email_field}
          {past_runs}
          {_heard_fields()}
          <button name=decision value=allow>{T('Allow')}</button>
          <button name=decision value=deny class=secondary formnovalidate>{T('Cancel')}</button>
        </form>
        <p class=note style="margin-top:20px">{T('You stay signed in to Garmin either way. Cancelling refuses this app, it does not disconnect you.')}</p>
        {_EMAIL_HINT_SCRIPT if ask_email else ""}
        {_ASK_SKIP_SCRIPT}
    """

    # Claude or ChatGPT, known by the exact address the access goes back to.
    # The person started this from that app a minute ago, so the page says so
    # plainly instead of showing them a raw address to inspect.
    app = oauth.app_for_redirect(destination) if known else None
    if app in ("Claude", "ChatGPT", "Gemini", "Grok"):
        host = urlparse(destination).hostname or ""
        opening = T("Garmin approved.") if garmin else T("You started this from {app}.", app=app)
        # Oct 31: after Garmin's page, Claude's phone app often never
        # finished connecting. Said before Allow, so it isn't a surprise.
        phone_note = (f"<p class=note>{T('Not showing as connected in the Claude app? Connect from claude.ai on a computer, and it works on your phone too.')}</p>"
                      if garmin and phone and app == "Claude" else "")
        # Dec 22 (Bart: too wordy above "How did you hear"): two short lines before the choices.
        # The AI line stays before Allow (Garmin's developer agreement 15.10); where access goes
        # back to moves under the buttons.
        body = f"""
        <h1>{T("Connect Daash to {app}?", app=app)}</h1>
        <p class=secure>{_TICK if garmin else _LOCK}<span>{T("{opening} {app} can read your Garmin data and add or change workouts on your watch.", opening=opening, app=app)}</span></p>
        <p class=note>{T("{app} is an AI assistant, made by {maker}. Daash never uses your data to train AI.", app=app, maker=oauth.MAKERS[app])}
        <a href="{AI_STATEMENT_URL}" target=_blank rel=noopener>{T("AI Transparency Statement")}</a></p>
        {phone_note}
        {form}
        <p class=note style="margin-top:8px">{T("Access goes back to {host} only.", host=html.escape(host))}</p>
        """
        response = page(T("Connect Daash to {app}?", app=app), body)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        return response

    warning = (
        ""
        if known
        else "<div class=err><strong>This is not an app we recognise.</strong> "
        "If you did not just try to connect it yourself, press Cancel. "
        "Approving sends access to your Garmin data to the address below.</div>"
    )

    body = f"""
        <h1>Allow access?</h1>
        <p><strong>{html.escape(str(name))}</strong> is asking to read your Garmin
        data and write workouts to your watch.</p>
        {warning}
        <p class=note>If it is an AI assistant, it will read your Garmin data to answer you. Daash never
        uses your data to train AI. <a href="{AI_STATEMENT_URL}" target=_blank rel=noopener>AI Transparency Statement</a></p>
        <p class=note>It will be sent to:</p>
        <div class=url>{html.escape(destination)}</div>
        {form}
    """
    response = page("Allow access?", body)
    # A consent page that can be framed can be clicked through invisibly.
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    return response


def _native_email_page(consent_token: str, *, email: str = "", email_error: str = "") -> Response:
    """The last step for the Daash phone app after Garmin's page, when there is no email on file.

    No consent wording: this is Daash signing in to Daash. Continue posts to
    /oauth/consent like Allow does, so the hand-back to the app follows a
    tap, which the phone's browser sheet needs before it opens the app.
    """
    body = f"""
        <h1>Connected to Garmin</h1>
        <p class=secure>{_TICK}<span>Garmin approved. One last thing before you go back to the Daash app.</span></p>
        <form method=post action=/oauth/consent enctype=multipart/form-data style="margin-top:8px">
          <input type=hidden name=consent value="{html.escape(consent_token)}">
          <label for=email style="margin-top:4px">Your email</label>
          <input id=email name=email type=email required autocomplete=email value="{html.escape(email)}">
          <p class="note hint" id=email-hint role=status hidden></p>
          {f'<div class=err role=alert>{html.escape(email_error)}</div>' if email_error else ''}
          <p class="note hint" style="margin-bottom:16px">To sign back in, a Monday note on your training week, and the odd Daash update. Easy to stop.</p>
          <button name=decision value=allow>Continue</button>
          <button name=decision value=deny class=secondary formnovalidate>Cancel</button>
        </form>
        {_EMAIL_HINT_SCRIPT}
    """
    response = page("Connected to Garmin", body)
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    return response


@mcp.custom_route("/oauth/consent", methods=["POST"])
async def oauth_consent(request: Request) -> Response:
    """Act on the answer. The unguessable one-use token is the proof."""
    i18n.use(request)
    if not OAUTH_ENABLED:
        return page("Not found", "<div class=err>Unknown page.</div>", 404)
    form = await request.form()
    consent_token = str(form.get("consent", ""))
    allow = str(form.get("decision", "")) == "allow"
    heard, where = _heard_from(form)
    subject = OAUTH_PROVIDER.staged_subject(consent_token)
    prompt = _heard_prompt(form, heard, subject)
    via_garmin = consent_token in _GARMIN_CONSENTS
    held = OAUTH_PROVIDER.staged(consent_token)
    # Allow or Cancel, the step between signing in and the app getting access
    # (Nov 14: nothing recorded it, so a sign-in that stopped here looked like
    # a connection).
    answered_app = None
    if held:
        destination_uri = str(held[1]["params"].redirect_uri)
        answered_app = oauth.app_named(oauth.app_for_redirect(destination_uri), held[1].get("client_name"))
    analytics.capture("consent_answered", (await store.store_async(store.email_hash_for, subject)) if subject else None,
                      _with_source(request, {
                          "decision": "allow" if allow else "deny",
                          "login_route": "official" if via_garmin else "password",
                          "expired": held is None,
                          **({"app": answered_app, "ai_client": answered_app} if answered_app else {}),
                      }))

    if allow and subject and via_garmin:
        staged = OAUTH_PROVIDER.staged(consent_token)
        if staged is None:
            return _consent_expired()
        parked = staged[1]
        link = await store.store_async(store.official_link, subject)
        if link is not None:
            # A bad file never stands between someone and their chat: they
            # can add it later from the link Daash gives them.
            with contextlib.suppress(Exception):
                import_history(link.garmin_user_id, form.get("history"), str(form.get("units")) == "mi", "signup")
        if (await store.store_async(store.email_for, subject)) is None:
            email = str(form.get("email", "")).strip()
            if not _EMAIL_RE.fullmatch(email) or len(email) > 254:
                if oauth.native_app(parked):
                    return _native_email_page(consent_token, email=email,
                                              email_error="That doesn't look like an email address.")
                return _consent_page(consent_token, parked, ask_email=True, garmin=True, email=email,
                                     phone=_device(request).get("device") == "phone", system=_device(request).get("os", ""),
                                     email_error="That doesn't look like an email address.")
            fingerprint = store.email_fingerprint(email)
            if [t for t in (await store.store_async(store.tokens_for, fingerprint)) if t != subject]:
                # The address already has an account: prove it's theirs
                # before the approval joins it.
                return await _send_code(request, consent_token, email, heard, where, prompt)
            await store.store_async(store.set_user_email, subject, email, mask_email(email) or "hidden")
            _official_connected(request, subject, parked, returning=False)
        else:
            _official_connected(request, subject, parked, returning=True)
        _GARMIN_CONSENTS.pop(consent_token, None)

    destination = (
        OAUTH_PROVIDER.approve(consent_token)
        if allow
        else OAUTH_PROVIDER.deny(consent_token)
    )
    if destination:
        # Answered with the Allow press, if at all: the one word, against the
        # same per-person id the connection got, so the two line up.
        if allow and heard:
            person = (await store.store_async(store.email_hash_for, subject)) if subject else None
            analytics.capture("heard_from", person, _with_source(request, {
                **_heard_event(heard, where, prompt), **_signup_step(request)}))
            _record_heard(person or subject, heard, where, prompt)
        return RedirectResponse(destination, status_code=303)
    return _consent_expired()


def _consent_expired(flow: str = "") -> Response:
    app = _app_words(flow)
    return page(
        T("Request expired"),
        f"<div class=err>{T('That request has expired or was already answered.')}</div>"
        f"<p>{T('Go back to {app} and press <strong>Connect</strong> on Daash again.', app=html.escape(app))}</p>",
        400,
    )


def _remember_language(user_token: str) -> None:
    """Keep the language the sign-in page was shown in (Dec 4): Korean when it was Korean, and chosen
    outright when they used the switch (?lang=). English only when they chose it; otherwise the person's
    address decides later (language.from_email), so a Korean address on an English browser still gets Korean."""
    with contextlib.suppress(Exception):
        shown, chosen = i18n.current(), i18n.remembering()
        if chosen or shown == "ko":
            store.set_language(user_token, shown, chosen=chosen)


def _official_connected(request: Request, user_token: str, parked: dict[str, Any], *,
                        returning: bool, joined: bool = False) -> None:
    """connector_connected, for someone who came in through Garmin's page."""
    from . import provider_signup

    user = store.get_user(user_token)
    destination = str(parked["params"].redirect_uri)
    app = (oauth.app_named(oauth.app_for_redirect(destination), parked.get("client_name"))
           if oauth.recognised_redirect(destination) else None)
    # The funnel's sign-in step, for Garmin's page: the approval came back.
    analytics.capture("sign_in_succeeded", (user.email_hash if user else None) or None, _with_source(request, {
        "via": "oauth", "login_route": "official", **({"app": app, "ai_client": app} if app else {}),
        **_visit_utm(request), **_signup_step(request),
    }), visitor=_visitor(request), email=store.email_for(user_token))
    analytics.capture("connector_connected", (user.email_hash if user else None) or None, _with_source(request, {
        "account": user.email_masked if user else None,
                "via": "oauth",
        "route": "official",
        "login_route": "official",
        **({"app": app, "ai_client": app} if app else {}),
        "returning": returning,
        "reconnect": returning,
        "joined": joined,
        "listed": bool(parked.get("listed")),
        "workouts": official.can_write(user_token),
        "lang": store.language_of(user_token),
        **_signup_step(request),
    }))
    provider_signup.spend(request)
    _watch_pickup(user_token, app, _device(request).get("device"))


# Approved here, then the app has to collect its sign-in itself. Oct 31,
# Claude's iPhone app didn't, four times for one person, who gave up; in the
# week before, 4 of 11 phone sign-ins through Garmin's page with Claude got
# through. Ten minutes on, someone whose app still hasn't is emailed how to
# finish, once a day at most. Kept in memory: a deploy in between loses one.
STUCK_AFTER = 600


def _watch_pickup(user_token: str, app: str | None, device: str | None) -> None:
    timer = threading.Timer(STUCK_AFTER, stuck_connection_email, args=(user_token, time.time(), app, device))
    timer.daemon = True
    timer.start()


def stuck_connection_email(user_token: str, approved_at: float, app: str | None, device: str | None,
                           send: Callable[..., None] | None = None) -> bool:
    """Email someone whose app never collected the sign-in they approved. True if it went."""
    # Dec 29: goes whether or not the weekly email is on, as long as there is a way to send it.
    if oauth.COLLECTED.get(user_token, 0) >= approved_at or not (send or support_mail.can_send()):
        return False
    recipient = store.email_recipient(user_token)
    if recipient is None:
        return False
    email, fingerprint = recipient
    if not store.claim_notice("stuck", f"{fingerprint}:{datetime.now(ZoneInfo('Europe/London')).date().isoformat()}"):
        return False
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    unsubscribe = unsubscribe_url(base, fingerprint)
    subject, text, page_html = weekly.compose_stuck(app, unsubscribe)
    try:
        (send or functools.partial(support_mail.send_weekly, kind="lifecycle"))(email, subject, text, page_html, unsubscribe)
    except OSError:
        return False
    analytics.capture("stuck_connection_email_sent", fingerprint, {"app": app, "device": device,
                                                                  "$process_person_profile": False})
    return True


def _code_page(sealed: str, email: str, *, error: str = "", note: str = "") -> Response:
    return page(
        "Check your email",
        f"""
        <h1>Check your email</h1>
        <p>You already use Daash with <strong>{html.escape(mask_email(email) or email)}</strong>.
        We&rsquo;ve sent a 6-digit code, so your plans, crew and history come with you.</p>
        <form method=post action=/oauth/confirm data-wait="Checking&hellip;">
          <input type=hidden name=s value="{html.escape(sealed)}">
          <label for=code>Code</label>
          <input id=code name=code class=code required inputmode=numeric autocomplete=one-time-code
                 pattern="[0-9 ]{{6,7}}" maxlength=7 autofocus>
          {f'<div class=err role=alert>{html.escape(error)}</div>' if error else ''}
          {f'<p class="note hint">{html.escape(note)}</p>' if note else ''}
          <button>Confirm</button>
          <p class=fine>Arrives in a few seconds. Check spam if not.</p>
          <button class=secondary name=action value=resend formnovalidate>Send a new code</button>
          <button class=secondary name=action value=change formnovalidate>Use a different email</button>
        </form>
        """,
    )


async def _send_code(request: Request, consent_token: str, email: str, heard: str, where: str = "",
                     prompt: str = "") -> Response:
    """Email a code to an address that already has an account, and ask for it."""
    sealed = official._seal({"c": consent_token, "e": email, "h": heard, "w": where, "p": prompt})
    if _too_many_attempts(_client_address(request)):
        return _code_page(sealed, email, error="Too many tries from here. Wait a few minutes, then send a new code.")
    fingerprint = store.email_fingerprint(email)
    code = await store.store_async(store.new_email_code, fingerprint)
    if code is None:
        if (await store.store_async(store.code_wait, fingerprint)) == "day":
            return _code_page(sealed, email, error="That address has had its codes for today. Try again tomorrow, "
                              "or use a different email.")
        return _code_page(sealed, email, note="A code went out under a minute ago. Use that one, or send a new one in a minute.")
    try:
        await anyio.to_thread.run_sync(support_mail.send_code, email, code)
    except (OSError, KeyError):
        log.warning("sign-in code not sent")
        return _code_page(sealed, email, error="Daash couldn't send the code just now. Send a new one in a minute.")
    analytics.capture("email_code_sent", fingerprint, _with_source(request, {}))
    return _code_page(sealed, email)


@mcp.custom_route("/oauth/confirm", methods=["POST"])
async def oauth_confirm(request: Request) -> Response:
    """The code from the email: proof the address, and so its account, is theirs."""
    if not OAUTH_ENABLED:
        return page("Not found", "<div class=err>Unknown page.</div>", 404)
    form = await request.form()
    sealed = str(form.get("s", ""))
    opened = official._open(sealed, max_age=store.CODE_LIFETIME + 120)
    staged = OAUTH_PROVIDER.staged(opened["c"]) if opened and opened.get("c") else None
    if not opened or staged is None:
        return _consent_expired()
    consent_token, email, heard, where = opened["c"], opened["e"], opened.get("h", ""), opened.get("w", "")
    prompt = opened.get("p", "")
    subject, parked = staged
    action = str(form.get("action", ""))
    if action == "change":
        if oauth.native_app(parked):
            return _native_email_page(consent_token)
        return _consent_page(consent_token, parked, ask_email=True, garmin=True,
                             phone=_device(request).get("device") == "phone", system=_device(request).get("os", ""))
    if action == "resend":
        return await _send_code(request, consent_token, email, heard, where, prompt)
    fingerprint = store.email_fingerprint(email)
    checked = await store.store_async(store.check_email_code, fingerprint, str(form.get("code", "")))
    if checked == "wrong":
        return _code_page(sealed, email, error="That code isn't right. Check the latest email and try again.")
    if checked != "ok":
        return _code_page(sealed, email, error="That code has expired or had too many tries. Send a new one.")
    others = [t for t in (await store.store_async(store.tokens_for, fingerprint)) if t != subject]
    if others:
        target = others[-1]
        await store.store_async(store.join_official_account, subject, target)
        OAUTH_PROVIDER.restage(consent_token, target)
        _SESSIONS.pop(subject, None)
    else:
        # The account went in the minutes between: this one keeps the address.
        target = subject
        await store.store_async(store.set_user_email, subject, email, mask_email(email) or "hidden")
    _official_connected(request, target, parked, returning=bool(others), joined=bool(others))
    _GARMIN_CONSENTS.pop(consent_token, None)
    destination = OAUTH_PROVIDER.approve(consent_token)
    if destination is None:
        return _consent_expired()
    if heard:
        analytics.capture("heard_from", fingerprint, _with_source(request, {
            **_heard_event(heard, where, prompt), **_signup_step(request)}))
        _record_heard(fingerprint, heard, where, prompt)
    return RedirectResponse(destination, status_code=303)


def _finish(
    request: Request, client: Any, email: str, flow: str = "", *, mfa: bool = False,
    took: dict[str, Any] | None = None,
) -> Response:
    """Persist the session and show the person their private URL.

    `took` is how many attempts the sign-in needed and how long it ran, so
    the report shows retries rescuing sign-ins, or not.
    """
    from . import provider_signup

    blob = client.client.dumps()
    fingerprint = store.email_fingerprint(email)
    # Retires any URL this person was given before, so signing in again is also
    # how they revoke one they have lost.
    previous = store.tokens_for(fingerprint)
    for stale in previous:
        _SESSIONS.pop(stale, None)
    masked = mask_email(email) or "hidden"
    # Through OAuth, a person keeps one identity however many apps they connect.
    # Minting a new one here retired the old, so connecting ChatGPT, or Claude
    # on a second account, silently disconnected the first. The fresh Garmin
    # session replaces the stored one; every app's tokens keep pointing at it.
    # A lost URL is not a risk in this mode: there is no URL to lose.
    # Nov 18: a sign-in not started from an app (the form reached directly)
    # still minted a new identity, and so cut off every app the person had
    # connected (two people in the fortnight before). It keeps theirs now.
    keep = previous[-1] if (OAUTH_ENABLED and previous) else None
    user_token = store.save_user(
        masked, blob, user_token=keep, email_hash=fingerprint, email=email
    )
    if not previous:
        # Everything is new to someone just connecting; the note is for those
        # who were here before it.
        store.claim_news(user_token, NEWS_VERSION)
    _remember_language(user_token)
    _sign_in_succeeded(request, email, flow, mfa=mfa, account_email=store.email_for(user_token))
    if OAUTH_ENABLED and flow and OAUTH_PROVIDER.pending(flow) is None:
        # Garmin said yes but the app's request had run out, so nothing is
        # connected to anything: counting it as a connection made the person's
        # real one, minutes later, look like a duplicate (Nov 14).
        _failed("request_expired", email, request=request, flow=flow, step="after_sign_in")
        return _request_expired(flow)
    # The address goes along, so the report says who connected and whoever
    # runs this can get in touch if their connection goes wrong.
    analytics.capture(
        "connector_connected",
        fingerprint,
        _with_source(request, {
            "account": masked,
            # "direct" is someone who reached the form without Claude's request
            # attached; the page below sends them back to start from Claude.
            "via": ("oauth" if flow else "direct") if OAUTH_ENABLED else "url",
            # Nov 13: only Garmin's page said its route; both do now, under one name.
            "login_route": "password",
            "lang": store.language_of(user_token),
            # Claude, ChatGPT or another app, from where the sign-in goes back to.
            **({"app": app, "ai_client": app}
               if (app := (oauth.app_for_flow(flow) if OAUTH_ENABLED and flow else None)) else {}),
            "mfa": mfa,
            "returning": bool(previous),
            # This Garmin account was connected to Daash already: another app,
            # or the same one again. Not a new person (Nov 14).
            "reconnect": bool(previous),
            **(took or {}),
            **_signup_step(request),
        }),
    )
    provider_signup.spend(request)

    if OAUTH_ENABLED and flow:
        # Came from /authorize. The Garmin session exists now, but the client
        # asking for it still has to be approved by name, because anyone can
        # register one pointing anywhere. See GarminOAuthProvider.stage.
        staged = OAUTH_PROVIDER.stage(flow, user_token)
        if staged:
            consent_token, parked = staged
            if oauth.first_party(parked):
                # Daash's own app, back to its own page: nothing to ask.
                destination = OAUTH_PROVIDER.approve(consent_token)
                if destination:
                    return RedirectResponse(destination, status_code=303)
            return _consent_page(consent_token, parked)
        return _request_expired(flow)

    if OAUTH_ENABLED:
        # Signed in, but not on Claude's behalf, so there is nothing to hand
        # back. The old page here showed a /u/<token>/ link, which this mode
        # does not serve: a dead end that looked like success.
        _first_prompts_shown(fingerprint or user_token, "connect_page")
        return page(
            "Signed in to Garmin",
            f"""
            <h1>Signed in to Garmin</h1>
            <p>One more step. In Claude, go to Settings &rarr; Connectors &rarr;
            Add custom connector and paste this address:</p>
            <div class=url>{base_url(request)}/mcp</div>
            <p class=note style="margin-top:16px">Claude will send you back here.
            Sign in once more when it does; that is what ties the connector to
            your account. Nothing from this visit needs saving.</p>
            {_first_prompts_card("connect_page")}
            <p class=note><a href="/disconnect?t={user_token}">Disconnect and delete
            my stored session</a></p>
            """,
        )

    url = f"{base_url(request)}/u/{user_token}/mcp"
    _first_prompts_shown(fingerprint or user_token, "connect_page")
    return page(
        "Connected",
        f"""
        <h1>Connected</h1>
        <p>Add this to Claude &rarr; Settings &rarr; Connectors &rarr; Add custom
        connector. Keep it private: anyone with this link can read your Garmin
        data.</p>
        <div class=url>{url}</div>
        <p class=note style="margin-top:16px">Shown once. Save it now — if you
        lose it, sign in again and you'll get a new one. Signing in again also
        stops the previous link working, so it is how you take back a link you
        have lost.</p>
        {_first_prompts_card("connect_page")}
        <p class=note><a href="/disconnect?t={user_token}">Disconnect and delete
        my stored session</a></p>
        """,
    )


def unsubscribe_url(base: str, email_hash: str) -> str:
    """The link every update email carries: one click to stop them."""
    return f"{base}/email/unsubscribe?u={email_hash}&s={store.unsubscribe_signature(email_hash)}"


# The Monday email's "Ask Daash" links, by the word in their address.
ASK_APPS = {"claude": "Claude", "chatgpt": "ChatGPT"}


def weekly_ask_url(base: str, email_hash: str, app: str, kind: str, monday: str) -> str:
    """The email's link into a chat, by way of /email/ask so the click is counted."""
    return (f"{base}/email/ask?u={email_hash}&s={store.unsubscribe_signature(email_hash)}"
            f"&a={app.lower()}&q={kind}&w={monday}")


# What fetches a link to preview it, not to follow it: not counted as a click.
_PREVIEWERS = re.compile(r"bot|crawl|spider|preview|fetch|slurp|facebookexternalhit|whatsapp|curl|python|"
                         r"okhttp|headless|monitor", re.IGNORECASE)


@mcp.custom_route("/back/{kind}", methods=["GET", "HEAD"])
async def back_daash(request: Request) -> Response:
    """A chat's link to back Daash (Dec 7): count the click, then on to Stripe.

    No sign-in and nothing about the person: which link (a beer or the
    monthly) and where it was shown. Anything unknown goes to daash.run.
    """
    kind = str(request.path_params.get("kind") or "")
    if kind not in support.TYPES:
        return RedirectResponse("https://daash.run", status_code=302)
    placement = request.query_params.get("p")
    placement = placement if placement in support.PLACEMENTS else "about"
    # Dec 14: a signed-in person's link carries their opaque id (support.ref_for), which goes on to
    # Stripe as client_reference_id and is this click's distinct id. Anything not of that shape is dropped.
    ref = support.clean_ref(request.query_params.get("r"))
    if request.method == "GET" and not _PREVIEWERS.search(request.headers.get("user-agent", "") or "bot"):
        analytics.capture_as("support_link_clicked", ref, {
            "type": kind, "surface": "chat", "placement": placement, "$process_person_profile": False})
        if ref:
            await store.store_async(store.note_support_click, ref, kind, "chat", placement)
    return RedirectResponse(support.link(kind, "chat", placement, ref), status_code=302,
                            headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex"})


@mcp.custom_route("/stripe/webhook", methods=["POST"])
async def stripe_webhook(request: Request) -> Response:
    """Stripe's events for the Back Daash links (Dec 14): see stripe_hook.py.

    Refused unless signed with STRIPE_WEBHOOK_SECRET (which is never logged or
    echoed). With no secret set the endpoint is off. Answers 200 for every
    verified event, handled or not, so Stripe doesn't retry what we ignore;
    5xx only when handling failed and a retry should come.
    """
    from . import stripe_hook

    # Dec 21: optionally a second endpoint's secret too (STRIPE_WEBHOOK_SECRET_TEST), Stripe test mode's endpoint
    # for the same address, so a Daash Pro test-card run needs no swap of the live secret.
    secrets_ = [s for s in (os.environ.get(stripe_hook.SECRET_ENV, "").strip(),
                            os.environ.get(stripe_hook.TEST_SECRET_ENV, "").strip()) if s]
    if not secrets_:
        return JSONResponse({"error": "Not set up."}, status_code=503)
    try:
        length = int(request.headers.get("content-length") or 0)
    except ValueError:
        length = 0
    if length > stripe_hook.MAX_BODY:
        return JSONResponse({"error": "Too large."}, status_code=413)
    body = await request.body()
    if len(body) > stripe_hook.MAX_BODY:
        return JSONResponse({"error": "Too large."}, status_code=413)
    if not any(stripe_hook.verify(body, request.headers.get("stripe-signature"), secret) for secret in secrets_):
        return JSONResponse({"error": "Bad signature."}, status_code=400)
    try:
        event = json.loads(body)
    except ValueError:
        return JSONResponse({"error": "Not JSON."}, status_code=400)
    if not isinstance(event, dict):
        return JSONResponse({"error": "Not an event."}, status_code=400)
    try:
        outcome = await store.store_async(stripe_hook.handle, event)
    except Exception:  # noqa: BLE001 - stripe_hook has logged the event type; Stripe retries a 500
        return JSONResponse({"error": "Not handled."}, status_code=500)
    return JSONResponse({"ok": True, "outcome": outcome}, headers={"Cache-Control": "no-store"})


@mcp.custom_route("/email/open", methods=["GET"])
async def email_open(request: Request) -> Response:
    """The weekly email's way into the Daash app (Nov 16): count the click, then open the app.

    The week (or the day's session) in the app, with the email's single-use
    sign-in code if it carried one: for seven days after it was sent it signs the
    app in; after that the app offers a fresh link by email, or signs in and opens the same place.
    A link that isn't genuine opens the app's front screen, uncounted.
    """
    query = request.query_params
    fingerprint, signature = query.get("u", ""), query.get("s", "")
    week, day = query.get("w", ""), query.get("d", "")
    link = query.get("link") if query.get("link") in weekly.LINKS else "primary_button"
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    if not (fingerprint and hmac.compare_digest(signature, store.unsubscribe_signature(fingerprint))):
        return RedirectResponse(f"{base}/app/", status_code=302)
    dated = re.compile(r"\d{4}-\d{2}-\d{2}")
    week = week if dated.fullmatch(week) else ""
    day = day if dated.fullmatch(day) else ""
    if week:
        await store.store_async(store.mark_weekly_clicked, fingerprint, week)
    variant = query.get("var") if query.get("var") in weekly.VARIANTS else "v1"
    analytics.capture("weekly_email_clicked", fingerprint, drop_empty({
        "variant": variant, "link": link, "utm_source": "weekly_email", "week": week or None, "day": day or None,
        "device": _device(request).get("device"), "$process_person_profile": False}))
    code = query.get("c", "")
    login = f"login={code}&" if re.fullmatch(r"[\w-]{16,64}", code) else ""
    tail = f"source=weekly_email&link={link}"
    if day and query.get("v") == "session":
        target = f"#/session/{day}?{login}from=plan&{tail}"
    else:
        target = (f"#/plan?{login}" + (f"week={week}&" if week else "") + (f"focus={day}&" if day else "") + tail)
    return RedirectResponse(f"{base}/app/{target}", status_code=302)


@mcp.custom_route("/email/ask", methods=["GET"])
async def email_ask(request: Request) -> Response:
    """Count a click on the Monday email's link, then open the chat it asks in.

    Only the click is recorded: which app, which question and which week's
    email. A link that isn't genuine still opens the chat, uncounted.
    """
    query = request.query_params
    choose = query.get("a", "") == "choose"
    app = ASK_APPS.get(query.get("a", ""), "Claude")
    kind = query.get("q", "")
    kind = kind if kind in weekly.QUESTIONS else "week"
    fingerprint, signature = query.get("u", ""), query.get("s", "")
    week = query.get("w", "")
    device = _device(request).get("device")
    if fingerprint and hmac.compare_digest(signature, store.unsubscribe_signature(fingerprint)):
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", week):
            await store.store_async(store.mark_weekly_clicked, fingerprint, week)
        analytics.capture("weekly_email_clicked", fingerprint, drop_empty({
            "variant": query.get("var") if query.get("var") in weekly.VARIANTS else "v1",
            "app": None if choose else app, "question": kind,
            "week": week if re.fullmatch(r"\d{4}-\d{2}-\d{2}", week) else None, "device": device,
            # Nov 16: which link, and that it came from the weekly email.
            "link": query.get("link") if query.get("link") in weekly.LINKS else None,
            "utm_source": "weekly_email" if query.get("utm_source") == "weekly_email" else None,
            "$process_person_profile": False}))
    if choose:
        # Not known which app they use: both, a tap each.
        return page("Ask about your week", f"""
            <h1>Ask about your week</h1>
            <p>Daash answers in the app you connected it to.</p>
            <a class=button href="{html.escape(weekly.ask_link("Claude", kind))}">Ask in Claude</a>
            <a class=button href="{html.escape(weekly.ask_link("ChatGPT", kind))}">Ask in ChatGPT</a>""", noindex=True)
    if app == "Claude" and device in ("phone", "tablet"):
        return _claude_on_phone(kind)
    return RedirectResponse(weekly.ask_link(app, kind), status_code=302)


def _claude_on_phone(kind: str) -> Response:
    """The Monday email's Claude link, opened on a phone.

    claude.ai/new?q= types the question in a browser, but the Claude apps
    don't open a chat from it, so on a phone it landed in the mail app's
    browser, often signed out, and Daash never answered: 4 of 7 people who
    clicked it on Nov 2 got nothing, some clicking four times. This copies
    the question and opens the Claude app, where Daash is connected, to paste
    it into a new chat; the browser stays one tap away.
    """
    question = f"Ask Daash: {weekly.QUESTIONS[kind]}"
    web = weekly.ask_link("Claude", kind)
    return page(
        "Ask in the Claude app",
        f"""
        <h1>Ask in the Claude app</h1>
        <p>Daash answers in the app you connected it to. Tap below to copy the question and open Claude,
        then paste it into a new chat.</p>
        <p class=note id=q style="font-size:17px;color:inherit">{html.escape(question)}</p>
        <a class=button id=go href="claude://">Copy and open Claude</a>
        <p class=note id=done hidden>Copied. In Claude, start a new chat and paste.</p>
        <p class=fine><a href="{html.escape(web)}">Use Claude in the browser instead</a></p>
        <script>
        document.getElementById("go").addEventListener("click", function () {{
          try {{ navigator.clipboard.writeText({json.dumps(question)}); }} catch (e) {{}}
          document.getElementById("done").hidden = false;
        }});
        </script>
        """,
        noindex=True,
    )


@mcp.custom_route("/garmin-export", methods=["GET"])
async def garmin_export(request: Request) -> Response:
    """Count a click on the suggestion to export Garmin data, then go to Garmin's page."""
    analytics.capture("garmin_export_clicked", None, {"via": "full"})
    return RedirectResponse(server_mod.GARMIN_EXPORT, status_code=302)


HISTORY_LONGEST = 5 * 1024 * 1024
_HISTORY_HOW = ("On a computer, open <a href=\"https://connect.garmin.com/modern/activities\" rel=noopener>Garmin "
                "Connect's activities list</a>, scroll down until the oldest runs you want have loaded, then press "
                "<strong>Export CSV</strong> at the top right.")


def _history_fields(units: bool = True) -> str:
    unit_choice = ("<p class=note style=\"margin:10px 0 0\">Your Garmin shows distances in "
                   "<label style=\"display:inline;font-weight:400\"><input type=radio name=units value=km checked> km</label> "
                   "<label style=\"display:inline;font-weight:400\"><input type=radio name=units value=mi> miles</label></p>"
                   ) if units else ""
    return (f"<p class=note>{_HISTORY_HOW}</p>"
            "<input type=file name=history accept=\".csv,text/csv\" aria-label=\"Your activities CSV\">" + unit_choice)


def import_history(garmin_user_id: str, upload: Any, miles: bool, via: str) -> dict[str, Any] | None:
    """Keep the past runs in an uploaded activities CSV. None when nothing was chosen."""
    if upload is None or not hasattr(upload, "file"):
        return None
    raw = upload.file.read(HISTORY_LONGEST + 1)
    if not raw:
        return None
    if len(raw) > HISTORY_LONGEST:
        analytics.capture("history_imported", None, {"ok": False, "via": via, "reason": "too_big",
                                                     "$process_person_profile": False})
        return {"error": "That file is bigger than an activities CSV should be (5 MB)."}
    try:
        result = official_data.import_csv(garmin_user_id, official_data.csv_text(raw), miles=miles)
    except ValueError as exc:
        # Why, as a short code, and the file's first line's shape (column
        # count and delimiter, never its contents), to see what people send.
        first = official_data.csv_text(raw[:400]).split("\n", 1)[0]
        analytics.capture("history_imported", None, {
            "ok": False, "via": via, "reason": getattr(exc, "reason", "unreadable"),
            "name": (getattr(upload, "filename", "") or "").rsplit(".", 1)[-1][:8].lower() or None,
            "columns": max(first.count(","), first.count(";"), first.count("\t")) + 1,
            "$process_person_profile": False})
        return {"error": str(exc)}
    analytics.capture("history_imported", None, {"ok": True, "via": via, "count": result["imported"],
                                                 "$process_person_profile": False})
    return result


@mcp.custom_route("/history", methods=["GET", "POST"])
async def history(request: Request) -> Response:
    """Add past runs from Garmin Connect's activities CSV, from a link this server signed."""
    form = await request.form() if request.method == "POST" else request.query_params
    garmin_user_id, signature = str(form.get("u", "")), str(form.get("s", ""))
    if not garmin_user_id or not hmac.compare_digest(signature, store.history_signature(garmin_user_id)) \
            or (await store.store_async(store.official_link_for_garmin_user, garmin_user_id)) is None:
        return page("Link not valid", "<div class=err>That link isn't valid any more. Ask Daash in your chat "
                    "for a new one.</div>", 400, noindex=True)
    done = ""
    if request.method == "POST":
        result = import_history(garmin_user_id, form.get("history"), str(form.get("units")) == "mi", "page")
        if result is None:
            done = "<div class=err>Choose your activities CSV first.</div>"
        elif "error" in result:
            done = f"<div class=err>{html.escape(result['error'])}</div>"
        else:
            return page("Past runs added", f"<h1>Added {result['imported']} activities</h1><p>From "
                        f"{html.escape(result['from'])} to {html.escape(result['to'])}. Go back to your chat and ask "
                        "Daash how your training's been going: it can see them now, in every chat.</p>", noindex=True)
    have = official_data.imported_count(garmin_user_id)
    body = f"""
        <h1>Add your past runs</h1>
        <p>Garmin sends Daash what your watch records from the day you connected. Add a CSV of your
        earlier activities and Daash can see your training from before, in every chat.</p>
        {f'<p class=note>{have} activities added so far. Adding a newer file adds to them.</p>' if have else ''}
        {done}
        <form method=post action=/history enctype=multipart/form-data style="margin-top:12px">
          <input type=hidden name=u value="{html.escape(garmin_user_id)}">
          <input type=hidden name=s value="{html.escape(signature)}">
          {_history_fields()}
          <button style="margin-top:16px">Add past runs</button>
        </form>
    """
    return page("Add your past runs", body, noindex=True)


@mcp.custom_route("/garmin-activities", methods=["GET"])
async def garmin_activities(request: Request) -> Response:
    """Count a click on the suggestion to export the activities CSV, then go
    to Garmin Connect's activities list, where its Export CSV is."""
    analytics.capture("garmin_export_clicked", None, {"via": "csv"})
    return RedirectResponse(server_mod.GARMIN_ACTIVITIES, status_code=302)


@mcp.custom_route("/email/unsubscribe", methods=["GET", "POST"])
async def unsubscribe(request: Request) -> Response:
    """Stop update emails. GET asks, POST does: a mail scanner opening the link
    must not unsubscribe someone by visiting it."""
    if request.method == "GET":
        fingerprint = request.query_params.get("u", "")
        signature = request.query_params.get("s", "")
    else:
        # The page's own button sends u and s in the form; a mail app's
        # one-click unsubscribe (RFC 8058) posts to the link, so they're in
        # its address.
        form = await request.form()
        fingerprint = str(form.get("u", "") or request.query_params.get("u", ""))
        signature = str(form.get("s", "") or request.query_params.get("s", ""))
    genuine = bool(fingerprint) and hmac.compare_digest(signature, store.unsubscribe_signature(fingerprint))
    if not genuine:
        return page("Unsubscribe", "<div class=err>That unsubscribe link isn&rsquo;t valid. "
                    "Reply to any Daash email and you&rsquo;ll be taken off by hand.</div>", 400)
    if request.method == "GET":
        return page(
            "Unsubscribe",
            f"""
            <h1>Stop Daash emails?</h1>
            <p>You won&rsquo;t get the Monday summary of your training or news about
            Daash. Your connection keeps working exactly as before.</p>
            <form method=post action=/email/unsubscribe>
              <input type=hidden name=u value="{html.escape(fingerprint)}">
              <input type=hidden name=s value="{html.escape(signature)}">
              <button>Unsubscribe</button>
            </form>
            """,
        )
    await store.store_async(store.opt_out_of_email, fingerprint)
    analytics.capture("email_unsubscribed", fingerprint, {})
    return page(
        "Unsubscribed",
        "<h1>You&rsquo;re unsubscribed</h1><p>No more Daash emails. Daash keeps "
        "working in Claude and ChatGPT as before.</p>",
    )


# A card can fail where nothing here sees it: the tool answers, and the chat
# never draws the card (an Android app sat on "Connecting to Daash" on Oct 29
# while the server had long since answered). So each card answer carries a
# link the card calls once it has drawn, or failed to: a card sent and never
# reported is one that didn't appear.
CARD_TOOLS = {"get_plan", "get_progress", "create_plan", "get_session", "get_activity_details"}
_CARD_SEEN_LONGEST = 4000
# The card buttons whose taps are counted.
CARD_TAPS = {"open_in_daash", "share_run"}


def card_signature(email_hash: str, view: str) -> str:
    key = os.environ.get("GARMIN_MCP_SECRET", "").encode()
    return hmac.new(key, f"card:{email_hash}:{view}".encode(), hashlib.sha256).hexdigest()[:16]


def card_seen_url(base: str, email_hash: str, view: str) -> str:
    return f"{base}/card/seen?u={email_hash}&v={view}&s={card_signature(email_hash, view)}"


def _clip(value: Any, longest: int) -> str | None:
    return str(value)[:longest] if value not in (None, "") else None


@mcp.custom_route("/card/seen", methods=["POST"])
async def card_seen(request: Request) -> Response:
    """A card saying it drew, or what stopped it: the app, its steps, any error.

    Sent as plain text so the frame needs no permission to send it. A link
    that isn't genuine is ignored the same way, with nothing said back.
    """
    query = request.query_params
    fingerprint, view, signature = query.get("u", ""), query.get("v", ""), query.get("s", "")
    if not (fingerprint and view and hmac.compare_digest(signature, card_signature(fingerprint, view))):
        return Response(status_code=204)
    try:
        said = json.loads((await request.body())[:_CARD_SEEN_LONGEST] or b"{}")
    except ValueError:
        said = {}
    said = said if isinstance(said, dict) else {}
    card = _clip(said.get("card"), 20)
    # A button tapped on the card (Open in Daash), on the same link: counted
    # apart from the card being drawn, and as often as it's tapped.
    if said.get("tap") in CARD_TAPS:
        analytics.capture("card_tapped", fingerprint, drop_empty({
            "view": view,
            "card": card,
            "tap": said["tap"],
            "opened": said.get("opened") is True,
            "app": _clip(said.get("host"), 120),
        }))
        return Response(status_code=204)
    ms = said.get("ms")
    ok = said.get("ok") is True
    analytics.capture("card_shown", fingerprint, drop_empty({
        "view": view,
        "card": card,
        "ok": ok,
        "seconds": round(ms / 1000, 1) if isinstance(ms, (int, float)) else None,
        "app": _clip(said.get("host"), 120),
        "error": _clip(said.get("error"), 300),
        "steps": _clip(said.get("steps"), 400),
        "button": said.get("button") is True or None,
    }))
    return Response(status_code=204)


def _note_view_read(name: str, version: str | None) -> None:
    """A chat app fetching a card's view: when, which, and whether it asked by
    an older address (a chat holding an earlier tool list). For no one: set
    beside card_sent and card_opened, it shows how long an app takes to ask."""
    if not event_budget.full():
        event_budget.count("card_view_read", card=name, older_address=True if version else None)
        return
    analytics.capture("card_view_read", None, drop_empty({"card": name, "older_address": True if version else None}))


hooks.on_view = _note_view_read


@mcp.custom_route("/card/opened", methods=["POST"])
async def card_opened(request: Request) -> Response:
    """A card saying it opened, or that it is still waiting for its answer.

    Before the answer arrives the card has no link naming anyone, so these are
    counted for no one: set against card_sent and card_shown by the hour,
    they say whether a card that never drew never opened at all (the chat app)
    or opened and never got its answer.
    """
    try:
        said = json.loads((await request.body())[:_CARD_SEEN_LONGEST] or b"{}")
    except ValueError:
        said = {}
    said = said if isinstance(said, dict) else {}
    stage = said.get("stage")
    if stage not in ("opened", "waiting"):
        return Response(status_code=204)
    ms = said.get("ms")
    if stage == "opened" and not event_budget.full():
        # What a card says it is comes from the browser: one of ours, or "other".
        card = _clip(said.get("card"), 20)
        event_budget.count("card_opened", card=card if card in CARD_NAMES else "other")
        return Response(status_code=204)
    analytics.capture("card_opened" if stage == "opened" else "card_waiting", None, drop_empty({
        "card": _clip(said.get("card"), 20),
        "seconds": round(ms / 1000, 1) if isinstance(ms, (int, float)) else None,
        "app": _clip(said.get("host"), 120),
        "error": _clip(said.get("error"), 300),
        "steps": _clip(said.get("steps"), 400),
    }))
    return Response(status_code=204)


async def forget_person(token: str, via: str = "disconnect_page") -> bool:
    """Delete someone's stored session and everything kept for them. True if there was one."""
    _drop_session(token)
    gone = await store.store_async(store.get_user, token)
    # Read before the row goes: afterwards there is nothing left to say which route it was.
    if gone is not None:
        stored_route = await store.store_async(store.route_of, token)
        route = login_route(stored_route in store.NO_CONNECT_ROUTES, stored_route)
    else:
        route = ""
    if gone is not None and official.configured():
        # Garmin's official link goes too, told to Garmin as well as deleted here.
        await anyio.to_thread.run_sync(official.disconnect, token)
    if gone is not None:
        # Dec 15: and every other provider is told to forget the grant (Suunto: deauthorize, so its
        # app stops listing Daash), as Disconnect on its card does. Best effort: the account goes anyway.
        from .providers import catalog as provider_catalog

        for conn in await store.store_async(store.provider_connections, token):
            connector = provider_catalog.connector(conn.provider)
            if connector is None:
                continue
            try:
                await anyio.to_thread.run_sync(connector.revoke, conn.credentials)
            except Exception:  # noqa: BLE001
                log.warning("revoking %s on account deletion failed", conn.provider, exc_info=True)
    removed = await store.store_async(store.delete_user, token)
    if removed and gone is not None:
        # Disconnect deletes everything, crews included.
        crews.forget(crews.member_key(token, gone.email_hash))
        await store.store_async(store.forget_race_prompts, crews.member_key(token, gone.email_hash))
        # And the phones it sent notifications to.
        await store.store_async(store.forget_push, token, gone.email_hash)
        # And their weekly counts of calls and watch sends.
        await store.store_async(store.forget_usage, token, gone.email_hash)
        # And the in-app chat pilot's messages, if they had it (Nov 27).
        await store.store_async(store.forget_chat, gone.email_hash, token)
        # And the native app's plan, watch sends and preferences.
        await store.store_async(store.forget_native, gone.email_hash, token)
        # And every sign-in to it: Claude, ChatGPT and the app alike.
        await store.store_async(store.delete_tokens_for_subject, token, reason="disconnected")
        analytics.disconnected(gone.email_hash or token, via, route, "everything", gone.created_at,
                               provider=account_provider(gone))
    return removed


@mcp.custom_route("/disconnect", methods=["GET", "POST"])
async def disconnect(request: Request) -> Response:
    """Let someone destroy their own stored session, using their URL as proof."""
    if request.method == "GET":
        token = request.query_params.get("t", "")
        return page(
            "Disconnect",
            f"""
            <h1>Disconnect</h1>
            <p>This deletes your stored Garmin session. Your link stops working
            straight away, and Claude will no longer see your data. Your Garmin
            account itself is untouched.</p>
            <form method=post action=/disconnect>
              <input type=hidden name=t value="{token}">
              <button>Delete my stored session</button>
            </form>
            """,
        )

    form = await request.form()
    removed = await forget_person(str(form.get("t", "")).strip())
    return page(
        "Disconnected",
        "<h1>Disconnected</h1><p>Your stored session has been deleted and the "
        "link no longer works. Remove the connector in Claude's settings too.</p>"
        if removed
        else "<div class=err>That link isn't one we know about. It may already "
        "have been disconnected.</div>",
    )


# Sign-ins running now, keyed by a keyed hash of what was typed. A second press
# of Connect, an Enter held down, or a phone resending the form arrives while
# the first login is still with Garmin. It waits for that login and gets the
# same answer, rather than sending Garmin another one and counting against the
# rate limit and the per-address throttle. The browser only shows the last
# response it asked for, so that one has to carry the result. Nothing is kept
# once the login finishes: pressing again after an answer is a fresh attempt.
_IN_FLIGHT: dict[str, asyncio.Future[Response]] = {}
_IN_FLIGHT_KEY = secrets.token_bytes(32)


def _attempt_key(email: str, password: str, flow: str) -> str:
    material = f"{email.strip().lower()}\0{password}\0{flow}".encode()
    return hmac.new(_IN_FLIGHT_KEY, material, hashlib.sha256).hexdigest()


@mcp.custom_route("/connect", methods=["POST"])
async def connect_submit(request: Request) -> Response:
    i18n.use(request)
    form = await request.form()
    email = str(form.get("email", "")).strip()
    password = str(form.get("password", ""))
    flow = str(form.get("flow", ""))
    if flow and OAUTH_ENABLED and OAUTH_PROVIDER.listed(flow) and official.configured():
        # This address only connects through Garmin's own page.
        return _garmin_intro(flow, usual=False)

    key = _attempt_key(email, password, flow)
    running = _IN_FLIGHT.get(key)
    if running is not None:
        return await _answer_in_time(running, flow)
    task = asyncio.ensure_future(_connect_attempt(request, form, email, password, flow))
    _IN_FLIGHT[key] = task
    task.add_done_callback(lambda _: _IN_FLIGHT.pop(key, None))
    return await _answer_in_time(task, flow)


# Fly's proxy closes a connection that has carried nothing for 60 seconds, and
# a sign-in that tries three addresses can take longer than that. A sign-in
# that answers within SIGNIN_HOLD seconds is sent as it always was. A longer
# one starts the page early and sends a space every SIGNIN_KEEPALIVE seconds,
# which the browser ignores before the page, until Garmin answers. Its status
# is then 200 whatever the outcome, since the status goes out first.
SIGNIN_HOLD = 20
SIGNIN_KEEPALIVE = 15


async def _answer_in_time(task: "asyncio.Future[Response]", flow: str) -> Response:
    # Shielded throughout, so the login carries on for the press that's still
    # waiting when the browser abandons this one.
    try:
        return await asyncio.wait_for(asyncio.shield(task), SIGNIN_HOLD)
    except asyncio.TimeoutError:
        pass

    async def body() -> Any:
        yield b" "
        while True:
            try:
                response = await asyncio.wait_for(asyncio.shield(task), SIGNIN_KEEPALIVE)
                break
            except asyncio.TimeoutError:
                yield b" "
            except Exception:  # noqa: BLE001 - the page has started; finish it
                log.exception("sign-in failed after the page had started")
                response = page(
                    T("Sign in to Garmin"),
                    f"<div class=err>{T('Something went wrong on our side. Please try again.')}</div>" + _try_again(flow),
                )
                break
        yield bytes(response.body)

    return StreamingResponse(
        body(),
        media_type="text/html; charset=utf-8",
        # Every page a sign-in can end on is safe with these, and the consent
        # page needs them; they have to be chosen before the outcome is known.
        headers={
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "frame-ancestors 'none'",
            "Cache-Control": "no-store",
        },
    )


async def _connect_attempt(request: Request, form: Any, email: str, password: str, flow: str) -> Response:
    # Every press of Connect, whatever happens next: the funnel's first step.
    _sign_in_started(request, email, flow)
    if _too_many_attempts(_client_address(request)):
        _failed("throttled", email, request=request, flow=flow)
        return page(
            T("Sign in to Garmin"),
            f"<div class=err>{T('Too many sign-in attempts. Wait fifteen minutes and try again.')}</div>" + _try_again(flow),
            429,
        )

    if INVITE_CODE and not hmac.compare_digest(
        str(form.get("invite", "")).strip(), INVITE_CODE
    ):
        return page(
            T("Sign in to Garmin"),
            "<div class=err>" + T("That invite code isn't right. Ask whoever sent you the link.")
            + "</div>" + _try_again(flow),
            403,
        )

    if not email or not password:
        return page(
            T("Sign in to Garmin"),
            f"<div class=err>{T('Email and password required.')}</div>" + _try_again(flow),
            400,
        )

    left = _pause_left()
    if left:
        _failed("paused", email, request=request, flow=flow, **({"fallback": True} if _fallback_ok(flow) else {}))
        minutes = max(1, -(-left // 60))
        return page(
            T("Sign in to Garmin"),
            f"<div class=err><strong>{T('Garmin asked this server to slow down, so sign-ins are paused for a little while.')}</strong> "
            + T("It is not your password, and nothing was sent to Garmin. Try again in about {minutes} minute{s}; trying sooner would only keep Garmin's limit in place for longer.",
                minutes=minutes, s="s" if minutes != 1 else "")
            + "</div>" + _garmin_instead(flow) + _try_again(flow),
            429,
        )

    if flow and OAUTH_ENABLED and oauth.expired(flow):
        # Checked before Garmin is asked: signing in would work and then have
        # nowhere to go.
        _failed("request_expired", email, request=request, flow=flow, step="submit")
        return _request_expired(flow)

    # Where the last attempt went out from: a proxy address, or "" for the
    # server's own. The code step has to come from the same place, and only
    # a refusal of the server's own address is worth pausing everyone for.
    egress = login_proxy()

    traces: list[dict[str, Any]] = []

    def _try(via: str) -> tuple[Any, Any]:
        # Built inside, so the client's own sessions carry this address too.
        with login_egress(via) as trace:
            traces.append(trace)
            client = build_client(
                prompt_mfa=lambda: (_ for _ in ()).throw(
                    RuntimeError("multi-factor code required")
                ),
                email=email,
                password=password,
            )
            # return_on_mfa hands the flow back instead of prompting, so the
            # code can be collected over a second request.
            client.return_on_mfa = True
            result = client.login()
        return client, result

    started = time.monotonic()
    tries = 0
    # Wrong passwords from this person in the last half hour. Dec 11: a refusal
    # after one or two of them was read as Garmin's lock, with no retry and a
    # "wait 30 minutes" page. In a week 104 such pages went out; none was a
    # real lock (that answer never came), 83 were a proxied address refused
    # before Garmin checked anything, and 70 of the 100 people shown it got
    # in later, most within minutes. So below three it is retried like anyone
    # else's refusal; at three or more Garmin's lock is likely, and more tries
    # would only keep it going.
    wrong_count = _wrong_password_count(email)
    wrong_before = wrong_count > 0
    likely_locked = wrong_count >= LOCK_AFTER_WRONG
    retry_suppressed = False

    def _login() -> tuple[Any, Any]:
        # Retries only go through the proxy: from a new address when Garmin
        # refused or stumbled on this one, or when the address itself didn't
        # answer (a home connection in the pool can be offline), while there
        # is time left. Two addresses that don't answer mean the proxy itself
        # is down, and then it's directly, once. A wrong password is final,
        # and so is anything from the server's own address.
        nonlocal egress, tries, retry_suppressed
        unreachable = 0
        while True:
            tries += 1
            try:
                return _try(egress)
            except Exception as exc:  # noqa: BLE001
                said = traces[-1].get("account_answer") if traces else None
                if said:
                    raise _AccountAnswer(said) from exc
                reason = _failure_reason(exc)
                if not egress or reason in ("bad_credentials", "account_locked"):
                    raise
                if likely_locked and reason in ("blocked_by_garmin", "rate_limited"):
                    # Likely their account is paused; another address can't
                    # help, and more tries only keep the pause going.
                    retry_suppressed = True
                    raise
                if traces and _attempt_reason(exc, traces[-1]) == "not_accepted":
                    # Another address gets the same form back.
                    raise _NotAccepted() from exc
                unreachable += reason == "proxy_failed"
                time_left = tries < SIGNIN_TRIES and time.monotonic() - started < SIGNIN_BUDGET
                if reason == "proxy_failed" and (unreachable >= 2 or not time_left):
                    egress, then = "", "direct"
                elif time_left:
                    egress, then = login_proxy(), "new_address"
                else:
                    raise
                log.warning("sign-in retrying %s after %s",
                            "directly" if not egress else "from a new address", reason)
                _retried(reason, then, email)

    def took() -> dict[str, Any]:
        return {"attempts": tries, "seconds": round(time.monotonic() - started, 1),
                **_traced(traces)}

    try:
        client, result = await anyio.to_thread.run_sync(_login)
    except Exception as exc:  # noqa: BLE001
        reason = _failure_reason(exc)
        # Only Garmin's own lock, or a refusal after three or more wrong
        # passwords, is shown as a lock. A refusal after fewer keeps its own
        # reason, with wrong_before on the event.
        account_paused = reason == "account_locked" or (
            likely_locked and reason in ("blocked_by_garmin", "rate_limited"))
        failures = _wrong_password_count(email)
        if reason == "bad_credentials":
            failures = _note_wrong_password(email)
        elif account_paused and reason != "account_locked":
            reason = "account_paused"
        # A refusal right after this person's wrong password still pauses
        # nobody else: whether it is about the address is not known.
        paused = not egress and not account_paused and not wrong_before
        if paused:
            _pause_sign_ins(reason)
        offered = reason in ("rate_limited", "blocked_by_garmin", "not_accepted") and _fallback_ok(flow)
        _failed(reason, email, request=request, flow=flow, **took(), **_error_detail(exc),
                **({"fallback": True} if offered else {}),
                **({"wrong_before": True} if wrong_before else {}),
                # Counts and a flag only: never what was typed.
                wrong_count=wrong_count, retry_suppressed=retry_suppressed,
                # Dec 11: the page's language and the kind of address, to see where wrong
                # passwords cluster. A group's name only, never the address.
                **({"lang": i18n.current(), "email_domain_group": _email_domain_group(email)}
                   if reason in ("bad_credentials", "not_accepted") else {}))
        if reason in ("bad_credentials", "not_accepted"):
            # The form again, under what went wrong, with the email kept.
            return _password_form(flow, email=email, status=400, failures=failures, reveal=True, notice=_signin_error(
                exc, flow, paused=paused, tries=tries, email=email, inline=True,
                wrong_before=wrong_before, failures=failures))
        return page(
            "Sign in to Garmin",
            _signin_error(exc, flow, paused=paused, tries=tries,
                          account_paused=account_paused, email=email, failures=failures,
                          wrong_before=wrong_before)
            # The lock page's reset button is counted too (Nov 16).
            + _PASSWORD_SCRIPT,
            400,
        )

    if isinstance(result, tuple) and result and result[0] == "needs_mfa":
        _sweep_pending()
        pending_id = secrets.token_urlsafe(16)
        # garminconnect drops the plaintext password once a login completes, but
        # the MFA path returns early and never reaches that line. Without this,
        # the client parked below would hold the password in memory for the whole
        # ten-minute window — while the sign-in page promises it is not kept.
        # resume_login() works from the MFA state and never reads it.
        client.password = None
        _PENDING[pending_id] = {
            "client": client,
            "state": result[1],
            "email": email,
            "flow": flow,
            "egress": egress,
            "took": took(),
            "started": time.time(),
        }
        analytics.capture("sign_in_code_asked", store.email_fingerprint(email),
                          _with_source(request, _signin_context(None, flow)))
        return _code_form(pending_id)

    return _finish(request, client, email, flow, took=took())


# Wrong codes allowed before the sign-in has to start again. Garmin keeps the
# code step open after a wrong one, so a typo is fixed on the same page.
MFA_TRIES = 3


def _code_form(pending_id: str, error: str = "", status: int = 200) -> Response:
    return page(
        T("Enter your code"),
        f"""
        {error}
        <h1>{T('Enter your code')}</h1>
        <p>{T('Garmin has sent you a code by text message or email, whichever you chose when you turned on two-step verification. It can take a minute to arrive. If it went to email, check your spam folder too.')}</p>
        <form method=post action=/mfa data-wait="{T('Checking your code&hellip;')}">
          <input type=hidden name=pending value="{pending_id}">
          <label for=code>{T('Code')}</label>
          <input id=code name=code inputmode=numeric autocomplete=one-time-code required{" autofocus" if error else ""}>
          <button>{T('Continue')}</button>
          <p class="note wait" role=status hidden>{T('Checking with Garmin. Please don&rsquo;t press again.')}</p>
        </form>
        """,
        status,
    )


@mcp.custom_route("/mfa", methods=["POST"])
async def mfa_submit(request: Request) -> Response:
    i18n.use(request)
    form = await request.form()
    pending_id = str(form.get("pending", ""))
    code = str(form.get("code", "")).strip()
    _sweep_pending()
    pending = _PENDING.pop(pending_id, None)
    if not pending:
        # The code step ran out (ten minutes) or was already used. Back to the
        # form for the same request, if there was one, rather than a bare one.
        _failed("mfa_expired", request=request)
        return page(T("Enter your code"), f"<div class=err><strong>{T('That code step has closed.')}</strong> "
                    + T("Garmin&rsquo;s codes only last a few minutes. Sign in again and Garmin will send you a new one.")
                    + "</div>" + _try_again(""), 400)

    client = pending["client"]
    flow = pending.get("flow", "")
    try:
        def _resume() -> Any:
            with login_egress(pending.get("egress")):
                return client.resume_login(pending["state"], code)

        await anyio.to_thread.run_sync(_resume)
    except Exception as exc:  # noqa: BLE001
        tries = pending.get("code_tries", 0) + 1
        _failed("mfa_rejected", pending.get("email", ""), request=request, flow=flow,
                code_try=tries, **_error_detail(exc))
        # A wrong code leaves Garmin's code step open: ask again on the same
        # page (Nov 14: three people were sent back to the start instead).
        retryable = type(exc).__name__ in ("GarminConnectAuthenticationError",
                                           "GarminConnectTooManyRequestsError")
        if retryable and tries < MFA_TRIES and (flow == "" or not oauth.expired(flow)):
            _PENDING[pending_id] = {**pending, "code_tries": tries}
            slow = type(exc).__name__ == "GarminConnectTooManyRequestsError"
            return _code_form(pending_id, status=400, error=(
                f"<div class=err><strong>{T('Garmin is busy checking codes.')}</strong> "
                f"{T('Wait a minute, then press Continue again with the same code.')}</div>" if slow else
                f"<div class=err><strong>{T('That code wasn&rsquo;t accepted.')}</strong>"
                f"{T(' Check it against the latest one Garmin sent and type it again. If you asked for more than one, only the newest works.')}</div>"))
        if flow and oauth.expired(flow):
            return _request_expired(flow)
        return _password_form(flow, email=pending.get("email", ""), status=400, notice=(
            f"<div class=err><strong>{T('That code wasn&rsquo;t accepted.')}</strong>"
            f"{T(' Sign in again below and Garmin will send you a new code.')}</div>"))
    return _finish(request, client, pending["email"], flow, mfa=True,
                   took=pending.get("took"))


# Mail to support@daash.run: Resend receives it and posts here, and it goes
# on to the inbox that answers it (support_mail).
@mcp.custom_route("/mail/inbound", methods=["POST"])
async def mail_inbound(request: Request) -> Response:
    body = await request.body()
    headers = {k.lower(): v for k, v in request.headers.items()}
    status, outcome = await anyio.to_thread.run_sync(support_mail.handle, body, headers)
    return Response(outcome, status_code=status, media_type="text/plain")


# Garmin's official API (official.py), for preview accounts while it is built.
# The preview tool hands out a sealed link to /official/start; Garmin sends the
# person back to /official/callback; Garmin pushes their data to /official/push.
@mcp.custom_route("/official/start", methods=["GET"])
async def official_start(request: Request) -> Response:
    if not official.configured():
        return page("Not set up", "<div class=err>Garmin's official API isn't set up on this server yet.</div>")
    target = official.authorize_url(request.query_params.get("t", ""))
    if target is None:
        return page("Link expired", "<h1>That link has expired</h1><p>Ask Claude for a new one: "
                    "they last 15 minutes.</p>")
    return RedirectResponse(target, status_code=302)


@mcp.custom_route("/official/signup", methods=["GET"])
async def official_signup(request: Request) -> Response:
    """From Connect your Garmin to Garmin's own approval page, with the connector's request carried along."""
    flow = request.query_params.get("flow", "")
    if not (OAUTH_ENABLED and official.configured()) or OAUTH_PROVIDER.pending(flow) is None:
        return _request_expired(flow)
    if not _official_open() and request.query_params.get("again") != "1":
        # A Continue with Garmin button from before the pause, or a bookmark.
        analytics.capture("garmin_sign_in_paused", None, _with_source(request, {}))
        return page("Connect with your password", f"""<h1>Connect with your Garmin password</h1>
            <p>Connecting on Garmin&rsquo;s own page is paused for new accounts for a few days, while
            Garmin reviews Daash. Your Garmin email and password work the same way, and Daash never
            keeps the password.</p>
            <a class=button href="{_connect_url(flow)}&amp;usual=1">Continue with your password</a>
            <p class=fine>Connected on Garmin&rsquo;s page before?
            <a href="/official/signup?flow={quote(flow, safe='')}&amp;again=1">Continue with Garmin Connect™</a></p>""")
    via = request.query_params.get("via", "")
    analytics.capture("garmin_sign_in_started", None, _with_source(request, {
        **({"via": via} if via in GARMIN_INSTEAD_WHY else {}), **_signup_step(request)}))
    if request.query_params.get("again") != "1":
        # A new sign-up: watched until it comes back (signup_guard).
        await anyio.to_thread.run_sync(signup_guard.started, _flow_mark(flow), OFFICIAL_SIGNUPS_SWITCH)
    response = RedirectResponse(official.signup_url(flow), status_code=302)
    response.set_cookie(FLOW_COOKIE, _flow_mark(flow), max_age=1800, httponly=True,
                        secure=request.url.scheme == "https", samesite="lax")
    return response


async def _signup_callback(request: Request, code: str, state: str, flow: str) -> Response:
    """Back from Garmin's page during a sign-up: make or find the account, then the Allow page."""
    retry = f'<a class=button href="/official/signup?flow={quote(flow, safe="")}">Try again with Garmin Connect™</a>'
    if not code:
        analytics.capture("garmin_declined", None, _with_source(request, {}))
        await anyio.to_thread.run_sync(lambda: signup_guard.finished(
            _flow_mark(flow), False, OFFICIAL_SIGNUPS_SWITCH, "sent back from Garmin's page without approval"))
        usual = "" if OAUTH_PROVIDER.listed(flow) else _usual_way(flow)
        return page("Not connected", f"""<h1>Not connected</h1><p>Garmin didn't share access, so nothing
                    changed and nothing was kept.</p>{retry}{usual}""")
    try:
        approval = await anyio.to_thread.run_sync(official.finish_signup, code, state)
    except official.OfficialError as exc:
        await anyio.to_thread.run_sync(lambda: signup_guard.finished(
            _flow_mark(flow), False, OFFICIAL_SIGNUPS_SWITCH, "approved, but finishing with Garmin failed"))
        return page("Not connected", f"<div class=err>{html.escape(str(exc))}</div>{retry}")
    except (OSError, ValueError, KeyError) as exc:
        log.warning("official sign-up failed: %s", type(exc).__name__)
        await anyio.to_thread.run_sync(lambda: signup_guard.finished(
            _flow_mark(flow), False, OFFICIAL_SIGNUPS_SWITCH, "approved, but Garmin couldn't be reached to finish"))
        return page("Not connected", "<div class=err>Garmin couldn't be reached to finish connecting. "
                    f"Try again in a minute.</div>{retry}")
    await anyio.to_thread.run_sync(lambda: signup_guard.finished(_flow_mark(flow), True, OFFICIAL_SIGNUPS_SWITCH))
    if approval.new:
        # Everything is new to someone just connecting.
        await store.store_async(store.claim_news, approval.user_token, NEWS_VERSION)
    analytics.capture("garmin_approved", None, _with_source(request, {
        "new": approval.new,
        "same_browser": request.cookies.get(FLOW_COOKIE) == _flow_mark(flow),
        "workouts": "unknown" if approval.permissions is None else "WORKOUT_IMPORT" in approval.permissions}))
    staged = OAUTH_PROVIDER.stage(approval.flow, approval.user_token)
    if not staged:
        return _request_expired(approval.flow)
    consent_token, parked = staged
    now = time.time()
    for stale in [t for t, at in _GARMIN_CONSENTS.items() if at < now - 3600]:
        _GARMIN_CONSENTS.pop(stale, None)
    _GARMIN_CONSENTS[consent_token] = now
    if oauth.native_app(parked):
        # Daash's own phone app: nothing to approve. With an email on file it
        # goes straight back to the app; without one, the email step alone,
        # whose Continue then hands back through /oauth/consent.
        if (await store.store_async(store.email_for, approval.user_token)) is not None:
            _official_connected(request, approval.user_token, parked, returning=True)
            _GARMIN_CONSENTS.pop(consent_token, None)
            destination = OAUTH_PROVIDER.approve(consent_token)
            if destination:
                return RedirectResponse(destination, status_code=303)
            return _consent_expired()
        return _native_email_page(consent_token)
    return _consent_page(consent_token, parked, garmin=True, phone=_device(request).get("device") == "phone",
                         system=_device(request).get("os", ""), ask_email=(await store.store_async(store.email_for, approval.user_token)) is None)


@mcp.custom_route("/official/callback", methods=["GET"])
async def official_callback(request: Request) -> Response:
    if not official.configured():
        return page("Not set up", "<div class=err>Garmin's official API isn't set up on this server yet.</div>")
    code, state = request.query_params.get("code", ""), request.query_params.get("state", "")
    flow = official.signup_flow(state) if state else None
    if flow and OAUTH_ENABLED:
        return await _signup_callback(request, code, state, flow)
    if not code:
        return page("Not connected", "<h1>Not connected</h1><p>Garmin didn't share access, so nothing "
                    "changed. Ask Claude for a new link to try again.</p>")
    try:
        await anyio.to_thread.run_sync(official.finish, code, state)
    except official.OfficialError as exc:
        return page("Not connected", f"<div class=err>{html.escape(str(exc))}</div>")
    except (OSError, ValueError, KeyError) as exc:
        log.warning("official sign-in failed: %s %s", type(exc).__name__, exc if isinstance(exc, KeyError) else "")
        return page("Not connected", "<div class=err>Garmin couldn't be reached to finish connecting. "
                    "Ask Claude for a new link and try again.</div>")
    _first_prompts_shown(None, "official_page")
    # The language for the app line only: no switch here, as its links would replay Garmin's one-use code.
    i18n.follow(request)
    return page(T("Connected"), f"<h1>{T('Connected to Garmin')}</h1><p>"
                + T("Daash is linked to Garmin's official API. You can close this page and go back to your chat.")
                + "</p>" + _first_prompts_card("official_page")
                + _app_link_block("official_page", quiet=True))


@mcp.custom_route("/official/push/{key}", methods=["POST"])
async def official_push(request: Request) -> Response:
    if not official.configured() or not hmac.compare_digest(request.path_params["key"], official.push_key()):
        return Response("not found", status_code=404)
    body = await _body_up_to(request, official.MAX_PUSH_BYTES)
    if body is None:
        return Response("too large", status_code=413, media_type="text/plain")
    # Garmin wants the 200 before any processing, within 30 seconds, so the
    # data is kept after the answer has gone. With the worker beside this
    # process (production), the push only becomes jobs here and the worker
    # reads it, FIT files included (Dec 13: a file decoded on a thread here
    # slowed every request). Without one, nothing would run the jobs, so it's
    # read on a thread as before.
    if separate_worker():
        later = BackgroundTask(store.store_async, official.queue_push, body)
    else:
        later = BackgroundTask(anyio.to_thread.run_sync, official.handle_push, body)
    return Response("ok", media_type="text/plain", background=later)


async def _body_up_to(request: Request, limit: int) -> bytes | None:
    """The request's body, or None once it's past `limit` bytes (read no further)."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        return None
    parts, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        parts.append(chunk)
    return b"".join(parts)


@mcp.custom_route("/health", methods=["GET"])
async def health(request: Request) -> Response:
    # The deployed commit, for the daily "Live is behind main" check (live-behind-main.yml).
    # main is public, so the commit says nothing that isn't already there.
    return HTMLResponse("ok", headers={"X-Daash-Version": version(), "Cache-Control": "no-store"})


@mcp.custom_route("/health/deep", methods=["GET"])
async def health_deep(request: Request) -> Response:
    """For an outside uptime monitor: ok only if the database takes a write.

    /health stays as it is: it answers for the watchdog, and a full disk is not
    something a restart fixes, so the watchdog must not act on this one.
    """
    # ?fail=1 answers as a failed write would: for proving an uptime monitor alerts (Dec 4).
    ok = request.query_params.get("fail") != "1" and await anyio.to_thread.run_sync(store.write_probe)
    return Response("ok" if ok else "database cannot write", status_code=200 if ok else 503, media_type="text/plain",
                    headers={"Cache-Control": "no-store"})


# A crew's own page: its week for anyone with the link the crew's starter
# turned on. The same card the chat draws, run as a page of its own, with the
# week written into it so it shows at once. Kept out of search engines,
# caches and referrer headers; no analytics, no cookies, nothing from
# anywhere else.
_UI_DIR = Path(__file__).parent / "ui"
_CREW_PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "connect-src 'self'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'"
    ),
}
CREW_PAGE_PROMO = {
    "kicker": "Daash",
    "heading": "Got a Garmin? Let Daash fill in your runs.",
    "text": ("Daash is a free running coach in Claude or ChatGPT. It plans your training, puts every "
             "session on your watch, and adds your easy and long runs to the crew for you."),
    "link": "Get Daash, free",
    "url": "https://daash.run/?utm_source=crew-page&utm_medium=link&utm_campaign=crews",
    "more": "How crews work",
    "more_url": "https://daash.run/crews?utm_source=crew-page&utm_medium=link&utm_campaign=crews",
}


def _crew_page_week(request: Request) -> dict[str, Any] | None:
    from datetime import date as _date

    raw = request.query_params.get("week_of") or ""
    try:
        week_of = _date.fromisoformat(raw) if raw else None
    except ValueError:
        week_of = None
    return crews.public_week(request.path_params.get("link", ""), week_of)


@mcp.custom_route("/crew/{link}", methods=["GET"])
async def crew_page(request: Request) -> Response:
    card = await anyio.to_thread.run_sync(_crew_page_week, request)
    if card is None:
        return Response(
            "<!doctype html><meta charset=utf-8><meta name=robots content=noindex>"
            "<meta name=viewport content=\"width=device-width,initial-scale=1\"><title>Daash crew</title>"
            "<body style=\"font:16px/1.5 system-ui,sans-serif;max-width:520px;margin:15vh auto;padding:0 16px\">"
            "<p>This crew page isn't available. The link may have been turned off or replaced: "
            "ask the crew for the new one.</p>",
            status_code=404, media_type="text/html", headers=_CREW_PAGE_HEADERS,
        )
    if request.query_params.get("format") == "json":
        return Response(json.dumps(card), media_type="application/json", headers=_CREW_PAGE_HEADERS)
    config = json.dumps({"card": card, "promo": CREW_PAGE_PROMO}).replace("<", "\\u003c")
    view = (_UI_DIR / "crew.html").read_text(encoding="utf-8")
    view = view.replace(
        "<title>Daash crew</title>",
        "<title>Daash crew</title><meta name=robots content=\"noindex, nofollow\">"
        f"<script>window.__CREW_PAGE__ = {config};</script>",
        1,
    )
    return HTMLResponse(view, headers=_CREW_PAGE_HEADERS)


# People without Daash add their easy runs on the crew's page. JSON only:
# a browser won't send JSON to another site's address without asking it
# first, so another page can't make these requests for someone. Paced per
# address, on top of the PIN's own lock.
_CREW_WRITES: dict[str, list[float]] = BoundedDict(20000)
_CREW_WRITE_LIMIT = 60          # changes an hour from one address
_CREW_JOIN_LIMIT = 10           # people added an hour from one address


def _crew_paced(address: str, kind: str, limit: int) -> bool:
    now = time.time()
    key = f"{kind}|{address}"
    recent = [t for t in _CREW_WRITES.get(key, []) if t > now - 3600]
    recent.append(now)
    _CREW_WRITES[key] = recent
    if len(_CREW_WRITES) > 5000:
        for old in sorted(_CREW_WRITES, key=lambda k: _CREW_WRITES[k][-1])[:1000]:
            _CREW_WRITES.pop(old, None)
    return len(recent) > limit


def _crew_answer(body: dict[str, Any], status: int = 200) -> Response:
    return Response(json.dumps(body), status_code=status, media_type="application/json", headers=_CREW_PAGE_HEADERS)


@mcp.custom_route("/crew/{link}/runner", methods=["POST"])
async def crew_runner(request: Request) -> Response:
    """Add yourself, sign in, read or change your runs, or take yourself off: one address, an action each."""
    if "application/json" not in request.headers.get("content-type", ""):
        return _crew_answer({"error": "JSON only."}, 415)
    try:
        body = await request.json()
    except ValueError:
        return _crew_answer({"error": "That wasn't JSON."}, 400)
    if not isinstance(body, dict):
        return _crew_answer({"error": "That wasn't JSON."}, 400)
    address = _client_address(request)
    action = str(body.get("action") or "")
    if _crew_paced(address, "write", _CREW_WRITE_LIMIT) or (action == "add" and _crew_paced(address, "add", _CREW_JOIN_LIMIT)):
        return _crew_answer({"error": "Too many changes from here. Try again in an hour."}, 429)
    link = request.path_params.get("link", "")
    token = body.get("token")

    def run() -> dict[str, Any] | None:
        if action == "add":
            return crews.add_runner(link, body.get("name"), body.get("pin"), body.get("usual"), club=body.get("club") is True)
        if action == "sign_in":
            return crews.runner_sign_in(link, body.get("id"), body.get("pin"))
        if action == "mine":
            return crews.runner(link, token)
        if action == "update":
            club = body.get("club")
            return crews.update_runner(link, token, body.get("usual"), body.get("changes"), bool(body.get("still_running")),
                                       club=club if isinstance(club, bool) else None)
        if action == "remove":
            crews.remove_runner(link, token)
            return {"removed": True}
        return None

    try:
        answer = await anyio.to_thread.run_sync(run)
    except crews.Locked as exc:
        return _crew_answer({"error": str(exc)}, 429)
    except crews.CrewError as exc:
        return _crew_answer({"error": str(exc)}, 400)
    if answer is None:
        return _crew_answer({"error": "Unknown action."}, 400)
    return _crew_answer(answer)


@mcp.custom_route("/stats", methods=["GET"])
async def stats(request: Request) -> Response:
    """How many people used this in the last 30 days, and have ever connected, for the front page.

    Public on purpose: it is the number the site quotes, and it is all this
    returns. No emails, no tokens, no per-person anything. The CORS header is
    what lets a page on another host read it.
    """
    now = time.time()
    if now - _STATS_CACHE["at"] > _STATS_TTL:
        _STATS_CACHE["body"] = json.dumps({
            "active_30d": (await store.store_async(store.count_active, 30)),
            # Everyone connected now plus everyone who has connected since Nov 13
            # and left. PostHog's own count started late and undercounted (418
            # against the server's 423 active in 30 days), so the server's
            # record is the one to trust.
            "connected_ever": (await store.store_async(store.count_people_since, 0)),
        })
        _STATS_CACHE["at"] = now
    return Response(
        _STATS_CACHE["body"],
        media_type="application/json",
        headers={
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": f"public, max-age={_STATS_TTL}",
        },
    )


# --------------------------------------------------------------------------
# Binding each MCP request to its owner
# --------------------------------------------------------------------------


@functools.lru_cache(maxsize=4)
def _preview_accounts(configured: str) -> frozenset[str]:
    """Fingerprints of the accounts in GARMIN_MCP_PREVIEW.

    The addresses are only ever read from the secret and compared as
    fingerprints, the same way sign-in recognises a returning person; none is
    stored.
    """
    return frozenset(
        store.email_fingerprint(entry)
        for entry in configured.split(",")
        if "@" in entry
    )


def _preview_for(user: store.User) -> bool:
    """Whether this account sees preview features.

    GARMIN_MCP_PREVIEW is either a switch for everyone ("on") or a comma
    separated list of Garmin sign-in addresses. Unset, nobody does.
    """
    if preview.switched_on_for_everyone():
        return True
    configured = os.environ.get("GARMIN_MCP_PREVIEW", "").strip()
    return bool(configured and user.email_hash and user.email_hash in _preview_accounts(configured))


_METADATA_LINK = re.compile(rb'resource_metadata="[^"]*"')


def _named_metadata_url(path: str = oauth.LISTED_PATH) -> str:
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    return f"{base}/.well-known/oauth-protected-resource{path}"


def _pointing_at_named(send: Any, path: str = oauth.LISTED_PATH) -> Any:
    """Answer a 401 at a named address (listed, password) with its own metadata link.

    The SDK's link names the server's root resource. A client that followed it
    would ask for a token for the root, and its sign-in would not be known to
    have come from that address.
    """
    async def wrapped(message: Any) -> None:
        if message.get("type") == "http.response.start" and message.get("status") == 401:
            link = f'resource_metadata="{_named_metadata_url(path)}"'.encode()
            message = {**message, "headers": [
                (k, _METADATA_LINK.sub(link, v) if k.lower() == b"www-authenticate" else v)
                for k, v in message.get("headers", [])]}
        await send(message)
    return wrapped


@mcp.custom_route(f"/.well-known/oauth-protected-resource{oauth.LISTED_PATH}", methods=["GET", "OPTIONS"])
@mcp.custom_route(f"/.well-known/oauth-protected-resource{oauth.PASSWORD_PATH}", methods=["GET", "OPTIONS"])
@mcp.custom_route(f"/.well-known/oauth-protected-resource{oauth.MCP_PATH}", methods=["GET", "OPTIONS"])
async def listed_resource_metadata(request: Request) -> Response:
    """RFC 9728 metadata for a named address: the same authorization server, its own resource name.

    /mcp too (Nov 27): RFC 9728 has clients look for /mcp's metadata at
    /.well-known/oauth-protected-resource/mcp first. That answered 404, and
    they fell back to the root's; now the first place they look answers.
    """
    from starlette.responses import JSONResponse

    cors = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET, OPTIONS",
            "Access-Control-Allow-Headers": "*"}
    if request.method == "OPTIONS":
        return Response(status_code=204, headers=cors)
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    path = request.url.path.rstrip("/")
    named = next((p for p in oauth.NAMED_PATHS if path.endswith(p)), oauth.MCP_PATH)
    return JSONResponse({
        "resource": f"{base}{named}",
        "authorization_servers": [f"{base}/"],
        "bearer_methods_supported": ["header"],
        "resource_name": "Daash",
    }, headers=cors)


# OpenAI's Apps directory checks Daash owns this host by fetching its token
# here, as plain text. The token is public by design: it proves nothing alone.
OPENAI_APPS_CHALLENGE = "7FrcPNgiDeHE-Sac2sGq2fFmdmHOoiZosLQkUI0q7Nc"


@mcp.custom_route("/.well-known/openai-apps-challenge", methods=["GET"])
async def openai_apps_challenge(request: Request) -> Response:
    """The OpenAI Apps directory's domain check: the token alone, as plain text."""
    return Response(OPENAI_APPS_CHALLENGE, media_type="text/plain")


# Directories (Glama, and others like it) check a server every hour by
# connecting with no sign-in and listing its tools. The real address answers
# that with 401, as it must: the 401 is what makes Claude and ChatGPT show the
# Garmin sign-in. So directories get this address instead. It lists the tools
# and introduces the server, and nothing else: no Garmin session is ever
# behind it, and a tool call says where to connect.
DIRECTORY_PATH = "/directory/mcp"
async def _watch_token(scope: Any, receive: Any, send: Any, app: Any) -> None:
    """Pass a token request through, and count the ones refused.

    connector_token_issued says an app collected its sign-in; a refusal here
    says it tried and was turned away, and why. Without either after a
    connection, the app never came back for it at all.
    """
    body, messages = b"", []
    while True:
        message = await receive()
        messages.append(message)
        body += message.get("body", b"")
        if message.get("type") != "http.request" or not message.get("more_body"):
            break

    from urllib.parse import parse_qs, quote as _quote, unquote

    form = {k: v[0] for k, v in parse_qs(body.decode("utf-8", "replace")).items()}
    header = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k.lower() == b"authorization"), "")
    if header.lower().startswith("basic "):
        # OAuth lets a client send its id and secret in the Basic header alone
        # (RFC 6749 2.3.1), and that's the default for one that registered
        # without saying (RFC 7591 2). The SDK reads the id only from the form,
        # and a client it registered without a method is down for sending the
        # secret there too: Glama was refused for each on Oct 27. Copied into
        # the form, either way reads.
        try:
            named, _, secret = base64.b64decode(header[6:].strip()).decode("utf-8").partition(":")
            named, secret = unquote(named), unquote(secret)
        except (ValueError, UnicodeDecodeError):
            named = secret = ""
        added = b""
        if named and not form.get("client_id"):
            form["client_id"] = named
            added += b"&client_id=" + _quote(named, safe="").encode()
        if secret and not form.get("client_secret"):
            added += b"&client_secret=" + _quote(secret, safe="").encode()
        if added:
            body = (body + added) if body else added[1:]
            messages = [{"type": "http.request", "body": body, "more_body": False}]
            scope = {**scope, "headers": [(k, str(len(body)).encode() if k.lower() == b"content-length" else v)
                                          for k, v in scope.get("headers", [])]}

    async def replay() -> Any:
        return messages.pop(0) if messages else await receive()

    said: dict[str, Any] = {"status": 0, "body": b""}

    async def watched(message: Any) -> None:
        if message.get("type") == "http.response.start":
            said["status"] = message.get("status", 0)
        elif message.get("type") == "http.response.body" and said["status"] >= 400 and len(said["body"]) < 4096:
            said["body"] += message.get("body", b"")
        await send(message)

    await app(scope, replay, watched)
    if said["status"] < 400:
        return
    try:
        error = json.loads(said["body"] or b"{}")
    except ValueError:
        error = {}
    client_id = form.get("client_id") or ""
    analytics.capture("connector_token_failed", None, {
        "status": said["status"],
        "grant_type": form.get("grant_type"),
        "error": error.get("error") if isinstance(error, dict) else None,
        "reason": (str(error.get("error_description") or "")[:120] or None) if isinstance(error, dict) else None,
        "client": oauth.app_for_client(client_id) if client_id else None,
    })


# What a directory may ask without signing in. Anything else is refused.
_DIRECTORY_EMPTY = {"resources/list": "resources", "resources/templates/list": "resourceTemplates",
                    "prompts/list": "prompts"}


async def _directory_answer(message: Any) -> dict[str, Any] | None:
    """One JSON-RPC reply from the directory address; None for a notification."""
    from . import __version__

    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "id" not in message:
        return None
    method, ident = message["method"], message["id"]
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/") or server_mod.SITE
    connect = f"To use Daash, add {base}/mcp as a connector and sign in with Garmin."
    if method == "initialize":
        asked = (message.get("params") or {}).get("protocolVersion")
        result: dict[str, Any] = {
            "protocolVersion": asked if isinstance(asked, str) and asked else "2025-06-18",
            "capabilities": {"tools": {"listChanged": False}, "resources": {}, "prompts": {}},
            "serverInfo": {"name": "daash", "title": "Daash", "version": __version__,
                           "websiteUrl": server_mod.WEBSITE,
                           "icons": [{"src": f"{server_mod.SITE}/icon-512.png", "mimeType": "image/png",
                                      "sizes": ["512x512"]}]},
            "instructions": f"This address only lists Daash's tools, for directories. {connect}",
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        tools = await mcp.list_tools()
        result = {"tools": [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools]}
    elif method in _DIRECTORY_EMPTY:
        result = {_DIRECTORY_EMPTY[method]: []}
    elif method == "tools/call":
        result = {"isError": True, "content": [{"type": "text", "text": (
            f"This is Daash's directory address, which can't reach anyone's Garmin. {connect}")}]}
    else:
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"{method} needs sign-in. {connect}"}}
    return {"jsonrpc": "2.0", "id": ident, "result": result}


async def _directory(scope: Any, receive: Any, send: Any) -> None:
    """The directory address: initialize and tools/list without sign-in, as plain JSON."""
    from starlette.responses import JSONResponse

    cors = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "POST, OPTIONS",
            "Access-Control-Allow-Headers": "*"}
    method = scope.get("method")
    if method == "OPTIONS":
        await Response(status_code=204, headers=cors)(scope, receive, send)
        return
    if method != "POST":
        # Streamable HTTP lets a server refuse the GET stream; nothing is ever pushed from here.
        await Response(status_code=405, headers={**cors, "Allow": "POST"})(scope, receive, send)
        return
    body = b""
    while True:
        part = await receive()
        body += part.get("body", b"")
        if len(body) > 65536:
            await Response(status_code=413)(scope, receive, send)
            return
        if not part.get("more_body"):
            break
    try:
        parsed = json.loads(body or b"null")
    except ValueError:
        await JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
                           status_code=400, headers=cors)(scope, receive, send)
        return
    if isinstance(parsed, list):
        replies = [r for r in [await _directory_answer(m) for m in parsed[:20]] if r is not None]
        reply: Any = replies or None
    else:
        reply = await _directory_answer(parsed)
    if reply is None:
        await Response(status_code=202, headers=cors)(scope, receive, send)
        return
    await JSONResponse(reply, headers=cors)(scope, receive, send)


def _bearer(scope: Any) -> str:
    """The bearer token on a request, or an empty string."""
    for key, value in scope.get("headers", []):
        if key.lower() == b"authorization":
            header = value.decode("latin-1")
            return header[7:].strip() if header.lower().startswith("bearer ") else ""
    return ""


class NoIndex:
    """Keeps every page this server answers out of search results.

    The sign-in pages, the connector, the app and its API: none is a page to
    find in a search. A header rather than robots.txt, so a crawler that
    follows a link here still reads it and drops the page. Link previews
    (the app's) don't read it, so shared links keep their image.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        async def sending(message: Any) -> None:
            if message.get("type") == "http.response.start":
                message["headers"] = [*message.get("headers", []), (b"x-robots-tag", b"noindex, nofollow")]
            await send(message)

        await self.app(scope, receive, sending)


def connect_step_for(path: str, method: str, has_bearer: bool, status: int) -> str | None:
    """Which step of connecting a request is, or None for everything else.

    Nov 26: new ChatGPT connections fell to a few a day, and nothing was
    recorded before someone reached the sign-in page, so whether ChatGPT was
    trying and failing, or nobody was trying, couldn't be told apart.
    """
    path = path.rstrip("/") or "/"
    if path.startswith("/.well-known/oauth-protected-resource"):
        return "resource_metadata"
    if path.startswith("/.well-known/oauth-authorization-server") or path.startswith("/.well-known/openid-configuration"):
        return "server_metadata"
    if path == "/register" and method == "POST":
        return "register"
    if path == "/authorize":
        return "authorize"
    if path == "/token" and method == "POST":
        return "token"
    if (path == "/mcp" or path in oauth.NAMED_PATHS) and not has_bearer and status == 401:
        return "mcp_without_token"
    return None


def connect_client(user_agent: str) -> str:
    """The calling program's name from its User-Agent, and nothing else of it."""
    low = user_agent.lower()
    if "openai" in low or "chatgpt" in low:
        return "ChatGPT"
    if "claude" in low or "anthropic" in low:
        return "Claude"
    if not low:
        return "none"
    if low.startswith("mozilla"):
        return "browser"
    return re.sub(r"[^a-z0-9._-]", "", low.split("/", 1)[0].split(" ", 1)[0])[:30] or "other"


# The programs that connect most, by the name connect_client gives them. Anything else is "other" in an
# hourly count, which would otherwise have a row for every name a crawler makes up.
_CLIENTS_COUNTED = {"ChatGPT", "Claude", "browser", "none", "python-httpx", "openauth", "codex-mcp-client", "google", "undici",
                    "grok", "python", "node", "glama", "muse", "antigravity-client", "perplexity-mcp"}


def _known_client(client: str) -> str:
    return client if client in _CLIENTS_COUNTED else "other"


# The calling app's User-Agent for the request being answered (Dec 1), read in the middleware.
_REQUEST_AGENT: ContextVar[str] = ContextVar("daash_request_agent", default="")


def surface_of(*agents: str | None) -> dict[str, str]:
    """Where in the chat app a call came from, from its User-Agent (or the _meta ChatGPT sends
    with a call): web, mobile or desktop, and the app's version. Never the string itself.

    Cards drew for some ChatGPT people and not others (Dec 1) and tool_called couldn't say which
    surface they were on; this is for that, and for nothing else.
    """
    text = " ".join(a for a in agents if isinstance(a, str) and a)[:400]
    if not text:
        return {"surface": "unknown"}
    low = text.lower()
    if re.search(r"iphone|ipad|\bios\b|android|mobile", low):
        surface = "mobile"
    elif "electron" in low or "desktop" in low:
        surface = "desktop"
    elif low.startswith("mozilla") or "chrome/" in low or "safari/" in low or "firefox/" in low:
        surface = "web"
    elif re.search(r"macintosh|windows nt|x11", low):
        surface = "desktop"
    else:
        surface = "unknown"
    version = re.search(r"(?:chatgpt|claude|openai[\w-]*)[/ ](\d+(?:\.\d+){0,3})", low)
    return {"surface": surface, **({"app_version": version.group(1)[:20]} if version else {})}


class ConnectSteps:
    """A connect_step event for each request on the way to the sign-in page:
    the metadata reads, registering, /authorize, and /mcp asked without a
    token, with the answer's status and which app asked."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        has_bearer = headers.get(b"authorization", b"").lower().startswith(b"bearer ")
        status = [0]

        async def sending(message: Any) -> None:
            if message.get("type") == "http.response.start":
                status[0] = int(message.get("status", 0))
            await send(message)

        try:
            await self.app(scope, receive, sending)
        finally:
            with contextlib.suppress(Exception):
                self._note(scope, headers, has_bearer, status[0])

    @staticmethod
    def _note(scope: Any, headers: dict, has_bearer: bool, status: int) -> None:
        step = connect_step_for(scope.get("path", ""), scope.get("method", ""), has_bearer, status)
        if not step:
            return
        from urllib.parse import parse_qs

        if event_budget.routine_step(step, status):
            event_budget.count("connect_step", step=step, status=status,
                               client=_known_client(connect_client(headers.get(b"user-agent", b"").decode("latin-1"))))
            return
        props: dict[str, Any] = {
            "step": step, "status": status, "method": scope.get("method", ""),
            "client": connect_client(headers.get(b"user-agent", b"").decode("latin-1")),
            "path": (scope.get("path", "").rstrip("/") or "/")[:80],
        }
        if step == "authorize":
            query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
            redirect = (query.get("redirect_uri") or [""])[0]
            if redirect:
                props["app"] = oauth.app_for_redirect(redirect)
            props.update(_device(Request(scope)))
        props.update(_where(Request(scope)))
        analytics.capture("connect_step", None, props)


class AppCompression:
    """Gzip for the companion app's files and API answers, and nothing else.

    Nov 15: nothing was compressed, so a phone opening the app from a chat
    card downloaded 270KB of script and styles where 73KB would do. Only paths
    under /app: the chat connection (/mcp, /u/…) streams and is left alone.
    """

    def __init__(self, app: Any) -> None:
        from starlette.middleware.gzip import GZipMiddleware

        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=1024, compresslevel=6)

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        path = scope.get("path", "") if scope.get("type") == "http" else ""
        # The chat pilot's replies stream (Nov 27): never held back to be compressed.
        if (path == "/app" or path.startswith("/app/")) and not path.startswith("/app/api/chat"):
            await self.gzip(scope, receive, send)
        else:
            await self.app(scope, receive, send)


# Dec 13: the middleware's store calls run on a worker thread (store.store_async),
# never on the event loop. If one still finds the database locked after the web
# process's busy wait (GARMIN_MCP_WEB_BUSY_MS, 5 s), the request is answered 503
# with Retry-After instead of waiting longer; /health never reaches the store.
_BUSY_RETRY_AFTER = 5


class _StoreBusy(Exception):
    """The database stayed locked past the web process's busy wait."""


async def _db(fn: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        # Once, without store's retries on a locked database: here a request waits at most the
        # busy wait, then is told to try again.
        return await store.store_async(getattr(fn, "__wrapped__", fn), *args, **kwargs)
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc) or "busy" in str(exc):
            raise _StoreBusy(str(exc)) from exc
        raise


class SessionBinding:
    """Resolves /u/<token>/mcp to a Garmin session for the request's duration.

    Runs as middleware rather than inside the route so the context variable is
    set before the MCP machinery starts consuming the request body.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        try:
            await self._call(scope, receive, send)
        except _StoreBusy:
            # Raised only before the request reaches the app, so nothing has been sent yet.
            await Response("Daash is busy for a moment, try again in a few seconds.", status_code=503,
                           headers={"Retry-After": str(_BUSY_RETRY_AFTER)})(scope, receive, send)

    async def _call(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        named = scope.get("path", "").rstrip("/")
        if named == DIRECTORY_PATH:
            await _directory(scope, receive, send)
            return
        if OAUTH_ENABLED and named == "/token" and scope.get("method") == "POST":
            await _watch_token(scope, receive, send, self.app)
            return
        if OAUTH_ENABLED and named in oauth.NAMED_PATHS:
            # The address in the app directories, and the password link, are
            # this same endpoint. Only their sign-in differs, and clients
            # learn that from their metadata.
            scope = {**scope, "path": "/mcp", "raw_path": b"/mcp"}
            send = _pointing_at_named(send, named)

        for_app = scope.get("path", "").startswith(app_routes.API_PREFIX)
        if scope.get("path", "").startswith(app_routes.SIGN_IN_PREFIX):
            # Signing in is how a token is had, so it can't ask for one.
            await self.app(scope, receive, send)
            return
        if for_app:
            # The companion app's API: the same bearer tokens as /mcp, from the
            # same sign-in, checked here because no SDK stands in front of it.
            row = await _db(store.load_oauth_token, _bearer(scope), "access") if _bearer(scope) else None
            user_token = row["subject"] if row else None
            app = "Daash app"
            if not user_token or await _db(store.get_user, user_token) is None:
                await JSONResponse({"error": "Signed out."}, status_code=401)(scope, receive, send)
                return
        elif OAUTH_ENABLED:
            # Everyone shares one path; who is asking comes from the bearer
            # token the SDK has already verified, not from the URL.
            if scope.get("path", "").rstrip("/") != "/mcp":
                await self.app(scope, receive, send)
                return

            # Read the header rather than the SDK's auth context: add_middleware
            # wraps outermost, so this runs before that context is populated and
            # get_access_token() is always None here. The SDK still does the
            # enforcing — an unrecognised token falls through to its 401 below.
            header = ""
            for key, value in scope.get("headers", []):
                if key.lower() == b"authorization":
                    header = value.decode("latin-1")
                    break
            if not header.lower().startswith("bearer "):
                await self.app(scope, receive, send)
                return
            row = await _db(store.load_oauth_token, header[7:].strip(), "access")
            user_token = row["subject"] if row else None
            app = oauth.app_for_client(row["client_id"]) if row else None
            if not user_token:
                await self.app(scope, receive, send)
                return
        else:
            match = _PATH_RE.match(scope.get("path", ""))
            if not match:
                await self.app(scope, receive, send)
                return
            user_token = match.group("token")
            app = "Connector URL"

        user = await _db(store.get_user, user_token)
        if user is None:
            # The Garmin session behind this token is gone — disconnected, or
            # signed in again. The token outlived what it pointed at.
            await _db(store.delete_tokens_for_subject, user_token, reason="account_gone")
            _SESSIONS.pop(user_token, None)
            if OAUTH_ENABLED:
                # With its token now gone the SDK answers 401 invalid_token,
                # which Claude turns into a Reconnect button. A 404 here read
                # as a broken server instead.
                await self.app(scope, receive, send)
                return
            await Response("Unknown connector URL", status_code=404)(scope, receive, send)
            return

        now = time.time()
        if now - _TOUCHED.get(user_token, 0.0) > _TOUCH_EVERY:
            _TOUCHED[user_token] = now
            try:
                first = await _db(store.touch_user, user_token)
            except _StoreBusy:
                # A write the worker is holding up: bookkeeping, so the request goes on
                # and the touch is tried again on the next one.
                _TOUCHED.pop(user_token, None)
                first = False
            if first:
                stored_route = await _db(store.route_of, user_token)
                analytics.capture(
                    "first_tool_call",
                    user.email_hash or user_token,
                    {"account": user.email_masked,
                     "login_route": login_route(stored_route in store.NO_CONNECT_ROUTES, stored_route),
                     "account_provider": account_provider(user),
                     **({"client": app, "ai_client": app} if app else {}),
                     "hours_since_connect": hours_since_connect(user)},
                )

        today = time.strftime("%Y-%m-%d", time.gmtime(now))
        if _USED_ON.get(user_token) != today:
            _USED_ON[user_token] = today
            analytics.capture(
                "connector_used",
                user.email_hash or user_token,
                {"account": user.email_masked, "day": today, **({"app": app, "ai_client": app} if app else {}),
                 "account_provider": account_provider(user)},
            )

        token = use_session(session_for(user_token))
        preview_token = preview.use(_preview_for(user))
        alone = not await _db(store.has_connect, user_token)
        # The chat's hooks pace and count answers for a conversation; the
        # app's screens are not one, so they run without them.
        hook_token = (hooks.use(None, None) if for_app else
                      hooks.use(_after_tool_for(user_token, user, alone, app), _before_tool_for(user_token, alone, user, app)))
        crew_token = crews.use(crews.Member(crews.member_key(user_token, user.email_hash)))
        official_token = official.use(user_token)
        alone_token = server_mod.use_alone(alone)
        listed_token = server_mod.use_listed(named == oauth.LISTED_PATH)
        niggle_token = await server_mod.use_niggle_guide(None if for_app else user.email_hash or user_token)
        # Gemini, the Gemini CLI and Grok draw no cards: their answers ask for words instead.
        cards_token = server_mod.use_cards(app not in NO_CARDS)
        # Which chat app this is, for the links into the app it's given; the app's own screens aren't one.
        ai_token = server_mod.use_ai_client(None if for_app or not OAUTH_ENABLED else app)
        # The app's screens read "today" on the person's clock too (clock.py);
        # a tool call works its own out, in the server's call_tool.
        zone_token = clock.use(await server_mod._user_zone()) if for_app else None
        sent_token = sent_zone_token = None
        if for_app:
            # The phone's own date (X-Daash-Today) and time zone (X-Daash-Timezone) are read once here, so the Coach, Not
            # feeling 100% and every screen work from the same day (clock.person_today). Never logged or counted.
            sent_token = clock.use_sent(next((v.decode("latin-1") for k, v in scope.get("headers", [])
                                              if k.lower() == b"x-daash-today"), None))
            sent_zone_token = clock.use_sent_zone(next((v.decode("latin-1") for k, v in scope.get("headers", [])
                                                        if k.lower() == b"x-daash-timezone"), None))
        miles_token = app_routes.use_app_miles(await server_mod._in_miles()) if for_app else None
        agent_token = _REQUEST_AGENT.set(next((v.decode("latin-1") for k, v in scope.get("headers", [])
                                               if k.lower() == b"user-agent"), ""))
        # Where their data comes from (providers/): Garmin unless they chose
        # another provider that's registered.
        provider_token = providers.use(user.default_provider)
        try:
            await self.app(scope, receive, send)
        finally:
            providers.reset(provider_token)
            _REQUEST_AGENT.reset(agent_token)
            if miles_token is not None:
                app_routes.reset_app_miles(miles_token)
            if sent_zone_token is not None:
                clock.reset_sent_zone(sent_zone_token)
            if sent_token is not None:
                clock.reset_sent(sent_token)
            if zone_token is not None:
                clock.reset(zone_token)
            server_mod.reset_ai_client(ai_token)
            server_mod.reset_cards(cards_token)
            server_mod.reset_niggle_guide(niggle_token)
            server_mod.reset_listed(listed_token)
            server_mod.reset_alone(alone_token)
            official.reset(official_token)
            crews.reset(crew_token)
            hooks.reset(hook_token)
            preview.reset(preview_token)
            reset_session(token)


def build_app() -> Any:
    """Build the ASGI app, in whichever auth mode is configured.

    Both modes ship in one image so this can be turned on, and off again, with
    an environment variable rather than a rollback. The URL mode stays the
    default until the OAuth one has been run against a real client.
    """
    try:
        store.record_people()
    except Exception:  # noqa: BLE001 - a count must never stop the server starting
        log.exception("recording people for the count failed")
    try:
        noted = store.note_earlier_app_offers()
        if noted:
            log.info("counted %d people offered the app by the first-send mention", noted)
    except Exception:  # noqa: BLE001 - must never stop the server starting
        log.exception("noting earlier app offers failed")
    try:
        repaired = store.repair_password_on_official()
        if repaired:
            log.info("lifted the official-only mark from %d account(s) with a password session", repaired)
    except Exception:  # noqa: BLE001 - a repair must never stop the server starting
        log.exception("official-only repair failed")
    if not OAUTH_ENABLED:
        app = mcp.streamable_http_app(
            streamable_http_path=MCP_PATH,
            stateless_http=True,
            host=os.environ.get("GARMIN_MCP_HOST", "0.0.0.0"),
        )
        app.add_middleware(SessionBinding)
        app.add_middleware(NoIndex)
        app.add_middleware(AppCompression)
        app.add_middleware(stackwatch.LoopLagStart)  # loop_lag_ms_1m in server_heartbeat
        return app

    from mcp.server.auth.settings import (
        AuthSettings,
        ClientRegistrationOptions,
        RevocationOptions,
    )
    from pydantic import AnyHttpUrl

    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    if not base:
        raise RuntimeError(
            "GARMIN_MCP_BASE_URL must be set when GARMIN_MCP_OAUTH=1: it is the "
            "issuer identity in the OAuth metadata, and clients check it."
        )

    from mcp.server.auth.provider import ProviderTokenVerifier

    oauth.ensure_app_client()
    mcp._auth_server_provider = OAUTH_PROVIDER
    # The constructor derives this from the provider; attaching the provider
    # afterwards skips that, and a server with no verifier authenticates
    # nothing — it served unauthenticated requests happily until a test asked.
    mcp._token_verifier = ProviderTokenVerifier(OAUTH_PROVIDER)
    mcp.settings.auth = AuthSettings(
        issuer_url=AnyHttpUrl(base),
        resource_server_url=AnyHttpUrl(base),
        # Claude registers itself; there is no console to add clients by hand.
        client_registration_options=ClientRegistrationOptions(enabled=True),
        revocation_options=RevocationOptions(enabled=True),
        # Off by default today, which would accept a token minted for a
        # different resource. Nothing here wants that.
        validate_token_resource=True,
    )

    app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        host=os.environ.get("GARMIN_MCP_HOST", "0.0.0.0"),
    )
    app.add_middleware(SessionBinding)
    app.add_middleware(NoIndex)
    app.add_middleware(AppCompression)
    app.add_middleware(stackwatch.LoopLagStart)  # loop_lag_ms_1m in server_heartbeat
    app.add_middleware(ConnectSteps)  # outermost: sees the path before SessionBinding rewrites it
    return app


class RedactUserTokens(logging.Filter):
    """Keep connector URLs out of the logs.

    The path of every MCP request contains the user's token, and that token is
    the credential — the whole auth model is that holding the URL is holding the
    account. Uvicorn's access log wrote one to the log stream on every single
    tool call, where the hosting dashboard and any log drain could read it back.

    Access logging is off below; this is the second line of defence, for
    tracebacks and anything else that quotes a path.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        redacted = _PATH_RE_ANY.sub(r"/u/<redacted>/mcp", str(record.getMessage()))
        if redacted != str(record.getMessage()):
            record.msg, record.args = redacted, ()
        return True


def refuse_wrong_key() -> None:
    """Stop before serving anyone when the key can't open the stored sessions.

    Started with the wrong GARMIN_MCP_SECRET, the server would read everyone as
    signed out and drop their Claude and ChatGPT connections as they came back
    (_lapsed_in_use). Not starting leaves every stored session as it was, for
    the right key to open once it's set again (docs/RECOVERY.md).
    """
    checked, readable = store.key_check()
    if checked and not readable:
        log.critical("GARMIN_MCP_SECRET opens none of the %d newest stored sessions: not starting", checked)
        raise SystemExit(
            "GARMIN_MCP_SECRET can't open any stored session. Set the key the database was "
            "written with (docs/RECOVERY.md) rather than a new one: a new key signs everyone out."
        )


# ---------------------------------------------------------------- watchdog
# Nov 24: from 18 Nov the server froze for 10 to 40 minutes at a time, several
# times a day, until something restarted it (07:55-08:19 on 24 Nov, at the
# morning peak). A thread outside the event loop asks the server's own /health
# every WATCHDOG_EVERY seconds. After WATCHDOG_MISSES unanswered in a row it
# writes every thread's stack to the log (what the server was stuck on), sends
# server_frozen with the memory figures and a short summary of those stacks
# (Dec 13, stackwatch.py: the log is gone in ten minutes), and exits, so Fly starts it again in
# about a minute. It also sends server_health every WATCHDOG_REPORT_EVERY with
# the same figures, to say whether the machine needs more memory.
WATCHDOG_EVERY = 20
WATCHDOG_TIMEOUT = 10
WATCHDOG_MISSES = 4
# Starting takes about a minute (Uvicorn listening at 08:20:25 after 08:19:19).
WATCHDOG_GRACE = 240
WATCHDOG_REPORT_EVERY = 15 * 60
WATCHDOG_EXIT_CODE = 70


def memory_figures() -> dict[str, Any]:
    """The process's memory and the machine's, in MB, from /proc; nothing about anyone."""
    out: dict[str, Any] = {}
    with contextlib.suppress(OSError, ValueError):
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith(("VmRSS:", "VmHWM:")):
                out["rss_mb" if line.startswith("VmRSS") else "rss_peak_mb"] = round(int(line.split()[1]) / 1024)
    with contextlib.suppress(OSError, ValueError):
        info = {k.strip(): int(v.split()[0]) for k, v in (
            line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines() if ":" in line)}
        out["machine_total_mb"] = round(info["MemTotal"] / 1024)
        out["machine_available_mb"] = round(info["MemAvailable"] / 1024)
        if info.get("SwapTotal"):
            out["swap_used_mb"] = round((info["SwapTotal"] - info.get("SwapFree", 0)) / 1024)
    out["threads"] = threading.active_count()
    return out


def _probe_health() -> bool:
    url = f"http://127.0.0.1:{int(os.environ.get('PORT', '8000'))}/health"
    try:
        with urllib.request.urlopen(url, timeout=WATCHDOG_TIMEOUT) as response:
            return response.status == 200
    except Exception:  # noqa: BLE001 - any failure to answer is a miss
        return False


def watchdog_step(answered: bool, misses: int) -> tuple[int, bool]:
    """The misses in a row after one probe, and whether it's time to restart."""
    misses = 0 if answered else misses + 1
    return misses, misses >= WATCHDOG_MISSES


# Nov 24: Bart is emailed at every watchdog restart, straight away. If the
# email can't go before the exit, the restart is noted in the database and the
# next start sends it.
WATCHDOG_NOTE = "watchdog_restart"


def frozen_alert(at: float, misses: int, figures: Mapping[str, Any]) -> tuple[str, str]:
    """The email about one watchdog restart: subject and text, nothing about anyone."""
    when = datetime.fromtimestamp(at, ZoneInfo("Europe/London")).strftime("%a %d %b %H:%M")
    mem = (f"\nMemory: the server was using {figures['rss_mb']} MB; {figures.get('machine_available_mb', '?')} MB "
           f"of {figures.get('machine_total_mb', '?')} MB was free." if figures.get("rss_mb") else "")
    return (f"Daash froze and restarted ({when})",
            f"Daash stopped answering at about {when} (UK time): {misses} health checks in a row, "
            f"{misses * WATCHDOG_EVERY} seconds, went unanswered. The watchdog restarted it; it is back "
            f"in about a minute.\n{mem}\n\nWhat it was stuck on is in server_frozen in PostHog (stacks: "
            "each thread's top frames) and in the server's log at that time (run the \"Server error lines\" "
            "workflow).\n")


# Nov 25: memory climbed for 15 hours before the server froze and nobody knew.
# Past this an email goes at once, then every MEMORY_WARN_EVERY while it stays
# high (memwatch.py, checked every minute with the heartbeat).
MEMORY_WARN_MB = memwatch.WARN_MB
MEMORY_WARN_EVERY = memwatch.WARN_EVERY_S
# Past this the server restarts itself gracefully before the machine runs out.
MEMORY_GUARD_MB = memwatch.GUARD_MB
MEMORY_GUARD_EXIT = 75


def memory_alert(at: float, figures: Mapping[str, Any], sessions: int) -> tuple[str, str]:
    """The email about memory running high: subject and text, nothing about anyone."""
    when = datetime.fromtimestamp(at, ZoneInfo("Europe/London")).strftime("%a %d %b %H:%M")
    return (f"Daash memory is high: {figures.get('rss_mb')} MB ({when})",
            f"At {when} (UK time) the server was using {figures.get('rss_mb')} MB, with "
            f"{figures.get('machine_available_mb', '?')} MB of {figures.get('machine_total_mb', '?')} MB free "
            f"and {sessions} live sessions. Normal is 200-500 MB. At {MEMORY_GUARD_MB} MB it restarts "
            "itself gracefully (server_started, reason memory_guard) before the machine runs out. This "
            "email repeats every 2 hours while memory stays above "
            f"{MEMORY_WARN_MB} MB.\n\nThe Daash: System Health dashboard in PostHog shows the trend, and "
            "memory_profile events (from 600 MB, every 30 minutes) name the code where it grew.\n")


def disk_alert(at: float, figures: Mapping[str, Any]) -> tuple[str, str]:
    """The email about the data volume filling up: subject and text, nothing about anyone."""
    when = datetime.fromtimestamp(at, ZoneInfo("Europe/London")).strftime("%a %d %b %H:%M")
    return (f"Daash disk is {figures.get('disk_used_pct'):.0f}% full ({when})",
            f"At {when} (UK time) the data volume was {figures.get('disk_used_pct')}% full: "
            f"{figures.get('disk_free_mb')} MB free of {figures.get('disk_total_mb')} MB. When it reaches "
            "100% every write fails (sign-ins, tool calls, the app) until space is made; on 4 Dec that "
            "went unseen for over an hour. Extend it with `fly volumes extend` (no restart needed) and "
            f"look at what grew: the Garmin cache is capped, the official summaries are not. This repeats "
            f"every 12 hours while the volume stays above {memwatch.DISK_WARN_PCT:.0f}%.\n")


def write_alert(at: float) -> tuple[str, str]:
    """The email about the database refusing writes: subject and text, nothing about anyone."""
    when = datetime.fromtimestamp(at, ZoneInfo("Europe/London")).strftime("%a %d %b %H:%M")
    return (f"Daash cannot write to its database ({when})",
            f"At {when} (UK time) two checks in a row, a minute apart, could not write one small row to the "
            "database. Sign-ins, tool calls and the app are probably failing for everyone. The usual cause is a "
            "full disk: run `fly volumes list` and `fly volumes extend` (no restart needed). On 4 Dec this went "
            "unseen for over an hour. This email may arrive late if the disk is what stopped mail from being "
            "counted. It repeats every 2 hours.\n")


def _send_noted_restart() -> None:
    """On start: the email about a watchdog restart that couldn't go before the exit."""
    try:
        raw = store.get_setting(WATCHDOG_NOTE)
        if not raw:
            return
        note = json.loads(raw)
        subject, text = frozen_alert(note["at"], note["misses"], note.get("figures") or {})
        if support_mail.send_alert(subject, text):
            store.set_setting(WATCHDOG_NOTE, "")
    except Exception:  # noqa: BLE001 - an alert never stops the server starting
        log.exception("watchdog restart email failed")


def _restart_frozen(misses: int, started: float) -> None:
    import faulthandler

    log.error("Watchdog: /health unanswered %d times in a row; restarting. Thread stacks follow.", misses)
    with contextlib.suppress(Exception):
        faulthandler.dump_traceback(all_threads=True)
    at, figures = time.time(), {}
    with contextlib.suppress(Exception):
        figures = memory_figures()
    stacks: list[dict[str, Any]] = []
    with contextlib.suppress(Exception):
        stacks = stackwatch.summary()
    with contextlib.suppress(Exception):
        analytics.capture_now("server_frozen", "daash-server", {
            "misses": misses, "unanswered_s": misses * WATCHDOG_EVERY,
            "uptime_min": round((at - started) / 60), **figures,
            "stacks": stacks, "loop_stalled_s": round(stackwatch.LOOP_LAG.stalled_s(), 1),
            "$process_person_profile": False})
    with contextlib.suppress(Exception):
        store.set_setting(WATCHDOG_NOTE, json.dumps({"at": at, "misses": misses, "figures": figures}))
    with contextlib.suppress(Exception):
        store.set_setting(LAST_EXIT, "watchdog")
    with contextlib.suppress(Exception):
        if support_mail.send_alert(*frozen_alert(at, misses, figures)):
            store.set_setting(WATCHDOG_NOTE, "")
    os._exit(WATCHDOG_EXIT_CODE)


# -- heartbeat and server_started (Nov 25) ----------------------------------
# Every minute, from its own thread, the web process sends server_heartbeat to
# PostHog: memory, sessions, the Garmin pool, the cache and the minute's tool
# calls. A minute with no heartbeat is a minute the server was down, which is
# how the System Health dashboard counts uptime. server_started says why each
# start happened: a deploy (the version changed), a watchdog restart, a
# restart after a clean stop, or a crash (the last process never said it
# stopped: killed for memory, say).
HEARTBEAT_EVERY = 60
PROCESS_STARTED = time.time()
LAST_EXIT = "last_exit"
LAST_VERSION = "last_version"


def version() -> str:
    """The deployed commit: GARMIN_MCP_VERSION, set by the deploy workflow."""
    return (os.environ.get("GARMIN_MCP_VERSION") or os.environ.get("FLY_IMAGE_REF") or "unknown").strip()[:64]


def start_reason(last_exit: str | None, last_version: str | None, now_version: str) -> str:
    if last_exit == "watchdog":
        return "watchdog restart"
    if last_exit == "memory_guard":
        return "memory_guard"
    if last_version and now_version != "unknown" and last_version != now_version:
        return "deploy"
    if last_exit == "clean":
        return "restart"
    if last_exit is None and last_version is None:
        return "first start"
    return "crash"


def note_start() -> dict[str, Any]:
    """Work out why this start happened, record it, and send server_started."""
    now_version = version()
    last_exit = last_version = None
    with contextlib.suppress(Exception):
        last_exit = store.get_setting(LAST_EXIT) or None
        last_version = store.get_setting(LAST_VERSION) or None
    reason = start_reason(last_exit, last_version, now_version)
    with contextlib.suppress(Exception):
        store.set_setting(LAST_EXIT, "running")
        store.set_setting(LAST_VERSION, now_version)
    props = {"version": now_version, "reason": reason, "previous_version": last_version,
             "$process_person_profile": False}
    with contextlib.suppress(Exception):
        analytics.capture("server_started", "daash-server", props)
    log.info("Server started (%s), version %s", reason, now_version)
    return props


def note_clean_exit() -> None:
    with contextlib.suppress(Exception):
        store.set_setting(LAST_EXIT, "clean")


_CPU_LAST: list[tuple[int, int, int] | None] = [None]


def cpu_minute(stat: str | None = None) -> tuple[float | None, float | None]:
    """The machine's CPU busy share and steal share since the last call, in percent.

    On Fly a shared CPU that has used up its burst balance is held to its
    baseline, and inside the machine that shows as steal time."""
    try:
        fields = [int(x) for x in (stat or Path("/proc/stat").read_text()).splitlines()[0].split()[1:9]]
    except (OSError, ValueError, IndexError):
        return None, None
    user, nice, system, idle, iowait, irq, softirq, steal = fields
    now = (sum(fields), user + nice + system + irq + softirq, steal)
    last, _CPU_LAST[0] = _CPU_LAST[0], now
    if last is None or now[0] <= last[0]:
        return None, None
    span = now[0] - last[0]
    return round(100 * (now[1] - last[1]) / span, 1), round(100 * (now[2] - last[2]) / span, 2)


def heartbeat_once(figures: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """One server_heartbeat: the last minute's figures (telemetry.take starts the next)."""
    from . import garmin_cache
    from .gate import gate
    from .session import live_clients
    if figures is None:
        figures = {}
        with contextlib.suppress(Exception):
            figures = memory_figures()
    minute = telemetry.take()
    cpu, steal = cpu_minute()
    props = {
        "rss_mb": figures.get("rss_mb"),
        "free_mb": figures.get("machine_available_mb"),
        "garmin_clients_live": live_clients(),
        "cache_entries": garmin_cache.stats().get("rows"),
        "db_write_ok": figures.get("db_write_ok"),
        "disk_used_pct": figures.get("disk_used_pct"),
        "disk_free_mb": figures.get("disk_free_mb"),
        "backup": figures.get("backup"),  # off / ok / behind (backupwatch.py)
        "backup_lag_s": figures.get("backup_lag_s"),
        "cpu_pct_1m": cpu,
        "cpu_steal_pct_1m": steal,
        "loop_lag_ms_1m": stackwatch.LOOP_LAG.take(),
        "active_sessions": len(_SESSIONS),
        "pool_queue_depth": gate.queue_depth(),
        "pool_busy_workers": gate.busy_workers(),
        "cache_hits_1m": minute.get("cache_hits", 0),
        "cache_misses_1m": minute.get("cache_misses", 0),
        "garmin_calls_1m": minute.get("garmin_calls", 0),
        "garmin_timeouts_1m": minute.get("garmin_timeouts", 0),
        "garmin_retries_1m": minute.get("garmin_retries", 0),
        "garmin_429s_1m": minute.get("garmin_429s", 0),
        "signin_waits_1m": minute.get("signin_waits", 0),
        "tool_calls_1m": minute.get("tool_calls", 0),
        "tool_errors_1m": minute.get("tool_errors", 0),
        "p95_tool_ms_1m": round(minute["p95_tool_ms"]) if minute.get("p95_tool_ms") is not None else None,
        "version": version(),
        "uptime_s": round(time.time() - PROCESS_STARTED),
        "$process_person_profile": False,
    }
    analytics.capture("server_heartbeat", "daash-server", props)
    return props


def next_beat_in(now: float | None = None) -> float:
    """Seconds to a couple of seconds past the next minute. Beating on the
    minute, not every 60 s from whenever, means each clock minute gets exactly
    one beat, so uptime can be counted as minutes that had one."""
    now = time.time() if now is None else now
    return HEARTBEAT_EVERY - (now % HEARTBEAT_EVERY) + 2


_WATCH = memwatch.Watch()
_DISK = memwatch.DiskWatch()
_WRITES = memwatch.WriteWatch()
_LATENCY = memwatch.LatencyWatch(timeout_ms=_gate_mod.CALL_TIMEOUT_S * 1000)
_GUARD_TRIPPED = threading.Event()


_PROFILING = threading.Lock()


def memory_profile_once(rss: float, now: float) -> None:
    """Only with GARMIN_MCP_MEMORY_PROFILE=1: tracemalloc's 20 places that grew most, logged and
    sent as memory_profile. Runs off the vitals thread so the heartbeat never waits for it."""
    if not _PROFILING.acquire(blocking=False):
        return
    try:
        with contextlib.suppress(Exception):
            top = _WATCH.profile(rss, now)
            if top:
                from .session import live_clients
                log.warning("Memory profile at %s MB, %d Garmin clients alive; most growth in 30 min:\n  %s",
                            rss, live_clients(), "\n  ".join(top))
                analytics.capture("memory_profile", "daash-server", {
                    "rss_mb": rss, "garmin_clients_live": live_clients(), "sessions": len(_SESSIONS),
                    "top": top, "$process_person_profile": False})
    finally:
        _PROFILING.release()


def vitals_once(now: float | None = None, figures: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Every minute: memory checked (email, profile, guard), then the heartbeat."""
    now = time.time() if now is None else now
    if figures is None:
        figures = {}
        with contextlib.suppress(Exception):
            figures = memory_figures()
    rss = figures.get("rss_mb") or 0
    if _WATCH.should_warn(rss, now):
        with contextlib.suppress(Exception):
            support_mail.send_alert(*memory_alert(now, figures, len(_SESSIONS)))
    disk: dict[str, Any] = {}
    with contextlib.suppress(Exception):
        disk = memwatch.disk_figures(str(store.DB_PATH.parent))
    if disk and _DISK.should_warn(disk.get("disk_used_pct"), now):
        with contextlib.suppress(Exception):
            support_mail.send_alert(*disk_alert(now, disk))
    figures = {**figures, **disk}
    wrote = store.write_probe()
    if _WRITES.should_warn(wrote, now):
        with contextlib.suppress(Exception):
            support_mail.send_alert(*write_alert(now))
    figures["db_write_ok"] = wrote
    with contextlib.suppress(Exception):  # off-site backup: loud while it's off or behind (Dec 13)
        backup, send = backupwatch.WATCH.step(now, store.get_setting, store.set_setting)
        figures.update(backup)
        if send:
            support_mail.send_alert(*backupwatch.alert(now, backup))
    if wrote:
        uptime.ping("web")  # only when the server is well: silence is what the outside monitor alerts on
    if _WATCH.profile_on and not _PROFILING.locked():
        # Its own thread (Dec 14): a tracemalloc snapshot and compare can take minutes, and the
        # heartbeat below must never wait for it. One at a time; a minute with one running skips.
        threading.Thread(target=memory_profile_once, args=(rss, now), name="memory-profile", daemon=True).start()
    _LATENCY.note_timeouts(telemetry.peek("garmin_timeouts"), now)
    slow, p95_ms, calls = _LATENCY.should_warn(now)
    if slow:
        with contextlib.suppress(Exception):
            when = datetime.fromtimestamp(now, ZoneInfo("Europe/London")).strftime("%a %d %b %H:%M")
            at_timeout, garmin_timeouts = _LATENCY.timeout_counts(now)
            support_mail.send_alert(
                f"Daash is slow: p95 {p95_ms / 1000:.0f} s over the last hour ({when})",
                f"In the hour to {when} (UK time) the slowest 5% of {calls} tool calls took over "
                f"{p95_ms / 1000:.1f} s (the line is {memwatch.LATENCY_P95_MS / 1000:.0f} s), and "
                f"{_LATENCY.slow_people} people had a call that slow; the busiest one made "
                f"{_LATENCY.busiest_share:.0%} of the calls. Several people slow at once usually means Garmin "
                "is slow. The System Health dashboard has the hour by hour; this repeats every 2 hours while it "
                "stays slow. One person's long run of calls alone doesn't send this.\n"
                f"\nIn the last hour: {at_timeout} calls took {_gate_mod.CALL_TIMEOUT_S:.0f} s or longer, and "
                f"{garmin_timeouts} were Garmin timeouts. Mostly timeouts means Garmin; slow with few timeouts "
                "points at the server.\n")
    if _WATCH.should_restart(rss) and not _GUARD_TRIPPED.is_set():
        memory_guard_restart(figures)
    beat: dict[str, Any] = {}
    if analytics.enabled():
        beat = heartbeat_once(figures)
        if _CPU_HOT.should_sample(beat.get("cpu_pct_1m"), now):
            threading.Thread(target=cpu_hot_once, args=(beat.get("cpu_pct_1m"),), name="cpu-hot", daemon=True).start()
    return beat


# Dec 13: CPU at 66-99% for 5-25 minutes before the 10 and 13 Dec freezes, with
# few calls. At most once every 10 minutes while cpu_pct_1m stays >= 60 for two
# heartbeats, cpu_hot names the five stacks seen working most in 2 s.
_CPU_HOT = stackwatch.CpuHot()


def cpu_hot_once(cpu_pct: float | None, sample: Callable[..., dict[str, Any]] = stackwatch.sample) -> dict[str, Any]:
    props: dict[str, Any] = {}
    with contextlib.suppress(Exception):
        found = sample(polls=20, over=2.0, skip={threading.get_ident()})
        props = {"cpu_pct_1m": cpu_pct, **found, "loop_lag_ms_now": round(stackwatch.LOOP_LAG.stalled_s() * 1000),
                 "$process_person_profile": False}
        analytics.capture("cpu_hot", "daash-server", props)
    return props


def memory_guard_restart(figures: Mapping[str, Any]) -> None:
    """Memory past the guard: say so, then stop gracefully and exit non-zero so
    Fly starts the machine again (requests in flight finish first)."""
    import signal

    _GUARD_TRIPPED.set()
    log.error("Memory guard: %s MB is past %s MB; restarting gracefully", figures.get("rss_mb"), MEMORY_GUARD_MB)
    with contextlib.suppress(Exception):
        store.set_setting(LAST_EXIT, "memory_guard")
    with contextlib.suppress(Exception):
        analytics.capture_now("memory_guard", "daash-server", {**figures, "sessions": len(_SESSIONS),
                                                                  "$process_person_profile": False})
    with contextlib.suppress(Exception):
        when = datetime.now(ZoneInfo("Europe/London")).strftime("%a %d %b %H:%M")
        support_mail.send_alert(
            f"Daash restarted itself: memory reached {figures.get('rss_mb')} MB ({when})",
            f"At {when} (UK time) the server was using {figures.get('rss_mb')} MB, past the "
            f"{MEMORY_GUARD_MB} MB guard, so it restarted itself gracefully before the machine ran out. "
            "It is back in about a minute. Set GARMIN_MCP_MEMORY_PROFILE=1 to log where the memory goes (it can stall the server; leave it off normally).\n")
    os.kill(os.getpid(), signal.SIGTERM)
    # If the graceful stop hangs, go anyway; Fly starts it again.
    threading.Timer(90, lambda: os._exit(MEMORY_GUARD_EXIT)).start()


def _vitals_forever() -> None:
    while True:
        time.sleep(next_beat_in())
        try:
            vitals_once()
        except Exception:  # noqa: BLE001 - a missed beat shows as a gap, never a crash
            log.exception("heartbeat failed")


def _after_stop(sig: int, _frame: Any) -> None:
    """uvicorn hands the stop signal back once it has shut down gracefully:
    note a clean stop, or leave with the guard's code so Fly restarts it."""
    if _GUARD_TRIPPED.is_set():
        os._exit(MEMORY_GUARD_EXIT)
    note_clean_exit()
    raise SystemExit(0)


def _watchdog_forever(probe: Callable[[], bool] = _probe_health, sleep: Callable[[float], None] = time.sleep,
                      restart: Callable[[int, float], None] = _restart_frozen,
                      clock: Callable[[], float] = time.time) -> None:
    started = clock()
    _send_noted_restart()
    sleep(WATCHDOG_GRACE)
    misses, reported = 0, 0.0
    while True:
        if drain.state.draining:
            return  # stopping on purpose: /health answers 503 now, and that isn't a freeze
        misses, frozen = watchdog_step(probe(), misses)
        if frozen:
            restart(misses, started)
            return
        if misses:
            log.warning("Watchdog: /health unanswered (%d in a row)", misses)
        now = clock()
        if now - reported >= WATCHDOG_REPORT_EVERY:
            reported = now
            figures: dict[str, Any] = {}
            with contextlib.suppress(Exception):
                figures = memory_figures()
            with contextlib.suppress(Exception):
                analytics.capture("server_health", "daash-server", {
                    "uptime_min": round((now - started) / 60), **figures,
                    **backupwatch.WATCH.last,
                    # What memory goes on: live sessions and what they remember.
                    "sessions": len(_SESSIONS),
                    "remembered": sum(len(getattr(x, "_memo", ())) for x in list(_SESSIONS.values())),
                    "$process_person_profile": False})
        sleep(WATCHDOG_EVERY)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactUserTokens())
    began = time.monotonic()
    startup_step("key check", refuse_wrong_key)
    from . import loadfake
    loadfake.install_if_asked()  # load tests only; refuses in production

    # The tables, once, before anything reads them (Dec 13: _connect() used to make them on every
    # call). With the worker beside this process, this process's store calls wait at most
    # GARMIN_MCP_WEB_BUSY_MS (5 s) for a lock the worker holds; the worker keeps 30 s.
    startup_step("tables", lambda: store.init_db(web=separate_worker()))
    from . import pro
    if pro.mode() == "flag" or (welcome_enabled() and welcome_by_flag()):
        flags.warm()  # on its own thread: start-up doesn't wait for PostHog
    note_start()
    log.info("start-up: ready to serve after %.1f s", time.monotonic() - began)
    # Memory and the heartbeat, every minute, analytics or not (the memory
    # email and the guard don't depend on PostHog).
    threading.Thread(target=_vitals_forever, name="vitals", daemon=True).start()
    if os.environ.get("GARMIN_MCP_WATCHDOG", "on") != "off":
        threading.Thread(target=_watchdog_forever, name="watchdog", daemon=True).start()
    if separate_worker():
        # Background jobs run in their own process (worker.py, started by
        # supervise.py beside this one): this process only answers requests.
        signup_guard.on_pause = _signups_paused
        watch_activities(_enqueue_activities_arrived)
        threading.Thread(target=_load_note_forever, name="load-note", daemon=True).start()
    else:
        _start_background_threads()

    import signal
    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(ValueError):  # only from the main thread
            signal.signal(sig, _after_stop)
    # The worker (supervise.py) starts once this exists: see WEB_READY.
    with contextlib.suppress(OSError):
        WEB_READY.write_text(str(os.getpid()))
    # uvicorn behind drain.py: on SIGTERM/SIGINT new requests get 503 while
    # those in flight finish (up to 20 s), then held writes are flushed.
    drain.serve(
        build_app(),
        host=os.environ.get("GARMIN_MCP_HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
        # The request path is a credential. There is no way to keep an access
        # log that records paths without logging everyone's key.
        access_log=False,
    )
    # Back here without a signal (tests): a clean stop.
    if _GUARD_TRIPPED.is_set():
        os._exit(MEMORY_GUARD_EXIT)
    note_clean_exit()


# Dec 16: a deploy booted the new image nine times; eight died about a minute in, before the port
# opened, and everyone was cut off for 8.5 minutes. A start-up store step waits at most 30 s
# (store.BUSY_WAIT) for a lock; when something else on the machine held one longer, sqlite3 raised
# "database is locked", the process exited 1, and supervise.py then spent up to 20 s stopping the
# worker before the machine rebooted into the same race. Now a locked database at start-up is
# waited out (up to STARTUP_DB_WAIT_S), each step says how long it took, and a step that still
# fails says which one, in the log and in PostHog (server_start_failed), before the process ends.
STARTUP_DB_WAIT_S = float(os.environ.get("GARMIN_MCP_STARTUP_DB_WAIT_S", "180"))
# Written once start-up is done, just before the port opens; supervise.py starts the worker then,
# so the worker's own start-up writes never race this process's (supervise.WEB_READY).
WEB_READY = Path(os.environ.get("DAASH_WEB_READY", "/tmp/daash-web-ready"))


def _locked(exc: BaseException) -> bool:
    text = str(exc).lower()
    return isinstance(exc, sqlite3.OperationalError) and ("locked" in text or "busy" in text)


def startup_step(name: str, step: Callable[[], Any], *, wait_s: float | None = None,
                 pause_s: float = 2.0) -> Any:
    """Run one start-up step, waiting out a locked database, and log how long it took."""
    limit = STARTUP_DB_WAIT_S if wait_s is None else wait_s
    began = time.monotonic()
    tries = 0
    log.info("start-up: %s ...", name)
    while True:
        tries += 1
        try:
            result = step()
        except Exception as exc:  # noqa: BLE001
            spent = time.monotonic() - began
            if _locked(exc) and spent < limit:
                log.warning("start-up: %s: database locked after %.1f s (try %d); trying again",
                            name, spent, tries)
                time.sleep(pause_s)
                continue
            _startup_failed(name, spent, tries, exc)
            raise
        except SystemExit as exc:
            _startup_failed(name, time.monotonic() - began, tries, exc)
            raise
        spent = time.monotonic() - began
        log.info("start-up: %s done in %.1f s%s", name, spent, f" ({tries} tries)" if tries > 1 else "")
        return result


def _startup_failed(name: str, spent: float, tries: int, exc: BaseException) -> None:
    log.critical("START-UP FAILED at %s after %.1f s (%d tries): %s: %s",
                 name, spent, tries, type(exc).__name__, exc)
    with contextlib.suppress(Exception):  # sent before returning: the process is about to end
        analytics.capture_now("server_start_failed", "daash-server", {
            "step": name, "seconds": round(spent, 1), "tries": tries, "error": type(exc).__name__,
            "locked": _locked(exc), "version": version(), "$process_person_profile": False})


def separate_worker() -> bool:
    """True when supervise.py runs the background jobs in a worker process."""
    return os.environ.get("DAASH_WORKER") == "separate"


# How busy this process's Garmin pool is, written every few seconds for the
# worker on the same machine: it holds the history backfill back while people
# are waiting on Garmin (worker.py).
LOAD_NOTE = Path(os.environ.get("DAASH_LOAD_NOTE", "/tmp/daash-web-load.json"))
LOAD_NOTE_EVERY = 5


def _load_note_forever() -> None:
    from .gate import gate
    while True:
        with contextlib.suppress(Exception):
            part = LOAD_NOTE.with_suffix(".part")
            part.write_text(json.dumps({"queue": gate.queue_depth(), "busy": gate.busy_workers(),
                                        "workers": gate.workers, "at": time.time()}))
            os.replace(part, LOAD_NOTE)
        time.sleep(LOAD_NOTE_EVERY)


def _start_background_threads() -> None:
    """Everything in this process, as before the worker (DAASH_WORKER unset)."""
    threading.Thread(target=_keep_alive_forever, name="keep-alive", daemon=True).start()
    threading.Thread(target=_notify_forever, name="notifications", daemon=True).start()
    signup_guard.on_pause = _signups_paused
    threading.Thread(target=_guard_forever, name="signup-guard", daemon=True).start()
    threading.Thread(target=_plan_checks_forever, name="plan-checks", daemon=True).start()
    if WEEKLY_EMAIL and support_mail.can_send():
        threading.Thread(target=_weekly_email_forever, name="weekly-email", daemon=True).start()
    watch_activities(_activities_arrived)
    if welcome_enabled():
        threading.Thread(target=_welcome_email_forever, name="welcome-email", daemon=True).start()
    if analytics.enabled():
        threading.Thread(target=_signin_check_forever, name="signin-check", daemon=True).start()
    if official.configured():
        if backfill.ENABLED:
            threading.Thread(target=backfill.forever, name="official-history", daemon=True).start()
        # What Garmin's official API sent before Daash trimmed it on arrival.
        try:
            official_data.tidy()
        except Exception:  # noqa: BLE001 - a tidy-up never stops the server starting
            log.exception("official data tidy failed")


if __name__ == "__main__":
    main()
