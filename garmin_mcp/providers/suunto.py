"""Suunto behind the provider interface: read-only, by OAuth, fed by webhooks (docs/providers/suunto.md).

For people who connect a Suunto account beside their Garmin one (phase 1: behind
the provider_suunto_enabled flag). Daash reads their workouts, nights and
Resources; it never writes to Suunto.

What Suunto's Cloud API says (API Zone, https://apizone.suunto.com: the
how-to-start, FAQ and webhooks pages, as summarised on 10 Nov 2026 in
github.com/Mrc527/suunto-mcp docs/suunto-api.md; API Zone itself wasn't
reachable from where this was written, so details marked "check" are to be
confirmed on the first real sign-in):

- OAuth 2, authorization code. The person signs in at
  cloudapi-oauth.suunto.com/oauth/authorize and the code is swapped at
  /oauth/token with the client id and secret. The answer has an access token
  (a JWT, 24 hours in the example), a refresh token, and the person's Suunto
  username (`user`, also a claim in the JWT). There are no scope choices.
- Refresh: POST /oauth/token?grant_type=refresh_token. A refresh answer
  carries a refresh token; keep the newest one, and refresh one at a time per
  person (one report says the old one stops working after first use).
- Disconnect: GET /oauth/deauthorize?client_id=..., with the person's token.
  Without it the Suunto App keeps showing Daash as connected.
- Data calls (cloudapi.suunto.com) carry the bearer token and the app's
  subscription key in Ocp-Apim-Subscription-Key. The Developer API allows 10
  calls a minute and 200 a week for the whole app, so Daash doesn't poll:
  Suunto pushes new workouts, nights and Resources to a webhook, and Daash
  keeps them (store.provider_items). The API is called only to fill the last
  four weeks when someone connects (3 calls) and to refresh tokens.
- Webhooks: JSON with `type` and `username`, signed in X-HMAC-SHA256-Signature
  (hex HMAC-SHA256 of the raw body with the notification secret). A 2xx is
  wanted within 2 seconds; failures are retried, and too many pause all of an
  app's notifications for a while.
- Gateway errors are plain text with a code in brackets. A 401 naming the
  subscription key is Daash's configuration, never the person's token.

Settings (Fly secrets, never in the repository):
  SUUNTO_CLIENT_ID, SUUNTO_CLIENT_SECRET   the OAuth app in API Zone
  SUUNTO_SUBSCRIPTION_KEY                  the API Zone subscription key
  SUUNTO_WEBHOOK_SECRET                    the notification secret
  SUUNTO_REDIRECT_URI   default https://daash.run/app/connect/suunto/callback
  SUUNTO_OAUTH_URL      default https://cloudapi-oauth.suunto.com (tests point it at a stand-in)
  SUUNTO_API_URL        default https://cloudapi.suunto.com
  SUUNTO_WEEKLY_CALLS   default 180 (the Developer API's 200, with room); raise it on Production
Without the client id, secret and subscription key, Connect stays off.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import urlencode

try:  # mcp >= 2.2 ships httpx2; older installs have httpx
    import httpx2 as httpx
except ImportError:  # pragma: no cover
    import httpx

from .base import Capability, NotSupported, Provider
from .catalog import ConnectError

log = logging.getLogger(__name__)

NAME = "suunto"
LABEL = "Suunto"
VIA = "From Suunto"
DEFAULT_REDIRECT = "https://daash.run/app/connect/suunto/callback"
USER_AGENT = "Daash/1.0 (+https://daash.run)"
TIMEOUT = 15.0
SIGNATURE_HEADER = "x-hmac-sha256-signature"

# The Developer API's limits are 10 calls a minute and 200 a week for the whole
# app. Daash stays under both; the week's count is kept in the database so a
# restart doesn't forget it.
MINUTE_CALLS = 8
WEEKLY_CALLS_DEFAULT = 180
# Refresh this long before the access token runs out.
REFRESH_MARGIN = 10 * 60
REFUSALS_BEFORE_RECONNECT = 3
# 247 windows must be under 28 days.
BACKFILL_DAYS = 27
PENDING_SECONDS = 10 * 60
MAX_PENDING = 200

# Kinds kept in store.provider_items.
WORKOUT, SLEEP, RECOVERY = "workout", "sleep", "recovery"

# Suunto App activity ids (Activities.pdf, linked from the workout API page), as get_activities names Garmin's.
TYPES = {0: "walking", 1: "running", 2: "cycling", 3: "cross_country_skiing", 10: "mountain_biking", 11: "hiking",
         13: "resort_skiing", 14: "paddling", 15: "rowing", 21: "lap_swimming", 22: "trail_running",
         23: "strength_training", 24: "walking", 31: "backcountry_skiing", 51: "yoga", 52: "indoor_cycling",
         53: "treadmill_running", 54: "strength_training", 55: "elliptical", 57: "indoor_rowing",
         59: "track_running", 60: "running", 61: "stand_up_paddleboarding", 63: "strength_training",
         68: "multi_sport", 70: "hiking", 72: "kayaking", 73: "strength_training", 74: "multi_sport",
         85: "open_water_swimming", 99: "gravel_cycling", 103: "track_running", 104: "strength_training",
         105: "e_bike_fitness", 106: "e_bike_mountain", 107: "backcountry_skiing", 115: "trail_running",
         117: "skate_skiing", 118: "cross_country_skiing", 120: "pilates", 121: "yoga"}
RUN_IDS = {1, 22, 53, 59, 60, 103, 115}


# -- errors -----------------------------------------------------------------------------------

class SuuntoError(Exception):
    """Suunto didn't answer as hoped. `kind` is provider_error's error_type."""

    kind = "error"


class AuthRevoked(SuuntoError):
    """The person's grant no longer works: deauthorized at Suunto, or a refresh refused."""

    kind = "auth_revoked"


