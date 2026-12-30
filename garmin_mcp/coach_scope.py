"""What Coach plans and what it hands on (Dec 8).

Coach makes one-off sessions ("40 min tempo tomorrow", "easy 30 on my watch") and changes to the plan
that is there (move, swap, skip, shorten). It does not build a plan, a race build or a multi-week block,
and it does not regenerate the plan. A message asking for one of those is caught here, before the model
is called, and answered with a short reply and two buttons: "Build it in Plan" (the app's own plan
builder, prefilled with the race and date when the message names them) and "Ask Claude or ChatGPT" (for
a custom or unusual block).

Keyword rules, not a model: nothing to pay for, nothing to wait on, the same answer every time. A message
that also reads as a one-off or a change to the week ("add a tempo next week", "move my long run") is
never caught: those are Coach's.

The answer to the buttons ("a marathon on 12 September") is caught too (carry_on), so the race someone was
asked for reaches the builder.

Only the reason (race, block, new_goal) and the target ever reach PostHog: never the words, the race's
name or its date.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

REASONS = ("race", "block", "new_goal")

# The builder's distances (app.js DISTS, the native goal step), by the words people use for them.
DISTANCES: tuple[tuple[str, float, str], ...] = (
    ("half", 21.1, r"\bhalf(?:[- ]?marathon)?\b|\b21(?:\.1)? ?k(?:m)?\b|하프|"
                   r"\b(?:halb|halv|halve |semi[- ]?|medi[ao] |mezza |meia |pół)marat[h]?[oó]na?\b"),
    ("marathon", 42.2, r"\bmarath?[oó]na?\b|마라톤|풀코스"),
    ("ultra", 50, r"\bultra\b|\b50 ?k(?:m)?\b|\b100 ?k(?:m)?\b|울트라"),
    ("10k", 10, r"\b10 ?k(?:m)?\b"),
    ("5k", 5, r"\b5 ?k(?:m)?\b|\bparkrun\b"),
)
NAMES = {"marathon": "Marathon", "half": "Half marathon", "10k": "10K", "5k": "5K", "ultra": "Ultra"}

_PLAN = r"(?:training )?(?:plan|block|programme|program|schedule|build|cycle|prep)"
_MAKE = (r"(?:make|build|create|write|design|generate|draft|set up|put together|give|get|need|want|start|plan out|"
         r"map out|regenerate|redo|rebuild|re-?do|re-?make|new|fresh|whole|full|complete|entire)")
_RACE = r"(?:marathon|half|10 ?k|5 ?k|ultra|race|parkrun|triathlon)"
_WEEKS = r"\b\d{1,2}[- ]?(?:weeks?|wks?)\b"

# Asking for a plan, a block or a race build: each is enough on its own.
_ASKS: tuple[tuple[str, str], ...] = (
    # "make me a marathon plan", "build a 12-week block", "I need a training plan", "regenerate my plan"
    ("plan", rf"\b{_MAKE}\b(?:\W+\w+){{0,5}}?\W+{_PLAN}\b"),
    # "marathon plan for April", "a half marathon training plan", "10k block"
    ("race", rf"\b{_RACE}(?:[- ]marathon)?\W+(?:training\W+)?{_PLAN}\b"),
    # "plan for a marathon", "a plan to get me to a sub-3"
    ("plan_for", rf"\b{_PLAN}\W+(?:for|to|towards|toward)\W+(?:\w+\W+){{0,3}}?(?:{_RACE}|race|sub[- ]?\d|pb|pr)\b"),
    # "12 weeks", "16-week block", "the next 8 weeks of training": a block of weeks, with a plan or a build word
    ("weeks", rf"(?:\bplan (?:out )?(?:my |the )?(?:next )?\d{{1,2}}[- ]?weeks?\b|{_WEEKS}\W+(?:\w+\W+){{0,2}}?(?:{_PLAN}|of training|out)\b|\b(?:{_PLAN}|block)\W+(?:\w+\W+){{0,2}}?{_WEEKS})"),
    # "train me for a marathon", "get me ready for my half", "help me train for the 10k in May"
    ("train_for", rf"\b(?:train(?:ing)? (?:me )?for|get me ready for|prepare me for|prep me for|coach me (?:for|to)|"
                  rf"build (?:me )?up (?:to|for))\W+(?:\w+\W+){{0,3}}?{_RACE}\b"),
    # "I signed up for a marathon", "my new goal is", "new goal date", "race moved to"
    ("new_goal", r"\b(?:signed up for|entered|registered for|booked)\W+(?:\w+\W+){0,3}?(?:race|marathon|half|10 ?k|5 ?k|ultra)\b|"
                 r"\bnew (?:goal|target)(?: race| date)?\b|\bgoal (?:race|date) (?:is|of|on)\b|\b(?:race|it)'?s? (?:moved|been moved) to\b"),
    # Korean, the app's other language: "마라톤 계획", "훈련 계획 짜줘", "플랜 만들어"
    ("plan", r"(?:훈련 ?)?(?:계획|플랜|프로그램)\s*(?:을|를)?\s*(?:짜|만들|세워|작성)|(?:마라톤|하프|10 ?k|5 ?k)\s*(?:훈련\s*)?(?:계획|플랜)|\d{1,2}\s*주\s*(?:훈련|계획|플랜)"),
)
_ASK_RULES = tuple((name, re.compile(p, re.IGNORECASE)) for name, p in _ASKS)

# Coach's own work: one session, or a change to the plan that's there. A message reading as one of
# these is never handed on, even when it names a race or a week ("move my long run before the
# marathon", "add a tempo to next week's plan", "what's on my plan this weekend").
_MINE = re.compile(
    r"\b(?:move|moving|swap|swapping|skip|skipping|shorten|shorter|cut|trim|drop|push|postpone|reschedul\w*|"
    r"switch|replace|ease|easier|lighter|cancel|delete|remove|undo|count|review|rate|check|assess|critique|"
    r"look (?:at|over)|think (?:of|about)|opinion|feedback)\b|"
    r"\b(?:add|put|schedule|create|make|give me|send|stick|throw) (?:a|an|one|me a|me an|in a)\W+(?:\w+\W+){0,4}?"
    r"(?:run|session|workout|tempo|intervals?|reps?|easy|long run|fartlek|strides|hills?|recovery|track|threshold|"
    r"\d+ ?x ?\d+|\d+ ?(?:min|minutes|k|km|mi|miles))\b|"
    r"\b(?:on|to) my (?:watch|garmin)\b|\bwhat'?s on\b|\bhow'?s my\b|\bhow is my\b|\bhow am i\b|\bam i on track\b|"
    r"\bshow (?:me )?my\b|\bwhat (?:is|are) (?:my|the)\b|\b(?:is|are|does|did) (?:my|the)\b|\bon track\b|\bexplain\b|\bwhy\b",
    re.IGNORECASE)
# ...unless it plainly asks for a new plan or a block too: "swap my plan for a 12-week marathon build".
_STRONG = re.compile(rf"\b(?:new|fresh|whole|full|complete|entire|regenerate|rebuild|redo)\W+(?:\w+\W+){{0,3}}?{_PLAN}\b|"
                     rf"{_WEEKS}\W+(?:\w+\W+){{0,3}}?{_PLAN}\b", re.IGNORECASE)

MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
_DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? {_MONTH}\b(?:,? (20\d\d))?", re.IGNORECASE)
_MONTH_DAY = re.compile(rf"\b{_MONTH} (\d{{1,2}})(?:st|nd|rd|th)?\b(?:,? (20\d\d))?", re.IGNORECASE)
_MONTH_ONLY = re.compile(rf"\b(?:in|for|by|on|at|this|next|end of|early|late|mid)[- ]{_MONTH}\b(?: (20\d\d))?", re.IGNORECASE)
# The months in the other languages runners write in, where they aren't spelled as in English: "15 maj", "3 de octubre".
_MONTHS_ELSE = {word: n for n, words in enumerate((
    "januar januari janvier enero gennaio janeiro", "februar februari février fevrier febrero febbraio fevereiro",
    "mars märz maart marzo março", "avril abril aprile", "mai maj mei mayo maggio maio", "juni juin junio giugno junho",
    "juli juillet julio luglio julho", "augusti augustus août aout agosto", "septembre septiembre settembre setembro",
    "oktober octobre octubre ottobre outubro", "noviembre novembre novembro", "dezember décembre decembre diciembre dicembre dezembro",
), 1) for word in words.split()}
_DAY_MONTH_ELSE = re.compile(rf"\b(\d{{1,2}})(?:er|\.|º)?(?: de)? ({'|'.join(_MONTHS_ELSE)})\b(?:,?(?: de)? (20\d\d))?", re.IGNORECASE)
_KO_DATE = re.compile(r"(\d{1,2})\s*월\s*(?:(\d{1,2})\s*일)?")


@dataclass(frozen=True)
class Intent:
    """A message asking for a whole plan, a block or a race build. reason: race, block or new_goal.
    prefill: what the builder can start from (dist, km, name, date YYYY-MM-DD, month YYYY-MM): the
    runner's own words, sent back only to their own app, never counted."""
    reason: str
    rule: str
    prefill: dict[str, Any] = field(default_factory=dict)


