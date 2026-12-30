"""Supporter payments from Stripe (Dec 14): who backed Daash, and what led to it.

The two Back Daash links (support.py) carry client_reference_id, the person's
opaque PostHog id, when they are signed in. Stripe gives it back on the
checkout, and POST /stripe/webhook (hosted.py) hands each event here once its
signature checks out:

- checkout.session.completed (and .async_payment_succeeded, for a payment
  that clears later): a beer (mode payment) or the monthly (mode
  subscription). One supporter_payment_completed event: kind, amount,
  currency, and the surface and placement of their last tap on a Back Daash
  link in the 24 hours before, where there was one.
- customer.subscription.updated and .deleted: the monthly changed. Stripe's
  subscription doesn't carry the reference, so the person is found by the
  subscription id kept from their checkout. One supporter_status_changed
  event, only when their status actually changed (Stripe sends updates on
  every renewal too).
- invoice.paid (Dec 24): the monthly renewed. One supporter_payment_renewed
  event (kind monthly, amount, currency). Only a renewal: the first invoice of
  a subscription is the checkout already counted above. A renewal of a monthly
  whose checkout we never saw is counted under the anonymous id.
- charge.refunded (Dec 24): money given back. One supporter_payment_refunded
  event (amount, currency), the amount of this refund alone, always under the
  anonymous id: a charge doesn't say who it was.
So revenue is completed + renewed - refunded.

The first two set supporter_status (active or cancelled), supporter_kind (beer or
monthly) and supporter_since (the date of their first payment) on the
person. Nothing from Stripe's customer details goes anywhere: no email, name,
address or message. Only the fields read below are ever looked at.

A checkout without a reference (a signed-out tap) is still counted, under
the anonymous id, with nothing set on anyone.

Dec 21: Daash Pro (pro.py) shares this endpoint. A checkout whose Payment Link
metadata says plan=pro_monthly / pro_yearly is Pro: it goes to
pro_subscriptions and sends pro_subscribed, never to supporters. A
subscription event whose id is a Pro subscription's is handled as Pro before
anything here looks at supporters, and one whose price is a Pro price never
touches supporters. Back Daash is otherwise exactly as it was.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from datetime import datetime, timezone
from typing import Any, Mapping

from . import analytics, pro, store, support

log = logging.getLogger(__name__)

SECRET_ENV = "STRIPE_WEBHOOK_SECRET"
# Optional: Stripe test mode's own endpoint for the same address (a Daash Pro test-card run).
TEST_SECRET_ENV = "STRIPE_WEBHOOK_SECRET_TEST"
# Stripe's own default: a signature older (or newer) than this is refused, so a captured
# delivery can't be replayed later.
TOLERANCE = 300
# A Stripe event is a few kilobytes; anything far bigger is not one.
MAX_BODY = 256 * 1024
# How far back a tap on a Back Daash link still counts as what led to a payment.
TOUCH_WINDOW = 24 * 3600

PAID_EVENTS = ("checkout.session.completed", "checkout.session.async_payment_succeeded")
SUBSCRIPTION_EVENTS = ("customer.subscription.updated", "customer.subscription.deleted")
RENEWED_EVENT = "invoice.paid"
REFUNDED_EVENT = "charge.refunded"
HANDLED = PAID_EVENTS + SUBSCRIPTION_EVENTS + (RENEWED_EVENT, REFUNDED_EVENT)

# Stripe's subscription statuses, as the two words PostHog gets. Anything else (incomplete) changes nothing.
_ACTIVE = {"active", "trialing", "past_due"}
_CANCELLED = {"canceled", "unpaid", "incomplete_expired", "paused"}
# Currencies Stripe counts in whole units rather than hundredths.
_ZERO_DECIMAL = {"bif", "clp", "djf", "gnf", "jpy", "kmf", "krw", "mga", "pyg", "rwf", "ugx", "vnd", "vuv",
                 "xaf", "xof", "xpf"}


def verify(payload: bytes, header: str | None, secret: str, now: float | None = None) -> bool:
    """Whether `payload` is what Stripe signed with this endpoint's secret, within the tolerance.

    Stripe-Signature is "t=<unix time>,v1=<hex HMAC-SHA256 of '<t>.<body>'>", with possibly several v1
    (while a secret is being rolled). Any one matching is enough.
    """
    if not secret or not header:
        return False
    stamp, signatures = None, []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t":
            stamp = value
        elif key == "v1" and value:
            signatures.append(value)
    try:
        when = int(stamp or "")
    except ValueError:
        return False
    if not signatures or abs((time.time() if now is None else now) - when) > TOLERANCE:
        return False
    expected = hmac.new(secret.encode(), f"{when}.".encode() + payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, given) for given in signatures)


def _day(at: int) -> str:
    return datetime.fromtimestamp(at, tz=timezone.utc).strftime("%Y-%m-%d")


def _amount(minor: Any, currency: str) -> float | int | None:
    if not isinstance(minor, int):
        return None
    return minor if currency in _ZERO_DECIMAL else round(minor / 100, 2)


def _person_props(state: Mapping[str, Any]) -> dict[str, Any]:
    return {"supporter_status": state["status"], "supporter_kind": state["kind"],
            "supporter_since": _day(state["since"])}


def handle(event: Mapping[str, Any], now: int | None = None) -> str:
    """Act on one verified Stripe event. Returns one word saying what happened (for the response and tests).

    Idempotent by event id: a delivery Stripe repeats is "duplicate" and does nothing.
    """
    kind_of = event.get("type")
    event_id = event.get("id")
    if kind_of not in HANDLED:
        return "ignored"
    if not isinstance(event_id, str) or not event_id:
        return "malformed"
    obj = ((event.get("data") or {}).get("object")) or {}
    if not isinstance(obj, Mapping):
        return "malformed"
    now = int(time.time()) if now is None else now
    if not store.claim_stripe_event(event_id, now):
        return "duplicate"
    try:
        created = event.get("created") if isinstance(event.get("created"), int) else now
        if kind_of in PAID_EVENTS:
            return _paid(obj, created, now)
        if kind_of in (RENEWED_EVENT, REFUNDED_EVENT):
            if event.get("livemode") is False:
                return "test"  # Stripe's test mode (a Daash Pro test-card run) is never revenue
            if kind_of == RENEWED_EVENT:
                return _renewed(obj)
            return _refunded(obj, (event.get("data") or {}).get("previous_attributes"))
        return _subscription(kind_of, obj, now, created, (event.get("data") or {}).get("previous_attributes"))
    except Exception:
        # Let Stripe retry: forget the id, and say nothing of the payload in the log.
        store.release_stripe_event(event_id)
        log.warning("stripe event %s could not be handled", kind_of)
        raise


def _paid(session: Mapping[str, Any], created: int, now: int) -> str:
    if session.get("payment_status") == "unpaid":
        # A payment that clears later sends checkout.session.async_payment_succeeded then.
        return "unpaid"
    pro_plan = pro.checkout_plan(session)
    if pro_plan:
        return pro.paid(session, pro_plan, created, now)
    mode = session.get("mode")
    kind = {"payment": "beer", "subscription": "monthly"}.get(mode)
    if kind is None:
        return "ignored"
    currency = str(session.get("currency") or "").lower()[:3]
    ref = support.clean_ref(session.get("client_reference_id"))
    properties: dict[str, Any] = {"kind": kind, "amount": _amount(session.get("amount_total"), currency),
                                  "currency": currency or None}
    if not ref:
        analytics.capture_person("supporter_payment_completed", "anonymous",
                                 {k: v for k, v in properties.items() if v is not None})
        return "anonymous"
    touch = store.last_support_click(ref, TOUCH_WINDOW, now)
    if touch:
        properties.update({"surface": touch["surface"], "placement": touch["placement"]})
    before = store.supporter(ref=ref)
    subscription = session.get("subscription") if isinstance(session.get("subscription"), str) else None
    # A beer bought while the monthly is running doesn't make them a beer supporter.
    if kind == "beer" and before and before["kind"] == "monthly" and before["status"] == "active":
        kind_kept = "monthly"
    else:
        kind_kept = kind
    since = min(before["since"], created) if before else created
    store.save_supporter(ref, kind_kept, "active", since, subscription, now)
    state = {"kind": kind_kept, "status": "active", "since": since}
    analytics.capture_person("supporter_payment_completed", ref,
                             {k: v for k, v in properties.items() if v is not None}, _person_props(state))
    return "paid"


def _invoice_subscription(invoice: Mapping[str, Any]) -> str | None:
    """The subscription an invoice is for: on the invoice in older Stripe API versions, under parent from 2025-03-31."""
    if isinstance(invoice.get("subscription"), str):
        return invoice["subscription"]
    parent = invoice.get("parent")
    details = parent.get("subscription_details") if isinstance(parent, Mapping) else None
    found = details.get("subscription") if isinstance(details, Mapping) else None
    return found if isinstance(found, str) else None


def _invoice_prices(invoice: Mapping[str, Any]) -> list[str]:
    """The Price ids on an invoice's lines, in the older shape (price.id) and the newer (pricing.price_details.price)."""
    lines = invoice.get("lines")
    found = []
    for line in (lines.get("data") if isinstance(lines, Mapping) else None) or []:
        if not isinstance(line, Mapping):
            continue
        price, pricing = line.get("price"), line.get("pricing")
        details = pricing.get("price_details") if isinstance(pricing, Mapping) else None
        for value in (price.get("id") if isinstance(price, Mapping) else None,
                      details.get("price") if isinstance(details, Mapping) else None):
            if isinstance(value, str):
                found.append(value)
    return found


