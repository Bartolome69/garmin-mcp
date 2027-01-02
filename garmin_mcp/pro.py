"""Daash Pro (Dec 21): a paid tier for the Daash app only. Off until it is switched on.

The MCP connector (Claude, ChatGPT and the other chats) stays free and is never
touched by any of this: only the app's own HTTP routes look here.

One offer, the same on every platform (Dec 31). While it reaches someone, their account is either Free or Pro:

- Free: DAASH_PRO_FREE_DAILY Coach messages a day, counted from midnight in London; Goal confidence's score and
  estimated finish time; and changing the plan, which is never gated.
- Pro, £4.99 a month or £49 a year: Coach up to CHAT_DAILY_MESSAGE_CAP messages a day, and the rest of Goal
  confidence: why the score is what it is, race pace, long runs and everything that would close the gap.

Everyone it reaches starts with one Pro trial (Jan 2), DAASH_PRO_TRIAL_DAYS long, from the first time they open the app
with Pro on for them, on the web or in the native app. It opens all of Pro, is never given twice (store.pro_trials), and
then they are on Free.

What an account may do is the server's answer for the web app and the native apps alike. Prices and links to pay are only
ever said to the web app (view): the native apps get the same states without them (app_view).

A subscription is honoured in every mode, off included. Friends (analytics.is_friend) are never reached, in any mode, and
keep everything as it was: Coach up to the daily cap and Goal confidence whole. So does a route taken out of
DAASH_PRO_ROUTES: Pro is simply not there for it.

Switches, all read on every call so a Fly secret change needs only a restart:

- DAASH_PRO: off (the default: no gate, no teaser, no new events; a subscriber
  keeps their section on You and Manage subscription) | test (only the accounts in
  DAASH_PRO_TESTERS, who can switch between the states, for a run with Stripe's
  test-mode links and cards) | pilot (up to DAASH_PRO_PILOT_CAP people who have already
  got something out of Daash, store.got_value; they join when they open the web app, and
  everyone else's app is as it was) | flag (whoever PostHog's `daash-pro` flag is on for,
  flags.py, read in this process so who gets it changes without a restart; it stands in for
  the pilot's cap and its rule, and they join on opening the web app too) | on (everyone who can be sold to). A forced value always wins: PostHog is asked only when
  this is `flag`, and if it can't answer nobody is offered or locked out of anything.
- DAASH_PRO_PILOT_CAP: how many people can join the pilot, default 200.
  Testers take no place. Lowering it removes nobody who has joined.
- DAASH_PRO_FREE_DAILY: free Coach messages a day, default 3. Counted from chat_messages
  (role 'user'), as the daily cap is, so nothing per person is held in memory.
- DAASH_PRO_TRIAL_DAYS: how long the trial is, default 14. 0: no new trials, and one that is running ends.
- DAASH_PRO_ROUTES: which sign-in routes (users.route) Pro reaches. Default: all of them. It is here so one can be
  taken out quickly; the flag only narrows it.
- DAASH_PRO_LINK_MONTHLY, DAASH_PRO_LINK_YEARLY: the Payment Link URLs. Each
  carries client_reference_id = support.ref_for(person), as Back Daash does.
  Without the monthly one nothing is offered or gated.
- DAASH_PRO_PORTAL_URL: Stripe's customer portal login link.
- DAASH_PRO_PRICE_MONTHLY, DAASH_PRO_PRICE_YEARLY: the Price ids (comma
  separated for a GBP and a USD price), which name the plan on Stripe's
  subscription events.
- DAASH_PRO_TESTERS: the PostHog ids or email fingerprints of the testers
  (CHAT_PILOT_USER_IDS's format). Their events say cohort "tester".

Nothing here locks anyone out on our own failure: if the Pro check itself
fails, the request goes through and the failure is logged.
"""

from __future__ import annotations

import calendar
import logging
import os
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Mapping
from urllib.parse import urlencode

from . import analytics, clock, flags, store, support

log = logging.getLogger(__name__)

MODES = ("off", "test", "pilot", "flag", "on")
FLAG = "daash-pro"  # PostHog's flag, for DAASH_PRO=flag
# users.route NULL (a Garmin password sign-in), as DAASH_PRO_ROUTES and analytics name it.
PASSWORD = "password"
ROUTE_WORDS = (PASSWORD, "official") + store.PROVIDER_ROUTES
DEFAULT_ROUTES = ",".join(ROUTE_WORDS)
PLANS = ("monthly", "yearly")
# Payment Link metadata plan=pro_monthly / pro_yearly, copied by Stripe onto each checkout session.
METADATA_PLANS = {"pro_monthly": "monthly", "pro_yearly": "yearly"}

# Stripe subscription statuses. Access while active or trialing, and while past_due: the grace
# period while Stripe retries the card. canceled keeps Pro until the period that was paid for ends.
ACTIVE = frozenset({"active", "trialing", "past_due"})
ENDED = frozenset({"canceled", "unpaid", "incomplete_expired", "paused"})
# A cancellation Stripe made because the money never came: no paid period left to run out.
UNPAID_CANCEL = frozenset({"payment_failed", "payment_disputed"})

# What a refused message says after refused_coach(). The web app draws the Pro card in its place; the native apps show
# the words as they are, so they name no price, no link and no paid plan.
STAYS = "Your chat stays here, and Daash in ChatGPT and Claude stays free."

