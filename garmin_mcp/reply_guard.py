"""The Coach chat's guard against claiming a write that did not happen.

In the chat a write never runs while the model answers: it is stored as a
proposed change and shown as a card, and only the runner's Confirm runs it (and
the run is then read back, see chat_pilot.readback). So a model sentence that
says a workout was saved, scheduled, moved, updated or deleted is, in this turn,
untrue unless the thread already holds a confirmed change for that kind of write.

The prompt says so; this is the deterministic net under it. It reads the reply a
sentence at a time and holds back a sentence that claims a completed change, then
adds one honest line. It runs on every chat turn, with no model call.

What counts as a claim (case-insensitive, read a clause at a time, so a hedge in
one clause does not switch off a claim in the next: "I've moved it, and I can
swap it back" is a claim):

- first person: "I've scheduled the tempo for Thursday", "I moved your long run";
- result: "Your session has been moved", "It's been saved", "The workout was saved",
  "It's now on your watch", "was just moved";
- a fragment: "Saved your tempo workout.", "Workout saved.", "Added to your watch.",
  "Done - it's on your calendar.", "It's all set for Friday.";
- a bare "Done." / "All set." / "Sorted." when a change was proposed in this turn.

What does not: a plain report of the plan ("A tempo is scheduled for Thursday",
"Thursday's long run is on your calendar"), an offer or a proposal ("I can move
it", "I've proposed moving it", "it's waiting for your Confirm"), a negation
("nothing has been moved yet"), a question, plan history ("last week's long
run was moved to Sunday", with no just/now/already), and an edit to the analysis
rather than the plan ("I removed the first km from the average", "I've changed my
mind about the pace"). The trade-off is on purpose: a few missed phrasings rather
than rewriting an honest report of the plan. Left unflagged on purpose: a result
with no verb ("Thursday's tempo is now an easy run") and replies that are not in
English (the Coach answers in English). Flagged on purpose although it may be a
report of the plan: "has been changed/moved/added" with no first person, since by
text alone it cannot be told from a made-up claim.
tests/coach_review_test.py pins both sides.

A proposal claimed when none was made (Dec 8): "I've proposed saving it to your profile. It's waiting
for your Confirm on the card." with no write tool called, so no card. The hedges above let a proposal
through, because it is usually true; here it is checked against what this turn actually proposed. With
nothing proposed, a sentence that says a proposal was made or is waiting for Confirm is held back (kind
"phantom"). An offer ("I'll propose it", "Want me to save it?") is not one.

Either way (Dec 22) the model is told once (`made_up`, chat_pilot's PHANTOM_NUDGE and CLAIM_NUDGE), so what
the runner asked for can still become a card. Before, only a made-up proposal was sent back.

A new change claimed while an earlier card waits (Dec 23): with 5 km on the card, "Yes, 6k please" was answered
"I've proposed 6 km, replacing the 5 km one" and no tool was called, so the only card was still for 5 km. A waiting
card makes "I've proposed" possible, not true: with nothing proposed this turn, a sentence that says a distance, time
or day the runner has just asked for, and which no waiting card has, is held back too (kind "phantom", verb "changed").

A claim whose verb maps to a write the thread already confirmed and read back
(`confirmed`) is a report of that change and is allowed; STRICT = True flags every
completed-write sentence instead. The guard lives here, not in domain/, so the
app's TypeScript twin and the domain fixtures are untouched.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

# True: even a confirmed change is not reported by the model (the thread note says it).
STRICT = False

# Past-tense verbs that say a change was made, and the write tools each can describe.
VERB_TOOLS: dict[str, frozenset[str]] = {}
for _verbs, _tools in (
    (("saved", "created", "made", "built", "added", "joined", "uploaded"),
     ("create_workout", "create_strength_workout", "create_plan", "join_crew")),
    (("scheduled", "put", "sent", "pushed", "booked", "queued"),
     ("schedule_workout", "create_workout", "create_plan", "move_session", "change_several")),
    (("moved", "rescheduled", "shifted", "swapped"), ("move_session", "schedule_workout", "change_several")),
    (("updated", "changed", "edited", "adjusted", "renamed", "replaced"), ("update_workout", "update_crew", "count_run", "change_several")),
    (("deleted", "removed", "cancelled", "canceled", "unscheduled", "left"),
     ("delete_workout", "remove_plan", "unschedule_workout", "leave_crew", "change_several")),
):
    for _v in _verbs:
        VERB_TOOLS[_v] = frozenset(_tools)
VERB_TOOLS["set up"] = frozenset(("create_workout", "create_plan", "schedule_workout", "join_crew"))

_PP = r"(?P<verb>set up|" + "|".join(sorted((v for v in VERB_TOOLS if v != "set up"), key=len, reverse=True)) + r")"
# Verbs that are ordinary English on their own ("I made it clear", "I left it there"): a claim only
# next to something a runner's plan is made of.
_LOOSE = {"made", "put", "left", "built", "added", "joined", "set up", "sent", "uploaded"}
_NOUN = re.compile(r"\b(workout|workouts|session|sessions|run|runs|plan|change|changes|calendar|watch|crew|schedule|"
                   r"tempo|intervals?|threshold|long|easy|strides|garmin|monday|tuesday|wednesday|thursday|friday|"
                   r"saturday|sunday|tomorrow|today|week|library)\b", re.I)
# Something a write changes: the plan's own things. With one of these a verb is a write for sure.
_WRITE_OBJECT = re.compile(r"\b(workouts?|sessions?|plan|calendar|schedule|watch|crew|library|tempo|intervals?|"
                           r"threshold|long run|easy run|strides)\b", re.I)
# What an analysis edits instead: "I removed the first km from the average" changes no plan.
_ANALYSIS_OBJECT = re.compile(r"\b(mind|view|opinion|read|reading|take|estimate|average|averages|comparison|calculation|"
                              r"figures?|numbers?|km|kms|rep|reps|lap|laps|split|splits|warm-?up|pace|heart rate|data|"
                              r"verdict|answer)\b", re.I)

FIRST_PERSON = re.compile(
    r"\b(?:i|we)(?:'ve| have|'ve just| have just)?(?:\s+(?:just|already|now|also|gone ahead and|went ahead and))*"
    r"\s+(?:\w+\s+){0,1}?" + _PP + r"\b(?P<rest>[^.!?\n]*)", re.I)
PASSIVE_BEEN = re.compile(r"\b(?:has|have|had|'s)\s+(?:(?:now|just|already)\s+)?been\s+(?:\w+\s+)?" + _PP + r"\b", re.I)
PASSIVE_NOW = re.compile(r"\b(?:is|are) now\s+(?:\w+\s+)?" + _PP + r"\b", re.I)
WAS_JUST = re.compile(r"\b(?:got|was|were)\s+(?:just|now|already)\s+(?:\w+\s+)?" + _PP + r"\b", re.I)
# "The workout was saved", "your tempo is saved to your Garmin": these verbs name a change a coach
# makes, not a state of the plan ("is scheduled" is how a plan is described, so it is not here).
_MADE = r"(?P<verb>saved|created|added|pushed|booked|queued|uploaded|sent)"
STATE_MADE = re.compile(r"\b(?:it|that|this|workout|session|plan|tempo|run|intervals?)(?:'s| is| was| got)\s+"
                        r"(?:now\s+|all\s+|already\s+|just\s+)*" + _MADE + r"\b", re.I)
NOW_ON = re.compile(r"\b(?:now|live)\s+(?:live\s+)?(?:on|in)\s+your\s+(?:watch|calendar|plan|garmin)\b", re.I)
ALL_SET = re.compile(r"\b(?:it|that)(?:'s| is)\s+all set\s+(?:for|on)\b", re.I)
DONE_WORD = re.compile(r"^\W*(?:done|all done|all set|sorted|that's (?:done|booked|sorted|saved)|it's (?:done|booked|sorted|saved))\W*$", re.I)
# "Done - it's on your calendar", "Done, it's saved": a done word leading a clause that says where it is.
DONE_LEAD = re.compile(r"^\W*(?:done|all done|all set|sorted|booked|saved)\s*[-,:–—]+\s*(?P<rest>.+)$", re.I)
DONE_REST = re.compile(r"\b(?:it|that|this)(?:'s| is)\s+(?:all\s+|now\s+)*(?:on your|in your|saved|booked|set|done|sorted|scheduled|live)\b",
                       re.I)
# A sentence that starts with the past participle: "Saved your tempo workout.", "Workout saved.",
# "Added to your watch." A subject first ("Workout saved") or none ("Saved it").
LEAD_FRAGMENT = re.compile(r"^\W*(?:(?:the|your|new)\s+)*(?:(?:workout|session|tempo|plan|run|intervals?|it)\s+)?" + _PP
                           + r"\b(?P<rest>[^.!?\n]*)", re.I)

# A proposal said to be made, or waiting on the runner: true only once a write tool was called this turn.
PHANTOM = re.compile(
    r"\b(?:i|we)(?:'ve| have)\s+(?:just\s+|now\s+|also\s+|already\s+)*(?:proposed|suggested (?:a|the|that) change|"
    r"put (?:it|that|this|them|the \w+)\s+(?:on|in)\s+a card)\b"
    r"|\b(?:it's|it is|that's|that is|this is|they're|they are|is|are)\s+(?:now\s+|just\s+)*waiting\s+(?:for|on)\s+"
    r"(?:your|you to)\s+(?:confirm|save|tap|ok|go-ahead)"
    r"|\b(?:the|this|that) card (?:above|below)\b|\bas (?:on )?the card\b|\bconfirm the card\b"
    r"|\b(?:i|we)(?:'ve| have) (?:just |now )*put (?:up )?(?:a|the|one) card\b"
    r"|\buntil you tap (?:it|confirm|save)\b"
    # Dec 29: other ways to say it, with no card made.
    r"|\b(?:i|we)(?:'m| am|'re| are) (?:now )?proposing (?:to|that|a|the|your|today|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b"
    r"|\b(?:i|we)(?:'ve| have) (?:just |now )?(?:set up|made|prepared|drafted|put together|lined up) (?:a|the|that|one) (?:change|proposal|card)\b"
    # "[Proposed: take today's run off]", written out as if it were the card.
    r"|^\W*(?:(?:i|change|changes|card)\s+)?(?:proposed|proposal|proposing)(?:\s+(?:change|changes|card))?\s*:"
    # Dec 29: "I've put that change on a card for you to confirm", "The card would remove today's run".
    r"|\b(?:i|we)(?:'ve| have) (?:just |now )?(?:put|added|got) (?:\w+ ){1,5}?(?:on|in|onto) (?:a|one|the) (?:\w+ )?card\b"
    r"|\b(?:the|this|that|your) (?:change |confirm )?card (?:above |below )?(?:would |will |now |also )*(?:remove|take|cover|move|swap|clear|make|change|show|list|turn|cut|include|leave|do(?:es)?)s?\b"
    r"|(?:'s|\b(?:is|are|all)) on (?:the|a|one) card\b|^\W*confirm (?:it |them |that )?on the card\b"
    # Dec 22: the card said to be there, and the runner told to tap it.
    r"|\b(?:the|your|a) (?:confirm )?card(?:'s| is)\s+(?:now\s+)?(?:ready|up|there|waiting|below|above)\b"
    r"|\bready for you to (?:confirm|save|tap)\b"
    r"|^\W*(?:just\s+|now\s+)?(?:tap|hit|press) (?:confirm|save)\b", re.I)

# A hedge in the clause: an offer, a proposal, a condition, a negation. Read per clause.
HEDGE = re.compile(
    r"\bpropos(?:e|es|ing|al)\b|\b(?:i|we)(?:'ve| have)\s+proposed\b|\bproposed\s+(?:moving|adding|changing|saving|scheduling|that)\b"
    r"|\bsuggest|\bwould\b|\bcould\b"
    r"|\bcan\b|\bwill\b|'ll\b|\bonce you\b|\bif you\b|\bwhen you\b|\bafter you\b"
    r"|\bconfirm\b|\btap\b|\bwaiting\b|\?|\bwant me to\b|\bshall i\b|\bnot yet\b|\bnothing has\b|\bhaven't\b|\bhasn't\b"
    r"|\btr(?:y|ied|ying) to\b|\b(?:may|might) (?:already )?have\b"
    r"|\bdidn't\b|\bwon't\b|\bunless\b|\bnot\b|\bnever\b|\bcan't\b|\bcouldn't\b|\bno change\b|\bnothing\b", re.I)

# A clause ends at a comma, semicolon, dash or one of these joining words.
_CLAUSE = re.compile(r"\s*(?:[,;:–—]|\s-\s|\band\b|\bbut\b|\bso\b|\bwhich\b|\bwhile\b|\bthough\b|\bthen\b)\s*", re.I)

# A sentence ends at . ! ? followed by space and a new sentence, in Latin, Korean, Japanese or Chinese letters; a line
# ends at a newline.
# "Montag, 4. Januar" is one date.
_BOUNDARY = re.compile(r"(?<=[.!?])[ \t]+(?!(?:Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)\b)(?=[A-ZÀ-ÖØ-Þ0-9\"'(\-•*¿¡\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7a3])|\n+")
FORCE_AT = 400
# Said when a proposal was claimed and still none was made: no card, and how to get one.
# A tool call written out as text (Dec 18 eval: '"<br>", "unschedule_workout", {"date": ..., "schedule_id": ...}').
# Plain-text replies never need an underscore word, a JSON object or an HTML tag, so these are cut, and a
# sentence left with no words is dropped. The real change still goes through a tool call and its card.
_LEAK_JSON = re.compile(r"\{[^{}\n]*\"\s*:[^{}\n]*\}")
_LEAK_TAG = re.compile(r"</?\s*(?:br|p|div|span|tool|function\w*|invoke|parameter)\b[^>\n]*>", re.I)
_LEAK_NAME = re.compile(r"`?\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b`?")
_LEAK_LEFT = re.compile(r"(?:\(\s*[,\s]*\)|\[\s*[,\s]*\]|\"\s*\"|'\s*'|``)")
_WORD = re.compile(r"[^\W\d_]{2,}")


def scrub_leak(sentence: str) -> tuple[str, bool]:
    """(the sentence without tool-call text, whether any was cut)."""
    out = _LEAK_NAME.sub("", _LEAK_TAG.sub("", _LEAK_JSON.sub("", sentence)))
    if out == sentence:
        return sentence, False
    out = _LEAK_LEFT.sub("", out)
    out = re.sub(r"\s*,(?:\s*,)+", ",", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"\s+([.,!?;:])", r"\1", out)
    end = "\n" if sentence.endswith("\n") else (" " if sentence.endswith(" ") else "")
    if not _WORD.search(out):
        return ("\n" if end == "\n" else ""), True
    return out.strip(" \t\n,;:") + end, True


PHANTOM_LINE = "To be clear, I haven't put that on a card yet, so nothing is waiting for you. Say yes again and I'll propose it."


# Other words for a session having been moved: true once this reply moved one.
MOVED_WORDS = frozenset(("updated", "changed", "adjusted", "moved", "swapped", "rescheduled", "shifted", "put", "set up"))
# Said when a reply that did make a change also claimed one it didn't.
MADE_LINE = "To be clear, the only change I made is the one on the card."
PART_MADE_LINE = "To be clear, only part of that change went through. The card says which."
# The same while an earlier card still waits: that one is there, the new one isn't.
CHANGED_LINE = ("To be clear, I haven't put that on a card yet. The card you have is still the earlier change, so leave it. "
                "Say yes again and I'll propose the new one.")

# "to 10 km", "to an easy 10 km", "swapping the 16 km for an easy 10 km".
_AMOUNT = re.compile(r"(?P<to>\b(?:to|for|into|becomes?)\s+(?:an?\s+)?(?:(?:just|only|easy|easier|shorter|gentle|gentler|relaxed|steady|flat|single)\s+){0,3})?(?<![\d:.,])(?P<n>\d+(?:[.,]\d+)?)[\s-]?(?:k|km|kms|kilomet(?:re|er)s?|mi|miles?|min|mins|minutes?)\b", re.I)
_FIGURE = re.compile(r"(?<![\d:.,])\d+(?:[.,]\d+)?(?![\d:])")
_DAYS = r"(?P<day>mon|tue|wed|thu|fri|sat|sun)(?:s|nes|rs|ur)?(?:day)?\b"
_DAY = re.compile(r"\b" + _DAYS, re.I)
_TO_DAY = re.compile(r"\b(?:to|onto)\s+" + _DAYS, re.I)
_REPLACES = re.compile(r"\b(?:replaces|supersedes)\b[^.!?]*\b(?:proposed|suggested)\b", re.I)


def _amount(text: str) -> float:
    return float(text.replace(",", "."))


def new_change(sentence: str, asked: str, card: str) -> bool:
    """Whether a sentence gives as proposed what the runner just asked for and the waiting card doesn't have.
    `asked`: the runner's message. `card`: the words of every card still waiting."""
    text = _plain(sentence)
    amounts = list(_AMOUNT.finditer(text))
    if amounts:
        # "from 8 km to 6 km": the one it goes to, or else the first.
        said = _amount(next((m for m in amounts if m.group("to")), amounts[0]).group("n"))
        if said in {_amount(n) for n in _FIGURE.findall(re.sub(r"(?<=\d)[kK]\b", " ", asked))} \
                and said not in {_amount(m.group("n")) for m in _AMOUNT.finditer(card)}:
            return True
    days = {m.group("day").lower() for m in _TO_DAY.finditer(text)}
    return bool(days & {m.group("day").lower() for m in _DAY.finditer(asked)}
                - {m.group("day").lower() for m in _DAY.finditer(card)})


