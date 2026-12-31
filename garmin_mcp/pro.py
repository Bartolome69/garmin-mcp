"""Daash Pro (Dec 21): a paid tier for the Daash app only. Off until it is switched on.

The MCP connector (Claude, ChatGPT and the other chats) stays free and is never
touched by any of this: only the app's own HTTP routes look here.

There are two offers, one at a time:

- DAASH_PRO=on: Coach only. An eligible account gets DAASH_PRO_FREE_MESSAGES
  Coach messages in all (the taste), then is asked to take Daash Pro, £4.99 a
  month or £49 a year through two Stripe Payment Links.
- DAASH_PRO=pilot (Dec 28): the app pilot. Up to DAASH_PRO_PILOT_CAP people who
  have already got something out of Daash (store.got_value) join when they open
  the web app, and only they see anything. They are offered Pro at £4.99 a month
  for three things in the web app: Goal confidence's breakdown and estimate,
  changing the plan in the app, and Coach past DAASH_PRO_PILOT_FREE_MESSAGES
  messages counted from the day they joined. Everyone else's app is as it was.

DAASH_PRO=flag (Dec 30) is the pilot's offer to whoever PostHog's `daash-pro` flag is on for (flags.py), read
in this process, so who gets it changes without a restart. The flag stands in for the pilot's cap and its "has
got something out of Daash" rule. They join on opening the web app, as in the pilot.

Pro has the same daily Coach cap as everyone (CHAT_DAILY_MESSAGE_CAP), and a
subscription is honoured in every mode, off included.

Switches, all read on every call so a Fly secret change needs only a restart:

- DAASH_PRO: off (the default: no gate, no teaser, no new events; a subscriber
  keeps their row on You and Manage subscription) | test (only the accounts in
  DAASH_PRO_TESTERS, who see the pilot's screens and can switch between its
  states, for a run with Stripe's test-mode links and cards) | pilot | flag | on. A forced value always wins:
  PostHog is asked only when this is `flag`, and if it can't answer nobody is offered or locked out of anything.
- DAASH_PRO_PILOT_CAP: how many people can join the pilot, default 200.
  Testers take no place. Lowering it removes nobody who has joined.
- DAASH_PRO_PILOT_FREE_MESSAGES: the pilot's free Coach messages, default 3.
- DAASH_PRO_PRIVATE_NOTE: a line the checkout card shows to the accounts it
  concerns and to nobody else (note_for). Until it is set those accounts are
  not asked to pay, so nobody can buy without having read it.
- DAASH_PRO_ROUTES (on and flag): which sign-in routes (users.route) may be asked to pay. The flag only narrows it.
  Default "official,intervals,suunto,polar". An account on the Garmin password
  route (route NULL) is named "password" here and is left out unless added, and always left out of `flag`.
- DAASH_PRO_FREE_MESSAGES (on only): Coach messages before the gate, default 10. Counted
  from chat_messages (role 'user'), as the daily cap is, so nothing per person
  is held in memory.
- DAASH_PRO_LINK_MONTHLY, DAASH_PRO_LINK_YEARLY: the Payment Link URLs. Each
  carries client_reference_id = support.ref_for(person), as Back Daash does.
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

import logging
import os
import time
from dataclasses import dataclass
from typing import Any, Mapping
from urllib.parse import urlencode

from . import analytics, flags, store, support

log = logging.getLogger(__name__)

MODES = ("off", "test", "pilot", "flag", "on")
FLAG = "daash-pro"  # PostHog's flag, for DAASH_PRO=flag
DEFAULT_ROUTES = "official,intervals,suunto,polar"
# users.route NULL (a Garmin password sign-in), as DAASH_PRO_ROUTES and analytics name it.
PASSWORD = "password"
ROUTE_WORDS = (PASSWORD, "official") + store.PROVIDER_ROUTES
PLANS = ("monthly", "yearly")
# Payment Link metadata plan=pro_monthly / pro_yearly, copied by Stripe onto each checkout session.
METADATA_PLANS = {"pro_monthly": "monthly", "pro_yearly": "yearly"}

# Stripe subscription statuses. Access while active or trialing, and while past_due: the grace
# period while Stripe retries the card. canceled keeps Pro until the period that was paid for ends.
ACTIVE = frozenset({"active", "trialing", "past_due"})
ENDED = frozenset({"canceled", "unpaid", "incomplete_expired", "paused"})
# A cancellation Stripe made because the money never came: no paid period left to run out.
UNPAID_CANCEL = frozenset({"payment_failed", "payment_disputed"})

# What the send answers when the free messages are used. The web app draws the Pro card in its
# place; the native app shows these words as a plain error, so they name no price and no link there.
REFUSED_WEB = ("You've used your free Coach messages. Daash Pro gives you Coach chat with no "
               "free-message limit.")
REFUSED_NATIVE = ("You've used your free Coach messages. Your earlier conversations are still here, "
                  "and Daash in Claude and ChatGPT stays free.")
REFUSED_CONFIDENCE = "Your estimated finish time is part of Daash Pro."
REFUSED_PLAN = ("Moving and changing sessions in the app is part of Daash Pro. "
                "Changing your plan in ChatGPT or Claude stays free.")

# What the pilot gates, and every place in the app its offer can be opened from (analytics' `feature`).
GATES = ("confidence", "plan_edit", "coach")
FEATURES = GATES + ("today", "you")
# Accounts whose workouts Daash can't put on a calendar have no plan to change in the app and no goal race to
# score, so Coach is all Pro would give them, and all the card says.
COACH_ONLY = frozenset({"suunto", "polar"})
TEASER_QUIET = 7 * 86400
# What a tester can ask to see. "real" is their own subscription and their own count of messages.
PREVIEWS = ("real", "free", "limit", "pro")


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def mode() -> str:
    found = _env("DAASH_PRO").lower()
    return found if found in MODES else "off"


def routes() -> frozenset[str]:
    raw = os.environ.get("DAASH_PRO_ROUTES")
    words = (DEFAULT_ROUTES if raw is None or not raw.strip() else raw).split(",")
    return frozenset(w.strip().lower() for w in words if w.strip().lower() in ROUTE_WORDS)


def flag_routes() -> frozenset[str]:
    """The routes the flag may choose from: DAASH_PRO_ROUTES, never the password one even when it is listed there."""
    return routes() - {PASSWORD}


def _flagged(token: str, person: str, route: str) -> flags.Value | None:
    """The daash-pro flag's answer for this person. None when it wasn't asked (their route) or couldn't say."""
    if route not in flag_routes():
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