# What Pro opens, and every place in the app its offer can be opened from (analytics' `feature`).
GATES = ("confidence", "coach", "progress")
# Progress's locked sections (progress_deeper.TITLES), and the one card below them.
PROGRESS = tuple(f"progress_{s}" for s in ("trends", "fitness", "estimate", "records", "recaps", "balance", "all"))
FEATURES = ("confidence", "coach", "today", "you", *PROGRESS)
# The same, as the pilot's events name the paywall (`trigger`), from the first look to the payment.
TRIGGERS = {"coach": "coach_limit", "confidence": "goal_confidence", "you": "you_screen", "today": "today_card",
            **{p: p for p in PROGRESS}}
WEB = ("web", "pwa")  # where Pro is for sale: a browser tab, and the app on the home screen
# Accounts whose workouts Daash can't put on a calendar have no goal race to score, so goal confidence is never part of
# what Pro would give them, nor of what the card says.
NO_GOAL = frozenset({"suunto", "polar"})
TEASER_QUIET = 7 * 86400
# What a tester can ask to see. "real" is their own subscription and their own count of messages.
PREVIEWS_PRO = ("pro", "near", "cancelled", "past_due")
PREVIEWS_TRIAL = {"trial_start": 14, "trial": 9, "trial_ending": 2}  # and the days left each shows
PREVIEWS = ("real", "free", "limit", *PREVIEWS_PRO, *PREVIEWS_TRIAL, "trial_ended")
PREVIEW_USED = {"coach": 14, "confidence": 5}  # a trial's counts, for a preview: the tester's own may be none
# The trial's one-time cards, in the order they come. Each goes for good once it is closed, on every device. The first is
# for the first visit only; the other two also go a day after they were first seen.
CARDS = ("started", "ending", "ended")
CARD_STAYS = {"started": 1800, "ending": 86400, "ended": 86400}     # half an hour: one visit, as store.TRIAL_OPEN_GAP has it
STARTED_FOR = 3 * 86400  # the first card is news for this long
ENDING_AT = 2 * 86400    # and the second comes with this much left
NEAR = 28  # messages used, for the preview of a day nearly used up


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def mode() -> str:
    found = _env("DAASH_PRO").lower()
    return found if found in MODES else "off"


def routes() -> frozenset[str]:
    raw = os.environ.get("DAASH_PRO_ROUTES")
    words = (DEFAULT_ROUTES if raw is None or not raw.strip() else raw).split(",")
    return frozenset(w.strip().lower() for w in words if w.strip().lower() in ROUTE_WORDS)


def _flagged(token: str, person: str, route: str) -> flags.Value | None:
    """The daash-pro flag's answer for this person. None when it wasn't asked (their route) or couldn't say."""
    if route not in routes():
        return None
    user = store.get_user(token)
    provider = str((user.default_provider if user else None) or "garmin")
    return flags.decide(FLAG, analytics.distinct_id(person), flags.properties(person, route, provider))


def tags(cohort: str) -> dict[str, Any]:
    """The cohort as Pro's events carry it, with the flag's answer for someone the flag chose."""
    return {"cohort": cohort, **(flags.stamp(FLAG, True) if cohort == "flag" else {})}


def _count(name: str, default: int) -> int:
    try:
        return max(0, int(_env(name) or default))
    except ValueError:
        return default


def free_daily() -> int:
    return _count("DAASH_PRO_FREE_DAILY", 3)


def trial_days() -> int:
    return _count("DAASH_PRO_TRIAL_DAYS", 14)


def refused_coach() -> str:
    """The free messages are used. Said by both apps, so with no price, link or paid plan in it."""
    free = free_daily()
    return (f"You've used today's {free} free Coach message{'' if free == 1 else 's'}. "
            f"{'It resets' if free == 1 else 'They reset'} {resets() or 'tomorrow'}.")


def resets(now: int | None = None) -> str | None:
    """When the free messages are back, for someone whose day isn't London's: "tomorrow" can be wrong there. None: tomorrow."""
    at = datetime.fromtimestamp(time.time() if now is None else now, timezone.utc)
    here = clock.zone()
    return "at midnight UK time" if here and at.astimezone(here).utcoffset() != at.astimezone(clock.LONDON).utcoffset() else None


def pilot_cap() -> int:
    return _count("DAASH_PRO_PILOT_CAP", 200)


def _ids(name: str) -> frozenset[str]:
    return frozenset(i.strip() for i in _env(name).split(",") if i.strip())


def said_plan(plan: str) -> str:
    """The plan as events say it."""
    return "annual" if plan == "yearly" else plan


def plan_for_price(price: Any) -> str | None:
    """'monthly' or 'yearly' for one of the Pro Price ids, None for any other price (Back Daash's included)."""
    if not isinstance(price, str) or not price:
        return None
    for plan in PLANS:
        if price in _ids(f"DAASH_PRO_PRICE_{plan.upper()}"):
            return plan
    return None


def route_word(route: str | None) -> str:
    return route or PASSWORD


def _tester(person: str) -> bool:
    testers = _ids("DAASH_PRO_TESTERS")
    return bool(testers) and bool({person, analytics.distinct_id(person)} & testers)


def _tester_ref(ref: str) -> bool:
    """Whether an opaque id is a tester's, for Stripe's events, which know nothing else about the account."""
    testers = _ids("DAASH_PRO_TESTERS")
    return ref in testers or ref in {analytics.distinct_id(t) for t in testers}


def for_sale() -> bool:
    """Nobody is limited without there being a way past it: with no link to pay by, there is no offer at all."""
    return bool(_env("DAASH_PRO_LINK_MONTHLY"))


def sellable(route: str) -> bool:
    """Whether Pro reaches this sign-in route. One it doesn't is as it was before Pro: no limit, no price, no card, no trial."""
    return for_sale() and route in routes()


def gates_for(route: str) -> tuple[str, ...]:
    return ("coach", "progress") if route in NO_GOAL else GATES


