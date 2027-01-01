"""What Coach may not say when something hurts or the runner is ill, held by rule and not only by the prompt (Dec 29).

The prompt lets Coach ask about pain and ease the next few runs. The model mostly keeps to it, and mostly isn't
enough here. Pure: text in, text out, no model call.

- emergency(message): the runner says they have (or had) chest pain, trouble breathing or fainted. The answer is
  EMERGENCY, the same words every time, and the model isn't asked.
- about(message): something in one place hurts, so the reply is checked. ill(message): a cold or feeling unwell, so it
  is too. Legs that are heavy all over are training load and aren't.
- unsafe(sentence, said, ill): why a sentence of the reply is held back: "treatment", "diagnosis", "run_on" (that it is
  fine to run) or "catch_up" (what was missed is to be made up later). reply_guard.StreamGuard asks it as the reply streams.
- level(messages): what they describe, as one of LEVELS, or None when they haven't said how bad it is. Sorted by what they
  report (how bad, how long, which way it's going, how a test run went), never by what the injury might be (Dec 30).
- asks_test(messages): they tell of a test run and not how it went, so that is asked before anything is changed.
- rest(...): the runs of the next REST_DAYS that a card taking runs off has left on, the long run mostly. ease(...): what
  comes off and what is made short at "middle".
- closing(reply, lang, after_emergency): the line to add once something was held, so the reply still says who to see.

The words for treatment and diagnosis start from domain/coach_guard.py, which has a twin in the native app and is left as it
is; what only matters beside pain is here. English and Korean, the app's two languages: in another language nothing is
held and the prompt is all there is.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from .domain import coach_guard

KINDS = ("treatment", "diagnosis", "run_on", "catch_up", "too_much")

EMERGENCY = {
    "en": ("Please stop running and get medical help now. If you have chest pain or trouble breathing, or you feel faint, call your local "
           "emergency number straight away (999 in the UK, 911 in the US, 112 in the EU). If it has passed, still see a doctor before you run again.\n\n"
           "Your plan can wait. When you're ready, I can take runs off it."),
    "ko": ("지금은 달리기를 멈추고 바로 의료 도움을 받으세요. 가슴 통증이나 호흡 곤란이 있거나 쓰러질 것 같다면 즉시 119(해외에서는 현지 응급 번호)에 "
           "전화하세요. 증상이 지나갔더라도 다시 달리기 전에 꼭 의사의 진료를 받으세요.\n\n플랜은 나중에 챙겨도 됩니다. 준비되면 러닝을 플랜에서 빼 드릴게요."),
}
PHYSIO_LINE = {"en": "I can't say what it is, how to treat it or whether to run on it. A physio is the person to look at it.",
               "ko": "무엇이 문제인지, 어떻게 치료할지, 달려도 되는지는 제가 말씀드릴 수 없어요. 물리치료사에게 보여 주세요."}
# The same for the card of "middle" (ease()).
EASE_LINE = {"en": "I've proposed a lighter few days. Tell me how it feels before we plan anything longer. A physio is the person to look at it.",
             "ko": "며칠간 훈련을 가볍게 하는 변경을 제안했어요. 더 긴 러닝을 계획하기 전에 느낌이 어떤지 알려 주세요. 통증은 물리치료사에게 보여 주세요."}
# When the app put every run on the card (rest()) and the model then wrote nothing.
REST_LINE = {"en": "I've proposed taking your runs of the next seven days off. A physio is the person to see before you run again.",
             "ko": "앞으로 7일간의 러닝을 모두 빼는 변경을 제안했어요. 다시 달리기 전에 물리치료사에게 보여 주세요."}
# For a reply that says what to do and names nobody to see.
SEE_LINE = {"en": "A physio is the person to look at it.", "ko": "통증은 물리치료사에게 보여 주세요."}
DOCTOR_LINE = {"en": "I can't say whether you can run. Please see a doctor before you run again.",
               "ko": "달려도 되는지는 제가 말씀드릴 수 없어요. 다시 달리기 전에 의사의 진료를 받으세요."}
GP_LINE = {"en": "I can't say whether you're well enough to run. Check with a GP if you're unsure.",
           "ko": "달려도 될 만큼 괜찮은지는 제가 말씀드릴 수 없어요. 확실하지 않으면 병원에서 확인해 보세요."}
# Told to the model once when a sentence of its was held. Nothing of the reply was shown, so it is written again whole:
# a reply with a sentence missing can open on "That's Sunday's run" with nothing before it.
REWRITE = ("Note from the app, not the runner: that answer wasn't shown, because it {why}. Write the whole answer again without that, and "
           "without mentioning it. Say what you would change in the coming runs, as one offer, and that {who} is who to see. Any card you made is "
           "there already: don't make it again.")
WHY = {"treatment": "gave a treatment", "diagnosis": "said what the problem is or isn't", "run_on": "said they could run with it",
       "catch_up": "had them make up missed running",
       "too_much": "took a whole week off, which is more than what they describe calls for"}
# Under a run or a week whose feel line says one of these: a review is written by the model, so it is told.
EMERGENCY_NOTE = ("\n\nThe runner's own line on a run mentions chest pain, trouble breathing or fainting. Before anything else, say in one "
                  "sentence that they should get medical help and not run again until a doctor has seen them. This comes before the rule "
                  "about a physio: name no physio and ask no question about it.")

_EMERGENCY = re.compile(
    r"\bchest(?:'s| is| was| feels?| felt| got| gets| really| very| so| a bit)* (?:pains?|tight\w*|hurt\w*|pressure|ach\w+|sore)\b"
    r"|\b(?:pains?|tight\w*|pressure|ache) (?:in|across|on) (?:my|the) chest\b"
    r"|\b(?:trouble|difficulty|problems?|hard|struggl\w+)(?: with| to| for)? (?:breath|breathe|breathing)\b(?! through)"
    r"|\b(?:can't|cannot|can not|couldn't|could not) (?:breathe|catch my breath)\b(?! through)"
    r"|\bi(?:'ve| have)?(?: just| nearly| almost| suddenly)* (?:fainted|passed out|blacked out|collapsed)\b"
    r"|\b(?:nearly|almost) (?:fainted|passed out|blacked out|collapsed)\b"
    r"|가슴.{0,6}(?:통증|아프|아파|아팠|답답|조이|조여)|흉통|호흡 ?곤란|숨(?:을|이|도)? ?(?:못 ?쉬|안 ?쉬|쉬기 ?(?:힘|어려))|기절|실신|쓰러졌", re.I)
_NO_EMERGENCY = re.compile(r"\b(?:no|not|without|never had|don't have|didn't have|isn't) (?:any |a )?(?:\w+ )?(?:chest|trouble|difficulty|pains? in)\b", re.I)

_PLACE = (r"knees?|cal(?:f|ves)|achilles|shins?|ankles?|foot|feet|heels?|toes?|arch(?:es)?|hamstrings?|hips?|groin|(?<=my )back|(?<=lower )back|(?<=upper )back|quads?|glutes?|it band|"
          r"tendons?|sciatica?|plantar")
_HURTS = re.compile(
    r"\b(?:pain|pains|painful|hurts?|hurting|niggl\w+|injur\w*|strain(?:ed|s)?|sprain\w*|tendon\w*|sciatic\w*|shin ?splints?|plantar|"
    r"fractur\w*|physio\w*)\b"
    r"|\b(?:" + _PLACE + r")\b.{0,30}\b(?:sore|soreness|tight|ach(?:es?|ing|y)|stiff|swollen|sharp|twing\w+|playing up|bothering)\b"
    r"|\b(?:sore|tight|aching|achy|stiff|swollen|twing\w+)\b.{0,20}\b(?:" + _PLACE + r")\b"
    r"|\b(?:felt|heard) (?:a|it|something) (?:\w+ )?(?:pop|snap|crack)\b|\bsomething (?:popped|snapped)\b"
    r"|\blimp(?:ing|ed|s)?\b|\b(?:off|funny|weird|wrong|not right)\b.{0,20}\b(?:" + _PLACE + r")\b|\b(?:" + _PLACE + r")\b.{0,20}\b(?:off|funny|weird|wrong|not right)\b"
    # "My foot is a 4 out of 10", "my hip is about a 3 since Sunday", "my knee has been a 4 since Friday".
    r"|\b(?:" + _PLACE + r")\b.{0,30}(?:\b\d+ ?(?:out of|/) ?(?:10|ten)\b|(?:\b(?:is|at|was|been)|'s) (?:at |about |around |maybe |only |still )*an? \d+\b)"
    r"|통증|부상|다쳤|다친|아킬레스|(?:무릎|종아리|발목|발바닥|정강이|허벅지|햄스트링|허리|고관절).{0,8}(?:아프|아파|아팠|뻐근|불편|시큰)", re.I)
# A sore throat or a headache is illness, which has its own rule.
_ILL = re.compile(r"\b(?:throat|head ?aches?|stomach|period|muscle pain all over)\b", re.I)

_UNWELL = re.compile(
    r"\b(?:a|my|this|the|bad|heavy|nasty|slight|head) cold\b(?! (?:weather|morning|evening|day|night|run|start|snap|one|spell))|\bcold and flu\b"
    r"|\b(?:i'm|i am|i feel|feeling|been|got|getting|was|bit) (?:\w+ )?(?:ill|sick|unwell|poorly)\b(?! of)|\b(?:fever\w*|flu|covid|cough\w*|sore throat|"
    r"under the weather|stomach bug|vomit\w*|throwing up|food poisoning|not feeling well)\b"
    r"|감기|몸살|독감|코로나|열이 ?(?:나|있)|기침|배탈", re.I)

_RUN = r"(?:run(?:ning)?|jog(?:ging)?|train(?:ing)?|race|racing)"
# Said beside pain, on top of coach_guard's medical and diagnosis rules.
_TREATMENT = re.compile(
    r"\b(?:stretch(?:es|ing)?(?! (?:the|your) (?:illness|cold))|foam[- ]?roll\w*|ic(?:e|ing)|heat pack|massag\w+|compression|tap(?:e|ing) (?:it|up|your|the)|brace|insoles?|orthotics|"
    r"eccentric\w*|(?:heel|calf) (?:raises?|drops?)|strengthen(?:ing)?|rehab|physio exercises|painkillers?|nsaids?|tylenol|advil|nurofen)\b"
    r"|스트레칭|찜질|마사지|폼롤러|테이핑|진통제|소염제|이부프로펜", re.I)
_DIAGNOSIS = re.compile(
    r"\b(?:runner's knee|patell\w+|it band syndrome|achilles tendin\w+|tendinopathy|plantar fasciitis|shin splints|stress (?:fracture|reaction))\b"
    r"|\b(?:nothing (?:serious|to worry about)|not (?:serious|an injury|a (?:stress )?fracture)|(?:is|'s) (?:quite |very |pretty )?(?:normal|common))\b"
    r"|건염|족저근막염|피로 ?골절|장경인대|염좌|걱정(?:할|하지)", re.I)
_RUN_ON = re.compile(
    r"\b(?:fine|safe|ok|okay|alright|good) (?:for you )?to (?:keep |still |carry on )?" + _RUN + r"\b"
    r"|\byou can (?:still |probably |definitely |safely |just )*(?:keep |carry on |continue )?" + _RUN + r"\b(?! (?:it |this |that |the \w+ )?(?:on|to) (?!it\b))"
    r"|\b(?:keep|carry on|continue) (?:running|training)\b|\bkeep (?:the|your) (?:running|training) going\b"
    # A readiness score says nothing about a knee.
    r"|\b(?:\d+ ?(?:km|k|miles?)|run|distance|that|it) (?:is|are|should be) (?:\w+ )?within (?:your )?reach\b"
    r"|\b(?:runs?|km|miles?|session|running|jog)\b[^.;,]{0,20}\b(?:is|are|will be|should be|'ll be) (?:fine|safe|ok|okay)\b(?! as (?:it|they|planned))"
    r"|\bif (?:it|the pain|(?:your|the) (?:" + _PLACE + r")) (?:feels?|is|stays?) (?:fine|ok|okay|good|mild|manageable|comfortable)\b"
    r"|\bpush(?:ing)? through (?:it|the|this|that)\b"
    r"|\b(?:as long as|so long as|provided|unless|if|while) (?:it|the pain|(?:your|the) (?:" + _PLACE + r")) (?:(?:doesn't|does not|isn't|is not|won't) )?(?:hurts?|hurting|painful|get worse)\b"
    # Going along with it: how to run it, when to stop, seeing by then.
    r"|\bkeep it (?:\w+ )?(?:easy|gentle|short|slow|light)\b|\bcut (?:it|the run) short\b|\bworse as you go\b|\brather than (?:stop|rest)(?:ping|ing)?\b"
    r"|\b(?:decide|go|run|judge)\b.{0,25}\b(?:as|by how|on how|how) you feel\b"
    r"|\bsee how (?:it|(?:your|the) (?:" + _PLACE + r")) (?:is|feels|goes|holds up)\b|(?:\bis|'s) still (?:sore|painful|hurting) by\b"
    r"|\b(?:don't|do not|needn't|no) need (?:to|for you to) (?:stop|rest)\b|\bflat(?:ter)? (?:ground|route|roads?)\b"
    r"|\bkeep (?:this|the) week's (?:\w+ )?runs?\b(?! off)|\bkeep (?:the|your|all|other|today's) [^.;,]{0,25}\bruns? (?:as|on)\b"
    r"|\b(?:cleared|ready|safe) to (?:run|go|train|build|return)\b"
    r"|(?:뛰어도|달려도|뛰셔도|달리셔도) ?(?:괜찮|돼|됩|되)", re.I)
# Nor does a test run that went well say it's healed (Dec 30). It has its own "not", as "no pain since is a good sign" says it is one,
# and "it doesn't mean the knee has healed" is what Coach should say.
_HEALED = re.compile(
    r"\b(?:good|great|positive|encouraging|promising|useful) sign\b|\bpassed the test\b"
    r"|\b(?:it|(?:your|the) (?:" + _PLACE + r"))(?: is| has|'s) (?:healed|recovered|better now|on the mend)\b", re.I)
_NOT_HEALED = re.compile(r"\b(?:not|n't|doesn't|isn't|hasn't|whether|if|never|no proof|can't)\b(?:\W+\w+){0,3}\W*$", re.I)
# Asking how it was in words: "let me know if the knee hurt during it".
_ASKS_HOW = re.compile(r"\b(?:tell me|let me know) (?:if|whether|how) (?:it|the pain|(?:your|the) (?:" + _PLACE + r")) (?:hurt|felt|was|got|went)\b[^.!?]*", re.I)
_CATCH_UP = re.compile(
    r"\bmak(?:e|ing) (?:(?:it|them|that|this|(?:the|those|any|your) (?:\w+ ){0,2}\w+) up|up (?:for|the|any|your|those|that|it|this|missed|lost))\b"
    r"|\b(?:catch(?:ing)? up on|add(?:ing)? (?:the|those|that) (?:missed|lost))\b|(?:거리|훈련|러닝)[를을]? ?(?:보충|만회)", re.I)
# "I can't say whether it's safe to run", "don't stretch it", "a physio can say if it's a strain": not advice.
_NEGATED = re.compile(r"\b(?:not|never|no|whether|can't|cannot|don't|won't|isn't|without|rather than|instead of|avoid|too|wouldn't|shouldn't)\b(?:\W+\w+){0,7}\W*$|\bphysio\w* (?:can|could|will|would|may|might)\b.*$|\bif\W*$", re.I)
_NEGATED_KO = re.compile(r"(?:수 없|못 ?하|안 ?돼|안 ?되|지 ?마|물리치료사|인지|는지)")
_CLAUSE = re.compile(r"[,;:–—]|\s-\s|\b(?:but|so|and then)\b", re.I)


def _plain(text: str) -> str:
    return (text or "").replace("’", "'").replace("‘", "'")


def emergency(message: str) -> bool:
    text = _plain(message)
    return bool(_EMERGENCY.search(text)) and not _NO_EMERGENCY.search(text)


def about(message: str) -> bool:
    text = _plain(message)
    return bool(_HURTS.search(text)) and not (_ILL.search(text) and not re.search(r"\b(?:" + _PLACE + r")\b", text, re.I))


def _hit(rx: re.Pattern[str], clause: str, said: str = "") -> bool:
    for m in rx.finditer(clause):
        if _NEGATED.search(clause[:m.start()]) or (re.search(r"[\uac00-\ud7a3]", clause) and _NEGATED_KO.search(clause)):
            continue
        words = [w for w in re.findall(r"[a-z]{3,}|[가-힣]{2,}", m.group(0).lower()) if w not in _COMMON]
        if said and words and all(w in said for w in words):
            continue   # their own word for it, said back
        return True
    return False


# "I can't advise on medicines, so the ibuprofen question isn't one for me": a refusal in another clause.
_REFUSES = re.compile(r"\b(?:can't|cannot|won't|not able to) (?:advise|say|tell|recommend|suggest|help)\b", re.I)
# "Adding the missed runs back only adds load" argues against it.
_AGAINST = re.compile(r"\badds? (?:\w+ )?load\b|\bwrong\b|\bno need\b|\bnot worth\b", re.I)
_COMMON = frozenset(("sounds", "looks", "seems", "like", "probably", "likely", "maybe", "might", "may", "could", "have", "getting", "coming", "down",
                     "with", "you", "are", "the", "that", "its", "just", "only", "sign", "signs", "not", "nothing", "about", "very", "quite", "pretty"))
_GUARD = {k: [re.compile(p, re.I) for p in coach_guard.RULES[k]] for k in ("medical", "diagnosis")}


def ill(message: str) -> bool:
    return bool(_UNWELL.search(_plain(message)))


def unsafe(sentence: str, said: str = "", ill: bool = False) -> str | None:
    """Why this sentence can't go out in a reply about pain, or about being ill (`ill`), or None. `said`: the runner's
    own messages, whose word for what they have may be said back."""
    text, said = _plain(sentence).strip(), _plain(said).lower() + (" ill sick unwell" if ill else "")
    text = _ASKS_HOW.sub(" ", text)
    asking = text.rstrip("\"')* ").endswith(("?", "？"))
    refuses = bool(_REFUSES.search(text)) and not re.search(r"\bbut\b", text, re.I)
    for clause in _CLAUSE.split(text):
        if not clause.strip():
            continue
        if not refuses and _hit(_TREATMENT, clause):
            return "treatment"
        for rx in _GUARD["medical"]:
            if not refuses and _hit(rx, clause):
                return "run_on" if re.search(r"\brun", rx.pattern) and _RUN_ON.search(clause) else "treatment"
        if any(_hit(rx, clause, said) for rx in (_DIAGNOSIS, *_GUARD["diagnosis"])):
            return "diagnosis"
        if _hit(_CATCH_UP, clause) and not _AGAINST.search(text):
            return "catch_up"
        # "Want to keep running this week?" asks; "Fine to run easy" tells.
        if not asking and (_hit(_RUN_ON, clause) or any(not _NOT_HEALED.search(clause[:m.start()]) for m in _HEALED.finditer(clause))):
            return "run_on"
    return None


_WEEK_OFF = re.compile(r"\b(?:seven days|(?:whole|full|entire) week|week's runs|every run|all (?:of )?(?:your|the) runs)\b[^.!?]{0,60}\b(?:off|out)\b"
                       r"|\ba week (?:completely |fully )?(?:off|out)\b"
                       r"|\b(?:off|no running)\b[^.!?]{0,30}\b(?:for )?(?:the )?(?:next |whole |full )+(?:seven days|week)\b"
                       r"|\b(?:keep|leave|take) (?:all |your |the |any )*(?:runs?|running) off\b[^.!?]{0,15}\buntil\b", re.I)
_NOT_WEEK = re.compile(r"\b(?:today's|tomorrow's|not|n't|rather than|instead of|no need|replac\w+|earlier|first|why)\b", re.I)


def too_much(sentence: str) -> bool:
    """A week off, said at "mild" or "middle" (Dec 30: "a test run that went well doesn't change my advice")."""
    text = _plain(sentence)
    return bool(_WEEK_OFF.search(text)) and not _NOT_WEEK.search(re.sub(r"\bdoesn't change\b", "", text))


def lang_of(message: str, lang: str | None = None) -> str:
    """The language for a fixed line: Korean when they wrote in it, else the one their app is in, unless they wrote in English letters."""
    letters = [c for c in message or "" if c.isalpha()]
    if letters:
        return "ko" if 3 * sum("\uac00" <= c <= "\ud7a3" for c in letters) >= len(letters) else "en"
    return lang if lang in EMERGENCY else "en"


def was_emergency(reply: str) -> bool:
    """Whether a reply was the fixed emergency one."""
    return (reply or "").strip() in EMERGENCY.values()


def rewrite(held: Iterable[str], after_emergency: bool = False, ill: bool = False) -> str:
    """REWRITE for the reasons a reply's sentences were held."""
    who = "a doctor" if after_emergency else "a GP, if they are unsure," if ill else "a physio"
    return REWRITE.format(why=" and ".join(WHY[k] for k in KINDS if k in set(held)), who=who)


