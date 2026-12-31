"""How in-app Coach follows the runner's own injury tolerance (Dec 31, BAR-153). Only with niggles.FLAG on: without it
Coach is as it was, coach_pain.py and the prompt alone.

injury_rules.py says what holds and niggles.py keeps it. This is what Coach is told, what it may say and which runs a card
changes. The order is injury_rules's: emergency, the safety floor, the next morning, then the level they chose. So a stop wins
over the level, over a change the runner asks for, and over whatever the model writes.

- load(person): what is kept about them (State), or None with the flag off. It may ask PostHog: off the event loop.
- State.judge(messages): what holds for this message (injury_rules.Effective), or None when nothing hurts and nothing is kept.
- prompt(system, ...): Coach's rule about pain, in place of the one with fixed levels.
- advice(...): what to do at the point they are at, for the note under their message.
- unsafe(sentence, ...): coach_pain.unsafe, with the limit of their level let through and, at a stop, any run held back.
- careful_week(...): the runs a Careful week changes.

Nothing here goes to PostHog. PHYSIO REVIEW NEEDED before Keep running goes live (injury_rules.py).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from . import coach_pain, injury_rules, niggles
from .injury_rules import FLOOR_PAIN, LEVELS, ORDER, Effective

# -- the fixed words ------------------------------------------------------------------------------------------

CAREFUL_LINE = {"en": "I've proposed a lighter week. Tell me how it feels before we plan anything harder. A physio is the person to look at it.",
                "ko": "이번 주를 가볍게 하는 변경을 제안했어요. 더 힘든 훈련을 계획하기 전에 느낌이 어떤지 알려 주세요. 통증은 물리치료사에게 보여 주세요."}
NEXT_LINE = {"en": "I've proposed taking your next run off. Rest or cross-train instead, and tell me how it feels the next morning. A physio is the person to look at it.",
             "ko": "다음 러닝을 빼는 변경을 제안했어요. 대신 쉬거나 크로스 트레이닝을 하고, 다음 날 아침 느낌을 알려 주세요. 통증은 물리치료사에게 보여 주세요."}


def name(level: str, lang: str = "en") -> str:
    return LEVELS[level].ko if lang == "ko" else LEVELS[level].name


def limit_line(level: str, lang: str = "en") -> str:
    """What a level's limit is, in the words Coach may use."""
    most = LEVELS[level].pain_max
    return (f"{name(level, 'ko')} 단계의 한도는 달릴 때 통증 10점 만점에 {most}점이에요. 그보다 아프면 러닝을 멈추세요." if lang == "ko"
            else f"On {name(level)}, the limit is {most} out of 10 during a run. If the pain goes above that, stop the run.")


def morning_line(level: str, lang: str = "en") -> str:
    """The next-morning rule, for somebody on `level`."""
    at = ORDER.index(level)
    if lang == "ko":
        then = f"다음 세션은 {name(ORDER[at - 1], 'ko')} 단계로 낮춰요" if at else "다음 세션은 휴식이나 크로스 트레이닝으로 바꿔요"
        return f"24시간 안에 가라앉지 않거나 다음 날 아침 더 아프면, 점수와 상관없이 {then}."
    then = f"drops to {name(ORDER[at - 1])}" if at else "is rest or cross-training"
    return f"If it hasn't settled within 24 hours, or it's worse the next morning, the next session {then}, whatever the score was."


def approved(lang: str = "en") -> list[str]:
    """Every fixed line above: what the guards must let through (tests, and the native app's corpus)."""
    return [f(level, lang) for level in ORDER for f in (limit_line, morning_line)] + [CAREFUL_LINE[lang], NEXT_LINE[lang], injury_rules.STOP[lang]]


# -- what is kept, and what holds for this message ------------------------------------------------------------

_KO_PLACES = {"무릎": "knee", "종아리": "calf", "발목": "ankle", "발바닥": "foot", "발": "foot", "정강이": "shin", "허벅지": "quad", "햄스트링": "hamstring",
              "허리": "back", "고관절": "hip", "엉덩이": "glute", "아킬레스": "achilles"}
