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
- An OAuth app's limit is shared by all its people: 100 calls a day for each
  person, at least 5,000 a day, and an eighth of that (at least 2,500) in any
  rolling 15 minutes (forum post "API access to Intervals.icu", Dec 2026). It
  is not a cap per person, so a sign-up's backfill is fine. Every read is
  remembered (IntervalsProvider.remembered) and Budget keeps the whole app
  under the floor, with a share per person so one can't spend everyone's day.
  Each answer's X-RateLimit-Remaining ("<15 min>,<day>") is read, and a 429's
  Retry-After pauses every call, since the limit is the app's. A Python-urllib User-Agent is refused by Intervals.icu's firewall,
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
import re
import secrets
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlencode

try:  # mcp >= 2.2 ships httpx2; older installs have httpx
    import httpx2 as httpx
except ImportError:  # pragma: no cover
    import httpx

from .base import Capability, NotSupported, Provider
from .catalog import ConnectError

log = logging.getLogger(__name__)

NAME = "intervals"
LABEL = "Intervals.icu"
SCOPES = ("ACTIVITY:READ", "WELLNESS:READ")
# Dec 17: an Intervals.icu-only account also lets Daash put workouts on its calendar
# (intervals_calendar.py), which Intervals.icu sends on to the watch. Connecting
# Intervals.icu to a Garmin account asks only to read, as before.
# SETTINGS:READ lets Daash see whether Intervals.icu sends planned workouts on to the
# person's watch, and name the switch when it doesn't (forwarding()).
SIGNUP_SCOPES = SCOPES + ("CALENDAR:WRITE", "SETTINGS:READ")
DEFAULT_REDIRECT = "https://daash.run/app/connect/intervals/callback"
USER_AGENT = "Daash/1.0 (+https://daash.run)"
TIMEOUT = 15.0

# Intervals.icu's limits are the app's, shared by everyone (at least 5,000 a
# day and 2,500 in a rolling 15 minutes). Daash stops short of both so a
# restart that forgets the count can't reach them, and gives one person at most
# PERSON_DAILY of the day so a stuck screen can't spend it for everyone.
APP_DAILY = 4500
APP_WINDOW = 2000
WINDOW_SECONDS = 15 * 60
PERSON_DAILY = 300
# When Intervals.icu says this few calls are left, stop until it resets.
DAILY_RESERVE = 100
WINDOW_RESERVE = 50
# How long a read is answered from memory. Activities change when a watch
# syncs; wellness once a night. A call that would cross the budget is answered
# from an older copy when there is one.
ACTIVITIES_MEMORY = 15 * 60
WELLNESS_MEMORY = 60 * 60
# The person has this long to approve at Intervals.icu before the started
# sign-in is forgotten.
PENDING_SECONDS = 10 * 60
MAX_PENDING = 200

# Intervals.icu's own activity ids ("i" and digits); Garmin's are digits alone.
ACTIVITY_ID = re.compile(r"i\d{1,15}")
# A read is answered from memory this long: a finished activity rarely changes.
ACTIVITY_MEMORY = 60 * 60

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
    """Intervals.icu said 429, or Daash's own budget (the app's or this person's share) is spent."""

    kind = "rate_limited"

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class Unreachable(IntervalsError):
    kind = "unreachable"


# What an Intervals.icu-only account hears when a tool needs something only Garmin gives
# Daash: neutral, and naming what does work, so the assistant can carry on.
NOT_ON_INTERVALS = ("Daash can't do that on an Intervals.icu account yet. With Intervals.icu, Daash reads "
                    "your activities with their laps, and your sleep, HRV and resting heart rate "
                    "(get_activities, get_activity_details, get_sleep_data, get_readiness), and puts single "
                    "workouts on your Intervals.icu calendar (create_workout, schedule_workout); it can't build "
                    "a whole plan there or read the day's steps and stress yet.")


class NotOnIntervals(NotSupported):
    """A tool asked an Intervals.icu-only account for something Intervals.icu doesn't give Daash.

    A NotSupported, so tool_errors answers with the sentence rather than a failed call.
    """

    def __init__(self) -> None:
        Exception.__init__(self, NOT_ON_INTERVALS)
        self.provider = NAME
        self.capability = None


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


# -- budget and backoff, for the whole app ---------------------------------------------------

