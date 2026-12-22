"""Daash Pro (Dec 21): a paid tier for the in-app Coach chat only. Off until it is switched on.

The MCP connector (Claude, ChatGPT and the other chats) stays free and is never
touched by any of this. Only POST /app/api/chat/send looks here: an eligible
account gets DAASH_PRO_FREE_MESSAGES Coach messages in all (the taste), then is
asked to take Daash Pro, £4.99 a month or £49 a year through two Stripe Payment
Links. Pro has the same daily cap as everyone (CHAT_DAILY_MESSAGE_CAP).

Switches, all read on every call so a Fly secret change needs only a restart:

- DAASH_PRO: off (the default: nothing changes for anyone, no gate, no Pro UI,
  no new events) | test (only the accounts in DAASH_PRO_TESTERS, for a run
  with Stripe's test-mode links and cards) | on (every eligible account).
- DAASH_PRO_ROUTES: which sign-in routes (users.route) may be asked to pay.
  Default "official,intervals,suunto,polar". An account on the Garmin password
  route (route NULL) is named "password" here and is left out unless added.
- DAASH_PRO_FREE_MESSAGES: Coach messages before the gate, default 10. Counted
  from chat_messages (role 'user'), as the daily cap is, so nothing per person
  is held in memory.
- DAASH_PRO_LINK_MONTHLY, DAASH_PRO_LINK_YEARLY: the Payment Link URLs. Each
  carries client_reference_id = support.ref_for(person), as Back Daash does.
- DAASH_PRO_PORTAL_URL: Stripe's customer portal login link.
- DAASH_PRO_PRICE_MONTHLY, DAASH_PRO_PRICE_YEARLY: the Price ids (comma
  separated for a GBP and a USD price), which name the plan on Stripe's
  subscription events.
- DAASH_PRO_TESTERS: with DAASH_PRO=test, the PostHog ids or email
  fingerprints of the accounts that see it (CHAT_PILOT_USER_IDS's format).

Nothing here locks anyone out on our own failure: if the Pro check itself
fails, the message goes through and the failure is logged.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Mapping
from urllib.parse import urlencode

from . import analytics, store, support

log = logging.getLogger(__name__)

MODES = ("off", "test", "on")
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


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def mode() -> str:
    found = _env("DAASH_PRO").lower()
    return found if found in MODES else "off"


def routes() -> frozenset[str]:
    raw = os.environ.get("DAASH_PRO_ROUTES")
    words = (DEFAULT_ROUTES if raw is None or not raw.strip() else raw).split(",")
    return frozenset(w.strip().lower() for w in words if w.strip().lower() in ROUTE_WORDS)


def free_messages() -> int:
    try:
        return max(0, int(_env("DAASH_PRO_FREE_MESSAGES") or 10))
    except ValueError:
        return 10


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


def eligible(token: str, person: str) -> bool:
    """Whether this account may be asked to pay: Pro is on (or on test for them) and its route is listed."""
    current = mode()
    if current == "off" or (current == "test" and not _tester(person)):
        return False
    return route_word(store.route_of(token)) in routes()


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


def view(token: str, person: str, now: int | None = None) -> dict[str, Any] | None:
    """The app's pro object, only for an eligible account while Pro is on; None otherwise (and on any failure).

    {status: free | taste | pro, left, free, plan, links: {monthly, yearly}, portal, source}

    source is the sign-in route's word (password, official, intervals, suunto, polar), so the card's benefits name
    only what that account gets: workouts reach a Garmin watch, an Intervals.icu calendar, or no watch at all.
    """
    try:
        if not eligible(token, person):
            return None
        ref = support.ref_for(person)
        row = store.pro_subscription(ref=ref)
        pro = has_pro(row, now)
        free = free_messages()
        left = 0 if pro else max(0, free - store.chat_sent_since(person, 0))
        return {"status": "pro" if pro else "taste" if left > 0 else "free", "left": None if pro else left,
                "free": free, "plan": row["plan"] if pro and row else None,
                "links": {plan: checkout_link(plan, ref) for plan in PLANS}, "portal": _env("DAASH_PRO_PORTAL_URL") or None,
                "source": route_word(store.route_of(token))}
    except Exception:  # noqa: BLE001 - never stop the Coach for this
        log.warning("pro view failed", exc_info=True)
        return None


def refused(token: str, person: str, now: int | None = None) -> dict[str, Any] | None:
    """For the send: None lets the message through; otherwise {"route": ...} for a person past the taste.

    Any failure in the check itself lets the message through (and is logged): our failure never locks anyone out.
    """
    if mode() == "off":
        return None
    try:
        if not eligible(token, person):
            return None
        if has_pro(store.pro_subscription(ref=support.ref_for(person)), now):
            return None
        if store.chat_sent_since(person, 0) < free_messages():
            return None
        return {"route": route_word(store.route_of(token))}
    except Exception:  # noqa: BLE001
        log.warning("pro check failed; letting the message through", exc_info=True)
        return None


def paywall_hit(person: str, platform: str | None, route: str) -> None:
    analytics.capture("pro_paywall_hit", person, {k: v for k, v in {"platform": platform, "route": route}.items() if v})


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
    route = store.pro_checkout_route(ref) or "unknown"
    analytics.capture_person("pro_subscribed", ref, {k: v for k, v in
                             {"plan": plan, "currency": currency, "route": route}.items() if v},
                             _person_props("active", plan))
    return "pro"


def subscription_changed(kind_of: str, sub: Mapping[str, Any], row: Mapping[str, Any], created: int, now: int) -> str:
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
        analytics.capture_person("pro_status_changed", row["ref"], {"status": status, "plan": plan},
                                 _person_props(status, plan))
    return status