def free_messages() -> int:
    return _count("DAASH_PRO_FREE_MESSAGES", 10)


def pilot_cap() -> int:
    return _count("DAASH_PRO_PILOT_CAP", 200)


def pilot_free_messages() -> int:
    return _count("DAASH_PRO_PILOT_FREE_MESSAGES", 3)


def _ids(name: str) -> frozenset[str]:
    return frozenset(i.strip() for i in _env(name).split(",") if i.strip())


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


def note_for(route: str) -> str | None:
    """The private line this account must have read before paying, or None when there is nothing to say."""
    return _env("DAASH_PRO_PRIVATE_NOTE") or None if route == PASSWORD else None


def unsellable(route: str) -> str | None:
    """Why the pilot can't take this account's money yet ("link" or "note"), or None when it can.

    Nobody is gated without a way to pay: an account that can't be sold to isn't asked to."""
    if not _env("DAASH_PRO_LINK_MONTHLY"):
        return "link"
    return "note" if route == PASSWORD and not note_for(route) else None


def gates_for(route: str) -> tuple[str, ...]:
    return ("coach",) if route in COACH_ONLY else GATES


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
    pro: bool
    plan: str | None = None
    offer: str | None = None  # "pilot" (the flag's too), "coach" (DAASH_PRO=on), or None: nothing is offered or gated
    cohort: str = "none"      # "pilot", "flag", "tester" or "none"
    since: int = 0            # Coach messages count against the free ones from here
    free: int = 0
    spent: bool = False       # a tester asked to see the free messages used up
    dismissed: int | None = None
    preview: str | None = None

    def left(self, person: str) -> int:
        return 0 if self.spent else max(0, self.free - store.chat_sent_since(person, self.since))


