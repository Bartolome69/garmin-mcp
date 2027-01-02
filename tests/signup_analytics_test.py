"""What PostHog hears from a sign-up with Intervals.icu alone (provider_signup.py, Dec 20).

Runs against the same stand-in Intervals.icu as tests/intervals_signup_test.py
(imported from it: nothing reaches the internet, every event lands in a list).

What has to hold:
- every step of one browser's sign-up (invite, offer, watch list, guide, sign-in
  started, approved) goes out under one sign-up id ("su-" + 32 hex), kept in a
  cookie and carried as signup_id, with no person profile;
- connecting the account sends connector_connected under the account's own id
  with the same signup_id, and one $identify joining the sign-up id to it and
  setting the account's email on the profile; the cookie then goes, so the next
  sign-up starts afresh;
- signing back in sets the email Daash already has, on the same id; a cancelled,
  refused or expired sign-up puts no email on anyone;
- a sign-up that fails on the way back records <provider>_sign_in_failed with a
  reason code: Intervals.icu refusing the code, a state the server no longer
  holds, Intervals.icu unreachable; a cancel records the provider's error word;
- the account's first use and its deletion say intervals, not a Garmin route,
  and carry account_provider; Garmin accounts keep their labels;
- every step says which watch it is for (watch), or "not_picked": the list's Connect
  buttons send watch_picked, the last pick wins, and Garmin's own sign-in carries
  the same signup_id and watch, so one funnel covers every device;
- no email (but for that $identify), athlete id or provider words in any of it.

    .venv/bin/python tests/signup_analytics_test.py
"""

from __future__ import annotations

import json
import re
import secrets
import sys
import time
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests import intervals_signup_test as su  # noqa: E402  (the stand-in, the app and the sign-up helpers)

from garminconnect import GarminConnectAuthenticationError  # noqa: E402

from garmin_mcp import analytics, hosted, provider_signup, store, watch_picker  # noqa: E402
from garmin_mcp.providers import intervals  # noqa: E402

base, check, failures = su.base, su.check, su.failures
SENT = base.SENT
SIGNUP_ID = re.compile(r"^su-[0-9a-f]{32}$")
EMAIL = "funnel-runner@example.com"
TAKEN = "has-an-account@example.com"


def since(mark: int, event: str | None = None) -> list[dict]:
    time.sleep(0.3)  # events go out on threads
    return [e for e in SENT[mark:] if event is None or e["event"] == event]


class FakeGarmin:
    """Garmin's sign-in for the password form: "wrong" is refused, anything else gets in."""

    def __init__(self, password: str) -> None:
        self.password, self.client = password, self

    def login(self, tokenstore=None):
        if self.password == "wrong":
            raise GarminConnectAuthenticationError("Authentication failed (401 Unauthorized).")
        return None, None

    def dumps(self) -> str:
        return json.dumps({"di_token": "t"})