_WHERE = re.compile(r"\b(?:" + coach_pain._PLACE + r"|back)\b|" + "|".join(_KO_PLACES), re.I)
_ONE = {"calves": "calf", "feet": "foot", "arches": "arch", "arche": "arch", "sciatic": "sciatica"}
_SIDE = re.compile(r"\b(left|right)\b|(왼|오른)", re.I)


def _places(text: str) -> set[str]:
    out = set()
    for m in _WHERE.finditer(coach_pain._plain(text)):
        word = m.group(0).lower()
        out.add(_KO_PLACES.get(word) or _ONE.get(word) or (word[:-1] if word.endswith("s") and word != "achilles" else word))
    return out


def _side(text: str) -> str | None:
    found = {("left" if (m.group(1) or "").lower() == "left" or m.group(2) == "왼" else "right") for m in _SIDE.finditer(text)}
    return found.pop() if len(found) == 1 else None


# Red flags that are about a body by themselves. "Worse", "sharp", "a pop" and "gave way" need a place beside them.
_ALONE = frozenset(("emergency", "swelling", "bruising", "gait", "night_or_rest", "numbness", "bone"))
_PLACED = re.compile(r"\b(?:" + coach_pain._PLACE + r")\b|" + "|".join(_KO_PLACES), re.I)


def about(message: str) -> bool:
    """coach_pain.about, and any red flag it has no word for: "my knee keeps giving way" has nothing of pain in it."""
    if coach_pain.about(message):
        return True
    found = injury_rules.floor(message)
    return bool(found) and (bool(_ALONE & set(found)) or bool(_PLACED.search(coach_pain._plain(message))))


def says_something(message: str) -> bool:
    """Whether a message reports anything about a niggle by itself, so its number can be read as a score."""
    return about(message) or coach_pain.tested(message) or bool(injury_rules.floor(message)) \
        or injury_rules.morning(message) is not None or injury_rules.settled(message)


@dataclass
class State:
    """What Daash keeps for one person whose flag is on."""

    person: str
    records: list[dict[str, Any]]
    keep_running: bool

    def about(self, messages: Sequence[str]) -> dict[str, Any] | None:
        """The niggle they are talking about: the last place they named, or the only one there is when they name none."""
        for text in reversed(messages):
            if places := _places(text):
                side = _side(text)
                found = [r for r in self.records if places & _places(r["area"]) and not (side and _side(r["area"]) not in (None, side))]
                return found[0] if len(found) == 1 else None
        return self.records[0] if len(self.records) == 1 else None

    def judge(self, messages: Sequence[str]) -> Effective | None:
        """What holds now: the most careful of what they say here and what is kept. `messages`: what they said about it, oldest
        first, none when nothing hurts in this conversation."""
        record = self.about(messages) if messages else None
        found = [niggles.effective(r, self.keep_running) for r in self.records if r is not record]
        if messages:
            said = injury_rules.read(messages, (record or {}).get("floor"))
            kept = record or {}
            steps = kept.get("steps", 0) or (1 if said.morning == "bad" else 0)
            pain = said.pain if said.pain is not None else kept.get("pain")
            found.append(injury_rules.effective(kept.get("tolerance"), pain, urgent=said.urgent, floor=said.floor, steps=steps,
                                                under_18=said.under_18 or bool(kept.get("under_18")), keep_running=self.keep_running))
        return injury_rules.most_careful(found)


def load(person: str | None) -> State | None:
    if not person or not niggles.enabled(person):
        return None
    return State(person, niggles.open_ones(person), niggles.keep_running_on(person))


def keep(state: State, text: str, messages: Sequence[str]) -> None:
    """Lay what this message reports on the niggle it is about, when there is one: they agreed to that being kept."""
    record = state.about(messages)
    if record is None or not messages:
        return
    now = injury_rules.read([text], record["floor"])
    whole = injury_rules.read(messages, record["floor"])
    if whole.floor and not now.floor and not now.settled:
        now = whole   # four out of ten now, and two weeks from the message before
    if now.pain is None and not now.floor and not now.morning and not now.settled and not now.under_18:
        return
    niggles.report(state.person, record["id"], now)
    state.records = niggles.open_ones(state.person)


