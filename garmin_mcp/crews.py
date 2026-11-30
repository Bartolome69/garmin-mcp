"""Daash Crews: a few friends who see each other's easy and long runs.

Each member's Daash already knows their week. A crew pools the part of it that
suits company (easy runs, long runs and the club's standing run) so Daash can
point out who else is running on the same day, and suggest doing it together.
It never moves anyone's run to make a match, and a run the crew already does
together every week (a club run) is shown but never matched: the crew is for
syncing up the other days.

Only the hosted server has crews: it alone knows who is asking. It sets the
member for each request here, the same way it binds the Garmin session, and
every function below works on that member. Locally nobody is set and the crew
tools stay hidden.

What is kept, and only for members, is the minimum a crew card needs: the
crew, each member's chosen name, rough running times, whether they go to the
club run, and the days, kinds and distances of their easy
and long runs for the next two weeks. A hard session is kept as "hard" on its
day and nothing more. Runs that have been done, and anything else from Garmin,
are never kept. Days drop off once they have passed, and leaving the crew or
disconnecting deletes the lot.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from garmin_mcp import store
from . import clock

MAX_MEMBERS = 20
# How far ahead a member's runs are kept, counted from today.
HORIZON_DAYS = 14
# When someone usually runs: mornings, afternoons or evenings, on weekdays
# and at weekends, since most people differ between the two (evenings in the
# week, mornings or afternoons at the weekend). Garmin's calendar has days but
# no times, so this is how runs on the same day are told to be at the same time.
TIMES = ("weekday_morning", "weekday_afternoon", "weekday_evening",
         "weekend_morning", "weekend_afternoon", "weekend_evening")
_TIME_WORDS = {
    "weekday_morning": "weekday mornings", "weekday_afternoon": "weekday afternoons",
    "weekday_evening": "weekday evenings", "weekend_morning": "weekend mornings",
    "weekend_afternoon": "weekend afternoons", "weekend_evening": "weekend evenings",
}
# "mornings" alone means weekday and weekend; lunchtime is an afternoon.
_TIME_ALIASES: dict[str, tuple[str, ...]] = {}
for _slot in ("morning", "afternoon", "evening"):
    _TIME_ALIASES[_slot] = _TIME_ALIASES[_slot + "s"] = ("weekday_" + _slot, "weekend_" + _slot)
    _TIME_ALIASES["weekday_" + _slot + "s"] = ("weekday_" + _slot,)
    _TIME_ALIASES["weekend_" + _slot + "s"] = ("weekend_" + _slot,)
for _alias in ("lunch", "lunchtime", "lunchtimes", "midday"):
    _TIME_ALIASES[_alias] = ("weekday_afternoon", "weekend_afternoon")
    _TIME_ALIASES["weekday_" + _alias] = ("weekday_afternoon",)
    _TIME_ALIASES["weekend_" + _alias] = ("weekend_afternoon",)
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# Invite codes avoid letters and digits that read alike (0/O, 1/I/L).
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

# Plan session types that are run hard and alone.
HARD = {"threshold", "intervals", "sub", "race", "tempo"}
_NOT_RUNS = {"strength", "swim", "ride", "other"}


class CrewError(Exception):
    """Something the person asked for that can't be done, said plainly."""


SCHEMA = """
CREATE TABLE IF NOT EXISTS crews (
    crew_id     TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    code        TEXT NOT NULL UNIQUE,
    owner       TEXT NOT NULL,
    club_json   TEXT,
    created_at  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS crew_members (
    member      TEXT PRIMARY KEY,           -- one crew per person
    crew_id     TEXT NOT NULL,
    name        TEXT NOT NULL,
    times       TEXT,                       -- JSON list of TIMES
    club        INTEGER NOT NULL DEFAULT 0, -- usually goes to the club run
    pace_s      INTEGER,                    -- no longer used: paces aren't kept
    updated_on  TEXT,                       -- the day their runs were last read
    joined_at   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS crew_members_crew ON crew_members (crew_id);
CREATE TABLE IF NOT EXISTS crew_runs (
    member      TEXT NOT NULL,
    day         TEXT NOT NULL,              -- YYYY-MM-DD
    kind        TEXT NOT NULL,              -- easy, long or hard
    km          REAL,
    done        INTEGER NOT NULL DEFAULT 0  -- run today already: shown faded, never matched
);
CREATE INDEX IF NOT EXISTS crew_runs_member ON crew_runs (member, day);
CREATE TABLE IF NOT EXISTS crew_slot_changes (
    member      TEXT NOT NULL,              -- someone added by hand on the crew's page
    day         TEXT NOT NULL,              -- YYYY-MM-DD
    slot        TEXT NOT NULL,              -- morning, afternoon or evening
    running     INTEGER NOT NULL,           -- 1 added to their usual week, 0 taken off it
    PRIMARY KEY (member, day, slot)
);
"""

_paces_cleared = False


def _connect():
    global _paces_cleared
    conn = store._connect()
    conn.executescript(SCHEMA)
    if not _paces_cleared:
        # Paces were kept for a day in October 2026, then dropped: a crew is
        # for everyone, whatever their pace. Whatever was kept goes, once.
        conn.execute("UPDATE crew_members SET pace_s = NULL WHERE pace_s IS NOT NULL")
        # A crew's page link came after the first crews: added where missing.
        if "link" not in {r[1] for r in conn.execute("PRAGMA table_info(crews)")}:
            conn.execute("ALTER TABLE crews ADD COLUMN link TEXT")
        # So did people who add their runs by hand on that page.
        have = {r[1] for r in conn.execute("PRAGMA table_info(crew_members)")}
        for column, kind in (("by_hand", "INTEGER NOT NULL DEFAULT 0"), ("public_id", "TEXT"), ("token_hash", "TEXT"),
                             ("pin_hash", "TEXT"), ("usual", "TEXT"), ("fails", "INTEGER NOT NULL DEFAULT 0"),
                             ("locked_until", "INTEGER NOT NULL DEFAULT 0")):
            if column not in have:
                conn.execute(f"ALTER TABLE crew_members ADD COLUMN {column} {kind}")
        # And today's runs that are already done.
        if "done" not in {r[1] for r in conn.execute("PRAGMA table_info(crew_runs)")}:
            conn.execute("ALTER TABLE crew_runs ADD COLUMN done INTEGER NOT NULL DEFAULT 0")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS crews_link ON crews (link) WHERE link IS NOT NULL")
        conn.commit()
        _paces_cleared = True
    return conn