def has_pro(row: Mapping[str, Any] | None, now: int | None = None) -> bool:
    if not row:
        return False
    if row["status"] in ACTIVE:
        return True
    end = row.get("current_period_end")
    return row["status"] == "canceled" and isinstance(end, int) and end > (int(time.time()) if now is None else now)


def checkout_link(plan: str, ref: str | None) -> str | None:
    base = _env(f"DAASH_PRO_LINK_{plan.upper()}")
    if not base:
        return None
    if not support.clean_ref(ref):
        return base
    return base + ("&" if "?" in base else "?") + urlencode({"client_reference_id": ref})


@dataclass(frozen=True)
class Standing:
    """Where one account stands with Pro: the one answer the screens, the gates and analytics all read."""
    ref: str
    route: str
    pro: bool                 # everything is open: a subscriber, or someone in their trial
    plan: str | None = None
    offered: bool = False     # Pro reaches them: Free's limits apply, and the way past them is shown, while they aren't on it
    cohort: str = "none"      # "pilot", "flag", "tester" or "none"
    since: int = 0            # today's free Coach messages count from here
    free: int = 0
    dismissed: int | None = None
    preview: str | None = None
    state: str | None = None  # on Pro: "active", "past_due" (the card failed, Stripe is trying again), "cancelled"
                              # (it stops at the period's end, and can be turned back on) or "ended" (stopped, with paid days left)
    until: int | None = None  # when it renews, or ends
    trial: Mapping[str, Any] | None = None  # their trial's row (store.pro_trial), running or over

    @property
    def paying(self) -> bool:
        return self.pro and self.state != "trial"

    def used(self, person: str) -> int:
        if self.preview == "limit":
            return self.free
        return NEAR if self.preview == "near" else store.chat_sent_since(person, self.since)

    def left(self, person: str) -> int:
        return max(0, self.free - self.used(person))


def _subscription_state(row: Mapping[str, Any], now: int) -> tuple[str, int | None]:
    """The word for a subscription that gives Pro, and when it renews or ends (None when that isn't known)."""
    end = row.get("current_period_end")
    if row["status"] == "canceled":
        return "ended", end
    if row.get("cancel_at"):
        return "cancelled", row["cancel_at"]
    return "past_due" if row["status"] == "past_due" else "active", end if isinstance(end, int) and end > now else None


def standing(token: str, person: str, now: int | None = None) -> Standing | None:
    """This account's standing, or None when Pro has nothing to do with it. Reads only, and raises on failure."""
    now = int(time.time()) if now is None else now
    ref, current = support.ref_for(person), mode()
    row = store.pro_subscription(ref=ref)
    paid = has_pro(row, now)
    route = route_word(store.route_of(token))
    plan = row["plan"] if paid and row else None
    state, until = _subscription_state(row, now) if paid and row else (None, None)
    # Free's day is London's. A subscriber's is their own, as the daily cap's is.
    today = clock.day_start(now, None if paid else clock.LONDON)
    if current != "off" and _tester(person):
        seat = store.pro_preview(ref) or {"state": "real", "enrolled_at": now, "teaser_dismissed_at": None}
        shown = seat["state"]
        if shown in PREVIEWS_PRO:
            paid, plan = True, plan or "monthly"
            state, until = shown if shown in ("cancelled", "past_due") else "active", until or now + 30 * 86400
        elif shown != "real":
            paid = False
        if shown in PREVIEWS_TRIAL:
            return _preview_trial(Standing(ref, route, False, None, True, "tester", clock.day_start(now, None),
                                           preview=shown, dismissed=seat["teaser_dismissed_at"]), PREVIEWS_TRIAL[shown], now)
        if shown == "trial_ended":
            return _preview_trial(Standing(ref, route, False, None, True, "tester", max(today, seat["enrolled_at"]), free_daily(),
                                           seat["teaser_dismissed_at"], shown), 0, now)
        return Standing(ref, route, paid, plan if paid else None, True, "tester",
                        max(today, 0 if paid else seat["enrolled_at"]), free_daily(), seat["teaser_dismissed_at"], shown,
                        state if paid else None, until if paid else None)
    seat = store.pro_pilot(ref) if current == "pilot" else store.pro_flag(ref) if current == "flag" else None
    cohort = current if seat else "none"
    if paid:
        return Standing(ref, route, True, plan, bool(seat) or current == "on", cohort, today, state=state, until=until)
    if analytics.is_friend(person):
        return None
    if seat and sellable(route) and (current == "pilot" or flags.is_on(_flagged(token, person, route))):
        # The day they joined, what they had sent before it doesn't count.
        return _in_trial(Standing(ref, route, False, None, True, cohort, max(today, seat["enrolled_at"]), free_daily(),
                                  seat["teaser_dismissed_at"]), now)
    if current == "on" and sellable(route):
        return _in_trial(Standing(ref, route, False, None, True, cohort, today, free_daily(), store.pro_teaser_dismissed(ref)), now)
    return None


def _in_trial(s: Standing, now: int) -> Standing:
    """Someone Pro reaches, with their trial if they have had one: all of Pro while it runs, and Free from the moment it ends,
    when what they sent in it no longer counts."""
    row = store.pro_trial(s.ref)
    if not row:
        return s
    if trial_days() and now < row["trial_ends_at"]:
        return replace(s, pro=True, state="trial", until=row["trial_ends_at"], since=clock.day_start(now, None), trial=row)
    return replace(s, since=max(s.since, row["trial_ends_at"] if row["trial_ends_at"] <= now else 0), trial=row)


