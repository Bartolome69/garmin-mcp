"""A run in the app, after it's done: the session as planned with what was run
inside it (the chart), and a few plain lines on what it shows (Nov 11).

Before a run the app draws the session's shape; after it, until now, only a
table. The chart keeps that shape and fills it: each rep inside its target
band, or for an easy run each km with heart rate against its target. The lines
(Nov 14) say how the run compares: with the last session of the same kind, on
its reps or its quicker stretch, and its easy running with the easy runs of a
month before. A line with nothing real behind it isn't written.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from . import units
from .analysis import HR_DRIFT_BPM, PACE_GRACE_S, _RESTING, _stride_steps, _weighted_hr, hr_drift, pace
from .formatting import HR_CAP_FLOOR, hr_text

WORDS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")


def _word(n: int) -> str:
    return WORDS[n] if 0 <= n < len(WORDS) else str(n)


def _list(items: Sequence[str]) -> str:
    items = list(items)
    if len(items) < 2:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _secs(lap: Mapping[str, Any] | None) -> float | None:
    """A lap's pace, seconds per km."""
    if not lap or not lap.get("metres") or not lap.get("seconds"):
        return None
    return lap["seconds"] / lap["metres"] * 1000


def _on(target: Mapping[str, Any], p: float) -> bool:
    return target["lo"] - PACE_GRACE_S <= p <= target["hi"] + PACE_GRACE_S


def _clock_secs(text: Any) -> int | None:
    """ "4:58" as 298."""
    try:
        m, sec = str(text).split(":")
        return int(m) * 60 + int(sec)
    except (ValueError, AttributeError):
        return None