class Budget:
    """Calls Daash makes to Intervals.icu, counted for the whole app and per person.

    Intervals.icu counts an OAuth app's calls together (a day from midnight UTC,
    and a rolling 15 minutes), so the counts here are the app's, with a share
    per person on top. A 429, or an answer saying the app's calls are nearly
    used up, pauses everyone. Held in memory: Daash runs on one machine, and a
    restart that forgets the count is what the margins under the limits are for.
    """

    def __init__(self, app_daily: int = APP_DAILY, app_window: int = APP_WINDOW,
                 person_daily: int = PERSON_DAILY, now: Callable[[], float] = time.time) -> None:
        self.app_daily = app_daily
        self.app_window = app_window
        self.person_daily = person_daily
        self._now = now
        self._lock = threading.Lock()
        self._day_key = ""
        self._app_used = 0
        self._recent: deque[float] = deque()
        self._used: dict[str, int] = {}
        self._until = 0.0

    def _day(self) -> str:
        return time.strftime("%Y-%m-%d", time.gmtime(self._now()))

    def _roll(self) -> None:
        day = self._day()
        if day != self._day_key:
            self._day_key, self._app_used = day, 0
            self._used.clear()
        edge = self._now() - WINDOW_SECONDS
        while self._recent and self._recent[0] <= edge:
            self._recent.popleft()

    def used(self, who: str | None = None) -> int:
        """Calls today: one person's, or with no one named the whole app's."""
        with self._lock:
            self._roll()
            return self._app_used if who is None else self._used.get(who, 0)

    def take(self, who: str) -> None:
        """Count one call, or raise RateLimited when a limit or a pause says wait."""
        with self._lock:
            now = self._now()
            if self._until > now:
                raise RateLimited("Intervals.icu asked Daash to wait.", self._until - now)
            self._roll()
            if self._app_used >= self.app_daily:
                raise RateLimited("Daash has read Intervals.icu as often as it may today.", _to_midnight(now))
            if len(self._recent) >= self.app_window:
                raise RateLimited("Daash is reading Intervals.icu a lot just now.", self._recent[0] + WINDOW_SECONDS - now)
            if self._used.get(who, 0) >= self.person_daily:
                raise RateLimited("Daash has read your Intervals.icu as often as it may today.", _to_midnight(now))
            self._app_used += 1
            self._used[who] = self._used.get(who, 0) + 1
            self._recent.append(now)

    def back_off(self, seconds: float) -> None:
        """Pause every call for `seconds` (a 429's Retry-After)."""
        with self._lock:
            self._until = max(self._until, self._now() + max(1.0, seconds))

    def observe(self, remaining: str | None) -> None:
        """Read X-RateLimit-Remaining ("<15 min>,<day>") and pause when either is nearly spent."""
        try:
            window_left, day_left = (int(float(x)) for x in str(remaining or "").split(",")[:2])
        except ValueError:
            return
        if day_left <= DAILY_RESERVE:
            self.back_off(_to_midnight(self._now()))
        elif window_left <= WINDOW_RESERVE:
            self.back_off(60.0)

    def clear(self) -> None:
        with self._lock:
            self._day_key, self._app_used, self._until = "", 0, 0.0
            self._recent.clear()
            self._used.clear()


def _to_midnight(now: float) -> float:
    """Seconds until Intervals.icu's day resets (midnight UTC)."""
    return 86400 - now % 86400


BUDGET = Budget()


# -- the client: one person's token ------------------------------------------------------------