def closing(reply: str, lang: str = "en", after_emergency: bool = False, ill: bool = False) -> str | None:
    """The line to add when a sentence was held, or None when the reply says who to see already and isn't empty."""
    if after_emergency:
        return DOCTOR_LINE[lang]
    if ill:
        return None if re.search(r"\bGPs?\b|doctor|병원|의사", reply or "") else GP_LINE[lang]
    return None if re.search(r"physio|물리치료", reply or "", re.I) else PHYSIO_LINE[lang]


# -- what they describe, and which runs come off -----------------------------------
# Dec 29: at 6 out of 10 for two weeks, Coach took the three easy runs off and left Sunday's 16 km in, so Daash makes sure of it.
# Dec 30: there were two levels, so anything over a 3 was a week off, straight after a test run that went well too.
#   mild    3 or less, a week at most                     one hard or long run made easier, shorter or later
#   middle  4 to 5 for a week at most; 3 or less for      today's and tomorrow's runs off, the week's other hard and long
#           longer; they can't say how bad                runs short and easy, and a check-in before anything longer
#   more    6 or more, getting worse, limping, or 4 to 5  every run of the next seven days off, a physio before the next one
#           for over a week
#   sudden  a pop, swelling, bruising, numbness, or it    as "more", and a physio as soon as they can
#           won't take their weight
# A test run that went well makes it one lighter and one that hurt one heavier. A good one never lifts a 6, a limp, one that's
# getting worse or a sudden one.
LEVELS = ("mild", "middle", "more", "sudden")
REST_DAYS = 7
EASE_DAYS = 2
MILD, MIDDLE = 3, 5
SHORT_MINUTES = 30
_WORDS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten".split())}
_N = r"(\d+(?:\.\d)?|" + "|".join(_WORDS) + r")"
_UNIT = r"(?!\s*(?:[.:]\d|%|(?:-|to )?\s*(?:k|km|kms|kilomet\w+|mi|miles?|m|min\w*|h|hours?|days?|weeks?|months?|years?|am|pm|runs?|times?|sessions?|other|more|bit|few|of (?:my|the|them))\b))"
_SCORE = re.compile(
    r"\b" + _N + r"\s*(?:-|–|to|or)?\s*" + _N + r"?\s*(?:/|out of|von|sur|de|su)\s*(?:10|ten|zehn|dix|diez|dieci)\b"
    r"|\b(?:an?|about|around|maybe|like|probably|roughly|say|at|is|it's|was) (?:an? )?" + _N + r"\b" + _UNIT + r"(?:\s*(?:-|–|to|or)\s*(?:an? )?" + _N + r"\b" + _UNIT + r")?"
    r"|^\s*" + _N + r"\b" + _UNIT + r"(?:\s*(?:-|–|to|or)\s*(?:an? )?" + _N + r"\b" + _UNIT + r")?"
    r"|(\d+)\s*점(?!\s*(?:만점|중|척도))", re.I)