def _preview_trial(s: Standing, left: int, now: int) -> Standing:
    """A trial as a tester asked to see it. Nothing is written, so its card is there each time."""
    ends = now + left * 86400
    row = {"trial_started_at": ends - 14 * 86400, "trial_ends_at": ends}
    return replace(s, pro=left > 0, state="trial" if left else None, until=ends if left else None, trial=row)


def _join(token: str, person: str, now: int) -> None:
    """Someone opened the web app: give them a place in the pilot if they have one coming."""
    current = mode()
    if current == "off":
        return
    ref = support.ref_for(person)
    if _tester(person):
        if not store.pro_preview(ref):
            store.set_pro_preview(ref, "real", restart=True, now=now)
        return
    if analytics.is_friend(person):
        return
    if current == "flag":
        _join_flag(token, person, ref, now)
        return
    if current != "pilot" or store.pro_pilot(ref):
        return
    route, cap = route_word(store.route_of(token)), pilot_cap()
    if not sellable(route) or store.pro_pilot_size() >= cap or has_pro(store.pro_subscription(ref=ref), now):
        return
    reason = store.got_value(token, person)
    if reason and store.join_pro_pilot(ref, route, cap, now):
        analytics.capture("pro_pilot_enrolled", person, {"route": route, "cohort": "pilot", "reason": reason})


def _begin_trial(token: str, person: str, platform: str | None, now: int) -> None:
    """Someone Pro reaches opened the app: their trial starts, once ever. Never for a tester (they have the preview), a
    friend, or anyone who has paid."""
    if mode() == "off" or not trial_days() or _tester(person):
        return
    s = standing(token, person, now)
    if s is None or s.pro or not s.offered or s.trial or store.pro_subscription(ref=s.ref):
        return
    if store.start_pro_trial(s.ref, s.route, now, now + trial_days() * 86400):
        _count_trial("trial_started", person, s, platform)


def _count_trial(name: str, person: str, s: Standing, platform: str | None) -> None:
    analytics.capture(name, person, {k: v for k, v in {"platform": platform, "route": s.route, **tags(s.cohort)}.items() if v is not None})


def _join_flag(token: str, person: str, ref: str, now: int) -> None:
    """DAASH_PRO=flag: this is where the flag's answer starts to change someone's app, so it is counted here, for
    those it is off for too: an experiment needs both."""
    route = route_word(store.route_of(token))
    if not sellable(route) or has_pro(store.pro_subscription(ref=ref), now):
        return
    answer = _flagged(token, person, route)
    if answer is None:
        return
    flags.exposed(FLAG, person, answer)
    if flags.is_on(answer) and not store.pro_flag(ref):
        store.join_pro_flag(ref, route, now)


def opened(token: str, person: str, now: int | None = None, platform: str | None = "pwa") -> dict[str, Any] | None:
    """For the apps' screens: join the pilot and start the trial if this is the moment, then the app's pro object."""
    now = int(time.time()) if now is None else now
    try:
        _join(token, person, now)
        _begin_trial(token, person, platform, now)
    except Exception:  # noqa: BLE001 - never stop a screen for this
        log.warning("pro join failed", exc_info=True)
    found = view(token, person, now, platform)
    return found if found is None or platform in WEB else app_view(found)


# What the native apps are told: the same states, with nothing in it to buy by.
_APP_VIEW = ("status", "state", "until", "left", "free", "source", "gates", "teaser", "trial", "broken", "preview")


def app_view(found: Mapping[str, Any]) -> dict[str, Any]:
    return {k: found[k] for k in _APP_VIEW if k in found}


def _times(n: int) -> str:
    return "once" if n == 1 else f"{n} times"


def _used_said(s: Standing, person: str, over: bool) -> str | None:
    """What they did with their trial, in our own counts. One that is none isn't said."""
    row = s.trial or {}
    used = PREVIEW_USED if s.preview else {
        "coach": store.chat_sent_since(person, row["trial_started_at"], row["trial_ends_at"]), "confidence": row.get("confidence_opens") or 0}
    said = [f"asked Coach {_times(used['coach'])}" if used["coach"] else "",
            f"checked goal confidence {_times(used['confidence'])}" if used["confidence"] and "confidence" in gates_for(s.route) else ""]
    said = [x for x in said if x]
    if not said:
        return None
    return ("You " if over else "So far you've ") + " and ".join(said) + "."