class IntervalsClient:
    """Read-only calls for one person. `who` is their Daash user token, for their share of the budget."""

    def __init__(self, access_token: str, who: str, budget: Budget = BUDGET,
                 transport: httpx.BaseTransport | None = None) -> None:
        self._token = access_token
        self._who = who
        self._budget = budget
        self._transport = transport

    def _get(self, path: str, params: Mapping[str, Any] | None = None, missing_ok: bool = False) -> Any:
        """GET path as JSON. With missing_ok, a 403 or 404 (an id that isn't theirs) answers None."""
        return self._request("GET", path, params, None, missing_ok)

    def write(self, method: str, path: str, params: Mapping[str, Any] | None = None, body: Any = None,
              missing_ok: bool = False) -> Any:
        """POST, PUT or DELETE (the calendar, intervals_calendar.py). With missing_ok a 404 answers None.

        A 403 here is a grant without the calendar, not a revoked token (reads still work)."""
        return self._request(method, path, params, body, missing_ok, writing=True)

    def _request(self, method: str, path: str, params: Mapping[str, Any] | None, body: Any,
                 missing_ok: bool, writing: bool = False) -> Any:
        self._budget.take(self._who)
        try:
            with httpx.Client(timeout=TIMEOUT, transport=self._transport) as http:
                r = http.request(method, base_url() + path,
                                 params={k: v for k, v in (params or {}).items() if v is not None},
                                 headers=_headers(self._token), json=body)
        except httpx.HTTPError as exc:
            raise Unreachable("Intervals.icu didn't answer.") from exc
        if writing and missing_ok and r.status_code == 404:
            return None
        if not writing and missing_ok and r.status_code in (403, 404):
            return None
        if writing and r.status_code == 403:
            from .intervals_calendar import CalendarNotGranted

            raise CalendarNotGranted()
        if r.status_code in (401, 403):
            raise AuthRevoked("Intervals.icu no longer accepts Daash's access. Reconnect to carry on.")
        self._budget.observe(r.headers.get("X-RateLimit-Remaining"))
        if r.status_code == 429:
            wait = _retry_after(r.headers.get("Retry-After"))
            self._budget.back_off(wait or 60.0)
            raise RateLimited("Intervals.icu asked Daash to wait.", wait)
        if r.status_code >= 400:
            raise IntervalsError(f"Intervals.icu answered {r.status_code}.")
        if writing and not r.content:
            return {}
        try:
            return r.json()
        except ValueError as exc:
            if writing:
                return {}
            raise IntervalsError("Intervals.icu answered with something that isn't JSON.") from exc

    def athlete(self) -> dict[str, Any]:
        """The athlete's own record (needs SETTINGS:READ): which watch apps are connected and send workouts."""
        row = self._get("/api/v1/athlete/0", missing_ok=True)
        return row if isinstance(row, dict) else {}

    def events(self, oldest: str, newest: str) -> list[dict[str, Any]]:
        """Calendar entries (planned workouts, notes, races) between two days, inclusive."""
        rows = self._get("/api/v1/athlete/0/events", {"oldest": oldest, "newest": newest})
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    def activities(self, oldest: date, newest: date, limit: int | None = None) -> list[dict[str, Any]]:
        """Activities started between two days (inclusive), newest first, as Intervals.icu sends them."""
        rows = self._get("/api/v1/athlete/0/activities",
                         {"oldest": oldest.isoformat(), "newest": newest.isoformat(), "limit": limit})
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    def activity(self, activity_id: str) -> dict[str, Any] | None:
        """One activity with its intervals (laps or detected reps), or None when it isn't theirs."""
        if not ACTIVITY_ID.fullmatch(str(activity_id)):
            return None
        row = self._get(f"/api/v1/activity/{activity_id}", {"intervals": "true"}, missing_ok=True)
        return row if isinstance(row, dict) else None

    def wellness(self, oldest: date, newest: date) -> list[dict[str, Any]]:
        """One record per day (id is the date): sleep, HRV, resting HR, readiness, load."""
        rows = self._get("/api/v1/athlete/0/wellness", {"oldest": oldest.isoformat(), "newest": newest.isoformat()})
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


# -- does Intervals.icu send planned workouts on to the watch? -----------------------------------

# Watch apps Intervals.icu can send planned workouts to: (label, connected when, sends when),
# from the athlete record. Each box sits under Intervals.icu's Settings, Connections, with an
# "Upload planned workouts" tick that is off until the person ticks it.
WATCH_APPS = (
    ("COROS", ("coros_user_id",), "coros_upload_workouts"),
    ("Garmin", ("icu_garmin_training", "icu_garmin_health"), "icu_garmin_upload_workouts"),
    ("Wahoo", ("wahoo_user_id",), "wahoo_upload_workouts"),
    ("Suunto", ("suunto_sync_activities", "suunto_upload_workouts"), "suunto_upload_workouts"),
    ("Zepp", ("zepp_sync_activities", "zepp_upload_workouts"), "zepp_upload_workouts"),
    ("Huawei", ("huawei_sync_activities", "huawei_upload_workouts"), "huawei_upload_workouts"),
)
SWITCH = "Upload planned workouts"