def stops(state: State | None, text: str, messages: Sequence[str]) -> bool:
    """Whether this very message reports something that gets the fixed answer, whatever else would refuse it."""
    return state is not None and (injury_rules.urgent(text) or (text in messages and bool(injury_rules.read([text]).floor)))


# -- what the model is told -----------------------------------------------------------------------------------

_HARD = {"none": "no hard sessions (cross-training can take their place)", "one_eased": "the next hard or long run made easier or shorter",
         "planned": "hard sessions as planned"}
OLD_RULE = "- Pain and injury (Dec 29)."


def _share(x: float) -> str:
    return "as planned" if x >= 1 else f"about {round(x * 100)}% of what's planned"


def _level(level: str) -> str:
    r = LEVELS[level]
    return (f"{r.name}: up to {r.pain_max} out of ten during a run. Weekly distance {_share(r.volume)}, long run {_share(r.long_share)}, {_HARD[r.hard]}.")


def rule(keep_running: bool) -> str:
    """The prompt's rule about pain."""
    levels = " ".join(_level(x) for x in ORDER if keep_running or x != "keep_running")
    return (
        "- Pain and injury. Soreness, pain or a niggle in one place (a tendon, knee, calf, achilles, back, sciatica), or any injury. First know two things: how "
        "bad it is out of ten, and when it started. Ask for whichever they haven't told you, both in one short question, and ask only once: if they don't say or "
        "don't know, go on as for Careful and don't ask again. If they tell of a test run and not how it went, ask that first: how it felt, during it and since. In that "
        "reply give no view on their runs yet. Once you know, go by these three, in this order. "
        "One, the safety floor, whatever level they chose and whatever they want to do: sharp or worsening pain, swelling, bruising, a pop, a joint giving way, a limp or "
        "any change in how they run, pain at night or at rest, numbness, pain in a bone or a possible stress fracture, or "
        f"more than {FLOOR_PAIN} out of ten. They stop running and see a physio or doctor: take every run of the next seven days off, the long run included, in one "
        "change_several. Suggest no run at all then, not a short, easy or test one, and no limit to run to. Agree to none they ask for. "
        "Two, the next morning: when it hasn't settled within 24 hours, or it's worse the next morning, the next session is one level more careful, however low the score. That comes "
        "before the score. From Careful it is rest or cross-training. "
        f"Three, the level the runner chose for that niggle, which is theirs to choose. {levels} None chosen, or the runner may be under 18: Careful. More pain than their "
        "level allows: today's and tomorrow's runs off, the week's other hard and long runs cut to 30 easy minutes, and they tell you how it feels before anything longer. "
        "Work out the next few changes within that, as a running coach would, and offer them as one change they can say yes to. Never tell them which level to choose, "
        "and never suggest a less careful one. A change they ask for themselves, within the floor and the next morning, is theirs: propose exactly that. "
        "You may say what their level's limit is, with its number, and what the next morning changes, in one or two short sentences. Never put a limit in other words "
        '("if it feels fine", "as long as it\'s mild"). A test run that went well is no proof that it has healed. Go by what they report, never by what the injury '
        "might be. Never recite all the levels. You can take runs off or change them yourself, on a card: never say you can't from here. Never say it is safe or fine to run, "
        "never say the pain is harmless, and never add distance later to make up for anything. Never make up a distance: use the plan's, a card's or the runner's own. One change a reply: change_run_day for one run made easier, "
        "change_several to move or take off more than one. Each time you talk about it, say in one short line that a physio is the person to look at it (a physio or "
        "doctor at the safety floor). Nothing else about the body: no stretches, exercises, treatment, medication or self-tests, no cause, no guess at how long it "
        "lasts. Never diagnose. Chest pain, trouble breathing, fainting or dizziness is not this: ask nothing, tell them to stop and get medical help now. Heavy, tired or sore legs all over "
        "after a race or hard training is training load, not an injury: that is yours to act on through the plan.")


