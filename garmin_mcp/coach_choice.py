"""Coach asks the runner how careful to be with a niggle, once (Dec 31, BAR-154). Only with niggles.FLAG on.

Everything here is Daash's own: fixed words under the model's reply, and the runner's answer read by rule. The model never asks
which level, never picks one and never saves one, so it can't leave the risks out or take a "yes" to something else for a yes to this.

The order, for a niggle nothing is kept about:
1. Where it is and how bad are known, not since when: when() asks that, once.
2. Then question(): the levels, what each allows, the risk, and what always means stop. Once for a place, answered or not.
3. They choose one: it holds in this conversation. Anything else is Careful, and nobody asks again.
4. offer(): what would be kept, the consent line and the disclaimer. Only "save" (or a yes to that alone) keeps it.
A red flag stops all of it. A kept niggle's level is changed, or the niggle forgotten, by telling Coach.

What was asked is on the reply itself (chat_pilot, ASKED and OFFER in its args, sealed like its words), so it is found again
whatever the language. The words are this file's own and wait for the PRD's (its sections 4 and 8): change them here, and
niggles.CONSENT_VERSION with offer().
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from . import coach_pain
from .injury_rules import FLOOR_PAIN, LEVELS, ORDER

ASKED, WHEN, OFFER = "injury_asked", "injury_when", "injury_offer"   # on a reply: the place it asked about, or what it offered to keep


# -- where it is ---------------------------------------------------------------------------------------------------

_KO_PLACES = {"무릎": "knee", "종아리": "calf", "발목": "ankle", "발바닥": "foot", "발": "foot", "정강이": "shin", "허벅지": "quad", "햄스트링": "hamstring",
              "허리": "back", "고관절": "hip", "엉덩이": "glute", "아킬레스": "achilles"}
_WHERE = re.compile(r"\b(?:" + coach_pain._PLACE + r"|back)\b|" + "|".join(_KO_PLACES), re.I)
# "I'll be back", "back to running" and "go back" are no place.
_NO_BACK = re.compile(r"\b(?:be|go|going|get|getting|come|coming|came|went|got|way|moved?|bounce|ease|easing|cut|cutting|hold|holding|dial) $", re.I)
_ONE = {"calves": "calf", "feet": "foot", "arches": "arch", "arche": "arch", "sciatic": "sciatica"}
_SIDE = re.compile(r"\b(left|right)\b|(왼|오른)", re.I)


def _found(text: str) -> list[tuple[str, str]]:
    """The places in a message, in order: (the one word it goes by, the word they used)."""
    text, out = coach_pain._plain(text), []
    for m in _WHERE.finditer(text):
        word = m.group(0).lower()
        if word == "back" and (_NO_BACK.search(text[:m.start()]) or re.match(r" (?:to|in|on|at|from|into|out|down|up|off)\b", text[m.end():], re.I)):
            continue
        one = _KO_PLACES.get(word) or _ONE.get(word) or (word[:-1] if word.endswith("s") and word != "achilles" else word)
        out.append((one, word))
    return out


def places(text: str) -> set[str]:
    return {one for one, _ in _found(text)}


def side(text: str) -> str | None:
    found = {("left" if (m.group(1) or "").lower() == "left" or m.group(2) == "왼" else "right") for m in _SIDE.finditer(text)}
    return found.pop() if len(found) == 1 else None


def same(area: str, text: str) -> bool:
    """Whether `text` names the place `area` is: "my knee" is the left knee, "my right knee" isn't."""
    theirs = side(text)
    return bool(places(area) & places(text)) and not (theirs and side(area) not in (None, theirs))


def area(messages: Sequence[str], lang: str = "en") -> str | None:
    """Where it hurts, short enough to keep: "left knee". The last place they named, with its side when they gave one."""
    for text in reversed(messages):
        if got := _found(text):
            one, word = got[0]
            which = side(text) or next((side(x) for x in reversed(messages) if one in places(x) and side(x)), None)
            if word in _KO_PLACES:
                return ({"left": "왼쪽 ", "right": "오른쪽 "}.get(which or "", "")) + word
            return f"{which} {one}" if which else one
    return None


# -- when it started --------------------------------------------------------------------------------------------------