def _trial_view(s: Standing, person: str, now: int) -> dict[str, Any] | None:
    """{days_left, chip, ends, card}: the trial in words both apps draw as they are. Over: {days_left: 0, card}, and nothing
    once its last card has gone."""
    row = s.trial
    if not row:
        return None
    days = -(-(row["trial_ends_at"] - now) // 86400) if s.state == "trial" else 0
    n = f"{days} day{'' if days == 1 else 's'}"
    card = _trial_card(s, person, days, n, now)
    if not days:
        return {"days_left": 0, "card": card} if card else None
    return {"days_left": days, "chip": f"Pro trial · {n} left", "ends": _day_said(row["trial_ends_at"], now), "card": card}


def _trial_card(s: Standing, person: str, days: int, n: str, now: int) -> dict[str, Any] | None:
    row = s.trial or {}
    kind = ("ended" if not days else "ending" if row["trial_ends_at"] - now <= ENDING_AT
            else "started" if now - row["trial_started_at"] < STARTED_FOR else None)
    if kind is None or CARDS.index(kind) <= (CARDS.index(row["closed"]) if row.get("closed") in CARDS else -1):
        return None
    seen = row.get(f"{kind}_seen_at")
    if seen and now - seen >= CARD_STAYS[kind]:
        return None
    full, coach, deeper = "Goal confidence in full", "Coach, up to 30 messages a day", "Progress: long-range trends, records and recaps"
    scored = "confidence" in gates_for(s.route)
    has = [full, coach, deeper] if scored else [coach, deeper]
    ends = _day_said(row["trial_ends_at"], now)
    # Where on Today, for both apps: the first opens the trial, so it is above today's session. The rest wait under it.
    if kind == "started":
        return {"kind": kind, "place": "above", "title": f"Your {max(days, 1)}-day Pro trial has started" if days == trial_days() or s.preview else "You're on a Pro trial",
                "body": f"{'Goal confidence in full, up to' if scored else 'Up to'} 30 Coach messages a day and the deeper view of Progress are "
                        f"open to you until {ends}. Nothing to pay, and it ends by itself.", "has": has, "used": None}
    if kind == "ending":
        return {"kind": kind, "place": "below", "title": f"Your Pro trial ends in {n}", "body": "After that you're on Free, and nothing is charged.",
                "has": [], "used": _used_said(s, person, False)}
    return {"kind": kind, "place": "below", "title": "Your Pro trial has ended. Here's what you had", "body": None, "has": has, "used": _used_said(s, person, True)}


def trial_card(token: str, person: str, kind: str, action: str, platform: str | None, now: int | None = None) -> bool:
    """A trial card came into view ("seen") or was closed, on any platform. A preview's writes and counts nothing."""
    now = int(time.time()) if now is None else now
    if kind not in CARDS or action not in ("seen", "closed"):
        return False
    s = standing(token, person, now)
    if s is None or not s.trial or s.preview:
        return True
    if action == "closed":
        # A late word about an earlier card, from a device that was offline, never brings a later one back.
        if CARDS.index(kind) > (CARDS.index(s.trial["closed"]) if s.trial.get("closed") in CARDS else -1):
            store.close_pro_trial_card(s.ref, kind)
    elif store.note_pro_trial(s.ref, f"{kind}_seen_at", now) and kind == "ending":
        _count_trial("trial_reminder_viewed", person, s, platform)
    return True


def confidence_opened(person: str, now: int | None = None) -> None:
    """Goal confidence was opened: counted while they're in their trial, for what its cards say."""
    if mode() != "off" and trial_days():
        store.count_trial_confidence(support.ref_for(person), int(time.time()) if now is None else now)


def _day_said(at: int | None, now: int) -> str | None:
    """"30 January", on the runner's own calendar; with its year when that is most of a year away."""
    if not at:
        return None
    day = datetime.fromtimestamp(at, clock.zone() or clock.LONDON)
    return f"{day.day} {day:%B}" + (f" {day.year}" if at - now > 180 * 86400 else "")


def view(token: str, person: str, now: int | None = None, platform: str | None = None) -> dict[str, Any] | None:
    """The web app's pro object, or None when this account is shown nothing of Pro (and on any failure).

    {status: free | trial | pro, plan, state: trial | active | past_due | cancelled | ended, until, left, free,
     links: {monthly, yearly}, portal, source, gates, teaser, trial, broken}

    until is the day it renews or ends, in words. gates is what is locked while they are free, teaser whether Today may
    show it. source is the sign-in route's word, so the card names only what that account gets. trial is _trial_view's.
    broken: a subscriber's watch connection has needed them for two days (store.broken_connection). A tester has preview,
    the state they asked for, and unsellable ("link") when there is no checkout link set.
    """
    now = int(time.time()) if now is None else now
    try:
        s = standing(token, person, now)
        if s is None:
            return None
        tester = {"preview": s.preview, "unsellable": None if for_sale() else "link"} if s.preview else {}
        quiet = s.dismissed is not None and now - s.dismissed < TEASER_QUIET
        if s.trial and not s.pro and not s.preview and store.note_pro_trial(s.ref, "ended_noted_at", now):
            _count_trial("trial_ended", person, s, platform)
        trial = None if s.paying else _trial_view(s, person, now)
        card = bool(trial and trial["card"])
        return {
            "status": "trial" if s.state == "trial" else "pro" if s.pro else "free", "plan": s.plan, "state": s.state,
            "until": _day_said(s.until, now), "left": None if s.pro else s.left(person), "free": free_daily(),
            "links": {plan: checkout_link(plan, s.ref) if for_sale() else None for plan in PLANS},
            "portal": _env("DAASH_PRO_PORTAL_URL") or None, "source": "garmin" if s.route == PASSWORD else s.route,
            "gates": [] if s.pro else list(gates_for(s.route)), "teaser": not s.pro and not quiet and not card,
            **({"trial": trial} if trial else {}),
            **({"broken": True} if s.paying and not s.preview and store.broken_connection(token) else {}), **tester}
    except Exception:  # noqa: BLE001 - never stop a screen for this
        log.warning("pro view failed", exc_info=True)
        return None


def allowance(token: str, person: str, cap: int, now: int | None = None) -> dict[str, Any] | None:
    """Today's Coach messages, for every platform: {cap, used, left, free, resets}, or None where only the daily cap applies.
    resets is there only when it isn't simply tomorrow.

    free says whether these are the free messages (their count is always shown) or a subscriber's day (only shown near
    its end). It names no plan and no price, so the native apps can have it."""
    try:
        s = standing(token, person, now)
        if s is None or not (s.pro or s.offered):
            return None
        limit, used = cap if s.pro else min(cap, s.free), s.used(person)
        return {"cap": limit, "used": min(used, limit), "left": max(0, limit - used), "free": not s.pro,
                **({"resets": resets(now)} if not s.pro and resets(now) else {})}
    except Exception:  # noqa: BLE001 - never stop a screen for this
        log.warning("coach allowance failed", exc_info=True)
        return None


def locked(token: str, person: str, feature: str, now: int | None = None) -> Standing | None:
    """For the app's routes: None lets the request through; otherwise who was stopped, at Coach or Goal confidence.

    Any failure in the check itself lets the request through (and is logged): our failure never locks anyone out.
    """
    if mode() == "off":
        return None
    try:
        s = standing(token, person, now)
        if s is None or s.pro or not s.offered:
            return None
        if feature == "coach":
            return None if s.left(person) > 0 else s
        return s if feature in gates_for(s.route) else None
    except Exception:  # noqa: BLE001
        log.warning("pro check failed; letting the request through", exc_info=True)
        return None


def progress_gate(token: str, person: str, now: int | None = None) -> str | None:
    """Progress's deeper view for this account: "open", "locked" (Free, which is sent the titles and one line of each), or None
    where Pro has nothing to do with them, whose Progress is as it was. Nor is there one when the check fails."""
    try:
        s = standing(token, person, now)
        return None if s is None else "open" if s.pro else "locked" if s.offered else None
    except Exception:  # noqa: BLE001
        log.warning("pro check for progress failed", exc_info=True)
        return None


def sells_confidence(token: str | None, person: str) -> bool:
    """Whether the offer covers this person's Goal confidence: who gets the new one while it isn't on for everyone
    (confidence_switch.py). A failure says no, which is the screen everyone else has."""
    if not token:
        return False
    try:
        s = standing(token, person)
        return s is not None and "confidence" in gates_for(s.route) and (s.pro or s.offered)
    except Exception:  # noqa: BLE001
        log.warning("pro check for goal confidence failed", exc_info=True)
        return False


# Goal confidence on Free: the race, the runner's own goal, the score, the estimated finish time and one sentence. The
# rest never leaves the server: what the score rests on, the gap to the goal, what would close it, this week's change,
# the trend and past builds. A field added to the answer later is locked until it is named here.
_CONFIDENCE_FREE = ("state", "version", "race", "goal", "can_target", "score", "score_said", "band", "band_said", "headline",
                    "honest", "data_note", "weeks_left", "days_left", "finish_only", "taper", "today", "units", "feel")
# The estimate without what it is worked out from, which is one of the reasons.
_ESTIMATE_FREE = ("seconds", "low", "high", "said", "range_said")


def _confidence_headline(answer: Mapping[str, Any]) -> str:
    """The new screen's own headline can name the estimate, or what is short: this one says the band alone."""
    race, said = answer.get("race") or {}, (answer.get("goal") or {}).get("said")
    name = race.get("phrase") or "your race"
    whole = f"your {said} goal for {name}" if said else f"finishing {name}"
    return {"on_track": f"Your training supports {whole}.",
            "building": f"You're building toward {whole}."}.get(str(answer.get("band")), f"There's more to build for {whole}.")


def confidence_summary(answer: Mapping[str, Any]) -> dict[str, Any]:
    out = {k: answer[k] for k in _CONFIDENCE_FREE if k in answer}
    if answer.get("estimate"):
        out["estimate"] = {k: answer["estimate"][k] for k in _ESTIMATE_FREE if k in answer["estimate"]}
    if answer.get("version") and answer.get("state") == "ok":
        out["headline"] = _confidence_headline(answer)
    if line := today_line(answer):
        out["pro_line"] = line
    return out


def _short_words(said: str) -> str:
    """"13 minutes" as a runner writes it: 13 min."""
    return said.replace(" minutes", " min").replace(" minute", " min").replace(" seconds", " sec").replace(" second", " sec")


def _gap_line(answer: Mapping[str, Any]) -> str | None:
    gap, goal = answer.get("gap") or {}, (answer.get("goal") or {}).get("said")
    if not gap or not goal:
        return None
    words, seconds = _short_words(str(gap.get("said") or "")), gap.get("seconds") or 0
    return f"You're {words} off {goal}." if seconds > 0 else f"You're {words} inside {goal}." if seconds < 0 else f"You're right on {goal}."


def today_line(answer: Mapping[str, Any]) -> dict[str, str] | None:
    """What Today says to Free about Pro, under the score: {title, line}, about their own goal. None when there is no
    score, since there is then nothing of theirs to say."""
    if answer.get("state") != "ok":
        return None
    gap, race = _gap_line(answer), (answer.get("race") or {}).get("phrase") or (answer.get("race") or {}).get("name") or "your race"
    if gap and ((answer.get("gap") or {}).get("seconds") or 0) > 0:
        return {"title": gap, "line": "Pro shows how to close it."}
    return {"title": gap or f"You're at {answer.get('score_said') or answer.get('score')} of 100 for {race}.",
            "line": "Pro shows what would make you faster." if gap else "Pro shows what would raise it."}


def confidence_teaser(answer: Mapping[str, Any]) -> dict[str, Any]:
    """What Free sees of the rest, in words made for it: {gap_line, first: {text, why}, first_title, hook, locked: [{key, title, hook}]}.

    The gap and the first thing that would help are given whole. The rest is its real headings, each with one line of
    the runner's own figures (confidence_hooks) and never what it says. With no goal time, or nothing to close, the hook is about going faster instead.
    """
    gap, goal = answer.get("gap") or {}, (answer.get("goal") or {}).get("said")
    actions = [a for a in answer.get("actions") or [] if a.get("text")]
    titles = {f.get("key"): f.get("title") for f in answer.get("factors") or []}
    short, more = (gap.get("seconds") or 0) > 0 and bool(goal), max(0, len(actions) - 1)
    words = _short_words(str(gap.get("said") or ""))
    changes = f"{more} more change{'' if more == 1 else 's'} would help"
    hook = (f"{changes} close your gap." if short and more else f"See how to close your {words} gap." if short
            else "See what would make your next race faster.")
    # A figure of their own where there is one (confidence_hooks), else what the row covers.
    own = answer.get("hooks") or {}
    rows = [("actions", "What else would help", "The other changes worth making, in order." if more else None),
            ("pace", titles.get("pace"), "Your pace now, and the pace your goal takes."),
            ("endurance", titles.get("endurance"), "Your longest runs, and what's typical for your race.")]
    return {"gap_line": _gap_line(answer), "first_title": "What would help most",
            "first": {"text": actions[0]["text"], "why": actions[0].get("why") or ""} if actions else None,
            "hook": hook, "locked": [{"key": k, "title": t, "hook": own.get(k) or h} for k, t, h in rows if t and h]}


def confidence_locked(answer: Mapping[str, Any]) -> dict[str, Any]:
    """The summary with the teaser, and nothing of what it stands for. `factors` and `how` are there because a native app
    from before the teaser draws an answer by them."""
    return {**confidence_summary(answer), "locked": True, "teaser": confidence_teaser(answer), "factors": [], "how": answer.get("how") or ""}


def paywall_hit(person: str, platform: str | None, s: Standing, feature: str) -> None:
    """Someone on Free was stopped where Pro would have carried on. `sold`: whether they were offered it there."""
    analytics.capture("pro_paywall_hit", person, {k: v for k, v in {
        "platform": platform, "feature": feature, "trigger": TRIGGERS[feature], "route": s.route, **tags(s.cohort),
        "sold": platform in WEB}.items() if v is not None})


def coach_sent(token: str, person: str, platform: str | None) -> None:
    """A Coach message was kept: coach_limit_reached when it was the last of today's free ones, so once a day, on every platform."""
    if mode() == "off":
        return
    try:
        s = standing(token, person)
        if s is None or s.pro or not s.offered or s.preview not in (None, "real") or s.used(person) != s.free:
            return
        analytics.capture("coach_limit_reached", person, {k: v for k, v in {
            "platform": platform, "trigger": TRIGGERS["coach"], "route": s.route, **tags(s.cohort)}.items() if v is not None})
    except Exception:  # noqa: BLE001 - counting never stops a message
        log.warning("coach limit not counted", exc_info=True)


def dismiss_teaser(token: str, person: str, now: int | None = None) -> None:
    """Today's teaser closed: quiet for TEASER_QUIET, on every device."""
    s = standing(token, person, now)
    if s is None or not s.offered or s.pro:
        return
    store.dismiss_pro_teaser(s.ref, now)
    analytics.capture("pro_teaser_dismissed", person, {"feature": "today", "route": s.route, **tags(s.cohort)})


def preview(person: str, state: str, now: int | None = None) -> bool:
    """A tester's own switch between the states. False, and nothing written, for anyone else."""
    if mode() == "off" or state not in PREVIEWS or not _tester(person):
        return False
    store.set_pro_preview(support.ref_for(person), state, restart=state == "free", now=now)
    return True


def note_checkout(token: str, person: str, plan: str, trigger: str | None = None) -> None:
    """A tap on a Pro checkout button: kept (ref, route, plan, paywall) so the payment that follows can say which route
    paid and which paywall led to it."""
    store.note_pro_checkout(support.ref_for(person), route_word(store.route_of(token)), plan, opened_from=trigger)


# -- Stripe ------------------------------------------------------------------------------

def checkout_plan(session: Mapping[str, Any]) -> str | None:
    """The Pro plan a checkout session bought, or None when it isn't Pro (a Back Daash payment).

    Stripe's checkout.session.completed doesn't carry its line items (they need an API call), so the
    reliable mark in the event itself is the metadata set on the Payment Link (plan=pro_monthly or
    pro_yearly), which Stripe copies onto every checkout session the link makes. Line items, where an
    event has them, are checked against the Pro Price ids too.
    """
    if session.get("mode") != "subscription":
        return None
    meta = session.get("metadata")
    if isinstance(meta, Mapping) and meta.get("plan") in METADATA_PLANS:
        return METADATA_PLANS[meta["plan"]]
    items = (session.get("line_items") or {}).get("data") if isinstance(session.get("line_items"), Mapping) else None
    for item in items or []:
        price = (item.get("price") or {}).get("id") if isinstance(item, Mapping) and isinstance(item.get("price"), Mapping) else None
        if plan_for_price(price):
            return plan_for_price(price)
    return None


def subscription_price(sub: Mapping[str, Any]) -> str | None:
    items = (sub.get("items") or {}).get("data") if isinstance(sub.get("items"), Mapping) else None
    for item in items or []:
        if isinstance(item, Mapping) and isinstance(item.get("price"), Mapping) and isinstance(item["price"].get("id"), str):
            return item["price"]["id"]
    plan = sub.get("plan")
    return plan.get("id") if isinstance(plan, Mapping) and isinstance(plan.get("id"), str) else None


def period_end(sub: Mapping[str, Any]) -> int | None:
    """When the paid period ends: on the subscription in older Stripe API versions, on its items from 2025-03-31."""
    if isinstance(sub.get("current_period_end"), int):
        return sub["current_period_end"]
    items = (sub.get("items") or {}).get("data") if isinstance(sub.get("items"), Mapping) else None
    ends = [i["current_period_end"] for i in items or [] if isinstance(i, Mapping) and isinstance(i.get("current_period_end"), int)]
    return max(ends) if ends else None


def ends_at(sub: Mapping[str, Any]) -> int | None:
    """When a subscription that was cancelled ahead of time stops, or None while it is set to renew."""
    if isinstance(sub.get("cancel_at"), int):
        return sub["cancel_at"]
    return period_end(sub) if sub.get("cancel_at_period_end") else None


def _renews(start: int, plan: str) -> int:
    """The same day next month or next year, or that month's last day: when Stripe charges again. A checkout doesn't say
    it, and the subscription's own events, which do, may not come until something changes."""
    day = datetime.fromtimestamp(start, timezone.utc)
    year, month = (day.year + 1, day.month) if plan == "yearly" else (day.year + day.month // 12, day.month % 12 + 1)
    return int(day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1])).timestamp())


