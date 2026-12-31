"""The fixed words Coach says about a runner's own injury tolerance (Dec 31, BAR-153), in English and Korean.

Apart from coach_injury.py so the native app's corpus (scripts/domain_fixtures.py) can be made and checked without the server's packages.
"""

from __future__ import annotations

from . import coach_choice, injury_rules
from .injury_rules import LEVELS, ORDER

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


def step_line(level: str, over: str | None, pain: float | None, morning: bool, lang: str = "en") -> str:
    """Why the next session goes by another level than the one they chose, or that Careful's own limit is passed. Daash says it above
    the reply itself: on the real model (Dec 31) most replies left it out, or had it held back for naming the higher limit."""
    ko, said = lang == "ko", []
    if morning:
        said.append("다음 날 아침까지 가라앉지 않았으니" if ko else "It hadn't settled by the next morning")
    if over:
        most, score = LEVELS[over].pain_max, f"{pain:g}" if pain is not None else ""
        said.append(f"통증 {score}점은 {name(over, 'ko')} 단계의 한도인 {most}점을 넘었으니" if ko
                    else f"{'a' if said else 'A'} {score} out of 10 is over the limit of {most} for {name(over)}")
    if over == level:
        return " ".join(said) + (" 오늘과 내일은 쉬는 게 좋아요." if ko else ", so today and tomorrow are best without a run.")
    if ko:
        return " ".join(said) + (" 오늘은 더 달리지 말고," if over else "") + f" 다음 세션은 {name(level, 'ko')} 단계로 낮춰요."
    return " and ".join(said) + (f", so no more running today, and your next session goes by {name(level)}." if over else f", so your next session goes by {name(level)}.")


def approved(lang: str = "en") -> list[str]:
    """Every fixed line above, and coach_choice.py's: what the guards must let through (tests, and the native app's corpus)."""
    return [f(level, lang) for level in ORDER for f in (limit_line, morning_line)] + [
        step_line("balanced", "keep_running", 5, False, lang), step_line("careful", "balanced", 4, False, lang), step_line("careful", "careful", 3, False, lang),
        step_line("balanced", None, 1, True, lang), step_line("careful", "balanced", 4, True, lang)] + [CAREFUL_LINE[lang], NEXT_LINE[lang], injury_rules.STOP[lang], *coach_choice.approved(lang)]
