"""Daash Pro (pro.py, Dec 21): Free's daily Coach messages, then Pro through Stripe. Off until switched on.

What has to hold:
- DAASH_PRO off: nothing changes for anyone (no gate, no pro object, no Pro events);
- Free has 3 messages a day, from the runner's own midnight, on every platform; the next is refused with
  402 pro_required before the model is called, in words the native apps can show as they are (no price, no
  link), and the native apps get the same states with no price or link;
- Pro lets messages through, past_due keeps it, a cancelled subscription keeps it until the period
  paid for ends, and the daily cap still applies to Pro;
- a Pro checkout is never a supporter, and a Back Daash monthly still is;
- an older subscription event changes nothing; a failing Pro check lets the message through;
- every sign-in route has the same offer, and one taken out of DAASH_PRO_ROUTES is as it was before Pro;
- when it renews or ends, a failed card and a cancellation are said as Stripe last told them;
- deleting the account deletes the Pro row; DAASH_PRO=test reaches only the testers.

Here there is no trial (DAASH_PRO_TRIAL_DAYS=0), so everyone starts on Free: pro_trial_test.py has the trial.

No model is called: chat_pilot.make_provider is replaced by a script.

    .venv/bin/python tests/pro_test.py
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-pro-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
os.environ["CHAT_API_KEY"] = "test-key"
SECRET = "whsec_test_" + "pro0123456789"
os.environ["STRIPE_WEBHOOK_SECRET"] = SECRET
for name in ("CHAT_PILOT_USER_IDS", "CHAT_PROVIDER", "CHAT_MODEL", "CHAT_PILOT_OPEN", "CHAT_MAX_CONCURRENT_TURNS",
             "DAASH_PRO", "DAASH_PRO_ROUTES", "DAASH_PRO_FREE_DAILY", "DAASH_PRO_TESTERS", "STRIPE_WEBHOOK_SECRET_TEST"):
    os.environ.pop(name, None)
os.environ["DAASH_PRO_TRIAL_DAYS"] = "0"
os.environ["CHAT_DAILY_MESSAGE_CAP"] = "1000"
os.environ["DAASH_PRO_LINK_MONTHLY"] = "https://buy.stripe.com/test_monthly"
os.environ["DAASH_PRO_LINK_YEARLY"] = "https://buy.stripe.com/test_yearly"
os.environ["DAASH_PRO_PORTAL_URL"] = "https://billing.stripe.com/p/login/test_portal"
os.environ["DAASH_PRO_PRICE_MONTHLY"] = "price_pro_m_gbp,price_pro_m_usd"
os.environ["DAASH_PRO_PRICE_YEARLY"] = "price_pro_y_gbp"

from garmin_mcp import session as session_mod  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

DEMO = DemoGarmin()
session_mod.build_client = lambda **_: DEMO

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import analytics, chat_pilot, clock, pro, store, support  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

SENT: list[dict] = []
analytics._post = SENT.append
analytics._fetch_flags = lambda who: {}

failures: list[str] = []
MODEL_CALLS = [0]


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({str(detail)[:300]})"))
    if not ok:
        failures.append(name)


def posted(event: str) -> list[dict]:
    time.sleep(0.3)
    return [e for e in SENT if e["event"] == event]


class Scripted:
    async def call(self, client, on_text):
        MODEL_CALLS[0] += 1
        out = chat_pilot.Call()
        out.text = "Fine."
        await on_text(out.text)
        out.tools, out.input_tokens, out.output_tokens, out.stop, out.cache_read = [], 100, 5, "end_turn", 0
        return out

    def add_results(self, call, results):
        pass

    def add_note(self, call, text):
        pass


chat_pilot.make_provider = lambda cfg, system, tools, history: Scripted()

WEB = {"X-Daash-Layout": "phone"}
NATIVE = {"X-Daash-Layout": "native", "X-Daash-Platform": "ios"}


def person(email: str, route: str | None = "official") -> tuple[str, str, dict]:
    user_token = store.save_user(session_mod.mask_email(email), '{"di_token": "x"}',
                                 email_hash=store.email_fingerprint(email), email=email)
    if route:
        with store._connect() as conn:
            conn.execute("UPDATE users SET route = ? WHERE user_token = ?", (route, user_token))
    token = secrets.token_urlsafe(24)
    store.save_oauth_token(token, kind="access", client_id="daash-app", subject=user_token, scopes="",
                           resource=None, expires_at=int(time.time()) + 3600)
    return user_token, store.email_fingerprint(email), {"Authorization": f"Bearer {token}"}


def earlier_messages(person_id: str, n: int, days_ago: int = 40) -> None:
    """Coach messages sent on earlier days, or today's with days_ago=0."""
    thread = store.chat_thread(person_id)
    ids = [store.chat_add(thread, person_id, "user", "done", f"old {i}") for i in range(n)]
    with store._connect() as conn:
        conn.executemany("UPDATE chat_messages SET created_at = ? WHERE id = ?",
                         [(int(time.time()) - days_ago * 86400, i) for i in ids])


