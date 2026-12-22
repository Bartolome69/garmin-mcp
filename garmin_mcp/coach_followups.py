"""Follow-up chips under the Coach's latest reply (Dec 18).

After a reply finishes, up to three short questions the runner can tap next ("What should I do
tomorrow?", "Compare with last week", "Adjust this week"). They are chosen here, by rule, from what
kind of reply it was (a run review, a weekly review, a proposed change, a readiness answer, a plan
question) and the day of the week. No model is called for them, and they are fixed strings in the
runner's language (language.py's languages), never the reply's or the runner's words.

A tap sends the chip's words as an ordinary message, marked starter=true with its kind: it counts
toward the daily limit exactly like a typed message (the cap counts every message the runner sends,
starters included), and analytics sees only the kind (coach_followup_tapped). Only the latest reply
shows them; the kinds are kept with the reply (its args) so the thread shows them again on reopen.

On Sundays and Mondays "Review my week" is one of them, under any reply and on the empty
conversation too (coach_week.py builds that review).
"""

from __future__ import annotations

from datetime import date
from typing import Any, Iterable, Mapping

from . import language

MAX = 3

# kind -> the words on the chip, which are also the message it sends. English is the key language.
TEXTS: dict[str, dict[str, str]] = {
    "tomorrow": {"en": "What should I do tomorrow?", "ko": "내일은 뭘 하면 좋을까요?"},
    "compare_week": {"en": "Compare with last week", "ko": "지난주와 비교해 주세요"},
    "adjust_week": {"en": "Adjust this week", "ko": "이번 주를 조정해 주세요"},
    "next_key": {"en": "What's my next key session?", "ko": "다음 핵심 훈련은 뭐예요?"},
    "why_change": {"en": "Why this change?", "ko": "왜 이렇게 바꾸나요?"},
    "ready_today": {"en": "Am I ready for a hard session?", "ko": "오늘 강도 높은 훈련을 해도 될까요?"},
    "review_week": {"en": "Review my week", "ko": "이번 주를 돌아봐 주세요"},
}
KINDS = tuple(TEXTS)

# What kind of reply it was (reply_kind) -> the chips, best first.
BY_REPLY: dict[str, tuple[str, ...]] = {
    "run_review": ("tomorrow", "next_key", "compare_week"),
    "run_review_eased": ("tomorrow", "adjust_week", "compare_week"),
    "weekly_review": ("next_key", "adjust_week", "tomorrow"),
    "proposed_change": ("why_change", "tomorrow"),
    "readiness": ("tomorrow", "adjust_week", "next_key"),
    "plan": ("tomorrow", "next_key", "adjust_week"),
    "other": ("tomorrow", "compare_week"),
}
REPLY_KINDS = tuple(BY_REPLY)
# The days "Review my week" is offered: Sunday, as the week ends, and Monday, looking back on it.
WEEK_DAYS = (6, 0)

# Topics (coach_topics.category) that are questions about the plan.
PLAN_TOPICS = ("plan_change", "race_prep", "workout_explain")
PLAN_READS = ("get_plan", "get_session", "get_workout", "get_progress")
PLAN_WRITES = ("move_session", "unschedule_workout", "schedule_workout", "create_workout", "update_workout",
               "create_strength_workout", "delete_workout", "count_run", "change_several")


def reply_kind(*, status: str, handoff: bool = False, weekly: bool = False, review: Any = None,
               proposed: Iterable[str] = (), tools: Iterable[str] = (), topic: str | None = None) -> str | None:
    """What kind of reply this was, from what the turn did. None: no chips (it failed, or handed a plan on)."""
    if status != "done" or handoff:
        return None
    if weekly:
        return "weekly_review"
    if review is not None and getattr(review, "applies", False):
        eased = getattr(review, "lean", "") in ("cut", "slow", "slow_hot") or getattr(review, "low_readiness", False)
        return "run_review_eased" if eased else "run_review"
    if set(proposed) & set(PLAN_WRITES):
        return "proposed_change"
    used = set(tools)
    if "get_readiness" in used or topic == "recovery_sleep":
        return "readiness"
    if used & set(PLAN_READS) or topic in PLAN_TOPICS:
        return "plan"
    return "other"


def choose(kind: str | None, *, sent: str | None = None) -> list[str]:
    """The chips for a reply of this kind, best first, at most three. `sent`: the chip just tapped, not
    offered again straight after."""
    if kind not in BY_REPLY:
        return []
    return [k for k in BY_REPLY[kind] if k != sent][:MAX]


def for_day(kinds: Iterable[str], today: date, *, last_was_week: bool = False) -> list[str]:
    """The kept kinds as they show today: "Review my week" on a Sunday or Monday (in the last place), else not."""
    out = [k for k in kinds if k in TEXTS and k != "review_week"]
    if today.weekday() in WEEK_DAYS and not last_was_week:
        out = out[:MAX - 1] + ["review_week"]
    return out[:MAX]


def _lang(lang: str | None) -> str:
    return lang if lang in language.LANGS else language.DEFAULT


def text(kind: str, lang: str | None = None) -> str:
    words = TEXTS[kind]
    return words.get(_lang(lang)) or words["en"]


def chips(kinds: Iterable[str], lang: str | None = None) -> list[dict[str, str]]:
    """What the app draws: [{kind, text}], fixed words only."""
    return [{"kind": k, "text": text(k, lang)} for k in kinds if k in TEXTS]


def kind_of(words: str, claimed: Any = None) -> str | None:
    """The chip a message is, when its words are exactly one chip's in any language (and the kind the app
    claimed, when it sent one, agrees). None for anything typed."""
    said = (words or "").strip()
    for kind, by_lang in TEXTS.items():
        if said in by_lang.values() and (claimed in (None, "") or claimed == kind):
            return kind
    return None


def starters(base: Iterable[str], today: date, lang: str | None = None) -> list[str]:
    """The empty conversation's chips: "Review my week" first on a Sunday or Monday, then the usual ones."""
    out = list(base)
    if today.weekday() in WEEK_DAYS:
        out = [text("review_week", lang)] + out
    return out


def event(kind: str) -> dict[str, Any]:
    """coach_followup_tapped's properties: the kind only."""
    return {"kind": kind}


def stored(args: Mapping[str, Any] | None) -> list[str]:
    raw = (args or {}).get("followups") if isinstance(args, Mapping) else None
    return [k for k in raw or [] if isinstance(k, str) and k in TEXTS]