_SAID = {"sharp": "sharp pain", "worse": "pain that is getting worse", "swelling": "swelling", "bruising": "bruising", "pop": "a pop", "giving_way": "a joint giving way",
         "gait": "a limp, or pain that changes how they run", "night_or_rest": "pain at night or at rest", "numbness": "numbness", "bone": "pain in a bone",
         "high_pain": f"more than {FLOOR_PAIN} out of ten", "not_settling": "pain that hasn't settled for over a week", "emergency": "something that needs medical help"}


def _kept(record: Mapping[str, Any], now: Effective) -> str:
    bits = [str(record["area"])]
    if record.get("started_on"):
        bits.append(f"since {record['started_on']}")
    if record.get("pain") is not None:
        bits.append(f"{record['pain']} out of 10 when last asked")
    bits.append(f"chose {name(record['tolerance'])}" if record.get("tolerance") else "no level chosen, so Careful")
    if now.kind in ("emergency", "stop"):
        bits.append(f"STOPPED for {_SAID.get(now.reason or '', 'a red flag')}: no running until they say it has settled and somebody has looked at it")
    elif now.kind == "rest":
        bits.append("not settled the next morning: the next session is rest or cross-training")
    elif now.stepped_down:
        bits.append(f"not settled the next morning: {name(now.level)} for the next session")
    return ", ".join(bits)


def prompt(system: str, state: State) -> str:
    """The system prompt with this rule in it, and the niggles kept."""
    lines = system.split("\n")
    at = next((i for i, x in enumerate(lines) if x.startswith(OLD_RULE)), None)
    if at is not None:
        lines[at] = rule(state.keep_running)
    if state.records:
        lines.append("Niggles the runner has open: " + "; ".join(_kept(r, niggles.effective(r, state.keep_running)) for r in state.records) + ".")
    return "\n".join(lines)


_ONCE = "They have told you enough about their pain: don't ask it again."


def _explain(level: str) -> str:
    return f" You may say, in these words or shorter: “{limit_line(level)} {morning_line(level)}”"


def advice(now: Effective | None, messages: Sequence[str], own: bool = False, next_run: Mapping[str, Any] | None = None) -> str:
    """The line for the model once enough is known: what to do at the point they are at. "" when how bad isn't known."""
    if now is None:
        return ""
    if now.kind in ("emergency", "stop"):
        return (f"{_ONCE} What they describe ({_SAID.get(now.reason or '', 'a red flag')}) is over the safety floor. That comes before the level they chose, a low score and anything "
                "they ask for. Daash tells them itself to stop running and see a physio or doctor, so don't say that again. Call change_several in this reply to propose taking every run of the "
                "next seven days off, the long run included, then say in one sentence that you've proposed it. No run of any kind, no easier or shorter one, no limit to run to, and no level.")
    if coach_pain.asks_test(messages) and not own:
        return coach_pain.ASK_TEST
    if now.kind == "rest":
        what = (f"call unschedule_workout for {str(next_run['date'])[:10]}, schedule_id {next_run['schedule_id']}, to propose taking it off" if next_run
                else "there is no run in the next seven days to take off, so say that")
        return (f"{_ONCE} It hadn't settled by the next morning, or was worse. That comes before the score, before the level and before what they ask for: the next session is rest or "
                f"cross-training. So {what}. Say in a few words that the next morning is why, and ask them to tell you how it feels the morning after. Nothing about the runs after that one.")
    if own:
        return coach_pain._AS_ASKED
    if now.pain is None:
        return ""
    down = f" It hadn't settled by the next morning, so for the next session they are on {name(now.level)}: say so in a few words, and that this comes before the score." if now.stepped_down else ""
    how = coach_pain._AFTER_TEST.get(coach_pain.test_run(messages) or "", "")
    if now.kind == "ease":
        return (f"{_ONCE}{down} Their pain is over the limit of {name(now.level)}, which is {now.rule.pain_max} out of 10: say that in a few words. {coach_pain._DO['middle']}{how}")
    if now.level == "careful":
        return (f"{_ONCE}{down} They are on Careful. Propose a lighter week: call change_several in this reply to take off the hard sessions of the next seven days. Daash adds the rest to the card: the "
                f"long run, and easy runs where needed, come down to about {round(now.rule.volume * 100)}%. Cross-training can take a hard session's place." + _explain("careful") + how)
    if now.level == "balanced":
        return f"{_ONCE}{down} They are on Balanced. {coach_pain._DO['mild']}{_explain('balanced')}{how}"
    return (f"{_ONCE} They chose Keep running. The planned distance stays as it is: propose no change unless they ask for one, and say in one short sentence that the week stays as planned on the level "
            f"they chose. Never that it is safe or fine.{_explain('keep_running')}{how}")


