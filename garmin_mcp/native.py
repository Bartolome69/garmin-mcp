"""The native app's API: /app/api/v1/*, for the iOS and Android app in mobile/.

A fourth door onto the same Garmin account, beside the MCP server, its cards
and the web app. Every answer is read from Garmin through the same tool
functions Claude calls, inside the per-person context SessionBinding sets up
from the bearer token, and worked into numbers by the deterministic engines
in garmin_mcp/domain/. Every number is the same with the app's Coach on or
off: the Coach's lines (coach_lines.py) are one text field added to a payload
already built, for the people who have the Coach and only when the app asks,
and a screen answers without its line rather than wait on a model.

What is kept here, and why:
    native_plans      one row a person: the plan onboarding made, so weeks 2..N
                      show on Plan as not on the watch yet without being written
                      to Garmin (store.py)
    native_watch_ops  one row per watch operation the person confirmed, keyed by
                      the app's id, so a retried send never writes twice
    native_prefs      source priority, pairs kept apart, devices asked for, and the
                      weeks the person changed (so "Trim week N" is only ever about those)
    _PROPOSALS        proposals issued in the last hour, bounded in memory (a few
                      a person, so one busy account only pushes out its own), so a
                      replace sent back can be checked against what was shown
    _READINESS        the day's readiness inputs, bounded in memory
    _SYNCED           the watch's last sync, for five minutes, bounded
    coach_lines       the Coach's lines and each person's daily count, bounded

The only writes to the watch are POST /app/api/v1/watch/ops, each one an
operation the person confirmed on the app's confirm sheet, carrying only what
it names, and POST /app/api/v1/plan/remove {"confirm": "remove"}, the plan
removed after the app's destructive confirm (remove_plan for every Daash plan
from today on). Everything else reads.

Errors the app understands: 401 signed out (SessionBinding), 409 with
code "reconnect_needed" when Garmin needs signing in again, a readable
{"error"} otherwise (4xx not worth retrying, 5xx worth it).
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import functools
import json
import logging
import re
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping, Sequence

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from . import app as app_mod
from . import gate as gate_mod
from . import calibrated, clock, coach_memory, language, metrics, plan_builder, plan_history, race_result, recovery, store, stream, swimming, title_words, training_plan, units
from . import run_detail as run_detail_mod
from . import server as server_mod
from . import share as share_mod
from . import zones as zones_mod
from .bounded import BoundedDict
from .formatting import drop_empty
from .purpose import label as run_purpose_label, purpose as run_purpose
from .domain import adjust, connections, load as load_engine, onboarding, paces as pace_engine, plan_frame, postrun, proposal, readiness
from .domain import workout as workout_rules
from .domain.model import DAYS, Activity, Session, finish_time, mmss, short_date
from .providers import intervals as intervals_mod, merge as provider_merge, suunto as suunto_mod
from .server import mcp

log = logging.getLogger(__name__)

V1 = app_mod.API_PREFIX + "v1/"

# -- words ------------------------------------------------------------------------

# Garmin's session types (training_plan's) as the app's: SessionType in mobile/.
DOMAIN_TYPES = {"easy": "easy", "recovery": "recovery", "long": "long", "threshold": "tempo", "sub": "tempo",
                "tempo": "tempo", "intervals": "intervals", "race": "race", "strength": "strength", "rest": "rest"}
TYPE_LABELS = {"easy": "Easy", "recovery": "Recovery", "tempo": "Tempo", "intervals": "Intervals", "long": "Long",
               "race": "Race", "strength": "Strength", "rest": "Rest", "other": "Other"}
SHORT_LABELS = {**TYPE_LABELS, "intervals": "Int", "strength": "Str", "recovery": "Rec"}
LETTERS = "MTWTFSS"
SESSION_WORDS = {"easy": "easy run", "recovery": "recovery run", "long": "long run", "tempo": "tempo",
                 "intervals": "intervals", "race": "race", "strength": "strength session", "other": "session"}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

RECONNECT = "Garmin needs you to sign in again."
EXPIRED = "This change has expired. Start again from the plan."
NOT_RUN = "Only runs open here for now."
SLEEP_EXPLAINED = ("From your watch overnight. Daash compares last night with your own last 28 nights, "
                   "not a population average.")
HRV_EXPLAINED = ("Measured overnight by your watch. Daash compares it with your own last 60 days, "
                 "not a population average.")
LOAD_EXPLAINED = "Your last 7 days of training against your last 28. Above 1.3 counts as a low signal."

# How far the onboarding goal may be: the calendar's own horizon.
MAX_GOAL_DAYS = training_plan.MAX_WEEKS_AHEAD * 7
LEVELS = ("new", "regular", "exp")

# -- what is remembered, and for how long ------------------------------------------

# Each bounded, whoever uses the app: at most a few tens of MB between them.
PROPOSAL_TTL = 3600
# person -> their last few proposals (pid -> what was shown), a few KB each. Each person
# holds at most PROPOSALS_EACH, so proposing over and over only pushes out your own.
PROPOSALS_EACH = 10
_PROPOSALS: dict[str, BoundedDict] = BoundedDict(400)                      # <= 4,000 proposals
READINESS_TTL = 3600
_READINESS: dict[tuple[str, str], dict[str, Any]] = BoundedDict(1000)      # ~120 numbers each
SYNC_TTL = 300
_SYNCED: dict[str, tuple[float, Any]] = BoundedDict(5000)                  # one small dict each
_BUILT: dict[tuple[str, int], Any] = BoundedDict(200)                      # one plan's weeks each
ACTIVITY_MEMORY = 300
IMPORT_DAYS = 84


# -- typed errors -------------------------------------------------------------------

class Reconnect(Exception):
    """Garmin's sign-in is gone: the app shows Reconnect."""


class Refused(Exception):
    """A request the app can't make work by retrying: said in words, with its status."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


class GarminFailed(Exception):
    """Garmin didn't manage it this time: worth trying again."""


def _reconnect_words(text: str) -> bool:
    from . import hosted

    text = str(text or "")
    return (text.strip() == hosted.RECONNECT_HINT.strip() or "Connect again" in text
            or "no longer accepts this connection" in text or "cached Garmin session is no longer valid" in text)


def _checked(result: Any) -> Any:
    """A tool's answer, or the typed error its {"error"} stands for."""
    if isinstance(result, BaseException):
        _raise_for(result)
    if isinstance(result, dict) and result.get("error"):
        if _reconnect_words(result["error"]):
            raise Reconnect()
        raise GarminFailed(str(result["error"]))
    return result


def _raise_for(exc: BaseException) -> None:
    from . import official
    from .session import GarminAuthError

    if isinstance(exc, (Reconnect, Refused, GarminFailed)):
        raise exc
    if isinstance(exc, GarminAuthError) and "429" not in str(exc):
        raise Reconnect() from exc
    if isinstance(exc, official.OfficialError) and _reconnect_words(str(exc)):
        raise Reconnect() from exc
    raise GarminFailed(str(exc)) from exc


def _typed(handler):
    """The app's error shapes: 409 reconnect_needed, a readable 4xx, or a 5xx worth retrying."""

    @functools.wraps(handler)
    async def answered(request: Request) -> Response:
        try:
            try:
                return await handler(request)
            except (Reconnect, Refused, GarminFailed):
                raise
            except Exception as exc:  # noqa: BLE001 - sorted below; the rest is _safe's 500
                from . import official
                from .session import GarminAuthError

                if isinstance(exc, (GarminAuthError, official.OfficialError)):
                    _raise_for(exc)
                raise
        except Reconnect:
            return _json({"error": RECONNECT, "code": "reconnect_needed", "provider": "Garmin"}, 409)
        except Refused as exc:
            return _json({"error": str(exc)}, exc.status)
        except GarminFailed as exc:
            log.info("native route %s: Garmin failed (%s)", request.url.path, str(exc)[:120])
            return _json({"error": "Garmin didn't answer just now. Try again in a moment."}, 502)

    return answered


# Strings the app shows as the person (or Garmin) wrote them (a session's or a run's title), and the workout the
# watch is sent: left in whatever unit they were written in when a person on miles is answered. A step's "name"
# is not one: it is its length, "2 km", which Daash writes.
OWN_WORDS = frozenset({"workout_name", "activity_name", "title", "title_raw", "workout"})


def _json(body: Any, status: int = 200, as_is: bool = False) -> JSONResponse:
    """Every answer, in the person's own unit (Dec 5): the sentences Daash wrote say miles for a Garmin set to
    miles, and X-Daash-Units says which, so the app turns the km figures it draws from (distanceKm and the like,
    which stay km underneath) the same way (src/domain/units.ts). as_is: the caller has done its own (Progress)."""
    miles = units.miles()
    if miles and not as_is and isinstance(body, (dict, list)):
        body = share_mod.miles_json(body, own=OWN_WORDS)
    return JSONResponse(body, status_code=status, headers={
        "Cache-Control": "no-store", "X-Daash-Build": app_mod.APP_BUILD, "X-Daash-Units": "mi" if miles else "km"})


async def _body(request: Request) -> dict[str, Any]:
    try:
        found = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise Refused("That request wasn't readable.") from None
    if not isinstance(found, dict):
        raise Refused("That request wasn't readable.")
    return found


def _person() -> str:
    from . import official

    token = official.current() or ""
    user = store.get_user(token) if token else None
    return (user.email_hash if user and user.email_hash else None) or token


# -- small words and numbers ------------------------------------------------------------

def _dtype(kind: Any) -> str:
    return DOMAIN_TYPES.get(str(kind or ""), "other")


def _day(d: date) -> str:
    return f"{DAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]}"


def _range_words(monday: date) -> str:
    return plan_frame.week_range_words(monday)


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _iso_day(value: Any) -> date:
    """A calendar day written YYYY-MM-DD and nothing else. ValueError otherwise.

    date.fromisoformat also takes "20270424" and "2027-W16-6" (3.11+), and a timestamp is refused
    by it only by luck of its length. A race date is the one the person typed, so it has one
    spelling: a timestamp is never cut to its date, which is the day before east of UTC.
    """
    text = value if isinstance(value, str) else ""
    if not _ISO_DAY.fullmatch(text):
        raise ValueError("not a YYYY-MM-DD date")
    return date.fromisoformat(text)


def _stored_day(value: Any) -> date | None:
    """A day read back from a stored record: None when it is missing or not a date."""
    try:
        return _iso_day(value)
    except ValueError:
        return None


def _hm(minutes: float) -> str:
    m = int(round(minutes))
    return f"{m // 60}:{m % 60:02d}"


def _gap(minutes: float) -> str:
    m = int(round(abs(minutes)))
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 and m % 60 else f"{m // 60}h" if m >= 60 else f"{m}m"


def _secs(text: str) -> int | None:
    m = re.fullmatch(r"\s*(\d+):(\d{2})\s*", text or "")
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _pace_range(text: Any) -> tuple[float, float] | None:
    """'3:59–4:09/km', '4:05 /km' or '10:30–11:15 /mi' as (fast, slow) seconds per km.

    A mile clock is turned back into seconds per km without rounding, so the app
    can multiply by the mile factor and land on the same second (10:30 stays 10:30).
    """
    raw = str(text or "")
    found = re.findall(r"(\d+:\d{2})", raw)
    per_mile = bool(re.search(r"/\s*mi\b|per mile\b", raw))
    per_km = bool(re.search(r"/\s*km\b|per km\b", raw))
    if not found or not (per_mile or per_km):
        return None
    values = [v for v in (_secs(f) for f in found[:2]) if v]
    if not values:
        return None
    if per_mile:
        values = [v / units.KM_PER_MI for v in values]
    return (min(values), max(values))


def _numbers(text: Any, unit: str) -> tuple[int, int] | None:
    if unit not in str(text or ""):
        return None
    found = [int(x) for x in re.findall(r"\d+", str(text))[:2]]
    return (min(found), max(found)) if found else None


def _km_of(amount: Any) -> float | None:
    m = re.match(r"\s*([\d.]+)\s*km", str(amount or ""))
    return float(m.group(1)) if m else None


def _clock(seconds: Any) -> str | None:
    try:
        return mmss(float(seconds)) if seconds else None
    except (TypeError, ValueError):
        return None


def _seconds_of(text: Any) -> float | None:
    """Garmin's '1h 25m 00s' or '38m 00s' as seconds."""
    m = re.fullmatch(r"\s*(?:(\d+)h\s*)?(?:(\d+)m\s*)?(?:(\d+)s)?\s*", str(text or ""))
    if not m or not any(m.groups()):
        return None
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


# -- reading Garmin ------------------------------------------------------------------------

async def _activities(start: date, end: date) -> list[dict[str, Any]]:
    """Every activity in the dates, remembered for five minutes (pull to refresh forgets)."""
    s, e = start.isoformat(), end.isoformat()
    key = ("native_activities", s, e)
    if server_mod._saves():
        # In pieces at once, not page after page (server._activities_from).
        held = server_mod.session
        found = held.peek(key) if held.knows(key, ACTIVITY_MEMORY) else None
        if found is None:
            found = await server_mod._activities_from(start, end)
            held.remember(key, found)
    else:
        found = await server_mod._read(key, ACTIVITY_MEMORY, lambda c: c.get_activities_by_date(s, e))
    return [a for a in found or [] if isinstance(a, Mapping)]


def _is_run(a: Mapping[str, Any]) -> bool:
    kind = str((a.get("activityType") or {}).get("typeKey") or "").lower()
    return any(r in kind for r in recovery.RUNS)


def _start_of(a: Mapping[str, Any]) -> datetime | None:
    text = str(a.get("startTimeLocal") or "")
    try:
        return datetime.fromisoformat(text.replace(" ", "T").split(".")[0]) if text else None
    except ValueError:
        return None


def _own_title(a: Mapping[str, Any]) -> str:
    """A finished run's name without what the watch put there: Garmin starts it with the place ("Leeds - Sub-T 3x3km",
    "Beverly Hills Running"), and a place isn't a kind of run. Empty when nobody named it."""
    name, place = str(a.get("activityName") or "").strip(), str(a.get("locationName") or "").strip()
    if place and name.lower().startswith(place.lower()):
        name = name[len(place):].lstrip(" -\u2013\u00b7")
    return "" if race_result.GENERIC_NAME.fullmatch(name) else name


def _run_type(a: Mapping[str, Any]) -> str:
    """What kind of run a finished one was, by its name. The words are the plan's own (training_plan.effort_from_name),
    so "Sub-T 3x3km" is a tempo before it is run and after. Until Dec 30 this knew only "tempo", "threshold" and
    "interval", and sub-threshold sessions, "HM pace 3x3km" and "5x1km" all came back as easy runs."""
    # One test for "was a race" on every screen: Garmin's event type or tag, or a name that says so (race_result.py).
    if race_result.looks_like_race(a):
        return "race"
    title = _own_title(a)
    name = title_words.in_english(title) or title
    if language.has_kind_word(name, "long"):
        return "long"
    said = training_plan.effort_from_name(name)
    if said:
        return {"threshold": "tempo", "gentle": "easy"}.get(said, "intervals")
    return next((kind for kind in ("tempo", "intervals") if language.has_kind_word(name, kind)), "easy")


async def _device() -> dict[str, Any]:
    """The watch and its last sync, remembered for five minutes so polling spends nothing."""
    person = _person()
    held = _SYNCED.get(person)
    if held and time.time() - held[0] < SYNC_TTL:
        return held[1]
    if server_mod._on_intervals():
        # Dec 19: Intervals.icu has no device or sync time to read; sessions sit on its calendar.
        return {}
    try:
        found = await server_mod._call(lambda c: c.get_device_last_used())
    except Exception as exc:  # noqa: BLE001 - no sync time is "next time it syncs"
        log.info("device read failed (%s)", type(exc).__name__)
        found = None
    found = found if isinstance(found, dict) else {}
    _SYNCED[person] = (time.time(), found)
    return found


def _synced_at(device: Mapping[str, Any]) -> datetime | None:
    ms = device.get("lastUsedDeviceUploadTime") or device.get("lastSyncTime")
    try:
        if not ms:
            return None
        # Use the user's own timezone (from their phone or Garmin profile), else UTC.
        # Before this fix, fromtimestamp() defaulted to the server's local timezone (Europe/London),
        # so a US runner saw UK time on the You summary/profile page.
        tz = clock.zone() or timezone.utc
        return datetime.fromtimestamp(float(ms) / 1000, tz=tz)
    except (TypeError, ValueError, OSError):
        return None


# -- the stored onboarding plan -------------------------------------------------------------

def _built(person: str, stored: Mapping[str, Any]) -> Any:
    """The stored plan's weeks, re-run from its answers on the day it was made: the same plan every time."""
    key = (person, int(stored.get("made_at") or 0))
    if key not in _BUILT:
        answers = dict(stored["answers"])
        # The stored start is the plan's own first Monday: a plan made when plans ran at most 20 weeks
        # and the race was 21 to 26 weeks out keeps its 20 weeks, not the longer one the cap now allows.
        starts = _stored_day(stored.get("starts"))
        _BUILT[key] = onboarding.build(answers, stored["basis"], date.fromisoformat(stored["made_on"]), stored.get("goal"),
                                       level=answers.get("level", stored.get("level", "regular")), starts=starts)
    return _BUILT[key]


def _still_running(stored: Mapping[str, Any] | None, today: date) -> Mapping[str, Any] | None:
    """The stored plan, or None from the day a plan made in the full builder took over from it."""
    until = (stored or {}).get("until")
    return None if until and today.isoformat() >= until else stored


async def new_plan_from(starts: str) -> None:
    """The full builder put a plan on the calendar starting on `starts` (app._send). The plan the app keeps
    holds weeks that were never sent, so it ends there: without this it would go on leading, its weeks drawn
    beside the new plan's."""
    person = _person()
    stored = await store.store_async(store.native_plan, person)
    if not stored:
        return
    until = min(starts, str(stored.get("until") or starts))
    await store.store_async(store.save_native_plan, person, {**stored, "until": until})
    # A new plan of record: no week of it has been changed yet.
    prefs = await store.store_async(store.native_prefs, person)
    if prefs.get("edited"):
        await store.store_async(store.save_native_prefs, person, {k: v for k, v in prefs.items() if k != "edited"})