def forwarding(athlete: Mapping[str, Any]) -> dict[str, Any]:
    """{"sends": [labels], "off": [connected labels not sending]} from the athlete record."""
    sends, off = [], []
    for label, connected_by, sends_by in WATCH_APPS:
        if not any(athlete.get(k) for k in connected_by):
            continue
        (sends if athlete.get(sends_by) else off).append(label)
    return {"sends": sends, "off": off}


def forwarding_step(state: Mapping[str, Any] | None) -> str | None:
    """What to do so planned workouts reach the watch, in plain words; None when they will (or unknown)."""
    if not state or state.get("sends"):
        return None
    if state.get("off"):
        first = state["off"][0]
        return (f"Your Intervals.icu is linked to {first}. To get Daash's workouts onto it, open Settings, then "
                f"Connections, in Intervals.icu and tick \"{SWITCH}\" in the {first} box. Until then they stay on "
                "the Intervals.icu calendar.")
    return ("Connect your watch's app in Intervals.icu (Settings, then Connections: COROS, Garmin, Wahoo or "
            f"Suunto) and tick \"{SWITCH}\" there. Until then Daash's workouts stay on the Intervals.icu calendar.")


FORWARDING_MEMORY = 600
_FORWARDING: dict[str, tuple[float, dict[str, Any]]] = {}


def forwarding_for(client: "IntervalsClient", scope: str, key: str, now: Callable[[], float] = time.time,
                   fresh: bool = False) -> dict[str, Any] | None:
    """forwarding() for this person, kept 10 minutes; None without SETTINGS:READ or when it can't be read."""
    if not any(s.strip().startswith("SETTINGS:") for s in str(scope or "").split(",")):
        return None
    kept = _FORWARDING.get(key)
    if kept and not fresh and now() - kept[0] < FORWARDING_MEMORY:
        return kept[1]
    try:
        athlete = client.athlete()
    except IntervalsError:
        return None
    if not athlete:
        return None
    state = forwarding(athlete)
    _FORWARDING[key] = (now(), state)
    return state


# -- their running settings (threshold pace, threshold heart rate, zones) ------------------------

_SETTINGS: dict[str, tuple[float, dict[str, Any] | None]] = {}


def run_settings(athlete: Mapping[str, Any]) -> dict[str, Any] | None:
    """The athlete record's running settings, Daash's way (Dec 19): threshold pace in seconds per km
    (Intervals.icu keeps it in metres per second), threshold and max heart rate, and the heart-rate
    zones' upper bounds in bpm. None when there is no running entry or nothing in it."""
    entry = next((e for e in athlete.get("sportSettings") or [] if isinstance(e, Mapping)
                  and any(str(t) in ("Run", "TrailRun", "VirtualRun") for t in e.get("types") or [])), None)
    if not entry:
        return None
    pace = entry.get("threshold_pace")
    zones = [int(z) for z in entry.get("hr_zones") or [] if isinstance(z, (int, float)) and z > 0]
    out = {
        "threshold_pace_s_per_km": round(1000.0 / float(pace)) if isinstance(pace, (int, float)) and pace > 0 else None,
        "lthr": int(entry["lthr"]) if isinstance(entry.get("lthr"), (int, float)) and entry["lthr"] > 0 else None,
        "max_hr": int(entry["max_hr"]) if isinstance(entry.get("max_hr"), (int, float)) and entry["max_hr"] > 0 else None,
        "hr_zones": zones if zones == sorted(zones) else None,
    }
    return out if any(v for v in out.values()) else None


def zones_text(upper: Sequence[int] | None) -> str | None:
    """'Z1 to 138, Z2 to 153, ... bpm': Intervals.icu's zones by their top, as it keeps them."""
    if not upper:
        return None
    return ", ".join(f"Z{i} to {b}" for i, b in enumerate(upper, start=1)) + " bpm"


def pace_text(seconds_per_km: Any) -> str | None:
    if not isinstance(seconds_per_km, (int, float)) or seconds_per_km <= 0:
        return None
    s = int(round(seconds_per_km))
    return f"{s // 60}:{s % 60:02d} /km"


def settings_for(client: "IntervalsClient", scope: str, key: str, now: Callable[[], float] = time.time) -> dict[str, Any] | None:
    """run_settings() for this person, kept 10 minutes; None without SETTINGS:READ or when unreadable."""
    if not any(s.strip().startswith("SETTINGS:") for s in str(scope or "").split(",")):
        return None
    kept = _SETTINGS.get(key)
    if kept and now() - kept[0] < FORWARDING_MEMORY:
        return kept[1]
    try:
        athlete = client.athlete()
    except IntervalsError:
        return None
    found = run_settings(athlete) if athlete else None
    _SETTINGS[key] = (now(), found)
    return found


