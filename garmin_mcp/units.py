"""Whether the person being answered reads miles (Nov 30).

Set for an app request by the hosted server, and read where a number is
drawn for them: the run screen's splits, chart and tiles. Whatever decides
something (is this pace on target, where did the plan end) works in km
either way, so a person's unit can only change what is shown, never what is
concluded.
"""

from __future__ import annotations

from contextvars import ContextVar

KM_PER_MI = 1.609344
MILE_M = 1609.344

MILES: ContextVar[bool] = ContextVar("daash_units_miles", default=False)


def use(value: bool):
    return MILES.set(bool(value))


def reset(token) -> None:
    MILES.reset(token)


def miles() -> bool:
    return MILES.get()


def per() -> float:
    """What to multiply a per-km figure by to show it in the person's unit."""
    return KM_PER_MI if MILES.get() else 1.0


def unit() -> str:
    return "mi" if MILES.get() else "km"
