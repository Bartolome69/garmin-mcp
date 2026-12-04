"""A person's language, and the text Daash writes for the watch in it (Dec 4).

About half of new connections now use Korean addresses (naver.com, hanmail.net, nate.com,
kakao.com), almost all through Claude, which already answers in the person's language. What it
cannot do is translate what Daash itself writes: the workout names and notes of a plan the app
builds, and the emails. This module says which language a person has, and holds the
Korean for the server-written text. English stays the default and is never changed here: an
unknown language, or a sentence with no entry, comes back as written.

Which language, in order: one the person chose (the sign-in page's ?lang=, kept as `lang_set`),
then the one their sign-in page was shown in, then the address they signed in with (Korean
domains below), then English. More languages are one entry in LANGS and one table each.

Nothing here runs a model or a background job, and nothing is stored but the two letters.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable

DEFAULT = "en"
# Languages Daash can write server text in. es, it and fr have site pages but no server text yet.
LANGS = ("en", "ko")
NAMES = {"en": "English", "ko": "Korean"}

# Where Korean mail is kept. A subdomain of one of these counts too.
KO_EMAIL_DOMAINS = (
    "naver.com", "hanmail.net", "daum.net", "nate.com", "kakao.com",
    "korea.com", "hanmir.com", "paran.com", "empal.com", "dreamwiz.com", "freechal.com",
)
KO_TLDS = (".co.kr", ".kr")


def normalise(lang: object) -> str | None:
    """"ko" from "ko", "KO" or "ko-KR"; None when it isn't a language Daash has."""
    if not isinstance(lang, str):
        return None
    base = lang.strip().lower().replace("_", "-").split("-")[0]
    return base if base in LANGS else None


def from_email(email: str | None) -> str:
    """The language an address suggests: Korean for the Korean mail domains and .kr, else English."""
    domain = (email or "").strip().lower().rpartition("@")[2]
    if not domain:
        return DEFAULT
    if any(domain == d or domain.endswith("." + d) for d in KO_EMAIL_DOMAINS) or domain.endswith(KO_TLDS):
        return "ko"
    return DEFAULT


# -- clipping: by characters, never in the middle of one ------------------------------------------

# Garmin's own limits for a workout's name and a step's note aren't published. Characters, not
# bytes, so Korean isn't cut to a third of what English gets. NAME_MAX is generous; NOTE_MAX is
# the limit domain/workout.py already applied to English notes.
NAME_MAX = 255
NOTE_MAX = 100


def clip(text: object, max_chars: int, max_bytes: int | None = None) -> str:
    """Text cut to max_chars characters (and max_bytes of UTF-8 if given), on a character boundary.

    Normalised to NFC first, so a Hangul syllable written as separate jamo is one character and
    isn't split. Then, if the cut leaves a combining mark or a joiner at the end, that is dropped
    with it. Whitespace at either end goes.
    """
    s = unicodedata.normalize("NFC", str(text or "")).strip()
    if len(s) > max_chars:
        s = s[:max_chars]
    if max_bytes is not None:
        while len(s.encode("utf-8")) > max_bytes and s:
            s = s[:-1]
    # Never end on a joiner or a lone lead (a combining mark's base went with the cut).
    while s and (unicodedata.category(s[-1]) in ("Mn", "Me", "Cf") or "\ud800" <= s[-1] <= "\udbff"):
        s = s[:-1]
    return s.strip()


# -- the Korean for what Daash writes onto the watch -----------------------------------------------

_KO_PACE_WORDS = {"5K pace": "5K 페이스", "10K pace": "10K 페이스", "Half pace": "하프 페이스",
                  "Marathon pace": "마라톤 페이스"}

# (pattern, replacement) for a session's name, in order. The tail "w 8k MP" and the distances stay
# as written: plans are tagged " · HM" at the end of the name (training_plan.TITLE_RE), so a name
# never gets a " · " of its own, and its numbers stay readable by km_from_name.
_KO_NAMES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Easy (\S+) \+ strides$"), r"이지 \1 + 스트라이드"),
    (re.compile(r"^Easy (\S+)$"), r"이지 \1"),
    (re.compile(r"^Long (\S+) w (\S+) MP$"), r"롱런 \1 w \2 MP"),
    (re.compile(r"^Long (\S+)$"), r"롱런 \1"),
    (re.compile(r"^Tempo (\d+)x(\d+)min$"), r"템포 \1x\2분"),
    (re.compile(r"^Threshold (\d+)x(\d+)min$"), r"역치 \1x\2분"),
    (re.compile(r"^Intervals (\d+)x(\d+)min$"), r"인터벌 \1x\2분"),
    (re.compile(r"^Intervals (\S+)$"), r"인터벌 \1"),
    (re.compile(r"^(5K pace|10K pace|Half pace|Marathon pace) (\S+)$"),
     lambda m: f"{_KO_PACE_WORDS[m.group(1)]} {m.group(2)}"),  # type: ignore[arg-type,return-value]
    (re.compile(r"^(.+) at tempo effort$"), r"\1, 템포 강도"),
    (re.compile(r"^(.+), easy$"), r"\1, 이지 페이스"),
    (re.compile(r"^Race: (.+)$"), r"레이스: \1"),
)

