"""What each planned session was, kept once its day has passed (Dec 30).

Planned against done used to be worked out only from what the Garmin calendar
holds now. A past workout deleted from Garmin took its session with it: the
run it was ticked off by became "Not on the plan" and the week's planned total
fell. So the first read after a session's day keeps a small copy of it, and
past days are reported against that copy. Today and everything ahead is always
the live calendar's.

One row a person (store.plan_history): a list of sessions, compressed,
encrypted like a coach note, no older than the calendar scan (26 weeks), and
deleted with the account. Half a year of six sessions a week is about 6 KB. It
is written when something in it changed, so about once a day for someone using
Daash. Nothing about what was run is in it, and none of it goes to analytics.

What still removes a past session: moving it (the live calendar has the same
workout within a week of it, on an entry not seen before), or taking it off or
moving it in the app (let_go). Deleting its workout, or taking its entry off
the calendar any other way, doesn't.
"""

from __future__ import annotations

import base64
import json
import logging
import zlib
from datetime import date, timedelta
from typing import Any, Iterable, Mapping, Sequence

from . import matching, official, store, training_plan
from .plan import category

log = logging.getLogger(__name__)

KEEP = timedelta(weeks=26)      # as far back as get_plan reads the calendar (server.PLAN_SCAN_BACK)
MOVED_WITHIN = 6                # days; a workout used every week is on the calendar again 7 days later
GONE_KEEP = 40
FIELDS = ("sid", "wid", "date", "title", "sport", "metres", "seconds", "effort", "phase")


def person() -> str | None:
    """Whose history this is, or None for a local install, which keeps nothing."""
    return matching.subject_of(official.current())


def _load(who: str) -> dict[str, Any]:
    empty = {"through": "", "rows": [], "gone": []}
    text = store.plan_history(who)
    if not text:
        return empty
    try:
        raw = json.loads(zlib.decompress(base64.b64decode(text)))
        return {"through": raw["t"], "rows": [dict(zip(FIELDS, r)) for r in raw["s"]], "gone": list(raw["g"])}
    except (ValueError, KeyError, TypeError, zlib.error):
        log.warning("plan history unreadable; started again")
        return empty


def _save(who: str, state: Mapping[str, Any]) -> None:
    raw = {"t": state["through"], "s": [[r.get(f) for f in FIELDS] for r in state["rows"]],
           "g": list(state["gone"])[-GONE_KEEP:]}
    packed = zlib.compress(json.dumps(raw, separators=(",", ":"), ensure_ascii=False).encode(), 9)
    store.save_plan_history(who, base64.b64encode(packed).decode())


async def rows() -> list[dict[str, Any]]:
    """The sessions kept for whoever is asking. Never fails a plan read."""
    who = person()
    if not who:
        return []
    try:
        return (await store.store_async(_load, who))["rows"]
    except Exception:  # noqa: BLE001 - the plan reads from the calendar alone rather than not at all
        log.warning("plan history couldn't be read", exc_info=True)
        return []


def _title(item: Mapping[str, Any]) -> str:
    return str(item.get("title") or item.get("workoutName") or "")


def _same_name(a: str, b: str) -> bool:
    return training_plan.strip_tag(a).strip().casefold() == training_plan.strip_tag(b).strip().casefold()


def _over(item: dict[str, Any], row: Mapping[str, Any]) -> dict[str, Any]:
    """A live past entry as it was planned: the name, code and size it had, the ids it has now."""
    return {**item, "title": row["title"] or _title(item), "plannedMetres": row["metres"],
            "plannedSeconds": row["seconds"]}


def _from(row: Mapping[str, Any]) -> dict[str, Any]:
    """A session no longer on the calendar, as a calendar entry. No workout id: there may be no workout."""
    metres = row["metres"]
    if metres is None and category(row["sport"] or "running") == "run":
        km = training_plan.km_from_name(row["title"])
        metres = km * 1000 if km else None
    return {"id": row["sid"], "date": row["date"], "title": row["title"], "sportTypeKey": row["sport"],
            "itemType": "workout", "plannedMetres": metres, "plannedSeconds": row["seconds"],
            "plannedEffort": row["effort"], "plannedPhase": row["phase"], "history": True}


