"""What a planned run is for: a headline and a sentence or two, before it's run.

Every run has a goal, and the runner should know it. The words follow the usual
training types (easy, long, marathon pace, threshold, interval and repetition
running, as Jack Daniels sorts them, plus sub-threshold), in our own words, and
name the system each one trains. They are fixed: no model call, no number, nothing
about this runner that the session doesn't say.

The session's type (training_plan.session_type) picks the family. Its name, its
maker's note and its reps pick the kind inside it. The web app and the native app
draw the same answer (app.session_payload, native._session_view). Standard library only: the sample
plan's fixtures are built from it where Garmin's client isn't installed.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from .title_words import UNCLEAR, in_english

# key: (headline, what it does). A headline fits one line on a phone.
WORDS: dict[str, tuple[str, str]] = {
    "easy": ("Build your base while you recover.",
             "Easy running grows your aerobic base and weekly mileage with little fatigue, so your body recovers and you’re fresh for the harder days."),
    "recovery": ("Recover from the harder days.",
                 "Gentle running adds a little mileage while your legs freshen up. No pace is too slow."),
    "shakeout": ("Loosen up and stay fresh.",
                 "This run is too short to build fitness, and that’s the point. It keeps your legs moving without tiring them."),
    "run_walk": ("Build your base, with walk breaks.",
                 "The walks keep your effort easy, so you can spend longer on your feet and recover well afterwards."),
    "strides": ("Build your base, sharpen your stride.",
                "The easy running builds aerobic endurance. The strides train leg speed and running form, and are too short to add much fatigue."),
    "hill_sprints": ("Build your base, add some power.",
                     "The easy running builds aerobic endurance. The short hill sprints strengthen your legs and improve your form."),
    "medium_long": ("Add endurance between long runs.",
                    "A longer easy run adds aerobic work and weekly mileage, and gets your legs used to running when a little tired."),
    "long": ("Build the endurance to keep going.",
             "Time on your feet teaches your body to burn more fat, store more fuel and stay strong late in a race."),
    "long_fast": ("Learn to hold pace on tired legs.",
                  "Time on your feet builds your aerobic base. The faster running trains you to keep your pace when your legs are heavy and fuel is low."),
    "sub_threshold": ("Build fitness just under threshold.",
                      "Sub-threshold running, as in Norwegian singles, grows your aerobic engine with lactate kept low. You fit in more quality work and still recover quickly."),
    "threshold": ("Raise the pace you can hold.",
                  "Threshold running trains your aerobic system to clear lactate as fast as you make it. It should feel comfortably hard, like a pace you could race for about an hour."),
    "steady": ("Build your aerobic strength.",
               "Steady running sits between easy and threshold. It trains you to hold a solid pace without the fatigue of a hard session."),
    "progression": ("Practise finishing fast.",
                    "Building from easy to harder running makes your aerobic system work more as your legs tire, and teaches you patience early on."),
    "marathon_pace": ("Make marathon pace feel normal.",
                      "This trains your aerobic system to save fuel at the pace you plan to race, and teaches your legs the rhythm."),
    "race_pace": ("Get used to race pace.",
                  "Running at the pace you plan to race trains that exact effort, so it feels familiar and controlled on the day."),
    "vo2_max": ("Raise your aerobic ceiling.",
                "VO2 max reps push your heart and lungs close to their limit, so your body learns to use more oxygen."),
    "speed": ("Build speed and a better stride.",
              "Short, fast reps train your anaerobic system and your running economy, so each pace costs you less energy."),
    "hills": ("Build strength and power.",
              "Running uphill works your legs and heart hard, with less pounding than fast running on the flat."),
    "fartlek": ("Practise changing pace.",
                "Mixing fast and easy running works your aerobic system and your speed, without exact splits to hit."),
    "race": ("Put your training to the test.",
             "The runs before this one built the fitness you need. Start controlled, settle into your pace, then push."),
}

_I = re.IGNORECASE
SUB_T_RE = re.compile(r"\bsub-?\s?t\b|\bsub-?\s?threshold|norwegian|\bsingles\b", _I)
MARATHON_RE = re.compile(r"\bmp\b|(?<!half )(?<!half-)marathon pace", _I)
RACE_PACE_RE = re.compile(r"\bhmp?\b|half[- ]marathon pace|(?:race|goal|half|\b\d+k) pace", _I)
LONG_FAST_RE = re.compile(r"\bw(?:ith)? \d|fast finish|tempo|threshold|progression", _I)
SHAKEOUT_RE = re.compile(r"shake-?\s?out", _I)
RECOVERY_RE = re.compile(r"recovery", _I)
WALK_RE = re.compile(r"\bwalk", _I)
STRIDES_RE = re.compile(r"\bstrides?\b|\bpick-?ups?\b", _I)
HILL_RE = re.compile(r"\bhills?\b|\bhilly\b|uphill", _I)
SPRINT_RE = re.compile(r"\bsprints?\b", _I)
MEDIUM_LONG_RE = re.compile(r"\bmlr\b|medium[- ]long", _I)
VO2_RE = re.compile(r"\bv[o0]2", _I)
SPEED_RE = re.compile(r"\bspeed\b|\bsprints?\b|mile pace|\brepetitions?\b", _I)
# Reps of 200 to 400 m in the name: speed work when there are no steps to say more, unless the pace is 3k or 5k.
SHORT_REPS_RE = re.compile(r"\b[234]00 ?(?:m|s)\b|\d\s?[x\u00d7]\s?[234]00\b", _I)
VO2_PACE_RE = re.compile(r"\b[35]k pace", _I)
# Names that say the run is easy, or threshold. The type alone doesn't: easy is also what a run nothing is known
# about is typed, and threshold any hard steps that aren't intervals, marathon pace among them.
EASY_RE = re.compile(r"\beasy|\baerobic\b|\bendurance\b|\bbase\b|\bgentle\b|\bjog\b|\bzone ?[12]\b|\bz[12]\b", _I)
THRESHOLD_RE = re.compile(r"threshold|tempo|\bcruise\b|lactate|\blt\b|over-?unders?", _I)

_REPS_RE = re.compile(r"\d\s?[x\u00d7*]\s?\d")
# A jog of a few hundred metres is the rest between reps, not a rep.
_REST_RE = re.compile(r"\beasy \d+ ?m\b", _I)
_HARD_RE = re.compile(r"progression|\bsteady\b", _I)
_INTERVAL_RE = re.compile(r"\binterval", _I)

# Bursts this short on an easy run are strides.
STRIDE_S = 30
# Faster running in a long run has to amount to something: a few strides at the end don't.
LONG_WORK_S = 480
# Reps up to two minutes with clearly more rest than running train speed: Daniels' repetitions, whose
# rests run to two or three times the rep. On shorter rests (30/30s, 400s off 90 s) the same reps keep
# breathing high instead, which is VO2 max work.
SPEED_REP_S = 120
SPEED_REST_RATIO = 1.5
# Daniels' longest interval. Reps longer than this can't be VO2 max work.
VO2_REP_S = 300


def _reps(shape: Sequence[Mapping[str, Any]] | None) -> list[tuple[float, float | None]]:
    """Each faster part as (seconds, the recovery after it). None: no recovery known, such as one ended by the lap button.

    `shape` is training_plan.workout_shape's (k, timed) or a stored plan's (part).
    """
    parts = [(s.get("k") or s.get("part"), float(s.get("secs") or 0)) for s in shape or []]
    return [(secs, parts[i + 1][1] if i + 1 < len(parts) and parts[i + 1][0] == "rec" else None)
            for i, (kind, secs) in enumerate(parts) if kind == "work" and secs]


def _middle(values: Sequence[float]) -> float | None:
    return sorted(values)[len(values) // 2] if values else None


def _read(name: str | None, session_type: str | None) -> tuple[str, str | None]:
    """(title, type) to read a run by. A title in another language has its training words put into English, and
    those words give the type: session_type reads English only, so 이지런 10k is typed a race. None: the words disagree."""
    n = in_english(name) if session_type in RUN_TYPES else None
    if n is None:
        return name or "", session_type
    if UNCLEAR in n:
        return n, None
    if re.search(r"\blong\b", n, _I):
        return n, "long"
    hills = HILL_RE.search(n)
    reps = VO2_RE.search(n) or VO2_PACE_RE.search(n) or re.search("fartlek", n, _I) or hills
    held = (THRESHOLD_RE.search(n) or SUB_T_RE.search(n) or MARATHON_RE.search(n) or _HARD_RE.search(n)
            or (RACE_PACE_RE.search(n) and not VO2_PACE_RE.search(n)))
    easy = EASY_RE.search(n) or RECOVERY_RE.search(n) or SHAKEOUT_RE.search(n) or WALK_RE.search(n) or STRIDES_RE.search(n)
    if (reps and held) or (hills and easy):
        return n, None
    if held:
        return n, "threshold"
    if reps or _INTERVAL_RE.search(n):
        return _REST_RE.sub("", n), "intervals"
    # "6x800m, jog 400m": the easy word is the rest between the reps, so the steps say what it is.
    if easy and not (_REPS_RE.search(n) and not STRIDES_RE.search(n) and not WALK_RE.search(n)):
        return n, "easy"
    return _REST_RE.sub("", n), session_type


def kind_of(name: str | None, session_type: str | None, note: str | None = None,
            shape: Sequence[Mapping[str, Any]] | None = None) -> str | None:
    """Which of WORDS a run is, or None for a type with no purpose to state."""
    # Only what the name or the steps say. Where they don't, None: no purpose is better than a wrong one.
    n, session_type = _read(name, session_type)
    reps = _reps(shape)
    rep = _middle([secs for secs, _ in reps])
    if session_type == "race":
        return "race"
    if session_type == "long":
        fast = MARATHON_RE.search(n) or RACE_PACE_RE.search(n) or SUB_T_RE.search(n) or LONG_FAST_RE.search(n)
        if fast or sum(secs for secs, _ in reps) >= LONG_WORK_S:
            return "long_fast"
        return "medium_long" if MEDIUM_LONG_RE.search(n) else "long"
    if session_type in ("easy", "recovery"):
        if SHAKEOUT_RE.search(n):
            return "shakeout"
        if WALK_RE.search(n):
            return "run_walk"
        if HILL_RE.search(n) and SPRINT_RE.search(n):
            return "hill_sprints"
        easy = EASY_RE.search(n)
        if STRIDES_RE.search(n) or (easy and len(reps) >= 2 and rep and rep <= STRIDE_S):
            return "strides"
        if session_type == "recovery" or RECOVERY_RE.search(n):
            return "recovery"
        if MEDIUM_LONG_RE.search(n):
            return "medium_long"
        # Faster running in the steps of a run named easy is a contradiction, not an easy run.
        return "easy" if easy and sum(secs for secs, _ in reps) < LONG_WORK_S else None
    if session_type in ("threshold", "sub", "tempo"):
        # The runner reads "Threshold" in the title whichever it is (app._display), so the raw name decides.
        if session_type == "sub" or SUB_T_RE.search(f"{n} {note or ''}"):
            return "sub_threshold"
        if re.search("progression", n, _I):
            return "progression"
        if MARATHON_RE.search(n):
            return "marathon_pace"
        if RACE_PACE_RE.search(n):
            return "race_pace"
        if re.search(r"\bsteady\b", n, _I):
            return "steady"
        return "threshold" if THRESHOLD_RE.search(n) else None
    if session_type == "intervals":
        if VO2_RE.search(n):
            return "vo2_max"
        if HILL_RE.search(n):
            return "hills"
        if re.search("fartlek", n, _I):
            return "fartlek"
        if SPEED_RE.search(n):
            return "speed"
        if len(reps) < 2 or not rep:
            if VO2_PACE_RE.search(n):
                return "vo2_max"
            return "speed" if SHORT_REPS_RE.search(n) else None
        if rep > VO2_REP_S:
            return None
        if rep > SPEED_REP_S:
            return "vo2_max"
        ratio = _middle([rest / secs for secs, rest in reps if rest])
        if ratio is None:  # ended by the lap button: the rest decides, and it isn't known
            return "speed" if SHORT_REPS_RE.search(n) and not VO2_PACE_RE.search(n) else None
        return "speed" if ratio >= SPEED_REST_RATIO else "vo2_max"
    return None


RUN_TYPES = ("race", "long", "easy", "recovery", "threshold", "sub", "tempo", "intervals")
# What a run's purpose is counted as (run_purposes, run_purpose_seen): a kind, or none.
LABELS = (*WORDS, "none")


def label(name: str | None, session_type: str | None, *, sport: str | None = "run", note: str | None = None,
          shape: Sequence[Mapping[str, Any]] | None = None) -> str | None:
    """The kind of a run, "none" for a run shown no purpose, None for anything that isn't a run."""
    if "run" not in (sport or "run").lower() or session_type not in RUN_TYPES:
        return None
    return kind_of(name, session_type, note, shape) or "none"


def why_none(name: str | None, session_type: str | None, shape: Sequence[Mapping[str, Any]] | None = None) -> str:
    """Why a run has no purpose, in one of four words. Never the name itself."""
    n, read_as = _read(name, session_type)
    session_type = read_as or session_type
    if session_type in ("easy", "recovery") and EASY_RE.search(n):
        return "easy_title_fast_steps"
    if not any(float(s.get("secs") or 0) > 0 for s in shape or []):
        return "unclear_title_no_steps"
    return "unclear_title_plain_run" if session_type in ("easy", "recovery") else "unclear_title_hard_steps"


def purpose(name: str | None, session_type: str | None, *, sport: str | None = "run", note: str | None = None,
            shape: Sequence[Mapping[str, Any]] | None = None) -> dict[str, str] | None:
    """{"kind", "head", "text"} for a planned run; None for a ride, strength, a swim or anything else."""
    if "run" not in (sport or "run").lower():
        return None
    kind = kind_of(name, session_type, note, shape)
    if kind is None:
        return None
    head, text = WORDS[kind]
    return {"kind": kind, "head": head, "text": text}
