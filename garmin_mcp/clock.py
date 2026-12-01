"""The person's own today (Nov 30).

The server runs on UTC. Someone in the US asking at 8pm on Sunday is already
on Monday by its clock: their morning run became "yesterday", Monday's
session "tomorrow", and last night's HRV and resting heart rate came back
empty because they were read for a night still to come (Chris, on Gemini).

So "today", "yesterday", "tomorrow" and every default date are read on the
person's own clock where it is known: the time zone their phone gave when
they turned notifications on, else where their watch was for their newest
activity (its local start against its UTC start). Where neither is known it
stays the server's day, as before.
"""

from __future__ import annotations

from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

_zone: ContextVar["tzinfo | None"] = ContextVar("daash_user_zone", default=None)

# Real UTC offsets run from -12:00 to +14:00, in quarter hours.
_WIDEST = timedelta(hours=14)


def use(zone: tzinfo | None):
    return _zone.set(zone)


def reset(token) -> None:
    _zone.reset(token)


def zone() -> tzinfo | None:
    return _zone.get()


def zone_name() -> str | None:
    """The person's zone by its IANA name ("Europe/Berlin"), where it is one and not just an offset."""
    return getattr(_zone.get(), "key", None)


def today() -> date:
    """Today on the person's clock, else the server's."""
    found = _zone.get()
    if found is None:
        return date.today()
    return datetime.now(found).date()


def near(sent: Any, own: date) -> date:
    """The date a phone says today is, when it is a real date within a day of the person's own clock.

    A phone with a wrong date, or anything else in the header, changes nothing: `own` stands.
    """
    try:
        said = date.fromisoformat(str(sent).strip()) if sent else None
    except ValueError:
        said = None
    return said if said is not None and abs((said - own).days) <= 1 else own


# The date the phone sent with this request (X-Daash-Today), set where the request comes in.
_sent: ContextVar["str | None"] = ContextVar("daash_phone_today", default=None)


def use_sent(raw: Any):
    return _sent.set(str(raw) if raw else None)


def reset_sent(token) -> None:
    _sent.reset(token)


def phone_today() -> date:
    """Today as the phone shows it when it said so, else the person's own clock: the one date every screen
    and the Coach work from within a request."""
    return near(_sent.get(), today())


def named(name: Any) -> tzinfo | None:
    """A zone by its IANA name ("America/New_York"), or None."""
    if not name or not isinstance(name, str):
        return None
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - an unknown name is no zone
        return None


def _when(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("T", " ")[:19])
    except ValueError:
        return None


def from_activity(activity: Any) -> tzinfo | None:
    """The offset the watch was on for an activity: its local start less its UTC start."""
    if not isinstance(activity, dict):
        return None
    local, utc = _when(activity.get("startTimeLocal")), _when(activity.get("startTimeGMT"))
    if local is None or utc is None:
        return None
    quarters = round((local - utc).total_seconds() / 900)
    offset = timedelta(minutes=15 * quarters)
    if abs(offset) > _WIDEST:
        return None
    return timezone(offset)
