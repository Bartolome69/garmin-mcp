"""Supporter payments from Stripe (Dec 14): POST /stripe/webhook and stripe_hook.

Signed events only; each event id handled once; a beer or the monthly sends one
supporter_payment_completed under the person's opaque id, with their last tap's
surface and placement, and sets supporter_status / supporter_kind /
supporter_since on them; a cancelled monthly flips supporter_status to
cancelled. No email, name or other Stripe customer detail reaches PostHog.

    .venv/bin/python tests/stripe_webhook_test.py
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["GARMIN_MCP_DB"] = tempfile.mktemp(suffix=".sqlite3")
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "https://daash.test"
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
SECRET = "whsec_test_" + "a1b2c3d4e5f6"
os.environ.pop("STRIPE_WEBHOOK_SECRET", None)
from cryptography.fernet import Fernet  # noqa: E402

os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

from garmin_mcp import session as session_mod  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

session_mod.build_client = lambda **_: DemoGarmin()

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import analytics, store, stripe_hook, support  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

SENT: list[dict] = []
analytics._post = SENT.append
analytics._fetch_flags = lambda who: {}

FAILURES: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  ({str(detail)[:300]})" if not ok and detail else ""))
    if not ok:
        FAILURES.append(name)


def sent(name: str, since: int = 0) -> list[dict]:
    time.sleep(0.15)  # events go out on their own threads
    return [e for e in SENT[since:] if e.get("event") == name]


def signed(body: bytes, secret: str = SECRET, at: int | None = None) -> dict[str, str]:
    at = int(time.time()) if at is None else at
    mac = hmac.new(secret.encode(), f"{at}.".encode() + body, hashlib.sha256).hexdigest()
    return {"Stripe-Signature": f"t={at},v1={mac}", "Content-Type": "application/json"}


_N = [0]


def event(kind: str, obj: dict, event_id: str | None = None) -> dict:
    _N[0] += 1
    return {"id": event_id or f"evt_test_{_N[0]}", "object": "event", "type": kind,
            "created": int(time.time()), "data": {"object": obj}}


def checkout(ref: str | None, mode: str, amount: int, subscription: str | None = None) -> dict:
    # The customer details Stripe really sends, so the test proves none of it is passed on.
    return {"id": "cs_test_1", "object": "checkout.session", "mode": mode, "payment_status": "paid",
            "client_reference_id": ref, "amount_total": amount, "currency": "gbp", "subscription": subscription,
            "customer_details": {"email": "payer@example.com", "name": "Pat Payer", "address": {"country": "GB"}},
            "custom_fields": [{"key": "message", "text": {"value": "keep going, love it"}}]}


def post(client: TestClient, body: dict, **kw) -> object:
    raw = json.dumps(body).encode()
    return client.post("/stripe/webhook", content=raw, headers=signed(raw, **kw))


def leaks(events: list[dict]) -> bool:
    text = json.dumps(events)
    return any(w in text for w in ("payer@example.com", "Pat Payer", "keep going", "customer_details", "cs_test_1"))


def test_off_without_secret(client: TestClient) -> None:
    body = event("checkout.session.completed", checkout(None, "payment", 600))
    r = post(client, body)
    check("with no STRIPE_WEBHOOK_SECRET the endpoint is off (503) and does nothing",
          r.status_code == 503 and not sent("supporter_payment_completed"), r.status_code)
    os.environ["STRIPE_WEBHOOK_SECRET"] = SECRET


def test_signature(client: TestClient) -> None:
    ref = support.ref_for("sig-person")
    body = event("checkout.session.completed", checkout(ref, "payment", 600))
    raw = json.dumps(body).encode()
    before = len(SENT)
    cases = {
        "no signature": {"Content-Type": "application/json"},
        "a signature made with another secret": signed(raw, secret="whsec_wrong"),
        "a signature over different bytes": signed(raw + b" "),
        "a signature ten minutes old (a replay)": signed(raw, at=int(time.time()) - 600),
        "a garbled header": {"Stripe-Signature": "t=abc,v1=", "Content-Type": "application/json"},
    }
    for label, headers in cases.items():
        r = client.post("/stripe/webhook", content=raw, headers=headers)
        check(f"signature failure: {label} is refused with 400", r.status_code == 400, r.status_code)
    check("and a refused delivery sends nothing to PostHog and keeps nothing",
          not sent("supporter_payment_completed", before) and store.supporter(ref=ref) is None)
    check("the refusal doesn't echo the secret", SECRET not in r.text)
    check("an over-large body is refused before it is read",
          client.post("/stripe/webhook", content=b"x" * (stripe_hook.MAX_BODY + 1),
                      headers={"Stripe-Signature": "t=1,v1=x"}).status_code == 413)
    good = signed(raw)
    rolled = {**good, "Stripe-Signature": good["Stripe-Signature"].replace("v1=", "v1=deadbeef,v1=")}
    check("while a secret is being rolled, any one matching v1 is enough",
          client.post("/stripe/webhook", content=raw, headers=rolled).status_code == 200)


def test_beer_and_idempotency(client: TestClient) -> None:
    person = "beer-fingerprint"
    ref = support.ref_for(person)
    store.note_support_click(ref, "beer", "chat", "watch_send")
    body = event("checkout.session.completed", checkout(ref, "payment", 600))
    before = len(SENT)
    r = post(client, body)
    paid = sent("supporter_payment_completed", before)
    check("a beer is 200 and one supporter_payment_completed",
          r.status_code == 200 and r.json().get("outcome") == "paid" and len(paid) == 1, (r.status_code, r.text, paid))
    props = paid[0]["properties"] if paid else {}
    check("under the person's opaque id, so it joins to their clicks and connections",
          paid and paid[0]["distinct_id"] == ref == analytics.distinct_id(person))
    check("with kind beer, amount 6 and currency gbp, and their last tap's surface and placement",
          {k: props.get(k) for k in ("kind", "amount", "currency", "surface", "placement")}
          == {"kind": "beer", "amount": 6.0, "currency": "gbp", "surface": "chat", "placement": "watch_send"}, props)
    today = time.strftime("%Y-%m-%d", time.gmtime())
    check("and sets supporter_status active, supporter_kind beer, supporter_since today on the person",
          props.get("$set") == {"supporter_status": "active", "supporter_kind": "beer", "supporter_since": today}
          and props.get("$process_person_profile") is True, props.get("$set"))
    check("no email, name, message or Stripe id reaches PostHog", not leaks(paid), paid)
    check("the payload is small: only the agreed properties",
          set(props) <= {"kind", "amount", "currency", "surface", "placement", "$set", "$process_person_profile",
                         "$lib", "internal"}, sorted(props))

    before = len(SENT)
    again = post(client, body)
    check("duplicate event id: the same delivery again is 200 and idempotent (outcome duplicate)",
          again.status_code == 200 and again.json().get("outcome") == "duplicate", again.text)
    check("and sends nothing", not sent("supporter_payment_completed", before))
    check("handle() itself says duplicate too", stripe_hook.handle(body) == "duplicate")

    # A tap more than a day before isn't what led to it.
    old_ref = support.ref_for("old-tap")
    store.note_support_click(old_ref, "beer", "app", "you", now=int(time.time()) - 25 * 3600)
    before = len(SENT)
    post(client, event("checkout.session.completed", checkout(old_ref, "payment", 600)))
    late = sent("supporter_payment_completed", before)
    check("a tap more than 24 hours before is left off",
          late and "placement" not in late[0]["properties"] and "surface" not in late[0]["properties"], late)


def test_monthly_and_cancel(client: TestClient) -> None:
    ref = support.ref_for("monthly-fingerprint")
    store.note_support_click(ref, "monthly", "app", "you")
    before = len(SENT)
    r = post(client, event("checkout.session.completed", checkout(ref, "subscription", 400, "sub_test_9")))
    paid = sent("supporter_payment_completed", before)
    check("the monthly is kind monthly, amount 4, with the app tap",
          r.status_code == 200 and paid
          and {k: paid[0]["properties"].get(k) for k in ("kind", "amount", "surface", "placement")}
          == {"kind": "monthly", "amount": 4.0, "surface": "app", "placement": "you"}, paid)
    check("and sets supporter_kind monthly, status active",
          paid and paid[0]["properties"]["$set"]["supporter_kind"] == "monthly"
          and paid[0]["properties"]["$set"]["supporter_status"] == "active")
    since = store.supporter(ref=ref)["since"]

    before = len(SENT)
    renewed = post(client, event("customer.subscription.updated", {"id": "sub_test_9", "status": "active"}))
    check("a renewal's subscription.updated with no change sends nothing",
          renewed.json().get("outcome") == "unchanged" and not sent("supporter_status_changed", before)
          and not sent("supporter_payment_completed", before))

    before = len(SENT)
    gone = post(client, event("customer.subscription.deleted", {"id": "sub_test_9", "status": "canceled"}))
    changed = sent("supporter_status_changed", before)
    check("cancellation: subscription.deleted is found by its subscription id and flips supporter_status to cancelled",
          gone.status_code == 200 and gone.json().get("outcome") == "cancelled" and len(changed) == 1
          and changed[0]["distinct_id"] == ref
          and changed[0]["properties"]["$set"]["supporter_status"] == "cancelled"
          and changed[0]["properties"]["$set"]["supporter_kind"] == "monthly", changed)
    check("supporter_since stays the first payment's date",
          changed and changed[0]["properties"]["$set"]["supporter_since"] == time.strftime("%Y-%m-%d", time.gmtime(since))
          and store.supporter(ref=ref)["since"] == since)
    check("and the store says cancelled", store.supporter(ref=ref)["status"] == "cancelled")
    check("a cancellation is not counted as a payment", not sent("supporter_payment_completed", before))

    before = len(SENT)
    back = post(client, event("customer.subscription.updated", {"id": "sub_test_9", "status": "active"}))
    check("a monthly started again flips it back to active",
          back.json().get("outcome") == "active"
          and [e["properties"]["$set"]["supporter_status"] for e in sent("supporter_status_changed", before)] == ["active"])
    before = len(SENT)
    unpaid = post(client, event("customer.subscription.updated", {"id": "sub_test_9", "status": "unpaid"}))
    check("a subscription.updated to unpaid counts as cancelled",
          unpaid.json().get("outcome") == "cancelled" and len(sent("supporter_status_changed", before)) == 1)


def test_edges(client: TestClient) -> None:
    before = len(SENT)
    anon = post(client, event("checkout.session.completed", checkout(None, "payment", 600)))
    paid = sent("supporter_payment_completed", before)
    check("a signed-out payment is still counted, anonymously, with nothing set on anyone",
          anon.json().get("outcome") == "anonymous" and paid and paid[0]["distinct_id"] == "anonymous"
          and "$set" not in paid[0]["properties"] and paid[0]["properties"]["$process_person_profile"] is False, paid)
    forged = post(client, event("checkout.session.completed", checkout("payer@example.com", "payment", 600)))
    check("a client_reference_id that isn't an opaque id is treated as signed out, never sent on",
          forged.json().get("outcome") == "anonymous" and not leaks(SENT[before:]))
    unknown = post(client, event("customer.subscription.deleted", {"id": "sub_never_seen", "status": "canceled"}))
    check("a subscription we never saw a checkout for is 200 and does nothing", unknown.json().get("outcome") == "unknown")
    other = post(client, event("customer.created", {"id": "cus_1"}))
    check("other event types are 200 and ignored", other.status_code == 200 and other.json().get("outcome") == "ignored")
    pending = post(client, event("checkout.session.completed",
                                 {**checkout(support.ref_for("slow-bank"), "payment", 600), "payment_status": "unpaid"}))
    check("a checkout whose payment hasn't cleared waits for async_payment_succeeded",
          pending.json().get("outcome") == "unpaid" and store.supporter(ref=support.ref_for("slow-bank")) is None)

    # A beer during a running monthly keeps them a monthly supporter.
    ref = support.ref_for("both-fingerprint")
    post(client, event("checkout.session.completed", checkout(ref, "subscription", 400, "sub_both")))
    before = len(SENT)
    post(client, event("checkout.session.completed", checkout(ref, "payment", 600)))
    beer = sent("supporter_payment_completed", before)
    check("a beer bought while the monthly runs is kind beer on the event but supporter_kind stays monthly",
          beer and beer[0]["properties"]["kind"] == "beer" and beer[0]["properties"]["$set"]["supporter_kind"] == "monthly")

    # A handling failure frees the id so Stripe's retry is handled.
    body = event("checkout.session.completed", checkout(support.ref_for("flaky"), "payment", 600))
    real = store.save_supporter
    store.save_supporter = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk"))
    try:
        failed = post(client, body)
    finally:
        store.save_supporter = real
    retried = post(client, body)
    check("a failure answers 500 and Stripe's retry is then handled",
          failed.status_code == 500 and retried.json().get("outcome") == "paid", (failed.status_code, retried.text))


def test_renewals_and_refunds(client: TestClient) -> None:
    ref = support.ref_for("renewing-fingerprint")
    post(client, event("checkout.session.completed", checkout(ref, "subscription", 400, "sub_renews")))

    def invoice(reason: str, sub: str, amount: int = 400, price: str = "price_back", new_shape: bool = True) -> dict:
        body = {"id": "in_x", "billing_reason": reason, "amount_paid": amount, "currency": "gbp",
                "customer_email": "payer@example.com", "customer_name": "Pat Payer"}
        if new_shape:
            return {**body, "parent": {"type": "subscription_details", "subscription_details": {"subscription": sub}},
                    "lines": {"data": [{"pricing": {"price_details": {"price": price}}}]}}
        return {**body, "subscription": sub, "lines": {"data": [{"price": {"id": price}}]}}

    def renewals(body: dict) -> tuple[str, list[dict]]:
        before = len(SENT)
        outcome = post(client, body).json().get("outcome")
        return outcome, sent("supporter_payment_renewed", before)

    outcome, got = renewals(event("invoice.paid", invoice("subscription_create", "sub_renews")))
    check("a subscription's first invoice is the checkout again: ignored", outcome == "ignored" and not got, outcome)
    for new_shape in (True, False):
        outcome, got = renewals(event("invoice.paid", invoice("subscription_cycle", "sub_renews", new_shape=new_shape)))
        check(f"a renewal is one supporter_payment_renewed of 4 gbp under the person ({'new' if new_shape else 'old'} invoice shape)",
              outcome == "renewed" and len(got) == 1 and got[0]["distinct_id"] == ref
              and {k: got[0]["properties"].get(k) for k in ("kind", "amount", "currency")}
              == {"kind": "monthly", "amount": 4.0, "currency": "gbp"}, (outcome, got))
        check("and nothing of the customer is passed on", not leaks(got))
    body = event("invoice.paid", invoice("subscription_cycle", "sub_before_tracking"))
    outcome, got = renewals(body)
    check("a renewal of a monthly from before the webhook is counted, anonymously",
          outcome == "renewed" and len(got) == 1 and got[0]["distinct_id"] == "anonymous", (outcome, got))
    outcome, got = renewals(body)
    check("the same renewal delivered twice counts once", outcome == "duplicate" and not got)
    outcome, got = renewals(event("invoice.paid", invoice("subscription_cycle", "sub_renews", amount=0)))
    check("a renewal that charged nothing sends nothing", outcome == "unchanged" and not got)
    outcome, got = renewals({**event("invoice.paid", invoice("subscription_cycle", "sub_renews")), "livemode": False})
    check("a test-mode renewal sends nothing", outcome == "test" and not got)

    now = int(time.time())
    store.save_pro_subscription(support.ref_for("pro-fingerprint"), plan="monthly", status="active", subscription="sub_pro",
                                customer="cus_pro", price=None, current_period_end=None, updated_at=now)
    outcome, got = renewals(event("invoice.paid", invoice("subscription_cycle", "sub_pro", 499)))
    check("a Daash Pro renewal, by its subscription, is not Back Daash money", outcome == "pro" and not got)
    os.environ["DAASH_PRO_PRICE_MONTHLY"] = "price_pro"
    for new_shape in (True, False):
        outcome, got = renewals(event("invoice.paid", invoice("subscription_cycle", "sub_unseen", 499, "price_pro", new_shape)))
        check("nor is one by its price", outcome == "pro" and not got)
    os.environ.pop("DAASH_PRO_PRICE_MONTHLY")

    def refunds(total: int, earlier: int | None, **more) -> tuple[str, list[dict]]:
        before = len(SENT)
        body = event("charge.refunded", {"id": "ch_x", "amount": 600, "amount_refunded": total, "currency": "gbp",
                                         "billing_details": {"email": "payer@example.com", "name": "Pat Payer"}, **more})
        if earlier is not None:
            body["data"]["previous_attributes"] = {"amount_refunded": earlier}
        outcome = post(client, body).json().get("outcome")
        return outcome, sent("supporter_payment_refunded", before)

    outcome, got = refunds(600, 0)
    check("a refund is one supporter_payment_refunded of what was given back, with no customer detail",
          outcome == "refunded" and len(got) == 1 and got[0]["distinct_id"] == "anonymous"
          and got[0]["properties"].get("amount") == 6.0 and got[0]["properties"].get("currency") == "gbp"
          and not leaks(got), (outcome, got))
    outcome, got = refunds(600, 200)
    check("a second part refund counts only its own part", got and got[0]["properties"]["amount"] == 4.0, got)
    outcome, got = refunds(499, 0, customer="cus_pro")
    check("a Daash Pro refund is not taken off Back Daash money", outcome == "pro" and not got)


def test_forget() -> None:
    ref = analytics.distinct_id("forget-me")
    store.note_support_click(ref, "beer", "app", "you")
    store.save_supporter(ref, "beer", "active", int(time.time()), None)
    store.forget_usage("some-token", "forget-me")
    check("deleting the account deletes their supporter row and last tap",
          store.supporter(ref=ref) is None and store.last_support_click(ref, 3600) is None)


def main() -> int:
    with TestClient(hosted.build_app(), base_url="http://localhost") as client:
        test_off_without_secret(client)
        test_signature(client)
        test_beer_and_idempotency(client)
        test_monthly_and_cancel(client)
        test_edges(client)
        test_renewals_and_refunds(client)
    test_forget()
    print()
    print(f"{len(FAILURES)} check(s) failed" if FAILURES else "all checks passed")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