_KO_NOTES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"Easy, (\S+ /km), you could chat\."), r"이지 페이스, \1, 대화가 가능한 강도예요."),
    (re.compile(r"Easy, you could chat\."), "이지 페이스, 대화가 가능한 강도예요."),
    (re.compile(r"Easy, (\S+ /km)\."), r"이지 페이스, \1."),
    (re.compile(r" Then 6 relaxed strides of 20 seconds\."), " 마무리로 20초 스트라이드를 6번, 편안하게 해 주세요."),
    (re.compile(r" The last ([\d.]+) km at marathon pace, (\S+ /km)\."), r" 마지막 \1 km는 마라톤 페이스, \2로 달려요."),
    (re.compile(r"Threshold at (\S+ /km), comfortably hard\."), r"역치 페이스 \1, 숨은 차지만 유지할 수 있는 강도예요."),
    (re.compile(r"Comfortably hard\."), "숨은 차지만 유지할 수 있는 강도예요."),
    (re.compile(r"5K pace, (\S+ /km), hard but controlled\."), r"5K 페이스, \1, 힘들지만 조절할 수 있는 강도예요."),
    (re.compile(r"Hard but controlled\."), "힘들지만 조절할 수 있는 강도예요."),
    (re.compile(r"Just under threshold, (\d+-\d+) bpm\. A hot or tired day simply runs slower\."),
     r"역치 바로 아래, \1 bpm이에요. 덥거나 피곤한 날은 그냥 조금 천천히 달리세요."),
    (re.compile(r"(5K pace|10K pace|Half pace|Marathon pace), (\S+ /km)\."),
     lambda m: f"{_KO_PACE_WORDS[m.group(1)]}, {m.group(2)}."),  # type: ignore[arg-type,return-value]
    (re.compile(r"Run it as a tempo: comfortably hard, not flat out\."), "템포로 달리세요. 숨은 차지만 전력으로 달리지는 않아요."),
    (re.compile(r"Run it as an easy run and enjoy it\."), "이지 러닝으로 즐겁게 달리세요."),
    (re.compile(r"Race day\. Warm up with 10 minutes easy and a few strides\."),
     "레이스 날이에요. 10분 이지 러닝과 스트라이드 몇 번으로 몸을 풀어 주세요."),
    (re.compile(r" Recovery week\."), " 회복 주간이에요."),
)


def _apply(rules: Iterable[tuple[re.Pattern[str], object]], text: str) -> str:
    for pattern, repl in rules:
        if pattern.search(text):
            return pattern.sub(repl, text)  # type: ignore[arg-type]
    return text


def session_name(name: str, lang: str | None) -> str:
    """A generated session's watch name in this language; English, or a name with no entry, unchanged."""
    return _apply(_KO_NAMES, name) if lang == "ko" else name


def session_note(note: str, lang: str | None) -> str:
    """A generated session's note in this language: each known sentence translated, the rest as written."""
    if lang != "ko" or not note:
        return note
    out = note
    for pattern, repl in _KO_NOTES:
        out = pattern.sub(repl, out)  # type: ignore[arg-type]
    return out


# Words in a run's name that say what kind of run it was, in each language, for the places that
# read a name back (a Korean "롱런" must still be a long run). English first, as before.
KIND_WORDS = {
    "long": ("long", "롱런", "장거리"),
    "tempo": ("tempo", "threshold", "템포", "역치"),
    "intervals": ("interval", " x ", "×", "reps", "인터벌"),
}


def has_kind_word(name: str, kind: str) -> bool:
    low = name.lower()
    return any(w in low for w in KIND_WORDS[kind])


def ko_name_stem(name: str) -> str:
    """The English word a Korean session name starts with, for code that matches on it (롱런 16k -> Long 16k)."""
    for en, ko in (("Long", "롱런"), ("Easy", "이지"), ("Tempo", "템포"), ("Intervals", "인터벌")):
        if name.startswith(ko + " "):
            return en + name[len(ko):]
    return name