# --------------------------------------------------------------------------
# Who is asking
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Member:
    """The person behind a request: the same key whichever connection they use."""
    key: str


_current: ContextVar["Member | None"] = ContextVar("garmin_crew_member", default=None)


def member_key(user_token: str, email_hash: str | None) -> str:
    """Signing in again replaces the connection but keeps the address, so the
    address's fingerprint is what a membership hangs on."""
    return email_hash or f"t:{user_token}"


def use(member: Member | None):
    return _current.set(member)


def reset(token) -> None:
    _current.reset(token)


def current() -> Member | None:
    return _current.get()


def available() -> bool:
    """Whether crews exist where this request is being answered."""
    return _current.get() is not None


def _me() -> Member:
    member = _current.get()
    if member is None:
        raise CrewError("Daash Crews work on the hosted Daash connector, not a local copy.")
    return member


def crewmates() -> list[str]:
    """The fingerprints of the asking member's crewmates on Daash, not those added by hand."""
    me = _me()
    with _connect() as conn:
        row = conn.execute("SELECT crew_id FROM crew_members WHERE member = ?", (me.key,)).fetchone()
        if not row:
            return []
        rows = conn.execute(
            "SELECT member FROM crew_members WHERE crew_id = ? AND member != ? AND COALESCE(by_hand, 0) = 0",
            (row[0], me.key)).fetchall()
    return [member for (member,) in rows if not member.startswith("t:")]


def mine() -> dict[str, Any] | None:
    """The asking member's crew, for saying what a change to it will do: its name, how many are
    in it and whether they started it. None when they aren't in one or crews aren't here."""
    member = _current.get()
    if member is None:
        return None
    with _connect() as conn:
        row = conn.execute(
            "SELECT c.crew_id, c.name, c.owner FROM crew_members m JOIN crews c ON c.crew_id = m.crew_id WHERE m.member = ?",
            (member.key,),
        ).fetchone()
        if row is None:
            return None
        count = conn.execute("SELECT COUNT(*) FROM crew_members WHERE crew_id = ?", (row[0],)).fetchone()[0]
    return {"crew_id": row[0], "name": row[1], "members": count, "you_started_it": row[2] == member.key}


def find(code: Any, name: Any = None) -> dict[str, Any] | None:
    """The crew an invite code names, read the way join reads it, for saying what a join will do
    before it's made: its name, the code, whether it's full and whether `name` is taken there.
    None when no crew has the code."""
    code_text = _clean_code(code)
    with _connect() as conn:
        row = conn.execute("SELECT crew_id, name FROM crews WHERE code = ?", (code_text,)).fetchone()
        if row is None:
            return None
        count = conn.execute("SELECT COUNT(*) FROM crew_members WHERE crew_id = ?", (row[0],)).fetchone()[0]
        clean = re.sub(r"\s+", " ", str(name or "")).strip()[:MEMBER_NAME_MAX]
        member = _current.get()
        taken = bool(clean) and conn.execute(
            "SELECT 1 FROM crew_members WHERE crew_id = ? AND lower(name) = lower(?) AND member != ?",
            (row[0], clean, member.key if member else ""),
        ).fetchone() is not None
    return {"crew_id": row[0], "name": row[1], "code": code_text, "members": count, "full": count >= MAX_MEMBERS,
            "name_taken": taken}


def in_crew(key: str | None = None) -> bool:
    key = key or (_current.get().key if _current.get() else None)
    if not key:
        return False
    with _connect() as conn:
        return conn.execute("SELECT 1 FROM crew_members WHERE member = ?", (key,)).fetchone() is not None


# --------------------------------------------------------------------------
# Reading a member's week out of their plan
# --------------------------------------------------------------------------

def _is_run(session: dict[str, Any]) -> bool:
    sport = session.get("sport") or "run"
    kind = session.get("kind") or "run"
    return sport == "run" and kind == "run" and session.get("type") not in _NOT_RUNS


# Reps adding up to this much make any run a hard one for the crew: a long
# run with 3 x 2 km at pace is run alone, strides after an easy run aren't.
HARD_WORK_KM = 2.0


def _kind(session: dict[str, Any]) -> str:
    kind = session.get("type")
    if kind in HARD:
        return "hard"
    shape = session.get("shape") if isinstance(session.get("shape"), list) else []
    work = sum(float(seg.get("km") or 0) for seg in shape if isinstance(seg, dict) and seg.get("k") == "work")
    if work >= HARD_WORK_KM:
        return "hard"
    return "long" if kind == "long" else "easy"


def from_plan(result: Any, today: date) -> tuple[set[str], list[tuple[str, str, float | None, bool]]]:
    """What a crew needs from a get_plan or create_plan answer.

    Returns the days the answer covers (within the next two weeks) and the runs
    on those days as (day, kind, km, done): the runs ahead, and today's that are
    already done, which the crew sees faded until the day is over. Nothing about
    how a run went, paces included: a crew matches people by day and time,
    never by speed.
    """
    if not isinstance(result, dict) or not isinstance(result.get("weeks"), list):
        return set(), []
    first, last = today, today + timedelta(days=HORIZON_DAYS - 1)
    covered: set[str] = set()
    runs: list[tuple[str, str, float | None, bool]] = []
    for week in result["weeks"]:
        if not isinstance(week, dict):
            continue
        try:
            starts = date.fromisoformat(str(week.get("starts"))[:10])
        except ValueError:
            continue
        for offset in range(7):
            day = starts + timedelta(days=offset)
            if first <= day <= last:
                covered.add(day.isoformat())
        for session in week.get("sessions") or []:
            if not isinstance(session, dict) or not _is_run(session):
                continue
            status = str(session.get("status") or "")
            day_text = str(session.get("date") or "")[:10]
            done = status.startswith("done") or status == "logged"
            if done:
                # Done today, wherever it was planned: the crew sees it, faded.
                day_text = str(session.get("done_on") or day_text)[:10]
                if day_text != today.isoformat():
                    continue
            elif status == "missed" or day_text not in covered:
                continue
            kind = _kind(session)
            km = session.get("planned_km")
            runs.append((day_text, kind, round(float(km), 1) if isinstance(km, (int, float)) and kind != "hard" else None, done))
    return covered, runs