def send(client: TestClient, headers: dict, text: str = "How's my week?", extra: dict | None = None):
    return client.post("/app/api/chat/send", headers={**headers, **(extra or WEB)}, json={"text": text})


def spend(person_id: str) -> None:
    """The day's free messages, used."""
    earlier_messages(person_id, 3, days_ago=0)


def chat(client: TestClient, headers: dict, extra: dict | None = None) -> dict:
    return client.get("/app/api/chat", headers={**headers, **(extra or WEB)}).json()


def stripe(client: TestClient, event: dict):
    body = json.dumps(event).encode()
    stamp = int(time.time())
    sig = hmac.new(SECRET.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
    return client.post("/stripe/webhook", content=body, headers={"stripe-signature": f"t={stamp},v1={sig}",
                                                                 "content-type": "application/json"})


def checkout(event_id: str, ref: str | None, *, plan_meta: str | None = "pro_monthly", sub: str = "sub_pro_1",
             mode: str = "subscription", amount: int = 499, created: int | None = None) -> dict:
    session = {"id": "cs_" + event_id, "mode": mode, "payment_status": "paid", "currency": "gbp", "amount_total": amount,
               "client_reference_id": ref, "subscription": sub if mode == "subscription" else None,
               "customer": "cus_" + event_id, "customer_details": {"email": "secret@example.com", "name": "Secret Name"},
               "metadata": {"plan": plan_meta} if plan_meta else {}}
    return {"id": event_id, "type": "checkout.session.completed", "created": created or int(time.time()),
            "data": {"object": session}}


def sub_event(event_id: str, sub: str, status: str, *, created: int, price: str = "price_pro_m_gbp",
              period_end: int | None = None, kind: str = "customer.subscription.updated", reason: str | None = None,
              items_period: bool = False) -> dict:
    item = {"price": {"id": price}}
    obj = {"id": sub, "object": "subscription", "status": status, "customer": "cus_x", "items": {"data": [item]}}
    if period_end is not None:
        if items_period:
            item["current_period_end"] = period_end  # Stripe API 2025-03-31 and later
        else:
            obj["current_period_end"] = period_end
    if reason:
        obj["cancellation_details"] = {"reason": reason}
    return {"id": event_id, "type": kind, "created": created, "data": {"object": obj}}


def main() -> int:
    client = TestClient(hosted.build_app(), base_url="http://localhost")
    a_token, a_person, alice = person("alice@example.com", "official")
    a_ref = support.ref_for(a_person)

    # -- off: nothing changes ------------------------------------------------------------------
    os.environ["DAASH_PRO_FREE_DAILY"] = "2"
    earlier_messages(a_person, 5)
    r = send(client, alice)
    check("off: a send past the free messages goes through", r.status_code == 200 and "event: done" in r.text, r.text[:200])
    check("off: GET chat has no pro object and no count", not {"pro", "allowance"} & set(chat(client, alice)))
    check("off: the You screen has no Pro row", "pro" not in client.get("/app/api/you", headers={**alice, **WEB}).json())
    ev = client.post("/app/api/event", headers=alice, json={"name": "pro_paywall_viewed", "properties": {"source": "coach"}})
    check("off: the app's Pro events are accepted and dropped", ev.status_code == 200 and not posted("pro_paywall_viewed"))
    check("off: no Pro events at all", not [e for e in SENT if e["event"].startswith("pro_")])
    check("off: the send's check doesn't even look", pro.locked(a_token, a_person, "coach") is None)
    os.environ.pop("DAASH_PRO_FREE_DAILY")

    # -- on: three a day ---------------------------------------------------------------------------
    os.environ["DAASH_PRO"] = "on"
    b_token, b_person, bea = person("bea@example.com", "intervals")
    b_ref = support.ref_for(b_person)
    earlier_messages(b_person, 6, days_ago=1)
    said = chat(client, bea)
    view = said.get("pro") or {}
    check("on: a new day has three, whatever was sent before it", view.get("status") == "free" and view.get("left") == 3 and view.get("free") == 3
          and said.get("allowance") == {"cap": 3, "used": 0, "left": 3, "free": True}, said)
    check("the checkout links carry the person's client_reference_id",
          view.get("links", {}).get("monthly") == f"https://buy.stripe.com/test_monthly?client_reference_id={b_ref}"
          and view["links"]["yearly"] == f"https://buy.stripe.com/test_yearly?client_reference_id={b_ref}" and view.get("portal"), view)
    check("and names the account's source, so the card's benefits are true for it", view.get("source") == "intervals", view)
    phone = chat(client, bea, NATIVE)
    check("the native app gets the count and the state, with no price, plan or link", phone["pro"]["status"] == "free" and phone["allowance"]["left"] == 3
          and not {"links", "portal", "plan"} & set(phone["pro"]) and phone["pro"]["teaser"] is view["teaser"] and "stripe" not in json.dumps(phone).lower(), phone.get("pro"))
    codes = [send(client, bea, "one").status_code, send(client, bea, "two", NATIVE).status_code, send(client, bea, "three").status_code]
    check("three go through, wherever they are sent from", codes == [200, 200, 200], codes)
    check("and the count says none are left", chat(client, bea)["allowance"] == {"cap": 3, "used": 3, "left": 0, "free": True})
    calls = MODEL_CALLS[0]
    r = send(client, bea, "four")
    body = r.json()
    check("the fourth gets 402 pro_required", r.status_code == 402 and body.get("code") == "pro_required"
          and body["error"] == "You've used today's 3 free Coach messages. They reset tomorrow." and body["allowance"]["left"] == 0, r.text)
    check("without calling the model", MODEL_CALLS[0] == calls)
    check("and isn't saved", store.chat_sent_since(b_person, 0) == 9)
    hit = posted("pro_paywall_hit")
    check("pro_paywall_hit is sent with platform, route and whether Pro was offered, under the opaque id",
          hit and hit[-1]["properties"].get("platform") == "web" and hit[-1]["properties"].get("trigger") == "coach_limit" and hit[-1]["properties"].get("route") == "intervals"
          and hit[-1]["properties"].get("sold") is True
          and hit[-1]["distinct_id"] == b_ref and "account" not in hit[-1]["properties"], hit[-1:] if hit else hit)
    r = send(client, bea, "native four", NATIVE)
    check("the native app is refused the same, in words with no Pro, price or link",
          r.status_code == 402 and not any(w in r.text for w in ("Daash Pro", "£", "http"))
          and r.json()["detail"] == "Your chat stays here, and Daash in ChatGPT and Claude stays free."
          and posted("pro_paywall_hit")[-1]["properties"].get("sold") is False, r.text)
    check("earlier messages stay readable", len([m for m in chat(client, bea)["messages"] if m["role"] == "user"]) == 9)
    r = send(client, bea, "I have chest pain")
    check("chest pain is answered without Pro, and without the model",
          r.status_code == 200 and "medical help" in r.text and MODEL_CALLS[0] == calls, r.text)
    thread = store.chat_thread(b_person)
    action = store.chat_add(thread, b_person, "action", "pending", "Move it", tool="move_session", args={})
    r = client.post("/app/api/chat/action", headers={**bea, **WEB}, json={"id": action, "decision": "decline"})
    check("declining a change already proposed still works", r.status_code == 200 and r.json().get("status") == "declined", r.text)
    you = client.get("/app/api/you", headers={**bea, **WEB}).json().get("pro") or {}
    check("the You screen gets the pro object too, with none left", you.get("status") == "free" and you.get("left") == 0, you)

    reached = posted("coach_limit_reached")
    check("coach_limit_reached once, on the third message and not on the refusals, under the same id", len(reached) == 1
          and reached[0]["distinct_id"] == b_ref and {k: v for k, v in reached[0]["properties"].items() if not k.startswith("$")}
          == {"platform": "web", "trigger": "coach_limit", "route": "intervals", "cohort": "none"}, reached)

    # -- Free's day is London's -------------------------------------------------------------------
    london = lambda *at: int(datetime(*at, tzinfo=clock.LONDON).timestamp())  # noqa: E731
    f_token, f_person, _ = person("fin@example.com", "official")
    thread = store.chat_thread(f_person)
    ids = [store.chat_add(thread, f_person, "user", "done", "x") for _ in range(3)]
    with store._connect() as conn:
        conn.executemany("UPDATE chat_messages SET created_at = ? WHERE id = ?",
                         zip((london(2027, 6, 10, 0, 30), london(2027, 6, 10, 23, 50), london(2027, 6, 10, 23, 58)), ids))
    for zone in (None, "Europe/London", "Pacific/Auckland", "America/Los_Angeles"):
        held = clock.use(ZoneInfo(zone) if zone else None)
        before, after = (pro.allowance(f_token, f_person, 30, london(*at)) for at in ((2027, 6, 10, 23, 59), (2027, 6, 11, 0, 0)))
        check(f"three used at 23:59 in London, three left at midnight there, for someone in {zone or 'no known zone'}",
              (before["left"], after["left"]) == (0, 3), (before, after))
        check("and it is only said to be tomorrow where the clocks agree",
              before.get("resets") == ("at midnight UK time" if zone and "London" not in zone else None), before)
        clock.reset(held)

    # -- the runner's own midnight, for the daily cap -----------------------------------------------------------------
    midnight = datetime(2027, 1, 5, 13, 0, tzinfo=timezone.utc) 
    for name, zone, now, start in (("Auckland", "Pacific/Auckland", midnight, datetime(2027, 1, 5, 11, 0, tzinfo=timezone.utc)),
                                   ("New York", "America/New_York", midnight, datetime(2027, 1, 5, 5, 0, tzinfo=timezone.utc)),
                                   ("nowhere known: London", None, midnight, datetime(2027, 1, 5, 0, 0, tzinfo=timezone.utc))):
        held = clock.use(ZoneInfo(zone) if zone else None)
        check(f"a day starts at midnight in {name}", clock.day_start(int(now.timestamp())) == int(start.timestamp()))
        clock.reset(held)
    os.environ["DAASH_PRO_FREE_DAILY"] = "5"
    check("DAASH_PRO_FREE_DAILY moves it", chat(client, bea)["allowance"]["cap"] == 5 and "5 free" in pro.refused_coach())
    os.environ.pop("DAASH_PRO_FREE_DAILY")

    # -- the app's events -------------------------------------------------------------------------
    SENT.clear()
    bad = client.post("/app/api/event", headers=bea, json={"name": "pro_checkout_started", "properties": {"plan": "weekly", "source": "coach"}})
    check("an unknown plan is refused", bad.status_code == 400)
    ok = client.post("/app/api/event", headers=bea, json={"name": "pro_checkout_started", "properties": {"plan": "yearly", "source": "coach"}})
    started = posted("pro_checkout_started")
    check("pro_checkout_started carries the plan, what it was opened from, the route and the cohort only (an older app.js's source is feature)",
          ok.status_code == 200 and started and {k: v for k, v in started[-1]["properties"].items() if not k.startswith("$")}
          == {"plan": "annual", "feature": "coach", "trigger": "coach_limit", "platform": "web", "route": "intervals", "cohort": "none"},
          started[-1:] if started else started)

    # -- Stripe: a Pro checkout --------------------------------------------------------------------
    SENT.clear()
    now = int(time.time())
    r = stripe(client, checkout("evt_pro_1", b_ref, plan_meta="pro_yearly", sub="sub_bea", created=now - 100))
    check("a Pro checkout is handled as Pro", r.json().get("outcome") == "pro", r.text)
    check("it never lands in supporters", store.supporter(ref=b_ref) is None and store.supporter(subscription="sub_bea") is None)
    check("no supporter_payment_completed for it", not posted("supporter_payment_completed"))
    subscribed = posted("pro_subscribed")
    props = subscribed[-1]["properties"] if subscribed else {}
    check("pro_subscribed: plan, currency, and the route and paywall of the last checkout tap", props.get("plan") == "annual"
          and props.get("trigger") == "coach_limit"
          and props.get("currency") == "gbp" and props.get("route") == "intervals" and subscribed[-1]["distinct_id"] == b_ref, props)
    text = json.dumps(SENT)
    check("no email, name or Stripe id reaches PostHog", "secret@example.com" not in text and "Secret Name" not in text
          and "sub_bea" not in text and "cus_" not in text and "buy.stripe.com" not in text)
    r = send(client, bea, "now with Pro")
    check("Pro active lets messages through", r.status_code == 200 and "event: done" in r.text, r.text[:200])
    said = chat(client, bea)
    view = said.get("pro") or {}
    check("the pro object says pro, with the plan and the portal", view.get("status") == "pro" and view.get("plan") == "yearly"
          and view.get("state") == "active" and view.get("portal", "").startswith("https://billing.stripe.com"), view)
    check("the day is everyone's cap, and says it isn't the free one", said["allowance"]["cap"] == 1000 and said["allowance"]["free"] is False
          and said["allowance"]["used"] == store.chat_sent_since(b_person, clock.day_start()), said["allowance"])
    bought = datetime.fromtimestamp(now - 100, timezone.utc)
    check("it renews in a year, said with the year, before Stripe has told us the date",
          view["until"] == f"{bought.day} {bought:%B} {bought.year + 1}" or (bought.month, bought.day) == (2, 29), view)
    leap = lambda *day: datetime.fromtimestamp(pro._renews(int(datetime(*day, 12, tzinfo=timezone.utc).timestamp()), "monthly"), timezone.utc)  # noqa: E731
    check("a month on from the 31st is that month's last day, and December goes to January",
          (leap(2027, 1, 31).month, leap(2027, 1, 31).day) == (2, 28) and (leap(2026, 12, 30).year, leap(2026, 12, 30).month) == (2027, 1))
    check("a repeat delivery is a duplicate", stripe(client, checkout("evt_pro_1", b_ref, plan_meta="pro_yearly", sub="sub_bea")).json().get("outcome") == "duplicate")

    # -- Stripe: subscription changes --------------------------------------------------------------
    SENT.clear()
    r = stripe(client, sub_event("evt_pd", "sub_bea", "past_due", created=now - 50, price="price_pro_y_gbp", period_end=now + 86400))
    check("past_due is recorded", r.json().get("outcome") == "past_due", r.text)
    check("past_due keeps access (Stripe is retrying the card)", send(client, bea, "still?").status_code == 200)
    view = chat(client, bea)["pro"]
    check("and You can say the payment failed", view["status"] == "pro" and view["state"] == "past_due", view)
    changed = posted("pro_status_changed")
    check("pro_status_changed {status, plan, cohort}", changed and {k: v for k, v in changed[-1]["properties"].items()
                                                              if not k.startswith("$")} == {"status": "past_due", "plan": "annual", "cohort": "none"},
          changed[-1:] if changed else changed)
    r = stripe(client, sub_event("evt_old", "sub_bea", "unpaid", created=now - 80, price="price_pro_y_gbp"))
    check("an older subscription event is ignored", r.json().get("outcome") == "stale"
          and store.pro_subscription(ref=b_ref)["status"] == "past_due", r.text)
    ends = now + 3 * 86400
    event = sub_event("evt_sched", "sub_bea", "active", created=now - 45, price="price_pro_y_gbp", period_end=ends)
    event["data"]["object"]["cancel_at_period_end"] = True
    stripe(client, event)
    view, last = chat(client, bea)["pro"], datetime.fromtimestamp(ends, clock.LONDON)
    check("cancelled: Pro until the day it stops", view["status"] == "pro" and view["state"] == "cancelled"
          and view["until"] == f"{last.day} {last:%B}", view)
    stripe(client, sub_event("evt_back_on", "sub_bea", "active", created=now - 44, price="price_pro_y_gbp", period_end=ends))
    gone = posted("subscription_cancelled")
    check("subscription_cancelled when it is asked for: the plan, the paywall and how long they had it", len(gone) == 1
          and gone[0]["distinct_id"] == b_ref and {k: v for k, v in gone[0]["properties"].items() if not k.startswith("$")}
          == {"plan": "annual", "trigger": "coach_limit", "days_since_start": 0, "reason": "asked", "cohort": "none"}, gone)
    check("turned back on: it renews again", chat(client, bea)["pro"]["state"] == "active")
    r = stripe(client, sub_event("evt_cx", "sub_bea", "canceled", created=now - 40, price="price_pro_y_gbp",
                                 period_end=now + 3 * 86400, kind="customer.subscription.deleted", items_period=True))
    check("a cancelled subscription keeps Pro until the period paid for ends",
          r.json().get("outcome") == "canceled" and send(client, bea, "after cancel").status_code == 200, r.text)
    check("and that is said too", chat(client, bea)["pro"]["state"] == "ended")
    r = stripe(client, sub_event("evt_cx2", "sub_bea", "canceled", created=now - 30, price="price_pro_y_gbp",
                                 period_end=now - 10, kind="customer.subscription.deleted"))
    check("after current_period_end it gates again", send(client, bea, "after the end").status_code == 402, r.text)
    row = store.pro_subscription(ref=b_ref)
    stripe(client, sub_event("evt_pf", "sub_bea", "canceled", created=now - 20, price="price_pro_y_gbp",
                             period_end=now + 20 * 86400, kind="customer.subscription.deleted", reason="payment_failed"))
    check("a cancellation for a failed payment leaves no paid period", not pro.has_pro(store.pro_subscription(ref=b_ref))
          and row["status"] == "canceled", store.pro_subscription(ref=b_ref))

    gone = [e["properties"] for e in posted("subscription_cancelled")]
    check("once more for the second cancellation, and not again as it ends", len(gone) == 2, gone)
    w_ref = support.ref_for(person("wyn@example.com")[1])
    stripe(client, checkout("evt_wyn", w_ref, plan_meta="pro_monthly", sub="sub_wyn", created=now - 40 * 86400))
    for name, kind, status, at in (("ahead", None, "active", now - 30), ("end", "customer.subscription.deleted", "canceled", now - 10)):
        event = sub_event(f"evt_wyn_{name}", "sub_wyn", status, created=at, period_end=now - 10, **({"kind": kind} if kind else {}))
        event["data"]["object"].update(start_date=now - 40 * 86400, cancel_at_period_end=status == "active")
        stripe(client, event)
    gone = [e["properties"] for e in posted("subscription_cancelled")][2:]
    check("cancelled ahead of time: counted then, with its days, and not when the period ends", len(gone) == 1
          and gone[0]["days_since_start"] == 39 and gone[0]["plan"] == "monthly" and "trigger" not in gone[0], gone)
    u_ref = support.ref_for(person("uma@example.com")[1])
    stripe(client, checkout("evt_uma", u_ref, plan_meta="pro_monthly", sub="sub_uma", created=now - 60))
    stripe(client, sub_event("evt_uma_x", "sub_uma", "canceled", created=now - 5, kind="customer.subscription.deleted", reason="payment_failed"))
    check("a failed payment's cancellation says so", posted("subscription_cancelled")[-1]["properties"]["reason"] == "payment_failed")

    # -- Back Daash is as it was -------------------------------------------------------------------
    SENT.clear()
    c_token, c_person, cal = person("cal@example.com", None)
    c_ref = support.ref_for(c_person)
    r = stripe(client, checkout("evt_back", c_ref, plan_meta=None, sub="sub_back", amount=400))
    check("a Back Daash monthly is still a supporter", r.json().get("outcome") == "paid"
          and (store.supporter(ref=c_ref) or {}).get("kind") == "monthly" and store.pro_subscription(ref=c_ref) is None, r.text)
    check("and still sends supporter_payment_completed, not pro_subscribed",
          posted("supporter_payment_completed") and not posted("pro_subscribed"))
    r = stripe(client, sub_event("evt_back_cx", "sub_back", "canceled", created=now, price="price_back_daash",
                                 kind="customer.subscription.deleted"))
    check("its cancellation is a supporter's, as before", r.json().get("outcome") == "cancelled"
          and store.supporter(ref=c_ref)["status"] == "cancelled", r.text)
    r = stripe(client, sub_event("evt_unseen", "sub_unseen", "active", created=now, price="price_pro_m_usd"))
    check("a Pro-priced subscription with no checkout seen never touches supporters", r.json().get("outcome") == "unknown"
          and store.supporter(subscription="sub_unseen") is None, r.text)

    # -- every route has the same offer, and one can be taken out ------------------------------------
    said, other = chat(client, cal), chat(client, alice)
    check("every sign-in route has the same offer", said["pro"]["status"] == "free" and said["allowance"]["cap"] == 3
          and {k for k in said["pro"]} == {k for k in other["pro"]} and said["pro"]["links"]["yearly"].endswith(f"client_reference_id={c_ref}"), said.get("pro"))
    check("and nothing says how someone signed in", said["pro"]["source"] == "garmin" and "password" not in json.dumps(said), said["pro"])
    os.environ["DAASH_PRO_PRIVATE_NOTE"] = "An old note."
    check("DAASH_PRO_PRIVATE_NOTE, from before, is not read", "An old note." not in json.dumps(chat(client, cal)))
    os.environ.pop("DAASH_PRO_PRIVATE_NOTE")
    spend(c_person)
    check("its fourth message is refused like anyone's", send(client, cal, "a fourth").status_code == 402)
    os.environ["DAASH_PRO_ROUTES"] = "official,intervals,suunto,polar"
    said = chat(client, cal)
    check("taken out of DAASH_PRO_ROUTES: no Pro and no limit but everyone's, as before it", not {"pro", "allowance"} & set(said), said.get("allowance"))
    check("nor on You", "pro" not in client.get("/app/api/you", headers={**cal, **WEB}).json())
    before = len(posted("coach_limit_reached"))
    check("its next message goes through, and nothing is counted", send(client, cal, "a fifth").status_code == 200
          and len(posted("coach_limit_reached")) == before)
    os.environ["CHAT_DAILY_MESSAGE_CAP"] = "5"
    codes = [send(client, cal, f"more {i}").status_code for i in range(3)]
    check("up to the daily cap", codes[-1] == 429 and 402 not in codes, codes)
    os.environ["CHAT_DAILY_MESSAGE_CAP"] = "1000"
    os.environ["DAASH_PRO_ROUTES"] = "suunto"
    check("any route can be taken out", not {"pro", "allowance"} & set(chat(client, alice)))
    os.environ.pop("DAASH_PRO_ROUTES")
    link = os.environ.pop("DAASH_PRO_LINK_MONTHLY")
    check("with no way to pay there is no offer and no limit", send(client, cal, "no link").status_code == 200 and "allowance" not in chat(client, cal))
    os.environ["DAASH_PRO_LINK_MONTHLY"] = link

    # -- the daily cap still applies to Pro -------------------------------------------------------
    d_token, d_person, dee = person("dee@example.com", "polar")
    d_ref = support.ref_for(d_person)
    stripe(client, checkout("evt_dee", d_ref, plan_meta="pro_monthly", sub="sub_dee"))
    os.environ["CHAT_DAILY_MESSAGE_CAP"] = "1"
    first, second = send(client, dee, "one"), send(client, dee, "two")
    check("Pro has the same daily cap", first.status_code == 200 and second.status_code == 429
          and second.json().get("code") == "cap", (first.status_code, second.text))
    os.environ["CHAT_DAILY_MESSAGE_CAP"] = "1000"

    # -- a failing check lets the message through ------------------------------------------------
    real = store.pro_subscription

    def broken(**_):
        raise RuntimeError("database is locked")

    store.pro_subscription = broken
    try:
        r = send(client, bea, "while the check fails")
        check("a failed Pro check lets the message through", r.status_code == 200 and "event: done" in r.text, r.text[:200])
        check("and GET chat still answers, without a pro object", not {"pro", "allowance"} & set(chat(client, bea)))
    finally:
        store.pro_subscription = real

    # -- test mode: testers only -----------------------------------------------------------------
    os.environ["DAASH_PRO"] = "test"
    os.environ["DAASH_PRO_TESTERS"] = analytics.distinct_id(a_person)
    chat(client, alice)  # opening the app starts a tester's free messages; more in tests/pro_pilot_test.py
    spend(a_person)
    check("test: someone not a tester is never gated", send(client, bea, "test mode").status_code == 200)
    check("test: a tester is", send(client, alice, "tester").status_code == 402)
    os.environ.pop("DAASH_PRO_TESTERS")
    os.environ["DAASH_PRO"] = "on"

    # -- Stripe test mode's own endpoint secret, optional ------------------------------------------
    body = json.dumps({"id": "evt_test_secret", "type": "invoice.paid", "data": {"object": {}}}).encode()
    stamp = int(time.time())
    signed = lambda key: hmac.new(key.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()  # noqa: E731
    headers = {"stripe-signature": f"t={stamp},v1={signed('whsec_test_mode_endpoint')}", "content-type": "application/json"}
    check("a test-mode endpoint's signature is refused unless its secret is set",
          client.post("/stripe/webhook", content=body, headers=headers).status_code == 400)
    os.environ["STRIPE_WEBHOOK_SECRET_TEST"] = "whsec_test_mode_endpoint"
    check("and accepted with STRIPE_WEBHOOK_SECRET_TEST", client.post("/stripe/webhook", content=body, headers=headers).status_code == 200)
    os.environ.pop("STRIPE_WEBHOOK_SECRET_TEST")

    # -- account deletion ------------------------------------------------------------------------
    store.forget_usage(b_token, b_person)
    check("deleting the account deletes the Pro row and the last checkout tap",
          store.pro_subscription(ref=b_ref) is None and store.pro_checkout_route(b_ref) is None)

    print()
    print(f"{len(failures)} check(s) failed" if failures else "all checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
