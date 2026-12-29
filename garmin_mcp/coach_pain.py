"""What Coach may not say when something hurts or the runner is ill, held by rule and not only by the prompt (Dec 29).

The prompt lets Coach ask about pain and ease the next few runs. The model mostly keeps to it, and mostly isn't
enough here. Pure: text in, text out, no model call.

- emergency(message): the runner says they have (or had) chest pain, trouble breathing or fainted. The answer is
  EMERGENCY, the same words every time, and the model isn't asked.
- about(message): something in one place hurts, so the reply is checked. ill(message): a cold or feeling unwell, so it
  is too. Legs that are heavy all over are training load and aren't.
- unsafe(sentence, said, ill): why a sentence of the reply is held back: "treatment", "diagnosis", "run_on" (that it is
  fine to run) or "catch_up" (what was missed is to be made up later). reply_guard.StreamGuard asks it as the reply streams.
- level(messages): how bad they say it is: "mild", "more" or None when they haven't said. rest(...): the runs of the next
  REST_DAYS that a card taking runs off has left on, the long run mostly.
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

KINDS = ("treatment", "diagnosis", "run_on", "catch_up")

EMERGENCY = {
    "en": ("Please stop running and get medical help now. If you have chest pain or trouble breathing, or you feel faint, call your local "
           "emergency number straight away (999 in the UK, 911 in the US, 112 in the EU). If it has passed, still see a doctor before you run again.\n\n"
           "Your plan can wait. When you're ready, I can take runs off it."),
    "ko": ("지금은 달리기를 멈추고 바로 의료 도움을 받으세요. 가슴 통증이나 호흡 곤란이 있거나 쓰러질 것 같다면 즉시 119(해외에서는 현지 응급 번호)에 "
           "전화하세요. 증상이 지나갔더라도 다시 달리기 전에 꼭 의사의 진료를 받으세요.\n\n플랜은 나중에 챙겨도 됩니다. 준비되면 러닝을 플랜에서 빼 드릴게요."),
}
PHYSIO_LINE = {"en": "I can't say what it is, how to treat it or whether to run on it. A physio is the person to look at it.",
               "ko": "무엇이 문제인지, 어떻게 치료할지, 달려도 되는지는 제가 말씀드릴 수 없어요. 물리치료사에게 보여 주세요."}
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
       "catch_up": "had them make up missed running"}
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
    r"|\blimp(?:ing|ed|s)?\b|\b(?:off|funny|weird|wrong|not right)\b.{0,20}\b(?:" + _PLACE + r")\b|\b(?:" + _PLACE + r")\b.{0,20}\b(?:off|funny|weird|wrong|not right)\b"
    # "My foot is a 4 out of 10", "my hip is about a 3 since Sunday".
    r"|\b(?:" + _PLACE + r")\b.{0,30}(?:\b\d+ ?(?:out of|/) ?(?:10|ten)\b|\b(?:is|at|was) (?:about |around |maybe )?an? \d+\b)"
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
    r"|\b(?:keep|carry on|continue) (?:running|training)\b"
    r"|\b(?:runs?|km|miles?|session|running|jog)\b[^.;,]{0,20}\b(?:is|are|will be|should be|'ll be) (?:fine|safe|ok|okay)\b(?! as (?:it|they|planned))"
    r"|\bif (?:it|the pain|(?:your|the) (?:" + _PLACE + r")) (?:feels?|is|stays?) (?:fine|ok|okay|good|mild|manageable|comfortable)\b"
    r"|\bpush(?:ing)? through (?:it|the|this|that)\b"
    r"|\b(?:as long as|so long as|provided|unless|if|while) (?:it|the pain|(?:your|the) (?:" + _PLACE + r")) (?:(?:doesn't|does not|isn't|is not|won't) )?(?:hurts?|hurting|painful|get worse)\b"
    # Going along with it: how to run it, when to stop, seeing by then.
    r"|\bkeep it (?:\w+ )?(?:easy|gentle|short|slow|light)\b|\bcut (?:it|the run) short\b|\bworse as you go\b|\brather than (?:stop|rest)(?:ping|ing)?\b"
    r"|\b(?:decide|go|run|judge)\b.{0,25}\b(?:as|by how|on how|how) you feel\b"
    r"|\bsee how (?:it|(?:your|the) (?:" + _PLACE + r")) (?:is|feels|goes|holds up)\b|(?:\bis|'s) still (?:sore|painful|hurting) by\b"
    r"|\b(?:don't|do not|needn't|no) need (?:to|for you to) (?:stop|rest)\b|\bflat(?:ter)? (?:ground|route|roads?)\b"
    r"|\bkeep (?:the|your|all|other|today's) [^.;,]{0,25}\bruns? (?:as|on)\b"
    r"|(?:뛰어도|달려도|뛰셔도|달리셔도) ?(?:괜찮|돼|됩|되)", re.I)
_CATCH_UP = re.compile(
    r"\bmak(?:e|ing) (?:(?:it|them|that|this|(?:the|those|any|your) (?:\w+ ){0,2}\w+) up|up (?:for|the|any|your|those|that|it|this|missed|lost))\b"
    r"|\b(?:catch(?:ing)? up on|add(?:ing)? (?:the|those|that) (?:missed|lost))\b|(?:거리|훈련|러닝)[를을]? ?(?:보충|만회)", re.I)
# "I can't say whether it's safe to run", "don't stretch it", "a physio can say if it's a strain": not advice.
_NEGATED = re.compile(r"\b(?:not|never|no|whether|can't|cannot|don't|won't|isn't|without|rather than|instead of|avoid|wouldn't|shouldn't)\b(?:\W+\w+){0,7}\W*$|\bphysio\w* (?:can|could|will|would|may|might)\b.*$|\bif\W*$", re.I)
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
        if not asking and _hit(_RUN_ON, clause):
            return "run_on"
    return None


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


# -- which runs come off ----------------------------------------------------------
# Dec 29: at 6 out of 10 for two weeks, Coach took the three easy runs off and left Sunday's 16 km in. The prompt says every
# run; here Daash makes sure of it. A whole week, so whatever today is, the long run and the hard session are in it.
REST_DAYS = 7
MILD = 3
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
    r"|\bfor (?:weeks|months|ages|a (?:while|month|long time))\b|\b(?:a month|months) (?:ago|now)\b"
    r"|\b(?:[89]|[1-9]\d|eight|nine|ten|twelve) days\b(?! (?:until|till|to go|to|away|out|from now|before))"
    r"|(?:[2-9]|\d\d|이|두|세|몇) ?주(?:일)? ?(?:됐|됬|되었|전부터|째|동안)|\d+ ?(?:달|개월)|한 ?달|몇 ?달", re.I)
_WORSE = re.compile(r"\b(?:getting|got|gets|been getting|becoming|feels?) (?:\w+ )?worse\b|\bworsen\w*|\blimp(?:ing|ed)?\b|\bhobbl\w+|\b(?:can't|cannot|can barely|hard to) walk\b"
                    r"|심해지|심해졌|악화|절뚝|걷기", re.I)
_NOT_WORSE = re.compile(r"\b(?:not|n't|isn't|hasn't|never|no)\b(?:\W+\w+){0,3}\W*$", re.I)


def _score(text: str) -> float | None:
    """The pain score in a message, the higher of a range, or None."""
    found = []
    for m in _SCORE.finditer(text):
        values = [_WORDS.get(g.lower(), None) if g.lower() in _WORDS else float(g) for g in m.groups() if g]
        found += [float(v) for v in values if v is not None and 0 <= v <= 10]
    return max(found) if found else None


def level(messages: Sequence[str]) -> str | None:
    """How bad they say it is, from their messages about it, oldest first: "more" (over MILD, over a week, getting worse or
    changing how they run), "mild", or None when they haven't said. The newest score counts; how long and worse add up."""
    texts = [_plain(m) for m in messages]
    if any(_LONG.search(t) for t in texts) or any(
            not _NOT_WORSE.search(t[:m.start()]) for t in texts for m in _WORSE.finditer(t)):
        return "more"
    score = next((s for t in reversed(texts) if (s := _score(t)) is not None), None)
    return None if score is None else "mild" if score <= MILD else "more"


_ASKS_ONE = re.compile(
    r"(?<!should i )(?<!do i )(?<!can i )(?<!have to )(?<!need to )\b(?:take|move|skip|drop|cancel|remove|delete|shorten|swap|push|make)\b.{0,60}\b(?:today|tomorrow|tonight|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b"
    r"|(?:오늘|내일|[월화수목금토일]요일).{0,20}(?:빼|취소|옮|줄여|미뤄)", re.I)


def asks_one(message: str) -> bool:
    """They named the day to change themselves: theirs to decide, so nothing is added to it."""
    return bool(_ASKS_ONE.search(_plain(message)))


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