def capture(key: str, result: Any, today: date | None = None) -> bool:
    """Keep a member's coming runs from a plan answer they were just shown.

    Only for someone in a crew, and only the days that answer covers: a plan
    that ends next week leaves the week after as it was. Returns whether
    anything was kept.
    """
    today = today or clock.today()
    if not isinstance(result, dict) or not isinstance(result.get("weeks"), list):
        return False
    covered, runs = from_plan(result, today)
    with _connect() as conn:
        if conn.execute("SELECT 1 FROM crew_members WHERE member = ?", (key,)).fetchone() is None:
            return False
        # A plan with nothing in the next two weeks still counts as read: the
        # crew sees an empty week, not "no week yet".
        conn.execute("DELETE FROM crew_runs WHERE day < ?", (today.isoformat(),))
        conn.executemany("DELETE FROM crew_runs WHERE member = ? AND day = ?", [(key, d) for d in covered])
        conn.executemany(
            "INSERT INTO crew_runs (member, day, kind, km, done) VALUES (?, ?, ?, ?, ?)",
            [(key, d, k, km, 1 if done else 0) for d, k, km, done in runs],
        )
        conn.execute(
            "UPDATE crew_members SET updated_on = ? WHERE member = ?",
            (today.isoformat(), key),
        )
    return True


# --------------------------------------------------------------------------
# Starting, joining, leaving
# --------------------------------------------------------------------------

CREW_NAME_MAX = 40     # what a crew is called
MEMBER_NAME_MAX = 24   # what the crew calls a member


def _clean_code(code: Any) -> str:
    """An invite code as typed ("dc 7q4m", "7Q4M") read as the code it is ("DC-7Q4M")."""
    code_text = re.sub(r"[^A-Z0-9]", "", str(code or "").upper())
    if code_text.startswith("DC"):
        code_text = code_text[2:]
    return "DC-" + code_text


def _clean_name(name: Any, what: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(name or "")).strip()
    if not text:
        raise CrewError(f"Say what {what} should be.")
    return text[:limit]


def _clean_times(times: Any) -> list[str] | None:
    if times is None:
        return None
    wanted: list[str] = []
    for t in times or []:
        key = str(t).strip().lower().replace(" ", "_").replace("-", "_")
        wanted.extend(_TIME_ALIASES.get(key, (key,)))
    unknown = [t for t in wanted if t not in TIMES]
    if unknown:
        raise CrewError(f"Usual times are mornings, afternoons or evenings, weekday or weekend: any of {', '.join(TIMES)}; not {', '.join(unknown)}.")
    return [t for t in TIMES if t in wanted]


def _clean_club(day: Any, at: Any, km: Any, place: Any) -> dict[str, Any] | None:
    if day is None and at is None and km is None and place is None:
        return None
    day_text = str(day or "").strip().lower()[:3]
    if day_text not in DAYS:
        raise CrewError("The club run needs a day of the week, such as \"fri\".")
    at_text = str(at or "").strip()
    if at_text and not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", at_text):
        raise CrewError("The club run's time is HH:MM, such as \"06:45\".")
    club: dict[str, Any] = {"day": day_text}
    if at_text:
        club["time"] = at_text.zfill(5)
    if km is not None:
        try:
            club["km"] = round(float(km), 1)
        except (TypeError, ValueError):
            raise CrewError("The club run's distance is a number of km, such as 4.3.") from None
    if place:
        club["place"] = str(place).strip()[:60]
    return club


def _new_code() -> str:
    return "DC-" + "".join(secrets.choice(_CODE_ALPHABET) for _ in range(4))


def start(crew_name: Any, name: Any, times: Any = None, club: dict[str, Any] | None = None,
          goes_to_club: bool | None = None) -> dict[str, Any]:
    me = _me()
    name = _clean_name(name, "the crew calls you", MEMBER_NAME_MAX)
    # The name is only a label for the card and the invite; without one, the
    # crew is named after whoever started it.
    crew_name = _clean_name(crew_name or f"{name}'s crew", "the crew is called", CREW_NAME_MAX)
    times = _clean_times(times) or []
    with _connect() as conn:
        mine = conn.execute(
            "SELECT c.name FROM crew_members m JOIN crews c ON c.crew_id = m.crew_id WHERE m.member = ?",
            (me.key,),
        ).fetchone()
        if mine:
            raise CrewError(f"You're already in {mine[0]}. Leave it first: a person is in one crew at a time.")
        crew_id = secrets.token_hex(8)
        for _ in range(20):
            code = _new_code()
            if conn.execute("SELECT 1 FROM crews WHERE code = ?", (code,)).fetchone() is None:
                break
        conn.execute(
            "INSERT INTO crews (crew_id, name, code, owner, club_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (crew_id, crew_name, code, me.key, json.dumps(club) if club else None, int(time.time())),
        )
        conn.execute(
            "INSERT INTO crew_members (member, crew_id, name, times, club, joined_at) VALUES (?, ?, ?, ?, ?, ?)",
            (me.key, crew_id, name, json.dumps(times), 1 if (goes_to_club if goes_to_club is not None else bool(club)) else 0,
             int(time.time())),
        )
    return {"crew": crew_name, "code": code}


