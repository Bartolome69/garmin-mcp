"""One list of runs from two providers: Garmin first, nothing twice.

Intervals.icu often re-imports runs a Garmin watch already recorded, so a person
with both connected would see each of those twice. The rule for "the same run"
is the app's own, `domain/dedupe.py` (start within a minute, distance within 2%,
from the domain config), which the native app mirrors in `domain/dedupe.ts` and
which `fixtures/dedupe.json` holds both to. This module only adapts it to the
shape get_activities returns, so there's one rule, not two.

The higher-priority provider's copy stays (Garmin by default) and the other is
hidden, never deleted, with a record of why so it can be undone.

Pure: activities in, activities out. Each activity carries `provider`, the
provider's own `id`, `start` (a timezone-aware datetime or an ISO string with an
offset), `distance_m` and `duration_s`. A start with no offset, or a missing
distance, is never matched: it's shown as its own run rather than guessed at.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Mapping

from ..domain import dedupe
from ..domain.model import Activity

DEFAULT_PRIORITY = ("garmin", "suunto", "intervals")


@dataclass(frozen=True)
class Merged:
    kept: Mapping[str, Any]
    hidden: Mapping[str, Any]
    reason: str               # dedupe's words: "Started 20 s apart, distances 0.4% apart"


def _start(a: Mapping[str, Any]) -> datetime | None:
    v = a.get("start")
    if isinstance(v, datetime):
        return v if v.tzinfo else None
    if isinstance(v, str):
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
        return d if d.tzinfo else None   # a time with no offset can't be compared across providers
    return None


def _number(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def merge(activities: Iterable[Mapping[str, Any]], priority: tuple[str, ...] = DEFAULT_PRIORITY,
          kept_apart: set[tuple[str, str]] = frozenset()) -> tuple[list[Mapping[str, Any]], list[Merged]]:
    """The activities with duplicates hidden, and what was hidden.

    `kept_apart` holds pairs of ids the person marked "These are different runs";
    they're never merged. Order is kept (as given).
    """
    items = list(activities)
    # Ids are made unique per position, so two providers using the same id can't collide.
    keyed: list[Activity] = []
    for i, a in enumerate(items):
        start, distance = _start(a), _number(a.get("distance_m"))
        if start is None or distance is None:
            continue
        keyed.append(Activity(id=str(i), provider=str(a.get("provider")), start=start, distance_m=distance,
                              duration_s=_number(a.get("duration_s")) or 0.0))
    index = {str(i): str(a.get("id")) for i, a in enumerate(items)}
    pairs = {(x, y) for x in index for y in index if (index[x], index[y]) in kept_apart}
    _, records = dedupe.merge(keyed, list(priority), not_same=[frozenset(p) for p in pairs])
    hidden = {int(r.hidden) for r in records}
    merged = [Merged(items[int(r.kept)], items[int(r.hidden)], r.reason) for r in records]
    return [a for i, a in enumerate(items) if i not in hidden], merged
