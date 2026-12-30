"""What Coach has already said, so it isn't said again (Dec 23).

The model reads its own earlier replies and gives their figures, reasons and offers back. Telling it not to
helps a little; this is the rest, by rule and with no model call. Pure: text in, text out.

- note(message, replies): the app's line under the message. It says which kind of message this is (a yes to an
  offer, something said rather than asked, or a question) and what that asks of the reply.
- Trimmer: the reply a sentence at a time, as it streams (reply_guard.StreamGuard.trim). It drops a sentence the
  runner has read in one of the last replies, an offer to check something on a later day (Coach can't start a
  conversation), and what the change card already says. After a remark it also drops a sentence whose every
  figure was given before, unless it suggests a change ("Swap the 6 km for a rest day").

What always stays: the first sentence of a reply, so none is ever empty (one about the card is kept back, as `spare`,
and used only if nothing else is said); a sentence with a figure that is new;
the line that a change can be undone; and
everything when the runner asks for something again. A message in a language the word lists don't have gets the
near-copy rule alone, which counts words and needs no list.
"""

from __future__ import annotations

import re
from typing import Callable, Sequence

from . import reply_guard

LOOK_BACK = 5
SAME = 0.8          # share of words two sentences have in common to be the same sentence
SAME_OFFER = 0.65   # offers are reworded more
MIN_WORDS = 5
ENOUGH = 8          # words already said before a known figure alone is reason to drop a sentence

_WORD = re.compile(r"[^\W\d_]+")
_NUMBER = re.compile(r"\d+(?:[.:,]\d+)*")
_AGAIN = re.compile(r"\b(?:again|repeat|remind|recap|sum(?:mary|marise|marize| up)|what (?:was|were|did you)|you said|you told)\b", re.I)
# A message that asks for something. Anything else in English is something said: "I'll probably run later today."
_ASKS = re.compile(
    r"[?？]|\b(?:who|what|whats|when|where|which|why|how|should|shall|could|can|would|will you|is|are|am|do|does|did|please|"
    r"move|swap|switch|change|add|put|make|create|build|plan|schedule|delete|remove|cancel|skip|shorten|show|tell|give|"
    r"help|explain|compare|review|check|find|suggest|recommend|need|want|like|save|note|remember|forget|update|set)\b", re.I)
_ENGLISH = re.compile(r"\b(?:i|i'm|i'll|i've|my|the|it|it's|was|today|run|ran|feel|felt|feeling|just|going|not|and)\b", re.I)
_YES = re.compile(
    r"^\W*(?:yes|yeah|yep|yup|sure|ok(?:ay)?|go ahead|do it|do that|please do|sounds good|let's do (?:it|that)|perfect|great|"
    r"ja|sí|si|sì|oui|네|응|좋아요?|はい)(?:\W+(?:yes|please|thanks|thank you|do it|do that|go ahead|bitte|por favor|s'il te plaît|"
    r"s'il vous plaît|per favore|sounds good|let's do (?:it|that)|then))*\W*$", re.I)
_OFFER = re.compile(r"\b(?:(?:do|would) you (?:want|like) me to|want me to|shall i|should i|i can (?:also )?(?:propose|check|look))\b", re.I)
_OFFERED = re.compile(r"\b(?:I can|I could|I'll) (?:also )?(?:propose|move|swap|shift|skip|shorten|take|add|make|drop|change|put|set)\b", re.I)
_BODY = re.compile(r"\b(?:legs?|feel|felt|feeling|tired|heavy|sore|stiff|exhausted|knackered|drained|slept|sleep|stress(?:ed|ful)?)\b", re.I)
_LATER = re.compile(r"\b(?:check|look at|review|revisit|reassess|see how)\b.*\b(?:tomorrow(?!['’]s)|on (?:mon|tues|wednes|thurs|fri|satur|sun)day|"
                    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day morning|in the morning|later (?:today|this week)|next week)\b", re.I)