def join(code: Any, name: Any, times: Any = None, goes_to_club: bool | None = None) -> dict[str, Any]:
    me = _me()
    code_text = _clean_code(code)
    name = _clean_name(name, "the crew calls you", MEMBER_NAME_MAX)
    times = _clean_times(times) or []
    with _connect() as conn:
        crew = conn.execute("SELECT crew_id, name, club_json FROM crews WHERE code = ?", (code_text,)).fetchone()
        if crew is None:
            raise CrewError(f"No crew has the code {code_text}. Check it with whoever sent it.")
        crew_id, crew_name, club_json = crew
        mine = conn.execute("SELECT crew_id FROM crew_members WHERE member = ?", (me.key,)).fetchone()
        if mine and mine[0] != crew_id:
            other = conn.execute("SELECT name FROM crews WHERE crew_id = ?", (mine[0],)).fetchone()
            raise CrewError(f"You're in {other[0] if other else 'another crew'}. Leave it first: one crew at a time.")
        if not mine:
            count = conn.execute("SELECT COUNT(*) FROM crew_members WHERE crew_id = ?", (crew_id,)).fetchone()[0]
            if count >= MAX_MEMBERS:
                raise CrewError(f"{crew_name} is full: a crew has up to {MAX_MEMBERS} people.")
        taken = conn.execute(
            "SELECT 1 FROM crew_members WHERE crew_id = ? AND lower(name) = lower(?) AND member != ?",
            (crew_id, name, me.key),
        ).fetchone()
        if taken:
            raise CrewError(f"Someone in {crew_name} is already called {name}. Pick another name, such as with an initial.")
        club_on = 1 if (goes_to_club if goes_to_club is not None else bool(club_json)) else 0
        conn.execute(
            "INSERT INTO crew_members (member, crew_id, name, times, club, joined_at) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(member) DO UPDATE SET name = excluded.name, times = excluded.times, club = excluded.club",
            (me.key, crew_id, name, json.dumps(times), club_on, int(time.time())),
        )
    return {"crew": crew_name, "code": code_text}


def leave() -> dict[str, Any]:
    me = _me()
    with _connect() as conn:
        row = conn.execute(
            "SELECT c.crew_id, c.name, c.owner FROM crew_members m JOIN crews c ON c.crew_id = m.crew_id WHERE m.member = ?",
            (me.key,),
        ).fetchone()
        if row is None:
            raise CrewError("You're not in a crew.")
        crew_id, crew_name, owner = row
        _drop(conn, me.key)
        rest = conn.execute(
            "SELECT member FROM crew_members WHERE crew_id = ? ORDER BY joined_at", (crew_id,)
        ).fetchall()
        if not rest:
            conn.execute("DELETE FROM crews WHERE crew_id = ?", (crew_id,))
        elif owner == me.key:
            conn.execute("UPDATE crews SET owner = ? WHERE crew_id = ?", (rest[0][0], crew_id))
    return {"left": crew_name, "crew_deleted": not rest}


def my_week_read_on() -> str | None:
    """The day the asking member's runs were last read, or None if never or not a member."""
    member = _current.get()
    if member is None:
        return None
    with _connect() as conn:
        row = conn.execute("SELECT updated_on FROM crew_members WHERE member = ?", (member.key,)).fetchone()
    return row[0] if row else None


def purge_past(today: date | None = None) -> int:
    """Delete every crew run on a day before today. Returns how many went."""
    today = today or clock.today()
    with _connect() as conn:
        return conn.execute("DELETE FROM crew_runs WHERE day < ?", (today.isoformat(),)).rowcount


def forget(key: str) -> None:
    """Everything a person has in crews, gone: for Disconnect."""
    with _connect() as conn:
        row = conn.execute("SELECT crew_id FROM crew_members WHERE member = ?", (key,)).fetchone()
        _drop(conn, key)
        if row:
            rest = conn.execute(
                "SELECT member FROM crew_members WHERE crew_id = ? ORDER BY joined_at", (row[0],)
            ).fetchall()
            if not rest:
                conn.execute("DELETE FROM crews WHERE crew_id = ?", (row[0],))
            else:
                conn.execute("UPDATE crews SET owner = ? WHERE crew_id = ? AND owner = ?", (rest[0][0], row[0], key))


def update(name: Any = None, times: Any = None, goes_to_club: bool | None = None,
           crew_name: Any = None, club: dict[str, Any] | None = None, remove: Any = None) -> dict[str, Any]:
    me = _me()
    with _connect() as conn:
        row = conn.execute(
            "SELECT c.crew_id, c.name, c.owner FROM crew_members m JOIN crews c ON c.crew_id = m.crew_id WHERE m.member = ?",
            (me.key,),
        ).fetchone()
        if row is None:
            raise CrewError("You're not in a crew. Join one with the code a friend sent, or start one.")
        crew_id, current_name, owner = row
        changed: list[str] = []
        if name is not None:
            new = _clean_name(name, "the crew calls you", MEMBER_NAME_MAX)
            taken = conn.execute(
                "SELECT 1 FROM crew_members WHERE crew_id = ? AND lower(name) = lower(?) AND member != ?",
                (crew_id, new, me.key),
            ).fetchone()
            if taken:
                raise CrewError(f"Someone in {current_name} is already called {new}.")
            conn.execute("UPDATE crew_members SET name = ? WHERE member = ?", (new, me.key))
            changed.append("your name")
        if times is not None:
            conn.execute("UPDATE crew_members SET times = ? WHERE member = ?", (json.dumps(_clean_times(times)), me.key))
            changed.append("your usual times")
        if goes_to_club is not None:
            conn.execute("UPDATE crew_members SET club = ? WHERE member = ?", (1 if goes_to_club else 0, me.key))
            changed.append("whether you go to the club run")
        if crew_name is not None or club is not None or remove is not None:
            if owner != me.key:
                raise CrewError("Only whoever started the crew can rename it, set its club run or remove someone.")
        if crew_name is not None:
            conn.execute("UPDATE crews SET name = ? WHERE crew_id = ?", (_clean_name(crew_name, "the crew is called", CREW_NAME_MAX), crew_id))
            changed.append("the crew's name")
        if club is not None:
            conn.execute("UPDATE crews SET club_json = ? WHERE crew_id = ?", (json.dumps(club) if club else None, crew_id))
            changed.append("the club run")
        if remove is not None:
            target = conn.execute(
                "SELECT member FROM crew_members WHERE crew_id = ? AND lower(name) = lower(?)",
                (crew_id, str(remove).strip()),
            ).fetchone()
            if target is None:
                raise CrewError(f"Nobody in {current_name} is called {remove}.")
            if target[0] == me.key:
                raise CrewError("To take yourself out, leave the crew instead.")
            _drop(conn, target[0])
            changed.append(f"removed {remove}")
    return {"changed": changed}


