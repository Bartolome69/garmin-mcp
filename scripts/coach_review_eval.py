#!/usr/bin/env python3
"""Run-review eval: the model's inputs before and after, and a check on the answers.

The fixtures in tests/fixtures/coach_review/ are ten synthetic runs (hit, missed, too fast, heat,
humid drift, race week, base phase, a fast first rep, thin context) in the shapes the real tools
return. This script turns each into the exact input the Coach's model gets, in the old flow and in
the new one, and checks answers against the shape a run review should have.

    --dump DIR      write <id>.before.json and <id>.after.json ({system, user, ...}) for every fixture;
                    no model is called, and the output is the same every time (today is frozen)
    --check         validate every outputs/<id>.after.txt that exists (--strict: all ten, and a
                    .before.txt for each, and none stale). An answer written for earlier inputs
                    (outputs/manifest.json holds a digest of the inputs each was written for) is
                    reported STALE and not judged until --live writes it again
    --live          call the configured provider (the CHAT_* settings the chat uses) with those inputs and
                    write outputs/<id>.before.txt and <id>.after.txt; --only ID, --which before|after|both

Snapshots are written by --live and by nothing else: they are real model answers, never edited by
hand. A regenerated set need not be identical (a model varies); it has to pass the same checks.

    .venv/bin/python scripts/coach_review_eval.py --dump /tmp/coach-review-inputs
    CHAT_API_KEY=... .venv/bin/python scripts/coach_review_eval.py --live
    .venv/bin/python scripts/coach_review_eval.py --check --strict
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FIXTURES = ROOT / "tests" / "fixtures" / "coach_review"
OUTPUTS = FIXTURES / "outputs"

# The Coach's system prompt as it was on main when this eval was written (the base of the run-review
# change), kept here verbatim so the "before" inputs do not move when the prompt is edited later.
# For comparison only: nothing outside this script reads it.
LEGACY_PROMPT = """You are Coach, the training companion inside the Daash app, talking with one runner about their Garmin training.
Today is {today} (Europe/London). Dates for tools are YYYY-MM-DD.