_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_KO_DAYS = "월화수목금토일"
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_DAY = r"(mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?"
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_COUNT = {**coach_pain._WORDS, "a": 1, "an": 1, "a couple of": 2, "a couple": 2, "couple of": 2, "a few": 3, "few": 3, "several": 4}
_CUE = r"\b(?:since|started|began|begun|came on|come on|noticed(?: it)?|appeared)\b(?:[ '-]+(?!(?:but|and|so|now|can|could|should|shall|will|would|may)\b)\w+){0,6}?[ '-]+"
_AFTER = r"\b(?:after|during) (?:my |the |a )?(?:last )?"
_UNITS = {"day": 1, "week": 7, "month": 30, "year": 365}
_SPAN = re.compile(r"(?<![\w.])(\d{1,3}|" + "|".join(sorted(_COUNT, key=len, reverse=True)) + r")(?: or (?:so|\w+))? (day|week|month|year)(s?)\b(?: ago| now)?", re.I)
_AHEAD = re.compile(r"\b(?:in|within|next|every|only|last(?=\W+\w+ (?:run|race))|another|coming|for the next|over the next) (?:about |around |the )?$", re.I)
_UNTIL = re.compile(r"^\W*(?:until|till|to go|to|away|out|from now|before|off|plan|time|a week|per week|of (?:rest|training|running)|streak|long|old|post)\b", re.I)
_PAST = re.compile(r"\b(?:for|since|ago|started|over|about|around|nearly|almost|roughly|maybe|past|last)\b[^.;!?]{0,12}$", re.I)
_KO_COUNT = {"하루": 1, "이틀": 2, "사흘": 3, "나흘": 4, "닷새": 5, "일주일": 7, "한 주": 7, "보름": 15, "한 달": 30, "한달": 30, "몇 주": 21, "며칠": 3, "몇 달": 90,
             "이 주": 14, "두 주": 14, "세 주": 21, "두 달": 60, "두달": 60, "세 달": 90}


def _weekday(name: str, today: date) -> date:
    """The last one before today."""
    at = _DAYS.index(name.lower()[:3])
    return today - timedelta(days=(today.weekday() - at) % 7 or 7)


def _month(name: str, day: str | None, today: date) -> date | None:
    try:
        found = date(today.year, _MONTHS.index(name.lower()[:3]) + 1, int(day or 1))
        return found if found <= today else found.replace(year=today.year - 1)
    except ValueError:
        return None


def _started(message: str, today: date, answering: bool) -> date | None:
    text = coach_pain._plain(message)
    cue = "" if answering else f"(?:{_CUE}|{_AFTER})"
    for words, days in ((r"day before yesterday", 2), (r"yesterday|last night", 1), (r"today|this morning|this afternoon|this evening|tonight|just now", 0), (r"last week", 7),
                        (r"last month", 30), (r"last year", 365), (r"this week", today.weekday())):
        if re.search(cue + rf"\b(?:{words})\b", text, re.I):
            return today - timedelta(days=days)
    if (m := re.search((r"" if answering else f"(?:{_CUE}|{_AFTER})") + r"\b" + _DAY + r"\b", text, re.I)):
        return _weekday(m.group(1), today)
    if (m := re.search((r"" if answering else _CUE) + r"\b(?:the )?(?:(\d{1,2})(?:st|nd|rd|th)? (?:of )?)?" + _MONTH + r"\b(?: (\d{1,2})(?:st|nd|rd|th)?\b)?", text, re.I)):
        if found := _month(m.group(2), m.group(1) or m.group(3), today):
            return found
    for m in _SPAN.finditer(text):
        n = _COUNT.get(m.group(1).lower())
        n = int(m.group(1)) if n is None else n
        one = n == 1 and not m.group(3)
        before, after = text[:m.start()], text[m.end():]
        if (one or m.group(3)) and not _AHEAD.search(before) and not _UNTIL.search(after) \
                and (answering or m.group(3) or m.group(0).lower().endswith(("ago", "now")) or _PAST.search(before)):
            return today - timedelta(days=n * _UNITS[m.group(2).lower()])
    return _started_ko(text, today, answering)