def _km_rows(split_rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The run's km splits as numbers: (label, pace s/km, hr), the strides and recoveries left out."""
    out = []
    for s in split_rows or []:
        if s.get("strides") or s.get("rest") or not s.get("seconds"):
            continue
        if s.get("partial") and float(s["km"]) < 0.2:
            continue  # a few metres at the end say nothing about pace
        # The split's own pace: its km label is rounded (0.93 km reads "0.9").
        p = _clock_secs(s.get("pace")) or s["seconds"]
        out.append({"km": s["km"], "p": p, "hr": s.get("hr"), "s": s["seconds"]})
    return out


# A pace part this much quicker than the slowest paced part is the quicker stretch.
QUICK_GAP_S = 5


def quick_parts(parts: Sequence[tuple[str, bool, Mapping[str, Any] | None]]) -> list[bool]:
    """Which of a run's parts were its quicker stretch, from (kind, rep, target) for each step.

    A long run of 16 km by heart rate and 3 km at half-marathon pace has two
    "interval" steps and no reps: the 3 km is the quicker one (Nov 14: the run
    table coloured it as the steady part, and the share image called both
    "reps"). A paced step is quick when the run's other parts are set by heart
    rate or nothing, or when it's clearly quicker than the slowest paced one.
    """
    body = [i for i, (kind, rep, _) in enumerate(parts) if kind == "interval" and not rep]
    out = [False] * len(parts)
    if len(body) < 2:
        return out
    paced = [i for i in body if (parts[i][2] or {}).get("kind") == "pace"]
    steady = [i for i in body if (parts[i][2] or {}).get("kind") != "pace"]
    if not paced:
        return out
    slowest = max((parts[i][2]["lo"] + parts[i][2]["hi"]) / 2 for i in paced)
    for i in paced:
        if steady or (parts[i][2]["lo"] + parts[i][2]["hi"]) / 2 < slowest - QUICK_GAP_S:
            out[i] = True
    return out


def _quick_pairs(pairs) -> list[bool]:
    return quick_parts([(s.get("kind") or "", bool(s.get("rep")), s.get("target")) for s, _ in pairs or []])


def _work(pairs: Sequence[tuple[dict[str, Any], dict[str, Any] | None]]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """The session's reps that were run, strides apart."""
    strides = _stride_steps(pairs)
    return [(s, l) for s, l in pairs if s.get("rep") and s not in strides and l is not None and _secs(l)]


def _shared_target(work: Sequence[tuple[dict[str, Any], dict[str, Any]]]) -> dict[str, Any] | None:
    """The reps' pace target, when every rep has the same one."""
    targets = [s.get("target") for s, _ in work]
    if not targets or any(not t or t.get("kind") != "pace" for t in targets):
        return None
    first = targets[0]
    if any(abs(t["lo"] - first["lo"]) > 1 or abs(t["hi"] - first["hi"]) > 1 for t in targets):
        return None
    return first


def _main_hr_target(pairs) -> dict[str, Any] | None:
    """An easy session's heart-rate target: the target of its longest running step, when that's heart rate."""
    span = _main_hr_span(pairs)
    return span[0] if span else None


def _main_hr_span(pairs) -> tuple[dict[str, Any], float, float] | None:
    """That target, with the km of the run its step covered (from, to).

    Nov 14: a long run's 16 km set by heart rate, then 3 km at half-marathon
    pace, read as "heart rate went over 148 in km 17, 18, 19": the 148 was
    only ever the first 16 km's.
    """
    body = [(s, l) for s, l in pairs or [] if s["kind"] in ("interval", "warmup", "cooldown") and not s.get("rep") and l]
    if not body:
        return None
    step, lap = max(body, key=lambda p: p[1]["seconds"])
    target = step.get("target")
    if not target or target.get("kind") != "hr":
        return None
    start = 0.0
    for s, l in pairs:
        if s is step:
            break
        start += (l or {}).get("metres") or 0
    return target, start / 1000, (start + (lap.get("metres") or 0)) / 1000


def on_target_until(split_rows: Sequence[Mapping[str, Any]], target: Mapping[str, Any], plan_km: float,
                    word: str = "km") -> str | None:
    """Nov 22: how the planned part of a run that went on past it kept to its target, km by km.

    Heart rate counts as off above the target (under it on an easy day is fine), pace outside it.
    `word` is "mile" when the splits are miles, so the line names the same split the chart does.
    """
    what = "Heart rate" if target["kind"] == "hr" else "Pace"
    unit = "mi" if word == "mile" else "km"
    done, seen = 0.0, 0
    for k in _km_rows(split_rows):
        try:
            length = min(1.0, float(k["km"]))
        except (TypeError, ValueError):
            length = 1.0
        if done + length > plan_km + 0.05:
            break
        done += length
        if target["kind"] == "hr":
            if not k.get("hr"):
                continue
            off = k["hr"] > target["hi"] + 1
        else:
            off = not _on(target, k["p"])
        if off:
            if not seen:
                return f"{what} {'over' if target['kind'] == 'hr' else 'outside'} the target from the start."
            return f"{what} on target until {word} {k['km']}."
        seen += 1
    return f"{what} on target for the planned {plan_km:g} {unit}." if seen else None


# Nov 24: a single quick lap is a finishing kick, not strides: strides are
# drawn from two found, or from one when the plan had them.
MIN_FOUND_STRIDES = 2


def chart(pairs, after: Sequence[Mapping[str, Any]], laps: Sequence[Mapping[str, Any]],
          split_rows: Sequence[Mapping[str, Any]], plan_km: float | None = None,
          whole: Sequence[Mapping[str, Any]] | None = None, strides: Sequence[Mapping[str, Any]] = (),
          planned_strides: int = 0, aim: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """What the chart draws: the session step by step with its reps against their
    target ("steps"), or the run km by km with heart rate against an easy
    session's target ("km"). None when there's nothing to draw.

    Nov 24: the km bars cover the whole run (whole, strides and recoveries in
    their place) and the strides are drawn over them where they happened, found
    from the laps whether a workout lapped them or the runner did."""
    work = _work(pairs) if pairs else []
    if len(work) >= 2:
        return _steps_chart(pairs, after, work)
    kms = _km_rows(whole if whole else split_rows)
    if len(kms) < 2:
        return None
    # The easy range: from the step the laps lined up with, else from the plan itself.
    target = (_main_hr_target(pairs) if pairs else None) or (aim if (aim or {}).get("kind") == "hr" else None)
    parts = [{"k": "km", "s": round(k["s"]), "p": round(k["p"]), "pace": pace(round(k["p"])), "hr": k["hr"], "label": k["km"]}
             for k in kms]
    if not planned_strides and pairs:
        planned_strides = len(_stride_steps(pairs))
    shown = list(strides) if len(strides) >= (1 if planned_strides else MIN_FOUND_STRIDES) else []
    # Stride paces are per km; a person on miles has the bars by the mile (units.py), so these follow.
    per = units.per()
    parts += [{"k": "stride", "at": s["at_km"] if per == 1.0 else round(s["at_km"] / per, 2), "s": s["s"],
               "p": s["p"] if per == 1.0 or not s["p"] else round(s["p"] * per), "hr": s.get("hr")} for s in shown]
    out: dict[str, Any] = {"mode": "km", "parts": parts}
    if shown:
        out["strides"] = f"{len(shown)} \u00d7 strides"
    elif planned_strides:
        out["caption"] = "Strides not detected \u2013 lap the watch for each one next time."
    # The axis ends at the run's whole distance (Nov 22: it said "Km 0.2", its last part km).
    total = sum(l.get("metres") or 0 for l in laps) / 1000 / per
    if total:
        out["total_km"] = round(total, 1)
    # A run that went on past its plan: where the plan ended, as a count of km bars.
    # A bar counts as planned when most of it was (Nov 24: 7.9 km planned puts the
    # line after km 8, not after 7 with the eighth km tinted as extra).
    if plan_km:
        done, ends = 0.0, 0
        for k in kms:
            try:
                length = min(1.0, float(k["km"]))
            except (TypeError, ValueError):
                length = 1.0
            if done + length / 2 > plan_km + 0.05:
                break
            done += length
            ends += 1
        if 0 < ends < len(kms):
            out["plan_ends"] = ends
            out["plan_km"] = plan_km
    if target:
        out["band"] = {"kind": "hr", "lo": round(target["lo"]), "hi": round(target["hi"]),
                       "text": hr_text(target["lo"], target["hi"]).removesuffix(" bpm")}
    km_geometry(parts, out.get("band"))
    return out


# Nov 24: an easy run is judged on its effort the whole way. Under its range is
# fine on an easy day; over it is said only when it's more than this share.
EFFORT_OVER_SHARE = 0.10


def effort_verdict(whole: Sequence[Mapping[str, Any]], target: Mapping[str, Any] | None,
                   *, word: str = "km") -> str | None:
    """One line on the effort across the whole run against an easy heart-rate
    range. Effort, never anything medical. None without a range or heart rate."""
    if not target or target.get("kind") != "hr":
        return None
    kms = [k for k in _km_rows(whole) if k.get("hr")]
    if len(kms) < 2:
        return None
    lo, hi = round(target["lo"]), round(target["hi"])
    hrs = [k["hr"] for k in kms]
    low, top = min(hrs), max(hrs)
    secs = sum(k["s"] for k in kms) or 1
    over = [k for k in kms if k["hr"] > hi + 1]
    share = sum(k["s"] for k in over) / secs
    cap = lo <= HR_CAP_FLOOR
    if share > EFFORT_OVER_SHARE:
        if share >= 0.95:
            return f"Effort ran above easy the whole way: heart rate over {hi} from the start."
        start = "the start" if over[0] is kms[0] else f"{word} {over[0]['km']}"
        return f"Effort went above easy from {start}: heart rate over {hi} for about {round(share * 100)}% of the run."
    # Word joiners keep "121–138" on one line where the verdict wraps.
    dash = "\u2060\u2013\u2060"
    span = f"HR {low}" if low == top else f"HR {low}{dash}{top}"
    briefly = f", only briefly over {hi}" if over else ""
    if cap:
        return f"Stayed easy all the way. {span}{briefly or f', under your {hi} cap'}."
    if low < lo - 1:
        return f"Stayed easy all the way. {span}{briefly or f', never above your {lo}{dash}{hi} easy range'}."
    return f"Easy effort held all the way. {span}{briefly or ', inside your easy range'}."


# Where the "Planned and run" chart's bars sit, as fractions of its height (1 Dec: moved here
# from the web app's script, in 150ths of its drawing, so that every client draws the same
# chart and none of them does the arithmetic). 0 is the top. The target band runs from
# BAND_TOP to BAND_BOTTOM; the bars all stand on the floor, at 1.
BAND_TOP, BAND_BOTTOM = 34 / 150, 78 / 150
_TALLEST_REP, _SHORTEST_REP = 14 / 150, 12 / 150


def chart_geometry(parts: list[dict[str, Any]], band: Mapping[str, Any] | None) -> None:
    """Gives each part of a steps chart its width (w, its share of the session's seconds) and
    the height its bar's top edge sits at (y, 0 at the top of the chart, the floor at 1), and
    the strings a bar is labelled with (pace, hr_text). Reps sit inside the target band by
    where they landed in it, quicker higher; without a band they are scaled against the
    quickest rep and the slowest part. The rest of the session sits below the band, quicker taller."""
    floor = 1.0
    total = sum(p["s"] for p in parts) or 1
    others = [p["p"] for p in parts if p["k"] not in ("work", "stride") and p.get("p")]
    slowest = max(others + [(band["hi"] if band else 0) + 60])
    work = [p["p"] for p in parts if p["k"] == "work" and p.get("p")]
    quickest = min(work + [band["lo"] if band else 9999])
    for p in parts:
        p["w"] = round(p["s"] / total, 4)
        if p["k"] == "work":
            if not p.get("p"):
                y = floor - 10 / 150
            elif band:
                y = BAND_TOP + (p["p"] - band["lo"]) / max(band["hi"] - band["lo"], 1) * (BAND_BOTTOM - BAND_TOP)
                y = max(_TALLEST_REP, min(floor - _SHORTEST_REP, y))
            else:
                y = 24 / 150 + (p["p"] - quickest) / max(slowest - quickest, 1) * (floor - 40 / 150)
        elif p["k"] == "stride":
            y = 20 / 150 + max(0, p["p"] - 170) / 120 * 80 / 150 if p.get("p") else floor - 10 / 150
        elif not p.get("p"):
            y = floor - 8 / 150
        else:
            top = BAND_BOTTOM + 8 / 150 if band else 40 / 150
            lo = band["hi"] if band else quickest
            y = min(floor - 8 / 150, top + max(0, p["p"] - lo) / max(slowest - lo, 1) * (floor - 8 / 150 - top))
        p["y"] = round(y, 4)
        if p.get("p"):
            p["pace"] = pace(p["p"])
        if p.get("hr"):
            p["hr_text"] = f"{p['hr']} bpm"


# Where the km chart's bars and heart-rate line sit (1 Dec, moved here from the web app's script, as the
# steps chart's were): shares of the region each is drawn in, so no client does the arithmetic.
# A bar's height runs from the slowest km (plus this many s/km under it) to the quickest (this many over).
KM_BAR_UNDER_S, KM_BAR_OVER_S = 30, 20
# The heart-rate line's room: this many bpm under its lowest point (or the easy range's) and over its highest.
KM_HR_UNDER, KM_HR_OVER = 6, 4


def km_geometry(parts: list[dict[str, Any]], band: dict[str, Any] | None) -> None:
    """Gives each km part h (its bar's height, 0 to 1, quicker taller) and, where the run has heart
    rate on two or more km, hy (its heart-rate point's height, 0 to 1) and the easy range's ylo and
    yhi on band; and each stride part the bar it fell in (bar) and how far along it (frac, 0 to 1)."""
    kms = [p for p in parts if p["k"] == "km" and p.get("p")]
    if not kms:
        return
    lo, hi = min(k["p"] for k in kms) - KM_BAR_OVER_S, max(k["p"] for k in kms) + KM_BAR_UNDER_S
    for k in kms:
        k["h"] = round((hi - k["p"]) / (hi - lo), 4)
    hrs = [k for k in kms if k.get("hr")]
    if len(hrs) >= 2:
        shown = band if band and band.get("kind") == "hr" else None
        values = [k["hr"] for k in hrs] + ([shown["lo"], shown["hi"]] if shown else [])
        low, high = min(values) - KM_HR_UNDER, max(values) + KM_HR_OVER
        for k in hrs:
            k["hy"] = round((k["hr"] - low) / (high - low), 4)
        if shown:
            shown["ylo"], shown["yhi"] = round((shown["lo"] - low) / (high - low), 4), round((shown["hi"] - low) / (high - low), 4)
    lengths = []
    for k in kms:
        try:
            lengths.append(min(1.0, float(k["label"])) or 1.0)
        except (TypeError, ValueError):
            lengths.append(1.0)
    for s in parts:
        if s["k"] != "stride" or s.get("at") is None or not s.get("p"):
            continue
        done = 0.0
        for i, length in enumerate(lengths):
            if s["at"] <= done + length or i == len(lengths) - 1:
                s["bar"], s["frac"] = i, round(min(1.0, max(0.0, (s["at"] - done) / length)), 4)
                break
            done += length


def _steps_chart(pairs, after, work) -> dict[str, Any]:
    per = units.per()  # a person on miles has these paces per mile; whether a rep was on target was judged per km
    strides = _stride_steps(pairs)
    target = _shared_target(work)
    parts = []
    for step, lap in pairs:
        if lap is None or not lap.get("seconds"):
            continue
        p = _secs(lap)
        if step in strides:
            k = "stride"
        elif step.get("rep"):
            k = "work"
        elif step["kind"] in _RESTING:
            k = "rec"
        else:
            k = "easy"
        label = None
        if k == "work":
            label = f"Rep {step['rep']}"
        elif k == "easy" and lap["seconds"] >= 240 and step["kind"] != "extra":
            label = {"warmup": "Warm-up", "cooldown": "Cool-down"}.get(step["kind"], "Run")
        parts.append({"k": k, "s": round(lap["seconds"]), "p": (round(p * per) if p else None),
                      "hr": round(lap["hr"]) if lap.get("hr") else None, "label": label,
                      "on": _on(step["target"], p) if k == "work" and p and (step.get("target") or {}).get("kind") == "pace" else None})
    for lap in after or []:
        if lap.get("seconds") and _secs(lap):
            parts.append({"k": "easy", "s": round(lap["seconds"]), "p": round(_secs(lap) * per),
                          "hr": round(lap["hr"]) if lap.get("hr") else None, "label": None})
    out: dict[str, Any] = {"mode": "steps", "parts": parts}
    paces = [pace(_secs(l) * per) for _, l in work]
    if target:
        out["band"] = {"kind": "pace", "lo": round(target["lo"] * per), "hi": round(target["hi"] * per),
                       "text": f"{pace(target['lo'] * per)}–{pace(target['hi'] * per)}"}
        inside = sum(1 for _, l in work if _on(target, _secs(l)))
        n = len(work)
        lead = (f"All {_word(n)} reps inside the target" if inside == n else
                f"{_word(inside).capitalize()} of {_word(n)} reps inside the target")
        # A rep within the watch's own 2 s/km (PACE_GRACE_S) of the range counts as inside it, though its
        # shown pace can sit a second outside the shown band: when one does, the caption says so.
        lo, hi = out["band"]["lo"], out["band"]["hi"]
        if any(_on(target, _secs(l)) and not lo <= int(round(_secs(l) * per)) <= hi for _, l in work):
            lead += f", give or take {max(1, round(PACE_GRACE_S * per))} s/{units.unit()}"
        out["caption"] = f"{lead}: {_list(paces)}."
    chart_geometry(parts, out.get("band"))
    if out.get("band"):
        out["band"].update(top=round(BAND_TOP, 4), bottom=round(BAND_BOTTOM, 4))
    out["floor"] = 1.0
    return out


# -- C: what it shows -------------------------------------------------------------

# Nov 14: the lines that said what the table already showed ("Pace varied",
# "Even pacing", heart rate rep by rep) were taken out. 1 Dec: four of them are
# back, each as one plain sentence with the number that supports it, and only
# when it applies: how the reps moved against each other (fade, an opening rep
# that was too quick, even pacing) and how heart rate moved across them. The
# comparisons with earlier runs are their own lines (last_time, easy_trend).
#
# Paces are compared as whole seconds per km, as they are shown, so a sentence
# never contradicts its own numbers. Every threshold is a constant here and
# tested at its edges (tests/run_detail_test.py).

# The last rep this many s/km slower than the first: a fade.
FADE_S = 5
# Rep 1 this many s/km quicker than the mean of the others, and the quickest rep: it went out too fast.
OPENING_FAST_S = 6
# Quickest and slowest rep within this many s/km: even pacing. Set below FADE_S so even pacing never contradicts a fade.
EVEN_REPS_S = 5
# Heart-rate drift (HR_DRIFT_BPM, in analysis.py, 4 bpm): the last rep against the mean of the reps
# before it. The verdict says it too, from the same rule (analysis.hr_drift).
# At most this many rep insights on a screen.
MAX_REP_INSIGHTS = 3
# Opening-rep and evenness lines need at least this many reps; a fade needs two.
MIN_REPS_PATTERN = 3
MIN_REPS_FADE = 2


def _shown(p: float) -> int:
    """A km pace as the screens show it: whole seconds in the person's unit, rounded as pace() rounds."""
    return int(round(p * units.per()))


def rep_insights(reps: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The rep insights that apply, from the reps that were run, in order: [{n: rep number, p: s/km, hr?}].

    Each is {kind, head, text, tone, value}; value is signed: seconds per km
    for fade (last minus first), opening (first minus the others' mean) and
    evenness (slowest minus quickest), bpm for drift (the last rep minus the mean of the
    earlier ones, analysis.hr_drift). Whether one applies is judged on whole s/km, in km;
    what a sentence says is worked out from the paces as the table shows them, in the person's
    unit, so a sentence never contradicts its own numbers.
    """
    if len(reps) < MIN_REPS_FADE:
        return []
    raw = [float(r["p"]) for r in reps]
    ps = [int(round(p)) for p in raw]
    first, n = reps[0], len(reps)
    unit = units.unit()
    out: list[dict[str, Any]] = []
    rest = ps[1:]
    rest_mean = sum(rest) / len(rest)
    opening = n >= MIN_REPS_PATTERN and ps[0] <= min(rest) and rest_mean - ps[0] >= OPENING_FAST_S
    fade = ps[-1] - ps[0] >= FADE_S and not opening
    if opening:
        quick, slow = _shown(raw[0]), _shown(sum(raw[1:]) / len(raw[1:]))
        out.append({"kind": "opening", "head": "Opening rep", "tone": "note", "value": round(ps[0] - rest_mean, 1),
                    "text": f"Rep {first['n']} was the quickest: {slow - quick} s/{unit} faster than the rest on average "
                            f"({pace(quick)} against {pace(slow)})."})
    if fade:
        a, b = _shown(raw[0]), _shown(raw[-1])
        out.append({"kind": "fade", "head": "Fade", "tone": "note", "value": ps[-1] - ps[0],
                    "text": f"The last rep was {b - a} s/{unit} slower than the first ({pace(b)} against {pace(a)})."})
    with_hr = [r for r in reps if r.get("hr")]
    drift = hr_drift([r["hr"] for r in with_hr])
    if drift:
        out.append({"kind": "drift", "head": "Heart rate", "tone": "note", "value": drift,
                    "text": f"Heart rate on rep {with_hr[-1]['n']} was {with_hr[-1]['hr']}, "
                            f"{drift} bpm above the average of the reps before it."})
    if n >= MIN_REPS_PATTERN and max(ps) - min(ps) <= EVEN_REPS_S and not opening and not fade:
        lo, hi = _shown(min(raw)), _shown(max(raw))
        out.append({"kind": "evenness", "head": "Even pacing", "tone": "good", "value": max(ps) - min(ps),
                    "text": (f"Every rep ran at {pace(lo)}." if lo == hi else
                             f"Rep paces within {hi - lo} s/{unit} of each other ({pace(lo)} to {pace(hi)}).")})
    return out[:MAX_REP_INSIGHTS]


def insights(pairs, laps: Sequence[Mapping[str, Any]], split_rows: Sequence[Mapping[str, Any]],
             kind: str | None = None) -> list[dict[str, Any]]:
    """The rep insights for a run whose laps lined up with its steps; none otherwise (no steps, no reps, strides)."""
    reps = [{"n": s["rep"], "p": _secs(l), "hr": round(l["hr"]) if l.get("hr") else None} for s, l in _work(pairs or [])]
    return rep_insights(reps)


# -- C: against the last one --------------------------------------------------------

def _sum(laps: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    metres = sum(l.get("metres") or 0 for l in laps)
    if not metres:
        return None
    hr = _weighted_hr(list(laps))
    return {"km": round(metres / 1000, 1), "p": sum(l["seconds"] for l in laps) / metres * 1000,
            "hr": round(hr) if hr else None}


def figures(pairs, laps: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """What a run is compared on: its reps (pace, heart rate, km of reps) when it
    had them; a long run's quicker stretch ("part") when it had one; and its
    steady running ("steady"), for its easy pace against earlier weeks."""
    work = _work(pairs) if pairs else []
    if len(work) >= 2:
        metres = sum(l["metres"] for _, l in work)
        secs = sum(l["seconds"] for _, l in work)
        hr = _weighted_hr([l for _, l in work])
        return {"reps": len(work), "km": round(metres / 1000, 1), "p": secs / metres * 1000, "hr": round(hr) if hr else None}
    quick = _quick_pairs(pairs)
    if any(quick):
        fast = [l for (s, l), q in zip(pairs, quick) if q and l and l.get("metres")]
        calm = [l for (s, l), q in zip(pairs, quick) if not q and l and l.get("metres") and s["kind"] == "interval"]
        part, steady = _sum(fast), _sum(calm)
        if not part:
            return None
        return {**part, "part": True, **({"steady": steady} if steady and steady["km"] >= 4 else {})}
    running = [l for l in laps if l["mark"] not in _RESTING and not l.get("stride") and l.get("metres")]
    whole = _sum(running)
    if not whole or whole["km"] < 1:
        return None
    return {**whole, "steady": whole} if whole["km"] >= 4 else whole


# 1 Dec: "compared with last time" is one sentence. Two runs differ on pace when
# their displayed paces (whole s/km) are at least this far apart, and on heart rate
# when their rounded averages are at least this many bpm apart. (Until 30 Nov the
# pace rule was a strict "more than 2 s" on unrounded values, which read 3:50
# against 3:52 as "the same pace".)
COMPARE_PACE_S = 2
COMPARE_HR_BPM = 2

# What the comparison says, by how pace moved (rows) and how heart rate did (columns; None = no heart rate on one side).
_PHRASES = {
    ("quicker", "lower"): "quicker for a lower heart rate",
    ("quicker", "same"): "quicker at the same heart rate",
    ("quicker", "higher"): "quicker, with a higher heart rate",
    ("quicker", None): "quicker",
    ("same", "lower"): "the same pace for a lower heart rate",
    ("same", "same"): "much the same",
    ("same", "higher"): "the same pace with a higher heart rate",
    ("same", None): "the same pace",
    ("slower", "lower"): "slower, with a lower heart rate",
    ("slower", "same"): "slower at the same heart rate",
    ("slower", "higher"): "slower for a higher heart rate",
    ("slower", None): "slower",
}


def delta_phrase(pace_dir: str, hr_dir: str | None) -> str:
    """"quicker for a lower heart rate": how one run reads against another, from pace and heart rate directions."""
    return _PHRASES[(pace_dir, hr_dir)]


def _direction(delta: float, edge: float, words: tuple[str, str]) -> str:
    return words[0] if delta <= -edge else words[1] if delta >= edge else "same"


def last_time(this: Mapping[str, Any] | None, before: Mapping[str, Any] | None, day: str) -> dict[str, Any] | None:
    """This session against the last one like it, on what they were built round:
    the reps, or a long run's quicker stretch. Whole runs aren't compared: a
    route, a hill or a warm day moves a whole run's pace more than fitness does.

    One sentence, "3:50 at 160 bpm vs 3:52 at 166 on 25 Nov: quicker for a lower
    heart rate", with the figures it rests on. Heart rate is left out of both
    the sentence and the verdict unless both runs have it. day is "25 Nov"."""
    if not this or not before:
        return None
    if this.get("reps") and before.get("reps"):
        basis = "reps"
    elif this.get("part") and before.get("part"):
        basis = "quicker stretch"
    else:
        return None
    per = units.per()
    # Judged on the paces as shown, whole seconds per km.
    pace_dir = _direction(round(this["p"]) - round(before["p"]), COMPARE_PACE_S, ("quicker", "slower"))
    both_hr = bool(this.get("hr") and before.get("hr"))
    hr_dir = _direction(this["hr"] - before["hr"], COMPARE_HR_BPM, ("lower", "higher")) if both_hr else None

    def figure(f: Mapping[str, Any]) -> dict[str, Any]:
        return {"pace": pace(f["p"] * per), "hr": f["hr"] if both_hr else None, "km": round(f["km"] / per, 1),
                **({"reps": f["reps"]} if f.get("reps") else {})}

    now, then = figure(this), figure(before)
    # The paces in the person's unit say the first words of the sentence: heart rate only when both runs had it.
    left = now["pace"] + (" at %d bpm" % now["hr"] if both_hr else "")
    right = then["pace"] + (" at %d" % then["hr"] if both_hr else "")
    delta = round(this["p"] * per) - round(before["p"] * per)
    return {"text": f"{left} vs {right} on {day}: {delta_phrase(pace_dir, hr_dir)}", "basis": basis,
            "this": now, "before": then, "pace": pace_dir, "hr": hr_dir, "pace_delta_s": delta,
            "hr_delta": (this["hr"] - before["hr"]) if both_hr else None}


# -- C: easy running, against a month ago -----------------------------------------

# The weeks easy running is compared with: 3 to 7 weeks before this run, a four-week stretch that
# leaves out the last three, so a run is never measured against its own build-up (the web app's
# window since Nov 14, kept). Today's pace comes from the run's laps, which Garmin times in
# elapsed seconds; the runs then are read in elapsed seconds too (duration), so both sides
# of the line are on one basis.
TREND_FROM_DAYS, TREND_TO_DAYS = 49, 21
# At least this many easy runs then, each at least this long, to say anything.
TREND_MIN_RUNS, TREND_MIN_KM = 3, 4
# Garmin's own reading of a run as easy: what it trained.
EASY_LABELS = ("RECOVERY", "AEROBIC_BASE", "BASE")
# Without a label: easy when under this share of the run was in zone 3 or above.
EASY_ZONE_SHARE = 0.1
# Easy running is level on pace when within this many s/km of the easy runs then.
TREND_PACE_S = 5


def garmin_reads_easy(activity: Mapping[str, Any]) -> bool:
    """Whether Garmin itself read a run as easy: its training label (base or recovery) when it
    gives one, else time in heart-rate zones, under EASY_ZONE_SHARE of it in zone 3 or above.
    False when it says neither: an unplanned run is never taken for easy by default."""
    label = str(activity.get("trainingEffectLabel") or "").upper()
    zones = [activity.get(f"hrTimeInZone_{n}") for n in range(1, 6)]
    timed = all(isinstance(z, (int, float)) for z in zones) and sum(zones) > 0
    return label in EASY_LABELS if label else bool(timed and sum(zones[2:]) / sum(zones) < EASY_ZONE_SHARE)


def easy_then(activities: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """Easy runs from Garmin's activity list, as one pace and heart rate: runs
    Garmin read as base or recovery training (or, without its label, run mostly
    under heart-rate zone 3), with a heart rate, of 4 km or more."""
    runs = []
    for a in activities or []:
        key = str(((a.get("activityType") or {}).get("typeKey")) or "").lower()
        metres, secs, hr = float(a.get("distance") or 0), float(a.get("duration") or a.get("movingDuration") or 0), a.get("averageHR")
        if "run" not in key or "trail" in key or "treadmill" in key or not garmin_reads_easy(a):
            continue
        if metres < TREND_MIN_KM * 1000 or not secs or not hr:
            continue
        runs.append((metres, secs, float(hr), str(a.get("startTimeLocal") or "")[:10]))
    if len(runs) < TREND_MIN_RUNS:
        return None
    metres = sum(r[0] for r in runs)
    secs = sum(r[1] for r in runs)
    return {"runs": len(runs), "km": round(metres / 1000), "p": secs / metres * 1000,
            "hr": round(sum(r[2] * r[1] for r in runs) / secs), "first": min(r[3] for r in runs), "last": max(r[3] for r in runs)}


def easy_trend(steady: Mapping[str, Any] | None, then: Mapping[str, Any] | None, long_run: bool = False) -> dict[str, Any] | None:
    """Today's easy running against the easy runs of 3 to 7 weeks ago, in one line:
    pace at heart rate. direction is better (quicker for the same heart rate or
    less, or the same pace for a lower one), worse (the reverse), mixed (one went
    the good way and the other the bad) or level. Since 1 Dec the last two are said
    too, so the screen always shows how easy running compares when there are
    enough easy runs then."""
    if not steady or not then or not steady.get("hr") or steady.get("km", 0) < TREND_MIN_KM:
        return None
    dp, dh = steady["p"] - then["p"], steady["hr"] - then["hr"]
    better = (dp <= -5 and dh <= 1) or (dh <= -3 and dp <= 3)
    worse = (dp >= 5 and dh >= -1) or (dh >= 3 and dp >= -3)
    per, unit = units.per(), units.unit()  # only what is said is in the person's unit; better/worse were judged per km
    if better == worse:
        pace_dir = _direction(dp, TREND_PACE_S, ("quicker", "slower"))
        hr_dir = _direction(dh, COMPARE_HR_BPM, ("lower", "higher"))
        level = pace_dir == "same" and hr_dir == "same"
        shown_km = round(steady["km"] / per, 1)
        what = f"Your steady {shown_km:g} {unit}" if long_run else f"Today's {shown_km:g} {unit}"
        # Said in full (Dec 25): the head stands alone as the coach's take, away from the numbers it rests on.
        hr_said = {"same": "at the same heart rate"}.get(hr_dir, f"with a {hr_dir} heart rate")
        against = ("The same pace as" if pace_dir == "same" else f"{pace_dir.capitalize()} than") + " your easy runs a month ago"
        return {"head": "Easy running is steady." if level else f"{against}, {hr_said}.",
                "direction": "level" if level else "mixed", "tone": "muted",
                "text": f"{what}: {pace(steady['p'] * per)} at {steady['hr']} bpm. Your {then['runs']} easy runs 3 to 7 weeks ago "
                        f"averaged {pace(then['p'] * per)} at {then['hr']} bpm, so this run was {delta_phrase(pace_dir, hr_dir)}."}
    if better:
        tail = (f"{abs(round(dp * per))} s/{unit} quicker, for a lower heart rate" if dp <= -5 and dh <= -2
                else f"{abs(round(dp * per))} s/{unit} quicker, at the same heart rate" if dp <= -5
                else f"the same pace, {abs(dh)} bpm lower")
        head = "Easy running is getting quicker." if dp <= -5 else "Easy running is costing less."
    else:
        tail = (f"{round(dp * per)} s/{unit} slower, for a higher heart rate" if dp >= 5 and dh >= 2
                else f"{round(dp * per)} s/{unit} slower, at the same heart rate" if dp >= 5
                else f"the same pace, {dh} bpm higher")
        head = "Easy running is costing more than a month ago."
    shown_km = round(steady["km"] / per, 1)
    what = f"Your steady {shown_km:g} {unit}" if long_run else f"Today's {shown_km:g} {unit}"
    return {"direction": "better" if better else "worse", "tone": "easy" if better else "muted", "head": head,
            "text": f"{what}: {pace(steady['p'] * per)} at {steady['hr']} bpm. Your {then['runs']} easy runs 3 to 7 weeks ago "
                    f"averaged {pace(then['p'] * per)} at {then['hr']} bpm: {tail}."}
