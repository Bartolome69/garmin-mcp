"""Run reviews for the web Coach chat: the context a good review needs, assembled before the model is called.

Until now a run review reached the model as "How did my run go?" plus a tool it
had to call itself, and the raw answer of that tool (every split, every key)
came back to it. It echoed the splits. A coach does something else: she knows
what the session was for, what the race is and how far off, where the block is,
what comes next, how the last few sessions of this kind went and how the
runner is today, and says what the run means.

This module is that knowledge, as a compact labelled block of plain text (about
1,000 tokens at most): never JSON, never an id, never a link. It is split so
that nearly all of it is pure and runs offline from the fixtures in
tests/fixtures/coach_review/:

    detect(text, ask, starter)   is this message a run review, and which run (pure)
    pick(...)                    which run it means: a day, a kind or the latest, from rows already read (pure)
    gather(...)                  the only I/O: the run, its workout, the similar sessions' laps
    build(raw, today)            the block, with the observations worked out by rule (pure)

What it reads, and what it costs: the plan, the recent activities, readiness
and fitness are what the chat already read for its system prompt (Held); the
run itself is what the model would have asked for anyway (and is handed to the
Turn so the model's own call is answered from it); the planned workout is
usually cached; and for a hard or long run the laps of at most three earlier
sessions, in parallel, kept 24 hours per person in a bounded map.

The block states observations, never causes: "heart rate rose 9 bpm across the
reps", not "because of ...". Heat, humidity and wind are measured conditions and
are named as such. tests/coach_review_test.py runs the Coach's own reply guard
(domain/coach_guard) over every fixture's block to hold that line.

The native app's run debrief (coach_lines.py) is a different surface with its own
hard limits and is untouched; this builder is its natural follow-up input.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Mapping, Sequence

from . import calibrated
from . import server as server_mod
from . import training_plan
from .domain import plan_frame
from .bounded import BoundedDict
from .coach_week import KIND_WORDS

log = logging.getLogger(__name__)

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
DAY_WORDS = {"monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2,
             "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5,
             "sunday": 6, "sun": 6}

# The most characters of block the model is given: about 1,100 tokens.
MAX_CHARS = 4500
# Types whose earlier sessions are worth their laps (a fast first rep, a drifting long run).
LAP_TYPES = ("threshold", "intervals", "race", "long")
# Types whose whole-run average says nothing about the work in them.
WORK_TYPES = ("threshold", "intervals")
SIMILAR_MAX = 3
NEXT_MAX = 5
# A first rep this much quicker than the last is a pattern worth naming; a drift this big likewise.
QUICK_FIRST_S = 4
DRIFT_BPM = 4
# An average this close to its range is inside it: a second or two a km is the watch, not the runner.
NEAR_S = 2
# Earlier sessions do not change: their laps are kept a day, and a session with no laps (or none readable)
# is remembered too, for a day or, when the read failed, five minutes, so a review never re-reads them.
SIMILAR_TTL = 24 * 3600
SIMILAR_FAILED_TTL = 300
_SIMILAR: BoundedDict = BoundedDict(2000)   # (person, activity id) -> (when, summary or None, ttl)


# -- is this message a run review? ----------------------------------------------------------

# What a message must say to be a run review typed in free text. A review phrase on its own is not
# enough ("review my race plan", "how was my sleep before the race", "analyze my session history"):
# it has to be about a run the person did, named by a word only a run has, or by "workout"/"session"
# with "my" and a recent day, and not about another sport, sleep, the plan or the crew.
RUN_OBJ = (r"(?:run|runs|ran|long run|easy run|recovery run|tempo(?: run)?|intervals?|threshold(?: run)?|parkrun|shakeout"
           r"|fartlek|hill repeats|track session|speed ?work)")
WEAK_OBJ = r"(?:workout|session)"
OWNER = r"(?:my|our|the|that|this|today'?s|yesterday'?s|last night'?s|(?:mon|tues|wednes|thurs|fri|satur|sun)day'?s)"
_GAP = r"[^?.!]{0,25}?"
REVIEW_PATTERNS = tuple(re.compile(p, re.I) for p in (
    rf"\bhow (?:was|were|did|is)\b{_GAP}\b{OWNER}\b{_GAP}\b{RUN_OBJ}\b",
    rf"\b(?:review|rate|analy[sz]e|critique|grade|break down)\b{_GAP}\b{OWNER}\b{_GAP}\b{RUN_OBJ}\b",
    rf"\b(?:thoughts on|what do you make of|talk me through|walk me through)\b{_GAP}\b{OWNER}?\b{_GAP}\b{RUN_OBJ}\b",
    rf"\bwas (?:it|that|my|the)\b{_GAP}\b{RUN_OBJ}\b{_GAP}\b(?:too \w+|ok|okay|good|fast|slow|hot|right|easy|hard)\b",
    rf"\bhow (?:was|did) (?:my|today'?s|yesterday'?s) {WEAK_OBJ}\b",
))
# Another subject, or not a run done: the plan, sleep, the crew, another sport, a future session.
NOT_A_RUN_REVIEW = re.compile(
    r"\b(?:gym|strength|weights?|lifting|ride|rides|riding|cycling|bike|swim|swimming|yoga|pilates|hike|hiking|sleep|crew|friends?"
    r"|race plan|training plan|plan for|my plan|history|tomorrow|next week|upcoming)\b", re.I)
# A question about the week or the plan as a whole is not about one run. "plan" alone is not here:
# the app's own ask is "How did my run on Sun 22 Nov (Easy run) go against the plan?".
WEEK_WORDS = re.compile(r"\b(this|my|the|last|next) week\b|\btraining going\b|\bam i on track\b|\bhow am i doing\b", re.I)


# One past run named another way (Dec 22): "what was my pace on Sunday's long run?", "why was my heart rate so high
# in my last tempo?". It needs three things: a run, a word that puts it in the past, and a question about what
# happened. A change, a plan or an app problem that happens to name a past run is none of these.
_DAY = r"(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?"
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_KIND = r"(?:long run|tempo|intervals?|threshold|parkrun|race|recovery run|easy run)"
_LONG_PAST = (rf"(?:\b(?:last|latest|previous|most recent)\s+(?:\w+\s+){{0,2}}?(?:{RUN_OBJ}|{WEAK_OBJ}|race)\b"
              rf"|\byesterday\b|\bthis morning\b|\blast night\b|\b(?:\d+|a|one|two|three|four|five|six) (?:days?|weeks?) ago\b"
              rf"|\blast week(?:end)?(?:'s)?\s+{_KIND}\b|\b{_KIND}\s+(?:from\s+)?last week(?:end)?\b)")
# A weekday or a date can be ahead ("what's Thursday's session?"), so those need a past verb with them.
_MAYBE_PAST = (rf"(?:\btoday'?s\b|\b(?:on|last) {_DAY}\b|\b{_DAY}'?s\b"
               rf"|\b\d{{1,2}}(?:st|nd|rd|th)?(?: of)? {_MONTH}\b|\b{_MONTH} \d{{1,2}}\b)")
_DID = r"\b(?:was|were|did|went|ran|felt|looked|happened)\b"
_ASKED = (r"\b(?:how|why|what|did|was|were|compare|review|analy[sz]e|rate|look at|tell me about|thoughts|feedback"
          r"|talk me through|walk me through|break down)\b")
PAST_RUN = re.compile(rf"(?=.*(?:{_LONG_PAST}|(?=.*{_DID}).*{_MAYBE_PAST}))"
                      rf"(?=.*\b(?:{RUN_OBJ}|{WEAK_OBJ}|race)\b)(?=.*{_ASKED})", re.I | re.S)
NOT_ABOUT_IT = re.compile(
    r"\b(?:move|swap|shift|switch|resched\w*|postpone|skip|cancel|change|replace|adjust|delete|remove|add|create|build|put"
    r"|should i|shall i|can i|could i|do i|will i|miss(?:ed)?|didn'?t (?:do|run|go|manage)|next|upcoming|instead"
    r"|sync\w*|upload\w*|show(?:ing|s)? up|not showing|isn'?t showing|count(?:ed|s)? (?:as|for|towards?)|how many|my coach|watch)\b", re.I)
# "Last week" about one run ("how did last week's long run go?") is that run, not the week.
ONE_LAST_WEEK = re.compile(rf"\blast week(?:end)?(?:'s)?\s+{_KIND}\b|\b{_KIND}\s+(?:from\s+)?last week(?:end)?\b", re.I)
# Korean, the app's other language: a run, and a word that asks how it went or puts it in the past with a question.
KO_RUN = r"(?:러닝|달리기|런닝|롱런|장거리|템포|인터벌|조깅|파크런|이지런|회복런|역치)"
KO_REVIEW = re.compile(rf"{KO_RUN}.{{0,20}}(?:어땠|어떘|분석|평가|리뷰|돌아봐|왜 .{{0,20}}(?:높|빨|느|힘들))"
                       rf"|(?:어제|그저께|지난|최근|마지막|오늘 아침).{{0,20}}{KO_RUN}.{{0,30}}(?:\?|나요|까요|어때|봐)", re.S)
KO_NOT = re.compile(r"옮겨|바꿔|바꾸|취소|내일|다음|계획|이번 주|이번주|수면|잠|자전거|수영|근력|삭제|추가")


_INTERVALS_ID = re.compile(r"i\d{1,15}")


def run_id(value: Any) -> int | str | None:
    """An activity id as the review keys it: Garmin's number, or Intervals.icu's "i" and digits (Dec 20: an
    Intervals.icu account's runs carry "i123" ids, and int() of one failed every run review it asked for).
    None for anything else."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    text = str(value if value is not None else "").strip()
    if text.isascii() and text.isdigit() and 0 < len(text) <= 15:
        return int(text) or None
    return text if _INTERVALS_ID.fullmatch(text) else None


# The empty conversation's chip that is a review, word for word (chat_pilot.STARTERS).
LAST_RUN_STARTER = "How did my last run go?"


@dataclass(frozen=True)
class ReviewAsk:
    """What a turn is about, decided before any model call."""
    activity_id: int | str | None
    day: date | None
    how: str   # "ask" (the run screen's Ask the coach) or "text" (typed)


# A long message is a story with a question in it, not a question about one run.
PAST_RUN_MAX = 300


def detect(text: str, ask: Mapping[str, Any] | None, starter: bool) -> ReviewAsk | None:
    """A ReviewAsk when this message is a run review, else None (the usual flow)."""
    if starter:
        # One starter is a review (Dec 22); the others change the plan or ask about it.
        return ReviewAsk(None, None, "text") if text == LAST_RUN_STARTER else None
    if ask:
        ctx = ask.get("context") or {}
        if run_id(ctx.get("activity_id")) is not None and ask.get("review") is not False:
            day = None
            try:
                day = date.fromisoformat(str(ctx.get("date")))
            except ValueError:
                pass
            return ReviewAsk(run_id(ctx["activity_id"]), day, "ask")
        return None
    said = (text or "").replace("\u2019", "'")
    if KO_REVIEW.search(said) and not KO_NOT.search(said):
        return ReviewAsk(None, None, "text")
    if (WEEK_WORDS.search(said) and not ONE_LAST_WEEK.search(said)) or NOT_A_RUN_REVIEW.search(said):
        return None
    if any(rx.search(said) for rx in REVIEW_PATTERNS):
        return ReviewAsk(None, None, "text")
    if len(said) <= PAST_RUN_MAX and PAST_RUN.search(said) and not NOT_ABOUT_IT.search(said):
        return ReviewAsk(None, None, "text")
    return None


def _run_type(kind: Any) -> bool:
    return "run" in str(kind or "").lower()


_NUMBER_WORDS = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_KO_DAYS = ("월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일")


def _month_day(day: str, month: int, today: date) -> date | None:
    """The latest such date that isn't ahead."""
    for year in (today.year, today.year - 1):
        try:
            d = date(year, month, int(day))
        except ValueError:
            continue
        if d <= today:
            return d
    return None


def _day_in(text: str, today: date) -> date | None:
    """The day a message names ("yesterday", "on Sunday", "1 Dec", "3 days ago"), or None when it names none."""
    low = (text or "").lower()
    if re.search(r"\bday before yesterday\b|그저께|그제", low):
        return today - timedelta(days=2)
    if re.search(r"\b(?:yesterday|last night)\b|어제", low):
        return today - timedelta(days=1)
    if m := re.search(r"\b(\d{1,3}|a|one|two|three|four|five|six) days? ago\b", low):
        return today - timedelta(days=int(m.group(1)) if m.group(1).isdigit() else _NUMBER_WORDS[m.group(1)])
    if m := re.search(r"\b(20\d\d)-(\d{2})-(\d{2})\b", low):
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    months = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
    if m := re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?({months})", low):
        if d := _month_day(m.group(1), MONTHS.index(m.group(2).capitalize()) + 1, today):
            return d
    if m := re.search(rf"\b({months})[a-z]*\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", low):
        if d := _month_day(m.group(2), MONTHS.index(m.group(1).capitalize()) + 1, today):
            return d
    if m := re.search(r"(\d{1,2})월\s*(\d{1,2})일", low):
        if 1 <= int(m.group(1)) <= 12 and (d := _month_day(m.group(2), int(m.group(1)), today)):
            return d
    if re.search(r"\b(today|today's|this morning|tonight|this evening|just now)\b|오늘", low):
        return today
    for word, wd in [*DAY_WORDS.items(), *((w, n) for n, w in enumerate(_KO_DAYS))]:
        if re.search(rf"\b{word}(?:'s|s)?\b" if word.isascii() else word, low):
            # The latest such weekday, today included; "last Sunday" said on a Sunday is a week ago.
            back = (today.weekday() - wd) % 7
            return today - timedelta(days=back or (7 if re.search(rf"\blast {word}\b", low) else 0))
    return None


# The kind of run a message names, as the plan's types.
_KINDS = (("long", r"\blong runs?\b|롱런|장거리"), ("threshold", r"\b(?:tempo|threshold)\b|템포|역치"),
          ("intervals", r"\b(?:intervals?|track session|hill repeats|speed ?work|fartlek)\b|인터벌"),
          ("race", r"\b(?:race|parkrun)\b|파크런"), ("recovery", r"\brecovery run\b|회복런"), ("easy", r"\beasy run\b|이지런"))
_LATEST = re.compile(r"\b(?:last|latest|previous|most recent)\b|지난|최근|마지막", re.I)


def kind_in(text: str) -> str | None:
    return next((kind for kind, rx in _KINDS if re.search(rx, text or "", re.I)), None)


@dataclass(frozen=True)
class _Seen:
    """One recorded run as the chat already knows it."""
    day: date
    start: str
    aid: int | str
    kind: str | None
    name: str


def _seen(activities: Any, plan: Any, today: date) -> list[_Seen]:
    """Every recorded run already read, newest first: the recent activities, and the runs the plan's sessions
    were matched to, which go back to the start of the plan."""
    out: dict[str, _Seen] = {}
    rows = activities.get("activities") if isinstance(activities, Mapping) else None
    for a in rows or []:
        if not isinstance(a, Mapping) or not _run_type(a.get("type")) or run_id(a.get("activity_id")) is None:
            continue
        try:
            day = date.fromisoformat(str(a.get("start_local"))[:10])
        except ValueError:
            continue
        row = find_row(plan, a["activity_id"])
        out[str(a["activity_id"])] = _Seen(day, str(a.get("start_local")), run_id(a["activity_id"]),
                                           (row or {}).get("type"), str(a.get("name") or ""))
    for s in _sessions(plan):
        aid, day = run_id(s.get("activity_id")), _row_day(s)
        if aid is None or day is None or str(aid) in out or not str(s.get("status") or "").startswith("done") \
                or str(s.get("sport") or "run") not in ("run", "running"):
            continue
        out[str(aid)] = _Seen(day, day.isoformat(), aid, s.get("type"), str(s.get("name") or ""))
    return sorted((r for r in out.values() if r.day <= today), key=lambda r: r.start, reverse=True)


def _is_kind(r: _Seen, kind: str) -> bool:
    return r.kind == kind or kind_in(r.name) == kind


# Several runs, or one from longer ago than a day or a "last" can name: the usual flow, where Coach looks them up.
_NOT_ONE = re.compile(r"\b(?:last|past|previous) (?:\d+|two|three|four|five|few|couple)\b|\bweeks? ago\b|\bmonths? ago\b"
                      r"|\blast (?:month|year)\b|\bbefore last\b|\bsecond (?:to )?last\b|\bruns before\b|지난달|주 전", re.I)
# With no day named and no "last", the run meant is a recent one.
RECENT_DAYS = 14
# "My long run two weeks ago" names one run when it names the kind: the one nearest that day.
_WEEKS_AGO = re.compile(r"\b(\d{1,2}|a|one|two|three|four|five|six) weeks? ago\b", re.I)
WEEKS_AGO_WITHIN = 4


def _weeks_ago(text: str, kind: str | None, runs: Sequence["_Seen"], today: date) -> int | str | None:
    """The run of the kind named nearest to that many weeks ago (the newer of two as near), or None."""
    m = _WEEKS_AGO.search(text or "")
    if not m or not kind or re.search(r"\bruns\b|\bsince\b|\bcompare", text, re.I):
        return None
    n = int(m.group(1)) if m.group(1).isdigit() else _NUMBER_WORDS[m.group(1).lower()]
    day = today - timedelta(weeks=n)
    near = [r for r in runs if _is_kind(r, kind) and abs((r.day - day).days) <= WEEKS_AGO_WITHIN]
    return min(near, key=lambda r: abs((r.day - day).days)).aid if near else None


@dataclass(frozen=True)
class Pick:
    """The run a message means: its id, or the day to read when it isn't among the runs already held."""
    activity_id: int | str | None = None
    read_day: date | None = None


def pick(text: str, activities: Any, plan: Any, today: date) -> Pick:
    """The run to review when the message gives no id (Dec 22: however old, not only the last three days).

    A day named ("yesterday", "on 1 Dec") is that day's run or none, never another day's: when it isn't held,
    read_day says to read it. A kind named ("my last long run") is the latest of that kind. Else the latest run."""
    runs = _seen(activities, plan, today)
    kind = kind_in(text)
    named = _day_in(text, today)
    if named is None and _NOT_ONE.search(text or ""):
        return Pick(_weeks_ago(text, kind, runs, today))
    if named is not None:
        if named > today:
            return Pick()
        same = [r for r in runs if r.day == named]
        if not same:
            return Pick(read_day=named)
        return Pick(next((r.aid for r in same if kind and _is_kind(r, kind)), same[0].aid))
    if ONE_LAST_WEEK.search(text or ""):
        monday = today - timedelta(days=today.weekday())
        runs = [r for r in runs if monday - timedelta(days=7) <= r.day < monday]
        return Pick(next((r.aid for r in runs if kind and _is_kind(r, kind)), None))
    if not _LATEST.search(text or ""):
        runs = [r for r in runs if (today - r.day).days <= RECENT_DAYS]
    if not runs:
        return Pick()
    if kind and (_LATEST.search(text or "") or not (runs[0].day == today and runs[0].kind is None)):
        # A run from today the plan didn't match may be the very one they mean; an older one is taken at its kind.
        found = next((r.aid for r in runs if _is_kind(r, kind)), None)
        if found is not None:
            return Pick(found)
    return Pick(runs[0].aid)


def on_day(activities: Any, day: date, text: str = "") -> int | str | None:
    """The run in a day's own read (Pick.read_day): the kind named, else the longest."""
    rows = activities.get("activities") if isinstance(activities, Mapping) else None
    runs = [a for a in rows or [] if isinstance(a, Mapping) and _run_type(a.get("type"))
            and run_id(a.get("activity_id")) is not None and str(a.get("start_local"))[:10] == day.isoformat()]
    if not runs:
        return None
    kind = kind_in(text)
    best = next((a for a in runs if kind and kind_in(str(a.get("name") or "")) == kind), None) \
        or max(runs, key=lambda a: _num(a.get("distance_km")) or 0)
    return run_id(best["activity_id"])


# -- what was read ------------------------------------------------------------------------------

@dataclass
class Held:
    """What the chat's system prompt already read: no second read of any of it."""
    plan: Any
    activities: Any
    readiness: Any
    fitness: Any
    # The frame the app's Plan, Block and Today read (native.leading_frame), so a plan made in the app
    # is counted the same here. None: the Garmin calendar's own frame, as read.
    frame: Any = None


@dataclass
class Review:
    text: str
    parts: dict[str, Any] = field(default_factory=dict)
    activity_id: int | str | None = None
    chars: int = 0
    details: dict | None = None
    similar_calls: int = 0
    # What the rules read from the run (see _Block.basis_line): "cut", "quick", "slow_hot", "slow", "inside" or
    # "none"; the observations behind it ("firstrep", "hrrise", "drift"); and whether readiness is low.
    lean: str = "none"
    flags: frozenset = frozenset()
    low_readiness: bool = False
    notable: bool = False
    race_name: str = ""

    @property
    def applies(self) -> bool:
        return bool(self.text)

    def parts_text(self) -> str:
        """Which parts the block had, for the analytics event: "run,plan,goal,similar:2"."""
        out = []
        for key, value in self.parts.items():
            if key == "similar":
                out.append(f"similar:{value}")
            elif value:
                out.append(key)
        return ",".join(out)


async def read_details(activity_id: int | str) -> Any:
    return await server_mod.get_activity_details(activity_id)


async def read_workout(workout_id: Any) -> Any:
    return await server_mod.get_workout(int(workout_id))


async def read_splits(activity_id: int | str) -> Any:
    # The same cached read the run screen makes (app.py: today_splits), so an earlier session costs nothing
    # when its screen was opened.
    aid = run_id(activity_id)
    return await server_mod._read(("today_splits", aid), SIMILAR_TTL, lambda c: c.get_activity_splits(aid))


async def _quiet(coro: Any, seconds: float) -> Any:
    """A read that may fail: a part left out, never the turn."""
    try:
        return await asyncio.wait_for(coro, seconds)
    except Exception as exc:  # noqa: BLE001 - the block says what could not be read
        log.info("run review read failed: %s", type(exc).__name__)
        return {"error": type(exc).__name__}


def _ok(value: Any) -> bool:
    return isinstance(value, Mapping) and not value.get("error")


# -- the plan's rows ----------------------------------------------------------------------------

def _sessions(plan: Any) -> list[dict[str, Any]]:
    if not isinstance(plan, Mapping):
        return []
    return [s for w in plan.get("weeks") or [] if isinstance(w, Mapping)
            for s in w.get("sessions") or [] if isinstance(s, Mapping)]


def find_row(plan: Any, activity_id: Any) -> dict[str, Any] | None:
    """The planned session this run was matched to."""
    if not activity_id:
        return None
    return next((s for s in _sessions(plan) if str(s.get("activity_id")) == str(activity_id)), None)


def part_row(plan: Any, activity_id: Any) -> dict[str, Any] | None:
    """The planned session this run counts with, when the session's main run is another recording (Dec 24)."""
    return next((s for s in _sessions(plan) if activity_id and str(s.get("activity_id")) != str(activity_id) and any(
        str(r.get("activity_id")) == str(activity_id) for r in (s.get("match") or {}).get("runs") or [])), None)


def apart_runs(row: Mapping[str, Any] | None) -> list[Mapping[str, Any]]:
    """The other recordings a session was saved as (a cool-down on its own), as the match lists them."""
    return [r for r in ((row or {}).get("match") or {}).get("runs") or []
            if str(r.get("activity_id")) != str((row or {}).get("activity_id"))]


def _row_day(s: Mapping[str, Any]) -> date | None:
    try:
        return date.fromisoformat(str(s.get("done_on") or s.get("date"))[:10])
    except ValueError:
        return None


def similar_rows(plan: Any, row: Mapping[str, Any] | None, activity_id: Any, before: date | None,
                 limit: int = SIMILAR_MAX) -> list[dict[str, Any]]:
    """The last `limit` done sessions of the same type before this run, newest first."""
    if not row or not row.get("type"):
        return []
    out = []
    for s in _sessions(plan):
        if s.get("type") != row.get("type") or not str(s.get("status") or "").startswith("done"):
            continue
        if str(s.get("activity_id")) == str(activity_id) or not s.get("activity_id"):
            continue
        day = _row_day(s)
        if day is None or (before is not None and day >= before):
            continue
        out.append(s)
    out.sort(key=lambda s: _row_day(s) or date.min, reverse=True)
    return out[:limit]


def block_race(plan: Any, today: date) -> tuple[date, Mapping[str, Any]] | None:
    """The race the block running now ends on, or None. With a second block after it (a half, then the build to a
    marathon) this is the race the runner is training for now; a tune-up inside a block is not."""
    cur = plan.get("current_plan") if isinstance(plan, Mapping) else None
    ends = plan_frame.race_day((cur or {}).get("ends"))
    if not ends:
        return None
    found = [(d, r) for r in plan.get("races") or [] if isinstance(r, Mapping) and r.get("tier") in ("goal", "key")
             and (d := plan_frame.race_day(r.get("date"))) and d >= today and abs((d - ends).days) <= 7]
    return min(found, key=lambda x: abs((x[0] - ends).days)) if found else None


def block_phases(plan: Any, frame: Any) -> tuple[list[tuple[str, int, int, date, date]], Mapping[str, Any] | None]:
    """The frame's phases as (name, from week, to week, first day, last day), and the block after this one.

    The frame counts a second block's weeks into the plan, and until that block has phases of its own the last one here
    is stretched over it (a two week taper read as eighteen): the phases stop where their own block does."""
    phases = [(p.name, p.from_week, p.to_week, p.starts, p.ends) for p in (frame.phases if frame else ())]
    after = plan.get("upcoming_plan") if isinstance(plan, Mapping) and plan.get("current_plan") else None
    ends = plan_frame.race_day(((plan or {}).get("current_plan") or {}).get("ends")) if after else None
    if not ends or not phases or not phases[-1][3] <= ends < phases[-1][4]:
        return phases, after
    name, first, _, starts, _ = phases[-1]
    return phases[:-1] + [(name, first, first + (ends - starts).days // 7, starts, ends)], after


# -- numbers ------------------------------------------------------------------------------------

def _pace_s(text: Any) -> int | None:
    m = re.match(r"\s*(\d{1,2}):(\d{2})\b", str(text or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _mmss(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 60}:{s % 60:02d}"


def _pace_text(seconds: float) -> str:
    return f"{_mmss(seconds)} /km"


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _mean(values: Iterable[float]) -> float | None:
    vals = [v for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def _dt(d: date | None, year: bool = False) -> str:
    if d is None:
        return "an unknown day"
    return f"{DAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]}" + (f" {d.year}" if year else "")


def _kind_words(s: Mapping[str, Any]) -> str:
    """A session by its name when that has no figures ("Shakeout with strides"), else its kind: "Tempo 4 x 2 km" is a tempo."""
    name, kind = _name(s.get("name")), str(s.get("type") or "")
    return name if kind == "race" or not re.search(r"\d", name) else KIND_WORDS.get(kind) or kind or "session"


def _name(value: Any) -> str:
    return training_plan.strip_tag(str(value or "Workout")).strip() or "Workout"


def _list_words(items: Sequence[Any]) -> str:
    items = [str(i) for i in items]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _reps_words(idx: Sequence[int]) -> str:
    return ("rep " if len(idx) == 1 else "reps ") + _list_words(idx)


def _is_stride(km: float | None, secs: float | None) -> bool:
    # server.STRIDE_LAP_*: bursts of 30 s or less and 200 m or less are strides, not the session's reps.
    return bool(km is not None and secs is not None and km <= 0.2 and secs <= 30)


# A rep, as this module reads one: its distance, pace in seconds per km and average heart rate.
Rep = dict[str, Any]


# One lap, however it was read: what the watch marked it as, km, seconds and average heart rate.
_Lap = tuple[str | None, float, float, float | None]
_EASED = ("recovery", "rest")
_AROUND = ("warmup", "cooldown")


def _reps(laps: Sequence[_Lap], hard: bool) -> list[Rep]:
    """The work reps among a run's laps.

    Marked "interval" by the watch, those. Often it leaves the work unmarked and marks only what is around it (as
    server._reps found): then the unmarked laps between recoveries are the reps, and in a hard session the unmarked
    laps after a warm-up are its work block. Until Dec 22 only marked ones counted here, so a session of reps run on
    target was held to its whole-run average, warm-up and all, and called slow. Laps of one rep are one rep."""
    kept: list[_Lap] = []
    stride = False
    for lap in laps:
        if stride and lap[0] in _EASED:
            continue    # the jog after a stride
        stride = lap[0] in (None, "interval") and _is_stride(lap[1], lap[2])
        if not stride:
            kept.append(lap)
    marks = [lap[0] for lap in kept]
    marked = "interval" in marks
    if marked:
        work = [m == "interval" for m in marks]
    elif hard and any(m in _EASED + _AROUND for m in marks):
        work = [m is None for m in marks]
    else:
        return []
    groups: list[list[_Lap]] = []
    before = False
    for lap, w in zip(kept, work):
        if w and before:
            groups[-1].append(lap)
        elif w:
            groups.append([lap])
        before = w
    if marked and len(groups) == 1:
        groups = [[lap] for lap in groups[0]]   # one long stretch of marked work keeps its laps
    out: list[Rep] = []
    for group in groups:
        km, secs = sum(g[1] for g in group), sum(g[2] for g in group)
        timed = [(g[3], g[2]) for g in group if g[3]]
        hr = sum(h * t for h, t in timed) / sum(t for _, t in timed) if timed else None
        out.append({"km": round(km, 2), "pace": round(secs / km), "hr": round(hr) if hr else None})
    return out


def _split_laps(splits: Any) -> list[_Lap]:
    """The run's own splits (server._summarise_lap rows) as laps."""
    out: list[_Lap] = []
    for row in splits or []:
        if not isinstance(row, Mapping):
            continue
        pace, km = _pace_s(row.get("pace_per_km")), _num(row.get("distance_km"))
        if pace is not None and km:
            out.append((row.get("intensity"), km, pace * km, _num(row.get("avg_hr"))))
    return out


def reps_from_splits(splits: Any, hard: bool = True) -> list[Rep]:
    """The work reps of this run's own splits. `hard`: the session is one with work in it, not an easy or long run."""
    return _reps(_split_laps(splits), hard)


def _step_km(amount: Any) -> float | None:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(km|m|mi)\s*", str(amount or ""))
    return float(m.group(1)) * {"km": 1, "m": 0.001, "mi": 1.609344}[m.group(2)] if m else None


def parts_from_splits(steps: Any, splits: Any) -> list[dict[str, Any]]:
    """A run planned in parts with different targets (a long run with a quick finish): each part as it was run.
    [] when it has one target, when a part isn't a distance, or when the laps don't fall where the parts do."""
    rows = [s for s in steps or [] if isinstance(s, Mapping)]
    if len(rows) < 2 or len({str(s.get("target")) for s in rows if s.get("target")}) < 2:
        return []
    laps, out, i = _split_laps(splits), [], 0
    for step in rows:
        want = _step_km(step.get("amount")) if step.get("kind") != "repeat" else None
        if want is None:
            return []
        slack, km, secs, timed = max(0.1, 0.03 * want), 0.0, 0.0, []
        while i < len(laps) and km < want - slack:
            _, lap_km, lap_s, hr = laps[i]
            km, secs, i = km + lap_km, secs + lap_s, i + 1
            if hr:
                timed.append((hr, lap_s))
        if not km or abs(km - want) > slack:
            return []
        out.append({"km": round(km, 1), "pace": round(secs / km), "target": step.get("target"), "kind": step.get("kind"),
                    "hr": round(sum(h * t for h, t in timed) / sum(t for _, t in timed)) if timed else None})
    return out


def plain_rows(splits: Any) -> list[tuple[float, float | None, float]]:
    """(pace, hr, km) of the unmarked laps of a steady run, for heart rate drift."""
    out = []
    for row in splits or []:
        if not isinstance(row, Mapping) or row.get("intensity") in ("interval", "recovery", "rest", "warmup", "cooldown"):
            continue
        pace, km = _pace_s(row.get("pace_per_km")), _num(row.get("distance_km"))
        if pace is not None and km and km >= 0.5:
            out.append((float(pace), _num(row.get("avg_hr")), km))
    return out


def drift_of(rows: Sequence[tuple[float, float | None, float]]) -> dict[str, float] | None:
    """Heart rate in the second half of a steady run against the first, with pace within 4 s/km.
    Only for 6 km or more of laps with heart rate; None when pace itself moved or there is too little."""
    rows = [r for r in rows if r[1]]
    if len(rows) < 6 or sum(r[2] for r in rows) < 6:
        return None
    half = len(rows) // 2
    first, second = rows[:half], rows[half:]
    p1, p2 = _mean(r[0] for r in first), _mean(r[0] for r in second)
    if p1 is None or p2 is None or abs(p1 - p2) > 4:
        return None
    return {"bpm": round(_mean(r[1] for r in second) - _mean(r[1] for r in first)), "pace": round(_mean([p1, p2]))}


def lap_summary(raw: Any, hard: bool = True) -> dict[str, Any] | None:
    """What an earlier session's raw laps (Garmin's lapDTOs) say: its reps and its drift. Small enough to keep."""
    laps = raw.get("lapDTOs") if isinstance(raw, Mapping) else None
    if not isinstance(laps, list) or not laps:
        return None
    rows: list[_Lap] = []
    plain: list[tuple[float, float | None, float]] = []
    for lap in laps:
        if not isinstance(lap, Mapping):
            continue
        metres = _num(lap.get("distance"))
        secs = _num(lap.get("duration")) or _num(lap.get("movingDuration"))
        if not metres or not secs:
            continue
        kind = str(lap.get("intensityType") or "").lower()
        mark = kind if kind in ("interval", *_EASED, *_AROUND) else None
        km, hr = metres / 1000.0, _num(lap.get("averageHR"))
        rows.append((mark, km, secs, hr))
        if mark is None and metres >= 500:
            plain.append((secs / km, hr, km))
    reps = _reps(rows, hard)
    drift = drift_of(plain) if not reps else None
    return {"reps": reps[:16], "drift": drift["bpm"] if drift else None}


# -- gather: the only I/O ---------------------------------------------------------------------------

async def gather(rv: ReviewAsk, held: Held, *, person: str | None = None, today: date,
                 seconds: float = 8.0, details: Any = None) -> dict[str, Any]:
    """Everything the block needs that the chat has not already read.

    `details` is the run's own read, when the caller started it early (a task or coroutine).
    Any read that fails leaves its part out. Returns the raw dict build() takes.
    """
    raw: dict[str, Any] = {"plan": held.plan, "activities": held.activities, "readiness": held.readiness,
                           "fitness": held.fitness, "today": today, "details": None, "workout": None,
                           "similar": {}, "similar_calls": 0, "frame": held.frame}
    aid = rv.activity_id
    if not aid:
        return raw
    if details is None:
        details = _quiet(read_details(aid), seconds)
    found = await details
    if _ok(found):
        raw["details"] = found
    row = find_row(held.plan, aid)
    jobs: dict[str, Any] = {}
    if row and row.get("workout_id"):
        jobs["workout"] = _quiet(read_workout(row["workout_id"]), seconds)
    run_day = None
    summary = (found or {}).get("summary") if isinstance(found, Mapping) else None
    if isinstance(summary, Mapping):
        try:
            run_day = date.fromisoformat(str(summary.get("start_local"))[:10])
        except ValueError:
            run_day = None
    run_day = run_day or rv.day or (_row_day(row) if row else None)
    sims = similar_rows(held.plan, row, aid, run_day)
    fetch: list[int] = []
    if row and row.get("type") in LAP_TYPES:
        now = time.monotonic()
        for s in sims:
            sid = run_id(s["activity_id"])
            if sid is None:
                continue
            kept = _SIMILAR.get((person, sid)) if person else None
            if kept and now - kept[0] < kept[2]:
                if kept[1] is not None:
                    raw["similar"][sid] = kept[1]
            else:
                fetch.append(sid)
        for sid in fetch:
            jobs[f"s{sid}"] = _quiet(read_splits(sid), min(seconds, 3.0))
        ran = {run_id(s["activity_id"]): calibrated.row_km(s) for s in sims}
    if jobs:
        done = dict(zip(jobs, await asyncio.gather(*jobs.values())))
        if _ok(done.get("workout")):
            raw["workout"] = done["workout"]
        for sid in fetch:
            laps = done.get(f"s{sid}")
            if _ok(laps):
                laps = calibrated.listed_laps(laps, ran.get(sid))
                # Read fine: its summary, or an empty one when it has no laps (kept all the same).
                summary_ = lap_summary(laps, _hard(row)) or {"reps": [], "drift": None}
                raw["similar"][sid] = summary_
                if person:
                    _SIMILAR[(person, sid)] = (time.monotonic(), summary_, SIMILAR_TTL)
            elif person:
                _SIMILAR[(person, sid)] = (time.monotonic(), None, SIMILAR_FAILED_TTL)
        raw["similar_calls"] = len(fetch)
    return raw


# -- build: the block ---------------------------------------------------------------------------------

def _hard(row: Mapping[str, Any] | None) -> bool:
    """Whether a session has work in it to tell apart: not an easy, recovery or long run. A run off the plan may have."""
    return (row or {}).get("type") not in ("easy", "recovery", "long")


def _steps_text(steps: Any) -> str:
    kinds = {"warmup": "warm-up", "cooldown": "cool-down", "recovery": "recovery", "rest": "rest",
             "interval": "run", "other": "run"}

    def one(step: Mapping[str, Any]) -> str:
        if step.get("kind") == "repeat":
            inner = ", ".join(one(s) for s in step.get("steps") or [] if isinstance(s, Mapping))
            return f"{step.get('times', '?')} x ({inner})"
        label = kinds.get(str(step.get("kind")), "run")
        amount = step.get("amount") or ""
        target = str(step.get("target") or "").replace("–", "-")
        return f"{amount} {label}".strip() + (f" at {target}" if target else "")

    return ", ".join(one(s) for s in steps or [] if isinstance(s, Mapping))


def _planned_reps(steps: Any) -> int | None:
    total = 0
    for s in steps or []:
        if isinstance(s, Mapping) and s.get("kind") == "repeat":
            has_work = any(isinstance(i, Mapping) and i.get("kind") in ("interval", "other") for i in s.get("steps") or [])
            if has_work:
                total += int(s.get("times") or 0)
    return total or None


def _target_window(target: Any) -> tuple[int, int] | None:
    m = re.search(r"(\d{1,2}):(\d{2})\s*[–-]\s*(\d{1,2}):(\d{2})", str(target or ""))
    if not m:
        return None
    a, b = int(m.group(1)) * 60 + int(m.group(2)), int(m.group(3)) * 60 + int(m.group(4))
    return min(a, b), max(a, b)


def _hr_target(target: Any) -> tuple[int, int] | None:
    text = str(target or "").replace("–", "-")
    cap = re.search(r"up to\s*(\d{2,3})\s*bpm", text)
    if cap:
        return 0, int(cap.group(1))
    m = re.search(r"(\d{2,3})\s*-\s*(\d{2,3})\s*bpm", text)
    return (min(int(m.group(1)), int(m.group(2))), max(int(m.group(1)), int(m.group(2)))) if m else None


def _notable(w: Mapping[str, Any]) -> bool:
    temp, dew, hum, wind = (_num(w.get(k)) for k in ("temperature_c", "dew_point_c", "humidity_pct", "wind_kmh"))
    return bool((temp is not None and (temp >= 20 or temp <= 2)) or (dew is not None and dew >= 15)
                or (hum is not None and hum >= 70 and temp is not None and temp >= 18)
                or (wind is not None and wind >= 20))


def _temp(w: Mapping[str, Any], what: str) -> str:
    """A weather temperature as the runner reads it: F when the account's weather carries F (conditions.py), else C."""
    c = w[f"{what}_c"]
    return f"{round(c * 9 / 5 + 32)} F" if _num(w.get("temperature_f")) is not None else f"{c:g} C"


class _Block:
    """One review's sections, each a list of lines, so a budget can drop them from the bottom."""

    def __init__(self, raw: Mapping[str, Any], brief: bool = False) -> None:
        self.raw = raw
        self.today: date = raw["today"]
        self.parts: dict[str, Any] = {}
        self.flags: set[str] = set()
        self.race_name = ""
        details = raw.get("details") if _ok(raw.get("details")) else None
        self.brief = brief   # for a review: what the figures say, with few of them to copy (Dec 29)
        self.details: Mapping[str, Any] | None = details
        self.summary: Mapping[str, Any] = (details or {}).get("summary") or {}
        self.aid = (details or {}).get("activity_id") or self.summary.get("activity_id")
        self.row = find_row(raw.get("plan"), self.aid)
        self.others = apart_runs(self.row)
        # The other way round: this run is one a session was saved as beside its main one.
        self.part_of = None if self.row else part_row(raw.get("plan"), self.aid)
        self.workout = raw.get("workout") if _ok(raw.get("workout")) else None
        self.steps = (self.workout or {}).get("steps")
        self.target = self._target_of()
        try:
            self.run_day: date | None = date.fromisoformat(str(self.summary.get("start_local"))[:10])
        except ValueError:
            self.run_day = None
        splits = (details or {}).get("splits")
        self.reps = reps_from_splits(splits, _hard(self.row))
        self.run_parts = parts_from_splits(self.steps, splits) if not self.reps else []
        self.drift = drift_of(plain_rows((details or {}).get("splits"))) if not self.reps else None
        self.sims = similar_rows(raw.get("plan"), self.row, self.aid, self.run_day)

    def _target_of(self) -> Any:
        """What the session is about, in one target: its work reps' for a hard session; for an easy or long
        run its own step's (strides at the end are an extra, not what the run is held to)."""
        main = (self.workout or {}).get("main_target")
        if (self.row or {}).get("type") in ("easy", "recovery", "long"):
            for step in (self.workout or {}).get("steps") or []:
                if isinstance(step, Mapping) and step.get("kind") not in ("repeat", "warmup", "cooldown", "recovery", "rest") \
                        and step.get("target"):
                    return step["target"]
        return main

    def _mixed(self) -> bool:
        """Whether the whole-run average mixes parts asked for at different efforts, so no one target judges it."""
        steps = [s for s in self.steps or [] if isinstance(s, Mapping)]
        plain = {str(s["target"]) for s in steps if s.get("kind") not in ("repeat", *_AROUND, *_EASED) and s.get("target")}
        return len(plain) > 1 or (_hard(self.row) and any(s.get("kind") in ("repeat", *_AROUND) for s in steps))

    # -- the run -----------------------------------------------------------------------------------
    def run_lines(self) -> list[str]:
        if not self.details or not self.summary:
            self.parts["run"] = False
            return ["Run: it could not be read just now."]
        self.parts["run"] = True
        row = self.row
        if row:
            moved = str(row.get("status")) == "done, moved"
            what = f"a planned {row.get('type') or 'run'} session, " + \
                   (f"moved from {_dt(date.fromisoformat(str(row['date'])[:10]))}" if moved and row.get("date")
                    else "done on its day")
            name = _name(row.get("name"))
        elif self.part_of:
            what = (f"counted with that day's planned session \"{_name(self.part_of.get('name'))}\", whose main run was "
                    "saved on its own (this one is usually its warm-up or cool-down, not an extra run)")
            name = _name(self.summary.get("name"))
        else:
            what, name = "not on the plan (an extra run)", _name(self.summary.get("name"))
        out = [f'Run: "{name}", {_dt(self.run_day)}, {what}.']
        ago = (self.today - self.run_day).days if self.run_day else 0
        if ago > 3:
            # An older run (Dec 22): said, so it isn't answered as if it were just done.
            out.append(f"It was {ago} days ago: say its date on line 1 (not the weekday alone), and what comes next is from today.")
        return out

    def planned_line(self) -> str:
        row = self.row
        if self.workout:
            self.parts["planned"] = True
            bits = [f"{self.workout['estimated_distance_km']:g} km"] if _num(self.workout.get("estimated_distance_km")) else []
            if self.workout.get("estimated_duration"):
                bits.append(str(self.workout["estimated_duration"]))
            text = _steps_text(self.steps) or _name(self.workout.get("name"))
            if self.brief:
                return f"Planned: {text}."
            return f"Planned: {text}" + (f" ({', '.join(bits)})" if bits else "") + "."
        if row:
            self.parts["planned"] = True
            km = f", {row['planned_km']:g} km" if _num(row.get("planned_km")) else ""
            return f"Planned: {_name(row.get('name'))}{km}; its steps and targets could not be read."
        self.parts["planned"] = False
        return "Planned: not on the plan, so there is no target."

    def actual_lines(self) -> list[str]:
        s = self.summary
        if not s:
            return []
        self.parts["actual"] = True
        bits = []
        if _num(s.get("distance_km")):
            bits.append(f"{s['distance_km']:g} km")
        if s.get("pace_per_km"):
            bits.append("average " + str(s["pace_per_km"]).replace("/km", "/km"))
        hr = (s.get("heart_rate") or {}).get("average_bpm")
        if hr:
            bits.append(f"average heart rate {hr:g}")
        lines = ["Ran: " + ", ".join(bits) + "." if bits else "Ran: the figures were not recorded."]
        if self.others:
            lines = [lines[0].replace("Ran: ", "Main run: ", 1), self.others_line()]
        reps = self.reps
        if self.run_parts:
            lines.append("In parts: " + ", then ".join(
                f"{p['km']:g} km at {_pace_text(p['pace'])}" + (f" and {p['hr']} bpm" if p["hr"] else "") for p in self.run_parts) + ".")
        if len(reps) >= 2:
            avg = _mean(r["pace"] for r in reps)
            hrs = [r["hr"] for r in reps if r["hr"]]
            line = f"Reps: {len(reps)} x {_mean(r['km'] for r in reps):.1f} km averaging {_pace_text(avg)}"
            line += f" at {round(_mean(hrs))} bpm" if hrs else ""
            line += "." if self.brief else ". Rep paces " + ", ".join(_mmss(r["pace"]) for r in reps) + "."
            if len(hrs) == len(reps) and not self.brief:
                line += " Rep heart rates " + ", ".join(f"{h:g}" for h in hrs) + "."
            lines.append(line)
        elif len(reps) == 1:
            r = reps[0]
            lines.append(f"Work block: {r['km']:.1f} km at {_pace_text(r['pace'])}" + (f", {r['hr']:g} bpm" if r["hr"] else "") + ".")
        elif isinstance((self.details or {}).get("reps"), Mapping):
            agg = self.details["reps"]
            n = int(agg.get("count") or 0)
            if n >= 2:
                lines.append(f"Reps: {n} x about {_num(agg.get('total_km')) / n:.1f} km averaging {agg.get('avg_pace_per_km')}"
                             + (f" at {agg['avg_hr']:g} bpm" if agg.get("avg_hr") else "")
                             + " (per-rep paces were not marked).")
        if self.brief and not self.others and (reps or self.run_parts):
            return lines[1:]   # the parts are the run: its whole average is one figure too many, and a wrong one
        if len(reps) >= 1 or self.run_parts:
            lines.append("The whole-run average has every part in it: never give it as the pace of the reps or of one part.")
        return lines

    def others_line(self) -> str:
        """The session's other recordings, so a cool-down saved on its own isn't read as skipped (Dec 24)."""
        def one(r: Mapping[str, Any]) -> str:
            km, secs = _num(r.get("km")), _num(r.get("seconds"))
            return (f"{km:g} km" if km else "a run") + (f" at {r['at']}" if r.get("at") else "") + (
                f", average {_pace_text(secs / km)}" if km and secs else "")
        total = _num(((self.row or {}).get("match") or {}).get("actual_km"))
        return ("Same session, saved separately: " + "; ".join(one(r) for r in self.others) + "."
                + (f" The whole session was {total:g} km." if total else "")
                + " It is one session: the separate run is part of it, usually its warm-up or cool-down, so never call that skipped.")

    # -- what the numbers show: by rule, never a cause ---------------------------------------------------
    def observations(self) -> list[str]:
        out: list[str] = []
        self.flags = set()
        s, row = self.summary, self.row
        planned_km = _num((row or {}).get("planned_km")) or _num((self.workout or {}).get("estimated_distance_km"))
        ran_km = (self.others and _num(((row or {}).get("match") or {}).get("actual_km"))) or _num(s.get("distance_km"))
        if planned_km and ran_km and ran_km < 0.8 * planned_km:
            out.append(f"Cut short: {ran_km:g} km of {planned_km:g} km planned.")
            self.flags.add("cut")
        planned_reps = _planned_reps(self.steps)
        if planned_reps and self.reps and len(self.reps) < planned_reps:
            out.append(f"Only {len(self.reps)} of {planned_reps} planned reps were done.")
            self.flags.add("cut")
        window = _target_window(self.target)
        hr_window = _hr_target(self.target)
        if window and self.reps:
            out.append(self._reps_vs(window))
        elif self.run_parts:
            out += self._parts_vs()
        elif (window or hr_window) and not self.reps and self._mixed():
            out.append("The whole-run average mixes parts asked for at different efforts, so it isn't judged against a range.")
        elif window and _pace_s(s.get("pace_per_km")):
            word, flag = self._pace_vs(_pace_s(s.get("pace_per_km")), window)
            out.append(f"Average pace was {word}.")
            self.flags.add(flag)
        elif hr_window and not self.reps:
            hr = _num((s.get("heart_rate") or {}).get("average_bpm"))
            low, top = hr_window
            if hr:
                what = self._hr_range(hr_window)
                if hr > top:
                    out.append(f"Average heart rate was {round(hr - top)} bpm over the top of its {what} target.")
                    self.flags.add("quick")
                elif low and hr < low:
                    out.append(f"Average heart rate was {round(low - hr)} bpm under the bottom of its {what} target.")
                    self.flags.add("inside")
                elif low:
                    out.append(f"Average heart rate sat inside its {what} target.")
                    self.flags.add("inside")
                else:
                    out.append(f"Average heart rate stayed {round(top - hr)} bpm under its {what}.")
                    self.flags.add("inside")
        check = (self.details or {}).get("easy_check")
        if isinstance(check, Mapping) and check.get("verdict"):
            if check["verdict"] == "too_hard":
                out.append(f"Daash's easy check: ran harder than easy, {check.get('detail') or 'over its target'}.")
                self.flags.add("quick")
            else:
                out.append("Daash's easy check: it stayed easy against its target.")
        reps = self.reps
        if len(reps) >= 3:
            delta = reps[-1]["pace"] - reps[0]["pace"]
            if abs(delta) >= QUICK_FIRST_S:
                out.append(f"The first rep was {abs(delta)} s/km {'quicker' if delta > 0 else 'slower'} than the last.")
                if delta >= QUICK_FIRST_S:
                    self.flags.add("firstrep")
                    if delta >= 2 * QUICK_FIRST_S:
                        self.flags.add("quick")
        if len(reps) >= 2 and reps[0]["hr"] and reps[-1]["hr"]:
            rise = round(reps[-1]["hr"] - reps[0]["hr"])
            if abs(rise) >= 3:
                out.append(f"Heart rate {'rose' if rise > 0 else 'fell'} {abs(rise)} bpm across the reps.")
                if rise > 0:
                    self.flags.add("hrrise")
        if self.drift:
            bpm = self.drift["bpm"]
            if bpm >= DRIFT_BPM:
                out.append(f"Heart rate averaged {bpm} bpm higher in the second half than the first, at an even pace.")
                self.flags.add("drift")
            else:
                out.append(f"Heart rate held steady across the run: the second half within {max(bpm, 0)} bpm of the first, at an even pace.")
        return out

    def basis_line(self) -> str:
        """The read of the session by rule, so the verdict follows the numbers: a quick opening rep is not
        "Spot on", an effort overrun in mild weather is not "Slightly hot". Never a cause. Called after
        observations() and conditions_line()."""
        key = self.lean_key()
        lean = {
            "cut": "not completed as planned: open with \"Cut short\" or \"Missed\", whatever the pace was",
            "quick": ("above what the session asked (pace or heart rate over its target, or a quick opening rep): "
                      "open with a caution such as \"A touch quick\", never \"Spot on\""),
            "slow_hot": "slower than the range in notable conditions: \"Slightly hot\" fits",
            "slow": "slower than the range in mild conditions: \"A touch slow\", not a heat verdict",
            "inside": "inside its target: \"Spot on\" or \"Solid and steady\" fits",
            "none": "no target to judge against: judge by heart rate and the last runs. Open with a plain verdict such as 'Steady' or 'Solid and steady'; keep any point to watch for the bullets, never as the verdict",
        }[key]
        if "drift" in self.flags:
            lean += "; the heart rate drift is notable, so call it worth watching"
        if self._low_readiness():
            lean += ("; readiness is low in the block below: say so as an observation and suggest easing the next hard "
                     "session as a suggestion, not a change")
        return "Verdict basis (by rule): " + lean + "."

    def lean_key(self) -> str:
        f, hot = self.flags, bool(self.parts.get("conditions"))
        if "cut" in f:
            return "cut"
        if "quick" in f:
            return "quick"
        if "slow" in f:
            return "slow_hot" if hot else "slow"
        return "inside" if "inside" in f else "none"

    def focus_line(self) -> str:
        """The one thing to work on, by rule, so the cue is about this run (Dec 29): left to the prompt, about three
        reviews in four said to start easier, whatever the run had done. Called after observations()."""
        f, kind = self.flags, (self.row or {}).get("type")
        steady = kind in ("easy", "recovery", "long") or not self.reps
        reps = self.reps
        if "cut" in f:
            what = "finishing the session: every rep and the full distance before pace"
        elif "firstrep" in f:
            what = "the opening rep: run the first one at the pace of the last"
        elif "quick" in f:
            what = ("the effort all the way through: under the top of the target, hills and late on too" if steady
                    else "the middle of the range, every rep")
        elif "slow" in f:
            what = ("running by effort when it is like this, and letting the pace follow" if self.parts.get("conditions")
                    else "the slow end of the range: reach it and hold it, rep after rep" if not steady
                    else "a little more rhythm: bring the pace up to the slow end of its range")
        elif len(reps) >= 3 and reps[0]["pace"] - reps[-1]["pace"] >= QUICK_FIRST_S:
            what = "nothing to fix. The finish was the strong part: build through the reps the same way"
        elif "drift" in f or "hrrise" in f:
            what = ("the last third: hold the effort as heart rate climbs, and let the pace give a little" if steady
                    else "the last rep: the same pace, staying relaxed as heart rate climbs")
        elif len(self.run_parts) >= 2:
            what = "nothing to fix. Repeat the change of pace into the last part"
        else:
            what = "nothing to fix. Repeat it as it was, ready for the next harder session"
        return f"What to work on (by rule): {what}."

    def _low_readiness(self) -> bool:
        r = self.raw.get("readiness")
        if not _ok(r):
            return False
        rd, hrv = r.get("readiness") or {}, r.get("hrv") or {}
        return (str(rd.get("level") or "").lower() in ("low", "poor") or str(hrv.get("status") or "").lower() in ("low", "poor", "unbalanced")
                or (rd.get("score") is not None and float(rd["score"]) < 40))

    @staticmethod
    def _pace_vs(pace: int, window: tuple[int, int]) -> tuple[str, str]:
        """A stretch's average pace against its range, in words, and the flag it sets."""
        lo, hi = window
        if pace < lo - NEAR_S:
            return f"{lo - pace} s/km quicker than the range", "quick"
        if pace > hi + NEAR_S:
            return f"{pace - hi} s/km slower than the range", "slow"
        return "inside the range", "inside"

    def _parts_vs(self) -> list[str]:
        """Each part of the run against its own target."""
        said, flags = [], set()
        for i, p in enumerate(self.run_parts):
            window, hr_window = _target_window(p["target"]), _hr_target(p["target"])
            if window:
                word, flag = self._pace_vs(p["pace"], window)
            elif hr_window and p["hr"]:
                over = p["hr"] - hr_window[1]
                word, flag = (f"{over} bpm over its heart rate target", "quick") if over > 0 else ("inside its heart rate target", "inside")
            else:
                continue
            where = "first" if i == 0 else "last" if i == len(self.run_parts) - 1 else "next"
            said.append(f"the {where} {p['km']:g} km {word}")
            flags.add(flag)
        self.flags |= {"inside"} if flags == {"inside"} else flags - {"inside"}
        return ["Against each part's own target: " + "; ".join(said) + "."] if said else []

    @staticmethod
    def _hr_range(window: tuple[int, int]) -> str:
        return f"{window[1]} bpm cap" if window[0] == 0 else f"{window[0]}-{window[1]} bpm"

    def _reps_vs(self, window: tuple[int, int]) -> str:
        lo, hi = window
        quick, slow, inside = [], [], []
        for i, r in enumerate(self.reps, 1):
            if r["pace"] < lo:
                quick.append((i, lo - r["pace"]))
            elif r["pace"] > hi:
                slow.append((i, r["pace"] - hi))
            else:
                inside.append(i)
        if quick:
            self.flags.add("quick")
        if slow:
            self.flags.add("slow")
        if not quick and not slow:
            self.flags.add("inside")
        if len(self.reps) == 1:
            word = (f"{quick[0][1]} s/km quicker than" if quick else f"{slow[0][1]} s/km slower than" if slow else "inside")
            return f"The work block was {word} the target range."
        if len(inside) == len(self.reps):
            return f"All {len(self.reps)} reps were inside the target range."
        bits = []
        if quick:
            bits.append(f"{_reps_words([i for i, _ in quick])} quicker than the range, by "
                        f"{_list_words([d for _, d in quick])} s/km")
        if slow:
            bits.append(f"{_reps_words([i for i, _ in slow])} slower than the range, by "
                        f"{_list_words([d for _, d in slow])} s/km")
        if inside:
            bits.append(f"{_reps_words(inside)} inside it")
        return "Against the target range: " + "; ".join(bits) + "."

    def conditions_line(self) -> str:
        w = (self.details or {}).get("weather")
        if not isinstance(w, Mapping) or not w:
            self.parts["conditions"] = False
            return "Weather: not recorded."
        if not _notable(w):
            self.parts["conditions"] = False
            return "Conditions: mild, nothing notable."
        self.parts["conditions"] = True
        if self.brief and w.get("effect"):
            temp = f"{_temp(w, 'temperature')}, " if _num(w.get("temperature_c")) is not None else ""
            return f"Conditions: {temp}{str(w['effect']).rstrip('.').lower()}."
        bits = []
        if _num(w.get("temperature_c")) is not None:
            bits.append(_temp(w, "temperature") + (f", feels {_temp(w, 'feels_like')}" if _num(w.get("feels_like_c")) is not None else ""))
        if _num(w.get("dew_point_c")) is not None:
            bits.append(f"dew point {_temp(w, 'dew_point')}")
        if _num(w.get("humidity_pct")) is not None:
            bits.append(f"humidity {w['humidity_pct']:g}%")
        if _num(w.get("wind_kmh")) is not None:
            bits.append(f"wind {w['wind_mph']:g} mph" if _num(w.get("wind_mph")) is not None else f"wind {w['wind_kmh']:g} km/h")
        line = "Conditions: " + ", ".join(bits) + "."
        if w.get("effect"):
            line += f" Daash's note on them: {str(w['effect']).rstrip('.').lower()}."
        return line

    # -- the race, the block, what is next -----------------------------------------------------------------
    def goal(self) -> tuple[date | None, str, int | None]:
        """(race day, the goal line, days to go) from the plan's goal race, else its goal text."""
        plan = self.raw.get("plan")
        races = [r for r in (plan or {}).get("races") or [] if isinstance(r, Mapping)] if isinstance(plan, Mapping) else []
        upcoming = []
        for r in races:
            try:
                d = date.fromisoformat(str(r.get("date"))[:10])
            except ValueError:
                continue
            if d >= self.today:
                upcoming.append((d, r))
        upcoming.sort(key=lambda x: x[0])
        goal = next(((d, r) for d, r in upcoming if r.get("tier") == "goal"), None)
        first = block_race(plan, self.today)
        if first and (goal is None or first[0] < goal[0]):
            goal = first
        if goal:
            d, r = goal
            togo = (d - self.today).days
            self.race_name = _name(r.get("name"))
            bits = [_name(r.get("name"))]
            if self.brief:
                self.parts["goal"] = True
                return d, f"Goal: {bits[0]}, " + ("race day is today" if togo == 0 else f"{togo} day{'s' if togo != 1 else ''} to go") + ".", togo
            if _num(r.get("distance_km")) and not re.search(r"\d", str(r.get("name"))):
                bits.append(f"{r['distance_km']:g} km")
            bits.append(f"target {r['target']}" if r.get("target") else "no target time set")
            bits.append(_dt(d, year=True))
            bits.append("race day is today" if togo == 0 else f"{togo} day{'s' if togo != 1 else ''} to go")
            self.parts["goal"] = True
            return d, "Goal: " + ", ".join(bits) + ".", togo
        cur = (plan or {}).get("current_plan") if isinstance(plan, Mapping) else None
        if isinstance(cur, Mapping) and cur.get("goal"):
            self.parts["goal"] = True
            return None, f"Goal: {cur['goal']} (no dated race in the plan).", None
        self.parts["goal"] = False
        return None, "Goal: no goal race is set in the plan.", None

    def phase(self, race_day: date | None, togo: int | None) -> str:
        plan = self.raw.get("plan")
        cur = (plan or {}).get("current_plan") if isinstance(plan, Mapping) else None
        if not isinstance(cur, Mapping) or not cur:
            self.parts["phase"] = False
            return "Plan: calendar sessions only, so no block phase to name."
        monday = self.today - timedelta(days=self.today.weekday())
        # The plan frame's week, total and phases (a week's place in the whole plan, as the app's Plan,
        # Block and Today print it), not the calendar window's; without a plan to frame, as read.
        frame = self.raw.get("frame") or (
            plan_frame.from_garmin(plan, plan_frame.season_of(plan)) if isinstance(plan, Mapping) else None)
        if frame:
            week_no, total = frame.number(monday), frame.total
            label = frame.phase_of(monday)
            phases = [p[:3] for p in block_phases(plan, frame)[0]]
        else:
            week_no = next((w.get("week") for w in plan.get("weeks") or [] if isinstance(w, Mapping)
                            and w.get("starts") == monday.isoformat()), None) or cur.get("week")
            found = [p for p in plan.get("phases") or [] if isinstance(p, Mapping)]
            label = next((p.get("label") for p in found if week_no and (p.get("from_week") or 0) <= week_no <= (p.get("to_week") or 0)), None)
            phases = [(p.get("label"), p.get("from_week"), p.get("to_week")) for p in found]
            total = cur.get("weeks_total")
        if togo is not None and 0 <= togo <= 7:
            head = "race week"
        elif (str(label or "").lower() == "taper") or (togo is not None and 8 <= togo <= 14):
            head = "taper"
        elif label:
            head = f"{label} phase"
        else:
            head = "block phase not named"
        head += f", week {week_no} of {total}" if week_no and total else ""
        self.parts["phase"] = True
        line = f"Plan: {head}"
        if phases and not self.brief:
            line += " (" + ", ".join(f"{name} {a}-{b}" for name, a, b in phases) + ")"
        line += "."
        if not self.brief and plan.get("completed") is not None and plan.get("missed") is not None:
            line += f" Sessions so far: {plan['completed']} done, {plan['missed']} missed."
        return line

    def next_lines(self, limit: int = NEXT_MAX) -> list[str]:
        rows = [s for s in _sessions(self.raw.get("plan")) if s.get("status") in ("today", "ahead")
                and not s.get("optional") and str(s.get("activity_id")) != str(self.aid)]
        rows.sort(key=lambda s: (str(s.get("date")), str(s.get("name"))))
        if not rows:
            self.parts["next"] = False
            return ["Next: nothing is planned ahead on the calendar."]
        self.parts["next"] = True
        if self.brief:
            return ["Next: " + "; ".join(self._next_words(s) for s in rows[:limit]) + "."]
        items = []
        for s in rows[:limit]:
            try:
                on = date.fromisoformat(str(s["date"])[:10])
                d = ("today, " if on == self.today else "tomorrow, " if (on - self.today).days == 1 else "") + _dt(on)
            except (KeyError, ValueError):
                d = "a day"
            km = f" {s['planned_km']:g} km" if _num(s.get("planned_km")) and not re.search(r"\d\s*(k|km|mi)\b", str(s.get("name")), re.I) else ""
            items.append(f"{d} {_name(s.get('name'))}{km}")
        return ["Next: " + "; ".join(items) + "."]

    def _next_words(self, s: Mapping[str, Any]) -> str:
        """A session ahead as a coach says it: "Thursday easy run", "Tuesday next week tempo". No date or distance."""
        try:
            on = date.fromisoformat(str(s["date"])[:10])
        except (KeyError, ValueError):
            return _kind_words(s)
        away = (on - self.today).days
        weeks = (on - timedelta(days=on.weekday()) - self.today + timedelta(days=self.today.weekday())).days // 7
        when = "today" if away == 0 else "tomorrow" if away == 1 else on.strftime("%A") + (" next week" if weeks == 1 else "")
        return f"{when if weeks <= 1 else _dt(on)} {_kind_words(s)}"

    # -- the last sessions of this kind -------------------------------------------------------------------------
    def similar_lines(self, per_rep: bool = True) -> list[str]:
        kind = (self.row or {}).get("type")
        if not self.row:
            self.parts["similar"] = 0
            return ["Last similar sessions: none matched, as this run was not on the plan."]
        if not self.sims:
            self.parts["similar"] = 0
            return [f"Last similar sessions: no earlier {kind} session in the last three weeks."]
        self.parts["similar"] = len(self.sims)
        if self.brief and (against := self._against()):
            return [f"Compared with the last {len(self.sims)} {kind} session{'s' if len(self.sims) != 1 else ''}:", *against]
        lines = [f"Last {len(self.sims)} {kind} session{'s' if len(self.sims) != 1 else ''} (newest first):"]
        for s in self.sims:
            summ = (self.raw.get("similar") or {}).get(run_id(s["activity_id"]))
            lines.append("  " + self._sim_line(s, summ, per_rep))
        lines += self._against()
        return lines

    def _sim_line(self, s: Mapping[str, Any], summ: Mapping[str, Any] | None, per_rep: bool) -> str:
        head = f'{_dt(_row_day(s))} "{_name(s.get("name"))}": '
        reps = (summ or {}).get("reps") or []
        if len(reps) == 1:
            r = reps[0]
            return head + f"work block at {_pace_text(r['pace'])}" + (f", {r['hr']:g} bpm" if r["hr"] else "")
        if len(reps) >= 2:
            hrs = [r["hr"] for r in reps if r["hr"]]
            text = f"{len(reps)} reps averaging {_pace_text(_mean(r['pace'] for r in reps))}"
            text += f" at {round(_mean(hrs))} bpm" if hrs else ""
            if per_rep:
                text += "; rep paces " + ", ".join(_mmss(r["pace"]) for r in reps)
            return head + text
        bits = []
        if _num(s.get("actual_km")):
            bits.append(f"{s['actual_km']:g} km")
        if s.get("actual_pace"):
            bits.append(str(s["actual_pace"]))
        if s.get("actual_bpm"):
            bits.append(f"{s['actual_bpm']:g} bpm")
        text = ", ".join(bits) or "figures not kept"
        if (summ or {}).get("drift") is not None:
            text += f"; heart rate drift {summ['drift']} bpm"
        return head + text

    def _against(self) -> list[str]:
        sims = self.sims
        known = self.raw.get("similar") or {}
        sim_reps = [(known.get(run_id(s["activity_id"])) or {}).get("reps") or [] for s in sims]
        sim_reps = [r for r in sim_reps if len(r) >= 1]
        if len(self.reps) >= 1 and sim_reps:
            unit = "reps" if len(self.reps) >= 2 else "work block"
            theirs = _mean(_mean(r["pace"] for r in reps) for reps in sim_reps)
            gap = theirs - _mean(r["pace"] for r in self.reps)
            text = (f"Against those: this run's {unit} averaged the same pace as those" if abs(gap) < 2 else
                    f"Against those: this run's {unit} averaged {round(abs(gap))} s/km {'quicker' if gap > 0 else 'slower'} than those")
            my_hr = _mean(r["hr"] for r in self.reps)
            their_hr = _mean(_mean(r["hr"] for r in reps) for reps in sim_reps if any(r["hr"] for r in reps))
            if my_hr and their_hr:
                text += ", at " + _beats(my_hr - their_hr)
            if len(self.reps) < 3:
                return [text + "."]
            quick = sum(1 for reps in sim_reps if len(reps) >= 3 and reps[-1]["pace"] - reps[0]["pace"] >= QUICK_FIRST_S)
            mine_quick = self.reps[-1]["pace"] - self.reps[0]["pace"] >= QUICK_FIRST_S
            if quick == 0:
                pat = f"None of the {len(sim_reps)} had a quick first rep" + (", and this one did." if mine_quick else ".")
            else:
                pat = (f"A quick first rep turned up in {quick} of those {len(sim_reps)}"
                       + (", and in this one." if mine_quick else ", but not in this one."))
            return [text + ".", pat]
        mine_pace = _pace_s(self.summary.get("pace_per_km"))
        mine_hr = _num((self.summary.get("heart_rate") or {}).get("average_bpm"))
        paces = [p for p in (_pace_s(s.get("actual_pace")) for s in sims) if p]
        hrs = [h for h in (_num(s.get("actual_bpm")) for s in sims) if h]
        if not (mine_pace and paces):
            return []
        gap = _mean(paces) - mine_pace
        text = ("Against those: this run's pace matched their average" if abs(gap) < 2 else
                f"Against those: this run's pace was {round(abs(gap))} s/km {'quicker' if gap > 0 else 'slower'} than their average")
        if mine_hr and hrs:
            text += ", at " + _beats(mine_hr - _mean(hrs))
        out = [text + "."]
        drifts = [(known.get(run_id(s["activity_id"])) or {}).get("drift") for s in sims]
        drifts = [d for d in drifts if d is not None]
        if self.drift and drifts:
            big = sum(1 for d in drifts if d >= DRIFT_BPM)
            if self.drift["bpm"] >= DRIFT_BPM:
                out.append(f"A heart rate drift of {DRIFT_BPM} bpm or more is new: none of those {len(drifts)} had it."
                           if big == 0 else f"Heart rate drifted {DRIFT_BPM} bpm or more in {big} of those {len(drifts)} as well.")
            else:
                out.append(f"Heart rate drifted {DRIFT_BPM} bpm or more in {big} of those {len(drifts)}, but not in this one."
                           if big else "There was no heart rate drift in those, or in this one.")
        return out

    # -- readiness ---------------------------------------------------------------------------------------------
    def readiness_lines(self, full: bool = True) -> list[str]:
        r = self.raw.get("readiness")
        if not _ok(r):
            self.parts["readiness"] = False
            return ["Readiness: not available."]
        bits = []
        rd = r.get("readiness") or {}
        if self.brief and rd.get("level"):
            hrv, status = r.get("hrv") or {}, (r.get("training_status") or {}).get("status")
            self.parts["readiness"] = True
            return ["Readiness (today): " + "; ".join([str(rd["level"]).lower(), *([f"HRV {str(hrv['status']).lower()}"] if hrv.get("status") else []),
                                                       *([f"training status {str(status).lower()}"] if status else [])]) + "."]
        if rd.get("score") is not None:
            bits.append(f"score {rd['score']:g}" + (f" ({str(rd['level']).lower()})" if rd.get("level") else ""))
        hrv = r.get("hrv") or {}
        if full and hrv.get("status"):
            t = f"HRV {str(hrv['status']).lower()}"
            if hrv.get("last_night_ms") is not None:
                t += f", {hrv['last_night_ms']:g} ms last night"
                t += f" against a weekly {hrv['weekly_avg_ms']:g}" if hrv.get("weekly_avg_ms") is not None else ""
            bits.append(t)
        sleep = r.get("sleep") or {}
        if full and (sleep.get("total") or sleep.get("score") is not None):
            bits.append("sleep " + ", ".join(x for x in (str(sleep.get("total") or "").replace(" 00s", ""),
                                                         f"score {sleep['score']:g}" if sleep.get("score") is not None else "") if x))
        if full and rd.get("recovery_time_hours") is not None:
            bits.append(f"recovery time {rd['recovery_time_hours']:g} h")
        rhr = r.get("resting_hr") or {}
        if full and rhr.get("today") is not None and rhr.get("seven_day_avg") is not None:
            bits.append(f"resting heart rate {rhr['today']:g} against a 7-day average of {rhr['seven_day_avg']:g}")
        ts = r.get("training_status") or {}
        if ts.get("status"):
            bits.append(f"training status {str(ts['status']).lower()}")
        if full and ts.get("ratio_status"):
            bits.append(f"acute to chronic load {str(ts['ratio_status']).lower()}")
        if not bits:
            self.parts["readiness"] = False
            return ["Readiness: not available."]
        self.parts["readiness"] = True
        after = ""
        if self.run_day is not None and self.run_day < self.today:
            after = " (today's reading, after the run)"
        elif self.run_day == self.today:
            after = " (today)"
        return [f"Readiness{after}: " + "; ".join(bits) + "."]


def _beats(delta: float) -> str:
    """A heart rate difference in words: "about 3 bpm higher heart rate", or "about the same heart rate"."""
    n = round(abs(delta))
    return "about the same heart rate" if n < 2 else f"about {n} bpm {'higher' if delta > 0 else 'lower'} heart rate"


def build(raw: Mapping[str, Any], today: date | None = None, *, miles: bool = False) -> Review:
    """The block, from what was read. Pure: the same raw gives the same text. `miles` is reserved:
    the block speaks km, like the rest of the chat."""
    raw = dict(raw)
    raw["today"] = today or raw.get("today") or date.today()
    b = _Block(raw, brief=True)
    if not b.details:
        # Nothing about the run could be read: no structured review without it.
        return Review(text="", parts={"run": False}, activity_id=b.aid, chars=0, details=None)
    if b.summary.get("type") and not _run_type(b.summary.get("type")):
        return Review(text="", parts={"not_a_run": True}, activity_id=b.aid, chars=0, details=b.details)
    race_day, goal_line, togo = b.goal()
    text = ""
    for level in range(5):
        text = _assemble(b, race_day, goal_line, togo, level=level)
        if len(text) <= MAX_CHARS:
            break
    else:
        text = text[:MAX_CHARS].rsplit("\n", 1)[0]
    return Review(text=text, parts=dict(b.parts), activity_id=b.aid, chars=len(text), details=b.details,
                  similar_calls=int(raw.get("similar_calls") or 0), lean=b.lean_key(), flags=frozenset(b.flags),
                  low_readiness=b._low_readiness(), notable=bool(b.parts.get("conditions")),
                  race_name=b.race_name)


def run_part(raw: Mapping[str, Any], today: date) -> str:
    """The block's part about the run itself, for a run the model read on its own: what was planned, what was run,
    what the numbers show and the last sessions like it. The goal, the week ahead and readiness are in the chat's
    own context. "" when it can't be read or isn't a run."""
    b = _Block({**raw, "today": today})
    if not b.details or (b.summary.get("type") and not _run_type(b.summary.get("type"))):
        return ""
    lines = ["Daash's reading of this run (answer from this first; its reps leave out the warm-up and cool-down, which "
             "the whole-run average includes)"]
    lines += b.run_lines()[:1]
    lines.append(b.planned_line())
    lines += b.actual_lines()
    if obs := b.observations():
        lines.append("What the numbers show: " + " ".join(obs))
    lines.append(b.conditions_line())
    lines += b.similar_lines(per_rep=False)
    return "\n".join(lines)


def _assemble(b: _Block, race_day: date | None, goal_line: str, togo: int | None, level: int) -> str:
    """The block at a budget level: 0 everything; 1 readiness down to a line; 2 no per-rep lists of earlier
    sessions; 3 three next sessions; 4 no readiness."""
    lines = ["The run to review (read just now by Daash: interpret it, don't read it back)"]
    lines += b.run_lines()
    lines.append(b.planned_line())
    lines += b.actual_lines()
    obs = b.observations()
    if obs:
        lines.append("What the numbers show: " + " ".join(obs))
    lines.append(b.conditions_line())
    lines.append(b.basis_line())
    lines.append(b.focus_line())
    lines.append(goal_line)
    lines.append(b.phase(race_day, togo))
    lines += b.similar_lines(per_rep=level < 2)
    lines += b.next_lines(limit=NEXT_MAX if level < 3 else 3)
    if level < 4:
        lines += b.readiness_lines(full=level < 1)
    else:
        b.parts["readiness"] = False
    return "\n".join(lines)


# -- the system prompt for a review turn ------------------------------------------------------------------

RUN_REVIEW_PROMPT = """The message above is a run review. Daash has already read the run and what surrounds it: it is the block "The run to review" above. Answer from that block. Don't call get_activity_details, get_plan or get_readiness again for what it holds; call a tool only for something it doesn't have, and never twice for the same run.

Write it the way a good coach talks to a runner after a session, not as a report. This reply replaces the short-answer rule above. It has exactly this shape, in plain text with no headings and no bold:
Line 1: exactly one sentence, under 35 words, with one full stop at its very end and none before. Join the verdict and the reason with a comma: the verdict in two or three words, then why it matters in this phase of the plan (name the phase; near the race, the weeks or days to go). Anything more goes in the bullets, never a second sentence on line 1. Take the verdict from the block's "Verdict basis" and "What the numbers show" lines: inside its targets is "Spot on" or "Solid and steady"; over what the session asked (quicker than its range, heart rate over its cap, a quick opening rep) is "A touch quick", never "Spot on"; not completed is "Cut short" or "Missed". "Slightly hot" is only for notable conditions in the block, never for an effort overrun in mild weather.
Then two or three lines that each start with "- ". Each one says what something means, in words, and agrees with "What the numbers show" (if the first rep was quicker than the last, don't say the effort stayed level). Cover: what the pace and heart rate say about fitness and fatigue, as observations; the day's conditions when they were notable, as conditions; and one pattern against the last similar sessions (a quick first rep, heart rate climbing, the same pace at fewer beats), in words ("a few seconds quicker", "a few beats lower", "steadier than the last two"). A pattern that is new against those sessions is "worth watching"; never call a rise "normal" or "common", and don't reassure about the body.
One thing to work on: the block's "What to work on" line in your own words, as one cue for the next session like this one (or that nothing needs fixing, and what to repeat), and what it does for the goal race, if there is one, by name.
What's next: the next sessions by day and kind only, then whether the plan stands. It stands when the run went to plan. When the session was cut short or missed, the runner's feel was hard or very hard, or the block shows low readiness or a strained load, say what you would ease or swap; if Daash's checked list below has that change, propose it (one at most), else say it as a suggestion. Say readiness as an observation ("readiness was low today"), not as the reason for anything.

The number rule matters most. The whole reply may hold at most eight numbers: count every time, pace, heart rate, distance, date and count of days or weeks (the race's name does not count). Most of the reply should have none. Use a number only where it proves the point you just made, once, never as a list, never a range, never a column of paces or heart rates. A bullet with no number at all is usually the best one. "What's next" and "One thing to work on" carry no distances, dates or paces. If a line would only repeat figures from the block, say what they mean instead.
Plain, warm, confident, and short: 90 to 140 words in all, never more than 150. No exclamation marks, no emoji, no comparing with other runners.
Say what the data shows, not why a body did something: heat, humidity and wind are conditions you can name ("it was warm and humid"), but never say sleep, HRV, readiness, stress or load caused or explains anything, never say what a fade or a rise "looks like", and don't use "because of", "due to" or "that's why" about the runner's body. No diagnosis or treatment advice; if they mention pain or a niggle, say in one short line that a physio is the person to look at it, and ask how bad it is out of ten and when it started; if they mention illness, suggest easing off and checking with a doctor.
A review changes nothing by itself. Never say you saved, scheduled, updated, moved or deleted anything; a change you propose waits on a card for the runner to confirm, so say it is proposed.
If a missing part (similar sessions, readiness, a planned session) would change your read, say so once, in one short sentence at the very end. Never mention weather that wasn't recorded.

The shape. Square brackets are placeholders to fill from this run's block; no wording is to be copied from it:
[Verdict in two or three words], [why it matters in this phase of the plan, naming the phase or the days to go].
- [what the effort and heart rate mean for fitness or fatigue, agreeing with the block]
- [the conditions, only when the block calls them notable]
- [one pattern against the last similar sessions, in words]
One thing to work on: [the block's "What to work on", tied to the named race].
What's next: [the next sessions by day and kind]. [The plan stands, or: I would ease something, as a suggestion, and offer to propose it.]"""