def _started_ko(text: str, today: date, answering: bool) -> date | None:
    since = "" if answering else r" ?(?:러닝 ?|아침 ?|저녁 ?|밤 ?)?(?:부터|에 ?시작|이후|전부터|뛰고|달리고)"
    for words, days in (("그저께|그제", 2), ("어제|어젯밤", 1), ("오늘", 0), ("지난 ?주", 7), ("지난 ?달", 30)):
        if re.search(f"(?:{words}){since}", text):
            return today - timedelta(days=days)
    if m := re.search(f"([{_KO_DAYS}])요일{since}", text):
        return today - timedelta(days=(today.weekday() - _KO_DAYS.index(m.group(1))) % 7 or 7)
    ago = r" ?(?:정도|쯤)? ?(?:전|째|동안|됐|됬|되었)" if not answering else ""
    if m := re.search(r"(\d{1,3}) ?(일|주|달|개월|년)(?:일)?(?:간)?" + ago, text):
        return today - timedelta(days=int(m.group(1)) * {"일": 1, "주": 7, "달": 30, "개월": 30, "년": 365}[m.group(2)])
    if m := re.search("(" + "|".join(sorted(_KO_COUNT, key=len, reverse=True)) + ")" + ago, text):
        return today - timedelta(days=_KO_COUNT[m.group(1)])
    return None


def started(messages: Sequence[str], today: date, answer: str | None = None) -> date | None:
    """The day it started, by what they said, or None. `answer`: the message that came right after "when did it start?", where
    a day alone is enough. A day said without "since" or "ago" isn't one: "it hurts, can I still run on Sunday?"."""
    if answer is not None and (found := _started(answer, today, True)):
        return found
    return next((found for text in reversed(messages) if (found := _started(text, today, False))), None)


# -- what they answer ---------------------------------------------------------------------------------------------------

_NAMES = {"careful": r"careful|조심스럽게|조심스러운|조심", "balanced": r"balanced|균형 ?있게|균형 ?잡힌|균형", "keep_running": r"keep(?:ing)? running|계속 ?(?:달리기|달릴|달려|뛸|뛰)"}
_NAME = re.compile("|".join(f"(?P<{k}>(?<![a-z]){v}(?![a-z]))" for k, v in _NAMES.items()), re.I)
_ASIDE = re.compile(r"(?:\b(?:not|never|no longer|without)|n't)\b(?: \w+){0,4}\s*$|\b(?:than|instead of|from|off)\b(?: the)?\s*$", re.I)
_ASKS = re.compile(r"^\W*(?:and |but |so |ok,? |okay,? )?(?:can|could|should|shall|is|are|was|do|does|did|what|which|why|how|when|where|who|would|will|may|if|unless)\b|(?:까요|나요|가요|인가|뭐|무엇|무슨|어떤|왜)\b", re.I)
_REQUEST = re.compile(r"^\W*(?:please )?(?:can|could|will|would) (?:you|we|i) (?:please |just )?(?:put|switch|change|move|set|make|use|choose|pick|go with|go for)\b|(?:바꿔|변경해|해) ?(?:줄래|주실래|주시겠|줄 ?수|주실 ?수)", re.I)
_POLITE = (r"(?:ok|okay|yes|yeah|sure|please|thanks|thank you|let's|lets|i'll|i will|i'd|i would|i want|i think|like|to|go|going|with|for|the|a|an|on|be|it|is|then|option|level|pick|choose|take|try|"
           r"now|probably|maybe|say|do|use|me|put|switch|change|set|make|that|one|prefer|rather|am|i'm|stay|my|instead|actually|and|back|"
           r"네|넵|예|응|저는|전|로|으로|요|이요|할게요|할래요|해|주세요|해주세요|부탁해요|부탁드려요|단계|선택|바꿔|갈게요|하겠습니다|하고|싶어요)")
_TOLD = r"(?:(?:switch|change|put|set|move|bump|drop|take|bring)\b(?: \w+){0,6}? (?:to|on|onto)|(?:choose|pick|use|select|try|want|prefer|go (?:with|for|to)|make it|(?:be|stay|go(?:ing)?|i'm) on)) (?:the )?"
_ENDS = r"(?=\W*(?:$|for|level|on my|instead|please|now|then|with my|because|since|as|and|but|until)\b|\W*$)"


