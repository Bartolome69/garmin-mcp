"""Polar behind the provider interface: read-only, by OAuth, through Polar AccessLink (docs/providers/polar.md).

For people with a Polar watch. Daash reads their exercises, nights and Nightly
Recharge from Polar AccessLink v3; it never writes to Polar (AccessLink has no
way to put a workout on the watch).

What AccessLink says (Polar's AccessLink v3 docs as used by Polar's own example
client, github.com/polarofficial/accesslink-example-python, read 17 Dec 2026;
polar.com and polaraccesslink.com weren't reachable from where this was written,
so details marked "check" are to be confirmed on the first real sign-in):

- OAuth 2, authorization code. The person approves at
  flow.polar.com/oauth2/authorization (scope accesslink.read_all), and the code
  is swapped at polarremote.com/v2/oauth2/token with HTTP Basic auth (client id
  and secret). The answer carries the access token and x_user_id, Polar's id
  for the person. There is no refresh token: the token lasts (years) until the
  person or Daash revokes it. (check: expires_in)
- Before any data call, the person must be registered with Daash's client:
  POST /v3/users {"member-id": ...}. 409 means already registered, which is fine.
- DELETE /v3/users/{x_user_id} de-registers, which revokes the token. Done on
  disconnect and when the account is deleted.
- Reads without transactions (no commit step, nothing used up):
  GET /v3/exercises (the last 30 days), GET /v3/exercises/{id},
  GET /v3/users/sleep (the last 28 nights), GET /v3/users/nightly-recharge.
  Sleep and Nightly Recharge need those data types on Daash's client in
  AccessLink's admin; without them Polar answers 403 or nothing, which Daash
  treats as "no nights shared", not as a lost grant. (check)
- Limits are the client's, shared by every person: in any 15 minutes
  500 + 20 per registered person, in a day 5,000 + 100 per person. Daash keeps
  under the floor with the same app-wide Budget Intervals.icu uses, and a 429
  pauses every call. Reads are remembered (PolarProvider.remembered).

Settings (Fly secrets, never in the repository):
  POLAR_CLIENT_ID, POLAR_CLIENT_SECRET   Daash's client in admin.polaraccesslink.com
  POLAR_REDIRECT_URI   default https://daash.run/app/connect/polar/callback
  POLAR_AUTH_URL       default https://flow.polar.com/oauth2/authorization
  POLAR_TOKEN_URL      default https://polarremote.com/v2/oauth2/token
  POLAR_API_URL        default https://www.polaraccesslink.com/v3 (tests point all three at a stand-in)
Without the client id and secret, Connect stays off.
"""

from __future__ import annotations

import json
import logging
import os
import re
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

from .base import Capability, NotSupported, Provider
from .catalog import ConnectError
from .intervals import Budget, RateLimited as _BudgetSaysWait, _hms, _pace, _retry_after, _round

log = logging.getLogger(__name__)

NAME = "polar"
LABEL = "Polar"
VIA = "From Polar"
SCOPE = "accesslink.read_all"
DEFAULT_REDIRECT = "https://daash.run/app/connect/polar/callback"
DEFAULT_AUTH = "https://flow.polar.com/oauth2/authorization"
DEFAULT_TOKEN = "https://polarremote.com/v2/oauth2/token"
DEFAULT_API = "https://www.polaraccesslink.com/v3"
USER_AGENT = "Daash/1.0 (+https://daash.run)"
TIMEOUT = 15.0

# Under AccessLink's floor (500 a 15 minutes, 5,000 a day for the client), with room.
APP_DAILY = 4500
APP_WINDOW = 450
PERSON_DAILY = 200

# How long reads are remembered. Polar has the day's exercises once the watch syncs.
EXERCISES_MEMORY = 15 * 60
NIGHTS_MEMORY = 60 * 60
EXERCISE_MEMORY = 60 * 60
PENDING_SECONDS = 10 * 60
MAX_PENDING = 200

# Polar's exercise ids are short hashed strings.
EXERCISE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
# How far back AccessLink's lists go.
EXERCISE_DAYS = 30
SLEEP_DAYS = 28


# -- errors -----------------------------------------------------------------------------------

class PolarError(Exception):
    """Polar didn't answer as hoped. `kind` is provider_error's error_type."""

    kind = "error"