# A race they've already run ("I finished my half, now build me a marathon plan") is not the one to build for.
_BEHIND = re.compile(r"\b(?:ran|did|done|finished|completed|raced|after|since|following|from|last|previous)\W+(?:\w+\W+){0,3}$", re.IGNORECASE)
_TO_PLAN = re.compile(rf"^(?:[- ]marathon)?\W+(?:training\W+)?{_PLAN}\b", re.IGNORECASE)
_PLAN_TO = re.compile(rf"\b(?:{_PLAN}|train(?:ing)?(?: me)?|ready|prepare me|prep me|coach me|build(?: me)? up)\W+(?:for|to|towards?)\W+(?:\w+\W+){{0,3}}$",
                      re.IGNORECASE)


def _distance(said: str) -> tuple[str, float] | None:
    """The distance to build for: the one the plan is asked for when several are named, never one already run
    while another is there. The first in DISTANCES' order otherwise ("half marathon" is a half)."""
    found: list[tuple[int, int, str, float]] = []
    for key, km, pattern in DISTANCES:
        for m in re.finditer(pattern, said, re.IGNORECASE):
            if not any(a < m.end() and m.start() < b for a, b, _, _ in found):
                found.append((m.start(), m.end(), key, km))
    if len({f[2] for f in found}) > 1:
        asked = [f for f in found if _TO_PLAN.search(said[f[1]:]) or _PLAN_TO.search(said[:f[0]])]
        found = asked or [f for f in found if not _BEHIND.search(said[:f[0]])] or found
    return (found[0][2], found[0][3]) if found else None