# A sentence that suggests doing something else is advice, even with a figure they know.
_CHANGE = re.compile(r"\b(?:skip|swap|shorten|cut|drop|move|ease|easier|slower|instead|rest|walk|stop|turn back|lighter|shorter|gentler|leave|until|propose[d]?|suggest)\b", re.I)
# That a change made at once can be undone (coach_direct.py) is said each time one is made.
_UNDO = re.compile(r"\bundo\b", re.I)
_CONFIRM = r"(?:your|you to|a|the) (?:confirm|save|tap|ok|go-ahead)\w*"
# What the card shows by itself, as a sentence...
_CARD_LINE = re.compile(
    r"^\W*(?:(?:and|so|but) )?(?:"
    r"(?:it|that|this|the (?:card|change|swap|move))(?:'s| is| now)*\s+(?:now |just )?wait(?:s|ing) (?:for|on) " + _CONFIRM +
    r"|(?:it|that|this)(?:'s| is)n?'?t? (?:not )?(?:made|saved|changed|done) (?:yet )?(?:until|so|and)\b.*"
    r"|(?:nothing|it won't|your (?:plan|calendar|week) (?:won't|hasn't))\b.*\b(?:change[ds]?|moves?)\b.*"
    r"|(?:just |please )?(?:(?:tap|press|hit) (?:confirm|save)|(?:confirm|save) (?:it|this|that|the (?:card|change|swap|move)|on the card))\b.*"
    r")[.!\s]*$", re.I)
# ...or on the end of one.
_CARD_TAIL = re.compile(
    r"\s*[,;:]?\s*(?:(?:and|so|but)\s+)?(?:"
    r"(?:it|that|this)(?:'s| is)?\s+(?:now |just )?wait(?:s|ing) (?:for|on) " + _CONFIRM + r"[^.!?]*"
    r"|(?:and )?nothing (?:has changed|changes|will change|is changed)\b[^.!?]*"
    r")(?=[.!]?\s*$)", re.I)


def _words(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text)}


def _numbers(text: str) -> set[str]:
    return set(_NUMBER.findall(text))


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in reply_guard.split_sentences(text) if s.strip()]


def is_yes(message: str) -> bool:
    return bool(_YES.match((message or "").replace("’", "'")))


def is_remark(message: str) -> bool:
    """Something said rather than asked, in English: "I'll probably run later today", "No thanks"."""
    text = (message or "").replace("’", "'")
    return reply_guard.asks_nothing(text) or bool(_ENGLISH.search(text) and not _ASKS.search(text) and not is_yes(text))


def last_question(reply: str) -> str | None:
    """What a bare yes is a yes to: the last question or offer in the end of a reply, or None."""
    for s in reversed(_sentences(reply)[-3:]):
        if s.rstrip("\"')").endswith(("?", "？")) or _OFFERED.search(s.replace("’", "'")):
            return s
    return None


def note(message: str, replies: Sequence[str], pending: bool = False, sore: bool = False) -> str:
    """What the app adds under the message, or "". `replies`: Coach's earlier ones, oldest first. `pending`: a card
    still waits for Confirm. `sore`: the message is about pain or illness, which has its own rule."""
    if sore:
        return ""
    if is_yes(message) and replies:
        asked = last_question(replies[-1])
        if asked and not pending:
            return (f"That is a yes to “{asked}”. Do it in this reply: call the tool now. If it named two choices, "
                    "take the one you would recommend. If it left out the day, pick the best one. The card lets them change "
                    "their mind, so don't ask again.")
        return ""
    if is_remark(message) and not reply_guard.asks_nothing(message) and _BODY.search(message):
        return ("They are telling you how they feel. Answer in two or three short sentences: take it seriously, say what it "
                "means for today's session, and end by asking the one thing about how they feel that would change your "
                "advice. No readiness, no figures they have had, and no offer yet.")
    if is_remark(message):
        return ("They are telling you something, not asking. Answer that in one or two short sentences, like a coach who heard "
                "it. No figures, no readiness, no session details, no food or sleep advice. If what they said clashes with the plan, suggest the one "
                "change you would make, as a yes or no question. The calendar holds days, not times, so it is a move to a day you "
                "name, a shorter run or taking it off, never a time of day. Otherwise no offer. If how they feel would change your "
                "advice and you don't know it, ask that one short question.")
    if not replies:
        return ""
    return ("They have read your earlier replies. Give what is new: no figure, reason or offer from them again, unless it "
            "changed or they ask for it.")


