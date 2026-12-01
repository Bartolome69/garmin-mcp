"""The Coach chat's guard against claiming a write that did not happen.

In the chat a write never runs while the model answers: it is stored as a
proposed change and shown as a card, and only the runner's Confirm runs it (and
the run is then read back, see chat_pilot.readback). So a model sentence that
says a workout was saved, scheduled, moved, updated or deleted is, in this turn,
untrue unless the thread already holds a confirmed change for that kind of write.

The prompt says so; this is the deterministic net under it. It reads the reply a
sentence at a time and holds back a sentence that claims a completed change, then
adds one honest line. It runs on every chat turn, with no model call.

What counts as a claim (sentence level, case-insensitive):

- first person: "I've scheduled the tempo for Thursday", "I moved your long run";
- result: "Your session has been moved", "It's now on your watch", "was just moved";
- a bare "Done." / "All set." / "Sorted." when a change was proposed in this turn.

What does not: a plain report of the plan ("A tempo is scheduled for Thursday",
"Thursday's long run is on your calendar"), an offer or a proposal ("I can move
it", "I've proposed moving it", "it's waiting for your Confirm"), a negation
("nothing has been moved yet"), a question, and plan history ("last week's long
run was moved to Sunday", with no just/now/already). The trade-off is on
purpose: a few missed phrasings rather than rewriting an honest report of the
plan. tests/coach_review_test.py pins both sides.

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
    (("saved", "created", "made", "built", "added", "joined"),
     ("create_workout", "create_strength_workout", "create_plan", "join_crew")),
    (("scheduled", "put", "sent", "pushed", "synced", "booked"),
     ("schedule_workout", "create_workout", "create_plan", "move_session")),
    (("moved", "rescheduled", "shifted", "swapped"), ("move_session", "schedule_workout")),
    (("updated", "changed", "edited", "adjusted", "renamed", "replaced"), ("update_workout", "update_crew", "count_run")),
    (("deleted", "removed", "cancelled", "canceled", "unscheduled", "left"),
     ("delete_workout", "remove_plan", "unschedule_workout", "leave_crew")),
):
    for _v in _verbs:
        VERB_TOOLS[_v] = frozenset(_tools)
VERB_TOOLS["set up"] = frozenset(("create_workout", "create_plan", "schedule_workout", "join_crew"))

_PP = r"(?P<verb>set up|" + "|".join(sorted((v for v in VERB_TOOLS if v != "set up"), key=len, reverse=True)) + r")"
# Verbs that are ordinary English on their own ("I made it clear", "I left it there"): a claim only
# next to something a runner's plan is made of.
_LOOSE = {"made", "put", "left", "built", "added", "joined", "set up", "sent"}
_NOUN = re.compile(r"\b(workout|workouts|session|sessions|run|runs|plan|change|changes|calendar|watch|crew|schedule|"
                   r"tempo|intervals?|threshold|long|easy|strides|garmin|monday|tuesday|wednesday|thursday|friday|"
                   r"saturday|sunday|tomorrow|today|week)\b", re.I)

FIRST_PERSON = re.compile(
    r"\b(?:i|we)(?:'ve| have|'ve just| have just)?(?:\s+(?:just|already|now|also|gone ahead and|went ahead and))*"
    r"\s+(?:\w+\s+){0,1}?" + _PP + r"\b(?P<rest>[^.!?\n]*)", re.I)
PASSIVE_BEEN = re.compile(r"\b(?:has|have|had) been\s+(?:\w+\s+)?" + _PP + r"\b", re.I)
PASSIVE_NOW = re.compile(r"\b(?:is|are) now\s+(?:\w+\s+)?" + _PP + r"\b", re.I)
WAS_JUST = re.compile(r"\b(?:got|was|were)\s+(?:just|now|already)\s+(?:\w+\s+)?" + _PP + r"\b", re.I)
NOW_ON = re.compile(r"\bnow\s+(?:on|in)\s+your\s+(?:watch|calendar|plan|garmin)\b", re.I)
DONE_WORD = re.compile(r"^\W*(?:done|all done|all set|sorted|that's (?:done|booked|sorted|saved)|it's (?:done|booked|sorted|saved))\W*$", re.I)

HEDGE = re.compile(
    r"propos|suggest|\bwould\b|\bcould\b|\bcan\b|\bwill\b|'ll\b|\bonce you\b|\bif you\b|\bwhen you\b|\bafter you\b"
    r"|\bconfirm\b|\btap\b|\bwaiting\b|\?|\bwant me to\b|\bshall i\b|\bnot yet\b|\bnothing has\b|\bhaven't\b|\bhasn't\b"
    r"|\bdidn't\b|\bwon't\b|\bunless\b|\bnot\b|\bnever\b|\bcan't\b|\bcouldn't\b|\bno change\b|\bnothing\b", re.I)

# A sentence ends at . ! ? followed by space and a new sentence; a line ends at a newline.
_BOUNDARY = re.compile(r"(?<=[.!?])[ \t]+(?=[A-Z0-9\"'(\-•*])|\n+")
FORCE_AT = 400


@dataclass(frozen=True)
class Claim:
    sentence: str
    kind: str   # first_person | passive | done_word
    verb: str


def _plain(text: str) -> str:
    return text.replace("’", "'").replace("‘", "'")


def _verb(raw: str) -> str:
    return re.sub(r"\s+", " ", raw.lower())


def claim_in(sentence: str, proposed: frozenset[str] = frozenset(), confirmed: frozenset[str] = frozenset()) -> Claim | None:
    """The claim a sentence makes of a completed write, or None."""
    text = _plain(sentence).strip()
    if not text:
        return None
    done = DONE_WORD.match(text)
    if done:
        return Claim(sentence, "done_word", "done") if proposed else None
    if HEDGE.search(text):
        return None
    found: tuple[str, str] | None = None
    m = FIRST_PERSON.search(text)
    if m:
        verb = _verb(m.group("verb"))
        if verb not in _LOOSE or _NOUN.search(m.group("rest") or ""):
            found = ("first_person", verb)
    if found is None:
        for rx in (PASSIVE_BEEN, PASSIVE_NOW, WAS_JUST):
            m = rx.search(text)
            if m:
                found = ("passive", _verb(m.group("verb")))
                break
    if found is None and NOW_ON.search(text):
        found = ("passive", "put")
    if found is None:
        return None
    kind, verb = found
    if not STRICT and VERB_TOOLS.get(verb, frozenset()) & confirmed:
        return None
    return Claim(sentence, kind, verb)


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
        self.buf = ""
        self.claims: list[Claim] = []

    def _pass(self, sentence: str) -> str:
        claim = claim_in(sentence, self.proposed(), self.confirmed)
        if claim is None:
            return sentence
        self.claims.append(claim)
        # The line break stays, so the reply's lines keep their shape.
        return "\n" if sentence.endswith("\n") else ""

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

    def closing(self) -> str | None:
        if not self.claims:
            return None
        if self.proposed():
            return "To be clear, nothing has changed on your Garmin yet: the change I proposed is waiting for your Confirm."
        return "To be clear, I haven't changed anything on your Garmin."