class AuthRevoked(PolarError):
    """The person's grant no longer works: revoked at Polar, or de-registered."""

    kind = "auth_revoked"


class RateLimited(PolarError):
    kind = "rate_limited"

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class Unreachable(PolarError):
    kind = "unreachable"


NOT_ON_POLAR = ("Daash can't do that on a Polar account yet. With Polar, Daash reads your exercises, your "
                "sleep and Nightly Recharge, and says whether to go hard today. It can't put workouts or "
                "plans on a Polar watch: for a plan, ask for it in the chat.")


class NotOnPolar(NotSupported):
    """A tool a Polar-only account can't use yet. The message is shown as it is."""

    def __init__(self) -> None:
        Exception.__init__(self, NOT_ON_POLAR)
        self.provider = NAME
        self.capability = None


# -- settings ----------------------------------------------------------------------------------

def api_url() -> str:
    return (os.environ.get("POLAR_API_URL") or DEFAULT_API).rstrip("/")


def auth_url() -> str:
    return (os.environ.get("POLAR_AUTH_URL") or DEFAULT_AUTH).strip()


def token_url() -> str:
    return (os.environ.get("POLAR_TOKEN_URL") or DEFAULT_TOKEN).strip()


def redirect_uri() -> str:
    return (os.environ.get("POLAR_REDIRECT_URI") or DEFAULT_REDIRECT).strip()


def _client_id() -> str:
    return (os.environ.get("POLAR_CLIENT_ID") or "").strip()


def _client_secret() -> str:
    return (os.environ.get("POLAR_CLIENT_SECRET") or "").strip()


def configured() -> bool:
    """Whether Daash has its AccessLink client (id and secret set)."""
    return bool(_client_id() and _client_secret())


def _headers(token: str | None = None) -> dict[str, str]:
    h = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


BUDGET = Budget(app_daily=APP_DAILY, app_window=APP_WINDOW, person_daily=PERSON_DAILY)


# -- the client: one person's token ------------------------------------------------------------

class PolarClient:
    """Read-only calls for one person. `who` is their Daash user token, for their share of the budget."""

    def __init__(self, access_token: str, who: str, budget: Budget = BUDGET,
                 transport: httpx.BaseTransport | None = None) -> None:
        self._token = access_token
        self._who = who
        self._budget = budget
        self._transport = transport

    def _get(self, path: str, params: Mapping[str, Any] | None = None, not_shared_ok: bool = False) -> Any:
        """GET path as JSON. 204 answers None. With not_shared_ok, a 403 or 404 answers None too
        (a data type Daash's client doesn't have, or an id that isn't theirs)."""
        try:
            self._budget.take(self._who)
        except _BudgetSaysWait as exc:  # the Budget class is Intervals.icu's; its words aren't Polar's
            raise RateLimited("Daash is reading Polar a lot just now.", getattr(exc, "retry_after", None)) from None
        try:
            with httpx.Client(timeout=TIMEOUT, transport=self._transport) as http:
                r = http.get(api_url() + path, params={k: v for k, v in (params or {}).items() if v is not None},
                             headers=_headers(self._token))
        except httpx.HTTPError as exc:
            raise Unreachable("Polar didn't answer.") from exc
        if r.status_code == 204:
            return None
        if r.status_code == 401:
            raise AuthRevoked("Polar no longer accepts Daash's access. Sign in with Polar again to reconnect.")
        if not_shared_ok and r.status_code in (403, 404):
            return None
        if r.status_code == 403:
            raise AuthRevoked("Polar no longer accepts Daash's access. Sign in with Polar again to reconnect.")
        if r.status_code == 429:
            wait = _retry_after(r.headers.get("Retry-After"))
            self._budget.back_off(wait or 60.0)
            raise RateLimited("Polar asked Daash to wait.", wait)
        if r.status_code >= 400:
            raise PolarError(f"Polar answered {r.status_code}.")
        if not r.content:
            return None
        try:
            return r.json()
        except ValueError as exc:
            raise PolarError("Polar answered with something that isn't JSON.") from exc

    def exercises(self) -> list[dict[str, Any]]:
        """Exercises from the last 30 days, as Polar sends them."""
        rows = self._get("/exercises")
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    def exercise(self, exercise_id: str) -> dict[str, Any] | None:
        """One exercise, or None when the id isn't one of theirs."""
        if not EXERCISE_ID.fullmatch(str(exercise_id)):
            return None
        row = self._get(f"/exercises/{exercise_id}", not_shared_ok=True)
        return row if isinstance(row, dict) else None

    def nights(self) -> list[dict[str, Any]]:
        """Sleep from the last 28 nights; [] when Daash's client doesn't have sleep."""
        body = self._get("/users/sleep", not_shared_ok=True)
        rows = body.get("nights") if isinstance(body, dict) else None
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    def recharges(self) -> list[dict[str, Any]]:
        """Nightly Recharge from the last 28 nights; [] when Daash's client doesn't have it."""
        body = self._get("/users/nightly-recharge", not_shared_ok=True)
        rows = body.get("recharges") if isinstance(body, dict) else None
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