def _clauses(text: str) -> list[tuple[str, bool]]:
    """(a part of the message, whether it asks something)."""
    out = []
    for m in re.finditer(r"([^.!?;,\n]+)([.!?;,\n]*)", text):
        out.append((m.group(1).strip(), not _REQUEST.search(m.group(1)) and ("?" in m.group(2) or bool(_ASKS.search(m.group(1))))))
    return out


def choice(message: str, just_asked: bool = False) -> str | None:
    """The level a message chooses, or None. Right after the question any level it names is the answer; elsewhere it has to be the
    whole message ("Balanced please") or be told ("put me on Balanced"): "be careful" and "I want to keep running" are neither.
    A question ("can I keep running?") never is, nor a message that names two."""
    text = coach_pain._plain(message or "").replace("’", "'")
    named, told = set(), set()
    for clause, asks in _clauses(text):
        if asks:
            continue
        for m in _NAME.finditer(clause):
            if _ASIDE.search(clause[:m.start()]):
                continue
            level = m.lastgroup or ""
            named.add(level)
            alone = not re.sub(r"[^\w가-힣']+", "", re.sub(r"(?<![\w가-힣'])" + _POLITE + r"(?![\w가-힣'])", " ", _where_off(clause[:m.start()] + " " + clause[m.end():]), flags=re.I))
            # "I want to keep running" and "I'll be careful" are ways to talk, not the names of levels.
            wants = re.search(r"\b(?:want|like|prefer|going|have|need|i'll|let's|will) (?:to )?$" if level == "keep_running" else r"\b(?:be|being|more|very|too|so) $", clause[:m.start()], re.I)
            if (alone and not wants) or re.search(_TOLD + r"$", clause[:m.start()], re.I) and re.match(_ENDS, clause[m.end():], re.I) and not wants \
                    or re.match(r" ?(?:단계)?(?:으로|로) ?(?:바꿔|변경|해|설정|할게|갈게)", clause[m.end():]):
                told.add(level)
    if len(named) != 1:
        return None
    return next(iter(named)) if just_asked or told else None


def _where_off(text: str) -> str:
    return _SIDE.sub(" ", re.sub(r"(왼|오른)쪽?", " ", _WHERE.sub(" ", text)))


_DONT_SAVE = re.compile(r"\b(?:don't|do not|no need to|without|not|never|rather not|rather you didn't) (?:\w+ )?(?:sav(?:e|ing)|keep(?:ing)?(?! running)|stor(?:e|ing)|record(?:ing)?|remember(?:ing)?)\b"
                        r"|저장(?:은|을)? ?(?:하지 ?마|안 ?|하지 ?않|말)", re.I)
_SAVE = re.compile(r"^\W*(?:(?:yes|yeah|yep|ok|okay|sure|please|go ahead|and|네|예|응|좋아요)\W+)*(?:you can |do )?(?:save(?: (?:it|this|that))?|저장(?:해|할게요|해요|해 ?주세요|해줘|하세요|해 ?줘요)?)"
                   r"(?:\W+(?:please|thanks|thank you|then|for me))*\W*$", re.I)
_YES = re.compile(r"^\W*(?:yes|yeah|yep|yup|sure|ok|okay|go ahead|please|네|예|응|좋아요?)(?:\W+(?:please|thanks|thank you|go ahead))*\W*$", re.I)
_NO = re.compile(r"^\W*(?:no|nope|nah|no thanks|no thank you|not now|don't|아니요?|아뇨|괜찮아요)(?:\W+(?:thanks|thank you|please|don't(?: save)?(?: it| that| this)?))*\W*$", re.I)


def dont_save(message: str) -> bool:
    return bool(_DONT_SAVE.search(coach_pain._plain(message)))


def answer(message: str, offered: Mapping[str, Any], just_offered: bool) -> str | None:
    """"save", "no" or None, to the offer to keep it. A plain yes counts only right after an offer in a reply that asked nothing else."""
    text = coach_pain._plain(message).replace("’", "'")
    if _SAVE.match(text):
        return "save"
    if just_offered and offered.get("yes") and _YES.match(text):
        return "save"
    if just_offered and (_NO.match(text) or (_DONT_SAVE.search(text) and choice(text) is None and len(text) < 60)):
        return "no"
    return None


