"""How in-app Coach follows the runner's own injury tolerance (Dec 31, BAR-153). Only with niggles.FLAG on: without it
Coach is as it was, coach_pain.py and the prompt alone.

injury_rules.py says what holds and niggles.py keeps it. This is what Coach is told, what it may say and which runs a card
changes. The order is injury_rules's: emergency, the safety floor, the next morning, then the level they chose. So a stop wins
over the level and over whatever the model writes. It is advice: a runner who still wants their own change after it gets it on a card.

- load(person): what is kept about them (State), or None with the flag off. It may ask PostHog: off the event loop.
- State.judge(messages): what holds for this message (injury_rules.Effective), or None when nothing hurts and nothing is kept.
- prompt(system, ...): Coach's rule about pain, in place of the one with fixed levels.
- advice(...): what to do at the point they are at, for the note under their message.
- unsafe(sentence, ...): coach_pain.unsafe, with the limit of their level let through and, at a stop, any run held back.
- lighter_week(...): the runs a Careful or Balanced week changes.
- still_wants(...): whether somebody who has had the advice asks for their own change all the same.

Nothing here goes to PostHog. PHYSIO REVIEW NEEDED before Keep running goes live (injury_rules.py).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from . import coach_choice, coach_pain, injury_rules, niggles
from .injury_rules import FLOOR_PAIN, LEVELS, ORDER, Effective
from .injury_words import CAREFUL_LINE, NEXT_LINE, approved, limit_line, morning_line, name, step_line  # noqa: F401  (Coach's and the tests' too)

# -- what is kept, and what holds for this message ------------------------------------------------------------

# Red flags that are about a body by themselves. "Worse", "sharp", "a pop" and "gave way" need a place beside them.
_ALONE = frozenset(("emergency", "swelling", "bruising", "gait", "night_or_rest", "numbness", "bone"))
_PLACED = re.compile(r"\b(?:" + coach_pain._PLACE + r")\b|" + "|".join(coach_choice._KO_PLACES), re.I)


def about(message: str) -> bool:
    """coach_pain.about, and any red flag it has no word for: "my knee keeps giving way" has nothing of pain in it."""
    if coach_pain.about(message):
        return True
    found = injury_rules.floor(message)
    return bool(found) and (bool(_ALONE & set(found)) or bool(_PLACED.search(coach_pain._plain(message))))


def older_floor(before: Sequence[str], now: Sequence[str]) -> str | None:
    """The red flag that still holds from older messages (`before`, oldest first), about the place they name now, or any when they
    name none. "Tendon" is no place of its own. Only their saying it has settled lifts it, here or in `now` (State.judge)."""
    def where(x: str) -> set[str]:
        return coach_choice.places(x) - {"tendon"}

    here = set().union(*map(where, now))
    kept: list[str] = []
    follows = False   # "a 6, since Monday" is about the message before it
    for x in before:
        there = where(x)
        if about(x) or injury_rules.settled(x):
            follows = not (here and there and not here & there)
        elif not follows:
            continue
        if follows:
            kept.append(x)
        if not about(x):
            follows = False
    return injury_rules.read(kept).floor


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
    # What they chose in this conversation for a place nothing is kept about (coach_choice.chosen): it holds here and nowhere else.
    chosen: dict[str, str] = field(default_factory=dict)
    # A red flag from an older conversation that nothing is kept about and that they haven't said has settled.
    older: str | None = None

    @property
    def levels(self) -> tuple[str, ...]:
        return ORDER if self.keep_running else ORDER[:-1]

    def level_here(self, messages: Sequence[str]) -> str | None:
        where = next((x for x in reversed(messages) if coach_choice.places(x)), None)
        level = next((v for k, v in self.chosen.items() if where and coach_choice.same(k, where)), None)
        return level if level in self.levels else None

    def about(self, messages: Sequence[str]) -> dict[str, Any] | None:
        """The niggle they are talking about: the last place they named, or the only one there is when they name none."""
        for text in reversed(messages):
            if coach_choice.places(text):
                found = [r for r in self.records if coach_choice.same(r["area"], text)]
                return found[0] if len(found) == 1 else None
        return self.records[0] if len(self.records) == 1 else None

    def judge(self, messages: Sequence[str]) -> Effective | None:
        """What holds now: the most careful of what they say here and what is kept. `messages`: what they said about it, oldest
        first, none when nothing hurts in this conversation."""
        record = self.about(messages) if messages else None
        found = [niggles.effective(r, self.keep_running) for r in self.records if r is not record]
        if messages:
            said = injury_rules.read(messages, record["floor"] if record else self.older)
            kept = record or {}
            steps = kept.get("steps", 0) or (1 if said.morning == "bad" else 0)
            pain = said.pain if said.pain is not None else kept.get("pain")
            found.append(injury_rules.effective(kept.get("tolerance") if record else self.level_here(messages), pain, urgent=said.urgent, floor=said.floor, steps=steps,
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

OLD_RULE = "- Pain and injury (Dec 29)."


def rule(keep_running: bool) -> str:
    """The prompt's rule about pain."""
    levels = " ".join(injury_rules.describe(x) for x in ORDER if keep_running or x != "keep_running")
    return (
        "- Pain and injury. Soreness, pain or a niggle in one place (a tendon, knee, calf, achilles, back, sciatica), or any injury. First know two things: how "
        "bad it is out of ten, and when it started. Ask for whichever they haven't told you, both in one short question, and ask only once: if they don't say or "
        "don't know, go on as for Careful and don't ask again. If they tell of a test run and not how it went, ask that first: how it felt, during it and since. In that "
        "reply give no view on their runs yet. Once you know, go by these three, in this order. "
        "One, the safety floor, whatever level they chose: sharp or worsening pain, swelling, bruising, a pop, a joint giving way, a limp or "
        "any change in how they run, pain at night or at rest, numbness, pain in a bone or a possible stress fracture, or "
        f"more than {FLOOR_PAIN} out of ten. They stop running and see a physio or doctor: take every run of the next seven days off, the long run included, in one "
        "change_several. Suggest no run of your own then, not a short, easy or test one, and no limit to run to. "
        "Two, the next morning: when it hasn't settled within 24 hours, or it's worse the next morning, the next session is one level more careful, however low the score. That comes "
        "before the score. From Careful it is rest or cross-training. "
        f"Three, the level the runner chose for that niggle, which is theirs to choose. {levels} None chosen, or the runner may be under 18: Careful. More pain than their "
        "level allows: they stop that run, and the next session goes by the level below. More than Careful allows: today's and tomorrow's runs off, the week's other hard and long runs cut to 30 "
        "easy minutes, and they tell you how it feels before anything longer. "
        "Work out the next few changes within that, as a running coach would, and offer them as one change they can say yes to. Never tell them which level to choose, "
        "and never suggest a less careful one." + coach_choice.RULE + " Their training is theirs to decide. A change they ask for themselves is proposed exactly as they asked. At the safety floor or after a bad morning they hear the advice first; "
        "when they still want their change after that, propose it, and say in one short line that the advice stands. "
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


def advice(now: Effective | None, messages: Sequence[str], own: bool = False, next_run: Mapping[str, Any] | None = None, told: bool = False,
           hard_run: Mapping[str, Any] | None = None) -> str:
    """The line for the model once enough is known: what to do at the point they are at. "" when how bad isn't known.
    `told`: Daash opens the reply with step_line. `hard_run`: the next hard session, for Keep running."""
    if now is None:
        return ""
    if own and now.kind in ("stop", "rest"):
        return (f"{_ONCE} They have had the advice ({_SAID.get(now.reason or '', 'a red flag') if now.kind == 'stop' else 'it had not settled by the next morning'}) and still want a change of their own. "
                f"It is theirs to decide. {coach_pain._AS_ASKED} Say in one short sentence that it is their choice and the advice stands: "
                + ("stop running and see a physio or doctor first." if now.kind == "stop" else "rest or cross-training next, and a physio is the person to look at it.")
                + " Add no run of your own, no limit to run to, and never that it is safe or fine.")
    if now.kind in ("emergency", "stop"):
        return (f"{_ONCE} What they describe ({_SAID.get(now.reason or '', 'a red flag')}) is over the safety floor. That comes before the level they chose and a low score. "
                "Daash tells them itself to stop running and see a physio or doctor, so don't say that again. Call change_several in this reply to propose taking every run of the "
                "next seven days off, the long run included, then say in one sentence that you've proposed it. No run of any kind, no easier or shorter one, no limit to run to, and no level.")
    if coach_pain.asks_test(messages) and not own:
        return coach_pain.ASK_TEST
    if now.kind == "rest":
        what = (f"call unschedule_workout for {str(next_run['date'])[:10]}, schedule_id {next_run['schedule_id']}, to propose taking it off" if next_run
                else "there is no run in the next seven days to take off, so say that")
        return (f"{_ONCE} It hadn't settled by the next morning, or was worse. That comes before the score, and before the level: the next session is rest or "
                f"cross-training. So {what}. Say in a few words that the next morning is why, and ask them to tell you how it feels the morning after. Nothing about the runs after that one.")
    if own:
        return coach_pain._AS_ASKED
    if now.pain is None:
        return ""
    down = f" It hadn't settled by the next morning, so for the next session they are on {name(now.level)}: say so in a few words, and that this comes before the score." if now.stepped_down else ""
    if now.over:
        down += f" Their pain is over the limit of {name(now.over)}, which is {LEVELS[now.over].pain_max} out of 10: say that in a few words, and that they stop a run when it gets there."
        if now.over != now.level and not now.stepped_down:
            down += f" So the next session goes by {name(now.level)}: say so."
    if told:
        down = (" " + ("It hadn't settled by the next morning. " if now.stepped_down else "") + (f"Their pain is over the limit of {name(now.over)}. " if now.over else "")
                + f"Daash says that above your reply, and that they go by {name(now.level)} now, so don't say it again and name no other level.")
    tested = coach_pain.test_run(messages)
    how = coach_pain._AFTER_TEST.get(tested or "", "")
    if now.kind == "ease":
        return f"{_ONCE}{down} {coach_pain._DO['middle']}{how}"
    share = round(now.rule.volume * 100)
    if now.level == "careful":
        return (f"{_ONCE}{down} They are on Careful. Propose a lighter week: call change_several in this reply to take off the hard sessions of the next seven days{TODAY_TOO if now.over else ''}. Daash adds the rest to the card: the "
                f"long run comes down to about half, and easy runs where needed, so the week is about {share}%. Offer the bike, pool or gym in place of a run." + _explain("careful") + how)
    if now.level == "balanced" and tested == "good":
        return f"{_ONCE}{down} They are on Balanced. {coach_pain._DO['mild']}{_explain('balanced')}{how}"
    if now.level == "balanced":
        return (f"{_ONCE}{down} They are on Balanced. Propose a slightly lighter week: call change_several in this reply to make the hard sessions of the next seven days easy runs{TODAY_TOO if now.over else ''}. Daash adds the rest to "
                f"the card: the long run comes down to about {round(now.rule.long_share * 100)}%, and easy runs where needed, so the week is about {share}%. Strides are fine while the pain stays low."
                + _explain("balanced") + how)
    week = ("propose no change unless they ask for one, and say in one short sentence that the week stays as planned on the level they chose" if now.hard_ok
            else f"with pain over {injury_rules.HARD_PAIN} a hard session doesn't go ahead: " + ("there is none in the next seven days, so say the week stays as planned" if hard_run is None else
                 f"propose {hard_run.get('name') or 'the next one'} on {str(hard_run['date'])[:10]}, and no other run, as a steady or easy run of the same distance with change_run_day, and say why in a few words")
            + ". Their pain is within the limit of the level they chose, not over it, so say it is over no limit")
    return (f"{_ONCE}{down} They chose Keep running. The planned distance stays as it is, never more, and the long run no longer than their longest of recent weeks. So {week}. "
            f"Never that it is safe or fine.{_explain('keep_running')}{how}")


TODAY_TOO = ", and today's run too, whatever it is"


def next_hard(sessions: Iterable[Mapping[str, Any]], today: date) -> Mapping[str, Any] | None:
    """The first hard session of the next seven days. The long run isn't one, also with a faster end."""
    return next((s for s in coach_pain.coming(sessions, today) if s.get("type") in coach_pain._BIG and not _is_long(s)), None)


# What somebody who has had the advice says when they still want their run ("I'm doing it anyway"), and what only asks or takes runs off.
_STILL = re.compile(
    r"\b(?:any ?way|regardless|go ahead|do it|i(?:'m| am) (?:still )?(?:going to|gonna|doing|running)|i(?:'ll| will) (?:still )?(?:run|do|jog|take)|i(?:'d| would) (?:still )?(?:like|rather|prefer)"
    r"|i (?:still |really )?want|still want|put|add|schedule|book|move|swap|keep|leave|make|change|shorten|give me|send)\b"
    r"|그래도|그냥|상관없|할래|할게|뛸래|뛸게|달릴래|달릴게|넣어|추가|옮겨|바꿔|그대로", re.I)
_MAY_I = re.compile(r"^\W*(?:(?:but|and|so|ok(?:ay)?) )?(?:can|could|should|may|might) i\b|\b(?:is it|would it be|is that) (?:ok(?:ay)?|fine|safe|bad)\b|(?:되나요|될까요|괜찮(?:을까|나)요)", re.I)


def still_wants(message: str) -> bool:
    text = coach_pain._plain(message).replace("’", "'")
    return not coach_pain.asks_off(text) and not _MAY_I.search(text) and (coach_pain.asks_one(text) or bool(_STILL.search(text)))


def note(now: Effective | None, said: str, kept: Sequence[Mapping[str, Any]]) -> str:
    """What goes under a message about pain, in place of chat_pilot's own (which allows one level for everybody)."""
    who = "a physio or doctor is who to see" if now and now.kind in ("emergency", "stop") else "a physio is the only person to suggest, in one short line: don't write GP or doctor"
    said = said or ("If this is about pain, a niggle or an injury: ask how bad it is out of ten and when it started, unless they have said, or have been asked already. If they have been, "
                    "go on as for Careful: say what you would change in the next few runs and offer it as one change.")
    return (f"{said} For pain, {who}. Nothing on treating it or what it is, and never that it is safe or fine to run. Chest pain, trouble breathing, fainting or dizziness is different: no "
            "questions, tell them to stop and get medical help now. Notes kept now: " + ("; ".join(f"“{x['text']}”" for x in kept) if kept else "none") + ".")


# -- a question about tendon loading -----------------------------------------------------------------------------
# Jan 1: "is the high-low method something we could use?" was refused, with a week off from an older conversation on top. What
# loading is, in general, is Daash's own fixed answer: no exercise, weight, sets or days, which a physio sets.

_LOADING = re.compile(
    r"\btendons?\b[^.;!?]{0,30}\bload(?:s|ing)?\b|\bload(?:s|ing)?\b[^.;!?]{0,20}\btendons?\b|\bheavy[- ]slow[- ]resistance\b|\bhigh[- /]low (?:\w+ ){0,2}(?:method|load\w*|approach|protocol)\b"
    r"|\b(?:isometrics?|eccentrics?)\b|힘줄.{0,10}(?:부하|로딩)|등척성|편심성|신장성", re.I)
_HIGH_LOW = re.compile(r"\bhigh[- /](?:and[- ])?low\b|고강도.{0,6}저강도|하이.?로우", re.I)
_ASKING = re.compile(r"[?？]|^\W*(?:what|how|is|are|can|could|should|would|do|does|tell me|explain)\b|\b(?:what about|thoughts on|tell me about|worth (?:trying|doing))\b|(?:인가요|일까요|될까요|할까요|알려 ?(?:줘|주세요))", re.I)
# Asked to put one on the plan: that is a strength session, and the model's.
_ADDS = re.compile(r"\b(?:add|put|build|create|schedule|include|log|save)\b|추가|넣어|만들어", re.I)

LOADING = {
    "en": "Tendon loading means putting load through a tendon a little at a time, so it gets used to more.",
    "ko": "힘줄 부하 훈련은 힘줄에 주는 부하를 조금씩 늘려 더 큰 부하에 적응하게 하는 방법이에요.",
}
LOADING_HIGH_LOW = {
    "en": " High-low usually means heavier days with lighter ones in between, so the tendon has time to settle.",
    "ko": " 하이로우는 보통 부하가 큰 날 사이에 가벼운 날을 두어 힘줄이 가라앉을 시간을 주는 방식이에요.",
}
LOADING_WHO = {
    "en": ("Building load up gradually is a common approach for Achilles and kneecap tendons. Whether it suits yours, and which exercises and how heavy, is for a physio to set. "
           "Once you have a routine, tell me which days are heavy and I can plan your runs around them."),
    "ko": ("부하를 서서히 늘리는 방법은 아킬레스건과 무릎 힘줄에 흔히 쓰여요. 본인에게 맞는지, 어떤 운동을 얼마나 무겁게 할지는 물리치료사가 정해야 해요. "
           "루틴이 정해지면 부하가 큰 날을 알려 주세요. 그날에 맞춰 러닝을 계획해 드릴게요."),
}
HOW_BAD = {
    "en": "How bad is it out of 10 today, and when did it start? Then you can choose how careful I should be with your runs.",
    "ko": "오늘 통증은 10점 만점에 몇 점이고, 언제 시작됐나요? 그다음 러닝을 얼마나 조심스럽게 할지 고르실 수 있어요.",
}
STILL_STOPPED = {
    "en": "What you told me before still means no running until a physio or doctor has looked at it. Has anything changed since?",
    "ko": "전에 말씀하신 증상 때문에 물리치료사나 의사가 볼 때까지는 달리기를 쉬는 것이 좋아요. 그 뒤로 달라진 점이 있나요?",
}
LOADING_NOTE = (" Daash has answered their question about tendon loading above your reply: don't answer it again, and add nothing about exercises.")
# Nothing said about it in this conversation, and no red flag in an older one.
NO_SCORE = ("They haven't said how bad it is today. What they said about pain on another day, and any advice given then, may be out of date: don't suggest runs off, or a physio before the next run, "
            "because of it. Answer what they asked, and ask how bad it is out of ten today and when it started. If you have asked that already, go by Careful.")


_UNTIL = re.compile(r"\b(?:keep|leave|take) (?:all |your |the |any )*(?:runs?|running) off\b[^.!?]{0,15}\buntil\b", re.I)


def too_much(sentence: str) -> bool:
    """coach_pain.too_much, and "I'd keep runs off until a physio has seen it"."""
    return coach_pain.too_much(sentence) or bool(_UNTIL.search(coach_pain._plain(sentence)))


def asks_loading(message: str) -> bool:
    """A question about tendon loading as a method."""
    text = coach_pain._plain(message)
    found = _LOADING.search(text)
    sure = found and re.search(r"load|resist|부하|로딩|high", found.group(0), re.I)
    return bool(found and (sure or _PLACED.search(text)) and _ASKING.search(text) and not _ADDS.search(text))


def loading(message: str, lang: str = "en", then: str = "") -> str:
    """The answer to it. `then`: what Daash asks after it."""
    first = LOADING[lang] + (LOADING_HIGH_LOW[lang] if _HIGH_LOW.search(coach_pain._plain(message)) else "")
    return "\n\n".join(x for x in (first, LOADING_WHO[lang], then) if x)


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
# "4 is over your Balanced limit", to somebody whose pain is over no limit. "If it goes over" is the rule, not a claim.
_OVER_LIMIT = re.compile(r"\b(?:over|above|past|exceeds?|beyond)\b[^.;!?]{0,30}\b(?:limit|allows)\b", re.I)
_SHOULD_IT = re.compile(r"\b(?:if|when|once|until|goes|gets|rises|climbs|reaches|stop|not|isn't)\b", re.I)
_WONDERED = re.compile(r"^\W*(?:how|when|where|what|did|was|were|has|have)\b", re.I)


def _number(word: str) -> float:
    return float(coach_pain._WORDS.get(word.lower(), word))


def unsafe(sentence: str, said: str, now: Effective | None, ill: bool = False, own: bool = False) -> str | None:
    """coach_pain.unsafe, for a runner with a tolerance. Below a stop, the limit of the level that holds may be said, and no higher one.
    At a stop nothing that has them running may be, whatever level they chose, but for the change they still want after the advice (`own`)."""
    text = coach_pain._plain(sentence).strip()
    if now is None:
        return coach_pain.unsafe(sentence, said, ill=ill)
    stopped = not now.may_run and not own
    limits = [_number(next(g for g in m.groups() if g)) for m in _LIMIT.finditer(text)]
    past = bool(_OVER_LIMIT.search(text)) and not _SHOULD_IT.search(text)
    if past and not stopped and not now.over:
        return "run_on"
    if past and now.over:
        limits = [x for x in limits if x != LEVELS[now.over].pain_max]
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
    elif "keep_running" in (now.level, now.over):
        text = _NAMED.sub("that level", text)
    return coach_pain.unsafe(text, said, ill=ill)


# -- which runs change -----------------------------------------------------------------------------------------

def _km(session: Mapping[str, Any]) -> float | None:
    try:
        km = float(session.get("planned_km") or 0)
    except (TypeError, ValueError):
        return None
    return km or None


def _is_long(session: Mapping[str, Any]) -> bool:
    return session.get("type") == "long" or bool(re.search(r"\blong\b", str(session.get("name") or ""), re.I))


def lighter_week(sessions: Iterable[Mapping[str, Any]], today: date, level: str = "careful",
                 most: int = 8, today_off: bool = False) -> tuple[list[Mapping[str, Any]], list[tuple[Mapping[str, Any], float | None]]]:
    """A Careful or Balanced week: (the runs of the next seven days that come off; the runs made shorter and easy, each with its new
    distance, None for one with no distance to work from). Hard sessions come off on Careful and become easy runs on Balanced. The
    long run comes down to its share. Easy runs are cut only while the week is still over its own, the longest first. `most`: the
    steps a card holds (one a run off, two a run replaced). `today_off`: the pain is over the limit of the level it was on, so today's
    run comes off as well, whatever it is."""
    r = LEVELS[level]
    ahead = coach_pain.coming(sessions, today)
    now_off = [s for s in ahead if str(s["date"])[:10] == today.isoformat()] if today_off else []
    rest = [s for s in ahead if s not in now_off]
    hard = [s for s in rest if s.get("type") in coach_pain._BIG and not _is_long(s)]
    longs = [s for s in rest if _is_long(s)]
    off = [*now_off, *(hard if level == "careful" else [])][:most]
    short: list[tuple[Mapping[str, Any], float | None]] = []
    room = most - len(off)
    for s, share in [*((s, r.volume) for s in hard if level != "careful"), *((s, r.long_share) for s in longs)]:
        if room < 2:
            break
        km = _km(s)
        short.append((s, round(km * share, 1) if km else None))
        room -= 2
    planned = sum(_km(s) or 0 for s in ahead)
    left = sum(_km(s) or 0 for s in ahead if s not in off and s not in [x for x, _ in short]) + sum(km or 0 for _, km in short)
    for s in sorted((s for s in rest if s not in hard and s not in longs and _km(s)), key=lambda s: -(_km(s) or 0)):
        if room < 2 or left <= planned * (r.volume + 0.05):
            break
        km = round((_km(s) or 0) * r.volume, 1)
        short.append((s, km))
        left -= (_km(s) or 0) - km
        room -= 2
    return off, sorted(short, key=lambda x: str(x[0]["date"]))