_THEIR_RACE = re.compile(r"\b(?:my|the|our) (?:\w+ )?(?:race|goal|event)\b", re.IGNORECASE)


def from_plan(text: str, intent: Intent, race: Any) -> Intent:
    """The same intent, starting from the plan's own goal race when the message says "my race" and names none.
    `race` is one of the plan's (name, date, distance_km), or None. The words of the message always win."""
    if intent.prefill or not isinstance(race, dict) or not race.get("date") or not _THEIR_RACE.search(text[:600]):
        return intent
    prefill: dict[str, Any] = {"date": str(race["date"])[:10]}
    if race.get("name"):
        prefill["name"] = str(race["name"])
    km = race.get("distance_km")
    near = next(((key, d) for key, d, _ in DISTANCES if km and key != "ultra" and abs(d - km) <= 0.3), None) \
        or (("ultra", km) if km and km > 43 else None)
    if near:
        prefill.update(dist=near[0], km=near[1])
    return Intent("race", intent.rule, prefill)


def _month_no(word: str) -> int:
    return MONTHS.index(word[:3].lower()) + 1


def _ahead(month: int, day: int | None, year: str | None, today: date) -> date | None:
    """The next such day on or after today (this year or next), or the day in the year given."""
    years = [int(year)] if year else [today.year, today.year + 1]
    for y in years:
        try:
            d = date(y, month, day or 1)
        except ValueError:
            return None
        if year or d >= (today if day else today.replace(day=1)):
            return d
    return None