def garmin_steps(claude_id: str) -> None:
    """Garmin first with no pick, a change of mind, a password sign-in, and a watch the app knew."""
    def props(mark: int, event: str) -> dict:
        found = since(mark, event)
        return found[-1]["properties"] if found else {}

    c = su.client()
    c.get("/connect?intervals=cadence-77")
    flow, _ = su.start(claude_id, su.CLAUDE)
    q = quote(flow)
    mark = len(SENT)
    c.get(f"/connect?flow={q}")
    signup = c.cookies.get(provider_signup.FUNNEL_COOKIE, "")
    shown = since(mark, "sign_in_shown")
    check("Garmin's sign-in shown first: not_picked, the sign-up id as a property only, no pick counted",
          shown and shown[-1]["distinct_id"] == "anonymous" and shown[-1]["properties"].get("signup_id") == signup
          and shown[-1]["properties"].get("watch") == "not_picked" and not since(mark, "watch_picked"),
          json.dumps(shown)[:400])

    c.get(f"/connect/pick/coros?flow={q}")
    mark = len(SENT)
    c.get(f"/connect?flow={q}&pick=1")
    check("back to the list after COROS: not_picked again", props(mark, "watch_picker_shown").get("watch") == "not_picked")
    mark = len(SENT)
    r = c.get(f"/connect/pick/garmin?flow={q}")
    c.get(r.headers["location"])
    picks = since(mark, "watch_picked")
    check("Garmin picked instead: one watch_picked, and Garmin's sign-in shown for garmin",
          len(picks) == 1 and picks[0]["properties"].get("watch") == "garmin"
          and picks[0]["properties"].get("route") == "garmin"
          and props(mark, "sign_in_shown").get("watch") == "garmin", json.dumps(picks)[:300])

    check("an unknown watch is a 404 and isn't counted",
          c.get(f"/connect/pick/nokia?flow={q}").status_code == 404 and len(since(mark, "watch_picked")) == 1)

    mark = len(SENT)
    # Only Polar's own sign-up on: every Intervals.icu device is still to come.
    signups, watch_picker._signups = watch_picker._signups, lambda request, flow: {"polar": True}
    try:
        page = c.get(f"/connect?flow={q}&pick=1").text
        r = c.get(f"/connect/pick/suunto?flow={q}")
    finally:
        watch_picker._signups = signups
    p = props(mark, "watch_picked")
    check("a device that isn't open: I want this on the list, counted as coming_soon, and a page that says so",
          "I want this" in page and "Coming soon" in page and r.status_code == 200 and "Suunto isn&rsquo;t open yet" in r.text
          and "&amp;pick=1" in r.text and p.get("watch") == "suunto" and p.get("route") == "coming_soon", json.dumps(p)[:300])
    check("nothing is counted once the request has run out",
          su.client().get("/connect/pick/coros?flow=gone").headers.get("location", "").endswith("&pick=1"))
    c.get(f"/connect/pick/garmin?flow={q}")

    real = hosted.build_client
    hosted.build_client = lambda **kw: FakeGarmin(kw.get("password") or "")
    try:
        mark = len(SENT)
        c.post("/connect", data={"flow": flow, "email": "garmin-funnel@example.com", "password": "wrong"})
        c.post("/connect", data={"flow": flow, "email": "garmin-funnel@example.com", "password": "right"})
    finally:
        hosted.build_client = real
    for event in ("sign_in_started", "sign_in_failed", "sign_in_succeeded", "connector_connected"):
        p = props(mark, event)
        check(f"{event} (Garmin): same signup_id, watch garmin",
              p.get("signup_id") == signup and p.get("watch") == "garmin", json.dumps(p)[:300])
    joined = [e for e in since(mark, "$identify") if e["properties"].get("$anon_distinct_id") == signup]
    check("no $identify of the sign-up id on Garmin's path (it keeps its website visitor's)", not joined)
    flow2, _ = su.start(claude_id, su.CLAUDE)
    mark = len(SENT)
    c.get(f"/connect?flow={quote(flow2)}")
    check("the next sign-up in that browser gets a new id",
          SIGNUP_ID.fullmatch(props(mark, "sign_in_shown").get("signup_id", "")) is not None
          and props(mark, "sign_in_shown")["signup_id"] != signup)

    for watch in ("coros", "garmin"):
        known = su.client()
        known.get("/connect?intervals=cadence-77")
        known.cookies.set(watch_picker.WATCH_COOKIE, watch)
        mark = len(SENT)
        known.get(f"/connect?flow={quote(flow2)}")
        p = props(mark, "watch_picked")
        check(f"{watch} already known to the app: watch_picked from the app",
              p.get("watch") == watch and p.get("picked_from") == "app", json.dumps(p)[:300])
    known.cookies.set(watch_picker.WATCH_COOKIE, "suunto")
    mark = len(SENT)
    signups, watch_picker._signups = watch_picker._signups, lambda request, flow: {"polar": True}
    try:
        known.get(f"/connect?flow={quote(flow2)}")
    finally:
        watch_picker._signups = signups
    check("a Suunto owner shown the list because Suunto isn't on: the list says suunto, no pick",
          props(mark, "watch_picker_shown").get("watch") == "suunto" and not since(mark, "watch_picked"))