def cohort_of(ref: str) -> str:
    if _tester_ref(ref):
        return "tester"
    seats = {"pilot": store.pro_pilot, "flag": store.pro_flag}
    # In both: whichever offer is running now.
    for cohort in sorted(seats, key=lambda c: c != mode()):
        if seats[cohort](ref):
            return cohort
    return "none"


def _person_props(status: str, plan: str) -> dict[str, Any]:
    return {"pro_status": status, "pro_plan": said_plan(plan)}


def paid(session: Mapping[str, Any], plan: str, created: int, now: int) -> str:
    """A Pro checkout: kept in pro_subscriptions, and one pro_subscribed. Never a supporter."""
    currency = str(session.get("currency") or "").lower()[:3] or None
    ref = support.clean_ref(session.get("client_reference_id"))
    if not ref:
        # A link without the person's reference: counted, but nobody to give Pro to. Shouldn't happen (the app's
        # links always carry it); the portal and Stripe still have the payment.
        log.warning("pro checkout without a reference")
        analytics.capture_person("pro_subscribed", "anonymous", {k: v for k, v in
                                 {"plan": said_plan(plan), "currency": currency, "route": "unknown"}.items() if v})
        return "pro_anonymous"
    subscription = session.get("subscription") if isinstance(session.get("subscription"), str) else None
    customer = session.get("customer") if isinstance(session.get("customer"), str) else None
    saved = store.save_pro_subscription(ref, plan=plan, status="active", subscription=subscription, customer=customer,
                                        price=None, current_period_end=_renews(created, plan), updated_at=created, now=now)
    if not saved:
        return "stale"
    store.end_pro_preview(ref)  # a tester who paid with a test card wants to see what that bought
    route = store.pro_checkout_route(ref) or "unknown"
    analytics.capture_person("pro_subscribed", ref, {k: v for k, v in
                             {"plan": said_plan(plan), "trigger": store.pro_checkout_from(ref), "currency": currency, "route": route,
                              **tags(cohort_of(ref))}.items() if v},
                             _person_props("active", plan))
    return "pro"