def said_once(text: str) -> str:
    """A reply without a sentence it says again further down, nearly word for word: the later one stays, as it was written
    knowing what the card holds."""
    parts = reply_guard.split_sentences(text)
    words = [_words(p) for p in parts]
    keep = [p for i, p in enumerate(parts) if len(words[i]) < 4 or not any(
        _numbers(p) == _numbers(parts[j]) and len(words[i] & words[j]) / len(words[i] | words[j]) >= 0.8 for j in range(i + 1, len(parts)))]
    return re.sub(r"\n{3,}", "\n\n", "".join(keep)).strip() if len(keep) < len(parts) else text


class Trimmer:
    """One reply's sentences, each kept, shortened or dropped. `carded`: whether a change card was made this turn.
    `cut` counts what went, by kind, for the event: never the words."""

    def __init__(self, message: str, replies: Sequence[str], carded: Callable[[], bool] = lambda: False) -> None:
        self.on = not _AGAIN.search(message or "")
        self.remark = is_remark(message)
        self.carded = carded
        self.started = False
        self.spare = ""      # a first sentence about the card, for a reply that says nothing else
        self.words = 0       # said so far
        self.cut: dict[str, int] = {}
        recent = list(replies)[-LOOK_BACK:]
        self.said = [(w, _numbers(s)) for r in recent for s in _sentences(r) if len(w := _words(s)) >= MIN_WORDS]
        self.figures = set().union(*(_numbers(r) for r in recent)) if recent else set()

    def _seen(self, sentence: str) -> bool:
        words, numbers = _words(sentence), _numbers(sentence)
        if len(words) < MIN_WORDS:
            return False
        need = SAME_OFFER if _OFFER.search(sentence) else SAME
        return any(numbers <= n and len(words & w) / len(words | w) >= need for w, n in self.said)

    def _why(self, sentence: str) -> str | None:
        """Why a sentence goes, or None."""
        if self.carded() and _CARD_LINE.match(sentence):
            return "card"
        if _OFFER.search(sentence) and _LATER.search(sentence):
            return "later"
        if not self.on or _UNDO.search(sentence):
            return None
        if self._seen(sentence):
            return "copy"
        numbers = _numbers(sentence)
        if self.remark and self.words >= ENOUGH and numbers and numbers <= self.figures and not _CHANGE.search(sentence):
            return "figure"
        return None

    def __call__(self, sentence: str) -> str:
        """The sentence as it goes out, with its trailing space or line break; "" or the break alone when dropped."""
        text = sentence.replace("’", "'")
        if not text.strip():
            return sentence
        end = sentence[len(sentence.rstrip()):]
        if not self.started and self.carded() and _CARD_LINE.match(text.strip()):
            self.spare = self.spare or text.strip()
            self.cut["card"] = self.cut.get("card", 0) + 1
            return ""
        if self.started and (why := self._why(text.strip())):
            self.cut[why] = self.cut.get(why, 0) + 1
            return "\n" if "\n" in end else ""
        self.started = True
        self.words += len(_words(text))
        if self.on and len(_words(text)) >= MIN_WORDS:
            self.said.append((_words(text), _numbers(text)))  # nor twice in one reply
        if self.carded():
            short = _CARD_TAIL.sub("", text.rstrip())
            if short != text.rstrip() and len(_words(short)) >= 3:
                self.cut["card"] = self.cut.get("card", 0) + 1
                return short.rstrip(" ,;:.!") + "." + end
        return sentence