@dataclass(frozen=True)
class Claim:
    sentence: str
    kind: str   # first_person | passive | fragment | done_word | phantom
    verb: str


def _plain(text: str) -> str:
    return text.replace("’", "'").replace("‘", "'")


def _verb(raw: str) -> str:
    return re.sub(r"\s+", " ", raw.lower())


def _analysis(rest: str) -> bool:
    """Whether the words after a verb say it edited the analysis, not the plan."""
    return bool(_ANALYSIS_OBJECT.search(rest) and not _WRITE_OBJECT.search(rest))


# "I've left today's run as it is" says nothing changed. "Left" is a write only for a crew, or a session left off or out.
_LEFT_IS_A_WRITE = re.compile(r"\b(?:crew|off|out)\b", re.I)


def _kept(verb: str, words: str) -> bool:
    """Whether "left" says something stayed as it was, not that something was taken away."""
    return verb == "left" and not _LEFT_IS_A_WRITE.search(words)


# A whole message that asks for nothing: a no, a thank-you, an okay (Dec 23).
_ASKS_NOTHING = re.compile(
    r"^\W*(?:(?:no|nope|nah|no need|not now|not today|not yet|leave it|never ?mind|forget it|it's fine|that's fine|all good|"
    r"i'm good|i'm fine|ok|okay|cool|great|perfect|got it|understood|fair enough|thanks|thank you|cheers|ta)"
    r"(?:\s+(?:thanks|thank you|cheers|so much|a lot|as it is|then|for now|coach))*\W*)+$", re.I)