def _when(said: str, today: date) -> dict[str, str]:
    """A race day the message names: an exact day (date), or only its month (month)."""
    m = _ISO.search(said)
    if m:
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            return {"date": d.isoformat()} if d > today else {}
        except ValueError:
            return {}
    for rx, day_at, month_at, year_at in ((_DAY_MONTH, 1, 2, 3), (_MONTH_DAY, 2, 1, 3)):
        m = rx.search(said)
        if m:
            d = _ahead(_month_no(m.group(month_at)), int(m.group(day_at)), m.group(year_at), today)
            if d and d > today:
                return {"date": d.isoformat()}
    m = _DAY_MONTH_ELSE.search(said)
    if m:
        d = _ahead(_MONTHS_ELSE[m.group(2).lower()], int(m.group(1)), m.group(3), today)
        if d and d > today:
            return {"date": d.isoformat()}
    m = _MONTH_ONLY.search(said)
    if m:
        d = _ahead(_month_no(m.group(1)), None, m.group(2), today)
        if d:
            return {"month": f"{d.year:04d}-{d.month:02d}"}
    m = _KO_DATE.search(said)
    if m and 1 <= int(m.group(1)) <= 12:
        d = _ahead(int(m.group(1)), int(m.group(2)) if m.group(2) else None, None, today)
        if d and m.group(2) and d > today:
            return {"date": d.isoformat()}
        if d and not m.group(2):
            return {"month": f"{d.year:04d}-{d.month:02d}"}
    return {}


def plan_intent(text: str | None, today: date | None = None) -> Intent | None:
    """The plan, block or race build a message asks for, or None for everything else (Coach's)."""
    said = (text or "")[:600]
    if not said.strip():
        return None
    rule = next((name for name, rx in _ASK_RULES if rx.search(said)), None)
    if rule is None:
        return None
    if _MINE.search(said) and not _STRONG.search(said):
        return None
    today = today or date.today()
    prefill: dict[str, Any] = {}
    dist = _distance(said)
    if dist:
        prefill.update(dist=dist[0], km=dist[1], name=NAMES[dist[0]])
    prefill.update(_when(said, today))
    if rule == "new_goal":
        reason = "new_goal"
    elif dist or rule in ("race", "train_for"):
        reason = "race"
    elif prefill.get("date") or prefill.get("month"):
        reason = "new_goal"
    else:
        reason = "block"
    return Intent(reason, rule, prefill)


# What isn't an answer to "which race, and when?": a question, a run already done, or one this week.
_NOT_THE_RACE = re.compile(r"[?？]|\b(?:ran|did|done|finished|yesterday|today|tonight|tomorrow|this week|next week|last)\b|어제|오늘|내일", re.IGNORECASE)
_WEEKDAY = re.compile(r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b", re.IGNORECASE)
_GOAL_TIME = re.compile(r"\b(?:sub|under|below)[- ]?\d|\b\d{1,2}[:h]\d\d\b", re.IGNORECASE)


def carry_on(text: str | None, before: dict[str, Any], today: date | None = None) -> Intent | None:
    """The answer to the plan buttons' own question (Dec 29): "a marathon on 12 September", said straight after them.
    `before` is what those buttons started from; the new words are added to it, so the builder opens with both. None
    when the message isn't about the race: it is Coach's, as ever."""
    said = (text or "").strip()
    if not said or len(said) > 200 or _MINE.search(said) or _NOT_THE_RACE.search(said):
        return None
    dist, when = _distance(said), _when(said, today or date.today())
    if not (dist or when or _GOAL_TIME.search(said)) or (_WEEKDAY.search(said) and not when):
        return None
    prefill = dict(before)
    if dist:
        prefill.update(dist=dist[0], km=dist[1], name=NAMES[dist[0]])
    if when:
        prefill = {**{k: v for k, v in prefill.items() if k not in ("date", "month")}, **when}
    return Intent("race" if prefill.get("dist") else "new_goal", "carry_on", prefill)


def with_before(intent: Intent, before: dict[str, Any]) -> Intent:
    """"Ok, make the plan" after the race was named: the same race. A message naming its own starts from that alone."""
    return intent if intent.prefill or not before else Intent(intent.reason, intent.rule, dict(before))


def has_plan(plan: Any, today: date | None = None) -> bool:
    """Whether the runner has a plan running: sessions on the Garmin calendar from today on, not just a log."""
    if not isinstance(plan, dict) or plan.get("error"):
        return False
    if plan.get("source") in ("log", "none", "waiting") or not plan.get("weeks"):
        return False
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    for w in plan.get("weeks") or []:
        try:
            starts = date.fromisoformat(str(w.get("starts"))[:10])
        except ValueError:
            continue
        if starts + timedelta(days=6) >= monday and (w.get("sessions") or []):
            if any(str(s.get("date"))[:10] >= today.isoformat() for s in w["sessions"]):
                return True
    return False