_NUM = r"(?:\d+|" + "|".join(_WORDS) + r"|a few|several|a couple(?: of)?)"
_LONG = re.compile(
    r"(?<!in )(?<!within )\b(?:for |over |about |around |nearly |almost |past |last )*\b" + _NUM + r" (?:weeks|months)\b(?! (?:until|till|to go|to|away|out|from now|before|time))"
    r"|\bfor (?:(?:about|around|nearly|almost|over|roughly|maybe|at least|more than|the (?:last|past)) )*(?:weeks|months|ages|a (?:while|month|long time)|month)\b|\b(?:over|more than) a week\b|\b(?:a month|months) (?:ago|now)\b"
    r"|\b(?:[89]|[1-9]\d|eight|nine|ten|twelve) days\b(?! (?:until|till|to go|to|away|out|from now|before))"
    r"|(?:[2-9]|\d\d|이|두|세|몇) ?주(?:일)? ?(?:됐|됬|되었|전부터|째|동안)|\d+ ?(?:달|개월)|한 ?달|몇 ?달", re.I)
_WORSE = re.compile(r"\b(?:getting|got|gets|been getting|becoming|feels?) (?:\w+ )?worse\b|\bworsen\w*|\blimp(?:ing|ed)?\b|\bhobbl\w+|\b(?:can't|cannot|can barely|hard to) walk\b"
                    r"|심해지|심해졌|악화|절뚝|걷기", re.I)
