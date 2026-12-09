"""Intervals.icu behind the provider interface: read-only, by OAuth (docs/providers/intervals.md).

A bridge for people whose watch (COROS, Suunto, Polar, Wahoo) syncs to
Intervals.icu. Daash reads their activities and wellness from there; it never
writes to Intervals.icu and never talks to Strava.

What Intervals.icu's API says (checked 9 Dec 2026 against
https://intervals.icu/api/v1/docs and the OAuth guide on its forum):

- Sign-in is OAuth 2: the person approves at /oauth/authorize, the code is
  swapped at /api/oauth/token within 2 minutes, and the answer carries the
  access token, the scopes they granted and their athlete id. There are no
  refresh tokens: the token lasts until they revoke it, and a new sign-in
  replaces it. DELETE /api/v1/disconnect-app revokes it.
- Scopes are comma-separated: Daash asks for ACTIVITY:READ,WELLNESS:READ only.
  The person can untick one; what they granted is stored and honoured.
- "0" in a path is the token's own athlete.
- An app gets 100 calls per person per day unless Intervals.icu raises it, so
  every read is remembered (IntervalsProvider.remembered) and a per-person
  budget stops calls before the limit. A 429 carries Retry-After, which is
  honoured. A Python-urllib User-Agent is refused by Intervals.icu's firewall,
  so requests name Daash.
- Activities that came to Intervals.icu from Strava come back as stubs (id,
  start, source and a `_note`), and Garmin-sourced ones are expected to go the
  same way before April 2027. A stub isn't an error: it means "sync your watch
  to Intervals.icu directly".

Settings (Fly secrets, never in the repository):
  INTERVALS_CLIENT_ID, INTERVALS_CLIENT_SECRET   the approved OAuth app
  INTERVALS_REDIRECT_URI   default https://daash.run/app/connect/intervals/callback
  INTERVALS_BASE_URL       default https://intervals.icu (tests point it at a stand-in)
Without the client id and secret, Connect stays off (can_connect false).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Mapping
from urllib.parse import urlencode

try:  # mcp >= 2.2 ships httpx2; older installs have httpx
    import httpx2 as httpx
except ImportError:  # pragma: no cover
    import httpx

from .base import Capability, Provider
from .catalog import ConnectError

log = logging.getLogger(__name__)

NAME = "intervals"
LABEL = "Intervals.icu"
SCOPES = ("ACTIVITY:READ", "WELLNESS:READ")
DEFAULT_REDIRECT = "https://daash.run/app/connect/intervals/callback"
USER_AGENT = "Daash/1.0 (+https://daash.run)"
TIMEOUT = 15.0

# Intervals.icu's limit is 100 calls per person per day. Daash stops at 80 so a
# day of heavy use, a restart that forgets the count, or a retry can't reach it.
DAILY_BUDGET = 80
# How long a read is answered from memory. Activities change when a watch
# syncs; wellness once a night. A call that would cross the budget is answered
# from an older copy when there is one.
ACTIVITIES_MEMORY = 15 * 60
WELLNESS_MEMORY = 60 * 60
# The person has this long to approve at Intervals.icu before the started
# sign-in is forgotten.
PENDING_SECONDS = 10 * 60
MAX_PENDING = 200

# What a stub is called in a sentence, by where Intervals.icu got it.
STUB_SOURCES = {"STRAVA": "Strava", "GARMIN_CONNECT": "Garmin Connect", "GARMIN": "Garmin Connect"}
SYNC_DIRECTLY = ("Intervals.icu can't share activities it got from {source}. "
                 "Sync your watch to Intervals.icu directly to see them in Daash.")


# -- errors -----------------------------------------------------------------------------------

class IntervalsError(Exception):
    """Intervals.icu didn't answer as hoped. `kind` is provider_error's error_type."""

    kind = "error"


class AuthRevoked(IntervalsError):
    """The token no longer works: the person revoked Daash, or signed in again elsewhere."""

    kind = "auth_revoked"


class RateLimited(IntervalsError):
    """Intervals.icu said 429, or Daash's own daily budget for this person is spent."""

    kind = "rate_limited"

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class Unreachable(IntervalsError):
    kind = "unreachable"


# -- settings ----------------------------------------------------------------------------------

def base_url() -> str:
    return (os.environ.get("INTERVALS_BASE_URL") or "https://intervals.icu").rstrip("/")