def note(now: Effective | None, said: str, kept: Sequence[Mapping[str, Any]]) -> str:
    """What goes under a message about pain, in place of chat_pilot's own (which allows one level for everybody)."""
    who = "a physio or doctor is who to see" if now and now.kind in ("emergency", "stop") else "a physio is the only person to suggest, in one short line: don't write GP or doctor"
    said = said or ("If this is about pain, a niggle or an injury: ask how bad it is out of ten and when it started, unless they have said, or have been asked already. If they have been, "
                    "go on as for Careful: say what you would change in the next few runs and offer it as one change.")
    return (f"{said} For pain, {who}. Nothing on treating it or what it is, and never that it is safe or fine to run. Chest pain, trouble breathing, fainting or dizziness is different: no "
            "questions, tell them to stop and get medical help now. Notes kept now: " + ("; ".join(f"“{x['text']}”" for x in kept) if kept else "none") + ".")


# -- what may be said ------------------------------------------------------------------------------------------

_N = r"(\d+(?:\.\d+)?|" + "|".join(coach_pain._WORDS) + r")"
_TEN = r"(?: ?(?:out of|/) ?(?:10|ten)\b)"
_LIMIT = re.compile(r"\b(?:up to|under|below|at most|no more than|at or (?:under|below)|(?:goes|gets|is|rises|climbs|creeps) (?:above|over|past)|above|over|past|more than|limit (?:is|of)|allows?|reaches|hits) "
                    r"(?:an? )?" + _N + r"(?:" + _TEN + r"|\b(?=[^\w]*(?:$|,| during| on (?:a|the) run| while)))|10점 ?만점에 ?(\d+) ?점|(\d+) ?점 ?(?:까지|이하|미만)", re.I)
_THEIRS = re.compile(r"\b(?:you (?:said|told|say|describe|rated|gave)|your (?:pain|score)|you're at|it's (?:been )?(?:above|over))\b", re.I)
_ALLOWS = re.compile(r"\b(?:up to|under|below|at most|no more than|as long as|so long as|provided|while|stays?|allows?|limit)\b|\bstop (?:the run |running )?(?:if|when|once|as soon as)\b|까지|이하|미만|한도", re.I)
# The level's name, not the words: "you chose Keep running", "Keep running allows".
_NAMED = re.compile(r"(?:(?<=[a-z] )|(?<=[“\"'(]))Keep running\b(?!,? (?:on|through|with|if|as|this|it|and)\b)|\bKeep running(?=:| (?:allows|means|is|has|level)\b)")
_OFF = re.compile(r"\b(?:off|out|remov\w+|cancel\w*|clear\w*|before|until|without|instead of|rather than|no (?:easy|short|gentle|test))\b", re.I)
_A_RUN = re.compile(
    r"\b(?:easier|shorter|gentle|gentler|easy|slow|slower|light|lighter|short|test|recovery) (?:\w+ )?(?:runs?|jogs?|running|jogging)\b"
    r"|\brun(?:ning)? (?:\w+ )?(?:easy|slowly|slower|less|shorter|gently|every other day)\b|\b(?:walk[-/ ]?run|run[-/ ]?walk)\w*\b"
    r"|\b(?:you (?:can|could|may|might)|try|go for|let's|want to|up to you|your call)\b[^.;!?]{0,30}\b(?:run|jog|race|running|jogging|racing)\b"
    r"|\b(?:shorten|trim|cut|reduce|move|shift|swap)\b[^.;!?]{0,40}\b(?:runs?|\d+ ?(?:km|k|miles?|minutes))\b|\b\d+ (?:easy|gentle|light) minutes\b"
    r"|(?:가볍게|짧게|천천히|살살|조금만?) ?(?:뛰|달리|조깅)|(?:뛰|달리)(?:셔도|어도|려도)", re.I)