def standing(token: str, person: str, now: int | None = None) -> Standing | None:
    """This account's standing, or None when Pro has nothing to do with it. Reads only, and raises on failure."""
    now = int(time.time()) if now is None else now
    ref, current = support.ref_for(person), mode()
    row = store.pro_subscription(ref=ref)
    paid = has_pro(row, now)
    route = route_word(store.route_of(token))
    plan = row["plan"] if paid and row else None
    if current != "off" and _tester(person):
        seat = store.pro_preview(ref) or {"state": "real", "enrolled_at": now, "teaser_dismissed_at": None}
        state = seat["state"]
        pro = paid if state == "real" else state == "pro"
        return Standing(ref, route, pro, (plan or "monthly") if pro else None, "pilot", "tester", seat["enrolled_at"],
                        pilot_free_messages(), state == "limit", seat["teaser_dismissed_at"], state)
    seat = store.pro_pilot(ref) if current == "pilot" else store.pro_flag(ref) if current == "flag" else None
    cohort = current if seat else "none"
    if paid:
        return Standing(ref, route, True, plan, "pilot" if seat else None, cohort)
    if seat and not unsellable(route) and (current == "pilot" or flags.is_on(_flagged(token, person, route))):
        return Standing(ref, route, False, None, "pilot", cohort, seat["enrolled_at"], pilot_free_messages(),
                        dismissed=seat["teaser_dismissed_at"])
    if current == "on" and route in routes():
        return Standing(ref, route, False, None, "coach", cohort, 0, free_messages())
    return None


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
    if current == "flag":
        _join_flag(token, person, ref, now)
        return
    if current != "pilot" or store.pro_pilot(ref):
        return
    route, cap = route_word(store.route_of(token)), pilot_cap()
    if unsellable(route) or store.pro_pilot_size() >= cap or has_pro(store.pro_subscription(ref=ref), now):
        return
    reason = store.got_value(token, person)
    if reason and store.join_pro_pilot(ref, route, cap, now):
        analytics.capture("pro_pilot_enrolled", person, {"route": route, "cohort": "pilot", "reason": reason})


def _join_flag(token: str, person: str, ref: str, now: int) -> None:
    """DAASH_PRO=flag: this is where the flag's answer starts to change someone's app, so it is counted here, for
    those it is off for too: an experiment needs both."""
    route = route_word(store.route_of(token))
    if unsellable(route) or has_pro(store.pro_subscription(ref=ref), now):
        return
    answer = _flagged(token, person, route)
    if answer is None:
        return
    flags.exposed(FLAG, person, answer)
    if flags.is_on(answer) and not store.pro_flag(ref):
        store.join_pro_flag(ref, route, now)


def opened(token: str, person: str, now: int | None = None) -> dict[str, Any] | None:
    """For the web app's screens: join the pilot if this is the moment, then the app's pro object."""
    now = int(time.time()) if now is None else now
    try:
        _join(token, person, now)
    except Exception:  # noqa: BLE001 - never stop a screen for this
        log.warning("pro pilot join failed", exc_info=True)
    return view(token, person, now)