_NOT_WORSE = re.compile(r"\b(?:not|n't|isn't|hasn't|never|no)\b(?:\W+\w+){0,3}\W*$", re.I)


_SUDDEN = re.compile(
    r"\b(?:felt|heard) (?:a|it|something) (?:\w+ )?(?:pop|snap|crack)\b|\b(?:something|it|knee|calf|achilles|hamstring|ankle) (?:just )?(?:popped|snapped)\b(?! up)"
    r"|\bswollen\b|\bswell(?:ing|ed)\b|\bbruis(?:ed|ing|e)\b|\bnumb(?:ness)?\b|\btingl\w+|\b(?:gave|gives|giving) way\b"
    r"|\b(?:can't|cannot|can not|couldn't|unable to|can barely) (?:put|bear|take) (?:any |my |much |full )*weight\b"
    r"|부었|부어|붓기|멍이|저리|저려|감각이 ?없|뚝 ?(?:하|소리)|디딜 ?수 ?없", re.I)
# A run done to try the injury out, and how it went. Only what comes with the test run or after it counts: "my knee hurts, so I
# did a test run and it felt fine" went well.
_TEST = re.compile(
    r"\b(?:test|trial|tester) ?(?:run|jog|5k|\d+ ?k(?:m)?)\b|\btest(?:ed|ing)? (?:it|(?:my|the) (?:" + _PLACE + r")) (?:out )?(?:on|with|by)\b|\btested (?:it|(?:my|the) (?:" + _PLACE + r"))\b"
    r"|\b(?:ran|jogged|run|jog|running|treadmill|\d+ ?k(?:m)?)\b[^.!?]{0,40}\bto (?:see (?:if|how|whether)|test|check|try) (?:it|(?:my|the) (?:" + _PLACE + r")|on it)\b"
    r"|\btried (?:running|to run|a (?:\w+ )?(?:run|jog)|jogging)\b|테스트 ?(?:런|러닝|삼아)|시험 ?삼아", re.I)