# Every watch app Intervals.icu can be connected to that Daash tells apart, by what the athlete
# record shows when it is connected (Polar sends nothing back, so it isn't in WATCH_APPS).
CONNECTED_BY = {label: keys for label, keys, _ in WATCH_APPS}
CONNECTED_BY["Polar"] = ("polar_sync_activities",)
# Watches Daash reaches directly: an Intervals.icu account fed only by these is steered there.
# Suunto left this list on Dec 23: its owners come through Intervals.icu until its own API is open.
DIRECT = ("Garmin",)


def connected_watches(athlete: Mapping[str, Any]) -> list[str]:
    return [label for label, keys in CONNECTED_BY.items() if any(athlete.get(k) for k in keys)]


def testers() -> set[str]:
    """INTERVALS_SIGNUP_TESTERS (a Fly secret, never in the repository): comma-separated emails or athlete
    ids whose Intervals.icu may be fed by Garmin alone and still sign up, so Daash's own people
    can try the Intervals.icu route with the watch they have. Lower-cased; empty by default."""
    return {t.strip().lower() for t in (os.environ.get("INTERVALS_SIGNUP_TESTERS") or "").split(",") if t.strip()}


def is_tester(athlete: Mapping[str, Any]) -> bool:
    """Whether this athlete record (its email or id) is on the tester list. The email is compared, never kept."""
    listed = testers()
    if not listed:
        return False
    email = str(athlete.get("email") or "").strip().lower()
    athlete_id = str(athlete.get("id") or "").strip().lower()
    return bool((email and email in listed) or (athlete_id and athlete_id in listed))


def direct_only(credentials: Mapping[str, Any], user_token: str = "") -> str | None:
    """The watch in DIRECT (Garmin) when the person's Intervals.icu gets its activities only from it.

    None when it has another watch too, none at all, the settings can't be read (no
    SETTINGS:READ grant, or Intervals.icu didn't answer), or the athlete is on the tester list."""
    token = credentials.get("access_token")
    if not token or not any(s.strip().startswith("SETTINGS:")
                            for s in str(credentials.get("scope") or "").split(",")):
        return None
    try:
        athlete = IntervalsClient(token, user_token or "signup").athlete()
    except IntervalsError:
        return None
    if athlete and is_tester(athlete):
        return None
    watches = connected_watches(athlete) if athlete else []
    if watches and all(w in DIRECT for w in watches):
        return watches[0]
    return None