# -- signing in --------------------------------------------------------------------------------

class PolarConnector:
    """Connect and disconnect by OAuth: start() sends the person to Polar Flow, finish() takes the code back.

    The secret stays on the server (HTTP Basic on the token swap). A started
    sign-in is kept in memory for PENDING_SECONDS, bound to the person who
    started it; `state` is how the callback finds it. After the swap the person
    is registered with Daash's client, which AccessLink requires before data calls.
    """

    def __init__(self, transport: httpx.BaseTransport | None = None, now: Callable[[], float] = time.time) -> None:
        self._transport = transport
        self._now = now
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[str, float]] = {}
        # Sign-ups with Polar alone: state -> (the app's waiting request, when).
        self._signups: dict[str, tuple[str, float]] = {}

    # The generic POST /connect takes credentials from the app; OAuth never does.
    def verify(self, auth: str, credentials: dict[str, Any]) -> str | None:
        raise ConnectError("Polar connects through its own sign-in page: tap Connect.")

    def _page(self, state: str) -> str:
        return auth_url() + "?" + urlencode({"response_type": "code", "client_id": _client_id(),
                                             "redirect_uri": redirect_uri(), "scope": SCOPE, "state": state})

    def _keep(self, table: dict[str, tuple[str, float]], value: str) -> str:
        state = secrets.token_urlsafe(24)
        with self._lock:
            now = self._now()
            for k in [k for k, (_, at) in table.items() if now - at > PENDING_SECONDS]:
                del table[k]
            while len(table) >= MAX_PENDING:
                table.pop(next(iter(table)))
            table[state] = (value, now)
        return state

    def start(self, user_token: str) -> str:
        """The address to send the person to, to approve Daash at Polar Flow."""
        if not configured():
            raise ConnectError("Connecting Polar isn't ready yet.")
        return self._page(self._keep(self._pending, user_token))

    def claim(self, state: str | None) -> str | None:
        """Who started the sign-in `state` names, without using it up."""
        with self._lock:
            entry = self._pending.get(state or "")
        return entry[0] if entry and self._now() - entry[1] <= PENDING_SECONDS else None

    def finish(self, state: str | None, code: str | None) -> tuple[str, dict[str, Any], str | None]:
        """(user token, credentials to store, Polar user id) for a returning sign-in.

        The state is used up whatever happens. Raises ConnectError with words
        for the person when the sign-in is stale, unknown or refused.
        """
        with self._lock:
            entry = self._pending.pop(state or "", None)
        if entry is None or self._now() - entry[1] > PENDING_SECONDS:
            raise ConnectError("That sign-in took too long or didn't start here. Tap Connect to try again.")
        creds = self._exchange(code, "Tap Connect to try again.")
        return entry[0], creds, creds["user_id"]

    def _exchange(self, code: str | None, again: str) -> dict[str, Any]:
        """Swap Polar's code for a token, register the person with Daash's client, and say what to store."""
        if not code:
            raise ConnectError(f"Polar didn't send Daash a sign-in code. {again}")
        try:
            with httpx.Client(timeout=TIMEOUT, transport=self._transport) as http:
                r = http.post(token_url(), auth=(_client_id(), _client_secret()),
                              headers={**_headers(), "Accept": "application/json;charset=UTF-8"},
                              data={"grant_type": "authorization_code", "code": code,
                                    "redirect_uri": redirect_uri()})
        except httpx.HTTPError as exc:
            raise Unreachable("Polar didn't answer.") from exc
        if r.status_code >= 400:
            raise ConnectError(f"Polar didn't accept the sign-in. {again}")
        try:
            body = r.json()
        except ValueError:
            raise ConnectError(f"Polar answered oddly. {again}") from None
        token = body.get("access_token") if isinstance(body, dict) else None
        user_id = body.get("x_user_id") if isinstance(body, dict) else None
        if not token or user_id in (None, ""):
            raise ConnectError(f"Polar didn't give Daash access. {again}")
        self._register(token, str(user_id), again)
        # Only what reads and the revoke need. No name or email is kept.
        return {"access_token": token, "user_id": str(user_id)}

    def _register(self, token: str, user_id: str, again: str) -> None:
        """AccessLink's registration (POST /users). Already registered (409) is fine."""
        try:
            with httpx.Client(timeout=TIMEOUT, transport=self._transport) as http:
                r = http.post(api_url() + "/users", headers={**_headers(token), "Content-Type": "application/json"},
                              json={"member-id": f"daash-{user_id}"})
        except httpx.HTTPError as exc:
            raise Unreachable("Polar didn't answer.") from exc
        if r.status_code in (200, 201, 204, 409):
            return
        if r.status_code == 403:
            # Polar's answer when the person hasn't accepted Polar's own consents in Flow (check).
            raise ConnectError("Polar needs you to accept its data-sharing consent in Polar Flow first. "
                               f"Open flow.polar.com, accept it, then {again[0].lower() + again[1:]}")
        raise ConnectError(f"Polar didn't let Daash register your account ({r.status_code}). {again}")

    # -- signing up with Polar alone (polar_signup.py, next) -----------------------------------

    def start_signup(self, flow: str) -> str:
        """Polar Flow's page for someone signing up (or back in) with Polar alone. Same redirect as Connect."""
        if not configured():
            raise ConnectError("Signing in with Polar isn't ready yet.")
        return self._page(self._keep(self._signups, flow))

    def signup_flow(self, state: str | None) -> str | None:
        """The sign-in request a sign-up's state carries, or None when it isn't a (live) sign-up."""
        with self._lock:
            entry = self._signups.get(state or "")
        return entry[0] if entry and self._now() - entry[1] <= PENDING_SECONDS else None

    def finish_signup(self, state: str | None, code: str | None) -> tuple[str, dict[str, Any], str]:
        """(the waiting sign-in request, credentials to store, Polar user id) for a returning sign-up."""
        with self._lock:
            entry = self._signups.pop(state or "", None)
        if entry is None or self._now() - entry[1] > PENDING_SECONDS:
            raise ConnectError("That sign-in took too long. Start again from where you connected Daash.")
        creds = self._exchange(code, "Start again from where you connected Daash.")
        return entry[0], creds, creds["user_id"]

    def revoke(self, credentials: dict[str, Any]) -> None:
        """De-register the person from Daash's client, which revokes the token (best effort)."""
        token, user_id = credentials.get("access_token"), credentials.get("user_id")
        if not token or not user_id:
            return
        with httpx.Client(timeout=TIMEOUT, transport=self._transport) as http:
            r = http.delete(f"{api_url()}/users/{user_id}", headers=_headers(token))
        if r.status_code >= 400 and r.status_code not in (401, 403, 404):  # already gone counts as revoked
            raise PolarError(f"Polar answered {r.status_code} to the revoke.")