def emails(claude_id: str, who: str, account_id: str) -> None:
    """Signing back in sets the email Daash has; a sign-up that doesn't finish sets none."""
    def set_since(mark: int) -> list[tuple[str, dict]]:
        return [(e["distinct_id"], e["properties"]["$set"]) for e in since(mark, "$identify") if e["properties"].get("$set")]

    def allow_page(c) -> str:
        c.get("/connect?intervals=cadence-77")
        flow, _ = su.start(claude_id, su.CLAUDE)
        _, state = su.to_intervals(c, flow)
        return su.consent_of(su.back(c, state).text)

    mark = len(SENT)
    c = su.client()
    consent = allow_page(c)
    check("back from Intervals.icu but not allowed yet: no email", consent and not set_since(mark))
    c.post("/intervals/consent", data={"consent": consent, "decision": "allow"})
    check("signing back in: one $identify with the email Daash already had, on the same id",
          set_since(mark) == [(account_id, {"email": EMAIL})], str(set_since(mark)))

    app_redirect = su.oauth.app_callback()
    check("the Daash app's own callback is set up here", bool(app_redirect))
    mark = len(SENT)
    c = su.client()
    c.get("/connect?intervals=cadence-77")
    flow, _ = su.start(su.oauth.APP_CLIENT_ID, app_redirect)
    _, state = su.to_intervals(c, flow)
    r = su.back(c, state)
    check("signing in to the Daash app, with no Allow page: the email too",
          r.status_code == 303 and set_since(mark) == [(account_id, {"email": EMAIL})], str(set_since(mark)))

    # The same Intervals.icu account, with no email yet, so the Allow page asks for one.
    with store._connect() as conn:
        kept = conn.execute("SELECT email_hash, email_enc, email_masked FROM users WHERE user_token = ?", (who,)).fetchone()
        conn.execute("UPDATE users SET email_hash = NULL, email_enc = NULL WHERE user_token = ?", (who,))
    try:
        mark = len(SENT)
        c = su.client()
        consent = allow_page(c)
        c.post("/intervals/consent", data={"consent": consent, "decision": "allow", "email": "garmin-funnel-taken"})
        check("an address that isn't one: none sent", not set_since(mark))
        c.post("/intervals/consent", data={"consent": consent, "decision": "allow", "email": TAKEN})
        check("an address another account has: none sent", not set_since(mark) and store.email_for(who) is None)
        c.post("/intervals/consent", data={"consent": consent, "decision": "deny", "email": "gave-up@example.com"})
        check("cancelled with an address typed: none sent", not set_since(mark))
        r = c.post("/intervals/consent", data={"consent": consent, "decision": "allow", "email": "gave-up@example.com"})
        check("allowed after it was answered: refused, none sent", r.status_code == 400 and not since(mark, "$identify"))
    finally:
        with store._connect() as conn:
            conn.execute("UPDATE users SET email_hash = ?, email_enc = ?, email_masked = ? WHERE user_token = ?", (*kept, who))


