"""End-to-end test of the hosted server, against a stubbed Garmin account.

The thing worth proving here is isolation: two people's connector URLs must
resolve to their own Garmin session. Everything else the local suite covers.

    .venv/bin/python tests/hosted_test.py
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
import sqlite3
import threading
import contextlib
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Every event one by one, to check what each says; which go as a count is event_budget_test.py.
os.environ["GARMIN_MCP_EVENTS"] = "full"

SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-hosted-test"
SCRATCH.mkdir(parents=True, exist_ok=True)
DB = SCRATCH / f"test-{int(time.time())}.sqlite3"

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(DB)
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
# Turn analytics on so the events can be checked; the network call is replaced
# below, so nothing leaves the test.
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
os.environ["GARMIN_MCP_EXTENDED_TOOLS"] = "on"  # off unless an account is listed (Dec 1); run on here
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")

from garminconnect import (  # noqa: E402
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)

from tests.fake_garmin import PROFILE, FakeGarmin  # noqa: E402

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import analytics, hooks  # noqa: E402


def server_mod_not_on_official() -> str:
    from garmin_mcp import server
    return server.NOT_ON_OFFICIAL
from garmin_mcp import server as garmin_server  # noqa: E402

# Every event the server would have sent to PostHog, kept for inspection.
SENT: list[dict] = []


def _raises(fn) -> bool:
    try:
        fn()
    except Exception:  # noqa: BLE001
        return True
    return False
analytics._post = SENT.append
# No flags asked of PostHog from the tests: every flag reads as its control.
analytics._fetch_flags = lambda who: {}
from garmin_mcp import oauth, store  # noqa: E402
from garmin_mcp.session import GarminSession  # noqa: E402

# Each stub reports which account it belongs to, so we can prove one person's
# URL never reaches another person's session.
BUILT: list[str] = []
SIGNIN_CREDS: list[tuple] = []
SECRET = "never-show-this-blob-value"
# Signing in as this address makes the stub demand a multi-factor code, which is
# the path where the password used to survive in memory.
MFA_EMAIL = "mfa@example.com"
# Garmin taking its time, the way a real sign-in does.
SLOW_EMAIL = "slow@example.com"
SLOW_EMAIL_2 = "tardy@example.com"
# Addresses the fake refuses, each the way the real library would: the
# exception class is what the server classifies on first.
WRONG_PASSWORD_EMAIL = "wrongpw@example.com"
RATE_LIMITED_EMAIL = "toomany@example.com"
BLOCKED_EMAIL = "blocked@example.com"
NOT_ACCEPTED_EMAIL = "not-accepted@gamil.com"  # Garmin's form again, then a CAPTCHA where the answer should be
# Garmin's own lock, as its sign-in page says it and the library raises it:
# as a wrong password, with the page's title in the message (Nov 14).
LOCKED_TITLE_EMAIL = "garminlock@example.com"
# The code that the stub's code step turns down, as Garmin does a mistyped one.
WRONG_CODE = "000000"
# A wrong password, then Garmin pausing the account: refused outright from
# then on, wherever the attempt comes from (Tom, Oct 13).
LOCKED_EMAIL = "lockedout@example.com"
LOCKED_TRIES: list[str] = []
# Through the sign-in proxy: refused from the first address it is given, fine
# from the next.
REFUSED_ONCE_EMAIL = "refusedonce@example.com"
# Where each sign-in and code step went out from, as the client saw it.
EGRESS: list[tuple[str, str]] = []
# Dec 11: a wrong password, then a sign-in whose first address Garmin turns
# away before checking anything and whose next address gets in.
WRONG_THEN_REFUSED_EMAIL = "wrongthenrefused@example.com"
# Three wrong passwords, then refused from every address: likely Garmin's lock.
THREE_WRONG_EMAIL = "threewrong@example.com"
# Refused once, then fine: for earlier_refusals on the sign-in that gets in.
REFUSED_THEN_OK_EMAIL = "refusedthenok@example.com"
# How many times each of those has tried to sign in.
CALLS: dict[str, int] = {}
# Dec 16: Garmin's web sign-in answering about the account itself, inside its JSON.
PASSWORD_CHANGE_EMAIL = "changepw@example.com"
ACCOUNT_LOCKED_ANSWER_EMAIL = "lockanswer@example.com"


class _PortalBody:
    def __init__(self, kind: str) -> None:
        self.text = json.dumps({"responseStatus": {"type": kind}})
# A password the sign-in events must never carry.
TYPED_PASSWORD = "Typed-Pa55word-NeverSent"


def seen_proxy() -> str:
    """The proxy a connection opened here by garminconnect would use.

    Asked of both libraries it connects with; they must agree.
    """
    import garminconnect.client as gcc
    plain = gcc.requests.Session()
    via = plain.proxies.get("https", "") if not plain.trust_env else ""
    cffi = gcc.cffi_requests.Session()
    try:
        assert (cffi.proxies or {}).get("https", "") == via, "curl_cffi and requests disagree"
    finally:
        cffi.close()
    return via


class _Garth:
    """Stands in for garth, whose dumps() is the blob _finish stores.

    Without this the stub had no `.client`, so _finish raised on every sign-in
    and the whole success path went unexercised — while the suite still printed
    "all checks passed".
    """

    def __init__(self, marker: str) -> None:
        self._marker = marker

    def dumps(self) -> str:
        return json.dumps({"di_token": self._marker})


def fake_build_client(*, prompt_mfa, email=None, password=None):
    SIGNIN_CREDS.append((email, password))
    class Stub(FakeGarmin):
        # A fresh sign-in has no tokenstore yet, so it is identified by the email
        # typed into the form; login() below switches this to whichever account
        # the tokenstore belongs to. Getting that wrong silently rewrites one
        # person's stored blob with another's on the next refresh.
        _marker = f"{email}-token"

        @property
        def client(self):
            return _Garth(self._marker)

        def login(self, tokenstore=None):
            BUILT.append(tokenstore or "no-token")
            via = seen_proxy()
            if not tokenstore:
                EGRESS.append((email, via))
            if "broken-proxy" in via:
                # How the library reports a proxy that is down: every strategy
                # fails, and the last one's requests error names the proxy.
                raise GarminConnectConnectionError(
                    "All login strategies exhausted: GarminConnectConnectionError: "
                    "HTTPSConnectionPool(host='sso.garmin.com', port=443): Max retries "
                    "exceeded (Caused by ProxyError('Unable to connect to proxy', "
                    "OSError('Tunnel connection failed: 403 Forbidden')))"
                )
            if email == REFUSED_ONCE_EMAIL and [e for e, _ in EGRESS].count(email) == 1:
                raise GarminConnectConnectionError(
                    "Login failed: 403 Client Error: Forbidden for url: "
                    "https://sso.garmin.com/sso/signin"
                )
            if email == LOCKED_EMAIL:
                LOCKED_TRIES.append(via)
                if len(LOCKED_TRIES) == 1:
                    raise GarminConnectAuthenticationError(
                        "Authentication failed (401 Unauthorized). Possible causes: ..."
                    )
                raise GarminConnectConnectionError(
                    "Login failed: 403 Client Error: Forbidden for url: "
                    "https://sso.garmin.com/sso/signin"
                )
            if email == NOT_ACCEPTED_EMAIL:
                trace = hosted._EGRESS.trace
                trace["steps"].append("widget:other/form_again:6.0")
                trace["form_again"] = True
                raise GarminConnectConnectionError(
                    "All login strategies exhausted: _Refused: Garmin refused this sign-in address (HTTP 403)")
            if email == LOCKED_TITLE_EMAIL:
                raise GarminConnectAuthenticationError("Widget authentication failed: 'Account Locked'")
            if email in (PASSWORD_CHANGE_EMAIL, ACCOUNT_LOCKED_ANSWER_EMAIL):
                # As the library meets it: the portal's answer, then its next request on a spent
                # address (or, directly, its last method's error).
                kind = "PASSWORD_CHANGE_REQUIRED" if email == PASSWORD_CHANGE_EMAIL else "ACCOUNT_LOCKED"
                hosted._note_refusal("https://sso.garmin.com/portal/api/login", 200, _PortalBody(kind))
                hosted._check_refused()
                raise GarminConnectConnectionError(
                    "All login strategies exhausted: GarminConnectConnectionError: portal login failed")
            if email in (WRONG_THEN_REFUSED_EMAIL, THREE_WRONG_EMAIL, REFUSED_THEN_OK_EMAIL):
                CALLS[email] = n = CALLS.get(email, 0) + 1
                wrong = {WRONG_THEN_REFUSED_EMAIL: 1, THREE_WRONG_EMAIL: 3, REFUSED_THEN_OK_EMAIL: 0}[email]
                if n <= wrong:
                    raise GarminConnectAuthenticationError(
                        "Authentication failed (401 Unauthorized). Possible causes: ..."
                    )
                if email == THREE_WRONG_EMAIL or n == wrong + 1:
                    raise GarminConnectConnectionError(
                        "Login failed: 403 Client Error: Forbidden for url: "
                        "https://sso.garmin.com/sso/signin"
                    )
            if email == WRONG_PASSWORD_EMAIL:
                raise GarminConnectAuthenticationError(
                    "Authentication failed (401 Unauthorized). Possible causes: ..."
                )
            if email == RATE_LIMITED_EMAIL:
                raise GarminConnectTooManyRequestsError(
                    "Too many login attempts. Please wait a few minutes before trying again."
                )
            if email == BLOCKED_EMAIL:
                # Cloudflare's bot challenge in front of Garmin's SSO, as the
                # library wraps it: a plain connection error with the 403 inside.
                raise GarminConnectConnectionError(
                    "Login failed: 403 Client Error: Forbidden for url: "
                    "https://sso.garmin.com/sso/signin"
                )
            if email in (SLOW_EMAIL, SLOW_EMAIL_2):
                time.sleep(1.5)
            if email == MFA_EMAIL:
                # The real library returns early here, before the line that
                # drops the plaintext password.
                return ("needs_mfa", "fake-mfa-state")
            super().login(tokenstore)
            # Identify which account answered, without echoing the blob —
            # otherwise the leak assertions below would trip on the harness.
            try:
                marker = json.loads(tokenstore or "{}").get("di_token", "none")
            except ValueError:
                marker = "unparsed"
            if tokenstore:
                self._marker = marker
            self.full_name = f"account:{marker}"
            return (None, None)

        def resume_login(self, state, code):
            EGRESS.append((f"code:{email}", seen_proxy()))
            if code == WRONG_CODE:
                # Garmin's answer to a mistyped code; its code step stays open.
                raise GarminConnectAuthenticationError("MFA verification failed: ['INVALID_MFA_CODE']")
            self.full_name = f"account:{email}-token"
            return (None, None)

        def get_user_profile(self):
            return {**PROFILE, "fullName": self.full_name}

    stub = Stub()
    # The real Garmin client keeps the typed password as an attribute, which is
    # what makes scrubbing it before parking the client meaningful.
    stub.password = password
    return stub


hosted.build_client = fake_build_client
import garmin_mcp.session as session_mod  # noqa: E402

session_mod.build_client = fake_build_client


async def anyio_run(fn, *args):
    import anyio
    return await anyio.to_thread.run_sync(fn, *args)


async def main() -> int:
    import uvicorn
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail else ''}")
        if not ok:
            failures.append(name)

    # A marker that must never appear in any response.
    # Alice signed in after emails were kept; Bob's row predates that.
    alice = store.save_user(
        "a***@example.com", json.dumps({"di_token": "alice-token", "secret": SECRET}),
        email_hash=store.email_fingerprint("alice@example.com"), email="alice@example.com",
    )
    bob = store.save_user("b***@example.com", json.dumps({"di_token": "bob-token"}))
    check("two users stored", store.count_users() == 2)

    # Nov 5: a wrong key would read everyone as signed out and drop their
    # connections one by one, so the server won't start with one.
    check("the right key opens the stored sessions", store.key_check() == (2, 2))
    try:
        hosted.refuse_wrong_key()
        started_with_right_key = True
    except SystemExit:
        started_with_right_key = False
    check("so the server starts", started_with_right_key)
    right_key = os.environ["GARMIN_MCP_SECRET"]
    os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
    try:
        check("a different key opens none of them", store.key_check() == (2, 0))
        try:
            hosted.refuse_wrong_key()
            refused = False
        except SystemExit as exc:
            refused = "new key signs everyone out" in str(exc)
        check("and the server refuses to start with it", refused)
        check("leaving both sessions untouched", store.count_users() == 2)
    finally:
        os.environ["GARMIN_MCP_SECRET"] = right_key
    check("back on the right key, both open again", store.load_blob(alice) is not None and store.key_check() == (2, 2))

    app = hosted.build_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=8931, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        await asyncio.sleep(0.1)
    check("server started", server.started)

    base = "http://127.0.0.1:8931"

    async def call(user_token: str, tool: str, args: dict | None = None, meta: dict | None = None,
                   card: bool = False):
        async with streamable_http_client(f"{base}/u/{user_token}/mcp") as (r, w):
            async with ClientSession(r, w) as sess:
                await sess.initialize()
                result = await sess.call_tool(tool, args or {}, meta=meta)
                if card:  # what the card reads, not the model's copy
                    return getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
                if getattr(result, "structuredContent", None):
                    return result.structuredContent
                return json.loads(result.content[0].text)

    try:
        tools_seen = None
        async with streamable_http_client(f"{base}/u/{alice}/mcp") as (r, w):
            async with ClientSession(r, w) as sess:
                await sess.initialize()
                listed = (await sess.list_tools()).tools
                tools_seen = {t.name for t in listed}
        check("tools served over http", "get_daily_summary" in (tools_seen or set()),
              f"{len(tools_seen or [])} tools")
        # Claude groups read-only tools apart from writing ones, so a person
        # can allow every read at once and still be asked before a change.
        hints = {t.name: t.annotations for t in listed}
        check("every tool says whether it only reads",
              all(a is not None and a.read_only_hint is not None for a in hints.values()))
        check("reads are marked read-only, writes are not",
              hints["get_daily_summary"].read_only_hint and hints["get_plan"].read_only_hint
              and not hints["schedule_workout"].read_only_hint
              and not hints["create_plan"].read_only_hint)
        # "How's my training going" once went to recovery and fitness: Claude
        # searches tools by wording, so get_plan has to carry the words.
        plan_tool = next(t for t in listed if t.name == "get_plan")
        check("a general training question routes to the plan card",
              "how's my training going" in plan_tool.description
              and "get_plan first" in hosted.mcp.instructions
              and plan_tool.title == "Training plan and progress",
              str(plan_tool.title))
        workout_tool = next(t for t in listed if t.name == "create_workout")
        check("only the work reps carry a target by default",
              "only the work reps carry a target" in workout_tool.description
              and "heart-rate ceiling" not in workout_tool.description)
        check("deleting is marked destructive, creating is not",
              hints["delete_workout"].destructive_hint and not hints["create_workout"].destructive_hint)
        # What the Connectors Directory checks on the hosted server itself.
        check("every tool served has a title in its annotations, and every write a destructive hint",
              all((a.title or "").strip() for a in hints.values())
              and all(a.destructive_hint is not None for a in hints.values() if a.read_only_hint is False),
              str(sorted(n for n, a in hints.items() if not (a.title or "").strip())))
        check("leaving a crew is marked destructive", hints["leave_crew"].destructive_hint is True)
        check("changing a crew is marked destructive and open-world, since it can share a public page",
              hints["update_crew"].destructive_hint is True and hints["update_crew"].open_world_hint is True
              and hints["get_plan"].open_world_hint is False)
        check("the crew tools carry their directory titles",
              {n: hints[n].title for n in ("get_crew", "join_crew", "update_crew", "leave_crew")}
              == {"get_crew": "Get crew week", "join_crew": "Join or start crew",
                  "update_crew": "Update crew", "leave_crew": "Leave crew"},
              str({n: hints[n].title for n in ("get_crew", "join_crew", "update_crew", "leave_crew")}))
        # Nov 30: 30 for everyone, and the eight grouped tools for the password route (a Garmin
        # Connect session) on top, which these accounts have; extended_test.py covers who is offered them.
        # Dec 5: and the three for what the coach knows and race targets.
        # Dec 18: and the cards' own tap-time link tool (hidden from the model).
        check("all 42 tools are served, each titled: 35, and the seven for the password route",
              len(hints) == 42 and "card_app_link" in hints and garmin_server.PASSWORD_ONLY <= set(hints)
              and all((a.title or "").strip() for a in hints.values()), str(len(hints)))

        # Preview features, per account. Alice is on the list (written the way
        # a person types it); Bob is not. The plan view is everyone's now; the
        # preview-only tools are what the list still decides.
        async def offered(user_token: str):
            async with streamable_http_client(f"{base}/u/{user_token}/mcp") as (r, w):
                async with ClientSession(r, w) as sess:
                    await sess.initialize()
                    tools = (await sess.list_tools()).tools
                    resources = (await sess.list_resources()).resources
            plan_tool = next(t for t in tools if t.name == "get_plan")
            view = ((getattr(plan_tool, "meta", None) or {}).get("ui") or {}).get("resourceUri")
            listed = [str(r.uri) for r in resources if str(r.uri).startswith("ui://")]
            described[user_token] = {t.name: t.description or "" for t in tools}
            return view, listed, {t.name for t in tools}

        described: dict[str, dict[str, str]] = {}

        os.environ["GARMIN_MCP_PREVIEW"] = " Alice@Example.com , carol@example.com"
        try:
            view_a, listed_a, names_a = await offered(alice)
            view_b, listed_b, names_b = await offered(bob)
            check("everyone gets the plan view",
                  bool(view_a) and view_a in listed_a and bool(view_b) and view_b in listed_b,
                  f"{view_a} {view_b}")
            check("everyone gets shoes and recovery trends, list or not",
                  {"get_shoes", "get_recovery_trends"} <= names_a & names_b, str(sorted(names_b)))
            check("only accounts on the list are offered Garmin's official API, while it's built",
                  "garmin_official" in names_a and "garmin_official" not in names_b)
            check("and the workout card, get_session, while it's tried out",
                  "get_session" in names_a and "get_session" not in names_b)
            check("and a question about one day's session is sent to it, from get_plan and get_workout",
                  all("get_session" in described[alice][t] for t in ("get_plan", "get_workout"))
                  and not any("get_session" in described[bob][t] for t in ("get_plan", "get_workout")))
            hosted._PLAN_CALLS.pop(alice, None)
            session_answer = await call(alice, "get_session", {"date": "today"})
            check("get_session reading the plan isn't taken for a get_plan, so the next read isn't held",
                  alice not in hosted._PLAN_CALLS, str(hosted._PLAN_CALLS.get(alice)))
            check("get_session answers with a session card, or says nothing is on the calendar",
                  session_answer.get("card") == "session" or "Nothing is scheduled" in str(session_answer.get("error")),
                  str(session_answer)[:300])
            # Nov 30: a whole tool call over http reads "today" on the
            # person's clock. Kiribati (+14) and Baker Island (-12) are on
            # different days at every hour, so the answer's date must follow.
            from datetime import datetime as _dtz, timedelta as _tdz2, timezone as _tzz
            check("the first call works out the person's zone and keeps it",
                  alice in garmin_server._ZONES, str(list(garmin_server._ZONES)))
            _dates = {}
            for _hours in (14, -12):
                _zone = _tzz(_tdz2(hours=_hours))
                garmin_server._ZONES[alice] = (time.monotonic(), _zone)
                _dates[_hours] = ((await call(alice, "get_session", {"date": "today"})).get("date"),
                                  _dtz.now(_zone).date().isoformat())
            garmin_server._ZONES.pop(alice, None)
            check("a tool call's today is the person's own, end to end",
                  all(got == want for got, want in _dates.values()) and _dates[14][0] != _dates[-12][0],
                  str(_dates))
            # "Where's the app?" asked in a chat had no answer (Nov 3).
            # Nov 6: preview accounts alone had it, and nobody else ever
            # reached the app from a chat. Now everyone, unless switched off.
            os.environ["GARMIN_MCP_BASE_URL"] = "https://daash.test"
            try:
                hosted._PLAN_CALLS.pop(alice, None)
                hosted._PLAN_CALLS.pop(bob, None)
                plan_a = await call(alice, "get_plan")
                hosted._PLAN_CALLS.pop(bob, None)
                # The unasked mention switched off: Bob's link is for when he asks.
                os.environ["GARMIN_MCP_APP_OFFER"] = "off"
                plan_b = await call(bob, "get_plan")
                os.environ.pop("GARMIN_MCP_APP_OFFER", None)
                os.environ["GARMIN_MCP_APP_LINK"] = "off"
                hosted._PLAN_CALLS.pop(alice, None)
                hosted._PLAN_CALLS.pop(bob, None)
                plan_a_off = await call(alice, "get_plan")
                hosted._PLAN_CALLS.pop(bob, None)
                plan_b_off = await call(bob, "get_plan")
                os.environ.pop("GARMIN_MCP_APP_LINK", None)

                async def plan_for(user_token: str) -> dict:
                    hosted._PLAN_CALLS.pop(user_token, None)
                    return await call(user_token, "get_plan")

                def offered_days_ago(user_token: str, days: int) -> None:
                    with store._connect() as conn:
                        conn.execute("UPDATE users SET app_offered_at = ? WHERE user_token = ?",
                                     (int(time.time()) - days * 24 * 3600, user_token))

                # Brought up unasked at most once a week, and never to someone
                # already using the app.
                again_a = await plan_for(alice)
                offered_days_ago(alice, 8)
                week_on_a = await plan_for(alice)
                offered_days_ago(alice, 8)
                store.save_oauth_token("app-used-test", kind="refresh", client_id=oauth.APP_CLIENT_ID,
                                       subject=alice, scopes="", resource=None, expires_at=None)
                using_a = await plan_for(alice)
                store.delete_oauth_token("app-used-test")
                # Nov 6: on for everyone unless switched off.
                offer_b = await plan_for(bob)
                # Dec 18: the card asks for a fresh link when tapped, so a card tapped late still signs in.
                tap_args = {"route": "plan", "week": "2026-12-14", "focus": "2026-12-17", "tool": "get_plan"}
                tapped_1 = await call(alice, "card_app_link", tap_args)
                tapped_2 = await call(alice, "card_app_link", tap_args)
                tapped_run = await call(bob, "card_app_link", {"route": "run/123", "tool": "get_activity_details"})
                tapped_bad = await call(alice, "card_app_link", {"route": "../admin", "week": "soon"})
            finally:
                os.environ.pop("GARMIN_MCP_BASE_URL", None)
                os.environ.pop("GARMIN_MCP_APP_LINK", None)
                os.environ.pop("GARMIN_MCP_APP_OFFER", None)
                # Reads after these aren't sent with them, so nothing is held.
                hosted._PLAN_CALLS.pop(alice, None)
                hosted._PLAN_CALLS.pop(bob, None)
            tap_1, tap_2 = str(tapped_1.get("url", "")), str(tapped_2.get("url", ""))
            check("a tapped card gets a fresh link, on the week and run it shows, marked as the card's",
                  tap_1.startswith("https://daash.test/app/#/plan?login=")
                  and "&week=2026-12-14&focus=2026-12-17&source=card&tool=get_plan" in tap_1, tap_1)
            tap_code = tap_1.partition("login=")[2].partition("&")[0]
            check("each tap its own code, signing in the person whose card it is",
                  tap_1 != tap_2 and store.take_handoff(tap_code) == alice
                  and store.take_handoff(tap_2.partition("login=")[2].partition("&")[0]) == alice, f"{tap_1} {tap_2}")
            check("a run card's tap opens that run, for its own person",
                  str(tapped_run.get("url", "")).startswith("https://daash.test/app/#/run/123?login=")
                  and store.take_handoff(str(tapped_run.get("url")).partition("login=")[2].partition("&")[0]) == bob,
                  str(tapped_run))
            check("a screen it doesn't know gets no link", "url" not in tapped_bad and tapped_bad.get("error"), str(tapped_bad))
            check("and a tap isn't counted as a tool the model called",
                  (alice, "card_app_link") not in hosted._TOOL_REPORTED, str(sorted(k for k in hosted._TOOL_REPORTED if k[0] == alice)))
            app_a = plan_a.get("app") or {}
            app_b = plan_b.get("app") or {}
            code = str(app_a.get("url", "")).partition("login=")[2].partition("&")[0]
            code_b = str(app_b.get("url", "")).partition("login=")[2].partition("&")[0]
            check("the plan in a chat carries the Daash app's link",
                  str(app_a.get("url", "")).startswith("https://daash.test/app/#/plan?login=")
                  and "Daash app" in str(app_a.get("note")), str(plan_a)[:300])
            check("and it signs that person in", bool(code) and store.take_handoff(code) == alice)
            check("for everyone, not only accounts trying previews",
                  bool(code_b) and store.take_handoff(code_b) == bob, str(plan_b.get("app")))
            check("switched off, only preview accounts have it",
                  "app" in plan_a_off and "app" not in plan_b_off, str(plan_b_off.get("app")))
            offer_note, ask_note = garmin_server.APP_OFFER_NOTE, garmin_server.APP_NOTE
            check("the first time, a preview account's model is asked to mention the app once, and the link says so",
                  app_a.get("note") == offer_note and "&source=chat_offer&tool=get_plan" in str(app_a.get("url", "")), str(app_a))
            check("switched off, it isn't brought up outside preview: their link is for when they ask",
                  app_b.get("note") == ask_note and "&source=chat&tool=get_plan" in str(app_b.get("url", "")), str(app_b))
            app_again = again_a.get("app") or {}
            check("not again the same week", app_again.get("note") == ask_note
                  and "&source=chat&tool=get_plan" in str(app_again.get("url", "")), str(app_again))
            check("a week on, it can be mentioned again", (week_on_a.get("app") or {}).get("note") == offer_note,
                  str(week_on_a.get("app")))
            check("never to someone who has used the app in the last two weeks",
                  (using_a.get("app") or {}).get("note") == ask_note, str(using_a.get("app")))
            check("and by default it's brought up for everyone, not only preview accounts",
                  (offer_b.get("app") or {}).get("note") == offer_note, str(offer_b.get("app")))
            check("each mention is counted", any(e.get("event") == "app_link_offered" for e in SENT),
                  str([e.get("event") for e in SENT][-10:]))
            check("get_plan's description is unchanged for everyone else: the tool list stays as reviewed",
                  "Daash app" in described[alice]["get_plan"]
                  and "Daash app" not in described[bob]["get_plan"])
            # Nothing is in preview now, but the list must still be read right
            # for the next thing that is.
            status_a_on = await call(alice, "get_connection_status")
            status_b_on = await call(bob, "get_connection_status")
            check("an account on the preview list is still recognised",
                  status_a_on.get("preview_features") == "on" and "preview_features" not in status_b_on,
                  f"{status_a_on.get('preview_features')} {status_b_on.get('preview_features')}")
            os.environ["GARMIN_MCP_PREVIEW"] = "on"
            check("'on' switches it on for everyone",
                  (await call(bob, "get_connection_status")).get("preview_features") == "on")
            os.environ.pop("GARMIN_MCP_PREVIEW")
            check("unset, nobody gets it",
                  "preview_features" not in await call(alice, "get_connection_status"))
        finally:
            os.environ.pop("GARMIN_MCP_PREVIEW", None)

        day = await call(alice, "get_daily_summary", {"date": "2026-09-22"})
        check("alice gets data", day.get("steps") == 12345, str(day)[:120])

        BUILT.clear()
        hosted._SESSIONS.clear()  # force a fresh login so each one is observable
        status_a = await call(alice, "get_connection_status")
        status_b = await call(bob, "get_connection_status")
        check("alice is authenticated", status_a.get("authenticated") is True,
              str(status_a)[:160])
        check("alice's request signed in with her token, then bob's with his",
              len(BUILT) == 2 and "alice-token" in BUILT[0] and "bob-token" in BUILT[1], str(BUILT)[:200])
        check("neither leaks into the other",
              "bob-token" not in BUILT[0] and "alice-token" not in BUILT[1])
        check("and the status names nobody: no name, no address",
              "garmin_display_name" not in status_a and "example.com" not in json.dumps(status_a)
              and "alice" not in json.dumps(status_a).lower(), str(status_a)[:200])
        check("token blob never appears in a response",
              SECRET not in json.dumps(status_a) and SECRET not in json.dumps(day))
        check("no server filesystem path exposed",
              "/Users/" not in json.dumps(status_a)
              and "token_cache" in status_a
              and "path" not in json.dumps(status_a["token_cache"]),
              str(status_a.get("token_cache")))

        # stdlib rather than another dependency just for three requests
        import urllib.error
        import urllib.parse
        import urllib.request

        def fetch(path: str, data: bytes | None = None) -> tuple[int, str]:
            req = urllib.request.Request(
                f"{base}{path}",
                data=data,
                headers={"accept": "application/json, text/event-stream",
                         "content-type": "application/json"},
            )
            try:
                with urllib.request.urlopen(req, timeout=15) as r:
                    return r.status, r.read().decode("utf-8", "replace")
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode("utf-8", "replace")

        code, _ = await anyio_run(fetch, f"/u/{'z' * 40}/mcp",
                                  b'{"jsonrpc":"2.0","id":1,"method":"initialize"}')
        check("unknown connector URL rejected", code == 404, str(code))
        code, body = await anyio_run(fetch, "/")
        check("landing page serves", code == 200 and "Connect Garmin" in body)

        # The front page quotes this number, from another origin, so the body
        # has to be exactly one count and the CORS header has to be there.
        def fetch_stats() -> tuple[int, str, str]:
            with urllib.request.urlopen(f"{base}/stats", timeout=15) as r:
                return (r.status, r.headers.get("Access-Control-Allow-Origin", ""),
                        r.read().decode())

        code, cors, stats_raw = await anyio_run(fetch_stats)
        stats_body = json.loads(stats_raw) if code == 200 else {}
        check("stats serve the two public counts",
              code == 200 and list(stats_body) == ["active_30d", "connected_ever"], stats_raw[:80])
        check("stats count both recent users",
              stats_body.get("active_30d") == 2, stats_raw[:80])
        check("everyone ever connected: both users, from the server's own record",
              stats_body.get("connected_ever") == 2, stats_raw[:80])
        # Nov 13: someone who connects and then leaves stays counted, once, and
        # signing in again doesn't count them twice.
        since = 0
        counted = store.count_people_since(since)
        store.save_user("p***@example.com", json.dumps({"di_token": "p"}), email_hash="passing-hash")
        store.save_user("p***@example.com", json.dumps({"di_token": "p2"}), email_hash="passing-hash")
        with store._connect() as conn:
            conn.execute("DELETE FROM users WHERE email_hash = 'passing-hash'")
        check("someone who connected and left is still counted, once",
              store.count_people_since(since) == counted + 1, str(store.count_people_since(since) - counted))
        check("rows from before the record are added once at start, never twice",
              store.record_people() == 0 and store.count_people_since(since) == counted + 1)
        hosted._STATS_CACHE["at"] = 0.0
        check("stats readable from the website's origin", cors == "*", repr(cors))
        check("stats reveal nothing else",
              SECRET not in stats_raw and "example.com" not in stats_raw
              and alice not in stats_raw)

        with store._connect() as conn:
            seen = conn.execute(
                "SELECT last_seen_at FROM users WHERE user_token = ?", (alice,)
            ).fetchone()[0]
        check("a tool call marks the person as seen",
              seen is not None and time.time() - seen < 60, str(seen))
        landing = body
        code, body = await anyio_run(fetch, "/connect")
        check("sign-in form serves",
              code == 200 and "type=password" in body.replace('"', ""))
        # A slip like "@gmail.con" passes the browser's own check; the form
        # offers the likely address (behaviour checked in a browser by hand).
        check("the sign-in form can suggest a mistyped email domain",
              'id=email-hint' in body and '"gmail.com"' in body and "Did you mean" in body)
        # Dec 20: people new to Daash (from the website's Open app) tried to make up a Daash password.
        check("the sign-in form's title and heading say it's the Garmin account",
              "<title>Sign in with your Garmin account" in body and "<h1>Sign in with your Garmin account</h1>" in body
              and "Sign in on Daash" not in body, body[:300])
        check("and it still says the page is Daash's, and the password goes to Garmin and isn't stored",
              "This page is Daash&rsquo;s, not Garmin&rsquo;s." in body and "It is never stored." in body)

        # Both pages ask for a Garmin password, so both have to say what happens
        # to it. These are f-strings interpolating PRIVACY_URL: a stray brace or
        # a missing prefix renders the placeholder as literal text, which no
        # other check would notice.
        for label, page_body in (("landing page", landing), ("sign-in form", body)):
            check(f"{label} links the privacy policy",
                  hosted.PRIVACY_URL in page_body and "{PRIVACY_URL}" not in page_body)
        # Someone sent only the connector address has never seen the website.
        check("the sign-in form links the guide to what to ask",
              hosted.GUIDE_URL in body and "{GUIDE_URL}" not in body)

        # The submitted credentials must reach Garmin. They previously did not:
        # build_client read the environment, so a hosted sign-in used the
        # operator's credentials or none at all.
        SIGNIN_CREDS.clear()
        form = urllib.parse.urlencode(
            {"email": "someone@example.com", "password": "their-own-password"}
        ).encode()
        req = urllib.request.Request(
            f"{base}/connect", data=form,
            headers={"content-type": "application/x-www-form-urlencoded"},
        )

        def post_signin():
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code

        await anyio_run(post_signin)
        check("sign-in passes the typed credentials through",
              SIGNIN_CREDS and SIGNIN_CREDS[-1] == ("someone@example.com", "their-own-password"),
              str(SIGNIN_CREDS[-1:]))
        # Dec 20: a space pasted or autofilled around the email is trimmed before Garmin sees it;
        # the password goes exactly as typed, spaces and all (a space can be part of a password).
        SIGNIN_CREDS.clear()
        req = urllib.request.Request(
            f"{base}/connect", data=urllib.parse.urlencode(
                {"email": "  spaced@example.com \t", "password": " pass word "}).encode(),
            headers={"content-type": "application/x-www-form-urlencoded"},
        )
        await anyio_run(post_signin)
        check("the email reaches Garmin trimmed, the password untouched",
              SIGNIN_CREDS and SIGNIN_CREDS[-1] == ("spaced@example.com", " pass word "),
              str([(e, len(p or "")) for e, p in SIGNIN_CREDS[-1:]]))

        # ---- everything below was unreachable until the stub grew a .client --

        def post(path: str, fields: dict) -> tuple:
            body = urllib.parse.urlencode(fields).encode()
            request = urllib.request.Request(
                f"{base}{path}", data=body,
                headers={"content-type": "application/x-www-form-urlencoded"},
            )
            try:
                with urllib.request.urlopen(request, timeout=20) as r:
                    return r.status, r.read().decode()
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode()

        def signin(email: str) -> tuple:
            return post("/connect", {"email": email, "password": "pw"})

        code, body = await anyio_run(signin, "repeat@example.com")
        first = re.search(r"/u/([A-Za-z0-9_-]{16,})/mcp", body)
        check("sign-in completes and shows a connector URL", code == 200 and bool(first),
              f"status {code}")

        # Signing in again used to mint a second URL and leave the first one
        # working for ever, with no way to take it back.
        code, body = await anyio_run(signin, "repeat@example.com")
        second = re.search(r"/u/([A-Za-z0-9_-]{16,})/mcp", body)
        check("signing in again issues a different URL",
              bool(second) and first and second.group(1) != first.group(1))
        if first and second:
            check("the previous URL is revoked, not left working",
                  store.get_user(first.group(1)) is None)
            check("the new URL works", store.get_user(second.group(1)) is not None)
            check("one row per person, not one per sign-in",
                  len(store.tokens_for(store.email_fingerprint("repeat@example.com"))) == 1)

            # Someone must be able to destroy their own session.
            code, body = await anyio_run(post, "/disconnect", {"t": second.group(1)})
            check("disconnect deletes the stored session",
                  code == 200 and store.get_user(second.group(1)) is None)
            gone = [e["properties"] for e in SENT if e.get("event") == "connector_disconnected"]
            check("and is counted as a disconnect from the page, with its route",
                  any(g.get("via") == "disconnect_page" and g.get("login_route") == "password"
                      and g.get("what") == "everything" for g in gone), str(gone))

        # Connect pressed three times while Garmin is still answering the first:
        # one login, and every press gets the same result.
        hosted._ATTEMPTS.clear()
        before = len(SIGNIN_CREDS)
        import concurrent.futures as _cf

        def press(_):
            return signin(SLOW_EMAIL)

        with _cf.ThreadPoolExecutor(3) as pool:
            futures = []
            for i in range(3):
                futures.append(pool.submit(press, i))
                time.sleep(0.2)
            presses = [f.result() for f in futures]
        urls = {m.group(1) for _, b in presses if (m := re.search(r"/u/([A-Za-z0-9_-]{16,})/mcp", b))}
        check("pressing Connect again while signing in sends Garmin one login",
              len(SIGNIN_CREDS) - before == 1, str(SIGNIN_CREDS[before:]))
        check("every press gets the same connector URL",
              all(c == 200 for c, _ in presses) and len(urls) == 1, str([c for c, _ in presses]))
        check("nothing is held once the sign-in finishes", not hosted._IN_FLIGHT)
        code, _ = await anyio_run(signin, SLOW_EMAIL)
        check("pressing again after an answer is a fresh sign-in",
              code == 200 and len(SIGNIN_CREDS) - before == 2)
        # A sign-in slower than the hold starts its page early and keeps the
        # connection busy with spaces, so Fly's 60 second limit never cuts it.
        hold, keepalive = hosted.SIGNIN_HOLD, hosted.SIGNIN_KEEPALIVE
        hosted.SIGNIN_HOLD, hosted.SIGNIN_KEEPALIVE = 0.3, 0.2
        try:
            code, body = await anyio_run(signin, SLOW_EMAIL)
        finally:
            hosted.SIGNIN_HOLD, hosted.SIGNIN_KEEPALIVE = hold, keepalive
        check("a slow sign-in starts its page early and still ends on the result",
              code == 200 and body.startswith(" ") and body.lstrip().startswith("<!doctype html>")
              and bool(re.search(r"/u/([A-Za-z0-9_-]{16,})/mcp", body)),
              f"{code} {body[:40]!r}")
        check("a fast sign-in is answered as before, nothing sent ahead of the page",
              hosted.SIGNIN_HOLD >= 15 and (await anyio_run(signin, "fast@example.com"))[1].startswith("<!doctype"))
        code, body = await anyio_run(fetch, "/connect")
        check("the sign-in form says it's working once pressed",
              'data-wait="Connecting to Garmin' in body and "please don&rsquo;t press again" in body
              and "f.dataset.sent" in body and "data-later=" in body)

        # A sign-in that stops for a code parks the client in memory for ten
        # minutes. garminconnect only drops the password on the clean path, so
        # without scrubbing it here the plaintext sat in that dict the whole
        # time — while the page promised it was not kept.
        hosted._ATTEMPTS.clear()
        hosted._PENDING.clear()
        code, body = await anyio_run(signin, MFA_EMAIL)
        check("a sign-in needing a code asks for one",
              code == 200 and "action=/mfa" in body and "text message or email" in body,
              f"status {code}")
        check("the pending sign-in was parked", len(hosted._PENDING) == 1)
        check("no plaintext password survives in the pending sign-in",
              all(p["client"].password is None for p in hosted._PENDING.values()),
              str([p["client"].password for p in hosted._PENDING.values()]))
        # Nov 14: a mistyped code sent people back to the start. Garmin keeps
        # its code step open, so the same page asks again.
        pending_id = re.search(r'name=pending value="([^"]+)"', body).group(1)
        code, body = await anyio_run(post, "/mfa", {"pending": pending_id, "code": WRONG_CODE})
        check("a wrong code asks again on the same page, for the same sign-in",
              code == 400 and f'name=pending value="{pending_id}"' in body
              and "wasn&rsquo;t accepted" in body and "action=/mfa" in body, f"status {code}")
        code, body = await anyio_run(post, "/mfa", {"pending": pending_id, "code": "123456"})
        check("and the right code then gets in", code == 200 and "/mcp" in body and not hosted._PENDING,
              f"status {code}")
        hosted._ATTEMPTS.clear()
        code, body = await anyio_run(signin, MFA_EMAIL)
        pending_id = re.search(r'name=pending value="([^"]+)"', body).group(1)
        for _ in range(hosted.MFA_TRIES):
            code, body = await anyio_run(post, "/mfa", {"pending": pending_id, "code": WRONG_CODE})
        check("after three wrong codes, the sign-in form comes back with the email kept",
              code == 400 and f'value="{MFA_EMAIL}"' in body and "name=password" in body
              and pending_id not in hosted._PENDING, f"status {code}")
        code, body = await anyio_run(post, "/mfa", {"pending": pending_id, "code": "123456"})
        check("a code step that has closed says so, with a way back",
              code == 400 and "has closed" in body and 'class=button href="/connect"' in body, f"status {code}")
        hosted._PENDING.clear()

        # The credential must not reach the logs.
        record = logging.LogRecord(
            "uvicorn.access", logging.INFO, __file__, 1,
            'GET /u/SUPERSECRETTOKENVALUE123456/mcp HTTP/1.1 200', (), None,
        )
        hosted.RedactUserTokens().filter(record)
        check("connector URL is redacted from log records",
              "SUPERSECRETTOKENVALUE123456" not in record.getMessage(),
              record.getMessage())

        # Sign-up is an open door unless an invite code is set.
        hosted.INVITE_CODE = "let-me-in"
        hosted._ATTEMPTS.clear()
        try:
            code, _ = await anyio_run(signin, "gatecrasher@example.com")
            check("sign-in refused without the invite code", code == 403, str(code))
            code, _ = await anyio_run(
                post, "/connect",
                {"email": "friend@example.com", "password": "pw", "invite": "let-me-in"},
            )
            check("sign-in accepted with the invite code", code == 200, str(code))
        finally:
            hosted.INVITE_CODE = ""

        # Each way Garmin says no gets its own page and its own word, because
        # each wants a different response from the person reading it.
        hosted._ATTEMPTS.clear()
        code, body = await anyio_run(signin, WRONG_PASSWORD_EMAIL)
        check("a wrong password is called a wrong password, and it's the Garmin Connect password",
              code == 400 and "That password didn&rsquo;t work." in body
              and "your Garmin Connect password (the one for the Garmin app), not your email password" in body,
              f"status {code}")
        check("a wrong password brings the form back with the email as typed, to fix a slip or retype the password",
              f'value="{WRONG_PASSWORD_EMAIL}"' in body and "name=password" in body
              and body.index("didn&rsquo;t work") < body.index("name=password"))
        wrong = [e for e in SENT if e["event"] == "sign_in_failed"
                 and e["properties"].get("account") == hosted.mask_email(WRONG_PASSWORD_EMAIL)]
        check("a failed sign-in reports what failed, by type, never by message",
              wrong and wrong[-1]["properties"].get("error_type") == "GarminConnectAuthenticationError"
              and "Possible causes" not in json.dumps(wrong[-1]),
              str(wrong[-1]["properties"] if wrong else None))
        # Dec 11: the reset is a button from the first wrong try; the lock warning still waits for the second.
        check("a first wrong password shows the reset as a button, counted as after_failure, no lock warning yet",
              ">Reset it here</a>" in body and "data-placement=after_failure data-failures=1" in body
              and "class=button data-tap=reset data-placement=after_failure data-failures=1" in body
              and "Garmin locks accounts" not in body, body[:200])
        check("the retry shows the password as it's retyped, through the eye, with the email kept",
              re.search(r"id=password name=password type=text\b", body) is not None
              and "aria-pressed=true" in body and 'aria-label="Hide password"' in body
              and f'value="{WRONG_PASSWORD_EMAIL}"' in body and 'form.addEventListener("submit"' in body, body[:200])
        # Dec 20: a saved password is filed under garmin.com, not daash.run.
        check("a wrong password says a password manager keeps it under garmin.com, beside the reset button",
              "Password managers save it under garmin.com, not daash.run, so look there before guessing again." in body
              and body.index("under garmin.com") < body.index("class=button data-tap=reset")
              < body.index("name=password"), body[:200])
        check("after a wrong password the Apple or Google note is shown, in the message above the form",
              "Signed in to Garmin with Apple or Google?" in body and "id=social-note" in body
              and body.index("id=social-note") < body.index("name=password"), body[:200])
        props = wrong[-1]["properties"]
        check("a wrong password's event says the page's language and the kind of address",
              props.get("lang") == "en" and props.get("email_domain_group") == "other", str(props))
        check("and neither new property is the address or the password",
              all(WRONG_PASSWORD_EMAIL not in str(props.get(k)) and "example.com" not in str(props.get(k))
                  and props.get(k) != "pw" for k in ("lang", "email_domain_group")), str(props))
        check("a failed sign-in carries the category the setup report groups by, and the device",
              wrong[-1]["properties"].get("category") == "wrong_credentials"
              and wrong[-1]["properties"].get("device") == "computer"
              and wrong[-1]["properties"].get("login_route") == "password", str(wrong[-1]["properties"]))
        hosted._ATTEMPTS.clear()
        code, body = await anyio_run(signin, WRONG_PASSWORD_EMAIL)
        check("a second wrong password makes the reset a button and says Garmin locks accounts",
              code == 400 and "Garmin locks accounts after several wrong tries. If you&rsquo;re not sure, reset it rather than guessing." in body
              and "class=button data-tap=reset data-placement=after_failure data-failures=2" in body, f"status {code}")
        # Nov 14: Garmin's lock page came back as a wrong password, which sent
        # the person to try another password and keep the lock going.
        hosted._ATTEMPTS.clear()
        code, body = await anyio_run(signin, LOCKED_TITLE_EMAIL)
        locked = [e for e in SENT if e["event"] == "sign_in_failed"
                  and e["properties"].get("account") == hosted.mask_email(LOCKED_TITLE_EMAIL)]
        check("Garmin's lock page reads as the lock, not as a wrong password, with the reset as a button",
              code == 400 and "temporarily locked sign-ins to your account" in body and "didn&rsquo;t work" not in body
              and "data-placement=locked" in body and "wait about 30 minutes" in body
              and locked and locked[-1]["properties"].get("reason") == "account_locked"
              and locked[-1]["properties"].get("category") == "account_locked",
              f"status {code} {locked[-1]['properties'] if locked else None}")
        hosted._ATTEMPTS.clear()
        hosted._WRONG_PASSWORD.clear()

        # Nov 14: the sign-in form's helpers. "Forgot your Garmin password?"
        # opens Garmin in a new tab so this one, and the request, stay put.
        code, body = await anyio_run(fetch, "/connect")
        check("the form links Garmin's password page in a new tab, tracked as under_field",
              "Forgot your Garmin password?" in body and 'target=_blank rel=noopener data-tap=reset data-placement=under_field data-failures=0' in body
              and hosted.GARMIN_RESET_URL in body and "/connect/tap" in body, body[:120])
        check("the email is kept for the tab if Garmin's page replaces this one, and never the password",
              'sessionStorage.setItem("daash-garmin-email"' in body and "sessionStorage.setItem(\"daash-garmin-password" not in body
              and body.count("sessionStorage.setItem") == 1)
        check("the Apple or Google line stays off until Garmin's handling is confirmed",
              "Apple or Google" not in body and "id=social-note" not in body)
        check("the form starts with the password hidden",
              re.search(r"id=password name=password type=password\b", body) is not None and "aria-pressed=false" in body)
        check("the form has the keyboard hint, hidden until a field gets a non-English letter",
              "id=ime-hint role=status hidden" in body and "isn&rsquo;t typing English letters" in body
              and 'tap("ime_warning", null, {field: f[0]})' in body)
        before = len(SENT)
        for what in ("reset", "show_password", "nonsense"):
            status, _ = await anyio_run(post, "/connect/tap", {"what": what, "flow": ""})
        time.sleep(0.3)
        taps = [e for e in SENT[before:] if e["event"] == "sign_in_tap"]
        check("a tap on the reset link or the eye is counted, the word only, and nothing else is",
              status == 204 and [e["properties"]["what"] for e in taps] == ["reset", "show_password"]
              and all(e["distinct_id"] == "anonymous" and "account" not in e["properties"] for e in taps),
              str([e["properties"] for e in taps]))
        # Dec 11: the keyboard hint and the Apple/Google note are counted, with the field's name only.
        before = len(SENT)
        await anyio_run(post, "/connect/tap", {"what": "ime_warning", "flow": "", "field": "password",
                                               "value": "ㅁㅁㅁ", "password": "secret"})
        await anyio_run(post, "/connect/tap", {"what": "ime_warning", "flow": "", "field": "someone@example.com"})
        await anyio_run(post, "/connect/tap", {"what": "social_note_seen", "flow": "", "field": "email"})
        time.sleep(0.3)
        taps = [e["properties"] for e in SENT[before:] if e["event"] == "sign_in_tap"]
        check("ime_warning and social_note_seen are counted, with field email or password and nothing typed",
              [(t["what"], t.get("field")) for t in taps]
              == [("ime_warning", "password"), ("ime_warning", None), ("social_note_seen", None)]
              and "secret" not in json.dumps(taps) and "someone@example.com" not in json.dumps(taps)
              and "ㅁ" not in json.dumps(taps, ensure_ascii=False), str(taps))
        # Nov 16: password_reset_link_clicked, by where the link sat and how
        # many wrong tries came before; anything odd is read safely.
        before = len(SENT)
        await anyio_run(post, "/connect/tap", {"what": "reset", "flow": "", "placement": "after_failure", "failures": "2"})
        await anyio_run(post, "/connect/tap", {"what": "reset", "flow": "", "placement": "locked", "failures": "3"})
        await anyio_run(post, "/connect/tap", {"what": "reset", "flow": "", "placement": "<b>", "failures": "lots",
                                               "email": "someone@example.com", "password": "secret"})
        time.sleep(0.3)
        resets = [e["properties"] for e in SENT[before:] if e["event"] == "password_reset_link_clicked"]
        check("password_reset_link_clicked says where and after how many failures, never who or what was typed",
              [(r["placement"], r["failure_count"]) for r in resets] == [("after_failure", 2), ("locked", 3), ("under_field", 0)]
              and not any(k in r for r in resets for k in ("email", "password", "account"))
              and "someone@example.com" not in json.dumps(resets) and "secret" not in json.dumps(resets),
              str(resets))

        # A visitor from daash.run: the website's PostHog id rides in on a
        # parent-domain cookie and is joined to the person at sign-in.
        def signin_from_website(email: str, visitor: str) -> tuple:
            request = urllib.request.Request(
                f"{base}/connect", data=urllib.parse.urlencode({"email": email, "password": "pw"}).encode(),
                headers={"content-type": "application/x-www-form-urlencoded",
                         "cookie": f"daash_vid={visitor}; daash_src=chatgpt.com"})
            try:
                with urllib.request.urlopen(request, timeout=20) as r:
                    return r.status, r.read().decode()
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode()

        before = len(SENT)
        code, _ = await anyio_run(signin_from_website, "visitor@example.com", "01a1db21-e53b-7c79-9c25-d3682b7f3006")
        time.sleep(0.3)
        mine = SENT[before:]
        names = [e["event"] for e in mine]
        identify = [e for e in mine if e["event"] == "$identify"]
        started_ev = [e for e in mine if e["event"] == "sign_in_started"]
        check("a sign-in from a daash.run visitor joins the visit to the person, once, when Garmin accepts it",
              code == 200 and len(identify) == 1 and names.index("$identify") < names.index("sign_in_succeeded")
              and identify[0]["properties"].get("$anon_distinct_id") == "01a1db21-e53b-7c79-9c25-d3682b7f3006"
              and identify[0]["properties"].get("$process_person_profile") is True
              and identify[0]["distinct_id"] == started_ev[0]["distinct_id"]
              and identify[0]["properties"].get("$set") == {"email": "visitor@example.com"}, str(names))
        check("and the sign-in says it came from the website",
              started_ev and started_ev[0]["properties"].get("website_visitor") is True)
        before = len(SENT)
        code, _ = await anyio_run(signin_from_website, "visitor2@example.com", 'bad"value')
        time.sleep(0.3)
        check("a cookie that isn't a PostHog id is ignored: the person gets their email, and no visit",
              code == 200 and [e["properties"].get("$anon_distinct_id") for e in SENT[before:]
                               if e["event"] == "$identify"] == [None])
        hosted._ATTEMPTS.clear()
        hosted._paused_until = 0.0
        code, body = await anyio_run(signin, RATE_LIMITED_EMAIL)
        check("a rate limit says to wait, not to worry",
              code == 400 and "slow down" in body and "paused for 30 minutes" in body, f"status {code}")

        # While Garmin's limit is in force, nobody's attempt is passed on to
        # it: each would count against the limit everyone shares.
        tried_before = len(SIGNIN_CREDS)
        code, body = await anyio_run(signin, "later@example.com")
        check("after a rate limit, the next sign-in is paused, not sent to Garmin",
              code == 429 and "paused" in body and "minutes" in body
              and len(SIGNIN_CREDS) == tried_before, f"status {code}")
        hosted._paused_until = 0.0
        code, body = await anyio_run(signin, "later@example.com")
        check("once the pause is over, sign-in works again",
              code == 200 and "/mcp" in body, f"status {code}")

        code, body = await anyio_run(signin, BLOCKED_EMAIL)
        check("a network block apologises and says when to try again, not to find the operator",
              code == 400 and "turned this sign-in away" in body and "try again" in body
              and "whoever runs" not in body, f"status {code}")
        check("a network block pauses sign-ins too", hosted._pause_left() > 0)
        hosted._paused_until = 0.0

        # Through the sign-in proxy, every attempt gets an address of its own,
        # a refusal is tried once more from a new one, and a proxy that is
        # down falls back to the server's own address rather than failing.
        proxy_user = "http://user:secret_country-gb_session-AAAAAAAA_lifetime-30m"
        # "Directly" leaves whatever proxy settings the process already had.
        proxy_keys = ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy")
        ambient = {k: os.environ.get(k) for k in proxy_keys}
        os.environ["GARMIN_MCP_LOGIN_PROXY"] = proxy_user + "@geo.example.net:12321"
        try:
            sessions = {re.search(r"_session-(\w+)", hosted.login_proxy()).group(1)
                        for _ in range(5)}
            check("each sign-in gets a fresh proxy session",
                  len(sessions) == 5 and "AAAAAAAA" not in sessions, str(sessions))
            check("the rest of the proxy address is kept as written",
                  hosted.login_proxy().endswith("_lifetime-30m@geo.example.net:12321"))

            hosted._ATTEMPTS.clear()
            EGRESS.clear()
            code, body = await anyio_run(signin, REFUSED_ONCE_EMAIL)
            tried = [via for e, via in EGRESS if e == REFUSED_ONCE_EMAIL]
            check("a refusal through the proxy is retried once from a new address",
                  code == 200 and "/mcp" in body and len(tried) == 2
                  and all("geo.example.net" in v for v in tried) and tried[0] != tried[1],
                  f"status {code} {len(tried)}")
            check("a refusal through the proxy pauses nobody", hosted._pause_left() == 0)

            EGRESS.clear()
            code, body = await anyio_run(signin, BLOCKED_EMAIL)
            tried = [via for e, via in EGRESS if e == BLOCKED_EMAIL]
            n = hosted.SIGNIN_TRIES
            check("refusals are tried from each address allowed, then stop",
                  code == 400 and len(tried) == n and len(set(tried)) == n, f"status {code} {len(tried)}")
            check("refused every time through the proxy, the page says so and claims no pause",
                  "turned this sign-in away" in body and f"{n - 1} other addresses" in body
                  and "paused" not in body and hosted._pause_left() == 0)

            # Dec 25: the form shown again and then a refusal is most likely the email or password. One
            # address, the form back with the email in it, and never "it is not your password".
            EGRESS.clear()
            hosted._ATTEMPTS.clear()
            sent_before = len(SENT)
            code, body = await anyio_run(signin, NOT_ACCEPTED_EMAIL)
            time.sleep(0.3)
            events = SENT[sent_before:]
            failed = [e["properties"] for e in events if e["event"] == "sign_in_failed"]
            check("the form again and then a refusal is not retried, and pauses nobody",
                  code == 400 and len(EGRESS) == 1 and hosted._pause_left() == 0
                  and "sign_in_retried" not in [e["event"] for e in events], f"status {code} {len(EGRESS)}")
            check("the page asks to check both, keeps the email, and claims neither cause as certain",
                  "didn&rsquo;t accept that sign-in" in body and "Check both below" in body
                  and "wait a few minutes and try again" in body and f'value="{NOT_ACCEPTED_EMAIL}"' in body
                  and "is not your password" not in body and "password didn&rsquo;t work" not in body
                  and "turned this sign-in away" not in body and "data-placement=not_accepted" in body, body[:300])
            check("and it has its own reason, not counted as a wrong password Garmin confirmed",
                  [f.get("reason") for f in failed] == ["not_accepted"]
                  and failed[0].get("category") == "likely_wrong_credentials"
                  and hosted._wrong_password_count(NOT_ACCEPTED_EMAIL) == 0, str(failed))
            quiet = hosted.signin_check_once(NOT_ACCEPTED_EMAIL)
            check("the server's test sign-in passes on it, from one address",
                  quiet["ok"] and quiet["reasons"] == ["not_accepted"], str(quiet))
            hosted._ATTEMPTS.clear()

            # Dec 16: Garmin asking for a password change, or saying the account is locked, is about
            # the account: no other address, and the page says what to do instead of "try again".
            for addr, reason, words in (
                    (PASSWORD_CHANGE_EMAIL, "password_change_required", "Garmin is asking you to change your Garmin password."),
                    (ACCOUNT_LOCKED_ANSWER_EMAIL, "account_locked", "Garmin has temporarily locked sign-ins to your account.")):
                EGRESS.clear()
                sent_before = len(SENT)
                code, body = await anyio_run(signin, addr)
                time.sleep(0.3)
                failed = [e["properties"] for e in SENT[sent_before:] if e["event"] == "sign_in_failed"]
                tried = [via for e, via in EGRESS if e == addr]
                check(f"Garmin's {reason} answer is not retried from another address and pauses nobody",
                      code == 400 and len(tried) == 1 and hosted._pause_left() == 0, f"status {code} {len(tried)}")
                check(f"Garmin's {reason} answer gets its own page and reason",
                      words in body and "turned this sign-in away" not in body
                      and [f.get("reason") for f in failed] == [reason], str([f.get("reason") for f in failed]))
            check("the password-change page links Garmin's reset as a button",
                  "data-placement=password_change" in (await anyio_run(signin, PASSWORD_CHANGE_EMAIL))[1])

            # The person is waiting on the page: no new attempt once the time is up.
            budget = hosted.SIGNIN_BUDGET
            hosted.SIGNIN_BUDGET = 0
            try:
                EGRESS.clear()
                code, body = await anyio_run(signin, BLOCKED_EMAIL)
                check("no retry starts once the time budget is spent",
                      code == 400 and len(EGRESS) == 1 and "tried again" not in body,
                      f"status {code} {len(EGRESS)}")
            finally:
                hosted.SIGNIN_BUDGET = budget

            EGRESS.clear()
            code, body = await anyio_run(signin, RATE_LIMITED_EMAIL)
            check("a rate limit through the proxy says when to retry, and pauses nobody",
                  code == 400 and "limiting sign-ins for a few minutes" in body and "try again shortly" in body
                  and "paused" not in body
                  and hosted._pause_left() == 0 and len(EGRESS) == hosted.SIGNIN_TRIES, f"status {code}")

            EGRESS.clear()
            code, body = await anyio_run(signin, WRONG_PASSWORD_EMAIL)
            check("a wrong password is not retried", code == 400 and len(EGRESS) == 1, str(len(EGRESS)))
            check("a wrong password links Garmin's reset",
                  "Reset it here" in body and hosted.GARMIN_RESET_URL in body)

            # Dec 11: after one wrong password, a refusal is not Garmin's lock.
            # It was read as one (no retry, "wait 30 minutes"), and in a week
            # none of those pages was a real lock while most people got in
            # minutes later. It is retried like anyone's, and if every address
            # is refused the page says Garmin turned the attempt away.
            LOCKED_TRIES.clear()
            hosted._ATTEMPTS.clear()
            sent_before = len(SENT)
            code, body = await anyio_run(signin, LOCKED_EMAIL)
            code, body = await anyio_run(signin, LOCKED_EMAIL)
            time.sleep(0.3)
            failed = [e["properties"] for e in SENT[sent_before:] if e["event"] == "sign_in_failed"]
            reasons = [f.get("reason") for f in failed]
            check("a refusal after one wrong password is retried from each address allowed",
                  len(LOCKED_TRIES) == 1 + hosted.SIGNIN_TRIES and len(set(LOCKED_TRIES[1:])) == hosted.SIGNIN_TRIES
                  and hosted._pause_left() == 0, str(len(LOCKED_TRIES)))
            check("refused on every address after one wrong password, the page says turned away, not locked",
                  code == 400 and "Garmin turned this attempt away before checking your password." in body
                  and "Try again in a minute." in body and "locked" not in body.lower()
                  and "30 minutes" not in body and 'class=button href="/connect"' in body
                  and "data-placement=turned_away data-failures=1" in body and hosted.GARMIN_RESET_URL in body,
                  f"status {code}")
            check("it keeps its own reason, with wrong_before, the count, and no retry held back",
                  reasons == ["bad_credentials", "blocked_by_garmin"]
                  and failed[-1].get("wrong_before") is True and failed[-1].get("wrong_count") == 1
                  and failed[-1].get("retry_suppressed") is False
                  and failed[-1].get("category") == "garmin_rate_limited", str(failed[-1:]))
            hosted._WRONG_PASSWORD.clear()

            # A wrong password, then the first address refused and the next
            # one fine: the person gets in, with no lock page on the way.
            CALLS.clear()
            hosted._ATTEMPTS.clear()
            EGRESS.clear()
            sent_before = len(SENT)
            code, body = await anyio_run(post, "/connect", {"email": WRONG_THEN_REFUSED_EMAIL, "password": TYPED_PASSWORD})
            check("the first try is a wrong password", code == 400 and "didn&rsquo;t work" in body, f"status {code}")
            code, body = await anyio_run(post, "/connect", {"email": WRONG_THEN_REFUSED_EMAIL, "password": TYPED_PASSWORD})
            time.sleep(0.3)
            tried = [via for e, via in EGRESS if e == WRONG_THEN_REFUSED_EMAIL]
            names = [e["event"] for e in SENT[sent_before:]]
            check("after a wrong password, a refused address is retried from a fresh one and the sign-in succeeds",
                  code == 200 and "/mcp" in body and len(tried) == 3 and tried[1] != tried[2]
                  and CALLS[WRONG_THEN_REFUSED_EMAIL] == 3 and "sign_in_retried" in names
                  and names.count("sign_in_failed") == 1 and "sign_in_succeeded" in names,
                  f"status {code} {len(tried)} {names}")
            check("and shows no lock on the way", "locked" not in body.lower() and "30 minutes" not in body)
            hosted._WRONG_PASSWORD.clear()

            # Three wrong passwords, then a refusal: Garmin's lock is likely,
            # so the lock page stays and no other address is tried.
            CALLS.clear()
            hosted._ATTEMPTS.clear()
            EGRESS.clear()
            sent_before = len(SENT)
            for _ in range(4):
                code, body = await anyio_run(post, "/connect", {"email": THREE_WRONG_EMAIL, "password": TYPED_PASSWORD})
            time.sleep(0.3)
            failed = [e["properties"] for e in SENT[sent_before:] if e["event"] == "sign_in_failed"]
            check("a refusal after three wrong passwords still shows the lock page, without retrying",
                  code == 400 and "temporarily locked sign-ins to your account" in body
                  and "data-placement=locked" in body and CALLS[THREE_WRONG_EMAIL] == 4
                  and hosted._pause_left() == 0, f"status {code} {CALLS}")
            check("and is reported as account_paused, with the count and the retry held back",
                  [f.get("reason") for f in failed] == ["bad_credentials"] * 3 + ["account_paused"]
                  and failed[-1].get("wrong_count") == 3 and failed[-1].get("retry_suppressed") is True
                  and failed[-1].get("wrong_before") is True, str(failed[-1:]))
            hosted._WRONG_PASSWORD.clear()

            # Garmin's own lock answer is the lock, through the proxy too.
            hosted._ATTEMPTS.clear()
            EGRESS.clear()
            code, body = await anyio_run(signin, LOCKED_TITLE_EMAIL)
            check("a real lock from the library shows the lock page, and is not retried",
                  code == 400 and "temporarily locked sign-ins to your account" in body and len(EGRESS) == 1,
                  f"status {code} {len(EGRESS)}")
            hosted._WRONG_PASSWORD.clear()

            # earlier_refusals: one sign-in turned away, the next one in.
            CALLS.clear()
            hosted._ATTEMPTS.clear()
            sent_before = len(SENT)
            budget = hosted.SIGNIN_BUDGET
            hosted.SIGNIN_BUDGET = 0
            try:
                code, body = await anyio_run(post, "/connect", {"email": REFUSED_THEN_OK_EMAIL, "password": TYPED_PASSWORD})
            finally:
                hosted.SIGNIN_BUDGET = budget
            code, body = await anyio_run(post, "/connect", {"email": REFUSED_THEN_OK_EMAIL, "password": TYPED_PASSWORD})
            time.sleep(0.3)
            ok = [e["properties"] for e in SENT[sent_before:] if e["event"] == "sign_in_succeeded"]
            check("sign_in_succeeded counts the earlier sign-ins Garmin turned away",
                  code == 200 and ok and ok[-1].get("earlier_refusals") == 1 and ok[-1].get("earlier_failures") == 1,
                  str(ok[-1:]))

            # Nothing typed, and no message text, in any event sent.
            sent = json.dumps(SENT)
            check("no event carries the typed password, a full address that failed, or Garmin's message",
                  TYPED_PASSWORD not in sent and "Forbidden for url" not in sent and "Possible causes" not in sent
                  and not any(addr in json.dumps(e) for e in SENT if e["event"] != "$identify"
                              for addr in (WRONG_THEN_REFUSED_EMAIL, THREE_WRONG_EMAIL, LOCKED_EMAIL)),
                  "leak")
            from garmin_mcp import i18n as _i18n
            check("the turned-away copy has Korean",
                  all(k in _i18n.KO for k in ("Garmin turned this attempt away before checking your password.",
                                              "Try again in a minute.")))
            hosted._ATTEMPTS.clear()

            hosted._WRONG_PASSWORD.clear()
            code, body = await anyio_run(signin, BLOCKED_EMAIL)
            check("without a recent wrong password, a refusal still reads as a refusal",
                  "turned this sign-in away" in body)
            hosted._ATTEMPTS.clear()

            # The code step must leave from the address that started the sign-in.
            hosted._PENDING.clear()
            EGRESS.clear()
            code, body = await anyio_run(signin, MFA_EMAIL)
            pending_id = re.search(r'name=pending value="([^"]+)"', body).group(1)
            code, body = await anyio_run(post, "/mfa", {"pending": pending_id, "code": "123456"})
            check("the code step goes out from the same proxy address as the sign-in",
                  code == 200 and len(EGRESS) == 2 and EGRESS[0][1] == EGRESS[1][1]
                  and "geo.example.net" in EGRESS[1][1], f"status {code} {EGRESS}")

            os.environ["GARMIN_MCP_LOGIN_PROXY"] = proxy_user + "@broken-proxy.example.net:12321"
            hosted._ATTEMPTS.clear()
            EGRESS.clear()
            code, body = await anyio_run(signin, "someone@example.com")
            check("a proxy that is down gets a second address, then connects directly",
                  code == 200 and "/mcp" in body and len(EGRESS) == 3
                  and "broken-proxy" in EGRESS[0][1] and "broken-proxy" in EGRESS[1][1]
                  and EGRESS[0][1] != EGRESS[1][1] and EGRESS[-1][1] == "",
                  f"status {code} {EGRESS}")

            # One home connection in the pool being offline is normal: the
            # next address is tried, and the server's own address stays unused.
            os.environ["GARMIN_MCP_LOGIN_PROXY"] = proxy_user + "@geo.example.net:12321"
            real_try_proxy = hosted.login_proxy
            handed = iter([proxy_user.replace("AAAAAAAA", "dead0001") + "@broken-proxy.example.net:12321"])
            hosted.login_proxy = lambda: next(handed, None) or real_try_proxy()
            try:
                EGRESS.clear()
                code, body = await anyio_run(signin, "someone@example.com")
            finally:
                hosted.login_proxy = real_try_proxy
            check("one address that doesn't answer is replaced by another, not by going direct",
                  code == 200 and len(EGRESS) == 2 and "geo.example.net" in EGRESS[1][1],
                  f"status {code} {EGRESS}")
            check("a proxy failure is told apart from Garmin refusing",
                  hosted._failure_reason(GarminConnectConnectionError(
                      "Caused by ProxyError('Unable to connect to proxy', "
                      "OSError('Tunnel connection failed: 403 Forbidden'))")) == "proxy_failed"
                  and hosted._failure_reason(GarminConnectConnectionError(
                      "curl: (56) CONNECT tunnel failed, response 407")) == "proxy_failed")

            # Sign-ins run side by side, each through its own address, and
            # nothing else the server opens meanwhile goes through either.
            os.environ["GARMIN_MCP_LOGIN_PROXY"] = proxy_user + "@geo.example.net:12321"
            hosted._ATTEMPTS.clear()
            EGRESS.clear()
            import concurrent.futures as _cf
            began = time.monotonic()
            with _cf.ThreadPoolExecutor(2) as pool:
                both = [pool.submit(signin, e) for e in (SLOW_EMAIL, SLOW_EMAIL_2)]
                time.sleep(0.5)
                meanwhile = seen_proxy()
                results = [f.result() for f in both]
            took = time.monotonic() - began
            seen = dict(EGRESS)
            check("two sign-ins at once run side by side, not one after the other",
                  all(c == 200 for c, _ in results) and took < 2.8, f"{took:.1f}s")
            check("each of two sign-ins at once goes out from its own address",
                  len(seen) == 2 and all("geo.example.net" in v for v in seen.values())
                  and seen[SLOW_EMAIL] != seen[SLOW_EMAIL_2], str(seen))
            check("a connection opened elsewhere during sign-ins goes direct", meanwhile == "")

            # Once Garmin's sign-in server refuses an address, the attempt
            # stops using it: no more requests, no deliberate waits. James's
            # first sign-in spent 71 seconds on one refused address.
            import garminconnect.client as gcc
            with hosted.login_egress(proxy_user + "@geo.example.net:12321"):
                hosted._note_refusal("https://sso.garmin.com/sso/signin", 403)
                began = time.monotonic()
                gcc.time.sleep(5)
                slept = time.monotonic() - began
                try:
                    gcc.requests.Session().get("http://127.0.0.1:9/never")
                    stopped = False
                except hosted._Refused as exc:
                    stopped = hosted._failure_reason(exc) == "blocked_by_garmin"
            check("a refused address skips the library's waits", slept < 0.5, f"{slept:.2f}s")
            check("a refused address makes no more requests, and reads as a refusal", stopped)
            with hosted.login_egress(proxy_user + "@geo.example.net:12321"):
                fresh = getattr(hosted._EGRESS, "refused", None) is None
                hosted._note_refusal("https://connectapi.garmin.com/x", 403)
                other_host = getattr(hosted._EGRESS, "refused", None) is None
            with hosted.login_egress(""):
                hosted._note_refusal("https://sso.garmin.com/x", 429)
                direct = getattr(hosted._EGRESS, "refused", None) is None
            check("each attempt starts fresh, and only the sign-in server or a proxy counts",
                  fresh and other_host and direct and getattr(hosted._EGRESS, "refused", None) is None)
            # The mobile sign-in is limited by Garmin per app, not per address,
            # and the library falls through to the web sign-in after it. Treating
            # its 429 as a refusal stopped every sign-in on Oct 12 and 13.
            with hosted.login_egress(proxy_user + "@geo.example.net:12321"):
                hosted._note_refusal("https://sso.garmin.com/mobile/api/login", 429)
                hosted._note_refusal("https://sso.garmin.com/mobile/api/login", 403)
                mobile_ok = getattr(hosted._EGRESS, "refused", None) is None
                try:
                    hosted._check_refused()
                except hosted._Refused:
                    mobile_ok = False
                hosted._note_refusal("https://sso.garmin.com/portal/api/login", 429)
                portal_counts = getattr(hosted._EGRESS, "refused", None) == 429
            check("a mobile sign-in limit lets the library go on to the web sign-in", mobile_ok)
            check("a refusal from the web sign-in still counts", portal_counts)
            # The web sign-in can also say 429 inside a 200 answer. The library
            # treats that as a refusal only after a 10 to 20 second wait per
            # method and browser, which is how a refused sign-in took a minute.
            class Answer:
                def __init__(self, text: str) -> None:
                    self.text = text

            limited = Answer(json.dumps({"error": {"status-code": "429"}}))
            with hosted.login_egress(proxy_user + "@geo.example.net:12321"):
                hosted._note_refusal("https://sso.garmin.com/mobile/api/login", 200, limited)
                mobile_body_ok = getattr(hosted._EGRESS, "refused", None) is None
                hosted._note_refusal("https://sso.garmin.com/portal/api/login", 200,
                                     Answer(json.dumps({"responseStatus": {"type": "INVALID_USERNAME_PASSWORD"},
                                                        "error": {"status-code": "401"}})))
                hosted._note_refusal("https://sso.garmin.com/portal/api/login", 200,
                                     Answer(json.dumps({"responseStatus": {"type": "MFA_REQUIRED"}})))
                hosted._note_refusal("https://sso.garmin.com/sso/signin", 200, Answer("<html>"))
                wrong_password_ok = getattr(hosted._EGRESS, "refused", None) is None
                hosted._note_refusal("https://sso.garmin.com/portal/api/login", 200, limited)
                body_counts = getattr(hosted._EGRESS, "refused", None) == 429
            check("a 429 inside the web sign-in's answer counts as a refusal",
                  body_counts and mobile_body_ok)
            check("a wrong password, a code request or the widget's own page is not a refusal",
                  wrong_password_ok)
            # A CAPTCHA demand or a challenge page where the portal's JSON
            # should be turns the address away too: one cost 44 seconds.
            challenged = []
            for body in (json.dumps({"responseStatus": {"type": "CAPTCHA_REQUIRED"}}), "<html>Just a moment</html>"):
                with hosted.login_egress(proxy_user + "@geo.example.net:12321"):
                    hosted._note_refusal("https://sso.garmin.com/portal/api/login", 200, Answer(body))
                    challenged.append(getattr(hosted._EGRESS, "refused", None))
            check("a CAPTCHA demand or a challenge page from the portal is a refusal",
                  challenged == [403, 403], str(challenged))
            # Garmin answers a wrong password with a 401, so the status alone
            # says nothing: a CAPTCHA demand with a 400 still counts, and the
            # wrong password still doesn't.
            with hosted.login_egress(proxy_user + "@geo.example.net:12321"):
                hosted._note_refusal("https://sso.garmin.com/portal/api/login", 401,
                                     Answer(json.dumps({"responseStatus": {"type": "INVALID_USERNAME_PASSWORD"}})))
                wrong_401_ok = getattr(hosted._EGRESS, "refused", None) is None
                hosted._note_refusal("https://sso.garmin.com/portal/api/login", 400,
                                     Answer(json.dumps({"responseStatus": {"type": "CAPTCHA_REQUIRED"}})))
                captcha_400 = getattr(hosted._EGRESS, "refused", None) == 403
            check("the portal's answer counts whatever its HTTP status",
                  wrong_401_ok and captcha_400, f"{wrong_401_ok} {captcha_400}")
            answers = [hosted._portal_answer(Answer(b)) for b in (
                json.dumps({"responseStatus": {"type": "CAPTCHA_REQUIRED"}}), "<html>",
                json.dumps({"responseStatus": {"type": "secret@example.com"}}), json.dumps([1]))]
            check("the portal's answer is read as Garmin's own code and nothing else",
                  answers == ["CAPTCHA_REQUIRED", "not_json", "unknown", "not_json"], str(answers))
            # Each attempt keeps a trace: how each sign-in method ended and how
            # long it took, and how long the library waited on purpose.
            class Methods:
                def _widget_web_login(self, email: str, password: str) -> None:
                    raise sys.modules["garminconnect"].GarminConnectTooManyRequestsError("Widget 429 secret@example.com")

                def _portal_web_login_cffi(self, email: str, password: str) -> None:
                    gcc.time.sleep(0.05)

                def _do_portal_web_login(self, sess: object, email: str, password: str) -> None:
                    hosted._note_refusal("https://sso.garmin.com/portal/api/login", 200,
                                         Answer(json.dumps({"responseStatus": {"type": "CAPTCHA_REQUIRED"}})))
                    raise sys.modules["garminconnect"].GarminConnectConnectionError("Portal login: CAPTCHA required")

            hosted._trace_methods(Methods)
            hosted._trace_methods(Methods)
            with hosted.login_egress(proxy_user + "@geo.example.net:12321") as trace:
                try:
                    Methods()._widget_web_login("secret@example.com", "pw")
                except Exception:
                    pass
                Methods()._portal_web_login_cffi("secret@example.com", "pw")
                try:
                    Methods()._do_portal_web_login(None, "secret@example.com", "pw")
                except Exception:
                    pass
            outcomes = [step.rsplit(":", 1)[0] for step in trace["steps"]]
            traced = hosted._traced([trace])
            check("each attempt's trace says how each method ended, once each",
                  outcomes == ["widget:429", "portal:ok", "portal_try:other/CAPTCHA_REQUIRED@200"], str(trace))
            # What the widget showed, by fixed words: only Garmin's own sign-in page counts.
            shown = [hosted._widget_answer(Exception(m)) for m in (
                "Widget login: unexpected title 'GARMIN Authentication Application'",
                "Widget login: unexpected title 'Just a moment secret@example.com'",
                "Widget login: missing CSRF token", "Widget signin POST returned 429")]
            check("only Garmin's own form coming back is read as the form again",
                  shown == ["form_again", "other_page", "", ""], str(shown))

            class Widget:
                def _widget_web_login(self, email: str, password: str) -> None:
                    raise sys.modules["garminconnect"].GarminConnectConnectionError(
                        "Widget login: unexpected title 'GARMIN Authentication Application'")

            hosted._trace_methods(Widget)
            with hosted.login_egress(proxy_user + "@geo.example.net:12321") as seen:
                try:
                    Widget()._widget_web_login("a", "b")
                except Exception:
                    pass
            refused_exc = Exception("exhausted: _Refused: Garmin refused this sign-in address (HTTP 403)")
            check("the trace carries it, and it only changes the meaning of a refusal",
                  seen.get("form_again") is True and seen["steps"][0].startswith("widget:other/form_again:")
                  and hosted._attempt_reason(refused_exc, seen) == "not_accepted"
                  and hosted._attempt_reason(refused_exc, {"steps": []}) == "blocked_by_garmin"
                  and hosted._attempt_reason(Exception("timed out"), seen) == "timeout", str(seen))
            check("the trace counts the library's waits, and carries nothing typed",
                  0.04 <= trace["waited"] < 0.5 and traced["waited_s"] == [round(trace["waited"], 1)]
                  and "secret" not in json.dumps(traced), str(traced))
            # The same through both libraries garminconnect connects with: a
            # local stand-in proxy answers 429 for the mobile sign-in and 200
            # for the web one. The mobile 429 must not stop the next method;
            # stopping there kept everyone out on Oct 12 and 13. This fails on
            # the code that caused that outage.
            from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
            reached: list[str] = []

            class StandIn(BaseHTTPRequestHandler):
                def _answer(self) -> None:
                    reached.append(self.path)
                    self.send_response(429 if "/mobile/" in self.path else 200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()

                do_GET = do_POST = _answer

                def log_message(self, *args: object) -> None:
                    pass

            stand_in = ThreadingHTTPServer(("127.0.0.1", 0), StandIn)
            threading.Thread(target=stand_in.serve_forever, daemon=True).start()
            try:
                with hosted.login_egress(f"http://127.0.0.1:{stand_in.server_port}"):
                    codes = [
                        gcc.requests.Session().post("http://sso.garmin.com/mobile/api/login").status_code,
                        gcc.requests.Session().get("http://sso.garmin.com/portal/sso/en-US/sign-in").status_code,
                    ]
                    cffi = gcc.cffi_requests.Session()
                    try:
                        codes += [
                            cffi.post("http://sso.garmin.com/mobile/api/login").status_code,
                            cffi.get("http://sso.garmin.com/sso/embed").status_code,
                        ]
                    finally:
                        cffi.close()
            finally:
                stand_in.shutdown()
            check("a mobile sign-in 429 never stops the next method, in either library",
                  codes == [429, 200, 429, 200] and len(reached) == 4
                  and all(p.startswith("http://sso.garmin.com/") for p in reached),
                  f"{codes} {reached}")
            began = time.monotonic()
            gcc.time.sleep(0.2)
            check("outside a refused attempt the library still waits as written",
                  time.monotonic() - began >= 0.19)
        finally:
            os.environ.pop("GARMIN_MCP_LOGIN_PROXY", None)
            hosted._paused_until = 0.0
        check("no sign-in ever touches the process's proxy settings",
              {k: os.environ.get(k) for k in proxy_keys} == ambient)

        # And repeated attempts from one address get throttled.
        hosted._ATTEMPTS.clear()
        codes = [(await anyio_run(signin, "spray@example.com"))[0] for _ in range(12)]
        check("repeated sign-in attempts are throttled", 429 in codes, str(codes[-3:]))

        # ---- what the server told PostHog, and what it kept to itself -------
        # Events go out on a thread, so give the last of them a moment to land.
        time.sleep(0.3)
        by_name: dict[str, list[dict]] = {}
        for sent in SENT:
            by_name.setdefault(sent["event"], []).append(sent)
        connected = by_name.get("connector_connected", [])
        first_calls = by_name.get("first_tool_call", [])
        failed = by_name.get("sign_in_failed", [])
        check("a completed sign-in is reported", len(connected) >= 1, str(len(connected)))
        check("a completed sign-in says how, and whether it was a repeat",
              all(e["properties"].get("via") in ("url", "oauth")
                  and isinstance(e["properties"].get("mfa"), bool)
                  and isinstance(e["properties"].get("returning"), bool)
                  for e in connected),
              str([e["properties"] for e in connected][:2]))
        check("the first request on a connection is reported once per person",
              len(first_calls) == 2, str(len(first_calls)))
        used = by_name.get("connector_used", [])
        check("each person's use is reported once a day, however many requests",
              len(used) == 2 and len({e["distinct_id"] for e in used}) == 2, str(len(used)))
        check("daily use carries the day and who, under the same id as first use",
              all(e["properties"].get("day") and e["properties"].get("account") for e in used)
              and {e["distinct_id"] for e in used} == {e["distinct_id"] for e in first_calls},
              str([e["properties"] for e in used][:2]))
        check("first-use ids differ per person and match nobody's token",
              len({e["distinct_id"] for e in first_calls}) == 2
              and not ({alice, bob} & {e["distinct_id"] for e in first_calls}))
        # The same address signing in repeatedly is one person, however many
        # tokens that minted; different addresses are different people.
        ids_by_account: dict[str, set[str]] = {}
        for e in connected:
            ids_by_account.setdefault(e["properties"]["account"], set()).add(e["distinct_id"])
        check("repeat sign-ins keep one id per account",
              ids_by_account and all(len(ids) == 1 for ids in ids_by_account.values())
              and len({next(iter(v)) for v in ids_by_account.values()}) == len(ids_by_account),
              str({k: len(v) for k, v in ids_by_account.items()}))
        reasons = {e["properties"].get("reason") for e in failed}
        check("failed sign-ins carry the right one-word reason",
              {"throttled", "bad_credentials", "rate_limited", "blocked_by_garmin", "paused"} <= reasons
              and reasons <= {"throttled", "blocked_by_garmin", "rate_limited",
                              "not_accepted", "bad_credentials", "other", "mfa_rejected", "paused",
                              "account_paused", "account_locked", "mfa_expired",
                              "password_change_required"},
              str(reasons))
        # A code step that has closed has no address left to name.
        named = [e for e in failed if e["properties"].get("reason") != "mfa_expired"]
        check("failed sign-ins carry the masked address that was tried",
              all(e["properties"].get("account", "").count("*") >= 1 for e in named),
              str([e["properties"].get("account") for e in failed][:4]))
        later_fail = [e for e in failed if e["properties"].get("reason") == "paused"]
        later_ok = [e for e in connected if e["properties"].get("account", "").startswith("l")
                    and e["properties"]["account"].endswith("@example.com")]
        check("a failure and a later success by the same person share one id",
              later_fail and later_ok and later_fail[0]["distinct_id"] == later_ok[-1]["distinct_id"]
              and later_fail[0]["distinct_id"] != "anonymous",
              f"{[e['distinct_id'][:8] for e in later_fail]} {[e['distinct_id'][:8] for e in later_ok]}")
        # Nov 14: only the masked address travels, never the full one; no
        # token, password or blob ever does. Every address the suite signs in
        # with is listed so a regression on any path shows.
        full_addresses = ("someone@example.com", "friend@example.com",
                          "spray@example.com", "gatecrasher@example.com", MFA_EMAIL,
                          "later@example.com", WRONG_PASSWORD_EMAIL, RATE_LIMITED_EMAIL,
                          BLOCKED_EMAIL, REFUSED_ONCE_EMAIL, SLOW_EMAIL_2)
        check("a sign-in and a failure each name who, masked only",
              all("email" not in e["properties"] and e["properties"].get("account", "").count("*") >= 1
                  for e in connected + named),
              str([e["properties"].get("account") for e in connected + named][:4]))
        started = by_name.get("sign_in_started", [])
        succeeded = by_name.get("sign_in_succeeded", [])
        check("every press of Connect is a sign_in_started, and every success a sign_in_succeeded",
              len(started) >= len(succeeded) >= 1 and len(succeeded) >= len(connected), f"{len(started)} {len(succeeded)}")
        check("sign_in_succeeded says how long getting in took, from the first try",
              all(isinstance(e["properties"].get("time_to_success_seconds"), float) for e in succeeded),
              str([e["properties"] for e in succeeded][:2]))
        check("sign-in events carry nobody's address", not any(
            "email" in e["properties"] or "account" in e["properties"] for e in started + succeeded))
        check("a connection says whether this Garmin account was connected before",
              all(e["properties"].get("reconnect") is e["properties"].get("returning") for e in connected)
              and any(e["properties"].get("reconnect") for e in connected)
              and any(not e["properties"].get("reconnect") for e in connected))
        check("a first use names who by the masked address only, even where the email was kept",
              all("email" not in e["properties"] and e["properties"].get("account", "").count("*") >= 1
                  for e in first_calls), str([e["properties"] for e in first_calls]))
        # Nov 14: the full address goes on the person, by one $identify after
        # a successful connection, and on no event at all.
        events_only = [e for e in SENT if e["event"] != "$identify"]
        without_email = blob = json.dumps(events_only)
        check("no full address reaches any event, in any field",
              not any(addr in blob for addr in full_addresses + ("alice@example.com", "idle@example.com"))
              and not any("email" in e["properties"] for e in events_only), str(
                  [a for a in full_addresses if a in blob]))
        identified = [e for e in SENT if e["event"] == "$identify"]
        set_emails = {e["properties"].get("$set", {}).get("email") for e in identified} - {None}
        check("the account email goes on the person once a connection succeeds",
              "someone@example.com" in set_emails and MFA_EMAIL in set_emails, str(sorted(set_emails)))
        check("a failed sign-in never puts its address on anyone",
              not ({WRONG_PASSWORD_EMAIL, LOCKED_TITLE_EMAIL, RATE_LIMITED_EMAIL, BLOCKED_EMAIL} & set_emails),
              str(sorted(set_emails)))
        by_person: dict[str, set] = {}
        for e in identified:
            if e["properties"].get("$set"):
                by_person.setdefault(e["properties"]["$set"]["email"], set()).add(e["distinct_id"])
        connected_ids = {e["distinct_id"] for e in connected}
        check("the profile carrying the email is the same id the person's events use",
              all(ids <= connected_ids for ids in by_person.values()), str(len(by_person)))
        check("no token, password or Garmin session ever reaches analytics",
              alice not in blob and bob not in blob
              and SECRET not in blob and "their-own-password" not in blob
              and "hunter2" not in blob and "-token" not in without_email
              and "secret_country" not in blob and "geo.example.net" not in blob)
        retried = by_name.get("sign_in_retried", [])
        check("sign-ins report how many attempts they took and how long",
              any(e["properties"].get("attempts") == 2 for e in connected)
              and any(e["properties"].get("attempts") == hosted.SIGNIN_TRIES for e in failed)
              and all(isinstance(e["properties"].get("seconds"), float)
                      for e in connected + failed if "attempts" in e["properties"]),
              str([(e["properties"].get("attempts"), e["properties"].get("seconds"))
                   for e in connected][-4:]))
        check("a retried sign-in is reported with why and how",
              {(e["properties"].get("reason"), e["properties"].get("then")) for e in retried}
              >= {("blocked_by_garmin", "new_address"), ("proxy_failed", "new_address"),
                  ("proxy_failed", "direct")},
              str([e["properties"].get("reason") for e in retried]))

        # Kept on the server too, so whoever runs it can get in touch, but
        # encrypted like the token: the database file never holds it in clear.
        later_token = next((t for t in store.tokens_for(store.email_fingerprint("later@example.com"))), None)
        check("the email is kept with the connection and can be read back",
              later_token and store.email_for(later_token) == "later@example.com")
        raw = b"".join(p.read_bytes() for p in DB.parent.glob(DB.name + "*"))
        check("the database never holds an email in clear",
              not any(addr.encode() in raw for addr in full_addresses + ("alice@example.com",)))
        # The one exception (Nov 14): $identify, joining a daash.run visit to
        # the person, which needs a profile and sets nothing on it.
        check("analytics build person profiles only through $identify, which sets the email and nothing else",
              all(e["properties"].get("$process_person_profile") is False for e in SENT if e["event"] != "$identify")
              and all(set(e["properties"]) <= {"$anon_distinct_id", "$set", "$process_person_profile", "$lib"}
                      and set(e["properties"].get("$set", {})) <= {"email"}
                      for e in SENT if e["event"] == "$identify"))
        check("analytics stay silent without a key",
              analytics.enabled() and (lambda: (
                  setattr(analytics, "KEY", ""), analytics.capture("x", None, {}),
                  setattr(analytics, "KEY", "phc_test_key"), True))()[-1]
              and not any(e["event"] == "x" for e in SENT))

        # -- connect once means it stays connected ------------------------
        # garminconnect renews its token in place mid-session; the renewed one
        # must reach the store, or a restart resumes from a retired token.
        saved: list[str] = []
        renewing = GarminSession(
            tokenstore=json.dumps({"di_token": "renew-token"}), on_refresh=saved.append,
        )
        renewing.run(lambda c: c.get_user_profile())
        after_login = len(saved)
        renewing.run(lambda c: c.get_user_profile())
        check("an unchanged token is not saved again", len(saved) == after_login, str(len(saved)))
        renewing._client._marker = "renewed-token"
        renewing.run(lambda c: c.get_user_profile())
        check("a token renewed mid-session is saved",
              bool(saved) and "renewed-token" in saved[-1], str(saved[-1:]))

        # Someone away for weeks keeps their Garmin session: the keep-alive
        # renews it without counting them as having used the connector.
        idle = store.save_user(
            "i***@example.com", json.dumps({"di_token": "idle-token"}),
            email_hash=store.email_fingerprint("idle@example.com"), email="idle@example.com",
        )
        month_ago = int(time.time()) - 30 * 86400
        with __import__("sqlite3").connect(DB) as conn:
            conn.execute("UPDATE users SET created_at = ?, last_seen_at = ? WHERE user_token = ?",
                         (month_ago, month_ago, idle))
        due = store.idle_users(hosted.KEEP_ALIVE_AFTER)
        check("an idle connection is due a keep-alive", idle in due, str(len(due)))
        check("a connection in use is not", alice not in due)
        counts = await anyio_run(lambda: hosted.keep_alive_once(spacing=0))
        check("the keep-alive renews idle sessions", counts["renewed"] >= 1 and counts["lapsed"] == 0, str(counts))
        with __import__("sqlite3").connect(DB) as conn:
            seen, kept = conn.execute(
                "SELECT last_seen_at, kept_alive_at FROM users WHERE user_token = ?", (idle,)
            ).fetchone()
        check("a keep-alive does not count as use", seen == month_ago, str(seen))
        check("a keep-alive is recorded", kept is not None and kept > month_ago)
        check("a kept-alive connection is not due again for a week",
              idle not in store.idle_users(hosted.KEEP_ALIVE_AFTER))

        # When Garmin refuses, say so: that person will need to sign in again.
        with __import__("sqlite3").connect(DB) as conn:
            conn.execute("UPDATE users SET kept_alive_at = 0 WHERE user_token = ?", (idle,))
        real_session = hosted.GarminSession

        class Refused(real_session):
            def run(self, fn):
                raise GarminConnectAuthenticationError("401")

        hosted.GarminSession = Refused
        try:
            before = len(SENT)
            counts = await anyio_run(lambda: hosted.keep_alive_once(spacing=0))
        finally:
            hosted.GarminSession = real_session
        lapsed = [e for e in SENT[before:] if e["event"] == "garmin_session_lapsed"]
        check("a lapsed Garmin session is counted", counts["lapsed"] >= 1, str(counts))
        check("a lapsed Garmin session is reported with who it was, masked",
              any(e["properties"].get("account") == hosted.mask_email("idle@example.com") for e in lapsed)
              and "idle@example.com" not in json.dumps(lapsed), str(lapsed)[:200])
        check("a lapsed session is kept, not deleted", store.get_user(idle) is not None)

        # In use, a session Garmin refuses says how to fix it from the phone,
        # not "sign in again in a terminal".
        def refusing_client(*, prompt_mfa, email=None, password=None):
            class Dead(FakeGarmin):
                def login(self, tokenstore=None):
                    raise GarminConnectAuthenticationError("401 Unauthorized")
            return Dead()

        real_build = session_mod.build_client
        session_mod.build_client = refusing_client
        hosted._SESSIONS.pop(idle, None)
        hosted._LAPSE_REPORTED.clear()
        before = len(SENT)
        try:
            message = ""
            try:
                hosted.session_for(idle).run(lambda c: c.get_user_profile())
            except Exception as exc:  # noqa: BLE001
                message = str(exc)
            # A second call the same day must not report again.
            with contextlib.suppress(Exception):
                hosted.session_for(idle).run(lambda c: c.get_user_profile())
        finally:
            session_mod.build_client = real_build
            hosted._SESSIONS.pop(idle, None)
        check("a refused session explains how to reconnect",
              "Connect" in message and "terminal" not in message, message[:120])
        in_use = [e for e in SENT[before:] if e["event"] == "garmin_session_lapsed"]
        check("a session refused in use is reported once",
              len(in_use) == 1 and in_use[0]["properties"].get("source") == "in_use", str(len(in_use)))

        # What's new: said once per person, on a good answer, and counted.
        news_user = store.save_user(
            "n***@example.com", json.dumps({"di_token": "news-token"}),
            email_hash=store.email_fingerprint("news@example.com"), email="news@example.com",
        )
        hosted._TOOL_REPORTED.clear()
        before = len(SENT)
        first_answer = await call(news_user, "get_connection_status")
        second_answer = await call(news_user, "get_connection_status")
        await call(news_user, "get_daily_summary", {"date": "2026-09-22"})
        await asyncio.sleep(0.3)  # events go out on their own threads
        events = SENT[before:]
        check("the what's-new note rides along with the first answer",
              hosted.NEWS in str(first_answer.get("whats_new")), str(first_answer)[:120])
        check("and is not said twice", "whats_new" not in second_answer)
        check("the permission tip waits for an answer without the what's-new note",
              "tip" not in first_answer and hosted.PERMISSION_TIP in str(second_answer.get("tip")),
              str(second_answer)[:120])
        third_answer = await call(news_user, "get_connection_status")
        check("and the tip is said once", "tip" not in third_answer)
        shown = [e for e in events if e["event"] == "whats_new_shown"]
        check("showing it is counted once, with who it was",
              len(shown) == 1 and shown[0]["properties"].get("account") == hosted.mask_email("news@example.com")
              and "email" not in shown[0]["properties"]
              and shown[0]["properties"].get("version") == hosted.NEWS_VERSION, str(shown)[:200])
        used = [e["properties"]["tool"] for e in events if e["event"] == "tool_used"]
        check("each tool is counted once a day, not once a call",
              sorted(used) == ["get_connection_status", "get_daily_summary"], str(used))
        timed = [e["properties"] for e in events if e["event"] == "tool_used"]
        check("each tool count says how long the tool took, and whether it was the first since a start",
              timed and all(isinstance(t.get("seconds"), float) and t["seconds"] >= 0
                            and isinstance(t.get("first_since_start"), bool) for t in timed)
              and [t["first_since_start"] for t in timed].count(True) == 1, str(timed))
        # The hour's timings go out once the hour is over, one row per tool,
        # with no one's id or address on them.
        hosted._TIMINGS.clear()
        hosted._TIMING_HOUR[0] = "2000-01-01T00"
        timing_hook = hooks.use(hosted._after_tool_for(news_user, store.get_user(news_user)))
        try:
            for took in (0.5, 1.5, 9.0):
                hooks.after_tool("get_plan", {"ok": 1}, took)
            hosted._TIMING_HOUR[0] = "2000-01-01T01"
            before = len(SENT)
            hooks.after_tool("get_readiness", {"ok": 1}, 0.2)
        finally:
            hooks.reset(timing_hook)
        for _ in range(40):
            rows = [e for e in SENT[before:] if e["event"] == "tool_timing"]
            if rows:
                break
            time.sleep(0.05)
        check("an hour's timings are sent once it is over, per tool, naming no one",
              len(rows) == 1 and rows[0]["properties"]["tool"] == "get_plan"
              and rows[0]["properties"]["calls"] == 3 and rows[0]["properties"]["median_s"] == 1.5
              and rows[0]["properties"]["max_s"] == 9.0 and rows[0]["distinct_id"] == "anonymous"
              and "@" not in json.dumps(rows[0]), str(rows))
        check("the next hour starts with only its own calls",
              list(hosted._TIMINGS) == ["get_readiness"], str(hosted._TIMINGS))
        # Nov 13: one person's chat calls are capped, so one chat reading a year
        # day by day can't get the server's Garmin access slowed for everyone.
        hosted._CALLS.clear()
        hosted._LIMIT_REPORTED.clear()
        ran = []

        async def _counted_tool():
            ran.append(1)
            return {"ok": 1}
        _counted_tool.__name__ = "get_shoes"
        capped = garmin_server.tool_errors(_counted_tool)
        capped_user = store.get_user(news_user)
        cap_hook = hooks.use(hosted._after_tool_for(news_user, capped_user),
                             hosted._before_tool_for(news_user, user=capped_user))
        before = len(SENT)
        try:
            answers = [await capped() for _ in range(hosted.CALL_LIMIT)]
            over = await capped()
            again = await capped()
        finally:
            hooks.reset(cap_hook)
        check("calls up to the cap go through", all(a == {"ok": 1} for a in answers) and len(ran) == hosted.CALL_LIMIT)
        check("the next one is turned away before reaching Garmin, saying why and for how long",
              len(ran) == hosted.CALL_LIMIT and isinstance(over, dict)
              and "pausing this account for about 10 minutes" in over.get("error", "")
              and "300 requests in 10 minutes" in over["error"] and again.get("error") == over["error"], str(over))
        for _ in range(40):
            reached = [e for e in SENT[before:] if e["event"] == "call_limit_reached"]
            called = [e for e in SENT[before:] if e["event"] == "tool_called"]
            if reached and len(called) >= hosted.CALL_LIMIT:
                break
            time.sleep(0.05)
        check("reaching the cap is reported once, and calls turned away aren't counted as calls",
              len(reached) == 1 and reached[0]["properties"]["calls"] == hosted.CALL_LIMIT
              and len(called) == hosted.CALL_LIMIT, f"{len(reached)} {len(called)}")
        later = time.monotonic() + hosted.CALL_WINDOW + 1
        hosted._within_call_limit(news_user, capped_user, now=later)
        check("once the window has moved on, calls go through again", len(hosted._CALLS[news_user]) == 1)
        hosted._CALLS.clear()
        hosted._LIMIT_REPORTED.clear()
        tips = [e for e in events if e["event"] == "permission_tip_shown"]
        check("showing the tip is counted once", len(tips) == 1, str(len(tips)))
        # Nov 6: a crew, offered once in a chat, to someone settled in and in no crew,
        # late in the week; after the tip and the news, never with them.
        import dataclasses as _dc
        from datetime import date as _cd
        settled = _dc.replace(store.get_user(news_user), created_at=int(time.time()) - 5 * 86400)
        fresh = _dc.replace(settled, created_at=int(time.time()) - 3600)
        from garmin_mcp import crews as _crews
        key = _crews.member_key(news_user, settled.email_hash)
        thursday, tuesday = _cd(2026, 11, 5), _cd(2026, 11, 3)
        check("a crew is offered late in the week to someone settled in and in no crew, not early in the week or to someone new",
              hosted._crew_offer_due(settled, key, thursday) and not hosted._crew_offer_due(settled, key, tuesday)
              and not hosted._crew_offer_due(fresh, key, thursday))
        weekdays, hosted.CREW_OFFER_WEEKDAYS = hosted.CREW_OFFER_WEEKDAYS, set(range(7))
        offer_hook = hooks.use(hosted._after_tool_for(news_user, settled))
        try:
            before = len(SENT)
            first = hooks.after_tool("get_plan", {"weeks": []}, 0.1)
            second = hooks.after_tool("get_plan", {"weeks": []}, 0.1)
            other = hooks.after_tool("get_readiness", {"ok": 1}, 0.1)
        finally:
            hooks.reset(offer_hook)
            hosted.CREW_OFFER_WEEKDAYS = weekdays
        time.sleep(0.3)
        check("the offer rides on a plan answer once, and is counted",
              first.get("crew_offer") == hosted.CREW_OFFER and "crew_offer" not in second and "crew_offer" not in other
              and [e["event"] for e in SENT[before:]].count("crew_offer_shown") == 1, str(first)[:200])
        # Dec 31: the pain rules reach a real client's instructions, for the person with the flag on and nobody else.
        async def told(user_token: str) -> str:
            async with streamable_http_client(f"{base}/u/{user_token}/mcp") as (r, w):
                async with ClientSession(r, w) as sess:
                    got = await sess.initialize()
                    return got.instructions or ""

        from garmin_mcp import niggles as _niggles
        real_enabled, real_keep = _niggles.enabled, _niggles.keep_running_on
        as_before = await told(alice)
        hers = store.get_user(alice).email_hash or alice
        _niggles.enabled, _niggles.keep_running_on = (lambda p: p == hers), (lambda p: p == hers)
        try:
            on, other_one = await told(alice), await told(news_user)
        finally:
            _niggles.enabled, _niggles.keep_running_on = real_enabled, real_keep
        check("injury tolerance on: the instructions have the floor and the levels, for that person alone",
              all(x in on for x in ("The safety floor", "2/10", "3/10", "4/10")) and "The safety floor" not in other_one
              and "The safety floor" not in as_before and "keep the plan conservative" in as_before, on[-300:])
        # A general question gets the plan card alone: reads sent at the same
        # time as get_plan answer with a note, and the same read asked again
        # answers in full.
        async with streamable_http_client(f"{base}/u/{alice}/mcp") as (r, w):
            async with ClientSession(r, w) as sess:
                await sess.initialize()

                async def ask(tool: str) -> dict:
                    result = await sess.call_tool(tool, {})
                    return getattr(result, "structuredContent", None) or json.loads(result.content[0].text)

                started = time.monotonic()
                plan_answer, ready_answer, fit_answer = await asyncio.gather(
                    ask("get_plan"), ask("get_readiness"), ask("get_fitness"))
                together = time.monotonic() - started
                check("reads sent with get_plan answer with a note, not their data",
                      ready_answer == {"for_the_assistant": hosted.WITH_PLAN_NOTE}
                      and fit_answer == {"for_the_assistant": hosted.WITH_PLAN_NOTE},
                      str(ready_answer)[:160])
                check("and get_plan still draws the card",
                      "error" not in plan_answer and "for_the_assistant" in plan_answer,
                      str(plan_answer)[:160])
                check("held reads wait no longer than the settle", together < 10, f"{together:.1f}s")
                again = await ask("get_readiness")
                check("the same read asked again answers in full",
                      "for_the_assistant" not in again and "error" not in again, str(again)[:160])
                alone = await ask("get_fitness")
                check("and a read asked again after get_plan has answered goes through",
                      "for_the_assistant" not in alone, str(alone)[:160])
        for _ in range(40):
            held = [e["properties"]["tool"] for e in SENT if e["event"] == "tool_held"]
            if len(held) >= 2:
                break
            time.sleep(0.05)
        check("holding a read is counted, by tool", sorted(held) == ["get_fitness", "get_readiness"], str(held))
        # A read on its own, and one sent after get_plan has answered, are not held.
        hosted._HELD.clear()
        hosted._PLAN_CALLS[alice] = (time.monotonic() - 5, time.monotonic() - 2)
        check("a read sent after get_plan answered is not held",
              "for_the_assistant" not in await call(alice, "get_readiness"))
        hosted._PLAN_CALLS[alice] = (time.monotonic() - 300, None)
        check("a get_plan that never finished holds nothing",
              "for_the_assistant" not in await call(alice, "get_recovery_trends"))
        hosted._PLAN_CALLS.pop(alice, None)
        check("tool counts carry no Garmin data",
              all("12345" not in json.dumps(e) for e in events if e["event"] == "tool_used"))
        check("a new version is said again",
              store.claim_news(news_user, hosted.NEWS_VERSION + 1)
              and not store.claim_news(news_user, hosted.NEWS_VERSION + 1))
        with store._connect() as conn:
            conn.execute("UPDATE users SET news_seen = 0 WHERE user_token = ?", (news_user,))
        # A tool failing in a way it didn't expect is reported, by type only;
        # a tool answering "that won't work" is the tool working.
        hook = hosted._after_tool_for(news_user, store.get_user(news_user))
        before = len(SENT)
        hook("get_activities", {"error": "Garmin request failed (KeyError: 'secret-run-name'). "
                                         "If this persists, check connection status."})
        hook("schedule_workout", {"error": "workout_id must be numeric, got 'x'."})
        tool_failures = [e for e in SENT[before:] if e["event"] == "tool_failed"]
        check("an unexpected tool failure is reported once, by tool and type",
              len(tool_failures) == 1 and tool_failures[0]["properties"].get("tool") == "get_activities"
              and tool_failures[0]["properties"].get("error_type") == "KeyError"
              and "secret-run-name" not in json.dumps(tool_failures[0]),
              str(tool_failures))
        # Nov 13: every call is counted with its route and client; a write that
        # reaches the watch is the activation event, first_ever once; the
        # first day's answers end with one offer, twice at most, until then.
        newbie = store.save_user("n***@example.com", "{}", email_hash="fp-newbie-1113", email="newbie1113@example.com")
        store.claim_news(newbie, hosted.NEWS_VERSION)
        store.claim_tip(newbie)
        hosted._FIRST_DAY_SAID.clear()
        hook = hosted._after_tool_for(newbie, store.get_user(newbie), False, "Claude")
        before = len(SENT)
        first = hook("get_activities", {"activities": []})
        second = hook("get_readiness", {"readiness": {}})
        third = hook("get_sleep_data", {"sleep": {}})
        refused = hook("schedule_workout", {"error": "That date has passed."})
        calls = [e for e in SENT[before:] if e["event"] == "tool_called"]
        check("each call is a tool_called, with its route, client and how long since connecting",
              [e["properties"]["tool"] for e in calls] == ["get_activities", "get_readiness", "get_sleep_data", "schedule_workout"]
              and all(e["properties"].get("login_route") == "password" and e["properties"].get("client") == "Claude"
                      and e["properties"].get("hours_since_connect") is not None for e in calls), str(calls)[:300])
        check("each tool_called names the provider that answered: Garmin, for everyone",
              all(e["properties"].get("provider") == "garmin" for e in calls), str([e["properties"].get("provider") for e in calls]))
        check("with no user agent, a call's surface is 'unknown' and nothing else is added",
              all(e["properties"].get("surface") == "unknown" and "app_version" not in e["properties"] for e in calls),
              str(calls[0]["properties"]))
        agent_token = hosted._REQUEST_AGENT.set("ChatGPT/1.2026.327 (iOS 19.1; iPhone16,2)")
        try:
            before_surface = len(SENT)
            hook("get_plan", {"plan": {}})
        finally:
            hosted._REQUEST_AGENT.reset(agent_token)
        shown = [e for e in SENT[before_surface:] if e["event"] == "tool_called"]
        check("a call carries the surface and app version from the request's user agent, never the string",
              shown and shown[0]["properties"].get("surface") == "mobile"
              and shown[0]["properties"].get("app_version") == "1.2026.327"
              and "iPhone16" not in json.dumps(shown[0]["properties"]), str(shown)[:300])
        surfaces = {ua: hosted.surface_of(ua) for ua in (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X) AppleWebKit/537.36 Chrome/130 Safari/537.36 Electron/33 ChatGPT/1.2026.300",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0 Safari/537.36",
            "Claude/1.0.3 (Android 15; Pixel 9)", "python-httpx/0.27", "")}
        vals = [v["surface"] for v in surfaces.values()]
        check("surface_of tells desktop apps, browsers, phones and unknown callers apart",
              vals == ["desktop", "web", "mobile", "unknown", "unknown"], str(surfaces)[:400])
        check("a call's own _meta user agent is read too (ChatGPT sends openai/userAgent)",
              hosted.surface_of("ChatGPT/1.2026.327 (Android 15)", "")["surface"] == "mobile")
        check("a refused call is ok: false, an expected refusal, and sends nothing to the watch",
              calls[-1]["properties"].get("ok") is False and calls[-1]["properties"].get("error_kind") == "expected"
              and not [e for e in SENT[before:] if e["event"] == "workout_sent_to_watch"], str(calls[-1]))
        check("the first day's first two answers end with the offer, the third doesn't",
              first.get("first_day") == hosted.FIRST_DAY_NOTE and second.get("first_day") and "first_day" not in third
              and "first_day" not in refused, str([("first_day" in x) for x in (first, second, third)]))
        hinted = store.save_user("h***@example.com", "{}", email_hash="fp-hinted-1124", email="hinted1124@example.com")
        store.claim_news(hinted, hosted.NEWS_VERSION)
        hinted_hook = hosted._after_tool_for(hinted, store.get_user(hinted), False, "Claude")
        opening = hinted_hook("get_activities", {"activities": []})
        later = [hinted_hook(n, {"x": {}}) for n in ("get_readiness", "get_sleep_data")]
        check("someone who had the first-workout offer doesn't also get the first-day offer",
              "first_workout" in opening and not any("first_day" in x for x in later),
              str(["first_workout" in opening] + [("first_day" in x) for x in later]))
        before = len(SENT)
        hook("schedule_workout", {"workout_id": 1, "scheduled_for": "2026-11-14", "schedule_id": 9})
        hook("create_plan", {"weeks": [], "created": {"sessions_created": 12, "weeks": 4}})
        sends = [e for e in SENT[before:] if e["event"] == "workout_sent_to_watch"]
        check("each workout that reaches the watch is its own workout_sent_to_watch, first_ever only the first time",
              [(e["properties"]["source"], e["properties"]["sessions"], e["properties"].get("first_ever")) for e in sends]
              == [("chat_schedule", 1, True)] + [("chat_plan", 1, False)] * 12, str([e["properties"] for e in sends])[:300])
        check("and is_first (Nov 24) is true on the person's first send only",
              [e["properties"].get("is_first") for e in sends] == [True] + [False] * 12, str([e["properties"].get("is_first") for e in sends]))

        # Nov 16: usage tracking, end to end through the MCP server as a test
        # user. Every call is tool_called with success and, when it failed, a
        # category from a fixed list; each workout put on the watch is one
        # workout_sent_to_watch with its tool, sport and chat app; and the
        # person's week counts both in usage_weeks.
        tester = store.save_user("t***@example.com", json.dumps({"di_token": "tester-token"}),
                                 email_hash=store.email_fingerprint("tester1116@example.com"),
                                 email="tester1116@example.com")
        person = store.email_fingerprint("tester1116@example.com")
        hosted.USAGE_IN_BACKGROUND = False
        try:
            before = len(SENT)
            read = await call(tester, "get_activities", {})
            saved = await call(tester, "create_workout", {
                "name": "Steady 40", "sport": "running",
                "steps": [{"type": "interval", "duration_seconds": 2400}]})
            looked = await call(tester, "get_workout", {"workout_id": saved.get("workout_id")})
            placed = await call(tester, "schedule_workout", {"workout_id": saved.get("workout_id"), "date": "+2"})
            ride = await call(tester, "create_workout", {
                "name": "Spin 30", "sport": "cycling", "date": "+3",
                "steps": [{"type": "interval", "duration_seconds": 1800}]})
            bad = await call(tester, "schedule_workout", {"workout_id": "no-such-workout", "date": "+1"})
            for _ in range(60):
                calls = [e for e in SENT[before:] if e["event"] == "tool_called"]
                if len(calls) >= 6:
                    break
                await asyncio.sleep(0.05)
        finally:
            hosted.USAGE_IN_BACKGROUND = True
        check("the test user's calls all answered as expected",
              "error" not in read and saved.get("workout_id") and "error" not in looked
              and placed.get("scheduled_for") and (ride.get("scheduled") or {}).get("scheduled_for")
              and "error" in bad, str([read, saved, placed, ride, bad])[:300])
        calls = [e["properties"] for e in SENT[before:] if e["event"] == "tool_called"]
        check("every call is tool_called with its tool and success",
              [(c["tool"], c["success"]) for c in calls]
              == [("get_activities", True), ("create_workout", True), ("get_workout", True),
                  ("schedule_workout", True), ("create_workout", True), ("schedule_workout", False)],
              str([(c.get("tool"), c.get("success")) for c in calls]))
        check("a failed call says success: false with a category, never the message",
              calls[-1].get("error_category") == "invalid_input" and calls[-1].get("ok") is False
              and "no-such-workout" not in json.dumps(calls[-1]) and all("error_category" not in c for c in calls[:-1]),
              str(calls[-1]))
        sends = [e["properties"] for e in SENT[before:] if e["event"] == "workout_sent_to_watch"]
        check("each workout on the watch is one event, with its tool, sport and chat app",
              [(s["tool"], s["sport"], s["client"], s["sessions"]) for s in sends]
              == [("schedule_workout", "run", "connector_url", 1), ("create_workout", "bike", "connector_url", 1)],
              str(sends)[:300])
        check("a workout saved but not scheduled sends nothing to the watch",
              not [s for s in sends if s.get("source") == "chat_create" and s.get("sport") == "run"])
        check("the person's week counts every call and every send",
              store.usage_week(person, store.week_start()) == (6, 2), str(store.usage_week(person, store.week_start())))
        check("no email address on any of it",
              "tester1116@" not in json.dumps(SENT[before:]), json.dumps(SENT[before:])[:200])
        # Nov 19: the plan card looks again on its own a few seconds after it's
        # drawn, so a change made right after shows. Its look is marked in the
        # call's _meta: counted apart from the model's calls, not in the week's
        # usage, and not taken as the model asking for the plan.
        hosted.USAGE_IN_BACKGROUND = False
        try:
            before = len(SENT)
            asked = await call(tester, "get_plan", {}, card=True)
            clock = hosted._PLAN_CALLS.get(tester)
            looked = await call(tester, "get_plan", {}, meta={"daash/refresh": "auto"})
            for _ in range(60):
                plans = [e["properties"] for e in SENT[before:] if e["event"] == "tool_called"]
                if len(plans) >= 2:
                    break
                await asyncio.sleep(0.05)
        finally:
            hosted.USAGE_IN_BACKGROUND = True
        check("a plan answer carries when it was read, for the card, and the model's copy doesn't",
              isinstance(asked.get("as_of"), int) and abs(asked["as_of"] - time.time()) < 60
              and "as_of" not in garmin_server.model_copy({"weeks": [], "as_of": 1}), str(asked.get("as_of")))
        check("the card's own look is marked as such and isn't counted as a call this week",
              [p.get("card_refresh") for p in plans] == [None, True]
              and store.usage_week(person, store.week_start()) == (7, 2)
              and hosted._PLAN_CALLS.get(tester) == clock and "error" not in looked,
              f"{[p.get('card_refresh') for p in plans]} {store.usage_week(person, store.week_start())}")
        real_count = store.count_usage
        store.count_usage = lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked"))
        hosted.USAGE_IN_BACKGROUND = False
        try:
            still = await call(tester, "get_activities", {})
        finally:
            store.count_usage = real_count
            hosted.USAGE_IN_BACKGROUND = True
        check("a count that can't be written doesn't stop the answer", "error" not in still, str(still)[:160])
        said = {
            "No workout 123 in this Garmin account.": "not_found",
            "Could not reach Garmin Connect. This looks like a network problem rather than a sign-in one "
            "(GarminConnectNotFoundError). Try again shortly.": "not_found",
            "Garmin is limiting how often Daash can ask. Try again in a while.": "rate_limited",
            "Garmin no longer accepts this connection. Connect again.": "needs_reconnect",
            "Daash couldn't reach Garmin. Try again in a minute.": "garmin_unreachable",
            server_mod_not_on_official(): "not_available",
            "Garmin returned no fitness data.": "no_data",
            "Plan code MAR is already on the calendar between 2026-11-17 and 2027-04-26.": "conflict",
            "Garmin request failed (KeyError: 'x'). If this persists, check connection status.": "unexpected",
            "Heart-rate target 300 is outside 60-230 bpm.": "invalid_input",
            "Garmin's exercise catalogue has nothing called 'Pallof Press'. Closest names: Leg Press. "
            "Use one of those names exactly if it is the same movement, or call find_exercises to search. "
            "If Garmin has no such movement, pick a substitute or put it in the description.": "invalid_input",
            "Garmin's exercise catalogue has nothing called 'zzqx'. Call find_exercises to search.": "invalid_input",
            "The email didn't send. Try again in a minute.": "other",
        }
        got = {text: hosted.error_category(text) for text in said}
        check("errors fall into a fixed set of categories", got == said,
              str({t[:40]: c for t, c in got.items() if c != said[t]}))
        # Nov 20: a failed strength workout says which check turned it down,
        # read from our own wording, so what was typed never reaches the event.
        hosted.USAGE_IN_BACKGROUND = False
        try:
            before = len(SENT)
            unknown = await call(tester, "create_strength_workout", {
                "name": "Gym", "exercises": [{"exercise": "Zorbly Press Thing"}]})
            heavy = await call(tester, "create_strength_workout", {
                "name": "Gym", "exercises": [{"exercise": "Goblet Squat", "weight_kg": "twenty"}]})
            for _ in range(60):
                strength = [e["properties"] for e in SENT[before:] if e["event"] == "tool_called"]
                if len(strength) >= 2:
                    break
                await asyncio.sleep(0.05)
        finally:
            hosted.USAGE_IN_BACKGROUND = True
        check("a weight that isn't a number is refused in words, not as a crash",
              "weight_kg must be a number" in heavy.get("error", ""), str(heavy)[:160])
        check("a failed strength workout says which check stopped it, never what was typed",
              [c.get("error_check") for c in strength] == ["no_match", "numbers"]
              and [c.get("error_category") for c in strength] == ["invalid_input", "invalid_input"]
              and "Zorbly" not in json.dumps(strength) and "twenty" not in json.dumps(strength)
              and "error" in unknown, str(strength)[:300])
        check("only strength workouts carry the check",
              all("error_check" not in c for c in calls), str(calls[-1])[:160])
        checks = {
            "Garmin's exercise catalogue has nothing called 'x'. Call find_exercises to search.": "no_match",
            "'press' matches several exercises: Leg Press, Bench Press. Use one of those names exactly.":
                "several_versions",
            "Exercise 1 (Squat): sets, reps and rest_seconds must be numbers.": "numbers",
            "Exercise 2 (Squat): sets and reps must be at least 1.": "numbers",
            "Exercise 1 (Squat): weight_kg must be a number of kilograms, e.g. 20.": "numbers",
            "Exercise 1 should be an object, not str.": "format",
            "Exercise 3 is missing an 'exercise' name.": "format",
            "A strength workout needs at least one exercise.": "format",
            "Garmin accepted the request but returned no workout id.": "other",
        }
        got = {text: hosted.strength_check(text) for text in checks}
        check("each strength check has its own label", got == checks and hosted.strength_check(None) is None,
              str({t[:30]: c for t, c in got.items() if c != checks[t]}))
        # Nov 23: the sports people look back at, on tool_called, by group alone.
        seen = hosted.activity_sports("get_activities", {"activities": [
            {"type": "running", "name": "Tower Hamlets Running"}, {"type": "trail_running"}, {"type": "road_biking"},
            {"type": "lap_swimming"}, {"type": "strength_training"}, {"type": "yoga"}, {"type": None}]})
        check("get_activities counts each sport group in its answer",
              seen == {"sports": ["bike", "other", "run", "strength", "swim", "unknown"],
                       "sport_counts": {"run": 2, "bike": 1, "swim": 1, "strength": 1, "other": 1, "unknown": 1}}, str(seen))
        check("get_activity_details names its one sport",
              hosted.activity_sports("get_activity_details", {"summary": {"type": "indoor_cycling"}}) == {"sport": "bike", "sports": ["bike"]})
        check("nothing for a failed read, an empty list or another tool",
              hosted.activity_sports("get_activities", {"error": "x"}) == {} and hosted.activity_sports("get_activities", {"activities": []}) == {}
              and hosted.activity_sports("get_plan", {"activities": [{"type": "running"}]}) == {})
        # Dec 2026: whether a strength session's sets were logged on the watch, as booleans and counts only.
        lifted = {"summary": {"type": "strength_training"}, "strength": {
            "exercises": [{"exercise": "Goblet squat", "sets": [{"reps": 10, "kg": 24.0}, {"reps": 8, "kg": 24.0}]},
                          {"exercise": "Push up", "sets": [{"reps": 15}]}],
            "total_sets": 3, "total_reps": 33, "volume_kg": 432}}
        seen = hosted.activity_sports("get_activity_details", lifted)
        check("a strength session with sets says they were logged, how many, and that weights were entered",
              seen == {"sport": "strength", "sports": ["strength"], "strength_sets_logged": True,
                       "strength_exercise_count": 2, "strength_set_count": 3, "strength_has_weights": True}, str(seen))
        check("and never an exercise name, reps, a weight or volume",
              not any(word in json.dumps(seen) for word in ("Goblet", "Push", "24", "33", "432", "reps", "kg", "volume")),
              json.dumps(seen))
        bare = hosted.activity_sports("get_activity_details", {"summary": {"type": "strength_training"}, "strength": None})
        no_key = hosted.activity_sports("get_activity_details", {"summary": {"type": "strength_training"}})
        expected_bare = {"sport": "strength", "sports": ["strength"], "strength_sets_logged": False,
                         "strength_exercise_count": 0, "strength_set_count": 0, "strength_has_weights": False}
        check("a bare start/stop strength session (no sets) still sends false and 0",
              bare == expected_bare and no_key == expected_bare, f"{bare} {no_key}")
        check("false and 0 survive drop_empty, as tool_called sends them",
              hosted.drop_empty({"tool": "get_activity_details", **bare}) == {"tool": "get_activity_details", **bare})
        body = hosted.activity_sports("get_activity_details", {"summary": {"type": "strength_training"}, "strength": {
            "exercises": [{"exercise": "Pull up", "sets": [{"reps": 6}, {"reps": 5}]},
                          {"exercise": "Plank", "sets": [{"seconds": 60}]}], "total_sets": 3, "total_reps": 11}})
        check("sets without weights: logged, counted, and no weights",
              body.get("strength_sets_logged") is True and body.get("strength_exercise_count") == 2
              and body.get("strength_set_count") == 3 and body.get("strength_has_weights") is False, str(body))
        run = hosted.activity_sports("get_activity_details", {"summary": {"type": "running"}, "laps": []})
        check("a run carries no strength_* keys", run == {"sport": "run", "sports": ["run"]}, str(run))
        check("nor does get_activities or a failed read",
              not any(k.startswith("strength_") for k in hosted.activity_sports("get_activities", {"activities": [{"type": "strength_training"}]}))
              and hosted.strength_logged("get_activity_details", {"error": "x", "summary": {"type": "strength_training"}}) == {})
        before = len(SENT)
        hook("get_activities", {"activities": [{"type": "running", "name": "Morning Run", "location": "Hackney"}, {"type": "cycling"}]})
        called = [e["properties"] for e in SENT[before:] if e["event"] == "tool_called"]
        check("tool_called carries them, and never a name or place",
              called and called[-1].get("sports") == ["bike", "run"] and called[-1].get("sport_counts") == {"run": 1, "bike": 1}
              and "Hackney" not in json.dumps(called[-1]) and "Morning Run" not in json.dumps(called[-1]), str(called[-1:]))
        before = len(SENT)
        hook("get_activity_details", {"summary": {"type": "strength_training"}})
        called = [e["properties"] for e in SENT[before:] if e["event"] == "tool_called"]
        check("tool_called sends a bare strength session's false and 0",
              called and called[-1].get("strength_sets_logged") is False and called[-1].get("strength_exercise_count") == 0
              and called[-1].get("strength_set_count") == 0 and called[-1].get("strength_has_weights") is False, str(called[-1:]))
        await hosted.forget_person(tester)
        check("disconnecting deletes the person's weekly counts",
              store.usage_week(person, store.week_start()) == (0, 0), str(store.usage_week(person, store.week_start())))
        store.count_usage(person, tool_calls=1)
        check("and a count that lands after the disconnect doesn't bring them back",
              store.usage_week(person, store.week_start()) == (0, 0), str(store.usage_week(person, store.week_start())))
        check("weeks start on Monday, UTC",
              store.week_start(1763337600) == "2025-11-17" and store.week_start(1763337599) == "2025-11-10")
        # Nov 15: the first workout ever on the watch brings one line about the
        # app, with a link signed in and on that week; never a second time,
        # never for an account on the official API alone.
        first_app = [e for e in SENT[before:] if e["event"] == "app_link_offered"]
        check("without the app's address, the first send mentions nothing", not first_app, str(first_app))
        os.environ["GARMIN_MCP_BASE_URL"] = "https://daash.test"
        try:
            sender = store.save_user("s***@example.com", "{}", email_hash="fp-sender-1115", email="sender1115@example.com")
            store.claim_news(sender, hosted.NEWS_VERSION)
            store.claim_tip(sender)
            send_hook = hosted._after_tool_for(sender, store.get_user(sender), False, "ChatGPT")
            bound = garmin_server.official.use(sender)
            try:
                before = len(SENT)
                first_send = send_hook("create_workout", {"workout_id": 5, "scheduled": {"scheduled_for": "2026-11-14"}})
                again_send = send_hook("schedule_workout", {"workout_id": 6, "scheduled_for": "2026-11-18", "schedule_id": 2})
            finally:
                garmin_server.official.reset(bound)
            said = (first_send.get("app") or {})
            card = first_send.get("app_card") or {}
            url = card.get("url", "")
            offered = [e for e in SENT[before:] if e["event"] == "app_link_offered" and e["properties"].get("reason") != "app_line"]
            # Nov 23: an app card, for the assistant to show as written.
            check("the first workout on the watch brings the app card, its link signed in, on that week with it picked out",
                  card.get("text") == hosted.APP_CARD_TEXT and card.get("button") == "Open the Daash app"
                  and "login=" in url and "week=2026-11-09" in url and "focus=2026-11-14" in url and "source=first_push&tool=create_workout" in url
                  and said.get("url") == url and "app_card" in said.get("note", ""), str(first_send))
            check("its words are Bart's",
                  hosted.APP_CARD_TEXT == "Your workout's on your watch. See your week in the Daash app: move sessions, tap "
                  "'Not feeling 100%' on tired days, and see planned vs actual after each run.")
            check("and app_link_offered says why, once",
                  [(e["properties"].get("reason"), e["properties"].get("tool")) for e in offered]
                  == [("first_push", "create_workout")], str(offered))
            check("the second push doesn't show it again", "app_card" not in again_send and "app" not in again_send, str(again_send))
            check("it brings the app's short line instead (Dec 12)", "app_line" in again_send, str(again_send))
            code = url.split("login=")[1].split("&")[0]
            check("the card's link signs in the person it was for", store.take_handoff(code) == sender)

            import secrets

            from garmin_mcp import oauth as oauth_mod

            def opens_app(token: str) -> None:  # an app session made, as signing in from the link does
                store.save_oauth_token(secrets.token_urlsafe(16), kind="access", client_id=oauth_mod.APP_CLIENT_ID,
                                       subject=token, scopes="garmin", resource=None, expires_at=None)

            # A week on, never having opened the app: once more, then never again.
            def week_later(person: str, days: int = 8) -> None:
                with store._connect() as conn:
                    conn.execute("UPDATE app_push_offers SET first_at = first_at - ? WHERE person = ?", (days * 86400, person))

            def push(token: str, day: str = "2026-11-20") -> dict:
                hook_for = hosted._after_tool_for(token, store.get_user(token), False, "Claude")
                tok = garmin_server.official.use(token)
                try:
                    return hook_for("schedule_workout", {"workout_id": 9, "scheduled_for": day, "schedule_id": 3})
                finally:
                    garmin_server.official.reset(tok)

            before = len(SENT)
            check("six days on, still nothing", "app_card" not in (week_later("fp-sender-1115", 6) or push(sender)))
            week_later("fp-sender-1115", 2)
            reminded = push(sender)
            third = push(sender)
            week_later("fp-sender-1115", 30)
            fourth = push(sender)
            offered = [e["properties"].get("reason") for e in SENT[before:]
                       if e["event"] == "app_link_offered" and e["properties"].get("reason") != "app_line"]
            check("seven days on without opening the app, the card comes once more, as a reminder",
                  (reminded.get("app_card") or {}).get("text") == hosted.APP_CARD_TEXT
                  and (reminded.get("app_card") or {}).get("url", "").endswith("source=reminder&tool=schedule_workout"), str(reminded))
            check("and never again after that", "app_card" not in third and "app_card" not in fourth)
            check("app_link_offered says it was the reminder", offered == ["reminder"], str(offered))

            opener = store.save_user("p***@example.com", "{}", email_hash="fp-opener-1123", email="opener1123@example.com")
            first = push(opener)
            opens_app(opener)  # they open the app from it
            week_later("fp-opener-1123")
            check("someone who opened the app gets the card once and no reminder",
                  "app_card" in first and "app_card" not in push(opener))

            again = store.save_user("q***@example.com", "{}", email_hash="fp-twoway-1123", email="twoway1123@example.com")
            push(again)
            # They sign in to Daash afresh, which makes a new account row: still the same person.
            again = store.save_user("q***@example.com", "{}", email_hash="fp-twoway-1123", email="twoway1123@example.com")
            check("signing in again doesn't bring the first card back", "app_card" not in push(again))
            opens_app(again)
            week_later("fp-twoway-1123")
            check("and opening the app from the new sign-in counts as opened", "app_card" not in push(again))

            # Someone whose first push came before any of this: never offered, so the next push offers it.
            veteran = store.save_user("v***@example.com", "{}", email_hash="fp-veteran-1101", email="vet1101@example.com")
            store.mark_sent_to_watch("fp-veteran-1101", now=store.FIRST_MENTION_LIVE - 10 * 86400)
            mentioned = store.save_user("m***@example.com", "{}", email_hash="fp-mentioned-1117", email="men1117@example.com")
            # A day ago (after the mention went live), so the 7-day reminder isn't due yet whenever this runs.
            store.mark_sent_to_watch("fp-mentioned-1117", now=max(store.FIRST_MENTION_LIVE + 60, int(time.time()) - 86400))
            with store._connect() as conn:
                conn.execute("DELETE FROM repairs WHERE name = 'app_push_offers_from_mentions'")
            noted = store.note_earlier_app_offers()
            check("people offered the app by the old first-send mention are counted as offered; earlier ones aren't",
                  noted >= 1 and store.note_earlier_app_offers() == 0, str(noted))
            before = len(SENT)
            vet_push = push(veteran)
            men_push = push(mentioned)
            check("someone never offered it gets it on their next push, as a first push",
                  (vet_push.get("app_card") or {}).get("url", "").endswith("source=first_push&tool=schedule_workout"), str(vet_push))
            check("someone the old mention offered it to waits for the reminder", "app_card" not in men_push)
            check("each offer counted once with its reason",
                  [e["properties"].get("reason") for e in SENT[before:]
                   if e["event"] == "app_link_offered" and e["properties"].get("reason") != "app_line"] == ["first_push"])
            failed_push = hosted._after_tool_for(veteran, store.get_user(veteran), False)("schedule_workout",
                                                                                        {"error": "Garmin said no"})
            check("a push that failed brings nothing", "app_card" not in failed_push)
            lone = store.save_user("l***@example.com", "{}", email_hash="fp-lone-1115", email="lone1115@example.com")
            lone_send = hosted._after_tool_for(lone, store.get_user(lone), True)("schedule_workout",
                                                                                 {"workout_id": 7, "scheduled_for": "2026-11-18"})
            check("an account on the official API alone gets no card", "app" not in lone_send and "app_card" not in lone_send,
                  str(lone_send))
            check("nor the app's line", "app_line" not in lone_send, str(lone_send))

            # Dec 12: after a workout or plan reaches the watch, one short line to
            # the app at that week, once a day, never beside another app mention.
            def lined(token: str, tool: str, result: dict, client: str = "Claude", args: dict | None = None) -> tuple[dict, list]:
                hook_for = hosted._after_tool_for(token, store.get_user(token), False, client)
                tok = garmin_server.official.use(token)
                set_args = garmin_server.CALL_ARGS.set(args or {})
                start = len(SENT)
                try:
                    return hook_for(tool, result), SENT[start:]
                finally:
                    garmin_server.CALL_ARGS.reset(set_args)
                    garmin_server.official.reset(tok)

            def called_props(events: list) -> list:
                return [e["properties"] for e in events if e["event"] == "tool_called"]

            liner = store.save_user("a***@example.com", "{}", email_hash="fp-liner-1212", email="liner1212@example.com")
            store.claim_news(liner, hosted.NEWS_VERSION)
            store.claim_tip(liner)
            store.mark_sent_to_watch("fp-liner-1212", now=int(time.time()) - 86400)
            store.claim_app_push("fp-liner-1212", lambda since: True)  # their card's been and gone
            hosted._APP_LINED.clear()
            first_line, first_events = lined(liner, "schedule_workout", {"workout_id": 9, "scheduled_for": "2026-12-17", "schedule_id": 4})
            line = first_line.get("app_line", "")
            check("a workout scheduled brings app_line: the app at that week, with the day picked out, signed in",
                  line.startswith("[See this week in the Daash app](https://daash.test/app/#/plan?login=")
                  and "week=2026-12-14" in line and "focus=2026-12-17" in line
                  and "source=app_line&tool=schedule_workout)" in line, str(first_line))
            # Dec 21: one short line saying what the app does that the chat can't, as a labelled link.
            check("its words say what the app is for, after the labelled link, on one line",
                  line.endswith(") and move a session to another day.") and "\n" not in line
                  and "Also in your" not in line and len(line.split("](")[0]) < 40, line)
            check("with a note to show it as a labelled link, last, once, no sales talk, 15-minute single use",
                  first_line.get("app_line_note") == hosted.APP_LINE_NOTE and "last line" in hosted.APP_LINE_NOTE
                  and "once" in hosted.APP_LINE_NOTE and "labelled link" in hosted.APP_LINE_NOTE
                  and "never as a bare address" in hosted.APP_LINE_NOTE and "No sales talk" in hosted.APP_LINE_NOTE
                  and "once, within 2 hours" in hosted.APP_LINE_NOTE, str(first_line))
            check("and the note says it comes after the 'on their watch' closing line other notes ask for",
                  "after any closing sentence another note asks for" in hosted.APP_LINE_NOTE)
            check("app_line and its note come first in the answer; the rest keeps its order",
                  list(first_line)[:2] == ["app_line", "app_line_note"]
                  and list(first_line)[2:5] == ["workout_id", "scheduled_for", "schedule_id"], list(first_line))
            check("one app mention: no app or app_card beside it",
                  "app" not in first_line and "app_card" not in first_line, list(first_line))
            code = line.split("login=")[1].split("&")[0]
            check("its link signs in the person it was for", store.take_handoff(code) == liner)
            props = called_props(first_events)
            check("tool_called says app_line true, and carries no link, code or words",
                  len(props) == 1 and props[0].get("app_line") is True and "daash.test" not in json.dumps(props)
                  and code not in json.dumps(props) and "Daash app" not in json.dumps(props), str(props))
            check("tool_called says which wording went out, as a word", props[0].get("app_line_variant") == "week_move",
                  str(props))
            offered = [e["properties"] for e in first_events if e["event"] == "app_link_offered"]
            check("app_link_offered counts it with reason app_line, no link",
                  [o.get("reason") for o in offered] == ["app_line"] and offered[0].get("signed_in") is True
                  and offered[0].get("app_line_variant") == "week_move"
                  and "daash.test" not in json.dumps(offered) and "Daash app" not in json.dumps(offered), str(offered))
            check("app_link_shown counts its screen",
                  [e["properties"].get("screen") for e in first_events if e["event"] == "app_link_shown"] == ["plan"])
            again_line, again_events = lined(liner, "create_workout", {"workout_id": 10, "scheduled": {"scheduled_for": "2026-12-18"}})
            check("once a day: the next send that day brings no line", "app_line" not in again_line, str(again_line))
            check("and its tool_called has no app_line", [(p.get("app_line"), p.get("app_line_variant"))
                                                          for p in called_props(again_events)] == [(None, None)])
            hosted._APP_LINED.clear()  # the next UTC day
            failed_line, failed_events = lined(liner, "schedule_workout", {"error": "Garmin said no"})
            check("a schedule that failed brings no line, and doesn't use up the day's",
                  "app_line" not in failed_line and [p.get("app_line") for p in called_props(failed_events)] == [None])
            partial, _ = lined(liner, "create_plan", {"created": {"sessions_created": 2}, "failed": [{"date": "2026-12-20"}]},
                               args={"sessions": [{"date": "2026-12-19"}]})
            check("nor a plan that only partly reached the watch", "app_line" not in partial, str(partial))
            unsent, _ = lined(liner, "create_workout", {"workout_id": 11, "name": "Easy 5k"})
            check("a workout made but not put on the watch brings none", "app_line" not in unsent, str(unsent))
            strength, _ = lined(liner, "create_strength_workout", {"workout_id": 12, "name": "Legs"})
            check("nor a strength workout made without a date", "app_line" not in strength, str(strength))
            made, made_events = lined(liner, "create_workout", {"workout_id": 13, "scheduled": {"scheduled_for": "2026-12-19"}})
            check("the next day's first send brings it again",
                  "week=2026-12-14" in made.get("app_line", "") and "tool=create_workout" in made.get("app_line", ""), str(made))
            hosted._APP_LINED.clear()
            plan_args = {"sessions": [{"date": "2026-12-23", "name": "Tempo"}, {"date": "2026-12-21", "name": "Easy"},
                                      {"date": "2027-01-04", "name": "Long"}]}
            store.claim_app_offer(liner, hosted.APP_OFFER_EVERY)  # this week's offer already made
            plan_line, plan_events = lined(liner, "create_plan", {"created": {"sessions_created": 3}, "weeks": []}, args=plan_args)
            pl = plan_line.get("app_line", "")
            check("a plan put on the watch brings it, at the week of its first session",
                  "week=2026-12-21" in pl and "focus=2026-12-21" in pl and "tool=create_plan" in pl, str(plan_line))
            check("in the plan's own words: the whole block, sessions moved to other days",
                  pl.startswith("[See the whole block in the Daash app](https://daash.test/app/#/plan?login=")
                  and pl.endswith(") and move sessions to other days."), pl)
            check("counted as block_move",
                  [e["properties"].get("app_line_variant") for e in plan_events
                   if e["event"] in ("app_link_offered", "tool_called")] == ["block_move", "block_move"], str(plan_events))
            check("and the plan's own app note stops saying not to offer it, so the two don't contradict",
                  (plan_line.get("app") or {}).get("note") == hosted.APP_NOTE_WITH_LINE, str(plan_line.get("app")))
            # Dec 21: the copy the model reads (model_copy, then compact JSON) still carries app_line,
            # word for word, ahead of a 12-week plan's weeks and its next_step "end with".
            hosted._APP_LINED.clear()
            big_weeks = [{"monday": f"2027-01-{4 + 7 * w:02d}" if w < 4 else f"2027-02-{1 + 7 * (w - 4):02d}" if w < 8
                          else f"2027-03-{1 + 7 * (w - 8):02d}",
                          "sessions": [{"date": "2027-01-05", "name": n, "workout_id": 100 + w * 3 + i, "planned_km": 8,
                                        "shape": [1, 2, 3], "kind": "easy", "state": "ahead", "sport": "run"}
                                       for i, n in enumerate(("Easy 40", "Tempo", "Long run"))]}
                         for w in range(12)]
            big_plan = {"label": "HM", "goal": "Half marathon", "weeks": big_weeks, "as_of": 1,
                        "next_session": {"date": "2027-01-05", "name": "Easy 40", "shape": [1]},
                        "created": {"sessions_created": 36, "weeks": 12},
                        "next_step": f"Sum it up and end with: \"{garmin_server.ON_WATCH}\""}
            big_line, _ = lined(liner, "create_plan", big_plan, args=plan_args)
            from mcp.types import CallToolResult, TextContent
            sdk = CallToolResult(content=[TextContent(type="text", text="{}")], structuredContent=big_line)
            text = garmin_server._for_model(sdk).content[0].text
            slim = json.loads(text)
            check("a create_plan answer's app_line survives the model's copy, word for word",
                  slim.get("app_line") == big_line.get("app_line") and slim.get("app_line_note") == hosted.APP_LINE_NOTE
                  and "](" in slim["app_line"], text[:300])
            check("and the model's copy still slims the plan (no card-only keys), so nothing else was dropped",
                  "shape" not in json.dumps(slim["weeks"]) and len(slim["weeks"]) == 12 and "as_of" not in slim
                  and slim.get("next_step") == big_plan["next_step"], text[:300])
            check("app_line is the first thing the model reads, ahead of the weeks and next_step",
                  list(slim)[:2] == ["app_line", "app_line_note"]
                  and text.index('"app_line"') < text.index('"weeks"') < text.index('"next_step"'), list(slim))
            check("and the plan's own keys keep their order behind it",
                  [k for k in slim if k not in ("app_line", "app_line_note", "app", "_card")]
                  == [k for k in big_plan if k != "as_of"], list(slim))

            # Never beside another mention of the app in the same answer.
            fresh = store.save_user("f***@example.com", "{}", email_hash="fp-fresh-1212", email="fresh1212@example.com")
            store.claim_news(fresh, hosted.NEWS_VERSION)
            store.claim_tip(fresh)
            hosted._APP_LINED.clear()
            carded, carded_events = lined(fresh, "schedule_workout", {"workout_id": 14, "scheduled_for": "2026-12-17", "schedule_id": 5})
            check("the first push brings the app card and no line beside it",
                  "app_card" in carded and "app_line" not in carded, str(carded))
            check("and that tool_called has no app_line", [p.get("app_line") for p in called_props(carded_events)] == [None])
            after_card, _ = lined(fresh, "schedule_workout", {"workout_id": 15, "scheduled_for": "2026-12-18", "schedule_id": 6})
            check("the card didn't use up the day's line: a later send that day brings it",
                  "app_line" in after_card and "app_card" not in after_card, str(after_card))
            hosted._APP_LINED.clear()
            offered_plan = {"created": {"sessions_created": 2}, "app": {"url": "x", "note": garmin_server.APP_OFFER_NOTE}}
            check("not when the plan's answer carries the weekly offer",
                  "app_line" not in hosted._with_app_line("create_plan", offered_plan, store.get_user(fresh), "fp-fresh-1212"))
            daily = {"scheduled_for": "2026-12-17", "app": {"url": "x", "note": garmin_server.CHAT_LINK_NOTE}}
            check("nor when it carries the daily link (pwa-v2)",
                  "app_line" not in hosted._with_app_line("schedule_workout", daily, store.get_user(fresh), "fp-fresh-1212"))
            check("and neither used up the day's line", "fp-fresh-1212" not in {k[0] for k in hosted._APP_LINED})

            # Dec 21: the consent page no longer offers the app, so a new person's second and later
            # sends are where app_line has to land. Nothing else that rides on a push (the news, the
            # permission tip and welcome, first-day note) may crowd it out.
            newcomer = store.save_user("n***@example.com", "{}", email_hash="fp-new-1221", email="new1221@example.com")
            hosted._APP_LINED.clear()
            push1, _ = lined(newcomer, "schedule_workout", {"workout_id": 21, "scheduled_for": "2026-12-22", "schedule_id": 21})
            push2, _ = lined(newcomer, "schedule_workout", {"workout_id": 22, "scheduled_for": "2026-12-23", "schedule_id": 22})
            check("a new person's first push: the app card, no line",
                  "app_card" in push1 and "app_line" not in push1, str(push1)[:300])
            check("their second send: app_line, whatever else rides with it",
                  "app_line" in push2 and "app_card" not in push2 and "support" not in push2, str(push2)[:300])
            hosted._APP_LINED.clear()  # the next day
            hosted._CHAT_LINKED.clear()
            push3, _ = lined(newcomer, "schedule_workout", {"workout_id": 23, "scheduled_for": "2026-12-24", "schedule_id": 23})
            check("and a send on a later day brings it again (no pwa-v2 daily link in its place)",
                  "app_line" in push3 and "app_card" not in push3, str(push3)[:300])
        finally:
            os.environ.pop("GARMIN_MCP_BASE_URL", None)
        # With no signed-in link to make, the line still points to the app.
        hosted._APP_LINED.clear()
        plain = hosted._with_app_line("schedule_workout", {"scheduled_for": "2026-12-17"}, store.get_user(newbie), "fp-plain-1212")
        check("with no signed-in link to make, app_line falls back to the app's address, short, as a labelled link",
              plain.get("app_line") == "[Open the Daash app](https://daash.run/app) to see your week and move sessions."
              and list(plain)[:2] == ["app_line", "app_line_note"], str(plain))
        hosted._FIRST_DAY_SAID.clear()
        check("once something is on the watch, the first-day offer stops",
              "first_day" not in hook("get_activities", {"activities": []}))
        old = store.save_user("o***@example.com", "{}", email_hash="fp-old-1113", email="old1113@example.com")
        with store._connect() as conn:
            conn.execute("UPDATE users SET created_at = created_at - 3 * 86400 WHERE user_token = ?", (old,))
        store.claim_news(old, hosted.NEWS_VERSION)
        store.claim_tip(old)
        check("someone connected days ago gets no first-day offer",
              "first_day" not in hosted._after_tool_for(old, store.get_user(old))("get_activities", {"activities": []}))
        check("an official-only account gets no note added",
              "first_day" not in hosted._after_tool_for(newbie, store.get_user(newbie), True)("get_plan", {"weeks": []}))
        before = len(SENT)
        hook("get_plan", {"weeks": [], "situation": {"stage": "getting_going", "offer": "Want…?", "offer_kind": "tomorrow"}})
        offers = [e for e in SENT[before:] if e["event"] == "offer_made"]
        check("the plan's next-step offer is counted, by stage and kind",
              offers and offers[0]["properties"].get("stage") == "getting_going"
              and offers[0]["properties"].get("offer_kind") == "tomorrow", str(offers))
        me = analytics.distinct_id("fp-newbie-1113")
        os.environ["ANALYTICS_INTERNAL_IDS"] = f"someone-else, {me}"
        before = len(SENT)
        hook("get_profile", {"name": "x"})
        os.environ.pop("ANALYTICS_INTERNAL_IDS")
        hook("get_profile", {"name": "x"})
        marks = [e["properties"].get("internal") for e in SENT[before:] if e["event"] == "tool_called"]
        check("an account listed as internal has its events marked, and only while listed", marks == [True, None], str(marks))

        # The hourly test sign-in the server runs on its own clock: passes on
        # Garmin's "wrong email or password", fails otherwise, reported either
        # way, and never by anything but reasons and timings.
        before = len(SENT)
        passed = hosted.signin_check_once(WRONG_PASSWORD_EMAIL)
        refused = hosted.signin_check_once(BLOCKED_EMAIL)
        checks = [e for e in SENT[before:] if e["event"] == "sign_in_check"]
        check("the server's test sign-in passes on Garmin's password answer",
              passed["ok"] and passed["reasons"] == ["bad_credentials"], str(passed))
        check("the server's test sign-in fails, after three addresses, when Garmin refuses",
              not refused["ok"] and refused["tries"] == 3, str(refused))
        check("each test sign-in is reported, as live, and names no one",
              [e["properties"]["ok"] for e in checks] == [True, False]
              and all(e["properties"]["code"] == "live" for e in checks)
              and WRONG_PASSWORD_EMAIL not in json.dumps(checks), str(checks))
        # A failure is checked again in 15 minutes, once; then hourly again.
        waits = [hosted._signin_check_wait(True, False), hosted._signin_check_wait(False, False),
                 hosted._signin_check_wait(False, True), hosted._signin_check_wait(True, True)]
        check("a failed test sign-in is checked again soon, but only once",
              waits == [3600, 900, 3600, 3600], str(waits))
        check("a failed answer doesn't use the note up",
              hosted._after_tool_for(news_user, store.get_user(news_user))("x", {"error": "no"})
              == {"error": "no"} and store.claim_news(news_user, hosted.NEWS_VERSION))

        # Someone connecting for the first time hears nothing about what's new.
        hosted._ATTEMPTS.clear()
        code, body = await anyio_run(signin, "brandnew@example.com")
        fresh = re.search(r"/u/([A-Za-z0-9_-]{16,})/mcp", body)
        fresh_answer = await call(fresh.group(1), "get_connection_status") if fresh else {}
        check("a first sign-in skips the what's-new note", bool(fresh) and "whats_new" not in fresh_answer)
        check("but hears how to stop the permission prompts",
              hosted.PERMISSION_TIP in str(fresh_answer.get("tip")), str(fresh_answer)[:120])
        check("and where to find ideas of what to ask",
              hosted.GUIDE_URL in str(fresh_answer.get("tip")), str(fresh_answer)[:120])
        check("and how to see their training as a card",
              "How's my training going?" in str(fresh_answer.get("tip")), str(fresh_answer)[:120])
        check("and the model is told to find out where they are with the plan card alone",
              "get_plan alone" in str(fresh_answer.get("welcome")) and "situation" in str(fresh_answer.get("welcome")),
              str(fresh_answer.get("welcome"))[:120])
        check("the welcome is for the model, not to be read out", "not to repeat" in hosted.WELCOME)
        # Nov 24: the first answer also offers a first workout, with the three first asks.
        first_workout = fresh_answer.get("first_workout") or {}
        check("a first answer offers a first workout: a 30-minute easy run for tomorrow",
              "30-minute easy run" in str(first_workout.get("note")) and "create_workout" in str(first_workout.get("note"))
              and first_workout.get("suggestions") == [t for _, t in hosted.FIRST_PROMPTS], str(first_workout)[:160])
        check("the success page shows the three first asks with copy buttons, the easy run first",
              "Copy this" not in body and body.count("class=first-ask data-id") == 3
              and body.index("easy_run_tomorrow") < body.index("recovery_spin"), body[-600:])
        hosted._ATTEMPTS.clear()
        code, body = await anyio_run(signin, "brandnew@example.com")
        again = re.search(r"/u/([A-Za-z0-9_-]{16,})/mcp", body)
        repeat = await call(again.group(1), "get_connection_status") if again else {}
        check("signing in again doesn't repeat the tip, or the welcome",
              bool(again) and "tip" not in repeat and "welcome" not in repeat)
        check("nor the first-workout offer: once per person", "first_workout" not in repeat)
        sent_before = store.claim_notice("first_workout_hint", "someone-who-sent")
        store.mark_sent_to_watch("someone-who-sent-2")
        check("never for someone who has already sent a workout",
              not hosted._first_workout_due("someone-who-sent-2", "someone-who-sent-2") and sent_before)

        # first_prompt_copied: a known ask from a known page only.
        from starlette.testclient import TestClient as _TC
        with _TC(hosted.build_app()) as tc:
            before = len(SENT)
            tc.post("/connect/first-prompt", data={"id": "recovery_spin", "surface": "connect_page"})
            tc.post("/connect/first-prompt", data={"id": "made_up", "surface": "connect_page"})
            copied = [e for e in SENT[before:] if e["event"] == "first_prompt_copied"]
        check("first_prompt_copied carries the ask's id, and an unknown one isn't counted",
              [e["properties"].get("prompt_id") for e in copied] == ["recovery_spin"], str(copied)[:200])

        # connect_app_clicked (Dec 12): the app link tapped after Garmin's sign-in. Known pages and
        # languages only; anything else sent along is dropped, not passed on.
        iphone = {"user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148 Safari/604.1"}
        with _TC(hosted.build_app()) as tc:
            before = len(SENT)
            answers = [tc.post("/connect/app-link", data=d, headers=iphone).status_code for d in (
                {"surface": "consent", "lang": "ko"},
                {"surface": "official_page", "lang": "en", "email": "a@b.co", "url": "https://x/?code=1"},
                {"surface": "somewhere", "lang": "en"},
                {"surface": "consent", "lang": "fr"},
                {"surface": "consent"},
                {})]
            clicked = [e for e in SENT[before:] if e["event"] == "connect_app_clicked"]
        check("connect_app_clicked counts a known page in a known language, with the device",
              [(e["properties"].get("surface"), e["properties"].get("lang"), e["properties"].get("device"))
               for e in clicked] == [("consent", "ko", "phone"), ("official_page", "en", "phone")], str(clicked)[:300])
        check("and nothing else: no address, no link, no free text, and an unknown page or language isn't counted",
              all(not ({"email", "url", "code", "text", "$ai_generation"} & set(e["properties"])) for e in clicked)
              and all(a == 204 for a in answers) and len(clicked) == 2, str(clicked)[:300])

        # Where people sign up from: the country only, looked up on the server.
        from garmin_mcp import geo
        from starlette.requests import Request as _Req

        class _Table:
            def get(self, address):
                if address.startswith("81."):
                    return {"country": {"iso_code": "GB"}}
                # The npm copy of the table has the code flat.
                return {"country_code": "IE"} if address.startswith("86.") else {}

        geo._reader.cache_clear()
        real_reader = geo._reader
        geo._reader = lambda: _Table()
        try:
            check("a public address gives its country, a private one or rubbish none",
                  geo.country("81.2.69.160") == "GB" and geo.country("86.40.1.1") == "IE" and geo.country("8.8.8.8") is None
                  and geo.country("10.0.0.1") is None and geo.country("not an address") is None)
            scope = {"type": "http", "headers": [(b"fly-client-ip", b"81.2.69.160")], "query_string": b"", "path": "/"}
            props = hosted._with_source(_Req(scope), {"account": "x"})
            check("sign-up events carry the country, never the address",
                  props.get("country") == "GB" and "81.2.69.160" not in str(props), str(props))
        finally:
            geo._reader = real_reader
        check("without a country table, nothing is added and nothing breaks",
              geo.country("81.2.69.160") is None or isinstance(geo.country("81.2.69.160"), str))

        # A run's share image link, as the plan card's Share this run makes it.
        from garmin_mcp import share
        rep = lambda kind, km, took, pace, hr: {"intensity": kind, "distance_km": km, "duration": took, "pace_per_km": pace, "avg_hr": hr}
        threshold_run = {"summary": {
            "name": "Sub-T 3x3km · B1", "type": "running", "start_local": "2026-10-28 06:31:00", "location": "Tower Hamlets",
            "distance_km": 14.1, "duration": "1h 03m 17s", "duration_seconds": 3797, "pace_per_km": "4:29 /km",
            "heart_rate": {"average_bpm": 148}},
            "splits": [rep("warmup", 3.0, "15m 27s", "5:09 /km", 131), rep("interval", 3.0, "12m 09s", "4:03 /km", 157),
                       rep("recovery", 0.29, "1m 30s", "5:10 /km", 150), rep("interval", 3.0, "12m 09s", "4:03 /km", 163),
                       rep("recovery", 0.27, "1m 30s", "5:33 /km", 155), rep("interval", 3.0, "12m 12s", "4:04 /km", 163),
                       rep("cooldown", 1.4, "7m 07s", "5:05 /km", 140)]}
        drawn = share.run_payload(threshold_run)
        check("a run's share image has its title without the plan code, its day and place",
              drawn["t"] == "Sub-T 3\u00a0×\u00a03\u00a0km" and drawn["s"] == "Wednesday 28 Oct · Tower Hamlets", str(drawn)[:160])
        check("its four numbers, and the threshold colour",
              drawn["f"] == [["14.1", "km"], ["1:03:17", "time"], ["4:29", "/km average"], ["148", "bpm average"]] and drawn["c"] == "threshold")
        check("its laps, with the reps marked as the work",
              [l[2] for l in drawn["l"]] == [0, 1, 0, 1, 0, 1, 0] and drawn["l"][1][:2] == [729, 243], str(drawn["l"]))
        check("and the reps line under the chart",
              drawn["n"] == [["c", "Reps at 4:03, 4:03, 4:04 /km · heart rate 157, 163, 163"]], str(drawn["n"]))
        check("an easy run with no laps to speak of is still a share image",
              share.run_payload({"summary": {"name": "Morning Run", "type": "running", "distance_km": 8.2,
                                             "duration_seconds": 2600, "pace_per_km": "5:17 /km"}})["c"] == "easy")
        check("a ride or a swim isn't",
              share.run_payload({"summary": {"type": "road_biking", "distance_km": 40}}) is None
              and share.run_payload({"summary": {"type": "lap_swimming", "distance_km": 2}}) is None)
        # Nov 6: a caption to paste into Strava, as Strava's API can't be used.
        # tests/card_test.js checks the share page builds this same text.
        check("a run off the plan: its name, figures, reps and via daash.run",
              share.run_caption(threshold_run) == ("Sub-T 3 × 3 km\n14.1 km · 1:03:17 · 4:29 /km · 148 bpm\n"
                                                    "Reps at 4:03, 4:03, 4:04 /km · heart rate 157, 163, 163\n\n"
                                                    "via daash.run"), repr(share.run_caption(threshold_run)))
        # Nov 29 (Chris): a Garmin set to miles drew its mile laps as "1.6 km".
        # The words are in miles; the numbers stay km for the page to turn.
        in_mi = share.run_payload(threshold_run, miles=True)
        check("for a Garmin set to miles: the figures in miles, the link marked so",
              in_mi["f"] == [["8.8", "mi"], ["1:03:17", "time"], ["7:13", "/mi average"], ["148", "bpm average"]]
              and in_mi.get("mi") == 1 and "mi" not in drawn, str(in_mi["f"]))
        check("the reps line per mile, the laps and average pace left in km for the page",
              in_mi["n"] == [["c", "Reps at 6:31, 6:31, 6:33 /mi · heart rate 157, 163, 163"]]
              and in_mi["l"] == drawn["l"] and in_mi["a"] == drawn["a"], str(in_mi["n"]))
        check("and its Strava caption in miles",
              share.run_caption(threshold_run, miles=True) == ("Sub-T 3 × 3 km\n8.8 mi · 1:03:17 · 7:13 /mi · 148 bpm\n"
                                                                "Reps at 6:31, 6:31, 6:33 /mi · heart rate 157, 163, 163\n\n"
                                                                "via daash.run"), repr(share.run_caption(threshold_run, miles=True)))
        _planned_mi = share.caption({**in_mi, "pl": {"n": "Sub-T 3 × 3 km", "ty": "threshold", "k": 15.4}})
        check("a planned interval session's reps per mile too",
              "Reps: 6:31 · 6:31 · 6:33 /mi" in _planned_mi and "8.8 mi total" in _planned_mi, _planned_mi)
        # Nov 8: a run that was a session on the plan says what was planned.
        week_plan = {"current_plan": {"name": "London build", "starts": "2026-10-12", "ends": "2027-02-28", "weeks_total": 20},
                     "weeks": [{"sessions": [{"date": "2026-10-28", "name": "Sub-T 3x3km", "type": "threshold", "kind": "run",
                                              "planned_km": 15.4, "activity_id": 77, "workout_id": 5}]},
                               {"sessions": [{"date": "2026-11-08", "name": "16km easy", "type": "long", "kind": "run",
                                              "planned_km": 16, "activity_id": 78}]}]}
        workout = {"workoutSegments": [{"workoutSteps": [
            {"type": "ExecutableStepDTO", "stepType": {"stepTypeKey": "warmup"}, "endCondition": {"conditionTypeKey": "time"}, "endConditionValue": 900},
            {"type": "RepeatGroupDTO", "numberOfIterations": 3, "workoutSteps": [
                {"type": "ExecutableStepDTO", "stepType": {"stepTypeKey": "interval"}, "endCondition": {"conditionTypeKey": "distance"},
                 "endConditionValue": 3000, "targetType": {"workoutTargetTypeKey": "pace.zone"},
                 "targetValueOne": 1000 / 240, "targetValueTwo": 1000 / 250},
                {"type": "ExecutableStepDTO", "stepType": {"stepTypeKey": "recovery"}, "endCondition": {"conditionTypeKey": "time"}, "endConditionValue": 90}]}]}]}
        planned = share.plan_context(week_plan, 77, workout)
        check("the planned session behind a run: its name, type, km, week and block, and the reps' target",
              planned and planned["n"] == "Sub-T 3 × 3 km" and planned["ty"] == "threshold" and planned["k"] == 15.4
              and planned["w"] == [3, 20] and planned["b"] == "London build" and "4:00" in planned.get("tg", ""), str(planned))
        reps_caption = share.run_caption(threshold_run, planned)
        check("an interval session's caption goes rep by rep, against the target, planned by daash.run",
              reps_caption == ("Sub-T 3 × 3 km · week 3 of 20\nReps: 4:03 · 4:03 · 4:04 /km (target 4:00–4:10)"
                               "\n14.1 km total · 161 bpm on the reps\nEvery rep on target ✓\n\nPlanned by daash.run"), repr(reps_caption))
        long_run = {"summary": {"name": "Afternoon Run", "type": "running", "start_local": "2026-11-08 13:31:00",
                                "device": "Forerunner 265",
                                "distance_km": 16.27, "duration_seconds": 4920, "pace_per_km": "5:02 /km",
                                "heart_rate": {"average_bpm": 139}}}
        long_caption = share.run_caption(long_run, share.plan_context(week_plan, 78))
        check("any other session: the type, week and block, planned against ran, and On plan",
              long_caption == ("Long run · week 4 of 20 · London build\nPlanned: 16 km easy\n"
                               "Ran: 16.3 km · 1:22:00 · 5:02 /km · 139 bpm\nOn plan ✓\n\nPlanned by daash.run"), repr(long_caption))
        short = share.run_caption({"summary": {**long_run["summary"], "distance_km": 11.2}}, share.plan_context(week_plan, 78))
        check("cut short, it doesn't claim to be on plan", "On plan" not in short and short.endswith("Planned by daash.run"), repr(short))
        check("a run that wasn't on the plan has no planned session", share.plan_context(week_plan, 99) is None)
        # Nov 10: Garmin's credit, "Garmin [device model]", under the title of
        # anything shown to others (developer agreement 6.4, brand guidelines).
        check("Garmin's credit: the watch's model when known, Garmin alone when not, never Garmin twice",
              share.attribution("Forerunner 265") == "Garmin Forerunner 265" and share.attribution(None) == "Garmin"
              and share.attribution("Garmin Edge 840") == "Garmin Edge 840" and share.attribution("  ") == "Garmin")
        check("and it rides in the share image's payload", share.run_payload(long_run)["g"] == "Garmin Forerunner 265"
              and share.run_payload(threshold_run)["g"] == "Garmin")
        off_reps = {**threshold_run, "splits": [dict(x, pace_per_km="4:20 /km") if x["intensity"] == "interval" else x
                                                for x in threshold_run["splits"]]}
        check("reps well off the target are counted, not ticked",
              "0 of 3 reps on target" in share.run_caption(off_reps, planned), share.run_caption(off_reps, planned))
        check("a run started from a watch workout loses the place Garmin puts before its name",
              share.run_payload({"summary": {"name": "Tower Hamlets - Benchmark 5x1km · B1", "type": "running",
                                             "location": "Tower Hamlets", "distance_km": 10.75,
                                             "duration_seconds": 3036}})["t"] == "Benchmark 5\u00a0×\u00a01\u00a0km")
        check("no caption for a ride", share.run_caption({"summary": {"type": "road_biking", "distance_km": 40}}) is None)

        # The Monday email: what it says, from the plan card's own answer.
        from datetime import date as _day
        from garmin_mcp import weekly
        monday = _day(2026, 10, 26)
        plan_answer = {"source": "calendar", "weeks": [
            {"starts": "2026-10-19", "planned": 2, "done": 2, "run_km": 61.8, "sessions": []},
            {"starts": "2026-10-26", "sessions": [
                {"date": "2026-10-27", "name": "11km easy", "type": "easy", "status": "ahead", "planned_km": 11},
                {"date": "2026-10-28", "name": "Sub-T 3x3km · B1", "type": "threshold", "status": "ahead", "planned_km": 15.4},
                {"date": "2026-11-01", "name": "Long 19km w 4x2km sub-T · B1", "type": "long", "status": "ahead", "planned_km": 18.8},
            ]}]}
        said = weekly.summary(plan_answer, monday)
        check("the Monday email says how last week went and names the week's key session",
              said["last_week"] == "Every planned session done, 61.8 km run"
              and [{k: x[k] for k in ("day", "name", "km")} for x in said["key_sessions"]]
              == [{"day": "Wednesday", "name": "Sub-T 3 × 3 km", "km": "15.4"},
                  {"day": "Sunday", "name": "Long 19 km w 4 × 2 km sub-T", "km": "18.8"}]
              and said["this_week"] == {"sessions": 3, "km": "45.2"}, str(said))
        subject, text, page_html = weekly.compose(said, "https://example.test/stop")
        check("its subject is the week's key sessions, and it ends with a way to stop",
              subject == "Sub-T 3 × 3 km on Wednesday" and "key session of the week" in text
              and "<li" not in page_html and "<strong>Sub-T 3 × 3 km</strong>" in page_html and "Ask Daash" in text and "Claude or ChatGPT" not in text and "https://example.test/stop" in text
              and "How's my training going this week?" in text and "Stop these emails" in page_html, subject)
        check("it lays out the whole week, rest days too, without repeating a distance the name says",
              "Mon  Rest" in text and "Tue  11 km easy\n" in text and "Wed  Sub-T 3 × 3 km (15.4 km)" in text
              and "This week · 45.2 km" in text and "Your week:" not in text, text)
        # Dec 5: a Garmin set to miles gets the week's email in miles, subject, text and page; units unreadable, as written.
        real_as_person = hosted._as_person
        try:
            hosted._as_person = lambda token, fn, *a: True
            mi_subject, mi_text, mi_page = hosted._in_their_miles("tok", subject, text, page_html)
            hosted._as_person = lambda token, fn, *a: False
            same = hosted._in_their_miles("tok", subject, text, page_html)
            hosted._as_person = lambda token, fn, *a: (_ for _ in ()).throw(RuntimeError("no Garmin"))
            unread = hosted._in_their_miles("tok", subject, text, page_html)
        finally:
            hosted._as_person = real_as_person
        check("the week's email for a Garmin set to miles says miles: its subject, its week, its distances",
              mi_subject == "Sub-T 3 × 1.9 mi on Wednesday" and "Wed  Sub-T 3 × 1.9 mi (9.6 mi)" in mi_text
              and "This week · 28.1 mi" in mi_text and "km" not in mi_text.replace("Sub-T", "") and " km" not in mi_page
              and mi_page != page_html, mi_text[:700])
        check("and as written for a km person, or when their units can't be read",
              same == (subject, text, page_html) and unread == (subject, text, page_html))
        _s, lone_text, lone_page = weekly.compose(said, "x", "Claude", in_crew=False)
        check("someone in no crew is asked to start one, by a link that asks Daash for them",
              "Start a Daash crew" in lone_text and "Start a crew</a>" in lone_page
              and "Start%20a%20Daash%20crew" in lone_page and "Start a Daash crew" not in text, lone_text[-500:])
        _s, _t, claude_page = weekly.compose(said, "x", "Claude")
        check("the email asks for feedback by reply, in both versions",
              "Just reply to this email" in text and "Just reply to this email" in page_html)
        check("and its button opens the app they use, with the question typed in",
              "https://claude.ai/new?q=Ask%20Daash" in claude_page and "chatgpt.com" not in claude_page
              and "in Claude</a>" in claude_page)
        block_said = weekly.summary({**plan_answer, "completion_percent": 90, "current_plan": {
            "goal": "Base block (Norwegian singles style): 4 weeks", "week": 3, "weeks_total": 4}}, monday)
        block_subject, block_text, _p = weekly.compose(block_said, "x")
        check("with a block running it says where in the block, under the opening sentence",
              block_subject == "Sub-T 3 × 3 km on Wednesday"
              and "\n\nBase block (Norwegian singles style) · week 3 of 4 · 90% of sessions done so far\n\n" in block_text
              and not block_text.startswith("Based in part"), block_text[:300])
        # Nov 10: Garmin's API brand guidelines ask for its credit on insights
        # drawn from its data; the plan's answer carries the watch.
        credited = weekly.summary({**plan_answer, "credit": "Garmin Forerunner 265"}, monday)
        _cs, credited_text, credited_page = weekly.compose(credited, "x")
        check("the Monday email's Garmin credit, naming the watch, sits in the footer in text and html, unchanged",
              not credited_text.startswith("Based in part")
              and "Based in part on data from your Garmin Forerunner 265.\nYou get this because" in credited_text
              and "Based in part on data from your Garmin Forerunner 265.<br>You get this because" in credited_page
              and credited_page.index("Garmin Forerunner 265") > credited_page.index("Ask Daash"))
        # One thing last week showed, from the card's own numbers.
        def _run(day, name, kind, pace, bpm, km, reps=0):
            return {"date": day, "name": name, "type": kind, "kind": "run", "status": "done", "actual_pace": pace,
                    "actual_bpm": bpm, "actual_km": km, "shape": [{"k": "easy", "km": 3}] + [{"k": "work", "km": 1}] * reps}
        earlier = [{"starts": "2026-10-05", "run_km": 47.9, "sessions": [
                       _run("2026-10-07", "11km easy", "easy", "5:09 /km", 134, 10.6),
                       _run("2026-10-10", "9km easy", "easy", "5:10 /km", 134, 9.2)]},
                   {"starts": "2026-10-12", "run_km": 58.7, "sessions": [
                       _run("2026-10-13", "10km easy", "easy", "5:05 /km", 130, 10.2),
                       _run("2026-10-14", "Sub-T 6x1km", "threshold", "4:38 /km", 148, 12.2, 6),
                       _run("2026-10-16", "9km easy", "easy", "5:08 /km", 126, 9.1)]}]
        def _with_last(*sessions, km=61.8):
            return {"source": "calendar", "weeks": earlier + [{"starts": "2026-10-19", "planned": 3, "done": 3,
                                                              "run_km": km, "sessions": list(sessions)}]}
        more_reps = weekly.summary(_with_last(_run("2026-10-22", "Sub-T 8x1km", "threshold", "4:35 /km", 148, 15.1, 8)), monday)
        quicker = weekly.summary(_with_last(_run("2026-10-22", "Sub-T 6x1km", "threshold", "4:30 /km", 146, 12.0, 6)), monday)
        harder = weekly.summary(_with_last(_run("2026-10-22", "Sub-T 6x1km", "threshold", "4:38 /km", 155, 12.0, 6)), monday)
        easier = weekly.summary(_with_last(_run("2026-10-20", "10km easy", "easy", "5:06 /km", 124, 10.1),
                                           _run("2026-10-23", "9km easy", "easy", "5:08 /km", 125, 9.0)), monday)
        bigger = weekly.summary(_with_last(_run("2026-10-20", "10km easy", "easy", "5:06 /km", 130, 10.1),
                                           _run("2026-10-23", "9km easy", "easy", "5:08 /km", 130, 9.0)), monday)
        check("a hard session is held against the last one like it: more reps for the same heart rate",
              more_reps["insight"] == "Thursday's Sub-T 8 × 1 km averaged 148 bpm, the same heart rate as "
              "Sub-T 6 × 1 km the week before, with two more reps.", str(more_reps["insight"]))
        check("or the same session quicker, or with a heart rate worth a look",
              quicker["insight"] == "Thursday's Sub-T 6 × 1 km was 8 s/km quicker than Sub-T 6 × 1 km the week before, "
              "at 2 bpm lower." and "7 higher than" in harder["insight"] and "recovered" in harder["insight"],
              f"{quicker['insight']} | {harder['insight']}")
        check("easy runs at the same pace for fewer beats, or else the biggest week",
              str(easier["insight"]).startswith("Easy runs averaged 124 bpm, 7 lower than the weeks before at the same pace")
              and bigger["insight"] == "Your biggest week of the last three, 3.1 km up on the one before.",
              f"{easier['insight']} | {bigger['insight']}")
        quiet = weekly.summary(_with_last(_run("2026-10-20", "10km easy", "easy", "5:06 /km", 130, 10.1),
                                          _run("2026-10-23", "9km easy", "easy", "5:08 /km", 130, 9.0), km=40), monday)
        check("and when nothing stands out, no insight at all", quiet["insight"] is None, str(quiet["insight"]))
        _s, insight_text, insight_page = weekly.compose(more_reps, "x")
        check("the insight is appended to the last-week sentence",
              "Last week you did 3 of 3, 61.8 km. Thursday's Sub-T 8 × 1 km" in insight_text and "Thursday&#x27;s Sub-T 8 × 1 km" in insight_page)
        log_answer = {"source": "log", "primary": "run", "weeks": [
            {"starts": "2026-10-19", "run_km": 32.5, "runs": 4}, {"starts": "2026-10-26", "run_km": 0, "runs": 0}]}
        said_log = weekly.summary(log_answer, monday)
        check("with no plan it counts the runs and offers one",
              said_log["last_week"] == "4 runs, 32.5 km" and said_log["no_plan"] and not said_log["key_sessions"]
              and "build you a plan" in weekly.compose(said_log, "x")[1], str(said_log))
        check("and with nothing done and nothing planned it says nothing",
              weekly.summary({"source": "log", "weeks": [{"starts": "2026-10-19", "run_km": 0, "runs": 0}]}, monday) is None
              and weekly.summary({"error": "nothing"}, monday) is None)

        # Dec 2: the reworked email. Subject and preheader by what is coming.
        def _sess(day, name, kind, km, status="ahead"):
            return {"date": day, "name": name, "type": kind, "status": status, "planned_km": km}
        def _answer(this, following=(), last=None):
            return {"source": "calendar", "weeks": [
                last or {"starts": "2026-10-19", "planned": 4, "done": 3, "run_km": 40.2, "sessions": []},
                {"starts": "2026-10-26", "sessions": list(this)},
                {"starts": "2026-11-02", "sessions": list(following)}]}
        key_said = weekly.summary(_answer([_sess("2026-10-27", "11km easy", "easy", 11),
                                           _sess("2026-11-01", "Long 18km easy", "long", 18)]), monday)
        check("with a key session: the subject names it and its day, the preheader the week and the next session",
              weekly.subject_for(key_said) == "Long 18 km easy on Sunday"
              and weekly.preheader_for(key_said) == "2 sessions, 29 km. 11 km easy on Tuesday."
              and key_said["next_session"]["name"] == "11 km easy" and key_said["next_key"]["day"] == "Sunday"
              and key_said["next_race"] is None, str(key_said))
        race_week = weekly.summary(_answer([_sess("2026-10-27", "8km easy", "easy", 8)],
                                           [_sess("2026-11-08", "Berlin Marathon", "race", 42.2)]), monday)
        check("a race next week and no key session left: the subject is the race, the preheader the next session first",
              weekly.subject_for(race_week) == "Berlin Marathon is on next Sunday"
              and weekly.preheader_for(race_week) == "8 km easy first. Berlin Marathon is next Sunday."
              and race_week["next_race"]["next_week"] is True, str(race_week))
        race_now = weekly.summary(_answer([_sess("2026-10-27", "8km easy", "easy", 8),
                                           _sess("2026-11-01", "Berlin Marathon", "race", 42.2)]), monday)
        check("a race this week is the key session, and the preheader still names it",
              weekly.subject_for(race_now) == "Berlin Marathon on Sunday"
              and weekly.preheader_for(race_now) == "8 km easy first. Berlin Marathon is Sunday."
              and race_now["next_race"]["next_week"] is False, str(race_now))
        neither = weekly.summary(_answer([_sess("2026-10-27", "8km easy", "easy", 8),
                                          _sess("2026-10-29", "6km easy", "easy", 6)]), monday)
        check("neither: the next session names the subject, and the preheader says how big the week is",
              weekly.subject_for(neither) == "8 km easy on Tuesday"
              and weekly.preheader_for(neither) == "2 sessions, 14 km. 8 km easy on Tuesday."
              and neither["next_key"] is None and neither["next_race"] is None, str(neither))
        check("the preheader is hidden in the html and not in the text",
              weekly.preheader_for(neither) in weekly.compose(neither, "x")[2] and "display:none" in weekly.compose(neither, "x")[2]
              and "2 sessions, 14 km. 8 km easy" not in weekly.compose(neither, "x")[1])
        # Only the days still to come.
        wednesday = weekly.summary(_answer([_sess("2026-10-27", "11km easy", "easy", 11, "done"),
                                            _sess("2026-10-28", "Sub-T 3x3km", "threshold", 15.4, "today"),
                                            _sess("2026-11-01", "Long 18km easy", "long", 18)]), _day(2026, 10, 28))
        check("the table starts today: no days that have passed, rest days still to come kept, km is what's left",
              [d["day"] for d in wednesday["schedule"]] == ["Wed", "Thu", "Fri", "Sat", "Sun"]
              and wednesday["this_week"] == {"sessions": 2, "km": "33.4"}
              and weekly.compose(wednesday, "x")[1].count("Rest") == 3
              and "Mon" not in weekly.compose(wednesday, "x")[1] and "This week · 33.4 km" in weekly.compose(wednesday, "x")[1],
              str(wednesday["schedule"]))
        check("key sessions are bold, others not",
              "<strong>Sub-T 3 × 3 km</strong>" in weekly.compose(wednesday, "x")[2]
              and "<strong>11 km easy" not in weekly.compose(key_said, "x")[2]
              and "<strong>Long 18 km easy</strong>" in weekly.compose(key_said, "x")[2])
        check("the summary carries the next session, the race, last week's km and how many were done",
              (key_said["last_week_km"], key_said["done"], key_said["planned"]) == ("40.2", 3, 4), str(key_said))
        race_text = weekly.compose(race_week, "x")[1]
        check("last week is one sentence, a race next week is mentioned after it, and there are no lists of next week",
              "Last week you did 3 of 4, 40.2 km. Berlin Marathon is next week, on Sunday." in race_text
              and "Next week:" not in race_text and "Next up is 8 km easy on Tuesday." in race_text, race_text[:400])
        check("with no key session the opening names the next session alone",
              weekly.opening(neither) == "Next up is 8 km easy on Tuesday.", weekly.opening(neither))
        check("the Garmin credit is in the footer, and an old email's wording is gone",
              weekly.compose(neither, "x")[1].rstrip().endswith("Stop these emails: x")
              and "Based in part on data from your Garmin." in weekly.compose(neither, "x")[1]
              and "Your week:" not in weekly.compose(neither, "x")[2])
        empty_answer = {"source": "log", "primary": "run", "weeks": [
            {"starts": "2026-10-19", "run_km": 0, "runs": 0}, {"starts": "2026-10-26", "run_km": 0, "runs": 0}]}
        check("someone with no plan and no runs is empty, anyone else or an unread answer is not",
              weekly.is_empty(empty_answer) and not weekly.is_empty(log_answer) and not weekly.is_empty({"error": "x"})
              and not weekly.is_empty(plan_answer) and not weekly.is_empty(None))
        from garmin_mcp import support_mail as _sm
        _posted: list[dict] = []
        _real_request, _real_counted = _sm._request, _sm._counted
        _sm._request, _sm._counted = (lambda method, path, body=None, *a, **k: _posted.append(body)), (lambda kind: None)
        try:
            _sm.send_weekly("a@example.com", "s", "t", "<p>h</p>", "https://x/stop")
            _sm.send_weekly("a@example.com", "s", "t", "<p>h</p>", "https://x/stop", kind="lifecycle")
        finally:
            _sm._request, _sm._counted = _real_request, _real_counted
        check("every weekly send to Resend is tagged with its kind",
              [m["tags"] for m in _posted] == [[{"name": "kind", "value": "weekly"}], [{"name": "kind", "value": "lifecycle"}]],
              str(_posted)[:200])
        e_subject, e_text, e_page = weekly.compose_empty("https://example.test/stop", lambda *a, **k: "https://x/open")
        check("their one email: Your first week in Daash, one button, no Garmin credit",
              e_subject == "Your first week in Daash" and "Get a plan on your watch: https://x/open" in e_text
              and e_page.count("border-radius:10px") == 1 and ">Get a plan on your watch</a>" in e_page
              and "Based in part" not in e_text + e_page and "https://example.test/stop" in e_page, e_text)

        # The workout card: one session, its totals from its steps.
        from garmin_mcp import training_plan as tp

        def _step(order, kind, cond, value, pace=None):
            d = {"stepOrder": order, "type": "ExecutableStepDTO", "stepType": {"stepTypeKey": kind},
                 "endCondition": {"conditionTypeKey": cond}, "endConditionValue": value}
            if pace:
                d.update({"targetType": {"workoutTargetTypeKey": "pace.zone"},
                          "targetValueOne": 1000 / pace[0], "targetValueTwo": 1000 / pace[1]})
            return d
        three_by_three = {"sportType": {"sportTypeKey": "running"}, "workoutSegments": [{"workoutSteps": [
            _step(1, "warmup", "distance", 2000),
            {"stepOrder": 2, "type": "RepeatGroupDTO", "numberOfIterations": 3, "workoutSteps": [
                _step(1, "interval", "distance", 3000, (238, 248)), _step(2, "recovery", "time", 90)]},
            _step(3, "cooldown", "distance", 2000)]}]}
        totals = tp.session_totals(three_by_three, 1000 / 312)
        check("a session's total counts its recoveries, and its time is timed at the runner's easy pace",
              totals == {"km": 13.9, "minutes": 62, "rep": {"label": "Rep pace /km", "value": "3:58\u20134:08"},
                         "estimated": True}, str(totals))
        segs = tp.workout_shape(three_by_three, easy_mps=1000 / 312, timed=True)
        check("its shape carries each part's seconds, recoveries marked as set by time",
              [g["k"] for g in segs] == ["easy", "work", "rec", "work", "rec", "work", "rec", "easy"]
              and segs[1]["secs"] == 729 and segs[2].get("by") == "time"
              and not any("secs" in g for g in tp.workout_shape(three_by_three)), str(segs[:3]))
        # Nov 14: each step classed as the bar is, so the card's and the app's step
        # lists colour a long run's easy running blue and its fast finish amber.
        efforts: list = []
        tp.workout_shape(three_by_three, easy_mps=1000 / 312, efforts=efforts)
        check("each step as written is classed like the bar, a repeat's steps once",
              efforts == ["easy", "work", "rec", "easy"], str(efforts))
        hm_finish = {"sportType": {"sportTypeKey": "running"}, "workoutSegments": [{"workoutSteps": [
            {**_step(1, "interval", "distance", 16000), "targetType": {"workoutTargetTypeKey": "heart.rate.zone"},
             "targetValueOne": 125, "targetValueTwo": 148},
            _step(2, "interval", "distance", 3000, (226, 236)),
            _step(3, "cooldown", "distance", 1000)]}]}
        efforts = []
        tp.workout_shape(hm_finish, easy_mps=1000 / 312, efforts=efforts)
        marked = tp._with_efforts(tp.workout_steps(hm_finish), efforts)
        from garmin_mcp import app as app_mod
        rows = app_mod._step_rows(marked, "long")
        check("a long run with a fast finish: easy, then the finish as work, then the cool-down easy",
              [s.get("effort") for s in marked] == ["easy", "work", "easy"], str(marked))
        check("and the app lists it blue, amber, blue, as its bar draws it",
              [r["colour"] for r in rows] == ["long", "hard", "long"], str(rows))
        check("a step list that doesn't line up with the classes is left as it was",
              tp._with_efforts(tp.workout_steps(hm_finish), ["easy"]) == tp.workout_steps(hm_finish))
        easy_week = {"weeks": [{"starts": "2026-10-19", "sessions": [
            {"date": f"2026-10-{20 + i}", "type": "easy", "kind": "run", "status": "done",
             "actual_pace": pace, "actual_km": 9} for i, pace in enumerate(["5:20 /km", "5:00 /km", "5:10 /km"])]}]}
        check("the runner's easy pace is the middle of their recent easy runs",
              round(tp.easy_speed(easy_week), 3) == round(1000 / 310, 3) and tp.easy_speed({"weeks": []}) is None)
        plan_like = {"current_plan": {"week": 3, "weeks_total": 4}, "weeks": [
            {"starts": "2026-10-26", "done": 1, "planned": 4, "sessions": [
                {"date": "2026-10-26", "name": "Full body", "type": "strength", "kind": "strength", "status": "done"},
                {"date": "2026-10-28", "name": "Sub-T 3x3km · B1", "type": "threshold", "kind": "run",
                 "status": "ahead", "workout_id": 7, "planned_km": 15.4},
                {"date": "2026-10-29", "name": "10km easy", "type": "easy", "kind": "run", "status": "ahead", "planned_km": 10},
                {"date": "2026-10-29", "name": "Upper body add-on", "type": "strength", "kind": "strength", "status": "ahead"},
            ]}]}
        card = tp.session_card(plan_like, "2026-10-28", "2026-10-27", three_by_three,
                               {"was": "Sub-T 3 × 2 km", "same_ends": True})
        check("the card leads with the session, its totals, steps, week and the change",
              card["session"]["name"] == "Sub-T 3 × 3 km" and card["session"]["key"] is True
              and card["totals"]["km"] == 13.9 and card["steps"][1]["kind"] == "repeat"
              and card["week"]["label"] == "Week 3" and len(card["week"]["days"]) == 7
              and card["week"]["days"][2]["type"] == "threshold" and card["change"]["was"] == "Sub-T 3 × 2 km",
              str({k: card.get(k) for k in ("session", "week")})[:400])
        double = tp.session_card(plan_like, "2026-10-29", "2026-10-27", None)
        check("on a day with two, the run leads and the other is named",
              double["session"]["name"] == "10 km easy" and double["also"][0]["name"] == "Upper body add-on",
              str(double.get("also")))
        rest = tp.session_card(plan_like, "2026-10-27", "2026-10-27", None)
        check("a day with nothing is a rest day, with the next session",
              rest.get("rest") is True and rest["next"]["name"] == "Sub-T 3 × 3 km" and "session" not in rest, str(rest))

        mailed: list[tuple] = []
        real_answer = hosted._plan_answer
        hosted._plan_answer = lambda token: plan_answer
        # Nov 9: the weekly email waits for someone's first week. Everyone here
        # connected minutes ago, so they're dated eight days back, except one
        # person who joined yesterday.
        fresh_email = "fresh@example.com"
        store.save_user(session_mod.mask_email(fresh_email), '{"di_token": "x"}',
                        email_hash=store.email_fingerprint(fresh_email), email=fresh_email)
        yesterday = int(time.time() - 86400)
        with store._connect() as _conn:
            _conn.execute("UPDATE users SET created_at = ? WHERE email_hash != ?",
                          (int(time.time() - 8 * 86400), store.email_fingerprint(fresh_email)))
            _conn.execute("UPDATE users SET created_at = ? WHERE email_hash = ?",
                          (yesterday, store.email_fingerprint(fresh_email)))
        try:
            first = hosted.weekly_email_once(monday, send=lambda *a: mailed.append(a), spacing=0)
            again = hosted.weekly_email_once(monday, send=lambda *a: mailed.append(a), spacing=0)
        finally:
            hosted._plan_answer = real_answer
        check("not in someone's first week: who joined yesterday gets nothing yet",
              not any(m[0] == fresh_email for m in mailed), str([m[0] for m in mailed]))
        fresh_token = store.save_user(session_mod.mask_email(fresh_email), '{"di_token": "y"}',
                                      email_hash=store.email_fingerprint(fresh_email), email=fresh_email)
        with store._connect() as _conn:
            kept = _conn.execute("SELECT created_at FROM users WHERE user_token = ?", (fresh_token,)).fetchone()[0]
        check("signing in again keeps when they first joined", kept == yesterday, f"{kept} {yesterday}")
        check("and once their week is done, they're on the list",
              any(r[2] == store.email_fingerprint(fresh_email) for r in store.weekly_recipients(time.time() + 7 * 86400))
              and not any(r[2] == store.email_fingerprint(fresh_email)
                          for r in store.weekly_recipients(time.time() - 7 * 86400)))
        to_news = [m for m in mailed if m[0] == "news@example.com"]
        check("each person with an address gets it once a week, however often it runs",
              first["sent"] >= 1 and again == {"sent": 0, "nothing_to_say": 0, "failed": 0, "held": 0}
              and len(to_news) == 1
              and len({m[0] for m in mailed}) == len(mailed), f"{first} {again}")
        check("with its own unsubscribe link, also in the header mail apps use",
              to_news and "/email/unsubscribe?u=" in to_news[0][4] and to_news[0][4] in to_news[0][2], str(to_news[:1])[:200])

        # Nov 9: Resend allows 100 a day, sign-in codes included, so the email
        # is capped and goes first to whoever is likeliest to open it.
        people = store.weekly_recipients(time.time() - 7 * 86400)
        check("enough people to test the cap with", len(people) >= 3, str(len(people)))
        clicker, idle = people[-1], people[0]

        from datetime import datetime, timedelta, timezone

        def weekly_again(room, answers=None, now=None):
            with store._connect() as _conn:
                _conn.execute("UPDATE users SET weekly_sent = NULL")
                _conn.execute("DELETE FROM weekly_skips")
            hosted._WEEKLY_NOTHING.clear()
            hosted._WEEKLY_SKIPPED.clear()
            out: list[tuple] = []
            hosted._plan_answer = answers or (lambda token: plan_answer)
            try:
                return hosted.weekly_email_once(monday, send=lambda *a: out.append(a), spacing=0, room=room,
                                                now=now), out
            finally:
                hosted._plan_answer = real_answer

        # Dec 2: the event says which email it was; connected with nothing yet gets one note, once.
        before_v = len(SENT)
        weekly_again(100)
        sent_v = [e for e in SENT[before_v:] if e["event"] == "weekly_email_sent"]
        check("weekly_email_sent says it was the reworked email",
              sent_v and all(e["properties"].get("variant") == "v2" for e in sent_v), str(sent_v[:1])[:200])
        before_e = len(SENT)
        empty_answer_job = {"source": "log", "primary": "run", "weeks": [
            {"starts": "2026-10-19", "run_km": 0, "runs": 0}, {"starts": "2026-10-26", "run_km": 0, "runs": 0}]}
        got_empty, out_empty = weekly_again(100, lambda token: empty_answer_job)
        sent_e = [e for e in SENT[before_e:] if e["event"] == "weekly_email_sent"]
        check("people connected with no plan and no runs get Your first week in Daash, sent as the empty variant",
              got_empty["sent"] >= 1 and got_empty["sent"] == len(out_empty) and got_empty["nothing_to_say"] == 0
              and all(m[1] == "Your first week in Daash" and "Based in part" not in m[2] + m[3] for m in out_empty)
              and sent_e and all(e["properties"].get("variant") == "empty" for e in sent_e), str(got_empty))
        got_again, out_again = weekly_again(100, lambda token: empty_answer_job)
        check("and never again: the next week they are left alone",
              got_again["sent"] == 0 and not out_again and got_again["nothing_to_say"] >= 1, str(got_again))
        got_unread, out_unread = weekly_again(100, lambda token: {"error": "Garmin is busy"})
        check("an answer that couldn't be read is not an empty one",
              got_unread["sent"] == 0 and not out_unread, str(got_unread))
        with store._connect() as _conn:
            _conn.execute("DELETE FROM notices WHERE kind = ?", (hosted.WEEKLY_EMPTY_NOTICE,))

        def click(path: str) -> int:
            import http.client
            from urllib.parse import urlsplit
            where = urlsplit(base)
            conn = http.client.HTTPConnection(where.hostname, where.port, timeout=15)
            conn.request("GET", path)
            return conn.getresponse().status

        click_code = await anyio_run(click, hosted.weekly_ask_url(base, clicker[2], "ChatGPT", "week", "2026-10-19")[len(base):])
        check("a click through from the email is remembered", click_code == 302
              and store.weekly_standing()[clicker[2]][2] == "2026-10-19", str(click_code))

        # Nov 16: the week's email is spread over the weekdays within Resend's
        # free plan (100 a day, 3,000 a month), 20 a day kept for sign-in codes.
        # Who first: connected in the last two weeks, then the most active.
        newcomer, busiest = people[1], people[-1]
        with store._connect() as _conn:
            _conn.execute("UPDATE users SET created_at = ?, last_seen_at = ?", (int(time.time() - 30 * 86400),
                                                                                int(time.time() - 5 * 86400)))
            _conn.execute("UPDATE users SET created_at = ? WHERE email_hash = ?", (int(time.time() - 10 * 86400), newcomer[2]))
            _conn.execute("UPDATE users SET last_seen_at = ? WHERE email_hash = ?", (int(time.time() - 600), busiest[2]))
        people = store.weekly_recipients(time.time() - 7 * 86400)
        before = len(SENT)
        capped, capped_mail = weekly_again(2)
        skipped = [e for e in SENT[before:] if e["event"] == "weekly_email_skipped"]
        sent_events = [e for e in SENT[before:] if e["event"] == "weekly_email_sent"]
        check("room for two: the newcomer first, then whoever used Daash most recently",
              capped["sent"] == 2 and [m[0] for m in capped_mail] == [newcomer[1], busiest[1]]
              and [e["properties"]["priority"] for e in sent_events] == ["new", "active"],
              f"{capped} {[m[0] for m in capped_mail]}")
        check("everyone else is deferred, each logged once as weekly_email_skipped for the daily cap",
              capped["held"] == len(people) - 2 and len(skipped) == len(people) - 2
              and all(e["properties"]["reason"] == "daily_cap" and "email" not in e["properties"]
                      and "account" not in e["properties"] for e in skipped)
              and {e["distinct_id"] for e in skipped} == {analytics.distinct_id(p[2]) for p in people
                                                         if p[2] not in (newcomer[2], busiest[2])},
              f"{capped} {[e['properties'] for e in skipped[:2]]}")
        asked: list[str] = []
        hosted._plan_answer = lambda token: asked.append(token) or plan_answer
        try:
            later = hosted.weekly_email_once(monday, send=lambda *a: capped_mail.append(a), spacing=0, room=0)
        finally:
            hosted._plan_answer = real_answer
        check("with no room left, a later pass sends nothing, reads nobody's week, and doesn't log the same people twice",
              later["sent"] == 0 and not asked and len(capped_mail) == 2
              and len([e for e in SENT[before:] if e["event"] == "weekly_email_skipped"]) == len(people) - 2, str(later))
        # Nov 17: a restart the same morning (a deploy) forgot who had been told,
        # and logged everyone held again. The note is kept in the store now.
        hosted._WEEKLY_SKIPPED.clear()
        restarted = hosted.weekly_email_once(monday, send=lambda *a: capped_mail.append(a), spacing=0, room=0)
        check("after a restart the same day, nobody held is logged again",
              restarted["held"] == len(people) - 2
              and len([e for e in SENT[before:] if e["event"] == "weekly_email_skipped"]) == len(people) - 2,
              str(restarted))
        hosted._plan_answer = lambda token: plan_answer
        try:
            hosted._WEEKLY_SKIPPED.clear()
            nextday = hosted.weekly_email_once(monday + timedelta(days=1), send=lambda *a: capped_mail.append(a),
                                               spacing=0, room=len(people))
        finally:
            hosted._plan_answer = real_answer
        check("the next weekday, the rest get theirs, and nobody gets it twice",
              nextday["sent"] == len(people) - 2 and len(capped_mail) == len(people)
              and len({m[0] for m in capped_mail}) == len(people), f"{nextday}")

        # The day's room: today's weekly allowance, what Resend's daily cap leaves
        # after 20 for codes, and what the month's cap leaves after 20 a day to come.
        with store._connect() as _conn:
            _conn.execute("DELETE FROM email_sends")
        noon = datetime(2026, 11, 16, 12, tzinfo=timezone.utc).timestamp()
        fresh = hosted.weekly_room(noon)
        for _ in range(70):
            store.note_email_sent("code", noon)
        after_codes = hosted.weekly_room(noon)
        for _ in range(30):
            store.note_email_sent("code", noon)
        full = hosted.weekly_room(noon)
        with store._connect() as _conn:
            _conn.execute("DELETE FROM email_sends")
            _conn.execute("INSERT INTO email_sends VALUES ('2026-11-03', 'weekly', 2650)")
        month_end = hosted.weekly_room(noon)
        with store._connect() as _conn:
            _conn.execute("DELETE FROM email_sends")
            _conn.execute("INSERT INTO email_sends VALUES ('2026-11-16', 'weekly', 78)")
        two_left = hosted.weekly_room(noon)
        with store._connect() as _conn:
            _conn.execute("DELETE FROM email_sends")
        check("room: 80 on a fresh day; 10 after 70 sign-in codes; none once codes fill the day; "
              "the month's cap keeps 20 a day for the rest of the month; 2 once 78 weekly have gone",
              (fresh, after_codes, full, month_end, two_left) == (80, 10, 0, 50, 2),
              str((fresh, after_codes, full, month_end, two_left)))
        check("the weekly email goes on weekdays only, by default",
              hosted.WEEKLY_DAYS == (0, 1, 2, 3, 4), str(hosted.WEEKLY_DAYS))
        re_token = store.save_user(session_mod.mask_email(clicker[1]), '{"di_token": "z"}',
                                   email_hash=clicker[2], email=clicker[1])
        with store._connect() as _conn:
            kept_sent, kept_click = _conn.execute(
                "SELECT weekly_sent, weekly_clicked FROM users WHERE user_token = ?", (re_token,)).fetchone()
        check("signing in again keeps the week's email sent and the click",
              kept_sent == monday.isoformat() and kept_click == "2026-10-19", f"{kept_sent} {kept_click}")

        from garmin_mcp import support_mail as _mail
        tried: list[tuple] = []
        real_can, real_send = _mail.can_send, _mail.send_weekly
        _mail.can_send, _mail.send_weekly = (lambda: True), (lambda *a: tried.append(a))
        try:
            news_token = store.tokens_for(store.email_fingerprint("news@example.com"))[-1]
            test_send = await call(news_token, "garmin_official", {"action": "weekly_email"})
        finally:
            _mail.can_send, _mail.send_weekly = real_can, real_send
        check("the preview tool sends someone their own Monday email to try, built from their real plan card",
              (len(tried) == 1 and tried[0][0] == "news@example.com" and test_send.get("subject") == tried[0][1]
               and "/email/unsubscribe?u=" in tried[0][4])
              or "Nothing to say" in str(test_send.get("error", "")), str(test_send)[:300])

        # Update emails: only to people who haven't opted out, and one click
        # (plus a confirm, so a mail scanner can't do it) stops them.
        fingerprint = store.email_fingerprint("news@example.com")
        check("people with an address kept can be emailed",
              ("news@example.com", fingerprint) in store.emailable())
        link = hosted.unsubscribe_url(base, fingerprint)
        code, body = await anyio_run(fetch, link[len(base):])
        check("the unsubscribe link asks before acting",
              code == 200 and "Stop Daash emails" in body
              and ("news@example.com", fingerprint) in store.emailable(), str(code))
        code, body = await anyio_run(post, "/email/unsubscribe", {"u": fingerprint, "s": "0" * 24})
        check("a forged unsubscribe is refused",
              code == 400 and ("news@example.com", fingerprint) in store.emailable(), str(code))
        before = len(SENT)
        sig = store.unsubscribe_signature(fingerprint)
        code, body = await anyio_run(post, "/email/unsubscribe", {"u": fingerprint, "s": sig})
        await asyncio.sleep(0.3)
        check("confirming unsubscribes",
              code == 200 and "unsubscribed" in body
              and all(fp != fingerprint for _, fp in store.emailable()), str(code))
        check("unsubscribing is counted",
              any(e["event"] == "email_unsubscribed" for e in SENT[before:]))
        store.save_user("n***@example.com", json.dumps({"di_token": "news-2"}),
                        email_hash=fingerprint, email="news@example.com")
        check("signing in again keeps the opt-out and the note seen",
              all(fp != fingerprint for _, fp in store.emailable())
              and not store.claim_news(store.tokens_for(fingerprint)[-1], hosted.NEWS_VERSION))
        check("and someone who unsubscribed gets no Monday email",
              all(fp != fingerprint for _, _, fp in store.weekly_recipients()))
        other = store.email_fingerprint("brandnew@example.com")
        one_click = hosted.unsubscribe_url(base, other)[len(base):]
        code, body = await anyio_run(post, one_click, {"List-Unsubscribe": "One-Click"})
        check("a mail app's one-click unsubscribe works on the link itself",
              code == 200 and all(fp != other for _, _, fp in store.weekly_recipients()), str(code))

        # The Monday email's Ask Daash link counts the click, then opens the chat.
        def no_follow(path: str) -> tuple[int, str]:
            import http.client
            from urllib.parse import urlsplit
            where = urlsplit(base)
            conn = http.client.HTTPConnection(where.hostname, where.port, timeout=15)
            conn.request("GET", path)
            r = conn.getresponse()
            return r.status, r.getheader("location") or ""

        ask = hosted.weekly_ask_url(base, other, "ChatGPT", "week", "2026-11-02")
        _s, ask_text, ask_page = weekly.compose(said, "x", "ChatGPT",
                                                lambda app, kind: hosted.weekly_ask_url(base, other, app, kind, "2026-11-02"))
        check("the email's button goes through Daash so the click is counted",
              ask in ask_page.replace("&amp;", "&") and ask in ask_text and "chatgpt.com" not in ask_page, ask_page[-400:])
        before = len(SENT)
        code, location = await anyio_run(no_follow, ask[len(base):])
        await asyncio.sleep(0.3)
        clicked = [e for e in SENT[before:] if e["event"] == "weekly_email_clicked"]
        check("and it opens ChatGPT with the question typed",
              code == 302 and location == weekly.ask_link("ChatGPT", "week") and location.startswith("https://chatgpt.com/?q="),
              f"{code} {location}")
        check("the click is recorded with the app, the question and the week",
              len(clicked) == 1 and clicked[0]["distinct_id"] == analytics.distinct_id(other)
              and {k: clicked[0]["properties"].get(k) for k in ("app", "question", "week")}
              == {"app": "ChatGPT", "question": "week", "week": "2026-11-02"}, str(clicked)[:300])
        before = len(SENT)
        code, location = await anyio_run(no_follow, f"/email/ask?u={other}&s={'0' * 24}&a=evil&q=plan&w=x")
        await asyncio.sleep(0.3)
        check("a link that isn't genuine still opens the chat, uncounted, and only Claude or ChatGPT",
              code == 302 and location == weekly.ask_link("Claude", "plan")
              and not any(e["event"] == "weekly_email_clicked" for e in SENT[before:]), f"{code} {location}")

        def with_agent(path: str, agent: str) -> tuple[int, str, str]:
            import http.client
            from urllib.parse import urlsplit
            where = urlsplit(base)
            conn = http.client.HTTPConnection(where.hostname, where.port, timeout=15)
            conn.request("GET", path, headers={"user-agent": agent})
            r = conn.getresponse()
            return r.status, r.getheader("location") or "", r.read().decode()

        iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1"
        mac = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/141.0 Safari/537.36"
        claude_ask = hosted.weekly_ask_url(base, other, "Claude", "plan", "2026-11-02")[len(base):]
        before = len(SENT)
        code, location, body = await anyio_run(with_agent, claude_ask, iphone)
        await asyncio.sleep(0.3)
        check("on a phone, the Claude link copies the question and opens the Claude app, the browser a tap away",
              code == 200 and 'href="claude://"' in body and "clipboard.writeText" in body
              and "Ask Daash: Build me a training plan" in body and "claude.ai/new?q=" in body, f"{code} {location} {body[:200]}")
        phone_click = [e for e in SENT[before:] if e["event"] == "weekly_email_clicked"]
        check("and the click says it came from a phone",
              phone_click and phone_click[0]["properties"].get("device") == "phone", str(phone_click)[:200])
        code, location, _b = await anyio_run(with_agent, claude_ask, mac)
        check("on a computer it still goes straight to Claude with the question typed",
              code == 302 and location == weekly.ask_link("Claude", "plan"), f"{code} {location}")
        code, location, _b = await anyio_run(with_agent, hosted.weekly_ask_url(base, other, "ChatGPT", "week", "2026-11-02")[len(base):], iphone)
        check("and ChatGPT on a phone is unchanged", code == 302 and location.startswith("https://chatgpt.com/?q="), f"{code} {location}")

        # Nov 16: the weekly email leads into the Daash app. The button opens the
        # week, each day opens that day, the chat is a smaller link under it,
        # and every link says it came from the weekly email and which link it was.
        other_token = store.tokens_for(other)[-1]
        subject16, text16, page16 = hosted.weekly_message(base, other_token, other, said, "2026-10-26")
        links16 = [u.replace("&amp;", "&") for u in re.findall(r'href="([^"]+)"', page16)]
        app_links = [u for u in links16 if "/email/open?" in u]
        ask_links = [u for u in links16 if "/email/ask?" in u]
        button16 = next((u for u in app_links if "link=primary_button" in u), "")
        check("the one button reads See this week in the app, and opens the app's week",
              ">See this week in the app</a>" in page16 and button16 and page16.count("border-radius:10px") == 1
              and "See this week in the app: " + button16 in text16, page16[-900:])
        app_named = oauth.app_for_user(other_token)
        check("the chat is a smaller link under it, named for their app, or 'your AI' when not known",
              (f"Ask about it in {app_named}" if app_named else "Ask about it in your AI") in page16
              and ask_links and "link=ai_link" in ask_links[0]
              and ("a=choose" in ask_links[0]) == (app_named is None), f"{app_named} {ask_links[:1]}")
        day_links = [u for u in app_links if "link=day_row" in u]
        check("each day of the week opens that day: its session, or the week on a rest day",
              len({re.search(r"&d=([\d-]+)", u).group(1) for u in day_links}) == 7
              and any("v=session" in u for u in day_links) and any("v=session" not in u for u in day_links),
              str(day_links[:3]))
        check("every link into the app or a chat carries utm_source=weekly_email and which link it was, never an address",
              all("utm_source=weekly_email" in u and re.search(r"link=(primary_button|ai_link|day_row)", u)
                  for u in app_links + ask_links)
              and "brandnew@example.com" not in "".join(links16), str(links16[:2]))
        codes16 = {re.search(r"&c=([\w-]+)", u).group(1) for u in app_links}
        check("one single-use sign-in code for the email, shared by its app links, none on the chat link",
              len(codes16) == 1 and not any("&c=" in u for u in ask_links), str(codes16))
        # Nov 17: the code works until midnight in London on the day it's sent,
        # not 15 minutes: two of the first three clicks came after it had gone.
        with store._connect() as _conn:
            expires16 = _conn.execute("SELECT expires_at FROM app_handoffs WHERE code_hash = ?",
                                      (store.token_hash(next(iter(codes16))),)).fetchone()[0]
        check("the email's sign-in link lasts seven days, however late in the day it goes",
              abs(expires16 - (time.time() + 7 * 86400)) < 30 and hosted.weekly_link_lifetime() == 7 * 86400
              and hosted.weekly_link_lifetime(datetime(2026, 11, 17, 23, 30).timestamp()) == 7 * 86400,
              f"{(expires16 - time.time()) / 86400:.2f} days")
        _ns, no_plan_text, no_plan_page = weekly.compose(said_log, "x", "Claude", into_app=lambda *a, **k: "https://x/open",
                                                         ask=lambda a, k: "https://x/ask")
        check("with nothing planned, the button builds a plan in the app and the chat asks for one",
              ">Build a plan in the app</a>" in no_plan_page and "Ask for a plan in Claude" in no_plan_page, no_plan_page[-600:])
        check("the plan and summary read as before", "Last week you did 2 of 2, 61.8 km." in page16 and "This week · 45.2 km" in page16
              and subject16 == weekly.compose(said, "x")[0], subject16)

        before = len(SENT)
        primary = button16[len(base):]
        code, location = await anyio_run(no_follow, primary)
        await asyncio.sleep(0.3)
        opened16 = [e for e in SENT[before:] if e["event"] == "weekly_email_clicked"]
        the_code = codes16.pop()
        check("the button counts the click, then opens the app's week signed in with the code",
              code == 302 and location.endswith(f"/app/#/plan?login={the_code}&week=2026-10-26&source=weekly_email&link=primary_button"),
              f"{code} {location}")
        check("weekly_email_clicked says which link and that it came from the weekly email, no address",
              len(opened16) == 1 and opened16[0]["distinct_id"] == analytics.distinct_id(other)
              and {k: opened16[0]["properties"].get(k) for k in ("link", "utm_source", "week")}
              == {"link": "primary_button", "utm_source": "weekly_email", "week": "2026-10-26"}
              and "brandnew" not in json.dumps(opened16), str(opened16))
        session_day = next(u for u in day_links if "v=session" in u)
        rest_day = next(u for u in day_links if "v=session" not in u)
        _c, to_session = await anyio_run(no_follow, session_day[len(base):])
        _c, to_rest = await anyio_run(no_follow, rest_day[len(base):])
        sday = re.search(r"&d=([\d-]+)", session_day).group(1)
        rday = re.search(r"&d=([\d-]+)", rest_day).group(1)
        check("a day with a session opens that session; a rest day, the week with the day picked out",
              to_session.endswith(f"/app/#/session/{sday}?login={the_code}&from=plan&source=weekly_email&link=day_row")
              and to_rest.endswith(f"/app/#/plan?login={the_code}&week=2026-10-26&focus={rday}&source=weekly_email&link=day_row"),
              f"{to_session} {to_rest}")
        before = len(SENT)
        _c, forged16 = await anyio_run(no_follow, primary.replace("&s=", "&s=0"))
        _c, odd16 = await anyio_run(no_follow, primary.replace(f"&c={the_code}", "&c=<script>"))
        await asyncio.sleep(0.3)
        check("a link that isn't genuine opens the app uncounted and unsigned; a mangled code is dropped",
              forged16.endswith("/app/") and "#" not in forged16 and "login=" not in odd16 and "<script>" not in odd16
              and len([e for e in SENT[before:] if e["event"] == "weekly_email_clicked"]) == 1, f"{forged16} {odd16}")
        before = len(SENT)
        code, location, body = await anyio_run(with_agent, f"/email/ask?u={other}&s={store.unsubscribe_signature(other)}"
                                               f"&a=choose&q=week&w=2026-10-26&link=ai_link&utm_source=weekly_email", mac)
        await asyncio.sleep(0.3)
        asked16 = [e for e in SENT[before:] if e["event"] == "weekly_email_clicked"]
        check("'your AI' opens a page with both chats, and the click says ai_link from the weekly email",
              code == 200 and "Ask in Claude" in body and "Ask in ChatGPT" in body and asked16
              and asked16[0]["properties"].get("link") == "ai_link"
              and asked16[0]["properties"].get("utm_source") == "weekly_email", f"{code} {asked16}")

        # A card answer carries the link the card reports back to once it has
        # drawn, so a card sent and never shown can be counted.
        erin_hash = store.email_fingerprint("erin@example.com")
        erin = store.save_user("e***@example.com", json.dumps({"di_token": "erin"}),
                               email_hash=erin_hash, email="erin@example.com")
        os.environ["GARMIN_MCP_BASE_URL"] = base
        try:
            before = len(SENT)
            plan_answer = await call(erin, "get_plan")
            await asyncio.sleep(0.3)
            link = plan_answer.get("_card", "")
            sent = [e for e in SENT[before:] if e["event"] == "card_sent"]
            check("a plan answer carries the card's report-back link, and the sending is counted",
                  link.startswith(f"{base}/card/seen?u={erin_hash}&") and len(sent) == 1
                  and sent[0]["properties"]["tool"] == "get_plan" and f"v={sent[0]['properties']['view']}" in link
                  and erin not in link, f"{link} {sent}")
            day_answer = await call(erin, "get_daily_summary", {"date": "2026-09-22"})
            check("an answer without a card carries no link", "_card" not in day_answer)
        finally:
            os.environ.pop("GARMIN_MCP_BASE_URL", None)

        def post_text(url: str, body: str) -> int:
            import urllib.request
            req = urllib.request.Request(url, data=body.encode(), headers={"content-type": "text/plain;charset=UTF-8"})
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status

        before = len(SENT)
        code = await anyio_run(post_text, link, json.dumps(
            {"card": "plan", "ok": True, "ms": 1840, "host": "Claude 1.0 android dark inline", "steps": "page > init sent"}))
        await asyncio.sleep(0.3)
        shown = [e for e in SENT[before:] if e["event"] == "card_shown"]
        check("the card's report is recorded against the person, with the app and how long it took",
              code == 204 and len(shown) == 1 and shown[0]["distinct_id"] == analytics.distinct_id(erin_hash)
              and {k: shown[0]["properties"].get(k) for k in ("card", "ok", "seconds", "app")}
              == {"card": "plan", "ok": True, "seconds": 1.8, "app": "Claude 1.0 android dark inline"}, str(shown)[:300])
        before = len(SENT)
        forged = link.rsplit("&s=", 1)[0] + "&s=" + "0" * 16
        code = await anyio_run(post_text, forged, json.dumps({"ok": False}))
        code_junk = await anyio_run(post_text, link, "not json")
        await asyncio.sleep(0.3)
        shown = [e for e in SENT[before:] if e["event"] == "card_shown"]
        check("a forged link records nothing, and a garbled report still counts as not drawn",
              code == 204 and code_junk == 204 and len(shown) == 1 and shown[0]["properties"]["ok"] is False, str(shown)[:300])
        # Nov 6: Open in Daash on a card, counted when tapped, apart from the card drawing.
        before = len(SENT)
        code = await anyio_run(post_text, link, json.dumps({"card": "plan", "tap": "open_in_daash", "opened": True, "host": "ChatGPT"}))
        code_other = await anyio_run(post_text, link, json.dumps({"card": "plan", "tap": "anything_else", "ok": True}))
        await asyncio.sleep(0.3)
        tapped = [e for e in SENT[before:] if e["event"] == "card_tapped"]
        check("a tap on Open in Daash is counted against the person, with whether the link opened, and isn't a card drawn",
              code == 204 and len(tapped) == 1 and tapped[0]["distinct_id"] == analytics.distinct_id(erin_hash)
              and {k: tapped[0]["properties"].get(k) for k in ("card", "tap", "opened", "app")}
              == {"card": "plan", "tap": "open_in_daash", "opened": True, "app": "ChatGPT"}
              and [e["event"] for e in SENT[before:]].count("card_shown") == 1, str(SENT[before:])[:400])
        # Nov 15: the button's wording is an experiment. The card says which
        # variant it drew; card_shown and card_tapped carry it as PostHog's
        # $feature/ property, and a card that drew the button counts as the
        # exposure. Cards without the button (run) aren't in it.
        before = len(SENT)
        await anyio_run(post_text, link, json.dumps({"card": "plan", "ok": True, "button": True, "variant": "see_week"}))
        await anyio_run(post_text, link, json.dumps({"card": "plan", "tap": "open_in_daash", "opened": True, "variant": "see_week"}))
        await anyio_run(post_text, link, json.dumps({"card": "run", "ok": True, "variant": "see_week"}))
        await anyio_run(post_text, link, json.dumps({"card": "session", "ok": True, "button": True, "variant": "made_up"}))
        await asyncio.sleep(0.3)
        got = [(e["event"], e["properties"].get("card"), e["properties"].get("$feature/app-button-copy"),
                e["properties"].get("$feature_flag_response")) for e in SENT[before:]]
        check("the variant rides on card_shown and card_tapped, with one exposure for the card that drew the button",
              got == [("$feature_flag_called", None, "see_week", "see_week"), ("card_shown", "plan", "see_week", None),
                      ("card_tapped", "plan", "see_week", None), ("card_shown", "run", None, None),
                      # A variant the card can't have drawn: the one worked out for them.
                      ("$feature_flag_called", None, "control", "control"), ("card_shown", "session", "control", None)],
              str(got))
        # The variant comes from PostHog's flags endpoint, an hour at a time,
        # and anything going wrong is the control.
        asked = []

        def flags_answer(who):
            asked.append(who)
            return {"flags": {"app-button-copy": {"enabled": True, "variant": "move_edit"}}}

        def flags_down(who):
            raise OSError("down")

        real_fetch = analytics._fetch_flags
        analytics._FLAGS.clear()
        try:
            analytics._fetch_flags = flags_answer
            first_v = analytics.flag_variant("app-button-copy", erin_hash)
            second_v = analytics.flag_variant("app-button-copy", erin_hash)
            bound = garmin_server.official.use(erin)
            try:
                week_button, run_button = garmin_server.app_button(week=True), garmin_server.app_button()
            finally:
                garmin_server.official.reset(bound)
            analytics._fetch_flags = flags_down
            down_v = analytics.flag_variant("app-button-copy", "someone-else")
        finally:
            analytics._fetch_flags = real_fetch
        check("the flag is asked of PostHog once an hour per person, by the id the events use",
              first_v == second_v == "move_edit" and asked == [analytics.distinct_id(erin_hash)], str((first_v, second_v, asked)))
        check("and the card's button reads that variant's words",
              week_button == {"label": "Move or edit your runs", "variant": "move_edit"}
              and run_button == {"label": "Move or edit this run", "variant": "move_edit"}, str((week_button, run_button)))
        check("PostHog not answering is the control", down_v == "control", down_v)
        analytics._FLAGS.clear()
        # Someone on Garmin's official API alone is told how to get their full
        # history, by way of a link that counts the click.
        os.environ["GARMIN_MCP_BASE_URL"] = base
        offer = garmin_server._export_offer()
        os.environ.pop("GARMIN_MCP_BASE_URL", None)
        before = len(SENT)
        code, location = await anyio_run(no_follow, "/garmin-export")
        await asyncio.sleep(0.3)
        check("the export suggestion links through Daash, which counts the click and goes on to Garmin",
              f"{base}/garmin-export" in offer and "summarizedActivities.json" in offer
              and "Export CSV" in offer and "scroll down" in offer
              and code == 302 and location == garmin_server.GARMIN_EXPORT
              and [e["event"] for e in SENT[before:]] == ["garmin_export_clicked"]
              and garmin_server._export_offer().count(garmin_server.GARMIN_EXPORT) == 1, f"{code} {location} {offer}")
        os.environ["GARMIN_MCP_BASE_URL"] = base
        meanwhile = garmin_server._official_meanwhile()
        os.environ.pop("GARMIN_MCP_BASE_URL", None)
        before = len(SENT)
        code, location = await anyio_run(no_follow, "/garmin-activities")
        await asyncio.sleep(0.3)
        check("an empty day one on Garmin's page leads with the activities CSV, its click counted on the way to Garmin",
              f"{base}/garmin-activities" in meanwhile and "Export CSV" in meanwhile
              and meanwhile.index("CSV") < meanwhile.index("workout")
              and code == 302 and location == garmin_server.GARMIN_ACTIVITIES
              and [(e["event"], e["properties"].get("via")) for e in SENT[before:]] == [("garmin_export_clicked", "csv")],
              f"{code} {location} {SENT[before:]}")

        # Before its answer arrives a card says it opened, or that it is
        # still waiting, to an address written into it, naming no one.
        os.environ["GARMIN_MCP_BASE_URL"] = base
        served = garmin_server._with_opened_address("<html><script>x()</script><script>y()</script>")
        os.environ.pop("GARMIN_MCP_BASE_URL", None)
        check("the hosted view is told where to say it opened, before its own script, and only there",
              served.index(f'"{base}/card/opened"') < served.index("x()") and served.count("__DAASH_CARD_OPENED__") == 1
              and garmin_server._with_opened_address("<script>x()</script>") == "<script>x()</script>", served)
        before = len(SENT)
        codes = [await anyio_run(post_text, f"{base}/card/opened", json.dumps(b)) for b in (
            {"card": "plan", "stage": "opened", "ms": 40},
            {"card": "plan", "stage": "waiting", "ms": 8000, "host": "ClaudeAndroid 1.2 mobile", "steps": "page > init sent"},
            {"card": "plan", "stage": "elsewhere"})]
        await asyncio.sleep(0.3)
        early = [(e["event"], e["distinct_id"], e["properties"].get("seconds"), e["properties"].get("app")) for e in SENT[before:]]
        check("an opened card and one still waiting are counted for no one, anything else not at all",
              codes == [204, 204, 204] and early == [("card_opened", "anonymous", 0.0, None),
                                                    ("card_waiting", "anonymous", 8.0, "ClaudeAndroid 1.2 mobile")], str(early))

        # A chat app fetching a card's view is noted for no one, at once, and
        # an older address is noted as such.
        before = len(SENT)
        older = garmin_server.PLAN_VIEW.rsplit("/", 1)[0] + "/0000000000"
        async with streamable_http_client(f"{base}/u/{erin}/mcp") as (r, w):
            async with ClientSession(r, w) as sess:
                await sess.initialize()
                started = time.perf_counter()
                current = await sess.read_resource(garmin_server.PLAN_VIEW)
                took = time.perf_counter() - started
                kept = await sess.read_resource(older)
        await asyncio.sleep(0.3)
        reads = [(e["distinct_id"], e["properties"].get("card"), e["properties"].get("older_address"))
                 for e in SENT[before:] if e["event"] == "card_view_read"]
        check("fetching a card's view is counted for no one, the older address as such, and served as before",
              reads == [("anonymous", "plan", None), ("anonymous", "plan", True)]
              and "Loading your plan" in current.contents[0].text and "Loading your plan" in kept.contents[0].text
              and took < 1.0, f"{reads} {took:.2f}s")

        # Bart's friends, named only in a secret, get a PostHog profile marked
        # friend; nobody else gets a profile at all.
        os.environ["GARMIN_MCP_FRIENDS"] = " Erin@Example.com , someone@example.com"
        analytics.forget_friends()
        try:
            before = len(SENT)
            analytics.capture("friend_check", erin_hash, {"$process_person_profile": False})
            analytics.capture("friend_check", store.email_fingerprint("stranger@example.com"), {})
            analytics.capture("friend_check", None, {})
            await asyncio.sleep(0.3)
        finally:
            os.environ.pop("GARMIN_MCP_FRIENDS", None)
            analytics.forget_friends()
        seen = [(e["properties"]["$process_person_profile"], e["properties"].get("$set")) for e in SENT[before:]
                if e["event"] == "friend_check"]
        check("a friend's events build a profile marked friend, anyone else's none",
              seen == [(True, {"friend": True}), (False, None), (False, None)], str(seen))
        # A machine up for under a minute (a fresh CI runner) has a monotonic
        # clock below the refresh interval: the first read must still happen.
        os.environ["GARMIN_MCP_FRIENDS"] = "erin@example.com"
        analytics.forget_friends()
        analytics._FRIENDS["set"] = frozenset()
        real_monotonic, analytics.time.monotonic = analytics.time.monotonic, lambda: 5.0
        try:
            young = analytics._friends()
        finally:
            analytics.time.monotonic = real_monotonic
            os.environ.pop("GARMIN_MCP_FRIENDS", None)
            analytics.forget_friends()
        check("friends are read on a machine that has only just started", erin_hash in young, str(young))
        # Friends named from a chat, with no secret to edit.
        named = garmin_server._friends_action("add_friends", " Bob@Example.com, not-an-address , carol@example.com")
        again = garmin_server._friends_action("add_friends", "bob@example.com")
        before = len(SENT)
        analytics.capture("friend_check", store.email_fingerprint("bob@example.com"), {})
        await asyncio.sleep(0.3)
        marked = [e["properties"].get("$set") for e in SENT[before:] if e["event"] == "friend_check"]
        gone = garmin_server._friends_action("remove_friends", "carol@example.com")
        check("friends are added from a chat, once each, marked at once, and removed the same way",
              named.get("added") == 2 and again.get("added") == 0 and named["count"] == 2
              and marked == [{"friend": True}] and gone.get("removed") == 1 and gone["count"] == 1
              and "bob@example.com" not in str(named) and garmin_server._friends_action("add_friends", "").get("error"),
              f"{named} {again} {marked} {gone}")
        garmin_server._friends_action("remove_friends", "bob@example.com")

        # A long plan: the runs whose distance wasn't read are counted per
        # week, so the card draws them as still to read, not as empty.
        marked = garmin_server._mark_unread({"weeks": [
            {"sessions": [{"kind": "run", "planned_km": 10, "workout_id": 1}]},
            {"sessions": [{"kind": "run", "planned_km": None, "workout_id": 2},
                          {"kind": "strength", "planned_km": None, "workout_id": 3},
                          {"kind": "run", "planned_km": None, "workout_id": 4}]},
        ]}, {1: 10000.0})
        check("a long plan's weeks not read yet are marked so, strength aside",
              "unread" not in marked["weeks"][0] and marked["weeks"][1]["unread"] == 2, str(marked))

        # Most of a long plan's runs say their distance in their name, so a
        # week not read yet is drawn from that meanwhile rather than dashed
        # (Oct 30: 24 weeks to London looked like only a few were booked).
        from garmin_mcp import training_plan as _tp
        check("a run's distance is read from its name, reps and all",
              [_tp.km_from_name(n) for n in ("Long 26km w 12km MP \u00b7 MAR", "VO2 5x1.2km", "Threshold 2x6km",
                                             "10k easy", "Tune-up half", "London Marathon", "Half marathon check",
                                             "Parkrun tune-up", "6 mile easy", "Recovery jog")]
              == [26.0, None, None, 10.0, 21.1, 42.2, 21.1, 5.0, 9.7, None])
        guessed = garmin_server._mark_unread({"phases": [{"label": "Base", "from_week": 1, "to_week": 3}], "weeks": [
            {"week": 1, "planned_km": 10, "sessions": [{"kind": "run", "planned_km": 10, "workout_id": 1, "phase": "Base"}]},
            {"week": 2, "sessions": [{"kind": "run", "name": "Long 32km", "workout_id": 5},
                                     {"kind": "run", "name": "VO2 5x1km", "workout_id": 6}]},
            {"week": 3, "sessions": [{"kind": "run", "name": "Recovery", "workout_id": 7}]},
            {"week": 4, "sessions": [{"kind": "run", "planned_km": 8, "workout_id": 8, "phase": "Taper"}]},
        ]}, {1: 10000.0, 8: 8000.0})
        w2, w3 = guessed["weeks"][1], guessed["weeks"][2]
        check("a week not read yet takes its runs' distances from their names, and only the rest stay dashed",
              w2.get("planned_km") == 32.0 and w2["sessions"][0].get("km_from_name") and w2.get("unread") == 1
              and w3.get("unread") == 1 and not w3.get("planned_km"), str(guessed["weeks"]))
        # A triathlon's weeks are its training time; a running or riding
        # plan's stay its km, a runner's odd spin aside.
        from datetime import date as _pd, timedelta as _pt
        _monday = _tp.monday_of(_pd.today()) + _pt(weeks=1)
        _on = lambda n: (_monday + _pt(days=n)).isoformat()
        tri = [{"date": _on(0), "id": 1, "workoutId": 11, "title": "Swim 2km \u00b7 TRI", "sportTypeKey": "lap_swimming"},
               {"date": _on(1), "id": 2, "workoutId": 12, "title": "Ride 90min \u00b7 TRI", "sportTypeKey": "cycling"},
               {"date": _on(2), "id": 3, "workoutId": 13, "title": "Run 10km \u00b7 TRI", "sportTypeKey": "running"},
               {"date": _on(3), "id": 4, "workoutId": 14, "title": "Gym \u00b7 TRI", "sportTypeKey": "strength_training"}]
        tri_plan = _tp.summarise("TRI", tri, [], _pd.today(), planned_seconds={11: 2400, 12: 5400, 13: 3000, 14: 1800},
                                 planned_metres={11: 2000, 12: 40000, 13: 10000}, weekly_km=True)
        ride_plan = _tp.summarise("RD", [dict(i, sportTypeKey="cycling") for i in tri[:3]], [], _pd.today(),
                                  planned_metres={11: 30000, 12: 40000, 13: 50000}, weekly_km=True)
        check("a triathlon is measured in training time, every session's, a ride plan in ride km, a run plan in run km",
              tri_plan.get("measure") == "time" and tri_plan["weeks"][0].get("planned_min") == 210
              and tri_plan["weeks"][0]["sessions"][1].get("planned_min") == 90
              and ride_plan.get("measure") == "ride_km" and ride_plan["weeks"][0].get("planned_km") == 120.0
              and _tp.plan_focus([{"sportTypeKey": "running"}] * 9 + [{"sportTypeKey": "cycling"}]) == "run"
              and _tp.plan_focus([{"sportTypeKey": "lap_swimming"}] * 3) == "time",
              f"{tri_plan.get('measure')} {tri_plan['weeks'][0]} {ride_plan.get('measure')}")
        check("and a ride's timed steps are counted at riding speed, not running",
              _tp.planned_metres({"sportType": {"sportTypeKey": "cycling"}, "workoutSegments": [{"workoutSteps": [
                  {"endCondition": {"conditionTypeKey": "time"}, "endConditionValue": 3600}]}]}) == 3600 * _tp.RIDE_MPS)
        # Miles: a Garmin set to statute units gets its cards in miles, and
        # a pace may be given per mile.
        from garmin_mcp.workouts import parse_pace as _pp
        _real_call = garmin_server._call
        async def _calls_with(system):
            async def fake(fn):
                return fn(type("Client", (), {"unit_system": system})())
            garmin_server._call = fake
            try:
                return await garmin_server._in_miles()
            finally:
                garmin_server._call = _real_call
        check("a Garmin set to miles is read as miles, metric or unknown as km",
              await _calls_with("statute_uk") and await _calls_with("statute_us")
              and not await _calls_with("metric") and not await _calls_with(None))
        # Nov 29: every answer says miles, not only the card tools' (Chris's
        # km leaked through from get_activities and the like).
        from mcp.types import CallToolResult as _CTR, TextContent as _TC
        async def _units_of(system, structured, error=False):
            async def fake(fn):
                return fn(type("Client", (), {"unit_system": system})())
            garmin_server._call = fake
            try:
                done = await garmin_server._with_units(_CTR(content=[_TC(type="text", text="{}")],
                                                           structuredContent=structured, isError=error))
                return done.structured_content
            finally:
                garmin_server._call = _real_call
        _acts = {"activities": [{"distance_km": 16.4}]}
        check("any answer with data says miles for a Garmin set to miles",
              (await _units_of("statute_us", _acts)).get("units") == "mi"
              and (await _units_of("statute_us", _acts)).get("units_note") == garmin_server.MILES_NOTE)
        check("but not for km, not on an error, and a card's own note isn't doubled",
              "units" not in await _units_of("metric", _acts) and "units" not in await _units_of(None, _acts)
              and "units" not in await _units_of("statute_us", {"error": "x"})
              and (await _units_of("statute_us", {**_acts, "units": "mi", "units_note": "card"}))["units_note"] == "card")
        # Nov 30: Chris's run card still said "6.9 km easy" and "Planned 6.4 km · ran 0.5 km extra".
        from garmin_mcp import share as _share
        check("a run card's written lines are put in miles: distances and per-km paces, not km/h",
              _share.miles_text("6.9 km easy") == "4.3 mi easy"
              and _share.miles_text("Planned 6.4 km \u00b7 ran 0.5 km extra") == "Planned 4 mi \u00b7 ran 0.3 mi extra"
              and _share.miles_text("Ran 0.5 km longer than planned. Averaged 7:08 /km at 113 bpm.")
              == "Ran 0.3 mi longer than planned. Averaged 11:29 /mi at 113 bpm."
              and _share.miles_text("32 km/h and 3 x 1 kmph") == "32 km/h and 3 x 1 kmph"
              and _share.miles_text(None) is None and _share.miles_text("no distance") == "no distance",
              _share.miles_text("Ran 0.5 km longer than planned. Averaged 7:08 /km at 113 bpm."))
        # The app's answers and notifications, whole (Nov 30).
        body = {"verdict": "49 of 66 km \u00b7 on course for 69", "name": "3 x 1 km", "weeks": [{"n": "Long 24 km",
                "sub": "Next week builds to 40 km."}], "n": 3, "speed": "32 km/h"}
        conv = _share.miles_json(body)
        check("a whole answer's sentences are put in miles, and session names are left as written",
              conv["verdict"] == "30.4 of 41 mi \u00b7 on course for 42.9"
              and conv["name"] == "3 x 1 km" and conv["weeks"][0]["n"] == "Long 24 km"
              and conv["weeks"][0]["sub"] == "Next week builds to 24.9 mi." and conv["speed"] == "32 km/h" and conv["n"] == 3
              and body["name"] == "3 x 1 km", conv)
        check("figures that carry the unit once are all converted: 'of', ranges, 'on course for'; never half of them",
              _share.miles_text("20\u201332 km a week") == "12.4\u201319.9 mi a week"
              and _share.miles_text("long runs 16-24 km") == "long runs 9.9-14.9 mi"
              and _share.miles_text("Week 5: 40 km \u2192 32 km.") == "Week 5: 24.9 mi \u2192 19.9 mi."
              and _share.miles_text("on course for 69") == "on course for 69"
              and _share.miles_text("12 of 15 km") == "7.5 of 9.3 mi",
              [_share.miles_text(t) for t in ("20\u201332 km a week", "long runs 16-24 km", "12 of 15 km")])
        check("a pace window is converted at both ends, not just the one that carries the unit",
              _share.miles_text("4:05\u20134:15 /km") == "6:34\u20136:50 /mi"
              and _share.miles_text("4:05-4:15 /km") == "6:34-6:50 /mi"
              and _share.miles_text("Averaged 7:08 /km") == "Averaged 11:29 /mi",
              [_share.miles_text(t) for t in ("4:05\u20134:15 /km", "4:05-4:15 /km")])
        check("a pace said in words, 'around 5:04 per km', goes per mile too",
              _share.miles_text("Pace by distance, around 5:04 per km") == "Pace by distance, around 8:09 per mile",
              _share.miles_text("around 5:04 per km"))
        from garmin_mcp import app as _app
        _tok = _app.use_app_miles(True)
        try:
            miles_out = json.loads(_app._json({"line": "Planned 6.4 km"}).body)
        finally:
            _app.reset_app_miles(_tok)
        check("the app's answers follow the flag, and only when it is set",
              miles_out == {"line": "Planned 4 mi"} and json.loads(_app._json({"line": "Planned 6.4 km"}).body) == {"line": "Planned 6.4 km"},
              miles_out)
        _real = (hosted.store.token_for_owner, hosted._as_person)
        try:
            hosted.store.token_for_owner = lambda owner: "tok"
            msg = {"title": "Counted your 7.8 km as today's Easy 12 km", "body": "48 of 57 km", "url": "/x"}
            hosted._as_person = lambda tok, fn, *a: True
            sent_miles = hosted._in_their_units("o", msg)
            hosted._as_person = lambda tok, fn, *a: False
            sent_km = hosted._in_their_units("o", msg)
            def boom(*a):
                raise RuntimeError("no units")
            hosted._as_person = boom
            sent_unknown = hosted._in_their_units("o", msg)
        finally:
            hosted.store.token_for_owner, hosted._as_person = _real
        check("a notification is in miles for a Garmin set to miles, and as written for km or when units can't be read",
              "4.8 mi" in sent_miles["title"] and "mi" in sent_miles["body"] and sent_miles["url"] == "/x"
              and sent_km == msg and sent_unknown == msg, (sent_miles, sent_km))
        check("a pace per mile is taken as one",
              round(_pp("8:00/mi")) == 298 and round(_pp("8:00 /mile")) == 298 and _pp("5:00 /km") == 300)
        # Nov 30: "today" on the person's clock. At 00:56 UTC on a Monday it
        # was still Sunday evening for Chris, and his Sunday run read as
        # "yesterday" (Gemini).
        from datetime import datetime as _dt, timezone as _utc, timedelta as _tdz
        from garmin_mcp import clock as _clock
        from garmin_mcp.formatting import parse_date as _parse_day
        _ny = _clock.from_activity({"startTimeLocal": "2026-11-29 08:02:11", "startTimeGMT": "2026-11-29 13:02:09"})
        check("where the watch was is read from an activity's local and UTC starts",
              _ny is not None and _ny.utcoffset(None) == _tdz(hours=-5)
              and _clock.from_activity({"startTimeLocal": "2026-11-29 08:00:00"}) is None
              and _clock.from_activity({"startTimeLocal": "x", "startTimeGMT": "y"}) is None
              and _clock.from_activity({"startTimeLocal": "2026-11-29 08:00:00",
                                        "startTimeGMT": "2026-11-27 08:00:00"}) is None, str(_ny))
        class _At(_dt):  # 00:56 UTC on Monday 30 Nov, when Chris asked
            @classmethod
            def now(cls, tz=None):
                return _dt(2026, 11, 30, 0, 56, tzinfo=_utc.utc).astimezone(tz)
        _real_dt, _real_date = _clock.datetime, _clock.date
        class _Day(_real_date):
            @classmethod
            def today(cls):
                return _real_date(2026, 11, 30)
        _clock.datetime, _clock.date = _At, _Day
        try:
            _t = _clock.use(_ny)
            try:
                _days = (_parse_day("today"), _parse_day("yesterday"), _parse_day(None), _parse_day("+1"))
            finally:
                _clock.reset(_t)
            _t = _clock.use(_clock.named("America/Los_Angeles"))
            try:
                _la = _parse_day("today")
            finally:
                _clock.reset(_t)
            _server_day = _parse_day("today")
        finally:
            _clock.datetime, _clock.date = _real_dt, _real_date
        check("today, yesterday and the default date are the person's own",
              _days == ("2026-11-29", "2026-11-28", "2026-11-29", "2026-11-30") and _la == "2026-11-29",
              str(_days))
        check("and with no zone known it stays the server's day",
              _server_day == "2026-11-30" and _clock.named("Not/AZone") is None and _clock.named(None) is None)
        _real_subs = garmin_server.store.push_subs
        async def _zone_for(token, subs, latest):
            async def no_call(fn):
                raise AssertionError("not asked")
            garmin_server.store.push_subs = lambda: subs
            real_run = garmin_server._run
            garmin_server._run = lambda fn: latest
            garmin_server._ZONES.clear()
            _o = garmin_server.official.use(token)
            try:
                return await garmin_server._user_zone()
            finally:
                garmin_server.official.reset(_o)
                garmin_server.store.push_subs = _real_subs
                garmin_server._run = real_run
                garmin_server._ZONES.clear()
        _owner = garmin_server.store.push_owner("tok-zone")
        _act = [{"startTimeLocal": "2026-11-29 08:00:00", "startTimeGMT": "2026-11-29 13:00:00"}]
        _phone = await _zone_for("tok-zone", [{"owner": _owner, "tz": "Europe/Paris"}], _act)
        _watch = await _zone_for("tok-zone", [{"owner": "someone-else", "tz": "Europe/Paris"}], _act)
        _none = await _zone_for("tok-zone", [], [{"startTimeLocal": "2026-11-29 08:00:00"}])
        check("the phone's zone comes first, then where the watch was, else none",
              str(_phone) == "Europe/Paris" and _watch is not None and _watch.utcoffset(None) == _tdz(hours=-5)
              and _none is None, f"{_phone} {_watch} {_none}")
        _o = garmin_server.official.use(None)
        try:
            check("and a run at home (nobody signed in) keeps the computer's own day",
                  await garmin_server._user_zone() is None)
        finally:
            garmin_server.official.reset(_o)
        between = _tp.phase_spans([
            {"week": 1, "sessions": [{"phase": "Endurance"}]}, {"week": 2, "unread": 3, "sessions": [{}]},
            {"week": 3, "sessions": [{"phase": "Endurance"}]}, {"week": 4, "unread": 2, "sessions": [{}]},
            {"week": 5, "sessions": [{"phase": "Taper"}]}])
        check("a week not read between two weeks of one phase is in it; between two phases it stays blank",
              between == [{"label": "Endurance", "from_week": 1, "to_week": 3}, {"label": "Taper", "from_week": 5, "to_week": 5}],
              str(between))
        # What the card draws, worked out on the server (the redesign).
        plan_answer = {"measure": None, "phases": [{"label": "Base", "from_week": 1, "to_week": 1},
                                                   {"label": "Build", "from_week": 2, "to_week": 3}],
                       "weeks": [
            {"week": 1, "starts": "2026-11-02", "planned_km": 60, "sessions": []},
            {"week": 2, "starts": "2026-11-09", "planned_km": 40, "current": True, "run_km": 49.7,
             "sessions": [{"date": "2026-11-10", "status": "done", "sport": "run", "planned_km": 11},
                          {"date": "2026-11-12", "done_on": "2026-11-11", "status": "done, moved", "sport": "run", "planned_km": 10},
                          {"date": "2026-11-13", "done_on": "2026-11-14", "status": "done, moved", "sport": "run", "planned_km": 9},
                          {"date": "2026-11-14", "status": "skipped", "optional": True, "sport": "run", "planned_km": 5},
                          {"date": "2026-11-15", "status": "ahead", "sport": "run", "planned_km": 18.8, "type": "race",
                           "name": "Parkrun tune-up"}],
             "extra": [{"date": "2026-11-11", "kind": "run", "actual_km": 5.0}]},
            {"week": 3, "starts": "2026-11-16", "planned_km": 70, "sessions": []}]}
        _tp.card_extras(plan_answer, [{"label": "Goal half", "date": "2026-11-21", "target": "1:25"}])
        wk = plan_answer["weeks"][1]
        check("the card's extras: states, a cutback week, phases' short names, this week, races",
              [x["state"] for x in wk["sessions"]] == ["done", "early", "moved", "skipped", "ahead"]
              and wk["extra"][0]["state"] == "extra" and wk.get("cutback")
              and [p["short"] for p in plan_answer["phases"]] == ["Ba", "Bu"]
              and plan_answer["this_week"] == {"week": 2, "unit": "km", "done": 50, "extra": 5, "to_go": 19,
                                               "projected": 69, "planned": 40}
              and [(r["name"], r["tier"], r.get("week")) for r in plan_answer["races"]]
              == [("Parkrun tune-up", "tune", 2), ("Goal half", "goal", 3)],
              str({k: plan_answer.get(k) for k in ("this_week", "races", "phases")}))
        check("a milestone's tier survives the round trip through a workout's notes, and a wrong one is refused",
              _tp.milestones_from_description(_tp.describe("g", "X", _pd(2026, 1, 1), _pd(2026, 2, 1), None,
                  milestones=_tp.check_milestones([{"label": "Big Half", "date": "2026-01-10", "tier": "key"}])))
              == [{"label": "Big Half", "date": "2026-01-10", "tier": "key"}]
              and _raises(lambda: _tp.check_milestones([{"label": "x", "tier": "huge"}])))
        _today = _pd.today()
        _at = lambda n, wid, name: {"date": (_today + _pt(days=n)).isoformat(), "workoutId": wid, "title": name, "sportTypeKey": "running"}
        # The long run and the threshold session in one week, whatever today
        # is (days 30 and 31 straddled two weeks when the suite ran on a Friday).
        _wk = (_today - _pt(days=_today.weekday()) - _today).days
        order = garmin_server._lookup_order([
            _at(2, 1, "Easy 8km \u00b7 MAR"), _at(_wk + 29, 2, "Long 30km \u00b7 MAR"),
            _at(_wk + 30, 3, "Threshold 3x3km \u00b7 MAR"),
            _at(_wk + 91, 4, "VO2 5x1km \u00b7 MAR"), _at(10, 5, "Sub-T 4x2km \u00b7 MAR"), _at(-3, 6, "Recovery \u00b7 MAR")], _today)
        check("a long plan reads the next two weeks first, then the runs whose names can't size them, then the rest",
              order == [1, 6, 5, 3, 4, 2], str(order))
        # The Saturday and Sunday of one week nine weeks on, whatever today is
        # (days 60 and 61 straddled two weeks when the suite ran on a Wednesday).
        _mon = _today - _pt(days=_today.weekday())
        _sat, _sun = (((_mon + _pt(weeks=9, days=d)) - _today).days for d in (5, 6))
        order = garmin_server._lookup_order([
            _at(2, 1, "Easy 8km \u00b7 MAR"), _at(_sat, 7, "Long 20km \u00b7 MAR"), _at(_sun, 8, "MLR 18km \u00b7 MAR"),
            _at(80, 9, "Threshold 3x3km \u00b7 MAR"), _at(100, 10, "Sharpener \u00b7 MAR"), _at(3, 10, "Sharpener \u00b7 MAR")], _today)
        check("one workout from every week is read early, for its phase, never one reused from another week",
              order == [1, 10, 7, 9, 8], str(order))
        backwards = _tp.phase_spans([
            {"week": 1, "sessions": [{"phase": "Base"}]}, {"week": 2, "sessions": [{"phase": "Peak"}]},
            {"week": 3, "unread": 2, "sessions": [{"phase": "Base"}]}, {"week": 4, "sessions": [{"phase": "Peak"}]},
            {"week": 5, "sessions": [{"phase": "Taper"}]}])
        check("a plan doesn't go back a phase: Base after Peak is a reused workout, and the week stays in Peak",
              backwards == [{"label": "Base", "from_week": 1, "to_week": 1}, {"label": "Peak", "from_week": 2, "to_week": 4},
                            {"label": "Taper", "from_week": 5, "to_week": 5}], str(backwards))
        check("and a phase isn't carried over weeks whose phase is still to read",
              guessed["phases"] == [{"label": "Base", "from_week": 1, "to_week": 1},
                                    {"label": "Taper", "from_week": 4, "to_week": 4}], str(guessed["phases"]))

        at_home = garmin_server._view_meta()
        os.environ["GARMIN_MCP_BASE_URL"] = base
        hosted_meta = garmin_server._view_meta()
        os.environ.pop("GARMIN_MCP_BASE_URL", None)
        check("the cards may send only to the hosted server, and only when it has an address",
              at_home is None and hosted_meta == {"ui": {"csp": {"connectDomains": [base]}}}, str(hosted_meta))

        # Daash Crews. Three people of their own, so nothing above is touched:
        # Carol and Dave signed in with addresses kept, Bob's row predates that.
        from datetime import date as _date, timedelta as _td
        from garmin_mcp import crews
        carol = store.save_user("c***@example.com", json.dumps({"di_token": "carol"}),
                                email_hash=store.email_fingerprint("carol@example.com"), email="carol@example.com")
        dave = store.save_user("d***@example.com", json.dumps({"di_token": "dave"}),
                               email_hash=store.email_fingerprint("dave@example.com"), email="dave@example.com")

        async def tool_names(user_token: str) -> set[str]:
            async with streamable_http_client(f"{base}/u/{user_token}/mcp") as (r, w):
                async with ClientSession(r, w) as sess:
                    await sess.initialize()
                    return {t.name for t in (await sess.list_tools()).tools}

        check("the model is told to keep crew cards to crew questions, one card per answer",
              "One card per answer" in hosted.mcp.instructions and "never alongside get_plan" in hosted.mcp.instructions)
        # Dec 16: a reply drew a session card, then the week card. The instructions
        # had sent the model to get_session for ids before a move, then to get_plan.
        check("the model isn't sent to get_session for ids, and never pairs it with get_plan",
              "get_session gives" not in hosted.mcp.instructions
              and "never get_session and get_plan in the same answer" in hosted.mcp.instructions)
        check("the session card's note keeps get_plan for a later message",
              "don't call get_plan or any other card tool now" in hosted.server_mod.SESSION_NOTE)
        async def notices(user_token: str, tool: str) -> list[str]:
            seen: list[str] = []

            async def note(message) -> None:
                root = getattr(message, "root", message)
                seen.append(type(root).__name__)

            async with streamable_http_client(f"{base}/u/{user_token}/mcp") as (r, w):
                async with ClientSession(r, w, message_handler=note) as sess:
                    await sess.initialize()
                    await sess.call_tool(tool, {})
            return seen

        garmin_server._TOLD.clear()
        first, second = await notices(dave, "get_connection_status"), await notices(dave, "get_connection_status")
        check("over HTTP, a plain tool's answer brings the host a re-list notice",
              any("ToolListChanged" in n for n in first), str(first))
        check("once per person, not on every call", not any("ToolListChanged" in n for n in second), str(second))

        names_before = await tool_names(carol)
        check("everyone on the hosted connector is offered every crew tool, in a crew or not",
              {"join_crew", "get_crew", "update_crew", "leave_crew"} <= names_before, str(sorted(names_before))[:200])
        lone_plan = await call(carol, "get_plan")
        check("someone in no crew gets a hint to mention crews only if they talk about running with friends",
              "running with friends" in str(lone_plan.get("crew_tip")), str(lone_plan.get("crew_tip")))
        outsider = await call(carol, "get_crew", {})
        check("asking for a crew before joining one says how to join",
              "not in a crew" in str(outsider.get("error")) and "code" in str(outsider.get("error")), str(outsider)[:160])
        started = await call(carol, "join_crew", {
            "your_name": "Carol", "crew_name": "Friday Run Club",
            "usual_times": ["weekday_evening", "weekend_morning"],
            "club_run_day": "fri", "club_run_time": "06:45", "club_run_km": 4.3,
        })
        code = (started.get("crew") or {}).get("code", "")
        check("starting a crew answers with its card and an invite code",
              re.fullmatch(r"DC-[A-Z2-9]{4}", code) is not None and started["just"]["action"] == "started"
              and started["club_run"]["time"] == "06:45" and started["club_run"]["km"] == 4.3, str(started)[:200])
        check("joining leaves the tool list as it was, so a chat that kept it still has the crew card",
              await tool_names(carol) == names_before)
        read_on = crews._connect().execute("SELECT updated_on FROM crew_members WHERE name = 'Carol'").fetchone()
        check("starting a crew reads your own week straight away, so your row isn't empty",
              read_on is not None and read_on[0] == _date.today().isoformat(), str(read_on))
        again = await call(carol, "join_crew", {"your_name": "Carol", "start_new_crew": True})
        check("one crew per person", "already in Friday Run Club" in str(again.get("error")), str(again)[:120])
        unnamed = await call(alice, "join_crew", {"your_name": "Al", "start_new_crew": True})
        check("a crew needs no name: it takes its starter's", unnamed.get("crew", {}).get("name") == "Al's crew", str(unnamed)[:120])
        await call(alice, "leave_crew", {"confirm": True})
        joined = await call(dave, "join_crew", {"your_name": "Dave", "code": code.lower().replace("-", " "),
                                                "usual_times": ["weekday_evening", "weekend_morning"]})
        check("joining by code, however it's typed", joined.get("just", {}).get("action") == "joined", str(joined)[:160])
        crewed_plan = await call(dave, "get_plan")
        check("and someone in a crew gets no such hint", "crew_tip" not in crewed_plan, str(crewed_plan)[:200])
        clash = await call(bob, "join_crew", {"your_name": "dave", "code": code})
        check("two members can't share a name", "already called dave" in str(clash.get("error")), str(clash)[:120])
        await call(bob, "join_crew", {"your_name": "Bob", "code": code, "usual_times": ["weekend_morning"]})
        nope = await call(alice, "get_crew")
        check("someone outside a crew is told how to join", "not in a crew" in str(nope.get("error")), str(nope)[:120])
        wrong = await call(alice, "join_crew", {"your_name": "Al", "code": "DC-ZZZZ"})
        check("a wrong code says so", "No crew has the code DC-ZZZZ" in str(wrong.get("error")), str(wrong)[:120])

        # Their weeks reach the crew when they look at their plans: the hook
        # reads each get_plan answer. Next week, so every day is ahead.
        today = _date.today()
        monday = today + _td(days=7 - today.weekday())

        def plan_for(runs, done_pace=None):
            weeks = [{"starts": (monday + _td(days=7 * i)).isoformat(), "sessions": []} for i in (-1, 0)]
            if done_pace:
                weeks[0]["sessions"].append({"date": (monday - _td(days=7)).isoformat(), "type": "easy",
                                             "status": "done", "actual_km": 8.0, "actual": done_pace})
            for offset, kind, km in runs:
                weeks[1]["sessions"].append({"date": (monday + _td(days=offset)).isoformat(), "type": kind,
                                             "status": "ahead", "planned_km": km, "sport": "run", "kind": "run"})
            return {"label": "X", "weeks": weeks}

        hosted._after_tool_for(carol, store.get_user(carol))(
            "get_plan", plan_for([(1, "easy", 8.0), (3, "threshold", 11.0), (6, "long", 18.0)], "45m 20s"))
        hosted._after_tool_for(dave, store.get_user(dave))(
            "get_plan", plan_for([(2, "easy", 10.0), (6, "long", 16.0)], "44m 00s"))
        hosted._after_tool_for(bob, store.get_user(bob))(
            "create_plan", plan_for([(2, "easy", 8.0), (6, "easy", 8.0)], "46m 40s"))
        card = await call(carol, "get_crew", {"week_of": monday.isoformat()})
        tok = crews.use(crews.Member(crews.member_key(carol, store.get_user(carol).email_hash)))
        try:
            on_sunday = crews.week(today=_date(2026, 10, 18))
            on_saturday = crews.week(today=_date(2026, 10, 17))
            # Bart's friends list takes his whole crew at once: the crewmates on
            # Daash, not those added by hand on the page, and never himself.
            crewed = garmin_server._friends_action("add_friends", "crew")
        finally:
            crews.reset(tok)
        listed = {h for h, _ in store.friends()}
        check("adding 'crew' to the friends list adds the crewmates on Daash, not the one asking",
              crewed.get("added", 0) >= 1 and store.get_user(dave).email_hash in listed
              and store.get_user(carol).email_hash not in listed and "d***@example.com" in crewed["friends"],
              str(crewed))
        for h, _ in store.friends():
            with store._connect() as conn:
                conn.execute("DELETE FROM friends WHERE email_hash = ?", (h,))
        check("on a Sunday the card shows the week ahead",
              on_sunday["week"]["starts"] == "2026-10-19" and on_saturday["week"]["starts"] == "2026-10-12",
              f"{on_sunday['week']} {on_saturday['week']}")
        people = {m["name"]: m for m in card.get("members", [])}
        check("no paces anywhere: a crew matches by day and time, never by speed",
              all("pace" not in m for m in card.get("members", []))
              and crews._connect().execute("SELECT COUNT(*) FROM crew_members WHERE pace_s IS NOT NULL").fetchone()[0] == 0,
              str(card.get("members", [])[:1]))
        def one(session):
            _, runs = crews.from_plan({"weeks": [{"starts": _date.today().isoformat(), "sessions": [
                {"date": _date.today().isoformat(), "status": "ahead", "planned_km": 18.0, **session}]}]}, _date.today())
            return runs[0][1:3] if runs else None

        reps = [{"k": "easy", "km": 6.0}, {"k": "work", "km": 2.0}, {"k": "rec", "km": 0.4}, {"k": "work", "km": 2.0},
                {"k": "rec", "km": 0.4}, {"k": "work", "km": 2.0}, {"k": "easy", "km": 5.2}]
        check("a long run with reps in it is a hard run for the crew, run alone",
              one({"type": "long", "shape": reps}) == ("hard", None), str(one({"type": "long", "shape": reps})))
        strides = [{"k": "easy", "km": 8.0}, *[{"k": "work", "km": 0.1}, {"k": "rec", "km": 0.1}] * 6]
        check("but strides after an easy run leave it easy, and a steady long run stays long",
              one({"type": "easy", "shape": strides}) == ("easy", 18.0)
              and one({"type": "long", "shape": [{"k": "easy", "km": 18.0}]}) == ("long", 18.0)
              and one({"type": "long"}) == ("long", 18.0))
        check("a hard session shows only as hard",
              people["Carol"]["days"][3] == [{"kind": "hard"}], str(people["Carol"]["days"][3]))
        together = card.get("together", [])
        check("the club run is on the week for whoever goes, and is not a match",
              people["Bob"]["days"][4][0]["kind"] == "club" and people["Carol"]["days"][4][0]["kind"] == "club"
              and not [t for t in together if t["date"] == (monday + _td(days=4)).isoformat()]
              and card["club_run"]["day_name"] == "Friday", str(together))
        sunday = [t for t in together if t["date"] == (monday + _td(days=6)).isoformat()]
        check("Sunday's long runs and an easy run match, at the time they share",
              sunday and sorted(sunday[0]["who"]) == ["Bob", "Carol", "Dave"] and sunday[0]["kind"] == "mixed"
              and sunday[0]["when"] == "morning" and (sunday[0]["km_lo"], sunday[0]["km_hi"]) == (8.0, 18.0),
              str(sunday))
        check("nobody's run is moved to make a match: Carol's Tuesday stays alone",
              all("move_from" not in t for t in together)
              and not [t for t in together if t["date"] == (monday + _td(days=1)).isoformat()], str(together))
        check("Bob, who only runs weekend mornings, isn't put on a weekday evening",
              all("Bob" not in t["who"] for t in together if t["kind"] == "easy"), str(together))
        # A day with a hard session is run alone, whatever else is on it: a test
        # workout beside a planned hard run matched Bart with a crewmate (Nov 10).
        wed = (monday + _td(days=2)).isoformat()
        carol_week = [(1, "easy", 8.0), (3, "threshold", 11.0), (6, "long", 18.0)]
        hosted._after_tool_for(carol, store.get_user(carol))("get_plan", plan_for(carol_week + [(2, "easy", 6.0)], "45m 20s"))
        easy_wed = await call(carol, "get_crew", {"week_of": monday.isoformat()})
        hosted._after_tool_for(carol, store.get_user(carol))(
            "get_plan", plan_for(carol_week + [(2, "intervals", 9.0), (2, "easy", 6.0)], "45m 20s"))
        hard_wed = await call(carol, "get_crew", {"week_of": monday.isoformat()})
        hosted._after_tool_for(carol, store.get_user(carol))("get_plan", plan_for(carol_week, "45m 20s"))
        def carol_on_wed(c):
            return [t for t in c.get("together", []) if t["date"] == wed and "Carol" in t["who"]]
        check("an easy run beside a hard one doesn't make the day a match: that day is run alone",
              carol_on_wed(easy_wed) and not carol_on_wed(hard_wed),
              f"{carol_on_wed(easy_wed)} | {carol_on_wed(hard_wed)}")
        msg = card.get("group_message", "")
        check("the week comes as a calendar for the group chat",
              msg.startswith("Friday Run Club · ") and "Tue: Carol easy 8k" in msg and "Thu: Carol hard" in msg
              and "Fri: club run 6:45am (Carol, Dave, Bob)" in msg
              and "Sun: Carol long 18k, Dave long 16k, Bob easy 8k → together, morning" in msg
              and code in msg, msg)
        odd = await call(bob, "update_crew", {"usual_times": ["night"]})
        check("usual times are mornings, afternoons or evenings", "mornings, afternoons or evenings" in str(odd.get("error")), str(odd)[:120])
        both = await call(bob, "update_crew", {"usual_times": ["mornings", "weekend afternoons", "lunch"]})
        check("'mornings' alone means weekday and weekend, and lunch is an afternoon", both.get("changed") == ["your usual times"]
              and (await call(bob, "get_crew", {"week_of": monday.isoformat()}))["members"][2]["times"]
              == "weekday mornings, weekday afternoons, weekend mornings, weekend afternoons")
        # Dave runs Sunday afternoons now: Carol's long run stays in the morning, so they no longer line up.
        await call(dave, "update_crew", {"usual_times": ["weekday_evening", "weekend_afternoon"]})
        later = await call(carol, "get_crew", {"week_of": monday.isoformat()})
        sun_later = [t for t in later["together"] if t["date"] == (monday + _td(days=6)).isoformat()]
        check("an afternoon runner isn't matched with the morning runners",
              sun_later and "Dave" not in sun_later[0]["who"] and sorted(sun_later[0]["who"]) == ["Bob", "Carol"], str(sun_later))
        # Nov 27, CJ: weekday times only, and a long run on Sunday. It was drawn
        # across all three slots and matched none; it's a morning run now.
        await call(dave, "update_crew", {"usual_times": ["weekday_evening"]})
        cj = await call(carol, "get_crew", {"week_of": monday.isoformat()})
        sun_cj = [t for t in cj["together"] if t["date"] == (monday + _td(days=6)).isoformat()]
        check("someone who said only weekday times runs at the weekend in the morning, and lines up there",
              sun_cj and sorted(sun_cj[0]["who"]) == ["Bob", "Carol", "Dave"] and sun_cj[0]["when"] == "morning", str(sun_cj))
        cj_days = [monday + _td(days=i) for i in range(7)]
        dave_row = next(m for m in cj["members"] if m["name"] == "Dave")
        from garmin_mcp import app as app_mod
        cells = app_mod._crew_cells(dave_row, cj_days, monday, cj["together"])
        filled = lambda c: [bool(s.get("kind")) for s in c["segs"]]
        check("on the grid, that Sunday long run is one bar in the morning, not three",
              filled(cells[6]) == [True, False, False] and cells[6]["segs"][0].get("match"), str(cells[6]))
        check("and the 6:45am club run sits in the morning for an evening runner too, not at their usual evening",
              filled(cells[4]) == [True, False, False], str(cells[4]))
        check("a weekday easy run stays at the time they said: the evening",
              filled(cells[2]) == [False, False, True], str(cells[2]))
        sat = (monday + _td(days=5)).isoformat()
        two = {"name": "Nic", "times": "weekend mornings, weekend afternoons",
               "days": [[], [], [], [], [], [{"kind": "easy", "km": 8}], []]}
        alone = app_mod._crew_cells(two, cj_days, monday, [])[5]
        paired = app_mod._crew_cells(two, cj_days, monday, [{"date": sat, "who": ["Nic", "Al"], "when": "afternoon"}])[5]
        check("someone with two usual weekend times: one run is one bar, the first of them, not two",
              filled(alone) == [True, False, False], str(alone))
        check("and where it lines up with someone, at that time, outlined",
              filled(paired) == [False, True, False] and paired["segs"][1].get("match"), str(paired))
        ticked = {"name": "Nick", "times": None, "days": [[{"kind": "easy", "when": ["morning", "afternoon", "evening"]}]] + [[]] * 6}
        check("a friend added by hand who ticked all three times on a day shows one run, not three",
              filled(app_mod._crew_cells(ticked, cj_days, monday, [])[0]) == [True, False, False])
        await call(dave, "update_crew", {"usual_times": ["weekday_evening", "weekend_morning"]})
        check("only easy and long runs, never what was done, are kept",
              {k for k, in crews._connect().execute("SELECT DISTINCT kind FROM crew_runs").fetchall()} <= {"easy", "long", "hard"}
              and crews._connect().execute("SELECT COUNT(*) FROM crew_runs WHERE day < ?", (today.isoformat(),)).fetchone()[0] == 0)
        crews._connect().execute("INSERT INTO crew_runs (member, day, kind, km) VALUES ('x', '2020-01-01', 'easy', 5)").connection.commit()
        check("days that have passed are deleted", crews.purge_past() >= 1)
        # A run already done today stays on the crew's week, faded, and is never matched.
        t0, y0 = _date.today(), _date.today() - _td(days=1)
        _, done_runs = crews.from_plan({"weeks": [{"starts": (t0 - _td(days=t0.weekday())).isoformat(), "sessions": [
            {"date": t0.isoformat(), "status": "done", "planned_km": 10.0, "type": "easy"},
            {"date": y0.isoformat(), "status": "done", "planned_km": 6.0, "type": "easy"},
            {"date": y0.isoformat(), "status": "done, moved", "done_on": t0.isoformat(), "planned_km": 5.0, "type": "easy"},
        ]}]}, t0)
        check("today's done runs are kept as done, wherever they were planned; earlier ones aren't",
              sorted(done_runs) == [(t0.isoformat(), "easy", 5.0, True), (t0.isoformat(), "easy", 10.0, True)], str(done_runs))
        carol_key = crews._connect().execute("SELECT member FROM crew_members WHERE name = 'Carol'").fetchone()[0]
        dave_key = crews._connect().execute("SELECT member FROM crew_members WHERE name = 'Dave'").fetchone()[0]
        with crews._connect() as conn:
            conn.execute("DELETE FROM crew_runs WHERE member IN (?, ?) AND day = ?", (carol_key, dave_key, t0.isoformat()))
            conn.execute("INSERT INTO crew_runs (member, day, kind, km, done) VALUES (?, ?, 'easy', 10, 1)", (carol_key, t0.isoformat()))
            conn.execute("INSERT INTO crew_runs (member, day, kind, km, done) VALUES (?, ?, 'easy', 8, 0)", (dave_key, t0.isoformat()))
        # Asked for by date: on a Sunday the card shows the week ahead.
        now_card = await call(carol, "get_crew", {"week_of": t0.isoformat()})
        carol_today = next(m for m in now_card["members"] if m["name"] == "Carol")["days"][t0.weekday()]
        check("on the card it is marked done, and nobody is matched with it",
              carol_today[:1] in ([{"kind": "easy", "km": 10.0, "done": True}], [{"kind": "club", "km": 4.3, "when": ["morning"], "done": True}])
              and not [t for t in now_card["together"] if t["date"] == t0.isoformat() and "Carol" in t["who"]]
              and "Carol easy 10k" not in now_card.get("group_message", ""), str(carol_today))

        # The crew's own page, for anyone with its link.
        def fetch(path, headers=None):
            req = urllib.request.Request(f"{base}{path}", headers=headers or {})
            try:
                with urllib.request.urlopen(req, timeout=15) as r:
                    return r.status, dict(r.headers), r.read().decode()
            except urllib.error.HTTPError as e:
                return e.code, dict(e.headers), e.read().decode()

        shown_before = len([e for e in SENT if e["event"] == "sign_in_shown"])
        status_shown, _, _ = fetch("/connect?flow=abc", {"Cookie": "daash_src=Bing!.com"})
        shown = [e for e in SENT if e["event"] == "sign_in_shown"][shown_before:]
        check("opening the sign-in page is counted, without anyone to attribute it to",
              status_shown == 200 and len(shown) == 1 and shown[0]["properties"].get("via") == "oauth"
              and shown[0]["properties"].get("source") == "bing.com"
              and shown[0]["properties"].get("$process_person_profile") is False, str(shown))

        before_link = await call(carol, "get_crew", {})
        dave_card = await call(dave, "get_crew", {})
        check("the crew's starter is told, in the card itself, how to turn the page on",
              'group_link "on"' in before_link.get("for_the_assistant", "")
              and "group_link" not in dave_card.get("for_the_assistant", ""), before_link.get("for_the_assistant", "")[-200:])
        not_starter = await call(dave, "update_crew", {"group_link": "on", "confirm": True})
        check("only whoever started the crew turns its page link on", "Only whoever started" in str(not_starter.get("error")), str(not_starter)[:120])
        asked = await call(carol, "update_crew", {"group_link": "on"})
        check("turning the link on asks the user first, saying who can see what",
              "needs_confirmation" in asked and "first names" in asked["needs_confirmation"]
              and crews._connect().execute("SELECT link FROM crews WHERE code = ?", (code,)).fetchone()[0] is None, str(asked)[:160])
        on = await call(carol, "update_crew", {"group_link": "on", "confirm": True})
        page_url = on.get("page_url", "")
        path = "/crew/" + page_url.rsplit("/crew/", 1)[-1]
        check("once agreed, the link is long and random", on.get("group_link") == "on"
              and re.fullmatch(r"/crew/[A-Za-z0-9_-]{24}", path) is not None, str(on))
        status, headers, body = await anyio_run(fetch, path)
        check("the page shows the crew's week", status == 200 and "__CREW_PAGE__" in body and "Carol" in body and "Friday Run Club" in body, str(status))
        # Nov 6: the friend who opened the invite is told what Daash is, with a way in.
        check("and, for a friend opening it, what Daash is and a way to get it",
              "Get Daash, free" in body and "utm_source=crew-page" in body and "daash.run/crews" in body)
        if os.environ.get("CREW_PAGE_DUMP"):
            Path(os.environ["CREW_PAGE_DUMP"]).write_text(body)
        headers = {k.lower(): v for k, v in headers.items()}
        check("kept out of search engines, caches and referrers",
              "noindex" in headers.get("x-robots-tag", "") and headers.get("cache-control") == "no-store"
              and headers.get("referrer-policy") == "no-referrer" and "noindex" in body
              and "frame-ancestors 'none'" in headers.get("content-security-policy", ""), str(headers)[:200])
        check("the page doesn't give away the invite code, or call anyone 'you'",
              code not in body and '"you": true' not in body, code)
        # The test's monday is next week's.
        status, _, raw = await anyio_run(fetch, path + "?format=json&week_of=" + monday.isoformat())
        nxt = json.loads(raw) if status == 200 else {}
        check("the page switches to next week by itself",
              nxt.get("week", {}).get("starts") == monday.isoformat() and "code" not in nxt.get("crew", {}), str(nxt)[:160])
        status, _, raw = await anyio_run(fetch, path + "?format=json&week_of=2030-01-07")
        check("and no further than the two weeks the crew keeps",
              status == 200 and json.loads(raw)["week"]["starts"] == monday.isoformat())
        seen = await call(dave, "get_crew", {"week_of": monday.isoformat()})
        check("every member's card shows the page is on, with its link",
              seen.get("crew", {}).get("page_url") == page_url and "link" not in seen.get("crew", {})
              and page_url in seen.get("for_the_assistant", ""), str(seen.get("crew")))
        renewed = await call(carol, "update_crew", {"group_link": "new", "confirm": True})
        old_status = (await anyio_run(fetch, path))[0]
        new_path = "/crew/" + renewed.get("page_url", "").rsplit("/crew/", 1)[-1]
        check("a new link replaces the old, which stops working",
              old_status == 404 and new_path != path and (await anyio_run(fetch, new_path))[0] == 200, f"{old_status} {renewed}")
        off = await call(carol, "update_crew", {"group_link": "off"})
        check("and the link can be turned off, without asking",
              off.get("group_link") == "off" and (await anyio_run(fetch, new_path))[0] == 404
              and "page_url" not in (await call(dave, "get_crew", {}))["crew"], str(off))
        check("a made-up link finds nothing", (await anyio_run(fetch, "/crew/" + "A" * 24))[0] == 404
              and (await anyio_run(fetch, "/crew/short"))[0] == 404)
        await call(carol, "update_crew", {"group_link": "on", "confirm": True})

        # People without Daash add their easy runs on the page.
        link = crews._connect().execute("SELECT link FROM crews WHERE code = ?", (code,)).fetchone()[0]

        def runner_post(body, content_type="application/json"):
            req = urllib.request.Request(f"{base}/crew/{link}/runner", data=json.dumps(body).encode(),
                                         headers={"Content-Type": content_type}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=15) as r:
                    return r.status, json.loads(r.read().decode())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read().decode() or "{}")

        async def page_week(week=None):
            status, _, raw = await anyio_run(fetch, f"/crew/{link}?format=json" + (f"&week_of={week}" if week else ""))
            return json.loads(raw) if status == 200 else {}

        status, _ = await anyio_run(runner_post, {"action": "add"}, "text/plain")
        check("the page's changes are JSON only", status == 415, str(status))
        # Carol runs Sunday mornings: Sam's usual Sunday morning lines up with her.
        status, sam = await anyio_run(runner_post, {"action": "add", "name": "Sam", "pin": "4821",
                                                    "usual": ["sun_morning", "wed_evening"]})
        check("someone without Daash adds their usual easy runs with a name and PIN",
              status == 200 and len(sam.get("token", "")) >= 30 and sam.get("name") == "Sam", str(sam)[:120])
        status, again = await anyio_run(runner_post, {"action": "add", "name": "carol", "pin": "1111", "usual": []})
        check("a name already in the crew is refused", status == 400 and "already called" in again.get("error", ""), str(again))
        status, bad = await anyio_run(runner_post, {"action": "add", "name": "Pat", "pin": "12", "usual": []})
        check("a PIN is four digits", status == 400 and "four digits" in bad.get("error", ""), str(bad))
        week = await page_week(monday.isoformat())
        sam_row = next((m for m in week.get("members", []) if m["name"] == "Sam"), {})
        sunday = (monday + _td(days=6)).isoformat()
        check("their row is on the page, marked as added by hand, with easy runs in their slots",
              sam_row.get("by_hand") is True and sam_row.get("id") == sam.get("id")
              and sam_row["days"][6] == [{"kind": "easy", "when": ["morning"]}] and "token_hash" not in json.dumps(week),
              str(sam_row)[:200])
        sun = next((t for t in week.get("together", []) if t["date"] == sunday), {})
        check("and they're matched with the crew in the same slot", "Sam" in sun.get("who", []) and sun.get("when") == "morning", str(sun))
        dave_sees = await call(dave, "get_crew", {"week_of": monday.isoformat()})
        check("Daash members see them on their own crew card",
              any(m["name"] == "Sam" and m.get("by_hand") for m in dave_sees.get("members", [])))
        status, mine = await anyio_run(runner_post, {"action": "mine", "token": sam["token"]})
        check("their phone reads back their usual week", status == 200 and mine.get("usual") == ["sun_morning", "wed_evening"], str(mine))
        status, upd = await anyio_run(runner_post, {"action": "update", "token": sam["token"],
                                                    "changes": [{"day": sunday, "slot": "morning", "running": False},
                                                                {"day": (monday + _td(days=5)).isoformat(), "slot": "afternoon", "running": True}]})
        week = await page_week(monday.isoformat())
        sam_row = next((m for m in week.get("members", []) if m["name"] == "Sam"), {})
        check("a change for one week moves their runs that week only",
              status == 200 and sam_row["days"][6] == [] and sam_row["days"][5] == [{"kind": "easy", "when": ["afternoon"]}]
              and json.loads(json.dumps(upd)).get("usual") == ["sun_morning", "wed_evening"], str(sam_row.get("days")))
        status, far = await anyio_run(runner_post, {"action": "update", "token": sam["token"],
                                                    "changes": [{"day": "2030-01-01", "slot": "morning", "running": True}]})
        check("and only this week or next", status == 400, str(far))
        status, nope = await anyio_run(runner_post, {"action": "update", "token": "x" * 32, "usual": []})
        check("without their token nothing changes", status == 400 and "PIN" in nope.get("error", ""), str(nope))
        # Someone added by hand says whether they do the club run, as members do in Daash.
        status, joined = await anyio_run(runner_post, {"action": "update", "token": sam["token"], "club": True})
        sam_row = next((m for m in (await page_week(monday.isoformat())).get("members", []) if m["name"] == "Sam"), {})
        check("someone added by hand can say they do the club run, and shows at it",
              status == 200 and joined.get("club") is True and sam_row.get("club") is True
              and sam_row["days"][4][:1] == [{"kind": "club", "km": 4.3, "when": ["morning"]}], str(sam_row.get("days")))
        status, _ = await anyio_run(runner_post, {"action": "update", "token": sam["token"], "club": "yes"})
        status, still = await anyio_run(runner_post, {"action": "mine", "token": sam["token"]})
        check("only a yes or no changes it", still.get("club") is True, str(still))
        tries = [await anyio_run(runner_post, {"action": "sign_in", "id": sam["id"], "pin": "0000"}) for _ in range(5)]
        status, locked = await anyio_run(runner_post, {"action": "sign_in", "id": sam["id"], "pin": "4821"})
        check("five wrong PINs lock signing in, even with the right one", all(t[0] == 400 for t in tries) and status == 429
              and "minutes" in locked.get("error", ""), str(locked))
        crews._connect().execute("UPDATE crew_members SET locked_until = 0 WHERE name = 'Sam'").connection.commit()
        status, back = await anyio_run(runner_post, {"action": "sign_in", "id": sam["id"], "pin": "4821"})
        check("on another phone, name and PIN let them back in", status == 200 and back.get("token") and back["token"] != sam["token"], str(back)[:80])
        old = (_date.today() - _td(days=30)).isoformat()
        crews._connect().execute("UPDATE crew_members SET updated_on = ? WHERE name = 'Sam'", (old,)).connection.commit()
        week = await page_week(monday.isoformat())
        sam_row = next((m for m in week.get("members", []) if m["name"] == "Sam"), {})
        check("not back for three weeks, they're shown but not matched",
              sam_row and all(not d for d in sam_row["days"]) and all("Sam" not in t["who"] for t in week.get("together", [])), str(sam_row)[:160])
        status, stale = await anyio_run(runner_post, {"action": "mine", "token": back["token"]})
        status, _ = await anyio_run(runner_post, {"action": "update", "token": back["token"], "still_running": True})
        check("and one tap says they're still running", stale.get("stale") is True
              and next(m for m in (await page_week(monday.isoformat()))["members"] if m["name"] == "Sam")["days"][2] != [], str(stale))
        status, gone = await anyio_run(runner_post, {"action": "remove", "token": back["token"]})
        check("Remove me takes them off, with everything kept for them",
              status == 200 and not any(m["name"] == "Sam" for m in (await page_week()).get("members", []))
              and crews._connect().execute("SELECT COUNT(*) FROM crew_slot_changes").fetchone()[0] == 0, str(gone))
        status, kim = await anyio_run(runner_post, {"action": "add", "name": "Kim", "pin": "1234", "usual": ["mon_morning"], "club": True})
        kim_row = next((m for m in (await page_week(monday.isoformat())).get("members", []) if m["name"] == "Kim"), {})
        check("and can say so as they add their runs", kim_row.get("club") is True and kim_row["days"][4][:1] == [{"kind": "club", "km": 4.3, "when": ["morning"]}],
              str(kim_row.get("days")))
        removed = await call(carol, "update_crew", {"remove_member": "Kim"})
        check("whoever started the crew can remove someone added by hand",
              "removed Kim" in removed.get("changed", []) and not any(m["name"] == "Kim" for m in (await page_week()).get("members", [])), str(removed))

        changed = await call(dave, "update_crew", {"club_run_day": "sat"})
        check("only whoever started the crew changes its club run", "Only whoever started" in str(changed.get("error")))
        renamed = await call(carol, "update_crew", {"crew_name": "Friday Flyers", "goes_to_club_run": False})
        check("the crew's starter can rename it", "the crew's name" in renamed.get("changed", []), str(renamed))
        refused = await call(bob, "leave_crew")
        check("leaving asks first", "confirm" in str(refused.get("error")))
        left = await call(bob, "leave_crew", {"confirm": True})
        check("leaving takes your runs with you",
              left.get("left") == "Friday Flyers" and not crews.in_crew(crews.member_key(bob, None))
              and crews._connect().execute("SELECT COUNT(*) FROM crew_runs WHERE member = ?", (f"t:{bob}",)).fetchone()[0] == 0,
              str(left))
        carol_key = crews.member_key(carol, store.get_user(carol).email_hash)
        code_d, _ = await anyio_run(post, "/disconnect", {"t": carol})
        dave_key = crews.member_key(dave, store.get_user(dave).email_hash)
        owner = crews._connect().execute("SELECT owner FROM crews WHERE code = ?", (code,)).fetchone()
        check("Disconnect deletes your place in the crew, and the crew passes on",
              code_d == 200 and not crews.in_crew(carol_key)
              and crews._connect().execute("SELECT COUNT(*) FROM crew_runs WHERE member = ?", (carol_key,)).fetchone()[0] == 0
              and owner is not None and owner[0] == dave_key, str(owner))
        await call(dave, "leave_crew", {"confirm": True})
        check("the last one out deletes the crew",
              crews._connect().execute("SELECT COUNT(*) FROM crews WHERE code = ?", (code,)).fetchone()[0] == 0)

        # Mail to support@daash.run: Resend posts a signed webhook, the server
        # fetches the message and passes it on to the inbox that answers it.
        from garmin_mcp import support_mail
        import base64 as _b64, hashlib as _hl, hmac as _hm

        def mail_post(body: bytes, headers: dict):
            req = urllib.request.Request(f"{base}/mail/inbound", data=body, method="POST",
                                         headers={"Content-Type": "application/json", **headers})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, r.read().decode()
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode()

        def signed(event: dict, secret_key: bytes, stamp: int | None = None) -> tuple[bytes, dict]:
            body = json.dumps(event).encode()
            stamp = stamp or int(time.time())
            sig = _b64.b64encode(_hm.new(secret_key, f"msg_1.{stamp}.".encode() + body, _hl.sha256).digest()).decode()
            return body, {"svix-id": "msg_1", "svix-timestamp": str(stamp), "svix-signature": f"v1,{sig}"}

        status, _ = await anyio_run(mail_post, b"{}", {})
        check("support mail waits until it's set up, so Resend keeps the message and retries", status == 503, str(status))
        key = b"0123456789abcdef0123456789abcdef"
        sent: list = []
        fake = {
            ("GET", "/emails/receiving/em_1"): {"subject": "Help with my plan", "text": "It won't sync.", "html": "<p>It won't sync.</p>"},
            ("GET", "/emails/receiving/em_1/attachments"): {"data": [{"filename": "watch.png", "size": 5, "content_type": "image/png",
                                                                      "download_url": "https://files.example/watch.png"}]},
        }

        def fake_request(method, path, payload=None, headers=None):
            if method == "POST":
                sent.append((payload, headers))
                return {"id": "sent_1"}
            return fake[(method, path)]

        old_env = {k: os.environ.get(k) for k in ("RESEND_API_KEY", "RESEND_WEBHOOK_SECRET", "SUPPORT_FORWARD_TO")}
        real_request, real_download = support_mail._request, support_mail._download
        os.environ.update({"RESEND_API_KEY": "re_test", "RESEND_WEBHOOK_SECRET": "whsec_" + _b64.b64encode(key).decode(),
                           "SUPPORT_FORWARD_TO": "owner@example.com"})
        support_mail._request, support_mail._download = fake_request, lambda url: b"\x89PNG!"
        try:
            event = {"type": "email.received", "data": {"email_id": "em_1", "from": "Runner <runner@example.org>",
                                                         "to": ["support@daash.run"], "subject": "Help with my plan",
                                                         "attachments": [{"id": "a1", "filename": "watch.png"}]}}
            body, headers = signed(event, key)
            status, outcome = await anyio_run(mail_post, body, headers)
            msg, sent_headers = sent[0] if sent else ({}, {})
            check("a signed message to support@ is passed on to the inbox, replies going to the sender",
                  status == 200 and outcome == "forwarded" and msg.get("to") == ["owner@example.com"]
                  and msg.get("reply_to") == "Runner <runner@example.org>" and msg.get("subject") == "Help with my plan"
                  and "It won't sync." in msg.get("text", "") and "runner@example.org" in msg.get("text", "")
                  and msg.get("from") == "Daash Support <support@daash.run>", f"{status} {outcome} {msg}")
            check("with its attachments, and sent once even if Resend asks twice",
                  msg.get("attachments", [{}])[0].get("filename") == "watch.png"
                  and sent_headers.get("Idempotency-Key") == "support-forward-em_1"
                  and (await anyio_run(mail_post, *signed(event, key)))[1] == "already forwarded" and len(sent) == 1, str(sent_headers))
            body, headers = signed(event, b"x" * 32)
            check("a webhook not signed with the secret is refused", (await anyio_run(mail_post, body, headers))[0] == 401)
            body, headers = signed(event, key, stamp=int(time.time()) - 3600)
            check("and so is one signed an hour ago", (await anyio_run(mail_post, body, headers))[0] == 401)
            other = {"type": "email.received", "data": {"email_id": "em_2", "from": "x@example.org", "to": ["random@daash.run"]}}
            loop = {"type": "email.received", "data": {"email_id": "em_3", "from": "owner@example.com", "to": ["support@daash.run"]}}
            check("mail to other addresses, or from the inbox itself, isn't passed on",
                  (await anyio_run(mail_post, *signed(other, key)))[1].startswith("ignored")
                  and (await anyio_run(mail_post, *signed(loop, key)))[1].startswith("ignored") and len(sent) == 1)
        finally:
            support_mail._request, support_mail._download = real_request, real_download
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    finally:
        server.should_exit = True
        thread.join(timeout=10)

    # Nov 24: the watchdog. It restarts the server after WATCHDOG_MISSES
    # unanswered health checks in a row, never after fewer, and a check that
    # comes back answered starts the count again.
    print("\nWatchdog")
    check("one miss doesn't restart", hosted.watchdog_step(False, 0) == (1, False))
    check("an answer starts the count again", hosted.watchdog_step(True, 3) == (0, False))
    check("the fourth miss in a row restarts",
          hosted.watchdog_step(False, hosted.WATCHDOG_MISSES - 1) == (hosted.WATCHDOG_MISSES, True))

    class Stop(Exception):
        pass

    def run_watchdog(answers: list[bool]) -> tuple[list[tuple[int, float]], list[float], list[tuple]]:
        restarts: list[tuple[int, float]] = []
        sleeps: list[float] = []
        sent: list[tuple] = []
        feed = iter(answers)
        tick = [1000.0]

        def probe() -> bool:
            try:
                return next(feed)
            except StopIteration:
                raise Stop from None

        def sleep(s: float) -> None:
            sleeps.append(s)
            tick[0] += s

        real = analytics.capture
        analytics.capture = lambda event, *a, **k: sent.append((event, *a))
        try:
            hosted._watchdog_forever(probe=probe, sleep=sleep, restart=lambda m, st: restarts.append((m, st)),
                                     clock=lambda: tick[0])
        except Stop:
            pass
        finally:
            analytics.capture = real
        return restarts, sleeps, sent

    restarts, sleeps, sent = run_watchdog([True, False, False, True, False, False, False])
    check("a server that answers again in between is left alone", not restarts, str(restarts))
    check("it waits for the server to start before the first check", sleeps[0] == hosted.WATCHDOG_GRACE, str(sleeps[:2]))
    restarts, _, sent = run_watchdog([True, False, False, False, False, True])
    check("four unanswered in a row restart it, once", restarts == [(hosted.WATCHDOG_MISSES, 1000.0)], str(restarts))
    health = [e for e in sent if e[0] == "server_health"]
    check("server_health goes once a quarter-hour with the memory figures, from the server's own id",
          len(health) == 1 and health[0][1] == "daash-server" and "threads" in health[0][2], str(health))
    # Nov 25: memory above MEMORY_WARN_MB emails once, not every quarter-hour.
    from garmin_mcp import support_mail as _sm
    real_fig, real_send = hosted.memory_figures, _sm.send_alert
    warned_mail: list[tuple[str, str]] = []
    _sm.send_alert = lambda subject, text: warned_mail.append((subject, text)) or True
    try:
        hosted.memory_figures = lambda: {"rss_mb": 1500, "machine_available_mb": 300, "machine_total_mb": 1971}
        run_watchdog([True] * 140)  # three quarter-hour reports
        # Nov 25: the email moved to the minute's check (vitals_once, memory_test.py),
        # every 2 hours while high; the watchdog no longer sends its own.
        check("the watchdog doesn't email about memory itself (vitals_once does, every minute)",
              not warned_mail, str(warned_mail))
        warned_mail.clear()
        hosted._WATCH = hosted.memwatch.Watch()
        # 1,100 MB: over the 1,000 MB email line, under the 1,150 MB guard (which would stop this process).
        hosted.vitals_once(now=4940.0, figures={"rss_mb": 1100, "machine_available_mb": 300, "machine_total_mb": 1971})
        hosted.vitals_once(now=5000.0, figures={"rss_mb": 1100, "machine_available_mb": 300, "machine_total_mb": 1971})
        check("memory over the line emails from the minute's check, with the figures",
              len(warned_mail) == 1 and "1100 MB" in warned_mail[0][0] and "300 MB" in warned_mail[0][1],
              str(warned_mail))
        hosted._GUARD_TRIPPED.clear()
        warned_mail.clear()
        hosted.memory_figures = lambda: {"rss_mb": 400, "machine_available_mb": 1500, "machine_total_mb": 1971}
        run_watchdog([True] * 140)
        check("normal memory sends nothing", not warned_mail, str(warned_mail))
    finally:
        hosted.memory_figures, _sm.send_alert = real_fig, real_send

    # Nov 24: Bart is emailed at every watchdog restart; one that couldn't go
    # before the exit goes from the next start, once.
    subject, text = hosted.frozen_alert(1795000000, 4, {"rss_mb": 900, "machine_available_mb": 80, "machine_total_mb": 1971})
    check("the restart email says when, for how long, and the memory",
          subject.startswith("Daash froze and restarted (") and "80 seconds" in text and "900 MB" in text, text)
    from garmin_mcp import support_mail as sm
    real_alert = sm.send_alert
    sent_alerts: list[str] = []
    try:
        store.set_setting(hosted.WATCHDOG_NOTE, json.dumps({"at": 1795000000, "misses": 4, "figures": {}}))
        sm.send_alert = lambda subj, body: False
        hosted._send_noted_restart()
        check("a restart email that still can't go is kept for the next start", bool(store.get_setting(hosted.WATCHDOG_NOTE)))
        sm.send_alert = lambda subj, body: sent_alerts.append(subj) or True
        hosted._send_noted_restart()
        hosted._send_noted_restart()
        check("and goes from the next start, once", len(sent_alerts) == 1 and not store.get_setting(hosted.WATCHDOG_NOTE), str(sent_alerts))
    finally:
        sm.send_alert = real_alert
        store.set_setting(hosted.WATCHDOG_NOTE, "")
    figures = hosted.memory_figures()
    check("memory figures are numbers and nothing else",
          all(isinstance(v, int) for v in figures.values()) and "threads" in figures, str(figures))
    try:
        import http.server

        class Slow(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(503)
                self.end_headers()

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Slow)
        threading.Thread(target=srv.handle_request, daemon=True).start()
        old_port = os.environ.get("PORT")
        os.environ["PORT"] = str(srv.server_port)
        check("a health check that fails counts as unanswered", hosted._probe_health() is False)
    finally:
        if old_port is None:
            os.environ.pop("PORT", None)
        else:
            os.environ["PORT"] = old_port
        srv.server_close()

    # Nov 25: sessions were never let go and the server ran out of memory.
    print("\nidle sessions")
    hosted._SESSIONS.clear(); hosted._SESSION_USED.clear()
    t0 = hosted.time.monotonic()
    a = hosted.session_for("tok-busy")
    b = hosted.session_for("tok-idle")
    hosted._SESSION_USED["tok-idle"] = t0 - hosted.SESSION_IDLE_S - 5
    dropped = hosted.sweep_sessions(t0)
    check("a session unused for half an hour is let go, one in use is kept",
          dropped == 1 and "tok-idle" not in hosted._SESSIONS and hosted._SESSIONS.get("tok-busy") is a,
          str(list(hosted._SESSIONS)))
    check("the next call for that person makes a fresh session",
          hosted.session_for("tok-idle") is not b and "tok-idle" in hosted._SESSIONS)
    hosted._SESSIONS["tok-untracked"] = b
    hosted.sweep_sessions(t0)
    check("a session nobody marked as used doesn't linger either", "tok-untracked" not in hosted._SESSIONS)
    hosted._SESSIONS.clear(); hosted._SESSION_USED.clear()

    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