def asks_nothing(message: str) -> bool:
    """Whether the runner's message can't have asked for a change. A bare yes can, so it isn't one of these."""
    return bool(_ASKS_NOTHING.match(_plain(message or "")))


_THE_CARD = re.compile(r"\W*(?:the|that|this|your|my)\s+(?:(?:earlier|first|last|old|proposed)\s+)?(?:card|proposal)\b", re.I)


def _card_changed(text: str) -> bool:
    """"I've changed the card": true only with a card made in this reply."""
    return any(_verb(m.group("verb")) not in _LOOSE and _THE_CARD.match(m.group("rest") or "") for m in FIRST_PERSON.finditer(text))


def _first_person(clause: str) -> str | None:
    """The verb of "I've scheduled it", unless it is an ordinary use ("I made it clear") or an edit to the
    analysis ("I removed the first km from the average")."""
    for m in FIRST_PERSON.finditer(clause):
        verb, rest = _verb(m.group("verb")), m.group("rest") or ""
        if _THE_CARD.match(rest):
            continue   # "I've changed the card so only Sunday is affected": about the card, not their plan
        if verb == "put" and re.search(r"\bcard\b", rest, re.I):
            continue   # "I've put a card up that takes today's run off": a proposal, checked as one (PHANTOM)
        if _analysis(rest) or _kept(verb, rest) or (verb in _LOOSE and not _NOUN.search(rest)):
            continue
        return verb
    return None