def main() -> int:
    base.person(TAKEN)
    claude_id = su.register(su.CLAUDE)
    su.settings("invite", "cadence-77")

    print("one browser's sign-up, step by step")
    c = su.client()
    mark = len(SENT)
    r = c.get("/connect?intervals=cadence-77")
    signup = r.cookies.get(provider_signup.FUNNEL_COOKIE, "")
    check("the invite page sets a sign-up id cookie of the right shape", bool(SIGNUP_ID.fullmatch(signup)), signup)
    opened = since(mark, "intervals_invite_opened")
    check("intervals_invite_opened goes out under it, with signup_id, no person profile",
          opened and opened[-1]["distinct_id"] == signup and opened[-1]["properties"].get("signup_id") == signup
          and opened[-1]["properties"].get("$process_person_profile") is False, json.dumps(opened)[:400])

    flow, verifier = su.start(claude_id, su.CLAUDE)
    mark = len(SENT)
    c.get(f"/connect?flow={quote(flow)}&pick=1")
    r = c.get(f"/connect/pick/coros?flow={quote(flow)}")
    c.get(r.headers["location"])
    code, state = su.to_intervals(c, flow)
    steps = {e["event"]: e for e in since(mark)}
    wanted = ("intervals_offer_shown", "watch_picker_shown", "watch_guide_shown", "intervals_sign_in_started")
    check("offer, watch list, guide and sign-in started all go out under the same sign-up id",
          all(steps.get(n, {}).get("distinct_id") == signup and steps[n]["properties"].get("signup_id") == signup
              for n in wanted), {n: steps.get(n, {}).get("distinct_id") for n in wanted})
    check("the guide still says which watch", steps.get("watch_guide_shown", {}).get("properties", {}).get("watch") == "coros")

    check("the list itself is not_picked; the pick says coros, through intervals, from the list",
          steps["watch_picker_shown"]["properties"].get("watch") == "not_picked"
          and steps.get("watch_picked", {}).get("distinct_id") == signup
          and {k: steps["watch_picked"]["properties"].get(k) for k in ("watch", "route", "picked_from", "signup_id")}
          == {"watch": "coros", "route": "intervals", "picked_from": "list", "signup_id": signup},
          json.dumps(steps.get("watch_picked"))[:400])
    check("sign-in started carries the pick", steps["intervals_sign_in_started"]["properties"].get("watch") == "coros")

    mark = len(SENT)
    r = su.back(c, state)
    approved = since(mark, "intervals_approved")
    check("approved, a new account, under the same sign-up id",
          approved and approved[-1]["distinct_id"] == signup and approved[-1]["properties"].get("new") is True,
          json.dumps(approved)[:300])
    who = (store.provider_users("intervals", "i42") or [""])[0]
    mark = len(SENT)
    check("a new account is asked how they heard about Daash", "How did you hear about Daash?" in r.text)
    r = c.post("/intervals/consent", data={"consent": su.consent_of(r.text), "decision": "allow", "email": "nope",
                                           "heard": "reddit"})
    check("a mistyped email keeps the answer, and sends none yet",
          'value="reddit" checked' in r.text and not since(mark, "heard_from"))
    r = c.post("/intervals/consent", data={"consent": su.consent_of(r.text), "decision": "allow", "email": EMAIL,
                                           "heard": "chatgpt", "ai_prompt": "coach for my watch"})
    check("Allow: back to Claude", r.status_code == 303 and r.headers.get("location", "").startswith(su.CLAUDE))
    account_id = analytics.distinct_id(store.get_user(who).email_hash)
    heard = since(mark, "heard_from")
    check("heard_from: once, under the account, with the device",
          len(heard) == 1 and heard[0]["distinct_id"] == account_id
          and {k: heard[0]["properties"].get(k) for k in ("answer", "ai_prompt", "watch", "signup_id")}
          == {"answer": "chatgpt", "ai_prompt": "coach for my watch", "watch": "coros", "signup_id": signup},
          json.dumps(heard)[:400])
    check("... and kept with the other answers", any(row["answer"] == "chatgpt" for row in store.heard_from_rows(0)))
    connected = since(mark, "connector_connected")
    check("connector_connected: the account's own id, the same signup_id, intervals throughout",
          connected and connected[-1]["distinct_id"] == account_id
          and connected[-1]["properties"].get("signup_id") == signup
          and connected[-1]["properties"].get("login_route") == "intervals"
          and connected[-1]["properties"].get("watch") == "coros"
          and connected[-1]["properties"].get("account_provider") == "intervals", json.dumps(connected)[:400])
    identify = [e for e in since(mark, "$identify") if e["distinct_id"] == account_id]
    check("one $identify joins the sign-up id to the account and sets the email on its profile",
          len(since(mark, "$identify")) == 1 and len(identify) == 1
          and identify[0]["properties"].get("$anon_distinct_id") == signup
          and identify[0]["properties"].get("$set") == {"email": EMAIL}, json.dumps(identify)[:400])
    check("connector_connected itself has no plain email",
          EMAIL not in json.dumps(connected) and "$set" not in connected[-1]["properties"], json.dumps(connected)[:400])
    set_cookie = ";".join(r.headers.get_list("set-cookie"))
    check("the sign-up id cookie is cleared once connected",
          f'{provider_signup.FUNNEL_COOKIE}=""' in set_cookie or f"{provider_signup.FUNNEL_COOKIE}=;" in set_cookie,
          set_cookie)
    check("... and the pick's cookie with it", f'{provider_signup.PICKED_COOKIE}=""' in set_cookie, set_cookie)
    c.cookies.delete(provider_signup.FUNNEL_COOKIE)
    c.cookies.delete(provider_signup.PICKED_COOKIE)
    access = su.token_for(r.headers["location"], claude_id, su.CLAUDE, verifier)
    check("the account works (Claude's token is its)", su.subject_of(access) == who)

    print("a second sign-up in that browser starts afresh")
    flow2, _ = su.start(claude_id, su.CLAUDE)
    r = c.get(f"/connect?flow={quote(flow2)}&pick=1")
    fresh = r.cookies.get(provider_signup.FUNNEL_COOKIE, "")
    check("a new sign-up id, not the spent one", bool(SIGNUP_ID.fullmatch(fresh)) and fresh != signup, fresh)

    print("sign-ups that fail on the way back")
    other = su.client()
    other.get("/connect?intervals=cadence-77")
    other_id = other.cookies.get(provider_signup.FUNNEL_COOKIE, "")
    flow3, _ = su.start(claude_id, su.CLAUDE)
    _, state3 = su.to_intervals(other, flow3)
    mark = len(SENT)
    r = su.back(other, state3, code="not-a-real-code")
    failed = since(mark, "intervals_sign_in_failed")
    check("Intervals.icu refusing the code: sign_in_failed, reason token_refused, same sign-up id",
          failed and failed[-1]["properties"].get("reason") == "token_refused" and failed[-1]["distinct_id"] == other_id
          and "Not connected" in r.text, json.dumps(failed)[:300])
    check("no account was made", store.provider_users("intervals", "i42") == [who])

    mark = len(SENT)
    r = other.get("/app/connect/intervals/callback?code=good-code&state=" + quote(secrets.token_urlsafe(24)))
    failed = since(mark, "intervals_sign_in_failed")
    check("a state the server no longer holds (a deploy in between): reason state_unknown, the browser's sign-up seen",
          failed and failed[-1]["properties"].get("reason") == "state_unknown"
          and failed[-1]["properties"].get("signup_seen") is True and failed[-1]["distinct_id"] == other_id,
          json.dumps(failed)[:300])

    flow4, _ = su.start(claude_id, su.CLAUDE)
    _, state4 = su.to_intervals(other, flow4)
    real_exchange = intervals.IntervalsConnector._exchange

    def unreachable(self, code, verifier, again):
        raise intervals.Unreachable("Intervals.icu didn't answer.")
    intervals.IntervalsConnector._exchange = unreachable
    try:
        mark = len(SENT)
        r = su.back(other, state4)
    finally:
        intervals.IntervalsConnector._exchange = real_exchange
    failed = since(mark, "intervals_sign_in_failed")
    check("Intervals.icu unreachable: reason unreachable, the error's class, no words",
          failed and failed[-1]["properties"].get("reason") == "unreachable"
          and failed[-1]["properties"].get("error_type") == "Unreachable"
          and "didn't answer" not in json.dumps(failed), json.dumps(failed)[:300])

    flow5, _ = su.start(claude_id, su.CLAUDE)
    _, state5 = su.to_intervals(other, flow5)
    mark = len(SENT)
    other.get(f"/app/connect/intervals/callback?error=access_denied&state={quote(state5)}")
    declined = since(mark, "intervals_declined")
    check("cancelled at Intervals.icu: declined with the provider's error word, same sign-up id",
          declined and declined[-1]["properties"].get("provider_error") == "access_denied"
          and declined[-1]["distinct_id"] == other_id, json.dumps(declined)[:300])
    check("an odd error word is not passed on as it is",
          provider_signup._code("You said <b>no</b>", "other") == "other")

    print("the email on the profile: only once connected")
    emails(claude_id, who, account_id)

    print("which watch, step by step (Dec 22)")
    garmin_steps(claude_id)

    print("first use and deletion are labelled intervals")
    app_token = secrets.token_urlsafe(24)
    store.save_oauth_token(app_token, kind="access", client_id="daash-app", subject=who, scopes="", resource=None,
                           expires_at=int(time.time()) + 3600)
    h = {"Authorization": f"Bearer {app_token}"}
    mark = len(SENT)
    su.client().get("/app/api/you", headers=h)
    first = [e for e in since(mark, "first_tool_call") if e["distinct_id"] == account_id]
    check("first_tool_call: login_route intervals, account_provider intervals",
          first and first[-1]["properties"].get("login_route") == "intervals"
          and first[-1]["properties"].get("account_provider") == "intervals", json.dumps(first)[:300])
    used = [e for e in since(mark, "connector_used") if e["distinct_id"] == account_id]
    check("connector_used carries account_provider", used and used[-1]["properties"].get("account_provider") == "intervals",
          json.dumps(used)[:300])
    mark = len(SENT)
    r = su.client().post("/app/api/you/delete", headers=h, json={"confirm": "delete"})
    gone = [e for e in since(mark, "connector_disconnected") if e["distinct_id"] == account_id]
    check("deleting it: connector_disconnected says intervals, not official",
          r.status_code == 200 and gone and gone[-1]["properties"].get("login_route") == "intervals"
          and gone[-1]["properties"].get("account_provider") == "intervals"
          and gone[-1]["properties"].get("via") == "app", json.dumps(gone)[:300])
    cleared = [e for e in since(mark, "$delete_person_property")]
    props = cleared[0]["properties"] if cleared else {}
    check("and the email and place come off that person's PostHog profile, once, after the disconnect",
          len(cleared) == 1 and cleared[0]["distinct_id"] == account_id and "email" in props.get("$unset", [])
          and "$initial_geoip_city_name" in props["$unset"] and props.get("$geoip_disable") is True
          and props.get("$process_person_profile") is True and SENT.index(cleared[0]) > SENT.index(gone[-1]), json.dumps(cleared)[:300])
    check("with no email in it", "@" not in json.dumps(cleared), json.dumps(cleared)[:300])
    mark = len(SENT)
    analytics.disconnected("someone", "chat", "official", "official_link")
    check("ending only Garmin's link leaves the profile alone",
          [e["event"] for e in since(mark)] == ["connector_disconnected"], str(since(mark))[:300])
    analytics.capture("connector_connected", "back again", email="back@example.test")
    analytics.disconnected("back again", "app", "password", "everything")
    time.sleep(0.3)
    mark = len(SENT)
    analytics.capture("connector_connected", "back again", email="back@example.test")
    check("connecting again the same day puts the email back", len(since(mark, "$identify")) == 1, str(SENT[mark:])[:300])

    print("Garmin accounts keep their labels")
    check("a Garmin password account is still password", hosted.login_route(False, None) == "password")
    check("a Garmin official account is still official", hosted.login_route(True, "official") == "official")
    for name in store.PROVIDER_ROUTES:
        check(f"a {name} account is {name}", hosted.login_route(True, name) == name)
    check("account_provider defaults to garmin",
          hosted.account_provider(store.User(user_token="t", email_masked="x", created_at=0)) == "garmin")

    print("nothing personal")
    everything = json.dumps([e for e in SENT if e["event"] != "$identify"])
    check("no email address, athlete id or token in any event",
          "@example.com" not in re.sub(r"\w\*+@example\.com", "", everything) and '"i42"' not in everything and "tok-1" not in everything)

    base.HTTPD.shutdown()
    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