# --------------------------------------------------------------------------
# The crew's week, and what to run together
# --------------------------------------------------------------------------

def _fmt_km(km: float | None) -> str:
    if km is None:
        return ""
    return f"{km:g}" if float(km).is_integer() else f"{km:.1f}"


def _fmt_time(hhmm: str | None) -> str | None:
    if not hhmm:
        return None
    h, m = (int(x) for x in hhmm.split(":"))
    suffix = "am" if h < 12 else "pm"
    h12 = h % 12 or 12
    return f"{h12}:{m:02d}{suffix}" if m else f"{h12}{suffix}"


def _short_date(d: date) -> str:
    return f"{_SHORT[d.weekday()]} {d.day} {_MONTHS[d.month - 1]}"


# When someone hasn't said when they run on that part of the week (weekday
# mornings only, say, and a long run on Sunday), their run is taken to be in
# the morning: the usual time for a run, and a long run most of all. Before
# Nov 27 such a run was drawn across all three slots and, on the matching
# side, fitted none of them, so CJ's Sunday long run never lined up.
DEFAULT_SLOT = "morning"


def _slot_for(day: date, times: list[str]) -> set[str]:
    """The times of day someone runs on that day, by their usual times; the morning if they haven't said."""
    prefix = "weekend" if day.weekday() >= 5 else "weekday"
    return {t.split("_", 1)[1] for t in times if t.startswith(prefix)} or {DEFAULT_SLOT}


_SLOTS = ("morning", "afternoon", "evening")


def _slot_at(hhmm: str | None) -> str | None:
    """The time of day a start time falls in, by the same edges as the crew page (noon, 6pm)."""
    try:
        hour = int(str(hhmm).split(":")[0])
    except (TypeError, ValueError):
        return None
    return "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"


def _free_at(person: dict[str, Any], day: date, slot: str) -> bool:
    """Whether someone runs at that time of day, by their usual times or, added by hand, the slots they picked."""
    if "day_slots" in person:
        return slot in person["day_slots"].get(day.isoformat(), ())
    return slot in _slot_for(day, person["times"])


def _best_group(day: date, people: list[dict[str, Any]], must: dict[str, Any] | None = None
                ) -> tuple[list[dict[str, Any]], str | None]:
    """The biggest set of these people who can run together that day.

    Together means a usual time they share. Pace never comes into it: whoever is quicker runs at the
    group's pace, as a club run does. Someone who hasn't said when counts as
    a morning runner (DEFAULT_SLOT). Someone who can't make that time drops
    out rather than sinking the rest. With
    must, only groups that include that person count. Returns the group, two
    or more, and the time it meets at, or an empty group.
    """
    best: tuple[list[dict[str, Any]], str | None] = ([], None)
    for slot in _SLOTS:
        group = [p for p in people if _free_at(p, day, slot)]
        if must is not None and must not in group:
            continue
        if len(group) >= 2 and len(group) > len(best[0]):
            timed = any(p["times"] or "day_slots" in p for p in group)
            best = (group, slot if timed else None)
    return best


def _km_range(kms: list[float | None]) -> tuple[float | None, float | None]:
    known = [k for k in kms if k]
    return (min(known), max(known)) if known else (None, None)


def week(week_of: date | None = None, today: date | None = None) -> dict[str, Any]:
    """The crew card's data for the week holding week_of (this week by default)."""
    me = _me()
    with _connect() as conn:
        row = conn.execute("SELECT crew_id FROM crew_members WHERE member = ?", (me.key,)).fetchone()
    if row is None:
        raise CrewError(
            "You're not in a crew yet. Ask a friend for their crew's invite code (like DC-7Q4M), "
            "or start a crew and share yours."
        )
    return _week(row[0], me.key, week_of, today)


def drop_none(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v is not None}


# A crew's page link: long and random, so it can't be guessed the way a
# six-character invite code could be.
_LINK_RE = re.compile(r"[A-Za-z0-9_-]{20,64}")


def public_week(link: str, week_of: date | None = None, today: date | None = None) -> dict[str, Any] | None:
    """The crew's week as anyone with its page link sees it, or None for a link that isn't on.

    The card's data with nobody as "you" and without the invite code: the
    link shows who runs when, and joining still goes through someone in the
    crew. Only this week and next, the two the crew keeps.
    """
    if not isinstance(link, str) or not _LINK_RE.fullmatch(link):
        return None
    with _connect() as conn:
        row = conn.execute("SELECT crew_id FROM crews WHERE link = ?", (link,)).fetchone()
    if row is None:
        return None
    today = today or clock.today()
    this_monday = today - timedelta(days=today.weekday())
    if week_of is not None:
        week_of = min(max(week_of, this_monday), this_monday + timedelta(days=7))
    return _week(row[0], None, week_of, today)


def set_link(on: bool, renew: bool = False) -> str | None:
    """Turn the crew's page link on (or swap it for a new one), or off. Its starter's alone to change."""
    me = _me()
    with _connect() as conn:
        row = conn.execute(
            "SELECT c.crew_id, c.owner, c.link FROM crew_members m JOIN crews c ON c.crew_id = m.crew_id WHERE m.member = ?",
            (me.key,),
        ).fetchone()
        if row is None:
            raise CrewError("You're not in a crew.")
        crew_id, owner, link = row
        if owner != me.key:
            raise CrewError("Only whoever started the crew can turn its link on or off. Ask them.")
        if not on:
            link = None
        elif renew or not link:
            link = secrets.token_urlsafe(18)
        conn.execute("UPDATE crews SET link = ? WHERE crew_id = ?", (link, crew_id))
    return link


