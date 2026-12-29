"""What runners at a given finish time typically train, for Goal confidence.

One table. Each row is a finish time at a standard distance, the average week over the main
build that usually goes with it, the longest run, and where the figures come from. They are
typical ranges, never requirements: the screen says "typically", and a runner under them is
not told they can't race.

SOURCED rows sit on a figure a study reports. ASSUMED rows are a coach's judgement, with a
wider range, either because the evidence is thin (5K and 10K have very little) or because the
row lies between two figures that are sourced. Nothing here claims a cause: every source is
observational.

Between rows and between distances the ranges are interpolated, and past the ends they are
held. The long run is also kept under plan_builder's own caps, in km and in time on feet, so
this never asks for a longer run than a Daash plan would.

Pure: no reads, no clock.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from . import plan_builder
from .domain.paces import riegel

SOURCES: dict[str, dict[str, str]] = {
    "muniz": {
        "title": "Muniz-Pumares et al., Sports Medicine 2025",
        "url": "https://doi.org/10.1007/s40279-024-02137-7",
        "what": "119,452 runners in the 16 weeks before 151,813 marathons: 45 km a week on average, about 107 km "
                "for finishers between 2:00 and 2:30, more than three times the slowest group.",
    },
    "doherty": {
        "title": "Doherty et al., Journal of Science and Medicine in Sport 2020",
        "url": "https://pubmed.ncbi.nlm.nih.gov/31704026/",
        "what": "85 studies pooled: more weekly distance and a longer longest run go with a faster marathon. "
                "About 44 km a week goes with a 4:00 finish.",
    },
    "fokkema": {
        "title": "Fokkema et al., Scandinavian Journal of Medicine & Science in Sports 2020",
        "url": "https://doi.org/10.1111/sms.13725",
        "what": "997 half marathon and marathon runners. Marathon: under 40 km a week or no run of 25 km went with "
                "slower finishes, over 65 km a week with faster ones. Half: over 32 km a week, or a run longer than "
                "21 km, went with faster ones.",
    },
    "vickers": {
        "title": "Vickers and Vertosick, BMC Sports Science, Medicine and Rehabilitation 2016",
        "url": "https://doi.org/10.1186/s13102-016-0052-y",
        "what": "2,303 recreational runners: the usual race-time formula holds up to the half marathon, and is ten "
                "minutes or more too fast for about half of marathon runners.",
    },
}
ASSUMED = "Coaching assumption"


@dataclass(frozen=True)
class Row:
    seconds: int                    # the finish time this row is for
    week: tuple[float, float]       # km a week, averaged over the main build
    long: tuple[float, float]       # the longest run, km, before plan_builder's caps
    sources: tuple[str, ...]        # SOURCES keys; empty for an assumption
    note: str

    @property
    def assumed(self) -> bool:
        return not self.sources


def _t(h: int, m: int) -> int:
    return h * 3600 + m * 60


TABLE: dict[str, tuple[Row, ...]] = {
    "marathon": (
        Row(_t(2, 15), (92, 122), (30, 35), ("muniz",), "The 2:00 to 2:30 group averaged about 107 km a week"),
        Row(_t(2, 45), (65, 100), (28, 34), (), "Between the 2:15 and 4:00 rows"),
        Row(_t(3, 15), (50, 78), (27, 33), (), "Between the 2:15 and 4:00 rows; over 65 km went with faster finishes (Fokkema)"),
        Row(_t(4, 0), (37, 52), (25, 31), ("doherty", "fokkema"), "About 44 km a week for 4:00; under 25 km long went with slower"),
        Row(_t(4, 45), (28, 44), (23, 30), ("muniz",), "The slowest group ran under a third of the fastest group's 107 km"),
        Row(_t(5, 45), (20, 38), (19, 29), (), "Little data on slower finishers"),
    ),
    "half": (
        Row(_t(1, 10), (65, 105), (18, 24), (), "Little data by finish time"),
        Row(_t(1, 25), (46, 78), (17, 23), (), "Little data by finish time"),
        Row(_t(1, 50), (30, 46), (16, 22), ("fokkema",), "Over 32 km a week, or a run past 21 km, went with faster finishes"),
        Row(_t(2, 5), (20, 34), (15, 21), ("fokkema",), "The middle group ran 20 to 32 km a week, 15 to 21 km long"),
        Row(_t(2, 45), (14, 28), (12, 19), (), "Little data on slower finishers"),
    ),
    "10k": (
        Row(_t(0, 32), (55, 95), (13, 18), (), "Little data by finish time"),
        Row(_t(0, 40), (35, 62), (12, 17), (), "Little data by finish time"),
        Row(_t(0, 50), (23, 42), (10, 15), (), "Little data by finish time"),
        Row(_t(1, 0), (16, 32), (8, 13), (), "Little data by finish time"),
        Row(_t(1, 20), (11, 24), (7, 11), (), "Little data by finish time"),
    ),
    "5k": (
        Row(_t(0, 16), (48, 88), (11, 16), (), "Little data by finish time"),
        Row(_t(0, 20), (28, 54), (9, 14), (), "Little data by finish time"),
        Row(_t(0, 25), (18, 35), (7, 11), (), "Little data by finish time"),
        Row(_t(0, 30), (12, 26), (5, 9), (), "Little data by finish time"),
        Row(_t(0, 40), (8, 18), (4, 7), (), "Little data by finish time"),
    ),
}
# Training to finish, with no time in mind.
FINISH: dict[str, Row] = {
    "marathon": Row(0, (26, 44), (24, 30), ("fokkema",), "No run of 25 km went with slower finishes"),
    "half": Row(0, (16, 30), (14, 19), ("fokkema",), "The middle group's longest run was 15 to 21 km"),
    "10k": Row(0, (10, 22), (7, 11), (), "Enough to cover the distance comfortably"),
    "5k": Row(0, (7, 16), (4, 7), (), "Enough to cover the distance comfortably"),
}
# Easy pace against marathon pace, as plan_builder.Paces sets it: used for the long run's time on feet.
EASY_OVER_MARATHON = 60
# How far a runner's own past builds move the typical range, by how many there are.
PERSONAL_WEIGHT = {1: 0.25, 2: 0.40, 3: 0.55}
# And how far past builds may be stretched when the goal is quicker than they were.
PERSONAL_STRETCH = 0.10


def _mix(a: tuple[float, float], b: tuple[float, float], t: float) -> tuple[float, float]:
    return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


def _row_at(dist: str, seconds: float) -> tuple[tuple[float, float], tuple[float, float], set[str], bool]:
    """The table at one standard distance and any finish time: interpolated, and held past either end."""
    rows = TABLE[dist]
    if seconds <= rows[0].seconds:
        return rows[0].week, rows[0].long, set(rows[0].sources), rows[0].assumed
    for a, b in zip(rows, rows[1:]):
        if seconds <= b.seconds:
            t = (seconds - a.seconds) / (b.seconds - a.seconds)
            return _mix(a.week, b.week, t), _mix(a.long, b.long, t), {*a.sources, *b.sources}, a.assumed or b.assumed
    return rows[-1].week, rows[-1].long, set(rows[-1].sources), rows[-1].assumed


def _around(km: float) -> list[tuple[str, float]]:
    """The standard distances either side of km, with each one's share (on a log scale)."""
    known = sorted(plan_builder.DISTANCES.items(), key=lambda x: x[1])
    if km <= known[0][1]:
        return [(known[0][0], 1.0)]
    for (a, a_km), (b, b_km) in zip(known, known[1:]):
        if km <= b_km:
            t = math.log(km / a_km) / math.log(b_km / a_km)
            return [(d, s) for d, s in ((a, 1 - t), (b, t)) if s > 0.01]
    return [(known[-1][0], 1.0)]