def _renewed(invoice: Mapping[str, Any]) -> str:
    if invoice.get("billing_reason") != "subscription_cycle":
        return "ignored"  # subscription_create is the checkout, already counted
    sub_id = _invoice_subscription(invoice)
    if (sub_id and store.pro_subscription(subscription=sub_id)) or any(map(pro.plan_for_price, _invoice_prices(invoice))):
        return "pro"
    currency = str(invoice.get("currency") or "").lower()[:3]
    amount = _amount(invoice.get("amount_paid"), currency)
    if not amount:
        return "unchanged"  # nothing was charged (a free month, or credit)
    before = store.supporter(subscription=sub_id) if sub_id else None
    analytics.capture_person("supporter_payment_renewed", before["ref"] if before else "anonymous",
                             {"kind": "monthly", "amount": amount, "currency": currency})
    return "renewed"


def _refunded(charge: Mapping[str, Any], previous: Any) -> str:
    customer = charge.get("customer")
    if isinstance(customer, str) and store.pro_customer(customer):
        return "pro"
    # amount_refunded is the charge's running total, so a second part refund takes off what it was before.
    total = charge.get("amount_refunded")
    earlier = previous.get("amount_refunded") if isinstance(previous, Mapping) else None
    currency = str(charge.get("currency") or "").lower()[:3]
    amount = _amount(total - (earlier if isinstance(earlier, int) else 0) if isinstance(total, int) else None, currency)
    if not amount or amount < 0:
        return "unchanged"
    analytics.capture_person("supporter_payment_refunded", "anonymous", {"amount": amount, "currency": currency})
    return "refunded"


