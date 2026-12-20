"""The providers a person can connect besides Garmin, as the Connections card shows them.

Kept apart from the adapters: a listing is words, a flag and the ways to sign
in. It needs nothing from the provider's API, so the card, the flag and the
connection lifecycle (provider_routes.py) exist before the adapter does. An
adapter, once written against the provider's verified docs, registers a
Connector here; until then Connect says plainly that it isn't ready.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Protocol


class ConnectError(Exception):
    """The provider refused the sign-in. The message is shown to the person as it is.

    `reason` is a short code for analytics (Dec 20: a failed Intervals.icu sign-up recorded
    nothing): never the words, which can name the provider's answer.
    """

    def __init__(self, message: str = "", reason: str = "refused") -> None:
        super().__init__(message)
        self.reason = reason


class Connector(Protocol):
    """What an adapter supplies to connect and disconnect a person."""

    def verify(self, auth: str, credentials: dict[str, Any]) -> str | None:
        """Check the credentials with the provider; the person's id there, or raise ConnectError."""

    def revoke(self, credentials: dict[str, Any]) -> None:
        """Tell the provider to forget the grant, where it can (OAuth revoke). Best effort."""


@dataclass(frozen=True)
class Listing:
    name: str                 # the key in provider_connections and analytics: "intervals"
    label: str                # "Intervals.icu"
    via: str                  # the neutral badge: "Via Intervals.icu"
    flag: str                 # PostHog flag that shows the card to a person
    explainer: str            # one or two plain sentences on the card
    auth: tuple[str, ...]     # sign-in routes the provider offers, preferred first


CATALOG: dict[str, Listing] = {
    "intervals": Listing(
        name="intervals",
        label="Intervals.icu",
        via="Via Intervals.icu",
        flag="provider_intervals_enabled",
        explainer=("Connect Intervals.icu to use Daash with COROS, Suunto, Polar or Wahoo. "
                   "Your watch must already sync to Intervals.icu."),
        # OAuth only (checked 9 Dec 2026): a personal API key is for the athlete's own
        # tools, and a multi-person app must use OAuth.
        auth=("oauth",),
    ),
    # Dec 11: direct, through Suunto's Partner API (providers/suunto.py). Phase 1 is
    # for people who also have Garmin: Suunto's runs and nights join Garmin's.
    "suunto": Listing(
        name="suunto",
        label="Suunto",
        via="From Suunto",
        flag="provider_suunto_enabled",
        explainer=("Connect your Suunto account so Daash sees runs and sleep from your Suunto watch, "
                   "next to your Garmin ones."),
        auth=("oauth",),
    ),
    # Dec 17: direct, through Polar AccessLink (providers/polar.py). Read-only: exercises,
    # sleep and Nightly Recharge. AccessLink can't put workouts on a Polar watch.
    "polar": Listing(
        name="polar",
        label="Polar",
        via="From Polar",
        flag="provider_polar_enabled",
        explainer=("Connect your Polar account so Daash sees exercises, sleep and Nightly Recharge from your "
                   "Polar watch."),
        auth=("oauth",),
    ),
}

_CONNECTORS: dict[str, Connector] = {}


def register_connector(name: str, connector: Connector) -> None:
    """An adapter's way to connect people; replaces any earlier one for that provider."""
    if name not in CATALOG:
        raise KeyError(f"no listing for provider {name!r}")
    _CONNECTORS[name] = connector


def connector(name: str) -> Connector | None:
    return _CONNECTORS.get(name)


def listing(name: str) -> Listing | None:
    return CATALOG.get(name)


def visible(subject: str | None, flag_on: Callable[[str, str | None], bool]) -> list[Listing]:
    """The listings this person may see, by their flags."""
    return [l for l in CATALOG.values() if subject and flag_on(l.flag, subject)]