def merge(items: Iterable[Mapping[str, Any]], kept: Sequence[Mapping[str, Any]], today: date) -> list[dict[str, Any]]:
    """The live calendar with past days as they were planned.

    Every live entry stays, with its own ids. A kept session with no live
    entry is put back, unless the calendar shows it was moved or was one of
    two copies of the same session.
    """
    out = [dict(i) for i in items]
    if not kept:
        return out
    now = today.isoformat()
    by_sid = {str(i.get("id")): n for n, i in enumerate(out)}
    on_day: dict[str, list[int]] = {}
    for n, i in enumerate(out):
        on_day.setdefault(str(i.get("date"))[:10], []).append(n)
    claimed: set[int] = set()
    missing = []
    for row in kept:
        if row["date"] >= now:
            continue
        n = by_sid.get(str(row["sid"]))
        if n is None:
            missing.append(row)
        elif str(out[n].get("date"))[:10] == row["date"] and not out[n].get("offWatch"):
            out[n] = _over(out[n], row)
            claimed.add(n)
    known = {str(r["sid"]) for r in kept}
    back = []
    for row in missing:
        there = on_day.get(row["date"], [])
        same = [n for n in there if (row["wid"] is not None and str(out[n].get("workoutId")) == str(row["wid"]))
                or _same_name(_title(out[n]), row["title"])]
        # Uploaded again under another name on its own day: that day's one unaccounted session of the sport.
        free = [n for n in there if n not in claimed and not out[n].get("offWatch")]
        alike = [n for n in free if category(out[n].get("sportTypeKey") or "running") == category(row["sport"] or "running")]
        found = next((n for n in same if n in free), None)
        if found is None and not same and len(alike) == 1:
            found = alike[0]
        if found is not None:
            out[found] = _over(out[found], row)
            claimed.add(found)
        elif not same and not _moved(row, out, known):
            back.append(_from(row))
    return out + back


def _moved(row: Mapping[str, Any], items: Sequence[Mapping[str, Any]], known: set[str]) -> bool:
    if row["wid"] is None:
        return False
    day = date.fromisoformat(row["date"])
    return any(str(i.get("workoutId")) == str(row["wid"]) and str(i.get("id")) not in known
               and 0 < abs((date.fromisoformat(str(i["date"])[:10]) - day).days) <= MOVED_WITHIN for i in items)


def _whole(value: Any) -> int | None:
    return round(float(value)) if value is not None else None


def _take(who: str, items: Sequence[Mapping[str, Any]], today: date, metres: Mapping[Any, float],
          seconds: Mapping[Any, float], efforts: Mapping[Any, str | None], phases: Mapping[Any, str]) -> bool:
    state = _load(who)
    before = {str(r["sid"]): r for r in state["rows"]}
    gone = set(map(str, state["gone"]))
    first, now = (today - KEEP).isoformat(), today.isoformat()
    kept = []
    for i in items:
        day, sid = str(i.get("date") or "")[:10], i.get("id")
        # A session off the watch because a run counted for it is kept by matching already.
        if not first <= day < now or sid is None or i.get("offWatch") or str(sid) in gone:
            continue
        old = before.get(str(sid)) or {}
        if i.get("history"):
            if old:
                kept.append(old)
            continue
        wid = i.get("workoutId")

        def size(name: str, found: Mapping[Any, float]) -> int | None:
            for value in (old.get(name), i.get("planned" + name.capitalize()), found.get(wid)):
                if value is not None:
                    return _whole(value)
            return None

        kept.append({"sid": sid, "wid": wid, "date": day, "title": _title(i), "sport": i.get("sportTypeKey") or "running",
                     "metres": size("metres", metres), "seconds": size("seconds", seconds),
                     "effort": old.get("effort") or efforts.get(wid), "phase": old.get("phase") or phases.get(wid)})
    kept.sort(key=lambda r: (r["date"], str(r["sid"])))
    if kept == state["rows"] and state["through"] == now:
        return False
    _save(who, {"through": now, "rows": kept, "gone": state["gone"]})
    return True


async def take(items: Sequence[Mapping[str, Any]], today: date, *, metres: Mapping[Any, float] | None = None,
               seconds: Mapping[Any, float] | None = None, efforts: Mapping[Any, str | None] | None = None,
               phases: Mapping[Any, str] | None = None) -> None:
    """Keep every past session of a merged calendar (merge's answer). Never fails the read it follows."""
    who = person()
    if not who:
        return
    try:
        await store.store_async(_take, who, items, today, metres or {}, seconds or {}, efforts or {}, phases or {})
    except Exception:  # noqa: BLE001 - the next read tries again
        log.warning("plan history couldn't be kept", exc_info=True)


async def up_to_date(today: date) -> bool:
    """Whether every day before today has been kept already (or nobody's history is kept here)."""
    who = person()
    return not who or (await store.store_async(_load, who))["through"] >= today.isoformat()


def _let_go(who: str, schedule_id: Any) -> None:
    state = _load(who)
    sid = str(schedule_id)
    _save(who, {**state, "rows": [r for r in state["rows"] if str(r["sid"]) != sid],
                # A read already under way would keep it again.
                "gone": [*(g for g in state["gone"] if g != sid), sid]})


async def let_go(schedule_id: Any, day: Any, today: date) -> None:
    """A past session the person moved or took off themselves: it isn't history to put back."""
    who = person()
    if not who or schedule_id is None or str(day)[:10] >= today.isoformat():
        return
    try:
        await store.store_async(_let_go, who, schedule_id)
    except Exception:  # noqa: BLE001
        log.warning("plan history: couldn't let a session go", exc_info=True)