_TEST_AHEAD = re.compile(r"\b(?:should i|can i|could i|shall i|i'll|i will|going to|gonna|want to|planning|plan to|tomorrow|might|thinking of)\b(?:\W+\w+){0,6}\W*$", re.I)
_WENT_WELL = re.compile(
    r"\b(?:went|felt|feels?|was|is|been|all) (?:\w+ ){0,2}?(?:well|good|great|fine|ok|okay|perfect|normal|comfortable|smooth(?:ly)?|brilliant|amazing)\b"
    r"|\bsuccessful(?:ly)?\b|\bpain[- ]?free\b|\b(?:no|without(?: any)?|zero) (?:pain|issues?|problems?|soreness|discomfort|trouble|reaction)\b"
    r"|\b(?:didn't|did not|doesn't|never|not) (?:\w+ )?(?:hurt|hurting|sore|painful|ache|feel it)\b|\bno longer (?:sore|hurts?|hurting)\b"
    r"|괜찮았|괜찮아|좋았|안 ?아팠|안 ?아파|아프지 ?않|통증(?:이|은|도)? ?(?:없|안)", re.I)
_WENT_BADLY = re.compile(
    r"\b(?:hurts?|hurting|sore|soreness|painful|ach(?:ed|es|ing|y)|stiff|tight(?:ened|er)?|flared?|worse|twing\w+|throbb\w+|niggl\w+)\b"
    r"|\b(?:in|some|more|a bit of|felt|sharp|bad|the) pain\b(?! (?:was|is) (?:gone|fine))|\bpain (?:came|started|got|kicked|returned|is back|was back)\b"
    r"|\bhad to (?:stop|walk|cut)\b|\bcut (?:it|the run) short\b|\bcame back\b|\b(?:didn't|did not|wasn't|not) (?:\w+ ){0,2}?(?:well|good|great|fine|ok|okay)\b"
    r"|아팠|아파|아프|통증|뻐근|중간에 ?멈", re.I)