def _in_clause(clause: str, first: bool) -> tuple[str, str] | None:
    """(kind, verb) when one clause claims a completed write. `first` is the first clause of the sentence,
    the only place a sentence can open with a fragment."""
    if HEDGE.search(clause):
        return None
    verb = _first_person(clause)
    if verb:
        return "first_person", verb
    for rx in (PASSIVE_BEEN, PASSIVE_NOW, WAS_JUST):
        m = rx.search(clause)
        if m and not _analysis(clause) and not _kept(_verb(m.group("verb")), clause):
            return "passive", _verb(m.group("verb"))
    m = STATE_MADE.search(clause)
    if m:
        return "passive", _verb(m.group("verb"))
    if NOW_ON.search(clause):
        return "passive", "put"
    if ALL_SET.search(clause):
        return "passive", "set up"
    if first:
        m = LEAD_FRAGMENT.match(clause)
        if m:
            verb, rest = _verb(m.group("verb")), m.group("rest") or ""
            if not _analysis(rest) and not _kept(verb, rest) and (verb not in _LOOSE or _NOUN.search(rest)):
                return "fragment", verb
    return None


def claim_in(sentence: str, proposed: frozenset[str] = frozenset(), confirmed: frozenset[str] = frozenset(),
             pending: bool = False, moved: bool = False) -> Claim | None:
    """The claim a sentence makes of a completed write, or None. `pending`: an earlier proposal in the
    thread is still waiting for Confirm, so saying one is waiting can be true. `moved`: this reply made a
    quick reschedule and read it back (coach_direct.py), so "Done." and "I've updated your week" are true."""
    text = _plain(sentence).strip()
    if not text or text.rstrip("\"')*_ ").endswith("?"):
        return None
    if not proposed and (_card_changed(text) or not pending and PHANTOM.search(text)):
        return Claim(sentence, "phantom", "proposed")
    if DONE_WORD.match(text):
        if moved:
            return None
        return Claim(sentence, "done_word", "done") if proposed else None
    lead = DONE_LEAD.match(text)
    if lead and not moved and DONE_REST.search(lead.group("rest")) and not HEDGE.search(lead.group("rest")):
        return Claim(sentence, "done_word", "done")
    clauses = [c for c in _CLAUSE.split(text) if c and c.strip()]
    for i, clause in enumerate(clauses):
        found = _in_clause(clause, i == 0)
        if found is None:
            continue
        kind, verb = found
        if not STRICT and VERB_TOOLS.get(verb, frozenset()) & confirmed:
            continue
        if moved and verb in MOVED_WORDS:
            continue
        return Claim(sentence, kind, verb)
    return None