_FORGET = re.compile(r"^\W*(?:please |can you |could you )?(?:forget|delete|remove|erase|stop keeping)(?: about| what (?:you|coach|daash) (?:know|keep|have|saved)s?(?: about)?| everything about)? "
                     r"(?:my |the )?((?:left |right |lower |upper )?[a-z ]{2,14}?)(?: (?:niggle|pain|injury|record|entry))?(?: please)?\W*$"
                     r"|^\W*(.{1,14}?)(?:을|를)? ?(?:기록|통증 ?기록|니글)?(?:을|를|은)? ?(?:삭제|지워|잊어)[가-힣 ]*\W*$", re.I)


def forgets(message: str) -> str | None:
    """The place a message asks to have forgotten ("forget my left knee"), when that is the whole of it."""
    m = _FORGET.match(coach_pain._plain(message).replace("’", "'"))
    said = next((g for g in (m.groups() if m else ()) if g), None)
    return said if said and places("my " + said) and not _where_off(said).strip(" 의lowerup") else None


# -- what this conversation has come to -----------------------------------------------------------------------------------

def _args(row: Mapping[str, Any]) -> Mapping[str, Any]:
    return row["args"] if isinstance(row.get("args"), Mapping) else {}


def asked(rows: Iterable[Mapping[str, Any]], where: str, key: str = ASKED) -> bool:
    """Whether they were asked about this place before, answered or not."""
    return any(_args(r).get(key) and same(str(_args(r)[key]), where) for r in rows)