def _week(crew_id: str, me_key: str | None, week_of: date | None, today: date | None) -> dict[str, Any]:
    today = today or clock.today()
    # On a Sunday this week is all but over: the week ahead is the one to plan.
    anchor = week_of or (today + timedelta(days=1) if today.weekday() == 6 else today)
    monday = anchor - timedelta(days=anchor.weekday())
    days = [monday + timedelta(days=i) for i in range(7)]
    with _connect() as conn:
        conn.execute("DELETE FROM crew_runs WHERE day < ?", (today.isoformat(),))
        crew_name, code, owner, club_json, link = conn.execute(
            "SELECT name, code, owner, club_json, link FROM crews WHERE crew_id = ?", (crew_id,),
        ).fetchone()
        conn.execute("DELETE FROM crew_slot_changes WHERE day < ?", (today.isoformat(),))
        members = conn.execute(
            "SELECT member, name, times, club, updated_on, by_hand, public_id, usual FROM crew_members "
            "WHERE crew_id = ? ORDER BY joined_at",
            (crew_id,),
        ).fetchall()
        keys = [m[0] for m in members]
        marks = ",".join("?" * len(keys))
        runs = conn.execute(
            f"SELECT member, day, kind, km, done FROM crew_runs WHERE member IN ({marks}) AND day BETWEEN ? AND ? ORDER BY day",
            (*keys, days[0].isoformat(), days[-1].isoformat()),
        ).fetchall()
        changes = conn.execute(
            f"SELECT member, day, slot, running FROM crew_slot_changes WHERE member IN ({marks}) AND day BETWEEN ? AND ?",
            (*keys, days[0].isoformat(), days[-1].isoformat()),
        ).fetchall()
    club = json.loads(club_json) if club_json else None
    club_day = days[DAYS.index(club["day"])] if club else None

    people: list[dict[str, Any]] = []
    for key, name, times, goes, updated_on, by_hand, public_id, usual in members:
        person = {
            "key": key, "name": name, "you": me_key is not None and key == me_key, "times": json.loads(times) if times else [],
            "club": bool(goes), "updated_on": updated_on, "runs": {},
        }
        if by_hand:
            person.update({"by_hand": True, "id": public_id, "usual": set(json.loads(usual) if usual else [])})
        people.append(person)
    by_key = {p["key"]: p for p in people}
    for key, day_text, kind, km, done in runs:
        by_key[key]["runs"].setdefault(day_text, []).append({"kind": kind, "km": km, **({"done": True} if done else {})})
    # Someone added by hand runs easy in the slots of their usual week, with
    # that week's changes, unless they haven't been back for a while.
    picked: dict[str, dict[str, bool]] = {}
    for key, day_text, slot, running in changes:
        picked.setdefault(key, {})[f"{day_text}|{slot}"] = bool(running)
    for person in people:
        if not person.get("by_hand"):
            continue
        seen = date.fromisoformat(person["updated_on"]) if person["updated_on"] else None
        person["stale"] = seen is None or (today - seen).days > STALE_DAYS
        person["day_slots"] = {}
        for day in days:
            slots = {s for s in _SLOTS if f"{DAYS[day.weekday()]}_{s}" in person["usual"]}
            for mark, running in picked.get(person["key"], {}).items():
                d, slot = mark.split("|")
                if d == day.isoformat():
                    (slots.add if running else slots.discard)(slot)
            if slots and not person["stale"]:
                person["day_slots"][day.isoformat()] = slots
                person["runs"][day.isoformat()] = [{"kind": "easy", "km": None, "when": [s for s in _SLOTS if s in slots]}]
        if not person["stale"]:
            # Their usual week stands for now: shown as current, not "as of".
            person["updated_on"] = today.isoformat()
        else:
            # Nor are they shown at the club run until they say they're still running.
            person["club"] = False

    def social(person: dict[str, Any], day: date) -> list[dict[str, Any]]:
        day_runs = person["runs"].get(day.isoformat(), [])
        # A day with a hard session is run alone, whatever else is on it: an
        # easy workout beside it is no reason to line them up (Nov 10).
        if any(r["kind"] == "hard" for r in day_runs):
            return []
        return [r for r in day_runs if r["kind"] in ("easy", "long") and not r.get("done")]

    together: list[dict[str, Any]] = []
    # The club's standing run is already fixed in everyone's week: it shows on
    # the grid for whoever goes, and is left out of the matching, so Daash
    # never announces a run the crew has done together for years.

    # Runs on the same day, easy or long, at times that meet. An
    # easy and a long run match too: the shared part is the shorter run and
    # the long-runner carries on. Nobody's run is ever moved to make a match.
    for day in days:
        if day < today:
            continue
        group, when = _best_group(day, [
            p for p in people
            if social(p, day) and not (club_day == day and p["club"])
        ])
        if not group:
            continue
        runs_there = [r for p in group for r in social(p, day)]
        kinds = {r["kind"] for r in runs_there}
        lo, hi = _km_range([r["km"] for r in runs_there])
        together.append({
            "date": day.isoformat(), "kind": kinds.pop() if len(kinds) == 1 else "mixed",
            "who": [p["name"] for p in group], "you_in": any(p["you"] for p in group),
            "km_lo": lo, "km_hi": hi, "when": when,
        })
    together.sort(key=lambda t: t["date"])

    out_members = []
    for p in people:
        grid = []
        for day in days:
            day_runs = p["runs"].get(day.isoformat(), [])
            cell = [{"kind": r["kind"], **({"km": r["km"]} if r["kind"] != "hard" and r["km"] else {}),
                     **({"when": r["when"]} if r.get("when") else {}),
                     **({"done": True} if r.get("done") else {})} for r in day_runs]
            if club_day == day and p["club"] and not any(r["kind"] == "hard" for r in day_runs):
                # Their run on the club's day is the club run; done, if they've run it.
                ran = any(r.get("done") and r["kind"] != "long" for r in cell)
                # At its start time, not the runner's usual one: a 6:45 club run
                # is a morning run for an evening runner too.
                at = _slot_at(club.get("time"))
                cell = [{"kind": "club", **({"km": club["km"]} if club.get("km") else {}),
                         **({"when": [at]} if at else {}), **({"done": True} if ran else {})}] + [r for r in cell if r["kind"] == "long"]
            grid.append(cell)
        out_members.append({
            **({"by_hand": True, "id": p["id"]} if p.get("by_hand") else {}),
            "name": p["name"], "you": p["you"],
            "times": ", ".join(_TIME_WORDS[t] for t in p["times"]) or None,
            "club": p["club"], "updated_on": p["updated_on"], "days": grid,
        })

    seen_by_member = me_key is not None
    return {
        "crew": drop_none({
            "name": crew_name, "code": code if seen_by_member else None, "members": len(people),
            "you_started_it": seen_by_member and owner == me_key,
            # The page link's token, for members: the card shows whether it's on.
            "link": link if seen_by_member else None,
        }),
        "club_run": ({**club, "day_name": _DAY_NAMES[DAYS.index(club["day"])]} if club else None),
        "week": {"starts": days[0].isoformat(), "ends": days[-1].isoformat()},
        "today": today.isoformat(),
        "members": out_members,
        "together": together,
        "group_message": group_message(crew_name, days, today, people, together, club, club_day,
                                       code if seen_by_member else None),
    }