class RateLimited(SuuntoError):
    kind = "rate_limited"

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class Unreachable(SuuntoError):
    kind = "unreachable"


class RefreshRefused(SuuntoError):
    """invalid_grant on a refresh: the grant may be gone, or Suunto may be having a bad hour."""

    kind = "refresh_refused"


class Misconfigured(SuuntoError):
    """Suunto refused Daash's own subscription key: nothing the person can fix."""

    kind = "misconfigured"


# What a Suunto-only account (phase 2) hears when a tool needs something only Garmin
# gives Daash: neutral, and naming what does work, so the assistant can carry on.
NOT_ON_SUUNTO = ("Daash can't do that on a Suunto account yet. With Suunto, Daash reads your workouts, "
                 "sleep, overnight HRV and Suunto's Resources (get_activities, get_sleep_data, get_readiness); "
                 "it can't read a training calendar or the day's steps and stress, and can't put workouts "
                 "on a Suunto watch.")


class NotOnSuunto(NotSupported):
    """A tool asked a Suunto-only account for something Suunto doesn't give Daash.

    A NotSupported, so tool_errors answers with the sentence rather than a
    failed call, and _gather treats it as one missing piece of an answer.
    """

    def __init__(self) -> None:
        Exception.__init__(self, NOT_ON_SUUNTO)
        self.provider = NAME
        self.capability = None


# -- settings ----------------------------------------------------------------------------------

def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def oauth_url() -> str:
    return _env("SUUNTO_OAUTH_URL", "https://cloudapi-oauth.suunto.com").rstrip("/")


def api_url() -> str:
    return _env("SUUNTO_API_URL", "https://cloudapi.suunto.com").rstrip("/")


def redirect_uri() -> str:
    return _env("SUUNTO_REDIRECT_URI", DEFAULT_REDIRECT)


def _client_id() -> str:
    return _env("SUUNTO_CLIENT_ID")


def _client_secret() -> str:
    return _env("SUUNTO_CLIENT_SECRET")


def _subscription_key() -> str:
    return _env("SUUNTO_SUBSCRIPTION_KEY")


def webhook_secret() -> str:
    return _env("SUUNTO_WEBHOOK_SECRET")


def weekly_calls() -> int:
    try:
        return max(1, int(_env("SUUNTO_WEEKLY_CALLS", str(WEEKLY_CALLS_DEFAULT))))
    except ValueError:
        return WEEKLY_CALLS_DEFAULT


def configured() -> bool:
    """Whether Daash can connect people: the OAuth app and the subscription key are set."""
    return bool(_client_id() and _client_secret() and _subscription_key())


# -- the app's call budget (shared by everyone) ---------------------------------------------------

class AppBudget:
    """Calls to Suunto's data API for the whole app: a few a minute (in memory) and a week's
    worth (counted by `count`, which the server points at the database)."""

    def __init__(self, count: Callable[[str], int] | None = None, now: Callable[[], float] = time.time) -> None:
        self._count = count
        self._now = now
        self._lock = threading.Lock()
        self._minute: list[float] = []
        self._until = 0.0
        self._week_used: dict[str, int] = {}

    def _week(self) -> str:
        y, w, _ = datetime.fromtimestamp(self._now(), timezone.utc).isocalendar()
        return f"{y}-W{w:02d}"

    def take(self) -> None:
        with self._lock:
            now = self._now()
            if self._until > now:
                raise RateLimited("Suunto asked Daash to wait.", self._until - now)
            self._minute = [t for t in self._minute if now - t < 60]
            if len(self._minute) >= MINUTE_CALLS:
                raise RateLimited("Daash is reading Suunto as fast as it may.", 60 - (now - self._minute[0]))
            week = self._week()
            used = self._count(week) if self._count else self._week_used.get(week, 0) + 1
            if not self._count:
                self._week_used = {week: used}
            if used > weekly_calls():
                raise RateLimited("Daash has read Suunto as often as it may this week.")
            self._minute.append(now)

    def back_off(self, seconds: float) -> None:
        with self._lock:
            self._until = self._now() + max(1.0, seconds)

    def clear(self) -> None:
        with self._lock:
            self._minute.clear()
            self._until = 0.0
            self._week_used.clear()