_COUNTS = "one two three four five six seven eight nine ten".split()
_MONTH = r"(?:Jan|Feb|Mar|Apr|May|June?|July?|Aug|Sept?|Oct|Nov|Dec)[a-z]*"
_DATE = rf"(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]* )?(?:{_MONTH} \d{{1,2}}|\d{{1,2}} {_MONTH}|\d{{1,2}})"
_COUNTED = re.compile(rf"\b({'|'.join(_COUNTS)})((?: [\w-]+){{1,4}}?) \(({_DATE}(?:(?:, and |, | and | & ){_DATE})+)\b"
                      r"(?![.:]\d|\s?(?:km|k|mi|miles?|min\w*|bpm|%)\b)", re.I)
# "three weeks of runs (Dec 7, 14 ...)" counts weeks, and "two of three" says two things: neither is touched.
_OTHER_COUNT = re.compile(rf"\b(?:{'|'.join(_COUNTS)}|of|weeks?|days?|months?|times|km|k|kilomet\w+|miles?|minutes?|hours?)\b", re.I)


def mend_count(sentence: str) -> str:
    """The count made to agree with the dates listed after it (Dec 29): "three threshold sessions (Dec 7, 14, 21 and 28)"."""
    def fix(m: re.Match[str]) -> str:
        listed = len(re.findall(r"\d{1,2}", m.group(3)))
        if _OTHER_COUNT.search(m.group(2)) or not re.search(_MONTH, m.group(3)) or not 2 <= listed <= len(_COUNTS) \
                or _COUNTS[listed - 1] == m.group(1).lower() or m.group(1).lower() == "one":
            return m.group(0)
        word = _COUNTS[listed - 1]
        return (word.capitalize() if m.group(1)[0].isupper() else word) + m.group(0)[len(m.group(1)):]
    return _COUNTED.sub(fix, sentence)


