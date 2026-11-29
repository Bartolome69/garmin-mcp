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
    native_prefs      source priority, pairs kept apart, devices asked for
    _PROPOSALS        proposals issued in the last hour, bounded in memory (a few
                      a person, so one busy account only pushes out its own), so a
                      replace sent back can be checked against what was shown
    _READINESS        the day's readiness inputs, bounded in memory
    _SYNCED           the watch's last sync, for five minutes, bounded
    coach_lines       the Coach's lines and each person's daily count, bounded

The only writes to the watch are POST /app/api/v1/watch/ops, each one an
operation the person confirmed on the app's confirm sheet, carrying only what
it names. Everything else reads.

Errors the app understands: 401 signed out (SessionBinding), 409 with
code "reconnect_needed" when Garmin needs signing in again, a readable
{"error"} otherwise (4xx not worth retrying, 5xx worth it).
"""

from __future__ import annotations

import asyncio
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
from . import plan_builder, recovery, store, stream, training_plan
from . import server as server_mod
from .bounded import BoundedDict
from .domain import adjust, connections, load as load_engine, onboarding, paces as pace_engine, postrun, predict, proposal, readiness
from .domain.model import DAYS, Activity, Session, mmss, short_date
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


def _json(body: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers={"Cache-Control": "no-store", "X-Daash-Build": app_mod.APP_BUILD})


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
    sunday = monday + timedelta(days=6)
    if monday.month == sunday.month:
        return f"{monday.day} to {sunday.day} {MONTHS[sunday.month - 1]}"
    return f"{monday.day} {MONTHS[monday.month - 1]} to {sunday.day} {MONTHS[sunday.month - 1]}"


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _hm(minutes: float) -> str:
    m = int(round(minutes))
    return f"{m // 60}:{m % 60:02d}"


def _gap(minutes: float) -> str:
    m = int(round(abs(minutes)))
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 and m % 60 else f"{m // 60}h" if m >= 60 else f"{m}m"


def _secs(text: str) -> int | None:
    m = re.fullmatch(r"\s*(\d+):(\d{2})\s*", text or "")
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _pace_range(text: Any) -> tuple[int, int] | None:
    """'3:59–4:09/km' or '4:05 /km' as (fast, slow) seconds per km."""
    found = re.findall(r"(\d+:\d{2})", str(text or ""))
    if not found or "/km" not in str(text):
        return None
    values = [v for v in (_secs(f) for f in found[:2]) if v]
    return (min(values), max(values)) if values else None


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
    found = await server_mod._read(("native_activities", s, e), ACTIVITY_MEMORY,
                                   lambda c: c.get_activities_by_date(s, e))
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


def _run_type(a: Mapping[str, Any]) -> str:
    name = str(a.get("activityName") or "").lower()
    event = str((a.get("eventType") or {}).get("typeKey") or "").lower()
    if event == "race" or re.search(r"\brace\b|parkrun", name):
        return "race"
    if "long" in name:
        return "long"
    if any(w in name for w in ("tempo", "threshold")):
        return "tempo"
    if any(w in name for w in ("interval", " x ", "×", "reps")):
        return "intervals"
    return "easy"


async def _device() -> dict[str, Any]:
    """The watch and its last sync, remembered for five minutes so polling spends nothing."""
    person = _person()
    held = _SYNCED.get(person)
    if held and time.time() - held[0] < SYNC_TTL:
        return held[1]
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
        return datetime.fromtimestamp(float(ms) / 1000) if ms else None
    except (TypeError, ValueError, OSError):
        return None


# -- the stored onboarding plan -------------------------------------------------------------

def _raw_answers(stored: Mapping[str, Any]) -> dict[str, Any]:
    """What onboarding.reveal() gives plan_builder, made the same way."""
    answers = dict(stored["answers"])
    raw = {**answers, "level": answers.get("level", stored.get("level", "regular")), "long_day": 6,
           "amount": "build", "style": "balanced"}
    goal = stored.get("goal")
    if goal:
        raw["races"] = [{"name": goal["name"], "date": goal["date"], "km": goal["km"], "tier": "A"}]
        raw["goal_time"] = goal.get("target")
    else:
        raw["open_goal"] = "fit"
    return raw


def _built(person: str, stored: Mapping[str, Any]) -> Any:
    """The stored plan's weeks, re-run from its answers on the day it was made: the same plan every time."""
    key = (person, int(stored.get("made_at") or 0))
    if key not in _BUILT:
        basis = stored["basis"]
        fitness = plan_builder.Fitness(recent_race={"name": "", "date": basis.get("raceDate"), "km": basis["raceKm"],
                                                    "secs": basis["raceSeconds"]})
        _BUILT[key] = plan_builder.build(plan_builder.Answers.from_json(_raw_answers(stored)), fitness,
                                         date.fromisoformat(stored["made_on"]))
    return _BUILT[key]