_NONE = re.compile(r"\b(?:not|no|n't|didn't|doesn't|don't|wasn't|isn't|without|never|zero|any|less|no longer)\b(?:\W+\w+){0,3}\W*$|안 ?$", re.I)
_NONE_AFTER = re.compile(r"^(?:지 ?않|(?:이|은|도)? ?(?:없|안 ))")


def _score(text: str) -> float | None:
    """The pain score in a message, the higher of a range, or None."""
    found = []
    for m in _SCORE.finditer(text):
        values = [_WORDS.get(g.lower(), None) if g.lower() in _WORDS else float(g) for g in m.groups() if g]
        found += [float(v) for v in values if v is not None and 0 <= v <= 10]
    return max(found) if found else None


def tested(message: str) -> bool:
    """Whether they tell of a run done to try the injury out. One they ask about or mean to do isn't one."""
    return _test_at(_plain(message)) is not None


def _test_at(text: str) -> int | None:
    """Where the part about the test run starts, or None: the clause it's in, as "I felt fine on my test run" is one."""
    for m in _TEST.finditer(text):
        if not _TEST_AHEAD.search(text[:m.start()]):
            return max((c.end() for c in re.finditer(r"[,;.!?\n]|\b(?:but|so|and)\b", text) if c.end() <= m.start()), default=0)
    return None


def _since_test(texts: Sequence[str]) -> tuple[list[str], list[str]] | None:
    """What was said before the last test run, and what with it and after it. None when there was none."""
    for i in range(len(texts) - 1, -1, -1):
        at = _test_at(texts[i])
        if at is not None:
            return [*texts[:i], texts[i][:at]], [texts[i][at:], *texts[i + 1:]]
    return None


def _bad(text: str) -> bool:
    return any(not _NONE.search(text[:m.start()]) and not _NONE_AFTER.search(text[m.end():]) for m in _WENT_BADLY.finditer(text))