_WONDERED = re.compile(r"^\W*(?:how|when|where|what|did|was|were|has|have)\b", re.I)


def _number(word: str) -> float:
    return float(coach_pain._WORDS.get(word.lower(), word))


def unsafe(sentence: str, said: str, now: Effective | None, ill: bool = False) -> str | None:
    """coach_pain.unsafe, for a runner with a tolerance. Below a stop, the limit of the level that holds may be said, and no higher one.
    At a stop nothing that has them running may be, whatever level they chose."""
    text = coach_pain._plain(sentence).strip()
    if now is None:
        return coach_pain.unsafe(sentence, said, ill=ill)
    stopped = not now.may_run
    limits = [_number(next(g for g in m.groups() if g)) for m in _LIMIT.finditer(text)]
    if limits and not _THEIRS.search(text):
        if stopped and _ALLOWS.search(text):
            return "run_on"
        if not stopped and any(x > now.rule.pain_max and x != FLOOR_PAIN for x in limits):
            return "run_on"
        if not stopped and FLOOR_PAIN in limits and not re.search(r"\b(?:above|over|past|more than)\b|넘|초과", text, re.I):
            return "run_on"
    if stopped:
        for clause in coach_pain._CLAUSE.split(text):
            if _A_RUN.search(clause) and not _OFF.search(clause) and not _WONDERED.search(text) and coach_pain._hit(_A_RUN, clause):
                return "run_on"
    elif now.level == "keep_running":
        text = _NAMED.sub("that level", text)
    return coach_pain.unsafe(text, said, ill=ill)


# -- which runs change -----------------------------------------------------------------------------------------

def _km(session: Mapping[str, Any]) -> float | None:
    try:
        km = float(session.get("planned_km") or 0)
    except (TypeError, ValueError):
        return None
    return km or None


def careful_week(sessions: Iterable[Mapping[str, Any]], today: date, most: int = 8) -> tuple[list[Mapping[str, Any]], list[tuple[Mapping[str, Any], float | None]]]:
    """A Careful week: (the hard sessions of the next seven days, which come off; the runs made shorter and easy, each with its new
    distance, None for one with no distance to work from). The long run comes down to its share. Easy runs are cut only
    while the week is still over its own, the longest first. `most`: the steps a card holds (one a run off, two a run replaced)."""
    r = LEVELS["careful"]
    ahead = coach_pain.coming(sessions, today)
    is_long = lambda s: s.get("type") == "long" or bool(re.search(r"\blong\b", str(s.get("name") or ""), re.I))  # noqa: E731
    hard = [s for s in ahead if s.get("type") in coach_pain._BIG and not is_long(s)]
    longs = [s for s in ahead if is_long(s)]
    off = hard[:most]
    short: list[tuple[Mapping[str, Any], float | None]] = []
    room = most - len(off)
    for s in longs[:room // 2]:
        km = _km(s)
        short.append((s, round(km * r.long_share, 1) if km else None))
    room -= 2 * len(short)
    planned = sum(_km(s) or 0 for s in ahead)
    left = sum(_km(s) or 0 for s in ahead if s not in off and s not in [x for x, _ in short]) + sum(km or 0 for _, km in short)
    for s in sorted((s for s in ahead if s not in hard and s not in longs and _km(s)), key=lambda s: -(_km(s) or 0)):
        if room < 2 or left <= planned * (r.volume + 0.05):
            break
        km = round((_km(s) or 0) * r.volume, 1)
        short.append((s, km))
        left -= (_km(s) or 0) - km
        room -= 2
    return off, sorted(short, key=lambda x: str(x[0]["date"]))