def _stored_sessions(person: str, stored: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The stored plan's sessions, each with the id the app uses for it."""
    if not stored:
        return []
    until = stored.get("until")
    built = _built(person, stored)
    easy = onboarding.easy_range(stored["basis"])
    removed = set(stored.get("removed") or [])
    out = []
    for i, week in enumerate(built.weeks):
        for r in week["rows"]:
            d = r["date"]
            sid = f"ob-{d.isoformat()}" if i == 0 else f"p{stored['label']}-{d.isoformat()}"
            if sid in removed or (until and d.isoformat() >= until):
                continue
            v = onboarding.row_view(r, easy)
            # Its minutes come from its own steps and paces, so planned and recorded load sit on one scale.
            out.append({"id": sid, "date": d, "type": v["type"], "title": v["title"], "km": v["km"], "minutes": v["minutes"],
                        "pace": v["pace"], "workout": v["workout"], "done": False, "source": "stored",
                        "label": stored["label"], "week": i + 1, "phase": week.get("phase"), "status": "ahead"})
    return out


# -- one picture of the plan ----------------------------------------------------------------

class Plan:
    """Garmin's calendar and the stored onboarding plan, as one list of sessions with the app's ids."""

    def __init__(self, garmin: Mapping[str, Any], stored: Mapping[str, Any] | None, person: str, today: date) -> None:
        self.garmin = garmin or {}
        stored = _still_running(stored, today)
        self.stored = stored
        self.today = today
        self.person = person
        self.sessions: list[dict[str, Any]] = []
        # A stored session already sent shows once, from Garmin: known by its day and its title
        # (the plan's tag is off the names get_plan gives).
        on_garmin: set[tuple[str, str]] = set()
        for s in app_mod._sessions(self.garmin):
            d = app_mod._day_of(s.get("date"))
            if not d or not s.get("schedule_id"):
                continue
            label = training_plan.label_of(s.get("name"))
            on_garmin.add((d.isoformat(), app_mod._display(s.get("name"))))
            km = s.get("planned_km") if not str(s.get("status") or "").startswith("done") else (s.get("actual_km") or s.get("planned_km"))
            self.sessions.append({
                "id": f"g{s['schedule_id']}", "date": d, "type": _dtype(s.get("type")),
                "title": app_mod._display(s.get("name")), "km": float(km) if km else None,
                "minutes": s.get("planned_min"), "done": str(s.get("status") or "").startswith("done"),
                "status": s.get("status"), "activity_id": s.get("activity_id"), "workout_id": s.get("workout_id"),
                "schedule_id": s.get("schedule_id"), "label": label, "source": "garmin", "phase": s.get("phase"),
                "target": s.get("target"), "garmin": s,
            })
        for s in _stored_sessions(person, stored):
            # This week's earlier days stay, so the week's total is the whole week's on every
            # screen; weeks gone by show from Garmin only.
            if s["date"] < _monday(today) or (s["date"].isoformat(), app_mod._display(s["title"])) in on_garmin:
                continue
            self.sessions.append(s)
        self.sessions.sort(key=lambda s: (s["date"], s["id"]))
        self.season = app_mod._season(self.garmin) if self.garmin.get("current_plan") or self.garmin.get("upcoming_plan") else None
        # The plan made in the app, once its first weeks are on Garmin: the calendar holds only
        # the weeks sent so far, so Garmin's season would read as a block ending with them. The
        # stored plan stays the source of truth for its weeks, phases, race day and headline;
        # Garmin's calendar gives only the sessions.
        # A plan made in the full builder since then is the one the runner means, from the day it's sent.
        followed = bool(stored and stored.get("until") and self.season)
        self.stored_leads = bool(stored and self.season and not followed and any(
            (b or {}).get("label") == stored.get("label") for b in self.season["blocks"]))
        # One plan leads, decided here and nowhere else: its weeks, phases, race day, peak and
        # predicted time are what Today, Block, Trends and the reveal all show. The plan made
        # in the app leads unless a plan was started on Garmin after it (in a chat, say): the
        # newer plan is the one the runner means.
        if stored and not followed and (self.stored_leads or not self.season or self.season["first"] <= date.fromisoformat(stored["made_on"])):
            self.leading = "stored"
            self.season = None
        else:
            self.leading = "garmin" if self.season else None
        self.lead = stored if self.leading == "stored" else None
        # The one frame of the leading plan: every week number, phase, the peak, the race week and
        # day any screen or the Coach states is read from it (domain/plan_frame.py), nowhere else.
        self.frame: plan_frame.PlanFrame | None = None
        if self.leading == "stored":
            self.frame = plan_frame.from_built(_built(person, self.lead), self.lead.get("goal"))
        elif self.leading == "garmin":
            self.frame = plan_frame.from_garmin(self.garmin, self.season)

    def by_id(self, sid: str) -> dict[str, Any] | None:
        return next((s for s in self.sessions if s["id"] == sid), None)

    def on(self, d: date) -> list[dict[str, Any]]:
        return [s for s in self.sessions if s["date"] == d]

    def domain(self) -> list[Session]:
        return [Session(date=s["date"], type=s["type"], title=s["title"], distance_km=s["km"],
                        minutes=s.get("minutes"), id=s["id"]) for s in self.sessions if s["type"] != "rest"]

    def week_number(self, monday: date) -> int | None:
        """A week's number in its own block: the one running now, or the one that follows it."""
        block = self.frame.holding(monday) if self.frame else None
        return block.number(monday) if block else None

    def total_weeks(self) -> int | None:
        return self.frame.total if self.frame else None

    def phase_of(self, monday: date) -> str | None:
        block = self.frame.holding(monday) if self.frame else None
        return block.phase_of(monday) if block else None

    def numbers(self) -> dict[date, int]:
        """Every Monday of the plan with its number, not only those holding a session."""
        following = self.frame.following if self.frame else None
        return {**(following.numbers() if following else {}), **self.frame.numbers()} if self.frame else {}


def _without_calendar(garmin: Any) -> Any:
    """Nothing scheduled and nothing recently run (a new runner, a runner back from a break) is an
    answer, not Garmin failing: the stored plan is all there is to draw."""
    if isinstance(garmin, dict) and garmin.get("source") in ("log", "none", "waiting"):
        garmin = {k: v for k, v in garmin.items() if k != "error"}
        garmin["weeks"] = []
        return garmin
    return _checked(garmin)


# A swipe through the weeks asks for several in a row: the Garmin answer they read is kept this long, in
# the person's own session memory, so a burst costs one get_plan. Anything that writes to Garmin, and a
# pull to refresh, drops it (session.forget, session.pulled).
WEEK_PLAN_MEMORY = 60


async def _garmin_plan_answer(today: date, remember: bool) -> Any:
    if not remember:
        return await server_mod.get_plan()
    key = ("native-plan-answer", today.isoformat())
    if server_mod.session.knows(key, WEEK_PLAN_MEMORY):
        return copy.deepcopy(server_mod.session.peek(key))
    answer = await server_mod.get_plan()
    if isinstance(answer, dict) and not answer.get("error"):
        server_mod.session.remember(key, copy.deepcopy(answer))
    return answer


async def _plan(today: date, remember: bool = False) -> Plan:
    person = _person()
    garmin = _without_calendar(await _garmin_plan_answer(today, remember))
    return Plan(garmin, (await store.store_async(store.native_plan, person)), person, today)


def leading_frame(garmin: Any, person: str, today: date) -> plan_frame.PlanFrame | None:
    """The frame the Plan, Block and Today read, for a caller that already holds get_plan's answer
    (the Coach's context): the same Plan, so the same week, total and phases. No Garmin read; None
    when the answer is an error or no plan leads."""
    try:
        return Plan(_without_calendar(garmin), store.native_plan(person), person, today).frame
    except Exception as exc:  # noqa: BLE001 - the Coach reads its own frame when this one can't be had
        log.info("plan frame for the coach not read: %s", type(exc).__name__)
        return None


# -- workouts: steps, structure, words -------------------------------------------------------

async def _workout_parts(plan: Plan, s: Mapping[str, Any]) -> dict[str, Any] | None:
    """A session's steps, structure and totals, from its Garmin workout or the stored plan's."""
    if s["source"] == "stored":
        return _stored_parts(s)
    if not s.get("workout_id") or s["done"]:
        return None
    try:
        workout = await app_mod._workout(s["workout_id"])
    except Exception as exc:  # noqa: BLE001 - the session shows without its steps
        log.info("workout read failed (%s)", type(exc).__name__)
        return None
    if not workout:
        return None
    easy = training_plan.easy_speed(plan.garmin)
    efforts: list[str] = []
    shape = training_plan.workout_shape(workout, easy_mps=easy, timed=True, efforts=efforts) or []
    steps = training_plan._with_efforts(training_plan.workout_steps(workout), efforts) or []
    totals = training_plan.session_totals(workout, easy) or {}
    # The workout itself rides along for Easier/Harder, which makes a stepped copy of it;
    # "adjusted": already such a copy, its paces stepped once (ADJUST_MARK).
    return {"steps": steps, "shape": shape, "totals": totals, "format": "card", "workout": workout,
            "adjusted": ADJUST_MARK in str(workout.get("description") or "")}


def _stored_parts(s: Mapping[str, Any]) -> dict[str, Any]:
    return onboarding.parts(dict(s))


def _step_pace(st: Mapping[str, Any]) -> tuple[int, int] | None:
    """A step's pace as the plan wrote it: (fast, slow) seconds per km. What the watch gets is workout.pace_bounds."""
    return onboarding.step_pace(dict(st))


def _structure(parts: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    if not parts or parts.get("format") != "card":
        return onboarding.structure(dict(parts) if parts else None)
    out = []
    for seg in parts.get("shape") or []:
        part = seg.get("part") if seg.get("part") in ("wu", "cd") else {"work": "work", "rec": "rec"}.get(seg.get("k"), "easy")
        secs = seg.get("secs") or (seg.get("km") or 0) * 330
        if secs:
            out.append({"part": part, "weight": max(1, round(secs / 60))})
    return out


def _amount(st: Mapping[str, Any]) -> str:
    return onboarding.amount(dict(st))


def _legend(parts: Mapping[str, Any] | None) -> list[str]:
    if not parts:
        return []
    if parts.get("format") != "card":
        return onboarding.legend(dict(parts))
    out = []
    for st in parts.get("steps") or []:
        card = parts.get("format") == "card"
        kind = st.get("kind") if card else st.get("type")
        if kind == "repeat":
            inner = st.get("steps") or []
            work = next((x for x in inner if (x.get("kind") if card else x.get("type")) not in ("recovery", "rest")), None)
            rec = next((x for x in inner if (x.get("kind") if card else x.get("type")) in ("recovery", "rest")), None)
            words = f"{st.get('times')} × " + ((work.get("amount") if card else _amount(work)) if work else "")
            if rec:
                words += f" · {(rec.get('amount') if card else _amount(rec))} recover"
            out.append(words.strip())
            continue
        amount = st.get("amount") if card else _amount(st)
        name = {"warmup": "Warm-up", "cooldown": "Cool-down", "recovery": "Recover", "rest": "Rest"}.get(kind, "Run")
        out.append(f"{name} {amount}".strip())
    return out[:6]


def _zone_of(rng: tuple[int, int], zones: Mapping[str, tuple[int, int]] | None) -> str | None:
    return pace_engine.zone_of(rng, dict(zones) if zones else None)


def _target(text: Any, effort: Any, zones: Mapping[str, tuple[int, int]] | None) -> dict[str, Any]:
    pace = _pace_range(text)
    if pace:
        return {"kind": "pace", "zone": _zone_of(pace, zones), "range": list(pace)}
    hr = _numbers(text, "bpm")
    if hr:
        return {"kind": "hr", "range": list(hr)}
    power = _numbers(text, "W")
    if power:
        return {"kind": "power", "range": list(power)}
    return {"kind": "easy"} if effort in ("easy", "rec", None) else {"kind": "none"}


STEP_KINDS = {"warmup": "warmup", "cooldown": "cooldown", "recovery": "recovery", "rest": "rest"}
STEP_NAMES = {"warmup": "Warm-up", "cooldown": "Cool-down", "recovery": "Recover", "rest": "Rest"}


def _step_rows(parts: Mapping[str, Any] | None, zones: Mapping[str, tuple[int, int]] | None) -> list[dict[str, Any]]:
    if not parts:
        return []
    card = parts.get("format") == "card"

    def row(st: Mapping[str, Any]) -> dict[str, Any]:
        kind = st.get("kind") if card else st.get("type")
        amount = st.get("amount") if card else _amount(st)
        if card:
            target = _target(st.get("target"), st.get("effort"), zones)
            detail = " · ".join(x for x in (st.get("label"), st.get("note")) if x) or STEP_NAMES.get(kind, "Run")
        else:
            rng = _step_pace(st)
            target = ({"kind": "pace", "zone": _zone_of(rng, zones), "range": list(rng)} if rng
                      else {"kind": "easy"} if kind in ("warmup", "cooldown", "recovery", "rest", "interval") else {"kind": "none"})
            detail = STEP_NAMES.get(kind, "Run")
        return {"kind": STEP_KINDS.get(kind, "work"), "name": amount or STEP_NAMES.get(kind, "Run"), "detail": detail,
                "target": target}

    out: list[dict[str, Any]] = []
    for st in parts.get("steps") or []:
        kind = st.get("kind") if card else st.get("type")
        if kind == "repeat":
            out.append({"kind": "repeat", "times": int(st.get("times") or 1), "steps": [row(x) for x in st.get("steps") or []]})
        else:
            out.append(row(st))
    return out


def _shown_pace(rng: tuple[float, float]) -> str:
    """A pace range in the person's unit, rounded once there."""
    if units.miles():
        from .formatting import pace_window
        return pace_window(rng[0], rng[1])
    return pace_engine.pace_range_words((round(rng[0]), round(rng[1])))


def _pace_words(s: Mapping[str, Any], parts: Mapping[str, Any] | None) -> str | None:
    rep = ((parts or {}).get("totals") or {}).get("rep")
    steady = s.get("type") in ("easy", "long", "recovery")
    found = _pace_range(s.get("target"))
    if steady and found:
        # A long run's pace is its running pace, not the range across its faster finish too.
        return _shown_pace(found)
    if rep and rep.get("value"):
        unit = "/mi" if "/mi" in str(rep.get("label") or "") else "/km"
        rng = _pace_range(f"{rep['value']} {unit}")
        if rng:
            return _shown_pace(rng)
    rng = _pace_range(s.get("target")) if s.get("target") else None
    if rng:
        return _shown_pace(rng)
    if s.get("pace"):
        return pace_engine.pace_range_words(tuple(s["pace"]))
    return None


def _km_words(km: Any) -> str | None:
    # TODO(miles): a miles setting is later; today every distance is km (see docs/native-app/OPEN_QUESTIONS.md).
    return f"{float(km):g} km" if km else None


def _meta(s: Mapping[str, Any], parts: Mapping[str, Any] | None, first: str) -> str:
    totals = (parts or {}).get("totals") or {}
    km = totals.get("km") or s.get("km")
    minutes = totals.get("minutes") or s.get("minutes")
    bits = [first, _km_words(km), f"about {minutes} min" if minutes else None, _pace_words(s, parts)]
    return " · ".join(b for b in bits if b)


def _when(d: date, today: date) -> str:
    if d == today:
        return "Today"
    if d == today + timedelta(days=1):
        return "Tomorrow"
    return _day(d)


def _watch(s: Mapping[str, Any], synced: datetime | None, today: date) -> dict[str, Any] | None:
    if s["done"] or s["type"] == "rest" or s["date"] < today:
        return None
    if s["source"] == "stored":
        return {"state": "not_sent", "at": None}
    return {"state": "on_watch", "at": synced.strftime("%H:%M") if synced else None}


# -- Easier / Harder on one session ------------------------------------------------------------
# The app steps a session's pace targets locally (paces.ts, the twin of domain/paces.py) and sends
# one confirmed replace, id adjust:<sid>:<step>, with no workout. The server makes the same
# numbers from the same engine: each pace target in a zone (read against the plan's basis at
# step 0) takes that zone's range n steps on; every other target stays as it is.

ADJUST_MARK = "Daash paces stepped."
ADJUST_ID = re.compile(r"^adjust:([A-Za-z0-9._\-]{1,80}):(-?[1-3])$")
NO_PACES = "This session has no pace targets to change."
NOT_SENDABLE = "That change isn't one Daash can send."
UNADJUSTABLE_TYPES = ("race", "strength", "rest")
# What Garmin keeps on a workout it made, left off a copy so it uploads as a new one (as app.easier does).
GARMIN_OWN_KEYS = ("workoutId", "ownerId", "estimatedDurationInSecs", "estimatedDistanceInMeters", "workoutProvider",
                   "createdDate", "updatedDate", "author", "consumer", "atpPlanId", "workoutSourceId")


def _leaf_rows(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [x for r in rows for x in ((r.get("steps") or []) if r.get("kind") == "repeat" else [r])]


@functools.lru_cache(maxsize=64)
def _stepped_zones(race_km: float, race_seconds: float, step: int) -> dict[str, tuple[int, int]]:
    return pace_engine.paces(race_km, race_seconds, step=step).zones


def _moves_right(rng: Sequence[int], zone: str, basis: Mapping[str, Any]) -> bool:
    """Whether every step of Harder makes this pace target faster and every step of Easier slower.

    A target sits in a zone anywhere within ZONE_REACH of its midpoint, but a step replaces it with
    the zone's range only 2% on, so a target near the edge of its zone could move the wrong way
    (Harder writing slower paces). Read by midpoints, as zone_of reads them.
    """
    mid = sum(rng) / 2
    for n in range(1, pace_engine.MAX_STEP + 1):
        harder = _stepped_zones(float(basis["raceKm"]), float(basis["raceSeconds"]), n)[zone]
        easier = _stepped_zones(float(basis["raceKm"]), float(basis["raceSeconds"]), -n)[zone]
        if not (sum(harder) / 2 < mid < sum(easier) / 2):
            return False
    return True


def _adjustable(s: Mapping[str, Any], parts: Mapping[str, Any] | None, rows: Sequence[Mapping[str, Any]],
                zones: Mapping[str, tuple[int, int]] | None, today: date, basis: Mapping[str, Any] | None = None) -> bool:
    """Whether Easier/Harder can be sent for this session: a plan basis, steps to read, not done or
    gone by, a session with paces (not a race, strength or rest), at least one pace target in a zone,
    each of those moving the way the button says at every step (_moves_right), and not already a
    stepped copy (stepping a copy could read a neighbouring zone; Edit instead)."""
    zoned = [r["target"] for r in _leaf_rows(rows)
             if (r.get("target") or {}).get("kind") == "pace" and (r.get("target") or {}).get("zone")]
    return bool(zones and basis and parts and not s.get("done") and s["date"] >= today
                and s.get("type") not in UNADJUSTABLE_TYPES and not parts.get("adjusted") and zoned
                and all(_moves_right(t["range"], t["zone"], basis) for t in zoned))


def _restep_plan_steps(steps: Sequence[Mapping[str, Any]], base: Mapping[str, tuple[int, int]],
                       stepped: Mapping[str, tuple[int, int]]) -> tuple[list[dict[str, Any]], int]:
    """A stored session's daash steps with each zoned pace stepped: (steps, how many changed)."""
    out = json.loads(json.dumps(list(steps)))
    changed = 0

    def walk(items: list[dict[str, Any]]) -> None:
        nonlocal changed
        for st in items:
            if st.get("type") == "repeat":
                walk(st.get("steps") or [])
                continue
            rng = _step_pace(st)
            new = pace_engine.restep(rng, dict(base), dict(stepped)) if rng else None
            if new:
                st["pace"] = [mmss(new[0]), mmss(new[1])]
                changed += 1

    walk(out)
    return out, changed


def _restep_garmin_workout(workout: Mapping[str, Any], base: Mapping[str, tuple[int, int]],
                           stepped: Mapping[str, tuple[int, int]]) -> tuple[dict[str, Any], int]:
    """A Garmin workout's copy with each zoned pace target stepped, ready to upload: (copy, how many changed).

    Steps are read in the order training_plan.workout_steps reads them (segments, then stepOrder,
    into repeats), each target as the Plan screen reads it, so a step changes exactly when the app
    re-steps its row. The new range goes on as workouts._pace_target writes a daash step's.
    """
    from . import workouts

    made = json.loads(json.dumps(dict(workout)))
    changed = 0

    def walk(items: list[dict[str, Any]]) -> None:
        nonlocal changed
        for step in sorted(items or [], key=lambda x: x.get("stepOrder") or 0):
            if step.get("type") == "RepeatGroupDTO" or step.get("numberOfIterations"):
                walk(step.get("workoutSteps") or [])
                continue
            t = _target(training_plan._target(step), None, base)
            if t["kind"] == "pace" and t.get("zone"):
                lo, hi = stepped[t["zone"]]
                _, (one, two), _ = workouts._pace_target([mmss(lo), mmss(hi)])
                step["targetValueOne"], step["targetValueTwo"] = one, two
                changed += 1

    for seg in made.get("workoutSegments") or []:
        walk(seg.get("workoutSteps") or [])
    for key in GARMIN_OWN_KEYS:
        made.pop(key, None)
    for seg in made.get("workoutSegments") or []:
        seg.pop("segmentId", None)
        app_mod._drop_ids(seg.get("workoutSteps") or [])
    return made, changed


def _adjusted_name(title: str, step: int, label: str | None) -> str:
    """The app's own after-title, '<title>, 4% easier', in the plan's tag, within Garmin's 80 characters."""
    name = f"{app_mod._display(title)}, {pace_engine.step_words(step)}"
    if not label:
        return name[:80]
    room = 80 - len(training_plan.TAG_SEP + label)
    return training_plan.tagged(name[:room].rstrip(), label)


def _adjusted_description(before: Any, step: int, basis: Mapping[str, Any]) -> str:
    when = None
    try:
        when = date.fromisoformat(str(basis["raceDate"])) if basis.get("raceDate") else None
    except ValueError:
        when = None
    words = pace_engine.paces(basis["raceKm"], basis["raceSeconds"], race_date=when).basis
    line = f"Paces {pace_engine.step_words(step)} than planned. {words}. {ADJUST_MARK}"
    # The plan's own lines (its name, phase and goal) stay, so the copy stays in its plan.
    return (str(before or "").rstrip() + "\n\n" + line).strip()


# -- the Coach's lines ------------------------------------------------------------------------
# One text field on a payload that is already built (coach_lines.py), from a small copy of what the
# screen shows. Off: the field is left out. On: always there, a string or null.

HARD_TYPES = ("tempo", "intervals", "long", "race")


def _coach_on(request: Request, body: Mapping[str, Any] | None = None) -> bool:
    """The app asked for Coach text (?coach=1, or "coach": true in the body), the person has the
    Coach (chat_pilot.enabled_for: everyone signed in, unless CHAT_PILOT_OPEN=0; /app/api/features
    answers coach_enabled for exactly them) and a provider key is set."""
    asked = request.query_params.get("coach") in ("1", "true") or (isinstance(body, Mapping) and body.get("coach") is True)
    if not asked:
        return False
    try:
        from . import chat_pilot, official

        return bool(chat_pilot.enabled_for(official.current()) and chat_pilot.env()["api_key"])
    except Exception:  # noqa: BLE001 - no Coach is the screen without its line
        return False


def _who() -> tuple[str, str | None]:
    from . import official

    return _person(), official.current()


async def _coach_line(surface: str, inputs: Any, scope: str = "") -> str | None:
    from . import coach_lines

    person, token = _who()
    return await coach_lines.line(surface, person, inputs, scope=scope, user_token=token)


def _target_words(t: Mapping[str, Any]) -> str | None:
    kind, rng = t.get("kind"), t.get("range")
    if kind == "pace" and rng:
        words = _shown_pace(tuple(rng))
        return f"{pace_engine.ZONE_WORDS.get(t.get('zone'), '')} {words}".strip()
    if kind == "hr" and rng:
        return f"{rng[0]}–{rng[1]} bpm"
    if kind == "power" and rng:
        return f"{rng[0]}–{rng[1]} W"
    return "easy" if kind == "easy" else None


def _step_words(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        if r.get("kind") == "repeat":
            out.append({"repeat": r.get("times"), "steps": _step_words(r.get("steps") or [])})
        else:
            out.append({"name": r.get("name"), "detail": r.get("detail"), "target": _target_words(r.get("target") or {})})
    return out


def _today_coach_inputs(payload: Mapping[str, Any], plan: Plan, today: date) -> dict[str, Any]:
    r = payload["readiness"]
    session = payload.get("session")
    sunday = _monday(today) + timedelta(days=6)
    hard = [{"day": "Today" if s["date"] == today else DAYS[s["date"].weekday()], "title": s["title"]}
            for s in plan.sessions if today <= s["date"] <= sunday and not s["done"] and s["type"] in HARD_TYPES]
    return {
        "readiness": {"decision": r["decision"], "word": r["word"], "summary": r["summary"], "garminScore": r["garminScore"],
                      "signals": [{**{k: sig.get(k) for k in ("key", "label", "value", "note", "status")},
                                   **{k: (sig.get("sheet") or {}).get(k) for k in ("badge", "rangeLabel", "lastLabel")}}
                                  for sig in r.get("signals") or []]},
        "today": {k: session.get(k) for k in ("type", "typeLabel", "title", "meta")} if session else None,
        "week": {"doneKm": payload["week"]["doneKm"], "plannedKm": payload["week"]["plannedKm"]},
        "hardLeftThisWeek": hard[:5],
    }


def _note_week_title(week: Mapping[str, Any], block: Mapping[str, Any] | None, today: date | None) -> str:
    """The week's title in the form a cached note was keyed on ("Week 7 · Build"), kept so a plan whose
    weeks have not changed keeps its notes; the title the screens show is the frame's."""
    n = week["number"]
    if n:
        phase = next((p["name"] for p in (block or {}).get("phases") or [] if p["from"] <= n <= p["to"]), None)
        return f"Week {n}" + (f" · {phase}" if phase else "")
    start = date.fromisoformat(week["start"])
    delta = (start - _monday(today)).days // 7 if today else None
    return "This week" if delta == 0 else "Last week" if delta == -1 else f"Week of {_range_words(start)}"


def _plan_note_inputs(view: Mapping[str, Any], week: Mapping[str, Any], block: Mapping[str, Any] | None,
                      goal: str | None, today: date | None = None) -> dict[str, Any]:
    d = view["detail"]
    return {
        "session": {"type": view["type"], "typeLabel": view["typeLabel"], "title": view["title"], "sub": view["sub"],
                    "meta": d["meta"], "legend": d["legend"], "steps": _step_words(d["steps"])},
        "week": {"title": _note_week_title(week, block, today), "number": week["number"]},
        "block": {"title": block.get("title"), "phases": [p.get("name") for p in block.get("phases") or []],
                  "position": f"Week {week['number']} of {block['totalWeeks']}" if week["number"] and block.get("totalWeeks") else None}
        if block else None,
        "goal": goal,
    }


def _proposal_coach_inputs(view: Mapping[str, Any]) -> dict[str, Any]:
    def side(x: Mapping[str, Any] | None) -> dict[str, Any] | None:
        return {"typeLabel": x.get("typeLabel"), "sub": x.get("sub")} if x else None

    return {
        **{k: view.get(k) for k in ("kicker", "title", "subtitle", "rule", "disclaimer")},
        "reason": adjust.REASON_WORDS.get(str(view.get("source") or "")),
        "load": [{k: row.get(k) for k in ("label", "before", "after", "low", "high")} for row in view.get("load") or []] or None,
        "ops": [{"kind": o.get("kind"), "dayLabel": o.get("dayLabel"), "what": o.get("what"), "withWhat": o.get("withWhat"),
                 "before": side(o.get("before")), "after": side(o.get("after"))} for o in view.get("ops") or []],
    }


def _reveal_coach_inputs(shown: Mapping[str, Any], answers: Mapping[str, Any]) -> dict[str, Any]:
    return {
        **{k: shown.get(k) for k in ("kicker", "title", "phases", "predicted", "target", "startKm", "peakKm", "starts", "because")},
        "week1": [{"title": w.get("title"), "type": w.get("type"), "km": w.get("km")} for w in shown.get("week1") or []],
        "answers": {k: answers.get(k) for k in ("avg_km", "longest_km", "days", "level")},
    }


def _run_coach_inputs(vm: Mapping[str, Any]) -> dict[str, Any]:
    return {
        **{k: vm.get(k) for k in ("title", "typeLabel", "type", "when", "totalKm", "duration", "planned", "zones")},
        "laps": [{k: lap.get(k) for k in ("kind", "label", "fromKm", "toKm")} for lap in (vm.get("laps") or [])[:30]],
        "charts": {name: {"summary": c.get("summary"), "takeaway": (c.get("takeaway") or {}).get("text")}
                   for name, c in (vm.get("charts") or {}).items()},
    }


# -- readiness ------------------------------------------------------------------------------

async def _readiness_inputs(today: date, fresh: bool) -> dict[str, Any]:
    """Sleep minutes and HRV by night, and training load by day: read once a day per person."""
    key = (_person(), today.isoformat())
    held = _READINESS.get(key)
    if not fresh and held and time.time() - held["at"] < READINESS_TTL:
        return held
    sleep_from, hrv_from, load_from = today - timedelta(days=29), today - timedelta(days=61), today - timedelta(days=29)
    if (suunto_user := server_mod._on_suunto()):
        # A Suunto-only account (phase 2): every input is Suunto's, and Garmin isn't asked.
        sleep, hrv, daily = await suunto_readiness_inputs(suunto_user, today)
        found = {"sleep": sleep, "hrv": hrv, "load": daily, "at": time.time()}
        _READINESS[key] = found
        return found
    if (intervals_user := server_mod._on_intervals()):
        # An Intervals.icu-only account: every input is Intervals.icu's, and Garmin isn't asked.
        try:
            sleep, hrv, daily, _ = await intervals_readiness_inputs(intervals_user, today)
        except Exception:  # noqa: BLE001 - Intervals.icu busy or gone: readiness says it lacks data
            log.warning("intervals readiness inputs unavailable", exc_info=True)
            return {"sleep": {}, "hrv": {}, "load": {}, "at": time.time()}
        found = {"sleep": sleep, "hrv": hrv, "load": daily, "at": time.time()}
        _READINESS[key] = found
        return found
    if (polar_user := server_mod._on_polar()):
        # A Polar-only account: every input is Polar's, and Garmin isn't asked.
        try:
            sleep, hrv, daily, _ = await polar_readiness_inputs(polar_user, today)
        except Exception:  # noqa: BLE001 - Polar busy or gone: readiness says it lacks data
            log.warning("polar readiness inputs unavailable", exc_info=True)
            return {"sleep": {}, "hrv": {}, "load": {}, "at": time.time()}
        found = {"sleep": sleep, "hrv": hrv, "load": daily, "at": time.time()}
        _READINESS[key] = found
        return found
    (sleep_raw, hrv_raw, acts), _ = await server_mod._gather([
        ("sleep", lambda c: c.get_sleep_daily(sleep_from.isoformat(), today.isoformat())),
        ("hrv", server_mod._chunked(lambda c, a, b: c.get_hrv_data_range(a, b), hrv_from, today)),
        ("activities", lambda c: c.get_activities_by_date(load_from.isoformat(), today.isoformat())),
    ])
    sleep = {date.fromisoformat(d): v["hours"] * 60 for d, v in recovery.sleep_by_day(sleep_raw).items() if v.get("hours")}
    hrv = {date.fromisoformat(d): float(v["ms"]) for d, v in recovery.hrv_by_day(hrv_raw).items()
           if isinstance(v.get("ms"), (int, float))}
    daily: dict[date, float] = {}
    if acts is not None:
        daily = {load_from + timedelta(days=i): 0.0 for i in range((today - load_from).days + 1)}
        for a in acts or []:
            start = _start_of(a) if isinstance(a, Mapping) else None
            if not start:
                continue
            value = a.get("activityTrainingLoad")
            if not isinstance(value, (int, float)):
                value = load_engine.session_load(Session(date=start.date(), type=_run_type(a) if _is_run(a) else "other",
                                                         minutes=float(a.get("duration") or 0) / 60))
            daily[start.date()] = daily.get(start.date(), 0.0) + float(value)
    await _with_suunto(sleep, hrv, daily, acts, today, hrv_from, load_from)
    found = {"sleep": sleep, "hrv": hrv, "load": daily, "at": time.time()}
    _READINESS[key] = found
    return found


async def suunto_readiness_inputs(user_token: str, today: date) -> tuple[dict[date, float], dict[date, float], dict[date, float]]:
    """Sleep minutes and HRV by night, and load by day, from Suunto alone (a Suunto-only account).

    _with_suunto with nothing from Garmin: every night and every workout is Suunto's,
    and each day of the load window counts, as 0 when nothing was recorded."""
    hrv_from, load_from = today - timedelta(days=61), today - timedelta(days=29)
    sleep: dict[date, float] = {}
    hrv: dict[date, float] = {}
    daily = {load_from + timedelta(days=i): 0.0 for i in range((today - load_from).days + 1)}
    await _with_suunto(sleep, hrv, daily, [], today, hrv_from, load_from, user_token=user_token)
    return sleep, hrv, daily


async def intervals_readiness_inputs(user_token: str, today: date) -> tuple[
        dict[date, float], dict[date, float], dict[date, float], dict[str, dict[str, Any]]]:
    """Sleep minutes and HRV by night, load by day, and the wellness records, from Intervals.icu alone
    (an Intervals.icu-only account). Two calls at most, both remembered: wellness for the HRV window,
    activities for the load window. Each day of the load window counts, as 0 when nothing was recorded.
    Raises providers.intervals.IntervalsError when Intervals.icu can't be read."""
    from .providers import intervals as intervals_mod

    hrv_from, load_from = today - timedelta(days=61), today - timedelta(days=29)
    nights = await server_mod._intervals_wellness(user_token, hrv_from, today)
    sleep: dict[date, float] = {}
    hrv: dict[date, float] = {}
    for d, w in nights.items():
        day = date.fromisoformat(d)
        if isinstance(w.get("sleepSecs"), (int, float)) and w["sleepSecs"] > 0 and day >= load_from:
            sleep[day] = w["sleepSecs"] / 60
        if isinstance(w.get("hrv"), (int, float)) and w["hrv"] > 0:
            hrv[day] = float(w["hrv"])
    daily = {load_from + timedelta(days=i): 0.0 for i in range((today - load_from).days + 1)}
    conn = server_mod.INTERVALS.connected(user_token)
    if conn is not None and intervals_mod.granted(conn.credentials, "ACTIVITY"):
        rows = await asyncio.to_thread(lambda: server_mod.INTERVALS.remembered(
            ("activities", load_from.isoformat(), today.isoformat()), intervals_mod.ACTIVITIES_MEMORY,
            lambda c: c.activities(load_from, today)))
        for a in rows:
            start = intervals_mod._local(a.get("start_date_local"))
            if intervals_mod.is_stub(a) or start is None or not (load_from <= start.date() <= today):
                continue
            kind = _run_type({"activityName": a.get("name") or ""}) if intervals_mod.is_run(a) else "other"
            minutes = float(a.get("moving_time") or a.get("elapsed_time") or 0) / 60
            daily[start.date()] += float(load_engine.session_load(Session(date=start.date(), type=kind, minutes=minutes)))
    return sleep, hrv, daily, nights


async def polar_readiness_inputs(user_token: str, today: date) -> tuple[
        dict[date, float], dict[date, float], dict[date, float], dict[str, dict[str, Any]]]:
    """Sleep minutes and HRV by night, load by day, and the nights, from Polar alone (a Polar-only
    account). Two remembered reads: nights (sleep with Nightly Recharge, 28 nights) and exercises
    (30 days). Each day of the load window counts, as 0 when nothing was recorded.
    Raises providers.polar.PolarError when Polar can't be read."""
    from .providers import polar as polar_mod

    load_from = today - timedelta(days=29)
    nights = await server_mod._polar_nights(user_token)
    sleep: dict[date, float] = {}
    hrv: dict[date, float] = {}
    for d, n in nights.items():
        day = date.fromisoformat(d)
        if day > today:
            continue
        if isinstance(n.get("total_sleep_hours"), (int, float)) and n["total_sleep_hours"] > 0 and day >= load_from:
            sleep[day] = n["total_sleep_hours"] * 60
        if isinstance(n.get("average_hrv_ms"), (int, float)) and n["average_hrv_ms"] > 0:
            hrv[day] = float(n["average_hrv_ms"])
    daily = {load_from + timedelta(days=i): 0.0 for i in range((today - load_from).days + 1)}
    for e in await server_mod._polar_exercises(user_token):
        start = polar_mod.local_start(e)
        if start is None or not (load_from <= start.date() <= today):
            continue
        kind = _run_type({"activityName": ""}) if polar_mod.is_run(e) else "other"
        minutes = float(polar_mod.seconds(e.get("duration")) or 0) / 60
        daily[start.date()] += float(load_engine.session_load(Session(date=start.date(), type=kind, minutes=minutes)))
    return sleep, hrv, daily, nights


async def _with_suunto(sleep: dict[date, float], hrv: dict[date, float], daily: dict[date, float],
                       garmin_acts: Any, today: date, hrv_from: date, load_from: date,
                       user_token: str | None = None) -> None:
    """Fill readiness from a connected Suunto account (providers/suunto.py), in place.

    A night Garmin has stays Garmin's; Suunto fills only the nights Garmin
    lacks (the Suunto watch was worn to bed). Suunto's HRV is its overnight
    average: readiness compares each night with the person's own range, so it
    only needs to be the same kind of number night to night. A Suunto workout
    adds to load unless it's a run Garmin also has (the same rule as the run list).
    """
    from . import official

    user_token = user_token or official.current()
    if not user_token or server_mod.SUUNTO.connected(user_token) is None:
        return
    nights = await asyncio.to_thread(server_mod.SUUNTO.nights, user_token, hrv_from, today)
    for d, n in nights.items():
        if d not in sleep and n.get("asleep_seconds") and d >= today - timedelta(days=29):
            sleep[d] = n["asleep_seconds"] / 60
        if d not in hrv and isinstance(n.get("hrv_ms"), (int, float)):
            hrv[d] = float(n["hrv_ms"])
    if garmin_acts is None:
        return  # Garmin's activities couldn't be read: no load at all, as before
    workouts = await asyncio.to_thread(server_mod.SUUNTO.workouts, user_token, load_from, today)
    keys = [server_mod._garmin_merge_key(a) for a in garmin_acts or [] if isinstance(a, Mapping)]
    theirs = [suunto_mod.merge_key(w) for w in workouts]
    kept, _ = provider_merge.merge(keys + theirs)
    keep = {id(k) for k in kept}
    for w, k in zip(workouts, theirs):
        start = suunto_mod.local_start(w)
        if id(k) not in keep or start is None or not (load_from <= start.date() <= today):
            continue
        kind = _run_type({"activityName": w.get("workoutName") or ""}) if suunto_mod.is_run(w) else "other"
        value = load_engine.session_load(Session(date=start.date(), type=kind, minutes=float(w.get("totalTime") or 0) / 60))
        daily[start.date()] = daily.get(start.date(), 0.0) + float(value)


def _ratio_series(daily: Mapping[date, float], today: date) -> list[float | None]:
    out: list[float | None] = []
    for back in range(14, 0, -1):
        end = today - timedelta(days=back - 1)
        days28 = [daily.get(end - timedelta(days=i)) for i in range(1, 29)]
        known = [v for v in days28 if v is not None]
        chronic = sum(known) / 28 if known else 0
        out.append(round(sum(v or 0 for v in days28[:7]) / 7 / chronic, 2) if chronic > 0 and len(known) >= 14 else None)
    return out


def _signal_view(sig: Any, daily: Mapping[date, float], today: date) -> dict[str, Any]:
    series = [v for _, v in sig.series]
    if sig.key == "sleep":
        label = "Sleep"
        if sig.status == "missing":
            return _missing(sig, label, [round(v / 60, 2) if v is not None else None for v in series])
        usual = sig.baseline[0]
        short = usual - sig.value
        value = _hm(sig.value)
        low = sig.status == "low"
        note = f"{_gap(short)} under" if low else "around usual"
        badge = f"{_gap(short)} under your usual" if low else "Around your usual"
        return {"key": "sleep", "label": label, "value": value, "note": note, "status": sig.status,
                "sheet": {"headline": f"Sleep · {value}", "badge": badge,
                          "series": [round(v / 60, 2) if v is not None else None for v in series], "band": None,
                          "line": round(usual / 60, 2), "rangeLabel": f"Your usual {_hm(usual)}",
                          "lastLabel": f"Last night {value} · {note}", "explanation": SLEEP_EXPLAINED}}
    if sig.key == "hrv":
        label = "HRV"
        if sig.status == "missing":
            return _missing(sig, label, series)
        lo, hi = round(sig.baseline[0]), round(sig.baseline[1])
        where = "below" if sig.status == "low" else "above" if sig.value > sig.baseline[1] else "in"
        value = f"{sig.value:g} ms"
        return {"key": "hrv", "label": label, "value": value, "note": f"{where} range", "status": sig.status,
                "sheet": {"headline": f"HRV · {value}", "badge": f"{where.capitalize()} your range" if where != "in" else "In your range",
                          "series": series, "band": [lo, hi], "line": None, "rangeLabel": f"Your range {lo}–{hi} ms",
                          "lastLabel": f"Last night {sig.value:g} · {where if where != 'in' else 'in range'}",
                          "explanation": HRV_EXPLAINED}}
    label = "Load"
    ratios = _ratio_series(daily, today)
    if sig.status == "missing":
        return _missing(sig, label, ratios)
    lo, hi = sig.baseline
    where = "above" if sig.status == "low" else "below" if sig.value < lo else "in"
    value = f"{sig.value:.2f}"
    return {"key": "load", "label": label, "value": value, "note": f"{where} range", "status": sig.status,
            "sheet": {"headline": f"Load ratio · {value}", "badge": f"{where.capitalize()} range",
                      "series": ratios, "band": [lo, hi], "line": None, "rangeLabel": f"In range {lo:g}–{hi:g}",
                      "lastLabel": f"Now {value} · {where} range", "explanation": LOAD_EXPLAINED}}


def _missing(sig: Any, label: str, series: list) -> dict[str, Any]:
    explained = {"sleep": SLEEP_EXPLAINED, "hrv": HRV_EXPLAINED, "load": LOAD_EXPLAINED}[sig.key]
    return {"key": sig.key, "label": label, "value": None, "note": "no data", "status": "missing",
            "sheet": {"headline": label, "badge": "Not enough data yet", "series": (series + [None] * 14)[:14],
                      "band": None, "line": None, "rangeLabel": sig.words, "lastLabel": sig.words, "explanation": explained}}


async def _readiness_view(today: date, fresh: bool) -> dict[str, Any]:
    inputs, garmin = await asyncio.gather(_readiness_inputs(today, fresh), app_mod._readiness_read(),
                                          return_exceptions=True)
    if isinstance(inputs, BaseException):
        _raise_for(inputs)
    score = None
    if isinstance(garmin, dict) and not garmin.get("error"):
        score = (garmin.get("readiness") or {}).get("score")
    r = readiness.decide(today=today, sleep=inputs["sleep"], hrv=inputs["hrv"], load=inputs["load"],
                         garmin_score=score)
    back_off = r.decision == "back_off"
    return {"decision": r.decision, "word": r.word, "garminScore": round(score) if isinstance(score, (int, float)) else None,
            "summary": r.summary, "signals": [_signal_view(s, inputs["load"], today) for s in r.signals],
            "recommended": {"kind": "easier", "label": "Make it easier"} if back_off
            else {"kind": "as_planned", "label": "Go as planned"}}


# -- Today ----------------------------------------------------------------------------------

def _kicker_title(plan: Plan, today: date, summary: Mapping[str, Any] | None) -> tuple[list[str], str]:
    kicker = [_day(today)]
    if summary and summary["currentWeek"]:
        kicker.append(f"Week {summary['currentWeek']} of {summary['weeks']}")
    if plan.leading != "stored":
        if plan.garmin.get("weeks") and not app_mod.no_active_plan(plan.garmin, today):
            return kicker, app_mod._headline(plan.garmin, today)[1]
        return kicker, "No plan on the calendar"
    starts = date.fromisoformat(summary["start"])
    if starts > today:
        return kicker, f"Week 1 starts {summary['startLabel']}"
    if summary["raceDate"] and summary["raceDate"] >= today.isoformat():
        # Counted from the race's own date, never from a week number.
        days = (date.fromisoformat(summary["raceDate"]) - today).days
        name = summary["name"]
        return kicker, f"{name} in {days} days" if days > 1 else f"{name} tomorrow" if days == 1 else f"{name} today"
    return kicker, f"Week {summary['currentWeek']} of {summary['weeks']}" if summary["currentWeek"] else "This week"


def _week_km(plan: Plan, monday: date, today: date) -> float:
    """A week's planned distance, the one number Today, the Week tab and Block all show for it:
    every session the week holds as it stands, the days already gone included."""
    sunday = monday + timedelta(days=6)
    km = sum(s["km"] or 0 for s in plan.sessions if monday <= s["date"] <= sunday and s["type"] != "rest"
             and (s["source"] == "stored" or s.get("garmin", {}).get("planned_km")))
    if monday == _monday(today) and plan.garmin.get("this_week", {}).get("planned"):
        km = max(km, float(plan.garmin["this_week"]["planned"]))
    return km


def _plan_start(plan: Plan, today: date, summary: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """A plan whose week 1 is after this week: when it starts, and what this week could hold till then.

    The sessions are an offer (onboarding.lead_in): the app shows them on the confirm sheet and
    sends each as an add. A day that already has a session isn't offered one.
    """
    if not summary or date.fromisoformat(summary["start"]) <= _monday(today):
        return None
    fill = []
    if plan.lead:
        offered = onboarding.lead_in(_built(plan.person, plan.lead), today, onboarding.easy_range(plan.lead["basis"]))
        fill = [x for x in offered if not [s for s in plan.on(date.fromisoformat(x["date"])) if s["type"] != "rest"]]
    return {"date": summary["start"], "label": summary["startLabel"], "fill": fill}


async def _runs_since(start: date, today: date) -> list[dict[str, Any]]:
    return [a for a in await _activities(start, today) if _is_run(a)]


def _active_weeks(runs: Sequence[Mapping[str, Any]], today: date) -> int:
    weeks = {_monday(s.date()) for s in (_start_of(a) for a in runs) if s}
    week = _monday(today)
    if week not in weeks:
        week -= timedelta(weeks=1)
    n = 0
    while week in weeks:
        n += 1
        week -= timedelta(weeks=1)
    return n


def _ask_plan(summary: Any) -> dict[str, str] | None:
    """With no plan: the chat assistant this person last used Daash from (Claude or ChatGPT, Claude if
    neither), and a link that opens a new chat there asking it to build one. The web app's same ask."""
    if summary is not None:
        return None
    try:
        name = app_mod.assistant()
        links = app_mod._ask_links(app_mod.BUILD_ASK)
    except Exception:  # noqa: BLE001 - an offer, never a reason to fail the screen
        log.exception("ask-plan link failed")
        return None
    return {"assistant": name, "url": links["chatgpt" if name == "ChatGPT" else "claude"]}


def _waiting(plan: Plan, today: date, this_week: bool = False) -> list[dict[str, Any]]:
    """The sessions still to run, today's first: Today's `session` is the first. Past this week too (Dec 20): it
    stopped at Sunday, so once a week's last session was run (a Sunday long run) Today had nothing next and the
    app drew a rest day under the run. The web app's Today (app._next) goes on to the next session. this_week
    keeps to this week, for a plan whose week 1 is still to come (Today shows when it starts instead)."""
    last = _monday(today) + timedelta(days=6) if this_week else date.max
    return [s for s in plan.sessions if today <= s["date"] <= last and not s["done"] and s["type"] != "rest"
            and str(s.get("status") or "") not in ("missed", "skipped")]


async def _done_today_other(plan: Plan, today: date, ran: bool) -> dict[str, Any] | None:
    """What was done today when it wasn't a run, as the web app's Done today card says it (app._done_today, _extra_today):
    a ride, a swim, or a strength session that wasn't planned. Its own key, so an app from before Dec 28 sees what it
    always did. A run comes first, and the app reads that and a planned strength session itself, by the week strip."""
    day = today.isoformat()
    here = [x for x in app_mod._sessions(plan.garmin) if x.get("date") == day
            and str(x.get("status") or "").startswith("done") and x.get("activity_id")]
    if ran or any((x.get("sport") or "run") in ("run", "strength") for x in here):
        return None
    extras = [x for x in _garmin_week(plan, _monday(today)).get("extra") or [] if x.get("date") == day and x.get("activity_id")]
    if here:
        x = min(here, key=training_plan._rank)
    elif extras and (extras[-1].get("sport") or "run") != "run":
        x = extras[-1]
    else:
        return None
    aid = str(x["activity_id"])
    try:
        found = await _activities(today - timedelta(weeks=12), today)  # remembered: today_payload has just read them
    except Exception:  # noqa: BLE001 - the plan's own figures still say what was done
        found = []
    a = next((a for a in found if str(a.get("activityId")) == aid), {})
    start = _start_of(a)
    sport = x.get("kind") or x.get("sport")
    took = app_mod._clock(a["duration"]) if a.get("duration") else x.get("actual")
    km = x.get("actual_km") if sport in ("ride", "walk", "hike") else None
    return drop_empty({"activityId": aid, "sport": sport, "title": app_mod._display(x.get("name")) or "Activity",
                       "time": f"{start:%H:%M}" if start else None,
                       "summary": " · ".join(v for v in (f"{float(km):g} km" if km else None, took) if v) or None})


async def today_payload(today: date, fresh: bool, coach: bool = False) -> dict[str, Any]:
    plan, ready, runs, device = await asyncio.gather(
        _plan(today), _readiness_view(today, fresh), _runs_since(today - timedelta(weeks=12), today), _device(),
        return_exceptions=True)
    for found in (plan, ready):
        if isinstance(found, BaseException):
            _raise_for(found)
    runs = [] if isinstance(runs, BaseException) else runs
    synced = _synced_at(device if isinstance(device, dict) else {})
    summary = await _summary(plan, today)
    kicker, title = _kicker_title(plan, today, summary)
    monday = _monday(today)
    sunday = monday + timedelta(days=6)
    starts_later = _plan_start(plan, today, summary)
    waiting = _waiting(plan, today, this_week=bool(starts_later))
    session = None
    if waiting:
        s = waiting[0]
        parts = await _workout_parts(plan, s)
        session = {"id": s["id"], "date": s["date"].isoformat(), "type": s["type"], "typeLabel": TYPE_LABELS[s["type"]],
                   "title": s["title"], "meta": _meta(s, parts, _when(s["date"], today)), "structure": _structure(parts),
                   "legend": _legend(parts), "watch": _watch(s, synced, today) or {"state": "not_sent", "at": None}}
        # Not feeling 100% (the web app's, Nov 21): offered as the web app offers it (app.not_100_offer: today's or a
        # later session, not run, not a race), for a session on Garmin's calendar, whose schedule id its routes take
        # (GET/POST /app/api/not100/{day}). It stands out on a back-off day; it never acts by itself.
        offer = _not100_offer(s, today, {"low": ready.get("decision") == "back_off"})
        if offer is not None:
            session["scheduleId"] = s["schedule_id"]
            session["not100"] = offer
    by_day: dict[date, list[Mapping[str, Any]]] = {}
    for a in runs:
        start = _start_of(a)
        if start and monday <= start.date() <= sunday:
            by_day.setdefault(start.date(), []).append(a)
    days = []
    for i in range(7):
        d = monday + timedelta(days=i)
        here = [s for s in plan.on(d) if s["type"] != "rest"]
        lead = here[0] if here else None
        ran = by_day.get(d) or []
        done_s = next((s for s in here if s["done"]), None)
        if lead:
            kind = (done_s or lead)["type"]
            status = "done" if done_s or (ran and d < today) else "planned"
        elif ran:
            kind, status = _run_type(ran[0]), "done"
        else:
            kind, status = "rest", "rest_done" if d < today else "rest"
        run_id = (done_s or {}).get("activity_id") or (ran[0].get("activityId") if ran else None)
        days.append({"date": d.isoformat(), "letter": LETTERS[i], "day": d.day, "type": kind,
                     "label": SHORT_LABELS.get(kind, "Run"), "status": status, "today": d == today,
                     "runId": str(run_id) if run_id and status == "done" else None})
    done_km = sum(float(a.get("distance") or 0) for d_runs in by_day.values() for a in d_runs) / 1000
    planned_km = _week_km(plan, monday, today)
    options = []
    if session:
        pace = _pace_words(waiting[0], None)
        what = session["title"] + (f" at {pace}" if pace and session["type"] not in ("easy", "long", "recovery") else "")
        options = [{"kind": "as_planned", "title": "Go as planned", "sub": f"{what}, as it is"},
                   {"kind": "swap", "title": "Swap a day",
                    "sub": f"Move the {SESSION_WORDS.get(session['type'], 'session')}, see the new week first"},
                   {"kind": "rest", "title": "Rest and recover", "sub": "Counts toward your active week"}]
    payload = {"date": today.isoformat(), "kicker": kicker, "title": title, "readiness": ready, "session": session,
               "week": {"doneKm": training_plan.shown_km(done_km), "plannedKm": training_plan.shown_km(planned_km),
                        "activeWeeks": _active_weeks(runs, today),
                        "days": days},
               # The one plan object: the same on Plan and on the onboarding reveal.
               "options": options, "plan": summary}
    other = await _done_today_other(plan, today, bool(by_day.get(today)))
    if other:
        payload["doneOther"] = other
    if starts_later:
        payload["planStart"] = starts_later
    ask = _ask_plan(summary)
    if ask:
        payload["askPlan"] = ask
        recent = None if waiting else await _recent()
        if recent:
            payload["recent"] = recent
    if coach:
        # Added last, to a payload already built: everything else is the same with it or without it.
        ready["coachLine"] = await _coach_line("today", _today_coach_inputs(payload, plan, today), scope=today.isoformat())
    return payload


# -- Plan -----------------------------------------------------------------------------------

def _zones(plan: Plan) -> tuple[dict[str, tuple[int, int]] | None, dict[str, Any] | None]:
    basis = (plan.stored or {}).get("basis")
    if not basis:
        return None, None
    return (pace_engine.paces(basis["raceKm"], basis["raceSeconds"]).zones,
            {"raceKm": basis["raceKm"], "raceSeconds": basis["raceSeconds"], "raceDate": basis.get("raceDate")})


def _not100_offer(s: Mapping[str, Any], today: date, ready: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """Not feeling 100% for a session, as the web app offers it (app.not_100_offer: today's or a later session, not run,
    not a race), and only for one on Garmin's calendar, whose schedule id its routes take (GET/POST /app/api/not100/{day}).
    `today` is the person's own day (clock.person_today), so a runner on the other side of midnight from the server is
    offered the session the sheet will accept. It stands out only when `ready` is low (Today's own session); it never acts."""
    if s.get("source") != "garmin" or not s.get("schedule_id") or s.get("done"):
        return None
    return app_mod.not_100_offer(s["date"].isoformat(), (s.get("garmin") or {}).get("type"), s.get("status"), today, ready)


async def _session_view(plan: Plan, s: Mapping[str, Any], zones: Any, synced: datetime | None, today: date) -> dict[str, Any]:
    parts = await _workout_parts(plan, s) if not s["done"] and s["date"] >= today else None
    label = TYPE_LABELS[s["type"]]
    sub = " · ".join(b for b in (label, _km_words(s["km"]), _pace_words(s, parts)) if b)
    detail = None
    if parts:
        rows = _step_rows(parts, zones)
        detail = {"meta": _meta(s, parts, _day(s["date"])), "structure": _structure(parts), "legend": _legend(parts),
                  # Easier/Harder: offered only where the server can send it (an adjust:<sid>:<step>
                  # replace, _adjust below), with the zone on each step from the plan's basis.
                  "steps": rows, "adjustable": _adjustable(s, parts, rows, zones, today, (plan.stored or {}).get("basis"))}
        workout = _session_workout(s, parts)
        if workout:
            # The session as daash.workout.v1, in the form the watch gets: for the structured editor,
            # the confirm sheet's step list and the guardrail. Left out when its steps don't read.
            detail["workout"] = workout
        detail.update(_purpose(s, parts))
    view = {"id": s["id"], "date": s["date"].isoformat(), "type": s["type"], "typeLabel": label, "title": s["title"],
            "sub": sub, "distanceKm": s["km"], "done": bool(s["done"]), "watch": _watch(s, synced, today), "detail": detail}
    view.update(_outcome_fields(s))
    view.update(_match_fields(s, today))
    if s["done"] and s.get("activity_id"):
        # The recorded run, which the app's Run detail opens by (GET runs/{activity id}); the session id is the plan's.
        view["runId"] = str(s["activity_id"])
    # Not feeling 100% on the session's screen (the web app's has it between Move and Ask): the same offer as Today's card.
    offer = _not100_offer(s, today)
    if offer is not None:
        view["scheduleId"] = s["schedule_id"]
        view["not100"] = offer
    return view


def _purpose(s: Mapping[str, Any], parts: Mapping[str, Any]) -> dict[str, Any]:
    """What the run is for (purpose.py), the web app's own words for it, and the one word it is counted as
    (run_purpose_seen), "none" for a run shown nothing. Neither for anything that isn't a run."""
    garmin = s.get("garmin") or {}
    # Garmin's own name and type where there are any: the title writes Sub-T as Threshold.
    aimed = (garmin.get("name") or s["title"], garmin.get("type") or s["type"])
    aim = {"sport": garmin.get("sport") or garmin.get("kind"), "note": app_mod._note(parts.get("workout")),
           "shape": parts.get("shape")}
    return drop_empty({"purpose": run_purpose(*aimed, **aim), "purposeLabel": run_purpose_label(*aimed, **aim)})


def _session_workout(s: Mapping[str, Any], parts: Mapping[str, Any]) -> dict[str, Any] | None:
    """A running session's own steps as daash.workout.v1, or None when they can't be said in it."""
    if s["type"] in ("strength", "rest"):
        return None
    try:
        if s["source"] == "stored":
            return workout_rules.received(s["workout"])
        found = workout_rules.from_garmin(parts.get("workout"))
    except (ValueError, KeyError, TypeError):
        return None
    # Under the session's own title: the plan's tag is put back on when it's written.
    return {**found, "name": str(s["title"])[:workout_rules.NAME_MAX]} if found else None


def _outcome_fields(s: Mapping[str, Any]) -> dict[str, Any]:
    """How a Garmin session went against its plan, as the web app's week says it (app._outcome): "on",
    "over", "short" or "missed", with the planned km beside it (a run session's distanceKm is what was
    recorded). Additive: a session still ahead, or one only stored, sends nothing, and an older app reads
    none of it. Not `doneKm`: the app's row reads that as "doneKm of distanceKm", which for a run session
    would say "12.4 of 12.4 km"."""
    g = s.get("garmin") or {}
    status = str(g.get("status") or "")
    done = status.startswith("done")
    outcome = app_mod._outcome(g, done, status) if g else None
    if not outcome:
        return {}
    planned = g.get("planned_km")
    out = {"outcome": outcome, "plannedKm": round(float(planned), 1) if planned else None}
    if done:
        # What the web row says beside the distance (Dec 26, app._row): the pace, and for a session with no distance its time.
        out.update(drop_empty({
            "donePace": str(g["actual_pace"]).replace(" /km", "/km") if g.get("actual_pace") else None,
            "doneTime": g.get("actual"), "plannedMinutes": g.get("planned_min")}))
    return out


def _label_fields(s: Mapping[str, Any], twins: Mapping[Any, str]) -> dict[str, Any]:
    """The web row's two labels (Dec 26): "Optional", and the other day a hard session's workout is on this week."""
    return drop_empty({"optional": True if (s.get("garmin") or {}).get("optional") else None,
                       "alsoOn": twins.get(s["schedule_id"]) if s.get("schedule_id") else None})


async def _recent() -> dict[str, Any] | None:
    """With no plan, what was done lately in any sport, as the web app lists them on Today and Plan (app._recent_runs)."""
    got = await app_mod._recent_runs()
    if not got:
        return None
    # Only a run has a screen to open here; the web app opens rides too.
    runs = [drop_empty({"runId": r.get("activity_id") if r.get("colour") == "easy" else None, "title": r["name"], "when": r.get("when"), "line": r.get("line"),
                        "type": "easy" if r.get("colour") == "easy" else "other"}) for r in got.get("runs") or []]
    return drop_empty({"runs": runs, "note": got.get("note"), "source": got.get("source")}) or None


def _garmin_week(plan: Plan, monday: date) -> Mapping[str, Any]:
    """Garmin's week for this Monday from the plan answer (its sessions, its extras, run_km), or nothing."""
    return next((w for w in plan.garmin.get("weeks") or [] if w.get("starts") == monday.isoformat()), {})


def _on_course(plan: Plan, week: Mapping[str, Any], monday: date, today: date) -> int | float | None:
    """Where this week is heading, the web week's own figure (app._week_heading), or None. Not while part of the
    week is only in the app: Garmin's sessions alone would say too little is still to come."""
    sunday = monday + timedelta(days=6)
    if monday != _monday(today) or any(s["source"] == "stored" and monday <= s["date"] <= sunday and not s["done"]
                                       and s["type"] != "rest" for s in plan.sessions):
        return None
    return app_mod._week_heading(week, float(week.get("run_km") or 0), float(week.get("planned_km") or 0))


def _hard_count(sessions: Sequence[Mapping[str, Any]]) -> dict[str, int] | None:
    """The week's hard sessions and how many are done, counted as the web week counts them (app._week_view):
    threshold, intervals and races, never a long run or an optional session."""
    hard = [s for s in sessions if s["type"] in ("tempo", "intervals", "race") and not (s.get("garmin") or {}).get("optional")]
    return {"done": sum(1 for s in hard if s["done"]), "planned": len(hard)} if hard else None


def _extra_view(x: Mapping[str, Any], today: date | None = None) -> dict[str, Any]:
    """A run or ride not on the plan, as the web app's week lists it (app._extra_row): it counts in the
    week's done km, so it shows on its day too. Opens its run by runId; nothing about it can be moved.
    With matching, the same line and Change as the web's ("No session fit, counted as extra"), or the
    question when two sessions fit it about as well."""
    km = x.get("actual_km")
    aid = x.get("activity_id")
    ride = x.get("sport") == "ride"
    view = {"id": f"x{aid}" if aid else f"x{x['date']}-{x.get('name') or ''}", "date": x["date"],
            "title": app_mod._display(x.get("name")) or ("Ride" if ride else "Run"),
            "typeLabel": "Ride" if ride else "Extra", "sport": "ride" if ride else "run",
            "km": round(float(km), 1) if km else None, "minutes": x.get("actual_min"),
            "sub": " · ".join(v for v in ("Not on the plan", x.get("actual")) if v),
            "runId": str(aid) if aid else None}
    if x.get("question"):
        q = app_mod._question(x, today or clock.today())
        if q:
            view["question"] = {"text": q["text"], "options": [{"scheduleId": o["schedule_id"], "label": o["label"]}
                                                               for o in q["options"]]}
            view["matchAid"] = str(aid) if aid else None
    elif x.get("matched"):
        line = app_mod._extra_line(x)
        if line.get("match_line"):
            view["matchLine"] = line["match_line"]
            view["matchAid"] = str(aid) if aid else None
    return view


def _rest(d: date, today: date) -> dict[str, Any]:
    return {"id": f"rest-{d.isoformat()}", "date": d.isoformat(), "type": "rest", "typeLabel": "Rest", "title": "Rest",
            "sub": "Rest day", "distanceKm": None, "done": d < today, "watch": None, "detail": None}


PREDICTION_KEYS = {5.0: ("5k", "5K"), 10.0: ("10k", "10K"), 21.1: ("half_marathon", "Half marathon"),
                   42.2: ("marathon", "Marathon")}


def _goal_km(plan: Plan) -> tuple[float, str | None, str | None] | None:
    """The leading plan's goal race: (km, name, target)."""
    if plan.leading == "stored":
        goal = plan.lead.get("goal")
        if not goal:
            return None
        # The runner's own target for the race (set_race_target, Dec 5) wins over the one the plan was made with.
        own = coach_memory.with_targets({"races": [{"date": goal.get("date")}]}, coach_memory.targets(plan.person))
        return float(goal["km"]), goal.get("name"), own["races"][0].get("target") or goal.get("target")
    # The race the whole plan builds to, never simply the first race listed: the races come by date, so a
    # half-marathon check early in a marathon block would otherwise lend the marathon its distance and target.
    races = [r for r in plan.garmin.get("races") or [] if isinstance(r, Mapping) and r.get("tier") != training_plan.EVENT_TIER]
    goal = plan_frame.season_goal(plan.season) or plan_frame._goal_race(plan.garmin) or {}
    race = next((r for r in races if r.get("tier") == "goal"), None)
    if race is None and goal.get("date"):
        race = next((r for r in races if _near_day(r.get("date"), goal["date"])), None)
    if race is None and not goal:
        # Nothing names the goal: the plan builds to its last race.
        race = max((r for r in races if r.get("date")), key=lambda r: str(r["date"]), default=None)
    found = race or goal
    km = found.get("distance_km") or training_plan.km_from_name(found.get("name"))
    if not km:
        return None
    return float(km), goal.get("name") or found.get("name"), found.get("target") or goal.get("target")


def _near_day(a: Any, b: Any) -> bool:
    """Two race dates a day or less apart (the same race, as training_plan.races counts it)."""
    try:
        return abs((date.fromisoformat(str(a)[:10]) - date.fromisoformat(str(b)[:10])).days) <= 1
    except ValueError:
        return False


PREDICTION_MEMORY = 3600


async def _garmin_prediction(km: float) -> int | None:
    """Garmin's own race prediction for a distance it predicts, in seconds."""
    key = min(PREDICTION_KEYS, key=lambda k: abs(k - km))
    if abs(key - km) > 0.5:
        return None
    try:
        if server_mod._saves():
            # Only the predictions, not get_fitness's eleven reads (Dec 22): Today and Plan wait on this.
            raw = await server_mod._read(("race_predictions",), PREDICTION_MEMORY, lambda c: c.get_race_predictions())
            fitness = metrics.shape_fitness(None, raw, None, None, None, None, [])
        else:
            fitness = await server_mod.get_fitness()
    except Exception:  # noqa: BLE001 - no prediction is a plan without one
        return None
    found = ((fitness if isinstance(fitness, dict) else {}).get("race_predictions") or {}).get(PREDICTION_KEYS[key][0]) or {}
    secs = _seconds_of(found.get("time"))
    return int(round(secs)) if secs else None


async def _summary(plan: Plan, today: date) -> dict[str, Any] | None:
    """The one plan object (onboarding.summary's shape): the leading plan's weeks, phases, start,
    race day, peak and predicted time. Today, Block, Trends and the reveal all read this, so
    they can't disagree. None when there is no plan.

    The plan made in the app: everything from the plan as it was generated and the race the
    runner confirmed. A plan made on Garmin: its season, with Garmin's own race prediction.
    """
    if plan.leading == "stored":
        stored = plan.lead
        # "source": whose plan it is, for the words ("Plan from Garmin Coach" is for a plan read from Garmin).
        return {**onboarding.summary(_built(plan.person, stored), stored["basis"], stored.get("goal"), today,
                                     plan_id=f"{stored['label']}-{int(stored.get('made_at') or 0)}"), "source": "daash"}
    if plan.leading != "garmin":
        return None
    season = plan.season
    goal = season.get("goal") or {}
    # A plan for a date that isn't a race (a wedding): named for it, counted down to it, never "race day".
    event = season.get("event") or {}
    frame = plan.frame
    race_day = frame.race_date
    start = frame.start
    # Garmin's plan is read a few workouts at a time: a week whose distance is not read has none,
    # and until every candidate week's is known there is no peak (a number that would change on
    # the next load isn't shown). The frame holds both.
    found = _goal_km(plan)
    predicted = target = target_secs = None
    if found:
        km, _, target = found
        predicted = await _garmin_prediction(km)
        target_secs = plan_builder.goal_secs(target, plan_builder.distance_of(km)) if target else None
    label = next((b.get("label") for b in season["blocks"] if b.get("label")), None)
    return {
        "id": f"garmin:{label or start.isoformat()}", "source": "garmin",
        "name": goal.get("name") or event.get("name") or None,
        "raceDate": race_day.isoformat() if race_day else None,
        "raceDay": plan_frame.race_day_words(race_day) if race_day else None,
        # Additive (Dec 17): the date a plan is for when it isn't a race, and a goal the plan stops short of.
        **_goal_date_fields(event, season.get("after")),
        "start": start.isoformat(), "startLabel": _day(start),
        "weeks": frame.total, "currentWeek": frame.current(today), "phases": onboarding.frame_phases(frame),
        "frame": onboarding.FRAME_VERSION, "raceWeek": frame.race_week, "calendar": onboarding.frame_calendar(frame),
        "startKm": round(frame.weeks[0].km) if frame.weeks[0].km is not None else None,
        "peakKm": frame.peak_km, "peakWeek": frame.peak_week,
        "predicted": finish_time(predicted) if predicted else None, "predictedSeconds": predicted,
        # One format for a target too; one Garmin holds in words Daash can't read stays as written.
        "target": finish_time(target_secs) if target_secs else target, "targetSeconds": target_secs,
        "basis": "Garmin's race prediction" if predicted else None,
        # Additive: the goal race's distance (the predicted and target times are for it).
        "raceKm": round(found[0], 1) if found else None,
    }


def _plan_long_run(plan: Plan, summary: Mapping[str, Any]) -> dict[str, Any] | None:
    """Progress's longest-run tile (Dec 22, additive): the longest long run in the plan, its week and day. A race is
    never a long run. From the sessions known: Garmin's calendar is read a few weeks ahead, so for a plan made on
    Garmin it is the longest on the calendar so far; None with no long run that has a distance."""
    start = date.fromisoformat(summary["start"])
    # Only this plan's weeks: Garmin's calendar can hold sessions of a block that comes after it.
    end = start + timedelta(weeks=int(summary.get("weeks") or 0)) if summary.get("weeks") else None
    longs = [s for s in plan.sessions if s["type"] == "long" and s.get("km") and s["date"] >= start
             and (end is None or s["date"] < end)]
    if not longs:
        return None
    top = max(longs, key=lambda s: (s["km"], -s["date"].toordinal()))
    return {"km": round(float(top["km"]), 1), "week": (top["date"] - start).days // 7 + 1, "date": top["date"].isoformat()}


def _goal_date_fields(event: Mapping[str, Any], after: Mapping[str, Any] | None) -> dict[str, Any]:
    day = plan_frame.race_day(event.get("date"))
    out: dict[str, Any] = {"goalDate": day.isoformat() if day else None,
                           "goalDay": plan_frame.race_day_words(day) if day else None,
                           "goalKind": "event" if day else None, "after": None}
    if after:
        out["after"] = after_line(after)
    return out


def after_line(after: Mapping[str, Any]) -> str:
    """"Wedding day is 3 weeks after this plan ends": a goal past the plan's last week, said as such."""
    name = str(after.get("name") or ("Your goal date" if after.get("kind") == "event" else "Your race")).strip()
    return f"{name} is {after['weeks']} week{'s' if after['weeks'] != 1 else ''} after this plan ends."


def _block(plan: Plan, today: date, summary: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Block, drawn from the one plan object."""
    if not summary:
        return None
    total, n = summary["weeks"], summary["currentWeek"]
    name = summary["name"]
    if n:
        now = f"Week {n} of {total} · {round(_week_km(plan, _monday(today), today))} km"
    elif date.fromisoformat(summary["start"]) > today:
        now = f"Starts {summary['startLabel']}"
    else:
        now = f"{total} weeks"
    return {"title": f"{total} weeks to {name}" if name else f"{total} weeks to race day" if summary["raceDate"]
            else f"{total} weeks of training",
            # The race's own day, from its own date. A plan with no dated race has none: nothing is worked out.
            "raceDate": summary["raceDay"] or "",
            "totalWeeks": total, "currentWeek": n,
            # `focus` is the phase's one line of purpose ("" for a label with none, never the name
            # echoed back); `purpose` says the same for apps that read it by that name.
            "phases": [{**ph, "focus": ph.get("purpose") or "", "purpose": ph.get("purpose")} for ph in summary["phases"]],
            "now": now,
            "peak": f"Peak week {summary['peakWeek']} · {summary['peakKm']} km" if summary["peakWeek"] else "",
            # Additive (Dec 17): a goal date that isn't a race, and a goal the plan stops short of.
            "goalDate": summary.get("goalDay") or "", "after": summary.get("after") or ""}


def _prediction(plan: Plan, summary: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Trends' prediction card: the plan object's predicted and target times, as it writes them."""
    found = _goal_km(plan)
    if not summary or not found or not summary["predicted"]:
        return None
    km, name, _ = found
    key = min(PREDICTION_KEYS, key=lambda k: abs(k - km))
    return {"race": name or (PREDICTION_KEYS[key][1] if abs(key - km) <= 0.5 else f"{km:g} km"),
            "today": summary["predicted"], "todaySeconds": summary["predictedSeconds"],
            "target": summary["target"], "targetSeconds": summary["targetSeconds"], "basis": summary["basis"]}


# -- load: the band of the plan of record, and the weeks the runner changed ------------------------------

# A confirmed change is the runner's own edit when its proposal is one of these. Sending the
# plan as it was made (onboarding:, send:) or filling the days before it starts (fill:) is not.
EDIT_KINDS = ("move", "skip", "swap", "adjust", "build", "unwatch", "easier", "rest", "life", "trim")
EDITED_KEPT = 40


def _is_edit(pid: str) -> bool:
    return re.split(r"[:\-]", pid, maxsplit=1)[0] in EDIT_KINDS


def _standing(plan: Plan, today: date) -> list[Session]:
    """The plan as it stands from this Monday: every session at its planned value, run or not."""
    this = _monday(today)
    return [x for x in plan.domain() if x.date >= this]


def _intended(plan: Plan, today: date, edited: Mapping[str, Any]) -> dict[date, float]:
    """Each week's load in the plan of record: what its band is drawn round.

    The plan made in the app: the weeks as the generator made them, whatever has been sent,
    moved or removed since. Any other week: its sessions as they stand, or, once the runner has
    changed it, as they stood before the first change.
    """
    out = load_engine.weekly_loads(plan.domain())
    for monday, before in edited.items():
        try:
            out[date.fromisoformat(monday)] = float(before)
        except (TypeError, ValueError):
            continue
    if plan.lead:
        built = _built(plan.person, plan.lead)
        for week in onboarding.week_loads(built, onboarding.easy_range(plan.lead["basis"])):
            out[week["starts"]] = week["load"]
    return out


def _load_rows(plan: Plan, today: date, runs: Sequence[Mapping[str, Any]], person: str) -> list[Any]:
    """Trends' weeks: what was run, then what's planned, against the plan of record's band."""
    edited = store.native_prefs(person).get("edited") or {}
    edited = edited if isinstance(edited, dict) else {}
    # Done weeks counted the way the plan's are (time by type), so both sit on one scale with the band.
    done = [Session(date=at.date(), type=_run_type(a), distance_km=float(a.get("distance") or 0) / 1000,
                    minutes=float(a.get("duration") or 0) / 60)
            for a in runs for at in [_start_of(a)] if at]
    finished = {x["id"] for x in plan.sessions if x["done"]}
    standing = _standing(plan, today)
    mondays = []
    for monday in edited:
        try:
            mondays.append(date.fromisoformat(monday))
        except (TypeError, ValueError):
            continue
    return load_engine.chart(today=today, done=done, planned=[x for x in standing if x.date >= today and x.id not in finished],
                             intended=_intended(plan, today, edited), numbers=plan.numbers(), edited=mondays,
                             standing=standing)


def _note_edit(person: str, plan: Plan, pid: str, day: str, today: date) -> None:
    """Remember that the runner changed this week, with its load as it stood before: kept once,
    at the first change, so later changes are measured against the plan they started from."""
    if not _is_edit(pid):
        return
    try:
        monday = _monday(date.fromisoformat(day))
    except ValueError:
        return
    prefs = store.native_prefs(person)
    edited = prefs.get("edited") if isinstance(prefs.get("edited"), dict) else {}
    if monday.isoformat() in edited or monday < _monday(today):
        return
    before = load_engine.weekly_loads(_standing(plan, today)).get(monday, 0.0)
    edited = dict(sorted({**edited, monday.isoformat(): before}.items())[-EDITED_KEPT:])
    store.save_native_prefs(person, {**prefs, "edited": edited})


async def _week_view(plan: Plan, monday: date, today: date, zones: Any, synced: datetime | None,
                     ran: Mapping[date, Sequence[Mapping[str, Any]]] | None = None) -> dict[str, Any]:
    """One week of the Plan tab, as the window of five and an on-demand week both draw it.

    `ran`: the runs recorded each day, where the caller has them. A past session with no run of its own
    (a stored session, which is never marked done) gets that day's run as its runId, the way Today's week
    strip matches a day to its run (today_payload), so the row opens it.

    "status" says how to read it: "ok" is a week as the plan has it (a normal rest week too); the other two
    are left to week_payload, which knows what lies outside the plan and what was never read.
    """
    n = plan.week_number(monday)
    days, done_km, done_n, planned_n = [], 0.0, 0, 0
    planned_km = _week_km(plan, monday, today)
    extras = [x for x in _garmin_week(plan, monday).get("extra") or [] if x.get("date")]
    extra_ids = {str(x["activity_id"]) for x in extras if x.get("activity_id")}
    week_sessions = [s for s in plan.sessions if monday <= s["date"] <= monday + timedelta(days=6) and s["type"] != "rest"]
    _link_followups(week_sessions)
    twins = app_mod._twins([s["garmin"] for s in week_sessions if s.get("garmin")], today)
    for k in range(7):
        d = monday + timedelta(days=k)
        # A session counted by a run on another day of this week shows on the day it was run, after that
        # day's own sessions, saying where it moved from (the web week's rule, app._week_view): its own
        # day reads as a rest day. Its date stays the plan's, so moves and the session screen are unchanged.
        here = sorted((s for s in week_sessions if _shown_on(s, monday) == d), key=lambda s: _shown_on(s, monday) != s["date"])
        views = await asyncio.gather(*(_session_view(plan, s, zones, synced, today) for s in here))
        for s, v in zip(here, views):
            v.update(_label_fields(s, twins))
        # A run not on the plan is never the run a planned session opens.
        day_runs = [a for a in (ran or {}).get(d) or [] if str(a.get("activityId")) not in extra_ids]
        if day_runs and d < today and views and not any(v.get("runId") for v in views):
            first = next((v for v in views if v["done"]), views[0])
            if day_runs[0].get("activityId"):
                first["runId"] = str(day_runs[0]["activityId"])
        for s in here:
            planned_n += 1
            if s["done"]:
                done_n += 1
                done_km += s["km"] or 0
        day = {"date": d.isoformat(), "dow": DAYS[d.weekday()].upper(), "day": d.day, "today": d == today,
               "sessions": list(views) or [_rest(d, today)]}
        # Runs not on the plan (additive: an older app reads none of it). They count in the done km, as on the web.
        here_extra = [_extra_view(x, today) for x in extras if x["date"] == d.isoformat()]
        if here_extra:
            day["extras"] = here_extra
            done_km += sum(x["km"] or 0 for x in here_extra if x["sport"] == "run")
        days.append(day)
    view = {"start": monday.isoformat(), "number": n or 0, "title": _week_title(plan, monday, today),
            "summary": (f"{_range_words(monday)} · {training_plan.shown_km(done_km):g} of "
                        f"{training_plan.shown_km(planned_km):g} km · {done_n} of {planned_n} done"),
            "days": days, "status": "ok"}
    # The progress line, as the web week says it (Dec 26): "53 of 79 km · on course for 76" and "1 of 1 hard".
    # Null, not left out, when no session is hard: only an older server's silence makes the app count for itself.
    view["hard"] = _hard_count(week_sessions)
    garmin_week = _garmin_week(plan, monday)
    if garmin_week.get("run_km") is not None:
        run_km = float(garmin_week["run_km"])
        view["doneKm"] = training_plan.shown_km(run_km)
        heading = _on_course(plan, garmin_week, monday, today)
        if heading is not None:
            view["headingKm"] = heading
    elif extras:
        # The bar's done km with the extras in it; without extras the app adds up the done sessions as before.
        view["doneKm"] = round(done_km, 1)
    pick = _match_pick(week_sessions, extras)
    if pick:
        view["pick"] = pick
    return view


def _shown_on(s: Mapping[str, Any], monday: date) -> date:
    """The day a session shows on in its week: the day of the run that counted for it, when matching moved it
    within the week (app._week_view's shown_on), else its own."""
    g = s.get("garmin") or {}
    done_on = app_mod._day_of(g.get("done_on")) if g.get("match") and g.get("done_on") else None
    if done_on and monday <= done_on <= monday + timedelta(days=6):
        return done_on
    return s["date"]


def _link_followups(sessions: Sequence[Mapping[str, Any]]) -> None:
    """The rest of a partial added to a later run: each side knows the other, as on the web (app._week_view)."""
    by_id = {str((s.get("garmin") or {}).get("schedule_id")): s.get("garmin") for s in sessions if s.get("garmin")}
    for g in list(by_id.values()):
        if g.get("followup") == "add" and g.get("followup_onto") in by_id:
            onto = by_id[g["followup_onto"]]
            g["followup_onto_row"] = onto
            onto["received"] = {"km": g.get("followup_km"), "from": date.fromisoformat(g["date"]).strftime("%a")}


def _match_pick(sessions: Sequence[Mapping[str, Any]], extras: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]] | None:
    """The sessions a run can be counted as instead (the web week's `pick`): only in a week where something was matched."""
    if not (any((s.get("garmin") or {}).get("match") for s in sessions)
            or any(x.get("matched") or x.get("question") for x in extras)):
        return None
    return [{"scheduleId": s["schedule_id"], "label": f"{s['date'].strftime('%a')} · {s['title']}"}
            for s in sorted(sessions, key=lambda s: s["date"]) if s.get("source") == "garmin" and s.get("schedule_id")]


def _match_fields(s: Mapping[str, Any], today: date) -> dict[str, Any]:
    """How a run was counted for a session, as the web week's card says it (app._match_view), for the native row:
    the one line ("Moved from Wed 9", "Rest left as is") that ends in Change, what Change acts on, a note of km
    received from a partial, and the question after a partial. Additive: an older app reads none of it."""
    g = s.get("garmin") or {}
    if not (g.get("match") or g.get("followup_offer") or g.get("received")):
        return {}
    m = app_mod._match_view(g, today)
    out: dict[str, Any] = {}
    if m.get("match_line"):
        out["matchLine"] = m["match_line"]
    if m.get("match_aid"):
        out["matchAid"] = str(m["match_aid"])
    if m.get("parts"):
        # A session saved as several recordings (Dec 24): the ones Change can take out of it.
        out["matchParts"] = [{"aid": p["activity_id"], "label": p["label"]} for p in m["parts"]]
    if m.get("decided"):
        out["decided"] = m["decided"]
    if m.get("from_note"):
        out["fromNote"] = m["from_note"]
    if m.get("followup"):
        f = m["followup"]
        out["followup"] = {"text": f["text"], "add": f["add"], "scheduleId": f.get("schedule_id")}
    if out and s.get("schedule_id"):
        out["scheduleId"] = s["schedule_id"]
    return out


def _week_title(plan: Plan, monday: date, today: date) -> str:
    """The week's title from the frame: "Week 7 of 20 · Build", "Week 20 of 20 · Race week", or "Before your
    plan" / "After your plan". With no plan at all, the week's place in time."""
    if plan.frame:
        return plan.frame.title_of(monday)
    delta = (monday - _monday(today)).days // 7
    return "This week" if delta == 0 else "Last week" if delta == -1 else f"Week of {_range_words(monday)}"


async def _read_workouts(plan: Plan, first: date, before: date) -> None:
    """The workouts _workout_parts will want for these days, read side by side so it finds them remembered."""
    wanted = dict.fromkeys(s["workout_id"] for s in plan.sessions
                           if s["source"] != "stored" and s.get("workout_id") and not s["done"] and first <= s["date"] < before)
    await server_mod._together([functools.partial(app_mod._workout, w) for w in wanted])


async def _held(plan: Plan) -> Plan:
    return plan


async def plan_payload(today: date, coach: bool = False, plan: Plan | None = None) -> dict[str, Any]:
    """plan: the plan already read (Progress reads it for its own sections too), so it isn't read twice."""
    plan, device, runs = await asyncio.gather(_held(plan) if plan else _plan(today), _device(), _runs_since(today - timedelta(weeks=5), today),
                                              return_exceptions=True)
    if isinstance(plan, BaseException):
        _raise_for(plan)
    runs = [] if isinstance(runs, BaseException) else runs
    synced = _synced_at(device if isinstance(device, dict) else {})
    zones, basis = _zones(plan)
    this = _monday(today)
    ran: dict[date, list[Mapping[str, Any]]] = {}
    for a in runs:
        start = _start_of(a)
        if start:
            ran.setdefault(start.date(), []).append(a)
    # Every workout the five weeks show at once: the week views read them a day at a time (Dec 22).
    summary, _ = await asyncio.gather(
        _summary(plan, today), _read_workouts(plan, this - timedelta(weeks=1), this + timedelta(weeks=4)))
    weeks = [await _week_view(plan, this + timedelta(weeks=i), today, zones, synced, ran) for i in range(-1, 4)]
    # Load: done from the runs, planned from the plan, against the band of the plan of record.
    # A week is "over" (and offered a trim) only when the runner changed it and it now sits above that band.
    rows = _load_rows(plan, today, runs, plan.person)
    over = next((r for r in rows if r.over and r.trim), None)
    trends = {
        "load": {"weeks": [{"starts": r.starts.isoformat(), "number": r.number, "load": r.load, "low": r.low,
                            "high": r.high, "state": r.state, "over": r.over, "trim": r.trim, "edited": r.edited}
                           for r in rows],
                 "caption": "Weekly load: what you ran, then what's planned, against each week's own band.",
                 "warning": f"{over.trim.replace('Trim week', 'Week')} sits above its band since your changes." if over else None},
        "prediction": _prediction(plan, summary),
        "trend": None,
    }
    block = _block(plan, today, summary)
    if coach:
        _plan_notes(weeks, block, (_goal_km(plan) or (None, None, None))[1], today)
    # "plan": the one plan object, the same on Today and on the onboarding reveal.
    out = {"today": today.isoformat(), "currentWeek": this.isoformat(), "weeks": weeks, "block": block,
           "trends": trends, "basis": basis, "plan": summary}
    # Beside the plan object, not in it: the plan object is the same on Today and the reveal, field for field.
    if summary:
        out["longRun"] = _plan_long_run(plan, summary)
    ask = _ask_plan(summary)
    if ask:
        out["askPlan"] = ask
        recent = None if _waiting(plan, today) else await _recent()
        if recent:
            out["recent"] = recent
    return out


# -- one week at a time, asked for when it is swiped to --------------------------------------

# How far back a week is "read" for its status. The server's calendar scan reaches further back (to find a plan's
# first session, server.PLAN_SCAN_BACK), but a week's status was always judged from here, so it stays 16.
SCAN_WEEKS_BACK = timedelta(weeks=16)
WEEKS_PER_CALL = 4          # the most weeks one call returns
WEEK_REACH = 200            # weeks either side of this one a week may be asked for


def _scan(today: date) -> tuple[date, date]:
    """The first Monday and the last day of the Garmin calendar the plan read covers (server.PLAN_SCAN_*)."""
    return _monday(today - SCAN_WEEKS_BACK), today + server_mod.PLAN_SCAN_AHEAD


def _between_blocks(plan: Plan, monday: date) -> bool:
    """A week after one block ends and before the next starts: part of what is planned, with what is on it."""
    following = plan.frame.following if plan.frame else None
    return bool(following) and plan.frame.start <= monday < following.start


def _week_status(plan: Plan, monday: date, today: date) -> str:
    """"outside_plan": a plan exists and the week is before its week 1 or after its race week. "not_read": the
    week lies outside what Daash reads of the calendar and the stored plan holds nothing for it. Otherwise "ok"."""
    if plan.frame and plan.week_number(monday) is None and not _between_blocks(plan, monday):
        return "outside_plan"
    sunday = monday + timedelta(days=6)
    if any(monday <= s["date"] <= sunday and s["type"] != "rest" for s in plan.sessions):
        return "ok"
    if plan.leading == "stored" and monday >= _monday(today):
        return "ok"     # every future week of the stored plan is built in full: a rest week is a rest week
    first, last = _scan(today)
    return "ok" if first <= monday <= last else "not_read"


def _note_block(plan: Plan) -> dict[str, Any] | None:
    """What a session's Coach note is keyed on from the plan (title, phases, total), the same as Block's, from
    the frame alone: no prediction is read for it."""
    frame = plan.frame
    if not frame:
        return None
    season = plan.season or {}
    name = ((plan.lead or {}).get("goal") or {}).get("name") if plan.leading == "stored" else (
        (season.get("goal") or {}).get("name") or (season.get("event") or {}).get("name"))
    title = (f"{frame.total} weeks to {name}" if name else f"{frame.total} weeks to race day" if frame.race_date
             else f"{frame.total} weeks of training")
    return {"title": title, "totalWeeks": frame.total,
            "phases": [{"name": p.name, "from": p.from_week, "to": p.to_week} for p in frame.phases]}


async def week_payload(start: Any, count: Any, today: date, coach: bool = False) -> dict[str, Any]:
    """GET /plan/week: `count` weeks from the Monday of `start`, each as the Plan tab draws a week.

    The Plan answer holds five weeks. A week outside them is read here, when the person swipes to it:
    nothing but the weeks asked for is built, no trends, prediction or block. A week the plan has no part
    in comes back as outside_plan with no days, and one never read as not_read: an honest empty week,
    never a rest day that isn't one.
    """
    try:
        first = _monday(_iso_day(start))
    except ValueError:
        raise Refused("Choose a week.") from None
    if abs((first - _monday(today)).days) > WEEK_REACH * 7:
        raise Refused("Choose a week.")
    try:
        n = int(count) if count not in (None, "") else 1
    except (TypeError, ValueError):
        n = 1
    requested = [first + timedelta(weeks=i) for i in range(max(1, min(WEEKS_PER_CALL, n)))]
    plan = await _plan(today, remember=True)
    states = {m: _week_status(plan, m, today) for m in requested}
    zones, _ = _zones(plan)
    synced = None
    if "ok" in states.values():
        device = await asyncio.gather(_device(), return_exceptions=True)
        synced = _synced_at(device[0] if isinstance(device[0], dict) else {})
    weeks = []
    for m in requested:
        status = states[m]
        if status == "ok":
            weeks.append(await _week_view(plan, m, today, zones, synced))
            continue
        weeks.append({"start": m.isoformat(), "number": plan.week_number(m) or 0, "title": _week_title(plan, m, today),
                      "summary": "" if status == "outside_plan" else _range_words(m), "days": [], "status": status})
    if coach:
        _plan_notes(weeks, _note_block(plan), (_goal_km(plan) or (None, None, None))[1], today)
    return {"today": today.isoformat(), "currentWeek": _monday(today).isoformat(),
            "requested": [m.isoformat() for m in requested], "weeks": weeks}


def _plan_notes(weeks: list[dict[str, Any]], block: Mapping[str, Any] | None, goal: str | None, today: date) -> None:
    """Each upcoming session's coachNote, from the cache or null: Plan never waits on a model.

    A few notes not made yet are started for the sessions soonest (the next week), so they
    show on the next load or pull to refresh.
    """
    from . import coach_lines

    person, token = _who()
    started, soon = 0, (today + timedelta(days=7)).isoformat()
    for week in weeks:
        for day in week["days"]:
            for view in day["sessions"]:
                if not view.get("detail"):
                    continue
                inputs = _plan_note_inputs(view, week, block, goal, today)
                found, text = coach_lines.cached("plan_session", person, inputs, view["id"])
                view["detail"]["coachNote"] = text
                if not found and started < coach_lines.PLAN_FILLS and view["date"] <= soon:
                    # Capped or busy: none of the rest would start either.
                    ok = coach_lines.fill("plan_session", person, inputs, scope=view["id"], user_token=token)
                    started = started + 1 if ok else coach_lines.PLAN_FILLS


# -- proposals ------------------------------------------------------------------------------

def _keep(person: str, pid: str, view: Mapping[str, Any], plan: Plan) -> None:
    sessions = {}
    for op in view.get("ops") or []:
        s = plan.by_id(op["sessionId"])
        if s:
            sessions[op["sessionId"]] = {k: s.get(k) for k in ("workout_id", "schedule_id", "label", "source", "type")}
    now = time.time()
    mine = _PROPOSALS.pop(person, None) or BoundedDict(PROPOSALS_EACH)
    for key in [k for k, v in list(mine.items()) if v["at"] < now - PROPOSAL_TTL]:
        mine.pop(key, None)
    mine[pid] = {"at": now, "ops": [dict(o) for o in view.get("ops") or []], "sessions": sessions}
    _PROPOSALS[person] = mine   # written again, so the people proposing now are the last to go


def _issued(person: str, pid: str) -> dict[str, Any] | None:
    found = (_PROPOSALS.get(person) or {}).get(pid)
    if not found or found["at"] < time.time() - PROPOSAL_TTL:
        return None
    return found


async def propose(body: Mapping[str, Any], today: date, coach: bool = False) -> dict[str, Any]:
    kind = str(body.get("kind") or "")
    plan = await _plan(today)
    sessions = plan.domain()
    since, focus = None, None
    if kind == "easier":
        a = adjust.easier(sessions, today)
    elif kind == "rest":
        a = adjust.rest(sessions, today)
    elif kind == "swap":
        a = adjust.swap(sessions, today)
    elif kind == "life":
        reason = str(body.get("reason") or "")
        if reason not in adjust.REASONS:
            raise Refused("Choose what happened: unwell, a niggle, travelling, busy or a race that moved.")
        try:
            since = date.fromisoformat(str(body.get("since") or today.isoformat()))
        except ValueError:
            raise Refused("That start date isn't a date.") from None
        if since > today or since < today - timedelta(days=28):
            raise Refused("Choose a start date in the last four weeks.")
        new_race = None
        if reason == "race_moved" and body.get("new_race"):
            # The app's sheet sends no date yet: without one the engine shows that nothing
            # needs to change, as the app's own copy of the engine does.
            try:
                new_race = _iso_day(body["new_race"])
            except ValueError:
                raise Refused("That race date isn't a date.") from None
            if new_race <= today or new_race > today + timedelta(days=MAX_GOAL_DAYS):
                raise Refused(f"Choose a race date after today and in the next {training_plan.MAX_WEEKS_AHEAD} weeks.")
        a = adjust.adjust(sessions, reason, since, new_race=new_race, today=today)
    elif kind == "trim":
        try:
            focus = _monday(date.fromisoformat(str(body.get("week") or "")))
        except ValueError:
            raise Refused("Choose the week to trim.") from None
        # Down to the top of the week's band in the plan of record: the same band Trends draws.
        row = next((r for r in _load_rows(plan, today, [], plan.person) if r.starts == focus), None)
        stands = load_engine.weekly_loads(_standing(plan, today)).get(focus)
        week_km = sum(x.distance_km or 0 for x in sessions if _monday(x.date) == focus)
        if not row or not row.high or not stands or not week_km:
            raise Refused("That week has nothing to trim.")
        limit = round(week_km * min(1.0, row.high / stands), 1)
        a = adjust.trim(sessions, focus, limit, today, plan.week_number(focus))
    else:
        raise Refused("Unknown change.")
    pid = f"{kind}-{secrets.token_hex(4)}"
    view = proposal.view(a, sessions, today, since=since, focus=focus, numbers=plan.numbers(), id=pid)
    _keep(_person(), pid, view, plan)
    if coach:
        # After _keep: what a confirmed replace is checked against is the proposal as the engine made it.
        view = {**view, "coachNote": await _coach_line("proposal", _proposal_coach_inputs(view))}
    return view


async def changes_view(steps: Sequence[Mapping[str, Any]], today: date, concern: str | None = None) -> dict[str, Any] | None:
    """The Coach's list of changes (coach_several.py) as a proposal the app can review and send through its own watch
    confirm and queue, or None where that can't make all of it: only sessions on the plan, moved or taken off.

    The id starts "swap:" because each move is a remove and an add of one session, which the queue and _carry_out hold
    together by that prefix: a failed step never leaves a session on both days. `concern` is what the plan's rules
    say about the finished week (coach_several.concern), shown on the review."""
    if any(s["action"] not in ("move", "remove") for s in steps):
        return None
    sessions = (await _plan(today)).domain()
    by_id = {s.id: s for s in sessions}
    ops: list[adjust.DayOp] = []
    for step in steps:
        s = by_id.get(f"g{step['schedule_id']}")
        if s is None or s.date.isoformat() != step["date"]:
            return None
        ops.append(adjust.DayOp("remove", s.date, s, None))
        if step["action"] == "move":
            to = date.fromisoformat(step["to"])
            ops.append(adjust.DayOp("add", to, None, s.with_(date=to)))
    moved = sum(1 for s in steps if s["action"] == "move")
    said = [f"{moved} moved" if moved else "", f"{len(steps) - moved} taken off" if moved < len(steps) else ""]
    change = adjust.Adjustment("swap", concern or "Checked: no hard running too close together.", tuple(ops), 0, 0, "", None)
    return {**proposal.view(change, sessions, today, focus=_monday(min(o.date for o in ops)), id=f"swap:coach-{secrets.token_hex(4)}"),
            "kicker": "From the coach", "subtitle": ", ".join(x for x in said if x) + "."}


# -- the watch ------------------------------------------------------------------------------

OP_ID = re.compile(r"^[A-Za-z0-9:@._\-]{1,160}$")
SESSION_ID = re.compile(r"^[A-Za-z0-9._\-]{1,80}$")


class Unsendable(Exception):
    """A workout with a step that can't go to the watch as it is: said as the fix ("Set a pace for rep 3.")."""


# The ids of sessions the server itself issued from the stored plan (the reveal's week 1 and the
# plan's later weeks). Their runs can carry no target, as the plan builder wrote them.
PLAN_ISSUED = ("ob-", "p")


def _valid_workout(w: Any, strict: bool = True) -> dict[str, Any] | None:
    """A workout the app sent, checked whole before anything is claimed or written.

    Not daash.workout.v1 at all is a 400. A step that can't be sent (no length, two targets,
    an unreadable pace, no target) is Unsendable with the one thing to fix: the whole workout is
    refused, never part of it sent. strict is every step carrying a target; it is off only for a
    plan session the server issued, which _strict_gate holds to what was issued instead.
    """
    if w is None:
        return None
    if not isinstance(w, dict) or w.get("schema") != workout_rules.SCHEMA or not isinstance(w.get("steps"), list) \
            or not w["steps"] or not str(w.get("name") or "").strip():
        raise Refused(workout_rules.NOT_A_WORKOUT)
    if str(w.get("sport") or "running") != "running":
        raise Refused(workout_rules.ONLY_RUNNING)
    if len(json.dumps(w)) > 20_000:
        raise Refused("That workout is too long to send.")
    # Strict, as the editor and the Coach are: every warm-up, run and cool-down says how hard to run
    # it (a pace, a heart rate, power, or "open" for by feel). The plan's own runs with no target go
    # in the form the sheet listed ("open": true), which is whole.
    problems = workout_rules.validate(w, strict=strict)
    if problems:
        raise Unsendable(problems[0]["message"])
    return w


def _strict_gate(workout: Mapping[str, Any], issued: Mapping[str, Any] | None) -> None:
    """The last gate for a plan session's workout: every step carries a target unless the workout is
    exactly what the server issued for that session (its own runs by feel, as the plan builder wrote them)."""
    problems = workout_rules.validate(workout, strict=True)
    if problems and not (issued is not None and _same_steps(workout.get("steps"), issued["steps"])):
        raise Refused(problems[0]["message"], 200)


def _final_steps(name: str, steps: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The steps exactly as Garmin gets them: workout.received, the one function that decides them
    (the app's confirm sheet lists the same). A step that can't be sent refuses the whole workout."""
    try:
        return workout_rules.received({"schema": workout_rules.SCHEMA, "name": name or "Workout", "sport": "running",
                                       "steps": list(steps)})["steps"]
    except (ValueError, KeyError, TypeError) as exc:
        raise Refused(str(exc) if isinstance(exc, ValueError) else workout_rules.NOT_A_WORKOUT, 200) from None


def _same_steps(sent: Any, issued: Any) -> bool:
    """Whether the app sent back the workout it was issued: as issued, or in the form the watch gets."""
    if sent == issued:
        return True
    try:
        return _final_steps("w", sent) == _final_steps("w", issued)
    except Refused:
        return False


def _transient(text: str) -> bool:
    t = str(text).lower()
    return any(w in t for w in ("request failed", "timed out", "timeout", "couldn't reach", "429", "try again",
                                "temporarily", "503", "502", "connection"))


def _write_failed(result: Mapping[str, Any]) -> Exception:
    text = str(result.get("error") or result.get("schedule_error") or "")
    if _reconnect_words(text):
        return Reconnect()
    if _transient(text):
        return GarminFailed(text)
    return Refused(text or "Garmin didn't take that.")


@contextlib.contextmanager
def _own_hand():
    """The runner's own change in the app (Dec 31): not held for a niggle. A move here is a remove and then an add, so refusing
    the add would lose the session."""
    token = server_mod.NIGGLE_CHECK.set("none")
    try:
        yield
    finally:
        server_mod.NIGGLE_CHECK.reset(token)


async def _make(op_id: str, name: str, steps: list, description: str | None, day: str,
                person: str, made: Mapping[str, Any]) -> tuple[Any, Any]:
    """A new workout on the day: (workout id, schedule id).

    Each write is kept on the operation's row the moment Garmin takes it, so a
    retry of the same id carries on from there: a workout already made is
    scheduled rather than made again, and one already scheduled is left alone.
    """
    if made.get("workout_id") and made.get("schedule_id"):
        return made["workout_id"], made["schedule_id"]
    if made.get("workout_id"):
        return made["workout_id"], await _schedule(op_id, made["workout_id"], day, person)
    steps = _final_steps(name, steps)
    with _own_hand():
        created = await server_mod.create_workout(name=name[:80], steps=steps, sport="running", description=description, date=day)
    if not isinstance(created, dict) or created.get("error"):
        raise _write_failed(created if isinstance(created, dict) else {})
    schedule_id = None if created.get("schedule_error") else (created.get("scheduled") or {}).get("schedule_id")
    await store.store_async(store.native_op_made, person, op_id, created["workout_id"], schedule_id)
    if created.get("schedule_error"):
        raise _write_failed(created)
    return created["workout_id"], schedule_id


async def _schedule(op_id: str, workout_id: Any, day: str, person: str) -> Any:
    """A workout that exists put on the day, kept on the operation's row at once."""
    with _own_hand():
        scheduled = await server_mod.schedule_workout(workout_id, day)
    if not isinstance(scheduled, dict) or scheduled.get("error"):
        raise _write_failed(scheduled if isinstance(scheduled, dict) else {})
    await store.store_async(store.native_op_made, person, op_id, workout_id, scheduled.get("schedule_id"))
    return scheduled.get("schedule_id")


async def _unschedule(schedule_id: Any, on: date | None = None) -> None:
    """Off its day. `on`: the day of a session of the plan, so a past one isn't put back from the plan's history."""
    gone = await server_mod.unschedule_workout(schedule_id=schedule_id)
    if isinstance(gone, dict) and gone.get("error") and "not found" not in str(gone["error"]).lower():
        raise _write_failed(gone)
    if on:
        await plan_history.let_go(schedule_id, on.isoformat(), clock.today())


def _easy_steps(after: Mapping[str, Any], pace: tuple[int, int] | None) -> list[dict[str, Any]]:
    step: dict[str, Any] = {"type": "interval"}
    km = after.get("distanceKm")
    if km:
        step["distance_meters"] = int(round(float(km) * 1000))
    else:
        step["duration_seconds"] = 30 * 60
    if pace:
        step["pace"] = [mmss(pace[0]), mmss(pace[1])]
    return [step]


def _drop_stored(person: str, stored: Mapping[str, Any] | None, sid: str) -> None:
    if not stored:
        return
    removed = list(stored.get("removed") or [])
    if sid not in removed:
        removed = (removed + [sid])[-300:]
        store.save_native_plan(person, {**stored, "removed": removed})


async def watch_op(body: Mapping[str, Any], today: date) -> tuple[dict[str, Any], int]:
    op_id, kind, sid, day = (str(body.get(k) or "") for k in ("id", "kind", "session_id", "date"))
    if not OP_ID.fullmatch(op_id) or kind not in ("add", "replace", "remove") or not SESSION_ID.fullmatch(sid):
        raise Refused("That change isn't one Daash can send.")
    try:
        when = date.fromisoformat(day)
    except ValueError:
        raise Refused("That change has no date.") from None
    try:
        workout = _valid_workout(body.get("workout"), strict=not sid.startswith(PLAN_ISSUED))
    except Unsendable as exc:
        # Nothing claimed, nothing written: the app shows the fix and the runner sends it again.
        return {"refused": str(exc)}, 200
    if when < today - timedelta(days=1) and kind != "remove":
        raise Refused("That day has passed.")
    person = _person()
    recorded = await store.store_async(store.native_op, person, op_id)
    if recorded and recorded["result"] is not None:
        return dict(recorded["result"]), int(recorded["result"].get("_status", 200))
    if not (await store.store_async(store.claim_native_op, person, op_id, kind, sid, day)):
        # Another request is sending it now: the queue tries the same id again shortly.
        return {"error": "Still sending. Daash will check again shortly.", "watch_failed": True}, 503
    row = (await store.store_async(store.native_op, person, op_id)) or {}
    made = {"workout_id": row.get("workout_id"), "schedule_id": row.get("schedule_id")}
    try:
        result, workout_id, schedule_id = await _carry_out(person, op_id, kind, sid, when.isoformat(), workout,
                                                           made, today)
    except GarminFailed as exc:
        await store.store_async(store.release_native_op, person, op_id)
        log.info("watch op failed, retryable (%s)", str(exc)[:120])
        return {"error": "Garmin didn't take it just now. Daash will try again.", "watch_failed": True}, 502
    except Reconnect:
        await store.store_async(store.release_native_op, person, op_id)
        raise
    except Refused as exc:
        answer = {"refused": str(exc)} if exc.status == 200 else {"error": str(exc), "_status": exc.status}
        await store.store_async(store.finish_native_op, person, op_id, answer, accepted=False)
        return answer, int(answer.get("_status", 200))
    await store.store_async(store.finish_native_op, person, op_id, result, accepted=True, workout_id=workout_id, schedule_id=schedule_id)
    if kind != "remove":
        app_mod._watch_sent("native_app", 1)
    return result, 200


def _moving(op_id: str) -> bool:
    """An operation of a move or a swap: a session going from one day to another."""
    return op_id.startswith(("move:", "swap:"))


async def _carry_out(person: str, op_id: str, kind: str, sid: str, day: str, workout: Mapping[str, Any] | None,
                     made: Mapping[str, Any], today: date) -> tuple[dict[str, Any], Any, Any]:
    plan = await _plan(today)
    s = plan.by_id(sid)
    stored = plan.stored
    _note_edit(person, plan, op_id.split("@")[0], day, today)
    already_on = kind != "remove" and bool(made.get("workout_id") and made.get("schedule_id"))
    if already_on and (s is None or s["source"] == "stored"):
        # A retry of an add or replace whose new workout is already on the day, with nothing
        # of the old session left on Garmin to take off: done, nothing written again.
        if s is not None and kind == "replace":
            _drop_stored(person, stored, sid)
        return {"synced": False}, made["workout_id"], made["schedule_id"]
    if s is None and sid.startswith("g"):
        # Moved by the app before: Garmin gave the session a new schedule id on its new day, and the app
        # may still name it by the old one (it hasn't read the plan since, or it's an Undo). The old id
        # means the session it became, so moving it again takes that one off rather than leaving it.
        # Only where that reading is the one meant: a remove on the day the session was moved to, or
        # another move of it to a new day. A late retry of the first move's own remove (its old day) is not.
        moved = await store.store_async(store.native_last_added, person, sid)
        if moved and moved.get("schedule_id") and (
                (kind == "remove" and moved.get("day") == day) or (kind == "add" and _moving(op_id) and moved.get("day") != day)):
            s = plan.by_id(f"g{moved['schedule_id']}")
    if s is None and sid.startswith("g"):
        # Taken off the calendar by an earlier step of the same change (a move is a remove, then an add).
        gone = await store.store_async(store.native_last_removed, person, sid)
        if gone:
            s = {"id": sid, "source": "garmin", "workout_id": gone["workout_id"], "schedule_id": None, "label": None,
                 "type": "other", "done": False}
    taken_off = False
    if s is None and (sid.startswith("ob-") or sid.startswith("p")) and stored:
        s = next((x for x in _stored_sessions(person, {**stored, "removed": []}) if x["id"] == sid), None)
        taken_off = s is not None
        if s and kind == "remove":
            return {"synced": False}, None, None
    if s is not None and s.get("done") and kind != "remove":
        raise Refused("That session is already done.")

    if kind == "remove":
        if s is None:
            return {"synced": False}, None, None
        if s["source"] == "stored":
            _drop_stored(person, stored, sid)
            return {"synced": False}, None, None
        if s.get("schedule_id"):
            await _unschedule(s["schedule_id"], s["date"])
        return {"synced": False}, s.get("workout_id"), s.get("schedule_id")

    label = (s or {}).get("label")
    if kind == "add":
        if workout is not None:
            if s is not None and s["source"] == "stored" and sid.startswith("ob-") and not taken_off:
                # The reveal's week 1 goes as issued. A session already taken off by an earlier op of the
                # same change is the editor's move of it (a remove, then an add on the new day, possibly
                # with edited steps): the add is checked as any workout is, not against what was issued,
                # so the remove is never left standing alone.
                issued = s["workout"]
                if not _same_steps(workout.get("steps"), issued["steps"]):
                    raise Refused("This workout doesn't match your plan. Make the plan again, then send it.")
            if sid.startswith(PLAN_ISSUED):
                _strict_gate(workout, s["workout"] if s is not None and s["source"] == "stored" and not taken_off else None)
            name = training_plan.tagged(str(workout["name"]), label) if label else str(workout["name"])
            wid, sched = await _make(op_id, name, workout["steps"], workout.get("description"), day, person, made)
            return {"synced": False}, wid, sched
        if s is None:
            raise Refused(EXPIRED, 200)
        if s["source"] == "stored":
            w = s["workout"]
            wid, sched = await _make(op_id, training_plan.tagged(w["name"], label), w["steps"], None, day,
                                     person, made)
            return {"synced": False}, wid, sched
        if not s.get("workout_id"):
            raise Refused("That session has no workout to send.")
        if _moving(op_id) and not made.get("schedule_id") and s["source"] == "garmin" and s.get("schedule_id") \
                and isinstance(s.get("date"), date) and s["date"].isoformat() == day:
            # Moved to the day it's already on (an Undo that overtook its move): nothing to write, never a second copy.
            return {"synced": False}, s["workout_id"], None
        sched = made.get("schedule_id") or await _schedule(op_id, s["workout_id"], day, person)
        if _moving(op_id) and s["source"] == "garmin" and s.get("schedule_id") and s.get("schedule_id") != sched \
                and isinstance(s.get("date"), date) and s["date"].isoformat() != day and not s.get("done"):
            # A move's add with the session still on its old day: its remove never reached Garmin (it failed,
            # or is still waiting to be tried). Take the old one off now, so a move never leaves the session
            # on both days; if Garmin won't, the new one comes back off and the move is refused whole.
            await _old_off(person, stored, s, sched)
        return {"synced": False}, s["workout_id"], sched

    # replace: a new version of the session on its day, then the old one off.
    if s is None:
        raise Refused(EXPIRED, 200)
    if not label and s["source"] == "garmin" and s.get("workout_id"):
        # The new version keeps the plan's tag, so it stays in its plan.
        try:
            label = training_plan.label_of(str((await app_mod._workout(s["workout_id"]) or {}).get("workoutName") or ""))
        except Exception:  # noqa: BLE001 - untagged is still the right workout
            label = None
    pid = op_id.split("@")[0]
    if already_on:
        # The new version went on in an earlier try: only the old one is left to take off.
        name, steps, description = "", [], None
    elif workout is not None:
        if sid.startswith(PLAN_ISSUED):
            _strict_gate(workout, s["workout"] if s["source"] == "stored" else None)
        name, steps, description = str(workout["name"]), workout["steps"], workout.get("description")
    elif pid.startswith("adjust:"):
        return await _adjust(person, op_id, pid, plan, s, day, label, made, today)
    else:
        issued = _issued(person, pid)
        line = next((o for o in (issued or {}).get("ops") or [] if o.get("sessionId") == sid and o.get("kind") == "replace"
                     and o.get("date") == day), None)
        if not line or not line.get("after"):
            raise Refused(EXPIRED, 200)
        after = line["after"]
        if after.get("distanceKm") is not None and not after.get("distanceKm"):
            # Nothing left of it that day: taken off, nothing made in its place.
            if s["source"] == "garmin" and s.get("schedule_id"):
                await _unschedule(s["schedule_id"], s["date"])
            elif s["source"] == "stored":
                _drop_stored(person, stored, sid)
            return {"synced": False}, s.get("workout_id"), s.get("schedule_id")
        zones, _ = _zones(plan)
        pace = s.get("pace") or (zones or {}).get("easy") if after.get("type") in ("easy", "recovery") else None
        name, steps, description = str(after.get("title") or "Easy run"), _easy_steps(after, pace), None
    if label:
        name = training_plan.tagged(name, label)
    wid, sched = await _make(op_id, name, steps, description, day, person, made)
    await _old_off(person, stored, s, sched)
    return {"synced": False}, wid, sched


async def _old_off(person: str, stored: Mapping[str, Any] | None, s: Mapping[str, Any], sched: Any) -> None:
    """A replace's second write: the old version off, once the new one is on its day."""
    if s["source"] == "stored":
        _drop_stored(person, stored, s["id"])
    elif s.get("schedule_id"):
        try:
            await _unschedule(s["schedule_id"], s["date"])
        except Refused as exc:
            # Garmin won't take the old one off: take the new one back off too, so the
            # calendar is as it was rather than holding both.
            await _undo(sched, str(exc))
            raise Refused(f"Garmin didn't take the old session off, so nothing changed. {exc}", 200) from None
        # A stored session sent earlier shows from Garmin only while Garmin has one with its day and
        # title (Plan). The new version has another title, so the stored one would come back as a
        # second, unsent session on the day: it's replaced too.
        _drop_stored_twin(person, stored, s)


def _drop_stored_twin(person: str, stored: Mapping[str, Any] | None, s: Mapping[str, Any]) -> None:
    if not stored or not isinstance(s.get("date"), date):
        return
    twin = next((x for x in _stored_sessions(person, stored)
                 if x["date"] == s["date"] and app_mod._display(x["title"]) == s.get("title")), None)
    if twin:
        _drop_stored(person, stored, twin["id"])


async def _adjust(person: str, op_id: str, pid: str, plan: Plan, s: Mapping[str, Any], day: str, label: str | None,
                  made: Mapping[str, Any], today: date) -> tuple[dict[str, Any], Any, Any]:
    """Easier/Harder, confirmed: the session with its paces stepped goes on its day, then the old one off.

    The same numbers the app showed: paces(basis, step=n) for each pace target in a zone. Kept
    on the operation's row as each write lands, as every replace is, so a retry carries on.
    """
    if not isinstance(s.get("date"), date):
        raise Refused(EXPIRED, 200)   # taken off the calendar already
    m = ADJUST_ID.fullmatch(pid)
    if not m or m.group(1) != s["id"] or day != s["date"].isoformat():
        raise Refused(NOT_SENDABLE)
    if s["source"] == "stored" and plan.by_id(s["id"]) is None and not made.get("workout_id"):
        # Found only by the lookup that ignores the plan's removed list: this session was already
        # replaced (an earlier Easier/Harder, say) or sent and now shows from Garmin. Stepping it
        # again would put a second copy on the day.
        raise Refused(EXPIRED, 200)
    n = int(m.group(2))
    zones, _ = _zones(plan)
    basis = (plan.stored or {}).get("basis")
    parts = await _workout_parts(plan, s)
    if not _adjustable(s, parts, _step_rows(parts, zones), zones, today, basis):
        raise Refused(NO_PACES, 200)
    stepped = pace_engine.paces(basis["raceKm"], basis["raceSeconds"], step=n).zones
    name = _adjusted_name(s["title"], n, label)
    if s["source"] == "stored":
        steps, changed = _restep_plan_steps(s["workout"]["steps"], zones, stepped)
        if not changed:
            raise Refused(NO_PACES, 200)
        wid, sched = await _make(op_id, name, steps, _adjusted_description(None, n, basis), day, person, made)
    else:
        copy, changed = _restep_garmin_workout(parts["workout"], zones, stepped)
        if not changed:
            raise Refused(NO_PACES, 200)
        copy["workoutName"] = name
        copy["description"] = _adjusted_description(parts["workout"].get("description"), n, basis)
        wid, sched = await _make_copy(op_id, copy, day, person, made)
    await _old_off(person, plan.stored, s, sched)
    app_mod._track("native_adjust_sent", {"step": n, "source": s["source"]})
    return {"synced": False}, wid, sched


async def _make_copy(op_id: str, workout: dict[str, Any], day: str, person: str,
                     made: Mapping[str, Any]) -> tuple[Any, Any]:
    """_make's twin for a Garmin workout's own JSON: uploaded, kept on the row at once, then scheduled."""
    if made.get("workout_id") and made.get("schedule_id"):
        return made["workout_id"], made["schedule_id"]
    if made.get("workout_id"):
        return made["workout_id"], await _schedule(op_id, made["workout_id"], day, person)
    try:
        uploaded = await server_mod._call(lambda c: c.upload_workout(workout)) or {}
    except Exception as exc:  # noqa: BLE001 - sorted into reconnect, a refusal or a retry
        _raise_for(exc)
    new_id = uploaded.get("workoutId") or uploaded.get("id") if isinstance(uploaded, Mapping) else None
    if not new_id:
        raise GarminFailed("Garmin returned no workout id.")
    await store.store_async(store.native_op_made, person, op_id, new_id, None)
    return new_id, await _schedule(op_id, new_id, day, person)


async def _undo(schedule_id: Any, why: str) -> None:
    """Take a workout this operation scheduled back off. Worth retrying if Garmin hiccups."""
    if not schedule_id:
        return
    try:
        await _unschedule(schedule_id)
    except Refused:
        log.warning("watch op: the new version stayed on next to the old one (%s)", why[:120])
        raise Refused("Garmin added the new version but didn't take the old session off. "
                      "Remove the one you don't want in Garmin Connect.", 200) from None


async def watch_synced(body: Mapping[str, Any]) -> dict[str, Any]:
    ids = [i for i in body.get("ids") or [] if isinstance(i, str)][:200]
    accepted = await store.store_async(store.native_ops_accepted, _person(), ids)
    if not accepted:
        return {"synced": []}
    synced = _synced_at(await _device())
    if not synced:
        return {"synced": []}
    at = synced.timestamp()
    return {"synced": [i for i in ids if i in accepted and accepted[i] <= at]}


# -- onboarding -----------------------------------------------------------------------------

async def import_runs(today: date) -> dict[str, Any]:
    start = today - timedelta(days=IMPORT_DAYS)
    try:
        acts = await _activities(start, today)
    except Exception as exc:  # noqa: BLE001 - sorted into reconnect or a retry
        _raise_for(exc)
    runs = []
    for a in acts:
        started = _start_of(a)
        if not started or not _is_run(a) or not a.get("distance") or not a.get("duration"):
            continue
        runs.append(onboarding.RecentRun(day=started.date(), km=float(a["distance"]) / 1000, secs=float(a["duration"]),
                                         race=_run_type(a) == "race", name=str(a.get("activityName") or "")))
    return onboarding.import_summary(runs, today)


def _number(value: Any, lo: float, hi: float, words: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
        raise Refused(words)
    return float(value)


def _plan_inputs(body: Mapping[str, Any], today: date) -> tuple[dict, dict, dict | None, str]:
    answers, basis, goal = body.get("answers"), body.get("basis"), body.get("goal")
    if not isinstance(answers, dict) or not isinstance(basis, dict):
        raise Refused("Answer the questions first.")
    level = answers.get("level", "regular")
    if level not in LEVELS:
        raise Refused("Choose how long you've been running.")
    clean = {"avg_km": _number(answers.get("avg_km"), 0, 250, "Weekly distance should be between 0 and 250 km."),
             "longest_km": _number(answers.get("longest_km"), 0, 100, "Your longest run should be between 0 and 100 km."),
             "days": int(_number(answers.get("days"), 2, 7, "Choose between 2 and 7 days a week.")), "level": level}
    easy = basis.get("easy")
    if easy is not None and not (isinstance(easy, list) and len(easy) == 2
                                 and all(isinstance(x, (int, float)) and 120 <= x <= 1200 for x in easy)):
        raise Refused("The easy pace range isn't readable.")
    race_date = basis.get("raceDate")
    if race_date is not None:
        try:
            # Stored as its calendar day, whatever it was sent as (a missing or odd spelling is refused).
            race_date = _iso_day(race_date).isoformat()
        except ValueError:
            raise Refused("The race date isn't a date.") from None
    clean_basis = {"raceKm": _number(basis.get("raceKm"), 1, 100, "The race distance should be between 1 and 100 km."),
                   "raceSeconds": _number(basis.get("raceSeconds"), 180, 86400, "The race time isn't readable."),
                   "raceDate": race_date, "easy": [int(x) for x in easy] if easy else None, "assumed": bool(basis.get("assumed"))}
    clean_goal = None
    if goal is not None:
        if not isinstance(goal, dict):
            raise Refused("The goal isn't readable.")
        try:
            # A calendar date only. A timestamp ("2027-04-24T23:00:00.000Z": a British Summer Time midnight
            # in UTC) is refused here, never cut to its date, which would be the day before.
            when = _iso_day(goal.get("date"))
        except ValueError:
            raise Refused("Choose the race's date.") from None
        if when <= today:
            raise Refused("Choose a race date after today.")
        if (when - today).days > MAX_GOAL_DAYS:
            raise Refused(f"Choose a race in the next {training_plan.MAX_WEEKS_AHEAD} weeks.")
        name = str(goal.get("name") or "").strip()[:40] or "Race"
        target = goal.get("target")
        if target is not None and (not isinstance(target, str) or not re.fullmatch(r"\d{1,2}(:\d{2}){1,2}", target.strip())):
            raise Refused("Write the target time like 3:15 or 45:00.")
        clean_goal = {"kind": "race", "name": name, "date": when.isoformat(),
                      "km": _number(goal.get("km"), 1, 250, "The race distance should be between 1 and 250 km."),
                      "target": target.strip() if target else None}
    return clean, clean_basis, clean_goal, level


async def make_plan(body: Mapping[str, Any], today: date, coach: bool = False) -> dict[str, Any]:
    answers, basis, goal, level = _plan_inputs(body, today)
    try:
        shown = onboarding.reveal(answers, basis, today, goal, level=level)
    except plan_builder.BuildError as exc:
        raise Refused(str(exc)) from None
    week1 = shown.get("week1") or []
    first = date.fromisoformat(week1[0]["date"]) if week1 else today
    last = date.fromisoformat(goal["date"]) if goal else first + timedelta(weeks=sum(p["weeks"] for p in shown["phases"]))
    try:
        taken = set(training_plan.plans_in(await server_mod._plan_calendar(first, last)))
    except Exception as exc:  # noqa: BLE001 - a busy calendar is sorted into reconnect or a retry
        _raise_for(exc)
    label = app_mod._free_label(goal["name"] if goal else "Fitness", taken)
    person = _person()
    weeks = sum(p["weeks"] for p in shown["phases"])
    made_at = int(time.time() * 1000)
    # The plan object carries its id from here on: the same object Plan and Today give.
    shown = {**shown, "plan": {**shown["plan"], "id": f"{label}-{made_at}"}}
    (await store.store_async(store.save_native_plan, person, {
        "answers": answers, "basis": basis, "goal": goal, "level": level, "made_on": today.isoformat(),
        "made_at": made_at, "label": label, "starts": shown["starts"], "weeks": weeks,
        "reveal": {k: shown.get(k) for k in ("kicker", "title", "phases", "predicted", "target", "startKm", "peakKm", "starts")},
        "removed": [],
    }))
    # A new plan of record: no week of it has been changed yet.
    prefs = await store.store_async(store.native_prefs, person)
    if prefs.get("edited"):
        await store.store_async(store.save_native_prefs, person, {k: v for k, v in prefs.items() if k != "edited"})
    if coach:
        # Shown once and never asked for again, so the line is made now or not at all; the
        # stored reveal above stays without it.
        shown = {**shown, "coachNote": await _coach_line("reveal", _reveal_coach_inputs(shown, answers))}
    return shown


# -- runs -----------------------------------------------------------------------------------

def _samples(recording: Any) -> list[postrun.Sample]:
    cols = stream.parse_stream(recording)
    dist = cols.get("sumDistance") or []
    secs = cols.get("sumDuration") or cols.get("sumElapsedDuration") or cols.get("sumMovingDuration") or []
    hr = cols.get("directHeartRate") or []
    cad = cols.get("directRunCadence") or cols.get("directDoubleCadence") or []
    ele = cols.get("directElevation") or []
    lat, lon = cols.get("directLatitude") or [], cols.get("directLongitude") or []
    out: list[postrun.Sample] = []
    last_d = -1.0
    for i in range(min(len(dist), len(secs))):
        d, t = dist[i], secs[i]
        if d is None or t is None or d < last_d:
            continue
        last_d = d

        def at(col: Sequence[Any]) -> float | None:
            return col[i] if i < len(col) else None

        out.append(postrun.Sample(t=float(t), d=float(d), hr=at(hr), cadence=at(cad), elevation=at(ele),
                                  lat=at(lat), lon=at(lon)))
    return out


LAP_KINDS = {"WARMUP": "warmup", "COOLDOWN": "cooldown", "RECOVERY": "recovery", "REST": "recovery",
             "INTERVAL": "work", "ACTIVE": "run"}


def _laps(splits: Any, interval_run: bool) -> list[postrun.Lap]:
    rows = (splits or {}).get("lapDTOs") if isinstance(splits, Mapping) else None
    out, at = [], 0.0
    for lap in rows or []:
        m = float(lap.get("distance") or 0)
        if m <= 0:
            continue
        kind = LAP_KINDS.get(str(lap.get("intensityType") or "").upper(), "run")
        if kind == "work" and not interval_run:
            kind = "strides" if m < 200 else "run"
        out.append(postrun.Lap(kind=kind, start_d=at, end_d=at + m))
        at += m
    return out


async def run_payload(activity_id: int, coach: bool = False, today: date | None = None) -> dict[str, Any]:
    activity, splits, recording, zones = await asyncio.gather(
        server_mod._call(lambda c: c.get_activity(activity_id)),
        server_mod._call(lambda c: c.get_activity_splits(activity_id)),
        server_mod._call(lambda c: c.get_activity_details(activity_id, 2000, 4000)),
        server_mod._call(lambda c: c.get_activity_hr_in_timezones(activity_id)), return_exceptions=True)
    if isinstance(activity, BaseException):
        from .session import GarminNotFound

        if isinstance(activity, GarminNotFound):
            raise Refused("That run isn't in Garmin Connect.", 404)
        _raise_for(activity)
    if not isinstance(activity, Mapping) or not activity:
        raise Refused("That run isn't in Garmin Connect.", 404)
    flat = server_mod._flat_activity(dict(activity))
    kind = str((activity.get("activityTypeDTO") or {}).get("typeKey") or flat.get("type") or "").lower()
    if not any(r in kind for r in recovery.RUNS):
        raise Refused(NOT_RUN, 404)
    # A treadmill run corrected in Garmin: its laps and recording still say what the watch first measured (Dec 26).
    corrected = calibrated.indoor_metres(activity)
    splits = calibrated.laps(splits, corrected)
    if corrected:
        recording = await gate_mod.gate.cpu(calibrated.recording, recording, corrected)
    # Parses the recording: on the pool's threads, not the event loop (Dec 13).
    samples = await gate_mod.gate.cpu(_samples, None if isinstance(recording, BaseException) else recording)
    if len(samples) < 2:
        raise Refused("This run has no recording to show.", 404)
    summary = activity.get("summaryDTO") or {}
    start_text = str(summary.get("startTimeLocal") or "")
    try:
        start = datetime.fromisoformat(start_text.replace(" ", "T").split(".")[0]) if start_text else _now()
    except ValueError:
        start = _now()
    try:
        plan = await _plan(today or clock.today())
    except Exception:  # noqa: BLE001 - the run reads without its plan
        plan = None
    matched = next((s for s in (plan.sessions if plan else []) if s.get("activity_id") == activity_id), None)
    rtype = (matched or {}).get("type") or _run_type({"activityName": activity.get("activityName"),
                                                      "locationName": activity.get("locationName"),
                                                      "eventType": activity.get("eventTypeDTO")})
    planned = None
    if matched:
        pace = _pace_range((matched.get("garmin") or {}).get("target"))
        planned = postrun.Planned(distance_km=(matched.get("garmin") or {}).get("planned_km"), pace=pace)
    zone_rows = [] if isinstance(zones, BaseException) else (zones or [])
    zone_seconds = [float(z.get("secsInZone") or 0) for z in sorted(
        (z for z in zone_rows if isinstance(z, Mapping)), key=lambda z: z.get("zoneNumber") or 0)][:5]
    run = postrun.Run(id=str(activity_id), start=start, type=rtype if rtype != "rest" else "easy",
                      title=app_mod._display((matched or {}).get("title") or activity.get("activityName") or "Run"),
                      samples=samples, laps=_laps(None if isinstance(splits, BaseException) else splits,
                                                  rtype in ("intervals", "tempo")),
                      zone_seconds=zone_seconds if any(zone_seconds) else (), planned=planned,
                      session_id=(matched or {}).get("id"))
    vm = postrun.view(run)
    if coach:
        # A run never changes, so its debrief is kept for a month once made.
        text = await _coach_line("run", _run_coach_inputs(vm), scope=str(activity_id))
        vm["coach"] = {"debrief": text} if text else None
    return vm


# What Activities calls each sport that isn't a run (training_plan.activity_kind).
SPORT_LABELS = {"ride": "Ride", "swim": "Swim", "strength": "Strength", "walk": "Walk", "hike": "Hike", "yoga": "Yoga",
                "pilates": "Pilates", "hiit": "HIIT", "cardio": "Cardio"}


def _other_row(a: Mapping[str, Any], start: datetime) -> dict[str, Any]:
    """Activities' row for a ride, swim, gym session or any other sport: its own figures, and no run screen to open
    (opens False). A swim's distance is in its pool's unit, as swimmers count it."""
    key = str((a.get("activityType") or {}).get("typeKey") or "").lower()
    kind = training_plan.activity_kind(key)
    label = SPORT_LABELS.get(kind) or key.replace("_", " ").strip().capitalize() or "Activity"
    metres, seconds = float(a.get("distance") or 0), float(a.get("duration") or 0)
    swam = None
    if kind == "swim" and metres > 0:
        found = swimming.pool(a) if swimming.is_pool(key) else None
        yards = bool(found and found[1] == "yd")
        swam = f"{round(metres / swimming.YARD_IN_METRES if yards else metres):,} {'yd' if yards else 'm'}"
    far = metres > 0 and kind not in ("swim", "strength", "yoga", "pilates", "hiit", "cardio")
    return {"id": str(a["activityId"]), "date": start.date().isoformat(), "when": _run_when(start), "typeLabel": label,
            "type": "strength" if kind == "strength" else "other", "sport": kind, "opens": False,
            "title": app_mod._display(a.get("activityName") or label),
            "totalKm": round(metres / 1000, 1) if far else None, "duration": mmss(seconds) if seconds else None,
            **({"distance": swam} if swam else {})}


def _run_when(start: datetime) -> str:
    return f"{DAYS[start.weekday()]} {short_date(start.date())} · {start:%H:%M}"


async def run_list(today: date, every_sport: bool = False) -> list[dict[str, Any]]:
    """The last 12 weeks, newest first. Runs only, as Progress and apps before Dec 26 read it; every_sport adds the
    rides, swims, gym sessions and the rest for Activities."""
    since = today - timedelta(weeks=12)
    return run_rows(await (_activities(since, today) if every_sport else _runs_since(since, today)))


def run_rows(activities: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Activities as the list draws them, newest first."""
    out = []
    for a in sorted(activities, key=lambda a: str(a.get("startTimeLocal") or ""), reverse=True):
        start = _start_of(a)
        if not start or not a.get("activityId"):
            continue
        if not _is_run(a):
            out.append(_other_row(a, start))
            continue
        kind = _run_type(a)
        # "date" (additive): the run's own day, so the app can put it in its week (Progress's weekly volume).
        out.append({"id": str(a["activityId"]), "date": start.date().isoformat(),
                    "when": _run_when(start),
                    "typeLabel": postrun.TYPE_LABELS.get(kind, "Run"), "type": kind,
                    "title": app_mod._display(a.get("activityName") or "Run"),
                    "totalKm": round(float(a.get("distance") or 0) / 1000, 1),
                    "duration": mmss(float(a.get("duration") or 0)),
                    **_run_effort(a)})
    return out


def _run_effort(a: Mapping[str, Any]) -> dict[str, Any]:
    """Progress's tiles (Dec 22, additive): the run's moving seconds, its average heart rate, and its time in
    each of the five heart-rate zones, each only when the source gives it. Garmin's list rows carry all three;
    Intervals.icu gives the average heart rate; a manual run gives none. The app leaves out what isn't sent."""
    out: dict[str, Any] = {}
    seconds = a.get("movingDuration") or a.get("duration")
    if isinstance(seconds, (int, float)) and seconds > 0:
        out["seconds"] = round(float(seconds))
    hr = a.get("averageHR")
    if isinstance(hr, (int, float)) and 60 <= hr <= 230:
        out["avgHr"] = round(float(hr))
    zones = [a.get(f"hrTimeInZone_{n}") for n in range(1, 6)]
    if all(isinstance(z, (int, float)) and z >= 0 for z in zones) and sum(zones) > 0:
        out["zones"] = [round(float(z)) for z in zones]
    return out


# -- connections ----------------------------------------------------------------------------

PROVIDERS = ("garmin",)


# Heart rate zones and threshold pace change rarely: read at most this often for You.
TRAINING_MEMORY = 3600


async def _you_training() -> dict[str, Any]:
    """You's Training settings from Garmin: each zone's lower bound, and threshold pace with the day Garmin set it.
    Two reads, not get_fitness's eleven. What Garmin doesn't have is left out, and the app then says "From Garmin"."""
    hr, lactate = await asyncio.gather(
        server_mod._read(("you_hr_zones",), TRAINING_MEMORY, lambda c: c.get_heart_rate_zones()),
        server_mod._read(("you_lactate",), TRAINING_MEMORY, lambda c: c.get_lactate_threshold(latest=True)),
        return_exceptions=True)
    zones = (None if isinstance(hr, BaseException) else zones_mod.heart_rate(hr, "running")) or {}
    found = (lactate.get("speed_and_heart_rate") if isinstance(lactate, Mapping) else None) or {}
    speed = metrics.threshold_speed(found.get("speed"))
    as_of = app_mod._day_of(found.get("calendarDate")) if speed else None
    return {k: v for k, v in {
        "zones": [z["bpm"][0] for z in zones.get("zones") or []] or None,
        "thresholdPace": round(1000 / speed) if speed else None,
        "thresholdUpdated": as_of.isoformat() if as_of else None,
    }.items() if v is not None}


async def _you_profile(token: str) -> dict[str, Any] | None:
    """Who is signed in, as the web app's You names them: the crew's name for them, else Garmin's first name, else
    the masked email; and the month they joined."""
    user = await store.store_async(store.get_user, token) if token else None
    if user is None:
        return None
    name = ""
    if app_mod.crews.available() and app_mod.crews.in_crew():
        with contextlib.suppress(Exception):
            week = app_mod.crews.week(today=clock.today())
            name = next((m.get("name") for m in week.get("members") or [] if m.get("you")), None) or ""
    if not name:
        with contextlib.suppress(Exception):
            full = await server_mod._call(lambda c: getattr(c, "full_name", None))
            name = full if isinstance(full, str) else ""
    name = name.split()[0] if name.split() else user.email_masked
    since = datetime.fromtimestamp(user.created_at, tz=clock.zone() or timezone.utc)
    return {"name": name, "since": since.strftime("%Y-%m")}


async def _you_assistants(token: str) -> list[dict[str, Any]]:
    """Claude and ChatGPT, each connected or not, as on the web app's You."""
    from . import oauth

    apps = {oauth.app_for_client(c) for c in await store.store_async(store.clients_for, token)} if token else set()
    return [{"name": name, "connected": name in apps} for name in ("Claude", "ChatGPT")]


async def _you_goal(today: date) -> dict[str, Any] | None:
    """The leading plan's goal race while it is ahead: {name, date, target}. None when there is none. The plan is
    the one Plan shows (_summary), without the race prediction that needs another read."""
    plan = await _plan(today, remember=True)
    if plan.leading == "stored":
        goal = plan.lead.get("goal") or {}
    else:
        goal = plan_frame.season_goal(plan.season) or {}
    day = plan_frame.race_day(goal.get("date"))
    if not day or day < today:
        return None
    found = _goal_km(plan)
    target = found[2] if found else goal.get("target")
    return {"name": goal.get("name") or (found[1] if found else None) or "Goal race", "date": day.isoformat(),
            **({"target": str(target)} if target else {})}


async def connections_payload(today: date) -> dict[str, Any]:
    """Connections, and what You shows above and around it. Each of You's parts is left out when it can't be read:
    the app then hides it or says "From Garmin", and the connections still come."""
    from . import official

    token = official.current() or ""
    parts = {"profile": _you_profile(token), "assistants": _you_assistants(token), "goalRace": _you_goal(today)}
    if not server_mod._on_intervals():
        parts["training"] = _you_training()
    view, *found = await asyncio.gather(_connections(today, token), *parts.values(), return_exceptions=True)
    if isinstance(view, BaseException):
        raise view
    for key, value in zip(parts, found):
        if isinstance(value, BaseException):
            log.info("You's %s not read (%s)", key, type(value).__name__)
        elif value is not None or key == "goalRace":   # null: no goal race, so You offers to set one
            view[key] = value
    if app_mod.builds_here():
        view["canBuild"] = True   # Dec 30: Set one opens the plan builder
    return view


async def _connections(today: date, token: str) -> dict[str, Any]:
    from . import official

    person = _person()
    device, acts = await asyncio.gather(_device(), _activities(today - timedelta(days=30), today), return_exceptions=True)
    gone = False
    if isinstance(acts, BaseException):
        try:
            _raise_for(acts)
        except Reconnect:
            gone, acts = True, []
        except GarminFailed:
            acts = []
    device = device if isinstance(device, dict) else {}
    alone = not (await store.store_async(store.has_connect, token))
    send = official.can_write(token) if alone else True
    prefs = await store.store_async(store.native_prefs, person)
    activities = []
    for a in acts or []:
        start = _start_of(a)
        if start and a.get("activityId"):
            activities.append(Activity(id=str(a["activityId"]), provider="garmin",
                                       start=start.replace(tzinfo=timezone.utc), distance_m=float(a.get("distance") or 0),
                                       duration_s=float(a.get("duration") or 0)))
    # Garmin's times are the watch's local time: every time here is that wall
    # clock, labelled UTC, so they compare with each other and nothing shifts.
    synced = _synced_at(device)
    garmin = connections.Connection(key="garmin", name="Garmin", route="direct", state="reconnect" if gone else "live",
                                    activities=True, sleep=True, hrv=True, send=bool(send),
                                    device=device.get("lastUsedDeviceName"),
                                    last_sync=synced.replace(tzinfo=timezone.utc) if synced else None, reconnect_url=None)
    now = _now().replace(tzinfo=timezone.utc)
    kept = [tuple(p) for p in prefs.get("kept_apart") or [] if isinstance(p, list) and len(p) == 2]
    if server_mod._on_intervals():
        return await _intervals_connections(acts if isinstance(acts, list) else [], gone, now, kept, prefs)
    view = connections.view([garmin], prefs.get("priority") or ["garmin"], activities, now,
                            kept_apart=kept, coming=[str(c) for c in prefs.get("coming") or []][:20])
    if garmin.device or synced:
        # The watch's own time as it reads there, with no offset: the app prints it as written.
        view["providers"][0]["sync"] = {"device": garmin.device,
                                        "syncedAt": synced.strftime("%Y-%m-%dT%H:%M") if synced else None}
    return view


async def _intervals_connections(acts: list[Mapping[str, Any]], gone: bool, now: datetime,
                                 kept: list[tuple[Any, ...]], prefs: Mapping[str, Any]) -> dict[str, Any]:
    """You and Connections for an Intervals.icu-only account (Dec 19): its one connection is Intervals.icu
    (named for the watch app it is fed by, "COROS via Intervals.icu"), and Training is its own settings
    there. It was a Garmin row before, for an account with no Garmin."""
    forwarding, settings = await asyncio.gather(server_mod._call(lambda c: c.forwarding()),
                                                server_mod._call(lambda c: c.run_settings()), return_exceptions=True)
    forwarding = forwarding if isinstance(forwarding, dict) else {}
    settings = settings if isinstance(settings, dict) else {}
    linked = list(forwarding.get("sends") or []) + list(forwarding.get("off") or [])
    latest = max(acts, key=lambda a: str(a.get("startTimeLocal") or ""), default={})
    activities = []
    for a in acts:
        start = _start_of(a)
        if start and a.get("activityId"):
            activities.append(Activity(id=str(a["activityId"]), provider="intervals",
                                       start=start.replace(tzinfo=timezone.utc), distance_m=float(a.get("distance") or 0),
                                       duration_s=float(a.get("duration") or 0)))
    last = _start_of(latest) if latest else None
    icu = connections.Connection(key="intervals", name=linked[0] if linked else "Intervals.icu", route="intervals",
                                 state="reconnect" if gone else "live", activities=True, sleep=True, hrv=True,
                                 send=True, device=latest.get("deviceName"),
                                 last_sync=last.replace(tzinfo=timezone.utc) if last else None, reconnect_url=None)
    view = connections.view([icu], ["intervals"], activities, now, kept_apart=kept,
                            coming=[str(c) for c in prefs.get("coming") or []][:20])
    zones = settings.get("hr_zones")
    view["training"] = {k: v for k, v in {
        "source": "Intervals.icu",
        "zonesText": intervals_mod.zones_text(zones),
        "thresholdPace": settings.get("threshold_pace_s_per_km"),
    }.items() if v is not None}
    return view


def _save_prefs(change: Mapping[str, Any]) -> None:
    person = _person()
    prefs = {**store.native_prefs(person), **change}
    if not store.save_native_prefs(person, prefs):
        raise Refused("That's more than Daash keeps. Remove some first.")


# -- removing the plan --------------------------------------------------------------------------
#
# GET /plan/remove says what Remove this plan would take off; POST /plan/remove {"confirm": "remove"} takes it off.
# It is the MCP tool remove_plan, run for every plan Daash made that is still on the person's Garmin calendar
# (sessions from today on unscheduled, their workouts deleted, past sessions kept), and the plan the app keeps
# (native_plans) forgotten. Nothing else is touched: recorded runs never, and a session Daash didn't make (one
# the runner added in Garmin Connect, a Garmin Coach plan: no Daash plan code in its name) never, so a calendar
# with only those is "nothing Daash can remove", said, with nothing removed.

REMOVE_CONFIRM = "remove"
NOTHING_TO_REMOVE = "There's no plan from Daash to remove."
NOT_FROM_DAASH = ("The sessions on your Garmin calendar weren't made by Daash, so Daash can't remove them. "
                  "Change them in Garmin Connect.")
# One removal at a time a person: a second tap while the first is still with Garmin is refused, not run twice.
REMOVING_STALE = 300
_REMOVING: dict[str, float] = BoundedDict(1000)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _coded(item: Mapping[str, Any]) -> str | None:
    return training_plan.label_of(item.get("title") or item.get("workoutName"))


async def removal_preview(today: date) -> dict[str, Any]:
    """What Remove this plan would take off, read only: remove_plan's own read for each Daash plan code."""
    person = _person()
    stored = _still_running(await store.store_async(store.native_plan, person), today)
    sessions, kept, days, codes = 0, 0, [], []
    try:
        items = await server_mod._plan_calendar(today, today + server_mod.PLAN_SCAN_AHEAD)
        ahead = [i for i in items if str(i.get("date") or "")[:10] >= today.isoformat()]
        labels = sorted({code for i in ahead if (code := _coded(i))})
        if stored and stored.get("label") and stored["label"] not in labels:
            labels.append(str(stored["label"]))
        for label in labels:
            # remove_plan's own read (the calendar months are the ones just read, from memory).
            code, plan_sessions, going = await server_mod.plan_sessions_ahead(label)
            if not going:
                continue
            codes.append(code)
            sessions += len(going)
            kept += len(plan_sessions) - len(going)
            days += [str(i["date"])[:10] for i in going]
    except (Reconnect, Refused, GarminFailed):
        raise
    except Exception as exc:  # noqa: BLE001 - Garmin's answer, typed for the app
        _raise_for(exc)
    # The stored plan's sessions from today on that aren't on Garmin yet (known there by day and name).
    on_garmin = {(str(i.get("date"))[:10], app_mod._display(training_plan.strip_tag(str(i.get("title") or ""))))
                 for i in ahead}
    planned = sum(1 for s in _stored_sessions(person, stored) if s["date"] >= today
                  and (s["date"].isoformat(), app_mod._display(s["title"])) not in on_garmin)
    others = sum(1 for i in ahead if not _coded(i))
    removable = bool(sessions or stored)
    return {
        "removable": removable,
        "reason": None if removable else ("not_daash" if others else "none"),
        "calendarSessions": sessions, "from": min(days) if days else None, "to": max(days) if days else None,
        "plannedSessions": planned, "keptPast": kept, "notFromDaash": others,
        "_labels": codes, "_stored": bool(stored),
    }


async def remove_plan(body: Mapping[str, Any], today: date) -> dict[str, Any]:
    """Remove this plan, confirmed: every Daash plan from today on, and the plan the app keeps. Idempotent."""
    if str(body.get("confirm") or "") != REMOVE_CONFIRM:
        raise Refused("Confirm to remove the plan.")
    person = _person()
    started = _REMOVING.get(person)
    if started and time.time() - started < REMOVING_STALE:
        raise Refused("Daash is already removing your plan.", 409)
    _REMOVING[person] = time.time()
    try:
        return await _remove(person, today)
    finally:
        _REMOVING.pop(person, None)


async def _remove(person: str, today: date) -> dict[str, Any]:
    found = await removal_preview(today)
    shown = {k: v for k, v in found.items() if not k.startswith("_")}
    if not found["removable"]:
        return {**shown, "removed": False,
                "message": NOT_FROM_DAASH if found["reason"] == "not_daash" else NOTHING_TO_REMOVE}
    removed, failed_sessions, failed_workouts, stopped = 0, 0, 0, False
    for label in found["_labels"]:
        try:
            gone = _checked(await server_mod.remove_plan(label, confirm=label))
        except (GarminFailed, Reconnect):
            if not removed:
                raise  # nothing came off: the app's usual error, worth trying again
            stopped = True
            break
        removed += int(gone.get("removed") or 0)
        for f in gone.get("failed") or []:
            if "workout_id" in f:
                failed_workouts += 1
            else:
                failed_sessions += 1
    if stopped:
        failed_sessions = max(found["calendarSessions"] - removed, failed_sessions)
    # The plan the app keeps goes only once Garmin's part is done, so a retry still finds what is left.
    if found["_stored"] and not failed_sessions:
        await store.store_async(store.delete_native_plan, person)
        prefs = await store.store_async(store.native_prefs, person)
        if prefs.get("edited"):
            await store.store_async(store.save_native_prefs, person, {k: v for k, v in prefs.items() if k != "edited"})
    planned = found["plannedSessions"] if not failed_sessions else 0
    partial = bool(failed_sessions or failed_workouts)
    # Counts only: no plan name, no dates, nothing about the person's training.
    app_mod._track("native_plan_removed", {k: v for k, v in {
        "sessions": removed, "planned": planned, "partial": partial or None,
        "failed": (failed_sessions + failed_workouts) or None}.items() if v is not None})
    return {**shown, "removed": True, "partial": partial, "calendarSessions": removed, "plannedSessions": planned,
            "failedSessions": failed_sessions, "failedWorkouts": failed_workouts,
            "message": _removed_words(removed, planned, failed_sessions, failed_workouts)}


def _removed_words(removed: int, planned: int, failed_sessions: int, failed_workouts: int) -> str:
    if failed_sessions:
        return (f"Garmin didn't remove {_plural(failed_sessions, 'session')} of {removed + failed_sessions}. "
                "Try again to remove the rest.")
    said = ["Plan removed."]
    if removed:
        said.append(f"{_plural(removed, 'session')} came off your Garmin calendar from today on.")
    if failed_workouts:
        said.append(f"{_plural(failed_workouts, 'workout')} stayed in your Garmin workout library.")
    said.append("Your runs and past sessions stay.")
    return " ".join(said)


# -- routes ---------------------------------------------------------------------------------

TODAY_HEADER = "x-daash-today"
ZONE_HEADER = "x-daash-timezone"


def _today(request: Request | None = None) -> date:
    """Today for this request: the phone's own date when it sends one, else its time zone, else the person's clock.

    The app sends X-Daash-Today (its local date) and X-Daash-Timezone (its IANA zone) with every call, so "today"
    on every screen is the day the phone shows (clock.person_today: the date only within a day of the server's UTC
    date, so a wrong date or anything else in the header changes nothing; then the zone; then the stored zone, or
    their watch's; then the server's own day).
    """
    if request is None:
        return clock.person_today()
    return clock.person_today(request.headers.get(TODAY_HEADER), request.headers.get(ZONE_HEADER))


def _now() -> datetime:
    """The person's wall clock, without a zone: Garmin's local times compare with it as they are."""
    zone = clock.zone()
    return datetime.now(zone).replace(tzinfo=None) if zone else datetime.now()


def _fresh(request: Request) -> bool:
    return request.headers.get("x-daash-fresh") == "1"


@mcp.custom_route(V1 + "today", methods=["GET"])
@app_mod._safe
@_typed
async def api_today(request: Request) -> Response:
    await server_mod.one_screen()
    return _json(_sourced(await today_payload(_today(request), _fresh(request), _coach_on(request))))


@mcp.custom_route(V1 + "plan", methods=["GET"])
@app_mod._safe
@_typed
async def api_plan(request: Request) -> Response:
    # A `plus` query parameter (sent by native builds up to the restyle) is accepted and ignored:
    # the payload is the same full one for everyone, with or without it.
    await server_mod.one_screen()
    return _json(_sourced(await plan_payload(_today(request), _coach_on(request))))


@mcp.custom_route(V1 + "confidence", methods=["GET"])
@app_mod._safe
@_typed
async def api_confidence(request: Request) -> Response:
    """The same goal-confidence answer the web app reads, from cached training. ?summary=1, as there: the cards' few fields."""
    from . import goal_confidence, pro

    await server_mod.one_screen()
    if request.query_params.get("summary") == "1":
        return _json(_sourced(pro.confidence_summary(_checked(await goal_confidence.payload(_today(request), wait_s=0)))))
    answer = await goal_confidence.payload(_today(request))
    if request.headers.get("x-daash-ahead") != "1":
        await store.store_async(goal_confidence.note_view, answer)
    # What Free has is the same here as in the web app; nothing on it says there is more.
    return _json(_sourced(await app_mod.confidence_for(request, _checked(answer))))


@mcp.custom_route(V1 + "confidence/target", methods=["POST"])
@app_mod._safe
@_typed
async def api_confidence_target(request: Request) -> Response:
    """The web app's confidence/target: a time, "finish", or nothing to clear it. The new answer comes back."""
    from . import goal_confidence

    target = (await _body(request)).get("target")
    if not isinstance(target, (str, type(None))):
        return _json({"error": "Write a finish time."}, 400)
    await server_mod.one_screen()
    try:
        answer = _checked(await goal_confidence.set_target((target or "")[:40], _today(request)))
        return _json(_sourced(await app_mod.confidence_for(request, answer, opened=False)))
    except coach_memory.NoteError as exc:
        return _json({"error": str(exc)}, 400)


@mcp.custom_route(V1 + "confidence/feel", methods=["POST"])
@app_mod._safe
@_typed
async def api_confidence_feel(request: Request) -> Response:
    """The web app's confidence/feel: whether the estimate feels right, and why."""
    from . import confidence_feel, goal_confidence

    body = await _body(request)
    try:
        return _json(await goal_confidence.save_feel(body.get("answer"), body.get("why"), _today(request)))
    except confidence_feel.FeelError as exc:
        return _json({"error": str(exc)}, 400)


@mcp.custom_route(V1 + "progress", methods=["GET"])
@app_mod._safe
@_typed
async def api_progress(request: Request) -> Response:
    """Everything Progress draws but goal confidence, which is read on its own: the web app reads the same."""
    from . import progress_screen

    await server_mod.one_screen()
    return progress_screen.answer(await progress_screen.payload(_today(request), _coach_on(request), await app_mod.progress_gate(request), split=False))


@mcp.custom_route(V1 + "plan/week", methods=["GET"])
@app_mod._safe
@_typed
async def api_plan_week(request: Request) -> Response:
    q = request.query_params
    await server_mod.one_screen()
    return _json(_sourced(await week_payload(q.get("start"), q.get("count"), _today(request), _coach_on(request))))


@mcp.custom_route(V1 + "plan/propose", methods=["POST"])
@app_mod._safe
@_typed
async def api_propose(request: Request) -> Response:
    body = await _body(request)
    return _json(await propose(body, _today(request), _coach_on(request, body)))


@mcp.custom_route(V1 + "plan/remove", methods=["GET"])
@app_mod._safe
@_typed
async def api_plan_remove_preview(request: Request) -> Response:
    return _json({k: v for k, v in (await removal_preview(_today(request))).items() if not k.startswith("_")})


@mcp.custom_route(V1 + "plan/remove", methods=["POST"])
@app_mod._safe
@_typed
async def api_plan_remove(request: Request) -> Response:
    return _json(await remove_plan(await _body(request), _today(request)))


@mcp.custom_route(V1 + "watch/ops", methods=["POST"])
@app_mod._safe
@_typed
async def api_watch_ops(request: Request) -> Response:
    body = await _body(request)
    answer, status = await watch_op(body, _today(request))
    return _json({k: v for k, v in answer.items() if not k.startswith("_")}, status)


@mcp.custom_route(V1 + "watch/synced", methods=["POST"])
@app_mod._safe
@_typed
async def api_watch_synced(request: Request) -> Response:
    return _json(await watch_synced(await _body(request)))


@mcp.custom_route(V1 + "onboarding/import", methods=["POST"])
@app_mod._safe
@_typed
async def api_import(request: Request) -> Response:
    return _json(await import_runs(_today(request)))


@mcp.custom_route(V1 + "onboarding/plan", methods=["POST"])
@app_mod._safe
@_typed
async def api_onboarding_plan(request: Request) -> Response:
    body = await _body(request)
    return _json(await make_plan(body, _today(request), _coach_on(request, body)))


@mcp.custom_route(V1 + "runs", methods=["GET"])
@app_mod._safe
@_typed
async def api_runs(request: Request) -> Response:
    # ?sport=all (Dec 26): Activities lists every sport. Without it the answer is runs only, as older apps expect.
    return _json(await run_list(_today(request), request.query_params.get("sport") == "all"))


@mcp.custom_route(V1 + "runs/{activity_id}", methods=["GET"])
@app_mod._safe
@_typed
async def api_run(request: Request) -> Response:
    raw = request.path_params.get("activity_id", "")
    # Dec 19: an Intervals.icu-only account's runs keep Intervals.icu's ids ("i" and digits), which the
    # run screen's analysis reads (IntervalsCalendar answers its summary and laps).
    icu = bool(re.fullmatch(r"i\d{1,19}", raw)) and bool(server_mod._on_intervals())
    if not (raw.isdigit() or icu) or len(raw) > 20:
        raise Refused("That run isn't in Garmin Connect.", 404)
    if request.query_params.get("detail") == "1":
        # 1 Dec: the run screen's analysis, the same object the web app reads (run_detail.py).
        return await run_detail_response(app_mod.activity_key(raw), _today(request), _coach_on(request),
                                         request.query_params.get("strength") == "1",
                                         request.query_params.get("ride") == "1")
    if icu:
        raise Refused("This run has no recording to show.", 404)
    return _json(await run_payload(int(raw), _coach_on(request), _today(request)))


def _sourced(body: Any) -> Any:
    """Today, Plan and a week with sourceName (Dec 19): where this account's runs come from (Garmin,
    Intervals.icu, Suunto, Polar), so the app names the right calendar and device."""
    if isinstance(body, dict):
        body.setdefault("sourceName", app_mod._source_name())
    return body


async def run_detail_response(activity_id: int | str, today: date, coach: bool = False, strength: bool = False,
                              ride: bool = False) -> JSONResponse:
    """{"id", "detail"}: what Run Detail draws. Read the way the web app's run screen is (the same
    reads, through the same caches, and no model), in the person's own unit: the app renders the
    strings and numbers it is given, so a person on miles is sent miles. The Coach's question for the
    run is in it only when the app asked for the Coach (?coach=1) and the person has it. A ride is answered
    only to an app that can draw one (?ride=1, Jan 1); an older one is told only runs open, as it always was."""
    try:
        detail = await run_detail_mod.payload(activity_id, on_ride=app_mod._ride_payload if ride else None, today=today,
                                              coach=coach, strength=strength, others=False)
    except run_detail_mod.NotARun:
        raise Refused(NOT_RUN, 404) from None
    except run_detail_mod.RunUnavailable as exc:
        from .session import GarminNotFound

        if isinstance(exc.cause, GarminNotFound):
            raise Refused("That run isn't in Garmin Connect.", 404) from None
        _raise_for(exc.cause or exc)
    if units.miles():
        detail = share_mod.miles_json(detail)
    if detail.get("ride") and not coach:
        detail = {k: v for k, v in detail.items() if k != "coach"}
    response = _json({"id": str(activity_id), "detail": detail})
    response.headers["X-Daash-Units"] = "mi" if units.miles() else "km"
    return response


@mcp.custom_route(V1 + "connections", methods=["GET"])
@app_mod._safe
@_typed
async def api_connections(request: Request) -> Response:
    return _json(await connections_payload(_today(request)))


@mcp.custom_route(V1 + "connections/priority", methods=["POST"])
@app_mod._safe
@_typed
async def api_priority(request: Request) -> Response:
    order = (await _body(request)).get("order")
    if not isinstance(order, list) or not order or any(k not in PROVIDERS for k in order) or len(set(order)) != len(order):
        raise Refused("That order names a source Daash doesn't know.")
    _save_prefs({"priority": order})
    return _json({"ok": True})


@mcp.custom_route(V1 + "connections/keep-apart", methods=["POST"])
@app_mod._safe
@_typed
async def api_keep_apart(request: Request) -> Response:
    pairs = (await _body(request)).get("pairs")
    if not isinstance(pairs, list) or len(pairs) > 200 or any(
            not isinstance(p, list) or len(p) != 2 or not all(isinstance(x, str) and 0 < len(x) <= 40 for x in p) for p in pairs):
        raise Refused("Those pairs aren't readable.")
    _save_prefs({"kept_apart": pairs})
    return _json({"ok": True})


# What a device request counts as in analytics: a known maker or app, or "other".
# The words someone typed stay in their own preferences (deleted with the account)
# and never go to analytics, whatever they wrote.
DEVICE_KINDS = (
    ("apple_health", ("apple", "healthkit")), ("health_connect", ("health connect", "google fit")),
    ("coros", ("coros",)), ("suunto", ("suunto",)), ("polar", ("polar",)), ("wahoo", ("wahoo",)),
    ("fitbit", ("fitbit",)), ("samsung", ("samsung", "galaxy watch")), ("amazfit", ("amazfit", "zepp")),
    ("whoop", ("whoop",)), ("oura", ("oura",)), ("strava", ("strava",)), ("zwift", ("zwift",)),
    ("intervals", ("intervals.icu", "intervals icu")),
)


def device_kind(text: str) -> str:
    """A typed device name as one of DEVICE_KINDS' keys, or "other"."""
    t = re.sub(r"\s+", " ", str(text or "").lower())
    return next((key for key, words in DEVICE_KINDS if any(w in t for w in words)), "other")


@mcp.custom_route(V1 + "connections/request", methods=["POST"])
@app_mod._safe
@_typed
async def api_request(request: Request) -> Response:
    device = str((await _body(request)).get("device") or "").strip()[:40]
    if not device:
        raise Refused("Say which device.")
    person = _person()
    coming = [c for c in (await store.store_async(store.native_prefs, person)).get("coming") or [] if isinstance(c, str)]
    if device.lower() not in (c.lower() for c in coming):
        _save_prefs({"coming": (coming + [device])[-20:]})
        app_mod._track("native_device_requested", {"device": device_kind(device)})
    return _json({"ok": True})


# Deprecated (3 Dec 2026): Plus is gone and everything is free for everyone, with nothing to buy.
# Today's native app never calls this route. Native builds from before the restyle (PR #58) still do,
# and unlock their Plus screens, the Coach's daily limit and the widgets only on a tier other than
# "free" with no end date, so the answer is the one that means "unlocked, for good": tier "plus",
# no expiry, granted by the server, no product or renewal behind it. (It said "free" before, which
# kept those builds locked.) TODO(2027-03-01): remove the route, with chat_pilot.LEGACY_UNLOCKED, once
# no pre-restyle native build is in use (one release after the restyle ships); an unknown route is
# a 404 those builds read as Free, so it must not go sooner.
LEGACY_ENTITLEMENT: dict[str, Any] = {"tier": "plus", "expires_at": None, "source": "server", "since": None,
                                      "will_renew": False, "product_id": None, "deprecated": True}


@mcp.custom_route(V1 + "entitlements", methods=["GET"])
@app_mod._safe
@_typed
async def api_entitlements(request: Request) -> Response:
    return _json(dict(LEGACY_ENTITLEMENT))


@mcp.custom_route(V1 + "{rest:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def api_not_yet(request: Request) -> Response:
    return _json({"error": "Not available yet."}, 404)
