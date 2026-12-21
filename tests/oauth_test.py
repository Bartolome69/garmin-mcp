"""Drive the whole OAuth 2.1 flow against the hosted server.

Registers a client, runs authorize -> Garmin sign-in -> code -> token, then
calls a tool with the bearer token. No network: the Garmin client is stubbed,
as in hosted_test.

    .venv/bin/python tests/oauth_test.py
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DB = ROOT / "tests" / "oauth-test.sqlite3"
for suffix in ("", "-wal", "-shm"):
    Path(str(DB) + suffix).unlink(missing_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(DB)
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "http://127.0.0.1:8932"
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")

from tests.fake_garmin import PROFILE, FakeGarmin  # noqa: E402

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import analytics, store  # noqa: E402

# Events with the person they're for, recorded by the checks that need the
# person too (main() records the rest without it).
EVENTS: list[tuple] = []


class recording:
    """analytics.capture into EVENTS, for the length of a with block."""

    def __enter__(self):
        self.saved = analytics.capture
        analytics.capture = lambda event, subject=None, properties=None, **kw: EVENTS.append(
            (event, subject, properties or {}))
        return EVENTS

    def __exit__(self, *exc):
        analytics.capture = self.saved


class _Garth:
    def __init__(self, marker: str) -> None:
        self._marker = marker

    def dumps(self) -> str:
        return json.dumps({"di_token": self._marker})


def fake_build_client(*, prompt_mfa, email=None, password=None):
    class Stub(FakeGarmin):
        _marker = f"{email}-token"

        @property
        def client(self):
            return _Garth(self._marker)

        def login(self, tokenstore=None):
            if email == "wrongpw@example.com":
                raise GarminConnectAuthenticationError("Authentication failed (401 Unauthorized).")
            if email == "twostep@example.com" and not tokenstore:
                return ("needs_mfa", "state")
            if tokenstore:
                try:
                    self._marker = json.loads(tokenstore).get("di_token", "none")
                except ValueError:
                    pass
            self.full_name = f"account:{self._marker}"
            return (None, None)

        def get_user_profile(self):
            return {**PROFILE, "fullName": self.full_name}

        def resume_login(self, state, code):
            if code != "123456":
                raise GarminConnectAuthenticationError("MFA verification failed")
            self.full_name = f"account:{self._marker}"
            return (None, None)

    stub = Stub()
    stub.password = password
    return stub


hosted.build_client = fake_build_client
import garmin_mcp.session as session_mod  # noqa: E402
from garminconnect import GarminConnectAuthenticationError  # noqa: E402

session_mod.build_client = fake_build_client

BASE = "http://127.0.0.1:8932"
REDIRECT = "http://localhost:9999/callback"


def http(method: str, path: str, body=None, headers=None, allow_redirect=False,
         as_json=False):
    """Registration speaks JSON; the token endpoint speaks form encoding."""
    url = path if path.startswith("http") else f"{BASE}{path}"
    data = None
    head = dict(headers or {})
    if body is not None:
        if as_json:
            data = json.dumps(body).encode()
            head.setdefault("content-type", "application/json")
        else:
            data = urllib.parse.urlencode(body).encode()
            head.setdefault("content-type", "application/x-www-form-urlencoded")

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    opener = urllib.request.build_opener(
        *( [] if allow_redirect else [NoRedirect] )
    )
    req = urllib.request.Request(url, data=data, headers=head, method=method)
    try:
        with opener.open(req, timeout=20) as r:
            return r.status, r.read().decode(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), dict(e.headers)


async def main() -> int:
    import uvicorn

    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail else ''}")
        if not ok:
            failures.append(name)

    # Reports are recorded here rather than sent, to check what they say.
    reported: list[tuple[str, dict]] = []
    hosted.analytics.capture = lambda event, subject=None, props=None, **_: reported.append((event, props or {}))

    # Which app a sign-in is for, from where its code goes back to.
    apps = {u: hosted.oauth.app_for_redirect(u) for u in (
        "https://claude.ai/api/mcp/auth_callback",
        "https://chatgpt.com/connector_platform_oauth_redirect",
        "http://localhost:9999/callback",
        "https://claude.ai.evil.example/cb",
        "https://example.com/cb",
        "https://grok.com/connectors/oauth/callback",
        "https://grok.com.evil.example/cb",
    )}
    check("sign-ins are told apart by the app they go back to, Grok included",
          list(apps.values()) == ["Claude", "ChatGPT", "Desktop or command line", "Other", "Other", "Grok", "Other"],
          str(apps))

    # ChatGPT's return address carries an ID per connection; only that exact
    # shape is recognised, nothing else on its domain and nothing like it.
    recognised = {u: hosted.oauth.recognised_redirect(u) for u in (
        "https://chatgpt.com/connector/oauth/FEJSMEKkIk6j",
        "https://claude.ai/api/mcp/auth_callback",
        "https://chatgpt.com/connector/oauth/FEJSMEKkIk6j/more",
        "https://chatgpt.com/connector/oauth/",
        "https://chatgpt.com/somewhere/else",
        "http://chatgpt.com/connector/oauth/FEJSMEKkIk6j",
        "https://chatgpt.com.evil.example/connector/oauth/FEJSMEKkIk6j",
        "https://evil.example/?next=https://chatgpt.com/connector/oauth/x",
    )}
    check("ChatGPT's connector address is recognised, and only that shape",
          list(recognised.values()) == [True, True, False, False, False, False, False, False],
          str(recognised))

    # The page that asks before handing access over: calm for Claude and
    # ChatGPT, which the person just came from; a warning for anything else.
    from types import SimpleNamespace

    def consent_body(redirect: str, name: str) -> str:
        parked = {"params": SimpleNamespace(redirect_uri=redirect), "client_name": name, "client_id": "c"}
        return bytes(hosted._consent_page("tok", parked).body).decode()

    chatgpt_page = consent_body("https://chatgpt.com/connector/oauth/FEJSMEKkIk6j", "ChatGPT")
    check("ChatGPT gets a calm page that names it, with no warning",
          "Connect Daash to ChatGPT?" in chatgpt_page and "You started this from ChatGPT" in chatgpt_page
          and "not an app we recognise" not in chatgpt_page and "goes back to chatgpt.com only" in chatgpt_page,
          chatgpt_page[:200])
    claude_page = consent_body("https://claude.ai/api/mcp/auth_callback", "Claude")
    check("so does Claude", "Connect Daash to Claude?" in claude_page and "not an app we recognise" not in claude_page)
    # Nov 10, Garmin's developer agreement (15.10): before Allow, the page says
    # the assistant is an AI, who makes it, that Daash never trains AI on the
    # data, and links the AI Transparency Statement.
    check("before Allow, it says Claude is an AI assistant and links the AI Transparency Statement",
          "Claude is an AI assistant, made by Anthropic" in claude_page and "never uses your data to train AI" in claude_page
          and "privacy/#ai" in claude_page and claude_page.index("AI Transparency Statement") < claude_page.index(">Allow<"))
    check("and ChatGPT that it's made by OpenAI", "ChatGPT is an AI assistant, made by OpenAI" in chatgpt_page)
    stranger = consent_body("https://evil.example/cb", "ChatGPT")
    check("an app claiming a familiar name at a strange address is still warned about",
          "not an app we recognise" in stranger and "Connect Daash to" not in stranger
          and "https://evil.example/cb" in stranger)

    # Nov 13: Gemini and Grok. Their callback paths aren't published, so an
    # https return address on gemini.google.com or grok.com with nothing to
    # carry the code on elsewhere counts as theirs; anything else still warns.
    first_party = {u: (hosted.oauth.recognised_redirect(u), hosted.oauth.app_for_redirect(u)) for u in (
        "https://gemini.google.com/mcp/oauth/callback",
        "https://grok.com/connectors/oauth/callback",
        "https://gemini.google.com/cb?next=https://evil.example/",
        "https://grok.com/cb#https://evil.example/",
        "http://gemini.google.com/cb",
        "https://gemini.google.com.evil.example/cb",
        "https://user@grok.com/cb",
        "https://grok.com:8443/cb",
    )}
    check("Gemini and Grok's return addresses are recognised and named, and only plain https ones",
          [v for v in first_party.values()] == [
              (True, "Gemini"), (True, "Grok"), (False, "Gemini"), (False, "Grok"), (False, "Gemini"),
              (False, "Other"), (False, "Grok"), (False, "Grok")],
          str(first_party))
    check("the Gemini CLI is known by the name it registers with, not as any local client",
          hosted.oauth.app_named("Desktop or command line", "Gemini CLI MCP Client") == "Gemini CLI"
          and hosted.oauth.app_named("Desktop or command line", "Some Tool") == "Desktop or command line"
          and hosted.oauth.app_named("Claude", "gemini") == "Claude")
    gemini_page = consent_body("https://gemini.google.com/mcp/oauth/callback", "Gemini")
    grok_page = consent_body("https://grok.com/connectors/oauth/callback", "Grok")
    check("Gemini gets the calm page, naming Google as its maker, with no warning",
          "Connect Daash to Gemini?" in gemini_page and "Gemini is an AI assistant, made by Google" in gemini_page
          and "not an app we recognise" not in gemini_page and "goes back to gemini.google.com only" in gemini_page,
          gemini_page[:240])
    check("and Grok, naming xAI", "Connect Daash to Grok?" in grok_page and "Grok is an AI assistant, made by xAI" in grok_page
          and "not an app we recognise" not in grok_page)
    check("Claude and ChatGPT's pages are unchanged by it",
          "Claude is an AI assistant, made by Anthropic" in consent_body("https://claude.ai/api/mcp/auth_callback", "Claude")
          and "ChatGPT is an AI assistant, made by OpenAI" in chatgpt_page)

    # The Daash phone app (Nov 29): the same first-party client as the web app,
    # back to its own scheme, so no consent screen; the scheme is reserved.
    native = hosted.oauth.NATIVE_CALLBACK
    web = hosted.oauth.app_callback()
    check("the phone app's callback is recognised and named as the Daash app",
          hosted.oauth.recognised_redirect(native) and hosted.oauth.app_for_redirect(native) == "Daash app")
    mine = lambda uri, client=hosted.oauth.APP_CLIENT_ID: {"client_id": client, "params": SimpleNamespace(redirect_uri=uri)}
    check("Daash's own client is first party back to either of its callbacks, and only those",
          hosted.oauth.first_party(mine(native)) and hosted.oauth.first_party(mine(web))
          and not hosted.oauth.first_party(mine("https://evil.example/cb"))
          and not hosted.oauth.first_party(mine(native, "someone-else"))
          and hosted.oauth.native_app(mine(native)) and not hosted.oauth.native_app(mine(web)))
    hosted.oauth.ensure_app_client()
    registered_app = json.loads(store.load_oauth_client(hosted.oauth.APP_CLIENT_ID) or "{}")
    check("the app's client lists the web callback first, as before, then the phone's",
          registered_app.get("redirect_uris") == [web, native], str(registered_app.get("redirect_uris")))

    # Dec 12: after Garmin's sign-in, Claude and ChatGPT's Allow page says Daash has its own app,
    # under Allow and Cancel, opening in a new tab so Allow still works.
    def garmin_consent(redirect: str, name: str, client: str = "c", system: str = "") -> str:
        parked = {"params": SimpleNamespace(redirect_uri=redirect), "client_name": name, "client_id": client}
        return bytes(hosted._consent_page("tok", parked, garmin=True, system=system).body).decode()

    app_url = "https://daash.run/app?utm_source=connect&amp;utm_medium=consent"
    for redirect, name in (("https://claude.ai/api/mcp/auth_callback", "Claude"),
                           ("https://chatgpt.com/connector/oauth/FEJSMEKkIk6j", "ChatGPT")):
        after_garmin = garmin_consent(redirect, name)
        link = re.search(r"<a class=app-link [^>]*>", after_garmin)
        check(f"{name}, after Garmin: the app link, in a new tab, below Allow and Cancel and outside the form",
              "Open your plan in the Daash app" in after_garmin and bool(link)
              and f'href="{app_url}"' in link.group(0) and "target=_blank" in link.group(0)
              and "rel=noopener" in link.group(0)
              and after_garmin.index("formnovalidate>Cancel") < after_garmin.index("</form>")
              < after_garmin.index("class=app-link"))
        check(f"{name}: Allow is still the one button-styled action; the app link is a plain outlined link",
              after_garmin.count("<button name=decision value=allow>") == 1 and "<a class=app-link" in after_garmin
              and "class=button" not in (link.group(0) if link else ""))
        check(f"{name}: it says how to add it to the home screen on iPhone and Android",
              "tap Share, then Add to Home Screen" in after_garmin and "tap the menu, then Add to Home screen" in after_garmin)
        check(f"{name}: and the tap is counted on its own route, with the page and its language only",
              'sendBeacon("/connect/app-link"' in after_garmin and 'surface: "consent"' in after_garmin
              and "document.documentElement.lang" in after_garmin)
        check(f"{name}: not after a password sign-in", "class=app-link" not in consent_body(redirect, name))
    on_iphone = garmin_consent("https://claude.ai/api/mcp/auth_callback", "Claude", system="ios")
    on_android = garmin_consent("https://claude.ai/api/mcp/auth_callback", "Claude", system="android")
    check("an iPhone or iPad gets the Safari steps alone, Android the Chrome ones alone",
          "Safari" in on_iphone and "Chrome" not in on_iphone and "Chrome" in on_android and "Safari" not in on_android)
    check("the steps match the wording the chat is given (server.APP_INSTALL)",
          "tap Share, then Add to Home Screen" in hosted.server_mod.APP_INSTALL
          and "tap the menu, then Add to Home screen (or Install app)" in hosted.server_mod.APP_INSTALL)
    check("not for Gemini or Grok, nor an app it doesn't recognise",
          all("class=app-link" not in garmin_consent(u, n) for u, n in (
              ("https://gemini.google.com/mcp/oauth/callback", "Gemini"),
              ("https://grok.com/connectors/oauth/callback", "Grok"),
              ("https://evil.example/cb", "ChatGPT"),
              ("http://localhost:9999/callback", "Claude"))))
    check("nor for Daash's own app, on the web or the phone",
          all("class=app-link" not in garmin_consent(u, "Daash", hosted.oauth.APP_CLIENT_ID) for u in (web, native)))

    app = hosted.build_app()
    routes = sorted({getattr(r, "path", "") for r in app.routes})
    for needed in ("/authorize", "/token", "/register", "/revoke", "/mcp"):
        check(f"{needed} is mounted", needed in routes)
    check(
        "metadata document is served",
        "/.well-known/oauth-authorization-server" in routes,
    )

    config = uvicorn.Config(app, host="127.0.0.1", port=8932, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        await asyncio.sleep(0.05)
    check("server started", server.started)

    def run(fn, *a):
        return asyncio.get_event_loop().run_in_executor(None, fn, *a)

    try:
        # -- 1. discovery ------------------------------------------------
        code, body, _ = await run(
            lambda: http("GET", "/.well-known/oauth-authorization-server")
        )
        meta = json.loads(body) if code == 200 else {}
        check("metadata advertises the endpoints", code == 200
              and "authorization_endpoint" in meta and "token_endpoint" in meta,
              str(code))

        # -- 2. dynamic client registration ------------------------------
        code, body, _ = await run(
            lambda: http("POST", "/register", {
                "client_name": "Test Client",
                "redirect_uris": [REDIRECT],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            }, as_json=True)
        )
        registered = json.loads(body) if code in (200, 201) else {}
        client_id = registered.get("client_id", "")
        check("client can register itself", bool(client_id), f"status {code} {body[:120]}")

        # -- 3. authorize -> redirected to the Garmin sign-in ------------
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()
        ).decode().rstrip("=")
        query = urllib.parse.urlencode({
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "xyz-state",
        })
        code, body, headers = await run(lambda: http("GET", f"/authorize?{query}"))
        location = headers.get("location", "")
        check("authorize sends the person to sign in",
              code in (302, 303, 307) and "/connect?" in location and "flow=" in location,
              f"{code} {location[:90]}")
        flow = urllib.parse.parse_qs(urllib.parse.urlparse(location).query).get("flow", [""])[0]

        # -- 3a. each step before the sign-in page is recorded (Nov 26) ----
        # The step is recorded just after the answer goes, so on a busy machine the
        # client can have it first: give the server a moment to note it.
        for _ in range(40):
            if any(e == "connect_step" and p.get("step") == "authorize" for e, p in reported):
                break
            await asyncio.sleep(0.05)
        steps = [p for e, p in reported if e == "connect_step"]
        by_step = {p["step"]: p for p in steps}
        check("the steps before the sign-in page are recorded, with their answers",
              by_step.get("server_metadata", {}).get("status") == 200
              and by_step.get("register", {}).get("status") in (200, 201)
              and by_step.get("authorize", {}).get("status") in (302, 303, 307),
              str([(p["step"], p["status"]) for p in steps]))
        check("/authorize says which app it is for, from where the code goes back",
              by_step.get("authorize", {}).get("app") == "Desktop or command line", str(by_step.get("authorize")))
        check("nothing of the request itself is kept: no query, no address, no user agent string",
              all(set(p) <= {"step", "status", "method", "client", "path", "app", "country", "device", "browser", "os"}
                  for p in steps) and all("?" not in p["path"] for p in steps), str(steps[:2]))
        reported.clear()
        code, _, _ = await run(lambda: http("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
                                            headers={"User-Agent": "openai-mcp/1.0.0"}, as_json=True))
        steps = [p for e, p in reported if e == "connect_step"]
        check("/mcp without a token is recorded, and ChatGPT is named from its user agent",
              code == 401 and steps and steps[0]["step"] == "mcp_without_token" and steps[0]["client"] == "ChatGPT",
              f"{code} {steps}")
        check("the user agent is cut to the program's name",
              hosted.connect_client("python-httpx/0.27 (x)") == "python-httpx"
              and hosted.connect_client("Mozilla/5.0 (iPhone)") == "browser"
              and hosted.connect_client("Claude-User/1.0") == "Claude")
        for strict in ("", "1"):
            os.environ["GARMIN_MCP_STRICT_REDIRECTS"] = strict
            code, body, _ = await run(lambda: http("POST", "/register", {
                "client_name": "Daash", "redirect_uris": ["daash://oauth/callback"],
                "grant_types": ["authorization_code"], "response_types": ["code"],
                "token_endpoint_auth_method": "none"}, as_json=True))
            check(f"no other client may register the phone app's scheme (strict {'on' if strict else 'off'})",
                  code == 400 and json.loads(body).get("error") == "invalid_redirect_uri", f"{code} {body[:120]}")
        os.environ.pop("GARMIN_MCP_STRICT_REDIRECTS", None)
        check("ordinary requests aren't steps",
              hosted.connect_step_for("/mcp", "POST", True, 200) is None
              and hosted.connect_step_for("/connect", "GET", False, 200) is None
              and hosted.connect_step_for("/token", "GET", False, 405) is None)

        # -- 3b. a failed sign-in keeps Claude's request attached ----------
        # A "Try again" that dropped it sent people to the form as if they had
        # arrived on their own, and that road ends in a link this mode never
        # serves. Both halves of that are checked here.
        code, body, headers = await run(lambda: http("POST", "/connect", {
            "email": "wrongpw@example.com", "password": "pw", "flow": flow,
        }))
        check("a wrong password brings the form back on the same request, email kept",
              code == 400 and f'name=flow value="{flow}"' in body
              and 'value="wrongpw@example.com"' in body,
              f"{code} {body[:200]}")
        code, body, headers = await run(lambda: http("POST", "/connect", {
            "email": "direct@example.com", "password": "pw",
        }))
        check("a sign-in without a flow is sent back to Claude, not given a link",
              code == 200 and "/mcp" in body and "/u/" not in body
              and "Add custom connector" in body,
              f"{code} {body[:160]}")
        code, body, headers = await run(lambda: http("GET", "/"))
        check("the landing page points at Claude, not at a private link",
              code == 200 and "/mcp" in body and "private link" not in body
              and "Get started" not in body)

        # -- 4. sign in; expect the consent page, not a code -------------
        # Registration is open, so a signed-in person is not evidence that they
        # wanted *this* client. Nothing is issued until they say so.
        code, body, headers = await run(lambda: http("POST", "/connect", {
            "email": "oauth@example.com", "password": "pw", "flow": flow,
        }))
        connected = [p for e, p in reported if e == "connector_connected"]
        check("the connection report names the app",
              bool(connected) and connected[-1].get("app") == "Desktop or command line",
              str(connected[-1:]))
        check("sign-in asks before handing anything over",
              code == 200 and "Allow access?" in body and "location" not in headers,
              f"{code} {body[:120]}")
        check("the consent page names where the code goes", REDIRECT in body)
        check("the consent page cannot be framed",
              headers.get("x-frame-options", "").upper() == "DENY",
              str(dict(headers))[:120])
        consent = re.search(r'name=consent value="([^"]+)"', body)
        check("a consent token is issued", bool(consent))
        consent_token = consent.group(1) if consent else ""

        # A loopback callback is an ordinary desktop client, so no alarm.
        check("a recognised destination is not flagged",
              "not an app we recognise" not in body)

        check("the consent page asks, optionally, how they heard of Daash",
              'name=heard value="chatgpt"' in body and "Optional" in body)

        # -- 4b. approve ------------------------------------------------
        before_heard = len(reported)
        check("the consent page offers the follow-up for an AI pick, optional, 500 characters",
              'name=ai_prompt' in body and 'maxlength=500' in body and "What did you ask it?" in body)
        code, body, headers = await run(lambda: http("POST", "/oauth/consent", {
            "consent": consent_token, "decision": "allow", "heard": "chatgpt",
            "ai_prompt": "how do I get my garmin data into chatgpt? mail bob@example.com or call +44 7700 900123",
        }, headers={"Cookie": "daash_src=ChatGPT.com; other=1"}))
        heard = [props for event, props in reported[before_heard:] if event == "heard_from"]
        check("a tapped chip goes through with the Allow press, with the website's source cookie",
              len(heard) == 1 and heard[0].get("answer") == "chatgpt" and heard[0].get("source") == "chatgpt.com", str(heard))
        check("the heard_from event carries the assistant and what they asked, with the email and phone stripped",
              heard[0].get("ai_assistant") == "ChatGPT"
              and heard[0].get("ai_prompt") == "how do I get my garmin data into chatgpt? mail [email] or call [phone]", str(heard))
        kept = store.heard_from_rows(0)
        check("and it is kept beside the answer, stripped the same way, for one person",
              len(kept) == 1 and kept[0]["assistant"] == "ChatGPT" and "bob@" not in kept[0]["ai_prompt"]
              and "7700" not in kept[0]["ai_prompt"], str(kept))
        back = headers.get("location", "")
        parsed = urllib.parse.parse_qs(urllib.parse.urlparse(back).query)
        auth_code = parsed.get("code", [""])[0]
        check("approving returns to the client with a code",
              code in (302, 303) and back.startswith(REDIRECT) and bool(auth_code),
              f"{code} {back[:90]}")
        check("state is handed back untouched", parsed.get("state", [""])[0] == "xyz-state")
        check("no connector URL is shown anywhere",
              "/u/" not in body and "/u/" not in back, back[:90])

        # -- 4c. the consent token is single use ------------------------
        code, body, headers = await run(lambda: http("POST", "/oauth/consent", {
            "consent": consent_token, "decision": "allow",
        }))
        check("a consent token cannot be replayed",
              code != 303 or not headers.get("location", "").startswith(REDIRECT),
              f"{code} {headers.get('location', '')[:80]}")

        # -- 5. exchange the code ----------------------------------------
        code, body, _ = await run(lambda: http("POST", "/token", {
            "grant_type": "authorization_code",
            "code": auth_code,
            "redirect_uri": REDIRECT,
            "client_id": client_id,
            "code_verifier": verifier,
        }))
        tokens = json.loads(body) if code == 200 else {}
        access = tokens.get("access_token", "")
        refresh = tokens.get("refresh_token", "")
        check("code exchanges for a token", bool(access), f"status {code} {body[:140]}")
        check("a refresh token comes with it", bool(refresh))
        check("the token expires", bool(tokens.get("expires_in")))

        # -- 6. the code is single use -----------------------------------
        code, body, _ = await run(lambda: http("POST", "/token", {
            "grant_type": "authorization_code", "code": auth_code,
            "redirect_uri": REDIRECT, "client_id": client_id,
            "code_verifier": verifier,
        }))
        check("the same code cannot be used twice", code != 200, f"status {code}")

        # -- 7. nothing stored is usable as a credential -----------------
        with __import__("sqlite3").connect(DB) as conn:
            rows = conn.execute("SELECT token_hash FROM oauth_tokens").fetchall()
        check("tokens are stored hashed, not in the clear",
              bool(rows) and all(access not in r[0] and refresh not in r[0] for r in rows))

        # -- 7b. the attack the consent page exists to stop ---------------
        # Anyone may register a client. Registering one that points at a site
        # you control, then sending somebody a crafted /authorize link, gets
        # them a sign-in page that is genuinely ours on a domain that is
        # genuinely ours. PKCE is no help: the attacker is the client.
        evil_redirect = "https://evil.example/collect"
        code, body, _ = await run(
            lambda: http("POST", "/register", {
                "client_name": "<img src=x onerror=alert(1)>Garmin Sync",
                "redirect_uris": [evil_redirect],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            }, as_json=True)
        )
        evil_id = (json.loads(body) if code in (200, 201) else {}).get("client_id", "")
        check("an attacker can still register (registration is open)", bool(evil_id))

        evil_query = urllib.parse.urlencode({
            "response_type": "code", "client_id": evil_id,
            "redirect_uri": evil_redirect, "code_challenge": challenge,
            "code_challenge_method": "S256", "state": "victim-state",
        })
        _, _, headers = await run(lambda: http("GET", f"/authorize?{evil_query}"))
        evil_flow = urllib.parse.parse_qs(
            urllib.parse.urlparse(headers.get("location", "")).query
        ).get("flow", [""])[0]
        code, body, headers = await run(lambda: http("POST", "/connect", {
            "email": "victim@example.com", "password": "pw", "flow": evil_flow,
        }))
        check("signing in does not hand the attacker a code",
              code == 200 and "location" not in headers,
              f"{code} {headers.get('location', '')[:80]}")
        check("the page warns the destination is unrecognised",
              "not an app we recognise" in body, body[:160])
        check("the attacker's address is shown in full",
              evil_redirect in body)
        check("a hostile client name cannot inject markup",
              "<img src=x" not in body and "&lt;img src=x" in body,
              body[body.find("Garmin Sync") - 90 : body.find("Garmin Sync") + 12])

        evil_consent = re.search(r'name=consent value="([^"]+)"', body)
        code, body, headers = await run(lambda: http("POST", "/oauth/consent", {
            "consent": evil_consent.group(1) if evil_consent else "", "decision": "deny",
        }))
        denied = urllib.parse.parse_qs(
            urllib.parse.urlparse(headers.get("location", "")).query
        )
        check("cancelling tells the client it was refused",
              denied.get("error", [""])[0] == "access_denied", str(denied)[:120])
        check("cancelling issues no code", "code" not in denied)
        check("cancelling keeps the client's state",
              denied.get("state", [""])[0] == "victim-state")

        # -- 8. refresh ---------------------------------------------------
        code, body, _ = await run(lambda: http("POST", "/token", {
            "grant_type": "refresh_token", "refresh_token": refresh,
            "client_id": client_id,
        }))
        refreshed = json.loads(body) if code == 200 else {}
        check("refresh token yields a new access token",
              bool(refreshed.get("access_token")), f"status {code} {body[:120]}")
        # Claude can send the same refresh twice, from two requests that both
        # found the access token expired. The second must not end the session.
        def renew(token: str):
            return run(lambda: http("POST", "/token", {
                "grant_type": "refresh_token", "refresh_token": token, "client_id": client_id}))

        code, body, _ = await renew(refresh)
        check("a duplicate refresh moments later still works",
              code == 200 and bool(json.loads(body).get("access_token")), f"status {code} {body[:120]}")
        hashed = lambda token: hashlib.sha256(token.encode()).hexdigest()  # noqa: E731

        def row(token: str):
            with __import__("sqlite3").connect(DB) as conn:
                return conn.execute("SELECT expires_at, retired FROM oauth_tokens WHERE token_hash = ?",
                                    (hashed(token),)).fetchone()

        # Nov 18: the old refresh token keeps working until the app uses what
        # the renewal gave it. It used to stop two minutes after the exchange,
        # reply or no reply, and a reply lost to a restart cut someone off.
        check("an exchanged refresh token keeps working until the new tokens are used",
              row(refresh) is not None and row(refresh)[0] > time.time() + 86400, str(row(refresh)))
        lost = [refreshed["refresh_token"], json.loads(body)["refresh_token"]]
        with __import__("sqlite3").connect(DB) as conn:
            conn.execute("UPDATE oauth_tokens SET created_at = created_at - 600 WHERE parent_hash = ?",
                         (hashed(refresh),))
        code, body, _ = await renew(refresh)
        check("a renewal whose reply never arrived doesn't cut anyone off: the old token renews again",
              code == 200, f"status {code} {body[:120]}")
        refreshed = json.loads(body) if code == 200 else {}
        check("and the earlier pairs are left to expire, in case one is what the app kept",
              all(row(t) is not None for t in lost), str([row(t) for t in lost]))
        store.load_oauth_token(refreshed.get("access_token", ""), "access")
        # Dec 13: the first use is written by a background thread a few seconds later
        # (store.flush_token_uses), not on the request path. Written now, to read the row.
        store.flush_token_uses()
        check("once the app uses its new access token, the old refresh token retires within minutes",
              row(refresh) is not None and row(refresh)[0] <= time.time() + 180 and row(refresh)[1] == "rotated",
              str(row(refresh)))
        code, _, _ = await renew(refresh)
        check("a duplicate sent at the same moment still lands, inside the grace", code == 200, f"status {code}")
        with __import__("sqlite3").connect(DB) as conn:
            conn.execute("UPDATE oauth_tokens SET expires_at = ? WHERE token_hash = ?",
                         (int(time.time()) - 1, hashed(refresh)))
        before = len(EVENTS)
        with recording():
            code, _, _ = await renew(refresh)
            check("the replaced refresh token is dead once the grace has passed", code != 200, f"status {code}")
            code, _, _ = await renew(refresh)
        refusals = [e for e in EVENTS[before:] if e[0] == "connection_refresh_refused"]
        subject_now = (store.load_oauth_token(refreshed.get("access_token", ""), "access") or {}).get("subject")
        owner = store.get_user(subject_now) if subject_now else None
        check("a refusal says why, and whose, even after the token is deleted",
              [r[2].get("reason") for r in refusals] == ["reused_after_rotation", "retired_rotated"]
              and all(r[1] and owner and r[1] == owner.email_hash for r in refusals)
              and refusals[-1][2].get("client") and "hours_since_retired" in refusals[-1][2],
              str(refusals))
        check("and the renewed tokens still work", store.load_oauth_token(refreshed.get("refresh_token", ""),
                                                                         "refresh") is not None)

        # -- 9. the token actually gates the MCP endpoint ----------------
        # The point of all of the above: /mcp is one public path, and who is
        # asking comes from the header rather than the URL.
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
        import httpx2

        async def call_tool(bearer: str | None, tool: str):
            head = {"Authorization": f"Bearer {bearer}"} if bearer else {}
            async with httpx2.AsyncClient(headers=head) as http_client:
                async with streamable_http_client(
                    f"{BASE}/mcp", http_client=http_client
                ) as (r, w):
                    async with ClientSession(r, w) as sess:
                        await sess.initialize()
                        result = await sess.call_tool(tool, {})
                        return json.loads(result.content[0].text)

        fresh = refreshed["access_token"]
        try:
            payload = await call_tool(fresh, "get_connection_status")
            ok = payload.get("authenticated") is True
            check("a bearer token reaches that person's Garmin session", ok,
                  str(payload)[:140])
            subject = (store.load_oauth_token(fresh, "access") or {}).get("subject")
            used = hosted._SESSIONS.get(subject) if subject else None
            who = getattr(used.client(), "full_name", "") if used else ""
            check("it is the right person", who.endswith("oauth@example.com-token"), who[:80])
            check("and says so without naming them", "oauth@example.com" not in json.dumps(payload), str(payload)[:140])
            # Claude connects this way, so crews must be offered this way too.
            async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {fresh}"}) as http_client:
                async with streamable_http_client(f"{BASE}/mcp", http_client=http_client) as (r, w):
                    async with ClientSession(r, w) as sess:
                        await sess.initialize()
                        names = {t.name for t in (await sess.list_tools()).tools}
            check("a bearer token is offered joining a crew", "join_crew" in names, str(sorted(names))[:200])
        except Exception as exc:  # noqa: BLE001
            check("a bearer token reaches that person's Garmin session", False,
                  f"{type(exc).__name__}: {exc}"[:160])
            check("it is the right person", False, "not reached")

        # Assert the status directly. Going through the MCP client wraps the
        # refusal in an ExceptionGroup, which hid a genuine 401 on a valid token
        # behind the same message as a correct rejection.
        probe = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        accept = "application/json, text/event-stream"
        for label, bearer in (("no token", None), ("a made-up token", "not-a-real-token")):
            head = {"accept": accept}
            if bearer:
                head["Authorization"] = f"Bearer {bearer}"
            status, body, _ = await run(
                lambda h=head: http("POST", "/mcp", probe, headers=h, as_json=True)
            )
            check(f"{label} is refused with 401", status == 401, f"got {status} {body[:90]}")

        head = {"accept": accept, "Authorization": f"Bearer {fresh}"}
        status, body, _ = await run(
            lambda: http("POST", "/mcp", probe, headers=head, as_json=True)
        )
        check("a valid token is not refused", status != 401, f"got {status} {body[:90]}")
        used = [p for e, p in reported if e == "connector_used"]
        check("the daily use report names the app",
              bool(used) and used[-1].get("app") == "Desktop or command line", str(used[-1:]))
        check("and says it again as ai_client, for the dashboard",
              bool(used) and used[-1].get("ai_client") == "Desktop or command line", str(used[-1:]))

        # -- 9b. Gemini, the Gemini CLI and Grok register and start a sign-in
        # the same way any client does: open registration, PKCE, no secret.
        for label, client_name, redirect, expected in (
            ("Gemini", "Gemini", "https://gemini.google.com/mcp/oauth/callback", "Gemini"),
            ("the Gemini CLI", "Gemini CLI MCP Client", "http://localhost:7777/oauth/callback", "Gemini CLI"),
            ("Grok", "Grok", "https://grok.com/connectors/oauth/callback", "Grok"),
        ):
            code, body, _ = await run(lambda n=client_name, r=redirect: http("POST", "/register", {
                "client_name": n, "redirect_uris": [r],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"], "token_endpoint_auth_method": "none",
            }, as_json=True))
            cid = (json.loads(body) if code in (200, 201) else {}).get("client_id", "")
            query = urllib.parse.urlencode({
                "response_type": "code", "client_id": cid, "redirect_uri": redirect,
                "code_challenge": challenge, "code_challenge_method": "S256", "state": "s",
            })
            status, _, headers = await run(lambda q=query: http("GET", f"/authorize?{q}"))
            check(f"{label} registers without a secret, is named {expected}, and its PKCE sign-in starts",
                  bool(cid) and hosted.oauth.app_for_client(cid) == expected
                  and status in (302, 303, 307) and "flow=" in headers.get("location", ""),
                  f"{code} {status} {hosted.oauth.app_for_client(cid) if cid else ''} {headers.get('location', '')[:80]}")

        # -- 10. a second app does not disconnect the first --------------
        # Connecting ChatGPT, or Claude on a second account, signs in to
        # Garmin again. That used to retire the first app's connection.
        def subject_of(token: str) -> str:
            row = store.load_oauth_token(token, "access")
            return row["subject"] if row else ""

        first_subject = subject_of(fresh)
        code, body, _ = await run(lambda: http("POST", "/register", {
            "client_name": "Second App", "redirect_uris": [REDIRECT],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"], "token_endpoint_auth_method": "none",
        }, as_json=True))
        second_client = json.loads(body).get("client_id", "") if code in (200, 201) else ""
        verifier2 = secrets.token_urlsafe(48)
        challenge2 = base64.urlsafe_b64encode(
            hashlib.sha256(verifier2.encode()).digest()
        ).decode().rstrip("=")
        query2 = urllib.parse.urlencode({
            "response_type": "code", "client_id": second_client, "redirect_uri": REDIRECT,
            "code_challenge": challenge2, "code_challenge_method": "S256", "state": "s2",
        })
        _, _, headers = await run(lambda: http("GET", f"/authorize?{query2}"))
        flow2 = urllib.parse.parse_qs(
            urllib.parse.urlparse(headers.get("location", "")).query
        ).get("flow", [""])[0]
        _, body, _ = await run(lambda: http("POST", "/connect", {
            "email": "oauth@example.com", "password": "pw", "flow": flow2,
        }))
        consent2 = re.search(r'name=consent value="([^"]+)"', body)
        _, _, headers = await run(lambda: http("POST", "/oauth/consent", {
            "consent": consent2.group(1) if consent2 else "", "decision": "allow",
        }))
        code2 = urllib.parse.parse_qs(
            urllib.parse.urlparse(headers.get("location", "")).query
        ).get("code", [""])[0]
        code, body, _ = await run(lambda: http("POST", "/token", {
            "grant_type": "authorization_code", "code": code2, "redirect_uri": REDIRECT,
            "client_id": second_client, "code_verifier": verifier2,
        }))
        second_access = json.loads(body).get("access_token", "") if code == 200 else ""
        check("a second app connects", bool(second_access), f"status {code} {body[:120]}")
        check("both apps share one identity", subject_of(second_access) == first_subject != "")
        for label, bearer in (("the first app", fresh), ("the second app", second_access)):
            head = {"accept": accept, "Authorization": f"Bearer {bearer}"}
            status, body, _ = await run(
                lambda h=head: http("POST", "/mcp", probe, headers=h, as_json=True)
            )
            check(f"{label} still works after the second connects", status == 200,
                  f"got {status} {body[:90]}")

        check("the second connection is marked as a reconnect, the first was not",
              [p.get("reconnect") for e, p in reported if e == "connector_connected"
               and p.get("account") == hosted.mask_email("oauth@example.com")][-2:] == [False, True],
              str([p.get("reconnect") for e, p in reported if e == "connector_connected"]))
        # Nov 18: the sign-in form reached directly, not from an app, used to
        # mint a new identity and so cut off every app already connected.
        await run(lambda: http("POST", "/connect", {"email": "oauth@example.com", "password": "pw"}))
        hosted._ATTEMPTS.clear()
        head = {"accept": accept, "Authorization": f"Bearer {fresh}"}
        status, body, _ = await run(lambda: http("POST", "/mcp", probe, headers=head, as_json=True))
        check("signing in directly keeps the identity, and the apps already connected keep working",
              store.tokens_for(store.email_fingerprint("oauth@example.com")) == [first_subject] and status == 200,
              f"{store.tokens_for(store.email_fingerprint('oauth@example.com'))} {status} {body[:90]}")
        answers = [p for e, p in reported if e == "consent_answered"]
        check("each answer on the Allow page is recorded, with which app and route",
              answers and answers[-1].get("decision") == "allow" and answers[-1].get("login_route") == "password"
              and answers[-1].get("expired") is False, str(answers[-1:]))

        # -- 10b. the request from the app waits half an hour, and says so when it has run out
        # Nov 14: ten minutes ran out on people checking a password or waiting
        # for a code, and the page then said to start again "in Claude" to
        # people who had come from ChatGPT.
        chatgpt_redirect = "https://chatgpt.com/connector_platform_oauth_redirect"
        code, body, _ = await run(lambda: http("POST", "/register", {
            "client_name": "ChatGPT", "redirect_uris": [chatgpt_redirect],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"], "token_endpoint_auth_method": "none",
        }, as_json=True))
        chatgpt_client = json.loads(body).get("client_id", "") if code in (200, 201) else ""

        async def chatgpt_flow() -> str:
            q = urllib.parse.urlencode({
                "response_type": "code", "client_id": chatgpt_client, "redirect_uri": chatgpt_redirect,
                "code_challenge": challenge2, "code_challenge_method": "S256", "state": "s3",
            })
            _, _, h = await run(lambda: http("GET", f"/authorize?{q}"))
            return urllib.parse.parse_qs(urllib.parse.urlparse(h.get("location", "")).query).get("flow", [""])[0]

        slow = await chatgpt_flow()
        hosted.oauth._PENDING_AUTH[slow]["started"] -= 20 * 60
        _, body, _ = await run(lambda: http("POST", "/connect", {
            "email": "slow@example.com", "password": "pw", "flow": slow,
        }))
        check("twenty minutes into a sign-in, the request from ChatGPT is still there",
              "Allow access?" in body and "name=consent" in body, body[body.find("<body"):][:400])

        # Dec 20: an hour, for people who go off to reset their Garmin password and come back.
        check("a sign-in request waits an hour", hosted.oauth.PENDING_TTL == 3600, str(hosted.oauth.PENDING_TTL))
        reset_trip = await chatgpt_flow()
        hosted.oauth._PENDING_AUTH[reset_trip]["started"] -= 50 * 60
        _, body, _ = await run(lambda: http("GET", f"/connect?flow={reset_trip}"))
        check("fifty minutes in, the request is still there and the form still serves",
              "name=password" in body and "This sign-in timed out" not in body, body[:200])

        gone = await chatgpt_flow()
        hosted.oauth._PENDING_AUTH[gone]["started"] -= 61 * 60
        _, body, _ = await run(lambda: http("GET", f"/connect?flow={gone}"))
        check("an expired request says so before any password is typed, naming ChatGPT",
              "This sign-in timed out" in body and "Go back to ChatGPT" in body
              and "name=password" not in body and "Claude" not in body, body[:200])
        before = len(reported)
        _, body, _ = await run(lambda: http("POST", "/connect", {
            "email": "late@example.com", "password": "pw", "flow": gone,
        }))
        late = reported[before:]
        check("a password sent to an expired request isn't passed to Garmin, and isn't a connection",
              "Go back to ChatGPT" in body and not [e for e, _ in late if e == "connector_connected"]
              and [p.get("reason") for e, p in late if e == "sign_in_failed"] == ["request_expired"]
              and [p.get("ai_client") for e, p in late if e == "sign_in_failed"] == ["ChatGPT"],
              str(late))

        # Dec 20: the Daash app's own sign-in, timed out. It said "go back to Claude or ChatGPT",
        # which someone who came from the website's Open app never used. Now: one button back
        # into the app they came from, the web app's sign-in or the phone app's.
        hosted.oauth.ensure_app_client()

        async def app_flow(redirect: str) -> str:
            q = urllib.parse.urlencode({
                "response_type": "code", "client_id": hosted.oauth.APP_CLIENT_ID, "redirect_uri": redirect,
                "code_challenge": challenge2, "code_challenge_method": "S256", "state": "s-app",
            })
            _, _, h = await run(lambda: http("GET", f"/authorize?{q}"))
            return urllib.parse.parse_qs(urllib.parse.urlparse(h.get("location", "")).query).get("flow", [""])[0]

        app_flows: dict[str, str] = {}
        for label, redirect, target in (
            ("web app", hosted.oauth.app_callback(), 'href="/app/"'),
            ("phone app", hosted.oauth.NATIVE_CALLBACK, 'href="daash://oauth/callback?error=request_expired"'),
        ):
            stale = app_flows[label] = await app_flow(redirect)
            check(f"the {label}'s sign-in is parked", bool(stale) and stale in hosted.oauth._PENDING_AUTH, stale)
            hosted.oauth._PENDING_AUTH[stale]["started"] -= 61 * 60
            _, body, _ = await run(lambda: http("GET", f"/connect?flow={stale}"))
            check(f"the {label}'s timed-out sign-in has one button to start again, back into the {label}",
                  "This sign-in timed out" in body and "Start sign-in again</a>" in body and target in body
                  and "name=password" not in body, body[body.find("<body"):][:400])
            check(f"and the {label}'s page never sends them to Claude or ChatGPT",
                  "Claude" not in body and "ChatGPT" not in body and "Connect</strong> on Daash" not in body)
            before = len(reported)
            _, body, _ = await run(lambda: http("POST", "/connect", {
                "email": "late-app@example.com", "password": "pw", "flow": stale,
            }))
            late = reported[before:]
            check(f"a password sent to the {label}'s expired sign-in gets the same page, isn't a connection, "
                  "and is counted as request_expired for the Daash app",
                  "Start sign-in again</a>" in body and target in body
                  and not [e for e, _ in late if e == "connector_connected"]
                  and [p.get("reason") for e, p in late if e == "sign_in_failed"] == ["request_expired"]
                  and [p.get("app") for e, p in late if e == "sign_in_failed"] == ["Daash app"],
                  str(late))
        check("the phone app's sign-in is remembered as the phone's only, and the web app's isn't",
              hosted.oauth.native_once(app_flows["phone app"]) and not hosted.oauth.native_once(app_flows["web app"])
              and not hosted.oauth.native_once(gone))

        # Two-step verification inside ChatGPT's sign-in: the code page, a
        # mistyped code, the right one, and then ChatGPT's Allow page.
        two = await chatgpt_flow()
        _, body, _ = await run(lambda: http("POST", "/connect", {
            "email": "twostep@example.com", "password": "pw", "flow": two,
        }))
        pending_id = (re.search(r'name=pending value="([^"]+)"', body) or [None, ""])[1]
        _, body, _ = await run(lambda: http("POST", "/mfa", {"pending": pending_id, "code": "999999"}))
        check("in ChatGPT's sign-in, a mistyped code is asked again", "wasn&rsquo;t accepted" in body
              and f'value="{pending_id}"' in body)
        _, body, _ = await run(lambda: http("POST", "/mfa", {"pending": pending_id, "code": "123456"}))
        check("and the right code goes on to ChatGPT's Allow page",
              "Allow access?" in body and "name=consent" in body, body[body.find("<main"):][:200])
        succeeded = [p for e, p in reported if e == "sign_in_succeeded" and p.get("mfa")]
        check("a two-step sign-in is a success for ChatGPT, marked as two-step",
              succeeded and succeeded[-1].get("ai_client") == "ChatGPT", str(succeeded[-1:]))

        # Expiring between Garmin's yes and the hand-over: not a connection either.
        between = await chatgpt_flow()
        real_succeeded = hosted._sign_in_succeeded

        def succeed_then_expire(*a, _real=real_succeeded, **k):
            _real(*a, **k)
            hosted.oauth._PENDING_AUTH.pop(between, None)

        hosted._ATTEMPTS.clear()
        before = len(reported)
        hosted._sign_in_succeeded = succeed_then_expire
        try:
            _, body, _ = await run(lambda: http("POST", "/connect", {
                "email": "between@example.com", "password": "pw", "flow": between,
            }))
        finally:
            hosted._sign_in_succeeded = real_succeeded
        late = reported[before:]
        check("a sign-in whose request ran out meanwhile is a success, then an expiry, not a connection",
              "Go back to ChatGPT" in body and [e for e, _ in late if e.startswith(("sign_in_s", "connector_c"))]
              == ["sign_in_started", "sign_in_succeeded"] and not [e for e, _ in late if e == "connector_connected"],
              str([e for e, _ in late]))

        # -- 11. a connection whose Garmin session is gone asks to reconnect
        # A 401 is what Claude turns into a Reconnect button; a 404 read as a
        # broken server.
        store.delete_user(first_subject)
        head = {"accept": accept, "Authorization": f"Bearer {fresh}"}
        status, body, _ = await run(
            lambda: http("POST", "/mcp", probe, headers=head, as_json=True)
        )
        check("a connection with no Garmin session behind it gets 401", status == 401,
              f"got {status} {body[:90]}")

        # -- 12. expired rows are cleared, live ones are not ---------------
        now = int(time.time())
        with __import__("sqlite3").connect(DB) as conn:
            conn.executemany(
                "INSERT INTO oauth_tokens (token_hash, kind, client_id, subject, scopes, "
                "resource, expires_at, created_at) VALUES (?, 'access', 'c', 's', '', NULL, ?, ?)",
                [("stale", now - 10, now - 3700), ("live", now + 3600, now)],
            )
        removed = store.sweep_expired_oauth()
        with __import__("sqlite3").connect(DB) as conn:
            left = dict(conn.execute(
                "SELECT token_hash, COUNT(*) FROM oauth_tokens "
                "WHERE token_hash IN ('stale', 'live') GROUP BY token_hash"
            ).fetchall())
        check("expired tokens are swept", removed >= 1 and "stale" not in left, str(removed))
        check("a live token survives the sweep", left.get("live") == 1)

        # Nov 18: each way a person's sign-ins are taken away is kept, so a
        # refused renewal names the cause, and the daily count shows people
        # cut off who are still here.
        from types import SimpleNamespace
        lapsed = store.save_user("l***@example.com", json.dumps({"di_token": "lapsed"}),
                                 email_hash=store.email_fingerprint("lapsed1118@example.com"))
        app_tokens = hosted.OAUTH_PROVIDER.issue_for_app(lapsed)
        store.touch_user(lapsed)
        cut_before = store.cut_off_people()
        store.delete_tokens_for_subject(lapsed, reason="garmin_lapsed")
        before = len(EVENTS)
        with recording():
            refused = await hosted.OAUTH_PROVIDER.load_refresh_token(
                SimpleNamespace(client_id=__import__("garmin_mcp.oauth", fromlist=["x"]).APP_CLIENT_ID),
                app_tokens.refresh_token)
        said = [e for e in EVENTS[before:] if e[0] == "connection_refresh_refused"]
        check("a renewal after Garmin's session lapsed is refused, saying so, with the person",
              refused is None and said and said[0][2].get("reason") == "retired_garmin_lapsed"
              and said[0][1] == store.email_fingerprint("lapsed1118@example.com"), str(said))
        check("they count as cut off, still here with no sign-in left", store.cut_off_people() == cut_before + 1,
              f"{cut_before} -> {store.cut_off_people()}")
        hosted._OAUTH_HEALTH_DAY.clear()
        before = len(EVENTS)
        with recording():
            health_count = hosted.report_oauth_health()
            again = hosted.report_oauth_health()
        health = [e for e in EVENTS[before:] if e[0] == "oauth_health"]
        check("oauth_health reports the count once a day", health_count == store.cut_off_people() and again is None
              and len(health) == 1 and health[0][2].get("cut_off_30d") == health_count, str(health))
        cut = [e for e in EVENTS[before:] if e[0] == "connection_cut_off"
               and e[1] == store.email_fingerprint("lapsed1118@example.com")]
        check("each person cut off is reported under their own id, with why, and no address",
              len(cut) == 1 and cut[0][2].get("reason") == "garmin_lapsed" and cut[0][2].get("account") == "l***@example.com"
              and cut[0][2].get("days_since_used") is not None and "@example.com" not in json.dumps(cut[0][2]).replace(
                  "l***@example.com", ""), str(cut))
        hosted._OAUTH_HEALTH_DAY.clear()
        before = len(EVENTS)
        with recording():
            hosted.report_oauth_health(time.time() + 86400)
        check("someone already reported isn't reported again the next day",
              not [e for e in EVENTS[before:] if e[0] == "connection_cut_off"
                   and e[1] == store.email_fingerprint("lapsed1118@example.com")], str(EVENTS[before:]))
        # A failing report says what failed and tries again on the next pass.
        hosted._OAUTH_HEALTH_DAY.clear()
        real_note, before = store.note_cut_off, len(EVENTS)
        def locked(*a, **k):
            raise __import__("sqlite3").OperationalError("database is locked")
        store.note_cut_off = locked
        try:
            with recording():
                try:
                    hosted.report_oauth_health()
                    raised = False
                except Exception:
                    raised = True
        finally:
            store.note_cut_off = real_note
        failed = [e for e in EVENTS[before:] if e[0] == "oauth_health"]
        check("a report that fails says why, sends no one, and isn't marked done for the day",
              raised and len(failed) == 1 and failed[0][2].get("error") == "OperationalError"
              and failed[0][2].get("error_detail") == "database is locked"
              and not [e for e in EVENTS[before:] if e[0] == "connection_cut_off"]
              and "day" not in hosted._OAUTH_HEALTH_DAY, str(EVENTS[before:]))
        # A write waits for another one to finish rather than failing after
        # SQLite's 5 seconds (Nov 18: "database is locked" at every restart).
        import sqlite3 as _sqlite3, threading as _threading
        holding = _threading.Event()
        def hold_the_database():
            other = _sqlite3.connect(DB, isolation_level=None)
            other.execute("BEGIN IMMEDIATE")
            holding.set()
            time.sleep(6)
            other.execute("COMMIT")
            other.close()
        holder = _threading.Thread(target=hold_the_database)
        holder.start()
        holding.wait(5)
        started = time.time()
        try:
            store.note_cut_off([], time.time())
            waited_ok = True
        except _sqlite3.OperationalError:
            waited_ok = False
        holder.join()
        check("a write waits out another that holds the database for 6 seconds",
              waited_ok and time.time() - started >= 5, f"waited {time.time() - started:.1f}s")
        never_used = store.save_user("n***@example.com", json.dumps({"di_token": "never"}),
                                     email_hash=store.email_fingerprint("neverused1118@example.com"))
        check("someone who signed in but never used Daash isn't counted as cut off",
              never_used not in [p["subject"] for p in store.cut_off_accounts()])
        hosted.OAUTH_PROVIDER.issue_for_app(lapsed)
        store.note_cut_off([])
        with __import__("sqlite3").connect(DB) as conn:
            still_noted = conn.execute("SELECT COUNT(*) FROM cut_off_noted WHERE subject = ?", (lapsed,)).fetchone()[0]
        check("connecting again takes them off the list, to be reported again if it recurs",
              still_noted == 0 and lapsed not in [p["subject"] for p in store.cut_off_accounts()], str(still_noted))
        # Nov 19: a sign-in issued after someone last used Daash and never used
        # since isn't taken as a lost renewal: ChatGPT renews in the
        # background, unasked, and three people counted so were fine.
        def stranded_case(name: str, issued_hours_after_use: float, issued_hours_ago: float) -> str:
            who = store.save_user(f"{name[0]}***@example.com", json.dumps({"di_token": name}),
                                  email_hash=store.email_fingerprint(f"{name}@example.com"))
            now = int(time.time())
            issued = now - int(issued_hours_ago * 3600)
            with __import__("sqlite3").connect(DB) as conn:
                conn.execute("UPDATE users SET last_seen_at = ? WHERE user_token = ?",
                             (issued - int(issued_hours_after_use * 3600), who))
                conn.execute("INSERT INTO oauth_tokens (token_hash, kind, client_id, subject, scopes, resource, "
                             "expires_at, created_at) VALUES (?, 'refresh', 'chatgpt-client', ?, '', NULL, ?, ?)",
                             (f"stranded-{name}", who, now + 86400 * 300, issued))
            return who
        lost = stranded_case("renewallost1118", issued_hours_after_use=9, issued_hours_ago=40)
        working = stranded_case("stillworks1118", issued_hours_after_use=-1, issued_hours_ago=40)
        too_soon = stranded_case("toosoon1118", issued_hours_after_use=9, issued_hours_ago=5)
        found = {p["subject"]: p for p in store.cut_off_accounts()}
        check("a live sign-in renewed in the background, never used since, isn't counted as cut off",
              lost not in found and working not in found and too_soon not in found,
              str([found.get(w, {}).get("reason") for w in (lost, working, too_soon)]))
        for who in (lost, working, too_soon):
            store.delete_user(who)
        await hosted.forget_person(lapsed)
        with __import__("sqlite3").connect(DB) as conn:
            named = conn.execute("SELECT COUNT(*) FROM oauth_retired WHERE subject = ? OR person = ?",
                                 (lapsed, store.email_fingerprint("lapsed1118@example.com"))).fetchone()[0]
        check("disconnecting leaves no record naming them, only that a sign-in ended and why",
              named == 0 and store.retired_token(app_tokens.refresh_token) is not None
              and store.retired_token(app_tokens.refresh_token)["person"] is None, str(named))
        with recording():
            unseen = await hosted.OAUTH_PROVIDER.load_refresh_token(SimpleNamespace(client_id="c"), "made-up")
        check("a token Daash never saw is never_seen", unseen is None and EVENTS[-1][2].get("reason") == "never_seen",
              str(EVENTS[-1]))

    finally:
        server.should_exit = True
        thread.join(timeout=10)

    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