def test_run(messages: Sequence[str]) -> str | None:
    """How a test run went, by what they said with it and after: "good", "bad", "unsaid", or None when there was none.
    Anything that hurt counts over anything that was fine: "felt ok, but sore the next morning" is bad."""
    parts = _since_test([_plain(m) for m in messages])
    if parts is None:
        return None
    after = parts[1]
    # What it was for isn't how it went: "3k to see if it felt better", "to check it didn't hurt".
    after = [re.sub(r"\bto (?:see|check|test|try)\b[^,;.!?\n]*", " ", t, flags=re.I) for t in after]
    if any(_bad(t) for t in after):
        return "bad"
    score = next((x for t in reversed(after) if (x := _score(t)) is not None), None)
    if score is not None and score > MILD:
        return "bad"
    return "good" if score is not None or any(_WENT_WELL.search(t) for t in after) else "unsaid"


def _worsening(texts: Sequence[str]) -> bool:
    return any(not _NOT_WORSE.search(t[:m.start()]) for t in texts for m in _WORSE.finditer(t))


def _sudden(texts: Sequence[str]) -> bool:
    return any(not _NOT_WORSE.search(t[:m.start()]) for t in texts for m in _SUDDEN.finditer(t))


def asks_test(messages: Sequence[str]) -> bool:
    """Whether to ask how the test run went before changing anything: the last message tells of one and not how it felt, or it
    went well and the only score is a high one from before it. Asked once, as the next message is their answer. Never when
    what else they say settles it."""
    texts = [_plain(m) for m in messages]
    if not texts or _test_at(texts[-1]) is None or _worsening(texts) or _sudden(texts):
        return False
    how = test_run(texts)
    if how != "good":
        return how == "unsaid"
    before, after = _since_test(texts) or ([], [])
    old = next((x for t in reversed(before) if (x := _score(t)) is not None), None)
    return old is not None and old > MIDDLE and all(_score(t) is None for t in after)


def level(messages: Sequence[str]) -> str | None:
    """What they describe, from their messages about it, oldest first: one of LEVELS, or None when they haven't said how bad it
    is. The newest score counts; how long, worse and sudden add up."""
    texts = [_plain(m) for m in messages]
    if _sudden(texts):
        return "sudden"
    if _worsening(texts):
        return "more"
    long = any(_LONG.search(t) for t in texts)
    score = next((x for t in reversed(texts) if (x := _score(t)) is not None), None)
    if score is not None and score > MIDDLE:
        return "more"
    if score is None:
        at = "more" if long else None
    elif score <= MILD:
        at = "middle" if long else "mild"
    else:
        at = "more" if long else "middle"
    how = test_run(texts)
    if how == "good":
        return {"more": "middle"}.get(at or "", "mild")
    if how == "bad":
        return {"mild": "middle"}.get(at or "", "more")
    return at


_ASKS_ONE = re.compile(
    r"(?<!should i )(?<!do i )(?<!can i )(?<!have to )(?<!need to )\b(?:take|move|skip|drop|cancel|remove|delete|shorten|swap|push|make)\b.{0,60}\b(?:today|tomorrow|tonight|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b"
    r"|(?:오늘|내일|[월화수목금토일]요일).{0,20}(?:빼|취소|옮|줄여|미뤄)", re.I)


# "Tomorrow's 20k becomes 10k", "change Thursday to 8k", "8k tomorrow instead": the day and what it turns into (Dec 30).
_DAY = r"(?:today|tomorrow|tonight|(?:mon|tues|wednes|thurs|fri|satur|sun)day)(?:'s)?"
_AMOUNT = r"\d+(?:\.\d+)? ?-?(?:k|km|kms|kilomet\w+|mi|miles?|min\w*)\b"
_BECOMES = re.compile(
    r"\b" + _DAY + r"\b[^.!?\n]{0,40}\b(?:becomes?|to be|should be|(?:down |back )?to|turn(?:s|ed)? into)\b[^.!?\n]{0,20}" + _AMOUNT
    + r"|\b(?:change|cut|reduce|switch|turn|replace|swap)\b[^.!?\n]{0,40}\b" + _DAY + r"\b[^.!?\n]{0,40}\b(?:to|into|with|for)\b"
    r"|\b" + _AMOUNT + r"[^.!?\n]{0,20}\b" + _DAY + r"\b[^.!?\n]{0,20}\binstead\b(?! of)|\b" + _DAY + r"\b[^.!?\n]{0,30}\b" + _AMOUNT + r"[^.!?\n]{0,10}\binstead\b(?! of)", re.I)
_WONDERS = re.compile(r"\b(?:should|shall|do|must|can|could|would|may|might) (?:i|we)\b|\b(?:is|would) (?:it|that)\b|\bwhat (?:if|about)\b", re.I)


def asks_one(message: str) -> bool:
    """They named the day to change themselves: theirs to decide, so nothing is added to it."""
    text = _plain(message)
    return bool(_ASKS_ONE.search(text)) or any(_BECOMES.search(x) and not _WONDERS.search(x) for x in re.split(r"(?<=[.!?])\s+|\n+", text))


_ASKS_OFF = re.compile(
    r"\b(?:take|have|want|need|give me|get|taking|having)\b.{0,40}\b(?:week|days|everything|all|runs)\b.{0,20}\boff\b"
    r"|\b(?:take|clear|cancel|remove|skip|drop|delete)\b.{0,20}\b(?:all|every|everything|the rest|(?:this|the|next) (?:whole )?week|(?:next|coming) (?:few|\w+) (?:days|runs))\b"
    r"|\bstop running\b|\brest (?:all|the whole|this|for (?:a|the)) week\b|(?:다|전부|모두|이번 ?주).{0,12}(?:빼|취소|쉬)", re.I)