def watch_step_at_signup(credentials: Mapping[str, Any], user_token: str) -> str | None:
    """For the sign-up's Allow page: the step that gets planned workouts to the watch, when one is missing."""
    token = credentials.get("access_token")
    if not token:
        return None
    state = forwarding_for(IntervalsClient(token, user_token), str(credentials.get("scope") or ""), user_token,
                           fresh=True)
    return forwarding_step(state)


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
        # Sign-ups with Intervals.icu alone: state -> (the app's waiting request, verifier, when).
        self._signups: dict[str, tuple[str, str, float]] = {}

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
            raise ConnectError("That sign-in took too long or didn't start here. Tap Connect to try again.",
                               reason="state_expired")
        user_token, verifier, _ = entry
        creds = self._exchange(code, verifier, "Tap Connect to try again.")
        return user_token, creds, creds.get("athlete_id")

    def _exchange(self, code: str | None, verifier: str, again: str) -> dict[str, Any]:
        """Swap Intervals.icu's code (with the PKCE verifier and the secret) for the credentials to store."""
        if not code:
            raise ConnectError(f"Intervals.icu didn't send Daash a sign-in code. {again}", reason="no_code")
        try:
            with httpx.Client(timeout=TIMEOUT, transport=self._transport) as http:
                r = http.post(base_url() + "/api/oauth/token", headers=_headers(), data={
                    "client_id": _client_id(), "client_secret": _client_secret(), "code": code,
                    "code_verifier": verifier, "redirect_uri": redirect_uri(), "grant_type": "authorization_code"})
        except httpx.HTTPError as exc:
            raise Unreachable("Intervals.icu didn't answer.") from exc
        if r.status_code >= 400:
            raise ConnectError(f"Intervals.icu didn't accept the sign-in. {again}", reason="token_refused")
        try:
            body = r.json()
        except ValueError:
            raise ConnectError(f"Intervals.icu answered oddly. {again}", reason="token_unreadable") from None
        token = body.get("access_token") if isinstance(body, dict) else None
        if not token:
            raise ConnectError(f"Intervals.icu didn't give Daash access. {again}", reason="no_token")
        granted = [s.strip() for s in str(body.get("scope") or "").replace(" ", ",").split(",") if s.strip()]
        if not any(s.startswith("ACTIVITY:") for s in granted) and not any(s.startswith("WELLNESS:") for s in granted):
            raise ConnectError("Daash needs to read your activities or wellness: leave them ticked on "
                               f"Intervals.icu's page. {again}", reason="scopes_missing")
        athlete = body.get("athlete") if isinstance(body.get("athlete"), dict) else {}
        athlete_id = str(athlete.get("id")) if athlete.get("id") is not None else None
        # Only what reads need. The athlete's name isn't kept.
        return {"access_token": token, "scope": ",".join(granted), "athlete_id": athlete_id}

    # -- signing up with Intervals.icu alone (intervals_signup.py) -------------------------------

    def start_signup(self, flow: str) -> str:
        """Intervals.icu's page for someone signing up (or back in) with Intervals.icu alone.

        The same redirect as Connect; signup_flow() tells the callback this state is a sign-up."""
        if not configured():
            raise ConnectError("Signing in with Intervals.icu isn't ready yet.")
        verifier, challenge = _pkce()
        state = secrets.token_urlsafe(24)
        with self._lock:
            now = self._now()
            for k in [k for k, (_, _, at) in self._signups.items() if now - at > PENDING_SECONDS]:
                del self._signups[k]
            while len(self._signups) >= MAX_PENDING:
                self._signups.pop(next(iter(self._signups)))
            self._signups[state] = (flow, verifier, now)
        return base_url() + "/oauth/authorize?" + urlencode({
            "client_id": _client_id(), "redirect_uri": redirect_uri(), "scope": ",".join(SIGNUP_SCOPES),
            "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})

    def signup_flow(self, state: str | None) -> str | None:
        """The sign-in request a sign-up's state carries, or None when it isn't a (live) sign-up."""
        with self._lock:
            entry = self._signups.get(state or "")
        return entry[0] if entry and self._now() - entry[2] <= PENDING_SECONDS else None

    def finish_signup(self, state: str | None, code: str | None) -> tuple[str, dict[str, Any], str]:
        """(the waiting sign-in request, credentials to store, athlete id) for a returning sign-up."""
        with self._lock:
            entry = self._signups.pop(state or "", None)
        if entry is None or self._now() - entry[2] > PENDING_SECONDS:
            raise ConnectError("That sign-in took too long. Start again from where you connected Daash.",
                               reason="state_expired")
        creds = self._exchange(code, entry[1], "Start again from where you connected Daash.")
        if not creds.get("athlete_id"):
            raise ConnectError("Intervals.icu didn't say which athlete signed in. "
                               "Start again from where you connected Daash.", reason="no_athlete")
        return entry[0], creds, creds["athlete_id"]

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


def night_shape(w: Mapping[str, Any]) -> dict[str, Any] | None:
    """A day's wellness record as get_sleep_data's night, marked as Intervals.icu's; None with no sleep or HRV."""
    secs = w.get("sleepSecs")
    out = {
        "date": w.get("id"),
        "provider": NAME,
        "source": "Intervals.icu",
        "total_sleep": _hms(secs),
        "total_sleep_hours": round(secs / 3600, 2) if isinstance(secs, (int, float)) and secs > 0 else None,
        "sleep_score": _round(w.get("sleepScore")),
        "sleep_quality_1_to_4": _round(w.get("sleepQuality")),
        "average_hrv_ms": _round(w.get("hrv"), 1),
        "hrv_sdnn_ms": _round(w.get("hrvSDNN"), 1),
        "resting_heart_rate": _round(w.get("restingHR")),
        "avg_sleeping_hr": _round(w.get("avgSleepingHR")),
        "readiness_from_watch": _round(w.get("readiness")),
    }
    out = {k: v for k, v in out.items() if v not in (None, "", {}, [])}
    return out if set(out) - {"date", "provider", "source"} else None


def is_run(a: Mapping[str, Any]) -> bool:
    return str(a.get("type") or "") in ("Run", "TrailRun", "VirtualRun")


def window(start: date | None, end: date | None, today: date, limit: int) -> tuple[date, date]:
    """The days to ask Intervals.icu for: the asked range, or enough recent weeks for `limit` activities."""
    if start:
        return start, end or today
    return today - timedelta(days=max(28, limit * 4)), today


# Intervals.icu's interval kinds, as get_activity_details names a structured lap's.
LAP_KINDS = {"WORK": "interval", "RECOVERY": "recovery"}
RIDES = {"cycling", "virtual_ride", "gravel_cycling", "mountain_biking"}


def steps_per_minute(cadence: Any) -> float | None:
    """On foot, Intervals.icu's cadence counts one leg (90 is 180 steps a minute). A ride's is rpm already."""
    return cadence * 2 if isinstance(cadence, (int, float)) else None


def summarise_lap(lap: Mapping[str, Any], index: int, ride: bool = False) -> dict[str, Any]:
    """One of Intervals.icu's intervals in get_activity_details' split shape."""
    distance = lap.get("distance")
    secs = lap.get("moving_time") or lap.get("elapsed_time")
    speed = lap.get("average_speed")
    out = {
        "split": index,
        "label": lap.get("label") or None,
        "intensity": LAP_KINDS.get(str(lap.get("type") or "")),
        "distance_km": round(distance / 1000, 2) if isinstance(distance, (int, float)) and distance > 0 else None,
        "duration": _hms(secs),
        "avg_hr": _round(lap.get("average_heartrate")),
        "max_hr": _round(lap.get("max_heartrate")),
        "elevation_gain_m": _round(lap.get("total_elevation_gain")),
    }
    if ride:
        out["avg_speed_kmh"] = _round(speed * 3.6, 1) if isinstance(speed, (int, float)) and speed > 0 else None
        out["avg_cadence_rpm"] = _round(lap.get("average_cadence"))
        out["avg_power_w"] = _round(lap.get("average_watts"))
    else:
        out["pace_per_km"] = _pace(distance, secs, 1000.0)
        out["avg_cadence_spm"] = _round(steps_per_minute(lap.get("average_cadence")))
    return {k: v for k, v in out.items() if v not in (None, "", {}, [])}


def details(a: Mapping[str, Any]) -> dict[str, Any]:
    """An Intervals.icu activity in get_activity_details' shape: its summary and its splits."""
    summary = summarise_activity(a)
    ride = summary.get("type") in RIDES
    laps = [i for i in a.get("icu_intervals") or [] if isinstance(i, dict)]
    splits = [summarise_lap(lap, n, ride) for n, lap in enumerate(laps, start=1)]
    return {k: v for k, v in {
        "activity_id": a.get("id"),
        "summary": summary,
        "splits_count": len(splits) or None,
        "splits": splits or None,
        "source": "Intervals.icu",
        "note": None if splits else "Intervals.icu has no laps or intervals for this activity.",
    }.items() if v not in (None, "", {}, [])}


class IntervalsOnly(Provider):
    """The provider an Intervals.icu-only account's tools run against (users.default_provider 'intervals').

    The tools' calls are Garmin's. run() hands them an IntervalsCalendar, which answers
    the workout and calendar calls against Intervals.icu; any other call (a tool with no
    Intervals.icu answer of its own) hears plainly what does work (NotOnIntervals).
    The tools that do answer (server._on_intervals) read through IntervalsProvider.
    """

    name = NAME
    label = LABEL
    capabilities = frozenset({Capability.ACTIVITIES, Capability.SLEEP, Capability.HRV})

    def __init__(self, calendar: Callable[[], Any] | None = None) -> None:
        """calendar() is the current person's IntervalsCalendar (intervals_calendar.py), when wired."""
        self._calendar = calendar

    def run(self, fn: Callable[[Any], Any]) -> Any:
        # Dec 17: the workout tools' calls go to the person's Intervals.icu calendar;
        # any other Garmin call still answers NotOnIntervals (IntervalsCalendar.__getattr__).
        if self._calendar is None:
            raise NotOnIntervals()
        return fn(self._calendar())

    def remembered(self, key: Any, ttl: float, fn: Callable[[Any], Any]) -> Any:
        return self.run(fn)

    def forget(self, user_token: str | None = None) -> None:
        pass