def _row_view(r: Mapping[str, Any], easy: tuple[int, int]) -> dict[str, Any]:
    """A plan_builder row in the words reveal() gives week 1."""
    kind = onboarding._session_type(r["kind"], r["name"])
    km = round(r["km"], 1)
    title = plan_builder._plain(r["name"])
    title = f"Long run {km:g} km" if title == "Long run" else re.sub(r"(\d+(?:\.\d+)?)k\b", r"\1 km", title)
    z = easy if kind in ("easy", "long") else None
    return {"type": kind, "title": title, "km": km, "pace": z,
            "workout": {"schema": "daash.workout.v1", "name": title, "sport": "running", "steps": r["steps"]}}


def _stored_sessions(person: str, stored: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The stored plan's sessions, each with the id the app uses for it."""
    if not stored:
        return []
    built = _built(person, stored)
    basis = stored["basis"]
    zones = pace_engine.paces(basis["raceKm"], basis["raceSeconds"]).zones
    easy = tuple(basis["easy"]) if basis.get("easy") else zones["easy"]
    removed = set(stored.get("removed") or [])
    out = []
    for i, week in enumerate(built.weeks):
        for r in week["rows"]:
            d = r["date"]
            sid = f"ob-{d.isoformat()}" if i == 0 else f"p{stored['label']}-{d.isoformat()}"
            if sid in removed:
                continue
            v = _row_view(r, easy)
            out.append({"id": sid, "date": d, "type": v["type"], "title": v["title"], "km": v["km"], "minutes": None,
                        "pace": v["pace"], "workout": v["workout"], "done": False, "source": "stored",
                        "label": stored["label"], "week": i + 1, "phase": week.get("phase"), "status": "ahead"})
    return out


# -- one picture of the plan ----------------------------------------------------------------

class Plan:
    """Garmin's calendar and the stored onboarding plan, as one list of sessions with the app's ids."""

    def __init__(self, garmin: Mapping[str, Any], stored: Mapping[str, Any] | None, person: str, today: date) -> None:
        self.garmin = garmin or {}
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
            if s["date"] < today or (s["date"].isoformat(), app_mod._display(s["title"])) in on_garmin:
                continue
            self.sessions.append(s)
        self.sessions.sort(key=lambda s: (s["date"], s["id"]))
        self.season = app_mod._season(self.garmin) if self.garmin.get("current_plan") or self.garmin.get("upcoming_plan") else None
        # The plan made in the app, once its first weeks are on Garmin: the calendar holds only
        # the weeks sent so far, so Garmin's season would read as a block ending with them. The
        # stored plan stays the source of truth for its weeks, phases, race day and headline;
        # Garmin's calendar gives only the sessions.
        self.stored_leads = bool(stored and self.season and any(
            (b or {}).get("label") == stored.get("label") for b in self.season["blocks"]))
        if self.stored_leads:
            self.season = None

    def by_id(self, sid: str) -> dict[str, Any] | None:
        return next((s for s in self.sessions if s["id"] == sid), None)

    def on(self, d: date) -> list[dict[str, Any]]:
        return [s for s in self.sessions if s["date"] == d]

    def domain(self) -> list[Session]:
        return [Session(date=s["date"], type=s["type"], title=s["title"], distance_km=s["km"],
                        minutes=s.get("minutes"), id=s["id"]) for s in self.sessions if s["type"] != "rest"]

    def week_number(self, monday: date) -> int | None:
        n = app_mod._season_week(self.season, monday) if self.season else None
        if n:
            return n
        if self.stored:
            starts = date.fromisoformat(self.stored["starts"])
            k = (monday - _monday(starts)).days // 7 + 1
            if 1 <= k <= int(self.stored.get("weeks") or 0):
                return k
        return None

    def total_weeks(self) -> int | None:
        if self.season:
            return self.season["total"]
        return int(self.stored["weeks"]) if self.stored else None

    def phase_of(self, monday: date) -> str | None:
        found = [s.get("phase") for s in self.sessions if _monday(s["date"]) == monday and s.get("phase")]
        if found:
            return max(set(found), key=found.count)
        if self.stored and not self.season:
            # A week already sent to Garmin: its phase is the stored plan's.
            n = self.week_number(monday)
            weeks = _built(self.person, self.stored).weeks
            if n and n <= len(weeks):
                return weeks[n - 1].get("phase")
        return None

    def numbers(self) -> dict[date, int]:
        out = {}
        for s in self.sessions:
            m = _monday(s["date"])
            n = self.week_number(m)
            if n:
                out[m] = n
        return out


async def _plan(today: date) -> Plan:
    person = _person()
    garmin = _checked(await server_mod.get_plan())
    if garmin.get("source") in ("log", "none", "waiting"):
        garmin = {**garmin, "weeks": []}
    return Plan(garmin, store.native_plan(person), person, today)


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
    steps = s["workout"]["steps"]
    pace = s.get("pace")
    shape: list[dict[str, Any]] = []
    secs_total = 0.0

    def walk(items: Sequence[Mapping[str, Any]], times: int = 1) -> None:
        nonlocal secs_total
        for _ in range(times):
            for st in items:
                if st.get("type") == "repeat":
                    walk(st.get("steps") or [], int(st.get("times") or 1))
                    continue
                target = _step_pace(st) or pace or (330, 360)
                secs = st.get("duration_seconds") or (st.get("distance_meters") or 0) / 1000 * (sum(target) / 2)
                secs_total += secs or 0
                part = {"warmup": "wu", "cooldown": "cd", "recovery": "rec", "rest": "rec"}.get(st.get("type"))
                shape.append({"part": part or ("work" if st.get("pace") and s["type"] not in ("easy", "long") else "easy"),
                              "secs": secs})

    walk(steps)
    minutes = round(secs_total / 60) if secs_total else None
    return {"steps": steps, "shape": shape, "totals": {"km": s["km"], "minutes": minutes}, "format": "plan"}


def _step_pace(st: Mapping[str, Any]) -> tuple[int, int] | None:
    raw = st.get("pace")
    if isinstance(raw, (list, tuple)) and raw:
        values = [v for v in (_secs(str(x)) for x in raw) if v]
        return (min(values), max(values)) if values else None
    if isinstance(raw, str) and _secs(raw):
        v = _secs(raw)
        return (v - 5, v + 5)
    return None


def _structure(parts: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    out = []
    for seg in (parts or {}).get("shape") or []:
        if parts and parts.get("format") == "card":
            part = seg.get("part") if seg.get("part") in ("wu", "cd") else {"work": "work", "rec": "rec"}.get(seg.get("k"), "easy")
            secs = seg.get("secs") or (seg.get("km") or 0) * 330
        else:
            part, secs = seg["part"], seg.get("secs") or 0
        if secs:
            out.append({"part": part, "weight": max(1, round(secs / 60))})
    return out


def _amount(st: Mapping[str, Any]) -> str:
    if st.get("distance_meters"):
        m = float(st["distance_meters"])
        return f"{m / 1000:g} km" if m >= 1000 else f"{m:g} m"
    if st.get("duration_seconds"):
        s = int(st["duration_seconds"])
        return f"{s // 60} min" if s >= 60 and s % 60 == 0 else f"{s} s" if s < 60 else mmss(s)
    return "Lap button"


def _legend(parts: Mapping[str, Any] | None) -> list[str]:
    if not parts:
        return []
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


def _pace_words(s: Mapping[str, Any], parts: Mapping[str, Any] | None) -> str | None:
    rep = ((parts or {}).get("totals") or {}).get("rep")
    steady = s.get("type") in ("easy", "long", "recovery")
    if steady and _pace_range(s.get("target")):
        # A long run's pace is its running pace, not the range across its faster finish too.
        return pace_engine.pace_range_words(_pace_range(s.get("target")))
    if rep and rep.get("value"):
        rng = _pace_range(str(rep["value"]) + "/km")
        if rng:
            return pace_engine.pace_range_words(rng)
    rng = _pace_range(s.get("target")) if s.get("target") else None
    if rng:
        return pace_engine.pace_range_words(rng)
    if s.get("pace"):
        return pace_engine.pace_range_words(tuple(s["pace"]))
    return None


def _km_words(km: Any) -> str | None:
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
    Coach (/app/api/features answers chat for exactly them) and a provider key is set."""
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
        words = pace_engine.pace_range_words(tuple(rng))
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


def _plan_note_inputs(view: Mapping[str, Any], week: Mapping[str, Any], block: Mapping[str, Any] | None,
                      goal: str | None) -> dict[str, Any]:
    d = view["detail"]
    return {
        "session": {"type": view["type"], "typeLabel": view["typeLabel"], "title": view["title"], "sub": view["sub"],
                    "meta": d["meta"], "legend": d["legend"], "steps": _step_words(d["steps"])},
        "week": {"title": week["title"], "number": week["number"]},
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
    found = {"sleep": sleep, "hrv": hrv, "load": daily, "at": time.time()}
    _READINESS[key] = found
    return found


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
    inputs, garmin = await asyncio.gather(_readiness_inputs(today, fresh), server_mod.get_readiness(),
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

def _kicker_title(plan: Plan, today: date) -> tuple[list[str], str]:
    kicker = [_day(today)]
    n, total = plan.week_number(_monday(today)), plan.total_weeks()
    if n and total:
        kicker.append(f"Week {n} of {total}")
    if plan.garmin.get("weeks") and not plan.stored_leads and not app_mod.no_active_plan(plan.garmin, today):
        return kicker, app_mod._headline(plan.garmin, today)[1]
    if plan.stored:
        goal = plan.stored.get("goal")
        starts = date.fromisoformat(plan.stored["starts"])
        if starts > today:
            return kicker, f"Week 1 starts {_day(starts)}"
        if goal and goal.get("date") >= today.isoformat():
            days = (date.fromisoformat(goal["date"]) - today).days
            return kicker, f"{goal['name']} in {days} days" if days > 1 else f"{goal['name']} tomorrow" if days == 1 else f"{goal['name']} today"
        return kicker, f"Week {n} of {total}" if n and total else "This week"
    return kicker, "No plan on the calendar"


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


async def today_payload(today: date, fresh: bool, coach: bool = False) -> dict[str, Any]:
    plan, ready, runs, device = await asyncio.gather(
        _plan(today), _readiness_view(today, fresh), _runs_since(today - timedelta(weeks=12), today), _device(),
        return_exceptions=True)
    for found in (plan, ready):
        if isinstance(found, BaseException):
            _raise_for(found)
    runs = [] if isinstance(runs, BaseException) else runs
    synced = _synced_at(device if isinstance(device, dict) else {})
    kicker, title = _kicker_title(plan, today)
    monday = _monday(today)
    sunday = monday + timedelta(days=6)
    waiting = [s for s in plan.sessions if today <= s["date"] <= sunday and not s["done"] and s["type"] != "rest"
               and str(s.get("status") or "") not in ("missed", "skipped")]
    session = None
    if waiting:
        s = waiting[0]
        parts = await _workout_parts(plan, s)
        session = {"id": s["id"], "date": s["date"].isoformat(), "type": s["type"], "typeLabel": TYPE_LABELS[s["type"]],
                   "title": s["title"], "meta": _meta(s, parts, _when(s["date"], today)), "structure": _structure(parts),
                   "legend": _legend(parts), "watch": _watch(s, synced, today) or {"state": "not_sent", "at": None}}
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
    planned_km = sum(s["km"] or 0 for s in plan.sessions if monday <= s["date"] <= sunday and s["type"] != "rest"
                     and (s["source"] == "stored" or s.get("garmin", {}).get("planned_km")))
    if plan.garmin.get("this_week", {}).get("planned"):
        planned_km = max(planned_km, float(plan.garmin["this_week"]["planned"]))
    options = []
    if session:
        pace = _pace_words(waiting[0], None)
        what = session["title"] + (f" at {pace}" if pace and session["type"] not in ("easy", "long", "recovery") else "")
        options = [{"kind": "as_planned", "title": "Go as planned", "sub": f"{what}, as it is"},
                   {"kind": "swap", "title": "Swap a day",
                    "sub": f"Move the {SESSION_WORDS.get(session['type'], 'session')}, see the new week first"},
                   {"kind": "rest", "title": "Rest and recover", "sub": "Counts toward your active week"}]
    payload = {"date": today.isoformat(), "kicker": kicker, "title": title, "readiness": ready, "session": session,
               "week": {"doneKm": round(done_km), "plannedKm": round(planned_km), "activeWeeks": _active_weeks(runs, today),
                        "days": days},
               "options": options}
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
    return {"id": s["id"], "date": s["date"].isoformat(), "type": s["type"], "typeLabel": label, "title": s["title"],
            "sub": sub, "distanceKm": s["km"], "done": bool(s["done"]), "watch": _watch(s, synced, today), "detail": detail}


def _rest(d: date, today: date) -> dict[str, Any]:
    return {"id": f"rest-{d.isoformat()}", "date": d.isoformat(), "type": "rest", "typeLabel": "Rest", "title": "Rest",
            "sub": "Rest day", "distanceKm": None, "done": d < today, "watch": None, "detail": None}


def _block(plan: Plan, today: date) -> dict[str, Any] | None:
    total = plan.total_weeks()
    n = plan.week_number(_monday(today))
    if plan.season:
        season = plan.season
        goal = season.get("goal") or {}
        race_day = app_mod._day_of(goal.get("date")) or season["last"]
        phases = []
        for p in plan.garmin.get("phases") or []:
            starts = season["first_monday"] + timedelta(weeks=int(p.get("from_week") or 1) - 1)
            phases.append({"name": p.get("label"), "from": p.get("from_week"), "to": p.get("to_week"),
                           "starts": starts.isoformat(), "focus": p.get("label")})
        planned = {}
        for s in plan.sessions:
            planned[_monday(s["date"])] = planned.get(_monday(s["date"]), 0) + (s["km"] or 0)
        peak = max(planned.items(), key=lambda kv: kv[1]) if planned else None
        return {"title": f"{total} weeks to {goal.get('name') or 'race day'}", "raceDate": f"{DAYS[race_day.weekday()]} {short_date(race_day)}",
                "totalWeeks": total, "currentWeek": n or 0, "phases": phases,
                "now": f"Week {n} of {total} · {round(planned.get(_monday(today), 0))} km" if n else f"{total} weeks",
                "peak": f"Peak week {plan.week_number(peak[0])} · {round(peak[1])} km" if peak and plan.week_number(peak[0]) else ""}
    if plan.stored:
        stored = plan.stored
        reveal = stored.get("reveal") or {}
        starts = date.fromisoformat(stored["starts"])
        goal = stored.get("goal")
        phases, k = [], 1
        for p in reveal.get("phases") or []:
            phases.append({"name": p["label"], "from": k, "to": k + p["weeks"] - 1,
                           "starts": (_monday(starts) + timedelta(weeks=k - 1)).isoformat(), "focus": p["label"]})
            k += p["weeks"]
        race_day = date.fromisoformat(goal["date"]) if goal else _monday(starts) + timedelta(weeks=total or 1, days=-1)
        built = _built(plan.person, stored)
        week_km = [w["km"] for w in built.weeks]
        peak_i = max(range(len(week_km)), key=lambda i: week_km[i]) if week_km else 0
        return {"title": f"{total} weeks to {goal['name']}" if goal else f"{total} weeks of training",
                "raceDate": f"{DAYS[race_day.weekday()]} {short_date(race_day)}", "totalWeeks": total, "currentWeek": n or 0,
                "phases": phases,
                "now": f"Week {n} of {total} · {week_km[n - 1]} km" if n and n <= len(week_km) else f"Starts {_day(starts)}",
                "peak": f"Peak week {peak_i + 1} · {week_km[peak_i]} km" if week_km else ""}
    return None


PREDICTION_KEYS = {5.0: ("5k", "5K"), 10.0: ("10k", "10K"), 21.1: ("half_marathon", "Half marathon"),
                   42.2: ("marathon", "Marathon")}


def _goal_km(plan: Plan) -> tuple[float, str | None, str | None] | None:
    goal = (plan.stored or {}).get("goal")
    if goal:
        return float(goal["km"]), goal.get("name"), goal.get("target")
    race = next((r for r in plan.garmin.get("races") or [] if r.get("distance_km")), None)
    if race:
        return float(race["distance_km"]), race.get("name"), race.get("target")
    return None


async def _prediction(plan: Plan, today: date) -> dict[str, Any] | None:
    goal = _goal_km(plan)
    if not goal:
        return None
    km, name, target = goal
    key = min(PREDICTION_KEYS, key=lambda k: abs(k - km))
    if abs(key - km) <= 0.5:
        try:
            fitness = await server_mod.get_fitness()
        except Exception:  # noqa: BLE001 - the stored race below answers instead
            fitness = {}
        found = ((fitness or {}).get("race_predictions") or {}).get(PREDICTION_KEYS[key][0]) or {}
        secs = _seconds_of(found.get("time"))
        if secs:
            return {"race": name or PREDICTION_KEYS[key][1], "today": mmss(secs), "target": target,
                    "basis": "Garmin's race prediction"}
    basis = (plan.stored or {}).get("basis")
    if basis and not basis.get("assumed"):
        race_day = date.fromisoformat(basis["raceDate"]) if basis.get("raceDate") else today
        p = predict.predict([predict.Race(race_day, basis["raceKm"], basis["raceSeconds"])], km, today)
        if p.seconds:
            return {"race": name or f"{km:g} km", "today": mmss(p.seconds), "target": target,
                    "basis": f"From your {basis['raceKm']:g} km in {mmss(basis['raceSeconds'])}"}
    return None


async def plan_payload(today: date, coach: bool = False) -> dict[str, Any]:
    plan, device, runs = await asyncio.gather(_plan(today), _device(), _runs_since(today - timedelta(weeks=5), today),
                                              return_exceptions=True)
    if isinstance(plan, BaseException):
        _raise_for(plan)
    runs = [] if isinstance(runs, BaseException) else runs
    synced = _synced_at(device if isinstance(device, dict) else {})
    zones, basis = _zones(plan)
    this = _monday(today)
    weeks = []
    for i in range(-1, 4):
        monday = this + timedelta(weeks=i)
        n = plan.week_number(monday)
        phase = plan.phase_of(monday)
        days, done_km, planned_km, done_n, planned_n = [], 0.0, 0.0, 0, 0
        for k in range(7):
            d = monday + timedelta(days=k)
            here = [s for s in plan.on(d) if s["type"] != "rest"]
            views = await asyncio.gather(*(_session_view(plan, s, zones, synced, today) for s in here))
            for s in here:
                planned_km += s["km"] or 0
                planned_n += 1
                if s["done"]:
                    done_n += 1
                    done_km += s["km"] or 0
            days.append({"date": d.isoformat(), "dow": DAYS[d.weekday()].upper(), "day": d.day, "today": d == today,
                         "sessions": list(views) or [_rest(d, today)]})
        title = (f"Week {n}" + (f" · {phase}" if phase else "")) if n else ("This week" if i == 0 else
                                                                            "Last week" if i == -1 else f"Week of {_range_words(monday)}")
        weeks.append({"start": monday.isoformat(), "number": n or 0, "title": title,
                      "summary": f"{_range_words(monday)} · {round(done_km)} of {round(planned_km)} km · {done_n} of {planned_n} done",
                      "days": days})
    # Load: done from the runs, planned from the plan, against the plan's own weekly load.
    # Done weeks counted the way the plan's are (time by type), so both sit on one scale with the band.
    done = [Session(date=s.date(), type=_run_type(a), distance_km=float(a.get("distance") or 0) / 1000,
                    minutes=float(a.get("duration") or 0) / 60)
            for a in runs for s in [_start_of(a)] if s]
    planned = [x for x in plan.domain() if x.date >= today]
    intended = load_engine.weekly_loads(plan.domain())
    rows = load_engine.chart(today=today, done=done, planned=planned, intended=intended, numbers=plan.numbers())
    over = next((r for r in rows if r.over and r.trim), None)
    trends = {
        "load": {"weeks": [{"starts": r.starts.isoformat(), "number": r.number, "load": r.load, "low": r.low,
                            "high": r.high, "state": r.state, "over": r.over, "trim": r.trim} for r in rows],
                 "caption": "Weekly load: what you ran, then what's planned, against each week's own band.",
                 "warning": f"{over.trim} sits above its band." if over else None},
        "prediction": await _prediction(plan, today),
        "trend": None,
    }
    block = _block(plan, today)
    if coach:
        _plan_notes(weeks, block, (_goal_km(plan) or (None, None, None))[1], today)
    return {"today": today.isoformat(), "currentWeek": this.isoformat(), "weeks": weeks, "block": block,
            "trends": trends, "basis": basis}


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
                inputs = _plan_note_inputs(view, week, block, goal)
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
                new_race = date.fromisoformat(str(body["new_race"]))
            except ValueError:
                raise Refused("That race date isn't a date.") from None
            if new_race <= today or new_race > today + timedelta(days=MAX_GOAL_DAYS):
                raise Refused("Choose a race date after today and within a year.")
        a = adjust.adjust(sessions, reason, since, new_race=new_race, today=today)
    elif kind == "trim":
        try:
            focus = _monday(date.fromisoformat(str(body.get("week") or "")))
        except ValueError:
            raise Refused("Choose the week to trim.") from None
        rows = load_engine.chart(today=today, done=[], planned=[x for x in sessions if x.date >= today],
                                 intended=load_engine.weekly_loads(sessions), numbers=plan.numbers())
        row = next((r for r in rows if r.starts == focus), None)
        week_km = sum(x.distance_km or 0 for x in sessions if _monday(x.date) == focus)
        if not row or not row.high or not row.load or not week_km:
            raise Refused("That week has nothing to trim.")
        limit = round(week_km * min(1.0, row.high / row.load), 1)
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


# -- the watch ------------------------------------------------------------------------------

OP_ID = re.compile(r"^[A-Za-z0-9:@._\-]{1,160}$")
SESSION_ID = re.compile(r"^[A-Za-z0-9._\-]{1,80}$")


def _valid_workout(w: Any) -> dict[str, Any] | None:
    if w is None:
        return None
    if not isinstance(w, dict) or w.get("schema") != "daash.workout.v1" or not isinstance(w.get("steps"), list) \
            or not w["steps"] or not str(w.get("name") or "").strip():
        raise Refused("That workout isn't one Daash can send.")
    if str(w.get("sport") or "running") != "running":
        raise Refused("Only running workouts go to the watch from the app for now.")
    if len(json.dumps(w)) > 20_000:
        raise Refused("That workout is too long to send.")
    return w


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
    created = await server_mod.create_workout(name=name[:80], steps=steps, sport="running", description=description, date=day)
    if not isinstance(created, dict) or created.get("error"):
        raise _write_failed(created if isinstance(created, dict) else {})
    schedule_id = None if created.get("schedule_error") else (created.get("scheduled") or {}).get("schedule_id")
    store.native_op_made(person, op_id, created["workout_id"], schedule_id)
    if created.get("schedule_error"):
        raise _write_failed(created)
    return created["workout_id"], schedule_id


async def _schedule(op_id: str, workout_id: Any, day: str, person: str) -> Any:
    """A workout that exists put on the day, kept on the operation's row at once."""
    scheduled = await server_mod.schedule_workout(workout_id, day)
    if not isinstance(scheduled, dict) or scheduled.get("error"):
        raise _write_failed(scheduled if isinstance(scheduled, dict) else {})
    store.native_op_made(person, op_id, workout_id, scheduled.get("schedule_id"))
    return scheduled.get("schedule_id")


async def _unschedule(schedule_id: Any) -> None:
    gone = await server_mod.unschedule_workout(schedule_id=schedule_id)
    if isinstance(gone, dict) and gone.get("error") and "not found" not in str(gone["error"]).lower():
        raise _write_failed(gone)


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
    workout = _valid_workout(body.get("workout"))
    if when < today - timedelta(days=1) and kind != "remove":
        raise Refused("That day has passed.")
    person = _person()
    recorded = store.native_op(person, op_id)
    if recorded and recorded["result"] is not None:
        return dict(recorded["result"]), int(recorded["result"].get("_status", 200))
    if not store.claim_native_op(person, op_id, kind, sid, day):
        # Another request is sending it now: the queue tries the same id again shortly.
        return {"error": "Still sending. Daash will check again shortly.", "watch_failed": True}, 503
    row = store.native_op(person, op_id) or {}
    made = {"workout_id": row.get("workout_id"), "schedule_id": row.get("schedule_id")}
    try:
        result, workout_id, schedule_id = await _carry_out(person, op_id, kind, sid, when.isoformat(), workout,
                                                           made, today)
    except GarminFailed as exc:
        store.release_native_op(person, op_id)
        log.info("watch op failed, retryable (%s)", str(exc)[:120])
        return {"error": "Garmin didn't take it just now. Daash will try again.", "watch_failed": True}, 502
    except Reconnect:
        store.release_native_op(person, op_id)
        raise
    except Refused as exc:
        answer = {"refused": str(exc)} if exc.status == 200 else {"error": str(exc), "_status": exc.status}
        store.finish_native_op(person, op_id, answer, accepted=False)
        return answer, int(answer.get("_status", 200))
    store.finish_native_op(person, op_id, result, accepted=True, workout_id=workout_id, schedule_id=schedule_id)
    if kind != "remove":
        app_mod._watch_sent("native_app", 1)
    return result, 200


async def _carry_out(person: str, op_id: str, kind: str, sid: str, day: str, workout: Mapping[str, Any] | None,
                     made: Mapping[str, Any], today: date) -> tuple[dict[str, Any], Any, Any]:
    plan = await _plan(today)
    s = plan.by_id(sid)
    stored = plan.stored
    already_on = kind != "remove" and bool(made.get("workout_id") and made.get("schedule_id"))
    if already_on and (s is None or s["source"] == "stored"):
        # A retry of an add or replace whose new workout is already on the day, with nothing
        # of the old session left on Garmin to take off: done, nothing written again.
        if s is not None and kind == "replace":
            _drop_stored(person, stored, sid)
        return {"synced": False}, made["workout_id"], made["schedule_id"]
    if s is None and sid.startswith("g"):
        # Taken off the calendar by an earlier step of the same change (a move is a remove, then an add).
        gone = store.native_last_removed(person, sid)
        if gone:
            s = {"id": sid, "source": "garmin", "workout_id": gone["workout_id"], "schedule_id": None, "label": None,
                 "type": "other", "done": False}
    if s is None and (sid.startswith("ob-") or sid.startswith("p")) and stored:
        s = next((x for x in _stored_sessions(person, {**stored, "removed": []}) if x["id"] == sid), None)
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
            await _unschedule(s["schedule_id"])
        return {"synced": False}, s.get("workout_id"), s.get("schedule_id")

    label = (s or {}).get("label")
    if kind == "add":
        if workout is not None:
            if s is not None and s["source"] == "stored" and sid.startswith("ob-"):
                issued = s["workout"]
                if workout.get("steps") != issued["steps"]:
                    raise Refused("This workout doesn't match your plan. Make the plan again, then send it.")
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
        if made.get("schedule_id"):
            return {"synced": False}, s["workout_id"], made["schedule_id"]
        return {"synced": False}, s["workout_id"], await _schedule(op_id, s["workout_id"], day, person)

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
                await _unschedule(s["schedule_id"])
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
            await _unschedule(s["schedule_id"])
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
    store.native_op_made(person, op_id, new_id, None)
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
    accepted = store.native_ops_accepted(_person(), ids)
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
            date.fromisoformat(str(race_date))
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
            when = date.fromisoformat(str(goal.get("date") or ""))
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
    store.save_native_plan(person, {
        "answers": answers, "basis": basis, "goal": goal, "level": level, "made_on": today.isoformat(),
        "made_at": int(time.time() * 1000), "label": label, "starts": shown["starts"], "weeks": weeks,
        "reveal": {k: shown.get(k) for k in ("kicker", "title", "phases", "predicted", "target", "startKm", "peakKm", "starts")},
        "removed": [],
    })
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


async def run_payload(activity_id: int, coach: bool = False) -> dict[str, Any]:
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
    samples = _samples(None if isinstance(recording, BaseException) else recording)
    if len(samples) < 2:
        raise Refused("This run has no recording to show.", 404)
    summary = activity.get("summaryDTO") or {}
    start_text = str(summary.get("startTimeLocal") or "")
    try:
        start = datetime.fromisoformat(start_text.replace(" ", "T").split(".")[0]) if start_text else datetime.now()
    except ValueError:
        start = datetime.now()
    try:
        plan = await _plan(date.today())
    except Exception:  # noqa: BLE001 - the run reads without its plan
        plan = None
    matched = next((s for s in (plan.sessions if plan else []) if s.get("activity_id") == activity_id), None)
    rtype = (matched or {}).get("type") or _run_type({"activityName": activity.get("activityName"),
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


async def run_list(today: date) -> list[dict[str, Any]]:
    runs = await _runs_since(today - timedelta(weeks=12), today)
    out = []
    for a in sorted(runs, key=lambda a: str(a.get("startTimeLocal") or ""), reverse=True):
        start = _start_of(a)
        if not start or not a.get("activityId"):
            continue
        kind = _run_type(a)
        out.append({"id": str(a["activityId"]), "when": f"{DAYS[start.weekday()]} {short_date(start.date())} · {start:%H:%M}",
                    "typeLabel": postrun.TYPE_LABELS.get(kind, "Run"), "type": kind,
                    "title": app_mod._display(a.get("activityName") or "Run"),
                    "totalKm": round(float(a.get("distance") or 0) / 1000, 1),
                    "duration": mmss(float(a.get("duration") or 0))})
    return out


# -- connections ----------------------------------------------------------------------------

PROVIDERS = ("garmin",)


async def connections_payload(today: date) -> dict[str, Any]:
    from . import official

    token = official.current() or ""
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
    alone = not store.has_connect(token)
    send = official.can_write(token) if alone else True
    prefs = store.native_prefs(person)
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
    now = datetime.now().replace(tzinfo=timezone.utc)
    kept = [tuple(p) for p in prefs.get("kept_apart") or [] if isinstance(p, list) and len(p) == 2]
    return connections.view([garmin], prefs.get("priority") or ["garmin"], activities, now,
                            kept_apart=kept, coming=[str(c) for c in prefs.get("coming") or []][:20])


def _save_prefs(change: Mapping[str, Any]) -> None:
    person = _person()
    prefs = {**store.native_prefs(person), **change}
    if not store.save_native_prefs(person, prefs):
        raise Refused("That's more than Daash keeps. Remove some first.")


# -- routes ---------------------------------------------------------------------------------

def _today() -> date:
    return date.today()


def _fresh(request: Request) -> bool:
    return request.headers.get("x-daash-fresh") == "1"


@mcp.custom_route(V1 + "today", methods=["GET"])
@app_mod._safe
@_typed
async def api_today(request: Request) -> Response:
    return _json(await today_payload(_today(), _fresh(request), _coach_on(request)))


@mcp.custom_route(V1 + "plan", methods=["GET"])
@app_mod._safe
@_typed
async def api_plan(request: Request) -> Response:
    return _json(await plan_payload(_today(), _coach_on(request)))


@mcp.custom_route(V1 + "plan/propose", methods=["POST"])
@app_mod._safe
@_typed
async def api_propose(request: Request) -> Response:
    body = await _body(request)
    return _json(await propose(body, _today(), _coach_on(request, body)))


@mcp.custom_route(V1 + "watch/ops", methods=["POST"])
@app_mod._safe
@_typed
async def api_watch_ops(request: Request) -> Response:
    answer, status = await watch_op(await _body(request), _today())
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
    return _json(await import_runs(_today()))


@mcp.custom_route(V1 + "onboarding/plan", methods=["POST"])
@app_mod._safe
@_typed
async def api_onboarding_plan(request: Request) -> Response:
    body = await _body(request)
    return _json(await make_plan(body, _today(), _coach_on(request, body)))


@mcp.custom_route(V1 + "runs", methods=["GET"])
@app_mod._safe
@_typed
async def api_runs(request: Request) -> Response:
    return _json(await run_list(_today()))


@mcp.custom_route(V1 + "runs/{activity_id}", methods=["GET"])
@app_mod._safe
@_typed
async def api_run(request: Request) -> Response:
    raw = request.path_params.get("activity_id", "")
    if not raw.isdigit() or len(raw) > 20:
        raise Refused("That run isn't in Garmin Connect.", 404)
    return _json(await run_payload(int(raw), _coach_on(request)))


@mcp.custom_route(V1 + "connections", methods=["GET"])
@app_mod._safe
@_typed
async def api_connections(request: Request) -> Response:
    return _json(await connections_payload(_today()))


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
    coming = [c for c in store.native_prefs(person).get("coming") or [] if isinstance(c, str)]
    if device.lower() not in (c.lower() for c in coming):
        _save_prefs({"coming": (coming + [device])[-20:]})
        app_mod._track("native_device_requested", {"device": device_kind(device)})
    return _json({"ok": True})


@mcp.custom_route(V1 + "entitlements", methods=["GET"])
@app_mod._safe
@_typed
async def api_entitlements(request: Request) -> Response:
    # Nothing is sold yet: everyone is on Free, and the app's locks say so honestly.
    return _json({"tier": "free", "expires_at": None, "source": "server", "since": None, "will_renew": False,
                  "product_id": None})


@mcp.custom_route(V1 + "{rest:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def api_not_yet(request: Request) -> Response:
    return _json({"error": "Not available yet."}, 404)