def redirect_uri() -> str:
    return (os.environ.get("INTERVALS_REDIRECT_URI") or DEFAULT_REDIRECT).strip()


def _client_id() -> str:
    return (os.environ.get("INTERVALS_CLIENT_ID") or "").strip()


def _client_secret() -> str:
    return (os.environ.get("INTERVALS_CLIENT_SECRET") or "").strip()


def configured() -> bool:
    """Whether Daash has an approved OAuth app (its id and secret are set)."""
    return bool(_client_id() and _client_secret())


def _headers(token: str | None = None) -> dict[str, str]:
    h = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


# -- budget and backoff, per person --------------------------------------------------------------

class Budget:
    """Calls made to Intervals.icu per person per (UTC) day, and any 429 backoff.

    Held in memory: Daash runs on one machine. A restart forgets the count,
    which DAILY_BUDGET's margin under Intervals.icu's 100 allows for.
    """

    def __init__(self, limit: int = DAILY_BUDGET, now: Callable[[], float] = time.time) -> None:
        self.limit = limit
        self._now = now
        self._lock = threading.Lock()
        self._used: dict[str, tuple[str, int]] = {}
        self._until: dict[str, float] = {}

    def _day(self) -> str:
        return time.strftime("%Y-%m-%d", time.gmtime(self._now()))

    def used(self, who: str) -> int:
        day, n = self._used.get(who, ("", 0))
        return n if day == self._day() else 0

    def take(self, who: str) -> None:
        """Count one call, or raise RateLimited when the day's budget or a backoff says wait."""
        with self._lock:
            until = self._until.get(who, 0.0)
            if until > self._now():
                raise RateLimited("Intervals.icu asked Daash to wait.", until - self._now())
            n = self.used(who)
            if n >= self.limit:
                raise RateLimited("Daash has read Intervals.icu as often as it may today.")
            self._used[who] = (self._day(), n + 1)

    def back_off(self, who: str, seconds: float) -> None:
        with self._lock:
            self._until[who] = self._now() + max(1.0, seconds)

    def clear(self) -> None:
        with self._lock:
            self._used.clear()
            self._until.clear()


BUDGET = Budget()


# -- the client: one person's token ------------------------------------------------------------