def last_reply(rows: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    return next((r for r in reversed(rows) if r.get("role") == "assistant" and str(r.get("content") or "").strip()), None)


def _choices(rows: Sequence[Mapping[str, Any]], text: str) -> list[tuple[str, str, bool]]:
    """Every level they chose for a place they were asked about: (the place, the level, whether `text`, the newest message, did it)."""
    out: list[tuple[str, str, bool]] = []
    open_: list[str] = []
    just = None
    for row in [*rows, {"role": "user", "content": text, "newest": True}]:
        said = str(row.get("content") or "")
        if row.get("role") == "assistant" and said.strip():
            just = str(_args(row).get(ASKED) or "") or None
            if just:
                open_ = [x for x in open_ if x != just] + [just]
        elif row.get("role") == "user" and open_:
            level = choice(said, just is not None)
            named = [x for x in reversed(open_) if same(x, said)]
            if level and (named or not places(said)):
                out.append((named[0] if named else just or open_[-1], level, bool(row.get("newest"))))
            just = None
    return out


def chosen(rows: Sequence[Mapping[str, Any]], text: str) -> dict[str, str]:
    """What they chose for each place they were asked about, in these messages and `text`, the newest."""
    return {where: level for where, level, _ in _choices(rows, text)}


def answered(rows: Sequence[Mapping[str, Any]], text: str) -> str | None:
    """The place `text` itself chooses a level for, of those they were asked about."""
    return next((where for where, _, now in _choices(rows, text) if now), None)


def about(messages: Sequence[str], where: str) -> list[str]:
    """The messages about this place: from the newest back, up to one that names another."""
    out: list[str] = []
    for text in reversed(messages):
        if places(text) and not same(where, text):
            break
        out.insert(0, text)
    return out


# -- the words --------------------------------------------------------------------------------------------------------------

def _its(where: str, lang: str) -> str:
    return where if lang == "ko" else f"your {where}"


def _share(x: float, lang: str) -> str:
    if lang == "ko":
        return "주간 거리는 계획대로" if x >= 1 else f"주간 거리는 계획의 약 {round(x * 100)}%"
    return "your planned week" if x >= 1 else f"about {round(x * 100)}% of your planned week"


def when(where: str, lang: str = "en") -> str:
    return f"{where} 통증은 언제 시작됐나요?" if lang == "ko" else f"When did {_its(where, lang)} start hurting?"


def question(where: str, levels: Sequence[str], lang: str = "en") -> str:
    """The question itself, with what each level allows and its risk. `levels`: the ones they may choose (niggles.offered)."""
    lines = []
    for level in (x for x in ORDER if x in levels):
        r = LEVELS[level]
        if lang == "ko":
            lines.append(f"- {r.ko}: 달릴 때 통증 10점 만점에 {r.pain_max}점까지, {_share(r.volume, lang)}." + (" 더 나빠질 위험이 가장 커요." if level == "keep_running" else
                         " 나빠질 위험이 가장 낮아요." if level == "careful" else " 위험은 조심스럽게보다 조금 커요."))
        else:
            lines.append(f"- {r.name}: pain up to {r.pain_max} out of 10 during a run, and {_share(r.volume, lang)}." + (" The most risk of it getting worse." if level == "keep_running" else
                         " The least risk of it getting worse." if level == "careful" else " A little more risk than Careful."))
    if lang == "ko":
        return (f"{where}, 얼마나 조심할까요?\n" + "\n".join(lines) + f"\n\n무엇을 고르든 날카롭거나 심해지는 통증, 붓기, 절뚝거림, {FLOOR_PAIN}점이 넘는 통증이 있으면 멈추고 물리치료사나 의사에게 "
                "진료를 받으세요. 이것은 의학적 조언이 아니고, 위험이 없는 단계는 없어요.\n\n하나를 골라 답해 주세요. 고르지 않으면 조심스럽게로 진행해요. 직접 저장하겠다고 하기 전에는 아무것도 저장하지 않아요.")
    return (f"How careful do you want to be with {_its(where, lang)}?\n" + "\n".join(lines) + "\n\nWhichever you choose, sharp or worsening pain, swelling, a limp or more than "
            f"{FLOOR_PAIN} out of 10 always means stop and see a physio or doctor. This isn't medical advice, and no level is without risk.\n\n"
            "Reply with one of them. If you don't choose, Daash goes with Careful. Nothing is saved unless you say so.")


def _day(day: str | None, lang: str) -> str:
    if not day:
        return ""
    d = date.fromisoformat(day)
    return f"{d.month}월 {d.day}일부터" if lang == "ko" else f"since {d.day} {d.strftime('%b')}"


def _score(pain: float | None) -> str:
    return "" if pain is None else f"{pain:g}"


def offer(where: str, pain: float | None, started_on: str | None, level: str, lang: str = "en") -> str:
    """What would be kept, what it is used for, and how to undo it: the consent line, niggles.CONSENT_VERSION."""
    if lang == "ko":
        what = ", ".join(x for x in (where, f"10점 만점에 {_score(pain)}점" if pain is not None else "", _day(started_on, lang), LEVELS[level].ko) if x)
        return (f"지금은 이 대화에서만 {LEVELS[level].ko} 단계를 써요. 다음에도 쓰도록 저장할까요?\n- 저장할 내용: {what}. 이후 알려 주시는 통증 점수와 다음 날 아침 상태도 함께 저장해요.\n"
                "- 건강 정보라서 암호화해 보관하고, 여기와 Daash에 연결한 AI 앱에서 훈련을 조절하는 데만 써요.\n"
                f"- 언제든 Coach에게 단계를 바꿔 달라고 하거나 “{where} 삭제”라고 말해 지울 수 있어요.\n\n의학적 조언이 아니에요. 동의하면 “저장”이라고 답해 주세요. 아니면 아무것도 저장하지 않아요.")
    what = ", ".join(x for x in (where, f"{_score(pain)} out of 10" if pain is not None else "", _day(started_on, lang), LEVELS[level].name) if x)
    return (f"For now {LEVELS[level].name} is for this conversation only. Save it for next time?\n- What is kept: {what}, and the pain scores and next mornings you tell Coach about later.\n"
            "- It's health information: kept encrypted, and used only to adjust your training here and in the AI apps you connect to Daash.\n"
            f"- Change the level, or say “forget my {where}” to delete it, any time in this chat.\n\nThis isn't medical advice. Reply “save” to agree. Otherwise nothing is saved.")


def saved(where: str, level: str, lang: str = "en") -> str:
    if lang == "ko":
        return f"저장했어요: {where}, {LEVELS[level].ko}. 달린 뒤와 다음 날 아침에 느낌을 알려 주세요. 통증은 물리치료사에게 보여 주세요."
    return f"Saved: {LEVELS[level].name} for {_its(where, lang)}. Tell Coach how it feels after a run and the next morning. A physio is the person to look at it."


def changed(where: str, level: str, stopped: bool, lang: str = "en") -> str:
    if lang == "ko":
        return f"저장했어요: {where}, {LEVELS[level].ko}." + (" 하지만 멈춤은 그대로예요. 증상이 가라앉고 전문가가 볼 때까지 달리지 마세요." if stopped else "")
    return f"Saved: {LEVELS[level].name} for {_its(where, lang)}." + (" The stop still holds: no running until it has settled and a physio or doctor has looked at it." if stopped else "")


FIXED = {
    "no": {"en": "OK, nothing is saved.", "ko": "네, 아무것도 저장하지 않았어요."},
    "not_open": {"en": "Keep running isn't available yet. Choose Careful or Balanced. Until then, Daash goes with Careful.",
                 "ko": "계속 달리기는 아직 쓸 수 없어요. 조심스럽게나 균형 있게 중에서 골라 주세요. 그때까지는 조심스럽게로 진행해요."},
    "not_open_kept": {"en": "Keep running isn't available yet, so nothing changed. You can choose Careful or Balanced.",
                      "ko": "계속 달리기는 아직 쓸 수 없어서 아무것도 바꾸지 않았어요. 조심스럽게나 균형 있게 중에서 고를 수 있어요."},
    "failed": {"en": "That couldn't be saved, so nothing is kept. Try again in a minute.", "ko": "저장하지 못했어요. 잠시 후 다시 시도해 주세요."},
}


def which(records: Sequence[Mapping[str, Any]], level: str, lang: str = "en") -> str:
    where = [str(r["area"]) for r in records]
    if lang == "ko":
        return f"어느 부위인가요: {', '.join(where)}? “{where[0]} {LEVELS[level].ko}”처럼 답해 주세요."
    return f"Which one: {', '.join(where[:-1])} or {where[-1]}? Say it like “{LEVELS[level].name} for my {where[0]}”."


CHANGED_NOTE = "\n\n[App note, not the runner's words: Daash saved that level and says so above your reply. Don't say it again. Answer the rest of the message, or say in one short sentence what it means for their next run.]"


def forgotten(where: str, lang: str = "en") -> str:
    return f"삭제했어요: {where}. Daash에 저장된 기록이 없어요." if lang == "ko" else f"Deleted: Daash no longer keeps anything about {_its(where, lang)}."


def approved(lang: str = "en") -> list[str]:
    """Every fixed line above: what the guards must let through (tests, and the native app's corpus)."""
    where = "왼쪽 무릎" if lang == "ko" else "left knee"
    return [when(where, lang), question(where, ORDER, lang), question(where, ORDER[:2], lang), *(x[lang] for x in FIXED.values()), forgotten(where, lang),
            which([{"area": where}, {"area": "오른쪽 종아리" if lang == "ko" else "right calf"}], "balanced", lang),
            *(f for level in ORDER for f in (offer(where, 2, "2026-12-27", level, lang), saved(where, level, lang), changed(where, level, False, lang), changed(where, level, True, lang)))]


# -- what the model is told ---------------------------------------------------------------------------------------------------

RULE = (" Daash itself asks which level they want, what each one means, and whether to save it, in fixed words under your reply. Never ask or offer any of that yourself, "
        "and never say a level was saved or changed.")
WAIT = ("They have told you enough about their pain: don't ask it again. Daash asks its own question under your words in this reply{what}. So write one short sentence that you've got it, and "
        "one that a physio is the person to look at it. Nothing else: no question, no change to their runs, no level, no limit and no view on whether to run.")
ALSO = " Daash asks its own question about this under your words, so ask nothing yourself in this reply."
NOT_YET = "Not proposed: Daash first asks them {what}, under your words. Write one short sentence that you've got it and one that a physio is the person to look at it, and nothing about their runs."


def highest(levels: Iterable[str]) -> int:
    """The most pain any level they may choose allows: above it their answer changes nothing, so the change isn't held back for it."""
    return max(LEVELS[x].pain_max for x in levels)