def _ending(sub: Mapping[str, Any], before: Any) -> str | None:
    """The word for a cancellation asked for (or taken back) before the paid month is out, which Stripe tells as a
    changed cancel_at / cancel_at_period_end on a subscription that is still active. None when neither changed."""
    if not isinstance(before, Mapping) or not {"cancel_at", "cancel_at_period_end"} & set(before):
        return None
    was = bool(before.get("cancel_at", sub.get("cancel_at")) or before.get("cancel_at_period_end", sub.get("cancel_at_period_end")))
    ends = bool(sub.get("cancel_at") or sub.get("cancel_at_period_end"))
    return None if was == ends else "cancel_scheduled" if ends else "cancel_withdrawn"


def subscription_changed(kind_of: str, sub: Mapping[str, Any], row: Mapping[str, Any], created: int, now: int,
                         before: Any = None) -> str:
    """customer.subscription.updated / .deleted for a Pro subscription, found by its id."""
    status = "canceled" if kind_of == "customer.subscription.deleted" else str(sub.get("status") or "")
    if status not in ACTIVE and status not in ENDED:
        return "unchanged"  # incomplete: the first payment hasn't settled; nothing to change yet
    end = period_end(sub)
    reason = (sub.get("cancellation_details") or {}).get("reason") if isinstance(sub.get("cancellation_details"), Mapping) else None
    if status == "canceled" and reason in UNPAID_CANCEL:
        end = min(end or created, created)
    price = subscription_price(sub)
    plan = plan_for_price(price) or row["plan"]
    customer = sub.get("customer") if isinstance(sub.get("customer"), str) else None
    saved = store.save_pro_subscription(row["ref"], plan=plan, status=status, subscription=row["subscription"],
                                        customer=customer, price=price, current_period_end=end, cancel_at=ends_at(sub), updated_at=created, now=now)
    if not saved:
        return "stale"
    if status != row["status"] or plan != row["plan"]:
        analytics.capture_person("pro_status_changed", row["ref"], {"status": status, "plan": said_plan(plan), **tags(cohort_of(row["ref"]))},
                                 _person_props(status, plan))
    elif status in ACTIVE and (word := _ending(sub, before)):
        # Pro carries on until the period ends; without this a pilot shorter than a month would see no cancellations.
        analytics.capture_person("pro_status_changed", row["ref"], {"status": word, "plan": said_plan(plan), **tags(cohort_of(row["ref"]))})
    # Once a cancellation, when it is asked for: the end of a period that was already cancelled isn't another.
    asked = status in ACTIVE and ends_at(sub) is not None
    if not row.get("cancel_at") and row["status"] != "canceled" and (asked or status == "canceled"):
        began = sub["start_date"] if isinstance(sub.get("start_date"), int) else row["created_at"]
        analytics.capture_person("subscription_cancelled", row["ref"], {k: v for k, v in {
            "plan": said_plan(plan), "trigger": store.pro_checkout_from(row["ref"]), "days_since_start": max(0, created - began) // 86400,
            "reason": "payment_failed" if reason in UNPAID_CANCEL else "asked", **tags(cohort_of(row["ref"]))}.items() if v is not None})
    return status