def group_message(crew_name: str, days: list[date], today: date, people: list[dict[str, Any]],
                  together: list[dict[str, Any]], club: dict[str, Any] | None, club_day: date | None,
                  code: str | None) -> str:
    """The crew's week as a message for the group chat people already use.

    The whole calendar, day by day: who is running what, with the runs that
    line up marked, so the group can coordinate without opening Daash.
    """
    first, last = days[0], days[-1]
    span = (f"{first.day} to {last.day} {_MONTHS[last.month - 1]}" if first.month == last.month
            else f"{first.day} {_MONTHS[first.month - 1]} to {last.day} {_MONTHS[last.month - 1]}")
    lines = [f"{crew_name} \u00b7 {span}"]
    matched = {(t["date"]): t for t in together}
    for day in days:
        key = day.isoformat()
        bits: list[str] = []
        if club and club_day == day:
            going = [p["name"] for p in people if p["club"]]
            if going:
                when = _fmt_time(club.get("time"))
                bits.append("club run" + (f" {when}" if when else "") + " (" + ", ".join(going) + ")")
        for p in people:
            for r in p["runs"].get(key, []):
                if r.get("done") or club and club_day == day and p["club"] and r["kind"] == "easy":
                    continue
                if r["kind"] == "hard":
                    bits.append(f"{p['name']} hard")
                else:
                    km = f" {_fmt_km(r['km'])}k" if r["km"] else ""
                    bits.append(f"{p['name']} {r['kind']}{km}")
        if not bits:
            continue
        line = f"{_SHORT[day.weekday()]}: " + ", ".join(bits)
        t = matched.get(key)
        if t and day >= today:
            line += " \u2192 together" + (f", {t['when']}" if t.get("when") else "")
        if day < today:
            line = f"{_SHORT[day.weekday()]}: done"
        lines.append(line)
    if len(lines) == 1:
        lines.append("No runs in yet. Check your plan in Daash so it can see your week.")
    lines.append("")
    lines.append(f"In? Say so here. New to the crew? Tell your Daash the code {code}." if code else "In? Say so in the group.")
    return "\n".join(lines)


def _drop(conn: Any, key: str) -> None:
    """Everything kept for one member: their place, runs, and picks made by hand."""
    conn.execute("DELETE FROM crew_members WHERE member = ?", (key,))
    conn.execute("DELETE FROM crew_runs WHERE member = ?", (key,))
    conn.execute("DELETE FROM crew_slot_changes WHERE member = ?", (key,))


# --------------------------------------------------------------------------
# Runners without Daash, on the crew's page
# --------------------------------------------------------------------------
# Anyone with the crew's page link can add themselves: a first name, a
# four-digit PIN, and the slots of their usual week they run easy in, with
# changes for this week or next. The phone they used remembers them by a
# token; on another phone their name and PIN let them back in. Nothing else
# about them is kept, and past days go as everyone else's do.

STALE_DAYS = 21                 # not back for three weeks: shown, but not matched
MAX_BY_HAND = 15                # people added by hand per crew
PIN_TRIES = 5
PIN_LOCK_SECONDS = 15 * 60
_NAME = re.compile(r"^[^\W\d_][\w .'\-]{0,23}$", re.UNICODE)
_SLOT_CODES = {f"{d}_{s}" for d in DAYS for s in ("morning", "afternoon", "evening")}


class Locked(CrewError):
    """Too many wrong PINs: wait before trying again."""


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _pin_hash(pin: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(8)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200_000).hex()


def _pin_ok(pin: str, stored: str | None) -> bool:
    if not stored or "$" not in stored:
        return False
    return secrets.compare_digest(_pin_hash(pin, stored.split("$", 1)[0]), stored)


def _runner_name(name: Any) -> str:
    text = " ".join(str(name or "").split())
    if not _NAME.match(text):
        raise CrewError("A first name, up to 24 letters.")
    return text


def _clean_pin(pin: Any) -> str:
    text = str(pin or "").strip()
    if not re.fullmatch(r"\d{4}", text):
        raise CrewError("The PIN is four digits.")
    return text


def _clean_usual(usual: Any) -> list[str]:
    picks = sorted({str(x) for x in (usual or [])})
    if any(p not in _SLOT_CODES for p in picks):
        raise CrewError("Slots are a day and a time of day, such as tue_morning.")
    return picks


def _crew_for_link(conn: Any, link: str) -> str:
    if not isinstance(link, str) or not _LINK_RE.fullmatch(link):
        raise CrewError("This crew page isn't available.")
    row = conn.execute("SELECT crew_id FROM crews WHERE link = ?", (link,)).fetchone()
    if row is None:
        raise CrewError("This crew page isn't available.")
    return row[0]


def _runner(conn: Any, crew_id: str, token: Any) -> tuple:
    if not isinstance(token, str) or len(token) < 20:
        raise CrewError("Sign in with your name and PIN.")
    row = conn.execute(
        "SELECT member, public_id, name, usual, updated_on, club FROM crew_members "
        "WHERE crew_id = ? AND by_hand = 1 AND token_hash = ?",
        (crew_id, _hash(token)),
    ).fetchone()
    if row is None:
        raise CrewError("Sign in with your name and PIN.")
    return row


