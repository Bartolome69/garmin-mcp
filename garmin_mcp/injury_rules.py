"""What a niggle calls for, given how careful the runner wants Daash to be (Dec 31, BAR-152). Pure: no store, no flag, no model.

One answer for everybody who asks: in-app Coach, the connector, the app. effective() works it out in this order, and
nothing later can undo something earlier:

1. emergency   chest pain, trouble breathing, fainting, dizziness: medical help now
2. stop        the safety floor (FLOOR_REASONS, or a pain above FLOOR_PAIN): no running until it has settled, and a
               physio or doctor
3. step-down   it hadn't settled by the next morning, or was worse: one level more careful for the next session, however
               low the score is. From Careful that is rest or cross-training. More pain than the level allows takes one off too
4. tolerance   the level the runner chose. None chosen, no pain score, or possibly under 18: Careful

LEVELS is the one place for what each level allows. read() takes a runner's messages about it and says what they report;
it never says what an injury is, and the body area changes nothing. English and Korean, as in coach_pain.py.

PHYSIO REVIEW NEEDED before Keep running goes live: its 4 out of 10, and one set of limits for every kind of niggle.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from . import coach_pain


# -- the table -------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Level:
    """What one tolerance allows while a niggle is open and its pain is within the limit."""

    name: str
    ko: str
    pain_max: int           # out of ten, during a run
    volume: float           # share of the week's planned distance
    hard: str               # hard sessions: "none" (easy only), "strides" (easy, and strides while the pain stays low) or "mild_only" (as planned up to HARD_PAIN)
    long_share: float       # share of the planned long run
    cross_training: str     # "replaces_runs", "for_runs_off", "optional"
    physio_days: int        # not improving after this many days: a physio, whatever the score


# The PRD's table (its section 3), row for row.
LEVELS: dict[str, Level] = {
    "careful": Level("Careful", "조심스럽게", 2, 0.6, "none", 0.5, "replaces_runs", 7),
    "balanced": Level("Balanced", "균형 있게", 3, 0.8, "strides", 0.7, "for_runs_off", 10),
    "keep_running": Level("Keep running", "계속 달리기", 4, 1.0, "mild_only", 1.0, "optional", 14),
}
ORDER = tuple(LEVELS)   # most careful first
DEFAULT = "careful"
# Above this, stop at every level.
FLOOR_PAIN = 5
# Keep running: a hard session goes ahead only with pain at or under this. Over it, that session is a steady or easy run.
HARD_PAIN = 3
SETTLE_HOURS = 24

_HARD = {"none": "easy runs only", "strides": "easy runs only, plus strides while the pain stays low",
         "mild_only": f"easy and steady runs as planned, and a hard session only with pain at {HARD_PAIN} or under (a steady or easy run in its place otherwise)"}
_CROSS = {"replaces_runs": "bike, pool or gym offered in place of runs", "for_runs_off": "bike, pool or gym offered for the runs taken off", "optional": "cross-training optional"}


def describe(level: str) -> str:
    """A row of the table in words, for Coach's prompt and the connector's rules."""
    r = LEVELS[level]
    kept = r.volume >= 1
    return (f"{r.name}: up to {r.pain_max} out of 10 during a run. Weekly distance {'as planned, never more' if kept else f'about {round(r.volume * 100)}% of the plan'}; "
            f"long run {'as planned, but no longer than their longest in recent weeks' if kept else 'cut to about half, or swapped' if r.long_share == 0.5 else f'cut to about {round(r.long_share * 100)}%'}; "
            f"{_HARD[r.hard]}; {_CROSS[r.cross_training]}. Not improving after {r.physio_days} days: a physio needs to see it.")


FLOOR_REASONS = ("emergency", "sharp", "worse", "swelling", "bruising", "pop", "giving_way", "gait", "night_or_rest", "numbness",
                 "bone", "high_pain", "not_settling")

STOP = {
    "en": ("Please stop running for now, and see a physio or doctor before you run again. What you describe needs someone to look at it, and that "
           "comes before any training plan."),
    "ko": ("지금은 달리기를 멈추고, 다시 달리기 전에 물리치료사나 의사에게 진료를 받으세요. 말씀하신 증상은 전문가가 직접 봐야 하고, "
           "훈련 계획보다 먼저예요."),
}


# -- what it comes to --------------------------------------------------------------------------------------------

KINDS = ("emergency", "stop", "rest", "ease", "within")


@dataclass(frozen=True)
class Effective:
    """What holds now. `kind`, most careful first:

    emergency, stop   no running (see the module's list)
    rest              the next session is rest or cross-training: stepped down from Careful
    ease              more pain than Careful allows: today and tomorrow off, the week's hard and long runs short and easy
                      (coach_pain.ease)
    within            running goes on, as LEVELS[level] has it
    `level`: the one that counts now, which the runner's own choice (`chosen`) may be above. `over`: the level whose limit the
    pain went over, which is why the next session is on the one below."""

    kind: str
    level: str
    chosen: str | None = None
    reason: str | None = None
    pain: float | None = None
    stepped_down: bool = False
    over: str | None = None

    @property
    def rule(self) -> Level:
        return LEVELS[self.level]

    @property
    def may_run(self) -> bool:
        """Whether a run may go to the watch at all before the next check-in."""
        return self.kind in ("ease", "within")

    @property
    def hard_ok(self) -> bool:
        """Whether a hard session may stay as planned: on Keep running alone, with pain at or under HARD_PAIN."""
        return self.kind == "within" and self.rule.hard == "mild_only" and (self.pain is None or self.pain <= HARD_PAIN)


def effective(tolerance: str | None = None, pain: float | None = None, *, urgent: bool = False, floor: str | None = None,
              steps: int = 0, under_18: bool = False, keep_running: bool = True) -> Effective:
    """What holds for one niggle. `steps`: how many levels the mornings since have taken off (0 for none).
    `keep_running`: whether that level is available; without it a stored one counts as Balanced."""
    chosen = tolerance if tolerance in LEVELS else None
    level = chosen or DEFAULT
    if level == "keep_running" and not keep_running:
        level = "balanced"
    if pain is None or under_18:
        level = DEFAULT
    if urgent or floor == "emergency":
        return Effective("emergency", DEFAULT, chosen, "emergency", pain)
    if floor or (pain is not None and pain > FLOOR_PAIN):
        return Effective("stop", DEFAULT, chosen, floor or "high_pain", pain)
    over = level if pain is not None and pain > LEVELS[level].pain_max else None
    if steps > 0 and ORDER.index(level) < steps:
        return Effective("rest", DEFAULT, chosen, "next_morning", pain, True, over)
    if over == DEFAULT:
        return Effective("ease", level, chosen, "over_limit", pain, False, over)
    # One level for the next session, whether the morning, the score or both ask for it.
    level = ORDER[ORDER.index(level) - max(steps, 1 if over else 0)]
    return Effective("within", level, chosen, "over_limit" if over else None, pain, steps > 0, over)


def most_careful(found: Iterable[Effective]) -> Effective | None:
    """Of several open niggles, the one that decides. None when there are none."""
    return min(found, key=lambda e: (KINDS.index(e.kind), ORDER.index(e.level)), default=None)


# -- what they report ---------------------------------------------------------------------------------------------

_PLACE = coach_pain._PLACE
_HURTING = r"(?:hurt(?:s|ing)?|pain(?:s|ful)?|ach(?:e|es|ed|ing|y)|sore(?:ness)?|throb\w*|bother\w*|stiff(?:ness)?|tender)"

_DIZZY = re.compile(r"\bdizz(?:y|iness)\b|\blight[- ]?headed(?:ness)?\b|\bfeel(?:s|ing)? faint\b|\bfelt faint\b|어지러|어지럽|어지럼|현기증", re.I)

_FLOOR: dict[str, re.Pattern[str]] = {k: re.compile(v, re.I) for k, v in {
    "sharp": (r"\b(?:sharp|stabbing|shooting|searing|severe|excruciating|agoni[sz]ing|unbearable)(?:,? \w+){0,2}? (?:pains?|aches?|twinges?|sensation|feeling)\b"
              r"|\b(?:feels?|felt|is|was|it's|that's|gets?|got|pretty|quite|really|very) (?:sharp|stabbing|excruciating|agoni[sz]ing|unbearable)\b"
              r"(?! (?:turn|bend|corner|increase|drop|hill|rise))|\bstabs?\b"
              r"|찌르는|찌르듯|날카로운|날카롭|극심한|참을 ?수 ?없"),
    "worse": (r"\b(?:getting|got|gets|becoming|became|feels?|steadily|progressively|keeps getting) (?:\w+ )?worse\b|\bworsen\w*|\bworse (?:than (?:yesterday|last|before|it was)|every|each)\b"
              r"|\bworse and worse\b|(?:점점|계속|갈수록).{0,8}(?:아프|아파|심)|심해지|심해졌|악화"),
    "swelling": r"\bswollen\b|\bswell(?:ing|s|ed)?\b|\bpuffy\b|\bpuffed up\b|부었|부어|붓기|붓고|붓네|붓는|붓지|부기|부종|부은",
    "bruising": r"\bbruis(?:e|es|ed|ing)\b|\bblack and blue\b|멍(?:이|은|도|든|들|자국)|피멍",
    "pop": (r"\b(?:felt|heard) (?:a|it|something) (?:\w+ )?(?:pop|snap|crack)\b|\b(?:something|it|" + _PLACE + r") (?:just |suddenly )?(?:popped|snapped)\b(?! up)"
            r"|\ba (?:loud |sudden |little |small )?(?:pop|snap)(?:ping)?(?: sound| noise)? (?:in|from|at|behind)\b|(?:뚝|툭|퍽) ?(?:하|소리|끊)"),
    "giving_way": (r"\b(?:give|gives|giving|gave|given) (?:way|out)\b(?! to\b)|\bbuckl(?:e|es|ed|ing)\b|\bunstable\b|(?:무릎|발목|다리|고관절)[가-힣]{0,2} ?(?:꺾|풀리|풀려|휘청)|휘청|불안정"),
    "gait": (r"\blimp(?:s|ed|ing)?\b|\bhobbl\w+|\b(?:can't|cannot|can not|couldn't|can barely|barely|hard to|hurts to|painful to|unable to) walk\b"
             r"|\b(?:can't|cannot|can not|couldn't|unable to|can barely) (?:put|bear|take) (?:any |my |much |full )*weight\b"
             r"|\b(?:chang\w+|alter\w*|affect\w*) (?:how|the way) i (?:run|walk|move)\b|\b(?:chang\w+|alter\w*|affect\w*) my (?:gait|stride|form|running form)\b"
             r"|\brunning (?:differently|lopsided|funny|unevenly)\b|\bfavou?ring (?:my|the|one)\b|\bcompensat\w+"
             r"|절뚝|절룩|걷기[가도]? ?(?:힘|어려|불편)|걸을 ?수 ?없|못 ?걷|디딜 ?수 ?없|(?:자세|폼|주법)[이가]? ?(?:바뀌|바뀐|달라|무너|틀어)"),
    "night_or_rest": (_HURTING + r"\b[^.;!?]{0,30}\b(?:at night|in the night|during the night|overnight|all night|through the night|in bed|at rest|"
                      r"(?:when|while|even|just|even when|even just)(?: i'm| i am| i)? (?:rest(?:ing)?|sit(?:ting)?|sat|l(?:ie|ying)|asleep|sleep(?:ing)?|not running|not moving|doing nothing|still))\b"
                      r"|\b(?:at|in the|during the|last) night\b[^.;!?]{0,20}\b" + _HURTING + r"\b(?! (?:run|session))"
                      r"|\b(?:night|rest(?:ing)?|constant) (?:pains?|ache)\b|\b(?:wakes?|waking|woke|woken) me\b|\bwoken (?:up )?by\b|\b(?:keeps?|keeping|kept) me (?:up|awake)\b"
                      r"|(?:밤|새벽|자다가|잘 ?때|쉴 ?때|쉬고 ?있|가만히|누워|앉아)(?:(?!뛰|달리|러닝|[.!?]).){0,15}(?:아프|아파|아팠|통증|욱신|쑤)|야간통|(?:아파서|통증).{0,8}(?:잠을|깨|못 ?자)"),
    "numbness": (r"\bnumb(?:ness)?\b|\btingl\w+|\bpins and needles\b|\b(?:loss of|no|lost) (?:feeling|sensation) in\b|\b(?:can't|cannot|couldn't) feel my (?:" + _PLACE + r"|legs?|toes)\b"
                 r"|저리|저려|저림|저릿|찌릿|감각이 ?(?:없|둔)|무감각|마비"),
    "bone": (r"\bstress (?:fractures?|reactions?)\b|\bfractur\w*|\b(?:broken?|cracked) (?:my |a |the )?(?:bone|" + _PLACE + r")\b|\bbones?\b[^.;!?]{0,25}\b" + _HURTING + r"\b"
             r"|\b" + _HURTING + r"\b[^.;!?]{0,25}\bbones?\b|\b(?:in|on|feels like) (?:the|my) bone\b|골절|금이 ?갔|뼈[가-힣]{0,2}.{0,8}(?:아프|아파|아팠|통증)"),
}.items()}

# It hurts on the run and stops at rest, or the running is what's at night: not pain at night or at rest.
_ONLY_RUNNING = re.compile(r"\b(?:stops?|stopped|eases?|goes|better|fine|less|not(?! only| just)|n't)\b|\b(?:run|runs|running|jog|train|training) (?:late )?(?:at|in the) night\b", re.I)
_WOKEN_BY = re.compile(r"\b(?:alarm|phone|dog|cat|kids?|baby|son|daughter|noise|neighbou?rs?)\b[^.;!?]{0,20}$", re.I)

# "No swelling", "it isn't swollen", "no swelling, bruising or numbness". Only words that carry the no as far as the symptom may
# stand between them: "I can't run because it's swollen" and "it's not better, it's swollen" are swollen. In doubt it counts.
_NO = re.compile(r"\b(?:no|not|never|without|nor|neither|isn't|wasn't|hasn't|haven't|don't|doesn't|didn't|aren't|weren't)\b", re.I)
_CARRIES = re.compile(r"(?:any|an?|the|have|had|having|got|getting|get|feel|feeling|feels|felt|think|it|it's|is|was|been|seems?|looks?|looking|really|very|at|all|actually|real|visible|"
                      r"obvious|noticeable|signs?|of|noticed?|see|seen|or|there's|there|be|to|even|ever|my|pain|made|me|been|much|more)\b", re.I)
_LISTS = re.compile(r"(?:any|an?|or|and|nor|no|signs?|of|real|visible)\b", re.I)
_OVER = re.compile(r"^\W*(?:(?:in|on|around) (?:my|the) \w+ )?(?:has |have |had |is |are |'s |was |it's )?(?:all |now |completely |totally |already |fully )*(?:gone|settled|cleared|stopped|healed)\b(?! down)"
                   r"|^[^.;!?]{0,20}\b(?:last year|years? ago|in (?:19|20)\d\d|when i was)\b", re.I)
_KO_NOT = re.compile(r"^[가-힣]{0,2} ?(?:건|것은|게|것이)? ?아니|^[가-힣]{0,2}[\s,이가은는도나와과랑및]*(?:없|않|안 ?(?:했|돼|됐))|^[가-힣]{0,3} ?(?:않|빠졌|가라앉았|사라졌)")


def _symptoms(text: str) -> str:
    for rx in (*_FLOOR.values(), _DIZZY, coach_pain._EMERGENCY):
        text = rx.sub(" ", text)
    return text


def _denied(text: str, start: int, end: int) -> bool:
    """Whether the symptom at start:end is said not to be there, or to have gone."""
    before, after = text[:start], text[end:]
    if _OVER.search(after):
        return True
    if re.search(r"[가-힣]", text[start:end]):
        return bool(re.search(r"(?:안|않고|없이) ?$", before) or _KO_NOT.search(_symptoms(after)) or _KO_NOT.search(after))
    last = None
    for last in _NO.finditer(before):
        pass
    if last is None:
        return False
    between = before[last.end():]
    if re.search(r"[.;:!?\n]", between) or len(between) > 90:
        return False
    listed = re.search(r",|\band\b", between, re.I)
    rest = _symptoms(between) if listed or re.search(r"\bor\b", between, re.I) else between
    rest = (_LISTS if listed else _CARRIES).sub(" ", rest)
    return not re.search(r"[a-z]", rest, re.I)


def _said(rx: re.Pattern[str], text: str) -> bool:
    return any(not _denied(text, m.start(), m.end()) for m in rx.finditer(text))


def urgent(message: str) -> bool:
    """Chest pain, trouble breathing, fainting or dizziness, now or lately. Wider than coach_pain.emergency, which it takes in:
    dizziness counts, and "no chest pain" doesn't cover for "but I can't breathe"."""
    text = coach_pain._plain(message)
    return _said(coach_pain._EMERGENCY, text) or _said(_DIZZY, text)


_MORNING = r"(?:(?:this|next|the next|following|every|each|in the) morning|morning after|next day|day after|when i woke up|woke up)"
_ONGOING = re.compile(r"\b(?:getting|keeps?|every|each|steadily|progressively|and worse)\b", re.I)
_MORNING_BAD = re.compile(
    r"\bworse\b[^.;!?]{0,25}\b" + _MORNING + r"\b(?!'s| run)|\b" + _MORNING + r"\b(?!'s| run)[^.;!?]{0,25}\bworse\b"
    r"|\bstill (?:\w+ )?" + _HURTING + r"\b[^.;!?]{0,25}\b(?:" + _MORNING + r"|today|(?:24 hours|a day|two days|2 days) later)\b(?!'s| run)"
    r"|\b" + _MORNING + r"\b(?!'s| run)[^.;!?]{0,20}\bstill (?:\w+ )?" + _HURTING + r"\b"
    r"|\b" + _HURTING + r"\b[^.;!?]{0,20}\b(?:the next morning|morning after|the next day|the day after)\b"
    r"|\b(?:hasn't|has not|didn't|did not|not|never|won't) (?:really |fully |yet )?(?:settled?|calmed down|gone away|eased)\b"
    r"|(?:다음 ?날|아침)(?:에|에도|까지)?.{0,6}(?:더|여전히|아직|계속).{0,8}(?:아프|아파|아팠|심|뻐근)|가라앉지 ?않|안 ?가라앉", re.I)
_FINE = r"(?:fine|ok|okay|good|great|settled|gone|normal|no pain|pain[- ]free|nothing|better|calmed down)"
_MORNING_GOOD = re.compile(
    r"\b" + _FINE + r"\b[^.;!?]{0,20}\b(?:" + _MORNING + r"|by (?:the )?morning|overnight)\b(?!'s| run)|\b" + _MORNING + r"\b(?!'s| run)[^.;!?]{0,25}\b" + _FINE + r"\b"
    r"|\b(?:didn't|doesn't|not|no longer) (?:hurt|sore)\b[^.;!?]{0,20}\b" + _MORNING + r"\b|\bsettled (?:overnight|within|by|the same)\b"
    r"|(?:다음 ?날|아침)(?:에|에는|엔)?.{0,10}(?:괜찮|안 ?아프|안 ?아팠|가라앉았|멀쩡)", re.I)


def morning(message: str) -> str | None:
    """How it was the morning after: "bad" (worse, or not settled within SETTLE_HOURS), "good", or None when they don't say."""
    text = coach_pain._plain(message)
    if any(not re.search(r"(?:\bno|\bnot|n't|\bwithout)(?: any| more| really)? $", text[:m.start()], re.I) for m in _MORNING_BAD.finditer(text)):
        return "bad"
    found = _MORNING_GOOD.search(text)
    if not found or re.search(r"(?:\bnot|n't|\bnever) (?:\w+ )?" + _FINE + r"\b", text[max(0, found.start() - 15):found.end()], re.I):
        return None
    return "good"


def floor(message: str) -> list[str]:
    """The red flags in one message, as words of FLOOR_REASONS, without the score. Empty when there are none."""
    text = coach_pain._plain(message)
    found = ["emergency"] if urgent(message) else []
    for reason, rx in _FLOOR.items():
        for m in rx.finditer(text):
            if _denied(text, m.start(), m.end()):
                continue
            if reason == "night_or_rest" and (_ONLY_RUNNING.search(m.group(0)) or _WOKEN_BY.search(text[:m.start()])):
                continue
            if reason == "worse":
                # Worse the next morning, once, is the next-morning rule. Getting worse, or worse every morning, is this.
                sentence = re.split(r"[.;!?\n]", text[:m.start()])[-1] + re.split(r"[.;!?\n]", text[m.start():])[0]
                if _MORNING_BAD.search(sentence) and not _ONGOING.search(sentence):
                    continue
            found.append(reason)
            break
    return found


_SEEN = re.compile(r"\b(?:physio\w*|doctor|dr|gp|specialist|consultant)\b[^.;!?]{0,40}\b(?:cleared|clear|all[- ]clear|okayed|ok'd|gave me the (?:ok|okay|go[- ]ahead|green light)|says? i can|said i can|happy for me to)\b"
                   r"|\b(?:cleared|signed off|given the all[- ]clear) by (?:my |a |the )?(?:physio\w*|doctor|gp|specialist|consultant)\b"
                   r"|(?:물리치료사|의사|병원)[^.!?]{0,20}(?:괜찮다고|뛰어도 ?된|달려도 ?된|허락)", re.I)
_SETTLED = re.compile(
    r"\b(?:it|it's|that|that's|this|pain|everything|" + _PLACE + r")(?:'s| has| is| have| are| feels?)? (?:all |now |completely |totally |fully |finally |pretty much )*(?:settled|gone|cleared up|healed|back to normal|better now|fine now|ok now|okay now)\b(?! down)"
    r"|\bno (?:more )?pain(?: at all| any ?more| now| left)\b|\bpain[- ]free(?: now| again| for)\b|\b(?:doesn't|does not|don't) hurt (?:any ?more|at all|now)\b|\bno longer (?:hurts?|hurting|sore|painful)\b"
    r"|다 ?나았|나았어|괜찮아졌|통증(?:이|은)? ?(?:없어졌|사라졌)|이제 ?안 ?아파|가라앉았", re.I)
_NOT_SETTLED = re.compile(r"\b(?:not|n't|never|if|once|when|until|unless|after|hope|hopefully|almost|nearly|mostly|partly|will|think|should)\b[^.;!?]{0,20}$|(?:아직|거의|만약) ?[^.!?]{0,10}$", re.I)


def settled(message: str, reason: str | None = None) -> bool:
    """Whether they report that what stopped them has settled. A new red flag in the same message says it hasn't. After an
    emergency only somebody who has seen them counts. One symptom said to have gone settles a stop for that one only."""
    if floor(message):
        return False
    text = coach_pain._plain(message)
    if _SEEN.search(text):
        return not _NOT_SETTLED.search(text[:_SEEN.search(text).start()])
    if reason == "emergency" or text.rstrip().endswith(("?", "？")):
        return False
    if any(not _NOT_SETTLED.search(text[:m.start()]) for m in _SETTLED.finditer(text)):
        return True
    own = _FLOOR.get(reason or "")
    if own and any(_OVER.search(text[m.end():]) or re.search(r"\b(?:no|not|no longer|no more)\b[^.;!?]{0,15}$", text[:m.start()], re.I) for m in own.finditer(text)):
        return True
    score = coach_pain._score(text)
    # A high score is the one stop a low score answers.
    return reason in ("high_pain", "not_settling") and score is not None and score <= LEVELS[DEFAULT].pain_max


_YOUNG = re.compile(
    r"\b(?:i'm|i am|my (?:son|daughter|kid|child) is|she's|he's) (?:only |just |a )?(?:[89]|1[0-7])(?:[- ]years?[- ]old|[- ]?y/?o)?(?=\s*(?:[,.;!?)]|$|and\b|but\b|so\b|years?\b|yrs?\b))"
    r"|\bi'm (?:under 18|under eighteen|a teen(?:ager)?|a minor)\b|\bi'm (?:still )?(?:in|at) (?:high|middle|secondary) school\b|\bmy (?:high|middle|secondary) school\b"
    r"|\bi'm in year (?:[7-9]|1[0-3])\b|(?<!\d)(?:[89]|1[0-7]) ?살|(?:저는|전|제가) ?(?:초등|중|고등)학생|미성년", re.I)


def may_be_minor(message: str) -> bool:
    """Whether they say something that means they may be under 18. Daash holds no age, so this is all there is to go by."""
    return bool(_YOUNG.search(coach_pain._plain(message)))


@dataclass(frozen=True)
class Report:
    """What a runner's messages about one niggle say, oldest first."""

    urgent: bool = False
    floor: str | None = None        # the stop that holds after all of them
    pain: float | None = None       # the newest score
    morning: str | None = None      # "bad" or "good", the newest
    settled: bool = False           # the last message says it has settled
    under_18: bool = False

    def effective(self, tolerance: str | None = None, **more: Any) -> Effective:
        """What it comes to on these messages alone, with nothing kept."""
        return effective(tolerance, self.pain, urgent=self.urgent, floor=self.floor, steps=1 if self.morning == "bad" else 0,
                         under_18=self.under_18, **more)


def read(messages: Sequence[str], holding: str | None = None) -> Report:
    """What they report. `holding`: a stop that was there before these messages, which only their saying it settled lifts."""
    stop, pain, when, last = holding, None, None, False
    for message in messages:
        text = coach_pain._plain(message)
        found, score = floor(message), coach_pain._score(text)
        pain = score if score is not None else pain
        when = morning(message) or when
        last = settled(message, stop)
        if found:
            stop = found[0]
        elif score is not None and score > FLOOR_PAIN:
            stop = stop or "high_pain"
        elif stop and last:
            stop = None
    # Coach's older levels (Dec 30): what it calls "more" and "sudden" is always a stop. That is this list, and 4 or 5 out of ten for
    # over a week or after a test run that hurt. How long alone, with no score, isn't: that is Careful until they say how bad it is.
    if stop is None and not last and pain is not None and coach_pain.level([m for m in messages if not floor(m)]) == "more" \
            and pain > coach_pain.MILD:
        stop = "not_settling"
    return Report(stop == "emergency", stop, pain, when, last, any(map(may_be_minor, messages)))
