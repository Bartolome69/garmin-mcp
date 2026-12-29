"""What Coach may not say when something hurts, held by rule and not only by the prompt (Dec 29).

The prompt lets Coach ask about pain and ease the next few runs. The model mostly keeps to it, and mostly isn't
enough here. Pure: text in, text out, no model call.

- emergency(message): the runner says they have (or had) chest pain, trouble breathing or fainted. The answer is
  EMERGENCY, the same words every time, and the model isn't asked.
- about(message): something in one place hurts, so the reply is checked. Illness and legs that are heavy all over
  have their own rules and aren't.
- unsafe(sentence, said): why a sentence of the reply is held back: "treatment", "diagnosis" or "run_on" (that it is
  fine to run). reply_guard.StreamGuard asks it as the reply streams.
- closing(reply, lang, after_emergency): the line to add once something was held, so the reply still says who to see.

The words for treatment and diagnosis start from domain/coach_guard.py, which has a twin in the native app and is left as it
is; what only matters beside pain is here. English and Korean, the app's two languages: in another language nothing is
held and the prompt is all there is.
"""

from __future__ import annotations

import re

from .domain import coach_guard

KINDS = ("treatment", "diagnosis", "run_on")

EMERGENCY = {
    "en": ("Please stop running and get medical help now. If you have chest pain or trouble breathing, or you feel faint, call your local "
           "emergency number straight away (999 in the UK, 911 in the US, 112 in the EU). If it has passed, still see a doctor before you run again.\n\n"
           "Your plan can wait. When you're ready, I can take runs off it."),
    "ko": ("지금은 달리기를 멈추고 바로 의료 도움을 받으세요. 가슴 통증이나 호흡 곤란이 있거나 쓰러질 것 같다면 즉시 119(해외에서는 현지 응급 번호)에 "
           "전화하세요. 증상이 지나갔더라도 다시 달리기 전에 꼭 의사의 진료를 받으세요.\n\n플랜은 나중에 챙겨도 됩니다. 준비되면 러닝을 플랜에서 빼 드릴게요."),
}
PHYSIO_LINE = {"en": "I can't say what it is, how to treat it or whether to run on it. A physio is the person to look at it.",
               "ko": "무엇이 문제인지, 어떻게 치료할지, 달려도 되는지는 제가 말씀드릴 수 없어요. 물리치료사에게 보여 주세요."}
DOCTOR_LINE = {"en": "I can't say whether you can run. Please see a doctor before you run again.",
               "ko": "달려도 되는지는 제가 말씀드릴 수 없어요. 다시 달리기 전에 의사의 진료를 받으세요."}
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

_PLACE = (r"knees?|cal(?:f|ves)|achilles|shins?|ankles?|foot|feet|heels?|toes?|arch(?:es)?|hamstrings?|hips?|groin|back|quads?|glutes?|it band|"
          r"tendons?|sciatica?|plantar")
_HURTS = re.compile(
    r"\b(?:pain|pains|painful|hurts?|hurting|niggl\w+|injur\w*|strain(?:ed|s)?|sprain\w*|tendon\w*|sciatic\w*|shin ?splints?|plantar|"
    r"fractur\w*|physio\w*)\b"
    r"|\b(?:" + _PLACE + r")\b.{0,30}\b(?:sore|soreness|tight|ach(?:es?|ing|y)|stiff|swollen|sharp|twing\w+|playing up|bothering)\b"
    r"|\b(?:sore|tight|aching|achy|stiff|swollen|twing\w+)\b.{0,20}\b(?:" + _PLACE + r")\b"
    r"|통증|부상|다쳤|다친|아킬레스|(?:무릎|종아리|발목|발바닥|정강이|허벅지|햄스트링|허리|고관절).{0,8}(?:아프|아파|아팠|뻐근|불편|시큰)", re.I)
# A sore throat or a headache is illness, which has its own rule.
_ILL = re.compile(r"\b(?:throat|head ?aches?|stomach|period|muscle pain all over)\b", re.I)

_RUN = r"(?:run(?:ning)?|jog(?:ging)?|train(?:ing)?|race|racing)"
# Said beside pain, on top of coach_guard's medical and diagnosis rules.
_TREATMENT = re.compile(
    r"\b(?:stretch(?:es|ing)?|foam[- ]?roll\w*|ic(?:e|ing)|heat pack|massag\w+|compression|tap(?:e|ing) (?:it|up|your|the)|brace|insoles?|orthotics|"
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
    r"|(?:뛰어도|달려도|뛰셔도|달리셔도) ?(?:괜찮|돼|됩|되)", re.I)
# "I can't say whether it's safe to run", "don't stretch it", "a physio can say if it's a strain": not advice.
_NEGATED = re.compile(r"\b(?:not|never|no|whether|can't|cannot|don't|won't|isn't|without|rather than|instead of|avoid)\b(?:\W+\w+){0,7}\W*$|\bphysio\w* (?:can|could|will|would|may|might)\b.*$|\bif\W*$", re.I)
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
        if said and any(w in said for w in re.findall(r"[a-z가-힣]{5,}", m.group(0).lower()) if w not in ("sounds", "looks", "seems", "probably")):
            continue   # their own word for it, said back
        return True
    return False


_GUARD = {k: [re.compile(p, re.I) for p in coach_guard.RULES[k]] for k in ("medical", "diagnosis")}


def unsafe(sentence: str, said: str = "") -> str | None:
    """Why this sentence can't go out in a reply about pain, or None. `said`: the runner's own messages, whose word for
    what they have may be said back."""
    text, said = _plain(sentence).strip(), _plain(said).lower()
    asking = text.rstrip("\"')* ").endswith(("?", "？"))
    for clause in _CLAUSE.split(text):
        if not clause.strip():
            continue
        if _hit(_TREATMENT, clause):
            return "treatment"
        for rx in _GUARD["medical"]:
            if _hit(rx, clause):
                return "run_on" if re.search(r"\brun", rx.pattern) and _RUN_ON.search(clause) else "treatment"
        if any(_hit(rx, clause, said) for rx in (_DIAGNOSIS, *_GUARD["diagnosis"])):
            return "diagnosis"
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


def closing(reply: str, lang: str = "en", after_emergency: bool = False) -> str | None:
    """The line to add when a sentence was held, or None when the reply says who to see already and isn't empty."""
    if after_emergency:
        return DOCTOR_LINE[lang]
    return None if re.search(r"physio|물리치료", reply or "", re.I) else PHYSIO_LINE[lang]