BUDGET = AppBudget()


def _headers(token: str | None = None) -> dict[str, str]:
    h = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _retry_after(value: str | None) -> float | None:
    try:
        return max(0.0, float(value)) if value else None
    except ValueError:
        return None


def _first_line(text: str) -> str:
    return (text or "").strip().splitlines()[0][:200] if (text or "").strip() else ""


# -- tokens ----------------------------------------------------------------------------------

def _jwt_claims(token: str) -> dict[str, Any]:
    """The JWT's claims, unverified: only to read `user` and `exp` from a token Suunto just sent over TLS."""
    import base64

    try:
        part = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (IndexError, ValueError):
        return {}


def _credentials(body: Mapping[str, Any], now: float, keep: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """What's stored from a token answer: the tokens, when the access token runs out, the username."""
    access = str(body.get("access_token") or "")
    claims = _jwt_claims(access)
    expires_in = body.get("expires_in")
    if isinstance(expires_in, (int, float)) and expires_in > 0:
        expires_at = int(now + expires_in)
    elif isinstance(claims.get("exp"), (int, float)):
        expires_at = int(claims["exp"])
    else:
        expires_at = int(now + 3600)
    user = body.get("user") or claims.get("user") or (keep or {}).get("username")
    return {"access_token": access,
            "refresh_token": body.get("refresh_token") or (keep or {}).get("refresh_token"),
            "expires_at": expires_at, "username": str(user) if user else None}


class Tokens:
    """A person's tokens, refreshed before they run out, one refresh at a time per person.

    load(user_token) gives the stored credentials; save(user_token, credentials)
    writes new ones (store.update_provider_credentials).
    """

    def __init__(self, load: Callable[[str], Mapping[str, Any] | None], save: Callable[[str, dict], Any],
                 transport: httpx.BaseTransport | None = None, now: Callable[[], float] = time.time) -> None:
        self._load = load
        self._save = save
        self._transport = transport
        self._now = now
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock(self, who: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(who, threading.Lock())

    def access(self, who: str, stale: str | None = None) -> str:
        """A working access token for `who`. `stale` is a token Suunto just refused: refresh past it."""
        with self._lock(who):
            creds = self._load(who)
            if not creds or not creds.get("access_token"):
                raise AuthRevoked("Suunto isn't connected.")
            token = str(creds["access_token"])
            fresh = token != stale and float(creds.get("expires_at") or 0) - self._now() > REFRESH_MARGIN
            if fresh:
                return token
            try:
                new = self._refresh(creds)
            except RefreshRefused:
                # Suunto has refused good refresh tokens during an outage and accepted them later, so
                # the grant counts as gone only after REFUSALS_BEFORE_RECONNECT refusals in a row.
                refusals = int(creds.get("refusals") or 0) + 1
                self._save(who, {**creds, "refusals": refusals})
                if refusals >= REFUSALS_BEFORE_RECONNECT:
                    raise AuthRevoked("Suunto no longer accepts Daash's access. Reconnect to carry on.") from None
                raise SuuntoError("Suunto refused a token refresh; Daash will try again later.") from None
            self._save(who, new)
            return new["access_token"]

    def _refresh(self, creds: Mapping[str, Any]) -> dict[str, Any]:
        refresh = creds.get("refresh_token")
        if not refresh:
            raise AuthRevoked("Suunto needs you to connect again.")
        try:
            with httpx.Client(timeout=TIMEOUT, transport=self._transport) as http:
                r = http.post(oauth_url() + "/oauth/token", headers=_headers(),
                              data={"grant_type": "refresh_token", "refresh_token": refresh},
                              auth=(_client_id(), _client_secret()))
        except httpx.HTTPError as exc:
            raise Unreachable("Suunto didn't answer.") from exc
        if r.status_code == 401:
            raise Misconfigured("Suunto refused Daash's client id or secret.")
        if r.status_code == 400:
            raise RefreshRefused("Suunto refused the refresh token.")
        if r.status_code >= 400:
            raise SuuntoError(f"Suunto answered {r.status_code} to a token refresh.")
        try:
            body = r.json()
        except ValueError as exc:
            raise SuuntoError("Suunto answered a token refresh oddly.") from exc
        if not isinstance(body, dict) or not body.get("access_token"):
            raise SuuntoError("Suunto answered a token refresh without a token.")
        return _credentials(body, self._now(), keep=creds)


# -- the client: one person's calls --------------------------------------------------------------

class SuuntoClient:
    """Read-only data calls for one person (`who`, their Daash user token)."""

    def __init__(self, who: str, tokens: Tokens, budget: AppBudget = BUDGET,
                 transport: httpx.BaseTransport | None = None) -> None:
        self._who = who
        self._tokens = tokens
        self._budget = budget
        self._transport = transport

    def _send(self, path: str, params: Mapping[str, Any], token: str) -> httpx.Response:
        self._budget.take()
        h = {**_headers(token), "Ocp-Apim-Subscription-Key": _subscription_key()}
        try:
            with httpx.Client(timeout=TIMEOUT, transport=self._transport) as http:
                return http.get(api_url() + path, params={k: v for k, v in params.items() if v is not None}, headers=h)
        except httpx.HTTPError as exc:
            raise Unreachable("Suunto didn't answer.") from exc

    def _get(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        token = self._tokens.access(self._who)
        r = self._send(path, params or {}, token)
        if r.status_code == 401 and "SubscriptionKey" not in r.text and "RateLimit" not in r.text:
            # The token expired early or was replaced: refresh once and try once more.
            token = self._tokens.access(self._who, stale=token)
            r = self._send(path, params or {}, token)
        return self._answer(r)

    def _answer(self, r: httpx.Response) -> Any:
        text = r.text if r.status_code >= 400 else ""
        if r.status_code == 401 and "SubscriptionKey" in text:
            raise Misconfigured("Suunto refused Daash's subscription key.")
        quota = r.status_code == 403 and ("quota" in text.lower() or r.headers.get("Retry-After"))
        if r.status_code == 429 or quota or (r.status_code == 401 and "RateLimit" in text) or r.status_code == 503:
            wait = _retry_after(r.headers.get("Retry-After"))
            self._budget.back_off(wait or 60.0)
            raise RateLimited("Suunto asked Daash to wait.", wait)
        if r.status_code in (401, 403):
            raise AuthRevoked("Suunto no longer accepts Daash's access. Reconnect to carry on.")
        if r.status_code >= 400:
            raise SuuntoError(f"Suunto answered {r.status_code}: {_first_line(text)}")
        try:
            return r.json()
        except ValueError as exc:
            raise SuuntoError("Suunto answered with something that isn't JSON.") from exc

    def workouts(self, since: datetime, until: datetime, limit: int = 100) -> list[dict[str, Any]]:
        """Workouts that started in [since, until), by start time (not modification time)."""
        body = self._get("/v3/workouts", {"since": _ms(since), "until": _ms(until), "limit": limit,
                                           "filter-by-modification-time": "false"})
        rows = body.get("payload") if isinstance(body, dict) else body
        return [r for r in rows or [] if isinstance(r, dict)]

    def samples(self, kind: str, since: datetime, until: datetime) -> list[dict[str, Any]]:
        """247 sleep or recovery entries between two times (under 28 days apart)."""
        body = self._get(f"/247samples/{kind}", {"from": _ms(since), "to": _ms(until)})
        rows = body.get("payload") if isinstance(body, dict) else body
        return [r for r in rows or [] if isinstance(r, dict)]


def _ms(d: datetime) -> int:
    return int(d.timestamp() * 1000)


# -- signing in --------------------------------------------------------------------------------

class SuuntoConnector:
    """Connect and disconnect by OAuth, and fill the last four weeks once connected.

    A started sign-in is kept in memory for PENDING_SECONDS, bound to the
    person who started it; `state` is how the callback finds it.
    """

    def __init__(self, provider: "SuuntoProvider", transport: httpx.BaseTransport | None = None,
                 now: Callable[[], float] = time.time) -> None:
        self._provider = provider
        self._transport = transport
        self._now = now
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[str, float]] = {}
        self._signups: dict[str, tuple[str, float]] = {}

    def verify(self, auth: str, credentials: dict[str, Any]) -> str | None:
        raise ConnectError("Suunto connects through its own sign-in page: tap Connect.")

    def start(self, user_token: str) -> str:
        if not configured():
            raise ConnectError("Connecting Suunto isn't ready yet.")
        state = secrets.token_urlsafe(24)
        with self._lock:
            now = self._now()
            for k in [k for k, (_, at) in self._pending.items() if now - at > PENDING_SECONDS]:
                del self._pending[k]
            while len(self._pending) >= MAX_PENDING:
                self._pending.pop(next(iter(self._pending)))
            self._pending[state] = (user_token, now)
        return oauth_url() + "/oauth/authorize?" + urlencode({
            "response_type": "code", "client_id": _client_id(), "redirect_uri": redirect_uri(), "state": state})

    def claim(self, state: str | None) -> str | None:
        with self._lock:
            entry = self._pending.get(state or "")
        return entry[0] if entry and self._now() - entry[1] <= PENDING_SECONDS else None

    def finish(self, state: str | None, code: str | None) -> tuple[str, dict[str, Any], str | None]:
        """(user token, credentials to store, Suunto username) for a returning sign-in."""
        with self._lock:
            entry = self._pending.pop(state or "", None)
        if entry is None or self._now() - entry[1] > PENDING_SECONDS:
            raise ConnectError("That sign-in took too long or didn't start here. Tap Connect to try again.")
        user_token = entry[0]
        creds = self._exchange(code, "Tap Connect to try again.")
        return user_token, creds, creds["username"]

    # -- signing up with Suunto alone (phase 2, suunto_signup.py) --------------------------------
    # A sign-up has no Daash account yet: its state carries the waiting sign-in request
    # from Claude, ChatGPT or the Daash app (the OAuth "flow") instead of a person. Kept
    # apart from the Connect states, so neither can be taken for the other. Suunto has
    # one redirect for the app, so both come back to /app/connect/suunto/callback.

    def start_signup(self, flow: str) -> str:
        """Suunto's sign-in page for someone signing up (or back in) with Suunto alone."""
        if not configured():
            raise ConnectError("Signing in with Suunto isn't ready yet.")
        state = secrets.token_urlsafe(24)
        with self._lock:
            now = self._now()
            for k in [k for k, (_, at) in self._signups.items() if now - at > PENDING_SECONDS]:
                del self._signups[k]
            while len(self._signups) >= MAX_PENDING:
                self._signups.pop(next(iter(self._signups)))
            self._signups[state] = (flow, now)
        return oauth_url() + "/oauth/authorize?" + urlencode({
            "response_type": "code", "client_id": _client_id(), "redirect_uri": redirect_uri(), "state": state})

    def signup_flow(self, state: str | None) -> str | None:
        """The sign-in request a sign-up's state carries, or None when it isn't a (live) sign-up."""
        with self._lock:
            entry = self._signups.get(state or "")
        return entry[0] if entry and self._now() - entry[1] <= PENDING_SECONDS else None

    def finish_signup(self, state: str | None, code: str | None) -> tuple[str, dict[str, Any], str]:
        """(the waiting sign-in request, credentials to store, Suunto username) for a returning sign-up."""
        with self._lock:
            entry = self._signups.pop(state or "", None)
        if entry is None or self._now() - entry[1] > PENDING_SECONDS:
            raise ConnectError("That sign-in took too long. Start again from where you connected Daash.")
        creds = self._exchange(code, "Start again from where you connected Daash.")
        return entry[0], creds, creds["username"]

    def _exchange(self, code: str | None, again: str) -> dict[str, Any]:
        """Swap Suunto's code for tokens: the credentials to store, with the username always set."""
        if not code:
            raise ConnectError(f"Suunto didn't send Daash a sign-in code. {again}")
        try:
            with httpx.Client(timeout=TIMEOUT, transport=self._transport) as http:
                r = http.post(oauth_url() + "/oauth/token", headers=_headers(), auth=(_client_id(), _client_secret()),
                              data={"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri()})
        except httpx.HTTPError as exc:
            raise Unreachable("Suunto didn't answer.") from exc
        if r.status_code >= 400:
            raise ConnectError(f"Suunto didn't accept the sign-in. {again}")
        try:
            body = r.json()
        except ValueError:
            raise ConnectError(f"Suunto answered oddly. {again}") from None
        if not isinstance(body, dict) or not body.get("access_token"):
            raise ConnectError(f"Suunto didn't give Daash access. {again}")
        creds = _credentials(body, self._now())
        if not creds["username"]:
            # Webhooks name the person by it (and a sign-up is keyed on it): without it nothing could reach them.
            raise ConnectError(f"Suunto didn't say which account signed in. {again}")
        return creds

    def after_connect(self, user_token: str) -> None:
        """Fill the last four weeks (3 calls), so runs and the readiness baseline are there from day one."""
        try:
            self._provider.backfill(user_token)
        except SuuntoError as exc:
            log.warning("suunto backfill stopped: %s", exc.kind)
            from .. import provider_routes

            provider_routes.provider_failed(user_token, NAME, exc.kind, str(exc) if exc.kind == "auth_revoked" else None)

    def revoke(self, credentials: dict[str, Any]) -> None:
        token = credentials.get("access_token")
        if not token:
            return
        with httpx.Client(timeout=TIMEOUT, transport=self._transport) as http:
            r = http.get(oauth_url() + "/oauth/deauthorize", params={"client_id": _client_id()}, headers=_headers(token))
        if r.status_code >= 400 and r.status_code not in (401, 403):
            raise SuuntoError(f"Suunto answered {r.status_code} to the deauthorize.")

    # -- webhooks -------------------------------------------------------------------------------

    def signed(self, body: bytes, headers: Mapping[str, str]) -> bool:
        """Whether a webhook carries Suunto's signature over this exact body."""
        secret = webhook_secret()
        given = str(headers.get(SIGNATURE_HEADER) or headers.get("X-HMAC-SHA256-Signature") or "").strip().lower()
        if not secret or not given:
            return False
        want = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(want, given)

    def notified(self, body: bytes) -> int:
        """Keep what a (signed) webhook carries. The number of items kept."""
        return self._provider.take_notification(body)


# -- shapes ------------------------------------------------------------------------------------

def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _round(v: Any, places: int = 0) -> Any:
    n = _num(v)
    if n is None:
        return None
    return int(round(n)) if places == 0 else round(n, places)


def _hms(secs: Any) -> str | None:
    n = _num(secs)
    if not n or n <= 0:
        return None
    s = int(round(n))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _pace(distance_m: float | None, secs: float | None, per: float) -> str | None:
    if not distance_m or not secs or distance_m <= 0:
        return None
    s = round(secs / (distance_m / per))
    return f"{s // 60}:{s % 60:02d}"


def local_start(w: Mapping[str, Any]) -> datetime | None:
    """The workout's wall-clock start, labelled UTC (as the merge compares Garmin's): UTC start + offset."""
    start = _num(w.get("startTime"))
    if start is None:
        return None
    offset = _num(w.get("timeOffsetInMinutes")) or 0.0
    return datetime.fromtimestamp(start / 1000, timezone.utc) + timedelta(minutes=offset)


def workout_id(w: Mapping[str, Any]) -> str | None:
    key = w.get("workoutKey") or w.get("key") or w.get("workoutId")
    return str(key) if key else None


def activity_type(w: Mapping[str, Any]) -> str | None:
    a = w.get("activityId")
    if isinstance(a, int) and not isinstance(a, bool):
        return TYPES.get(a, f"activity_{a}")
    return None


def is_run(w: Mapping[str, Any]) -> bool:
    return w.get("activityId") in RUN_IDS


def _hr(w: Mapping[str, Any]) -> dict[str, Any]:
    hr = w.get("hrdata") if isinstance(w.get("hrdata"), dict) else {}
    avg = hr.get("workoutAvgHR") or hr.get("avg")
    top = hr.get("workoutMaxHR") or hr.get("hrmax")
    return {k: v for k, v in {"average_bpm": _round(avg) or None, "max_bpm": _round(top) or None}.items() if v}


def summarise_workout(w: Mapping[str, Any]) -> dict[str, Any]:
    """A Suunto workout in get_activities' shape, marked provider 'suunto'.

    Pace comes from distance over time, not from avgSpeed, whose unit Suunto's
    schema and examples disagree on (km/h against m/s).
    """
    distance = _num(w.get("totalDistance"))
    secs = _num(w.get("totalTime"))
    start = local_start(w)
    out = {
        "activity_id": workout_id(w),
        "provider": NAME,
        "via": VIA,
        "name": w.get("workoutName") or None,
        "type": activity_type(w),
        "start_local": start.strftime("%Y-%m-%d %H:%M:%S") if start else None,
        "distance_km": round(distance / 1000, 2) if distance and distance > 0 else None,
        "duration": _hms(secs),
        "duration_seconds": _round(secs),
        "pace_per_km": _pace(distance, secs, 1000.0),
        "pace_per_mile": _pace(distance, secs, 1609.344),
        "heart_rate": _hr(w) or None,
        "calories": _round(w.get("energyConsumption")) or None,
        "elevation_gain_m": _round(w.get("totalAscent")) or None,
        "recovery_time_hours": round(_num(w.get("recoveryTime")) / 3600, 1) if _num(w.get("recoveryTime")) else None,
        "device": w.get("device"),
    }
    return {k: v for k, v in out.items() if v not in (None, "", {}, [])}


def merge_key(w: Mapping[str, Any]) -> dict[str, Any]:
    """What providers/merge.py compares, from a Suunto workout."""
    return {"provider": NAME, "id": workout_id(w), "start": local_start(w),
            "distance_m": _num(w.get("totalDistance")), "duration_s": _num(w.get("totalTime"))}


def _iso(value: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def night_of(entry: Mapping[str, Any]) -> date | None:
    """The date a night belongs to: the local date it ended on (the morning you wake), as readiness keys nights.

    Suunto doesn't document which date a sleep belongs to; BedtimeEnd's own
    date (with its offset, when it carries one) is the closest to "the morning
    you woke". Check against a real account: a time sent in UTC for someone far
    east of UTC would land a day early.
    """
    data = entry.get("entryData") if isinstance(entry.get("entryData"), dict) else entry
    end = _iso(data.get("BedtimeEnd")) or _iso(entry.get("timestamp"))
    if end is None:
        return None
    if data.get("BedtimeEnd") is None and _num(data.get("Duration")):
        end = end + timedelta(seconds=float(data["Duration"]))
    return end.date()


def sleep_night(entry: Mapping[str, Any]) -> dict[str, Any] | None:
    """One sleep segment as Daash keeps it, or None for a nap or an empty segment.

    Asleep time is deep + light + REM: Suunto's Duration includes time awake.
    """
    data = entry.get("entryData") if isinstance(entry.get("entryData"), dict) else entry
    if data.get("IsNap"):
        return None
    stages = {k: _num(data.get(f)) for k, f in (("deep", "DeepSleepDuration"), ("light", "LightSleepDuration"),
                                                 ("rem", "REMSleepDuration"))}
    asleep = sum(v for v in stages.values() if v)
    if not asleep:
        asleep = _num(data.get("Duration")) or 0.0
    day = night_of(entry)
    if not asleep or day is None:
        return None
    return {"date": day.isoformat(), "asleep_seconds": round(asleep), "stages": {k: round(v) for k, v in stages.items() if v},
            "in_bed_seconds": _round(data.get("Duration")), "hrv_ms": _round(data.get("AvgHRV"), 1),
            "min_hr": _round(data.get("HRMin")), "avg_hr": _round(data.get("HRAvg")),
            "quality_score": _round(data.get("SleepQualityScore")), "feeling_1_to_5": _round(data.get("Feeling")),
            "bedtime_start": data.get("BedtimeStart"), "bedtime_end": data.get("BedtimeEnd")}


def recovery_day(entries: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Resources by day: the latest sample each day, as a percentage (Balance 0.96 = 96%)."""
    out: dict[str, dict[str, Any]] = {}
    for e in entries:
        data = e.get("entryData") if isinstance(e.get("entryData"), dict) else e
        at = _iso(e.get("timestamp"))
        bal = _num(data.get("Balance"))
        if at is None or bal is None:
            continue
        day = at.date().isoformat()
        if day not in out or out[day]["at"] < at.isoformat():
            out[day] = {"date": day, "at": at.isoformat(), "resources_pct": round(bal * 100)}
    return out


def sleep_shape(night: Mapping[str, Any]) -> dict[str, Any]:
    """A night in get_sleep_data's shape, marked as Suunto's."""
    total = night.get("asleep_seconds") or 0
    stages = night.get("stages") or {}
    return {k: v for k, v in {
        "date": night.get("date"),
        "provider": NAME,
        "source": "Suunto",
        "total_sleep": _hms(total),
        "total_sleep_hours": round(total / 3600, 2) if total else None,
        "asleep_at": night.get("bedtime_start"),
        "awake_at": night.get("bedtime_end"),
        "stages": {name: {"time": _hms(secs), "minutes": round(secs / 60),
                          "percent": round(secs / total * 100, 1) if total else None}
                   for name, secs in stages.items() if secs} or None,
        "suunto_sleep_quality": night.get("quality_score"),
        "average_hrv_ms": night.get("hrv_ms"),
        "lowest_heart_rate": night.get("min_hr"),
        "suunto_resources_pct": night.get("resources_pct"),
    }.items() if v not in (None, "", {}, [])}


# -- the provider ------------------------------------------------------------------------------

class SuuntoProvider(Provider):
    """Read-only, from what Suunto pushed (and the first four weeks, fetched once on connecting).

    Reads never call Suunto: they come from store.provider_items, so a person's
    runs and nights cost the app's small call budget nothing. client() is for
    the rare live call (the backfill). run(fn) is the provider interface's way
    in for a tool written against Garmin's client: for a Suunto-only account it
    answers NotOnSuunto (see run).

    store_ is the store module (or a stand-in) with provider_connection,
    provider_users, save_provider_items, provider_items,
    update_provider_credentials and count_provider_call.
    """

    name = NAME
    label = LABEL
    capabilities = frozenset({Capability.ACTIVITIES, Capability.SLEEP, Capability.HRV})

    def __init__(self, who: Callable[[], str | None], store_: Any,
                 transport: httpx.BaseTransport | None = None, budget: AppBudget | None = None,
                 now: Callable[[], float] = time.time) -> None:
        self._who = who
        self._store = store_
        self._transport = transport
        self._now = now
        self.budget = budget or AppBudget(lambda week: store_.count_provider_call(NAME, week), now)
        self.tokens = Tokens(self._load, self._save, transport, now)

    def _load(self, who: str) -> Mapping[str, Any] | None:
        conn = self.connected(who)
        return conn.credentials if conn else None

    def _save(self, who: str, creds: dict) -> None:
        self._store.update_provider_credentials(who, NAME, creds)

    def connected(self, user_token: str | None = None) -> Any:
        user_token = user_token or self._who()
        if not user_token:
            return None
        conn = self._store.provider_connection(user_token, NAME)
        return conn if conn is not None and conn.status == "connected" else None

    def client(self, user_token: str | None = None) -> SuuntoClient:
        user_token = user_token or self._who()
        if not user_token or self.connected(user_token) is None:
            raise AuthRevoked("Suunto isn't connected.")
        return SuuntoClient(user_token, self.tokens, self.budget, self._transport)

    def run(self, fn: Callable[[Any], Any]) -> Any:
        """Never: the tools' calls are Garmin's. Only a Suunto-only account (users.default_provider
        'suunto', phase 2) reaches this, through a tool with no Suunto answer of its own; it hears
        plainly what does work. The tools Suunto does answer read store.provider_items directly."""
        raise NotOnSuunto()

    def remembered(self, key: Any, ttl: float, fn: Callable[[Any], Any]) -> Any:
        return self.run(fn)  # reads come from the database; nothing to remember

    def forget(self, user_token: str | None = None) -> None:
        pass  # nothing held in memory; Disconnect deletes the stored items (store.delete_provider_connection)

    # -- keeping what arrives ---------------------------------------------------------------------

    def _keep(self, user_token: str, kind: str, items: list[tuple[str, int | None, dict]]) -> int:
        return self._store.save_provider_items(user_token, NAME, kind, items) if items else 0

    def keep_workouts(self, user_token: str, workouts: Iterable[Mapping[str, Any]], device: str | None = None) -> int:
        items = []
        for w in workouts:
            wid, start = workout_id(w), _num(w.get("startTime"))
            if not wid:
                continue
            row = dict(w)
            row.pop("extensions", None)  # streams are big; the summary fields are what Daash shows
            if device:
                row["device"] = device
            items.append((wid, int(start // 1000) if start else None, row))
        return self._keep(user_token, WORKOUT, items)

    def keep_sleep(self, user_token: str, entries: Iterable[Mapping[str, Any]]) -> int:
        items = []
        for e in entries:
            night = sleep_night(e)
            if night:
                at = datetime.fromisoformat(night["date"]).replace(tzinfo=timezone.utc)
                items.append((night["date"], int(at.timestamp()), night))
        return self._keep(user_token, SLEEP, items)

    def keep_recovery(self, user_token: str, entries: Iterable[Mapping[str, Any]]) -> int:
        items = []
        for day, row in recovery_day(entries).items():
            old = self._store.provider_items(user_token, NAME, RECOVERY, since=row["date"], until=row["date"])
            if old and old[0].get("at", "") > row["at"]:
                continue
            at = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
            items.append((day, int(at.timestamp()), row))
        return self._keep(user_token, RECOVERY, items)

    def take_notification(self, body: bytes) -> int:
        """A signed webhook's contents, kept for every Daash account linked to that Suunto username."""
        try:
            note = json.loads(body)
        except ValueError:
            return 0
        if not isinstance(note, dict):
            return 0
        username = str(note.get("username") or "")
        kind = str(note.get("type") or "")
        people = self._store.provider_users(NAME, username) if username else []
        kept = 0
        for who in people:
            if kind == "WORKOUT_CREATED" and isinstance(note.get("workout"), dict):
                gear = note.get("gear") if isinstance(note.get("gear"), dict) else {}
                kept += self.keep_workouts(who, [note["workout"]], gear.get("name"))
            elif kind == "SUUNTO_247_SLEEP_CREATED":
                kept += self.keep_sleep(who, _samples(note))
            elif kind == "SUUNTO_247_RECOVERY_CREATED":
                kept += self.keep_recovery(who, _samples(note))
        return kept

    def backfill(self, user_token: str) -> int:
        """The last BACKFILL_DAYS of workouts, nights and Resources: three calls."""
        client = self.client(user_token)
        until = datetime.fromtimestamp(self._now(), timezone.utc)
        since = until - timedelta(days=BACKFILL_DAYS)
        kept = self.keep_workouts(user_token, client.workouts(since, until))
        kept += self.keep_sleep(user_token, client.samples("sleep", since, until))
        kept += self.keep_recovery(user_token, client.samples("recovery", since, until))
        return kept

    # -- reading it back ------------------------------------------------------------------------

    def workouts(self, user_token: str, start: date, end: date) -> list[dict[str, Any]]:
        """Workouts that started (local date) from start to end inclusive, newest first."""
        since = int(datetime.combine(start - timedelta(days=1), datetime.min.time(), timezone.utc).timestamp())
        until = int(datetime.combine(end + timedelta(days=2), datetime.min.time(), timezone.utc).timestamp())
        rows = self._store.provider_items(user_token, NAME, WORKOUT, since=since, until=until)
        out = [w for w in rows if (s := local_start(w)) is not None and start <= s.date() <= end]
        out.sort(key=lambda w: _num(w.get("startTime")) or 0, reverse=True)
        return out

    def nights(self, user_token: str, start: date, end: date) -> dict[date, dict[str, Any]]:
        """Nights by the date they ended, from start to end inclusive, with that day's Resources."""
        lo = int(datetime.combine(start, datetime.min.time(), timezone.utc).timestamp())
        hi = int(datetime.combine(end, datetime.min.time(), timezone.utc).timestamp())
        nights = {date.fromisoformat(n["date"]): dict(n)
                  for n in self._store.provider_items(user_token, NAME, SLEEP, since=lo, until=hi)}
        for r in self._store.provider_items(user_token, NAME, RECOVERY, since=lo, until=hi):
            d = date.fromisoformat(r["date"])
            if d in nights:
                nights[d]["resources_pct"] = r.get("resources_pct")
        return nights


def _samples(note: Mapping[str, Any]) -> list[dict[str, Any]]:
    s = note.get("samples")
    if isinstance(s, dict):
        s = [s]
    return [x for x in s or [] if isinstance(x, dict)]