def _subscription(kind_of: str, sub: Mapping[str, Any], now: int, created: int | None = None, changed: Any = None) -> str:
    sub_id = sub.get("id") if isinstance(sub.get("id"), str) else None
    pro_row = store.pro_subscription(subscription=sub_id) if sub_id else None
    if pro_row is not None:
        return pro.subscription_changed(kind_of, sub, pro_row, now if created is None else created, now, changed)
    if pro.plan_for_price(pro.subscription_price(sub)):
        # A Pro subscription we haven't seen the checkout for (yet): never a supporter's.
        return "unknown"
    before = store.supporter(subscription=sub_id) if sub_id else None
    if before is None:
        # A subscription we never saw a checkout for (no reference, or bought before this existed).
        return "unknown"
    if kind_of == "customer.subscription.deleted":
        status = "cancelled"
    else:
        found = str(sub.get("status") or "")
        status = "active" if found in _ACTIVE else "cancelled" if found in _CANCELLED else None
        if status is None:
            return "unchanged"
    if before["kind"] != "monthly" and status == "cancelled":
        # They've since bought a beer: an old monthly ending doesn't undo that.
        return "unchanged"
    if status == before["status"] and before["kind"] == "monthly":
        return "unchanged"
    store.save_supporter(before["ref"], "monthly", status, before["since"], sub_id, now)
    state = {"kind": "monthly", "status": status, "since": before["since"]}
    analytics.capture_person("supporter_status_changed", before["ref"],
                             {"kind": "monthly", "status": status}, _person_props(state))
    return status
