"""Which AI prompts lead people to Daash (Dec 1).

Someone who says they heard about Daash from an AI assistant is asked one optional follow-up
on the consent page: what did they ask it? The answer, with its personal details stripped,
is kept beside the heard-from answer and sent on the heard_from event, so a week of them can
be read at once (scripts/ai_prompt_report.py).

Everything here is plain functions, no I/O, so the page, the store and the report share them.
"""

from __future__ import annotations

import re
from typing import Any

# The heard-from answers that are an AI assistant, with the name each is reported under.
AI_ASSISTANTS = {
    "chatgpt": "ChatGPT", "claude": "Claude", "gemini": "Gemini", "grok": "Grok",
    "perplexity": "Perplexity", "other_ai": "Other AI",
}
PROMPT_LONGEST = 500

_EMAIL = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+", re.I)
# A phone number: an optional +, then digits that may be broken by spaces, dots, dashes or
# brackets, seven digits or more in all. Dates and short numbers (a 10 km run, a 2:45 marathon)
# don't have that many digits in a row.
_PHONE = re.compile(r"(?<![\w])\+?\(?\d[\d\s().-]{5,}\d(?![\w])")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def strip_pii(text: str) -> str:
    """The text with email addresses and phone numbers replaced, and nothing else changed."""
    text = _EMAIL.sub("[email]", text)

    def phone(match: re.Match[str]) -> str:
        return "[phone]" if sum(c.isdigit() for c in match.group(0)) >= 7 else match.group(0)

    return _PHONE.sub(phone, text)


def clean_prompt(raw: Any) -> str:
    """What someone typed into the follow-up, kept: no control characters, personal details
    stripped, whitespace tidied (line breaks kept as one), at most PROMPT_LONGEST characters.
    The limit is applied to what they typed, before the stripping, so a long address can't
    push words out."""
    text = _CONTROL.sub(" ", str(raw or ""))[:PROMPT_LONGEST]
    text = strip_pii(text)
    lines = [" ".join(line.split()) for line in text.replace("\r", "\n").split("\n")]
    return "\n".join(line for line in lines if line)[:PROMPT_LONGEST].strip()


# A prompt can say several things, so a theme is counted for every prompt that matches it,
# and a prompt matching none is "other". Order is how they are listed on a tie.
THEMES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("garmin + chatgpt/claude", re.compile(
        r"garmin.*(chat ?gpt|\bgpt\b|claude|gemini|grok|perplexity|\bai\b|assistant)|"
        r"(chat ?gpt|\bgpt\b|claude|gemini|grok|perplexity|\bai\b|assistant).*garmin", re.I | re.S)),
    ("training plan", re.compile(r"\bplans?\b|training plan|marathon|half marathon|5k|10k|race", re.I)),
    ("workouts to watch", re.compile(
        r"workouts?|sessions?|intervals?|(send|push|put|get|sync|add).{0,25}\bwatch\b|\bwatch\b.{0,25}(workout|session)",
        re.I | re.S)),
    ("runna/alternative", re.compile(r"runna|alternative|instead of|like (runna|strava)|replace|cheaper|free", re.I)),
    ("coach", re.compile(r"\bcoach(es|ing)?\b", re.I)),
)
OTHER = "other"


def themes_of(prompt: str) -> list[str]:
    """The themes a prompt falls under, or ["other"]."""
    found = [name for name, pattern in THEMES if pattern.search(prompt or "")]
    return found or [OTHER]


def is_minor(birth_date: str | None, today: Any = None) -> bool:
    """Whether a YYYY-MM-DD birth date makes someone under 18 today; False when there is no date
    or it doesn't read, because an age that isn't known is not a reason to hold the answer back."""
    from datetime import date

    try:
        born = date.fromisoformat(str(birth_date)[:10])
    except ValueError:
        return False
    today = today or date.today()
    years = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    return years < 18


def window_report(rows: list[dict[str, Any]], examples: int = 5) -> dict[str, Any]:
    """The summary for one window of heard-from rows (newest first, as store.heard_from_rows gives them):
    how many answers, the AI ones and which assistant, the themes of the prompts people wrote, and the
    most recent few of them."""
    ai = [r for r in rows if r.get("assistant")]
    prompts = [r for r in ai if r.get("ai_prompt")]
    by_assistant: dict[str, int] = {}
    for row in ai:
        by_assistant[row["assistant"]] = by_assistant.get(row["assistant"], 0) + 1
    counts: dict[str, int] = {}
    for row in prompts:
        for theme in themes_of(row["ai_prompt"]):
            counts[theme] = counts.get(theme, 0) + 1
    order = {name: i for i, (name, _) in enumerate(THEMES)} | {OTHER: len(THEMES)}
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], order.get(kv[0], 99)))
    return {
        "answers": len(rows),
        "ai_answers": len(ai),
        "prompts": len(prompts),
        "by_assistant": dict(sorted(by_assistant.items(), key=lambda kv: (-kv[1], kv[0]))),
        "themes": [{"theme": name, "count": n} for name, n in ranked],
        "recent_prompts": [{"at": r["at"], "assistant": r["assistant"], "prompt": r["ai_prompt"]}
                           for r in prompts[:examples]],
    }


def report(read_rows: Any, now: float) -> dict[str, Any]:
    """The last 7 and 30 days, as JSON the daily digest can read. `read_rows(since)` gives the rows."""
    from datetime import datetime, timezone

    day = 86400
    return {
        "generated_at": datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "windows": {f"{d}d": {"days": d, **window_report(read_rows(now - d * day))} for d in (7, 30)},
    }
