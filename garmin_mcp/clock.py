"""The person's own today (Nov 30).

The server runs on UTC. Someone in the US asking at 8pm on Sunday is already
on Monday by its clock: their morning run became "yesterday", Monday's
session "tomorrow", and last night's HRV and resting heart rate came back
empty because they were read for a night still to come (Chris, on Gemini).

So "today", "yesterday", "tomorrow" and every default date are read on the
person's own clock where it is known: the date or time zone their phone sends
with each request from the app (person_today), else the time zone it gave when
they turned notifications on, else where their watch was for their newest
activity (its local start against its UTC start). Where none is known it
stays the server's day, as before.
"""

from __future__ import annotations

from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

# Where someone's own zone isn't known.
LONDON = ZoneInfo("Europe/London")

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


def day_start(now: int | None = None, zone: tzinfo | None = None) -> int:
    """The last midnight, in epoch seconds, on the person's own clock unless a zone is given: where the day's messages
    are counted from."""
    here = datetime.fromtimestamp(datetime.now().timestamp() if now is None else now, zone or _zone.get() or LONDON)
    return int(here.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


def _day(value: Any) -> date | None:
    """A date, when `value` is one ("2026-12-05") and nothing else."""
    try:
        return date.fromisoformat(str(value).strip()) if value else None
    except ValueError:
        return None


def person_today(sent: Any = None, zone_name: Any = None) -> date:
    """The person's today, the one way every phone-facing screen and the Coach work it out. In order:

    1. the date their phone sent (X-Daash-Today), when it is a real date within a day of the server's UTC date: no real
       zone is more than a day from UTC, so anything further is a wrong clock or someone moving the day, and is ignored;
    2. the IANA time zone their phone sent (X-Daash-Timezone), when it names one;
    3. their stored zone (where their phone said it was when they turned notifications on, else where their watch was),
       else the server's own day, as before.

    A Korean runner at 07:00 is on the next day by their phone and, until 09:00, on the day before by the server's UTC clock.
    """
    said = _day(sent)
    if said is not None and abs((said - datetime.now(timezone.utc).date()).days) <= 1:
        return said
    zone = named(zone_name)
    return datetime.now(zone).date() if zone is not None else today()


# What the phone sent with this request (X-Daash-Today, X-Daash-Timezone), set where the request comes in.
_sent: ContextVar["str | None"] = ContextVar("daash_phone_today", default=None)
_sent_zone: ContextVar["str | None"] = ContextVar("daash_phone_zone", default=None)


def use_sent(raw: Any):
    return _sent.set(str(raw) if raw else None)


def reset_sent(token) -> None:
    _sent.reset(token)


def use_sent_zone(raw: Any):
    # An IANA name is short; anything longer is not one.
    return _sent_zone.set(str(raw)[:64] if raw else None)


def reset_sent_zone(token) -> None:
    _sent_zone.reset(token)


def phone_today() -> date:
    """Today within a request from the app, by person_today: the one date every screen and the Coach work from."""
    return person_today(_sent.get(), _sent_zone.get())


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