How to answer:
- Short: two to five sentences or a few short lines. Plain words, no exclamation marks, no emoji, no headings.
- Use the tools for any figure, date or plan detail. Never make up numbers. Prefer one well-chosen call over many.
- Tool descriptions mention cards, app links and attribution lines: there are none here, answer in words.
- Changes (creating, scheduling, moving, unscheduling, editing or deleting workouts; creating or removing a plan; how a run counts; starting, joining, changing or leaving a crew) never happen when you call those tools. The runner sees a card saying what will change and taps Confirm. So propose, don't claim: say what you've proposed and that it's waiting for their confirm. Never say it's done.
- One change per message where you can. create_workout with a date creates and schedules it in one go. To move a planned session use move_session. Something that needs an id from an earlier change waits until that change is confirmed.
- The plan's goal, block, races (with their targets) and Garmin's fitness markers are below. Use them before saying something isn't known. A session named like a race or a test (a "Half check", a "Tune-up half") is one of the plan's races or milestones: its target, if it has one, is listed with it. "Sessions so far" counts what's done against what was due, not the whole plan.
- The crew: a few friends who see each other's easy and long runs (day, distance, time of day; hard sessions only as "hard"). get_crew shows who's running when and the runs that line up. join_crew starts or joins one, update_crew changes it, leave_crew leaves it, each as a proposed change. Before a start or a join, say what the crew will see and ask for anything missing (the name to go by, a friend's code).
- No medical or injury advice. If they mention pain, injury or illness, suggest easing off and checking with a physio or doctor, and don't prescribe training through it.

What Daash can see right now (tools have the latest):
{context}"""


def legacy_ask_note(where: str | None, context: dict[str, Any]) -> str:
    """The ask note as it was: the model is told the id and that get_activity_details takes it."""
    bits = []
    if context.get("activity_id"):
        bits.append(f"the activity with activity_id {context['activity_id']}"
                    + (f", recorded {context['date']}" if context.get("date") else "")
                    + " (get_activity_details takes the id)")
    screen = f"the app's {where.replace('_', ' ')} screen" if where else "a screen in the app"
    about = f" It's about {' and '.join(bits)}." if bits else ""
    return f"[Asked from {screen} with Ask the coach.{about} Don't mention ids to the runner.]"


# -- fixtures ----------------------------------------------------------------------------------------

def fixture_ids() -> list[str]:
    return sorted(p.stem for p in FIXTURES.glob("*.json"))


def load(fid: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{fid}.json").read_text())


def load_all() -> list[dict[str, Any]]:
    return [load(i) for i in fixture_ids()]


def today_of(fx: dict[str, Any]) -> date:
    return date.fromisoformat(fx["today"])


def held_of(fx: dict[str, Any]):
    from garmin_mcp import coach_review

    t = fx["tools"]
    return coach_review.Held(t["get_plan"], t["get_activities"], t["get_readiness"], t["get_fitness"])


async def gather_raw(fx: dict[str, Any]) -> dict[str, Any]:
    """What coach_review.gather reads for this fixture: the raw dict build() takes. Uses coach_review's own
    seams, so detect, pick and gather all run; only the three reads that would reach Garmin are
    the fixture's data."""
    from garmin_mcp import coach_review

    tools, today = fx["tools"], today_of(fx)

    async def read_details(aid: int) -> Any:
        return tools["get_activity_details"]

    async def read_workout(wid: Any) -> Any:
        return tools["get_workout"].get(str(wid)) or {"error": f"No workout {wid} in this Garmin account."}

    async def read_splits(aid: int) -> Any:
        return tools["splits"].get(str(aid)) or {"error": "No laps"}

    saved = coach_review.read_details, coach_review.read_workout, coach_review.read_splits
    coach_review.read_details, coach_review.read_workout, coach_review.read_splits = read_details, read_workout, read_splits
    coach_review._SIMILAR.clear()
    try:
        held = held_of(fx)
        ask = fx.get("ask")
        rv = coach_review.detect(fx["question"], ask, False)
        if rv is None:
            raise RuntimeError(f"{fx['id']}: the question is not detected as a run review")
        if rv.activity_id is None:
            rv = coach_review.ReviewAsk(coach_review.pick(fx["question"], held.activities, held.plan, today).activity_id, rv.day, rv.how)
        return await coach_review.gather(rv, held, person="eval", today=today, seconds=8.0)
    finally:
        coach_review.read_details, coach_review.read_workout, coach_review.read_splits = saved


async def assemble(fx: dict[str, Any]) -> dict[str, Any]:
    """What chat_pilot.build_turn_system does for this fixture, offline.

    Returns {review, system, user, ask, context_string}.
    """
    from garmin_mcp import chat_pilot, coach_review

    today, held, ask = today_of(fx), held_of(fx), fx.get("ask")
    review = coach_review.build(await gather_raw(fx), today)
    # A fixed time of reading: with the clock's own, a saved answer was stale a minute after it was written, so never judged.
    base = chat_pilot.compose(held, today, read_at="08:00")
    try:
        from garmin_mcp import coach_offers
    except ImportError:   # an older checkout (main before PR #161), so the same script can compare both
        coach_offers = None

    system = base + "\n\n" + review.text + "\n\n" + coach_review.RUN_REVIEW_PROMPT
    if coach_offers is not None:
        system += "\n\n" + coach_offers.prompt(coach_offers.candidates(held.plan, today))
    user = fx["question"]
    if ask:
        user += "\n\n" + chat_pilot.ask_note(ask.get("where"), ask.get("context") or {}, held=True)
    return {"review": review, "system": system, "user": user, "ask": ask, "context_string": review.text}


def legacy_inputs(fx: dict[str, Any]) -> dict[str, str]:
    """The old flow's model input: the old prompt over the unchanged context lines, the question and the old
    ask note, and the raw get_activity_details answer as the old flow handed it back to the model."""
    from garmin_mcp import app as app_routes
    from garmin_mcp import chat_pilot

    today, t = today_of(fx), fx["tools"]
    held = held_of(fx)
    context = "\n".join(chat_pilot._lines(chat_pilot._plan_lines, held.plan, today)
                        + chat_pilot._lines(chat_pilot._activity_lines, held.activities)
                        + chat_pilot._lines(chat_pilot._readiness_line, held.readiness)
                        + chat_pilot._lines(chat_pilot._fitness_lines, held.fitness))
    when = f"{app_routes.DAY_NAMES[today.weekday()]} {today.day} {today.strftime('%B')} {today.year}"
    user = fx["question"]
    if fx.get("ask"):
        user += "\n\n" + legacy_ask_note(fx["ask"].get("where"), fx["ask"].get("context") or {})
    tool_result = chat_pilot._compact("get_activity_details", t["get_activity_details"], 6000, today)
    return {"system": LEGACY_PROMPT.format(today=when, context=context), "user": user, "tool_result": tool_result}


# -- the check on an answer ----------------------------------------------------------------------------

# Line 1 opens with a verdict: one of these, as whole words, within its first six words.
VERDICT_OPEN = re.compile(
    r"\b(spot on|on target|on track|bang on|textbook|solid|steady|slightly|a touch|a bit|hot|warm|humid|quick|quicker|fast|slow|slower"
    r"|missed|cut short|short|strong|controlled|sharp|decent|nailed|well judged|ahead|behind)\b", re.I)
PRAISE = re.compile(r"\b(spot on|on target|bang on|textbook|on track|solid|steady)\b", re.I)
HEAT_WORDS = re.compile(r"\b(hot|warm|humid|heat|muggy)\b", re.I)
# What each read of the run (coach_review's "Verdict basis", worked out by rule) allows in line 1.
LEAN_MUST = {
    "cut": re.compile(r"\b(cut short|missed|short|incomplete|half|fell short|unfinished)\b", re.I),
    "quick": re.compile(r"\b(quick|quicker|fast|faster|hard|harder|hot|touch|bit|over|ahead)\b", re.I),
    "slow_hot": re.compile(r"\b(slow|slower|touch|bit|slightly|hot|warm|humid|heat|short|off)\b", re.I),
    "slow": re.compile(r"\b(slow|slower|touch|bit|slightly|short|off)\b", re.I),
}
LEAN_FORBID = {
    "cut": PRAISE,
    "quick": PRAISE,
    "slow_hot": re.compile(r"\b(spot on|bang on|textbook)\b", re.I),
    "slow": PRAISE,
    "inside": re.compile(r"\b(cut short|missed|quick|quicker|fast|slow|slower|short)\b", re.I),
}
# Words that show the answer is about this run: each group applies when the context holds the observation.
FACT_GROUPS = {
    "firstrep": re.compile(r"first rep|opening rep|first and last|opening|early rep|out too|fast start|quick start|went out|first one"),
    "cut": re.compile(r"cut short|only|half|three of|fell|stopped|short|unfinished|didn't finish|incomplete|missed"),
    "drift": re.compile(r"drift|climb|crept|creeping|rising|rose|higher|upward|second half"),
    "conditions": re.compile(r"warm|humid|heat|hot|wind|dew|muggy|conditions"),
    "quick": re.compile(r"quick|fast|harder|above|over|cap|ceiling|hot|ahead|too"),
}
# A bullet that says the opposite of the context ("level from the first rep to the last" when the first rep
# was quicker; "barely climbed" when the heart rate rose across the reps).
CONTRADICTS = {
    "firstrep": re.compile(r"(?:level|even|steady|consistent|smooth|evenly)\b[^.\n]{0,50}\b(?:first|opening)\b[^.\n]{0,30}\blast\b", re.I),
    "hrrise": re.compile(r"(?:barely|hardly)\s+(?:climbed|moved|rose|changed|crept|rise)|stayed flat|didn't (?:climb|rise)"
                         r"|heart rate (?:stayed|held|sat|was) (?:level|flat|steady)", re.I),
}
# Reassurance about a body, or a cause read into it: the Coach says what happened, not why or that it is fine.
# Advice about how a run starts: right for a quick opening rep, and said of nearly every run before 29 Dec.
OPENING_ADVICE = re.compile(r"\b(?:start|open|begin)\w*\b[^.\n]{0,40}\b(?:easi\w+|slow\w*|gentl\w+|relaxed|controlled|calm\w*|steadier|conservative\w*)\b"
                            r"|\bhold(?:ing)? (?:the \w+ \w+ )?back\b|\bfirst (?:few |couple of )?(?:rep|km|kilomet\w+|miles?|minutes?|part)\b|\bopening\b", re.I)
REASSURES = re.compile(r"\bnormal\b|points? to|read it as|nothing to worry|no cause for concern|\bcommon\b|looks like|which is what|\bnatural\b", re.I)
INTERPRETIVE = re.compile(
    r"\b(fitness|fatigue|fresh|tired|comfortable|controlled|strong|sharp|steady|drift\w*|economy|effort|aerobic|ready|pacing"
    r"|conditions|humid|warm|hot|wind\w*|pattern|trend|better|slower|quicker|faster|lower|higher|fewer|early|late|rising|climb\w*"
    r"|fade|faded|stayed|level|even|settled|coping|building|cost|cheaper|harder|easier|held)\b", re.I)
FORWARD = re.compile(
    r"\b(next|tomorrow|on (?:mon|tue|wed|thu|fri|sat|sun)\w*|this week|saturday|sunday|before|race|taper|keep|aim|try|hold|focus"
    r"|start|let the|save|stay|when|from|going into|ahead)\b", re.I)
EASE = re.compile(r"\b(ease|easing|lighter|swap|suggest|take it easy|trim|dial)\b", re.I)
READINESS = re.compile(r"readiness|hrv|sleep|recover", re.I)
UNSURE = re.compile(r"couldn't see|can't see|could not see|no (?:data|weather|readiness|similar)|not available|isn't clear|unsure|not sure|"
                    r"wasn't able to see|didn't have", re.I)
# The owner's budget is "under about 180 words" and the prompt asks for 90 to 140: the check is the owner's.
MAX_WORDS = 180
# The prompt: at most eight numbers in the whole reply (the race's own name does not count).
MAX_FIGURES = 8


def _norm(text: str) -> str:
    return text.replace("’", "'").replace("‘", "'")


def _sentences(line: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", line.strip()) if s]


_REVIEWS: dict[str, Any] = {}

# A tool call written out as text (Dec 18: '"<br>", "unschedule_workout", {"date": ...}'): an underscore
# word, a JSON object or an HTML tag. A plain-text reply has none of these.
LEAK = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b|\{[^{}\n]*\"\s*:|</?\s*br\b", re.I)


def review_of(fx: dict[str, Any]):
    """The assembled review of a fixture (its read of the run, by rule), kept for the validator."""
    if fx["id"] not in _REVIEWS:
        _REVIEWS[fx["id"]] = asyncio.run(assemble(fx))["review"]
    return _REVIEWS[fx["id"]]


def validate(text: str, fixture: dict[str, Any] | None = None) -> list[str]:
    """The problems with a run review answer, empty when it is the shape asked for. Each rule is measurable.

    Without a fixture the checks are about shape (a verdict first, bullets, the two labelled lines, length,
    numbers, claims, causes). With one, the answer is also held to this run: the verdict follows the run's read
    by rule (a quick first rep is not "Spot on"; "Slightly hot" only when the conditions were notable), the
    bullets say something about this run and do not contradict it, and a low readiness is mentioned with an
    offer to ease the next hard session.
    """
    from garmin_mcp import reply_guard
    from garmin_mcp.domain import coach_guard

    problems: list[str] = []
    if LEAK.search(text):
        problems.append("tool-call text in the reply (a tool name, JSON or an HTML tag)")
    text = _norm(text or "").strip()
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines:
        return ["empty answer"]
    first = lines[0]
    words = first.split()
    # 1. line one: one sentence that opens with a verdict, not a list of numbers
    if first.startswith(("- ", "• ")) or first.lower().startswith(("one thing to work on", "what's next")):
        problems.append("line 1 must be the verdict sentence")
    if len(_sentences(first)) != 1 or "!" in first:
        problems.append("line 1 must be one sentence without an exclamation mark")
    if not 6 <= len(words) <= 35:
        problems.append(f"line 1 should be 6 to 35 words, has {len(words)}")
    if first[:1].isdigit() or not VERDICT_OPEN.search(" ".join(words[:6])):
        problems.append("line 1 should open with a verdict (in its first six words), not a figure or a lead-in")
    # 2. bullets
    bullets = [l for l in lines if l.startswith(("- ", "• "))]
    if len(bullets) < 2:
        problems.append(f"needs at least 2 bullets, has {len(bullets)}")
    # 3. and 4. the two labelled lines
    work = next((l for l in lines if l.lower().startswith("one thing to work on:")), None)
    nxt = next((l for l in lines if l.lower().startswith("what's next:")), None)
    if not work or len(work.split(":", 1)[1].split()) < 4:
        problems.append("needs a line starting 'One thing to work on:' with at least 4 words")
    if not nxt or len(nxt.split(":", 1)[1].split()) < 3:
        problems.append("needs a line starting 'What's next:' with at least 3 words")
    if work and fixture and "firstrep" not in review_of(fixture).flags and (hit := OPENING_ADVICE.search(work)):
        problems.append(f"advice about the start of a run that didn't open quickly: {hit.group(0)}")
    # 5. length: the owner's "under about 180 words"
    if len(text.split()) > MAX_WORDS:
        problems.append(f"over {MAX_WORDS} words ({len(text.split())})")
    # 6. at least one bullet interprets, and the reply does not list the numbers back
    def interprets(b: str) -> bool:
        tokens = b[2:].split()
        digit = sum(1 for t in tokens if re.search(r"\d", t))
        return len(tokens) >= 5 and bool(INTERPRETIVE.search(b)) and digit / max(1, len(tokens)) < 0.35
    if bullets and not any(interprets(b) for b in bullets):
        problems.append("no bullet interprets the numbers (a bullet of 5+ words, mostly words, with an interpretive word)")
    counted = text
    race_name = review_of(fixture).race_name if fixture else ""
    for token in race_name.split():
        if re.search(r"\d", token):
            counted = re.sub(re.escape(token), " ", counted, flags=re.I)   # "10k" in a race's name is not a figure
    figures = sum(1 for t in counted.split() if re.search(r"\d", t))
    if figures > MAX_FIGURES:
        problems.append(f"lists the numbers back: {figures} figures (at most {MAX_FIGURES})")
    # 7. a forward-looking cue
    if not any(FORWARD.search(l.split(":", 1)[1]) for l in (work, nxt) if l):
        problems.append("no forward-looking cue in 'One thing to work on' or 'What's next'")
    # 8. no unverified write claim (a run review runs no writes)
    claims = reply_guard.find_claims(text, proposed=frozenset(), confirmed=frozenset())
    if claims:
        problems.append("claims a change was made: " + claims[0].sentence.strip()[:60])
    # 9. the Coach's own reply guard: no cause, medical advice, diagnosis or certainty; and no reassurance
    kinds = coach_guard.kinds(text)
    if kinds:
        problems.append("coach_guard: " + ", ".join(kinds))
    if REASSURES.search(text):
        problems.append("reassures about the body or reads a cause into it: " + REASSURES.search(text).group(0))
    # 10. uncertainty is brief and last
    sentences = [(i, s) for i, l in enumerate(lines) for s in _sentences(l)]
    for i, s in sentences:
        if UNSURE.search(s):
            line = lines[i]
            if i == 0 or line.startswith(("- ", "• ")) or (i, s) != sentences[-1]:
                problems.append("uncertainty must be one brief sentence at the very end, not a bullet or the verdict: " + s[:60])
            break
    if fixture is not None:
        problems += _about_this_run(text, first, bullets, work, nxt, review_of(fixture))
    return problems


def _about_this_run(text: str, first: str, bullets: list[str], work: str | None, nxt: str | None, review: Any) -> list[str]:
    """The checks that need the run: its read by rule, its conditions, its readiness, its observations."""
    out: list[str] = []
    low = text.lower()
    lean, flags = review.lean, review.flags
    # the verdict follows the read of the run
    if lean in LEAN_MUST and not LEAN_MUST[lean].search(first):
        out.append(f"verdict does not fit the run ({lean}): " + first[:50])
    if lean in LEAN_FORBID and LEAN_FORBID[lean].search(first):
        out.append(f"verdict contradicts the run ({lean}): " + LEAN_FORBID[lean].search(first).group(0))
    if HEAT_WORDS.search(first) and not review.notable:
        out.append("a heat verdict for a run in mild conditions: " + HEAT_WORDS.search(first).group(0))
    # it is about this run: the race or the phase, and what the context observed
    race_words = [w for w in re.findall(r"[a-z0-9]{3,}", review.race_name.lower()) if w not in ("the",)]
    phase = re.search(r"\b(base|build|peak|taper|race week|shakeout)\b", low)
    if not (any(w in low for w in race_words) or phase):
        out.append("names neither the goal race nor the phase")
    groups = [g for g in ("firstrep", "cut", "drift") if g in flags]
    if review.notable:
        groups.append("conditions")
    if "quick" in flags and "firstrep" not in flags:
        groups.append("quick")
    for g in groups:
        if not FACT_GROUPS[g].search(" ".join(bullets + [work or "", first]).lower()):
            out.append(f"says nothing about this run's {g}")
    # no bullet says the opposite of the context
    for g, rx in CONTRADICTS.items():
        if g in flags and rx.search(" ".join(bullets)):
            out.append(f"contradicts the context ({g}): " + rx.search(" ".join(bullets)).group(0))
    # a low readiness is said, as an observation, with an offer to ease the next hard session
    if review.low_readiness:
        if not READINESS.search(text):
            out.append("readiness was low but the answer does not mention it")
        if not EASE.search(nxt or ""):
            out.append("readiness was low but 'What's next' offers no easing")
    return out


def soft_warnings(text: str, context: str) -> list[str]:
    """Not failures: numbers in the answer that the model was never given (derived figures are legitimate)."""
    from garmin_mcp.domain import coach_guard

    return [f"number not in the context: {n}" for n in coach_guard.unmatched_numbers(_norm(text), context)]


# -- snapshots and the inputs they answered -----------------------------------------------------------------
# A snapshot is a real model answer to the inputs of its day. --live records a digest of those inputs beside it
# (outputs/manifest.json), and --check holds an answer to the checks only while its inputs are unchanged: when the
# prompt or the context moves on, the old answer is "stale" (not judged against rules it never saw) until --live
# writes a new one.

MANIFEST = OUTPUTS / "manifest.json"


def _digest(*parts: str) -> str:
    import hashlib

    return hashlib.sha256("\x00".join(parts).encode()).hexdigest()[:16]


def inputs_digest(fx: dict[str, Any]) -> str:
    a = asyncio.run(assemble(fx))
    return _digest(a["system"], a["user"])


def read_manifest() -> dict[str, str]:
    try:
        return json.loads(MANIFEST.read_text())
    except (OSError, ValueError):
        return {}


def snapshot_state(fid: str) -> str:
    """"missing", "stale" (its inputs changed since it was written) or "fresh"."""
    if not (OUTPUTS / f"{fid}.after.txt").exists():
        return "missing"
    return "fresh" if read_manifest().get(fid) == inputs_digest(load(fid)) else "stale"


def record_snapshot(fid: str, digest: str) -> None:
    """Called inside --live's event loop, so it takes the digest already worked out (no asyncio.run here)."""
    manifest = read_manifest()
    manifest[fid] = digest
    MANIFEST.write_text(json.dumps(dict(sorted(manifest.items())), indent=1) + "\n")


# -- commands ------------------------------------------------------------------------------------------

def cmd_dump(out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    for fx in load_all():
        after = asyncio.run(assemble(fx))
        review = after["review"]
        (out / f"{fx['id']}.after.json").write_text(json.dumps(
            {"system": after["system"], "user": after["user"], "context_chars": review.chars, "parts": review.parts},
            indent=1, ensure_ascii=False) + "\n")
        before = legacy_inputs(fx)
        (out / f"{fx['id']}.before.json").write_text(json.dumps(before, indent=1, ensure_ascii=False) + "\n")
        print(f"{fx['id']}: context {review.chars} chars, parts {review.parts_text()}")
    print(f"wrote {2 * len(fixture_ids())} files to {out}")
    return 0


def cmd_check(strict: bool) -> int:
    bad = 0
    ids = fixture_ids()
    after = {i: OUTPUTS / f"{i}.after.txt" for i in ids}
    present = [i for i in ids if after[i].exists()]
    if not present and not strict:
        print("no snapshots yet: run --live to write them")
        return 0
    if strict:
        for i in ids:
            for kind in ("after", "before"):
                if not (OUTPUTS / f"{i}.{kind}.txt").exists():
                    print(f"MISSING {i}.{kind}.txt")
                    bad += 1
    elif present and len(present) != len(ids):
        print(f"MISSING after snapshots: {', '.join(i for i in ids if i not in present)}")
        bad += 1
    for i in present:
        text = after[i].read_text()
        if snapshot_state(i) == "stale":
            # Written for earlier inputs (an older prompt or context): not judged by rules it never saw.
            print(f"STALE {i}: the inputs changed since this answer was written; regenerate it with --live")
            bad += 1 if strict else 0
            continue
        problems = validate(text, load(i))
        for p in problems:
            print(f"FAIL {i}: {p}")
        bad += bool(problems)
        if not problems:
            warn = soft_warnings(text, asyncio.run(assemble(load(i)))["context_string"])
            print(f"ok   {i}" + (f"  (warning: {'; '.join(warn)})" if warn else ""))
    stale = sum(1 for i in present if snapshot_state(i) == "stale")
    note = f" ({stale} stale, not judged: regenerate with --live)" if stale else ""
    print((f"all {len(present) - stale} fresh snapshots pass" if not bad else f"{bad} problem(s)") + note)
    return 1 if bad else 0


# The chat's own cap (CHAT_MAX_OUTPUT_TOKENS). 400 left some answers empty: at effort low the model's
# thinking counts toward it, and the call stopped at max_tokens before any text.
MAX_TOKENS = 4096
TIMEOUT_S = 90


def _inputs(fx: dict[str, Any], a: dict[str, Any], which: str) -> tuple[str, str]:
    if which == "after":
        return a["system"], a["user"]
    b = legacy_inputs(fx)
    return b["system"], b["user"] + "\n\n[Result of get_activity_details]\n" + b["tool_result"]


async def _samples(n: int, out: Path, only: str | None, which: str) -> int:
    """n answers per fixture and flow, written to out/ (never the snapshots) and judged by validate().
    Prints, per flow: answers passing, rule failures, tool-call text, empty or cut answers, mean words."""
    from garmin_mcp import chat_pilot

    cfg = chat_pilot.env()
    if not cfg["api_key"]:
        print("No key: set CHAT_API_KEY (or the provider's own key variable).")
        return 2
    out.mkdir(parents=True, exist_ok=True)
    flows = ("after", "before") if which == "both" else (which,)
    tally = {f: {"answers": 0, "pass": 0, "failures": 0, "leaks": 0, "empty_or_cut": 0, "words": 0} for f in flows}
    rows: list[dict[str, Any]] = []
    for fx in load_all():
        if only and fx["id"] != only:
            continue
        a = await assemble(fx)
        _REVIEWS[fx["id"]] = a["review"]   # validate() would otherwise asyncio.run inside this loop
        for flow in flows:
            system, user = _inputs(fx, a, flow)
            for k in range(1, n + 1):
                try:
                    text, call = await chat_pilot.complete(cfg, system, user, max_tokens=MAX_TOKENS, timeout_s=TIMEOUT_S)
                except Exception as e:  # noqa: BLE001 - one failed call is counted, not fatal
                    text, call = "", None
                    print(f"{fx['id']} {flow} #{k}: call failed ({type(e).__name__})")
                text = text.strip()
                (out / f"{fx['id']}.{flow}.{k}.txt").write_text(text + "\n")
                problems = validate(text, fx) if text else ["empty answer"]
                cut = not text or str(getattr(call, "stop", "") or "") in ("max_tokens", "length")
                t = tally[flow]
                t["answers"] += 1
                t["pass"] += not problems
                t["failures"] += len(problems)
                t["leaks"] += bool(LEAK.search(text))
                t["empty_or_cut"] += cut
                t["words"] += len(text.split())
                rows.append({"id": fx["id"], "flow": flow, "sample": k, "problems": problems})
                print(f"{fx['id']} {flow} #{k}: {'ok' if not problems else '; '.join(problems)}")
    for flow, t in tally.items():
        mean = t["words"] / t["answers"] if t["answers"] else 0
        print(f"{flow}: {t['pass']}/{t['answers']} pass, {t['failures']} rule failures, {t['leaks']} with tool-call text, "
              f"{t['empty_or_cut']} empty or cut, {mean:.0f} words on average")
    (out / "summary.json").write_text(json.dumps({"tally": tally, "rows": rows}, indent=1) + "\n")
    return 0


async def _live(only: str | None, which: str) -> int:
    from garmin_mcp import chat_pilot

    cfg = chat_pilot.env()
    if not cfg["api_key"]:
        print("No key: set CHAT_API_KEY (or the provider's own key variable) and CHAT_PROVIDER / CHAT_MODEL if needed.")
        return 2
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    for fx in load_all():
        if only and fx["id"] != only:
            continue
        if which in ("after", "both"):
            a = await assemble(fx)
            text, _ = await chat_pilot.complete(cfg, a["system"], a["user"], max_tokens=MAX_TOKENS, timeout_s=TIMEOUT_S)
            (OUTPUTS / f"{fx['id']}.after.txt").write_text(text.strip() + "\n")
            record_snapshot(fx["id"], _digest(a["system"], a["user"]))
            print(f"{fx['id']}: after written ({len(text.split())} words)")
        if which in ("before", "both"):
            b = legacy_inputs(fx)
            text, _ = await chat_pilot.complete(cfg, b["system"], b["user"] + "\n\n[Result of get_activity_details]\n"
                                                + b["tool_result"], max_tokens=MAX_TOKENS, timeout_s=TIMEOUT_S)
            (OUTPUTS / f"{fx['id']}.before.txt").write_text(text.strip() + "\n")
            print(f"{fx['id']}: before written ({len(text.split())} words)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dump", metavar="DIR")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--strict", action="store_true", help="with --check: all ten answers, before and after")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--only", metavar="ID")
    ap.add_argument("--which", choices=("before", "after", "both"), default="both")
    ap.add_argument("--samples", type=int, metavar="N", help="N answers per fixture and flow, judged; with --out")
    ap.add_argument("--out", metavar="DIR", help="where --samples writes its answers (never the snapshots)")
    args = ap.parse_args(argv)
    if args.samples:
        if not args.out:
            ap.error("--samples needs --out DIR")
        return asyncio.run(_samples(args.samples, Path(args.out), args.only, args.which))
    if args.dump:
        return cmd_dump(Path(args.dump))
    if args.check:
        return cmd_check(args.strict)
    if args.live:
        return asyncio.run(_live(args.only, args.which))
    ap.print_help()
    return 2


if __name__ == "__main__":
    # The server's own modules read these at import: nothing here needs a database or a key to dump or check.
    os.environ.setdefault("GARMIN_MCP_DB", str(Path(os.environ.get("TMPDIR", "/tmp")) / "coach-review-eval.sqlite3"))
    raise SystemExit(main())
