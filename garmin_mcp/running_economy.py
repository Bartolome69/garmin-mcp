"""Garmin's Running Economy, for accounts that sign in with their Garmin password.

Garmin works it out from outdoor runs with a strap that measures step speed
loss (the HRM 600), as ml of oxygen per kg per km: lower is better. Its
official API doesn't share it, and the pinned garminconnect has no method for
it, so this asks Garmin Connect's own address through the signed-in client.

The answer is a row a day, {calendarDate, score, classification}, with both
null on days without a qualifying run. That shape is another project's report
(jotterbach/garmin-grafana issue 45, Jan 1): not yet seen on a Daash account.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Mapping
from typing import Any

from . import garmin_cache
from .formatting import rounded

log = logging.getLogger(__name__)

PATH = "/metrics-service/metrics/runningeconomy/daily"
# The first watch with it came out in May 2025: no account has anything older, so a long look back stops here.
FIRST_DAY = dt.date(2025, 5, 1)
# A score older than this says little about today.
CURRENT_DAYS = 90
# Most people have no such strap. Their empty answer is kept a while, so it isn't asked for on every read.
EMPTY_S = 3 * 3600
# Garmin's own ratings run from under 185 to over 229. Well outside that isn't a score in these units.
LOWEST, HIGHEST = 100, 400
KIND = "running_economy"


def _rows(raw: Any) -> list[dict[str, Any]]:
    """The days with a believable score, oldest first."""
    rows = []
    for row in raw if isinstance(raw, list) else []:
        if not isinstance(row, Mapping) or not isinstance(row.get("calendarDate"), str):
            continue
        score = row.get("score")
        if isinstance(score, (int, float)) and not isinstance(score, bool) and LOWEST <= score <= HIGHEST:
            rows.append({"calendarDate": row["calendarDate"][:10], "score": score,
                         "classification": row.get("classification")})
    return sorted(rows, key=lambda r: r["calendarDate"])


def _only_blank_days(raw: Any) -> bool:
    return isinstance(raw, list) and all(isinstance(r, Mapping) and "score" in r and r["score"] is None for r in raw)


def read(client: Any, start: str, end: str) -> list[dict[str, Any]]:
    """The scored days between two dates, a year at most. Empty for anyone without the strap."""
    owner = getattr(client, "_user_id", None)  # set on a person's cached session only
    key = f"{start}|{end}"
    if owner:
        found, kept = garmin_cache.get(owner, KIND, key)
        if found:
            return kept
    try:
        raw = client.connectapi(PATH, params={"startDate": start, "endDate": end})
    except Exception as exc:  # noqa: BLE001 - only "nothing there" is an answer
        if "404" not in str(exc):
            raise
        raw = None
    rows = _rows(raw)
    if raw and not rows and not _only_blank_days(raw):
        # Field names only, never a value: enough to fix the reading if Garmin's shape isn't the reported one.
        row = raw[0] if isinstance(raw, list) else raw
        log.warning("running economy: unexpected answer, %s with %s", type(raw).__name__,
                    sorted(map(str, row))[:20] if isinstance(row, Mapping) else type(row).__name__)
    if owner:
        garmin_cache.put(owner, KIND, key, rows, garmin_cache.TODAY_S if rows else EMPTY_S)
    return rows


def latest(rows: Any) -> dict[str, Any] | None:
    """The newest score as get_fitness shows it."""
    rows = _rows(rows)
    if not rows:
        return None
    last = rows[-1]
    rating = last["classification"]
    return {
        "ml_per_kg_per_km": rounded(last["score"], 0),
        **({"class": rating.replace("_", " ").capitalize()} if isinstance(rating, str) and rating else {}),
        "as_of": last["calendarDate"],
        "note": "Lower is better. Garmin updates it after outdoor runs with an HRM 600.",
    }