class IntervalsClient:
    """Read-only calls for one person. `who` keys the budget (their Daash user token)."""

    def __init__(self, access_token: str, who: str, budget: Budget = BUDGET,
                 transport: httpx.BaseTransport | None = None) -> None:
        self._token = access_token
        self._who = who
        self._budget = budget
        self._transport = transport

    def _get(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        self._budget.take(self._who)
        try:
            with httpx.Client(timeout=TIMEOUT, transport=self._transport) as http:
                r = http.get(base_url() + path, params={k: v for k, v in (params or {}).items() if v is not None},
                             headers=_headers(self._token))
        except httpx.HTTPError as exc:
            raise Unreachable("Intervals.icu didn't answer.") from exc
        if r.status_code in (401, 403):
            raise AuthRevoked("Intervals.icu no longer accepts Daash's access. Reconnect to carry on.")
        if r.status_code == 429:
            wait = _retry_after(r.headers.get("Retry-After"))
            self._budget.back_off(self._who, wait or 60.0)
            raise RateLimited("Intervals.icu asked Daash to wait.", wait)
        if r.status_code >= 400:
            raise IntervalsError(f"Intervals.icu answered {r.status_code}.")
        try:
            return r.json()
        except ValueError as exc:
            raise IntervalsError("Intervals.icu answered with something that isn't JSON.") from exc

    def activities(self, oldest: date, newest: date, limit: int | None = None) -> list[dict[str, Any]]:
        """Activities started between two days (inclusive), newest first, as Intervals.icu sends them."""
        rows = self._get("/api/v1/athlete/0/activities",
                         {"oldest": oldest.isoformat(), "newest": newest.isoformat(), "limit": limit})
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    def wellness(self, oldest: date, newest: date) -> list[dict[str, Any]]:
        """One record per day (id is the date): sleep, HRV, resting HR, readiness, load."""
        rows = self._get("/api/v1/athlete/0/wellness", {"oldest": oldest.isoformat(), "newest": newest.isoformat()})
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _retry_after(value: str | None) -> float | None:
    try:
        return max(0.0, float(value)) if value else None
    except ValueError:
        return None


# -- signing in --------------------------------------------------------------------------------

def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


class IntervalsConnector:
    """Connect and disconnect by OAuth: start() sends the person to Intervals.icu, finish() takes the code back.

    Confidential client: the secret stays on the server, and PKCE is sent too.
    A started sign-in is kept in memory for PENDING_SECONDS, bound to the
    person who started it; `state` is how the callback finds it.
    """

    def __init__(self, transport: httpx.BaseTransport | None = None, now: Callable[[], float] = time.time) -> None:
        self._transport = transport
        self._now = now
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[str, str, float]] = {}

    # The generic POST /connect takes credentials from the app; OAuth never does.
    def verify(self, auth: str, credentials: dict[str, Any]) -> str | None:
        raise ConnectError("Intervals.icu connects through its own sign-in page: tap Connect.")

    def start(self, user_token: str) -> str:
        """The address to send the person to, to approve Daash at Intervals.icu."""
        if not configured():
            raise ConnectError("Connecting Intervals.icu isn't ready yet.")
        verifier, challenge = _pkce()
        state = secrets.token_urlsafe(24)
        with self._lock:
            now = self._now()
            for k in [k for k, (_, _, at) in self._pending.items() if now - at > PENDING_SECONDS]:
                del self._pending[k]
            while len(self._pending) >= MAX_PENDING:
                self._pending.pop(next(iter(self._pending)))
            self._pending[state] = (user_token, verifier, now)
        return base_url() + "/oauth/authorize?" + urlencode({
            "client_id": _client_id(), "redirect_uri": redirect_uri(), "scope": ",".join(SCOPES),
            "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})

    def claim(self, state: str | None) -> str | None:
        """Who started the sign-in `state` names, without using it up."""
        with self._lock:
            entry = self._pending.get(state or "")
        return entry[0] if entry and self._now() - entry[2] <= PENDING_SECONDS else None

    def finish(self, state: str | None, code: str | None) -> tuple[str, dict[str, Any], str | None]:
        """(user token, credentials to store, athlete id) for a returning sign-in.

        The state is used up whatever happens. Raises ConnectError with words
        for the person when the sign-in is stale, unknown or refused.
        """
        with self._lock:
            entry = self._pending.pop(state or "", None)
        if entry is None or self._now() - entry[2] > PENDING_SECONDS:
            raise ConnectError("That sign-in took too long or didn't start here. Tap Connect to try again.")
        user_token, verifier, _ = entry
        if not code:
            raise ConnectError("Intervals.icu didn't send Daash a sign-in code. Tap Connect to try again.")
        try:
            with httpx.Client(timeout=TIMEOUT, transport=self._transport) as http:
                r = http.post(base_url() + "/api/oauth/token", headers=_headers(), data={
                    "client_id": _client_id(), "client_secret": _client_secret(), "code": code,
                    "code_verifier": verifier, "redirect_uri": redirect_uri(), "grant_type": "authorization_code"})
        except httpx.HTTPError as exc:
            raise Unreachable("Intervals.icu didn't answer.") from exc
        if r.status_code >= 400:
            raise ConnectError("Intervals.icu didn't accept the sign-in. Tap Connect to try again.")
        try:
            body = r.json()
        except ValueError:
            raise ConnectError("Intervals.icu answered oddly. Tap Connect to try again.") from None
        token = body.get("access_token") if isinstance(body, dict) else None
        if not token:
            raise ConnectError("Intervals.icu didn't give Daash access. Tap Connect to try again.")
        granted = [s.strip() for s in str(body.get("scope") or "").replace(" ", ",").split(",") if s.strip()]
        if not any(s.startswith("ACTIVITY:") for s in granted) and not any(s.startswith("WELLNESS:") for s in granted):
            raise ConnectError("Daash needs to read your activities or wellness. Tap Connect and leave them ticked.")
        athlete = body.get("athlete") if isinstance(body.get("athlete"), dict) else {}
        athlete_id = str(athlete.get("id")) if athlete.get("id") is not None else None
        # Only what reads need. The athlete's name isn't kept.
        return user_token, {"access_token": token, "scope": ",".join(granted), "athlete_id": athlete_id}, athlete_id

    def revoke(self, credentials: dict[str, Any]) -> None:
        """Tell Intervals.icu to forget Daash's access (best effort)."""
        token = credentials.get("access_token")
        if not token:
            return
        with httpx.Client(timeout=TIMEOUT, transport=self._transport) as http:
            r = http.delete(base_url() + "/api/v1/disconnect-app", headers=_headers(token))
        if r.status_code >= 400 and r.status_code not in (401, 403):  # already gone counts as revoked
            raise IntervalsError(f"Intervals.icu answered {r.status_code} to the revoke.")


def granted(credentials: Mapping[str, Any], area: str) -> bool:
    """Whether the stored grant covers `area` ("ACTIVITY", "WELLNESS")."""
    return any(s.split(":")[0] == area for s in str(credentials.get("scope") or "").split(","))


# -- the provider ------------------------------------------------------------------------------

class IntervalsProvider(Provider):
    """Read-only. Garmin stays the default; this answers for people who connected Intervals.icu.

    run(fn) hands fn an IntervalsClient for the current person (from their
    stored connection). Capabilities are what Daash reads today: activities and
    the wellness record's sleep and HRV. Nothing is written to Intervals.icu.
    """

    name = NAME
    label = LABEL
    capabilities = frozenset({Capability.ACTIVITIES, Capability.SLEEP, Capability.HRV})

    def __init__(self, who: Callable[[], str | None], connection: Callable[[str, str], Any],
                 transport: httpx.BaseTransport | None = None, budget: Budget = BUDGET,
                 now: Callable[[], float] = time.time) -> None:
        """who() is the current person's user token; connection(user_token, name) their stored link."""
        self._who = who
        self._connection = connection
        self._transport = transport
        self._budget = budget
        self._now = now
        self._lock = threading.Lock()
        self._memory: dict[tuple[str, str], tuple[float, Any]] = {}

    def connected(self, user_token: str | None = None) -> Any:
        """The current person's live connection, or None (not connected, or Reconnect needed)."""
        user_token = user_token or self._who()
        if not user_token:
            return None
        conn = self._connection(user_token, NAME)
        return conn if conn is not None and conn.status == "connected" else None

    def client(self, user_token: str | None = None) -> IntervalsClient:
        user_token = user_token or self._who()
        conn = self.connected(user_token)
        if conn is None or not conn.credentials.get("access_token"):
            raise AuthRevoked("Intervals.icu isn't connected.")
        return IntervalsClient(conn.credentials["access_token"], user_token, self._budget, self._transport)

    def run(self, fn: Callable[[Any], Any]) -> Any:
        return fn(self.client())

    def remembered(self, key: Any, ttl: float, fn: Callable[[Any], Any]) -> Any:
        """run(fn), from memory when under `ttl` seconds old; an older copy when Intervals.icu says wait."""
        who = self._who() or ""
        k = (who, json.dumps(key, sort_keys=True, default=str))
        with self._lock:
            hit = self._memory.get(k)
        if hit and self._now() - hit[0] < ttl:
            return hit[1]
        try:
            value = self.run(fn)
        except (RateLimited, Unreachable):
            if hit:
                return hit[1]
            raise
        with self._lock:
            self._memory[k] = (self._now(), value)
        return value

    def forget(self, user_token: str | None = None) -> None:
        who = user_token or self._who() or ""
        with self._lock:
            for k in [k for k in self._memory if k[0] == who]:
                del self._memory[k]


# -- shapes ------------------------------------------------------------------------------------

def is_stub(activity: Mapping[str, Any]) -> bool:
    """A placeholder Intervals.icu may not share (from Strava, later Garmin): it carries a _note and no figures."""
    return bool(activity.get("_note")) and not activity.get("distance") and not activity.get("moving_time")


def stub_source(activity: Mapping[str, Any]) -> str:
    raw = str(activity.get("source") or "").upper()
    return STUB_SOURCES.get(raw, raw.replace("_", " ").title() or "another service")


def stub_note(sources: list[str]) -> str:
    return SYNC_DIRECTLY.format(source=" or ".join(sorted(set(sources))))


def _pace(distance_m: float | None, secs: float | None, per: float) -> str | None:
    if not distance_m or not secs or distance_m <= 0:
        return None
    s = round(secs / (distance_m / per))
    return f"{s // 60}:{s % 60:02d}"


def _hms(secs: Any) -> str | None:
    if not isinstance(secs, (int, float)) or secs <= 0:
        return None
    s = int(round(secs))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _round(v: Any, places: int = 0) -> Any:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return None
    return int(round(v)) if places == 0 else round(float(v), places)


# Intervals.icu's activity types, as get_activities names Garmin's.
TYPES = {"Run": "running", "TrailRun": "trail_running", "VirtualRun": "treadmill_running", "Walk": "walking",
         "Hike": "hiking", "Ride": "cycling", "VirtualRide": "virtual_ride", "GravelRide": "gravel_cycling",
         "MountainBikeRide": "mountain_biking", "Swim": "lap_swimming", "OpenWaterSwim": "open_water_swimming",
         "WeightTraining": "strength_training", "Yoga": "yoga", "Rowing": "rowing"}


def summarise_activity(a: Mapping[str, Any]) -> dict[str, Any]:
    """An Intervals.icu activity in get_activities' shape, marked provider 'intervals'."""
    distance = a.get("distance") or a.get("icu_distance")
    moving = a.get("moving_time")
    elapsed = a.get("elapsed_time")
    secs = moving or elapsed
    out = {
        "activity_id": a.get("id"),
        "provider": NAME,
        "via": "Via Intervals.icu",
        "name": a.get("name"),
        "type": TYPES.get(str(a.get("type") or ""), str(a.get("type") or "").lower() or None),
        "start_local": str(a.get("start_date_local") or "").replace("T", " ") or None,
        "distance_km": round(distance / 1000, 2) if isinstance(distance, (int, float)) and distance > 0 else None,
        "duration": _hms(elapsed or moving),
        "duration_seconds": _round(elapsed or moving),
        "moving_time": _hms(moving),
        "pace_per_km": _pace(distance, secs, 1000.0),
        "pace_per_mile": _pace(distance, secs, 1609.344),
        "heart_rate": {k: v for k, v in {"average_bpm": _round(a.get("average_heartrate")),
                                         "max_bpm": _round(a.get("max_heartrate"))}.items() if v} or None,
        "calories": _round(a.get("calories")),
        "elevation_gain_m": _round(a.get("total_elevation_gain")),
        "training_load": _round(a.get("icu_training_load")),
        "perceived_effort": _round(a.get("icu_rpe")),
        "device": a.get("device_name"),
    }
    return {k: v for k, v in out.items() if v not in (None, "", {}, [])}


def merge_key(a: Mapping[str, Any]) -> dict[str, Any]:
    """What providers/merge.py compares, from an Intervals.icu activity.

    The local start, labelled UTC, as the native app does for Garmin: the
    same watch's wall clock on both sides compares exactly.
    """
    start = _local(a.get("start_date_local"))
    return {"provider": NAME, "id": str(a.get("id")), "start": start,
            "distance_m": a.get("distance") or a.get("icu_distance"), "duration_s": a.get("moving_time") or a.get("elapsed_time")}


def _local(value: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(value).replace(" ", "T").replace("Z", ""))
    except ValueError:
        return None
    return d.replace(tzinfo=timezone.utc)


def summarise_wellness(w: Mapping[str, Any]) -> dict[str, Any]:
    """A day's wellness record in plain words: sleep, HRV, resting HR, readiness."""
    secs = w.get("sleepSecs")
    out = {
        "date": w.get("id"),
        "provider": NAME,
        "sleep": {k: v for k, v in {
            "duration": _hms(secs), "duration_seconds": _round(secs), "score": _round(w.get("sleepScore")),
            "quality_1_to_4": _round(w.get("sleepQuality")), "avg_sleeping_hr": _round(w.get("avgSleepingHR"))}.items() if v} or None,
        "hrv_rmssd_ms": _round(w.get("hrv"), 1),
        "hrv_sdnn_ms": _round(w.get("hrvSDNN"), 1),
        "resting_hr": _round(w.get("restingHR")),
        "readiness": _round(w.get("readiness")),
        "fitness_ctl": _round(w.get("ctl"), 1),
        "fatigue_atl": _round(w.get("atl"), 1),
        "steps": _round(w.get("steps")),
    }
    return {k: v for k, v in out.items() if v not in (None, "", {}, [])}


def window(start: date | None, end: date | None, today: date, limit: int) -> tuple[date, date]:
    """The days to ask Intervals.icu for: the asked range, or enough recent weeks for `limit` activities."""
    if start:
        return start, end or today
    return today - timedelta(days=max(28, limit * 4)), today