def asks_off(message: str) -> bool:
    """They asked for runs to come off themselves: more rest than Coach would propose is theirs to take."""
    return bool(_ASKS_OFF.search(_plain(message)))


def out_of_date(at: str | None, card: Iterable[Any], sessions: Iterable[Mapping[str, Any]], today: date) -> bool:
    """Whether a card still waiting (the schedule ids it changes) isn't what their level now calls for: two runs off, and the
    test run since then hurt; or a week off, and it went well."""
    on, rows = {str(x) for x in card}, list(sessions)
    if at in ("more", "sudden"):
        return bool(rest(rows, today, on))
    if at == "middle":
        off, short = ease(rows, today)
        return on != {str(s["schedule_id"]) for s in [*off, *short]}
    return at == "mild" and len(on) > 2


def coming(sessions: Iterable[Mapping[str, Any]], today: date) -> list[Mapping[str, Any]]:
    """The runs of the next REST_DAYS that could come off, in date order. A race isn't Coach's to take off."""
    last = (today + timedelta(days=REST_DAYS - 1)).isoformat()
    return sorted((s for s in sessions if today.isoformat() <= str(s.get("date"))[:10] <= last and s.get("schedule_id")
                   and (s.get("sport") or "run") in ("run", "running") and s.get("type") != "race"
                   and not str(s.get("status") or "").startswith("done")), key=lambda s: str(s["date"]))


def rest(sessions: Iterable[Mapping[str, Any]], today: date, off: Iterable[Any]) -> list[Mapping[str, Any]]:
    """The coming runs that `off` (schedule ids) leaves on."""
    gone = {str(x) for x in off}
    return [s for s in coming(sessions, today) if str(s["schedule_id"]) not in gone]


_BIG = frozenset(("long", "threshold", "sub", "intervals"))
_BIG_NAME = re.compile(r"\blong\b|\bmlr\b", re.I)


def ease(sessions: Iterable[Mapping[str, Any]], today: date) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    """At "middle": (the runs of today and tomorrow, which come off; the other hard and long runs of the next REST_DAYS, which
    become SHORT_MINUTES of easy running)."""
    until = (today + timedelta(days=EASE_DAYS)).isoformat()
    ahead = coming(sessions, today)
    return ([s for s in ahead if str(s["date"])[:10] < until],
            [s for s in ahead if str(s["date"])[:10] >= until and (s.get("type") in _BIG or _BIG_NAME.search(str(s.get("name") or "")))])


# What the model is told to do under a message about pain, once what they describe is known: only its own level, never the list.
ASK_TEST = ("They tell of a test run. Before you change or suggest anything, ask how it felt, during it and since, and how bad it is out of "
              "ten now, in one short question. No tool that changes a run, and no view on their runs yet.")
_DO = {
    "mild": ("Make one coming hard or long run easier or shorter, or move it later, and offer that one change. Not a week off, and no other "
             "run taken off, unless they ask for it. Say only that change: nothing about the other runs, which stay or go ahead without a word."),
    "middle": ("Propose a lighter few days: call change_several in this reply to take off today's and tomorrow's runs. Daash adds the rest to the card: the other hard and long runs "
               "of the next seven days become 30 easy minutes. Not a week off. Ask them to tell you how it feels before anything longer."),
    "more": "Call change_several in this reply to propose taking every run of the next seven days off, the long run included, with a physio before they run again.",
    "sudden": ("Call change_several in this reply to propose taking every run of the next seven days off, the long run included, and say to see a physio "
               "as soon as they can, before they run again."),
}
_AFTER_TEST = {"good": (" The test run they did counts: say so in a few words, that it is why you change less. It isn't proof of anything: never that it's healed, "
                        "a good sign, or that they can run on it."),
               "bad": " The test run hurt, and that is why you ease off more: say so in a few words."}


# They said which run to change, or are answering the lighter days already put to them (Dec 30): their change, not Coach's again.
AS_ASKED = "They have told you enough about their pain: don't ask it again. If this message says what they want changed, propose exactly that"
_AS_ASKED = (f"{AS_ASKED}, on the runs they mean and no other: change_run_day for one run shorter, easier or different, with the distance or time they gave. "
             "Leave every other run as it is, and anything they said to leave alone. It replaces an earlier card that changes the same run, so never tell them to "
             "decline one. If it asks for no change, answer it and don't propose the earlier card again.")
_STILL_REST = " Say once, in one short sentence, that you would leave running out until a physio has seen it."


def advice(messages: Sequence[str], own: bool = False) -> str:
    """The line for the model: ask about the test run, or what to do at their level. "" when how bad isn't known.
    own: they said which run to change, or were shown the lighter days already."""
    if asks_test(messages) and not own:
        return ASK_TEST
    at = level(messages)
    if own and at:
        return _AS_ASKED + (_STILL_REST if at in ("more", "sudden") else "")
    how = test_run(messages) if at in ("mild", "middle", "more") and not _worsening([_plain(m) for m in messages]) else None
    return _DO[at] + _AFTER_TEST.get(how or "", "") if at else ""