def view(token: str, person: str, now: int | None = None) -> dict[str, Any] | None:
    """The app's pro object, or None when Pro has nothing to do with this account (and on any failure).

    {status: free | taste | pro, left, free, plan, links: {monthly, yearly}, portal, source}

    source is the sign-in route's word (password, official, intervals, suunto, polar), so the card's benefits name
    only what that account gets: workouts reach a Garmin watch, an Intervals.icu calendar, or no watch at all.

    Someone in the pilot also has pilot (true), gates (what is locked while they are free), teaser (whether Today
    may show it) and note (note_for); a tester has preview, the state they asked for, and unsellable.
    """
    now = int(time.time()) if now is None else now
    try:
        s = standing(token, person, now)
        if s is None:
            return None
        left = None if s.pro else s.left(person)
        stop = unsellable(s.route) if s.offer == "pilot" else None
        plans = () if stop else ("monthly",) if s.offer == "pilot" else PLANS
        out: dict[str, Any] = {
            "status": "pro" if s.pro else "taste" if left else "free", "left": left, "free": s.free, "plan": s.plan,
            "links": {plan: checkout_link(plan, s.ref) if plan in plans else None for plan in PLANS},
            "portal": _env("DAASH_PRO_PORTAL_URL") or None, "source": s.route}
        if s.offer == "pilot":
            quiet = s.dismissed is not None and now - s.dismissed < TEASER_QUIET
            out |= {"pilot": True, "gates": [] if s.pro else list(gates_for(s.route)), "teaser": not s.pro and not quiet,
                    "note": note_for(s.route)}
        if s.preview:
            out |= {"preview": s.preview, "unsellable": stop}
        return out
    except Exception:  # noqa: BLE001 - never stop a screen for this
        log.warning("pro view failed", exc_info=True)
        return None


def locked(token: str, person: str, feature: str, now: int | None = None) -> Standing | None:
    """For the app's routes: None lets the request through; otherwise who was stopped at one of the pilot's gates.

    Any failure in the check itself lets the request through (and is logged): our failure never locks anyone out.
    """
    if mode() == "off":
        return None
    try:
        s = standing(token, person, now)
        if s is None or s.pro or s.offer is None:
            return None
        if feature == "coach":
            return None if s.left(person) > 0 else s
        return s if s.offer == "pilot" and feature in gates_for(s.route) else None
    except Exception:  # noqa: BLE001
        log.warning("pro check failed; letting the request through", exc_info=True)
        return None


def sells_confidence(token: str | None, person: str) -> bool:
    """Whether Goal confidence is part of what Pro offers this person, or of what they pay for: who gets the new one
    while it isn't on for everyone (confidence_switch.py). A failure says no, which is the screen everyone else has."""
    if not token:
        return False
    try:
        s = standing(token, person)
        return s is not None and "confidence" in gates_for(s.route) and (s.pro or s.offer == "pilot")
    except Exception:  # noqa: BLE001
        log.warning("pro check for goal confidence failed", exc_info=True)
        return False


# What a locked Goal confidence still says: the race, the runner's own goal, the score and one sentence. The rest never
# leaves the server: the estimate, the gap to the goal, what would help, what the score rests on, this week's change,
# the trend and past builds. A field added to the answer later is locked until it is named here.
_CONFIDENCE_FREE = ("state", "version", "race", "goal", "can_target", "score", "score_said", "band", "band_said", "headline",
                    "honest", "weeks_left", "days_left", "finish_only", "taper", "today", "units")


def _confidence_headline(answer: Mapping[str, Any]) -> str:
    """The new screen's own headline can name the estimate, or what is short: this one says the band alone."""
    race, said = answer.get("race") or {}, (answer.get("goal") or {}).get("said")
    name = race.get("phrase") or "your race"
    whole = f"your {said} goal for {name}" if said else f"finishing {name}"
    return {"on_track": f"Your training supports {whole}.",
            "building": f"You're building toward {whole}."}.get(str(answer.get("band")), f"There's more to build for {whole}.")