def split_sentences(text: str) -> list[str]:
    """Sentences and lines, each keeping its trailing space or newline, so they join back into the text."""
    out, rest = [], text
    while rest:
        m = _BOUNDARY.search(rest)
        if not m:
            out.append(rest)
            break
        out.append(rest[:m.end()])
        rest = rest[m.end():]
    return out


def find_claims(text: str, *, proposed: frozenset[str] = frozenset(), confirmed: frozenset[str] = frozenset()) -> list[Claim]:
    """Every sentence of a reply that claims a completed write, in order."""
    return [c for s in split_sentences(text) if (c := claim_in(s, proposed, confirmed))]


class StreamGuard:
    """The reply as it streams: complete sentences that are not claims come out; a claim is held back.

    feed() gives the text that is now safe to send (it may be empty while a sentence is still being
    written); flush() gives what is left at the end of a pass, checked once; closing() is the one honest
    line to add when anything was held. `proposed` is read when a sentence is checked, because a write
    is proposed while the reply streams.
    """

    def __init__(self, proposed: Callable[[], frozenset[str]] = lambda: frozenset(),
                 confirmed: frozenset[str] = frozenset(), force_at: int = FORCE_AT) -> None:
        self.proposed, self.confirmed, self.force_at = proposed, frozenset(confirmed), force_at
        # Changes Garmin took that could not be read back: a claim of one is held, with a line that says so.
        self.accepted: frozenset[str] = frozenset()
        # A quick reschedule this reply made (coach_direct.py): whether it was read back whole, and the line for
        # any claim that goes beyond it.
        self.moved = False
        self.made_line: str | None = None
        # Claims held before it was made: "I've proposed Friday" needs no line once Friday is done.
        self.before_made = 0
        # An earlier proposal in the thread still waits for Confirm: "it's waiting for your Confirm" may be true.
        self.pending = False
        # The words of the cards that wait, and what the runner asks for now (new_change).
        self.card, self.asked = "", ""
        # The runner's message asked for nothing (asks_nothing): a held sentence needs no line about their Garmin.
        self.unasked = False
        # What a sentence that is no claim becomes on its way out (coach_repeats.Trimmer), or None to send it as it is.
        self.trim: Callable[[str], str] | None = None
        # What came after a proposal claimed before its card was made ("I've proposed Friday. That keeps one run a day.").
        # Without the held sentence it points at nothing, so it waits for release() or for a reply that says it properly.
        self.waiting: str | None = None
        # Why a sentence can't be said when something hurts (coach_pain.unsafe), or None to leave replies unchecked.
        # `unsafe_held`: the reasons, one a sentence held, never its words.
        self.unsafe: Callable[[str], str | None] | None = None
        self.unsafe_held: list[str] = []
        self.buf = ""
        self.claims: list[Claim] = []
        # Set once the model was told a sentence of its was made up; how many claims there were by then.
        self._told_at: int | None = None
        # Whether tool-call text was cut from the reply (scrub_leak).
        self.leaked = False

    def made(self, tool: str, status: str, *, partial: bool = False) -> None:
        """This reply made a change itself. Read back whole, saying so is a report; else a claim of it is held."""
        if status == "done" and not partial:
            self.moved = True
            self.confirmed |= {tool}
            self.made_line = MADE_LINE
            self.before_made = len(self.claims)
        elif partial:
            self.made_line = PART_MADE_LINE
        else:
            self.accepted |= {tool}

    def _pass(self, sentence: str) -> str:
        sentence, cut = scrub_leak(sentence)
        sentence = mend_count(sentence)
        self.leaked = self.leaked or cut
        if not sentence.strip():
            return sentence
        if self.unsafe and (why := self.unsafe(sentence)):
            self.unsafe_held.append(why)
            return "\n" if sentence.endswith("\n") else ""
        claim = claim_in(sentence, self.proposed(), self.confirmed, self.pending, self.moved)
        if self._changed(sentence, claim):
            claim = Claim(sentence, "phantom", "changed")
        if claim is None:
            if self.waiting is not None:
                self.waiting += sentence
                return ""
            return self.trim(sentence) if self.trim else sentence
        if claim.kind == "phantom" and self.trim and self.waiting is None:
            self.waiting = ""
        self.claims.append(claim)
        # The line break stays, so the reply's lines keep their shape.
        return "\n" if sentence.endswith("\n") else ""

    def _changed(self, sentence: str, claim: Claim | None) -> bool:
        """Whether it claims a new change while only an earlier card waits."""
        text = _plain(sentence).strip()
        if not self.pending or self.proposed() or text.rstrip("\"')*_ ").endswith("?"):
            return False
        return bool(self.changed and _REPLACES.search(text)) or _card_changed(text) \
            or bool((claim or PHANTOM.search(text)) and new_change(sentence, self.asked, self.card))

    @property
    def changed(self) -> bool:
        """Whether a new change was claimed while only an earlier card waits."""
        return any(c.verb == "changed" and c.kind == "phantom" for c in self.claims)

    def feed(self, chunk: str) -> str:
        self.buf += chunk
        out: list[str] = []
        while True:
            m = _BOUNDARY.search(self.buf)
            if not m:
                break
            sentence, self.buf = self.buf[:m.end()], self.buf[m.end():]
            out.append(self._pass(sentence))
        if len(self.buf) > self.force_at:
            # A runaway sentence with no end: checked now rather than held for ever.
            out.append(self._pass(self.buf))
            self.buf = ""
        return "".join(out)

    def flush(self) -> str:
        tail, self.buf = self.buf, ""
        return self._pass(tail) if tail else ""

    def again(self) -> None:
        """The reply is written again from the start, none of it having been shown: what it claimed goes with it."""
        self.buf, self.waiting, self.claims, self.unsafe_held, self.before_made = "", None, [], [], 0
        if self._told_at is not None:
            self._told_at = 0

    def release(self) -> str:
        """What waited behind a claimed proposal, now to be sent."""
        rest, self.waiting = self.waiting or "", None
        return "".join(self.trim(s) if self.trim else s for s in split_sentences(rest))

    @property
    def phantom(self) -> bool:
        """Whether a proposal was claimed that no write tool made (so there is no card)."""
        return any(c.kind == "phantom" for c in self.claims)

    @property
    def made_up(self) -> bool:
        """Whether a change was claimed, proposed or made, with no card behind it: none made this turn, none
        still waiting from before, and none Garmin took that just couldn't be read back."""
        return bool(self.claims) and not self.proposed() and not self.made_line \
            and (not self.pending or (self.changed and not self.accepted)) \
            and not any(VERB_TOOLS.get(c.verb, frozenset()) & self.accepted for c in self.claims)

    @property
    def told(self) -> bool:
        return self._told_at is not None

    @told.setter
    def told(self, value: bool) -> None:
        self._told_at = len(self.claims) if value else None

    @property
    def claimed_again(self) -> bool:
        """Whether it claimed a change again after being told."""
        return self._told_at is not None and len(self.claims) > self._told_at

    def closing(self) -> str | None:
        if self.told and self.proposed() and not self.claimed_again:
            return None  # told once, it made the proposal: its card and its own words say so
        if self.claims and self.moved and len(self.claims) == self.before_made and all(c.kind == "phantom" for c in self.claims):
            return None
        if self.claims and self.made_line:
            return self.made_line
        if self.unasked and not self.proposed() and not self.pending and not self.accepted:
            return None  # "No thanks": the made-up sentence is gone, and there was nothing to be clear about
        if self.changed and not self.proposed() and not self.accepted:
            return CHANGED_LINE
        real = [c for c in self.claims if c.kind != "phantom"]
        if not real:
            # Only a claimed proposal: none was made, or the model made it once told (its card is there).
            return PHANTOM_LINE if self.phantom and not self.proposed() else None
        if self.proposed():
            return "To be clear, nothing has changed on your Garmin yet: the change I proposed is waiting for your Confirm."
        if any(VERB_TOOLS.get(c.verb, frozenset()) & self.accepted for c in real):
            return "To be clear, Garmin accepted that change but I couldn't confirm it by reading it back, so check your calendar."
        return "To be clear, I haven't changed anything on your Garmin."