def long_cap(km: float, easy_pace: float) -> float:
    """The longest run plan_builder would plan: its caps in km and in time, between distances too."""
    return sum(share * min(plan_builder.LONG_CAP_KM[d], plan_builder.LONG_CAP_MIN[d] * 60 / easy_pace)
               for d, share in _around(km))


def typical(km: float, seconds: float | None, easy_pace: float | None = None,
            past: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """The average week and the longest run that usually go with this finish time (None: with finishing).

    easy_pace is the runner's own (seconds per km), used only when there is no finish time to work the long run's
    time on feet from. `past` are the runner's own builds for the distance (personal()).
    """
    week = (0.0, 0.0)
    long = (0.0, 0.0)
    sources: set[str] = set()
    assumed = False
    for dist, share in _around(km):
        if seconds:
            w, r, said, guess = _row_at(dist, riegel(seconds, km, plan_builder.DISTANCES[dist]))
        else:
            row = FINISH[dist]
            w, r, said, guess = row.week, row.long, set(row.sources), row.assumed
        week = (week[0] + w[0] * share, week[1] + w[1] * share)
        long = (long[0] + r[0] * share, long[1] + r[1] * share)
        sources |= said
        assumed = assumed or guess
    if seconds:
        easy = riegel(seconds, km, plan_builder.DISTANCES["marathon"]) / plan_builder.DISTANCES["marathon"] + EASY_OVER_MARATHON
    else:
        easy = easy_pace or plan_builder.NO_DATA_EASY
    used = personal(past, km, seconds)
    if used:
        share = used["share"]
        week = tuple(v * (1 - share) + used["week"] * edge * share for v, edge in zip(week, (0.88, 1.12)))  # type: ignore[assignment]
        long = tuple(v * (1 - share) + used["long"] * edge * share for v, edge in zip(long, (0.92, 1.05)))  # type: ignore[assignment]
    cap = long_cap(km, easy)
    top = min(long[1], cap)
    low = min(long[0], top * 0.88)
    return {"week": (week[0], week[1]), "long": (low, top), "sources": sorted(sources), "assumed": assumed,
            "personal": bool(used), "builds": used["builds"] if used else 0}


def good_builds(past: Sequence[Mapping[str, Any]], km: float) -> list[Mapping[str, Any]]:
    """The past builds that say something about this race: about the same distance, with most of their weeks known."""
    out = []
    for b in past or ():
        try:
            if (abs(float(b["km"]) - km) <= 0.06 * km and float(b["avg_km"]) > 0 and float(b["longest_km"]) > 0
                    and float(b["seconds"]) > 0 and int(b.get("weeks") or 0) >= 8):
                out.append(b)
        except (KeyError, TypeError, ValueError):
            continue
    return out


def personal(past: Sequence[Mapping[str, Any]], km: float, seconds: float | None) -> dict[str, Any] | None:
    """What the runner's own past builds say, carried to the goal time, or None.

    A quicker goal than any of them scales their training by as much as the table changes between the two
    times, and never by more than PERSONAL_STRETCH: past that the table speaks, not a guess about them.
    """
    builds = good_builds(past, km)
    if not builds:
        return None
    weeks, longs = [], []
    for b in builds:
        scale = 1.0
        if seconds:
            then = typical(km, float(b["seconds"]))["week"]
            now = typical(km, seconds)["week"]
            scale = min(1 + PERSONAL_STRETCH, max(1 - PERSONAL_STRETCH, sum(now) / sum(then)))
        weeks.append(float(b["avg_km"]) * scale)
        longs.append(float(b["longest_km"]) * (1 + (scale - 1) / 2))
    return {"week": sum(weeks) / len(weeks), "long": sum(longs) / len(longs), "builds": len(builds),
            "share": PERSONAL_WEIGHT[min(3, len(builds))]}


def table_rows() -> list[dict[str, Any]]:
    """The table as plain rows, for the report and the pull request."""
    out = []
    for dist, rows in TABLE.items():
        for r in (*rows, FINISH[dist]):
            out.append({"distance": dist, "finish": plan_builder.clock(r.seconds) if r.seconds else "To finish",
                        "week": f"{r.week[0]:g} to {r.week[1]:g}", "long": f"{r.long[0]:g} to {r.long[1]:g}",
                        "source": "; ".join(f"{SOURCES[s]['title']}" for s in r.sources) or ASSUMED, "note": r.note})
    return out
