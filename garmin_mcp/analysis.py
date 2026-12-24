"""One run against the session it was meant to be: planned and run, splits, and a verdict.

For the app's analysis screen. Everything is worked out from the run's laps
and the workout's steps, by rule, so the same run always reads the same way
and nothing calls a model. The rows, the stats and the splits all come from
the same laps: the splits add up to the total time, and the reps' averages
are the averages of the rep rows.

The wording is plain and supportive, and never medical: it says what
happened against the targets, not what it means for anyone's body. A miss is
"soft", drawn in amber, never red.
"""

from __future__ import annotations

import math
import re
from typing import Any, Mapping, Sequence

from . import stream, units
from .formatting import drop_empty, hr_text, pace_bounds_clocks, step_distance

# Within this many seconds per km of a pace range still counts as on it: the
# watch's own pace alert is coarser than that.
PACE_GRACE_S = 2.0
# A drift in heart rate: the last rep's, this many bpm or more above the mean of the reps before
# it. One rule for the verdict and the rep insights (1 Dec), so the two never disagree.
HR_DRIFT_BPM = 4
# A lap this short at the end is the stub a watch adds when it's saved.
STUB_METRES = 50.0
# Kilometre splits within this spread read as even.
EVEN_SPREAD_S = 20
# A watch's automatic lap: every kilometre, or every mile set to miles. Many
# watches lap this way inside a long step too (Nov 11: a 9.5 km easy step came
# as eight 1 km laps and a 0.93, and each lap was taken for a step of its own).
AUTO_LAP_METRES = (1000.0, 1609.344)
# A step long enough for the watch to lap inside it.
LONG_STEP_METRES = 2000.0
LONG_STEP_SECONDS = 600.0
# Reps this short are strides, an easy run's add-on, not the session: shown
# as one row and kept out of the run's averages (Nov 11).
STRIDE_SECONDS = 45.0
STRIDE_METRES = 300.0

_WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
          "eleven", "twelve"]


def _word(n: int) -> str:
    return _WORDS[n] if 0 <= n < len(_WORDS) else str(n)


def hr_drift(hrs: Sequence[float]) -> int | None:
    """How many bpm the last of these heart rates (the reps', in order) is above the mean of
    the ones before it, rounded half up as heart rates are shown, when that is HR_DRIFT_BPM or
    more; None otherwise, and with fewer than two. The verdict and the rep insights both ask here."""
    if len(hrs) < 2:
        return None
    gap = math.floor(hrs[-1] - sum(hrs[:-1]) / len(hrs[:-1]) + 0.5)
    return gap if gap >= HR_DRIFT_BPM else None