def confidence_summary(answer: Mapping[str, Any]) -> dict[str, Any]:
    out = {k: answer[k] for k in _CONFIDENCE_FREE if k in answer}
    if answer.get("version") and answer.get("state") == "ok":
        out["headline"] = _confidence_headline(answer)
    return out


def confidence_locked(answer: Mapping[str, Any]) -> dict[str, Any]:
    """The summary, with only the names of what is behind the lock."""
    return {**confidence_summary(answer), "locked": True,
            "behind": [f["title"] for f in answer.get("factors") or [] if f.get("title")]}


def paywall_hit(person: str, platform: str | None, s: Standing, feature: str) -> None:
    analytics.capture("pro_paywall_hit", person, {k: v for k, v in {
        "platform": platform, "feature": feature, "route": s.route, **tags(s.cohort)}.items() if v})


def dismiss_teaser(token: str, person: str, now: int | None = None) -> None:
    """Today's teaser closed: quiet for TEASER_QUIET, on every device."""
    s = standing(token, person, now)
    if s is None or s.offer != "pilot" or s.pro:
        return
    store.dismiss_pro_teaser(s.ref, now)
    analytics.capture("pro_teaser_dismissed", person, {"feature": "today", "route": s.route, **tags(s.cohort)})


def preview(person: str, state: str, now: int | None = None) -> bool:
    """A tester's own switch between the pilot's states. False, and nothing written, for anyone else."""
    if mode() == "off" or state not in PREVIEWS or not _tester(person):
        return False
    store.set_pro_preview(support.ref_for(person), state, restart=state == "free", now=now)
    return True


def note_checkout(token: str, person: str, plan: str) -> None:
    """A tap on a Pro checkout button: kept (ref, route, plan) so the payment that follows can say which route paid."""
    store.note_pro_checkout(support.ref_for(person), route_word(store.route_of(token)), plan)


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
    return {"pro_status": status, "pro_plan": plan}


def paid(session: Mapping[str, Any], plan: str, created: int, now: int) -> str:
    """A Pro checkout: kept in pro_subscriptions, and one pro_subscribed. Never a supporter."""
    currency = str(session.get("currency") or "").lower()[:3] or None
    ref = support.clean_ref(session.get("client_reference_id"))
    if not ref:
        # A link without the person's reference: counted, but nobody to give Pro to. Shouldn't happen (the app's
        # links always carry it); the portal and Stripe still have the payment.
        log.warning("pro checkout without a reference")
        analytics.capture_person("pro_subscribed", "anonymous", {k: v for k, v in
                                 {"plan": plan, "currency": currency, "route": "unknown"}.items() if v})
        return "pro_anonymous"
    subscription = session.get("subscription") if isinstance(session.get("subscription"), str) else None
    customer = session.get("customer") if isinstance(session.get("customer"), str) else None
    saved = store.save_pro_subscription(ref, plan=plan, status="active", subscription=subscription, customer=customer,
                                        price=None, current_period_end=None, updated_at=created, now=now)
    if not saved:
        return "stale"
    store.end_pro_preview(ref)  # a tester who paid with a test card wants to see what that bought
    route = store.pro_checkout_route(ref) or "unknown"
    analytics.capture_person("pro_subscribed", ref, {k: v for k, v in
                             {"plan": plan, "currency": currency, "route": route, **tags(cohort_of(ref))}.items() if v},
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
                                        customer=customer, price=price, current_period_end=end, updated_at=created, now=now)
    if not saved:
        return "stale"
    if status != row["status"] or plan != row["plan"]:
        analytics.capture_person("pro_status_changed", row["ref"], {"status": status, "plan": plan, **tags(cohort_of(row["ref"]))},
                                 _person_props(status, plan))
    elif status in ACTIVE and (word := _ending(sub, before)):
        # Pro carries on until the period ends; without this a pilot shorter than a month would see no cancellations.
        analytics.capture_person("pro_status_changed", row["ref"], {"status": word, "plan": plan, **tags(cohort_of(row["ref"]))})
    return status