def add_runner(link: str, name: Any, pin: Any, usual: Any, today: date | None = None,
               club: bool = False) -> dict[str, Any]:
    """Someone without Daash joins the crew's week. Returns the token their phone keeps."""
    today = today or clock.today()
    clean, code, picks = _runner_name(name), _clean_pin(pin), _clean_usual(usual)
    with _connect() as conn:
        crew_id = _crew_for_link(conn, link)
        count = conn.execute("SELECT COUNT(*) FROM crew_members WHERE crew_id = ? AND by_hand = 1", (crew_id,)).fetchone()[0]
        if count >= MAX_BY_HAND:
            raise CrewError("This crew's page is full. Ask whoever started the crew to make room.")
        if conn.execute("SELECT 1 FROM crew_members WHERE crew_id = ? AND lower(name) = lower(?)", (crew_id, clean)).fetchone():
            raise CrewError(f"Someone in the crew is already called {clean}. Add an initial, or sign in if it's you.")
        token, public_id = secrets.token_urlsafe(24), secrets.token_urlsafe(8)
        conn.execute(
            "INSERT INTO crew_members (member, crew_id, name, times, club, updated_on, joined_at, by_hand, public_id, "
            "token_hash, pin_hash, usual) VALUES (?, ?, ?, NULL, ?, ?, ?, 1, ?, ?, ?, ?)",
            (f"h:{public_id}", crew_id, clean, 1 if club else 0, today.isoformat(), int(time.time()), public_id,
             _hash(token), _pin_hash(code), json.dumps(picks)),
        )
    return {"token": token, "id": public_id, "name": clean}


def runner_sign_in(link: str, runner_id: Any, pin: Any) -> dict[str, Any]:
    """Back in on another phone, by name (its id on the page) and PIN. Locks after five wrong tries."""
    now = int(time.time())
    with _connect() as conn:
        crew_id = _crew_for_link(conn, link)
        row = conn.execute(
            "SELECT member, public_id, name, pin_hash, fails, locked_until FROM crew_members "
            "WHERE crew_id = ? AND by_hand = 1 AND public_id = ?",
            (crew_id, str(runner_id or "")),
        ).fetchone()
        if row is None:
            raise CrewError("Nobody added by hand has that name in this crew.")
        key, public_id, name, stored, fails, locked_until = row
        if locked_until > now:
            raise Locked(f"Too many wrong PINs. Try again in {max(1, (locked_until - now) // 60)} minutes.")
        if not _pin_ok(str(pin or "").strip(), stored):
            fails += 1
            conn.execute(
                "UPDATE crew_members SET fails = ?, locked_until = ? WHERE member = ?",
                (0 if fails >= PIN_TRIES else fails, now + PIN_LOCK_SECONDS if fails >= PIN_TRIES else 0, key),
            )
            # Kept before refusing: the refusal would otherwise roll the count back.
            conn.commit()
            raise CrewError("That PIN isn't right." + (" Locked for 15 minutes." if fails >= PIN_TRIES else ""))
        token = secrets.token_urlsafe(24)
        conn.execute("UPDATE crew_members SET token_hash = ?, fails = 0, locked_until = 0 WHERE member = ?", (_hash(token), key))
    return {"token": token, "id": public_id, "name": name}


def runner(link: str, token: Any, today: date | None = None) -> dict[str, Any]:
    """What someone added by hand has set: their usual week, and changes to this week and next."""
    today = today or clock.today()
    with _connect() as conn:
        crew_id = _crew_for_link(conn, link)
        key, public_id, name, usual, updated_on, club = _runner(conn, crew_id, token)
        changes = conn.execute(
            "SELECT day, slot, running FROM crew_slot_changes WHERE member = ? AND day >= ? ORDER BY day",
            (key, today.isoformat()),
        ).fetchall()
    seen = date.fromisoformat(updated_on) if updated_on else None
    return {
        "id": public_id, "name": name, "usual": json.loads(usual) if usual else [], "club": bool(club),
        "changes": [{"day": d, "slot": s, "running": bool(r)} for d, s, r in changes],
        "stale": seen is None or (today - seen).days > STALE_DAYS,
    }


def update_runner(link: str, token: Any, usual: Any = None, changes: Any = None, still_running: bool = False,
                  today: date | None = None, club: bool | None = None) -> dict[str, Any]:
    """Change someone's usual week, a day this week or next, or whether they do the club run.

    Any change says they're still running.
    """
    today = today or clock.today()
    monday = today - timedelta(days=today.weekday())
    last = monday + timedelta(days=13)
    with _connect() as conn:
        crew_id = _crew_for_link(conn, link)
        key = _runner(conn, crew_id, token)[0]
        if usual is not None:
            conn.execute("UPDATE crew_members SET usual = ? WHERE member = ?", (json.dumps(_clean_usual(usual)), key))
        if club is not None:
            conn.execute("UPDATE crew_members SET club = ? WHERE member = ?", (1 if club else 0, key))
        for change in changes or []:
            if not isinstance(change, dict):
                raise CrewError("A change is a day, a slot and whether you're running.")
            try:
                day = date.fromisoformat(str(change.get("day")))
            except ValueError:
                raise CrewError("A change's day is YYYY-MM-DD.") from None
            slot = str(change.get("slot"))
            if not today <= day <= last or slot not in _SLOTS:
                raise CrewError("Changes are for this week or next, morning, afternoon or evening.")
            if change.get("running") is None:
                conn.execute("DELETE FROM crew_slot_changes WHERE member = ? AND day = ? AND slot = ?",
                             (key, day.isoformat(), slot))
            else:
                conn.execute(
                    "INSERT OR REPLACE INTO crew_slot_changes (member, day, slot, running) VALUES (?, ?, ?, ?)",
                    (key, day.isoformat(), slot, 1 if change["running"] else 0),
                )
        if usual is not None or changes or still_running or club is not None:
            conn.execute("UPDATE crew_members SET updated_on = ? WHERE member = ?", (today.isoformat(), key))
    return runner(link, token, today)


def remove_runner(link: str, token: Any) -> None:
    """Someone added by hand takes themselves off the crew's page, and everything kept for them goes."""
    with _connect() as conn:
        crew_id = _crew_for_link(conn, link)
        _drop(conn, _runner(conn, crew_id, token)[0])
