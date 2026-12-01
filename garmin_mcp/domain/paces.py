"""Target paces from the best recent race (build prompt, sections 5.6 and 6).

Race times at other distances come from Riegel's formula, T2 = T1 x (D2/D1)^1.06,
and each training zone is a range around one of them. Easier / Harder steps the
whole set by 2% a step. Seconds per km throughout. The app has a TypeScript twin
(mobile/src/domain/paces.ts), held to the same answers by fixtures/paces.json.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .config import DEFAULT, DomainConfig
from .model import mmss, round_half_up, short_date

ZONES = ("easy", "steady", "marathon", "threshold", "tempo", "10k", "5k", "vo2")
ZONE_WORDS = {"easy": "Easy", "steady": "Steady", "marathon": "Marathon", "threshold": "Threshold",
              "tempo": "Tempo", "10k": "10K", "5k": "5K", "vo2": "VO2"}
RACE_NAMES = {5.0: "5K", 10.0: "10K", 21.0975: "half marathon", 42.195: "marathon"}
# Easier / Harder on a session reaches this many steps either way (the app's MAX_STEP).
MAX_STEP = 3
# A pace target belongs to the zone whose midpoint is nearest, within this many seconds a km.
ZONE_REACH = 15


# The five efforts the workout editor offers, each a word with the runner's own pace under it.
# TODO(sports-science): interval is the 3K to 5K zone and rep is mile pace, placeholders as config.py's are.
EFFORTS = ("easy", "marathon", "threshold", "interval", "rep")
EFFORT_WORDS = {"easy": "Easy", "marathon": "Marathon", "threshold": "Threshold", "interval": "Interval", "rep": "Rep"}
MILE_KM = 1.609344


def riegel(seconds: float, from_km: float, to_km: float, k: float = DEFAULT.paces.riegel) -> float:
    return seconds * (to_km / from_km) ** k


def hour_distance(seconds: float, km: float, k: float = DEFAULT.paces.riegel) -> float:
    """The distance this race says you'd cover in an hour flat: threshold."""
    return km * (3600 / seconds) ** (1 / k)


@dataclass(frozen=True)
class Paces:
    zones: dict[str, tuple[int, int]]   # zone -> (fast, slow) seconds per km
    basis: str                          # "Based on your 10K of 43:30 (12 Oct)"
    step: int                           # 0, or Harder +n / Easier -n


def paces(race_km: float, race_seconds: float, *, race_date: date | None = None, step: int = 0,
          cfg: DomainConfig = DEFAULT) -> Paces:
    k = cfg.paces.riegel
    at = lambda km: riegel(race_seconds, race_km, km, k) / km  # noqa: E731 - seconds per km at that race distance
    marathon, half, ten, five, three = at(42.195), at(21.0975), at(10.0), at(5.0), at(3.0)
    threshold = 3600 / hour_distance(race_seconds, race_km, k)
    raw = {
        "easy": (marathon * 1.15, marathon * 1.30),
        "steady": (marathon * 1.05, marathon * 1.12),
        "marathon": (marathon * 0.99, marathon * 1.01),
        "threshold": (threshold * 0.99, threshold * 1.01),
        "tempo": (half * 1.00, half * 1.03),
        "10k": (ten * 0.99, ten * 1.01),
        "5k": (five * 0.99, five * 1.01),
        "vo2": (three, five),
    }
    # Harder makes every pace faster, Easier slower: 2% a step.
    factor = (1 - cfg.paces.step) ** step if step > 0 else (1 + cfg.paces.step) ** (-step)
    zones = {z: (round_half_up(lo * factor), round_half_up(hi * factor)) for z, (lo, hi) in raw.items()}
    name = RACE_NAMES.get(round(race_km, 4), f"{race_km:g} km")
    when = f" ({short_date(race_date)})" if race_date else ""
    return Paces(zones, f"Based on your {name} of {mmss(race_seconds)}{when}", step)


def efforts(race_km: float, race_seconds: float, cfg: DomainConfig = DEFAULT) -> dict[str, tuple[int, int]]:
    """The editor's five efforts as (fast, slow) seconds per km, from the same race the zones come from.

    Easy, marathon and threshold are the zones of those names; interval is the 3K to 5K
    zone (vo2); rep is mile pace by Riegel, 1% either side.
    """
    zones = paces(race_km, race_seconds, cfg=cfg).zones
    mile = riegel(race_seconds, race_km, MILE_KM, cfg.paces.riegel) / MILE_KM
    return {"easy": zones["easy"], "marathon": zones["marathon"], "threshold": zones["threshold"],
            "interval": zones["vo2"], "rep": (round_half_up(mile * 0.99), round_half_up(mile * 1.01))}


def default_efforts(cfg: DomainConfig = DEFAULT) -> dict[str, tuple[int, int]]:
    """Before a watch is connected: the efforts of a 10K of 45:00."""
    return efforts(cfg.paces.default_race_km, cfg.paces.default_race_seconds, cfg)


def effort_of(rng: tuple[int, int], found: dict[str, tuple[int, int]] | None, reach: int = ZONE_REACH) -> str | None:
    """The effort a (fast, slow) pace target sits in: the nearest midpoint, within `reach`. None if none is near."""
    return zone_of(rng, found, reach)


def default_paces(cfg: DomainConfig = DEFAULT) -> Paces:
    """Before a watch is connected: a 10K of 45:00."""
    return paces(cfg.paces.default_race_km, cfg.paces.default_race_seconds, cfg=cfg)


def zone_of(rng: tuple[int, int], zones: dict[str, tuple[int, int]] | None, reach: int = ZONE_REACH) -> str | None:
    """The zone a (fast, slow) pace target sits in: the nearest midpoint, within `reach`. None if none is near."""
    if not zones:
        return None
    mid = sum(rng) / 2
    best = min(zones.items(), key=lambda z: abs(sum(z[1]) / 2 - mid))
    return best[0] if abs(sum(best[1]) / 2 - mid) <= reach else None


def restep(rng: tuple[int, int], base: dict[str, tuple[int, int]], stepped: dict[str, tuple[int, int]]) -> tuple[int, int] | None:
    """A pace target n steps easier or harder: its zone's range in `stepped`, the zone read from `base`
    (step 0). None for a target in no zone, which stays as it was. The app draws the same numbers."""
    z = zone_of(rng, base)
    return stepped[z] if z else None


def step_words(step: int, cfg: DomainConfig = DEFAULT) -> str:
    """'4% easier' for -2, '2% harder' for 1: the words the app's Easier/Harder button sends."""
    return f"{round(cfg.paces.step * 100) * abs(step)}% {'easier' if step < 0 else 'harder'}"


def pace_range_words(zone: tuple[int, int]) -> str:
    return f"{mmss(zone[0])}–{mmss(zone[1])} /km"