# -- the provider ------------------------------------------------------------------------------

class PolarProvider(Provider):
    """Read-only, live. run(fn) hands fn a PolarClient for the current person (from their stored connection)."""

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

    def client(self, user_token: str | None = None) -> PolarClient:
        user_token = user_token or self._who()
        conn = self.connected(user_token)
        if conn is None or not conn.credentials.get("access_token"):
            raise AuthRevoked("Polar isn't connected.")
        return PolarClient(conn.credentials["access_token"], user_token, self._budget, self._transport)

    def run(self, fn: Callable[[Any], Any]) -> Any:
        return fn(self.client())

    def remembered(self, key: Any, ttl: float, fn: Callable[[Any], Any], user_token: str | None = None) -> Any:
        """run(fn), from memory when under `ttl` seconds old; an older copy when Polar says wait."""
        who = user_token or self._who() or ""
        k = (who, json.dumps(key, sort_keys=True, default=str))
        with self._lock:
            hit = self._memory.get(k)
        if hit and self._now() - hit[0] < ttl:
            return hit[1]
        try:
            value = fn(self.client(who))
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

_DURATION = re.compile(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?$")


def seconds(value: Any) -> float | None:
    """Polar's ISO 8601 durations ("PT1H2M3.5S") in seconds; None when it isn't one."""
    m = _DURATION.fullmatch(str(value or "").strip())
    if not m or not any(m.groups()):
        return None
    d, h, mi, s = m.groups()
    return int(d or 0) * 86400 + int(h or 0) * 3600 + int(mi or 0) * 60 + float(s or 0)


# Polar's detailed sport (or sport), as get_activities names Garmin's types.
TYPES = {"RUNNING": "running", "RUNNING_ROAD": "running", "ROAD_RUNNING": "running",
         "TRAIL_RUNNING": "trail_running", "TREADMILL_RUNNING": "treadmill_running",
         "TRACK_AND_FIELD_RUNNING": "track_running", "TRACK_RUNNING": "track_running",
         "CYCLING": "cycling", "ROAD_BIKING": "cycling", "INDOOR_CYCLING": "indoor_cycling",
         "MOUNTAIN_BIKING": "mountain_biking", "GRAVEL_BIKING": "gravel_cycling",
         "SWIMMING": "lap_swimming", "POOL_SWIMMING": "lap_swimming", "OPEN_WATER_SWIMMING": "open_water_swimming",
         "WALKING": "walking", "HIKING": "hiking", "STRENGTH_TRAINING": "strength_training",
         "YOGA": "yoga", "PILATES": "pilates", "ROWING": "rowing", "INDOOR_ROWING": "indoor_rowing",
         "CROSS_COUNTRY_SKIING": "cross_country_skiing", "OTHER_OUTDOOR": "other", "OTHER_INDOOR": "other"}
RUNS = {"running", "trail_running", "treadmill_running", "track_running"}


def sport(e: Mapping[str, Any]) -> str | None:
    for key in ("detailed_sport_info", "sport"):
        v = str(e.get(key) or "").upper()
        if v in TYPES:
            return TYPES[v]
    v = str(e.get("sport") or e.get("detailed_sport_info") or "").lower()
    return v or None


def is_run(e: Mapping[str, Any]) -> bool:
    return sport(e) in RUNS


def local_start(e: Mapping[str, Any]) -> datetime | None:
    """The exercise's local start (the watch's wall clock), labelled UTC as merge keys are."""
    try:
        d = datetime.fromisoformat(str(e.get("start_time") or "").replace(" ", "T").replace("Z", ""))
    except ValueError:
        return None
    return d.replace(tzinfo=None).replace(tzinfo=timezone.utc)


def summarise_exercise(e: Mapping[str, Any]) -> dict[str, Any]:
    """A Polar exercise in get_activities' shape, marked provider 'polar'."""
    distance = e.get("distance")
    secs = seconds(e.get("duration"))
    hr = e.get("heart_rate") if isinstance(e.get("heart_rate"), dict) else {}
    pro = e.get("training_load_pro") if isinstance(e.get("training_load_pro"), dict) else {}
    start = local_start(e)
    kind = sport(e)
    out = {
        "activity_id": e.get("id"),
        "provider": NAME,
        "via": VIA,
        "name": (kind or "exercise").replace("_", " ").capitalize(),
        "type": kind,
        "start_local": start.strftime("%Y-%m-%d %H:%M:%S") if start else None,
        "distance_km": round(distance / 1000, 2) if isinstance(distance, (int, float)) and distance > 0 else None,
        "duration": _hms(secs),
        "duration_seconds": _round(secs),
        "pace_per_km": _pace(distance, secs, 1000.0) if kind in RUNS or kind == "walking" else None,
        "pace_per_mile": _pace(distance, secs, 1609.344) if kind in RUNS or kind == "walking" else None,
        "heart_rate": {k: v for k, v in {"average_bpm": _round(hr.get("average")),
                                         "max_bpm": _round(hr.get("maximum"))}.items() if v} or None,
        "calories": _round(e.get("calories")),
        "elevation_gain_m": _round(e.get("ascent")),
        "training_load": _round(e.get("training_load") or pro.get("cardio-load")),
        "running_index": _round(e.get("running_index")),
        "device": e.get("device"),
    }
    return {k: v for k, v in out.items() if v not in (None, "", {}, [])}


def merge_key(e: Mapping[str, Any]) -> dict[str, Any]:
    """What providers/merge.py compares, from a Polar exercise."""
    return {"provider": NAME, "id": str(e.get("id")), "start": local_start(e),
            "distance_m": e.get("distance"), "duration_s": seconds(e.get("duration"))}


def details(e: Mapping[str, Any]) -> dict[str, Any]:
    """A Polar exercise in get_activity_details' shape: its summary. AccessLink's exercise has no laps."""
    return {"activity_id": e.get("id"), "summary": summarise_exercise(e), "source": "Polar",
            "note": "Polar shares this exercise's summary with Daash, not its laps or splits."}


RECHARGE_WORDS = {1: "very poor", 2: "poor", 3: "compromised", 4: "OK", 5: "good", 6: "very good"}


def night_shape(night: Mapping[str, Any] | None, recharge: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """A Polar night (sleep and its Nightly Recharge, same date) as get_sleep_data's; None with neither."""
    night, recharge = night or {}, recharge or {}
    stages = {k: _round(night.get(f)) for k, f in (("light", "light_sleep"), ("deep", "deep_sleep"),
                                                   ("rem", "rem_sleep"), ("unrecognised", "unrecognized_sleep_stage"))}
    total = sum(v for v in stages.values() if v) or None
    status = _round(recharge.get("nightly_recharge_status"))
    out = {
        "date": night.get("date") or recharge.get("date"),
        "provider": NAME,
        "source": "Polar",
        "sleep_start": night.get("sleep_start_time"),
        "sleep_end": night.get("sleep_end_time"),
        "total_sleep": _hms(total),
        "total_sleep_hours": round(total / 3600, 2) if total else None,
        "stages_minutes": {k: round(v / 60) for k, v in stages.items() if v} or None,
        "sleep_score": _round(night.get("sleep_score")),
        "interruptions_minutes": round(night["total_interruption_duration"] / 60)
        if isinstance(night.get("total_interruption_duration"), (int, float)) else None,
        "average_hrv_ms": _round(recharge.get("heart_rate_variability_avg"), 1),
        "avg_sleeping_hr": _round(recharge.get("heart_rate_avg")),
        "breathing_rate": _round(recharge.get("breathing_rate_avg"), 1),
        "nightly_recharge": RECHARGE_WORDS.get(status) if status else None,
        "ans_charge": _round(recharge.get("ans_charge"), 1),
    }
    out = {k: v for k, v in out.items() if v not in (None, "", {}, [])}
    return out if set(out) - {"date", "provider", "source"} else None


def nights_by_date(nights: list[Mapping[str, Any]], recharges: list[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Polar's nights and recharges joined by date (the morning the night ended), as get_sleep_data's shape."""
    by: dict[str, list[Any]] = {}
    for n in nights:
        if n.get("date"):
            by.setdefault(str(n["date"]), [None, None])[0] = n
    for r in recharges:
        if r.get("date"):
            by.setdefault(str(r["date"]), [None, None])[1] = r
    out = {}
    for day, (n, r) in sorted(by.items()):
        shaped = night_shape(n, r)
        if shaped:
            out[day] = shaped
    return out


def in_window(e: Mapping[str, Any], start: date | None, end: date | None) -> bool:
    s = local_start(e)
    if s is None:
        return False
    d = s.date()
    return (start is None or d >= start) and (end is None or d <= end)


class PolarOnly(Provider):
    """The provider a Polar-only account's tools run against (users.default_provider 'polar').

    The tools' calls are Garmin's, and Polar has no answer to any of them: run()
    says plainly what does work (NotOnPolar). The tools that do answer read
    through PolarProvider.
    """

    name = NAME
    label = LABEL
    capabilities = frozenset({Capability.ACTIVITIES, Capability.SLEEP, Capability.HRV})

    def run(self, fn: Callable[[Any], Any]) -> Any:
        raise NotOnPolar()

    def remembered(self, key: Any, ttl: float, fn: Callable[[Any], Any]) -> Any:
        raise NotOnPolar()

    def forget(self, user_token: str | None = None) -> None:
        return None