def clock(seconds: float) -> str:
    """42:48, or 1:01:18 past the hour."""
    s = int(round(seconds))
    h, rest = divmod(s, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _time(seconds: float) -> str | None:
    """clock(), or None for no time at all: a lap the watch gave no duration is a missing value, never 0:00."""
    return clock(seconds) if round(seconds) > 0 else None


def pace(seconds_per_km: float | None) -> str | None:
    """4:03, a pace per km without its unit."""
    if not seconds_per_km or seconds_per_km <= 0:
        return None
    m, s = divmod(int(round(seconds_per_km)), 60)
    return f"{m}:{s:02d}"


def _lap_seconds(lap: Mapping[str, Any]) -> float:
    for key in ("duration", "movingDuration", "elapsedDuration"):
        if lap.get(key):
            return float(lap[key])
    return 0.0


def _laps(raw: Any) -> list[dict[str, Any]]:
    """Laps as metres, seconds, heart rate and Garmin's mark, the watch's save stub dropped."""
    items = raw.get("lapDTOs") if isinstance(raw, Mapping) else raw
    laps = [{"metres": float(l.get("distance") or 0), "seconds": _lap_seconds(l),
             "hr": float(l["averageHR"]) if l.get("averageHR") else None,
             "mark": str(l.get("intensityType") or "").lower()}
            for l in items or [] if isinstance(l, Mapping)]
    if len(laps) > 1 and laps[-1]["metres"] < STUB_METRES and laps[-1]["seconds"] < 30:
        laps.pop()
    return laps


def _target(step: Mapping[str, Any]) -> dict[str, Any] | None:
    key = ((step.get("targetType") or {}).get("workoutTargetTypeKey") or "").lower()
    one, two = step.get("targetValueOne"), step.get("targetValueTwo")
    if not (one and two):
        return None
    if key == "pace.zone":
        quick, slow = sorted((1000.0 / float(one), 1000.0 / float(two)))
        return {"kind": "pace", "lo": quick, "hi": slow}
    if key == "heart.rate.zone":
        lo, hi = sorted((float(one), float(two)))
        return {"kind": "hr", "lo": lo, "hi": hi}
    return None


def _amount(step: Mapping[str, Any]) -> str | None:
    cond = ((step.get("endCondition") or {}).get("conditionTypeKey") or "").lower()
    value = float(step.get("endConditionValue") or 0)
    if cond == "distance" and value:
        return step_distance(value)
    if cond == "time" and value:
        return f"{int(value)} s" if value < 120 else f"{int(value // 60)} min"
    return None


def _size(step: Mapping[str, Any]) -> dict[str, float]:
    """How long a step was planned: {"metres": ...} or {"seconds": ...}, or nothing."""
    cond = ((step.get("endCondition") or {}).get("conditionTypeKey") or "").lower()
    value = float(step.get("endConditionValue") or 0)
    if cond == "distance" and value:
        return {"metres": value}
    if cond == "time" and value:
        return {"seconds": value}
    return {}


def planned_steps(workout: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The steps the watch ran, repeats unrolled, each with its kind, target and rep number."""
    out: list[dict[str, Any]] = []
    rep = 0

    def walk(steps: Sequence[Mapping[str, Any]], in_repeat: bool) -> None:
        nonlocal rep
        for step in sorted(steps or [], key=lambda s: s.get("stepOrder") or 0):
            if step.get("type") == "RepeatGroupDTO" or step.get("numberOfIterations"):
                for _ in range(int(step.get("numberOfIterations") or step.get("endConditionValue") or 1)):
                    walk(step.get("workoutSteps") or [], True)
                continue
            kind = ((step.get("stepType") or {}).get("stepTypeKey") or "interval").lower()
            if kind == "other":
                kind = "interval"
            number = None
            if kind == "interval" and in_repeat:
                rep += 1
                number = rep
            out.append({"kind": kind, "target": _target(step), "amount": _amount(step), "rep": number,
                        **_size(step)})

    for segment in (workout or {}).get("workoutSegments") or []:
        walk(segment.get("workoutSteps") or [], False)
    return out


# What a lap's mark can stand for. Garmin often leaves a rep unmarked
# ("active"), so an unmarked lap fits any step; a marked one only its own kind.
_FITS = {"warmup": {"warmup"}, "cooldown": {"cooldown"}, "recovery": {"recovery", "rest"},
         "rest": {"recovery", "rest"}, "interval": {"interval"}}
_RESTING = ("recovery", "rest")


def _fits(step: Mapping[str, Any], lap: Mapping[str, Any]) -> bool:
    mark = lap.get("mark") or ""
    return mark in ("", "active") or step["kind"] in _FITS.get(mark, {step["kind"]})


def _joined(laps: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Several laps as one: their distance and time together, heart rate by time."""
    # Laps of one other recording of the session keep whose they are (outing_pairs).
    of = {l.get("of") for l in laps}
    return {"metres": sum(l["metres"] for l in laps), "seconds": sum(l["seconds"] for l in laps),
            "hr": _weighted_hr(laps), "mark": laps[0].get("mark", ""),
            **({"of": laps[0]["of"]} if len(of) == 1 and None not in of else {})}


def _take(step: Mapping[str, Any], laps: Sequence[Mapping[str, Any]], i: int
          ) -> tuple[dict[str, Any] | None, int]:
    """The lap (or the joined laps) the watch recorded for a step, from laps[i], and how many it used.

    A long step the watch lapped every km inside: its km laps, and the shorter
    one that ended it, are the step, joined."""
    lap = laps[i] if i < len(laps) else None
    used = 1 if lap is not None else 0
    if lap is not None and _long(step) and _auto(lap):
        j = i + 1
        # Nov 22: up to the step's own length. A 12 km easy run run on to
        # 14.2 km took every km lap, and read the whole run as the 12 km.
        while j < len(laps) and _auto(laps[j]) and _fits(step, laps[j]) and not _reached(step, laps[i:j]):
            j += 1
        if j < len(laps) and _fits(step, laps[j]) and _nearer(step, laps[i:j], laps[j]):
            j += 1
        used = j - i
        lap = _joined(laps[i:j]) if used > 1 else lap
    return lap, used


def _paired(steps: list[dict[str, Any]], laps: list[dict[str, Any]]
            ) -> tuple[list[tuple[dict[str, Any], dict[str, Any] | None]], list[dict[str, Any]]] | None:
    """Each step with the lap the watch recorded for it, step by step, or None when they don't line up.

    A structured workout laps once per step. What the watch adds is handled
    as it happens on a real run: running on after the last step makes more
    laps (Nov 1, 0.46 km after a 4.5 km cool-down), returned apart as the
    run on; stopping early leaves steps with no lap, which say so. A lap whose mark contradicts its step (a lap pressed by hand mid
    rep shifts every one after it) means the two don't line up, and guessing
    would put the wrong numbers against a target, so nothing is paired here
    (pairing() then tries the looser pass, which sets such a lap aside).
    """
    if not steps or not laps:
        return None
    pairs: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    i = 0
    for step in steps:
        lap = laps[i] if i < len(laps) else None
        if lap is not None and not _fits(step, lap):
            return None
        lap, used = _take(step, laps, i)
        pairs.append((step, lap))
        i += used
    return pairs, laps[i:]


def _auto(lap: Mapping[str, Any]) -> bool:
    return any(abs(lap["metres"] - m) <= m * 0.012 for m in AUTO_LAP_METRES)


def _long(step: Mapping[str, Any]) -> bool:
    return (step.get("metres") or 0) >= LONG_STEP_METRES or (step.get("seconds") or 0) >= LONG_STEP_SECONDS


def _reached(step: Mapping[str, Any], have: Sequence[Mapping[str, Any]]) -> bool:
    """Whether a long step's km laps so far already make the length it was planned to be."""
    if step.get("metres"):
        return sum(l["metres"] for l in have) >= step["metres"] * 0.99
    if step.get("seconds"):
        return sum(l["seconds"] for l in have) >= step["seconds"] - 15
    return False


def _nearer(step: Mapping[str, Any], have: Sequence[Mapping[str, Any]], last: Mapping[str, Any]) -> bool:
    """Whether the lap after a long step's km laps is the step's own last part:
    taking it brings the step nearer the length it was planned to be."""
    for key, unit in (("metres", "metres"), ("seconds", "seconds")):
        want = step.get(key)
        if want:
            got = sum(l[unit] for l in have)
            return abs(got + last[unit] - want) < abs(got - want)
    return False


# -- Laps that don't line up with the steps (1 Dec) ------------------------------------
# A lap pressed by hand mid-rep splits a rep in two and shifts every lap after
# it. The strict pass (_paired) refuses that; this looser one sets a lap that
# contradicts its step aside as an extra lap, and joins a short lap with the
# laps after it when that brings a sized step nearer its plan. It is tried only
# when the strict pass fails, so every run that pairs strictly reads as it did.
#
# Laps set aside in a row, and in all (the larger of this and a third of the steps).
EXTRA_IN_A_ROW = 2
MIN_EXTRA_LAPS = 2
# A sized step whose lap is under this share of its size takes the laps after it too,
# up to this many laps in all, while each brings the total nearer its size.
JOIN_BELOW = 0.85
MAX_JOINED = 3
# A distance step's lap this far from its planned length (as a share of it) means
# the laps and the steps don't line up after all, and nothing is paired.
LENGTH_SLACK = 0.35

# What an extra lap is paired with: a step of its own that asks for nothing.
_EXTRA_STEP = {"kind": "extra", "target": None, "amount": None, "rep": None}


def _step_label(step: Mapping[str, Any]) -> str:
    if step.get("rep"):
        return f"rep {step['rep']}"
    return {"warmup": "the warm-up", "cooldown": "the cool-down", "recovery": "the recovery",
            "rest": "the recovery"}.get(step["kind"], "the run")


def _loose(steps: Sequence[dict[str, Any]], laps: Sequence[dict[str, Any]]
           ) -> tuple[list[tuple[dict[str, Any], dict[str, Any] | None]], list[dict[str, Any]], int,
                      list[tuple[dict[str, Any], int]]] | None:
    """(pairs, the laps after the last step, extra laps, [(step, laps joined)]), or None."""
    pairs: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    joins: list[tuple[dict[str, Any], int]] = []
    extras, i = 0, 0
    allowed = max(MIN_EXTRA_LAPS, len(steps) // 3)
    for step in steps:
        row = 0
        while i < len(laps) and not _fits(step, laps[i]):
            row, extras = row + 1, extras + 1
            if row > EXTRA_IN_A_ROW or extras > allowed:
                return None
            pairs.append((dict(_EXTRA_STEP), laps[i]))
            i += 1
        lap, used = _take(step, laps, i)
        i += used
        want = next(((k, step[k]) for k in ("metres", "seconds") if step.get(k)), None)
        if lap is not None and want and lap[want[0]] < want[1] * JOIN_BELOW:
            parts, k = [lap], i
            while len(parts) < MAX_JOINED and k < len(laps) and _fits(step, laps[k]):
                have = sum(p[want[0]] for p in parts)
                if abs(have + laps[k][want[0]] - want[1]) >= abs(have - want[1]):
                    break
                parts.append(laps[k])
                k += 1
            if len(parts) > 1:
                lap, i = _joined(parts), k
                joins.append((step, len(parts) - 1))
        # The laps must be about the length the steps asked for, or they are not those steps.
        if lap is not None and step.get("metres") and abs(lap["metres"] - step["metres"]) > step["metres"] * LENGTH_SLACK:
            return None
        pairs.append((step, lap))
    return pairs, list(laps[i:]), extras, joins


def pairing(steps: Sequence[dict[str, Any]], laps: Sequence[dict[str, Any]]
            ) -> tuple[list[tuple[dict[str, Any], dict[str, Any] | None]], list[dict[str, Any]], dict[str, Any]]:
    """How a run's laps line up with its workout's steps: (pairs, the laps after the last step, alignment).

    alignment.status is "matched" (every lap where its step expects it), "loose"
    (an extra lap set aside, or laps joined: with a note saying which) or
    "none" (the laps and the steps don't line up: no pairs, and the run reads
    as it was recorded). Never invents a step.
    """
    strict = _paired(list(steps), list(laps))
    if strict:
        return strict[0], strict[1], {"status": "matched", "extra_laps": 0, "joined": 0}
    found = _loose(steps, laps) if steps and laps else None
    if not found:
        return [], [], {"status": "none", "extra_laps": 0, "joined": 0,
                        "note": "The laps didn't line up with the planned steps, so this run is shown as it was recorded."}
    pairs, after, extras, joins = found
    notes = []
    if len(joins) == 1:
        step, more = joins[0]
        notes.append(f"{_word(more + 1).capitalize()} laps were joined to make {_step_label(step)}.")
    elif joins:
        notes.append(f"{_word(len(joins)).capitalize()} steps were made from joined laps.")
    if extras:
        notes.append("1 extra lap isn't part of the plan." if extras == 1 else f"{extras} extra laps aren't part of the plan.")
    return pairs, after, {"status": "loose", "extra_laps": extras, "joined": sum(m for _, m in joins),
                          "note": " ".join(notes)}


# -- A session saved as several recordings (Dec 24) -------------------------------------
# The run saved after the last rep, the cool-down recorded on its own. The main recording is
# lined up with the steps as any run is; the others are put where they belong around it.

def other_laps(raw_laps: Any, activity_id: Any) -> list[dict[str, Any]]:
    """Another recording's laps, each saying whose it is. A plain run's laps are marked as work or not
    by habit of the watch, which says nothing about the step it was: only a recording with recoveries
    or a warm-up or cool-down of its own keeps its marks."""
    laps = _laps(raw_laps)
    keep = _structured(laps)
    return [{**l, "of": str(activity_id), "mark": l["mark"] if keep else ""} for l in laps]


def _structured(laps: Sequence[Mapping[str, Any]]) -> bool:
    marks = {l.get("mark") for l in laps}
    return "interval" in marks and bool(marks & {"recovery", "rest", "warmup", "cooldown"})


def outing_pairs(steps: Sequence[dict[str, Any]], before: Sequence[Sequence[dict[str, Any]]], lead: Sequence[dict[str, Any]],
                 after: Sequence[Sequence[dict[str, Any]]]
                 ) -> tuple[list[tuple[dict[str, Any], dict[str, Any] | None]], list[dict[str, Any]], dict[str, Any]]:
    """pairing(), for a session saved as several recordings: the main one's laps, and those run before and after it.

    A run before it is the warm-up when the main one started without one; a run after it is the cool-down when the
    main one stopped before it, or the rest of the reps when it was run as a workout too. Either tops up a step it was
    cut short of. Anything else is shown as run beside the plan, never against a target.
    """
    early = [l for part in before for l in part]
    head: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    if early and len(steps) > 1 and steps[0]["kind"] == "warmup" and lead and not (
            lead[0]["mark"] == "warmup" or lead[0]["mark"] in ("", "active") and _loose(steps, lead)):
        pairs, over, alignment = pairing(steps[1:], lead)
        if pairs:
            head, early = [(steps[0], _joined(early))], []
    if not head:
        pairs, over, alignment = pairing(steps, lead)
    if not pairs:
        return pairs, over, alignment
    pairs, over = list(pairs), list(over)

    def top_up(i: int | None, laps: Sequence[dict[str, Any]]) -> bool:
        step, lap = pairs[i] if i is not None else (None, None)
        if lap is None or step.get("rep") or not _nearer(step, [lap], _joined(laps)):
            return False
        pairs[i] = (step, _joined([lap, *laps]))
        return True

    if early:
        first = next((i for i, (s, _) in enumerate(pairs) if s["kind"] not in (*_RESTING, "extra")), None)
        if not top_up(first, early):
            head = [(dict(_EXTRA_STEP), _joined(early))]
    for laps in after:
        if not laps:
            continue
        running = [i for i, (s, _) in enumerate(pairs) if s["kind"] not in (*_RESTING, "extra")]
        left = next((i for i in running if pairs[i][1] is None), None)
        last = running[-1] if running else None
        rest = _loose([s for s, _ in pairs[left:]], laps) if left is not None and _structured(laps) else None
        if rest and any(l is not None for s, l in rest[0] if s["kind"] != "extra"):
            pairs[left:] = rest[0]
            over += rest[1]
        elif last is not None and pairs[last][1] is None and pairs[last][0]["kind"] == "cooldown":
            pairs[last] = (pairs[last][0], _joined(laps))
        elif over or not top_up(last, laps):
            over += laps
    return head + pairs, over, alignment


def _stride_steps(pairs: Sequence[tuple[dict[str, Any], dict[str, Any] | None]]) -> list[dict[str, Any]]:
    """The reps that are strides: two or more, each short, in a run that has a
    longer running part as well. Empty when the reps are the session."""
    reps = [s for s, _ in pairs if s.get("rep")]
    if len(reps) < 2 or not any(s["kind"] in ("interval", "warmup", "cooldown") and not s.get("rep") for s, _ in pairs):
        return []

    def short(step: Mapping[str, Any], lap: Mapping[str, Any] | None) -> bool:
        if step.get("seconds"):
            return step["seconds"] <= STRIDE_SECONDS
        if step.get("metres"):
            return step["metres"] <= STRIDE_METRES
        return lap is not None and lap["seconds"] <= STRIDE_SECONDS

    return reps if all(short(s, l) for s, l in pairs if s.get("rep")) else []


# Nov 24: strides found from the laps themselves, however they were lapped:
# as a workout's steps or by pressing the lap button. A lap is a stride when
# it's short (10 to 40 s, or under 200 m) and clearly quicker than the run.
FOUND_STRIDE_S = (10, 40)
FOUND_STRIDE_M = (30, 200)
FOUND_STRIDE_QUICKER = 0.85


def found_strides(laps: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Each stride-like lap with where it fell in the run: at_km is its middle."""
    total_m = sum(l["metres"] for l in laps)
    total_s = sum(l["seconds"] for l in laps)
    if not total_m or not total_s:
        return []
    usual = total_s / total_m * 1000
    out: list[dict[str, Any]] = []
    walked = 0.0
    for lap in laps:
        m, t = lap["metres"], lap["seconds"]
        p = t / m * 1000 if m else None
        short = FOUND_STRIDE_S[0] <= t <= FOUND_STRIDE_S[1] or FOUND_STRIDE_M[0] <= m < FOUND_STRIDE_M[1]
        quick = p is not None and m >= FOUND_STRIDE_M[0] and p <= usual * FOUND_STRIDE_QUICKER
        # A lap the workout's stride step took counts however quick it was, but
        # never a long one: a missed step can pair a whole km with a stride.
        if p and short and (lap.get("stride") or quick):
            out.append(drop_empty({"at_km": round((walked + m / 2) / 1000, 3), "p": round(p), "s": round(t),
                                   "hr": round(lap["hr"]) if lap.get("hr") else None}))
        walked += m
    return out


def whole_km(laps: Sequence[Mapping[str, Any]], recording: Any = None, unit_m: float = 1000.0) -> list[dict[str, Any]]:
    """Km splits over the whole run, strides and recoveries in their place: the
    chart's bars, with the strides drawn over them where they happened."""
    flat = [{**l, "mark": "active", "stride": False} for l in laps]
    return [r for r in splits(flat, stream.parse_stream(recording) if recording else None, unit_m)
            if not r.get("strides") and not r.get("rest")]


def _weighted_hr(laps: Sequence[Mapping[str, Any]]) -> float | None:
    timed = [(l["hr"], l["seconds"]) for l in laps if l.get("hr") and l.get("seconds")]
    total = sum(t for _, t in timed)
    return sum(h * t for h, t in timed) / total if total else None


def _miss(target: Mapping[str, Any] | None, lap: Mapping[str, Any]) -> tuple[str | None, str | None]:
    """(the note, which way) when a lap missed its target; (None, None) on it."""
    if not target:
        return None, None
    if target["kind"] == "pace":
        if not lap["metres"]:
            return None, None
        p = lap["seconds"] / lap["metres"] * 1000
        if p > target["hi"] + PACE_GRACE_S:
            return f"{round(p - target['hi'])} s/km slower than range", "slow"
        if p < target["lo"] - PACE_GRACE_S:
            return f"{round(target['lo'] - p)} s/km quicker than range", "quick"
        return None, None
    hr = lap.get("hr")
    if hr and hr > target["hi"] + 1:
        return f"HR {round(hr - target['hi'])} over range", "high"
    return None, None


def _target_text(target: Mapping[str, Any] | None) -> str | None:
    if not target:
        return None
    if target["kind"] == "pace":
        return f"{pace(target['lo'])}–{pace(target['hi'])}"
    return hr_text(target["lo"], target["hi"])


_LABELS = {"warmup": "Warm up", "cooldown": "Cool down", "interval": "Run"}


def _rows(pairs: list[tuple[dict[str, Any], dict[str, Any] | None]], after: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Planned and run, one row per step in the order it was run, then anything run after the last step.

    Recoveries are compact rows (1 Dec), and a lap the workout never asked for
    (set aside by pairing()) a compact "Extra lap" row where it was run. A
    recovery that wasn't run is left out; any other step that wasn't says so.
    """
    body = [s for s, _ in pairs if s["kind"] == "interval" and not s["rep"]]
    strides = _stride_steps(pairs)
    rows = []
    for step, lap in pairs:
        if step["kind"] == "extra":
            if lap and lap["seconds"]:
                # A run of its own that counts with the session (Dec 24) isn't a stray lap.
                own = lap.get("of")
                rows.append(drop_empty({"label": "Also run" if own else "Extra lap", "kind": "extra", "compact": True,
                                        "note": step_distance(lap["metres"], km_fmt=".1f") if own else "Not part of the plan",
                                        "activity_id": own,
                                        "duration": _time(lap["seconds"]),
                                        "pace": pace(lap["seconds"] / lap["metres"] * 1000) if lap["metres"] else None,
                                        "hr": round(lap["hr"]) if lap.get("hr") else None}))
            continue
        if step["kind"] in _RESTING:
            # The recoveries between strides are inside the strides row.
            if strides or lap is None or not lap["seconds"]:
                continue
            rows.append(drop_empty({"label": "Recovery", "kind": "recovery", "compact": True, "amount": step["amount"],
                                    "duration": _time(lap["seconds"]),
                                    "pace": pace(lap["seconds"] / lap["metres"] * 1000) if lap["metres"] else None,
                                    "hr": round(lap["hr"]) if lap.get("hr") else None}))
            continue
        if strides and step in strides:
            if step is strides[0]:
                rows.append(_strides_row([(s, l) for s, l in pairs if s in strides]))
            continue
        if step["rep"]:
            label = f"Rep {step['rep']}"
        elif step["kind"] == "interval" and len(body) > 1:
            label = f"Part {body.index(step) + 1}"
        else:
            label = _LABELS.get(step["kind"], "Run")
        if lap is None:
            rows.append(drop_empty({"label": label, "kind": step["kind"], "rep": step["rep"], "note": "Not run",
                                    "target": _target_text(step["target"])}))
            continue
        note, way = _miss(step["target"], lap)
        planned = step["amount"] or f"{lap['metres'] / 1000:.1f} km"
        if lap.get("of") and step.get("metres") and abs(lap["metres"] - step["metres"]) > step["metres"] * 0.05:
            # A cool-down saved on its own is rarely the planned length: what was run of it (Dec 24).
            ran = step_distance(lap["metres"], km_fmt=".1f")
            same = ran.split()[-1] == planned.split()[-1]
            planned = f"{ran.split()[0] if same else ran} of {planned}"
        rows.append(drop_empty({
            "label": label,
            "kind": step["kind"],
            "rep": step["rep"],
            "note": note or planned,
            # The planned amount on its own, and the miss on its own (1 Dec): the note is one or the other.
            "amount": planned,
            "miss_text": note,
            "duration": _time(lap["seconds"]),
            "soft": bool(note) or None,
            "miss": way,
            "target": _target_text(step["target"]),
            "pace": pace(lap["seconds"] / lap["metres"] * 1000) if lap["metres"] else None,
            "hr": round(lap["hr"]) if lap.get("hr") else None,
            # Recorded on its own: the run this row opens (Dec 24).
            "activity_id": lap.get("of"),
            "_lap": lap,
            "_target": step["target"],
        }))
    # Laps after the last step: running on until the watch was saved. Their
    # own row with no target, since the workout asked for nothing there.
    lap = _joined(after) if after else None
    if lap and lap["metres"] >= STUB_METRES:
        rows.append(drop_empty({
            "label": "Ran on", "kind": "extra", "note": f"{lap['metres'] / 1000:.1f} km after the workout",
            "duration": _time(lap["seconds"]),
            "pace": pace(lap["seconds"] / lap["metres"] * 1000),
            "hr": round(lap["hr"]) if lap.get("hr") else None,
            "activity_id": lap.get("of"),
        }))
    return rows


def _strides_row(pairs: Sequence[tuple[dict[str, Any], dict[str, Any] | None]]) -> dict[str, Any]:
    """The strides as one row: how many and how long, their pace range and each one's pace."""
    run = [l for _, l in pairs if l is not None and l["metres"] and l["seconds"]]
    planned = pairs[0][0].get("amount") or ""
    note = f"{len(pairs)} \u00d7 {planned}" if planned else f"{len(pairs)} strides"
    if not run:
        return drop_empty({"label": "Strides", "kind": "strides", "note": f"{note}, not run"})
    paces = [l["seconds"] / l["metres"] * 1000 for l in run]
    hr = _weighted_hr(run)
    # The pace column has room for one pace: their average. The range goes
    # with the count, beside each stride's bar.
    spread = f"{pace(min(paces))}\u2013{pace(max(paces))}" if len(paces) > 1 else None
    together = sum(l["seconds"] for l in run) / sum(l["metres"] for l in run) * 1000
    return drop_empty({
        "label": "Strides", "kind": "strides", "note": f"{note} \u00b7 {spread}" if spread else note,
        "pace": pace(together),
        "duration": _time(sum(l["seconds"] for l in run)),
        "hr": round(hr) if hr else None,
        # Each stride's pace, in order, for the row's little chart, and how tall each bar is drawn
        # (a percentage, quicker taller) so no client works it out.
        "spark": [round(p) for p in paces],
        "spark_h": [round(35 + 65 * (max(map(round, paces)) - round(p)) / max(max(map(round, paces)) - min(map(round, paces)), 1)) for p in paces],
        "_strides": run,
    })


def _from_recording(columns: Mapping[str, Any] | None, laps: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]] | None:
    """The running between the recoveries, sample by sample, from the watch's recording.

    Pieces are scaled to the laps' own running distance and time, so splits
    made from them add up to the same totals as the laps. None when there is
    no recording or it doesn't cover the run.
    """
    distance = (columns or {}).get("sumDistance")
    seconds = (columns or {}).get("sumDuration") or (columns or {}).get("sumElapsedDuration")
    heart = (columns or {}).get("directHeartRate") or []
    if not distance or not seconds or not laps:
        return None
    bounds, at = [], 0.0
    for lap in laps:
        # Strides go apart from the km, like the recoveries.
        bounds.append((at, at + lap["metres"], "stride" if lap.get("stride") else lap["mark"]))
        at += lap["metres"]
    pieces, previous = [], None
    for i, (d, t) in enumerate(zip(distance, seconds)):
        if d is None or t is None:
            continue
        if previous is None:
            previous = (d, t)
            continue
        dd, dt = d - previous[0], t - previous[1]
        middle = (d + previous[0]) / 2
        previous = (d, t)
        if dd <= 0 or dt <= 0:
            continue
        mark = next((m for a, b, m in bounds if a <= middle < b), bounds[-1][2])
        if mark in _RESTING or mark == "stride":
            continue
        pieces.append({"metres": dd, "seconds": dt, "hr": heart[i] if i < len(heart) else None, "mark": mark})
    want_m = sum(l["metres"] for l in laps if l["mark"] not in _RESTING and not l.get("stride"))
    want_s = sum(l["seconds"] for l in laps if l["mark"] not in _RESTING and not l.get("stride"))
    got_m, got_s = sum(p["metres"] for p in pieces), sum(p["seconds"] for p in pieces)
    if not pieces or not got_s or not want_m or abs(got_m - want_m) > 0.1 * want_m:
        return None
    for piece in pieces:
        piece["metres"] *= want_m / got_m
        piece["seconds"] *= want_s / got_s
    return pieces


def _each(seconds: float) -> str:
    """How long each stride was: "20 s", or "1:05" past a minute."""
    return f"{round(seconds)} s" if seconds < 60 else clock(seconds)


def splits(laps: Sequence[Mapping[str, Any]], columns: Mapping[str, Any] | None = None,
           unit_m: float = 1000.0) -> list[dict[str, Any]]:
    """Kilometre splits, with the recoveries as one row of their own.

    From the watch's recording where there is one, so each kilometre is its
    own pace. Without one, pace is taken as even within each lap, which reads
    a long warm-up as five identical kilometres. Times are whole seconds
    that add up exactly: each split is the difference of rounded running
    totals, so rounding never drifts the sum.

    unit_m is the length of a split: a kilometre, or a mile (units.MILE_M) for the
    run screen of a person on miles, where each pace is per mile to match.
    """
    strides = [l for l in laps if l.get("stride")]
    running = _from_recording(columns, laps) or [l for l in laps if l["mark"] not in _RESTING and not l.get("stride")]
    resting = [l for l in laps if l["mark"] in _RESTING]
    out: list[dict[str, Any]] = []
    total_m = sum(l["metres"] for l in running)
    if total_m <= 0:
        return out
    marks: list[float] = []
    mark, walked, clock_s = unit_m, 0.0, 0.0
    beats: list[list[tuple[float, float]]] = [[]]
    for lap in running:
        start_m, start_t = walked, clock_s
        speed = lap["metres"] / lap["seconds"] if lap["seconds"] else 0
        walked += lap["metres"]
        clock_s += lap["seconds"]
        cursor_t = start_t
        while speed and walked >= mark - 0.01 and mark <= total_m + 0.01:
            at = start_t + (mark - start_m) / speed
            beats[-1].append((lap.get("hr") or 0, at - cursor_t))
            marks.append(at)
            beats.append([])
            cursor_t = at
            mark += unit_m
        beats[-1].append((lap.get("hr") or 0, clock_s - cursor_t))
    ends = list(marks)
    if total_m - len(marks) * unit_m > 1:
        ends.append(clock_s)
    elif ends:
        # A last kilometre a metre or so short still ends where the run did.
        ends[-1] = clock_s
    previous = 0
    for i, end in enumerate(ends):
        this = int(round(end)) - previous
        previous = int(round(end))
        weighted = [(h, t) for h, t in beats[i] if h and t > 0]
        hr = sum(h * t for h, t in weighted) / sum(t for _, t in weighted) if weighted else None
        partial = i == len(marks)
        metres = total_m - len(marks) * unit_m if partial else unit_m
        out.append(drop_empty({
            "km": f"{metres / unit_m:.1f}" if partial else str(i + 1),
            "time": _time(this),
            "seconds": this,
            "pace": pace(this / metres * unit_m),
            "hr": round(hr) if hr else None,
            "partial": partial or None,
        }))
    stride_secs = 0
    if strides:
        # The strides as one row, after the km: Nov 11's six 20 s strides read
        # as a 0.5 km split at 3:45 when they were counted in with the km.
        stride_secs = int(round(sum(l["seconds"] for l in strides)))
        metres = sum(l["metres"] for l in strides)
        quick = min(l["seconds"] / l["metres"] * 1000 for l in strides if l["metres"])
        hr = _weighted_hr(strides)
        out.append(drop_empty({
            "km": "Strides",
            "time": _time(stride_secs),
            "seconds": stride_secs,
            # As the partial km reads ("4:37 (4:58 /km)"): their pace, then how many and how long.
            "pace": f"{pace(stride_secs / metres * unit_m)} ({len(strides)} \u00d7 {_each(stride_secs / len(strides))})",
            "fastest": pace(quick * unit_m / 1000),
            "hr": round(hr) if hr else None,
            "strides": True,
        }))
    if resting:
        secs = int(round(sum(l["seconds"] for l in laps))) - previous - stride_secs
        metres = sum(l["metres"] for l in resting)
        if secs > 0:
            out.append(drop_empty({
                "km": "Recoveries",
                "time": _time(secs),
                "seconds": secs,
                "pace": f"{clock(secs)} for {metres / unit_m:.1f} {'mi' if unit_m != 1000.0 else 'km'}",
                "hr": round(_weighted_hr(resting)) if _weighted_hr(resting) else None,
                "rest": True,
            }))
    return out


# Nov 22: a run that went on past its plan by this much, and by this share of
# it, leads with what was run: its title, its verdict and the chart say so.
EXTRA_MIN_METRES = 500.0
# Run types judged on their effort against an easy heart-rate range (Nov 24).
EFFORT_KINDS = ("easy", "recovery", "long")
EXTRA_MIN_SHARE = 0.05


def _planned_metres(steps: Sequence[Mapping[str, Any]]) -> float | None:
    """The session's planned distance, when every step of it is set by distance."""
    if not steps or any(not s.get("metres") for s in steps):
        return None
    return sum(s["metres"] for s in steps)


# Nov 24: a session set mostly by distance, with a few steps set by time or the
# lap button (8 km easy + strides: 7.5 km, then 6 x 20 s, each recovery to the
# lap button), has a planned distance too, estimated as the plan card does. Only
# when the steps set by distance make up this much of it, so a run set by time
# never leads with a guess.
ABOUT_MIN_SHARE = 0.85


def _planned_metres_about(steps: Sequence[Mapping[str, Any]],
                          workout: Mapping[str, Any] | None) -> tuple[float | None, bool]:
    """The planned distance and whether it's an estimate: exact when every step is
    set by distance, else the plan's estimate when distance sets most of it."""
    exact = _planned_metres(steps)
    if exact or not workout:
        return exact, False
    # A warm-up, cool-down or run to the lap button is the runner's to stretch:
    # nothing to have gone past. Only recoveries between reps can be open.
    if any(not s.get("metres") and not s.get("seconds") and s.get("kind") not in ("recovery", "rest") for s in steps):
        return None, False
    set_m = sum(s.get("metres") or 0 for s in steps)
    if not set_m:
        return None, False
    from .plan import planned_distance_m

    estimate = planned_distance_m(dict(workout))
    if not estimate or estimate < set_m or set_m / estimate < ABOUT_MIN_SHARE:
        return None, False
    return estimate, True


def _planned_seconds(steps: Sequence[Mapping[str, Any]]) -> float | None:
    """Its planned time, when every step is set by time."""
    if not steps or any(not s.get("seconds") for s in steps):
        return None
    return sum(s["seconds"] for s in steps)


def _one_target(steps: Sequence[Mapping[str, Any]], reps: bool) -> dict[str, Any] | None:
    """The one target the running steps share (the reps' when reps), or None when they differ."""
    pick = [s for s in steps if (bool(s.get("rep")) if reps else s["kind"] in ("interval", "warmup", "cooldown") and not s.get("rep"))]
    targets = [s["target"] for s in pick if s.get("target")]
    if not targets:
        return None
    t = targets[0]
    same = all(o["kind"] == t["kind"] and abs(o["lo"] - t["lo"]) < 1 and abs(o["hi"] - t["hi"]) < 1 for o in targets)
    return t if same else None


def _target_short(t: Mapping[str, Any]) -> str:
    """A target as the stats row writes it under the number: 5:15–5:40, or 120–145."""
    if t["kind"] == "pace":
        return f"{pace(t['lo'])}\u2013{pace(t['hi'])}"
    return hr_text(t["lo"], t["hi"]).removesuffix(" bpm")


def _extra(planned_m: float | None, total_m: float, about: bool = False) -> dict[str, Any] | None:
    """How far past its planned distance a run went, when it's far enough to lead with."""
    if not planned_m or total_m - planned_m < max(EXTRA_MIN_METRES, planned_m * EXTRA_MIN_SHARE):
        return None
    ran, planned = round(total_m / 1000, 1), round(planned_m / 1000, 1)
    # From the rounded figures, so the screen's sums add up: 14.2 - 12 = 2.2.
    return drop_empty({"planned_km": planned, "ran_km": ran, "extra_km": round(ran - planned, 1),
                       "about": about or None})


def _extra_verdict(extra: Mapping[str, float], verdict: str, rows: list[dict[str, Any]], laps: list[dict[str, Any]],
                   split_rows: list[dict[str, Any]], target: Mapping[str, Any] | None) -> str:
    """A run longer than planned: that first, then how the planned part went."""
    first = f"Ran {extra['extra_km']:g} km longer than planned."
    if any(r.get("rep") for r in rows):
        return f"{first} {verdict}"
    from .run_view import on_target_until

    until = on_target_until(split_rows, target, extra["planned_km"]) if target else None
    if until:
        return f"{first} {until}"
    total_m, total_s = sum(l["metres"] for l in laps), sum(l["seconds"] for l in laps)
    hr = _weighted_hr(laps)
    avg = f"Averaged {pace(total_s / total_m * 1000)} /km" if total_m else None
    if avg and hr:
        avg += f" at {round(hr)} bpm"
    return f"{first} {avg}." if avg else first


def _verdict(rows: list[dict[str, Any]], laps: list[dict[str, Any]], kind: str | None,
             split_rows: list[dict[str, Any]]) -> str:
    """One or two plain sentences on how the run went against its targets."""
    stride = next((r for r in rows if r.get("kind") == "strides"), None)
    if stride:
        return _with_strides(rows, stride, kind)
    # 1 Dec: a session stopped part way says what was done of what was planned.
    planned_reps = [r for r in rows if r.get("rep")]
    ran_reps = [r for r in planned_reps if r.get("_lap")]
    if len(planned_reps) >= 2 and 0 < len(ran_reps) < len(planned_reps):
        return _partial_verdict(planned_reps, ran_reps)
    reps = [r for r in rows if r.get("rep") and r.get("_target")]
    if len(reps) >= 2:
        on = [r for r in reps if not r.get("soft")]
        n = len(reps)
        if len(on) == n:
            first = f"Hit {'both' if n == 2 else 'all ' + _word(n)} reps on target."
        elif not on:
            ways = {r.get("miss") for r in reps}
            way = "quicker" if ways == {"quick"} else "slower" if ways == {"slow"} else None
            first = f"The reps ran {way} than the target range." if way else "The reps landed outside the target range."
        else:
            first = f"{_word(len(on)).capitalize()} of {_word(n)} reps on target."
        hrs = [r["hr"] for r in reps if r.get("hr")]
        if len(hrs) >= 2:
            drift = hr_drift(hrs)
            if drift:
                return f"{first} The last one drifted {drift} bpm higher."
            return f"{first} Heart rate held steady across them."
        return first
    targeted = [r for r in rows if r.get("_target") and r["kind"] == "interval"]
    if len(targeted) >= 2:
        on = sum(not r.get("soft") for r in targeted)
        n = len(targeted)
        if on == n:
            return f"{'Both' if n == 2 else 'All ' + _word(n)} parts on target."
        return f"{_word(on).capitalize()} of {_word(n)} parts on target."
    total_m = sum(l["metres"] for l in laps)
    total_s = sum(l["seconds"] for l in laps)
    whole = [s["seconds"] for s in split_rows if not s.get("partial") and not s.get("rest")]
    even = len(whole) >= 3 and max(whole) - min(whole) <= EVEN_SPREAD_S
    hr = _weighted_hr(laps)
    if len(targeted) == 1:
        row = targeted[0]
        if not row.get("soft"):
            head = "Easy and even." if kind in ("easy", "recovery") and even else (
                "On target and even from start to finish." if even else "On target overall.")
        elif row.get("miss") == "quick":
            head = f"Quicker than planned, by about {row['note'].split(' ')[0]} s/km."
            if kind in ("easy", "recovery"):
                head += " Easy days do their job best kept easy."
            return head
        elif row.get("miss") == "slow":
            return f"A little slower than planned, by about {row['note'].split(' ')[0]} s/km."
        else:
            return f"On pace, with heart rate {row['note'].replace('HR ', '')}."
        return f"{head} Heart rate averaged {round(hr)}." if hr else head
    if not total_m:
        return f"{clock(total_s)} of training." if total_s else "Recorded."
    line = f"{total_m / 1000:.1f} km at {pace(total_s / total_m * 1000)} /km"
    return f"{line}, heart rate averaging {round(hr)}." if hr else f"{line}."


def _partial_verdict(planned: list[dict[str, Any]], ran: list[dict[str, Any]]) -> str:
    """"Ran three of four reps, all on target." What was done of what was planned, and how
    the reps that were run went. No judgement words: the table says which were not run."""
    head = f"Ran {_word(len(ran))} of {_word(len(planned))} reps"
    targeted = [r for r in ran if r.get("_target")]
    if targeted:
        on, n = sum(not r.get("soft") for r in targeted), len(targeted)
        if on == n:
            how = "on target" if n == 1 else "both on target" if n == 2 else "all on target"
        elif not on:
            how = "not on target" if n == 1 else "none on target"
        else:
            how = f"{_word(on)} on target"
        head += f", {how}"
    head += "."
    hrs = [r["hr"] for r in ran if r.get("hr")]
    drift = hr_drift(hrs)
    return f"{head} The last one drifted {drift} bpm higher." if drift else head


def _with_strides(rows: list[dict[str, Any]], stride: Mapping[str, Any], kind: str | None) -> str:
    """An easy run with strides: the run itself first, from its own laps, then
    the strides in a few words. The strides are an add-on, never the verdict."""
    main = [r for r in rows if r.get("_lap") and r["kind"] in ("interval", "warmup", "cooldown") and not r.get("rep")]
    laps = [r["_lap"] for r in main]
    metres, seconds = sum(l["metres"] for l in laps), sum(l["seconds"] for l in laps)
    hr = _weighted_hr(laps)
    part = f"{metres / 1000:.1f} km at {pace(seconds / metres * 1000)}" if metres else None
    part = f"{part}, heart rate {round(hr)}" if part and hr else part
    misses = [r for r in main if r.get("soft")]
    easy = kind in ("easy", "recovery")
    if not part:
        head = "Run as planned."
    elif misses and misses[0].get("miss") == "quick":
        head = f"Quicker than planned: {part}." + (" Easy days do their job best kept easy." if easy else "")
    elif misses and misses[0].get("miss") == "high":
        head = f"Heart rate above the target: {part}."
    elif misses:
        head = f"A little slower than planned: {part}."
    elif any(r.get("_target") for r in main):
        head = f"On target. {'Easy ' if easy else ''}{part}."
    else:
        head = f"{'Easy ' if easy else ''}{part}."
    spark = stride.get("spark") or []
    if not spark:
        return head
    return f"{head} {_word(len(spark)).capitalize()} strides, fastest {pace(min(spark))}."


def _short(rows: list[dict[str, Any]], total_m: float, total_s: float) -> str | None:
    """The verdict in a few words, for the Done today row."""
    reps = [r for r in rows if r.get("rep") and r.get("_target")]
    if len(reps) >= 2:
        on, n = sum(not r.get("soft") for r in reps), len(reps)
        return (f"{'both' if n == 2 else 'all ' + _word(n)} reps on target" if on == n
                else f"{_word(on)} of {_word(n)} reps on target")
    if total_m:
        return f"{total_m / 1000:.1f} km at {pace(total_s / total_m * 1000)} /km"
    return clock(total_s) if total_s else None


_PACE_TOKEN = re.compile(r"\b(\d{1,2}):(\d{2})\b")
_PACE_RANGE = re.compile(r"^\d{1,2}:\d{2}[\u2013-]\d{1,2}:\d{2}$")


def _mi_pace(text: Any) -> Any:
    """A pace written per km (4:03), per mile; anything that isn't one as it is."""
    if not isinstance(text, str):
        return text
    return _PACE_TOKEN.sub(lambda m: pace((int(m.group(1)) * 60 + int(m.group(2))) * units.KM_PER_MI), text)


def _mi_stat(stat: Mapping[str, Any]) -> dict[str, Any]:
    """A stat tile for a person on miles: the distance in mi, a per-km pace per mile, with what was planned beside it."""
    label = str(stat.get("l") or "")
    out = dict(stat)
    if label == "km":
        try:
            out["v"], out["l"] = f"{float(stat['v']) / units.KM_PER_MI:.1f}", "mi"
        except (KeyError, TypeError, ValueError):
            pass
    elif label.startswith("/km"):
        out["v"], out["l"] = _mi_pace(stat.get("v")), "/mi" + label[3:]
        if stat.get("plan") and _PACE_TOKEN.search(str(stat["plan"])):
            out["plan"] = _mi_pace(stat["plan"])
    return out


def _mile_clocks(lo: float, hi: float) -> str:
    """A planned pace from its raw seconds per km, rounded once per mile."""
    fast, slow = pace_bounds_clocks(lo, hi)
    return f"{fast}–{slow}" if fast != slow else fast


def _mi_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """A planned-and-run row for a person on miles: its pace, a pace target, and a strides row's pace range."""
    out = dict(row)
    if out.get("pace"):
        out["pace"] = _mi_pace(out["pace"])
    raw = out.get("_target")
    if isinstance(raw, Mapping) and raw.get("kind") == "pace" and raw.get("lo") and raw.get("hi"):
        # From the stored speed, not from a clock already rounded per km.
        out["target"] = _mile_clocks(float(raw["lo"]), float(raw["hi"]))
    elif isinstance(out.get("target"), str) and _PACE_RANGE.match(out["target"]):
        out["target"] = _mi_pace(out["target"])
    if out.get("kind") == "strides" and isinstance(out.get("note"), str):
        out["note"] = re.sub(r"\d{1,2}:\d{2}[\u2013-]\d{1,2}:\d{2}", lambda m: _mi_pace(m.group(0)), out["note"])
    return out


def analyse(workout: Mapping[str, Any] | None, raw_laps: Any, kind: str | None = None,
            recording: Any = None, story: bool = False, before: Sequence[Sequence[dict[str, Any]]] = (),
            after: Sequence[Sequence[dict[str, Any]]] = ()) -> dict[str, Any]:
    """The analysis screen's numbers for one run, against its workout when it has one.

    With story, also the run screen's chart and its lines on what the run shows
    (run_view), and the figures it's compared on with the last one like it.

    before and after: the laps (other_laps) of the session's other recordings, when it was
    saved as several (Dec 24). The totals and splits cover them all; recording is then theirs
    joined (stream.join). The reps are still the reps.
    """
    lead = _laps(raw_laps)
    laps = [l for part in before for l in part] + lead + [l for part in after for l in part]
    total_m = sum(l["metres"] for l in laps)
    total_s = sum(l["seconds"] for l in laps)
    steps = planned_steps(workout) if workout else []
    # How the laps line up with the steps: strictly where they do, looser where a lap was
    # pressed by hand, and not at all where they can't be made to (1 Dec).
    pairs_, after_, alignment = outing_pairs(steps, before, lead, after) if steps and laps else ([], [], None)
    paired = (pairs_, after_) if pairs_ else None
    rows = _rows(*paired) if paired else []
    # Stride laps go apart in the splits, as one row.
    for r in rows:
        for lap in r.get("_strides") or []:
            lap["stride"] = True
    split_rows = splits(laps, stream.parse_stream(recording) if recording else None)
    reps = [r["_lap"] for r in rows if r.get("rep") and r.get("_lap")]
    not_run = [r["label"] for r in rows if r.get("note") == "Not run"]
    completion = ({"status": "partial", "reps_done": len(reps), "reps_planned": sum(1 for r in rows if r.get("rep")),
                   "not_run": not_run} if not_run else None)
    planned_m, about = _planned_metres_about(steps, workout)
    planned_s = _planned_seconds(steps)
    # Nov 24: from the workout, not the lap pairing: a run whose watch never
    # lapped at the end of the plan (laps every km to 9.1, then the strides) went
    # on past it all the same.
    extra = _extra(planned_m, total_m, about) if workout else None
    # Four tiles, or three when one has nothing to say: no heart rate (or no distance for a
    # pace) leaves its tile out, never a dash (1 Dec).
    has_hr = any(l.get("hr") for l in laps)
    if len(reps) >= 2:
        rep_m = sum(l["metres"] for l in reps)
        rep_s = sum(l["seconds"] for l in reps)
        rep_hr = _weighted_hr(reps)
        tiles = [{"v": f"{total_m / 1000:.1f}", "l": "km"} if total_m else None, {"v": clock(total_s), "l": "time"} if total_s else None,
                 {"v": pace(rep_s / rep_m * 1000), "l": "/km reps"} if rep_m and pace(rep_s / rep_m * 1000) else None,
                 {"v": str(round(rep_hr)), "l": "bpm reps"} if rep_hr else None]
    else:
        hr = _weighted_hr(laps)
        tiles = [{"v": f"{total_m / 1000:.1f}", "l": "km"} if total_m else None, {"v": clock(total_s), "l": "time"} if total_s else None,
                 {"v": pace(total_s / total_m * 1000), "l": "/km avg"} if total_m and pace(total_s / total_m * 1000) else None,
                 {"v": str(round(hr)), "l": "bpm avg"} if hr else None]
    # Nov 22: what was planned, in small grey under each number, where the plan set it.
    aim = _one_target(steps, reps=len(reps) >= 2)
    # Nov 24: the planned distance is said once, in the header ("Planned about
    # 7.9 km · ran 2.5 km extra"), not again under the km; an easy run's range
    # reads as its easy range.
    aim_word = "easy range" if kind in EFFORT_KINDS and len(reps) < 2 else "planned"
    plan_lines = [None,
                  f"{clock(planned_s)} planned" if planned_s else None,
                  f"{_target_short(aim)} {aim_word}" if aim and aim["kind"] == "pace" else None,
                  f"{_target_short(aim)} {aim_word}" if aim and aim["kind"] == "hr" else None]
    stats = []
    for tile, line in zip(tiles, plan_lines):
        if tile:
            stats.append({**tile, **({"plan": line} if line else {})})
    verdict = _verdict(rows, laps, kind, split_rows)
    if extra:
        verdict = _extra_verdict(extra, verdict, rows, laps, split_rows, _one_target(steps, reps=False))
    # Nov 24: an easy run with a heart-rate range is judged on its effort the
    # whole way, never on its distance: the screen's header says that.
    from .run_view import effort_verdict

    whole = whole_km(laps, recording) if len(reps) < 2 else []
    easy_aim = _one_target(steps, reps=False) if steps else None
    effort = effort_verdict(whole, easy_aim) if kind in EFFORT_KINDS and len(reps) < 2 else None
    if effort:
        verdict = effort
    short = _short(rows, total_m, total_s)
    # What is drawn, for a person on miles (Nov 30): the splits, the chart's bars and where the plan ended, by
    # the mile. The effort line is said again from those mile splits, so it names the same mile the chart does.
    shown_splits, shown_whole, shown_plan = split_rows, whole, (extra or {}).get("planned_km")
    if units.miles():
        columns = stream.parse_stream(recording) if recording else None
        shown_splits = splits(laps, columns, units.MILE_M)
        shown_whole = whole_km(laps, recording, units.MILE_M) if len(reps) < 2 else []
        shown_plan = shown_plan / units.KM_PER_MI if shown_plan else shown_plan
        stats = [_mi_stat(t) for t in stats]
        if aim and aim.get("kind") == "pace" and aim.get("lo") and aim.get("hi"):
            body = _mile_clocks(float(aim["lo"]), float(aim["hi"]))
            for tile in stats:
                if str(tile.get("l") or "").startswith("/mi") and tile.get("plan"):
                    tile["plan"] = f"{body} {aim_word}"
        # From the metres, not from the km tile's rounded figure (8.8 km is 5.4 mi, not 5.5).
        if stats and stats[0]["l"] == "mi":
            stats[0]["v"] = f"{total_m / units.MILE_M:.1f}"
        # "until km 8" names a kilometre. Said again from the mile splits, it names that mile.
        # "Ran N km longer" stays in km: the app's miles pass turns that figure, and does not turn "mi".
        aim_for_extra = _one_target(steps, reps=False) if steps else None
        if extra and not effort and aim_for_extra and not any(r.get("rep") for r in rows) and shown_plan:
            from .run_view import on_target_until

            until = on_target_until(shown_splits, aim_for_extra, shown_plan, word="mile")
            if until:
                verdict = f"Ran {extra['extra_km']:g} km longer than planned. {until}"
        rows = [_mi_row(r) for r in rows]
        if effort:
            shown_effort = effort_verdict(shown_whole, easy_aim, word="mile")
            if shown_effort:
                verdict = shown_effort
    told: dict[str, Any] = {}
    if story:
        from . import run_view

        pairs, after = paired if paired else ([], [])
        planned_strides = len(_stride_steps([(st, None) for st in steps])) if steps else 0
        told = {"chart": run_view.chart(pairs, after, laps, shown_splits, plan_km=shown_plan,
                                        whole=shown_whole, strides=found_strides(laps) if len(reps) < 2 else [],
                                        planned_strides=planned_strides, aim=easy_aim),
                "insights": run_view.insights(pairs, laps, split_rows, kind) or None,
                "figures": run_view.figures(pairs, laps)}
    # The quicker stretch of a run without reps (a long run's half-marathon-pace
    # finish), for its colour in the table: one rule with the run screen's figures.
    from .run_view import quick_parts
    for r, q in zip(rows, quick_parts([(r.get("kind") or "", bool(r.get("rep")), r.get("_target")) for r in rows])):
        if q:
            r["quick"] = True
    for r in rows:
        r.pop("_lap", None)
        r.pop("_target", None)
        r.pop("_strides", None)
    return drop_empty({
        "verdict": verdict,
        "short": short,
        "stats": stats,
        "planned_and_run": rows or None,
        "extra": extra,
        "matched": bool(paired) or None,
        "has_hr": has_hr,
        "completion": completion,
        "alignment": alignment,
        "splits": shown_splits or None,
        "km": round(total_m / 1000 / units.per(), 1),
        "seconds": int(round(total_s)),
        **told,
    })
